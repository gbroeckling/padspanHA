# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Scan history: one record per room scan added, and a new scan of a room or floor shown as a proposal in the house's
frame (research "House mapping hard cases", build 11 and decision D; the owner agreed on 2026-12-21 that this adds a
record per scan).

The record (maps store, "scan_imports": {id: record}), made when a scan is added (ws_maps.ws_maps_scan_create) and kept
when its plan is deleted, so a later scan can still be compared with it:
  id, map_id       "imp_" and 8 hex digits; the scan's plan
  at, name, file   when it came (UTC), the plan's name, the kind of file (json, usdz, dxf, ...)
  app, sha         what the file says made it (APPS: a mark in the file, else None) and the first 16 hex digits of its
                   SHA-256 (the same file added again, another storey of it)
  floor_id, level  the floor it was added to; the storey drawn ({id, name, n, elevation_m}) and every storey of the file
                   (levels), for a scan of several
  rooms            the rooms it covers: picked, or found by its placing
  placement        its placement as added (origin, scales, turn, lean): where it stood when its plan is gone
  size_m, frame    the picture's metres across and down; the turn and shift that laid the scan's own frame on it
  walls, doors     its walls and its doors and doorways, [ax, ay, bx, by] fractions of the picture (WALLS_MAX, DOORS_MAX)
  outlines         its rooms' outlines, fractions of the picture
  other_storeys    a scan of several storeys: each other storey's walls in this picture's fractions (floor_stack reads
                   them: where the scan says the floor above stands)
  rescan_of        the record of the scan it is a new scan of, or None
  corrected        the plans corrected from it (scan_correct's ledger, read again each time: made, or no longer the last)
  proposal         a new scan's answer, room by room: {rooms: {room: {state: accepted | declined, ...}}}
A scan added before records were kept has none stored: it is read from its plan's record as it is (backfilled: its
rooms' outlines for walls), so it can be the older scan of a new one.

A new scan of the same room or floor (the same rooms, or outlines that cover each other: _earlier) is a PROPOSAL, never
a change. Its walls are lined up on the older scan's walls in the house's metres (fit_lines: a turn and a shift only,
furniture never counted, its doors on the older scan's doors where the turn is in doubt), and the differences are said:
walls moved, walls only in one of them, doors new or gone, each room's drawn outline against the new scan's. Nothing
attached to the house's coordinates moves: receivers, calibration points, signal walls, furniture all stay. Take the
new outline, for one room, after a backup: the room's outline becomes the new scan's, on its plan too, and the new scan
is laid where the comparison put it; Undo puts each back while it is still as the take left it. Keep as drawn says no.
The usage report counts each in words only (telemetry.SCAN_HISTORY_EVENTS).
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import logging
import math
import os
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from . import roomplan_import as RP
from .const import DATA_FABRIC, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY, NOT_LOADED_MESSAGE
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

KEY = "scan_imports"
RECORDS_MAX = 200           # records kept: past it, the oldest of a plan since deleted go first
WALLS_MAX = 400             # walls a record keeps (the longest)
DOORS_MAX = 60
OUTLINES_MAX = 8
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
    FIT_ON_M of a fixed line, as moved), before (the same, unmoved), mean (the nearness scored)}; None with too little to
    go on."""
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
    about = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    cell = lambda x, y: (int(round(x / FIT_CELL_M)), int(round(y / FIT_CELL_M)))  # noqa: E731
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
        v = sum(1.0 - near.dist(x, y) / r for x, y in placed(th, dx, dy, fine)) / len(fine)
        if not marks:
            return v
        m = sum(max(0.0, 1.0 - min(math.dist(p, q) for q in fmarks) / r) for p in placed(th, dx, dy, marks)) / len(marks)
        return (1 - FIT_MARKS) * v + FIT_MARKS * m

    def share(th: float, dx: float, dy: float) -> float:
        return sum(1 for x, y in placed(th, dx, dy, every) if near.dist(x, y) <= FIT_ON_M) / len(every)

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
        found.append((exact(th, dx, dy), th, dx, dy))
    found.sort(key=lambda f: -f[0])
    top = found[0]
    if marks and len(found) > 1:
        hits = lambda f: sum(1 for p in placed(f[1], f[2], f[3], marks) if min(math.dist(p, q) for q in fmarks) <= 0.4)  # noqa: E731
        close = [f for f in found if f[0] >= top[0] - 0.03]
        top = max(close, key=lambda f: (hits(f), f[0]))
    return {"turn": round(top[1], 6), "about": [round(about[0], 3), round(about[1], 3)], "shift": [round(top[2], 3), round(top[3], 3)],
            "score": round(share(top[1], top[2], top[3]), 3), "before": round(share(0.0, 0.0, 0.0), 3), "mean": round(top[0], 3)}


# ══ The differences between two scans in the house's metres (pure) ════════════════════════════════════════════════
WALL_MOVED_M = 0.05         # a wall this far from where the older scan had it has moved
WALL_FAR_M = 0.6            # ...and one further than this from any is only in one of them
WALL_MIN_M = 0.8            # walls shorter than this are never said gone or new (a stub, a scanner's glimpse)
PARALLEL = math.sin(math.radians(8))
DOOR_SAME_M = 0.5
CHANGES_MAX = 12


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


def differences(old_walls: list, new_walls: list, old_doors: list, new_doors: list) -> dict[str, Any]:
    """Pure. What changed from the older scan to the new one, both in the house's metres and lined up: {changes [{kind:
    wall_moved | wall_gone | wall_new | door_new | door_gone, a, b, by_m?}], counts {kind: n}}, the biggest first."""
    out: list[dict[str, Any]] = []
    for a, b in old_walls:
        ln = math.dist(a, b)
        if ln < 0.4:
            continue
        m = _match((a, b), new_walls)
        if m is None:
            if ln >= WALL_MIN_M:
                out.append({"kind": "wall_gone", "a": list(a), "b": list(b), "len_m": round(ln, 2)})
        elif abs(m[1]) >= WALL_MOVED_M:
            out.append({"kind": "wall_moved", "a": list(a), "b": list(b), "by_m": round(abs(m[1]), 2), "len_m": round(ln, 2)})
    for c, d in new_walls:
        ln = math.dist(c, d)
        if ln >= WALL_MIN_M and _match((c, d), old_walls) is None:
            out.append({"kind": "wall_new", "a": list(c), "b": list(d), "len_m": round(ln, 2)})
    mid = lambda q: ((q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2)  # noqa: E731
    for mine, theirs, kind in ((new_doors, old_doors, "door_new"), (old_doors, new_doors, "door_gone")):
        for q in mine:
            if not any(math.dist(mid(q), mid(r)) <= DOOR_SAME_M for r in theirs):
                out.append({"kind": kind, "a": list(q[0]), "b": list(q[1])})
    counts: dict[str, int] = {}
    for c in out:
        counts[c["kind"]] = counts.get(c["kind"], 0) + 1
    weight = lambda c: (c.get("by_m") or 0.3) * (c.get("len_m") or 1.0)  # noqa: E731
    return {"changes": sorted(out, key=weight, reverse=True)[:CHANGES_MAX], "counts": counts}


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


def _longest(lines: list, most: int) -> list:
    if len(lines) <= most:
        return lines
    keep = set(sorted(range(len(lines)), key=lambda i: -math.dist(lines[i][:2], lines[i][2:]))[:most])
    return [q for i, q in enumerate(lines) if i in keep]


def floor_order(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The house's indoor floors bottom-up: [{id, name, base_m}], by their base heights (ModelStore), the registry's
    order where two share one."""
    from .presence_rules import is_outdoor_floor  # noqa: PLC0415
    from .starter_house import house_floors  # noqa: PLC0415
    mdl = _stores(hass)[1]
    bases = (mdl.floor_base_elevations_m() or {}) if mdl is not None else {}
    floors = [f for f in house_floors(hass) if isinstance(f, dict) and f.get("id") and not is_outdoor_floor(f["id"])]
    order = {str(f["id"]): i for i, f in enumerate(floors)}
    out = [{"id": str(f["id"]), "name": str(f.get("name") or f["id"]), "base_m": float(bases.get(str(f["id"]), 0.0) or 0.0)} for f in floors]
    return sorted(out, key=lambda f: (f["base_m"], order[f["id"]]))


