# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Lofts in a LiDAR room scan (the owner's ask, 2026-12-21: an open-plan living room and kitchen with two lofts over it,
"identifying the two lofts in that space ... build that intelligence").

Pure: no Home Assistant, nothing written. It reads the heights a RoomPlan scan keeps (roomplan_import's "scan3d": every
wall's foot, top and top profile, each floor surface's height, each object's base and kind, the scan's room labels, all
in the scan's own plan metres and in metres above the scan's main floor) and SUGGESTS:

  lofts   each raised level it can outline: its outline, its floor's height over the main floor, its open edges (and
          whether a railing was seen along each), the scan's room label nearest it, how sure it is and why
  rises   how high the room below rises where no loft covers it (its tall walls), for its "Rises to"
  hints   a raised level the scan suggests but can't outline (stepped wall heights only, a railing with nothing to say
          which side the loft is on): a level, never a shape

Evidence, strongest first (its weight in W):
  raised floor   a floor surface (iOS 17) at least LEVEL_MIN over the main floor           -> the outline, the level
  railing        a raised "wall" (foot >= RAISED_MIN) no taller than RAIL_MAX_H: the rail,  -> an open edge, the level
                 or seen from below the fascia under it with the rail on top
  raised wall    a wall standing on something raised (foot >= RAISED_MIN)                    -> the level, which side
  raised door    a door whose foot is >= RAISED_MIN                                          -> the level
  furniture      a bed, sofa, chair or table standing >= OBJ_MIN up                           -> the level, which side
  stairs         rising 1.8 to 4.5 m                                                          -> support for a level only
  wall heights   the main floor's walls in a low group (under a loft) and a tall one (the     -> which side; rises
                 open part)
Kitchen cabinets, TVs and windows are never evidence (cabinets and TVs hang high; clerestory windows sit high).

Conservative: no loft rather than a wrong one. A level needs a railing, a raised wall, door or floor (furniture alone is
not enough), and a loft needs an outline from its own floor or from a railing with something saying which side of it
the loft is on; anything less is a hint. Heights are measured from the scan's own main floor (main_floor_y): a RoomPlan
scan's zero is the phone's height where it started, never the floor.

