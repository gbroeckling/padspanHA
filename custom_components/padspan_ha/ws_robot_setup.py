# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Setting a robot up without its maker's app (robot_driver_plan §15, WP14's backend; the owner, 2026-11-27: "I need
most of this to work without the mova app").

    padspan_ha/robot_setup {action: "map"}
        Map this floor: the robot's own fast mapping, from its dock only, charging there, with 40 % or more
        (robot_dreame.DreameDriver.start_mapping). Its progress, and then whether its map was saved, are in
        vacuum_robot_status's driver.setup. Marked as PadSpan's mapping run first (robot_beacon.note_mapping), so
        the Beacon improvement program, where it is on, takes its 90 s readings on the way (the owner, 2026-11-30); a
        press refused takes the mark back.
    padspan_ha/robot_setup {action: "names", names: [{segment_id, name}], splits: [segment_id], merges: [[segment_id]]}
        Name the robot's saved rooms from driver.setup.names (each of its rooms matched to PadSpan's by the floor they
        share, robot_names.py), reviewed: first splitting each room in splits along PadSpan's wall and merging each
        group in merges, as the owner chose, then naming them (robot_dreame.DreameDriver.rename_segments). Named, its
        map is backed up on the robot (backup_map; the owner approved it, 2026-11-30): a backup that fails is
        counted, and the names stand. A robot running Valetudo at its address too, from the status's own setup block
        (robot_valetudo_names.py; brief 2026-12-05 item 2): each split, join and name only where its Valetudo has
        it, and no backup (Valetudo keeps none; the card says how to undo first).
    padspan_ha/robot_setup {action: "backup"}
        Back the robot's saved map up on the robot now (robot_dreame.DreameDriver.backup_map): the map lined up with
        the floor only.
    padspan_ha/robot_setup {action: "restore", index: n}
        Put the map lined up with the floor back from the copy the card offered (its recovery index;
        robot_dreame.DreameDriver.restore_map), with the robot on its dock or idle: the first thing offered when the
        robot shows another map, before lining a new one up again (the owner, 2026-11-30).

    padspan_ha/robot_setup {action: "lineup"}
        Line the robot's saved map up with the floor (robot_lineup.async_lineup; the owner, 2026-11-30): the import
        preview's fit tried on every floor that has rooms, linked when sure (recorded, so it can be undone), else
        shown on the card for a press. Only a saved map: a map made again every run waits for Map this floor.
    padspan_ha/robot_setup {action: "link"}
        Link the line-up the card shows (robot_lineup.async_link).
    padspan_ha/robot_setup {action: "make_floor", floor_id?}
        No floor has rooms yet: make a floor from the robot's saved map, its rooms with it (robot_lineup.
        async_make_floor); floor_id, one of Home Assistant's floors with no plan and no room, where there are several.
    padspan_ha/robot_setup {action: "undo"}
        Undo an automatic line-up: the link it replaced back, or none (robot_lineup.async_undo).

Map this floor, pressed, also marks the run as PadSpan's own mapping run on the vacuum store (vs._mapping_run, with
the saved map the robot showed then): while it maps, the store's tick lines the robot's new map up from its dock
(vacuum_import.VacuumStore.async_tick), so its place, the walker and the Beacon program's readings stay in the house's
frame, and once its map is saved on its dock the line-up runs with no press (robot_lineup.async_after_mapping). A
press refused leaves no mark.

