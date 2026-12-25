# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Which rooms a person can walk between: the room-connection graph (pure: no Home Assistant object, no I/O, no clock).

The owner picked, 2026-12-21, two builds of the house-mapping research: "3. Room-connection graph as a soft move
penalty" and "12. Open-plan dividers". It is house data other parts rely on (the floor work reads the stairs here).

**The data** is the model store's key KEY, beside room_adjacency and never instead of it: room_adjacency is rooms heard
together (radio), so a loft and the room under it look like neighbours there; this is rooms you can walk between (the
building). {"version": VERSION, "links": [link, ...]}, each link an opening between two rooms as Apple's IMDF Opening and
OGC IndoorGML 2.0's boundary edge have it:

  id        "rc_" and ten hex digits; a derived link's comes from what it was derived from, so it is the same next time
  a, b      the two rooms (fabric room names). b may be OUTSIDE (an exterior door with no outdoor room drawn beyond it).
            A loft link: a looks down into b. Stairs: a at the bottom, b at the top.
  a_floor, b_floor   each end's floor (stairs: the floor each end is on)
  kind      KINDS: door, opening (a doorway or opening), passage (the robovac drove through it), loft (seen into, never
            walked: IndoorGML's visibility edge), stairs, exterior (a way outdoors), divider (open plan: IndoorGML isVirtual,
            Matterport's invisible edge; free to walk, a change across it needs a little longer)
  source    SOURCES: drawn (a door, doorway, open edge or stairs drawn on a plan or in 3D), derived (worked out from the
            outlines and heights alone), scan (a phone scan's passage), robovac, owner (added by hand)
  enabled   counts only while true
  line_m    optional [[x, y], [x, y]] on a_floor's plan: where it is (stairs: foot to top); width_m optional
  from      optional, what it was derived from ("opening:<id>", "wall:<id>", "stairs:<id>", ...)
  edited    the owner changed a derived link: kept as it is from then on, never derived over

derive() works the links out of what is drawn and recorded; merge() puts them beside the stored ones and never changes one
the owner made or edited; edit() is the owner's change. A house without the key has no links: everything is as before.
A value stored by a newer PadSpan (its version over VERSION) is read as far as this one understands it and never written
over (newer()): going back a version loses none of it.

**The use** (positioning_room_connections, off by default; presence_coordinator's room vote): Graph.level() says what a
move between two rooms is, by one rule, the number of walkable links between them (Kim, Kim & Li 2021: the chance of a
move falls with each door in between, and never reaches zero):

  near     one walkable link on the floor (door, opening, passage, a few steps, exterior door): the vote as it is for
           next door
  divider  near, every link there an open-plan divider: no quick change on a lead alone, since the quick change reads a
           strong lead as a wall now between the device and the room shown, and a divider is no wall
  far      both rooms have links on their floor, none between them, and their outlines share less than TOUCH_MIN_M of
           wall (two rooms drawn touching may well be open to each other, drawn or not): the step the vote has always
           asked of a far room (presence_rules.votes_needed: every vote in the window, the majority where the solved
           position is in the new room)
  see      only a loft link between them (seen into, never walked), or faster than SPEED_MS along the way. The vote takes
           it as far: what else could set it apart (the solved position no second opinion) is nothing the house's test
           can measure, so it is not done.
  None     the graph knows nothing of a room on its floor, or the two rooms touch: no link known is not no door, so the
           vote's own rule stands (rooms 8 m apart); and any move to another floor but between a loft and the room it
           looks into ("see"): a floor change is the floor's own rules' to judge, the stairs kept here for them
           (stairs()). The graph never makes a floor change easier. A room's floor is the one it is drawn on now (the
           geometry handed to Graph), a link's own saved floors only for a room drawn nowhere.

**Closed doors are walls** (closed_doors_are_walls, off by default, read only while positioning_room_connections is
on): a link is walkable (walkable()) unless it is a loft, or a door whose sensor has read shut for longer than the
owner's delay, never shorter than the Room Change Delay (closed_doors(): the sensor tied to the link by what it was
derived from, door_sensors(); its reading the one the map's walls take, confirmed once a poll by the coordinator
(_resolve_door_attenuation: materials.opening_open, a 2-poll debounce) and turned by the wall's own Invert
(materials.as_read; covers never); the delay from when that confirmed reading began, the state's last change; only a
contact sensor or a door, garage door or gate cover, door_like()). A pair whose only walkable links are such doors is
"far" while they stay shut, touching or not: the vote's own far step and nothing more, so steady evidence still moves
a person through; while it holds a move back nothing is learned. A door tied to no sensor,
or one whose sensor reads neither open nor shut (unavailable), stays walkable. Off, level() is what it always was.

No room and no house is special-cased: the levels come from the links' kinds and the hops alone, and the steps are the
vote's own (presence_rules.votes_needed, which the replay calls too). Whether a house uses it is learnt from that
house: judge() replays both rules over its own spots and it is used only where clearly better (fabric_refresh.py
asks, as for the floor choice).
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter, deque
from typing import Any, Callable, NamedTuple

from .const import OUTDOOR_FLOOR_NAMES
from .presence_rules import (
    KNN_SAYS, ROOM_CHANGE_DELAY_DEFAULT_S, fingerprint_room, room_scores, scored_room, scoring_margin_db, spatial_margin,
    vote_size, votes_needed,
)

KEY = "room_connections"
VERSION = 1
KINDS = ("door", "opening", "passage", "loft", "stairs", "exterior", "divider")
WALK = frozenset(KINDS) - {"loft"}
SOURCES = ("drawn", "derived", "scan", "robovac", "owner")
LEVELS = ("near", "divider", "far", "see")
OUTSIDE = "__outside__"         # the outdoors where no outdoor room is drawn beyond an exterior door
MAX_LINKS = 400
# Every number below is one PadSpan already uses elsewhere for the same question, or a cited figure; tests hold each to
# its source (tests/test_room_graph.py). None is tuned to a house.
TOUCH_M = 0.65                  # two outlines this near, running the same way, are one wall (live_aboard_house SHARE_TOL)
PROBES_M = (0.3, TOUCH_M, TOUCH_M + 0.3)   # a door's side: the panel's door probe (live_aboard_draft openingPlaces,
#                                 0.3 m), then across a gap between outlines as wide as one wall, and a door's depth past it
TOUCH_MIN_M = 0.7               # an outline beside another along a door's width at least (vacuum_findings.DOOR_W[0])
SAME_M = 1.0                    # a robovac's way this near a drawn one between the same rooms is it (vacuum_findings
#                                 CROSS_JOIN_M: crossings this near are one door)
CROSS_MIN = 3                   # a robovac's track crossing between two rooms this often at one place (crossings within
#                                 SAME_M, vacuum_findings.ways) is a way (vacuum_findings.CROSS_MIN: a door asked about)...
CLEANS_MIN = 2                  # ...in this many cleans: one clean's back and forth at a doorway is one look
#                                 (vacuum_findings.NO_ROOM_OUTINGS: a place with no room drawn counts from two cleans)
GUARD_DROP_M, RAIL_H = 0.76, 1.0   # a lower room looks up into a floor: the 3D view's railing rule (live_aboard_house
#                                 looksDown): its floor this far under that floor, its ceiling a railing's height over it
SPEED_MS = 5.0                  # faster than this along the way between two rooms is no walk (Kim, Kim & Li 2021)
CENTRE_M = 8.0                  # the vote's own rule, for judge() (presence_coordinator._VG_ADJACENT_THRESHOLD_M)
SEQ_GAP_S = 1200.0              # one sender's spots this close in time are one sitting (floor_choice.SITTING_S)
ODDS = 0.025                    # clearly better: an exact one-sided sign test of spots won against spots lost at this
#                                 chance or less (the two-sided 5 %; floor_choice's two standard errors stand for 2.3 %,
#                                 but on a handful of spots that normal bar lets 4 won 0 lost through, a 1 in 16 chance)
FAR = frozenset({"far", "see"})  # the levels the vote takes as far ("see" needs what "far" does)
POLL_S = 5.0                    # a new install's poll (settings_store presence_poll_interval_s)...
VOTE = vote_size(ROOM_CHANGE_DELAY_DEFAULT_S, POLL_S)   # ...and its room vote, where judge() is not told the house's


class LivePoll(NamedTuple):
    """What the live vote reads, beside a reading, to name one poll's room: judge() works out each test spot's poll as
    live would have had it, by the code live uses (presence_rules: Path A's margin, the fingerprint match's room, room
    scoring and its margin). None of it: a spot whose solved position is in no room gives no vote, as before.

      source_area, source_floor  the receivers' rooms and floors (ModelStore.get_scanner_mappings), for room scoring
      fingerprints     live asks the fingerprint match (presence_rules.KNN_MIN_POINTS calibration points or more)
      prefer_fingerprints  positioning_pick_better with the fingerprints found better: theirs over a solved room
      forest           the match is the random forest (positioning_algorithm rf, trained): trained on the spot itself,
                       its answer for a spot it never saw cannot be had, so where live would ask it the spot gives no vote
      floor_loss       adaptive_floor_detection: room scoring takes adaptive learning's loss for a receiver placed on
                       another floor than its room's, as learned at the time, which cannot be had either: a spot whose
                       vote would come from room scoring with such a receiver heard gives none"""
    source_area: dict | None = None
    source_floor: dict | None = None
    fingerprints: bool = False
    prefer_fingerprints: bool = False
    forest: bool = False
    floor_loss: bool = False


# ── the data ────────────────────────────────────────────────────────────────────────────────────────────────────────

def empty() -> dict[str, Any]:
    return {"version": VERSION, "links": []}


def is_outdoor(floor_id: Any) -> bool:
    return str(floor_id or "").strip().lower().replace(" ", "_") in OUTDOOR_FLOOR_NAMES


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _pt(v: Any) -> list[float] | None:
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        x, y = _num(v[0]), _num(v[1])
        if x is not None and y is not None:
            return [round(x, 3), round(y, 3)]
    return None


def link_id(*parts: Any) -> str:
    return "rc_" + hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


def clean_link(d: Any) -> dict[str, Any] | None:
    """One link as it may be stored, or None. Unknown keys are dropped."""
    if not isinstance(d, dict):
        return None
    a, b = str(d.get("a") or "").strip()[:120], str(d.get("b") or "").strip()[:120]
    kind, source = d.get("kind"), d.get("source")
    if not a or not b or a == b or kind not in KINDS or source not in SOURCES:
        return None
    out: dict[str, Any] = {"id": str(d.get("id") or "")[:16], "a": a, "b": b,
                           "a_floor": str(d.get("a_floor") or "")[:80], "b_floor": str(d.get("b_floor") or "")[:80],
                           "kind": kind, "source": source, "enabled": d.get("enabled") is not False}
    if not out["id"].startswith("rc_"):
        out["id"] = link_id(kind, a, b, source, out["a_floor"], out["b_floor"])
    line = d.get("line_m")
    if isinstance(line, (list, tuple)) and len(line) == 2:
        p, q = _pt(line[0]), _pt(line[1])
        if p and q:
            out["line_m"] = [p, q]
    w = _num(d.get("width_m"))
    if w is not None and 0.05 <= w <= 30:
        out["width_m"] = round(w, 2)
    if d.get("from"):
        out["from"] = str(d["from"])[:120]
    if d.get("edited") is True:
        out["edited"] = True
    return out


def mine(lk: dict) -> bool:
    """A link the owner added or changed: kept first wherever MAX_LINKS cuts."""
    return lk.get("source") == "owner" or lk.get("edited") is True


def clean(value: Any) -> dict[str, Any]:
    """The stored value as it is read: a house without one has none, and anything broken is left out; the owner's
    links first, so the cap never takes his."""
    out = empty()
    if not isinstance(value, dict):
        return out
    seen: set[str] = set()
    for lk in sorted((x for x in map(clean_link, value.get("links") or ()) if x), key=lambda x: not mine(x)):
        if lk["id"] not in seen and len(out["links"]) < MAX_LINKS:
            seen.add(lk["id"])
            out["links"].append(lk)
    return out


def newer(value: Any) -> bool:
    """Stored by a newer PadSpan (a version over VERSION): read as far as this one understands it, never written over,
    as clean() would drop what it does not know."""
    v = value.get("version") if isinstance(value, dict) else None
    return isinstance(v, int) and not isinstance(v, bool) and v > VERSION


def signature(links: list[dict]) -> str:
    """What the vote reads of the links (judge() is asked again when it changes): with whether each is the robovac's
    own, which judged() leaves out where the robovac's spots decided."""
    rows = sorted((lk["a"], lk["b"], lk["kind"], lk.get("a_floor", ""), lk.get("b_floor", ""), lk.get("source") == "robovac")
                  for lk in links if isinstance(lk, dict) and lk.get("enabled") is not False)
    return hashlib.sha1(repr(rows).encode("utf-8")).hexdigest()[:12]


def stairs(links: list[dict]) -> list[dict[str, Any]]:
    """The stairs, for the floor work: [{"bottom", "bottom_floor", "top", "top_floor", "line_m"?}], the enabled ones
    between two floors. A few steps within one floor (a sunk room: a stairs link with both ends on one floor) are no way
    to another floor: the room vote reads them as any walkable link, and they are left out here."""
    return [{"bottom": lk["a"], "bottom_floor": lk.get("a_floor", ""), "top": lk["b"], "top_floor": lk.get("b_floor", ""),
             **({"line_m": lk["line_m"]} if lk.get("line_m") else {})}
            for lk in links if lk.get("kind") == "stairs" and lk.get("enabled") is not False
            and lk.get("a_floor", "") != lk.get("b_floor", "")]


# ── geometry ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _poly(geo: Any) -> list[tuple[float, float]] | None:
    if not isinstance(geo, dict):
        return None
    if geo.get("type") == "circle":
        cx, cy, r = _num(geo.get("cx_m")), _num(geo.get("cy_m")), _num(geo.get("r_m"))
        if cx is None or cy is None or not r:
            return None
        return [(cx + r * math.cos(k * math.pi / 8), cy + r * math.sin(k * math.pi / 8)) for k in range(16)]
    pts = [p for p in (_pt(q) for q in geo.get("points_m") or ()) if p]
    return [(p[0], p[1]) for p in pts] if len(pts) >= 3 else None


def _inside(x: float, y: float, P: list[tuple[float, float]]) -> bool:
    c, j = False, len(P) - 1
    for i in range(len(P)):
        (xi, yi), (xj, yj) = P[i], P[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            c = not c
        j = i
    return c


def _holds(poly: tuple[str, list[tuple[float, float]]], x: float, y: float, floor: str) -> bool:
    """House.polys' own test of a place inside an outline (floor, points), for model_store.room_choice."""
    return poly[0] == floor and _inside(x, y, poly[1])


def _area(P: list[tuple[float, float]]) -> float:
    return abs(sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(len(P)))) / 2.0


def _centre(P: list[tuple[float, float]]) -> tuple[float, float]:
    return sum(p[0] for p in P) / len(P), sum(p[1] for p in P) / len(P)


class House:
    """The rooms as derive() reads them: rooms {name: geometry with floor_id} (ModelStore.room_geometry_m()), floors
    {floor_id: {"elev": metres, "h": floor-to-floor or None}}, meta room_meta (height_m, floor_raise_m). innermost: a
    place's room as live positions name it (positioning_innermost_room; off, the first stored outline holding it)."""

    def __init__(self, rooms: dict, floors: dict | None = None, meta: dict | None = None, innermost: bool = True) -> None:
        from .model_store import room_choice  # noqa: PLC0415 - model_store reads Home Assistant: imported once a House
        self._choice = room_choice
        self.innermost = innermost
        self.polys: dict[str, tuple[str, list[tuple[float, float]]]] = {}
        for name, geo in (rooms or {}).items():
            P = _poly(geo)
            if P:
                self.polys[str(name)] = (str(geo.get("floor_id") or ""), P)
        self.areas = {name: _area(P) for name, (_fl, P) in self.polys.items()}
        # Each outline's box (min x, min y, max x, max y): along() looks only at the outlines a line's way meets.
        self.boxes = {name: (min(p[0] for p in P), min(p[1] for p in P), max(p[0] for p in P), max(p[1] for p in P))
                      for name, (_fl, P) in self.polys.items()}
        self.floors = {str(k): v for k, v in (floors or {}).items() if isinstance(v, dict)}
        self.meta = meta if isinstance(meta, dict) else {}

    def floor_of(self, room: str) -> str:
        return self.polys[room][0] if room in self.polys else ""

    def at(self, floor: str, x: float, y: float) -> str:
        """The room at a place on a floor: the smallest outline holding it (a closet's, not the bedroom round it), by
        model_store.room_choice, the one innermost rule (equal areas: the first stored); not innermost, the first."""
        return self._choice(self.polys, x, y, floor, holds=_holds, areas=self.areas)[1 if self.innermost else 0]

    def outdoor_at(self, x: float, y: float) -> str:
        """An outdoor room at the place on any outdoor floor, or OUTSIDE."""
        for fl in {fl for fl, _P in self.polys.values() if is_outdoor(fl)}:
            r = self.at(fl, x, y)
            if r:
                return r
        return OUTSIDE

    def elev(self, floor: str) -> float | None:
        return _num((self.floors.get(floor) or {}).get("elev"))

    def indoor_floors(self) -> list[str]:
        """Indoor floors with an elevation, lowest first."""
        fs = [f for f in self.floors if not is_outdoor(f) and self.elev(f) is not None]
        return sorted(fs, key=lambda f: self.elev(f))

    def raise_of(self, room: str) -> float:
        return _num((self.meta.get(room) or {}).get("floor_raise_m")) or 0.0

    def height(self, room: str) -> float | None:
        """A room's own height, else its floor's (floor to floor), else up to the next indoor floor."""
        fl = self.floor_of(room)
        h = _num((self.meta.get(room) or {}).get("height_m")) or _num((self.floors.get(fl) or {}).get("h"))
        if h is None and self.elev(fl) is not None:
            up = [self.elev(f) for f in self.indoor_floors() if (self.elev(f) or 0.0) > (self.elev(fl) or 0.0) + 0.05]
            h = (min(up) - (self.elev(fl) or 0.0)) if up else None
        return h

    def looks_down(self, floor: str, low: str) -> bool:
        """Whether a room of a lower floor is open to this floor: the 3D view's railing rule (live_aboard_house.js
        looksDown), its floor GUARD_DROP_M under this one and its ceiling RAIL_H over it."""
        fl, e, h = self.floor_of(low), self.elev(floor), self.height(low)
        el = self.elev(fl)
        if e is None or el is None or h is None or is_outdoor(fl):
            return False
        return el < e - GUARD_DROP_M and el + h >= e + RAIL_H

    def sides(self, floor: str, a: list[float], b: list[float]) -> tuple[str, str] | None:
        """The rooms either side of a line on a floor (each looked for up to PROBES_M out), or None for a line too short."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 0.05:
            return None
        nx, ny, mx, my = -dy / L, dx / L, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        found = []
        for s in (1, -1):
            r = ""
            for d in PROBES_M:
                r = self.at(floor, mx + s * nx * d, my + s * ny * d)
                if r:
                    break
            found.append(r)
        return found[0], found[1]

    def probe(self, a: list[float], b: list[float], s: int, d: float) -> tuple[float, float]:
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        return (a[0] + b[0]) / 2 + s * (-dy / L) * d, (a[1] + b[1]) / 2 + s * (dx / L) * d

    def enclosed(self, floor: str, a: list[float], b: list[float], s: int) -> bool:
        """Whether side s of a line on a floor, with no room drawn there, still lies within the house: straight out from
        past it, as far as the floor's rooms reach, the way crosses one of their outlines (an inside door to a space
        nobody drew: a closet, a corridor), so it is not the way outdoors."""
        from .vacuum_findings import _seg_hit  # noqa: PLC0415 - the robovac's own crossing test
        polys = [P for fl, P in self.polys.values() if fl == floor]
        xs, ys = [p[0] for P in polys for p in P], [p[1] for P in polys for p in P]
        if not xs:
            return False
        reach = math.hypot(max(xs) - min(xs), max(ys) - min(ys)) + 1.0
        start, end = self.probe(a, b, s, PROBES_M[-1]), self.probe(a, b, s, PROBES_M[-1] + reach)
        return any(_seg_hit(start, end, P + P[:1]) for P in polys)


STRETCH_MIN_M = 0.001          # along(): a stretch shorter than this (a line through an outline's very corner) is none


def _clip(ax: float, ay: float, dx: float, dy: float, box: tuple[float, float, float, float]) -> tuple[float, float] | None:
    """Where the line a + t·d (t from 0 to 1) is within a box, (t in, t out), or None where it never is (Liang-Barsky)."""
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - box[0]), (dx, box[2] - ax), (-dy, ay - box[1]), (dy, box[3] - ay)):
        if p == 0:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return None
    return t0, t1


def _crossings(ax: float, ay: float, dx: float, dy: float, P: list[tuple[float, float]]) -> list[float]:
    """Where the line a + t·d (0 < t < 1) crosses an outline's edges. An edge along the line is met at its ends by the
    edges either side of it, so it adds nothing of its own."""
    out = []
    for i in range(len(P)):
        (px, py), (qx, qy) = P[i - 1], P[i]
        ex, ey = qx - px, qy - py
        den = dx * ey - dy * ex
        if abs(den) < 1e-12:
            continue
        wx, wy = px - ax, py - ay
        t, u = (wx * ey - wy * ex) / den, (wx * dy - wy * dx) / den
        if 0.0 < t < 1.0 and -1e-9 <= u <= 1.0 + 1e-9:
            out.append(t)
    return out


def along(house: House, floor: str, a: Any, b: Any) -> list[str]:
    """The rooms a straight line on a floor passes through, from a to b in order, each once for each stretch of the line
    inside it, exactly: the line is cut where it crosses the edge of an outline on its way (each outline's box first), and
    each piece between two cuts is in the room House.at names there, the one rule for a place's room, asked only where
    two outlines or more hold it. A gap between two outlines (a wall) is in no room and lists nothing, and a room left
    and entered again (an L-shaped room, or the line out of the house and back) is listed again. Ripple's links
    (ripple.py) are read so."""
    pa, pb = _pt(a), _pt(b)
    if not pa or not pb:
        return []
    (ax, ay), (bx, by) = pa, pb
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length < STRETCH_MIN_M:
        r = house.at(floor, ax, ay)
        return [r] if r else []
    near = []
    for name, (fl, P) in house.polys.items():
        span = _clip(ax, ay, dx, dy, house.boxes[name]) if fl == floor else None
        if span:
            near.append((name, P, span))
    cuts = {0.0, 1.0}
    for _name, P, _span in near:
        cuts.update(_crossings(ax, ay, dx, dy, P))
    ts = sorted(cuts)
    out: list[str] = []
    last = ""
    for t0, t1 in zip(ts, ts[1:]):
        if (t1 - t0) * length < STRETCH_MIN_M:
            continue
        tm = (t0 + t1) / 2
        x, y = ax + dx * tm, ay + dy * tm
        hold = [name for name, P, (s0, s1) in near if s0 <= tm <= s1 and _inside(x, y, P)]
        r = hold[0] if len(hold) == 1 else house.at(floor, x, y) if hold else ""
        if r and r != last:
            out.append(r)
        last = r
    return out


def shared_m(P: list[tuple[float, float]], Q: list[tuple[float, float]], tol: float = TOUCH_M) -> float:
    """How long two outlines run along one wall: edges near parallel, within tol of each other, overlapping."""
    total = 0.0
    for i in range(len(P)):
        p0, p1 = P[i - 1], P[i]
        ux, uy = p1[0] - p0[0], p1[1] - p0[1]
        L = math.hypot(ux, uy)
        if L < 0.1:
            continue
        ux, uy = ux / L, uy / L
        for j in range(len(Q)):
            q0, q1 = Q[j - 1], Q[j]
            vx, vy = q1[0] - q0[0], q1[1] - q0[1]
            M = math.hypot(vx, vy)
            if M < 0.1 or abs(ux * vx + uy * vy) / M < math.cos(math.radians(10)):
                continue
            if max(abs((q[0] - p0[0]) * -uy + (q[1] - p0[1]) * ux) for q in (q0, q1)) > tol:
                continue
            t0, t1 = sorted(((q[0] - p0[0]) * ux + (q[1] - p0[1]) * uy) for q in (q0, q1))
            total += max(0.0, min(L, t1) - max(0.0, t0))
    return total


# ── derived from what is drawn and recorded ─────────────────────────────────────────────────────────────────────────

def _barrier_kind(b: dict) -> str:
    """As the 3D view reads a map wall (live_aboard_house.js barrierKind, plan_ai._barrier_kind)."""
    import re  # noqa: PLC0415
    name = str(b.get("name") or "")
    if b.get("material") == "open":
        return "open"
    if b.get("material") == "glass" or re.search(r"window", name, re.I):
        return "window"
    if re.search(r"\b(door|gate)\b", name, re.I) or "door" in str(b.get("linked_entity_id") or "").lower():
        return "door"
    return "wall"


def _link(kind: str, a: str, b: str, a_floor: str, b_floor: str, source: str, ref: str,
          line: list | None = None, width: float | None = None, enabled: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {"id": link_id(ref, a, b), "a": a, "b": b, "a_floor": a_floor, "b_floor": b_floor, "kind": kind,
                           "source": source, "enabled": enabled, "from": ref}
    if line:
        out["line_m"] = [[round(line[0][0], 3), round(line[0][1], 3)], [round(line[1][0], 3), round(line[1][1], 3)]]
    if width:
        out["width_m"] = round(width, 2)
    return out


def _through(house: House, floor: str, a: list[float], b: list[float], kind: str, source: str, ref: str,
             enabled: bool = True) -> dict | None:
    """A door, doorway or passage on a line: the rooms either side; one side no room on its floor: outdoors (an outdoor
    room drawn there, else OUTSIDE), unless the house goes on beyond it (House.enclosed): then a space nobody drew, and
    no link (no link known is not no door)."""
    sd = house.sides(floor, a, b)
    if not sd or not (sd[0] or sd[1]):
        return None
    r1, r2 = sd
    w = math.dist(a, b)
    if r1 and r2:
        return None if r1 == r2 else _link(kind, r1, r2, floor, floor, source, ref, [a, b], w, enabled)
    inner = r1 or r2
    if is_outdoor(floor):
        return None
    side = 1 if not r1 else -1
    out = house.outdoor_at(*house.probe(a, b, side, PROBES_M[-1]))
    if out == OUTSIDE and house.enclosed(floor, a, b, side):
        return None
    return _link("exterior", inner, out, floor, house.floor_of(out) if out != OUTSIDE else OUTSIDE, source, ref, [a, b], w, enabled)


def _below(house: House, floor: str, x: float, y: float) -> str:
    """The room under a place that is open to this floor (House.looks_down), the nearest floor down first."""
    e = house.elev(floor)
    if e is None:
        return ""
    for fl in sorted((f for f in house.indoor_floors() if (house.elev(f) or 0.0) < e - 0.05), key=lambda f: -(house.elev(f) or 0.0)):
        r = house.at(fl, x, y)
        if r and house.looks_down(floor, r):
            return r
    return ""


def _open_edge(house: House, b: dict, ref: str) -> list[dict]:
    """An open edge (material "open"): between two rooms of its floor a doorway or opening; with nothing on its floor on
    one side but a room below, a loft edge looking down into it."""
    fl, pts, out = str(b.get("floor_id") or ""), [p for p in (_pt(q) for q in b.get("points_m") or ()) if p], []
    for i in range(1, len(pts)):
        a, c = pts[i - 1], pts[i]
        sd = house.sides(fl, a, c)
        if not sd:
            continue
        if sd[0] and sd[1] and sd[0] != sd[1]:
            out.append(_link("opening", sd[0], sd[1], fl, fl, "drawn", f"{ref}:{i}", [a, c], math.dist(a, c)))
        elif bool(sd[0]) != bool(sd[1]):
            low = _below(house, fl, *house.probe(a, c, 1 if not sd[0] else -1, PROBES_M[1]))
            if low:
                out.append(_link("loft", sd[0] or sd[1], low, fl, house.floor_of(low), "drawn", f"{ref}:{i}", [a, c], math.dist(a, c)))
    return out


def _stair_ends(p: dict) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float], float] | None:
    """Where a flight starts (the middle of its first step, at the front), the way in there (the front), where it comes
    out at the top, the way out there, and the flight's width: live_aboard_furniture.js stairFlights' exit, in the
    piece's frame (live_aboard_pieces.js frontOf, acrossOf)."""
    r = p.get("recipe") or {}
    x, y = _num(p.get("x_m")), _num(p.get("y_m"))
    if x is None or y is None:
        return None
    W, D = max(0.3, _num(r.get("width_m")) or 1.0), max(0.3, _num(r.get("depth_m")) or 1.0)
    pr = r.get("params") if isinstance(r.get("params"), dict) else {}
    shape = pr.get("shape") if pr.get("shape") in ("straight", "l", "u", "l2", "l3") else "straight"
    sx = -1.0 if pr.get("turn") == "right" else 1.0
    if shape == "straight":
        f, foot, ex, d = W, 0.0, (0.0, -D / 2), (0.0, -1.0)
    elif shape == "l":
        f = min(W, D) / 2
        foot, ex, d = sx * (W / 2 - f / 2), (-sx * W / 2, -D / 2 + f / 2), (-sx, 0.0)
    elif shape == "u":
        f = min(W / 2, D / 2)
        foot, ex, d = sx * W / 4, (-sx * W / 4, D / 2), (0.0, 1.0)
    elif shape == "l2":
        f = min(1.1, min(W / 3, D / 2))
        foot, ex, d = sx * (W / 2 - f / 2), (-sx * (W / 2 - f / 2), D / 2), (0.0, 1.0)
    else:
        f = min(1.1, min(W, D) / 3)
        foot, ex, d = sx * (W / 2 - f / 2), (sx * W / 2, D / 2 - f / 2), (sx, 0.0)
    t = ((_num(p.get("rotation")) or 0.0) % 360) * math.pi / 180
    u, v = (math.cos(t), math.sin(t)), (-math.sin(t), math.cos(t))

    def w(lx: float, lz: float) -> tuple[float, float]:
        return x + u[0] * lx + v[0] * lz, y + u[1] * lx + v[1] * lz
    return w(foot, D / 2), v, w(*ex), (u[0] * d[0] + v[0] * d[1], u[1] * d[0] + v[1] * d[1]), f


def _first(house: House, floor: str, at: tuple[float, float], way: tuple[float, float], steps: Any = PROBES_M) -> str:
    """The first room found stepping out from a place along a way."""
    for k in steps:
        r = house.at(floor, at[0] + way[0] * k, at[1] + way[1] * k)
        if r:
            return r
    return ""


def _stairs(house: House, p: dict, ref: str) -> dict | None:
    """A flight's bottom room (in front of its foot, on its floor; else the room it stands in) and top room (past its
    top, on the floor it reaches: the one named if higher, else the next indoor floor up; its own floor for a few steps
    within one)."""
    ends = _stair_ends(p)
    fl = str(p.get("floor_id") or "")
    e = house.elev(fl)
    if not ends or e is None:
        return None
    foot, front, top, out, width = ends
    to = str(((p.get("recipe") or {}).get("params") or {}).get("to_floor") or "").split("~")[0]
    if to != fl:
        up = [f for f in house.indoor_floors() if (house.elev(f) or 0.0) > e + 0.05]
        to = to if to in up else (up[0] if up else "")
    if not to:
        return None
    bottom = _first(house, fl, foot, front) or house.at(fl, float(p["x_m"]), float(p["y_m"]))
    # Past the top a landing is often drawn as no room: as deep as the flight is wide at most (a building code's landing).
    up_room = _first(house, to, top, out, (*PROBES_M, PROBES_M[-1] + width))
    if not bottom or not up_room or bottom == up_room:
        return None
    return _link("stairs", bottom, up_room, fl, to, "drawn", ref, [list(foot), list(top)], width)


def derive(house: House, *, barriers: Any = (), openings: Any = None, pieces: Any = None, passages: Any = (),
           scan_passages: Any = (), crossings: Any = ()) -> list[dict[str, Any]]:
    """Every link worked out of what is drawn and recorded:

      barriers       the map's walls (rf_barriers_m): a door (named so, or with a door sensor) and an open edge
      openings       Live Aboard's doors and doorways ({id: {"kind", "floor_id", "a_m", "b_m"}}; windows are no way)
      pieces         Live Aboard's pieces: its stairs
      passages       [(floor_id, [ax, ay, bx, by]), ...]: where a robovac's map shows it drove through a wall's line
      scan_passages  [{"floor_id", "a_m", "b_m", "ref", "confirm"}]: a phone scan's outline closed across a passage; one
                     the scan was unsure of (glass?) is off until the owner turns it on
      crossings      [{"rooms": (a, b), "floor_id", "a", "b", "mid", "outing"}]: a robovac's tracks from room to room
                     (vacuum_findings.crossings): a way where it went through one place CROSS_MIN times in CLEANS_MIN
                     cleans

    and loft edges from the outlines and heights alone: a room of a floor beside (in plan) a lower room open to that
    floor (House.looks_down, the 3D view's railing rule) looks down into it. A robovac's way between two rooms already joined there by a drawn door is
    that door."""
    out: list[dict] = []
    for b in barriers or ():
        if not isinstance(b, dict):
            continue
        k, ref = _barrier_kind(b), f"wall:{b.get('id') or ''}"
        pts = [p for p in (_pt(q) for q in b.get("points_m") or ()) if p]
        if k == "open":
            out += _open_edge(house, b, ref)
        elif k == "door" and len(pts) >= 2:
            lk = _through(house, str(b.get("floor_id") or ""), pts[0], pts[-1], "door", "drawn", ref)
            if lk:
                out.append(lk)
    for oid, o in sorted((openings or {}).items()) if isinstance(openings, dict) else ():
        if not isinstance(o, dict) or o.get("kind") not in ("door", "doorway"):
            continue
        a, b = _pt(o.get("a_m")), _pt(o.get("b_m"))
        if a and b:
            lk = _through(house, str(o.get("floor_id") or ""), a, b, "door" if o["kind"] == "door" else "opening", "drawn", f"opening:{oid}")
            if lk:
                out.append(lk)
    for pid, p in sorted((pieces or {}).items()) if isinstance(pieces, dict) else ():
        if isinstance(p, dict) and (p.get("recipe") or {}).get("kind") == "stairs":
            lk = _stairs(house, p, f"stairs:{pid}")
            if lk:
                out.append(lk)
    drawn = [lk for lk in out if lk["kind"] in WALK]

    def known_way(a: str, b: str, mid: tuple[float, float]) -> bool:
        return any({lk["a"], lk["b"]} == {a, b} and lk.get("line_m")
                   and math.dist(mid, [(lk["line_m"][0][i] + lk["line_m"][1][i]) / 2 for i in (0, 1)]) <= SAME_M for lk in drawn)

    for fl, seg in passages or ():
        if not isinstance(seg, (list, tuple)) or len(seg) < 4 or any(_num(v) is None for v in seg[:4]):
            continue
        a, b = [float(seg[0]), float(seg[1])], [float(seg[2]), float(seg[3])]
        lk = _through(house, str(fl), a, b, "passage", "robovac", f"robovac:{fl}:{round(a[0] + b[0])}:{round(a[1] + b[1])}")
        if lk and lk["kind"] == "passage" and not known_way(lk["a"], lk["b"], ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)):
            out.append(lk)
    for sp in scan_passages or ():
        a, b = _pt((sp or {}).get("a_m")), _pt((sp or {}).get("b_m"))
        if a and b:
            lk = _through(house, str(sp.get("floor_id") or ""), a, b, "opening", "scan", f"scan:{sp.get('ref') or ''}",
                          enabled=sp.get("confirm") is not True)
            if lk and not known_way(lk["a"], lk["b"], ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)):
                out.append(lk)
    from . import vacuum_findings as vf  # noqa: PLC0415
    by_pair: dict[tuple, list[dict]] = {}
    for c in crossings or ():
        rs = (c or {}).get("rooms")
        if (isinstance(rs, (list, tuple)) and len(rs) == 2 and rs[0] and rs[1] and rs[0] != rs[1]
                and all(_pt(c.get(k)) for k in ("a", "b", "mid"))):
            by_pair.setdefault((str(c.get("floor_id") or ""), *sorted(map(str, rs))), []).append(c)
    for (fl, a, b), cs in sorted(by_pair.items()):
        # A way there already (an unsure scan passage, off, is none), else one per place the robovac went through often
        # enough in more than one clean (vacuum_findings.ways: as vacuum_findings.doors groups them to ask about a door).
        if any({lk["a"], lk["b"]} == {a, b} and lk["kind"] in WALK and lk["enabled"] for lk in out):
            continue
        along, _span, groups = vf.ways(cs)
        for kind, g in groups:
            if len(g) < CROSS_MIN or len({str(c.get("outing") or "") for c in g}) < CLEANS_MIN:
                continue
            # Its line along the boundary, centred on the crossings' mean (vacuum_findings.doorway, as doors() draws
            # one), so it stays put as crossings are added. An open space is the pair's one way (ways() gives one at
            # most): its id is the pair's; a doorway's is its place.
            (mx, my), seg, w = vf.doorway(g, along, kind == "open_space")
            ref = f"crossing:{fl}:{a}|{b}" + ("" if kind == "open_space" else f":{round(mx)}:{round(my)}")
            out.append(_link("passage", a, b, fl, fl, "robovac", ref, seg, w))
    seen_loft = {frozenset((lk["a"], lk["b"])) for lk in out if lk["kind"] == "loft"}
    for up, (fu, P) in sorted(house.polys.items()):
        if house.elev(fu) is None or is_outdoor(fu):
            continue
        for low, (fl, Q) in sorted(house.polys.items()):
            if (fl == fu or frozenset((up, low)) in seen_loft or not house.looks_down(fu, low)
                    or _inside(*_centre(P), Q) or _inside(*_centre(Q), P) or shared_m(P, Q) < TOUCH_MIN_M):
                continue
            out.append(_link("loft", up, low, fu, fl, "derived", f"loft:{up}|{low}"))
    uniq: dict[str, dict] = {}
    for lk in out:
        uniq.setdefault(lk["id"], lk)
    return list(uniq.values())[:MAX_LINKS]


