# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Scan history: one record per room scan added, and every scan of the same place built on the ones before (research
"House mapping hard cases", build 11 and decision D; the owner agreed on 2026-12-21 that this adds a record per scan,
and asked: "every lidar scan of the same place will have a different set of details, make sure they build on each
other").

The records live in their own store (padspan_ha.scan_history: {"scan_imports": {id: record}, "scan_places": {place id:
answers}, "replace_pass"?: the update's re-place done}, loaded on first use; not the maps store, which every automatic
backup carries and the house loads at start).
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
Since 2026-12-27 (the owner: "a double scan is smart enough to choose the best info from both scans") a place's model
FUSES its captures (two files of one capture one voice; what captures agree on their weighted mean, by RoomPlan's own
confidence kept on each new record's details as `q`), its furniture follows the owner's rule ("If they look complete the
new one wins"), and the place stands as one over every room it covers (its re-place, once after the update, with a
backup, a ledger and Undo: "The place stands as one" below; scan_places also keeps each place's rooms, its re-place
ledger and the update's once-only marker, and replace_pass that the update's pass is done: a restored backup never runs
it again). places_now is the one read of it all for every other reader.
"""
from __future__ import annotations

import asyncio
import calendar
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
from .const import (CALIBRATION_STORE_KEY, DATA_CALIBRATION, DATA_FABRIC, DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DATA_SCAN_HISTORY, DEFAULT_FLOOR_ID,
                    DOMAIN, FABRIC_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY, SCAN_HISTORY_STORE_KEY)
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


class SaveFailed(Exception):
    """The records' store wasn't saved (ScanHistoryStore.async_save): the file holds what it held before."""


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
FIT_AGREE_M = 0.3                # ...and coincides with it this near (fit_lines' agree): a wall's thickness away, the other
                                 # face of an interior wall (11-15 cm) or an outer one (up to 30 cm, OUTSIDE_M), which a
                                 # scan walking through several rooms sees as well. Only how well two scans' walls coincide
                                 # where both saw walls: what tells a line-up from a match by chance is the free-space test
                                 # (free_space: a wall standing where the other scan saw open floor), never this distance
                                 # (review 2026-12-28 of round 5c: widened, it let round 5's own chance match through)
FIT_SAMPLES = 1500               # moving samples scored at most
FIT_MARKS = 0.2                  # the share of the score the marks (doors) carry, where both sides have them
FIT_SAMPLES_FINE = 800           # ...and settled at the centimetre on this many
FIT_BUCKET_M = 0.5               # the buckets the fixed lines are kept in, to measure only the near ones
FIT_EDGE_M = 0.05                # a line-up this near the edge of its start's shift (FIT_EDGE_TURN of its turn) stopped there:
FIT_EDGE_TURN = math.radians(0.2)  # ...where the lines lie best may be beyond it (review 2026-12-28 of round 5c: a rescan
                                 # placed 2 m along its room was taken lined up a metre off, where its 1 m window ended)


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
              fixed_marks: list | None = None, moving_marks: list | None = None, accept: Any = None) -> dict[str, Any] | None:
    """Pure. Where `moving` lines ([[a, b], ...], metres) lie best on `fixed` ones, by a turn about the moving lines'
    middle and a shift: from each start (turn, shift; default none), turned up to turn_max and shifted up to shift_max
    from it, scored by how near the moving lines' samples lie to a fixed line (a sample's credit falling from 1 on a line
    to 0 FIT_NEAR_M away: first on a grid, to search wide, then by the exact distance, to settle to the centimetre).
    Marks (door middles), where both sides have them, count for FIT_MARKS of the score: walls alone can slide along
    themselves (a room scanned 30 cm wider lines up on either side wall, or half way), a door can't; and they decide
    between two starts that score about the same. {turn, about, shift, score (the share of the moving samples within
    FIT_ON_M of a fixed line, as moved), before (the same, unmoved), mean (the nearness scored), overlap (the share of
    the smaller side's samples on the other's, where the two meet: what says whether a scan is lined up, whichever of the
    two covers more), agree (the lesser of the two sides' shares where they meet), apart (the two don't meet at all),
    doors (the moving marks that land on a fixed one), marks, edge (the line-up stopped at the edge of what its start
    allowed: where the lines lie best may be further), ambiguous (another line-up a quarter turn or more round scores about
    as well), conflict (every line-up found was refused by `accept`: the best of them is given)}; None with too little to
    go on. `accept(turn, about, shift)`: whether a line-up found may be one (build_place's free-space test, free_space);
    of the line-ups found from the starts, only those it accepts are chosen from."""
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

    def overlap(th: float, dx: float, dy: float) -> tuple[float, bool, float]:
        """The share of the smaller side's samples, where the two sides meet (each side's samples within the other's
        reach, FIT_NEAR_M[0] round its lines' extent), that lie on the other side's lines: a scan of a whole floor over
        a room known so far is lined up when the room's walls lie on it, though most of its own walls lie on nothing
        known yet. (the share, apart: no samples meet at all, agree: the lesser of the two sides' shares there, so a
        line-up where one side's walls lie on the other's and the other's mostly don't, a match by chance, says so;
        within FIT_AGREE_M, so a wall's other face agrees)."""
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
            return 0.0, True, 0.0
        if len(mine) <= len(theirs):
            share_ = sum(1 for x, y in mine if near.dist(x, y) <= FIT_ON_M) / len(mine)
        else:
            share_ = sum(1 for x, y in theirs if back_near.dist(x, y) <= FIT_ON_M) / len(theirs)
        agree = min(sum(1 for x, y in mine if near_agree.dist(x, y) <= FIT_AGREE_M) / len(mine),
                    sum(1 for x, y in theirs if back_agree.dist(x, y) <= FIT_AGREE_M) / len(theirs))
        return share_, False, agree

    fixed_pts = RP._samples(fixed, FIT_CELL_M)  # noqa: SLF001
    back_near = _Near(moving, FIT_NEAR_M[1])
    near_agree, back_agree = _Near(fixed, FIT_AGREE_M + 0.05), _Near(moving, FIT_AGREE_M + 0.05)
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
        edge = math.hypot(dx - sx, dy - sy) >= shift_max - FIT_EDGE_M or abs(th - th0) >= turn_max - FIT_EDGE_TURN
        found.append((exact(th, dx, dy), wrap(th), dx, dy, edge))
    found.sort(key=lambda f: -f[0])
    hits = lambda f: sum(1 for p in placed(f[1], f[2], f[3], marks) if min(math.dist(p, q) for q in fmarks) <= 0.4) if marks else 0  # noqa: E731
    # Only line-ups the caller accepts are chosen from (build_place's free-space test: never one that stands a wall where
    # the other scan saw open floor); where it accepts none, the best is given, said refused (conflict).
    ok = [f for f in found if accept is None or accept(f[1], tuple(about), (f[2], f[3]))]
    pool = ok or found
    # Starts that score about the same are told apart by the doors (a door can't slide along a wall or turn round with
    # a room); where the doors can't tell either (a room with none, or as symmetric as its walls), the placement the
    # house already has stands: the least turn from it, then the least shift. Walls alone never turn a scan round.
    close = [f for f in pool if f[0] >= pool[0][0] - 0.03]
    top = max(close, key=lambda f: (hits(f), -round(abs(f[1]), 2), -round(math.hypot(f[2], f[3]), 2), f[0]))
    ov, apart, agree = overlap(top[1], top[2], top[3])
    return {"turn": round(top[1], 6), "about": [round(about[0], 3), round(about[1], 3)], "shift": [round(top[2], 3), round(top[3], 3)],
            "score": round(share(top[1], top[2], top[3]), 3), "before": round(share(0.0, 0.0, 0.0), 3), "mean": round(top[0], 3),
            "overlap": round(ov, 3), "agree": round(agree, 3), "apart": apart, "doors": hits(top), "marks": len(marks), "edge": top[4],
            "ambiguous": any(abs(wrap(f[1] - top[1])) >= FLIP and hits(f) >= hits(top) for f in close), "conflict": not ok}


# ══ Two scans' details side by side (pure) ═════════════════════════════════════════════════════════════════════
WALL_MOVED_M = 0.15         # a wall this far from where the older scan had it has moved: a wall's thickness (a 2x4 stud
                            # wall with its boards, 0.12-0.15 m, as floor_stack.SHIFT_SAID_M): a phone scan repeats to about
                            # 5 cm, and apps put a wall on its face or on its middle, so nearer is the same wall
WALL_FAR_M = 0.6            # ...and one further than this from any is only in one of them
PARALLEL = math.sin(math.radians(8))
DOOR_SAME_M = 0.5
# The free-space test of a line-up (review 2026-12-28 of round 5c: two scans "agreed" by how near their walls came,
# and no nearness tells a match by chance from a line-up): what each scan measured as OPEN FLOOR is the evidence. A
# wall can't run across floor another scan saw open, so two scans laid on each other agree only where neither's walls
# cut the floor the other saw open inside its own outline: from one side of it to another (that scan saw floor on both
# sides, and no wall between), or round part of it. A wall beside one of the other's (within WALL_FAR_M: the same wall,
# its other face, a closet's front, a wall moved) is what the place's matching asks about (build_place's "differ"),
# never this, and so is one that only reaches into that floor or stands free in it (glass, a half wall, a stub: one a
# scan misses, re-check 2026-12-29 of round 5d, B-2). Walls only: a scan measures every wall it sees, and misses pieces
# (on the owner's house a scan of 12-22 has no stairs where the scan of 12-28 has them, and its outline runs under them),
# so a piece one scan has and the other hasn't says nothing of the floor the other saw.
FREE_WALL_M = WALL_FAR_M    # the floor a scan saw open: further than this from each of its own walls
FREE_CONFLICT_M = 1.0       # ...and walls cutting it along this much, all told, refuse a line-up: a metre of wall across the
                            # floor seen open; less is a stray piece of a scan, never a wall the scans disagree on
FREE_GAP_M = 0.45           # a scan with no outline or floor surface of its own: what its walls enclose, stamped this wide each
                            # side so a doorway (up to 0.9 m) between them closes
FREE_FOOT_M = 0.5           # a wall whose foot stands this high over its floor or higher stands on none of it (a loft's railing
                            # or fascia, a bulkhead): never across the floor seen open
FREE_JOIN_M = 0.15          # a wall's end this near another wall meets it: a corner, a T-junction (a scan's walls meet within
                            # centimetres)
FREE_DOOR_M = 2 * FREE_GAP_M  # ...and two walls along one line whose ends are this near are one wall with a doorway between them
FREE_LINE_TURN = math.radians(10)   # ...along one line: turned this little from each other, and within FREE_JOIN_M of its line
FREE_LOOP_M2 = FREE_DOOR_M ** 2     # walls closing round less of the floor a scan saw open than this close round none of it: a
                                    # corner's own overshoot, a railing's narrow end, never a room or a box one could stand in


def _enclosed(lines: list) -> set:
    """Pure. The FIT_CELL_M cells a scan's walls enclose (their samples stamped FREE_GAP_M wide, every cell of their box
    that no way out reaches): the floor a scan with no outline or floor surface of its own saw (a record made of walls
    alone; a test's)."""
    pts = RP._samples([(tuple(a[:2]), tuple(b[:2])) for a, b in lines if math.dist(a[:2], b[:2]) > 0.05], FIT_CELL_M)  # noqa: SLF001
    if not pts:
        return set()
    wall = RP._stamp(pts, FREE_GAP_M)  # noqa: SLF001
    i0, i1 = min(c[0] for c in wall) - 1, max(c[0] for c in wall) + 1
    j0, j1 = min(c[1] for c in wall) - 1, max(c[1] for c in wall) + 1
    out, todo = {(i0, j0)}, [(i0, j0)]
    while todo:
        i, j = todo.pop()
        for c in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if i0 <= c[0] <= i1 and j0 <= c[1] <= j1 and c not in out and c not in wall:
                out.add(c)
                todo.append(c)
    return {(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1) if (i, j) not in out and (i, j) not in wall}


def _sides(polys: list) -> list:
    return [[P[k - 1], P[k]] for P in polys if len(P) >= 3 for k in range(len(P))]


def open_floor(side: dict[str, list]) -> set:
    """Pure. The floor a scan saw open, as FIT_CELL_M cells (roomplan_import's grid: a cell's middle is its index times
    the cell): inside its outlines (`region`: its rooms' outlines, else its floor surfaces; with none, what its `walls`
    enclose, _enclosed), further than FREE_WALL_M from each of its `walls` and from its outline's own edges (an outline
    closed across an opening ends where the scan stopped looking: a wall along it, or at it, is one it may not have
    seen; re-check 2026-12-29 of round 5d, B-2)."""
    region = RP._fill(side.get("region") or []) if side.get("region") else _enclosed(side.get("walls") or [])  # noqa: SLF001
    near = [(tuple(a[:2]), tuple(b[:2])) for a, b in [*(side.get("walls") or []), *_sides(side.get("region") or [])] if math.dist(a[:2], b[:2]) > 0.01]
    return region - RP._stamp(RP._samples(near, FIT_CELL_M), FREE_WALL_M) if region and near else region  # noqa: SLF001


def _wall_graph(lines: list) -> tuple[list[tuple[float, float]], list[list[int]]]:
    """Pure. Walls as a graph of their samples (every FIT_CELL_M along each, each joined to the next), two walls joined
    ONCE where they meet: a wall's end at the nearest sample of another within FREE_JOIN_M (a corner, a T-junction, an
    overlap: re-check 2026-12-29 of round 5e, B-2, an end meeting another wall's middle was left loose), else where they
    cross; and two walls along one line (within FREE_LINE_TURN and FREE_JOIN_M of it) that don't meet, joined across
    the gap between their ends where it is a doorway's (FREE_DOOR_M, as _enclosed closes one). Never twice (re-check of
    round 5f, B-1: an overshooting corner joined twice made a loop, and a bridge back to a wall an end already met, or
    to a wall beside it, made doorways that aren't there). (points, each point's neighbours)."""
    pts: list[tuple[float, float]] = []
    nbr: list[list[int]] = []
    segs: list[tuple[int, int, tuple, tuple]] = []
    for a, b in lines:
        if math.dist(a[:2], b[:2]) <= 0.01:
            continue
        n = max(1, int(math.dist(a[:2], b[:2]) / FIT_CELL_M))
        i0 = len(pts)
        pts += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]
        nbr += [[i0 + k - 1] * (k > 0) + [i0 + k + 1] * (k < n) for k in range(n + 1)]
        segs.append((i0, n, (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))))
    seg_of = [s for s, (i0, n, _a, _b) in enumerate(segs) for _k in range(n + 1)]
    met: set[tuple[int, int]] = set()

    def join(i: int, j: int) -> None:
        key = (min(seg_of[i], seg_of[j]), max(seg_of[i], seg_of[j]))
        if key[0] != key[1] and key not in met:
            met.add(key)
            nbr[i].append(j)
            nbr[j].append(i)
    cell = lambda p: (int(p[0] // FREE_DOOR_M), int(p[1] // FREE_DOOR_M))  # noqa: E731
    buckets: dict[tuple[int, int], list[int]] = {}
    for i, p in enumerate(pts):
        buckets.setdefault(cell(p), []).append(i)
    ends = [i for i0, n, _a, _b in segs for i in (i0, i0 + n)]
    near = lambda e: [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in buckets.get((cell(pts[e])[0] + dx, cell(pts[e])[1] + dy), ())  # noqa: E731
                      if seg_of[j] != seg_of[e]]
    for e in ends:                                   # corners, T-junctions, overlaps
        touch = min(near(e), key=lambda j: math.dist(pts[e], pts[j]), default=None)
        if touch is not None and math.dist(pts[e], pts[touch]) <= FREE_JOIN_M:
            join(e, touch)
    for s1 in range(len(segs)):                      # walls that cross
        i0, n0, a, b = segs[s1]
        for s2 in range(s1 + 1, len(segs)):
            j0, n1, c, d = segs[s2]
            if (s1, s2) in met or max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]) \
                    or max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1]):
                continue
            den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
            if abs(den) < 1e-12:
                continue
            u = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
            v = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
            if 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0:
                join(i0 + round(u * n0), j0 + round(v * n1))
    for e in ends:                                   # a doorway: a gap in one wall's line
        s1 = seg_of[e]
        i0, n0, a, b = segs[s1]
        out = (a[0] - b[0], a[1] - b[1]) if e == i0 else (b[0] - a[0], b[1] - a[1])   # the way the wall runs out at this end
        ux, uy, ln = _unit((0.0, 0.0), out)
        if ln <= 0:
            continue
        best = None
        for f in near(e):
            j0, n1, c, d = segs[seg_of[f]]
            if f not in (j0, j0 + n1) or (min(s1, seg_of[f]), max(s1, seg_of[f])) in met:
                continue
            vx, vy, lv = _unit(c, d)
            gx, gy = pts[f][0] - pts[e][0], pts[f][1] - pts[e][1]
            along, across = gx * ux + gy * uy, abs(gx * -uy + gy * ux)
            far = max(abs((q[0] - pts[e][0]) * -uy + (q[1] - pts[e][1]) * ux) for q in (c, d))
            if lv > 0 and abs(ux * vy - uy * vx) <= math.sin(FREE_LINE_TURN) and 0 < along <= FREE_DOOR_M + 0.01 and across <= FREE_JOIN_M \
                    and far <= FREE_JOIN_M and (best is None or along < best[0]):
                best = (along, f)
        if best is not None:
            join(e, best[1])
    return pts, nbr


def _encloses(piece: list[int], cells: list[tuple[int, int]], nbr: list[list[int]], open_: set) -> bool:
    """Pure. Whether a piece of walls (sample indices, `cells` their cells on the other scan's grid) closes round floor that
    scan saw open (`open_`): at least FREE_LOOP_M2 of it inside the piece's walls (each joined pair of samples drawn
    across the cells between them; every cell of its box that no way out reaches)."""
    mine = set(piece)
    wall: set[tuple[int, int]] = set()
    for k in piece:
        for j in nbr[k]:
            if j in mine:
                (x0, y0), (x1, y1) = cells[k], cells[j]
                n = max(abs(x1 - x0), abs(y1 - y0), 1)
                wall.update((round(x0 + (x1 - x0) * t / n), round(y0 + (y1 - y0) * t / n)) for t in range(n + 1))
    i0, i1 = min(c[0] for c in wall) - 1, max(c[0] for c in wall) + 1
    j0, j1 = min(c[1] for c in wall) - 1, max(c[1] for c in wall) + 1
    out, todo = {(i0, j0)}, [(i0, j0)]
    while todo:
        i, j = todo.pop()
        for c in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if i0 <= c[0] <= i1 and j0 <= c[1] <= j1 and c not in out and c not in wall:
                out.add(c)
                todo.append(c)
    need = FREE_LOOP_M2 / FIT_CELL_M ** 2
    return sum(1 for i in range(i0, i1 + 1) for j in range(j0, j1 + 1) if (i, j) not in out and (i, j) not in wall and (i, j) in open_) >= need


