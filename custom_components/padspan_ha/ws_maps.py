# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for the floor-plan photographs (upload, update, replace, delete).

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from .ws_common import admin_if_enhanced_security, store_refusal, trim_if_enhanced_security, finite_float, id_text, note_text, shallow, PINS_MAX, ROOMS_MAX
from .const import (
    NOT_LOADED_MESSAGE,
    DOMAIN,
    DATA_SETTINGS,
    DATA_MAPS,
    DATA_FABRIC,
    DATA_MODEL,
    DEFAULT_FLOOR_ID,
    OUTSIDE_FLOOR_ID,
    DATA_CALIBRATION,
    DATA_HOUSE3D,
    DATA_TRACEBACK,
)
import base64
import math
import time as _time
from .calibration_store import PointsChangeRefused
from .map_image_view import signed_image_urls
from .plan_file_import import MAX_WALLS, TOO_BIG
from .presence_rules import is_outdoor_floor
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)


# Delay first prune until 15 min after module load (HA boot).  ESPHome scanners
# need time to reconnect after a reboot; premature pruning caused receivers
# to silently disappear (fixed v0.6.72).
_last_receiver_prune: float = _time.monotonic() + 900


@websocket_api.websocket_command({"type": "padspan_ha/maps_list"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_maps_list(hass: HomeAssistant, connection, msg) -> None:
    """Return all maps.  Auto-prune is deliberately disabled (see v0.6.72 fix)."""
    global _last_receiver_prune
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)

    maps = ms.list_maps() if ms else []
    # Diagnostic: log room_bounds counts per map for persistence debugging
    for _dm in maps:
        _rb = _dm.get("room_bounds") or {}
        if _rb:
            _LOGGER.debug("maps_list: map %s has %d room_bounds: %s", _dm.get("id","?")[:8], len(_rb), list(_rb.keys()))
    # Signed links beside the maps, never inside them (map_image_view.py).
    connection.send_result(msg["id"], {
        "maps": maps,
        "image_urls": _image_urls(hass, maps, connection),
    })


def _image_urls(hass: HomeAssistant, maps: list, connection) -> dict:
    """Signed image links; on a failure, none — the maps still load without them."""
    try:
        return signed_image_urls(hass, maps, connection.refresh_token_id)
    except Exception:  # noqa: BLE001 — pins and rooms must not go blank with the pictures
        _LOGGER.exception("Could not sign the floor plan image links")
        return {}


@websocket_api.websocket_command({"type": "padspan_ha/maps_image_urls"})
@websocket_api.async_response
async def ws_maps_image_urls(hass: HomeAssistant, connection, msg) -> None:
    """Fresh signed image links only — the panel's keep-alive for them.

    Separate from maps_list so the refresh never replaces the map objects a
    view may be in the middle of editing.
    """
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    maps = ms.list_maps() if ms else []
    connection.send_result(msg["id"], {"image_urls": _image_urls(hass, maps, connection)})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_upload",
        "name": str,
        "filename": str,
        "mime": str,
        "width": int,
        "height": int,
        "png_base64": str,
        vol.Optional("floor_id"): str,
        # Backup restore only: a map whose backup has no picture is created
        # without one rather than lost with its data (async_add_map).
        vol.Optional("allow_no_image", default=False): bool,
        # Mapping → Upload: "Set this plan's scale now" waits on the new plan (views/scale_nudge.js).
        vol.Optional("scale_nudge", default=False): bool,
        # Only when the person said so: their own sketch, not to scale (maps_store.PLAN_KINDS; "blank" is maps_blank_create's).
        vol.Optional("kind"): vol.In(["sketch"]),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_upload(hass: HomeAssistant, connection, msg) -> None:
    """Upload a new floor plan image and create a map entry.

    The PNG is sent as base64 in the WS message.  Only one Outside map is
    allowed (the Outside floor has special handling in the 3D stack view).
    """
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return
    floor_id = msg.get("floor_id") or DEFAULT_FLOOR_ID
    # Enforce single Outside map
    if floor_id == OUTSIDE_FLOOR_ID:
        existing = ms.list_maps()
        if any(m.get("floor_id") == OUTSIDE_FLOOR_ID for m in existing):
            connection.send_error(msg["id"], "duplicate_outside",
                                  "Only one Outside map is allowed. Delete the existing one first.")
            return
    try:
        info = await ms.async_add_map(
            msg.get("name") or "Untitled Map",
            msg.get("filename") or "map",
            msg.get("mime") or "image/*",
            msg.get("width") or 0,
            msg.get("height") or 0,
            msg.get("png_base64") or "",
            floor_id,
            allow_no_image=bool(msg.get("allow_no_image")),
            scale_nudge=bool(msg.get("scale_nudge")) and floor_id != OUTSIDE_FLOOR_ID,
            kind=msg.get("kind"),
        )
    except ValueError as exc:
        # Only the size limit is "too large"; an empty, non-PNG or garbled
        # payload is a bad image, and the panel should be able to say so.
        code = "upload_too_large" if "limit" in str(exc) else "invalid_image"
        connection.send_error(msg["id"], code, str(exc))
        return
    connection.send_result(msg["id"], {"map": info})


# "Set this plan's scale now" (views/scale_nudge.js), right after Mapping → Upload: a hand
# measurement, one length or two, saved exactly as Mapping → Edit → Measure saves one,
# through its writer (ws_fabric.async_write_measured_transform), on the plan's own floor.
# Never the rooms helper's: no backup, no ledger, no undo of its own; its lengths carry no
# helper source, so the helper never takes it for its own. The lengths are read and the
# scale worked out here (plan_ai_write.measures_preview / scale_from_measures, the same
# reading the helper's measuring screen shows); any scale the panel sends is not read.
_HAND_MEASURE = vol.Schema({vol.Optional("p1"): [vol.Coerce(float)], vol.Optional("p2"): [vol.Coerce(float)],
                            vol.Optional("text", default=""): vol.All(str, vol.Length(max=40))}, extra=vol.REMOVE_EXTRA)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_scale_measure",
        vol.Required("map_id"): str,
        vol.Optional("measures", default=list): vol.All([_HAND_MEASURE], vol.Length(max=2)),
        vol.Optional("save", default=False): bool,
        # "This picture isn't to scale" pressed on the screen (two lengths that disagree): each direction its own scale,
        # and with `save` the plan is a sketch from then on. A plan uploaded as a sketch needs no flag.
        vol.Optional("not_to_scale", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_scale_measure(hass: HomeAssistant, connection, msg) -> None:
    """What the lengths make of the plan (writes nothing), or with `save` the
    plan's scale from them. A save that can't go is an ok: false answer with
    its plain words; nothing was written."""
    from . import plan_ai_write as C  # noqa: PLC0415
    from .ws_fabric import async_write_measured_transform  # noqa: PLC0415
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    m = ms.get_map(msg["map_id"]) if ms else None
    if not m:
        connection.send_error(msg["id"], "not_found", "Map not found")
        return
    size = C._picture_size(m)  # noqa: SLF001
    measures = msg.get("measures") or []
    per_axis = m.get("kind") == "sketch" or bool(msg.get("not_to_scale"))
    if not msg.get("save"):
        connection.send_result(msg["id"], {"size": list(size) if size else None, **C.measures_preview(size, measures, C.feet_on(hass), per_axis)})
        return
    if size is None:
        connection.send_result(msg["id"], {"ok": False, "code": "no_picture_size", "message": C.SCALE_WORDS["no_picture_size"]})
        return
    try:
        # A FIRST scale only (a stale second tab must not re-scale a measured plan; Edit → Measure re-measures), as the
        # rooms helper's save stops it (plan_ai_write.scale_stops), and never the outdoors'.
        if is_outdoor_floor(m.get("floor_id")):
            raise C.Refused("outdoor", C.SCALE_WORDS["outdoor"])
        C.scale_stops(hass, msg["map_id"])
        got = C.scale_from_measures(size, measures, None, _time.strftime("%Y-%m-%d", _time.gmtime()), C.feet_on(hass), per_axis)
    except C.Refused as err:
        connection.send_result(msg["id"], {"ok": False, "code": err.code, "message": err.message})
        return
    if msg.get("not_to_scale") and got["per_axis"]:
        await ms.async_set_kind(msg["map_id"], "sketch")
    # Measure's own rule: the plan's floor as it is (a first measurement of a plan with none: the main floor).
    stored = await async_write_measured_transform(hass, msg["map_id"], {**got["transform"], "floor_id": m.get("floor_id") or DEFAULT_FLOOR_ID})
    connection.send_result(msg["id"], {"ok": True, "map_id": msg["map_id"], "scale_x_m": stored.get("scale_x_m"),
                                       "scale_y_m": stored.get("scale_y_m"), "lengths": len(measures), **({"per_axis": True} if got["per_axis"] else {})})


# No plan picture at all (views/rough_plan.js, 2026-11-16): a blank floor of the size the person types, to scale by
# construction, saved as any plan is and measured as Measure measures one (its whole width, the length typed).
BLANK_WORDS: dict[str, str] = {
    "size": "Type the floor's width and depth, each between 2 and 200 metres (or in feet): for example 12 m and 9 m.",
    "outdoor": "A blank floor is for a floor of the house, not the outdoors.",
}


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_blank_create",
        "floor_id": str,
        vol.Required("across"): vol.All(str, vol.Length(max=40)),
        vol.Required("down"): vol.All(str, vol.Length(max=40)),
        vol.Optional("name", default=""): vol.All(str, vol.Length(max=120)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_blank_create(hass: HomeAssistant, connection, msg) -> None:
    """{ok, map} or {ok: false, message}: nothing is written unless both lengths read."""
    from . import plan_ai_write as C  # noqa: PLC0415
    from . import plan_geom as G  # noqa: PLC0415
    from .maps_store import BLANK_MAX_M, BLANK_MIN_M  # noqa: PLC0415
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return
    floor_id = msg.get("floor_id") or DEFAULT_FLOOR_ID
    feet = C.feet_on(hass)
    across, down = G.parse_length(msg["across"], feet=feet), G.parse_length(msg["down"], feet=feet)
    if is_outdoor_floor(floor_id):
        connection.send_result(msg["id"], {"ok": False, "code": "outdoor", "message": BLANK_WORDS["outdoor"]})
        return
    if across is None or down is None or not (BLANK_MIN_M <= across <= BLANK_MAX_M and BLANK_MIN_M <= down <= BLANK_MAX_M):
        connection.send_result(msg["id"], {"ok": False, "code": "size", "message": BLANK_WORDS["size"]})
        return
    info = await async_add_blank_floor(hass, ms, msg["name"].strip() or "Blank floor", floor_id, across, down)
    connection.send_result(msg["id"], {"ok": True, "map": info})


async def async_add_blank_floor(hass: HomeAssistant, ms: Any, name: str, floor_id: str, across: float, down: float,
                                *, starter: dict | None = None) -> dict:
    """THE blank floor's write, shared: "Start from a blank floor" (above) and the starter house (starter_house.py).
    The picture (maps_store.blank_plan_png), the plan (kind "blank"; `starter`: the starter house's, a rough start),
    and its scale, measured as Measure measures one: its whole width, the length given. Returns the plan."""
    from .maps_store import blank_plan_png  # noqa: PLC0415
    from .ws_fabric import async_write_measured_transform  # noqa: PLC0415
    png, w, h = await hass.async_add_executor_job(blank_plan_png, across, down)
    info = await ms.async_add_map(name, "blank-floor.png", "image/png", w, h,
                                  base64.b64encode(png).decode("ascii"), floor_id, kind="blank", starter=starter)
    ref = {"p1": [0.0, 0.5], "p2": [1.0, 0.5], "distance_m": round(across, 4), "px_per_meter": round(w / across * 100) / 100,
           "angle_deg": 0, "date": _time.strftime("%Y-%m-%d", _time.gmtime()), "source": "blank"}
    await async_write_measured_transform(hass, info["id"], {"scale_x_m": round(across, 4), "scale_y_m": round(down, 4),
                                                           "reference_measurements": [ref], "floor_id": floor_id})
    return info


# "Start with a rough house from your Home Assistant rooms" (the owner's gap pick 1, 2026-11-23; starter_house.py):
# one box room per Home Assistant area, on a blank floor per floor that has no plan and no rooms yet. On a press only,
# for an administrator, free (no tier). `dry_run`: what it would make, nothing written. A second press makes nothing.
@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_starter_house",
        vol.Optional("dry_run", default=False): bool,
        vol.Optional("floor_id"): id_text,          # only this floor
        vol.Optional("no_floor_to"): id_text,       # where the areas with no floor in Home Assistant go
        vol.Optional("label", default="rough start"): vol.All(str, vol.Length(max=40)),   # in each plan's name
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_starter_house(hass: HomeAssistant, connection, msg) -> None:
    """{ok, floors, skipped, no_floor, choices} (and, made: maps, rooms); {ok: false, code: "nothing"} when there is
    nothing to make. The rooms' words are the panel's (codes only here)."""
    from . import starter_house as S  # noqa: PLC0415
    from .maps_store import BLANK_MAX_M  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    if not dom.get(DATA_MAPS) or not dom.get(DATA_MODEL) or not dom.get(DATA_FABRIC):
        connection.send_error(msg["id"], *store_refusal(hass, DATA_MAPS, DATA_MODEL, DATA_FABRIC))
        return
    f = S.facts(hass)
    got = S.plan(f["floors"], f["areas"], f["devices"], f["taken"], f["drawn"], only=msg.get("floor_id"),
                 no_floor_to=msg.get("no_floor_to"), max_m=BLANK_MAX_M)
    if not got["floors"]:
        connection.send_result(msg["id"], {"ok": False, "code": "nothing", **got})
        return
    if msg.get("dry_run"):
        connection.send_result(msg["id"], {"ok": True, "dry_run": True, **got})
        return
    made = await S.async_make(hass, got, (msg.get("label") or "").strip() or "rough start")
    from .telemetry import bump, rooms_band  # noqa: PLC0415
    if made["rooms"]:
        bump(hass, "starter_house:made")
        bump(hass, f"starter_house:rooms_{rooms_band(len(made['rooms']))}")
        if any(r in made["rooms"] for r in got["no_floor"]["rooms"]):
            bump(hass, "starter_house:no_floor")
    connection.send_result(msg["id"], {**got, **made, "ok": bool(made["rooms"]), **({} if made["rooms"] else {"code": "nothing"})})


@websocket_api.websocket_command({"type": "padspan_ha/maps_scale_nudge_end", vol.Required("map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_scale_nudge_end(hass: HomeAssistant, connection, msg) -> None:
    """"Later" on "Set this plan's scale now": it ends for this plan, for good."""
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    ended = await ms.async_end_scale_nudge(msg["map_id"]) if ms else False
    connection.send_result(msg["id"], {"ok": True, "ended": ended})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_update",
        "map_id": id_text,
        # Pins, each an object: a list holding anything else saved as no pins at all.
        vol.Optional("receivers"): vol.All([dict], shallow, vol.Length(max=PINS_MAX)),
        vol.Optional("calibration"): vol.All(dict, shallow),
        vol.Optional("notes"): note_text,
        vol.Optional("floor_id"): id_text,
        vol.Optional("room_bounds"): vol.All(dict, shallow, vol.Length(max=ROOMS_MAX)),
        vol.Optional("stack"): vol.All(dict, shallow),
        vol.Optional("beacons"): vol.All([dict], shallow, vol.Length(max=PINS_MAX)),
        vol.Optional("lights"): vol.All(list, shallow, vol.Length(max=PINS_MAX)),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_maps_update(hass: HomeAssistant, connection, msg) -> None:
    """Update map metadata: receivers, beacons, room_bounds, calibration, stack, notes.

    When beacons are saved, also triggers immediate calibration injection so
    the k-NN model incorporates them without waiting for the next walk-around.
    When beacons are removed, clears stale coordinator state to prevent
    ghost objects from lingering on the overview 3D map.

    ``lights`` (map pin placement for the Lights sidebar) is a PadSpan Pro
    feature — if no licence is active, the incoming value is dropped so the
    rest of the update still saves.
    """
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return
    map_id = msg.get("map_id")

    # Enforce single Outside map when changing floor_id
    new_floor_id = msg.get("floor_id")
    if new_floor_id == OUTSIDE_FLOOR_ID:
        existing = [m for m in ms.list_maps()
                    if m.get("floor_id") == OUTSIDE_FLOOR_ID and m.get("id") != map_id]
        if existing:
            connection.send_error(msg["id"], "duplicate_outside",
                                  "Only one Outside map is allowed.")
            return

    # A room scan moved to another floor: where it stands now, kept on it by the update below, so a walk waits for its
    # line-up there (scan_history.mark_floor_move).
    try:
        from . import scan_history as SH  # noqa: PLC0415
        SH.mark_floor_move(hass, map_id, new_floor_id)
    except Exception:  # noqa: BLE001 — the move stands; a walk on it then needs any line-up since its upload
        _quiet_error("ws_maps:update_scan_floor")

    # ── Capture old beacon keys BEFORE update (to detect removals) ────────
    _old_beacon_keys: set[str] = set()
    _beacons = msg.get("beacons")
    if _beacons is not None:
        try:
            _old_map = ms.get_map(map_id)
            if _old_map:
                for _bk in (_old_map.get("beacons") or []):
                    if _bk.get("key"):
                        _old_beacon_keys.add(_bk["key"])
        except Exception:
            _quiet_error("ws_maps:update_old_map")
            pass

    # Diagnostic: log incoming room_bounds for persistence debugging
    _incoming_rb = msg.get("room_bounds")
    if _incoming_rb is not None:
        _LOGGER.info("maps_update: map %s received %d room_bounds: %s", map_id[:8] if map_id else "?", len(_incoming_rb) if isinstance(_incoming_rb, dict) else -1, list(_incoming_rb.keys()) if isinstance(_incoming_rb, dict) else "not-dict")

    try:
        updated = await ms.async_update_map(
            map_id,
            receivers=msg.get("receivers"),
            beacons=_beacons,
            calibration=msg.get("calibration"),
            notes=msg.get("notes"),
            floor_id=msg.get("floor_id"),
            room_bounds=_incoming_rb,
            stack=msg.get("stack"),
        )
    except KeyError:
        connection.send_error(msg["id"], "not_found", "Map not found")
        return
    # Diagnostic: confirm what was actually saved
    _saved_rb = updated.get("room_bounds") or {}
    if _incoming_rb is not None:
        _LOGGER.info("maps_update: map %s saved %d room_bounds: %s", map_id[:8] if map_id else "?", len(_saved_rb), list(_saved_rb.keys()))

    # ── Clear coordinator state for removed beacons ───────────────────────
    # When beacons are removed from beacon tune, their stale coordinator
    # state (room lock, k-NN position, etc.) must be cleared so they don't
    # linger on the overview 3D map.
    if _beacons is not None and _old_beacon_keys:
        # What was stored, cleaned (maps_store.async_update_map), not the
        # message: a key of the wrong kind there is no key at all.
        _new_beacon_keys = {bk.get("key", "") for bk in (updated.get("beacons") or [])}
        _removed = _old_beacon_keys - _new_beacon_keys
        if _removed:
            try:
                _coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
                if _coord:
                    # Check if removed key still exists on another map
                    _all_map_keys: set[str] = set()
                    for _m in (ms.data.get("maps") or []):
                        for _bk in (_m.get("beacons") or []):
                            if _bk.get("key"):
                                _all_map_keys.add(_bk["key"])
                    for _rk in _removed:
                        if _rk not in _all_map_keys:
                            _coord.clear_object_state(_rk)
            except Exception:
                _quiet_error("ws_maps:update_beacons_removed")
                pass

    # ── Immediate calibration injection when beacons are saved ────────────
    if _beacons:
        try:
            _coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
            if _coord:
                _rb = updated.get("room_bounds") or {}
                _fid = updated.get("floor_id") or ""
                _injected = await _coord.inject_immediate_calibration(
                    _beacons, map_id, _fid, _rb
                )
                if _injected:
                    _LOGGER.debug(
                        "Immediate beacon calibration: %d points injected for map %s",
                        _injected, map_id,
                    )
        except Exception:
            _quiet_error("ws_maps:update_beacon_calibration")
            pass  # best-effort; don't fail the save

    # A map save does NOT write spatial fabric. Scanner/beacon/barrier metres
    # are ground truth; they change when a person places something, never
    # because the photo they were once traced on was saved again.

    # ── Phase 3: remap calibration points from metres when map changes ───
    # Skipped for stack-only saves (issue #56). The reason has changed and the
    # skip is now structural: a stack CANNOT carry a placement, so a save that
    # touches only the stack cannot have moved the map and re-deriving the
    # calibration fracs through an unchanged placement would be work with no
    # input. It used to be a judgement about which writes were "cosmetic",
    # which is what a second stored placement forced.
    _stack_only = (
        msg.get("stack") is not None
        and msg.get("receivers") is None and _beacons is None
        and msg.get("calibration") is None and _incoming_rb is None
        and msg.get("floor_id") is None
    )
    if not _stack_only:
        try:
            _cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            if _cal:
                await _cal.async_remap_from_metres(map_id)
        except Exception:
            _quiet_error("ws_maps:update_calibration")
            pass  # best-effort

    connection.send_result(msg["id"], {"map": updated})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_replace_image",
        "map_id": str,
        "width": vol.All(int, vol.Range(min=1)),
        "height": vol.All(int, vol.Range(min=1)),
        "png_base64": str,
        # {fx0, fy0, fx1, fy1} in 0-1 image fractions
        vol.Optional("crop"): {vol.Optional(k): finite_float for k in ("fx0", "fy0", "fx1", "fy1")},
        # {deg, sx, sy} baked rotate/scale (canvas op)
        vol.Optional("pixel_op"): {vol.Optional(k): finite_float for k in ("deg", "sx", "sy")},
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_replace_image(hass: HomeAssistant, connection, msg) -> None:
    """Replace the stored PNG for an existing map and renormalize coordinates."""
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return

    _map_id = msg.get("map_id") or ""
    _mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    # Phase 4: skip crop-based renorm when metre model is authoritative
    _has_model = bool(_mdl and _mdl.map_transform(_map_id))

    # Old pixel dims — needed to compose a baked rotate/scale into the
    # transform, and gone once async_replace_image mutates the map dict.
    _m_before = ms.get_map(_map_id)
    _old_px = None
    if _m_before:
        _oi = _m_before.get("image") or {}
        if int(_oi.get("width") or 0) > 0 and int(_oi.get("height") or 0) > 0:
            _old_px = (int(_oi["width"]), int(_oi["height"]))

    try:
        updated = await ms.async_replace_image(
            _map_id,
            msg.get("png_base64") or "",
            msg.get("width") or 0,
            msg.get("height") or 0,
            msg.get("crop"),
            skip_frac_renorm=_has_model,
            pixel_op=msg.get("pixel_op"),
        )
    except KeyError:
        connection.send_error(msg["id"], "not_found", "Map not found")
        return
    except ValueError as exc:
        # As an upload says it: only the size limit is "too large".
        connection.send_error(msg["id"], "upload_too_large" if "limit" in str(exc) else "invalid_image", str(exc))
        return

    # Phase 4: recompute transform + re-derive all map fracs from metres
    _scale_invalidated = False
    try:
        if _mdl and _map_id:
            _recomputed = await _mdl.async_recompute_transform_for_map(
                _map_id, updated, ms, crop=msg.get("crop"),
                pixel_op=msg.get("pixel_op"), old_px=_old_px,
            )
            # A measured map whose transform is gone after recompute was
            # invalidated (unrepresentable op) — tell the client so the user
            # hears "re-measure" instead of silently losing the scale.
            _scale_invalidated = _has_model and not _mdl.map_transform(_map_id)
            if _recomputed:
                _n = await _mdl.async_rederive_map_fracs(_map_id, updated)
                if _n:
                    await ms.store.async_save(ms.data)
            # Phase 3: remap calibration points (with updated transform)
            _cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            if _cal:
                await _cal.async_remap_from_metres(_map_id)
    except Exception:
        # The image is already replaced and the trace renormalized WITH it —
        # but the PLACEMENT was not rebased, so until a recompute succeeds
        # (or the owner re-measures) every fraction on this map converts to
        # metres through a record describing the pre-op picture. The trace
        # and the image at least agree with each other, which is what makes
        # the state repairable at all; a swallowed failure here is how a
        # whole class of stale-space damage stayed invisible (issue #62).
        _LOGGER.exception("maps_replace_image: transform recompute/rederive failed for %s — placement still describes the pre-op image until re-measured", _map_id)

    connection.send_result(msg["id"], {"map": updated, "scale_invalidated": _scale_invalidated})


# Deleting a map with calibration points on it, either way (the owner's decision, 2026-12-24): calibration's own backup
# first, else refused with nothing changed (a failed safety backup's words, as the line-up's).
_MAP_BACKUP_FAILED = "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."


async def _refused_for(connection, msg: dict, cal: Any, map_id: str, hass: Any = None) -> bool:
    """True when a map must not be deleted now for its calibration points, the refusal sent; False: it may. Calibration's
    backup (the store's own, async_backup_first) first when a point is on that map (none: nothing of calibration
    changes, so none is made); none could be made: refused. Calibration not loaded (starting up, or a file that could
    not be read): whether points are on the map can't be told, and a map deleted then leaves its points on a map that
    is gone, so refused as well (the review of 2026-12-24), as a robovac's Undo is. A refusal changes nothing at all."""
    code = "not_ready" if cal is None else await _backup_for(cal, map_id)
    if code:
        if hass is not None:
            from .telemetry import bump  # noqa: PLC0415 — the opt-in report's count (CAL_BACKUP_EVENTS), only while on
            bump(hass, "cal_backup:" + ("map_delete_not_loaded" if code == "not_ready" else "map_delete_refused"))
        connection.send_error(msg["id"], code, NOT_LOADED_MESSAGE if code == "not_ready" else _MAP_BACKUP_FAILED)
    return bool(code)


async def _backup_for(cal: Any, map_id: str) -> str | None:
    """_refused_for's backup: None once made, or when no point is on that map; "backup_failed": none could be made."""
    if not any(isinstance(p, dict) and p.get("map_id") == map_id for p in cal.data.get("points") or []):
        return None
    # What it brings back, said where a restore is chosen (the review of 2026-12-24): calibration, the map's points in
    # it. Not the map: the delete removes its picture file, and an automatic backup never holds pictures
    # (ws_backup._auto_backup), so a restore of this one puts the points back on no plan.
    try:
        await cal.async_backup_first("Before a map was deleted: calibration with that map's points. The map itself is "
                                     "not in this backup, so its points come back with no plan to show them on.")
    except PointsChangeRefused:
        return "backup_failed"
    return None


def _one_delete_at_a_time(handler):
    """A map's delete, either way, waits for one going to finish (the review of 2026-12-24: two deletes of one map at
    once both found its points and both took calibration's backup, so one press pushed out two older ones). The second
    then finds the map as the first left it: its points gone, so no backup (_refused_for), or the map gone."""
    async def one_at_a_time(hass: HomeAssistant, connection, msg) -> None:
        async with hass.data.setdefault(f"{DOMAIN}_maps_delete_lock", asyncio.Lock()):
            await handler(hass, connection, msg)
    one_at_a_time.__name__, one_at_a_time.__qualname__ = handler.__name__, handler.__qualname__
    one_at_a_time.__doc__ = handler.__doc__
    return one_at_a_time


@websocket_api.websocket_command({"type": "padspan_ha/maps_delete", "map_id": str})
@websocket_api.require_admin
@websocket_api.async_response
@_one_delete_at_a_time
async def ws_maps_delete(hass: HomeAssistant, connection, msg) -> None:
    """Delete a map and scrub every OTHER store's reference to it.

    Nothing cascades automatically when a map disappears — calibration
    points, traceback frames, and the settings' hidden_map_ids list all
    hold their own copy of map_id, so each is walked and cleaned up here
    explicitly before the map record itself is removed. The map's
    calibration points go first, after calibration's backup (_refused_for):
    no backup, or calibration not loaded, and nothing at all changes; their
    change failing stops the delete too, so a map is never gone with its
    points left behind. The other cleanups are best-effort (a failure there
    must never block the delete the user actually asked for).
    """
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return
    map_id = msg.get("map_id") or ""
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    if await _refused_for(connection, msg, cal, map_id, hass):
        return
    # Clean up calibration data for the deleted map. Not caught: if it fails the map stays, never deleted with its
    # points left behind (the backup just made holds them as they were).
    await cal.async_clear_map(map_id)
    try:
        from .ws_calibration import _note_points_seen  # noqa: PLC0415
        await _note_points_seen(hass, cal)
    except Exception:
        _quiet_error("ws_maps:delete_calibration")

    # Clean up traceback frames referencing this map
    try:
        _tb = hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
        if _tb and hasattr(_tb, "frames"):
            _before = len(_tb.frames)
            # Remove map_id references from traceback objects (don't delete frames,
            # just clear the map_id so they won't try to render on a dead map)
            for _fr in _tb.frames:
                for _obj in (_fr.get("objects") or []):
                    if _obj.get("m") == map_id:
                        _obj["m"] = ""
    except Exception:
        _quiet_error("ws_maps:delete_traceback")
        pass

    # Clean up hidden_map_ids in settings
    try:
        _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if _st and isinstance(_st.data, dict):
            _hidden = _st.data.get("hidden_map_ids")
            if isinstance(_hidden, list) and map_id in _hidden:
                _st.data["hidden_map_ids"] = [x for x in _hidden if x != map_id]
                await _st.async_save()
    except Exception:
        _quiet_error("ws_maps:delete_settings")
        pass

    await ms.async_delete_map(map_id)
    _note_map_deleted(hass, ms, migrated=False)
    connection.send_result(msg["id"], {"ok": True})


def _note_map_deleted(hass: HomeAssistant, ms: Any, migrated: bool) -> None:
    """A map deleted on purpose (0.38.177): counted, and the report's marker
    follows, so the next report does not read it as a map lost
    (telemetry health.maps_vanished)."""
    try:
        from .telemetry import bump  # noqa: PLC0415
        if migrated:
            bump(hass, "map_deleted_migrated")
        else:
            bump(hass, "map_deleted")
        _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if _st is not None and isinstance(_st.data, dict):
            _n = len((ms.data or {}).get("maps") or [])
            _st.data["maps_seen"] = _n                       # this run's report reads it at once
            hass.async_create_task(_st.async_set(maps_seen=_n))   # and a restart keeps it
    except Exception as err:  # noqa: BLE001
        _quiet_error("ws_maps:note_map_deleted")
        _LOGGER.debug("map delete not noted: %s", err)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_delete_migrate",
        "map_id": str,
        "target_map_id": str,
        vol.Optional("extend_canvas", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_one_delete_at_a_time
async def ws_maps_delete_migrate(hass: HomeAssistant, connection, msg) -> None:
    """Delete a map after migrating its data (receivers, beacons, room_bounds,
    calibration) to a target map on the same z-level.

    Coordinates are transformed from source map space → world → target map
    space using stack alignment.  If migrated data falls outside the target's
    [0,1] bounds the target canvas is extended automatically.
    """
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return

    src_id = str(msg.get("map_id") or "").strip()
    tgt_id = str(msg.get("target_map_id") or "").strip()
    src_map = ms.get_map(src_id)
    tgt_map = ms.get_map(tgt_id)
    if not src_map:
        connection.send_error(msg["id"], "not_found", "Source map not found")
        return
    if not tgt_map:
        connection.send_error(msg["id"], "not_found", "Target map not found")
        return
    # Its calibration points are taken to the target plan: calibration's backup before anything changes, else refused.
    if await _refused_for(connection, msg, hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION), src_id, hass):
        return

    _mdl_x = hass.data.get(DOMAIN, {}).get(DATA_MODEL)

    def _xform(px: float, py: float) -> tuple[float, float]:
        """Source map 0-1 → target map 0-1, THROUGH METRES.

        It went source → world → target, on two `stack` dicts and a pair of
        static helpers in the maps store that were a fourth copy of the
        renderer's affine. Metres are the shared frame now — a fraction of one
        picture is a place in the house, and a place in the house is a
        fraction of another picture — so this is the two conversions every
        other consumer already uses, with no world space in the middle.

        Refuses (returns the point unchanged, so the caller's clamp keeps it
        on the map) when either map has no placement: two pictures with no
        metres between them have no spatial relationship to preserve, and
        inventing one is how coordinates end up in the wrong room.
        """
        if not _mdl_x:
            return (px, py)
        _m_pt = _mdl_x.map_frac_to_metres(px, py, src_id)
        if not _m_pt:
            return (px, py)
        _f = _mdl_x.metres_to_map_frac(_m_pt[0], _m_pt[1], tgt_id)
        return _f if _f else (px, py)

    def _xform_bounds(bounds: dict) -> dict:
        """Transform a room_bounds entry from source → target space."""
        b = dict(bounds)
        if b.get("type") == "poly" and isinstance(b.get("points"), list):
            b["points"] = [list(_xform(p[0], p[1])) for p in b["points"] if len(p) >= 2]
        elif b.get("type") == "circle":
            # Every probe reads the SOURCE values, captured before anything
            # is written. The radius probe used to read b["cx"] after the
            # centre had already been overwritten with the TARGET value, so
            # it transformed (target_cx + r, target_cy) as if it were a
            # source point — a wrong radius whenever the two placements
            # differ at all, which is the whole reason a migration runs.
            scx = float(bounds.get("cx", 0.5))
            scy = float(bounds.get("cy", 0.5))
            r = float(bounds.get("r", 0.12))
            cx, cy = _xform(scx, scy)
            # Sample both axes: a single +x probe is wrong whenever the
            # composed transform is anisotropic (different x/y scale, or a
            # rotation between the two placements) — average the two
            # probes' distances as a low-risk equivalent-circle radius.
            rx, ry = _xform(scx + r, scy)
            rx2, ry2 = _xform(scx, scy + r)
            r1 = ((rx - cx) ** 2 + (ry - cy) ** 2) ** 0.5
            r2 = ((rx2 - cx) ** 2 + (ry2 - cy) ** 2) ** 0.5
            b["cx"] = cx
            b["cy"] = cy
            b["r"] = max(0.01, (r1 + r2) / 2.0)
        return b

    tgt_receivers = list(tgt_map.get("receivers") or [])
    tgt_beacons = list(tgt_map.get("beacons") or [])
    tgt_bounds = dict(tgt_map.get("room_bounds") or {})

    tgt_rx_sources = {r.get("source") for r in tgt_receivers if r.get("source")}
    tgt_bk_keys = {b.get("key") for b in tgt_beacons if b.get("key")}

    moved_receivers: list[str] = []
    moved_beacons: list[str] = []
    # What Revert migration removes: labels repeat ("Kitchen" on both maps),
    # keys don't, and the migration already told the two apart by key.
    moved_receiver_keys: list[str] = []
    moved_beacon_keys: list[str] = []
    moved_rooms: list[str] = []
    skipped_receivers: list[str] = []
    skipped_beacons: list[str] = []
    skipped_rooms: list[str] = []

    # Collect all migrated target-space coords to detect canvas extension need
    all_migrated_pts: list[tuple[float, float]] = []

    # --- Migrate receivers ---
    for rx in (src_map.get("receivers") or []):
        src_key = rx.get("source") or rx.get("id") or ""
        label = rx.get("label") or src_key
        if src_key and src_key in tgt_rx_sources:
            skipped_receivers.append(f"{label} (already on target)")
            continue
        new_rx = dict(rx)
        tx, ty = _xform(float(rx.get("x", 0.5)), float(rx.get("y", 0.5)))
        new_rx["x"] = tx
        new_rx["y"] = ty
        new_rx["_migrated"] = True
        all_migrated_pts.append((tx, ty))
        tgt_receivers.append(new_rx)
        moved_receivers.append(label)
        moved_receiver_keys.append(src_key)
        if src_key:
            tgt_rx_sources.add(src_key)

    # --- Migrate beacons ---
    for bk in (src_map.get("beacons") or []):
        bk_key = bk.get("key") or ""
        label = bk.get("label") or bk_key
        if bk_key and bk_key in tgt_bk_keys:
            skipped_beacons.append(f"{label} (already on target)")
            continue
        new_bk = dict(bk)
        tx, ty = _xform(float(bk.get("x", 0.5)), float(bk.get("y", 0.5)))
        new_bk["x"] = tx
        new_bk["y"] = ty
        new_bk["_migrated"] = True
        all_migrated_pts.append((tx, ty))
        tgt_beacons.append(new_bk)
        moved_beacons.append(label)
        moved_beacon_keys.append(bk_key)
        if bk_key:
            tgt_bk_keys.add(bk_key)

    # --- Migrate room_bounds ---
    for room_name, bounds in (src_map.get("room_bounds") or {}).items():
        if room_name in tgt_bounds:
            skipped_rooms.append(f"{room_name} (already drawn on target)")
            continue
        new_b = _xform_bounds(bounds)
        # Collect all points for canvas extension check
        if new_b.get("type") == "poly":
            for p in (new_b.get("points") or []):
                all_migrated_pts.append((p[0], p[1]))
        elif new_b.get("type") == "circle":
            cx, cy, r = new_b.get("cx", 0.5), new_b.get("cy", 0.5), new_b.get("r", 0.12)
            all_migrated_pts.extend([(cx - r, cy - r), (cx + r, cy + r)])
        tgt_bounds[room_name] = new_b
        moved_rooms.append(room_name)

    # --- Check if canvas extension is needed ---
    canvas_extended = False
    needs_extend = False
    _renorm_x = lambda px: px  # noqa: E731 — identity unless canvas is extended
    _renorm_y = lambda py: py  # noqa: E731
    if all_migrated_pts:
        min_x = min(p[0] for p in all_migrated_pts)
        max_x = max(p[0] for p in all_migrated_pts)
        min_y = min(p[1] for p in all_migrated_pts)
        max_y = max(p[1] for p in all_migrated_pts)

        margin = 0.03  # 3% padding
        pad_left = max(0.0, -min_x + margin)
        pad_right = max(0.0, max_x - 1.0 + margin)
        pad_top = max(0.0, -min_y + margin)
        pad_bottom = max(0.0, max_y - 1.0 + margin)

        needs_extend = pad_left > 0 or pad_right > 0 or pad_top > 0 or pad_bottom > 0

        if needs_extend and msg.get("extend_canvas"):
            try:
                await ms.async_extend_canvas(
                    tgt_id, pad_left, pad_right, pad_top, pad_bottom,
                    model_store=hass.data.get(DOMAIN, {}).get(DATA_MODEL))
                canvas_extended = True
                tgt_map = ms.get_map(tgt_id)
                old_w_ratio = 1.0 / (1.0 + pad_left + pad_right)
                old_h_ratio = 1.0 / (1.0 + pad_top + pad_bottom)
                ox_off = pad_left / (1.0 + pad_left + pad_right)
                oy_off = pad_top / (1.0 + pad_top + pad_bottom)

                _renorm_x = lambda px: ox_off + float(px) * old_w_ratio  # noqa: E731
                _renorm_y = lambda py: oy_off + float(py) * old_h_ratio  # noqa: E731

                for rx in tgt_receivers:
                    if rx.get("_migrated"):
                        rx["x"] = _renorm_x(rx["x"])
                        rx["y"] = _renorm_y(rx["y"])
                for bk in tgt_beacons:
                    if bk.get("_migrated"):
                        bk["x"] = _renorm_x(bk["x"])
                        bk["y"] = _renorm_y(bk["y"])
                for rm_name in moved_rooms:
                    b = tgt_bounds.get(rm_name)
                    if not b:
                        continue
                    if b.get("type") == "poly":
                        b["points"] = [[_renorm_x(p[0]), _renorm_y(p[1])] for p in b.get("points", [])]
                    elif b.get("type") == "circle":
                        b["cx"] = _renorm_x(b.get("cx", 0.5))
                        b["cy"] = _renorm_y(b.get("cy", 0.5))
                        b["r"] = float(b.get("r", 0.12)) * min(old_w_ratio, old_h_ratio)
            except Exception as _ext_err:
                _quiet_error("ws_maps:delete_migrate_canvas")
                _LOGGER.debug("Canvas extension failed: %s", _ext_err)
        elif needs_extend and not msg.get("extend_canvas"):
            # Data needs extending but user hasn't approved — report overflow
            # Items outside [0,1] will be clamped to the edge (not ideal but safe)
            pass

    # Clean up migration markers before save
    for rx in tgt_receivers:
        rx.pop("_migrated", None)
    for bk in tgt_beacons:
        bk.pop("_migrated", None)

    # --- Save merged data to target map ---
    await ms.async_update_map(
        tgt_id,
        receivers=tgt_receivers,
        calibration=(tgt_map or {}).get("calibration") or {},
        notes=(tgt_map or {}).get("notes") or "",
        floor_id=(tgt_map or {}).get("floor_id") or "",
        room_bounds=tgt_bounds,
        stack=(tgt_map or {}).get("stack") or {},
        beacons=tgt_beacons,
    )

    # --- Migrate calibration points (transform coords too) ---
    cal_moved = 0
    try:
        cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if cal:
            points = cal.data.get("points", [])
            changed = False
            for pt in points:
                if pt.get("map_id") == src_id:
                    # Transform calibration point coordinates.  Points store
                    # x_frac/y_frac — reading "x"/"y" always hit the 0.5
                    # default, so points were re-owned to the target with
                    # their untransformed source fracs.
                    px = float(pt.get("x_frac", 0.5))
                    py = float(pt.get("y_frac", 0.5))
                    tx, ty = _xform(px, py)
                    if canvas_extended:
                        tx = _renorm_x(tx)
                        ty = _renorm_y(ty)
                    pt["x_frac"] = round(tx, 4)
                    pt["y_frac"] = round(ty, 4)
                    pt["map_id"] = tgt_id
                    cal_moved += 1
                    changed = True
            if changed:
                cov = (cal.data.get("model") or {}).get("coverage_by_map")
                if isinstance(cov, dict):
                    cov.pop(src_id, None)
                    cov.pop(tgt_id, None)
                await cal.store.async_save(cal.data)
    except Exception:
        _quiet_error("ws_maps:delete_migrate_calibration")
        raise                         # the source map stays: never deleted with its points left behind

    # --- Delete the source map ---
    await ms.async_delete_map(src_id)
    _note_map_deleted(hass, ms, migrated=True)

    connection.send_result(msg["id"], {
        "ok": True,
        "canvas_extended": canvas_extended,
        "needs_extend": needs_extend and not canvas_extended,
        "migrated": {
            "receivers": moved_receivers,
            "beacons": moved_beacons,
            "receiver_keys": moved_receiver_keys,
            "beacon_keys": moved_beacon_keys,
            "rooms": moved_rooms,
            "calibration_points": cal_moved,
        },
        "skipped": {
            "receivers": skipped_receivers,
            "beacons": skipped_beacons,
            "rooms": skipped_rooms,
        },
    })


@websocket_api.websocket_command({"type": "padspan_ha/maps_revert_extend", "map_id": str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_revert_extend(hass: HomeAssistant, connection, msg) -> None:
    """Revert a canvas extension on a map (undo the image padding + coord shift)."""
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return
    result = await ms.async_revert_extend(
        msg.get("map_id") or "",
        model_store=hass.data.get(DOMAIN, {}).get(DATA_MODEL))
    if result:
        connection.send_result(msg["id"], {"ok": True})
    else:
        connection.send_result(msg["id"], {"ok": False, "reason": "no_extend_snapshot"})


# A room scan from a phone's LiDAR (Apple's RoomPlan: the USDZ every such app can share, or its JSON), 2026-11-16: read
# (roomplan_import), turned so its walls run along the axes, drawn as a plan picture to scale, and saved as any plan
# is, its scale exact: nothing to measure. Its rooms' outlines and names are kept on the plan's record (`scan`).
class _TooBig(Exception):
    """A scan larger than a floor of a house."""


# Home Assistant drops a websocket message over about 4 MiB (seen 2026-11-16: a 5 MB file never arrived), so a scan is
# at most 2.8 MB, about 3.75 MB as base64. Real scans seen: 0.13 to 1.45 MB.
SCAN_MAX_B64 = 3_800_000
SCAN_WORDS: dict[str, str] = {
    "too_large": "This file is too large to be a room scan (2.8 MB at most).",
    "outdoor": "A room scan is of a floor of the house, not the outdoors.",
    "empty": "No walls were found in this scan, so there is nothing to draw.",
    "too_big": TOO_BIG,              # plan_file_import's own, said where a layered DXF is refused before it is drawn
    "width": "Type the drawing's width as a length, for example 12.5 m.",
    "room": "That room isn't drawn on this floor. Pick another, or let PadSpan work it out.",
    "several_rooms": "This scan has several rooms, so it can't go into one. Pick the file again and PadSpan works out where it goes.",
    "rooms_apart": "Those rooms don't touch, so one scan can't cover them all. Pick rooms side by side, or let PadSpan work it out.",
    "which_room": "Which room is this? Pick it, or let PadSpan work it out.",
    "unit_ft": "This file looks like it is in feet, not metres.",
    "unit_in": "This file looks like it is in inches, not metres.",
    "unit_m_ft": "This file looks like it is in metres, not feet.",
    "unit_m_in": "This file looks like it is in metres, not inches.",
}
# A plan's name when none is given, by the kind of file it was drawn from (plan_file_import's "file").
SCAN_NAMES: dict[str, str] = {"easy_floorplan": "Easy Floorplan plan", "dxf": "DXF plan", "floorplanner": "Floorplanner plan",
                              "spatial_context": "Spatial Context plan"}
SCAN_MAX_M, SCAN_MAX_WALLS, SCAN_MAX_OBJECTS = 200.0, MAX_WALLS, 2000
SCAN_CORNER_M = 0.35          # a room outline's corner this near a wall end is that wall end
SCAN_PICK_MAX = 6             # rooms one scan is said to cover at most


@websocket_api.websocket_command({"type": "padspan_ha/maps_fit_suggest", vol.Required("map_id"): str, vol.Required("ref_map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_fit_suggest(hass: HomeAssistant, connection, msg) -> None:
    """Where this plan would sit over the Reference plan's floor, from the rooms traced on it (roomplan_import.
    fit_to_floor). Reads only: the Align editor shows it and the person saves it or not. {fit: {origin_x_m,
    origin_y_m, rotation_rad, score} | None}."""
    dom = hass.data.get(DOMAIN, {})
    ms, mdl = dom.get(DATA_MAPS), dom.get(DATA_MODEL)
    m, ref = (ms.get_map(msg["map_id"]), ms.get_map(msg["ref_map_id"])) if ms else (None, None)
    t = mdl.map_transform(msg["map_id"]) if (mdl is not None and m) else None
    fit = None
    try:
        from . import roomplan_import as RP  # noqa: PLC0415
        if m and ref and t and float(t.get("scale_x_m") or 0) > 0 and float(t.get("scale_y_m") or 0) > 0:
            floor = str(ref.get("floor_id") or DEFAULT_FLOOR_ID)
            sx, sy = float(t["scale_x_m"]), float(t["scale_y_m"])
            mine = {n: [[float(p[0]) * sx, float(p[1]) * sy] for p in (b.get("points") or [])] for n, b in (m.get("room_bounds") or {}).items()
                    if isinstance(b, dict) and b.get("type", "poly") == "poly"}
            on_it = set(m.get("room_bounds") or {})
            house = RP.floor_rooms_m(mdl.room_geometry_m() or {}, floor, skip=on_it)
            got = await hass.async_add_executor_job(RP.fit_to_floor, mine, house)
            if got:
                fit = {k: got[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad", "score")}
    except Exception:  # noqa: BLE001 — a suggestion that can't be worked out is no suggestion
        _quiet_error("ws_maps:fit_suggest")
        _LOGGER.debug("PadSpan: no fit suggested", exc_info=True)
    connection.send_result(msg["id"], {"fit": fit})


_STOREY_KEYS = ("id", "name", "n", "named", "elevation_m")   # a scan's storey as the panel asks for it (roomplan_import._storeys)


def _scan_words(hass: HomeAssistant, prefix: str, words: list[str]) -> None:
    """The usage report's words for a scan (telemetry's closed lists), each once a word as given. Never stops a scan."""
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in words:
            bump(hass, f"{prefix}:{w}")
    except Exception:  # noqa: BLE001 — the report never stops a scan being added
        _quiet_error("ws_maps:scan_words")


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/maps_scan_create",
        "floor_id": str,
        vol.Required("file_base64"): str,
        vol.Optional("name", default=""): vol.All(str, vol.Length(max=120)),
        # A plan file from another app (plan_file_import.py): the drawing's width, typed, for one with no unit, and
        # which of the file's floors to draw (an id from the `levels` a "pick_level" answer gave).
        vol.Optional("across", default=""): vol.All(str, vol.Length(max=40)),
        vol.Optional("level"): vol.All(str, vol.Length(max=120)),
        # "Which room is this?" (2026-12-20): the room the person says the scan is of, by its key in the model's
        # room_geometry_m, drawn on this floor; empty or left out: PadSpan works it out. Only for a scan of one room
        # (roomplan_import.one_room): a scan of several is refused with it (code several_rooms), nothing written.
        vol.Optional("room", default=""): vol.All(str, vol.Length(max=120)),
        # "This scan covers: ..." (2026-12-21, an open-plan living room and kitchen in one scan): the rooms the scan
        # covers together, side by side on this floor, in place of `room`; one alone is `room`. Rooms that don't touch
        # are refused (code rooms_apart), nothing written.
        vol.Optional("rooms"): vol.All([vol.All(str, vol.Length(max=120))], vol.Length(max=SCAN_PICK_MAX)),
        # The panel's scan step asks first (2026-12-20): with no room picked, a scan of one room whose own label names
        # a kind of room the floor has, or that fits two rooms about as well, is answered {ok: false, code:
        # "which_room", suggest, suggested[, near_tie: the two rooms]} and nothing is written; sent again with a room,
        # or without ask_room, it is drawn. A scan of several rooms is never asked.
        vol.Optional("ask_room", default=False): bool,
        # A unit slip (plan_file_import.unit_slip, a DXF only): with ask_unit, a file that looks drawn in feet or inches
        # read as metres (or the other way) is answered {ok: false, code: "unit_slip", unit_slip} and nothing is
        # written; unit_fix (that key) reads it so, on the person's press. Without ask_unit the result says unit_slip.
        vol.Optional("ask_unit", default=False): bool,
        vol.Optional("unit_fix"): vol.In(("ft", "in", "m_ft", "m_in")),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_maps_scan_create(hass: HomeAssistant, connection, msg) -> None:
    """{ok, map, rooms, heights_m, warnings, file, skipped, scale[, arkit]} or {ok: false, code, message[, levels]}: nothing
    is written unless the file reads. A room scan, or a plan file from another app (plan_file_import.parse_plan_file:
    Easy Floorplan, DXF, Floorplanner, Spatial Context's layouts), down the same path."""
    from . import plan_ai_write as C  # noqa: PLC0415
    from . import plan_file_import as PF  # noqa: PLC0415
    from . import plan_geom as G  # noqa: PLC0415
    from . import roomplan_import as RP  # noqa: PLC0415
    from .maps_store import scan_plan_png  # noqa: PLC0415
    from .ws_fabric import async_write_measured_transform  # noqa: PLC0415
    from .ws_house3d_import import scan_furniture, scan_guess_counts  # noqa: PLC0415
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    if not ms:
        connection.send_error(msg["id"], "no_maps_store", NOT_LOADED_MESSAGE)
        return
    floor_id = msg.get("floor_id") or DEFAULT_FLOOR_ID

    def no(code: str, message: str) -> None:
        connection.send_result(msg["id"], {"ok": False, "code": code, "message": message})

    if is_outdoor_floor(floor_id):
        return no("outdoor", SCAN_WORDS["outdoor"])
    if len(msg["file_base64"]) > SCAN_MAX_B64:
        return no("too_large", SCAN_WORDS["too_large"])
    across = None
    if str(msg.get("across") or "").strip():
        across = G.parse_length(msg["across"], feet=C.feet_on(hass))
        if across is None or not 0 < across <= SCAN_MAX_M:
            return no("need_size", SCAN_WORDS["width"])
    # The room or rooms the person says the scan covers (`pick`, a list; None: PadSpan works it out).
    pick = list(dict.fromkeys(n.strip() for n in [*(msg.get("rooms") or []), str(msg.get("room") or "")] if n.strip())) or None
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    house: dict[str, list] = {}
    on_floor = False                                         # any room on the floor, outlined or not (a circle, an empty one)
    try:
        here = RP.floor_rooms_m(mdl.room_geometry_m() if mdl is not None else {}, floor_id)
        on_floor, house = bool(here), {n: pts for n, pts in here.items() if len(pts) >= 3}
    except Exception:  # noqa: BLE001 — no rooms read: the scan is drawn and not placed
        _quiet_error("ws_maps:scan_create_rooms")
    if pick is not None and any(n not in house for n in pick):
        return no("unknown_room", SCAN_WORDS["room"])
    # Rooms picked together are side by side, or no scan covers them all; but rooms drawn on several plans of the floor (a
    # whole floor's scan) may be pages apart, and a hall between them left unpicked: those the scan's correction sorts. The
    # plans are those a correction may resize (scan_correct._correctable: drawn, with their picture, no robovac's).
    from .scan_correct import _correctable, _robovac_maps  # noqa: PLC0415
    robo = _robovac_maps(hass, ms)
    drawn = [m for m in ms.data.get("maps") or [] if isinstance(m, dict) and _correctable(hass, ms, m, robo)
             and str(m.get("floor_id") or DEFAULT_FLOOR_ID) == floor_id]
    on_plans = {next((m.get("id") for m in drawn if n in (m.get("room_bounds") or {})), None) for n in pick or []} - {None}
    if pick is not None and len(pick) > 1 and len(on_plans) < 2 and not RP.rooms_touch([house[n] for n in pick]):
        return no("rooms_apart", SCAN_WORDS["rooms_apart"])
    h3 = getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}
    doors = [[o["a_m"], o["b_m"]] for o in (h3.get("openings") or {}).values()
             if isinstance(o, dict) and str(o.get("floor_id") or DEFAULT_FLOOR_ID) == floor_id and o.get("a_m") and o.get("b_m")] if house else []
    names: dict[str, str] = {}
    try:  # an Easy Floorplan room linked to a Home Assistant area is named as that area
        from homeassistant.helpers import area_registry as ar  # noqa: PLC0415
        names = {a.id: a.name for a in ar.async_get(hass).async_list_areas()}
    except Exception:  # noqa: BLE001 — no names: the file's own are used
        _quiet_error("ws_maps:import_area_names")
        names = {}

    said: dict = {}
    # A scan of several storeys whose file was drawn on another floor before (scan_history.storey_links): its storey for
    # this floor is drawn unasked.
    try:
        from . import scan_history as SH  # noqa: PLC0415
        await SH.async_get_store(hass)
        # One voice a capture: what either file of a capture says of a storey is said for both (scan_history.voices_of).
        links = SH.storey_links(hass, SH.voices_of(await SH.places_now(hass)))
    except Exception:  # noqa: BLE001 — no links: the storey is asked
        _quiet_error("ws_maps:scan_create_links")
        links = {}

    def read() -> tuple[dict, dict | None, dict | None, list]:
        raw = base64.b64decode(msg["file_base64"])
        said["raw"] = raw
        said["linked"] = links.get(SH.sha_of(raw)) or {} if links else {}
        parsed = PF.parse_plan_file(raw, across_m=across, level=msg.get("level"), floor_id=floor_id, area_names=names,
                                    storey_links=said["linked"] or None)
        if parsed.get("level") and len(parsed.get("levels") or []) > 1:
            # The file's other storeys' walls, kept with its record (scan_history: where they say the floors above and
            # below stand, floor_stack.py).
            said["others"] = []
            for lv in parsed["levels"]:
                if lv.get("id") != parsed["level"]:
                    try:
                        said["others"].append({**lv, "walls": [[w["a_m"], w["b_m"]] for w in RP.parse_roomplan(raw, lv["id"]).get("walls") or []]})
                    except RP.RoomPlanParseError:
                        continue
        # The scan's one room is its room only where it holds the walls the scan saw (PF.holds_its_walls, the rule an
        # outline read from walls already meets): a closed shape a file drew (a DXF naming no layers: every closed shape a
        # room, a bed among them) is measured here, where the walls are known, once (review 2026-12-22 B5). One that
        # doesn't is no outline (why "stray"): said on the card, and lined up by hand.
        one = [r for r in parsed.get("rooms") or [] if len(r.get("points_m") or []) >= 3]
        if len(one) == 1 and not PF.holds_its_walls(one[0]["points_m"], [(w["a_m"], w["b_m"]) for w in parsed.get("walls") or []]):
            parsed = {**parsed, "rooms": [], "outline": {"closed": False, "why": "stray"}}
        if msg.get("unit_fix") in PF.UNIT_FIXES:
            parsed = PF.rescale(parsed, PF.UNIT_FIXES[msg["unit_fix"]])
        else:
            said["unit_slip"] = PF.unit_slip(parsed, house)
        frame = RP.plan_frame(parsed) if parsed.get("walls") else None
        if frame and (not (0 < frame["across_m"] <= SCAN_MAX_M and 0 < frame["down_m"] <= SCAN_MAX_M) or len(frame["walls"]) > SCAN_MAX_WALLS):
            raise _TooBig()
        if not frame:
            return parsed, None, None, []
        frame["objects"] = frame["objects"][:SCAN_MAX_OBJECTS]
        said["one_room"] = RP.one_room(frame)
        fit = None
        if house and (pick is None or len(pick) > 1 or said["one_room"]):
            try:
                fit = RP.autoplace(frame, house, doors or None, room=pick[0] if pick and len(pick) == 1 else pick, said=said)
            except Exception:  # noqa: BLE001 — not placed, never not drawn
                _quiet_error("ws_maps:scan_create_place")
        return parsed, frame, fit, scan_furniture(frame)    # its furniture here too: a DXF's is guessed, piece by piece

    try:
        parsed, frame, fit, furniture = await hass.async_add_executor_job(read)
    except PF.PlanFileError as err:
        if err.code == "pick_level" and any(str(lv.get("id") or "").startswith("story_") for lv in err.levels):
            _scan_words(hass, "scan_storey", ["asked"])          # a scan of several storeys: which one is this floor?
        connection.send_result(msg["id"], {"ok": False, "code": err.code, "message": str(err),
                                           **({"why": err.why} if err.why else {}),
                                           **({"levels": [{k: lv[k] for k in (_STOREY_KEYS if str(lv.get("id") or "").startswith("story_") else ("id", "name"))
                                                           if k in lv} for lv in err.levels][:40]} if err.levels else {})})
        return
    except RP.RoomPlanParseError as err:
        return no(err.code, str(err))
    except _TooBig:
        slip = said.get("unit_slip")
        connection.send_result(msg["id"], {"ok": False, "code": "too_large", "message": SCAN_WORDS["too_big"], **({"unit_slip": slip} if slip else {})})
        return
    except Exception:  # noqa: BLE001 — a file from anywhere: whatever it does, the answer is that it couldn't be read
        _quiet_error("ws_maps:scan_create_read")
        _LOGGER.debug("PadSpan: a scan file could not be read", exc_info=True)
        return no("unreadable", "This file could not be read.")
    if not frame:
        return no("empty", SCAN_WORDS["empty"])
    # "Which room is this?" asked rather than guessed, for a scan of one room: the floor's rooms the scan's own label
    # points to (roomplan_import.suggest_rooms) where the placement doesn't already agree with them, or two rooms that
    # fit about as well (near_tie). Nothing is written until the person answers. A scan of several rooms is never
    # asked, and a room picked for it is refused.
    slip = said.get("unit_slip")
    if msg.get("ask_unit") and slip:                        # the unit first: a room's size means nothing in the wrong one
        connection.send_result(msg["id"], {"ok": False, "code": "unit_slip", "message": SCAN_WORDS["unit_" + slip], "unit_slip": slip})
        return
    one = said["one_room"]
    if pick is not None and len(pick) == 1 and not one:
        return no("several_rooms", SCAN_WORDS["several_rooms"])
    suggest, suggested = RP.suggest_rooms([r.get("name") for r in frame["rooms"]], list(house)) if one else ([], None)
    tie = said.get("near_tie") or None                      # the rooms that tie; a tie with none named is not asked
    agrees = bool(fit) and bool({fit.get("room"), *(fit.get("rooms") or [])} & set(suggest))
    if msg.get("ask_room") and pick is None and one and (tie or (suggest and not agrees)):
        connection.send_result(msg["id"], {"ok": False, "code": "which_room", "message": SCAN_WORDS["which_room"],
                                           "suggest": suggest, "suggested": suggested, **({"near_tie": tie} if tie else {})})
        return
    pic = await hass.async_add_executor_job(scan_plan_png, frame)
    if not pic:
        return no("empty", SCAN_WORDS["empty"])
    png, w, h = pic
    info = await ms.async_add_map(msg["name"].strip() or SCAN_NAMES.get(parsed["file"], "Room scan"), "room-scan.png", "image/png", w, h,
                                  base64.b64encode(png).decode("ascii"), floor_id, kind="scan")
    across, down = frame["across_m"], frame["down_m"]
    # The walls are what the phone measured; a scan's floor outline can run a little outside them (a sample's ran
    # 0.18 m out on every side). So the wall ends are kept as the corners a drawn room lands on, and each corner of a
    # room's outline within SCAN_CORNER_M of a wall end is put on it.
    ends = list({(e[0], e[1]) for w_ in frame["walls"] for e in w_})[:400]
    frac = lambda p: [round(p[0] / across, 4), round(p[1] / down, 4)]  # noqa: E731

    def _on_wall(p):
        e = min(ends, key=lambda q: math.dist(q, p), default=None)
        return e if e is not None and math.dist(e, p) <= SCAN_CORNER_M else p

    # How a scan's room was read from its walls (plan_file_import._outline: closed, across how many open passages; or
    # why not), else only whether it has one: on every new scan, so its correction can say what is wrong with a scan that
    # has none (one added before has no such field).
    outline = parsed["outline"] if isinstance(parsed.get("outline"), dict) else {"closed": bool(frame["rooms"])}
    info["scan"] = {"rooms": [{"name": r.get("name"), "points": [frac(_on_wall(p)) for p in r["points_m"]]} for r in frame["rooms"]][:60],
                    "corners": [frac(e) for e in ends],
                    "heights_m": (parsed.get("heights_m") or [])[:40],
                    "furniture": furniture,
                    # Which kind of file it came from, and what of it was left out (said on the plan, rough_plan.js).
                    "source": parsed["file"], "skipped": (parsed.get("skipped") or [])[:20],
                    # The room the person picked for it (the request's `room`): its key in the model's room_geometry_m
                    # ("SpareBedroom", "The office"), drawn on this plan's floor; None when they left "Let PadSpan work it
                    # out". On every new scan map, None included: a scan's correction reads it (feat/lidar-correct).
                    # It names a room of the model, which may be in no plan's room_bounds (drawn on another plan of the
                    # floor, or on none): whoever reads it looks it up in room_geometry_m.
                    # Several rooms (2026-12-21) a list of their keys; one room its key alone, as before, so an
                    # earlier PadSpan reads it too (scan_correct._pick_names reads both).
                    "room_pick": pick[0] if pick and len(pick) == 1 else pick, "outline": outline,
                    # Its one room checked against its walls here (PF.holds_its_walls, above): a scan without this was
                    # added before, and is checked the first time its correction uses it (scan_correct._check_old_scans).
                    "room_checked": True,
                    # Each passage its outline was closed across (plan_file_import._outline): a doorway with no door, or
                    # glass the phone saw through, for the owner to confirm; kept for the rooms' links to come. `pocket`:
                    # the mouth of a pocket kept inside the outline (an alcove, or a hall seen through a doorway), to confirm.
                    "passages": [{"a": frac(o["a_m"]), "b": frac(o["b_m"]), "width_m": round(math.dist(o["a_m"], o["b_m"]), 2), "confirm": bool(o.get("confirm")),
                                  **({"pocket": True} if o.get("pocket") else {})}
                                 for o in frame["openings"] if o.get("passage")][:40]}
    # The storey drawn, for a scan of several (roomplan_import._storeys); and, for each of the scan's rooms that names one
    # kind of room (its RoomPlan section label), the floor's rooms that name says (roomplan_import.suggest_rooms): the
    # plan's room drawing offers that outline for them (views/rough_plan.js scanRoomNamed).
    lv = next((x for x in parsed.get("levels") or [] if x.get("id") == parsed.get("level")), None) if parsed.get("level") else None
    if lv:
        info["scan"]["level"] = {k: lv.get(k) for k in ("id", "name", "n", "named", "elevation_m")}
    try:
        meta = mdl.room_meta() if mdl is not None else {}
        floor_names = list(dict.fromkeys([*house, *(n for n, v in (meta or {}).items() if isinstance(v, dict) and str(v.get("floor_id") or DEFAULT_FLOOR_ID) == floor_id)]))
        for r in info["scan"]["rooms"]:
            if r.get("name") and " / " not in r["name"]:
                got = RP.suggest_rooms([r["name"]], floor_names)[0][:3]
                if got:
                    r["suggest"] = got
    except Exception:  # noqa: BLE001 — names are a suggestion; the scan is drawn without them
        _quiet_error("ws_maps:scan_create_labels")
    try:  # The stairs it shows (scan_stairs.py): on its record only, offered on its row.
        from . import scan_stairs as STAIRS  # noqa: PLC0415
        info["scan"].update(await hass.async_add_executor_job(STAIRS.scan_record, parsed, frame))
        STAIRS.count_import(hass, info["scan"])
    except Exception:  # noqa: BLE001 — a scan is drawn whatever its stairs
        _quiet_error("ws_maps:scan_create_stairs")
    await ms.store.async_save(ms.data)
    ref = {"p1": [0.0, 0.5], "p2": [1.0, 0.5], "distance_m": round(across, 4), "px_per_meter": round(w / across * 100) / 100,
           "angle_deg": 0, "date": _time.strftime("%Y-%m-%d", _time.gmtime()), "source": "scan"}
    await async_write_measured_transform(hass, info["id"], {"scale_x_m": round(across, 4), "scale_y_m": round(down, 4),
                                                           "reference_measurements": [ref], "floor_id": floor_id})
    # Autoplace (roomplan_import.autoplace): on a floor that already has rooms, the scan is put where its outline
    # fits them, by the Align editor's own writer. Only the new plan is placed; nothing that exists is moved. Where it
    # fits nowhere, or as well in two places, it stays where every new plan starts and the answer says so. With a room
    # picked (`pick`), it goes into that room alone, whatever the sizes (roomplan_import._place_picked).
    # The answer's `placed` (read by the scan's correction, feat/lidar-correct): fit; room, the room_geometry_m key it
    # was placed in, picked or found, None when not placed; picked, True when that room is the person's pick; with a
    # pick, fit_score and size_ratio_x / size_ratio_y (the room's drawn size over the scan's, along the room's edges,
    # as placed), and turn_unsure where a quarter turn either way fits about as well (a near-square room or scan); near_tie
    # when two places fit about as well. Answered on a floor with any rooms, outlined or not.
    placed: dict | None = None
    try:
        if on_floor:
            placed = {"fit": False, "room": None, "picked": False, **({"near_tie": True} if "near_tie" in said else {})}
            if fit:
                res = await mdl.async_reanchor_map(info["id"], info, hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION),
                                                   origin_x_m=fit["origin_x_m"], origin_y_m=fit["origin_y_m"], rotation_rad=fit["rotation_rad"])
                if res.get("ok"):
                    if res.get("map_items_rederived"):
                        await ms.store.async_save(ms.data)
                    placed = {"fit": True, "room": fit.get("room"), **({"rooms": fit["rooms"]} if fit.get("rooms") else {}),
                              "picked": bool(fit.get("picked")),
                              **{k: fit[k] for k in ("score", "fits_both_ways", "size_scan_m", "fit_score", "size_ratio_x", "size_ratio_y", "turn_unsure") if k in fit},
                              **({"size_room_m": fit["size_room_m"]} if fit.get("size_room_m") else {})}
    except Exception:  # noqa: BLE001 — the plan is saved either way: it is only not placed
        _quiet_error("ws_maps:scan_create_model")
        _LOGGER.debug("PadSpan: a scan could not be placed among the floor's rooms", exc_info=True)
    # Kept on the record as scan.placed, the answer's very keys (None on a floor with no rooms), so the scan's
    # correction (feat/lidar-correct) reads later what the upload said: the room, the pick, the size gap, turn_unsure.
    try:
        rec = ms.get_map(info["id"]) or info
        rec.setdefault("scan", info["scan"])["placed"] = dict(placed) if placed is not None else None
        info["scan"]["placed"] = rec["scan"]["placed"]
        await ms.store.async_save(ms.data)
    except Exception:  # noqa: BLE001 — the answer still says it; only the record misses it
        _quiet_error("ws_maps:scan_create_placed_kept")
    try:  # The lofts its heights show (scan_lofts.py), with where the upload left it: on its record only, nothing in the house.
        from . import scan_lofts as LOFTS  # noqa: PLC0415
        lofts = await hass.async_add_executor_job(LOFTS.scan_record, parsed, frame)
        if lofts:
            rec = ms.get_map(info["id"]) or info
            rec.setdefault("scan", info["scan"]).update(lofts, lofts_pose=LOFTS.pose(mdl.map_transform(info["id"]) if mdl is not None else None))
            await ms.store.async_save(ms.data)
        LOFTS.count_import(hass, parsed, lofts)
    except Exception:  # noqa: BLE001 — a scan is drawn whatever the finder makes of it
        _quiet_error("ws_maps:scan_create_lofts")
    if info["scan"].get("stairs"):        # where the upload left a scan with stairs: lined up is moved since, or sure (scan_stairs)
        try:
            from .scan_lofts import pose  # noqa: PLC0415
            (ms.get_map(info["id"]) or info).setdefault("scan", info["scan"])["stairs_pose"] = pose(mdl.map_transform(info["id"]) if mdl is not None else None)
            await ms.store.async_save(ms.data)
        except Exception:  # noqa: BLE001 — without it the stairs wait for a line-up
            _quiet_error("ws_maps:scan_create_stairs_pose")
    # Its record (scan_history.py, decision D): kept for every scan, and whether it is a new scan of a room or floor
    # scanned before (then its row offers the comparison). Nothing in the house changes.
    history: dict = {}
    try:
        from . import scan_history as SH  # noqa: PLC0415
        covers = pick or (placed or {}).get("rooms") or ([placed["room"]] if (placed or {}).get("room") else [])
        history = await SH.async_record_import(hass, raw=said["raw"], parsed=parsed, frame=frame, info=info,
                                               placed=placed, pick=covers, floor_id=floor_id, others=said.get("others"))
    except Exception:  # noqa: BLE001 — the scan is drawn either way; only its record misses it
        _quiet_error("ws_maps:scan_create_history")
    storeys: list = []
    try:
        storeys = SH.other_storeys(hass, parsed, floor_id) if lv else []
    except Exception:  # noqa: BLE001 — the other storeys unsaid: the scan is drawn either way
        _quiet_error("ws_maps:scan_create_storeys")
    # The usage report (telemetry.SCAN_STOREY_EVENTS): a storey of a scan of several drawn (asked, or known from the same
    # file drawn before), its other storeys matched to floors, curved walls drawn as arcs or chords, a room's label
    # naming the floor's rooms. Counts only.
    # Drawn, and how its storey was chosen: picked, or linked from the same file drawn before (a file with one storey
    # to draw has it drawn as the only one: neither).
    how = "picked" if msg.get("level") else "linked" if lv and (said.get("linked") or {}).get(lv.get("id")) == floor_id else None
    _scan_words(hass, "scan_storey", [*(["drawn", *([how] if how else [])] if lv else []),
                                      *(["others_matched"] if any(o.get("floor_id") for o in storeys) else []),
                                      *(["curve_arc"] * int((parsed.get("curves") or {}).get("arc") or 0)),
                                      *(["curve_chord"] * int((parsed.get("curves") or {}).get("chord") or 0)),
                                      *(["labels_named"] if any(r.get("suggest") for r in info["scan"]["rooms"]) else [])])
    # The usage report (telemetry.SCAN_GUESS_EVENTS): a scan that brought furniture guessed as boxes, and each box by the
    # kind guessed. Counts only.
    guessed = scan_guess_counts(furniture)
    if guessed:
        try:
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, "scan_guess:scan")
            for kind, n in guessed.items():
                bump(hass, f"scan_guess:{kind}", n)
        except Exception:  # noqa: BLE001 — the report never stops a scan being added
            _quiet_error("ws_maps:scan_guess")
    # The usage report (telemetry.SCAN_OUTLINE_EVENTS): a scan's room read from its walls closed across open passages
    # (once a scan, and the passages), or left open and why; several rooms picked for one scan, or found together.
    try:
        from .telemetry import bump  # noqa: PLC0415
        if outline.get("closed") and outline.get("gaps"):
            bump(hass, "scan_outline:closed_across")
            bump(hass, "scan_outline:gaps", int(outline["gaps"]))
        elif outline.get("why"):
            bump(hass, f"scan_outline:open_{outline['why']}")
        if pick and len(pick) > 1:
            bump(hass, "scan_outline:picked_several")
        if placed and placed.get("rooms"):
            bump(hass, "scan_outline:placed_several")
        # A whole floor's scan: the rooms it covers (picked, or found together) traced on two plans of the floor or more.
        covers = pick if pick and len(pick) > 1 else (placed or {}).get("rooms") or []
        if len({next((m.get("id") for m in drawn if n in (m.get("room_bounds") or {})), None) for n in covers} - {None}) >= 2:
            bump(hass, "scan_outline:whole_floor")
    except Exception:  # noqa: BLE001 — the report never stops a scan being added
        _quiet_error("ws_maps:scan_outline")
    connection.send_result(msg["id"], {"ok": True, "map": info, "rooms": len(frame["rooms"]), "walls": len(frame["walls"]),
                                       **({"placed": placed} if placed is not None else {}),
                                       "heights_m": info["scan"]["heights_m"], "warnings": parsed.get("warnings") or [],
                                       "file": parsed["file"], "named": any(r.get("name") for r in frame["rooms"]),
                                       **({"suggest": suggest, "suggested": suggested} if suggest else {}),
                                       **({"unit_slip": slip} if slip else {}),
                                       **({"storeys": {"level": info["scan"].get("level"), "others": storeys}} if lv else {}),
                                       **({"rescan_of": history["rescan_of"]} if history.get("rescan_of") else {}),
                                       # A RoomPlan scan's own world in the house (scan_history.arkit): how the iPhone
                                       # app lays the AR session's poses on the house, and whether the upload placed it
                                       # ("upload") or not (False: a walk needs it lined up first, lidar_walk.py).
                                       **({"arkit": {**history["arkit"], "map_id": info["id"], "floor_id": floor_id,
                                                     "placed": "upload" if (placed or {}).get("fit") else False}}
                                          if history.get("arkit") else {}),
                                       "skipped": info["scan"]["skipped"], "scale": parsed.get("scale") or "file"})
    # After the reply: a later scan's place built on the scans before it (scan_history: off the event loop, kept for its
    # card), and the lofts its place's scans show together laid on its record.
    if history.get("rescan_of"):
        from . import scan_history as SH  # noqa: PLC0415
        await SH.async_after_upload(hass, info, frame)


def scan_passages_m(places: list) -> list[dict]:
    """The phone scans' passages (the doorways a scan's outline was closed across) in metres on their floor, one per
    passage of each place (scan_history.places_now: the passages its scans saw together, fused, where the place stands
    now), so two files of one capture, or two captures of one room, give one link, never two: read for the rooms'
    connections (room_connections.py), never stored here. Each its place's own ref ("<place>:<uid>": the passage's own
    name in its place, never its place in the list), so the link's id comes from the place (room_graph.merge keeps an
    owner's edit of a link whose id changed with it, by its rooms and place)."""
    out = []
    for p in places or ():
        for q in p.get("passages") or ():
            a, b = q.get("a"), q.get("b")
            if a and b and str(q.get("id") or "").startswith("scan:"):
                out.append({"floor_id": str(p.get("floor_id") or ""), "a_m": [float(a[0]), float(a[1])], "b_m": [float(b[0]), float(b[1])],
                            "ref": str(q["id"])[len("scan:"):], "confirm": q.get("confirm") is True})
    return out
