# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""How far the robot's clean has got, for the Atlas (the owner, 2026-11-29: "The moving robovac icon on Atlas, can it
also have a percentage current jobs done indicator?").

    progress(hass, vs, drv)   {"pct": 0-99, "source": "robot" | "estimate", "name": the preset's, or None} while the
                              robot cleans or holds a clean paused, else None; rooms picked on the card and started
                              together (Go) add "rooms": how many, their name only while two fit. Read in-process only: nothing is asked
                              of a robot for it.
    note_start(vs, preset_id) a clean PadSpan started from the Atlas ("full" or a preset's id), so its estimate knows
                              what the clean covers

Where the number comes from, in order:
  1. the robot's own progress, where its driver reads one (RobotDriver.job_progress; Tasshack dreame_vacuum's
     cleaning_progress attribute, else a progress sensor on its device: Roborock's clean_percent);
  2. else PadSpan's estimate: the area cleaned so far (cleaned_area, else a cleaned-area sensor on its device:
     Roborock, Ecovacs, Valetudo over MQTT; a robot running Valetudo at its address: its clean statistics, read at most
     every vacuum_run.STATS_EVERY_S from the Atlas's read, 2026-12-01) over the area of what the clean covers, only for
     a clean PadSpan started (note_start): a preset's rooms, PadSpan's rooms (a preset of the robot's own rooms through
     the rooms they were matched to, every one of them); Full house the floor the robot has reached on the floor its map
     is linked onto (the Beacon program's raster, where it has one), else that floor's rooms.
Neither: None, never a made-up number. Both are held to 0-99 while the clean goes on (it is not done until it ends).
Which source gave the number is counted once a day (progress_from_attr / _sensor, area_from_attr / _sensor / _stats).
"""

from __future__ import annotations

import time
from typing import Any

from .const import DATA_FABRIC, DOMAIN
from . import robot_presets as rp
from . import vacuum_import as vi
from .robot_ha import _room_poly
from .quiet_errors import note as _quiet_error

START_GRACE_S = 120.0     # a clean noted this long ago that has not shown as cleaning yet is no longer this one
# A room clean sent through Home Assistant (via "areas") that has not shown as cleaning this long after: the card says
# the robot hasn't started (brief 2026-12-05 item 8: an integration can take the call and drop rooms no longer on the
# robot's map without a word), and goes on saying so this long at most.
UNSTARTED_S = 60.0
UNSTARTED_KEEP_S = 600.0
MIN_TARGET_M2 = 1.0       # less than this to clean: no estimate
MAX_PCT = 99              # until the clean ends


def note_start(vs: vi.VacuumStore, preset_id: str, via: str | None = None) -> None:
    """A clean started from the Atlas: "full" or a preset's id; via "areas" when it went through Home Assistant's room
    cleaning (unstarted). In memory only, as the robot's frame memo is."""
    vs._robot_job = {"preset": str(preset_id or "full"), "at": time.monotonic(), "seen": False, "via": via}


def unstarted(vs: vi.VacuumStore) -> bool:
    """A room clean sent through Home Assistant that has not shown as cleaning, from UNSTARTED_S to UNSTARTED_KEEP_S
    after it was sent: Home Assistant took the call, and the robot did nothing. The first time it is so, counted
    (mark "told"). Read after progress(), which sees it cleaning."""
    mark = getattr(vs, "_robot_job", None)
    if not isinstance(mark, dict) or mark.get("via") != "areas" or mark.get("seen"):
        return False
    return UNSTARTED_S < time.monotonic() - mark["at"] <= UNSTARTED_KEEP_S


def clamp(pct: float) -> int:
    return max(0, min(MAX_PCT, int(round(pct))))


def _poly_m2(g: dict) -> float:
    try:
        pts = _room_poly(g) or []
    except (KeyError, TypeError, ValueError):
        return 0.0
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))) / 2.0


