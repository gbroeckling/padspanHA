# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Cleaning presets: "Full house" and named groups of PadSpan's rooms (robot_driver_plan §14, §16; robot contracts
§2.2, §7, §20 and §24).

The owner, 2026-11-27: the robot's card at the Atlas's lower right offers "Full house" and the groups an
administrator sets up on the robot's card ("Kitchen + dining", "Main floor"); anyone at the screen starts one, after a
confirm (ws_robot_atlas.py). Full house is never stored: it is the robot's own whole clean.

A group holds one of two things (contracts §20.1); the card's editor writes the first while the robot's map has rooms
of its own, else the second:
  - "segments": the robot's own rooms, by its ids; cleaned as they are (RobotDriver.clean_rooms), refused
    preset_stale once one is gone from the robot's map, or (saved since 2026-12-06, with each room's name and floor
    as the robot had them: room_changed) once one is another room under that id: a split, a join, or a new map
    that numbers its rooms the same (brief 2026-12-05 item 7);
  - "rooms": PadSpan's own rooms on the floor the robot's map is linked onto, so it outlives a robot that makes its map
    again. They clean as the robot's own rooms when every one of them has one (the robot room the link's import
    matched to it, link.room_match, else the robot room of the same name); else as zones (RobotDriver.clean_zones):
    each room's outline taken into the robot's map frame through the link (its to_m turned round), kept
    ZONE_MARGIN_M clear of the neighbouring rooms, and covered by 1 to ZONE_RECTS rectangles. Plan §16: zones from
    PadSpan's rooms reached the right room on the owner's P10 three times out of three, on a map with no rooms of its
    own (map_count 0).
A zone clean depends on the robot's map frame, so ws_robot_atlas checks the robot's map first.

A robot through Home Assistant that cleans neither its own rooms nor zones from PadSpan, but whose integration has
Home Assistant's own room cleaning (RobotDriver.can_areas; the owner, 2026-12-01: "make sure my logic and feature set
transfers to all supported robovacs"), cleans a "rooms" preset as Home Assistant's areas of those names (plan_areas):
PadSpan's rooms are Home Assistant's areas by name, so no floor need be linked. Its choices are every PadSpan room
that is an area one of the robot's rooms is tied to in Home Assistant (area_rooms; brief 2026-12-05 item 3), and the
ties the robot's card proposes for its rooms not tied yet are area_ties' (written by ws_robot_areas.py, add_ties).

Pure: nothing here reads a robot, Home Assistant or the network.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import voluptuous as vol

from . import vacuum_import as vi
from . import vacuum_run as vr
from .presence_rules import place_name
from .robot_ha import AREA_NOT_MAPPED, _room_poly
from .subzones import _in_poly, _seg_dist

PRESETS_MAX = 12                 # presets kept (vacuum_robot_set's schema)
PRESET_ROOMS_MAX = 40            # rooms in one preset
PRESET_NAME_MAX = 40
PRESET_ID = re.compile(r"^p_[0-9a-f]{6}$")
ROOM_ID = "room:"                # a room button's id: ROOM_ID + its key, quoted (room_presets); never stored
ROOM_ID_MAX = 200                # the id robot_vacuum_clean takes (ws_common.NAME_MAX)
ZONE_MARGIN_M = 0.15             # a zone keeps this clear of a neighbouring room (plan §16: "pulled in 150 mm")
ZONE_RECTS = 3                   # rectangles one room is covered by, at most
ZONE_MIN_SIDE_M = 0.3            # a rectangle narrower than this is no room for the robot
ZONE_GRID_M = 0.05               # the grid a room is covered on, in the robot's frame
ZONE_GRID_CELLS = 20000          # a bigger room gets a coarser grid
ZONE_LEFT_M2 = 0.25              # no further rectangle once less than this is left uncovered,
ZONE_LEFT_SHARE = 0.1            # or less than this share of the room
ROOM_AREA_SHARE = 0.25           # a saved robot room whose floor now differs by more than this share of it,
ROOM_AREA_M2 = 0.5               # and by more than this, is another room (room_changed)


# ── the stored presets (robot.presets) ──────────────────────────────────────

def _new_id(taken: set[str]) -> str:
    while True:
        pid = f"p_{os.urandom(3).hex()}"
        if pid not in taken:
            return pid


def one_kind(preset: dict) -> dict:
    """vacuum_robot_set's schema: a preset holds its segments or its rooms, never both, never neither."""
    if ("segments" in preset) == ("rooms" in preset):
        raise vol.Invalid("a preset holds either the robovac's rooms (segments) or PadSpan's rooms (rooms)")
    return preset


