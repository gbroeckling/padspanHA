# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Is this receiver placed right? Worked out in the background (pure; no Home Assistant).

The owner, 2026-12-11: "in the background builds for a 'i think this radio is incorrectly placed', and some actions
around that too. This requires some smart calculations, dig deep", and "make sure none of this creates fabric issues".
The design he approved that day: three tests, each on evidence of its own, "speaking only when two agree or one is very
strong". A receiver named here is a question for the person who hung it, never a fact about where it is.

  fits     where its signal fits best, over the points a person collected and the robovac's room location runs, each
           stay once (the points PadSpan takes by itself from a pinned beacon are no evidence here: nobody checked that
           the beacon was there): how strong each beacon, phone and the robovac's tag is, learnt from every OTHER receiver (radio_model.py),
           makes each reading of this one a distance, with the walls and floors between put back. It doubts a receiver
           that another place on its floor, FAR_M or more away, explains clearly better (PLACE_BETTER). Never another
           floor: split levels and open stairs carry a signal, and readings put receivers on the next floor that were
           placed right ("Both placed right").
  pauses   the same over the Beacon improvement program's pauses alone: the robovac exactly placed and standing still.
           A pause the program added to calibration is read here and never in "fits", so two agreeing are two looks.
  changed  the same spot read twice: an older point a person collected and a robovac spot within NEAR_M of it, read later.
           Per receiver, its reading against the median of the others both times (median-centred: another sender and
           its power cancel). A phone at 1 m and the tag at the floor see some receivers differently all the time; that
           is no change. So a receiver is "changed" only where that difference STEPS at a date: the pairs whose point
           is older than the step disagree by STEP_DB or more with the pairs whose point is newer, each side with
           CHANGED_PAIRS pairs or more. A pair counts for a receiver only where the OTHER receivers agree it is one spot
           read twice (their changes under QUIET_DB). Then it was moved, swapped or re-powered between the newest point
           before the step and the oldest after it.

Two agree (said): "fits" and "pauses" when their places are within AGREE_M of each other; "changed" with either of them
(with both, when they point to different places, no place is given). A place is also only said when live positions get
no worse with the receiver there (fabric_judge.py, the one test of the fabric): a doubt positions would pay for is
dropped. So no test speaks alone, and no overall score makes up for a second test.

One is very strong by a margin that receivers placed right don't reach. The figures are from 240 made-up houses, 2,160
receivers placed right, with 4 to 6 walls missing from the map and 4 to 6 dB of fading (tests/test_radio_check.py keeps
a few such houses):
  - a place test alone: over STRONG_STAYS of a person's stays or STRONG_PAUSES of the robovac's, the other place leaves
    at most half the misfit (STRONG_RATIO) AND takes off STRONG_GAP_DB or more. 6 dB is what PadSpan takes for one wall.
    A wall nobody drew shifts every reading past it, however many there are, so more readings don't make a wrong place
    any less convincing: there it took off up to about 3 dB. The margin is twice that. None of the receivers placed
    right reached it, where PLACE_BETTER alone doubted one in twenty. It is not said where the other place test had
    enough to go on and did not agree.
  - "changed" alone: STRONG_STEP, half as much again as two tests need, over STRONG_PAIRS pairs each side: of 10,800
    receivers nobody had touched, one was named.
With two place tests agreeing, one of 1,362 placed right was named, and 132 of 153 that really were 4 m or more away.

The fabric's own rule (calibration_store._readings_to_map): what the fingerprint match compares is the readings' SHAPE,
so a receiver that changed after points were taken makes every older point near it look wrong. Cleanup (vacuum_findings
cleanup_points) asks this first, so good points are never blamed for a receiver. "doubted" is every receiver any test
doubts: not shown to anybody, it only keeps points from being blamed for one.

Nothing here changes anything: the actions are the Cleanup card's, each by the owner's press (cleanup.py). Leaving a
receiver out, or switching it off, is never one of them.
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any

from . import fabric_judge as fj
from . import radio_model as rm
from .calibration_store import contact, is_beacon_auto_point, is_lidar_walk_point, is_owner_point, is_robot_point, receiver_at

