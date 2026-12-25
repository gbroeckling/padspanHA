# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The Beacon improvement program: the robot checks where PadSpan places its tag (contracts §21).

Off on every install until an administrator turns it on (robot.beacon.on in the vacuum store), inside the Robot vacuum
add-on. While it is on, on a clean PadSpan started (Full house or a preset from an Atlas screen, Start on the robot's
card), the robot is paused IN PLACE with its own Pause for 90 s at a new spot, PadSpan listens to the tag riding on it,
and the robot is resumed with its own Start: the same job carries on. A mapping run PadSpan started (Map this floor,
ws_robot_setup.py) is such an outing too (the owner, 2026-11-30: "The map house should by default have the 90 pauses
for beacon data"): the robot's own Start resumes a paused fast mapping (Tasshack dreame_vacuum device.start,
fast_mapping_paused). Its map grows as it goes, so its frame is checked again a minute later instead of ending its
pauses, and a resume it did not carry on ends that run's pauses only: never F1, never the program's auto-off, which
are about cleans. The robot is never sent anywhere. At most 30 %
is added to a clean (robot_beacon_plan.budget_ok), never in a mop job, never during a room location run, never in a
clean started outside PadSpan unless the owner allows it. Its readings write calibration only by the slider on the
robot's card (the owner, 2026-12-11; vacuum_use.place_weight, _add_points): a proven pause that is no survey cell's
becomes a NEW point at the level's weight, where the level says one is needed (on Heavy and Medium a spot visited
again shares its weight between the visits, as the room runs' do); a clean's points come out by its Undo. Off, or never set on the slider: it measures only (R10).

The parts (contracts §21.6):
- an outing is one clean, opened at the first Cleaning observation and ended docked or idle with the job over;
- the gates (§21.6.3) decide when, robot_beacon_plan.pick decides that this cell is worth a reading;
- a reading: write-ahead (robot.beacon.open saved before Pause is sent), Pause, settle, 90 s of every packet
  (vacuum_sampler.StopSampler, timed), resume, resume shown, the job check 30 s later (F1 on the first ever), the
  record (robot_beacon_store);
- Skip, Bypass (next clean only), someone else's command (the program lets go, sends nothing), errors, the battery,
  the add-on or the program turned off: each resumes at once or lets go (B2: never left paused);
- restart recovery: an open pause found on startup is resumed (within 3 min of its planned end, at the same spot) or
  asked about; an outing open at the restart is written and its readings added;
- the nightly dock reading at 03:00 (never a command), the after-clean dock listen, natural stills (the robot still
  12 s or more on its own) and, with robot.beacon.small_rooms on, room readings (a small room's whole visit as one
  still, ROOM_READ_M2): recorded;
- the tag counts as on (the owner, 2026-12-15): a reading is left out for it only after the last one known to be taken
  with it on, in a clean that showed it come off (_tag_words), or that the owner once answered No for;
- its points go in as it cleans (_save_so_far), its end adding what is left; an error stops its readings only until it
  cleans again. robot_home.py sends it home;
- the status and Atlas blocks, and the hooks other files call.

Every robot command goes through RobotDriver (B1): pause_job, resume_job, beacon_job. Counters are robot_dwell:<word>,
counts only, each a literal at its call (telemetry.ROBOT_DWELL_WORDS).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import statistics
import time
from datetime import datetime, timezone
from typing import Any

from .calibration_store import PointsChangeRefused
from .const import DATA_CALIBRATION, DATA_FABRIC, DATA_HOUSE3D, DATA_SETTINGS, DOMAIN
from . import device_heights as DH
from . import robot_beacon_plan as P
from . import robot_beacon_score as S
from . import robot_beacon_store as BS
from . import robot_signal as RSIG
from . import robot_tighten as RT
from . import vacuum_import as vi
from . import vacuum_run as vr
from . import vacuum_use as vu
from .quiet_errors import note as _quiet_error
from .util import AddressRefused
from .vacuum_sampler import StopSampler


_LOGGER = logging.getLogger(__name__)
DATA_STORE = BS.DATA_STORE           # hass.data[DOMAIN][DATA_STORE]: the BeaconStore, loaded on first use

PAUSE_S = P.PAUSE_S                  # 90: the reading
RESUME_ALLOW_S = P.RESUME_ALLOW_S    # 15
# A PadSpan start sent just after its own clean was seen (Home Assistant's state listener can open the outing before
# the start's note_sent runs): the outing opened this recently, with no reading yet, is PadSpan's clean.
ADOPT_S = 30.0
MARK_TTL_S = 900.0                   # a PadSpan start binds to the first outing opening within this
OUTING_END_S = 600.0                 # docked or idle this long ends an outing when the kind gives no "active"
FRESH_POSE_S = 10.0                  # gate 12: a new position sample within this
HEARD_S = 90.0                       # gate 14: the tag heard within this
DOCK_NEAR_M = S.DOCK_NEAR_M          # "at the dock" (plan §17)
MOVING_S = 30.0                      # Cleaning: the position changed within this
PAUSE_SHOW_S = 15.0                  # a Pause shows by then...
PAUSE_LATE_S = 30.0                  # ...or late by then (resumed at once); none: no pause
MOVED_IN_PAUSE_M = 0.3               # moved this far while paused: the reading is cut (no point from it)...
MOVED_WOBBLE_X = 2.0                 # ...or this many times the robot's own wobble (S.wobble_m), when larger...
MOVED_MAX_M = 1.0                    # ...up to this (2026-12-14: the owner's P10 wobbled 0.303 m standing paused)
MOVED_RECHECK_S = 5.0                # moved while paused: the robot read again this much later, resumed only if still paused
LIVE_UNDO_S = 60.0                   # a live "fell off" proven wrong this soon: before anyone could have put a tag back
ZERO_KEPT = 5                        # the manifest's "added": cleans that added no point, kept apart from ADDED_KEPT
JUDGE_V = 2                          # the rules that tell whether the tag rode a clean (TagWatch, the dock check). Up by one
#                                      when they change: earlier cleans can then be judged again (async_earlier)
EARLIER_BACKUP_S = 3600.0            # earlier cleans added one after another share the backup from before the first
ERROR_SAVE_S = 30.0                  # an error this long: the clean so far is saved (its dock may never come)
SAVE_EVERY_S = 180.0                 # ...as it is after each pause, and this often for the stills since
JUDGED_SINCE = (0, 38, 352)          # rules 1's first version; a clean recorded since carries its number from 0.38.354 on
# A position reported this soon after a Pause shows is where it stopped, and a status going back to cleaning for a
# moment is the old one still arriving (2026-12-15, the owner's P10: paused, cleaning, paused within 2 s, its place
# 0.53 m on in two steps; the reading was cut as "moved" 7 s in with nobody near it).
POSE_CATCHUP_S = 6.0
CATCHUP_STEP_M = 0.1                 # it was still stopping when its place moved this much in that time
RESUME_SHOW_S = 15.0                 # a resume shows by then, else one retry and as long again
RECOVER_WAIT_S = 600.0               # a resume refused, or a restart's robot not readable: tried this long
RECOVER_RETRY_S = 30.0
RECOVER_S = 180.0                    # a restart's pause found this late after its planned end is asked, not resumed
JOB_CHECK_S = 30.0                   # the job check this long after Cleaning is seen again
DOCK_HOUR = 3
DOCK_CHARGED_S = 1800.0              # the nightly reading only after this long on power
DOCK_LISTEN_S = 120.0
AFTER_DOCK_S = 60.0
NATURAL_MIN_POS = 3                  # a natural still: this many fresh positions...
NATURAL_STILL_S = 12.0               # ...within vi.WALK_STILL_M of the first, spanning this
# A room reading (the owner, 2026-12-22: "even on a small job like the pantry, 1 calibration point should be collected",
# then by form "Read as it cleans"): with robot.beacon.small_rooms on (off on every house until turned on), a small
# room's whole visit is one reading, recorded as a still with "room_read", with no stop and no command. His Pantry
# (3.5 m²) had a 2-minute mop job that stood still nowhere and had no room in its 30 % for a pause. Small: the room's
# outline is ROOM_READ_M2 or less, about the floor one survey spot stands for (robot_beacon_plan.SURVEY_M2, 5 m²) with
# room for an outline drawn a little generous: a pantry, a walk-in closet, a powder room or a laundry nook, never a
# bedroom.
ROOM_READ_M2 = 6.0
# A visit counts from ROOM_READ_MIN_S inside over ROOM_READ_MIN_POS positions: a robovac drives across a 2.5 m room in
# about 10 s, so 30 s is no passing through; a robovac read every ~3 s (a Dreame through Home Assistant) gives about 10
# positions by then, and as many polled samples a receiver, past the 8 the tag watch and the rx3 gate compare on; one
# read only at the 10 s tick gives 4. The Pantry's visit was about 2 minutes.
ROOM_READ_MIN_S = 30.0
ROOM_READ_MIN_POS = 4
# A visit ends only once it has been outside its room ROOM_OUT_S or more, over ROOM_OUT_POS fresh positions or more in a
# row: a place just past an edge is no exit. The owner's P10 reports a place that wobbles up to 0.27 m (2026-12-14),
# the link has an error of its own, and a mop job runs along the walls (review, 2026-12-22: his 2-minute Pantry job
# with two places 5 cm past its west edge kept 40 s of it). Two in a row, so one stray place never ends it at any read
# rate; 15 s, about a mop's run along a small room's wall, so a robovac read every ~3 s (a Dreame) is past it after 6
# places outside and one read at the 10 s tick after 3. A place at the dock counts as one outside. Places outside are
# none of the visit's, nor the packets heard while it was out, on a step out and back or after it left (_room_packets);
# its sampler runs on through a step outside, and on into the next small room where it went straight there.
ROOM_OUT_S = 15.0
ROOM_OUT_POS = 2
ROOM_READ_W = 0.5                    # a room reading's point weighs this share of the slider's weight (the owner's pick)
STATE_IDLE_S = 300.0                 # a Valetudo robot read this often with no outing open (for docked_since)
OWN_CONTEXTS = 50
SHUTDOWN_S = 10.0
TRACK_EVERY_S = 2.0
TRACK_MAX = 4000
PUBLISHED_MAX = 1500
CLEAN_GAP_MAX_S = 2.0 * vi.TICK_S    # cleaning time added between two observations at most (never overcounted)
FRAME_MIN_SAMPLES = 20
FRAME_SHARE = 0.8
FRAME_NEAR_M = 0.5
RESTART_NEAR_M = 0.5
SILENT_WINDOW_S = 120.0
ACT_WAIT_S = 20.0
ZONEISH = ("zone_cleaning", "segment_cleaning", "room_cleaning")
MAPPING = "mapping"                  # the mark's how for Map this floor (ws_robot_setup.py): its run is an outing
FRAME_RETRY_S = 60.0                 # a mapping run's frame not ok yet (its map still growing): checked again then...
FRAME_TRIES = 5                      # ...this many times at most, then its pauses end as any outing's do

EVENT_CALL_SERVICE = "call_service"              # homeassistant.const.EVENT_CALL_SERVICE
EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"  # homeassistant.const.EVENT_HOMEASSISTANT_STOP
ACTS = ("beacon_skip", "beacon_bypass", "beacon_unbypass", "beacon_tag_back")
CUTS = ("skip", "bypass", "off", "owner", "landed_on_return", "late_pause", "battery", "error", "addon", "moved",
        "not_paused", "restart", "unload", "link_off", "no_resume")
QUIET = ("outside", "mop", "bypassed", "short", "tag_off", "not_heard", "owner", "error", "frame", "resume_failed",
         "no_pause", "off", "no_pause_resume", "learning")


# ── the clock and Home Assistant's hooks (one seam each, so tests drive them) ─────────────────────────────────────

def _now() -> float:
    return time.time()


def _mono() -> float:
    return time.monotonic()


async def _sleep(s: float) -> None:
    await asyncio.sleep(s)


def _context():
    from homeassistant.core import Context  # noqa: PLC0415
    return Context()


def _track_state(hass, entity_ids: list[str], cb):
    from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415
    return async_track_state_change_event(hass, entity_ids, cb)


def _track_time(hass, cb):
    from homeassistant.helpers.event import async_track_time_change  # noqa: PLC0415
    return async_track_time_change(hass, cb, hour=DOCK_HOUR, minute=0, second=0)


def _listen(hass, event: str, cb, once: bool = False):
    bus = getattr(hass, "bus", None)
    fn = getattr(bus, "async_listen_once" if once else "async_listen", None)
    return fn(event, cb) if fn else None


def _shutdown_job(hass, cb):
    """Home Assistant's shutdown job: run before it cancels its background tasks (a reading is one) and before it fires
    homeassistant_stop, so a reading going is still there to be resumed. None where Home Assistant has none."""
    add = getattr(hass, "async_add_shutdown_job", None)
    if add is None:
        return None
    from homeassistant.core import HassJob  # noqa: PLC0415
    return add(HassJob(cb, "padspan_ha beacon shutdown"))


def _switch_on(hass) -> bool:
    """The house's Robot Vacuum Import switch (settings vacuum_import_enabled, off by default). With it off the Atlas
    shows no robot card, so no Skip and no Bypass: the program makes no pause then."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get("vacuum_import_enabled") is True


def _spawn(hass, coro, name: str):
    """A background task the way RunEngine makes one (the config entry's own, so Home Assistant ends it with PadSpan)."""
    entry = next(iter(getattr(getattr(hass, "config_entries", None), "async_entries", lambda d: [])(DOMAIN)), None)
    if entry is not None and hasattr(entry, "async_create_background_task"):
        return entry.async_create_background_task(hass, coro, name)
    if hasattr(hass, "async_create_background_task"):
        return hass.async_create_background_task(coro, name)
    return asyncio.get_running_loop().create_task(coro)


def _local(ts: float) -> datetime:
    """Home Assistant's own time zone."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).replace(microsecond=0).isoformat()


def _iso_ts(s: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except (TypeError, ValueError):
        return None


def _h8(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:8]


# ── pure helpers ──────────────────────────────────────────────────────────────────────────────────────────────

def _continued(before: dict | None, after: dict | None) -> bool | None:
    """Did the same job carry on (contracts §21.4.6)? None when its area or time was unknown before the pause."""
    b, a = before or {}, after or {}
    if not isinstance(b.get("area"), (int, float)) or not isinstance(b.get("time"), (int, float)):
        return None
    if a.get("status") not in ("cleaning", "returning", "docked"):
        return False
    # Heading home or at its dock, the task word follows the status (Dreame's returning or charging, Valetudo's
    # returning/none): only a robot cleaning again on another task has begun a new job.
    if a["status"] == "cleaning" and b.get("task") and a.get("task") and a["task"] != b["task"]:
        return False
    if isinstance(a.get("area"), (int, float)) and a["area"] < b["area"] - 0.01:
        return False
    if isinstance(a.get("time"), (int, float)) and a["time"] < b["time"]:
        return False
    return True


def _held(job: dict | None) -> bool:
    """The robot still holding its job where it stopped, so its own Start carries that job on: paused, or idle with
    the job resumable (Valetudo's flag resumable, where a robot left paused long goes idle)."""
    st = (job or {}).get("status")
    return st == "paused" or (st == "idle" and str((job or {}).get("task") or "").endswith("/resumable"))


def _bins(timed: dict[str, list[tuple[float, float]]], t0: float, top: float | None = None) -> dict[str, list[list]]:
    """Per receiver, one row a second from t0: [t, n, mean (0.1 dB), min, max], RSSI as the receiver gave it."""
    out: dict[str, list[list]] = {}
    for src, pairs in sorted((timed or {}).items()):
        by: dict[int, list[float]] = {}
        for t, rssi in pairs:
            dt = float(t) - t0
            if dt < 0 or (top is not None and dt > top):
                continue
            by.setdefault(int(dt), []).append(float(rssi))
        rows = [[s, len(v), round(statistics.fmean(v), 1), round(min(v)), round(max(v))] for s, v in sorted(by.items())]
        if rows:
            out[str(src)] = rows
    return out


def _adv_ms(timed: dict[str, list[tuple[float, float]]]) -> float | None:
    """The median gap between packets at the receiver with the most packets, in ms."""
    best = max((v for v in (timed or {}).values()), key=len, default=None)
    if not best or len(best) < 2:
        return None
    ts = sorted(float(t) for t, _r in best)
    return round(statistics.median(b - a for a, b in zip(ts, ts[1:])) * 1000.0, 1)


def _buffer_bins(readings: list[dict]) -> dict[str, list[list]]:
    """The buffer's samples (vacuum_import.tag_samples) as one bin a receiver."""
    out = {}
    for r in readings or []:
        v = [float(x) for x in r.get("rssi_samples") or []]
        if v:
            out[str(r["source"])] = [[0, len(v), round(statistics.fmean(v), 1), round(min(v)), round(max(v))]]
    return out


def _estimate(pc: Any, tag: str) -> dict | None:
    """PadSpan's own answer for the tag, read from the coordinator's last poll (pc.data) and nothing else: no
    confirmed-room memory, no pin (contracts §21.6.8). Beside it, for the stairs gate's test (house_shape.stairs_polls),
    the floor the room vote named that poll ("" none) and whether the gate was in use for the tag (pc.vote_floor)."""
    data = getattr(pc, "data", None)
    if not isinstance(data, dict) or not tag:
        return None
    # Its ble: key, else its address as an object's own, else among an object's all_addresses (device_heights.find,
    # as positions find a robovac's tag): an iBeacon is kept under ibeacon:<uuid>:<major>:<minor>:<address>, its
    # address there that same name and the tag's own only in all_addresses (the owner's P10 tag, 2026-11-29: no
    # estimate recorded at all, every polls list empty, so the scoreboard could never score it).
    found = DH.find(data, tag)
    if found is None:
        return None
    key, obj = found

    def num(k: str) -> float | None:
        v = obj.get(k)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    src = "knn" if obj.get("room_scores") else "spatial" if obj.get("x_m") is not None else None
    sm = obj.get("_source_rssi") if isinstance(obj.get("_source_rssi"), dict) else {}
    # The guess before a robot room correction moved it (robot_tighten.py), kept so the effect is measured exactly.
    fr = obj.get("tighten_from")
    fr = [float(fr[0]), float(fr[1])] if isinstance(fr, (list, tuple)) and len(fr) == 2 and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in fr) else None
    vote = (getattr(pc, "vote_floor", None) or {}).get(key) or ("", False)
    return {"x_m": num("x_m"), "y_m": num("y_m"), "floor_id": obj.get("floor_id") or None,
            "room": str(obj.get("room") or ""), "room_confidence": num("room_confidence"), "src": src,
            "age_s": num("age_s"), "smoothed": {str(k): round(float(v), 1) for k, v in sm.items()
                                                if isinstance(v, (int, float)) and math.isfinite(v)},
            **({"from": fr} if fr else {}), "vote": str(vote[0] or ""), "gated": bool(vote[1])}


def _truth(positions: list[tuple], lk: dict) -> dict:
    """The mean of the positions seen, their spread (largest distance from the mean) and drift (first to last)."""
    xs = [p[1] for p in positions]
    ys = [p[2] for p in positions]
    if not xs:
        return {"x_m": None, "y_m": None, "spread_m": None, "drift_m": None, "positions": 0, "a0": None, "a1": None}
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    return {"x_m": round(mx, 3), "y_m": round(my, 3),
            "spread_m": round(max(math.hypot(x - mx, y - my) for x, y in zip(xs, ys)), 3),
            "drift_m": round(math.hypot(xs[-1] - xs[0], ys[-1] - ys[0]), 3), "positions": len(xs),
            "a0": positions[0][3], "a1": positions[-1][3]}


def _dock_xy(lk: dict | None) -> tuple[float, float] | None:
    d = (lk or {}).get("dock")
    if isinstance(d, dict) and isinstance(d.get("x_m"), (int, float)) and isinstance(d.get("y_m"), (int, float)):
        return float(d["x_m"]), float(d["y_m"])
    return None


ADDED_KEPT = 20                      # the manifest's "added": this many cleans whose points were taken out again
LIVE_KEPT = 400                      # ...and this many with points in calibration, so each one's Undo stays
ROWS_LIVE = 40                       # the card's rows: the newest cleans, and up to this many with points in calibration
SAME_SPOT_M = 0.005                  # a calibration point this near a reading of its clean is that reading's (_paired)
# Why a reading of a clean did or did not become a point, for the robot's card (2026-12-14: a clean of 57 readings that
# added none showed nothing at all): added, covered (a point already lies close: vacuum_use.decide_stop), survey (a
# test spot, kept for scoring), fell_off (the clean showed its tag come off), said_off (the owner answered No to "is the
# tag still on?", asked until 2026-12-15: his answer, never offered to add), tag (held back by an earlier version as "not
# proven": the tag counts as on since 2026-12-15, so only an older clean's row has it, and the card offers to add them:
# async_earlier), level (a still on Light or Medium), waiting (the backup before it failed: tried again), drift, rx3, and
# checks (any other gate).
POINT_WHY = ("added", "covered", "survey", "fell_off", "said_off", "tag", "level", "waiting", "drift", "rx3", "checks")


def _kept(added_by: dict) -> dict:
    """The manifest's "added" pruned: the newest LIVE_KEPT cleans with points in calibration (their Undo, and their
    spots' shares through clean_owners), the newest ADDED_KEPT whose points were taken out again, and the newest
    ZERO_KEPT that added none (shown with their reasons)."""
    def at(k: str) -> str:
        return str((added_by[k] or {}).get("at") or "")
    kinds: dict[str, list[str]] = {"live": [], "undone": [], "zero": []}
    for k in sorted((k for k, v in added_by.items() if isinstance(v, dict)), key=at):
        v = added_by[k]
        kinds["zero" if not int(v.get("n") or 0) > 0 else "undone" if v.get("undone") else "live"].append(k)
    keep = {*kinds["live"][-LIVE_KEPT:], *kinds["undone"][-ADDED_KEPT:], *kinds["zero"][-ZERO_KEPT:]}
    return {k: v for k, v in added_by.items() if k in keep}


def _paired(points: list[dict], recs: list[dict], first: set[str]) -> dict[str, str]:
    """Each reading's own calibration point, by its place: {reading id: point id}, within SAME_SPOT_M, the nearest
    first, one point a reading and one reading a point (review of 0.38.355: two readings 3 mm apart both took one point,
    and the card counted two). The readings in `first`, known to have made a point, are paired before the others."""
    near = []
    for r in recs:
        tr = r.get("truth") or {}
        if not isinstance(tr.get("x_m"), (int, float)) or not isinstance(tr.get("y_m"), (int, float)):
            continue
        rid = str(r.get("id"))
        for p in points:
            if isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float)):
                d = math.hypot(float(p["x_m"]) - float(tr["x_m"]), float(p["y_m"]) - float(tr["y_m"]))
                if d < SAME_SPOT_M:
                    near.append((rid not in first, d, rid, str(p.get("id"))))
    out: dict[str, str] = {}
    for _later, _d, rid, pid in sorted(near):
        if rid not in out and pid not in out.values():
            out[rid] = pid
    return out


def _entry(entry: Any, mine: list[dict], labelled: list[dict]) -> dict:
    """A clean's entry in the manifest's "added", with the points calibration has labelled as its own that the entry
    does not know: PadSpan stopped before the entry was saved, or a restart dropped it (until 2026-12-15). Each is its
    reading's, by its place (_paired): it never goes in twice, and its Undo is back."""
    was = dict(entry) if isinstance(entry, dict) else {}
    if was.get("undone") or not labelled:
        return was
    pts = set(was.get("pts") or [])
    new = set(_paired(labelled, mine, pts)) - pts
    return {**was, "pts": sorted(pts | new), "recs": sorted({*(was.get("recs") or []), *new}),
            "n": int(was.get("n") or 0) + len(new)} if new else was


def _waiting(entry: dict | None) -> bool:
    """A clean with readings that can become points and have not for want of a backup, or of calibration loaded."""
    return isinstance(entry, dict) and not entry.get("undone") and int((entry.get("why") or {}).get("waiting") or 0) > 0


def _why_counts(why: dict[str, str]) -> dict[str, int]:
    """How many readings for each word of POINT_WHY, in its order."""
    return {w: n for w in POINT_WHY if (n := sum(1 for v in why.values() if v == w))}


def clean_owners(hass) -> list[dict]:
    """The program's cleans that added calibration points, as owners for vacuum_use's spot groups ({"id", "undone",
    "beacon"} each, from the loaded manifest's "added"; none before it loads): a room run and a clean visiting one
    spot share it, and an Undo of either weighs the other's visits again. Never raises."""
    try:
        st = hass.data.get(DOMAIN, {}).get(DATA_STORE)
        man = getattr(st, "data", None) or {}
        return [{"id": str(k), "undone": bool(v.get("undone")), "beacon": True}
                for k, v in (man.get("added") or {}).items() if isinstance(v, dict) and int(v.get("n") or 0) > 0]
    except Exception:  # noqa: BLE001
        _quiet_error("robot_beacon:clean_owners")
        return []


DOCK_REF_DAYS = 7.0                  # the fell-off dock check compares with a night reading at most this old


