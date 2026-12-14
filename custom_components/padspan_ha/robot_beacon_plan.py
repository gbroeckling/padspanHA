# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Where and when the Beacon improvement program may pause the robot (pure).

The Beacon improvement program (robot_beacon.py) pauses a robot vacuum in place
during an ordinary clean, listens to the tag riding it for 90 s, and resumes the
same job. This module decides nothing about the robot itself: it holds the
geometry and the rules, and every time is passed in. No Home Assistant object,
no I/O and no clock read.

- **Cells.** 0.5 m cells in PadSpan metres on the robot's floor
  (`cell_of`/`cell_centre`), so they outlive the robot remaking its own map.
- **The reached floor.** A 0.25 m raster of where the robot's centre has been,
  grown from each clean's truth track (`raster_add`). Only a cell the robot has
  been all round can be paused in (`eligible`): that is the wall proxy, so no
  wall, furniture or no-go area is within 0.4 m.
- **Survey cells** (`extend_survey`): the honest held-out set, about one per
  5 m² of reached floor in each room and at least two, picked farthest-point
  and only ever appended to. They never tune anything, not even the pick.
- **Probe cells and revisits** (`value`, `pick`): where a reading teaches most,
  never within 1 m of a survey cell.
- **The budget** (`budget_ok`): a pause only while the pause time so far plus
  105 s fits in 30 % of the cleaning time so far (the owner's rule), so the
  program can never pass 30 %.

The pick decides *when* (the robot is in a cell now), never *where*: the robot
is never sent anywhere (contracts §21.2.1).
"""

from __future__ import annotations

import math
import statistics
from typing import Any

from .subzones import depth_m, piece_footprint, room_at
from .vacuum_run import WALL_CLEAR_M as _WALL_CLEAR_M
from .vacuum_use import MOVED_M

CELL_M = 0.5                 # a cell, in PadSpan metres on the robot's floor: it outlives the robot remaking its map
RASTER_M = 0.25              # the reached-floor raster
ROBOT_R_M = 0.17             # half the robot's width: a raster cell within this of its track was reached
SEG_MAX_M = 1.0              # two track samples this close: the robot drove the line between them
WALL_CLEAR_M = _WALL_CLEAR_M  # 0.4: the wall proxy (eligible)
REACHED_SHARE = 0.75         # of the raster cells within WALL_CLEAR_M of a cell's centre, reached
DOCK_CLEAR_M = 1.5           # no pause this near the dock
STAIR_CLEAR_M = 0.6          # nor this near a drawn stair
STAIR_NEAR_M = 3.0           # "floor need": this near a drawn stair
OVERLAP_NEED = 0.5           # "floor need": the cell's room lies half or more under another floor's rooms
SURVEY_M2 = 5.0              # one survey cell per this much reached floor in a room (ISO/IEC 18305)
SURVEY_MIN_ROOM = 2          # and at least this many in a room where they fit
VISITS_MAX = 3               # a survey or probe cell takes this many visits
PROBE_CLEAR_M = 1.0          # no probe cell, and no non-survey record, this near a survey cell
HEADING_NEW_DEG = 90.0       # a later visit arrives at least this far round from every earlier one
APART_M = MOVED_M            # 2.0: pauses in one outing at least this far apart (TagWatch tells them apart)
RECENT_M = 0.75              # "a different spot every time": not this near a pause of the last RECENT_OUTINGS
RECENT_OUTINGS = 3
REFERENCE_DAYS = 14          # the stairwell reference cell, revisited this often
CAP_ROOMS = 3                # pauses at most in a room or zone clean
CAP_HOUSE = 8                # and in a whole-house clean (Light, Medium, Off; Heavy has no cap: cap_of)
# Heavy (the owner, 2026-12-14: "I say 30 percent? ... way more than 3x90 seconds"): the 30 % budget alone decides
# how many pauses a clean gets. His 101-min clean: 0.30 x 6060 s / 105 s = 17 pauses, where the cap allowed 3.
SURVEY_EVERY_HEAVY = 4       # on Heavy one pause in this many is the survey's (its readings never become points)
SURVEY_EVERY = 2             # elsewhere: every other pause, as before
M2_PER_MIN = 1.5             # the forecast when a preset has no history
LATE_SHARE = 0.70            # no pause yet with this share of the forecast gone: the next eligible cell will do
PAUSE_S = 90.0
RESUME_ALLOW_S = 15.0
BUDGET_SHARE = 0.30
FIRST_MIN_S = 60.0
STREAMS = ("survey", "probe", "revisit", "reference")
PARTS_OF_DAY = ((0, 6), (6, 12), (12, 18), (18, 24))    # local hours, the time-variety term

EDGE_NEAR_M = 1.0            # the "edge" term: this near a room boundary
GAP_FULL_M = 1.0             # the "gap" term reaches 1 this far from the nearest record
_BETA_Z90 = 3.29             # two-sided 90 %: 2 x 1.645
_DAY_S = 86400.0
WHY = ("no_cell", "apart", "cap", "spent", "recent", "not_new", "wait_survey", "wait_turn", "low_value")

Cell = tuple[int, int]


# ── Cells and the raster ──────────────────────────────────────────────────────

def cell_of(floor_id: str, x_m: float, y_m: float) -> str:
    """The 0.5 m cell a point lies in: "<floor>:<i>:<j>"."""
    return f"{floor_id}:{math.floor(x_m / CELL_M)}:{math.floor(y_m / CELL_M)}"


def cell_centre(cell_id: str) -> tuple[str, float, float]:
    """(floor_id, x_m, y_m) of a cell's middle. A floor id may hold ":"."""
    floor_id, i, j = cell_id.rsplit(":", 2)
    return floor_id, (int(i) + 0.5) * CELL_M, (int(j) + 0.5) * CELL_M


def _raster_ix(x_m: float, y_m: float) -> Cell:
    return math.floor(x_m / RASTER_M), math.floor(y_m / RASTER_M)


def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    """The distance from a point to segment a-b."""
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    t = 0.0 if ll <= 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _mark(out: set[Cell], ax: float, ay: float, bx: float, by: float) -> None:
    """Every raster cell whose centre lies within ROBOT_R_M of segment a-b: the
    cells the robot's body covered on its way (a point when a == b)."""
    r = ROBOT_R_M
    i0, j0 = _raster_ix(min(ax, bx) - r, min(ay, by) - r)
    i1, j1 = _raster_ix(max(ax, bx) + r, max(ay, by) + r)
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            if (i, j) not in out and _seg_dist((i + 0.5) * RASTER_M, (j + 0.5) * RASTER_M, ax, ay, bx, by) <= r:
                out.add((i, j))


def raster_add(cells: set[Cell], track: list[tuple[float, float]]) -> set[Cell]:
    """A new set: `cells` plus every RASTER_M cell within ROBOT_R_M of a track
    sample, or of the segment between two samples at most SEG_MAX_M apart."""
    return raster_add_tracks(cells, [track])


def raster_add_tracks(cells: set[Cell], tracks: list[list[tuple[float, float]]]) -> set[Cell]:
    """raster_add for several tracks at once, never joined to each other (the
    reached floor seeded from a robot's saved map: a run of its floor each)."""
    out = {(int(c[0]), int(c[1])) for c in cells}
    for track in tracks or ():
        prev: tuple[float, float] | None = None
        for p in track or ():
            x, y = float(p[0]), float(p[1])
            if prev is not None and math.hypot(x - prev[0], y - prev[1]) <= SEG_MAX_M:
                _mark(out, prev[0], prev[1], x, y)
            else:
                _mark(out, x, y, x, y)
            prev = (x, y)
    return out


def _near_raster(cx: float, cy: float, radius: float) -> list[Cell]:
    """The raster cells whose centres lie within radius of a point."""
    i0, j0 = _raster_ix(cx - radius, cy - radius)
    i1, j1 = _raster_ix(cx + radius, cy + radius)
    return [(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)
            if math.hypot((i + 0.5) * RASTER_M - cx, (j + 0.5) * RASTER_M - cy) <= radius]


def _poly_dist(fp: list, x: float, y: float) -> float:
    """How far a point is from a footprint polygon: 0 inside."""
    try:
        return max(0.0, -depth_m({"type": "poly", "points_m": fp}, x, y))
    except (TypeError, ValueError, IndexError):
        return math.inf


def _stair_dist(stairs: list[list] | None, x: float, y: float) -> float:
    return min((_poly_dist(fp, x, y) for fp in stairs or () if fp and len(fp) >= 3), default=math.inf)


# ── Eligibility and candidates ────────────────────────────────────────────────

def eligible(cell_id: str, reached: set, rooms_flat: dict, dock_xy: tuple | None, stairs: list[list]) -> str | None:
    """None when a pause in this cell is allowed, else the first reason:
    "unreached", "straddles", "dock" or "stair" (contracts §21.2.1)."""
    floor_id, cx, cy = cell_centre(cell_id)
    if _raster_ix(cx, cy) not in reached:
        return "unreached"
    near = _near_raster(cx, cy, WALL_CLEAR_M)
    if sum(1 for c in near if c in reached) < REACHED_SHARE * len(near):
        return "unreached"
    h = CELL_M / 2
    rooms = {room_at(rooms_flat, floor_id, x, y)
             for x, y in ((cx, cy), (cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h))}
    if len(rooms) != 1:
        return "straddles"
    if dock_xy is None or math.hypot(cx - float(dock_xy[0]), cy - float(dock_xy[1])) < DOCK_CLEAR_M:
        return "dock"
    if _stair_dist(stairs, cx, cy) < STAIR_CLEAR_M:
        return "stair"
    return None


def candidates(floor_id: str, reached: set, rooms_flat: dict, dock_xy, stairs) -> list[dict]:
    """Every eligible cell of the floor: {"id", "x_m", "y_m", "room"}, sorted by
    id. A cell in no room is a candidate too (room ""), for probes only."""
    reached = {(int(c[0]), int(c[1])) for c in reached}
    ratio = round(CELL_M / RASTER_M)
    # A cell's centre lies in its raster cell (ratio * i + ratio // 2), so only cells
    # holding a reached raster cell can qualify.
    ids = {(i // ratio, j // ratio) for i, j in reached}
    out = []
    for ci, cj in ids:
        cid = f"{floor_id}:{ci}:{cj}"
        if eligible(cid, reached, rooms_flat, dock_xy, stairs) is None:
            _f, x, y = cell_centre(cid)
            out.append({"id": cid, "x_m": x, "y_m": y, "room": room_at(rooms_flat, floor_id, x, y)})
    return sorted(out, key=lambda c: c["id"])


def room_areas(reached: set, rooms_flat: dict, floor_id: str) -> dict[str, float]:
    """The reached floor in each room, in m²: the survey's quota (extend_survey)."""
    out: dict[str, float] = {}
    for i, j in reached:
        room = room_at(rooms_flat, floor_id, (int(i) + 0.5) * RASTER_M, (int(j) + 0.5) * RASTER_M)
        if room:
            out[room] = out.get(room, 0.0) + RASTER_M * RASTER_M
    return {r: round(a, 4) for r, a in sorted(out.items())}


def overlap(rooms_flat: dict, floor_id: str) -> dict[str, float]:
    """Per room of this floor, the share of it (on the RASTER_M grid) that lies
    under or over a room of another floor: the "floor need" term's input."""
    others = {n: g for n, g in (rooms_flat or {}).items()
              if isinstance(g, dict) and str(g.get("floor_id") or "") not in ("", floor_id)
              and not str(g.get("floor_id")).startswith("__")}     # "__outside__" is no floor
    out: dict[str, float] = {}
    for name, g in (rooms_flat or {}).items():
        if not isinstance(g, dict) or str(g.get("floor_id") or "") != floor_id:
            continue
        if g.get("type") == "circle":
            cx, cy, r = float(g["cx_m"]), float(g["cy_m"]), float(g["r_m"])
            box = (cx - r, cy - r, cx + r, cy + r)
        else:
            pts = g.get("points_m") or []
            if len(pts) < 3:
                continue
            box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        i0, j0 = _raster_ix(box[0], box[1])
        i1, j1 = _raster_ix(box[2], box[3])
        n = under = 0
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                x, y = (i + 0.5) * RASTER_M, (j + 0.5) * RASTER_M
                if depth_m(g, x, y) < 0:
                    continue
                n += 1
                if any(depth_m(o, x, y) >= 0 for o in others.values()):
                    under += 1
        out[str(name)] = round(under / n, 4) if n else 0.0
    return out


def stairs_of(pieces: Any, floor_id: str) -> list[list[list[float]]]:
    """The footprints (subzones.piece_footprint) of the House3D stairs on this
    floor that lead to another floor; steps within the floor are left out."""
    items = pieces.values() if isinstance(pieces, dict) else (pieces or ())
    out = []
    for p in items:
        r = (p or {}).get("recipe") or {}
        to = str((r.get("params") or {}).get("to_floor") or "")
        if r.get("kind") == "stairs" and str(p.get("floor_id") or "") == floor_id and to != floor_id:
            out.append(piece_footprint(p))
    return out


def reference_cell(cands: list[dict], stairs: list[list] | None) -> str | None:
    """The floor's stairwell reference cell: the eligible cell nearest any drawn
    stair (eligible ones are STAIR_CLEAR_M or more from it); None without stairs."""
    best: tuple[float, str] | None = None
    for c in cands:
        d = _stair_dist(stairs, c["x_m"], c["y_m"])
        if math.isfinite(d) and (best is None or (d, c["id"]) < best):
            best = (d, c["id"])
    return best[1] if best else None


# ── The survey ────────────────────────────────────────────────────────────────

def _quota(area_m2: float) -> int:
    return max(SURVEY_MIN_ROOM, int(math.floor(float(area_m2) / SURVEY_M2 + 0.5)))


def extend_survey(survey: list[dict], cands: list[dict], others_xy: list[tuple[float, float]],
                  room_area_m2: dict[str, float], seed: str) -> list[dict]:
    """survey + the cells appended now; never removes or reorders one.

    Per room (never ""), the quota is max(SURVEY_MIN_ROOM, round(area / SURVEY_M2)),
    capped by its candidates. A room short of it gets cells in farthest-point
    order: each next one the candidate farthest from every survey cell chosen so
    far (on any room), ties to the lower id; the first cell of a room with none is
    its candidate nearest the room's reached centroid (the mean of its
    candidates). No candidate within PROBE_CLEAR_M of a non-survey record
    (others_xy) is taken. Rooms are filled in name order, so the same inputs give
    the same survey."""
    out = [dict(c) for c in survey or ()]
    taken = {c["id"] for c in out}
    others = [(float(p[0]), float(p[1])) for p in others_xy or ()]

    def _free(c: dict) -> bool:
        return c["id"] not in taken and all(
            math.hypot(c["x_m"] - ox, c["y_m"] - oy) >= PROBE_CLEAR_M for ox, oy in others)

    by_room: dict[str, list[dict]] = {}
    for c in cands or ():
        if c.get("room"):
            by_room.setdefault(str(c["room"]), []).append(c)
    for room in sorted(by_room):
        have = sum(1 for c in out if c.get("room") == room)
        need = _quota(room_area_m2.get(room, 0.0)) - have
        pool = sorted((c for c in by_room[room] if _free(c)), key=lambda c: c["id"])
        while need > 0 and pool:
            if have == 0:
                mx = statistics.fmean(c["x_m"] for c in by_room[room])
                my = statistics.fmean(c["y_m"] for c in by_room[room])
                best = min(pool, key=lambda c: (math.hypot(c["x_m"] - mx, c["y_m"] - my), c["id"]))
            else:
                best = min(pool, key=lambda c: (
                    -min(math.hypot(c["x_m"] - s["x_m"], c["y_m"] - s["y_m"]) for s in out), c["id"]))
            out.append({"id": best["id"], "x_m": best["x_m"], "y_m": best["y_m"], "room": room,
                        "seq": len(out) + 1, "made": seed})
            taken.add(best["id"])
            pool.remove(best)
            have += 1
            need -= 1
    return out



# ── The probe value ───────────────────────────────────────────────────────────

def _beta_width(right: int, wrong: int) -> float:
    a, b = 1.0 + right, 1.0 + wrong
    return min(1.0, _BETA_Z90 * math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1.0))))


