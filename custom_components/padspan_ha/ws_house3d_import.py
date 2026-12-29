# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Live Aboard's import (P7): a Sweet Home 3D file's doors, windows and
furniture, as candidates to preview.

Plan: docs/IDEA_ATLAS_3D_HOUSE.md ("P7 Import"). house3d_import_preview takes
an uploaded .sh3d the way the room import takes one (ws_floorplan_import.py:
the same base64 field and 10 MB limit, then sh3d_import.py's caps and
refusals) and answers candidates. It WRITES NOTHING and reads nothing but the
upload: the person picks what comes in (views/live_aboard_import.js), the
Furnish tab drops it into its draft, and only Save (house3d_edit) writes the
3D file.

- Furniture comes in as kind and size only: the words of its name (then of
  its catalogue id) mapped onto PadSpan's own builders (kind_of), anything
  unmatched a box of its size. Nothing is refused. Never a model, a texture,
  an icon or any other file from the .sh3d.
- Doors and windows come in as Live Aboard's own added openings ("door_" /
  "win_" + 8 hex digits, a stretch of wall in fabric metres, sill and head),
  here the stretch the file draws; the preview puts each on the nearest wall
  of the floor it goes to, by the 3D editor's own rules. A RoomPlan scan's
  doors, windows and plain openings come in the same way (preview_roomplan:
  an opening on the floor a doorway, "doorway_"), their sill and head
  measured from the scan's floor.
- Which floor each level of the file goes to is the person's choice in the
  preview, so every candidate's floor_id is None here.

