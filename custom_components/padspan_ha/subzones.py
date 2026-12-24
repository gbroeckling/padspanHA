# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""
Sub-zones — named areas inside a room (the bed, the couch, the desk)
=====================================================================
A sub-zone is a polygon or a circle in fabric metres on one floor. Each one
gets binary_sensor.padspan_<name>_occupied and sensor.padspan_<name>_who.

Who is in one is read from the position every labelled tag already has
(x_m / y_m / floor_id on the presence coordinator's objects) AFTER the
coordinator's update: nothing here changes how a position or a room is
worked out, and nothing here is read by positioning or calibration.

So it does not flap on a noisy position, a tag enters only once it is
enter_m inside the edge, leaves only once it is leave_m outside it (or has
no position, is away or on another floor), and either change has to hold
for dwell_s before it counts.

A sub-zone can also have a presence sensor of its own (an mmWave zone such
as an Aqara FP2's "Sofa", or an LD2450 zone): "Bluetooth says who, the
sensor says when". While that sensor is on, a labelled tag whose room is the
sub-zone's room counts as in it even if its position isn't (yet) there; with
the sensor off, the position decides as before. It only ever adds: nothing
positioning or calibration reads changes. Per sub-zone, and unset unless
someone picks a sensor.

A radar that measures distance (an LD2410, the ESPHome ld2410 platform) is
the same idea one step on: "Bluetooth says who, the radar says how far". The
owner places it on the plan in the same tool and links its presence sensor
and one distance sensor (moving, still or detection distance), optionally
the way it faces. While it sees someone, its distance is fresh, and exactly
one labelled tag is in its room, that tag is SHOWN on the ring at that
distance (inside the room, and inside the radar's arc when it has a facing),
at the point of the ring nearest where Bluetooth put it (radar_overlay).
Only the screen's copy of the position moves (the live snapshot): the
coordinator's objects, the room, the floor, sub-zones, Location checks and
calibration never see it. Two or more tags in the room: the radar can't say
whose distance it is, and nothing moves. Per radar, and none unless the
owner places one.

Off by default: settings.subzones_enabled. Nothing is written (no file in
.storage, so backups are as they were) and no entity exists until a user
adds a sub-zone.

Data layout in .storage/padspan_ha.subzones:
  {"zones": {"sz_<8 hex>": {
      "id", "name", "floor_id", "room",         # room: where it was drawn (its presence sensor's room)
      "type": "poly"|"circle", "points_m" | "cx_m"/"cy_m"/"r_m",
      "enter_m", "leave_m", "dwell_s",
      "piece_id": "fur_…"|None,                 # made from that Live Aboard piece
      "sensor": "binary_sensor.…"|None}},       # its presence sensor (see above)
   "radars": {"rd_<8 hex>": {                   # only once one is placed
      "id", "floor_id", "room", "x_m", "y_m",   # room: the one its spot is in
      "facing_deg": float|None,                 # metres' frame (atan2(dy, dx)); None: all round
      "presence": "binary_sensor.…"|None, "distance": "sensor.…"|None}}}

WebSocket (ws_subzones.py, admin): padspan_ha/subzones_list, subzone_add,
subzone_update, subzone_remove, subzone_from_piece, radar_add, radar_update,
radar_remove.
"""
from __future__ import annotations

import asyncio
import math
import re
import secrets
import time
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DATA_FABRIC, DATA_SETTINGS, DATA_SUBZONES, DOMAIN, SUBZONES_STORE_KEY
from .entity_attributes import shown_to_everyone
from .quiet_errors import note as _quiet_error

MAX_ZONES = 200
NAME_MAX = 40
ENTER_M, LEAVE_M, DWELL_S = 0.1, 0.3, 5.0        # the defaults a new sub-zone gets
MARGIN_MAX_M, DWELL_MAX_S = 3.0, 600.0
_TRACKED_KINDS = ("ble", "private_ble", "ibeacon")   # sensor._should_track: the labelled ones
_MONITOR = "subzone_monitor"
_LOAD_LOCK = "_subzones_load_lock"
_SENSOR_RE = re.compile(r"^binary_sensor\.[a-z0-9_]{1,120}$")
_DISTANCE_RE = re.compile(r"^sensor\.[a-z0-9_]{1,120}$")
MAX_RADARS = 50
RADAR_ARC_DEG = 120.0          # an LD2410's field of view: 60° either side of where it faces
RADAR_FRESH_S = 60.0           # a distance read this recently counts, or one read since its presence came on
RADAR_MAX_M = 15.0             # past any such radar's reach: a reading further than this is not one
RADAR_INSET_M = 0.2            # the spot shown keeps this far off the walls where the ring allows
RADAR_PROBE_M = 0.3            # a radar's room is read this far ahead of it, the way it faces
RADAR_ROBOT_M = 0.3            # a robovac this close to a radar's room (its spot is rough) is in it
RADAR_DOCK_M = 0.5             # ...and, its status unknown, out once this far from its dock
RADAR_LAPSE_S = 60.0           # a refusal (someone left, the robovac passed) lapses this long after, presence kept on
RADAR_ROBOT_EARLY_S = 20.0     # the robovac is seen in a room up to a live-spot tick (10 s) and a screen's poll after it
#                                came in (someone leaving is seen as late, by Bluetooth: radar_refused)
RADAR_TAG_FADE_S = 15.0        # a tag's say in where on the ring fades out from RADAR_FRESH_S - this to + this
_ROBOT_OUT = frozenset({"cleaning", "returning", "moving", "manual_control"})   # a robovac's statuses that move it
_UNIT_M = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}


class ZoneError(ValueError):
    """A sub-zone that cannot be stored; the text is for the person."""


def enabled(hass: HomeAssistant) -> bool:
    """The master switch, settings.subzones_enabled (default off)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return bool(((st.data if st else {}) or {}).get("subzones_enabled", False))


# ── Geometry ──────────────────────────────────────────────────────────────────

def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    t = 0.0 if ll <= 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _in_poly(x: float, y: float, pts: list) -> bool:
    inside, n = False, len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def depth_m(zone: dict, x: float, y: float) -> float:
    """How far inside the sub-zone's edge a point is, in metres: positive
    inside, negative outside."""
    if zone.get("type") == "circle":
        return float(zone["r_m"]) - math.hypot(x - float(zone["cx_m"]), y - float(zone["cy_m"]))
    pts = zone.get("points_m") or []
    d = min(_seg_dist(x, y, *pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts)))
    return d if _in_poly(x, y, pts) else -d


_SECTIONAL_SIDES = {"l_left": (-1,), "l_right": (1,), "u": (-1, 1)}
_SECTIONAL_MIN_M = 0.2


def _sectional_m(v: Any) -> float:
    """A sectional sofa's run depth or return width as the builders read it: 0.6 to 1.2 m, else 0.9."""
    try:
        f = float(v.strip() if isinstance(v, str) else v) if not isinstance(v, bool) else math.nan
    except (TypeError, ValueError):
        f = math.nan
    return min(1.2, max(0.6, f)) if math.isfinite(f) else 0.9


def piece_footprint(piece: dict) -> list[list[float]]:
    """A Live Aboard piece's footprint on its floor: its four corners, centred
    on x_m/y_m, width across and depth to the front, turned by its rotation
    (the same frame as house3d_store.piece_point and live_aboard_pieces.js
    boxOf); a sectional sofa's L (6 corners) or U (8), as
    live_aboard_pieces.js outlineOf draws it."""
    r = piece.get("recipe") or {}
    w, d = float(r.get("width_m") or 0), float(r.get("depth_m") or 0)
    hw, hd = w / 2, d / 2
    t = math.radians(float(piece.get("rotation") or 0.0) % 360.0)
    cx, cy = float(piece.get("x_m") or 0.0), float(piece.get("y_m") or 0.0)
    corners = [(-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)]
    p = r.get("params") if isinstance(r.get("params"), dict) else {}
    kind, word = r.get("kind"), p.get("sectional")
    sides = _SECTIONAL_SIDES.get(word.strip().lower()) if isinstance(word, str) else None
    if isinstance(kind, str) and kind.strip().lower() == "sofa" and sides:
        rd, rw = _sectional_m(p.get("run_d_m")), _sectional_m(p.get("return_w_m"))
        if d - rd >= _SECTIONAL_MIN_M - 1e-9 and w - len(sides) * rw >= _SECTIONAL_MIN_M - 1e-9:
            zr = -hd + rd
            corners = [(-hw, -hd), (hw, -hd)]
            corners += [(hw, hd), (hw - rw, hd), (hw - rw, zr)] if 1 in sides else [(hw, zr)]
            corners += [(-hw + rw, zr), (-hw + rw, hd), (-hw, hd)] if -1 in sides else [(-hw, zr)]
    return [[round(cx + math.cos(t) * a - math.sin(t) * b, 3), round(cy + math.sin(t) * a + math.cos(t) * b, 3)]
            for a, b in corners]


def _num(v: Any, lo: float, hi: float, what: str) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ZoneError(f"{what} must be a number") from None
    if not math.isfinite(f) or not lo <= f <= hi:
        raise ZoneError(f"{what} must be between {lo:g} and {hi:g}")
    return round(f, 3)


def normalise_zone(zid: str, z: Any) -> dict[str, Any]:
    """A sub-zone as it is stored, or ZoneError."""
    from .fabric_store import _norm_geometry  # noqa: PLC0415 — the rooms' own shape rule
    if not isinstance(z, dict):
        raise ZoneError("a sub-zone must be an object")
    name = " ".join(str(z.get("name") or "").split())
    if not name or len(name) > NAME_MAX:
        raise ZoneError(f"a sub-zone needs a name of 1 to {NAME_MAX} characters")
    floor_id = str(z.get("floor_id") or "").strip()
    if not floor_id or len(floor_id) > 64:
        raise ZoneError("a sub-zone needs its floor (floor_id)")
    geo = _norm_geometry(z)
    if geo is None:
        raise ZoneError("a sub-zone is a polygon of 3 or more points or a circle, in metres")
    if geo["type"] == "poly" and len(geo["points_m"]) > 64:
        raise ZoneError("a sub-zone has at most 64 points")
    piece = z.get("piece_id")
    sensor = str(z.get("sensor") or "").strip()
    if sensor and not _SENSOR_RE.match(sensor):
        raise ZoneError("a sub-zone's presence sensor must be a binary_sensor")
    return {"id": zid, "name": name, "floor_id": floor_id, "room": str(z.get("room") or "")[:64], **geo,
            "enter_m": _num(z.get("enter_m", ENTER_M), 0.0, MARGIN_MAX_M, "enter_m"),
            "leave_m": _num(z.get("leave_m", LEAVE_M), 0.0, MARGIN_MAX_M, "leave_m"),
            "dwell_s": _num(z.get("dwell_s", DWELL_S), 0.0, DWELL_MAX_S, "dwell_s"),
            "piece_id": piece if isinstance(piece, str) and piece else None,
            "sensor": sensor or None}


def normalise_radar(rid: str, r: Any) -> dict[str, Any]:
    """A radar as it is stored, or ZoneError."""
    if not isinstance(r, dict):
        raise ZoneError("a radar must be an object")
    floor_id = str(r.get("floor_id") or "").strip()
    if not floor_id or len(floor_id) > 64:
        raise ZoneError("a radar needs its floor (floor_id)")
    facing = r.get("facing_deg")
    facing = None if facing is None or facing == "" else round(_num(facing, -360.0, 360.0, "facing_deg") % 360.0, 1)
    presence, distance = str(r.get("presence") or "").strip(), str(r.get("distance") or "").strip()
    if presence and not _SENSOR_RE.match(presence):
        raise ZoneError("a radar's presence sensor must be a binary_sensor")
    if distance and not _DISTANCE_RE.match(distance):
        raise ZoneError("a radar's distance must be a sensor")
    return {"id": rid, "floor_id": floor_id, "room": str(r.get("room") or "")[:64],
            "x_m": _num(r.get("x_m"), -10000.0, 10000.0, "x_m"), "y_m": _num(r.get("y_m"), -10000.0, 10000.0, "y_m"),
            "facing_deg": facing, "presence": presence or None, "distance": distance or None}


def room_at(rooms_flat: dict, floor_id: str, x: float, y: float, innermost: bool = False) -> str:
    """The fabric room on that floor a point is in. Where outlines overlap, the first stored; with innermost
    (positioning_innermost_room: fabric_refresh.innermost_on), the smallest, as model_store.room_choice names a
    live position's room (equal areas: the first stored)."""
    from .model_store import room_choice  # noqa: PLC0415 - the one rule
    return room_choice(rooms_flat, x, y, floor_id, _holds)[1 if innermost else 0]


def _holds(g: Any, x: float, y: float, floor_id: str) -> bool:
    """room_at's test of a point inside a room's outline: on its edge counts (depth_m)."""
    if not isinstance(g, dict) or str(g.get("floor_id") or "") != floor_id:
        return False
    if g.get("type") in ("poly", "circle") and (g.get("points_m") or g.get("type") == "circle"):
        try:
            return depth_m(g, x, y) >= 0
        except (KeyError, TypeError, ValueError):
            return False
    return False


def centre_of(zone: dict) -> tuple[float, float]:
    if zone.get("type") == "circle":
        return float(zone["cx_m"]), float(zone["cy_m"])
    pts = zone["points_m"]
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def _angle_gap(a: float, b: float) -> float:
    """How far apart two directions are, in radians, 0 to pi."""
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


def _circle_cuts(ox: float, oy: float, big: float, cx: float, cy: float, r: float) -> list[float]:
    """The directions, from (cx, cy), in which a ring of radius r crosses the circle of radius big around (ox, oy)."""
    d = math.hypot(ox - cx, oy - cy)
    if big <= 0 or d <= 0 or d > r + big or d < abs(r - big):
        return []
    base, half = math.atan2(oy - cy, ox - cx), math.acos(max(-1.0, min(1.0, (r * r + d * d - big * big) / (2 * r * d))))
    return [base - half, base + half]


def _segment_cuts(ax: float, ay: float, bx: float, by: float, cx: float, cy: float, r: float) -> list[float]:
    """The directions, from (cx, cy), in which a ring of radius r crosses the segment a-b."""
    dx, dy, fx, fy = bx - ax, by - ay, ax - cx, ay - cy
    a, b, c = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - r * r
    disc = b * b - 4 * a * c
    if a <= 0 or disc < 0:
        return []
    return [math.atan2(fy + t * dy, fx + t * dx)
            for t in ((-b - math.sqrt(disc)) / (2 * a), (-b + math.sqrt(disc)) / (2 * a)) if -1e-9 <= t <= 1 + 1e-9]


def _ring_cuts(room: dict, cx: float, cy: float, r: float, inset: float = 0.0) -> list[float]:
    """The directions, from (cx, cy), in which a ring of radius r crosses the
    line `inset` metres inside the room's edge (its edge itself at 0). Inset,
    that line is made of the edges moved in (both ways are tried: which way is
    in depends on how the corners run) and arcs around the corners, so every
    place it crosses is among these; depth_m sorts out which are real."""
    if room.get("type") == "circle":
        return _circle_cuts(float(room["cx_m"]), float(room["cy_m"]), float(room["r_m"]) - inset, cx, cy, r)
    out, pts = [], room.get("points_m") or []
    for i in range(len(pts)):
        (ax, ay), (bx, by) = pts[i], pts[(i + 1) % len(pts)]
        ln = math.hypot(bx - ax, by - ay)
        if ln <= 0:
            continue
        for k in ((0.0,) if inset <= 0 else (inset, -inset)):
            nx, ny = -(by - ay) / ln * k, (bx - ax) / ln * k
            out += _segment_cuts(ax + nx, ay + ny, bx + nx, by + ny, cx, cy, r)
        if inset > 0:
            out += _circle_cuts(ax, ay, inset, cx, cy, r)
    return out


def ring_spot(room: dict, cx: float, cy: float, r: float, facing_deg: float | None,
              px: float, py: float, inset: float = 0.0) -> tuple[float, float] | None:
    """The point r metres from a radar at (cx, cy), at least `inset` metres
    inside the room and, when it has a facing, within RADAR_ARC_DEG around it,
    nearest (px, py); None when no part of that ring is. Along a ring, a point
    is nearer (px, py) the smaller its angle from (px, py)'s own direction, so
    the answer is that direction when it is allowed, else the allowed
    direction closest to it, which is an end of the arc or a place the ring
    crosses the line `inset` inside the room's edge (_ring_cuts)."""
    want = math.atan2(py - cy, px - cx) if (px, py) != (cx, cy) else math.radians(facing_deg or 0.0)
    cands = [want, *_ring_cuts(room, cx, cy, r, inset)]
    face, half = math.radians(facing_deg or 0.0), math.radians(RADAR_ARC_DEG / 2)
    if facing_deg is not None:
        cands += [face - half, face + half]
    best: tuple[float, float, float] | None = None
    for a in cands:
        if facing_deg is not None and _angle_gap(a, face) > half + 1e-9:
            continue
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        if depth_m(room, x, y) < inset - 1e-6:
            continue
        if best is None or _angle_gap(a, want) < best[0]:
            best = (_angle_gap(a, want), x, y)
    return (round(best[1], 3), round(best[2], 3)) if best else None


def radar_spot(room: dict, cx: float, cy: float, r: float, facing_deg: float | None,
               px: float, py: float) -> tuple[float, float] | None:
    """ring_spot RADAR_INSET_M clear of the walls (a dot drawn on a wall reads
    as in the next room), or on the walls where the ring comes no further in."""
    return (ring_spot(room, cx, cy, r, facing_deg, px, py, RADAR_INSET_M)
            or ring_spot(room, cx, cy, r, facing_deg, px, py))


def radar_room(rooms_flat: dict, radar: dict, innermost: bool = False) -> str:
    """The room a radar watches: the one a point RADAR_PROBE_M ahead of it is
    in when it has a facing (one on a wall faces into its room, and its own
    spot is on the edge of two), else the one its spot is in. innermost
    (positioning_innermost_room): room_at's, so it is the room live positions
    name there."""
    x, y = float(radar["x_m"]), float(radar["y_m"])
    f = radar.get("facing_deg")
    if isinstance(f, (int, float)) and not isinstance(f, bool) and math.isfinite(f):
        x, y = x + RADAR_PROBE_M * math.cos(math.radians(f)), y + RADAR_PROBE_M * math.sin(math.radians(f))
    return room_at(rooms_flat, str(radar.get("floor_id") or ""), x, y, innermost)


# ── Membership ────────────────────────────────────────────────────────────────

class SubzoneTracker:
    """Who is in each sub-zone, with the enter/leave margins and the dwell.
    A pure function of (sub-zones, the coordinator's objects, the time):
    it reads positions and keeps only its own in/out state."""

    def __init__(self) -> None:
        self._in: dict[tuple[str, str], str] = {}        # in, under this label (kept if the tag vanishes)
        self._pending: dict[tuple[str, str], float] = {}   # since when the other answer has held

    def reset(self) -> None:
        self._in.clear()
        self._pending.clear()

    def evaluate(self, zones: dict[str, dict], objects: dict[str, dict] | None,
                 now: float, away_s: float) -> dict[str, list[str]]:
        objects = objects or {}
        out: dict[str, list[str]] = {}
        live = set()
        for zid, z in zones.items():
            names: set[str] = set()
            keys = {k for k, o in objects.items() if _tracked(o)} | {k for (zz, k) in self._in if zz == zid}
            for key in keys:
                sk = (zid, key)
                live.add(sk)
                obj = objects.get(key) or {}
                was = sk in self._in
                d = _depth_of(z, obj, away_s)
                want = (d is not None and d >= float(z.get("enter_m", ENTER_M))) if not was \
                    else not (d is None or d < -float(z.get("leave_m", LEAVE_M)))
                if want == was:
                    self._pending.pop(sk, None)
                else:
                    since = self._pending.setdefault(sk, now)
                    if now - since >= float(z.get("dwell_s", DWELL_S)):
                        was = want
                        self._pending.pop(sk, None)
                if was:
                    label = self._in[sk] = str(obj.get("user_label") or self._in.get(sk) or key)
                    names.add(label)
                else:
                    self._in.pop(sk, None)
            out[zid] = sorted(names)
        for sk in [k for k in self._in if k not in live]:
            self._in.pop(sk, None)
        for sk in [k for k in self._pending if k not in live]:
            self._pending.pop(sk, None)
        return out


def _tracked(obj: Any) -> bool:
    return isinstance(obj, dict) and obj.get("kind") in _TRACKED_KINDS and bool(obj.get("user_label"))


def _depth_of(zone: dict, obj: dict, away_s: float) -> float | None:
    """The object's depth inside the sub-zone, or None: no position, away,
    outside the building or on another floor."""
    if not _tracked(obj) or obj.get("outside"):
        return None
    age = obj.get("age_s")
    if isinstance(age, (int, float)) and age > away_s:
        return None
    if str(obj.get("floor_id") or "") != zone.get("floor_id"):
        return None
    x, y = obj.get("x_m"), obj.get("y_m")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    return depth_m(zone, float(x), float(y))


def sensor_assist(zones: dict[str, dict], members: dict[str, list[str]], objects: dict[str, dict] | None,
                  sensor_on: dict[str, bool], away_s: float) -> dict[str, list[str]]:
    """members with each sub-zone whose presence sensor is on given the
    labelled tags its room has (same floor, not away). Adds only: a sub-zone
    with no sensor, or its sensor off, keeps exactly what its positions said."""
    out = dict(members)
    for zid, z in zones.items():
        room = str(z.get("room") or "")
        if not z.get("sensor") or not sensor_on.get(zid) or not room:
            continue
        names = set(out.get(zid, []))
        for obj in (objects or {}).values():
            if not _tracked(obj) or obj.get("outside") or str(obj.get("room") or "") != room:
                continue
            age = obj.get("age_s")
            if isinstance(age, (int, float)) and age > away_s:
                continue
            fl = str(obj.get("floor_id") or "")
            if fl and fl != z.get("floor_id"):
                continue
            names.add(str(obj.get("user_label")))
        out[zid] = sorted(names)
    return out


# ── A radar's distance (radar_overlay) ────────────────────────────────────────

def radar_reading_m(dist: Any, presence: Any, now: Any) -> tuple[float, Any] | None:
    """A radar's distance in metres, and when that value was measured (its
    last_updated), while its presence sensor is on and the reading is fresh:
    reported in the last RADAR_FRESH_S (last_reported counts here only), or
    measured since its presence came on (such a radar sends a distance only
    when it changes, so someone sitting still keeps the one it last sent).
    The measured time is what radar_spots holds against someone leaving: the
    same value sent again (a reconnect, a full-state message) is still the
    one measured before, and may be theirs. In the
    sensor's own unit (unit_of_measurement: m, cm, mm, in or ft); a reading
    with no unit or another one, 0 (an LD2410's "no target") or past
    RADAR_MAX_M is none."""
    if presence is None or presence.state != "on" or dist is None:
        return None
    try:
        val = float(dist.state)
    except (TypeError, ValueError):
        return None
    unit = str((getattr(dist, "attributes", None) or {}).get("unit_of_measurement") or "").strip().lower()
    metres = val * _UNIT_M[unit] if unit in _UNIT_M and math.isfinite(val) else 0.0
    if not 0.0 < metres <= RADAR_MAX_M:
        return None
    read = max(dist.last_updated, getattr(dist, "last_reported", None) or dist.last_updated)
    if (now - read).total_seconds() > RADAR_FRESH_S and dist.last_updated < presence.last_changed:
        return None
    return metres, dist.last_updated


def linked_radars(hass: HomeAssistant) -> dict[str, dict]:
    """The radars that can place someone: sub-zones on, a room, and both
    sensors linked. {} otherwise; reads only what is loaded."""
    store = hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
    if store is None or not enabled(hass):
        return {}
    return {rid: r for rid, r in store.radars().items() if r.get("presence") and r.get("distance") and r.get("room")}


def tagged_by_room(rows: list[dict]) -> dict[str, list[int]]:
    """Once per snapshot: in each room, the rows that may be someone: a
    labelled tag (as sub-zones count them), not away or outside, and not a
    beacon pinned to its spot."""
    out: dict[str, list[int]] = {}
    for i, o in enumerate(rows):
        if _tracked(o) and not o.get("away") and not o.get("outside") and not o.get("_pinned") and o.get("room"):
            out.setdefault(str(o["room"]), []).append(i)
    return out


def people_in(hass: HomeAssistant, rows: list[dict], idx: list[int]) -> dict[str, list[int]]:
    """Those rows by the person who carries each (presence_rules.carrier_of:
    People & devices' picks, a person's trackers, their names): one person's
    phone and watch are one person. A tag nobody carries is a thing (keys, a
    collar, a beacon on a shelf) and is left out."""
    from .presence_rules import carrier_of  # noqa: PLC0415
    by_key = {str(r.get("key")): r for r in rows if isinstance(r, dict) and r.get("key")}
    out: dict[str, list[int]] = {}
    for i in idx:
        who = carrier_of(hass, rows[i], by_key)
        if who is not None:
            out.setdefault(who, []).append(i)
    return out


def robovac_spots(hass: HomeAssistant) -> list[tuple[str, float, float]]:
    """Where the house's robovacs that are out and about are now (their live
    spots, vacuum_import.live_position): (floor, x_m, y_m). A live spot comes
    every tick, on the dock too, so one counts only while it cleans, returns
    or moves (robot_fleet.status_now), or, its status unknown, while it is
    off its dock (the link's dock) or has none stored."""
    from .robot_fleet import loaded, status_now  # noqa: PLC0415
    from .vacuum_import import live_position  # noqa: PLC0415
    out = []
    for vs in loaded(hass):
        live = live_position(hass, vs)
        if not live or not all(isinstance(live.get(k), (int, float)) for k in ("x_m", "y_m")):
            continue
        x, y = float(live["x_m"]), float(live["y_m"])
        status = str(status_now(hass, vs) or "").strip().lower()
        dock = ((getattr(vs, "data", None) or {}).get("link") or {}).get("dock")
        dock = (float(dock["x_m"]), float(dock["y_m"])) if isinstance(dock, dict) and all(
            isinstance(dock.get(k), (int, float)) for k in ("x_m", "y_m")) else None
        if status in _ROBOT_OUT or (not status and (dock is None or math.hypot(x - dock[0], y - dock[1]) > RADAR_DOCK_M)):
            out.append((str(live.get("floor_id") or ""), x, y))
    return out


def _age(row: dict) -> float:
    """How long ago a row was last heard (0 when it doesn't say)."""
    age = row.get("age_s")
    return float(age) if isinstance(age, (int, float)) and not isinstance(age, bool) and math.isfinite(age) else 0.0


def robovac_in(geo: dict, floor: str, robots: list[tuple[str, float, float]]) -> bool:
    """A robovac out and about (robovac_spots) in this room, or within RADAR_ROBOT_M of it (its spot is rough)."""
    return any(f == floor and depth_m(geo, x, y) >= -RADAR_ROBOT_M for f, x, y in robots)


def radar_spots(radars: dict[str, dict], rooms: dict[str, dict], rows: list[dict], people: dict[str, dict[str, list[int]]],
                readings: dict[str, tuple[float, Any] | None], refused: dict[str, list[tuple[Any, Any]]],
                robots: list[tuple[str, float, float]]) -> tuple[dict[int, tuple[float, float]], dict[str, str]]:
    """{row index: (x_m, y_m)} for the rows a radar places, and each radar's
    word: "placed"; "crowd", two or more people in its room (people: {room:
    {person: rows}}), it can't say whose distance it has; "robovac", a robovac
    in its room (it sees that too); "nearer", another radar in the same room
    has its ring nearer that person's spot and is used; or "waiting": no
    reading (radar_reading_m), one measured in a window refused (refused:
    [(from or None, to)], radar_refused: it may be someone's who left, or the
    robovac's), nobody in its room, or none of its ring in the room. All the
    one person's rows on its floor with a spot of their own go to one point
    of the ring, so their tags never take turns: the one nearest the middle
    of their spots, each weighted by how lately it was heard (full up to
    RADAR_FRESH_S - RADAR_TAG_FADE_S, none from RADAR_FRESH_S +
    RADAR_TAG_FADE_S; the freshest alone, ties by key, when none was heard
    lately; radar_spot). Reads only."""
    best: dict[tuple[str, str], tuple[float, str, tuple[float, float], list[int]]] = {}
    able: set[str] = set()
    status: dict[str, str] = {}
    for rid, rd in radars.items():
        status[rid] = "waiting"
        room, floor, reading = str(rd.get("room") or ""), str(rd.get("floor_id") or ""), readings.get(rid)
        geo = rooms.get(room) if room else None
        if not isinstance(geo, dict) or str(geo.get("floor_id") or "") != floor:
            continue
        if robovac_in(geo, floor, robots):
            status[rid] = "robovac"
            continue
        who = people.get(room) or {}
        if len(who) >= 2:
            status[rid] = "crowd"
            continue
        if not who or reading is None or any((a is None or a <= reading[1]) and reading[1] <= b
                                             for a, b in refused.get(rid) or ()):
            continue
        # One spot per person: all their tags with a spot on this floor go to the ring point nearest where Bluetooth
        # puts them on average, so a phone and a watch never take turns (nor does one snap back while the other moves).
        person, idx = next(iter(who.items()))
        theirs = [i for i in idx if str(rows[i].get("floor_id") or "") == floor
                  and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (rows[i].get("x_m"), rows[i].get("y_m")))]
        if not theirs:
            continue
        # Where on the ring: from the tags heard lately (a watch last heard minutes ago says little), each one's say
        # fading out around RADAR_FRESH_S rather than cut there, so a tag whose age hovers there moves the spot smoothly
        # (the freshest alone when none was heard lately: it is where the fade ends). All of them move.
        w = {i: min(1.0, max(0.0, (RADAR_FRESH_S + RADAR_TAG_FADE_S - _age(rows[i])) / (2 * RADAR_TAG_FADE_S)))
             for i in theirs}
        if not sum(w.values()):
            first = min(theirs, key=lambda j: (_age(rows[j]), str(rows[j].get("key") or "")))   # ties: by key, not order
            w = {i: 1.0 if i == first else 0.0 for i in theirs}
        x = sum(float(rows[i]["x_m"]) * w[i] for i in theirs) / sum(w.values())
        y = sum(float(rows[i]["y_m"]) * w[i] for i in theirs) / sum(w.values())
        spot = radar_spot(geo, float(rd["x_m"]), float(rd["y_m"]), reading[0], rd.get("facing_deg"), x, y)
        if spot is None:
            continue
        able.add(rid)
        gap = math.hypot(spot[0] - x, spot[1] - y)
        if (room, person) not in best or gap < best[(room, person)][0]:   # radars in the same room only
            best[(room, person)] = (gap, rid, spot, theirs)
    used = {b[1] for b in best.values()}
    for rid in able:
        status[rid] = "placed" if rid in used else "nearer"
    return {i: spot for _gap, _rid, spot, theirs in best.values() for i in theirs}, status


def radar_overlay(hass: HomeAssistant, rows: list[dict]) -> None:
    """The live snapshot's rows as the screen shows them (snapshot_builder,
    after every other overlay): each one a radar places gets that x_m/y_m and
    radar_spot. Its room and floor stay; the coordinator's objects and
    everything that reads them never see this. No radar with both sensors
    and a room, or sub-zones off: the rows are left exactly as they were, and
    nothing is kept."""
    radars = linked_radars(hass)
    if not radars:
        mon = hass.data.get(DOMAIN, {}).get(_MONITOR)
        if isinstance(mon, SubzoneMonitor):
            mon.radar_status, mon.radar_people = {}, {}
        return
    mon = get_monitor(hass)
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    now = dt_util.utcnow()
    tagged = tagged_by_room(rows)
    people = {room: people_in(hass, rows, tagged.get(room, [])) for room in {str(r["room"]) for r in radars.values()}}
    readings = {rid: radar_reading_m(hass.states.get(r["distance"]), hass.states.get(r["presence"]), now)
                for rid, r in radars.items()}
    try:
        robots = robovac_spots(hass)
    except Exception:  # noqa: BLE001 — no robovac read: none in the way
        _quiet_error("subzones:radar_robovac")
        robots = []
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    rooms = fab.rooms_flat() if fab is not None else {}
    blocked = {rid for rid, r in radars.items() if isinstance(rooms.get(str(r["room"])), dict)
               and robovac_in(rooms[str(r["room"])], str(r.get("floor_id") or ""), robots)}
    on_since = {}
    for rid, r in radars.items():
        pr = hass.states.get(r["presence"])
        on_since[rid] = pr.last_changed if pr is not None and pr.state == "on" else None
    refused = mon.radar_refused(radars, people, now, blocked, on_since)
    spots, status = radar_spots(radars, rooms, rows, people, readings, refused, robots)
    for i, (x, y) in spots.items():
        rows[i] = {**rows[i], "x_m": x, "y_m": y, "radar_spot": True}
    mon.note_radars(hass, status)


class SubzoneMonitor:
    """One per install: the membership both entity platforms read, worked
    out once per coordinator update."""

    def __init__(self) -> None:
        self.tracker = SubzoneTracker()
        self.members: dict[str, list[str]] = {}
        self._seen: Any = None
        self._at = 0.0
        self._assisted: set[tuple[str, str]] = set()
        self.radar_status: dict[str, str] = {}     # each linked radar's last word (radar_spots)
        self.radar_people: dict[str, dict[str, Any]] = {}   # per radar: who is in its room, and its refusals (radar_refused)

    def radar_refused(self, radars: dict[str, dict], people: dict[str, dict[str, list[int]]], now: Any,
                      blocked: set[str] | frozenset[str] = frozenset(),
                      on_since: dict[str, Any] | None = None) -> dict[str, list[tuple[Any, Any]]]:
        """Each radar's windows of measuring times whose readings are not put
        on anyone: [(from, to)], from None for "any time before".

        - Someone left the room while someone else stayed: a reading measured
          before the poll that saw it may be theirs (they left up to
          RADAR_ROBOT_EARLY_S or a spell nobody watched before that, and every
          reading before that poll is refused). Gone again when the one who
          left comes back (a Bluetooth gap, not a departure); kept through an
          empty room. Someone coming in starts nothing: Bluetooth names the
          room seconds after they sit down, and a still radar sends no new
          distance, so the radar's own rule (radar_reading_m: measured since
          its presence came on) decides.
        - Bluetooth says the room is empty while the radar still sees someone
          (on_since: when its presence came on, None while off): a Bluetooth
          gap of whoever is there; the people it held are kept.
        - The robovac in the room (blocked: robovac_in): a reading measured
          while it was there (from RADAR_ROBOT_EARLY_S before it was first
          seen) may be its; one from before it came is the person's still. It
          coming back before that has lapsed widens the same window.
        - Either lapses RADAR_LAPSE_S after, once the radar's presence has
          been on for the last RADAR_LAPSE_S and, for a departure, the room
          has held the same people for that long: the radar has watched them.
        - A spell nobody watched (no screen open) changes nothing: the first
          look back compares with who was there last, and a robovac gone
          since leaves its window from when it was seen. First seen (a
          restart): nothing is known to have left."""
        on_since = on_since or {}
        out: dict[str, list[tuple[Any, Any]]] = {}
        for rid, rd in radars.items():
            who = frozenset(people.get(str(rd.get("room") or "")) or ())
            on = on_since.get(rid)
            steady = on is not None and (now - on).total_seconds() >= RADAR_LAPSE_S
            st = self.radar_people.get(rid)
            if st is None:
                st = {"who": who, "since": now, "left": None, "robot_in": None, "robot": None}
            if not who and on is not None:
                who = st["who"]                         # a Bluetooth gap: the radar still sees someone
            gone = st["who"] - who
            if gone and who:
                prev = st["left"][1] if st["left"] else frozenset()
                st["left"] = (now, prev | gone)
            if st["left"] and st["left"][1] <= who:
                st["left"] = None                       # the one who left is back: a gap
            if who != st["who"]:
                st["since"] = now
            if st["left"] and steady and (now - st["left"][0]).total_seconds() >= RADAR_LAPSE_S \
                    and (now - st["since"]).total_seconds() >= RADAR_LAPSE_S:
                st["left"] = None
            if rid in blocked:
                st["robot_in"] = st["robot_in"] or (st["robot"][0] if st["robot"] else
                                                    now - timedelta(seconds=RADAR_ROBOT_EARLY_S))
                st["robot"] = None
            elif st["robot_in"] is not None:
                st["robot"], st["robot_in"] = (st["robot_in"], now), None
            if st["robot"] and (now - st["robot"][1]).total_seconds() >= RADAR_LAPSE_S and steady:
                st["robot"] = None
            st["who"] = who
            self.radar_people[rid] = st
            out[rid] = ([(None, st["left"][0])] if st["left"] else []) + ([st["robot"]] if st["robot"] else [])
        for rid in [k for k in self.radar_people if k not in radars]:
            self.radar_people.pop(rid)
        return out

    def note_radars(self, hass: HomeAssistant, status: dict[str, str]) -> None:
        """The field signal: a radar that starts placing someone, and one that
        starts being passed over for two or more people in its room, once each
        time (not per screen). Seen only while a screen asks for positions.
        How many are linked is read from the store when the report is built
        (telemetry.py, env.radars_linked)."""
        from .telemetry import bump  # noqa: PLC0415

        placed, crowd = ({rid for rid, w in status.items() if w == word and self.radar_status.get(rid) != word}
                         for word in ("placed", "crowd"))
        if placed:
            bump(hass, "radar_distance:placed", len(placed))
        if crowd:
            bump(hass, "radar_distance:crowd", len(crowd))
        self.radar_status = dict(status)

    def current(self, hass: HomeAssistant, coordinator: Any) -> dict[str, list[str]]:
        data, now = getattr(coordinator, "data", None), time.monotonic()
        if data is self._seen and now - self._at < 1.0:
            return self.members
        self._seen, self._at = data, now
        store = hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
        zones = store.zones() if store is not None and enabled(hass) else {}
        if not zones:
            self.tracker.reset()
            self.members = {}
            return self.members
        from .presence_rules import away_timeout_s  # noqa: PLC0415
        away = away_timeout_s(hass)
        by_position = self.tracker.evaluate(zones, data, now, away)
        sensor_on = {}
        for zid, z in zones.items():
            st = hass.states.get(z["sensor"]) if z.get("sensor") else None
            sensor_on[zid] = st is not None and st.state == "on"
        self.members = sensor_assist(zones, by_position, data, sensor_on, away) if any(sensor_on.values()) else by_position
        # The field signal: a tag the sensor put in that its position had not, counted once per arrival.
        assisted = {(zid, n) for zid, ns in self.members.items() for n in ns if n not in by_position.get(zid, [])}
        new = assisted - self._assisted
        self._assisted = assisted
        if new:
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, "subzone_sensor_assist", len(new))
        return self.members


