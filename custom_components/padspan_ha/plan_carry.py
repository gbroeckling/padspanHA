# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Carry-along: what was placed on a floor plan, moved with it when the plan is.

A plan's place in the house is corrected now and then: its scale was wrong, its
shape was squeezed, it was lined up again against another floor. Everything
put ON the plan is stored in metres, so it stays where the plan used to be: the
room traced on it, the receivers placed on it, the calibration spots clicked
on it, the lights and sensors standing in its rooms. (Owner's house, 2026-11:
a basement plan widened by 27 % left two receivers 1.1 m off and four devices
outside their room, each put right by hand.)

The model store notes where a plan stood before it was first moved
(`plans_moved_from`, ModelStore._put_map_transform). From that and where it
stands now, each thing that was placed on it has one new place: the same spot
on the picture. Nothing is moved on its own: `carry_list` says what could
move, `carry_apply` moves only the kinds asked for, after a backup, and
`carry_dismiss` says they are right where they are. Owner, 2026-11-16: "a
room the user drew is primary", and calibration data is never changed unless
asked.

What counts as placed on a plan:
  rooms      the rooms traced on it (its room_bounds), on its floor
  receivers  the receivers pinned on it, on its floor, standing in those rooms or in no room where no other plan reaches
  points     the calibration points recorded on it (their map_id)
  devices    the lights and sensors standing inside those rooms
"""
from __future__ import annotations

import copy
import logging
import math
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from .calibration_store import is_owner_point
from .const import (CALIBRATION_STORE_KEY, DATA_CALIBRATION, DATA_FABRIC, DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY,
                    MAPS_STORE_KEY, MODEL_STORE_KEY)
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

KINDS: tuple[str, ...] = ("rooms", "receivers", "points", "devices", "walls", "beacons", "zones")
MORE_KINDS: tuple[str, ...] = ("furniture", "openings")      # Live Aboard's, moved only by a room scan's correction (moves_between)
NEAR_ROOM_M = 0.5            # a signal wall belongs to a room when every point of it is in the room or this near its edge
MOVED_KEY = "plans_moved_from"
MIN_SHIFT_M = 0.05           # a thing that would move less than this is where it belongs


def _inside(x: float, y: float, P: list) -> bool:
    c = False
    for i in range(len(P)):
        x0, y0 = P[i][0], P[i][1]
        x1, y1 = P[i - 1][0], P[i - 1][1]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            c = not c
    return c


def _edge_dist(x: float, y: float, P: list) -> float:
    best = math.inf
    for i in range(len(P)):
        ax, ay, bx, by = float(P[i - 1][0]), float(P[i - 1][1]), float(P[i][0]), float(P[i][1])
        dx, dy = bx - ax, by - ay
        t = 0.0 if not (dx or dy) else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _zone_points(z: Any) -> list[list[float]]:
    """A sub-zone's shape as the points that place it: a polygon's corners, a circle's centre. [] if it has neither."""
    try:
        if isinstance(z, dict) and z.get("type") == "circle":
            return [[round(float(z["cx_m"]), 3), round(float(z["cy_m"]), 3)]]
        return [[round(float(p[0]), 3), round(float(p[1]), 3)] for p in (z.get("points_m") or [])] if isinstance(z, dict) else []
    except (TypeError, ValueError, KeyError, IndexError):
        return []


def _zones(hass: HomeAssistant) -> dict[str, dict]:
    """The sub-zones, where their store has been loaded (it loads on first use); {} otherwise."""
    from .const import DATA_SUBZONES  # noqa: PLC0415
    st = hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
    z = st.zones() if hasattr(st, "zones") else {}
    return z if isinstance(z, dict) else {}


def attach(hass: HomeAssistant) -> None:
    """Give the placement writer's note the sub-zones' places too: the model store reads only its own data, so what
    else stood on a plan when it moved is handed to it from here."""
    mdl = _stores(hass)[0]
    if mdl is not None and not callable(getattr(mdl, "carry_more", None)):
        mdl.carry_more = lambda: {"zones": {z: _zone_points(v) for z, v in _zones(hass).items() if _zone_points(v)}}


