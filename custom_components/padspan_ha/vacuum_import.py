# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
Robot-vacuum map import (docs: PadspanResearch vacuum_map_formats.md).

Three things, every one of them off until the user asks for it:

  1. IMPORT. A vacuum's own map becomes a CANDIDATE — a picture, a metre
     scale, room outlines with names, the dock — the same parse-then-review
     shape as the Sweet Home 3D import. Two formats are read:
       - Valetudo's map JSON (pasted, fetched from the robot's REST URL, or
         taken from the zTXt chunk "ValetudoMap" in a camera's PNG — Valetudo's
         map-data-hass camera and Dreame's hidden map-data camera both carry
         it). Centimetres, top-left origin, Y down; room masks as runs.
       - A camera's `calibration_points` attribute (Xiaomi Cloud Map
         Extractor, Dreame), or an image entity's (Roborock Custom Map's,
         2026-12-06): three vacuum↔picture pairs, an affine. Rooms are the
         `rooms` bounding boxes.
     The commit (ws_vacuum.py) goes through the existing writers: a NEW map
     (maps_store.async_add_map), its placement (model.async_set_map_transform)
     and rooms through fabric.async_correct_room as external_import, which
     refuses any room that already exists. Nothing existing is overwritten.
     On a floor that already has rooms (RL, 2026-11-27) the preview also says
     where the map fits them, by the floor the robot reached and its walls
     (fit_robot_map), and the commit can link the robot there, adding no room.

  2. LIVE POSITION. With the link turned on, the robot's spot (Valetudo
     robot_position / attribute vacuum_position) goes through the vacuum→
     metres affine the import was committed with — the vacuum's own
     coordinates, the frame its rooms were written in; no photo coordinate is
     converted (the metres-are-truth rule). It rides the live snapshot as
     `vacuum`, and only while a link is on.

  3. CALIBRATION WALKER → REVIEW PILE. With the walker on and a tag named
     (the BLE tag riding on the robot), each spot where the robot stood still
     becomes a PENDING point: its known position and the tag's readings.
     Nothing reaches calibration from here. Only an accepted point is handed
     to calibration_store.async_add_point, one at a time, by the user.

  4. ROOM LOCATION RUNS (vacuum_run.py, 2026-11-24): the owner starts a run
     from the robot's card; the robot is sent to spots in each room and the
     tag's readings there are ADDED to calibration, after a backup, each run
     undoable as a whole. The store keeps the robot's address and the runs'
     history; its user and password are kept apart (AUTH_STORE_KEY).

  5. WI-FI WHILE IT CLEANS (vacuum_moving.py, 2026-11-25): with the owner's
     switch on the robot's card, each tick also hands the robot's position to
     the collector, which reads the robot's Wi-Fi while Valetudo says it is
     cleaning, moving or returning.
"""

import base64
import dataclasses
import io
import json
import logging
import math
import os
import re
import struct
import time
import zlib
import asyncio
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, time as dt_time, timedelta, timezone
from enum import Enum
from typing import Any

from .const import DATA_FABRIC, DEFAULT_FLOOR_ID, DOMAIN
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable
from .util import address_url, async_check_address

_LOGGER = logging.getLogger(__name__)

VACUUM_STORE_KEY = "padspan_ha.vacuum"
# The robot's Valetudo user and password (2026-11-24): a store of their own,
# so no backup carries them (ws_common._ALL_STORE_KEYS does not name it).
AUTH_STORE_KEY = "padspan_ha.vacuum_auth"
DATA_VACUUM = "vacuum_import"

MAX_JSON_BYTES = 30 * 1024 * 1024       # a huge Dreame map is a few MB of JSON
MAX_IMAGE_PX = 2400                     # the rendered picture's longest side
MAX_MASK_PX = 5_000_000                 # grid pixels a map's runs may expand to, all layers together
PAD_GRID = 3                            # grid pixels of margin around the house
TICK_S = 10                             # how often a linked robot is read
FURNISH_STATUS_S = 5.0                  # a Valetudo robot's status read for Furnish's after-clean, at most
LIVE_STALE_S = 120                      # a spot older than this is not shown

# The Robot vacuum add-on (licence.ADDONS "vacuum"; the owner, 2026-11-25): every robot-vacuum feature, the map
# import, the robot on the Atlas map and in 3D, room location runs, the mistake finder and Wi-Fi while it cleans.
# Everyone's until the add-on is on sale (December 1, licence.ADDON_ON_SALE_FROM), then PadSpan Pro, the add-on, or
# a Bright key, which has had them all along (never demoted). What a refusal says: what brings it back.
ADDON = "vacuum"
ADDON_CODE = "addon_required"
ADDON_MESSAGE = ("The robovac's features need PadSpan Pro or the Robot vacuum add-on. Enter a key in "
                 "Settings → Features → PadSpan licence, or get one at https://padspan.traks.ca/#addons")


def licensed(hass) -> bool:
    """Whether this install has the robot-vacuum features now (read on every call: the moment needs no restart).
    views/editions.js addonGate(settings, "vacuum") is the panel's twin."""
    from .licence import hass_addon_gate, hass_tier_at_least  # noqa: PLC0415 — licence reads ws_common, which reads a lot
    return hass_addon_gate(hass, ADDON) or hass_tier_at_least(hass, "bright")
WALK_STILL_M = 0.25                     # moved less than this between reads: standing still
WALK_APART_M = 1.0                      # a new pending point at least this far from the others
WALK_MIN_SOURCES = 2                    # scanners that must hear the tag at a spot
PENDING_MAX = 200
SAVE_DELAY_S = 60                       # many small changes (Wi-Fi while it cleans): one write a minute at most
MAPPING_MARK_S = 3 * 3600.0             # PadSpan's own mapping run (Map this floor) is lined up from its dock this long
MAPPING_DOCKED_S = 600.0                # ...and, back on its dock, takes the map it saved for this long after

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


class VacuumImportError(Exception):
    """The input could not be read as a vacuum map. Raised rather than
    returning a partial or guessed candidate."""


class MapNotReady(VacuumImportError):
    """A map camera with no map in it yet: a robot that has not finished a mapping run. Its calibration points then
    all fall on one point of the picture (Tasshack's renderer before a map is in, dreame/map.py:7424-7455; the owner's
    new P10, plan §13), so there is nothing to line up. The import preview says so plainly (code map_not_ready)."""

    def __init__(self, text: str = "The robovac has no map yet: let it finish a mapping run, then read its camera "
                                   "again") -> None:
        super().__init__(text)


# ── reading the formats ─────────────────────────────────────────────────────

def png_size(png: bytes) -> tuple[int, int]:
    if png[:8] != _PNG_SIG or png[12:16] != b"IHDR":
        raise VacuumImportError("The camera's picture is not a PNG")
    w, h = struct.unpack(">II", png[16:24])
    return int(w), int(h)


def extract_valetudo_json(png: bytes) -> dict | None:
    """The ValetudoMap JSON in a PNG's zTXt chunk, or None if it has none.

    Chunk data = b"ValetudoMap" + 0x00 + compression method (0) + zlib stream
    (Valetudo's MapNodeMqttHandle; Pillow's add_text(zip=True) for Dreame)."""
    if png[:8] != _PNG_SIG:
        return None
    pos = 8
    while pos + 8 <= len(png):
        length = struct.unpack(">I", png[pos:pos + 4])[0]
        ctype = png[pos + 4:pos + 8]
        data = png[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"zTXt":
            key, _, rest = data.partition(b"\x00")
            if key == b"ValetudoMap" and rest[:1] == b"\x00":
                try:
                    d = zlib.decompressobj()
                    raw = d.decompress(rest[1:], MAX_JSON_BYTES)
                    return json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    raise VacuumImportError("The camera's map data could not be unpacked") from exc
        elif ctype == b"IEND":
            break
    return None


def _decompress(cp: Any, budget: int = MAX_MASK_PX) -> list[tuple[int, int]]:
    """Valetudo compressedPixels: flat [xStart, y, count, ...] runs (grid px).

    The runs are counted before anything is expanded: a map whose runs add up
    to more than `budget` pixels (a real house is well under a million) is
    refused, not allocated."""
    out: list[tuple[int, int]] = []
    if not isinstance(cp, list):
        return out
    runs: list[tuple[int, int, int]] = []
    total = 0
    for i in range(0, len(cp) - 2, 3):
        try:
            x0, y, n = int(cp[i]), int(cp[i + 1]), int(cp[i + 2])
        except (TypeError, ValueError):
            continue
        n = max(0, n)
        total += n
        if n > MAX_IMAGE_PX * 50 or total > budget:
            raise VacuumImportError("The map is too large to read")
        runs.append((x0, y, n))
    for x0, y, n in runs:
        out.extend((x0 + j, y) for j in range(n))
    return out


def _layer_pixels(layer: dict, budget: int = MAX_MASK_PX) -> list[tuple[int, int]]:
    px = _decompress(layer.get("compressedPixels"), budget)
    if not px and isinstance(layer.get("pixels"), list):   # an old uncompressed map: [x, y, x, y, ...]
        p = layer["pixels"]
        if len(p) // 2 > budget:
            raise VacuumImportError("The map is too large to read")
        px = [(int(p[i]), int(p[i + 1])) for i in range(0, len(p) - 1, 2)]
    return px


def _outline(pixels: set[tuple[int, int]]) -> list[tuple[int, int]]:
    """The outer boundary of a pixel mask, as grid-corner vertices.

    Every pixel edge with no pixel across it is a boundary edge, oriented so
    the mask is on its right; chained into loops, the longest loop is the
    outside of the room (the others are holes or islands). Straight runs are
    merged so a wall is one edge, not one per pixel."""
    nxt: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for (x, y) in pixels:
        if (x, y - 1) not in pixels:
            nxt.setdefault((x, y), []).append((x + 1, y))
        if (x + 1, y) not in pixels:
            nxt.setdefault((x + 1, y), []).append((x + 1, y + 1))
        if (x, y + 1) not in pixels:
            nxt.setdefault((x + 1, y + 1), []).append((x, y + 1))
        if (x - 1, y) not in pixels:
            nxt.setdefault((x, y + 1), []).append((x, y))
    best: list[tuple[int, int]] = []
    while nxt:
        start = next(iter(nxt))
        loop = [start]
        cur = start
        while True:
            outs = nxt.get(cur)
            if not outs:
                break
            nb = outs.pop()
            if not outs:
                del nxt[cur]
            if nb == start:
                break
            loop.append(nb)
            cur = nb
        if len(loop) > len(best):
            best = loop
    if len(best) < 3:
        return []
    out: list[tuple[int, int]] = []
    n = len(best)
    for i in range(n):
        a, b, c = best[i - 1], best[i], best[(i + 1) % n]
        if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) != 0:
            out.append(b)
    return _simplify(out, 1.0)


