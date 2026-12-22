# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Floors from the robot vacuum (the owner, 2026-12-13: "Build floors from camera stills that decode the floor material
and color ... or maybe also the vacuum detects hard surface verses carpet?"; and "build a way for users to do all this
work with their own ai").

Two things a linked robot knows about the floors, for Furnish's floors (house3d_store "rooms"), offered and never
written here: Furnish puts them in its draft, kept only by Save.

  types    the floor type its app keeps for each of its rooms (a Dreame or MOVA robot through Tasshack's integration:
           each room's `floor_material`, "Tile" or "Wood"; "None" or nothing: nothing), each robot room's middle
           through the link into the PadSpan room it lands in. No AI.
  stills   the photos its camera keeps of what it found on the floor (its obstacle pictures, there only while they are
           switched on in its app or Home Assistant), each with the spot it was taken at, asked of its integration's
           own camera (PadSpan fetches nothing itself): up to STILLS_PER_ROOM a
           room and STILLS_MAX in all, each read by the AI Task chosen in Settings → AI (ws_house3d_photo's floor
           read: whatever AI the house has, local or not), then per room the material most of its photos say and
           their middle colour.

Carpet against hard floor is robot_furnish's: the robot's carpets are offered there as rugs where they lie.
Where Furnish can show it is robot_furnish.allowed: PadSpan Pro with Live Aboard on, the Robot Vacuum Import switch on
and a robot linked; the stills need an AI Task too, and photo reading not switched off.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .robot_furnish import _in_poly, apply
from .quiet_errors import note as _quiet_error
from .ws_common import admin_if_enhanced_security

_LOGGER = logging.getLogger(__name__)

STILLS_MAX = 8            # photos read in one go (a cloud AI's cost, a local one's minutes)
STILLS_PER_ROOM = 2
STILL_BYTES_MAX = 4_000_000
STILLS_BUDGET_S = 300.0   # all of them, however slow the AI: what is read by then counts, the rest is left
CARPET_ROOM_SHARE = 0.85  # a carpet covering this much of a room or more is the room's floor (fitted carpet); less is
                          # a rug (the owner's house, 2026-12-13, rugs only: a bath mat 52 % of its room, a bedroom rug 51 %)
_TYPES = {"tile": "tile", "wood": "wood", "1": "tile", "2": "wood"}   # its word, or the integration's number for it
_BUSY = "robot_floors_busy"
_INDEX = re.compile(r"[?&]index=([0-9]+)")


def _room_of(rooms: list[dict], x: float, y: float, innermost: bool = False) -> str | None:
    """The indoor room a point is in: the first stored, or with innermost (positioning_innermost_room) the smallest
    (model_store.room_choice)."""
    from .model_store import room_choice  # noqa: PLC0415 - the one rule
    geo = {str(r["name"]): {"points_m": r["pts"]} for r in rooms if r.get("indoor", True)}
    return room_choice(geo, x, y, "", lambda g, x_, y_, _f: _in_poly(x_, y_, g["points_m"]))[1 if innermost else 0] or None


def _area(pts: list) -> float:
    return abs(sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts)))) / 2.0


def floor_types(attrs: dict[str, Any], to_m: list[float], rooms: list[dict], innermost: bool = False) -> dict[str, str]:
    """{PadSpan room: "tile" | "wood" | "carpet"} from the robot's rooms' floor type (its camera's `rooms`: x, y its
    middle in its units, floor_material its word or number), each through to_m into the PadSpan room it lands in; and a
    room a carpet of the robot's covers CARPET_ROOM_SHARE of or more (fitted carpet: too big for a rug) is carpet. Pure.
    innermost: _room_of's."""
    from .robot_furnish import _carpet_corners  # noqa: PLC0415
    out: dict[str, str] = {}
    for c in _carpets(attrs.get("detected_carpets")) + _carpets(attrs.get("carpets")):
        cc = _carpet_corners(c)
        if not cc:
            continue
        pts = [apply(to_m, x, y) for x, y in cc]
        name = _room_of(rooms, sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4, innermost)
        room = next((r for r in rooms if r["name"] == name), None)
        if room and _area(pts) >= CARPET_ROOM_SHARE * max(_area(room["pts"]), 1e-6):
            out[name] = "carpet"
    rr = attrs.get("rooms")
    for v in (rr.values() if isinstance(rr, dict) else rr or []):
        if not isinstance(v, dict):
            continue
        kind = _TYPES.get(str(v.get("floor_material") or "").strip().lower())
        try:
            x, y = float(v["x"]), float(v["y"])
        except (KeyError, TypeError, ValueError):
            continue
        name = _room_of(rooms, *apply(to_m, x, y), innermost) if kind else None
        if name and name not in out:
            out[name] = kind
    return out


