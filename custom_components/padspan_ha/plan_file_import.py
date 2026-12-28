# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
Plan files from other apps ("More imports", approved by the owner 2026-11-23; free, as all plan making is):
Easy Floorplan's card YAML, DXF drawings and Floorplanner's FML; and Spatial Context's layouts, read from it in Home
Assistant by the panel (#108, 2026-12-22; see SC_FORMAT). Each is read into roomplan_import's contract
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
        if _is_spatial_context(doc):
            return _done(parse_spatial_context(doc, across_m=across_m, level=level, floor_id=floor_id, area_names=area_names),
                         "spatial_context")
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
# One closed shape is a room unless it is larger than a room or walls divide it: then it is a floor's outline (a
# house drawn as its outside wall with the inner walls as lines), checked as a floor is. Review 2026-12-20: by area alone
# a metres 12 x 11 m house with its inner walls was flagged as feet. Whether walls divide it is rooms_within's (the one
# rule for "one room or several", review 2026-12-22 B4: a length of wall inside said two rooms sharing a 4 m wall were one,
# and a kitchen with its island several). Left as it was, on purpose: a room over about
# 14 m² drawn in feet under a metres header reads over 150 m², so as an outline, and isn't called slipped; a lone outline
# that size is as likely a house in metres; such a scan fits no drawn room, which the scan's correction then shows.
# Said, never done: "Read it in feet" sends the file again with unit_fix (rescale).
UNIT_FIXES: dict[str, float] = {"ft": 0.3048, "in": 0.0254, "m_ft": 1 / 0.3048, "m_in": 1 / 0.0254}
UNIT_OFFERED: dict[float, tuple[str, ...]] = {1.0: ("ft", "in"), 0.3048: ("m_ft",), 0.0254: ("m_in",)}
UNIT_ROOM_M2, UNIT_FLOOR_M = (0.9, 150.0), (2.0, 60.0)
INSIDE_CLEAR_M = 0.3          # a wall's thickness (WALL_M): a wall this near an outline's edge is on it, further out is outside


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
    held = rooms_within(rooms[0], [(w["a_m"], w["b_m"]) for w in parsed.get("walls") or []]) if len(rooms) == 1 else None
    one = (len(rooms) == 1 and _area(rooms[0]) <= UNIT_ROOM_M2[1]                  # larger, or walls dividing it:
           and held is not None and held <= 1)                                     # a floor's outline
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

    def wall(self, a: list[float], b: list[float]) -> bool:
        """Drawn, where it is a new wall (at the millimetre): whether it was."""
        a, b = [round(a[0], 3) + 0.0, round(a[1], 3) + 0.0], [round(b[0], 3) + 0.0, round(b[1], 3) + 0.0]   # never -0.0
        key = tuple(sorted((tuple(a), tuple(b))))
        if a == b or key in self._edges:                     # two rooms' shared edge is one wall
            return False
        self._edges.add(key)
        self.walls.append({"a_m": a, "b_m": b})
        return True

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
    return _drawn(out, walls_u, rooms_u, openings_u, doors_u, levels, chosen, across_m=across_m, no_size=PlanFileError(
        "Easy Floorplan drawings have no unit, and this one has no doors to judge one by. "
        "Type the drawing's width (outside wall to outside wall) and pick the file again.", "need_size"))


def _drawn(out: _Out, walls_u: list, rooms_u: list, openings_u: list, doors_u: list, levels: list[dict], chosen: str, *,
           across_m: float | None, no_size: PlanFileError, unit_m: float | None = None) -> dict[str, Any]:
    """A drawing read in its own units (walls_u [(a, b)], rooms_u [(name, points)], openings_u [(kind, a, b)], doors_u the
    doors' widths) into the contract at one scale: unit_m, the drawing's own metres a unit ("file"); else the width typed
    ("typed"); else its doors, DOOR_M wide ("doors"); else no_size is raised. Easy Floorplan's and Spatial Context's."""
    xs = [p[0] for w in walls_u for p in w] or [p[0] for _n, pts in rooms_u for p in pts]
    width_u = (max(xs) - min(xs)) if xs else 0.0
    if unit_m:
        s, scale = unit_m, "file"
    elif across_m and width_u > 0:
        s, scale = across_m / width_u, "typed"
    elif doors_u:
        s, scale = DOOR_M / sorted(doors_u)[len(doors_u) // 2], "doors"
    else:
        raise no_size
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


# ── Spatial Context ─────────────────────────────────────────────────────────────────────────────────────────────────

# Spatial Context (the spatial_context integration, github.com/Greminn/ha-spatial-context; #108, 2026-12-22: "The link
# overlay and Spatial Context are still to come"): a floor plan traced in Home Assistant, one layout a Home Assistant
# floor. The panel reads it through Spatial Context's own websocket commands, spatial_context/list_floors and
# spatial_context/get_layout (an administrator's, as this import is; read, never written; views/rough_plan.js), and
# sends it here as one JSON document, {"format": SC_FORMAT, "version": 1, "floors": [{floor_id, name, layout}]}. A
# layout, as its storage.py and frontend/src/types.ts keep it (read for this): rooms [{id, name, area_id, points [[x, y]]}],
# walls [{id, material, thickness_cm, points}] (a polyline), openings [{wallId, type door|window, x, y, width}] (x, y
# the opening's centre on its wall, width along the wall's segment there: geometry.ts openingEndpoints), pins (placed
# devices, [{device_id, x, y, room_id, height_m}]) and scale {points [[x, y], [x, y]], meters} (Set scale: two points a
# known distance apart), all in the editor's own units, y down, as every plan here is. Its floors are Home Assistant's,
# as PadSpan's are, so the layout of the floor chosen is drawn unasked. A room linked to a Home Assistant area is named
# as that area, so its outline is offered to that room. Walls keep their line only (their material, thickness and
# signal loss are Spatial Context's); placed devices are left out and counted, as Easy Floorplan's are.
SC_FORMAT = "spatial_context.layouts"


def _is_spatial_context(doc: Any) -> bool:
    return isinstance(doc, dict) and doc.get("format") == SC_FORMAT and isinstance(doc.get("floors"), list)


def _sc_pt(v: Any) -> tuple[float, float] | None:
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        x, y = _num(v[0]), _num(v[1])
        if x is not None and y is not None:
            return x, y
    return None


def _sc_id(v: Any) -> str | None:
    """A wall's id or an opening's wallId as a key, or None where it has none: a missing id never matches another."""
    return None if v is None or str(v).strip() == "" else str(v)


def _sc_unit_m(scale: Any) -> float | None:
    """Metres a unit from Spatial Context's Set scale (its storage.meters_per_unit), or None where it has none."""
    pts = [_sc_pt(p) for p in _list(scale, "points")] if isinstance(scale, dict) else []
    m = _num(scale.get("meters")) if isinstance(scale, dict) else None
    if len(pts) != 2 or None in pts or not m or m <= 0:
        return None
    d = math.dist(pts[0], pts[1])
    return m / d if d > 0 else None


def parse_spatial_context(doc: dict, *, across_m: float | None = None, level: str | None = None, floor_id: str | None = None,
                          area_names: dict[str, str] | None = None) -> dict[str, Any]:
    """Spatial Context's layouts (the panel's document, SC_FORMAT) into the contract: the layout of the floor `floor_id`
    (or `level`, one of its floors); a floor it has no layout for is asked (PlanFileError "pick_level", why "sc_floor")."""
    floors = [f for f in _list(doc, "floors") if isinstance(f, dict) and isinstance(f.get("layout"), dict) and str(f.get("floor_id") or "")]
    levels = [{"id": str(f["floor_id"]), "name": str(f.get("name") or f["floor_id"]), "elevation_m": 0.0} for f in floors]
    by_id = {lv["id"]: f["layout"] for lv, f in zip(levels, floors)}
    content = [i for i, lay in by_id.items() if _list(lay, "rooms") or _list(lay, "walls")]
    if not content:
        raise PlanFileError("Nothing to draw: no walls or rooms were found in this file.", "empty")
    if level is not None and level in by_id:
        chosen = level
    elif level is None and floor_id in content:
        chosen = str(floor_id)
    else:
        raise PlanFileError("Spatial Context has no layout for this floor. Choose which of its floors to draw.", "pick_level",
                            [lv for lv in levels if lv["id"] in content], why="sc_floor")
    lay = by_id[chosen]
    out = _Out("spatial_context")
    walls_u: list[tuple[tuple[float, float], tuple[float, float]]] = []
    wall_pts: dict[str | None, list[tuple[float, float]]] = {}     # never a None key: _sc_id
    for w in _list(lay, "walls"):
        pts = [_sc_pt(q) for q in _list(w, "points")] if isinstance(w, dict) else []
        if len(pts) < 2 or None in pts:
            out.skip("bad")
            continue
        wid = _sc_id(w.get("id"))
        if wid is not None:                   # a wall with no id is drawn, and no opening is on it
            wall_pts[wid] = pts               # type: ignore[assignment]
        walls_u += list(zip(pts, pts[1:]))    # type: ignore[arg-type]
    rooms_u: list[tuple[str | None, list[tuple[float, float]]]] = []
    for r in _list(lay, "rooms"):
        pts = [_sc_pt(q) for q in _list(r, "points")] if isinstance(r, dict) else []
        if len(pts) < 3 or None in pts:
            out.skip("bad")
            continue
        area = str(r.get("area_id") or "")
        rooms_u.append(((area_names or {}).get(area) or str(r.get("name") or "").strip() or None, pts))   # type: ignore[arg-type]
    # Larger than a floor of a house is refused before each opening is looked for along its wall, as a DXF's is: more
    # walls than MAX_WALLS, or more of their pieces to go through for the openings than _MAX_LOOKS. Counted, not
    # measured, so its Set scale isn't the cause: said as its own (sc_too_many), never as TOO_BIG (the panel's "Check
    # Set scale on it there", views/rough_plan.js SC_CODE).
    opens = _list(lay, "openings")
    if len(walls_u) > MAX_WALLS or sum(len(wall_pts.get(_sc_id(o.get("wallId")), ())) for o in opens if isinstance(o, dict)) > _MAX_LOOKS:
        raise PlanFileError("This floor in Spatial Context has more walls than a floor of a house (3,000 at most), or its "
                            "doors and windows sit on walls traced with too many points, so it wasn't drawn. Trace its walls "
                            "there with fewer points.", "too_large", why="sc_too_many")
    openings_u: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    doors_u: list[float] = []
    for o in opens:
        kind = o.get("type") if isinstance(o, dict) else None
        c = _sc_pt([o.get("x"), o.get("y")]) if isinstance(o, dict) else None
        wd = _num(o.get("width")) if isinstance(o, dict) else None
        wp = wall_pts.get(_sc_id(o.get("wallId"))) if isinstance(o, dict) else None
        if kind not in ("door", "window") or c is None or not wd or wd <= 0 or not wp:
            out.skip("bad")
            continue
        a, b = min(zip(wp, wp[1:]), key=lambda seg: G._seg_dist(c, seg[0], seg[1]))  # noqa: SLF001 — its wall's nearest segment
        ux, uy = _unit(a, b)
        if (ux, uy) == (0.0, 0.0):
            out.skip("bad")
            continue
        openings_u.append((kind, (c[0] - ux * wd / 2, c[1] - uy * wd / 2), (c[0] + ux * wd / 2, c[1] + uy * wd / 2)))
        if kind == "door":
            doors_u.append(wd)
    out.skip("devices", len(_list(lay, "pins")))
    return _drawn(out, walls_u, rooms_u, openings_u, doors_u, levels, chosen, across_m=across_m, unit_m=_sc_unit_m(lay.get("scale")),
                  no_size=PlanFileError("This floor has no scale in Spatial Context, and no doors to judge one by. Set scale "
                                        "on it there, or type the drawing's width and read it again.", "need_size", why="sc_no_scale"))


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
# A room's outline from imperfect wall segments (the owner's open-plan living room and kitchen, 2026-12-21; reviews of
# 2026-12-21: "one method, not a stack of rules", "real scans are noisy"). The room is what the walls enclose, read in
# one way for every case (_outline, _enclose):
#   1. an end within a wall's thickness (WALL_M) of another wall stands on it (a scan's ends land a few centimetres off;
#      two rooms scanned on their own give the wall between them twice): joined to it, at the corner where their lines
#      cross when they turn, else at its nearest point (a kink, an overlap: never squared);
#   2. from each end left free to the wall ends nearest it, a wall the scan may have missed (_bridges): between two free
#      ends round the corner where their walls' lines cross, where it lies ahead of both (it extends both walls; A1);
#      else straight, end to end (to a corner or junction too, a gap running to it), where that runs on from the walls
#      ending there and never back along one. Up to a missed piece of wall (OUTLINE_JOIN_M) long, or round a corner, it
#      is wall; longer, up to the widest doorless opening (PASSAGE_M), a passage;
#   3. walls and bridges cut the floor into faces (_faces), and the faces they enclose are the room, but for a pocket (a
#      face less than half of whose edge is scanned wall) the two readings of a gap disagree on: one that meets the
#      outside only across gaps and the room across a scanned wall (a chimney breast whose sides were missed) is outside,
#      the outline going round it by walls and missed pieces; one that meets the room only across gaps and the outside
#      across a scanned wall (an alcove, a bay, a hall glimpsed through a doorway) is the room's only if the owner says
#      so: kept, its mouth flagged to confirm, unless it is open beyond (a passage out of it). A pocket thinner on
#      average than a wall is thick is no space either way: the outline runs across its mouth (a stub by a doorway);
#   4. the outline traced round the faces kept, a corner within a scan's noise of a straight line dropped (NOISE_M);
#      each passage on it kept as an opening to confirm. Faces enclosed apart from it are said, never dropped silently.
# The work is bounded: each end looks at its nearest free ends only, every lookup by cells (a whole floor: a second);
# a drawing whose walls stand near or across each other far more than a house's is refused (_MAX_LOOKS, _MAX_CROSSINGS).
# The lengths, from how houses are built (none from any one scan):
OUTLINE_JOIN_M = 1.0      # a missed piece of wall, joined as wall: no wider than a single door's opening with its frame
                          # (a 0.9 m leaf); a doorway the phone saw comes as its own door or opening
PASSAGE_M = 1.5           # the widest doorless opening between rooms: a double doorway (two 0.76 m leaves); wider, the
                          # drawing is open or a wall was never seen, and the scan stays without an outline (said why)
WALL_M = 0.3              # an outside wall's thickness, the thickest a house has: an end this near another wall is on it,
                          # and a pocket thinner than this on average is inside a wall, no space
CORNER_ON_M = WALL_M / 2  # half of it: a corner may lie this far behind an end, a bridge start this far back along its
                          # wall, and still extend it
STRAY_SHARE = 0.5         # walls outside the outline (a stub, a glimpse of the hall through a doorway) at most this share of
                          # its length: more, and the outline is one room of a floor whose other rooms lie outside it
OPEN_LOOK_M = 6.0         # how wide a gap is looked for to say why an outline stays open (said, never closed)
NOISE_M = 0.06            # a scan's noise: each end up to 2 cm off on either axis, so one wall measured in two pieces may
                          # stand this far apart across (a step under it is no step; a curve's or a kink's corners stand out)
_NEAR_ENDS = 8            # each free end bridged to this many of its nearest free ends at most (a scan: one or two)
_EPS_M = 0.002            # points this near are one point of the walls' drawing
_GRID_M = 1.0             # the cells wall lines are kept in, to look only near a door or window
_TOUCH_GRID_M = 0.1       # ...and a symbol's lines, to find the lines touching each (a sofa's hatching: thousands in 3 m²)
_CENTRE_SHARE = 0.25      # centre lines are a file's walls only with at least this share of its wall outlines' length
MAX_WALLS = 3000          # a floor of a house (ws_maps.SCAN_MAX_WALLS): a layered file with more is refused before its
                          # openings are looked for
MAX_SYMBOL_LINES = 20000  # ...and with more lines of doors, windows, openings and furniture than this
_MAX_LOOKS = 1_000_000    # ...and one whose outline means going through more walls or ends near each other than this (a
                          # floor of 3,000 walls: ~100,000), or ten times this among the pieces its joins and bridges make
_MAX_CROSSINGS = 300_000  # (~2,800,000), or more of them crossing each other than this (~100,000): a grid of lines (review B4)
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
    lines = [(a, b) for a, b in lines if out.wall(a, b)]       # a line drawn twice is one wall, read once (review B4)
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
    mouths = (why or {}).pop("pockets", []) if ring else []
    walls = _Cells([_box(e) for e in lines], _GRID_M)
    across = _Cells([_box(e) for e in gaps + mouths], _GRID_M) if gaps or mouths else None
    for role, kind in (("doors", "door"), ("windows", "window"), ("openings", "opening")):
        for group in _touching(by.get(role, [])):
            ab = _opening(group, lines, walls)
            if ab is None and across is not None:     # a door standing in a passage the outline was closed across
                ab = _opening(group, gaps + mouths, across)
            if ab is None:
                out.skip("other")
            else:
                out.openings.append({"kind": kind, "a_m": ab[0], "b_m": ab[1]})
    # Each passage the outline was closed across is an opening (the walls stay what the phone measured), but where a
    # door's or window's symbol already stands in it: kept as a passage (the doorways between rooms, for the rooms' links
    # to come), wider than a door and so to confirm (it may be glass the phone saw through). A pocket's mouth inside the
    # outline (an alcove's, or a doorway's with a hall beyond) too: what lies behind it is the room's only if the owner
    # says so.
    mids = [((o["a_m"][0] + o["b_m"][0]) / 2, (o["a_m"][1] + o["b_m"][1]) / 2) for o in out.openings]
    out.openings += [{"kind": "opening", "a_m": list(a), "b_m": list(b), "passage": True, "confirm": True, **({"pocket": True} if pocket else {})}
                     for (a, b), pocket in [*((g, False) for g in gaps), *((g, True) for g in mouths)]
                     if not any(G._seg_dist(m, a, b) <= OPENING_NEAR_M for m in mids)]  # noqa: SLF001
    out.objects += [_piece(group) for group in _touching(by.get("furniture", []))]
    if outline:
        out.outline = why if why and why.get("closed") is False else \
            {"closed": True, "gaps": len(gaps), "widest_m": round(max((math.dist(a, b) for a, b in gaps), default=0.0), 2),
             **({"pockets": len(mouths)} if mouths else {}), **{k: v for k, v in (why or {}).items() if v}}
    if ring:
        out.room(None, ring, "dxf")
        out.warnings.append("The file has no room outline: the room's shape was inferred from its walls")
        if gaps:
            out.warnings.append(f"Its walls leave {len(gaps)} open passage(s), {out.outline['widest_m']:.2f} m at the widest: "
                                "the outline was closed across each, kept as an opening")
        if out.outline.get("corners"):
            out.warnings.append(f"{out.outline['corners']} corner(s) the scan missed were closed where their walls meet")
        if mouths:
            out.warnings.append(f"{len(mouths)} pocket(s) closed only by walls the scan missed (an alcove, a bay, or a hall seen "
                                "through a doorway) were kept in the room: confirm each, its mouth kept as a passage")
        if out.outline.get("apart"):
            out.warnings.append(f"{out.outline['apart']} more room(s) enclosed apart from this one were left out: scan each on its own")


def _box(pts: Any, grow: float = 0.0) -> tuple[float, float, float, float]:
    """The box round points, grown by `grow` each way."""
    return (min(p[0] for p in pts) - grow, min(p[1] for p in pts) - grow, max(p[0] for p in pts) + grow, max(p[1] for p in pts) + grow)


class _Cells:
    """Boxes (finite) kept by the cells of `size` metres they cover, so what is near a door or window is found without
    looking at every line of the file; a box over _WIDE cells across (a long wall) is on a list every look sees."""
    _WIDE = 32

    def __init__(self, boxes: list[tuple], size: float) -> None:
        self.size = size
        self.looked = 0                                   # the boxes every look so far went through, repeats and all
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
            got = list(self.cells.values())                                           # a look as wide as the file: all
        else:
            xs, ys = self._span(b)
            got = [self.cells.get((cx, cy), ()) for cx in xs for cy in ys]
        self.looked += len(self.wide) + sum(map(len, got))
        return set(self.wide) | {i for v in got for i in v}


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


def _unit(a: Any, b: Any) -> tuple[float, float]:
    """The unit vector from a to b ((0, 0) where they are one point)."""
    ln = math.dist(a, b)
    return ((b[0] - a[0]) / ln, (b[1] - a[1]) / ln) if ln > 0 else (0.0, 0.0)


def _ahead(p: Any, q: Any, u: Any) -> float:
    """How far q lies ahead of p along u."""
    return (q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1]


def _cross_at(p: Any, u: Any, q: Any, v: Any) -> tuple[float, float] | None:
    """Where the line from p along u crosses the line from q along v, where they turn 30 degrees or more."""
    c = u[0] * v[1] - u[1] * v[0]
    if abs(c) < 0.5:
        return None
    k = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / c
    return (p[0] + u[0] * k, p[1] + u[1] * k)


def _nearest(p: Any, a: Any, b: Any) -> tuple[float, float]:
    """The point of the segment a-b nearest p."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return (a[0] + dx * t, a[1] + dy * t)


def _meets(a: Any, b: Any, c: Any, d: Any) -> list[tuple[float, float, tuple]]:
    """Where the segments a-b and c-d cross or touch (within _EPS_M): (how far along a-b, how far along c-d, 0 to 1, the
    point). An end touching the other segment is that end itself, on both: one point, never two a hair apart."""
    out = []
    for e, (s0, s1), mine in ((c, (a, b), 0), (d, (a, b), 1), (a, (c, d), 2), (b, (c, d), 3)):
        x = _nearest(e, s0, s1)
        if math.dist(e, x) <= _EPS_M:
            n = math.dist(s0, s1)
            t = math.dist(s0, x) / n if n > 0 else 0.0
            out.append((t, float(mine), tuple(e)) if mine < 2 else (float(mine - 2), t, tuple(e)))
    r, s = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
    den = r[0] * s[1] - r[1] * s[0]
    if not out and abs(den) > 1e-9 * math.hypot(*r) * math.hypot(*s):
        w = (c[0] - a[0], c[1] - a[1])
        t, u = (w[0] * s[1] - w[1] * s[0]) / den, (w[0] * r[1] - w[1] * r[0]) / den
        if 0 < t < 1 and 0 < u < 1:
            out.append((t, u, (a[0] + r[0] * t, a[1] + r[1] * t)))
    return out


class _Busy(Exception):
    """More looking than _MAX_LOOKS or _MAX_CROSSINGS allow: walls near or across each other far more than a house's."""


def _bridges(segs: list, reach: float, doorways: bool = False) -> tuple[list[tuple], set[int], dict[int, tuple], dict[int, float]]:
    """Steps 1 and 2: the pieces of the walls' drawing, each (from, to, kind, bridge): the walls and the joins of ends
    standing on a wall ("W", -1), and the walls the scan may have missed from each end left free, no longer than `reach`
    ("M" wall, "P" passage; a corner's two legs one bridge). With the bridges that are corners the scan missed (their ends
    further apart than a missed piece of wall), each bridge's two ends, and its stretch of missing wall (a corner's: its
    longer leg). `doorways` (rooms_within): also from each free end along its own wall to the first wall it meets, no
    further than `reach` (_doorways)."""
    pieces = [(a, b, "W", -1) for a, b in segs]
    cells = _Cells([_box(s, WALL_M) for s in segs], _GRID_M)
    on = [[False, False] for _ in segs]
    inside: set[int] = set()                                     # ends inside a wall measured in pieces (tips' numbers)
    for i, (a, b) in enumerate(segs):
        near = sorted(cells.near(_box((a, b), WALL_M)))
        if cells.looked > _MAX_LOOKS:
            raise _Busy
        for j in near:
            if j == i:
                continue
            c, d = segs[j]
            far = [G._seg_dist(a, c, d), G._seg_dist(b, c, d)]  # noqa: SLF001
            uj = _unit(c, d)
            for k, (p, q) in enumerate(((a, b), (b, a))):
                on[i][k] = on[i][k] or far[k] <= _EPS_M
                # An end within a scan's noise of a wall running on past it, in line: one wall measured in two pieces,
                # wherever they meet, overlapping or not. No end of a wall: on it, and no bridge comes to it (review B1).
                u = _unit(q, p)
                if far[k] <= NOISE_M and abs(u[0] * uj[1] - u[1] * uj[0]) < 0.5 and max(_ahead(p, c, u), _ahead(p, d, u)) > NOISE_M:
                    on[i][k] = True
                    inside.add(2 * i + k)
            k = 0 if far[0] <= far[1] else 1                    # the end nearer that wall stands on it, never both (a jamb
                                                                 # piece's far end, by a corner, is still free)
            if far[k] <= _EPS_M or far[k] > WALL_M:
                continue
            on[i][k] = True
            if _meets(a, b, c, d):                               # it reaches that wall already: an end run past it
                continue
            p, u = (a, _unit(b, a)) if k == 0 else (b, _unit(a, b))
            x = _cross_at(p, u, c, _unit(c, d))
            if x is not None and math.dist(x, p) <= WALL_M and G._seg_dist(x, c, d) <= WALL_M:  # noqa: SLF001
                if _ahead(p, x, u) > 0:                           # the corner they meet at (that wall's end comes to it too)
                    n = _nearest(x, c, d)
                    pieces += [(p, x, "W", -1)] + ([(x, n, "W", -1)] if math.dist(x, n) > _EPS_M else [])
                continue                                         # behind this end: that wall's own end comes to this line
            pieces.append((p, _nearest(p, c, d), "W", -1))      # in line, or a kink: to its nearest point
    # Each wall's ends, the way its wall runs on past each; a free end is bridged to its nearest ends (another's free
    # end, or a corner or junction a gap runs to), never back along a wall ending at either.
    tips = [(p, _unit(q, p), i, not on[i][k]) for i, (a, b) in enumerate(segs) for k, (p, q) in enumerate(((a, b), (b, a)))]
    far = reach * math.sqrt(2)                              # a corner's two legs, each up to `reach`, at right angles
    spots = _Cells([_box([t[0]]) for t in tips], max(far, _GRID_M))
    ways = lambda n: [t[1] for t in (tips[m] for m in spots.near(_box([tips[n][0]], WALL_M))) if math.dist(t[0], tips[n][0]) <= WALL_M]  # noqa: E731
    pairs = set()
    for n, (p, _u, i, free) in enumerate(tips):
        if free:
            near = sorted((math.dist(p, tips[m][0]), m) for m in spots.near(_box([p], far)) if tips[m][2] != i and m not in inside)
            if spots.looked > _MAX_LOOKS:
                raise _Busy
            pairs.update((min(n, m), max(n, m)) for d, m in near[:_NEAR_ENDS] if d <= far)
    corners: set[int] = set()
    ends: dict[int, tuple] = {}
    stretch: dict[int, float] = {}
    for bid, (n, m) in enumerate(sorted(pairs)):
        (p, u, _i, free_p), (q, v, _j, free_q) = tips[n], tips[m]
        x = _cross_at(p, u, q, v) if free_p and free_q else None     # a wall ending at a corner already runs on no further
        if x is not None and max(math.dist(p, x), math.dist(x, q)) <= reach and all(_ahead(p, x, w) >= -CORNER_ON_M for w in ways(n)) \
                and all(_ahead(q, x, w) >= -CORNER_ON_M for w in ways(m)):
            # Round the corner where their lines cross, ahead of both ends (it extends both walls): a corner the scan
            # missed is wall; an end on the corner leaves a gap along the other wall, wall or passage by its length.
            ln = math.dist(p, x) + math.dist(x, q)
            kind = "M" if min(_ahead(p, x, u), _ahead(q, x, v)) > CORNER_ON_M or ln <= OUTLINE_JOIN_M else "P"
            pieces += [(s, t, kind, bid) for s, t in ((p, x), (x, q)) if math.dist(s, t) > _EPS_M]
            if kind == "M" and math.dist(p, q) > OUTLINE_JOIN_M:
                corners.add(bid)
            stretch[bid] = max(math.dist(p, x), math.dist(x, q))
        elif math.dist(p, q) <= reach and all(_ahead(p, q, w) >= -CORNER_ON_M for w in ways(n)) \
                and all(_ahead(q, p, w) >= -CORNER_ON_M for w in ways(m)):
            pieces.append((p, q, "M" if math.dist(p, q) <= OUTLINE_JOIN_M else "P", bid))   # on from both, back along neither
            stretch[bid] = math.dist(p, q)
        else:
            continue
        ends[bid] = (p, q)
    if doorways:
        pieces += _doorways(segs, [(p, u) for p, u, _i, free in tips if free], reach, len(pairs))
    return pieces, corners, ends, stretch


def _doorways(segs: list, free: list, reach: float, first_id: int) -> list[tuple]:
    """A wall stopping short of another wall, in its own line, by no more than the widest opening between rooms (`reach`,
    PASSAGE_M) has a doorway there (review 2026-12-22 of 0.38.382, B1: a door hung at the end of the wall two rooms share,
    against the outer wall, left a gap from a wall's free end to a wall, which no bridge between two free ends closes).
    Each free end (p, u: the way its wall runs on past it) bridged to the first wall it meets straight ahead: a wall
    across its line, or one in line with it (its nearer end). Wider than `reach`, the opening is open plan: no doorway.
    Bridges ("M" up to a missed piece of wall, else "P"), ids from `first_id`."""
    cells = _Cells([_box(s_) for s_ in segs], max(reach, _GRID_M))
    out: list[tuple] = []
    for n, (p, u) in enumerate(free):
        if u == (0.0, 0.0):
            continue
        tip = (p[0] + u[0] * reach, p[1] + u[1] * reach)
        best = None
        for j in cells.near(_box([p, tip], NOISE_M)):
            c, d = segs[j]
            if G._seg_dist(p, c, d) <= _EPS_M:              # its own wall, or one it touches  # noqa: SLF001
                continue
            x = _cross_at(p, u, c, _unit(c, d))
            if x is not None:
                hits = [x] if G._seg_dist(x, c, d) <= NOISE_M else []  # noqa: SLF001
            else:                                            # in line with it: its nearer end, where the wall lies on the line
                hits = [e for e in (c, d) if abs((e[0] - p[0]) * u[1] - (e[1] - p[1]) * u[0]) <= NOISE_M]
            for x in hits:
                k = _ahead(p, x, u)
                if _EPS_M < k <= reach and (best is None or k < best[0]):
                    best = (k, tuple(x))
        if cells.looked > _MAX_LOOKS:
            raise _Busy
        if best is not None:
            out.append((p, best[1], "M" if best[0] <= OUTLINE_JOIN_M else "P", first_id + n))
    return out


def _faces(pieces: list) -> tuple[list, dict, dict, list]:
    """Step 3's drawing: the pieces cut where they cross or touch, ends within _EPS_M one point, ends standing alone
    taken off (a stub, a bridge to nowhere). (its points, each edge's (kind, bridge) by its two points, the face on the
    left of each edge from one point to the other, the faces as their edges in turn: the bounded ones anticlockwise, of
    positive area; each part's outside clockwise)."""
    boxes = [_box((a, b), _EPS_M) for a, b, _k, _n in pieces]
    cells = _Cells(boxes, _GRID_M)
    cuts: list[list[tuple]] = [[(0.0, tuple(a)), (1.0, tuple(b))] for a, b, _k, _n in pieces]
    crossing = 0
    for i, (a, b, _k, _n) in enumerate(pieces):
        bi = boxes[i]
        near = cells.near(bi)
        if cells.looked > 10 * _MAX_LOOKS or crossing > _MAX_CROSSINGS:
            raise _Busy
        for j in near:
            bj = boxes[j]
            if j > i and bj[0] <= bi[2] and bi[0] <= bj[2] and bj[1] <= bi[3] and bi[1] <= bj[3]:
                for t, s, x in _meets(a, b, pieces[j][0], pieces[j][1]):
                    cuts[i].append((t, x))
                    cuts[j].append((s, x))
                    crossing += 0 < t < 1 and 0 < s < 1
    pts: list[tuple[float, float]] = []
    keys: dict[tuple[int, int], list[int]] = {}

    def point(p: tuple) -> int:
        kx, ky = round(p[0] / _EPS_M), round(p[1] / _EPS_M)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for v in keys.get((kx + dx, ky + dy), ()):
                    if math.dist(pts[v], p) <= _EPS_M:
                        return v
        keys.setdefault((kx, ky), []).append(len(pts))
        pts.append(p)
        return len(pts) - 1
    rank = {"W": 0, "M": 1, "P": 2}                     # where pieces overlap, a wall is a wall
    kinds: dict[tuple[int, int], tuple[str, int]] = {}
    for (_a, _b, kind, bid), ts in zip(pieces, cuts):
        q = [point(x) for _t, x in sorted(ts)]
        for s, t in zip(q, q[1:]):
            e = (min(s, t), max(s, t))
            if s != t and (e not in kinds or rank[kind] < rank[kinds[e][0]]):
                kinds[e] = (kind, bid)
    adj: dict[int, set[int]] = {}
    for s, t in kinds:
        adj.setdefault(s, set()).add(t)
        adj.setdefault(t, set()).add(s)
    lone = [v for v, ns in adj.items() if len(ns) < 2]
    while lone:
        v = lone.pop()
        for w in adj.pop(v, ()):
            adj[w].discard(v)
            if len(adj[w]) == 1:
                lone.append(w)
    turn = {v: sorted(ns, key=lambda w, v=v: math.atan2(pts[w][1] - pts[v][1], pts[w][0] - pts[v][0])) for v, ns in adj.items()}
    at = {v: {w: n for n, w in enumerate(ws)} for v, ws in turn.items()}
    face_of: dict[tuple[int, int], int] = {}
    cycles: list[list[tuple[int, int]]] = []
    for v in sorted(turn):
        for w in turn[v]:
            h = (v, w)
            if h in face_of:
                continue
            cyc: list[tuple[int, int]] = []
            while h not in face_of:
                face_of[h] = len(cycles)
                cyc.append(h)
                a, b = h
                h = (b, turn[b][(at[b][a] - 1) % len(turn[b])])   # the next edge clockwise: this face kept on the left
            cycles.append(cyc)
    return pts, kinds, face_of, cycles


def _enclose(segs: list, reach: float, doorways: bool = False) -> dict[str, Any] | None:
    """Steps 1 to 4 with bridges up to `reach`: {ring: the outline (unrounded, its corners as traced), passages: [(a, b)]
    in its order, corners: missed, pockets: [(a, b)] mouths to confirm, apart: rooms enclosed apart} or None where
    nothing of a room's size is enclosed."""
    pieces, corner_ids, ends, stretch = _bridges(segs, reach, doorways)
    pts, kinds, face_of, cycles = _faces(pieces)
    ln = lambda h: math.dist(pts[h[0]], pts[h[1]])  # noqa: E731
    kind = lambda h: kinds[(min(h), max(h))]  # noqa: E731
    area = [sum(pts[a][0] * pts[b][1] - pts[b][0] * pts[a][1] for a, b in c) / 2 for c in cycles]
    room = {f for f, s in enumerate(area) if s > -1e-9}     # each part's outside runs clockwise; a sliver between two
    if not room:                                             # pieces of one wall is inside, never an outside
        return None
    per = [sum(ln(h) for h in c) for c in cycles]
    main = max(room, key=area.__getitem__)
    pockets = sorted((f for f in room if f != main and 2 * sum(ln(h) for h in cycles[f] if kind(h)[0] == "W") < per[f]),
                     key=area.__getitem__)
    is_pocket = set(pockets)
    thin = lambda f: area[f] / (per[f] / 2) < WALL_M  # noqa: E731
    # A face thinner on average than a scan's noise is no space: the inside of one wall measured twice (two pieces of it
    # overlapping a centimetre, a couple aside, each end joined to the other piece). It has no say in what its
    # neighbours are (review 2026-12-21 B1: kept, it stood for the room behind a pocket's back wall).
    slivers = {f for f in room if area[f] < NOISE_M * per[f] / 2}
    # A part of the drawing standing inside a face of another (a stub's bridges closing round clutter in a room): its
    # outside is that face, never the house's outside.
    up: dict[int, int] = {}

    def top(v: int) -> int:
        while up.get(v, v) != v:
            up[v] = up.get(up[v], up[v])
            v = up[v]
        return v
    for c in cycles:
        for a, b in c:
            up[top(a)] = top(b)
    host: dict[int, int] = {}
    outer = [f for f, s in enumerate(area) if s <= -1e-9]
    if len(outer) > 1:
        polys = {f: [pts[a] for a, _b in cycles[f]] for f in room}
        boxes = {f: _box(polys[f]) for f in room}
        for g in outer:
            p, part = pts[cycles[g][0][0]], top(cycles[g][0][0])
            holds = [f for f in room if boxes[f][0] <= p[0] <= boxes[f][2] and boxes[f][1] <= p[1] <= boxes[f][3]
                     and top(cycles[f][0][0]) != part and G.inside(p[0], p[1], polys[f])]
            if holds:
                host[g] = min(holds, key=area.__getitem__)
    kept = lambda g: g in room or host.get(g) in room  # noqa: E731

    def sides(f: int) -> tuple[set, set, set]:
        """What a face meets the faces kept across, what it meets the rest across, and those faces."""
        ins, outs, by = set(), set(), set()
        for a, b in cycles[f]:
            g = face_of[(b, a)]
            if g != f and g not in slivers:
                (ins if kept(g) else outs).add(kind((a, b))[0])
                by.add(g)
        return ins, outs, by

    def reaching_out(ins: set, outs: set) -> bool:          # the room reaching out: an alcove, a bay, a hall glimpsed
        return bool(ins) and "W" not in ins and "W" in outs
    todo, queued = list(pockets), set(pockets)              # the smallest first; a face's neighbours looked at again
    while todo:
        f = todo.pop(0)
        queued.discard(f)
        if f not in room:
            continue
        ins, outs, by = sides(f)
        inward = "W" in ins and bool(outs) and "W" not in outs and "P" not in ins   # the outside reaching in: round it
        if (inward and not thin(f)) or (reaching_out(ins, outs) and (thin(f) or "P" in outs)):
            room.discard(f)
            for g in by - queued:
                if g in is_pocket and g in room:
                    todo.append(g)
                    queued.add(g)
    edge = {h for f in room for h in cycles[f] if not kept(face_of[(h[1], h[0])])}
    nxt = {c[q]: c[(q + 1) % len(c)] for c in cycles for q in range(len(c))}

    def after(h: tuple) -> tuple:
        e = nxt[h]
        while e not in edge:                                 # across a face kept: on round the point
            e = nxt[(e[1], e[0])]
        return e
    loops, seen = [], set()
    for h in sorted(edge):
        loop = []
        while h not in seen:
            seen.add(h)
            loop.append(h)
            h = after(h)
        if loop:
            loops.append(loop)
    size = [sum(pts[a][0] * pts[b][1] - pts[b][0] * pts[a][1] for a, b in lp) / 2 for lp in loops]
    order = sorted((q for q in range(len(loops)) if size[q] >= MIN_ROOM_M2), key=lambda q: -size[q])
    if not order:
        return None
    best = loops[order[0]]
    ring = [list(pts[a]) for a, _b in best]
    apart = sum(1 for q in order[1:] if not RP._inside(list(pts[loops[q][0][0]]), ring))  # noqa: SLF001
    # The passages on it, each its bridge's two ends, the one come to first first.
    start = next((q for q, h in enumerate(best) if kind(h)[0] != "P"), 0)
    passages, corners = [], set()
    for h in best[start:] + best[:start]:
        k, bid = kind(h)
        if bid in corner_ids:
            corners.add(bid)
        if k == "P" and bid in ends and not any(b == bid for b, _ab in passages):
            p, q = ends[bid]
            passages.append((bid, (p, q) if math.dist(p, pts[h[0]]) <= math.dist(q, pts[h[0]]) else (q, p)))
    mouths = []
    for f in pockets:
        if f in room and reaching_out(*sides(f)[:2]):
            mouths += [ends[b] for b in sorted({kind(h)[1] for h in cycles[f] if kept(face_of[(h[1], h[0])])
                                                and face_of[(h[1], h[0])] != f and kind(h)[1] in ends})]
    keep = {q % len(best) for q, h in enumerate(best) for q in (q, q + 1) if kind(h)[0] == "P"}   # a passage's ends
    # The longest stretch of missing wall it closes, and whether that is a corner the scan missed (review C1).
    widest = max(((stretch[b], b in corner_ids) for b in {kind(h)[1] for h in best} if b in stretch), default=(0.0, False))
    # The rooms it holds (review 2026-12-22 B4: two rooms sharing a wall are two, whatever the wall's length): the faces
    # kept on its edge that are rooms by this method's own measures, a room's size (MIN_ROOM_M2), no thinner than a wall,
    # no pocket. A face standing free inside (a kitchen island, a walled column) is on no edge: no room of its own.
    rooms = sum(1 for f in room if f not in slivers and f not in is_pocket and not thin(f) and area[f] >= MIN_ROOM_M2
                and any(h in edge for h in cycles[f]))
    return {"ring": ring, "keep": keep, "passages": [ab for _b, ab in passages], "corners": len(corners), "pockets": mouths,
            "apart": apart, "widest": widest, "rooms": rooms}


def _simplified(ring: list, keep: set) -> list[list[float]]:
    """Step 4's corners: those within NOISE_M of a straight line dropped (Douglas-Peucker between the corners that
    stay: each passage's ends, and the two furthest apart), the rest kept as measured, never squared."""
    n = len(ring)
    mid = (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)
    a = max(range(n), key=lambda q: math.dist(mid, ring[q]))
    fixed = sorted(keep | {a, max(range(n), key=lambda q: math.dist(ring[a], ring[q]))})
    out = []
    for s, t in zip(fixed, fixed[1:] + [fixed[0] + n]):
        arc = [ring[q % n] for q in range(s, t + 1)]
        stay, todo = {0, len(arc) - 1}, [(0, len(arc) - 1)]
        while todo:
            i, j = todo.pop()
            far = max(range(i + 1, j), key=lambda q: G._seg_dist(arc[q], arc[i], arc[j]), default=None)  # noqa: SLF001
            if far is not None and G._seg_dist(arc[far], arc[i], arc[j]) > NOISE_M:  # noqa: SLF001
                stay.add(far)
                todo += [(i, far), (far, j)]
        out += [arc[q] for q in sorted(stay)][:-1]
    return out


def _outline(lines: list) -> tuple[list[list[float]] | None, list, dict[str, Any] | None]:
    """The room a scan's walls enclose, by the method above. (outline, the passages [(a, b)] on it, {corners: the corners
    the scan missed, pockets: the mouths [(a, b)] of pockets kept to confirm, apart: rooms enclosed apart from it}) or,
    where nothing closes, (None, [], why: {closed: False, why: "gap" (gap_m, the widest stretch a closing would need;
    `corner`: that stretch is a leg of a corner the scan missed, its walls stopping short of it) |
    "stray" (more wall outside it than STRAY_SHARE) | "walls" (none at all)}). PlanFileError "too_large" where reading it
    would go past _MAX_LOOKS or _MAX_CROSSINGS."""
    segs = [(tuple(a[:2]), tuple(b[:2])) for a, b in lines if math.dist(a[:2], b[:2]) > _EPS_M]
    try:
        got = _enclose(segs, PASSAGE_M) if len(segs) >= 3 else None
        wide = _enclose(segs, OPEN_LOOK_M) if got is None and len(segs) >= 3 else None
    except _Busy:
        raise PlanFileError(TOO_BIG, "too_large") from None
    if got is None:
        if wide is None:
            return None, [], {"closed": False, "why": "walls"}
        gap, corner = wide["widest"]                         # a passage, or a corner whose walls stop short of it
        return None, [], {"closed": False, "why": "gap", "gap_m": round(gap, 2), **({"corner": True} if corner else {})}
    ring = _simplified(got["ring"], got["keep"])
    if len(ring) < 3 or _area(ring) < MIN_ROOM_M2:
        return None, [], {"closed": False, "why": "walls"}
    # From the file's first wall on it, the way it is drawn, its end first: a ring that closed before reads as it did.
    flip = False
    for a, b in segs:
        mid, u = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), _unit(a, b)
        q = min(range(len(ring)), key=lambda q: G._seg_dist(mid, ring[q - 1], ring[q]))  # noqa: SLF001
        e = _unit(ring[q - 1], ring[q])
        if G._seg_dist(mid, ring[q - 1], ring[q]) <= NOISE_M and abs(_ahead((0, 0), e, u)) > 0.87:  # noqa: SLF001
            if _ahead((0, 0), e, u) < 0:
                ring, flip = ring[::-1], True
                q = len(ring) - q
            ring = ring[q % len(ring):] + ring[:q % len(ring)]
            break
    ring = [[round(x, 3) + 0.0, round(y, 3) + 0.0] for x, y in ring]
    if not holds_its_walls(ring, segs):
        return None, [], {"closed": False, "why": "stray"}
    put = lambda p: [round(p[0], 3) + 0.0, round(p[1], 3) + 0.0]  # noqa: E731
    gaps = [(put(b), put(a)) if flip else (put(a), put(b)) for a, b in got["passages"]]
    gaps.sort(key=lambda g: min(range(len(ring)), key=lambda q: G._seg_dist(g[0], ring[q - 1], ring[q])))  # noqa: SLF001
    return ring, gaps, {"corners": got["corners"], "pockets": [(put(a), put(b)) for a, b in got["pockets"]], "apart": got["apart"]}


def holds_its_walls(ring: list, walls: list) -> bool:
    """Whether a scan's one room outline is the room of the walls the scan saw ([(a, b)], its frame): the one rule for "is
    this outline the scan's room", read where the walls are known (_outline; a room a file drew, at its upload:
    ws_maps_scan_create). Walls outside it (beyond its edges by more than INSIDE_CLEAR_M) are no part of the room; a
    glimpse through a doorway or a stub may stand there, up to STRAY_SHARE of its perimeter. More, and the outline is one
    room of a floor whose other rooms lie outside it, or a thing inside a room whose walls stand round it (an earlier
    version took the bed for the room). Walls inside it are its partitions (rooms_within)."""
    ring = [tuple(p[:2]) for p in ring]
    if len(ring) < 3:
        return False
    edges = [(ring[q - 1], ring[q]) for q in range(len(ring))]
    outside = 0.0
    for a, b in walls:
        m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        if not RP._inside(m, ring) and min(G._seg_dist(m, e0, e1) for e0, e1 in edges) > INSIDE_CLEAR_M:  # noqa: SLF001
            outside += math.dist(a[:2], b[:2])
    return outside <= STRAY_SHARE * _perimeter(ring)


def rooms_within(P: list, walls: list) -> int | None:
    """How many rooms the closed outline P holds by its walls ([(a, b)], P's frame): the one rule for "is this outline one
    room or several" (roomplan_import.one_room, unit_slip). The outline's edges and the walls on it or in it (clear of it
    by no more than INSIDE_CLEAR_M; a wall seen through a doorway is no part of it) go through the outline method
    (_enclose), which counts the rooms they enclose: a wall dividing the outline makes two, whatever its length; a
    kitchen island or a stub makes none. A doorway in that wall keeps them two wherever it is (in its middle, at its
    end against another wall: _doorways), as long as it is no wider than the widest opening between rooms (PASSAGE_M, a
    double doorway); a wider opening makes them one open-plan room. None where the drawing is too busy to read (_Busy):
    not known to be one."""
    ring = [tuple(p[:2]) for p in P]
    if len(ring) < 3:
        return None
    edges = [(ring[q - 1], ring[q]) for q in range(len(ring))]

    def held(a: tuple, b: tuple) -> bool:
        m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        return RP._inside(m, ring) or min(G._seg_dist(m, e0, e1) for e0, e1 in edges) <= INSIDE_CLEAR_M  # noqa: SLF001
    segs = edges + [(tuple(a[:2]), tuple(b[:2])) for a, b in walls if math.dist(a[:2], b[:2]) > _EPS_M and held(a, b)]
    try:
        got = _enclose(segs, PASSAGE_M, doorways=True)
    except _Busy:
        return None
    return got["rooms"] if got else 0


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