# ── stored beside the owner's ───────────────────────────────────────────────────────────────────────────────────────

def _mid(lk: dict) -> tuple[float, float] | None:
    ln = lk.get("line_m")
    return ((ln[0][0] + ln[1][0]) / 2, (ln[0][1] + ln[1][1]) / 2) if ln else None


def _family(lk: dict) -> str:
    return str(lk.get("from") or "").split(":", 1)[0]


def merge(stored: Any, derived: list[dict]) -> tuple[dict[str, Any], bool]:
    """The links to keep: each derived one as it is now, unless the owner edited it (then his, untouched); his own; a
    derived one no longer derived from anything goes. A derived link that moved a little (a robovac map read again), or
    whose id changed with a room's name, is matched to the stored one by what it came from and its rooms (and, where it
    has a place, SAME_M), and keeps its id: every one matched by its id first, so a near one never takes another's.
    A robovac's way is where it was measured to be and moves as more is measured (a doorway's crossings spreading into
    an open space): where it is the one of its kind between two rooms, stored and derived, it is that one wherever it
    moved; where one he changed splits into several (an open space back into doorways), the nearest is it and the
    others take his change too, rather than coming back on. The owner's first under MAX_LINKS. (stored, changed)."""
    old = clean(stored)["links"]
    by_id = {lk["id"]: lk for lk in old}
    ds = [d for d in map(clean_link, derived) if d]
    match: dict[int, dict] = {}
    used: set[str] = set()
    for i, d in enumerate(ds):
        if d["id"] in by_id and d["id"] not in used:
            match[i] = by_id[d["id"]]
            used.add(d["id"])
    def kin(x: dict) -> tuple:
        return x["source"], _family(x), frozenset((x["a"], x["b"]))
    n_old, n_new = Counter(map(kin, old)), Counter(map(kin, ds))
    for i, d in enumerate(ds):
        if i in match:
            continue
        m = _mid(d)
        alone = d["source"] == "robovac" and n_old[kin(d)] == n_new[kin(d)] == 1
        for o in old:
            if (o["id"] not in used and kin(o) == kin(d)
                    and (alone or (m is None and _mid(o) is None)
                         or (m is not None and _mid(o) is not None and math.dist(m, _mid(o)) <= SAME_M))):
                match[i] = o
                used.add(o["id"])
                break
    his = {kin(o): o for o in old if o["source"] == "robovac" and o.get("edited")}
    split = [i for i, d in enumerate(ds) if i not in match and kin(d) in his]
    for i in sorted(split, key=lambda i: math.dist(_mid(ds[i]) or (0, 0), _mid(his[kin(ds[i])]) or (0, 0))):
        o = his[kin(ds[i])]
        if o["id"] not in used:
            match[i] = o
            used.add(o["id"])
    keep: list[dict] = []
    for i, d in enumerate(ds):
        s = match.get(i)
        if s is None and i in split:
            o = his[kin(d)]
            keep.append({**d, "kind": o["kind"], "enabled": o["enabled"], "edited": True})
            used.add(d["id"])
        elif s is not None:
            keep.append(s if s.get("edited") else {**d, "id": s["id"]})
        elif d["id"] not in used:
            used.add(d["id"])
            keep.append(d)
    keep += [o for o in old if o["id"] not in used and mine(o)]
    keep.sort(key=lambda lk: not mine(lk))
    new = {"version": VERSION, "links": keep[:MAX_LINKS]}
    return new, _canon(new["links"]) != _canon(old)