def _carpets(v: Any) -> list:
    """A carpet list as Tasshack gives it: a list, or a dict keyed by each carpet's id."""
    return list(v.values()) if isinstance(v, dict) else list(v) if isinstance(v, (list, tuple)) else []


def looks_dreame(attrs: dict[str, Any]) -> bool:
    """Is this the Dreame integration's map camera (Tasshack's dreame_vacuum, a Dreame or MOVA robot)? Its rooms carry a
    floor type, or it lists carpets or obstacle pictures: then its map data names the doors too."""
    rr = attrs.get("rooms")
    rooms = rr.values() if isinstance(rr, dict) else rr or []
    return any(isinstance(v, dict) and "floor_material" in v for v in rooms) or any(
        k in attrs for k in ("detected_carpets", "obstacle_picture", "furnitures"))


def stills_of(attrs: dict[str, Any], to_m: list[float], rooms: list[dict], innermost: bool = False) -> list[dict[str, Any]]:
    """The robot's obstacle photos it serves (Tasshack's `obstacle_picture`: {words: url}, the url's index its key in
    `obstacles`, which holds x and y), each in the PadSpan room it was taken in: [{index, room}], at most STILLS_PER_ROOM
    a room and STILLS_MAX in all, the newest first. Pure. innermost: _room_of's."""
    pics = attrs.get("obstacle_picture")
    obs = attrs.get("obstacles")
    if not isinstance(pics, dict) or not isinstance(obs, dict):
        return []
    out: list[dict[str, Any]] = []
    per: dict[str, int] = {}
    for url in pics.values():
        m = _INDEX.search(str(url or ""))
        o = obs.get(m.group(1)) if m else None
        if not isinstance(o, dict):
            continue
        try:
            room = _room_of(rooms, *apply(to_m, float(o["x"]), float(o["y"])), innermost)
        except (KeyError, TypeError, ValueError):
            continue
        if room is None or per.get(room, 0) >= STILLS_PER_ROOM:
            continue
        per[room] = per.get(room, 0) + 1
        out.append({"index": m.group(1), "room": room})
        if len(out) >= STILLS_MAX:
            break
    return out


