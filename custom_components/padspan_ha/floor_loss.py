# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Floor loss only where a floor is, and how much this house's floors take (pure: no Home Assistant object, no I/O,
no clock).

The owner, 2026-12-21 (House mapping hard cases, build 1): every floor between a receiver and a device cost a flat
10 dB (radio_model.SLAB_DB), even where there is no floor: an open stairwell, or the space over a room that rises
into the floor above. ITU-R P.1238 gives about 5 dB for a house floor at 2.4 GHz. With positioning_floor_loss on, a
path is charged only for the floors it really goes through, at this house's own value.

Where a floor has a hole, from what PadSpan already draws (Slabs):

  stairs     a Live Aboard stair (house3d pieces, recipe kind "stairs") opens every floor between the floor it stands
             on and the floor it reaches (to_floor; none: the next one up), over its footprint
  rises      a room whose top (its floor's base, its raise, its height) passes the base of the floor above by RISE_TOL_M
             has no floor over it there, except where a room of the floor above stands (a loft over a living room,
             a room over a tall hall: their floor is the slab)

An Open (Loft) edge needs nothing of its own: PadSpan draws a drop behind one only over a room that rises
(live_aboard_house.js looksDown), and that room's space is a hole already.

A path from a receiver to a device crosses each floor between them at one spot: where the straight line between the
two reaches that floor's height (the room's raise above it counted). The floor is charged there unless the spot is
over a hole. A place not known (the first look of a solve) is charged every floor, at the house's value. What each
floor is at a spot is worked out once per GRID_M square (at its middle) and kept, for live positions ask it for every
receiver of every device each poll; away from every hole nothing is worked out at all.

How much (learn): the house's own calibration visits (radio_model.visits) are fitted again with each value from
DB_MIN to DB_MAX (the floors each reading crosses worked out once: the loss is the value times them), and the value
whose fit explains the readings best, leaning on PRIOR_DB as PRIOR_SD_DB of spread
would, is this house's. Too few readings through a real floor (MIN_ROWS): the prior. Nothing here is stored, and no
point is changed: fabric_refresh.py keeps the value beside the radio model, and fabric_judge.py decides whether
positions use it at all.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from .subzones import piece_footprint

PRIOR_DB = 5.0               # ITU-R P.1238-13: a house's floor at 2.4 GHz
PRIOR_SD_DB = 3.0            # how far a house's own may sit from it before its readings have to say so
DB_MIN, DB_MAX, DB_STEP = 2.0, 15.0, 0.5
FLAT_DB = 10.0               # what every floor cost before (radio_model.SLAB_DB)
RISE_TOL_M = 0.3             # a room rises into the floor above when its top passes that floor's base by this
MIN_ROWS = 20                # readings through a real floor a house needs before its own value is learnt
GRID_M = 0.1                 # what a floor is at a spot is kept per square this wide
GRID_MAX = 50_000            # ...at most this many squares kept (then begun again): about 12 MB at the most


def _inside(x: float, y: float, pts: list) -> bool:
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = float(pts[i][0]), float(pts[i][1])
        xj, yj = float(pts[j][0]), float(pts[j][1])
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _holds(g: dict, x: float, y: float) -> bool:
    """Whether a room's outline (room_geometry_m's shape) holds the point."""
    if g.get("type") == "circle":
        return (x - float(g.get("cx_m") or 0.0)) ** 2 + (y - float(g.get("cy_m") or 0.0)) ** 2 <= float(g.get("r_m") or 0.0) ** 2
    pts = g.get("points_m") or ()
    return len(pts) >= 3 and _inside(x, y, pts)


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def stairs_between(pieces: Any, stack_idx: dict[str, int]) -> list[tuple[int, int, list[list[float]]]]:
    """Every stair that goes from one floor to another: (the lower floor's place in the stack, the upper one's,
    its footprint). A stair with no floor it reaches goes one floor up; one within its own floor is left out."""
    items = pieces.values() if isinstance(pieces, dict) else (pieces or ())
    out = []
    for p in items:
        r = (p or {}).get("recipe") if isinstance(p, dict) else None
        if not isinstance(r, dict) or r.get("kind") != "stairs":
            continue
        lo = stack_idx.get(str(p.get("floor_id") or ""))
        if lo is None:
            continue
        to = str((r.get("params") or {}).get("to_floor") or "") if isinstance(r.get("params"), dict) else ""
        hi = stack_idx.get(to) if to else lo + 1
        if hi is None or hi == lo:
            continue
        try:
            foot = piece_footprint(p)
        except (TypeError, ValueError):
            continue
        out.append((min(lo, hi), max(lo, hi), foot))
    return out


