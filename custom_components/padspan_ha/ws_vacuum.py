# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for the robot-vacuum import (vacuum_import.py).

preview  parses a map into a candidate and keeps it; nothing is written.
         With a floor that already has rooms, also where the map fits it
         (RL: vacuum_import.fit_robot_map), to be confirmed.
commit   writes the kept candidate through the existing writers — a NEW map,
         its placement, and rooms as external_import (merge-only: a room that
         already exists anywhere is skipped, never overwritten). The link it
         records is OFF. keep_rooms (RL): the map placed where the preview
         showed it fits a floor that has rooms, no room added, and the robot
         linked (again) through that fit.
link     turns the live position and the calibration walker on or off.
pending  the walker's review pile: list, accept (the one road into
         calibration_store.async_add_point), reject.
robot    the robovac card (2026-11-24): the robot's state and battery read
         from its own Valetudo, Start / Pause / Dock, its address and login;
         without an address, a robot picked in Home Assistant (robot_ha.py).
run      room location runs (vacuum_run.py): start, stop, undo one run, and adding the stops
         an earlier version held for "is the tag still on the robot?" (none are held any more).
findings where the runs' points say a receiver really is (vacuum_findings.py), and, while the
         Beacon improvement program is on, "What the robot found" (vacuum_findings.found:
         placement, operation, mapping, calibration, doors), each shown until Ignored or answered; found_act
         Ignores one, answers a door question, Applies a receiver's place, or Undoes that (walls and a receiver's
         place only, backed up first; never calibration, never by itself).