def _cutting(cells: list[tuple[int, int]], open_: set, nbr: list[list[int]]) -> int:
    """Pure. How many of a wall graph's samples standing in the other scan's open floor (`cells`, its grid cells, in
    `open_`) cut it: each piece of the walls in it (its samples joined along walls and where walls meet: _wall_graph)
    that leaves it at two places or more (a wall across the floor the other saw open, from one side of it to another,
    through a doorway, a T-junction or a crossing corner: that scan saw floor on both sides, and no wall) or closes round
    floor of it (_encloses: re-check 2026-12-29 of round 5e, B-2, and of round 5f, B-1: a loop round no floor, a corner's
    own overshoot, is none). A piece that leaves it at one place only (a stub from a wall, glass, a half wall, a railing,
    with its returns, corners and Ts) or nowhere, closing round no floor (one standing free: a piece of furniture read as
    a wall), is one the other scan may have missed, never evidence against the line-up (re-check of round 5d, B-2)."""
    inside = [c in open_ for c in cells]
    seen = [False] * len(inside)
    n = 0
    for i, on in enumerate(inside):
        if not on or seen[i]:
            continue
        seen[i] = True
        todo, piece, exits, links = [i], [], 0, 0
        while todo:
            k = todo.pop()
            piece.append(k)
            for j in nbr[k]:
                if not inside[j]:
                    exits += 1
                else:
                    links += 1
                    if not seen[j]:
                        seen[j] = True
                        todo.append(j)
        if exits >= 2 or (links // 2 >= len(piece) and _encloses(piece, cells, nbr, open_)):
            n += len(piece)
    return n


def free_space(fixed: dict[str, list], moving: dict[str, list]) -> Any:
    """Pure. The free-space test of a line-up of `moving` on `fixed` (the section's words), for fit_lines' `accept`:
    accept(turn, about, shift), the line-up moving's details by the move (as `moved` reads it). Each side (_side): {walls
    (every wall it has), solid (the walls it measured standing on its floor: never the edges of an outline standing in
    for walls, which may close an opening, a scan read from its plan), region}, in the house's metres where it stands. A
    line-up is refused where the one side's solid cuts the other's open floor (open_floor, _cutting: across it, or round
    floor of it) along more than FREE_CONFLICT_M, the two sides' together."""
    fo, mo = open_floor(fixed), open_floor(moving)
    (mp, mn), (fp, fn) = _wall_graph(moving.get("solid") or []) if fo else ([], []), _wall_graph(fixed.get("solid") or []) if mo else ([], [])
    cell = lambda x, y: (int(round(x / FIT_CELL_M)), int(round(y / FIT_CELL_M)))  # noqa: E731
    most = int(FREE_CONFLICT_M / FIT_CELL_M)

    def accept(turn: float, about: tuple, shift: tuple) -> bool:
        c, s = math.cos(turn), math.sin(turn)
        # the moving side's, moved, on the floor the fixed side saw open; the fixed side's, laid back on the moving side
        mine = [cell(about[0] + (x - about[0]) * c - (y - about[1]) * s + shift[0], about[1] + (x - about[0]) * s + (y - about[1]) * c + shift[1])
                for x, y in mp]
        theirs = [cell(about[0] + (x - shift[0] - about[0]) * c + (y - shift[1] - about[1]) * s,
                       about[1] - (x - shift[0] - about[0]) * s + (y - shift[1] - about[1]) * c) for x, y in fp]
        return _cutting(mine, fo, mn) + _cutting(theirs, mo, fn) <= most
    return accept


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
    stands now. None: no such scan plan, one with no world of its own (arkit), or one whose picture was cut, turned or
    extended since its upload (picture_kept: its record's frame is the old picture's, and would lay a pose wrong)."""
    hs = await async_get_store(hass)
    ms, mdl, _fab = _stores(hass)
    m = ms.get_map(map_id) if ms is not None else None
    rec = record_of(hass, map_id) if hs is not None else None
    if not isinstance(m, dict) or m.get("kind") != "scan" or rec is None or mdl is None \
            or (isinstance(m.get("scan"), dict) and not picture_kept(m["scan"])):
        return None
    t = mdl.map_transform(map_id)
    got = arkit(rec, t)
    if got is None:
        return None
    sc = m.get("scan") if isinstance(m.get("scan"), dict) else {}
    tops = [w["top"] for w in (rec.get("s3") or {}).get("walls") or () if _num(w.get("top")) is not None]
    here = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
    placed = _placed(rec, {"fit": bool((sc.get("placed") or {}).get("fit"))}, t)
    # A plan moved to another floor since its upload is not placed there until it is lined up on that floor (2026-12-28:
    # a walk would lay calibration points through a placement fitted to another floor's rooms): line_up_here says why.
    elsewhere = bool(placed) and _floor_moved(rec, {"floor_id": here}) and not _lined_up_here(rec, sc, t)
    return {**got, "map_id": map_id, "floor_id": here, "placed": False if elsewhere else placed, **({"line_up_here": True} if elsewhere else {}),
            "top_m": max(tops) if tops else None, "rooms": [str(r) for r in rec.get("rooms") or () if r], "outlines_m": _outlines_m(rec, t)}


def _lined_up_here(rec: dict, sc: dict, t: Any) -> bool:
    """Whether a scan plan moved to another floor has been lined up since the move: its placement no longer the one it
    had when it was moved (floor_pose, mark_floor_move: by more than HAND_SAME_M at a corner of its picture). Moved before
    PadSpan kept that (no floor_pose): moved since its upload's placement at all ("hand")."""
    from .scan_lofts import POSE_KEYS  # noqa: PLC0415
    fp = sc.get("floor_pose")
    if isinstance(fp, list) and len(fp) == len(POSE_KEYS):
        try:
            was = {k: float(v) for k, v in zip(POSE_KEYS, fp)}
        except (TypeError, ValueError):
            return False
        gap = fabric_truth.placement_disagreement_m(t, was) if fabric_truth.placement_is_readable(t) else None
        return gap is not None and gap > HAND_SAME_M
    return _placed(rec, {}, t) == "hand"


def mark_floor_move(hass: HomeAssistant, map_id: str, to: Any) -> bool:
    """A scan plan about to be moved to another floor `to` (ws_maps.ws_maps_update, plan_ai_write's refile, each just
    before the maps store's own update, which saves it): where it stands at the move kept on its plan (scan.floor_pose,
    scan_lofts.pose), so a line-up made on its new floor since is told from one made before (_lined_up_here; a floor's
    move carries it as it carries the upload's pose: floor_stack._carry_scans). True where it wrote."""
    from .scan_lofts import pose  # noqa: PLC0415
    ms, mdl, _fab = _stores(hass)
    m = ms.get_map(map_id) if ms is not None and map_id else None
    if to is None or not isinstance(m, dict) or m.get("kind") != "scan" or not isinstance(m.get("scan"), dict) \
            or str(m.get("floor_id") or DEFAULT_FLOOR_ID) == str(to or DEFAULT_FLOOR_ID):
        return False
    m["scan"]["floor_pose"] = pose(mdl.map_transform(map_id) if mdl is not None else None)
    return True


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


def storey_links(hass: HomeAssistant, voices: dict[str, dict] | None = None) -> dict[str, dict[str, str]]:
    """Each file of several storeys drawn on this house, by its sha: its storeys each linked to a floor ({sha: {level
    id: floor id}}), so the same file added again on another floor draws, unasked, the storey that floor's place says
    (plan_file_import._roomplan). Only records in force speak (in_force: a record whose plan was deleted, a wrong pick
    among them, is no default), each storey's floor by storey_floors; a storey is linked only where every record in
    force of that file puts it on the same floor, so two that disagree ask again, and no record's age or order decides.
    One voice a capture (2026-12-27): `voices` (voices_of, places_now's) makes the files of one capture (its JSON and
    its USDZ: two shas) one say, so what either file says of a storey is said for both, and the other file added again
    draws that storey unasked too; where they disagree, both ask. The records' store must be loaded (async_get_store)."""
    floors = floor_order(hass)
    order = [f["id"] for f in floors]
    plans = _plans(hass)
    voices = voices or {}
    by_capture: dict[str, list[dict]] = {}
    for rec in _stored(_hist(hass)).values():
        lv = rec.get("level") if isinstance(rec.get("level"), dict) else None
        if not in_force(rec, plans) or not rec.get("sha") or not lv or rec.get("floor_id") not in order:
            continue
        by_capture.setdefault((voices.get(rec.get("id")) or {}).get("capture") or rec["id"], []).append(rec)
    said: dict[str, dict[str, set]] = {}
    for recs in by_capture.values():
        say: dict[str, set] = {}
        for rec in recs:
            lv = rec["level"]
            pairs = [(str(lv.get("id")), rec["floor_id"])] + [(str(o["id"]), o["floor_id"])
                                                             for o in storey_floors(floors, rec.get("levels") or [], lv.get("id"), rec["floor_id"])]
            for level_id, fl in pairs:
                say.setdefault(level_id, set()).add(fl)
        for sha in {rec["sha"] for rec in recs}:
            for level_id, fls in say.items():
                said.setdefault(sha, {}).setdefault(level_id, set()).update(fls)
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
        from .safe_store import wrap_store  # noqa: PLC0415
        self.hass = hass
        # Through SafeStore, as the other stores the screens draw the house from: a save is a save only when it is on
        # the disk, and then every open screen reads the house again (house_rev.HOUSE_KEYS).
        self.store = wrap_store(Store(hass, 1, SCAN_HISTORY_STORE_KEY), hass, "scan_history")
        self._data: dict[str, Any] = empty()

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @data.setter
    def data(self, value: Any) -> None:
        v = value if isinstance(value, dict) else {}
        self._data = {KEY: {k: r for k, r in (v.get(KEY) or {}).items() if isinstance(r, dict)} if isinstance(v.get(KEY), dict) else {},
                      PLACES: {k: d for k, d in (v.get(PLACES) or {}).items() if isinstance(d, dict)} if isinstance(v.get(PLACES), dict) else {},
                      **({REPLACE_PASS: dict(v[REPLACE_PASS])} if isinstance(v.get(REPLACE_PASS), dict) else {})}

    async def async_load(self) -> dict[str, Any]:
        from .safe_store import async_load_readable  # noqa: PLC0415
        self.data = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        return self._data

    async def async_save(self) -> None:
        """The records saved, or SaveFailed: SafeStore says whether the file holds what was written (a failed save is
        in the log and Repairs, and the file holds what it held), so a caller that writes its ledger entry first (a
        re-place, its Undo) stops before anything moves, and one putting back knows the file didn't take it."""
        if not await self.store.async_save(self._data):
            raise SaveFailed("the room scans' records couldn't be saved")




async def async_get_store(hass: HomeAssistant) -> ScanHistoryStore:
    """The records' store, loaded on first use and kept in hass.data. Loading only reads."""
    from .safe_store import async_load_once  # noqa: PLC0415

    async def make() -> ScanHistoryStore:
        st = ScanHistoryStore(hass)
        await st.async_load()
        return st
    return await async_load_once(hass, DATA_SCAN_HISTORY, make, kind=ScanHistoryStore)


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
    """A scan added before records were kept (or whose record was trimmed past RECORDS_MAX), read from its plan's record
    (as _snapshot copied it): its rooms' outlines stand for its walls. Where its upload left it is known only where its
    plan kept it (stairs_pose or lofts_pose, scan_lofts.pose: a scan with stairs or lofts; carried along by a floor's
    move as its record would be): then that is its placement as added, and a line-up since is told (_placed);
    placement_known says so. Else its placement now stands for it, and nothing tells its upload from a hand line-up."""
    sc = m.get("scan") or {}
    outlines = [[[float(p[0]), float(p[1])] for p in r.get("points") or []] for r in sc.get("rooms") or [] if len(r.get("points") or []) >= 3]
    walls = [[P[i - 1][0], P[i - 1][1], P[i][0], P[i][1]] for P in outlines for i in range(len(P))]
    placed = sc.get("placed") if isinstance(sc.get("placed"), dict) else {}
    pick = sc.get("room_pick")
    rooms = [pick] if isinstance(pick, str) else list(pick or []) or list(placed.get("rooms") or []) or ([placed["room"]] if placed.get("room") else [])
    from .scan_lofts import POSE_KEYS  # noqa: PLC0415
    pose = sc.get("pose") if isinstance(sc.get("pose"), list) and len(sc["pose"]) == len(POSE_KEYS) else None
    return {"id": "old_" + str(m.get("id")), "map_id": m.get("id"), "at": None, "name": str(m.get("name") or ""), "file": sc.get("source"), "app": None,
            "sha": None, "floor_id": str(m.get("floor_id") or DEFAULT_FLOOR_ID), "level": None, "levels": [], "rooms": rooms,
            "placement": _placement(dict(zip(POSE_KEYS, pose)) if pose else t), "placement_known": pose is not None, "walls": walls[:WALLS_MAX],
            "doors": [[q["a"][0], q["a"][1], q["b"][0], q["b"][1]] for q in sc.get("passages") or [] if q.get("a") and q.get("b")],
            "outlines": outlines[:OUTLINES_MAX], "rescan_of": None, "corrected": [], "backfilled": True}


def _scan_copy(sc: dict) -> dict[str, Any]:
    """What a scan plan with no record is read from (_backfilled), copied; `pose`: where its upload left it, where the
    plan kept it (stairs_pose, else lofts_pose), or None."""
    placed = sc.get("placed") if isinstance(sc.get("placed"), dict) else {}
    pose = next((sc[k] for k in ("stairs_pose", "lofts_pose") if isinstance(sc.get(k), list)), None)
    try:
        pose = [float(v) for v in pose] if pose is not None else None
    except (TypeError, ValueError):
        pose = None
    return {"pose": pose, "rooms": [{"points": [[float(p[0]), float(p[1])] for p in r.get("points") or []]} for r in sc.get("rooms") or [] if isinstance(r, dict)],
            "passages": [{"a": list(q["a"][:2]), "b": list(q["b"][:2])} for q in sc.get("passages") or [] if isinstance(q, dict) and q.get("a") and q.get("b")],
            "placed": {"rooms": list(placed.get("rooms") or []), "room": placed.get("room")},
            "room_pick": copy.deepcopy(sc.get("room_pick")), "source": sc.get("source")}


def picture_kept(sc: Any) -> bool:
    """Whether a scan plan's picture is still the one its scan was drawn on (review 2026-12-27). A crop, turn or extend of
    it (maps_store._scan_stale: async_replace_image, async_extend_canvas, async_revert_extend) drops its rooms, and every
    scan plan was given them at its upload (ws_maps_scan_create, since scans were first read): once they are gone, the
    plan's placement lays the NEW picture, and every place kept on the old one (its record's details and outlines, its
    passages, flights and lofts: fractions of that picture) would land at the wrong spot through it. Those are not used
    then, as the plan's own furniture and rooms are dropped: the place is built from the rest, never wrong."""
    return isinstance(sc, dict) and "rooms" in sc


PICTURE_KEYS = ("outlines", "s3", "walls", "doors", "other_storeys")   # what a record keeps in its picture's fractions


def _unpictured(rec: dict) -> dict[str, Any]:
    """A record whose plan's picture is no longer the one it was made on (picture_kept), as every reader takes it: its
    places on the old picture (PICTURE_KEYS) left out, so it shows nothing it saw. A copy: what it saw stays written."""
    return {k: v for k, v in rec.items() if k not in PICTURE_KEYS}


def _plan_copy(sc: dict) -> dict[str, Any]:
    """What a place's model reads from a scan's plan itself, copied (2026-12-27): its passages (the doorways its outline
    was closed across, plan_file_import._outline: one link of the rooms a place, never one a file) and its furniture,
    read for a record that kept no objects (a DXF's pieces, kind and height guessed from their footprints; a scan whose
    heights couldn't be read). Nothing from a plan whose picture was cut, turned or extended since its upload
    (picture_kept): that drops its furniture, and its passages, places on the old picture too, would land at the wrong
    spots."""
    if not picture_kept(sc):
        return {"passages": [], "furniture": []}
    pas = [{"a": [float(q["a"][0]), float(q["a"][1])], "b": [float(q["b"][0]), float(q["b"][1])], "confirm": q.get("confirm") is True,
            **({"pocket": True} if q.get("pocket") else {})}
           for q in sc.get("passages") or [] if isinstance(q, dict) and q.get("a") and q.get("b")]
    fur = []
    for it in sc.get("furniture") or []:
        r = it.get("recipe") if isinstance(it, dict) and isinstance(it.get("recipe"), dict) else None
        if r is None or not it.get("at"):
            continue
        fur.append({"kind": r.get("kind"), "label": it.get("label"), "w": r.get("width_m"), "d": r.get("depth_m"), "h": r.get("height_m"),
                    "at": [float(it["at"][0]), float(it["at"][1])], "rotation": float(it.get("rotation") or 0.0), "g": bool(it.get("height_guessed"))})
    return {"passages": pas, "furniture": fur}


def _answers_copy(sc: dict) -> dict[str, Any]:
    """A scan plan's flights and lofts with the owner's answer to each (scan_stairs, scan_lofts: kept on the plan, as
    that card answers them), copied for places_of's one flight and one loft a place (_answers). Never part of what a
    place's model is built from (its cache key): a Keep changes no model. None from a plan whose picture was cut, turned
    or extended since (picture_kept): their outlines are places on the old picture."""
    if not picture_kept(sc):
        return {"stairs": [], "lofts": []}

    def rows(key: str) -> list[dict]:
        return [{"n": x.get("n"), "state": x.get("state") or "open", "outline": [[float(p[0]), float(p[1])] for p in x.get("outline") or []]}
                for x in sc.get(key) or [] if isinstance(x, dict) and len(x.get("outline") or []) >= 3]
    return {"stairs": rows("stairs"), "lofts": rows("lofts")}


_CACHE = "scan_place_cache"
_CACHE_LOCK = threading.Lock()
CACHE_MAX = 48              # places' models kept built: a card opened, Take, Keep and the upload's own read the same one,
                            # and since every reader asks places_now (2026-12-27: the 3D house at each read, the rooms'
                            # links, a correction), one for every place of a house scanned room by room; a place's
                            # model built again replaces its own older one, so the cache holds the house's places, not
                            # their past


def _snapshot(hass: HomeAssistant, rooms: bool = False, also: dict[str, dict] | None = None) -> dict[str, Any]:
    """On the event loop: everything the records and the places are read from, copied, so the work on them runs off the
    loop and never reads a store being changed (a record's details are written once and never edited: a shallow copy
    of it is its copy). {stored, places, maps {id: {kind, name, floor_id, fit, traced, lofts, scan, plan (a scan plan's:
    _plan_copy), stale? (its picture cut, turned or extended since its upload: picture_kept)}}, t {map id: placement},
    cache, rooms? {name: {floor, points}}, doors? {floor id: [[a, b], ...]: the house's own drawn doors and windows,
    Live Aboard's}}. `also`: records not stored yet, read as kept ones (an upload's own, async_record_import: its plan
    is on the house already, and read without its record it would be read from its plan, a second record of one map)."""
    ms, mdl, _fab = _stores(hass)
    hs = _hist(hass)
    stored = {k: dict(r) for k, r in _stored(hs).items()}
    stored.update(also or {})
    have = {r.get("map_id") for r in stored.values()}
    maps: dict[str, dict] = {}
    t: dict[str, dict] = {}
    corrected = _placed_by_corrections(mdl)
    for m in ms.list_maps() if ms is not None else []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        sc = m.get("scan") if isinstance(m.get("scan"), dict) else {}
        placed = sc.get("placed") if isinstance(sc.get("placed"), dict) else {}
        rb = m.get("room_bounds") if isinstance(m.get("room_bounds"), dict) else {}
        by = _owner_placed(sc, corrected.get(str(m["id"])) or {}, mdl.map_transform(m["id"]) if mdl is not None else None) if m.get("kind") == "scan" else {}
        maps[m["id"]] = {"id": m["id"], "kind": m.get("kind"), "name": str(m.get("name") or ""), "floor_id": str(m.get("floor_id") or DEFAULT_FLOOR_ID),
                         "fit": bool(placed.get("fit")), "traced": list(rb), "lofts": len(sc.get("lofts") or []),
                         "scan": _scan_copy(sc) if m.get("kind") == "scan" and m["id"] not in have else None,
                         **({"plan": _plan_copy(sc), "answers": _answers_copy(sc)} if m.get("kind") == "scan" else {}),
                         **by,
                         **({"stale": True} if m.get("kind") == "scan" and isinstance(m.get("scan"), dict) and not picture_kept(sc) else {})}
        tr = mdl.map_transform(m["id"]) if mdl is not None else None
        if isinstance(tr, dict):
            t[m["id"]] = dict(tr)
    out = {"stored": stored, "places": copy.deepcopy((getattr(hs, "data", None) or {}).get(PLACES) or {}), "maps": maps, "t": t,
           "cache": hass.data.setdefault(DOMAIN, {}).setdefault(_CACHE, {})}
    if rooms and mdl is not None:
        out["rooms"] = {n: {"floor": str(g.get("floor_id") or DEFAULT_FLOOR_ID), "points": [[float(p[0]), float(p[1])] for p in g["points_m"]]}
                        for n, g in (mdl.room_geometry_m() or {}).items() if isinstance(g, dict) and isinstance(g.get("points_m"), list) and len(g["points_m"]) >= 3}
        h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
        doors: dict[str, list] = {}
        for o in (h3.get("openings") or {}).values() if isinstance(h3.get("openings"), dict) else ():
            if isinstance(o, dict) and o.get("a_m") and o.get("b_m"):
                doors.setdefault(str(o.get("floor_id") or DEFAULT_FLOOR_ID), []).append([[float(o["a_m"][0]), float(o["a_m"][1])],
                                                                                       [float(o["b_m"][0]), float(o["b_m"][1])]])
        out["doors"] = doors
    return out


HAND_LINEUP = "hand_lineup"  # on a scan plan (maps store, scan.hand_lineup): the owner's last line-up of it by hand, {at, pose
                             # (where it left the plan), before (where the plan stood before it)}, as scan_lofts.pose keeps a
                             # placement (async_mark_lined_up; a floor's move carries both, floor_stack._carry_scans)


def _pose_t(p: Any) -> dict | None:
    """A placement kept as scan_lofts.pose keeps it, as a placement record again (None for none)."""
    from .scan_lofts import POSE_KEYS  # noqa: PLC0415
    try:
        return dict(zip(POSE_KEYS, (float(v) for v in p))) if isinstance(p, list) and len(p) == len(POSE_KEYS) else None
    except (TypeError, ValueError):
        return None


async def async_mark_lined_up(hass: HomeAssistant, map_id: str, was: Any) -> bool:
    """A scan plan just placed through fabric_map_reanchor (the one writer of a placement by hand: Mapping's Align editor
    and the iPhone app's line-up page both save through it; review 2026-12-28 of round 5c, on the owner's house: his
    line-up on the phone's page told the scans' records nothing), `was` its placement before. Where it moved, the
    owner's line-up is kept on its plan (HAND_LINEUP), so the scan reads lined up by hand for certain (_placed: one read
    from its plan, whose upload's placement nobody kept, too) and its place may stand on it (build_place's anchor); where
    nothing moved (an Align Save with nothing changed), nothing is kept; where it was put back where its upload had it, or
    where his last line-up of it found it (the app's own Undo), his line-up is gone, never kept as a new one (re-check
    2026-12-29 of round 5d, C-1). True where it wrote; the caller saves the maps store."""
    from .scan_lofts import pose  # noqa: PLC0415
    ms, mdl, _fab = _stores(hass)
    m = ms.get_map(map_id) if ms is not None and map_id else None
    if not isinstance(m, dict) or m.get("kind") != "scan" or not isinstance(m.get("scan"), dict) or mdl is None:
        return False
    now = mdl.map_transform(map_id)
    if not fabric_truth.placement_is_readable(now) or _stands(now, was):
        return False
    sc = m["scan"]
    old = sc.get(HAND_LINEUP) if isinstance(sc.get(HAND_LINEUP), dict) else None
    await async_get_store(hass)
    rec = record_of(hass, map_id)
    upload = rec.get("placement") if rec is not None and (not rec.get("backfilled") or rec.get("placement_known")) else _pose_t(_scan_copy(sc)["pose"])
    if _stands(now, upload) or (old is not None and _stands(now, _pose_t(old.get("before")))):
        sc.pop(HAND_LINEUP, None)                     # put back: no line-up of his stands
        return old is not None
    sc[HAND_LINEUP] = {"at": _now(), "pose": pose(now), "before": pose(was)}
    return True


def _placed_by_corrections(mdl: Any) -> dict[str, dict[str, Any]]:
    """Each scan plan a correction that stands placed (scan_correct's ledger, LEDGER), {map id: {own: (when, stands),
    side: when}}: `own` where the correction was made from that scan (its own entry's "scan", a whole floor's scan, or a
    scan lined up by hand on a measured map, its entry's "plan"), the owner's press placing that scan, and whether it still
    stands as the correction left it (the entry's fingerprint, scan_correct._fp); `side` where a correction laid another
    scan whose rooms it used on them ("scan:<id>": review 2026-12-28 of round 5c, on the owner's house a correction from one
    room's scan turned another scan, read from its plan, half round, and it still read as placed by its upload). Either
    makes the scan the owner's to move (_placed); only `own` makes it one he placed himself (_owner_placed: re-check
    2026-12-29 of round 5d, B-1: a side effect is never what a place is carried onto). A correction undone is out of the
    ledger, and says nothing."""
    from .scan_correct import LEDGER, _fp  # noqa: PLC0415
    out: dict[str, dict[str, Any]] = {}
    led = (getattr(mdl, "data", None) or {}).get(LEDGER) if mdl is not None else None
    t = lambda mid: mdl.map_transform(mid) if callable(getattr(mdl, "map_transform", None)) else None  # noqa: E731
    for key, e in (led or {}).items() if isinstance(led, dict) else ():
        if not isinstance(e, dict) or e.get("with") or not isinstance(e.get("placements"), dict):
            continue
        pl, at = e["placements"], str(e.get("at") or "")
        own = e.get("scan_id") or e.get("floor_scan")
        mine = [(own, "scan")] if own and "scan" in pl else []
        mine += [(key, "plan")] if key == e.get("scan_id") and "plan" in pl else []
        for mid, k in mine:
            stands = isinstance(pl[k], dict) and pl[k].get("after") == _fp(t(str(mid)))
            if (out.get(str(mid), {}).get("own") or ("",))[0] <= at:
                out.setdefault(str(mid), {})["own"] = (at, stands)
        for k in pl:
            if str(k).startswith("scan:"):
                mid = str(k)[5:]
                out.setdefault(mid, {})["side"] = max(out.get(mid, {}).get("side") or "", at)
    return out


def _owner_placed(sc: dict, corr: dict[str, Any], t: Any) -> dict[str, Any]:
    """Pure. What a scan plan's snapshot says of who placed it since its upload: hand_at (when the owner last placed it
    himself: his line-up kept on it, HAND_LINEUP, or a correction made from it), owner (it still stands where that left
    it: a place may be laid on it by itself, _onto_owner), carried_at (a correction moved it laying another scan's rooms,
    and he placed it himself no later: it is his to move, never one a place is carried onto)."""
    hl = sc.get(HAND_LINEUP) if isinstance(sc.get(HAND_LINEUP), dict) else None
    said = [(str(hl.get("at") or ""), _stands(t, _pose_t(hl.get("pose"))))] if hl else []
    said += [corr["own"]] if corr.get("own") else []
    out: dict[str, Any] = {}
    if said:
        at, stands = max(said, key=lambda x: x[0])
        out.update(hand_at=at, owner=bool(stands))
    if corr.get("side") and corr["side"] > str(out.get("hand_at") or ""):
        out["carried_at"] = corr["side"]
    return out


def _where_s(snap: dict, rec: dict) -> Any:
    """Where a record's scan stands now: its plan's placement; None for a record whose plan is gone (in_force: it
    stands nowhere, never at where it was added)."""
    t = snap["t"].get(rec.get("map_id")) if in_force(rec, snap["maps"]) else None
    return t if fabric_truth.placement_is_readable(t) else None


def _floor_now(snap: dict, rec: dict) -> str:
    """The floor a record's scan is on now: its plan's (a scan plan moved to another floor takes its scan with it; review
    2026-12-27), the floor it was added to for a record whose plan is gone. A place's own floor is _place_floor's."""
    m = snap["maps"].get(rec.get("map_id")) if in_force(rec, snap["maps"]) else None
    return str((m or {}).get("floor_id") or rec.get("floor_id") or DEFAULT_FLOOR_ID)


def _records_of(snap: dict) -> list[dict[str, Any]]:
    """Pure. Every scan's record, the oldest first: those kept, and one read from each scan plan that has none (each
    with its place: _linked). A record whose plan's picture was cut, turned or extended since (the snapshot's stale:
    picture_kept) is read without its places on the old picture (_unpictured), by every reader alike."""
    order = {mid: i for i, mid in enumerate(snap["maps"])}
    old = [_backfilled(m, snap["t"].get(mid)) for mid, m in snap["maps"].items() if m.get("kind") == "scan" and m.get("scan") is not None]
    # One plan is one file (review 2026-12-28, round 5): a record read from a plan and kept (at an upload, so its place
    # outlives the plan) for a plan whose upload's own record is kept too is not read; it stays stored as it is.
    real = {r.get("map_id") for r in snap["stored"].values() if not r.get("backfilled")}
    kept = [r for r in snap["stored"].values() if not (r.get("backfilled") and r.get("map_id") in real)]
    # The ones read from their plans first, in the plans' order; then the kept ones as they were added (a stable sort by
    # their time keeps two added in the same second in that order).
    every = sorted(old, key=lambda r: order.get(r.get("map_id"), 10 ** 6)) + sorted(kept, key=lambda r: str(r.get("at") or ""))
    every = [_unpictured(r) if (snap["maps"].get(r.get("map_id")) or {}).get("stale") else r for r in every]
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
    """Pure. Every scan before `rec` of the same room or floor, oldest first: on its floor now (_floor_now), sharing a room, or with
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
        if r.get("map_id") == rec.get("map_id") or r.get("file") in PLAN_FILES or not in_force(r, snap["maps"]) \
                or _floor_now(snap, r) != _floor_now(snap, rec):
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
        # The new record read as kept (review 2026-12-28, round 5): taken after the snapshot, its plan, on the house since
        # the upload added it, was read from the plan too, and that second record of the same plan, joining the place, was
        # kept below beside the real one.
        snap = _snapshot(hass, also={rec["id"]: rec})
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
            for k in ("dropped", "accepted", "kept", "rooms"):
                if joined.get(k):
                    dec[pid] = mine = {**mine, k: list(dict.fromkeys([*(mine.get(k) or []), *joined[k]]))}
            if joined.get("replaced"):                 # the re-places of both, in the order they were done: Undo is the newest
                                                       # standing one's (_live_replace), whichever place's it was
                led = sorted([*(mine.get("replaced") or []), *joined["replaced"]], key=lambda e: str(e.get("at") or ""))
                dec[pid] = mine = {**mine, "replaced": led[-REPLACE_LEDGER_MAX:]}
        # A place made or joined at an upload is this version's: the update's once-only re-place never looks at it (an
        # upload re-places its own place where it covers more rooms: async_after_upload).
        if not (dec.get(pid) or {}).get("once"):
            dec[pid] = {**(dec.get(pid) or {}), "once": {"at": _now(), "by": "upload"}}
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
        snap = _snapshot(hass, rooms=True)
        rec = next((r for r in snap["stored"].values() if r.get("map_id") == info["id"] and not r.get("backfilled")), None)
        if rec is None or not rec.get("rescan_of"):
            return
        words, lofts, counts = await hass.async_add_executor_job(_built_on, snap, rec["id"], frame)
        if lofts:
            ms = _stores(hass)[0]
            m = ms.get_map(info["id"]) if ms is not None else None
            if m is not None:
                m.setdefault("scan", {}).update(lofts)
                await ms.store.async_save(ms.data)
        _report(hass, words)
        _count(hass, counts)
    except Exception:  # noqa: BLE001 — the scan is kept either way; only its place's sum is not said
        _quiet_error("scan_history:place")
        return
    try:
        await _replace_at_upload(hass, info["id"])
    except Exception:  # noqa: BLE001 — the scan stands as its upload placed it; its card suggests the re-place
        _quiet_error("scan_history:replace_upload")


async def _replace_at_upload(hass: HomeAssistant, map_id: str) -> None:
    """A later scan joined its place and made it cover a drawn room it didn't cover without it (the section's words,
    "At upload ... when the place now covers more rooms": review 2026-12-27, round 3, _adds_room), and the place wants
    its re-place (replace_plan: it covers a drawn room it isn't placed on, or pokes out of those it is, and a fit over
    the rooms it covers is clearly better): re-placed by itself, after a backup, with Undo, where every lined-up scan of
    it was placed by its upload for certain (replace_plan's "auto": never one lined up by hand, or one whose upload's
    placement isn't known, whose card suggests it instead), and never where an earlier re-place of it was undone (the
    owner said no to it once). A place that wanted its re-place before this scan came (one standing where a restored
    backup put it among them) keeps its card's suggestion: the scan didn't change what it covers. A first scan, and any
    other upload, stands as its upload placed it."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    async with _lock(hass):
        snap, every = await _every(hass, rooms=True)
        rec, model = await hass.async_add_executor_job(_place_of, snap, every, map_id)
        plan = model.get("replace") or {}
        dec = snap["places"].get(model["id"]) or {}
        if plan.get("state") != "auto" or any(isinstance(e, dict) and e.get("undone") for e in dec.get("replaced") or []):
            return
        if not await hass.async_add_executor_job(_adds_room, snap, every, rec, model):
            return
        backup_id = await _auto_backup(hass, "Before placing a room scan's place over every room it covers", REPLACE_BACKUP_KEYS, mark_absent=True)
        if not backup_id:
            _report(hass, ["replace_waits"])
            return
        await _write_replace(hass, await async_get_store(hass), model["id"], plan, backup_id, "upload")
    _report(hass, ["replaced_upload"])