def _simplify(pts: list[tuple[int, int]], tol: float) -> list[tuple[int, int]]:
    """Ramer–Douglas–Peucker on a closed ring: a stair-stepped diagonal wall
    becomes one edge, within `tol` grid pixels of the mask."""
    if len(pts) <= 8:
        return pts

    def rdp(seg: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if len(seg) < 3:
            return seg
        (x1, y1), (x2, y2) = seg[0], seg[-1]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1.0
        far, idx = -1.0, 0
        for i in range(1, len(seg) - 1):
            d = abs(dy * (seg[i][0] - x1) - dx * (seg[i][1] - y1)) / norm
            if d > far:
                far, idx = d, i
        if far <= tol:
            return [seg[0], seg[-1]]
        return rdp(seg[:idx + 1])[:-1] + rdp(seg[idx:])

    # Split the ring at its two most distant vertices so both halves are open.
    i_far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)
    a = rdp(pts[:i_far + 1])
    b = rdp(pts[i_far:] + [pts[0]])
    ring = a[:-1] + b[:-1]
    return ring if len(ring) >= 3 else pts


_SEG_COLOURS = [(186, 214, 196), (205, 214, 186), (186, 200, 214), (214, 196, 186),
                (200, 186, 214), (214, 210, 186), (186, 214, 212), (214, 186, 200)]


def _render_png(w: int, h: int, s: int, layers: list[tuple[str, int, list[tuple[int, int]]]],
                ox: int, oy: int) -> bytes:
    """A plain floor plan: white page, floor grey, rooms pastel, walls dark."""
    from .maps_store import _encode_rgba_to_png  # noqa: PLC0415 — the one PNG writer
    buf = bytearray(b"\xff" * (w * h * 4))
    for kind, idx, pixels in layers:
        col = ((60, 66, 72) if kind == "wall" else (222, 222, 222) if kind == "floor"
               else _SEG_COLOURS[idx % len(_SEG_COLOURS)])
        rgba = bytes((col[0], col[1], col[2], 255))
        run = rgba * s
        for (gx, gy) in pixels:
            px, py = (gx - ox) * s, (gy - oy) * s
            if px < 0 or py < 0 or px + s > w or py + s > h:
                continue
            for r in range(s):
                off = ((py + r) * w + px) * 4
                buf[off:off + 4 * s] = run
    rows = bytearray()
    stride = w * 4
    for y in range(h):
        rows.append(0)
        rows += buf[y * stride:(y + 1) * stride]
    return _encode_rgba_to_png(bytes(rows), w, h)


def _point_entity(entities: list, kind: str) -> dict | None:
    for e in entities:
        if isinstance(e, dict) and e.get("type") == kind:
            p = e.get("points")
            if isinstance(p, list) and len(p) >= 2:
                try:
                    ang = (e.get("metaData") or {}).get("angle")
                    return {"x": float(p[0]), "y": float(p[1]),
                            "a": float(ang) if isinstance(ang, (int, float)) else None}
                except (TypeError, ValueError):
                    return None
    return None


def _apply(aff: list[float], x: float, y: float) -> tuple[float, float]:
    return (aff[0] * x + aff[1] * y + aff[2], aff[3] * x + aff[4] * y + aff[5])


def invert(aff: list[float]) -> list[float] | None:
    """The inverse of _apply's [a, b, c, d, e, f]: a link's to_m turned round, world metres back to the robot's
    units. None when there is none (|a·e − b·d| < 1e-12, or not six numbers)."""
    try:
        a, b, c, d, e, f = (float(v) for v in aff)
    except (TypeError, ValueError):
        return None
    det = a * e - b * d
    if not math.isfinite(det) or abs(det) < 1e-12:
        return None
    return [e / det, -b / det, (b * f - c * e) / det, -d / det, a / det, (c * d - a * f) / det]


def segment_name(layer: dict, n: int) -> str:
    """A segment's room name: its own, else "Room <its id>" (else its place, from 1)."""
    md = layer.get("metaData") or {}
    name = str(md.get("name") or "").strip() or f"Room {md.get('segmentId') or n + 1}"
    return name[:60]