def get_monitor(hass: HomeAssistant) -> SubzoneMonitor:
    dom = hass.data.setdefault(DOMAIN, {})
    mon = dom.get(_MONITOR)
    if not isinstance(mon, SubzoneMonitor):
        mon = dom[_MONITOR] = SubzoneMonitor()
    return mon


# ── Store ─────────────────────────────────────────────────────────────────────

# What the file keeps: its key -> (the id's prefix, the most there may be, the rule each entry is stored by).
_KINDS = {"zones": ("sz_", MAX_ZONES, normalise_zone), "radars": ("rd_", MAX_RADARS, normalise_radar)}


def _normalise_data(raw: Any) -> dict[str, Any]:
    """The file as kept; "radars" only when there is one, so a house without
    any has the file it always had."""
    data: dict[str, Any] = {}
    for kind, (_prefix, _most, norm) in _KINDS.items():
        items = raw.get(kind) if isinstance(raw, dict) else None
        out: dict[str, dict] = {}
        for zid, z in (items or {}).items() if isinstance(items, dict) else ():
            try:
                out[str(zid)] = norm(str(zid), z)
            except ZoneError:
                continue   # one unreadable entry never costs the others
        if out or kind == "zones":
            data[kind] = out
    return data


class SubzoneStore:
    """padspan_ha.subzones. `.data` is what a backup saves and a restore
    replaces (ws_common._DATA_KEY_MAP); the file exists only once a user
    has added a sub-zone (ws_common._BACKUP_ONLY_ONCE_WRITTEN)."""

    def __init__(self, hass: HomeAssistant) -> None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        self.hass = hass
        self.store = Store(hass, 1, SUBZONES_STORE_KEY)
        self._data: dict[str, Any] = {"zones": {}}
        self.lock = asyncio.Lock()

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @data.setter
    def data(self, value: Any) -> None:
        self._data = _normalise_data(value)

    async def async_load(self) -> dict[str, Any]:
        from .safe_store import async_load_readable  # noqa: PLC0415
        self.data = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        return self._data

    def zones(self) -> dict[str, dict]:
        return self._data["zones"]

    def radars(self) -> dict[str, dict]:
        return self._data.get("radars") or {}

    def _with(self, kind: str, items: dict[str, dict]) -> dict[str, Any]:
        new = {**self._data, kind: items}
        if not new.get("radars"):
            new.pop("radars", None)
        return new

    async def async_put(self, zid: str | None, zone: Any, kind: str = "zones") -> dict[str, Any]:
        """Add (zid None) or replace one sub-zone (or radar, kind "radars"); returns it as stored."""
        prefix, most, norm = _KINDS[kind]
        what = "sub-zone" if kind == "zones" else "radar"
        async with self.lock:
            items = self._data.get(kind) or {}
            if zid is None:
                if len(items) >= most:
                    raise ZoneError(f"at most {most} {what}s")
                zid = prefix + secrets.token_hex(4)
                while zid in items:
                    zid = prefix + secrets.token_hex(4)
            elif zid not in items:
                raise ZoneError(f"no such {what}")
            z = norm(zid, zone)
            new = self._with(kind, {**items, zid: z})
            await self.store.async_save(new)
            self._data = new
            return z

    async def async_remove(self, zid: str, kind: str = "zones") -> bool:
        async with self.lock:
            items = self._data.get(kind) or {}
            if zid not in items:
                return False
            new = self._with(kind, {k: v for k, v in items.items() if k != zid})
            await self.store.async_save(new)
            self._data = new
            return True