def _adds_room(snap: dict, every: list[dict], rec: dict, model: dict) -> bool:
    """Pure (off the loop). Whether scan `rec` makes its place (`model`) cover a drawn room the place doesn't cover
    without it: the rooms its other scans (not left out by the owner) cover together where they stand, their own model."""
    others = {m["id"] for m in model.get("members") or [] if not m["dropped"] and m["id"] != rec["id"]}
    without = place_model(snap, rec, every, only=others).get("rooms") if others else []
    return bool(set(model.get("rooms") or []) - set(without or []))


def _count(hass: HomeAssistant, counts: dict[str, int]) -> None:
    """The usage report's counts of a place's details (seen_by_2, unsure: SCAN_HISTORY_WORDS), each by how many."""
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w, n in counts.items():
            if n:
                bump(hass, "scan_history:" + w, int(n))
    except Exception:  # noqa: BLE001 — the report never stops a scan
        _quiet_error("scan_history:count")


def _built_on(snap: dict, rid: str, frame: dict) -> tuple[list[str], dict | None, dict[str, int]]:
    """Pure (off the loop). A later scan of a place, at its upload: what it added to the place (the usage report's
    words), the lofts the place's scans show together laid on this scan's record where they show more than any of
    them does alone (its card offers them, scan_lofts.py), and the place's details seen by two captures or more and
    unsure ones (the report's counts: seen_by_2, unsure)."""
    every = _records_of(snap)
    rec = next(r for r in every if r["id"] == rid)
    model = _model_for(snap, rec, every)
    details = [x for k in ("walls", "openings", "objects", "floors") for x in model[k]]
    counts = {"seen_by_2": sum(1 for x in details if x.get("captures", 0) >= 2), "unsure": sum(1 for x in details if x.get("unsure"))}
    row = next((x for x in model["scans"] if x["id"] == rec["id"]), {})
    # The place's size in captures (2026-12-27: scanning sessions, never files: a capture exported twice is one).
    n = len(set((model.get("capture") or {}).values()))
    words = ["rescan", *(["place_2" if n == 2 else "place_3_5" if n <= 5 else "place_6up"] if n >= 2 else [])]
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
            return words, None, counts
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
    return words, lofts, counts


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
        if not isinstance(led, dict) or led.get("with") or pid == map_id:   # keyed by the scan itself: placed, no plan corrected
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
    """Every scan plan's record as its Library row shows it, {map_id: summary, with replace {state: replaced | suggest |
    auto, rooms} where its place was placed over every room it covers, or wants to be}; the corrections read again."""
    ms, mdl, _fab = _stores(hass)
    if ms is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS))
    hs = await async_get_store(hass)
    stored = _stored(hs)
    changed = False
    for rid, rec in list(stored.items()):
        new = _synced(mdl, ms, rec)
        if new is not None:
            stored[rid] = {**rec, "corrected": new}
            changed = True
    if changed:
        try:
            await hs.async_save()
        except Exception:  # noqa: BLE001 — what the corrections say now is read again each time; the next save writes it
            _quiet_error("scan_history:history_save")
    every = await hass.async_add_executor_job(_records_of, _snapshot(hass))
    # Each scan's place over the rooms it covers (2026-12-27): its row says a re-place done (with Undo on its card) or
    # suggested, for a place of one scan too, so the card is opened for it (places_now: the models kept while nothing
    # changes).
    standing: dict[str, dict] = {}
    try:
        for p in await places_now(hass):
            rp = p.get("replace") or {}
            if rp.get("state") in ("replaced", "suggest", "auto"):
                live = next((e for e in reversed(rp.get("ledger") or []) if not e.get("undone")), {})    # the standing one, as its Undo
                said = {"state": rp["state"], "rooms": live.get("rooms_after") if rp["state"] == "replaced" else (rp.get("fit") or {}).get("rooms")}
                standing.update({m["map_id"]: said for m in p.get("members") or [] if not m.get("dropped")})
    except Exception:  # noqa: BLE001 — the rows say the rest
        _quiet_error("scan_history:replace_rows")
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
        out[r["map_id"]] = {**summary(r, every, _ledger_rows(mdl, ms, r.get("map_id")) if r.get("backfilled") else None,
                                     bool(old) and old.get("map_id") not in have, places),
                            **({"replace": standing[r["map_id"]]} if r["map_id"] in standing else {})}
    return {"ok": True, "scans": out}


# ══ The place: every scan of it built on the ones before (the owner, 2026-12-21: "every lidar scan of the same place
# will have a different set of details, make sure they build on each other") ══════════════════════════════════════
# A place is a room, an open area or a floor: the scans of it are the ones _linked links (on its floor, sharing a room
# or covering one another; a scan joining two places makes them one), each record carrying its place's id (the first
# scan's). Its model is built, oldest scan first, from every scan not left out (`dropped`), by one method for every
# detail:
#   line up   each scan is laid on the walls already known (fit_lines: walls, with doors to say where walls alone could
#             slide; furniture never), the house's coordinates fixed: the first scan lies where it was placed, and the
#             first is the one the owner lined up by hand last (its placement no longer the one its upload gave it, or
#             his line-up or a correction of it on record: _placed, HAND_LINEUP), else the oldest. A scan placed by its
#             upload, or lined up by hand since, is looked for near where it stands; one placed by neither, wide
#             (REG_GLOBAL, each quarter turn), and so is one placed by its upload that doesn't line up there or lines
#             up where its window ends, and an older line-up by hand on a newer one (drawn there; moved only when he
#             presses it). It is lined up when most of what it and the place share lies on the other (REG_MIN of the
#             smaller side, where they meet: a whole floor after a room lines up on that room), their walls coincide
#             within a wall's thickness where both have walls (REG_AGREE), and neither's walls stand in the floor the
#             other saw open (the free-space test, free_space: what tells a line-up from a match by chance). One that
#             won't line up is LEFT OUT of the place and its card says so (never merged where it happens to stand);
#             one that meets nothing known yet is tried again once the scans after it are in
#   match     each detail joins the one already known that is the same by its geometry (RoomPlan's ids differ between
#             scans): a wall along a known wall within WALL_MOVED_M (a wall's thickness), a door or window of the
#             same kind within DOOR_SAME_M, the nearest object of the same kind within OBJECT_SAME_M (each known one
#             taken once, the nearest pairs first, the other file of its own capture before them: _pair_objects), a
#             floor surface at the same height covering the same ground, a room label of the same word within LABEL_SAME_M
#             (a passage, door or window new to the place takes a name of its own, uid, the scan's and its place there:
#             what a room link's id is made from, never its place in the list)
#   build     a detail nobody saw before is added (nothing seen before is lost because a later scan missed it). One
#             seen again is FUSED (2026-12-27, the owner: "a double scan is smart enough to choose the best info from
#             both scans and improve the overall accuracy"): each capture's word on it is kept (one word a capture,
#             weighed by RoomPlan's own confidence in it, weight_of) and the detail is their weighted mean where they
#             agree within the scans' own error: a wall's direction and place across it where they agree within AGREE_M
#             (its stretch the union of all), its foot and top where those agree within AGREE_M (else the lowest foot,
#             and the highest top with its profile: a scan that looked up saw more); a door's or window's ends, sill
#             and head, its kind the heaviest's; an object of the same kind (any kind, where one side's kind was only
#             guessed) whose size agrees within OBJECT_SIZE_AGREE and whose middle within OBJECT_AGREE_M, its middle,
#             size, base, height and turn, its kind the heaviest's; one whose size or middle doesn't agree (a chair
#             moved 0.4 m between two captures) is never a mean of two places it stood, and one piece, never two: it
#             stands where the newest capture that looks complete in its room part saw it (by its own time: the owner's
#             "If they look complete the new one wins"), else where the oldest did; a floor surface
#             the union of all, its height their mean. n captures that agree put a wall about 1/sqrt(n) of one scan's
#             error from where it is, and each fills what another missed. Every detail says which captures saw it
#             (seen_by, captures), their weight together and whether it is unsure (seen by one capture, weight
#             UNSURE_WEIGHT or less: a RoomPlan "low"), never left out for it. A wall beside a known one, further than
#             WALL_MOVED_M from it, is another wall (a closet's front, a wall built in front of one) where this scan
#             sees the known one too, or could not have seen it (behind the new one): added, both kept
#   differ    a wall beside a known one where this scan should have seen the known one, in the space it scanned, and
#             doesn't, has moved: a CHANGE, one per known wall (the pieces of this scan's wall along it together); so
#             is one along a known wall further from it than the scans' own error (AGREE_M, within a wall's thickness:
#             never averaged, research: "where sources disagree by more than the weaker one's known error, show the
#             difference"). A stair of the same kind found elsewhere while its old place went unseen is a change too.
#             Accepted, the later one wins; kept, the model keeps what it had. A change is named by the known detail's
#             own name (the scan that first saw it and its place in that scan's record) and the later scan's, so an
#             answer stays with that detail whatever is left out, put back or pruned since. Furniture is never asked
#             about (below)
#   furniture the owner's rule, 2026-12-27: "If they look complete the new one wins". In each room part of the place
#             (a drawn room it covers, rooms_covered; with none, the place as a whole), the newest capture (by its own
#             time: the day its file says, else when it was uploaded; never the order it lined up in) that looks
#             complete there (its walls along COMPLETE_WALLS of the part's fused walls, its floor, else its outline, over
#             COMPLETE_FLOOR of the part) and holds object data there (a piece of its own in that part: a file with no
#             furniture never decides any) decides its furniture: its pieces stand, an older piece matching one combined
#             with it, an older piece it doesn't have gone (it saw that part whole and the piece wasn't there). A newer
#             capture that doesn't look complete there removes nothing and moves nothing: its pieces are added, the older
#             stay where they were seen (build)
#   sessions  two files of one capture (a DXF and the RoomPlan JSON exported from the same OpenPlan3D scan) are one
#             capture, not two that agree, where where they came from says they may be (_one_session: the same file, or
#             two added within PAIR_S of each other; two read from their plans by their geometry alone; never a scan
#             added since records were kept with one from before) and their geometry confirms it: after lining up
#             their walls coincide to SAME_CAPTURE_M nearly everywhere (two separate captures never do: a phone scan
#             repeats to about 5 cm), with the same wall length, and no day either file says differs. A scan that won't
#             line up with the place (it meets it and doesn't agree, REG_AGREE) is left out and heard apart as not lined
#             up (_heard). ONE voice: each detail takes each attribute from the file that measured it
#             (RoomPlan's JSON or USDZ: measured sizes, heights, sills and heads, kinds, confidence) before a DXF's
#             (guessed heights, no confidence), the other filling only what is missing (_one_capture)
#   outside   a part of the place standing in no drawn room (a room not on the plan) is never drawn as if it fitted:
#             each detail there more than OUTSIDE_M outside every drawn room of the floor says so (outside)
#   beyond    a piece a scan saw through an opening, beyond the space it measured (its footprint mostly outside that
#             scan's own floor, else its outline, past BEYOND_M: review 2026-12-27, a table seen through the doorway into
#             the next room stood across the wall line), says so (beyond, where every capture that saw it saw it so):
#             drawn lighter, said on the card, never left out, and never what decides a room part's furniture
# What is built on the model: the lofts (loft_finder.find_lofts over the place's combined heights, as one scan's are
# read; a loft seen partly in two scans is found from both) and each room's outline offered (every lined-up scan's
# outline of that room together, laid on the model: a later scan that missed an alcove doesn't shrink the room). A
# place's model is built once for the same records, placements and answers (CACHE_MAX kept), off the event loop. The
# opt-in report counts scans per place in bands, details a later scan added, changes shown and answered, scans left out
# or put back.
REG_MIN = 0.55              # lined up: more than half of what the scan and the place share lies on the other (and a margin)
REG_AGREE = 0.5             # ...from either side's walls where they meet: half of them at least on the other's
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
TWIN_SAME_M = 0.1           # a piece the other file of the same capture says this near is that piece, paired first: the
                            # two files agree to the centimetre (SAME_CAPTURE_M), and two chairs side by side stand
                            # four times this apart
LABEL_SAME_M = 1.5
FLOOR_SAME_M = 0.2
# What one capture's word on a detail is worth (2026-12-27): RoomPlan's own confidence in it ...
Q_WEIGHT = {"high": 1.0, "medium": 0.6, "low": 0.3}
NO_Q_WEIGHT = 0.6           # ... measured with none said (a USDZ, a DXF's walls and doors, a record made before records kept it): as medium
GUESSED_WEIGHT = 0.3        # ... an object whose kind and height were guessed from its footprint (a DXF's): as low
UNSURE_WEIGHT = 0.3         # a detail one capture saw, weighing this or less, is unsure (drawn lighter, never left out)
AGREE_M = 0.10              # two captures this near agree, and are averaged: about twice the best phone app's 5 cm error
                            # (ISPRS 2026, in "House mapping hard cases"); further apart they disagree (a change, as a wall
                            # beyond WALL_MOVED_M), and a wall's foot or top further apart takes the lowest or highest
OBJECT_SIZE_AGREE = 0.25    # two captures' pieces of the same kind agree in size within this share each way (a chair is
                            # a chair seen from two sides; a sofa seen half is not averaged with one seen whole)
OBJECT_AGREE_M = 0.15       # ...and in place with their middles this near, and only then is the piece their mean
                            # (review 2026-12-27: averaged up to OBJECT_SAME_M, a chair moved 0.4 m was drawn halfway,
                            # where it never stood): the walls' AGREE_M and what a piece's box adds to it (RoomPlan fits a
                            # box to a shape it saw from some sides only, its middle a few centimetres off between two
                            # captures), the same line WALL_MOVED_M draws between a wall seen again and a wall moved.
                            # Further apart (within OBJECT_SAME_M) it is still one piece, standing where the newest
                            # capture that looks complete there saw it, else where the oldest did: never a mean, and
                            # never drawn twice (review 2026-12-27, round 3: paired only within this, a scan's ordinary
                            # 20-40 cm scatter drew each piece twice)
COMPLETE_WALLS = 0.85       # a capture looks complete in a room part with its walls along this share of the part's fused
COMPLETE_FLOOR = 0.85       # walls, and its floor (else its outline) over this share of the part: a scan that saw the room
                            # whole, leaving a corner behind a wardrobe, and never one that saw half of it
OUTSIDE_M = 0.3             # a detail or an outline this far outside every drawn room is outside them: a wall's thickness
                            # and the scans' placement error, so a wall on a room's edge is in it
OUTSIDE_SHARE = 0.10        # a place pokes outside the rooms it is placed on along this share of its outline or more
BEYOND_M = 0.15             # a piece's footprint this far past its scan's own floor (else outline) is still on it: a piece
                            # against a wall, its box leaning a little past where the floor was traced (the scans' error)
BEYOND_SHARE = 0.5          # ...and one with less than this share of its footprint on it was seen through an opening,
                            # beyond the space the scan measured (mostly outside)
PLACES = "scan_places"      # the records' store: {place id: {dropped: [record ids], accepted: [change keys], kept: [change keys],
                            # rooms: the drawn rooms it covers as last placed, replaced: [the re-place ledger, oldest first],
                            # once: the once-only marker of the re-place after the update (2026-12-27), tries: the starts its
                            # re-place by itself failed at, REPLACE_TRIES at most}}
REPLACE_PASS = "replace_pass"   # ...and beside it {at, by: "update" | "restore"}: the update's pass is done on this house, never
                                # run again: written when it has looked at every place, and by a restore (async_after_restore)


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


def _category_of(kind: Any, label: Any) -> str:
    """A scan plan's furniture piece's kind as RoomPlan names it (the category ws_house3d_import.roomplan_piece drew it
    from): its builder's kind read back (a dresser is RoomPlan's storage), a plain box by its name ("Washer dryer":
    washerDryer)."""
    from .ws_house3d_import import ROOMPLAN_KINDS  # noqa: PLC0415
    back = {v: k for k, v in ROOMPLAN_KINDS.items()}
    if kind in back:
        return back[kind]
    words = str(label or "").split()
    return (words[0].lower() + "".join(w.capitalize() for w in words[1:])) if words else "unknown"


def _furniture_objects(plan: dict, t: Any) -> list[dict]:
    """A scan plan's furniture (_plan_copy) as a record's objects in the house's metres through placement `t`: each its
    footprint (its size turned as the plan turns it), base on the floor, height, and `g` where its kind and height were
    guessed (a DXF's)."""
    turn0 = float(t.get("rotation_rad") or 0.0)
    out = []
    for n, it in enumerate(plan.get("furniture") or []):
        w, d, h = (_num(it.get(k)) for k in ("w", "d", "h"))
        if not w or not d:
            continue
        cx, cy = fabric_truth.placement_metres(t, it["at"][0], it["at"][1])
        out.append({"c": _category_of(it.get("kind"), it.get("label")), "poly": _box_poly(cx, cy, w, d, math.radians(it["rotation"]) + turn0),
                    "b": 0.0, "h": h, "i": n, **({"g": 1} if it.get("g") else {})})
    return out


def _house_details(rec: dict, t: Any, plan: dict | None = None) -> dict[str, list]:
    """A record's details in the house's metres through placement `t`, each with its place in the record (`i`) and its
    confidence (`q`) where the file said one, and its rooms' outlines (what the scan saw the inside of). A record from
    before details were kept: its walls, doors and outlines only. `plan` (_plan_copy): the plan's passages, and its
    furniture for a record that kept no objects. Each object says whether it stands beyond what this scan measured
    (_beyond: on its own floor surfaces, else its outlines)."""
    if not fabric_truth.placement_is_readable(t):
        return {}
    at = lambda f: [round(v, 3) for v in fabric_truth.placement_metres(t, float(f[0]), float(f[1]))]  # noqa: E731
    line = lambda q: [at(q[:2]), at(q[2:4])]  # noqa: E731
    keep = lambda x, keys: {k: x[k] for k in keys if x.get(k) is not None}  # noqa: E731
    outlines = [{"poly": [at(p) for p in P]} for P in rec.get("outlines") or [] if len(P) >= 3]
    plan = plan or {}
    passages = [{"line": [at(q["a"]), at(q["b"])], "confirm": q.get("confirm") is True, **({"pocket": True} if q.get("pocket") else {})}
                for q in plan.get("passages") or []]
    d = rec.get("s3") if isinstance(rec.get("s3"), dict) else None
    if d is None:
        # A record with no details kept (s3): its walls are its rooms' outlines' edges, `traced`: a line an outline was
        # closed along, across an opening too, never a wall it measured (the free-space test never takes one for a wall).
        # Records and their details came in one version (0.38.369), so in a house these are the scans read from their
        # plans (_backfilled); such a scan's own walls are never evidence against a line-up, only the other's are.
        return {"walls": [{"line": line(q), "i": n, "traced": True} for n, q in enumerate(rec.get("walls") or [])],
                "openings": [{"line": line(q), "kind": "door"} for q in rec.get("doors") or []], "outlines": outlines,
                "objects": _beyond(_furniture_objects(plan, t), [o["poly"] for o in outlines]), "passages": passages}
    objects = [{"c": x.get("c"), "poly": [at(q) for q in x["p"]], "b": x.get("b"), "h": x.get("h"), "i": n, **keep(x, ("q",))}
               for n, x in enumerate(d.get("objects") or []) if len(x.get("p") or []) >= 3]
    floors = [{"poly": [at(q) for q in x["p"]], "h": x.get("h"), **keep(x, ("q",))} for x in d.get("floors") or [] if len(x.get("p") or []) >= 3]
    return {"walls": [{"line": line(w["w"]), "i": n, **keep(w, ("foot", "top", "profile", "q"))} for n, w in enumerate(d.get("walls") or [])],
            "doors": [{"line": line(x["w"]), "foot": x.get("foot"), "top": x.get("top"), **keep(x, ("q",))} for x in d.get("doors") or []],
            "openings": [{"line": line(x["w"]), **keep(x, ("kind", "sill", "head", "q"))} for x in d.get("openings") or []],
            "floors": floors, "objects": _beyond(objects or _furniture_objects(plan, t), [f["poly"] for f in floors] or [o["poly"] for o in outlines]),
            "sections": [{"l": x.get("l"), "at": at(x["at"])} for x in d.get("sections") or [] if x.get("l")], "outlines": outlines,
            "passages": passages}


def _beyond(objects: list[dict], floor: list[list]) -> list[dict]:
    """A scan's pieces, each marked `beyond` where it was seen through an opening, beyond the space the scan measured:
    less than BEYOND_SHARE of its footprint on the scan's own floor (`floor`: its floor surfaces, else its rooms'
    outlines, in the same metres), a point within BEYOND_M of it counting as on it. With no floor to tell by, unmarked."""
    floor = [F for F in floor if len(F) >= 3]
    if not floor:
        return objects
    def on(p: Any) -> bool:
        return any(RP._inside(list(p), F) or min(RP._seg_gap(p, F[i - 1], F[i]) for i in range(len(F))) <= BEYOND_M for F in floor)  # noqa: SLF001
    out = []
    for o in objects:
        pts = RP._room_samples([tuple(p) for p in o["poly"]]) or [_centre(o["poly"])]  # noqa: SLF001
        out.append({**o, "beyond": sum(1 for p in pts if on(p)) < BEYOND_SHARE * len(pts)})
    return out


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


PAIR_S = 30 * 60           # two files added this near in time may be one capture's (a DXF and the RoomPlan JSON exported
                           # from one scanning session, added one after the other); added further apart, a scan of the
                           # place is a new capture, a rescan, whatever its walls say


def _when_s(at: Any) -> float | None:
    """A record's `at` (when it was added, UTC) in seconds, or None where it says none (a scan read from its plan)."""
    try:
        return float(calendar.timegm(time.strptime(str(at), "%Y-%m-%dT%H:%M:%SZ"))) if at else None
    except ValueError:
        return None


def _one_session(a: dict, b: dict) -> bool:
    """Whether two scans' files may be one capture by where they came from (review 2026-12-28, round 5: by geometry
    alone, two good scans of one room passed as one, and a rescan counted as no new capture): the same file (its sha)
    always; two files of different kinds (a DXF with its JSON, a JSON with its USDZ: one capture's exports are never
    two of one kind, review 2026-12-28, round 5c) added within PAIR_S of each other; two that say no time (read from
    their plans, from before records were kept), by their geometry alone, as before; never one that says when it was
    added with one that doesn't (a scan added since records were kept is a new capture of a place scanned before them).
    _same_capture's geometry must still confirm it: it never makes one on its own."""
    if a.get("sha") and a.get("sha") == b.get("sha"):
        return True
    ta, tb = _when_s(a.get("at")), _when_s(b.get("at"))
    if ta is None and tb is None:
        return True
    if ta is None or tb is None:
        return False
    return abs(ta - tb) <= PAIR_S and bool(a.get("file")) and bool(b.get("file")) and a["file"] != b["file"]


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


def weight_of(d: dict) -> float:
    """What one capture's word on a detail is worth: RoomPlan's own confidence in it (Q_WEIGHT), else NO_Q_WEIGHT for
    what was measured with none said, GUESSED_WEIGHT for an object whose kind and height were guessed (`g`)."""
    q = d.get("q")
    if q in Q_WEIGHT:
        return Q_WEIGHT[q]
    return GUESSED_WEIGHT if d.get("g") else NO_Q_WEIGHT


def _measured(d: dict, kind: str) -> bool:
    """Whether a file measured this detail (RoomPlan's JSON or USDZ) rather than drew it (a DXF): a wall or raised door
    with its heights, an opening with its sill, head or confidence, an object not guessed; a floor surface (only a
    measured file has one) always."""
    if kind in ("walls", "doors"):
        return d.get("top") is not None or d.get("foot") is not None
    if kind == "openings":
        return any(d.get(k) is not None for k in ("sill", "head", "q"))
    if kind == "objects":
        return not d.get("g")
    return True


