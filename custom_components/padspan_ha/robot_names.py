# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""A robot's own rooms matched to PadSpan's by the floor they share (the owner, 2026-11-29: "Make sure the add on is
able to name rooms in the robovac memory … from existing mapping"; robot_driver_plan §15 step 4).

Pure: no Home Assistant, no I/O. The driver hands in each of the robot's rooms as points on its floor, in the link's
units (robot_dreame.DreameDriver.name_plan: its "Map data" camera's room pixels, else its live map's floor shared out
by the rooms' boxes), and PadSpan's rooms of the linked floor in world metres. Each robot room gets one of four
answers, by the floor it shares with each PadSpan room (not by its centre alone):

    one       it lies in one PadSpan room: that room's name.
    split     it covers two or more of them (the robot made one room of a kitchen and a pantry): split it along
              PadSpan's wall between the two largest parts (wall_between), then name each part. No wall found between
              them: named after the larger part, and said.
    several   it and other robot rooms lie in the same PadSpan room: named "Kitchen", "Kitchen 2" by size (the card's
              pre-selected choice: rooms are kept separate), or merged into one where they touch, the owner's choice.
    none      it lies in none of them (a deck PadSpan has no room for): it keeps its own name.
"""

from __future__ import annotations

import math
from typing import Any

from .robot_ha import _room_poly
from .subzones import _in_poly

PART_M2 = 0.5          # a PadSpan room's part of a robot room counts from this much floor...
PART_SHARE = 0.15      # ...and this share of the robot room,
ROOM_SHARE = 0.6       # or this share of the PadSpan room's own floor (a small pantry)
WALL_GAP_M = 0.5       # two rooms' edges this close and near parallel are the wall between them...
WALL_MIN_M = 0.4       # ...along this much of it at least
WALL_ANGLE_DEG = 10.0
WALL_REACH_M = 0.3     # a split line runs this far past the wall's ends, so it crosses the robot's room
MAX_POINTS = 30_000    # points a robot room is matched by at most
TOUCH_M = 0.25         # two robot rooms whose floor comes this close touch (the robot merges only rooms that do)


def _rooms(rooms: dict[str, dict]) -> list[tuple[str, list[tuple[float, float]], tuple[float, float, float, float]]]:
    out = []
    for name, g in (rooms or {}).items():
        try:
            poly = _room_poly(g) if isinstance(g, dict) else None
        except (KeyError, TypeError, ValueError):
            poly = None
        if poly:
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            out.append((str(name), poly, (min(xs), min(ys), max(xs), max(ys))))
    return out


def shares(points: list[tuple[float, float]], to_m: list[float], rooms: dict[str, dict],
           innermost: bool = False) -> tuple[dict[str, int], int]:
    """How many of a robot room's points (the link's units) lie in each PadSpan room (world metres, through to_m),
    and how many in all. A point inside two outlines is the first stored's; with innermost (positioning_innermost_room)
    the smallest's, by model_store.room_choice, so a closet drawn inside its bedroom gets its own floor."""
    from .model_store import room_areas, room_choice  # noqa: PLC0415 - the one rule
    a, b, c, d, e, f = (float(v) for v in to_m)
    geo = {name: {"points_m": poly, "box": box} for name, poly, box in _rooms(rooms)}
    areas = room_areas(geo)                      # once, not a point at a time
    pick = 1 if innermost else 0
    step = max(1, math.ceil(len(points) / MAX_POINTS))
    got: dict[str, int] = {}
    n = 0
    for x, y in points[::step]:
        n += 1
        name = room_choice(geo, a * x + b * y + c, d * x + e * y + f, "", _holds, areas)[pick]
        if name:
            got[name] = got.get(name, 0) + 1
    return got, n


def _holds(g: dict, x: float, y: float, _floor: str) -> bool:
    """shares' test of a point inside a room (its outline from _rooms, its box first)."""
    x0, y0, x1, y1 = g["box"]
    return x0 <= x <= x1 and y0 <= y <= y1 and _in_poly(x, y, g["points_m"])


def _cells(points: list[tuple[float, float]], to_m: list[float]) -> set[tuple[int, int]]:
    a, b, c, d, e, f = (float(v) for v in to_m)
    step = max(1, math.ceil(len(points) / MAX_POINTS))
    return {(math.floor((a * x + b * y + c) / TOUCH_M), math.floor((d * x + e * y + f) / TOUCH_M))
            for x, y in points[::step]}


def _touch(ca: set[tuple[int, int]], cb: set[tuple[int, int]]) -> bool:
    return any((i + di, j + dj) in cb for i, j in ca for di in (-1, 0, 1) for dj in (-1, 0, 1))


