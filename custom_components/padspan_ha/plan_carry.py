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

What moves, and where to (the owner, 2026-12-27; review 2026-12-22 section 7; review of 0.38.382): one rule for
every kind. Receivers, calibration points, lights and sensors (motion sensors among them), signal walls, fixed beacons,
sub-zones and Live Aboard's furniture each have a FRAME at each change: the room they stand in just before it, and in
no room the plan whose picture they were given on (frame_of). A room's change is one of two kinds (room_change):
  its plan moved   the plan rescaled, moved or turned, its picture with it: the room traced on it and everything given
                   on the plan go to the same spot on the picture (the picture is the truth);
  its walls moved  against its picture (a room edited in Layout: rooms_adjust; a scan's outline taken): what stands in
                   it keeps, on x and y, its distance to its nearest walls (place_in_room), so it stays inside.
A thing in no room follows the plan it was given on. Nothing else moves.
"""
from __future__ import annotations

import copy
import logging
import math
from types import SimpleNamespace
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from .calibration_store import is_owner_point
from .const import (CALIBRATION_STORE_KEY, DATA_CALIBRATION, DATA_FABRIC, DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY,
                    HOUSE3D_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY, SUBZONES_STORE_KEY)
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

KINDS: tuple[str, ...] = ("rooms", "receivers", "points", "devices", "walls", "beacons", "zones", "furniture")
# Live Aboard's drawn doors and windows: part of a room's walls, not a thing standing in a room, so they go as the walls
# go (the plan's own move), only on a room scan's correction (moves_between `more`); the room editor's Save takes them
# with the walls itself (maps.js _carryOpenings).
MORE_KINDS: tuple[str, ...] = ("openings",)
THINGS: tuple[str, ...] = tuple(k for k in KINDS if k != "rooms")      # what has a frame (frame_of)
ONE_SPOT: tuple[str, ...] = ("receivers", "points", "devices")         # their moves are one [x, y]; the others' a list of them
NEAR_ROOM_M = 0.5            # a thing belongs to a room it is in, or else to the room whose edge is this near (a wall drawn along it)
MOVED_KEY = "plans_moved_from"
FRAMES_KEY = "placed_frames"  # ModelStore's record of each thing's frame (frame_of): {kind: {key: {room, map_id, at}}}
MIN_SHIFT_M = 0.05           # a thing that would move less than this is where it belongs
SAME_M = 0.002               # a thing stands where it was seen when within this (the stores keep places to the millimetre)
CIRCLE_SIDES = 32            # a round room read as this many walls (room_polygon); before and after alike, so each pairs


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


# ── Where a thing goes when its room changes (the owner, 2026-12-27) ──────────────────────────────────────────────────
# "When a plan's room is adjusted, items in that room generally should be placed in x and y to the closest wall, on
# those two planes, the same distance as before the resize/shift. Better than have it maybe now sit outside the room."

def room_polygon(g: Any) -> list[list[float]] | None:
    """A room's walls as a polygon: its points_m, or a round room as CIRCLE_SIDES walls. None when it has neither."""
    if not isinstance(g, dict):
        return None
    try:
        if g.get("type") == "circle":
            cx, cy, r = float(g["cx_m"]), float(g["cy_m"]), float(g["r_m"])
            if not (r > 0 and math.isfinite(cx) and math.isfinite(cy) and math.isfinite(r)):
                return None
            return [[cx + r * math.cos(2 * math.pi * i / CIRCLE_SIDES), cy + r * math.sin(2 * math.pi * i / CIRCLE_SIDES)] for i in range(CIRCLE_SIDES)]
        P = [[float(p[0]), float(p[1])] for p in g.get("points_m") or []]
    except (TypeError, ValueError, KeyError, IndexError):
        return None
    return P if len(P) >= 3 and all(math.isfinite(v) for p in P for v in p) else None


def _area(P: list) -> float:
    return sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(len(P))) / 2


def _within(x: float, y: float, P: list) -> bool:
    """In the room or on its wall (to the millimetre the stores keep)."""
    return _inside(x, y, P) or _edge_dist(x, y, P) <= SAME_M / 2