def _angle(a: float, b: float) -> float:
    d = abs(float(a) - float(b)) % 360.0
    return min(d, 360.0 - d)


def _hour(v: dict, utc_offset_s: float) -> int | None:
    if v.get("hour") is not None:
        return int(v["hour"]) % 24
    if v.get("ts") is None:
        return None
    return int(((float(v["ts"]) + utc_offset_s) % _DAY_S) // 3600)


def _part(hour: int) -> int:
    return next(i for i, (lo, hi) in enumerate(PARTS_OF_DAY) if lo <= hour < hi)


def _pause_visits(visits: dict, cell_id: str) -> list[dict]:
    return [v for v in (visits or {}).get(cell_id) or () if v.get("kind", "pause") == "pause"]


def value(cell: dict, ctx: dict) -> float:
    """How much a reading here would teach: the sum of six terms, each 0..1
    (DWELL_PLAN §2.3). ctx, built by the engine from the manifest:

        {"floor_id": str,
         "rooms_flat": the fabric's rooms,
         "room_rw": {room: [right, wrong]}   from scored NON-survey records only
                                             (survey cells never tune anything),
         "overlap": {room: share}            (overlap()),
         "stairs": [footprint, ...]          (subzones.piece_footprint corners),
         "records_xy": [[x, y], ...]         every record of any kind on this floor,
         "visits": {cell_id: [visit]}        the manifest's visits ({"a", "ts", "kind", "hour"?}),
         "utc_offset_s": float}              the local offset, for a visit without "hour"

    The terms: room uncertainty (the width of the room's Beta(1 + right,
    1 + wrong) 90 % interval), floor need (near a stair, or a room half under
    another floor's), gap (distance to the nearest record, full at 1 m), edge
    (within 1 m of the room's boundary), heading need (every visit in one 90°
    bin) and time variety (every visit in one part of the day)."""
    x, y, room = float(cell["x_m"]), float(cell["y_m"]), str(cell.get("room") or "")
    rooms_flat = ctx.get("rooms_flat") or {}
    total = 0.0
    if room:
        rw = (ctx.get("room_rw") or {}).get(room) or (0, 0)
        total += _beta_width(int(rw[0]), int(rw[1]))
    if _stair_dist(ctx.get("stairs"), x, y) <= STAIR_NEAR_M or (
            room and float((ctx.get("overlap") or {}).get(room, 0.0)) >= OVERLAP_NEED):
        total += 1.0
    recs = ctx.get("records_xy") or ()
    gap = min((math.hypot(x - float(p[0]), y - float(p[1])) for p in recs), default=math.inf)
    total += min(1.0, gap / GAP_FULL_M)
    if room and isinstance(rooms_flat.get(room), dict):
        try:
            if depth_m(rooms_flat[room], x, y) < EDGE_NEAR_M:
                total += 1.0
        except (KeyError, TypeError, ValueError):
            pass
    seen = _pause_visits(ctx.get("visits") or {}, str(cell.get("id") or ""))
    if seen:
        bins = {int((float(v["a"]) % 360.0) // 90.0) for v in seen if v.get("a") is not None}
        if len(bins) <= 1:
            total += 1.0
        off = float(ctx.get("utc_offset_s") or 0.0)
        parts = {_part(h) for v in seen if (h := _hour(v, off)) is not None}
        if len(parts) <= 1:
            total += 1.0
    return round(total, 4)


# ── The budget and the forecast ───────────────────────────────────────────────

def budget_ok(pauses_s: float, cleaning_s: float) -> bool:
    """The owner's 30 %: a pause only when the pause time so far plus this
    pause and its resume fit in 30 % of the cleaning time so far. Cleaning time
    only grows, so a clean can never pass 30 % this way."""
    return float(pauses_s) + PAUSE_S + RESUME_ALLOW_S <= BUDGET_SHARE * float(cleaning_s)


def cap_of(scope: str | None, level: str | None) -> int | None:
    """The most pauses a clean may have: none on Heavy (the 30 % budget decides), else CAP_HOUSE for a whole-house
    clean and CAP_ROOMS for a room or zone clean."""
    if level == "heavy":
        return None
    return CAP_HOUSE if scope == "house" else CAP_ROOMS


def planned(forecast_s: float | None, cap: int | None) -> int:
    """The pauses the forecast fits (the "of" in "2 of 3"); 0 with no forecast. cap None: the budget alone."""
    if forecast_s is None:
        return 0
    fits = int(math.floor(BUDGET_SHARE * float(forecast_s) / (PAUSE_S + RESUME_ALLOW_S)))
    return max(0, fits if cap is None else min(int(cap), fits))


def forecast_s(history: list[float], area_m2: float | None) -> float | None:
    """The median cleaning time of the last 3 cleans of the same key, else the
    area at M2_PER_MIN, else None."""
    last = [float(h) for h in (history or [])[-3:] if h is not None]
    if last:
        return float(statistics.median(last))
    if area_m2:
        return float(area_m2) / M2_PER_MIN * 60.0
    return None


# ── The pick ──────────────────────────────────────────────────────────────────

def _stream_of(cell: dict, st: dict, heading: float | None, survey_ids: set, survey: list[dict],
               check_heading: bool = True) -> str | None:
    """The stream a reading in this cell would be, or None when it is spent.
    check_heading False leaves the heading rule out (a cell the robot is not in);
    with it, a later visit needs a known heading HEADING_NEW_DEG from every earlier one."""
    cid = cell["id"]
    seen = _pause_visits(st.get("visits") or {}, cid)
    ref = st.get("reference") or {}
    if ref.get("cell") == cid:
        last = ref.get("last")
        if last is None or float(st.get("now") or 0.0) - float(last) >= REFERENCE_DAYS * _DAY_S:
            return "reference"

    def _turned() -> bool:
        if not check_heading:
            return True
        return heading is not None and all(
            _angle(heading, v["a"]) >= HEADING_NEW_DEG for v in seen if v.get("a") is not None)

    if cid in survey_ids:
        return "survey" if len(seen) < VISITS_MAX and (not seen or _turned()) else None
    if 1 <= len(seen) < VISITS_MAX:
        return "revisit" if _turned() else None
    if not seen and all(math.hypot(cell["x_m"] - s["x_m"], cell["y_m"] - s["y_m"]) >= PROBE_CLEAR_M
                        for s in survey):
        return "probe"
    return None


def pick(here: dict | None, st: dict) -> dict:
    """Pause now, or not. here: the cell the robot is in now {"id", "x_m",
    "y_m", "room"} with its heading "a" (None: in no eligible cell). st, built by
    the engine:

        {"scope": "house" | "rooms",
         "level": the slider's level (vacuum_use.level_picked): Heavy has no cap and a survey turn 1 in 4,
         "now": epoch s, "cleaning_s": float, "forecast_s": float | None,
         "pauses": [{"x_m", "y_m", "stream", "new": bool}]   this outing's, in order
         "recent": [[x, y], ...]          pauses of the last RECENT_OUTINGS outings,
         "survey": [survey cell, ...]     this floor's,
         "visits": {cell_id: [visit]}     the manifest's,
         "reference": {"cell", "last"}    this floor's reference cell, or {},
         "area": [candidate, ...]         the eligible cells in the clean's area,
         "ctx": value()'s ctx,
         "values": {cell_id: value}}      optional, worked out once per outing

    Answers {"stream", "cell", "value"} or {"stream": None, "why": <word of WHY>}.
    With no never-visited cell left in the area, a later slot ranks the cells by
    their distance to the nearest pause of this outing and of "recent" instead.
    The rules, in order, are contracts §21.2.1's. Where the clean's area has no
    cell of the wanted stream left, slot 1 (like the later slots) takes the
    other stream rather than wait for the late rule."""
    if not here or not here.get("id"):
        return {"stream": None, "why": "no_cell"}
    pauses = list(st.get("pauses") or ())
    hx, hy = float(here["x_m"]), float(here["y_m"])
    if any(math.hypot(hx - float(p["x_m"]), hy - float(p["y_m"])) < APART_M for p in pauses):
        return {"stream": None, "why": "apart"}
    cap = cap_of(st.get("scope"), st.get("level"))
    if cap is not None and len(pauses) >= cap:
        return {"stream": None, "why": "cap"}
    survey = list(st.get("survey") or ())
    survey_ids = {c["id"] for c in survey}
    heading = here.get("a")
    stream = _stream_of(here, st, float(heading) if heading is not None else None, survey_ids, survey)
    if stream is None:
        return {"stream": None, "why": "spent"}
    if stream not in ("reference", "revisit") and any(
            math.hypot(hx - float(p[0]), hy - float(p[1])) < RECENT_M for p in st.get("recent") or ()):
        return {"stream": None, "why": "recent"}

    area = [c for c in st.get("area") or () if c["id"] != here["id"]] + [here]
    avail = {c["id"]: _stream_of(c, st, None, survey_ids, survey, check_heading=False) for c in area}
    visits = st.get("visits") or {}
    here_new = not _pause_visits(visits, here["id"])
    area_new = any(s is not None and not _pause_visits(visits, cid) for cid, s in avail.items())
    if not any(p.get("new") for p in pauses) and area_new and not here_new:
        return {"stream": None, "why": "not_new"}

    ctx = st.get("ctx") or {}
    vals = st.get("values") or {}

    def _value(c: dict) -> float:
        v = vals.get(c["id"])
        return float(v) if v is not None else value(c, ctx)

    out = {"stream": stream, "cell": here["id"], "value": round(_value(here), 3)}
    fc = st.get("forecast_s")
    late = not pauses and fc is not None and float(st.get("cleaning_s") or 0.0) >= LATE_SHARE * float(fc)
    if late:
        return out
    slot = len(pauses) + 1
    every = SURVEY_EVERY_HEAVY if st.get("level") == "heavy" else SURVEY_EVERY
    wanted = ("survey", "reference") if slot % every == 1 else ("probe", "revisit")
    if stream not in wanted and any(s in wanted for cid, s in avail.items() if cid != here["id"]):
        return {"stream": None, "why": "wait_survey" if slot == 1 else "wait_turn"}
    if slot == 1:
        return out

    remaining = [c for c in area if avail.get(c["id"]) is not None
                 and all(math.hypot(c["x_m"] - float(p["x_m"]), c["y_m"] - float(p["y_m"])) >= APART_M
                         for p in pauses)]
    if here not in remaining:
        remaining.append(here)
    if area_new:
        score = {c["id"]: _value(c) for c in remaining}
    else:
        # No never-visited cell left: the farthest from this outing's and the last outings' pauses go first.
        earlier = [(float(p["x_m"]), float(p["y_m"])) for p in pauses]
        earlier += [(float(p[0]), float(p[1])) for p in st.get("recent") or ()]
        score = {c["id"]: min((math.hypot(c["x_m"] - ex, c["y_m"] - ey) for ex, ey in earlier), default=0.0)
                 for c in remaining}
    ranked = sorted(score.values(), reverse=True)
    bar = ranked[max(0, math.ceil(len(ranked) / 3) - 1)]
    if score[here["id"]] < bar:
        return {"stream": None, "why": "low_value"}
    return out


def recent_xy(outings: list[dict]) -> list[list[float]]:
    """The pauses of the last RECENT_OUTINGS outings (the manifest's outings,
    oldest first), for pick's "recent" rule."""
    return [list(p) for o in (outings or [])[-RECENT_OUTINGS:] for p in o.get("pauses") or ()]