def pause_stop(rec: dict, top: float = PAUSE_S, place: tuple[float, float] | None = None) -> dict | None:
    """A pause (or dock) record as a stop vacuum_use takes (vacuum_use.stop_record): where the robot stood, and each
    receiver's readings, one sample a second (its bin's mean) from S.RAW_FROM_S to `top` s; a reading from the sample
    buffer is its one bin, each packet of it a sample. None without a place (place: one to use instead)."""
    tr = rec.get("truth") or {}
    x, y = tr.get("x_m"), tr.get("y_m")
    if place is not None and (not isinstance(x, (int, float)) or not isinstance(y, (int, float))):
        x, y = place
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    rd = rec.get("readings") or {}
    buffer = rd.get("sampler") == "buffer" or rec.get("kind") == "still"      # a still's readings are one bin (S._one_bin)
    reads = []
    for src, rows in sorted((rd.get("rx") or {}).items()):
        ok = [r for r in rows or () if isinstance(r, (list, tuple)) and len(r) >= 3 and r[1]]
        if buffer:
            vals = [float(r[2]) for r in ok for _i in range(min(int(r[1]), vu.STOP_SAMPLES_KEPT))]
        else:
            vals = [float(r[2]) for r in ok if S.RAW_FROM_S <= float(r[0]) <= top]
        if vals:
            reads.append({"source": str(src), "rssi_samples": vals})
    if not reads:
        return None
    rb_ = rec.get("robot") or {}
    t0 = rb_.get("settled") if isinstance(rb_.get("settled"), (int, float)) else rec.get("ts")
    return vu.stop_record(float(x), float(y), str(tr.get("floor_id") or ""), str(tr.get("room") or ""),
                          _iso(float(t0 or 0.0)), _iso(float(rec.get("ts") or 0.0)), reads, tr.get("a0"),
                          str(tr.get("map_id") or ""))


def pause_off_m(rec: dict) -> float | None:
    """How far PadSpan's own answer for the tag (S.published) was from where the robot stood while it was read:
    math.inf on another floor, None with no answer."""
    ans = S.published(rec)
    if ans is None:
        return None
    if ans.get("floor_id") != (rec.get("truth") or {}).get("floor_id"):
        return math.inf
    return float(S.score(rec, ans)["err_m"])


def _as_watched(rec: dict) -> dict | None:
    """A recorded reading as the tag watch takes it (_watch). A still is kept as one bin a receiver (how many, mean,
    least, most): its samples are spread evenly over its least to most again, about its mean. About the middle of least
    and most, until 2026-12-15, one far-off packet moved a receiver by 2 dB or more in 18 of 100 (the owner's records),
    so a clean judged again read otherwise than it had live."""
    if rec.get("kind") != "still":
        return pause_stop(rec, top=math.inf)
    tr, reads = rec.get("truth") or {}, []
    if not isinstance(tr.get("x_m"), (int, float)) or not isinstance(tr.get("y_m"), (int, float)):
        return None
    for src, rows in sorted(((rec.get("readings") or {}).get("rx") or {}).items()):
        vals = [float(r[2]) + (float(r[4]) - float(r[3])) * ((i + 0.5) / int(r[1]) - 0.5) for r in rows or ()
                if isinstance(r, (list, tuple)) and len(r) >= 5 and r[1] for i in range(int(r[1]))]
        if vals:
            reads.append({"source": str(src), "rssi_samples": vals[:vu.STOP_SAMPLES_KEPT]})
    return vu.stop_record(float(tr["x_m"]), float(tr["y_m"]), str(tr.get("floor_id") or ""), str(tr.get("room") or ""),
                          "", "", reads) if reads else None


def judge(readings: list[dict], nights: list[dict] | tuple = ()) -> tuple[dict[str, str], bool]:
    """A recorded clean's readings (pause, still and after-clean dock records) through the tag watch again, as the clean
    itself did it (_watch, _dock_check, _tag_words): the tag's word for each pause and still, and whether the tag came
    off. nights: the night dock readings its dock check may compare with. The check through the drive (LiveWatch) keeps
    no readings, so it has no say here. Pure."""
    watch, known = vu.TagWatch(), None
    mine = sorted((r for r in readings if r.get("kind") in ("pause", "still", "dock")), key=lambda r: float(r.get("ts") or 0))
    for r in mine:
        stop = _as_watched(r)
        if stop is None:
            continue
        stop["rec"] = r.get("id")
        off = (watch.add(stop) if r.get("kind") == "pause" else watch.probe(stop))[2]
        if r.get("kind") == "dock" and nights:
            night = max(nights, key=lambda n: float(n.get("ts") or 0))
            ref = pause_stop(night, top=math.inf, place=(stop["x_m"], stop["y_m"]))
            off = off or (ref is not None and vu.dropped(ref, stop))
        if off and known is None:
            known = _known(watch)
    return _tag_words([str(r.get("id")) for r in mine if r.get("kind") != "dock"], known), known is not None


def _known(watch: vu.TagWatch) -> list[str]:
    """The readings known to be taken with the tag on when a clean showed it had come off, fixed then: no reading from
    after it may become so by later ones, once someone has put the tag back."""
    return [str(s["rec"]) for s in watch.riding() if s.get("rec")]


def _tag_words(ids: list[str], known: list[str] | None, out: list[str] | tuple = ()) -> dict[str, str]:
    """The tag's word for a clean's readings: "proven", it counts, the tag counting as on (the owner, 2026-12-15: "Why do
    you keep thinking you dropped the beacon"); "left_out" for one there is evidence against: not among `known`, in a
    clean that showed it come off (None: it did not), or in `out`, read while the last clean's alarm still stood."""
    return {rid: "left_out" if rid in out or (known is not None and rid not in known) else "proven" for rid in ids}


def _on_at(o: dict) -> dict:
    """{"on_at": ...} for a clean begun under the last clean's standing alarm (None: never shown or said back on during
    it; else when it was, _back_on), {} for any other: its records say from when its drive may be used (S.drive_rule)."""
    return {"on_at": o.get("on_at")} if "on_at" in o else {}


def judged_by(outing: dict) -> int:
    """The rules a recorded clean's tag was judged by (JUDGE_V); 0: rules from before they had a number."""
    if isinstance(outing.get("judged"), int):
        return outing["judged"]
    nums = re.findall(r"\d+", str((outing.get("versions") or {}).get("padspan") or ""))[:3]
    return 1 if len(nums) == 3 and tuple(int(n) for n in nums) >= JUDGED_SINCE else 0


def beacon_for(vs: vi.VacuumStore) -> BeaconEngine:
    """The store's one engine (as vacuum_moving.moving_for)."""
    bk = getattr(vs, "_beacon", None)
    if bk is None:
        bk = vs._beacon = BeaconEngine(vs)
    return bk


def held_out_cells(hass, man: dict) -> dict[str, list]:
    """The robovac's held-out survey cells by floor, as its program uses them (survey_kept: the house's cells, set aside
    alike for every robovac of it): what nothing that learns may learn from (robot_beacon_score.held_out), asked by the
    signal map and the robot room corrections. Every cell where no robovac is loaded to say which are set aside."""
    from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
    b = next((beacon_for(vs) for vs in loaded(hass)), None)
    cells = man.get("survey") if isinstance(man.get("survey"), dict) else {}
    return {str(fl): list(b.survey_kept(cs or [], str(fl)) if b is not None else cs or []) for fl, cs in cells.items()}


# ── the engine ────────────────────────────────────────────────────────────────────────────────────────────────

def beacon_cfg(vs: vi.VacuumStore) -> dict:
    """The Beacon program's settings in a robot's store (robot.beacon), or {}. No I/O."""
    b = (vs.data.get("robot") or {}).get("beacon")
    return b if isinstance(b, dict) else {}


def tag_is_off(vs: vi.VacuumStore) -> bool:
    """The "tag came off" alarm stands (robot.beacon.tag_off): until a clean proves the tag back on or "It's back on"
    is pressed, it is not on the robot. No I/O."""
    return isinstance(beacon_cfg(vs).get("tag_off"), dict)


