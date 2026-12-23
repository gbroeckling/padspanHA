# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Walk for true positions: the PadSpan iPhone app's walk, its readings made calibration points (the owner, 2026-12-23:
saved like Walk a room's points but each at its exact spot and floor, marked as from a LiDAR walk, shown and removable
on the Cleanup card, judged by the house test that holds points back).

The app scans a room with RoomPlan (maps_scan_create; its answer's `arkit` says how the scan's own world sits in the
house) and, in the same AR session, records the phone's pose twice a second. PadSpan tracks the same phone by its IRK.

  padspan_ha/walk_start {map_id, device_id}         the phone's readings sampled live from now on, every POLL_S
                                                    (vacuum_sampler.DeviceSampler): the buffer keeps 32 readings an
                                                    address, gone long before a walk ends
  padspan_ha/walk_pose  {walk_id, t, x, y, z, yaw}  one pose of that AR session, t on the phone's clock (unix s)
  padspan_ha/walk_stop  {walk_id}                   the walk paired, laid on the house and saved

The pairing (pair: pure, off the event loop):
  - the clocks: the phone's and Home Assistant's differ by an unknown amount. A pose's arrival less its own time is that
    difference and its trip, never less, so the least of them is the difference (to within the shortest trip);
  - each packet is placed where the phone was at its moment: read straight between the two poses around it, when they
    are no more than GAP_POSES of the walk's own pose interval apart (none missing between them); else it has none;
  - a pose's (X, Z) goes on the house through the scan's placement as it stands at the stop (scan_history.arkit), its
    height Y over the scan's floor (floor_y_m);
  - its floor: a pose under the scan's floor, or as high as the next floor up (the house's own floor heights; with no
    floor above, the top of the scan's highest wall) is off the scan's floor, and nothing heard there is kept. A walk
    stays on its scan's floor: a floor change needs a scan there;
  - points spaced as the robovac's walker spaces its own (vacuum_import.VacuumStore.async_walk): a spot at least
    WALK_APART_M from every other spot of its room (two sides of a wall are two spots), seeded along the walk; each
    packet goes to the nearest spot of its room. A spot is kept where WALK_MIN_SOURCES receivers or more heard it
    MIN_SCANNER_SAMPLES times each, as there. Its point is where its packets were heard (their medians), with that
    height above the floor.

