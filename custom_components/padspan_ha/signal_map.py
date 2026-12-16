# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""What each receiver hears at every place of the house, and where a moving device can be (pure: no Home Assistant).

The owner, 2026-12-16, of a video of a robot's beacon beside the robot's own map: "i want to see massive improvements ...
much closer to the robovacs own data", "no goofy patches, improved logic and data collection". The fingerprint match and
the solve each make a fresh guess every poll, one of them for the whole house. Here there is one answer from all that is
known:

- **SignalMap.** Per receiver a distance law (free space, a loss a floor) fitted to the evidence: readings with a known
  place, whoever took them (a robot driving, a robot standing, the owner's calibration points). On top of the law, near
  evidence, what the evidence says beyond it: a Gaussian process solved per cell from its nearest LOCAL squares of evidence.
  Far from any evidence the law alone is left, with the uncertainty that goes with it. `know` says per cell how much
  evidence stands behind it, so a caller can leave the answer to the older methods where there is none.
- **Path.** The places a device can be, carried from reading to reading by how far it can have gone meanwhile, each reading
  weighing every place by how well the map explains it. A device's own strength (a phone is heard weaker than a beacon) is
  a number worked out with the place, learned as it goes.

Measured on one house's 15 recorded robot cleans (2,409 moving readings, each judged by a map that never saw its clean, all
three floors open): typical error 2.6 m as shown then, 0.97 m here; the right room 60 %, 89 %. A map from one good minute in
each room, with no robot: 1.6 m and 79 %. Varying the constants below by a third moves those numbers by about 0.03 m, and
carrying a device's speed forward added nothing: what is left is in the readings (one packet a receiver every 10 s).

Plain Python on purpose: PadSpan needs no numpy. A map of 2,400 cells and 17 receivers is seconds of work, done in the
executor after a clean or a new calibration point; a step of a path is a few hundredths of a second."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

CELL_M = 0.5
REACH_M = 4.0                # evidence this near a cell speaks for it
ELL_M = 1.4                  # how fast what a receiver hears stops being alike, beyond the distance law
WALL = 0.75                  # how alike two places in different rooms are, beside two as near in one: a wall lies between
SPREAD_DB = 5.0              # how far a place lies from the law, typically
SQUARE_DB2 = 4.0             # what two looks at one half-metre square differ by, beyond a reading's own noise
LOCAL = 24                   # the nearest squares a cell is worked out from
LAW = (-59.0, -25.0, -9.0)   # dBm at 1 m, dB per tenfold distance, dB a floor: where the evidence says nothing else
LAW_SD = (7.0, 6.0, 3.0)
NEAR_M = 0.5
KNOWN_SD = 4.0               # evidence as good as a drive's counts in full for `know`, an old point's a quarter
RX_SQUARES = 3               # a receiver heard at fewer squares than this is left to the others

READ_DB = 3.0                # the noise of one reading (a few seconds of packets), in Path
TAILS = 4.0                  # Student t: one receiver far off never decides
TEMPER = 0.9                 # readings of neighbouring seconds repeat each other
MOVE_M = 1.1                 # how far a device goes in 10 s, as a standard deviation
LOST_S = 900.0               # no reading this long: it can be anywhere again
STRENGTH_SD = 6.0            # how much stronger or weaker than the map's own senders a device may be
TINY = 1e-5
LOOK_AGAIN = 6               # every so many readings the whole house is weighed again, not only where it can have gone

Evidence = tuple[float, float, int, float, dict, float, str]      # x, y, floor, height above it, {rx: dBm}, sd, who took it
Cell = tuple[float, float, int, str]                              # x, y, floor, room


def cells_of(rooms: Iterable[tuple[str, int, Sequence[Sequence[float]]]]) -> list[Cell]:
    """The half-metre cells inside each room (name, floor, its outline in metres)."""
    out: list[Cell] = []
    for name, floor, poly in rooms:
        if len(poly) < 3:
            continue
        xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
        n0 = len(out)
        for i in range(math.floor(min(xs) / CELL_M), math.ceil(max(xs) / CELL_M)):
            for j in range(math.floor(min(ys) / CELL_M), math.ceil(max(ys) / CELL_M)):
                x, y = (i + 0.5) * CELL_M, (j + 0.5) * CELL_M
                if _inside(x, y, xs, ys):
                    out.append((x, y, floor, name))
        if len(out) == n0:                      # a room smaller than a cell still has its middle
            out.append((sum(xs) / len(xs), sum(ys) / len(ys), floor, name))
    return out