def _canon(links: list[dict]) -> str:
    return repr(sorted(repr(sorted(lk.items())) for lk in links))


def edit(stored: Any, op: dict, room_floor: dict[str, str],
         floor_elev: dict[str, float | None] | None = None) -> tuple[dict[str, Any], str | None]:
    """The owner's change, or why not (an error code). op["do"]:
      "add"     {"a", "b", "kind"}: a link of his own (b may be OUTSIDE for an exterior door); stairs between two floors
                put bottom to top by the floors' heights (floor_elev), whichever room he picked first
      "set"     {"id", "enabled"?, "kind"?}: on or off, or another kind (an opening as an open-plan divider); a derived
                link changed so is his from then on (one asked for what it already is stays derived)
      "remove"  {"id"}: his own goes; a derived one is turned off and kept so (it would only be derived again)
      "reset"   {"id"}: a derived link he changed goes back to what is derived (merge() it with the derived links)"""
    data = clean(stored)
    links = data["links"]
    do = op.get("do")
    if do == "add":
        a, b, kind = str(op.get("a") or ""), str(op.get("b") or ""), op.get("kind")
        if kind not in KINDS:
            return data, "bad_kind"
        if a not in room_floor or (b not in room_floor and not (b == OUTSIDE and kind == "exterior")) or a == b:
            return data, "bad_room"
        if any(lk["source"] == "owner" and lk["kind"] == kind and {lk["a"], lk["b"]} == {a, b} for lk in links):
            return data, "exists"
        if sum(1 for lk in links if mine(lk)) >= MAX_LINKS:
            return data, "too_many"                     # derived ones give way to his (merge(), clean())
        fa, fb = room_floor[a], room_floor.get(b, OUTSIDE)
        ea, eb = (_num((floor_elev or {}).get(f)) for f in (fa, fb))
        if kind == "stairs" and ea is not None and eb is not None and ea > eb:
            a, b, fa, fb = b, a, fb, fa
        links.append({"id": link_id("owner", kind, a, b, len(links)), "a": a, "b": b, "a_floor": fa, "b_floor": fb,
                      "kind": kind, "source": "owner", "enabled": True})
        return data, None
    lk = next((x for x in links if x["id"] == op.get("id")), None)
    if lk is None:
        return data, "not_found"
    if do == "set":
        if "kind" in op and op["kind"] not in KINDS:
            return data, "bad_kind"
        before = (lk["kind"], lk["enabled"])
        if "kind" in op:
            lk["kind"] = op["kind"]
        if "enabled" in op:
            lk["enabled"] = bool(op["enabled"])
        if lk["source"] != "owner" and (lk["kind"], lk["enabled"]) != before:
            lk["edited"] = True
        return data, None
    if do == "remove":
        if lk["source"] == "owner":
            links.remove(lk)
        else:
            lk["enabled"], lk["edited"] = False, True
        return data, None
    if do == "reset":
        lk.pop("edited", None)
        return data, None
    return data, "bad_op"