NEAR_M = 1.0                 # "the same spot": a robot spot this near a calibration point
STEP_DB = 6.0                # a receiver's centred reading stepped by this much at a date
CHANGED_PAIRS = 3            # pairs on each side of the step, at least
STEP_GAP_S = 86400.0         # a step falls between two calibration sessions: the points either side a day apart or more
QUIET_DB = 2.5               # the other receivers' own steps stay under this (median): only that one changed
MIN_SHARED = 4               # receivers a pair must share (the median needs company)
STRONG_PAIRS = 8             # "changed" alone: this many pairs each side...
STRONG_STEP = 1.5 * STEP_DB  # ...and this big a step
FAR_M = 3.0                  # nearer than this is the fit's own error
PLACE_BETTER = 0.85          # the best place's misfit at most this share of the placed one's
PLACE_STAYS = 8              # a person's stays that heard it (a place, a level and a slope: fewer fit anything), or
PLACE_ROBOT = 40             # ...this many of the robovac's
AGREE_M = 2.5                # "fits" and "pauses" mean one place: their best spots this near each other
STRONG_RATIO = 0.5           # a place test alone: at most this share of the placed one's misfit left...
STRONG_GAP_DB = 6.0          # ...and this many dB taken off: more than one wall not on the map...
STRONG_STAYS = 3 * PLACE_STAYS     # ...over this many of a person's stays,
STRONG_PAUSES = 2 * PLACE_ROBOT    # or of the robovac's
ROBOT_USED = 60              # of the robovac's stays, this many (spread over its cleans)...
ROBOT_WEIGHT = 30.0          # ...together weighing at most this many of a person's
COARSE_M, FINE_M, COARSE_KEEP = 1.0, 0.5, 3
KINDS = ("misplaced", "changed")


