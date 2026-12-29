# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers that write the metric fabric: scanners, beacons, lights, rooms, walls, floors, map transforms.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import copy
import logging
import math
import voluptuous as vol
from typing import Any
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from .const import (
    refusal,
    NOT_LOADED_MESSAGE,
    DOMAIN,
    DATA_SETTINGS,
    DATA_MAPS,
    DATA_MODEL,
    DATA_FABRIC,
    DATA_OBJECTS,
    DEFAULT_FLOOR_ID,
    DATA_CALIBRATION,
    DATA_ADAPTIVE,
    DATA_ALERTS,
    DATA_MOVEMENT,
    DATA_TRACEBACK,
    DATA_DEVICE_REGISTRY,
    FABRIC_STORE_KEY,
)
from .fabric_truth import cluster_count as _cluster_count, geom_bbox_m as _geom_bbox_m
from .licence import hass_addon_allowed, placement_tier
from .model_store import KEEP_HEIGHT
from .snapshot_builder import _live_snapshot
from .ws_common import (admin_if_enhanced_security, trim_if_enhanced_security, _invalidate_snapshot_cache, _tier_at_least, finite_float,
                        id_text, metres, name_text, shallow, POSITION_MAX_M)
from .ws_backup import _auto_backup
from .telemetry import OPEN_EDGE_ACTIONS, bump as _bump
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

# A refusal that names a product the user cannot find is a dead end. Both
# light-placement gates say the same thing, once, and it points at the two
# places that can resolve it: the licence card, and the page that sells a key.
# PadSpan Pro alone: Bright Pro is no longer sold (the owner, 2026-12-05).
_PRO_REQUIRED_MSG = (
    "Light placement needs PadSpan Pro. "
    "Enter a key in Settings \u2192 Features \u2192 PadSpan licence, "
    "or get one at https://padspan.traks.ca/#pro"
)

# A device's height above its floor (Live Aboard), on its placement record:
# metres, or null to clear it. Kept 0 to MAX_HEIGHT_M, to the centimetre, as
# a scanner's is (fabric_store.device_height); NaN or infinity is refused.
_HEIGHT = vol.Any(None, vol.Coerce(float))
_HEIGHT_MSG = "z_m must be a height in metres, or null to go back to the default"
_HEIGHTS_MAX = 2000
# Walls one save may set (a real home has a few dozen), and an angle in
# radians: a few turns either way is any plan's turn or lean.
BARRIERS_MAX = 1000
ANGLE_MAX_RAD = 100.0
_ANGLE = vol.All(vol.Coerce(float), finite_float, vol.Range(min=-ANGLE_MAX_RAD, max=ANGLE_MAX_RAD))


def _height_ok(v: Any) -> bool:
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                         and abs(v) <= POSITION_MAX_M)


def _heights_of(msg: dict, id_key: str) -> dict[str, Any] | str:
    """{id: z_m or None} from {<id_key>, z_m} or from {heights}; else why not."""
    one, many = id_key in msg, "heights" in msg
    if one == many:
        return f"give either {id_key} with z_m, or heights"
    if one:
        key = (msg.get(id_key) or "").strip()
        if not key or "z_m" not in msg:
            return f"{id_key} and z_m (a height, or null) are both needed"
        out = {key: msg["z_m"]}
    else:
        if "z_m" in msg:
            return "with heights, each height goes in it: no z_m beside it"
        out = {str(k).strip(): v for k, v in (msg.get("heights") or {}).items()}
        if not out or "" in out or len(out) > _HEIGHTS_MAX:
            return f"heights holds 1 to {_HEIGHTS_MAX} ids, each with a height or null"
    if not all(_height_ok(v) for v in out.values()):
        return _HEIGHT_MSG
    return out