def area_m2(v: Any) -> float | None:
    """A robot room's floor as stored and compared: m² to 0.01, or None (not a finite number of 0 or more)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        return None
    return round(float(v), 2)


def normalise(presets: list[dict]) -> list[dict]:
    """What vacuum_robot_set stores of the list it was sent (its schema bounds it): each {id, name} with its segments
    [{id, name}] or its rooms [names], the id kept when it is one of ours and not given twice, else a new one; the name
    and the rooms trimmed; each segment and each room once. A segment sent with "area" (the card's editor, since
    2026-12-06: the robot room's floor in m² as its map gave it, None where it gives none) keeps it, so a start holds
    the room to its name and floor then (room_changed); one sent without (saved before) stays without."""
    out: list[dict] = []
    taken: set[str] = set()
    for p in presets:
        pid = str(p.get("id") or "")
        if not PRESET_ID.match(pid) or pid in taken:
            pid = _new_id(taken)
        taken.add(pid)
        name = str(p["name"])
        one = {"id": pid, "name": (name.strip() or name)[:PRESET_NAME_MAX]}
        if "segments" in p:
            segs = {str(s["id"]): {"id": str(s["id"]), "name": str(s.get("name") or ""),
                                   **({"area": area_m2(s["area"])} if "area" in s else {})} for s in p["segments"]}
            one["segments"] = list(segs.values())[:PRESET_ROOMS_MAX]
        else:
            one["rooms"] = list(dict.fromkeys(str(r).strip() or str(r) for r in p["rooms"]))[:PRESET_ROOMS_MAX]
        out.append(one)
    return out


def _kind_ok(p: Any) -> bool:
    if not isinstance(p, dict) or not isinstance(p.get("id"), str):
        return False
    return isinstance(p.get("segments"), list) != isinstance(p.get("rooms"), list)


def stored(vs: vi.VacuumStore) -> list[dict]:
    """The presets an administrator saved, as saved; [] when none."""
    got = (vs.data.get("robot") or {}).get("presets")
    return [p for p in got if _kind_ok(p)] if isinstance(got, list) else []


def size(preset: dict) -> int:
    """How many rooms a preset cleans: its segments, or its PadSpan rooms (the Atlas answer's `rooms`)."""
    return len(preset.get("segments") or preset.get("rooms") or [])


def find(vs: vi.VacuumStore, preset_id: str) -> dict | None:
    """A stored preset by its id; a room button's id (ROOM_ID): the room the Atlas started last, while it is the one
    asked for (in memory, for the clean's progress: robot_progress.py)."""
    got = next((p for p in stored(vs) if p["id"] == preset_id), None)
    if got is None and str(preset_id).startswith(ROOM_ID):
        kept = getattr(vs, "_room_started", None)
        return kept if isinstance(kept, dict) and kept.get("id") == preset_id else None
    return got


# ── the robot's floor and its rooms ─────────────────────────────────────────

def link_floor(lk: Any) -> str | None:
    """The floor the robot's map is linked onto, when the link can carry a preset (its map, its floor and a to_m of six
    numbers); else None."""
    if isinstance(lk, dict) and lk.get("map_id") and lk.get("floor_id") and isinstance(lk.get("to_m"), list) \
            and len(lk["to_m"]) == 6:
        return str(lk["floor_id"])
    return None


def floor_rooms(rooms_flat: dict, floor_id: str | None) -> dict[str, dict]:
    """PadSpan's rooms on that floor that have an outline (subzones.room_at's floor rule)."""
    out: dict[str, dict] = {}
    for name, g in (rooms_flat or {}).items():
        if not floor_id or not isinstance(g, dict) or str(g.get("floor_id") or "") != floor_id:
            continue
        try:
            if _room_poly(g):
                out[str(name)] = g
        except (KeyError, TypeError, ValueError):
            continue
    return out


def segment_rooms(segments: list[dict] | None, lk: Any, rooms_flat: dict, key=str, *, same_map: bool = True,
                  current: bool = True) -> list[dict]:
    """Each of the robot's own rooms with the PadSpan room it is (contracts §5.7 `segments`): the one the link's import
    matched it to (link.room_match, joined on key(id): RobotDriver.segment_key), else the PadSpan room of the same
    name on the link's floor, else "". current (the robot's rooms as it has them now): a match counts only while it
    still describes the same robot room, made on the map the robot shows now (same_map: RobotDriver.links_map_now)
    and under the name the robot gives that room now (the match's robot_name; a room with no name is "Room <id>", as
    the import names it): rooms renumbered or another of its maps never take another room's match (review
    2026-12-03). Not current (a saved preset's rooms, as saved): the match as it is. A room's "area" (its floor,
    where the robot's rooms have one: vacuum_run.segments_of) goes along, for the card's editor and room_changed."""
    here = floor_rooms(rooms_flat, link_floor(lk))
    by_name = {n.strip().lower(): n for n in here}
    matched: dict[str, tuple[str, str]] = {}
    for m in ((lk or {}).get("room_match") or []) if isinstance(lk, dict) and same_map else []:
        room = str(m.get("room") or "") if isinstance(m, dict) else ""
        if room in here:
            matched[str(m.get("segment_id"))] = (room, str(m.get("robot_name") or "").strip().casefold())
    out = []
    for s in segments or []:
        if not isinstance(s, dict) or s.get("id") in (None, ""):
            continue
        sid, name = str(s["id"]), str(s.get("name") or "")
        m = matched.get(key(sid))
        if m and current and m[1] != (name.strip() or f"Room {key(sid)}").casefold():
            m = None
        out.append({"id": sid, "name": name, "room": (m[0] if m else "") or by_name.get(name.strip().lower(), ""),
                    **({"area": s["area"]} if "area" in s else {})})
    return out


def can_zones(drv: vr.RobotDriver | None, lk: Any) -> bool:
    """Zones from PadSpan's rooms: a robot that cleans zones, and a link onto a floor in the units it cleans them in."""
    return bool(drv is not None and link_floor(lk) and drv.can_zones() and lk.get("format") in drv.frames)


def status_block(drv: vr.RobotDriver | None, vs: vi.VacuumStore, lk: Any) -> dict[str, Any]:
    """The status's `presets` (contracts §5.7, §20.2): Full house offered (can_start), the robot's own rooms cleaned from
    here (can_rooms), zones from PadSpan's rooms (can_zones), and the presets saved. drv None: no robot, nothing
    offered. Reads nothing."""
    return {"can_start": bool(drv is not None and drv.can_start()), "can_rooms": bool(drv is not None and drv.can_rooms()),
            "can_zones": can_zones(drv, lk), "can_areas": bool(drv is not None and drv.can_areas()), "list": stored(vs)}


def zone_rooms(lk: Any, rooms_flat: dict) -> list[str]:
    """The status's `zone_rooms` (contracts §20.2): PadSpan's rooms on the linked floor, a "rooms" preset's choices."""
    return list(floor_rooms(rooms_flat, link_floor(lk)))


def listed(preset: dict, drv: vr.RobotDriver, lk: Any) -> bool:
    """A preset the Atlas offers now (contracts §20.3): its segments, where the robot cleans its own rooms; its rooms,
    on a linked floor, where it cleans zones or its own rooms (matched when it starts). Reads nothing."""
    if "segments" in preset:
        return drv.can_rooms()
    return bool(drv.can_areas() or link_floor(lk) and (can_zones(drv, lk) or drv.can_rooms()))


# ── the Atlas's room buttons (the owner, 2026-12-03: "Card lists every room itself") ──

def _room(kind: str, parts: tuple, name: str, holds: dict) -> dict:
    """One room button: its id is ROOM_ID, its kind ("s" the robot's own room, "z" a zone room, "a" an area), then
    every part that names it, each quoted (safe in a data- attribute), so a press is checked against all of them. Too
    long for the command (ROOM_ID_MAX: a long name in another script grows nine-fold quoted): "#" and a hash of the
    same parts instead, checked as exactly."""
    rid = ROOM_ID + kind + ":" + ":".join(quote(str(x), safe="") for x in parts)
    if len(rid) > ROOM_ID_MAX:
        digest = hashlib.sha256("\x00".join(str(x) for x in parts).encode("utf-8")).hexdigest()
        rid = ROOM_ID + kind + ":#" + digest[:32]
    return {"id": rid, "name": name, **holds}


def room_presets(segments: list[dict] | None, lk: Any, rooms_flat: dict, *, can_rooms: bool, can_zones: bool,
                 areas: list[dict] | None, scope: str = "", mapping: dict | None | bool = False) -> list[dict]:
    """One unstored one-room preset for each room the robot cleans from here: the same choices, by the same names, as
    the robot card's preset editor offers (views/robovac_works.js presetsPart), so one rule serves both. While the
    robot cleans its own rooms (can_rooms) and its map has some (segments, as segment_rooms answers): each, by the
    PadSpan room it is, else its own name, and left out with neither; two of one name each with its own name (or its
    id) after it, "Den (Den 2)", as the editor shows them; its id holds its map (scope: RobotDriver.segments_map,
    where its ids are per map), its id, its own name and that label. Else PadSpan's rooms on the linked floor where it
    cleans zones (can_zones: robot_presets.can_zones), else, through Home Assistant's own room cleaning (areas: Home
    Assistant's areas, None when not that way), PadSpan's rooms that are areas one of the robot's rooms is tied to
    there (mapping: robot_ha.Registry.area_mapping, area_rooms); their id holds the kind and the room.
    A press is refused unless its id is still one of these (ws_robot_atlas._room_now): a robot room renumbered or
    renamed, another of its maps, or another kind never cleans a room other than the one the button named. Each
    {"id", "name"} with "segments" [{id, name}] or "rooms" [name], as a stored preset holds them, sorted by name
    (case-insensitive). []: none. Pure."""
    if can_rooms and segments:
        named = [(s, str(s.get("room") or "").strip() or str(s.get("name") or "").strip()) for s in segments]
        named = [(s, n) for s, n in named if n]
        seen = Counter(n.casefold() for _s, n in named)
        labels = []
        for s, label in named:
            own = str(s.get("name") or "").strip()
            labels.append(f"{label} ({own if own and own.casefold() != label.casefold() else s['id']})"
                          if seen[label.casefold()] > 1 else label)
        # Two robot rooms of one name in one room ("Den (Den 2)" twice): their ids instead, "Den (5)" / "Den (6)".
        again = Counter(x.casefold() for x in labels)
        out = []
        for (s, base), label in zip(named, labels):
            if again[label.casefold()] > 1:
                label = f"{base} ({s['id']})"
            own = str(s.get("name") or "").strip()
            # padspan_rooms: the PadSpan room the button was labelled with, by the same rule (segment_rooms, current),
            # for the Beacon program's rooms and the clean's progress: one source with the button.
            out.append(_room("s", (scope, s["id"], own, label), label,
                             {"segments": [{"id": str(s["id"]), "name": str(s.get("name") or "")}],
                              "padspan_rooms": [str(s["room"])] if s.get("room") else []}))
    elif can_zones:
        out = [_room("z", (n,), n, {"rooms": [n]}) for n in zone_rooms(lk, rooms_flat)]
    elif areas is not None:
        out = [_room("a", (n,), n, {"rooms": [n]}) for n in area_rooms(rooms_flat, areas, mapping)]
    else:
        out = []
    return sorted(out, key=lambda r: (r["name"].casefold(), r["id"]))


PICKED = "rooms"                 # robot_vacuum_clean's preset_id for the rooms picked on the card, with room_ids


def picked(rooms: list[dict]) -> dict:
    """One clean of the room buttons picked on the card, Go (the owner, 2026-12-04: "choose multiple rooms and then hit
    go"): rooms, room_presets' entries as the robot has them now, in the order they were picked. Never stored: its id
    is ROOM_ID, the kind "m" (room_presets never makes it) and a hash of the picked ids in order, so robot_presets.find
    names it while it is the clean started last. Its rooms in that order: the robot's own rooms' ids (and the PadSpan
    rooms their buttons were labelled with, for the Beacon program's rooms and the clean's progress: padspan_rooms), or
    PadSpan's rooms (a zone room's, an area's); each once; partial: true where a robot room has no PadSpan room. Its
    name the picked names, ", " between; picked: how many.
    RunRefused room_gone when they are not of one kind (they never are: room_presets offers one kind at a time). Pure."""
    digest = hashlib.sha256("\x00".join(str(r["id"]) for r in rooms).encode("utf-8")).hexdigest()
    out: dict[str, Any] = {"id": ROOM_ID + "m:#" + digest[:32], "name": ", ".join(str(r["name"]) for r in rooms),
                           "picked": len(rooms)}
    if all(isinstance(r.get("segments"), list) for r in rooms):
        out["segments"] = list({str(s["id"]): s for r in rooms for s in r["segments"]}.values())
        out["padspan_rooms"] = list(dict.fromkeys(str(n) for r in rooms for n in r.get("padspan_rooms") or []))
        # A robot room no PadSpan room matches: padspan_rooms covers only part of the clean (the Beacon program keeps
        # those rooms), so the clean's progress has no area to go by (robot_progress.target_m2, review 2026-12-04).
        if any(not r.get("padspan_rooms") for r in rooms):
            out["partial"] = True
    elif all(isinstance(r.get("rooms"), list) for r in rooms):
        out["rooms"] = list(dict.fromkeys(str(n) for r in rooms for n in r["rooms"]))
    else:
        raise vr.RunRefused("room_gone", "Those rooms are no longer the robovac's rooms of one kind")
    return out


def same_room(preset: dict, rooms: list[dict], segments: list[dict] | None) -> dict | None:
    """The room button (of room_presets' `rooms`) a stored preset is the same as, or None: it cleans exactly that one
    room (one of the robot's own rooms that is the button's; or one PadSpan room that is a button, or that is the one
    robot room of a button: segments, segment_rooms' answer, as plan_clean cleans such a preset as every robot room it
    is), and its name is the button's (trimmed, case-insensitive). The Atlas leaves it out (an administrator's "Kids
    room" for the Bedroom stays); the editor still lists it. Pure."""
    if size(preset) != 1:
        return None
    own = {r["segments"][0]["id"]: r for r in rooms if r.get("segments")}
    if isinstance(preset.get("segments"), list):
        s = preset["segments"][0]
        hit = own.get(str(s.get("id"))) if isinstance(s, dict) else None
    else:
        name = str(preset["rooms"][0])
        hit = next((r for r in rooms if r.get("rooms") == [name]), None)
        if hit is None:
            mine = [s["id"] for s in segments or [] if s.get("room") == name]
            hit = own.get(mine[0]) if len(mine) == 1 else None
    label = str(preset.get("name") or "").strip().casefold()
    return hit if hit is not None and hit["name"].strip().casefold() == label else None


# ── zones from PadSpan's rooms ──────────────────────────────────────────────

def _largest(mask: list[list[bool]], w: int, h: int, min_i: int, min_j: int) -> tuple[int, int, int, int] | None:
    """The largest rectangle of set cells at least min_i by min_j (the histogram method, row by row): (i0, j0, i1, j1),
    inclusive; None when none fits."""
    heights = [0] * w
    best, area = None, 0
    for j in range(h):
        row = mask[j]
        for i in range(w):
            heights[i] = heights[i] + 1 if row[i] else 0
        stack: list[tuple[int, int]] = []
        for i in range(w + 1):
            hi = heights[i] if i < w else 0
            start = i
            while stack and stack[-1][1] >= hi:
                s, sh = stack.pop()
                if sh >= min_j and i - s >= min_i and sh * (i - s) > area:
                    best, area = (s, j - sh + 1, i - 1, j), sh * (i - s)
                start = s
            stack.append((start, hi))
    return best


def room_zones(rooms: dict[str, dict], name: str, to_m: list[float], *, margin_m: float = ZONE_MARGIN_M,
               most: int = ZONE_RECTS) -> list[list[int]]:
    """Rectangles [x1, y1, x2, y2] (x1 < x2, y1 < y2) in the robot's map frame, the link's units (to_m turned round),
    covering PadSpan's room `name` of `rooms` (one floor's): the room's cells, on a grid in the robot's frame, that are
    margin_m or more from every other room of the floor; the largest rectangle first, each at least ZONE_MIN_SIDE_M a
    side, at most `most`, and none more once what is left is under ZONE_LEFT_M2 or ZONE_LEFT_SHARE of the room. []
    when none fits. VacuumImportError when to_m cannot be turned round."""
    inv = vi.invert(to_m)
    if inv is None:
        raise vi.VacuumImportError("The robovac's map link cannot be turned round to the robovac's units")
    m_per_u = math.sqrt(abs(to_m[0] * to_m[4] - to_m[1] * to_m[3]))
    poly = _room_poly(rooms[name])
    others = []
    for n, g in rooms.items():
        p = _room_poly(g) if n != name else None
        if p:
            xs, ys = [q[0] for q in p], [q[1] for q in p]
            others.append((p, min(xs) - margin_m, min(ys) - margin_m, max(xs) + margin_m, max(ys) + margin_m))
    own = [vi._apply(inv, x, y) for x, y in poly]
    x0, y0 = min(p[0] for p in own), min(p[1] for p in own)
    x1, y1 = max(p[0] for p in own), max(p[1] for p in own)
    step = max(ZONE_GRID_M / m_per_u, math.sqrt((x1 - x0) * (y1 - y0) / ZONE_GRID_CELLS))
    w, h = max(1, math.ceil((x1 - x0) / step)), max(1, math.ceil((y1 - y0) / step))

    def near(wx: float, wy: float) -> bool:
        for p, bx0, by0, bx1, by1 in others:
            if bx0 <= wx <= bx1 and by0 <= wy <= by1 and (
                    _in_poly(wx, wy, p) or min(_seg_dist(wx, wy, *p[k], *p[(k + 1) % len(p)])
                                               for k in range(len(p))) < margin_m):
                return True
        return False

    mask = []
    for j in range(h):
        row = []
        for i in range(w):
            wx, wy = vi._apply(to_m, x0 + (i + 0.5) * step, y0 + (j + 0.5) * step)
            row.append(_in_poly(wx, wy, poly) and not near(wx, wy))
        mask.append(row)
    cell_m2 = (step * m_per_u) ** 2
    total = sum(map(sum, mask))
    side = max(1, math.ceil(ZONE_MIN_SIDE_M / (step * m_per_u) - 1e-9))
    out: list[list[int]] = []
    while total and len(out) < most:
        got = _largest(mask, w, h, side, side)
        if got is None:
            break
        i0, j0, i1, j1 = got
        rect = [round(x0 + i0 * step), round(y0 + j0 * step), round(x0 + (i1 + 1) * step), round(y0 + (j1 + 1) * step)]
        if rect[0] < rect[2] and rect[1] < rect[3]:
            out.append(rect)
        for j in range(j0, j1 + 1):
            mask[j][i0:i1 + 1] = [False] * (i1 - i0 + 1)
        left = sum(map(sum, mask)) * cell_m2
        if left < max(ZONE_LEFT_M2, ZONE_LEFT_SHARE * total * cell_m2):
            break
    return out


def fit_zones(per_room: list[list[list[int]]], most: int) -> list[list[int]] | None:
    """At most `most` rectangles for the rooms together, room by room: each room's largest, then the largest of the
    rest; None when there are more rooms than that."""
    if len(per_room) > most:
        return None
    rest = sorted((((r[2] - r[0]) * (r[3] - r[1]), -k, i, k) for i, rs in enumerate(per_room)
                   for k, r in enumerate(rs) if k), reverse=True)
    take = {(i, 0) for i in range(len(per_room))} | {(i, k) for _a, _k, i, k in rest[:most - len(per_room)]}
    return [r for i, rs in enumerate(per_room) for k, r in enumerate(rs) if (i, k) in take]


def holds_area(preset: dict) -> bool:
    """A saved preset of the robot's own rooms that holds the floor of one of them (normalise): its start reads the
    robot's rooms from its map, which has each one's floor (a Valetudo robot's room list has none)."""
    return any(isinstance(s, dict) and area_m2(s.get("area")) is not None for s in preset.get("segments") or [])


def room_changed(saved: dict, now: dict) -> bool:
    """A saved preset's robot room (saved: one of its segments) is no longer the room it was saved as (now: the robot's
    room of that id, as segment_rooms answers), brief 2026-12-05 item 7: a split, a join, or a new map that numbers
    its rooms the same. Where the robot gives a floor then and now (normalise; "area" None where it gave none): that
    floor grown or shrunk by more than ROOM_AREA_SHARE of it and ROOM_AREA_M2, or its name gone (Valetudo drops a
    room's name on a split or a join; a room with none is "Room <id>", as the import names it). Another name on the
    same floor is the room renamed (the robot's app, Valetudo, or PadSpan's own Name the rooms): still that room.
    With no floor to go by, any other name. A room saved before (no "area"): never; only its id gone says so, as it
    always did. Pure."""
    if not isinstance(saved, dict) or "area" not in saved:
        return False
    sid = str(saved.get("id"))
    plain = f"Room {sid}".casefold()
    was_n = (str(saved.get("name") or "").strip() or plain).casefold()
    got_n = (str(now.get("name") or "").strip() or plain).casefold()
    was, got = area_m2(saved.get("area")), area_m2(now.get("area"))
    if was is None or got is None:
        return was_n != got_n
    return (got_n == plain != was_n) or abs(got - was) > max(ROOM_AREA_SHARE * was, ROOM_AREA_M2)


def plan_clean(preset: dict, lk: Any, rooms_flat: dict, segments: list[dict] | None, *, can_rooms: bool,
               can_zones: bool, frames: tuple[str, ...], most: int) -> dict[str, Any]:
    """How a preset is cleaned: {"how": "rooms", "ids": [the robot's own room ids]} or {"how": "zones", "rects": [...]}
    in the link's units. segments: the robot's rooms now, as segment_rooms answers (None: not known). A "segments"
    preset is its ids, while every one is still on the robot's map as the room saved (room_changed). A "rooms" preset
    is the robot's own rooms when every one of its rooms has one, else zones. RunRefused (contracts §20.4's order):
    not_supported (neither way), preset_stale (a robot room gone or another room now, or a PadSpan room no longer on
    the linked floor), no_map (no linked floor), no_zones (a room too small once kept clear of its neighbours),
    too_many_zones (more rooms than one zone clean takes). Pure."""
    if "segments" in preset:
        if not can_rooms or segments is None:
            raise vr.RunRefused("not_supported", "This robovac can't clean single rooms from here")
        have = {s["id"]: s for s in segments}
        saved = [s for s in preset.get("segments") or [] if isinstance(s, dict)]
        ids = [str(s.get("id")) for s in saved]
        if not ids or any(i not in have for i in ids):
            raise vr.RunRefused("preset_stale", "Some of that preset's rooms are no longer on the robovac's map: "
                                                "set it up again on the robovac's card")
        if any(room_changed(s, have[i]) for s, i in zip(saved, ids)):
            raise vr.RunRefused("preset_stale", "Some of that preset's rooms are other rooms on the robovac's map now "
                                                "(split, joined, renamed or mapped again): set it up again on the "
                                                "robovac's card")
        return {"how": "rooms", "ids": ids}
    floor = link_floor(lk)
    if floor is None:
        raise vr.RunRefused("no_map", "The robovac's map is not linked to a floor yet: import it on Mapping first")
    zones = can_zones and lk.get("format") in frames
    if not zones and not can_rooms:
        raise vr.RunRefused("not_supported", "This robovac can't clean single rooms from here")
    here = floor_rooms(rooms_flat, floor)
    names = [str(r) for r in preset.get("rooms") or []]
    if not names or any(n not in here for n in names):
        raise vr.RunRefused("preset_stale", "Some of that preset's rooms are no longer on the robovac's floor: "
                                            "set it up again on the robovac's card")
    if can_rooms and segments:
        ids: list[str] = []
        for n in names:
            mine = [s["id"] for s in segments if s.get("room") == n]
            if not mine:
                break
            ids += mine
        else:
            return {"how": "rooms", "ids": ids}
    if not zones:
        raise vr.RunRefused("not_supported", "This robovac can't clean single rooms from here")
    try:
        per_room = [room_zones(here, n, lk["to_m"]) for n in names]
    except vi.VacuumImportError as exc:
        raise vr.RunRefused("no_map", str(exc)) from exc
    if not all(per_room):
        raise vr.RunRefused("no_zones", "A room of that preset is too small to clean as a zone clear of its neighbours")
    rects = fit_zones(per_room, most)
    if rects is None:
        raise vr.RunRefused("too_many_zones", f"That preset has more rooms than the robovac cleans as zones at once "
                                              f"({most}): split it into smaller presets")
    return {"how": "zones", "rects": rects}


# ── Home Assistant's areas (RobotDriver.can_areas) ──────────────────────────

def _area_ids(areas: list[dict] | None) -> dict[str, str]:
    """{an area's name as compared (presence_rules.place_name): its id}."""
    return {place_name(a.get("name")): str(a.get("id")) for a in areas or [] if a.get("id") and a.get("name")}


def _covered(mapping: dict | None | bool) -> set[str] | None:
    """The areas the robot's rooms are tied to in Home Assistant (each with one of its rooms or more): None when not
    known (False), so nothing is left out."""
    if mapping is False:
        return None
    return {str(a) for a, segs in (mapping or {}).items() if segs}


def area_rooms(rooms_flat: dict, areas: list[dict] | None, mapping: dict | None | bool = False) -> list[str]:
    """The status's `zone_rooms` for a robot that cleans areas: PadSpan's rooms that are one of Home Assistant's
    areas, by name, and that one of the robot's rooms is tied to there (mapping: robot_ha.Registry.area_mapping; brief
    2026-12-05 item 3: a room the robot can't clean is never offered), sorted. mapping False (not known): every room
    that is an area, and Home Assistant's own refusal says the rest."""
    ids = _area_ids(areas)
    exact = {str(a.get("name")): str(a.get("id")) for a in areas or [] if a.get("id") and a.get("name")}
    covered = _covered(mapping)
    return sorted((str(n) for n in rooms_flat or {} if place_name(n) in ids
                   and (covered is None or (exact.get(str(n)) or ids[place_name(n)]) in covered)), key=str.lower)


def area_ties(segments: list[dict] | None, areas: list[dict] | None, mapping: dict | None | bool,
              matched: dict[str, str] | None = None) -> list[dict]:
    """The ties PadSpan proposes between the robot's rooms in Home Assistant (robot_ha.ha_segments) and Home
    Assistant's areas, for the robot's card (the owner, 2026-12-06: written only once the owner confirms them,
    ws_robot_areas.py). Each of its rooms no area has yet (mapping: robot_ha.Registry.area_mapping; False, a shape not
    known: nothing is proposed), tied to the area named as it is (exactly, else the one area whose name compares the
    same, presence_rules.place_name), else to the area of the PadSpan room its linked map matched it to (matched:
    {segment id: PadSpan room}, segment_rooms' answer). A room of the robot's with neither gets none: Home Assistant
    ties each of the robot's rooms to one area, and nothing is proposed for a room the robot has no room for.
    [{segment_id, segment, group, area_id, area, by: "name" | "map"}], by area, then the robot's room. Pure."""
    if mapping is False or not segments or not areas:
        return []
    taken = {str(s) for segs in (mapping or {}).values() for s in segs or []}
    named = [a for a in areas if a.get("id") and a.get("name")]
    exact = {str(a["name"]).strip(): a for a in named}
    folded: dict[str, list[dict]] = {}
    for a in named:
        folded.setdefault(place_name(a["name"]), []).append(a)

    def area_of(name: Any) -> dict | None:
        n = str(name or "").strip()
        if not n:
            return None
        one = folded.get(place_name(n)) or []
        return exact.get(n) or (one[0] if len(one) == 1 else None)

    out: list[dict] = []
    seen: set[str] = set()
    for s in segments:
        sid = str(s.get("id") or "") if isinstance(s, dict) else ""
        if not sid or sid in taken or sid in seen:
            continue
        seen.add(sid)
        by, area = "name", area_of(s.get("name"))
        if area is None and (matched or {}).get(sid):
            by, area = "map", area_of(matched[sid])
        if area is None:
            continue
        group = s.get("group")
        out.append({"segment_id": sid, "segment": str(s.get("name") or ""),
                    "group": str(group) if isinstance(group, str) and group else None,
                    "area_id": str(area["id"]), "area": str(area["name"]), "by": by})
    return sorted(out, key=lambda t: (t["area"].casefold(), t["segment"].casefold(), t["segment_id"]))


def add_ties(mapping: Any, ties: list[tuple[str, str]]) -> dict[str, list]:
    """The robot's area mapping with the ties [(segment id, area id)] added (ws_robot_areas.py): every tie already there
    kept as it is, each segment added once to its area's list, at the end. mapping: the registry entry's
    options["vacuum"]["area_mapping"] as it is (None: none yet). ValueError when it, or an area's list a tie goes to,
    is of a shape this does not know: nothing is written over it. Pure."""
    if mapping is None:
        out: dict[str, list] = {}
    elif isinstance(mapping, Mapping):
        out = {str(k): (list(v) if isinstance(v, (list, tuple)) else v) for k, v in mapping.items()}
    else:
        raise ValueError("an area mapping of a shape not known")
    for sid, aid in ties:
        have = out.setdefault(str(aid), [])
        if not isinstance(have, list):
            raise ValueError("an area's rooms of a shape not known")
        if str(sid) not in [str(x) for x in have]:
            have.append(str(sid))
    return out


def stale_areas(ids: list[str], mapping: dict | None | bool, segments: list[dict] | None) -> list[str]:
    """The areas of ids (plan_areas) tied in Home Assistant to a room of the robot's it no longer has (segments: its
    rooms now, robot_ha.ha_segments): Home Assistant's clean_area leaves such a room out without a word (core roborock;
    ecovacs logs it), so the clean would be reported started with that room not cleaned (brief 2026-12-05 item 8).
    Not known (no segments read, a mapping not a dict): none. Pure."""
    if segments is None or not isinstance(mapping, dict):
        return []
    have = {str(s.get("id")) for s in segments if isinstance(s, dict)}
    return [a for a in ids if any(str(x) not in have for x in mapping.get(a) or [])]


def plan_areas(preset: dict, rooms_flat: dict, areas: list[dict] | None, mapping: dict | None | bool) -> dict[str, Any]:
    """A "rooms" preset as Home Assistant's areas: {"how": "areas", "ids": [area ids, in the preset's order]}. mapping:
    the robot's rooms tied to areas in Home Assistant (robot_ha.Registry.area_mapping; False: not known, not checked,
    and Home Assistant's own refusal says it). RunRefused, before anything is sent: not_supported (a preset of the
    robot's own rooms), preset_stale (a room no longer PadSpan's), area_unknown (a room that is no area of Home
    Assistant's), areas_not_mapped (the robot's rooms not tied to every one of those areas in Home Assistant: its
    clean_area would clean the others and only then refuse). Pure."""
    if "segments" in preset:
        raise vr.RunRefused("not_supported", "This robovac can't clean single rooms from here")
    names = [str(r) for r in preset.get("rooms") or []]
    if not names or any(n not in (rooms_flat or {}) for n in names):
        raise vr.RunRefused("preset_stale", "Some of that preset's rooms are no longer PadSpan's rooms: "
                                            "set it up again on the robovac's card")
    by_name = _area_ids(areas)
    # An area named exactly as the room first (review 2026-12-01: "Kids room" and "Kids-Room" fold together, and the
    # folded match alone could send the other one's id), then the folded match.
    exact = {str(a.get("name")): str(a.get("id")) for a in areas or [] if a.get("id") and a.get("name")}
    missing = [n for n in names if n not in exact and place_name(n) not in by_name]
    if missing:
        raise vr.RunRefused("area_unknown", f"{missing[0]} is not one of Home Assistant's areas: add it as an area "
                                            "in Home Assistant, or set the preset up again on the robovac's card")
    ids = list(dict.fromkeys(exact.get(n) or by_name[place_name(n)] for n in names))
    if mapping is not False and (not isinstance(mapping, dict) or any(i not in mapping for i in ids)):
        raise vr.RunRefused("areas_not_mapped", AREA_NOT_MAPPED)
    return {"how": "areas", "ids": ids}
