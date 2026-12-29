# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Walk for true positions: the PadSpan iPhone app's walk, its readings made calibration points (the owner, 2026-12-23:
saved like Walk a room's points but each at its exact spot and floor, marked as from a LiDAR walk, shown and removable
on the Cleanup card, judged by the house test that holds points back).

The app scans a room with RoomPlan (maps_scan_create; its answer's `arkit` says how the scan's own world sits in the
house) and, in the same AR session, records the phone's pose twice a second. PadSpan tracks the same phone by its IRK.

  padspan_ha/scan_arkit {map_id}                    a scan's arkit as its placement stands now (read only)
  padspan_ha/walk_start {map_id, device_id}         the phone's readings sampled live from now on, every POLL_S
                                                    (vacuum_sampler.DeviceSampler): the buffer keeps 32 readings an
                                                    address, gone long before a walk ends. device_id: the padspan_id
                                                    the live snapshot gives the phone (ps_…), never a key; an
                                                    address it uses now is taken too (the app's first builds)
  padspan_ha/walk_pose  {walk_id, t, x, y, z, yaw}  one pose of that AR session, t on the phone's clock (unix s);
                        {walk_id, t, lost: true}    or none while ARKit's tracking is limited: the app is there
  padspan_ha/walk_stop  {walk_id}                   the walk paired, laid on the house and saved

The pairing (pair: pure, off the event loop):
  - the clocks: the phone's and Home Assistant's differ by an unknown amount. A pose's arrival less its own time is that
    difference and its trip, never less, so the least of them is the difference (to within the shortest trip);
  - each packet is placed where the phone was at its moment: read straight between the two poses around it, when they
    are no more than GAP_POSES of the walk's own pose interval apart (none missing between them); else it has none;
  - a pose's (X, Z) goes on the house through the scan's placement as it stands at the stop (scan_history.arkit), its
    height Y over the scan's floor (floor_y_m);
  - its floor goes by the feet, not the phone: the walk is carried at one height (carry_of: the phone's height over
    the scan's floor where it can be nowhere else, in the scan's own room, as high over its floor there as a hand
    holds a phone (HELD_M) and under the room's top, its walls' or a floor's drawn over it (room_top); never where the
    walk starts, which may be any room of the AR session, whatever its floor, or the stairs), so the feet are that much
    under the phone. A pose is off the scan's floor where its feet are nearer another floor's walking surface than this
    one's (surfaces: the house's floor heights and each room's raise there; with no floor above or below, one a storey
    away, the scan's own walls' height), and nothing heard there is kept. A walk never in the scan's room has no carry
    measured, and none is put in for it (the house's carry height is a pocketed phone's): a pose of it is on the scan's
    floor only where it is at every height in HELD_M, and the rest is not told. A walk stays on its scan's floor: a
    floor change needs a scan there;
  - its height is the phone's over the floor of the room it is in (a raised or sunk room's own), as every calibration
    point keeps it (device_heights: the solver adds the room's raise);
  - points spaced as the robovac's walker spaces its own (vacuum_import.VacuumStore.async_walk): a spot at least
    WALK_APART_M from every other spot of its room (two sides of a wall are two spots), seeded along the walk; each
    packet goes to the nearest spot of its room round it, else starts one there. A spot is kept where WALK_MIN_SOURCES
    receivers or more heard it MIN_SCANNER_SAMPLES times each, as there. Its point is where its packets were heard
    (their medians), with that height.

Saved (walk_stop, CalibrationStore.async_add_lidar_walk): one save after a calibration backup (async_backup_first:
none, nothing added), each point source lidar_walk at its spot and floor; then the held-out test runs again, as after
Walk a room. Only the owner's Stop saves, and nothing is thrown away by silence: the app sends no pose while its
tracking is limited (its keep-alive then: lost), nor after the camera is interrupted (a call, the screen locked), nor
while its connection is gone. After SILENT_S without a word from it, sampling pauses (what was heard kept) and starts
again with its next word; a walk is kept for its Stop until HOLD_S after the app was last heard, and none samples
longer than WALK_MAX_S. A stop that can't save (no backup, the scan not placed, PadSpan still loading) keeps the walk
as it was, for a Stop again. Administrators only, as the scan is. A key is never logged, printed or answered: a device
goes by the id the app sent, written nowhere but the points' device_id (its object's key, as every point of a phone
keeps it).
"""

from __future__ import annotations

import asyncio
import bisect
import contextlib
import copy
import logging
import math
import os
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Callable

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import device_heights as DH
from .calibration_store import LIDAR_WALK_SOURCE, MIN_SCANNER_SAMPLES, PointsChangeRefused, is_lidar_walk_point
from .const import DATA_CALIBRATION, DATA_DEVICE_REGISTRY, DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN
from .quiet_errors import note as _quiet_error
from .vacuum_import import WALK_APART_M, WALK_MIN_SOURCES
from .vacuum_sampler import POLL_S, DeviceSampler
from .ws_common import id_text

_LOGGER = logging.getLogger(__name__)

SOURCE = LIDAR_WALK_SOURCE
WALK_ID_PREFIX = "lw_"
DATA_WALKS = "lidar_walks"            # hass.data[DOMAIN]: {walk_id: Walk} under way
DATA_ENDED = "lidar_walks_ended"      # ...{walk_id: {"reason", "user_id", "why"?, "answer"?}} of the last ENDED_KEPT
ENDED_KEPT = 8
APP_POSE_S = 0.5                      # the app's pose interval (2 Hz, its PoseRecorder) until a walk's own poses say
GAP_POSES = 1.5                       # two poses further apart than this many intervals: one is missing between them
# How long sampling waits for the app: its own longest wait for an answer before it takes its connection for gone
# (HTTP.requestTimeout, 60 s) and its longest wait before it tries again (reconnectDelay, 5 s). The poses it held back
# meanwhile arrive late and pair by their own time, so the packets of that time are kept until then.
APP_ANSWER_S = 60.0
APP_RECONNECT_S = 5.0
SILENT_S = APP_ANSWER_S + APP_RECONNECT_S
WALK_MAX_S = 3600.0                   # sampled for an hour at most (the app's walk design: an hour is ~7,200 poses)
HOLD_S = WALK_MAX_S                   # a quiet walk kept for its Stop this long after the app was last heard
POSES_MAX = int(4 * WALK_MAX_S / APP_POSE_S)   # four times an hour of the app's poses: no client fills memory faster
COORD_MAX_M = 10_000.0                # an AR session's metres: anything further from its start is no pose
# How high a hand holds the phone on a walk, over the feet, up in front to look through it: from a short adult's elbow
# (a 5th-percentile woman's, standing: 0.93 m) to over the highest an iPhone LiDAR scan's own camera went (2.01 m; its
# 672 tracked poses 1.56-2.01 m over the floor). A walk's carry height is measured only at these heights (carry_of);
# with none measured, a pose is judged at both ends (pair).
HELD_M = (0.9, 2.1)
ARKIT_KEYS = ("frame", "map_id", "floor_id", "placed", "floor_y_m", "turn_rad", "shift_m", "size_m", "to_house",
              "reference_origins")    # maps_scan_create's arkit, the same in walk_start's and scan_arkit's answers
CODES = ("no_scan_world", "not_placed", "line_up_here", "unknown_device", "busy", "not_found", "ended", "stopping", "saved",
         "too_long", "backup_failed", "not_ready", "invalid_format")
WORDS = {
    "no_scan_world": "This plan is not a room scan PadSpan can walk on: scan the room with the PadSpan app first.",
    "not_placed": "This scan isn't placed among the house's rooms yet: line it up first, then stop the walk again.",
    "line_up_here": "This scan's plan was moved to another floor since it was placed: line it up on this floor first, then "
                    "walk it.",
    "unknown_device": "PadSpan doesn't hear that device now.",
    "busy": "That device is walking for someone else now.",
    "not_found": "There is no such walk.",
    "ended": "This walk has ended, and nothing of it was saved.",
    "stopping": "This walk is being saved.",
    "saved": "This walk was saved: start a new one to walk again.",
    "too_long": "This walk has had all a walk takes (an hour of sampling): stop it to save it.",
    "backup_failed": "The safety backup couldn't be made, so no calibration point was added. The walk is kept: stop it "
                     "again to try once more.",
    "not_ready": "PadSpan is still loading. The walk is kept: stop it again in a moment.",
    "invalid_format": "A pose needs x, y, z and yaw, or lost: true.",
}
# Why a walk ended unsaved (the `ended` refusal's words).
ENDED = {
    "silent": "This walk has ended: PadSpan heard nothing from the app for an hour, so nothing of it was saved.",
    "replaced": "This walk has ended: a new walk of the same phone was started, so nothing of this one was saved.",
    "unloaded": "This walk has ended: PadSpan was reloaded, so nothing of it was saved.",
    "failed": "This walk has ended: saving it failed partway. Its points may be on the Cleanup card: look there before "
              "walking again.",
}
# Why something was not saved, for the answer (its skipped counts).
WHY = {
    "poses_below_floor": "nearer a floor below the scan's than the scan's own, by where the feet were: a walk stays on "
                         "its scan's floor; scan a room there to walk it",
    "poses_above_floor": "nearer a floor above the scan's, or a storey up, than the scan's own, by where the feet were: "
                         "a walk stays on its scan's floor; scan a room there to walk it",
    "poses_floor_unknown": "on a floor the phone's height can't tell: the walk never went through its scanned room, "
                           "where PadSpan learns how high the phone is held, and held higher or lower they could be on "
                           "a floor above or below; a walk that goes through that room once keeps such places",
    "readings_without_pose": "heard when the phone's place wasn't known (before the first pose, after the last, or "
                             "with a pose missing around it)",
    "readings_off_floor": "heard while the phone was off the scan's floor, or on a floor its height can't tell",
    "spots_too_few_readings": f"fewer than {WALK_MIN_SOURCES} receivers heard the phone {MIN_SCANNER_SAMPLES} times or "
                              "more there",
}


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def _finite(v: Any) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise vol.Invalid("not a finite number")
    return f


def _coord(v: Any) -> float:
    f = _finite(v)
    if abs(f) > COORD_MAX_M:
        raise vol.Invalid("too far from the session's start")
    return f


def cadence(times: list[float]) -> float:
    """The walk's own pose interval: the median gap between its poses' times (sorted), the app's own until it has two."""
    gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
    return statistics.median(gaps) if gaps else APP_POSE_S