def _ts(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _fp(p: dict, ats: dict | None = None) -> dict[str, float]:
    """A spot's readings; ats: the receivers' places, a reading taken right at its receiver left out (contact, not a
    reading of that place: beside a robovac spot a metre off it read as a receiver changed)."""
    ats = ats or {}
    return {str(r["source"]): float(r["mean_rssi"]) for r in p.get("scanner_readings") or () if isinstance(r, dict)
            and r.get("source") and isinstance(r.get("mean_rssi"), (int, float)) and math.isfinite(r["mean_rssi"])
            and not contact(p, r["source"], ats.get(str(r["source"])))}


def sender(p: dict) -> str:
    """Which kind of sender a point's readings came from: the robot's tag, a pinned beacon's own ([auto]), the owner's
    phone on a LiDAR walk (the iPhone app's, at the spot its AR session put it: "lidar") or the owner's."""
    lab = p.get("label")
    return "robot" if is_robot_point(lab) else "auto" if is_beacon_auto_point(lab) else "lidar" if is_lidar_walk_point(p) else "owner"


def changed(old: list[dict], new: list[dict], ats: dict | None = None) -> dict[str, dict]:
    """The "changed" test: source -> {"step_db", "before", "after", "pairs_before", "pairs_after", "since": {"after",
    "before"} (ISO dates: changed after the one, before the other)}, for each receiver whose centred reading steps at a
    date. old: calibration points (any sender but the robot's), each with "collected_at"; new: robot spots (calibration
    robot points, kept stops, the Beacon program's readings), each with "collected_at"; ats: the receivers' places
    (calibration_store.receiver_at), for the readings taken right at one (contact())."""
    pairs: dict[str, list[tuple[float, float]]] = {}          # source -> [(the old point's time, its centred change)]
    news = [(s, _ts(s.get("collected_at")), _fp(s, ats)) for s in new or () if isinstance(s, dict)]
    for p in old or ():
        if not isinstance(p, dict) or is_robot_point(p.get("label")):
            continue
        tp = _ts(p.get("collected_at"))
        fp = _fp(p, ats)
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


def fits_elsewhere(vs: list[dict], site: Any, geometry: dict, at: Any) -> dict[str, dict | None]:
    """The place test over one set of evidence, as stays (radio_model.visits): every receiver with enough to go on ->
    None (nothing against where it is placed), or {"placed", "found" (with "distance_m"), "spots", "stays" (a person's
    among them), "rms_before", "rms_after"} where another place on its floor, FAR_M or more away, explains it clearly
    better (PLACE_BETTER). One test's word: said() decides whether anybody hears it."""
    own, rob = [v for v in vs if not v["robot"]], [v for v in vs if v["robot"]]
    if len(own) < rm.MIN_VISITS and len(rob) < PLACE_ROBOT:
        return {}
    cells = rm.cells(vs, rm.terms(vs, site))
    floors = {str(g.get("floor_id") or "") for g in (geometry or {}).values() if isinstance(g, dict)} - {"", "__outside__"}
    out: dict[str, dict | None] = {}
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
        out[src] = None
        if best is None or best[0] > PLACE_BETTER * before or far < FAR_M:
            continue
        out[src] = {"placed": {"x_m": round(pos[0], 2), "y_m": round(pos[1], 2), "floor_id": fl, "room": at(pos[0], pos[1], fl)},
                    "found": {"x_m": best[1], "y_m": best[2], "floor_id": fl, "room": at(best[1], best[2], fl), "distance_m": round(far, 1)},
                    "spots": n_all, "stays": len(heard), "rms_before": round(before, 1), "rms_after": round(best[0], 1)}
    return out


def very_strong(f: dict) -> bool:
    """A place test alone, past any margin a house with its receivers placed right reaches (the module's own words)."""
    return (f["rms_after"] <= STRONG_RATIO * f["rms_before"] and f["rms_before"] - f["rms_after"] >= STRONG_GAP_DB
            and (f["stays"] >= STRONG_STAYS or f["spots"] - f["stays"] >= STRONG_PAUSES))


def said(src: str, fits: dict[str, dict | None], pauses: dict[str, dict | None], ch: dict | None, holds: Any) -> dict | None:
    """What may be said of one receiver from its three tests: {"agree": the tests that say it, "found": where its
    signal fits or None}, or None: nothing. holds(place): live positions get no worse with it there."""
    a, b = fits.get(src), pauses.get(src)
    place, tests = None, []
    if a and b:
        xa, xb = a["found"], b["found"]
        if math.dist((xa["x_m"], xa["y_m"]), (xb["x_m"], xb["y_m"])) <= AGREE_M:
            place, tests = {**xa, "x_m": round((xa["x_m"] + xb["x_m"]) / 2, 2), "y_m": round((xa["y_m"] + xb["y_m"]) / 2, 2)}, ["fits", "pauses"]
        elif ch:
            return {"agree": ["changed", "fits", "pauses"], "found": None}      # all three doubt it; where, they don't agree
    elif a or b:
        name, f, other = ("fits", a, pauses) if a else ("pauses", b, fits)
        if ch or (very_strong(f) and src not in other):       # in `other`: it looked, and did not say so
            place, tests = f["found"], [name]
    if place is not None and not holds(place):
        place, tests = None, []
    if ch and (tests or (min(ch["pairs_before"], ch["pairs_after"]) >= STRONG_PAIRS and abs(ch["step_db"]) >= STRONG_STEP)):
        tests = ["changed", *tests]
    return {"agree": tests, "found": place} if tests else None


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
          site: Any = None, *, kind: str = "visits", excluded: frozenset[str] = frozenset(),
          cleans: frozenset[str] = frozenset(), innermost: bool = False) -> dict[str, Any]:
    """Every receiver two of the three tests doubt, or one very strongly: {"radios": [{"source", "name", "kind" (KINDS),
    "agree" (the tests that said it), "placed", "found" (where its signal fits, or None), "since" (changed between, or
    None), "live" (fabric_judge.compared with it there, or None), "tests": each test's own numbers}], "doubted": every
    source any test doubts, "spots": {"runs", "pauses", "points"}}. cal_points: calibration's; rooms: the fabric's
    geometry; run_points: the robovac's points in calibration and its runs' kept stops; pause_points: all the Beacon
    program's readings (vacuum_findings.beacon_points); cleans: the program's cleans that added points; site: the
    solver's inputs (heldout.SpatialSite), None: no place test; innermost: rooms named by positioning_innermost_room
    (fabric_judge.rooms). Pure."""
    from .vacuum_findings import readings_beside  # noqa: PLC0415
    from .vacuum_use import owner_of  # noqa: PLC0415
    rooms = rooms or {}
    raw = [p for p in cal_points or () if isinstance(p, dict) and is_owner_point(p.get("label"))]
    runs = [p for p in run_points or () if isinstance(p, dict) and is_robot_point(p.get("label"))]
    pause_points = list(pause_points or [])
    beside = readings_beside(cal_points, pause_points)                # each spot once, where the two are read together
    robot = runs + beside
    names = {str(r.get("source")): str(r["name"]) for p in [*(cal_points or ()), *robot] if isinstance(p, dict)
             for r in p.get("scanner_readings") or () if isinstance(r, dict) and r.get("name") and r["name"] != r.get("source")}
    at = fj.rooms(rooms, innermost)
    fits: dict[str, dict | None] = {}
    pauses: dict[str, dict | None] = {}
    if site is not None:
        program = set(cleans) | {str(p["outing"]) for p in pause_points if p.get("outing")}
        fits = fits_elsewhere(rm.visits(raw + [p for p in runs if owner_of(p) not in program], excluded), site, rooms, at)
        pauses = fits_elsewhere([v for v in rm.visits(pause_points, excluded) if v["robot"]], site, rooms, at)
    # A beacon's stay at a spot is one look at it, not fifty; each day's apart, as a step is dated by them.
    days: dict[str, list[dict]] = {}
    for p in raw:
        days.setdefault(str(p.get("collected_at") or "")[:10], []).append(p)
    ats = {str(s): a for s, pos in (positions or {}).items() if (a := receiver_at(pos)) is not None}
    moved = changed([p for d in days.values() for p in rm.merged(d)], robot, ats)

    kw = {"readings": beside, "kinds": (kind,), "excluded": excluded}
    now: list[dict] = []                                              # as it is, worked out once, when a place is asked about
    live: dict[str, dict | None] = {}

    def holds(src: str, place: dict) -> bool:
        """Live positions are no worse with the receiver there: the sets with spots enough to say so, together no
        worse, and neither by more than the test's own noise."""
        if not now:
            now.append(fj.judge(cal_points, site, at, **kw))
        if fj.deciding(now[0]) is None:
            return False
        then = fj.judge(cal_points, fj.moved_receivers(site, {src: place}), at, **kw)
        up = [then[s][kind]["loss"] - now[0][s][kind]["loss"] for s, least in (("own", fj.OWN_MIN), ("robot", fj.ROBOT_MIN))
              if now[0][s][kind]["spots"] >= least]
        live[src] = fj.compared(now[0], then, kind)
        return sum(up) <= 0 and max(up) <= fj.MARGIN / 2
    doubted = sorted({k for t in (fits, pauses) for k, f in t.items() if f} | set(moved))
    out = []
    for src in doubted:
        v = said(src, fits, pauses, moved.get(src), lambda place, src=src: holds(src, place))
        if v is None:
            continue
        found = v["found"]
        pos = (positions or {}).get(src) or {}
        placed = ({"x_m": round(float(pos["x_m"]), 2), "y_m": round(float(pos["y_m"]), 2), "floor_id": pos.get("floor_id"),
                   "room": at(float(pos["x_m"]), float(pos["y_m"]), str(pos.get("floor_id") or ""))}
                  if isinstance(pos.get("x_m"), (int, float)) and isinstance(pos.get("y_m"), (int, float)) else None)
        if found and placed:
            found = {**found, "room": at(found["x_m"], found["y_m"], found["floor_id"]),
                     "distance_m": round(math.dist((found["x_m"], found["y_m"]), (placed["x_m"], placed["y_m"])), 1)}
        ch = moved.get(src) if "changed" in v["agree"] else None
        out.append({"source": src, "name": names.get(src) or src, "kind": "misplaced" if found else "changed",
                    "agree": v["agree"], "placed": placed, "found": found, "since": ch["since"] if ch else None,
                    "live": live.get(src) if found else None,
                    "tests": {"fits": fits.get(src), "pauses": pauses.get(src), "changed": moved.get(src)}})
    return {"radios": out, "doubted": doubted, "spots": {"runs": len(runs), "pauses": len(pause_points), "points": len(raw)}}