class BeaconEngine:
    """The program on one install: its outing, its reading, its listeners."""

    def __init__(self, vs: vi.VacuumStore) -> None:
        self.vs, self.hass = vs, vs.hass
        self.o: dict | None = None             # the open outing, in memory (robot.beacon.outing_open is saved)
        # Outings closed whose write-up is still going (_finish_outing: the dock reading, the record, the floor reached
        # and survey cells, the points), by id: busy for a floor's move as much as an open one (floor_stack._running).
        self.closing: set[str] = set()
        self.r: dict | None = None             # the reading going
        self.stuck: dict | None = None         # a reading that ended with the robot not resumed
        self._task = None
        self._side: set = set()                # recovery, dock readings and outings being written
        self._unsubs: list = []                # while on
        self._outing_unsubs: list = []         # while an outing is open
        self._stop_unsub = None
        self._recovered = False
        self._deciding = False
        self._earlier_backed = -math.inf       # when calibration was last backed up before an earlier clean's points
        self._rows_settled = False             # the cleans' rows an earlier version wrote looked at (_settle_rows)
        self._own: list = []                   # the program's own context ids, the last OWN_CONTEXTS
        self._pose: dict | None = None
        self._moves: list[tuple[float, float, float]] = []
        self._job: dict | None = None
        self._job_t = 0.0
        self._docked_since: float | None = None
        self._prev_clean_t: float | None = None
        self._still: dict | None = None
        self._room: dict | None = None          # a small room's visit going (a room reading, _room_step)
        self._payload: Any = None
        self._dock_busy = False
        self._dock_r: dict | None = None
        self._live: dict | None = None          # the live fell-off check's window going (vacuum_use.LiveWatch)

    # ── settings ──────────────────────────────────────────────────────────────

    def cfg(self) -> dict:
        return beacon_cfg(self.vs)

    def _cfgw(self) -> dict:
        robot = self.vs.data.setdefault("robot", {"url": ""})
        if not isinstance(robot.get("beacon"), dict):
            robot["beacon"] = {}
        return robot["beacon"]

    @property
    def on(self) -> bool:
        return self.cfg().get("on") is True

    def _tag(self) -> str:
        return str((self.vs.data.get("walker") or {}).get("tag") or "").strip().upper()

    def _link(self) -> dict | None:
        lk = self.vs.data.get("link")
        if self.vs.link_on() and isinstance(lk, dict) and isinstance(lk.get("to_m"), list) and len(lk["to_m"]) == 6:
            return lk
        return None

    def _drv(self) -> vr.RobotDriver:
        return vr.driver_for(self.hass, self.vs)

    def _run_busy(self) -> bool:
        eng = vr.engine_now(self.hass, self.vs)
        return bool(eng is not None and (eng.running or getattr(eng, "_starting", False)))

    def _ctx(self):
        c = _context()
        self._mine(c)
        return c

    def _mine(self, c) -> None:
        cid = getattr(c, "id", None)
        if cid is not None:
            self._own = (self._own + [cid])[-OWN_CONTEXTS:]

    def _pc(self):
        return self.hass.data.get(DOMAIN, {}).get("presence_coordinator")

    def _rooms_flat(self) -> dict:
        fab = self.hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        return fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}

    def _loaded_store(self) -> BS.BeaconStore | None:
        st = self.hass.data.get(DOMAIN, {}).get(DATA_STORE)
        return st if isinstance(st, BS.BeaconStore) else None

    def _allowed(self) -> bool:
        """The Robot vacuum add-on, and the house's Robot Vacuum Import switch."""
        return vi.licensed(self.hass) and _switch_on(self.hass)

    def holding(self) -> bool:
        """A program pause is open: the walker makes no point of it (contracts §21.6.9)."""
        return self.r is not None or bool(self.cfg().get("open"))

    # ── lifecycle ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """From VacuumStore.start(): the stop listener, once per run the restart recovery, and while on the
        listeners and the 03:00 timer. Never raises into the store."""
        try:
            if self._stop_unsub is None:
                # Home Assistant cancels its background tasks, a reading among them, before it fires
                # homeassistant_stop: its shutdown job runs before either (the stop event where it has none).
                self._stop_unsub = _shutdown_job(self.hass, self._on_ha_stop) or _listen(
                    self.hass, EVENT_HOMEASSISTANT_STOP, self._on_ha_stop, once=True)
            # The robot's room corrections (robot_tighten.py; their own switch, on or off whatever this one is).
            RT.on_start(self.hass, self.vs)
            if not self._recovered:
                self._recovered = True
                b = self.cfg()
                if b.get("open") or b.get("outing_open"):
                    self._side_task(self._async_recover(), "padspan_ha beacon restart recovery")
            if self.on:
                self._register()
                self._side_task(self._async_load(), "padspan_ha beacon store")
        except Exception:  # noqa: BLE001 — the program's trouble never stops the store
            _quiet_error("robot_beacon:start")

    async def _async_load(self) -> None:
        """The store, loaded while the program is on."""
        try:
            await BS.store_for(self.hass)
        except Exception:  # noqa: BLE001 — loaded again on the first record
            _quiet_error("robot_beacon:load")

    def cancel(self) -> None:
        """From VacuumStore.stop(): listeners off; a reading going is resumed (its own task sends it)."""
        try:
            self._unregister()
            self._drop_still()
            self._drop_room()
            self._live_drop()                                    # the live check's sampler stops with it
            if self.o is not None:                               # its file keeps what was heard up to here
                self._stop_sampler({"sampler": self.o.get("signal")})
            unsub, self._stop_unsub = self._stop_unsub, None     # a reload makes a new engine, with its own
            if callable(unsub):
                unsub()
            if self.r is not None and not self.r.get("end"):
                self.r["end"] = ("unload", True, None)
        except Exception:  # noqa: BLE001 — stopping goes on regardless
            _quiet_error("robot_beacon:cancel")

    async def async_shutdown(self) -> None:
        """PadSpan unloading, or Home Assistant stopping: a reading going is resumed (10 s at most), its record written
        while the outing is open (10 s more at most), the outing written. A reading that ended with no resume sent (one
        cancelled, one whose resume failed) leaves robot.beacon.open saved: the next start recovers it."""
        r = self.r
        if r is not None:
            if not r.get("end"):
                r["end"] = ("unload", True, None)
            try:
                await asyncio.wait_for(r["resumed_ev"].wait(), SHUTDOWN_S)
                await asyncio.wait_for(r["done"].wait(), SHUTDOWN_S)
            except asyncio.TimeoutError:
                pass
            if r.get("resume_ok"):
                b = self.cfg()
                if isinstance(b.get("open"), dict) and b["open"].get("rec") == r["id"] and not self.stuck:
                    b["open"] = None
                    await self.vs.async_save()
        if self.o is not None:
            await self._finish_outing(self._close_outing("unload"), "unload")
        self._unregister()
        for t in list(self._side) + ([self._task] if self._task else []):
            if t is not None and not t.done():
                t.cancel()

    async def _on_ha_stop(self, _event=None) -> None:
        self._stop_unsub = None                          # it has run: nothing is left to remove
        if self.cfg().get("open") or self.r is not None:
            await self.async_shutdown()

    def _side_task(self, coro, name: str):
        t = _spawn(self.hass, coro, name)
        if t is not None and hasattr(t, "add_done_callback"):
            self._side.add(t)
            t.add_done_callback(self._side.discard)
        return t

    def _register(self) -> None:
        if self._unsubs:
            return
        hass = self.hass
        self._unsubs.append(_track_time(hass, self._cb(self._on_dock_time)))
        lk = self.vs.data.get("link") if isinstance(self.vs.data.get("link"), dict) else {}
        ent = str((self.vs.data.get("robot") or {}).get("entity") or "")
        if lk.get("read") == "camera_attrs" and not vr.robot_base(self.vs):
            ids = [i for i in (ent if ent.startswith("vacuum.") else "", str(lk.get("ref") or "")) if i]
            if ids:
                self._unsubs.append(_track_state(hass, ids, self._cb(self._on_state)))

    def _unregister(self) -> None:
        for u in self._unsubs + self._outing_unsubs:
            if callable(u):
                u()
        self._unsubs, self._outing_unsubs = [], []

    def _cb(self, fn):
        """A listener callback that never raises into Home Assistant's dispatch, marked as Home Assistant's own
        callback: an unmarked one is run in a worker thread, where the tasks it makes are refused."""
        from homeassistant.core import callback  # noqa: PLC0415

        def run(*a: Any) -> None:
            try:
                fn(*a)
            except Exception:  # noqa: BLE001 — one bad event is no reason to stop listening
                _quiet_error("robot_beacon:event")
        return callback(run)

    def _soon(self, coro) -> None:
        if hasattr(self.hass, "async_create_task"):
            self.hass.async_create_task(coro)
        else:
            asyncio.get_running_loop().create_task(coro)

    # ── what comes in ────────────────────────────────────────────────────────

    async def async_after_tick(self, m: tuple[float, float], lk: dict, spot: dict, payload: Any) -> None:
        """From VacuumStore.async_tick: the spot just read. Returns at once while the program is off."""
        if not self.on:
            if self.stuck is not None:                # B2: a stuck reading clears once the robot is seen going
                job = await self._read_job(True)
                if job is not None:
                    self._unstick(job)
            return
        self._payload = payload
        await self._observe(m, spot, lk, tick=True, fresh=lk.get("read") == "url")

    def _on_state(self, event: Any) -> None:
        if self.on:
            self._soon(self._observe_event())

    async def _observe_event(self) -> None:
        lk = self._link()
        if lk is None or not self._allowed():
            return
        payload = await self.vs.async_read_payload(lk)
        spot = vi.robot_spot(lk.get("format") or "", payload)
        if spot:
            await self._observe(vi._apply(lk["to_m"], spot["x"], spot["y"]), spot, lk, tick=False, fresh=True)

    def _on_poll(self) -> None:
        """The coordinator's poll: PadSpan's published answer for the tag (unpinned)."""
        est = _estimate(self._pc(), self._tag())
        if est is None:
            return
        now = _now()
        if self.o is not None and len(self.o["published"]) < PUBLISHED_MAX:
            self.o["published"].append([round(now - self.o["t_start"], 1), est["x_m"], est["y_m"], est["floor_id"],
                                        est["room"], est["src"], est["age_s"], est["vote"], int(est["gated"])])
        self._poll_into(self.r, est, now)

    def _on_dock_poll(self) -> None:
        """The coordinator's poll during a dock reading (its own listener: the outing's is gone by then)."""
        self._poll_into(self._dock_r, _estimate(self._pc(), self._tag()), _now())

    @staticmethod
    def _poll_into(r: dict | None, est: dict | None, now: float) -> None:
        if r is not None and est is not None and r.get("settled") and not r.get("resume_sent"):
            t = round(now - r["settled"], 1)
            # The ninth field: the guess before a robot room correction moved it, else None. The tenth and eleventh:
            # the floor the room vote named ("" none) and 1 where the stairs gate was in use for the tag, else 0
            # (house_shape.stairs_polls).
            r["polls"].append([t, est["x_m"], est["y_m"], est["floor_id"], est["room"], est["room_confidence"],
                               est["src"], est["age_s"], est.get("from"), est.get("vote") or "", int(bool(est.get("gated")))])
            r["psm"].append([t, est["smoothed"]])

    def _on_call(self, event: Any) -> None:
        start = (getattr(event, "data", None) or {}).get("service") == "start"
        if self.foreign(event) and not (start and self._after_error()):
            self._foreign()

    def foreign(self, event: Any) -> bool:
        """A Home Assistant service call on the robot whose context is not the program's: someone else's command."""
        d = getattr(event, "data", None) or {}
        drv = self._drv()
        ent = getattr(drv, "entity_id", "")
        plat = str((getattr(drv, "prof", None) or {}).get("platform") or "")
        if not ent or d.get("domain") not in ("vacuum", plat):
            return False
        sd = d.get("service_data") or {}
        ids = sd.get("entity_id")
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        return ent in ids and getattr(getattr(event, "context", None), "id", None) not in self._own

    def note_sent(self, action: str, how: str | None = None, preset_id: str | None = None) -> None:
        """One of PadSpan's own controls was sent. A start marks the clean as PadSpan's (§21.5); anything else, or a
        start with an outing open, is someone else's command (§21.6.6), unless that outing opened from this very start
        (ADOPT_S)."""
        o = self.o
        if action in ("preset", "start") and o is not None and o["by"] == "outside" and self.r is None \
                and not o["pauses"] and _now() - o["t_start"] <= ADOPT_S:
            self._adopt(o, how or "card", preset_id)
            return
        if action == "preset" or (action == "start" and self.o is None):
            self.vs._beacon_mark = {"how": how or "card", "preset": preset_id, "at": _now()}
            if action == "start":
                return
        if (self.o is not None or self.r is not None) and not (action == "start" and self._after_error()):
            self._foreign()

    def _after_error(self) -> bool:
        """The clean stands on an error, or did until just now: a Start then goes on with it, and so do its readings."""
        o = self.o
        return o is not None and (o["error_since"] is not None or _now() - o["error_end"] <= ADOPT_S)

    def _adopt(self, o: dict, how: str, preset: str | None) -> None:
        """The outing just opened as someone else's is PadSpan's own clean (note_sent, ADOPT_S)."""
        self.vs._beacon_mark = None
        o.update({"by": "padspan", "how": how, "preset": preset, "key": f"{how}:{preset or ''}",
                  "rooms": self._preset_rooms(preset) if how in ("rooms", "zones") else []})
        if how in ("rooms", "zones"):
            o["scope"] = "rooms"
        elif how in ("full", "card"):
            o["scope"] = "house"
        if o.get("quiet") == "outside":
            o["quiet"] = None
        if "outside" in o["skips"]:
            o["skips"].remove("outside")
        op = self._cfgw().get("outing_open")
        if isinstance(op, dict) and op.get("id") == o["id"]:
            op.update({"by": "padspan", "how": how, "preset": preset, "rooms": list(o["rooms"])})
            self._side_task(self.vs.async_save(), "padspan_ha beacon adopt")

    def _foreign(self) -> None:
        r = self.r
        if r is not None and r.get("phase") in ("send", "settle", "listen") and not r.get("end"):
            r["end"] = ("owner", False, None)
        if self.o is not None:
            self._stop(self.o, "owner")

    # ── observing ────────────────────────────────────────────────────────────

    def _sample(self, now: float, m: tuple[float, float], spot: dict, fresh: bool) -> bool:
        x, y = float(m[0]), float(m[1])
        a = spot.get("a") if isinstance(spot.get("a"), (int, float)) else None
        seq = spot.get("seq")
        p = self._pose
        changed = p is None or (seq is not None and seq != p.get("seq")) or math.hypot(x - p["x"], y - p["y"]) > 1e-6
        fresh = bool(fresh or changed)
        self._pose = {"x": x, "y": y, "a": a, "seq": seq, "t": now,
                      "fresh_t": now if fresh else (p or {}).get("fresh_t", now)}
        if not fresh:
            return False
        self._moves = [mv for mv in self._moves if now - mv[0] <= 2 * MOVING_S] + [(now, x, y)]
        for r in (self.r, getattr(self, "_dock_r", None)):
            if r is not None and r.get("settled") and not r.get("resume_sent"):
                r["positions"].append((now, round(x, 3), round(y, 3), a))
        o = self.o
        if o is not None:
            tr = o["track"]
            if len(tr) < TRACK_MAX and (not tr or now - o["t_start"] - tr[-1][0] >= TRACK_EVERY_S):
                tr.append([round(now - o["t_start"], 1), round(x, 3), round(y, 3), a])
        return True

    async def _read_job(self, tick: bool) -> dict | None:
        drv = self._drv()
        now = _now()
        if isinstance(drv, vr.ValetudoRestDriver):
            if not drv.base or not tick:
                return None
            mark = getattr(self.vs, "_beacon_mark", None)
            busy = self.o is not None or self.r is not None or self.stuck is not None or (
                isinstance(mark, dict) and now - mark["at"] <= MARK_TTL_S)
            if not busy and self._job is not None and now - self._job_t < STATE_IDLE_S:
                return None
        try:
            return await drv.beacon_job()
        except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError):
            return None

    def _dock_track(self, now: float, job: dict) -> None:
        if job.get("status") == "docked" and job.get("on_power") is True:
            self._docked_since = self._docked_since or now
        else:
            self._docked_since = None

    def _kind_ok(self, job: dict | None) -> bool:
        """A clean; or a mapping run PadSpan started: the outing open is one (its how "mapping"), or, with none open,
        Map this floor's mark is fresh (note_sent with how "mapping"). Any other mapping run is never an outing."""
        kind = (job or {}).get("kind")
        if kind == "clean":
            return True
        if kind != "mapping":
            return False
        if self.o is not None:
            return self.o.get("how") == MAPPING
        mark = getattr(self.vs, "_beacon_mark", None)
        return isinstance(mark, dict) and mark.get("how") == MAPPING and _now() - float(mark.get("at") or 0) <= MARK_TTL_S

    def _cleaning_now(self, job: dict | None, pos: tuple[float, float] | None, lk: dict | None) -> bool:
        """Gate 8 (until the §17 derived status lands: then derived["state"] == "cleaning"): cleaning a clean job (or
        PadSpan's mapping run, _kind_ok), 0.6 m or more from the dock, and moved more than vi.WALK_STILL_M within the
        last 30 s."""
        if not job or job.get("status") != "cleaning" or not self._kind_ok(job) or pos is None:
            return False
        d = _dock_xy(lk)
        if d is None or math.dist(pos, d) < DOCK_NEAR_M:
            return False
        now = _now()
        return any(now - t <= MOVING_S and math.hypot(x - pos[0], y - pos[1]) > vi.WALK_STILL_M for t, x, y in self._moves)

    async def _observe(self, m: tuple[float, float], spot: dict, lk: dict, *, tick: bool, fresh: bool) -> None:
        hass, now = self.hass, _now()
        if not self.on:
            return
        if self.vs.link_on():
            vi.count_event_daily(hass, "robot_dwell:on")
        if not self._allowed():
            return
        new = self._sample(now, m, spot, fresh)
        job = await self._read_job(tick)
        if (self.vs.data.get("link") or {}).get("to_m") != lk.get("to_m"):
            # The link m was worked out through changed since (a floor moved under it while the tick saved, the payload
            # or the job was read): m is in the frame the house left, so nothing of it is counted, opened or recorded.
            return
        if job is None:
            # Between reads (a Valetudo robot's camera-less ticks, a read lost): the last one while it is recent.
            if self.o is None or self._job is None or now - self._job_t > 1.5 * vi.TICK_S:
                return
            job = self._job
        else:
            self._job, self._job_t = job, now
            self._dock_track(now, job)
        pos = (self._pose["x"], self._pose["y"])
        if self.r is not None:
            # The reading's own loop reads the robot; during its job check the clean goes on, and so does its clock.
            if self.r.get("phase") == "check" and self.o is not None:
                self._count_cleaning(now, job, pos, lk)
            self._live_drop(keep_watch=True)            # a window never spans a pause: the robot stood still
            if self.o is not None:
                self._signal_step(self.o, now)
            return
        if self.stuck is not None:
            self._unstick(job)
        if job.get("status") == "cleaning":
            self._close_pause_time(now)
        if self.o is None:
            if job.get("status") == "cleaning" and self._kind_ok(job) and not self._run_busy() \
                    and self._link() is not None:
                await self._open_outing(job, lk, now)
            if self.o is None:
                return
        ended = self._end_word(job, now)
        if ended:
            room = self._room_end()                        # a small room's visit the clean ended in: written first
            self._side_task(self._finish_outing(self._close_outing(ended), ended, room), "padspan_ha beacon outing")
            return
        self._account(now, job, pos, lk, new)
        self._signal_step(self.o, now)
        self._live_step(now, job, lk)
        await self._decide(now, job, lk, spot)

    def _unstick(self, job: dict) -> None:
        """A stuck reading: cleared once the robot is seen no longer holding its job (_held): going again, heading home,
        docked or idle (no_resume, which an error keeps too), or anything else (restart). Its Resume would start a new
        clean then."""
        st = self.stuck
        if not _held(job) and (st["why"] == "restart" or job.get("status") not in ("error", None)):
            self.stuck = None
            self._side_task(self._clear_open(cut="restart" if st["why"] == "restart" else None),
                            "padspan_ha beacon clear")

    def _end_word(self, job: dict, now: float) -> str | None:
        o = self.o
        if self._run_busy():
            return "run"
        st = job.get("status")
        if st in ("docked", "idle"):
            if job.get("active") is False:
                return st
            if job.get("active") is None:
                o["idle_since"] = o.get("idle_since") or now
                if now - o["idle_since"] >= OUTING_END_S:
                    return st
            return None
        o["idle_since"] = None
        return None

    def _count_cleaning(self, now: float, job: dict, pos: tuple[float, float], lk: dict) -> None:
        """cleaning_s grows only between two observations that both saw Cleaning (never overcounted)."""
        cleaning = self._cleaning_now(job, pos, lk)
        if cleaning and self._prev_clean_t is not None:
            self.o["cleaning_s"] += min(now - self._prev_clean_t, CLEAN_GAP_MAX_S)
        self._prev_clean_t = now if cleaning else None

    def _account(self, now: float, job: dict, pos: tuple[float, float], lk: dict, new: bool) -> None:
        o = self.o
        self._count_cleaning(now, job, pos, lk)
        if job.get("status") == "error":
            if o.get("error_since") is None:
                o["error_since"], o["error_saved"] = now, False              # this error's own: saved for it or not
                self._stop(o, "error")
                if self._skip_once(o, "error"):
                    vi.count_event(self.hass, "robot_dwell:skip_error")
            elif not o["error_saved"] and now - o["error_since"] >= ERROR_SAVE_S:
                o["error_saved"] = True
                self._side_task(self._save_so_far(o, at_error=True), "padspan_ha beacon save at an error")
        elif o.get("error_since") is not None and job.get("status") == "cleaning":
            # Cleaning again: the error was seen to, so the same clean's readings go on (2026-12-15).
            o["error_since"], o["error_end"] = None, now
            for k in ("stopped", "quiet"):
                if o.get(k) == "error":
                    o[k] = None
            if self._skip_once(o, "went_on"):
                vi.count_event(self.hass, "robot_dwell:error_went_on")
        if len(o["stills"]) > o["saved_stills"] and now - o["saved_at"] >= SAVE_EVERY_S:
            o["saved_at"] = now
            self._side_task(self._save_so_far(o), "padspan_ha beacon save as it goes")
        if job.get("mode"):
            o["mode"] = job["mode"]
        self._still_step(now, job, pos, lk, new)
        try:
            self._room_step(now, job, pos, lk, new)
        except Exception:  # noqa: BLE001 — a small room's reading lost is that, never the clean's observing
            _quiet_error("robot_beacon:room")
            self._drop_room()

    def _stop(self, o: dict, word: str) -> None:
        o["stopped"] = o.get("stopped") or word
        o["quiet"] = o.get("quiet") or word

    def _quiet(self, o: dict, word: str) -> None:
        o["quiet"] = o.get("quiet") or word

    @staticmethod
    def _skip_once(o: dict, word: str) -> bool:
        if word in o["skips"]:
            return False
        o["skips"].append(word)
        return True

    def _pauses_s(self, now: float) -> float:
        o = self.o
        return o["pauses_s"] + (now - o["open_since"] if o.get("open_since") else 0.0)

    def _close_pause_time(self, now: float) -> None:
        o = self.o
        if o is not None and o.get("open_since") and (self.r is None or self.r.get("resume_sent") or self.r.get("end")):
            o["pauses_s"] += max(0.0, now - o["open_since"])
            o["open_since"] = None

    # ── the outing ───────────────────────────────────────────────────────────

    def _preset_rooms(self, preset_id: str | None) -> list[str]:
        """The preset's PadSpan rooms: a rooms preset names them, a segments one gives them as robot_presets.
        segment_rooms does (link.room_match, else the room of the same name on the linked floor). A saved preset, or
        an Atlas room button's (robot_presets.find: the room started last)."""
        from . import robot_presets as rp  # noqa: PLC0415
        p = rp.find(self.vs, preset_id) if preset_id else None
        if not p:
            return []
        if isinstance(p.get("rooms"), list):
            return [str(r) for r in p["rooms"]]
        if isinstance(p.get("padspan_rooms"), list):         # a room button's: the room it was labelled with
            return [str(r) for r in p["padspan_rooms"]]
        lk = self.vs.data.get("link") if isinstance(self.vs.data.get("link"), dict) else None
        fab = self.hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        rooms_flat = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
        segs = rp.segment_rooms(p.get("segments"), lk, rooms_flat, self._drv().segment_key, current=False)
        return list(dict.fromkeys(s["room"] for s in segs if s["room"]))

    async def _open_outing(self, job: dict, lk: dict, now: float) -> None:
        mark = getattr(self.vs, "_beacon_mark", None)
        fresh = isinstance(mark, dict) and now - float(mark.get("at") or 0) <= MARK_TTL_S
        # Map this floor's mark is for its mapping run only: a clean opening on it is someone else's.
        if fresh and (mark.get("how") == MAPPING) != (job.get("kind") == "mapping"):
            fresh = False
        self.vs._beacon_mark = None                  # bound to this outing, or expired: used up either way
        by = "padspan" if fresh and job.get("scheduled") is not True else "outside"
        how = mark.get("how") if by == "padspan" else None
        preset = mark.get("preset") if by == "padspan" else None
        # Its rooms: kept with the mark of a clean resumed after a restart (an Atlas room button's are in memory only,
        # robot_presets.find), else the preset's.
        kept = mark.get("rooms") if by == "padspan" and isinstance(mark.get("rooms"), list) else None
        task = str(job.get("task") or "")
        zoneish = task in ZONEISH or task.endswith(("/zone", "/segment"))
        scope = "rooms" if how in ("rooms", "zones") or (by == "outside" and zoneish) else "house"
        oid = BS.new_id("bo")
        cfg = self._cfgw()
        bp = cfg.get("bypass")
        if isinstance(bp, dict) and bp.get("outing") is None:
            bp["outing"] = oid
        drv = self._drv()
        self.o = {
            "id": oid, "t_start": now, "started": _iso(now), "by": by, "how": how, "preset": preset, "scope": scope,
            "rooms": ([str(r) for r in kept] if kept is not None else self._preset_rooms(preset))
            if how in ("rooms", "zones") else [],
            "floor_id": str(lk.get("floor_id") or ""), "robot_kind": drv.kind or "valetudo_rest", "mode": job.get("mode"),
            "frame": None, "frame2": None, "quiet": None, "stopped": None, "cleaning_s": 0.0, "pauses_s": 0.0,
            "open_since": None, "forecast_s": None, "planned": 0, "pauses": [], "pause_xy": [], "stills": [],
            "docks": [], "skips": [], "tag": {}, "watch": vu.TagWatch(), "came_off": False, "track": [],
            "published": [], "recs": [], "key": f"{how}:{preset or ''}" if by == "padspan" else "outside",
            "stats0": None, "plan": None, "idle_since": None, "budget_blocked": False, "versions": None,
            "map_id": str(lk.get("map_id") or ""), "bypassed": isinstance(bp, dict) and bp.get("outing") == oid,
            "frame_anchor": (lk.get("anchored") or {}).get("at") if isinstance(lk.get("anchored"), dict) else None,
            "seed_tried": False, "error_since": None, "error_end": -math.inf, "error_saved": False,
            # The tag: known, the readings known good when this clean showed it come off; out, the ones read while the
            # last clean's alarm stood (_back_on). saved_*: when, and up to which still, its points went in (_save_so_far).
            "came_off_how": None, "known": None, "out": [], "saved_at": now, "saved_stills": 0,
            # The rooms this clean has a reading in (a pause, a still, a room reading): a room reading makes one in
            # none of them (_room_step). writing: its stills' and room readings' writes going, awaited before its
            # record (_finish_outing). ref_aside: the survey cells set aside when its reference reading was planned
            # (None: none made), the write-up's own (_grow), whatever was switched since. In memory only.
            "read_rooms": set(), "writing": [], "ref_aside": None}
        if isinstance(cfg.get("tag_off"), dict):
            # The last clean lost its tag and nobody has said or shown it is back on: off until then.
            self.o.update(came_off=True, came_off_how="standing", known=[], on_at=None)
        if how == MAPPING:
            vi.count_event(self.hass, "robot_dwell:mapping_outing")
        cfg["outing_open"] = {"id": oid, "started": self.o["started"], "by": by, "how": how, "preset": preset,
                              "rooms": list(self.o["rooms"]),
                              "pauses": [], "pauses_s": 0.0, "cleaning_s": 0.0, "floor_id": self.o["floor_id"],
                              **self._open_facts(self.o)}
        await self.vs.async_save()
        self._prev_clean_t = None
        self._drop_still()
        self._drop_room()
        try:
            self.o["versions"] = BS.versions(self.hass, self._pc(), drv)
        except Exception:  # noqa: BLE001 — a record without versions is still a record
            _quiet_error("robot_beacon:versions")
            self.o["versions"] = {"padspan": None}
        pc = self._pc()
        if pc is not None and hasattr(pc, "async_add_listener"):
            self._outing_unsubs.append(pc.async_add_listener(self._cb(self._on_poll)))
        if getattr(drv, "entity_id", None):
            self._outing_unsubs.append(_listen(self.hass, EVENT_CALL_SERVICE, self._cb(self._on_call)))
        # Every signal of the clean from here to its end, kept with the robot's track (robot_signal.py).
        self.o["signal"] = RSIG.start(self.hass, self._tag(), now, _now) if self._tag() else None

    def _signal_step(self, o: dict, now: float) -> None:
        """Without the every-packet callback: the receivers' latest records read again. And what is there so far saved."""
        log = o.get("signal")
        if log is None:
            return
        log.poll()
        if now - log.saved_at >= RSIG.SAVE_EVERY_S:
            log.saved_at = now
            self._side_task(self._save_signal(o), "padspan_ha beacon signal")

    async def _save_signal(self, o: dict, last: bool = False) -> None:
        """The clean's signal so far into its file. Never raises: a clean without it is a clean as before."""
        log = o.get("signal")
        if log is None or not log.bins:
            return
        try:
            store = await BS.store_for(self.hass)
            async with log.lock:
                await self.hass.async_add_executor_job(RSIG.save_clean, store.dir, log, o)
            if last:
                vi.count_event(self.hass, "robot_dwell:signal_kept")
        except Exception:  # noqa: BLE001
            _quiet_error("robot_beacon:save_signal")

    def signal_tail(self, seconds: float) -> dict | None:
        """The last seconds of the clean going on (robot_signal.tail), or None."""
        o = self.o
        return RSIG.tail(o["signal"], o, seconds, _now()) if o is not None and o.get("signal") is not None else None

    def _close_outing(self, ended_by: str) -> dict:
        """The outing taken out of memory (its record is written by _finish_outing, closing until then)."""
        o, self.o = self.o, None
        self.closing.add(o["id"])
        now = _now()
        if o.get("open_since"):
            o["pauses_s"] += max(0.0, now - o["open_since"])
            o["open_since"] = None
        for u in self._outing_unsubs:
            if callable(u):
                u()
        self._outing_unsubs = []
        self._drop_still()
        self._drop_room()
        self._live_drop()
        self._stop_sampler({"sampler": o.get("signal")})
        o["ended_by"], o["t_end"] = ended_by, now
        return o

    async def _finish_outing(self, o: dict, ended_by: str, room: dict | None = None) -> None:
        """The writes of its readings still going finished first (o["writing"]), then room: a small room's visit the
        clean ended in (_room_end), written as its reading, before anything of the clean is, so the clean's record
        lists them with their tag's words, and the tag watch has them before the clean is written (_write_still never
        raises, and stops its sampler)."""
        try:
            going = [t for t in o.get("writing") or () if t is not None and not t.done()]
            if going:
                await asyncio.wait(going)                # a reading decided just before the end: in its record too
            if room is not None:
                await self._write_still(room, room["lk"], o)
            await self._save_signal(o, last=True)
            frame = o["frame"]
            await self._write_outing(o, ended_by)
            if o["frame"] != frame:                     # the map checked at the clean's end: its file says so too
                await self._save_signal(o)
        except Exception:  # noqa: BLE001 — an outing not written is lost data, never a robot left anywhere
            _quiet_error("robot_beacon:outing")
        finally:
            self.closing.discard(o["id"])               # written up (or given up, or cancelled): no longer busy

    async def _write_outing(self, o: dict, ended_by: str) -> None:
        hass = self.hass
        if ended_by == "docked" and self.on and self._tag():
            await self._dock_reading("after", o)
        if not o["pauses"] and not o["quiet"] and (o["cleaning_s"] < (PAUSE_S + RESUME_ALLOW_S) / P.BUDGET_SHARE
                                                    or o["budget_blocked"]):
            o["quiet"] = "short"
        lk = await self._frame_settled(o)
        pct = round(100.0 * o["pauses_s"] / o["cleaning_s"], 1) if o["cleaning_s"] > 0 else 0.0
        ended = _iso(o["t_end"])
        store = await BS.store_for(hass)
        # Every non-survey record on this floor: no survey cell is ever placed within 1 m of one.
        fl = o["floor_id"]
        survey_ids = {c["id"] for c in (store.data.get("survey") or {}).get(fl) or []}
        o["others_xy"] = [(float(x["truth"]["x_m"]), float(x["truth"]["y_m"]))
                          for x in await store.async_records(("pause", "still", "dock"))
                          if (x.get("truth") or {}).get("floor_id") == fl and x["truth"].get("x_m") is not None
                          and x.get("stream") != "survey" and x.get("cell") not in survey_ids]
        o["tag"] = self._words(o)
        rec = {"v": 1, "kind": "outing", "id": o["id"], "ts": _now(), "started": o["started"], "ended": ended,
               "ended_by": ended_by, "by": o["by"], "how": o["how"], "preset": o["preset"], "scope": o["scope"],
               "rooms": o["rooms"], "floor_id": o["floor_id"], "robot_kind": o["robot_kind"], "mode": o["mode"],
               "frame": o["frame"], "bypassed": o["bypassed"], "quiet": o["quiet"],
               "cleaning_s": round(o["cleaning_s"], 1), "pauses_s": round(o["pauses_s"], 1), "pct": pct,
               "forecast_s": o["forecast_s"], "planned": o["planned"], "pauses": list(o["pauses"]),
               "stills": list(o["stills"]), "docks": list(o["docks"]), "skips": list(o["skips"]), "tag": dict(o["tag"]),
               "came_off": o["came_off"], "track": o["track"], "published": o["published"],
               "versions": {"padspan": (o.get("versions") or {}).get("padspan")}, "judged": JUDGE_V, **_on_at(o)}
        await store.async_append(self._robot_rec(rec))
        self._grow(store.data, o, lk, ended, pct)
        await store.async_save_manifest()
        cfg = self._cfgw()
        bp = cfg.get("bypass")
        if isinstance(bp, dict) and bp.get("outing") == o["id"]:
            cfg.pop("bypass", None)                       # the owner's "next clean only"
        oo = cfg.get("outing_open")
        if isinstance(oo, dict) and oo.get("id") == o["id"]:
            cfg["outing_open"] = None
        await self.vs.async_save()
        if o["by"] == "padspan":
            vi.count_event(hass, "robot_dwell:outing_padspan")
        else:
            vi.count_event(hass, "robot_dwell:outing_outside")
        counted = ended_by not in ("off", "unload", "restart") and not o["bypassed"] and o["cleaning_s"] >= 60 and (
            o["by"] == "padspan" or self.cfg().get("outside"))
        if counted:
            if pct < 10:
                vi.count_event(hass, "robot_dwell:pct_0_9")
            elif pct < 20:
                vi.count_event(hass, "robot_dwell:pct_10_19")
            else:
                vi.count_event(hass, "robot_dwell:pct_20_30")
            if o["pauses_s"] < 120:
                vi.count_event(hass, "robot_dwell:secs_0_119")
            elif o["pauses_s"] < 300:
                vi.count_event(hass, "robot_dwell:secs_120_299")
            else:
                vi.count_event(hass, "robot_dwell:secs_300_plus")
            if not o["pauses"]:
                vi.count_event(hass, "robot_dwell:clean_stops_0")
            elif len(o["pauses"]) < 4:
                vi.count_event(hass, "robot_dwell:clean_stops_1_3")
            elif len(o["pauses"]) < 9:
                vi.count_event(hass, "robot_dwell:clean_stops_4_8")
            else:
                vi.count_event(hass, "robot_dwell:clean_stops_9_up")
        # What went in as it cleaned and is not good after all (its tag came off, its map moved) comes out again.
        await self._take_back(o["id"], o["tag"] if o["frame"] == "ok" else {})
        # New calibration points from this clean's readings, by the slider (never raises), then the robot's room
        # corrections brought up to date with this clean's readings (never raises).
        await self._add_points_safe(o["id"])
        added = int(((store.data.get("added") or {}).get(o["id"]) or {}).get("n") or 0)       # the whole clean's
        if counted and o["pauses"]:
            level = vu.level_picked(self.vs)
            if level is None:
                vi.count_event(hass, "robot_dwell:clean_no_level")
            elif level == "off":
                pass                                          # off on purpose: none is right
            elif not added:
                vi.count_event(hass, "robot_dwell:clean_points_0")
            elif added < 6:
                vi.count_event(hass, "robot_dwell:clean_points_1_5")
            elif added < 21:
                vi.count_event(hass, "robot_dwell:clean_points_6_20")
            else:
                vi.count_event(hass, "robot_dwell:clean_points_21_up")
        await RT.async_after_records(hass, self.vs)
        # The Cleanup card's check worked out again with this clean's readings, in the background (cleanup.py).
        from .cleanup import schedule as _cleanup_soon  # noqa: PLC0415
        _cleanup_soon(hass)

    # ── new calibration points from the readings (the slider, vacuum_use.py; the owner, 2026-12-11) ──────────────

    async def _frame_settled(self, o: dict) -> dict:
        """Whether the link still carried this clean's map (o["frame"]), asked now if no reading had. The link."""
        lk = self.vs.data.get("link") if isinstance(self.vs.data.get("link"), dict) else {}
        if o["frame"] is None and lk:
            o["frame"] = await self._frame_check(self._drv(), lk, self._payload)
        if o["frame"] == "ok" and not self._frame_track_ok(o, lk):
            o["frame"] = "moved"
        return lk

    @staticmethod
    def _words(o: dict) -> dict[str, str]:
        return _tag_words([*o["pauses"], *o["stills"]], o["known"] if o["came_off"] else None, o["out"])

    @staticmethod
    def _open_facts(o: dict) -> dict:
        """What a restart must still know of a clean going (_recover)."""
        return {"frame": o["frame"], "came_off": o["came_off"], "known": o["known"], "out": list(o["out"]),
                "padspan": (o.get("versions") or {}).get("padspan"), **_on_at(o)}

    def _keep_open(self, o: dict) -> None:
        """Those facts into the clean's saved entry, where one changed."""
        oo, facts = self._cfgw().get("outing_open"), self._open_facts(o)
        if isinstance(oo, dict) and oo.get("id") == o["id"] and any(oo.get(k) != v for k, v in facts.items()):
            oo.update(facts)
            self._side_task(self.vs.async_save(), "padspan_ha beacon outing facts")

    async def _save_so_far(self, o: dict, at_error: bool = False) -> None:
        """A clean's points as it goes (the owner, 2026-12-15: "no excuse for always losing any calibration points
        gained"): after each pause, every SAVE_EVERY_S for the stills, and once an error has lasted ERROR_SAVE_S. The
        readings so far become points by the rules of the clean's end, each decided once (_add_points), so an error, a
        restart or a dock never reached costs no more than the reading going. No record of the clean is written before
        its end. Never raises."""
        try:
            o["saved_at"], o["saved_stills"] = _now(), len(o["stills"])
            self._keep_open(o)
            if o["frame"] != "ok":
                return
            store = await BS.store_for(self.hass)
            async with store.points_lock:
                if self.o is not o:
                    return                                    # over meanwhile: its end decides, knowing more
                await self._add_points(o["id"], self._robot_rec({
                    "id": o["id"], "kind": "outing", "ts": _now(), "ended": None, "frame": o["frame"], "floor_id": o["floor_id"],
                    "came_off": o["came_off"], "tag": self._words(o), "judged": JUDGE_V, **_on_at(o)}))
            entry = (store.data.get("added") or {}).get(o["id"]) or {}
            if at_error and entry.get("n") and self._skip_once(o, "error_saved"):
                vi.count_event(self.hass, "robot_dwell:error_saved")
        except Exception:  # noqa: BLE001 — the clean's end adds them all the same
            _quiet_error("robot_beacon:save_so_far")

    async def _add_points_safe(self, outing_id: str) -> int:
        try:
            async with (await BS.store_for(self.hass)).points_lock:
                return await self._add_points(outing_id)
        except Exception:  # noqa: BLE001 — a point not added is a point not added, never a clean disturbed
            _quiet_error("robot_beacon:add_points")
            return 0

    async def _add_points(self, outing_id: str, told: dict | None = None, backed: bool = False) -> int:
        """Each pause of this clean that counts (S.scorable: every gate, the tag not come off), never a
        survey cell's (the scoreboard's held-out set stays honest), into calibration as a NEW point by the slider
        (vacuum_use.decide_stop, PadSpan's own error there from S.published): only by a level set on the robot's
        card itself (vacuum_use.level_picked), never one from before it. Each pause is decided once (the manifest's
        "added"); nothing already in calibration is changed but the shares at a spot visited again on Heavy or Medium
        (vacuum_use.decide_stop, async_add_stop). Calibration is backed up before the first point of a
        clean (backed: made already). told: the clean as it stands, with no record saying so yet: one going
        (_save_so_far), or an earlier one by today's rules (async_earlier). On Heavy a natural still the clean proved taken with the tag on goes in the same way (2026-12-14: the
        owner's clean of 101 minutes stood still 54 times and added nothing), never one within P.PROBE_CLEAR_M of a
        survey cell; a room reading, a still too, at ROOM_READ_W of the weight. How many went in."""
        level = vu.level_picked(self.vs)
        if level in (None, "off"):
            return 0
        hass = self.hass
        store = await BS.store_for(hass)
        recs = await store.async_records(("pause", "still", "outing", "answer"))
        # told with the records, not after them: split gives each clean its robovac's own wobble (still_m).
        data, outings, answers = S.split([*recs, told] if told is not None else recs)
        o = outings.get(outing_id)
        if not isinstance(o, dict) or not self._ours(o):
            return 0
        man = store.data
        added_by = man.setdefault("added", {})
        mine = [r for r in data if r.get("outing") == outing_id and r.get("kind") in ("pause", "still")]
        cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if cal is None:
            # Still loading: said on the card, which offers them (_waiting), and never taken for a clean with nothing.
            if mine and not (added_by.get(outing_id) or {}).get("undone"):
                added_by[outing_id] = {"recs": [], "pts": [], "n": 0, "level": None, "at": _iso(_now()),
                                       **(added_by.get(outing_id) or {}), "ended": o.get("ended"), "readings": len(mine),
                                       "why": {"waiting": len(mine)}, **self._mark()}
                await store.async_save_manifest()
            return 0
        was = _entry(added_by.get(outing_id), mine, vu.labelled(cal.list_points(), outing_id))
        if was.get("undone"):
            return 0                                     # its points were taken out: never back by an answer
        seen, pts = set(was.get("recs") or []), set(was.get("pts") or [])
        # The field's word for _todo's rule, at the clean's end (told None) only: a reading not yet decided was recorded
        # through another link than the robovac's now, so it stays out.
        link = _h8((self.vs.data.get("link") or {}).get("to_m"))
        if told is None and any((r.get("truth") or {}).get("link") != link for r in mine if str(r.get("id")) not in seen):
            vi.count_event(hass, "robot_dwell:link_refused")
        fl = str(o.get("floor_id") or "")
        survey = self.survey_kept((man.get("survey") or {}).get(fl) or [], fl)
        why, todo = self._todo(mine, level, o, outings, answers, survey, seen, pts)
        added = 0
        try:
            if todo:
                added = await self._points_in(todo, level, cal, outing_id, seen, pts, why, backed=backed or bool(pts))
        finally:
            # Written even when adding failed part-way: the points already in are never added twice.
            new = len(pts - set(was.get("pts") or []))
            added_by = man.setdefault("added", {})       # as it is now: another robot's clean may have been written
            if mine and (was.get("why") != _why_counts(why) or new or was.get("ended") != o.get("ended")):
                added_by[outing_id] = {"recs": sorted(seen), "pts": sorted(pts), "n": int(was.get("n") or 0) + new,
                                       "level": level if new else was.get("level"), "at": _iso(_now()), "ended": o.get("ended"),
                                       "readings": len(mine), "why": _why_counts(why), **self._mark()}
                man["added"] = _kept(added_by)
                await store.async_save_manifest()
        return added

    def _todo(self, mine: list, level: str, o: dict, outings: dict, answers: dict, survey: list, seen: set,
              pts: set) -> tuple[dict[str, str], list]:
        """A clean's readings: (why each one cannot become a point now, the ones that can, each with its stop). The one
        rule for every way readings go in (a clean's end, its saves as it goes, an earlier clean added): a reading
        recorded through another link than the robovac's now (its place worked out on a map lined up otherwise: a
        floor moved, or its move undone, since) never becomes a point while that holds."""
        why: dict[str, str] = {}
        todo = []
        gone = self._gone()
        link = _h8((self.vs.data.get("link") or {}).get("to_m"))
        for r in mine:
            rid = str(r.get("id"))
            if rid in seen:
                why[rid] = "added" if rid in pts else "covered"
                continue
            w = "checks" if (r.get("truth") or {}).get("link") != link else self._point_why(
                r, level, o, outings, answers, self._survey_near(r, survey))
            stop = None
            if w is None:
                stop = pause_stop(r, top=math.inf) if r.get("kind") == "still" else pause_stop(r)
                ts = float(r.get("ts") or 0.0)
                if stop is not None and any(ts < gone.get(x["source"], 0.0) for x in stop["readings"]):
                    stop["readings"] = [x for x in stop["readings"] if ts >= gone.get(x["source"], 0.0)]
                    stop = stop if len(stop["readings"]) >= 3 else None
                w = "rx3" if stop is None else "waiting"
            why[rid] = w
            if stop is not None:
                # The room it is in now: one renamed or drawn anew since the reading goes by today's name.
                stop["room"] = vi.room_of(self.hass, stop["floor_id"], stop["x_m"], stop["y_m"]) or stop["room"]
                todo.append((r, stop))
        return why, todo

    def _gone(self) -> dict[str, float]:
        """Receivers whose readings from before a time no longer count: set aside on the Cleanup card ("it was moved"),
        or cleared by Radio Reset. A reading kept in the records from before then never brings them back."""
        dom = self.hass.data.get(DOMAIN, {})
        house = getattr(dom.get(vi.DATA_VACUUM), "data", None) or {}
        cal = getattr(dom.get(DATA_CALIBRATION), "data", None) or {}
        dates = [(src, (v or {}).get("before")) for src, v in ((house.get("cleanup") or {}).get("aside") or {}).items()]
        out: dict[str, float] = {}
        for src, before in [*dates, *(cal.get("cleared") or {}).items()]:
            ts = _iso_ts(str(before or "").replace("Z", "+00:00"))
            if ts is not None:
                out[str(src)] = max(ts, out.get(str(src), 0.0))
        return out

    async def _earlier(self, store: BS.BeaconStore, cal, level: str) -> list[dict]:
        """This robot's earlier cleans that still have calibration points to give, judged by today's rules, newest
        first: {"outing", "ended", "readings", "n": how many points, "fell_off": it was told its tag fell off, "told":
        its outing as it is told now}. Never one today's rules judged already, answered "No" to "is the tag still on?"
        (asked until 2026-12-15), undone, or whose tag came off by today's rules too; nor its readings driven on a map
        lined up otherwise than now (_todo's rule)."""
        data, outings, answers = S.split(await store.async_records())
        by: dict[str, list[dict]] = {}
        for r in data:
            if r.get("outing"):
                by.setdefault(str(r["outing"]), []).append(r)
        nights = [r for r in data if r.get("kind") == "dock" and r.get("when") == "night" and not r.get("tag_off")
                  and self._ours(r)]
        out, found = [], False
        added_by = store.data.setdefault("added", {})
        for oid, o in outings.items():
            got = by.get(str(oid)) or []
            mine = [r for r in got if r.get("kind") in ("pause", "still")]
            had_entry = added_by.get(oid)
            was = _entry(had_entry, mine, vu.labelled(cal.list_points(), str(oid)))
            if self._ours(o) and was.get("n") and was != had_entry:
                # Its points are in, and the list had lost it: back with its Undo.
                added_by[oid] = {"level": None, "at": o.get("ended"), "ended": o.get("ended"), "readings": len(mine),
                                 "why": {"added": was["n"]}, **was, **self._mark()}
                found = True
            today, waits = judged_by(o) >= JUDGE_V, _waiting(was)
            # A clean whose tag was said to come off by rules 1 or later stays so, unless the owner said it had not: the
            # check through the drive kept no readings to be judged again by.
            lost = bool(o.get("came_off")) and judged_by(o) >= 1 and (answers.get(oid) or {}).get("on") is not True
            if (not mine or not self._ours(o) or o.get("frame") != "ok" or was.get("undone") or (today or lost) and not waits
                    or (answers.get(oid) or {}).get("on") is False):
                continue
            end = float(o.get("ts") or 0)
            near = [n for n in nights if 0 <= end - float(n.get("ts") or 0) <= DOCK_REF_DAYS * 86400.0]
            if today or lost:
                told = o                                      # its points only wait (_waiting): as it was told
            else:
                tag, came = await self.hass.async_add_executor_job(judge, got, near)
                if came:
                    continue
                told = {**o, "tag": tag, "came_off": False, "judged": JUDGE_V}
            fl = str(o.get("floor_id") or "")
            survey = self.survey_kept((store.data.get("survey") or {}).get(fl) or [], fl)
            _why, todo = self._todo(mine, level, told, {**outings, oid: told}, answers, survey,
                                    set(was.get("recs") or []), set(was.get("pts") or []))
            n = self._would_add(todo, level, cal, str(oid))
            if n:
                out.append({"outing": str(oid), "ended": o.get("ended"), "readings": len(mine), "n": n,
                            "fell_off": bool(o.get("came_off")), "told": told})
        if found:
            await store.async_save_manifest()
        return sorted(out, key=lambda c: str(c["ended"] or ""), reverse=True)

    def _would_add(self, todo: list, level: str, cal, outing_id: str) -> int:
        """How many of these readings would become points (_points_in's own rule, on a copy of the points)."""
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        rooms, points, n = self._rooms_flat(), list(cal.list_points()), 0
        me, runs = self._owners(outing_id)
        for r, stop in todo:
            w = vu.decide_stop(level, stop, points, rooms, runs, me, pause_off_m(r), innermost_on(self.hass))
            if w is not None:
                points.append({**vu.stop_point(outing_id, stop, w, "", vr.TAG_Z_M, 0.0),
                               "robot_spot": vu.spot_of(points, runs, me, stop)})
                n += 1
        return n

    async def async_earlier(self, outing_id: str | None = None) -> dict:
        """Earlier cleans judged again by today's rules (the owner, 2026-12-15: a clean of 57 readings from before
        0.38.352 had been told its tag fell off, which it never did, and added none). Without an outing: only looks,
        nothing is written but a lost list entry of points already in, and that there is none left. With one, picked by
        the owner on the robot's card (its Add its points, or a clean's row's Add them for the readings an earlier
        version held back): its points into calibration by the slider after a backup, as after a clean
        (_add_points), with its own Undo; then what it is told now, as its outing's newer record (split takes the last).
        {"ok", "added": None for a look, "cleans": the ones left (_earlier)}."""
        hass, level = self.hass, vu.level_picked(self.vs)
        cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if cal is None:
            raise vr.RunRefused("not_ready", "PadSpan is still loading")
        if level in (None, "off"):
            return {"ok": True, "added": None, "cleans": []}
        store, added = await BS.store_for(hass), None
        async with store.points_lock:
            cleans = await self._earlier(store, cal, level)
            if outing_id is not None:
                c = next((x for x in cleans if x["outing"] == outing_id), None)
                if c is None:
                    # A row's Add them for readings an earlier version held back, and nothing to add: the owner's own
                    # No said as his (_settle_rows), else the row offers it no more (review, 2026-12-17: a button that
                    # can never work stayed for ever).
                    await self._settle_rows()
                    entry = (store.data.get("added") or {}).get(outing_id)
                    if isinstance(entry, dict) and (entry.get("why") or {}).get("tag") and not entry.get("nothing_more"):
                        entry["nothing_more"] = True
                        await store.async_save_manifest()
                    raise vr.RunRefused("not_found", "That clean is no longer in the list")
                if _now() - self._earlier_backed > EARLIER_BACKUP_S:       # one for a round of presses: its first
                    from .const import CALIBRATION_STORE_KEY  # noqa: PLC0415
                    from .ws_backup import _auto_backup  # noqa: PLC0415
                    if not await _auto_backup(hass, "Before points from the robovac's earlier cleans were added",
                                              [CALIBRATION_STORE_KEY], slot="robot_beacon_earlier", slot_keep=3):
                        vi.count_event(hass, "robot_dwell:points_not_backed_up")
                        raise vr.RunRefused("no_backup", "Calibration could not be backed up, so nothing was added")
                    self._earlier_backed = _now()
                added = await self._add_points(outing_id, c["told"], backed=True)
                await store.async_append({k: v for k, v in c["told"].items() if k != "still_m"})
                cleans = await self._earlier(store, cal, level)            # its points may cover another clean's spots
            if not cleans and level == "heavy":
                store.data.setdefault("judged", {})[self._rid()] = JUDGE_V
                await store.async_save_manifest()
        if added is None and cleans:
            vi.count_event(hass, "robot_dwell:earlier_looked")
        elif added is None:
            vi.count_event(hass, "robot_dwell:earlier_none")
        else:
            if not added:
                vi.count_event(hass, "robot_dwell:earlier_points_0")
            elif added < 6:
                vi.count_event(hass, "robot_dwell:earlier_points_1_5")
            elif added < 21:
                vi.count_event(hass, "robot_dwell:earlier_points_6_20")
            else:
                vi.count_event(hass, "robot_dwell:earlier_points_21_up")
            await RT.async_after_records(hass, self.vs)
            from .cleanup import schedule as _cleanup_soon  # noqa: PLC0415
            _cleanup_soon(hass)
        return {"ok": True, "added": added, "cleans": [{k: v for k, v in c.items() if k != "told"} for c in cleans]}

    def _can_again(self, man: dict) -> bool:
        """Whether the card offers a look at earlier cleans: a level is picked, one of the robot's last cleans is not
        known to be judged by today's rules, and no look has found that there is nothing left."""
        if vu.level_picked(self.vs) in (None, "off"):
            return False
        if any(isinstance(v, dict) and self._ours(v) and _waiting(v) for v in (man.get("added") or {}).values()):
            return True
        if (man.get("judged") or {}).get(self._rid()) == JUDGE_V:
            return False
        return any(isinstance(x, dict) and self._ours(x) and x.get("judged") != JUDGE_V for x in man.get("outings") or [])

    @staticmethod
    def _point_why(r: dict, level: str, o: dict, outings: dict, answers: dict, survey: list) -> str | None:
        """Why this reading cannot become a point now (POINT_WHY), or None: it can, by the slider. Its tag and the survey
        by the one rule for a clean's readings (S.refused); its frame and its gates by why_not, as a score has them."""
        no = S.refused(r, {str(r.get("outing")): o}, {}, survey)
        if "tag" in no and (o.get("came_off") or o.get("tag")):
            return "fell_off"
        if "survey" in no:
            return "survey"                              # the survey's held-out spots stay untouched
        if r.get("kind") == "still" and level != "heavy":
            return "level"
        bad = S.why_not(r, outings, answers)
        if bad is None:
            return None
        if bad == "tag":
            return "said_off"                            # the owner's own No, from before 2026-12-15: never "not proven"
        return bad if bad in ("drift", "rx3") else "checks"

    def _owners(self, outing_id: str) -> tuple[dict, list]:
        """(this clean as an owner of points, every run and clean that owns some, it last)."""
        me = {"id": outing_id, "tag": self._tag(), "undone": False, "beacon": True}
        owners = [o_ for o_ in clean_owners(self.hass) if o_["id"] != outing_id] + [me]
        return me, list(self.vs.data.get("runs") or []) + owners

    async def _points_in(self, todo: list, level: str, cal, outing_id: str, seen: set, pts: set, why: dict,
                         backed: bool = False) -> int:
        """The readings that can, into calibration by the slider (decide_stop), after one backup (backed: made
        already). How many went in."""
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        hass = self.hass
        rooms, added = self._rooms_flat(), 0
        me, runs = self._owners(outing_id)
        for r, stop in todo:
            w = vu.decide_stop(level, stop, cal.list_points(), rooms, runs, me, pause_off_m(r), innermost_on(hass))
            if w is not None and r.get("room_read"):
                w *= ROOM_READ_W                         # a whole room's visit, read moving: half the weight
            if w is not None:
                if not backed:
                    from .const import CALIBRATION_STORE_KEY  # noqa: PLC0415
                    from .ws_backup import _auto_backup  # noqa: PLC0415
                    if not await _auto_backup(hass, "Before the robovac's beacon readings were added to calibration",
                                              [CALIBRATION_STORE_KEY], slot="robot_beacon", slot_keep=3):
                        vi.count_event(hass, "robot_dwell:points_not_backed_up")
                        break                            # nothing in, nothing marked: the next answer tries again
                    backed = True
                dwell = float(r.get("still_s") or 0.0) if r.get("kind") == "still" else PAUSE_S
                await vu.async_add_stop(cal, runs, me, stop, w, vr.TAG_Z_M, dwell)
                added += 1
                pts.add(str(r.get("id")))
                vi.count_event(hass, "robot_dwell:point_added")
            seen.add(str(r.get("id")))
            why[str(r.get("id"))] = "added" if w is not None else "covered"
        return added

    async def async_undo_points(self, outing_id: str) -> dict:
        """Undo one clean's points: exactly the calibration points labelled as its own (vacuum_use.async_take_out),
        the other visits at those spots weighing again without them. Its readings stay in the program's records."""
        cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if cal is None:
            raise vr.RunRefused("not_ready", "PadSpan is still loading")
        store = await BS.store_for(self.hass)
        async with store.points_lock:                    # never while its points are still going in
            return await self._undo_points(store, cal, outing_id)

    async def _undo_points(self, store: BS.BeaconStore, cal, outing_id: str) -> dict:
        """The owner's press: calibration's own backup first (the store's, async_backup_first) when the clean has a
        point to take out; none could be made: refused, nothing taken out and the clean still undoable."""
        entry = (store.data.get("added") or {}).get(outing_id)
        if not isinstance(entry, dict) or not self._ours(entry):
            raise vr.RunRefused("not_found", "That clean is no longer in the list")
        if entry.get("undone"):
            raise vr.RunRefused("undone", "That clean's points were taken out already")
        me = {"id": outing_id, "undone": False, "beacon": True}
        owners = [o_ for o_ in clean_owners(self.hass) if o_["id"] != outing_id] + [me]
        try:
            removed = await vu.async_take_out(cal, list(self.vs.data.get("runs") or []) + owners, me, backup=lambda: (
                cal.async_backup_first("Before a robovac clean's calibration points were taken out by its Undo")))
        except PointsChangeRefused:
            raise vr.RunRefused("undo_no_backup", vu.UNDO_NO_BACKUP) from None
        entry["undone"], entry["undone_at"], entry["removed"] = True, _iso(_now()), removed
        await store.async_save_manifest()
        vi.count_event(self.hass, "robot_dwell:points_undone")
        return {"ok": True, "removed": removed}

    async def _take_back_backup(self) -> str | None:
        """_take_back's backup: its id, or None when none could be made, and the take-back goes on (_take_back says
        why, and counts it once points have gone). A slot of its own, keeping three as every robovac slot does: one
        kind of backup per slot, as a run's held spots (robot_run_held) beside its start (robot_run). In the clean's
        slot (robot_beacon) it pushed out the backups from before the cleans' first points, the way back to calibration
        before each of the last three cleans, after one and a half (the review of 2026-12-24)."""
        from .const import CALIBRATION_STORE_KEY  # noqa: PLC0415
        from .ws_backup import _auto_backup  # noqa: PLC0415
        return await _auto_backup(self.hass, "Before a robovac clean's points that turned out not good were taken out",
                                  [CALIBRATION_STORE_KEY], slot="robot_beacon_take_back", slot_keep=3)

    async def _take_back(self, outing_id: str, words: dict[str, str]) -> None:
        """The points of a clean that went in as it cleaned and whose readings are not good after all (words: their
        _tag_words now) out of calibration again: those alone, the good ones never touched. Never raises.
        PadSpan's own act, not a press, with a backup of its own first (the review of 2026-12-24): the one from before
        the clean's first point (_points_in) holds none of the points going out now, so it cannot bring them back, and
        it may be gone by then (the clean's slot keeps three, for every robovac's cleans). So a backup here, in a
        slot of its own (_take_back_backup), before any point comes out. None could be made (a full disk): they come
        out all the same, counted (take_back_not_backed_up) and logged. They are the clean's own points, added without
        a press while it cleaned and found not good, and calibration is left as it was before they went in; kept, they
        would steer every position silently with readings known wrong, and nothing would try again."""
        try:
            cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            store = await BS.store_for(self.hass)
            async with store.points_lock:
                entry = (store.data.get("added") or {}).get(outing_id)
                if cal is None or not isinstance(entry, dict) or entry.get("undone"):
                    return
                labelled = vu.labelled(cal.list_points(), outing_id)
                mine = [r for r in await store.async_records(("pause", "still")) if r.get("outing") == outing_id]
                entry = _entry(entry, mine, labelled)
                bad = {rid for rid in entry.get("pts") or [] if words.get(rid) != "proven"}
                if not bad:
                    return
                pts = set(entry.get("pts") or [])
                ids = {pid for rid, pid in _paired(labelled, [r for r in mine if str(r.get("id")) in pts], pts).items()
                       if rid in bad}
                me = {"id": outing_id, "undone": False, "beacon": True}
                owners = [o_ for o_ in clean_owners(self.hass) if o_["id"] != outing_id] + [me]
                backed: list[str | None] = []

                async def backup() -> None:
                    backed.append(await self._take_back_backup())
                removed = await vu.async_take_out(cal, list(self.vs.data.get("runs") or []) + owners, me, only=ids,
                                                  backup=backup)
                # Counted by what happened, not what was tried (the review of 2026-12-24): points that really left
                # with no backup. A backup asked for and refused, whose points were then found gone (taken out
                # meanwhile), took nothing out without one.
                if removed and backed == [None]:
                    vi.count_event(self.hass, "robot_dwell:take_back_not_backed_up")
                    _LOGGER.warning("A robovac clean's points that turned out not good were taken out of calibration "
                                    "without a backup: none could be made")
                store.data["added"][outing_id] = {**entry, "pts": sorted(set(entry["pts"]) - bad),
                                                  "recs": sorted(set(entry.get("recs") or []) - bad),
                                                  "n": max(0, int(entry.get("n") or 0) - len(bad))}
                await store.async_save_manifest()
        except Exception:  # noqa: BLE001 — its Undo takes them out
            _quiet_error("robot_beacon:take_back")

    def _points_block(self, man: dict) -> dict:
        """The slider's level and this robot's last cleans with readings, newest first: how many readings, how many
        became points and why the others did not (POINT_WHY counts), each with points with its Undo. A clean's points
        are never more than calibration labels as its own (review, 2026-12-17: a row 0.38.355 to 0.38.358 wrote for two
        readings 3 mm apart said 2 where there was 1); nothing_more: its Add them found nothing to add."""
        cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        have: dict[str, int] | None = None
        if cal is not None and hasattr(cal, "list_points"):
            have = {}
            for p in cal.list_points():
                k = vu.owner_of(p)
                have[k] = have.get(k, 0) + 1
        added = man.get("added") or {}
        if not self._rows_settled and any(isinstance(v, dict) and (v.get("why") or {}).get("tag") for v in added.values()):
            self._rows_settled = True
            self._side_task(self._settle_rows(), "padspan_ha beacon rows")
        rows = [(int(v.get("n") or 0), {
                    "outing": k, "n": int(v.get("n") or 0) if have is None or v.get("undone") else min(int(v.get("n") or 0), have.get(k, 0)),
                    "level": v.get("level"), "at": v.get("at"), "ended": v.get("ended"),
                    "undone": bool(v.get("undone")), "removed": v.get("removed"),
                    "readings": int(v.get("readings") or 0), "why": dict(v.get("why") or {}),
                    **({"nothing_more": True} if v.get("nothing_more") else {})})
                for k, v in added.items()
                if isinstance(v, dict) and self._ours(v) and (v.get("n") or v.get("readings"))]
        rows.sort(key=lambda r: str(r[1]["at"] or ""), reverse=True)
        more = [r for n, r in rows[5:] if n > 0 and not r["undone"]][:ROWS_LIVE]          # each with its Undo
        return {"level": vu.level_picked(self.vs), "cleans": [r for _n, r in rows[:5]] + more, "again": self._can_again(man)}

    async def _settle_rows(self) -> None:
        """Rows an earlier version wrote with readings held back as "not proven" (why "tag") for a clean the owner then
        answered No to (asked until 2026-12-15): his answer, said as his (said_off), and never offered to add. Once a
        start, and only the rows' counts: no record, no point. Never raises."""
        try:
            store = await BS.store_for(self.hass)
            _data, _outings, answers = S.split(await store.async_records(("answer",)))
            changed = False
            for oid, v in (store.data.get("added") or {}).items():
                why = (v or {}).get("why") if isinstance(v, dict) else None
                if isinstance(why, dict) and why.get("tag") and (answers.get(oid) or {}).get("on") is False:
                    counts = {**why, "said_off": int(why.get("said_off") or 0) + int(why["tag"]), "tag": 0}
                    v["why"] = {w: n for w in POINT_WHY if (n := counts.get(w))}
                    changed = True
            if changed:
                await store.async_save_manifest()
        except Exception:  # noqa: BLE001 — the rows stay as they were
            _quiet_error("robot_beacon:settle_rows")

    def _frame_track_ok(self, o: dict, lk: dict) -> bool:
        """§21.6.4 point 2: with 20 samples or more, 80 % of them near the floor's reached raster or in a room."""
        tr = o["track"]
        if len(tr) < FRAME_MIN_SAMPLES:
            return True
        st = self._loaded_store()
        reached = {(int(c[0]), int(c[1])) for c in ((st.data if st else {}).get("reached") or {}).get(o["floor_id"], [])}
        k = math.ceil(FRAME_NEAR_M / P.RASTER_M)

        def near(x: float, y: float) -> bool:
            i, j = math.floor(x / P.RASTER_M), math.floor(y / P.RASTER_M)
            return any((i + di, j + dj) in reached for di in range(-k, k + 1) for dj in range(-k, k + 1))
        ok = sum(1 for _t, x, y, _a in tr if near(x, y) or vi.room_of(self.hass, o["floor_id"], x, y))
        return ok >= FRAME_SHARE * len(tr)

    def _grow(self, man: dict, o: dict, lk: dict, ended: str, pct: float) -> None:
        """The manifest after an outing: the raster and the survey (frame ok only), the visits, the reference, the
        last 10 outings."""
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        fl = o["floor_id"]
        rooms_flat = self._rooms_flat()
        stairs = self._stairs(fl)
        if o["frame"] == "ok":
            reached = {(int(c[0]), int(c[1])) for c in (man.setdefault("reached", {}).get(fl) or [])}
            track = [(t[1], t[2]) for t in o["track"]]
            reached = P.raster_add(reached, track)
            man["reached"][fl] = sorted([list(c) for c in reached])
            seed = (man.get("seeded") or {}).get(fl)
            if isinstance(seed, dict) and seed.get("cells"):
                # Cells this clean's own track reached are no longer only the seeding's (async_unseed keeps them).
                drove = P.raster_add(set(), track)
                seed["cells"] = [c for c in seed["cells"] if (int(c[0]), int(c[1])) not in drove]
            cands = P.candidates(fl, reached, rooms_flat, _dock_xy(lk), stairs, innermost_on(self.hass))
            others = [(r["x"], r["y"]) for r in o["recs"] if r["stream"] != "survey"] + list(o.get("others_xy") or [])
            man.setdefault("survey", {})[fl] = P.extend_survey(
                (man.get("survey") or {}).get(fl) or [], cands, others, P.room_areas(reached, rooms_flat, fl, innermost_on(self.hass)), o["id"])
            # The reference cell the plan reads (_plan_ctx), never a set-aside one: its time is that cell's. A clean that
            # made a reference reading goes by the cells set aside when it was planned (a switch or a program turned
            # since would move the reference off the cell read, with that cell's time).
            aside = o["ref_aside"] if o.get("ref_aside") is not None else self._aside(man["survey"][fl], fl)
            ref = P.reference_cell([c for c in cands if c["id"] not in aside], stairs)
            if ref:
                was = (man.setdefault("reference", {}).get(fl) or {})
                last = was.get("last") if was.get("cell") == ref else None
                for r in o["recs"]:
                    if r["stream"] == "reference":
                        last = r["ts"]
                man["reference"][fl] = {"cell": ref, "last": last}
        visits = man.setdefault("visits", {})
        for r in o["recs"]:
            if r["x"] is None:
                continue
            visits.setdefault(P.cell_of(fl, r["x"], r["y"]), []).append(
                {"rec": r["id"], "ts": r["ts"], "a": r["a"], "stream": r["stream"], "kind": r["kind"]})
        outs = man.setdefault("outings", [])
        outs.append({"id": o["id"], "ended": ended, "key": o["key"], "by": o["by"],
                     "cleaning_s": round(o["cleaning_s"], 1), "pauses_s": round(o["pauses_s"], 1), "pct": round(pct),
                     "quiet": o["quiet"], "pauses": [[r["x"], r["y"]] for r in o["recs"] if r["kind"] == "pause"
                                                     and r["x"] is not None], "n": len(o["pauses"]), "judged": JUDGE_V, **self._mark()})
        man["outings"] = last_outings(outs)

    def _stairs(self, floor_id: str) -> list:
        h3 = self.hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D)
        data = getattr(h3, "data", None)
        return P.stairs_of((data or {}).get("pieces") if isinstance(data, dict) else None, floor_id)

    async def _frame_check(self, drv: vr.RobotDriver, lk: dict, payload: Any) -> str:
        """§21.6.4: the link still carries this robot's map, its frame unmoved. Valetudo: the map the tick read."""
        try:
            bad = drv.check_link(lk)
            if not bad:
                vmap = payload if lk.get("format") == "valetudo" else await drv.plan_map()
                bad = await drv.map_changed(lk, vmap)
                bad = bad or await vr.frame_moved(self.hass, lk, vmap)
        except (vr.RobotError, vi.VacuumImportError, AddressRefused):
            bad = "map_unknown"
        return "ok" if bad is None else "moved"

    # ── the decision ─────────────────────────────────────────────────────────

    async def _plan_ctx(self, o: dict, lk: dict) -> dict:
        """What the pick needs, worked out once per outing from the manifest and the records."""
        if o["plan"] is not None:
            return o["plan"]
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        store = await BS.store_for(self.hass)
        man = store.data
        fl = o["floor_id"]
        rooms_flat = self._rooms_flat()
        stairs = self._stairs(fl)
        reached = {(int(c[0]), int(c[1])) for c in (man.get("reached") or {}).get(fl, [])}
        cands = P.candidates(fl, reached, rooms_flat, _dock_xy(lk), stairs, innermost_on(self.hass))
        data, outings, answers = S.split(await store.async_records())
        # After the last wait: a switch changed during it (another robovac's async_set dropping this plan) is in the
        # plan stored here. A survey cell set aside (survey_kept) is no cell to pause at either: its readings are points.
        cells = (man.get("survey") or {}).get(fl) or []
        survey = self.survey_kept(cells, fl)
        aside = self._aside(cells, fl)
        area = [c for c in cands if (not o["rooms"] or c["room"] in o["rooms"]) and c["id"] not in aside]
        wob = S.wobble_m([r for r in data if self._ours(r)]).get(self._rid())
        o["moved_m"] = min(MOVED_MAX_M, max(MOVED_IN_PAUSE_M, MOVED_WOBBLE_X * wob)) if wob else MOVED_IN_PAUSE_M
        recs_xy = [[r["truth"]["x_m"], r["truth"]["y_m"]] for r in data
                   if (r.get("truth") or {}).get("floor_id") == fl and r["truth"].get("x_m") is not None]
        loc = _local(_now())
        off = loc.utcoffset().total_seconds() if loc.utcoffset() is not None else 0.0
        ctx = {"floor_id": fl, "rooms_flat": rooms_flat, "room_rw": S.room_rw(data, outings, answers, survey, fl),
               "overlap": P.overlap(rooms_flat, fl), "stairs": stairs, "records_xy": recs_xy,
               "visits": man.get("visits") or {}, "utc_offset_s": off}
        ref_cell = P.reference_cell([c for c in cands if c["id"] not in aside], stairs)
        was = (man.get("reference") or {}).get(fl) or {}
        # This robot's own cleans of this kind only (robot_fleet.py: the keys are the same for every robot).
        hist = [float(x["cleaning_s"]) for x in man.get("outings") or [] if x.get("key") == o["key"] and self._ours(x)]
        areas = P.room_areas(reached, rooms_flat, fl, innermost_on(self.hass))
        a_m2 = sum(v for k, v in areas.items() if not o["rooms"] or k in o["rooms"]) or None
        o["forecast_s"] = P.forecast_s(hist, a_m2)
        o["planned"] = P.planned(o["forecast_s"])
        # survey_clear: every cell, set aside or not, that a pause keeps clear of (a set-aside cell keeps its own
        # clearance: the switch opens no new spots to pause at round it).
        o["plan"] = {"by_id": {c["id"]: c for c in cands if c["id"] not in aside}, "area": area, "survey": survey,
                     "survey_clear": cells, "aside": aside,
                     "visits": man.get("visits") or {}, "ctx": ctx, "recent": P.recent_xy(man.get("outings") or []),
                     "reference": {"cell": ref_cell, "last": was.get("last") if was.get("cell") == ref_cell else None}
                     if ref_cell else {},
                     "values": {c["id"]: P.value(c, ctx) for c in area}}
        return o["plan"]

    async def _decide(self, now: float, job: dict, lk: dict, spot: dict) -> None:
        o = self.o
        if self._deciding or self.r is not None or self.stuck is not None or o is None:
            return
        self._deciding = True
        try:
            await self._gates(now, job, lk, spot, o)
        finally:
            self._deciding = False

    async def _gates(self, now: float, job: dict, lk: dict, spot: dict, o: dict) -> None:
        hass, cfg = self.hass, self.cfg()
        anc = lk.get("anchored") if isinstance(lk.get("anchored"), dict) else {}
        if o.get("how") == MAPPING and anc.get("at") and anc.get("at") != o.get("frame_anchor"):
            # The link was lined up from the dock during this mapping run (vacuum_import.VacuumStore._anchor_mapping):
            # its frame is checked again from the start, with its tries back, and the track so far (in the frame
            # before) is dropped, so neither the track check nor the floor reached learns from it.
            o["frame_anchor"] = anc["at"]
            o["frame"], o["frame2"], o["frame_tries"], o["frame_at"], o["track"] = None, None, 0, 0.0, []
        if not (self.on and self._allowed()):                                       # 1
            return
        if self._run_busy():                                                        # 2
            return
        drv = self._drv()
        if not drv.can_pause_resume():                                              # 3
            self._quiet(o, "no_pause_resume")
            return
        if o["by"] != "padspan" and not cfg.get("outside"):                         # 4
            self._quiet(o, "outside")
            if self._skip_once(o, "outside"):
                vi.count_event(hass, "robot_dwell:skip_outside")
            return
        bp = cfg.get("bypass")
        if isinstance(bp, dict) and bp.get("outing") == o["id"]:                    # 5
            o["bypassed"] = True
            self._quiet(o, "bypassed")
            return
        if o["stopped"]:                                                            # 6
            return
        if isinstance(cfg.get("tag_off"), dict):                                    # 6c: the tag fell off
            self._quiet(o, "tag_off")
            return
        if o.get("how") == MAPPING and cfg.get("mapping_failed") is True:           # 6b: its F1 failed
            self._quiet(o, "resume_failed")
            return
        mode = job.get("mode")
        if o.get("how") != MAPPING and not (mode == "vacuum" or (cfg.get("mop") is True and mode in ("mop", "both"))):   # 7
            self._quiet(o, "mop")
            if self._skip_once(o, "mop"):
                vi.count_event(hass, "robot_dwell:skip_mop")
            return
        pos = (self._pose["x"], self._pose["y"])
        if not self._cleaning_now(job, pos, lk):                                    # 8
            return
        if o["cleaning_s"] < P.FIRST_MIN_S:                                         # 9
            return
        bat = job.get("battery")
        if not isinstance(bat, (int, float)) or bat < vr.RUN_MIN_BATTERY:          # 10
            if self._skip_once(o, "battery"):
                vi.count_event(hass, "robot_dwell:skip_battery")
            return
        if o["frame"] is None:                                                      # 11
            if now < float(o.get("frame_at") or 0.0):
                return
            o["frame"] = await self._frame_check(drv, lk, self._payload)
            self._keep_open(o)
        if o["frame"] == "ok" and o["frame2"] is None and len(o["track"]) >= FRAME_MIN_SAMPLES:
            o["frame2"] = True
            if not self._frame_track_ok(o, lk):
                o["frame"] = "moved"
        # A mapping run's map still growing, or its dock not shown yet (the camera may show none for its first
        # seconds, and its map is lined up from the dock once it does): checked again a minute later. A try is used
        # up only once its dock shows.
        no_dock = callable(getattr(drv, "charger_pose", None)) and drv.charger_pose() is None
        if o["frame"] != "ok" and o.get("how") == MAPPING and (no_dock or int(o.get("frame_tries") or 0) < FRAME_TRIES):
            o["frame_tries"] = int(o.get("frame_tries") or 0) + (0 if no_dock else 1)
            o["frame"], o["frame2"], o["frame_at"] = None, None, now + FRAME_RETRY_S
            return
        if o["frame"] != "ok":
            self._stop(o, "frame")
            if self._skip_once(o, "frame"):
                vi.count_event(hass, "robot_dwell:skip_frame")
            return
        if not o["seed_tried"] and o["frame2"] is True and o.get("how") != MAPPING:
            # A link whose saved map has not seeded the floor reached yet (one made before 2026-12-01: the owner's):
            # seeded once both its frame checks have passed (the track check against the floor reached as it was,
            # never one it seeded itself), and this clean's plan worked out again from it.
            o["seed_tried"] = True
            if await async_seed_reached(hass, self.vs, lk):
                o["plan"] = None
        if now - self._pose["fresh_t"] > FRESH_POSE_S:                              # 12
            return
        if o["stats0"] is None:                                                     # 13
            o["stats0"] = await self._stats(drv)
        if not o["stats0"] or o["stats0"].get("area") is None or o["stats0"].get("time") is None:
            self._stop(o, "no_pause_resume")
            return
        heard = vr.tag_heard(hass, self._tag()).get("age_s")                       # 14
        if heard is None or heard > HEARD_S or o["came_off"]:
            self._stop(o, "tag_off" if o["came_off"] else "not_heard")
            if not o["came_off"] and self._skip_once(o, "not_heard"):
                vi.count_event(hass, "robot_dwell:skip_not_heard")
            return
        plan = await self._plan_ctx(o, lk)                                          # 15
        if not plan["by_id"]:
            # No floor this robot is known to reach here yet (the first clean on a floor): this clean learns it, and
            # pauses start with the next one. Said, where it said nothing until 2026-11-29.
            self._quiet(o, "learning")
        cid = P.cell_of(o["floor_id"], pos[0], pos[1])
        here = plan["by_id"].get(cid)
        here = dict(here, a=self._pose.get("a")) if here else None
        st = {"scope": o["scope"], "level": vu.level_picked(self.vs), "now": now, "cleaning_s": o["cleaning_s"],
              "forecast_s": o["forecast_s"],
              "pauses": o["pause_xy"], "recent": plan["recent"], "survey": plan["survey"], "visits": plan["visits"],
              "survey_clear": plan["survey_clear"],
              "reference": plan["reference"], "area": plan["area"], "ctx": plan["ctx"], "values": plan["values"]}
        res = P.pick(here, st)
        if res.get("stream") is None:
            return
        if not P.budget_ok(self._pauses_s(now), o["cleaning_s"]):                  # 16
            o["budget_blocked"] = True
            if self._skip_once(o, "budget"):
                vi.count_event(hass, "robot_dwell:skip_budget")
            return
        job0 = await self._stats(drv)
        if not job0 or job0.get("area") is None or job0.get("time") is None or job0.get("status") != "cleaning":
            return
        self._begin(o, res, here, job0, drv, lk)

    async def _stats(self, drv: vr.RobotDriver) -> dict | None:
        try:
            return await drv.beacon_job(stats=True)
        except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError):
            return None

    # ── the reading ──────────────────────────────────────────────────────────

    def _begin(self, o: dict, res: dict, here: dict, job0: dict, drv: vr.RobotDriver, lk: dict) -> None:
        visits = (o["plan"] or {}).get("visits") or {}
        r = {"id": BS.new_id("bp"), "outing": o["id"], "stream": res["stream"], "cell": res["cell"],
             "value": res.get("value"), "n": len(o["pauses"]) + 1, "phase": "send", "end": None,
             "x_m": here["x_m"], "y_m": here["y_m"], "room": here.get("room") or "", "floor_id": o["floor_id"],
             "new": not any(v.get("kind", "pause") == "pause" for v in visits.get(res["cell"]) or []),
             "aside": set((o["plan"] or {}).get("aside") or ()),
             "job0": job0, "job1": None, "continued": None, "retried": False, "cut": None, "sent": None,
             "settled": None, "t0_mono": None, "resume_sent": None, "resumed": None, "positions": [], "polls": [],
             "psm": [], "status0": None, "task0": None, "battery0": None, "status1": None, "task1": None,
             "battery1": None, "silent0": {x["source"] for x in vi.tag_samples(self.hass, self._tag(), SILENT_WINDOW_S)},
             "done": asyncio.Event(), "resumed_ev": asyncio.Event(), "made": False, "kind": drv.kind,
             "how": o["how"], "by": o["by"], "valetudo": isinstance(drv, vr.ValetudoRestDriver),
             "camera": lk.get("read") == "camera_attrs", "lk": lk,
             "cleaning_s0": o["cleaning_s"], "pauses_s0": self._pauses_s(_now())}
        self.r = r
        self._drop_still()
        # A pause in a small room is its reading, read standing, the better: a visit there is given up. One the robot
        # has stepped out of (outside, ROOM_OUT_S not up yet) is no longer where it pauses: it ends as on an exit.
        if self._room is not None and self._room["out"]:
            self._room_write(self._room_end())
        else:
            self._drop_room()
        self._task = _spawn(self.hass, self._reading(r, drv), "padspan_ha beacon reading")

    async def _reading(self, r: dict, drv: vr.RobotDriver) -> None:
        try:
            await self._reading_steps(r, drv)
        except asyncio.CancelledError:
            # Cancelled (Home Assistant cancels its background tasks as it stops): B2, a robot paused here is resumed,
            # SHUTDOWN_S at most. open stays saved unless the resume went: the next start recovers it.
            if r.get("settled") and not r.get("resume_sent") and (r.get("end") or (None, True))[1] is not False:
                r["resume_sent"] = _now()
                try:
                    await asyncio.wait_for(drv.resume_job(context=self._ctx()), SHUTDOWN_S)
                    r["resume_ok"] = True
                except Exception:  # noqa: BLE001 — the restart recovery has it
                    _quiet_error("robot_beacon:resume_cancelled")
            raise
        except Exception:  # noqa: BLE001 — B2: on any doubt the robot is resumed
            _quiet_error("robot_beacon:pause")
            if r.get("settled") and not r.get("resume_sent") and (r.get("end") or (None, True))[1] is not False:
                await self._resume(r, drv, None)
        finally:
            if r.get("sampler") is not None:
                r["sampler"].stop()
            if self.r is r:
                self.r = None
            r["done"].set()
            r["resumed_ev"].set()
            if not self.on and self.o is not None:
                self._side_task(self._finish_outing(self._close_outing("off"), "off"), "padspan_ha beacon outing")

    async def _job_read(self, r: dict, drv: vr.RobotDriver, stats: bool = False, fresh: bool = False) -> dict | None:
        now = _now()
        if r["valetudo"] and not stats and not fresh and now - r.get("read_t", -1e9) < vr.POLL_S and r.get("last_job"):
            return r["last_job"]
        try:
            job = await drv.beacon_job(stats=stats)
        except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError):
            return None
        r["read_t"], r["last_job"] = now, job
        if not stats:
            self._job, self._job_t = job, now
        return job

    async def _reading_steps(self, r: dict, drv: vr.RobotDriver) -> None:
        hass, o = self.hass, self.o
        if o is None:
            return
        cfg = self._cfgw()
        # 1. Write-ahead, then Pause.
        ctx = self._ctx()
        t_send = _now()
        until = t_send + PAUSE_S + RESUME_ALLOW_S
        cfg["open"] = {"rec": r["id"], "outing": o["id"], "sent": t_send, "until": until, "x_m": r["x_m"],
                       "y_m": r["y_m"], "floor_id": r["floor_id"], "room": r["room"],
                       "job": {k: r["job0"].get(k) for k in ("status", "task", "area", "time", "mode")}, "asked": False}
        oo = cfg.get("outing_open")
        if isinstance(oo, dict):
            oo["pauses"] = list(oo.get("pauses") or []) + [r["id"]]
            oo["pauses_s"], oo["cleaning_s"] = round(o["pauses_s"], 1), round(o["cleaning_s"], 1)
            oo["frame"] = o["frame"]
        await self.vs.async_save()
        r["sent"] = t_send
        o["open_since"] = t_send
        self._prev_clean_t = None
        refused = False
        try:
            await drv.pause_job(context=ctx)
        except (vr.RobotError, AddressRefused):
            # Refused, or its answer lost: a slow cloud's Pause goes on after the wait for it gave up, and a robot can
            # act on a request whose answer never came. B2: watched as long again from here, resumed if it paused.
            refused = True
        t_watch = _now() if refused else t_send
        # 2. Settle.
        r["phase"] = "settle"
        resume = True
        read = False                                     # the robot was read at least once
        while True:
            el = _now() - t_send
            if r["end"]:
                r["cut"], resume, _c = r["end"]
                break
            job = await self._job_read(r, drv)
            read = read or job is not None
            st = (job or {}).get("status")
            if st == "error":
                r["cut"], resume = "error", False
                break
            if st == "returning" or (job or {}).get("returning_paused") is True:
                r["cut"] = "landed_on_return"
                vi.count_event(hass, "robot_dwell:landed_on_return")
                break
            if st == "paused":
                if el <= PAUSE_SHOW_S and not refused:
                    self._settle(r, job)
                    break
                r["cut"] = "late_pause"
                break
            if _now() - t_watch >= PAUSE_LATE_S:
                self._stop(o, "no_pause")
                vi.count_event(hass, "robot_dwell:pause_failed")
                o["pauses_s"] += max(0.0, _now() - t_send)
                o["open_since"] = None
                if read:
                    self._no_pause_made(cfg, r)          # seen going on all along: nothing to resume
                    await self.vs.async_save()
                    return
                # Not read once in all that time: whether it paused can't be told. B2: the stuck line asks, and its
                # Resume reads the robot first (nothing is sent unless it is paused); open stays saved until then.
                r["cut"] = "no_resume"
                self.stuck = {"why": "no_resume", "since": _iso(_now()), "room": r["room"]}
                await self.vs.async_save()
                await self._write_pause(r, drv)
                return
            await _sleep(1.0 if not r["valetudo"] else vr.POLL_S or 1.0)
        # 3. Listen until t0 + 90 s.
        if r["settled"] and not r["cut"]:
            r["phase"] = "listen"
            x0, y0 = (self._pose or {}).get("x", r["x_m"]), (self._pose or {}).get("y", r["y_m"])
            # Where it stopped: the position reported before the Pause showed can be seconds old (Home Assistant's
            # Dreame integration reports one every ~3 s), so the last one reported after it shows, within
            # POSE_CATCHUP_S, is where it stands; only a move from there is someone else's. 2026-12-08, the owner's
            # P10 in the Bedroom Bath: that catch-up read as 0.41 m moved two seconds in, nothing was sent, and the
            # clean stood paused for 40 minutes.
            catch_t = r["settled"]
            # The owner's 30 % is never passed: pause time runs from Pause sent, so a slow settle shortens the
            # listen rather than the budget giving way (budget_ok allowed PAUSE_S + RESUME_ALLOW_S from t_send).
            budget_end = t_send + P.BUDGET_SHARE * r["cleaning_s0"] - r["pauses_s0"] - RESUME_ALLOW_S
            while True:
                if _now() - r["settled"] >= PAUSE_S or _now() >= budget_end:
                    break
                if r["end"]:
                    r["cut"], resume, _c = r["end"]
                    break
                if not self.on:
                    r["cut"] = "off"
                    break
                if not self._allowed():
                    r["cut"] = "addon"
                    break
                if not self.vs.link_on():
                    r["cut"] = "link_off"
                    break
                r["sampler"].poll()
                job = await self._job_read(r, drv)
                if job is not None:
                    if job.get("status") == "error":
                        r["cut"], resume = "error", False
                        break
                    if job.get("status") == "cleaning" and _now() - r["settled"] <= POSE_CATCHUP_S:
                        await _sleep(1.0)                # its old status still arriving; cleaning after that is someone's
                        continue
                    if job.get("status") != "paused":
                        r["cut"], resume = "not_paused", False
                        break
                    bat = job.get("battery")
                    if isinstance(bat, (int, float)) and bat < vr.RUN_MIN_BATTERY:
                        r["cut"] = "battery"
                        break
                p = self._pose
                if p is not None and catch_t < float(p.get("fresh_t") or 0.0) <= r["settled"] + POSE_CATCHUP_S:
                    catch_t = p["fresh_t"]
                    if math.hypot(p["x"] - x0, p["y"] - y0) > CATCHUP_STEP_M:
                        del r["positions"][:-1]          # still stopping: where it stands starts here
                    x0, y0 = p["x"], p["y"]
                if p is not None and math.hypot(p["x"] - x0, p["y"] - y0) > float(o.get("moved_m") or MOVED_IN_PAUSE_M):
                    # Its position moved while its status still says paused (it says nothing else: someone driving it
                    # or lifting it changes the status, caught above): its map's own wobble, or the map drawn again.
                    # The reading is cut, and the robot is resumed: the pause is still PadSpan's (2026-12-14, the
                    # owner's P10 left standing paused 7 minutes, and 40 minutes on 12-08, by this).
                    r["cut"] = "moved"
                    break
                await _sleep(1.0)
            r["sampler"].stop()
            if r["cut"] == "moved":
                # Read again a few seconds on: someone's command in the maker's app (Home, say) shows in its status by
                # then, and is never overruled. Still paused: PadSpan's own pause, resumed. Unreadable: the stuck line.
                await _sleep(MOVED_RECHECK_S)
                job = await self._job_read(r, drv, fresh=True)
                resume = bool(job) and job.get("status") == "paused" and not r["end"]
                r["moved_unread"] = job is None
        r["phase"] = "resume"
        if r["settled"]:
            r["made"] = True
            vi.count_event(hass, "robot_dwell:pause_made")
        if r["cut"] == "skip":
            vi.count_event(hass, "robot_dwell:skip_pressed")
        # Hands off: someone else's command, an unasked change or the robot's own error has the robot now.
        if not resume:
            if r["cut"] == "error":
                if self._skip_once(o, "error"):          # _account stops the clean's readings while the error lasts
                    vi.count_event(hass, "robot_dwell:skip_error")
            else:
                self._stop(o, "owner")
                vi.count_event(hass, "robot_dwell:cut_by_owner")
            if r["cut"] == "moved" and r.get("moved_unread"):
                # Not readable: whether it is still paused can't be told. B2: the stuck line asks, and its Resume reads
                # the robot first. open stays saved until it is seen not paused.
                self.stuck = {"why": "no_resume", "since": _iso(_now()), "room": r["room"]}
                await self.vs.async_save()
                await self._write_pause(r, drv)
                return
            cfg["open"] = None
            await self._write_pause(r, drv)
            return
        # 4.-5. Resume, and see it shown.
        end_ctx = r["end"][2] if r["end"] else None
        shown = await self._resume(r, drv, end_ctx)
        if r.get("errored"):
            cfg["open"] = None
            await self._write_pause(r, drv)
            return
        if not shown:
            r["cut"] = r["cut"] or "no_resume"
            vi.count_event(hass, "robot_dwell:resume_failed")
            cfg["resume_failed"] = int(cfg.get("resume_failed") or 0) + 1
            self._stop(o, "resume_failed")
            self.stuck = {"why": "no_resume", "since": _iso(_now()), "room": r["room"]}
            self._auto_off_check(cfg)
            await self.vs.async_save()
            await self._write_pause(r, drv)                # open stays saved until Cleaning is seen
            return
        # 6. The job check, JOB_CHECK_S after Cleaning is seen again (after a pause that showed).
        unload = bool(r["end"] and r["end"][0] == "unload")
        check = bool(r["settled"] or r["cut"] == "late_pause") and not unload
        r["phase"] = "check"
        t_seen = _now()
        while check and _now() - t_seen < JOB_CHECK_S and not (r["end"] and r["end"][0] == "unload"):
            await _sleep(1.0)
        if check and not (r["end"] and r["end"][0] == "unload"):
            r["job1"] = await self._job_read(r, drv, stats=True)
            # An error by now is the robot's, answered as one (_account): never a resume that failed.
            r["continued"] = None if (r["job1"] or {}).get("status") == "error" else _continued(r["job0"], r["job1"])
            mapping = (o or {}).get("how") == MAPPING
            if r["continued"] is False and mapping:
                # The mapping run's own: its pauses end here, and no later mapping run gets any until the program is
                # turned on again (its F1); the F1 and the auto-off of cleans are not touched.
                vi.count_event(hass, "robot_dwell:mapping_resume_failed")
                cfg["mapping_failed"] = True
                if o is not None:
                    self._stop(o, "resume_failed")
            elif r["continued"] is False:
                vi.count_event(hass, "robot_dwell:resume_failed")
                cfg["resume_failed"] = int(cfg.get("resume_failed") or 0) + 1
                self._stop(o, "resume_failed")
            if cfg.get("f1") is None and r["continued"] is not None and not mapping:
                if r["continued"]:
                    cfg["f1"] = "passed"
                    vi.count_event(hass, "robot_dwell:f1_passed")
                else:
                    # The first resume on this install did not carry on with the same clean: off here. The robot is
                    # left cleaning: sending it home would end the clean the person asked for (contracts §21.13).
                    cfg["f1"], cfg["on"], cfg["off_why"] = "failed", False, "f1_failed"
                    vi.count_event(hass, "robot_dwell:f1_failed")
                    vi.count_event(hass, "robot_dwell:auto_off")
                    self._unregister()
            self._auto_off_check(cfg)
            if r["continued"]:
                # Two failures IN A ROW turn the program off, not two ever (2026-12-14, the owner: Heavy "stays on
                # unless changed by user"; two cloud hiccups weeks apart must not end it).
                cfg["resume_failed"] = 0
                vi.count_event(hass, "robot_dwell:pause_resumed")
        # 7. The record.
        cfg["open"] = None
        await self._write_pause(r, drv)

    @staticmethod
    def _no_pause_made(cfg: dict, r: dict) -> None:
        """A Pause that did not take: nothing is open, and a restart holds no reading for it."""
        cfg["open"] = None
        oo = cfg.get("outing_open")
        if isinstance(oo, dict):
            oo["pauses"] = [p for p in oo.get("pauses") or [] if p != r["id"]]

    def _auto_off_check(self, cfg: dict) -> None:
        if cfg.get("on") is True and int(cfg.get("resume_failed") or 0) >= 2:
            cfg["on"], cfg["off_why"] = False, "resume_failed"
            vi.count_event(self.hass, "robot_dwell:auto_off")
            self._unregister()

    def _settle(self, r: dict, job: dict) -> None:
        r["settled"], r["t0_mono"] = _now(), _mono()
        r["status0"], r["task0"], r["battery0"] = job.get("status"), job.get("task"), job.get("battery")
        if self._pose is not None:
            r["positions"].append((r["settled"], round(self._pose["x"], 3), round(self._pose["y"], 3),
                                   self._pose.get("a")))
        r["sampler"] = StopSampler(self.hass, self._tag(), timed=True)
        r["sampler"].start()

    async def _resume(self, r: dict, drv: vr.RobotDriver, ctx) -> bool:
        """Resume, then see it shown within RESUME_SHOW_S (one retry). A refused resume is tried every 30 s for
        RECOVER_WAIT_S with the stuck line shown. Whether it showed."""
        if ctx is None:
            ctx = self._ctx()
        else:
            self._mine(ctx)
        r["resume_sent"] = _now()
        t_first = r["resume_sent"]
        while True:
            try:
                await drv.resume_job(context=ctx)
                r["resume_ok"] = True
                break
            except Exception:  # noqa: BLE001 — a robot that cannot be reached now: tried again, stuck shown
                _quiet_error("robot_beacon:resume")
                self.stuck = self.stuck or {"why": "no_resume", "since": _iso(_now()), "room": r["room"]}
                if _now() - t_first >= RECOVER_WAIT_S or (r["end"] and r["end"][0] == "unload"):
                    return False
                await _sleep(RECOVER_RETRY_S)
                # Read before it is tried again: one no longer paused (sent home meanwhile, docked, stopped on an error)
                # would be set off anew by a Start.
                job = await self._job_read(r, drv, fresh=True)
                if job is not None and job.get("status") != "paused":
                    break
        r["resumed_ev"].set()
        for attempt in (0, 1):
            t = _now()
            while _now() - t < RESUME_SHOW_S:
                job = await self._job_read(r, drv)
                if (job or {}).get("status") == "error":
                    r["errored"] = True              # it went on and stopped on an error: no second Start
                    self.stuck = None
                    if self.o is not None and self.o.get("open_since"):
                        self.o["pauses_s"] += max(0.0, _now() - self.o["open_since"])
                        self.o["open_since"] = None
                    return False
                if job is not None and self._shown(r, job):
                    self.stuck = None
                    r["resumed"] = _now()
                    r["status1"], r["task1"], r["battery1"] = job.get("status"), job.get("task"), job.get("battery")
                    o = self.o
                    if o is not None and o.get("open_since"):
                        o["pauses_s"] += max(0.0, r["resumed"] - o["open_since"])
                        o["open_since"] = None
                    self._prev_clean_t = None
                    return True
                await _sleep(1.0)
            if attempt == 0 and (job or {}).get("status") in (None, "paused"):
                r["retried"] = True
                try:
                    await drv.resume_job(context=ctx)
                except (vr.RobotError, AddressRefused):
                    pass
        return False

    def _shown(self, r: dict, job: dict) -> bool:
        st = job.get("status")
        if st in ("returning", "docked"):
            return True
        if st != "cleaning":
            return False
        if not r["camera"]:
            return True
        # Where camera events come: moved, or no new sample yet to say it is standing (a slow cloud map).
        p = self._pose
        if p is None or p["fresh_t"] <= r["resume_sent"]:
            return True
        last = r["positions"][-1] if r["positions"] else None
        return last is None or math.hypot(p["x"] - last[1], p["y"] - last[2]) > vi.WALK_STILL_M

    async def _write_pause(self, r: dict, drv: vr.RobotDriver) -> None:
        hass, o = self.hass, self.o
        lk = r["lk"]
        tag = self._tag()
        positions = r["positions"]
        tr = _truth(positions, lk)
        fl = r["floor_id"]
        if tr["x_m"] is None:
            tr["x_m"], tr["y_m"] = r["x_m"], r["y_m"]
        room = vi.room_of(hass, fl, tr["x_m"], tr["y_m"])
        d = _dock_xy(lk)
        sm = r.get("sampler")
        timed = sm.timed if sm is not None else {}
        if timed:
            rx, mode = _bins(timed, r["t0_mono"], PAUSE_S), sm.mode
        else:
            span = (r["resume_sent"] or _now()) - (r["settled"] or _now())
            rx = _buffer_bins(vi.tag_samples(hass, tag, max(1.0, span) + 2)) if r["settled"] else {}
            mode = "buffer"
        heard = set(rx)
        rec = {"v": 1, "kind": "pause", "id": r["id"], "ts": _now(), "outing": r["outing"], "stream": r["stream"],
               "cell": P.cell_of(fl, tr["x_m"], tr["y_m"]), "value": r["value"], "n": r["n"],
               "of": max(r["n"], (o or {}).get("planned") or 0),
               "truth": {"x_m": tr["x_m"], "y_m": tr["y_m"], "spread_m": tr["spread_m"], "drift_m": tr["drift_m"],
                         "floor_id": fl, "room": room, "edge_m": S.edge_m(self._rooms_flat(), room, tr["x_m"], tr["y_m"]),
                         "a0": tr["a0"], "a1": tr["a1"], "positions": tr["positions"], "map_id": str(lk.get("map_id") or ""),
                         "robot_map_id": lk.get("robot_map_id"), "link": _h8(lk.get("to_m")),
                         "frame": (o or {}).get("frame") or "ok",
                         "dock_m": round(math.dist((tr["x_m"], tr["y_m"]), d), 2) if d else None},
               "robot": {"kind": r["kind"], "by": r["by"], "how": r["how"], "mode": (o or {}).get("mode"),
                         "status0": r["status0"], "task0": r["task0"], "status1": r["status1"], "task1": r["task1"],
                         "battery0": r["battery0"], "battery1": r["battery1"], "sent": r["sent"], "settled": r["settled"],
                         "resume_sent": r["resume_sent"], "resumed": r["resumed"],
                         "job0": {"area": r["job0"].get("area"), "time": r["job0"].get("time")},
                         "job1": {"area": (r["job1"] or {}).get("area"), "time": (r["job1"] or {}).get("time")}
                         if r["job1"] else None,
                         "continued": r["continued"], "retried": r["retried"], "cut": r["cut"]},
               "readings": {"t0": r["settled"], "sampler": mode, "rx": rx, "silent": sorted(r["silent0"] - heard)},
               "polls": r["polls"], "psm": r["psm"], "context": self._context_of(),
               "versions": {**((o or {}).get("versions") or {}), "adv_ms": _adv_ms(timed)}, "tag": "pending"}
        rec["gates"] = S.gates(rec)
        store = await BS.store_for(hass)
        await store.async_append(self._robot_rec(rec))
        if o is not None:
            o["pauses"].append(r["id"])
            o["pause_xy"].append({"x_m": tr["x_m"], "y_m": tr["y_m"], "stream": r["stream"], "new": r["new"]})
            if r["stream"] == "reference":
                o["ref_aside"] = set(r.get("aside") or ())
            o["recs"].append({"id": r["id"], "kind": "pause", "x": tr["x_m"], "y": tr["y_m"], "a": tr["a0"],
                              "stream": r["stream"], "ts": rec["ts"]})
            if r["settled"] and r["cut"] not in S.NOT_PAUSED_CUTS:
                o["read_rooms"].add(room)                # a reading of its room: no room reading there (_room_step)
                readings = [{"source": s, "rssi_samples": [v for _t, v in timed.get(s, [])]} for s in sorted(timed)]
                stop = vu.stop_record(tr["x_m"], tr["y_m"], fl, room, _iso(r["settled"]), _iso(rec["ts"]), readings,
                                      tr["a0"], str(lk.get("map_id") or ""))
                stop["rec"] = r["id"]
                self._watch(o, o["watch"].add(stop))
            self._side_task(self._save_so_far(o), "padspan_ha beacon save as it goes")
        await self.vs.async_save()

    def _watch(self, o: dict, res: tuple) -> None:
        came_off = res[2]
        # The readings' own chain: never undone, even during a live alarm. Under the alarm the clean began with, it only
        # shows that alarm true: "It's back on" still ends it (_back_on; review of 0.38.355).
        if came_off and o.get("came_off_how") != "standing":
            o["came_off_how"] = "watch"
        if came_off and not o["came_off"]:
            o["came_off"], o["known"] = True, _known(o["watch"])
            self._keep_open(o)
            self._stop(o, "tag_off")
            vi.count_event(self.hass, "robot_dwell:tag_off")
            self._raise_tag_off(o, "watch")

    # ── the fell-off alarm (the owner, 2026-12-11: "an emergency sensing routing to detect if the beacon has fallen
    #    off, and a flashing beacon fell off on last run"; phone and Atlas, by form) ──────────────────────────────

    def _live_drop(self, keep_watch: bool = False) -> None:
        """The window going given up (its sampler stopped); keep_watch: the check's anchor and counts stay (a pause)."""
        lv = self._live
        if lv is None:
            return
        self._stop_sampler(lv)
        lv["sampler"] = None
        if not keep_watch:
            self._live = None

    def _live_step(self, now: float, job: dict, lk: dict) -> None:
        """While the outing cleans: every vu.LIVE_WINDOW_S a window (where the robot was, the tag's samples then)
        into the outing's LiveWatch. "off" raises the alarm; "on" clears one standing."""
        o = self.o
        if o is None or not self._tag():
            return
        if job.get("status") != "cleaning" or not self._kind_ok(job):
            self._live_drop(keep_watch=True)
            return
        lv = self._live
        if lv is None or lv.get("outing") != o["id"]:
            lv = self._live = {"outing": o["id"], "watch": vu.LiveWatch(), "sampler": None, "t0": now}
        if lv.get("sampler") is None:
            lv["sampler"], lv["t0"] = self._still_sampler(), now
            return
        self._still_poll(lv)
        if now - lv["t0"] < vu.LIVE_WINDOW_S:
            return
        sm, t0 = lv["sampler"], lv["t0"]
        lv["sampler"], lv["t0"] = self._still_sampler(), now      # the next window starts now
        try:
            got = [{"source": k, "rssi_samples": list(v)} for k, v in sorted((getattr(sm, "samples", None) or {}).items()) if v]
            if not got:                                          # a sampler keeping (time, RSSI) pairs only
                got = [{"source": k, "rssi_samples": [rv for _t, rv in v]}
                       for k, v in sorted((getattr(sm, "timed", None) or {}).items()) if v]
        finally:
            self._stop_sampler({"sampler": sm})
        a, b = t0 - o["t_start"], now - o["t_start"]
        pts = [(float(p[1]), float(p[2])) for p in o["track"] if a <= float(p[0]) <= b]
        if len(pts) < 2 or not got:
            return
        x, y = statistics.median(p[0] for p in pts), statistics.median(p[1] for p in pts)
        fl = o["floor_id"]
        win = vu.stop_record(x, y, fl, vi.room_of(self.hass, fl, x, y), _iso(t0), _iso(now), got)
        win["serial"] = o["watch"].serial()
        said = lv["watch"].step(win)
        if lv["watch"].rode:
            # The readings clearly follow the robot: the tag rode it through the window before (rode_upto), so for
            # every stop made by then too.
            lv["watch"].rode = False
            upto = lv["watch"].rode_upto
            self._live_wrong(o, upto, now)
            if not o.get("came_off"):
                o["watch"].vouch(upto)
        if said == "off" and not o["came_off"]:
            o["came_off"], o["came_off_how"], o["known"] = True, "live", _known(o["watch"])
            o["came_off_at"] = now
            self._keep_open(o)
            self._stop(o, "tag_off")
            vi.count_event(self.hass, "robot_dwell:tag_off_live")
            anchor = lv["watch"].anchor or {}
            self._raise_tag_off(o, "live", str(anchor.get("room") or ""))
        elif said == "on" and isinstance(self.cfg().get("tag_off"), dict):
            self._tag_back("on")

    def _live_wrong(self, o: dict, upto: int | None, now: float) -> bool:
        """The live check's "fell off" for this clean proven wrong by the clean itself (the owner, 2026-12-14: "it has
        never fallen off"): the readings clearly follow the robot again within LIVE_UNDO_S of the alarm, before anyone
        could have put a tag back on, and nobody pressed "It's back on". It never came off, so the clean's readings
        count again, every one of them, and its pauses go on. Whether it was undone."""
        if not (o.get("came_off") and o.get("came_off_how") == "live" and not o.get("owner_back")):
            return False
        if now - float(o.get("came_off_at") or 0.0) > LIVE_UNDO_S or upto is None:
            return False
        o["came_off"], o["came_off_how"], o["known"] = False, None, None
        self._keep_open(o)
        off = self.cfg().get("tag_off")
        if isinstance(off, dict) and off.get("outing") == o.get("id"):
            self._tag_back("on")
        if o.get("stopped") == "tag_off":
            o["stopped"] = None
        if o.get("quiet") == "tag_off":
            o["quiet"] = None
        vi.count_event(self.hass, "robot_dwell:tag_off_wrong")
        return True

    async def _dock_check(self, o: dict, after: dict, store: BS.BeaconStore) -> None:
        """Docked after a clean: the tag's readings against its fingerprint at the dock, the newest night reading of
        this robot no older than DOCK_REF_DAYS and taken with no alarm standing. Clearly apart (vu.apart: more
        receivers than the allowance off by CLEAR_DB or more, past the noise): the tag is not on the robot at the
        dock, so it fell off somewhere during the clean, and the clean's readings are left out (came_off)."""
        if o.get("came_off"):
            return
        now = _now()
        nights = [r for r in await store.async_records(("dock",)) if r.get("when") == "night" and self._ours(r)
                  and not r.get("tag_off") and now - float(r.get("ts") or 0) <= DOCK_REF_DAYS * 86400.0]
        if not nights:
            return
        night = max(nights, key=lambda r: float(r.get("ts") or 0))
        ref = pause_stop(night, top=math.inf, place=(after["x_m"], after["y_m"]))
        if ref is None or not vu.dropped(ref, after):
            return
        o["came_off"], o["came_off_how"], o["known"] = True, "dock", _known(o["watch"])
        self._stop(o, "tag_off")
        vi.count_event(self.hass, "robot_dwell:tag_off_dock")
        self._raise_tag_off(o, "dock")

    def _raise_tag_off(self, o: dict | None, how: str, room: str = "") -> None:
        """The alarm: robot.beacon.tag_off until a clean proves the tag back on or "It's back on" is pressed. No pause
        is made meanwhile (gate 6c); the outing's readings are left out (its came_off). The phone told once a clean."""
        cfg = self._cfgw()
        off = cfg.get("tag_off") if isinstance(cfg.get("tag_off"), dict) else None
        if off is None:
            off = cfg["tag_off"] = {"since": _iso(_now()), "how": how, "outing": (o or {}).get("id"), "room": room,
                                    "told": None}
        oid = (o or {}).get("id") or off.get("outing")
        if off.get("told") != oid:
            off["told"] = oid
            self._side_task(self._tell_tag_off(room or str(off.get("room") or "")), "padspan_ha beacon tag off")
        self._side_task(self.vs.async_save(), "padspan_ha beacon tag off save")

    async def _tell_tag_off(self, room: str) -> None:
        """Every Follow alert target, else Home Assistant's own pick, and Home Assistant's own notification when none
        could take it (as the emergency alarm's notice: flood_latch)."""
        try:
            from .alert_link import atlas_page  # noqa: PLC0415
            from .alert_store import follow_alert_targets  # noqa: PLC0415
            from .presence_coordinator import async_send_follow_notice  # noqa: PLC0415
            link = atlas_page(self.hass, card="robovac", robot=self._rid())   # its card, where "It's back on" is
            where = f" It was last seen moving near the {room}." if room else ""
            title = "PadSpan: the robovac's beacon fell off"
            message = (f"The tag on the robovac seems to have fallen off during its clean.{where} PadSpan left that "
                       "clean's readings out and makes no beacon pauses until the tag is back on. Put it back, then "
                       "press \"It's back on\" on the robovac's card.")
            if await async_send_follow_notice(self.hass, follow_alert_targets(self.hass) or [("", "")], title, message,
                                              "Robovac beacon notice", link,
                                              notification_id=f"padspan_ha_beacon_off_{self._rid()}") == "sent":
                vi.count_event(self.hass, "robot_dwell:tag_off_notified")
        except Exception:  # noqa: BLE001 — a notice must never touch the robot or the clean
            _quiet_error("robot_beacon:tag_off_notice")

    def _tag_back(self, how: str) -> bool:
        """The alarm cleared: proven back on by a clean ("on"), or "It's back on" pressed ("owner"). Whether one stood."""
        cfg = self._cfgw()
        if not isinstance(cfg.get("tag_off"), dict):
            return False
        cfg.pop("tag_off", None)
        self._back_on()
        if how == "owner":
            vi.count_event(self.hass, "robot_dwell:tag_back_owner")
        else:
            vi.count_event(self.hass, "robot_dwell:tag_back_on")
        self._side_task(self.vs.async_save(), "padspan_ha beacon tag back")
        return True

    def _back_on(self) -> None:
        """The alarm a clean started under is over (shown back on by its readings, or said so): its readings count from
        here on, the ones so far stay out. A new tag watch and live check from here (review of 0.38.355): what was read
        while the tag lay is no reading to compare the ones on the robovac with, and a spot near where it lay would
        look like a fall again."""
        o = self.o
        if o is None or o.get("came_off_how") != "standing":
            return
        self._drop_still()
        self._drop_room()
        self._live_drop()
        o["watch"] = vu.TagWatch()
        o["came_off"], o["came_off_how"], o["known"] = False, None, None
        o["out"] = [*o["pauses"], *o["stills"]]
        o["on_at"] = _now()                              # its drive counts from here (S.drive_rule)
        if o.get("quiet") == "tag_off":
            o["quiet"] = None
        self._keep_open(o)

    def _context_of(self) -> dict:
        st = self.hass.states.get("zone.home") if hasattr(self.hass, "states") else None
        try:
            people = int(float(st.state)) if st is not None else None
        except (TypeError, ValueError):
            people = None
        return {"hour": _local(_now()).hour, "people_home": people}

    async def _clear_open(self, cut: str | None = None) -> None:
        """A stuck or asked reading resolved: open cleared, and a restart's pause written (cut restart, no readings)."""
        cfg = self._cfgw()
        op = cfg.get("open")
        cfg["open"] = None
        if self.o is not None:
            self._close_pause_time(_now())
        if cut == "restart" and isinstance(op, dict):
            await self._write_restart(op)
        await self.vs.async_save()

    # ── Skip, Bypass, the settings ──────────────────────────

    async def async_act(self, action: str, *, context=None) -> dict:
        """beacon_skip | beacon_bypass | beacon_unbypass: never refused for the program's state (idempotent). A resume
        that fails raises the driver's RobotError (its code is in the Atlas's closed set)."""
        if action == "beacon_tag_back":
            if self.o is not None and self.o.get("came_off_how") != "standing":
                self.o["owner_back"] = True
            return {"done": "tag_back" if self._tag_back("owner") else "nothing"}
        cfg = self._cfgw() if action != "beacon_skip" else self.cfg()
        r = self.r
        going = r is not None and r.get("phase") in ("send", "settle", "listen") and not r.get("end")
        if action == "beacon_unbypass":
            if "bypass" in cfg:
                cfg.pop("bypass", None)
                if self.o is not None:
                    self.o["bypassed"] = False
                    if self.o.get("quiet") == "bypassed":
                        self.o["quiet"] = None
                await self.vs.async_save()
            return {"done": "unbypassed"}
        if action == "beacon_bypass":
            cfg["bypass"] = {"outing": self.o["id"] if self.o is not None else None, "at": _iso(_now())}
            if self.o is not None:
                self.o["bypassed"] = True
            vi.count_event(self.hass, "robot_dwell:bypass_on")
            await self.vs.async_save()
            if going:
                r["end"] = ("bypass", True, context)
                await self._wait_resumed(r)
            elif self.stuck is not None:
                await self._resume_stuck(context)
            return {"done": "bypassed"}
        if going:
            r["end"] = ("skip", True, context)
            await self._wait_resumed(r)
            return {"done": "skipped"}
        if self.stuck is not None:
            return {"done": "resumed" if await self._resume_stuck(context) else "nothing"}
        return {"done": "nothing"}

    async def _wait_resumed(self, r: dict) -> None:
        try:
            await asyncio.wait_for(r["resumed_ev"].wait(), ACT_WAIT_S)
        except asyncio.TimeoutError:
            pass

    async def _resume_stuck(self, context) -> bool:
        """The stuck line's Resume: the robot's own Start, with the presser's context, only while it is still paused.
        A line out of date (the robot docked, idle or going again since) goes with nothing sent: a Start then would
        begin a new clean nobody confirmed. A robot that can't be read raises its RobotError. Whether it was sent."""
        drv = self._drv()
        job = await drv.beacon_job()
        why = (self.stuck or {}).get("why")
        held = _held(job)
        if held:
            if context is not None:
                self._mine(context)
            await drv.resume_job(context=context if context is not None else self._ctx())
        self.stuck = None
        await self._clear_open(cut="restart" if why == "restart" else None)
        return held

    async def async_set(self, changes: dict) -> None:
        """robot_beacon_set's keys, in order: on, outside, mop, small_rooms; each saved at once. small_rooms off: a
        small room's visit going is given up there and then (its sampler stopped)."""
        if "on" in changes:
            cfg = self._cfgw()
            if changes["on"]:
                cfg["on"] = True
                cfg["since"] = cfg.get("since") or _iso(_now())
                cfg["off_why"] = None
                if cfg.get("f1") == "failed":
                    cfg["f1"] = None
                cfg.pop("mapping_failed", None)
                cfg["resume_failed"] = 0
                await self.vs.async_save()
                self._register()
                await BS.store_for(self.hass)
            elif cfg.get("on") is not False or self.r is not None or self.o is not None:
                cfg["on"] = False
                await self.vs.async_save()
                r = self.r
                if r is not None:
                    if not r.get("end"):
                        r["end"] = ("off", True, None)
                    await self._wait_resumed(r)
                if self.o is not None and self.r is None:
                    await self._finish_outing(self._close_outing("off"), "off")
                self._unregister()
        for k in ("outside", "mop", "small_rooms"):
            if k in changes:
                self._cfgw()[k] = bool(changes[k])
                await self.vs.async_save()
        if self.cfg().get("small_rooms") is not True:
            self._drop_room()
        if "small_rooms" in changes or "on" in changes:
            # The house's cells set aside or back (survey_kept: any robovac's switch, with its program on): every clean
            # going plans anew.
            from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
            for vs in [self.vs, *loaded(self.hass)]:
                bk = getattr(vs, "_beacon", None)
                if bk is not None and bk.o is not None:
                    bk.o["plan"] = None

    # ── restart recovery ─────────────────────────────────────────────────────

    async def _async_recover(self) -> None:
        try:
            await self._recover()
        except Exception:  # noqa: BLE001 — open stays saved: the next start tries again
            _quiet_error("robot_beacon:recover")

    async def _recover(self) -> None:
        hass = self.hass
        cfg = self._cfgw()
        oo = cfg.get("outing_open")
        if isinstance(oo, dict) and oo.get("id"):
            store = await BS.store_for(hass)
            now = _now()
            pauses = [str(p) for p in oo.get("pauses") or []]        # an open one is written below, cut restart
            cl, ps = float(oo.get("cleaning_s") or 0.0), float(oo.get("pauses_s") or 0.0)
            pct = round(100.0 * ps / cl, 1) if cl > 0 else 0.0
            came = oo.get("came_off") is True or (isinstance(cfg.get("tag_off"), dict) and cfg["tag_off"].get("outing") == oo["id"])
            await store.async_append(self._robot_rec({
                "v": 1, "kind": "outing", "id": oo["id"], "ts": now, "started": oo.get("started"), "ended": _iso(now),
                "ended_by": "restart", "by": oo.get("by"), "how": oo.get("how"), "preset": oo.get("preset"),
                "scope": None, "rooms": [], "floor_id": oo.get("floor_id"), "robot_kind": None, "mode": None,
                "frame": oo.get("frame"), "bypassed": False, "quiet": None, "cleaning_s": cl, "pauses_s": ps, "pct": pct,
                "forecast_s": None, "planned": None, "pauses": pauses, "stills": [], "docks": [], "skips": [],
                "tag": {**{str(i): "proven" for i in oo.get("known") or []}, **{str(i): "left_out" for i in oo.get("out") or []}},
                "came_off": came, "track": [], "published": [], "versions": {"padspan": oo.get("padspan")}, "judged": JUDGE_V,
                **_on_at(oo)}))
            man = store.data
            man.setdefault("outings", []).append({"id": oo["id"], "ended": _iso(now), "key": "", "by": oo.get("by"),
                                                  "cleaning_s": cl, "pauses_s": ps, "pct": round(pct), "quiet": None,
                                                  "pauses": [], "n": len(pauses), "judged": JUDGE_V, **self._mark()})
            man["outings"] = last_outings(man["outings"])
            await store.async_save_manifest()
            if (cfg.get("outing_open") or {}).get("id") == oo["id"]:      # a clean may have opened since
                cfg["outing_open"] = None
            # Its points by themselves, once calibration is loaded: a robot left paused is resumed before that.
            self._side_task(self._recover_points(str(oo["id"]), came, oo), "padspan_ha beacon points after a restart")
            bp = cfg.get("bypass")
            if isinstance(bp, dict) and bp.get("outing") == oo["id"]:
                cfg.pop("bypass", None)
            await self.vs.async_save()
        op = cfg.get("open")
        if not isinstance(op, dict):
            return
        # B2, whatever the add-on and the switch say: wait for the robot, then resume, ask, or let it be.
        t_start = _now()
        while True:
            drv = self._drv()
            try:
                drv.ready()
                job = await drv.beacon_job()
                break
            except (vr.RunRefused, vr.RobotError, AddressRefused, vi.VacuumImportError):
                if _now() - t_start >= RECOVER_WAIT_S:
                    await self._ask_restart(op)          # B2: whether it is still paused can't be told, so it is asked
                    return
                await _sleep(RECOVER_RETRY_S)
        live = self.vs.live
        if not _held(job):
            await self._clear_open(cut="restart")
            return
        near = not live or math.hypot(float(live["x_m"]) - float(op.get("x_m") or 0),
                                      float(live["y_m"]) - float(op.get("y_m") or 0)) <= RESTART_NEAR_M
        if near and _now() <= float(op.get("until") or 0) + RECOVER_S:
            r = {"room": op.get("room") or "", "end": None, "camera": False, "positions": [], "valetudo":
                 isinstance(drv, vr.ValetudoRestDriver), "resumed_ev": asyncio.Event(), "retried": False}
            shown = await self._resume(r, drv, None)
            if r.get("errored"):
                await self._clear_open(cut="restart")
            elif shown:
                cfg["resume_failed"] = 0                 # two failures in a row turn it off, not two ever
                vi.count_event(hass, "robot_dwell:resume_after_restart")
                if isinstance(oo, dict) and oo.get("by") == "padspan":
                    # The rest of that clean is still PadSpan's: the outing that opens now binds to it (§21.5).
                    self.vs._beacon_mark = {"how": oo.get("how") or "card", "preset": oo.get("preset"), "at": _now(),
                                            **({"rooms": oo["rooms"]} if isinstance(oo.get("rooms"), list) else {})}
                await self._clear_open(cut="restart")
            else:
                vi.count_event(hass, "robot_dwell:resume_failed")
                cfg["resume_failed"] = int(cfg.get("resume_failed") or 0) + 1
                self.stuck = {"why": "no_resume", "since": _iso(_now()), "room": op.get("room") or ""}
                self._auto_off_check(cfg)
                await self._write_restart(op)            # open stays saved until it is seen not paused
                await self.vs.async_save()
            return
        await self._ask_restart(op)

    async def _recover_points(self, outing_id: str, came_off: bool, oo: dict) -> None:
        t = _now()
        while vu.level_picked(self.vs) not in (None, "off") and _now() - t < RECOVER_WAIT_S \
                and self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION) is None:
            await _sleep(5.0)
        store = await BS.store_for(self.hass)
        ids = [str(r.get("id")) for r in await store.async_records(("pause", "still")) if r.get("outing") == outing_id]
        await self._take_back(outing_id, _tag_words(ids, oo.get("known") or [] if came_off else None, oo.get("out") or []))
        await self._add_points_safe(outing_id)

    async def _ask_restart(self, op: dict) -> None:
        """The card and the Atlas ask "resume it?"; their Resume reads the robot first. open stays saved until the robot
        is seen not paused."""
        self.stuck = {"why": "restart", "since": _iso(_now()), "room": op.get("room") or ""}
        op["asked"] = True
        vi.count_event(self.hass, "robot_dwell:restart_asked")
        await self.vs.async_save()

    async def _write_restart(self, op: dict) -> None:
        """The pause a restart cut: written with cut restart and no readings, which fails its gates."""
        store = await BS.store_for(self.hass)
        rec = {"v": 1, "kind": "pause", "id": str(op.get("rec") or BS.new_id("bp")), "ts": _now(),
               "outing": op.get("outing"), "stream": None,
               "cell": P.cell_of(str(op.get("floor_id") or ""), float(op.get("x_m") or 0), float(op.get("y_m") or 0)),
               "value": None, "n": None, "of": None,
               "truth": {"x_m": op.get("x_m"), "y_m": op.get("y_m"), "floor_id": op.get("floor_id"),
                         "room": op.get("room"), "positions": 0, "frame": None},
               "robot": {"sent": op.get("sent"), "settled": None, "job0": op.get("job"), "cut": "restart"},
               "readings": {"t0": None, "sampler": None, "rx": {}, "silent": []}, "polls": [], "psm": [],
               "context": None, "versions": None, "tag": "pending"}
        rec["gates"] = S.gates(rec)
        await store.async_append(self._robot_rec(rec))

    # ── natural stills and the dock readings (never a command) ───────────────

    def _still_step(self, now: float, job: dict, pos: tuple[float, float], lk: dict, new: bool) -> None:
        """While cleaning and not in a reading: NATURAL_MIN_POS fresh positions within vi.WALK_STILL_M of the first,
        spanning NATURAL_STILL_S, through one link (a still keeps the link its positions were worked out through, and
        is written with it), make a natural still, written when the robot moves on."""
        if self.r is not None or job.get("status") != "cleaning" or not self._kind_ok(job):
            self._drop_still()
            return
        d = _dock_xy(lk)
        if d is None or math.dist(pos, d) < DOCK_NEAR_M:
            self._drop_still()
            return
        if not new:
            return
        s = self._still
        p = self._pose
        if s is not None and s["lk"].get("to_m") == lk.get("to_m") and math.hypot(pos[0] - s["x"], pos[1] - s["y"]) <= vi.WALK_STILL_M:
            s["pos"].append((now, pos[0], pos[1], p.get("a")))
            self._still_poll(s)
            return
        if s is not None and len(s["pos"]) >= NATURAL_MIN_POS and s["pos"][-1][0] - s["pos"][0][0] >= NATURAL_STILL_S:
            self._read_in(s)                              # its room has its reading this clean (_room_step)
            self.o["writing"].append(self._side_task(self._write_still(dict(s), s["lk"], self.o), "padspan_ha beacon still"))
            self._still = None
        self._drop_still()
        # The tag's readings while it stands: the stop sampler a reading uses (its every-packet callback, else each
        # scanner's latest record polled at every fresh position). The sample buffer alone held nothing for a tag
        # that repeats one packet (the owner's P10 tag, 2026-11-29: three stills, no receiver in any of them).
        self._still = {"x": pos[0], "y": pos[1], "pos": [(now, pos[0], pos[1], p.get("a"))], "sampler": self._still_sampler(),
                       "lk": lk}
        self._still_poll(self._still)

    def _still_sampler(self, timed: bool = False) -> StopSampler | None:
        """timed: every packet's (time, RSSI) kept as well, up to its TIMED_MAX (a room's visit: minutes, where the
        plain samples stop at MAX_SAMPLES a receiver)."""
        try:
            sm = StopSampler(self.hass, self._tag(), timed=timed)
            sm.start()
            return sm
        except Exception:  # noqa: BLE001 — no sampler: the buffer's samples, as before
            _quiet_error("robot_beacon:still_sampler")
            return None

    @staticmethod
    def _still_poll(s: dict | None) -> None:
        sm = (s or {}).get("sampler")
        if sm is not None:
            sm.poll()

    @staticmethod
    def _stop_sampler(s: dict | None) -> None:
        sm = (s or {}).get("sampler")
        if sm is not None:
            try:
                sm.stop()
            except Exception:  # noqa: BLE001 — a callback already gone
                _quiet_error("robot_beacon:still_sampler_stop")

    def _drop_still(self) -> None:
        """The still under way given up (its sampler stopped)."""
        self._stop_sampler(self._still)
        self._still = None

    async def _write_still(self, s: dict, lk: dict, o: dict | None = None) -> None:
        """A natural still, or a small room's visit (_room_end: s has its room and its "m2"), as a still record of the
        clean o (None: the one open), and from there one path for both: the tag watch, and calibration by the slider
        (_add_points)."""
        try:
            o = self.o if o is None else o
            if o is None:
                return
            hass = self.hass
            t0, t1 = s["pos"][0][0], s["pos"][-1][0]
            still_s = t1 - t0
            sm = s.get("sampler")
            room_read = "m2" in s
            got, how = [], "buffer"
            if room_read and isinstance(s.get("packets"), dict):
                # A room's visit: every packet heard while it was in the room (_room_end), none from a step outside.
                got = [{"source": k, "rssi_samples": list(v)} for k, v in s["packets"].items() if v]
                how = s.get("how") or "buffer"
            elif sm is not None and sm.samples:
                got = [{"source": k, "rssi_samples": list(v)} for k, v in sm.samples.items()]
                how = sm.mode
            if not got and not s.get("strict"):
                # Nothing heard: the buffer's samples, where they can only be the room's (a visit that stepped out
                # never: they would be the outside's, filed in the room).
                got = vi.tag_samples(hass, self._tag(), still_s + 2)
                how = "buffer"
            tr = _truth(s["pos"], lk)
            fl = o["floor_id"]
            # A room's visit is its room's; a still's room was named as it was decided (_read_in), the same way.
            room = s["room"] if "room" in s else vi.room_of(hass, fl, tr["x_m"], tr["y_m"])
            d = _dock_xy(lk)
            rid = BS.new_id("bs")
            pub = [[round(p[0] - (t0 - o["t_start"]), 1), p[1], p[2], p[3], p[4], None, p[5], p[6], None, *p[7:9]]
                   for p in o["published"] if t0 - o["t_start"] <= p[0] <= t1 - o["t_start"]]
            rec = {"v": 1, "kind": "still", "id": rid, "ts": _now(), "outing": o["id"],
                   "truth": {"x_m": tr["x_m"], "y_m": tr["y_m"], "spread_m": tr["spread_m"], "drift_m": tr["drift_m"],
                             "floor_id": fl, "room": room,
                             "edge_m": S.edge_m(self._rooms_flat(), room, tr["x_m"], tr["y_m"]),
                             "a0": tr["a0"], "a1": tr["a1"], "positions": tr["positions"],
                             "map_id": str(lk.get("map_id") or ""), "robot_map_id": lk.get("robot_map_id"),
                             "link": _h8(lk.get("to_m")), "frame": o.get("frame") or "ok",
                             "dock_m": round(math.dist((tr["x_m"], tr["y_m"]), d), 2) if d else None},
                   "since": _iso(t0), "still_s": round(still_s, 1),
                   # A room reading: its room's outline area (m²), its gates' drift by its spread (S.ROOM_SPREAD_M).
                   **({"room_read": True, "room_m2": s["m2"]} if room_read else {}),
                   "readings": {"t0": t0, "sampler": how, "rx": _buffer_bins(got)},
                   "polls": pub, "versions": o.get("versions"), "tag": "pending"}
            rec["gates"] = S.gates(rec)
            store = await BS.store_for(hass)
            await store.async_append(self._robot_rec(rec))
            o["stills"].append(rid)
            o["recs"].append({"id": rid, "kind": "still", "x": tr["x_m"], "y": tr["y_m"], "a": tr["a0"],
                              "stream": None, "ts": rec["ts"]})
            stop = vu.stop_record(tr["x_m"], tr["y_m"], fl, room, _iso(t0), _iso(t1), got, tr["a0"],
                                  str(lk.get("map_id") or ""))
            stop["rec"] = rid
            self._watch(o, o["watch"].probe(stop))       # a confirmer; a point only on Heavy, once proven (_add_points)
            if room_read:
                vi.count_event(hass, "robot_dwell:room_read")
            else:
                vi.count_event(hass, "robot_dwell:natural_still")
        except Exception:  # noqa: BLE001 — a still not written is a still lost, nothing more
            _quiet_error("robot_beacon:still")
        finally:
            self._stop_sampler(s)

    # ── room readings: a small room's whole visit as one still (never a command) ───────────────────────────────────

    def _small_room(self, floor_id: str, pos: tuple[float, float]) -> tuple[str, float] | None:
        """(the room this position is in, as every reading names its room (vi.room_of), its outline's area in m²) where
        that outline is on this floor and ROOM_READ_M2 or less; None otherwise: in no room, or a bigger one."""
        from .model_store import outline_area_m2  # noqa: PLC0415 - the one area of an outline
        room = vi.room_of(self.hass, floor_id, pos[0], pos[1])
        g = self._rooms_flat().get(room) if room else None
        if not isinstance(g, dict) or str(g.get("floor_id") or "") != floor_id:
            return None
        try:
            m2 = float(outline_area_m2(g))
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            return None                                  # an outline that can't be read is no small room
        return (room, round(m2, 2)) if 0.0 < m2 <= ROOM_READ_M2 else None

    def _small_rooms_on(self) -> bool:
        """robot.beacon.small_rooms on for any robovac of the house with its program on (robot_fleet.loaded, this one's
        own among them): the card shows the switch only while the program is on, so one left on in a program turned
        off sets nothing aside."""
        from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
        for vs in [self.vs, *loaded(self.hass)]:
            b = ((getattr(vs, "data", None) or {}).get("robot") or {}).get("beacon")
            if isinstance(b, dict) and b.get("on") is True and b.get("small_rooms") is True:
                return True
        return False

    def _survey_near(self, r: dict, survey: list) -> list:
        """The kept survey cells a reading keeps its 1 m from (_point_why's "survey"): every one; but a still or a room
        reading filed in a small room (_small_room) while small rooms are read (_small_rooms_on) keeps clear of its
        own room's alone, so a small clean always adds its point (the owner, 2026-12-22, by form, "Point wins": "The 1 m
        rule then only guards survey spots in the reading's own room, so every small clean adds its point. A
        neighbouring room's spot within 1 m loses its clean score"). Its own room's are set aside (survey_kept), so
        none is left. A pause, a reading in a bigger room, the switch off: every one, as ever. Never raises: where a
        room can't be named, every one."""
        tr = r.get("truth") or {}
        if r.get("kind") != "still" or not survey or not isinstance(tr.get("x_m"), (int, float)) \
                or not isinstance(tr.get("y_m"), (int, float)):
            return survey
        try:
            if not self._small_rooms_on():
                return survey
            fl = str(tr.get("floor_id") or "")
            here = self._small_room(fl, (float(tr["x_m"]), float(tr["y_m"])))
            if here is None:
                return survey
            return [c for c in survey if vi.room_of(self.hass, fl, float(c["x_m"]), float(c["y_m"])) == here[0]]
        except Exception:  # noqa: BLE001 — every cell kept clear of, as with the switch off
            _quiet_error("robot_beacon:survey_near")
            return survey

    def _aside(self, cells: list, floor_id: str) -> set:
        """The ids of this floor's survey cells set aside now (survey_kept): none to pause at, nor the stairwell's
        reference (_plan_ctx and _grow alike, so a reference reading's time is the cell's it was read at)."""
        return {c.get("id") for c in cells or ()} - {c.get("id") for c in self.survey_kept(cells, floor_id)}

    def survey_kept(self, cells: list, floor_id: str) -> list:
        """This floor's survey cells as the program uses them. With robot.beacon.small_rooms on, a cell whose centre lies
        in a small room (_small_room) is set aside, and while it is it is no survey cell anywhere: not to pause at, not
        for the points' "survey" rule, not in the scores or the card's counts (the owner, 2026-12-22, by form, "Points
        win": "While the switch is on, rooms of 6 m² or less get no survey spots. ... set aside, not deleted, and comes
        back if the switch goes off"). Decided as it is used, the manifest never changed by it: with the switch off every
        cell is back as it was, its visits with it. _grow lays cells by its own rules whatever the switch (cleaner than
        a second rule there: a cell laid in a small room while it is on is set aside the same way, and is there when it
        goes off, as one laid before). The house's cells and calibration are every robovac's, so they are set aside
        while any robovac of the house has the switch on (_small_rooms_on). The plan keeps a set-aside cell's clearance
        (survey_clear). Never raises: where a room can't be named, every cell is kept."""
        cells = list(cells or [])
        try:
            if not self._small_rooms_on():
                return cells
            return [c for c in cells if not (isinstance(c.get("x_m"), (int, float)) and isinstance(c.get("y_m"), (int, float))
                                             and self._small_room(floor_id, (float(c["x_m"]), float(c["y_m"]))))]
        except Exception:  # noqa: BLE001 — the survey as it is, as with the switch off
            _quiet_error("robot_beacon:survey_kept")
            return cells

    def _room_step(self, now: float, job: dict, pos: tuple[float, float], lk: dict, new: bool) -> None:
        """With robot.beacon.small_rooms on, fed as natural stills are (_still_step), and never a command: while cleaning
        and not in a reading, a visit opens at the first fresh position inside a small room (_small_room), away from the
        dock, and takes every fresh position there through one link. It ends once it has been outside that room (or at
        the dock) ROOM_OUT_S over ROOM_OUT_POS fresh positions in a row, as cleaning stops, or as the link changes under
        it (_room_end). A step outside is none of its places, nor its packets (its "gaps"). Ended in another small room,
        that room's visit starts from its first place there, on the same sampler (_room_next). Mopping, or a clean
        started outside PadSpan, as a still. One a room a clean, and only where the clean has no reading yet: a pause or
        a still in that room is read standing, so either one comes first, and a still made there during the visit ends
        it unwritten (_read_in)."""
        o = self.o
        if o is None or self.cfg().get("small_rooms") is not True or self.r is not None:
            self._drop_room()
            return
        if job.get("status") != "cleaning":
            # Before the kind: a job no longer cleaning is no "clean" any more (its kind "other" heading home), and
            # the owner's Pantry job ended so, cleaning there and then returning.
            self._room_write(self._room_end())
            return
        if not self._kind_ok(job):
            self._drop_room()
            return
        d = _dock_xy(lk)
        if d is None:
            self._drop_room()
            return
        if not new:
            return
        if self._room is not None and self._room["lk"].get("to_m") != lk.get("to_m"):
            # Its places through one link only, as a still's: a link changed under it ends it there, as on an exit.
            self._room_write(self._room_end(left=True))
        at_dock = math.dist(pos, d) < DOCK_NEAR_M
        v, here, m = self._room, None if at_dock else self._small_room(o["floor_id"], pos), _mono()
        a = (self._pose or {}).get("a")
        if v is not None:
            if here is not None and here[0] == v["room"]:
                if v["out"]:                             # back from a step outside: its packets none of the visit's
                    v["gaps"].append(((v["mono"] + v["out"][0][1]) / 2, (v["out"][-1][1] + m) / 2))
                v["pos"].append((now, pos[0], pos[1], a))
                v["mono"], v["out"] = m, []
                self._still_poll(v)
                return
            v["out"].append((now, m, here, pos, a))      # outside, or at the dock: none of its places, its sampler on
            self._still_poll(v)
            if len(v["out"]) < ROOM_OUT_POS or now - v["out"][0][0] < ROOM_OUT_S:
                return
            self._room_next(v, lk)
            return
        if here is not None and here[0] not in o["read_rooms"]:
            self._room = {"room": here[0], "m2": here[1], "pos": [(now, pos[0], pos[1], a)], "lk": lk, "mono": m,
                          "out": [], "gaps": [], "since": None, "sampler": self._still_sampler(timed=True)}
            self._still_poll(self._room)

    def _room_next(self, v: dict, lk: dict) -> None:
        """A visit ended on an exit: written (_room_end); and where the robot went straight on into another small room
        with no reading this clean, that room's visit starts from its first place there, as one opened then would
        have: its places since (the last ones outside the first room, all in that room), and on the same sampler, the
        packets from half-way to its first place (from the first room's cut, where it went straight there)."""
        o = self.o
        run: list = []
        for p in reversed(v["out"]):
            if p[2] is None or (run and p[2][0] != run[-1][2][0]):
                break
            run.append(p)
        run.reverse()
        b = run[0][2] if run else None
        go_on = b is not None and b[0] != v["room"] and b[0] not in o["read_rooms"]
        sm = v.get("sampler")
        self._room_write(self._room_end(hand=go_on))
        if not go_on:
            return
        before = v["mono"] if len(run) == len(v["out"]) else v["out"][-len(run) - 1][1]
        since = (before + run[0][1]) / 2
        timed = getattr(sm, "timed", None)
        if isinstance(timed, dict):
            # The first room's packets are its own now (_room_end): the sampler keeps only the next room's, so they
            # have its whole TIMED_MAX a receiver (a long first visit with a fast tag fills it).
            for k in list(timed):
                timed[k] = [pt for pt in timed[k] if pt[0] > since]
        self._room = {"room": b[0], "m2": b[1], "pos": [(t, xy[0], xy[1], a) for t, _m, _h, xy, a in run], "lk": lk,
                      "mono": run[-1][1], "out": [], "gaps": [], "since": since, "sampler": sm}

    def _room_end(self, left: bool = False, hand: bool = False) -> dict | None:
        """The visit going is over: it, to be written as its room's reading (_room_write, or the clean's write-up when
        the clean ends in it: _finish_outing), when it lasted ROOM_READ_MIN_S or more over ROOM_READ_MIN_POS positions
        or more, its place (their mean) lies in the room (a room bent round a corner can put it outside), and the clean
        has no reading in that room yet; its room then has its reading this clean. Else None, given up, and counted
        where it was too short. Its packets are taken there and then (_room_packets): left, it is no longer in its room
        (a link changed under it), cut at its last place. Its sampler stops, unless hand: it goes on with the next
        visit (_room_next). Never raises."""
        v, o = self._room, self.o
        self._room = None
        if v is None:
            return None
        keep = None
        try:
            if o is not None and v["room"] not in o["read_rooms"]:
                if len(v["pos"]) < ROOM_READ_MIN_POS or v["pos"][-1][0] - v["pos"][0][0] < ROOM_READ_MIN_S:
                    vi.count_event(self.hass, "robot_dwell:room_short")
                else:
                    tr = _truth(v["pos"], v["lk"])
                    if vi.room_of(self.hass, o["floor_id"], tr["x_m"], tr["y_m"]) == v["room"]:
                        o["read_rooms"].add(v["room"])
                        self._room_packets(v, left)
                        keep = v
        except Exception:  # noqa: BLE001 — a small room's reading lost is that, never the clean's observing
            _quiet_error("robot_beacon:room_end")
        sm, v["sampler"] = v.get("sampler"), None        # its packets are its own now; the sampler goes on, or stops
        if not hand:
            self._stop_sampler({"sampler": sm})
        return keep

    @staticmethod
    def _room_packets(v: dict, left: bool) -> None:
        """A visit's packets, each heard while it was in its room (v["packets"], by receiver): after its start ("since",
        a visit started on in another's sampler, whose own end, "cut", takes a packet at the very boundary), none in a step outside ("gaps", from half-way before it to half-way
        after), none after it left ("cut": half-way from its last place inside to its first outside, at its last place
        where it is left). strict: any of those applied, so nothing else may stand in for them (_write_still)."""
        sm = v.get("sampler")
        cut = (v["mono"] + v["out"][0][1]) / 2 if v["out"] else (v["mono"] if left else None)
        since, gaps = v.get("since"), v.get("gaps") or []

        def inside(t: float) -> bool:
            return (since is None or t > since) and (cut is None or t <= cut) and not any(g0 <= t <= g1 for g0, g1 in gaps)
        timed = getattr(sm, "timed", None) if sm is not None and getattr(sm, "timed_on", False) else None
        v["packets"] = {str(k): [r for t, r in pairs if inside(float(t))] for k, pairs in timed.items()} \
            if isinstance(timed, dict) else None
        v["how"] = getattr(sm, "mode", None) or "buffer"
        v["strict"] = cut is not None or bool(gaps) or since is not None

    def _room_write(self, v: dict | None) -> None:
        """A visit _room_end kept, written as its room's reading of the clean open, the write kept with the clean so its
        record waits for it (_finish_outing)."""
        if v is not None:
            self.o["writing"].append(self._side_task(self._write_still(v, v["lk"], self.o), "padspan_ha beacon room reading"))

    def _drop_room(self) -> None:
        """The visit going given up (its sampler stopped)."""
        self._stop_sampler(self._room)
        self._room = None

    def _read_in(self, s: dict) -> None:
        """A still about to be written: its room, named here as _write_still names a still's (s["room"]), has its reading
        this clean, so no room reading is made there, and a visit going in it is given up: the still is the better
        reading, read standing. Never raises: a room not named here is named as the still is written, as ever."""
        try:
            o = self.o
            tr = _truth(s["pos"], s["lk"])
            room = vi.room_of(self.hass, o["floor_id"], tr["x_m"], tr["y_m"])
            o["read_rooms"].add(room)
            s["room"] = room
            if self._room is not None and self._room["room"] == room:
                self._drop_room()
        except Exception:  # noqa: BLE001 — the still is written all the same
            _quiet_error("robot_beacon:read_in")

    def _on_dock_time(self, now: Any = None) -> None:
        """03:00 in Home Assistant's own time zone: the nightly dock reading, when every rule holds."""
        hass = self.hass
        t = _now()
        today = _local(t).date().isoformat()
        cfg = self.cfg()
        if not (self.on and self._allowed() and self._link() is not None and self._tag()):
            return
        if self.o is not None or self._run_busy() or self.r is not None or self._dock_busy:
            return
        if cfg.get("last_dock") == today:
            return
        job = self._job or {}
        if job.get("status") != "docked" or job.get("on_power") is not True or self._docked_since is None \
                or t - self._docked_since < DOCK_CHARGED_S:
            return
        self._side_task(self._dock_reading("night", None), "padspan_ha beacon dock reading")

    async def _dock_reading(self, when: str, o: dict | None) -> None:
        """DOCK_LISTEN_S (night) or AFTER_DOCK_S (after a clean) of listening at the dock: no command of any kind."""
        hass = self.hass
        self._dock_busy = True
        unsub = None
        try:
            lk = self._link() or (self.vs.data.get("link") if isinstance(self.vs.data.get("link"), dict) else {})
            tag = self._tag()
            r = {"settled": _now(), "positions": [], "polls": [], "psm": [], "resume_sent": None}
            r["t0_mono"] = _mono()
            r["sampler"] = StopSampler(hass, tag, timed=True)
            r["sampler"].start()
            self._dock_r = r
            pc = self._pc()
            if pc is not None and hasattr(pc, "async_add_listener"):
                unsub = pc.async_add_listener(self._cb(self._on_dock_poll))
            live0 = dict(self.vs.live) if self.vs.live else None
            span = DOCK_LISTEN_S if when == "night" else AFTER_DOCK_S
            while _now() - r["settled"] < span:
                if not self.on or (o is None and self.o is not None):
                    return
                r["sampler"].poll()
                await _sleep(1.0)
            r["sampler"].stop()
            job = None
            try:
                job = await self._drv().beacon_job()
            except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError):
                job = None
            live1 = self.vs.live
            if when == "night":
                still = (job or {}).get("status") == "docked" and (
                    not live0 or not live1 or math.hypot(live1["x_m"] - live0["x_m"], live1["y_m"] - live0["y_m"])
                    <= MOVED_IN_PAUSE_M)
                if not still:
                    return
            d = _dock_xy(lk)
            fresh = live1 and _now() - float(live1.get("ts") or 0) <= vi.LIVE_STALE_S
            x, y = (live1["x_m"], live1["y_m"]) if fresh else (d if d else (None, None))
            fl = str(lk.get("floor_id") or "")
            room = vi.room_of(hass, fl, x, y) if x is not None else ""
            timed = r["sampler"].timed
            rid = BS.new_id("bd")
            rec = {"v": 1, "kind": "dock", "id": rid, "ts": _now(), "outing": o["id"] if o else None, "when": when,
                   "truth": {"x_m": x, "y_m": y, "spread_m": None, "drift_m": None, "floor_id": fl, "room": room,
                             "edge_m": S.edge_m(self._rooms_flat(), room, x, y) if x is not None else None,
                             "a0": None, "a1": None, "positions": len(r["positions"]),
                             "map_id": str(lk.get("map_id") or ""), "robot_map_id": lk.get("robot_map_id"),
                             "link": _h8(lk.get("to_m")), "frame": (o or {}).get("frame") or "ok",
                             "dock_m": round(math.dist((x, y), d), 2) if d and x is not None else None},
                   "robot": {"kind": self._drv().kind, "by": (o or {}).get("by"), "mode": (o or {}).get("mode"),
                             "status0": "docked", "status1": (job or {}).get("status"),
                             "battery0": (self._job or {}).get("battery"), "battery1": (job or {}).get("battery"),
                             "sent": None, "settled": r["settled"], "resume_sent": None, "resumed": None,
                             "retried": False, "cut": None},
                   "readings": {"t0": r["settled"], "sampler": r["sampler"].mode,
                                "rx": _bins(timed, r["t0_mono"]) if timed else _buffer_bins(
                                    vi.tag_samples(hass, tag, span + 2)), "silent": []},
                   "polls": r["polls"], "psm": r["psm"], "context": self._context_of(),
                   "versions": {**((o or {}).get("versions") or {"padspan": None}), "adv_ms": _adv_ms(timed)},
                   "tag": "pending",
                   # The fell-off alarm standing while it was read: such a night reading is no fingerprint of the tag
                   # on the robot at the dock (_dock_check).
                   "tag_off": isinstance(self.cfg().get("tag_off"), dict)}
            rec["gates"] = S.gates(rec)
            store = await BS.store_for(hass)
            await store.async_append(self._robot_rec(rec))
            if when == "night":
                self._cfgw()["last_dock"] = _local(_now()).date().isoformat()
                vi.count_event(hass, "robot_dwell:dock_reading")
                await self.vs.async_save()
            elif o is not None and x is not None:
                o["docks"].append(rid)
                o["recs"].append({"id": rid, "kind": "dock", "x": x, "y": y, "a": None, "stream": None, "ts": rec["ts"]})
                readings = [{"source": s, "rssi_samples": [v for _t, v in timed.get(s, [])]} for s in sorted(timed)]
                stop = vu.stop_record(x, y, fl, room, _iso(r["settled"]), _iso(rec["ts"]), readings, None,
                                      str(lk.get("map_id") or ""))
                self._watch(o, o["watch"].probe(stop))
                await self._dock_check(o, stop, store)
        except Exception:  # noqa: BLE001 — a dock reading lost is data lost, never a command
            _quiet_error("robot_beacon:dock")
        finally:
            sm = getattr(self, "_dock_r", None)
            if sm is not None and sm.get("sampler") is not None:
                sm["sampler"].stop()
            self._dock_r = None
            if callable(unsub):
                unsub()
            self._dock_busy = False

    # ── what the card and the Atlas read (no I/O) ────────────────────────────

    def _why(self, can: bool) -> str | None:
        lk = self.vs.data.get("link") if isinstance(self.vs.data.get("link"), dict) else None
        if not self.vs.link_on() or not lk or not (isinstance(lk.get("to_m"), list) and len(lk["to_m"]) == 6):
            return "no_link"
        tag = self._tag()
        if not tag:
            return "no_tag"
        if _dock_xy(lk) is None:
            return "no_dock"
        if not can:
            return "no_pause_resume"
        age = vr.tag_heard(self.hass, tag).get("age_s")
        if age is None or age > HEARD_S:
            return "not_heard"
        return None

    def _reading_block(self) -> dict | None:
        r, o = self.r, self.o
        if r is None or r.get("phase") not in ("send", "settle", "listen") or r.get("end"):
            return None
        left = PAUSE_S if not r.get("settled") else max(0, round(r["settled"] + PAUSE_S - _now()))
        return {"n": r["n"], "of": max(r["n"], (o or {}).get("planned") or 0), "left_s": int(left),
                "room": r["room"], "stream": r["stream"], "since": _iso(r["settled"] or r["sent"] or _now())}

    def _can(self) -> bool:
        try:
            return bool(self._drv().can_pause_resume())
        except (vr.RobotError, vr.RunRefused):
            return False

    # Several robots in one house (robot_fleet.py; review 2026-12-01): the readings are the house's, but each record,
    # outing an added robot makes names it ("robot_id"; none: robot 1, as every one did before), so its
    # card asks about its own cleans, answers only those, forecasts from its own and counts its own.
    def _rid(self) -> str:
        return str(getattr(self.vs, "robot_id", "1") or "1")

    def _mark(self) -> dict:
        rid = self._rid()
        return {} if rid == "1" else {"robot_id": rid}

    def _robot_rec(self, rec: dict) -> dict:
        rec.update(self._mark())
        return rec

    def _ours(self, x: dict) -> bool:
        return str((x or {}).get("robot_id") or "1") == self._rid()

    def _counts(self, man: dict) -> dict:
        """This robot's pauses, docks and stills: an added robot's own (counts_by), robot 1's the house's less theirs."""
        by = man.get("counts_by") if isinstance(man.get("counts_by"), dict) else {}
        if self._rid() != "1":
            return by.get(self._rid()) or {}
        total = dict(man.get("counts") or {})
        for k in list(total):
            total[k] = int(total.get(k) or 0) - sum(int((v or {}).get(k) or 0) for v in by.values() if isinstance(v, dict))
        return total

    def status_block(self) -> dict:
        b = self.cfg()
        on = b.get("on") is True
        can = self._can()
        bp = b.get("bypass")
        st = self._loaded_store()
        man = st.data if st is not None else BS.empty_manifest()
        o = self.o
        outing = None
        if o is not None:
            ps = self._pauses_s(_now())
            outing = {"by": o["by"], "pauses": len(o["pauses"]) + (1 if self.r is not None and self.r["id"]
                                                                   not in o["pauses"] else 0),
                      "of": max(len(o["pauses"]), o.get("planned") or 0), "added_s": round(ps),
                      "pct": round(100 * ps / o["cleaning_s"]) if o["cleaning_s"] > 0 else 0, "quiet": o["quiet"]}
        last = None
        outs = [x for x in man.get("outings") or [] if isinstance(x, dict) and self._ours(x)]
        if outs:
            x = outs[-1]
            last = {"ended": x.get("ended"), "by": x.get("by"), "pauses": int(x.get("n", len(x.get("pauses") or []))),
                    "added_s": round(float(x.get("pauses_s") or 0)), "pct": int(round(float(x.get("pct") or 0))),
                    "quiet": x.get("quiet")}
        lk = self.vs.data.get("link") if isinstance(self.vs.data.get("link"), dict) else {}
        fl = str(lk.get("floor_id") or "")
        survey = self.survey_kept((man.get("survey") or {}).get(fl) or [], fl)
        visits = man.get("visits") or {}
        counts = self._counts(man)
        return {"on": on, "can": can, "why": self._why(can) if on else None, "outside": b.get("outside") is True,
                "mop": b.get("mop") is True, "small_rooms": b.get("small_rooms") is True,
                "bypass": {"on": isinstance(bp, dict), "next": isinstance(bp, dict) and bp.get("outing") is None},
                "off_why": b.get("off_why"), "f1": b.get("f1"), "reading": self._reading_block(),
                "stuck": dict(self.stuck) if self.stuck else None, "outing": outing, "last": last,
                "counts": {"pauses": int(counts.get("pauses") or 0),
                           "survey_visited": sum(1 for c in survey if visits.get(c["id"])),
                           "survey_total": len(survey), "docks": int(counts.get("docks") or 0),
                           "stills": int(counts.get("stills") or 0)},
                "rev": int(man.get("rev") or 0), "since": b.get("since"), "points": self._points_block(man),
                # The fell-off alarm (_raise_tag_off): since when, found how (live, dock, watch), near which room.
                "tag_off": self._tag_off_block()}

    def _tag_off_block(self) -> dict | None:
        off = self.cfg().get("tag_off")
        if not isinstance(off, dict):
            return None
        return {"since": off.get("since"), "how": off.get("how"), "room": off.get("room") or ""}

    def atlas_block(self) -> dict | None:
        """Null unless on and able, a stuck reading waits for its Resume, or the fell-off alarm stands: each anyone's
        to see and press, the program on or off (its second resume failure turns it off, a restart is asked about
        whatever the switch says, and a tag lying somewhere is the house's to hear about)."""
        b = self.cfg()
        can = self._can()
        tag_off = isinstance(b.get("tag_off"), dict)
        if not tag_off and (not can or (b.get("on") is not True and not self.stuck)):
            return None
        bp = b.get("bypass")
        return {"on": b.get("on") is True, "reading": self._reading_block(),
                "stuck": dict(self.stuck) if self.stuck else None,
                "bypass": {"on": isinstance(bp, dict), "next": isinstance(bp, dict) and bp.get("outing") is None},
                "can_bypass": self._why(can) is None, "outing": self.o is not None,
                # "Beacon fell off on last run" flashes on the Atlas's robot button (steady where motion is reduced).
                "tag_off": tag_off}