An administrator's, behind the Robot vacuum add-on (gate first), and never while a room location run goes. Each step
only where the robot's driver has it (_has_step): naming its rooms on the Dreame family and Valetudo at its address,
the rest on the Dreame family; any other robot answers not_supported. The
answer is vacuum_robot_status's, as vacuum_robot_set's is (a line-up's with what it did, "done"). It lives here, not
in ws_vacuum, so that module keeps its commands (tests/test_vacuum_import.py counts them).
"""

from __future__ import annotations

import time

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import robot_beacon as rb
from . import robot_lineup as rl
from . import robot_mark as RM
from . import vacuum_run as vr
from . import ws_vacuum as wsv
from .robot_fleet import ROBOT, robot_known
from .util import AddressRefused
from .ws_common import _text_up_to, id_text

ACTIONS = ("map", "names", "backup", "restore", "lineup", "link", "make_floor", "undo")
_SEGMENT = vol.All(vol.Coerce(str), _text_up_to(40, "a room id"), vol.Length(min=1))


def _has_step(drv, action: str) -> bool:
    """The robot's driver has that step: naming its rooms where it names them (rename_segments: the Dreame family,
    Valetudo at its address, which says per change what its Valetudo can do); every other step where it maps the floor
    (start_mapping: the Dreame family)."""
    return hasattr(drv, "rename_segments" if action == "names" else "start_mapping")


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_setup",
    **ROBOT,
    vol.Required("action"): vol.In(ACTIONS),
    vol.Optional("names"): vol.All([vol.Schema({
        vol.Required("segment_id"): _SEGMENT,
        vol.Required("name"): vol.All(_text_up_to(40, "a room name"), vol.Length(min=1)),
    })], vol.Length(max=60)),
    vol.Optional("splits"): vol.All([_SEGMENT], vol.Length(max=30)),
    vol.Optional("merges"): vol.All([vol.All([_SEGMENT], vol.Length(min=2, max=30))], vol.Length(max=30)),
    vol.Optional("index"): vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
    vol.Optional("floor_id"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_setup(hass: HomeAssistant, connection, msg) -> None:
    """One setup step on the robot picked in Home Assistant: map this floor, line its saved map up with the floor (or
    link, undo, make the floor from it), name its rooms, back its map up or restore it; on a robot running Valetudo
    at its address, naming its rooms."""
    if wsv._refused(hass, connection, msg):
        return
    vs = await wsv._store(hass, msg)
    drv = vr.driver_for(hass, vs)
    done = None
    try:
        if not _has_step(drv, msg["action"]):
            raise vr.RobotError("not_supported", "This robovac has no such setup step through PadSpan")
        drv.ready()
        eng = vr.engine(hass, vs)
        if eng.running or eng._starting:
            raise vr.RunRefused("busy", "Stop the run first")
        if msg["action"] == "map":
            # What it shows before its run: the saved map and the dock's pose, so its new saved map, and whether its
            # run made a new frame, can be told after it (robot_lineup.async_after_mapping).
            before = {"saved_before": drv.saved_map_id(), "pose_before": drv.charger_pose()}
            marked = rb.note_mapping(hass, vs)
            try:
                await drv.start_mapping(context=connection.context(msg))
            except (vr.RunRefused, vr.RobotError):
                if marked is not None and RM.mark(vs) is marked:
                    RM.end(vs)                            # refused: the mark it set, left for no later clean to take
                vs._mapping_run = None
                raise
            vs._mapping_run = {"at": time.time(), **before}
        elif msg["action"] == "lineup":
            done = await rl.async_lineup(hass, vs, drv)
        elif msg["action"] == "link":
            done = await rl.async_link(hass, vs, drv)
        elif msg["action"] == "make_floor":
            done = await rl.async_make_floor(hass, vs, drv, msg.get("floor_id"))
        elif msg["action"] == "undo":
            done = await rl.async_undo(hass, vs, drv)
        elif msg["action"] == "backup":
            await drv.backup_map(context=connection.context(msg))
        elif msg["action"] == "restore":
            if msg.get("index") is None:
                raise vr.RunRefused("invalid", "Pick the copy of the map to restore")
            await drv.restore_map(msg.get("index"), context=connection.context(msg))
        else:
            await drv.rename_segments(msg.get("names") or [], splits=msg.get("splits") or [],
                                      merges=msg.get("merges") or [], context=connection.context(msg))
            if hasattr(drv, "backup_map"):           # Valetudo keeps no backup of its map
                try:
                    await drv.backup_map(context=connection.context(msg))
                except (vr.RunRefused, vr.RobotError):
                    pass                 # counted by the driver (backup_failed) where it was sent; the names stand
    except (vr.RunRefused, vr.RobotError) as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    except AddressRefused as exc:                # a robot at an address PadSpan does not reach (ws_vacuum's words)
        connection.send_error(msg["id"], "address_refused", str(exc))
        return
    out = await wsv._robot_status(hass, vs, False)
    if done is not None:
        out["done"] = done                   # what the line-up did (linked, suggested and why), for the card's words
    connection.send_result(msg["id"], out)


WS_COMMANDS = (ws_robot_setup,)