Ported from the research prototype (detect_lofts.py, 2026-12-21), checked on synthetic scans of an open-plan room with
two lofts (railings seen from below, walked onto, wall heights only) and on five real scans with no loft.
"""
from __future__ import annotations

import math
from typing import Any

RAISED_MIN = 1.6        # a wall's or door's foot this far up stands on something raised (not a counter, not a step)
LEVEL_MIN = 1.8         # a loft's floor is at least head height over the floor below
RAIL_MAX_H = 1.6        # a raised "wall" no taller than this is a railing (with its fascia), not a wall
RAIL_H = 1.0            # a railing's height over its floor (Live Aboard's RAIL_H)
OBJ_MIN = 1.9           # furniture this high stands on something
TALL_GAP = 0.9          # a main-floor wall this much taller than the low group is double-height
TALL_MIN = 3.4          # ...and at least this tall
LEVEL_GAP = 0.35        # two level estimates further apart are different levels
FOOT_GAP = 0.25         # wall feet further apart than this stand on different floors (main_floor_y)
ON_FLOOR = 0.3          # a wall whose foot is this near the main floor stands on it
JOIN = 1.5              # evidence closer than this on the plan belongs to one loft
STEP = 0.25             # the finder's sampling step along a wall or an edge, and its tolerance for "on it"
SPAN_TOL = 0.3          # a wall reaching this near a railing's end is within its span (the 0.3 m "touching" of the edges)
ALONG_TALL = 2 * STEP   # a cut with a tall wall along its edges for more than a corner's touch (one sample) takes in the open part
MIN_AREA_M2 = 1.5       # an outline smaller than this is no loft
W = {"raised_floor": 5.0, "railing": 3.0, "raised_wall": 3.0, "raised_door": 2.0, "furniture": 2.0, "stairs": 2.0}
LOFT_FURNITURE = frozenset({"bed", "sofa", "chair", "table"})
HARD = frozenset({"railing", "raised_wall", "raised_floor", "raised_door"})   # what a level needs, at least W 3 of it
# The words a loft's evidence is said in (the panel says each in its language, views/scan_lofts.js).
EVIDENCE = ("raised_floor", "railing", "raised_wall", "raised_door", "furniture", "stairs", "wall_heights")


# ── The main floor ──────────────────────────────────────────────────────────────────────────────────────────────────
def main_floor_y(walls: list[tuple[float, float, float]], floor_ys: list[float]) -> float | None:
    """Where the scan's main floor is (world Y): the lowest height most of its wall length stands on, `walls` as (foot,
    top, length); a floor surface within ON_FLOOR of it confirms it (their mean). The lowest floor surface with no wall
    to go on; None with neither."""
    tall = [(f, ln, None) for f, t, ln in walls if t - f > RAIL_MAX_H and ln > 0]
    if tall:
        feet = _groups(tall, FOOT_GAP)
        total = sum(ln for _f, _t, ln in walls if ln > 0)
        base_g = next((g for g in feet if sum(v[1] for v in g) >= 0.15 * total), feet[0])
        base = _wmean(base_g)
    elif walls:
        base = min(f for f, _t, _ln in walls)
    elif floor_ys:
        return min(floor_ys)
    else:
        return None
    low = [y for y in floor_ys if abs(y - base) < ON_FLOOR]
    return sum(low) / len(low) if low else base


# ── Plan geometry ───────────────────────────────────────────────────────────────────────────────────────────────────
def area(P: list) -> float:
    return abs(sum(P[i][0] * P[i - 1][1] - P[i - 1][0] * P[i][1] for i in range(len(P)))) / 2


def _centroid(P: list) -> tuple[float, float]:
    return (sum(p[0] for p in P) / len(P), sum(p[1] for p in P) / len(P))


def inside(pt, P: list) -> bool:
    x, y, c = pt[0], pt[1], False
    for (x0, y0), (x1, y1) in zip(P, P[1:] + P[:1]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            c = not c
    return c


def _side(pt, a, b) -> float:
    return (b[0] - a[0]) * (pt[1] - a[1]) - (b[1] - a[1]) * (pt[0] - a[0])


def _clip(P: list, a, b, keep: int) -> list:
    """Sutherland-Hodgman: the part of polygon P on side `keep` (+1 / -1) of the line a-b."""
    out = []
    for i in range(len(P)):
        cur, prev = P[i], P[i - 1]
        sc, sp = keep * _side(cur, a, b), keep * _side(prev, a, b)
        if sc >= 0:
            if sp < 0:
                out.append(_cross(prev, cur, sp, sc))
            out.append(cur)
        elif sp >= 0:
            out.append(_cross(prev, cur, sp, sc))
    return out


def _cross(p, q, sp: float, sq: float) -> tuple[float, float]:
    t = sp / (sp - sq)
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)


def _seg(g) -> bool:
    return isinstance(g, tuple) and len(g) == 2 and isinstance(g[0], tuple)


def _samples(g, step: float = 0.25) -> list[tuple[float, float]]:
    """Points along a segment ((a, b)), round a polygon ([...]: and its centre), or a point."""
    if _seg(g):
        (ax, ay), (bx, by) = g
        n = max(1, int(math.hypot(bx - ax, by - ay) / step))
        return [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n + 1)]
    if isinstance(g, list):
        pts: list[tuple[float, float]] = []
        for p, q in zip(g, g[1:] + g[:1]):
            pts += _samples((p, q), step)
        return pts + [_centroid(g)]
    return [g]


def _gap(g1, g2) -> float:
    """How far apart two pieces of evidence are on the plan (0 when one lies inside the other)."""
    s1, s2 = _samples(g1), _samples(g2)
    if (isinstance(g1, list) and any(inside(p, g1) for p in s2)) or (isinstance(g2, list) and any(inside(p, g2) for p in s1)):
        return 0.0
    return min(math.hypot(p[0] - q[0], p[1] - q[1]) for p in s1 for q in s2)


def _hull(pts: list) -> list:
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def half(seq):
        h: list = []
        for p in seq:
            while len(h) >= 2 and _side(p, h[-2], h[-1]) <= 0:
                h.pop()
            h.append(p)
        return h
    lo, up = half(pts), half(pts[::-1])
    return lo[:-1] + up[:-1]


def _groups(vals: list, gap_m: float) -> list[list]:
    """1-D clusters of (value, weight, item), split where consecutive values are more than gap_m apart."""
    vals = sorted(vals, key=lambda v: v[0])
    out, cur = [], []
    for v in vals:
        if cur and v[0] - cur[-1][0] > gap_m:
            out.append(cur)
            cur = []
        cur.append(v)
    return out + ([cur] if cur else [])


def _wmean(g: list) -> float:
    w = sum(v[1] for v in g) or 1.0
    return sum(v[0] * v[1] for v in g) / w


def _wmedian(g: list) -> float:
    """The value half the weight lies under (a typical height of a group of walls, by their length, not its one peak)."""
    vals = sorted(g, key=lambda v: v[0])
    half, acc = sum(v[1] for v in vals) / 2, 0.0
    for v in vals:
        acc += v[1]
        if acc >= half:
            return v[0]
    return vals[-1][0]


def _seg_dist(p, a, b) -> float:
    """How far point p is from the segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _pt(p) -> tuple[float, float]:
    return (float(p[0]), float(p[1]))


