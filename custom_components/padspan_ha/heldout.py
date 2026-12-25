# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Held-out accuracy: how well each method does on spots it has not seen.

The Calibration score (CalibrationStore.loo_accuracy) leaves ONE point out
and keeps every other one, including the near-copies a pinned beacon records
at the same spot (up to 50 per beacon). A near-copy answers for the point
left out, so the score reads close to perfect on walked spots and says
nothing about the rest of the house. Published work shows the size of that
gap: k-NN 0.0 m median on a row split, 9.4 m with whole positions held out.

Here every calibration point within HELDOUT_RADIUS_M of the test spot (same
floor) is held out with it, and so is the rest of a beacon's own [auto]
points. Both methods are scored on the same spots:

  knn      CalibrationStore.knn_locate itself, run over the held-in points,
           so the number measures the estimator actually deployed.
  spatial  the path-loss solve (IDW centroid, WLS refinement, the same
           undetermined-fix gate), with each receiver's path-loss fit redone
           from the held-in points only. The floor is taken as known.

A spot either method could not place counts against its rooms-right share,
and in the median the two are compared by (median_all_m, better_method): there
it is the furthest off of all. The median shown (median_error_m) is over the
spots it did place. Until 2026-12-22 the verdict compared that one, so a method
that placed fewer spots could look better: on the owner's 96 spots (2026-12-16)
the spatial solve placed 65, 5.3 m off over those against k-NN's 6.5 m over all
96, and was called better; over all 96 it was 10.7 m. Nothing here writes
anything: calibration points and models are read, never changed.

What a spot counts for (2026-11-23, after a house read 4 % rooms right where
32 of 49 room spots could not be right):
  - its true room is the room drawn where it stands, the same lookup the
    guess uses, and only without a drawn room its label (a spot labelled
    one room but standing in another counts as where it stands; how many do
    is reported as label_disagrees, so the data can be put right);
  - a room with no point left once the spot is held out can't be tested:
    the spot is not a room spot, its room goes in untestable_rooms (its
    position error still counts);
  - a spot heard by fewer than MIN_LIVE_SCANNERS receivers is not tested,
    as live tracking never asks k-NN with fewer;
  - past MAX_TEST_SPOTS, each floor and room gets places in proportion to
    its spots (at least one each), so the score means the same at any size.
"""

from __future__ import annotations

import heapq
import math
import operator
import random
from typing import Any, Callable

from .calibration_store import CONTACT_M, _contact_mask, contact, is_robot_point
from .room_walk import is_walk_point
from .quiet_errors import note as _quiet_error

HELDOUT_RADIUS_M = 1.5
# Spots tested per run, at most. Each spot is a k-NN pass over every point,
# so the cost is spots x points; past this a fixed sample is drawn, spread
# over every floor and room (the same sample each run for the same points).
MAX_TEST_SPOTS = 400
# presence_coordinator._KNN_MIN_LIVE_SCANNERS: live tracking never asks k-NN
# with fewer receivers, so a spot heard by fewer is not a test of it.
MIN_LIVE_SCANNERS = 2
_SAMPLE_SEED = 165
# k-NN candidates kept per spot before knn_locate itself picks the k: a few
# spare so a rounding difference in the quick distance cannot drop one.
_KNN_SPARE = 4
# A method must beat the other by this much to be called better; inside the
# band the answer is "tie" and whoever is in use stays in use (hysteresis).
BETTER_ROOM_PP = 5
BETTER_MEDIAN_M = 0.5
# Fewer room-labelled test spots than this and no verdict is given.
MIN_VERDICT_SPOTS = 10


def _is_auto(p: dict[str, Any]) -> bool:
    """A pinned beacon's [auto] point: copies of one spot. A robot run's points
    are each a spot of their own, so each is a test spot (2026-11-24)."""
    from .calibration_store import is_beacon_auto_point  # noqa: PLC0415
    return is_beacon_auto_point(p.get("label"))


def _is_robot(p: dict[str, Any]) -> bool:
    from .calibration_store import is_robot_point  # noqa: PLC0415
    return is_robot_point(p.get("label"))


def held_in(points: list[dict[str, Any]], i: int,
            radius_m: float = HELDOUT_RADIUS_M) -> list[dict[str, Any]]:
    """The points left to answer for points[i]: none within radius_m of it
    on its floor, and none of its own beacon's [auto] points."""
    t = points[i]
    tx, ty = float(t["x_m"]), float(t["y_m"])
    tf = str(t.get("floor_id") or "")
    t_dev = str(t.get("device_id") or "") if _is_auto(t) else ""
    out = []
    for j, p in enumerate(points):
        if j == i:
            continue
        if t_dev and _is_auto(p) and str(p.get("device_id") or "") == t_dev:
            continue
        if (str(p.get("floor_id") or "") == tf
                and math.hypot(float(p["x_m"]) - tx, float(p["y_m"]) - ty) <= radius_m):
            continue
        out.append(p)
    return out


