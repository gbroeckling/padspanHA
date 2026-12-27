# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Scan history: one record per room scan added, and every scan of the same place built on the ones before (research
"House mapping hard cases", build 11 and decision D; the owner agreed on 2026-12-21 that this adds a record per scan,
and asked: "every lidar scan of the same place will have a different set of details, make sure they build on each
other").

The records live in their own store (padspan_ha.scan_history: {"scan_imports": {id: record}, "scan_places": {place id:
answers}}, loaded on first use; not the maps store, which every automatic backup carries and the house loads at start).
A record is made when a scan is added (ws_maps.ws_maps_scan_create) and kept when its plan is deleted, as history only:
what a record is worth is one rule (in_force), asked by every reader: it speaks while its plan is on the house, and a
record whose plan is gone is listed, never evidence and never a default (review 2026-12-22). What it saw is written once
and never changed in place (its place, answers and placement are replaced whole), so a thread reading a shallow copy of
it reads it as it was:
  id, map_id       "imp_" and 8 hex digits; the scan's plan
  at, name, file   when it came (UTC), the plan's name, the kind of file (json, usdz, dxf, ...)
  app, sha         what the file says made it (APPS: a mark in the file, else None) and the first 16 hex digits of its
                   SHA-256 (the same file added again, another storey of it)
  floor_id, level  the floor it was added to; the storey drawn ({id, name, n, elevation_m}) and every storey of the file
                   (levels), for a scan of several
  rooms, place     the rooms it covers (picked, or found by its placing); the place it is a scan of (the id of that
                   place's first scan: _linked)
  placement        its placement as added (origin, scales, turn, lean): what tells a line-up made since (a scan whose
                   placement changed since its upload was lined up by hand). Never where a scan stands: that is its
                   plan's placement now, and a record whose plan is gone stands nowhere (in_force)
  size_m, frame    the picture's metres across and down; the turn and shift that laid the scan's own frame on it, and
                   for a RoomPlan scan (2026-12-23, the iPhone app's walk: lidar_walk.py) floor_y_m, its main floor's
                   height in its own world (the AR session's frame), and reference_origins (roomplan_import's words)
  outlines         its rooms' outlines, fractions of the picture
  s3               every detail the scan holds, in the picture's fractions (details_of): its walls with their foot,
                   top and top along them (a sloped or stepped top kept as the scan has it: the 3D house holds one
                   height a room, so it is kept here, not drawn there), doors with their foot and head, windows and
                   openings with sill and head, floor surfaces and their heights, objects (furniture, stairs) with
                   their footprint, base and height, and its room labels. What the place's model is built from. Each
                   kind capped (WALLS_MAX, DOORS_MAX, FLOORS_MAX, OBJECTS_MAX, POINTS_MAX, TOPS_MAX): a record's size
                   is bounded whatever the file holds. Its walls are kept here once (no second list of them).
  day              the day the file says it was made, where it says (OpenPlan3D's DXF: its first comment)
  other_storeys    a scan of several storeys: each other storey's walls in this picture's fractions (floor_stack reads
                   them: where the scan says the floor above stands), OTHER_WALLS_MAX in all
  rescan_of        the record of the place's latest scan before it, or None
  corrected        the plans corrected from it (scan_correct's ledger, read again each time: made, or no longer the last)
  proposal         each room's answer to its outline: {rooms: {room: {state: taken | kept_drawn, ...}}}
A scan added before records were kept has none stored: it is read from its plan's record as it is (backfilled: its
rooms' outlines for walls), so a later scan still builds on it while its plan is there. The place's model, its
changes and the owner's answers to them ("scan_places") are in the section "The place" below; nothing attached to the
house's coordinates ever moves with them. Take the new outline, for one room, after a backup: the room's outline
becomes the one the place's scans show together, laid on the place's model, on every plan it is traced on too; Undo
puts it back while it is still as the take left it. The usage report counts each in words only
(telemetry.SCAN_HISTORY_EVENTS). Everything that reads many records or builds a place runs off the event loop, from
copies taken on it (_snapshot).
"""
from __future__ import annotations

import asyncio
import copy
import functools
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from . import roomplan_import as RP
from .const import (DATA_FABRIC, DATA_MAPS, DATA_MODEL, DATA_SCAN_HISTORY, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY, MAPS_STORE_KEY,
                    MODEL_STORE_KEY, NOT_LOADED_MESSAGE, SCAN_HISTORY_STORE_KEY)
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

KEY = "scan_imports"
RECORDS_MAX = 200           # records kept: past it, the oldest of a plan since deleted go first
WALLS_MAX = 400             # walls a record keeps (the longest)
DOORS_MAX = 60
OUTLINES_MAX = 8
OBJECTS_MAX = 150
FLOORS_MAX = 30
POINTS_MAX = 64             # corners an outline, floor surface or object's footprint keeps (evenly thinned past it)
TOPS_MAX = 60               # walls whose top along them (a slope or step) is kept: the longest
TOP_POINTS_MAX = 16         # ...each top this many points along the wall
OTHER_WALLS_MAX = 200       # other storeys' walls a record keeps, all storeys together (the longest)
SECTIONS_MAX = 20
SAME_ROOM = 0.5             # two scans whose outlines cover this much of the smaller are of the same room
# What a file says made it: a mark in its first bytes (closed list; the usage report never names an app).
APPS: tuple[tuple[bytes, str], ...] = ((b"openplanPrepared", "OpenPlan3D"), (b"WALL-CENTERLINES", "OpenPlan3D"), (b"Poly-Walls", "Polycam"),
                                       (b"coreModel", "RoomPlan"), (b"Section_grp", "RoomPlan"))
_LOCK = "scan_history_lock"


class Refused(Exception):
    """Why nothing was done: a code (the card says each in the panel's language) and a sentence."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra

    def answer(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message": str(self), **self.extra}


# ══ Lines lined up on lines (pure; floor_stack.py fits a floor's outside walls with it too) ═══════════════════════
FIT_CELL_M = RP.PLACE_CELL_M     # the grid the fixed lines are stamped on
FIT_NEAR_M = (0.5, 0.2)          # a sample's credit falls to 0 this far from a fixed line: to search, then to score
FIT_ON_M = 0.1                   # a sample this near a fixed line is on it
FIT_SAMPLES = 1500               # moving samples scored at most
FIT_MARKS = 0.2                  # the share of the score the marks (doors) carry, where both sides have them
FIT_SAMPLES_FINE = 800           # ...and settled at the centimetre on this many
FIT_BUCKET_M = 0.5               # the buckets the fixed lines are kept in, to measure only the near ones


def compose(t: dict, turn: float, about: tuple[float, float], shift: tuple[float, float]) -> dict:
    """A placement record moved as a whole in the house's metres: turned by `turn` about `about`, then shifted. The
    one arithmetic of fabric_truth.placement_metres: its turn grows by `turn`, its origin goes where the move puts it."""
    c, s = math.cos(turn), math.sin(turn)
    ox, oy = float(t.get("origin_x_m", 0.0)) - about[0], float(t.get("origin_y_m", 0.0)) - about[1]
    return {**t, "origin_x_m": round(about[0] + ox * c - oy * s + shift[0], 4), "origin_y_m": round(about[1] + ox * s + oy * c + shift[1], 4),
            "rotation_rad": round(float(t.get("rotation_rad", 0.0)) + turn, 6)}


def wrap(turn: float) -> float:
    """A turn as the least one that is the same, in (-pi, pi]: -10 degrees, never 350 (what the card says, and the
    least-turn choice between a turn and its half-turn twin, read it so)."""
    return math.pi - (math.pi - turn) % (2 * math.pi)


def moved(p: Any, turn: float, about: tuple[float, float], shift: tuple[float, float]) -> list[float]:
    """A point moved as compose moves a placement."""
    c, s = math.cos(turn), math.sin(turn)
    x, y = float(p[0]) - about[0], float(p[1]) - about[1]
    return [round(about[0] + x * c - y * s + shift[0], 3), round(about[1] + x * s + y * c + shift[1], 3)]


def _thin(pts: list, most: int) -> list:
    return pts[::len(pts) // most + 1] if len(pts) > most else pts


class _Near:
    """Fixed lines in FIT_BUCKET_M buckets: the exact distance from a point to the nearest one within `reach`."""

    def __init__(self, lines: list, reach: float) -> None:
        self.reach = reach
        self.cells: dict[tuple[int, int], list] = {}
        for a, b in lines:
            x0, x1 = min(a[0], b[0]) - reach, max(a[0], b[0]) + reach
            y0, y1 = min(a[1], b[1]) - reach, max(a[1], b[1]) + reach
            for i in range(int(math.floor(x0 / FIT_BUCKET_M)), int(math.floor(x1 / FIT_BUCKET_M)) + 1):
                for j in range(int(math.floor(y0 / FIT_BUCKET_M)), int(math.floor(y1 / FIT_BUCKET_M)) + 1):
                    self.cells.setdefault((i, j), []).append((a, b))

    def dist(self, x: float, y: float) -> float:
        segs = self.cells.get((int(math.floor(x / FIT_BUCKET_M)), int(math.floor(y / FIT_BUCKET_M))))
        return min((RP._seg_gap((x, y), a, b) for a, b in segs), default=self.reach) if segs else self.reach  # noqa: SLF001


def fit_lines(fixed: list, moving: list, *, turn_max: float = math.radians(4), shift_max: float = 1.0, starts: list | None = None,
              fixed_marks: list | None = None, moving_marks: list | None = None) -> dict[str, Any] | None:
    """Pure. Where `moving` lines ([[a, b], ...], metres) lie best on `fixed` ones, by a turn about the moving lines'
    middle and a shift: from each start (turn, shift; default none), turned up to turn_max and shifted up to shift_max
    from it, scored by how near the moving lines' samples lie to a fixed line (a sample's credit falling from 1 on a line
    to 0 FIT_NEAR_M away: first on a grid, to search wide, then by the exact distance, to settle to the centimetre).
    Marks (door middles), where both sides have them, count for FIT_MARKS of the score: walls alone can slide along
    themselves (a room scanned 30 cm wider lines up on either side wall, or half way), a door can't; and they decide
    between two starts that score about the same. {turn, about, shift, score (the share of the moving samples within
    FIT_ON_M of a fixed line, as moved), before (the same, unmoved), mean (the nearness scored), overlap (the share of
    the smaller side's samples on the other's, where the two meet: what says whether a scan is lined up, whichever of the
    two covers more), apart (the two don't meet at all), doors (the moving marks that land on a fixed one), marks}; None
    with too little to go on."""
    fixed = [(tuple(a[:2]), tuple(b[:2])) for a, b in fixed if math.dist(a[:2], b[:2]) > 0.05]
    moving = [(tuple(a[:2]), tuple(b[:2])) for a, b in moving if math.dist(a[:2], b[:2]) > 0.05]
    if not fixed or not moving:
        return None
    every = RP._samples(moving, FIT_CELL_M)  # noqa: SLF001 — the plan's own wall samples
    pts, fine = _thin(every, FIT_SAMPLES), _thin(every, FIT_SAMPLES_FINE)
    if len(pts) < 12:
        return None
    grid = RP._stamp_near(RP._samples(fixed, FIT_CELL_M), FIT_NEAR_M[0])  # noqa: SLF001
    near = _Near(fixed, FIT_NEAR_M[1])
    cell = lambda x, y: (int(round(x / FIT_CELL_M)), int(round(y / FIT_CELL_M)))  # noqa: E731
    # Turned about the middle of what meets the fixed lines where it stands (all of it where too little does): a whole
    # floor laid on one room turns about that room, so a turn doesn't swing the room metres off and the search settles
    # the turn and the shift each on its own.
    meet = [p for p in pts if grid.get(cell(p[0], p[1]), 0.0) > 0.0]
    ctr = meet if len(meet) >= 12 else pts
    about = (sum(p[0] for p in ctr) / len(ctr), sum(p[1] for p in ctr) / len(ctr))
    marks = [tuple(m[:2]) for m in moving_marks or []] if fixed_marks else []
    fmarks = [tuple(m[:2]) for m in fixed_marks or []]
    mgrid = RP._stamp_near(fmarks, FIT_NEAR_M[0]) if marks else {}  # noqa: SLF001

    def placed(th: float, dx: float, dy: float, of: list) -> list:
        c, s = math.cos(th), math.sin(th)
        return [(about[0] + (x - about[0]) * c - (y - about[1]) * s + dx, about[1] + (x - about[0]) * s + (y - about[1]) * c + dy) for x, y in of]

    def coarse(th: float, dx: float, dy: float) -> float:
        v = sum(grid.get(cell(x, y), 0.0) for x, y in placed(th, dx, dy, pts)) / len(pts)
        return v if not marks else (1 - FIT_MARKS) * v + FIT_MARKS * sum(mgrid.get(cell(x, y), 0.0) for x, y in placed(th, dx, dy, marks)) / len(marks)

    def exact(th: float, dx: float, dy: float) -> float:
        r = near.reach
        v = sum(max(0.0, 1.0 - near.dist(x, y) / r) for x, y in placed(th, dx, dy, fine)) / len(fine)
        if not marks:
            return v
        m = sum(max(0.0, 1.0 - min(math.dist(p, q) for q in fmarks) / r) for p in placed(th, dx, dy, marks)) / len(marks)
        return (1 - FIT_MARKS) * v + FIT_MARKS * m

    def share(th: float, dx: float, dy: float) -> float:
        return sum(1 for x, y in placed(th, dx, dy, every) if near.dist(x, y) <= FIT_ON_M) / len(every)

    def overlap(th: float, dx: float, dy: float) -> tuple[float, bool]:
        """The share of the smaller side's samples, where the two sides meet (each side's samples within the other's
        reach, FIT_NEAR_M[0] round its lines' extent), that lie on the other side's lines: a scan of a whole floor over
        a room known so far is lined up when the room's walls lie on it, though most of its own walls lie on nothing
        known yet. (the share, apart: no samples meet at all)."""
        mv = placed(th, dx, dy, every)
        back = [((x - dx - about[0]) * math.cos(-th) - (y - dy - about[1]) * math.sin(-th) + about[0],
                 (x - dx - about[0]) * math.sin(-th) + (y - dy - about[1]) * math.cos(-th) + about[1]) for x, y in fixed_pts]
        def box(P: list) -> tuple[float, float, float, float]:
            r = FIT_NEAR_M[0]
            return (min(p[0] for p in P) - r, max(p[0] for p in P) + r, min(p[1] for p in P) - r, max(p[1] for p in P) + r)
        bm, bf = box(mv), box(fixed_pts)
        inside = lambda p, b: b[0] <= p[0] <= b[1] and b[2] <= p[1] <= b[3]  # noqa: E731
        mine = [p for p in mv if inside(p, bf)]                         # the moving samples where the fixed lines are
        theirs = [q for q, p in zip(back, fixed_pts) if inside(p, bm)]  # the fixed samples where the moving lines are
        if not mine or not theirs:
            return 0.0, True
        if len(mine) <= len(theirs):
            return sum(1 for x, y in mine if near.dist(x, y) <= FIT_ON_M) / len(mine), False
        return sum(1 for x, y in theirs if back_near.dist(x, y) <= FIT_ON_M) / len(theirs), False

    fixed_pts = RP._samples(fixed, FIT_CELL_M)  # noqa: SLF001
    back_near = _Near(moving, FIT_NEAR_M[1])
    found = []
    for th0, (sx, sy) in starts or [(0.0, (0.0, 0.0))]:
        th, dx, dy = th0, sx, sy
        for score, steps, turns in ((coarse, (0.2, 0.1), (math.radians(1),)), (exact, (0.1, 0.05, 0.02, 0.01), (math.radians(0.25), math.radians(0.1)))):
            best = score(th, dx, dy)
            for st, da in [(st, turns[0]) for st in steps] + [(steps[-1], da) for da in turns[1:]]:
                better = True
                while better:
                    better = False
                    for ddx, ddy, dth in ((st, 0, 0), (-st, 0, 0), (0, st, 0), (0, -st, 0), (0, 0, da), (0, 0, -da)):
                        nth, ndx, ndy = th + dth, dx + ddx, dy + ddy
                        if abs(nth - th0) > turn_max + 1e-9 or math.hypot(ndx - sx, ndy - sy) > shift_max + 1e-9:
                            continue
                        v = score(nth, ndx, ndy)
                        if v > best + 1e-9:
                            best, th, dx, dy, better = v, nth, ndx, ndy, True
        found.append((exact(th, dx, dy), wrap(th), dx, dy))
    found.sort(key=lambda f: -f[0])
    hits = lambda f: sum(1 for p in placed(f[1], f[2], f[3], marks) if min(math.dist(p, q) for q in fmarks) <= 0.4) if marks else 0  # noqa: E731
    # Starts that score about the same are told apart by the doors (a door can't slide along a wall or turn round with
    # a room); where the doors can't tell either (a room with none, or as symmetric as its walls), the placement the
    # house already has stands: the least turn from it, then the least shift. Walls alone never turn a scan round.
    close = [f for f in found if f[0] >= found[0][0] - 0.03]
    top = max(close, key=lambda f: (hits(f), -round(abs(f[1]), 2), -round(math.hypot(f[2], f[3]), 2), f[0]))
    ov, apart = overlap(top[1], top[2], top[3])
    return {"turn": round(top[1], 6), "about": [round(about[0], 3), round(about[1], 3)], "shift": [round(top[2], 3), round(top[3], 3)],
            "score": round(share(top[1], top[2], top[3]), 3), "before": round(share(0.0, 0.0, 0.0), 3), "mean": round(top[0], 3),
            "overlap": round(ov, 3), "apart": apart, "doors": hits(top), "marks": len(marks)}


# ══ Two scans' details side by side (pure) ═════════════════════════════════════════════════════════════════════
WALL_MOVED_M = 0.15         # a wall this far from where the older scan had it has moved: a wall's thickness (a 2x4 stud
                            # wall with its boards, 0.12-0.15 m, as floor_stack.SHIFT_SAID_M): a phone scan repeats to about
                            # 5 cm, and apps put a wall on its face or on its middle, so nearer is the same wall
WALL_FAR_M = 0.6            # ...and one further than this from any is only in one of them
PARALLEL = math.sin(math.radians(8))
DOOR_SAME_M = 0.5


def _unit(a: Any, b: Any) -> tuple[float, float, float]:
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(dx, dy)
    return (dx / ln, dy / ln, ln) if ln > 1e-9 else (0.0, 0.0, 0.0)


def _match(line: Any, others: list) -> tuple[int, float] | None:
    """The other line lying along this one (nearly parallel, alongside it for some of its length) nearest it: (index,
    how far across, signed along the line's left), or None within WALL_FAR_M."""
    a, b = line
    ux, uy, ln = _unit(a, b)
    if ln <= 0:
        return None
    best = None
    for j, (c, d) in enumerate(others):
        vx, vy, lm = _unit(c, d)
        if lm <= 0 or abs(ux * vy - uy * vx) > PARALLEL:
            continue
        tc, td = (c[0] - a[0]) * ux + (c[1] - a[1]) * uy, (d[0] - a[0]) * ux + (d[1] - a[1]) * uy
        if min(ln, max(tc, td)) - max(0.0, min(tc, td)) < 0.4 * min(ln, lm):
            continue
        off = ((c[0] - a[0]) * -uy + (c[1] - a[1]) * ux + (d[0] - a[0]) * -uy + (d[1] - a[1]) * ux) / 2
        if abs(off) <= WALL_FAR_M and (best is None or abs(off) < abs(best[1])):
            best = (j, off)
    return best


def _area(P: list) -> float:
    return RP._poly_area(P) if len(P) >= 3 else 0.0  # noqa: SLF001


def _covers(A: list, B: list) -> float:
    """How much of the smaller of two outlines the other covers (0 to 1)."""
    if len(A) < 3 or len(B) < 3:
        return 0.0
    small, big = (A, B) if _area(A) <= _area(B) else (B, A)
    pts = RP._room_samples([tuple(p) for p in small])  # noqa: SLF001
    return sum(1 for p in pts if RP._inside(list(p), big)) / len(pts) if pts else 0.0  # noqa: SLF001


def _edge_gap(P: list, Q: list) -> float:
    """The furthest a corner of either outline is from the other's edges."""
    def gap(p: Any, R: list) -> float:
        return min(RP._seg_gap(p, R[i - 1], R[i]) for i in range(len(R)))  # noqa: SLF001
    return max([gap(p, Q) for p in P] + [gap(q, P) for q in Q])


# ══ The record ═════════════════════════════════════════════════════════════════
def _stores(hass: HomeAssistant) -> tuple[Any, Any, Any]:
    dom = hass.data.get(DOMAIN, {})
    return dom.get(DATA_MAPS), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def app_of(raw: bytes, parsed: dict[str, Any]) -> str | None:
    """What made a file, where it says (APPS), else None. A scanning app's Full Dataset ZIP is OpenPlan3D's."""
    if parsed.get("dataset"):
        return "OpenPlan3D"
    head = raw[:400_000]
    return next((name for mark, name in APPS if mark in head), None)


def sha_of(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def _frac_line(frame: dict, a: Any, b: Any) -> list[float]:
    A, D = float(frame["across_m"]), float(frame["down_m"])
    return [round(a[0] / A, 4), round(a[1] / D, 4), round(b[0] / A, 4), round(b[1] / D, 4)]


def _in_frame(frame: dict, p: Any) -> tuple[float, float]:
    """A point of the scan's own world (its file's metres) in its plan's frame (roomplan_import.plan_frame's turn, then shift)."""
    t, (x0, y0) = float(frame.get("turn_rad") or 0.0), frame.get("shift_m") or (0.0, 0.0)
    c, s = math.cos(t), math.sin(t)
    return p[0] * c - p[1] * s - x0, p[0] * s + p[1] * c - y0


def _world_of(parsed: dict[str, Any]) -> dict[str, Any]:
    """A RoomPlan scan's own world beside its plan frame (the record's `frame`): floor_y_m, where its main floor stands in
    the AR session's frame (roomplan_import's scan3d floor_y, the one its heights are measured from), and its
    reference_origins. {} for a file with no heights (a DXF, a plan from another app): no phone pose can be laid on it."""
    s3 = parsed.get("scan3d") if isinstance(parsed.get("scan3d"), dict) else {}
    y = _num(s3.get("floor_y"))
    if y is None:
        return {}
    return {"floor_y_m": y, **({"reference_origins": list(parsed["reference_origins"])} if parsed.get("reference_origins") else {})}


def arkit(rec: dict, t: Any) -> dict[str, Any] | None:
    """How a RoomPlan scan's own world sits in the house now, for the iPhone app (2026-12-23) and its walk (lidar_walk.py):
    a pose (X, Y, Z) of the AR session that made the scan (roomplan_import's words on the frame: the scan's surfaces and
    the camera's poses are in that one frame) lands at house metres

        [x_m, y_m] = a · [X, Z] + b          (on the scan's floor; Y up, its floor at floor_y_m)

    worked out through the chain every point of the scan takes (_in_frame: the plan frame's turn, then its shift; a
    fraction of its picture; fabric_truth.placement_metres with its placement `t`, as it stands now), read off at three
    points: the chain is affine, so this is it exactly, with no second copy of its arithmetic. None: a scan with no
    floor kept (added before 2026-12-23, or not RoomPlan's), or a placement that can't be read. {frame, floor_y_m,
    turn_rad, shift_m, size_m, to_house: {a, b}, reference_origins}."""
    fr = rec.get("frame") or {}
    size = rec.get("size_m") or ()
    if _num(fr.get("floor_y_m")) is None or len(size) != 2 or not all(_num(v) for v in size) \
            or not fabric_truth.placement_is_readable(t):
        return None

    def house(X: float, Z: float) -> tuple[float, float]:
        x, y = _in_frame(fr, (X, Z))
        return fabric_truth.placement_metres(t, x / float(size[0]), y / float(size[1]))
    o, ex, ez = house(0.0, 0.0), house(1.0, 0.0), house(0.0, 1.0)
    return {"frame": "arkit_world", "floor_y_m": float(fr["floor_y_m"]), "turn_rad": float(fr.get("turn_rad") or 0.0),
            "shift_m": list(fr.get("shift_m") or (0.0, 0.0)), "size_m": [float(size[0]), float(size[1])],
            "to_house": {"a": [[round(ex[0] - o[0], 6), round(ez[0] - o[0], 6)], [round(ex[1] - o[1], 6), round(ez[1] - o[1], 6)]],
                         "b": [round(o[0], 4), round(o[1], 4)]},
            "reference_origins": list(fr.get("reference_origins") or [])}


async def async_arkit_now(hass: HomeAssistant, map_id: str) -> dict[str, Any] | None:
    """A scan plan's arkit as its plan stands now, for a walk (lidar_walk.py) and the app's own read of it: with map_id,
    floor_id, placed (_placed: "hand", "upload" or False), top_m, the top of its highest wall over its floor, rooms,
    the house's rooms it was added to (the record's), and outlines_m, its own rooms' outlines in house metres where it
    stands now. None: no such scan plan, or one with no world of its own (arkit)."""
    hs = await async_get_store(hass)
    ms, mdl, _fab = _stores(hass)
    m = ms.get_map(map_id) if ms is not None else None
    rec = record_of(hass, map_id) if hs is not None else None
    if not isinstance(m, dict) or m.get("kind") != "scan" or rec is None or mdl is None:
        return None
    t = mdl.map_transform(map_id)
    got = arkit(rec, t)
    if got is None:
        return None
    sc = m.get("scan") if isinstance(m.get("scan"), dict) else {}
    tops = [w["top"] for w in (rec.get("s3") or {}).get("walls") or () if _num(w.get("top")) is not None]
    return {**got, "map_id": map_id, "floor_id": str(m.get("floor_id") or DEFAULT_FLOOR_ID),
            "placed": _placed(rec, {"fit": bool((sc.get("placed") or {}).get("fit"))}, t), "top_m": max(tops) if tops else None,
            "rooms": [str(r) for r in rec.get("rooms") or () if r], "outlines_m": _outlines_m(rec, t)}


def _longest(lines: list, most: int, length: Any = None) -> list:
    """At most `most` of them, the longest (`length`: how long one is; default a [ax, ay, bx, by] line's), in order."""
    if len(lines) <= most:
        return lines
    ln = length or (lambda q: math.dist(q[:2], q[2:4]))
    keep = set(sorted(range(len(lines)), key=lambda i: -ln(lines[i]))[:most])
    return [q for i, q in enumerate(lines) if i in keep]


def _fp(frame: dict, p: Any) -> list[float]:
    """A point of the file's own metres as a fraction of the scan's picture."""
    x, y = _in_frame(frame, p)
    return [round(x / float(frame["across_m"]), 4), round(y / float(frame["down_m"]), 4)]


def _num(v: Any) -> float | None:
    return round(float(v), 3) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def details_of(parsed: dict[str, Any], frame: dict[str, Any]) -> dict[str, list]:
    """Pure. Every detail of a scan in its picture's fractions, as the place's model reads them: from the scan's heights
    (roomplan_import's scan3d) where it keeps them, else from its plan (a DXF: walls, doors and windows, no heights).
    {walls [{w, foot, top, profile?}], doors [{w, foot, top}], openings [{w, kind, sill, head}], floors [{p, h}],
    objects [{c, p, b, h}], sections [{l, at}]}, each kind capped (the module's words: a record's size is bounded). Each
    wall, door, opening, floor and object carries `q`, RoomPlan's own confidence in it (roomplan_import.CONFIDENCES),
    where the file says one (2026-12-27: what a place's scans say of one detail is weighed by it, Q_WEIGHT); a record
    made before has none, and reads as no confidence said."""
    s3 = parsed.get("scan3d") if isinstance(parsed.get("scan3d"), dict) else None
    out: dict[str, list] = {"walls": [], "doors": [], "openings": [], "floors": [], "objects": [], "sections": []}
    line = lambda a, b: _fp(frame, a) + _fp(frame, b)  # noqa: E731
    pts = lambda P: [_fp(frame, q) for q in _thin(list(P), POINTS_MAX)]  # noqa: E731
    q = lambda e: {"q": e["confidence"]} if e.get("confidence") in RP.CONFIDENCES else {}  # noqa: E731
    if s3:
        walls = _longest([dict(w) for w in s3.get("walls") or [] if w.get("a_m") and w.get("b_m")], WALLS_MAX,
                         lambda w: math.dist(w["a_m"][:2], w["b_m"][:2]))
        tops = {id(w) for w in _longest([w for w in walls if w.get("profile")], TOPS_MAX, lambda w: math.dist(w["a_m"][:2], w["b_m"][:2]))}
        for w in walls:
            out["walls"].append({"w": line(w["a_m"], w["b_m"]), "foot": _num(w.get("foot_m")), "top": _num(w.get("top_m")),
                                 **({"profile": [[round(float(t), 3), round(float(y), 3)] for t, y in _thin(list(w["profile"]), TOP_POINTS_MAX)]}
                                    if id(w) in tops else {}), **q(w)})
        out["doors"] = [{"w": line(d["a_m"], d["b_m"]), "foot": _num(d.get("foot_m")), "top": _num(d.get("top_m")), **q(d)}
                        for d in s3.get("doors") or []][:DOORS_MAX]
        out["floors"] = [{"p": pts(f["points_m"]), "h": _num(f.get("height_m")), **q(f)} for f in s3.get("floors") or []][:FLOORS_MAX]
        out["objects"] = [{"c": o.get("category"), "p": pts(o["points_m"]), "b": _num(o.get("base_m")), "h": _num(o.get("height_m")), **q(o)}
                          for o in s3.get("objects") or []][:OBJECTS_MAX]
        out["sections"] = [{"l": x.get("label"), "at": _fp(frame, x["center_m"])} for x in s3.get("sections") or []][:SECTIONS_MAX]
    else:
        out["walls"] = [{"w": q} for q in _longest([_frac_line(frame, a, b) for a, b in frame.get("walls") or []], WALLS_MAX)]
    A, D = float(frame["across_m"]), float(frame["down_m"])
    out["openings"] = [{"w": [round(o["a_m"][0] / A, 4), round(o["a_m"][1] / D, 4), round(o["b_m"][0] / A, 4), round(o["b_m"][1] / D, 4)],
                        "kind": o.get("kind")} for o in frame.get("openings") or []][:DOORS_MAX]
    for o, src in zip(out["openings"], [x for x in parsed.get("openings") or []]):
        if o["kind"] == src.get("kind"):                    # plan_frame keeps them in the file's order
            o.update(sill=_num(src.get("sill_m")), head=_num(src.get("head_m")), **q(src))
    return out


_DAY = re.compile(rb"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* (\d{1,2}), (\d{4})\b")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day_of(raw: bytes) -> str | None:
    """The day a file says it was made, where its first lines say ("Dec 21, 2026 - exported by OpenPlan3D"), else None."""
    m = _DAY.search(raw[:300])
    return f"{int(m.group(3)):04d}-{_MONTHS.index(m.group(1).decode()) + 1:02d}-{int(m.group(2)):02d}" if m else None


def floor_order(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The house's indoor floors bottom-up: [{id, name, base_m, storey}], by the house's stack (ModelStore.
    floor_stack_index: the storey each floor is on, floors on one storey sharing it, as floor_stack pairs them), then
    their base heights, then the registry's order. A house whose stack says nothing: by base heights alone."""
    from .presence_rules import is_outdoor_floor  # noqa: PLC0415
    from .starter_house import house_floors  # noqa: PLC0415
    mdl = _stores(hass)[1]
    bases = (mdl.floor_base_elevations_m() or {}) if mdl is not None else {}
    stack = (mdl.floor_stack_index() or {}) if mdl is not None and callable(getattr(mdl, "floor_stack_index", None)) else {}
    floors = [f for f in house_floors(hass) if isinstance(f, dict) and f.get("id") and not is_outdoor_floor(f["id"])]
    order = {str(f["id"]): i for i, f in enumerate(floors)}
    out = [{"id": str(f["id"]), "name": str(f.get("name") or f["id"]), "base_m": float(bases.get(str(f["id"]), 0.0) or 0.0),
            "storey": stack.get(str(f["id"]))} for f in floors]
    if all(f["storey"] is not None for f in out):
        return sorted(out, key=lambda f: (f["storey"], f["base_m"], order[f["id"]]))
    return [{**f, "storey": None} for f in sorted(out, key=lambda f: (f["base_m"], order[f["id"]]))]


def _storey_steps(order: list[dict[str, Any]], floor_id: str, step: int) -> dict[str, Any] | None:
    """The floor `step` storeys above (below, negative) `floor_id` in the house's stack (the first of a storey's floors
    by the stack's order), or None."""
    ids = [f["id"] for f in order]
    if floor_id not in ids:
        return None
    if order[0].get("storey") is None:                  # no stack: one floor a storey, by height
        i = ids.index(floor_id) + step
        return order[i] if 0 <= i < len(order) else None
    want = order[ids.index(floor_id)]["storey"] + step
    return next((f for f in order if f["storey"] == want), None)


def _levels_said(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: lv.get(k) for k in ("id", "name", "n", "elevation_m", "named")} for lv in parsed.get("levels") or []
            if isinstance(lv, dict) and str(lv.get("id") or "").startswith("story_")]


def storey_floors(order: list[dict[str, Any]], levels: list[dict[str, Any]], drawn: Any, floor_id: str) -> list[dict[str, Any]]:
    """Pure. THE rule for which floor of the house each storey of a file goes on (review 2026-12-22, finding 3.1), asked
    by the upload (other_storeys), the storey links it remembers (storey_links), floor stacking (floor_stack.floors_of)
    and the stairs (scan_stairs._measured). `order`: the house's floors bottom-up (floor_order); `levels`: the file's
    storeys that hold something (plan_file_import._roomplan keeps no other: a storey with no wall or room, a chair the
    phone caught on the stairs, is none to match, wherever it is in the file); `drawn`: the id of the one drawn on
    `floor_id`. Each other storey goes on a floor by what is measured:
      by its height  where the file measured it, on the drawn storey too (elevation_m, over its lowest storey): the floor
                     whose base stands that far above (below) the drawn floor's base, within FLOOR_HEIGHT_TOL_M
      by its order   where the file says no height, or no floor of the house stands at it (the house's heights may be its
                     defaults, 2.8 m a storey): the storey that many above (below) among the file's storeys that hold
                     something, a storey's number in the file (n, which counts the empty ones) never used to count
    Never the drawn floor's own storey, and never one floor for two storeys (two storeys of one file are never one
    floor): of several that land on one floor, the nearest by height keeps it. [{id, name, n, named, elevation_m,
    floor_id, floor, height_differs, clash}] in the file's order; floor_id None where the house has no floor there.
    height_differs: the file's heights and the floor's base disagree by more than FLOOR_HEIGHT_TOL_M (said). clash: the
    name of the floor this storey landed on with another of the file's storeys, which kept it (floor_id None: asked)."""
    held = sorted((dict(lv) for lv in levels or [] if isinstance(lv, dict) and lv.get("id")), key=lambda lv: int(lv.get("n") or 0))
    ids = [str(lv["id"]) for lv in held]
    if drawn not in ids or len(held) < 2:
        return []
    fids = [f["id"] for f in order]
    here = order[fids.index(floor_id)] if floor_id in fids else None
    me = held[ids.index(drawn)]
    storey = lambda f: ("floor", f["id"]) if f.get("storey") is None else f["storey"]  # noqa: E731 — no stack: one floor a storey
    firsts: dict[Any, dict] = {}
    for f in order:                                    # each storey of the house by its first floor (_storey_steps' own pick)
        firsts.setdefault(storey(f), f)
    base = lambda f: float(f.get("base_m") or 0.0)  # noqa: E731
    picks = []                                         # (storey, its floor or None, how far its height is from it)
    for i, lv in enumerate(held):
        if lv is me:
            continue
        fl = _storey_steps(order, floor_id, i - ids.index(drawn)) if here is not None else None
        a, b = _num(lv.get("elevation_m")), _num(me.get("elevation_m"))
        rise = a - b if a is not None and b is not None and here is not None else None
        gap = (lambda f, r=rise: abs(base(f) - base(here) - r)) if rise is not None else None  # noqa: E731
        if gap is not None and (fl is None or gap(fl) > FLOOR_HEIGHT_TOL_M):
            near = min((f for k, f in firsts.items() if k != storey(here)), key=gap, default=None)
            if near is not None and gap(near) <= FLOOR_HEIGHT_TOL_M:
                fl = near                              # measured beats counted
        picks.append((lv, fl, gap(fl) if fl and gap is not None else None))
    # Two storeys of one file are two floors (the review of batch 2): where several land on one floor (a split-level scan
    # in a house with fewer floors, both within FLOOR_HEIGHT_TOL_M of it), the one whose measured height is nearest its
    # base keeps it, one that agrees within FLOOR_HEIGHT_TOL_M before one only counted there, then the file's order.
    # Each other one goes on no floor and says which floor it was nearest (clash), so it is asked about, never drawn
    # over the other or dropped by whoever reads the storeys last.
    keeps: dict[str, tuple] = {}
    for i, (_lv, fl, g) in enumerate(picks):
        if fl is not None:
            rank = (g is None or g > FLOOR_HEIGHT_TOL_M, g if g is not None else math.inf, i)
            keeps[fl["id"]] = min(keeps.get(fl["id"], (rank, i)), (rank, i))
    out = []
    for i, (lv, fl, g) in enumerate(picks):
        clash = fl["name"] if fl is not None and keeps[fl["id"]][1] != i else None
        fl = None if clash else fl
        out.append({**lv, "floor_id": fl["id"] if fl else None, "floor": fl["name"] if fl else None,
                    "height_differs": bool(fl and g is not None and g > FLOOR_HEIGHT_TOL_M), "clash": clash})
    return out


def other_storeys(hass: HomeAssistant, parsed: dict[str, Any], floor_id: str) -> list[dict[str, Any]]:
    """A scan of several storeys drawn on `floor_id`: each other storey and the floor of the house it goes on
    (storey_floors, the one rule): [{id, name, n, named, elevation_m, floor_id, floor, height_differs, clash}]."""
    return storey_floors(floor_order(hass), _levels_said(parsed), parsed.get("level"), floor_id)


FLOOR_HEIGHT_TOL_M = 0.6


def storey_links(hass: HomeAssistant) -> dict[str, dict[str, str]]:
    """Each file of several storeys drawn on this house, by its sha: its storeys each linked to a floor ({sha: {level
    id: floor id}}), so the same file added again on another floor draws, unasked, the storey that floor's place says
    (plan_file_import._roomplan). Only records in force speak (in_force: a record whose plan was deleted, a wrong pick
    among them, is no default), each storey's floor by storey_floors; a storey is linked only where every record in
    force of that file puts it on the same floor, so two that disagree ask again, and no record's age or order decides.
    The records' store must be loaded (async_get_store)."""
    floors = floor_order(hass)
    order = [f["id"] for f in floors]
    plans = _plans(hass)
    said: dict[str, dict[str, set]] = {}
    for rec in _stored(_hist(hass)).values():
        lv = rec.get("level") if isinstance(rec.get("level"), dict) else None
        if not in_force(rec, plans) or not rec.get("sha") or not lv or rec.get("floor_id") not in order:
            continue
        pairs = [(str(lv.get("id")), rec["floor_id"])] + [(str(o["id"]), o["floor_id"])
                                                         for o in storey_floors(floors, rec.get("levels") or [], lv.get("id"), rec["floor_id"])]
        for level_id, fl in pairs:
            said.setdefault(rec["sha"], {}).setdefault(level_id, set()).add(fl)
    return {sha: links for sha, by in said.items()
            if (links := {k: next(iter(v)) for k, v in by.items() if len(v) == 1 and None not in v})}


# ══ The records' own store ═════════════════════════════════════════════════════
def empty() -> dict[str, Any]:
    return {KEY: {}, PLACES: {}}


class ScanHistoryStore:
    """padspan_ha.scan_history. `.data` is what a backup saves and a restore replaces (ws_common._DATA_KEY_MAP); the
    file exists only once a scan has been added (ws_common._BACKUP_ONLY_ONCE_WRITTEN)."""

    def __init__(self, hass: HomeAssistant) -> None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        self.hass = hass
        self.store = Store(hass, 1, SCAN_HISTORY_STORE_KEY)
        self._data: dict[str, Any] = empty()

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @data.setter
    def data(self, value: Any) -> None:
        v = value if isinstance(value, dict) else {}
        self._data = {KEY: {k: r for k, r in (v.get(KEY) or {}).items() if isinstance(r, dict)} if isinstance(v.get(KEY), dict) else {},
                      PLACES: {k: d for k, d in (v.get(PLACES) or {}).items() if isinstance(d, dict)} if isinstance(v.get(PLACES), dict) else {}}

    async def async_load(self) -> dict[str, Any]:
        from .safe_store import async_load_readable  # noqa: PLC0415
        self.data = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        return self._data

    async def async_save(self) -> None:
        await self.store.async_save(self._data)


_LOAD_LOCK = "_scan_history_load_lock"


async def async_get_store(hass: HomeAssistant) -> ScanHistoryStore:
    """The records' store, loaded on first use and kept in hass.data. Loading only reads."""
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(DATA_SCAN_HISTORY)
    if isinstance(st, ScanHistoryStore):
        return st
    async with dom.setdefault(_LOAD_LOCK, asyncio.Lock()):
        st = dom.get(DATA_SCAN_HISTORY)
        if not isinstance(st, ScanHistoryStore):
            st = ScanHistoryStore(hass)
            await st.async_load()
            dom[DATA_SCAN_HISTORY] = st
    return st


def _hist(hass: HomeAssistant) -> ScanHistoryStore | None:
    st = hass.data.get(DOMAIN, {}).get(DATA_SCAN_HISTORY)
    return st if isinstance(st, ScanHistoryStore) else None


def _stored(hs: Any) -> dict[str, dict]:
    v = (getattr(hs, "data", None) or {}).get(KEY)
    return v if isinstance(v, dict) else {}


# ══ What a record is worth (review 2026-12-22: a record outlived its plan and went on deciding) ═══════════════════
def in_force(rec: Any, plans: Any) -> bool:
    """THE one rule for what a scan's record is worth, asked by every reader of the records: the place's model and its
    card, "builds on the ones before" at an upload, Take (_place_scans, _linked, _find), floor stacking
    (floor_stack.floors_of), the storeys an upload remembers (storey_links) and the stairs' storeys (scan_stairs._measured).
    A record speaks while its scan's plan is on the house (`plans`: the plan ids there now, _plans or a snapshot's
    maps). A record whose plan is gone (deleted, often because the scan was wrong) is history to look at: listed on its
    place's card, never evidence and never a default, wherever it stood. Nothing is written when a plan goes: a backup
    restored with the plan finds its record speaking again, and the stable before records (0.38.360), which never reads
    them, leaves them as they are."""
    return isinstance(rec, dict) and bool(rec.get("map_id")) and rec["map_id"] in plans


def _plans(hass: HomeAssistant) -> set[str]:
    """The plan ids on the house now (in_force's `plans`), on the event loop."""
    ms = _stores(hass)[0]
    return {str(m["id"]) for m in (ms.list_maps() if ms is not None else []) if isinstance(m, dict) and m.get("id")}


def record_of(hass: HomeAssistant, map_id: str) -> dict[str, Any] | None:
    """A scan plan's own record, in force (in_force), the newest kept for it; None for a plan gone or with none. The
    records' store must be loaded (async_get_store)."""
    plans = _plans(hass)
    mine = [r for r in _stored(_hist(hass)).values() if r.get("map_id") == map_id and in_force(r, plans)]
    return max(mine, key=lambda r: str(r.get("at") or ""), default=None)


def shown_token(what: Any) -> str:
    """A press goes ahead only on what its card showed (review 2026-12-22, finding 2.2): the server sends this fingerprint
    of what it worked out with its answer (Floors stacked's move and its Undo, a place's Take of a room), the card sends
    it back with the press, and the press works it out again and asks same_as_shown first."""
    return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()[:16]


OLD_PAGE_MESSAGE = "This page is from before PadSpan was updated. Reload the page, then press again. Nothing was changed."


def same_as_shown(shown: Any, what: Any, report: Any = None) -> None:
    """The one check every such press makes, before anything is written: refused ("changed", nothing done) unless what
    the press works out now is what the card showed (`shown`, the card's shown_token). A press with no `shown` at all
    comes from a page loaded before the presses sent it (the review of batch 2): refused the same way, in words that say
    to reload ("old_page"), as the panel's bar says when its page is older than PadSpan; so every command whose press
    asks this takes `shown` as optional, never as a required field Home Assistant would refuse in its own words.
    report(words): the caller's opt-in count of the refusal (refused_old_page, refused_changed: telemetry.SCAN_SHOWN_WORDS)."""
    if shown is None:
        if report is not None:
            report(["refused_old_page"])
        raise Refused("old_page", OLD_PAGE_MESSAGE)
    if not isinstance(shown, str) or shown != shown_token(what):
        if report is not None:
            report(["refused_changed"])
        raise Refused("changed", "What the card showed has changed since. Look at it again, then press again. Nothing was changed.")


def _placement(t: Any) -> dict[str, float] | None:
    if not isinstance(t, dict):
        return None
    return {k: float(t[k]) for k in ("origin_x_m", "origin_y_m", "rotation_rad", "scale_x_m", "scale_y_m", "shear_rad")
            if isinstance(t.get(k), (int, float)) and not isinstance(t.get(k), bool)}


def build_record(*, raw: bytes, parsed: dict[str, Any], frame: dict[str, Any], map_id: str, name: str, floor_id: str,
                 rooms: list[str], placement: dict | None, others: list[dict] | None = None) -> dict[str, Any]:
    """Pure (and off the event loop: it reads the whole file for its SHA-256). A scan's record as added (the module's
    words). `others`: a scan of several storeys' other storeys, each {id, name, n, elevation_m, walls [[a, b], ...] in
    the file's own metres}."""
    lv = next((x for x in _levels_said(parsed) if x["id"] == parsed.get("level")), None)
    rec: dict[str, Any] = {
        "id": "imp_" + os.urandom(4).hex(), "map_id": map_id, "at": _now(), "name": str(name or "")[:120], "file": parsed.get("file"),
        "app": app_of(raw, parsed), "sha": sha_of(raw), "floor_id": floor_id, "level": lv, "levels": _levels_said(parsed) if lv else [],
        "rooms": list(dict.fromkeys(str(r) for r in rooms or [] if r))[:12], "placement": _placement(placement),
        "size_m": [round(float(frame["across_m"]), 3), round(float(frame["down_m"]), 3)],
        "frame": {"turn_rad": round(float(frame.get("turn_rad") or 0.0), 6), "shift_m": [round(float(v), 4) for v in frame.get("shift_m") or (0.0, 0.0)],
                  **_world_of(parsed)},
        "outlines": [[[round(p[0] / frame["across_m"], 4), round(p[1] / frame["down_m"], 4)] for p in _thin(list(r["points_m"]), POINTS_MAX)]
                     for r in frame.get("rooms") or [] if len(r.get("points_m") or []) >= 3][:OUTLINES_MAX],
        "rescan_of": None, "corrected": [],
    }
    rec["s3"] = details_of(parsed, frame)
    day = day_of(raw)
    if day:
        rec["day"] = day
    if others:
        every = [(i, _frac_line(frame, _in_frame(frame, a), _in_frame(frame, b))) for i, o in enumerate(others) for a, b in o.get("walls") or []]
        kept = _longest(every, OTHER_WALLS_MAX, lambda e: math.dist(e[1][:2], e[1][2:]))
        rec["other_storeys"] = [{k: o.get(k) for k in ("id", "name", "n", "elevation_m")} | {"walls": [q for j, q in kept if j == i]}
                                for i, o in enumerate(others)]
    return rec


def _backfilled(m: dict, t: Any) -> dict[str, Any]:
    """A scan added before records were kept, read from its plan's record (as _snapshot copied it): its rooms' outlines
    stand for its walls."""
    sc = m.get("scan") or {}
    outlines = [[[float(p[0]), float(p[1])] for p in r.get("points") or []] for r in sc.get("rooms") or [] if len(r.get("points") or []) >= 3]
    walls = [[P[i - 1][0], P[i - 1][1], P[i][0], P[i][1]] for P in outlines for i in range(len(P))]
    placed = sc.get("placed") if isinstance(sc.get("placed"), dict) else {}
    pick = sc.get("room_pick")
    rooms = [pick] if isinstance(pick, str) else list(pick or []) or list(placed.get("rooms") or []) or ([placed["room"]] if placed.get("room") else [])
    return {"id": "old_" + str(m.get("id")), "map_id": m.get("id"), "at": None, "name": str(m.get("name") or ""), "file": sc.get("source"), "app": None,
            "sha": None, "floor_id": str(m.get("floor_id") or DEFAULT_FLOOR_ID), "level": None, "levels": [], "rooms": rooms,
            "placement": _placement(t), "walls": walls[:WALLS_MAX],
            "doors": [[q["a"][0], q["a"][1], q["b"][0], q["b"][1]] for q in sc.get("passages") or [] if q.get("a") and q.get("b")],
            "outlines": outlines[:OUTLINES_MAX], "rescan_of": None, "corrected": [], "backfilled": True}


def _scan_copy(sc: dict) -> dict[str, Any]:
    """What a scan plan with no record is read from (_backfilled), copied."""
    placed = sc.get("placed") if isinstance(sc.get("placed"), dict) else {}
    return {"rooms": [{"points": [[float(p[0]), float(p[1])] for p in r.get("points") or []]} for r in sc.get("rooms") or [] if isinstance(r, dict)],
            "passages": [{"a": list(q["a"][:2]), "b": list(q["b"][:2])} for q in sc.get("passages") or [] if isinstance(q, dict) and q.get("a") and q.get("b")],
            "placed": {"rooms": list(placed.get("rooms") or []), "room": placed.get("room")},
            "room_pick": copy.deepcopy(sc.get("room_pick")), "source": sc.get("source")}


_CACHE = "scan_place_cache"
_CACHE_LOCK = threading.Lock()
CACHE_MAX = 8               # places' models kept built: a card opened, Take, Keep and the upload's own read the same one


def _snapshot(hass: HomeAssistant, rooms: bool = False) -> dict[str, Any]:
    """On the event loop: everything the records and the places are read from, copied, so the work on them runs off the
    loop and never reads a store being changed (a record's details are written once and never edited: a shallow copy
    of it is its copy). {stored, places, maps {id: {kind, name, floor_id, fit, traced, lofts, scan}}, t {map id:
    placement}, cache, rooms? {name: {floor, points}}}."""
    ms, mdl, _fab = _stores(hass)
    hs = _hist(hass)
    stored = {k: dict(r) for k, r in _stored(hs).items()}
    have = {r.get("map_id") for r in stored.values()}
    maps: dict[str, dict] = {}
    t: dict[str, dict] = {}
    for m in ms.list_maps() if ms is not None else []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        sc = m.get("scan") if isinstance(m.get("scan"), dict) else {}
        placed = sc.get("placed") if isinstance(sc.get("placed"), dict) else {}
        rb = m.get("room_bounds") if isinstance(m.get("room_bounds"), dict) else {}
        maps[m["id"]] = {"id": m["id"], "kind": m.get("kind"), "name": str(m.get("name") or ""), "floor_id": str(m.get("floor_id") or DEFAULT_FLOOR_ID),
                         "fit": bool(placed.get("fit")), "traced": list(rb), "lofts": len(sc.get("lofts") or []),
                         "scan": _scan_copy(sc) if m.get("kind") == "scan" and m["id"] not in have else None}
        tr = mdl.map_transform(m["id"]) if mdl is not None else None
        if isinstance(tr, dict):
            t[m["id"]] = dict(tr)
    out = {"stored": stored, "places": copy.deepcopy((getattr(hs, "data", None) or {}).get(PLACES) or {}), "maps": maps, "t": t,
           "cache": hass.data.setdefault(DOMAIN, {}).setdefault(_CACHE, {})}
    if rooms and mdl is not None:
        out["rooms"] = {n: {"floor": str(g.get("floor_id") or DEFAULT_FLOOR_ID), "points": [[float(p[0]), float(p[1])] for p in g["points_m"]]}
                        for n, g in (mdl.room_geometry_m() or {}).items() if isinstance(g, dict) and isinstance(g.get("points_m"), list) and len(g["points_m"]) >= 3}
    return out


def _where_s(snap: dict, rec: dict) -> Any:
    """Where a record's scan stands now: its plan's placement; None for a record whose plan is gone (in_force: it
    stands nowhere, never at where it was added)."""
    t = snap["t"].get(rec.get("map_id")) if in_force(rec, snap["maps"]) else None
    return t if fabric_truth.placement_is_readable(t) else None


def _records_of(snap: dict) -> list[dict[str, Any]]:
    """Pure. Every scan's record, the oldest first: those kept, and one read from each scan plan that has none (each
    with its place: _linked)."""
    order = {mid: i for i, mid in enumerate(snap["maps"])}
    old = [_backfilled(m, snap["t"].get(mid)) for mid, m in snap["maps"].items() if m.get("kind") == "scan" and m.get("scan") is not None]
    # The ones read from their plans first, in the plans' order; then the kept ones as they were added (a stable sort by
    # their time keeps two added in the same second in that order).
    every = sorted(old, key=lambda r: order.get(r.get("map_id"), 10 ** 6)) + sorted(snap["stored"].values(), key=lambda r: str(r.get("at") or ""))
    for r in every:                                    # a scan read from its plan: its place, by the rule a new scan's is found
        if r.get("backfilled") and "place" not in r:
            hits = _linked(every, r, snap)
            places = list(dict.fromkeys(h.get("place") or h["id"] for h in hits))
            r["place"] = places[0] if places else r["id"]
            r["rescan_of"] = hits[-1]["id"] if hits else None
            for x in every:                            # places it joins become one (they were read the same way)
                if x is not r and x.get("backfilled") and x.get("place") in places[1:]:
                    x["place"] = r["place"]
    return every


def records(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every scan's record (copies), the oldest first. On the event loop, with the records' store loaded; their
    places read from their outlines are worked out here, so a caller with many scans of old runs _records_of on a
    _snapshot off the loop instead."""
    return _records_of(_snapshot(hass))


def _lines_m(rec: dict, t: Any, key: str = "walls", source: list | None = None) -> list[list[list[float]]]:
    """A record's lines (or `source`) in the house's metres, through placement `t`."""
    if not fabric_truth.placement_is_readable(t):
        return []
    out = []
    for q in source if source is not None else rec.get(key) or []:
        a, b = fabric_truth.placement_metres(t, q[0], q[1]), fabric_truth.placement_metres(t, q[2], q[3])
        out.append([[round(a[0], 3), round(a[1], 3)], [round(b[0], 3), round(b[1], 3)]])
    return out


def _outlines_m(rec: dict, t: Any) -> list[list[list[float]]]:
    if not fabric_truth.placement_is_readable(t):
        return []
    return [[[round(v, 3) for v in fabric_truth.placement_metres(t, p[0], p[1])] for p in P] for P in rec.get("outlines") or []]


# A drawing from another app, not a measurement: never a scan's older twin. Every kind plan_file_import reads but DXF
# (which a LiDAR scan may be exported as: OpenPlan3D), Spatial Context's layouts too (#108).
PLAN_FILES = ("easy_floorplan", "floorplanner", "spatial_context")


def _linked(every: list[dict], rec: dict, snap: dict) -> list[dict]:
    """Pure. Every scan before `rec` of the same room or floor, oldest first: on its floor, sharing a room, or with
    outlines covering each other (SAME_ROOM). All of them, not only the latest: a scan of a whole floor after a kitchen
    and a dining room scanned on their own joins both, and their places become one. Scans only: a plan file from
    another app is a drawing, and is no scan's older twin. Only records in force on both sides (in_force): a scan whose
    plan is gone is no older twin, and one whose plan is gone is a scan of no place."""
    if rec.get("file") in PLAN_FILES or not in_force(rec, snap["maps"]):
        return []
    mine = _outlines_m(rec, _where_s(snap, rec))
    out = []
    for r in every:
        if r is rec or r.get("id") == rec.get("id"):
            break
        if r.get("map_id") == rec.get("map_id") or r.get("floor_id") != rec.get("floor_id") or r.get("file") in PLAN_FILES \
                or not in_force(r, snap["maps"]):
            continue
        same = bool(set(r.get("rooms") or []) & set(rec.get("rooms") or []))
        if not same and mine:
            theirs = _outlines_m(r, _where_s(snap, r))
            same = any(_covers(A, B) >= SAME_ROOM for A in mine for B in theirs)
        if same:
            out.append(r)
    return out


def _report(hass: HomeAssistant, words: list[str]) -> None:
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in words:
            bump(hass, "scan_history:" + w)
    except Exception:  # noqa: BLE001 — the report never stops a scan or a press
        _quiet_error("scan_history:report")


def _keep_records(have: set, stored: dict[str, dict]) -> None:
    """At most RECORDS_MAX: the oldest of a plan since deleted go first, then the oldest."""
    if len(stored) <= RECORDS_MAX:
        return
    order = sorted(stored.values(), key=lambda r: (r.get("map_id") in have, str(r.get("at") or "")))
    for r in order[:len(stored) - RECORDS_MAX]:
        stored.pop(r["id"], None)


def _link_new(snap: dict, rid: str) -> tuple[list[dict], list[dict]]:
    """Pure: every record (the new one among them) and the earlier scans the new one is a scan of the place of."""
    every = _records_of(snap)
    rec = next(r for r in every if r["id"] == rid)
    return every, _linked(every, rec, snap)


async def async_record_import(hass: HomeAssistant, *, raw: bytes, parsed: dict[str, Any], frame: dict[str, Any], info: dict[str, Any],
                              placed: dict | None, pick: list[str] | None, floor_id: str, others: list[dict] | None = None) -> dict[str, Any]:
    """A scan's record, kept at its upload (ws_maps.ws_maps_scan_create), and the earlier scans of the same room or
    floor it is a new scan of: {rescan_of: {name, at} | None, arkit: how its own world sits in the house as placed now
    (arkit), or None}. Its place is built after the upload has replied (async_after_upload). Nothing in the house
    changes."""
    hs = await async_get_store(hass)
    ms, mdl, _fab = _stores(hass)
    rooms = list(pick or []) or list((placed or {}).get("rooms") or []) or ([placed["room"]] if (placed or {}).get("room") else [])
    t = mdl.map_transform(info["id"]) if mdl is not None else None
    rec = await hass.async_add_executor_job(functools.partial(
        build_record, raw=raw, parsed=parsed, frame=frame, map_id=info["id"], name=str(info.get("name") or ""), floor_id=floor_id,
        rooms=rooms, placement=dict(t) if isinstance(t, dict) else None, others=others))
    async with _lock(hass):
        snap = _snapshot(hass)
        snap["stored"][rec["id"]] = rec
        every, hits = await hass.async_add_executor_job(_link_new, snap, rec["id"])
        places = list(dict.fromkeys(h.get("place") or h["id"] for h in hits))
        pid = places[0] if places else rec["id"]
        rec["place"], rec["rescan_of"] = pid, (hits[-1]["id"] if hits else None)
        stored = hs.data.setdefault(KEY, {})
        # The place's scans read from their plans are kept, so the place outlives their plans; places the new scan joins
        # become one (each scan's answers, kept by scan and by the known detail's own name, go with it).
        for r in every:
            if r["id"] != rec["id"] and (r.get("place") or r["id"]) in places:
                live = stored.get(r["id"])
                if live is None or (live.get("place") or live["id"]) != pid:
                    stored[r["id"]] = {**(live or r), "place": pid}
        dec = hs.data.setdefault(PLACES, {})
        for q in places[1:]:
            joined = dec.pop(q, None) or {}
            mine = dec.setdefault(pid, {})
            for k in ("dropped", "accepted", "kept"):
                if joined.get(k):
                    dec[pid] = mine = {**mine, k: list(dict.fromkeys([*(mine.get(k) or []), *joined[k]]))}
        stored[rec["id"]] = rec
        _keep_records({m.get("id") for m in (ms.list_maps() if ms is not None else [])}, stored)
        await hs.async_save()
    _report(hass, ["record"])
    old = hits[-1] if hits else None
    return {"rescan_of": {"name": old.get("name"), "at": old.get("at")} if old else None, "arkit": arkit(rec, t)}


async def async_after_upload(hass: HomeAssistant, info: dict[str, Any], frame: dict[str, Any]) -> None:
    """After the upload has replied (ws_maps.ws_maps_scan_create): a later scan of a place, its place built off the
    event loop (and kept for its card), what it added counted, and the lofts the place's scans show together laid on
    its own plan's record where they show more than any of them alone. Nothing in the house changes."""
    try:
        snap = _snapshot(hass)
        rec = next((r for r in snap["stored"].values() if r.get("map_id") == info["id"]), None)
        if rec is None or not rec.get("rescan_of"):
            return
        words, lofts = await hass.async_add_executor_job(_built_on, snap, rec["id"], frame)
        if lofts:
            ms = _stores(hass)[0]
            m = ms.get_map(info["id"]) if ms is not None else None
            if m is not None:
                m.setdefault("scan", {}).update(lofts)
                await ms.store.async_save(ms.data)
        _report(hass, words)
    except Exception:  # noqa: BLE001 — the scan is kept either way; only its place's sum is not said
        _quiet_error("scan_history:place")


def _built_on(snap: dict, rid: str, frame: dict) -> tuple[list[str], dict | None]:
    """Pure (off the loop). A later scan of a place, at its upload: what it added to the place (the usage report's
    words), and the lofts the place's scans show together laid on this scan's record where they show more than any of
    them does alone (its card offers them, scan_lofts.py)."""
    every = _records_of(snap)
    rec = next(r for r in every if r["id"] == rid)
    model = place_model(snap, rec, every)
    row = next((x for x in model["scans"] if x["id"] == rec["id"]), {})
    n = sum(1 for x in model["scans"] if not x["dropped"])
    words = ["rescan", "place_2" if n == 2 else "place_3_5" if n <= 5 else "place_6up"]
    if row.get("same_capture_as"):
        words.append("same_capture")
    if row.get("left_out"):
        words.append({"apart": "left_out_apart", "not_lined_up": "left_out_not_lined_up"}[row["left_out"]])
    words += [f"added_{k}" for k in ("walls", "tops", "openings", "stairs", "furniture", "floors") if (row.get("added") or {}).get(k)]
    lofts = None
    try:
        from . import loft_finder as LF  # noqa: PLC0415
        from . import scan_lofts as SL  # noqa: PLC0415
        t = snap["t"].get(rec["map_id"])
        move = model["moves"].get(rec["id"])
        together = combined_heights(model)
        # Offered only where the scans together show more lofts than any of them alone (each scan's own card offers its own).
        alone = max([(snap["maps"].get(r.get("map_id")) or {}).get("lofts") or 0 for r in _place_scans(rec, every, snap["maps"])[1]] + [0])
        if move is None or not fabric_truth.placement_is_readable(t) or len(LF.find_lofts(together)["lofts"]) <= alone:
            return words, None
        # The place's heights in this scan's own metres (laid back off the model, then off its placement), so the lofts'
        # own reader (scan_lofts.scan_record) puts them on its picture as it does a scan's own.
        back = (-move[0], [move[1][0] + move[2][0], move[1][1] + move[2][1]], [-move[2][0], -move[2][1]])
        own = lambda p: _file_m(frame, _to_frac(t, moved(p, *back)))  # noqa: E731
        mine = {"walls": [{**w, "a_m": own(w["a_m"]), "b_m": own(w["b_m"])} for w in together["walls"]],
                "doors": [{**d, "a_m": own(d["a_m"]), "b_m": own(d["b_m"])} for d in together["doors"]],
                "floors": [{**f, "points_m": [own(p) for p in f["points_m"]]} for f in together["floors"]],
                "objects": [{**o, "points_m": [own(p) for p in o["points_m"]]} for o in together["objects"]],
                "sections": [{**x, "center_m": own(x["center_m"])} for x in together["sections"]]}
        got = SL.scan_record({"scan3d": mine}, frame)
        if got.get("lofts"):
            lofts = {**got, "lofts_from": n, "lofts_pose": SL.pose(t)}
            words.append("added_lofts")
    except Exception:  # noqa: BLE001 — the scan's own lofts stand
        _quiet_error("scan_history:place_lofts")
    return words, lofts


def _file_m(frame: dict, f: Any) -> list[float]:
    """A fraction of a scan's picture back in the file's own metres (the inverse of _fp)."""
    x, y = float(f[0]) * float(frame["across_m"]), float(f[1]) * float(frame["down_m"])
    t, (x0, y0) = float(frame.get("turn_rad") or 0.0), frame.get("shift_m") or (0.0, 0.0)
    c, s = math.cos(-t), math.sin(-t)
    return [round((x + x0) * c - (y + y0) * s, 3), round((x + x0) * s + (y + y0) * c, 3)]


def _ledger_rows(mdl: Any, ms: Any, map_id: str) -> list[dict[str, Any]]:
    """The plans corrected from this scan now (scan_correct's ledger): [{map_id, plan, at}]."""
    from .scan_correct import LEDGER  # noqa: PLC0415
    out = []
    for pid, led in ((mdl.data.get(LEDGER) or {}) if mdl is not None else {}).items():
        if not isinstance(led, dict) or led.get("with"):
            continue
        rows = led.get("rooms") if isinstance(led.get("rooms"), list) else []
        # A plan's own correction names its scan (scan_id); a whole floor's names it as floor_scan (scan_correct._apply_floor).
        if map_id in (led.get("scan_id"), led.get("floor_scan")) or any(isinstance(r, dict) and r.get("scan_id") == map_id and r.get("used", True) for r in rows):
            for q in [pid, *[p for p in ((led.get("floor") or {}).get("plans") or []) if p != pid]]:
                out.append({"map_id": q, "plan": str((ms.get_map(q) or {}).get("name") or ""), "at": led.get("at")})
    return out


def _synced(mdl: Any, ms: Any, rec: dict) -> list | None:
    """The record's corrections brought up to date: each made now "made", one it had no longer the last "not_last"
    (undone, or the plan corrected again since). The new list where it changed, else None."""
    now = _ledger_rows(mdl, ms, rec.get("map_id"))
    key = lambda r: (r.get("map_id"), r.get("at"))  # noqa: E731
    was = {key(r): r for r in rec.get("corrected") or [] if isinstance(r, dict)}
    out = [{**r, "state": "made"} for r in now] + [{**r, "state": "not_last"} for k, r in was.items() if k not in {key(n) for n in now}]
    out.sort(key=lambda r: str(r.get("at") or ""))
    return out[-12:] if out != rec.get("corrected") else None


def summary(rec: dict, every: list[dict], corrected: list | None, gone: bool, places: dict[str, int]) -> dict[str, Any]:
    """A record as a Library row shows it (`corrected`: a record read from its plan's, read now; `gone`: its older scan's
    plan deleted; `places`: how many scans each place has)."""
    old = next((r for r in every if r.get("id") == rec.get("rescan_of")), None)
    prop = (rec.get("proposal") or {}).get("rooms") or {}
    return {"map_id": rec.get("map_id"), "at": rec.get("at"), "file": rec.get("file"), "app": rec.get("app"), "level": rec.get("level"),
            "backfilled": bool(rec.get("backfilled")),
            "corrected": [{k: r.get(k) for k in ("plan", "at", "state")} for r in (rec.get("corrected") if corrected is None else corrected) or []],
            "rescan_of": {"name": old.get("name"), "at": old.get("at"), "gone": gone} if old else None,
            "answered": sorted(n for n, v in prop.items() if isinstance(v, dict) and v.get("state") in ("taken", "kept_drawn")),
            "place_scans": places.get(rec.get("place") or rec["id"], 1)}


async def history(hass: HomeAssistant) -> dict[str, Any]:
    """Every scan plan's record as its Library row shows it, {map_id: summary}; the corrections read again."""
    ms, mdl, _fab = _stores(hass)
    if ms is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    hs = await async_get_store(hass)
    stored = _stored(hs)
    changed = False
    for rid, rec in list(stored.items()):
        new = _synced(mdl, ms, rec)
        if new is not None:
            stored[rid] = {**rec, "corrected": new}
            changed = True
    if changed:
        await hs.async_save()
    every = await hass.async_add_executor_job(_records_of, _snapshot(hass))
    have = {m.get("id") for m in ms.list_maps()}
    places: dict[str, int] = {}
    for r in every:
        if in_force(r, have):                          # a place's scans on the house (in_force); one whose plan is gone is history
            places[r.get("place") or r["id"]] = places.get(r.get("place") or r["id"], 0) + 1
    by_id = {r["id"]: r for r in every}
    out = {}
    for r in every:
        if not in_force(r, have):
            continue
        old = by_id.get(r.get("rescan_of"))
        out[r["map_id"]] = summary(r, every, _ledger_rows(mdl, ms, r.get("map_id")) if r.get("backfilled") else None,
                                   bool(old) and old.get("map_id") not in have, places)
    return {"ok": True, "scans": out}


# ══ The place: every scan of it built on the ones before (the owner, 2026-12-21: "every lidar scan of the same place
# will have a different set of details, make sure they build on each other") ══════════════════════════════════════
# A place is a room, an open area or a floor: the scans of it are the ones _linked links (on its floor, sharing a room
# or covering one another; a scan joining two places makes them one), each record carrying its place's id (the first
# scan's). Its model is built, oldest scan first, from every scan not left out (`dropped`), by one method for every
# detail:
#   line up   each scan is laid on the walls already known (fit_lines: walls, with doors to say where walls alone could
#             slide; furniture never), the house's coordinates fixed: the first scan lies where it was placed. A scan
#             placed by its upload, or lined up by hand since (its placement no longer the one it came with), is
#             looked for near where it stands; one placed by neither, wide (REG_GLOBAL, each quarter turn). It is
#             lined up when most of what it and the place share lies on the other (REG_MIN of the smaller side, where
#             they meet: a whole floor after a room lines up on that room). One that won't line up is LEFT OUT of the
#             place and its card says so (never merged where it happens to stand); one that meets nothing known yet is
#             tried again once the scans after it are in
#   match     each detail joins the one already known that is the same by its geometry (RoomPlan's ids differ between
#             scans): a wall along a known wall within WALL_MOVED_M (a wall's thickness), a door or window of the
#             same kind within DOOR_SAME_M, an object of the same kind within OBJECT_SAME_M, a floor surface at the same
#             height covering the same ground, a room label of the same word within LABEL_SAME_M
#   build     a detail nobody saw before is added (nothing seen before is lost because a later scan missed it); one
#             seen again is confirmed, and keeps the most each scan saw of it (the highest wall top and its profile:
#             a scan that looked up saw more; the longest stretch of a wall). A wall beside a known one, further than
#             WALL_MOVED_M from it, is another wall (a closet's front, a wall built in front of one) where this scan
#             sees the known one too, or could not have seen it (behind the new one): added, both kept
#   differ    a wall beside a known one where this scan should have seen the known one, in the space it scanned, and
#             doesn't, has moved: a CHANGE, one per known wall (the pieces of this scan's wall along it together). A
#             piece of furniture or a stair of the same kind found elsewhere while its old place went unseen is a
#             change too: shown to the owner, never merged on its own. Accepted, the later one wins (for furniture,
#             once the owner has seen it); kept, the model keeps what it had. A change is named by the known detail's
#             own name (the scan that first saw it and its place in that scan's record) and the later scan's, so an
#             answer stays with that detail whatever is left out, put back or pruned since
#   sessions  two files of one capture (a DXF and the RoomPlan JSON exported from the same OpenPlan3D scan) are one
#             scan, not two that agree: after lining up their walls coincide to SAME_CAPTURE_M nearly everywhere (two
#             separate captures never do: a phone scan repeats to about 5 cm), with the same wall length, and no day
#             either file says differs. A detail's confidence counts captures, not files
# What is built on the model: the lofts (loft_finder.find_lofts over the place's combined heights, as one scan's are
# read; a loft seen partly in two scans is found from both) and each room's outline offered (every lined-up scan's
# outline of that room together, laid on the model: a later scan that missed an alcove doesn't shrink the room). A
# place's model is built once for the same records, placements and answers (CACHE_MAX kept), off the event loop. The
# opt-in report counts scans per place in bands, details a later scan added, changes shown and answered, scans left out
# or put back.
REG_MIN = 0.55              # lined up: more than half of what the scan and the place share lies on the other (and a margin)
REG_GLOBAL = (math.radians(6), 3.0)   # a scan not placed by its upload: looked for this far round each quarter turn
REG_LOCAL = (math.radians(4), 1.0)    # ...one placed (by its upload or by hand): this far from where it stands
REG_TURN_ASK = REG_LOCAL[0]           # a line-up turning a scan more than a placement's own uncertainty is asked first
FLIP = math.radians(45)               # ...and one of a quarter turn or more is a flip: said whether a door confirms it
TURN_SHOWN_DEG = 0.05                 # "Take it, turned" goes ahead only on the turn the owner was shown (the card's own
                                      # rounding, 0.1 degree): a line-up that turns it otherwise now is asked again
HAND_SAME_M = 0.002                   # a scan's placement within this of where it was added (at every corner of its
                                      # picture) is still that one: the stores' rounding, never a hand's nudge (as
                                      # floor_stack.POSE_SAME for the lofts' gate); further is a line-up since
SAME_CAPTURE_M = 0.01       # two files of one capture: their walls this near one another, lined up ...
SAME_CAPTURE_SHARE = 0.95   # ... along this share of their length, and the same total length within 1 %
OBJECT_SAME_M = 0.6         # an object of the same kind this near is the same (a chair nudged is still that chair)
OBJECT_MOVED_M = 4.0        # ...and one of the kind found this far or nearer, its old place unseen, has moved
LABEL_SAME_M = 1.5
FLOOR_SAME_M = 0.2
PLACES = "scan_places"      # the records' store: {place id: {dropped: [record ids], accepted: [change keys], kept: [change keys]}}


def _find(every: list[dict], map_id: str, plans: Any) -> dict:
    """A scan plan's record in force (in_force): a deleted plan's is no scan to answer for."""
    rec = next((r for r in reversed(every) if r.get("map_id") == map_id and in_force(r, plans)), None)
    if rec is None:
        raise Refused("no_record", "That room scan isn't there any more.")
    return rec


def _starts(known: list, walls: list, placed: bool) -> tuple[list, float, float]:
    """Where to look for a scan's line-up: where it stands (placed by its upload or by hand); else each quarter turn of
    its walls' main direction onto the known walls', its middle on theirs."""
    starts = [(0.0, (0.0, 0.0))]
    if placed:
        return starts, REG_LOCAL[0], REG_LOCAL[1]
    mid = lambda L: (sum((a[0] + b[0]) / 2 for a, b in L) / len(L), sum((a[1] + b[1]) / 2 for a, b in L) / len(L))  # noqa: E731
    (ox, oy), (nx, ny) = mid(known), mid(walls)
    # _main_turn lays a set of lines' main direction on the axes: a scan's turned onto the known walls' is the
    # difference of the two, at each quarter turn.
    base = RP._main_turn([(tuple(a[:2]), tuple(b[:2])) for a, b in walls]) - RP._main_turn([(tuple(a[:2]), tuple(b[:2])) for a, b in known])  # noqa: SLF001
    starts += [(wrap(base + k * math.pi / 2), (ox - nx, oy - ny)) for k in range(4)]
    return starts, REG_GLOBAL[0], REG_GLOBAL[1]


def _house_details(rec: dict, t: Any) -> dict[str, list]:
    """A record's details in the house's metres through placement `t`, each with its place in the record (`i`), and its
    rooms' outlines (what the scan saw the inside of). A record from before details were kept: its walls, doors and
    outlines only."""
    if not fabric_truth.placement_is_readable(t):
        return {}
    at = lambda f: [round(v, 3) for v in fabric_truth.placement_metres(t, float(f[0]), float(f[1]))]  # noqa: E731
    line = lambda q: [at(q[:2]), at(q[2:4])]  # noqa: E731
    outlines = [{"poly": [at(p) for p in P]} for P in rec.get("outlines") or [] if len(P) >= 3]
    d = rec.get("s3") if isinstance(rec.get("s3"), dict) else None
    if d is None:
        return {"walls": [{"line": line(q), "i": n} for n, q in enumerate(rec.get("walls") or [])],
                "openings": [{"line": line(q), "kind": "door"} for q in rec.get("doors") or []], "outlines": outlines}
    return {"walls": [{"line": line(w["w"]), "i": n, **{k: w[k] for k in ("foot", "top", "profile") if w.get(k) is not None}} for n, w in enumerate(d.get("walls") or [])],
            "doors": [{"line": line(x["w"]), "foot": x.get("foot"), "top": x.get("top")} for x in d.get("doors") or []],
            "openings": [{"line": line(x["w"]), **{k: x[k] for k in ("kind", "sill", "head") if x.get(k) is not None}} for x in d.get("openings") or []],
            "floors": [{"poly": [at(q) for q in x["p"]], "h": x.get("h")} for x in d.get("floors") or [] if len(x.get("p") or []) >= 3],
            "objects": [{"c": x.get("c"), "poly": [at(q) for q in x["p"]], "b": x.get("b"), "h": x.get("h"), "i": n} for n, x in enumerate(d.get("objects") or [])
                        if len(x.get("p") or []) >= 3],
            "sections": [{"l": x.get("l"), "at": at(x["at"])} for x in d.get("sections") or [] if x.get("l")], "outlines": outlines}


def _move_details(d: dict, move: tuple) -> dict:
    mv = lambda p: moved(p, *move)  # noqa: E731
    out = {}
    for k, items in d.items():
        out[k] = []
        for x in items:
            y = dict(x)
            if "line" in y:
                y["line"] = [mv(y["line"][0]), mv(y["line"][1])]
            if "poly" in y:
                y["poly"] = [mv(p) for p in y["poly"]]
            if "at" in y:
                y["at"] = mv(y["at"])
            out[k].append(y)
    return out


def _mid(q: Any) -> tuple[float, float]:
    return ((q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2)


def _centre(P: list) -> tuple[float, float]:
    return (sum(p[0] for p in P) / len(P), sum(p[1] for p in P) / len(P))


def _same_capture(A: list, B: list) -> bool:
    """Two scans' walls (lined up) of one capture: the same length within 1 %, and B's lying within SAME_CAPTURE_M of A's
    along SAME_CAPTURE_SHARE of it."""
    la, lb = sum(math.dist(*q) for q in A), sum(math.dist(*q) for q in B)
    if not A or not B or abs(la - lb) > 0.01 * max(la, lb):
        return False
    near = _Near([(tuple(a), tuple(b)) for a, b in A], 0.1)
    pts = RP._samples([(tuple(a), tuple(b)) for a, b in B], 0.05)  # noqa: SLF001
    return sum(1 for x, y in pts if near.dist(x, y) <= SAME_CAPTURE_M) >= SAME_CAPTURE_SHARE * len(pts)


def _extend(line: list, other: list) -> list:
    """A wall's line stretched along itself to take in another's stretch of it (each scan may see more of a wall)."""
    a, b = line
    ux, uy, ln = _unit(a, b)
    ts = [0.0, ln] + [(p[0] - a[0]) * ux + (p[1] - a[1]) * uy for p in other]
    lo, hi = min(ts), max(ts)
    return [[round(a[0] + ux * lo, 3), round(a[1] + uy * lo, 3)], [round(a[0] + ux * hi, 3), round(a[1] + uy * hi, 3)]]


def _on_line(K: list, lines: list) -> bool:
    """One of `lines` lies along K (_match's rule) within WALL_MOVED_M: this scan sees that wall too."""
    m = _match(K, lines)
    return m is not None and abs(m[1]) <= WALL_MOVED_M


def _should_see(d: dict, K: list, w: list) -> bool:
    """Whether a scan should have seen the known wall K where its own wall w runs beside it: the point of K across from
    w's middle lies in the space the scan saw (inside its rooms' outlines; a scan with none, inside its walls' extent
    pulled in by WALL_MOVED_M). Behind w, outside what the scan saw, K can't be seen, so its absence says nothing."""
    a, b = K
    ux, uy, ln = _unit(a, b)
    if ln <= 0:
        return False
    m = _mid(w)
    tt = min(ln, max(0.0, (m[0] - a[0]) * ux + (m[1] - a[1]) * uy))
    p = [a[0] + ux * tt, a[1] + uy * tt]
    polys = [o["poly"] for o in d.get("outlines") or [] if len(o.get("poly") or []) >= 3]
    if polys:
        return any(RP._inside(p, P) for P in polys)  # noqa: SLF001
    here = [q for x in d.get("walls") or [] for q in x["line"]]
    e = WALL_MOVED_M
    return bool(here) and min(q[0] for q in here) + e < p[0] < max(q[0] for q in here) - e and min(q[1] for q in here) + e < p[1] < max(q[1] for q in here) - e


def build_place(scans: list[dict], decisions: dict | None = None) -> dict[str, Any]:
    """Pure. A place's model from its scans, oldest first (the section's words): each scan {id, name, at, app, file, day,
    placed (False, or "upload" / "hand": placed by its upload, or lined up by hand since), dropped, details (in the
    house's metres through its placement: _house_details)}. `decisions` {accepted, kept}: change keys the owner
    answered. {scans [{id, lined_up, left_out?, moved_m, turn_deg, shift_m, ask, flip, doors, same_capture_as, added
    {kind: n}, confirmed {kind: n}, dropped}], walls, openings, objects, floors, sections (each detail {..., uid,
    seen_by [scan ids], captures (how many captures saw it)}), changes [{key, kind, scan, a, b, by_m?, to?}], answered
    (the same, with answer accepted | kept), moves {scan id: (turn, about, shift)} (a scan left out has none)}."""
    dec = decisions or {}
    accepted, kept = set(dec.get("accepted") or []), set(dec.get("kept") or [])
    model: dict[str, list] = {"walls": [], "openings": [], "objects": [], "floors": [], "sections": [], "doors": []}
    rows, changes, answered, moves, lined_walls, capture = [], [], [], {}, {}, {}

    def say(c: dict) -> None:
        if c["key"] in accepted:
            answered.append({**c, "answer": "accepted"})
        elif c["key"] in kept:
            answered.append({**c, "answer": "kept"})
        else:
            changes.append(c)

    def line_up(sc: dict, row: dict) -> tuple | None:
        """Where this scan lies on what the place knows: (turn, about, shift), or None (left out, row says why)."""
        d = sc["details"]
        walls = [w["line"] for w in d["walls"]]
        known = [w["line"] for w in model["walls"]]
        marks = lambda items: [_mid(x["line"]) for x in items if x.get("kind", "door") != "window"]  # noqa: E731
        fm, mm = marks(model["openings"]), marks(d.get("openings") or [])
        placed = sc.get("placed")
        starts, tm, sm = _starts(known, walls, bool(placed))
        fit = fit_lines(known, walls, turn_max=tm, shift_max=sm, starts=starts, fixed_marks=fm, moving_marks=mm)
        if placed == "upload" and (fit is None or fit["overlap"] < REG_MIN) and not (fit and fit["apart"]):
            # Placed by its upload, and not lined up near there: looked for wide (doors and all). One lined up by hand
            # is never: the owner's line-up stands.
            s2, tm2, sm2 = _starts(known, walls, False)
            wide = fit_lines(known, walls, turn_max=tm2, shift_max=sm2, starts=s2, fixed_marks=fm, moving_marks=mm)
            fit = wide if wide and (fit is None or wide["overlap"] > fit["overlap"]) else fit
        if fit is None or fit["apart"] or fit["overlap"] < REG_MIN:
            row["left_out"] = "apart" if fit and fit["apart"] else "not_lined_up"
            return None
        move = (fit["turn"], tuple(fit["about"]), tuple(fit["shift"]))
        row.update(overlap=fit["overlap"], doors=fit["doors"], turn_deg=round(math.degrees(fit["turn"]), 1),
                   shift_m=round(math.hypot(*fit["shift"]), 2), moved_m=round(max((math.dist(p, moved(p, *move)) for q in walls for p in q), default=0.0), 2),
                   ask=abs(fit["turn"]) > REG_TURN_ASK + 1e-6, flip=abs(fit["turn"]) >= FLIP)
        return move

    def merge(sc: dict, row: dict, move: tuple) -> None:
        moves[sc["id"]] = move
        row["lined_up"] = True
        row.pop("left_out", None)
        d = _move_details(sc["details"], move)
        mine = [w["line"] for w in d["walls"]]
        lined_walls[sc["id"]] = mine
        # One capture exported twice: counted once.
        twin = next((o for o, L in lined_walls.items() if o != sc["id"] and capture.get(o, o) == o and _same_capture(L, mine)
                     and not (sc.get("day") and next((x.get("day") for x in scans if x["id"] == o), None) not in (None, sc.get("day")))), None)
        capture[sc["id"]] = twin or sc["id"]
        if twin:
            row["same_capture_as"] = twin
        cap = capture[sc["id"]]

        def note(item: dict, kind: str, new: bool) -> None:
            item.setdefault("seen_by", []).append(sc["id"])
            item.setdefault("captures", set()).add(cap)
            (row["added"] if new else row["confirmed"])[kind] = (row["added"] if new else row["confirmed"]).get(kind, 0) + 1

        # Each detail is matched with what the scans before saw, never with this scan's own (two walls of one scan side
        # by side, or two chairs, stay two).
        before = {k: len(v) for k, v in model.items()}
        known = [x["line"] for x in model["walls"][:before["walls"]]]

        def add_wall(w: dict, n: int) -> None:
            model["walls"].append({**w, "line": [list(w["line"][0]), list(w["line"][1])], "uid": f"{sc['id']}#{w.get('i', n)}"})
            model["walls"][-1].pop("i", None)
            note(model["walls"][-1], "walls", True)
            if w.get("profile"):
                row["added"]["tops"] = row["added"].get("tops", 0) + 1

        # Walls: along a known wall (the same), beside one (another wall, or that wall moved), or nowhere near (new).
        off_known: dict[int, list] = {}
        for n, w in enumerate(d["walls"]):
            a, b = w["line"]
            if math.dist(a, b) < 0.4:
                continue
            m = _match((a, b), known)
            if m is None:
                add_wall(w, n)
                continue
            known_w = model["walls"][m[0]]
            if abs(m[1]) > WALL_MOVED_M:
                if _on_line(known_w["line"], mine) or not _should_see(d, known_w["line"], w["line"]):
                    add_wall(w, n)                         # another wall beside it (the known one seen too, or hidden)
                else:
                    off_known.setdefault(m[0], []).append((w, m[1]))
                continue
            known_w["line"] = _extend(known_w["line"], [a, b])
            if w.get("foot") is not None:
                known_w["foot"] = w["foot"] if known_w.get("foot") is None else min(known_w["foot"], w["foot"])
            if w.get("top") is not None and (known_w.get("top") is None or w["top"] > known_w["top"] + 0.05):
                had = known_w.get("top") is not None
                known_w["top"] = w["top"]                  # a scan that looked up saw more of it
                if w.get("profile"):
                    known_w["profile"] = w["profile"]
                if had or w.get("profile"):
                    row["added"]["tops"] = row["added"].get("tops", 0) + 1
            note(known_w, "walls", False)
        # A known wall this scan should have seen and has beside it instead: moved. One change per known wall, this
        # scan's pieces along it together.
        for j, pieces in off_known.items():
            known_w = model["walls"][j]
            to = [list(pieces[0][0]["line"][0]), list(pieces[0][0]["line"][1])]
            for w, _off in pieces[1:]:
                to = _extend(to, w["line"])
            c = {"key": f"wall:{known_w['uid']}:{sc['id']}", "kind": "wall_moved", "scan": sc["id"], "a": known_w["line"][0], "b": known_w["line"][1],
                 "to": to, "by_m": round(max(abs(o) for _w, o in pieces), 2)}
            say(c)
            if c["key"] in accepted:                       # the owner took the later wall: it stands where this scan has it
                known_w["line"] = to
                for w, _off in pieces:
                    for k in ("foot", "top", "profile"):
                        if w.get(k) is not None:
                            known_w[k] = w[k]
                note(known_w, "walls", False)
        # Doors, windows and openings; the scan's raised doors with their feet (the lofts read them).
        for key_, kind in (("openings", "openings"), ("doors", "doors")):
            for o in d.get(key_) or []:
                grp = lambda x: "window" if x.get("kind") == "window" else "door"  # noqa: E731
                hit = next((x for x in model[key_][:before[key_]] if grp(x) == grp(o) and math.dist(_mid(x["line"]), _mid(o["line"])) <= DOOR_SAME_M), None)
                if hit is None:
                    model[key_].append(dict(o))
                    note(model[key_][-1], kind, True)
                else:
                    for k in ("sill", "head", "foot", "top"):
                        if hit.get(k) is None and o.get(k) is not None:
                            hit[k] = o[k]
                    note(hit, kind, False)
        # Objects: furniture and stairs, by kind and place; one of a kind found elsewhere while its old place went
        # unseen has moved (a change: the later place wins once the owner has seen it). What this scan saw is its walls
        # as lined up.
        here = [p for q in mine for p in q]
        box = (min(p[0] for p in here), max(p[0] for p in here), min(p[1] for p in here), max(p[1] for p in here)) if here else None
        seen_now: set[int] = set()
        news = []
        prior = before["objects"]
        for n, o in enumerate(d.get("objects") or []):
            c = _centre(o["poly"])
            i = next((k for k, x in enumerate(model["objects"][:prior]) if x.get("c") == o.get("c") and k not in seen_now
                      and math.dist(_centre(x["poly"]), c) <= OBJECT_SAME_M), None)
            if i is None:
                news.append((n, o))
            else:
                seen_now.add(i)
                hit = model["objects"][i]
                for k in ("b", "h"):
                    if hit.get(k) is None and o.get(k) is not None:
                        hit[k] = o[k]
                note(hit, "stairs" if o.get("c") == "stairs" else "furniture", False)
        for n, o in news:
            c = _centre(o["poly"])
            gone = [k for k, x in enumerate(model["objects"][:prior]) if x.get("c") == o.get("c") and k not in seen_now and box
                    and box[0] <= _centre(x["poly"])[0] <= box[1] and box[2] <= _centre(x["poly"])[1] <= box[3]
                    and math.dist(_centre(x["poly"]), c) <= OBJECT_MOVED_M]
            if gone and o.get("c"):
                k = min(gone, key=lambda k: math.dist(_centre(model["objects"][k]["poly"]), c))
                seen_now.add(k)
                was = model["objects"][k]
                ch = {"key": f"object:{was['uid']}:{sc['id']}", "kind": "stairs_moved" if o.get("c") == "stairs" else "furniture_moved",
                      "scan": sc["id"], "what": o.get("c"), "a": list(_centre(was["poly"])), "b": list(c)}
                say(ch)
                if ch["key"] in accepted:
                    was.update({q: o[q] for q in ("poly", "b", "h") if o.get(q) is not None})
                    note(was, "stairs" if o.get("c") == "stairs" else "furniture", False)
                continue
            model["objects"].append({**o, "uid": f"{sc['id']}#{o.get('i', n)}"})
            model["objects"][-1].pop("i", None)
            note(model["objects"][-1], "stairs" if o.get("c") == "stairs" else "furniture", True)
        # Floor surfaces (a loft's own floor among them) and the room labels.
        for f in d.get("floors") or []:
            hit = next((x for x in model["floors"][:before["floors"]] if x.get("h") is not None and f.get("h") is not None and abs(x["h"] - f["h"]) <= FLOOR_SAME_M
                        and _covers(x["poly"], f["poly"]) >= SAME_ROOM), None)
            if hit is None:
                model["floors"].append(dict(f))
                note(model["floors"][-1], "floors", True)
            else:
                if _area(f["poly"]) > _area(hit["poly"]):
                    hit["poly"] = f["poly"]                # the more of it seen
                note(hit, "floors", False)
        for x in d.get("sections") or []:
            hit = next((y for y in model["sections"][:before["sections"]] if y["l"] == x["l"] and math.dist(y["at"], x["at"]) <= LABEL_SAME_M), None)
            if hit is None:
                model["sections"].append(dict(x))
                note(model["sections"][-1], "labels", True)
            else:
                note(hit, "labels", False)

    todo = []
    for sc in scans:
        row: dict[str, Any] = {"id": sc["id"], "name": sc.get("name"), "at": sc.get("at"), "app": sc.get("app"), "file": sc.get("file"),
                               "dropped": bool(sc.get("dropped")), "added": {}, "confirmed": {}, "lined_up": False}
        rows.append(row)
        if not row["dropped"] and (sc.get("details") or {}).get("walls"):
            todo.append((sc, row))
    # The first scan lies where it was placed; each after it is lined up on what is known by then. One that meets
    # nothing known yet is tried again after the rest (a whole floor's scan may join it to the others).
    while todo:
        waiting = []
        for sc, row in todo:
            move = (0.0, (0.0, 0.0), (0.0, 0.0)) if not model["walls"] else line_up(sc, row)
            if move is None:
                waiting.append((sc, row))
                continue
            row.update({k: v for k, v in (("moved_m", 0.0), ("turn_deg", 0.0), ("shift_m", 0.0)) if k not in row})
            merge(sc, row, move)
        if len(waiting) == len(todo) or not any(r.get("left_out") == "apart" for _s, r in waiting):
            break
        todo = waiting
    for k in model:
        for x in model[k]:
            x["captures"] = len(x.get("captures") or ())
    return {"scans": rows, **model, "changes": changes, "answered": answered, "moves": moves, "capture": capture}


def combined_heights(model: dict) -> dict[str, Any]:
    """The place's details as one scan's heights (roomplan_import's scan3d, in the house's metres): the loft finder's own
    input, so it reads every scan of the place together."""
    return {"walls": [{"a_m": w["line"][0], "b_m": w["line"][1], "foot_m": w["foot"], "top_m": w["top"],
                       **({"profile": w["profile"]} if w.get("profile") else {})} for w in model["walls"]
                      if w.get("foot") is not None and w.get("top") is not None],
            "doors": [{"a_m": x["line"][0], "b_m": x["line"][1], "foot_m": x["foot"], "top_m": x["top"]} for x in model["doors"]
                      if x.get("foot") is not None and x.get("top") is not None],
            "floors": [{"points_m": f["poly"], "height_m": f["h"]} for f in model["floors"] if f.get("h") is not None],
            "objects": [{"category": o.get("c") or "unknown", "points_m": o["poly"], "base_m": o["b"], "height_m": o["h"]} for o in model["objects"]
                        if o.get("b") is not None and o.get("h") is not None],
            "sections": [{"label": x["l"], "center_m": x["at"]} for x in model["sections"]]}


def _place_scans(rec: dict, every: list[dict], plans: Any) -> tuple[str, list[dict]]:
    """A record's place id and its scans in force (in_force), oldest first: the place's oldest scan still on the house
    lies where it is placed, and each later one is lined up on what is known by then (build_place)."""
    pid = rec.get("place") or rec["id"]
    return pid, [r for r in every if (r.get("place") or r["id"]) == pid and in_force(r, plans)]


def _gone_scans(rec: dict, every: list[dict], plans: Any) -> list[dict]:
    """A record's place's scans whose plans are gone: history, listed on the card and nothing more (in_force)."""
    pid = rec.get("place") or rec["id"]
    return [r for r in every if (r.get("place") or r["id"]) == pid and not in_force(r, plans)]


def _placed(rec: dict, m: dict, t: Any) -> str | bool:
    """How a scan stands: "hand" (its placement is no longer the one it came with, by more than HAND_SAME_M: lined up
    since, by the owner, whatever its upload did), else "upload" (its upload placed it on what the house knew; a scan
    read from its plan counts so too), or False. Asked in that order: a scan its upload fitted and the owner then
    nudged is the owner's, so only refined near where it stands, never carried or turned round."""
    was = rec.get("placement")
    if fabric_truth.placement_is_readable(t):
        gap = fabric_truth.placement_disagreement_m(t, was) if fabric_truth.placement_is_readable(was) else None
        if gap is None or gap > HAND_SAME_M:
            return "hand"
    if m.get("fit") or rec.get("backfilled"):
        return "upload"
    return False


def place_model(snap: dict, rec: dict, every: list[dict]) -> dict[str, Any]:
    """Pure (off the loop). The place's model, from the house as the snapshot holds it (each scan where its plan stands
    now), built once for the same records, placements and answers (the cache: CACHE_MAX places). Built from its scans in
    force only; `gone` lists the place's scans whose plans are gone, as history (in_force)."""
    pid, scans = _place_scans(rec, every, snap["maps"])
    gone = [{"id": r["id"], "name": r.get("name"), "at": r.get("at"), "app": r.get("app"), "file": r.get("file"), "gone": True}
            for r in _gone_scans(rec, every, snap["maps"])]
    dec = snap["places"].get(pid) or {}
    dropped = set(dec.get("dropped") or [])
    rows = []
    for r in scans:
        t = _where_s(snap, r)
        rows.append({"id": r["id"], "name": r.get("name"), "at": r.get("at"), "app": r.get("app"), "file": r.get("file"), "day": r.get("day"),
                     "placed": _placed(r, snap["maps"].get(r.get("map_id")) or {}, t), "dropped": r["id"] in dropped, "t": t})
    key = json.dumps([pid, [[x["id"], x["placed"], x["dropped"], x["t"]] for x in rows], dec, gone], sort_keys=True, default=str)
    cache = snap["cache"]
    with _CACHE_LOCK:
        hit = cache.get(key)
    if hit is not None:
        return hit
    for x, r in zip(rows, scans):
        x["details"] = _house_details(r, x.pop("t"))
    model = {"id": pid, **build_place(rows, dec), "gone": gone}
    with _CACHE_LOCK:
        cache[key] = model
        while len(cache) > CACHE_MAX:
            cache.pop(next(iter(cache)))
    return model


def _inside_share(A: list, B: list) -> float:
    """How much of outline A lies inside outline B (0 to 1)."""
    pts = RP._room_samples([tuple(p) for p in A]) if len(A) >= 3 and len(B) >= 3 else []  # noqa: SLF001
    return sum(1 for p in pts if RP._inside(list(p), B)) / len(pts) if pts else 0.0  # noqa: SLF001


def _work(snap: dict, map_id: str) -> dict[str, Any]:
    """Pure (off the loop). A scan's place and what it would give each room it covers: the room's outline as every
    lined-up scan of the place has it, together, laid on the place's model."""
    every = _records_of(snap)
    rec = _find(every, map_id, snap["maps"])
    model = place_model(snap, rec, every)
    t_new = snap["t"].get(map_id)
    if not fabric_truth.placement_is_readable(t_new):
        raise Refused("not_placed", "Measure or line up the scan first, so it can be compared with the older one.")
    row = next((x for x in model["scans"] if x["id"] == rec["id"]), {})
    move = model["moves"].get(rec["id"])
    lined = move is not None and any(abs(v) > 0 for v in (move[0], *move[2]))
    t_reg = compose(t_new, *move) if lined else dict(t_new)
    floor = str(rec.get("floor_id") or DEFAULT_FLOOR_ID)
    drawn = {n: g["points"] for n, g in (snap.get("rooms") or {}).items() if g["floor"] == floor}
    outs = [[moved(p, *move) for p in P] for P in _outlines_m(rec, t_new)] if move is not None else []
    # Every other lined-up scan of the place's outlines, laid on the model as each is.
    others = [[moved(p, *model["moves"][r["id"]]) for p in P] for r in _place_scans(rec, every, snap["maps"])[1]
              if r["id"] != rec["id"] and r["id"] in model["moves"] for P in _outlines_m(r, _where_s(snap, r))]
    prop = (rec.get("proposal") or {}).get("rooms") or {}
    rooms = []
    for name in [n for n in rec.get("rooms") or [] if n in drawn]:
        D = drawn[name]
        best = max(outs, key=lambda P: _covers(P, D), default=None)
        r: dict[str, Any] = {"room": name, "area_drawn": round(_area(D), 2), "state": (prop.get(name) or {}).get("state") or "open"}
        if move is None:
            r["why"] = "not_lined_up"
        elif best is None or _covers(best, D) < SAME_ROOM:
            r["why"] = "no_outline"
        elif sum(1 for D2 in drawn.values() if _covers(best, D2) >= SAME_ROOM) > 1:
            r["why"] = "several"
        else:
            # The same room as the other scans saw it (most of each inside the other): together, what one scan missed
            # (an alcove behind a door it never went through) is kept.
            same = [P for P in others if _inside_share(P, best) >= SAME_ROOM and _inside_share(best, P) >= SAME_ROOM]
            U = RP.union_outline([best, *same], largest=True) if same else None
            U = [[round(p[0], 3), round(p[1], 3)] for p in U] if U and len(U) >= 3 else best
            r.update(area_new=round(_area(U), 2), gap_m=round(_edge_gap(U, D), 2), outline_m=U, scans=1 + len(same))
        rooms.append(r)
    turn = row.get("turn_deg", 0.0)
    return {"rec": rec, "model": model, "t_new": t_new, "t_reg": t_reg, "lined": lined, "moved_m": row.get("moved_m", 0.0),
            "turn_deg": turn, "shift_m": row.get("shift_m", 0.0), "ask": bool(row.get("ask")) and lined,
            "flip": bool(row.get("flip")), "door": bool(row.get("doors")), "left_out": row.get("left_out"),
            "rooms": rooms, "floor": floor, "many": sum(1 for x in model["scans"] if not x["dropped"]) > 1,
            "plans": [m["id"] for m in snap["maps"].values() if m.get("kind") not in ("scan", "blank") and m.get("floor_id") == floor]}


def _what_take_writes(w: dict, r: dict) -> dict[str, Any]:
    """What Take writes for room row `r` of _work's answer `w`: the room's outline, and the scan's new placement where the
    line-up lays it (take's own test): the card's shown_token of it is what a Take press must find again."""
    return {"room": r["room"], "outline_m": r.get("outline_m"), "laid": w["t_reg"] if w["lined"] and w["moved_m"] >= 0.01 else None}


def _to_frac(t: dict, p: Any) -> list[float]:
    from types import SimpleNamespace  # noqa: PLC0415
    from .model_store import ModelStore  # noqa: PLC0415
    f = ModelStore.metres_to_map_frac(SimpleNamespace(data={"map_transforms": {"t": t}}), float(p[0]), float(p[1]), "t")
    return [round(f[0], 4), round(f[1], 4)] if f else [0.0, 0.0]


def preview(snap: dict, map_id: str) -> dict[str, Any]:
    """Pure (off the loop). The place a scan belongs to, as its card shows it: its scans (when, from what, what each
    added, one capture exported twice, left out by the owner or because it wouldn't line up), the details known and how
    many captures saw each, the changes waiting for the owner and those answered (to ask again), the lofts its scans
    show together, how this scan is lined up (moved and turned by how much, whether Take asks first) and what each room
    this scan covers would take, with the shown_token a Take of it sends back. The place's scans whose plans are gone
    are listed last, {id, name, at, app, file, gone: true}: history, part of nothing. Writes nothing."""
    w = _work(snap, map_id)
    model, t = w["model"], w["t_reg"]
    fr = lambda p: _to_frac(t, p)  # noqa: E731
    count = lambda k: {"n": len(model[k]), "agreed": sum(1 for x in model[k] if x["captures"] > 1)}  # noqa: E731
    lofts = None
    try:
        from . import loft_finder as LF  # noqa: PLC0415
        got = LF.find_lofts(combined_heights(model))
        lofts = {"n": len(got["lofts"]), "hints": len(got["hints"]), "outlines": [[fr(p) for p in lf["outline_m"]] for lf in got["lofts"]]}
    except Exception:  # noqa: BLE001 — the lofts are said where they can be found
        _quiet_error("scan_history:lofts")
    change = lambda c: {**{k: c[k] for k in ("key", "kind", "scan", "by_m", "what", "answer") if k in c}, "a": fr(c["a"]), "b": fr(c["b"]),  # noqa: E731
                        **({"to": [fr(c["to"][0]), fr(c["to"][1])]} if c.get("to") else {})}
    return {"ok": True, "rescan": w["many"], "place": model["id"],
            "scans": [{k: x.get(k) for k in ("id", "name", "at", "app", "file", "dropped", "lined_up", "left_out", "moved_m", "turn_deg", "shift_m",
                                             "same_capture_as", "added", "confirmed")} for x in model["scans"]] + list(model.get("gone") or []),
            "known": {k: count(k) for k in ("walls", "openings", "objects", "floors", "sections")},
            "tops": sum(1 for x in model["walls"] if x.get("profile")),
            "changes": [change(c) for c in model["changes"]], "answered": [change(c) for c in model["answered"]],
            "lofts": lofts, "this": w["rec"]["id"],
            "lined_up": {"ok": w["lined"], "moved_m": w["moved_m"], "turn_deg": w["turn_deg"], "shift_m": w["shift_m"], "ask": w["ask"],
                         "flip": w["flip"], "door": w["door"], "left_out": w["left_out"]},
            "drawing": {"walls": [fr(x["line"][0]) + fr(x["line"][1]) for x in model["walls"]][:WALLS_MAX]},
            "rooms": [{k: v for k, v in r.items() if k != "outline_m"} | {"can_take": "outline_m" in r}
                      | ({"shown": shown_token(_what_take_writes(w, r))} if "outline_m" in r else {}) for r in w["rooms"]]}


def _lock(hass: HomeAssistant) -> asyncio.Lock:
    dom = hass.data.setdefault(DOMAIN, {})
    if not isinstance(dom.get(_LOCK), asyncio.Lock):
        dom[_LOCK] = asyncio.Lock()
    return dom[_LOCK]


async def _every(hass: HomeAssistant, rooms: bool = False) -> tuple[dict, list[dict]]:
    """The snapshot (taken on the loop, the records' store loaded) and every record read from it, off the loop."""
    await async_get_store(hass)
    snap = _snapshot(hass, rooms=rooms)
    return snap, await hass.async_add_executor_job(_records_of, snap)


def _keep_place(hs: Any, every: list[dict], rec: dict, plans: Any) -> dict:
    """A place's records stored (those read from their plans too: the owner's answers outlive the plans), with their
    place; `rec` as stored now."""
    pid, scans = _place_scans(rec, every, plans)
    stored = hs.data.setdefault(KEY, {})
    for r in scans:
        live = stored.get(r["id"])
        if live is None or not live.get("place"):
            stored[r["id"]] = {**(live or r), "place": pid}
    return stored[rec["id"]]


def _answer_room(hs: Any, rid: str, room: str, value: dict | None) -> None:
    """A room's answer on a stored record, written as a new proposal (never edited in place: a thread may be reading
    the old one)."""
    stored = hs.data.setdefault(KEY, {})
    live = stored[rid]
    rooms = dict((live.get("proposal") or {}).get("rooms") or {})
    if value is None:
        rooms.pop(room, None)
    else:
        rooms[room] = value
    stored[rid] = {**live, "proposal": {**(live.get("proposal") or {}), "rooms": rooms}}


def _same(a: Any, b: Any) -> bool:
    try:
        return len(a) == len(b) and all(abs(float(p[0]) - float(q[0])) < 1e-3 and abs(float(p[1]) - float(q[1])) < 1e-3 for p, q in zip(a, b))
    except (TypeError, ValueError, IndexError):
        return False


async def take(hass: HomeAssistant, map_id: str, room: str, accept_turn: bool = False, turn_deg: float | None = None,
               shown: str | None = None) -> dict[str, Any]:
    """Take the outline the place's scans show together for one room, after a backup: the room's outline (in the
    house's metres, and on every plan it is traced on) becomes that, and the new scan is laid where the line-up put it
    (shown on the card; a turn past a placement's own uncertainty, or a quarter turn, asked first: accept_turn with
    turn_deg, the turn the owner was shown, asked again when the line-up turns it otherwise now). Only what the card
    showed is taken: `shown`, the room's shown_token from the card, must be what Take works out now (same_as_shown).
    Nothing else moves. {ok, room, backup_id, laid}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, fab = _stores(hass)
    if fab is None or ms is None or mdl is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    snap, _every_ = await _every(hass, rooms=True)
    w = await hass.async_add_executor_job(_work, snap, map_id)
    if not w["many"]:
        raise Refused("not_rescan", "This scan isn't a new scan of a room scanned before.")
    row = next((r for r in w["rooms"] if r["room"] == room), None)
    if row is not None and row.get("why") == "not_lined_up":
        _report(hass, ["refused_not_lined_up"])
        raise Refused("not_lined_up", "This scan couldn't be lined up on the walls already known, so its outline isn't taken.")
    if row is None or "outline_m" not in row:
        _report(hass, ["refused_no_outline"])
        raise Refused("no_outline", "This scan has no outline of that room alone to take.")
    same_as_shown(shown, _what_take_writes(w, row), lambda words: _report(hass, words))
    turn_shown = accept_turn and turn_deg is not None and abs(float(turn_deg) - w["turn_deg"]) <= TURN_SHOWN_DEG
    if w["ask"] and w["moved_m"] >= 0.01 and not turn_shown:
        _report(hass, ["turn_asked"])
        raise Refused("turn", "Lining this scan up turns its plan by %.0f°. Check the drawing, then take it again to go ahead." % abs(w["turn_deg"]),
                      needs="accept_turn", turn_deg=w["turn_deg"], flip=w["flip"], door=w["door"])
    hs = await async_get_store(hass)
    rec = _keep_place(hs, _every_, _find(_every_, map_id, snap["maps"]), snap["maps"])
    if (((rec.get("proposal") or {}).get("rooms") or {}).get(room) or {}).get("state") in ("taken", "kept_drawn"):
        raise Refused("decided", "This room was already answered: Undo it first.")
    backup_id = await _auto_backup(hass, f"Before taking a room's outline from the room scan '{rec.get('name') or ''}'",
                                   [FABRIC_STORE_KEY, MODEL_STORE_KEY, MAPS_STORE_KEY, SCAN_HISTORY_STORE_KEY])
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    floor, new = w["floor"], [[round(p[0], 3), round(p[1], 3)] for p in row["outline_m"]]
    was = copy.deepcopy(((mdl.room_geometry_m() or {}).get(room) or {}).get("points_m"))
    notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    took: dict[str, Any] = {"state": "taken", "at": _now(), "backup_id": backup_id, "outline_before": was, "outline_after": new,
                            "placement_before": copy.deepcopy(w["t_new"]), "note": copy.deepcopy(notes.get(map_id)), "placement_after": None, "plans": []}
    try:
        if w["lined"] and w["moved_m"] >= 0.01:
            await mdl.async_put_map_placement(map_id, {**w["t_reg"], "origin_anchored": True}, took["note"])
            await mdl.async_rederive_map_fracs(map_id, ms.get_map(map_id))
            took["placement_after"] = copy.deepcopy(mdl.map_transform(map_id))
        res = await fab.async_correct_room(floor, room, {"type": "poly", "points_m": new}, committed_by="correction")
        if not res.get("ok"):
            raise RuntimeError(str(res.get("error") or "room"))
        # Every plan of the floor the room is traced on, as it is on the picture (an outline past a picture's edge stays
        # where it is: never squeezed onto the picture).
        for pid in w["plans"]:
            plan = ms.get_map(pid)
            t = mdl.map_transform(pid)
            if plan is None or room not in (plan.get("room_bounds") or {}) or not fabric_truth.placement_is_readable(t):
                continue
            rb = copy.deepcopy(plan.get("room_bounds") or {})
            before = copy.deepcopy(rb.get(room))
            rb[room] = {"type": "poly", "points": [_to_frac(t, p) for p in new]}
            await ms.async_update_map(pid, room_bounds=rb)
            took["plans"].append({"plan_id": pid, "rb_before": before, "rb_after": copy.deepcopy((ms.get_map(pid) or {}).get("room_bounds", {}).get(room))})
        _answer_room(hs, rec["id"], room, took)
        await hs.async_save()
    except Exception:
        _LOGGER.exception("PadSpan: taking a room's outline from a new room scan failed; putting back what it wrote")
        await _put_back(hass, map_id, floor, room, took, force=True)
        _answer_room(hs, rec["id"], room, None)
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The outline couldn't be taken, so what was written was put back.") from None
    _invalidate(hass)
    _report(hass, ["taken", *(["taken_turned"] if took["placement_after"] is not None and w["ask"] else [])])
    return {"ok": True, "room": room, "backup_id": backup_id, "laid": took["placement_after"] is not None}


async def _put_back(hass: HomeAssistant, map_id: str, floor: str, room: str, took: dict, force: bool = False) -> tuple[int, int]:
    """What a take wrote put back, each part only while it is still as the take left it (`force`: a take cut short)."""
    ms, mdl, fab = _stores(hass)
    done = left = 0
    if took.get("placement_after") is not None or force:
        now = mdl.map_transform(map_id)
        if force or (now and fabric_truth.placements_agree(now, took["placement_after"])):
            if took.get("placement_before"):
                await mdl.async_put_map_placement(map_id, took["placement_before"], took.get("note"), exact=True)
                await mdl.async_rederive_map_fracs(map_id, ms.get_map(map_id))
                done += 1
        else:
            left += 1
    geo = ((mdl.room_geometry_m() or {}).get(room) or {}).get("points_m")
    if force or _same(geo, took.get("outline_after")):
        if took.get("outline_before"):
            await fab.async_correct_room(floor, room, {"type": "poly", "points_m": took["outline_before"]}, committed_by="correction")
            done += 1
    else:
        left += 1
    for p in took.get("plans") or []:
        plan = ms.get_map(p.get("plan_id"))
        if plan is None:
            continue
        rb = copy.deepcopy(plan.get("room_bounds") or {})
        if force or rb.get(room) == p.get("rb_after"):
            if p.get("rb_before") is None:
                rb.pop(room, None)
            else:
                rb[room] = p["rb_before"]
            await ms.async_update_map(plan["id"], room_bounds=rb)
            done += 1
        else:
            left += 1
    return done, left


async def keep_drawn(hass: HomeAssistant, map_id: str, room: str) -> dict[str, Any]:
    """Keep the room as drawn: nothing in the house changes, the card stops asking for it."""
    snap, every = await _every(hass, rooms=True)
    w = await hass.async_add_executor_job(_work, snap, map_id)
    if not w["many"] or not any(r["room"] == room for r in w["rooms"]):
        raise Refused("not_rescan", "This scan isn't a new scan of that room.")
    hs = await async_get_store(hass)
    rec = _keep_place(hs, every, _find(every, map_id, snap["maps"]), snap["maps"])
    if (((rec.get("proposal") or {}).get("rooms") or {}).get(room) or {}).get("state") in ("taken", "kept_drawn"):
        raise Refused("decided", "This room was already answered: Undo it first.")
    _answer_room(hs, rec["id"], room, {"state": "kept_drawn", "at": _now()})
    try:
        await hs.async_save()
    except Exception:
        _answer_room(hs, rec["id"], room, None)              # memory as the file is
        raise
    _report(hass, ["kept_drawn"])
    return {"ok": True}


async def undo(hass: HomeAssistant, map_id: str, room: str) -> dict[str, Any]:
    """Undo a room's answer: a take put back (each part while still as it left it, after a backup), a Keep as drawn
    asked again. {ok, put_back, left_as_is}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms = _stores(hass)[0]
    if ms is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    snap, every = await _every(hass)
    rec = _find(every, map_id, snap["maps"])
    took = ((rec.get("proposal") or {}).get("rooms") or {}).get(room)
    if not isinstance(took, dict) or rec["id"] not in _stored(_hist(hass)):
        raise Refused("nothing", "There is nothing to undo for this room.")
    hs = await async_get_store(hass)
    done = left = 0
    if took.get("state") == "taken":
        backup_id = await _auto_backup(hass, f"Before undoing a room's outline taken from the room scan '{rec.get('name') or ''}'",
                                       [FABRIC_STORE_KEY, MODEL_STORE_KEY, MAPS_STORE_KEY, SCAN_HISTORY_STORE_KEY])
        if not backup_id:
            raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
        done, left = await _put_back(hass, map_id, str(rec.get("floor_id") or DEFAULT_FLOOR_ID), room, took)
        _invalidate(hass)
        _report(hass, ["undone"])
    _answer_room(hs, rec["id"], room, None)
    await hs.async_save()
    return {"ok": True, "put_back": done, "left_as_is": left}


async def _place_decisions(hass: HomeAssistant, map_id: str, what: str) -> tuple[Any, str, dict]:
    """After a backup of the records' store: (the store, the record's place id, the place's answers as they were). The
    caller writes the new answers whole (_set_decisions)."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    snap, every = await _every(hass)
    rec = _find(every, map_id, snap["maps"])
    pid, _scans = _place_scans(rec, every, snap["maps"])
    hs = await async_get_store(hass)
    if not await _auto_backup(hass, what, [SCAN_HISTORY_STORE_KEY]):
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    _keep_place(hs, every, rec, snap["maps"])
    return hs, pid, dict(hs.data.setdefault(PLACES, {}).get(pid) or {})


async def _set_decisions(hs: Any, pid: str, was: dict, now: dict) -> None:
    """A place's answers written whole and saved; memory put back as it was if the save fails."""
    places = hs.data.setdefault(PLACES, {})
    places[pid] = now
    try:
        await hs.async_save()
    except Exception:
        places[pid] = was
        raise


async def drop(hass: HomeAssistant, map_id: str, scan: str, out: bool) -> dict[str, Any]:
    """One scan of the place left out of its model (`out`), or put back: {ok, dropped}. The scan and its plan stay."""
    snap, every = await _every(hass)
    pid, scans = _place_scans(_find(every, map_id, snap["maps"]), every, snap["maps"])
    if scan not in {r["id"] for r in scans}:
        raise Refused("not_in_place", "That scan isn't one of this place's.")
    hs, pid, dec = await _place_decisions(hass, map_id, "Before leaving a scan out of its place, or putting it back")
    gone = [x for x in dec.get("dropped") or [] if x != scan] + ([scan] if out else [])
    await _set_decisions(hs, pid, dec, {**dec, "dropped": gone})
    _report(hass, ["dropped" if out else "restored"])
    return {"ok": True, "dropped": sorted(gone)}


async def answer_change(hass: HomeAssistant, map_id: str, key: str, answer: str) -> dict[str, Any]:
    """A change answered: accept (the later scan wins), keep (the place keeps what it had) or ask (asked again)."""
    hs, pid, dec = await _place_decisions(hass, map_id, "Before answering a change a room scan shows")
    acc = [k for k in dec.get("accepted") or [] if k != key]
    kept = [k for k in dec.get("kept") or [] if k != key]
    if answer == "accept":
        acc.append(key)
    elif answer == "keep":
        kept.append(key)
    await _set_decisions(hs, pid, dec, {**dec, "accepted": acc, "kept": kept})
    _report(hass, [{"accept": "change_accepted", "keep": "change_kept", "ask": "change_asked"}[answer]])
    return {"ok": True}


def _invalidate(hass: HomeAssistant) -> None:
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("scan_history:invalidate")


# ══ Websocket ══════════════════════════════════════════════════════════════════
async def _answer(connection, msg, work) -> None:
    try:
        res = await work()
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/scan_history"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_history(hass: HomeAssistant, connection, msg) -> None:
    """Every room scan's record as its Library row shows it: when it came, from what, the plans corrected from it, and
    the older scan it is a new scan of."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await history(hass)
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_rescan_preview", vol.Required("map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_rescan_preview(hass: HomeAssistant, connection, msg) -> None:
    """The place a scan belongs to, every scan of it built on the ones before in the house's frame: its scans and what
    each added, the changes waiting for the owner, the lofts they show together, what each room would take. Writes
    nothing."""
    async def work() -> dict[str, Any]:
        await async_get_store(hass)
        res = await hass.async_add_executor_job(preview, _snapshot(hass, rooms=True), msg["map_id"])
        if res.get("rescan"):
            _report(hass, ["compared", "lined_up" if res["lined_up"]["ok"] else "not_lined_up", *(["changes_shown"] if res["changes"] else [])])
        return res
    await _answer(connection, msg, work)


_ROOM = vol.All(str, vol.Length(min=1, max=120))


@websocket_api.websocket_command({"type": "padspan_ha/scan_rescan_take", vol.Required("map_id"): str, vol.Required("room"): _ROOM,
                                  vol.Optional("shown"): vol.All(str, vol.Length(max=64)),
                                  vol.Optional("accept_turn", default=False): bool, vol.Optional("turn_deg"): vol.Coerce(float)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_rescan_take(hass: HomeAssistant, connection, msg) -> None:
    """Take the outline a room's scans show together, after a backup; the new scan laid where it lines up with the
    place (a large turn asked first: accept_turn, with turn_deg the turn the owner was shown). shown: the room's token
    from the card, refused when Take would now take something else."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await take(hass, msg["map_id"], msg["room"], msg.get("accept_turn", False), msg.get("turn_deg"), msg.get("shown"))
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_rescan_keep", vol.Required("map_id"): str, vol.Required("room"): _ROOM})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_rescan_keep(hass: HomeAssistant, connection, msg) -> None:
    """Keep a room as drawn against a new scan of it: nothing in the house changes."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await keep_drawn(hass, msg["map_id"], msg["room"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_rescan_undo", vol.Required("map_id"): str, vol.Required("room"): _ROOM})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_rescan_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo a room's answer to a new scan: a take put back while still as it left it, a Keep as drawn asked again."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await undo(hass, msg["map_id"], msg["room"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_place_drop", vol.Required("map_id"): str, vol.Required("scan"): vol.All(str, vol.Length(max=64)),
                                  vol.Required("drop"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_place_drop(hass: HomeAssistant, connection, msg) -> None:
    """Leave one scan's contribution out of its place's model, or put it back (a backup first): the house is not changed."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await drop(hass, msg["map_id"], msg["scan"], msg["drop"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_place_change", vol.Required("map_id"): str, vol.Required("key"): vol.All(str, vol.Length(max=120)),
                                  vol.Required("answer"): vol.In(("accept", "keep", "ask"))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_place_change(hass: HomeAssistant, connection, msg) -> None:
    """Answer a change a later scan shows (a wall moved, furniture or stairs found elsewhere): take the later one, keep
    what the place had, or ask again (a backup first): the house is not changed."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await answer_change(hass, msg["map_id"], msg["key"], msg["answer"])
    await _answer(connection, msg, work)


WS_COMMANDS = (ws_scan_history, ws_scan_rescan_preview, ws_scan_rescan_take, ws_scan_rescan_keep, ws_scan_rescan_undo, ws_scan_place_drop,
               ws_scan_place_change)
