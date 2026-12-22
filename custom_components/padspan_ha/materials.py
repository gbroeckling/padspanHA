# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""What walls are made of, and what each kind costs a signal in this house (pure: no Home Assistant object, no I/O, no
clock).

A wall (an rf_barriers_m entry) keeps its own attenuation_dbm; its material word only says what the panel offers for a
new one and which class it is in. WALLS is the house palette, each word with the dB a new wall of it starts at and
where that number comes from: a measurement, a vendor table, an inference from one, or PadSpan's own number.

Each house can learn a correction per CLASS, never per wall (a fit of every wall's own loss has too many unknowns for
a house's readings; the research groups them): with positioning_wall_materials on, fabric_refresh asks learn() on the
calibration points and the robovac's readings, and judge() on spots held out of it (fabric_judge.judge, fold by fold),
and only a correction that is clearly better there is used. It is added to every wall of the class while positions
are solved (corrected()); nothing stored changes, and no calibration point is ever touched.

    reading = level(sender) + offset(receiver) - 10 n log10(distance) - sum over walls crossed of (dB + correction)

A class's correction leans on 0 (the palette's number) with LEAN crossings' worth, stays within CORR_MAX either way,
and is not learnt at all under MIN_ROWS crossings. It never takes the class's lightest wall below nothing nor its
heaviest past MAX_DB (bounds()), so every wall of the class takes exactly its dB plus the correction: what is learnt
is what is used. A wall that takes nothing (open, or set to 0 dB) stays at 0.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
from typing import Any, Callable

from . import radio_model as rm

# word: (dB a new wall of it starts at, at 2.4 GHz; its class; where the number comes from).
WALLS: dict[str, tuple[float, str, str]] = {
    "stud": (3.0, "interior",
             "Interior stud wall, drywall both sides: PadSpan's own pick between two figures, none of them a stud "
             "wall measured at 2.4 GHz. NISTIR 6055's density fit gives about 0.8 dB per 12.7 mm sheet at 1.5 GHz "
             "(two sheets ~1.6 dB, more at 2.4 GHz); iBwave lists a drywall partition at 5.4 dB (vendor table)"),
    "exterior": (8.0, "exterior",
                 "Outside wall, traditional build. Half of ITU-R P.2109-2's median building entry loss for traditional "
                 "buildings at 2.4 GHz (about 15 dB, worked from its Table 1): a whole-building figure, so one wall "
                 "taken as half of it (an inference)"),
    "exterior_efficient": (16.0, "exterior",
                           "Outside wall, thermally efficient (foil-backed insulation, metallised glass) or stucco on "
                           "metal lath. Half of ITU-R P.2109-2's median for thermally efficient buildings (about 31 dB, "
                           "worked from its Table 1; an inference); Tampere (Asp) finds metal-mesh plaster adds much"),
    "brick": (4.0, "masonry",
              "Brick or masonry: PadSpan's own number, kept. iBwave lists lime brick at 4.3 dB (vendor table); "
              "Interline 8-10 dB for 120 mm (vendor table, unverified)"),
    "concrete": (8.0, "masonry",
                 "Concrete: PadSpan's own number, kept. NISTIR 6055's density fit gives about 15 dB for 100 mm "
                 "at 1.5 GHz; iBwave lists heavy concrete at 22.8 dB (vendor table)"),
    "glass": (3.0, "glass",
              "Clear glass: the middle of Interline's 2-4 dB (vendor table, unverified); a patent gives about 1.4 dB "
              "for 6 mm at 2 GHz (USPTO 9949347, unverified)"),
    "glass_low_e": (15.0, "glass",
                    "Low-E or metallised glass: the top of JRC EUR 29775's 10-15 dB over a whole house for one coated "
                    "pane (24 dB in a test chamber; signals go round it); Interline 10-30 dB (vendor table, unverified)"),
    "metal": (12.0, "metal", "Metal (a garage door, a steel door, an appliance wall): PadSpan's own number, kept"),
    "custom": (6.0, "other", "Its own number, set by the owner (6 dB until then)"),
    "open": (0.0, "", "No wall: an open edge"),
}
CLASSES: tuple[str, ...] = ("interior", "exterior", "glass", "masonry", "metal", "other")
LEAN = 10.0          # crossings' worth of no correction (the palette's number) under each class's own
CORR_MAX = 8.0       # dB, either way
MIN_ROWS = 12        # a class crossed fewer times than this learns nothing
ROUNDS = 10          # model, then corrections, in turn: settled well before this
FOLDS = 5
BLOCK_M = 3.0        # spots this close together are in one fold
MAX_DB = 40.0