def clock_offset(arrivals: list[tuple[float, float]]) -> float | None:
    """Home Assistant's clock less the phone's, from (arrival, pose time) pairs: the least difference (the module's words)."""
    return min((a - t for a, t in arrivals), default=None)


# ── the floors round a place (pure) ───────────────────────────────────────────────────────────────────────────────────

def _storey(storey_m: float | None) -> float:
    """A room's height on the scan's floor: the scan's own walls' top (top_m), else a room's of unknown height
    (device_heights.CEILING_M)."""
    return float(storey_m) if isinstance(storey_m, (int, float)) and storey_m > 0 else DH.CEILING_M


def _levels(bases: dict[str, float], floor_id: str, storey_m: float | None) -> list[tuple[str | None, float]]:
    """The other walking surfaces, each [(floor, its base over this floor's)]: every floor of another storey (floors of
    one storey share a base, ModelStore.floor_base_elevations_m, and are one surface), and where none is above (below),
    one a storey up (down) with no floor (None): storey_m, the scan's own walls' height, else a room's of unknown
    height (device_heights.CEILING_M)."""
    here = float(bases.get(floor_id) or 0.0)
    out: list[tuple[str | None, float]] = [(g, float(b) - here) for g, b in bases.items()
                                           if g != floor_id and isinstance(b, (int, float)) and float(b) != here]
    st = _storey(storey_m)
    if not any(d > 0 for _g, d in out):
        out.append((None, st))
    if not any(d < 0 for _g, d in out):
        out.append((None, -st))
    return out