@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_scanner_remove",
        "source": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_scanner_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove a scanner from the positioning fabric."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    source = (msg.get("source") or "").strip()
    if not source:
        connection.send_error(msg["id"], "invalid", "Pick a receiver first.")
        return
    await mdl.async_remove_scanner(source)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_light_position_set",
        "entity_id": id_text,
        vol.Required("x_m"): metres,
        vol.Required("y_m"): metres,
        vol.Optional("floor_id"): id_text,
        vol.Optional("color"): name_text,
        vol.Optional("shape"): name_text,
        vol.Optional("rotation"): finite_float,
        vol.Optional("width_cm"): finite_float,
        vol.Optional("height_cm"): finite_float,
        vol.Optional("margin_cm"): finite_float,
        vol.Optional("label"): name_text,
        # Its height above its floor, for Live Aboard: left out, the stored
        # height stays (a drag never wipes it); null clears it.
        vol.Optional("z_m"): _HEIGHT,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_light_position_set(hass: HomeAssistant, connection, msg) -> None:
    """Place a light in real-world metres. No photo involved.

    PadSpan Pro editing. The gate used to sit on the per-photo light list in
    maps_update, which the UI stopped writing when lights moved to metres —
    so the licence guarded a path nothing used while the live one was open.
    """
    if not _tier_at_least(hass, placement_tier()):
        connection.send_error(msg["id"], "pro_required", _PRO_REQUIRED_MSG)
        return
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    eid = (msg.get("entity_id") or "").strip()
    # Fans, motion sensors, temperature sensors and (gap #8, best-in-class
    # roadmap) locks are placed on the lights map exactly like a light —
    # same store, same metres, same drag. The binary_sensor/sensor gates are
    # by domain only; the frontend admits motion-class and temperature-class
    # sensors alone, and a stray placement of another class is harmless (an
    # unlit marker). lock.* needs no such gate — every lock entity is
    # relevant, there is no sub-class to exclude.
    if not (eid.startswith("light.") or eid.startswith("fan.") or eid.startswith("binary_sensor.")
            or eid.startswith("sensor.") or eid.startswith("lock.")):
        connection.send_error(msg["id"], "invalid", "Pick a light, fan, motion sensor, temperature, humidity or air-quality sensor, or lock.")
        return
    if not _height_ok(msg.get("z_m")):
        connection.send_error(msg["id"], "invalid", _HEIGHT_MSG)
        return
    # Its looks (colour, fixture shape, size, rotation, margin, label) are the
    # lighting tier's. Below it, where placement alone has moved down the
    # ladder (licence.placement_tier), a placement moves the device and keeps
    # whatever looks its record already has: none are set, none are lost.
    old = mdl.light_positions_m().get(eid) or {}
    looks = msg if _tier_at_least(hass, "bright") else old
    # Its size and angle (and a perimeter light's margin) come with its fixture shape: Advanced smart lighting's too
    # (the owner, 2026-11-26: "Yes, with the shapes").
    sized = msg if looks is msg or hass_addon_allowed(hass, "lighting") else old
    await mdl.async_set_light_position_m(
        eid, float(msg["x_m"]), float(msg["y_m"]),
        (msg.get("floor_id") or "").strip() or DEFAULT_FLOOR_ID,
        color=(looks.get("color") or "").strip(),
        shape=(looks.get("shape") or "").strip(),
        rotation=float(sized.get("rotation") or 0.0),
        width_cm=sized.get("width_cm"),
        height_cm=sized.get("height_cm"),
        margin_cm=sized.get("margin_cm"),
        label=(looks.get("label") or "").strip(),
        z_m=msg["z_m"] if "z_m" in msg else KEEP_HEIGHT,
    )
    _bump(hass, "light_placed")
    connection.send_result(msg["id"], {"ok": True, "entity_id": eid})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_light_height_set",
        vol.Optional("entity_id"): str,
        vol.Optional("z_m"): _HEIGHT,
        # Several at once, in one write: {entity_id: z_m or null}.
        vol.Optional("heights"): {str: _HEIGHT},
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_light_height_set(hass: HomeAssistant, connection, msg) -> None:
    """Set only the height of a placed device (any placement record: a
    light, a fan, a sensor, a lock), x/y untouched: {entity_id, z_m} or
    {heights: {entity_id: z_m}}, a z_m of null clearing it (back to the
    default for its kind). The same gate as placing a light, and the same
    fabric write path, so the history sees it like a placement. All or
    nothing: a device with no placement record refuses the lot."""
    if not _tier_at_least(hass, placement_tier()):
        connection.send_error(msg["id"], "pro_required", _PRO_REQUIRED_MSG)
        return
    heights = _heights_of(msg, "entity_id")
    if isinstance(heights, str):
        connection.send_error(msg["id"], "invalid", heights)
        return
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    missing = await mdl.async_set_light_heights(heights)
    if missing:
        more = f" (and {len(missing) - 1} more)" if len(missing) > 1 else ""
        connection.send_error(msg["id"], "not_found",
                              f"{missing[0]}{more} is not placed on the map, so there is no place "
                              "to keep its height. Nothing was changed.")
        return
    stored = mdl.light_positions_m()
    connection.send_result(msg["id"], {"ok": True, "heights": {
        eid: (stored.get(eid) or {}).get("z_m") for eid in heights}})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_light_remove",
        "entity_id": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_light_remove(hass: HomeAssistant, connection, msg) -> None:
    """Un-place a light (it returns to automatic room clustering). Bright-tier editing."""
    if not _tier_at_least(hass, placement_tier()):
        connection.send_error(msg["id"], "pro_required", _PRO_REQUIRED_MSG)
        return
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    eid = (msg.get("entity_id") or "").strip()
    if not eid:
        connection.send_error(msg["id"], "invalid", "Pick a Home Assistant entity first.")
        return
    await mdl.async_remove_light_position_m(eid)
    _bump(hass, "light_removed")
    connection.send_result(msg["id"], {"ok": True, "entity_id": eid})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_beacon_position_set",
        "key": id_text,
        vol.Required("x_m"): metres,
        vol.Required("y_m"): metres,
        vol.Optional("floor_id"): id_text,
        vol.Optional("room"): name_text,
        vol.Optional("kind"): name_text,
        vol.Optional("label"): name_text,
        # As a light's: left out, the stored height stays; null clears it.
        vol.Optional("z_m"): _HEIGHT,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_beacon_position_set(hass: HomeAssistant, connection, msg) -> None:
    """Pin a beacon in real-world metres. No photo involved."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    key = (msg.get("key") or "").strip()
    if not key:
        connection.send_error(msg["id"], "invalid", "Pick a beacon first.")
        return
    if not _height_ok(msg.get("z_m")):
        connection.send_error(msg["id"], "invalid", _HEIGHT_MSG)
        return
    fl = (msg.get("floor_id") or "").strip() or DEFAULT_FLOOR_ID
    x_m, y_m = float(msg["x_m"]), float(msg["y_m"])
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    # positioning_innermost_room: the smallest outline holding it, as the live guess names rooms.
    room = (msg.get("room") or "").strip() or (mdl.beacon_room_from_geometry(x_m, y_m, fl, innermost=True)
                                               if innermost_on(hass) else mdl.beacon_room_from_geometry(x_m, y_m, fl))
    await mdl.async_set_beacon_position_m(
        key, x_m, y_m, fl,
        room=room, kind=(msg.get("kind") or "").strip(),
        label=(msg.get("label") or "").strip(),
        z_m=msg["z_m"] if "z_m" in msg else KEEP_HEIGHT,
    )
    connection.send_result(msg["id"], {"ok": True, "key": key, "room": room})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_beacon_height_set",
        vol.Optional("key"): str,
        vol.Optional("z_m"): _HEIGHT,
        vol.Optional("heights"): {str: _HEIGHT},
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_beacon_height_set(hass: HomeAssistant, connection, msg) -> None:
    """fabric_light_height_set for a fixed beacon (by its key), on the same
    gate as pinning one: only its height; x, y and room stay."""
    heights = _heights_of(msg, "key")
    if isinstance(heights, str):
        connection.send_error(msg["id"], "invalid", heights)
        return
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    missing = await mdl.async_set_beacon_heights(heights)
    if missing:
        connection.send_error(msg["id"], "not_found",
                              f"Beacon {missing[0]} is not pinned on the map. Nothing was changed.")
        return
    stored = mdl.beacon_positions_m()
    connection.send_result(msg["id"], {"ok": True, "heights": {
        k: (stored.get(k) or {}).get("z_m") for k in heights}})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_beacon_remove",
        "key": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_beacon_remove(hass: HomeAssistant, connection, msg) -> None:
    """Un-pin a beacon from the positioning fabric.

    The deletion counterpart to a manual beacon placement: a batch save only
    writes the entries it carries, so dropping a pin from an editor's draft
    has to be an explicit removal or the fabric keeps it (and re-injects it
    into the map on the next re-derive).

    Its automatic calibration points go with the pin, after a backup ("auto_removed": how many): they are PadSpan's
    own readings of the spot it was pinned at, and with the pin gone nothing says the beacon was ever there. Left in,
    they stayed for good (tests/test_unpin_auto_points.py has the house that showed it). No backup, none removed: the
    pin still goes.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    key = (msg.get("key") or "").strip()
    if not key:
        connection.send_error(msg["id"], "invalid", "Pick a beacon first.")
        return
    was_pinned = key in (mdl.beacon_positions_m() or {})
    await mdl.async_remove_beacon_position_m(key)
    removed = 0
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    from .calibration_store import PointsChangeRefused  # noqa: PLC0415
    try:
        # Its points under its own key, and any from when it was one object with others (shared_beacons.moved_keys).
        from .shared_beacons import async_shared_beacons, moved_keys  # noqa: PLC0415
        await async_shared_beacons(hass)
        its = {key, *(old for old, new in moved_keys(hass).items() if new == key)}
        if was_pinned and cal is not None and its & set(cal.unpinned_auto(mdl.beacon_positions_m() or {})):
            await cal.async_backup_first("Before an unpinned beacon's automatic points were removed")
            removed = await cal.async_remove_auto(its)
            _bump(hass, "unpin_auto_removed")
    except PointsChangeRefused:
        pass    # no backup: the pin is gone, its points stay, and Calibration's Model tab offers them
    except Exception:  # noqa: BLE001 - the pin is gone; its points stay, and Calibration's Model tab offers them
        _quiet_error("ws_fabric:unpin_auto")
    connection.send_result(msg["id"], {"ok": True, "auto_removed": removed})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_room_add",
        "room": name_text,
        vol.Optional("floor_id"): id_text,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_room_add(hass: HomeAssistant, connection, msg) -> None:
    """Add a PadSpan-native room (no HA area needed)."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    room = (msg.get("room") or "").strip()
    if not room:
        connection.send_error(msg["id"], "invalid", "Pick a room first.")
        return
    floor_id = (msg.get("floor_id") or "").strip() or DEFAULT_FLOOR_ID
    # Three separate writes, not one: async_ensure_rooms only guarantees the
    # room EXISTS in room_meta (it defaults floor_id to DEFAULT_FLOOR_ID and
    # is shared with callers that never want to move an existing room), so a
    # caller asking for a specific floor has to move it explicitly afterward
    # — and only if the room already has a room_meta entry to move (it always
    # will, straight out of async_ensure_rooms, but the guard costs nothing).
    # The adjacency entry is seeded separately because a brand-new room with
    # no neighbours yet still needs a `[]` list to exist, or later adjacency
    # reads/writes that assume every known room has an entry would KeyError.
    await mdl.async_ensure_rooms([room])
    # Update floor_id if provided
    rm = mdl.data.get("room_meta", {})
    if room in rm:
        rm[room]["floor_id"] = floor_id
        await mdl.store.async_save(mdl.data)
    # Also init adjacency entry if not present
    adj = mdl.data.setdefault("room_adjacency", {})
    if room not in adj:
        adj[room] = []
        await mdl.store.async_save(mdl.data)
    _bump(hass, "room_committed")
    connection.send_result(msg["id"], {"ok": True, "room": room, "floor_id": floor_id})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_room_remove",
        "room": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_room_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove a room from the fabric: geometry, metadata, adjacency, scanners.

    This used to edit mdl.data directly — room_meta, adjacency and the scanner
    map — and never touched room_geometry_m, which had since moved to the
    FabricStore. The room's SHAPE therefore survived every delete, so it kept
    drawing on the map and kept being a room the positioning pipeline could
    choose. The store owns the write now, in one call, so there is no longer a
    place for a fourth copy to be forgotten.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    room = (msg.get("room") or "").strip()
    if not room:
        connection.send_error(msg["id"], "invalid", "Pick a room first.")
        return
    res = await mdl.async_remove_room(room)
    if not res.get("ok"):
        connection.send_error(msg["id"], "invalid", res.get("error") or "remove failed")
        return
    _invalidate_snapshot_cache(hass)
    _LOGGER.info("Fabric: removed room %s (geometry=%s, %d scanners detached)",
                 room, res.get("geometry_removed"), res.get("scanners_detached", 0))
    connection.send_result(msg["id"], {**res, "removed": room})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_sync_mode_set",
        "mode": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_sync_mode_set(hass: HomeAssistant, connection, msg) -> None:
    """Switch fabric sync mode: 'auto' (sync from HA) or 'manual' (standalone)."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    mode = (msg.get("mode") or "").strip().lower()
    if mode not in ("auto", "manual"):
        connection.send_error(msg["id"], "invalid", "The mode is “auto” or “manual”.")
        return
    await mdl.async_set_sync_mode(mode)
    # If switching to auto, trigger immediate HA sync
    if mode == "auto":
        try:
            await mdl.async_sync_from_ha()
        except Exception:
            _quiet_error("ws_fabric:sync_mode_set")
            # The mode switch itself already succeeded and was already
            # persisted above — this is only the "don't make the user wait
            # for the next scheduled sync" convenience. A failure here (HA
            # areas/registry transiently unavailable, say) must not fail the
            # whole command and revert a mode the user just chose; the next
            # scheduled sync picks it up regardless.
            pass
    connection.send_result(msg["id"], {"ok": True, "mode": mode})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_scanner_position_set",
        "source": id_text,
        # Coerce, not float: the browser sends 2.0 back as the integer 2, and
        # a plain float check refused it — so a scanner at a whole-metre
        # height or position could never be saved again ("Saved N, failed 1").
        vol.Required("x_m"): metres,
        vol.Required("y_m"): metres,
        vol.Optional("z_m"): metres,
        vol.Optional("floor_id"): id_text,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_scanner_position_set(hass: HomeAssistant, connection, msg) -> None:
    """Set a scanner's real-world position in metres."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    source = (msg.get("source") or "").strip()
    if not source:
        connection.send_error(msg["id"], "invalid", "Pick a receiver first.")
        return
    await mdl.async_set_scanner_position_m(
        source, float(msg["x_m"]), float(msg["y_m"]),
        float(msg.get("z_m", 2.4)),
        (msg.get("floor_id") or "").strip() or DEFAULT_FLOOR_ID,
    )
    connection.send_result(msg["id"], {"ok": True, "source": source})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_scanners_place",
        vol.Required("places"): dict,
        vol.Optional("remove"): [str],
        vol.Optional("note"): str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_scanners_place(hass: HomeAssistant, connection, msg) -> None:
    """Calibration's Radio verifier (views/radio_verifier.js, 2026-12-21): receivers put at places in one write, after a
    backup of the fabric, each by the owner's press: a nudge, two receivers' dots swapped, a receiver's dot put where the
    phone found it, and the Undo of each (the places they had). places: {source: {x_m, y_m, z_m, floor_id}}; remove:
    receivers to take off the plan again (the Undo of placing one that had no place)."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    fab = getattr(mdl, "fabric", None) if mdl else None
    if fab is None:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    places: dict[str, dict] = {}
    for src, p in (msg.get("places") or {}).items():
        try:
            x, y, z = float(p["x_m"]), float(p["y_m"]), float(p.get("z_m", 2.4))
        except (KeyError, TypeError, ValueError):
            x = y = z = math.nan
        if not str(src).strip() or not all(math.isfinite(v) for v in (x, y, z)):
            connection.send_error(msg["id"], "invalid", "A receiver's place is not a number.")
            return
        places[str(src).strip()[:200]] = {"x_m": x, "y_m": y, "z_m": z, "map_id": None,
                                          "floor_id": str(p.get("floor_id") or "").strip()[:80] or DEFAULT_FLOOR_ID}
    remove = [str(s).strip()[:200] for s in msg.get("remove") or () if str(s).strip() and str(s).strip() not in places]
    if not places and not remove:
        connection.send_error(msg["id"], "invalid", "Pick a receiver first.")
        return
    backup = await _auto_backup(hass, str(msg.get("note") or "Before the Radio verifier moved receivers")[:200],
                                [FABRIC_STORE_KEY], slot="radio_verifier", slot_keep=3)
    if not backup:
        connection.send_error(msg["id"], "backup_failed", "The safety backup couldn't be made, so no receiver was moved.")
        return
    await fab.async_spatial_update(set_scanners=places, remove_scanners=remove, op="scanner_set")
    connection.send_result(msg["id"], {"ok": True, "placed": len(places), "removed": len(remove), "backup": backup})


