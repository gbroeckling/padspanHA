# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Which floor, from all a house knows about it, weighed as that house's own test says (pure: no Home Assistant object,
no I/O, no clock).

Three things speak for a floor:

  loud   its two loudest receivers (presence_rules.loudest_two): all that is asked without this
  fit    how well the house's radio model explains every reading from the best spot on that floor: the receivers'
         places and heights as they are stored, the walls, the floors between, the device's own strength left free
  print  how near the nearest calibration point on that floor is, by the fingerprint match's own measure

None is best in every house: a floor with twice the receivers looks right to fit, and print is only as good as the
points. So they are added up with weights learnt on the house's own calibration spots (learn()), leaning on loud alone
until the spots say otherwise (START), and judge() asks the only question that matters: on spots the weights, the model
and the match had not seen, does the sum pick the floor right more often than the loudest two do? Only then is it used.

A spot is held out with everything near it and everything its own sender left in the same sitting (SITTING_S): points
taken minutes apart share readings, so one answered for the other and the match looked better than it is. Too few spots,
or spots on one floor only, judge nothing: the house keeps what it had. fabric_refresh.py asks again when the points, the
receivers or the walls change.
"""

from __future__ import annotations

import copy
import math
import statistics
from datetime import datetime
from typing import Any, Callable

from . import device_heights as dh
from . import floor_loss as fl_loss
from . import radio_model as rm
from .calibration_store import CalibrationStore, _contact_mask, is_beacon_auto_point, is_robot_point
from .heldout import HELDOUT_RADIUS_M, SpatialSite, _VisitsWithout, sample_spots
from .presence_rules import is_outdoor_floor, loud_indoors, loudest_two
from .room_walk import is_walk_point

HOLD_M = HELDOUT_RADIUS_M
SITTING_S = 1200.0                  # one sender's points this close in time are one sitting
MIN_RX = 3                          # the solver asks for three receivers
MAX_SPOTS = 150
SPOTS_MIN, FLOOR_MIN = 20, 5        # spots to judge by, and on each of at least two floors
BETTER = 0.05                       # clearly better: this share of the spots more on the right floor...
SIGMAS = 2.0                        # ...and the true floors likelier by this many standard errors
FLOOR_WORSE = 1                     # no floor may lose more spots than this
ROBOT_WORSE = 0.02                  # the robot's exact spots may not get worse by more than this share

LOUD_DB, FIT_DB, PRINT_DB = 6.0, 3.0, 3.0      # one step of each: loud's is the lead a floor change needs
START = (math.log(3.0), 0.0, 0.0)              # that lead is worth three to one, and nothing else counts
LEAN = 8.0                                     # spots' worth of START under the weights
SWEEPS = 12

CELL_M, CELLS_MAX = 1.0, 800
FIT_NONE, PRINT_NONE = 12.0, 25.0              # dB, where there is nothing to measure


def _when(p: dict) -> float | None:
    try:
        return datetime.fromisoformat(str(p.get("collected_at"))).timestamp()
    except ValueError:
        return None


def _cells(geometry: dict, floors: list[str]) -> dict[str, list[tuple[float, float]]]:
    """Spots to try on each floor: a grid over its drawn rooms, coarser in a big house."""
    from .model_store import room_from_geometry  # noqa: PLC0415
    boxes: list[tuple[str, dict, float, float, float, float]] = []
    for name, g in geometry.items():
        if not isinstance(g, dict) or g.get("floor_id") not in floors:
            continue
        if g.get("type") == "circle":
            cx, cy, r = (float(g.get(k) or 0.0) for k in ("cx_m", "cy_m", "r_m"))
            boxes.append((name, g, cx - r, cy - r, cx + r, cy + r))
        elif len(g.get("points_m") or ()) >= 3:
            xs, ys = [float(p[0]) for p in g["points_m"]], [float(p[1]) for p in g["points_m"]]
            boxes.append((name, g, min(xs), min(ys), max(xs), max(ys)))
    area = sum((x1 - x0) * (y1 - y0) for *_g, x0, y0, x1, y1 in boxes)
    step = max(CELL_M, math.sqrt(area / CELLS_MAX))
    out: dict[str, list[tuple[float, float]]] = {f: [] for f in floors}
    for name, g, x0, y0, x1, y1 in boxes:
        nx, ny = max(1, round((x1 - x0) / step)), max(1, round((y1 - y0) / step))
        spots = [(x0 + (i + 0.5) * (x1 - x0) / nx, y0 + (j + 0.5) * (y1 - y0) / ny) for i in range(nx) for j in range(ny)]
        out[g["floor_id"]] += [s for s in spots if room_from_geometry({name: g}, s[0], s[1], g["floor_id"])]
    return out


class House:
    """What depends only on the house, worked out once: each spot's expected readings, the points by floor."""

    def __init__(self, site: SpatialSite, geometry: dict, points: list[dict], excluded: frozenset[str],
                 fits: dict[str, tuple[float, float]]) -> None:
        from .presence_coordinator import _barrier_attenuation  # noqa: PLC0415
        self.site = site
        cells = _cells(geometry, sorted({str(g.get("floor_id")) for g in geometry.values()
                                         if isinstance(g, dict) and g.get("floor_id") and not is_outdoor_floor(g["floor_id"])}))
        self.floors = [f for f, c in cells.items() if c and f in site.floor_bases]
        self.col = {s: i for i, s in enumerate(sorted(site.positions))}
        # Per floor and spot: each receiver's log10 slant distance and what the walls and floors between take.
        self._geo: dict[str, list[tuple[list[float], list[float]]]] = {}
        for f in self.floors:
            rows = self._geo[f] = []
            for x, y in cells[f]:
                # The carry height over the floor; with positioning_heights over the room's own (device_heights.py).
                z0 = dh.device_z(site, site.floor_bases[f], f, x, y, None, None)
                logs, loss = [], []
                for s in self.col:
                    px, py, pf = site.positions[s]
                    dz = site.abs_z.get(s, z0) - z0
                    logs.append(math.log10(max(0.3, math.sqrt((x - px) ** 2 + (y - py) ** 2 + dz * dz))))
                    if pf == f:
                        loss.append(_barrier_attenuation(px, py, f, x, y, f, site.barriers) if site.barriers else 0.0)
                    else:
                        # SLAB_DB a floor; with positioning_floor_loss only the floors really crossed (floor_loss.py).
                        loss.append(fl_loss.between(site, (px, py, pf), site.abs_z.get(s), x, y, z0, f))
                rows.append((logs, loss))
        # A reading taken right at its receiver (calibration_store.contact) leaves that point's comparison on both
        # sides, as in the fingerprint match itself (knn_locate).
        held = _contact_mask(points, {s: a for s in site.positions if (a := site.at(s)) is not None})
        self.points: list[tuple[str, dict[str, float], frozenset[str]]] = [
            (str(p.get("floor_id") or ""), CalibrationStore._readings_to_map(p, excluded), held.get(id(p), frozenset()))
            for p in points]
        self.use_fits(fits)

    @property
    def usable(self) -> bool:
        """Two floors or more to choose between, and no receiver indoors on a floor with no room drawn."""
        return len(self.floors) >= 2 and all(p[2] in self.floors or is_outdoor_floor(p[2]) or not p[2]
                                             for p in self.site.positions.values())

    def use_fits(self, fits: dict[str, tuple[float, float]]) -> None:
        """The expected readings under a radio model ({receiver: (dBm at 1 m, n)}), and their squares."""
        num = [fits.get(s) or (self.site.ref, self.site.n_exp) for s in self.col]
        self._expect: dict[str, list[tuple[list[float], list[float]]]] = {}
        for f, rows in self._geo.items():
            out = self._expect[f] = []
            for logs, loss in rows:
                e = [a - 10.0 * n * lg - ls for (a, n), lg, ls in zip(num, logs, loss)]
                out.append((e, [v * v for v in e]))

    def misfits(self, readings: dict[str, float]) -> dict[str, float]:
        """Each floor's best spot: the weighted RMS of (heard - expected) there, the device's strength taken off."""
        w, wr = [0.0] * len(self.col), [0.0] * len(self.col)
        tw = twr = twrr = 0.0
        heard = 0
        for s, r in readings.items():
            i = self.col.get(s)
            if i is None:
                continue
            k = 1.0 if r > -85.0 else 0.5 if r > -92.0 else 0.25        # a faint reading says less
            w[i], wr[i] = k, k * r
            tw, twr, twrr, heard = tw + k, twr + k * r, twrr + k * r * r, heard + 1
        if heard < MIN_RX:
            return {}
        out, dot = {}, math.sumprod
        for f, rows in self._expect.items():
            best = math.inf
            for e, ee in rows:
                off = twr - dot(w, e)
                v = twrr - 2.0 * dot(wr, e) + dot(w, ee) - off * off / tw
                if v < best:
                    best = v
            out[f] = math.sqrt(max(0.0, best) / tw)
        return out

    def nearest(self, readings: dict[str, float], out: set[int] | frozenset[int] = frozenset()) -> dict[str, float]:
        """Each floor's nearest calibration point, in dB RMS by the fingerprint match's measure. out: left out."""
        best: dict[str, float] = {}
        for j, (f, fp, h) in enumerate(self.points):
            if j in out:
                continue
            d = CalibrationStore.match_distance({s: v for s, v in readings.items() if s not in h},
                                                {s: v for s, v in fp.items() if s not in h}) if h \
                else CalibrationStore.match_distance(readings, fp)
            if d is not None and d[0] < best.get(f, math.inf):
                best[f] = d[0]
        return {f: math.sqrt(v) for f, v in best.items()}

    def evidence(self, loud: dict[str, float], readings: dict[str, float],
                 out: set[int] | frozenset[int] = frozenset()) -> dict[str, tuple[float, float, float]]:
        """{floor: (loud, fit, print)} in their own steps, higher better. loud: every floor's loudest-two score."""
        fit, near = self.misfits(readings), self.nearest(readings, out)
        return {f: (loud[f] / LOUD_DB, -fit.get(f, FIT_NONE) / FIT_DB, -near.get(f, PRINT_NONE) / PRINT_DB)
                for f in self.floors if f in loud}

    def scores(self, loud: dict[str, float], readings: dict[str, float], weights: tuple[float, ...],
               out: set[int] | frozenset[int] = frozenset()) -> dict[str, float]:
        """Every floor's score in the same dB as loud: the leads a floor change asks for mean the same odds."""
        return {f: _add(weights, x) * LOUD_DB / START[0] for f, x in self.evidence(loud, readings, out).items()}