def parse_valetudo(vmap: Any) -> dict[str, Any]:
    """A ValetudoMap JSON into an import candidate (see _candidate)."""
    if not isinstance(vmap, dict) or not isinstance(vmap.get("layers"), list):
        raise VacuumImportError("Not a Valetudo map (no layers)")
    if vmap.get("__class") not in (None, "ValetudoMap"):
        raise VacuumImportError("Not a Valetudo map")
    try:
        ps = float(vmap.get("pixelSize") or 5)
    except (TypeError, ValueError):
        ps = 0.0
    if not (0.5 <= ps <= 50):
        raise VacuumImportError("The map's pixel size is missing or unusable")
    warnings: list[str] = []
    layers: list[tuple[str, int, list[tuple[int, int]]]] = []
    segs: list[tuple[str, set[tuple[int, int]]]] = []
    budget = MAX_MASK_PX
    for i, lay in enumerate(vmap["layers"]):
        if not isinstance(lay, dict):
            continue
        kind = str(lay.get("type") or "")
        if kind not in ("floor", "wall", "segment"):
            continue
        px = _layer_pixels(lay, budget)
        budget -= len(px)
        if not px:
            continue
        layers.append((kind, len(segs), px))
        if kind == "segment":
            segs.append((segment_name(lay, len(segs)), set(px), (lay.get("metaData") or {}).get("segmentId")))
    if not layers:
        raise VacuumImportError("The map has no floor, walls or rooms in it")
    xs = [p[0] for _, _, px in layers for p in px]
    ys = [p[1] for _, _, px in layers for p in px]
    ox, oy = min(xs) - PAD_GRID, min(ys) - PAD_GRID
    gw, gh = max(xs) - ox + 1 + PAD_GRID, max(ys) - oy + 1 + PAD_GRID
    s = max(1, min(4, MAX_IMAGE_PX // max(gw, gh)))
    if max(gw, gh) * s > MAX_IMAGE_PX * 2:
        raise VacuumImportError("The map is too large to draw")
    # Draw order: floor under rooms under walls.
    layers.sort(key=lambda t: {"floor": 0, "segment": 1, "wall": 2}[t[0]])
    w, h = gw * s, gh * s
    png = _render_png(w, h, s, layers, ox, oy)
    # vacuum cm → picture fraction: cm/ps is a grid pixel, minus the crop.
    to_frac = [1.0 / (ps * gw), 0.0, -ox / gw, 0.0, 1.0 / (ps * gh), -oy / gh]
    rooms = []
    for name, mask, sid in segs:
        ring = _outline(mask)
        if len(ring) < 3:
            warnings.append(f"{name}: no outline could be traced")
            continue
        rooms.append({"name": name, "segment_id": None if sid is None else str(sid),
                      "points_frac": [[round((x - ox) / gw, 6), round((y - oy) / gh, 6)] for x, y in ring]})
    if not segs:
        warnings.append("The map has no rooms (segments) — only the picture comes in")
    ents = vmap.get("entities") if isinstance(vmap.get("entities"), list) else []
    return _candidate("valetudo", png, w, h, ps / 100.0 / s, to_frac, rooms,
                      _point_entity(ents, "charger_location"), _point_entity(ents, "robot_position"), warnings)


def _solve_affine(pairs: list[tuple[tuple[float, float], tuple[float, float]]]) -> list[float] | None:
    """The affine taking three vacuum points to three picture points."""
    (x1, y1), (x2, y2), (x3, y3) = (p[0] for p in pairs[:3])
    det = x1 * (y2 - y3) - y1 * (x2 - x3) + (x2 * y3 - x3 * y2)
    if abs(det) < 1e-12:
        return None
    out: list[float] = []
    for k in (0, 1):
        u1, u2, u3 = (p[1][k] for p in pairs[:3])
        a = (u1 * (y2 - y3) - y1 * (u2 - u3) + (u2 * y3 - u3 * y2)) / det
        b = (x1 * (u2 - u3) - u1 * (x2 - x3) + (x2 * u3 - x3 * u2)) / det
        c = (x1 * (y2 * u3 - y3 * u2) - y1 * (x2 * u3 - x3 * u2) + u1 * (x2 * y3 - x3 * y2)) / det
        out += [a, b, c]
    return out


# ── a camera's attributes as Home Assistant's JSON carries them ────────────

PLAIN_MAX_DEPTH = 12


def plain(v: Any, _depth: int = 0, _objs: list[bool] | None = None) -> Any:
    """An attribute value as Home Assistant's JSON would carry it (helpers/json.py json_encoder_default + orjson):
    never compares or hashes an object (Dreame/XCME Point.__eq__ raises on a dict, types.py:3597-3598).

    In Home Assistant a state's attributes are the integration's own objects (helpers/entity.py:1166-1167): Dreame's
    and XCME's Point, RoborockCustomMap's parser Room. Only its JSON turns them into dicts, so REST and websocket
    readers see dicts and PadSpan, reading in-process, did not. A dataclass is written field by field as orjson
    writes it, before any as_dict; anything with as_dict through it; anything else unknown becomes None, never
    str(v) and never a raise. `_objs[0]` is set when a value was not already plain."""
    objs = [False] if _objs is None else _objs
    if _depth > PLAIN_MAX_DEPTH:
        return None
    if isinstance(v, Enum):
        objs[0] = True
        return plain(v.value, _depth + 1, objs)
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    try:
        if isinstance(v, Mapping):
            objs[0] = objs[0] or not isinstance(v, dict)
            return {str(k): plain(x, _depth + 1, objs) for k, x in v.items()}
        if isinstance(v, (list, tuple, set, frozenset)):
            objs[0] = objs[0] or not isinstance(v, list)
            return [plain(x, _depth + 1, objs) for x in v]
        objs[0] = True
        if isinstance(v, (date, dt_time)):              # a datetime is a date
            return v.isoformat()
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            return plain({f.name: getattr(v, f.name) for f in dataclasses.fields(v)}, _depth + 1, objs)
        as_dict = getattr(v, "as_dict", None)
        if callable(as_dict):
            return plain(as_dict(), _depth + 1, objs)
    except Exception:  # noqa: BLE001 — an object that cannot say what it holds is left out
        _quiet_error("vacuum_import:plain")
        return None
    return None


# What PadSpan reads from a map camera's attributes (parse_calibrated_camera, robot_spot). Only these say whether a
# camera needed plain(): Home Assistant's own attributes hold an object on every camera (supported_features is the
# CameraEntityFeature itself, helpers/entity.py:1212-1213), and so do an integration's others (Dreame's updated_at).
CAMERA_READ_KEYS = ("calibration_points", "rooms", "vacuum_position", "charger_position", "charger")


def plain_attrs(attrs: Any) -> tuple[dict[str, Any], bool]:
    """(plain dict of the attributes, True when a value PadSpan reads, CAMERA_READ_KEYS, was not already plain)."""
    if not isinstance(attrs, Mapping):
        return {}, False
    out: dict[str, Any] = {}
    objs = False
    for k, v in attrs.items():
        o = [False]
        out[str(k)] = plain(v, 1, o)
        objs = objs or (o[0] and str(k) in CAMERA_READ_KEYS)
    return out, objs


# The day each robot_drv word was last counted by robot_count_daily.
_counted_on: dict[str, str] = {}


def robot_count(hass, word: str) -> bool:
    """One robot_drv:<word> in the opt-in report (telemetry.ROBOT_DRIVER_WORDS): counts only. Whether it counted
    (False while the report is off)."""
    from .telemetry import bump  # noqa: PLC0415 — telemetry reads a lot
    return bump(hass, "robot_drv:" + word)


def robot_count_daily(hass, word: str) -> None:
    """robot_count at most once a day per word. The day is marked only once it counted, so a report switched on
    later that day (which clears the counters) still gets the word that day (the real-HA check, 2026-11-27)."""
    today = datetime.now(timezone.utc).date().isoformat()
    if _counted_on.get(word) != today and robot_count(hass, word):
        _counted_on[word] = today


def count_event(hass, event: str) -> bool:
    """One event of the other robot families in the opt-in report (robot_atlas:…, robot_link:…, robot_dwell:…;
    telemetry's ROBOT_ATLAS_WORDS, ROBOT_LINK_WORDS and ROBOT_DWELL_WORDS), called with its full literal, never an
    f-string (robot contracts R6); counts only. Whether it counted."""
    from .telemetry import bump  # noqa: PLC0415 — telemetry reads a lot
    return bump(hass, event)


def count_event_daily(hass, event: str) -> None:
    """count_event at most once a day per event, the day marked only once it counted (robot_count_daily's rule)."""
    today = datetime.now(timezone.utc).date().isoformat()
    if _counted_on.get(event) != today and count_event(hass, event):
        _counted_on[event] = today


def _xy(d: Any) -> tuple[float, float] | None:
    if isinstance(d, dict):
        try:
            return float(d["x"]), float(d["y"])
        except (KeyError, TypeError, ValueError):
            return None
    return None


def _cal_pairs(attrs: Any) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """A camera's calibration_points as (vacuum, picture) pairs, the readable ones."""
    cal = attrs.get("calibration_points") if isinstance(attrs, dict) else None
    pairs = []
    for p in cal if isinstance(cal, list) else []:
        v, m = (_xy(p.get("vacuum")), _xy(p.get("map"))) if isinstance(p, dict) else (None, None)
        if v and m:
            pairs.append((v, m))
    return pairs


def calibration_empty(attrs: Any) -> bool:
    """The camera has calibration points and they all fall on one picture point: no map in it yet (MapNotReady)."""
    pairs = _cal_pairs(attrs)
    return len(pairs) >= 3 and len({m for _v, m in pairs[:3]}) == 1


def room_centres(attrs: Any) -> dict[str, list[float]] | None:
    """A camera's rooms as {key: [x, y]} in the robot's units: where each room's name is drawn (Dreame's x, y, the
    segment's own centre), else the middle of its box. None when it has no rooms (an unsaved Dreame map has none).
    The import keeps them in the link (robot_rooms) and a start compares them with the robot's now (robot_ha.rooms_check)."""
    raw = attrs.get("rooms") if isinstance(attrs, dict) else None
    items = raw.items() if isinstance(raw, dict) else enumerate(raw) if isinstance(raw, list) else []
    out: dict[str, list[float]] = {}
    for num, r in items:
        if not isinstance(r, dict):
            continue
        xy = _xy(r)
        if xy is None:
            try:
                xy = ((float(r["x0"]) + float(r["x1"])) / 2, (float(r["y0"]) + float(r["y1"])) / 2)
            except (KeyError, TypeError, ValueError):
                continue
        if all(math.isfinite(v) for v in xy):
            out[str(num)] = [round(xy[0], 1), round(xy[1], 1)]
    return out or None


def parse_calibrated_camera(attrs: dict, png: bytes) -> dict[str, Any]:
    """A camera with `calibration_points` (XCME, Dreame) into a candidate."""
    pairs = _cal_pairs(attrs)
    if len(pairs) < 3:
        raise VacuumImportError("The camera has no calibration_points (turn the attribute on in its settings)")
    if calibration_empty(attrs):
        raise MapNotReady()
    to_px = _solve_affine(pairs)
    if not to_px or abs(to_px[0] * to_px[4] - to_px[1] * to_px[3]) < 1e-12:
        raise VacuumImportError("The camera's calibration points are empty or in a line (is the map loaded?)")
    w, h = png_size(png)
    # Vacuum units: millimetres for every brand but Viomi, whose calibration
    # points sit 1 unit apart because its unit is the metre.
    span = math.dist(pairs[0][0], pairs[1][0])
    m_per_unit = 1.0 if span < 50 else 0.001
    px_per_unit = math.sqrt(abs(to_px[0] * to_px[4] - to_px[1] * to_px[3]))
    to_frac = [to_px[0] / w, to_px[1] / w, to_px[2] / w, to_px[3] / h, to_px[4] / h, to_px[5] / h]
    rooms = []
    raw_rooms = attrs.get("rooms")
    items = raw_rooms.items() if isinstance(raw_rooms, dict) else enumerate(raw_rooms or [])
    for num, r in items:
        if not isinstance(r, dict):
            continue
        try:
            x0, y0, x1, y1 = (float(r[k]) for k in ("x0", "y0", "x1", "y1"))
        except (KeyError, TypeError, ValueError):
            continue
        name = str(r.get("custom_name") or r.get("name") or "").strip()
        if name.lower() == "unknown":           # RoborockCustomMap's name for a room it has none for (rcm/image.py:241-244)
            name = ""
        name = name or f"Room {num}"
        corners = [_apply(to_frac, x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        rooms.append({"name": name[:60], "segment_id": str(num),
                      "points_frac": [[round(fx, 6), round(fy, 6)] for fx, fy in corners]})
    # Said only of rooms it has: a map with none (an unsaved Dreame map) has no rectangles to warn of.
    warnings = ["Rooms from this camera are rectangles (its rooms attribute is bounding boxes only)"] if rooms else []
    dock = _xy(attrs.get("charger_position") or attrs.get("charger"))
    robot = _xy(attrs.get("vacuum_position"))
    cand = _candidate("calibration_points", png, w, h, m_per_unit / px_per_unit, to_frac, rooms,
                      {"x": dock[0], "y": dock[1], "a": None} if dock else None,
                      {"x": robot[0], "y": robot[1], "a": None} if robot else None, warnings)
    # What a camera on a robot through Home Assistant says of its map now, kept in the link at import (contracts §2.3,
    # WP5): its rooms' centres and its map's id, so a later start can tell a map made again.
    mid = attrs.get("saved_map_id") or attrs.get("map_id")
    cand["robot_rooms"] = room_centres(attrs)
    cand["robot_map_id"] = str(mid)[:40] if isinstance(mid, (int, str)) and not isinstance(mid, bool) and str(mid) else None
    # Its dock as the robot has it, in its own units with its heading (the charger's `a`): a map made again turned
    # about the dock shows there first, and PadSpan's own mapping run is lined up from it (robot_dreame.anchor_link).
    cand["dock_pose"] = {"x": dock[0], "y": dock[1], "a": dock_heading(attrs)} if dock else None
    return cand


def dock_heading(attrs: Any) -> float | None:
    """The heading of a camera's charger (its charger_position's `a`, degrees), or None where it gives none."""
    p = attrs.get("charger_position") or attrs.get("charger") if isinstance(attrs, dict) else None
    a = p.get("a") if isinstance(p, dict) else None
    return float(a) if isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a) else None


# ── the floor a robot has mapped, from its map camera's picture (plan §16: a map remade each run) ──

FOOT_CELL_M = 0.2           # the reached floor kept as cells this big (a link's footprint)
FOOT_SAMPLE_M = 0.05        # the picture read about every 5 cm (the owner's P10 draws 4 px a 50 mm cell)
FOOT_MAX_PX = 25_000_000    # a bigger picture is not read


def reached_floor(png: bytes, attrs: Any) -> tuple[list[tuple[float, float]], float] | None:
    """The floor a robot has mapped, from its live map camera's picture: a point, in the robot's own units, on every
    part of the picture the camera drew (anything but its background; Tasshack's live map is transparent outside the
    map, its floor and walls in colour), about every FOOT_SAMPLE_M; and the robot's units in a metre. None when the
    picture or its calibration cannot say. Pure, for the executor (Pillow, which Home Assistant ships)."""
    pairs = _cal_pairs(attrs)
    if len(pairs) < 3 or calibration_empty(attrs):
        return None
    to_px = _solve_affine(pairs)
    back = invert(to_px) if to_px else None
    if back is None:
        return None
    from PIL import Image  # noqa: PLC0415 — Home Assistant ships Pillow
    im = Image.open(io.BytesIO(png))
    w, h = im.size
    if w < 2 or h < 2 or w * h > FOOT_MAX_PX:
        return None
    per_m = 1.0 if math.dist(pairs[0][0], pairs[1][0]) < 50 else 1000.0     # Viomi's unit is the metre (as above)
    px_per_unit = math.sqrt(abs(to_px[0] * to_px[4] - to_px[1] * to_px[3]))
    s = max(1, round(FOOT_SAMPLE_M * per_m * px_per_unit))
    gw, gh = max(1, w // s), max(1, h // s)
    data = im.convert("RGBA").resize((gw, gh), Image.Resampling.NEAREST, box=(0, 0, gw * s, gh * s)).tobytes()
    px = [data[i:i + 4] for i in range(0, len(data), 4)]
    border = px[:gw] + px[-gw:] + px[::gw] + px[gw - 1::gw]
    bg = max(set(border), key=border.count)
    pts = []
    for k, c in enumerate(px):
        if c[3] == 0 or c == bg:
            continue
        x, y = (k % gw + 0.5) * s, (k // gw + 0.5) * s
        pts.append(_apply(back, x, y))
    return (pts, per_m) if pts else None


def centre_floor(png: bytes, attrs: Any, radius_m: float) -> list[list[tuple[float, float]]] | None:
    """Where a robot's centre can be on its map picture (the Beacon program's reached floor seeded from a saved map,
    robot_beacon.async_seed_reached): its floor as map_masks reads it, the walls it saw taken off, read about every
    FOOT_SAMPLE_M and narrowed by radius_m (half the robot's width) all round, so the floor kept stays as far from a
    wall as a track's would. Rows of points in the robot's own units, each a run along the picture's row (a track
    each, never joined across a wall). None when the picture or its calibration cannot say. Pure, for the executor."""
    from PIL import Image, ImageChops, ImageFilter  # noqa: PLC0415 — Home Assistant ships Pillow
    pairs = _cal_pairs(attrs)
    if len(pairs) < 3 or calibration_empty(attrs):
        return None
    to_px = _solve_affine(pairs)
    back = invert(to_px) if to_px else None
    if back is None:
        return None
    per_m = 1.0 if math.dist(pairs[0][0], pairs[1][0]) < 50 else 1000.0     # Viomi's unit is the metre (as above)
    m_per_px = 1.0 / (per_m * math.sqrt(abs(to_px[0] * to_px[4] - to_px[1] * to_px[3])))
    got = map_masks(png, m_per_px)
    if got is None:
        return None
    w, h, foot, walls, _n = got
    s = max(1, round(FOOT_SAMPLE_M / m_per_px))
    gw, gh = w // s, h // s
    if gw < 3 or gh < 3:
        return None
    grid = ImageChops.subtract(foot, walls).crop((0, 0, gw * s, gh * s)).resize((gw, gh), Image.BOX)
    grid = grid.point(lambda v: 255 if v >= 128 else 0)
    k = math.ceil(radius_m / (s * m_per_px))
    if k > 0:
        grid = grid.filter(ImageFilter.MinFilter(2 * k + 1))
    px = grid.load()
    out: list[list[tuple[float, float]]] = []
    for j in range(gh):
        run: list[tuple[float, float]] = []
        for i in range(gw + 1):
            if i < gw and px[i, j]:
                run.append(_apply(back, (i + 0.5) * s, (j + 0.5) * s))
            elif run:
                out.append(run)
                run = []
    return out or None


def footprint_of(points: list[tuple[float, float]], per_m: float) -> dict[str, Any] | None:
    """The reached floor as a link keeps it: its FOOT_CELL_M cells in the robot's units, a bitmap row by row, packed
    ({cell, x0, y0, w, h, bits}). None for no points."""
    cell = FOOT_CELL_M * per_m
    cells = {(math.floor(x / cell), math.floor(y / cell)) for x, y in points}
    if not cells:
        return None
    i0, j0 = min(c[0] for c in cells), min(c[1] for c in cells)
    w, h = max(c[0] for c in cells) - i0 + 1, max(c[1] for c in cells) - j0 + 1
    bits = bytearray((w * h + 7) // 8)
    for i, j in cells:
        n = (j - j0) * w + (i - i0)
        bits[n >> 3] |= 1 << (n & 7)
    return {"cell": cell, "x0": i0, "y0": j0, "w": w, "h": h,
            "bits": base64.b64encode(zlib.compress(bytes(bits), 9)).decode("ascii")}


def _footprint_cells(fp: Any, grow: int = 0) -> tuple[set[tuple[int, int]], float] | None:
    try:
        cell, i0, j0, w, h = float(fp["cell"]), int(fp["x0"]), int(fp["y0"]), int(fp["w"]), int(fp["h"])
        bits = zlib.decompress(base64.b64decode(fp["bits"]))
    except (KeyError, TypeError, ValueError, zlib.error):
        return None
    if cell <= 0 or w <= 0 or h <= 0 or len(bits) < (w * h + 7) // 8 or w * h > MAX_MASK_PX:
        return None
    out = {(i0 + n % w, j0 + n // w) for n in range(w * h) if bits[n >> 3] >> (n & 7) & 1}
    if grow:
        out = {(i + di, j + dj) for i, j in out for di in range(-grow, grow + 1) for dj in range(-grow, grow + 1)}
    return out, cell


def footprint_share(points: list[tuple[float, float]], fp: Any) -> float | None:
    """How much of the floor the robot reaches now lies on the floor it reached when the link was made, a cell's
    give allowed: 1.0 in the same frame; well under for a map turned or moved (plan §16: the owner's P10 makes its map
    again on every run). None when the footprint cannot be read or there is nothing to compare."""
    got = _footprint_cells(fp, grow=1)
    if got is None or not points:
        return None
    cells, cell = got
    return sum((math.floor(x / cell), math.floor(y / cell)) in cells for x, y in points) / len(points)


def footprint_covers(fp: Any, poly: list[tuple[float, float]]) -> float | None:
    """How much of a room (its outline in the robot's units) the robot has reached: the share of its footprint's
    cells whose middle is inside the outline that are reached, a cell's give allowed. None without a readable
    footprint; 0.0 for a room smaller than a cell's middle or off the map."""
    got = _footprint_cells(fp)
    if got is None or len(poly) < 3:
        return None
    cells, cell = got
    grown = {(i + di, j + dj) for i, j in cells for di in (-1, 0, 1) for dj in (-1, 0, 1)}
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    n = hit = 0
    for i in range(math.floor(min(xs) / cell), math.floor(max(xs) / cell) + 1):
        for j in range(math.floor(min(ys) / cell), math.floor(max(ys) / cell) + 1):
            cx, cy = (i + 0.5) * cell, (j + 0.5) * cell
            inside = False
            for k in range(len(poly)):
                (x1, y1), (x2, y2) = poly[k - 1], poly[k]
                if (y1 > cy) != (y2 > cy) and cx < (x2 - x1) * (cy - y1) / (y2 - y1) + x1:
                    inside = not inside
            if inside:
                n += 1
                hit += (i, j) in grown
    return hit / n if n else 0.0


def _candidate(source: str, png: bytes, w: int, h: int, m_per_px: float, to_frac: list[float],
               rooms: list[dict], dock: dict | None, robot: dict | None, warnings: list[str]) -> dict[str, Any]:
    """The one candidate shape both formats come out as.

    Rooms are in picture FRACTIONS (points_frac) — what the commit pushes
    through the new map's placement — and, for the preview, in metres on the
    picture's own frame (points_m, origin at its top-left corner), the shape
    the Sweet Home 3D candidate has."""
    sx, sy = w * m_per_px, h * m_per_px
    for r in rooms:
        r["points_m"] = [[round(fx * sx, 3), round(fy * sy, 3)] for fx, fy in r["points_frac"]]
        r["level_id"] = None

    def spot(p):
        if not p:
            return None
        fx, fy = _apply(to_frac, p["x"], p["y"])
        return {"x_frac": round(fx, 6), "y_frac": round(fy, 6), "x_m": round(fx * sx, 3), "y_m": round(fy * sy, 3)}

    return {
        "source": source, "png": png, "width": w, "height": h,
        "m_per_px": m_per_px, "scale_x_m": round(sx, 4), "scale_y_m": round(sy, 4),
        "to_frac": to_frac, "to_m": [to_frac[0] * sx, to_frac[1] * sx, to_frac[2] * sx,
                                     to_frac[3] * sy, to_frac[4] * sy, to_frac[5] * sy],
        "levels": [], "rooms": rooms,
        "dock": spot(dock), "robot": spot(robot), "warnings": warnings,
    }


# ── RL: a robot's map lined up with a floor that already has rooms (contracts §8, 2026-11-27) ─────────────────────
REACH_STEP_M = 0.3           # the reached floor's samples at least this far apart...
REACH_SAMPLES = 2000         # ...and about this many at most
REACH_WALL_M = 0.1           # the walls' samples this far apart...
REACH_WALLS = 2500           # ...and this many at most
REACH_TOL = 24               # a pixel within this of a colour, in every channel, is that colour
REACH_MAX_PX = 12_000_000    # a robot's map picture larger than this is not read for its floor
OUTLINE_MAX = 600            # the outline the preview draws, in points at most
_NOT_A_COLOUR = (1, 2, 3, 4)


def map_masks(png: bytes, m_per_px: float) -> tuple[int, int, Any, Any, int] | None:
    """A robot's map picture as two masks (Pillow "L", 255 = yes): (width, height, foot: the floor it reached, walls:
    the walls it saw, the floor's pixels). The background is the commonest colour round the border, the floor reached is
    everything else, and the walls are the commonest colour along that floor's rim (the robot's lidar stops at walls;
    where that colour is most of the floor, the rim itself). None when the picture cannot be read or holds too little.
    reached_of and the robot's furniture (robot_furnish.grid_of) read a picture through this one rule."""
    from PIL import Image, ImageChops, ImageFilter  # noqa: PLC0415 — Home Assistant ships Pillow
    try:
        im = Image.open(io.BytesIO(png))
        w, h = im.size
        if not m_per_px or m_per_px <= 0 or w * h > REACH_MAX_PX or min(w, h) < 8:
            return None
        im = im.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    border: Counter = Counter()
    for box in ((0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h), (w - 1, 0, w, h)):
        for n, col in im.crop(box).getcolors(2 * (w + h)) or []:
            border[col] += n
    if not border:
        return None

    def off(col: tuple) -> Any:              # how far each pixel is from col: its largest channel difference
        r, g, b, a = ImageChops.difference(im, Image.new("RGBA", im.size, col)).split()
        return ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, a))

    foot = off(border.most_common(1)[0][0]).point(lambda v: 255 if v > REACH_TOL else 0)
    n_foot = foot.histogram()[255]
    if n_foot * m_per_px * m_per_px < 2.0:
        return None
    rim = ImageChops.subtract(foot, foot.filter(ImageFilter.MinFilter(3)))
    cols = [c for c in Image.composite(im, Image.new("RGBA", im.size, _NOT_A_COLOUR), rim).getcolors(1 << 22) or []
            if c[1] != _NOT_A_COLOUR]
    walls = rim
    if cols:
        wm = ImageChops.multiply(off(max(cols)[1]).point(lambda v: 255 if v <= REACH_TOL else 0), foot)
        if wm.histogram()[255] <= 0.6 * n_foot:
            walls = wm
    return w, h, foot, walls, n_foot


def reached_of(png: bytes, m_per_px: float) -> dict[str, Any] | None:
    """What a robot's map picture says it reached, for roomplan_import.fit_to_floor: {floor: samples of the floor it
    reached, walls: samples of the walls it saw, edges: its outline's edges, outline: that outline}, in the picture's
    metres from its top-left corner, y down (the candidate's points_m). Read from the picture alone, so a camera's own
    picture and the one parse_valetudo draws come the same way, in any colours: the background is the commonest
    colour round the border, the floor reached is everything else, and the walls are the commonest colour along that
    floor's rim (the robot's lidar stops at walls; where that colour is most of the floor, the rim itself). None when
    the picture cannot be read or holds too little."""
    from PIL import Image  # noqa: PLC0415 — Home Assistant ships Pillow
    got = map_masks(png, m_per_px)
    if got is None:
        return None
    w, h, foot, walls, n_foot = got

    def cells(mask: Any, step_m: float, least: int) -> tuple[list[tuple[int, int]], float, float]:
        k = max(1, int(round(step_m / m_per_px)))
        gw, gh = max(1, w // k), max(1, h // k)
        px = mask.resize((gw, gh), Image.BOX).load()
        return [(i, j) for j in range(gh) for i in range(gw) if px[i, j] >= least], w / gw * m_per_px, h / gh * m_per_px

    step = max(REACH_STEP_M, math.sqrt(n_foot * m_per_px * m_per_px / REACH_SAMPLES))
    fl, sx, sy = cells(foot, step, 128)
    floor = [(round((i + 0.5) * sx, 3), round((j + 0.5) * sy, 3)) for i, j in fl]
    wl, sx, sy = cells(walls, REACH_WALL_M, 1)
    wall = [(round((i + 0.5) * sx, 3), round((j + 0.5) * sy, 3)) for i, j in wl[::len(wl) // REACH_WALLS + 1]]
    ol, sx, sy = cells(foot, REACH_WALL_M, 128)
    ring = _outline(set(ol))
    if len(ring) > OUTLINE_MAX:
        ring = _simplify(ring, 3.0)
    outline = [(round(x * sx, 3), round(y * sy, 3)) for x, y in ring]
    if len(floor) < 12 or len(wall) < 12:
        return None
    return {"floor": floor, "walls": wall, "outline": outline,
            "edges": [(outline[i - 1], outline[i]) for i in range(len(outline))] if len(outline) >= 3 else []}


def fit_point(fit: dict, x_m: float, y_m: float) -> tuple[float, float]:
    """A point in the robot map picture's own metres (origin top-left) to world metres: R(rotation_rad)·p + origin,
    the placement model of fabric_truth.placement_metres with shear 0 (fabric_truth.py, placement_metres)."""
    c, s = math.cos(float(fit["rotation_rad"])), math.sin(float(fit["rotation_rad"]))
    return (c * x_m - s * y_m + float(fit["origin_x_m"]), s * x_m + c * y_m + float(fit["origin_y_m"]))


def compose_fit(to_m: list[float], fit: dict) -> list[float]:
    """The candidate's robot-units to picture-metres affine, followed by the fit: robot units to world metres."""
    a, b, c0, d, e, f = (float(v) for v in to_m)
    c, s = math.cos(float(fit["rotation_rad"])), math.sin(float(fit["rotation_rad"]))
    return [c * a - s * d, c * b - s * e, c * c0 - s * f + float(fit["origin_x_m"]),
            s * a + c * d, s * b + c * e, s * c0 + c * f + float(fit["origin_y_m"])]


def _floor_fits(cand: dict[str, Any], rooms_flat: dict, floor_id: str | None) -> tuple[dict, dict | None, dict]:
    """fit_robot_map's work, done once: the robot map's own rooms, the floor it reached (reached_of) and
    roomplan_import.fit_to_floor's answer for every floor with rooms (and floor_id): (fits by floor, reached, mine)."""
    from . import roomplan_import as RP  # noqa: PLC0415
    mine = {r["name"]: r["points_m"] for r in cand.get("rooms") or [] if len(r.get("points_m") or []) >= 3}
    reached = reached_of(cand["png"], cand["m_per_px"])
    floors = {str(g.get("floor_id") or DEFAULT_FLOOR_ID) for g in (rooms_flat or {}).values() if isinstance(g, dict)}
    fits = {fid: RP.fit_to_floor(mine, RP.floor_rooms_m(rooms_flat, fid), reached)
            for fid in floors | ({floor_id} if floor_id else set())}
    return fits, reached, mine


def lineup_fit(cand: dict[str, Any], rooms_flat: dict) -> dict[str, Any]:
    """Pure (an executor job): the robot card's line-up (robot_lineup.py), the import preview's fit tried on every
    floor that has rooms at once, the best kept. {floor_id: the floor that fits best (None: none fits), fit and
    fit_needs: fit_robot_map's for that floor, second: the best score of any other floor (None: no other fits),
    floors: how many floors have rooms}."""
    fits, reached, mine = _floor_fits(cand, rooms_flat, None)
    scored = sorted(((f["score"], fid) for fid, f in fits.items() if f and not f.get("mirrored")), reverse=True)
    if not scored:
        return {"floor_id": None, "fit": None, "fit_needs": None, "second": None, "floors": len(fits)}
    best = scored[0][1]
    got = fit_robot_map(cand, rooms_flat, best, _done=(fits, reached, mine))
    return {"floor_id": best, **got, "second": scored[1][0] if len(scored) > 1 else None, "floors": len(fits)}


def fit_robot_map(cand: dict[str, Any], rooms_flat: dict, floor_id: str, _done: tuple | None = None) -> dict[str, Any]:
    """Pure (an executor job): where a robot's map belongs on a floor that already has rooms, for the import preview
    to show and an administrator to confirm. Placed by roomplan_import.fit_to_floor on the floor it reached and the
    walls it saw (reached_of), so a map with no rooms of its own (an unsaved map) fits too. Every floor with rooms is
    tried, and a map that fits another floor clearly better is not offered for this one. {fit: {origin_x_m,
    origin_y_m, rotation_rad, score, inside, walls, matches: [{segment_id, robot_name, room}] each robot room's
    PadSpan room ("" between rooms), outline_m: its reached floor's outline in world metres, dock_m: its dock there or
    None} or None; fit_needs: None, or {robot_rooms, floor_rooms, why: "no_place" | "other_floor" | "mirrored",
    floor_best: the floor that fits clearly better, or None}}. _done: _floor_fits's answer already worked out
    (lineup_fit), so every floor is fitted once."""
    from . import roomplan_import as RP  # noqa: PLC0415
    fits, reached, mine = _done if _done is not None and floor_id in _done[0] else _floor_fits(cand, rooms_flat, floor_id)
    fit = fits.get(floor_id)
    other = max(((f["score"], fid) for fid, f in fits.items() if fid != floor_id and f and not f.get("mirrored")),
                default=None)
    why = None
    if fit and fit.get("mirrored"):
        why = "mirrored"                                  # a frame read the wrong way round: never linked
    elif other and other[0] > (fit["score"] if fit else 0.0) + RP.FIT_CLEAR:
        why = "other_floor"
    elif not fit:
        why = "no_place"
    if why:
        return {"fit": None, "fit_needs": {"robot_rooms": len(mine), "floor_rooms": len(RP.floor_rooms_m(rooms_flat, floor_id)),
                                           "why": why, "floor_best": other[1] if why == "other_floor" else None}}
    put = lambda x, y: [round(v, 3) for v in fit_point(fit, x, y)]  # noqa: E731
    dock = cand.get("dock")
    return {"fit": {**{k: fit.get(k) for k in ("origin_x_m", "origin_y_m", "rotation_rad", "score", "inside", "walls")},
                    "matches": fit_matches(cand, fit, rooms_flat, floor_id),
                    "outline_m": [put(x, y) for x, y in (reached or {}).get("outline") or []],
                    "dock_m": put(dock["x_m"], dock["y_m"]) if dock else None},
            "fit_needs": None}


def fit_matches(cand: dict[str, Any], fit: dict, rooms_flat: dict, floor_id: str) -> list[dict[str, Any]]:
    """Each of the robot map's rooms and the PadSpan room its middle lands in through the fit ("" between rooms):
    [{segment_id, robot_name, room}], the link's room_match."""
    from .subzones import room_at  # noqa: PLC0415
    out = []
    for r in cand.get("rooms") or []:
        pts = r.get("points_m") or []
        if len(pts) >= 3:
            x, y = fit_point(fit, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            out.append({"segment_id": r.get("segment_id"), "robot_name": r["name"], "room": room_at(rooms_flat, floor_id, x, y)})
    return out


def candidate_for_client(c: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in c.items() if k not in ("png", "footprint", "dock_pose")}   # the reached floor and the
    # dock's pose stay server-side (the link keeps them; the panel draws neither)
    out["png_base64"] = base64.b64encode(c["png"]).decode("ascii")
    return out


def robot_spot(source: str, payload: Any) -> dict | None:
    """The robot's spot in vacuum units from what a link reads each tick:
    a ValetudoMap (robot_position) or camera attributes (vacuum_position)."""
    if source == "valetudo":
        ents = payload.get("entities") if isinstance(payload, dict) else None
        return _point_entity(ents, "robot_position") if isinstance(ents, list) else None
    if isinstance(payload, dict):
        v = payload.get("vacuum_position")
        xy = _xy(v)
        if xy:
            a = v.get("a")
            return {"x": xy[0], "y": xy[1], "a": float(a) if isinstance(a, (int, float)) else None}
    return None


def room_of(hass, floor_id: str, x_m: float, y_m: float) -> str:
    """The PadSpan room this point is in on that floor ("" when none, or no fabric): subzones.room_at on the fabric's
    rooms. The one "which PadSpan room is this point in" helper (robot contracts §3.1)."""
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    if fab is None or not hasattr(fab, "rooms_flat"):
        return ""
    from .subzones import room_at  # noqa: PLC0415
    return room_at(fab.rooms_flat(), str(floor_id or ""), x_m, y_m)


# ── the store: link, walker, review pile ────────────────────────────────────

# A Bluetooth address at the end of what was typed for the tag on the robot (":" or "-" between its six pairs).
_TAG_ADDRESS = re.compile(r"(?:.*[^0-9A-F])?((?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2})")


def tag_address(text) -> str | None:
    """The tag on the robot, as the address its readings are kept under: the address itself, or PadSpan's own name
    for the device as its lists show it (ble:<address>, ibeacon:<uuid>:<major>:<minor>:<address>). "" (no tag) stays
    "". None: no address in it, so it would never be heard (an iBeacon id without its address, a name); before
    2026-11-29 such a value was kept, cut to 40 characters, and the card said only that the tag was not heard."""
    s = str(text or "").strip().upper()
    if not s:
        return ""
    m = _TAG_ADDRESS.fullmatch(s)
    return m.group(1).replace("-", ":") if m else None


def _default_data() -> dict[str, Any]:
    return {
        "link": None,                          # set by an import commit, off until turned on
        "walker": {"enabled": False, "tag": ""},
        "pending": [],                          # the review pile — never calibration
        "robot": {"url": ""},                   # the robot's Valetudo address, for its card and runs
        "runs": [],                             # room location runs (vacuum_run.py), the last few
        "wifi": {"readings": [], "robot_ip": ""},   # the robot's Wi-Fi at each run spot (vacuum_run.py); "moving"
                                                    # added once it reads while it cleans (vacuum_moving.py)
        "furnish": {},                          # the furniture its map shows, render by render (robot_furnish.py)
        "fleet": [],                            # robot 1's only: the robots added after it (robot_fleet.py)
    }


class VacuumStore:
    """padspan_ha.vacuum — what the robot-vacuum import keeps. Not calibration.

    One per robot (robot_fleet.py, 2026-12-01): robot 1's is padspan_ha.vacuum as it always was; an added robot's is
    padspan_ha.vacuum.<id>, with its own login file."""

    robot_id = "1"          # a store made without one (before the fleet; the tests' stores) is robot 1's
    gone = False            # a robot removed (robot_fleet._retire): nothing of it is saved any more

    def __init__(self, hass, robot_id: str = "1") -> None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        from .robot_fleet import auth_key, store_key  # noqa: PLC0415 — it imports this module
        self.hass = hass
        self.robot_id = robot_id
        self.store = Store(hass, 1, store_key(robot_id))
        self.auth_store = Store(hass, 1, auth_key(robot_id))
        self.data: dict[str, Any] = _default_data()
        self.auth: dict[str, str] = {"user": "", "password": ""}
        self.live: dict[str, Any] | None = None
        self.preview: dict[str, Any] | None = None   # the last parsed candidate, for its commit
        self._last_spot: tuple[float, float, str] | None = None
        self._unsub = None

    async def async_load(self) -> None:
        loaded = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        if isinstance(loaded, dict):
            base = _default_data()
            base.update({k: loaded[k] for k in base if k in loaded})
            self.data = base
            # A tag kept as typed before 2026-11-29 (ble:<address>, its own name in PadSpan's lists) is kept as its
            # address, so it is heard after the update; one with no address in it stays as it was.
            wk = base.get("walker")
            if isinstance(wk, dict) and isinstance(wk.get("tag"), str) and tag_address(wk["tag"]):
                wk["tag"] = tag_address(wk["tag"])
        auth = await async_load_readable(self.auth_store, lambda d: isinstance(d, dict))
        if isinstance(auth, dict):
            self.auth = {"user": str(auth.get("user") or ""), "password": str(auth.get("password") or "")}

    async def async_save(self) -> None:
        if self.gone:
            return                  # its files were deleted: a late save would leave one behind (review 2026-12-01)
        await self.store.async_save(self.data)

    def schedule_save(self) -> None:
        """Saved once, SAVE_DELAY_S after the first of many small changes (Home Assistant
        writes a pending one when it stops)."""
        if self.gone:
            return
        self.store.async_delay_save(lambda: self.data, SAVE_DELAY_S)

    async def async_save_auth(self, user: str, password: str) -> None:
        self.auth = {"user": user, "password": password}
        if self.gone:
            return
        await self.auth_store.async_save(self.auth)

    def basic_auth(self) -> tuple[str, str] | None:
        """(user, password) for the robot's Valetudo, or None when none is set."""
        a = getattr(self, "auth", None) or {}
        return (a["user"], a.get("password") or "") if a.get("user") else None

    # The link ---------------------------------------------------------------
    def link_on(self) -> bool:
        lk = self.data.get("link")
        return bool(isinstance(lk, dict) and lk.get("enabled") and lk.get("map_id"))

    def start(self) -> None:
        """Read the robot every TICK_S — only while a link is on."""
        self.stop()
        # The Beacon improvement program: its listeners while on, and once per run its restart recovery (robot_beacon.py).
        from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module
        beacon_for(self).start()
        # A clean that stops on an error is sent home (robot_home.py), with or without a map linked.
        from .robot_home import home_for  # noqa: PLC0415 — it imports this module
        home_for(self).start()
        if not self.link_on():
            return
        from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415

        async def _tick(_now=None):
            try:
                await self.async_tick()
            except Exception:  # noqa: BLE001 — a robot that cannot be read is not an error
                _quiet_error("vacuum_import:tick")
                _LOGGER.debug("Vacuum read failed", exc_info=True)
        self._unsub = async_track_time_interval(self.hass, _tick, timedelta(seconds=TICK_S))

    def stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        mw = getattr(self, "_moving", None)
        if mw is not None:
            mw.cancel()
        bk = getattr(self, "_beacon", None)
        if bk is not None:
            bk.cancel()              # a reading going in this run is resumed (never a saved one: that is start()'s)
        hw = getattr(self, "_home", None)
        if hw is not None:
            hw.cancel()
        self.live = None
        self._last_spot = None

    async def async_read_payload(self, link: dict) -> Any:
        kind, ref = link.get("read"), link.get("ref") or ""
        if kind == "url":
            return await fetch_url_json(self.hass, ref, self.basic_auth())
        if kind == "camera_png":
            png = await camera_image(self.hass, ref)
            # Unpacking a few MB of map JSON every tick: off the event loop.
            return await self.hass.async_add_executor_job(extract_valetudo_json, png)
        if kind == "camera_attrs":
            st = self.hass.states.get(ref)
            if not st:
                return None
            d, objs = plain_attrs(st.attributes)
            if objs:
                robot_count_daily(self.hass, "attrs_objects")
            return d or None
        return None

    async def _clean_status(self, lk: dict) -> tuple[str | None, bool]:
        """(its status, docked mid-clean to recharge) for _furnish_after_clean: its vacuum entity's state where the link
        names one; else, for a robot running Valetudo at its address and only where Furnish can show its furniture
        (robot_furnish.allowed), its driver's status (the owner, 2026-12-01: every kind gets the after-clean read).
        A status that cannot be read: None."""
        eid = lk.get("vacuum_entity") or ""
        if eid:
            st = self.hass.states.get(eid)
            # Docked to recharge in the middle of a clean, it goes on afterwards: Tasshack's Dreame says so with its
            # cleaning_paused attribute. The clean is still going, so nothing is read yet.
            return getattr(st, "state", None), (getattr(st, "attributes", None) or {}).get("cleaning_paused") is True
        from .robot_furnish import allowed  # noqa: PLC0415 — it imports this module
        from . import vacuum_run as vr  # noqa: PLC0415 — it imports this module
        if not vr.robot_base(self) or not allowed(self.hass, self):
            return None, False
        try:
            # At most FURNISH_STATUS_S (review 2026-12-01): an unreachable robot never holds the tick up for long.
            return (await asyncio.wait_for(vr.driver_for(self.hass, self).state(), FURNISH_STATUS_S)).get("status"), False
        except Exception:  # noqa: BLE001 — not read this tick: nothing said about its clean
            _quiet_error("vacuum_import:clean_status")
            return None, False

    async def _furnish_after_clean(self, lk: dict) -> None:
        """A clean that has just ended (cleaning or returning, now docked or idle): its map is read for the furniture
        it shows (robot_furnish.async_read, which keeps to its own gate), once, off this tick."""
        state, paused = await self._clean_status(lk)
        if state is None:
            return                                    # not read this tick: what it was doing is kept
        was = getattr(self, "_was_cleaning", False)
        self._was_cleaning = state in ("cleaning", "returning") or (was and paused)
        if was and not paused and state in ("docked", "idle") and hasattr(self.hass, "async_create_task"):
            from .robot_furnish import async_read  # noqa: PLC0415 — it imports this module
            self.hass.async_create_task(async_read(self.hass, self, force=True))

    async def _anchor_mapping(self, lk: dict) -> dict:
        """PadSpan's own mapping run (Map this floor marks it, ws_robot_setup: self._mapping_run), while its mark is
        fresh (MAPPING_MARK_S): once the robot is seen mapping, its new map is lined up from its dock
        (robot_dreame.DreameDriver.anchor_on_dock), at most once a run, so its place on the maps, the walker and the
        Beacon program's readings stay in the house's frame while it maps, the program on or off (the owner,
        2026-11-30). Asked every tick until then, and only on a dock that reads the same on two ticks running: the
        camera may show no dock, or the old map's, for its first seconds, and a line-up is made once. Back on its
        dock with the mapping over, a link lined up this run takes the map the robot saved, its saved map is lined up
        with the floor as the card's line-up step does (robot_lineup.async_after_mapping), and once that is worked out
        the mark goes (MAPPING_DOCKED_S). Someone else's mapping run, or a clean, has no mark and is never lined
        up. The link to use."""
        mark = getattr(self, "_mapping_run", None)
        if not isinstance(mark, dict):
            return lk
        if time.time() - float(mark.get("at") or 0) > MAPPING_MARK_S:
            self._mapping_run = None
            return lk
        from .vacuum_run import driver_for  # noqa: PLC0415 — it imports this module
        drv = driver_for(self.hass, self)
        if not hasattr(drv, "anchor_on_dock"):
            return lk
        phase = drv.mapping_now()
        if phase == "mapping":
            mark["seen"] = True
        if not mark.get("seen"):
            return lk                                 # pressed, not mapping yet
        if phase == "docked":
            # The map it saves on its dock can show a little after it docks: a link lined up this run takes it until
            # MAPPING_DOCKED_S after, then the mark goes.
            mark["docked_at"] = mark.get("docked_at") or time.time()
            mid = drv.map_id_now()
            if mark.get("anchored") and mid and lk.get("robot_map_id") != mid:
                lk["robot_map_id"] = mid
                await self.async_save()
            # Its map saved: lined up with the floor itself, as the card's line-up step does, with no press, and
            # linked where that is sure and agrees with the line-up from its dock (robot_lineup.py).
            from .robot_lineup import async_after_mapping  # noqa: PLC0415 — it imports this module
            await async_after_mapping(self.hass, self, drv, mark)
            # The mark stays until its line-up has been worked out (a saved map can show late): then for
            # MAPPING_DOCKED_S, or MAPPING_MARK_S from the press at most.
            if mark.get("lined") and time.time() - mark["docked_at"] >= MAPPING_DOCKED_S:
                self._mapping_run = None
            return self.data.get("link") if isinstance(self.data.get("link"), dict) else lk
        mark["docked_at"] = None
        if mark.get("anchored"):
            return lk
        pose = drv.charger_pose()
        steady, mark["pose"] = pose is not None and pose == mark.get("pose"), pose
        if not steady:
            return lk                                 # its dock as it reads now, to be read the same next tick
        new = drv.anchor_on_dock(lk)
        if new is None:
            return lk
        self.data["link"] = new
        mark["anchored"] = True
        await self.async_save()
        drv.count("map_anchored")
        return new

    async def async_tick(self) -> None:
        lk = self.data.get("link")
        # Without the Robot vacuum add-on (licensed): no spot, no walker, no Wi-Fi while it cleans. The link and what
        # it stored stay, and come back with a key.
        if not self.link_on() or not licensed(self.hass):
            self.live = None
            return
        await self._furnish_after_clean(lk)
        try:
            lk = await self._anchor_mapping(lk)
        except Exception:  # noqa: BLE001 — a line-up that could not be worked out leaves the link as it was
            _quiet_error("vacuum_import:anchor")
        t_read = time.time()
        payload = await self.async_read_payload(lk)
        spot = robot_spot(lk.get("format") or "", payload)
        if not spot:
            return
        to_m = lk.get("to_m")
        if not isinstance(to_m, list) or len(to_m) != 6:
            return
        m = _apply(to_m, spot["x"], spot["y"])
        if (self.data.get("link") or {}).get("to_m") != to_m:
            return                 # its link changed while it was read (a floor moved under it): this spot is in the frame left
        self.live = {"x_m": round(m[0], 3), "y_m": round(m[1], 3), "floor_id": lk.get("floor_id"),
                     "map_id": lk["map_id"],
                     "angle": spot.get("a"), "entity_id": lk.get("vacuum_entity") or "", "ts": time.time()}
        if lk.get("read") == "camera_attrs":
            robot_count_daily(self.hass, "attrs_pose_ok")
        # How far its clean has got, for the badge on its icon (robot_progress.py): in-process only, never a request.
        from .robot_progress import progress  # noqa: PLC0415 — it imports this module
        from .vacuum_run import driver_for  # noqa: PLC0415
        try:
            prog = progress(self.hass, self, driver_for(self.hass, self))
        except Exception:  # noqa: BLE001 — no driver here: no number
            _quiet_error("vacuum_import:progress")
            prog = None
        if prog:
            self.live["progress"] = {"pct": prog["pct"], "source": prog["source"]}
        await self.async_walk(m[0], m[1], lk)
        # Wi-Fi while it cleans (off unless the owner turned it on): the position just read, and when
        # Valetudo was asked for it; a camera's picture is of an unknown moment, so its own map read then.
        from .vacuum_moving import moving_for  # noqa: PLC0415 — it imports this module
        moving_for(self).after_tick(t_read if lk.get("read") == "url" else None, m, to_m)
        # The Beacon improvement program (robot_beacon.py; off unless the owner turned it on): the truth track, natural
        # stills and the pause decision, from the spot just read.
        from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module
        try:
            await beacon_for(self).async_after_tick(m, lk, spot, payload)
        except Exception:  # noqa: BLE001 — the program's trouble is never the tick's
            _quiet_error("robot_beacon:tick")

    # The walker ---------------------------------------------------------------
    async def async_walk(self, x_m: float, y_m: float, lk: dict) -> dict | None:
        """At a spot the robot stood still on, a PENDING point — never a calibration point."""
        wk = self.data.get("walker") or {}
        tag = str(wk.get("tag") or "").strip().upper()
        fl = str(lk.get("floor_id") or "")
        prev, self._last_spot = self._last_spot, (x_m, y_m, fl)
        if getattr(self, "_beacon", None) is not None and self._beacon.holding():
            return None              # a program pause is never a walker point (R10; contracts §21.6.9)
        if not wk.get("enabled") or not tag:
            return None
        if not prev or prev[2] != fl or math.hypot(x_m - prev[0], y_m - prev[1]) > WALK_STILL_M:
            return None
        pend = self.data.setdefault("pending", [])
        if len(pend) >= PENDING_MAX:
            return None
        if any(p.get("floor_id") == fl and math.hypot(p["x_m"] - x_m, p["y_m"] - y_m) < WALK_APART_M for p in pend):
            return None
        from .calibration_store import MIN_SCANNER_SAMPLES  # noqa: PLC0415
        readings = [r for r in tag_samples(self.hass, tag, TICK_S + 2) if len(r["rssi_samples"]) >= MIN_SCANNER_SAMPLES]
        if len(readings) < WALK_MIN_SOURCES:
            return None
        point = {"id": f"vp_{os.urandom(5).hex()}", "x_m": round(x_m, 3), "y_m": round(y_m, 3),
                 "floor_id": fl, "map_id": lk["map_id"], "tag": tag,
                 "collected_at": datetime.now(timezone.utc).isoformat(), "scanner_readings": readings}
        pend.append(point)
        await self.async_save()
        return point

    def pending_list(self) -> list[dict]:
        return list(self.data.get("pending") or [])

    def take_pending(self, point_id: str) -> dict | None:
        pend = self.data.get("pending") or []
        for i, p in enumerate(pend):
            if p.get("id") == point_id:
                return pend.pop(i)
        return None


def tag_samples(hass, tag: str, window_s: float) -> list[dict]:
    """The tag's raw RSSI samples per scanner over the last window_s seconds
    (bluetooth_live's median-of-N buffers, the same ones the beacon
    auto-calibration buffer is filled from)."""
    from .bluetooth_live import DATA_KEY, _now  # noqa: PLC0415
    bl = hass.data.get(DOMAIN, {}).get(DATA_KEY)
    samples = getattr(bl, "_rssi_samples", None)
    if not isinstance(samples, dict):
        return []
    per = next((v for k, v in samples.items() if str(k).upper() == tag), None) or {}
    cutoff = _now() - timedelta(seconds=window_s)
    out = []
    for src, dq in per.items():
        vals = [float(r) for (t, r) in list(dq) if t >= cutoff]
        if vals and src != "_unknown":
            out.append({"source": str(src), "rssi_samples": vals})
    return out


async def camera_image(hass, entity_id: str) -> bytes:
    """A map entity's picture: a camera's through the camera component; an image entity's (Roborock Custom Map's map,
    rcm/image.py:392-419) through the image component's async_get_image (Home Assistant 2025.10 on), else, on an older
    Home Assistant, the entity's own async_image as that helper calls it (image/__init__.py:91-121)."""
    if entity_id.startswith("image."):
        try:
            from homeassistant.components.image import async_get_image as image_get  # noqa: PLC0415
        except ImportError:
            image_get = None
        if image_get is not None:
            return (await image_get(hass, entity_id, timeout=15)).content
        comp = hass.data.get("image")
        ent = comp.get_entity(entity_id) if comp is not None else None
        if ent is None:
            raise VacuumImportError(f"{entity_id} is not in Home Assistant")
        async with asyncio.timeout(15):
            got = await ent.async_image()
        if not got:
            raise VacuumImportError(f"{entity_id} has no picture yet")
        return got
    from homeassistant.components.camera import async_get_image  # noqa: PLC0415
    img = await async_get_image(hass, entity_id, timeout=15)
    return img.content


async def read_link_map(hass, lk: dict, auth: tuple[str, str] | None = None) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The robot's map as it is now, from where its link reads it: (its candidate, parse_valetudo's or
    parse_calibrated_camera's; the camera's attributes, {} for a ValetudoMap), or None for a link that reads neither a
    camera nor an address. Raises VacuumImportError as the parsers do. vacuum_run.frame_moved (a camera link) and the
    robot's furniture (robot_furnish.async_read) read through it."""
    kind, ref = lk.get("read"), lk.get("ref") or ""
    if not ref:
        return None
    if kind == "url":
        vmap = await fetch_url_json(hass, ref, auth)
        return await hass.async_add_executor_job(parse_valetudo, vmap), {}
    if kind not in ("camera_png", "camera_attrs"):
        return None
    png = await camera_image(hass, ref)
    if kind == "camera_png":
        got = await hass.async_add_executor_job(extract_valetudo_json, png)
        if got is None:
            raise VacuumImportError("The camera's picture holds no map")
        return await hass.async_add_executor_job(parse_valetudo, got), {}
    st = hass.states.get(ref)
    attrs, _ = plain_attrs(st.attributes) if st else ({}, False)
    return await hass.async_add_executor_job(parse_calibrated_camera, attrs, png), attrs


async def fetch_url_json(hass, url: str, auth: tuple[str, str] | None = None) -> Any:
    """GET a Valetudo map from the robot's REST API (the address the user gave).

    Never this machine itself nor a link-local address (util.async_check_address,
    on every address the name resolves to: AddressRefused), and a redirect is
    not followed: it could lead to either. `auth`: Valetudo's basic-auth
    user and password, when the owner turned it on there."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415
    import aiohttp  # noqa: PLC0415
    await async_check_address(hass, url, "the robovac")
    async with async_get_clientsession(hass).get(url, timeout=aiohttp.ClientTimeout(total=15), allow_redirects=False,
                                                 auth=aiohttp.BasicAuth(*auth) if auth else None) as resp:
        if 300 <= resp.status < 400:
            raise VacuumImportError(f"The robovac's address sent PadSpan on to another address (HTTP {resp.status}). "
                                    "Give the robovac's own address instead.")
        if resp.status != 200:
            raise VacuumImportError(f"The robovac answered HTTP {resp.status}")
        raw = await read_capped(resp)
    # A few MB of JSON every tick with the link on: parsed off the event loop.
    return await hass.async_add_executor_job(_json_answer, raw)


async def read_capped(resp, cap: int = MAX_JSON_BYTES) -> bytes:
    """A reply's whole body, refused once it passes `cap`. content.read(n)
    gives only what has arrived so far, and a map over Wi-Fi comes in pieces:
    read that way it was cut off and "not JSON" (review, 2026-11-24)."""
    if (resp.content_length or 0) > cap:
        raise VacuumImportError("The map is too large")
    buf = bytearray()
    async for chunk in resp.content.iter_chunked(256 * 1024):
        buf += chunk
        if len(buf) > cap:
            raise VacuumImportError("The map is too large")
    return bytes(buf)


def _json_answer(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise VacuumImportError("The robovac's answer is not JSON") from exc


def valetudo_map_url(url: str) -> str:
    """A robot's address (or its map URL) as the map URL. http(s) only; a
    query or fragment in it is dropped, so it cannot take the map's path."""
    u = str(url or "").strip().rstrip("/")
    if not u.lower().startswith(("http://", "https://")):
        raise VacuumImportError("The robovac's address must start with http:// or https://")
    return address_url(u, "/api/v2/robot/state/map")


def room_of(hass, floor_id: str, x_m: float, y_m: float) -> str:
    """The PadSpan room on that floor a point in world metres is in, "" in none (and without a fabric): the one
    "which room is this" helper for a robot's places (contracts §3.1), subzones.room_at on the fabric's rooms."""
    from .const import DATA_FABRIC  # noqa: PLC0415
    from .subzones import room_at  # noqa: PLC0415
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    rooms = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else None
    return room_at(rooms, str(floor_id or ""), x_m, y_m) if rooms else ""


def live_position(hass, vs=None) -> dict | None:
    """The linked robot's spot for the live snapshot, or None (no link, off, stale). vs: that robot's store; none
    given, robot 1's (robot_fleet.py)."""
    vs = vs if vs is not None else hass.data.get(DOMAIN, {}).get(DATA_VACUUM)
    live = getattr(vs, "live", None)
    if not live or not vs.link_on() or time.time() - float(live.get("ts") or 0) > LIVE_STALE_S:
        return None
    return dict(live)