class Slabs:
    """The floors between the stacked floors of a house, and their holes. db: what one real floor takes."""

    def __init__(self, geometry: dict, room_meta: dict, floor_bases: dict[str, float], stack_idx: dict[str, int],
                 pieces: Any = None, db: float = PRIOR_DB, outdoor: Any = None) -> None:
        from .device_heights import raise_of  # noqa: PLC0415
        self.db = float(db)
        self.stack_idx = dict(stack_idx or {})
        out = outdoor or (lambda f: False)
        bases = {f: float(b) for f, b in (floor_bases or {}).items() if _num(b) is not None}
        # Each place in the stack: the base of its lowest indoor floor.
        level: dict[int, float] = {}
        for f, i in self.stack_idx.items():
            if f in bases and not out(f):
                level[i] = min(level.get(i, math.inf), bases[f])
        self.level = level
        meta = room_meta if isinstance(room_meta, dict) else {}
        rooms: list[tuple[int, dict, float, float]] = []   # (stack place, outline, raise, top or inf)
        for name, g in (geometry or {}).items():
            if not isinstance(g, dict):
                continue
            fl = str(g.get("floor_id") or "")
            i = self.stack_idx.get(fl)
            if i is None or out(fl) or fl not in bases:
                continue
            m = meta.get(name) if isinstance(meta.get(name), dict) else {}
            rz = raise_of(m)
            h = _num(m.get("height_m"))
            rooms.append((i, g, rz, bases[fl] + rz + h if h is not None else math.inf))
        # Over each floor (k: the floor between place k and k + 1): the rooms standing on it, and the rooms below
        # it whose space passes it.
        self.upper: dict[int, list[tuple[dict, float]]] = {}
        self.rises: dict[int, list[dict]] = {}
        for k in sorted(level):
            if k + 1 not in level:
                continue
            self.upper[k] = [(g, rz) for i, g, rz, _t in rooms if i == k + 1]
            self.rises[k] = [g for i, g, _rz, top in rooms if i <= k and math.isfinite(top) and top >= level[k + 1] + RISE_TOL_M]
        self.stairs = stairs_between(pieces, self.stack_idx)
        self._raised = {k: any(rz for _g, rz in ups) for k, ups in self.upper.items()}
        # Per floor (k), the box round its holes: a spot outside it is under a real floor, worked out at once.
        self._box: dict[int, tuple[float, float, float, float]] = {}
        for k in self.upper:
            pts = [p for lo, hi, foot in self.stairs if lo <= k < hi for p in foot]
            for g in self.rises.get(k, ()):
                if g.get("type") == "circle":
                    cx, cy, r = float(g.get("cx_m") or 0.0), float(g.get("cy_m") or 0.0), float(g.get("r_m") or 0.0)
                    pts += [(cx - r, cy - r), (cx + r, cy + r)]
                else:
                    pts += list(g.get("points_m") or ())
            if pts:
                self._box[k] = (min(float(p[0]) for p in pts), min(float(p[1]) for p in pts),
                                max(float(p[0]) for p in pts), max(float(p[1]) for p in pts))
        self._cells: dict[tuple[int, int, int], tuple[float, bool]] = {}

    def with_db(self, db: float) -> "Slabs":
        """The same floors at another value (what is kept of them shared: it does not depend on the value)."""
        s = copy.copy(self)
        s.db = float(db)
        return s

    @property
    def holes(self) -> bool:
        """Whether this house has a hole in any floor at all."""
        return bool(self.stairs) or any(self.rises.values())

    def _cell(self, k: int, x: float, y: float) -> tuple[float, bool]:
        """(the raise of the room above at (x, y), whether the floor has a hole there) for the floor between place k
        and k + 1, kept per GRID_M square (at its middle); outside the box round its holes, at once."""
        ix, iy = math.floor(x / GRID_M), math.floor(y / GRID_M)
        got = self._cells.get((k, ix, iy))
        if got is None:
            cx, cy = (ix + 0.5) * GRID_M, (iy + 0.5) * GRID_M
            got = (self._raise_above(k, cx, cy), self.open_at(k, cx, cy))
            if len(self._cells) >= GRID_MAX:
                self._cells.clear()
            self._cells[(k, ix, iy)] = got
        return got

    def _open(self, k: int, x: float, y: float) -> bool:
        b = self._box.get(k)
        if b is None or not (b[0] - GRID_M <= x <= b[2] + GRID_M and b[1] - GRID_M <= y <= b[3] + GRID_M):
            return False
        return self._cell(k, x, y)[1]

    def _above(self, k: int, x: float, y: float) -> float:
        return self._cell(k, x, y)[0] if self._raised.get(k) else 0.0

    def open_at(self, k: int, x: float, y: float) -> bool:
        """Whether the floor between place k and k + 1 has a hole at (x, y), worked out exactly."""
        for lo, hi, foot in self.stairs:
            if lo <= k < hi and _inside(x, y, foot):
                return True
        if any(_holds(g, x, y) for g, _rz in self.upper.get(k, ())):
            return False
        return any(_holds(g, x, y) for g in self.rises.get(k, ()))

    def _raise_above(self, k: int, x: float, y: float) -> float:
        for g, rz in self.upper.get(k, ()):
            if rz and _holds(g, x, y):
                return rz
        return 0.0

    def crossed(self, fa: str, a: tuple[float, float, float | None], fb: str,
                b: tuple[float | None, float | None, float | None]) -> float:
        """How many real floors the straight path from a (x, y, z on floor fa) to b (on fb) goes through. b's x and y
        None: a place not known, every floor counts. Floors not stacked: one, as before."""
        ia, ib = self.stack_idx.get(fa), self.stack_idx.get(fb)
        if ia is None or ib is None:
            return 1.0 if fa != fb else 0.0
        if ia == ib:
            return 0.0
        if b[0] is None or b[1] is None:
            return float(abs(ia - ib))
        if ia > ib:
            a, b, ia, ib = b, a, ib, ia
        ax, ay, az = a
        bx, by, bz = b
        n = 0.0
        for k in range(ia, ib):
            if k + 1 not in self.level:
                n += 1.0
                continue
            x, y = self._spot(k, (ax, ay, az), (bx, by, bz), self.level[k + 1])
            rz = self._above(k, x, y)
            if rz:
                x, y = self._spot(k, (ax, ay, az), (bx, by, bz), self.level[k + 1] + rz)
            if not self._open(k, x, y):
                n += 1.0
        return n

    @staticmethod
    def _spot(_k: int, a: tuple, b: tuple, z: float) -> tuple[float, float]:
        """Where the line from a to b is at height z (its middle where a height is not known)."""
        az, bz = a[2], b[2]
        if az is None or bz is None or abs(bz - az) < 1e-6:
            t = 0.5
        else:
            t = max(0.0, min(1.0, (z - az) / (bz - az)))
        return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])

    def loss(self, fa: str, a: tuple, fb: str, b: tuple) -> float:
        return self.db * self.crossed(fa, a, fb, b)