def _inside(x: float, y: float, xs: list[float], ys: list[float]) -> bool:
    c, j = False, len(xs) - 1
    for i in range(len(xs)):
        if (ys[i] > y) != (ys[j] > y) and x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i]) + xs[i]:
            c = not c
        j = i
    return c


class SignalMap:
    """mu[rx][cell], var[rx][cell]: what a receiver hears at a cell, and how unsure that is; know[cell]: the evidence
    near it (1: a square right there)."""

    def __init__(self, cells: list[Cell], receivers: dict[str, tuple[float, float, int, float]],
                 evidence: Iterable[Evidence], floor_z: Sequence[float], height_m: float = 1.0,
                 storeys: Sequence[int] | None = None) -> None:
        """receivers: {source: (x, y, floor, height above that floor)}; floor_z: each floor's height; height_m: how
        high above the floor the things to be found are carried; storeys: each floor's place in the building, where two
        floors share one (a garden and the ground floor: no slab between them)."""
        storeys = list(range(len(floor_z))) if storeys is None else storeys
        self.cells = cells
        self.mu: dict[str, list[float]] = {}
        self.var: dict[str, list[float]] = {}
        sq = _squares(evidence)
        self.squares = len(sq)
        at = {(math.floor(x / CELL_M), math.floor(y / CELL_M), f): room for x, y, f, room in cells}
        in_room = [at.get((math.floor(e[0] / CELL_M), math.floor(e[1] / CELL_M), e[2]), "") for e in sq]
        near = _near(cells, sq, in_room)
        # Known is what was measured in the room itself: a reading beyond the wall says little of this side of it.
        self.know = [sum(k * min(1.0, (KNOWN_SD / sq[i][5]) ** 2) for k, i in nb if in_room[i] == cells[c][3])
                     for c, nb in enumerate(near)]
        for rx, (px, py, pf, pz) in receivers.items():
            heard = [i for i, e in enumerate(sq) if rx in e[4]]
            if len(heard) < RX_SQUARES:
                continue
            zr = floor_z[pf] + pz

            def feat(x: float, y: float, f: int, h: float, _p=(px, py, pf, zr)) -> tuple[float, float, float]:
                d = math.sqrt((x - _p[0]) ** 2 + (y - _p[1]) ** 2 + (floor_z[f] + h - _p[3]) ** 2)
                return 1.0, math.log10(max(NEAR_M, d)), float(abs(storeys[f] - storeys[_p[2]]))
            ft = {i: feat(*sq[i][:4]) for i in heard}
            noise = {i: sq[i][5] ** 2 / min(sq[i][4][rx][1], 4) for i in heard}
            th = _law([(ft[i], sq[i][4][rx][0], noise[i]) for i in heard])
            res = {i: sq[i][4][rx][0] - sum(a * b for a, b in zip(th, ft[i], strict=True)) for i in heard}
            mu, var = [0.0] * len(cells), [0.0] * len(cells)
            for c, (x, y, f, _room) in enumerate(cells):
                base = sum(a * b for a, b in zip(th, feat(x, y, f, height_m), strict=True))
                nb = [(k, i) for k, i in near[c] if i in res][:LOCAL]
                add, v = _solve(nb, sq, in_room, res, noise) if nb else (0.0, SPREAD_DB ** 2)
                mu[c], var[c] = base + add, v
            self.mu[rx], self.var[rx] = mu, var


def _squares(evidence: Iterable[Evidence]) -> list[tuple]:
    """The evidence, one entry a half-metre square and source: a minute in one spot is one look at it, not thirty.
    [(x, y, floor, height, {rx: (mean, readings)}, sd of one reading)]"""
    g: dict[tuple, list] = {}
    for x, y, f, h, q, sd, who in evidence:
        e = g.setdefault((round(x / CELL_M), round(y / CELL_M), f, who), [0.0, 0.0, 0, h, {}, sd])
        e[0] += x
        e[1] += y
        e[2] += 1
        for rx, v in q.items():
            a = e[4].setdefault(rx, [0.0, 0])
            a[0] += v
            a[1] += 1
    return [(e[0] / e[2], e[1] / e[2], k[2], e[3],
             {rx: (s / n, n) for rx, (s, n) in e[4].items() if n * 2 >= e[2] or n >= 3}, e[5]) for k, e in sorted(g.items())]