async def async_get_store(hass: HomeAssistant) -> SubzoneStore:
    """The store, loaded on first use and kept in hass.data. Loading only
    reads; nothing writes the file until a sub-zone is added."""
    dom = hass.data.setdefault(DOMAIN, {})
    store = dom.get(DATA_SUBZONES)
    if isinstance(store, SubzoneStore):
        return store
    async with dom.setdefault(_LOAD_LOCK, asyncio.Lock()):
        store = dom.get(DATA_SUBZONES)
        if not isinstance(store, SubzoneStore):
            store = SubzoneStore(hass)
            await store.async_load()
            dom[DATA_SUBZONES] = store
    return store


# ── Entities (binary_sensor.py, sensor.py) ────────────────────────────────────

async def async_setup_entities(hass: HomeAssistant, entry: Any, async_add_entities: Any, make: Any) -> None:
    """Add make(coordinator, zone_id) for each sub-zone, then for each one
    added later, on the presence coordinator's updates. Off, or no
    sub-zones: no entity, and no file read."""
    from homeassistant.core import callback  # noqa: PLC0415
    coordinator = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    if not coordinator:
        return
    added: set[str] = set()
    loading: list[Any] = []

    @callback
    def _check() -> None:
        if not enabled(hass):
            return
        store = hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
        if store is None:
            # Switched on since start-up: read the file once, then look again.
            if not loading:
                loading.append(hass.async_create_task(async_get_store(hass)))
            return
        new = [zid for zid in store.zones() if zid not in added]
        if new:
            added.update(new)
            async_add_entities([make(coordinator, zid) for zid in new])

    if enabled(hass):
        await async_get_store(hass)
    _check()
    entry.async_on_unload(coordinator.async_add_listener(_check))


