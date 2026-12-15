# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The robot's rooms tied to the house's areas in Home Assistant, from the robot's card (brief 2026-12-05 item 3; the
owner, 2026-12-06: "PadSpan writes HA's vacuum area mapping itself, but only after the owner confirms what PadSpan
proposes").

A robot through Home Assistant that has its own room cleaning (CLEAN_AREA: roborock, ecovacs, matter with maps, mqtt
(Valetudo 2026.05 on), electrolux, template; robot_ha.HaVacuumDriver.can_areas) cleans an area only through the rooms
of its own the owner tied to it there: its registry entry's options["vacuum"]["area_mapping"], {area id: [segment
ids]}, read by vacuum.clean_area (core vacuum/services.py _async_clean_area). PadSpan's room buttons and the preset
editor offer only the areas that mapping covers (robot_presets.area_rooms).

    status_block(hass, drv, lk, rooms_flat)
        vacuum_robot_status's "area_map", on a read with the rooms: {"ties": robot_presets.area_ties}, the ties PadSpan
        proposes for the robot's rooms in Home Assistant (robot_ha.ha_segments) that no area has yet, by name, else by
        the room its linked map matched it to (robot_presets.segment_rooms). Reads only; the robot's rooms as last
        read, asked again at most every robot_ha.SEGMENTS_EVERY_S (HaVacuumDriver.area_segments).
    padspan_ha/robot_area_map {ties: [{segment_id, area_id}], confirm: true}
        Writes the ties the card showed, as the owner ticked and confirmed them, the way Home Assistant's own mapping
        dialog saves (frontend dialog-vacuum-segment-mapping.ts and ha-more-info-view-vacuum-segment-mapping.ts
        _save: the entry's vacuum options kept, area_mapping and last_seen_segments set, sent as
        config/entity_registry/update with options_domain "vacuum", which is entity_registry.
        async_update_entity_options): every tie already there kept as it is (robot_presets.add_ties), and the
        robot's rooms, read now, as last_seen_segments where none is kept yet, so the integration's check of its rooms
        against them (its segments_changed repair, core vacuum/entity.py) starts from what the owner saw, as after
        Home Assistant's own dialog. One kept already is left as it is (review 2026-12-06): where the robot's rooms
        have changed since, Home Assistant's repair says so, and only its own dialog shows the owner every tie it
        holds; a new one would clear that repair unseen. Refused, nothing written: not_confirmed without the card's
        confirm;
        rooms_changed when a tie is not one PadSpan proposes now (the robot's rooms, the areas or the mapping changed
        since the card was drawn); not_supported for a robot PadSpan proposes no ties for (proposes: Dreame through
        Tasshack, Valetudo at its address, a robot without CLEAN_AREA: never touched); ha_refused when Home Assistant
        gives no rooms or no registry entry for it.

An administrator's, behind the Robot vacuum add-on, for the robot the request names (robot_fleet.py). The answer is
vacuum_robot_status's with the rooms, as the card reads it.
"""

from __future__ import annotations

from collections.abc import Mapping

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import robot_presets as rp
from . import vacuum_run as vr
from . import ws_robot_atlas as wra
from . import ws_vacuum as wsv
from .robot_fleet import ROBOT, robot_known
from .ws_common import id_text

OPTIONS_DOMAIN = "vacuum"        # the registry entry's options for Home Assistant's vacuum (core vacuum/const.py DOMAIN)
TIES_MAX = 100                   # ties in one press


def proposes(drv) -> bool:
    """A robot whose rooms PadSpan proposes ties for: one cleaning Home Assistant's areas (can_areas), never the Dreame
    family. Tasshack's dreame_vacuum has CLEAN_AREA too (the owner's P10, read Dec 6), and a Dreame robot with no rooms
    of its own and no link yet takes the areas' way for its presets; its rooms are named, split and merged by its card's
    Set up instead (robot_dreame.py), which a tie written here would go stale under, so its card stays as it is."""
    return bool(drv.can_areas()) and getattr(drv, "kind", "") != "dreame"


def _matched(drv, lk: dict | None, segs: list[dict], rooms_flat: dict) -> dict[str, str]:
    """{segment id: PadSpan room} where the robot's linked map says which room each of its rooms is (link.room_match,
    under the name the robot gives it now; robot_presets.segment_rooms), on a link that is this robot's. {} else."""
    mine = getattr(drv, "_mine", None)
    if not (callable(mine) and mine(lk) and rp.link_floor(lk)):
        return {}
    got = rp.segment_rooms(segs, lk, rooms_flat, drv.segment_key, same_map=drv.links_map_now(lk))
    return {s["id"]: s["room"] for s in got if s.get("room")}


