# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""I think this radio is incorrectly placed: receivers worked out in the background (pure; no Home Assistant).

The owner, 2026-12-11: "in the background builds for a 'i think this radio is incorrectly placed', and some actions
around that too. This requires some smart calculations, dig deep", and "make sure none of this creates fabric issues".
Two tests:

  fits     where its signal fits best, by the radio model positions use (radio_model.py): how strong each beacon, phone
           and the robot's tag is, learnt from every OTHER receiver, makes each reading of this one a distance, with the
           walls and floors between put back. Over the owner's spots and the robot's, each stay once. It is named only
           where another place, FAR_M or more away, explains its readings clearly better (PLACE_BETTER) AND the one
           test (fabric_judge.py) says live positions get no worse with it there, on the owner's spots and on the
           robot's. Only ever on the floor it is placed on: split levels and open stairs carry a signal, and readings
           put receivers on the next floor that were placed right (the owner's house, 2026-12-11: "Both placed right").
  changed  the same spot read twice: an older calibration point and a robot spot within NEAR_M of it, read later.
           Per receiver, its reading against the median of the others both times (median-centred: another sender and
           its power cancel). A phone at 1 m and the tag at the floor see some receivers differently all the time; that
           is no change. So a receiver is "changed" only where that difference STEPS at a date: the pairs whose point
           is older than the step disagree by STEP_DB or more with the pairs whose point is newer, each side with
           STRONG_PAIRS pairs or more. A pair counts for a receiver only where the OTHER receivers agree it is one spot
           read twice (their changes under QUIET_DB). Then it was moved, swapped or re-powered between the newest point
           before the step and the oldest after it.

The fabric's own rule (calibration_store._readings_to_map): what the fingerprint match compares is the readings' SHAPE,
so a receiver that changed after points were taken makes every older point near it look wrong. Cleanup (vacuum_findings
cleanup_points) asks this first, so good points are never blamed for a radio.

Nothing here changes anything: the actions are the Cleanup card's, each by the owner's press (cleanup.py).
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any

from . import fabric_judge as fj
from . import radio_model as rm
from .calibration_store import is_beacon_auto_point, is_robot_point

NEAR_M = 1.0                 # "the same spot": a robot spot this near a calibration point
STEP_DB = 6.0                # a receiver's centred reading stepped by this much at a date
CHANGED_PAIRS = 3            # pairs on each side of the step, at least
STEP_GAP_S = 86400.0         # a step falls between two calibration sessions: the points either side a day apart or more
QUIET_DB = 2.5               # the other receivers' own steps stay under this (median): only that one changed
MIN_SHARED = 4               # receivers a pair must share (the median needs company)
STRONG_PAIRS = 2 * CHANGED_PAIRS   # "changed" without the fit: this many pairs each side...
STRONG_STEP = 1.5 * STEP_DB        # ...and this big a step
FAR_M = 2.5                  # nearer than this is the fit's own error
PLACE_BETTER = 0.85          # the best place's misfit at most this share of the placed one's
PLACE_STAYS = 5              # the owner's stays that heard it, or
PLACE_ROBOT = 40             # ...this many of the robot's
ROBOT_USED = 60              # of the robot's stays, this many (spread over its cleans)...
ROBOT_WEIGHT = 30.0          # ...together weighing at most this many of the owner's
COARSE_M, FINE_M, COARSE_KEEP = 1.0, 0.5, 3
KINDS = ("misplaced", "changed")


def _ts(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _fp(p: dict) -> dict[str, float]:
    return {str(r["source"]): float(r["mean_rssi"]) for r in p.get("scanner_readings") or () if isinstance(r, dict)
            and r.get("source") and isinstance(r.get("mean_rssi"), (int, float)) and math.isfinite(r["mean_rssi"])}


def sender(p: dict) -> str:
    """Which kind of sender a point's readings came from: the robot's tag, a pinned beacon's own ([auto]) or the owner's."""
    lab = p.get("label")
    return "robot" if is_robot_point(lab) else "auto" if is_beacon_auto_point(lab) else "owner"


def changed(old: list[dict], new: list[dict]) -> dict[str, dict]:
    """The "changed" test: source -> {"step_db", "before", "after", "pairs_before", "pairs_after", "since": {"after",
    "before"} (ISO dates: changed after the one, before the other)}, for each receiver whose centred reading steps at a
    date. old: calibration points (any sender but the robot's), each with "collected_at"; new: robot spots (calibration
    robot points, kept stops, the Beacon program's readings), each with "collected_at"."""
    pairs: dict[str, list[tuple[float, float]]] = {}          # source -> [(the old point's time, its centred change)]
    news = [(s, _ts(s.get("collected_at")), _fp(s)) for s in new or () if isinstance(s, dict)]
    for p in old or ():
        if not isinstance(p, dict) or is_robot_point(p.get("label")):
            continue
        tp = _ts(p.get("collected_at"))
        fp = _fp(p)
        if tp is None or len(fp) < MIN_SHARED or not isinstance(p.get("x_m"), (int, float)):
            continue
        for s, ts, fs in news:
            if ts is None or ts <= tp or str(s.get("floor_id") or "") != str(p.get("floor_id") or ""):
                continue
            if math.dist((float(s["x_m"]), float(s["y_m"])), (float(p["x_m"]), float(p["y_m"]))) > NEAR_M:
                continue
            both = sorted(set(fp) & set(fs))
            if len(both) < MIN_SHARED:
                continue
            mp, ms = statistics.median(fp[k] for k in both), statistics.median(fs[k] for k in both)
            d = {k: (fs[k] - ms) - (fp[k] - mp) for k in both}
            for k in both:
                # The pair says something about receiver k only where the OTHER receivers agree it is one spot read
                # twice (their own changes small): a spot up to NEAR_M away near a receiver reads differently anyway.
                rest = statistics.median(abs(d[j]) for j in both if j != k)
                if rest < QUIET_DB:
                    pairs.setdefault(k, []).append((tp, d[k]))
    out: dict[str, dict] = {}
    for src, rows in pairs.items():
        rows.sort()
        # The change point: the split by date where each side sits closest round its own median (least absolute
        # deviations, robust to a spot near the receiver reading far off); a split falls between two dates.
        best = None
        for i in range(CHANGED_PAIRS, len(rows) - CHANGED_PAIRS + 1):
            if rows[i][0] - rows[i - 1][0] < STEP_GAP_S:
                continue                                   # one session's points are never split (the owner's house:
                                                           # two hours apart on 2026-03-13 read as a "change")
            b, a = [d for _t, d in rows[:i]], [d for _t, d in rows[i:]]
            mb, ma = statistics.median(b), statistics.median(a)
            cost = sum(abs(d - mb) for d in b) + sum(abs(d - ma) for d in a)
            if best is None or cost < best[0]:
                best = (cost, mb - ma, i)
        if best is None or abs(best[1]) < STEP_DB:
            continue
        _cost, step, i = best
        out[src] = {"step_db": round(step, 1), "pairs_before": i, "pairs_after": len(rows) - i,
                    "since": {"after": _iso(rows[i - 1][0]), "before": _iso(rows[i][0])}}
    return out


def _iso(ts: float) -> str:
    from datetime import timezone  # noqa: PLC0415
    return datetime.fromtimestamp(ts, timezone.utc).replace(microsecond=0).isoformat()


def _misfit(rows: list[tuple[float, float, float]], n0: float) -> float:
    """A receiver's misfit in dB at one place: its own line through (log distance, reading with its sender's level
    off, weight), leant on the usual one as the model's is."""
    sw = sum(w for _x, _y, w in rows)
    mx, my = sum(w * x for x, _y, w in rows) / sw, sum(w * y for _x, y, w in rows) / sw
    sxx = sum(w * (x - mx) ** 2 for x, _y, w in rows)
    sxy = sum(w * (x - mx) * (y - my) for x, y, w in rows)
    n = max(rm.N_MIN, min(rm.N_MAX, (-sxy / 10.0 + rm.SLOPE_LEAN * n0) / (sxx + rm.SLOPE_LEAN)))
    off = max(-rm.OFFSET_MAX, min(rm.OFFSET_MAX, sw * (my + 10.0 * n * mx) / (sw + rm.OFFSET_LEAN)))
    return math.sqrt(sum(w * (y - off + 10.0 * n * x) ** 2 for x, y, w in rows) / sw)


def _box(geometry: dict, floor: str) -> tuple[float, float, float, float] | None:
    from .fabric_truth import geom_bbox_m  # noqa: PLC0415
    bs = [b for g in (geometry or {}).values() if isinstance(g, dict) and str(g.get("floor_id") or "") == floor
          for b in [geom_bbox_m(g)] if b]
    return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)) if bs else None