def plan_rooms_m(maps_list: list[dict], mdl: Any) -> tuple[dict[str, dict], dict[str, str], dict[str, dict[str, dict]]]:
    """Rooms drawn on a floor plan, for "Put my receivers in their rooms" (review 2026-11-13, break 5: a room drawn by
    hand reached the house only through the Setup Wizard's "Put it on the map", after the receivers step, so the button
    could not use it). In metres, on its plan's floor, for a plan with a scale: the arithmetic "Put it on the map"
    previews (fabric_truth.recompute_room_from_map). Read only: no room is written to the house here. And the rooms
    drawn only on a plan with no scale yet, {room: map_id}, so the button can say what is missing. And (review
    2026-11-11) a room of one name traced on plans of two floors or more, {room: {floor_id: outline}}: never one picked
    blind (the last plan's was), receivers_to_rooms takes the one on the receiver's area's floor."""
    from . import fabric_truth  # noqa: PLC0415
    found: dict[str, dict[str, dict]] = {}
    waiting: dict[str, str] = {}
    for m in maps_list or []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        readable = fabric_truth.placement_is_readable(mdl.map_transform(m["id"]) or {})
        fid = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
        for room in (m.get("room_bounds") or {}):
            geo = fabric_truth.recompute_room_from_map(m, room, mdl) if readable else None
            if geo and geo.get("type") == "poly":
                found.setdefault(room, {})[fid] = {**geo, "floor_id": fid}
            elif not readable:
                waiting.setdefault(room, str(m["id"]))
    rooms = {r: next(iter(f.values())) for r, f in found.items() if len(f) == 1}
    return rooms, {r: mid for r, mid in waiting.items() if r not in found}, {r: f for r, f in found.items() if len(f) > 1}


def receivers_to_rooms(scanners: dict[str, Any], rooms: dict[str, Any], placed: set[str], live: set[str],
                       waiting: dict[str, str] | None = None, split: dict[str, dict[str, dict]] | None = None,
                       area_floor: dict[str, str] | None = None) -> tuple[dict[str, dict], list[dict]]:
    """Pure. "Put my receivers in their rooms" (owner, 2026-11-12): each live receiver (`live`: ws_radios.live_radios,
    the one rule; the model's scanners also keep other devices that have an area) whose room (its Home Assistant area,
    or the room set by hand) has an outline goes to a point inside that outline (plan_geom.inner_point: never out in an
    L's notch), on its floor, at the default height, to be dragged to where it is mounted. Never one that already has a
    position (`placed`: in metres or on a plan). `waiting`: rooms drawn only on a plan with no scale yet ({room:
    map_id}, plan_rooms_m). `split`: a room traced on plans of two floors or more (plan_rooms_m), the one on the floor of
    the receiver's room's Home Assistant area (`area_floor`, {area name: floor id}) taken, else the receiver skipped:
    two_plans. (positions {source: {x_m, y_m, z_m, floor_id}}, skipped [{source, why: placed_already | no_area |
    two_plans | no_outline | no_scale (with map_id)}])."""
    from .plan_geom import inner_point  # noqa: PLC0415
    out: dict[str, dict] = {}
    skipped: list[dict] = []
    for src in sorted(live):
        s = (scanners or {}).get(src)
        room = s.get("room") if isinstance(s, dict) else None
        many = (split or {}).get(room) if room and room not in (rooms or {}) else None
        geo = many.get((area_floor or {}).get(room)) if many else ((rooms or {}).get(room) if room else None)
        pts = (geo or {}).get("points_m") or []
        if src in placed:
            skipped.append({"source": src, "why": "placed_already"})
        elif not room:
            skipped.append({"source": src, "why": "no_area"})
        elif many and geo is None:
            skipped.append({"source": src, "why": "two_plans"})
        elif len(pts) < 3 and room in (waiting or {}):
            skipped.append({"source": src, "why": "no_scale", "map_id": waiting[room]})
        elif len(pts) < 3:
            skipped.append({"source": src, "why": "no_outline"})
        else:
            x, y = inner_point(pts)
            out[src] = {"x_m": round(float(x), 3), "y_m": round(float(y), 3), "z_m": 2.4,
                        "floor_id": str(geo.get("floor_id") or DEFAULT_FLOOR_ID), "map_id": None}
    return out, skipped


def _same_spot(now: dict | None, was: list) -> bool:
    """A receiver still exactly where the press put it: x, y, its height and its floor (one moved, raised or refiled since is left)."""
    return bool(now) and abs(float(now.get("x_m", 1e9)) - was[0]) < 1e-3 and abs(float(now.get("y_m", 1e9)) - was[1]) < 1e-3 \
        and abs(float(now.get("z_m", 1e9)) - was[2]) < 1e-3 and str(now.get("floor_id") or "") == str(was[3])