def _levels_said(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: lv.get(k) for k in ("id", "name", "n", "elevation_m", "named")} for lv in parsed.get("levels") or []
            if isinstance(lv, dict) and str(lv.get("id") or "").startswith("story_")]


def other_storeys(hass: HomeAssistant, parsed: dict[str, Any], floor_id: str) -> list[dict[str, Any]]:
    """A scan of several storeys drawn on `floor_id`: each other storey and the floor of the house it matches, by
    order (the storey above the one drawn goes on the floor above): [{id, name, n, named, elevation_m, floor_id, floor,
    height_differs}] (floor_id None where the house has no floor there). height_differs: the file's heights and the
    house's floors' bases disagree by more than FLOOR_HEIGHT_TOL_M."""
    levels, drawn = _levels_said(parsed), parsed.get("level")
    me = next((lv for lv in levels if lv["id"] == drawn), None)
    if me is None or len(levels) < 2:
        return []
    order = floor_order(hass)
    ids = [f["id"] for f in order]
    here = ids.index(floor_id) if floor_id in ids else None
    out = []
    for lv in levels:
        if lv["id"] == drawn:
            continue
        i = here + (lv["n"] - me["n"]) if here is not None else None
        fl = order[i] if i is not None and 0 <= i < len(order) else None
        differs = bool(fl and isinstance(lv.get("elevation_m"), (int, float)) and isinstance(me.get("elevation_m"), (int, float))
                       and abs((fl["base_m"] - order[here]["base_m"]) - (lv["elevation_m"] - me["elevation_m"])) > FLOOR_HEIGHT_TOL_M)
        out.append({**lv, "floor_id": fl["id"] if fl else None, "floor": fl["name"] if fl else None, "height_differs": differs})
    return out