def misplaced(points: list[dict], readings: list[dict], site: Any, geometry: dict, *, kind: str = "visits",
              excluded: frozenset[str] = frozenset(), names: dict[str, str] | None = None) -> dict[str, dict]:
    """source -> {"kind", "placed", "found" (with "distance_m"), "spots", "rms_before", "rms_after",
    "live": fabric_judge.compared} for each receiver the fit test names. points: calibration's; readings: the robot's
    that are not among them."""
    at = fj.rooms(geometry)
    own = rm.visits([p for p in points if not is_robot_point(p.get("label"))], excluded)
    rob = [v for v in rm.visits([p for p in points if is_robot_point(p.get("label"))] + list(readings or ()), excluded) if v["robot"]]
    vs = own + rob
    if len(own) < rm.MIN_VISITS and len(rob) < PLACE_ROBOT:
        return {}
    cells = rm.cells(vs, rm.terms(vs, site))
    floors = [f for f in {str(g.get("floor_id") or "") for g in (geometry or {}).values() if isinstance(g, dict)} if f and f != "__outside__"]
    cand: list[tuple[float, str, dict]] = []
    for src, pos in sorted(site.positions.items()):
        fl = pos[2]
        heard = [v for v in own if src in v["rx"] and v["floor_id"] != "__outside__"]
        robot = [v for v in rob if src in v["rx"]]
        if fl not in floors or (len(heard) < PLACE_STAYS and len(robot) < PLACE_ROBOT):
            continue
        n_all = len(heard) + len(robot)
        robot = robot[::max(1, math.ceil(len(robot) / ROBOT_USED))]
        model = rm.solve({k: c for k, c in cells.items() if k[1] != src}, site)     # the others say how strong each sender is
        share = min(1.0, ROBOT_WEIGHT / max(1, len(robot)))
        near = [(v, model["level"].get(v["sender"], model["house"]), v["w"] * (share if v["robot"] else 1.0)) for v in heard + robot]

        def misfit(x: float, y: float) -> float:
            there = fj.moved_receivers(site, {src: {"x_m": x, "y_m": y, "floor_id": fl}})
            rows = [(r[0], r[1] - lv, w) for v, lv, w in near if (r := rm.row(v, src, there)) is not None]
            return _misfit(rows, site.n_exp) if rows else math.inf
        before = misfit(pos[0], pos[1])
        best = _search(misfit, lambda x, y: bool(at(x, y, fl)), _box(geometry, fl))
        far = math.dist(pos[:2], best[1:]) if best else 0.0
        if best is None or best[0] > PLACE_BETTER * before or far < FAR_M:
            continue
        cand.append((best[0] / before, src, {
            "source": src, "name": (names or {}).get(src) or src, "kind": "moved",
            "placed": {"x_m": round(pos[0], 2), "y_m": round(pos[1], 2), "floor_id": fl, "room": at(pos[0], pos[1], fl)},
            "found": {"x_m": best[1], "y_m": best[2], "floor_id": fl, "room": at(best[1], best[2], fl), "distance_m": round(far, 1)},
            "spots": n_all, "rms_before": round(before, 1), "rms_after": round(best[0], 1)}))
    if not cand:
        return {}
    kw = {"readings": readings, "kinds": (kind,), "excluded": excluded}
    now = fj.judge(points, site, at, **kw)
    if fj.deciding(now) is None:
        return {}
    out = {}
    for _ratio, src, f in sorted(cand, key=lambda c: c[:2]):
        then = fj.judge(points, fj.moved_receivers(site, {src: f["found"]}), at, **kw)
        # A better fit that live positions pay for is not a place: the sets with spots enough to say so, together no
        # worse, and neither by more than the test's own noise.
        up = [then[s][kind]["loss"] - now[s][kind]["loss"] for s, least in (("own", fj.OWN_MIN), ("robot", fj.ROBOT_MIN))
              if now[s][kind]["spots"] >= least]
        if sum(up) <= 0 and max(up) <= fj.MARGIN / 2:
            out[src] = {**f, "live": fj.compared(now, then, kind)}
    return out