# ── the hooks other files call (each safe with the program off, never raising into its caller) ──────────────────

def _vs(hass, vs):
    return vs if vs is not None else hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM)


OUTINGS_KEPT = 10


def last_outings(outs: list) -> list:
    """The manifest's last OUTINGS_KEPT outings of each robot (robot_fleet.py: "robot_id", none robot 1), in order.
    One robot: its last OUTINGS_KEPT, as ever."""
    per: dict[str, int] = {}
    keep = []
    for x in reversed(outs):
        r = str((x or {}).get("robot_id") or "1") if isinstance(x, dict) else "1"
        if per.get(r, 0) < OUTINGS_KEPT:
            keep.append(x)
            per[r] = per.get(r, 0) + 1
    return keep[::-1]


def forget_robot(man: dict, rid: str) -> bool:
    """An added robot removed, or its id taken over by another (robot_fleet): its outings and its
    counts go from the manifest, so a robot added under its id later is never asked about its cleans. Its readings
    stay the house's. Whether anything went (review round 3: the manifest is saved only then)."""
    if not rid or rid == "1":
        return False
    changed = False
    outs = man.get("outings") or []
    kept = [x for x in outs if not (isinstance(x, dict) and str(x.get("robot_id") or "1") == rid)]
    if len(kept) != len(outs):
        man["outings"] = kept
        changed = True
    if (man.get("judged") or {}).pop(rid, None) is not None:
        changed = True
    added = man.get("added") or {}
    for k in [k for k, v in added.items() if isinstance(v, dict) and str(v.get("robot_id") or "1") == rid]:
        added.pop(k, None)
        changed = True
    mine = (man.get("counts_by") or {}).pop(rid, None)
    if isinstance(mine, dict):
        changed = True
        counts = man.setdefault("counts", {})
        for k, v in mine.items():
            counts[k] = max(0, int(counts.get(k) or 0) - int(v or 0))
    return changed