def _one_capture(ob: dict, new: dict, kind: str) -> dict:
    """One capture's word on a detail, said again: by its other file (a DXF and the JSON of one scan) or by another piece
    of the same scan along one known wall. Each attribute from the file that measured it (_measured: RoomPlan's JSON or
    USDZ before a DXF), the other filling only what is missing; never `g` (a measured piece is no guess for being said
    by a DXF too). A wall's stretch the union of the two (each may have seen more of it): its place is the same anyway
    (that is what made them one capture)."""
    first, other = (new, ob) if _measured(new, kind) and not _measured(ob, kind) else (ob, new)
    out = dict(first)
    for k, v in other.items():
        if k not in ("g", "traced") and out.get(k) is None and v is not None:
            out[k] = v
    if kind == "walls" and not (ob.get("traced") and new.get("traced")):
        out.pop("traced", None)                         # measured by one of its files: a wall
    if kind == "walls":
        out["line"] = _extend(out["line"], other["line"])
    return out


def _fuse_line(obs: list[tuple[Any, float]]) -> list:
    """Lines several captures say of one wall, as one: their directions and their places across the wall weighted means,
    their stretch the union of all (each may have seen more of it), laid the way the heaviest runs (the first of two as
    heavy). One line alone is itself."""
    if len(obs) == 1:
        return [list(obs[0][0][0]), list(obs[0][0][1])]
    ref = max(obs, key=lambda o: o[1])[0]
    rx, ry, _ln = _unit(*ref)
    sx = sy = 0.0
    for line, w in obs:
        ux, uy, _l = _unit(*line)
        if ux * rx + uy * ry < 0:
            ux, uy = -ux, -uy
        sx, sy = sx + w * ux, sy + w * uy
    n = math.hypot(sx, sy) or 1.0
    ux, uy = sx / n, sy / n
    nx, ny = -uy, ux
    total = sum(w for _l, w in obs)
    off = sum(w * ((q[0][0] + q[1][0]) / 2 * nx + (q[0][1] + q[1][1]) / 2 * ny) for q, w in obs) / total
    ts = [p[0] * ux + p[1] * uy for q, _w in obs for p in q]
    lo, hi = min(ts), max(ts)
    return [[round(lo * ux + off * nx, 3), round(lo * uy + off * ny, 3)], [round(hi * ux + off * nx, 3), round(hi * uy + off * ny, 3)]]


def _profile_on(profile: list, src: Any, line: Any) -> list:
    """A wall's top along it ([[t 0..1 from a to b, y]]) as said along one capture's line `src`, laid along the fused
    `line` (its stretch and the way it runs may differ)."""
    ux, uy, ln = _unit(*line)
    if ln <= 0:
        return profile
    out = []
    for t, y in profile:
        p = (src[0][0] + (src[1][0] - src[0][0]) * t, src[0][1] + (src[1][1] - src[0][1]) * t)
        out.append([round(min(1.0, max(0.0, ((p[0] - line[0][0]) * ux + (p[1] - line[0][1]) * uy) / ln)), 3), y])
    return sorted(out)


def _mean(vals: list[tuple[float, float]]) -> float | None:
    """The weighted mean of (value, weight) pairs, or None for none."""
    total = sum(w for _v, w in vals)
    return round(sum(v * w for v, w in vals) / total, 3) if vals and total > 0 else None


def _heights(obs: list[dict]) -> dict[str, Any]:
    """A wall's (or raised door's) foot and top from every capture that measured them: their weighted mean where they
    agree within AGREE_M; else the lowest foot, and the highest top with that capture's profile (a scan that looked up
    saw more)."""
    out: dict[str, Any] = {}
    feet = [(o["foot"], o["_w"]) for o in obs if o.get("foot") is not None]
    if feet:
        out["foot"] = _mean(feet) if max(v for v, _w in feet) - min(v for v, _w in feet) <= AGREE_M else min(v for v, _w in feet)
    tops = [o for o in obs if o.get("top") is not None]
    if tops:
        if max(o["top"] for o in tops) - min(o["top"] for o in tops) <= AGREE_M:
            out["top"] = _mean([(o["top"], o["_w"]) for o in tops])
            src = max((o for o in tops if o.get("profile")), key=lambda o: o["_w"], default=None)
        else:
            src = max(tops, key=lambda o: o["top"])
            out["top"] = src["top"]
        if src is not None and src.get("profile"):
            out["profile"] = src["profile"]
            out["_profile_line"] = src.get("line")
    return out


def _box_of(P: list) -> tuple[float, float, float, float, float]:
    """An object's footprint as a box: (middle x, middle y, width, depth, turn), the box laid along its sides' main
    direction (roomplan_import._main_turn), width along the turn."""
    t = RP._main_turn([(P[i - 1], P[i]) for i in range(len(P))])  # noqa: SLF001
    c, s = math.cos(t), math.sin(t)
    us, vs = [p[0] * c - p[1] * s for p in P], [p[0] * s + p[1] * c for p in P]
    u, v = (min(us) + max(us)) / 2, (min(vs) + max(vs)) / 2
    return u * c + v * s, v * c - u * s, max(us) - min(us), max(vs) - min(vs), -t