def _surface(raise_at: Callable[[str, float, float], float], scan_raise: float, g: str | None, d: float, x: float,
             y: float) -> float:
    """A walking surface at (x, y), in metres over the scan's own floor surface: its floor's base d over the scan's
    floor's, with its room's raise there, less the scan's room's own (scan_raise). g None: no floor drawn (a storey)."""
    return d + (raise_at(g, x, y) if g is not None else 0.0) - scan_raise


def surfaces(bases: dict[str, float], floor_id: str, raise_at: Callable[[str, float, float], float],
             scan_raise: float = 0.0, storey_m: float | None = None) -> Callable[[float, float], tuple[float, list[float]]]:
    """For pair: at (x_m, y_m), (the scan's floor's walking surface there, [every other one there]), each in metres over
    the scan's own floor surface (the floor of the room it was taken in: its raise, scan_raise, over the floor's base).
    raise_at(floor_id, x, y): a room's raise there (device_heights.Heights.raise_at, the solver's). _levels' surfaces."""
    others = _levels(bases, floor_id, storey_m)

    def at(x: float, y: float) -> tuple[float, list[float]]:
        return (_surface(raise_at, scan_raise, floor_id, 0.0, x, y),
                [_surface(raise_at, scan_raise, g, d, x, y) for g, d in others])
    return at


def room_top(outlines: list, bases: dict[str, float], floor_id: str, raise_at: Callable[[str, float, float], float],
             holds: Callable[[str, float, float], bool], scan_raise: float = 0.0,
             storey_m: float | None = None) -> Callable[[float, float], float | None]:
    """For pair (carry_of): at (x_m, y_m), how high over the scan's own floor surface its own room goes there, the
    height a phone on that floor stays under: its walls' top (_storey), or lower where a floor of a storey above is
    drawn over the place (holds(floor, x, y): one of its rooms holds it; a loft or a mezzanine inside a tall room), at
    that floor's walking surface there. None outside the scan's own outline (outlines: its rooms', house metres:
    scan_history.async_arkit_now's outlines_m), where its floor isn't known."""
    from .floor_loss import _inside  # noqa: PLC0415
    polys = [P for P in outlines or () if len(P) >= 3]
    top = _storey(storey_m)
    up = [(g, d) for g, d in _levels(bases, floor_id, None) if g is not None and d > 0]

    def at(x: float, y: float) -> float | None:
        if not any(_inside(x, y, P) for P in polys):
            return None
        return min([top, *(_surface(raise_at, scan_raise, g, d, x, y) for g, d in up if holds(g, x, y))])
    return at


def floor_band(bases: dict[str, float], floor_id: str, scan_raise: float = 0.0,
               storey_m: float | None = None) -> list[float | None]:
    """[low, high]: the feet's heights over the scan's floor that count as on it, in the scan's own room (halfway to
    the nearest surface below and above, None where none is; a raised or sunk room elsewhere moves it there)."""
    ds = [d - scan_raise for _g, d in _levels(bases, floor_id, storey_m)]
    lo, hi = max((d for d in ds if d < 0), default=None), min((d for d in ds if d > 0), default=None)
    return [round(lo / 2, 3) if lo is not None else None, round(hi / 2, 3) if hi is not None else None]


def carry_of(heights: list[float], floors: list[float], tops: list[float | None]) -> float | None:
    """The height the walk is carried at: the median of the phone's height over the floor under it, over the poses
    that can be on no other floor: in the scan's own room, as high over its floor there as a hand holds a phone
    (HELD_M) and under the room's top there (room_top), the one place the scan itself measured. A storey up, or on a
    loft or a gallery over the room, drawn or not, the phone is higher than a hand on the room's floor holds one (or
    over its top), a floor down lower; a stair inside the room adds only its first steps' few poses to the room's many.
    Never the poses where the walk starts: the app picks the best-placed room of its AR session, whatever its floor,
    and a walk may start on the stairs, so the floor there is what the carry is to tell. heights: each pose's over the
    scan's own floor surface; floors: the scan's floor's walking surface at each (surfaces: a raised or sunk part of
    the scan's outline is its own); tops: each pose's room_top (None: outside the scan's room). None: no pose such,
    and the carry is not known."""
    lo, hi = HELD_M
    keep = [h - f for h, f, t in zip(heights, floors, tops) if t is not None and lo <= h - f <= hi and h < t]
    return statistics.median(keep) if keep else None