class SubzoneEntityMixin:
    """What both sub-zone entities share: identity, the device, availability."""

    _attr_has_entity_name = True
    _suffix = ""

    def _setup(self, zid: str) -> None:
        self._zid = zid

    @property
    def unique_id(self) -> str:
        return f"padspan_ha__subzone__{self._zid}__{self._suffix}"

    @property
    def _zone(self) -> dict | None:
        store = self.coordinator.hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
        return store.zones().get(self._zid) if store is not None else None

    @property
    def _people(self) -> list[str]:
        return get_monitor(self.coordinator.hass).current(self.coordinator.hass, self.coordinator).get(self._zid, [])

    @property
    def available(self) -> bool:
        return bool(enabled(self.coordinator.hass) and self._zone is not None
                    and self.coordinator.last_update_success and self.coordinator.data is not None)

    @property
    def device_info(self) -> dict[str, Any]:
        z = self._zone or {}
        return {"identifiers": {(DOMAIN, f"subzone_{self._zid}")},
                "name": f"PadSpan {z.get('name') or 'Sub-zone'}",
                "manufacturer": "PadSpan HA", "model": "Sub-zone"}

    @property
    @shown_to_everyone("people", "count", "room", "floor_id", "subzone_id")
    def extra_state_attributes(self) -> dict[str, Any]:
        z = self._zone or {}
        people = self._people
        return {"people": people, "count": len(people), "room": z.get("room") or None,
                "floor_id": z.get("floor_id"), "subzone_id": self._zid}