FLOOR_HEIGHT_TOL_M = 0.6


def storey_links(hass: HomeAssistant) -> dict[str, dict[str, str]]:
    """Each file of several storeys already drawn on this house, by its sha: its storeys each linked to the floor its
    order gives ({sha: {level id: floor id}}), so the same file added again on another floor draws, unasked, the storey
    that floor's place says (plan_file_import._roomplan)."""
    ms = _stores(hass)[0]
    order = [f["id"] for f in floor_order(hass)]
    out: dict[str, dict[str, str]] = {}
    for rec in _stored(ms).values():
        lv, levels = rec.get("level") or {}, rec.get("levels") or []
        if not rec.get("sha") or not lv or rec.get("floor_id") not in order:
            continue
        here = order.index(rec["floor_id"])
        for other in levels:
            i = here + int(other.get("n") or 0) - int(lv.get("n") or 0)
            if 0 <= i < len(order):
                out.setdefault(rec["sha"], {}).setdefault(str(other.get("id")), order[i])
    return out


def _stored(ms: Any) -> dict[str, dict]:
    v = (getattr(ms, "data", None) or {}).get(KEY)
    return v if isinstance(v, dict) else {}


def _placement(t: Any) -> dict[str, float] | None:
    if not isinstance(t, dict):
        return None
    return {k: float(t[k]) for k in ("origin_x_m", "origin_y_m", "rotation_rad", "scale_x_m", "scale_y_m", "shear_rad")
            if isinstance(t.get(k), (int, float)) and not isinstance(t.get(k), bool)}


def build_record(*, raw: bytes, parsed: dict[str, Any], frame: dict[str, Any], map_id: str, name: str, floor_id: str,
                 rooms: list[str], placement: dict | None, others: list[dict] | None = None) -> dict[str, Any]:
    """Pure. A scan's record as added (the module's words). `others`: a scan of several storeys' other storeys, each
    {id, name, n, elevation_m, walls [[a, b], ...] in the file's own metres}."""
    walls = _longest([_frac_line(frame, a, b) for a, b in frame.get("walls") or []], WALLS_MAX)
    doors = [_frac_line(frame, o["a_m"], o["b_m"]) for o in frame.get("openings") or [] if o.get("kind") in ("door", "opening", None)][:DOORS_MAX]
    lv = next((x for x in _levels_said(parsed) if x["id"] == parsed.get("level")), None)
    rec: dict[str, Any] = {
        "id": "imp_" + os.urandom(4).hex(), "map_id": map_id, "at": _now(), "name": str(name or "")[:120], "file": parsed.get("file"),
        "app": app_of(raw, parsed), "sha": sha_of(raw), "floor_id": floor_id, "level": lv, "levels": _levels_said(parsed) if lv else [],
        "rooms": list(dict.fromkeys(str(r) for r in rooms or [] if r))[:12], "placement": _placement(placement),
        "size_m": [round(float(frame["across_m"]), 3), round(float(frame["down_m"]), 3)],
        "frame": {"turn_rad": round(float(frame.get("turn_rad") or 0.0), 6), "shift_m": [round(float(v), 4) for v in frame.get("shift_m") or (0.0, 0.0)]},
        "walls": walls, "doors": doors,
        "outlines": [[[round(p[0] / frame["across_m"], 4), round(p[1] / frame["down_m"], 4)] for p in r["points_m"]] for r in frame.get("rooms") or []
                     if len(r.get("points_m") or []) >= 3][:OUTLINES_MAX],
        "rescan_of": None, "corrected": [],
    }
    if others:
        left = WALLS_MAX
        rec["other_storeys"] = []
        for o in others:
            lines = _longest([_frac_line(frame, _in_frame(frame, a), _in_frame(frame, b)) for a, b in o.get("walls") or []], max(0, left))
            left -= len(lines)
            rec["other_storeys"].append({k: o.get(k) for k in ("id", "name", "n", "elevation_m")} | {"walls": lines})
    return rec


def _backfilled(m: dict, t: Any) -> dict[str, Any]:
    """A scan added before records were kept, read from its plan's record: its rooms' outlines stand for its walls."""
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