def note_sent(hass, vs, action: str, how: str | None = None, preset_id: str | None = None) -> None:
    from .robot_home import note_sent as _home_note  # noqa: PLC0415 — it imports this module's neighbours
    _home_note(hass, vs, action)
    try:
        vs = _vs(hass, vs)
        if vs is not None:
            beacon_for(vs).note_sent(action, how, preset_id)
    except Exception:  # noqa: BLE001 — the command was sent; the program's bookkeeping is never its trouble
        _quiet_error("robot_beacon:note")


def note_mapping(hass, vs) -> None:
    """Map this floor is about to be pressed (ws_robot_setup.py): its run is PadSpan's mapping run, an outing (MAPPING).
    Marked only with no outing open: a robot cleaning is refused the mapping anyway, and its clean stays as it is."""
    try:
        vs = _vs(hass, vs)
        if vs is not None and beacon_for(vs).o is None:
            vs._beacon_mark = {"how": MAPPING, "preset": None, "at": _now()}
    except Exception:  # noqa: BLE001 — the mapping is pressed all the same; the program's bookkeeping is never its trouble
        _quiet_error("robot_beacon:note_mapping")


def _seed_cells(reached: list, seeded: list, tracks: list, to_m: list) -> tuple[set, set]:
    """async_seed_reached's arithmetic, for the executor: the floor reached with the floor's earlier seeding taken off
    (one frame's floor at a time, never two stacked), then where the robot's centre can be on its saved map through
    to_m added as a clean's track is (robot_beacon_plan.raster_add_tracks). (the floor reached now, the cells this
    seeding added)."""
    base = {(int(c[0]), int(c[1])) for c in reached or []} - {(int(c[0]), int(c[1])) for c in seeded or []}
    now = P.raster_add_tracks(base, [[vi._apply(to_m, x, y) for x, y in t] for t in tracks])
    return now, now - base