def _box_poly(cx: float, cy: float, w: float, d: float, turn: float) -> list[list[float]]:
    c, s = math.cos(turn), math.sin(turn)
    return [[round(cx + u * c - v * s, 3), round(cy + u * s + v * c, 3)] for u, v in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def _agree(a: float, b: float) -> bool:
    return abs(a - b) <= OBJECT_SIZE_AGREE * max(a, b, 1e-9)


def _facing(P: list) -> float | None:
    """The way a piece's footprint faces: its first side's direction (a scan's footprint runs from its back left corner
    along its width first, roomplan_import._scan3d's corner order, and a plan's furniture is drawn the same way,
    _furniture_objects), or None for a footprint that is no four-cornered box."""
    if len(P) != 4 or math.dist(P[0], P[1]) <= 1e-9:
        return None
    return math.atan2(P[1][1] - P[0][1], P[1][0] - P[0][0])


def _box_facing(cx: float, cy: float, w: float, d: float, turn: float, face: float | None) -> list[list[float]]:
    """A box's footprint (_box_poly) laid with its first side the way `face` says (the quarter turn of `turn` nearest
    it, its width and depth swapped on an odd quarter): a sofa's or a bed's back stays where a scan saw it, never turned
    round by a box's own symmetry. `face` None: as _box_poly lays it."""
    if face is not None:
        k = min(range(-1, 3), key=lambda k: abs(wrap(turn + k * math.pi / 2 - face)))
        turn += k * math.pi / 2
        if k % 2:
            w, d = d, w
    return _box_poly(cx, cy, w, d, turn)


def _fuse_object(obs: list[dict], complete: Any = None) -> dict[str, Any]:
    """Several captures' word on one piece (each {poly, c, b, h, g, _w, _n: the capture's own time, the newest largest,
    _c: the capture}): its kind the heaviest's; where every size agrees with the heaviest's within OBJECT_SIZE_AGREE each
    way and every middle lies within OBJECT_AGREE_M of the heaviest's (the scans' error), its middle, width, depth and
    turn their weighted means (each box first turned by quarter turns to lie as the heaviest's: a box turned a quarter is
    the same box with its sides swapped), facing the way the heaviest faces (_box_facing); else never a mean of two
    places it stood or two sizes it was seen at, and the owner's own rule ("If they look complete the new one wins"):
    the footprint of the newest capture that looks complete in the room part its word on the piece stands in
    (`complete(capture, its footprint)`: build_place's, looks_complete), else the oldest's (review 2026-12-28, round 4:
    a newer scan that saw a room in part laid its half-seen 1.4 m sofa over the whole 2.2 m one). With no `complete`
    (a capture's completeness not known yet, as the scans are merged one by one): the oldest's. Its base and height
    from the captures that measured them (2026-12-27: "a guessed DXF height loses to a measured one"): their weighted
    mean; a guessed height counts only where no capture measured one."""
    ref = max(obs, key=lambda o: (o["_w"], o["_n"]))
    out = {"c": ref.get("c"), "g": all(o.get("g") for o in obs)}
    if len(obs) == 1:
        return {**out, "poly": [list(p) for p in ref["poly"]], "b": ref.get("b"), "h": ref.get("h")}
    said = [o for o in obs if not o.get("g")] or obs
    heights = {"b": _mean([(o["b"], o["_w"]) for o in said if o.get("b") is not None]), "h": _mean([(o["h"], o["_w"]) for o in said if o.get("h") is not None])}
    rx, ry, rw, rd, rt = _box_of(ref["poly"])
    boxes = []
    for o in obs:
        x, y, w, d, t = _box_of(o["poly"])
        k = min(range(-1, 3), key=lambda k: abs(wrap(t + k * math.pi / 2 - rt)))
        if k % 2:
            w, d = d, w
        boxes.append((x, y, w, d, rt + wrap(t + k * math.pi / 2 - rt), o))
    if not all(_agree(w, rw) and _agree(d, rd) and math.dist((x, y), (rx, ry)) <= OBJECT_AGREE_M + 1e-9 for x, y, w, d, _t, _o in boxes):
        whole = [o for o in obs if complete is not None and complete(o.get("_c"), o["poly"])]
        src = max(whole, key=lambda o: o["_n"]) if whole else min(obs, key=lambda o: o["_n"])
        return {**out, "poly": [list(p) for p in src["poly"]], **heights}
    m = lambda i: sum(b[i] * b[5]["_w"] for b in boxes) / sum(b[5]["_w"] for b in boxes)  # noqa: E731
    return {**out, "poly": _box_facing(m(0), m(1), m(2), m(3), m(4), _facing(ref["poly"])), **heights}


def _fuse(item: dict, kind: str, when: Any = None, complete: Any = None) -> None:
    """A detail's fields worked out again from every capture's word on it (item["obs"], {capture id: word}): the fusion
    (the section's words), and seen_by, captures, weight and unsure. Which capture is the newer (where two weigh the
    same) by `when` (build_place's: a capture's own time), else by the order they came; `complete`: which capture looks
    complete where a piece stands (_fuse_object)."""
    obs = [{**ob, "_w": weight_of(ob), "_n": when(c) if when else n, "_c": c} for n, (c, ob) in enumerate(item["obs"].items())]
    if kind == "walls":
        item["line"] = _fuse_line([(o["line"], o["_w"]) for o in obs])
        for k in ("foot", "top", "profile"):
            item.pop(k, None)
        h = _heights(obs)
        src = h.pop("_profile_line", None)
        if h.get("profile") and src:
            h["profile"] = _profile_on(h["profile"], src, item["line"])
        item.update(h)
    elif kind in ("openings", "doors", "passages"):
        ref = max(obs, key=lambda o: o["_w"])
        item.update({k: ref[k] for k in ("confirm", "pocket") if k in ref})
        if len(obs) == 1:
            item["line"] = [list(ref["line"][0]), list(ref["line"][1])]
        else:
            ends = []
            for o in obs:
                a, b = o["line"]
                if math.dist(a, ref["line"][0]) + math.dist(b, ref["line"][1]) > math.dist(a, ref["line"][1]) + math.dist(b, ref["line"][0]):
                    a, b = b, a
                ends.append((a, b, o["_w"]))
            item["line"] = [[_mean([(e[i][k], e[2]) for e in ends]) for k in (0, 1)] for i in (0, 1)]
        if ref.get("kind") is not None:
            item["kind"] = ref["kind"]
        for k in ("sill", "head", "foot", "top"):
            v = _mean([(o[k], o["_w"]) for o in obs if o.get(k) is not None])
            if v is not None:
                item[k] = v
    elif kind == "objects":
        item.update(_fuse_object(obs, complete))
        if not item.get("g"):
            item.pop("g", None)
        item.pop("beyond", None)
        if all(o.get("beyond") for o in obs):           # seen through an opening by every capture that saw it
            item["beyond"] = True
    elif kind == "floors":
        polys = [o["poly"] for o in obs]
        if len(polys) > 1:
            U = RP.union_outline(polys, largest=True)
            item["poly"] = [[round(p[0], 3), round(p[1], 3)] for p in U] if U and len(U) >= 3 else max(polys, key=_area)
        h = _mean([(o["h"], o["_w"]) for o in obs if o.get("h") is not None])
        if h is not None:
            item["h"] = h
    item["seen_by"] = list(item["obs"])
    item["captures"] = len(obs)
    item["weight"] = round(sum(o["_w"] for o in obs), 2)
    item["unsure"] = len(obs) == 1 and item["weight"] <= UNSURE_WEIGHT + 1e-9


def _word(d: dict) -> dict:
    """One file's word on a detail, as kept among a capture's words: its geometry and attributes, never its place in the
    file (`i`) or what the model added."""
    return {k: v for k, v in d.items() if k not in ("i", "uid", "seen_by", "captures", "weight", "unsure", "obs", "part", "outside")}


def _kind_meets(x: dict, o: dict) -> bool:
    """Two pieces may be one: the same kind, or either's kind only guessed (a DXF's box, its kind guessed from its
    footprint, is the measured piece where it stands, whatever the guess said) and their sizes agree (_sizes_agree:
    review 2026-12-28, round 4, a guessed chair's box took a table 20 cm off and the table's took the chair, so the
    two swapped); never a stair with anything else."""
    if x.get("c") == o.get("c"):
        return True
    return (bool(x.get("g")) or bool(o.get("g"))) and "stairs" not in (x.get("c"), o.get("c")) and _sizes_agree(x["poly"], o["poly"])


def _sizes_agree(P: list, Q: list) -> bool:
    """Two footprints' sizes within OBJECT_SIZE_AGREE each way, either turned a quarter (a box turned a quarter is the
    same box with its sides swapped, as _fuse_object lays them)."""
    _x, _y, w1, d1, _t = _box_of(P)
    _x, _y, w2, d2, _t = _box_of(Q)
    return (_agree(w1, w2) and _agree(d1, d2)) or (_agree(w1, d2) and _agree(d1, w2))


def _pair_objects(objs: list[dict], known: list[dict], cap: str) -> dict[int, int]:
    """Pure. Which known piece each of a scan's pieces is ({its index: the known one's}), each known piece taken once,
    and each pair the NEAREST it can be (review 2026-12-27: matched to the first piece in the list within reach, two
    chairs listed in another order came out on top of each other halfway between, and a DXF listing three chairs in a
    row backwards gave four boxes): every pair that may be one (_kind_meets, within OBJECT_SAME_M) sorted by how far
    apart they are, the nearest taken first. The other file of the same capture first (`cap` among the known piece's
    captures, a piece of it within TWIN_SAME_M: one capture says the same pieces again to the centimetre), then every
    pair left, another capture's pieces as much as the other file's (review 2026-12-27, round 3: paired only within
    OBJECT_AGREE_M, a newer capture's ordinary 20-40 cm scatter drew each piece twice), each gap from the nearest place a
    capture saw the known piece. A pair is one piece; where its
    words agree within the scans' error it is their mean, else the owner's rule says which capture's it is
    (_fuse_object)."""
    pairs = []
    # How far a scan's piece is from a known one: from the nearest place a capture saw that piece (its words' own
    # footprints), never only from the footprint standing in for it while the captures merge (review 2026-12-28, round 5:
    # the oldest's, so a third capture's chair 0.4 m from where the second saw it, 0.9 m from the first, stood twice).
    seen_at = [[_centre(w["poly"]) for w in (x.get("obs") or {}).values() if len(w.get("poly") or []) >= 3] or [_centre(x["poly"])] for x in known]
    for n, o in enumerate(objs):
        c = _centre(o["poly"])
        for k, x in enumerate(known):
            gap = min(math.dist(p, c) for p in seen_at[k])
            if gap > OBJECT_SAME_M or not _kind_meets(x, o):
                continue
            own = cap in (x.get("obs") or {})
            pairs.append((not (own and gap <= TWIN_SAME_M), gap, n, k))
    out: dict[int, int] = {}
    taken: set[int] = set()
    for _later, _gap, n, k in sorted(pairs):
        if n not in out and k not in taken:
            out[n] = k
            taken.add(k)
    return out


def _part_samples(walls: list, P: list | None) -> list[tuple[float, float]]:
    """The fused walls' samples (every 0.1 m) along a room part: inside its outline or within OUTSIDE_M of it (a room is
    traced inside its walls); all of them for the place as a whole (P None)."""
    pts = RP._samples([(tuple(a), tuple(b)) for a, b in walls], 0.1)  # noqa: SLF001
    if P is None:
        return pts
    return [p for p in pts if RP._inside(list(p), P) or min(RP._seg_gap(p, P[i - 1], P[i]) for i in range(len(P))) <= OUTSIDE_M]  # noqa: SLF001


def looks_complete(geo: dict, walls: list, P: list | None, whole: list) -> bool:
    """Pure. Whether a capture looks complete in a room part (the owner's rule, "If they look complete the new one wins"):
    its walls (`geo` walls, lined up on the model) lie within WALL_MOVED_M of COMPLETE_WALLS of the part's fused walls
    (`walls`, sampled along it), and its floor surfaces (else its rooms' outlines) cover COMPLETE_FLOOR of the part
    (`P`, a drawn room's outline; None: the place as a whole, `whole` its outlines). RoomPlan's completedEdges may
    sharpen this one day; it isn't needed."""
    samples = _part_samples(walls, P)
    mine = [(tuple(a), tuple(b)) for a, b in geo.get("walls") or []]
    if not samples or not mine:
        return False
    near = _Near(mine, WALL_MOVED_M + 0.05)
    if sum(1 for x, y in samples if near.dist(x, y) <= WALL_MOVED_M) < COMPLETE_WALLS * len(samples):
        return False
    floor = [F for F in (geo.get("floors") or geo.get("outlines") or []) if len(F) >= 3]
    area = [p for Q in ([P] if P is not None else whole) if len(Q) >= 3 for p in RP._room_samples([tuple(q) for q in Q])]  # noqa: SLF001
    if not floor or not area:
        return False
    return sum(1 for p in area if any(RP._inside(list(p), F) for F in floor)) >= COMPLETE_FLOOR * len(area)  # noqa: SLF001


def _outside(p: Any, drawn: dict[str, list]) -> bool:
    """A point more than OUTSIDE_M outside every drawn room."""
    for P in drawn.values():
        if RP._inside(list(p), P) or min(RP._seg_gap(p, P[i - 1], P[i]) for i in range(len(P))) <= OUTSIDE_M:  # noqa: SLF001
            return False
    return True


def _side(walls: list[dict], region: list) -> dict[str, list]:
    """A scan's details (or a place's as known so far) as free_space reads them: every wall; the walls it measured standing
    on its floor (no traced outline's edge, its foot under FREE_FOOT_M); its outlines (`region`)."""
    low = lambda w: w.get("foot") is None or float(w["foot"]) < FREE_FOOT_M  # noqa: E731
    return {"walls": [w["line"] for w in walls], "solid": [w["line"] for w in walls if not w.get("traced") and low(w)],
            "region": [P for P in region if len(P) >= 3]}


def _model_walls(model: dict) -> list[dict]:
    """A place's walls as known so far (build_place's, its captures' words still on them), as _side reads a scan's: traced
    where every capture's word on it is a traced outline's edge, its foot the lowest any capture measured."""
    out = []
    for w in model["walls"]:
        words = list((w.get("obs") or {}).values())
        feet = [float(o["foot"]) for o in words if o.get("foot") is not None]
        out.append({"line": w["line"], "traced": bool(words) and all(o.get("traced") for o in words), "foot": min(feet) if feet else None})
    return out


def build_place(scans: list[dict], decisions: dict | None = None, drawn: dict[str, list] | None = None) -> dict[str, Any]:
    """Pure. A place's model from its scans, oldest first (the section's words): each scan {id, name, at, app, file, day,
    placed (False, or "upload" / "hand": placed by its upload, or lined up by hand since), dropped, details (in the
    house's metres through its placement: _house_details)}. `decisions` {accepted, kept}: change keys the owner
    answered. `drawn`: the drawn rooms of its floor ({name: outline in house metres}): the room parts its furniture is
    decided in, and what a part outside them is outside of; None (a test of the fusion alone): the place as one part.
    {scans [{id, lined_up, left_out?, moved_m, turn_deg, shift_m, ask, flip, doors, same_capture_as, added {kind: n},
    confirmed {kind: n}, dropped}], walls, openings, objects, floors, sections (each detail {..., uid, seen_by [capture
    ids], captures (how many captures saw it), weight (theirs together), unsure, outside?}, an object also part: the
    drawn room it stands in, or None, and beyond? where every capture saw it through an opening), objects_gone [{uid,
    c, part, by}] (pieces the newest complete capture of their part didn't see), changes [{key, kind, scan, a, b, by_m?,
    to?}], answered (the same, with answer accepted | kept),
    moves {scan id: (turn, about, shift)} (a scan left out has none), capture {scan id: its capture's id}, rank {capture
    id: its place by its own time, the oldest 0: the file's day where it says, else when it was uploaded}, anchor (the
    scan lying where it stands: the one lined up by hand last, `hand_at` else `at`, else the oldest; or None), rooms (the drawn rooms it covers, rooms_covered), outlines (every lined-up
    scan's outlines on the model), outside {walls, openings, objects, at, labels} (its details outside every drawn
    room; zeros with none)}."""
    dec = decisions or {}
    accepted, kept = set(dec.get("accepted") or []), set(dec.get("kept") or [])
    model: dict[str, list] = {"walls": [], "openings": [], "objects": [], "floors": [], "sections": [], "doors": [], "passages": []}
    rows, changes, answered, moves, lined_walls, capture = [], [], [], {}, {}, {}
    order: dict[str, int] = {}                          # each capture by when it was merged (its first file's turn)
    # A capture's own time (review 2026-12-27: "newest" followed the merge order, so a scan that waited for a later one to
    # line up counted as newer than scans uploaded after it): the day its file says it was made where one says (day_of),
    # else the day it was uploaded; then when it was uploaded; the earliest of its files'; the merge order last.
    stamp = {sc["id"]: (str(sc.get("day") or str(sc.get("at") or "")[:10]), str(sc.get("at") or "")) for sc in scans}

    def when(cap: str) -> tuple:
        return (*min(stamp[s] for s, c in capture.items() if c == cap), order.get(cap, len(order)))
    geo: dict[str, dict[str, list]] = {}                # each capture's walls, floors and outlines on the model
    laid: list[list] = []
    by_id = {sc["id"]: sc for sc in scans}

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
        # The free-space test (free_space): no line-up that stands a wall of either where the other saw open floor
        # (review 2026-12-28 of round 5c: nearness alone merged a match by chance, and a rescan a metre off along its
        # room, two sofas and walls across the room's floor).
        here = [o["poly"] for o in d.get("outlines") or []] or [f["poly"] for f in d.get("floors") or []]
        # A scan the owner placed himself (`owner`) is where he put it: refined near there, never judged by the free-space
        # test again (re-check 2026-12-29 of round 5d, B-2: a wall one scan measured and the other missed kept his own
        # line-up out), and never looked for wide; it is lined up where its walls lie on the place's.
        free = None if sc.get("owner") else free_space(_side(_model_walls(model), laid), _side(d["walls"], here))
        fit = fit_lines(known, walls, turn_max=tm, shift_max=sm, starts=starts, fixed_marks=fm, moving_marks=mm, accept=free)
        # Lined up: most of what the scan and the place share lies on the other, the smaller side's (REG_MIN), on neither
        # side do most of its walls there lie on nothing (REG_AGREE: review 2026-12-28, round 5), and neither stands a
        # wall in the floor the other saw open (the free-space test: `conflict`).
        good = lambda f: f is not None and not f["apart"] and not f.get("conflict") and f["overlap"] >= REG_MIN and f.get("agree", 1.0) >= REG_AGREE  # noqa: E731
        if (placed == "upload" or (placed == "hand" and (by_hand or sc.get("carried")))) and not sc.get("owner") \
                and (not good(fit) or (fit or {}).get("edge")) and not (fit and fit["apart"]):
            # Placed by its upload, and not lined up near there (or lined up where its window ended: where it lies best
            # may be further): looked for wide (doors and all). One placed by hand only where the place stands on a scan
            # placed by hand since (the anchor), or where a correction only carried it (no line-up of his at all): there
            # it is drawn where it lies on the place, and moved only when he presses it (replace_plan); never one he
            # placed himself, whose placement stands.
            s2, tm2, sm2 = _starts(known, walls, False)
            wide = fit_lines(known, walls, turn_max=tm2, shift_max=sm2, starts=s2, fixed_marks=fm, moving_marks=mm, accept=free)
            fit = wide if wide and (fit is None or (good(wide), wide["overlap"]) > (good(fit), fit["overlap"])) else fit
        if not good(fit):
            row["left_out"] = "apart" if fit and fit["apart"] else "not_lined_up"
            return None
        move = (fit["turn"], tuple(fit["about"]), tuple(fit["shift"]))
        # How much of the scan's own floor its line-up keeps where it stood (REPLACE_KEEP's measure): a line-up laid on
        # the place by itself is held to the room fit's own limits (_onto_owner).
        cells = _cells_of(here)
        keep = len(cells & _cells_of([[moved(p, *move) for p in P] for P in here])) / len(cells) if cells else None
        row.update(overlap=fit["overlap"], doors=fit["doors"], turn_deg=round(math.degrees(fit["turn"]), 1),
                   shift_m=round(math.hypot(*fit["shift"]), 2), moved_m=round(max((math.dist(p, moved(p, *move)) for q in walls for p in q), default=0.0), 2),
                   ask=abs(fit["turn"]) > REG_TURN_ASK + 1e-6, flip=abs(fit["turn"]) >= FLIP, ambiguous=bool(fit.get("ambiguous")),
                   keep=None if keep is None else round(keep, 3))
        return move

    def merge(sc: dict, row: dict, move: tuple) -> None:
        moves[sc["id"]] = move
        row["lined_up"] = True
        row.pop("left_out", None)
        d = _move_details(sc["details"], move)
        mine = [w["line"] for w in d["walls"]]
        lined_walls[sc["id"]] = mine
        # One capture exported twice: one voice.
        twin = next((o for o, L in lined_walls.items() if o != sc["id"] and capture.get(o, o) == o and _one_session(sc, by_id[o])
                     and _same_capture(L, mine)
                     and not (sc.get("day") and next((x.get("day") for x in scans if x["id"] == o), None) not in (None, sc.get("day")))), None)
        capture[sc["id"]] = twin or sc["id"]
        if twin:
            row["same_capture_as"] = twin
        cap = capture[sc["id"]]
        order.setdefault(cap, len(order))
        polys = lambda k: [o["poly"] for o in d.get(k) or [] if len(o.get("poly") or []) >= 3]  # noqa: E731
        g = geo.setdefault(cap, {"walls": [], "floors": [], "outlines": []})
        g["walls"] += mine
        g["floors"] += polys("floors")
        g["outlines"] += polys("outlines")
        laid.extend(polys("outlines") or polys("floors"))
        touched: dict[int, tuple[dict, str]] = {}

        def note(item: dict, kind: str, count: str, new: bool, word: dict | None) -> None:
            """This capture's word on the detail kept (with what its other file said, where it said it too), and what
            this scan added or confirmed counted."""
            obs = item.setdefault("obs", {})
            if word is not None:
                obs[cap] = _one_capture(obs[cap], word, kind) if cap in obs else word
                touched[id(item)] = (item, kind)
            elif kind == "sections":
                obs.setdefault(cap, {})                    # a label says only who saw it
            (row["added"] if new else row["confirmed"])[count] = (row["added"] if new else row["confirmed"]).get(count, 0) + 1

        # Each detail is matched with what the scans before saw, never with this scan's own (two walls of one scan side
        # by side, or two chairs, stay two).
        before = {k: len(v) for k, v in model.items()}
        known = [x["line"] for x in model["walls"][:before["walls"]]]

        def add_wall(w: dict, n: int) -> None:
            model["walls"].append({"line": [list(w["line"][0]), list(w["line"][1])], "uid": f"{sc['id']}#{w.get('i', n)}"})
            note(model["walls"][-1], "walls", "walls", True, _word(w))
            if w.get("profile"):
                row["added"]["tops"] = row["added"].get("tops", 0) + 1

        def along(q: Any, K: Any) -> bool:
            m = _match(q, [K])
            return m is not None and abs(m[1]) <= AGREE_M

        # Walls: along a known wall within the scans' error (the same: fused), within a wall's thickness but further
        # (a change, unless this scan sees the known wall too), beside one (another wall, or that wall moved), or
        # nowhere near (new).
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
            if abs(m[1]) > AGREE_M:
                # Within a wall's thickness but further than the scans' own error. Where another piece of this scan
                # lies on the known wall (this scan sees it too), a piece of it at a seam: only its stretch counted,
                # its place never averaged in. Else the wall is said elsewhere: shown, never averaged.
                if any(along(q, known_w["line"]) for q in mine if q is not w["line"]):
                    note(known_w, "walls", "walls", False, None)
                else:
                    off_known.setdefault(m[0], []).append((w, m[1]))
                continue
            had_top = known_w.get("top")
            note(known_w, "walls", "walls", False, _word(w))
            if w.get("top") is not None and (had_top is None or w["top"] > had_top + AGREE_M) and (had_top is not None or w.get("profile")):
                row["added"]["tops"] = row["added"].get("tops", 0) + 1     # a scan that looked up saw more of it
        # A known wall this scan should have seen and has beside it instead (or along it further than the scans' error):
        # moved. One change per known wall, this scan's pieces along it together.
        for j, pieces in off_known.items():
            known_w = model["walls"][j]
            to = [list(pieces[0][0]["line"][0]), list(pieces[0][0]["line"][1])]
            for w, _off in pieces[1:]:
                to = _extend(to, w["line"])
            c = {"key": f"wall:{known_w['uid']}:{sc['id']}", "kind": "wall_moved", "scan": sc["id"], "a": known_w["line"][0], "b": known_w["line"][1],
                 "to": to, "by_m": round(max(abs(o) for _w, o in pieces), 2)}
            say(c)
            if c["key"] in accepted:                       # the owner took the later wall: it stands where this scan has it
                word: dict[str, Any] = {"line": to}
                for w, _off in pieces:
                    word.update({k: w[k] for k in ("foot", "top", "profile", "q") if w.get(k) is not None})
                known_w["obs"] = {}                        # the later one wins: what the scans before said of it is past
                note(known_w, "walls", "walls", False, word)
        # Doors, windows and openings; the scan's raised doors with their feet (the lofts read them); the passages its
        # plan's outline was closed across (the rooms' links: one a place).
        for key_, kind in (("openings", "openings"), ("doors", "doors"), ("passages", "passages")):
            for n, o in enumerate(d.get(key_) or []):
                grp = lambda x: "window" if x.get("kind") == "window" else "door"  # noqa: E731
                hit = next((x for x in model[key_][:before[key_]] if grp(x) == grp(o) and math.dist(_mid(x["line"]), _mid(o["line"])) <= DOOR_SAME_M), None)
                if hit is None:
                    # Its name: the scan that first saw it and its place there (a passage's names its room link: never
                    # its place in the model's list, which a scan left out or put back shifts onto another doorway).
                    model[key_].append({**{k: v for k, v in o.items() if k in ("line", "kind")}, "uid": f"{sc['id']}#{key_[0]}{n}"})
                    note(model[key_][-1], key_, kind, True, _word(o))
                else:
                    note(hit, key_, kind, False, _word(o))
        # Objects: furniture and stairs, by kind and place; a stair found elsewhere while its old place went unseen has
        # moved (a change: the later place wins once the owner has seen it). Furniture is never asked about: the newest
        # complete capture of its part decides it (_furniture_rule). What this scan saw is its walls as lined up.
        here = [p for q in mine for p in q]
        box = (min(p[0] for p in here), max(p[0] for p in here), min(p[1] for p in here), max(p[1] for p in here)) if here else None
        seen_now: set[int] = set()
        news = []
        prior = before["objects"]
        hits = _pair_objects(d.get("objects") or [], model["objects"][:prior], cap)
        for n, o in enumerate(d.get("objects") or []):
            i = hits.get(n)
            if i is None:
                news.append((n, o))
            else:
                seen_now.add(i)
                note(model["objects"][i], "objects", "stairs" if o.get("c") == "stairs" else "furniture", False, _word(o))
        for n, o in news:
            c = _centre(o["poly"])
            gone = [k for k, x in enumerate(model["objects"][:prior]) if o.get("c") == "stairs" and x.get("c") == "stairs" and k not in seen_now and box
                    and box[0] <= _centre(x["poly"])[0] <= box[1] and box[2] <= _centre(x["poly"])[1] <= box[3]
                    and math.dist(_centre(x["poly"]), c) <= OBJECT_MOVED_M]
            if gone:
                k = min(gone, key=lambda k: math.dist(_centre(model["objects"][k]["poly"]), c))
                seen_now.add(k)
                was = model["objects"][k]
                ch = {"key": f"object:{was['uid']}:{sc['id']}", "kind": "stairs_moved", "scan": sc["id"], "what": o.get("c"),
                      "a": list(_centre(was["poly"])), "b": list(c)}
                say(ch)
                if ch["key"] in accepted:
                    was["obs"] = {}
                    note(was, "objects", "stairs", False, _word(o))
                continue
            model["objects"].append({"c": o.get("c"), "poly": [list(p) for p in o["poly"]], "uid": f"{sc['id']}#{o.get('i', n)}"})
            note(model["objects"][-1], "objects", "stairs" if o.get("c") == "stairs" else "furniture", True, _word(o))
        # Floor surfaces (a loft's own floor among them) and the room labels.
        for f in d.get("floors") or []:
            hit = next((x for x in model["floors"][:before["floors"]] if x.get("h") is not None and f.get("h") is not None and abs(x["h"] - f["h"]) <= FLOOR_SAME_M
                        and _covers(x["poly"], f["poly"]) >= SAME_ROOM), None)
            if hit is None:
                model["floors"].append({"poly": [list(p) for p in f["poly"]], "h": f.get("h")})
                note(model["floors"][-1], "floors", "floors", True, _word(f))
            else:
                note(hit, "floors", "floors", False, _word(f))
        for x in d.get("sections") or []:
            hit = next((y for y in model["sections"][:before["sections"]] if y["l"] == x["l"] and math.dist(y["at"], x["at"]) <= LABEL_SAME_M), None)
            if hit is None:
                model["sections"].append(dict(x))
                note(model["sections"][-1], "sections", "labels", True, None)
            else:
                note(hit, "sections", "labels", False, None)
        for item, kind in touched.values():
            _fuse(item, kind, when)

    todo = []
    for sc in scans:
        row: dict[str, Any] = {"id": sc["id"], "name": sc.get("name"), "at": sc.get("at"), "app": sc.get("app"), "file": sc.get("file"),
                               "dropped": bool(sc.get("dropped")), "added": {}, "confirmed": {}, "lined_up": False}
        rows.append(row)
        if not row["dropped"] and (sc.get("details") or {}).get("walls"):
            todo.append((sc, row))
    # The first scan lies where it was placed; each after it is lined up on what is known by then. One that meets
    # nothing known yet is tried again after the rest (a whole floor's scan may join it to the others). The first is the
    # scan the owner lined up by hand last (review 2026-12-28 of round 5c, on the owner's house: the oldest stood first,
    # placed turned round by its upload, and the scan he had lined up that evening was left out as not lined up against
    # it): his line-up is where the place stands, and the scans placed by their uploads are lined up on it. With none
    # lined up by hand, the oldest.
    # Of those: one he placed himself and that stands there still (his line-up kept on it, or a correction made from it:
    # `owner`), the newest; else one placed since its upload some other way (a line-up from before PadSpan kept them, a
    # Take: placed "hand"), the newest; else the oldest. Never one a correction only moved laying another scan's rooms
    # (`carried`: re-check 2026-12-29 of round 5d, B-1, and of round 5e, B-1: the oldest was taken carried or not, and a
    # scan placed right was drawn turned round onto one a correction had turned); only where every scan of it is so is
    # the oldest of those what it stands on, and nothing is laid on it but on his press (`carried`).
    owner = [x for x in todo if x[0].get("owner")]
    hand = owner or [x for x in todo if x[0].get("placed") == "hand" and not x[0].get("carried")]
    free_ = [x for x in todo if not x[0].get("carried")]
    by_hand = bool(hand)
    if hand:
        first = max(hand, key=lambda x: str(x[0].get("hand_at") or x[0].get("at") or ""))
    elif todo:
        first = (free_ or todo)[0]
    if todo:
        todo = [first, *(x for x in todo if x is not first)]
    anchored_by = ("owner" if owner else "hand" if hand else None if free_ else "carried", first[0]["id"]) if todo else (None, None)
    anchor = None
    while todo:
        waiting = []
        for sc, row in todo:
            move = (0.0, (0.0, 0.0), (0.0, 0.0)) if not model["walls"] else line_up(sc, row)
            if move is None:
                waiting.append((sc, row))
                continue
            anchor = anchor or sc["id"]
            row.update({k: v for k, v in (("moved_m", 0.0), ("turn_deg", 0.0), ("shift_m", 0.0)) if k not in row})
            merge(sc, row, move)
        if len(waiting) == len(todo) or not any(r.get("left_out") == "apart" for _s, r in waiting):
            break
        todo = waiting
    for x in model["sections"]:
        x["seen_by"], x["captures"] = list(x.get("obs") or {}), len(x.get("obs") or {})
    # Each piece worked out again with every capture's time as it is now known (a capture's other file, joining later, may
    # say its day), and with which captures look complete where it stands, now every capture is in (the owner's rule for a
    # piece its captures disagree on: _fuse_object); the captures ranked by time, the oldest first: the newer of two is
    # the later captured, consistently.
    rooms = RP.rooms_covered(laid, drawn) if drawn and laid else []
    parts = {n: drawn[n] for n in rooms} if drawn else {}
    # A room part's walls, for whether a capture saw it whole: the walls a capture measured, never a traced outline's
    # edge alone (a line a scan read from its plan closed across an opening: no capture could see a wall there); all of
    # them where no capture measured any.
    fused_walls = [w["line"] for w, v in zip(model["walls"], _model_walls(model)) if not v["traced"]] or [w["line"] for w in model["walls"]]
    seen_whole: dict[tuple, bool] = {}

    def complete(cap: Any, poly: list) -> bool:
        part = next((n for n, P in parts.items() if RP._inside(list(_centre(poly)), P)), None)  # noqa: SLF001
        if (cap, part) not in seen_whole:
            seen_whole[(cap, part)] = looks_complete(geo.get(cap) or {}, fused_walls, parts.get(part) if part is not None else None, laid)
        return seen_whole[(cap, part)]
    for x in model["objects"]:
        if x.get("obs"):
            _fuse(x, "objects", when, complete)
    rank = {c: i for i, c in enumerate(sorted(order, key=when))}
    gone = _furniture_rule(model, geo, rank, parts, laid, fused_walls)
    out_of: dict[str, Any] = {"walls": 0, "openings": 0, "objects": 0, "at": None, "labels": []}
    if drawn:
        spots = []
        for k, at in (("walls", lambda x: _mid(x["line"])), ("openings", lambda x: _mid(x["line"])), ("objects", lambda x: _centre(x["poly"]))):
            for x in model[k]:
                if _outside(at(x), drawn):
                    x["outside"] = True
                    out_of[k] += 1
                    spots.append(at(x))
        if spots:
            out_of["at"] = [round(sum(p[0] for p in spots) / len(spots), 2), round(sum(p[1] for p in spots) / len(spots), 2)]
            out_of["labels"] = sorted({x["l"] for x in model["sections"] if _outside(x["at"], drawn)})
    for k in model:
        for x in model[k]:
            x.pop("obs", None)
    # A place of one capture has no other scans to agree with: there its walls must lie on the plan's drawn rooms where
    # it stands (review 2026-12-28, round 5: a scan its upload dropped turned round and metres off stood as a place of
    # its own and was drawn as if it fitted). One that doesn't is drawn lighter, said on its card, and never re-placed
    # by itself (replace_plan).
    caps = set(capture.values())
    agree = plan_agreement(geo[next(iter(caps))]["walls"], drawn) if drawn and len(caps) == 1 else None
    return {"scans": rows, **model, "objects_gone": gone, "changes": changes, "answered": answered, "moves": moves, "capture": capture,
            "rank": rank, "anchor": anchor, "anchored_by": anchored_by[0] if anchor is not None and anchor == anchored_by[1] else None,
            "rooms": rooms, "outlines": [[list(p) for p in P] for P in laid], "outside": out_of,
            "plan_agree": None if agree is None else round(agree, 3), "off_plan": agree is not None and agree < PLAN_AGREE}


PLAN_ON_M = OUTSIDE_M       # a scan's wall this near a drawn room's edge lies on the plan: a wall's thickness and the
                            # placement's own error
PLAN_OUTER_M = 0.5          # ...or this far inside the plan's outside edge (a drawn edge with no drawn room beyond it): a plan
                            # traced on the outer walls' outer lines stands an outer wall's thickness (2x6 framing with its
                            # siding and board about 0.2 m, block or brick to 0.45 m) outside the room's inner face, the one a
                            # scan measures (review 2026-12-28 of round 5c: such a plan read a corner room's scan placed right
                            # as off the plan)
PLAN_AGREE = 0.5            # ...and a place of one capture lies on the plan with half its walls by drawn rooms on it


def _outer_edges(drawn: dict[str, list]) -> list:
    """Pure. The pieces (PLAN_OUTER_M long at most) of the drawn rooms' edges that are the plan's outside: no drawn room
    beyond them (a point PLAN_OUTER_M out across the edge, either side, in none: an edge between two rooms has its own
    room one side and the other room, a wall's thickness or less away, the other)."""
    out = []
    for P in drawn.values():
        for i in range(len(P) if len(P) >= 3 else 0):
            a, b = P[i - 1], P[i]
            ux, uy, ln = _unit(a, b)
            n = max(1, int(math.ceil(ln / PLAN_OUTER_M)))
            for k in range(n):
                p, q = [a[0] + ux * ln * k / n, a[1] + uy * ln * k / n], [a[0] + ux * ln * (k + 1) / n, a[1] + uy * ln * (k + 1) / n]
                m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
                if any(not any(RP._inside([m[0] + sx * -uy * PLAN_OUTER_M, m[1] + sx * ux * PLAN_OUTER_M], Q) for Q in drawn.values() if len(Q) >= 3)  # noqa: SLF001
                       for sx in (1, -1)):
                    out.append((tuple(p), tuple(q)))
    return out


def plan_agreement(walls: list, drawn: dict[str, list]) -> float | None:
    """Pure. The share of a scan's walls (sampled every 0.1 m, in the house's metres) in or by the drawn rooms (within
    OUTSIDE_M of one) that lie on the plan: within PLAN_ON_M of a drawn room's edge, or inside a drawn room within
    PLAN_OUTER_M of the plan's outside edge (_outer_edges: a plan traced on the outer walls' outer lines); None where none
    of its walls is by a drawn room (nothing to agree with: a part outside them says so itself, `outside`)."""
    edges = [(tuple(P[i - 1]), tuple(P[i])) for P in drawn.values() if len(P) >= 3 for i in range(len(P))]
    pts = [p for p in RP._samples([(tuple(a), tuple(b)) for a, b in walls], 0.1) if not _outside(p, drawn)]  # noqa: SLF001
    if not edges or not pts:
        return None
    near = _Near(edges, PLAN_ON_M + 0.05)
    outer = _outer_edges(drawn)
    far = _Near(outer, PLAN_OUTER_M + 0.05) if outer else None
    inside = lambda x, y: any(RP._inside([x, y], P) for P in drawn.values() if len(P) >= 3)  # noqa: E731, SLF001
    return sum(1 for x, y in pts if near.dist(x, y) <= PLAN_ON_M or (far is not None and far.dist(x, y) <= PLAN_OUTER_M and inside(x, y))) / len(pts)


def _furniture_rule(model: dict, geo: dict, order: dict, parts: dict[str, list], laid: list, walls: list | None = None) -> list[dict]:
    """The owner's rule for furniture (the section's words: "If they look complete the new one wins"), on model["objects"]
    in place: each piece (stairs aside: a stair moved is asked about) belongs to the room part it stands in (`parts`, the
    drawn rooms the place covers; one standing in none, or a place covering none, to the place as a whole); in each part
    the newest capture (`order`: build_place's rank, by each capture's own time) that looks complete there
    (looks_complete) AND holds object data there (a piece of its own in that part: review 2026-12-27, a DXF or an older
    scan whose plan has no furniture, or had it dropped by a crop, looked complete from its walls and floor and took
    every older piece away; a capture that says nothing of furniture there never decides it; nor does a piece it saw
    only through an opening, beyond what it measured: `beyond`) decides: a piece it saw stands (combined with what
    older captures said of it, already), and one only captures before it saw is gone; a piece a newer capture saw
    stands. The pieces gone: [{uid, c, part, by (the deciding capture)}]. `walls`: the place's walls a part is seen whole
    by (build_place's: those a capture measured); default every one."""
    walls = walls if walls is not None else [w["line"] for w in model["walls"]]
    by_part: dict[Any, list[int]] = {}
    for i, x in enumerate(model["objects"]):
        part = next((n for n, P in parts.items() if RP._inside(list(_centre(x["poly"])), P)), None)  # noqa: SLF001
        x["part"] = part
        if x.get("c") != "stairs":
            by_part.setdefault(part, []).append(i)
    drop: set[int] = set()
    gone = []
    newest_first = sorted(order, key=lambda c: -order[c])
    for part, idx in by_part.items():
        P = parts.get(part) if part is not None else None
        said = {c for i in idx for c, w in (model["objects"][i].get("obs") or {}).items() if not w.get("beyond")}
        deciding = next((c for c in newest_first if c in said and looks_complete(geo.get(c) or {}, walls, P, laid)), None)
        if deciding is None:
            continue
        for i in idx:
            x = model["objects"][i]
            saw = x.get("obs") or {}
            if deciding in saw or any(order.get(c, -1) > order[deciding] for c in saw):
                continue
            drop.add(i)
            gone.append({"uid": x["uid"], "c": x.get("c"), "part": part, "by": deciding})
    model["objects"] = [x for i, x in enumerate(model["objects"]) if i not in drop]
    return gone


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


def _place_floor(snap: dict, scans: list[dict]) -> str:
    """Pure. The floor a place is on: the floor one of its scans' records says it was added to (oldest first) that one
    of its plans is still on; else (every plan moved off it, or no record says one: scans read from their plans) the
    floor its oldest scan's plan is on now."""
    now = {_floor_now(snap, r) for r in scans}
    for r in scans:
        fl = str(r.get("floor_id") or DEFAULT_FLOOR_ID)
        if not r.get("backfilled") and fl in now:
            return fl
    return _floor_now(snap, scans[0])


def _gone_scans(rec: dict, every: list[dict], plans: Any) -> list[dict]:
    """A record's place's scans whose plans are gone: history, listed on the card and nothing more (in_force)."""
    pid = rec.get("place") or rec["id"]
    return [r for r in every if (r.get("place") or r["id"]) == pid and not in_force(r, plans)]


def _placed(rec: dict, m: dict, t: Any) -> str | bool:
    """How a scan stands: "hand" (its placement is no longer the one it came with, by more than HAND_SAME_M: lined up
    since, by the owner, whatever its upload did), else "upload" (its upload placed it on what the house knew; a scan
    read from its plan counts so too), or False (nobody fitted or lined it up: the LiDAR walk's gate, lidar_walk.py).
    Asked in that order: a scan its upload fitted and the owner then nudged is the owner's, so only refined near where
    it stands, never carried or turned round. Whether "upload" is known for certain is _upload_known's (a plan moved
    to another floor since its upload is not: _floor_moved; review 2026-12-28, round 5, never a False made "hand" by
    it, which opened the walk's gate to a placement nobody fitted)."""
    was = rec.get("placement")
    if fabric_truth.placement_is_readable(t):
        gap = fabric_truth.placement_disagreement_m(t, was) if fabric_truth.placement_is_readable(was) else None
        if gap is None or gap > HAND_SAME_M:
            return "hand"
    if (m.get("hand_at") or m.get("carried_at")) and rec.get("backfilled") and not rec.get("placement_known"):
        return "hand"                                  # read from its plan, its upload's placement kept nowhere: placed by
                                                       # the owner since, as its plan (HAND_LINEUP) or a correction's ledger says
    if m.get("fit") or rec.get("backfilled"):
        return "upload"
    return False


def _floor_moved(rec: dict, m: dict) -> bool:
    """Whether a scan's plan is on another floor than the one its record says it was added to (review 2026-12-28,
    round 4: a plan moved upstairs still counted as where its upload put it, and was re-placed by itself over the
    rooms there): its upload's placement is then not known for certain (_upload_known), so its place gets the
    suggestion, never a move by itself. A scan read from its plan (backfilled) knows no floor of its own: never moved
    by this."""
    return not rec.get("backfilled") and m.get("floor_id") is not None and bool(rec.get("floor_id")) \
        and str(m["floor_id"]) != str(rec["floor_id"])


def _upload_known(rec: dict, m: dict) -> bool:
    """Whether where a scan's upload put it is known for certain (review 2026-12-27: a scan with no record read its
    "upload placement" from where it stands now, so one lined up by hand passed as placed by its upload): a record kept
    at its upload holds it; a scan read from its plan alone (added before records were kept, or its record trimmed past
    RECORDS_MAX) only where the plan kept its upload's pose and its upload fitted it (_backfilled). Only a place whose
    every member's is known is re-placed by itself (replace_plan's "auto"); any other gets the suggestion. A plan
    moved to another floor since its upload is never known so (_floor_moved): its upload fitted it to another floor's
    rooms."""
    if _floor_moved(rec, m):
        return False
    if not rec.get("backfilled"):
        return True
    return bool(rec.get("placement_known")) and bool(m.get("fit"))


def _live_replace(dec: dict) -> dict | None:
    """A place's newest re-place that stands (not undone), from its ledger, or None: the one its Undo undoes. The
    newest standing, not only the last entry (review 2026-12-27): two places joined by a scan keep both ledgers in time
    order, and the other's undone re-place dated after this one's live one never takes this one's Undo away; after an
    Undo, the re-place before it, where it stands, is next."""
    led = dec.get("replaced") if isinstance(dec.get("replaced"), list) else []
    return next((e for e in reversed(led) if isinstance(e, dict) and not e.get("undone")), None)


def _stands(t: Any, was: Any) -> bool:
    """A plan's placement still the one written (within HAND_SAME_M at every corner of its picture: the stores' rounding)."""
    if not fabric_truth.placement_is_readable(t) or not fabric_truth.placement_is_readable(was):
        return False
    gap = fabric_truth.placement_disagreement_m(t, was)
    return gap is not None and gap <= HAND_SAME_M


def place_model(snap: dict, rec: dict, every: list[dict], only: set | None = None) -> dict[str, Any]:
    """Pure (off the loop). The place's model, from the house as the snapshot holds it (each scan where its plan stands
    now), built once for the same records, placements, answers, plans' passages and furniture, drawn rooms and doors (the
    cache: CACHE_MAX places). Built from its scans in force only; `gone` lists the place's scans whose plans are gone, as
    history (in_force). With the drawn rooms in the snapshot (_snapshot(rooms=True), which every reader of a model
    takes), the rooms it covers decide its furniture's parts, and its re-place is worked out (replace_plan). A scan
    standing where a standing re-place of the place put it, one that re-place moved as placed by its upload, stands where
    PadSpan put it, as its upload did (placed "upload", known for certain); one lined up by hand that a pressed re-place
    moved stays the owner's. The model is on the place's floor (_place_floor: the floor its scans were added to while a
    plan of it is still there); a scan of it whose plan is on another floor is no part of it (listed in `away`, heard apart there: places_of). `only`: the record ids of some of its
    scans, built as a model of their own where they stand (places_of: the scans that won't line up with the rest of their
    place, or stand on another floor, each heard once where its plan stands); its id the place's and its first scan's
    ("<place>+<record>"), with no re-place and no history of its own."""
    pid, scans = _place_scans(rec, every, snap["maps"])
    gone = [{"id": r["id"], "name": r.get("name"), "at": r.get("at"), "app": r.get("app"), "file": r.get("file"), "gone": True}
            for r in _gone_scans(rec, every, snap["maps"])] if only is None else []
    dec = snap["places"].get(pid) or {}
    if only is not None:
        scans = [r for r in scans if r["id"] in only]
        dec = {k: v for k, v in dec.items() if k in ("accepted", "kept")}
        pid = f"{pid}+{scans[0]['id']}"
    dropped = set(dec.get("dropped") or [])
    # The floor a place is on (review 2026-12-28, round 4: it was its oldest file's, so the older file of a capture moved
    # upstairs took the place up there with it and left the other file apart): the floor its scans were added to (_linked
    # joins only scans of one floor), the first a plan of it is still on; a model of some of its scans (`only`), heard
    # apart, the floor its first one's plan is on now.
    floor = _place_floor(snap, scans) if only is None and scans else _floor_now(snap, scans[0] if scans else rec)
    # A scan of the place whose plan is on another floor (moved there since: review 2026-12-27, round 3) is heard apart
    # there (places_of), never in this floor's model: never laid on this floor's rooms, nor written by its re-place. One
    # the owner left out stays listed here (heard nowhere), so its card can put it back.
    away = [r["id"] for r in scans if _floor_now(snap, r) != floor and r["id"] not in dropped]
    scans = [r for r in scans if r["id"] not in away]
    drawn = {n: g["points"] for n, g in snap["rooms"].items() if g["floor"] == floor} if isinstance(snap.get("rooms"), dict) else None
    doors = (snap.get("doors") or {}).get(floor) or []
    # Where each standing re-place left each member (the newest last), and whether it moved it as placed by its upload
    # for certain (a re-place by itself moves no other; a pressed one may move one lined up by hand, which stays the
    # owner's: review 2026-12-27, round 3, else a later upload re-placed it by itself).
    after = {str(m.get("map_id")): (m.get("after"), m.get("upload", e.get("how") != "pressed")) for e in dec.get("replaced") or []
             if isinstance(e, dict) and not e.get("undone") for m in e.get("members") or [] if isinstance(m, dict)}
    rows = []
    for r in scans:
        t = _where_s(snap, r)
        m = snap["maps"].get(r.get("map_id")) or {}
        placed, known = _placed(r, m, t), _upload_known(r, m)
        put = after.get(str(r.get("map_id")))
        if put is not None and put[1] and _stands(t, put[0]) and not _floor_moved(r, m):
            placed, known = "upload", True                 # where PadSpan's re-place put it, as its record says
        rows.append({"id": r["id"], "name": r.get("name"), "at": r.get("at"), "app": r.get("app"), "file": r.get("file"), "day": r.get("day"),
                     "sha": r.get("sha"), "backfilled": bool(r.get("backfilled")), "fit": bool(m.get("fit")),
                     "placed": placed, "known": known, "dropped": r["id"] in dropped, "t": t, "map_id": r.get("map_id"),
                     "rooms": list(r.get("rooms") or []), "plan": m.get("plan"), "stale": bool(m.get("stale")), "hand_at": m.get("hand_at"),
                     "owner": bool(m.get("owner")), "carried": bool(m.get("carried_at"))})
    key = json.dumps([pid, [[x["id"], x["placed"], x["known"], x["dropped"], x["t"], x["plan"], x["stale"], x["fit"], x["file"], x["sha"], x["at"],
                             x["hand_at"], x["owner"], x["carried"]]
                            for x in rows], dec, gone, drawn, doors,
                      away], sort_keys=True, default=str)
    cache = snap["cache"]
    with _CACHE_LOCK:
        hit = cache.get(key)
    if hit is not None:
        return hit
    members = [{k: x[k] for k in ("id", "map_id", "placed", "known", "dropped", "rooms", "t", "fit", "owner", "carried")} for x in rows]
    for x, r in zip(rows, scans):
        x["details"] = _house_details(r, x.pop("t"), x.pop("plan"))
    model = {"id": pid, **build_place(rows, dec, drawn), "gone": gone, "floor_id": floor, "members": members, "away": away}
    try:
        from . import loft_finder as LF  # noqa: PLC0415
        model["lofts_found"] = LF.find_lofts(combined_heights(model))
    except Exception:  # noqa: BLE001 — the lofts are said where they can be found
        _quiet_error("scan_history:place_lofts_found")
        model["lofts_found"] = None
    model["replace"] = replace_plan(model, drawn, doors, dec) if drawn is not None and only is None else None
    with _CACHE_LOCK:
        for k in [k for k, v in cache.items() if isinstance(v, dict) and v.get("id") == model["id"]]:
            cache.pop(k, None)                           # this place as it was: never asked again
        cache[key] = model
        while len(cache) > CACHE_MAX:
            cache.pop(next(iter(cache)))
    return model


# ══ The place stands as one, over every room it covers (2026-12-27, the owner's pick: "Re-place by itself") ══════════
# A scan was placed at its upload over the rooms it fitted then (v0.38.364 fitted one room at a time), and that stood
# for ever: a scan of a living room and its kitchen placed on the living room alone pokes into the neighbours. Now the
# rooms a place covers are worked out from where its scans stand together (rooms_covered, the one rule), and where it
# covers a room it isn't placed on, or pokes out of the rooms it is placed on by more than OUTSIDE_M along OUTSIDE_SHARE
# of its outline, its re-place is worked out: its outline laid over each set of drawn rooms it could be (each room near
# it, and rooms that touch taken together: roomplan_import._unions), by roomplan_import's own several-room placing
# (_place_picked(several=True): its walls along the rooms' edges, its middle on theirs), never turned past PLACE_TURN
# all told (a place is never turned round by this: the placing's turn and the settling's together), then settled on the rooms' drawn edges by the place's own line-up (fit_lines,
# its fused walls, the house's drawn doors and the place's own as tie points where both have them). A re-place settles a
# place where it stands, never carries it to another room (review 2026-12-27: a room scanned with a closet poking out was
# laid on the identical room next door): a set is looked at only where it holds every room the place covers now and
# each of its rooms is one the place stands on now, and a fit is taken only where the place keeps REPLACE_KEEP of
# itself on where it stood. The set it covers best (area in both over area in either) is its fit, where it covers them
# clearly better (REPLACE_CLEAR) than any set of other rooms (a place standing half on each of two rooms is neither's),
# and it is taken only where it covers them clearly better than the place covers the best of those sets where it stands. The
# fit is one move of the house's metres: the anchor (the scan lying
# where it stands) takes it, and every lined-up member on its floor follows (its own line-up composed with it; one that
# won't line up, or one the owner left out, stays where it is), so the files and captures of one place always stand
# together. Only the scans' plans move: calibration points, receivers, room
# outlines, sub-zones and the 3D file's pieces are in the house's metres and stay. Done by itself once after the update
# (async_replace_after_update: every member placed by its upload for certain, none lined up by hand, none whose upload's
# placement isn't known (a scan with no record, its plan keeping no pose of it), none to ask about; after a
# backup confirmed written; never again by itself, not after an Undo either), or at an upload whose scan makes its place
# cover more rooms (async_after_upload); any other place that wants one gets the suggestion instead, the same
# re-place on press (replace_press). Each re-place is a ledger entry in scan_places (old and new placements, rooms
# before and after, when, how), and Undo puts every member back while each still stands as it left it. A place standing
# on a scan placed by hand (review 2026-12-28 of round 5c) is never fitted to the drawn rooms by itself: it stands where
# it was put, and its other scans that line up on it, away from it, are laid on it (_onto_owner, the ledger's `onto`): by
# itself, at the update's pass (or an upload that makes it cover more rooms), only onto a scan the owner placed himself
# and where each was placed by its upload for certain, turned REG_TURN_ASK at most and keeping REPLACE_KEEP of its floor
# where it stood; else on press. Nothing else moves, the scan he placed least of all.
REPLACE_CLEAR = RP.PLACE_CLEAR   # a re-place covers its rooms by this much more than where the place stands: the margin
                                 # autoplace calls one place clearly better than another
REPLACE_NEAR_M = REG_LOCAL[1]    # drawn rooms this near the place (their boxes) are rooms it may be laid over
REPLACE_KEEP = 0.5               # a re-place keeps this share of the place on where it stood: a scan placed centred on one
                                 # of the two rooms it covers moves by a quarter of its width; one moved off itself is
                                 # carried to another room, never settled where it stands
REPLACE_LEDGER_MAX = 12          # re-places a place's ledger keeps, the newest
REPLACE_TRIES = 3                # starts a re-place by itself that fails (put back) is tried at, each after a backup of its own


def _cells_of(polys: list) -> set:
    return RP._fill([P for P in polys if len(P) >= 3])  # noqa: SLF001


def _iou(A: set, B: set) -> float:
    return len(A & B) / len(A | B) if A or B else 0.0


def _then(first: tuple, second: tuple) -> tuple:
    """Two moves of the house's metres (each (turn, about, shift), as moved reads them) as one, `first` then `second`,
    about the origin."""
    t1, a1, s1 = first
    t2, a2, s2 = second
    c, s = math.cos(t2), math.sin(t2)
    o = moved((0.0, 0.0), t1, tuple(a1), tuple(s1))           # where the first takes the origin
    o2 = (a2[0] + (o[0] - a2[0]) * c - (o[1] - a2[1]) * s + s2[0], a2[1] + (o[0] - a2[0]) * s + (o[1] - a2[1]) * c + s2[1])
    return (wrap(t1 + t2), (0.0, 0.0), (round(o2[0], 4), round(o2[1], 4)))


def pokes_out(laid: list, rooms: dict[str, list]) -> float:
    """Pure. The share of a place's outline (its scans' outlines together, every 0.1 m along it) more than OUTSIDE_M
    outside every room of `rooms`."""
    U = RP.union_outline(laid, largest=True) if len(laid) > 1 else (laid[0] if laid else None)
    if not U or len(U) < 3 or not rooms:
        return 0.0
    pts = RP._samples([(tuple(U[i - 1]), tuple(U[i])) for i in range(len(U))], 0.1)  # noqa: SLF001
    return sum(1 for p in pts if _outside(p, rooms)) / len(pts) if pts else 0.0


def replace_fit(laid: list, walls: list, marks: list, drawn: dict[str, list], doors: list) -> dict[str, Any] | None:
    """Pure. Where a place fits best over the drawn rooms it could be (the section's words): `laid` its scans' outlines
    on its model, `walls` its fused walls, `marks` its doors' ends ([[a, b], ...]), `drawn` its floor's rooms, `doors` the
    house's drawn doors and windows there. Only sets holding every room the place covers where it stands, of rooms it
    stands on, are looked at, and a fit keeping less than REPLACE_KEEP of the place on where it stood is none (the
    section's words: a re-place never carries a place to another room). {rooms: the set it fits, move: (turn, about,
    shift) of the house's metres, score: its cover of them moved (area in both over area in either), before: the best
    cover of those sets where it stands, turn_deg, shift_m, doors (the place's doors landing on the house's)}, or None
    where it fits no set at all."""
    U = RP.union_outline(laid, largest=True) if len(laid) > 1 else (laid[0] if laid else None)
    if not U or len(U) < 3 or not drawn:
        return None
    U = [[float(p[0]), float(p[1])] for p in U]
    x0, x1, y0, y1 = min(p[0] for p in U), max(p[0] for p in U), min(p[1] for p in U), max(p[1] for p in U)
    e = REPLACE_NEAR_M
    near = {n: [tuple(p) for p in P] for n, P in drawn.items()
            if min(p[0] for p in P) <= x1 + e and max(p[0] for p in P) >= x0 - e and min(p[1] for p in P) <= y1 + e and max(p[1] for p in P) >= y0 - e}
    cells_u = _cells_of([U])
    here = {n for n, P in near.items() if cells_u & _cells_of([P])}           # the rooms it stands on now
    covered = set(RP.rooms_covered(laid, {n: near[n] for n in here}))          # ...and those it covers there
    if not here:
        return None
    sets: dict[tuple, list] = {(n,): [P] for n, P in near.items()}
    sets.update(RP._unions(near, [tuple(p) for p in U]))  # noqa: SLF001
    sets = {names: Ps for names, Ps in sets.items() if covered <= set(names) <= here}
    if not sets:
        return None
    frame = {"openings": [{"a_m": m[0], "b_m": m[1]} for m in marks]}
    fixed_marks = [_mid(q) for q in doors]
    keeps = lambda mv: len(cells_u & _cells_of([[moved(p, *mv) for p in U]])) >= REPLACE_KEEP * len(cells_u)  # noqa: E731
    before = max(_iou(cells_u, _cells_of(Ps)) for Ps in sets.values())
    found = []
    for names, Ps in sets.items():
        several = len(Ps) > 1
        coarse = RP._place_picked([tuple(p) for p in U], None, Ps if several else Ps[0], frame, doors or None, several=several)  # noqa: SLF001
        if coarse is None or abs(wrap(float(coarse["rotation_rad"]))) > RP.PLACE_TURN:
            continue                                   # never turned round: a place whose rooms fit it only so is not theirs
        move = (wrap(float(coarse["rotation_rad"])), (0.0, 0.0), (float(coarse["origin_x_m"]), float(coarse["origin_y_m"])))
        rooms_cells = _cells_of(Ps)
        score = lambda mv: _iou(_cells_of([[moved(p, *mv) for p in U]]), rooms_cells)  # noqa: E731
        best, s0, ndoors = move, score(move), 0
        edges = [[list(P[i - 1]), list(P[i])] for P in Ps for i in range(len(P))]
        fit = fit_lines(edges, [[moved(a, *move), moved(b, *move)] for a, b in walls], turn_max=REG_LOCAL[0], shift_max=REG_LOCAL[1],
                        fixed_marks=fixed_marks or None, moving_marks=[_mid([moved(m[0], *move), moved(m[1], *move)]) for m in marks] or None)
        if fit is not None:
            fine = _then(move, (fit["turn"], tuple(fit["about"]), tuple(fit["shift"])))
            s1 = score(fine)
            if s1 >= s0 - RP.PLACE_TIE and abs(fine[0]) <= RP.PLACE_TURN:
                best, s0, ndoors = fine, s1, fit["doors"]   # walls and doors settle it, unless that slid it off the rooms or
                                                            # turned it past PLACE_TURN all told (the placing's turn and theirs)
        found.append((s0, -len(names), -abs(best[0]) - math.hypot(*best[2]) / 100, names, best, ndoors, keeps(best)))
    ok = [f for f in found if f[6]]                    # one carried off where it stands is another room's, not a settling
    if not ok:
        return None
    s0, _n, _m, names, move, ndoors, _k = max(ok, key=lambda f: f[:3])
    if any(f[0] > s0 - REPLACE_CLEAR for f in found if not set(f[3]) & set(names)):
        return None                                    # as good over rooms it doesn't share: which it is isn't settled here
    return {"rooms": list(names), "move": move, "score": round(s0, 3), "before": round(before, 3),
            "turn_deg": round(math.degrees(move[0]), 1), "shift_m": round(max(math.dist(p, moved(p, *move)) for p in U), 2), "doors": ndoors}


def _what_replace_writes(pid: str, plan: dict) -> dict[str, Any]:
    """What a re-place of place `pid` writes (replace_plan's): its card's shown_token of it is what a press must find again."""
    return {"place": pid, "rooms": (plan.get("fit") or {}).get("rooms"), "writes": [[w["map_id"], w["after"]] for w in plan.get("writes") or []]}


def _what_undo_writes(pid: str, entry: dict) -> dict[str, Any]:
    """What an Undo of a place's last re-place writes: every member's placement before it."""
    return {"place": pid, "at": entry.get("at"), "writes": [[m.get("map_id"), m.get("before")] for m in entry.get("members") or []]}


def replace_plan(model: dict, drawn: dict[str, list], doors: list, dec: dict) -> dict[str, Any]:
    """Pure. A place's re-place as its card, places_now and the update's pass read it (the section's words): {state:
    "replaced" (its last re-place stands: Undo offered, `undo` {shown}), "auto" (it wants one, every lined-up member was
    placed by its upload for certain (_upload_known) and none waits for an answer: the update's pass does it, once),
    "suggest" (it wants one and a member was lined up by hand, or its upload's placement isn't known for certain, or it
    waits: pressed, it is done), or "fits" (nothing to do); rooms: the drawn rooms it
    covers now; placed_on: the rooms it is placed on (recorded at its last re-place, else its scans' uploads'); pokes:
    the share of its outline outside them (pokes_out); fit (replace_fit's, where worked out); writes [{map_id, before,
    after, upload}]: every lined-up member's placement now and after (by its line-up and the fit; one that won't line up,
    or whose picture was cut since, stays where it is, waiting for its own line-up, as does one the owner left out), and
    whether it moves as placed by its upload for certain; shown
    (the press's token); ledger [{at, how, rooms_before, rooms_after, undone}]; once: the update's once-only marker}. A
    place whose last re-place stands and that wants another (a later scan made it cover more) is "auto" or "suggest" with
    its `undo` still there."""
    pid = model["id"]
    led = [e for e in dec.get("replaced") or [] if isinstance(e, dict)]
    placed_on = [str(n) for n in dec["rooms"]] if isinstance(dec.get("rooms"), list) else \
        list(dict.fromkeys(n for m in model.get("members") or [] if not m["dropped"] for n in m.get("rooms") or []))
    on = {n: drawn[n] for n in placed_on if n in drawn} or drawn
    out: dict[str, Any] = {"state": "fits", "rooms": list(model.get("rooms") or []), "placed_on": placed_on,
                           "pokes": round(pokes_out(model.get("outlines") or [], on), 3), "fit": None, "writes": [], "shown": None, "undo": None,
                           "ledger": [{k: e.get(k) for k in ("at", "how", "rooms_before", "rooms_after", "undone", "onto", "onto_by")} for e in led],
                           "once": dec.get("once")}
    live = _live_replace(dec)
    if live is not None:                               # its Undo stays offered whatever comes next
        out.update(state="replaced", undo={"shown": shown_token(_what_undo_writes(pid, live))})
    rows = {r["id"]: r for r in model.get("scans") or []}
    # A place standing on a scan placed by hand (its anchor: review 2026-12-28 of round 5c) stands where it was put; each
    # other scan of it that lines up on it, away from it, is laid on it (_onto_owner): by itself only onto one the owner
    # placed himself, where each was placed by its upload for certain and within the room fit's limits (the owner's pick,
    # "Re-place by itself"), else his to press. Nothing else moves.
    onto = _onto_owner(model, rows)
    if onto is not None and onto[0]:
        writes, alone = onto
        moved_ = [rows.get(next(m["id"] for m in model["members"] if m["map_id"] == w["map_id"])) or {} for w in writes]
        out.update(fit={"rooms": list(model.get("rooms") or []), "move": (0.0, (0.0, 0.0), (0.0, 0.0)), "score": None, "before": None,
                        "onto": next(m["map_id"] for m in model["members"] if m["id"] == model["anchor"]), "onto_by": model.get("anchored_by"),
                        "turn_deg": max((abs(r.get("turn_deg") or 0.0) for r in moved_), default=0.0),
                        "shift_m": max((r.get("moved_m") or 0.0 for r in moved_), default=0.0), "doors": 0},
                   writes=writes, state="auto" if alone else "suggest")
        out["shown"] = shown_token(_what_replace_writes(pid, out))
        return out
    # Re-placed before or not, a place that wants it now is offered it (review 2026-12-27: a later scan that makes a
    # place re-placed once cover more rooms re-places it again at its upload, unless an earlier re-place was undone).
    if model.get("anchor") is None or not model.get("outlines") or not drawn:
        return out
    if not (set(out["rooms"]) - set(placed_on)) and out["pokes"] < OUTSIDE_SHARE:
        return out
    marks = [x["line"] for x in model.get("openings") or [] if x.get("kind", "door") != "window"]
    fit = replace_fit(model["outlines"], [w["line"] for w in model.get("walls") or []], marks, drawn, doors)
    out["fit"] = fit
    if fit is None or fit["score"] < fit["before"] + REPLACE_CLEAR:
        return out
    # A place of one capture whose walls don't lie on the plan where it stands (off_plan) is the owner's to line up: at
    # most suggested, never moved by itself (review 2026-12-28, round 5).
    writes, by_upload = [], not model.get("off_plan")
    for m in model.get("members") or []:
        row = rows.get(m["id"]) or {}
        if m["dropped"]:
            continue                                   # left out by the owner: not part of the place, left where it is
        sure = m["placed"] == "upload" and bool(m.get("known")) and not m.get("owner")   # one he placed himself is his (re-check of 5e, C-1)
        if not fabric_truth.placement_is_readable(m.get("t")):
            by_upload = False                          # standing nowhere: nothing to move, and the owner's to look at
            continue
        line = model["moves"].get(m["id"])
        if line is None:
            # One that won't line up (or whose picture was cut since) takes no part in the place (2026-12-28, superseding
            # round 3's move by the fit alone): it stays where it is, waiting for its own line-up, and the place is the
            # owner's to press, never moved by itself.
            by_upload = False
            continue
        if not sure or row.get("ask"):
            by_upload = False                          # lined up by hand, its upload's placement not known for certain, or a
                                                       # turn to ask about: the owner's to press
        writes.append({"map_id": m["map_id"], "before": m["t"], "after": compose(compose(m["t"], *line), *fit["move"]), "upload": sure})
    if not writes:
        return out
    out.update(writes=writes, state="auto" if by_upload else "suggest")
    out["shown"] = shown_token(_what_replace_writes(pid, out))
    return out


def _onto_owner(model: dict, rows: dict[str, dict]) -> tuple[list[dict], bool] | None:
    """Pure. A place's other scans laid on the scan it stands on (its anchor, build_place's anchored_by): each that lines up
    on it and stands away from where that puts it (its line-up moving it further than AGREE_M somewhere), [{map_id,
    before, after, upload}], and whether every one of them may be by itself (all of them, or none: a place's scans stand
    together). By itself only onto a scan the owner placed himself and that stands there still ("owner": his line-up kept
    on it, or a correction made from it; never a scan a correction only moved laying another's rooms, nor one placed some
    way PadSpan didn't keep: re-check 2026-12-29 of round 5d, B-1), each laid one placed by its upload for certain
    (_upload_known: a scan read from its plan whose upload's placement nobody kept never is, as for the room fit: A-1)
    and not placed by him itself (a correction made from it may have left it where its upload had it: re-check of round
    5e, C-1), within the room fit's own limits (a turn of REG_TURN_ASK at most, `ask`; REPLACE_KEEP of its floor kept
    where it stood, `keep`: never carried across the house nor turned round by itself). Anything else is offered on its
    card: onto one placed by hand some other way ("hand"), onto the oldest where a correction only moved every scan of
    the place ("carried"), and, on a place standing on a scan its upload placed (None), each scan of it a correction
    only moved (re-check of round 5e, B-1: laid back where it lines up, on his press). One that won't line up, or the
    owner left out, stays where it is (heard apart, waiting for its own line-up). None where there is nothing of this
    to lay: its room fit is replace_plan's."""
    by = model.get("anchored_by")
    a = model.get("anchor")
    writes, alone = [], by == "owner"
    for m in model.get("members") or []:
        line, row = model["moves"].get(m["id"]), rows.get(m["id"]) or {}
        if m["id"] == a or m["dropped"] or line is None or not fabric_truth.placement_is_readable(m.get("t")) or (row.get("moved_m") or 0.0) <= AGREE_M \
                or (by is None and not m.get("carried")):
            continue
        upload = m["placed"] == "upload" and bool(m.get("known")) and not m.get("owner")
        if not (upload and not row.get("ask") and (row.get("keep") or 0.0) >= REPLACE_KEEP):
            alone = False
        writes.append({"map_id": m["map_id"], "before": m["t"], "after": compose(m["t"], *line), "upload": upload})
    if by is None and not writes:
        return None
    return writes, alone


def _place_now(model: dict, not_lined_up: bool = False, over: list | None = None) -> dict[str, Any]:
    """A place's model as places_now answers it (that function's words). Not lined up (scans heard apart because they
    won't line up with the rest of their place, `not_lined_up`, or a place of one capture whose walls don't lie on the
    plan, off_plan): every piece unsure and not_lined_up (drawn lighter), and no passage (a doorway where a scan was
    dropped wrong is no link of the rooms there), whatever its upload's fit said (review 2026-12-28 of round 5c: that fit
    is what dropped such a scan wrong; a plan traced on the outer walls' lines, which read a corner room's scan placed
    right as off the plan, is read so no more: plan_agreement). `over`: the outlines of the place a group not lined up
    is heard apart from: its pieces standing there are no second set over the place's own, and are left out (review
    2026-12-28 of round 5c: "never drawn as a second set"); those elsewhere are drawn lighter."""
    pid = model["id"]
    off = bool(not_lined_up or model.get("off_plan"))
    links = not off
    cap = model.get("capture") or {}
    rows = {r["id"]: r for r in model.get("scans") or []}
    members = []
    for m in model.get("members") or []:
        r = rows.get(m["id"]) or {}
        members.append({"id": m["id"], "map_id": m["map_id"], "capture": cap.get(m["id"]), "file": r.get("file"), "app": r.get("app"), "at": r.get("at"),
                        "placed": m["placed"], "dropped": m["dropped"], "lined_up": bool(r.get("lined_up")), "left_out": r.get("left_out"),
                        "same_capture_as": r.get("same_capture_as"), "anchor": m["id"] == model.get("anchor")})
    captures: dict[str, dict] = {}
    for m in members:
        if m["capture"] is not None:
            c = captures.setdefault(m["capture"], {"id": m["capture"], "files": [], "map_ids": []})
            c["files"].append(m["id"])
            c["map_ids"].append(m["map_id"])
    seen = lambda x: {k: x.get(k) for k in ("uid", "seen_by", "captures", "weight", "unsure")} | {"outside": bool(x.get("outside"))}  # noqa: E731
    line = lambda x, keys: {"a": list(x["line"][0]), "b": list(x["line"][1]), **{k: x[k] for k in keys if x.get(k) is not None}, **seen(x)}  # noqa: E731

    def piece(x: dict) -> dict:
        # Its size and turn the way it faces (_facing: width along its first side, its back where the scan saw it, so
        # a sofa drawn from it faces the room as it does), else its footprint's own box.
        P, face = x["poly"], _facing(x["poly"])
        cx, cy, w, d, t = (*_centre(P), math.dist(P[0], P[1]), math.dist(P[1], P[2]), face) if face is not None else _box_of(P)
        return {"id": f"{pid}:{x['uid']}", "c": x.get("c"), "poly": [list(p) for p in x["poly"]], "at": [round(cx, 3), round(cy, 3)],
                "size_m": [round(w, 3), round(d, 3)], "turn_deg": round(math.degrees(t), 1), "b": x.get("b"), "h": x.get("h"),
                "guessed": bool(x.get("g")), "part": x.get("part"), "beyond": bool(x.get("beyond")), **seen(x),
                **({"unsure": True, "not_lined_up": True} if off else {})}
    lofts = (model.get("lofts_found") or {}).get("lofts") or []
    every = [x for k in ("walls", "openings", "objects", "floors") for x in model.get(k) or []]
    over_ = [P for P in over or [] if len(P) >= 3]
    shown = [x for x in model.get("objects") or [] if not (over_ and any(RP._inside(list(_centre(x["poly"])), P) for P in over_))]  # noqa: SLF001
    return {"id": pid, "floor_id": model.get("floor_id"), "rooms": list(model.get("rooms") or []),
            "anchor": next((m["map_id"] for m in members if m["anchor"]), None), "members": members, "captures": list(captures.values()),
            "walls": [line(x, ("foot", "top", "profile")) for x in model.get("walls") or []],
            "openings": [line(x, ("kind", "sill", "head")) for x in model.get("openings") or []],
            "passages": [] if not links else [{**line(x, ("confirm", "pocket")), "id": f"scan:{pid}:{x['uid']}", "width_m": round(math.dist(*x["line"]), 2)}
                                              for x in model.get("passages") or []],
            "not_lined_up": off, "off_plan": bool(model.get("off_plan")), "plan_agree": model.get("plan_agree"),
            "objects": [piece(x) for x in shown if x.get("c") != "stairs"],
            "stairs": [piece(x) for x in shown if x.get("c") == "stairs"],
            "floors": [{"poly": [list(p) for p in x["poly"]], "h": x.get("h"), **seen(x)} for x in model.get("floors") or []],
            "lofts": [dict(lf) for lf in lofts], "outside": dict(model.get("outside") or {}),
            "objects_gone": list(model.get("objects_gone") or []), "changes": len(model.get("changes") or []),
            "replace": {k: v for k, v in (model.get("replace") or {}).items() if k != "writes"} if model.get("replace") else None,
            "counts": {"files": sum(1 for m in members if not m["dropped"]), "captures": len(captures),
                       "twins": sum(1 for m in members if m["same_capture_as"]), "seen_by_2": sum(1 for x in every if (x.get("captures") or 0) >= 2),
                       "unsure": sum(1 for x in every if x.get("unsure")),
                       "beyond": sum(1 for x in model.get("objects") or [] if x.get("beyond") and x.get("c") != "stairs")},
            "gone": list(model.get("gone") or [])}


def places_of(snap: dict, floor_id: str | None = None) -> list[dict[str, Any]]:
    """Pure (off the loop), places_now's body on a snapshot taken with the drawn rooms (_snapshot(hass, rooms=True)):
    every place in force, each once, the oldest first. Every scan in force is heard exactly once (2026-12-27): in its
    place's model; or, where it won't line up with the rest of its place (left out, never merged where it happens to
    stand), in a model of its own with the place's other scans that won't either, built where their plans stand (the
    first of them lies where it stands, the rest lined up on it, so two files of one capture left out together are still
    one voice), each such model an entry of its own after its place ({..., apart_of: the place's id}), and so on for any
    that won't line up with those either. A scan of the place whose plan is on another floor than the place's
    (place_model's `away`) is heard the same way, apart, on its own floor, with the place's other scans there. A scan the
    owner left out of its place (dropped) is heard nowhere: he said what it saw is no part of the place. A place whose
    model can't be built is left out (counted quietly: review 2026-12-27, round 3), never every other place with it.
    `floor_id`: only the entries on that floor."""
    every = _records_of(snap)
    out, seen = [], set()
    for r in every:
        pid = r.get("place") or r["id"]
        if pid in seen or not in_force(r, snap["maps"]):
            continue
        seen.add(pid)                                      # r: the place's oldest scan in force
        if floor_id is not None and all(_floor_now(snap, x) != str(floor_id) for x in _place_scans(r, every, snap["maps"])[1]):
            continue
        try:
            got = _heard(snap, r, every)
        except Exception:  # noqa: BLE001 — that place unread; every other place still read
            _quiet_error("scan_history:place_read")
            continue
        out += [p for p in got if floor_id is None or p.get("floor_id") == str(floor_id)]
    return out


def _heard(snap: dict, r: dict, every: list[dict]) -> list[dict[str, Any]]:
    """Pure. A place's entries as places_of answers them: its model's, then one for each group of its scans heard apart
    (those that won't line up with the rest, those on another floor), each on the floor its first scan's plan is on. A
    group of scans that won't line up with the rest of their place (they meet it, and don't agree with it: left out
    "not_lined_up") takes no part in it and is drawn where it stands, as not lined up (_place_now: lighter, its links
    left out), until it is lined up (review 2026-12-28, round 5: its pieces had been drawn as sure as the place's)."""
    model = place_model(snap, r, every)
    out = [{**_place_now(model), "answers": _answers(snap, model)}]
    why = {x["id"]: x.get("left_out") for x in model.get("scans") or []}
    left = [m["id"] for m in model.get("members") or [] if not m["dropped"] and m["id"] not in model["moves"]] + list(model.get("away") or [])
    while left:                                            # each turn hears some of them, or leaves a floor's that can't be
        sub = place_model(snap, r, every, only=set(left))
        if sub["moves"]:
            off = any(why.get(m["id"]) == "not_lined_up" for m in sub.get("members") or [])
            out.append({**_place_now(sub, not_lined_up=off, over=model.get("outlines") if off else None), "answers": _answers(snap, sub),
                        "apart_of": model["id"]})
            left = [m["id"] for m in sub.get("members") or [] if m["id"] not in sub["moves"]] + list(sub.get("away") or [])
        else:
            left = list(sub.get("away") or [])         # none of them on this floor has walls to stand on: nothing to hear there
    return out


def _model_for(snap: dict, rec: dict, every: list[dict]) -> dict[str, Any]:
    """Pure. The model a scan's card and presses read: its place's; for a scan whose plan is on another floor than its
    place's (place_model's `away`), the model of its place's scans on its floor, heard apart there (no
    re-place of its own: its floor's rooms are not the place's)."""
    model = place_model(snap, rec, every)
    if rec["id"] not in (model.get("away") or []):
        return model
    pid, scans = _place_scans(rec, every, snap["maps"])
    dropped = set((snap["places"].get(pid) or {}).get("dropped") or [])
    fl = _floor_now(snap, rec)
    return place_model(snap, rec, every, only={r["id"] for r in scans if _floor_now(snap, r) == fl and r["id"] not in dropped})


def _answers(snap: dict, model: dict) -> dict[str, list[dict]]:
    """Pure. One flight and one loft a place (2026-12-27: "Per place: one flight, one loft"): each flight and loft its
    scans' plans offer (_answers_copy), laid on the place's model (each plan where it stands, moved by its line-up), as
    {map_id, n, state, flight | loft (what it is the same as: a fused flight's id, or a group of the plans' lofts that
    lie over one another), speaker (the one whose card offers it), with {map_id, n}: the speaker's}. A flight is the
    place's fused stairs piece nearest it (OBJECT_SAME_M: the objects' own matching); a loft the same as another where
    either covers SAME_ROOM of the smaller. Of the plans offering one, the one the owner answered speaks for it (kept,
    or set aside: his answer stands, the first by when its scan came), else the newest capture's (by its own time, the
    model's rank; the later file of one capture): so two files of one capture, or two captures of one stairwell, offer it
    once, and a Keep's own "already" checks stay as they are.
    {stairs: [...], lofts: [...]}."""
    flights = [(x["id"], x["at"]) for x in _place_now(model).get("stairs") or []] if model.get("objects") else []
    rows: dict[str, list[dict]] = {"stairs": [], "lofts": []}
    for m in model.get("members") or []:
        move, t = model["moves"].get(m["id"]), m.get("t")
        got = (snap["maps"].get(m["map_id"]) or {}).get("answers")
        if move is None or not got or not fabric_truth.placement_is_readable(t):
            continue
        lay = lambda P: [moved(fabric_truth.placement_metres(t, p[0], p[1]), *move) for p in P]  # noqa: E731, B023
        for kind in ("stairs", "lofts"):
            for x in got[kind]:
                rows[kind].append({"map_id": m["map_id"], "n": x["n"], "state": x["state"], "_P": lay(x["outline"]),
                                   "_r": (model.get("rank") or {}).get((model.get("capture") or {}).get(m["id"]), -1)})
    for x in rows["stairs"]:
        c = _centre(x["_P"])
        near = min(((math.dist(c, at), fid) for fid, at in flights), default=(math.inf, None))
        x["flight"] = near[1] if near[0] <= OBJECT_SAME_M else f"{x['map_id']}#{x['n']}"
    for i, x in enumerate(rows["lofts"]):
        x["loft"] = next((y["loft"] for y in rows["lofts"][:i] if _covers(y["_P"], x["_P"]) >= SAME_ROOM), f"{x['map_id']}#{x['n']}")
    for kind, key in (("stairs", "flight"), ("lofts", "loft")):
        for k in dict.fromkeys(x[key] for x in rows[kind]):
            same = [x for x in rows[kind] if x[key] == k]
            who = next((x for x in same if x["state"] != "open"), max(reversed(same), key=lambda x: x["_r"]))
            for x in same:
                x.update(speaker=x is who or x["state"] != "open", **{"with": {"map_id": who["map_id"], "n": who["n"]}})
        for x in rows[kind]:
            x.pop("_P")
            x.pop("_r")
    return rows


def voices_of(places: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Pure. Who speaks for what, from places_of's answer: {record id and map id: {place (the entry it is heard in),
    capture (its capture's id: one scanning session, its files one voice)}} for every scan heard; a scan heard nowhere
    (dropped by the owner) is absent. The readers that count or vote by capture (floor stacking, the storeys an upload
    remembers, a correction's check) ask this, so the two files of one capture never count twice."""
    out: dict[str, dict[str, str]] = {}
    for p in places:
        for m in p.get("members") or []:
            if m.get("capture") is not None and m.get("lined_up"):
                v = {"place": p["id"], "capture": m["capture"], "map_id": m["map_id"]}
                out[m["id"]] = v
                out.setdefault(m["map_id"], v)
    return out


async def places_now(hass: HomeAssistant, floor_id: str | None = None) -> list[dict[str, Any]]:
    """THE one read of the house's room scans (2026-12-27: "a double scan is smart enough to choose the best info from both
    scans"): every place in force (on `floor_id`, or every floor), its scans fused into one model, in the house's metres
    as its plans stand now. Each reader of what scans show (the 3D house's and the Atlas's scan furniture, Furnish's
    scan guess, the rooms' links, stairs, lofts, a correction's check, floor stacking, the usage report) asks this, so two
    files of one capture, or two captures of one room, never both draw, count or vote. Built off the event loop from a
    snapshot taken on it, each place once for the same records, placements, answers and rooms (the place cache), so it is
    cheap to ask again. The records' store is loaded first. [{
      id, floor_id      the place (its first scan's record id) and its floor
      rooms             the drawn rooms it covers now (roomplan_import.rooms_covered, where it stands)
      anchor            the plan it stands by (the one the owner lined up by hand last, else the oldest in force
                        lined up); every member follows it
      members           [{id (record), map_id, capture, file, app, at, placed ("upload" | "hand" | False), dropped,
                        lined_up, left_out, same_capture_as, anchor}]
      captures          [{id, files [record ids], map_ids}]: one scanning session each (its files one voice)
      walls             [{a, b, foot?, top?, profile?, uid, seen_by [capture ids], captures, weight, unsure, outside}]
      openings          [{a, b, kind, sill?, head?, ...the same}]; passages [{a, b, id "scan:<place>:<uid>", width_m,
                        confirm, pocket?, ...}] (the doorways its outline was closed across: one link each, its id from
                        the passage's own name, never its place in the list)
      objects, stairs   [{id "<place>:<uid>" (stable), c (RoomPlan's kind), poly (from its back left corner along its width
                        first), at, size_m [width, depth], turn_deg (the way it faces: its first side's direction), b, h,
                        guessed (its kind and height guessed: a DXF's, no capture measured it), part (the drawn room it
                        stands in, or None), beyond (seen through an opening, beyond the room the scans measured: drawn
                        lighter), ...the same}]
      floors            [{poly, h, ...}]; lofts: loft_finder's lofts over the place's heights together
      outside           {walls, openings, objects, at, labels}: what stands outside every drawn room (a room not on the plan)
      objects_gone      [{uid, c, part, by}]: pieces the newest complete capture of their part didn't see
      changes           how many changes wait for the owner (its card answers them)
      replace           replace_plan's answer without its writes: state, rooms, placed_on, pokes, fit, shown, undo,
                        ledger, once
      counts            {files, captures, twins, seen_by_2, unsure, beyond (pieces seen through an opening)}
      gone              the place's scans whose plans are gone (history)
      answers           {stairs, lofts}: each flight and loft its scans' plans offer, and which plan's card speaks for it
                        (_answers: one flight and one loft a place)
      apart_of          on an entry of the scans that won't line up with the rest of their place, or whose plans are on
                        another floor than the place's, heard where they stand: that place's id (its own id
                        "<place>+<record>"; places_of)
    }]. The last whole-house answer's counts are kept for the usage report (PLACES_COUNTS)."""
    await async_get_store(hass)
    snap = _snapshot(hass, rooms=True)
    out = await hass.async_add_executor_job(places_of, snap, floor_id)
    if floor_id is None:
        hass.data.setdefault(DOMAIN, {})[PLACES_COUNTS] = counts_of(out)
    return out


async def answers_now(hass: HomeAssistant, map_id: str, floor_id: str, kind: str) -> tuple[dict[Any, dict], dict[str, dict]]:
    """A scan plan's flights (kind "stairs") or lofts ("lofts") as its place hears them (places_of's answers: one each a
    place): ({n: {state, flight | loft, speaker, with {map_id, n}}}, the place's fused flights by id {id: {poly, h, b,
    ...}}). ({}, {}) for a plan heard in no place (left out by the owner, or with no record): each of its own then speaks
    for itself, as before places were read. Read by the stairs' and the lofts' cards and their Keep (scan_stairs.py,
    scan_lofts.py)."""
    try:
        places = await places_now(hass, floor_id)
    except Exception:  # noqa: BLE001 — each of the plan's own speaks for itself
        _quiet_error("scan_history:answers")
        return {}, {}
    for p in places:
        mine = {x["n"]: x for x in (p.get("answers") or {}).get(kind) or [] if x["map_id"] == map_id}
        if mine:
            return mine, {x["id"]: x for x in p.get("stairs") or []}
    return {}, {}


# The house's room scans counted apart, as the usage report says them (telemetry.plan_sources, env.plans): places_now
# keeps the last whole-house count here, and the report asks places_now first (telemetry.ensure_scan_places).
PLACES_COUNTS = "scan_places_counts"


def counts_of(places: list[dict[str, Any]]) -> dict[str, int]:
    """Pure. {places, captures, files, not_lined_up, off_plan}: the places (an entry apart from its place, places_of's
    apart_of, is no place of its own), the captures (scanning sessions) and the scan files heard in them; the groups of
    scans heard apart because they won't line up with the rest of their place, and the places of one capture whose
    walls don't lie on the plan where they stand (2026-12-28: how often real houses meet either)."""
    return {"places": sum(1 for p in places if not p.get("apart_of")), "captures": sum(len(p.get("captures") or []) for p in places),
            "files": sum(len(c.get("files") or []) for p in places for c in p.get("captures") or []),
            "not_lined_up": sum(1 for p in places if p.get("apart_of") and p.get("not_lined_up")),
            "off_plan": sum(1 for p in places if p.get("off_plan"))}


def _inside_share(A: list, B: list) -> float:
    """How much of outline A lies inside outline B (0 to 1)."""
    pts = RP._room_samples([tuple(p) for p in A]) if len(A) >= 3 and len(B) >= 3 else []  # noqa: SLF001
    return sum(1 for p in pts if RP._inside(list(p), B)) / len(pts) if pts else 0.0  # noqa: SLF001


PART_REACH_M = WALL_FAR_M   # a place's outline outside every drawn room goes to the room it covers nearest, this far at most
                            # (along the outline: a scan saw a room's wall further out than it is drawn, by up to what
                            # makes it one wall seen apart; further on is a room not drawn, a hall, and nobody's: review
                            # 2026-12-27, round 3, at 3 m an undrawn hall joined the room beside it)


def room_parts(U: list, rooms: dict[str, list], others: list[list]) -> dict[str, list]:
    """Pure (off the loop: a raster on plan_geom's grid, as a merged outline is). The fused outline `U` of a place over
    several drawn rooms (`rooms`, {name: outline in house metres}: the rooms it covers) cut into each room's part
    (2026-12-27, the owner's pick for room shapes, "Offer it; you press Take", for a place covering several rooms): what
    lies inside a room is that room's; what lies inside another drawn room (`others`: one the place doesn't cover) is
    nobody's; what lies outside every drawn room (the scans saw a room's wall further out than it is drawn) is the room's
    it is nearest along the outline, within PART_REACH_M (further is a room not drawn: nobody's). So each room's outer
    walls are where the scans have them, and the line between two rooms the place covers stays where they are drawn to
    meet. Laid along the walls' main direction (as plan_geom.merge_outline lays a merge), and each corner put back on
    the corner it stands for (the outline's, a room's, or where the outline crosses a room's side) within UNION_SNAP_M.
    {room: outline}; a room with no part is left out."""
    from PIL import ImageChops, ImageFilter  # noqa: PLC0415
    from . import plan_geom as G  # noqa: PLC0415
    U = [[float(p[0]), float(p[1])] for p in U]
    a = G._wall_angle([U, *rooms.values()])  # noqa: SLF001
    cx, cy = G.centroid(U)
    turn = lambda P, by: G._rotate(P, by, cx, cy) if abs(a) > 1e-4 else [[float(p[0]), float(p[1])] for p in P]  # noqa: E731, SLF001
    Ur, names = turn(U, -a), list(rooms)
    box = G._box([Ur], 2 * G.GRID_M)  # noqa: SLF001
    near = [P for P in (turn(Q, -a) for Q in others) if G._box([P], 0.0)[0] <= box[2] and G._box([P], 0.0)[2] >= box[0]  # noqa: SLF001
            and G._box([P], 0.0)[1] <= box[3] and G._box([P], 0.0)[3] >= box[1]]  # noqa: SLF001
    # Drawn half a cell on, a side lands on its nearest cell (plan_geom._merged's own rule).
    mu, *masks = G._raster([Ur, *(turn(rooms[n], -a) for n in names), *near], (box[0] - G.GRID_M / 2, box[1] - G.GRID_M / 2, box[2], box[3]))  # noqa: SLF001
    drawn = masks[0] if masks else None
    for m in masks[1:]:
        drawn = ImageChops.lighter(drawn, m)
    zones: dict[str, Any] = {}
    claimed = None
    for n, m in zip(names, masks):                     # inside a room: that room's (the first, where two drawn rooms overlap)
        z = ImageChops.multiply(m, mu)
        zones[n] = ImageChops.subtract(z, claimed) if claimed is not None else z
        claimed = ImageChops.lighter(claimed, z) if claimed is not None else z
    left = ImageChops.subtract(mu, drawn) if drawn is not None else mu
    grow = ImageFilter.MaxFilter(3)
    for _step in range(round(PART_REACH_M / G.GRID_M)):  # outside them all: the nearest room's, a cell a step along the outline
        if not left.getbbox():
            break
        moved_any = False
        for n in names:
            g = ImageChops.multiply(zones[n].filter(grow), left)
            if g.getbbox():
                zones[n], left, moved_any = ImageChops.lighter(zones[n], g), ImageChops.subtract(left, g), True
        if not moved_any:
            break
    corners = [p for P in (U, *rooms.values()) for p in P]
    edges = [(P[i - 1], P[i]) for P in rooms.values() for i in range(len(P))]
    for i in range(len(U)):                            # where the outline crosses a room's side
        p, q = U[i - 1], U[i]
        for c, d in edges:
            den = (q[0] - p[0]) * (d[1] - c[1]) - (q[1] - p[1]) * (d[0] - c[0])
            if abs(den) > 1e-12:
                t = ((c[0] - p[0]) * (d[1] - c[1]) - (c[1] - p[1]) * (d[0] - c[0])) / den
                u = ((c[0] - p[0]) * (q[1] - p[1]) - (c[1] - p[1]) * (q[0] - p[0])) / den
                if 0 <= t <= 1 and 0 <= u <= 1:
                    corners.append([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])])
    out = {}
    for n in names:
        if not zones[n].getbbox():
            continue
        ring = turn(G.simplify(G._trace(zones[n], box), G.SIMPLIFY_M), a)  # noqa: SLF001
        snap = [min(corners, key=lambda c: math.dist(c, q)) for q in ring]  # noqa: B023
        ring = RP._clean_ring([[round(float(c[0]), 3), round(float(c[1]), 3)] if math.dist(c, q) <= RP.UNION_SNAP_M  # noqa: SLF001
                               else [round(float(q[0]), 3), round(float(q[1]), 3)] for c, q in zip(snap, ring)])
        if len(ring) >= 3 and _area(ring) > 0:
            out[n] = ring
    return out


def _work(snap: dict, map_id: str) -> dict[str, Any]:
    """Pure (off the loop). A scan's place and what it would give each room it covers: the room's outline as every
    lined-up scan of the place has it, together, laid on the place's model."""
    every = _records_of(snap)
    rec = _find(every, map_id, snap["maps"])
    model = _model_for(snap, rec, every)
    t_new = snap["t"].get(map_id)
    if not fabric_truth.placement_is_readable(t_new):
        raise Refused("not_placed", "Measure or line up the scan first, so it can be compared with the older one.")
    row = next((x for x in model["scans"] if x["id"] == rec["id"]), {})
    move = model["moves"].get(rec["id"])
    lined = move is not None and any(abs(v) > 0 for v in (move[0], *move[2]))
    t_reg = compose(t_new, *move) if lined else dict(t_new)
    floor = model["floor_id"]                                # the place's floor: its plans' now (_floor_now)
    drawn = {n: g["points"] for n, g in (snap.get("rooms") or {}).items() if g["floor"] == floor}
    outs = [[moved(p, *move) for p in P] for P in _outlines_m(rec, t_new)] if move is not None else []
    # Every other lined-up scan of the place's outlines, laid on the model as each is.
    others = [[moved(p, *model["moves"][r["id"]]) for p in P] for r in _place_scans(rec, every, snap["maps"])[1]
              if r["id"] != rec["id"] and r["id"] in model["moves"] for P in _outlines_m(r, _where_s(snap, r))]
    prop = (rec.get("proposal") or {}).get("rooms") or {}
    rooms = []
    parts: dict[str, list] | None = None
    # The rooms this scan was added for, and every room its place covers now (a place over several rooms: each its row).
    for name in [n for n in dict.fromkeys([*(rec.get("rooms") or []), *(model.get("rooms") or [])]) if n in drawn]:
        D = drawn[name]
        best = max(outs, key=lambda P: _covers(P, D), default=None)
        r: dict[str, Any] = {"room": name, "area_drawn": round(_area(D), 2), "state": (prop.get(name) or {}).get("state") or "open"}
        if move is None:
            r["why"] = "not_lined_up"
        elif best is None or _covers(best, D) < SAME_ROOM:
            r["why"] = "no_outline"
        elif sum(1 for D2 in drawn.values() if _covers(best, D2) >= SAME_ROOM) > 1:
            # Its outline covers several rooms: each room is offered its part of the place's outline (room_parts), the
            # scans' walls where they saw them and the line between the rooms where they are drawn to meet.
            if parts is None:
                U = RP.union_outline(model.get("outlines") or [], largest=True) if len(model.get("outlines") or []) > 1 \
                    else ((model.get("outlines") or [None])[0])
                cover = {n: drawn[n] for n in dict.fromkeys([*(model.get("rooms") or []), *(n for n in rec.get("rooms") or [] if n in drawn)])}
                parts = room_parts([list(p) for p in U], cover, [P for n, P in drawn.items() if n not in cover]) if U and len(U) >= 3 else {}
            # Offered only where its part holds the drawn room as the place covering it does (ROOM_COVERED of it inside:
            # review 2026-12-27, round 3): a room the scans saw half of is never offered a shrunken outline.
            if name in parts and _inside_share(D, parts[name]) >= RP.ROOM_COVERED:
                U = parts[name]
                r.update(area_new=round(_area(U), 2), gap_m=round(_edge_gap(U, D), 2), outline_m=U, scans=len(model["moves"]))
            else:
                r["why"] = "part"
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
        got = model.get("lofts_found")
        if got is None:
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
                      | ({"shown": shown_token(_what_take_writes(w, r))} if "outline_m" in r else {}) for r in w["rooms"]],
            # The place over the rooms it covers (2026-12-27): its re-place state for the card (replace_plan's, its writes
            # left out), and what its captures say together (places_now's counts).
            "replace": {k: v for k, v in (model.get("replace") or {}).items() if k != "writes"} if model.get("replace") else None,
            "counts": _place_now(model)["counts"], "outside": dict(model.get("outside") or {}),
            # A place of one capture whose walls don't lie on the plan where it stands (2026-12-28): the card says to line
            # it up; it is drawn lighter and never re-placed by itself until it is.
            "off_plan": bool(model.get("off_plan"))}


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
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_FABRIC, DATA_MAPS, DATA_MODEL))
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
    took: dict[str, Any] = {"state": "taken", "at": _now(), "backup_id": backup_id, "floor": floor, "outline_before": was, "outline_after": new,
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
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS))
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
        done, left = await _put_back(hass, map_id, str(took.get("floor") or _floor_now(snap, rec)), room, took)
        _invalidate(hass)
        _report(hass, ["undone"])
    _answer_room(hs, rec["id"], room, None)
    try:
        await hs.async_save()
    except Exception:
        if took.get("state") != "taken":
            _answer_room(hs, rec["id"], room, took)        # nothing else was done: memory as the file is, Undo offered again
            raise
        # The take is put back already: the Undo stands, memory says so (as a floor's Undo's ledger), and the next save of
        # the records writes it.
        _quiet_error("scan_history:undo_save")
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