def rename(value: Any, old: str, new: str) -> int:
    """An area renamed (area_rename.py): its links follow. How many places changed."""
    n = 0
    if isinstance(value, dict):
        for lk in value.get("links") or ():
            for k in ("a", "b"):
                if isinstance(lk, dict) and lk.get(k) == old:
                    lk[k] = new
                    n += 1
    return n


def drop_room(value: Any, room: str) -> bool:
    """A room deleted (ModelStore.async_remove_room): every link to it goes. Whether any did."""
    if not isinstance(value, dict) or not isinstance(value.get("links"), list):
        return False
    before = len(value["links"])
    value["links"] = [lk for lk in value["links"] if not (isinstance(lk, dict) and room in (lk.get("a"), lk.get("b")))]
    return len(value["links"]) != before


# ── what a move is ──────────────────────────────────────────────────────────────────────────────────────────────────

def too_fast(path_m: float | None, seconds: float | None) -> bool:
    """Faster than SPEED_MS along the way between two rooms: no walk (Kim et al.'s cap). Unknown: not too fast."""
    return path_m is not None and seconds is not None and path_m > SPEED_MS * max(seconds, 0.0)


def walkable(kind: str, link_id: str, shut: Any = ()) -> bool:
    """Whether a link can be walked through now: not a loft (seen into, never walked), and not a door read shut (shut:
    the ids closed_doors() gives)."""
    return kind in WALK and not (kind == "door" and link_id in shut)