async def async_seed_reached(hass, vs, lk: dict | None = None) -> bool:
    """The floor reached seeded from the robot's saved map (the owner, 2026-11-30: the first clean after setting the
    robot up made about one reading, its reached floor still empty): where its centre can be on that map's picture
    (vacuum_import.centre_floor), through the link's to_m into PadSpan's metres, rasterised as a clean's track is and
    added to what the floor has, the floor's earlier seeding taken off first (_seed_cells). Only a link of a robot's
    map camera that shows the saved map the link was made from, never one only lined up from its dock while it mapped
    (lk "anchored": its line-up waits), once per saved map (lk["seeded"]); the cells it added are kept per floor
    (manifest "seeded", less any a clean's own track reached since) so a later seeding or an automatic line-up
    undone takes them back (async_unseed). The rest of the rules stand: a cell is still eligible only with the floor
    reached all round it, off the dock and the stairs, and the survey grows from the cleans' own tracks only. Callers:
    a link made (ws_vacuum.commit_candidate) and, for a link made before, a clean once both its frame checks have
    passed (BeaconEngine._gates). Whether it seeded; never raises."""
    try:
        vs = _vs(hass, vs)
        lk = lk if lk is not None else (vs.data.get("link") if vs is not None else None)
        if vs is None or not isinstance(lk, dict) or lk.get("read") != "camera_attrs" or not lk.get("ref")                 or isinstance(lk.get("anchored"), dict):
            return False
        mid, fl, to_m = str(lk.get("robot_map_id") or ""), str(lk.get("floor_id") or ""), lk.get("to_m")
        if not mid or not fl or lk.get("seeded") == mid or not (isinstance(to_m, list) and len(to_m) == 6):
            return False
        st = hass.states.get(lk["ref"])
        attrs, _ = vi.plain_attrs(st.attributes) if st else ({}, False)
        if str(attrs.get("saved_map_id") or "") != mid:
            return False                                   # not its saved map, or not the one the link was made from
        png = await vi.camera_image(hass, lk["ref"])
        tracks = await hass.async_add_executor_job(vi.centre_floor, png, attrs, P.ROBOT_R_M)
        if not tracks:
            return False
        store = await BS.store_for(hass)
        man = store.data
        old = ((man.get("seeded") or {}).get(fl) or {}).get("cells") or []
        now, added = await hass.async_add_executor_job(_seed_cells, (man.get("reached") or {}).get(fl) or [], old,
                                                       tracks, to_m)
        man.setdefault("reached", {})[fl] = sorted([list(c) for c in now])
        man.setdefault("seeded", {})[fl] = {"map": mid, "cells": sorted([list(c) for c in added])}
        await store.async_save_manifest()
        lk["seeded"] = mid
        await vs.async_save()
        vi.count_event(hass, "robot_dwell:seeded")
        return True
    except Exception:  # noqa: BLE001 — the link stands; the floor reached grows from the cleans as before
        _quiet_error("robot_beacon:seed")
        return False