def _add(w: tuple[float, ...] | list[float], x: tuple[float, ...]) -> float:
    return w[0] * x[0] + w[1] * x[1] + w[2] * x[2]


def _pick(w: tuple[float, ...] | list[float], xs: dict[str, tuple]) -> str:
    return max(xs, key=lambda f: _add(w, xs[f]))


def _odds(w: tuple[float, ...], xs: dict[str, tuple], true: str) -> float:
    """The log of the share these weights give the true floor."""
    s = {f: _add(w, x) for f, x in xs.items()}
    top = max(s.values())
    return s[true] - top - math.log(sum(math.exp(v - top) for v in s.values()))


def learn(rows: list[tuple[dict[str, tuple], str]], start: tuple[float, ...] = START, sweeps: int = SWEEPS,
          only: int = 3) -> tuple[float, ...]:
    """The weights under which the true floors are likeliest (a conditional logit, each floor's spots counting the same
    together up to three times over, none below 0, leaning on START with LEAN spots). rows: [(evidence, true floor)];
    only: the first so many of the three."""
    n: dict[str, int] = {}
    for _x, t in rows:
        n[t] = n.get(t, 0) + 1
    of = {t: min(3.0, len(rows) / len(n) / c) for t, c in n.items()}
    w = list(start)
    for _ in range(sweeps):
        for i in range(only):
            g, h = LEAN * (START[i] - w[i]), LEAN
            for xs, t in rows:
                top = max(_add(w, x) for x in xs.values())
                p = [(math.exp(_add(w, x) - top), x[i]) for x in xs.values()]
                z = sum(a for a, _x in p)
                m = sum(a * x for a, x in p) / z
                g += of[t] * (xs[t][i] - m)
                h += of[t] * (sum(a * x * x for a, x in p) / z - m * m)
            w[i] = max(0.0, w[i] + g / h)
    return tuple(round(v, 4) for v in w)