REPLACE_BACKUP_KEYS = [MODEL_STORE_KEY, MAPS_STORE_KEY, SCAN_HISTORY_STORE_KEY, CALIBRATION_STORE_KEY]   # the plans' placements, the plans,
# the ledger, and the calibration points' fractions on the plans moved (drawn again from their metres: review 2026-12-28 C-1)


async def _put_placements(hass: HomeAssistant, writes: list[tuple[str, dict, Any, bool]]) -> list[dict]:
    """Each (map id, placement, carry-along note, exact) written through the one writer a correction and Take use, its
    plan's fractions derived again from the house's metres: its receivers' and devices' (async_rederive_map_fracs) and its
    calibration points' (async_remap_from_metres, as a correction and a floor's move draw them again: review 2026-12-28
    C-1), never their metres. What was written: [{map_id, after}] (the placement as stored)."""
    ms, mdl, _fab = _stores(hass)
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    done = []
    for map_id, t, note, exact in writes:
        await mdl.async_put_map_placement(map_id, t if exact else {**t, "origin_anchored": True}, note, exact=exact)
        plan = ms.get_map(map_id)
        if plan is not None and await mdl.async_rederive_map_fracs(map_id, plan):
            await ms.store.async_save(ms.data)
        if cal is not None and callable(getattr(cal, "async_remap_from_metres", None)) and await cal.async_remap_from_metres(map_id):
            await cal.store.async_save(cal.data)
        done.append({"map_id": map_id, "after": copy.deepcopy(mdl.map_transform(map_id))})
    return done