async def _proposed(drv, lk: dict | None, rooms_flat: dict, *, kept: bool) -> tuple[list[dict] | None, list[dict]]:
    """The robot's rooms in Home Assistant (None: none given) and the ties PadSpan proposes for them now. kept: the
    robot's rooms as last read, for the card's reads (HaVacuumDriver.area_segments); else read now."""
    segs = await drv.area_segments(kept=kept)
    if not segs:
        return segs, []
    return segs, rp.area_ties(segs, drv.areas(), drv.area_mapping(), _matched(drv, lk, segs, rooms_flat))


async def status_block(hass: HomeAssistant, drv, lk: dict | None, rooms_flat: dict) -> dict | None:
    """vacuum_robot_status's "area_map" for a robot that cleans Home Assistant's areas: {"ties": [...]}; None for one
    PadSpan proposes no ties for (proposes). Reads only."""
    if not proposes(drv):
        return None
    _segs, ties = await _proposed(drv, lk, rooms_flat, kept=True)
    if ties:
        drv.count_daily("area_map_offered")
    return {"ties": ties}


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_area_map",
    **ROBOT,
    vol.Required("ties"): vol.All([vol.Schema({
        vol.Required("segment_id"): vol.All(id_text, vol.Length(min=1)),
        vol.Required("area_id"): vol.All(id_text, vol.Length(min=1)),
    })], vol.Length(min=1, max=TIES_MAX)),
    vol.Optional("confirm", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_area_map(hass: HomeAssistant, connection, msg) -> None:
    """Tie the robot's rooms to the areas the card proposed, in Home Assistant, on the owner's confirm only."""
    if wsv._refused(hass, connection, msg):
        return
    vs = await wsv._store(hass, msg)
    drv = vr.driver_for(hass, vs)
    try:
        if not proposes(drv):
            raise vr.RobotError("not_supported", "This robovac doesn't clean rooms through Home Assistant's areas")
        # Never written without the owner's confirm on the card (the owner, 2026-12-06).
        if msg.get("confirm") is not True:
            raise vr.RunRefused("not_confirmed", "Tying the robovac's rooms to your areas needs the card's confirm first")
        segs, proposed = await _proposed(drv, wra._link(vs), wra._rooms_flat(hass), kept=False)
        if not segs:
            raise vr.RobotError("ha_refused", "Home Assistant gives no rooms for this robovac")
        want = list(dict.fromkeys((str(t["segment_id"]), str(t["area_id"])) for t in msg["ties"]))
        if not set(want) <= {(t["segment_id"], t["area_id"]) for t in proposed}:
            raise vr.RunRefused("rooms_changed", "The robovac's rooms or your areas have changed since the card showed "
                                                 "them: check the list again")
        # Nothing awaited from the read above to the write: the registry entry is the one just read.
        ents = er.async_get(hass)
        entry = ents.async_get(drv.entity_id)
        if entry is None:
            raise vr.RobotError("ha_refused", "Home Assistant has no registry entry for this robovac")
        opts = (getattr(entry, "options", None) or {}).get(OPTIONS_DOMAIN) or {}
        try:
            if not isinstance(opts, Mapping):
                raise ValueError("vacuum options of a shape not known")
            mapping = rp.add_ties(opts.get("area_mapping"), want)
        except ValueError as exc:
            raise vr.RunRefused("rooms_changed", "The robovac's rooms in Home Assistant are kept in a way PadSpan "
                                                 "doesn't know: tie them in Home Assistant") from exc
        new = {**opts, "area_mapping": mapping}
        # A robot whose rooms have changed since they were last tied keeps Home Assistant's repair (review 2026-12-06):
        # the last_seen_segments there are left as they are, for its own dialog to show every tie.
        if new.get("last_seen_segments") is None:
            new["last_seen_segments"] = segs
        ents.async_update_entity_options(drv.entity_id, OPTIONS_DOMAIN, new)
        drv.count("area_map_written")
    except (vr.RunRefused, vr.RobotError) as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    wra.forget(hass, msg.get("robot"))       # the Atlas's room buttons are the new ones at its next read
    connection.send_result(msg["id"], await wsv._robot_status(hass, vs, True))


WS_COMMANDS = (ws_robot_area_map,)
