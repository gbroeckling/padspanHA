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

Measured on one house's 12 recorded robot cleans (2,409 moving readings, each judged by a map that never saw its clean, all
three floors open): typical error 2.6 m as shown then, 0.89 m here; the right room 50 %, 89 %. A clean of 81 minutes with
every packet, its last 50 minutes judged by constants fixed before them, each allowed its own delay (14 s, 8 s): 2.24 m,
0.67 m. A map from one good minute in each
room, with no robot: 1.8 m and 82 %. Varying the constants below by a third moves those numbers by about 0.03 m, and
carrying a device's speed forward added nothing.

Plain Python on purpose: PadSpan needs no numpy. A map of 2,400 cells and 17 receivers is seconds of work, done in the
executor after a clean or a new calibration point; a step of a path is a few hundredths of a second."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from .receiver_contact import contact

CELL_M = 0.5
REACH_M = 4.0                # evidence this near a cell speaks for it
ELL_M = 1.4                  # how fast what a receiver hears stops being alike, beyond the distance law
WALL = 0.75                  # how alike two places in different rooms are, beside two as near in one: a wall lies between
SPREAD_DB = 5.0              # how far a place lies from the law, typically
SQUARE_DB2 = 4.0             # what two looks at one half-metre square differ by, beyond a reading's own noise
NEAR_MAX = 200               # squares kept per cell, the nearest first
LOCAL = 24                   # the nearest squares a cell is worked out from
LAW = (-59.0, -25.0, -9.0)   # dBm at 1 m, dB per tenfold distance, dB a floor: where the evidence says nothing else
LAW_SD = (7.0, 6.0, 3.0)
NEAR_M = 0.5
KNOWN_SD = 4.0               # evidence as good as a drive's counts in full for `know`, an old point's a quarter
RX_SQUARES = 3               # a receiver heard at fewer squares than this is left to the others

READ_DB = 3.0                # the noise of one reading (a few seconds of packets), in Path, for a receiver nothing is known of
READ_MIN, READ_MAX = 2.0, 6.0
PAIR_M = 0.75                # two cleans' squares this near in one room: what a receiver differs by there is its own noise
PAIRS = 30                   # from so many of them on
TAILS = 4.0                  # Student t: one receiver far off never decides
TEMPER = 1.0                 # readings of neighbouring seconds repeat each other
MOVE_M = 0.9                 # how far a device goes in 10 s, as a standard deviation
ANYWHERE = 0.01              # of what is believed, spread over the whole house at every step: a path gone wrong finds back
LOST_S = 900.0               # no reading this long: it can be anywhere again
STRENGTH_SD = 6.0            # how much stronger or weaker than the map's own senders a device may be
TINY = 1e-5

Evidence = tuple[float, float, int, float, dict, float, str]      # x, y, floor, height above it, {rx: dBm}, sd, who took it
Cell = tuple[float, float, int, str]                              # x, y, floor, room


def cells_of(rooms: Iterable[tuple[str, int, Sequence[Sequence[float]]]]) -> list[Cell]:
    """The half-metre cells inside each room (name, floor, its outline in metres)."""
    out: list[Cell] = []
    small: dict[tuple[int, int, int], str] = {}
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
        if len(out) == n0:                      # a room smaller than a cell has the cell its middle is in
            small[(math.floor(sum(xs) / len(xs) / CELL_M), math.floor(sum(ys) / len(ys) / CELL_M), floor)] = name
    out = [c for c in out if _ix(c) not in small]
    return out + [((i + 0.5) * CELL_M, (j + 0.5) * CELL_M, f, name) for (i, j, f), name in sorted(small.items())]