robot_wifi_readings  the robot's Wi-Fi at each run spot, and while it cleans
         when the owner turned that on (vacuum_moving.py), for other
         integrations (its shape: vacuum_run.py's docstring).

All admin-gated: they parse untrusted files, reach a robot on the network, or
write the house's maps and calibration. Registration stays in
websocket.py.
"""

from __future__ import annotations

import base64
import json
import logging
import math
import time
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DATA_CALIBRATION, DATA_FABRIC, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN
from . import robot_fleet as rf
from . import robot_presets as rp
from . import vacuum_import as vi
from . import vacuum_run as vr
from . import vacuum_use as vu
from .quiet_errors import note as _quiet_error
from .robot_fleet import ROBOT, robot_known
from .util import AddressRefused
from .vacuum_import import tag_address
from .ws_common import _text_up_to, finite_float, id_text, store_refusal

_LOGGER = logging.getLogger(__name__)


def _refused(hass: HomeAssistant, connection, msg) -> bool:
    """Refuse a robot-vacuum feature without the Robot vacuum add-on (vacuum_import.licensed: everyone's until it is
    on sale), saying what brings it back. Whether it refused."""
    if vi.licensed(hass):
        return False
    connection.send_error(msg["id"], vi.ADDON_CODE, vi.ADDON_MESSAGE)
    return True


async def _store(hass: HomeAssistant, msg: dict | None = None) -> vi.VacuumStore:
    """The store of the robot the request names (its "robot"; none: robot 1, as every request was before the fleet,
    robot_fleet.py). The handlers' robot_known has refused a robot not in the house already."""
    return await rf.store_for(hass, (msg or {}).get("robot"))


FLOOR_NOT_EMPTY = ("This floor already has maps or rooms, and the robovac's rooms would not line up with them. "
                   "Untick \"Add its rooms\" to import the map picture only, then line it up in Mapping → Line up floors.")


def _floor_is_empty(ms, fab, floor_id: str) -> bool:
    """No map and no room on this floor yet. The import places the robot's
    map at the world origin, unrotated, in the robot's own frame: on an empty
    floor that frame IS the floor's, on one that already has plans the rooms
    and the robot's spots would land metres from where they are."""
    for m in (ms.data.get("maps") or []):
        if isinstance(m, dict) and (m.get("floor_id") or DEFAULT_FLOOR_ID) == floor_id:
            return False
    floor = ((getattr(fab, "data", None) or {}).get("floors") or {}).get(floor_id) or {}
    return not (floor.get("rooms") or {})


def _status(vs: vi.VacuumStore) -> dict:
    return {
        "link": vs.data.get("link"),
        "walker": vs.data.get("walker"),
        "pending": len(vs.data.get("pending") or []),
        "live": vi.live_position(vs.hass, vs),
    }


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_import_preview",
    **ROBOT,
    vol.Optional("json_text"): str,
    vol.Optional("url"): str,
    vol.Optional("entity_id"): str,
    vol.Optional("floor_id"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_import_preview(hass: HomeAssistant, connection, msg) -> None:
    """Parse a robot vacuum's map into a candidate. Writes nothing.

    One of: json_text (a Valetudo map, pasted or from a file), url (the
    robot's Valetudo address), entity_id (a camera, or an image entity such as
    Roborock Custom Map's map — its PNG's ValetudoMap chunk first, then its
    calibration_points attributes)."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    read: dict = {}
    try:
        if msg.get("json_text"):
            text = msg["json_text"]
            if len(text) > vi.MAX_JSON_BYTES:
                connection.send_error(msg["id"], "upload_too_large", "The map file is too large")
                return
            try:
                vmap = await hass.async_add_executor_job(json.loads, text)
            except ValueError:
                connection.send_error(msg["id"], "parse_failed", "That is not JSON")
                return
            cand = await hass.async_add_executor_job(vi.parse_valetudo, vmap)
        elif msg.get("url"):
            url = vi.valetudo_map_url(msg["url"])
            vmap = await vi.fetch_url_json(hass, url, vs.basic_auth())
            cand = await hass.async_add_executor_job(vi.parse_valetudo, vmap)
            read = {"read": "url", "ref": url, "format": "valetudo"}
        elif msg.get("entity_id"):
            eid = msg["entity_id"].strip()
            if not eid.startswith(("camera.", "image.")):
                connection.send_error(msg["id"], "invalid", "Pick the vacuum's map camera")
                return
            cand = await read_camera(hass, eid)
            read = cand.pop("read")
        else:
            connection.send_error(msg["id"], "invalid", "Give a map file, the robovac's address, or its camera")
            return
    except vi.MapNotReady as exc:
        # A robot with no map in its camera yet (the owner's new P10, plan §13): said plainly, by its own code.
        connection.send_error(msg["id"], "map_not_ready", str(exc))
        return
    except vi.VacuumImportError as exc:
        connection.send_error(msg["id"], "parse_failed", str(exc))
        return
    except AddressRefused as exc:
        connection.send_error(msg["id"], "address_refused", str(exc))
        return
    except Exception as exc:  # noqa: BLE001 — a robot that cannot be reached says so
        _quiet_error("ws_vacuum:import_preview")
        _LOGGER.debug("Vacuum map preview failed", exc_info=True)
        connection.send_error(msg["id"], "fetch_failed", f"Could not read the map: {exc}")
        return
    cand["read"] = read
    if (msg.get("floor_id") or "").strip():
        await _fit_preview(hass, cand, msg["floor_id"].strip())
    vs.preview = cand
    connection.send_result(msg["id"], vi.candidate_for_client(cand))


async def read_camera(hass: HomeAssistant, eid: str) -> dict:
    """A robot's map camera read into a candidate, its read with it (cand["read"]): its PNG's ValetudoMap chunk first,
    then its calibration_points attributes with the floor it reached (the preview's entity_id; the robot card's
    line-up, robot_lineup.py, reads the robot's live camera the same way). An image entity (Roborock Custom Map's map:
    calibration_points and rooms, rcm/image.py:478-482) is read the same way, its link read "camera_attrs" too.
    Raises what the preview words."""
    png = await vi.camera_image(hass, eid)
    vmap = await hass.async_add_executor_job(vi.extract_valetudo_json, png)
    if vmap is not None:
        cand = await hass.async_add_executor_job(vi.parse_valetudo, vmap)
        cand["read"] = {"read": "camera_png", "ref": eid, "format": "valetudo"}
        return cand
    st = hass.states.get(eid)
    attrs, _ = vi.plain_attrs(st.attributes) if st else ({}, False)
    cand = await hass.async_add_executor_job(vi.parse_calibrated_camera, attrs, png)
    cand["read"] = {"read": "camera_attrs", "ref": eid, "format": "attrs"}
    cand["footprint"] = await _footprint(hass, png, attrs)
    return cand


async def _footprint(hass: HomeAssistant, png: bytes, attrs: dict) -> dict | None:
    """The floor the robot had reached when its map was read (vacuum_import.reached_floor), for the link it may
    make: a robot that makes its map again on every run is checked against it before anything lands on its map by
    the link's frame (robot_dreame.frame_check). None when its picture cannot say."""
    try:
        got = await hass.async_add_executor_job(vi.reached_floor, png, attrs)
        return vi.footprint_of(*got) if got else None
    except Exception:  # noqa: BLE001 — the import goes on; the first frame check takes the footprint instead
        _quiet_error("ws_vacuum:footprint")
        return None
async def _fit_preview(hass: HomeAssistant, cand: dict, floor_id: str) -> None:
    """RL (contracts §4.1): the floor a preview is for, and on one that already has rooms, where the robot's map fits
    it (vacuum_import.fit_robot_map), shown before anything is written; the commit writes exactly what was shown."""
    dom = hass.data.get(DOMAIN, {})
    ms, fab = dom.get(DATA_MAPS), dom.get(DATA_FABRIC)
    empty = _floor_is_empty(ms, fab, floor_id) if ms else True
    cand["floor"] = {"id": floor_id, "empty": empty}
    if empty:
        return
    from . import roomplan_import as RP  # noqa: PLC0415
    rooms = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
    try:
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        got = await hass.async_add_executor_job(vi.fit_robot_map, cand, rooms, floor_id, None, innermost_on(hass))
    except Exception:  # noqa: BLE001 — a fit that can't be worked out is no fit; the picture still comes in
        _quiet_error("ws_vacuum:fit")
        _LOGGER.debug("PadSpan: no fit for the robot's map", exc_info=True)
        got = {"fit": None, "fit_needs": {"robot_rooms": len(cand.get("rooms") or []),
                                          "floor_rooms": len(RP.floor_rooms_m(rooms, floor_id)),
                                          "why": "no_place", "floor_best": None}}
    fit = got["fit"]
    if fit:
        fit["linkable"] = bool((cand.get("read") or {}).get("read"))   # a pasted file never links
        vi.count_event(hass, "robot_link:fit_shown")
    elif got["fit_needs"]["why"] == "other_floor":
        vi.count_event(hass, "robot_link:fit_other_floor")
    else:
        vi.count_event(hass, "robot_link:fit_none")
    cand["fit"], cand["fit_needs"] = fit, got["fit_needs"]


def _kept_fit(cand: dict, floor_id: str, placed: dict | None, rooms_flat: dict, innermost: bool = False) -> dict:
    """The fit a keep_rooms commit writes (RL, contracts §4.2, §22.3): the one its preview showed for this floor, or
    the placement an administrator moved it to or made by hand over that preview (placed: then its score is None and
    it is adjusted), else RunRefused, before anything is written."""
    floor = cand.get("floor") or {}
    fit = cand.get("fit") if floor.get("id") == floor_id else None
    if placed is not None and floor.get("id") == floor_id and floor.get("empty") is False:
        fit = {**placed, "score": None, "adjusted": True}
        fit["matches"] = vi.fit_matches(cand, fit, rooms_flat, floor_id, innermost)
    if not isinstance(fit, dict):
        raise vr.RunRefused("no_fit", "Read the robovac's map again for this floor first: the fit shown is for another "
                                      "floor, or has gone")
    if not (cand.get("read") or {}).get("read"):
        raise vr.RunRefused("no_link", "This map came from a file, so it cannot link the robovac: read it from the "
                                       "robovac's address or camera")
    return fit


def _kept_link(cand: dict, fit: dict, map_id: str, floor_id: str, old: dict | None, entity: str) -> dict:
    """The link a keep_rooms commit records (contracts §2.3): the robot's units to world metres through the fit, the
    dock where the fit puts it, the fit and each robot room's PadSpan room. On and the vacuum entity as the link
    before had them; read from an image entity (Roborock Custom Map's map), which never says where the robot is, it is
    off, so the 10 s read stops and the Mapping block, which has no box to turn it off there, shows it right."""
    read = cand.get("read") or {}
    on = bool(old.get("enabled")) if old and not str(read.get("ref") or "").startswith("image.") else False
    dock = cand.get("dock")
    if dock:
        x, y = vi.fit_point(fit, dock["x_m"], dock["y_m"])
        dock = {**dock, "x_m": round(x, 3), "y_m": round(y, 3)}
    link = {"enabled": on, "map_id": map_id, "floor_id": floor_id,
            "to_m": vi.compose_fit(cand["to_m"], fit), "read": read.get("read"), "ref": read.get("ref"),
            "format": read.get("format"), "vacuum_entity": str(old.get("vacuum_entity") or "") if old else entity,
            "dock": dock, "kept_rooms": True,
            "fit": {k: fit[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad", "score", "adjusted") if k in fit},
            "room_match": list(fit.get("matches") or [])}
    # WP5 (contracts §20.8): the floor the robot had reached at this preview goes with the new link, so its frame check
    # compares against this link's frame, never an earlier link's; its dock's place and heading too (dock_pose).
    for k in ("robot_rooms", "robot_map_id", "footprint", "dock_pose"):
        if cand.get(k) is not None:
            link[k] = cand[k]
    return link


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_import_commit",
    **ROBOT,
    vol.Optional("floor_id"): str,
    vol.Optional("name"): str,
    vol.Optional("include_rooms", default=True): bool,
    vol.Optional("vacuum_entity"): str,
    vol.Optional("keep_rooms", default=False): bool,
    # RL: where an administrator moved the robot's map, or placed it by hand (contracts §22.3); keep_rooms only.
    vol.Optional("fit"): vol.Schema({
        vol.Required("origin_x_m"): vol.All(vol.Coerce(float), vol.Range(min=-1000.0, max=1000.0)),
        vol.Required("origin_y_m"): vol.All(vol.Coerce(float), vol.Range(min=-1000.0, max=1000.0)),
        vol.Required("rotation_rad"): vol.All(vol.Coerce(float), vol.Range(min=-2 * math.pi, max=2 * math.pi)),
    }),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_import_commit(hass: HomeAssistant, connection, msg) -> None:
    """Write the previewed candidate: a new map, its placement, new rooms only."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    if not vs.preview:
        connection.send_error(msg["id"], "no_preview", "Preview a vacuum map first")
        return
    try:
        out, _old = await commit_candidate(hass, vs, vs.preview, floor_id=msg.get("floor_id"), keep=msg.get("keep_rooms") is True,
                                     placed=msg.get("fit"), name=msg.get("name"),
                                     include_rooms=msg.get("include_rooms", True),
                                     vacuum_entity=(msg.get("vacuum_entity") or "").strip())
    except vr.RunRefused as exc:
        if exc.code == "floor_not_empty":
            connection.send_error(msg["id"], exc.code, FLOOR_NOT_EMPTY)    # one whole sentence: the panel words it
        else:
            connection.send_error(msg["id"], exc.code, str(exc))
        return
    vs.preview = None
    connection.send_result(msg["id"], out)


async def commit_candidate(hass: HomeAssistant, vs: vi.VacuumStore, cand: dict, *, floor_id: str | None, keep: bool,
                           placed: dict | None = None, name: str | None = None, include_rooms: bool = True,
                           vacuum_entity: str = "", turn_on: bool = False) -> tuple[dict, dict | None]:
    """The commit's one path (vacuum_import_commit, and the robot card's line-up, robot_lineup.py): a candidate
    written as a new map, placed, its rooms added on an empty floor, or (keep) placed where its fit puts it on a floor
    that has rooms and the robot linked through it. turn_on: a link made where there was none is made on (the card's
    guided setup: the robot's place and the Beacon program read only while it is on); Mapping's import leaves it off.
    A robot showing its saved map has the Beacon program's reached floor seeded from it (robot_beacon). (Its answer,
    the link it replaced, taken as the link was written, or None), or RunRefused with the code the import words, before
    anything is written."""
    dom = hass.data.get(DOMAIN, {})
    ms, mdl, fab = dom.get(DATA_MAPS), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)
    if not ms or not mdl:
        raise vr.RunRefused(*store_refusal(hass, DATA_MAPS, DATA_MODEL))
    floor_id = (floor_id or DEFAULT_FLOOR_ID).strip() or DEFAULT_FLOOR_ID
    fit = None
    if keep:
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        fit = _kept_fit(cand, floor_id, placed, fab.rooms_flat() if fab and hasattr(fab, "rooms_flat") else {},
                        innermost_on(hass))
    # Rooms and the robot link (its live spot, the walker's points) only on
    # a floor with nothing on it yet; elsewhere the picture alone, to line up,
    # or (keep_rooms) placed and linked where the preview showed it fits.
    empty = _floor_is_empty(ms, fab, floor_id)
    if not keep and not empty and include_rooms:
        raise vr.RunRefused("floor_not_empty", FLOOR_NOT_EMPTY)
    try:
        info = await ms.async_add_map(
            (name or "Robovac map").strip()[:120] or "Robovac map",
            "vacuum_map.png", "image/png", cand["width"], cand["height"],
            base64.b64encode(cand["png"]).decode("ascii"), floor_id,
        )
    except ValueError as exc:
        raise vr.RunRefused("invalid_image", str(exc)) from exc
    map_id = info["id"]
    # The new map's placement: the vacuum's own metre scale, square, at the
    # world origin — the writer every measurement comes through. A brand-new
    # map has no calibration points, so there is nothing to remap.
    place = fit or {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0}
    await mdl.async_set_map_transform(map_id, {
        "origin_x_m": place["origin_x_m"], "origin_y_m": place["origin_y_m"], "rotation_rad": place["rotation_rad"],
        "shear_rad": 0.0, "scale_x_m": cand["scale_x_m"], "scale_y_m": cand["scale_y_m"], "floor_id": floor_id,
    })
    try:
        await mdl.async_ensure_world_gauge(ms.data.get("maps") or [])
    except Exception:  # a gauge that could not be seeded is refusal, not failure
        _LOGGER.exception("Could not seed the world gauge after a vacuum import")
    added, skipped = [], []
    if include_rooms and fab and not keep:
        for r in cand["rooms"]:
            # The vacuum's own metres, on the frame the map was just placed
            # at (origin 0, square) — not a photo coordinate converted.
            pts = [[round(float(x), 3), round(float(y), 3)] for x, y in r["points_m"]]
            if len(pts) < 3:
                skipped.append(r["name"])
                continue
            res = await fab.async_correct_room(floor_id, r["name"], {"type": "poly", "points_m": pts},
                                               committed_by="external_import")
            (added if res.get("ok") else skipped).append(r["name"])
    read = cand.get("read") or {}
    old = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None
    if keep:
        # RL: the earlier robot map stays on the floor's plans, never deleted or edited (data safety).
        vs.data["link"] = _kept_link(cand, fit, map_id, floor_id, old, vacuum_entity)
        if old:
            vi.count_event(hass, "robot_link:relinked")
        else:
            vi.count_event(hass, "robot_link:linked")
        if fit.get("adjusted"):
            vi.count_event(hass, "robot_link:adjusted")
    else:
        vs.data["link"] = {
            "enabled": False, "map_id": map_id, "floor_id": floor_id, "to_m": cand["to_m"],
            "read": read.get("read"), "ref": read.get("ref"), "format": read.get("format"),
            "vacuum_entity": vacuum_entity,
            "dock": cand.get("dock"),
            # From a map camera of a robot through Home Assistant only, each where it says something (contracts §2.3):
            # its rooms' centres, its map's id and the floor it had reached. A Valetudo import's link is as it was.
            **{k: cand[k] for k in ("robot_rooms", "robot_map_id", "footprint", "dock_pose") if cand.get(k) is not None},
        } if read.get("read") and empty else vs.data.get("link")
    lk = vs.data.get("link")
    linked = isinstance(lk, dict) and lk is not old
    if turn_on and linked and old is None:
        lk["enabled"] = True
    await vs.async_save()
    if turn_on and linked and old is None:
        vs.start()
    _LOGGER.info("Vacuum map imported as map %s on %s: %d rooms added, %d skipped (already there)",
                 map_id, floor_id, len(added), len(skipped))
    from .telemetry import bump as _bump  # noqa: PLC0415
    _bump(hass, "vacuum_imported")
    if linked:
        from .robot_beacon import async_seed_reached  # noqa: PLC0415 — it imports this module's neighbours
        await async_seed_reached(hass, vs, lk)
    out = {"ok": True, "map": info, "rooms_added": added, "rooms_skipped": skipped,
           "linkable": bool(read.get("read")) and (empty or keep)}
    if keep:
        out.update(kept_rooms=True, relinked=old is not None, old_map_id=old.get("map_id") if old else None)
    return out, old


@websocket_api.websocket_command({"type": "padspan_ha/vacuum_status", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_status(hass: HomeAssistant, connection, msg) -> None:
    """The import block's read, never refused (the robot vacuum's features' gate is not on it): the link, the walker,
    the pending count and the runs, so a house without the add-on can still turn the link off, reject the points and
    stop or undo a run (views/vacuum_import.js, its locked part)."""
    vs = await _store(hass, msg)
    connection.send_result(msg["id"], {**_status(vs), **await _runs(hass, vs), **rf.fleet_block(hass)})


async def _runs(hass: HomeAssistant, vs: vi.VacuumStore) -> dict:
    """The run going (to Stop) and every run the card lists (to Undo), as the card has them. The engine marks a run
    the store says was going, left so by a restart, interrupted (vacuum_run.RunEngine), and that is saved here."""
    eng = vr.engine(hass, vs)
    await eng.async_settle()
    every = vs.data.get("runs") or []
    if eng.expire_held():                                 # held stops unanswered for a week: left out, for good
        await vs.async_save()
    # Calibration's labels are the truth about which points are a run's (third review, 2026-11-27): a run whose
    # points a restore brought back is listed with its Undo, and one marked undone is a run again.
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    points = cal.list_points() if cal else None
    if points is not None and vu.sync_undone(every, points):
        await vs.async_save()
    return {"run": vr.run_for_client(eng.current, every, points) if eng.current and eng.running else None,
            "runs": [vr.run_for_client(r, every, points) for r in vr.runs_for_card(every, points)]}


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_link_set",
    **ROBOT,
    vol.Optional("enabled"): bool,
    vol.Optional("vacuum_entity"): id_text,
    vol.Optional("walker_enabled"): bool,
    vol.Optional("walker_tag"): id_text,
    vol.Optional("unlink", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_link_set(hass: HomeAssistant, connection, msg) -> None:
    """Turn the live position / the walker on or off. Writes no calibration."""
    if (msg.get("enabled") or msg.get("walker_enabled")) and not msg.get("unlink") and _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    tag = tag_address(msg["walker_tag"]) if "walker_tag" in msg else ""
    if tag is None:
        # A tag kept before 2026-11-29 that holds no address, sent back unchanged to turn the walker off: it stays.
        kept = str((vs.data.get("walker") or {}).get("tag") or "")
        if msg.get("walker_enabled") is not False or str(msg.get("walker_tag") or "").strip().upper() != kept.strip().upper():
            connection.send_error(msg["id"], "bad_tag",
                                  "That is not a Bluetooth address: enter the tag's address as six pairs, such as AA:BB:CC:DD:EE:FF.")
            return
        tag = kept
    lk = vs.data.get("link")
    if msg.get("unlink"):
        vs.data["link"] = None
    elif isinstance(lk, dict):
        if "enabled" in msg:
            lk["enabled"] = bool(msg["enabled"])
        if "vacuum_entity" in msg:
            lk["vacuum_entity"] = msg["vacuum_entity"].strip()
    elif msg.get("enabled"):
        connection.send_error(msg["id"], "no_link", "Import a vacuum map from its camera or address first")
        return
    wk = vs.data.setdefault("walker", {"enabled": False, "tag": ""})
    if "walker_tag" in msg:
        wk["tag"] = tag
    if "walker_enabled" in msg:
        wk["enabled"] = bool(msg["walker_enabled"]) and bool(wk.get("tag"))
    await vs.async_save()
    vs.start()
    connection.send_result(msg["id"], _status(vs))


@websocket_api.websocket_command({"type": "padspan_ha/vacuum_cal_pending_list", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_cal_pending_list(hass: HomeAssistant, connection, msg) -> None:
    vs = await _store(hass, msg)
    connection.send_result(msg["id"], {"pending": vs.pending_list()})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_cal_pending_accept",
    **ROBOT,
    vol.Required("point_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_cal_pending_accept(hass: HomeAssistant, connection, msg) -> None:
    """The user accepted one pending point: THE one road into calibration."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    await _load_calibration(hass)
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    if not cal:
        connection.send_error(msg["id"], *store_refusal(hass, DATA_CALIBRATION))
        return
    p = next((x for x in vs.pending_list() if x.get("id") == msg["point_id"]), None)
    if not p:
        connection.send_error(msg["id"], "not_found", "That pending point is gone")
        return
    try:
        saved = await cal.async_add_point({
            "map_id": "", "x_frac": 0.5, "y_frac": 0.5,
            "x_m": p["x_m"], "y_m": p["y_m"], "floor_id": p.get("floor_id") or "",
            "label": f"[vacuum] {p.get('tag') or ''}".strip(), "device_id": p.get("tag") or "",
            "collected_at": p.get("collected_at"), "duration_s": vi.TICK_S,
            "scanner_readings": p.get("scanner_readings") or [],
        })
    except Exception as exc:  # noqa: BLE001 — the point stays in the pile
        connection.send_error(msg["id"], "save_failed", str(exc))
        return
    vs.take_pending(p["id"])
    await vs.async_save()
    from .telemetry import bump as _bump  # noqa: PLC0415
    _bump(hass, "vacuum_point_accepted")
    connection.send_result(msg["id"], {"ok": True, "point": saved, "pending": len(vs.pending_list())})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_cal_pending_reject",
    **ROBOT,
    vol.Optional("point_id"): str,
    vol.Optional("all", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_cal_pending_reject(hass: HomeAssistant, connection, msg) -> None:
    vs = await _store(hass, msg)
    if msg.get("all"):
        n = len(vs.pending_list())
        vs.data["pending"] = []
    else:
        n = 1 if vs.take_pending(msg.get("point_id") or "") else 0
    await vs.async_save()
    connection.send_result(msg["id"], {"ok": True, "rejected": n, "pending": len(vs.pending_list())})


# ── the robovac card and room location runs (vacuum_run.py, 2026-11-24) ────
# The browser never calls the robot: these do, from here, so its address and
# login stay on the Home Assistant side. A robot that cannot be read is said in
# the answer (state.error), not as a failed command, so the card still shows
# what is set up and what is missing. A refusal's code is what the card words.

def _level_left(robot: dict) -> str | None:
    """The level the earlier room runs were left at: set by the slider's first pick, an Apply or a Leave; before the
    slider, the choice they were left at (use_left), read as its level."""
    lv = robot.get("level_left")
    return lv if lv in vu.LEVELS else vu._FROM_USE.get(robot.get("use_left"))


async def _use_change(hass: HomeAssistant, vs: vi.VacuumStore) -> dict | None:
    """The slider moved since the earlier runs were made: what applying it to them would do (Apply, the owner's to
    press; vacuum_use.async_plan_change runs the apply on copies)."""
    from .robot_beacon import clean_owners  # noqa: PLC0415
    robot = vs.data.get("robot") or {}
    level = vu.level_of(vs)
    if level is None or _level_left(robot) == level:
        return None
    dom = hass.data.get(DOMAIN, {})
    cal, fab = dom.get(DATA_CALIBRATION), dom.get(DATA_FABRIC)
    if not cal:
        return None
    plan = await vu.async_plan_change(vs.data.get("runs") or [], cal.list_points(), fab.rooms_flat() if fab else {},
                                      level, clean_owners(hass))
    return plan if (plan["add"] or plan["remove"] or plan["reweight"]) else None


def _map_data(vmap) -> dict | None:
    """The card's drawing of a Valetudo robot's map (vacuum_run.map_data_of), or None: a map of an odd shape never
    fails the status it rides in (review 2026-12-01)."""
    try:
        return vr.map_data_of(vmap)
    except Exception:  # noqa: BLE001
        _quiet_error("ws_vacuum:map_data")
        return None


async def _robot_status(hass: HomeAssistant, vs: vi.VacuumStore, rooms: bool, with_map: bool = False) -> dict:
    from .robot_beacon import status_block as _beacon_status  # noqa: PLC0415
    await _after_mapping(hass, vs)
    runs = await _runs(hass, vs)
    lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None
    base = vr.robot_base(vs)
    tag = str((vs.data.get("walker") or {}).get("tag") or "")
    out: dict = {
        "robot": {"url": base, "auth": bool(vs.basic_auth()),
                  # The robot calibration slider (vacuum_use.py): the room runs' level (None until picked; a choice
                  # made before the slider reads as its level), whether the slider itself was set (the Beacon
                  # program adds by that alone), and the last Apply to earlier runs (its Undo).
                  "level": vu.level_of(vs), "level_picked": vu.level_picked(vs) is not None,
                  "applied": (vs.data.get("robot") or {}).get("applied"),
                  # Wi-Fi while it cleans (vacuum_moving.py): the owner's switch, off by default, and what it kept.
                  "wifi_moving": bool((vs.data.get("robot") or {}).get("wifi_moving")),
                  "wifi_moving_n": len((vs.data.get("wifi") or {}).get("moving") or []),
                  # Home on an error (robot_home.py), where there is something to say: on for cleans started elsewhere
                  # too, and what happened last.
                  **{k: v for k in ("home_on_error_all", "trouble") if (v := (vs.data.get("robot") or {}).get(k))}},
        "link": {"map": bool(lk and lk.get("map_id")), "valetudo": bool(lk and lk.get("format") == "valetudo"),
                 "on": vs.link_on(), "vacuum_entity": (lk or {}).get("vacuum_entity") or "",
                 "kept_rooms": bool(lk and lk.get("kept_rooms"))},
        "tag": {"address": tag, **vr.tag_heard(hass, tag)},
        "state": None,
        "run": runs["run"],
        # A choice changed since the earlier runs were made: what applying it to them would do.
        "use_change": await _use_change(hass, vs),
        # The last run and every run whose points can still be undone, newest first.
        "runs": runs["runs"],
        "live": vi.live_position(hass, vs),
        "beacon": _beacon_status(hass, vs),
        # With two robots or more (robot_fleet.py): the card's tabs. One robot: no such key, the answer as before.
        **rf.fleet_block(hass),
    }

    def failed(exc: Exception) -> dict:
        if isinstance(exc, vr.RobotError):
            return {"error": exc.code, "text": str(exc)}
        return {"error": "address_refused" if isinstance(exc, AddressRefused) else "refused", "text": str(exc)}

    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    house = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
    # The robot card's map (views/robovac_own.js), on a read with the rooms: the floor the robot's map is linked onto,
    # the link's to_m (robot units to world metres) and that floor's rooms, to draw them alone or over its map camera.
    floor = rp.link_floor(lk)
    if rooms and floor:
        keep = ("type", "points_m", "cx_m", "cy_m", "r_m", "floor_id")
        out["floor_map"] = {"floor_id": floor, "to_m": lk["to_m"],
                            "rooms": {n: {k: g[k] for k in keep if k in g} for n, g in rp.floor_rooms(house, floor).items()}}
    if base:
        # Parity with a robot through Home Assistant (the owner, 2026-12-01): which kinds the houses have, once a day;
        # its own Home Assistant vacuum where one is known (picked, or the link's), so the card can list its own
        # settings. Never a "driver" key: the card reads that as a robot through Home Assistant.
        vr.driver_for(hass, vs).seen()
        own = str((vs.data.get("robot") or {}).get("entity") or "") or str((lk or {}).get("vacuum_entity") or "")
        out["own_entity"] = own if own.startswith("vacuum.") else None
        # The state and the rooms apart: a map that cannot be read never hides the robot's state.
        try:
            out["state"] = vr.robot_state(await vr.robot_call(hass, base, "GET", vr.ATTRS_PATH, auth=vs.basic_auth()))
        except (vr.RobotError, AddressRefused, vi.VacuumImportError) as exc:
            out["state"] = failed(exc)
        vmap = None
        if rooms and not (out["state"] or {}).get("error"):
            try:
                vmap = await vr.robot_call(hass, base, "GET", vr.MAP_PATH, auth=vs.basic_auth())
                # Its own rooms, from the map just read (no request more), each with the PadSpan room it is (WP11).
                out["segments"] = rp.segment_rooms(vr.segments_of(vmap), lk, house)
                # The card's drawing of its map (views/robovac_link.js parseMapData's shape), from the map just read.
                out["map_data"] = _map_data(vmap)
                # A map the robot has made again since the import (a wiped map): said on the card before Start.
                out["map_check"] = vr.map_check(lk, vmap) if lk and lk.get("format") == "valetudo" else None
                plan = await hass.async_add_executor_job(vr.plan_spots, vmap, None)
                out["rooms"] = (await _kept(hass, lk, vmap, plan, out))["rooms"]
            except (vr.RobotError, AddressRefused, vi.VacuumImportError) as exc:
                vmap = None
                out["rooms_error"] = failed(exc)
        elif with_map and not (out["state"] or {}).get("error"):
            # The card drawing its map (Robot or Both) asks for it again, at most every MAP_EVERY_MS
            # (views/robovac_card.js): one map read, nothing planned from it (review 2026-12-01: drawn from the first
            # read alone, the map went at the next poll, and the robot's dot would stand still).
            try:
                out["map_data"] = _map_data(await vr.robot_call(hass, base, "GET", vr.MAP_PATH, auth=vs.basic_auth()))
            except (vr.RobotError, AddressRefused, vi.VacuumImportError):
                out["map_data"] = None
        # The cleaning presets (robot_presets.py): what its capabilities were last read as, no request (contracts §5.8).
        out["presets"] = rp.status_block(vr.driver_for(hass, vs), vs, lk)
        if rooms and out["presets"]["can_zones"]:
            out["zone_rooms"] = rp.zone_rooms(lk, house)
        # Its Set up (robot_valetudo_names.setup_block; brief 2026-12-05 item 2): only where its Valetudo renames rooms;
        # on a read with the rooms, its rooms matched to yours on the map just read, while that map is still where it
        # was linked (the card's map check). A top-level block: this answer never has a "driver" one.
        from . import robot_valetudo_names as rvn  # noqa: PLC0415 — it imports this module's neighbours
        setup = await rvn.setup_block(vr.driver_for(hass, vs), lk, vmap, out.get("map_check"))
        if setup is not None:
            out["setup"] = setup
        _trouble_now(vs, out)
        return out
    # No address: the robot picked in Home Assistant (robot_ha.py), or, with none picked, Home Assistant's vacuums to
    # pick from (contracts §5.3-§5.7). A Valetudo robot at its address never reaches this.
    drv = vr.driver_for(hass, vs)
    if isinstance(drv, vr.ValetudoRestDriver):
        if rooms:
            from .robot_ha import vacuum_entities  # noqa: PLC0415
            out["robots"] = vacuum_entities(hass)
        out["presets"] = rp.status_block(None, vs, lk)
        return out
    drv.seen()
    if rooms and hasattr(drv, "rooms_tied") and drv.can_areas():
        # Its rooms in Home Assistant as kept (asked at most every robot_ha.SEGMENTS_EVERY_S), so What works' rooms row
        # (HaVacuumDriver.rooms_tied) has them on the card's first read too.
        await drv.area_segments(kept=True)
    out["driver"] = drv.describe(lk)
    out["presets"] = rp.status_block(drv, vs, lk)
    if rooms and out["presets"]["can_zones"]:
        out["zone_rooms"] = rp.zone_rooms(lk, house)
    elif rooms and out["presets"]["can_areas"]:
        # Its groups clean as Home Assistant's areas (robot_presets.plan_areas): your rooms that are areas one of the
        # robot's rooms is tied to there, any floor; and the ties PadSpan proposes for its rooms not tied yet
        # (ws_robot_areas.py, written only once the owner confirms them).
        out["zone_rooms"] = rp.area_rooms(house, drv.areas(), drv.area_mapping())
        from .ws_robot_areas import status_block as _area_map  # noqa: PLC0415 — it imports this module
        got = await _area_map(hass, drv, lk, house)
        if got is not None:
            out["area_map"] = got
    try:
        out["state"] = await drv.state()
    except vr.RobotError as exc:
        out["state"] = failed(exc)
    _trouble_now(vs, out)
    if rooms and drv.can_rooms():
        try:
            segs = await drv.segments()
            if segs is not None:
                out["segments"] = rp.segment_rooms(segs, lk, house, drv.segment_key, same_map=drv.links_map_now(lk))
        except (vr.RobotError, vi.VacuumImportError) as exc:
            out["rooms_error"] = failed(exc)
    setup = out["driver"].get("setup")
    if rooms and isinstance(setup, dict) and setup.get("map") == "saved" and hasattr(drv, "name_plan"):
        # Its rooms matched to PadSpan's by the floor they share (robot_dreame.DreameDriver.name_plan): worked out on a
        # read with the rooms, and kept for the reads between.
        setup["names"], setup["names_from"] = await drv.name_plan(lk)
    if rooms and drv.can_run and lk and not out["state"].get("error"):
        try:
            vmap = await drv.plan_map()
            out["map_check"] = await drv.map_changed(lk, vmap)
            out["rooms"] = (await _kept(hass, lk, vmap, await drv.plan(lk, vmap, None), out))["rooms"]
        except (vr.RobotError, vi.VacuumImportError) as exc:
            out["rooms_error"] = failed(exc)
    # Its map no longer where it was lined up: the card offers its saved map's copy first (robot_dreame.map_state).
    if isinstance(setup, dict) and "map_differs" in setup and out.get("map_check") == "map_changed" \
            and not setup.get("mapping"):
        setup["map_differs"] = True
    if isinstance(setup, dict):
        # Where the card's line-up step stands (robot_lineup.py), with what it shows.
        from . import robot_lineup as rl  # noqa: PLC0415 — it imports this module
        setup["lineup"] = rl.status_of(hass, vs, drv, setup, lk)
    return out


def _trouble_now(vs: vi.VacuumStore, out: dict) -> None:
    """What the card says of the robot's last stop (robot.trouble), by its state just read, as the Atlas's robot card says
    it (robot_home.seen): one that cleans again, or is back on its dock with nothing left to say, has none (review of
    0.38.355: "sent it home, back on its dock" stayed on the card through the cleans started from its app after it)."""
    from .robot_home import seen  # noqa: PLC0415 — it imports this module's neighbours
    st = out.get("state") if isinstance(out.get("state"), dict) else {}
    if st.get("error") or not st.get("status"):
        return                                            # not read: what was said stands
    tr = seen(vs, st["status"])
    if tr:
        out["robot"]["trouble"] = dict(tr)
    else:
        out["robot"].pop("trouble", None)


async def _after_mapping(hass: HomeAssistant, vs: vi.VacuumStore) -> None:
    """PadSpan's own mapping run with no link on (a new owner's: no tick reads the robot, VacuumStore.start): the card's
    read sees it mapping, and lines its saved map up once it is back on its dock, as the tick does with a link on
    (robot_lineup.async_after_mapping)."""
    mark = getattr(vs, "_mapping_run", None)
    if not isinstance(mark, dict) or vs.link_on():
        return
    drv = vr.driver_for(hass, vs)
    if not hasattr(drv, "mapping_now"):
        return
    phase = drv.mapping_now()
    if phase == "mapping":
        mark["seen"] = True
    elif phase == "docked":
        from . import robot_lineup as rl  # noqa: PLC0415 — it imports this module
        await rl.async_after_mapping(hass, vs, drv, mark)


async def _kept(hass: HomeAssistant, lk: dict | None, vmap, plan: dict, out: dict) -> dict:
    """A link made onto a floor's kept rooms (RL), on the card: its frame read as before a clean (vr.frame_moved), so
    map_check says when the robot's map has moved and the card offers the re-fit (contracts §22.7); the plan in
    PadSpan's room names (vr.padspan_rooms). Any other link: the plan as it is."""
    if not (lk and lk.get("kept_rooms")):
        return plan
    if not out.get("map_check"):
        out["map_check"] = await vr.frame_moved(hass, lk, vmap)
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    return vr.padspan_rooms(plan, lk, fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}, None,
                            innermost_on(hass))


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_status",
    **ROBOT,
    vol.Optional("rooms", default=False): bool,
    vol.Optional("map", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_status(hass: HomeAssistant, connection, msg) -> None:
    """The robovac card: the robot as its Valetudo reports it, what a run needs, the last runs. map: a robot running
    Valetudo at its address also sends its map's drawing (map_data) without the rooms' read."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    st = await _robot_status(hass, vs, msg.get("rooms", False), msg.get("map", False))
    # Its furniture for the 3D house (robot_furnish.furnish_block): the card's Build furniture from its map.
    from .robot_furnish import furnish_block  # noqa: PLC0415
    if isinstance(st, dict) and "error" not in st:
        st["furnish"] = furnish_block(hass, vs)
    connection.send_result(msg["id"], st)


def _pick(hass: HomeAssistant, vs: vi.VacuumStore, eid: str) -> None:
    """robot.entity: one of Home Assistant's vacuum entities, else RunRefused "not_vacuum"; "" forgets it. Sends
    nothing to Home Assistant or the robot."""
    robot = vs.data.setdefault("robot", {"url": ""})
    if not eid:
        robot.pop("entity", None)
        return
    if not eid.startswith("vacuum.") or hass.states.get(eid) is None:
        raise vr.RunRefused("not_vacuum", "Pick one of Home Assistant's vacuum entities")
    # Another of the house's robots already is this vacuum (robot_fleet.py; review 2026-12-01): two cards would drive
    # one robot.
    if any(v is not vs and rf.entity_of(v) == eid for v in rf.loaded(hass)):
        raise vr.RunRefused("already_added", "That robovac is already set up in PadSpan")
    robot["entity"] = eid
    vi.robot_count(hass, "picked")


ROOM_M2_MAX = 10000.0           # a robot room's floor, in m², as a saved preset holds it


def _room_m2(value: Any) -> float:
    """A robot room's floor in m², as the card's editor sends it with a saved preset's room: a real number from 0 to
    ROOM_M2_MAX (a true/false is no number)."""
    if isinstance(value, bool):
        raise vol.Invalid("expected a room's floor in m²")
    out = finite_float(value)
    if not 0 <= out <= ROOM_M2_MAX:
        raise vol.Invalid(f"a room's floor must be 0 to {ROOM_M2_MAX:,.0f} m²")
    return out


_room_m2.padspan_expects = "number"


def _picked_kind(hass: HomeAssistant, vs: vi.VacuumStore) -> str | None:
    """The kind of the robot picked in Home Assistant (robot_ha.profile), or None when none is."""
    eid = str((vs.data.get("robot") or {}).get("entity") or "")
    if not eid.startswith("vacuum."):
        return None
    from .robot_ha import profile  # noqa: PLC0415
    return profile(hass, eid)["kind"]


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_set",
    **ROBOT,
    vol.Optional("url"): id_text,
    vol.Optional("user"): id_text,
    vol.Optional("password"): id_text,
    vol.Optional("wifi_moving"): bool,
    vol.Optional("entity"): id_text,
    # Cleaning presets (robot_presets.py, WP11; contracts §4.4, §20.1): the whole list, each a name and either the
    # robot's own rooms (segments) or PadSpan's rooms on the floor its map is linked onto (rooms).
    vol.Optional("presets"): vol.All([vol.All(vol.Schema({
        vol.Optional("id"): id_text,
        vol.Required("name"): vol.All(_text_up_to(40, "a preset name"), vol.Length(min=1)),
        vol.Optional("segments"): vol.All([vol.Schema({
            vol.Required("id"): vol.All(vol.Coerce(str), _text_up_to(40, "a room id"), vol.Length(min=1)),
            vol.Optional("name", default=""): _text_up_to(60, "a room name"),
            # Its floor as the robot's map gave it, null where it gives none (robot_presets.normalise, room_changed).
            vol.Optional("area"): vol.Any(None, _room_m2)})], vol.Length(min=1, max=40)),
        vol.Optional("rooms"): vol.All([vol.All(_text_up_to(60, "a room name"), vol.Length(min=1))],
                                       vol.Length(min=1, max=40)),
    }), rp.one_kind)], vol.Length(max=12)),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_set(hass: HomeAssistant, connection, msg) -> None:
    """The robot's Valetudo address, and its user and password when Valetudo asks for them;
    and the switch "Collect Wi-Fi while it cleans" (vacuum_moving.py), off until the owner turns it on.
    entity: the robot picked in Home Assistant, for a robot without an address (robot_ha.py); "" forgets it.
    presets: the cleaning presets anyone at an Atlas screen may start (robot_presets.py), the whole list; saving
    them sends the robot nothing."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    if "entity" in msg:
        try:
            _pick(hass, vs, msg["entity"].strip())
        except vr.RunRefused as exc:
            connection.send_error(msg["id"], exc.code, str(exc))
            return
        await vs.async_save()
    if "presets" in msg:
        vs.data.setdefault("robot", {"url": ""})["presets"] = rp.normalise(msg["presets"])
        await vs.async_save()
    if "wifi_moving" in msg:
        vs.data.setdefault("robot", {})["wifi_moving"] = bool(msg["wifi_moving"])
        await vs.async_save()
    if "url" in msg:
        url = msg["url"].strip().rstrip("/")
        try:
            if url:
                vi.valetudo_map_url(url)              # http(s) only, as the import takes it
        except vi.VacuumImportError as exc:
            connection.send_error(msg["id"], "invalid", str(exc))
            return
        if "@" in urlsplit(url).netloc:
            # A login in the address would ride every request in the clear and in logs: it has its own boxes.
            connection.send_error(msg["id"], "bad_login", "Put the user and password in their own boxes, not in the address")
            return
        if url and any(v is not vs and rf.same_url(vr.robot_base(v), url) for v in rf.loaded(hass)):
            # Another of the house's robots already is at this address (robot_fleet.py; review round 2).
            connection.send_error(msg["id"], "already_added", "That robovac is already set up in PadSpan")
            return
        if url and _picked_kind(hass, vs) == "valetudo_mqtt":
            vi.robot_count(hass, "mqtt_address_used")    # a robot running Valetudo over MQTT given its own address
        vs.data.setdefault("robot", {})["url"] = url
        await vs.async_save()
    if "user" in msg or "password" in msg:
        user = msg.get("user", vs.auth.get("user") or "").strip()
        if ":" in user:
            # Basic auth joins user and password with ":": one in the user name cannot be sent.
            connection.send_error(msg["id"], "bad_login", "A Valetudo user name cannot contain a colon")
            return
        await vs.async_save_auth(user, msg.get("password", vs.auth.get("password") or "") if user else "")
    connection.send_result(msg["id"], await _robot_status(hass, vs, False))


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_control",
    **ROBOT,
    vol.Required("action"): vol.In(vr.CONTROL_ACTIONS),
    # Start just after Vacuum, Mop or both was pressed on the card: that clean's mode (robot_ha.MODE_KINDS).
    vol.Optional("mode_picked"): vol.In(("vacuum", "mop", "then", "both")),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_control(hass: HomeAssistant, connection, msg) -> None:
    """Start, Pause or Dock, through Valetudo's BasicControlCapability (not while a run goes); for a robot picked in
    Home Assistant, through its vacuum services, as the one who pressed it (robot_ha.HaVacuumDriver.control)."""
    if _refused(hass, connection, msg):
        return
    from .robot_beacon import note_sent as _beacon_note  # noqa: PLC0415
    vs = await _store(hass, msg)
    base = vr.robot_base(vs)
    drv = None if base else vr.driver_for(hass, vs)
    try:
        if drv is not None and not isinstance(drv, vr.ValetudoRestDriver):
            drv.ready()
            if vr.engine(hass, vs).running:
                raise vr.RunRefused("busy", "Stop the run first")
            if msg["action"] == "start":
                # "New cleans start as", where this Start begins a new clean; refused, it is not started.
                from .robot_ha import apply_start_mode_to_start  # noqa: PLC0415
                await apply_start_mode_to_start(drv, vs, context=connection.context(msg), picked=msg.get("mode_picked"))
            await drv.control(msg["action"], context=connection.context(msg))
            _beacon_note(hass, vs, msg["action"], how="card" if msg["action"] == "start" else None)
            connection.send_result(msg["id"], {"ok": True})
            return
        if not base:
            raise vr.RunRefused("no_address", "Give the robovac's address first")
        if vr.engine(hass, vs).running:
            raise vr.RunRefused("busy", "Stop the run first")
        await vr.robot_call(hass, base, "PUT", vr.CONTROL_PATH, {"action": msg["action"]}, auth=vs.basic_auth())
    except (vr.RunRefused, vr.RobotError) as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    except AddressRefused as exc:
        connection.send_error(msg["id"], "address_refused", str(exc))
        return
    _beacon_note(hass, vs, msg["action"], how="card" if msg["action"] == "start" else None)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_run_start",
    **ROBOT,
    vol.Optional("room"): id_text,
    vol.Optional("ok_untested", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_run_start(hass: HomeAssistant, connection, msg) -> None:
    """Start a room location run (every room, or one): calibration is backed up first. ok_untested: the owner's
    one OK for a kind of robot PadSpan has not driven yet, sent after the card asked (refusal "untested")."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    try:
        run = await vr.engine(hass, vs).async_start((msg.get("room") or "").strip() or None,
                                                    ok_untested=msg.get("ok_untested") is True)
    except (vr.RunRefused, vr.RobotError) as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    except AddressRefused as exc:
        connection.send_error(msg["id"], "address_refused", str(exc))
        return
    except vi.VacuumImportError as exc:
        connection.send_error(msg["id"], "refused", str(exc))
        return
    connection.send_result(msg["id"], {"ok": True, "run": vr.run_for_client(run)})


@websocket_api.websocket_command({"type": "padspan_ha/vacuum_run_stop", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_run_stop(hass: HomeAssistant, connection, msg) -> None:
    """Stop the run going: the robot is sent home, the points so far stay."""
    connection.send_result(msg["id"], {"ok": True, "stopped": vr.engine(hass, await _store(hass, msg)).stop()})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_run_undo",
    **ROBOT,
    vol.Required("run_id"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_run_undo(hass: HomeAssistant, connection, msg) -> None:
    """Remove exactly one run's points from calibration."""
    try:
        removed = await vr.engine(hass, await _store(hass, msg)).async_undo(msg["run_id"])
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], {"ok": True, "removed": removed})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_run_confirm",
    **ROBOT,
    vol.Required("run_id"): id_text,
    vol.Required("on"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_run_confirm(hass: HomeAssistant, connection, msg) -> None:
    """The stops an earlier version held for "Is the tag still on the robot?" (none are held now: the tag counts as on):
    on puts them into calibration (the card's Add them; refused without the Robot vacuum add-on, as a run's start is);
    not on leaves them out for good, always."""
    if msg["on"] and _refused(hass, connection, msg):
        return
    try:
        done = await vr.engine(hass, await _store(hass, msg)).async_confirm(msg["run_id"], msg["on"])
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], {"ok": True, **done})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_level_set",
    **ROBOT,
    vol.Required("level"): vol.In(vu.LEVELS),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_level_set(hass: HomeAssistant, connection, msg) -> None:
    """The robot calibration slider (vacuum_use.py): how much each room run and each Beacon program pause adds to
    calibration from now on. Earlier runs are not touched: the answer says what applying it to them would do
    (vacuum_robot_use_apply, the owner's to press)."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    robot = vs.data.setdefault("robot", {})
    if vu.level_of(vs) is None:
        robot["level_left"] = msg["level"]            # the first pick: nothing earlier to change
    robot["level"] = msg["level"]
    await vs.async_save()
    # One literal each (closed words, telemetry.ROBOT_LEVEL_WORDS): the level set, never anything of the house.
    if msg["level"] == "off":
        vi.count_event(hass, "robot_level:off")
    elif msg["level"] == "light":
        vi.count_event(hass, "robot_level:light")
    elif msg["level"] == "medium":
        vi.count_event(hass, "robot_level:medium")
    else:
        vi.count_event(hass, "robot_level:heavy")
    connection.send_result(msg["id"], await _robot_status(hass, vs, False))


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_start_mode_set",
    **ROBOT,
    vol.Required("mode"): vol.In(("vacuum", "mop", "both", "last")),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_start_mode_set(hass: HomeAssistant, connection, msg) -> None:
    """The robot card's "New cleans start as" (robot_ha.START_MODES; the owner, 2026-12-14: "a default mode slider on
    the robovac card so the user can pick how it starts new runs. Vacuum, mop, both, last"): the mode every clean
    PadSpan starts sets the robot to first. Kept per robot; "last" leaves the robot as it is."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    vs.data.setdefault("robot", {})["start_mode"] = msg["mode"]
    await vs.async_save()
    # One literal each (closed words, telemetry.ROBOT_START_MODE_WORDS): the mode picked, never anything of the house.
    if msg["mode"] == "vacuum":
        vi.count_event(hass, "robot_start_mode:vacuum")
    elif msg["mode"] == "mop":
        vi.count_event(hass, "robot_start_mode:mop")
    elif msg["mode"] == "both":
        vi.count_event(hass, "robot_start_mode:both")
    else:
        vi.count_event(hass, "robot_start_mode:last")
    connection.send_result(msg["id"], await _robot_status(hass, vs, False))


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_home_set",
    **ROBOT,
    vol.Required("on"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_home_set(hass: HomeAssistant, connection, msg) -> None:
    """Home on an error (robot_home.py; the owner, 2026-12-15) also for cleans started outside PadSpan: off until
    turned on, per robot. Without it, only a clean PadSpan knows is its own goes home on one (robot_mark.home_answers:
    the owner's "Only when sure", 2026-12-28)."""
    if msg["on"] and _refused(hass, connection, msg):       # turning it off is never refused
        return
    from .robot_home import home_for  # noqa: PLC0415
    vs = await _store(hass, msg)
    vs.data.setdefault("robot", {})["home_on_error_all"] = msg["on"]
    await vs.async_save()
    if msg["on"]:
        home_for(vs).start()
        vi.count_event(hass, "robot_home:all_on")
    else:
        home_for(vs).switch_off()
        vi.count_event(hass, "robot_home:all_off")
    connection.send_result(msg["id"], await _robot_status(hass, vs, False))


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_robot_use_apply",
    **ROBOT,
    vol.Optional("leave", default=False): bool,
    vol.Optional("undo", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_robot_use_apply(hass: HomeAssistant, connection, msg) -> None:
    """Apply the slider's level to the earlier room runs, leave them as they are, or undo the last apply. Their points
    go out and back in by it, one step after a backup (the owner, 2026-12-11: kept, the owner's to press); Undo is the
    level before it, applied the same way."""
    if not msg.get("leave") and not msg.get("undo") and _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    robot = vs.data.setdefault("robot", {})
    level = vu.level_of(vs)
    if msg.get("leave"):
        robot["level_left"] = level
        await vs.async_save()
        connection.send_result(msg["id"], await _robot_status(hass, vs, False))
        return
    dom = hass.data.get(DOMAIN, {})
    cal, fab = dom.get(DATA_CALIBRATION), dom.get(DATA_FABRIC)
    was = robot.get("applied") if msg.get("undo") else None
    target = (was.get("from") if was.get("from") in vu.LEVELS else vu._FROM_USE.get(was.get("from"))) \
        if isinstance(was, dict) else level
    from .const import CALIBRATION_STORE_KEY  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    eng = vr.engine(hass, vs)
    try:
        if not cal:
            raise vr.RunRefused("not_ready", "PadSpan is still loading")
        if eng.running:
            raise vr.RunRefused("busy", "Stop the run first")
        if target not in vu.LEVELS:
            raise vr.RunRefused("no_use", "Set how much the robovac adds to calibration first")
        backup_id = await _auto_backup(hass, "Before the robovac's points were used another way", [CALIBRATION_STORE_KEY],
                                       slot="robot_run", slot_keep=3)
        if not backup_id:
            raise vr.RunRefused("backup_failed", "Calibration could not be backed up, so nothing was changed")
        # The engine's lock (review, 2026-11-27): an Undo pressed meanwhile waits, then takes out exactly the
        # points this put back; and a run started during the backup is refused here, not interleaved.
        async with eng._writing:
            if eng.running or eng._starting:
                raise vr.RunRefused("busy", "Stop the run first")
            from .robot_beacon import clean_owners  # noqa: PLC0415
            from .fabric_refresh import innermost_on  # noqa: PLC0415
            done = await vu.async_apply(cal, (vs.data.get("runs") or []) + clean_owners(hass),
                                        fab.rooms_flat() if fab else {}, target, vr.TAG_Z_M, vr.DWELL_S, innermost_on(hass))
            robot["applied"] = None if msg.get("undo") else {"from": _level_left(robot), "to": target, "backup_id": backup_id, **done}
            robot["level"] = robot["level_left"] = target
            await vs.async_save()
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], {**await _robot_status(hass, vs, False), "done": done})


_FINDINGS_KEPT = "vacuum_findings_kept"     # (what they were worked out from, the findings)


@websocket_api.websocket_command({"type": "padspan_ha/vacuum_findings", vol.Optional("card"): bool, **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_findings(hass: HomeAssistant, connection, msg) -> None:
    """Receivers the robot runs' points say are placed wrongly, and What the robot found (_found_now). Reads only;
    changes nothing. card: asked by the robot card, which counts each group shown (once a day).

    Off the event loop, and kept until the robot points, the Beacon records, the receivers' places, the walls or
    the rooms change: a big house after many runs is seconds of arithmetic."""
    if _refused(hass, connection, msg):
        return
    await _load_calibration(hass)
    dom = hass.data.get(DOMAIN, {})
    if not dom.get(DATA_CALIBRATION) or not dom.get(DATA_MODEL):
        connection.send_error(msg["id"], *store_refusal(hass, DATA_CALIBRATION, DATA_MODEL))
        return
    vs = await _store(hass, msg)
    out = await _found_now(hass, vs)
    found = out.get("found") or []
    if found and msg.get("card"):
        _count_shown(hass, {f["group"] for f in found})
    connection.send_result(msg["id"], out)


async def _load_calibration(hass: HomeAssistant) -> None:
    """Calibration, when no load has put it in hass.data yet, loaded now by the one loader (calibration_store
    .async_get_store; one in the start's first seconds is waited for): after the start's own load failed, one more
    load may read it, so a command refuses only once that fails too, and then says to restart Home Assistant
    (store_refusal). Calibration is only loaded here: nothing in it is changed, and the robovac is not asked."""
    if hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION) is not None:
        return
    from .calibration_store import async_get_store  # noqa: PLC0415
    try:
        await async_get_store(hass)
    except Exception:  # noqa: BLE001 - the refusal that follows says it (store_refusal)
        _quiet_error("ws_vacuum:calibration_load")


def found_on(vs: vi.VacuumStore) -> bool:
    """What the robot found is worked out while the Beacon improvement program is on (off on every install until an
    administrator turns it on): its readings and tracks are what it learns from. A linked robot alone changes nothing
    on its card."""
    beacon = (vs.data.get("robot") or {}).get("beacon")
    return bool(isinstance(beacon, dict) and beacon.get("on") is True)


def _found_state(vs: vi.VacuumStore) -> dict:
    robot = vs.data.setdefault("robot", {"url": ""})
    st = robot.get("found")
    if not isinstance(st, dict):
        st = robot["found"] = {}
    for k in ("ignored", "later", "done"):
        if not isinstance(st.get(k), dict):
            st[k] = {}
    return st


async def _found_now(hass: HomeAssistant, vs: vi.VacuumStore) -> dict:
    """find_mistakes' answer, and (while found_on) "found": the findings neither Ignored, answered nor put off,
    and "done": the ones answered or applied, newest first, each with its Undo when it changed the map."""
    from . import vacuum_findings as vf  # noqa: PLC0415
    from . import robot_beacon_store as BS  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    cal, mdl, fab = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)
    cal_pts, pos, rooms = cal.list_points(), mdl.scanner_positions_m() or {}, fab.rooms_flat() if fab else {}
    on = found_on(vs)
    # And the stops kept in the runs' records, not in calibration (the slider, vacuum_use.py). A Beacon program
    # clean's points are its readings, which found() reads from the records while it is on: never twice.
    from .robot_beacon import clean_owners  # noqa: PLC0415
    cleans = {c["id"] for c in clean_owners(hass)} if on else set()
    pts = [p for p in cal_pts if vu.owner_of(p) not in cleans] + vu.stops_as_points(
        vs.data.get("runs") or [], {str(p.get("id")) for p in cal_pts}, cal_pts)
    records, barriers = [], []
    if on:
        records = await (await BS.store_for(hass)).async_records()
        barriers = mdl.rf_barriers_m() or []
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    inner = innermost_on(hass)     # rooms named as live positions name them (positioning_innermost_room)
    key = (await hass.async_add_executor_job(vf.cache_key, pts, pos, rooms), on,
           await hass.async_add_executor_job(vf.finding_key, pts, records, barriers), inner)
    kept = dom.get(_FINDINGS_KEPT)
    if kept and kept[0] == key:
        out = kept[1]
    elif on:
        out = await hass.async_add_executor_job(vf.found, pts, pos, rooms, records, barriers, cal_pts, inner)
    else:
        out = await hass.async_add_executor_job(vf.find_mistakes, pts, pos, rooms, inner)
    dom[_FINDINGS_KEPT] = (key, out)
    # The receivers and suspected points are the Cleanup card's (cleanup.one_check): one check, every card.
    from . import cleanup as cu  # noqa: PLC0415
    out = await cu.one_check(hass, vs, out)
    st = _found_state(vs)
    now = time.time()
    hide = set(st["ignored"]) | set(st["done"]) | {k for k, v in st["later"].items()
                                                   if isinstance(v, (int, float)) and now - v < _LATER_S}
    done = sorted(({"id": k, **{x: v.get(x) for x in ("kind", "group", "answer", "action", "ts", "label")},
                    "undo": bool(v.get("undo"))} for k, v in st["done"].items() if isinstance(v, dict)),
                  key=lambda d: -(d.get("ts") or 0))[:_DONE_SHOWN]
    return {**out, "found": [f for f in out.get("found") or [] if f["id"] not in hide] if on else [],
            "done": done if on else [], "found_on": on}


_LATER_S = 7 * 86400.0     # "Not sure, ask later": asked again after a week
_DONE_SHOWN = 10
_ACTIONS = ("ignore", "later", "apply", "answer", "undo")


def _count_shown(hass: HomeAssistant, groups: set[str]) -> None:
    """Each group shown on the robot card, at most once a day (one literal per word: robot_found:<word>)."""
    if "placement" in groups:
        vi.count_event_daily(hass, "robot_found:placement_shown")
    if "operation" in groups:
        vi.count_event_daily(hass, "robot_found:operation_shown")
    if "mapping" in groups:
        vi.count_event_daily(hass, "robot_found:mapping_shown")
    if "calibration" in groups:
        vi.count_event_daily(hass, "robot_found:calibration_shown")
    if "doors" in groups:
        vi.count_event_daily(hass, "robot_found:doors_shown")


def _count_ignored(hass: HomeAssistant, group: str) -> None:
    if group == "placement":
        vi.count_event(hass, "robot_found:placement_ignored")
    elif group == "operation":
        vi.count_event(hass, "robot_found:operation_ignored")
    elif group == "mapping":
        vi.count_event(hass, "robot_found:mapping_ignored")
    elif group == "calibration":
        vi.count_event(hass, "robot_found:calibration_ignored")
    elif group == "doors":
        vi.count_event(hass, "robot_found:doors_ignored")


def _count_answer(hass: HomeAssistant, answer: str) -> None:
    if answer == "door_open":
        vi.count_event(hass, "robot_found:answer_door_open")
    elif answer == "door_closed":
        vi.count_event(hass, "robot_found:answer_door_closed")
    elif answer == "open_space":
        vi.count_event(hass, "robot_found:answer_open_space")
    elif answer == "merge":
        vi.count_event(hass, "robot_found:answer_merge")
    elif answer == "wall":
        vi.count_event(hass, "robot_found:answer_wall")
    elif answer == "later":
        vi.count_event(hass, "robot_found:answer_later")


@websocket_api.websocket_command({
    "type": "padspan_ha/vacuum_found_act",
    **ROBOT,
    vol.Required("finding_id"): id_text,        # never "id": that is the websocket message's own number
    vol.Required("action"): vol.In(_ACTIONS),
    vol.Optional("answer"): vol.In(("door_open", "door_closed", "open_space", "merge", "wall", "later")),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_vacuum_found_act(hass: HomeAssistant, connection, msg) -> None:
    """One finding of What the robot found: Ignore it, put it off (later), answer its door question, Apply its
    receiver's place, or Undo what an answer or Apply changed. Only walls (rf_barriers_m) and a receiver's place are
    ever changed, the fabric backed up first; calibration never. Nothing happens unasked."""
    if _refused(hass, connection, msg):
        return
    from . import cleanup as cu  # noqa: PLC0415
    from . import vacuum_findings as vf  # noqa: PLC0415
    from .const import FABRIC_STORE_KEY  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    await _load_calibration(hass)
    dom = hass.data.get(DOMAIN, {})
    mdl, fab = dom.get(DATA_MODEL), dom.get(DATA_FABRIC)
    vs = await _store(hass, msg)
    st = _found_state(vs)
    fid, action = msg["finding_id"], msg["action"]
    try:
        if not mdl or not dom.get(DATA_CALIBRATION):
            raise vr.RunRefused(*store_refusal(hass, DATA_MODEL, DATA_CALIBRATION))
        if action == "undo":
            rec = st["done"].get(fid)
            if not isinstance(rec, dict):
                raise vr.RunRefused("not_found", "That finding is no longer listed")
            und = rec.get("undo") or {}
            # A later answer (done is kept in the order they were made) that changed the same walls was made on top
            # of this one: undoing this first would put back walls that one had already cut, overlapping it, and
            # leave it listed. That one is undone first.
            mine = set(und.get("added") or ()) | {str(b.get("id")) for b in und.get("before") or ()}
            done_ids = list(st["done"])
            for k in done_ids[done_ids.index(fid) + 1:]:
                ou = st["done"][k].get("undo") if isinstance(st["done"][k], dict) else None
                if isinstance(ou, dict) and mine & (set(ou.get("added") or ())
                                                    | {str(b.get("id")) for b in ou.get("before") or ()}):
                    raise vr.RunRefused("undo_later_first", "A later answer changed the same wall: undo that one first")
            if und and not await _auto_backup(hass, "Before a robovac finding was undone", [FABRIC_STORE_KEY],
                                              slot="robot_found", slot_keep=3):
                raise vr.RunRefused("backup_failed", "The map could not be backed up, so nothing was changed")
            for bid in und.get("added") or ():
                await mdl.async_remove_rf_barrier_m(bid)
            for b in und.get("before") or ():
                await mdl.async_set_rf_barrier_m(b)
            sc = und.get("scanner")
            if isinstance(sc, dict) and sc.get("source") and isinstance(sc.get("from"), dict):
                p = sc["from"]
                await mdl.async_set_scanner_position_m(sc["source"], p["x_m"], p["y_m"], p.get("z_m", 2.4),
                                                       p.get("floor_id"))
            st["done"].pop(fid, None)
            await vs.async_save()
            if rec.get("group") == "placement":
                vi.count_event(hass, "robot_found:placement_undone")
            elif rec.get("group") == "doors":
                vi.count_event(hass, "robot_found:doors_undone")
            connection.send_result(msg["id"], await _found_now(hass, vs))
            return
        now_out = await _found_now(hass, vs)
        f = next((x for x in now_out.get("found") or [] if x["id"] == fid), None)
        if f is None:
            raise vr.RunRefused("not_found", "That finding is no longer listed")
        if fid.startswith("cu_"):       # the Cleanup card's own: one answer for every card
            if action == "ignore" and f["group"] == "placement":
                await cu.async_radio_act(hass, f["source"], "right")
            elif action == "ignore":
                await cu.async_act(hass, fid[len("cu_"):], "keep")
            elif action == "apply" and f.get("kind") == "moved":
                await cu.async_radio_act(hass, f["source"], "move")
                vi.count_event(hass, "robot_found:placement_applied")
            else:
                raise vr.RunRefused("no_apply", "Only a receiver's place can be applied from here")
            if action == "ignore":
                _count_ignored(hass, f["group"])
        elif action == "ignore":
            st["ignored"][fid] = time.time()
            _count_ignored(hass, f["group"])
        elif action == "later" or (action == "answer" and msg.get("answer") == "later"):
            st["later"][fid] = time.time()
            _count_answer(hass, "later")
        elif action == "apply":
            raise vr.RunRefused("no_apply", "Only a receiver's place can be applied from here")
        else:                                   # answer
            ans = msg.get("answer")
            if f.get("group") != "doors" or ans not in vf.ANSWERS:
                raise vr.RunRefused("no_answer", "Only a door or an opening is answered here")
            plan = vf.plan_answer(f, ans, mdl.rf_barriers_m() or [], fab.rooms_flat() if fab else {})
            undo: dict = {}
            if plan["set"] or plan["remove"]:
                if not await _auto_backup(hass, "Before a robovac finding changed the walls", [FABRIC_STORE_KEY],
                                          slot="robot_found", slot_keep=3):
                    raise vr.RunRefused("backup_failed", "The map could not be backed up, so nothing was changed")
                added = []
                for b in plan["set"]:
                    stored = await mdl.async_set_rf_barrier_m(b)
                    if stored is not None and not b.get("id"):
                        added.append(stored["id"])
                for bid in plan["remove"]:
                    await mdl.async_remove_rf_barrier_m(bid)
                undo = {"added": added, "before": plan["before"]}
                vi.count_event(hass, "robot_found:doors_applied")
            st["done"][fid] = {"kind": f["kind"], "group": f["group"], "action": "answer", "answer": ans,
                               "ts": time.time(), "label": " / ".join(f.get("rooms") or []), "undo": undo}
            _count_answer(hass, ans)
        await vs.async_save()
    except (vr.RunRefused, cu.CleanupRefused) as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], await _found_now(hass, vs))


@websocket_api.websocket_command({"type": "padspan_ha/robot_wifi_readings", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_wifi_readings(hass: HomeAssistant, connection, msg) -> None:
    """The robot's Wi-Fi at each room location run spot and while it cleans, for other integrations (version 1)."""
    if _refused(hass, connection, msg):
        return
    connection.send_result(msg["id"], vr.robot_wifi_snapshot(hass, await _store(hass, msg)))


HANDLERS = (
    ws_vacuum_import_preview, ws_vacuum_import_commit, ws_vacuum_status, ws_vacuum_link_set,
    ws_vacuum_cal_pending_list, ws_vacuum_cal_pending_accept, ws_vacuum_cal_pending_reject,
    ws_vacuum_robot_status, ws_vacuum_robot_set, ws_vacuum_robot_control,
    ws_vacuum_run_start, ws_vacuum_run_stop, ws_vacuum_run_undo, ws_vacuum_run_confirm,
    ws_vacuum_findings, ws_vacuum_found_act, ws_robot_wifi_readings, ws_vacuum_robot_level_set,
    ws_vacuum_robot_use_apply, ws_vacuum_robot_start_mode_set, ws_vacuum_robot_home_set,
)