# ── the pairing (pure) ────────────────────────────────────────────────────────────────────────────────────────────────

def pair(poses: list[tuple[float, float, float, float]], timed: dict[str, list[tuple[float, float]]], *, offset: float,
         to_house: dict, floor_y: float, floor_id: str, room_at: Callable[[float, float], str],
         surface: Callable[[float, float], tuple[float, list[float]]] | None = None,
         excluded: frozenset[str] = frozenset(),
         top: Callable[[float, float], float | None] | None = None) -> dict[str, Any]:
    """Pure (and off the loop: a walk is thousands of packets). poses: (t, X, Y, Z) of the AR session, t on the phone's
    clock; timed: {receiver: [(unix time on Home Assistant's clock, RSSI)]}; offset: Home Assistant's clock less the
    phone's; to_house: {a, b} (scan_history.arkit); floor_y: the scan's floor in the session; room_at(x_m, y_m): the
    drawn room there, "" none; surface: the walking surfaces there (surfaces; None: one flat floor, a storey of
    device_heights.CEILING_M each way); top: the scan's own room's top there (room_top; None: no place known to be on
    its floor, so no carry measured). The module's words. {points: [the points to store, without their plan],
    skipped: {why: n}, poses, readings, receivers, cadence_s, carry_m (None: not measured)}."""
    a, b = to_house["a"], to_house["b"]
    at = surface or surfaces({}, floor_id, lambda _f, _x, _y: 0.0)
    ps = sorted({p[0]: p for p in poses}.values())
    ts = [p[0] for p in ps]
    gap = GAP_POSES * cadence(ts)
    xy = [(a[0][0] * p[1] + a[0][1] * p[3] + b[0], a[1][0] * p[1] + a[1][1] * p[3] + b[1]) for p in ps]
    hs = [p[2] - floor_y for p in ps]                      # the phone over the scan's own floor surface
    heres = [at(x, y) for x, y in xy]
    drawn = [room_at(x, y) for x, y in xy]
    carry = carry_of(hs, [e[0] for e in heres], [top(x, y) for x, y in xy] if top else [])
    ends = HELD_M if carry is None else (carry,)

    def side(h: float, here: float, others: list[float]) -> int | None:
        """0: on the scan's floor (its feet nearest this floor's surface, or as near as any), -1 a floor below, 1 above,
        the same at every carry height the walk can have: its own, else each end of HELD_M (the surface a foot is
        nearest moves one way as the foot does, so the two ends tell for every height between). None: not the same."""
        got = set()
        for c in ends:
            feet = h - c
            near = min(others, key=lambda o: abs(feet - o), default=None)
            got.add(0 if near is None or abs(feet - near) >= abs(feet - here) else -1 if near < here else 1)
        return got.pop() if len(got) == 1 else None

    sides = [side(h, e[0], e[1]) for h, e in zip(hs, heres)]
    on = [s == 0 for s in sides]
    skipped = {"poses_below_floor": sides.count(-1), "poses_above_floor": sides.count(1),
               "poses_floor_unknown": sides.count(None), "readings_without_pose": 0, "readings_off_floor": 0,
               "spots_too_few_readings": 0}
    rooms = [r if ok else "" for r, ok in zip(drawn, on)]
    # The spots, seeded along the walk as the walker does: a pose on the floor at least WALK_APART_M from every spot of
    # its room. Kept per room in WALK_APART_M squares, so the nearest spot is looked for only round a packet.
    spots: list[dict] = []
    cells: dict[tuple, list[int]] = {}

    def cell(x: float, y: float) -> tuple[int, int]:
        return math.floor(x / WALK_APART_M), math.floor(y / WALK_APART_M)

    def nearest(room: str, x: float, y: float) -> int | None:
        """The nearest spot of the room among those within two squares."""
        cx, cy = cell(x, y)
        best, bd = None, math.inf
        for i in (j for dx in range(-2, 3) for dy in range(-2, 3) for j in cells.get((room, cx + dx, cy + dy), ())):
            d = math.hypot(spots[i]["x"] - x, spots[i]["y"] - y)
            if d < bd:
                best, bd = i, d
        return best

    def seed(room: str, x: float, y: float) -> int:
        spots.append({"room": room, "x": x, "y": y, "by": {}, "at": [], "xs": [], "ys": [], "hs": []})
        cx, cy = cell(x, y)
        cells.setdefault((room, cx, cy), []).append(len(spots) - 1)
        return len(spots) - 1

    for (x, y), ok, room in zip(xy, on, rooms):
        if ok:
            i = nearest(room, x, y)
            if i is None or math.hypot(spots[i]["x"] - x, spots[i]["y"] - y) >= WALK_APART_M:
                seed(room, x, y)
    readings = 0
    for src, pairs in timed.items():
        for w, rssi in pairs:
            readings += 1
            tau = w - offset
            k = bisect.bisect_right(ts, tau) - 1
            if k < 0 or k + 1 >= len(ts) or ts[k + 1] - ts[k] > gap:
                skipped["readings_without_pose"] += 1
                continue
            f = (tau - ts[k]) / (ts[k + 1] - ts[k])
            (x0, y0), (x1, y1) = xy[k], xy[k + 1]
            x, y, h = x0 + f * (x1 - x0), y0 + f * (y1 - y0), hs[k] + f * (hs[k + 1] - hs[k])
            here, others = at(x, y)
            if side(h, here, others) != 0:
                skipped["readings_off_floor"] += 1
                continue
            room = rooms[k] if on[k] and on[k + 1] and rooms[k] == rooms[k + 1] else room_at(x, y)
            i = nearest(room, x, y)
            if i is None:                                  # no spot of its room round it (a corner crossed between two)
                i = seed(room, x, y)
            s = spots[i]
            s["by"].setdefault(str(src), []).append(float(rssi))
            s["at"].append(w)
            s["xs"].append(x)
            s["ys"].append(y)
            s["hs"].append(h - here)                       # over the floor of the room it is in
    points = []
    for s in spots:
        if not s["at"]:
            continue
        heard = [src for src, v in s["by"].items() if src not in excluded and len(v) >= MIN_SCANNER_SAMPLES]
        if len(heard) < WALK_MIN_SOURCES:
            skipped["spots_too_few_readings"] += 1
            continue
        points.append({"x_m": round(statistics.median(s["xs"]), 3), "y_m": round(statistics.median(s["ys"]), 3),
                       "device_height_m": round(statistics.median(s["hs"]), 2), "floor_id": floor_id, "room": s["room"],
                       "collected_at": _iso(min(s["at"])), "duration_s": max(s["at"]) - min(s["at"]),
                       "scanner_readings": [{"source": src, "rssi_samples": v} for src, v in sorted(s["by"].items())]})
    return {"points": points, "skipped": skipped, "poses": len(ps), "readings": readings, "receivers": len(timed),
            "cadence_s": round(cadence(ts), 3), "carry_m": round(carry, 2) if carry is not None else None}