def wall_class(material: Any) -> str:
    """A wall's class by its material word: "" for an open edge, "other" for a word not in the palette."""
    m = str(material or "").strip().lower()
    return WALLS[m][1] if m in WALLS else "other"


def wall_db(material: Any) -> float | None:
    """The dB a new wall of this word starts at, or None for a word not in the palette."""
    m = str(material or "").strip().lower()
    return WALLS[m][0] if m in WALLS else None


def is_glass(material: Any) -> bool:
    """Drawn as a window in 3D (barrier_kind, live_aboard_house.js barrierKind)."""
    return wall_class(material) == "glass"


def barrier_kind(b: dict) -> str:
    """What the 3D view draws a barrier as (live_aboard_house.js barrierKind): "open", "window" (glass, clear or
    low-E, or named a window), "door" (named a door or gate, or linked to a door sensor) or "wall"."""
    m, n = str(b.get("material") or "").lower(), str(b.get("name") or "")
    if m == "open":
        return "open"
    if is_glass(m) or re.search(r"window", n, re.I):
        return "window"
    if re.search(r"\b(door|gate)\b", n, re.I) or "door" in str(b.get("linked_entity_id") or "").lower():
        return "door"
    return "wall"


def opening_open(entity_id: Any, state: Any, position: Any = None, inverted: bool = False) -> bool | None:
    """Is a door or window open, by the entity linked to it? The panel's openingOpen (views/light_codes.js), the same
    meaning on both sides: a contact sensor is open while "on", and inverted (the barrier's invert_state, the Map's
    Invert: a sensor that reads backwards, "on" meaning shut) flips that; a cover (a garage door opener, a motorised
    window) is open while any part of it is open (its current_position above 0, else its state "open") or while it
    moves, and is never flipped, since it reports its own position. None when the state says neither (unavailable,
    unknown, a lock's word): the caller keeps what it had."""
    if str(entity_id or "").startswith("cover."):
        if state in ("opening", "closing"):
            got = True
        elif isinstance(position, (int, float)) and not isinstance(position, bool) and math.isfinite(position):
            got = position > 0
        else:
            got = True if state == "open" else False if state == "closed" else None
    else:
        got = (state == "on") if state in ("on", "off") else None
    return None if got is None else as_read(entity_id, got, inverted)


def as_read(entity_id: Any, reading: bool, inverted: bool) -> bool:
    """A linked entity's reading (opening_open with inverted False) as one wall takes it: flipped where the wall is
    marked Invert, a cover never. One sensor on several walls is read once and each wall takes it its own way."""
    return reading if str(entity_id or "").startswith("cover.") else reading != bool(inverted)


def _takes(b: dict) -> bool:
    try:
        return float(b.get("attenuation_dbm") or 0.0) > 0.0
    except (TypeError, ValueError):
        return False


def corrected(barriers: list[dict], corr: dict[str, float] | None) -> list[dict]:
    """The walls with each class's correction added to its dB (copies; the ones given are left alone). None or empty:
    the walls as they are. A wall that takes nothing stays at 0; none goes below 0 nor is taken past MAX_DB (one drawn
    past it keeps its own dB at most). A correction learn() made never meets those limits (bounds())."""
    if not corr:
        return barriers
    out = []
    for b in barriers:
        c = corr.get(wall_class(b.get("material"))) if _takes(b) else None
        if c:
            d = float(b["attenuation_dbm"])
            b = {**b, "attenuation_dbm": round(max(0.0, min(max(MAX_DB, d), d + c)), 2)}
        out.append(b)
    return out


def with_corrections(site: Any, corr: dict[str, float] | None) -> Any:
    """The same site (heldout.SpatialSite) with its walls corrected; the site given is left alone."""
    if not corr:
        return site
    s = copy.copy(site)
    s.barriers = corrected(list(site.barriers or ()), corr)
    return s


def bounds(site: Any) -> dict[str, tuple[float, float]]:
    """{class: (lowest, highest) correction} over the walls drawn on the site: CORR_MAX either way, and never so far
    that the class's lightest wall would take less than nothing or its heaviest more than MAX_DB, so corrected() adds
    the correction whole to every wall of the class."""
    out: dict[str, tuple[float, float]] = {}
    for b in site.barriers or ():
        c = wall_class(b.get("material")) if _takes(b) else ""
        if c:
            d = float(b["attenuation_dbm"])
            lo, hi = out.get(c, (-CORR_MAX, CORR_MAX))
            out[c] = (max(lo, -d), min(hi, max(0.0, MAX_DB - d)))
    return out