def _near(cells: list[Cell], sq: list[tuple], in_room: list[str]) -> list[list[tuple[float, int]]]:
    """Per cell the squares within REACH_M on its floor, the nearest first: [(how alike, square)]."""
    grid: dict[tuple, list[int]] = {}
    for i, e in enumerate(sq):
        grid.setdefault((int(e[0] // REACH_M), int(e[1] // REACH_M), e[2]), []).append(i)
    out = []
    for x, y, f, room in cells:
        gx, gy, nb = int(x // REACH_M), int(y // REACH_M), []
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for i in grid.get((gx + a, gy + b, f), ()):
                    d2 = (sq[i][0] - x) ** 2 + (sq[i][1] - y) ** 2
                    if d2 < REACH_M ** 2:
                        nb.append((math.exp(-d2 / (2 * ELL_M ** 2)) * (1.0 if in_room[i] == room else WALL), i))
        nb.sort(key=lambda t: (-t[0], t[1]))
        out.append(nb)
    return out


def _law(rows: list[tuple[tuple[float, float, float], float, float]]) -> list[float]:
    """The distance law that fits these (features, reading, noise) best, held to free space where they say little."""
    a = [[1 / LAW_SD[i] ** 2 if i == j else 0.0 for j in range(3)] for i in range(3)]
    b = [LAW[i] / LAW_SD[i] ** 2 for i in range(3)]
    for t, v, n2 in rows:
        w = 1.0 / (SPREAD_DB ** 2 + n2) / 6.0             # squares side by side say much the same
        for i in range(3):
            b[i] += w * t[i] * v
            for j in range(3):
                a[i][j] += w * t[i] * t[j]
    m = [a[i][:] + [b[i]] for i in range(3)]
    for i in range(3):
        p = max(range(i, 3), key=lambda k: abs(m[k][i]))
        m[i], m[p] = m[p], m[i]
        for k in range(i + 1, 3):
            f = m[k][i] / m[i][i]
            m[k] = [u - f * v for u, v in zip(m[k], m[i], strict=True)]
    x = [0.0] * 3
    for i in (2, 1, 0):
        x[i] = (m[i][3] - sum(m[i][j] * x[j] for j in range(i + 1, 3))) / m[i][i]
    return x


def _solve(nb: list[tuple[float, int]], sq: list[tuple], in_room: list[str], res: dict[int, float],
           noise: dict[int, float]) -> tuple[float, float]:
    """What the squares near a cell say beyond the law, and how unsure that is (a Gaussian process, by Cholesky)."""
    s2, n, low, z, u = SPREAD_DB ** 2, len(nb), [], [], []
    for a in range(n):
        ka, ia = nb[a]
        xa, ya, row = sq[ia][0], sq[ia][1], []
        for b in range(a):
            ib = nb[b][1]
            v = s2 * math.exp(-((xa - sq[ib][0]) ** 2 + (ya - sq[ib][1]) ** 2) / (2 * ELL_M ** 2))
            if in_room[ia] != in_room[ib]:
                v *= WALL
            lb = low[b]
            for q in range(b):
                v -= row[q] * lb[q]
            row.append(v / lb[b])
        row.append(math.sqrt(max(1e-6, s2 + noise[ia] + SQUARE_DB2 - sum(r * r for r in row))))
        low.append(row)
        z.append((res[ia] - sum(row[q] * z[q] for q in range(a))) / row[a])
        u.append((s2 * ka - sum(row[q] * u[q] for q in range(a))) / row[a])
    return sum(p * q for p, q in zip(u, z, strict=True)), max(0.5, s2 - sum(q * q for q in u))


class Path:
    """Where one device can be, reading by reading."""

    def __init__(self, m: SignalMap, strength_db: float = 0.0, strength_sd: float = STRENGTH_SD) -> None:
        self.m = m
        self.p: list[float] | None = None
        self.t = 0.0
        self.strength, self.strength_sd, self.seen = float(strength_db), float(strength_sd), 0
        self._nb: dict[tuple[int, int], list[tuple[int, float]]] = {}

    def step(self, t: float, q: dict[str, float], weight: float = 1.0) -> dict | None:
        """One reading at time t (seconds): where it is now, or None with fewer than two receivers of the map. weight:
        less than 1 for readings closer together than 10 s. {"x", "y", "floor", "room", "room_p", "floor_p", "know": the
        evidence behind it in the room it names}."""
        m = self.m
        got = [(float(v), m.mu[r], m.var[r]) for r, v in q.items() if r in m.mu]
        if len(got) < 2:
            return None
        n2, io, n = READ_DB ** 2, 1.0 / self.strength_sd ** 2, len(m.cells)
        carried = None
        if self.p is not None and 0 <= t - self.t <= LOST_S:
            step = MOVE_M * math.sqrt(max(0.5, min(60.0, t - self.t)) / 10.0)
            carried = [1e-7] * n
            for c, v in enumerate(self.p):
                if v >= TINY:
                    for j, w in self._around(c, step):
                        carried[j] += v * w
        # Only where it can have gone by now; every LOOK_AGAIN readings everywhere, so a path gone wrong is found out.
        here = range(n) if carried is None or self.seen % LOOK_AGAIN == 0 else [c for c, v in enumerate(carried) if v > 1e-6]
        like, offs = [0.0] * n, [self.strength] * n
        top = -math.inf
        for c in here:
            sw, sz = io, self.strength * io
            for v, mu, va in got:
                w = 1.0 / (va[c] + n2)
                sw += w
                sz += w * (v - mu[c])
            o = sz / sw
            s = -0.5 * (o - self.strength) ** 2 * io
            for v, mu, va in got:
                vv = va[c] + n2
                s -= 0.5 * (TAILS + 1) * math.log1p((v - mu[c] - o) ** 2 / vv / TAILS) + 0.5 * math.log(vv)
            like[c], offs[c] = s, o
            top = max(top, s)
        k, p = TEMPER * weight, [0.0] * n
        for c in here:
            p[c] = math.exp(max(-60.0, k * (like[c] - top))) * (1.0 if carried is None else carried[c])
        s = sum(p)
        self.p, self.t, self.seen = [v / s for v in p], t, self.seen + 1
        o = sum(a * b for a, b in zip(self.p, offs, strict=True))
        self.strength += max(0.02, 1.0 / (self.seen + 3)) * (o - self.strength)
        self.strength_sd = max(2.5, self.strength_sd * 0.97)
        return self.where()

    def _around(self, c: int, step: float) -> list[tuple[int, float]]:
        """The cells a device can reach from here in one step, and how likely each is."""
        q = max(1, round(step * 4))
        nb = self._nb.get((c, q))
        if nb is None:
            x, y, f, _room = self.m.cells[c]
            s2, raw = (q / 4.0) ** 2, []
            for j, (a, b, g, _r) in enumerate(self.m.cells):
                d2 = (a - x) ** 2 + (b - y) ** 2
                if g == f and d2 <= 9 * s2:
                    raw.append((j, math.exp(-d2 / (2 * s2))))
            tot = sum(w for _j, w in raw)
            nb = self._nb[(c, q)] = [(j, w / tot) for j, w in raw]
        return nb

    def where(self) -> dict | None:
        if self.p is None:
            return None
        floors: dict[int, float] = {}
        for v, cell in zip(self.p, self.m.cells, strict=True):
            floors[cell[2]] = floors.get(cell[2], 0.0) + v
        fl = max(floors, key=lambda f: floors[f])
        tot, x, y, know, rooms = floors[fl], 0.0, 0.0, {}, {}
        for c, (v, (a, b, f, room)) in enumerate(zip(self.p, self.m.cells, strict=True)):
            if f == fl and v > 1e-9:
                x += v * a
                y += v * b
                know[room] = know.get(room, 0.0) + v * self.m.know[c]
                rooms[room] = rooms.get(room, 0.0) + v
        room = max(rooms, key=lambda r: rooms[r])
        return {"x": x / tot, "y": y / tot, "floor": fl, "room": room, "room_p": rooms[room] / tot, "floor_p": tot,
                "know": know[room] / rooms[room]}