def _merge_order(ids: list[str], cells: dict[str, set[tuple[int, int]]]) -> list[str]:
    """The robot rooms in an order they can be merged in, two at a time, each touching what is merged so far (a robot
    merges only rooms that touch), from the first; [] when they do not all touch one another."""
    seen, todo = [ids[0]], [ids[0]]
    while todo:
        k = todo.pop()
        for o in ids:
            if o not in seen and _touch(cells[k], cells[o]):
                seen.append(o)
                todo.append(o)
    return seen if len(seen) == len(ids) else []


def wall_between(ga: dict, gb: dict) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """PadSpan's wall between two of its rooms, in world metres: the longest stretch along which an edge of one runs
    within WALL_GAP_M of an edge of the other, near parallel; the line down its middle, WALL_REACH_M past its ends.
    None when they share no wall (a room drawn apart from the other, or only touching at a corner)."""
    pa, pb = _room_poly(ga), _room_poly(gb)
    if not pa or not pb:
        return None
    best, best_len = None, WALL_MIN_M
    sin_max = math.sin(math.radians(WALL_ANGLE_DEG))
    for i in range(len(pa)):
        (ax, ay), (bx, by) = pa[i], pa[(i + 1) % len(pa)]
        ln = math.hypot(bx - ax, by - ay)
        if ln < WALL_MIN_M:
            continue
        ux, uy = (bx - ax) / ln, (by - ay) / ln
        for j in range(len(pb)):
            (cx, cy), (dx, dy) = pb[j], pb[(j + 1) % len(pb)]
            lm = math.hypot(dx - cx, dy - cy)
            if lm < WALL_MIN_M or abs(ux * (dy - cy) - uy * (dx - cx)) / lm > sin_max:
                continue
            # Across: each end of the other edge from this edge's line; along: where they overlap.
            sc, sd = ux * (cy - ay) - uy * (cx - ax), ux * (dy - ay) - uy * (dx - ax)
            if abs(sc) > WALL_GAP_M or abs(sd) > WALL_GAP_M:
                continue
            tc, td = ux * (cx - ax) + uy * (cy - ay), ux * (dx - ax) + uy * (dy - ay)
            t0, t1 = max(0.0, min(tc, td)), min(ln, max(tc, td))
            if t1 - t0 <= best_len:
                continue
            best_len, off = t1 - t0, (sc + sd) / 4          # half way across the gap
            t0, t1 = t0 - WALL_REACH_M, t1 + WALL_REACH_M
            best = ((ax + ux * t0 - uy * off, ay + uy * t0 + ux * off), (ax + ux * t1 - uy * off, ay + uy * t1 + ux * off))
    return best


def plan(segments: list[dict[str, Any]], to_m: list[float], rooms: dict[str, dict], cell_m2: float,
         innermost: bool = False) -> list[dict]:
    """Each robot room ({id, name, points}: its points in the link's units, each standing for cell_m2 of floor) with
    its answer: {segment_id, robot_name, room, case, rooms, group, wall, merge}. room: the name proposed ("" for none);
    rooms: the PadSpan rooms it covers, largest first; group: for "several", the robot rooms in that PadSpan room,
    largest first (its numbering); wall: for "split", whether PadSpan has a wall between the two largest parts; merge:
    for "several", whether the group's rooms touch, so the robot can merge them; merge_order: then the group in the
    order they are merged, each touching what is merged before it. innermost: shares'."""
    counted = [(s, *shares(s.get("points") or [], to_m, rooms, innermost)) for s in segments]
    area = {name: abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(p, p[1:] + p[:1]))) / 2
            for name, p, _box in _rooms(rooms)}
    out = []
    for s, got, n in counted:
        w = len(s.get("points") or []) / n if n else 0
        cover = []
        for r, k in sorted(got.items(), key=lambda kv: (-kv[1], kv[0])):
            if k * w * cell_m2 >= PART_M2 and (k / n >= PART_SHARE or k * w * cell_m2 >= ROOM_SHARE * area[r]):
                cover.append(r)
        e = {"segment_id": str(s["id"]), "robot_name": str(s.get("name") or ""), "room": cover[0] if cover else "",
             "case": "none" if not cover else "one" if len(cover) == 1 else "split", "rooms": cover, "group": [],
             "wall": False, "merge": False, "merge_order": [], "_size": n * w}
        if e["case"] == "split":
            e["wall"] = wall_between(rooms[cover[0]], rooms[cover[1]]) is not None
        out.append(e)
    by_room: dict[str, list[dict]] = {}
    for e in out:
        if e["case"] == "one":
            by_room.setdefault(e["room"], []).append(e)
    for es in by_room.values():
        if len(es) > 1:
            ids = [x["segment_id"] for x in sorted(es, key=lambda x: (-x["_size"], x["segment_id"]))]
            cells = {x["segment_id"]: _cells(next(s.get("points") or [] for s in segments
                                                  if str(s["id"]) == x["segment_id"]), to_m) for x in es}
            order = _merge_order(ids, cells)
            for x in es:
                x["case"], x["group"], x["merge"], x["merge_order"] = "several", ids, bool(order), order
    for e in out:
        del e["_size"]
    return out