def flat(stack_idx: dict[str, int], fa: str, fb: str, db: float = FLAT_DB) -> float:
    """What a path between two floors cost before: db for every place in the stack between them (one where the
    stacking is not known)."""
    a, b = stack_idx.get(fa), stack_idx.get(fb)
    return db * (1 if a is None or b is None else abs(a - b))


def between(site: Any, src: tuple, src_z: float | None, x: float | None, y: float | None, z: float | None,
            floor_id: str) -> float:
    """The floors' loss between a receiver (src: x, y, floor) and a device at (x, y, z) on floor_id: the house's own
    holes and value where the site carries them (site.slabs), else the flat rule as before."""
    slabs = getattr(site, "slabs", None)
    if slabs is None:
        return flat(site.stack_idx, src[2], floor_id)
    return slabs.loss(src[2], (src[0], src[1], src_z), floor_id, (x, y, z))


# ── this house's value ────────────────────────────────────────────────────────

def _sse(vs: list[dict], tm: list, model: dict) -> tuple[float, float]:
    """The fit's weighted squared misses over every reading, and the weight."""
    s = w = 0.0
    for v, rows in zip(vs, tm):
        lv = model["level"].get(v["sender"], model["house"])
        for src, x, y in rows:
            got = model["rx"].get(src)
            if got is None:
                continue
            off, n, _rows = got
            r = y - lv - off + 10.0 * n * x
            s += v["w"] * r * r
            w += v["w"]
    return s, w