def merged(reads: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per room, from its photos' reads ([{room, floor, colour}]): the material most of them say (wood and light wood
    one vote: the same boards, lit differently; the first said on a tie), the middle of their colours channel by
    channel, and wood light or not by that colour. {room: {floor, colour, n}}. Pure."""
    from .ws_house3d_photo import FLOOR_LIGHT_WOOD  # noqa: PLC0415
    base = lambda f: "wood" if f == "light_wood" else f  # noqa: E731
    by: dict[str, list[dict[str, Any]]] = {}
    for r in reads:
        if r.get("floor"):
            by.setdefault(r["room"], []).append(r)
    out: dict[str, dict[str, Any]] = {}
    for room, rs in by.items():
        said = [base(r["floor"]) for r in rs]
        floor = max(dict.fromkeys(said), key=lambda k: (said.count(k), -said.index(k)))
        cols = [r["colour"] for r in rs if base(r["floor"]) == floor and isinstance(r.get("colour"), str)]
        colour = None
        if cols:
            ch = [sorted(int(c[i:i + 2], 16) for c in cols) for i in (1, 3, 5)]
            colour = "#" + "".join(f"{v[len(v) // 2]:02x}" for v in ch)
        if floor == "wood":
            light = (max(int(colour[i:i + 2], 16) for i in (1, 3, 5)) + min(int(colour[i:i + 2], 16) for i in (1, 3, 5))) / 510 \
                if colour else 0.0
            floor = "light_wood" if light >= FLOOR_LIGHT_WOOD or (colour is None and "light_wood" in [r["floor"] for r in rs]) else "wood"
        out[room] = {"floor": floor, "colour": colour, "n": len(rs)}
    return out


async def _still_bytes(hass: HomeAssistant, cam: str, index: str) -> bytes | None:
    """One of the robot's photos, from its integration's own camera (Tasshack's obstacle_image(index, box, crop,
    color): the picture itself, with no box drawn round what it found and not cropped to it), or None where the
    camera has no such thing. No address is fetched here."""
    comp = hass.data.get("camera")
    ent = comp.get_entity(cam) if comp is not None and hasattr(comp, "get_entity") else None
    fn = getattr(ent, "obstacle_image", None)
    if not callable(fn):
        return None
    got = await fn(index, False, False, None)
    raw = got[0] if isinstance(got, tuple) and got else None
    return raw if isinstance(raw, (bytes, bytearray)) and 0 < len(raw) <= STILL_BYTES_MAX else None


@websocket_api.websocket_command({"type": "padspan_ha/house3d_robot_floors", vol.Optional("stills"): bool})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_house3d_robot_floors(hass: HomeAssistant, connection, msg) -> None:
    """The linked robot's floors, offered, in two steps; stores nothing. Without stills true: {types: {room: material},
    photos (how many of its photos could be read), ai_task, ai_name, ai_local (the AI that would read them), why
    ("no_robot", "no_photos", "no_ai", "photos_off" or None)}, and nothing is sent anywhere. With stills true (Furnish
    asks first): those photos read by that AI, at most STILLS_BUDGET_S in all and one read at a time in the house,
    stopping at the AI's first failure: also stills {room: {floor, colour, n}}, read, secs, and why "busy", "ai_failed"
    or "photo_failed" with a message."""
    from . import robot_furnish as RF  # noqa: PLC0415
    from . import ws_house3d_photo as P  # noqa: PLC0415
    from .const import DATA_SETTINGS, DOMAIN  # noqa: PLC0415
    from .vacuum_import import plain_attrs  # noqa: PLC0415
    stores = RF._stores(hass)
    vs = stores[0] if stores else None
    lk = vs.data.get("link") if vs is not None else None
    ref = str((lk or {}).get("ref") or "")
    out: dict[str, Any] = {"types": {}, "stills": {}, "photos": 0, "read": 0, "ai_task": None, "why": None}
    st = hass.states.get(ref) if ref.startswith("camera.") else None
    if lk is None or st is None:
        connection.send_result(msg["id"], {**out, "why": "no_robot"})
        return
    attrs, _ = plain_attrs(st.attributes)
    rooms = RF.rooms_for(hass, str(lk.get("floor_id") or ""))
    to_m = [float(v) for v in lk["to_m"]]
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    inner = innermost_on(hass)       # rooms named as live positions name them (positioning_innermost_room)
    out["types"] = floor_types(attrs, to_m, rooms, inner)
    shots = stills_of(attrs, to_m, rooms, inner)
    out["photos"] = len(shots)
    settings = getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    ai = P.ai_task(hass, with_backup=True)
    if not shots:
        out["why"] = "no_photos"
    elif settings.get("ai_photos_enabled") is False:
        out["why"] = "photos_off"
    elif not ai.get("ready"):
        out["why"] = "no_ai"
    else:
        out.update(ai_task=ai["ai_task"], ai_name=ai.get("name"), ai_local=ai.get("local"))
    # The first step sends nothing: Furnish asks before any photo goes to the AI (they can show people and pets).
    if msg.get("stills") is not True or out["why"]:
        connection.send_result(msg["id"], out)
        return
    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_BUSY):
        connection.send_result(msg["id"], {**out, "why": "busy"})
        return
    dom[_BUSY] = True
    try:
        instructions, structure = P.request("floor", None)
        reads, t0 = [], time.monotonic()
        for s in shots:
            left = STILLS_BUDGET_S - (time.monotonic() - t0)
            if left <= 5:
                break
            try:
                raw = await _still_bytes(hass, ref, s["index"])
            except Exception as err:  # noqa: BLE001 — its camera can't give its photos: the rest would fail the same way
                _quiet_error("robot_floors:photo")
                out.update(why="photo_failed", message=f"{type(err).__name__}: {str(err)[:120]}")
                break
            if raw is None:
                continue
            mime = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
            P._bump(hass, "photo_subject:floor")
            try:
                answer, _by = await P.ask_ai(hass, ai, instructions, structure, raw, mime, "PadSpan robot floor photo",
                                             timeout_s=min(P.PHOTO_TIMEOUT_S, left))
            except Exception as err:  # noqa: BLE001 — the AI itself failed: the rest would too, so stop and say why
                P._bump(hass, "photo_read:error")
                _quiet_error("robot_floors:read")
                out.update(why="ai_failed", message=P._why(err))
                break
            got = P.parse("floor", None, answer)
            P._bump(hass, "photo_read:ok" if got.get("ok") else "photo_read:bad_answer")
            if got.get("ok"):
                reads.append({"room": s["room"], "floor": got["floor"], "colour": got.get("colour")})
        out["read"] = len(reads)
        out["stills"] = merged(reads)
        out["secs"] = round(time.monotonic() - t0, 1)
    finally:
        dom.pop(_BUSY, None)
    connection.send_result(msg["id"], out)


WS_COMMANDS = (ws_house3d_robot_floors,)