def door_sensors(links: list[dict], barriers: Any = (), openings: Any = None) -> dict[str, tuple[str, bool]]:
    """{door link id: (entity id, inverted)}: each enabled door link tied to a sensor by what it was derived from.
    "wall:<id>": the map wall's linked_entity_id, read with that wall's own invert_state. "opening:<id>": the Live Aboard
    door's link, which has no Invert of its own: read as it reads, and tied to none where a map wall marks that sensor
    as reading backwards (no Invert is guessed for it). A door added by hand, or one with no sensor, is tied to none and
    stays walkable; so is one whose sensor the walls do not read (closed_doors())."""
    walls = {str(b.get("id")): b for b in barriers or () if isinstance(b, dict) and b.get("id")}
    backwards = {str(b.get("linked_entity_id")) for b in walls.values() if b.get("linked_entity_id") and b.get("invert_state") is True}
    ops = openings if isinstance(openings, dict) else {}
    out: dict[str, tuple[str, bool]] = {}
    for lk in links or ():
        if not isinstance(lk, dict) or lk.get("kind") != "door" or lk.get("enabled") is False:
            continue
        fam, _, ref = str(lk.get("from") or "").partition(":")
        if fam == "wall":
            eid = (walls.get(ref) or {}).get("linked_entity_id")
            if isinstance(eid, str) and eid:
                out[str(lk.get("id"))] = (eid, walls[ref].get("invert_state") is True)
        elif fam == "opening" and isinstance(ops.get(ref), dict):
            eid = ops[ref].get("link")
            if isinstance(eid, str) and eid and (eid.startswith("cover.") or eid not in backwards):
                out[str(lk.get("id"))] = (eid, False)
    return out