Saved (_async_save, CalibrationStore.async_add_lidar_walk): one save after a calibration backup (async_backup_first:
none, nothing added), each point source lidar_walk at its spot and floor; then the held-out test runs again, as after
Walk a room. Safe if the app goes: a walk with no pose for SILENT_POSES of its own intervals ends there, its sampling
stopped and nothing saved; none samples longer than WALK_MAX_S. Administrators only, as the scan is. A key is never
logged, printed or answered: a device goes by the id the app sent, written nowhere but the points' device_id, as every
point of a phone is.
"""

from __future__ import annotations

import asyncio
import bisect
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
from .const import DATA_CALIBRATION, DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN
from .quiet_errors import note as _quiet_error
from .vacuum_import import WALK_APART_M, WALK_MIN_SOURCES
from .vacuum_sampler import POLL_S, DeviceSampler
from .ws_common import id_text

_LOGGER = logging.getLogger(__name__)

SOURCE = LIDAR_WALK_SOURCE
WALK_ID_PREFIX = "lw_"
DATA_WALKS = "lidar_walks"            # hass.data[DOMAIN]: {walk_id: Walk} under way
DATA_ENDED = "lidar_walks_ended"      # ...{walk_id: {"reason", "answer"?}} of the last ENDED_KEPT that ended
ENDED_KEPT = 8
APP_POSE_S = 0.5                      # the app's pose interval (2 Hz, its PoseRecorder) until a walk's own poses say
GAP_POSES = 1.5                       # two poses further apart than this many intervals: one is missing between them
# No pose for this many of the walk's intervals: the app is gone. Its reconnect waits 0, 1, 2, 3, 4 and 5 s (its
# README), 15 s over the first six tries: at its 2 Hz, 30 poses. Poses it held back meanwhile arrive late and pair.
SILENT_POSES = 30
WALK_MAX_S = 3600.0                   # sampled for an hour at most (the app's walk design: an hour is ~7,200 poses)
COORD_MAX_M = 10_000.0                # an AR session's metres: anything further from its start is no pose
CODES = ("no_scan_world", "not_placed", "unknown_device", "busy", "not_found", "ended", "stopping", "saved", "too_long",
         "backup_failed", "not_ready")
WORDS = {
    "no_scan_world": "This plan is not a room scan PadSpan can walk on: scan the room with the PadSpan app first.",
    "not_placed": "This scan isn't placed among the house's rooms yet: line it up first.",
    "unknown_device": "PadSpan doesn't hear that device now.",
    "busy": "That device is walking for someone else now.",
    "not_found": "There is no such walk.",
    "ended": "This walk has ended: no pose came for a while, so nothing of it was saved.",
    "stopping": "This walk is being saved.",
    "saved": "This walk was saved: start a new one to walk again.",
    "too_long": "This walk is an hour long, the most a walk samples: stop it to save it.",
    "backup_failed": "The safety backup couldn't be made, so no calibration point was added.",
    "not_ready": "PadSpan is still loading.",
}
# Why something was not saved, for the answer (its skipped counts).
WHY = {
    "poses_below_floor": "lower than the scan's floor: a walk stays on its scan's floor; scan a room there to walk it",
    "poses_above_floor": "as high as the floor above, or above the scan's walls: a walk stays on its scan's floor; scan a "
                         "room there to walk it",
    "readings_without_pose": "heard when the phone's place wasn't known (before the first pose, after the last, or "
                             "with a pose missing around it)",
    "readings_off_floor": "heard while the phone was off the scan's floor",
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


# ── the pairing (pure) ────────────────────────────────────────────────────────────────────────────────────────────────

def pair(poses: list[tuple[float, float, float, float]], timed: dict[str, list[tuple[float, float]]], *, offset: float,
         to_house: dict, floor_y: float, up_m: float | None, floor_id: str, room_at: Callable[[float, float], str],
         excluded: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Pure (and off the loop: a walk is thousands of packets). poses: (t, X, Y, Z) of the AR session, t on the phone's
    clock; timed: {receiver: [(unix time on Home Assistant's clock, RSSI)]}; offset: Home Assistant's clock less the
    phone's; to_house: {a, b} (scan_history.arkit); floor_y: the scan's floor in the session; up_m: how high over it a
    pose is off it (None: no bound above); room_at(x_m, y_m): the drawn room there, "" none. The module's words.
    {points: [the points to store, without their plan], skipped: {why: n}, poses, readings, receivers, cadence_s}."""
    a, b = to_house["a"], to_house["b"]
    ps = sorted({p[0]: p for p in poses}.values())
    ts = [p[0] for p in ps]
    gap = GAP_POSES * cadence(ts)
    house = [(a[0][0] * p[1] + a[0][1] * p[3] + b[0], a[1][0] * p[1] + a[1][1] * p[3] + b[1], p[2] - floor_y) for p in ps]
    on = [h >= 0.0 and (up_m is None or h < up_m) for _x, _y, h in house]
    skipped = {"poses_below_floor": sum(1 for _x, _y, h in house if h < 0.0),
               "poses_above_floor": sum(1 for _x, _y, h in house if h >= 0.0 and up_m is not None and h >= up_m),
               "readings_without_pose": 0, "readings_off_floor": 0, "spots_too_few_readings": 0}
    rooms = [room_at(x, y) if ok else "" for (x, y, _h), ok in zip(house, on)]
    # The spots, seeded along the walk as the walker does: a pose on the floor at least WALK_APART_M from every spot of
    # its room. Kept per room in WALK_APART_M squares, so the nearest spot is looked for only round a packet.
    spots: list[dict] = []
    cells: dict[tuple, list[int]] = {}

    def cell(x: float, y: float) -> tuple[int, int]:
        return math.floor(x / WALK_APART_M), math.floor(y / WALK_APART_M)

    def nearest(room: str, x: float, y: float, near_only: bool = True) -> int | None:
        """The nearest spot of the room: among those within two squares, or (near_only False) any of the room's."""
        cx, cy = cell(x, y)
        ids = (j for dx in range(-2, 3) for dy in range(-2, 3) for j in cells.get((room, cx + dx, cy + dy), ())) if near_only \
            else (j for j, s in enumerate(spots) if s["room"] == room)
        best, bd = None, math.inf
        for i in ids:
            d = math.hypot(spots[i]["x"] - x, spots[i]["y"] - y)
            if d < bd:
                best, bd = i, d
        return best

    def seed(room: str, x: float, y: float) -> int:
        spots.append({"room": room, "x": x, "y": y, "by": {}, "at": [], "xs": [], "ys": [], "hs": []})
        cx, cy = cell(x, y)
        cells.setdefault((room, cx, cy), []).append(len(spots) - 1)
        return len(spots) - 1

    for (x, y, _h), ok, room in zip(house, on, rooms):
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
            (x0, y0, h0), (x1, y1, h1) = house[k], house[k + 1]
            x, y, h = x0 + f * (x1 - x0), y0 + f * (y1 - y0), h0 + f * (h1 - h0)
            if h < 0.0 or (up_m is not None and h >= up_m):
                skipped["readings_off_floor"] += 1
                continue
            room = rooms[k] if on[k] and on[k + 1] and rooms[k] == rooms[k + 1] else room_at(x, y)
            i = nearest(room, x, y)
            if i is None:
                i = nearest(room, x, y, near_only=False)
            if i is None:                                  # heard in a room no pose stood in (a corner crossed between two)
                i = seed(room, x, y)
            s = spots[i]
            s["by"].setdefault(str(src), []).append(float(rssi))
            s["at"].append(w)
            s["xs"].append(x)
            s["ys"].append(y)
            s["hs"].append(h)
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
            "cadence_s": round(cadence(ts), 3)}