def _search(misfit, inside, box) -> tuple[float, float, float] | None:
    """(misfit, x, y) of the best place in the floor's rooms: every COARSE_M, then FINE_M round the best COARSE_KEEP."""
    if box is None:
        return None
    x0, y0, x1, y1 = box
    grid = [(x0 + COARSE_M * (i + 0.5), y0 + COARSE_M * (j + 0.5)) for i in range(int((x1 - x0) / COARSE_M) + 1)
            for j in range(int((y1 - y0) / COARSE_M) + 1)]
    first = sorted((misfit(x, y), round(x, 2), round(y, 2)) for x, y in grid if inside(x, y))[:COARSE_KEEP]
    near = {(round(x + dx * FINE_M, 2), round(y + dy * FINE_M, 2)) for _m, x, y in first for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    return min([*first, *((misfit(x, y), x, y) for x, y in near if inside(x, y))], default=None)


def check(cal_points: list[dict], positions: dict, rooms: dict | None, run_points: list[dict], pause_points: list[dict],
          site: Any = None, *, kind: str = "visits", excluded: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Every receiver the two tests name: {"radios": [{"source", "name", "kind" (KINDS), "agree" (the tests that said
    it), "placed", "found" (where it fits, or None), "since" (changed between, or None), "tests": each test's own
    numbers}], "spots": {"runs", "pauses", "points"}}. cal_points: calibration's; rooms: the fabric's geometry;
    run_points: the room runs' robot points and kept stops; pause_points: the Beacon program's readings
    (vacuum_findings.beacon_points); site: the solver's inputs (heldout.SpatialSite), None: no fit test. Pure."""
    rooms = rooms or {}
    raw = [p for p in cal_points or () if isinstance(p, dict) and not is_robot_point(p.get("label"))]
    runs = [p for p in run_points or () if isinstance(p, dict) and is_robot_point(p.get("label"))]
    robot = runs + list(pause_points or [])
    names = {str(r.get("source")): str(r["name"]) for p in raw + robot for r in p.get("scanner_readings") or ()
             if isinstance(r, dict) and r.get("name") and r["name"] != r.get("source")}
    # The fit and its test of live positions on calibration as it is (the robot's own points in it), and beside it the
    # robot's spots that are not calibration points: each spot once, and the model judged is the one in use.
    in_cal = [p for p in cal_points or () if isinstance(p, dict) and is_robot_point(p.get("label"))]
    have = {str(p.get("id")) for p in in_cal}
    beside = [p for p in robot if str(p.get("id")) not in have]
    fits = misplaced(raw + in_cal, beside, site, rooms, kind=kind, excluded=excluded, names=names) if site is not None else {}
    # A beacon's stay at a spot is one look at it, not fifty; each day's apart, as a step is dated by them.
    days: dict[str, list[dict]] = {}
    for p in raw:
        days.setdefault(str(p.get("collected_at") or "")[:10], []).append(p)
    moved = changed([p for d in days.values() for p in rm.merged(d)], robot)
    at = fj.rooms(rooms)
    out = []
    for src in sorted(set(fits) | set(moved)):
        f, ch = fits.get(src), moved.get(src)
        if f is None and not (ch["pairs_before"] >= STRONG_PAIRS and ch["pairs_after"] >= STRONG_PAIRS
                              and abs(ch["step_db"]) >= STRONG_STEP):
            continue
        pos = (positions or {}).get(src) or {}
        placed = f["placed"] if f else ({"x_m": pos["x_m"], "y_m": pos["y_m"], "floor_id": pos.get("floor_id"),
                                         "room": at(float(pos["x_m"]), float(pos["y_m"]), str(pos.get("floor_id") or ""))}
                                        if isinstance(pos.get("x_m"), (int, float)) and isinstance(pos.get("y_m"), (int, float)) else None)
        out.append({"source": src, "name": names.get(src) or src,
                    "kind": "misplaced" if f else "changed",
                    "agree": (["fits"] if f else []) + (["changed"] if ch else []), "placed": placed,
                    "found": f["found"] if f else None, "since": ch["since"] if ch else None, "tests": {"fits": f, "changed": ch}})
    return {"radios": out, "spots": {"runs": len(runs), "pauses": len(pause_points or []), "points": len(raw)}}