class _HeldIn:
    """Just enough of a CalibrationStore for knn_locate to run over a subset."""

    def __init__(self, points: list[dict[str, Any]], excluded: frozenset[str], ats: dict[str, tuple] | None = None) -> None:
        from .calibration_store import CalibrationStore  # noqa: PLC0415
        self.data = {"points": points}
        self._excluded = excluded
        self._ats = ats or {}
        self._readings_to_map = CalibrationStore._readings_to_map

    def excluded_sources(self) -> frozenset[str]:
        return self._excluded

    def _contact_kept(self, pts: list[dict[str, Any]]) -> dict[int, frozenset[str]]:
        return _contact_mask(pts, self._ats)

    def match_points(self) -> list[dict[str, Any]]:
        return self.data["points"]          # stays already (evaluate)


def _summary(errors: list[float], right: int, labelled: int, tested: int) -> dict[str, Any]:
    errors = sorted(errors)
    return {
        "spots": tested,
        "placed": len(errors),
        "room_spots": labelled,
        "rooms_right_pc": int(round(100.0 * right / labelled)) if labelled else None,
        "median_error_m": round(errors[len(errors) // 2], 2) if errors else None,
        # Over every spot tested, one not placed the furthest off of all: None where half or more were not placed.
        "median_all_m": round(errors[tested // 2], 2) if tested // 2 < len(errors) else None,
    }


def model_kind(cal: Any) -> str:
    """The kind of radio model positions use now (fabric_judge.KINDS): the house's test's choice, else the lines."""
    chosen = cal._radio_fits() if hasattr(cal, "_radio_fits") else None
    return "lines" if chosen is None else str(cal.data["radio"]["kind"])


class SpatialSite:
    """What the path-loss solve needs, captured once per run."""

    def __init__(self, *, positions: dict[str, tuple[float, float, str]],
                 fit_sources: set[str] | frozenset[str],
                 ref: float, n_exp: float,
                 stack_idx: dict[str, int] | None = None,
                 abs_z: dict[str, float] | None = None,
                 floor_bases: dict[str, float] | None = None,
                 dev_h: float = 1.0,
                 barriers: list[dict] | None = None,
                 max_range_m: float = 30.0,
                 kind: str = "lines",
                 slabs: Any = None,
                 shape_heights: Any = None,
                 heights: dict[str, float | None] | None = None) -> None:
        # The kind of radio model in use (fabric_judge.KINDS): the spatial score is of what positions really use.
        self.kind = kind
        # positioning_floor_loss: the floors' holes and this house's value (floor_loss.Slabs); None: SLAB_DB a floor.
        self.slabs = slabs
        # positioning_heights: rooms' raises and devices' classes (device_heights.Heights; abs_z then has each
        # receiver's room raise in it); None: the floor's base and the carry height.
        self.shape_heights = shape_heights
        # Each receiver's height above its floor as placed (None: not set; abs_z has the usual one there): what
        # contact() compares a point's own height with. None given: read back from abs_z.
        self.heights = heights
        self.positions = positions
        self.fit_sources = set(fit_sources)
        self.ref = ref
        self.n_exp = n_exp
        self.stack_idx = stack_idx or {}
        self.abs_z = abs_z or {}
        self.floor_bases = floor_bases or {}
        self.dev_h = dev_h
        self.barriers = barriers or []
        self.max_range_m = max_range_m

    def at(self, src: str) -> tuple[float, float, str, float | None] | None:
        """A receiver as contact() reads it (calibration_store.receiver_at): its place here, a moved one's too."""
        pos = self.positions.get(src)
        if not pos:
            return None
        if self.heights is not None:
            h = self.heights.get(src)
        else:
            z, base = self.abs_z.get(src), self.floor_bases.get(pos[2])
            h = z - base if z is not None and base is not None else None
        return float(pos[0]), float(pos[1]), str(pos[2] or ""), h

    def fit_terms(self, points: list[dict[str, Any]], excluded: frozenset[str]):
        """Per receiver, each point's (log10 slant distance, rssi) — the terms
        CalibrationStore.fit_path_loss regresses — keyed by point index, with
        their sums over every point (n, sx, sy, sxx, sxy)."""
        use = {src for src in self.fit_sources
               if self.positions.get(src) and src not in excluded}
        terms: dict[str, dict[int, tuple[float, float]]] = {src: {} for src in use}
        ats = {src: self.at(src) for src in use}
        dz_sq: dict[tuple[str, str, float], float] = {}   # (receiver, floor, tag height) height term
        log10 = math.log10
        for j, p in enumerate(points):
            if is_walk_point(p):    # at the room's middle, not where it was heard
                continue
            fl = str(p.get("floor_id") or "")
            px, py = float(p["x_m"]), float(p["y_m"])
            # The point's own tag height and weight, as CalibrationStore.fit_path_loss reads them (a weight only
            # for a robot's point; every other point counts 1, as before).
            h = float(p["device_height_m"]) if isinstance(p.get("device_height_m"), (int, float)) else self.dev_h
            if self.shape_heights is not None:    # positioning_heights: its room's raise, and its class where it has no own
                h = self.shape_heights.device_z(0.0, fl, px, py, p.get("device_id"),
                                                h if isinstance(p.get("device_height_m"), (int, float)) else None)
            # A stay merged from its copies (radio_model.merged) is as many rows of that fit as there were copies.
            c = len(p.get("ids") or (0,))
            w = float(p.get("weight") or 1.0) if is_robot_point(p.get("label")) else float(c)
            for r in p.get("scanner_readings", []):
                src = r.get("source")
                if src not in use or contact(p, src, ats[src]):
                    continue        # held right at the receiver: contact, not distance
                pos = self.positions[src]
                dz = dz_sq.get((src, fl, h))
                if dz is None:
                    sz = self.abs_z.get(src)
                    base = self.floor_bases.get(fl)
                    dz = (sz - (base + h)) ** 2                         if sz is not None and base is not None else 0.0
                    dz_sq[(src, fl, h)] = dz
                d_sq = (px - pos[0]) ** 2 + (py - pos[1]) ** 2 + dz
                if d_sq < CONTACT_M ** 2:     # no distance a fit can read (another floor, no elevation known)
                    continue
                terms[src][j] = (0.5 * log10(d_sq), float(r["mean_rssi"]), w, c)
        out = {}
        for src, per in terms.items():
            # (rows, weight sum, Σwx, Σwy, Σwxx, Σwxy); every weight 1: the plain sums.
            sums = [0, 0.0, 0.0, 0.0, 0.0, 0.0]
            for lx, ry, w, c in per.values():
                sums[0] += c
                sums[1] += w
                sums[2] += w * lx
                sums[3] += w * ry
                sums[4] += w * lx * lx
                sums[5] += w * lx * ry
            out[src] = (per, sums)
        return out

    @staticmethod
    def fits_without(terms, out_idx: set[int]) -> dict[str, tuple[float, float]]:
        """Path-loss fits from the held-in points, with the same sanity gate
        CalibrationStore.path_loss_by_source applies before the solve uses one.
        The held-out points' terms come off the precomputed sums, so a spot
        costs its held-out points, not every point."""
        fits: dict[str, tuple[float, float]] = {}
        for src, (per, sums) in terms.items():
            rows, n, sx, sy, sxx, sxy = sums
            for j in out_idx:
                v = per.get(j)
                if v is not None:
                    rows -= v[3]
                    n -= v[2]
                    sx -= v[2] * v[0]
                    sy -= v[2] * v[1]
                    sxx -= v[2] * v[0] * v[0]
                    sxy -= v[2] * v[0] * v[1]
            if rows < 5 or n <= 1e-9:
                continue
            den = n * sxx - sx ** 2
            if abs(den) < 1e-10:
                continue
            b = (n * sxy - sx * sy) / den
            a = round((sy - b * sx) / n, 1)
            n_exp = round(max(0.5, min(8.0, -b / 10.0)), 3)
            if -90.0 <= a <= -30.0 and 1.5 <= n_exp <= 4.5:
                fits[src] = (a, n_exp)
        return fits

    def locate(self, readings: dict[str, float], floor_id: str,
               fits: dict[str, tuple[float, float]], h: float | None = None,
               key: str | None = None) -> tuple[float, float] | None:
        """One-shot path-loss fix, the coordinator's Path A without smoothing. h: the device's own height (a
        calibration point's), key: whose it is (its height class); both read only with positioning_heights."""
        from .presence_coordinator import (  # noqa: PLC0415
            _POSITION_MAX_SIGMA_M, _barrier_attenuation, _position_sigma_m,
            _range_weight, _slant_to_horizontal, _wls_refine,
        )
        from . import device_heights as dh  # noqa: PLC0415
        from . import floor_loss as fl_loss  # noqa: PLC0415
        dev_idx = self.stack_idx.get(floor_id)
        base = self.floor_bases.get(floor_id, 0.0)

        def entries(at: tuple[float, float] | None):
            """Every receiver's (source, x, y, reading with the floors' loss put back, height over the device), and
            those on the device's floor. at: the device's place where known (the floors' holes and its room's raise
            there, with positioning_floor_loss and positioning_heights), else None."""
            x, y = at if at else (None, None)
            dev_z = dh.device_z(self, base, floor_id, x, y, key, h if self.shape_heights is not None else None)
            every: list[tuple[str, float, float, float, float]] = []
            on_floor: list[tuple[str, float, float, float, float]] = []
            for src, rssi in readings.items():
                pos = self.positions.get(src)
                if not pos:
                    continue
                si = self.stack_idx.get(pos[2])
                same = pos[2] == floor_id or (si is not None and dev_idx is not None and si == dev_idx)
                loss = 0.0 if same else fl_loss.between(self, pos, self.abs_z.get(src), x, y, dev_z, floor_id)
                e = (src, pos[0], pos[1], rssi - loss, self.abs_z.get(src, 2.4) - dev_z)
                every.append(e)
                if same:
                    on_floor.append(e)
            return every, on_floor
        every, on_floor = entries(None)
        if len(every) < 3:
            return None
        use = on_floor if len(on_floor) >= 3 else every

        def dists(ref_pt=None):
            out = []
            for src, sx, sy, rssi, dz in use:
                att = 0.0
                if ref_pt and self.barriers:
                    att = _barrier_attenuation(sx, sy, floor_id, ref_pt[0], ref_pt[1],
                                               floor_id, self.barriers)
                ref_s, n_s = fits.get(src) or (self.ref, self.n_exp)
                d = 10.0 ** ((ref_s - (rssi + att)) / (10.0 * n_s))
                d_h = _slant_to_horizontal(d, dz)
                out.append((sx, sy, max(0.3, min(d_h, self.max_range_m)), _range_weight(d_h, d)))
            return out

        def centroid(ref_pt=None):
            wx = wy = wt = 0.0
            for sx, sy, _d, w in dists(ref_pt):
                wx += sx * w
                wy += sy * w
                wt += w
            return (wx / wt, wy / wt) if wt > 0 else None

        p1 = centroid()
        if not p1:
            return None
        if self.slabs is not None or self.shape_heights is not None:
            # The floors' holes and the room's raise where the first look puts it, as the walls are below.
            every, on_floor = entries(p1)
            use = on_floor if len(on_floor) >= 3 else every
            p1 = centroid() or p1
        ex, ey = (centroid(p1) or p1) if self.barriers else p1
        meas = dists((ex, ey) if self.barriers else None)
        rx, ry = _wls_refine(ex, ey, meas)
        if _position_sigma_m(rx, ry, meas) <= _POSITION_MAX_SIGMA_M:
            ex, ey = rx, ry
        return ex, ey


class _VisitsWithout:
    """The radio model (radio_model.py) without the visits a test spot's held-out points belong to."""

    def __init__(self, pts: list[dict[str, Any]], site: SpatialSite, excluded: frozenset[str]) -> None:
        from . import radio_model as rm  # noqa: PLC0415
        self.rm, self.site = rm, site
        self.vs = [v for v in rm.visits(pts, excluded) if site.kind == "visits_robot" or not v["robot"]]
        self.tm = rm.terms(self.vs, site)
        self.cells = rm.cells(self.vs, self.tm)
        at = {i: k for k, v in enumerate(self.vs) for i in v["index"]}
        self.of = [at.get(i) for i in range(len(pts))]

    def fits(self, out_idx: set[int]) -> dict[str, tuple[float, float]]:
        cs = {k: list(c) for k, c in self.cells.items()}
        for k in {self.of[j] for j in out_idx} - {None}:
            self.rm.add(cs, self.vs[k], self.tm[k], -1.0)
        return self.rm.fits(self.rm.solve(cs, self.site), self.site)


def _strongest_area(readings: dict[str, float], source_area: dict[str, str]) -> str:
    best = None
    for s, v in readings.items():
        a = source_area.get(s)
        if a and (best is None or v > best[0]):
            best = (v, a)
    return best[1] if best else ""


def sample_spots(pts: list[dict[str, Any]], spots: list[int],
                 limit: int | None = None) -> list[int]:
    """At most limit test spots, spread over every floor and room: each
    (floor, room) group is shuffled with a fixed seed and gets places in
    proportion to its spots, at least one each, so a small room still gets
    tested, the score means the same at any size, and the same points give
    the same sample every run. Under the limit every spot is tested."""
    limit = MAX_TEST_SPOTS if limit is None else limit
    if len(spots) <= limit:
        return list(spots)
    groups: dict[tuple[str, str], list[int]] = {}
    for i in spots:
        p = pts[i]
        groups.setdefault((str(p.get("floor_id") or ""), str(p.get("room") or "")), []).append(i)
    rng = random.Random(_SAMPLE_SEED)
    keys = sorted(groups)
    for key in keys:
        rng.shuffle(groups[key])
    total = len(spots)
    # Largest remainder: each group's share of the places, at least one.
    share = {k: max(1, int(limit * len(groups[k]) / total)) for k in keys}
    rest = sorted(keys, key=lambda k: -(limit * len(groups[k]) / total - int(limit * len(groups[k]) / total)))
    while sum(share.values()) > limit:          # more groups than places: the biggest give way first
        big = max((k for k in keys if share[k] > 1), key=lambda k: share[k], default=None)
        if big is None:
            break
        share[big] -= 1
    i = 0
    while sum(share.values()) < limit and rest:
        k = rest[i % len(rest)]
        if share[k] < len(groups[k]):
            share[k] += 1
        i += 1
        if i > 4 * len(rest) + limit:
            break
    picked = [j for k in keys for j in groups[k][:share[k]]]
    return sorted(picked[:limit] if len(picked) > limit else picked)


class _Fingerprints:
    """Every point's fingerprint, read once per run: a dense row per point
    (0.0 where a scanner is missing), a bitmask of the scanners it has, and
    its sums, so a spot's pass over the points is mostly arithmetic."""

    def __init__(self, fps: list[dict[str, float]], held: dict[int, frozenset[str]] | None = None) -> None:
        """held: {index: the point's contact readings} (calibration_store._contact_mask), compared as knn_locate
        compares them: left out on both sides."""
        self.fps = fps
        self.held = held or {}
        cols = sorted({src for fp in fps for src in fp})
        self.col = {src: c for c, src in enumerate(cols)}
        self.width = len(cols)
        self.rows: list[list[float]] = []
        self.masks: list[int] = []
        self.sums: list[tuple[float, float]] = []
        for fp in fps:
            row = [0.0] * self.width
            m = 0
            for src, v in fp.items():
                c = self.col[src]
                row[c] = v
                m |= 1 << c
            self.rows.append(row)
            self.masks.append(m)
            self.sums.append((sum(fp.values()), sum(v * v for v in fp.values())))

    def nearest(self, query: dict[str, float], out_idx: set[int], m: int) -> list[int]:
        """The m held-in points nearest the query by knn_locate's distance
        (the centred per-scanner MSE plus the missing-scanner penalty), by
        index and in stored order, so knn_locate over them breaks ties as it
        would over every point."""
        from .calibration_store import MISSING_SCANNER_PENALTY_DB, CalibrationStore  # noqa: PLC0415
        pen = MISSING_SCANNER_PENALTY_DB ** 2
        q_row = [0.0] * self.width
        q_mask = 0
        for src, v in query.items():
            c = self.col.get(src)
            if c is not None:
                q_row[c] = v
                q_mask |= 1 << c
        q_items = list(query.items())
        nq = len(q_items)
        q_sum = sum(query.values())
        q_sq = sum(v * v for v in query.values())
        # Every query scanner has a column (true for a stored point's own).
        q_mask_full = q_mask if q_mask.bit_count() == nq else -1
        fps, rows, masks, sums = self.fps, self.rows, self.masks, self.sums
        mul = operator.mul
        worst = math.inf      # the m-th best so far
        best: list[tuple[float, int]] = []   # max-heap of (-dist, -index)
        held = self.held
        for j in range(len(rows)):
            pm = masks[j]
            if j in held:
                # A point with a contact reading: compared without it on both sides (knn_locate's mask), exactly.
                if j in out_idx:
                    continue
                hj = held[j]
                near = CalibrationStore.match_distance({s: v for s, v in query.items() if s not in hj},
                                                       {s: v for s, v in fps[j].items() if s not in hj})
                if near is None:
                    continue
                dist = near[0]
            elif pm == q_mask_full:
                if j in out_idx:
                    continue
                # Same scanners on both sides: no missing term, and the sums
                # over the shared set are the precomputed ones.
                qp = sum(map(mul, q_row, rows[j]))
                ps, pss = sums[j]
                sd = q_sum - ps
                dist = (q_sq - 2.0 * qp + pss - sd * sd / nq) / nq
            else:
                shared = q_mask & pm
                if not shared:
                    continue
                n = shared.bit_count()
                missing = (nq - n) + (pm.bit_count() - n)
                # The missing term alone already loses: skip the rest.
                if missing * pen / (n + missing) >= worst or j in out_idx:
                    continue
                fp = fps[j]
                sd = sdd = 0.0
                for src, qv in q_items:
                    pv = fp.get(src)
                    if pv is not None:
                        d = qv - pv
                        sd += d
                        sdd += d * d
                dist = (sdd - sd * sd / n + missing * pen) / (n + missing)
            if dist >= worst:
                continue
            if len(best) < m:
                heapq.heappush(best, (-dist, -j))
            else:
                heapq.heapreplace(best, (-dist, -j))
            if len(best) == m:
                worst = -best[0][0]
        return sorted(-nj for _d, nj in best)


class HeldOutMatch:
    """The fingerprint match as live asks it (CalibrationStore.knn_locate, over the points as the match keeps them:
    a pinned beacon's copies of one spot as one), for spots it has not seen: held_out() the points left out for a spot
    (every point within radius_m of it on its floor, and a beacon's own copies), locate() the match over the rest.
    evaluate() scores it so; room_graph.judge asks it for the room live's vote would have had at a test spot."""

    def __init__(self, points: list[dict[str, Any]], excluded: frozenset[str], site: SpatialSite | None,
                 radius_m: float = HELDOUT_RADIUS_M, *, merged_already: bool = False) -> None:
        from .radio_model import merged  # noqa: PLC0415
        from .calibration_store import CalibrationStore  # noqa: PLC0415
        pts = points if merged_already else merged(
            [p for p in points if p.get("x_m") is not None and p.get("y_m") is not None], copies_only=True)
        self.pts, self.excluded = pts, excluded
        # Every point read once per run: its fingerprint, and where it sits.
        self.fps = [CalibrationStore._readings_to_map(p, excluded) for p in pts]
        self.ats = {src: a for src in site.positions if (a := site.at(src)) is not None} if site else {}  # knn_locate's contact mask
        # The pre-filter of candidates masks contact readings as knn_locate over them does (_HeldIn._contact_kept).
        mask = _contact_mask(pts, self.ats)
        self.prints = _Fingerprints(self.fps, {j: mask[id(p)] for j, p in enumerate(pts) if id(p) in mask})
        self.xy = [(float(p["x_m"]), float(p["y_m"])) for p in pts]
        self.by_floor: dict[str, list[int]] = {}
        self.by_dev: dict[str, list[int]] = {}
        self.by_id: dict[str, int] = {}
        for j, p in enumerate(pts):
            self.by_floor.setdefault(str(p.get("floor_id") or ""), []).append(j)
            if _is_auto(p):
                self.by_dev.setdefault(str(p.get("device_id") or ""), []).append(j)
            for pid in p.get("ids") or (p.get("id"),):
                self.by_id[str(pid)] = j
        self.r_sq = radius_m * radius_m

    def held_out(self, x: float, y: float, floor_id: str, own: Any = (), ids: Any = ()) -> set[int]:
        """The points left out for a spot at (x, y) on floor_id: own (their indexes) and the points holding any of ids,
        a beacon's other copies with them, and every point within the radius on that floor."""
        out_idx = set(own) | {self.by_id[str(i)] for i in ids if str(i) in self.by_id}
        for j in list(out_idx):
            if _is_auto(self.pts[j]):
                out_idx.update(self.by_dev.get(str(self.pts[j].get("device_id") or ""), ()))
        for j in self.by_floor.get(floor_id, ()):
            dx, dy = self.xy[j][0] - x, self.xy[j][1] - y
            if dx * dx + dy * dy <= self.r_sq:
                out_idx.add(j)
        return out_idx

    def locate(self, query: dict[str, float], out_idx: set[int]) -> dict[str, Any] | None:
        """knn_locate over the points not in out_idx, as live would answer for query."""
        from .calibration_store import KNN_K, CalibrationStore  # noqa: PLC0415
        cand = self.prints.nearest(query, out_idx, KNN_K + _KNN_SPARE)
        return CalibrationStore.knn_locate(_HeldIn([self.pts[j] for j in cand], self.excluded, self.ats), query) \
            if cand else None


def evaluate(points: list[dict[str, Any]], *,
             excluded: frozenset[str] = frozenset(),
             room_at: Callable[[float, float, str], str] | None = None,
             site: SpatialSite | None = None,
             source_area: dict[str, str] | None = None,
             radius_m: float = HELDOUT_RADIUS_M,
             floor_id: str | None = None,
             truth: str = "drawn") -> dict[str, Any] | None:
    """Held-out scores for k-NN and (given a site) the spatial solve.
    `floor_id`: test spots only from that floor, every point still held in
    (the rooms gate of Build from plans scores one floor's rooms).
    `truth`: "drawn" (a spot's room is the room drawn where it stands) or
    "label" (its stored room): the gate scores candidate outlines, so their
    own drawing can't be the truth they are judged by."""
    from .calibration_store import KNN_K  # noqa: PLC0415
    # A pinned beacon's copies of one spot as one, as the live match has them (CalibrationStore.match_points).
    from .radio_model import merged  # noqa: PLC0415
    pts = merged([p for p in points if p.get("x_m") is not None and p.get("y_m") is not None], copies_only=True)
    if len(pts) < KNN_K + 1:
        return None
    # One test spot per beacon: its [auto] points are copies of one spot, and
    # scoring each of them would weigh that spot fifty times over the rest.
    shared = {":".join(d.split(":")[:4]) for d in (str(p.get("device_id") or "") for p in pts if _is_auto(p))
              if d.startswith("ibeacon:") and d.count(":") > 3}
    seen_dev: set[str] = set()
    spots: list[int] = []
    for i, p in enumerate(pts):
        # A room walk is training data only: not a test spot, so a score from
        # before a walk and one after it are taken on the same spots.
        if is_walk_point(p):
            continue
        # A robot run's point is training data only too (review, 2026-11-24): taken at
        # floor level, it would move the owner's score for reasons other than accuracy.
        if _is_robot(p):
            continue
        if _is_auto(p):
            dev = str(p.get("device_id") or "")
            # A beacon told apart from others with its iBeacon id (shared_beacons.py) has its older points under the id
            # they shared and its newer ones under its own: one beacon still, tested by the newer.
            if dev in seen_dev or dev in shared:
                continue
            seen_dev.add(dev)
        spots.append(i)
    if floor_id is not None:
        spots = [i for i in spots if str(pts[i].get("floor_id") or "") == floor_id]
    tests = sample_spots(pts, spots)
    source_area = source_area or {}
    terms = site.fit_terms(pts, excluded) if site else None
    seen_model = _VisitsWithout(pts, site, excluded) if site and site.kind in ("visits", "visits_robot") else None
    match = HeldOutMatch(pts, excluded, site, radius_m, merged_already=True)
    fps, xy = match.fps, match.xy

    def room_of(x: float, y: float, fl: str) -> str:
        try:
            return str(room_at(x, y, fl) or "") if room_at else ""
        except Exception:
            _quiet_error("heldout:room_of")
            return ""

    # Each point's room: the room drawn where it stands (the lookup the guess
    # uses), its label only where no room is drawn.
    drawn = [room_of(xy[j][0], xy[j][1], str(p.get("floor_id") or "")) for j, p in enumerate(pts)]
    if truth == "label":
        pt_room = [str(p.get("room") or "") or drawn[j] for j, p in enumerate(pts)]
    else:
        pt_room = [drawn[j] or str(p.get("room") or "") for j, p in enumerate(pts)]
    by_room: dict[str, list[int]] = {}
    for j, r in enumerate(pt_room):
        if r:
            by_room.setdefault(r, []).append(j)

    k_err: list[float] = []
    s_err: list[float] = []
    k_right = s_right = labelled = tested = disagree = 0
    untestable: set[str] = set()
    counted: set[str] = set()          # rooms with at least one spot that was tested
    for i in tests:
        t = pts[i]
        # A test spot is a place a device is located from by distance: its own readings taken right at a receiver (a
        # Radio verifier check) leave its query (contact, calibration_store.distance_point), as they leave every model
        # it is tested on; left in, the spatial solve put a check on its receiver to 0.03 m and swung the verdict.
        query = {s: v for s, v in fps[i].items() if s not in mask.get(id(t), ())}
        if not query or len(query) < MIN_LIVE_SCANNERS:
            continue
        tested += 1
        true_room = pt_room[i]
        label = str(t.get("room") or "")
        if label and drawn[i] and label != drawn[i]:
            disagree += 1
        fl = str(t.get("floor_id") or "")
        tx, ty = xy[i]
        # The points held_in() leaves out, by index.
        out_idx = match.held_out(tx, ty, fl, own=(i,))
        # A room with nothing left to answer for it can't be tested here.
        if true_room and not any(j not in out_idx for j in by_room.get(true_room, ())):
            untestable.add(true_room)
            true_room = ""
        if true_room:
            labelled += 1
            counted.add(true_room)

        k = match.locate(query, out_idx)
        if k and k.get("x_m") is not None:
            k_err.append(math.hypot(float(k["x_m"]) - tx, float(k["y_m"]) - ty))
            k_room = room_of(float(k["x_m"]), float(k["y_m"]), str(k.get("floor_id") or "")) \
                or str(k.get("nearest_room") or "")
            if true_room and k_room == true_room:
                k_right += 1

        if site is not None:
            fits = ({} if site.kind == "default" else seen_model.fits(out_idx) if seen_model
                    else site.fits_without(terms, out_idx))
            fix = site.locate(query, fl, fits)
            if fix:
                s_err.append(math.hypot(fix[0] - tx, fix[1] - ty))
                s_room = room_of(fix[0], fix[1], fl) or _strongest_area(query, source_area)
            else:
                s_room = ""
            if true_room and s_room == true_room:
                s_right += 1

    if not tested:
        return None
    out: dict[str, Any] = {
        "radius_m": radius_m,
        "knn": _summary(k_err, k_right, labelled, tested),
        "spatial": _summary(s_err, s_right, labelled, tested) if site is not None else None,
        # Rooms calibrated at one spot only (or whose only points are a
        # beacon's copies): not counted; calibrating one more spot there tests them.
        "untestable_rooms": sorted(untestable - counted),
        # Spots labelled one room but standing in another room's drawing.
        "label_disagrees": disagree,
    }
    out["better"] = better_method(out)
    return out


def better_method(res: dict[str, Any] | None) -> str | None:
    """"knn", "spatial" or "tie" on held-out spots; None with too little to go on. A spot a method could not place is
    a miss for it in both measures: rooms right, and the median over every spot (median_all_m)."""
    if not res:
        return None
    k, s = res.get("knn"), res.get("spatial")
    if not k or not s or (k.get("room_spots") or 0) < MIN_VERDICT_SPOTS:
        return None
    kr, sr = k.get("rooms_right_pc"), s.get("rooms_right_pc")
    if kr is None or sr is None:
        return None
    if kr - sr >= BETTER_ROOM_PP:
        return "knn"
    if sr - kr >= BETTER_ROOM_PP:
        return "spatial"
    km, sm = k.get("median_all_m"), s.get("median_all_m")
    if (km is None) != (sm is None):        # one placed under half the spots: further off than any distance
        return "spatial" if km is None else "knn"
    if km is not None and sm is not None:
        if sm - km >= BETTER_MEDIAN_M:
            return "knn"
        if km - sm >= BETTER_MEDIAN_M:
            return "spatial"
    return "tie"


def next_preferred(current: str, res: dict[str, Any] | None) -> str:
    """The method to prefer next: a clear winner takes over; a tie or no
    verdict keeps whatever is in use, so it cannot flip on noise."""
    b = better_method(res)
    return b if b in ("knn", "spatial") else current


# ── the opt-in report: buckets only ──────────────────────────────────────────

ROOM_BUCKETS = ("lt50", "50_70", "70_85", "85_95", "ge95")
MEDIAN_BUCKETS = ("lt1", "1_2", "2_3", "3_5", "ge5")
BETTER_WORDS = ("knn", "spatial", "tie")


def room_bucket(pc: Any) -> str | None:
    if not isinstance(pc, (int, float)) or isinstance(pc, bool):
        return None
    return ("lt50" if pc < 50 else "50_70" if pc < 70 else "70_85" if pc < 85
            else "85_95" if pc < 95 else "ge95")


def median_bucket(m: Any) -> str | None:
    if not isinstance(m, (int, float)) or isinstance(m, bool):
        return None
    return "lt1" if m < 1 else "1_2" if m < 2 else "2_3" if m < 3 else "3_5" if m < 5 else "ge5"


def report_buckets(res: dict[str, Any] | None) -> dict[str, str] | None:
    """env.heldout: each method's held-out rooms-right and median error as a
    bucket word, and which one did better. None when there is nothing."""
    if not res:
        return None
    out: dict[str, str] = {}
    for word, key in (("knn", "knn"), ("sp", "spatial")):
        m = res.get(key) or {}
        rb, mb = room_bucket(m.get("rooms_right_pc")), median_bucket(m.get("median_error_m"))
        if rb:
            out[f"{word}_room"] = rb
        if mb:
            out[f"{word}_med"] = mb
    if res.get("better") in BETTER_WORDS:
        out["better"] = res["better"]
    # 2026-11-23: how many rooms couldn't be tested and spots disagree with
    # their drawing, as a count bucket (whether the fix explains other houses' scores).
    for word, n in (("untest", len(res.get("untestable_rooms") or ())), ("disagree", res.get("label_disagrees"))):
        cb = count_bucket(n)
        if cb:
            out[word] = cb
    return out or None


COUNT_BUCKETS = ("0", "1_2", "3_5", "6_10", "gt10")


def count_bucket(n: Any) -> str | None:
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        return None
    return "0" if n == 0 else "1_2" if n <= 2 else "3_5" if n <= 5 else "6_10" if n <= 10 else "gt10"
