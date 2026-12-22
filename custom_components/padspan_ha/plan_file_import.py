# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
Plan files from other apps ("More imports", approved by the owner 2026-11-23; free, as all plan making is):
Easy Floorplan's card YAML, DXF drawings and Floorplanner's FML. Each is read into roomplan_import's contract
({levels, rooms, warnings, source, walls, openings, objects, heights_m}), so Mapping → Upload's "Import a plan from
another app" goes down the room scan's own path (ws_maps.ws_maps_scan_create: plan_frame, scan_plan_png, the plan
saved to scale, the file's rooms kept as outlines a Home Assistant room can take). No second pipeline, and nothing
is written here. Rooms stay Home Assistant areas: the file's rooms are outlines to link, never new rooms.

Added to the contract: "file" (which format), "scale" ("file": its own unit; "typed": the width the person typed;
"doors": estimated from its doors) and "skipped" [{"what", "n"}], what was left out, by kind (views/rough_plan.js
says each in the panel's language). parse_plan_file picks the format from the bytes and hands anything else to
roomplan_import.parse_roomplan, so a RoomPlan scan reads exactly as before.

Where each format comes from (read for this, nothing guessed beyond what is noted):
  Easy Floorplan  the card's configuration reference, github.com/nicosandller/easy-floorplan docs/configuration.md:
                  walls {x1, y1, x2, y2}, openings {type door|window|passage|skylight, x, y, length, angle in
                  degrees}, areas {points [{x, y}], name, haArea (a Home Assistant area id)}, items (devices, each
                  with its entity), furniture, texts, trackers; several floors under `floors` ({id, name, haFloor,
                  and the same lists}) or one plan at the top. Coordinates are "canvas units" with no length
                  behind them, y down, so the scale is the width typed or, failing that, the doors (DOOR_M wide).
                  Its docs warn Home Assistant's editor can save the `y` key as `true`: read too.
  DXF             AutoCAD's DXF reference: ASCII group-code pairs; $INSUNITS (header, group 70) gives the unit;
                  LWPOLYLINE (70 bit 1 closed, 10/20 vertices, 42 bulge), POLYLINE with VERTEX ... SEQEND, LINE
                  (10/20, 11/21), TEXT and MTEXT (10/20, 1). Y runs up, so it is turned over. Closed polylines are
                  rooms (as NextFloor and NeonPlan read them), named by a text inside them; open ones and lines
                  are walls. Binary DXF and DWG are refused with what to do instead.
  Floorplanner    the FML v3.0 "persistent" JSON, floorplanner.readme.io/reference/v30-specification: Project
                  {floors [{id, name, level, designs [{walls, areas, items, labels, lines, dimensions,
                  surfaces}]}]}, walls {a {x, y}, b {x, y}, c (a curve's control point), openings [{type, t 0-1
                  along a→b, width}]}, areas {poly [{x, y}], name, customName}; centimetres, y down. The opening
                  width's unit is not stated there: taken as centimetres like everything else. Its export (Quick
                  Export) is a zip holding the .fml; the older XML FML is refused with a clear message.

No real export of any of the three was available while this was written: the tests use small files made for them
in these structures. As with the RoomPlan and Sweet Home 3D readers, the first real file is the true test.
"""

import io
import json
import math
import re
import zipfile
import zlib
from typing import Any

from . import plan_geom as G
from . import roomplan_import as RP

DOOR_M = 0.85                  # an Easy Floorplan door's width, when the doors are all the scale there is
MIN_ROOM_M2 = 1.0              # a closed shape smaller than this is no room (a column, a cupboard, a symbol)
THIN_M = 0.5                   # ...and one thinner than this on average is a wall drawn as an outline
MAX_ROOMS = 60                 # the rooms a plan keeps (ws_maps_scan_create)
FML_MAX_BYTES = 20_000_000     # an .fml inside a zip, inflated, at most
_NODE_BUDGET = 50_000          # dicts and lists looked through for the card in a whole dashboard's YAML

# $INSUNITS (AutoCAD's header variable): code → metres. 0 is "unitless", and so is anything not listed.
DXF_UNITS = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0, 10: 0.9144, 14: 0.1}

SKIP_KINDS = ("devices", "furniture", "annotations", "small_shapes", "thin_shapes", "curves", "other_designs",
              "rooms_over", "bad", "other")


class PlanFileError(RP.RoomPlanParseError):
    """A plan file that can't be drawn. `code` as RoomPlanParseError's, and: "need_size" (no unit and nothing to
    judge one by: the width is asked for), "pick_level" (several floors in the file: `levels` says which), "empty"
    (nothing to draw). `why`, where there is more to say than the code: "binary_dxf", "dwg", "fml_xml", "sh3d",
    "no_card", "dxf_no_unit" (the panel says each in its language, views/rough_plan.js)."""

    def __init__(self, message: str, code: str = "unreadable", levels: list[dict] | None = None, why: str = "") -> None:
        super().__init__(message, code)
        self.levels = levels or []
        self.why = why


# ── Choosing the format ─────────────────────────────────────────────────────────────────────────────────────────────

def parse_plan_file(data: bytes, *, across_m: float | None = None, level: str | None = None, floor_id: str | None = None,
                    area_names: dict[str, str] | None = None, storey_links: dict[str, str] | None = None) -> dict[str, Any]:
    """Any plan file Mapping → Upload takes, by its bytes: a RoomPlan scan (USDZ or JSON), Easy Floorplan YAML, a DXF
    or Floorplanner's FML (or its zip). `across_m`: the drawing's width, for a file with no unit. `level`: which of
    the file's floors (an id from PlanFileError.levels); unsaid, the one linked to `floor_id`, else the only one.
    `area_names`: Home Assistant's {area id: name}, to name an Easy Floorplan room by the area it is linked to.
    `storey_links`: a RoomPlan scan's storeys already linked to floors of the house ({level id: floor id}: the same
    file drawn on another floor before, scan_history.storey_links), so its storey for `floor_id` is drawn unasked."""
    if data[:2] == b"PK":
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except (zipfile.BadZipFile, ValueError, OSError):
            names = []
        if "Home.xml" in names or "Home" in names:
            raise PlanFileError("This is a Sweet Home 3D file. Import it in Mapping → Layout with 📐 Import floorplan.", "not_scan", why="sh3d")
        if any(n.lower().endswith(".fml") for n in names):
            return _done(parse_floorplanner(data, level=level), "floorplanner")
        parsed = _roomplan(data, level, floor_id, storey_links)   # a USDZ, or a scanning app's Full Dataset ZIP (its room.json)
        return _done(parsed, "json" if parsed.get("dataset") else "usdz")
    if data.startswith(b"AutoCAD Binary DXF"):
        raise PlanFileError("This is a binary DXF. Save it again as an ASCII (text) DXF and pick that.", "unreadable", why="binary_dxf")
    if re.match(rb"AC10\d\d", data[:6]):
        raise PlanFileError("This is a DWG drawing. Save or export it as DXF and pick that.", "unreadable", why="dwg")
    text = _text(data)
    if _looks_dxf(text):
        return _done(parse_dxf(text, across_m=across_m), "dxf")
    head = text.lstrip()[:400]
    if head.startswith("<"):
        if re.search(r"<(project|design|floorplanner)\b", head):
            raise PlanFileError("This is Floorplanner's older XML form of FML, which PadSpan doesn't read. "
                                "Export the project again (Quick Export) for the newer JSON form.", "unreadable", why="fml_xml")
        return _done(_roomplan(data, level, floor_id, storey_links), "json")   # not JSON either: RoomPlan's reader says so
    if head.startswith(("{", "[")):
        try:
            doc = json.loads(text)
        except (ValueError, RecursionError):
            doc = None
        if isinstance(doc, dict) and _is_fml(doc):
            return _done(_floorplanner_doc(doc, level=level), "floorplanner")
        card = _find_card(doc) if doc is not None else None
        if card is not None:
            return _done(_easy_floorplan_card(card, across_m=across_m, level=level, floor_id=floor_id, area_names=area_names), "easy_floorplan")
        return _done(_roomplan(data, level, floor_id, storey_links), "json")
    return _done(parse_easy_floorplan(text, across_m=across_m, level=level, floor_id=floor_id, area_names=area_names), "easy_floorplan")


def _roomplan(data: bytes, level: str | None, floor_id: str | None, links: dict[str, str] | None) -> dict[str, Any]:
    """A RoomPlan scan: one storey of it, as every plan here is one floor (roomplan_import._storeys, 2026-12-21). The
    storey asked for; else the only one with anything on it, or the one linked to `floor_id`; else the person is asked
    (PlanFileError "pick_level", the storeys as its levels).
    A storey with no wall or room on it (a chair or a flight the phone caught going up the stairs) is none to draw, to
    ask about or to send to another floor: `levels` is the storeys with walls or rooms, as the question lists them. Review
    2026-12-21: a file of several storeys only one of which had any was read as every storey together, so that one was
    drawn with no storey said and its heights (its lofts and stairs) left out; and a storey picked kept the empty ones in
    `levels`, each then said to go on another floor. Now the one is read alone, as a picked one is, and said as drawn."""
    parsed = RP.parse_roomplan(data, level)
    whole = RP.parse_roomplan(data) if parsed.get("level") else parsed      # every storey read: those with anything on them
    if not whole.get("storeys"):
        return parsed                                                       # a scan of one storey: as it always was
    drawable = [lv["id"] for lv in whole["levels"]]
    if not parsed.get("level"):
        parsed = RP.parse_roomplan(data, _choose(whole["levels"], drawable, None, floor_id, links))
    parsed["levels"] = [lv for lv in parsed["levels"] if lv["id"] in drawable or lv["id"] == parsed["level"]]
    return parsed


def _done(parsed: dict[str, Any], file: str) -> dict[str, Any]:
    parsed["file"] = file
    parsed.setdefault("skipped", [])
    parsed.setdefault("scale", "file")
    return parsed


# ── A unit slip (the owner's pick, 2026-12-20, research report section 9) ──────────────────────────────────────────
# A DXF says its unit in its header, and a header can be wrong: a feet-for-metres slip is a factor of about 3.28, an
# inches one about 39. A RoomPlan scan is ARKit's metres and an Easy Floorplan or Floorplanner plan has its own scale,
# so only a DXF is checked, and only one sized by its header's unit (a width typed is the person's own: never doubted).
# Only the slip its header can make is looked for (UNIT_OFFERED): a header in metres may hide feet or inches, one in
# feet or inches may hide metres; a header in millimetres (OpenPlan3D's) or centimetres is taken as it says (review
# 2026-12-20: a WC, a closet or a pantry drawn in millimetres was said to be "in metres, not feet").
# It looks slipped when its one room is no drawn room's size on the floor (the autoplace's band,
# roomplan_import.PLACE_ROOM_SIZES) but is one's read in another unit: its width and depth both within a tenth, and no
# drawn room within 2.5 times its area as it is; or, with no such room, when it is no plausible size and is one in
# another unit: a room 0.9-150 m² (a closed shape under 1 m² is no room at all: MIN_ROOM_M2), a floor 2-60 m across.
# One closed shape is a room unless it is larger than a room or walls stand inside it: then it is a floor's outline (a
# house drawn as its outside wall with the inner walls as lines), checked as a floor is. Review 2026-12-20: by area alone
# a metres 12 x 11 m house with its inner walls was flagged as feet. A scan's room has hardly any wall inside (Polycam's
# sample: 2.3 m of its 55 walls); a house plan has many (INSIDE_WALLS_M). Left as it was, on purpose: a room over about
# 14 m² drawn in feet under a metres header reads over 150 m², so as an outline, and isn't called slipped; a lone outline
# that size is as likely a house in metres; such a scan fits no drawn room, which the scan's correction then shows.
# Said, never done: "Read it in feet" sends the file again with unit_fix (rescale).
UNIT_FIXES: dict[str, float] = {"ft": 0.3048, "in": 0.0254, "m_ft": 1 / 0.3048, "m_in": 1 / 0.0254}
UNIT_OFFERED: dict[float, tuple[str, ...]] = {1.0: ("ft", "in"), 0.3048: ("m_ft",), 0.0254: ("m_in",)}
UNIT_ROOM_M2, UNIT_FLOOR_M = (0.9, 150.0), (2.0, 60.0)
INSIDE_WALLS_M, INSIDE_CLEAR_M = 5.0, 0.3     # this much wall length inside, this far in from its outline: a floor's


def unit_slip(parsed: dict[str, Any], house_rooms: dict[str, list] | None = None) -> str | None:
    """A DXF's likely unit slip, a key of UNIT_FIXES (the numbers read as metres are feet: "ft"; inches: "in"; read as
    feet or inches but metres: "m_ft", "m_in"), or None. Only for a DXF sized by its header's unit (parsed "unit_m")."""
    if parsed.get("file") != "dxf" or parsed.get("scale") != "file":
        return None
    fixes = {k: UNIT_FIXES[k] for k in UNIT_OFFERED.get(parsed.get("unit_m"), ())}
    pts = [p for w in parsed.get("walls") or [] for p in (w["a_m"], w["b_m"])] + [p for r in parsed.get("rooms") or [] for p in r["points_m"]]
    if not fixes or not pts:
        return None
    rooms = [r["points_m"] for r in parsed.get("rooms") or [] if len(r.get("points_m") or []) >= 3]
    one = (len(rooms) == 1 and _area(rooms[0]) <= UNIT_ROOM_M2[1]                  # larger, or with walls inside:
           and _walls_inside(rooms[0], parsed.get("walls") or []) < INSIDE_WALLS_M)  # a floor's outline
    lo, hi = RP.PLACE_ROOM_SIZES
    drawn = [_area(P) for P in (house_rooms or {}).values() if len(P) >= 3 and _area(P) > 0]
    if one and drawn:
        a = _area(rooms[0])
        if any(lo <= a / d <= hi for d in drawn):
            return None
        # A room of a plausible size is called slipped only when, in the other unit, it is nearly a drawn room's width and
        # depth both, and it is nowhere near any as it is (a bathroom on a floor whose small rooms aren't drawn is no slip).
        plausible = UNIT_ROOM_M2[0] <= a
        mine = _sides(rooms[0])
        alike = lambda P, f: plausible is False or all(0.9 <= x * f / y <= 1.11 for x, y in zip(mine, _sides(P)))  # noqa: E731
        band = (0.9, 1.11) if plausible else (0.75, 1.33)
        near = [(abs(math.log(a * f * f / _area(P))), k) for k, f in fixes.items() for P in (house_rooms or {}).values()
                if len(P) >= 3 and _area(P) > 0 and band[0] <= a * f * f / _area(P) <= band[1] and alike(P, f)]
        if near and not (plausible and any(0.4 <= a / d <= 2.5 for d in drawn)):
            return min(near)[1]
    if one:
        size, (low, high), power = _area(rooms[0]), UNIT_ROOM_M2, 2
    else:
        size = max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts))
        (low, high), power = UNIT_FLOOR_M, 1
    if low <= size <= high:
        return None
    fits = [(abs(math.log(size * f ** power) - math.log(math.sqrt(low * high))), k) for k, f in fixes.items() if low <= size * f ** power <= high]
    return min(fits)[1] if fits else None