def _when(value: Any) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _stores(hass: HomeAssistant) -> tuple[Any, Any, Any, Any]:
    dom = hass.data.get(DOMAIN, {})
    return dom.get(DATA_MODEL), dom.get(DATA_MAPS), dom.get(DATA_CALIBRATION), dom.get(DATA_FABRIC)


def carry_plan(hass: HomeAssistant, map_id: str) -> dict[str, Any] | None:
    """What was placed on this plan and where each would go: {map_id, name, floor_id, at, shift_m, rooms: {name:
    points_m}, receivers: {source: [x, y]}, points: {id: [x, y]}, points_hand, devices: {entity_id: [x, y]}}, each
    kind holding only what would move MIN_SHIFT_M or more. None when the plan has not moved or nothing would."""
    mdl = _stores(hass)[0]
    if mdl is None:
        return None
    was = (mdl.data.get(MOVED_KEY) or {}).get(map_id)
    now = mdl.map_transform(map_id)
    if not (isinstance(was, dict) and now) or not fabric_truth.placement_is_readable(was) or not fabric_truth.placement_is_readable(now):
        return None
    if fabric_truth.placements_agree(was, now):
        return None
    # Only what stood there when the plan was moved, and stands there still: a thing placed or put right since then is
    # where the person wants it (the note's `stood`; a calibration point by when it was recorded).
    if not isinstance(was.get("stood"), dict):
        return None
    return moves_between(hass, map_id, was, now, note=was)


def snapshot(hass: HomeAssistant) -> SimpleNamespace:
    """Run on the event loop: a copy of everything moves_between reads, standing in for `hass` there, so it can run in
    the executor while the stores change under it (review 2026-12-21 B3: a whole floor's moves). Deep copies: the rooms,
    every placement, the receivers, lights, beacons and signal walls, the calibration points, the sub-zones, Live
    Aboard's furniture and openings, and of each plan what is read of it."""
    from .const import DATA_SUBZONES  # noqa: PLC0415
    mdl, ms, cal, _fab = _stores(hass)
    dom: dict[str, Any] = {}
    if mdl is not None:
        took = {k: copy.deepcopy(getattr(mdl, k)()) for k in ("room_geometry_m", "scanner_positions_m", "light_positions_m",
                                                             "rf_barriers_m", "beacon_positions_m")}
        moves = copy.deepcopy(mdl.data.get("map_transforms") or {})
        dom[DATA_MODEL] = SimpleNamespace(data={"map_transforms": moves}, map_transform=moves.get,
                                          **{k: (lambda v=v: v) for k, v in took.items()})
    if ms is not None:
        maps = [{k: copy.deepcopy(m[k]) for k in ("id", "kind", "name", "floor_id", "room_bounds", "receivers") if k in m}
                for m in ms.data.get("maps") or [] if isinstance(m, dict)]
        dom[DATA_MAPS] = SimpleNamespace(data={"maps": maps}, get_map=lambda i: next((m for m in maps if m.get("id") == i), None))
    if cal is not None:
        dom[DATA_CALIBRATION] = SimpleNamespace(data={"points": copy.deepcopy((getattr(cal, "data", None) or {}).get("points") or [])})
    zones = copy.deepcopy(_zones(hass))
    dom[DATA_SUBZONES] = SimpleNamespace(zones=lambda: zones)
    h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
    dom[DATA_HOUSE3D] = SimpleNamespace(data={k: copy.deepcopy(h3[k]) for k in ("pieces", "openings") if k in h3})
    return SimpleNamespace(data={DOMAIN: dom})


