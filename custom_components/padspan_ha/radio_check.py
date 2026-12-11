# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""I think this radio is incorrectly placed: receivers worked out in the background (pure; no Home Assistant).

The owner, 2026-12-11: "in the background builds for a 'i think this radio is incorrectly placed', and some actions
around that too. This requires some smart calculations, dig deep", and "make sure none of this creates fabric issues";
the design approved by form. Three tests, each on its own evidence; a receiver is named only when two agree, or one is
very strong (STRONG_RMS, STRONG_PAIRS):

  fits     where its signal fits best (vacuum_findings.find_mistakes) over the robot's room location points AND the
           calibration points that are not the robot's, each kind of sender (the owner's phone, a pinned beacon, the
           robot's tag) with its own 1 m level and height, the walls drawn between taking their attenuation off: its
           placed spot clearly beaten by one more than FAR_M away or in another room.
  pauses   the same, over the Beacon program's pauses alone (the robot exactly placed, 90 s each): evidence apart from
           "fits", so two agreeing is two looks, not one counted twice. Never "another floor": the robot reads one floor,
           and split levels make a receiver on the next one sound like its own (the owner's house, 2026-12-11).
  changed  the same spot read twice: an older calibration point and a robot spot within NEAR_M of it, read later.
           Per receiver, its reading against the median of the others both times (median-centred: another sender and
           its power cancel). A phone at 1 m and the tag at the floor see some receivers differently all the time; that
           is no change. So a receiver is "changed" only where that difference STEPS at a date: the pairs whose point
           is older than the step disagree by STEP_DB or more with the pairs whose point is newer, each side with
           CHANGED_PAIRS pairs or more. A pair counts for a receiver only where the OTHER receivers agree it is one spot
           read twice (their changes under QUIET_DB). Then it was moved, swapped or re-powered between the newest point
           before the step and the oldest after it.

The fabric's own rule (calibration_store._readings_to_map): what positioning matches is the readings' SHAPE, so a
receiver that changed after points were taken makes every older point near it look wrong. Cleanup (vacuum_findings
cleanup_points) asks this first, so good points are never blamed for a radio.

Nothing here changes anything: the actions are the card's, each by the owner's press (ws_radio_check.py).
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any

from . import vacuum_findings as vf
from .calibration_store import is_beacon_auto_point, is_robot_point

NEAR_M = 1.0                 # "the same spot": a robot spot this near a calibration point
STEP_DB = 6.0                # a receiver's centred reading stepped by this much at a date
CHANGED_PAIRS = 3            # pairs on each side of the step, at least
STEP_GAP_S = 86400.0         # a step falls between two calibration sessions: the points either side a day apart or more
QUIET_DB = 2.5               # the other receivers' own steps stay under this (median): only that one changed
MIN_SHARED = 4               # receivers a pair must share (the median needs company)
AGREE_M = 2.5                # "fits" and "pauses" agree: their best spots this near each other
STRONG_RMS = 0.5             # a test alone is very strong: its best spot's residual at most this share of the placed
STRONG_SPOTS = 2 * vf.MIN_SPOTS    # ...over this many spots or more
STRONG_PAIRS = 2 * CHANGED_PAIRS   # "changed" alone: this many pairs each side...
STRONG_STEP = 1.5 * STEP_DB        # ...and this big a step
KINDS = ("misplaced", "other_floor", "changed")


def _ts(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _fp(p: dict) -> dict[str, float]:
    out = {}
    for r in p.get("scanner_readings") or ():
        v = vf._rssi(r) if isinstance(r, dict) else None
        if v is not None and r.get("source"):
            out[str(r["source"])] = v
    return out


def sender(p: dict) -> str:
    """Which kind of sender a point's readings came from: the robot's tag, a pinned beacon's [auto] or the owner's."""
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


def _strong_fit(f: dict) -> bool:
    rb, ra = f.get("rms_before"), f.get("rms_after")
    return (f.get("kind") == "moved" and isinstance(rb, (int, float)) and isinstance(ra, (int, float))
            and ra <= STRONG_RMS * rb and int(f.get("spots") or 0) >= STRONG_SPOTS)


def check(cal_points: list[dict], positions: dict, rooms: dict | None, walls: list[dict] | None,
          run_points: list[dict], pause_points: list[dict]) -> dict[str, Any]:
    """Every receiver the three tests name: {"radios": [{"source", "name", "kind" (KINDS), "strong", "agree" (the
    tests that said it), "placed", "found" (where it fits, or None), "since" (changed between, or None), "tests": each
    test's own numbers}], "spots": {"runs", "pauses", "points"}}. cal_points: calibration's; run_points: the room runs'
    robot points and kept stops; pause_points: the Beacon program's readings (vacuum_findings.beacon_points). Pure."""
    rooms = rooms or {}
    mine = [p for p in cal_points or () if isinstance(p, dict) and not is_robot_point(p.get("label"))]
    runs = [p for p in run_points or () if isinstance(p, dict) and is_robot_point(p.get("label"))]
    fits = {f["source"]: f for f in vf.find_mistakes(runs, positions, rooms, owner=mine, walls=walls)["findings"]} \
        if (runs or mine) else {}
    pauses = {f["source"]: f for f in vf.find_mistakes(pause_points or [], positions, rooms, walls=walls)["findings"]} \
        if pause_points else {}
    moved = changed(mine, runs + list(pause_points or []))
    # "Another floor" from the robot's readings alone is never a word (the owner, 2026-12-11, of two receivers his
    # split levels and open stair made the robot hear as main-floor ones: "Both placed right"): the robot reads one
    # floor; only the fit over the owner's own points, which stand on every floor, can say it.
    pauses = {k: f for k, f in pauses.items() if f.get("kind") != "other_floor"}
    out = []
    for src in sorted(set(fits) | set(pauses) | set(moved)):
        fa, fp, ch = fits.get(src), pauses.get(src), moved.get(src)
        agree, kind, found, strong = [], None, None, False
        if fa and fp and fa["kind"] == fp["kind"] == "moved" and fa.get("found", {}).get("floor_id") == fp.get("found", {}).get("floor_id") \
                and math.dist((fa["found"]["x_m"], fa["found"]["y_m"]), (fp["found"]["x_m"], fp["found"]["y_m"])) <= AGREE_M:
            agree += ["fits", "pauses"]
            kind = "misplaced"
            found = {**fa["found"], "x_m": round((fa["found"]["x_m"] + fp["found"]["x_m"]) / 2, 2),
                     "y_m": round((fa["found"]["y_m"] + fp["found"]["y_m"]) / 2, 2)}
        elif fa and fp and fa["kind"] == fp["kind"] == "other_floor":
            agree += ["fits", "pauses"]
            kind, found = "other_floor", fa.get("found")
        else:
            for name, f in (("fits", fa), ("pauses", fp)):
                if kind is None and f and _strong_fit(f):
                    kind, found, strong = "misplaced", f.get("found"), True
                    agree.append(name)
        if ch:
            if kind is not None:
                agree.append("changed")                    # and it changed at a date: both said
            else:
                # The fits' own word when one has it (placed elsewhere, on another floor), with the date as evidence;
                # "changed" only when the step stands alone, and then only very strong.
                f = fa or fp
                very = ch["pairs_before"] >= STRONG_PAIRS and ch["pairs_after"] >= STRONG_PAIRS and abs(ch["step_db"]) >= STRONG_STEP
                if f is not None:
                    kind = "other_floor" if f["kind"] == "other_floor" else "misplaced"
                    found = f.get("found")
                    agree += ["changed", "fits" if fa else "pauses"]
                elif very:
                    kind, strong = "changed", True
                    agree.append("changed")
        if kind is None:
            continue
        any_f = fa or fp or {}
        pos = (positions or {}).get(src) or {}
        placed = any_f.get("placed") or ({"x_m": pos.get("x_m"), "y_m": pos.get("y_m"), "floor_id": pos.get("floor_id"),
                                          "room": vf.room_at(rooms, str(pos.get("floor_id") or ""), float(pos["x_m"]), float(pos["y_m"]))}
                                         if isinstance(pos.get("x_m"), (int, float)) and isinstance(pos.get("y_m"), (int, float)) else None)
        out.append({"source": src, "name": any_f.get("name") or src, "kind": kind, "strong": strong or len(set(agree)) >= 2,
                    "agree": sorted(set(agree)), "placed": placed, "found": found,
                    "since": ch["since"] if ch else None,
                    "tests": {"fits": fa, "pauses": fp, "changed": ch}})
    return {"radios": out, "spots": {"runs": len(runs), "pauses": len(pause_points or []), "points": len(mine)}}