def records(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every scan's record, the oldest first: those kept, and one read from each scan plan that has none."""
    ms, mdl, _fab = _stores(hass)
    stored = _stored(ms)
    have = {r.get("map_id") for r in stored.values()}
    order = {m.get("id"): i for i, m in enumerate(ms.list_maps() if ms else [])}
    old = [_backfilled(m, mdl.map_transform(m["id"]) if mdl else None) for m in (ms.list_maps() if ms else [])
           if isinstance(m, dict) and m.get("kind") == "scan" and m.get("id") not in have]
    # The ones read from their plans first, in the plans' order; then the kept ones as they were added (a stable sort by
    # their time keeps two added in the same second in that order).
    return sorted(old, key=lambda r: order.get(r.get("map_id"), 10 ** 6)) + sorted(stored.values(), key=lambda r: str(r.get("at") or ""))


def _lines_m(rec: dict, t: Any, key: str = "walls", source: list | None = None) -> list[list[list[float]]]:
    """A record's lines (or `source`) in the house's metres, through placement `t`."""
    if not fabric_truth.placement_is_readable(t):
        return []
    out = []
    for q in source if source is not None else rec.get(key) or []:
        a, b = fabric_truth.placement_metres(t, q[0], q[1]), fabric_truth.placement_metres(t, q[2], q[3])
        out.append([[round(a[0], 3), round(a[1], 3)], [round(b[0], 3), round(b[1], 3)]])
    return out


def _where(mdl: Any, rec: dict) -> Any:
    """Where a record's scan stands now: its plan's placement, else where it stood when added (its plan deleted)."""
    t = mdl.map_transform(rec["map_id"]) if mdl is not None and rec.get("map_id") else None
    return t if fabric_truth.placement_is_readable(t) else rec.get("placement")


def _outlines_m(rec: dict, t: Any) -> list[list[list[float]]]:
    if not fabric_truth.placement_is_readable(t):
        return []
    return [[[round(v, 3) for v in fabric_truth.placement_metres(t, p[0], p[1])] for p in P] for P in rec.get("outlines") or []]


PLAN_FILES = ("easy_floorplan", "floorplanner")   # a drawing from another app, not a measurement: never a scan's older twin


def _earlier(every: list[dict], rec: dict, mdl: Any) -> dict | None:
    """The latest scan before `rec` of the same room or floor: on its floor, sharing a room, or with outlines covering
    each other (SAME_ROOM). Scans only: a plan file from another app is a drawing, and is no scan's older twin."""
    if rec.get("file") in PLAN_FILES:
        return None
    mine = _outlines_m(rec, _where(mdl, rec))
    best = None
    for r in every:
        if r is rec:
            break
        if r.get("map_id") == rec.get("map_id") or r.get("floor_id") != rec.get("floor_id") or r.get("file") in PLAN_FILES:
            continue
        same = bool(set(r.get("rooms") or []) & set(rec.get("rooms") or []))
        if not same and mine:
            theirs = _outlines_m(r, _where(mdl, r))
            same = any(_covers(A, B) >= SAME_ROOM for A in mine for B in theirs)
        if same:
            best = r
    return best


def _report(hass: HomeAssistant, words: list[str]) -> None:
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in words:
            bump(hass, "scan_history:" + w)
    except Exception:  # noqa: BLE001 — the report never stops a scan or a press
        _quiet_error("scan_history:report")


def _keep_records(ms: Any, stored: dict[str, dict]) -> None:
    """At most RECORDS_MAX: the oldest of a plan since deleted go first, then the oldest."""
    if len(stored) <= RECORDS_MAX:
        return
    have = {m.get("id") for m in ms.list_maps()}
    order = sorted(stored.values(), key=lambda r: (r.get("map_id") in have, str(r.get("at") or "")))
    for r in order[:len(stored) - RECORDS_MAX]:
        stored.pop(r["id"], None)


async def async_record_import(hass: HomeAssistant, *, raw: bytes, parsed: dict[str, Any], frame: dict[str, Any], info: dict[str, Any],
                              placed: dict | None, pick: list[str] | None, floor_id: str, others: list[dict] | None = None) -> dict[str, Any]:
    """A scan's record, kept at its upload (ws_maps.ws_maps_scan_create), and the earlier scan of the same room or floor
    it is a new scan of: {rescan_of: {name, at} | None}. Nothing in the house changes."""
    ms, mdl, _fab = _stores(hass)
    rooms = list(pick or []) or list((placed or {}).get("rooms") or []) or ([placed["room"]] if (placed or {}).get("room") else [])
    rec = build_record(raw=raw, parsed=parsed, frame=frame, map_id=info["id"], name=str(info.get("name") or ""), floor_id=floor_id,
                       rooms=rooms, placement=mdl.map_transform(info["id"]) if mdl is not None else None, others=others)
    stored = ms.data.setdefault(KEY, {})
    stored[rec["id"]] = rec
    old = _earlier(records(hass), rec, mdl)
    if old is not None:
        rec["rescan_of"] = old["id"]
        if old.get("backfilled"):                  # kept, so the comparison outlives the older scan's plan
            stored[old["id"]] = old
    _keep_records(ms, stored)
    await ms.store.async_save(ms.data)
    _report(hass, ["record", *(["rescan"] if old else [])])
    return {"rescan_of": {"name": old.get("name"), "at": old.get("at")} if old else None}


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


def _synced(mdl: Any, ms: Any, rec: dict) -> bool:
    """The record's corrections brought up to date: each made now "made", one it had no longer the last "not_last"
    (undone, or the plan corrected again since). True when it changed."""
    now = _ledger_rows(mdl, ms, rec.get("map_id"))
    key = lambda r: (r.get("map_id"), r.get("at"))  # noqa: E731
    was = {key(r): r for r in rec.get("corrected") or [] if isinstance(r, dict)}
    out = [{**r, "state": "made"} for r in now] + [{**r, "state": "not_last"} for k, r in was.items() if k not in {key(n) for n in now}]
    out.sort(key=lambda r: str(r.get("at") or ""))
    if out != rec.get("corrected"):
        rec["corrected"] = out[-12:]
        return True
    return False


def summary(hass: HomeAssistant, rec: dict, every: list[dict]) -> dict[str, Any]:
    """A record as a Library row shows it."""
    ms = _stores(hass)[0]
    old = next((r for r in every if r.get("id") == rec.get("rescan_of")), None)
    prop = (rec.get("proposal") or {}).get("rooms") or {}
    corrected = rec.get("corrected") if not rec.get("backfilled") else _ledger_rows(_stores(hass)[1], ms, rec.get("map_id"))
    return {"map_id": rec.get("map_id"), "at": rec.get("at"), "file": rec.get("file"), "app": rec.get("app"), "level": rec.get("level"),
            "backfilled": bool(rec.get("backfilled")), "corrected": [{k: r.get(k) for k in ("plan", "at", "state")} for r in corrected or []],
            "rescan_of": {"name": old.get("name"), "at": old.get("at"), "gone": ms.get_map(old.get("map_id")) is None} if old else None,
            "answered": sorted(n for n, v in prop.items() if isinstance(v, dict) and v.get("state") in ("taken", "kept_drawn"))}


async def history(hass: HomeAssistant) -> dict[str, Any]:
    """Every scan plan's record as its Library row shows it, {map_id: summary}; the corrections read again."""
    ms, mdl, _fab = _stores(hass)
    if ms is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    every = records(hass)
    changed = False
    for rec in _stored(ms).values():
        changed |= _synced(mdl, ms, rec)
    if changed:
        await ms.store.async_save(ms.data)
    # A scan added before records were kept is a new scan of an earlier one by the same rule (_earlier), worked out here.
    for rec in every:
        if rec.get("backfilled") and not rec.get("rescan_of"):
            old = _earlier(every, rec, mdl)
            rec["rescan_of"] = old["id"] if old else None
    have = {m.get("id") for m in ms.list_maps()}
    return {"ok": True, "scans": {r["map_id"]: summary(hass, r, every) for r in every if r.get("map_id") in have}}


# ══ A new scan of a room or floor: the proposal ════════════════════════════════════════════════════════════════════
REG_MIN = 0.55              # the share of the new scan's walls on the older one's for the two to be called lined up
REG_GLOBAL = (math.radians(6), 3.0)   # a new scan not placed by its upload: looked for this far round each quarter turn
TOOK_TOL_M = 0.002


def _find(every: list[dict], map_id: str) -> dict:
    rec = next((r for r in reversed(every) if r.get("map_id") == map_id), None)
    if rec is None:
        raise Refused("no_record", "That room scan isn't there any more.")
    return rec


def _starts(old_walls: list, new_walls: list, placed: bool) -> tuple[list, float, float]:
    """Where to look for the line-up: the scan where its upload placed it; else (or as well) each quarter turn of its
    walls' main direction onto the older scan's, its middle on theirs."""
    starts = [(0.0, (0.0, 0.0))]
    if placed:
        return starts, math.radians(4), 1.0
    mid = lambda L: (sum((a[0] + b[0]) / 2 for a, b in L) / len(L), sum((a[1] + b[1]) / 2 for a, b in L) / len(L))  # noqa: E731
    (ox, oy), (nx, ny) = mid(old_walls), mid(new_walls)
    # _main_turn lays a set of lines' main direction on the axes: the new scan's turned onto the older one's is the
    # difference of the two, at each quarter turn.
    base = RP._main_turn([(tuple(a[:2]), tuple(b[:2])) for a, b in new_walls]) - RP._main_turn([(tuple(a[:2]), tuple(b[:2])) for a, b in old_walls])  # noqa: SLF001
    starts += [(base + k * math.pi / 2, (ox - nx, oy - ny)) for k in range(4)]
    return starts, REG_GLOBAL[0], REG_GLOBAL[1]


def _drawn_rooms(mdl: Any, floor: str) -> dict[str, list]:
    return {n: [[float(p[0]), float(p[1])] for p in g.get("points_m") or []] for n, g in (mdl.room_geometry_m() or {}).items()
            if isinstance(g, dict) and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == floor and len(g.get("points_m") or []) >= 3}


def _work(hass: HomeAssistant, map_id: str) -> dict[str, Any]:
    """The comparison of a new scan with the older one of the same room or floor, worked out from the house as it is."""
    ms, mdl, _fab = _stores(hass)
    if ms is None or mdl is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    every = records(hass)
    rec = _find(every, map_id)
    old = next((r for r in every if r.get("id") == rec.get("rescan_of")), None) or (_earlier(every, rec, mdl) if rec.get("backfilled") else None)
    if old is None:
        return {"rec": rec, "old": None}
    t_new, t_old = mdl.map_transform(map_id), _where(mdl, old)
    if not fabric_truth.placement_is_readable(t_new) or not fabric_truth.placement_is_readable(t_old):
        raise Refused("not_placed", "Measure or line up the scan first, so it can be compared with the older one.")
    old_w, new_w = _lines_m(old, t_old), _lines_m(rec, t_new)
    old_d, new_d = _lines_m(old, t_old, "doors"), _lines_m(rec, t_new, "doors")
    m = ms.get_map(map_id) or {}
    placed = bool(((m.get("scan") or {}).get("placed") or {}).get("fit")) or bool(rec.get("backfilled"))
    starts, turn_max, shift_max = _starts(old_w, new_w, placed) if old_w and new_w else ([(0.0, (0.0, 0.0))], 0.0, 0.0)
    mid = lambda q: [(q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2]  # noqa: E731
    fit = fit_lines(old_w, new_w, turn_max=turn_max, shift_max=shift_max, starts=starts,
                    fixed_marks=[mid(q) for q in old_d], moving_marks=[mid(q) for q in new_d]) if old_w and new_w else None
    if placed and fit and fit["score"] < REG_MIN:      # placed, but not on the older scan: looked for further
        s2, tm, sm = _starts(old_w, new_w, False)
        wide = fit_lines(old_w, new_w, turn_max=tm, shift_max=sm, starts=s2, fixed_marks=[mid(q) for q in old_d], moving_marks=[mid(q) for q in new_d])
        fit = wide if wide and wide["score"] > fit["score"] else fit
    lined = bool(fit) and fit["score"] >= REG_MIN
    move = (fit["turn"], tuple(fit["about"]), tuple(fit["shift"])) if lined else (0.0, (0.0, 0.0), (0.0, 0.0))
    put = lambda L: [[moved(a, *move), moved(b, *move)] for a, b in L]  # noqa: E731
    new_wr, new_dr = put(new_w), put(new_d)
    # An older scan with no walls kept (one added before records were kept, with no room outline): nothing to set the
    # new one's walls against, so no wall is said new or gone; each room's drawn outline is still compared.
    diff = differences(old_w, new_wr, old_d, new_dr) if old_w else {"changes": [], "counts": {}}
    t_reg = compose(t_new, *move) if lined else dict(t_new)
    corners = [fabric_truth.placement_metres(t_new, x, y) for x in (0.0, 1.0) for y in (0.0, 1.0)]
    moved_m = max(math.dist(c, moved(c, *move)) for c in corners) if lined else 0.0
    # Each room it covers: the new scan's outline over the drawn one (the one covering it most), taken only where one
    # outline of the scan is that room's alone.
    floor = str(rec.get("floor_id") or DEFAULT_FLOOR_ID)
    drawn = _drawn_rooms(mdl, floor)
    outs = [[moved(p, *move) for p in P] for P in _outlines_m(rec, t_new)]
    prop = (rec.get("proposal") or {}).get("rooms") or {}
    rooms = []
    for name in [n for n in rec.get("rooms") or [] if n in drawn]:
        D = drawn[name]
        best = max(outs, key=lambda P: _covers(P, D), default=None)
        row: dict[str, Any] = {"room": name, "area_drawn": round(_area(D), 2), "state": (prop.get(name) or {}).get("state") or "open"}
        if best is None or _covers(best, D) < SAME_ROOM:
            row["why"] = "no_outline"
        elif sum(1 for n2, D2 in drawn.items() if _covers(best, D2) >= SAME_ROOM) > 1:
            row["why"] = "several"
        else:
            row.update(area_new=round(_area(best), 2), gap_m=round(_edge_gap(best, D), 2), outline_m=best)
        rooms.append(row)
    return {"rec": rec, "old": old, "t_new": t_new, "t_reg": t_reg, "lined": lined, "fit": fit, "moved_m": round(moved_m, 2),
            "old_w": old_w, "diff": diff, "rooms": rooms, "floor": floor, "comparable": bool(old_w)}


def _to_frac(t: dict, p: Any) -> list[float]:
    from types import SimpleNamespace  # noqa: PLC0415
    from .model_store import ModelStore  # noqa: PLC0415
    f = ModelStore.metres_to_map_frac(SimpleNamespace(data={"map_transforms": {"t": t}}), float(p[0]), float(p[1]), "t")
    return [round(f[0], 4), round(f[1], 4)] if f else [0.0, 0.0]


def preview(hass: HomeAssistant, map_id: str) -> dict[str, Any]:
    """The card's facts for a scan: whether it is a new scan of a room or floor scanned before and, if so, how they line
    up, what changed, and what each room it covers would take. Writes nothing."""
    w = _work(hass, map_id)
    old = w["old"]
    if old is None:
        return {"ok": True, "rescan": False}
    ms = _stores(hass)[0]
    t = w["t_reg"]
    fit = w["fit"] or {}
    return {"ok": True, "rescan": True,
            "old": {"name": old.get("name"), "at": old.get("at"), "gone": ms.get_map(old.get("map_id")) is None, "file": old.get("file")},
            "lined_up": {"ok": w["lined"], "moved_m": w["moved_m"], "turn_deg": round(math.degrees(fit.get("turn") or 0.0), 2) if w["lined"] else 0.0,
                         "score": fit.get("score"), "before": fit.get("before")},
            "drawing": {"old": [_to_frac(t, a) + _to_frac(t, b) for a, b in w["old_w"][:WALLS_MAX]],
                        "changes": [{**{k: c[k] for k in c if k not in ("a", "b")}, "a": _to_frac(t, c["a"]), "b": _to_frac(t, c["b"])} for c in w["diff"]["changes"]]},
            "counts": w["diff"]["counts"], "comparable": w["comparable"],
            "rooms": [{k: v for k, v in r.items() if k != "outline_m"} | {"can_take": "outline_m" in r} for r in w["rooms"]]}


def _lock(hass: HomeAssistant) -> asyncio.Lock:
    dom = hass.data.setdefault(DOMAIN, {})
    if not isinstance(dom.get(_LOCK), asyncio.Lock):
        dom[_LOCK] = asyncio.Lock()
    return dom[_LOCK]


def _kept(ms: Any, rec: dict) -> dict:
    """The record as stored (a backfilled one stored now: its answers outlive its plan)."""
    stored = ms.data.setdefault(KEY, {})
    stored.setdefault(rec["id"], rec)
    return stored[rec["id"]]


def _same(a: Any, b: Any) -> bool:
    try:
        return len(a) == len(b) and all(abs(float(p[0]) - float(q[0])) < 1e-3 and abs(float(p[1]) - float(q[1])) < 1e-3 for p, q in zip(a, b))
    except (TypeError, ValueError, IndexError):
        return False


def _tracing_plan(ms: Any, floor: str, room: str) -> dict | None:
    return next((m for m in ms.list_maps() if isinstance(m, dict) and m.get("kind") not in ("scan", "blank")
                 and str(m.get("floor_id") or DEFAULT_FLOOR_ID) == floor and room in (m.get("room_bounds") or {})), None)


async def take(hass: HomeAssistant, map_id: str, room: str) -> dict[str, Any]:
    """Take the new scan's outline for one room, after a backup: the room's outline (in the house's metres, and on the
    plan it is traced on) becomes the new scan's, and the new scan is laid where the comparison put it. Nothing else
    moves. {ok, room, backup_id}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, fab = _stores(hass)
    if fab is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    w = await hass.async_add_executor_job(_work, hass, map_id)
    if w["old"] is None:
        raise Refused("not_rescan", "This scan isn't a new scan of a room scanned before.")
    row = next((r for r in w["rooms"] if r["room"] == room), None)
    if row is None or "outline_m" not in row:
        _report(hass, ["refused_no_outline"])
        raise Refused("no_outline", "This scan has no outline of that room alone to take.")
    rec = _kept(ms, w["rec"])
    if w["old"].get("backfilled"):                    # the older scan's record kept too, as its answer's other half
        _kept(ms, w["old"])
        rec["rescan_of"] = w["old"]["id"]
    prop = rec.setdefault("proposal", {}).setdefault("rooms", {})
    if (prop.get(room) or {}).get("state") in ("taken", "kept_drawn"):
        raise Refused("decided", "This room was already answered: Undo it first.")
    backup_id = await _auto_backup(hass, f"Before taking a room's outline from the room scan '{rec.get('name') or ''}'",
                                   [FABRIC_STORE_KEY, MODEL_STORE_KEY, MAPS_STORE_KEY])
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    floor, new = w["floor"], [[round(p[0], 3), round(p[1], 3)] for p in row["outline_m"]]
    was = copy.deepcopy(((mdl.room_geometry_m() or {}).get(room) or {}).get("points_m"))
    plan = _tracing_plan(ms, floor, room)
    notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    took: dict[str, Any] = {"state": "taken", "at": _now(), "backup_id": backup_id, "outline_before": was, "outline_after": new,
                            "placement_before": copy.deepcopy(w["t_new"]), "note": copy.deepcopy(notes.get(map_id)), "placement_after": None}
    try:
        if w["lined"] and w["moved_m"] >= 0.01:
            await mdl.async_put_map_placement(map_id, {**w["t_reg"], "origin_anchored": True}, took["note"])
            await mdl.async_rederive_map_fracs(map_id, ms.get_map(map_id))
            took["placement_after"] = copy.deepcopy(mdl.map_transform(map_id))
        res = await fab.async_correct_room(floor, room, {"type": "poly", "points_m": new}, committed_by="correction")
        if not res.get("ok"):
            raise RuntimeError(str(res.get("error") or "room"))
        if plan is not None:
            rb = copy.deepcopy(plan.get("room_bounds") or {})
            took.update(plan_id=plan["id"], rb_before=copy.deepcopy(rb.get(room)))
            t = mdl.map_transform(plan["id"])
            if fabric_truth.placement_is_readable(t):
                rb[room] = {"type": "poly", "points": [[min(1.0, max(0.0, v)) for v in _to_frac(t, p)] for p in new]}
                await ms.async_update_map(plan["id"], room_bounds=rb)
                took["rb_after"] = copy.deepcopy((ms.get_map(plan["id"]) or {}).get("room_bounds", {}).get(room))
        prop[room] = took
        await ms.store.async_save(ms.data)
    except Exception:
        _LOGGER.exception("PadSpan: taking a room's outline from a new room scan failed; putting back what it wrote")
        await _put_back(hass, map_id, floor, room, took, force=True)
        prop.pop(room, None)
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The outline couldn't be taken, so what was written was put back.") from None
    _invalidate(hass)
    _report(hass, ["taken"])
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
    plan = ms.get_map(took["plan_id"]) if took.get("plan_id") else None
    if plan is not None and "rb_after" in took:
        rb = copy.deepcopy(plan.get("room_bounds") or {})
        if force or rb.get(room) == took["rb_after"]:
            if took.get("rb_before") is None:
                rb.pop(room, None)
            else:
                rb[room] = took["rb_before"]
            await ms.async_update_map(plan["id"], room_bounds=rb)
            done += 1
        else:
            left += 1
    return done, left


async def keep_drawn(hass: HomeAssistant, map_id: str, room: str) -> dict[str, Any]:
    """Keep the room as drawn: nothing in the house changes, the card stops asking for it."""
    ms = _stores(hass)[0]
    w = await hass.async_add_executor_job(_work, hass, map_id)
    if w["old"] is None or not any(r["room"] == room for r in w["rooms"]):
        raise Refused("not_rescan", "This scan isn't a new scan of that room.")
    rec = _kept(ms, w["rec"])
    if w["old"].get("backfilled"):
        _kept(ms, w["old"])
        rec["rescan_of"] = w["old"]["id"]
    prop = rec.setdefault("proposal", {}).setdefault("rooms", {})
    if (prop.get(room) or {}).get("state") in ("taken", "kept_drawn"):
        raise Refused("decided", "This room was already answered: Undo it first.")
    prop[room] = {"state": "kept_drawn", "at": _now()}
    await ms.store.async_save(ms.data)
    _report(hass, ["kept_drawn"])
    return {"ok": True}


async def undo(hass: HomeAssistant, map_id: str, room: str) -> dict[str, Any]:
    """Undo a room's answer: a take put back (each part while still as it left it, after a backup), a Keep as drawn
    asked again. {ok, put_back, left_as_is}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms = _stores(hass)[0]
    if ms is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    rec = _find(records(hass), map_id)
    prop = (rec.get("proposal") or {}).get("rooms") or {}
    took = prop.get(room)
    if not isinstance(took, dict):
        raise Refused("nothing", "There is nothing to undo for this room.")
    done = left = 0
    if took.get("state") == "taken":
        backup_id = await _auto_backup(hass, f"Before undoing a room's outline taken from the room scan '{rec.get('name') or ''}'",
                                       [FABRIC_STORE_KEY, MODEL_STORE_KEY, MAPS_STORE_KEY])
        if not backup_id:
            raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
        done, left = await _put_back(hass, map_id, str(rec.get("floor_id") or DEFAULT_FLOOR_ID), room, took)
        _invalidate(hass)
        _report(hass, ["undone"])
    prop.pop(room, None)
    await ms.store.async_save(ms.data)
    return {"ok": True, "put_back": done, "left_as_is": left}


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
    """A new scan of a room or floor against the older one, in the house's frame: how they line up, what changed, and
    what each room would take. Writes nothing."""
    async def work() -> dict[str, Any]:
        res = await hass.async_add_executor_job(preview, hass, msg["map_id"])
        if res.get("rescan"):
            _report(hass, ["compared", "lined_up" if res["lined_up"]["ok"] else "not_lined_up",
                           *(["walls_moved"] if res["counts"].get("wall_moved") else []),
                           *(["doors_changed"] if res["counts"].get("door_new") or res["counts"].get("door_gone") else [])])
        return res
    await _answer(connection, msg, work)


_ROOM = vol.All(str, vol.Length(min=1, max=120))


@websocket_api.websocket_command({"type": "padspan_ha/scan_rescan_take", vol.Required("map_id"): str, vol.Required("room"): _ROOM})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_rescan_take(hass: HomeAssistant, connection, msg) -> None:
    """Take a new scan's outline for one room, after a backup; the new scan laid where it lines up with the older one."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await take(hass, msg["map_id"], msg["room"])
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


WS_COMMANDS = (ws_scan_history, ws_scan_rescan_preview, ws_scan_rescan_take, ws_scan_rescan_keep, ws_scan_rescan_undo)