def through(vs: list[dict], site: Any) -> tuple[int, int]:
    """(readings that go through a real floor, readings that go between floors through a hole only)."""
    slabs = getattr(site, "slabs", None)
    real = hole = 0
    for v in vs:
        fl = v["floor_id"]
        base = site.floor_bases.get(fl)
        for src in v["rx"]:
            pos = site.positions.get(src)
            if not pos or pos[2] == fl:
                continue
            if slabs is None:
                real += 1
                continue
            h = v["h"] if v.get("h") is not None else site.dev_h
            n = slabs.crossed(pos[2], (pos[0], pos[1], site.abs_z.get(src)), fl,
                              (v["x_m"], v["y_m"], None if base is None else base + h))
            if n > 0:
                real += 1
            else:
                hole += 1
    return real, hole


def learn(vs: list[dict], site: Any) -> dict[str, Any]:
    """This house's value for one real floor, from its visits (radio_model.visits) and the site carrying its Slabs:
    {"db", "rows" (readings through a real floor), "open" (between floors through a hole only), "learnt" (False:
    too few rows, the prior)}. The site is not changed."""
    from . import radio_model as rm  # noqa: PLC0415
    slabs = site.slabs
    real, hole = through(vs, site)
    out: dict[str, Any] = {"db": PRIOR_DB, "rows": real, "open": hole, "learnt": False}
    if real < MIN_ROWS:
        return out
    s = copy.copy(site)
    # The floors each reading crosses, worked out once: its loss is the value times them (Slabs.loss), so a reading
    # put back at no value and at 1 dB a floor gives it at every value.
    s.slabs = slabs.with_db(0.0)
    t0 = rm.terms(vs, s)
    s.slabs = slabs.with_db(1.0)
    t1 = rm.terms(vs, s)
    fits: list[tuple[float, float, float]] = []
    steps = int(round((DB_MAX - DB_MIN) / DB_STEP))
    for i in range(steps + 1):
        db = DB_MIN + i * DB_STEP
        s.slabs = slabs.with_db(db)
        tm = [[(src, x, y0 + db * (y1 - y0)) for (src, x, y0), (_s, _x, y1) in zip(r0, r1)] for r0, r1 in zip(t0, t1)]
        model = rm.solve(rm.cells(vs, tm), s)
        sse, w = _sse(vs, tm, model)
        fits.append((db, sse, w))
    # The readings' own spread, from the fit at the prior: a miss of that size costs as much as the prior's spread.
    at_prior = min(fits, key=lambda f: abs(f[0] - PRIOR_DB))
    var = max(1.0, at_prior[1] / max(1e-9, at_prior[2]))
    best = min(fits, key=lambda f: f[1] / (2.0 * var) + (f[0] - PRIOR_DB) ** 2 / (2.0 * PRIOR_SD_DB ** 2))
    out.update(db=round(best[0], 1), learnt=True)
    return out