# ── a walk under way ──────────────────────────────────────────────────────────────────────────────────────────────────

class Walk:
    """One walk: the device's packets sampled, the poses kept as they come, until its Stop saves it (the module's
    words on silence: sampling pauses, nothing is thrown away until HOLD_S)."""

    def __init__(self, hass: HomeAssistant, walk_id: str, user_id: str | None, key: str, scan: dict) -> None:
        self.hass, self.id, self.user_id, self.key, self.scan = hass, walk_id, user_id, key, scan
        coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        self.sampler = DeviceSampler(hass, lambda: DH.addresses((getattr(coord, "data", None) or {}).get(key)))
        self.poses: list[tuple[float, float, float, float]] = []
        self.arrivals: list[tuple[float, float]] = []       # (arrival on Home Assistant's clock, the pose's own time)
        self.t0 = self.last = time.monotonic()              # last: when the app was last heard (a pose, lost, a stop)
        self.full = False                                   # sampling over for good (WALK_MAX_S, or it failed)
        self.saving = False
        self.task: asyncio.Task | None = None

    def heard(self) -> None:
        self.last = time.monotonic()

    def add(self, t: float, x: float, y: float, z: float) -> None:
        self.poses.append((t, x, y, z))
        self.arrivals.append((time.time(), t))
        self.heard()

    def step(self) -> bool:
        """One tick: the device sampled while the app is heard, paused after SILENT_S without it; the walk ended,
        nothing saved, HOLD_S after the app was last heard (False then)."""
        now = time.monotonic()
        if now - self.last > HOLD_S and not self.saving:
            _end(self.hass, self, "ended", why="silent")
            return False
        if self.full:
            return True
        if now - self.t0 > WALK_MAX_S:
            self.full = True
            self.sampler.stop()
        elif now - self.last > SILENT_S:
            self.sampler.pause()
        else:
            self.sampler.tick()
        return True

    async def run(self) -> None:
        while True:
            try:
                if not self.step():
                    return
            except Exception:  # noqa: BLE001 — sampling that fails stops there; what it took is kept for its Stop
                _quiet_error("lidar_walk:tick")
                self.full = True
                with contextlib.suppress(Exception):
                    self.sampler.stop()
            await asyncio.sleep(POLL_S)

    def stop(self) -> None:
        if self.task is not None and self.task is not asyncio.current_task():
            self.task.cancel()
        self.sampler.stop()


def _walks(hass: HomeAssistant) -> dict[str, Walk]:
    return hass.data.setdefault(DOMAIN, {}).setdefault(DATA_WALKS, {})


def _ended(hass: HomeAssistant) -> dict[str, dict]:
    return hass.data.setdefault(DOMAIN, {}).setdefault(DATA_ENDED, {})


def _count(hass: HomeAssistant, word: str) -> None:
    """One walk event in the opt-in report (telemetry.LIDAR_WALK_WORDS), only while it is on; never a device or a place."""
    from .telemetry import bump  # noqa: PLC0415
    bump(hass, "lidar_walk:" + word)


def _end(hass: HomeAssistant, walk: Walk, reason: str, answer: dict | None = None, why: str | None = None) -> None:
    """A walk over (reason saved, or ended with its why): its sampling stopped, out of the walks under way, its end kept
    for its user (the last ENDED_KEPT)."""
    if why in ("silent", "replaced", "failed"):
        _count(hass, "ended_" + why)
    walk.stop()
    _walks(hass).pop(walk.id, None)
    ended = _ended(hass)
    ended[walk.id] = {"reason": reason, "user_id": walk.user_id, **({"why": why} if why else {}),
                      **({"answer": answer} if answer is not None else {})}
    for k in list(ended)[:-ENDED_KEPT]:
        ended.pop(k, None)