def up_from(bases: dict[str, float], floor_id: str, top_m: float | None) -> float | None:
    """How high over a floor a pose is off it: up to the next floor's walking surface (the house's floor heights,
    ModelStore.floor_base_elevations_m; floors of one storey share a base), else the top of the scan's own walls."""
    here = bases.get(floor_id)
    above = [v - here for v in bases.values() if here is not None and v > here]
    return min(above) if above else top_m


# ── a walk under way ──────────────────────────────────────────────────────────────────────────────────────────────────

class Walk:
    """One walk: the device's packets sampled, the poses kept as they come, until its stop or its silence."""

    def __init__(self, hass: HomeAssistant, walk_id: str, user_id: str | None, key: str, scan: dict) -> None:
        self.hass, self.id, self.user_id, self.key, self.scan = hass, walk_id, user_id, key, scan
        coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        self.sampler = DeviceSampler(hass, lambda: DH.addresses((getattr(coord, "data", None) or {}).get(key)))
        self.poses: list[tuple[float, float, float, float]] = []
        self.arrivals: list[tuple[float, float]] = []       # (arrival on Home Assistant's clock, the pose's own time)
        self.t0 = self.last = time.monotonic()
        self.full = False
        self.task: asyncio.Task | None = None

    def silent_s(self) -> float:
        return SILENT_POSES * cadence(sorted(p[0] for p in self.poses[-64:]))

    def add(self, t: float, x: float, y: float, z: float) -> None:
        self.poses.append((t, x, y, z))
        self.arrivals.append((time.time(), t))
        self.last = time.monotonic()

    def step(self) -> bool:
        """One tick: the device sampled; the walk ended, nothing saved, once the app has gone silent (False then)."""
        self.sampler.tick()
        now = time.monotonic()
        if now - self.last > self.silent_s():
            _end(self.hass, self, "ended")
            return False
        if not self.full and now - self.t0 > WALK_MAX_S:
            self.full = True
            self.sampler.stop()
        return True

    async def run(self) -> None:
        try:
            while self.step():
                await asyncio.sleep(POLL_S)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — a walk whose sampling fails ends, nothing saved
            _quiet_error("lidar_walk:tick")
            _end(self.hass, self, "ended")

    def stop(self) -> None:
        if self.task is not None and self.task is not asyncio.current_task():
            self.task.cancel()
        self.sampler.stop()


def _walks(hass: HomeAssistant) -> dict[str, Walk]:
    return hass.data.setdefault(DOMAIN, {}).setdefault(DATA_WALKS, {})


def _ended(hass: HomeAssistant) -> dict[str, dict]:
    return hass.data.setdefault(DOMAIN, {}).setdefault(DATA_ENDED, {})


def _end(hass: HomeAssistant, walk: Walk, reason: str, answer: dict | None = None) -> None:
    """A walk over: its sampling stopped, out of the walks under way, its end kept (the last ENDED_KEPT)."""
    walk.stop()
    _walks(hass).pop(walk.id, None)
    ended = _ended(hass)
    ended[walk.id] = {"reason": reason, **({"answer": answer} if answer is not None else {})}
    for k in list(ended)[:-ENDED_KEPT]:
        ended.pop(k, None)


def async_stop_all(hass: HomeAssistant) -> None:
    """PadSpan is being unloaded: every walk ends, nothing saved."""
    for w in list(_walks(hass).values()):
        _end(hass, w, "ended")


def _user(connection) -> str | None:
    u = getattr(connection, "user", None)
    return getattr(u, "id", None)