async def async_unseed(hass, floor_id: str | None) -> None:
    """An automatic line-up undone (robot_lineup.async_undo): the cells the floor's seeding added to its floor reached
    taken back (those a clean's own track reached stay). Never raises."""
    try:
        store = await BS.store_for(hass)
        man, fl = store.data, str(floor_id or "")
        seed = (man.get("seeded") or {}).pop(fl, None)
        if not isinstance(seed, dict):
            return
        gone = {(int(c[0]), int(c[1])) for c in seed.get("cells") or []}
        man.setdefault("reached", {})[fl] = [c for c in (man.get("reached") or {}).get(fl) or []
                                             if (int(c[0]), int(c[1])) not in gone]
        await store.async_save_manifest()
    except Exception:  # noqa: BLE001 — the undo stands; the floor reached keeps what it had
        _quiet_error("robot_beacon:unseed")


async def async_act(hass, vs, action: str, *, context=None) -> dict:
    """The Atlas's and the card's Skip, Bypass and Turn back on. A resume refused raises the driver's RobotError
    (or AddressRefused): its code is one the Atlas words already."""
    vs = _vs(hass, vs)
    if vs is None or action not in ACTS:
        return {"done": "nothing"}
    try:
        return await beacon_for(vs).async_act(action, context=context)
    except (vr.RobotError, AddressRefused):
        raise
    except Exception:  # noqa: BLE001 — never refused for the program's state
        _quiet_error("robot_beacon:act")
        return {"done": "nothing"}