# What can stand for a door: a contact sensor (binary_sensor of these classes, or none) or a cover of these. A blind,
# a shade, a curtain or a motion sensor never does.
DOOR_CONTACT_CLASSES = frozenset({"door", "opening", "garage_door", "window"})
DOOR_COVER_CLASSES = frozenset({"door", "garage", "gate"})


def door_like(entity_id: str, device_class: Any) -> bool:
    """Whether a linked entity can say a door is shut: a contact sensor or a door, garage door or gate cover."""
    if entity_id.startswith("binary_sensor."):
        return device_class is None or device_class in DOOR_CONTACT_CLASSES
    return entity_id.startswith("cover.") and device_class in DOOR_COVER_CLASSES


def closed_doors(sensors: dict[str, tuple[str, bool]], confirmed: Callable[[str], Any], now: float,
                 delay_s: float) -> dict[str, float]:
    """{door link id: since when it reads shut}: each tied door (door_sensors()) whose sensor's confirmed reading, as
    the map's walls take it (confirmed(entity id) -> (open, unflipped, from materials.opening_open through the
    coordinator's 2-poll debounce; since when that reading began; its device_class) or None), is shut as the door takes
    it (materials.as_read: its Invert, a cover never flipped) and has been for longer than delay_s. No confirmed reading
    (unavailable, unknown, a lock's word, a sensor on no map wall), or a sensor that is no door (door_like): the door
    stays walkable."""
    from .materials import as_read  # noqa: PLC0415
    out: dict[str, float] = {}
    for lid, (eid, inverted) in sensors.items():
        got = confirmed(eid)
        if not got:
            continue
        reading, since, device_class = got
        if (door_like(eid, device_class) and as_read(eid, reading, inverted) is False and since is not None
                and now - since > delay_s):
            out[lid] = since
    return out


class Graph:
    """The enabled links as the vote reads them. centres: {room: (x, y)} for the way's length (the speed cap).
    geometry: the rooms as drawn now ({name: geometry with floor_id}): each room's floor (a link's saved floors only for
    a room drawn nowhere) and its outline (whether two rooms touch)."""

    def __init__(self, links: list[dict], centres: dict[str, tuple[float, float]] | None = None,
                 geometry: dict | None = None) -> None:
        self.walk: dict[str, dict[str, str]] = {}
        self.ways: dict[frozenset, list[tuple[str, str]]] = {}     # each pair's walkable links, (kind, id)
        self.see: set[frozenset] = set()
        self.floor: dict[str, str] = {}
        self.known: set[str] = set()
        self.length: dict[frozenset, float] = {}
        self.centres = centres or {}
        self.polys: dict[str, list[tuple[float, float]]] = {}
        drawn: dict[str, str] = {}
        for name, geo in (geometry or {}).items():
            if isinstance(geo, dict):
                drawn[str(name)] = str(geo.get("floor_id") or "")
                P = _poly(geo)
                if P:
                    self.polys[str(name)] = P
        self._touch: dict[frozenset, bool] = {}
        for lk in links or ():
            if not isinstance(lk, dict) or lk.get("enabled") is False or lk.get("kind") not in KINDS:
                continue
            a, b, k = lk["a"], lk["b"], lk["kind"]
            fa, fb = drawn.get(a, lk.get("a_floor", "")), drawn.get(b, lk.get("b_floor", ""))
            self.floor.setdefault(a, fa)
            self.floor.setdefault(b, fb)
            if k == "loft":
                self.see.add(frozenset((a, b)))
                continue
            for x, y in ((a, b), (b, a)):
                nb = self.walk.setdefault(x, {})
                if nb.get(y) in (None, "divider"):
                    nb[y] = k
            self.ways.setdefault(frozenset((a, b)), []).append((k, str(lk.get("id") or "")))
            if k != "exterior" and fa == fb and b != OUTSIDE:
                self.known.update((a, b))
            m, ca, cb = _mid(lk), self.centres.get(a), self.centres.get(b)
            if ca and cb:
                L = math.dist(ca, m) + math.dist(m, cb) if m else math.dist(ca, cb)
                self.length[frozenset((a, b))] = min(L, self.length.get(frozenset((a, b)), math.inf))

    def hops(self, a: str, b: str, limit: int = 8) -> int | None:
        if a == b:
            return 0
        seen, q = {a}, deque([(a, 0)])
        while q:
            x, n = q.popleft()
            if n >= limit:
                continue
            for y in self.walk.get(x, {}):
                if y == b:
                    return n + 1
                if y not in seen:
                    seen.add(y)
                    q.append((y, n + 1))
        return None

    def path_m(self, a: str, b: str) -> float | None:
        """The shortest way between two rooms through their links, in metres, or None (no way, or no lengths)."""
        import heapq  # noqa: PLC0415
        dist, q = {a: 0.0}, [(0.0, a)]
        while q:
            d, x = heapq.heappop(q)
            if x == b:
                return d
            if d > dist.get(x, math.inf):
                continue
            for y in self.walk.get(x, {}):
                L = self.length.get(frozenset((x, y)))
                if L is None:
                    continue
                if d + L < dist.get(y, math.inf):
                    dist[y] = d + L
                    heapq.heappush(q, (d + L, y))
        return None

    def touch(self, a: str, b: str) -> bool:
        """Whether two rooms' outlines share TOUCH_MIN_M of wall or more (shared_m); a room drawn nowhere may: True."""
        pair = frozenset((a, b))
        if pair not in self._touch:
            P, Q = self.polys.get(a), self.polys.get(b)
            self._touch[pair] = P is None or Q is None or shared_m(P, Q) >= TOUCH_MIN_M
        return self._touch[pair]

    def shut_between(self, a: str, b: str, shut: Any) -> list[str]:
        """The door links between a and b that shut (closed_doors()) takes out of the walk."""
        return [i for k, i in self.ways.get(frozenset((a, b)), ()) if k == "door" and i in shut]

    def shared_doors(self, ids: Any) -> bool:
        """Whether any of these door links (the ones tied to a sensor) shares its two rooms with a walkable link that
        is none of them, so that shutting the doors never makes a move between them far."""
        return any(any(k == "door" and i in ids for k, i in w) and any(not (k == "door" and i in ids) for k, i in w)
                   for w in self.ways.values())

    def level(self, a: str | None, b: str | None, *, seconds: float | None = None, shut: Any = ()) -> str | None:
        """What a move from a to b is (LEVELS), or None where the graph knows nothing of either room on their floor, or
        the two touch with no link known between them. Rooms on two floors: "see" where a loft link joins them, else
        None (the floor's own rules; whatever links there are, stairs too, never make a floor change easier).
        seconds: since the device's last room change; a move faster than SPEED_MS along the way needs it all ("see").
        shut: the door links read shut now (closed_doors()); empty, the level is what it always was."""
        if not a or not b or a == b:
            return None
        pair = frozenset((a, b))
        if self.floor.get(a, "") != self.floor.get(b, ""):
            return "see" if pair in self.see else None    # the stairs are the floor rules' (stairs())
        k = self.walk.get(a, {}).get(b)
        closed = False
        if k and shut:
            left = [kk for kk, i in self.ways.get(pair, ()) if walkable(kk, i, shut)]
            k = ("divider" if all(kk == "divider" for kk in left) else "near") if left else None
            closed = not left
        if k:
            lvl = "divider" if k == "divider" else "near"
        elif pair in self.see:
            return "see"
        elif closed or (a in self.known and b in self.known and not self.touch(a, b)):
            lvl = "far"
        else:
            return None
        if seconds is not None and too_fast(self.path_m(a, b), seconds):
            return "see"
        return lvl