@websocket_api.websocket_command({
    "type": "padspan_ha/receivers_to_rooms",
    vol.Optional("undo"): bool,
    vol.Optional("dry_run"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_receivers_to_rooms(hass: HomeAssistant, connection, msg) -> None:
    """Every live receiver with a room that has an outline, and no position yet, put inside its room: one backup of the
    fabric, then one write through the one spatial writer (fabric.async_spatial_update, as each receiver's own save).
    What it placed is kept (settings.ai_map_wizard.receivers_placed, the smallest record the stores allow), so its Undo
    survives a reload: `undo` takes a backup, then takes back in one write only those still exactly where it put them
    (one moved, raised or refiled since is left). Counted (setup_receivers_rooms:pressed|undone, setup_receivers_placed:<band>)."""
    from .ai_wizard import async_mark  # noqa: PLC0415
    from .maps_store import MapsStore  # noqa: PLC0415
    from .telemetry import rooms_band  # noqa: PLC0415
    from .ws_radios import live_radios  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    mdl, fab, st = dom.get(DATA_MODEL), dom.get(DATA_FABRIC), dom.get(DATA_SETTINGS)
    if mdl is None or fab is None:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    now = mdl.scanner_positions_m()
    if msg.get("undo"):
        was = (((st.data if st else {}) or {}).get("ai_map_wizard") or {}).get("receivers_placed") or {}
        gone = [s for s, w in was.items() if _same_spot(now.get(s), w)]
        if gone:
            if not await _auto_backup(hass, "Before taking receivers back out of their rooms", [FABRIC_STORE_KEY]):
                connection.send_error(msg["id"], "backup_failed", "The safety backup couldn't be made, so no receiver was moved.")
                return
            await fab.async_spatial_update(remove_scanners=gone, op="receivers_to_rooms_undo")
            _invalidate_snapshot_cache(hass)
        await async_mark(hass, "receivers_placed", placed={})
        _bump(hass, "setup_receivers_rooms:undone")
        connection.send_result(msg["id"], {"ok": True, "undone": gone, "left": [s for s in was if s not in gone]})
        return
    maps = dom.get(DATA_MAPS)
    on_plans = {MapsStore.receiver_key(r) for m in (maps.list_maps() if maps is not None else []) for r in (m.get("receivers") or [])
                if isinstance(r, dict)} - {""}
    live = {str(r.get("source")) for r in live_radios(hass) if isinstance(r, dict) and r.get("source")}
    # The house's own rooms, and (review 2026-11-13) rooms drawn on a plan with a scale that aren't on the house yet:
    # those count as soon as they are drawn; the house's outline wins where both have one.
    plan_rooms, waiting, split = plan_rooms_m(maps.list_maps() if maps is not None else [], mdl)
    house_rooms = mdl.room_geometry_m()
    split = {r: f for r, f in split.items() if r not in house_rooms}
    area_floor: dict[str, str] = {}
    if split:                                    # a room traced on two floors' plans: its Home Assistant area's floor decides
        from homeassistant.helpers import area_registry as ar  # noqa: PLC0415
        area_floor = {a.name: str(a.floor_id) for a in ar.async_get(hass).async_list_areas() if a.name and getattr(a, "floor_id", None)}
    pos, skipped = receivers_to_rooms(mdl.data.get("scanners") or {}, {**plan_rooms, **house_rooms}, set(now) | on_plans, live,
                                      {r: mid for r, mid in waiting.items() if r not in house_rooms}, split, area_floor)
    if msg.get("dry_run"):                       # what a press would do now, and what its Undo would take back: Setup's count and reasons
        kept = (((st.data if st else {}) or {}).get("ai_map_wizard") or {}).get("receivers_placed") or {}
        connection.send_result(msg["id"], {"ok": True, "ready": [{"source": s, "room": (mdl.data.get("scanners") or {}).get(s, {}).get("room")} for s in pos],
                                           "skipped": skipped, "undo": sum(1 for s, w in kept.items() if _same_spot(now.get(s), w))})
        return
    if pos:
        if not await _auto_backup(hass, "Before putting receivers in their rooms", [FABRIC_STORE_KEY]):
            connection.send_error(msg["id"], "backup_failed", "The safety backup couldn't be made, so no receiver was moved.")
            return
        await fab.async_spatial_update(set_scanners=pos, op="receivers_to_rooms")
        _invalidate_snapshot_cache(hass)
        await async_mark(hass, "receivers_placed", placed={s: [p["x_m"], p["y_m"], p["z_m"], p["floor_id"]] for s, p in pos.items()})
    _bump(hass, "setup_receivers_rooms:pressed")
    _bump(hass, f"setup_receivers_placed:{rooms_band(len(pos))}")
    rooms = {s: (mdl.data.get("scanners") or {}).get(s, {}).get("room") for s in pos}
    connection.send_result(msg["id"], {"ok": True, "placed": [{"source": s, "room": rooms[s], "x_m": p["x_m"], "y_m": p["y_m"]} for s, p in pos.items()],
                                       "skipped": skipped})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_scanner_z_set",
        "source": str,
        vol.Required("z_m"): finite_float,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_scanner_z_set(hass: HomeAssistant, connection, msg) -> None:
    """Set only a scanner's mounting height (z stays through map syncs)."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    ok = await mdl.async_set_scanner_z_m((msg.get("source") or "").strip(), float(msg["z_m"]))
    if not ok:
        connection.send_error(msg["id"], "not_found", "This receiver isn't placed on a floor plan yet, so it has no height to set.")
        return
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_floor_elevations_set",
        "floors": list,  # [{id, level?, floor_to_floor_m?, base_elevation_m?}]
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_floor_elevations_set(hass: HomeAssistant, connection, msg) -> None:
    """Upsert per-floor elevation data (floor-to-floor height / base elevation).

    Merge-only: unlisted floors are untouched; ids unknown to the ModelStore
    (HA-registry floor ids appear here the first time elevation data is
    written for them) are created.  Null clears a field.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    floors = await mdl.async_set_floor_elevations(msg.get("floors") or [])
    connection.send_result(msg["id"], {
        "floors": floors,
        "floor_elevations": mdl.floor_base_elevations_m(),
    })


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_correct_room",
        "floor_id": str,
        "room": str,
        "geometry": dict,
        vol.Optional("source_map_id"): str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_correct_room(hass: HomeAssistant, connection, msg) -> None:
    """Directly correct one room's real-world shape in the FabricStore.

    Always allowed — a committed floor blocks bulk re-commits, never
    corrections. This is the room editor's save path.

    `source_map_id` is the client asserting "this geometry is, unedited, what
    that map's placement implies right now" — the Rooms tab sends it only
    when committing an untouched Map-placements candidate room. The stamp's
    transform is read HERE, from the model store, never from the client: the
    claim is about the server's current placement, so the server records what
    that placement actually is. No readable placement, no stamp — the write
    still happens, it just carries no claim.
    """
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    if not fab:
        connection.send_error(msg["id"], "no_fabric", NOT_LOADED_MESSAGE)
        return
    room = (msg.get("room") or "").strip()
    geo = msg.get("geometry")
    if not room or not isinstance(geo, dict):
        connection.send_error(msg["id"], "invalid", "Pick a room and give its shape.")
        return
    source_map_id = (msg.get("source_map_id") or "").strip() or None
    source_transform = None
    source_image = None
    if source_map_id:
        from . import fabric_truth  # noqa: PLC0415
        mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
        ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
        source_transform = fabric_truth.placement_snapshot(
            mdl.map_transform(source_map_id) if mdl else None)
        if source_transform is None:
            source_map_id = None
        elif ms:
            source_image = fabric_truth.image_identity(ms.get_map(source_map_id))
    res = await fab.async_correct_room(
        msg.get("floor_id") or DEFAULT_FLOOR_ID, room, geo,
        source_map_id=source_map_id, source_transform=source_transform,
        source_image=source_image)
    if not res.get("ok"):
        connection.send_error(msg["id"], res.get("error", "failed"), str(res))
        return
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_rooms_merge",
        "floor_id": str,
        "keep": str,
        "rooms": [str],
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_rooms_merge(hass: HomeAssistant, connection, msg) -> None:
    """Merge rooms into one (the Rooms tab, 2026-11-10): `keep`'s outline
    becomes one clean polygon round it and `rooms` (plan_geom.merge_outline,
    the same pure function Rooms from plans merges with: one code path),
    saved through the room editor's own correction; then each of `rooms` is
    deleted as the editor's Delete does (shape, meta, adjacency, scanner
    assignments). A safety backup first (fabric and model), refused without
    one. Polygons only; every room on this floor. Calibration labels are
    never changed."""
    from . import plan_geom  # noqa: PLC0415
    from .const import FABRIC_STORE_KEY, MODEL_STORE_KEY  # noqa: PLC0415
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not fab or not mdl:
        connection.send_error(msg["id"], "no_fabric", NOT_LOADED_MESSAGE)
        return
    floor_id = (msg.get("floor_id") or "").strip() or DEFAULT_FLOOR_ID
    keep = (msg.get("keep") or "").strip()
    others = [r for r in dict.fromkeys(str(x).strip() for x in msg.get("rooms") or []) if r and r != keep]
    geo = mdl.room_geometry_m()
    names = [keep, *others]
    if not keep or not others:
        connection.send_error(msg["id"], "invalid", "Pick two or more rooms to merge.")
        return
    bad = [r for r in names if not isinstance(geo.get(r), dict) or str(geo[r].get("floor_id")) != floor_id
           or geo[r].get("type", "poly") != "poly" or len(geo[r].get("points_m") or []) < 3]
    if bad:
        connection.send_error(msg["id"], "invalid", **refusal("Only outlined rooms on this floor merge: {rooms}", rooms=", ".join(bad)))
        return
    # Pillow and a pure-Python trace: up to a second or more on a small machine, so off the event loop (review B4).
    outline, pieces = await hass.async_add_executor_job(plan_geom.merge_outline, [geo[r]["points_m"] for r in names])
    outline = plan_geom.simplify(outline, 0.05)
    if pieces > 1 or len(outline) < 3:
        connection.send_error(msg["id"], "apart", "These rooms don't touch (more than a metre apart), so they can't be one outline. Move them together first.")
        return
    backup = await _auto_backup(hass, f"Before merging rooms: {', '.join(names)}", [FABRIC_STORE_KEY, MODEL_STORE_KEY], slot="room_merge", slot_keep=3)
    if not backup:
        connection.send_error(msg["id"], "backup_failed", "The safety backup couldn't be made, so nothing was merged.")
        return
    res = await fab.async_correct_room(floor_id, keep, {"type": "poly", "points_m": outline})
    if not res.get("ok"):
        connection.send_error(msg["id"], res.get("error", "failed"), str(res))
        return
    removed, failed = [], []
    for r in others:                                     # each delete checked: one that fails is said, not hidden (review B10)
        try:
            res = await mdl.async_remove_room(r)
        except Exception:  # noqa: BLE001
            _quiet_error("ws_fabric:rooms_merge")
            res = {}
        (removed if res.get("ok") else failed).append(r)
    _bump(hass, "room_merged")
    _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"ok": not failed, "room": keep, "removed": removed, "failed": failed, "points_m": outline, "backup_id": backup,
                                       **({"message": f"Merged into \"{keep}\", but {', '.join(failed)} couldn't be deleted: it overlaps the merged room. "
                                                      "Delete it, or restore the safety backup."} if failed else {})})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_truth_candidates",
        "floor_id": str,
    }
)
@websocket_api.async_response
async def ws_fabric_truth_candidates(hass: HomeAssistant, connection, msg) -> None:
    """Read-only preview of every form of truth a floor's layout can come
    from, so the user can compare and pick the most accurate one BEFORE
    anything is committed to the base fabric.

    Returns {fabric, transforms} — each {rooms, stats} — plus the per-map
    placement table.

    THERE USED TO BE THREE. The third, `stack`, composed the hand-tuned
    alignment and anchored it to metres, and it was a genuine second opinion
    while the alignment was stored separately. It is derived from the same
    record `transforms` reads, so the two agree to 0.0 m by construction —
    measured over 20 maps, exactly zero. A truth selector offering two
    candidates that cannot differ is not a comparison, and an owner picking
    between them is being asked a question with one answer.

    `agrees` and the two repair buttons went with it, for the same reason: a
    map cannot disagree with itself. Every one of the four historical states
    they were built to catch — a trim, a 50 m displacement, a half-turn, a
    mirror — reports nothing here now, because the picture moves with the
    record. See `map_geometry_faults` for the faults that are still possible.
    """
    from . import fabric_truth

    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not fab or not mdl or not ms:
        connection.send_error(msg["id"], "no_stores", NOT_LOADED_MESSAGE)
        return
    fl = str(msg.get("floor_id") or DEFAULT_FLOOR_ID)
    all_maps = ms.data.get("maps") or []
    floor_maps = [m for m in all_maps if str(m.get("floor_id", DEFAULT_FLOOR_ID)) == fl]

    fabric_rooms = {r: g for r, g in fab.rooms_flat().items() if str(g.get("floor_id")) == fl}
    transforms_rooms = fabric_truth.rooms_from_transforms(floor_maps, mdl)

    gauge = fabric_truth.metre_gauge(mdl)
    _faults = {f["map_id"]: f for f in fabric_truth.map_geometry_faults(all_maps, mdl)}

    placements = []
    for m in floor_maps:
        mid = m.get("id", "")
        t = mdl.map_transform(mid) or {}
        placements.append({
            "map_id": mid,
            "name": m.get("name", mid),
            "system": {
                "origin_x_m": t.get("origin_x_m"), "origin_y_m": t.get("origin_y_m"),
                "scale_x_m": t.get("scale_x_m"), "scale_y_m": t.get("scale_y_m"),
                "rotation_rad": t.get("rotation_rad", 0),
                "shear_rad": t.get("shear_rad", 0),
                "measured": bool(t.get("reference_measurements")),
            } if t else None,
            "geometry_fault": _faults.get(mid),
        })

    # Rooms on this floor the explicit reconcile could safely re-derive —
    # provenance-stamped, unedited since, their source map's placement moved.
    # Rides in this response because the Rooms tab already fetches it on
    # every render; the ACTION is its own command below.
    reconcilable = [r for r in fabric_truth.reconcilable_rooms(fab.rooms_flat(), all_maps, mdl)
                    if r["floor_id"] == fl]

    # Maps on this floor whose trace and committed fabric have drifted apart
    # as a group — one of the two records predates a map change, and only a
    # person looking at the preview can tell which. Same ride-along.
    divergence = [d for d in fabric_truth.room_divergence_faults(fab.rooms_flat(), all_maps, mdl)
                  if d["floor_id"] == fl]

    connection.send_result(msg["id"], {
        "floor_id": fl,
        "fabric": {"rooms": fabric_rooms, "stats": fabric_truth.rooms_stats(fabric_rooms)},
        "transforms": {"rooms": transforms_rooms, "stats": fabric_truth.rooms_stats(transforms_rooms)},
        "world_gauge": gauge,
        "no_world_frame_reason": None if gauge else "no map anywhere in the house has a reference-measured scale",
        "placements": placements,
        "reconcilable": reconcilable,
        "divergence": divergence,
    })


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_rooms_reconcile",
        "floor_id": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_rooms_reconcile(hass: HomeAssistant, connection, msg) -> None:
    """Re-derive this floor's provenance-clean rooms from their maps' current
    placements. The ONE sanctioned map→fabric write, and only as this
    explicit command — never a side effect of another save.

    Eligibility is decided HERE, at execution time, by
    `fabric_truth.reconcilable_rooms` — a client cannot widen the set by
    sending room names, because it does not send any. A room a person has
    hand-corrected carries no provenance stamp and is structurally out of
    reach. Every skip and every failure is reported by name; nothing is
    swallowed. (Its silent, unconditional ancestor is the f3466fc incident —
    see the FabricStore header for why this one is shaped the way it is.)
    """
    from . import fabric_truth

    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not fab or not mdl or not ms:
        connection.send_error(msg["id"], "no_stores", NOT_LOADED_MESSAGE)
        return
    fl = str(msg.get("floor_id") or DEFAULT_FLOOR_ID)
    all_maps = ms.data.get("maps") or []
    maps_by_id = {m.get("id"): m for m in all_maps if m.get("id")}

    eligible = [r for r in fabric_truth.reconcilable_rooms(fab.rooms_flat(), all_maps, mdl)
                if r["floor_id"] == fl]
    fixed: list[str] = []
    failed: list[dict[str, str]] = []
    for r in eligible:
        m = maps_by_id.get(r["map_id"])
        geo = fabric_truth.recompute_room_from_map(m, r["room"], mdl) if m else None
        if geo is None:
            failed.append({"room": r["room"], "error": "recompute_failed"})
            continue
        snap = fabric_truth.placement_snapshot(mdl.map_transform(r["map_id"]))
        res = await fab.async_correct_room(
            fl, r["room"], geo, committed_by="reconcile",
            source_map_id=r["map_id"], source_transform=snap,
            source_image=fabric_truth.image_identity(m))
        if res.get("ok"):
            fixed.append(r["room"])
        else:
            failed.append({"room": r["room"], "error": str(res.get("error", "failed"))})
    if fixed:
        _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {
        "floor_id": fl, "fixed": fixed, "failed": failed,
        "eligible": [r["room"] for r in eligible],
    })


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_floor_finalize",
        "floor_id": id_text,
        "committed": bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_fabric_floor_finalize(hass: HomeAssistant, connection, msg) -> None:
    """Finalize (lock) or unlock a floor's fabric. Flips only the flag."""
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    if not fab:
        connection.send_error(msg["id"], "no_fabric", NOT_LOADED_MESSAGE)
        return
    res = await fab.async_set_floor_committed(
        msg.get("floor_id") or DEFAULT_FLOOR_ID, bool(msg.get("committed"))
    )
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_rf_barrier_set",
        "barrier": vol.All(dict, shallow),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_rf_barrier_set(hass: HomeAssistant, connection, msg) -> None:
    """Add or update an RF barrier in real-world metres, by id.

    A barrier without an id is new; the reply carries the stored entry with
    the id it was given, and that id is how it is addressed from then on.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    barrier = msg.get("barrier")
    if not isinstance(barrier, dict) or not barrier.get("name"):
        connection.send_error(msg["id"], "invalid", "A signal wall needs a name.")
        return
    barrier.setdefault("floor_id", DEFAULT_FLOOR_ID)
    stored = await mdl.async_set_rf_barrier_m(barrier)
    if stored is None:
        connection.send_error(msg["id"], "invalid", "A wall needs a name of at most 200 characters and 2 to 1,000 points")
        return
    _bump(hass, "wall_placed")
    connection.send_result(msg["id"], {"ok": True, "barrier": stored})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_rf_barrier_remove",
        "barrier_id": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_rf_barrier_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove an RF barrier by id."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    bid = (msg.get("barrier_id") or "").strip()
    if not bid:
        connection.send_error(msg["id"], "invalid", "Pick a signal wall first.")
        return
    await mdl.async_remove_rf_barrier_m(bid)
    _bump(hass, "wall_removed")
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_rf_barrier_rails_stamp",
        vol.Required("rails"): {str: vol.In(("glass", "none"))},
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_rf_barrier_rails_stamp(hass: HomeAssistant, connection, msg) -> None:
    """Open edges from before 2026-11-02 get the railing they showed as their
    own word (live_aboard.js stampEdgeRails, after a Save of the person's own).
    Only the `rail` key changes, on the record as stored, where it stands
    (FabricStore.async_stamp_barrier_rails).
    """
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    if not fab:
        connection.send_error(msg["id"], "no_fabric", NOT_LOADED_MESSAGE)
        return
    counts = await fab.async_stamp_barrier_rails(msg["rails"])
    for word, n in counts.items():
        if n:
            _bump(hass, f"rail_stamped:{word}", n)
    connection.send_result(msg["id"], {"ok": True, "stamped": counts})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_open_edges_apply",
        vol.Required("action"): vol.In(OPEN_EDGE_ACTIONS),
        vol.Optional("set_barriers", default=list): vol.All([vol.All(dict, shallow)], vol.Length(max=BARRIERS_MAX)),
        vol.Optional("remove_barrier_ids", default=list): [str],
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_open_edges_apply(hass: HomeAssistant, connection, msg) -> None:
    """The Open edges tool's one write (Mapping → Edit → Signal walls): the open
    edges, what is left of a wall one replaces and the walls it removes, in one
    save, all or nothing, so a dropped connection can't leave half a wall. Each
    use counts once, as open_edge:<action>, never as walls placed.
    """
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    if not fab:
        connection.send_error(msg["id"], "no_fabric", NOT_LOADED_MESSAGE)
        return
    norm = [fab._norm_barrier(dict(b)) if b.get("name") else None for b in msg["set_barriers"]]
    if any(b is None for b in norm):
        connection.send_error(msg["id"], "invalid", "Each wall needs a name of at most 200 characters and 2 to 1,000 points")
        return
    await fab.async_spatial_update(set_barriers=norm, remove_barrier_ids=msg["remove_barrier_ids"], op="open_edges")
    _bump(hass, f"open_edge:{msg['action']}")
    connection.send_result(msg["id"], {"ok": True, "barriers": norm})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_map_transform_set",
        "map_id": id_text,
        "transform": vol.All(dict, shallow),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_fabric_map_transform_set(hass: HomeAssistant, connection, msg) -> None:
    """Set the affine transform for a map (frac ↔ metres).

    Admin-gated with its three siblings. It rewrites where a map sits in the
    house, which every position, every room and the world frame itself are
    read through — the same write `fabric_map_reanchor` has always required an
    admin for. Without the decorator any authenticated HA user could move any
    map.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    map_id = (msg.get("map_id") or "").strip()
    transform = msg.get("transform")
    if not map_id or not isinstance(transform, dict):
        connection.send_error(msg["id"], "invalid", "Pick a floor plan and its placement.")
        return
    _stored = await async_write_measured_transform(hass, map_id, transform)
    connection.send_result(msg["id"], {
        "ok": True, "map_id": map_id,
        "scale_x_m": _stored.get("scale_x_m"),
        "scale_y_m": _stored.get("scale_y_m"),
        "refs": len(_stored.get("reference_measurements", [])),
    })


# The sources a measurement the rooms helper saved carries (plan_ai_write.scale_save):
# one guided measurement now; a printed dimension, confirmed or corrected, later.
HELPER_SCALE_SOURCES: tuple[str, ...] = ("guided", "plan_dimension", "plan_dimension_corrected")


async def async_write_measured_transform(hass: HomeAssistant, map_id: str, transform: dict) -> dict:
    """THE Measure tool's write, shared: Mapping → Edit → Measure's Save
    (ws_fabric_map_transform_set) and the rooms helper's one guided
    measurement (plan_ai_write.scale_save) both come through here, so "what
    sets a plan's scale" has one answer. The map's record through
    ModelStore.async_set_map_transform, the house's metre scale seeded if it
    has none (write-once), the plan's calibration pins re-derived from their
    metres. Returns the record as stored.

    A hand measurement of a plan whose stored measurement the helper made is
    counted, by how far it moved the scale (plan_build_scale_remeasured): the
    field's check on the helper's accuracy."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    try:                                       # only counted: whatever the stored record holds, it never stops or alters the save
        _old = mdl.map_transform(map_id) or {}
        _by_helper = any(isinstance(r, dict) and r.get("source") in HELPER_SCALE_SOURCES for r in _old.get("reference_measurements") or [])
        _was_sx = _old.get("scale_x_m")
    except Exception:  # noqa: BLE001
        _quiet_error("ws_fabric:measured_transform_old")
        _by_helper, _was_sx = False, None
    # A payload that does not STATE a floor has not moved the map to 'main'.
    # `_put_map_transform` carries `floor_id` with the placement coordinates
    # for exactly that reason — this is the σ rule on the field that decides
    # which storey a map's rooms are drawn on, and this handler is the one
    # writer that takes a client dict whole. The default below is only for a
    # record that has never had a floor, which is a map's first measurement.
    if "floor_id" not in transform and not mdl.map_transform(map_id):
        transform["floor_id"] = DEFAULT_FLOOR_ID
    await mdl.async_set_map_transform(map_id, transform)
    # An install's FIRST measurement is what gives the house a metre
    # scale, and this is the writer every measurement comes through. The
    # migration seeds a store that already had measured maps; without
    # this an install that measures its first map after upgrading would
    # wait for the next restart to be able to draw anything. Write-once,
    # so a re-measure re-places THIS MAP and does not rescale the house.
    try:
        _ms_seed = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
        await mdl.async_ensure_world_gauge(
            (_ms_seed.data.get("maps") or []) if _ms_seed else [])
    except Exception:  # a gauge that could not be seeded is refusal, not failure
        _LOGGER.exception("Could not seed the world gauge after a transform write")
    # Remap calibration points using the new transform
    try:
        _cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if _cal:
            await _cal.async_remap_from_metres(map_id)
    except Exception:
        _quiet_error("ws_fabric:measured_transform_calibration")
        pass
    _stored = (mdl.data.get("map_transforms") or {}).get(map_id, {})
    # The plan has a scale, by whichever door it came (Measure, the helper, the upload's own screen): the upload's
    # "Set this plan's scale now" no longer waits on it, so a scale taken away later never brings that screen back.
    _ms_nudge = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if _ms_nudge is not None and _stored.get("scale_x_m"):
        await _ms_nudge.async_end_scale_nudge(map_id)
    try:
        _new_refs = [r for r in _stored.get("reference_measurements") or [] if isinstance(r, dict)]
        if _by_helper and _new_refs and not any(r.get("source") in HELPER_SCALE_SOURCES for r in _new_refs):
            from .plan_ai import _scale_band  # noqa: PLC0415
            _was, _now = float(_was_sx or 0), float(_stored.get("scale_x_m") or 0)
            if _was > 0 and _now > 0:
                _bump(hass, f"plan_build_scale_remeasured:{_scale_band(abs(_now / _was - 1) * 100)}")
    except Exception:  # noqa: BLE001 — a count, never a failed save
        _quiet_error("ws_fabric:measured_transform_refs")
        pass
    return _stored


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/fabric_map_reanchor",
        "map_id": id_text,
        vol.Optional("origin_x_m"): metres,
        vol.Optional("origin_y_m"): metres,
        vol.Optional("rotation_rad"): _ANGLE,
        vol.Optional("scale_x_m"): metres,
        vol.Optional("scale_y_m"): metres,
        vol.Optional("shear_rad"): _ANGLE,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_fabric_map_reanchor(hass: HomeAssistant, connection, msg) -> None:
    """Explicitly redefine a map's placement. All six fields.

    THE ALIGN EDITOR'S COMMIT. Dragging a plan over another one is a
    placement now, not a separate "stack" the metre record could not see, so
    the whole placement comes through here — scales and lean included — and
    through the one guard that can refuse it. Metres are the truth: the map's
    fracs re-derive through the new placement. Refuses (writing nothing) when
    it would strand the calibration pins off the map, and says so, which is
    why it is a Save button and not a mouseup.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    if not ms:
        connection.send_error(msg["id"], "no_maps", NOT_LOADED_MESSAGE)
        return
    map_id = (msg.get("map_id") or "").strip()
    m = ms.get_map(map_id)
    if not m:
        connection.send_error(msg["id"], "not_found", "Map not found")
        return
    _cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    _was = copy.deepcopy(mdl.map_transform(map_id))
    res = await mdl.async_reanchor_map(
        map_id, m, _cal,
        origin_x_m=msg.get("origin_x_m"),
        origin_y_m=msg.get("origin_y_m"),
        rotation_rad=msg.get("rotation_rad"),
        scale_x_m=msg.get("scale_x_m"),
        scale_y_m=msg.get("scale_y_m"),
        shear_rad=msg.get("shear_rad"),
    )
    if not res.get("ok"):
        _err = res.get("error", "reanchor_failed")
        _detail = "Re-anchor refused"
        if _err == "points_out_of_range":
            _detail = (
                f"Re-anchor refused: {res.get('out_of_range', 0)}/{res.get('owned', 0)} "
                "calibration pins would land off the map under this pose; nothing was changed"
            )
        elif _err == "not_measured":
            _detail = "Map has no measured transform to re-anchor"
        elif _err == "invalid_pose":
            _detail = ("Placement must be finite numbers describing a map with "
                       "some area — a zero scale or a 90° lean places nothing")
        connection.send_error(msg["id"], _err, _detail)
        return
    # A room scan's plan placed by hand here (Mapping's Align editor, the iPhone app's line-up page) is the owner's
    # line-up: kept on its plan where it moved (scan_history.async_mark_lined_up), so its place may stand on it and its
    # record reads it so; put back where it stood before (the app's Undo), it is his line-up no more.
    from .scan_history import async_mark_lined_up  # noqa: PLC0415
    lined = await async_mark_lined_up(hass, map_id, _was)
    if res.get("map_items_rederived") or lined:
        await ms.store.async_save(ms.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/fabric_health"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_fabric_health(hass: HomeAssistant, connection, msg) -> None:
    """Run diagnostic checks on the positioning fabric (Phase 1-3)."""
    checks: list[dict[str, Any]] = []
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")

    # ── Phase 1: Fabric sync ────────────────────────────────────────────────
    if mdl:
        scanners = mdl.data.get("scanners", {})
        sync_mode = mdl.sync_mode()
        ha_sync_count = sum(1 for s in scanners.values() if isinstance(s, dict) and s.get("source_type") == "ha_sync")
        manual_count = sum(1 for s in scanners.values() if isinstance(s, dict) and s.get("source_type") == "manual")
        adj = mdl.adjacency()
        adj_room_count = len(adj)
        adj_edge_count = sum(len(v) for v in adj.values()) // 2

        checks.append({
            "group": "fabric_sync", "name": "Sync Mode",
            "ok": True, "value": sync_mode,
            "detail": f"Mode: {sync_mode}",
        })
        checks.append({
            "group": "fabric_sync", "name": "Scanners in Fabric",
            "ok": len(scanners) > 0, "value": len(scanners),
            "detail": f"{len(scanners)} total ({ha_sync_count} ha_sync, {manual_count} manual)",
        })
        # List scanner→room mappings
        scanner_list = []
        for src, info in sorted(scanners.items()):
            if isinstance(info, dict):
                scanner_list.append({
                    "source": src, "room": info.get("room", "?"),
                    "floor_id": info.get("floor_id", "?"),
                    "source_type": info.get("source_type", "?"),
                })
        # Adjacency: pass if we have adjacency data OR centroid-based adjacency is active
        _has_centroids = bool(mdl.room_centroids_m()) or bool(mdl.room_geometry_m())
        checks.append({
            "group": "fabric_sync", "name": "Adjacency",
            "ok": adj_room_count > 0 or _has_centroids or len(scanners) <= 1,
            "value": f"{adj_room_count} rooms, {adj_edge_count} edges" + (" (centroids active)" if _has_centroids and adj_room_count == 0 else ""),
            "detail": f"{adj_room_count} rooms with neighbors, {adj_edge_count} bidirectional edges" +
                      (". Centroid-based adjacency prior active from room geometry." if _has_centroids and adj_room_count == 0 else ""),
        })
    else:
        checks.append({
            "group": "fabric_sync", "name": "ModelStore",
            "ok": False, "value": "not loaded",
            "detail": "ModelStore is not initialized — fabric is offline",
        })
        scanner_list = []

    # ── Phase 2: Spatial model ───────────────────────────────────────────────
    if mdl:
        positions = mdl.scanner_positions_m()
        geometry = mdl.room_geometry_m()
        barriers = mdl.rf_barriers_m()
        transforms = mdl.data.get("map_transforms", {})

        checks.append({
            "group": "spatial", "name": "Scanner Positions (metres)",
            "ok": len(positions) > 0, "value": len(positions),
            "detail": f"{len(positions)} scanners have real-world metre positions",
        })
        checks.append({
            "group": "spatial", "name": "Room Geometry (metres)",
            "ok": len(geometry) > 0, "value": len(geometry),
            "detail": f"{len(geometry)} rooms have real-world geometry (poly/circle)",
        })
        checks.append({
            "group": "spatial", "name": "RF Barriers (metres)",
            "ok": True, "value": len(barriers),
            "detail": f"{len(barriers)} barriers in real-world metre space",
        })
        # Build transform detail with scale and measurement info
        _tx_details = []
        for _mid, _tx in transforms.items():
            sx = _tx.get("scale_x_m", 0)
            sy = _tx.get("scale_y_m", 0)
            _refs = _tx.get("reference_measurements") or []
            _ref_str = f", {len(_refs)} ref measurement(s)" if _refs else ""
            _map_name = ""
            if ms:
                _m = ms.get_map(_mid)
                if _m:
                    _map_name = _m.get("name", _mid)
            _tx_details.append(f"{_map_name or _mid}: {sx:.1f}m × {sy:.1f}m{_ref_str}")
        checks.append({
            "group": "spatial", "name": "Map Transforms",
            "ok": len(transforms) > 0 or (ms and not ms.list_maps()),
            "value": len(transforms),
            "detail": "; ".join(_tx_details) if _tx_details else "No transforms",
        })
        # Reference measurements check
        _total_refs = sum(len(t.get("reference_measurements") or []) for t in transforms.values() if isinstance(t, dict))
        _has_refs = _total_refs > 0
        checks.append({
            "group": "spatial", "name": "Scale Calibration",
            "ok": _has_refs,
            "value": f"{_total_refs} measurement(s)" if _has_refs else "not calibrated",
            "detail": f"{_total_refs} reference distance measurement(s) from the Measure tool" if _has_refs else "Use the Measure tool in Mapping \u2192 Edit to set real-world scale from known distances",
        })

        # Check if coordinator is using metre model
        use_metres = getattr(pc, "_use_metres", False) if pc else False
        checks.append({
            "group": "spatial", "name": "Coordinator Mode",
            "ok": True, "value": "metres" if use_metres else "map fractions",
            "detail": "Presence coordinator is using " + ("real-world metre model" if use_metres else "legacy map-fraction model"),
        })

        # Scanner positions detail list
        position_list = []
        for src, pos in sorted(positions.items()):
            if isinstance(pos, dict):
                position_list.append({
                    "source": src,
                    "x_m": pos.get("x_m"), "y_m": pos.get("y_m"), "z_m": pos.get("z_m"),
                    "floor_id": pos.get("floor_id", "?"),
                    "map_id": pos.get("map_id"),
                })

        # Room geometry detail list
        geometry_list = []
        centroids = mdl.room_centroids_m()
        for room, geo in sorted(geometry.items()):
            if isinstance(geo, dict):
                c = centroids.get(room)
                geometry_list.append({
                    "room": room, "type": geo.get("type", "?"),
                    "floor_id": geo.get("floor_id", "?"),
                    "origin": geo.get("committed_by") or geo.get("origin", "?"),
                    "centroid_m": [round(c[0], 2), round(c[1], 2)] if c else None,
                })

        # ── Fabric floor status + disconnected-cluster diagnostic ─────────
        # A floor whose room shapes form more than one spatially disconnected
        # group is the signature of the fabricated-transform corruption —
        # surface it proactively instead of waiting for positioning to lie.
        _fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        fabric_floors = _fab.floors_status() if _fab else {}
        _by_floor: dict[str, list] = {}
        for _room, _geo in geometry.items():
            if isinstance(_geo, dict):
                _bb = _geom_bbox_m(_geo)
                if _bb:
                    _by_floor.setdefault(str(_geo.get("floor_id", "?")), []).append(_bb)
        for _fl, _bbs in _by_floor.items():
            _clusters = _cluster_count(_bbs)
            _entry = fabric_floors.setdefault(_fl, {"committed": False, "committed_at": None, "rooms": len(_bbs)})
            _entry["clusters"] = _clusters
            _entry["bbox_w_m"] = round(max(b[2] for b in _bbs) - min(b[0] for b in _bbs), 1)
            _entry["bbox_h_m"] = round(max(b[3] for b in _bbs) - min(b[1] for b in _bbs), 1)
            checks.append({
                "group": "spatial", "name": f"Floor '{_fl}' coherence",
                "ok": _clusters <= 1,
                "value": f"{_clusters} cluster" + ("s" if _clusters != 1 else ""),
                "detail": (
                    f"{len(_bbs)} rooms form one connected floor plan"
                    if _clusters <= 1 else
                    f"{len(_bbs)} rooms fall into {_clusters} disconnected groups — "
                    "open Mapping → Layout and drag the stray group into place"
                ),
            })
    else:
        position_list = []
        geometry_list = []
        fabric_floors = {}

    # ── Phase 3: Calibration metres ──────────────────────────────────────────
    if cal:
        pts = cal.data.get("points", [])
        total_pts = len(pts)
        pts_with_m = sum(1 for p in pts if p.get("x_m") is not None)
        pts_without_m = total_pts - pts_with_m

        checks.append({
            "group": "calibration", "name": "Calibration Points",
            "ok": total_pts > 0, "value": total_pts,
            "detail": f"{total_pts} total calibration fingerprint points",
        })
        checks.append({
            "group": "calibration", "name": "Points with Metres",
            "ok": pts_without_m == 0 or total_pts == 0,
            "value": f"{pts_with_m}/{total_pts}",
            "detail": f"{pts_with_m} of {total_pts} points have x_m/y_m coordinates" +
                      (f" ({pts_without_m} with no real-world position — record them again where you are standing)" if pts_without_m > 0 else " — all anchored"),
        })

        # ModelStore wired?
        has_model_ref = cal._model is not None
        checks.append({
            "group": "calibration", "name": "ModelStore Wired",
            "ok": has_model_ref, "value": "yes" if has_model_ref else "no",
            "detail": "CalibrationStore " + ("has" if has_model_ref else "MISSING") + " reference to ModelStore for metre conversions",
        })

        # RF trained in metres? Only the Random Forest setting uses it: with
        # k-NN it is not trained at all, which is not a fault.
        rf_trained = cal.rf_trained
        rf_state = cal.rf_state
        rf_metres = getattr(cal._rf, "_use_metres", False) if rf_trained else False
        if rf_state == "not_used":
            rf_ok, rf_value = True, "not used"
            rf_detail = "Only the Learned model setting uses it; positioning matches calibration points (k-NN)"
        elif rf_trained:
            rf_ok, rf_value = True, "metres" if rf_metres else "fractions"
            rf_detail = "Random Forest trained in " + ("metre" if rf_metres else "fraction") + " space" + (
                "; training again with the new points" if rf_state == "training" else "")
        elif rf_state == "training":
            rf_ok, rf_value = True, "training"
            rf_detail = "Random Forest training; positioning matches calibration points until it is ready"
        else:
            rf_ok, rf_value, rf_detail = False, "not trained", "RF not trained (need ≥4 points)"
        checks.append({
            "group": "calibration", "name": "RF Model",
            "ok": rf_ok, "value": rf_value, "detail": rf_detail,
        })

        # LOO accuracy
        loo = await cal.async_loo_accuracy()      # the executor: P² comparisons
        if loo:
            err_str = f"{loo['mean_error_m']}m"
            checks.append({
                "group": "calibration", "name": "LOO Accuracy",
                "ok": True, "value": err_str,
                "detail": f"Mean error: {err_str}, median: "
                          f"{loo.get('median_error_m', '?')}m "
                          f"({loo['point_count']} points)",
            })
    else:
        checks.append({
            "group": "calibration", "name": "CalibrationStore",
            "ok": False, "value": "not loaded",
            "detail": "CalibrationStore is not initialized",
        })

    # ── Device Registry ───────────────────────────────────────────────────
    try:
        from .const import DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg:
            _dev_count = _dev_reg.device_count()
            _labeled = _dev_reg.all_labeled()
            _labeled_count = len(_labeled)
            checks.append({
                "group": "identity", "name": "Device Registry",
                "ok": True, "value": f"{_dev_count} devices",
                "detail": f"{_dev_count} persistent devices, {_labeled_count} labeled",
            })
            # Migration status
            obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
            _obj_count = len(obj_store.all()) if obj_store else 0
            _needs_migration = _dev_count == 0 and _obj_count > 0
            checks.append({
                "group": "identity", "name": "Identity Migration",
                "ok": not _needs_migration,
                "value": "needed" if _needs_migration else "complete",
                "detail": (f"{_obj_count} objects in legacy store need migration to Device Registry"
                           if _needs_migration else
                           f"Device Registry active ({_dev_count} devices, {_labeled_count} labeled)"),
            })
        else:
            checks.append({
                "group": "identity", "name": "Device Registry",
                "ok": False, "value": "not loaded",
                "detail": "DeviceRegistry is not initialized",
            })
    except Exception:
        _quiet_error("ws_fabric:health_device_registry")
        pass

    # ── Dependent store identity migration ──────────────────────────────────
    try:
        from .const import DATA_MOVEMENT, DATA_TRACEBACK, DATA_ALERTS, DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg and _dev_reg.device_count() > 0:
            # Movement store: check how many entries have padspan_id
            _mv = hass.data.get(DOMAIN, {}).get(DATA_MOVEMENT)
            if _mv:
                _mv_total = len(_mv.entries)
                _mv_with_pid = sum(1 for e in _mv.entries if e.get("padspan_id"))
                checks.append({
                    "group": "identity", "name": "Movement History",
                    "ok": _mv_total == 0 or _mv_with_pid > 0,
                    "value": f"{_mv_with_pid}/{_mv_total}",
                    "detail": f"{_mv_with_pid} of {_mv_total} movement entries have stable padspan_id",
                })

            # Traceback: check recent frames for padspan_id
            _tb = hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
            if _tb and _tb.frames:
                _recent = _tb.frames[-min(100, len(_tb.frames)):]
                _tb_objs = sum(len(f.get("o", [])) for f in _recent)
                _tb_with_pid = sum(1 for f in _recent for o in f.get("o", []) if o.get("pid"))
                checks.append({
                    "group": "identity", "name": "Traceback Frames",
                    "ok": _tb_objs == 0 or _tb_with_pid > 0,
                    "value": f"{_tb_with_pid}/{_tb_objs} (last 100 frames)",
                    "detail": f"{_tb_with_pid} of {_tb_objs} traceback objects have stable padspan_id",
                })

            # Alert configs: check for padspan_id
            _al = hass.data.get(DOMAIN, {}).get(DATA_ALERTS)
            if _al:
                _al_total = len(_al.data)
                _al_with_pid = sum(1 for v in _al.data.values() if isinstance(v, dict) and v.get("padspan_id"))
                checks.append({
                    "group": "identity", "name": "Follow Alerts",
                    "ok": _al_total == 0 or _al_with_pid > 0,
                    "value": f"{_al_with_pid}/{_al_total}",
                    "detail": f"{_al_with_pid} of {_al_total} alert configs have stable padspan_id",
                })
    except Exception:
        _quiet_error("ws_fabric:health_padspan_ids")
        pass

    # ── Label pipeline health ───────────────────────────────────────────────
    try:
        from .const import DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
        if _dev_reg:
            # Compare label counts: DeviceRegistry vs ObjectStore
            _reg_labeled = len(_dev_reg.all_labeled())
            _obj_labeled = 0
            _obj_only = 0  # labels in ObjectStore but NOT in DeviceRegistry
            if obj_store:
                _obj_all = obj_store.all()
                for _oaddr, _oval in _obj_all.items():
                    if isinstance(_oval, dict) and _oval.get("label"):
                        _obj_labeled += 1
                        _pid = _dev_reg.resolve(_oaddr)
                        if not _pid or not _dev_reg.get_label(_pid):
                            _obj_only += 1
            checks.append({
                "group": "identity", "name": "Label Pipeline",
                "ok": _obj_only == 0,
                "value": f"Registry: {_reg_labeled}, Legacy: {_obj_labeled}" + (f", {_obj_only} unmigrated" if _obj_only else ""),
                "detail": (f"{_obj_only} labels exist only in legacy ObjectStore — re-save them or restart to trigger migration"
                           if _obj_only else
                           f"All labels in DeviceRegistry ({_reg_labeled} devices). Legacy ObjectStore has {_obj_labeled} entries (fallback only)."),
            })
    except Exception:
        _quiet_error("ws_fabric:health_label_pipeline")
        pass

    # ── HA Entity identity ──────────────────────────────────────────────────
    try:
        from .const import DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        _pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        if _dev_reg and _pc and _pc.data:
            _ent_total = len(_pc.data)
            _ent_with_pid = sum(1 for v in _pc.data.values() if isinstance(v, dict) and v.get("padspan_id"))
            checks.append({
                "group": "identity", "name": "Entity Identity",
                "ok": _ent_total == 0 or _ent_with_pid > 0,
                "value": f"{_ent_with_pid}/{_ent_total}",
                "detail": f"{_ent_with_pid} of {_ent_total} tracked objects have padspan_id (used for HA device identity)",
            })
    except Exception:
        _quiet_error("ws_fabric:health_entity_identity")
        pass

    # ── Phase B: Multi-floor + Occupancy ────────────────────────────────────
    try:
        _ad = hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
        _pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        if _ad:
            # Floor transition learning. Recorded only while Adaptive learning is on and databases are not suspended
            # (presence_coordinator: the floor change obeys _adaptive_on): off, nothing is measured, so no figure is
            # shown as if it were.
            _ft = _ad.data.get("floor_transitions", {})
            _ft_total = sum(e.get("n", 0) for e in _ft.values() if isinstance(e, dict))
            _ft_pairs = len(_ft)
            _st_ft = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _ft_switch = bool(((getattr(_st_ft, "data", None) or {}).get("adaptive_learning_enabled", False)))
            _ft_suspended = bool(getattr(_pc, "suspended", False))
            _ft_on = _ft_switch and not _ft_suspended
            # Off: the one cause that applies, and only what helps with it (the switch already on is not asked for).
            _ft_why = {
                (False, False): "Floor changes are not recorded while Adaptive learning is off. Turn it on in Settings "
                                "to record them",
                (True, True): "Floor changes are not recorded while databases are suspended. They are recorded again "
                              "once the suspension ends",
                (False, True): "Floor changes are not recorded while Adaptive learning is off and databases are "
                               "suspended. Turn Adaptive learning on in Settings; they are recorded once the suspension "
                               "ends",
            }.get((_ft_switch, _ft_suspended), "")
            checks.append({
                "group": "multifloor", "name": "Floor Transition Learning",
                "ok": True, "value": f"{_ft_total} observations, {_ft_pairs} pairs" if _ft_on else
                ("Suspended" if _ft_suspended else "Off"),
                "detail": (f"{_ft_total} floor transitions recorded across {_ft_pairs} floor pairs" +
                           (f" ({', '.join(k + ':' + str(v.get('n',0)) for k,v in _ft.items() if isinstance(v,dict))})" if _ft_pairs else "")
                           if _ft_total else "No floor transitions recorded yet. They are recorded when devices change floors")
                          if _ft_on else _ft_why,
            })
            # Learned cross-floor attenuation
            _fp = _ad.data.get("floor_pairs", {})
            _fp_ready = sum(1 for v in _fp.values() if isinstance(v, dict) and v.get("n", 0) >= 10)
            _fp_total = len(_fp)
            checks.append({
                "group": "multifloor", "name": "Cross-Floor Attenuation",
                "ok": True, "value": f"{_fp_ready}/{_fp_total} pairs ready",
                "detail": f"{_fp_ready} floor pairs have enough data (>10 obs) for learned attenuation correction" +
                          (". " + ", ".join(f"{k}: {v.get('mean',0):.1f}dB ({v.get('n',0)} obs)" for k,v in _fp.items() if isinstance(v,dict) and v.get("n",0) >= 10) if _fp_ready else ""),
            })
        # Dwell tracking
        if _pc:
            _dwell_count = len(getattr(_pc, "_room_dwell_start", {}))
            _floor_count = len(getattr(_pc, "_device_floor", {}))
            checks.append({
                "group": "multifloor", "name": "Dwell Tracking",
                "ok": True, "value": f"{_dwell_count} devices tracked",
                "detail": f"{_dwell_count} devices with room dwell tracking, {_floor_count} with floor assignment",
            })
        # Occupancy
        try:
            _st_occ = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _occ_training = ((_st_occ.data if _st_occ else {}).get("occupancy_training") or []) if _st_occ else []
            _occ_mult = float((_st_occ.data if _st_occ else {}).get("occupancy_multiplier", 1.5)) if _st_occ else 1.5
            checks.append({
                "group": "occupancy", "name": "Occupancy Estimator",
                "ok": True, "value": f"multiplier {_occ_mult}x, {len(_occ_training)} training observations",
                "detail": f"BLE device multiplier: {_occ_mult}x" +
                          (f" (trained from {len(_occ_training)} observations)" if _occ_training else " (default — train with actual headcounts to improve accuracy)"),
            })
        except Exception:
            _quiet_error("ws_fabric:health_occupancy")
            pass
    except Exception:
        _quiet_error("ws_fabric:health_adaptive")
        pass

    # ── Phase 4: HA recorder health ────────────────────────────────────────
    # A recorder can go silently comatose — its own thread stays alive, its
    # queue drains, but rows stop landing in the database — with nothing
    # anywhere warning about it (confirmed live on a real install,
    # 2026-09-02 to 09-07: five days of missing history across three
    # unrelated integrations, discovered only by chance while looking at an
    # unrelated chart). No entity-agnostic "is the DB still being written
    # to" signal exists in HA's public API — recorder.recording/backlog only
    # report the in-memory queue's own health, not whether commits actually
    # land — so this cross-checks whichever entities changed most recently
    # SYSTEM-WIDE (never scoped to padspan's own entities: this is a general
    # HA recorder check, "so this is consistent" per the owner's own ask)
    # against their own persisted history. Sampling several avoids a false
    # "unhealthy" reading from picking the one candidate that happens to be
    # excluded from recording entirely (recorder: exclude in configuration.yaml,
    # or this integration's own settings.recorder excludes) rather than one
    # the recorder has actually stopped writing.
    try:
        from homeassistant.components.recorder import history as _rec_history  # noqa: PLC0415
        from homeassistant.helpers.recorder import get_instance as _rec_instance  # noqa: PLC0415
        from homeassistant.util import dt as _dt_util  # noqa: PLC0415

        _rec = _rec_instance(hass)
        _recent_states = sorted(
            (s for s in hass.states.async_all() if s.last_updated),
            key=lambda s: s.last_updated, reverse=True,
        )[:8]
        _lag_s: float | None = None
        _sample_eid: str | None = None
        for _st in _recent_states:
            _db = await _rec.async_add_executor_job(
                _rec_history.get_last_state_changes, hass, 1, _st.entity_id)
            _db_states = _db.get(_st.entity_id) or []
            if not _db_states:
                continue  # likely just excluded from recording — try the next candidate
            _lag_s = (_dt_util.utcnow() - _db_states[-1].last_updated).total_seconds()
            _sample_eid = _st.entity_id
            break
        if _sample_eid is None:
            checks.append({
                "group": "recorder", "name": "Recorder Writing History",
                "ok": False, "value": "unknown",
                "detail": "Every recently-changed entity sampled has no recorder "
                          "history at all — cannot tell whether the recorder is writing.",
            })
        else:
            # 15 minutes is generous over any real commit_interval (default 1s,
            # rarely configured past a few minutes) — margin against false alarms,
            # not a claim that a healthy recorder normally lags this much.
            _healthy = _lag_s is not None and _lag_s < 900
            checks.append({
                "group": "recorder", "name": "Recorder Writing History",
                "ok": _healthy,
                "value": f"{int(_lag_s)}s behind" if _lag_s is not None else "unknown",
                "detail": (
                    f"{_sample_eid}'s last DB-persisted change is {int(_lag_s)}s behind its live state"
                    if _healthy else
                    f"{_sample_eid} changed live, but its last recorder entry is {int(_lag_s)}s old — "
                    "the recorder may have stopped writing (a full HA core restart has fixed this before)"
                ),
            })
        checks.append({
            "group": "recorder", "name": "Recorder Thread",
            "ok": bool(getattr(_rec, "recording", True)) and not getattr(_rec, "migration_in_progress", False),
            "value": "running" if getattr(_rec, "recording", True) else "stopped",
            "detail": f"queue backlog: {getattr(_rec, 'backlog', '?')}" +
                      (" — schema migration in progress" if getattr(_rec, "migration_in_progress", False) else ""),
        })
    except Exception as _e:
        _quiet_error("ws_fabric:health_recorder")
        checks.append({
            "group": "recorder", "name": "Recorder Writing History",
            "ok": False, "value": "error",
            "detail": f"Could not check recorder health: {_e}",
        })

    # ── Summary ──────────────────────────────────────────────────────────────
    total = len(checks)
    passed = sum(1 for c in checks if c["ok"])
    failed = total - passed

    # ── Maps diagnostic info ───────────────────────────────────────────────
    maps_diag: list[dict[str, Any]] = []
    if ms:
        # Walls live in the fabric, per floor — not on a photograph.
        _mdl_h = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
        _bars_by_floor: dict[str, int] = {}
        for _b in (_mdl_h.rf_barriers_m() if _mdl_h else []):
            _fl = str(_b.get("floor_id") or "")
            _bars_by_floor[_fl] = _bars_by_floor.get(_fl, 0) + 1
        for m in ms.list_maps():
            img = m.get("image") or {}
            cal = m.get("calibration") or {}
            stk = m.get("stack") or {}
            maps_diag.append({
                "id": m.get("id", "?"),
                "name": m.get("name", "?"),
                "floor_id": m.get("floor_id", "?"),
                "width": img.get("width", 0),
                "height": img.get("height", 0),
                "px_per_meter": cal.get("px_per_meter"),
                "cal_mode": cal.get("mode", "none"),
                "z_level": stk.get("z_level", 0),
                "has_receivers": len(m.get("receivers") or []),
                "has_room_bounds": len(m.get("room_bounds") or {}),
                "has_rf_barriers": _bars_by_floor.get(str(m.get("floor_id") or ""), 0),
            })

    connection.send_result(msg["id"], {
        "summary": {"total": total, "passed": passed, "failed": failed, "healthy": failed == 0},
        "checks": checks,
        "scanners": scanner_list,
        "scanner_positions_m": position_list if mdl else [],
        "room_geometry_m": geometry_list if mdl else [],
        "fabric_floors": fabric_floors,
        "adjacency": mdl.adjacency() if mdl else {},
        "maps": maps_diag,
    })


@websocket_api.websocket_command({"type": "padspan_ha/fabric_resync"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_fabric_resync(hass: HomeAssistant, connection, msg) -> None:
    """Wipe all ha_sync scanner entries and rebuild clean from HA + snapshot.

    Fixes stale room/floor assignments. Preserves manual entries.
    Also prunes to actual BLE radios only.
    """
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    stats = await mdl.async_resync_clean()
    # Prune to radios only (using presence coordinator's last known radios)
    pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    pruned = 0
    if pc:
        try:
            from .websocket import _live_snapshot
            snap = await _live_snapshot(hass)
            _radios = (snap.get("ble") or {}).get("radios") or []
            _radio_srcs = {str(r.get("source")) for r in _radios if r.get("source")}
            if _radio_srcs:
                pruned = await mdl.async_prune_non_radio_scanners(_radio_srcs)
        except Exception:
            _quiet_error("ws_fabric:resync_prune")
            # Pruning is a cleanup pass on top of the clean rebuild
            # `async_resync_clean` already committed above — a snapshot that
            # is momentarily empty or a coordinator still warming up must not
            # fail the whole resync command over a step that is safe to skip
            # and simply leaves a few non-radio scanner entries for next time.
            pass
    # Force snapshot sync to pick up floor_ids
    try:
        snap = await _live_snapshot(hass)
        _radios = (snap.get("ble") or {}).get("radios") or []
        if _radios:
            await mdl.async_sync_from_snapshot(_radios)
    except Exception:
        _quiet_error("ws_fabric:resync_snapshot")
        # Same reasoning as the prune step above: this is a best-effort
        # freshness pass after the resync already succeeded, not a
        # precondition for it — an empty/unavailable snapshot here just means
        # floor_ids catch up on the next regular sync instead of immediately.
        pass
    final_count = len(mdl.data.get("scanners", {}))
    connection.send_result(msg["id"], {
        "ok": True,
        **stats,
        "pruned": pruned,
        "final_count": final_count,
    })


@websocket_api.websocket_command({"type": "padspan_ha/fabric_reset_spatial"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_fabric_reset_spatial(hass: HomeAssistant, connection, msg) -> None:
    """Reset the spatial model (Phase 2+3).

    Clears scanner positions, beacon positions (each beacon's height goes
    with it) and barriers, after an automatic backup of the fabric store
    (no backup, no reset). Placed lights and devices, and their heights, are
    kept, as the button's own warning says. The room
    fabric (FabricStore) is deliberately untouched — a built floor's room
    shapes are ground truth and no reset may wipe them. Calibration points
    keep their metres, and map_transforms (each map's placement and measured
    scale) are kept, for the same reason: they are the only record and
    nothing rebuilds them ("Migrate to Metres", which used to, is gone, and
    since the derived-placement conversion maps[].stack holds no placement).
    """
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    # Clear spatial data only.
    # Spatial ground truth lives in the fabric (pass 2); map_transforms
    # stay model-owned and are kept.  The legacy model copies are left
    # untouched — they are the rollback/import source, never live data.
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    if not fab:
        connection.send_error(msg["id"], "no_fabric", NOT_LOADED_MESSAGE)
        return
    scanners = list(fab.scanner_positions_m())
    beacons = list(fab.beacon_positions_m())
    barrier_ids = [str(b.get("id", "")) for b in fab.rf_barriers_m()]
    if not (scanners or beacons or barrier_ids):
        # Nothing to clear, so no backup: an empty snapshot would only take a
        # slot among the automatic backups from the one that holds the
        # positions a previous press cleared.
        connection.send_result(msg["id"], {
            "ok": True, "cleared": True, "removed": 0, "backup_id": None,
        })
        return
    backup_id = await _auto_backup(
        hass, "Before Reset Spatial Model", [FABRIC_STORE_KEY])
    if backup_id is None:
        connection.send_error(
            msg["id"], "backup_failed",
            "Could not take a backup first, so nothing was reset.")
        return
    removed = (await fab.async_spatial_update(
        remove_scanners=scanners,
        remove_beacons=beacons,
        remove_barrier_ids=barrier_ids,
        op="reset_spatial",
    ))["removed"]

    connection.send_result(msg["id"], {
        "ok": True, "cleared": True,
        "removed": removed, "backup_id": backup_id,
    })