def _walls_inside(P: list, walls: list) -> float:
    """The length of wall standing inside the closed shape P, clear of its outline by INSIDE_CLEAR_M (unit_slip: a room's
    own walls lie on its outline; a floor's outline has the inner walls inside)."""
    edges = [(P[i - 1], P[i]) for i in range(len(P))]
    total = 0.0
    for w in walls:
        a, b = w["a_m"], w["b_m"]
        mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        if G.inside(mid[0], mid[1], P) and min(G._seg_dist(mid, e0, e1) for e0, e1 in edges) > INSIDE_CLEAR_M:  # noqa: SLF001
            total += math.dist(a, b)
    return total


def _sides(P: list) -> tuple[float, float]:
    """A room's width and depth along its own walls, the shorter first."""
    t = RP._main_turn([(P[i - 1], P[i]) for i in range(len(P))])  # noqa: SLF001
    c, s = math.cos(t), math.sin(t)
    us, vs = [p[0] * c - p[1] * s for p in P], [p[0] * s + p[1] * c for p in P]
    return tuple(sorted((max(us) - min(us), max(vs) - min(vs))))


def rescale(parsed: dict[str, Any], f: float) -> dict[str, Any]:
    """The plan read in another unit: every length in it times `f` (a unit slip put right, unit_slip)."""
    pt = lambda p: [round(p[0] * f, 4) + 0.0, round(p[1] * f, 4) + 0.0]  # noqa: E731
    out = dict(parsed)
    out["walls"] = [{**w, "a_m": pt(w["a_m"]), "b_m": pt(w["b_m"])} for w in parsed.get("walls") or []]
    out["rooms"] = [{**r, "points_m": [pt(p) for p in r["points_m"]]} for r in parsed.get("rooms") or []]
    out["openings"] = [{**o, "a_m": pt(o["a_m"]), "b_m": pt(o["b_m"]),
                        **{k: o[k] * f for k in ("width_m", "sill_m", "head_m") if isinstance(o.get(k), (int, float))}}
                       for o in parsed.get("openings") or []]
    out["objects"] = [{**o, "center_m": pt(o["center_m"]), "size_m": [v * f for v in o["size_m"]],
                       **({"height_m": o["height_m"] * f} if isinstance(o.get("height_m"), (int, float)) else {})}
                      for o in parsed.get("objects") or []]
    out["heights_m"] = [h * f for h in parsed.get("heights_m") or []]
    return out


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")          # an older DXF is written in the Windows code page


# ── Shared ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        f = float(v)
    except ValueError:
        return None
    return f if math.isfinite(f) else None


def _area(pts: list[list[float]]) -> float:
    return abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(pts, pts[1:] + pts[:1]))) / 2


def _perimeter(pts: list[list[float]]) -> float:
    return sum(math.dist(p, q) for p, q in zip(pts, pts[1:] + pts[:1]))