def async_stop_all(hass: HomeAssistant) -> None:
    """PadSpan is being unloaded: every walk ends, nothing saved."""
    for w in list(_walks(hass).values()):
        _end(hass, w, "ended", why="unloaded")


def _user(connection) -> str | None:
    u = getattr(connection, "user", None)
    return getattr(u, "id", None)


def _mine(hass: HomeAssistant, connection, walk_id: str) -> tuple[Walk | None, tuple]:
    """The walk this user may send to, else (None, (code, words or None)). Another user's walk, under way or over, is
    not found."""
    user = _user(connection)
    w = _walks(hass).get(walk_id)
    if w is not None:
        return (w, ()) if w.user_id == user else (None, ("not_found",))
    done = _ended(hass).get(walk_id)
    if done is not None and done.get("user_id") == user:
        return None, ("saved",) if done["reason"] == "saved" else ("ended", ENDED.get(done.get("why")))
    return None, ("not_found",)


def _device_key(dom: dict, device_id: str) -> str | None:
    """The device a walk samples, by its object's key: the padspan_id the live snapshot gives it (ps_…:
    snapshot_builder.padspan_id_of, so the app never sends a key), else an address it uses now or its key
    (device_heights.find). None: PadSpan doesn't hear it now."""
    objs = getattr(dom.get("presence_coordinator"), "data", None) or {}
    did = str(device_id).strip()
    reg = dom.get(DATA_DEVICE_REGISTRY)
    if did.startswith("ps_") and reg is not None:
        from .snapshot_builder import padspan_id_of  # noqa: PLC0415
        return next((k for k, o in objs.items() if isinstance(o, dict)
                     and padspan_id_of(reg, {**o, "key": o.get("key") or k}) == did), None)
    found = DH.find(objs, did)
    return found[0] if found else None


def walks_of(points: list[dict]) -> list[dict[str, Any]]:
    """The LiDAR walks among calibration's points, newest first, each as the Cleanup card lists it: {id (its walk_id),
    kind "lidar_walk", ids, n, rooms, floor_id, x_m, y_m (the middle of its points), collected_at (its first), label,
    sender "lidar"}. Pure."""
    by: dict[str, list[dict]] = {}
    for p in points or ():
        if is_lidar_walk_point(p) and p.get("walk_id") and isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float)):
            by.setdefault(str(p["walk_id"]), []).append(p)
    out = []
    for wid, ps in by.items():
        rooms = sorted({str(p.get("room") or "") for p in ps} - {""})
        out.append({"id": wid, "kind": SOURCE, "ids": [str(p.get("id")) for p in ps], "n": len(ps), "rooms": rooms,
                    "floor_id": str(ps[0].get("floor_id") or ""), "x_m": round(statistics.median(float(p["x_m"]) for p in ps), 2),
                    "y_m": round(statistics.median(float(p["y_m"]) for p in ps), 2),
                    "collected_at": min(str(p.get("collected_at") or "") for p in ps), "label": ", ".join(rooms), "sender": "lidar"})
    out.sort(key=lambda r: r["collected_at"], reverse=True)
    return out


# ── the commands ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _no(connection, msg, code: str, words: str | None = None) -> None:
    connection.send_error(msg["id"], code, words or WORDS[code])


def _arkit(scan: dict) -> dict[str, Any]:
    return {k: scan.get(k) for k in ARKIT_KEYS}


def _scan_raise(mdl: Any, scan: dict) -> float:
    """The raise of the room the scan was taken in (the first it was added to), over its floor's base: its floor is the
    scan's (device_heights.raise_of). 0: none named."""
    rooms = scan.get("rooms") or []
    return DH.raise_of((mdl.room_meta() or {}).get(rooms[0])) if rooms else 0.0


@websocket_api.websocket_command({"type": "padspan_ha/scan_arkit", vol.Required("map_id"): id_text})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_arkit(hass: HomeAssistant, connection, msg) -> None:
    """A room scan's arkit as its placement stands now, the block maps_scan_create answers (scan_history.arkit), so
    the app's AR view reads it again after a line-up; reads only. {ok, arkit}."""
    from . import scan_history as SH  # noqa: PLC0415
    scan = await SH.async_arkit_now(hass, msg["map_id"])
    if scan is None:
        return _no(connection, msg, "no_scan_world")
    _count(hass, "arkit_read")
    connection.send_result(msg["id"], {"ok": True, "arkit": _arkit(scan)})