class _Spots:
    """The house's points as held-out tests: each spot's evidence without what would answer for it."""

    def __init__(self, points: list[dict], site: SpatialSite, geometry: dict, kind: str, excluded: frozenset[str]) -> None:
        self.pts = rm.merged([p for p in points if isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float))],
                             copies_only=True)
        self.site = copy.copy(site)
        self.site.kind = kind
        self.excluded = excluded
        self.house = House(self.site, geometry, self.pts, excluded, {})
        self.at = [_when(p) for p in self.pts]
        visits = self.house.usable and kind in ("visits", "visits_robot")
        self._without = _VisitsWithout(self.pts, self.site, excluded) if visits else None
        self._lines = self.site.fit_terms(self.pts, excluded) if kind == "lines" else None

    def placed(self, fp: dict[str, float]) -> dict[str, float]:
        return {s: v for s, v in fp.items() if s in self.site.positions and s not in self.excluded}

    def left(self, floor: str, x: float, y: float, sender: str, when: list[float], auto: bool) -> set[int]:
        """The points held out with a spot: all near it, all its sender left in the same sitting, and for a pinned
        beacon's own point all of that beacon's."""
        out = set()
        for j, p in enumerate(self.pts):
            if p.get("floor_id") == floor and math.hypot(p["x_m"] - x, p["y_m"] - y) <= HOLD_M:
                out.add(j)
            elif sender and str(p.get("device_id") or "") == sender:
                t = self.at[j]
                if (auto and is_beacon_auto_point(p.get("label"))) or (t is not None and any(abs(t - w) <= SITTING_S for w in when)):
                    out.add(j)
        return out

    def fit_without(self, left: set[int]) -> None:
        """The radio model in use, worked out without these points."""
        self.house.use_fits(self._without.fits(left) if self._without else
                            self.site.fits_without(self._lines, left) if self._lines is not None else {})

    def loud(self, rx: dict[str, float]) -> dict[str, float]:
        return loud_indoors(loudest_two((self.site.positions[s][2], r) for s, r in rx.items()), self.house.floors)