def crossings(vs: list[dict], site: Any) -> list[dict[str, dict[str, int]]]:
    """Per visit, per receiver on its floor: how many walls of each class lie between them (_barrier_attenuation's own
    test: one crossing per wall). Only walls that take something, and only the rows radio_model.row keeps."""
    from .presence_coordinator import _segments_intersect  # noqa: PLC0415 - _barrier_attenuation's own test
    walls = []
    for b in site.barriers or ():
        cls, pts = (wall_class(b.get("material")) if _takes(b) else ""), b.get("points") or ()
        if cls and len(pts) >= 2:
            walls.append((str(b.get("floor_id") or b.get("map_id") or ""), cls,
                          [(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) for i in range(len(pts) - 1)]))
    out: list[dict[str, dict[str, int]]] = []
    for v in vs:
        per: dict[str, dict[str, int]] = {}
        for src in v["rx"]:
            pos = site.positions.get(src)
            if not pos or pos[2] != v["floor_id"]:
                continue
            k: dict[str, int] = {}
            for fl, cls, segs in walls:
                if fl == v["floor_id"] and any(_segments_intersect(pos[0], pos[1], v["x_m"], v["y_m"], *s) for s in segs):
                    k[cls] = k.get(cls, 0) + 1
            if k:
                per[src] = k
        out.append(per)
    return out


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """a x = b, a small symmetric positive definite system (Gauss-Jordan with pivoting)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        d = m[c][c] or 1e-12
        for r in range(n):
            if r != c:
                f = m[r][c] / d
                if f:
                    m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][n] / (m[i][i] or 1e-12) for i in range(n)]


def learn(vs: list[dict], site: Any, rounds: int = ROUNDS, *, ks: list | None = None,
          tm: list | None = None) -> dict[str, Any]:
    """{"corr": {class: dB}, "rows": {class: crossings}}: each class's correction, learnt with the radio model from these
    visits (radio_model.visits) and the walls drawn on the site. Alternating: the model with the walls as corrected so
    far, then the corrections that best explain what it leaves, leaning on none, each within bounds(). ks, tm: these
    visits' crossings() and radio_model.terms() on this site, when worked out already (judge works them out once)."""
    ks = crossings(vs, site) if ks is None else ks
    rows: dict[str, int] = {}
    for per in ks:
        for k in per.values():
            for c, n in k.items():
                rows[c] = rows.get(c, 0) + n
    free = [c for c in CLASSES if rows.get(c, 0) >= MIN_ROWS]
    corr: dict[str, float] = {}
    if not free:
        return {"corr": {}, "rows": rows}
    tm = rm.terms(vs, site) if tm is None else tm
    lim = bounds(site)
    for _ in range(rounds):
        # The walls as corrected so far: within bounds() a corrected wall takes its drawn dB plus its class's
        # correction, so each reading (radio_model.row puts the drawn walls' loss back) gets the corrections it crosses
        # added, and the geometry is not worked out again.
        tc = [[(src, x, y + sum(corr.get(c, 0.0) * n for c, n in per.get(src, {}).items())) for src, x, y in trs]
              for per, trs in zip(ks, tm)]
        model = rm.solve(rm.cells(vs, tc), site)
        a = [[LEAN if i == j else 0.0 for j in range(len(free))] for i in range(len(free))]
        b = [0.0] * len(free)
        for v, per, trs in zip(vs, ks, tm):
            if not per:
                continue
            lv = model["level"].get(v["sender"], model["house"])
            for src, x, y in trs:
                k = per.get(src)
                fit = model["rx"].get(src)
                if not k or fit is None:
                    continue
                kv = [float(k.get(c, 0)) for c in free]
                # What the model leaves with no correction at all: the reading with the drawn walls' loss put back,
                # less what it expects.
                r0 = y - (lv + fit[0] - 10.0 * fit[1] * x)
                for i in range(len(free)):
                    if kv[i]:
                        b[i] -= v["w"] * kv[i] * r0
                        for j in range(len(free)):
                            a[i][j] += v["w"] * kv[i] * kv[j]
        got = _solve(a, b)
        corr = {c: round(max(lim[c][0], min(lim[c][1], d)), 2) for c, d in zip(free, got)}
    return {"corr": {c: d for c, d in corr.items() if abs(d) >= 0.05}, "rows": rows}


def _learning_visits(points: list[dict], readings: list[dict] | None, excluded: frozenset[str]) -> list[dict]:
    """The calibration's visits and the robovac's readings' (radio_model.visits), outside visits left out."""
    vs = rm.visits(points, excluded) + [v for v in rm.visits(readings or [], excluded) if v["robot"]]
    return [v for v in vs if v["floor_id"] != "__outside__"]