def _ix(c: Cell) -> tuple[int, int, int]:
    return math.floor(c[0] / CELL_M), math.floor(c[1] / CELL_M), c[2]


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
        self.storeys = list(storeys)
        self.cells = cells
        self.ix = {_ix(c): n for n, c in enumerate(cells)}
        # One cell in four, a metre apart: enough to see where in the house a reading could be from at all.
        self.coarse = [n for n, c in enumerate(cells) if _ix(c)[0] % 2 == 0 and _ix(c)[1] % 2 == 0 or len(cells) < 400]
        self.mu: dict[str, list[float]] = {}
        self.noise: dict[str, float] = {}       # how steady each receiver is from one day to another, dB
        self.var: dict[str, list[float]] = {}
        sq = _squares(evidence)
        self.squares = len(sq)
        in_room = [cells[n][3] if (n := self.ix.get(_ix((e[0], e[1], e[2], "")))) is not None else "" for e in sq]
        near = _near(cells, sq, in_room)
        # Known is what was measured in the room itself: a reading beyond the wall says little of this side of it.
        self.know = [sum(k * min(1.0, (KNOWN_SD / sq[i][5]) ** 2) for k, i in nb if in_room[i] == cells[c][3])
                     for c, nb in enumerate(near)]
        pairs = _pairs(sq, in_room)
        for rx, (px, py, pf, pz) in receivers.items():
            # A robovac's square right at the receiver (its tag carried past it, within CONTACT_M in 3D) is contact, not
            # distance: it would make the receiver read far louder everywhere near it (receiver_contact.contact, the one
            # rule; the tag's height is known, a receiver with none is put at 2 m and never is). The owner's and a pinned
            # beacon's points were ruled on already, by their own height or none (signal_evidence.from_points): a point
            # with none is carried at CARRY_HEIGHT_M here, which is not a height it said.
            heard = [i for i, e in enumerate(sq) if rx in e[4]
                     and (str(e[6]).startswith(("own:", "pinned:"))
                          or not contact({"x_m": e[0], "y_m": e[1], "floor_id": e[2], "h": e[3]}, rx, (px, py, pf, pz)))]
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
            ok = set(heard)
            d = [sq[i][4][rx][0] - sq[j][4][rx][0] for i, j in pairs if i in ok and j in ok]
            if len(d) >= PAIRS:
                self.noise[rx] = min(READ_MAX, max(READ_MIN, math.sqrt(sum(x * x for x in d) / len(d) / 2)))

    def unmeasured_stacked(self, measured: float, most: float) -> dict[str, list[tuple[int, str]]]:
        """Per room the map has measured (know >= measured somewhere in it), the rooms right above it and right below
        it that it has not, where `most` of the room or more lies under or over them: {room: [(floor, room)]}. Right
        above a cell is what is drawn over it on the nearest storey up that has anything there, right below the same
        downwards: a hall two storeys high has the loft over it, not the roof. A cell counts once a side, however many
        floors share that storey (a garden and the ground floor), and only where what lies there was not measured. At
        most one room a side, the one over or under the most of it; the side that covers more of the room first. Its
        cells are the house's own rooms, drawn in metres: what lies over a room is what the rooms above cover of it,
        cell for cell (cells_of puts every floor on one grid).

        Evidence on one side only says nothing of the other: a device in one of those rooms reads as one in this room,
        and the map, which can only name a place it measured, names this one."""
        rooms: dict[tuple[int, str], list[int]] = {}
        for n, c in enumerate(self.cells):
            rooms.setdefault((c[2], c[3]), []).append(n)
        st = self.storeys
        on: dict[int, list[int]] = {}                   # storey: its floors
        for g, s in enumerate(st):
            on.setdefault(s, []).append(g)
        out: dict[str, list[tuple[int, str]]] = {}
        for (f, name), ns in sorted(rooms.items()):
            if max(self.know[n] for n in ns) < measured:
                continue
            sides = []
            for side in (sorted(s for s in on if s > st[f]), sorted((s for s in on if s < st[f]), reverse=True)):
                covered = 0
                by: dict[tuple[int, str], int] = {}     # each room there: the cells of this one it lies over (under)
                for n in ns:
                    i, j, _f = _ix(self.cells[n])
                    for s in side:                      # the nearest storey with something drawn over (under) it
                        there = [k for g in on[s] if (k := self.ix.get((i, j, g))) is not None]
                        if there:
                            blind = {(self.cells[k][2], self.cells[k][3]) for k in there if self.know[k] < measured}
                            covered += bool(blind)
                            for r in blind:
                                by[r] = by.get(r, 0) + 1
                            break
                if covered and covered >= most * len(ns):
                    sides.append((-covered, max(sorted(by), key=lambda r, b=by: b[r])))
            if sides:
                out[name] = [r for _n, r in sorted(sides)]
        return out


def _squares(evidence: Iterable[Evidence]) -> list[tuple]:
    """The evidence, one entry a half-metre square and source: a minute in one spot is one look at it, not thirty.
    [(x, y, floor, height, {rx: (mean, readings)}, sd of one reading, who)]"""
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
             {rx: (s / n, n) for rx, (s, n) in e[4].items() if n * 2 >= e[2] or n >= 3}, e[5], k[3]) for k, e in sorted(g.items())]