def _reached_m2(hass, floor_id: str) -> float:
    """The floor the robot has reached on this floor in m², from the Beacon program's raster where it is loaded."""
    from .robot_beacon_plan import RASTER_M  # noqa: PLC0415
    from .robot_beacon_store import DATA_STORE  # noqa: PLC0415
    st = hass.data.get(DOMAIN, {}).get(DATA_STORE)
    cells = ((getattr(st, "data", None) or {}).get("reached") or {}).get(floor_id) or []
    return len(cells) * RASTER_M * RASTER_M if isinstance(cells, list) else 0.0


def target_m2(hass, vs: vi.VacuumStore, drv, preset_id: str) -> float | None:
    """The area the clean covers, in m², or None when PadSpan can't tell (no linked floor, a room it has no outline
    of, a preset gone)."""
    lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None
    floor = rp.link_floor(lk)
    if not floor:
        return None
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    rooms_flat = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
    here = rp.floor_rooms(rooms_flat, floor)
    if preset_id == "full":
        m2 = _reached_m2(hass, floor) or sum(_poly_m2(g) for g in here.values())
    else:
        p = rp.find(vs, preset_id)
        if p is None:
            return None
        if p.get("partial"):                                  # rooms picked, one of them no PadSpan room: no area
            return None
        if isinstance(p.get("padspan_rooms"), list):         # a room button's: the room it was labelled with
            names = [str(r) for r in p["padspan_rooms"]]
        elif "segments" in p:
            names = [s["room"] for s in rp.segment_rooms(p["segments"], lk, rooms_flat, drv.segment_key,
                                                          current=False)]
        else:
            names = [str(r) for r in p.get("rooms") or []]
        if not names or any(n not in here for n in names):
            return None
        m2 = sum(_poly_m2(here[n]) for n in set(names))
    return m2 if m2 >= MIN_TARGET_M2 else None


def progress(hass, vs: vi.VacuumStore, drv) -> dict[str, Any] | None:
    """The Atlas's percentage now (the module's rules), or None. Never raises."""
    try:
        return _progress(hass, vs, drv)
    except Exception:  # noqa: BLE001 — no number rather than a broken read; counted
        _quiet_error("robot_progress:read")
        return None


def _progress(hass, vs: vi.VacuumStore, drv) -> dict[str, Any] | None:
    job = drv.job_progress()
    mark = getattr(vs, "_robot_job", None)
    mark = mark if isinstance(mark, dict) else None
    if job is None:
        # The clean noted has ended (it was seen cleaning), or never showed: forgotten.
        grace = UNSTARTED_KEEP_S if mark and mark.get("via") == "areas" else START_GRACE_S
        if mark and (mark["seen"] or time.monotonic() - mark["at"] > grace):
            vs._robot_job = None
        return None
    if mark:
        mark["seen"] = True
    name, picked = None, 0
    if mark and mark["preset"] != "full":
        p = rp.find(vs, mark["preset"])
        name = (str(p.get("name") or "")[:40] or None) if p else None
        # Rooms picked on the card and started together (Go): two by their names while they fit, "Kitchen, Laundry";
        # else none, and the card says how many ("Cleaning 3 rooms").
        picked = int(p.get("picked") or 0) if p else 0
        if picked > 1 and (picked > 2 or len(str(p.get("name") or "")) > 40):
            name = None
    many = {"rooms": picked} if picked > 1 else {}
    src = job.get("from") if isinstance(job.get("from"), dict) else {}
    if job.get("pct") is not None:
        vi.robot_count_daily(hass, "progress_robot")
        if src.get("pct") == "sensor":
            vi.robot_count_daily(hass, "progress_from_sensor")
        else:
            vi.robot_count_daily(hass, "progress_from_attr")
        return {"pct": clamp(job["pct"]), "source": "robot", "name": name, **many}
    area = job.get("area_m2")
    if mark is None or area is None:
        return None
    tgt = target_m2(hass, vs, drv, mark["preset"])
    if tgt is None:
        return None
    vi.robot_count_daily(hass, "progress_estimate")
    if src.get("area") == "sensor":
        vi.robot_count_daily(hass, "area_from_sensor")
    elif src.get("area") == "stats":
        vi.robot_count_daily(hass, "area_from_stats")
    else:
        vi.robot_count_daily(hass, "area_from_attr")
    return {"pct": clamp(100.0 * area / tgt), "source": "estimate", "name": name, **many}