def centres(geometry: dict) -> dict[str, tuple[float, float]]:
    out = {}
    for name, geo in (geometry or {}).items():
        P = _poly(geo)
        if P:
            out[str(name)] = _centre(P)
    return out


# ── judged on the house's own spots ─────────────────────────────────────────────────────────────────────────────────

def old_level(geometry: dict, cs: dict[str, tuple[float, float]]) -> Callable[[str, str], str]:
    """The vote's rule without the graph: another floor, or rooms CENTRE_M apart, is far."""
    floor = {str(n): str((g or {}).get("floor_id") or "") for n, g in (geometry or {}).items() if isinstance(g, dict)}

    def lvl(a: str, b: str) -> str:
        if floor.get(a) != floor.get(b):
            return "far"
        ca, cb = cs.get(a), cs.get(b)
        return "far" if ca and cb and math.dist(ca, cb) > CENTRE_M else "near"
    return lvl


def _as_named(spot: Any, _shown: str) -> tuple[str, str]:
    """A spot given as its votes already: a room (a solved position in the room it votes for), or (the room it votes
    for, the room its solved position is in, "" none)."""
    return (spot, spot) if isinstance(spot, str) else (spot[0], spot[1])


def replay(spots: list[Any], level_of: Callable[[str, str], str], *, vote: tuple[int, int] = VOTE,
           times: list[float] | None = None, crossing: Callable[[str, str], tuple[bool, bool]] | None = None,
           named: Callable[[Any, str], tuple[str, str]] = _as_named) -> list[str]:
    """The room shown after each spot of one sitting, by the live vote's own rule for the votes a move needs
    (presence_rules.votes_needed), one spot standing for one vote window: a spot's room is the window's majority, two
    in a row the whole window. So a move is taken at the first spot of its run where it needs no more than the
    majority, at the second where it needs more.

    named(spot, shown): what the live vote has of the spot's poll with that room shown, (the room it votes for, the
    room its solved position is in: "" none). Whether the solved position is in the room the move is to is what lets
    a far move through on the majority live, and it is measured per spot, never assumed (judge(): from the spot's own
    reading, by the code live uses). level_of(a, b): the move's level (far where FAR); crossing(a, b): (outdoors
    crossed, floor changed), as the vote reads them; vote: the house's (window, majority); times: each spot's time,
    for how long the room shown has stood (none: longer than any rule asks about)."""
    window, majority = vote
    shown, since, run, n, out = "", None, "", 0, []
    for i, spot in enumerate(spots):
        t = times[i] if times else None
        g, solved = named(spot, shown)
        if g and g != shown:
            if not shown:
                shown, since, run, n = g, t, "", 0
            else:
                n = n + 1 if run == g else 1
                run = g
                outdoor, floor_change = crossing(shown, g) if crossing else (False, False)
                need = votes_needed(window, majority, far=level_of(shown, g) in FAR, outdoor=outdoor,
                                    floor_change=floor_change, solved_agrees=bool(solved) and solved == g,
                                    dwell_s=t - since if t is not None and since is not None else 999.0)
                if n >= (1 if need <= majority else 2):
                    shown, since, run, n = g, t, "", 0
        else:
            run, n = "", 0
        out.append(shown)
    return out


def _runs(rows: list[tuple[str, float, Any]]) -> list[list[Any]]:
    """rows (sender, time, anything) as sittings: one sender's, in time order, no two in a row SEQ_GAP_S apart."""
    out, by = [], {}
    for who, t, x in rows:
        by.setdefault(who, []).append((t, x))
    for _who, xs in sorted(by.items(), key=lambda kv: kv[0]):
        xs.sort(key=lambda r: r[0])
        cur, last = [], None
        for t, x in xs:
            if last is not None and t - last > SEQ_GAP_S:
                out.append(cur)
                cur = []
            cur.append(x)
            last = t
        if cur:
            out.append(cur)
    return out


def _sittings(rows: list[tuple[str, float, str, Any]]) -> list[list[tuple[str, Any, float]]]:
    """rows (sender, time, true room, spot) as sittings, each in time order: [(true, spot, time), ...]."""
    return _runs([(who, t, (true, spot, t)) for who, t, true, spot in rows])


def compare(sittings: list[list[tuple[str, Any, float]]], old: Callable, new: Callable, *, vote: tuple[int, int] = VOTE,
            crossing: Callable[[str, str], tuple[bool, bool]] | None = None,
            named: Callable[[Any, str], tuple[str, str]] = _as_named) -> dict[str, int]:
    """Both rules over the same sittings (replay, with the house's vote, the moves' crossings and each spot's poll as
    live has it): moves (spots after a sitting's first), each rule's rooms right and room changes, and the spots only
    the new rule had right (won) or only the old (lost)."""
    out = {"moves": 0, "before": 0, "after": 0, "won": 0, "lost": 0, "changes_before": 0, "changes_after": 0}
    for s in sittings:
        spots, times = [g for _t, g, _w in s], [w for _t, _g, w in s]
        a, b = (replay(spots, rule, vote=vote, times=times, crossing=crossing, named=named) for rule in (old, new))
        for i, (true, _g, _w) in enumerate(s):
            if i == 0 or not true:
                continue
            out["moves"] += 1
            ra, rb = a[i] == true, b[i] == true
            out["before"] += ra
            out["after"] += rb
            out["won"] += rb and not ra
            out["lost"] += ra and not rb
            out["changes_before"] += a[i] != a[i - 1]
            out["changes_after"] += b[i] != b[i - 1]
    return out


def judged(links: list[dict], by: str | None) -> list[dict]:
    """The links a set of spots can judge (judge()'s "by"), and so the ones the vote may read on its verdict
    (room_connections.usable): the robovac's spots never judge the links worked out of the robovac's own driving (source
    robovac: its map's passages, its tracks from room to room), which would only agree with themselves. Where the
    robovac's spots decided, those links stay out of the vote until the owner's spots can judge them."""
    return [lk for lk in links if by != "robot" or lk.get("source") != "robovac"]


def _clear(won: int, lost: int) -> bool:
    """An exact one-sided sign test: more spots won than lost, as many or more won no likelier than ODDS were the two
    rules as good (each spot that differs a coin's toss)."""
    n = won + lost
    return won > lost and sum(math.comb(n, k) for k in range(won, n + 1)) <= ODDS * 2 ** n