def _pairs(sq: list[tuple], in_room: list[str]) -> list[tuple[int, int]]:
    """Squares of two different sources within PAIR_M of each other in one room."""
    grid: dict[tuple, list[int]] = {}
    for i, e in enumerate(sq):
        grid.setdefault((int(e[0] // PAIR_M), int(e[1] // PAIR_M), e[2]), []).append(i)
    out = []
    for i, e in enumerate(sq):
        gx, gy = int(e[0] // PAIR_M), int(e[1] // PAIR_M)
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                out += [(i, j) for j in grid.get((gx + a, gy + b, e[2]), ()) if j > i and sq[j][6] != e[6]
                        and in_room[i] == in_room[j] and math.hypot(e[0] - sq[j][0], e[1] - sq[j][1]) <= PAIR_M]
    return out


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
        out.append(nb[:NEAR_MAX])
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
        # How much stronger or weaker than the map's own senders it is. Its doubt never narrows: a phone goes into a
        # pocket (12 dB) and out of it.
        self.strength, self.strength_sd, self.seen = float(strength_db), float(strength_sd), 0

    def onto(self, m: SignalMap) -> bool:
        """The same path over a newer map, where its cells are the same ones; False: start afresh."""
        if m.cells != self.m.cells:
            return False
        self.m = m
        return True

    def step(self, t: float, q: dict[str, float], weight: float = 1.0) -> dict | None:
        """One reading at time t (seconds): where it is now, or None with fewer than two receivers of the map. weight:
        less than 1 for readings closer together than 10 s. {"x", "y", "floor", "room", "room_p", "floor_p", "know": the
        evidence behind it in the room it names, "alone": what this reading by itself gives that floor}.

        floor_p alone must not be trusted: the map's own error is the same at every reading, and taken as new evidence
        each time it talks itself into a floor. "alone" cannot be talked into anything."""
        m = self.m
        got = [(float(v), m.mu[r], m.var[r], m.noise.get(r, READ_DB) ** 2) for r, v in q.items() if r in m.mu]
        if len(got) < 2:
            return None
        n, io = len(m.cells), 1.0 / self.strength_sd ** 2
        carried = None
        if self.p is not None and 0 <= t - self.t <= LOST_S:
            carried = self._carried(MOVE_M * math.sqrt(max(0.5, min(60.0, t - self.t)) / 10.0))
        here = range(n) if carried is None else sorted({c for c, v in enumerate(carried) if v > 1e-5} | set(m.coarse))
        like, offs, top = {}, {}, -math.inf
        for c in here:
            sw, sz = io, self.strength * io
            for v, mu, va, n2 in got:
                w = 1.0 / (va[c] + n2)
                sw += w
                sz += w * (v - mu[c])
            o = sz / sw
            s = -0.5 * (o - self.strength) ** 2 * io
            for v, mu, va, n2 in got:
                vv = va[c] + n2
                s -= 0.5 * (TAILS + 1) * math.log1p((v - mu[c] - o) ** 2 / vv / TAILS) + 0.5 * math.log(vv)
            like[c], offs[c] = s, o
            top = max(top, s)
        k, p, anywhere = TEMPER * weight, [0.0] * n, ANYWHERE / n
        for c in here:
            p[c] = math.exp(max(-60.0, k * (like[c] - top))) * (1.0 if carried is None else carried[c] * (1 - ANYWHERE) + anywhere)
        s = sum(p)
        self.p, self.t, self.seen = [v / s for v in p], t, self.seen + 1
        o = sum(self.p[c] * offs[c] for c in here)
        self.strength += max(0.02, 1.0 / (self.seen + 3)) * (o - self.strength)
        w = self.where()
        floors: dict[int, float] = {}
        for c in m.coarse:
            f = m.cells[c][2]
            floors[f] = floors.get(f, 0.0) + math.exp(max(-60.0, TEMPER * (like[c] - top)))
        w["alone"] = floors.get(w["floor"], 0.0) / (sum(floors.values()) or 1.0)
        return w

    def _carried(self, step: float) -> list[float]:
        """What was believed, moved on by how far a device goes in this time, on its own floor."""
        m, out, r = self.m, [0.0] * len(self.m.cells), int(3 * step / CELL_M) + 1
        ring = [(i, j, math.exp(-(i * i + j * j) * CELL_M ** 2 / (2 * step * step))) for i in range(-r, r + 1) for j in range(-r, r + 1)]
        ring = [a for a in ring if a[2] > 0.011]
        ix = m.ix
        for c, v in enumerate(self.p or ()):
            if v < TINY:
                continue
            i, j, f = _ix(m.cells[c])
            to = [(k, w) for a, b, w in ring if (k := ix.get((i + a, j + b, f))) is not None]
            tot = v / sum(w for _k, w in to)
            for k, w in to:
                out[k] += w * tot
        return out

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