def _turn(was: list, now: list) -> float:
    """How far the room turned: the median of how far each wall turned (so a stretch, which turns only its slanted
    walls, is no turn). 0 when the walls can't be paired (a different number of corners)."""
    if len(was) != len(now):
        return 0.0
    turns = []
    for i in range(len(was)):
        a0, a1, b0, b1 = was[i], was[(i + 1) % len(was)], now[i], now[(i + 1) % len(now)]
        if math.dist(a0, a1) > 1e-6 and math.dist(b0, b1) > 1e-6:
            d = math.atan2(b1[1] - b0[1], b1[0] - b0[0]) - math.atan2(a1[1] - a0[1], a1[0] - a0[0])
            turns.append(math.atan2(math.sin(d), math.cos(d)))
    turns.sort()
    return turns[len(turns) // 2] if turns else 0.0


def _paired(was: list, now: list) -> list:
    """`now`'s corners in the order that pairs each with `was`'s: as they are when the room's own corners were moved (the
    room editor, a plan's move: the same list), and for an outline that came from elsewhere (a scan's) the turn of the
    list, either way round, whose corners lie nearest `was`'s once both rooms' middles are put together. Ties keep the
    order as it is. So a room turned by 45 degrees or more reads as the nearer pairing, never as a turn: a quarter turn
    of a rectangle can't be told from its outline listed from the next corner."""
    n = len(now)
    ca = [sum(p[0] for p in was) / n, sum(p[1] for p in was) / n]
    cb = [sum(p[0] for p in now) / n, sum(p[1] for p in now) / n]
    best, out = math.inf, now
    for seq in (now, now[::-1]):
        for s in range(n):
            cand = seq[s:] + seq[:s]
            d = sum((a[0] - ca[0] - b[0] + cb[0]) ** 2 + (a[1] - ca[1] - b[1] + cb[1]) ** 2 for a, b in zip(was, cand))
            if d < best - 1e-9:
                best, out = d, cand
    return out


def _rot(p: list, c: list, a: float) -> list[float]:
    s, k = math.sin(a), math.cos(a)
    return [c[0] + (p[0] - c[0]) * k - (p[1] - c[1]) * s, c[1] + (p[0] - c[0]) * s + (p[1] - c[1]) * k]


def _across(P: list, p: list, k: int) -> tuple[tuple | None, tuple | None]:
    """The walls a line through p along axis k (0: x, 1: y) meets first going down that axis and going up it: each
    (wall index i, from corner i to i+1; where along the wall, 0 to 1; its coordinate on axis k), or None."""
    o = 1 - k
    lo = hi = None
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        if (a[o] > p[o]) != (b[o] > p[o]):
            t = (p[o] - a[o]) / (b[o] - a[o])
            c = a[k] + t * (b[k] - a[k])
            if c <= p[k] and (lo is None or c > lo[2]):
                lo = (i, t, c)
            elif c > p[k] and (hi is None or c < hi[2]):
                hi = (i, t, c)
    return lo, hi


def _wall_at(P: list, w: tuple, k: int, other: float | None) -> float:
    """Wall w's coordinate on axis k in room P (the same wall, by its index): where it meets the line at `other` on the
    other axis when it spans it, else at the same place along the wall as before."""
    a, b = P[w[0]], P[(w[0] + 1) % len(P)]
    o, t = 1 - k, w[1]
    if other is not None and b[o] != a[o]:
        t = min(1.0, max(0.0, (other - a[o]) / (b[o] - a[o])))
    return a[k] + t * (b[k] - a[k])


def _keep(v: float, lo: float | None, hi: float | None, lo2: float | None, hi2: float | None, share: bool = False) -> float | None:
    """One axis of the owner's rule: v stood between walls at lo and hi (either None: none that side), now at lo2 and hi2.
    It keeps its distance to the nearer of the two. Decided here, once:
      - exactly between them (to the millimetre), or the kept distance would take it past the middle of the room as it is
        now (the room shrank to under twice that distance), or `share`: it keeps its share of the way from one wall to
        the other instead (a quarter of the way across stays a quarter of the way across). It never crosses the middle,
        so a thing nearer the left wall stays in the left half, and never the opposite wall;
      - walls that now cross (a room turned inside out): half way between them;
      - one wall only (a thing on or beside the room's edge): its distance to that wall."""
    if lo is not None and hi is not None and lo2 is not None and hi2 is not None:
        d_lo, d_hi, span = v - lo, hi - v, hi2 - lo2
        if span <= 0:
            return (lo2 + hi2) / 2
        if share or abs(d_lo - d_hi) < SAME_M / 2 or min(d_lo, d_hi) > span / 2:
            return lo2 + span * (d_lo / (d_lo + d_hi) if d_lo + d_hi > 0 else 0.5)
        return lo2 + d_lo if d_lo < d_hi else hi2 - d_hi
    if lo is not None and lo2 is not None:
        return lo2 + (v - lo)
    if hi is not None and hi2 is not None:
        return hi2 - (hi - v)
    return None


def _nearest_inside(q: list, P: list) -> list[float]:
    """The point of room P nearest q, a hair inside its wall."""
    best = None
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if not L2 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
        s = [a[0] + t * dx, a[1] + t * dy]
        if best is None or math.dist(q, s) < best[0]:
            best = (math.dist(q, s), s, dx, dy, math.sqrt(L2))
    _d, s, dx, dy, L = best
    side = 1.0 if _area(P) > 0 else -1.0                    # the inside is on the left of a wall going round anticlockwise
    n = [-dy / L * side, dx / L * side] if L else [0.0, 0.0]
    inner = [s[0] + n[0] * SAME_M, s[1] + n[1] * SAME_M]
    return inner if _inside(inner[0], inner[1], P) else s


def place_in_room(was: list, now: list, pts: list, *, same_corners: bool = True) -> list[list[float]]:
    """Where each point of a thing in a room goes when the room's walls go from `was` to `now` (polygons, room_polygon):
    on each of the room's two axes it keeps its distance to the wall nearest it on that axis (_keep, which decides the
    room shrinking past it and a point exactly between two walls). The nearest wall on x is the one a line along x from
    the point meets first going left or going right, whichever is nearer; the same along y. After the change that wall
    is found by WHICH wall it is: the walls paired by the room's corners, in their order when the room's own corners
    were moved (`same_corners`: a room edited in Layout), or for an outline from elsewhere (a scan's) the order that
    fits (_paired); never by looking for the wall nearest the thing again.
      - The room turned (every wall alike, _turn): the rule is kept in the room's own axes, so a turn and a shift carry
        the thing round with the room.
      - A wall added, removed or split (the number of corners changed): the walls can't be paired, so the room's extent
        on each axis stands for its walls on that axis.
      - A point with no wall across it on an axis (beside the room, not in it): the room's extent on that axis.
      - What was in the room (or on its wall) is in it after: a point the rule puts outside (an L-shaped room's arm
        shrinking past it) keeps its share of the way between the same walls instead, and if even that is outside, goes
        to the nearest spot inside.
    Each point is worked on alone: a signal wall's ends, a sub-zone's corners. Rounded to the millimetre."""
    A = [[float(p[0]), float(p[1])] for p in was]
    B0 = [[float(p[0]), float(p[1])] for p in now]
    paired = len(A) == len(B0)
    B0 = _paired(A, B0) if paired and not same_corners else B0
    turn = _turn(A, B0)
    c = [sum(p[0] for p in B0) / len(B0), sum(p[1] for p in B0) / len(B0)]
    B = [_rot(p, c, -turn) for p in B0] if turn else B0
    box = lambda P, k: (min(p[k] for p in P), max(p[k] for p in P))  # noqa: E731
    out = []
    for p in pts:
        p = [float(p[0]), float(p[1])]

        def walls(share: bool) -> list[float]:
            ws = [_across(A, p, k) if paired else (None, None) for k in (0, 1)]
            q = [p[0], p[1]]
            for _pass in (0, 1):                                    # the walls where they meet the thing's new line
                nq = list(q)
                for k in (0, 1):
                    lo, hi = ws[k]
                    other = q[1 - k] if _pass else None
                    v = _keep(p[k], lo and lo[2], hi and hi[2], lo and _wall_at(B, lo, k, other), hi and _wall_at(B, hi, k, other), share) \
                        if lo or hi else None
                    if v is None:
                        (a0, a1), (b0, b1) = box(A, k), box(B, k)
                        v = _keep(p[k], a0, a1, b0, b1, share)
                    nq[k] = v
                q = nq
            return q
        q = walls(False)
        if _within(p[0], p[1], A) and not _within(q[0], q[1], B):
            q = walls(True)
            if not _within(q[0], q[1], B):
                q = _nearest_inside(q, B)
        q = _rot(q, c, turn) if turn else q
        out.append([round(q[0], 3), round(q[1], 3)])
    return out


def _room_of(x: float, y: float, rooms: dict[str, list]) -> str | None:
    """The room a spot belongs to: the smallest that holds it (a closet within a bedroom is the closet), else the room
    whose wall is nearest when within NEAR_ROOM_M (a signal wall drawn along it, a receiver on its outside wall); None."""
    holds = [n for n, P in rooms.items() if _inside(x, y, P)]
    if holds:
        return min(holds, key=lambda n: (abs(_area(rooms[n])), n))
    near = min(((_edge_dist(x, y, P), n) for n, P in rooms.items()), default=(math.inf, None))
    return near[1] if near[0] <= NEAR_ROOM_M else None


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
        mdl.carry_more = lambda: _more_stood(hass)


def _more_stood(hass: HomeAssistant) -> dict[str, Any]:
    """Where the sub-zones, calibration points and Live Aboard's furniture stand now, for carry-along's note."""
    cal = _stores(hass)[2]
    h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
    xy = lambda v: [round(float(v["x_m"]), 3), round(float(v["y_m"]), 3)]  # noqa: E731
    ok = lambda v: isinstance(v, dict) and v.get("x_m") is not None and v.get("y_m") is not None  # noqa: E731
    return {"zones": {z: _zone_points(v) for z, v in _zones(hass).items() if _zone_points(v)},
            "points": {str(p["id"]): xy(p) for p in ((getattr(cal, "data", None) or {}).get("points") or []) if ok(p) and p.get("id")},
            "furniture": {str(k): xy(v) for k, v in ((h3.get("pieces") or {}).items() if isinstance(h3.get("pieces"), dict) else []) if ok(v)}}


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
    # where the person wants it (the note's `stood`, for every kind: review 2026-12-22 B1, a calibration point offered
    # a second move after a scan's correction had moved it; a note from before then has no points in it, so none).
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
        dom[DATA_MODEL] = SimpleNamespace(data={"map_transforms": moves, FRAMES_KEY: copy.deepcopy(mdl.data.get(FRAMES_KEY) or {})}, map_transform=moves.get,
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


def frame_of(pts: list, rooms: dict[str, list], *, record: Any = None, recorded_map: str | None = None,
             reach: Any = None) -> dict[str, Any]:
    """A thing's frame at a change: {room, map_id}, the room it stands in just before the change and, in no room, the
    plan whose picture it was given on.
      - The room is decided every time from where the thing stands (its middle, for a wall or a sub-zone) against the
        rooms as they are just before the change (_room_of): a room drawn round a thing later takes it in, and a room
        drawn inside another (a closet in a bedroom) takes what stands in it (review of 0.38.382, B2: a label kept once
        left a thing outside a room drawn round it and then narrowed).
      - In no room: the plan a record kept for it says (FRAMES_KEY), while it still stands where the record saw it
        (within SAME_M), as that can't be seen from its place once another plan of the floor reaches it too; else the
        one plan of its floor whose picture holds it (`reach`), none when several do or none.
      - A thing that carries its own record from when it was placed keeps that plan (`recorded_map`): a calibration
        point's map_id, "" for one recorded on no plan (the robovac's own map, a walk), whose place nothing here moves."""
    mx, my = sum(float(p[0]) for p in pts) / len(pts), sum(float(p[1]) for p in pts) / len(pts)
    room, mid = _room_of(mx, my, rooms), None
    if room is None:
        rec = record if isinstance(record, dict) else None
        try:
            at = rec.get("at") if rec else None
            kept = (isinstance(at, list) and len(at) == len(pts) and rec.get("map_id")
                    and all(math.dist((float(a[0]), float(a[1])), (float(b[0]), float(b[1]))) < SAME_M for a, b in zip(at, pts)))
        except (TypeError, ValueError, IndexError):
            kept = False
        if kept:
            mid = str(rec["map_id"])
        elif reach is not None:
            plans = reach(mx, my)
            mid = plans[0] if len(plans) == 1 else None
    if recorded_map is not None:
        mid = recorded_map
    return {"room": room, "map_id": mid}


def _things(hass: HomeAssistant, floor: str) -> list[tuple[str, str, list, str | None]]:
    """Every thing on the floor that has a frame: (kind, key, its points, the plan it carries from its placing or None)."""
    mdl, ms, cal, _fab = _stores(hass)
    on = lambda v: isinstance(v, dict) and str(v.get("floor_id") or DEFAULT_FLOOR_ID) == floor  # noqa: E731
    at = lambda v: on(v) and v.get("x_m") is not None and v.get("y_m") is not None  # noqa: E731
    xy = lambda v: [[float(v["x_m"]), float(v["y_m"])]]  # noqa: E731
    out: list[tuple[str, str, list, str | None]] = []
    try:
        out += [("receivers", str(k), xy(v), None) for k, v in (mdl.scanner_positions_m() or {}).items() if at(v)]
        for p in ((getattr(cal, "data", None) or {}).get("points") or []) if cal is not None else []:
            if not (isinstance(p, dict) and p.get("id") and p.get("x_m") is not None and p.get("y_m") is not None):
                continue
            mid = str(p.get("map_id") or "")
            fl = p.get("floor_id") or ((ms.get_map(mid) or {}).get("floor_id") if mid and ms is not None else None)
            if str(fl or DEFAULT_FLOOR_ID) == floor:
                out.append(("points", str(p["id"]), xy(p), mid))
        out += [("devices", str(k), xy(v), None) for k, v in (mdl.light_positions_m() or {}).items() if at(v)]
        out += [("walls", str(b["id"]), [[float(q[0]), float(q[1])] for q in b["points_m"]], None) for b in (mdl.rf_barriers_m() or [])
                if on(b) and b.get("id") and isinstance(b.get("points_m"), list) and len(b["points_m"]) >= 2]
        out += [("beacons", str(k), xy(v), None) for k, v in (mdl.beacon_positions_m() or {}).items() if at(v)]
        out += [("zones", str(z), _zone_points(v), None) for z, v in _zones(hass).items() if on(v) and _zone_points(v)]
        h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
        out += [("furniture", str(k), xy(pc), None) for k, pc in ((h3.get("pieces") or {}).items() if isinstance(h3.get("pieces"), dict) else [])
                if at(pc) and not pc.get("plan_ai_pending")]
    except (TypeError, ValueError, KeyError, IndexError):
        return out
    return out


def _floor_rooms(mdl: Any, floor: str) -> dict[str, list]:
    return {str(n): P for n, g in (mdl.room_geometry_m() or {}).items()
            if isinstance(g, dict) and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == floor and (P := room_polygon(g))}


def _reach(hass: HomeAssistant, floor: str, placements: dict[str, dict] | None = None) -> Any:
    """reach(x, y): the plans of the floor (not a scan) whose picture holds the spot, each where it stands (or where
    `placements` says, for a plan whose move is being worked out)."""
    from .model_store import ModelStore  # noqa: PLC0415
    mdl, ms = _stores(hass)[:2]
    plans = []
    for o in (ms.data.get("maps") or []) if ms is not None else []:
        if isinstance(o, dict) and o.get("id") and o.get("kind") != "scan" and str(o.get("floor_id") or DEFAULT_FLOOR_ID) == floor:
            t = (placements or {}).get(str(o["id"])) or mdl.map_transform(str(o["id"]))
            if fabric_truth.placement_is_readable(t):
                plans.append((str(o["id"]), SimpleNamespace(data={"map_transforms": {"o": t}})))

    def reach(x: float, y: float) -> list[str]:
        out = []
        for pid, ns in plans:
            f = ModelStore.metres_to_map_frac(ns, float(x), float(y), "o")
            if f is not None and -1e-9 <= f[0] <= 1 + 1e-9 and -1e-9 <= f[1] <= 1 + 1e-9:
                out.append(pid)
        return sorted(out)
    return reach


def room_change(was: list, *, moved: list | None = None, outline: list | None = None, same_corners: bool = True) -> dict[str, Any]:
    """Which change a room has, of the two kinds, decided here once (review of 0.38.382, B1):
      - its PLAN moved, scaled or turned, the picture with it (`moved`: the room's corners by the plan's move): the room
        and everything given on that plan in it go to the same spot on the picture, the picture being the truth;
      - its WALLS changed against its plan's picture (`outline`: a room edited in Layout, a scan's outline taken): what
        stands in it keeps, on x and y, its distance to its nearest walls (place_in_room, the owner's rule of
        2026-12-27), from the room as the plan's move left it to the new outline.
    Both in that order when a scan's correction moves the plan and gives the room the scan's outline. {was, picture:
    bool, walls: (from, to, same_corners) or None}."""
    base = moved if moved is not None else was
    return {"was": was, "picture": moved is not None, "walls": (base, outline, same_corners) if outline is not None else None}


def _follow(hass: HomeAssistant, floor: str, rooms: dict[str, list], changed: dict[str, dict], *, plan: str | None = None,
            to: Any = None, reach: Any = None, stood: dict | None = None, keep: dict | None = None,
            min_shift_m: float = MIN_SHIFT_M) -> tuple[dict[str, dict], dict[str, dict], float]:
    """Where each thing of the floor goes when the rooms in `changed` change (room_change: with their plan's picture,
    their walls against it, or both) and, on a plan's move, plan `plan` goes by `to` (a spot -> its new spot). One rule
    for every kind (frame_of, room_change): a thing whose room changed follows it as room_change says; a thing in no
    room given on the moving plan goes to the same spot on its picture; nothing else moves. On a plan's move a
    thing carrying another plan (a calibration point recorded on another) is not that plan's. `rooms`: the floor's
    rooms as they stood, its frames are decided against. `stood`: carry-along's note, and then only what it saw
    standing there, as it stood (review 2026-12-22 B1: a calibration point too). `keep`: {kind: [keys]} the owner
    placed by hand in the same press. Returns ({kind: {key: new points}}, {kind: {key: frame with `at`}}, shift)."""
    mdl = _stores(hass)[0]
    records = mdl.data.get(FRAMES_KEY) if isinstance(getattr(mdl, "data", None), dict) else None
    records = records if isinstance(records, dict) else {}
    moves: dict[str, dict] = {k: {} for k in THINGS}
    frames: dict[str, dict] = {k: {} for k in THINGS}
    shift = 0.0
    for kind, key, pts, carried in _things(hass, floor):
        if key in ((keep or {}).get(kind) or ()):
            continue
        if stood is not None:
            s = (stood.get(kind) or {}).get(key)
            s = [s] if kind in ("receivers", "devices", "beacons", "points", "furniture") else s
            try:
                if not (isinstance(s, list) and len(s) == len(pts) and all(math.dist((float(a[0]), float(a[1])), b) < SAME_M for a, b in zip(s, pts))):
                    continue
            except (TypeError, ValueError, IndexError):
                continue
        rec = (records.get(kind) or {}).get(key) if isinstance(records.get(kind), dict) else None
        f = frame_of(pts, rooms, record=rec, recorded_map=carried, reach=reach)
        frames[kind][key] = {**f, "at": [[round(p[0], 3), round(p[1], 3)] for p in pts]}
        room, mid = f["room"], f["map_id"]
        if mid == "":                                   # given on no plan (the robovac's own map, a walk): it stays
            continue
        if room is not None and room in changed and (plan is None or mid in (None, plan)):
            ch, new = changed[room], pts
            if ch["picture"]:
                new = [to(p[0], p[1]) for p in pts]
                if any(n is None for n in new):
                    continue
            if ch["walls"] is not None:
                new = place_in_room(ch["walls"][0], ch["walls"][1], new, same_corners=ch["walls"][2])
        elif room is None and plan is not None and mid == plan and to is not None:
            new = [to(p[0], p[1]) for p in pts]
            if any(n is None for n in new):
                continue
        else:
            continue
        d = max(math.dist(p, n) for p, n in zip(pts, new))
        if d >= min_shift_m:
            moves[kind][key] = new[0] if kind in ONE_SPOT else new
            shift = max(shift, d)
    return moves, frames, shift


def _count_hand(cal: Any, out: dict[str, Any]) -> None:
    """How many of the points that would move the owner placed by hand (the list says it beside the count)."""
    for p in ((getattr(cal, "data", None) or {}).get("points") or []) if cal is not None else []:
        if isinstance(p, dict) and str(p.get("id")) in out["points"]:
            out["points_hand"] += 1 if is_owner_point(p.get("label")) else 0


def moves_between(hass: HomeAssistant, map_id: str, was: dict, now: dict, *, note: dict | None = None, more: bool = False,
                  min_shift_m: float = MIN_SHIFT_M, rooms_to: dict[str, list] | None = None) -> dict[str, Any] | None:
    """What is placed on this plan and where each would go when its placement goes from `was` to `now` (carry_plan's
    answer, which see): the rooms traced on it, and everything given on it, to the same spot on the picture (_follow,
    room_change). `note`: carry-along's note, and then only what it saw standing there; None: everything as it is now.
    A room scan's correction (scan_correct.py) asks for more: `rooms_to`, rooms given an outline of their own ({name:
    points}: the scan's), whose walls so change against the picture: what stands in them keeps its distance to their
    nearest walls (room_change); `more`, also Live Aboard's drawn doors and windows
    on the walls of the rooms that move (kind "openings"). None when nothing would move `min_shift_m` or more.
    `frames` in the answer: every thing's frame as decided, for write_moves to keep."""
    from .model_store import ModelStore  # noqa: PLC0415
    mdl, ms, cal, _fab = _stores(hass)
    m = ms.get_map(map_id) if ms is not None else None
    if mdl is None or not m or not fabric_truth.placement_is_readable(was) or not fabric_truth.placement_is_readable(now):
        return None
    stood = note.get("stood") if isinstance(note, dict) else None
    if note is not None and not isinstance(stood, dict):
        return None
    # A spot in the house, read as its place on the picture where the plan WAS, then put where the plan IS. The inverse
    # is ModelStore's own (one arithmetic for a placement and its inverse), asked of the old record.
    old = SimpleNamespace(data={"map_transforms": {"was": was}})

    def to(x: Any, y: Any) -> list[float] | None:
        try:
            f = ModelStore.metres_to_map_frac(old, float(x), float(y), "was")
        except (TypeError, ValueError):
            return None
        if f is None:
            return None
        nx, ny = fabric_truth.placement_metres(now, f[0], f[1])
        return [round(nx, 3), round(ny, 3)] if math.isfinite(nx) and math.isfinite(ny) else None

    floor = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
    shift = 0.0
    out: dict[str, Any] = {"map_id": map_id, "name": str(m.get("name") or ""), "floor_id": floor, "at": (note or {}).get("at"),
                           **{k: {} for k in KINDS}, "points_hand": 0, **({k: {} for k in MORE_KINDS} if more else {})}
    rooms = _floor_rooms(mdl, floor)
    # The rooms as they stood when the plan was moved (the note's), which frames are decided against.
    then = {n: (P if (P := room_polygon({"points_m": (stood.get("rooms") or {}).get(n)})) else rooms[n]) for n in rooms} if stood else dict(rooms)
    changed: dict[str, dict] = {}
    traced = note["traced"] if isinstance((note or {}).get("traced"), list) else None       # the rooms on it when it was moved
    geo = mdl.room_geometry_m() or {}
    for name in (m.get("room_bounds") or {}):
        if (traced is not None and name not in traced) or name not in rooms or not isinstance((geo.get(name) or {}).get("points_m"), list):
            continue
        pts = rooms[name]
        if stood is not None and room_polygon({"points_m": (stood.get("rooms") or {}).get(name)}) is None:
            continue
        if len(then[name]) != len(pts) or not all(math.dist(a, b) < SAME_M for a, b in zip(then[name], pts)):
            continue
        new = [to(p[0], p[1]) for p in pts]
        if any(n is None for n in new):
            continue
        changed[name] = room_change(pts, moved=new)
        d = max(math.dist(p, n) for p, n in zip(pts, new))
        if d >= min_shift_m:
            out["rooms"][name] = new
            shift = max(shift, d)
    for name, new in (rooms_to or {}).items():
        if name not in rooms:
            continue
        new = [[float(p[0]), float(p[1])] for p in new]
        was_pts = rooms[name]
        # How far the outline changes: the furthest corner of either from the other's edges (whatever their order).
        d = max([_edge_dist(x, y, was_pts) for x, y in new] + [_edge_dist(x, y, new) for x, y in was_pts])
        # Its walls take the scan's outline, from where the plan's move left them (room_change, both steps in order).
        moved = [to(p[0], p[1]) for p in was_pts] if name in changed else None          # a room traced on the plan
        changed[name] = room_change(was_pts, moved=moved, outline=new, same_corners=False)
        if d >= min_shift_m:
            out["rooms"][name] = new
            shift = max(shift, d)
        else:                                       # the room already has that outline: it stays as it is
            out["rooms"].pop(name, None)
    reach = _reach(hass, floor, {map_id: was})
    moves, frames, d = _follow(hass, floor, then, changed, plan=map_id, to=to, reach=reach, stood=stood, min_shift_m=min_shift_m)
    shift = max(shift, d)
    for k, v in moves.items():
        out[k] = v
    _count_hand(cal, out)
    # A receiver pinned on this plan that stays: given in a room or on a plan of its own (carry_apply counts a move that
    # held one back, for the usage report).
    pinned = note["receivers"] if isinstance((note or {}).get("receivers"), list) else [r.get("source") for r in m.get("receivers") or [] if isinstance(r, dict)]
    held = sum(1 for s in pinned if s in frames["receivers"] and s not in out["receivers"]
               and frames["receivers"][s]["room"] not in changed and not (frames["receivers"][s]["room"] is None and frames["receivers"][s]["map_id"] == map_id))
    if held:
        out["receivers_held"] = held
    if more and changed:
        # Drawn doors and windows: part of the walls of a room that moves, so they go as its walls go (the plan's move).
        from .house3d_store import OPENING_ID  # noqa: PLC0415
        h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
        on_wall = lambda x, y: any(_inside(float(x), float(y), R["was"]) or _edge_dist(float(x), float(y), R["was"]) <= NEAR_ROOM_M for R in changed.values())  # noqa: E731
        for oid, o in (h3.get("openings") or {}).items() if isinstance(h3.get("openings"), dict) else []:
            ends = [o.get("a_m"), o.get("b_m")] if isinstance(o, dict) and OPENING_ID.fullmatch(str(oid)) else []
            if isinstance(o, dict) and str(o.get("floor_id") or DEFAULT_FLOOR_ID) == floor and ends and all(isinstance(e, list) and len(e) >= 2 for e in ends) \
                    and all(on_wall(e[0], e[1]) for e in ends):
                new = [to(e[0], e[1]) for e in ends]
                if all(n is not None for n in new) and (dd := max(math.dist((float(e[0]), float(e[1])), n) for e, n in zip(ends, new))) >= min_shift_m:
                    out["openings"][str(oid)] = new
                    shift = max(shift, dd)
    if not any(out.get(k) for k in (*KINDS, *MORE_KINDS)):
        return None
    out["frames"] = frames
    out["shift_m"] = round(shift, 2)
    return out


def rooms_change(hass: HomeAssistant, floor: str, rooms: dict[str, Any], keep: dict | None = None) -> dict[str, Any]:
    """The owner adjusts rooms in Mapping (rooms_adjust): what moves with them, in write_moves' shape. `rooms`: {name:
    its new shape (a geometry: poly or circle)}; `keep`: {kind: [keys]} placed by hand in the same press. Each thing in
    a changed room follows it (_follow); nothing in another room, on another floor, the robovac's map or a reading."""
    mdl = _stores(hass)[0]
    floor = str(floor or DEFAULT_FLOOR_ID)
    out: dict[str, Any] = {"map_id": "", "name": "", "floor_id": floor, "at": None, **{k: {} for k in KINDS}, "points_hand": 0, "shift_m": 0.0}
    if mdl is None:
        return out
    now_rooms = _floor_rooms(mdl, floor)
    changed = {}
    for name, g in (rooms or {}).items():
        new, was = room_polygon(g), now_rooms.get(str(name))
        if new is not None and was is not None:
            changed[str(name)] = room_change(was, outline=new)          # its walls changed against its picture
    moves, frames, shift = _follow(hass, floor, now_rooms, changed, reach=_reach(hass, floor), keep=keep)
    out.update(moves)
    _count_hand(_stores(hass)[2], out)
    out["frames"] = frames
    out["shift_m"] = round(shift, 2)
    return out


def _summary(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan's carry as the panel lists it: counts and names, never a coordinate it has no use for."""
    return {"map_id": plan["map_id"], "name": plan["name"], "floor_id": plan["floor_id"], "at": plan["at"], "shift_m": plan["shift_m"],
            "rooms": sorted(plan["rooms"]), "points_hand": plan["points_hand"], **{k: len(plan.get(k) or {}) for k in THINGS}}


async def _forget(hass: HomeAssistant, map_ids: list[str]) -> None:
    mdl = _stores(hass)[0]
    moved = mdl.data.get(MOVED_KEY) if mdl is not None else None
    if isinstance(moved, dict) and any(moved.pop(i, None) is not None for i in list(map_ids)):
        await mdl.store.async_save(mdl.data)


async def _renote(hass: HomeAssistant, map_id: str, note: Any) -> None:
    """Carry-along's note put back: a move refused before its first write is still to be answered."""
    mdl = _stores(hass)[0]
    if mdl is not None and isinstance(note, dict):
        moved = mdl.data.get(MOVED_KEY)
        if not isinstance(moved, dict):
            moved = mdl.data[MOVED_KEY] = {}
        moved[map_id] = note
        await mdl.store.async_save(mdl.data)


async def _remember(hass: HomeAssistant, frames: Any, written: dict[str, dict]) -> None:
    """Keep each thing's frame as decided (frame_of), with where it stands now: its new place where one was written."""
    mdl = _stores(hass)[0]
    if mdl is None or not isinstance(frames, dict) or not isinstance(getattr(mdl, "data", None), dict):
        return
    kept = mdl.data.get(FRAMES_KEY)
    if not isinstance(kept, dict):
        kept = mdl.data[FRAMES_KEY] = {}
    for kind, fs in frames.items():
        if kind in THINGS and isinstance(fs, dict) and fs:
            mine = kept.setdefault(kind, {})
            for key, f in fs.items():
                mine[key] = {"room": f.get("room"), "map_id": f.get("map_id"), "at": (written.get(kind) or {}).get(key) or f.get("at")}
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
    from .calibration_store import PointsChangeRefused  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    plan = carry_plan(hass, map_id)
    kinds = [k for k in KINDS if k in (kinds or [])]
    if plan is None:
        return {"ok": False, "code": "nothing", "message": "Nothing placed on this plan would move now."}
    if not kinds:
        return {"ok": False, "code": "none_chosen", "message": "Tick what should move with the plan."}
    backup_id = await _auto_backup(hass, "Before moving what was placed on '" + (plan["name"] or "a plan") + "' with it",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        return {"ok": False, "code": "backup_failed",
                "message": "The safety backup couldn't be made, so nothing was moved. Check Home Assistant's storage and try again."}
    # Answered, before the first write: a move cut short (a write that fails, a restart) is never made a second time
    # from the same note. The backup just taken holds everything as it was.
    note = copy.deepcopy((_stores(hass)[0].data.get(MOVED_KEY) or {}).get(map_id))
    await _forget(hass, [map_id])
    try:
        moved = {k: n for k, n in (await write_moves(hass, plan, kinds)).items() if k in KINDS}
    except PointsChangeRefused:                     # calibration's own backup, before the first write: nothing moved
        await _renote(hass, map_id, note)
        return {"ok": False, "code": "backup_failed",
                "message": "The safety backup couldn't be made, so nothing was moved. Check Home Assistant's storage and try again."}
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("plan_carry:carry_apply")
        pass
    # The usage report: a move made while a receiver pinned on the plan was held back (given in a room or on a plan of
    # its own: moves_between), once a move. A count, no more.
    if plan.get("receivers_held"):
        try:
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, "plan_carry:held_back_receivers")
        except Exception:  # noqa: BLE001 — the report never stops a move
            _quiet_error("plan_carry:held_back")
    return {"ok": True, "moved": moved, "backup_id": backup_id}


async def write_moves(hass: HomeAssistant, plan: dict[str, Any], kinds: list[str], by: str = "plan_carry") -> dict[str, int]:
    """Write the kinds asked for of a plan's moves (moves_between, rooms_change), each through its own store's writer:
    {kind: n}. The caller takes the backup of the other stores first (carry_apply, rooms_adjust, scan_correct.apply,
    floor_stack.move_floor). Calibration points first, by the store's one way (async_change_points: its own backup,
    the change and its Undo; PointsChangeRefused before anything at all is written). Then each thing's frame is kept."""
    mdl, _ms, cal, fab = _stores(hass)
    moved = dict.fromkeys((*KINDS, *MORE_KINDS), 0)
    floor = plan["floor_id"]
    written: dict[str, dict] = {}
    if "points" in kinds and cal is not None and plan.get("points"):
        what = ("the plan '" + plan["name"] + "'") if plan.get("map_id") else ("their rooms on " + str(floor))
        res = await cal.async_change_points("Calibration points moved with " + what, by=by,
                                            moves={pid: (x, y) for pid, (x, y) in plan["points"].items()})
        moved["points"] = int(res.get("moved") or 0)
        plan["points_change"] = res.get("change_id")         # its Undo (calibration_change_undo), for the press to offer
        written["points"] = {pid: [[x, y]] for pid, (x, y) in plan["points"].items()}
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
    if any(plan.get(k) for k in ("furniture", "openings") if k in kinds):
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
                    written["furniture"] = {k: [[v["x_m"], v["y_m"]]] for k, v in (changes.get("pieces") or {}).items()}
    for kind in ("receivers", "devices", "walls", "beacons", "zones"):
        if kind in kinds:
            written[kind] = {k: v for k, v in (plan.get(kind) or {}).items()}
    for kind in ("receivers", "devices"):
        written[kind] = {k: [v] for k, v in (written.get(kind) or {}).items()}
    await _remember(hass, plan.get("frames"), written)
    return moved


async def rooms_adjust(hass: HomeAssistant, floor: str, rooms: dict[str, Any], keep: dict | None = None, dry_run: bool = False) -> dict[str, Any]:
    """The owner's Save of rooms adjusted in Mapping: each room's new shape written, and everything standing in it moved
    with it (rooms_change: on x and y the same distance to its nearest walls as before). `dry_run`: only what would move,
    for the panel to say before the press (counts, and how many of them are calibration points). Else a backup of the
    stores the things are in first when anything but the rooms moves (refused without one), calibration points by the
    store's own way (their backup and Undo). {ok, rooms, moved: {kind: n}, backup_id, points_change: the points' change
    whose Undo the panel offers (calibration_change_undo), or None} or {ok: False, code, message}."""
    from .calibration_store import PointsChangeRefused  # noqa: PLC0415
    from .fabric_store import _norm_geometry  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    floor = str(floor or DEFAULT_FLOOR_ID)
    shapes = {str(n).strip(): _norm_geometry(g) for n, g in (rooms or {}).items() if str(n).strip()}
    if not shapes or any(g is None for g in shapes.values()):
        return {"ok": False, "code": "invalid", "message": "Pick a room and give its shape."}
    plan = rooms_change(hass, floor, shapes, keep)
    counts = {k: len(plan.get(k) or {}) for k in THINGS}
    if dry_run:
        return {"ok": True, "moves": counts, "points_hand": plan["points_hand"], "shift_m": plan["shift_m"]}
    fab = _stores(hass)[3]
    if fab is None:
        return {"ok": False, "code": "no_fabric", "message": "PadSpan is still starting. Try again in a moment."}
    backup_id = None
    if any(n for k, n in counts.items() if k != "points"):
        backup_id = await _auto_backup(hass, "Before moving what stands in " + ", ".join("'" + n + "'" for n in shapes) + " with it",
                                       [MODEL_STORE_KEY, FABRIC_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
        if not backup_id:
            return {"ok": False, "code": "backup_failed",
                    "message": "The safety backup couldn't be made, so nothing was saved. Check Home Assistant's storage and try again."}
    try:
        moved = await write_moves(hass, plan, list(THINGS), by="rooms_adjust")
    except PointsChangeRefused:
        return {"ok": False, "code": "backup_failed",
                "message": "The safety backup couldn't be made, so nothing was saved. Check Home Assistant's storage and try again."}
    saved = []
    for name, g in shapes.items():
        res = await fab.async_correct_room(floor, name, g)
        if res.get("ok"):
            saved.append(name)
    return {"ok": True, "rooms": saved, "moved": {k: moved.get(k, 0) for k in THINGS}, "backup_id": backup_id,
            "points_change": plan.get("points_change")}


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


@websocket_api.websocket_command({"type": "padspan_ha/rooms_adjust", vol.Required("floor_id"): str, vol.Required("rooms"): dict,
                                  vol.Optional("keep"): {vol.In(THINGS): [str]}, vol.Optional("dry_run", default=False): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_rooms_adjust(hass: HomeAssistant, connection, msg) -> None:
    """Save rooms adjusted in Mapping, and move what stands in each with it (rooms_adjust); `dry_run`: say what would."""
    connection.send_result(msg["id"], await rooms_adjust(hass, msg["floor_id"], msg["rooms"], msg.get("keep"), msg.get("dry_run", False)))


WS_COMMANDS = (ws_plan_carry_list, ws_plan_carry_apply, ws_plan_carry_dismiss, ws_rooms_adjust)
