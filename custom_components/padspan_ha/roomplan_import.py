# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
Apple RoomPlan JSON floorplan import — gap #7 tier 2, best-in-class roadmap:
"Floorplan import: Sweet Home 3D first, then RoomPlan JSON, then image
room-detection."

Parses a RoomPlan CapturedRoom or CapturedStructure, as written by Swift's
JSONEncoder, into the SAME candidate contract parse_sh3d returns
(sh3d_import.py): {"levels", "rooms", "warnings"}. Nothing is written to the
fabric here; maps.js's Rooms tab previews the candidate and the user commits
it exactly as it does an .sh3d import. JSON only: a USDZ export is a 3D
model, not a plan, and is refused with a clear message.

The structure below comes from Apple's documentation and public exports, not
a guess:

  - CapturedRoom / CapturedStructure are Codable; their encoded keys are the
    property names: walls, doors, windows, openings, floors, objects,
    sections, and (CapturedStructure) rooms: [CapturedRoom].
    https://developer.apple.com/documentation/roomplan/capturedroom
    https://developer.apple.com/documentation/roomplan/capturedstructure
  - A Surface/Object encodes "identifier", "category" (an enum, encoded as
    {"wall": {}} or {"door": {"isOpen": true}}), "confidence" ({"high": {}}),
    "dimensions" [x, y, z] in metres and "transform", a 4x4 matrix as a FLAT
    16-number array, column-major (columns.3 is the position). A JSONEncoder
    export of a wall, quoted in https://qiita.com/kitanote/items/efcc3f03cf1a84703e6c
  - The first column of a surface's transform is its "right" vector, the
    second "up"; a surface's corners follow from transform + dimensions
    (Apple engineers, WWDC22 RoomPlan Q&A,
    https://developer.apple.com/forums/thread/713409).
  - iOS 17 added floors with "polygonCorners" ([simd_float3], in the
    surface's local frame), "parentIdentifier" and "story", and sections:
    {label, center [x, y, z], story}.
    https://developer.apple.com/documentation/roomplan/capturedroom/section
    https://developer.apple.com/videos/play/wwdc2023/10192/
  - World frame is ARKit's: Y up, metres. The plan uses world X and Z.
  - The frame, for a phone's own poses laid on the plan (lidar_walk.py, 2026-12-23): every transform in the file is
    in the world frame of the AR session that made it (ARWorldTrackingConfiguration's .gravity: +Y up, the origin and
    the X/Z directions where that session started), the same frame ARKit's camera poses are given in. RoomPlan's
    multi-room capture rests on that: rooms scanned in one session (RoomCaptureView(frame:arSession:), each stopped
    with stop(pauseARSession: false)) share it, and StructureBuilder merges them as they are. An iOS 17 export also
    holds `referenceOriginTransform`, not public API: in each of the six exports read here a turn about +Y alone (a
    gravity-aligned frame) within half a metre of the session's origin, by 83 to 96 degrees in five and 16 in one,
    which reads as where RoomPlan's capture of that room began, not a frame its surfaces are written in. It is kept
    (reference_origins), never applied: nothing here needs it, and a phone held to a wall corner tells for sure (the
    iPhone app's docs/walk-design.md, section 6).
  - Each room and surface says its storey ("story"); a scan of several
    storeys reads each as a level of its own (_storeys, 2026-12-21).

No real RoomPlan export was available during development; the tests use a
hand-made fixture in this structure. Treat the first real import as the true
validation, as with the .sh3d importer.
"""

import io
import json
import math
import re
import zipfile
import zlib
from typing import Any

from .const import DEFAULT_FLOOR_ID
from .quiet_errors import note as _quiet_error

# The plan's single level: RoomPlan's world origin is wherever the phone
# started, so there is no meaningful elevation. A scan of one storey lands on
# this one level; one of several has a level per storey (_storeys).
LEVEL_ID = "roomplan"
LEVEL_NAME = "RoomPlan scan"

_JOIN_M = 0.5   # wall ends further apart than this don't join into an outline


class RoomPlanParseError(Exception):
    """A file could not be read as a RoomPlan JSON export. Raised rather
    than returning a partial or guessed result. `code`: "unreadable" (not a
    zip or JSON that opens) or "not_scan" (it opened, and holds no room scan)."""

    def __init__(self, message: str, code: str = "unreadable") -> None:
        super().__init__(message)
        self.code = code


def _enum_name(value: Any) -> str | None:
    """A Swift enum as JSONEncoder writes it: "kitchen" or {"door": {...}}."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and len(value) == 1:
        return next(iter(value))
    return None


# RoomPlan's own word for how sure it is of each wall, door, window, opening, object and floor (CapturedRoom.Confidence:
# high, medium, low; encoded as {"high": {}}). Kept with each detail (2026-12-27, the owner: "a double scan is smart
# enough to choose the best info from both scans"): scan_history weighs what two scans say of one detail by it. Any
# other value, or none (a USDZ, whose layers don't carry it; a DXF), is no confidence said.
CONFIDENCES = ("high", "medium", "low")


def confidence(surface: Any) -> str | None:
    """A surface's or object's confidence (CONFIDENCES), or None where the file says none."""
    v = _enum_name(surface.get("confidence")) if isinstance(surface, dict) else None
    return v if v in CONFIDENCES else None


def _vec3(value: Any) -> tuple[float, float, float] | None:
    if not isinstance(value, list) or len(value) < 3:
        return None
    try:
        x, y, z = (float(v) for v in value[:3])
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, z)):
        return None
    return x, y, z


def _matrix(value: Any) -> list[float] | None:
    """The flat column-major 16 numbers of a simd_float4x4."""
    if not isinstance(value, list) or len(value) != 16:
        return None
    try:
        m = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    return m if all(math.isfinite(v) for v in m) else None


def _apply(m: list[float], p: tuple[float, float, float]) -> list[float]:
    """Local point → plan [x_m, y_m] (world X, world Z)."""
    x = m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12]
    z = m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14]
    return [round(x, 3), round(z, 3)]