def _fold(v: dict) -> int:
    key = repr((v["floor_id"], math.floor(v["x_m"] / BLOCK_M), math.floor(v["y_m"] / BLOCK_M))).encode()
    return int(hashlib.sha1(key).hexdigest()[:8], 16) % FOLDS


def judge(points: list[dict], site: Any, room_at: Callable[[float, float, str], str], *,
          readings: list[dict] | None = None, excluded: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Is this house better placed with its walls corrected? {"use", "why" ("better", "kept", "too_few", "no_walls"),
    "corr" (learnt from everything, what is used), "rows", "before", "after" ({set: fabric_judge.score})}.

    The spots placed by fabric_judge.judge with the radio model in use (site.kind), the walls as drawn, once (a spot's
    answer there does not depend on its fold); then fold by fold (spots in BLOCK_M squares, FOLDS of them) the same
    spots with the walls as corrected by what was learnt without that fold's spots and without anything within
    fabric_judge.HOLD_M of one. use: clearly better on the deciding set (fabric_judge.MARGIN) and not worse on the
    other."""
    from . import fabric_judge as fj  # noqa: PLC0415
    vs = _learning_visits(points, readings, excluded)
    ks, tm = crossings(vs, site), rm.terms(vs, site)
    every = learn(vs, site, ks=ks, tm=tm)
    out: dict[str, Any] = {"use": False, "why": "no_walls", "corr": every["corr"], "rows": every["rows"],
                           "before": None, "after": None}
    if not every["corr"] and not any(every["rows"].get(c, 0) >= MIN_ROWS for c in CLASSES):
        return out
    folds = [_fold(v) for v in vs]
    every_id = {i for v in vs for i in v["ids"]}
    rows: dict[str, dict[str, list]] = {"before": {"own": [], "robot": []}, "after": {"own": [], "robot": []}}
    tested: dict[int, set[str]] = {}       # fold: the ids of its spots placed with the walls as drawn

    def collect(which: str) -> Callable:
        def each(name: str, t: dict, true_room: str, on: str, got: Any, room: str) -> None:
            if which == "before":
                tested.setdefault(_fold(t), set()).update(t["ids"])
            if got is None:
                rows[which][name].append((None, False if true_room else None))
            else:
                rows[which][name].append((math.dist(got, (t["x_m"], t["y_m"])),
                                          (on == t["floor_id"] and room == true_room) if true_room else None))
        return each

    kw = {"readings": readings, "kinds": (site.kind,), "excluded": excluded}
    fj.judge(points, site, room_at, each=collect("before"), **kw)
    for f, ids in sorted(tested.items()):
        test = [i for i, k in enumerate(folds) if k == f]
        near = {i for i, v in enumerate(vs) if any(vs[j]["floor_id"] == v["floor_id"]
                                                   and math.hypot(vs[j]["x_m"] - v["x_m"], vs[j]["y_m"] - v["y_m"]) <= fj.HOLD_M
                                                   for j in test)}
        keep = [i for i in range(len(vs)) if i not in near]
        corr = learn([vs[i] for i in keep], site, ks=[ks[i] for i in keep], tm=[tm[i] for i in keep])["corr"]
        fj.judge(points, with_corrections(site, corr), room_at, each=collect("after"), leave=every_id - ids, **kw)
    before = {s: {site.kind: fj.score(r)} for s, r in rows["before"].items()}
    after = {s: {site.kind: fj.score(r)} for s, r in rows["after"].items()}
    out.update(before={s: v[site.kind] for s, v in before.items()}, after={s: v[site.kind] for s, v in after.items()})
    by = fj.deciding(before)
    if by is None or not every["corr"]:
        out["why"] = "too_few" if by is None else "kept"
        return out
    other = "robot" if by == "own" else "own"
    if before[other][site.kind]["spots"] < (fj.ROBOT_MIN if other == "robot" else fj.OWN_MIN):
        other = None

    def loss(res: dict, s: str) -> float:
        return res[s][site.kind]["loss"] or 0.0
    better = loss(after, by) <= loss(before, by) - fj.MARGIN and (other is None or loss(after, other) <= loss(before, other) + fj.MARGIN)
    out.update(use=better, why="better" if better else "kept")
    return out


def in_use(enabled: bool, radio: dict | None) -> dict[str, float] | None:
    """The corrections live positions use: the stored ones the house's test chose, while the setting is on; else None."""
    m = (radio or {}).get("materials") if enabled else None
    if not isinstance(m, dict) or m.get("use") is not True or not isinstance(m.get("corr"), dict):
        return None
    out = {}
    for c, d in m["corr"].items():
        if c in CLASSES and isinstance(d, (int, float)) and not isinstance(d, bool):
            out[c] = max(-CORR_MAX, min(CORR_MAX, float(d)))
    return out or None