The gate is house3d_edit's: refused while Live Aboard is off, and below Pro
(as if off); inside it, the light-placement gate (any user, no admin), as the
plan has it for making furniture. The room import keeps its own admin gate.
"""

from __future__ import annotations

import base64
import math
import re
import secrets
import unicodedata
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .house3d_store import DOOR_MIN_M, WINDOW_MIN_M, enabled
from .roomplan_import import RoomPlanParseError, parse_roomplan
from .sh3d_import import Sh3dParseError, parse_sh3d_furniture
from .licence import hass_addon_allowed
from .ws_common import _tier_at_least
from .const import DATA_SETTINGS, DEFAULT_FLOOR_ID, DOMAIN, refusal
from .ws_floorplan_import import MAX_SH3D_BYTES, ROOMPLAN_OFF_CODE
from .ws_house3d import OFF_CODE, OFF_MESSAGE, PRO_MESSAGE
from .quiet_errors import note as _quiet_error

BOX = "other"                  # the builders' own box, "Box" in the Build menu (contracts §3)
# Words → PadSpan kinds. A pair first (two words that mean something the
# words alone don't), then the LAST word that names a kind: in a name the
# thing itself comes last ("coffee table", "table lamp", "desk chair";
# "bedside table" is a pair). The name decides when it can, else the
# catalogue id, else a category. Accents are dropped and run-together words
# split ("doubleBed") before matching, so a few common words of other
# languages work too. The "box" words name things no builder draws, so that
# "chest freezer" is a box and not a chest.
KIND_PHRASES: tuple[tuple[str, str], ...] = (
    ("tv stand", "tv"), ("tv unit", "tv"), ("tv cabinet", "tv"), ("tv bench", "tv"), ("tv table", "tv"),
    ("media unit", "tv"), ("media console", "tv"),
    ("sofa bed", "sofa"), ("bunk bed", "bed"),
    ("bedside table", "nightstand"), ("bedside cabinet", "nightstand"), ("night table", "nightstand"),
    ("night stand", "nightstand"), ("foot stool", "ottoman"), ("chest of drawers", "dresser"),
    ("washing machine", "washer"), ("lave linge", "washer"), ("tumble dryer", "dryer"), ("seche linge", "dryer"),
    ("book case", "shelf"), ("book shelf", "shelf"),
    ("robot vacuum", "vacuum_dock"), ("robovac", "vacuum_dock"), ("charging station", "charger"),
)
KIND_WORDS: dict[str, tuple[str, ...]] = {
    "sofa": ("sofa", "couch", "settee", "loveseat", "sectional", "futon", "divan", "chesterfield", "canape", "divano"),
    "bed": ("bed", "bunk", "crib", "cot", "cradle", "bassinet", "mattress", "lit", "bett", "cama", "letto"),
    "table": ("table", "tisch", "mesa", "tavolo", "tafel"),
    "chair": ("chair", "stool", "armchair", "recliner", "chaise", "fauteuil", "stuhl", "sessel", "silla", "sedia",
              "stoel"),
    "desk": ("desk", "workstation", "schreibtisch", "escritorio", "scrivania"),
    "dresser": ("dresser", "cabinet", "chest", "sideboard", "cupboard", "drawer", "commode", "credenza", "buffet",
                "vanity", "kommode", "schrank"),
    "nightstand": ("nightstand", "nachttisch"),
    "bench": ("bench", "sitzbank", "banco", "panca"),
    "ottoman": ("ottoman", "pouf", "pouffe", "footstool", "hassock"),
    "tv": ("tv", "television", "telly", "televisor", "fernseher", "televiseur", "televisore"),
    "lamp": ("lamp", "light", "lantern", "chandelier", "pendant", "sconce", "spotlight", "luminaire", "lampe",
             "lampara", "lampada", "lustre"),
    "rug": ("rug", "carpet", "mat", "tapis", "teppich", "alfombra", "tappeto"),
    "shelf": ("shelf", "shelves", "shelving", "bookcase", "bookshelf", "bookshelves", "rack", "etagere", "regal",
              "estanteria", "scaffale"),
    "wardrobe": ("wardrobe", "closet", "armoire", "penderie", "kleiderschrank", "armario", "guardaroba"),
    "plant": ("plant", "tree", "flower", "cactus", "palm", "fern", "bush", "shrub", "bonsai", "plante", "pflanze",
              "planta", "pianta"),
    "washer": ("washer", "waschmaschine", "lavadora", "lavatrice"),
    "dryer": ("dryer", "drier", "trockner", "secadora", "asciugatrice"),
    "radiator": ("radiator", "heater", "radiateur", "heizkorper", "radiador", "termosifone"),
    "fan": ("fan", "ventilator", "ventilateur", "ventilador", "ventilatore"),
    "speaker": ("speaker", "loudspeaker", "subwoofer", "soundbar", "lautsprecher", "enceinte", "altavoz"),
    "vacuum_dock": ("vacuum", "roomba"),
    "mower_dock": ("mower", "lawnmower", "automower"),
    "car": ("car", "vehicle", "suv", "voiture", "coche"),
    "charger": ("charger", "wallbox", "chargepoint"),
    "stairs": ("stair", "staircase", "stairway", "stairwell", "escalier", "treppe", "treppen", "wendeltreppe",
               "escalera", "scala", "scalinata", "trap"),
    BOX: ("fridge", "refrigerator", "freezer", "oven", "stove", "cooker", "hob", "dishwasher", "microwave", "sink",
          "basin", "washbasin", "toilet", "bidet", "bathtub", "bath", "tub", "shower", "boiler", "piano"),
}
_WORD_KIND: dict[str, str] = {w: k for k, words in KIND_WORDS.items() for w in words}
# A door or a window: by its words, else by its shape (on the floor and at
# least this tall is a door).
DOOR_WORDS = frozenset(("door", "gate", "doorway", "porte", "tur", "puerta", "porta", "deur"))
WINDOW_WORDS = frozenset(("window", "skylight", "casement", "fenetre", "fenster", "ventana", "finestra", "raam"))
DOOR_TALL_M, ON_FLOOR_M = 1.8, 0.05
Z_MAX_M = 20.0                 # a piece's height in its room, as the 3D file keeps it


def words_of(text: Any) -> list[str]:
    """The lowercase words of a name or catalogue id: accents dropped, a
    run-together "doubleBed" or "TVStand" split, digits and marks gone."""
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return re.findall(r"[a-z]+", s.lower())


def _word_kind(w: str) -> str | None:
    for cand in (w, w[:-1] if w.endswith("s") else None, w[:-2] if w.endswith("es") else None):
        if cand and cand in _WORD_KIND:
            return _WORD_KIND[cand]
    return None


def kind_of(item: dict[str, Any]) -> tuple[str, str | None]:
    """A piece's PadSpan kind and the word (or pair) that decided it; a box
    and None when nothing matched. A light with no telling words is a lamp."""
    for text in (item.get("name"), item.get("catalog"), item.get("category")):
        words = words_of(text)
        if not words:
            continue
        joined = f" {' '.join(words)} "
        for phrase, kind in KIND_PHRASES:
            if f" {phrase} " in joined:
                return kind, phrase
        for w in reversed(words):
            kind = _word_kind(w)
            if kind:
                return kind, w
    if item.get("tag") == "light":
        return "lamp", "light"
    return BOX, None


# A staircase's shape and style, from its words (a first guess the editor shows):
# a quarter landing or a corner is an L, a half turn a U, a spiral or a round
# one goes round a well (three landings); open treads, treads fixed into a
# wall (cantilevered), or floating ones (on a spine, or hung).
STAIR_L = frozenset(("l", "quarter", "corner", "angle", "angled", "winder", "landing"))
STAIR_U = frozenset(("u", "half", "dogleg", "switchback", "return"))
STAIR_ROUND = frozenset(("spiral", "helical", "round", "circular", "wendeltreppe", "colimacon", "caracol"))
STAIR_OPEN = frozenset(("open", "ladder", "glass"))
STAIR_WALL = frozenset(("cantilever", "cantilevered", "wall"))
STAIR_FLOAT = frozenset(("floating", "suspended", "spine", "monostringer"))


def stair_params(item: dict[str, Any]) -> dict[str, str]:
    """{shape, turn, style} for a staircase, from its words and whether its
    model is mirrored; straight, closed and turning left when nothing says."""
    words: set[str] = set()
    for text in (item.get("name"), item.get("catalog"), item.get("category")):
        words.update(words_of(text))
    if words & STAIR_ROUND:
        shape = "l3"
    elif words & STAIR_U:
        shape = "u"
    elif "three" in words and words & {"landing", "landings"}:
        shape = "l3"
    elif "two" in words and words & {"landing", "landings"}:
        shape = "l2"
    elif words & STAIR_L:
        shape = "l"
    else:
        shape = "straight"
    style = ("floating" if words & STAIR_FLOAT or {"mono", "stringer"} <= words else "treads" if words & STAIR_WALL
             else "open" if words & STAIR_OPEN else "closed")
    return {"shape": shape, "turn": "right" if item.get("mirrored") else "left", "style": style}


def opening_kind(item: dict[str, Any]) -> tuple[str, str | None]:
    """"door" or "window", and the word that decided it (None: its shape)."""
    words = set()
    for text in (item.get("name"), item.get("catalog"), item.get("category")):
        words.update(words_of(text))
    door, window = words & DOOR_WORDS, words & WINDOW_WORDS
    if door and not window:
        return "door", sorted(door)[0]
    if window and not door:
        return "window", sorted(window)[0]
    on_floor = item.get("elevation_m", 0.0) <= ON_FLOOR_M and item.get("height_m", 0.0) >= DOOR_TALL_M
    return ("door" if on_floor else "window"), None


def _mm(v: float) -> float:
    """Metres to the millimetre, never -0.0."""
    return round(v, 3) + 0.0


def _new_id(prefix: str, used: set[str]) -> str:
    while True:
        oid = f"{prefix}_{secrets.token_hex(4)}"
        if oid not in used:
            used.add(oid)
            return oid


def preview(data: bytes) -> dict[str, Any]:
    """The candidates of one .sh3d: {levels, pieces, openings, report}.

    pieces:   {"fur_…": a piece as the 3D file keeps it (contracts §2), origin
              "import", its recipe the kind and the file's size only (params
              and colours empty: the preview fills in the builder's own)}
    openings: {"door_…" / "win_…": a door or window drawn in 3D, as the file
              places it: a_m / b_m its ends, a window's sill and head, a
              door's head (hinged left, swinging in, the editor's defaults)}
    report:   {"pieces": {id: {name, level_id, word, kind}},
               "openings": {id: {name, level_id, word, kind, width_m}},
               "skipped": [{name, why}], "warnings": [...]}
    Raises Sh3dParseError as the room import does."""
    parsed = parse_sh3d_furniture(data)
    used: set[str] = set()
    pieces: dict[str, Any] = {}
    openings: dict[str, Any] = {}
    rep_p: dict[str, Any] = {}
    rep_o: dict[str, Any] = {}
    skipped = list(parsed["skipped"])
    for it in parsed["pieces"]:
        kind, word = kind_of(it)
        if it.get("staircase") and kind != "stairs":
            kind, word = "stairs", "staircase"           # Sweet Home 3D's own mark, whatever its name
        pid = _new_id("fur", used)
        pieces[pid] = {
            "id": pid,
            "recipe": {"kind": kind, "params": stair_params(it) if kind == "stairs" else {}, "colors": [],
                       "width_m": it["width_m"], "depth_m": it["depth_m"], "height_m": it["height_m"]},
            "origin": "import", "label": it["name"], "library_id": None, "submission_id": None,
            "floor_id": None, "x_m": it["x_m"], "y_m": it["y_m"],
            "z_m": _mm(min(Z_MAX_M, max(0.0, it["elevation_m"]))), "rotation": it["angle_deg"],
            "entity_id": None, "entity_reg_id": None,
        }
        rep_p[pid] = {"name": it["name"] or it["catalog"], "level_id": it["level_id"], "word": word, "kind": kind}
    for it in parsed["openings"]:
        kind, word = opening_kind(it)
        least = DOOR_MIN_M if kind == "door" else WINDOW_MIN_M
        name = it["name"] or it["catalog"] or kind
        if it["width_m"] < least:
            skipped.append({"name": name, "why": f"narrower than a {kind} can be ({least:g} m)"})
            continue
        oid = _new_id("door" if kind == "door" else "win", used)
        turn = math.radians(it["angle_deg"])
        ux, uy, half = math.cos(turn), math.sin(turn), it["width_m"] / 2
        a = [_mm(it["x_m"] - ux * half), _mm(it["y_m"] - uy * half)]
        b = [_mm(it["x_m"] + ux * half), _mm(it["y_m"] + uy * half)]
        head = _mm(max(0.0, it["elevation_m"] + it["height_m"]))
        if kind == "window":
            openings[oid] = {"kind": "window", "floor_id": None, "a_m": a, "b_m": b,
                             "sill_m": _mm(max(0.0, it["elevation_m"])), "head_m": head}
        else:
            openings[oid] = {"kind": "door", "floor_id": None, "a_m": a, "b_m": b, "head_m": head,
                             "hinge": "left", "swing": "in"}
        rep_o[oid] = {"name": name, "level_id": it["level_id"], "word": word, "kind": kind,
                      "width_m": it["width_m"]}
    return {"levels": parsed["levels"], "pieces": pieces, "openings": openings,
            "report": {"pieces": rep_p, "openings": rep_o, "skipped": skipped, "warnings": parsed["warnings"]}}


# A RoomPlan scan's objects (its CapturedRoom "objects", by category) → kinds.
# Everything RoomPlan names that no builder draws is a box of its size.
ROOMPLAN_KINDS: dict[str, str] = {
    "bed": "bed", "sofa": "sofa", "chair": "chair", "table": "table", "television": "tv", "storage": "dresser",
    "washerDryer": "washer", "stairs": "stairs",
}


def roomplan_piece(o: dict[str, Any], pid: str) -> dict[str, Any] | None:
    """One object of a scan (roomplan_import's: category, center_m, size_m, height_m, angle_deg) as a piece, its floor
    not yet said; None when it has no size. The import's candidates and a scanned plan's furniture (scan_pieces) are
    both made here."""
    cat = str(o.get("category") or "unknown")
    kind = ROOMPLAN_KINDS.get(cat, BOX)
    w, d = (float(v) for v in o["size_m"])
    h, turn = float(o["height_m"]), float(o["angle_deg"])
    if min(w, d, h) <= 0:
        return None
    params: dict[str, Any] = {}
    if kind == "stairs":
        if w > d:                                    # the run along the long side
            w, d, turn = d, w, turn + 90.0
        params = {"shape": "straight", "turn": "left", "style": "closed"}
    name = cat[:1].upper() + re.sub("([a-z])([A-Z])", lambda m: m.group(1) + " " + m.group(2), cat[1:]).lower()
    return {
        "id": pid,
        "recipe": {"kind": kind, "params": params, "colors": [],
                   "width_m": _mm(w), "depth_m": _mm(d), "height_m": _mm(h)},
        "origin": "import", "label": name, "library_id": None, "submission_id": None,
        "floor_id": None, "x_m": _mm(float(o["center_m"][0])), "y_m": _mm(float(o["center_m"][1])),
        "z_m": 0.0, "rotation": round(turn % 360.0, 1) % 360.0,
        "entity_id": None, "entity_reg_id": None,
    }


SCAN_FURNITURE_MAX = 150     # pieces kept with one scanned plan

# A DXF scan's furniture (the owner's pick, 2026-12-20): a DXF says only where each piece stands and its footprint, no
# kind and no height, so both are GUESSED from the footprint (its short side s and long side l, metres) and the piece
# says so (height_guessed). The kinds are RoomPlan's own categories, so names, colours and Furnish treat them as a
# USDZ scan's. The heights are typical ones for each kind:
#   bed      0.55  a mattress top 0.45-0.60 m (Neufert, Architects' Data, beds)
#   sofa     0.85  seat 0.40-0.45 m, back 0.75-0.90 m (Neufert, seating)
#   chair    0.85  seat about 0.45 m (EN 1729-1 / ISO 5970 seat heights), back to 0.80-0.90 m
#   table    0.75  0.72-0.76 m (EN 527-1 work tables 0.74 m; Neufert, dining tables 0.72-0.76 m)
#   storage  0.80  a chest of drawers 0.75-0.90 m; 0.60 for a nightstand (0.55-0.65 m, a bedside table's height)
#   other    0.75  a plain box at table height
# By footprint and what is drawn inside it, first match (review 2026-12-20: a bare 0.9 x 1.8 m dining table had been
# called a sofa, a bare 1.0 x 2.0 m one a bed): a bed is 1.85-2.4 m long and 0.85-2.2 m wide (a single to a king), at
# most 2.3 times as long as wide, and shows it: a shape drawn on it (a pillow), a line across it near one end (a
# headboard or pillow line: plan_file_import._marks "across"), or 1.2 m wide or more (a double: no table is that
# wide); a sofa 1.4-3.6 m by 0.7-1.15 m, at least 1.8 times as long as deep, with a line along one long side (its
# back: "back"). A piece of a bed's or a sofa's size that shows neither is "furniture", a plain box: it may as well be
# a table. Then storage 0.25-0.7 m deep, at least 0.9 m long and 1.6 times its depth (a chest, a dresser, a bookcase);
# a chair 0.3-0.8 m a side and at most 0.5 m² (a dining or desk chair, an armchair's seat); a table at least 0.5 m a
# side and at most 2.6 m long. Anything else is "furniture". A piece no larger than a chair within 0.3 m of a bed is a
# nightstand (storage). Shapes drawn inside a larger piece (a bed's pillows, a chair's seat, the rings of a round
# table) are part of it, not pieces of their own. On the owner's first scan (OpenPlan3D's DXF of the spare bedroom: 14
# shapes) that gives a bed, a nightstand by it, a dresser, three tables and two chairs; the app itself had listed a
# bed, nightstands, a chair, storage, a table and three more.
# At most SCAN_GUESS_MAX shapes are looked at (the file's first), and each is compared only with those in the same
# metre cells (_Near): a file's furniture layer of thousands answers in well under a second.
SCAN_GUESS_HEIGHTS = {"bed": 0.55, "sofa": 0.85, "chair": 0.85, "table": 0.75, "storage": 0.8, "furniture": 0.75}
SCAN_NIGHTSTAND = (0.6, 0.3)   # a nightstand's height, and how near a bed it stands
SCAN_GUESS_MAX = 4 * SCAN_FURNITURE_MAX
SCAN_CELL_M, SCAN_CELLS_MAX = 1.0, 64  # the cells shapes are filed in; one spanning more is near every other


def _corners(o: dict[str, Any]) -> list[tuple[float, float]]:
    (cx, cy), (w, d) = o["center_m"], o["size_m"]
    a = math.radians(float(o.get("angle_deg") or 0.0))
    c, s = math.cos(a), math.sin(a)
    return [(cx + u * c - v * s, cy + u * s + v * c) for u, v in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def _in_box(pt: tuple[float, float], o: dict[str, Any], grow: float = 0.0) -> bool:
    a = math.radians(float(o.get("angle_deg") or 0.0))
    dx, dy = pt[0] - o["center_m"][0], pt[1] - o["center_m"][1]
    u, v = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
    return abs(u) <= o["size_m"][0] / 2 + grow and abs(v) <= o["size_m"][1] / 2 + grow


def _gap(a: dict[str, Any], b: dict[str, Any]) -> float:
    """How far apart two pieces' footprints are (0 where they touch or overlap)."""
    ca, cb = _corners(a), _corners(b)
    if any(_in_box(p, b) for p in ca) or any(_in_box(p, a) for p in cb):
        return 0.0
    def seg(p: tuple, q: tuple, r: tuple) -> float:
        t = max(0.0, min(1.0, ((p[0] - q[0]) * (r[0] - q[0]) + (p[1] - q[1]) * (r[1] - q[1])) / max(1e-12, math.dist(q, r) ** 2)))
        return math.dist(p, (q[0] + (r[0] - q[0]) * t, q[1] + (r[1] - q[1]) * t))
    return min(seg(p, q, r) for P, Q in ((ca, cb), (cb, ca)) for p in P for q, r in zip(Q, Q[1:] + Q[:1]))


class _Near:
    """Pieces filed by the metre cells their footprint's box (grown by `grow`) covers, to find those near a point or a
    piece without comparing every two; one too big to file cell by cell is near everything."""

    def __init__(self, objs: list[dict[str, Any]], grow: float = 0.0) -> None:
        self.cells: dict[tuple[int, int], list[int]] = {}
        self.big: list[int] = []
        for i, o in enumerate(objs):
            xs, ys = self._span(o, grow)
            if len(xs) * len(ys) > SCAN_CELLS_MAX:
                self.big.append(i)
                continue
            for cx in xs:
                for cy in ys:
                    self.cells.setdefault((cx, cy), []).append(i)

    @staticmethod
    def _span(o: dict[str, Any], grow: float) -> tuple[range, range]:
        xs, ys = zip(*_corners(o))
        cell = lambda v: math.floor(v / SCAN_CELL_M)  # noqa: E731
        return range(cell(min(xs) - grow), cell(max(xs) + grow) + 1), range(cell(min(ys) - grow), cell(max(ys) + grow) + 1)

    def at(self, pt: tuple[float, float]) -> list[int]:
        return self.cells.get((math.floor(pt[0] / SCAN_CELL_M), math.floor(pt[1] / SCAN_CELL_M)), []) + self.big

    def by(self, o: dict[str, Any]) -> set[int]:
        xs, ys = self._span(o, 0.0)
        if len(xs) * len(ys) > SCAN_CELLS_MAX:                  # a piece that big is near all of them
            return {i for v in self.cells.values() for i in v} | set(self.big)
        return {i for cx in xs for cy in ys for i in self.cells.get((cx, cy), [])} | set(self.big)


def guess_scan_furniture(objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A DXF scan's furniture (objects with no height: plan_file_import._piece) as objects with a GUESSED kind and
    height (see above), each marked height_guessed; a shape inside a larger one left out as part of it."""
    area = lambda o: float(o["size_m"][0]) * float(o["size_m"][1])  # noqa: E731
    objs = [o for o in objects[:SCAN_GUESS_MAX] if min(o["size_m"]) > 0]
    near = _Near(objs, 0.05)
    holds = [0] * len(objs)
    inside = set()
    for i, o in enumerate(objs):
        corners = _corners(o)
        for j in near.at(tuple(o["center_m"])):
            if j != i and area(objs[j]) > area(o) and all(_in_box(p, objs[j], 0.05) for p in corners):
                inside.add(i)
                holds[j] += 1
    out = []
    for i, o in enumerate(objs):
        if i in inside:
            continue
        s, l_ = sorted(float(v) for v in o["size_m"])
        marks = set(o.get("marks") or ())
        bed = 1.85 <= l_ <= 2.4 and 0.85 <= s <= 2.2 and l_ <= 2.3 * s
        sofa = 1.4 <= l_ <= 3.6 and 0.7 <= s <= 1.15 and l_ >= 1.8 * s
        if sofa and "back" in marks and not holds[i]:      # a back line and nothing on it: a sofa, though bed-sized
            cat = "sofa"                                   # (review 2026-12-20: a 2.0 x 0.9 m sofa with arms read as a bed)
        elif bed and (holds[i] or "across" in marks or s >= 1.2):
            cat = "bed"
        elif bed or sofa:                                   # a bed's or a sofa's size, and nothing to show which
            cat = "furniture"
        elif 0.25 <= s <= 0.7 and l_ >= 0.9 and l_ >= 1.6 * s:
            cat = "storage"
        elif s >= 0.3 and l_ <= 0.8 and s * l_ <= 0.5:
            cat = "chair"
        elif s >= 0.5 and l_ <= 2.6:
            cat = "table"
        else:
            cat = "furniture"
        out.append({k: v for k, v in o.items() if k != "marks"} | {"category": cat, "height_m": SCAN_GUESS_HEIGHTS[cat], "height_guessed": True})
    beds = [o for o in out if o["category"] == "bed"]
    by_bed = _Near(beds, SCAN_NIGHTSTAND[1])
    for o in out:
        if o["category"] == "chair" and any(_gap(o, beds[j]) <= SCAN_NIGHTSTAND[1] for j in by_bed.by(o)):
            o.update(category="storage", height_m=SCAN_NIGHTSTAND[0])
    return out


def scan_furniture(frame: dict[str, Any]) -> list[dict[str, Any]]:
    """A scanned plan's furniture as it is kept on the plan's record (ws_maps.ws_maps_scan_create): each piece's recipe
    and name, where it stands as fractions of the plan picture, and its turn on the picture. Stairs are left out: a
    scan's guess at a flight is for Furnish to place, not a guide to draw."""
    out = []
    across, down = float(frame["across_m"]), float(frame["down_m"])
    objects = frame.get("objects") or []
    # A DXF scan's pieces (no kind and no height: plan_file_import._piece): both guessed (guess_scan_furniture), each
    # piece saying so. A RoomPlan scan's, measured, as before.
    drawn = [o for o in objects if o.get("category") is None and o.get("height_m") is None and o.get("center_m") and o.get("size_m")]
    for o in [o for o in objects if o.get("height_m")] + guess_scan_furniture(drawn):
        piece = roomplan_piece(o, "x")
        if piece is None or piece["recipe"]["kind"] == "stairs":
            continue
        out.append({"recipe": piece["recipe"], "label": piece["label"], "at": [round(piece["x_m"] / across, 4), round(piece["y_m"] / down, 4)],
                    "rotation": piece["rotation"], **({"height_guessed": True} if o.get("height_guessed") else {})})
    return out[:SCAN_FURNITURE_MAX]


# The usage report's word for a guessed box by its kind (telemetry.SCAN_GUESS_KINDS): storage is drawn as a dresser, and a
# plain box (a bed's or a sofa's size showing neither, or no kind's) is "other".
SCAN_GUESS_WORDS = {"bed": "bed", "table": "table", "chair": "chair", "dresser": "storage", "sofa": "sofa"}


def scan_guess_counts(furniture: list[dict[str, Any]]) -> dict[str, int]:
    """Pure. A scan's furniture (scan_furniture's) as the usage report counts its guessed boxes: {kind word: how many};
    {} where nothing was guessed (a RoomPlan scan's pieces are measured)."""
    out: dict[str, int] = {}
    for f in furniture or []:
        if isinstance(f, dict) and f.get("height_guessed"):
            w = SCAN_GUESS_WORDS.get(str((f.get("recipe") or {}).get("kind")), "other")
            out[w] = out.get(w, 0) + 1
    return out


# A box Furnish's "Place the scan's guess" put in the 3D house keeps its guess in the file (views/live_aboard_furnish.js
# placeGuess): scan_guess {kind, width_m, depth_m, height_m}, as placed. It is still the guess while its kind and size
# are (moved, turned or recoloured, it is); under a size slider's step (1 cm) is rounding, not a change. The Save that
# first finds it changed marks its guess so (changed: true; scan_guess_saved): from then on it is the owner's own, set
# back to the guess or not.
SCAN_GUESS_SIZE_TOL_M = 0.005


def _as_guessed(piece: dict[str, Any]) -> bool:
    guess, r = piece.get("scan_guess"), piece.get("recipe")
    if not isinstance(guess, dict) or not isinstance(r, dict) or guess.get("changed") is True:
        return False
    try:
        return r.get("kind") == guess.get("kind") and all(
            abs(float(r[k]) - float(guess[k])) < SCAN_GUESS_SIZE_TOL_M for k in ("width_m", "depth_m", "height_m"))
    except (KeyError, TypeError, ValueError, OverflowError):   # a size that is no number (an int too big for a float)
        return False


def scan_guess_saved(stored: dict[str, Any], pieces: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Pure. What a Save (house3d_edit's pieces: {id: piece as it is written, or None to remove}) does to boxes placed
    from a scan's guess: the usage report's words (telemetry.SCAN_GUESS_LATER), and the ids of the boxes whose guess
    the Save marks changed. placed for each saved for the first time; changed for each that was still the guess and no
    longer is (in kind or size); removed for each removed while still the guess. A box counted changed is marked, and a
    box marked stays so whatever a later Save sends (a draft from before the mark), so each box counts changed or
    removed at most once, never both: set back to the guess and changed again, it counts nothing more. `stored`: the
    file's pieces before the Save. "Remove all furniture" (house3d_clear) is no judgement of a guess and is not
    counted."""
    words: list[str] = []
    marked: list[str] = []
    for pid, new in (pieces or {}).items():
        was = stored.get(pid) if isinstance(stored.get(pid), dict) else {}
        old = was.get("scan_guess") if isinstance(was.get("scan_guess"), dict) else None
        held = _as_guessed(was)
        if new is None:
            if held:
                words.append("removed")
            continue
        if not isinstance(new, dict) or not isinstance(new.get("scan_guess"), dict):
            continue
        if old is None:
            words.append("placed")
            held = True
        if held and not _as_guessed(new):
            words.append("changed")
            marked.append(pid)
        elif old is not None and old.get("changed") is True:
            marked.append(pid)                     # kept, whatever this Save sent
    return words, marked


def scan_pieces_of(places: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure. The furniture of the house's room scans (scan_history.places_now: every place's scans fused into one model,
    in the house's metres where the place stands NOW: move a plan and they move with it), as pieces: each fused piece
    ONCE, so two files of one capture, or two captures of one room, never draw a box twice (2026-12-27, the owner: "a
    double scan is smart enough to choose the best info from both scans"). Its id is stable for its place and detail
    (scan_<place>_<detail>: Furnish's own pieces never refer to it, a guess placed takes ids of its own). Each says what
    the scans say of it (scan_seen {captures, unsure?, outside?, beyond?, not_lined_up?}: seen by one capture only with
    low confidence, standing outside every drawn room, seen through an opening beyond the room the scans measured, or
    from a scan that won't line up with its place or the plan, unsure too, scan_history._place_now), which the views
    draw lighter (live_aboard_furnish.js createPieceLayer,
    atlas_aboard.js underlayOf), and height_guessed where its kind and height were only guessed (a DXF's, with no
    capture that measured it). Stairs are left out: a scan's flight is for the stairs card to keep, not a guide."""
    out: dict[str, Any] = {}
    for p in places or []:
        fid = str(p.get("floor_id") or DEFAULT_FLOOR_ID)
        for o in p.get("objects") or []:
            h = o.get("h")
            if not isinstance(h, (int, float)) or h <= 0 or not o.get("size_m") or not o.get("at"):
                continue
            pid = re.sub(r"[^A-Za-z0-9_]", "_", f"scan_{o['id']}")
            piece = roomplan_piece({"category": o.get("c") or "unknown", "center_m": o["at"], "size_m": o["size_m"], "height_m": h,
                                    "angle_deg": float(o.get("turn_deg") or 0.0)}, pid)
            if piece is None or piece["recipe"]["kind"] == "stairs":
                continue
            seen = {"captures": int(o.get("captures") or 1), **({"unsure": True} if o.get("unsure") else {}),
                    **({"outside": True} if o.get("outside") else {}), **({"beyond": True} if o.get("beyond") else {}),
                    **({"not_lined_up": True} if o.get("not_lined_up") else {})}
            out[pid] = {**piece, "origin": "scan", "floor_id": fid, "scan_seen": seen, **({"height_guessed": True} if o.get("guessed") else {})}
    return out


async def scan_pieces(hass: HomeAssistant) -> dict[str, Any]:
    """The furniture of the house's room scans as pieces (scan_pieces_of), read only, never part of the 3D file: the ⋯
    list's "Furniture from scans" draws them, off unless a screen ticks it (views/live_aboard_show.js), and Furnish's
    "Place the scan's guess" and "Size to the scan" read them. Worked out off the event loop (scan_history.places_now)."""
    from .scan_history import places_now  # noqa: PLC0415
    return scan_pieces_of(await places_now(hass))


# A scan's doors are doors and its windows windows. A plain opening (no door in it) is a doorway when its foot is on
# the floor, and a window when it is higher (a pass-through: a hole with a sill, and a window is the one thing with a
# sill the 3D file keeps). A scan is a few centimetres out, so "on the floor" is within this.
SCAN_ON_FLOOR_M = 0.15
SCAN_NAMES = {"door": "Door", "window": "Window", "opening": "Wall opening"}


def roomplan_opening(o: dict[str, Any]) -> tuple[str, str, dict[str, Any]] | str:
    """One door, window or opening of a scan (roomplan_import's: kind, a_m, b_m, width_m, sill_m, head_m) as Live
    Aboard's own added opening, its floor not yet said: (kind, name, record), or why it can't be one. Where it sits
    along its wall is its two ends, as the scan places them; the preview puts it on the nearest wall of the house."""
    sill, head, width = o.get("sill_m"), o.get("head_m"), float(o.get("width_m") or 0.0)
    if o.get("kind") == "opening":
        on_floor = sill is not None and sill <= SCAN_ON_FLOOR_M
        kind, name = ("doorway", "Doorway") if on_floor else ("window", SCAN_NAMES["opening"])
    elif o.get("kind") == "door":
        kind, name = "door", SCAN_NAMES["door"]
    else:
        kind, name = "window", SCAN_NAMES["window"]
    if sill is None or head is None:
        return "the scan shows no floor to measure its height from"
    least = WINDOW_MIN_M if kind == "window" else DOOR_MIN_M
    if width < least:
        return f"narrower than a {kind} can be ({least:g} m)"
    rec: dict[str, Any] = {"kind": kind, "floor_id": None, "a_m": list(o["a_m"]), "b_m": list(o["b_m"])}
    if kind == "window":
        rec.update(sill_m=_mm(sill), head_m=_mm(head))
    elif kind == "doorway":
        rec.update(head_m=_mm(head))
    else:
        rec.update(head_m=_mm(head), hinge="left", swing="in")
    return kind, name, rec


def preview_roomplan(data: bytes) -> dict[str, Any]:
    """A RoomPlan scan's (JSON or USDZ) furniture, doors, windows and
    openings as candidates, in preview()'s shape (one level). A scan's stairs
    come in as stairs, their run along the longer side: a first guess at
    which end is the bottom, for Turn to fix. Its doors, windows and
    openings come in as roomplan_opening makes them, heights measured from
    the scan's floor. Raises RoomPlanParseError as the room import does.
    A scan of several storeys (roomplan_import._storeys) tags each object and
    opening with its own storey's level: each candidate says that one, so it
    goes to the floor picked for its storey (one storey: the scan's level)."""
    parsed = parse_roomplan(data)
    level = parsed["levels"][0]["id"] if parsed.get("levels") else None
    used: set[str] = set()
    pieces: dict[str, Any] = {}
    openings: dict[str, Any] = {}
    rep_p: dict[str, Any] = {}
    rep_o: dict[str, Any] = {}
    skipped: list[dict[str, str]] = []
    for o in parsed.get("objects") or []:
        cat = str(o.get("category") or "unknown")
        pid = _new_id("fur", used)
        piece = roomplan_piece(o, pid)
        if piece is None:
            used.discard(pid)
            skipped.append({"name": cat, "why": "it has no size"})
            continue
        pieces[pid] = piece
        rep_p[pid] = {"name": piece["label"], "level_id": o.get("level_id") or level, "word": cat, "kind": piece["recipe"]["kind"]}
    for o in parsed.get("openings") or []:
        got = roomplan_opening(o)
        if isinstance(got, str):
            skipped.append({"name": SCAN_NAMES.get(str(o.get("kind")), "Window"), "why": got})
            continue
        kind, name, rec = got
        oid = _new_id({"door": "door", "window": "win"}.get(kind, kind), used)
        openings[oid] = rec
        rep_o[oid] = {"name": name, "level_id": o.get("level_id") or level, "word": o.get("kind"), "kind": kind, "width_m": _mm(float(o["width_m"]))}
    return {"levels": parsed.get("levels") or [], "pieces": pieces, "openings": openings,
            "report": {"pieces": rep_p, "openings": rep_o, "skipped": skipped, "warnings": list(parsed.get("warnings") or [])}}


@websocket_api.websocket_command({
    "type": "padspan_ha/house3d_import_preview",
    "sh3d_base64": str,
    # roomplan: a RoomPlan scan (JSON or USDZ) instead (needs RoomPlan import on).
    vol.Optional("format", default="sh3d"): vol.In(["sh3d", "roomplan"]),
})
@websocket_api.async_response
async def ws_house3d_import_preview(hass: HomeAssistant, connection, msg) -> None:
    """A .sh3d's doors, windows and furniture (or a RoomPlan scan's
    doors, windows, openings, furniture and stairs) as candidates. Writes
    nothing. A .sh3d is the 3D house's own (PadSpan Pro); a RoomPlan scan is
    Advanced map creation's (PadSpan Pro or the maps add-on)."""
    if not enabled(hass):
        connection.send_error(msg["id"], OFF_CODE, OFF_MESSAGE)
        return
    if not (hass_addon_allowed(hass, "maps") if msg.get("format") == "roomplan" else _tier_at_least(hass, "pro")):
        connection.send_error(msg["id"], OFF_CODE, PRO_MESSAGE)
        return
    b64 = msg.get("sh3d_base64") or ""
    if len(b64) > (MAX_SH3D_BYTES * 4) // 3 + 4:
        connection.send_error(msg["id"], "upload_too_large",
                              **refusal("File exceeds the {mb} MB limit", mb=MAX_SH3D_BYTES // (1024 * 1024)))
        return
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        _quiet_error("ws_house3d_import:preview_base64")
        connection.send_error(msg["id"], "bad_base64", "Could not decode the uploaded file")
        return
    roomplan = msg.get("format") == "roomplan"
    if roomplan:
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if not (st and st.data.get("roomplan_import_enabled") is True):
            connection.send_error(msg["id"], ROOMPLAN_OFF_CODE, "RoomPlan import is off (Settings -> Features)")
            return
    try:
        result = await hass.async_add_executor_job(preview_roomplan if roomplan else preview, raw)
    except (Sh3dParseError, RoomPlanParseError) as exc:
        connection.send_error(msg["id"], "parse_failed", str(exc))
        return
    connection.send_result(msg["id"], result)


WS_COMMANDS = (ws_house3d_import_preview,)