async def _write_replace(hass: HomeAssistant, hs: Any, pid: str, plan: dict, backup_id: str, how: str) -> dict[str, Any]:
    """A place re-placed (replace_plan's `plan`, after the backup `backup_id`): its ledger entry (every member's placement
    before and after, whether it moved as placed by its upload for certain, the rooms before and after) written and
    saved FIRST, marked pending, then every member's plan laid where the fit puts it, then the entry kept as done. So a
    stop between two members' writes leaves the entry for its Undo and for the next start to finish (_finish_pending),
    never a place half moved that nothing knows of. Anything written put back if a write fails (Refused "failed"), a
    member whose write had begun among it (its placement may be in though a later step of it raised). The entry."""
    ms, mdl, _fab = _stores(hass)
    notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    members = [{"map_id": w["map_id"], "before": copy.deepcopy(w["before"]), "after": copy.deepcopy(w["after"]), "note": copy.deepcopy(notes.get(w["map_id"])),
                "upload": bool(w.get("upload", how != "pressed"))} for w in plan["writes"]]
    entry = {"at": _now(), "how": how, "backup_id": backup_id, "rooms_before": list(plan.get("placed_on") or []),
             "rooms_after": list(plan["fit"]["rooms"]), "score_before": plan["fit"]["before"], "score_after": plan["fit"]["score"],
             "members": members, **({"onto": plan["fit"]["onto"], "onto_by": plan["fit"].get("onto_by")} if plan["fit"].get("onto") else {})}
    done: list[dict] = []
    begun: list[dict] = []
    places = hs.data.setdefault(PLACES, {})
    was = places.get(pid)
    mine = dict(was or {})
    led = [*(mine.get("replaced") or []), {**entry, "pending": True}][-REPLACE_LEDGER_MAX:]
    try:
        places[pid] = {**mine, "rooms": list(plan["fit"]["rooms"]), "replaced": led, "once": mine.get("once") or {"at": entry["at"], "by": how}}
        await hs.async_save()
        for m in members:
            begun.append(m)
            done += await _put_placements(hass, [(m["map_id"], m["after"], m["note"], False)])
        entry["members"] = [{**m, "after": d["after"]} for m, d in zip(members, done)]   # as the store keeps them
        places[pid] = {**places[pid], "replaced": [*led[:-1], entry]}
        await hs.async_save()
    except Exception:
        _LOGGER.exception("PadSpan: re-placing a room scan's place failed; putting back what it wrote")
        if was is None:
            places.pop(pid, None)
        else:
            places[pid] = was
        for m in begun:
            try:
                await _put_placements(hass, [(m["map_id"], m["before"], m["note"], True)])
            except Exception:  # noqa: BLE001 — the backup holds it
                _quiet_error("scan_history:replace_put_back")
        try:
            await hs.async_save()                      # the pending entry taken back off the file too
        except Exception:  # noqa: BLE001 — the next start finds it pending with nothing moved, and drops it (_finish_pending)
            _quiet_error("scan_history:replace_put_back_save")
        raise Refused("failed", "The scan couldn't be re-placed, so what was written was put back.") from None
    _invalidate(hass)
    return entry