class _Out:
    """What a reader gathers: levels, rooms, walls, openings, skipped (by kind) and warnings, in metres."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.rooms: list[dict[str, Any]] = []
        self.walls: list[dict[str, Any]] = []
        self.openings: list[dict[str, Any]] = []
        self.objects: list[dict[str, Any]] = []
        self.skipped: dict[str, int] = {}
        self.warnings: list[str] = []
        self.outline: dict[str, Any] | None = None    # a room read from its walls: how its outline closed, or why not
        self._edges: set[tuple] = set()

    def skip(self, what: str, n: int = 1) -> None:
        if n > 0:
            self.skipped[what] = self.skipped.get(what, 0) + n

    def wall(self, a: list[float], b: list[float]) -> None:
        a, b = [round(a[0], 3) + 0.0, round(a[1], 3) + 0.0], [round(b[0], 3) + 0.0, round(b[1], 3) + 0.0]   # never -0.0
        key = tuple(sorted((tuple(a), tuple(b))))
        if a != b and key not in self._edges:                # two rooms' shared edge is one wall
            self._edges.add(key)
            self.walls.append({"a_m": a, "b_m": b})

    def room(self, name: str | None, pts: list[list[float]], level_id: str, edges_are_walls: bool = False) -> None:
        if len(self.rooms) >= MAX_ROOMS:
            self.skip("rooms_over")
            return
        self.rooms.append({"name": (name or None), "level_id": level_id, "points_m": [[round(x, 3) + 0.0, round(y, 3) + 0.0] for x, y in pts]})
        if edges_are_walls:
            for a, b in zip(pts, pts[1:] + pts[:1]):
                self.wall(a, b)

    def result(self, levels: list[dict], level_id: str, scale: str = "file") -> dict[str, Any]:
        if not self.rooms and not self.walls:
            raise PlanFileError("Nothing to draw: no walls or rooms were found in this file.", "empty")
        if not self.walls:                                   # rooms and no wall: the rooms' edges are what is drawn
            for r in self.rooms:
                pts = r["points_m"]
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    self.wall(a, b)
        if not self.rooms:
            self.warnings.append("No rooms with a usable outline were found in this file")
        return {"levels": levels, "level": level_id, "rooms": self.rooms, "warnings": self.warnings, "source": self.source,
                "walls": self.walls, "openings": self.openings, "objects": self.objects, "heights_m": [], "scale": scale,
                "skipped": [{"what": k, "n": self.skipped[k]} for k in SKIP_KINDS if self.skipped.get(k)]}


def _ring(pts: list[list[float]]) -> list[list[float]]:
    return RP._clean_ring(pts)  # noqa: SLF001 — the RoomPlan reader's own: duplicates out, the ring left open


def _choose(levels: list[dict], with_content: list[str], level: str | None, floor_id: str | None,
            linked: dict[str, str] | None = None) -> str:
    """The file's floor to draw: the one asked for, else the only one with anything on it, else the one linked to
    the Home Assistant floor chosen. Otherwise the person is asked (PlanFileError "pick_level")."""
    ids = [lv["id"] for lv in levels]
    if level is not None and level in ids:
        return level
    if level is None:
        if len(with_content) == 1:
            return with_content[0]
        if not with_content:
            raise PlanFileError("Nothing to draw: no walls or rooms were found in this file.", "empty")
        hit = [i for i in with_content if floor_id and (linked or {}).get(i) == floor_id]
        if len(hit) == 1:
            return hit[0]
    raise PlanFileError("This file has several floors. Choose which one to draw.", "pick_level",
                        [lv for lv in levels if lv["id"] in with_content])


# ── Easy Floorplan ──────────────────────────────────────────────────────────────────────────────────────────────────

CARD_TYPE = "custom:easy-floorplan-card"


def parse_easy_floorplan(text: str, *, across_m: float | None = None, level: str | None = None, floor_id: str | None = None,
                         area_names: dict[str, str] | None = None) -> dict[str, Any]:
    """Easy Floorplan's card configuration (the card alone, or a whole dashboard's YAML holding it) into the
    contract. Raises PlanFileError when it isn't YAML, holds no such card, or has nothing to scale it by."""
    import yaml  # noqa: PLC0415 — Home Assistant ships PyYAML; only this reader needs it
    try:
        doc = yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))  # noqa: S506 — a safe loader
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise PlanFileError("This file could not be read: it is not a plan file PadSpan knows "
                            "(RoomPlan, Easy Floorplan YAML, DXF or Floorplanner FML).", "unreadable") from exc
    if not isinstance(doc, (dict, list)):
        raise PlanFileError("This file could not be read: it is not a plan file PadSpan knows "
                            "(RoomPlan, Easy Floorplan YAML, DXF or Floorplanner FML).", "unreadable")
    card = _find_card(doc)
    if card is None:
        raise PlanFileError("No Easy Floorplan card was found in this file. In the dashboard, edit the card, open "
                            "its code editor and copy all of it into the file.", "not_scan", why="no_card")
    return _easy_floorplan_card(card, across_m=across_m, level=level, floor_id=floor_id, area_names=area_names)


def _looks_card(d: dict) -> bool:
    if d.get("type") == CARD_TYPE:
        return True
    if "type" in d:
        return False
    walls = d.get("walls")
    floors = d.get("floors")
    return (isinstance(walls, list) and any(isinstance(w, dict) and "x1" in w for w in walls[:20])) or \
        (isinstance(floors, list) and any(isinstance(f, dict) and isinstance(f.get("walls"), list) for f in floors[:20]))