def moves_between(hass: HomeAssistant, map_id: str, was: dict, now: dict, *, note: dict | None = None, loose: bool = False,
                  more: bool = False, min_shift_m: float = MIN_SHIFT_M) -> dict[str, Any] | None:
    """What is placed on this plan and where each would go when its placement goes from `was` to `now`: the same spot
    on the picture (carry_plan's answer, which see). `note`: carry-along's note, and then only what it saw standing
    there; None: everything on the plan now. A room scan's correction (scan_correct.py) asks for more: `loose`, also
    what stands on the picture outside every room of the floor where no other plan of the floor reaches (a receiver
    pinned on it and standing there goes on either path); `more`, also
    Live Aboard's furniture and drawn doors and windows in those rooms (kinds "furniture", "openings"). None when
    nothing would move `min_shift_m` or more."""
    from .model_store import ModelStore  # noqa: PLC0415
    mdl, ms, cal, _fab = _stores(hass)
    m = ms.get_map(map_id) if ms is not None else None
    if mdl is None or not m or not fabric_truth.placement_is_readable(was) or not fabric_truth.placement_is_readable(now):
        return None
    stood = note.get("stood") if isinstance(note, dict) else None

    def still(kind: str, key: Any, pts: list) -> bool:
        if note is None:
            return True
        s = ((stood or {}).get(kind) or {}).get(key)
        if kind in ("receivers", "devices", "beacons"):
            s, pts = [s], [pts]
        try:
            return isinstance(s, list) and len(s) == len(pts) and all(math.dist((float(a[0]), float(a[1])), (float(b[0]), float(b[1]))) < 0.002 for a, b in zip(s, pts))
        except (TypeError, ValueError, IndexError):
            return False

    def before(p: dict) -> bool:
        if note is None:
            return True
        try:
            return _when(p.get("collected_at")) < _when(note.get("at"))
        except (TypeError, ValueError):
            return False
    # A spot in the house, read as its place on the picture where the plan WAS, then put where the plan IS. The inverse
    # is ModelStore's own (one arithmetic for a placement and its inverse), asked of the old record.
    old = SimpleNamespace(data={"map_transforms": {"was": was}})

    def frac(x: Any, y: Any) -> tuple[float, float] | None:
        try:
            return ModelStore.metres_to_map_frac(old, float(x), float(y), "was")
        except (TypeError, ValueError):
            return None

    def to(x: Any, y: Any) -> list[float] | None:
        f = frac(x, y)
        if f is None:
            return None
        nx, ny = fabric_truth.placement_metres(now, f[0], f[1])
        return [round(nx, 3), round(ny, 3)] if math.isfinite(nx) and math.isfinite(ny) else None

    floor = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
    on_floor = lambda v: isinstance(v, dict) and str(v.get("floor_id") or DEFAULT_FLOOR_ID) == floor  # noqa: E731
    far = lambda a, b: b is not None and math.dist((float(a[0]), float(a[1])), b) >= min_shift_m  # noqa: E731
    shift = 0.0
    out: dict[str, Any] = {"map_id": map_id, "name": str(m.get("name") or ""), "floor_id": floor, "at": (note or {}).get("at"),
                           "rooms": {}, "receivers": {}, "points": {}, "points_hand": 0, "devices": {}, "walls": {}, "beacons": {}, "zones": {},
                           **({"furniture": {}, "openings": {}} if more else {})}
    geo = mdl.room_geometry_m() or {}
    old_rooms: list[list] = []
    traced = note["traced"] if isinstance((note or {}).get("traced"), list) else None       # the rooms on it when it was moved
    for name in (m.get("room_bounds") or {}):
        if traced is not None and name not in traced:
            continue
        g = geo.get(name)
        pts = (g or {}).get("points_m") if on_floor(g) else None
        if not isinstance(pts, list) or len(pts) < 3 or not still("rooms", name, pts):
            continue
        new = [to(p[0], p[1]) for p in pts]
        if any(n is None for n in new):
            continue
        old_rooms.append(pts)
        d = max(math.dist((float(p[0]), float(p[1])), n) for p, n in zip(pts, new))
        if d >= min_shift_m:
            out["rooms"][name] = new
            shift = max(shift, d)
    # What sits in and around those rooms: a device or a fixed beacon standing in one, a signal wall every point of which
    # is in one of them or on its edge, a sub-zone whose middle is in one. Each only as the note saw it. With `loose`, also
    # what stands on the picture in no room of the floor, where no other plan of the floor reaches: nothing else claims it.
    floor_rooms = [g["points_m"] for g in geo.values() if on_floor(g) and isinstance(g.get("points_m"), list) and len(g["points_m"]) >= 3]
    others = [mdl.map_transform(str(o.get("id"))) for o in (ms.data.get("maps") or []) if isinstance(o, dict) and o.get("id") != map_id
              and o.get("kind") != "scan" and str(o.get("floor_id") or DEFAULT_FLOOR_ID) == floor]
    others = [SimpleNamespace(data={"map_transforms": {"o": t}}) for t in others if fabric_truth.placement_is_readable(t)]
    on_pic = lambda f: f is not None and -1e-9 <= f[0] <= 1 + 1e-9 and -1e-9 <= f[1] <= 1 + 1e-9  # noqa: E731

    def free(x: Any, y: Any) -> bool:
        if not on_pic(frac(x, y)):
            return False
        x, y = float(x), float(y)
        return not any(_inside(x, y, R) for R in floor_rooms) and not any(on_pic(ModelStore.metres_to_map_frac(o, x, y, "o")) for o in others)

    def reached(x: Any, y: Any) -> bool:
        """Another plan of the floor has this spot on its picture."""
        return any(on_pic(ModelStore.metres_to_map_frac(o, float(x), float(y), "o")) for o in others)

    def in_room(x: Any, y: Any, free_too: bool = loose) -> bool:
        return any(_inside(float(x), float(y), R) for R in old_rooms) or (free_too and free(x, y))
    by_room = lambda x, y: any(_inside(float(x), float(y), R) or _edge_dist(float(x), float(y), R) <= NEAR_ROOM_M for R in old_rooms) or (loose and free(x, y))  # noqa: E731

    def carried(kind: str, key: str, pts: list) -> None:
        nonlocal shift
        new = [to(p[0], p[1]) for p in pts]
        if any(n is None for n in new):
            return
        d = max(math.dist((float(p[0]), float(p[1])), n) for p, n in zip(pts, new))
        if d >= min_shift_m:
            out[kind][key] = new
            shift = max(shift, d)

    pos = mdl.scanner_positions_m() or {}
    # The receivers pinned on it when it was moved (the note's own list, where the move kept one); else those on it now.
    # A plan's pins are every receiver of its floor that lands on its picture (ModelStore.async_rederive_map_fracs), so on
    # a floor with another plan a pin alone doesn't say a receiver is this plan's (review 2026-12-20: one in a room only
    # the floor's other plan traces was moved with this one). Carry-along holds one back only where another plan of the
    # floor reaches it and it stands in no room traced on this one; a floor with one plan moves its pins as before, rooms
    # drawn elsewhere (the robovac import, Layout, Plan AI) or not (second review). A room scan's correction (`loose`)
    # takes a receiver in a room traced on this plan, or in no room where no other plan reaches.
    pinned = note["receivers"] if isinstance((note or {}).get("receivers"), list) else [r.get("source") for r in m.get("receivers") or [] if isinstance(r, dict)]
    for src in pinned:
        v = pos.get(src) if src else None
        if not (on_floor(v) and v.get("x_m") is not None and v.get("y_m") is not None and still("receivers", src, [v["x_m"], v["y_m"]])):
            continue
        n = to(v["x_m"], v["y_m"])
        if not far((v["x_m"], v["y_m"]), n):
            continue
        if in_room(v["x_m"], v["y_m"], free_too=True) if loose else (in_room(v["x_m"], v["y_m"]) or not reached(v["x_m"], v["y_m"])):
            out["receivers"][src] = n
            shift = max(shift, math.dist((float(v["x_m"]), float(v["y_m"])), n))
        elif not loose:                              # held back: another plan reaches it (carry_apply counts a move that held one)
            out["receivers_held"] = out.get("receivers_held", 0) + 1
    for p in ((getattr(cal, "data", None) or {}).get("points") or []) if cal is not None else []:
        if isinstance(p, dict) and p.get("map_id") == map_id and p.get("x_m") is not None and p.get("y_m") is not None and p.get("id") and before(p):
            n = to(p["x_m"], p["y_m"])
            if far((p["x_m"], p["y_m"]), n):
                out["points"][str(p["id"])] = n
                out["points_hand"] += 1 if is_owner_point(p.get("label")) else 0
                shift = max(shift, math.dist((float(p["x_m"]), float(p["y_m"])), n))
    some = bool(old_rooms) or loose
    for eid, v in (mdl.light_positions_m() or {}).items() if some else []:
        if on_floor(v) and v.get("x_m") is not None and v.get("y_m") is not None \
                and still("devices", eid, [v["x_m"], v["y_m"]]) and in_room(v["x_m"], v["y_m"]):
            n = to(v["x_m"], v["y_m"])
            if far((v["x_m"], v["y_m"]), n):
                out["devices"][eid] = n
                shift = max(shift, math.dist((float(v["x_m"]), float(v["y_m"])), n))
    for b in (mdl.rf_barriers_m() or []) if some else []:
        pts = b.get("points_m") if on_floor(b) and b.get("id") else None
        if isinstance(pts, list) and len(pts) >= 2 and still("walls", str(b["id"]), pts) and all(by_room(p[0], p[1]) for p in pts):
            carried("walls", str(b["id"]), pts)
    for key, v in (mdl.beacon_positions_m() or {}).items() if some else []:
        if on_floor(v) and v.get("x_m") is not None and v.get("y_m") is not None and still("beacons", key, [v["x_m"], v["y_m"]]) and in_room(v["x_m"], v["y_m"]):
            carried("beacons", key, [[v["x_m"], v["y_m"]]])
    for zid, z in _zones(hass).items() if some else []:
        pts = _zone_points(z)
        if pts and on_floor(z) and still("zones", zid, pts) and in_room(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)):
            carried("zones", zid, pts)
    if more and some:
        from .house3d_store import OPENING_ID  # noqa: PLC0415
        h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
        for pid, pc in (h3.get("pieces") or {}).items() if isinstance(h3.get("pieces"), dict) else []:
            if on_floor(pc) and pc.get("x_m") is not None and pc.get("y_m") is not None and not pc.get("plan_ai_pending") and in_room(pc["x_m"], pc["y_m"]):
                carried("furniture", str(pid), [[pc["x_m"], pc["y_m"]]])
        for oid, o in (h3.get("openings") or {}).items() if isinstance(h3.get("openings"), dict) else []:
            ends = [o.get("a_m"), o.get("b_m")] if isinstance(o, dict) and OPENING_ID.fullmatch(str(oid)) else []
            if on_floor(o) and all(isinstance(e, list) and len(e) >= 2 for e in ends) and ends and all(by_room(e[0], e[1]) for e in ends):
                carried("openings", str(oid), [e[:2] for e in ends])
    if not any(out.get(k) for k in (*KINDS, *MORE_KINDS)):
        return None
    out["shift_m"] = round(shift, 2)
    return out