def _settled(entry: dict) -> dict:
    """A ledger entry with its marks of a re-place or an Undo under way taken off."""
    return {k: v for k, v in entry.items() if k not in ("pending", "undoing")}


async def _finish_pending(hass: HomeAssistant, hs: Any) -> int:
    """At a start, each re-place or Undo a stop cut short, as its ledger entry says (review 2026-12-27, round 3):
      pending   a re-place stopped between its members' writes (_write_replace): finished where it moved a member already
                and every other stands where it stood before (its backup was taken and its entry says what to write);
                one that moved none (stopped before its first write, or failed, put everything back and couldn't save
                that: the owner was told nothing changed) never happened, and is dropped with the marks it brought
      undoing   an Undo stopped between its members' put-backs (replace_undo): finished where it put a member back
                already and every other still stands where the re-place left it; one that put none back (stopped before,
                or failed and laid everything back) leaves the re-place standing, its Undo offered as before
    One with a member moved anywhere else since is left as it is for its Undo, which says so. How many were settled."""
    ms, mdl, _fab = _stores(hass)
    places = hs.data.setdefault(PLACES, {})
    at = lambda m, k: _stands(mdl.map_transform(m["map_id"]), m.get(k))  # noqa: E731
    n = 0
    for pid, dec in list(places.items()):
        led = list(dec.get("replaced") or []) if isinstance(dec.get("replaced"), list) else []
        for i, entry in enumerate(led):
            if not isinstance(entry, dict) or entry.get("undone") or not (entry.get("pending") or entry.get("undoing")):
                continue
            there = [m for m in entry.get("members") or [] if isinstance(m, dict) and ms.get_map(m.get("map_id")) is not None]
            if entry.get("undoing"):
                mine = set((entry["undoing"] or {}).get("members") or [m["map_id"] for m in there]) if isinstance(entry["undoing"], dict) else set()
                todo = [m for m in there if m["map_id"] in mine]
                if not any(at(m, "before") for m in todo):
                    led[i] = {**{k: v for k, v in entry.items() if k != "undoing"}}
                    dec = places[pid] = {**dec, "replaced": led}
                elif all(at(m, "before") or at(m, "after") for m in todo):
                    await _put_placements(hass, [(m["map_id"], m["before"], m.get("note"), True) for m in todo if not at(m, "before")])
                    led[i] = {**_settled(entry), "undone": {"at": _now(), "backup_id": entry["undoing"].get("backup_id"), "finished": True}}
                    dec = places[pid] = {**dec, "rooms": list(entry.get("rooms_before") or []), "replaced": led}
                else:
                    continue
                n += 1
                continue
            if not any(at(m, "after") for m in there):
                led.pop(i)
                rest = {k: v for k, v in dec.items() if k not in ("replaced", "rooms", "once")}
                once = dec.get("once") if (dec.get("once") or {}).get("at") != entry.get("at") else None
                dec = places[pid] = {**rest, **({"replaced": led} if led else {}), "rooms": list(entry.get("rooms_before") or []),
                                     **({"once": once} if once else {})}
                n += 1
                break                                  # its list changed under the loop: any other of its entries next time
            todo = [m for m in there if not at(m, "after")]
            if any(not at(m, "before") for m in todo):
                continue
            done = {d["map_id"]: d["after"] for d in await _put_placements(hass, [(m["map_id"], m["after"], m.get("note"), False) for m in todo])}
            led[i] = {**_settled(entry), "members": [{**m, "after": done.get(m.get("map_id"), m.get("after"))} for m in entry.get("members") or []]}
            dec = places[pid] = {**dec, "replaced": led}
            n += 1
    if n:
        await hs.async_save()
        _invalidate(hass)
        _LOGGER.info("PadSpan: %d room scan re-place(s) or Undo(s) stopped part way were settled", n)
    return n


def _place_of(snap: dict, every: list[dict], map_id: str) -> tuple[dict, dict]:
    """Pure (off the loop): a scan plan's record in force and its place's model."""
    rec = _find(every, map_id, snap["maps"])
    return rec, _model_for(snap, rec, every)


async def replace_press(hass: HomeAssistant, map_id: str, shown: str | None = None) -> dict[str, Any]:
    """The card's suggestion pressed (a place with a scan lined up by hand, or one the update's pass left): the same
    re-place, after a backup, with Undo. Only what the card showed is done (`shown`, its token: same_as_shown). {ok,
    rooms, backup_id}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, _fab = _stores(hass)
    if ms is None or mdl is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL))
    snap, every = await _every(hass, rooms=True)
    _rec, model = await hass.async_add_executor_job(_place_of, snap, every, map_id)
    plan = model.get("replace") or {}
    if plan.get("state") not in ("suggest", "auto"):
        _report(hass, ["refused_nothing"])
        raise Refused("nothing", "This scan's place stands over the rooms it covers: there is nothing to re-place.")
    same_as_shown(shown, _what_replace_writes(model["id"], plan), lambda words: _report(hass, words))
    hs = await async_get_store(hass)
    backup_id = await _auto_backup(hass, "Before placing a room scan over every room it covers", REPLACE_BACKUP_KEYS, mark_absent=True)
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    entry = await _write_replace(hass, hs, model["id"], plan, backup_id, "pressed")
    _report(hass, ["replaced_pressed"])
    return {"ok": True, "rooms": entry["rooms_after"], "backup_id": backup_id}


async def replace_undo(hass: HomeAssistant, map_id: str, shown: str | None = None) -> dict[str, Any]:
    """Undo a place's newest standing re-place (automatic or pressed: _live_replace), after a backup: every member put
    back where it stood, only while each still stands as the re-place left it (one moved since, by hand or by Take:
    said, and nothing done; a plan deleted since has nothing to put back; one a re-place stopped part way never moved,
    or an Undo stopped part way put back already, stands where it stood). Its ledger entry is marked "undoing" (with the
    members it puts back; pressed again, the first press's list stands) and saved first, so a stop between two members'
    put-backs is finished at the next start (_finish_pending), never refused as moved by its own Undo. All or nothing: a write that fails lays the members
    already put back (a write begun among them) where the re-place had them again ("undo_failed"), so the place stands
    as before and its Undo is offered as it was. The re-place is never done again by itself. {ok, put_back}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, _fab = _stores(hass)
    if ms is None or mdl is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL))
    snap, every = await _every(hass)
    rec = _find(every, map_id, snap["maps"])
    pid, _scans = _place_scans(rec, every, snap["maps"])
    hs = await async_get_store(hass)
    dec = (hs.data.get(PLACES) or {}).get(pid) or {}
    live = _live_replace(dec)
    if live is None:
        raise Refused("nothing", "There is no re-place to undo for this scan's place.")
    same_as_shown(shown, _what_undo_writes(pid, live), lambda words: _report(hass, words))
    there = [m for m in live.get("members") or [] if ms.get_map(m.get("map_id")) is not None]
    if live.get("pending") or live.get("undoing"):     # stopped part way: a member never moved, or put back, stands where it stood
        there = [m for m in there if not _stands(mdl.map_transform(m["map_id"]), m.get("before"))]
    if any(not _stands(mdl.map_transform(m["map_id"]), m.get("after")) for m in there):
        _report(hass, ["replace_undo_refused"])
        raise Refused("moved_since", "A scan of this place was moved since it was re-placed, so Undo would put it somewhere else. Nothing was changed.")
    backup_id = await _auto_backup(hass, "Before undoing a room scan placed over every room it covers", REPLACE_BACKUP_KEYS, mark_absent=True)
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    places = hs.data.setdefault(PLACES, {})
    led = list(dec.get("replaced") or [])
    i = next(j for j in range(len(led) - 1, -1, -1) if led[j] is live)   # this re-place's own entry, never another's
    put: list[dict] = []
    # An Undo pressed again after one stopped part way keeps the first one's list of what it puts back (review
    # 2026-12-28, round 4: the second press wrote only what it had left, so a second stop left the place half undone, its
    # Undo refused as moved for good): the members put back already are still this Undo's.
    first = live.get("undoing") if isinstance(live.get("undoing"), dict) and isinstance(live["undoing"].get("members"), list) else None
    undoing = first or {"at": _now(), "backup_id": backup_id, "members": [m["map_id"] for m in there]}
    try:
        led[i] = {**live, "undoing": undoing}
        places[pid] = {**dec, "replaced": led}
        await hs.async_save()
        for m in there:
            put.append(m)
            await _put_placements(hass, [(m["map_id"], m["before"], m.get("note"), True)])
        led = list(led)
        led[i] = {**_settled(live), "undone": {"at": _now(), "backup_id": backup_id}}
        places[pid] = {**dec, "rooms": list(live.get("rooms_before") or []), "replaced": led}
        await hs.async_save()
    except Exception:
        _LOGGER.exception("PadSpan: undoing a room scan's re-place failed; laying back what it had put back")
        places[pid] = dec
        for m in put:
            try:
                await _put_placements(hass, [(m["map_id"], m["after"], m.get("note"), True)])
            except Exception:  # noqa: BLE001 — the backup holds it
                _quiet_error("scan_history:replace_undo_put_back")
        try:
            await hs.async_save()                      # its mark taken back off the file too
        except Exception:  # noqa: BLE001 — the next start finds it marked with nothing put back, and leaves it standing
            _quiet_error("scan_history:replace_undo_put_back_save")
        _invalidate(hass)
        raise Refused("undo_failed", "The re-place couldn't be undone, so every scan of it was laid back where the re-place had put it. "
                                     "Nothing was changed.") from None
    _invalidate(hass)
    _report(hass, ["replace_undone"])
    return {"ok": True, "put_back": len(there)}


def _update_plans(snap: dict) -> tuple[list[tuple[str, dict]], int]:
    """Pure (off the loop). Every place in force the update's pass hasn't looked at (no once-only marker), with its
    re-place (replace_plan's); and how many could not be built (each counted quietly and left for the next start: one
    place that can't be built never stops the pass for the others)."""
    every = _records_of(snap)
    out, seen, broken = [], set(), 0
    for r in every:
        pid = r.get("place") or r["id"]
        if pid in seen or not in_force(r, snap["maps"]) or (snap["places"].get(pid) or {}).get("once"):
            continue
        seen.add(pid)
        try:
            out.append((pid, place_model(snap, r, every).get("replace") or {"state": "fits"}))
        except Exception:  # noqa: BLE001 — that place waits; the others go on
            _quiet_error("scan_history:replace_update_place")
            broken += 1
    return out, broken


async def async_replace_after_update(hass: HomeAssistant) -> dict[str, int]:
    """Once, after this version starts (the owner's pick, "Re-place by itself"): every place that wants a re-place, all its
    lined-up scans placed by their uploads and none waiting for an answer (replace_plan's "auto"), is re-placed over
    every room it covers, after ONE PadSpan backup confirmed written (no backup: nothing done, and the next start tries
    again). Every place looked at gets its once-only marker, so the pass never does a place again, not after an Undo
    either; one that wants it and can't have it by itself (a scan lined up by hand) keeps its card's suggestion, and so
    does one whose re-place failed after the backup at REPLACE_TRIES starts (put back whole each time, its tries kept
    on its place, then its marker's state "failed": never a backup at every start, review 2026-12-28 C-5). Once
    every place has been looked at, the pass is done on this house (REPLACE_PASS) and never runs again: a PadSpan backup
    restored since (its own, or one from before the update, which hold no marker) never re-places anything by itself
    (async_after_restore says the pass is done too). At every start first, a re-place or an Undo stopped part way is
    settled (_finish_pending). Called from the integration's start, after the stores are loaded. {replaced, suggested,
    looked}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    done = {"replaced": 0, "suggested": 0, "looked": 0}
    ms, mdl, _fab = _stores(hass)
    if ms is None or mdl is None:
        return done
    hs = await async_get_store(hass)
    if any(isinstance(e, dict) and (e.get("pending") or e.get("undoing")) for d in (hs.data.get(PLACES) or {}).values() for e in (d.get("replaced") or [])):
        async with _lock(hass):
            try:
                await _finish_pending(hass, hs)
            except Exception:  # noqa: BLE001 — left for its Undo, and looked at again at the next start
                _quiet_error("scan_history:replace_finish")
    if hs.data.get(REPLACE_PASS) or (not _stored(hs) and not any(m.get("kind") == "scan" for m in ms.list_maps() if isinstance(m, dict))):
        return done
    async with _lock(hass):
        if hs.data.get(REPLACE_PASS):
            return done
        plans, left = await hass.async_add_executor_job(_update_plans, _snapshot(hass, rooms=True))   # left: places that wait
        wanted = [(pid, p) for pid, p in plans if p.get("state") == "auto"]
        backup_id = None
        if wanted:
            backup_id = await _auto_backup(hass, "Before placing room scans over every room they cover (once, after the update)", REPLACE_BACKUP_KEYS,
                                           mark_absent=True)
            if not backup_id:
                _LOGGER.error("PadSpan: the safety backup before re-placing room scans couldn't be made, so none was moved; the next start tries again")
                _report(hass, ["replace_waits"])
                wanted = []
        places = hs.data.setdefault(PLACES, {})
        for pid, plan in plans:
            if plan.get("state") == "auto" and backup_id is None:
                left += 1
                continue                                   # no backup: looked at again at the next start
            state = plan.get("state")
            if state == "auto":
                try:
                    await _write_replace(hass, hs, pid, plan, backup_id, "automatic")
                    done["replaced"] += 1
                    _report(hass, ["replaced_auto"])
                except Refused:
                    # Put back, after its backup: looked at again at the next start (a save that didn't reach the disk
                    # once may the next time), REPLACE_TRIES starts at most, then looked at for good, its card offering
                    # it (review 2026-12-28 C-5: one that failed every time kept the pass open, a backup at every start).
                    tries = int((places.get(pid) or {}).get("tries") or 0) + 1
                    if tries < REPLACE_TRIES:
                        places[pid] = {**(places.get(pid) or {}), "tries": tries}
                        left += 1
                        continue
                    state = "failed"
            mine = places.get(pid) or {}
            if not mine.get("once"):
                places[pid] = {**mine, "once": {"at": _now(), "by": "update", "state": state}}
            done["looked"] += 1
            done["suggested"] += plan.get("state") == "suggest"
        if not left:
            hs.data[REPLACE_PASS] = {"at": _now(), "by": "update"}
        await hs.async_save()
    if done["replaced"]:
        _invalidate(hass)
        _LOGGER.info("PadSpan: %d room scan place(s) placed over every room they cover, after a backup (%s); each card has Undo",
                     done["replaced"], backup_id)
    return done


async def async_after_restore(hass: HomeAssistant, written: set) -> None:
    """After a PadSpan backup was restored (ws_backup.ws_store_backup_restore; `written`: the store keys it wrote): a
    restore is the owner choosing where the house's plans stand, so the update's once-only re-place never runs over it.
    Where it wrote the plans, their placements or the records (a backup from before the update holds no once-only
    marker, and the pass's own backup was taken before it wrote any), the pass is said done on this house
    (REPLACE_PASS), and every place in force with no once-only marker of its own gets one ({by: "restore"}): an earlier
    version (0.38.380) drops the house's word at its next save but keeps each place's entry whole, so a restored place
    is still never re-placed by itself after a round trip to it (review 2026-12-28, round 4). A house with no room scan
    has nothing a pass could move, and gets no file for it."""
    if not set(written) & {MAPS_STORE_KEY, MODEL_STORE_KEY, SCAN_HISTORY_STORE_KEY}:
        return
    ms = _stores(hass)[0]
    hs = await async_get_store(hass)
    async with _lock(hass):
        if not _stored(hs) and not any(isinstance(m, dict) and m.get("kind") == "scan" for m in (ms.list_maps() if ms is not None else [])):
            return
        snap = _snapshot(hass)
        every = await hass.async_add_executor_job(_records_of, snap)
        places = hs.data.setdefault(PLACES, {})
        at = _now()
        marked = 0
        for pid in dict.fromkeys(r.get("place") or r["id"] for r in every if in_force(r, snap["maps"])):
            if not (places.get(pid) or {}).get("once"):
                places[pid] = {**(places.get(pid) or {}), "once": {"at": at, "by": "restore"}}
                marked += 1
        if hs.data.get(REPLACE_PASS) and not marked:
            return
        hs.data.setdefault(REPLACE_PASS, {"at": at, "by": "restore"})
        await hs.async_save()


def _invalidate(hass: HomeAssistant) -> None:
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("scan_history:invalidate")


# ══ Websocket ══════════════════════════════════════════════════════════════════
NOT_SAVED_MESSAGE = "The room scans' records couldn't be saved, so nothing was changed. Check Home Assistant's storage and try again."


async def _answer(connection, msg, work) -> None:
    """A command's answer: what `work` gives; a refusal in its own words; and a records' save that didn't reach the disk
    (SaveFailed, where its caller put memory back as the file is: Keep as drawn, a Keep's Undo, a scan left out or put
    back, a change answered) in the card's words, "not_saved" (review 2026-12-28 C-2: it reached Home Assistant as an
    unhandled error, with a traceback in its log)."""
    try:
        res = await work()
    except Refused as err:
        res = err.answer()
    except SaveFailed:
        res = Refused("not_saved", NOT_SAVED_MESSAGE).answer()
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
        if (res.get("replace") or {}).get("state") == "suggest":
            _report(hass, ["replace_suggested"])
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
    """Answer a change a later scan shows (a wall moved, stairs found elsewhere; furniture is never asked about): take the
    later one, keep what the place had, or ask again (a backup first): the house is not changed."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await answer_change(hass, msg["map_id"], msg["key"], msg["answer"])
    await _answer(connection, msg, work)


_SHOWN = vol.All(str, vol.Length(max=64))


@websocket_api.websocket_command({"type": "padspan_ha/scan_place_replace", vol.Required("map_id"): str, vol.Optional("shown"): _SHOWN})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_place_replace(hass: HomeAssistant, connection, msg) -> None:
    """Place a scan's place over every room it covers, as its card suggests (a backup first, Undo after): every scan of
    it that lines up moves together, nothing else in the house does. shown: the suggestion's token from the card, refused when the
    re-place would now write something else."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await replace_press(hass, msg["map_id"], msg.get("shown"))
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_place_replace_undo", vol.Required("map_id"): str, vol.Optional("shown"): _SHOWN})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_place_replace_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo a scan's place's last re-place (by itself or pressed), a backup first: every scan put back while each still
    stands as the re-place left it. shown: the Undo's token from the card."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await replace_undo(hass, msg["map_id"], msg.get("shown"))
    await _answer(connection, msg, work)


WS_COMMANDS = (ws_scan_history, ws_scan_rescan_preview, ws_scan_rescan_take, ws_scan_rescan_keep, ws_scan_rescan_undo, ws_scan_place_drop,
               ws_scan_place_change, ws_scan_place_replace, ws_scan_place_replace_undo)