def _block(hass, vs, which: str) -> dict | None:
    try:
        vs = _vs(hass, vs)
        bk = beacon_for(vs) if vs is not None else None
        if which == "atlas":
            return bk.atlas_block() if bk is not None else None
        return bk.status_block() if bk is not None else _off_block()
    except Exception:  # noqa: BLE001 — the card's answer never fails for the program
        _quiet_error("robot_beacon:status")
        return None if which == "atlas" else _off_block()


def _off_block() -> dict:
    return {"on": False, "can": False, "why": None, "outside": False, "mop": False, "small_rooms": False,
            "bypass": {"on": False, "next": False}, "off_why": None, "f1": None, "reading": None, "stuck": None,
            "outing": None, "last": None,
            "counts": {"pauses": 0, "survey_visited": 0, "survey_total": 0, "docks": 0, "stills": 0},
            "rev": 0, "since": None, "points": {"level": None, "cleans": [], "again": False}, "tag_off": None}


def status_block(hass, vs) -> dict:
    """vacuum_robot_status's "beacon" (contracts §21.7.1): no I/O."""
    return _block(hass, vs, "status")


def atlas_block(hass, vs) -> dict | None:
    """robot_vacuum_atlas's "beacon" (contracts §21.7.2): null unless on and able, or a stuck reading waits; no I/O."""
    return _block(hass, vs, "atlas")


async def async_shutdown(hass) -> None:
    """Unload: a reading going resumed (10 s at most), the outing written; every robot's (robot_fleet.py)."""
    from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
    for vs in loaded(hass):
        try:
            bk = getattr(vs, "_beacon", None)
            if bk is not None:
                await bk.async_shutdown()
        except Exception:  # noqa: BLE001 — unloading goes on
            _quiet_error("robot_beacon:shutdown")