def _summary(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan's carry as the panel lists it: counts and names, never a coordinate it has no use for."""
    return {"map_id": plan["map_id"], "name": plan["name"], "floor_id": plan["floor_id"], "at": plan["at"], "shift_m": plan["shift_m"],
            "rooms": sorted(plan["rooms"]), "receivers": len(plan["receivers"]), "points": len(plan["points"]),
            "points_hand": plan["points_hand"], "devices": len(plan["devices"]),
            "walls": len(plan["walls"]), "beacons": len(plan["beacons"]), "zones": len(plan["zones"])}


async def _forget(hass: HomeAssistant, map_ids: list[str]) -> None:
    mdl = _stores(hass)[0]
    moved = mdl.data.get(MOVED_KEY) if mdl is not None else None
    if isinstance(moved, dict) and any(moved.pop(i, None) is not None for i in list(map_ids)):
        await mdl.store.async_save(mdl.data)


async def carry_list(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every plan that has moved with something still standing where it was. A plan noted as moved with nothing left
    to carry (a new plan placed for the first time, one deleted, one moved back) is forgotten here."""
    attach(hass)
    mdl = _stores(hass)[0]
    moved = dict((mdl.data.get(MOVED_KEY) or {}) if mdl is not None else {})
    out, gone = [], []
    for map_id in moved:
        plan = carry_plan(hass, map_id)
        if plan is None:
            gone.append(map_id)
        else:
            out.append(_summary(plan))
    if gone:
        await _forget(hass, gone)
    return out


async def carry_apply(hass: HomeAssistant, map_id: str, kinds: list[str]) -> dict[str, Any]:
    """Move the kinds asked for with the plan, after a backup (refused without one). {ok, moved: {kind: n},
    backup_id} or {ok: False, code, message}. Whatever was not asked for stays, and the plan is no longer listed."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    plan = carry_plan(hass, map_id)
    kinds = [k for k in KINDS if k in (kinds or [])]
    if plan is None:
        return {"ok": False, "code": "nothing", "message": "Nothing placed on this plan would move now."}
    if not kinds:
        return {"ok": False, "code": "none_chosen", "message": "Tick what should move with the plan."}
    backup_id = await _auto_backup(hass, "Before moving what was placed on '" + (plan["name"] or "a plan") + "' with it",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY])
    if not backup_id:
        return {"ok": False, "code": "backup_failed",
                "message": "The safety backup couldn't be made, so nothing was moved. Check Home Assistant's storage and try again."}
    # Answered, before the first write: a move cut short (a write that fails, a restart) is never made a second time
    # from the same note. The backup just taken holds everything as it was.
    await _forget(hass, [map_id])
    moved = {k: n for k, n in (await write_moves(hass, plan, kinds)).items() if k in KINDS}
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("plan_carry:carry_apply")
        pass
    # The usage report: a move made while a receiver pinned on the plan was held back (another plan of the floor reaches
    # it, and it stands in no room traced on this one: the review of 2026-12-20's rule), once a move. A count, no more.
    if plan.get("receivers_held"):
        try:
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, "plan_carry:held_back_receivers")
        except Exception:  # noqa: BLE001 — the report never stops a move
            _quiet_error("plan_carry:held_back")
    return {"ok": True, "moved": moved, "backup_id": backup_id}