def _find_card(doc: Any) -> dict | None:
    """The card: the document itself, or the first such card found in it (a whole dashboard pasted), looked through
    breadth first and no further than _NODE_BUDGET dicts and lists, so a file built to be endless ends."""
    queue, seen = [doc], 0
    while queue and seen < _NODE_BUDGET:
        node = queue.pop(0)
        seen += 1
        if isinstance(node, dict):
            if _looks_card(node):
                return node
            queue.extend(v for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            queue.extend(v for v in node if isinstance(v, (dict, list)))
    return None


def _xy(d: Any) -> tuple[float, float] | None:
    """An Easy Floorplan point: `x` and `y`, the y also as Home Assistant's editor may save it (`true`)."""
    if not isinstance(d, dict):
        return None
    x = _num(d.get("x"))
    y = next((v for v in (_num(d.get(k)) for k in ("y", True, "true")) if v is not None), None)
    return (x, y) if x is not None and y is not None else None


def _list(d: dict, key: str) -> list:
    v = d.get(key)
    return v if isinstance(v, list) else []


def _easy_floorplan_card(card: dict, *, across_m: float | None, level: str | None, floor_id: str | None,
                         area_names: dict[str, str] | None) -> dict[str, Any]:
    floors = [f for f in _list(card, "floors") if isinstance(f, dict)]
    if floors:
        levels = [{"id": str(f.get("id") or f"floor_{i + 1}"), "name": str(f.get("name") or f.get("id") or f"Floor {i + 1}"),
                   "elevation_m": 0.0} for i, f in enumerate(floors)]
        by_id = {lv["id"]: f for lv, f in zip(levels, floors)}
        linked = {lv["id"]: str(f.get("haFloor")) for lv, f in zip(levels, floors) if f.get("haFloor")}
    else:
        levels = [{"id": "plan", "name": str(card.get("title") or "Plan"), "elevation_m": 0.0}]
        by_id, linked = {"plan": card}, {}
    content = [i for i, f in by_id.items() if _list(f, "walls") or _list(f, "areas")]
    chosen = _choose(levels, content, level, floor_id, linked)
    fl = by_id[chosen]

    # The drawing in its own units first, then one scale for all of it.
    walls_u: list[tuple[tuple[float, float], tuple[float, float]]] = []
    out = _Out("easy_floorplan")
    for w in _list(fl, "walls"):
        a = (_num(w.get("x1")), _num(w.get("y1"))) if isinstance(w, dict) else (None, None)
        b = (_num(w.get("x2")), _num(w.get("y2"))) if isinstance(w, dict) else (None, None)
        if None in a or None in b:
            out.skip("bad")
            continue
        walls_u.append((a, b))   # type: ignore[arg-type]
    rooms_u: list[tuple[str | None, list[tuple[float, float]]]] = []
    for ar in _list(fl, "areas"):
        pts = [_xy(p) for p in _list(ar, "points")] if isinstance(ar, dict) else []
        if len(pts) < 3 or any(p is None for p in pts):
            out.skip("bad")
            continue
        ha = str(ar.get("haArea") or "")
        rooms_u.append(((area_names or {}).get(ha) or str(ar.get("name") or "").strip() or None, pts))   # type: ignore[arg-type]
    doors_u: list[float] = []
    openings_u: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    for o in _list(fl, "openings"):
        kind = o.get("type", "door") if isinstance(o, dict) else None
        c, ln = _xy(o), _num(o.get("length")) if isinstance(o, dict) else None
        if kind == "skylight":
            out.skip("other")
            continue
        if kind not in ("door", "window", "passage") or c is None or not ln or ln <= 0:
            out.skip("bad")
            continue
        ang = math.radians(_num(o.get("angle")) or 0.0)
        dx, dy = math.cos(ang) * ln / 2, math.sin(ang) * ln / 2
        openings_u.append(("opening" if kind == "passage" else kind, (c[0] - dx, c[1] - dy), (c[0] + dx, c[1] + dy)))
        if kind == "door":
            doors_u.append(ln)
    out.skip("devices", len(_list(fl, "items")) + len(_list(fl, "trackers")))
    out.skip("furniture", len(_list(fl, "furniture")))
    out.skip("annotations", len(_list(fl, "texts")) + len(_list(fl, "panels")))
    out.skip("other", len(_list(fl, "roofs")))

    xs = [p[0] for w in walls_u for p in w] or [p[0] for _n, pts in rooms_u for p in pts]
    width_u = (max(xs) - min(xs)) if xs else 0.0
    if across_m and width_u > 0:
        s, scale = across_m / width_u, "typed"
    elif doors_u:
        s, scale = DOOR_M / sorted(doors_u)[len(doors_u) // 2], "doors"
    else:
        raise PlanFileError("Easy Floorplan drawings have no unit, and this one has no doors to judge one by. "
                            "Type the drawing's width (outside wall to outside wall) and pick the file again.", "need_size")
    for a, b in walls_u:
        out.wall([a[0] * s, a[1] * s], [b[0] * s, b[1] * s])
    for name, pts in rooms_u:
        ring = _ring([[x * s, y * s] for x, y in pts])
        if len(ring) < 3 or _area(ring) <= 0.01:              # a room drawn as a line: it has no inside
            out.skip("bad")
            continue
        out.room(name, ring, chosen, edges_are_walls=not walls_u)
    for kind, a, b in openings_u:
        out.openings.append({"kind": kind, "a_m": [round(a[0] * s, 3), round(a[1] * s, 3)], "b_m": [round(b[0] * s, 3), round(b[1] * s, 3)]})
    return out.result(levels, chosen, scale)


# ── DXF ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

# Layers that say what they hold (2026-12-18). The first real LiDAR scan, the owner's spare bedroom from OpenPlan3D (a
# RoomPlan app), came as a DXF with named layers: WALLS (each wall's outline, cut where its doors and windows are),
# WALL-CENTERLINES (each wall whole, one line), DOORS and WINDOWS (each one symbol: jambs, a leaf and its swing, a pane),
# FURNITURE (outlines) and DIMENSIONS (texts). Read as any DXF, every open line of it was a wall (196: swings, leaves,
# panes and furniture), the wall outlines were too small to be rooms and the bed was the one room. So where a file's
# walls are on a layer named for them (_walls_layer), its layers decide (_dxf_by_layer); any other reads as before.
# The words, from the producers' own files and the standards (read for this):
#   OpenPlan3D (the iPhone app's export, and its web editor's: github.com/laanlabs/openPlan3D src/lib/utils/cadExport.ts)
#     WALLS, WALL-CENTERLINES, DOORS, DOORS_HIDDEN, WINDOWS, FURNITURE, DIMENSIONS, MEASUREMENTS
#   Polycam (a real export)  Poly-Walls, Poly-Doors, Poly-Openings, Poly-DimensionsExterior/-Interior, Poly-Rooms
#   Harv.ant (harvant.app)   WALLS, DOORS, DIMS;   Gridsnap (gridsnap.app/help/export-dwg)  WALLS, OPENINGS, FURNITURE,
#     DIMENSIONS
#   US National CAD Standard / AIA (as the University of Calgary's and Columbia's CAD standards give it): A-WALL,
#     A-WALL-FULL, A-WALL-CNTR (centre lines), A-DOOR, A-GLAZ (windows), A-FURN, A-ANNO-DIMS
#   French (one-learn.fr): MURS, CLOISONS, PORTES, FENETRES, MOBILIER, COTATIONS, COTES; Dutch (cursus-autocad.be):
#     MUREN, DEUREN, RAMEN, MEUBELEN, MAATVOERING, KOTENMATEN; German (Salzburg's CAD rules): Wand, TUER, FENSTER
# A name is read as words (split at anything not a letter or digit, and where a lower-case letter meets a capital), so
# "A-WALL-CNTR", "Poly-DimensionsExterior" and "doors_hidden" all read. Singulars, plurals and the German and Dutch
# words not seen in a source are added as plain words for the same things. Dimensions come first ("A-WALL-DIMS" is
# dimensions), and a wall word with a centre word is the walls by their centre lines.
LAYER_WORDS: dict[str, frozenset[str]] = {
    "annotations": frozenset({"DIM", "DIMS", "DIMENSION", "DIMENSIONS", "MEASUREMENT", "MEASUREMENTS", "COTE", "COTES",
                              "COTATION", "COTATIONS", "MAATVOERING", "KOTENMATEN", "BEMASSUNG", "BEMASSUNGEN"}),
    "doors": frozenset({"DOOR", "DOORS", "PORTE", "PORTES", "DEUR", "DEUREN", "TUER", "TUEREN", "TÜR", "TÜREN"}),
    "windows": frozenset({"WINDOW", "WINDOWS", "GLAZ", "GLAZING", "FENETRE", "FENETRES", "FENÊTRE", "FENÊTRES", "FENSTER",
                          "RAAM", "RAMEN"}),
    "openings": frozenset({"OPENING", "OPENINGS"}),
    "furniture": frozenset({"FURN", "FURNITURE", "MOBILIER", "MEUBEL", "MEUBELS", "MEUBELEN", "MOEBEL", "MÖBEL"}),
    "walls": frozenset({"WALL", "WALLS", "MUR", "MURS", "CLOISON", "CLOISONS", "MUUR", "MUREN", "WAND", "WAENDE", "WÄNDE"}),
}
_CENTRE_WORDS = frozenset({"CNTR", "CENTERLINE", "CENTERLINES", "CENTRELINE", "CENTRELINES"})
TOUCH_M = 0.01            # lines of one door, window or piece of furniture meet: this near (two doors' swings may cross)
OPENING_NEAR_M = 0.2      # a door's or window's points this near a wall's line are in that wall
OPENING_MIN_M = 0.3       # ...and span at least this along it, or it is no opening
# A room's outline from imperfect wall segments (the owner's open-plan living room and kitchen, 2026-12-21; the review's
# "one method, not a stack of rules"), in one decision, _outline's:
#   1. the ring: the cheapest closed chain of the scanned walls, end to end, no join longer than the widest doorless
#      opening a house has (PASSAGE_M); of two as cheap, the larger. Walls off it inside are partitions, outside strays.
#   2. each join by the walls' own geometry (_join): where their lines meet within reach of both ends, a wall the phone
#      missed, rebuilt along those lines (a corner, a step, one wall measured in two; never squared); else an opening.
#   3. each opening by what is behind it: where walls behind it close a pocket by joins no longer than a missed piece of
#      wall (OUTLINE_JOIN_M), the pocket is the room's own (an alcove, a bay, a chimney recess: research 2026-12-21) and the
#      outline goes round it; else it opens onto another space, a passage, or glass the phone saw through: kept as a
#      passage to confirm. A door's or window's symbol standing in it names it (glass closes it as a wall).
# The lengths, from how houses are built:
OUTLINE_JOIN_M = 1.0      # a missed piece of wall, joined as wall: no wider than a single door's opening with its frame
                          # (a 0.9 m leaf); a doorway the phone saw comes as its own door or opening (the first real scan
                          # missed a 0.71 m piece)
PASSAGE_M = 1.5           # the widest doorless opening between rooms: a double doorway (two 0.76 m leaves); wider, the
                          # drawing is open or a wall was never seen, and the scan stays without an outline (said why)
CORNER_ON_M = 0.15        # half an outside wall's thickness (about 0.3 m): an end this near where two walls' lines cross
                          # is on that corner, and the gap beyond it runs along a wall
STRAY_SHARE = 0.5         # walls outside the outline (a stub, a glimpse of the hall through a doorway) at most this share of
                          # the outline's own walls: more, and the outline is one room of a floor whose other rooms lie
                          # outside it. Walls inside it are its rooms' partitions (a wall between two scanned rooms arrives
                          # from each side: twice)
OPEN_LOOK_M = 6.0         # how wide a gap is looked for to say why an outline stays open (said, never closed)
_RING_STEPS = 20000       # the ring search's steps at most (a scan's walls: a few dozen; a whole floor's: cut short here)
_RING_STARTS = 3          # ...from each of this many of the longest walls
_STEP_M = 0.1             # two walls in line further apart than this across: a step between them, a corner each
_GRID_M = 1.0             # the cells wall lines are kept in, to look only near a door or window
_TOUCH_GRID_M = 0.1       # ...and a symbol's lines, to find the lines touching each (a sofa's hatching: thousands in 3 m²)
_CENTRE_SHARE = 0.25      # centre lines are a file's walls only with at least this share of its wall outlines' length
MAX_WALLS = 3000          # a floor of a house (ws_maps.SCAN_MAX_WALLS): a layered file with more is refused before its
                          # openings are looked for
MAX_SYMBOL_LINES = 20000  # ...and with more lines of doors, windows, openings and furniture than this
TOO_BIG = "This scan is larger than a floor of a house (200 m at most, 3,000 walls), so it wasn't drawn."


def _walls_layer(shapes: list) -> str | None:
    """Which layers hold a DXF's walls: "centerlines" (its walls' centre lines, where it has them) or "walls", or None
    (read as any DXF). A layer named for walls decides only where it holds most of the drawing: of the line length on
    layers that name walls or nothing, the walls' layers carry more than half. Layers named for doors, furniture or
    dimensions don't count either way: they are read by their names. The real files (2026-12-20): OpenPlan3D's spare
    bedroom, all its lines on named layers; Polycam's sample, Poly-Walls three times its unnamed lines (the room outline,
    compass, logo, scale bar); an architect's ArchiCAD sheets, "Exterior walls" under a tenth of theirs (details, railings,
    site, terrain): they read as before, and so does a plan with one stray walls-named line or tag. Centre lines are the
    walls only with a fair share (_CENTRE_SHARE) of the wall outlines' length: the spare bedroom's are 0.85 of it, and a
    stray A-WALL-CNTR line in a plan drawn on A-WALL leaves the plan to A-WALL."""
    length: dict[str | None, float] = {}
    for closed, pts, _curved, role in shapes:
        if role in (None, "walls", "centerlines"):
            length[role] = length.get(role, 0.0) + sum(math.dist(a, b) for a, b in _segs(closed, pts))
    if length.get("walls", 0.0) + length.get("centerlines", 0.0) <= length.get(None, 0.0):
        return None
    centre = length.get("centerlines", 0.0)
    return "centerlines" if centre > 0 and centre >= _CENTRE_SHARE * length.get("walls", 0.0) else "walls"


def layer_role(name: str) -> str | None:
    """What a DXF layer holds, by the words in its name: a key of LAYER_WORDS, "centerlines" (the walls by their centre
    lines), or None (a name that says none of these, as "0" or "PLAN")."""
    words = set(re.split(r"[\W_]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).upper()))
    for role, known in LAYER_WORDS.items():
        if words & known:
            return "centerlines" if role == "walls" and words & _CENTRE_WORDS else role
    return None


def _looks_dxf(text: str) -> bool:
    lines = [ln.strip() for ln in text[:4000].splitlines()[:8]]
    while len(lines) >= 2 and lines[0] == "999":          # a comment first, as some programs write
        lines = lines[2:]
    return len(lines) >= 2 and lines[0] == "0" and lines[1].upper() == "SECTION"


def _dxf_pairs(text: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    pairs = []
    for i in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[i].strip())
        except ValueError as exc:
            raise PlanFileError(f"This DXF could not be read (line {i + 1} should be a group code).", "unreadable") from exc
        pairs.append((code, lines[i + 1].strip()))
    return pairs


def _mtext(s: str) -> str:
    s = re.sub(r"\\[PpNn~]", " ", s)
    s = re.sub(r"\\[A-Za-z][^;\\{}]*;", "", s)
    return " ".join(s.replace("{", "").replace("}", "").split())


def parse_dxf(text: str, *, across_m: float | None = None) -> dict[str, Any]:
    """An ASCII DXF into the contract: closed polylines are rooms, open ones and lines walls, a text inside a room
    its name. Raises PlanFileError when it can't be read, or has no unit and no width was typed."""
    pairs = _dxf_pairs(text)
    units = 0
    section = None
    ents: list[tuple[str, list[tuple[int, str]]]] = []
    i = 0
    while i < len(pairs):
        code, val = pairs[i]
        if code == 0 and val == "SECTION" and i + 1 < len(pairs) and pairs[i + 1][0] == 2:
            section = pairs[i + 1][1].upper()
            i += 2
            continue
        if code == 0 and val == "ENDSEC":
            section = None
        elif section == "HEADER" and code == 9 and val == "$INSUNITS" and i + 1 < len(pairs):
            try:
                units = int(pairs[i + 1][1])
            except ValueError:
                units = 0
        elif section == "ENTITIES" and code == 0:
            ents.append((val.upper(), []))
        elif section == "ENTITIES" and ents:
            ents[-1][1].append((code, val))
        i += 1

    out = _Out("dxf")
    shapes: list[tuple[bool, list[list[float]], bool, str | None]] = []   # (closed, points, curved, its layer's role)
    texts: list[tuple[float, float, str, str | None]] = []               # in the file's units
    j = 0
    while j < len(ents):
        kind, g = ents[j]
        j += 1
        if any(c == 67 and v == "1" for c, v in g):              # paper space: a layout's frame, not the plan
            out.skip("other")
            continue
        role = layer_role(next((v for c, v in g if c == 8), ""))
        try:
            if kind == "LWPOLYLINE":
                pts: list[list[float]] = []
                curved = False
                flags, mirror = 0, False
                for c, v in g:
                    if c == 10:
                        pts.append([float(v), 0.0])
                    elif c == 20 and pts:
                        pts[-1][1] = float(v)
                    elif c == 42 and float(v) != 0.0:
                        curved = True
                    elif c == 70:
                        flags = int(v)
                    elif c == 230 and float(v) < 0:
                        mirror = True                          # drawn with its z axis down: x runs the other way
                if mirror:
                    pts = [[-x, y] for x, y in pts]
                shapes.append((bool(flags & 1), pts, curved, role))
            elif kind == "POLYLINE":
                flags = int(next((v for c, v in g if c == 70), "0"))
                pts, curved = [], False
                while j < len(ents) and ents[j][0] == "VERTEX":
                    vg = ents[j][1]
                    j += 1
                    x = next((float(v) for c, v in vg if c == 10), None)
                    y = next((float(v) for c, v in vg if c == 20), None)
                    if any(c == 42 and float(v) != 0.0 for c, v in vg):
                        curved = True
                    if x is not None and y is not None:
                        pts.append([x, y])
                if j < len(ents) and ents[j][0] == "SEQEND":
                    j += 1
                if flags & (16 | 64):                          # a mesh, not a line drawing
                    out.skip("other")
                    continue
                shapes.append((bool(flags & 1), pts, curved, role))
            elif kind == "LINE":
                v = {c: float(x) for c, x in g if c in (10, 20, 11, 21)}
                shapes.append((False, [[v[10], v[20]], [v[11], v[21]]], False, role))
            elif kind in ("TEXT", "MTEXT"):
                x = next((float(v) for c, v in g if c == 10), None)
                y = next((float(v) for c, v in g if c == 20), None)
                words = _mtext("".join(v for c, v in g if c == 3) + next((v for c, v in g if c == 1), ""))
                if x is not None and y is not None and re.search(r"[^\W\d_]", words):
                    texts.append((x, y, words[:60], role))
                else:
                    out.skip("annotations")
            elif kind in ("VERTEX", "SEQEND"):
                continue
            else:
                out.skip("other")                              # arcs, circles, blocks, hatches, dimensions...
        except (ValueError, KeyError, StopIteration):
            out.skip("bad")
    # A file whose walls are on a layer named for them (_walls_layer): its walls are that layer's alone (its centre lines
    # where it has them: each wall whole, as a RoomPlan scan's are), a closed shape on a layer that names nothing is a
    # room (so is a line that ends where it starts, as Polycam draws its rooms), and the rest is _dxf_by_layer's or left
    # out. Any other file reads exactly as before.
    walls_role = _walls_layer(shapes)
    if walls_role and not all(math.isfinite(v) for s in shapes for p in s[1] for v in p):
        raise PlanFileError(TOO_BIG, "too_large")              # a point at infinity: no house has one
    own = [s for s in shapes if walls_role and s[3] == walls_role]
    plain = shapes if walls_role is None else [(c or (len(p) > 3 and p[0] == p[-1]), p, k, r) for c, p, k, r in shapes if r is None]
    drawn = shapes if walls_role is None else [s for s in plain if s[0]] + own
    out.skip("curves", sum(1 for s in drawn if s[2]))

    f = DXF_UNITS.get(units)
    scale = "file"
    if f is None:
        # The width typed is outside wall to outside wall: where the walls are known, theirs (outlines and centre lines),
        # not a compass, logo or dimension line beside them.
        xs = [p[0] for _c, pts, _k, role in shapes for p in pts if walls_role is None or role in ("walls", "centerlines")]
        if not across_m or not xs or max(xs) - min(xs) <= 0:
            raise PlanFileError("This DXF doesn't say what unit it is drawn in. Type the drawing's width (outside wall "
                                "to outside wall) and pick the file again.", "need_size", why="dxf_no_unit")
        f, scale = across_m / (max(xs) - min(xs)), "typed"
    m = lambda p: [p[0] * f, -p[1] * f]  # noqa: E731 — metres, turned over: a DXF's y runs up, a plan's down

    # The walls layer's own shapes: a closed one the size and shape of a room is a room, as in any DXF (a plan drawn
    # with its rooms on "Walls"); the rest, a wall's outline among them, its lines.
    rooms: list[list[list[float]]] = []
    lines: list[tuple] = []
    for closed, pts, _curved, _role in own:
        q = [m(p) for p in pts]
        ring = _ring(q)
        if closed and len(ring) >= 3 and _area(ring) >= MIN_ROOM_M2 and _area(ring) / (_perimeter(ring) / 2) >= THIN_M:
            rooms.append(ring)
            lines += _segs(True, ring)
        else:
            lines += _segs(closed, q)
    for a, b in lines:
        out.wall(a, b)
    if len(out.walls) > MAX_WALLS:                             # before each opening is looked for among them (two rooms'
        raise PlanFileError(TOO_BIG, "too_large")              # shared edge one wall)
    for closed, pts, _curved, _role in plain:
        ring = _ring([m(p) for p in pts])
        if closed and len(ring) >= 3:
            a = _area(ring)
            if a < MIN_ROOM_M2:
                out.skip("small_shapes")
                continue
            if a / (_perimeter(ring) / 2) < THIN_M:
                if walls_role:                                 # a file naming its walls has them on that layer
                    out.skip("other")
                    continue
                out.skip("thin_shapes")
                for p, q in zip(ring, ring[1:] + ring[:1]):
                    out.wall(p, q)
                continue
            rooms.append(ring)
        elif walls_role:
            out.skip("other")
        else:
            for p, q in zip(ring, ring[1:]):
                out.wall(p, q)
    # A text names the smallest room it stands in (a whole floor's outline holds them all); the first word with a
    # letter in it, so a room's area printed under its name doesn't take its place.
    names: dict[int, str] = {}
    for x, y, words, role in texts:
        at = m((x, y))
        names_it = walls_role is None or role in (None, "walls", "centerlines")      # not a door's, a dimension's...
        inside = [k for k, r in enumerate(rooms) if RP._inside(at, r)] if names_it else []  # noqa: SLF001
        if inside:
            k = min(inside, key=lambda k: _area(rooms[k]))
            names.setdefault(k, words)
        else:
            out.skip("annotations")
    for k, ring in enumerate(rooms):
        out.room(names.get(k), ring, "dxf", edges_are_walls=walls_role is None)
    if walls_role is not None:
        _dxf_by_layer(out, shapes, lines, m, outline=walls_role == "centerlines" and not rooms)
    res = out.result([{"id": "dxf", "name": "DXF", "elevation_m": 0.0}], "dxf", scale)
    res["unit_m"] = f if scale == "file" else None          # the header's unit, in metres (unit_slip)
    if out.outline is not None:                             # a scan's room read from its walls (_outline): kept on its plan
        res["outline"] = out.outline
    return res


def _segs(closed: bool, q: list[list[float]]) -> list[tuple[list[float], list[float]]]:
    """A polyline's segments (its closing one too, when closed), any of no length left out."""
    return [(a, b) for a, b in zip(q, q[1:] + (q[:1] if closed else [])) if a != b]


def _dxf_by_layer(out: _Out, shapes: list, lines: list, m: Any, outline: bool) -> None:
    """A DXF whose layers say what they hold, past its walls (`lines`, in metres, already drawn): each door's, window's
    and opening's symbol an opening where it stands in a wall, each piece of furniture a box (drawn faintly on the
    plan, as a room scan's furniture is), dimensions left out; and, with no room drawn in it, the room its wall centre
    lines run round (`outline`), as a RoomPlan scan's is from its walls when it has no floor (roomplan_import)."""
    by: dict[str, list] = {}
    for closed, pts, _curved, role in shapes:
        if role == "annotations":
            out.skip("annotations")
        elif role in ("doors", "windows", "openings", "furniture") and pts:
            q = [m(p) for p in pts]
            by.setdefault(role, []).append((_segs(closed, q) or [(q[0], q[0])], q if closed or q[0] == q[-1] else [q[0], q[-1]]))
    if sum(len(segs) for v in by.values() for segs, _ends in v) > MAX_SYMBOL_LINES:
        raise PlanFileError(TOO_BIG, "too_large")
    ring, gaps, why = _outline(lines) if outline else (None, [], None)
    if ring and _area(ring) < MIN_ROOM_M2:
        ring, gaps, why = None, [], {"closed": False, "why": "walls"}
    walls = _Cells([_box(e) for e in lines], _GRID_M)
    across = _Cells([_box(e) for e in gaps], _GRID_M) if gaps else None
    for role, kind in (("doors", "door"), ("windows", "window"), ("openings", "opening")):
        for group in _touching(by.get(role, [])):
            ab = _opening(group, lines, walls)
            if ab is None and across is not None:     # a door standing in a passage the outline was closed across
                ab = _opening(group, gaps, across)
            if ab is None:
                out.skip("other")
            else:
                out.openings.append({"kind": kind, "a_m": ab[0], "b_m": ab[1]})
    # Each passage the outline was closed across is an opening (the walls stay what the phone measured), but where a
    # door's or window's symbol already stands in it: kept as a passage (the doorways between rooms, for the rooms' links
    # to come), wider than a door and so to confirm (it may be glass the phone saw through).
    mids = [((o["a_m"][0] + o["b_m"][0]) / 2, (o["a_m"][1] + o["b_m"][1]) / 2) for o in out.openings]
    out.openings += [{"kind": "opening", "a_m": [round(a[0], 3) + 0.0, round(a[1], 3) + 0.0], "b_m": [round(b[0], 3) + 0.0, round(b[1], 3) + 0.0],
                      "passage": True, "confirm": True}
                     for a, b in gaps if not any(G._seg_dist(m, a, b) <= OPENING_NEAR_M for m in mids)]  # noqa: SLF001
    out.objects += [_piece(group) for group in _touching(by.get("furniture", []))]
    if outline:
        out.outline = why if why and why.get("closed") is False else \
            {"closed": True, "gaps": len(gaps), "widest_m": round(max((math.dist(a, b) for a, b in gaps), default=0.0), 2), **(why or {})}
    if ring:
        out.room(None, ring, "dxf")
        out.warnings.append("The file has no room outline: the room's shape was inferred from its walls")
        if gaps:
            out.warnings.append(f"Its walls leave {len(gaps)} open passage(s), {out.outline['widest_m']:.2f} m at the widest: "
                                "the outline was closed across each, kept as an opening")
        if out.outline.get("corners"):
            out.warnings.append(f"{out.outline['corners']} corner(s) the scan missed were closed where their walls meet")


def _box(pts: Any, grow: float = 0.0) -> tuple[float, float, float, float]:
    """The box round points, grown by `grow` each way."""
    return (min(p[0] for p in pts) - grow, min(p[1] for p in pts) - grow, max(p[0] for p in pts) + grow, max(p[1] for p in pts) + grow)


class _Cells:
    """Boxes (finite) kept by the cells of `size` metres they cover, so what is near a door or window is found without
    looking at every line of the file; a box over _WIDE cells across (a long wall) is on a list every look sees."""
    _WIDE = 32

    def __init__(self, boxes: list[tuple], size: float) -> None:
        self.size = size
        self.cells: dict[tuple[int, int], list[int]] = {}
        self.wide: list[int] = []
        for i, b in enumerate(boxes):
            if max(b[2] - b[0], b[3] - b[1]) > self._WIDE * size:
                self.wide.append(i)
                continue
            xs, ys = self._span(b)
            for cx in xs:
                for cy in ys:
                    self.cells.setdefault((cx, cy), []).append(i)

    def _span(self, b: tuple) -> tuple[range, range]:
        return (range(math.floor(b[0] / self.size), math.floor(b[2] / self.size) + 1),
                range(math.floor(b[1] / self.size), math.floor(b[3] / self.size) + 1))

    def near(self, b: tuple) -> set[int]:
        """The boxes in the cells `b` covers, and the wide ones."""
        if (b[2] - b[0] + self.size) * (b[3] - b[1] + self.size) > len(self.cells) * self.size ** 2:
            return set(self.wide) | {i for v in self.cells.values() for i in v}       # a look as wide as the file: all
        xs, ys = self._span(b)
        return set(self.wide) | {i for cx in xs for cy in ys for i in self.cells.get((cx, cy), ())}


def _touching(shapes: list[tuple[list[tuple], list]]) -> list[list[tuple]]:
    """Shapes (each its segments and its ends: a closed one's every corner) gathered where an end of one is within
    TOUCH_M of a line of another: one door, window or piece of furniture each, its segments (its jambs, leaf, swing and
    pane are drawn as separate lines, each starting or ending on another; two doors' swings may cross, never end on
    each other)."""
    box = [_box([p for e in s for p in e], TOUCH_M) for s, _ends in shapes]
    cells = _Cells(box, _TOUCH_GRID_M)
    up = list(range(len(shapes)))

    def top(i: int) -> int:
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i

    near = lambda s, t: any(G._seg_dist(p, a, b) <= TOUCH_M for p in s[1] for a, b in t[0])  # noqa: E731, SLF001
    for i in range(len(shapes)):
        for j in cells.near(box[i]):
            if j > i and box[j][0] <= box[i][2] and box[i][0] <= box[j][2] and box[j][1] <= box[i][3] and box[i][1] <= box[j][3] \
                    and top(i) != top(j) and (near(shapes[i], shapes[j]) or near(shapes[j], shapes[i])):
                up[top(i)] = top(j)
    groups: dict[int, list[tuple]] = {}
    for i, (s, _ends) in enumerate(shapes):
        groups.setdefault(top(i), []).extend(s)
    return list(groups.values())


def _opening(group: list[tuple], lines: list, cells: _Cells) -> list[list[float]] | None:
    """Where a door's or window's symbol stands in a wall: on the wall line holding most of its points (those within
    OPENING_NEAR_M of it, beside or in the wall), from the first of them to the last; None when it stands in no wall or
    spans under OPENING_MIN_M. A door's jambs (or its outline in the wall) are in the wall at both ends; its leaf and
    swing reach into the room. `cells`: the wall lines by where they are (_Cells)."""
    pts = [p for e in group for p in e]
    x0, y0 = min(p[0] for p in pts) - OPENING_NEAR_M, min(p[1] for p in pts) - OPENING_NEAR_M
    x1, y1 = max(p[0] for p in pts) + OPENING_NEAR_M, max(p[1] for p in pts) + OPENING_NEAR_M
    best: tuple | None = None
    for a, b in (lines[i] for i in sorted(cells.near((x0, y0, x1, y1)))):   # in the file's order: the first of equals
        if max(a[0], b[0]) < x0 or min(a[0], b[0]) > x1 or max(a[1], b[1]) < y0 or min(a[1], b[1]) > y1:
            continue                                       # nowhere near it (a whole building's walls: thousands)
        ln = math.dist(a, b)
        ux, uy = (b[0] - a[0]) / ln, (b[1] - a[1]) / ln
        ts = [(p[0] - a[0]) * ux + (p[1] - a[1]) * uy for p in pts if abs((p[1] - a[1]) * ux - (p[0] - a[0]) * uy) <= OPENING_NEAR_M]
        if len(ts) >= 2 and min(ts) <= ln + OPENING_NEAR_M and max(ts) >= -OPENING_NEAR_M and (best is None or len(ts) > len(best[3])):
            best = (a, ux, uy, ts)
    if best is None or max(best[3]) - min(best[3]) < OPENING_MIN_M:
        return None
    a, ux, uy, ts = best
    return [[round(a[0] + ux * t, 3) + 0.0, round(a[1] + uy * t, 3) + 0.0] for t in (min(ts), max(ts))]


def _piece(group: list[tuple]) -> dict[str, Any]:
    """A piece of furniture's lines as a scan's object is kept (roomplan_import._extras): the box round them, turned
    with their main direction. No height or kind: a DXF has neither; `marks` says what its lines inside show
    (_marks), for its kind to be guessed (ws_house3d_import.guess_scan_furniture)."""
    pts = [p for e in group for p in e]
    t = RP._main_turn(group)  # noqa: SLF001
    c, s = math.cos(t), math.sin(t)
    us, vs = [p[0] * c - p[1] * s for p in pts], [p[0] * s + p[1] * c for p in pts]
    u, v = (min(us) + max(us)) / 2, (min(vs) + max(vs)) / 2
    marks = _marks([((a[0] * c - a[1] * s, a[0] * s + a[1] * c), (b[0] * c - b[1] * s, b[0] * s + b[1] * c)) for a, b in group],
                   (min(us), max(us), min(vs), max(vs)))
    return {"category": None, "center_m": [round(u * c + v * s, 3), round(v * c - u * s, 3)],
            "size_m": [round(max(us) - min(us), 3), round(max(vs) - min(vs), 3)], "height_m": None,
            "angle_deg": round(math.degrees(-t), 1) + 0.0, **({"marks": marks} if marks else {})}


def _marks(segs: list[tuple], box: tuple[float, float, float, float]) -> list[str]:
    """What a piece's lines inside its outline show (review 2026-12-20), its segments laid along its box (u0, u1, v0,
    v1): "across", a line across it near one end, at least 0.6 of its width (a bed's headboard or pillow line); "back",
    a line along it near one long side, at least 0.6 of its length (a sofa's back). A line on the outline is no mark."""
    u0, u1, v0, v1 = box
    if u1 - u0 < v1 - v0:                                    # the long side along u
        segs, (u0, u1, v0, v1) = [((a[1], a[0]), (b[1], b[0])) for a, b in segs], (v0, v1, u0, u1)
    ln, wd, edge = u1 - u0, v1 - v0, 0.05
    out = set()
    for a, b in segs:
        mu, mv = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        du, dv = abs(b[0] - a[0]), abs(b[1] - a[1])
        if min(mu - u0, u1 - mu, mv - v0, v1 - mv) <= edge or ln <= 0 or wd <= 0:
            continue
        if du <= 0.27 * dv and dv >= 0.6 * wd and min(mu - u0, u1 - mu) <= 0.35 * ln:
            out.add("across")
        elif dv <= 0.27 * du and du >= 0.6 * ln and min(mv - v0, v1 - mv) <= 0.35 * wd:
            out.add("back")
    return sorted(out)


def _wall_ring(lines: list, gap_m: float, banned: frozenset = frozenset()) -> list[tuple] | None:
    """The walls a room's outline runs round, in order, each turned to run the same way, each with (its place among the
    walls, the end it is come to by): from one of the longest walls (_RING_STARTS), end to
    end, the ring whose joins (from each wall's end to the next one's start) add up to the least, none longer than
    `gap_m`. A wall whose joins would cost more than the shortcut past it is left off it (a stub of wall standing alone,
    an island's end). None when no ring closes (or none within _RING_STEPS of looking: a whole floor's walls).
    `banned`: joins not to make, each the pair of wall ends it would join ({(wall, end), (wall, end)}, ends 0 and 1 of
    the walls in `lines` as given, those of no length left out of the count)."""
    segs = [(tuple(a), tuple(b)) for a, b in lines if a != b]
    if len(segs) < 3:
        return None
    cell = lambda p: (math.floor(p[0] / gap_m), math.floor(p[1] / gap_m))  # noqa: E731
    cells: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for i, s in enumerate(segs):
        for k in (0, 1):
            cells.setdefault(cell(s[k]), []).append((i, k))
    near: dict[tuple[int, int], list[tuple[float, int, int]]] = {}
    for i, s in enumerate(segs):
        for k in (0, 1):
            cx, cy = cell(s[k])
            near[(i, k)] = sorted((math.dist(s[k], segs[j][m]), j, m) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                                  for j, m in cells.get((cx + dx, cy + dy), ()) if j != i and math.dist(s[k], segs[j][m]) <= gap_m)
    best: tuple[float, float, list] = (math.inf, 0.0, [])
    steps = 0

    def area(path: list) -> float:
        pts = [q for i, m in path for q in (segs[i][m], segs[i][1 - m])]
        return abs(sum(pts[q - 1][0] * pts[q][1] - pts[q][0] * pts[q - 1][1] for q in range(len(pts)))) / 2
    # From each of the longest walls (a wall behind a gap, or another room's, may be the longest): the cheapest ring of all,
    # of two as cheap the larger (a floor's outline, not one of its rooms, whatever order its lines come in).
    for start in sorted(range(len(segs)), key=lambda i: -math.dist(*segs[i]))[:_RING_STARTS]:
        used = {start}
        path = [(start, 0)]                            # each wall, and the end it is come to by
        stack = [[start, 1, 0.0, 0]]                   # each wall's end left by, the joins so far, the next of its near ends
        while stack and steps < _RING_STEPS:
            steps += 1
            top = stack[-1]
            i, k, cost, n = top
            cand = near[(i, k)]
            if n >= len(cand) or cost + cand[n][0] > best[0] + 1e-9:    # nearest first: none further on costs less
                stack.pop()
                if len(path) > 1:
                    used.discard(path.pop()[0])
                continue
            top[3] = n + 1
            d, j, m = cand[n]
            if banned and frozenset(((i, k), (j, m))) in banned:
                continue
            if j == start:
                if m == 0 and len(path) >= 3 and (cost + d < best[0] - 1e-9 or area(path) > best[1] + 1e-9):
                    best = (cost + d, area(path), list(path))
                continue
            if j in used:
                continue
            used.add(j)
            path.append((j, m))
            stack.append([j, 1 - m, cost + d, 0])
    if not best[2]:
        return None
    # From the file's first wall on it, the way it is drawn: a ring that closed before reads exactly as it did.
    ring = best[2]
    first = min(range(len(ring)), key=lambda q: ring[q][0])
    if ring[first][1] == 1:
        ring = [(i, 1 - m) for i, m in reversed(ring)]
        first = len(ring) - 1 - first
    ring = ring[first:] + ring[:first]
    return [(segs[i] if m == 0 else (segs[i][1], segs[i][0]), (i, m)) for i, m in ring]


def _outline(lines: list) -> tuple[list[list[float]] | None, list, dict[str, Any] | None]:
    """The room a scan's walls run round, by the method above (steps 1 to 3). (outline, the passages [(a, b)] it was
    closed across, {corners: the corners the scan missed, closed where their walls meet} or None) or, where none closes,
    (None, [], why: {closed: False, why: "gap" (gap_m, the widest a ring would need) | "stray" (more wall outside it than
    STRAY_SHARE) | "walls" (no ring at all)})."""
    segs = [(a, b) for a, b in lines if a != b]
    found = _wall_ring(segs, PASSAGE_M)
    if found is None:
        wide = _wall_ring(segs, OPEN_LOOK_M)
        if wide is None:
            return None, [], {"closed": False, "why": "walls"}
        chain = [c for c, _id in wide]
        gap = max(math.dist(b0, a1) for (_a0, b0), (a1, _b1) in zip(chain, chain[1:] + chain[:1]))
        return None, [], {"closed": False, "why": "gap", "gap_m": round(gap, 2)}
    # 3. Each opening: a pocket behind it that closes by missed pieces of wall alone is the room's.
    for _round in range(4):
        opened = [(found[q], found[(q + 1) % len(found)]) for q in range(len(found)) if _join(*found[q][0], *found[(q + 1) % len(found)][0])[0] == "passage"]
        joins = {frozenset(((i, 1 - m), (j, n))) for ((_c0, (i, m)), (_c1, (j, n))) in opened}
        walls_on = {i for _c, (i, _m) in found}
        better = None
        for one in joins:
            # The ring again with this opening barred and no new join longer than a missed piece of wall.
            bar = frozenset({one} | {frozenset(((a, e), (b, f))) for a in range(len(segs)) for e in (0, 1) for b in range(len(segs)) for f in (0, 1)
                                     if a < b and OUTLINE_JOIN_M < math.dist(segs[a][e], segs[b][f]) <= PASSAGE_M} - (joins - {one}))
            alt = _wall_ring(segs, PASSAGE_M, bar)
            if alt is not None and walls_on <= {i for _c, (i, _m) in alt} and _area([p for c, _id in alt for p in c]) > _area([p for c, _id in found for p in c]):
                better = alt
                break
        if better is None:
            break
        found = better
    chain = [c for c, _id in found]
    ring = _corners(chain)
    if ring is None:
        return None, [], {"closed": False, "why": "walls"}
    # Walls outside the outline (beyond its edges by more than INSIDE_CLEAR_M) are no part of these rooms; walls inside it
    # are their partitions, a wall between two scanned rooms arriving from each side.
    edges = [(ring[q - 1], ring[q]) for q in range(len(ring))]
    outside = sum(math.dist(a, b) for a, b in segs if not RP._inside([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], ring)  # noqa: SLF001
                  and min(G._seg_dist([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], e0, e1) for e0, e1 in edges) > INSIDE_CLEAR_M)  # noqa: SLF001
    if outside > STRAY_SHARE * sum(math.dist(a, b) for a, b in chain):
        return None, [], {"closed": False, "why": "stray"}
    kinds = [(_join(*w0, *w1)[0], w0, w1) for w0, w1 in zip(chain, chain[1:] + chain[:1])]
    gaps = [(list(w0[1]), list(w1[0])) for kind, w0, w1 in kinds if kind == "passage"]
    missed = sum(1 for kind, w0, w1 in kinds if kind == "corner" and math.dist(w0[1], w1[0]) > OUTLINE_JOIN_M)
    return ring, gaps, ({"corners": missed} if missed else None)


def _join(a0: Any, b0: Any, a1: Any, b1: Any) -> tuple[str, list[float] | None]:
    """How two walls in a row of the outline meet (the first a0 -> b0, the next a1 -> b1), by their own lines (step 2):
    ("corner", where their lines cross: they turn 30 degrees or more and it is within reach of both ends), ("ends", None:
    a step, both ends kept), ("run", None: one runs on from the other) or ("passage", None: an opening). Within reach: a
    missed piece of wall (OUTLINE_JOIN_M) for ends that near, as it always was; for ends further apart the widest opening
    (PASSAGE_M), neither end on the corner (CORNER_ON_M), so a corner the scan missed is that corner, never a diagonal
    across the room (review 2026-12-21)."""
    d0, d1 = (b0[0] - a0[0], b0[1] - a0[1]), (b1[0] - a1[0], b1[1] - a1[1])
    cross = d0[0] * d1[1] - d0[1] * d1[0]
    turned = abs(cross) >= 0.5 * math.hypot(*d0) * math.hypot(*d1)      # turned 30 degrees or more
    p = None
    if turned:
        k = ((a1[0] - a0[0]) * d1[1] - (a1[1] - a0[1]) * d1[0]) / cross
        p = [a0[0] + d0[0] * k, a0[1] + d0[1] * k]
    if math.dist(b0, a1) > OUTLINE_JOIN_M:
        if p is not None and math.dist(p, b0) <= PASSAGE_M and math.dist(p, a1) <= PASSAGE_M \
                and min(math.dist(p, b0), math.dist(p, a1)) > CORNER_ON_M:
            return "corner", p
        return "passage", None
    if p is not None:
        return ("corner", p) if math.dist(p, b0) <= OUTLINE_JOIN_M and math.dist(p, a1) <= OUTLINE_JOIN_M else ("ends", None)
    if abs((a1[0] - a0[0]) * d0[1] - (a1[1] - a0[1]) * d0[0]) / math.hypot(*d0) > _STEP_M:
        return "ends", None
    return "run", None


def _corners(chain: list) -> list[list[float]] | None:
    """The corners of the outline a ring of walls makes (_join's)."""
    pts: list[list[float]] = []
    for (a0, b0), (a1, b1) in zip(chain, chain[1:] + chain[:1]):
        kind, p = _join(a0, b0, a1, b1)
        if kind == "corner":
            pts.append(p)
        elif kind in ("ends", "passage"):
            pts += [list(b0), list(a1)]
    ring = _ring([[round(x, 3) + 0.0, round(y, 3) + 0.0] for x, y in pts])
    return ring if len(ring) >= 3 else None


# ── Floorplanner (FML v3.0, JSON) ───────────────────────────────────────────────────────────────────────────────────

def _is_fml(doc: dict) -> bool:
    floors = doc.get("floors")
    if isinstance(floors, list) and any(isinstance(f, dict) and isinstance(f.get("designs"), list) for f in floors[:20]):
        return True
    if isinstance(doc.get("designs"), list):
        return True
    walls = doc.get("walls")
    return isinstance(walls, list) and any(isinstance(w, dict) and isinstance(w.get("a"), dict) and isinstance(w.get("b"), dict) for w in walls[:20])


def parse_floorplanner(data: bytes, *, level: str | None = None) -> dict[str, Any]:
    """Floorplanner's FML (JSON), or the zip its export comes in, into the contract."""
    if data[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            fml = next(i for i in z.infolist() if i.filename.lower().endswith(".fml"))
            with z.open(fml) as fh:
                data = fh.read(FML_MAX_BYTES + 1)              # never more than that inflated, whatever the zip says
        except (StopIteration, zipfile.BadZipFile, OSError, RuntimeError, ValueError, EOFError, zlib.error) as exc:
            raise PlanFileError("The .fml file in this zip could not be read.", "unreadable") from exc
        if len(data) > FML_MAX_BYTES:
            raise PlanFileError("The .fml file in this zip is too large to be a floor plan.", "too_large")
    text = _text(data).lstrip()
    if text.startswith("<"):
        raise PlanFileError("This is Floorplanner's older XML form of FML, which PadSpan doesn't read. "
                            "Export the project again (Quick Export) for the newer JSON form.", "unreadable", why="fml_xml")
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise PlanFileError("This FML file could not be read as JSON.", "unreadable") from exc
    if not isinstance(doc, dict) or not _is_fml(doc):
        raise PlanFileError("No Floorplanner floors or walls were found in this file.", "not_scan")
    return _floorplanner_doc(doc, level=level)


def _pt_cm(p: Any) -> list[float] | None:
    if not isinstance(p, dict):
        return None
    x, y = _num(p.get("x")), _num(p.get("y"))
    return [x / 100.0, y / 100.0] if x is not None and y is not None else None


def _floorplanner_doc(doc: dict, *, level: str | None) -> dict[str, Any]:
    if isinstance(doc.get("floors"), list):
        floors = [f for f in doc["floors"] if isinstance(f, dict)]
    elif isinstance(doc.get("designs"), list):
        floors = [doc]
    else:
        floors = [{"id": "plan", "name": doc.get("name") or "Plan", "designs": [doc]}]
    levels = [{"id": str(f.get("id") if f.get("id") is not None else i + 1), "name": str(f.get("name") or f"Floor {i + 1}"),
               "elevation_m": 0.0} for i, f in enumerate(floors)]
    designs: dict[str, tuple[dict, int]] = {}
    for lv, f in zip(levels, floors):
        ds = [d for d in (f.get("designs") or []) if isinstance(d, dict)]
        used = next((d for d in ds if _list(d, "walls") or _list(d, "areas")), None)
        if used is not None:
            designs[lv["id"]] = (used, len(ds) - 1)
    chosen = _choose(levels, list(designs), level, None)
    design, others = designs[chosen]
    out = _Out("floorplanner")
    out.skip("other_designs", others)
    for w in _list(design, "walls"):
        a, b = _pt_cm(w.get("a")) if isinstance(w, dict) else None, _pt_cm(w.get("b")) if isinstance(w, dict) else None
        if a is None or b is None:
            out.skip("bad")
            continue
        if isinstance(w.get("c"), dict):
            out.skip("curves")                                  # a curved wall, drawn straight
        out.wall(a, b)
        ln = math.dist(a, b)
        for o in _list(w, "openings"):
            t, width = (_num(o.get("t")), _num(o.get("width"))) if isinstance(o, dict) else (None, None)
            if t is None or not width or width <= 0 or ln <= 0:
                out.skip("bad")
                continue
            ux, uy = (b[0] - a[0]) / ln, (b[1] - a[1]) / ln
            cx, cy, h = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, width / 200.0
            kind = o.get("type") if o.get("type") in ("door", "window") else "opening"
            out.openings.append({"kind": kind, "a_m": [round(cx - ux * h, 3), round(cy - uy * h, 3)],
                                 "b_m": [round(cx + ux * h, 3), round(cy + uy * h, 3)]})
    for ar in _list(design, "areas"):
        pts = [_pt_cm(p) for p in _list(ar, "poly")] if isinstance(ar, dict) else []
        ring = _ring([p for p in pts if p is not None]) if pts and None not in pts else []
        if len(ring) < 3 or _area(ring) <= 0.01:
            out.skip("bad")
            continue
        name = str(ar.get("customName") or ar.get("name") or "").strip() or None
        out.room(name, ring, chosen)
    out.skip("furniture", len(_list(design, "items")))
    out.skip("annotations", len(_list(design, "labels")) + len(_list(design, "lines")) + len(_list(design, "dimensions")))
    out.skip("other", len(_list(design, "surfaces")))
    return out.result(levels, chosen)
