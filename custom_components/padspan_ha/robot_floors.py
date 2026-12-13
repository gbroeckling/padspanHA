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
           switched on in its app or Home Assistant), each with the spot it was taken at: up to STILLS_PER_ROOM a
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
_TYPES = {"tile": "tile", "wood": "wood"}
_INDEX = re.compile(r"[?&]index=([0-9]+)")


def _room_of(rooms: list[dict], x: float, y: float) -> str | None:
    for r in rooms:
        if r.get("indoor", True) and _in_poly(x, y, r["pts"]):
            return str(r["name"])
    return None


def floor_types(attrs: dict[str, Any], to_m: list[float], rooms: list[dict]) -> dict[str, str]:
    """{PadSpan room: "tile" | "wood"} from the robot's rooms' floor type (its camera's `rooms`: x, y its middle in
    its units, floor_material its word), each through to_m into the PadSpan room it lands in. Pure."""
    out: dict[str, str] = {}
    rr = attrs.get("rooms")
    for v in (rr.values() if isinstance(rr, dict) else rr or []):
        if not isinstance(v, dict):
            continue
        kind = _TYPES.get(str(v.get("floor_material") or "").strip().lower())
        try:
            x, y = float(v["x"]), float(v["y"])
        except (KeyError, TypeError, ValueError):
            continue
        name = _room_of(rooms, *apply(to_m, x, y)) if kind else None
        if name and name not in out:
            out[name] = kind
    return out


def stills_of(attrs: dict[str, Any], to_m: list[float], rooms: list[dict]) -> list[dict[str, Any]]:
    """The robot's obstacle photos it serves (Tasshack's `obstacle_picture`: {words: url}, the url's index its key in
    `obstacles`, which holds x and y), each in the PadSpan room it was taken in: [{url, room}], at most STILLS_PER_ROOM
    a room and STILLS_MAX in all, the newest first. Pure."""
    pics = attrs.get("obstacle_picture")
    obs = attrs.get("obstacles")
    if not isinstance(pics, dict) or not isinstance(obs, dict):
        return []
    out: list[dict[str, Any]] = []
    per: dict[str, int] = {}
    for url in pics.values():
        m = _INDEX.search(str(url or ""))
        o = obs.get(m.group(1)) if m else None
        if not isinstance(o, dict) or not str(url).startswith("/api/"):
            continue
        try:
            room = _room_of(rooms, *apply(to_m, float(o["x"]), float(o["y"])))
        except (KeyError, TypeError, ValueError):
            continue
        if room is None or per.get(room, 0) >= STILLS_PER_ROOM:
            continue
        per[room] = per.get(room, 0) + 1
        out.append({"url": str(url), "room": room})
        if len(out) >= STILLS_MAX:
            break
    return out


def merged(reads: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per room, from its photos' reads ([{room, floor, colour}]): the material most of them say (the first said on a
    tie) and the middle of their colours, channel by channel. {room: {floor, colour, n}}. Pure."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in reads:
        if r.get("floor"):
            by.setdefault(r["room"], []).append(r)
    out: dict[str, dict[str, Any]] = {}
    for room, rs in by.items():
        count: dict[str, int] = {}
        for r in rs:
            count[r["floor"]] = count.get(r["floor"], 0) + 1
        floor = max(count, key=lambda k: (count[k], -[r["floor"] for r in rs].index(k)))
        cols = [r["colour"] for r in rs if r["floor"] == floor and isinstance(r.get("colour"), str)]
        colour = None
        if cols:
            ch = [sorted(int(c[i:i + 2], 16) for c in cols) for i in (1, 3, 5)]
            colour = "#" + "".join(f"{v[len(v) // 2]:02x}" for v in ch)
        out[room] = {"floor": floor, "colour": colour, "n": len(rs)}
    return out


async def _still_bytes(hass: HomeAssistant, url: str) -> bytes | None:
    """One of the robot's photos from Home Assistant itself (its camera's own address with its own token)."""
    import aiohttp  # noqa: PLC0415
    from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415
    from homeassistant.helpers.network import NoURLAvailableError, get_url  # noqa: PLC0415
    try:
        base = get_url(hass, allow_external=False, allow_cloud=False, prefer_external=False)
    except NoURLAvailableError:
        return None
    async with async_get_clientsession(hass, verify_ssl=False).get(base.rstrip("/") + url, allow_redirects=False,
                                                                   timeout=aiohttp.ClientTimeout(total=30)) as resp:
        if resp.status != 200:
            return None
        raw = await resp.read()
    return raw if 0 < len(raw) <= STILL_BYTES_MAX else None


@websocket_api.websocket_command({"type": "padspan_ha/house3d_robot_floors", vol.Optional("stills"): bool})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_house3d_robot_floors(hass: HomeAssistant, connection, msg) -> None:
    """The linked robot's floors, offered: {types: {room: material}, stills: {room: {floor, colour, n}}, photos (its
    photos there were), read (read well), ai_task, why ("no_robot", "no_photos", "no_ai", "photos_off" or None)}.
    stills false: the types only, no AI. Stores nothing."""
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
    out["types"] = floor_types(attrs, to_m, rooms)
    if msg.get("stills") is False:
        connection.send_result(msg["id"], out)
        return
    shots = stills_of(attrs, to_m, rooms)
    out["photos"] = len(shots)
    settings = getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    ai = P.ai_task(hass, with_backup=True)
    if not shots:
        out["why"] = "no_photos"
    elif settings.get("ai_photos_enabled") is False:
        out["why"] = "photos_off"
    elif not ai.get("ready"):
        out["why"] = "no_ai"
    if out["why"]:
        connection.send_result(msg["id"], out)
        return
    out["ai_task"] = ai["ai_task"]
    instructions, structure = P.request("floor", None)
    reads = []
    t0 = time.monotonic()
    for s in shots:
        try:
            raw = await _still_bytes(hass, s["url"])
            if raw is None:
                continue
            mime = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
            P._bump(hass, "photo_subject:floor")
            answer, _by = await P.ask_ai(hass, ai, instructions, structure, raw, mime, "PadSpan robot floor photo")
            got = P.parse("floor", None, answer)
            P._bump(hass, "photo_read:ok" if got.get("ok") else "photo_read:bad_answer")
            if got.get("ok"):
                reads.append({"room": s["room"], "floor": got["floor"], "colour": got.get("colour")})
        except Exception as err:  # noqa: BLE001 — one photo that cannot be read is skipped
            P._bump(hass, "photo_read:error")
            _quiet_error("robot_floors:read")
            _LOGGER.debug("PadSpan: a robot floor photo could not be read: %s", P._why(err))
    out["read"] = len(reads)
    out["stills"] = merged(reads)
    out["secs"] = round(time.monotonic() - t0, 1)
    connection.send_result(msg["id"], out)


WS_COMMANDS = (ws_house3d_robot_floors,)