@websocket_api.websocket_command({"type": "padspan_ha/walk_start", vol.Required("map_id"): id_text,
                                  vol.Required("device_id"): vol.All(str, vol.Length(min=1, max=200))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_walk_start(hass: HomeAssistant, connection, msg) -> None:
    """Start a walk on a placed room scan: the device's readings sampled live from now on. {ok, walk_id, map_id,
    floor_id, poll_s, silent_s, hold_s, max_s, addresses, sampler, floor_band_m, arkit}."""
    from . import scan_history as SH  # noqa: PLC0415
    scan = await SH.async_arkit_now(hass, msg["map_id"])
    if scan is None:
        _count(hass, "start_refused_no_scan")
        return _no(connection, msg, "no_scan_world")
    if not scan["placed"]:
        why = "line_up_here" if scan.get("line_up_here") else "not_placed"
        _count(hass, "start_refused_" + why)
        return _no(connection, msg, why)
    dom = hass.data.get(DOMAIN, {})
    key = _device_key(dom, msg["device_id"])
    if key is None:
        _count(hass, "start_refused_unknown_device")
        return _no(connection, msg, "unknown_device")
    user = _user(connection)
    for w in list(_walks(hass).values()):
        if w.key == key:
            if w.user_id != user:
                return _no(connection, msg, "busy")
            if w.saving:
                return _no(connection, msg, "stopping")
            _end(hass, w, "ended", why="replaced")    # the same person starting again: the walk before ends unsaved
    mdl = dom.get(DATA_MODEL)
    band = floor_band(mdl.floor_base_elevations_m() if mdl is not None else {}, scan["floor_id"],
                      _scan_raise(mdl, scan) if mdl is not None else 0.0, scan.get("top_m"))
    walk = Walk(hass, WALK_ID_PREFIX + os.urandom(4).hex(), user, key, scan)
    walk.sampler.tick()                                # its addresses' samplers on now, before the answer
    _walks(hass)[walk.id] = walk
    walk.task = hass.async_create_background_task(walk.run(), "padspan_ha LiDAR walk")
    _count(hass, "started")
    connection.send_result(msg["id"], {"ok": True, "walk_id": walk.id, "map_id": scan["map_id"], "floor_id": scan["floor_id"],
                                       "poll_s": POLL_S, "silent_s": SILENT_S, "hold_s": HOLD_S, "max_s": WALK_MAX_S,
                                       "addresses": walk.sampler.addresses, "sampler": walk.sampler.mode,
                                       "floor_band_m": band, "arkit": _arkit(scan)})


@websocket_api.websocket_command({"type": "padspan_ha/walk_pose", vol.Required("walk_id"): id_text,
                                  vol.Required("t"): vol.All(vol.Coerce(float), _finite),
                                  vol.Optional("x"): vol.All(vol.Coerce(float), _coord),
                                  vol.Optional("y"): vol.All(vol.Coerce(float), _coord),
                                  vol.Optional("z"): vol.All(vol.Coerce(float), _coord),
                                  vol.Optional("yaw"): vol.All(vol.Coerce(float), _finite),
                                  vol.Optional("lost", default=False): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_walk_pose(hass: HomeAssistant, connection, msg) -> None:
    """One pose of the walk's AR session (t: the phone's clock, unix seconds; x, y, z: the session's world, metres; yaw:
    radians about +Y), or lost: ARKit's tracking limited, no place to give: the app is there, and nothing is placed. {ok,
    poses}."""
    w, why = _mine(hass, connection, msg["walk_id"])
    if w is None:
        return _no(connection, msg, *why)
    if w.saving:
        return _no(connection, msg, "stopping")
    w.heard()                                          # the app is there, whatever this pose is
    if msg.get("lost"):
        connection.send_result(msg["id"], {"ok": True, "poses": len(w.poses)})
        return
    x, y, z, yaw = (msg.get(k) for k in ("x", "y", "z", "yaw"))
    if None in (x, y, z, yaw):
        return _no(connection, msg, "invalid_format")
    if w.full or len(w.poses) >= POSES_MAX:
        return _no(connection, msg, "too_long")        # the walk waits for its Stop
    w.add(msg["t"], x, y, z)
    connection.send_result(msg["id"], {"ok": True, "poses": len(w.poses)})


@websocket_api.websocket_command({"type": "padspan_ha/walk_stop", vol.Required("walk_id"): id_text})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_walk_stop(hass: HomeAssistant, connection, msg) -> None:
    """End a walk and save it: its readings paired with its poses, laid on the house, and saved as calibration points
    marked as a LiDAR walk, at each spot and floor, after a backup. {ok, walk_id, saved, rooms, points, skipped, why,
    poses, readings, receivers, cadence_s, carry_m, clock_offset_s, floor_id, floor_band_m, backup_id, heldout_seq}.
    Asked again by its walker after it was saved: the same answer. Refused before anything is written (no_scan_world,
    not_placed, line_up_here, not_ready, backup_failed): the walk kept as it was, for a Stop again."""
    done = _ended(hass).get(msg["walk_id"])
    if done is not None and done.get("answer") is not None and done.get("user_id") == _user(connection) \
            and msg["walk_id"] not in _walks(hass):
        connection.send_result(msg["id"], {**done["answer"], "again": True})
        return
    w, why = _mine(hass, connection, msg["walk_id"])
    if w is None:
        return _no(connection, msg, *why)
    if w.saving:
        return _no(connection, msg, "stopping")
    w.saving = True
    w.heard()
    try:
        ready = await _async_pair(hass, w)
    except _Refused as e:
        w.saving = False
        _count(hass, {"not_ready": "stop_refused_not_ready", "not_placed": "stop_refused_not_placed", "line_up_here": "stop_refused_line_up_here",
                      "no_scan_world": "stop_refused_no_scan"}.get(e.code, ""))
        return _no(connection, msg, e.code)
    except Exception:
        w.saving = False
        _quiet_error("lidar_walk:pair")
        raise
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    try:
        res = await cal.async_add_lidar_walk(ready["points"], w.id)
    except PointsChangeRefused:
        w.saving = False
        _count(hass, "backup_failed")
        return _no(connection, msg, "backup_failed")
    except Exception:
        _quiet_error("lidar_walk:save")
        _end(hass, w, "ended", why="failed")        # it may be written in part: never saved again over it
        raise
    # Saved: from here a stop again hears so, whatever comes next.
    answer: dict[str, Any] = {"ok": True, "walk_id": w.id, "saved": res["added"], "backup_id": res["backup_id"]}
    _end(hass, w, "saved", answer)
    n = res["added"] if isinstance(res["added"], int) else 0
    _count(hass, "saved_none" if n < 1 else "saved_1_5" if n <= 5 else "saved_6_20" if n <= 20 else "saved_21_up")
    if any((ready["got"].get("skipped") or {}).get(k) for k in ("poses_below_floor", "poses_above_floor", "poses_floor_unknown")):
        _count(hass, "off_floor")
    try:
        coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        seq = coord.heldout_rerun() if res["added"] and coord is not None and hasattr(coord, "heldout_rerun") else None
        answer = _answer(w, ready, res, seq)
        _ended(hass)[w.id]["answer"] = answer
    except Exception:  # noqa: BLE001 — saved all the same: the short answer says so
        _quiet_error("lidar_walk:answer")
    connection.send_result(msg["id"], answer)


class _Refused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def _async_pair(hass: HomeAssistant, w: Walk) -> dict[str, Any]:
    """The walk paired off the loop on the scan as it is placed now (refused, nothing written, where it no longer is),
    each point put on a plan of its floor too (room_walk.plan_frac, as a room walk's: never a scan). {points, got, scan,
    offset, band}."""
    from . import room_walk as RW  # noqa: PLC0415
    from . import scan_history as SH  # noqa: PLC0415
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    from .subzones import room_at  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    cal, mdl, fab = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)
    if cal is None or mdl is None:
        raise _Refused("not_ready")
    scan = await SH.async_arkit_now(hass, w.scan["map_id"])
    if scan is None:
        raise _Refused("no_scan_world")
    if not scan["placed"]:
        raise _Refused("line_up_here" if scan.get("line_up_here") else "not_placed")
    fl = scan["floor_id"]
    bases, scan_raise = dict(mdl.floor_base_elevations_m() or {}), _scan_raise(mdl, scan)
    heights = DH.Heights(copy.deepcopy(mdl.room_geometry_m() or {}), copy.deepcopy(mdl.room_meta() or {}))
    at = surfaces(bases, fl, heights.raise_at, scan_raise, scan.get("top_m"))
    rooms = dict(fab.rooms_flat() or {}) if fab is not None and hasattr(fab, "rooms_flat") else {}
    inner, excluded = innermost_on(hass), cal.excluded_sources()
    top = room_top(scan.get("outlines_m") or [], bases, fl, heights.raise_at, heights.holds, scan_raise,
                   scan.get("top_m"))
    offset = clock_offset(w.arrivals)
    w.sampler.drain()                                  # the last second's packets too
    poses, timed = list(w.poses), {k: list(v) for k, v in w.sampler.timed.items()}
    got = await hass.async_add_executor_job(lambda: pair(
        poses, timed, offset=offset or 0.0, to_house=scan["to_house"], floor_y=float(scan["floor_y_m"]), floor_id=fl,
        room_at=lambda x, y: room_at(rooms, fl, x, y, inner) if rooms else "", surface=at, excluded=excluded,
        top=top))
    ms = dom.get(DATA_MAPS)
    maps = ms.list_maps() if ms is not None and hasattr(ms, "list_maps") else []
    pts = []
    for p in got["points"]:
        on_plan = RW.plan_frac(maps, mdl.metres_to_map_frac, fl, p["x_m"], p["y_m"], p["room"]) if hasattr(mdl, "metres_to_map_frac") else None
        pts.append({**p, "device_id": w.key, "map_id": on_plan[0] if on_plan else "",
                    "x_frac": on_plan[1] if on_plan else 0.5, "y_frac": on_plan[2] if on_plan else 0.5})
    return {"points": pts, "got": got, "scan": scan, "offset": offset,
            "band": floor_band(bases, fl, scan_raise, scan.get("top_m"))}


def _answer(w: Walk, ready: dict, res: dict, seq: Any) -> dict[str, Any]:
    """walk_stop's whole answer (the module's words). The held-out test's new run (heldout_seq) is its own: a walk's
    points are test spots too, so its score is not set against the one before."""
    got, pts, offset = ready["got"], ready["points"], ready["offset"]
    skipped = {k: v for k, v in got["skipped"].items() if v}
    return {"ok": True, "walk_id": w.id, "saved": res["added"], "rooms": sorted({p["room"] for p in pts} - {""}),
            "points": [{"x_m": p["x_m"], "y_m": p["y_m"], "room": p["room"], "device_height_m": p["device_height_m"],
                        "receivers": len(p["scanner_readings"])} for p in pts],
            "skipped": skipped, "why": {k: WHY[k] for k in skipped}, "poses": got["poses"], "readings": got["readings"],
            "receivers": got["receivers"], "cadence_s": got["cadence_s"], "carry_m": got["carry_m"],
            "clock_offset_s": round(offset, 3) if offset is not None else None, "floor_id": ready["scan"]["floor_id"],
            "floor_band_m": ready["band"], "backup_id": res["backup_id"], "heldout_seq": seq}


WS_COMMANDS = (ws_scan_arkit, ws_walk_start, ws_walk_pose, ws_walk_stop)