def _r2(p) -> list[float]:
    return [round(p[0], 2), round(p[1], 2)]


# ── The finder ──────────────────────────────────────────────────────────────────────────────────────────────────────
def find_lofts(scan3d: dict[str, Any] | None) -> dict[str, Any]:
    """The lofts, the room's rise and the hints in one scan (roomplan_import's scan3d). Scan metres, heights above its
    main floor:
      lofts   [{outline_m, floor_m, open_edges [{a_m, b_m, railing_seen}], over (the scan's room label nearest it, or
              None), confidence ("high": its own floor scanned; "medium": cut from the room along its railings),
              evidence [EVIDENCE words], area_m2}]
      rises   {to_m, outline_m (the room on the main floor), open_area_m2 (what the lofts leave of it)} or None
      hints   [{level_m, why: "wall_heights" | "no_outline" | "side_unknown" | "outline_unsure"}]
      normal_top_m, stairs [{outline_m, rises_m}]
    Nothing at all for a scan with no walls."""
    out: dict[str, Any] = {"lofts": [], "rises": None, "hints": [], "normal_top_m": None, "stairs": []}
    s3 = scan3d if isinstance(scan3d, dict) else {}
    walls = []
    for w in s3.get("walls") or []:
        try:
            a, b = _pt(w["a_m"]), _pt(w["b_m"])
            foot, top = float(w["foot_m"]), float(w["top_m"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        if ln > 0 and top > foot:
            walls.append({"a": a, "b": b, "len": ln, "foot": foot, "top": top, "profile": w.get("profile") or []})
    if not walls:
        return out
    floors = []
    for f in s3.get("floors") or []:
        try:
            P, y = [_pt(p) for p in f["points_m"]], float(f["height_m"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if len(P) >= 3:
            floors.append((P, y))

    # 1. The room on the main floor: its largest floor surface, else the hull of the walls standing on it.
    on_base = [w for w in walls if abs(w["foot"]) < ON_FLOOR]
    low_floors = [P for P, y in floors if abs(y) < ON_FLOOR]
    room = max(low_floors, key=area, default=None) or _hull([p for w in on_base for p in (w["a"], w["b"])])
    if room is not None and len(room) < 3:
        room = None

    # 2. The main floor's walls by height: a low group (under a loft) and a tall one (the double-height part).
    tops = _groups([(w["top"], w["len"], w) for w in on_base if w["top"] > 1.9], TALL_GAP)
    low_top = tall_top = None
    tall = [v for g in tops if _wmean(g) >= TALL_MIN for v in g]      # every group of a double height, as one
    if len(tops) >= 2 and _wmean(tops[0]) < TALL_MIN and _wmean(tops[-1]) - _wmean(tops[0]) >= TALL_GAP and tall:
        low_top, tall_top = _wmean(tops[0]), _wmedian(tall)
        for v in tops[0]:
            v[2]["role"] = "low"
        for v in tall:
            v[2]["role"] = "tall"
    elif tall:
        tall_top = _wmedian(tall)
        for v in tall:
            v[2]["role"] = "tall"
    elif tops:
        low_top = _wmean(tops[0])                         # one ordinary height: nothing stepped
    out["normal_top_m"] = round(low_top, 2) if low_top is not None else None

    # 3. Raised evidence: {lvl (its level estimate), w, kind, g (plan geometry)}.
    ev: list[dict[str, Any]] = []
    for w in walls:
        f, h = w["foot"], w["top"] - w["foot"]
        if f < RAISED_MIN:
            continue
        if h <= RAIL_MAX_H:   # a railing seen from the loft stands on it; seen from below, the fascia hangs under it
            ev.append({"lvl": f if h <= RAIL_H + 0.15 else w["top"] - RAIL_H, "w": W["railing"], "kind": "railing", "g": (w["a"], w["b"])})
        else:
            ev.append({"lvl": f, "w": W["raised_wall"], "kind": "raised_wall", "g": (w["a"], w["b"])})
    for P, y in floors:
        if y >= LEVEL_MIN:
            ev.append({"lvl": y, "w": W["raised_floor"], "kind": "raised_floor", "g": P})
    for d in s3.get("doors") or []:
        try:
            a, b, foot = _pt(d["a_m"]), _pt(d["b_m"]), float(d["foot_m"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if foot >= RAISED_MIN:
            ev.append({"lvl": foot, "w": W["raised_door"], "kind": "raised_door", "g": (a, b)})
    for o in s3.get("objects") or []:
        try:
            fp, foot, h, cat = [_pt(p) for p in o["points_m"]], float(o["base_m"]), float(o["height_m"]), str(o.get("category") or "")
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if len(fp) < 3:
            continue
        if cat == "stairs":
            out["stairs"].append({"outline_m": [_r2(p) for p in fp], "rises_m": round(h, 2)})
            if LEVEL_MIN <= h <= 4.5:
                ev.append({"lvl": foot + h, "w": W["stairs"], "kind": "stairs", "g": fp, "support": True})
        elif cat in LOFT_FURNITURE and foot >= OBJ_MIN:
            ev.append({"lvl": foot, "w": W["furniture"], "kind": "furniture", "g": fp})

    # 4. Levels: clusters of estimates; a level needs a railing, a raised wall, door or floor (never furniture alone).
    levels = []
    for g in _groups([(e["lvl"], e["w"], e) for e in ev], LEVEL_GAP):
        items = [v[2] for v in g]
        hard = [e for e in items if e["kind"] in HARD]
        if not hard or sum(e["w"] for e in hard) < 3.0:
            continue
        lvl = _wmean([(e["lvl"], e["w"]) for e in hard])
        if lvl >= LEVEL_MIN:
            levels.append((lvl, [e for e in items if not e.get("support")]))

    # 5. Lofts: at each level, the evidence joined on the plan; each group is one loft.
    found = []
    for lvl, items in levels:
        parent = list(range(len(items)))

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if _gap(items[i]["g"], items[j]["g"]) <= JOIN:
                    parent[root(i)] = root(j)
        comps: dict[int, list] = {}
        for i in range(len(items)):
            comps.setdefault(root(i), []).append(items[i])
        rails_here = [e for e in items if e["kind"] == "railing"]
        for comp in comps.values():
            lf = _outline(comp, lvl, room, on_base, rails_here)
            if lf.get("why"):
                out["hints"].append({"level_m": round(lvl, 2), "why": lf["why"]})
            else:
                found.append(lf)

    # 6. No loft, but the walls step from low to tall: a loft is likely over the low walls; said, never drawn.
    if not found and low_top is not None and tall_top is not None:
        out["hints"].append({"level_m": round(low_top + 0.3, 2), "why": "wall_heights"})   # the underside plus a floor

    # 7. Each loft named by the scan's room label nearest it; the double-height part is what the lofts leave.
    secs = []
    for s in s3.get("sections") or []:
        try:
            secs.append((str(s["label"]), _pt(s["center_m"])))
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    for lf in found:
        c = _centroid(lf["outline"])
        lf["over"] = min(secs, key=lambda s: math.hypot(s[1][0] - c[0], s[1][1] - c[1]))[0] if secs else None
    if tall_top is not None and room:
        out["rises"] = {"to_m": round(tall_top, 2), "outline_m": [_r2(p) for p in room],
                        "open_area_m2": round(max(0.0, area(room) - sum(area(lf["outline"]) for lf in found)), 1)}
    out["lofts"] = [{"outline_m": [_r2(p) for p in lf["outline"]], "floor_m": round(lf["lvl"], 2), "open_edges": lf["edges"],
                     "over": lf.get("over"), "confidence": lf["confidence"], "evidence": lf["evidence"],
                     "area_m2": round(area(lf["outline"]), 1)} for lf in found]
    return out


def _across(p, g) -> float | None:
    """How far point p is from the railing g's line, where p lies within its span (ends included); None outside it."""
    (ax, ay), (bx, by) = g
    L = math.hypot(bx - ax, by - ay) or 1.0
    ux, uy = (bx - ax) / L, (by - ay) / L
    t = (p[0] - ax) * ux + (p[1] - ay) * uy
    return abs((p[0] - ax) * uy - (p[1] - ay) * ux) if -SPAN_TOL <= t <= L + SPAN_TOL else None


def _belongs(p, r: dict, level_rails: list) -> bool:
    """Whether a main-floor wall's point is evidence for railing r: within r's span, and no other railing of the same
    level, whose span holds it too, is nearer (each point speaks for the railing it stands along or behind, never for
    a loft further off)."""
    d = _across(p, r["g"])
    if d is None:
        return False
    return not any(o is not r and (e := _across(p, o["g"])) is not None and e < d for o in level_rails)


def _outline(comp: list, lvl: float, room: list | None, on_base: list, level_rails: list | None = None) -> dict[str, Any]:
    """One loft's outline and open edges from its evidence; {"why"} instead where it can't be drawn (a hint).
    `level_rails`: every railing at its level, its own and other lofts'."""
    kinds = {e["kind"] for e in comp}
    if {"low", "tall"} <= {w.get("role") for w in on_base}:
        kinds.add("wall_heights")
    evidence = [k for k in EVIDENCE if k in kinds]
    floors = [e["g"] for e in comp if e["kind"] == "raised_floor"]
    rails = [e for e in comp if e["kind"] == "railing"]
    if floors:                                            # the loft's own floor was scanned: it is the outline
        P = max(floors, key=area) if len(floors) == 1 else _hull([p for F in floors for p in F])
        conf = "high"
    elif rails and room:                                  # the room cut along each railing, the loft's side kept
        P = list(room)
        for r in rails:
            a, b = r["g"]
            score = {+1: 0.0, -1: 0.0}
            for e in comp:                                # the loft's own walls, doors and furniture are on its side
                if e["kind"] == "railing":
                    continue
                pts = _samples(e["g"], 0.5)
                for p in pts:
                    s = _side(p, a, b)
                    if abs(s) > 0.05:
                        score[1 if s > 0 else -1] += e["w"] / len(pts)
            for w in on_base:                             # its low walls are under it, its tall ones face the open part
                if w.get("role") not in ("low", "tall"):
                    continue
                for p in _samples((w["a"], w["b"]), STEP):
                    s = _side(p, a, b)
                    if abs(s) > 0.05 and _belongs(p, r, level_rails or rails):
                        score[1 if s > 0 else -1] += (1 if w["role"] == "low" else -1) * STEP
            if abs(score[1] - score[-1]) < 0.5:           # nothing says which side: no loft, a hint
                return {"why": "side_unknown"}
            Q = _clip(P, a, b, 1 if score[1] > score[-1] else -1)
            if len(Q) >= 3:
                P = Q
        conf = "medium"
        # A cut that still holds another loft's railing, or runs along tall walls (the open part), is not one loft.
        others = [r for r in level_rails or [] if r not in rails]
        if len(P) >= 3 and any(inside(m, P) and min(_seg_dist(m, p, q) for p, q in zip(P, P[1:] + P[:1])) > STEP
                               for r in others for m in [((r["g"][0][0] + r["g"][1][0]) / 2, (r["g"][0][1] + r["g"][1][1]) / 2)]):
            return {"why": "outline_unsure"}
        if len(P) >= 3:
            along = max((sum(STEP for p in _samples((w["a"], w["b"]), STEP) if min(_seg_dist(p, a, b) for a, b in zip(P, P[1:] + P[:1])) < STEP)
                         for w in on_base if w.get("role") == "tall"), default=0.0)    # each wall's own stretch along it
            if along >= ALONG_TALL:
                return {"why": "outline_unsure"}
    else:
        return {"why": "no_outline"}
    if len(P) < 3 or area(P) < MIN_AREA_M2:
        return {"why": "no_outline"}
    # Its open edges: outline edges not along a main-floor wall; a railing seen where one lies along it.
    edges = []
    for p, q in zip(P, P[1:] + P[:1]):
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 0.3:
            continue
        mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        if any(_gap(mid, (w["a"], w["b"])) < 0.25 for w in on_base) or \
                any(_gap(mid, e["g"]) < 0.25 for e in comp if e["kind"] == "raised_wall"):
            continue                                      # along a wall of the room below, or one of its own
        edges.append({"a_m": _r2(p), "b_m": _r2(q), "railing_seen": any(_gap(mid, r["g"]) < 0.3 for r in rails)})
    return {"outline": P, "lvl": lvl, "edges": edges, "confidence": conf, "evidence": evidence}