def _clean_ring(points: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for p in points:
        if not out or p != out[-1]:
            out.append(p)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def _floor_polygon(floor: dict) -> list[list[float]] | None:
    """A floor surface's outline: its polygonCorners (iOS 17), else the
    rectangle its dimensions span (iOS 16)."""
    m = _matrix(floor.get("transform"))
    if m is None:
        return None
    corners = [c for c in (_vec3(v) for v in (floor.get("polygonCorners") or [])) if c]
    if len(corners) < 3:
        dims = _vec3(floor.get("dimensions"))
        if not dims or dims[0] <= 0 or dims[1] <= 0:
            return None
        hw, hd = dims[0] / 2, dims[1] / 2
        corners = [(-hw, -hd, 0.0), (hw, -hd, 0.0), (hw, hd, 0.0), (-hw, hd, 0.0)]
    ring = _clean_ring([_apply(m, c) for c in corners])
    return ring if len(ring) >= 3 else None


def _segment(surface: dict) -> tuple[list[float], list[float]] | None:
    """A wall/door/window/opening as its plan line: centre ± right * width/2."""
    m = _matrix(surface.get("transform"))
    dims = _vec3(surface.get("dimensions"))
    if m is None or not dims or dims[0] <= 0:
        return None
    hw = dims[0] / 2
    return _apply(m, (-hw, 0.0, 0.0)), _apply(m, (hw, 0.0, 0.0))


# ── A curved wall (2026-12-21, research "House mapping hard cases", build 8) ────────────────────────────────────────
# Since iOS 16 a RoomPlan wall may carry a curve: {radius, startAngle, endAngle}, the angles Swift Measurement<UnitAngle>
# values ({"value", "unit": {"symbol", "converter": {"coefficient", "constant"}}}, the converter's base the degree); a
# straight wall's is null. Read as the apps that draw them do: the arc round the wall's own origin, in its local x-z
# plane, from the start angle to the end one. No real export with a curve was at hand, so the arc is trusted only where
# both its ends meet another wall's end (CURVE_JOIN_M), on either side of the plane; otherwise the wall stays its chord,
# as every curve was before. A trusted arc is drawn as short straight pieces (the research: never as one chord), and the
# curve is kept with the scan's heights (scan3d). Nothing is squared: a wall keeps the angle the scan gave it.
CURVE_JOIN_M = 0.35
CURVE_PIECE_M = 0.3
CURVE_PIECES_MAX = 24


def _angle(v: Any) -> float | None:
    """One of a curve's angles in radians: a Measurement<UnitAngle> as JSONEncoder writes it, or a bare number (radians)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if not isinstance(v, dict) or isinstance(v.get("value"), bool) or not isinstance(v.get("value"), (int, float)) or not math.isfinite(v["value"]):
        return None
    val = float(v["value"])
    unit = v.get("unit") if isinstance(v.get("unit"), dict) else {}
    sym = str(unit.get("symbol") or "").strip().lower()
    if sym in ("rad", "radian", "radians"):
        return val
    if sym in ("°", "deg", "degree", "degrees"):
        return math.radians(val)
    conv = unit.get("converter") if isinstance(unit.get("converter"), dict) else {}
    coef, const = conv.get("coefficient"), conv.get("constant", 0.0)
    if all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (coef, const)):
        return math.radians(val * coef + const)
    return val


def _curve_of(surface: dict) -> tuple[float, float, float] | None:
    """A wall's curve as (radius, start, end) in metres and radians, or None for a straight one."""
    c = surface.get("curve")
    if not isinstance(c, dict):
        return None
    r, a0, a1 = c.get("radius"), _angle(c.get("startAngle")), _angle(c.get("endAngle"))
    if isinstance(r, bool) or not isinstance(r, (int, float)) or not math.isfinite(r) or not 0.05 <= r <= 100 or a0 is None or a1 is None:
        return None
    return (float(r), a0, a1) if 1e-3 <= abs(a1 - a0) <= 2 * math.pi else None


def _arc_points(surface: dict, curve: tuple[float, float, float], side: int) -> list[list[float]] | None:
    m = _matrix(surface.get("transform"))
    if m is None:
        return None
    r, a0, a1 = curve
    n = max(2, min(CURVE_PIECES_MAX, math.ceil(abs(a1 - a0) * r / CURVE_PIECE_M)))
    return [_apply(m, (r * math.cos(a0 + (a1 - a0) * i / n), 0.0, side * r * math.sin(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def _curve_arcs(walls: list[dict]) -> dict[int, tuple[list[list[float]] | None, tuple[float, float, float]]]:
    """Each curved wall's arc (plan points, or None where it can't be trusted: its chord is drawn) and its curve, by
    id() of the wall. {} for walls with no curve, which is every wall but a curved one."""
    curved = [(w, cv) for w in walls for cv in [_curve_of(w)] if cv]
    if not curved:
        return {}
    ends = [e for w in walls if _curve_of(w) is None for seg in [_segment(w)] if seg for e in seg]
    out: dict[int, tuple[list[list[float]] | None, tuple[float, float, float]]] = {}
    for w, cv in curved:
        got = None
        for side in (1, -1):
            pts = _arc_points(w, cv, side)
            if pts and all(any(math.dist(p, e) <= CURVE_JOIN_M for e in ends) for p in (pts[0], pts[-1])):
                got = pts
                break
        out[id(w)] = (got, cv)
    return out


def _wall_lines(walls: list[dict]) -> list[tuple[list[float], list[float]]]:
    """Walls as plan lines: each its chord (_segment), a curved one whose arc is trusted as its arc's pieces."""
    arcs = _curve_arcs(walls)
    out: list[tuple[list[float], list[float]]] = []
    for w in walls:
        arc = arcs.get(id(w), (None, None))[0]
        if arc:
            out += list(zip(arc, arc[1:]))
        else:
            seg = _segment(w)
            if seg:
                out.append(seg)
    return out


def _chain(segs: list, join_m: float = _JOIN_M) -> list[tuple] | None:
    """Wall segments in the order they run round a room, end to nearest end, each turned to run the same way; None
    with fewer than three or an end further than join_m from the next."""
    if len(segs) < 3:
        return None
    out = [tuple(segs[0])]
    left = [tuple(s) for s in segs[1:]]
    while left:
        tail = out[-1][1]
        best_i, best_d, best_flip = 0, math.inf, False
        for i, (a, b) in enumerate(left):
            for flip, end in ((False, a), (True, b)):
                d = math.dist(tail, end)
                if d < best_d:
                    best_i, best_d, best_flip = i, d, flip
        if best_d > join_m:
            return None
        a, b = left.pop(best_i)
        out.append((b, a) if best_flip else (a, b))
    return out


def _outline_from_walls(walls: list[dict]) -> list[list[float]] | None:
    """Chain wall segments end to nearest end into one outline (a curved wall as its arc's pieces, _wall_lines)."""
    chain = _chain(_wall_lines(walls))
    if chain is None:
        return None
    ring = _clean_ring([chain[0][0]] + [b for _a, b in chain])
    return ring if len(ring) >= 3 else None


def _inside(pt: list[float], poly: list[list[float]]) -> bool:
    x, y = pt
    hit = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def _label_words(label: str) -> str:
    """"livingRoom" → "Living room"."""
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", label).lower()
    return words[:1].upper() + words[1:]


def _section_points(sections: Any) -> list[tuple[list[float], str]]:
    out = []
    for s in sections or []:
        if not isinstance(s, dict):
            continue
        label = _enum_name(s.get("label"))
        c = _vec3(s.get("center"))
        if label and label != "unidentified" and c:
            out.append(([c[0], c[2]], _label_words(label)))
    return out


def _name_for(poly: list[list[float]], own: list, shared: list) -> str | None:
    """The section labels whose centres fall in this outline; a lone room's
    own labels if none do (a centre can sit just outside an inferred shape)."""
    names: list[str] = []
    for pt, label in own + shared:
        if _inside(pt, poly) and label not in names:
            names.append(label)
    if not names:
        for _pt, label in own:
            if label not in names:
                names.append(label)
    return " / ".join(names) or None


def _list(d: dict, key: str) -> list[dict]:
    v = d.get(key)
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _boxed(floor: dict) -> bool:
    """A floor whose outline is only the rectangle its dimensions span (_floor_polygon's fallback: an iOS 16 export, or a
    USDZ floor whose mesh didn't close into one ring), not its own shape."""
    return len([c for c in (_vec3(v) for v in (floor.get("polygonCorners") or [])) if c]) < 3


def _rooms_of(room: dict, label: str, shared_sections: list, warnings: list, level_id: str = LEVEL_ID) -> list[dict]:
    """One CapturedRoom → candidate room polygon(s); `boxed` on one whose floor is only its rectangle (_boxed)."""
    own = _section_points(room.get("sections"))
    polys = [(p, _boxed(f)) for f in _list(room, "floors") for p in [_floor_polygon(f)] if p]
    if not polys:
        outline = _outline_from_walls(_list(room, "walls"))
        if outline is None:
            warnings.append(f"Skipped {label}: no floor outline and its walls don't close into one")
            return []
        warnings.append(f"{label}: no floor outline in the scan — shape inferred from its walls")
        polys = [(outline, False)]
    return [{"name": _name_for(p, own, shared_sections), "level_id": level_id, "points_m": p, **({"boxed": True} if boxed else {})}
            for p, boxed in polys]


def _foot_top(surface: dict) -> tuple[float, float] | None:
    """A wall's, door's, window's or opening's lowest and highest point (world Y, metres): its centre (the transform's
    position) less and plus half its height along its up vector (and half its width along its right one, should it
    lean)."""
    m = _matrix(surface.get("transform"))
    dims = _vec3(surface.get("dimensions"))
    if m is None or not dims or dims[1] <= 0:
        return None
    reach = abs(m[1]) * dims[0] / 2 + abs(m[5]) * dims[1] / 2
    return m[13] - reach, m[13] + reach


def _floor_y(cap: dict) -> float | None:
    """Where a scanned room's floor is (world Y): the middle one of its walls' feet (each wall stands on the floor; the
    middle one, so one measured short doesn't move it), else its floor surfaces' height; None with neither. A scan's
    zero is the phone's height where the scan began, never the floor."""
    ys = sorted(ft[0] for w in _list(cap, "walls") for ft in [_foot_top(w)] if ft)
    if not ys:
        ys = sorted(m[13] for f in _list(cap, "floors") for m in [_matrix(f.get("transform"))] if m)
    return ys[len(ys) // 2] if ys else None


def _extras(captures: list[dict]) -> dict[str, list]:
    """Walls, doors/windows/openings and objects, for anything that wants
    more than the room outlines (the room candidate itself uses none). Each
    door, window and opening keeps its width and its foot and head above its
    own room's floor (sill_m, head_m; None when the scan shows no floor)."""
    walls, openings, objects = [], [], []
    floors = [_floor_y(cap) for cap in captures]
    known = sorted(y for y in floors if y is not None)
    for cap, floor in zip(captures, floors):
        if floor is None and known:
            floor = known[len(known) // 2]                  # a room with no walls or floor of its own: the scan's
        for a, b in _wall_lines(_list(cap, "walls")):       # a curved wall as its arc's pieces (_curve_arcs)
            walls.append({"a_m": a, "b_m": b})
        for key, kind in (("doors", "door"), ("windows", "window"), ("openings", "opening")):
            for s in _list(cap, key):
                seg = _segment(s)
                if not seg:
                    continue
                cat = s.get("category")
                is_open = None
                if isinstance(cat, dict) and isinstance(cat.get("door"), dict):
                    is_open = cat["door"].get("isOpen")
                ft = _foot_top(s)
                high = ft is not None and floor is not None
                openings.append({"kind": kind, "a_m": seg[0], "b_m": seg[1],
                                 "is_open": is_open if isinstance(is_open, bool) else None,
                                 "width_m": round(_vec3(s.get("dimensions"))[0], 3),     # _segment checked it
                                 "sill_m": round(max(0.0, ft[0] - floor), 3) + 0.0 if high else None,
                                 "head_m": round(max(0.0, ft[1] - floor), 3) + 0.0 if high else None,
                                 **({"confidence": confidence(s)} if confidence(s) else {})})
        for o in _list(cap, "objects"):
            m = _matrix(o.get("transform"))
            dims = _vec3(o.get("dimensions"))
            if m is None or not dims:
                continue
            objects.append({
                "category": _enum_name(o.get("category")) or "unknown",
                "center_m": [round(m[12], 3), round(m[14], 3)],
                "size_m": [round(dims[0], 3), round(dims[2], 3)],
                "height_m": round(dims[1], 3),
                "angle_deg": round(math.degrees(math.atan2(m[2], m[0])), 1),
            })
    return {"walls": walls, "openings": openings, "objects": objects}


_MAX_DEPTH = 200   # a RoomPlan export is a few levels deep
# A string (to its closing quote, or to the end if it has none) or one
# bracket, in one left-to-right pass: an unclosed quote is read to the end
# once, not again from every quote after it (that was quadratic).
_TOKENS = re.compile(r'"(?:[^"\\]|\\.)*(?:"|\\?\Z)|[\[\]{}]', re.DOTALL)


def parse_roomplan(data: bytes, level: str | None = None) -> dict[str, Any]:
    """Parse a RoomPlan JSON export's raw bytes into parse_sh3d's contract.

    Returns {"levels": [one level], "rooms": [...], "warnings": [...],
    "source": "roomplan", "walls", "openings", "objects"}: rooms as
    {"name", "level_id", "points_m"}, outlines from the floors (or, failing
    that, the walls, with a warning that the shape was inferred), names from
    the section labels. A scan of several storeys has a level for each
    (_storeys); `level`, one of their ids, reads that storey alone.

    Raises RoomPlanParseError for anything that isn't a CapturedRoom or
    CapturedStructure JSON export.
    """
    if data[:2] == b"PK":
        return parse_zip(data, level)
    try:
        text = data.decode("utf-8-sig")
        # Refuse absurd nesting before parsing: whether json.loads gives up on
        # it (RecursionError) depends on the Python build, so the answer
        # wouldn't be the same on every machine. A real export is a few
        # levels deep. Strings are blanked first so brackets in text don't count.
        depth = deepest = 0
        for m in _TOKENS.finditer(text):
            tok = m.group()
            if tok[0] == '"':
                continue
            depth += 1 if tok in "[{" else -1
            deepest = max(deepest, depth)
            if deepest > _MAX_DEPTH:
                raise ValueError("nested too deeply")
        doc = json.loads(text)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise RoomPlanParseError("Not a valid RoomPlan JSON file (could not read it as JSON)") from exc
    if not isinstance(doc, dict):
        raise RoomPlanParseError("Not a RoomPlan export (expected a JSON object)")
    return _parse_doc(doc, level)


def _parse_doc(doc: dict, level: str | None = None) -> dict[str, Any]:
    """A CapturedRoom or CapturedStructure, as a dict, into parse_sh3d's contract (parse_roomplan's and
    parse_usdz's one body): one storey as it always was (_parse_one), several each its own level (_storeys)."""
    stories = _stories(doc)
    if len(stories) <= 1:
        return _parse_one(doc)
    return _storeys(doc, stories, level)


def _parse_one(doc: dict, level_id: str = LEVEL_ID) -> dict[str, Any]:
    """One storey's CapturedRoom or CapturedStructure into parse_sh3d's contract, on the level `level_id`."""
    warnings: list[str] = []
    rooms: list[dict[str, Any]] = []
    if isinstance(doc.get("rooms"), list):
        captures = _list(doc, "rooms")
        shared = _section_points(doc.get("sections"))
        for i, room in enumerate(captures):
            rooms += _rooms_of(room, f"scanned room {i + 1}", shared, warnings, level_id)
        if not rooms and _list(doc, "floors"):
            rooms = _rooms_of(doc, "the structure", [], warnings, level_id)
        extras = _extras(captures or [doc])
    elif any(isinstance(doc.get(k), list) for k in ("walls", "floors")):
        captures = [doc]
        rooms = _rooms_of(doc, "the scanned room", [], warnings, level_id)
        extras = _extras(captures)
    else:
        raise RoomPlanParseError("Not a RoomPlan export (no rooms, walls or floors found)", "not_scan")

    if not rooms and not extras["walls"] and not extras["objects"]:
        # A file in some other tool's own layout (seen: an app's "blueprint" JSON, walls as size/position/rotation).
        raise RoomPlanParseError("No walls or rooms were found in this file. It isn't a RoomPlan export (CapturedRoom or CapturedStructure): "
                                 "in the scanning app, share the scan as USDZ, or as RoomPlan JSON.", "not_scan")
    if not rooms:
        warnings.append("No rooms with a usable polygon were found in this file")
    heights = sorted({round(d[1], 2) for cap in captures for w in _list(cap, "walls") for d in [_vec3(w.get("dimensions"))] if d and d[1] > 0})

    out = {
        "levels": [{"id": LEVEL_ID, "name": LEVEL_NAME, "elevation_m": 0.0}],
        "rooms": rooms,
        "warnings": warnings,
        "source": "roomplan",
        "heights_m": heights,        # the walls' heights: one for a flat ceiling, several under a sloped or stepped one
        **extras,
        **_heights(doc),
    }
    ro = reference_origins(doc)
    if ro:
        out["reference_origins"] = ro
    # Curved walls (_curve_arcs): how many were drawn as their arc, how many as their chord. Only on a scan with one.
    curves = [arc for cap in captures for arc, _cv in _curve_arcs(_list(cap, "walls")).values()]
    if curves:
        out["curves"] = {"arc": sum(1 for a in curves if a), "chord": sum(1 for a in curves if not a)}
    return out


# ── A scan of several storeys (2026-12-21, research "House mapping hard cases", build 8) ─────────────────────────────
# RoomPlan numbers the storey each room and surface is on ("story", an integer; a CapturedStructure scanned up a flight
# of stairs has two or more). They used to be drawn as one level, one storey over the other. Now each storey is a level
# of its own ("story_<n>", in story order), as OpenPlan3D's own importer splits them so that "clean-up never mixes
# levels": `level` reads one storey alone, exactly as a one-storey scan is read (_parse_one), and without it every
# storey is read, each element on its storey's level (the Rooms tab's import and the 3D house's take them so). A storey's
# name is the app's own where the file has one (OpenPlan3D's "stories": [{index, name}]), else "Storey <n>"; its height
# (elevation_m) is where its walls stand over the lowest storey's, or None where the file puts every storey on its own
# zero (an OpenPlan3D handoff) or shows no walls to tell. A room of a CapturedStructure is on its own storey, every
# surface of it with it; any other element on its own "story", else the file's, else storey 0. A file with one storey
# reads exactly as it always did.
STOREY_APART_M = 1.0          # storeys whose walls stand closer than this in height are on their own zeros: no height said
_STOREY_KEYS = ("walls", "doors", "windows", "openings", "floors", "objects", "sections")


def _story(e: Any, default: int) -> int:
    v = e.get("story") if isinstance(e, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) else default


def _room_story(cap: dict, base: int) -> int | None:
    """A CapturedStructure room's own storey, or None where it says none (its surfaces' then)."""
    v = cap.get("story")
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _stories(doc: dict) -> list[int]:
    """The storeys a scan's elements are on, in order."""
    base = _story(doc, 0)
    out = {_story(e, base) for k in _STOREY_KEYS for e in _list(doc, k)}
    for cap in _list(doc, "rooms"):
        own = _room_story(cap, base)
        got = {_story(e, base) for k in _STOREY_KEYS for e in _list(cap, k)}
        out |= ({own} if own is not None else got) if got else set()      # a room with nothing in it is on no storey
    return sorted(out) or [base]


def _story_doc(doc: dict, s: int) -> dict:
    """The scan with only storey `s`'s elements (and rooms), in the same layout."""
    base = _story(doc, 0)

    def keep(cap: dict, own: int | None) -> dict:
        out = {k: v for k, v in cap.items() if k not in _STOREY_KEYS and k != "rooms"}
        for k in _STOREY_KEYS:
            if isinstance(cap.get(k), list):
                out[k] = [e for e in _list(cap, k) if (own if own is not None else _story(e, base)) == s]
        return out
    top = keep(doc, None)
    if isinstance(doc.get("rooms"), list):
        top["rooms"] = [r for r in (keep(cap, _room_story(cap, base)) for cap in _list(doc, "rooms")) if any(r.get(k) for k in _STOREY_KEYS)]
    return top


def _storey_levels(doc: dict, stories: list[int]) -> list[dict[str, Any]]:
    """Each storey as a level: {id, name, elevation_m, n (1 the lowest), named (the app's own name)}."""
    names: dict[int, str] = {}
    for x in doc.get("stories") or [] if isinstance(doc.get("stories"), list) else []:
        if isinstance(x, dict) and isinstance(x.get("index"), int) and isinstance(x.get("name"), str) and x["name"].strip():
            names[x["index"]] = " ".join(x["name"].split())[:60]
    ys: dict[int, float] = {}
    for s in stories:
        feet = sorted(ft[0] for w in _elements(_story_doc(doc, s))["walls"] for ft in [_foot_top(w)] if ft)
        if feet:
            ys[s] = feet[len(feet) // 2]
    lo = min(ys.values()) if ys else 0.0
    apart = bool(ys) and max(ys.values()) - lo >= STOREY_APART_M
    return [{"id": f"story_{s}", "name": names.get(s) or f"Storey {i + 1}",
             "elevation_m": round(ys[s] - lo, 2) + 0.0 if apart and s in ys else None, "n": i + 1, "named": s in names}
            for i, s in enumerate(stories)]


def _storeys(doc: dict, stories: list[int], level: str | None) -> dict[str, Any]:
    """A scan of several storeys: `level` (an id of _storey_levels) alone, read as a one-storey scan on that level, with
    `levels` every storey and `level` the one read; else every storey, each element and room on its own level, the
    storeys with nothing to draw left out of `levels`."""
    levels = _storey_levels(doc, stories)
    ids = [lv["id"] for lv in levels]
    note = f"The scan has {len(stories)} storeys: each is a level of its own"
    if level in ids:
        out = _parse_one(_story_doc(doc, stories[ids.index(level)]), level)
        out["levels"], out["level"] = levels, level
        out["warnings"] = [note, *out["warnings"]]
        return out
    parts = []
    for s, lv in zip(stories, levels):
        try:
            got = _parse_one(_story_doc(doc, s), lv["id"])
        except RoomPlanParseError:
            continue                                     # a storey with nothing in it
        if got["rooms"] or got["walls"]:
            parts.append((lv, got))
    if not parts:
        raise RoomPlanParseError("No walls or rooms were found in this file. It isn't a RoomPlan export (CapturedRoom or CapturedStructure): "
                                 "in the scanning app, share the scan as USDZ, or as RoomPlan JSON.", "not_scan")
    tag = lambda items, lv: [{**x, "level_id": lv["id"]} for x in items]  # noqa: E731
    warnings = [note] + list(dict.fromkeys(w for _lv, p in parts for w in p["warnings"]))
    return {"levels": [lv for lv, _p in parts], "rooms": [r for _lv, p in parts for r in p["rooms"]], "warnings": warnings,
            "source": "roomplan", "heights_m": sorted({h for _lv, p in parts for h in p["heights_m"]}),
            "walls": [w for lv, p in parts for w in tag(p["walls"], lv)], "openings": [o for lv, p in parts for o in tag(p["openings"], lv)],
            "objects": [o for lv, p in parts for o in tag(p["objects"], lv)], "storeys": len(parts)}


REFERENCE_ORIGINS_MAX = 12    # a CapturedStructure's rooms' own (scan_history keeps them on the record)


def reference_origins(doc: dict) -> list[dict[str, Any]]:
    """Each captured room's referenceOriginTransform (the module's words on the frame: kept, never applied): {turn_rad,
    the turn of its X axis in the plan (world X toward world Z, as an object's angle_deg), and at_m, its origin
    [X, Y, Z] in the world}. A CapturedRoom's own, or a CapturedStructure's rooms'; [] where the file has none."""
    out = []
    for cap in _list(doc, "rooms") or [doc]:
        m = _matrix(cap.get("referenceOriginTransform"))
        if m is not None:
            out.append({"turn_rad": round(math.atan2(m[2], m[0]), 6), "at_m": [round(m[12], 4), round(m[13], 4), round(m[14], 4)]})
    return out[:REFERENCE_ORIGINS_MAX]


def _heights(doc: dict) -> dict[str, Any]:
    """{"scan3d": the scan's heights}, or nothing where they can't be read: a file that read before still reads."""
    try:
        return {"scan3d": _scan3d(doc)}
    except Exception:  # noqa: BLE001 — the heights are extra; the plan never fails on them
        _quiet_error("roomplan_import:scan3d")
        return {}


# ── The scan's heights, kept (the lofts, 2026-12-21: loft_finder.py) ─────────────────────────────────────────────────
# Everything above is the plan: walls as their two ends, objects as footprints, every story on one level. The heights
# are kept beside it, apart ("scan3d"), so nothing the plan's readers get changes: each wall's foot and top and, for an
# iOS 17 wall that is a polygon, its top along it (the highest point at PROFILE_STATIONS + 1 stations, t 0 to 1 from
# a_m to b_m); each door's foot and top; each floor surface's outline and height; each object's footprint, base, height
# and kind (stairs among them); and the scan's room labels where it put them. Heights in metres above the scan's own
# main floor (loft_finder.main_floor_y: where most of its wall length stands, a floor surface there confirming it),
# never its zero, which is the phone's height where the scan began. Plan metres as the plan's (world X, Z). A
# CapturedStructure repeats its rooms' elements at its top: each is taken once, by its identifier.
PROFILE_STATIONS = 24


def _apply3(m: list[float], p: tuple[float, float, float]) -> tuple[float, float, float]:
    """Local point → world (X, Y, Z)."""
    return (m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
            m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14])


def _elements(doc: dict) -> dict[str, list[dict]]:
    """Every wall, door, floor, object and section of a CapturedRoom or CapturedStructure, each once."""
    out: dict[str, list[dict]] = {k: [] for k in ("walls", "doors", "floors", "objects", "sections")}
    seen: set = set()
    for part in [doc, *_list(doc, "rooms")]:
        for k, got in out.items():
            for e in _list(part, k):
                key = e.get("identifier") if isinstance(e.get("identifier"), str) else id(e)
                if key not in seen:
                    seen.add(key)
                    got.append(e)
    return out


def _top_profile(pts: list[tuple[float, float, float]], a: list[float], b: list[float]) -> list[tuple[float, float]]:
    """A polygon wall's highest point (world Y) at each station along it: [(t 0..1 from a to b, y)]."""
    ux, uz = b[0] - a[0], b[1] - a[1]
    L2 = ux * ux + uz * uz or 1.0
    tv = [(((p[0] - a[0]) * ux + (p[2] - a[1]) * uz) / L2, p[1]) for p in pts]
    out = []
    for i in range(PROFILE_STATIONS + 1):
        t = i / PROFILE_STATIONS
        ys = []
        for (t0, y0), (t1, y1) in zip(tv, tv[1:] + tv[:1]):
            if (t0 - t) * (t1 - t) <= 0 and t0 != t1:
                ys.append(y0 + (y1 - y0) * (t - t0) / (t1 - t0))
            elif abs(t0 - t) < 1e-6:
                ys.append(y0)
        if ys:
            out.append((t, max(ys)))
    return out


def _surface3(s: dict) -> dict[str, Any] | None:
    """A wall or door: its plan ends, its foot and top (world Y), and its top along it when it is a polygon."""
    seg, ft, m = _segment(s), _foot_top(s), _matrix(s.get("transform"))
    if not seg or not ft or m is None:
        return None
    out: dict[str, Any] = {"a_m": seg[0], "b_m": seg[1], "foot": ft[0], "top": ft[1]}
    corners = [c for c in (_vec3(v) for v in (s.get("polygonCorners") or [])) if c]
    if len(corners) >= 3:
        pts = [_apply3(m, c) for c in corners]
        out["foot"], out["top"] = min(p[1] for p in pts), max(p[1] for p in pts)
        out["profile"] = _top_profile(pts, seg[0], seg[1])
    return out


def _floor3(f: dict) -> tuple[list[list[float]], float] | None:
    """A floor surface's outline (plan metres) and height (world Y: its corners' mean)."""
    m, ring = _matrix(f.get("transform")), _floor_polygon(f)
    if m is None or not ring:
        return None
    corners = [c for c in (_vec3(v) for v in (f.get("polygonCorners") or [])) if c]
    if len(corners) < 3:
        dims = _vec3(f.get("dimensions"))
        hw, hd = dims[0] / 2, dims[1] / 2                    # _floor_polygon read them
        corners = [(-hw, -hd, 0.0), (hw, -hd, 0.0), (hw, hd, 0.0), (-hw, hd, 0.0)]
    return ring, sum(_apply3(m, c)[1] for c in corners) / len(corners)


def _curve_said(arc: list | None, cv: tuple[float, float, float]) -> dict[str, Any]:
    """A curved wall's curve as the scan's heights keep it: its radius and angles, and its arc in plan metres where
    the arc is trusted (_curve_arcs), else None (the plan draws its chord)."""
    return {"radius_m": round(cv[0], 3), "start_deg": round(math.degrees(cv[1]), 2), "end_deg": round(math.degrees(cv[2]), 2), "arc_m": arc}


def _scan3d(doc: dict) -> dict[str, Any]:
    """The scan's heights beside its plan (see above): {walls [{a_m, b_m, foot_m, top_m, profile?, curve?}], doors [{a_m, b_m,
    foot_m, top_m}], floors [{points_m, height_m}], objects [{category, points_m, base_m, height_m}], sections [{label,
    center_m}], floor_y (the main floor, world Y)}; each wall, door, floor and object with its confidence where the file
    says one (CONFIDENCES)."""
    from .loft_finder import main_floor_y  # noqa: PLC0415  (pure, and imports nothing of PadSpan's)
    E = _elements(doc)
    arcs = _curve_arcs(E["walls"])
    said = lambda e: {"confidence": confidence(e)} if confidence(e) else {}  # noqa: E731 — RoomPlan's own (CONFIDENCES)
    walls = [{**s, **({"curve": arcs[id(w)]} if id(w) in arcs else {}), **said(w)} for w in E["walls"] for s in [_surface3(w)] if s]
    doors = [{**s, **said(d)} for d in E["doors"] for s in [_surface3(d)] if s]
    floors = [(*f, said(e)) for e in E["floors"] for f in [_floor3(e)] if f]
    base = main_floor_y([(w["foot"], w["top"], math.dist(w["a_m"], w["b_m"])) for w in walls], [y for _p, y, _q in floors])
    base = 0.0 if base is None else base
    r = lambda y: round(y - base, 3) + 0.0  # noqa: E731
    out: dict[str, Any] = {"floor_y": round(base, 3), "walls": [], "doors": [], "floors": [], "objects": [], "sections": []}
    for w in walls:
        out["walls"].append({"a_m": w["a_m"], "b_m": w["b_m"], "foot_m": r(w["foot"]), "top_m": r(w["top"]),
                             **({"profile": [[round(t, 3), r(y)] for t, y in w["profile"]]} if w.get("profile") else {}),
                             **({"curve": _curve_said(*w["curve"])} if w.get("curve") else {}),
                             **({"confidence": w["confidence"]} if w.get("confidence") else {})})
    out["doors"] = [{"a_m": d["a_m"], "b_m": d["b_m"], "foot_m": r(d["foot"]), "top_m": r(d["top"]),
                     **({"confidence": d["confidence"]} if d.get("confidence") else {})} for d in doors]
    out["floors"] = [{"points_m": P, "height_m": r(y), **q} for P, y, q in floors]
    for o in E["objects"]:
        m, dims = _matrix(o.get("transform")), _vec3(o.get("dimensions"))
        if m is None or not dims:
            continue
        fp = [_apply(m, (sx * dims[0] / 2, 0.0, sz * dims[2] / 2)) for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        out["objects"].append({"category": _enum_name(o.get("category")) or "unknown", "points_m": fp,
                               "base_m": r(m[13] - dims[1] / 2), "height_m": round(dims[1], 3), **said(o)})
    for s in E["sections"]:
        label, c = _enum_name(s.get("label")), _vec3(s.get("center"))
        if label and label != "unidentified" and c:
            out["sections"].append({"label": _label_words(label), "center_m": [round(c[0], 3), round(c[2], 3)]})
    return out


# ── RoomPlan's USDZ (2026-11-16) ─────────────────────────────────────────────────────────────────────────────────────
# What every RoomPlan app can share: CapturedRoom.export(to:) writes a zip of TEXT layers (.usda), one per wall, door,
# window, opening, floor and object, each with its category in customData, its mesh points in its own frame and its
# place as `matrix4d xformOp:transform` (rows: right, up, normal, position; metres, Y up). Checked against two real
# exports from two apps, one of them with the same room's JSON beside it: the walls' ends agree to the centimetre.
# The only binary files in it are optional furniture models, never read here. Each element becomes the dict
# JSONEncoder would have written (transform as 16 numbers, dimensions), so _parse_doc reads both the same way.
USDZ_MAX_FILES, USDZ_MAX_LAYER, USDZ_MAX_TOTAL = 4000, 2_000_000, 40_000_000
# Hostile text (review 2026-11-16): a pattern that may fail after a long run and start again at the next occurrence is
# quadratic, and a layer may be 2 MB. So a value is found with str.find, once, from its first key to the first closing
# mark (_usd_value: linear), and the patterns below run only on those short slices or have every run bounded.
_USD_TUPLE = re.compile(r"\(([^()]{0,200})\)")
_USD_CATEGORY = re.compile(r"([A-Za-z]{1,40})(.{0,80})", re.DOTALL)
_USD_SECTION = re.compile(r'def Xform "([A-Za-z]{1,60})\d{0,6}"[^{]{0,200}\{\s{0,40}matrix4d xformOp:transform = \( \([^)]{0,200}\), \([^)]{0,200}\), \([^)]{0,200}\), \(([^)]{0,200})\) \)')


def _usd_value(text: str, key: str, close: str, cap: int) -> str | None:
    """What stands between the first `key` and the first `close` after it, or None (no key, no close, or longer than `cap`)."""
    i = text.find(key)
    if i < 0:
        return None
    i += len(key)
    j = text.find(close, i, i + cap + 1)
    return text[i:j] if j >= 0 else None


class _Found(str):
    """A found value, read as the patterns used to be: .group(1) is the value."""

    def group(self, _n: int = 1) -> str:
        return str(self)


def _usd_found(text: str, key: str, close: str, cap: int) -> _Found | None:
    v = _usd_value(text, key, close, cap)
    return _Found(v) if v is not None else None
_USD_KINDS = {"Wall": "walls", "Door": "doors", "Window": "windows", "Opening": "openings", "Floor": "floors"}
_FACE_Z = 0.005     # a mesh point within this of z = 0 is on the element's face (its other side is the thickness away)


def _floats(text: str) -> list[float] | None:
    try:
        v = [float(x) for x in text.split(",")]
    except ValueError:
        return None
    return v if all(math.isfinite(x) for x in v) else None


def _usd_element(text: str) -> tuple[str, dict, int] | None:
    """One layer → (its list in a CapturedRoom, the element as JSONEncoder would write it, its rank), or None. An app
    may pack the same element three ways (assets/Parametric, Mesh, Model: one UUID): the parametric one, a unit cube
    with its width, height and thickness as its scale, is exactly the JSON's dimensions and ranks first (0); a mesh
    (1) is measured from its face, and its walls run a thickness long at the corners."""
    cat_text = _usd_value(text, 'string Category = "', '"', 120)
    cat = _USD_CATEGORY.fullmatch(cat_text) if cat_text is not None else None
    pts = _usd_found(text, "point3f[] points = [", "]", USDZ_MAX_LAYER)
    mat_text = _usd_value(text, "matrix4d xformOp:transform = ( ", " )\n", 900)
    if not cat or mat_text is None:
        return None
    rows = [_floats(g) for g in _USD_TUPLE.findall(mat_text)]
    if len(rows) != 4 or any(r is None or len(r) != 4 for r in rows):
        return None
    m = [v for r in rows for v in r]                       # rows right, up, normal, position: Swift's column-major 16
    kind = _USD_KINDS.get(cat.group(1))
    scale = _usd_value(text, "double3 xformOp:scale = (", ")", 200) if "def Cube" in text else None
    box = _floats(scale) if scale is not None else None
    if box and len(box) == 3 and not pts:
        el0: dict[str, Any] = {"transform": m, "dimensions": [box[0], box[1], 0.0 if kind else box[2]]}
        if kind is None:
            el0["category"] = cat.group(1)[:1].lower() + cat.group(1)[1:]
        elif kind == "doors":
            el0["category"] = {"door": {"isOpen": "true" in cat.group(2).lower()}}
        return kind or "objects", el0, 0
    if not pts:
        return None
    points = [p for p in (_floats(t) for t in _USD_TUPLE.findall(pts.group(1))) if p and len(p) == 3]
    if len(points) < 3:
        return None
    face = [p for p in points if abs(p[2]) <= _FACE_Z] or points
    x0, x1 = min(p[0] for p in face), max(p[0] for p in face)
    y0, y1 = min(p[1] for p in face), max(p[1] for p in face)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2                   # the face's centre, should the mesh not sit on its origin
    for i in range(3):
        m[12 + i] += m[i] * cx + m[4 + i] * cy
    el: dict[str, Any] = {"transform": m, "dimensions": [x1 - x0, y1 - y0, 0.0]}
    if kind == "doors":
        el["category"] = {"door": {"isOpen": "true" in cat.group(2).lower()}}
    if kind == "floors":
        ring = _face_outline(points, _usd_found(text, "int[] faceVertexIndices = [", "]", USDZ_MAX_LAYER))
        if ring:
            el["polygonCorners"] = [[x - cx, y - cy, 0.0] for x, y in ring]
    elif kind is None:
        el["category"] = cat.group(1)[:1].lower() + cat.group(1)[1:]
        el["dimensions"] = [x1 - x0, y1 - y0, max(p[2] for p in points) - min(p[2] for p in points)]
        kind = "objects"
    return kind, el, 1


def _face_outline(points: list[list[float]], faces: Any) -> list[tuple[float, float]] | None:
    """A floor's outline from its mesh: the edges of its top face (z = 0) that belong to one triangle only, chained.
    None when they don't close into one ring (the floor's rectangle is used then)."""
    idx = [int(v) for v in re.findall(r"-?\d+", faces.group(1))] if faces else []
    key = lambda i: (round(points[i][0], 3), round(points[i][1], 3))  # noqa: E731 — the mesh repeats a corner per face
    zs = [p[2] for p in points]
    top = max(zs)
    near = min(_FACE_Z, (top - min(zs)) / 2) or _FACE_Z      # the top face alone: a parametric floor is 0.0001 m thick
    edges: dict[tuple, int] = {}
    for t in range(0, len(idx) - 2, 3):
        tri = idx[t:t + 3]
        if any(i < 0 or i >= len(points) or abs(points[i][2] - top) >= near for i in tri):
            continue
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            e = tuple(sorted((key(a), key(b))))
            if e[0] != e[1]:
                edges[e] = edges.get(e, 0) + 1
    rim = [e for e, n in edges.items() if n == 1]
    if len(rim) < 3:
        return None
    ring = [rim[0][0], rim[0][1]]
    left = rim[1:]
    while left:
        nxt = next((e for e in left if ring[-1] in e), None)
        if nxt is None:
            return None
        left.remove(nxt)
        ring.append(nxt[1] if nxt[0] == ring[-1] else nxt[0])
    if ring[0] != ring[-1] or len(ring) <= 3:
        return None
    ring = ring[:-1]
    # A straight edge is cut where two triangles meet: a corner is a point the outline turns at.
    turns = [p for i, p in enumerate(ring) if abs((p[0] - ring[i - 1][0]) * (ring[(i + 1) % len(ring)][1] - p[1])
                                                 - (p[1] - ring[i - 1][1]) * (ring[(i + 1) % len(ring)][0] - p[0])) > 1e-6]
    return turns if len(turns) >= 3 else None


# ── A scanning app's Full Dataset ZIP (2026-12-21) ──────────────────────────────────────────────────────────────────
# OpenPlan3D's "Full Dataset" export is a zip holding the raw scan as RoomPlan JSON, "room.json", the one export of
# that app that keeps every height. Its real archive (2026-12-21, "stored-zip-v1", nothing compressed) names nothing
# room.json: a manifest.json lists every file as {archivePath "payload/file_01357.json", originalPath "room.json",
# role "original-geometry-json"}, beside hundreds of camera frames. So the scan is found by the manifest, else by a
# member named room.json (in a folder or not; the largest, should there be several, and the warnings say so); any other
# zip is a USDZ, as before. Only so much of it is ever inflated (ROOM_JSON_MAX), whatever size the zip declares. The
# panel reads such a zip itself and sends only the scan (views/scan_zip.js): a real one is hundreds of MB.
ROOM_JSON_MAX = 8_000_000
SCAN_ROLE = "original-geometry-json"


def _zip_read(z: zipfile.ZipFile, info: zipfile.ZipInfo, what: str) -> bytes:
    try:
        with z.open(info) as fh:
            raw = fh.read(ROOM_JSON_MAX + 1)
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, EOFError, zlib.error) as exc:
        raise RoomPlanParseError(f"The {what} in this ZIP could not be read") from exc
    if len(raw) > ROOM_JSON_MAX:
        raise RoomPlanParseError(f"The {what} in this ZIP is too large to be a room scan's")
    return raw


def _by_manifest(z: zipfile.ZipFile, infos: list) -> zipfile.ZipInfo | None:
    """The member a Full Dataset ZIP's manifest.json names as the scan's room.json, or None."""
    man = next((i for i in infos if i.filename.lower() == "manifest.json"), None)
    if man is None:
        return None
    try:
        doc = json.loads(_zip_read(z, man, "manifest").decode("utf-8-sig"))
    except (RoomPlanParseError, UnicodeDecodeError, ValueError, RecursionError):
        return None                                         # no manifest to go by: a room.json by its name, as the panel
    listed = doc.get("files") if isinstance(doc, dict) else None
    files = [f for f in listed if isinstance(f, dict) and isinstance(f.get("archivePath"), str)] if isinstance(listed, list) else []
    named = [f for f in files if str(f.get("originalPath") or "").replace("\\", "/").rsplit("/", 1)[-1].lower() == "room.json"]
    pick = next((f for f in named if f.get("role") == SCAN_ROLE), named[0] if named else None)
    by_name = {i.filename: i for i in infos}
    return by_name.get(pick["archivePath"]) if pick else None


def parse_zip(data: bytes, level: str | None = None) -> dict[str, Any]:
    """A zip's raw bytes into parse_roomplan's contract: a Full Dataset ZIP by its room.json ("dataset": True on the
    answer), else a USDZ (parse_usdz). Raises RoomPlanParseError as they do."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        raise RoomPlanParseError("Not a USDZ file (it could not be opened)") from exc
    scans = [i for i in infos if not i.is_dir() and i.filename.replace("\\", "/").rsplit("/", 1)[-1].lower() == "room.json"]
    pick = _by_manifest(z, infos)
    if pick is None and not scans:
        return parse_usdz(data, level)
    if pick is None:
        pick = max(scans, key=lambda i: i.file_size)
    raw = _zip_read(z, pick, "scan (room.json)")
    if raw[:2] == b"PK":
        raise RoomPlanParseError("Not a valid RoomPlan JSON file (could not read it as JSON)")
    parsed = parse_roomplan(raw, level)
    parsed["dataset"] = True
    if len(scans) > 1 and pick in scans:
        parsed["warnings"].append(f"The ZIP holds {len(scans)} scans (room.json); the largest was read")
    return parsed


def parse_usdz(data: bytes, level: str | None = None) -> dict[str, Any]:
    """A RoomPlan USDZ's raw bytes into parse_roomplan's contract. Raises RoomPlanParseError for a zip that is not a
    RoomPlan export (a mesh scan, a model from another tool), or one too large to be one."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        raise RoomPlanParseError("Not a USDZ file (it could not be opened)") from exc
    layers = [i for i in infos if i.filename.lower().endswith(".usda")]
    if len(infos) > USDZ_MAX_FILES or sum(i.file_size for i in layers) > USDZ_MAX_TOTAL or any(i.file_size > USDZ_MAX_LAYER for i in layers):
        raise RoomPlanParseError("This USDZ is too large to be a room scan")
    doc: dict[str, Any] = {k: [] for k in (*_USD_KINDS.values(), "objects", "sections")}
    seen: dict[str, tuple[int, str, dict]] = {}             # by UUID: the best-ranked form of each element
    for info in layers:
        try:
            # No more than a layer may hold is ever inflated, whatever size the zip declares for it (review 2026-11-16:
            # a 522 KB zip declaring 1,000 bytes inflated to 512 MB). One byte over is a file that is no room scan.
            with z.open(info) as fh:
                raw = fh.read(USDZ_MAX_LAYER + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, EOFError, zlib.error):
            continue                                        # a damaged member: what else the file holds may still read
        if len(raw) > USDZ_MAX_LAYER:
            raise RoomPlanParseError("This USDZ is too large to be a room scan")
        text = raw.decode("utf-8", "replace")
        got = _usd_element(text)
        if got:
            uid = _usd_value(text, 'string UUID = "', '"', 80) or info.filename
            rank = 0 if "/parametric/" in info.filename.lower() else got[2]      # a floor is a mesh in every form
            if uid not in seen or rank < seen[uid][0]:
                seen[uid] = (rank, got[0], got[1])
        elif "Section_grp" in text:                         # the root layer: the room types the phone recognised
            for label, pos in _USD_SECTION.findall(text):
                c = _floats(pos)
                if c and len(c) == 4 and not label.endswith("grp"):
                    doc["sections"].append({"label": label, "center": c[:3]})
    for _rank, kind, el in seen.values():
        doc[kind].append(el)
    if not doc["walls"] and not doc["floors"]:
        raise RoomPlanParseError("No walls or floors were found in this USDZ. A room scan made with Apple's RoomPlan has them; "
                                 "a mesh scan (a photo-like 3D model) does not. In the scanning app, use its room or floor-plan mode.", "not_scan")
    return _parse_doc(doc, level)


def plan_frame(parsed: dict[str, Any], margin_m: float = 0.5) -> dict[str, Any] | None:
    """Pure. A scan turned and shifted into a plan's own frame: a scan's axes are wherever the phone pointed when it
    started, so everything is turned until the walls' main direction (by length, modulo a quarter turn) runs along
    the axes, then shifted so its box, `margin_m` round it, starts at 0, 0. {across_m, down_m, walls, openings, rooms
    [{name, points_m}], turn_rad and shift_m: the turn and then the shift, for anything else of the scan's to be put
    in the same frame (scan_lofts.py)}, or None with no wall or room to draw."""
    walls = [(w["a_m"], w["b_m"]) for w in parsed.get("walls") or []]
    rooms = [r for r in parsed.get("rooms") or [] if len(r.get("points_m") or []) >= 3]
    edges = walls or [(r["points_m"][i - 1], r["points_m"][i]) for r in rooms for i in range(len(r["points_m"]))]
    if not edges:
        return None
    turn = _main_turn(edges)
    c, s = math.cos(turn), math.sin(turn)
    rot = lambda p: (p[0] * c - p[1] * s, p[0] * s + p[1] * c)  # noqa: E731
    pts = [rot(p) for e in edges for p in e] + [rot(p) for r in rooms for p in r["points_m"]]
    x0, y0 = min(p[0] for p in pts) - margin_m, min(p[1] for p in pts) - margin_m
    put = lambda p: [round(rot(p)[0] - x0, 3), round(rot(p)[1] - y0, 3)]  # noqa: E731
    return {"across_m": round(max(p[0] for p in pts) + margin_m - x0, 3), "down_m": round(max(p[1] for p in pts) + margin_m - y0, 3),
            "walls": [[put(a), put(b)] for a, b in walls],
            "openings": [{"kind": o.get("kind"), "a_m": put(o["a_m"]), "b_m": put(o["b_m"]), **{k: True for k in ("passage", "confirm", "pocket") if o.get(k)}}
                         for o in parsed.get("openings") or []],
            "rooms": [{"name": r.get("name"), "points_m": [put(p) for p in r["points_m"]], **({"boxed": True} if r.get("boxed") else {})} for r in rooms],
            "objects": [{"category": o.get("category"), "center_m": put(o["center_m"]), "size_m": o["size_m"], "height_m": o.get("height_m"),
                         "angle_deg": round(float(o.get("angle_deg") or 0.0) + math.degrees(turn), 1),
                         **({"marks": o["marks"]} if o.get("marks") else {})}
                        for o in parsed.get("objects") or [] if o.get("center_m") and o.get("size_m")],
            "turn_rad": turn, "shift_m": [x0, y0]}


def _main_turn(edges: list) -> float:
    """The turn that lays edges' main direction (by length, modulo a quarter turn) along the axes: the mean
    direction of 4x the angle, so quarter turns agree."""
    sx = sy = 0.0
    for a, b in edges:
        ln, ang = math.dist(a, b), math.atan2(b[1] - a[1], b[0] - a[0])
        sx += ln * math.cos(4 * ang)
        sy += ln * math.sin(4 * ang)
    return -math.atan2(sy, sx) / 4


# ── Autoplace (owner, 2026-11-16: "a test in a house like mine with plans would be an autoplace for lidar files") ────
# A scan is in true metres and so are the rooms a house already has, so there is no scale to guess: only where the scan
# sits and which way round. Its walls are laid over the edges of the floor's rooms at each quarter turn, from each
# room's middle and the floor's, and slid until as much wall as possible lies on a drawn edge. Pure, and it only
# answers: the caller decides whether to place the new plan there, and nothing that exists is ever moved.
PLACE_CELL_M = 0.1            # the grid the drawn edges are stamped on
PLACE_NEAR_M = (0.5, 0.2)     # a wall sample counts within this of a drawn edge: to search, then to score
PLACE_MIN = 0.7               # the share of the scan's walls that must lie on drawn edges
PLACE_CLEAR = 0.1             # ...and by this much more than anywhere else it could go
PLACE_TIE = 0.03              # two turns this close in score: the outline fits both ways round
PLACE_MAX_SAMPLES = 4000      # wall samples scored (a whole floor: thinned to this)


def _samples(edges: list, step: float) -> list[tuple[float, float]]:
    out = []
    for a, b in edges:
        ln = math.dist(a, b)
        n = max(1, int(ln / step))
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
    return out


def _stamp(points: list[tuple[float, float]], near_m: float) -> set[tuple[int, int]]:
    """The grid cells within `near_m` of any of the points."""
    r = int(round(near_m / PLACE_CELL_M))
    disc = [(i, j) for i in range(-r, r + 1) for j in range(-r, r + 1) if i * i + j * j <= r * r]
    out: set[tuple[int, int]] = set()
    for x, y in points:
        cx, cy = int(round(x / PLACE_CELL_M)), int(round(y / PLACE_CELL_M))
        out.update((cx + i, cy + j) for i, j in disc)
    return out


PLACE_ROOM_MIN = 0.75         # a scanned room and a drawn one must cover each other this much (area in both / area in either)
PLACE_TURN = math.radians(15)    # how far from a quarter turn a scanned room may be turned to fit
PLACE_ROOM_SIZES = (0.55, 1.8)   # ...and be of about one size: the scan's area over the drawn room's
# A scan of several rooms (2026-12-21, the owner's open-plan living room and kitchen in one scan, one outline round both):
# laid over drawn rooms that touch, taken together, as well as over each room alone. Rooms touch where their outlines,
# traced each inside its walls, are no further apart than a wall (PLACE_TOUCH_M). Up to PLACE_UNION_MAX rooms together (a
# living room, its kitchen and its dining room), of about the scan's size each way, the PLACE_UNIONS likeliest by size:
# a floor laid out as a grid of rooms has hundreds of sets that touch. Taken together they are scored as one (a spot is in
# them when it is in one); only the scan's correction needs them as one outline (union_outline).
PLACE_UNION_MAX = 3
PLACE_UNIONS = 12
PLACE_TOUCH_M = 0.35
UNION_SNAP_M = 0.08           # a merged outline's corner this near a room's own corner is that corner (the grid's half cell out)


def _key_names(key: Any) -> list[str]:
    """The drawn rooms a placing's key stands for: one room's name, or the names of rooms taken together (a tuple)."""
    return list(key) if isinstance(key, tuple) else [key]


def union_outline(polys: list, close: tuple = (PLACE_TOUCH_M,), largest: bool = False) -> list[tuple[float, float]] | None:
    """Drawn rooms as the one outline they make together (plan_geom.merge_outline: gaps up to PLACE_TOUCH_M closed, a
    hole between them filled), or None where they don't touch (more than one piece). One room: itself. `close`: the gaps
    closed, the first that makes one piece; `largest`: where none does, the largest piece (rooms of several plans of a
    floor, not quite lined up with one another)."""
    from . import plan_geom as G  # noqa: PLC0415 — plan_geom is a large module, needed only for rooms taken together
    polys = [[[float(p[0]), float(p[1])] for p in P] for P in polys if len(P) >= 3]
    if not polys:
        return None
    if len(polys) == 1:
        return [tuple(p) for p in polys[0]]
    out, pieces = G.merge_outline(polys, close)
    if (pieces != 1 and not largest) or len(out) < 3:
        return None
    # The merge is drawn on a grid (plan_geom.GRID_M) and its outline runs round the cells, half a cell out: each corner
    # put back on the rooms' own corner it stands for, so the rooms' size together is theirs to the millimetre.
    corners = [p for P in polys for p in P]
    near = lambda q: min(corners, key=lambda c: math.dist(c, q))  # noqa: E731
    snap = [near(q) if math.dist(near(q), q) <= UNION_SNAP_M else q for q in out]
    ring = _clean_ring([[float(q[0]), float(q[1])] for q in snap])
    return [(p[0], p[1]) for p in ring] if len(ring) >= 3 and _poly_area(ring) > 0 else [(float(p[0]), float(p[1])) for p in out]


def _seg_gap(p: Any, a: Any, b: Any) -> float:
    """How far the point p is from the segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = dx * dx + dy * dy
    t = 0.0 if ln <= 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ln))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _touch(P: list, Q: list) -> bool:
    """Two drawn rooms touch: a corner of one within PLACE_TOUCH_M of a side of the other, and they share a side's
    length (not a corner only): at least two such corners, or one side's two ends."""
    near = [p for A, B in ((P, Q), (Q, P)) for p in A if any(_seg_gap(p, B[i - 1], B[i]) <= PLACE_TOUCH_M for i in range(len(B)))]
    return len({(round(p[0], 3), round(p[1], 3)) for p in near}) >= 2


def rooms_touch(polys: list) -> bool:
    """Drawn rooms that make one piece together: each touches another of them, all linked (_touch)."""
    polys = [P for P in polys if len(P) >= 3]
    if len(polys) < 2:
        return bool(polys)
    linked, todo = {0}, [0]
    while todo:
        i = todo.pop()
        for j in range(len(polys)):
            if j not in linked and _touch(polys[i], polys[j]):
                linked.add(j)
                todo.append(j)
    return len(linked) == len(polys)


def _sides(P: list) -> list[float]:
    """An outline's width and depth along the plan's axes, the shorter first (rooms and scans are laid along them)."""
    return sorted((max(p[0] for p in P) - min(p[0] for p in P), max(p[1] for p in P) - min(p[1] for p in P)))


def _unions(rooms: dict[str, list], S: list) -> dict[tuple, list]:
    """The drawn rooms that together could be the scan's one outline `S`: 2 to PLACE_UNION_MAX rooms that touch, or the
    floor's rooms all (a whole floor's scan), of about its size together (PLACE_ROOM_SIZES: its area, and each way the
    square root of that), the PLACE_UNIONS nearest its size: {names: their outlines}."""
    area_s, mine = _poly_area(S), _sides(S)
    names = list(rooms)
    box = {n: (min(p[0] for p in P) - PLACE_TOUCH_M, min(p[1] for p in P) - PLACE_TOUCH_M,
               max(p[0] for p in P) + PLACE_TOUCH_M, max(p[1] for p in P) + PLACE_TOUCH_M) for n, P in rooms.items()}
    near = {n: {o for o in names if o != n and box[o][0] <= box[n][2] and box[n][0] <= box[o][2]
                and box[o][1] <= box[n][3] and box[n][1] <= box[o][3] and _touch(rooms[n], rooms[o])} for n in names}
    sets: set[tuple] = set()
    grow = [(n,) for n in names]
    for _size in range(2, PLACE_UNION_MAX + 1):
        grow = list({tuple(sorted({*g, o}, key=names.index)) for g in grow for n in g for o in near[n] if o not in g})
        sets |= set(grow)
    if len(names) > PLACE_UNION_MAX:                 # a whole floor's scan (its rooms on several plans): the floor's rooms all
        sets.add(tuple(names))
    lo, hi = PLACE_ROOM_SIZES
    fit = []
    for g in sets:
        total = sum(_poly_area(rooms[n]) for n in g)
        sides = _sides([p for n in g for p in rooms[n]])
        if total > 0 and lo <= area_s / total <= hi and min(sides) > 0 and all(math.sqrt(lo) <= m / x <= math.sqrt(hi) for m, x in zip(mine, sides)):
            fit.append((sum(abs(math.log(m / x)) for m, x in zip(mine, sides)) + abs(math.log(area_s / total)), [names.index(n) for n in g], g))
    return {g: [rooms[n] for n in g] for _d, _i, g in sorted(fit)[:PLACE_UNIONS]}


def _in(polys: list, boxes: list, x: float, y: float) -> bool:
    """A spot is in rooms taken together when it is in one of them (each with its box, to look only where it may be)."""
    return any(b[0] <= x <= b[1] and b[2] <= y <= b[3] and _inside([x, y], P) for P, b in zip(polys, boxes))


def _boxes(polys: list) -> list[tuple[float, float, float, float]]:
    return [(min(p[0] for p in P), max(p[0] for p in P), min(p[1] for p in P), max(p[1] for p in P)) for P in polys]


def _poly_area(P: list) -> float:
    return abs(sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(len(P)))) / 2


def _room_samples(S: list) -> list[tuple[float, float]]:
    """About 400 points evenly inside a room's outline `S`, whatever its size (to score how two rooms cover each other)."""
    g = max(0.2, math.sqrt(_poly_area(S) / 400))
    x0, x1 = min(p[0] for p in S), max(p[0] for p in S)
    y0, y1 = min(p[1] for p in S), max(p[1] for p in S)
    Sl = [list(p) for p in S]
    pts = [(x0 + g / 2 + i * g, y0 + g / 2 + j * g) for i in range(int((x1 - x0) / g) + 1) for j in range(int((y1 - y0) / g) + 1)]
    return [p for p in pts if _inside([p[0], p[1]], Sl)]


def _place_room(S: list, rooms: dict[str, list], frame: dict[str, Any], openings: list | None,
                said: dict | None = None) -> dict[str, Any] | None:
    """autoplace for a scan of one closed outline `S` (in the plan's own metres): over each drawn room, and over rooms
    that touch taken together (_unions: a scan of an open-plan living room and kitchen). Two places fit about as well
    only where they share no room: a room and the same room with its neighbour are one place, the better of the two
    taken."""
    area_s = _poly_area(S)
    if area_s < 1.0:
        return None
    x0, x1 = min(p[0] for p in S), max(p[0] for p in S)
    y0, y1 = min(p[1] for p in S), max(p[1] for p in S)
    pts = _room_samples(S)
    if len(pts) < 12:
        return None
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    cell = area_s / len(pts)
    found: list[tuple[float, int, float, float, Any, float]] = []
    shapes: dict[Any, list] = {**{n: [P] for n, P in rooms.items()}, **_unions(rooms, S)}
    for name, Ps in shapes.items():
        area_r = sum(_poly_area(P) for P in Ps)
        if area_r <= 0 or not PLACE_ROOM_SIZES[0] <= area_s / area_r <= PLACE_ROOM_SIZES[1]:
            continue
        Pl = [[list(p) for p in P] for P in Ps]
        bb = _boxes(Pl)
        bx0, bx1 = min(b[0] for b in bb), max(b[1] for b in bb)
        by0, by1 = min(b[2] for b in bb), max(b[3] for b in bb)

        def cover(th: float, tx: float, ty: float) -> float:
            c, s = math.cos(th), math.sin(th)
            n = 0
            for x, y in pts:
                dx, dy = x - cx, y - cy
                hx, hy = cx + dx * c - dy * s + tx, cy + dx * s + dy * c + ty
                if bx0 <= hx <= bx1 and by0 <= hy <= by1 and _in(Pl, bb, hx, hy):
                    n += 1
            both = n * cell
            return both / (area_s + area_r - both)

        for k in range(4):
            # From each quarter turn: slid and turned a little at a time while the cover grows. A room is seldom drawn
            # exactly square to its plan (a slanted garage wall, a plan placed a few degrees off), so the turn is free
            # within PLACE_TURN of the quarter.
            th, tx, ty = k * math.pi / 2, (bx0 + bx1) / 2 - cx, (by0 + by1) / 2 - cy
            best = cover(th, tx, ty)
            for st, da in ((0.4, math.radians(4)), (0.15, math.radians(1)), (0.05, math.radians(0.25))):
                moved = True
                while moved:
                    moved = False
                    for dx, dy, dt in ((st, 0, 0), (-st, 0, 0), (0, st, 0), (0, -st, 0), (0, 0, da), (0, 0, -da)):
                        if abs(th + dt - k * math.pi / 2) > PLACE_TURN:
                            continue
                        v = cover(th + dt, tx + dx, ty + dy)
                        if v > best + 1e-9:
                            best, th, tx, ty, moved = v, th + dt, tx + dx, ty + dy, True
            found.append((best, k, tx, ty, name, th))
    if not found:
        return None
    found.sort(key=lambda f: (f[0], f[1], f[2], f[3], tuple(_key_names(f[4])), f[5]), reverse=True)
    top = found[0]
    apart = lambda f: not set(_key_names(f[4])) & set(_key_names(top[4]))  # noqa: E731 — another place, no room shared
    other = next((f for f in found[1:] if apart(f)), None)
    if top[0] < PLACE_ROOM_MIN or (other and other[0] > top[0] - PLACE_CLEAR):
        if said is not None and top[0] >= PLACE_ROOM_MIN:   # two rooms fit about as well: said, never guessed
            tie = [*_key_names(top[4]), *[n for f in [f for f in found[1:] if apart(f) and f[0] > top[0] - PLACE_CLEAR][:1] for n in _key_names(f[4])]]
            said["near_tie"] = list(dict.fromkeys(tie))
        return None
    turns = [f for f in found if f[4] == top[4] and f[1] != top[1] and f[0] >= top[0] - PLACE_TIE]
    both_ways = bool(turns)
    put_k = lambda f, x, y: (cx + (x - cx) * math.cos(f[5]) - (y - cy) * math.sin(f[5]) + f[2],  # noqa: E731
                             cy + (x - cx) * math.sin(f[5]) + (y - cy) * math.cos(f[5]) + f[3])
    doors = [((o["a_m"][0] + o["b_m"][0]) / 2, (o["a_m"][1] + o["b_m"][1]) / 2) for o in frame.get("openings") or []]
    if both_ways and openings and doors:                   # the house's drawn doors and windows say which way round
        near = _stamp([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in openings], 0.6)
        hits = lambda f: sum(1 for d in doors if (int(round(put_k(f, *d)[0] / PLACE_CELL_M)), int(round(put_k(f, *d)[1] / PLACE_CELL_M))) in near)  # noqa: E731
        ranked = sorted([top, *turns], key=hits, reverse=True)
        if hits(ranked[0]) > hits(ranked[1]):
            top, both_ways = ranked[0], False
    ox, oy = put_k(top, 0.0, 0.0)
    P = [p for Q in shapes[top[4]] for p in Q]
    wx, wy = x1 - x0, y1 - y0
    several = isinstance(top[4], tuple)                    # rooms taken together: `rooms` names them, `room` is None
    return {"origin_x_m": round(ox, 3), "origin_y_m": round(oy, 3), "rotation_rad": round(top[5] % (2 * math.pi), 6), "score": round(top[0], 2),
            "room": None if several else top[4], **({"rooms": list(top[4])} if several else {}),
            "fits_both_ways": both_ways, "size_scan_m": [round(wy if top[1] % 2 else wx, 2), round(wx if top[1] % 2 else wy, 2)],
            "size_room_m": [round(max(p[0] for p in P) - min(p[0] for p in P), 2), round(max(p[1] for p in P) - min(p[1] for p in P), 2)]}


# ── The room picked at upload ("Which room is this?", the owner's pick 2026-12-20) ─────────────────────────────────────
# The person says which drawn room the scan is of, so it goes there and nowhere else, whatever the sizes: the plan's
# scale may be off when it is uploaded (the owner's upper floor was drawn 14 % and 33 % too big: a 4.04 x 6.13 m scan
# met a room drawn 4.52 x 8.20 m), and a scan's correction (feat/lidar-correct) reads the size gap from the answer.
# So neither the turn nor the shift comes from how the two cover each other, which can pick a quarter turn wrong when
# the sizes differ (a near-square room). The turn: the scan's walls laid along the room's edges (_main_turn of each),
# the scan's long side along the room's where both are clearly longer than wide (PLACE_LONG), else the least turn;
# turned round (a half turn) only where that covers the room clearly better (PLACE_CLEAR: an L-shaped room), or where
# the house's drawn doors say so. The shift: the scan's outline's centre on the room's.
# Where the long sides can't decide (the room or the scan nearly square), the least turn is taken, which comes from the
# scan's own frame: when a quarter turn either way covers the room about as well (PLACE_CLEAR), the answer says so
# (turn_unsure), and size_ratio_x / size_ratio_y are as placed, swapping with that turn (review 2026-12-20).
# Only a scan of one room is put into one (one_room): a scan of several (a living room and its kitchen) is never forced
# into a room picked for it. Several rooms picked (2026-12-21): the scan goes over them together, the same way, whatever it
# holds (ws_maps refuses rooms of one plan that don't touch).
PLACE_LONG = 1.15             # a room or scan this much longer than wide has a long side to match
PICK_BOX_M2 = 80.0            # a scan with no room outline is of one room when its walls enclose no more than this


def _walls_box(walls: list) -> list[tuple[float, float]]:
    """The box round a scan's walls, laid along them (_main_turn): its four corners."""
    t = _main_turn(walls)
    c, s = math.cos(t), math.sin(t)
    us = [p[0] * c - p[1] * s for w in walls for p in w]
    vs = [p[0] * s + p[1] * c for w in walls for p in w]
    back = lambda u, v: (u * c + v * s, -u * s + v * c)  # noqa: E731
    return [back(min(us), min(vs)), back(max(us), min(vs)), back(max(us), max(vs)), back(min(us), max(vs))]


def one_room(frame: dict[str, Any]) -> bool:
    """Whether a scan is of one room, so a room picked for it can take it: one room's outline that its walls divide into
    no more than one room (plan_file_import.rooms_within), or none and walls that enclose no more than a room
    (PICK_BOX_M2). A scan of several rooms is placed by autoplace among them, never into one picked."""
    rooms = [r for r in frame.get("rooms") or [] if len(r.get("points_m") or []) >= 3]
    if rooms:
        if len(rooms) > 1:
            return False
        # One outline holding partitions (a whole floor's scan read round its outside walls: review 2026-12-21; two
        # rooms sharing a wall, scanned together: review 2026-12-22 B4) is of several rooms: the rooms its walls enclose,
        # counted by the outline method, never by a length of wall inside it.
        from .plan_file_import import rooms_within  # noqa: PLC0415 — plan_file_import imports this module
        P = [list(p[:2]) for p in rooms[0]["points_m"]]
        if rooms[0].get("boxed"):
            # Its floor is only the rectangle round it (_boxed: an L-shaped room's USDZ whose floor mesh didn't close), and
            # its own walls stand inside a rectangle, so they say nothing of partitions (review 2026-12-21 C7): the ring
            # its walls run round, where they run round one, is its outline here; where they don't, the rectangle.
            chain = _chain([(list(a[:2]), list(b[:2])) for a, b in frame.get("walls") or []])
            ring = _clean_ring([chain[0][0]] + [b for _a, b in chain]) if chain else []
            P = ring if len(ring) >= 3 else P
        n = rooms_within(P, frame.get("walls") or [])
        return n is not None and n <= 1
    walls = [(tuple(a[:2]), tuple(b[:2])) for a, b in frame.get("walls") or [] if math.dist(a, b) > 0.05]
    return bool(walls) and _poly_area(_walls_box(walls)) <= PICK_BOX_M2


def _centroid(P: list) -> tuple[float, float]:
    """A polygon's centre of area (its corners' mean when it has none)."""
    a = cx = cy = 0.0
    for i in range(len(P)):
        (x0, y0), (x1, y1) = P[i - 1], P[i]
        c = x0 * y1 - x1 * y0
        a, cx, cy = a + c, cx + (x0 + x1) * c, cy + (y0 + y1) * c
    if abs(a) < 1e-12:
        return sum(p[0] for p in P) / len(P), sum(p[1] for p in P) / len(P)
    return cx / (3 * a), cy / (3 * a)


def _place_picked(S: list, name: str | None, P: list, frame: dict[str, Any], openings: list | None,
                  several: bool = False) -> dict[str, Any] | None:
    """autoplace into the one room picked, `name` (outline `P`), for a scan whose outline is `S`: autoplace's answer,
    and picked True, fit_score (the two outlines' cover, area in both over area in either, as placed) and
    size_ratio_x / size_ratio_y (the room's width and depth over the scan's, along the room's own edges: over 1, the
    room is drawn bigger than the scan measures). None only for a scan with no outline to speak of. `several`: `P` is
    the outlines of rooms picked together (a spot is in them when it is in one), seldom a rectangle (an open-plan living
    room and kitchen round a utility room): where the long sides can't say the turn, the quarter turn covering them best
    does, rather than the least turn; still said unsure where another covers them about as well."""
    Ps = [[list(p) for p in Q] for Q in (P if several else [P])]
    area_s, area_r = _poly_area(S), sum(_poly_area(Q) for Q in Ps)
    pts = _room_samples(S) if area_s >= 1.0 and area_r > 0 else []
    if len(pts) < 12:
        return None
    edges = lambda Q: [(Q[i - 1], Q[i]) for i in range(len(Q))]  # noqa: E731
    ts, tr = _main_turn(edges(S)), _main_turn([e for Q in Ps for e in edges(Q)])
    cs = _centroid(S)
    cr = tuple(sum(_centroid(Q)[k] * _poly_area(Q) for Q in Ps) / area_r for k in (0, 1)) if several else _centroid(P)
    bb = _boxes(Ps)
    P = [p for Q in Ps for p in Q]
    turn = lambda q, th: (q[0] * math.cos(th) - q[1] * math.sin(th), q[0] * math.sin(th) + q[1] * math.cos(th))  # noqa: E731
    size = lambda Q, th: (max(turn(q, th)[0] for q in Q) - min(turn(q, th)[0] for q in Q),  # noqa: E731
                          max(turn(q, th)[1] for q in Q) - min(turn(q, th)[1] for q in Q))
    room_w, room_d = size(P, tr)                               # along the room's own edges

    def put(th: float, x: float, y: float) -> tuple[float, float]:
        dx, dy = turn((x - cs[0], y - cs[1]), th)
        return cr[0] + dx, cr[1] + dy

    def cover(th: float) -> float:
        n = sum(1 for x, y in pts if _in(Ps, bb, *put(th, x, y)))
        both = n * area_s / len(pts)
        return both / (area_s + area_r - both)

    base = (ts - tr + math.pi / 4) % (math.pi / 2) - math.pi / 4      # the scan's walls along the room's edges
    turns = [base + k * math.pi / 2 for k in range(4)]
    scan_w, scan_d = size(S, ts)
    if min(room_w, room_d) > 0 and min(scan_w, scan_d) > 0 and max(room_w, room_d) / min(room_w, room_d) >= PLACE_LONG \
            and max(scan_w, scan_d) / min(scan_w, scan_d) >= PLACE_LONG:
        turns = [th for th in turns if (lambda w, d: (w > d) == (room_w > room_d))(*size(S, th + tr))]
    decided = len(turns) < 4                                   # the long sides chose: never a quarter turn out
    least = lambda th: abs((th + math.pi) % (2 * math.pi) - math.pi)  # noqa: E731
    th = min(turns, key=least)
    if several and not decided:
        th = max(turns, key=lambda q: (round(cover(q), 6), -least(q)))
    back = th + math.pi
    fit, fit_back = cover(th), cover(back)
    if fit_back > fit + PLACE_CLEAR:
        th, fit, fit_back = back, fit_back, fit
    both_ways = abs(fit - fit_back) < PLACE_CLEAR
    doors = [((o["a_m"][0] + o["b_m"][0]) / 2, (o["a_m"][1] + o["b_m"][1]) / 2) for o in frame.get("openings") or []]
    if both_ways and openings and doors:                   # the house's drawn doors and windows say which way round
        near = _stamp([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in openings], 0.6)
        hits = lambda t: sum(1 for d in doors if tuple(int(round(v / PLACE_CELL_M)) for v in put(t, *d)) in near)  # noqa: E731
        if hits(th + math.pi) > hits(th):
            th, fit = th + math.pi, fit_back
            both_ways = False
        elif hits(th) > hits(th + math.pi):
            both_ways = False
    unsure = not decided and max(cover(th + math.pi / 2), cover(th - math.pi / 2)) > fit - PLACE_CLEAR
    sw, sd = size(S, th + tr)
    ox, oy = put(th, 0.0, 0.0)
    return {"origin_x_m": round(ox, 3), "origin_y_m": round(oy, 3), "rotation_rad": round(th % (2 * math.pi), 6),
            "score": round(fit, 2), "fit_score": round(fit, 3), "room": name, "picked": True, "fits_both_ways": both_ways,
            **({"turn_unsure": True} if unsure else {}),
            "size_scan_m": [round(sw, 2), round(sd, 2)], "size_room_m": [round(room_w, 2), round(room_d, 2)],
            "size_ratio_x": round(room_w / sw, 3) if sw > 0 else None, "size_ratio_y": round(room_d / sd, 3) if sd > 0 else None}


# ── The scan's own name for its room ("Which room is this?" pre-filled, the owner's pick 2026-12-20) ────────────────
# A RoomPlan scan names its rooms' kinds since iOS 17 (CapturedRoom.Section label: livingRoom, bedroom, bathroom,
# kitchen, diningRoom or unidentified; WWDC23 "Explore enhancements to RoomPlan"). A real JSON export has them as
# "sections": [{"label": "diningRoom", "center": [x, y, z], "story": 0}]; a USDZ in its root layer's Section_grp
# (_parse_usdz); either way they name the scan's rooms (_label_words: "Dining room"). A DXF has no such label:
# OpenPlan3D's carries none (its texts are dimensions), and Polycam's names its room in a text (Poly-RoomLabels: "Other"
# in its sample), which names the room as any DXF text does. The floor's rooms whose names say the same kind, in the
# panel's languages, are listed first: never picked for the person.
ROOM_KIND_WORDS: dict[str, tuple[str, ...]] = {
    "bedroom": ("bedroom", "bed", "master", "primary", "guest", "spare", "nursery", "kids", "schlafzimmer", "kinderzimmer",
                "gastezimmer", "gaestezimmer", "chambre", "slaapkamer", "kinderkamer", "logeerkamer"),
    "bathroom": ("bathroom", "bath", "ensuite", "en suite", "powder", "washroom", "toilet", "wc", "lavatory", "shower",
                 "badezimmer", "bad", "dusche", "toilette", "salle de bain", "salle de bains", "salle d eau", "toilettes",
                 "badkamer", "douche"),
    "kitchen": ("kitchen", "kitchenette", "galley", "kuche", "kueche", "cuisine", "keuken"),
    "living room": ("living", "lounge", "great room", "family", "den", "sitting", "front room", "tv room", "wohnzimmer",
                    "wohnraum", "stube", "salon", "sejour", "woonkamer", "zitkamer", "huiskamer"),
    "dining room": ("dining", "dinette", "esszimmer", "essbereich", "salle a manger", "eetkamer"),
}
# A part of a room, named after it ("Spare Bedroom Closet", "SpareBedroomBath", "Kitchen Pantry"): for a bedroom,
# living room, kitchen or dining room label it scores below the room itself, so the plain room comes first and is the
# one suggested (review 2026-12-20).
ROOM_PART_WORDS: tuple[str, ...] = ("closet", "bath", "bathroom", "ensuite", "en suite", "wc", "toilet", "powder", "pantry",
                                    "storage", "wardrobe", "walk in", "laundry", "schrank", "ankleide", "abstellraum",
                                    "speisekammer", "placard", "dressing", "rangement", "cellier", "kast", "berging", "inloopkast",
                                    # an en-suite in German, French and Dutch (review 2026-12-20: tied with the bedroom)
                                    "bad", "badezimmer", "dusche", "salle de bain", "salle d eau", "douche", "toilette",
                                    "badkamer", "toilet")
ROOM_MAIN_KINDS = frozenset({"bedroom", "living room", "kitchen", "dining room"})


def _plain_words(name: str) -> str:
    """A name as plain lower-case words: accents and punctuation gone, "SpareBedroom" two words."""
    import unicodedata  # noqa: PLC0415
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(name or ""))
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()
    return " ".join(re.split(r"[^a-z0-9]+", s)).strip()


def _room_kinds(name: str) -> set[str]:
    words = f" {_plain_words(name)} "
    return {kind for kind, said in ROOM_KIND_WORDS.items() if any(f" {w} " in words for w in said)}


def suggest_rooms(scan_names: list, room_keys: list) -> tuple[list[str], str | None]:
    """The floor's rooms (`room_keys`) the scan's own room names (`scan_names`: "Bedroom", "Living room / Kitchen")
    point to, best first, and the one best when it is clear: the same name (2), else the kind's own word in it
    ("Spare Bedroom" for a bedroom: 1.5), else a word of that kind ("Master": 1); a part of such a room one less
    ("Spare Bedroom Closet" for a bedroom: 0.5, ROOM_PART_WORDS). ([], None) when nothing matches."""
    names = [n for part in scan_names if part for n in str(part).split(" / ")]
    plain = {_plain_words(n) for n in names}
    kinds = set().union(*(_room_kinds(n) for n in names)) if names else set()
    own = {w for k in kinds for w in ROOM_KIND_WORDS[k]}                 # "bath" is no part of a bathroom
    parts = [w for w in ROOM_PART_WORDS if w not in own] if kinds & ROOM_MAIN_KINDS else []
    scored = []
    for key in room_keys:
        p = _plain_words(key)
        if p in plain:
            score = 2.0
        elif any(f" {k} " in f" {p} " or k.replace(" ", "") in p.split() for k in kinds):
            score = 1.5
        elif kinds & _room_kinds(key):
            score = 1.0
        else:
            continue
        if score < 2.0 and any(f" {w} " in f" {p} " for w in parts):
            score -= 1.0
        scored.append((-score, key))
    scored.sort()
    best = scored[0][1] if scored and (len(scored) == 1 or scored[1][0] > scored[0][0]) else None
    return [k for _s, k in scored], best


# ── A plan lined up to another floor's rooms: a suggestion (owner, 2026-11-16) ───────────────────────────────────────
# Two floors of a house share their outside walls and little else, so far less of one floor's walls lie on the other's
# than a scan's do on its own room: the bar is lower, and the answer is only ever SHOWN in the Align editor for the
# person to check and save. On a real house's plans (2026-11-16) a floor of two rooms or more against a floor at least
# its size landed within 0.2 to 0.5 m five times in five; a single room against another floor landed in the wrong
# place with a high score, so one room is never suggested.
FIT_MIN, FIT_CLEAR = 0.35, 0.05
FIT_ROOMS = (2, 3)            # rooms the plan needs traced on it, and rooms the other floor needs


def _area(P: list) -> float:
    return abs(sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(len(P)))) / 2


def floor_rooms_m(rooms_flat: dict, floor_id: str, skip=()) -> dict[str, list]:
    """fit_to_floor's house_rooms: {name: [[x_m, y_m], ...]} of the rooms on floor_id, the names in skip left out."""
    return {n: [p[:2] for p in (g.get("points_m") or [])] for n, g in (rooms_flat or {}).items()
            if isinstance(g, dict) and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == floor_id and n not in skip}


def fit_to_floor(plan_rooms: dict[str, list], house_rooms: dict[str, list], reached: dict | None = None) -> dict[str, Any] | None:
    """Pure. Where a plan belongs over another floor's rooms, from the rooms traced on it, in the plan's own metres
    from its top-left corner ({name: [[x_m, y_m], ...]}): autoplace's answer, or None where it would be a guess.
    reached: a robot vacuum's map, by the floor it reached and the walls it saw (vacuum_import.reached_of, the same
    metres): then those place it (_place_reached), whatever rooms it has, at any turn."""
    if reached:
        theirs = [pts for pts in (house_rooms or {}).values() if isinstance(pts, list) and len(pts) >= 3]
        if len(theirs) < FIT_ROOMS[1]:
            return None
        return autoplace({"reached": reached}, house_rooms, least=REACH_MIN, clear=FIT_CLEAR)
    mine = [[list(p[:2]) for p in pts] for pts in (plan_rooms or {}).values() if isinstance(pts, list) and len(pts) >= 3]
    theirs = [pts for pts in (house_rooms or {}).values() if isinstance(pts, list) and len(pts) >= 3]
    if len(mine) < FIT_ROOMS[0] or len(theirs) < FIT_ROOMS[1] or sum(map(_area, theirs)) < sum(map(_area, mine)):
        return None
    walls = [[pts[i - 1], pts[i]] for pts in mine for i in range(len(pts))]
    return autoplace({"walls": walls, "rooms": []}, house_rooms, None, least=FIT_MIN, clear=FIT_CLEAR)


def autoplace(frame: dict[str, Any], house_rooms: dict[str, list], openings: list | None = None,
              least: float | None = None, clear: float | None = None, room: str | list[str] | None = None,
              said: dict | None = None) -> dict[str, Any] | None:
    """Where a scan (plan_frame's) belongs among a floor's drawn rooms ({name: [[x_m, y_m], ...]}), or None when it
    fits nowhere well, or as well in two places. {origin_x_m, origin_y_m, rotation_rad: the plan's placement; score:
    the share of its walls on drawn edges; room: the room it lies in, when it lies in one; fits_both_ways: its outline
    fits as well turned round (a plain rectangle), so its doors may be on the wrong walls; size_scan_m / size_room_m:
    the scan's own width and depth and that room's, the scan's turned to match}. `openings`: the house's drawn doors
    and windows on this floor ([[a_m, b_m], ...], Live Aboard's), which settle which way round where they exist.
    frame["reached"]: a robot vacuum's map by its reached floor and walls instead (_place_reached). `room`: the
    drawn room the person picked for the scan: it goes there alone, whatever the sizes (_place_picked), its outline
    the scan's one room, else the box round its walls; None when that room isn't among house_rooms, or the scan is of
    several rooms (one_room). A list of rooms: the rooms the scan covers together (an open-plan living room and kitchen),
    the scan over them together (a spot is in them when it is in one), the answer's `rooms` naming them and its `room`
    None; None when one isn't among house_rooms. Unpicked, rooms that touch are tried together too (_unions).
    `said`: a dict that gets near_tie, the rooms that fit about as well (none named for a
    scan of several rooms), when that is why the answer is None: the person is asked which room it is
    (ws_maps_scan_create), never told a guess."""
    walls = [(tuple(a), tuple(b)) for a, b in frame.get("walls") or [] if math.dist(a, b) > 0.05]
    rooms = {n: [tuple(p[:2]) for p in pts] for n, pts in (house_rooms or {}).items() if isinstance(pts, list) and len(pts) >= 3}
    if frame.get("reached") and rooms:
        return _place_reached(frame["reached"], rooms, REACH_MIN if least is None else least, FIT_CLEAR if clear is None else clear)
    if len(walls) < 3 or not rooms:
        return None
    if room is not None:
        names = [room] if isinstance(room, str) else list(dict.fromkeys(room))
        if not names or any(n not in rooms for n in names) or (len(names) == 1 and not one_room(frame)):
            return None
        one = [r["points_m"] for r in frame.get("rooms") or [] if len(r.get("points_m") or []) >= 3]
        if len(names) == 1:
            S = [tuple(p[:2]) for p in one[0]] if one else _walls_box(walls)
            return _place_picked(S, names[0], rooms[names[0]], frame, openings)
        # Several rooms picked: the scan's outline (its rooms' together, where it holds several) laid over theirs together
        # (side by side, or a whole floor's on several plans: the upload says which may be picked together).
        S = union_outline(one) if len(one) > 1 else [tuple(p[:2]) for p in one[0]] if one else None
        got = _place_picked(S or _walls_box(walls), None, [rooms[n] for n in names], frame, openings, several=True)
        if got is not None:
            got["room"], got["rooms"] = None, names
        return got
    # One closed room in the scan: laid over each drawn room of about its size, scored by how much of the two cover
    # each other. (Walls on drawn edges alone let a small room slide along a neighbour's long wall: on a real house's
    # outlines that placed 10 of 21 right; this places it in its room or not at all.)
    one = [r["points_m"] for r in frame.get("rooms") or [] if len(r.get("points_m") or []) >= 3]
    if len(one) == 1:
        return _place_room([tuple(p[:2]) for p in one[0]], rooms, frame, openings, said)
    drawn = [(pts[i - 1], pts[i]) for pts in rooms.values() for i in range(len(pts))]
    edge_pts = _samples(drawn, PLACE_CELL_M)
    coarse, fine = _stamp(edge_pts, PLACE_NEAR_M[0]), _stamp(edge_pts, PLACE_NEAR_M[1])
    pts = _samples(walls, 0.2)
    if len(pts) > PLACE_MAX_SAMPLES:
        pts = pts[::len(pts) // PLACE_MAX_SAMPLES + 1]
    door_pts = [((o["a_m"][0] + o["b_m"][0]) / 2, (o["a_m"][1] + o["b_m"][1]) / 2) for o in frame.get("openings") or []]
    door_near = _stamp([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in (openings or [])], 0.6) if openings and door_pts else None
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    box = lambda P: ((min(p[0] for p in P) + max(p[0] for p in P)) / 2, (min(p[1] for p in P) + max(p[1] for p in P)) / 2)  # noqa: E731
    anchors = [box(P) for P in rooms.values()] + [box([p for P in rooms.values() for p in P])]

    def score(k: int, tx: float, ty: float, cells: set, of: list) -> float:
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[k]
        hit = 0
        for x, y in of:
            dx, dy = x - cx, y - cy
            if (int(round((cx + dx * c - dy * s + tx) / PLACE_CELL_M)), int(round((cy + dx * s + dy * c + ty) / PLACE_CELL_M))) in cells:
                hit += 1
        return hit / len(of)

    found: list[tuple[float, int, float, float]] = []
    for k in range(4):
        for ax, ay in anchors:
            tx, ty = ax - cx, ay - cy
            best = score(k, tx, ty, coarse, pts)
            for cells, steps in ((coarse, (0.6, 0.3, 0.1)), (fine, (0.1, 0.05))):
                best = score(k, tx, ty, cells, pts)
                for st in steps:
                    moved = True
                    while moved:
                        moved = False
                        for dx, dy in ((st, 0), (-st, 0), (0, st), (0, -st)):
                            v = score(k, tx + dx, ty + dy, cells, pts)
                            if v > best + 1e-9:
                                best, tx, ty, moved = v, tx + dx, ty + dy, True
            found.append((best, k, round(tx, 2), round(ty, 2)))
    found.sort(reverse=True)
    top = found[0]
    if top[0] < (PLACE_MIN if least is None else least):
        return None
    same_spot = lambda a, b: math.hypot(a[2] - b[2], a[3] - b[3]) <= 0.5  # noqa: E731
    elsewhere = next((f for f in found[1:] if not same_spot(f, top)), None)
    if elsewhere and elsewhere[0] > top[0] - (PLACE_CLEAR if clear is None else clear):
        if said is not None:
            said["near_tie"] = []                          # which rooms: a floor's walls, not one room's outline
        return None                                        # as good a fit somewhere else: two rooms alike
    turns = [f for f in found if same_spot(f, top) and f[1] != top[1] and f[0] >= top[0] - PLACE_TIE]
    both = bool(turns)
    if both and door_near is not None:                     # the doors and windows say which way round
        ranked = sorted([top, *turns], key=lambda f: score(f[1], f[2], f[3], door_near, door_pts), reverse=True)
        if score(ranked[0][1], ranked[0][2], ranked[0][3], door_near, door_pts) > score(ranked[1][1], ranked[1][2], ranked[1][3], door_near, door_pts) + 1e-9:
            top, both = ranked[0], False
    _best, k, tx, ty = top
    c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[k]
    put = lambda x, y: (cx + (x - cx) * c - (y - cy) * s + tx, cy + (x - cx) * s + (y - cy) * c + ty)  # noqa: E731
    ox, oy = put(0.0, 0.0)
    mx, my = put(cx, cy)
    inside = [n for n, P in rooms.items() if _inside([mx, my], [list(p) for p in P])]
    wx = max(p[0] for p in pts) - min(p[0] for p in pts)
    wy = max(p[1] for p in pts) - min(p[1] for p in pts)
    out: dict[str, Any] = {"origin_x_m": round(ox, 3), "origin_y_m": round(oy, 3), "rotation_rad": round(k * math.pi / 2, 6),
                           "score": round(top[0], 2), "room": inside[0] if len(inside) == 1 else None, "fits_both_ways": both,
                           "size_scan_m": [round(wy if k % 2 else wx, 2), round(wx if k % 2 else wy, 2)]}
    if out["room"]:
        P = rooms[out["room"]]
        out["size_room_m"] = [round(max(p[0] for p in P) - min(p[0] for p in P), 2), round(max(p[1] for p in P) - min(p[1] for p in P), 2)]
    return out


# ── A robot vacuum's map lined up by the floor it reached (the owner's P10, 2026-11-27) ─────────────────────────────
# The owner's robot had mapped his main floor without saving the map, so its map had no rooms to fit by (fit_to_floor
# needs two): only the floor it reached and the walls its lidar saw. Laid over the floor's rooms in the right place,
# nearly all of that floor lies in a room (a hall drawn as no room is the rest) and its walls lie along the rooms'
# edges. So each place is scored by both: the share of its reached floor inside a room, and its walls' nearness to a
# drawn edge (a chamfer: 1 on an edge, falling to 0 REACH_NEAR away), averaged. The robot's frame is any turn of the
# plan's, so the first guesses are the turn that lines its walls up with the rooms' edges and its quarter turns, each
# then turned up to REACH_SWEEP[0] either way. Its picture is y down as the plan is (its calibration turned the robot's
# y-up frame round), so a fit needs no mirror; the mirror is tried only to say when a map fits better mirrored, which
# would mean a frame read the wrong way round. Like autoplace it only answers, and None where it would be a guess.
REACH_MIN = 0.5               # the score the best place needs
REACH_NEAR = (0.5, 0.3)       # a wall sample's credit falls to 0 this far from a drawn edge: to search, then to score
REACH_SWEEP = (math.radians(2.5), math.radians(0.25))   # the turn tried either side of the first guess, in these steps
REACH_COARSE = 300            # samples of each kind in the first search
REACH_KEEP = 5                # places taken from the first search to the second
REFIT_TURN = math.radians(10)  # how far reach_refit turns a placed map, either way


def _fill(polys: list) -> set[tuple[int, int]]:
    """The PLACE_CELL_M cells whose centre is inside any of the polygons (even-odd, by rows)."""
    out: set[tuple[int, int]] = set()
    for P in polys:
        ys = [p[1] for p in P]
        for j in range(int(math.floor(min(ys) / PLACE_CELL_M)), int(math.ceil(max(ys) / PLACE_CELL_M)) + 1):
            yc = j * PLACE_CELL_M
            xs = sorted(a[0] + (yc - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                        for a, b in zip(P[-1:] + P[:-1], P) if (a[1] > yc) != (b[1] > yc))
            for x0, x1 in zip(xs[::2], xs[1::2]):
                out.update((i, j) for i in range(int(math.ceil(x0 / PLACE_CELL_M)), int(math.floor(x1 / PLACE_CELL_M)) + 1))
    return out


# The drawn rooms a placed scan covers (2026-12-27: a scan of a place stands as one over every room it covers): a room
# is covered when this share of it lies inside the scan's rooms where they stand now. THE one rule, asked by a whole
# floor's correction (scan_correct._rooms_under) and by the place's model (scan_history: the rooms it covers, worked out
# from where it stands, never frozen at its upload). More than half (a scan that reaches half way into a neighbour
# doesn't cover it), with room for a room traced to its walls' middles while the scan's outline runs along their faces.
ROOM_COVERED = 0.6


def rooms_covered(laid: list, drawn: dict[str, list]) -> list[str]:
    """Pure (every room of `drawn` drawn on a 10 cm grid: run it off the event loop). The rooms of `drawn` ({name:
    outline in house metres}) at least ROOM_COVERED inside the scan's outlines `laid` (each apart: what they cover
    together is their cells together, no outline drawn round them), in `drawn`'s order."""
    cells = _fill([P for P in laid if len(P) >= 3])
    out = []
    for n, pts in drawn.items():
        mine = _fill([pts]) if len(pts) >= 3 else set()
        if mine and len(mine & cells) >= ROOM_COVERED * len(mine):
            out.append(n)
    return out


def _stamp_near(points: list[tuple[float, float]], near_m: float) -> dict[tuple[int, int], float]:
    """_stamp with a nearness: each cell within near_m of a point, 1 on it falling to 0 at near_m."""
    r = int(round(near_m / PLACE_CELL_M))
    disc = [(i, j, 1.0 - math.hypot(i, j) * PLACE_CELL_M / near_m) for i in range(-r, r + 1) for j in range(-r, r + 1)
            if i * i + j * j <= r * r]
    out: dict[tuple[int, int], float] = {}
    for x, y in points:
        cx, cy = int(round(x / PLACE_CELL_M)), int(round(y / PLACE_CELL_M))
        for i, j, v in disc:
            if v > out.get((cx + i, cy + j), 0.0):
                out[(cx + i, cy + j)] = v
    return out


class _Reach:
    """A floor's rooms as the reached-floor fit scores a robot map against them."""

    def __init__(self, rooms: dict[str, list]) -> None:
        polys = list(rooms.values())
        self.inside = _fill(polys)
        drawn = [(P[i - 1], P[i]) for P in polys for i in range(len(P))]
        pts = _samples(drawn, PLACE_CELL_M)
        self.near = [_stamp_near(pts, n) for n in REACH_NEAR]
        self.turn = _main_turn(drawn)
        box = lambda P: ((min(p[0] for p in P) + max(p[0] for p in P)) / 2, (min(p[1] for p in P) + max(p[1] for p in P)) / 2)  # noqa: E731
        self.anchors = [box(P) for P in polys] + [box([p for P in polys for p in P])]

    def score(self, floor: list, walls: list, tx: float, ty: float, near: dict) -> tuple[float, float, float]:
        """(score, share of the floor samples in a room, the walls' mean nearness), slid by tx, ty."""
        ux, uy = tx / PLACE_CELL_M, ty / PLACE_CELL_M
        a = sum(1 for x, y in floor if (int(round(x / PLACE_CELL_M + ux)), int(round(y / PLACE_CELL_M + uy))) in self.inside) / len(floor)
        b = sum(near.get((int(round(x / PLACE_CELL_M + ux)), int(round(y / PLACE_CELL_M + uy))), 0.0) for x, y in walls) / len(walls)
        return (a + b) / 2, a, b

    def climb(self, floor: list, walls: list, tx: float, ty: float, near: dict, steps: tuple) -> tuple[float, float, float]:
        """Slid a step at a time while the score grows: (score, tx, ty)."""
        best = self.score(floor, walls, tx, ty, near)[0]
        for st in steps:
            moved = True
            while moved:
                moved = False
                for dx, dy in ((st, 0), (-st, 0), (0, st), (0, -st)):
                    v = self.score(floor, walls, tx + dx, ty + dy, near)[0]
                    if v > best + 1e-9:
                        best, tx, ty, moved = v, tx + dx, ty + dy, True
        return best, tx, ty

    def sweep(self, floor: list, walls: list, turned, th0: float, tx: float, ty: float, half: float,
              step: float, near: dict) -> tuple[float, float, float, float]:
        """Slid at th0, then turned from it out to half either way, the slide followed along: (score, th, tx, ty), the
        best."""
        v, tx, ty = self.climb(turned(floor, th0), turned(walls, th0), tx, ty, near, (0.2, 0.1, 0.05))
        best = (v, th0, tx, ty)
        for sgn in (1, -1):
            bx, by = tx, ty
            for i in range(1, int(round(half / step)) + 1):
                th = th0 + sgn * i * step
                v, bx, by = self.climb(turned(floor, th), turned(walls, th), bx, by, near, (0.2, 0.1, 0.05))
                if v > best[0] + 1e-9:
                    best = (v, th, bx, by)
        return best


def _turner(cx: float, cy: float, mirror: bool = False):
    """Points turned by th about (cx, cy), first mirrored top to bottom about it when mirror."""
    def turned(pts: list, th: float) -> list[tuple[float, float]]:
        c, s = math.cos(th), math.sin(th)
        return [(cx + (x - cx) * c - ((cy - y) if mirror else (y - cy)) * s,
                 cy + (x - cx) * s + ((cy - y) if mirror else (y - cy)) * c) for x, y in pts]
    return turned


def _reached_samples(reached: dict) -> tuple[list, list] | None:
    floor = [(float(p[0]), float(p[1])) for p in reached.get("floor") or []]
    walls = [(float(p[0]), float(p[1])) for p in reached.get("walls") or []]
    return (floor, walls) if len(floor) >= 12 and len(walls) >= 12 else None


def _place_reached(reached: dict, rooms: dict[str, list], least: float, clear: float) -> dict[str, Any] | None:
    """autoplace for a robot vacuum's map by its reached floor (reached["floor"], samples in the picture's metres from
    its top-left, y down), its walls (reached["walls"]) and, for the first guess at its turn, its outline's edges
    (reached["edges"]). {origin_x_m, origin_y_m, rotation_rad: the picture's placement, as fit_to_floor's; score;
    inside: the share of its floor in a room; walls: its walls' mean nearness to a drawn edge; mirrored: True only
    when it fits clearly better mirrored (then world = R(rotation)·(x, −y) + origin, a frame read the wrong way round:
    never linked); room None, fits_both_ways False}, or None: no clear best place, or none good enough."""
    got = _reached_samples(reached)
    if not got:
        return None
    floor, walls = got
    fl = _Reach(rooms)
    cx, cy = sum(p[0] for p in floor) / len(floor), sum(p[1] for p in floor) / len(floor)
    t_r = _main_turn(reached.get("edges") or [])
    sub_f, sub_w = floor[::len(floor) // REACH_COARSE + 1], walls[::len(walls) // REACH_COARSE + 1]
    # First: from each room's middle and the floor's, at each first-guess turn, mirrored or not, slid on the coarse
    # nearness and the thinned samples.
    found: list[tuple[float, bool, int, float, float, float]] = []
    for mirror in (False, True):
        turned = _turner(cx, cy, mirror)
        for k in range(4):
            th = (-t_r if mirror else t_r) - fl.turn + k * math.pi / 2
            f, w = turned(sub_f, th), turned(sub_w, th)
            for ax, ay in fl.anchors:
                v, tx, ty = fl.climb(f, w, ax - cx, ay - cy, fl.near[0], (0.8, 0.4, 0.2))
                found.append((v, mirror, k, th, tx, ty))
    found.sort(key=lambda f: -f[0])
    if not found or found[0][0] < least:
        return None
    same = lambda a, b: a[1] == b[1] and a[2] == b[2] and math.hypot(a[4] - b[4], a[5] - b[5]) <= 0.5  # noqa: E731
    picked: list = []
    for f in found:
        if not any(same(f, g) for g in picked):
            picked.append(f)
        if len(picked) == REACH_KEEP:
            break
    # Then the best few places slid again on every sample and the close nearness.
    fine = []
    for _v, mirror, k, th, tx, ty in picked:
        turned = _turner(cx, cy, mirror)
        v, tx, ty = fl.climb(turned(floor, th), turned(walls, th), tx, ty, fl.near[1], (0.2, 0.1, 0.05))
        fine.append((v, mirror, k, th, tx, ty))
    fine.sort(key=lambda f: -f[0])
    flat = [f for f in fine if not f[1]]
    mirrored = [f for f in fine if f[1]]
    top = flat[0] if flat else None
    if top is None or (mirrored and mirrored[0][0] > top[0] + clear):
        top, mirror = mirrored[0], True                   # it fits clearly better mirrored: said, never linked
    else:
        mirror = False
    other = next((f for f in fine if f[1] == mirror and not same(f, top)), None)
    if top[0] < least or (other and other[0] > top[0] - clear):
        return None                                       # as good a fit somewhere else, or turned another way
    turned = _turner(cx, cy, mirror)
    _v, th, tx, ty = fl.sweep(floor, walls, turned, top[3], top[4], top[5], REACH_SWEEP[0], REACH_SWEEP[1], fl.near[1])
    f, w = turned(floor, th), turned(walls, th)
    _v, tx, ty = fl.climb(f, w, tx, ty, fl.near[1], (0.05, 0.025))
    score, inside, near = fl.score(f, w, tx, ty, fl.near[1])
    c, s = math.cos(th), math.sin(th)
    oy0 = 2 * cy if mirror else 0.0                       # the picture's (0, 0), mirrored about the middle first
    ox, oy = cx - cx * c - (oy0 - cy) * s + tx, cy - cx * s + (oy0 - cy) * c + ty
    return {"origin_x_m": round(ox, 3), "origin_y_m": round(oy, 3), "rotation_rad": round(th % (2 * math.pi), 6),
            "score": round(score, 3), "inside": round(inside, 3), "walls": round(near, 3), "mirrored": mirror,
            "room": None, "fits_both_ways": False}


def reach_refit(reached: dict, house_rooms: dict[str, list]) -> dict[str, Any] | None:
    """Pure. A robot map already placed (reached as _place_reached takes it, in world metres through its link): its
    score where it is, and where near there it fits best, turned up to REFIT_TURN either way and slid. {here: the
    score where it is, score: the best near there, moved_m: how far that best place moves the map's farthest reached
    corner, turn_rad}, or None with too little of it to go on. A map the robot made again in another frame scores
    low where its link puts it, or fits better a turn or a slide away."""
    got = _reached_samples(reached)
    rooms = {n: [tuple(p[:2]) for p in pts] for n, pts in (house_rooms or {}).items() if isinstance(pts, list) and len(pts) >= 3}
    if not got or not rooms:
        return None
    floor, walls = got
    fl = _Reach(rooms)
    cx, cy = sum(p[0] for p in floor) / len(floor), sum(p[1] for p in floor) / len(floor)
    turned = _turner(cx, cy)
    here = fl.score(floor, walls, 0.0, 0.0, fl.near[1])[0]
    sub_f, sub_w = floor[::len(floor) // REACH_COARSE + 1], walls[::len(walls) // REACH_COARSE + 1]
    _v, th, tx, ty = fl.sweep(sub_f, sub_w, turned, 0.0, 0.0, 0.0, REFIT_TURN, math.radians(1), fl.near[0])
    _v, th, tx, ty = fl.sweep(floor, walls, turned, th, tx, ty, math.radians(1), REACH_SWEEP[1], fl.near[1])
    best = fl.score(turned(floor, th), turned(walls, th), tx, ty, fl.near[1])[0]
    if best <= here + 1e-9:
        th, tx, ty, best = 0.0, 0.0, 0.0, here
    xs, ys = [p[0] for p in floor], [p[1] for p in floor]
    corners = [(x, y) for x in (min(xs), max(xs)) for y in (min(ys), max(ys))]
    moved = max(math.dist(p, (q[0] + tx, q[1] + ty)) for p, q in zip(corners, turned(corners, th)))
    return {"here": round(here, 3), "score": round(best, 3), "moved_m": round(moved, 2), "turn_rad": round(th, 4)}
