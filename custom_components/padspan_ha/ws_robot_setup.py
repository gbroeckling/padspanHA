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
        group in merges, as the owner chose, then naming them (robot_dreame.DreameDriver.rename_segments).

An administrator's, behind the Robot vacuum add-on (gate first), and never while a room location run goes. A robot
whose driver has no such step (one running Valetudo at its address, any other vacuum) answers not_supported. The
answer is vacuum_robot_status's, as vacuum_robot_set's is. It lives here, not in ws_vacuum, so that module keeps its
commands (tests/test_vacuum_import.py counts them).
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import robot_beacon as rb
from . import vacuum_run as vr
from . import ws_vacuum as wsv
from .ws_common import _text_up_to

ACTIONS = ("map", "names")
_SEGMENT = vol.All(vol.Coerce(str), _text_up_to(40, "a room id"), vol.Length(min=1))


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_setup",
    vol.Required("action"): vol.In(ACTIONS),
    vol.Optional("names"): vol.All([vol.Schema({
        vol.Required("segment_id"): _SEGMENT,
        vol.Required("name"): vol.All(_text_up_to(40, "a room name"), vol.Length(min=1)),
    })], vol.Length(max=60)),
    vol.Optional("splits"): vol.All([_SEGMENT], vol.Length(max=30)),
    vol.Optional("merges"): vol.All([vol.All([_SEGMENT], vol.Length(min=2, max=30))], vol.Length(max=30)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_setup(hass: HomeAssistant, connection, msg) -> None:
    """One setup step on the robot picked in Home Assistant: map this floor, or name its rooms."""
    if wsv._refused(hass, connection, msg):
        return
    vs = await wsv._store(hass)
    drv = vr.driver_for(hass, vs)
    try:
        if not hasattr(drv, "start_mapping"):
            raise vr.RobotError("not_supported", "This robot has no setup steps through PadSpan")
        drv.ready()
        eng = vr.engine(hass, vs)
        if eng.running or eng._starting:
            raise vr.RunRefused("busy", "Stop the run first")
        if msg["action"] == "map":
            rb.note_mapping(hass, vs)
            try:
                await drv.start_mapping(context=connection.context(msg))
            except (vr.RunRefused, vr.RobotError):
                vs._beacon_mark = None
                raise
        else:
            await drv.rename_segments(msg.get("names") or [], splits=msg.get("splits") or [],
                                      merges=msg.get("merges") or [], context=connection.context(msg))
    except (vr.RunRefused, vr.RobotError) as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], await wsv._robot_status(hass, vs, False))


WS_COMMANDS = (ws_robot_setup,)