async def write_moves(hass: HomeAssistant, plan: dict[str, Any], kinds: list[str]) -> dict[str, int]:
    """Write the kinds asked for of a plan's moves (moves_between), each through its own store's writer: {kind: n}.
    The caller takes the backup first (carry_apply, scan_correct.apply)."""
    mdl, _ms, cal, fab = _stores(hass)
    map_id = plan["map_id"]
    moved = dict.fromkeys((*KINDS, *MORE_KINDS), 0)
    floor = plan["floor_id"]
    if "rooms" in kinds and fab is not None:
        for name, pts in plan["rooms"].items():
            res = await fab.async_correct_room(floor, name, {"type": "poly", "points_m": pts})
            moved["rooms"] += 1 if res.get("ok") else 0
    if "receivers" in kinds:
        pos = mdl.scanner_positions_m() or {}
        for src, (x, y) in plan["receivers"].items():
            v = pos.get(src) or {}
            await mdl.async_set_scanner_position_m(src, x, y, float(v.get("z_m") if v.get("z_m") is not None else 2.4), floor)
            moved["receivers"] += 1
    if "devices" in kinds:
        lp = mdl.light_positions_m() or {}
        for eid, (x, y) in plan["devices"].items():
            v = lp.get(eid) or {}
            keep = {k: v[k] for k in ("color", "shape", "rotation", "width_cm", "height_cm", "margin_cm", "label") if v.get(k) is not None}
            await mdl.async_set_light_position_m(eid, x, y, floor, **keep)       # its height is kept (KEEP_HEIGHT)
            moved["devices"] += 1
    if "walls" in kinds:
        bars = {str(b.get("id")): b for b in (mdl.rf_barriers_m() or []) if isinstance(b, dict)}
        for bid, pts in plan["walls"].items():
            if bid in bars and await mdl.async_set_rf_barrier_m({**bars[bid], "points_m": pts}):
                moved["walls"] += 1
    if "beacons" in kinds:
        bp = mdl.beacon_positions_m() or {}
        for key, pts in plan["beacons"].items():
            v = bp.get(key) or {}
            await mdl.async_set_beacon_position_m(key, pts[0][0], pts[0][1], floor, room=str(v.get("room") or ""), kind=str(v.get("kind") or ""),
                                                  label=str(v.get("label") or ""), map_id=v.get("map_id"))      # its height is kept
            moved["beacons"] += 1
    if "zones" in kinds and plan["zones"]:
        from .const import DATA_SUBZONES  # noqa: PLC0415
        zs = hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
        for zid, pts in plan["zones"].items():
            z = (zs.zones() if zs is not None else {}).get(zid)
            if not z:
                continue
            new = {**z, "cx_m": pts[0][0], "cy_m": pts[0][1]} if z.get("type") == "circle" else {**z, "points_m": pts}
            await zs.async_put(zid, new)
            moved["zones"] += 1
    if "points" in kinds and cal is not None:
        moved["points"] = await cal.async_move_points({pid: (x, y) for pid, (x, y) in plan["points"].items()}, map_id)
    if any(plan.get(k) for k in MORE_KINDS if k in kinds):
        from . import house3d_store as H  # noqa: PLC0415
        house = hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D)
        h3 = getattr(house, "data", None) or {}
        changes: dict[str, dict] = {}
        for kind, section in (("furniture", "pieces"), ("openings", "openings")):
            for key, pts in (plan.get(kind) or {}).items() if kind in kinds else []:
                e = (h3.get(section) or {}).get(key)
                if isinstance(e, dict):
                    changes.setdefault(section, {})[key] = ({**e, "x_m": pts[0][0], "y_m": pts[0][1]} if section == "pieces"
                                                            else {**e, "a_m": [pts[0][0], pts[0][1]], "b_m": [pts[1][0], pts[1][1]]})
        if changes:
            async with house.lock:
                try:
                    ok = await house.async_write(H.apply_edit(house.data, changes))
                except (H.EditError, H.NewerFile):          # a file this version may not change: the 3D house stays as it is
                    _quiet_error("plan_carry:write_moves_house3d")
                    ok = False
                if ok:
                    moved["furniture"] += len(changes.get("pieces") or {})
                    moved["openings"] += len(changes.get("openings") or {})
    return moved


@websocket_api.websocket_command({"type": "padspan_ha/plan_carry_list"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_plan_carry_list(hass: HomeAssistant, connection, msg) -> None:
    connection.send_result(msg["id"], {"plans": await carry_list(hass)})


@websocket_api.websocket_command({"type": "padspan_ha/plan_carry_apply", vol.Required("map_id"): str, vol.Required("kinds"): [vol.In(KINDS)]})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_plan_carry_apply(hass: HomeAssistant, connection, msg) -> None:
    connection.send_result(msg["id"], await carry_apply(hass, msg["map_id"], msg["kinds"]))


@websocket_api.websocket_command({"type": "padspan_ha/plan_carry_dismiss", vol.Required("map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_plan_carry_dismiss(hass: HomeAssistant, connection, msg) -> None:
    """They are right where they are: the plan is no longer listed, and nothing is moved."""
    await _forget(hass, [msg["map_id"]])
    connection.send_result(msg["id"], {"ok": True})


WS_COMMANDS = (ws_plan_carry_list, ws_plan_carry_apply, ws_plan_carry_dismiss)