def judge(points: list[dict], site: Any, geometry: dict, links: list[dict], *, kind: str, readings: list[dict] | None = None,
          excluded: frozenset[str] = frozenset(), room_at: Callable[[float, float, str], str] | None = None,
          outdoor: frozenset[str] | None = None, vote: tuple[int, int] = VOTE,
          live: LivePoll | None = None) -> dict[str, Any]:
    """Is the graph better than the 8 m rule in this house? Each spot of the house's own (the owner's, the robovac's)
    is guessed by the solver with a model that never saw it or its neighbours (fabric_judge.judge, the floor by its two
    loudest receivers as positions take it), the spots of one sender (a robovac's clean) put in time order, and both
    rules replayed over them. {"use", "why" ("better", "kept", "too_few"), "by", "moves", "before", "after", "won",
    "lost", "changes_before", "changes_after", "sig"}: used only when clearly better on the deciding set (the owner's
    spots, the robovac's where those are too few) and not clearly worse on the other. The robovac's spots are replayed
    without the links worked out of its own driving (judged()), and where they decide, the vote reads the links without
    them too. fabric_judge tests MAX_SPOTS of a set at most: here whole sittings (as many as that holds, the last cut
    short), since spots picked one by one leave a sitting's neighbours far apart in time, which the replay would take
    for one vote window after the next. outdoor: the house's outdoor rooms the vote reads (positioning_outdoor_rooms;
    an Outside floor's rooms are outdoors always): a move into or out of the outdoors is far by both rules, as the
    vote's outdoor rule decides it (every vote) before the graph is asked. vote: the house's room vote (window,
    majority: presence_rules.vote_size), replayed by the live vote's own rule (replay).

    Each spot's poll is what live would have had from that spot's reading (live: LivePoll): the room its solved
    position is in (held for the room shown inside Path A's margin), and the room it votes for: the fingerprint
    match's where live asks it and the solved position is in no room (or the match is preferred), held out as the
    solver is (heldout.HeldOutMatch); else the solved room; else room scoring's. So "the solved position agrees", which
    lets a far move through on the majority live, is measured per spot: the graph is judged where it matters live,
    on the polls whose solved position is elsewhere or in no room. What live adds after these (the signal map, sensor
    fusion, adaptive learning's tie-break, Still things stay, Unsure) reads the house's state at the time, and is not
    replayed, as before."""
    import random  # noqa: PLC0415
    from datetime import datetime  # noqa: PLC0415

    from . import fabric_judge as fj  # noqa: PLC0415
    from .presence_rules import loudest_two  # noqa: PLC0415
    cs = centres(geometry)
    plain = old_level(geometry, cs)
    floor_at = {str(n): str((g or {}).get("floor_id") or "") for n, g in (geometry or {}).items() if isinstance(g, dict)}
    out_rooms = frozenset(outdoor or ())

    def crosses(a: str, b: str) -> bool:
        """presence_coordinator._is_outdoor_room on one side only."""
        return (a in out_rooms or is_outdoor(floor_at.get(a))) != (b in out_rooms or is_outdoor(floor_at.get(b)))

    def crossing(a: str, b: str) -> tuple[bool, bool]:
        """(outdoors crossed, floor changed), as the vote reads a move."""
        fa, fb = floor_at.get(a), floor_at.get(b)
        return crosses(a, b), bool(fa and fb and fa != fb)

    def old(a: str, b: str) -> str:
        return "far" if crosses(a, b) else plain(a, b)

    def rule(graph: Graph) -> Callable[[str, str], str]:
        return lambda a, b: "far" if crosses(a, b) else graph.level(a, b) or plain(a, b)
    new = {name: rule(Graph(judged(links, name), cs, geometry)) for name in ("own", "robot")}

    when: dict[str, tuple[str, float]] = {}
    for src in (points or [], readings or []):
        for p in src:
            try:
                t = datetime.fromisoformat(str(p.get("collected_at"))).timestamp()
            except (TypeError, ValueError):
                continue
            who = str(p.get("outing") or p.get("device_id") or "")
            when[str(p.get("id"))] = (who, t)

    def floor_of(v: dict) -> str:
        sc = loudest_two([(site.positions[s][2], r) for s, r in v["rx"].items() if s in site.positions and not is_outdoor(site.positions[s][2])])
        return max(sc, key=lambda f: sc[f]) if sc else v["floor_id"]

    def stamp(v: dict) -> tuple[str, float] | None:
        ts = [when[i] for i in v.get("ids") or () if i in when]
        return (ts[0][0] or v.get("sender") or "", min(t for _w, t in ts)) if ts else None

    def pick(vs: list[dict]) -> list[int]:
        runs = _runs([(*st, i) for i, st in ((i, stamp(v)) for i, v in enumerate(vs)) if st])
        random.Random(fj._SEED).shuffle(runs)
        out: list[int] = []
        for r in runs:
            out += r[:fj.MAX_SPOTS - len(out)]
        return sorted(out)

    rows: dict[str, list] = {"own": [], "robot": []}
    # room_at: the lookup live positions name rooms with (fabric_judge.rooms; positioning_innermost_room's).
    room_at = room_at or fj.rooms(geometry)
    live = live or LivePoll()
    source_area, source_floor = live.source_area or {}, live.source_floor or {}
    known = set(geometry or {}) | set(source_area.values())
    floor_rooms: dict[str, dict] = {}
    for n, g in (geometry or {}).items():
        if isinstance(g, dict):
            floor_rooms.setdefault(str(g.get("floor_id") or "main"), {})[n] = g
    match = None
    if live.fingerprints and not live.forest:
        from .heldout import HeldOutMatch  # noqa: PLC0415
        match = HeldOutMatch(points or [], excluded, site)

    def each(name: str, v: dict, true_room: str, on: str, got: Any, room: str) -> None:
        st = stamp(v)
        if not st:
            return
        knn = ""
        if match is not None:
            k = match.locate(v["rx"], match.held_out(v["x_m"], v["y_m"], v["floor_id"], ids=v.get("ids") or ()))
            knn = fingerprint_room(k, room_at)
            if not (knn and float((k or {}).get("confidence") or 0.0) >= KNN_SAYS and knn in known):
                knn = ""
        rows[name].append((*st, true_room, (room, (got[0], got[1], on) if got else None, knn, dict(v["rx"]))))

    def is_out(r: str) -> bool:
        return r in out_rooms or is_outdoor(floor_at.get(r))

    def adjust(shown: str) -> Callable[[str, str, float], float]:
        def f(_src: str, r: str, rssi: float) -> float:
            # The outdoors' handicap from a room shown indoors (another floor's loss is live.floor_loss's: not had).
            return rssi - 15.0 if shown and not is_out(shown) and is_out(r) else rssi
        return f

    def margin(best: str, shown: str) -> float:
        fb, fs = floor_at.get(best, ""), floor_at.get(shown, "")
        cb, cc = cs.get(best), cs.get(shown)
        return scoring_margin_db(fb, fs, outdoor_rooms_on=bool(out_rooms), outdoor_differs=is_out(best) != is_out(shown),
                                 apart_m=math.dist(cb, cc) if cb and cc and fb == fs else None)

    def named(spot: tuple, shown: str) -> tuple[str, str]:
        """The spot's poll with `shown` shown, as presence_coordinator._smooth_room names it: (vote, solved room)."""
        solved, at, knn, rx = spot
        if at is not None and shown and spatial_margin(floor_rooms.get(str(at[2] or "main")) or {}, solved, shown,
                                                       at[0], at[1]) is not None:
            solved = shown
        if live.forest and (not solved or live.prefer_fingerprints):
            return "", solved               # the random forest's answer: not had
        if knn and (not solved or live.prefer_fingerprints):
            return knn, solved
        if solved:
            return solved, solved
        if live.floor_loss and any(source_floor.get(src) and floor_at.get(source_area.get(src) or "")
                                   and source_floor[src] != floor_at[source_area[src]] for src in rx):
            return "", solved               # adaptive learning's loss between floors, as learned then: not had
        return scored_room(room_scores(rx.items(), source_area, adjust(shown)), shown, margin) or "", solved

    fj.judge(points, site, room_at, readings=readings, kinds=(kind,), excluded=excluded,
             floor_of=floor_of, each=each, pick=pick)
    res = {name: compare(_sittings(r), old, new[name], vote=vote, crossing=crossing, named=named)
           for name, r in rows.items()}
    out: dict[str, Any] = {"use": False, "why": "too_few", "by": None, "sig": signature(links)}
    own_min, robot_min = fj.OWN_MIN, fj.ROBOT_MIN       # the radio model's test asks as many of each set
    by = "own" if res["own"]["moves"] >= own_min else "robot" if res["robot"]["moves"] >= robot_min else None
    if by is None:
        out.update(res["own"] if res["own"]["moves"] >= res["robot"]["moves"] else res["robot"])
        return out
    other = "robot" if by == "own" else "own"
    o = res[other]
    worse = o["moves"] >= (robot_min if other == "robot" else own_min) and _clear(o["lost"], o["won"])
    use = _clear(res[by]["won"], res[by]["lost"]) and not worse
    out.update(res[by], use=use, why="better" if use else "kept", by=by)
    return out


# ── the opt-in report ───────────────────────────────────────────────────────────────────────────────────────────────

def report(stored: Any, verdict: Any = None) -> dict[str, str] | None:
    """env.room_connections: how many links of each kind, derived and the owner's, edited and turned off, as count
    bands (heldout.COUNT_BUCKETS); and the house's test of it (judged only while the setting is on), where it was made
    for the links stored now: its answer and the rooms right before and after as bands (heldout.ROOM_BUCKETS). Never a
    room, a place or an id. None: no links."""
    from .heldout import count_bucket, room_bucket  # noqa: PLC0415
    links = clean(stored)["links"]
    if not links:
        return None
    out: dict[str, str] = {}
    for k in KINDS:
        n = sum(1 for lk in links if lk["kind"] == k)
        if n:
            out[k] = count_bucket(n) or "0"
    for word, n in (("derived", sum(1 for lk in links if lk["source"] != "owner")),
                    ("owner", sum(1 for lk in links if lk["source"] == "owner")),
                    ("edited", sum(1 for lk in links if lk.get("edited"))),
                    ("off", sum(1 for lk in links if not lk["enabled"]))):
        out[word] = count_bucket(n) or "0"
    if isinstance(verdict, dict) and verdict.get("why") in ("better", "kept", "too_few") and verdict.get("sig") == signature(links):
        out["test"] = verdict["why"]
        m = verdict.get("moves")
        if isinstance(m, int) and m > 0:
            for word in ("before", "after"):
                b = room_bucket(100.0 * (verdict.get(word) or 0) / m)
                if b:
                    out[word] = b
    return out