def held_out(points: list[dict], site: SpatialSite, geometry: dict, weights: tuple[float, ...], *, kind: str,
             excluded: frozenset[str] = frozenset()) -> Callable[[dict], dict[str, float] | None]:
    """For the daily score (location_truth.py): every floor's score for one of the owner's spots (a radio_model.visits
    visit of these points), as live positions would have it, without the points that would answer for it."""
    spots = _Spots(points, site, geometry, kind, excluded)
    when = {str(p.get("id")): _when(p) for p in points}

    def scores(visit: dict) -> dict[str, float] | None:
        if not spots.house.usable:
            return None
        rx = spots.placed(visit["rx"])
        left = spots.left(visit["floor_id"], visit["x_m"], visit["y_m"], "" if visit["sender"] == "?" else visit["sender"],
                          [w for w in map(when.get, visit["ids"]) if w is not None], visit["auto"])
        spots.fit_without(left)
        return spots.house.scores(spots.loud(rx), rx, weights, left)
    return scores


def judge(points: list[dict], site: SpatialSite, geometry: dict, *, kind: str, readings: list[dict] | None = None,
          excluded: frozenset[str] = frozenset()) -> dict[str, Any]:
    """{"use", "why", "weights", "spots", "today", "house" (floors picked right by the loudest two and by the sum, each
    spot with weights learnt without it), "by": {floor: [spots, today, house]},
    "robot": [spots, today, house]}. kind: the radio model in use (fabric_judge.KINDS). readings: the robot's exact
    spots that are not calibration points, only tested on."""
    out: dict[str, Any] = {"use": False, "why": "too_few", "weights": list(START), "spots": 0, "today": 0, "house": 0, "by": {}, "robot": [0, 0, 0]}
    spots = _Spots(points, site, geometry, kind, excluded)
    pts, house = spots.pts, spots.house
    if not house.usable:
        return out
    heard = [spots.placed(fp) for _f, fp, _h in house.points]
    tests = sample_spots(pts, [i for i, p in enumerate(pts) if p.get("floor_id") in house.floors and len(heard[i]) >= MIN_RX
                               and not is_walk_point(p) and not is_robot_point(p.get("label"))], MAX_SPOTS)
    count: dict[str, int] = {}
    for i in tests:
        count[pts[i]["floor_id"]] = count.get(pts[i]["floor_id"], 0) + 1
    out["spots"] = len(tests)
    if len(tests) < SPOTS_MIN or sum(1 for c in count.values() if c >= FLOOR_MIN) < 2:
        return out

    left_out: dict[int, set[int]] = {}
    rows: list[tuple[dict[str, tuple], str]] = []
    for i in tests:
        t = pts[i]
        left = left_out[i] = {i} | spots.left(t["floor_id"], t["x_m"], t["y_m"], str(t.get("device_id") or ""),
                                              [] if spots.at[i] is None else [spots.at[i]], is_beacon_auto_point(t.get("label")))
        spots.fit_without(left)
        rows.append((house.evidence(spots.loud(heard[i]), heard[i], left), t["floor_id"]))

    weights, alone = learn(rows), learn(rows, only=1)
    gain: list[float] = []
    for i, (xs, true) in zip(tests, rows):
        others = [r for j, r in zip(tests, rows) if j not in left_out[i]]
        mine = learn(others, weights, 4)
        gain.append(_odds(mine, xs, true) - _odds(learn(others, alone, 4, only=1), xs, true))
        a, b = _pick(START, xs) == true, _pick(mine, xs) == true
        row = out["by"].setdefault(true, [0, 0, 0])
        row[0], row[1], row[2] = row[0] + 1, row[1] + a, row[2] + b
    out.update(weights=list(weights), today=sum(r[1] for r in out["by"].values()), house=sum(r[2] for r in out["by"].values()))

    robot = [v for v in rm.visits([p for p in pts if is_robot_point(p.get("label"))] + list(readings or ()), excluded)
             if v["robot"] and v["floor_id"] in house.floors and len(spots.placed(v["rx"])) >= MIN_RX]
    if robot:
        spots.fit_without(set())
        for v in robot[:: max(1, len(robot) // MAX_SPOTS)]:
            near = {j for j, p in enumerate(pts) if p.get("floor_id") == v["floor_id"] and is_robot_point(p.get("label"))
                    and math.hypot(p["x_m"] - v["x_m"], p["y_m"] - v["y_m"]) <= HOLD_M}
            rx = spots.placed(v["rx"])
            xs = house.evidence(spots.loud(rx), rx, near)
            out["robot"] = [out["robot"][0] + 1, out["robot"][1] + (_pick(START, xs) == v["floor_id"]),
                            out["robot"][2] + (_pick(weights, xs) == v["floor_id"])]
    n, a, b = out["robot"]
    better = (out["house"] - out["today"] >= BETTER * len(rows)
              and statistics.mean(gain) >= SIGMAS * statistics.stdev(gain) / math.sqrt(len(gain))
              and all(r[2] >= r[1] - FLOOR_WORSE for r in out["by"].values()) and b >= a - ROBOT_WORSE * n)
    out.update(use=better, why="better" if better else "kept")
    return out