def _mine(hass: HomeAssistant, connection, walk_id: str) -> tuple[Walk | None, str | None]:
    """The walk this user may send to, or the code of why not."""
    w = _walks(hass).get(walk_id)
    if w is not None and w.user_id == _user(connection):
        return w, None
    done = _ended(hass).get(walk_id)
    if done is not None and w is None:
        return None, done["reason"] if done["reason"] in ("stopping", "saved") else "ended"
    return None, "not_found"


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

def _no(connection, msg, code: str) -> None:
    connection.send_error(msg["id"], code, WORDS[code])


@websocket_api.websocket_command({"type": "padspan_ha/walk_start", vol.Required("map_id"): id_text,
                                  vol.Required("device_id"): vol.All(str, vol.Length(min=1, max=200))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_walk_start(hass: HomeAssistant, connection, msg) -> None:
    """Start a walk on a placed room scan: the device's readings sampled live from now on. {ok, walk_id, map_id,
    floor_id, poll_s, silent_poses, silent_s, max_s, addresses, sampler, floor_band_m, arkit}."""
    from . import scan_history as SH  # noqa: PLC0415
    scan = await SH.async_arkit_now(hass, msg["map_id"])
    if scan is None:
        return _no(connection, msg, "no_scan_world")
    if not scan["placed"]:
        return _no(connection, msg, "not_placed")
    dom = hass.data.get(DOMAIN, {})
    found = DH.find(getattr(dom.get("presence_coordinator"), "data", None) or {}, msg["device_id"])
    if found is None:
        return _no(connection, msg, "unknown_device")
    key = found[0]
    user = _user(connection)
    for w in list(_walks(hass).values()):
        if w.key == key:
            if w.user_id != user:
                return _no(connection, msg, "busy")
            _end(hass, w, "ended")                     # the same person starting again: the walk before ends unsaved
    mdl = dom.get(DATA_MODEL)
    bases = mdl.floor_base_elevations_m() if mdl is not None else {}
    up = up_from(bases, scan["floor_id"], scan.get("top_m"))
    walk = Walk(hass, WALK_ID_PREFIX + os.urandom(4).hex(), user, key, scan)
    walk.sampler.tick()                                # its addresses' samplers on now, before the answer
    _walks(hass)[walk.id] = walk
    walk.task = hass.async_create_background_task(walk.run(), "padspan_ha LiDAR walk")
    connection.send_result(msg["id"], {"ok": True, "walk_id": walk.id, "map_id": scan["map_id"], "floor_id": scan["floor_id"],
                                       "poll_s": POLL_S, "silent_poses": SILENT_POSES, "silent_s": walk.silent_s(),
                                       "max_s": WALK_MAX_S, "addresses": walk.sampler.addresses, "sampler": walk.sampler.mode,
                                       "floor_band_m": [0.0, up], "arkit": {k: scan[k] for k in (
                                           "frame", "floor_y_m", "to_house", "placed", "map_id", "floor_id")}})


@websocket_api.websocket_command({"type": "padspan_ha/walk_pose", vol.Required("walk_id"): id_text,
                                  vol.Required("t"): vol.All(vol.Coerce(float), _finite),
                                  vol.Required("x"): vol.All(vol.Coerce(float), _coord),
                                  vol.Required("y"): vol.All(vol.Coerce(float), _coord),
                                  vol.Required("z"): vol.All(vol.Coerce(float), _coord),
                                  vol.Required("yaw"): vol.All(vol.Coerce(float), _finite)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_walk_pose(hass: HomeAssistant, connection, msg) -> None:
    """One pose of the walk's AR session (t: the phone's clock, unix seconds; x, y, z: the session's world, metres; yaw:
    radians about +Y). {ok, poses}."""
    w, why = _mine(hass, connection, msg["walk_id"])
    if w is None:
        return _no(connection, msg, why)
    if w.full:
        w.last = time.monotonic()                      # the app is there: the walk waits for its stop
        return _no(connection, msg, "too_long")
    w.add(msg["t"], msg["x"], msg["y"], msg["z"])
    connection.send_result(msg["id"], {"ok": True, "poses": len(w.poses)})


@websocket_api.websocket_command({"type": "padspan_ha/walk_stop", vol.Required("walk_id"): id_text})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_walk_stop(hass: HomeAssistant, connection, msg) -> None:
    """End a walk and save it: its readings paired with its poses, laid on the house, and saved as calibration points
    marked as a LiDAR walk, at each spot and floor, after a backup. {ok, walk_id, saved, rooms, points, skipped, why,
    poses, readings, receivers, cadence_s, clock_offset_s, floor_band_m, backup_id, heldout_before, heldout_seq}.
    Asked again after it was saved: the same answer."""
    done = _ended(hass).get(msg["walk_id"])
    if done is not None and done.get("answer") is not None and msg["walk_id"] not in _walks(hass):
        connection.send_result(msg["id"], {**done["answer"], "again": True})
        return
    w, why = _mine(hass, connection, msg["walk_id"])
    if w is None:
        return _no(connection, msg, why)
    _end(hass, w, "stopping")
    try:
        answer = await _async_save(hass, w)
    except PointsChangeRefused:
        _ended(hass)[w.id] = {"reason": "ended"}
        return _no(connection, msg, "backup_failed")
    except _NotReady:
        _ended(hass)[w.id] = {"reason": "ended"}
        return _no(connection, msg, "not_ready")
    except Exception:
        _quiet_error("lidar_walk:save")
        _ended(hass)[w.id] = {"reason": "ended"}
        raise
    _ended(hass)[w.id] = {"reason": "saved", "answer": answer}
    connection.send_result(msg["id"], answer)


class _NotReady(Exception):
    pass


async def _async_save(hass: HomeAssistant, w: Walk) -> dict[str, Any]:
    """The walk paired off the loop, each point put on a plan of its floor too (room_walk.plan_frac, as a room walk's:
    never a scan), and saved in one go by CalibrationStore.async_add_lidar_walk, whose async_backup_first comes first."""
    from . import room_walk as RW  # noqa: PLC0415
    from . import scan_history as SH  # noqa: PLC0415
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    from .subzones import room_at  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    cal, mdl, fab = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)
    if cal is None or mdl is None:
        raise _NotReady
    scan = await SH.async_arkit_now(hass, w.scan["map_id"]) or w.scan     # the placement as it stands now, else at its start
    fl = scan["floor_id"]
    up = up_from(mdl.floor_base_elevations_m(), fl, scan.get("top_m"))
    rooms = dict(fab.rooms_flat() or {}) if fab is not None and hasattr(fab, "rooms_flat") else {}
    inner, excluded = innermost_on(hass), cal.excluded_sources()
    offset = clock_offset(w.arrivals)
    poses, timed = list(w.poses), {k: list(v) for k, v in w.sampler.timed.items()}
    got = await hass.async_add_executor_job(lambda: pair(
        poses, timed, offset=offset or 0.0, to_house=scan["to_house"], floor_y=float(scan["floor_y_m"]), up_m=up, floor_id=fl,
        room_at=lambda x, y: room_at(rooms, fl, x, y, inner) if rooms else "", excluded=excluded))
    ms = dom.get(DATA_MAPS)
    maps = ms.list_maps() if ms is not None and hasattr(ms, "list_maps") else []
    pts = []
    for p in got["points"]:
        on_plan = RW.plan_frac(maps, mdl.metres_to_map_frac, fl, p["x_m"], p["y_m"], p["room"]) if hasattr(mdl, "metres_to_map_frac") else None
        pts.append({**p, "device_id": w.key, "map_id": on_plan[0] if on_plan else "",
                    "x_frac": on_plan[1] if on_plan else 0.5, "y_frac": on_plan[2] if on_plan else 0.5})
    coord = dom.get("presence_coordinator")
    before = getattr(coord, "_heldout", None)
    res = await cal.async_add_lidar_walk(pts, w.id)
    seq = coord.heldout_rerun() if res["added"] and coord is not None and hasattr(coord, "heldout_rerun") else None
    skipped = {k: v for k, v in got["skipped"].items() if v}
    return {"ok": True, "walk_id": w.id, "saved": res["added"], "rooms": sorted({p["room"] for p in pts} - {""}),
            "points": [{"x_m": p["x_m"], "y_m": p["y_m"], "room": p["room"], "device_height_m": p["device_height_m"],
                        "receivers": len(p["scanner_readings"])} for p in pts],
            "skipped": skipped, "why": {k: WHY[k] for k in skipped}, "poses": got["poses"], "readings": got["readings"],
            "receivers": got["receivers"], "cadence_s": got["cadence_s"],
            "clock_offset_s": round(offset, 3) if offset is not None else None, "floor_id": fl, "floor_band_m": [0.0, up],
            "backup_id": res["backup_id"], "heldout_before": before, "heldout_seq": seq}


WS_COMMANDS = (ws_walk_start, ws_walk_pose, ws_walk_stop)
