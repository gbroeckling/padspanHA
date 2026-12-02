# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The house's robot vacuums, up to five (robot_fleet.py; the owner, 2026-12-01).

    robot_fleet         which robots the house has ({id, name}, robot 1 first) and how many it may have; any logged-in
                        user, as the Atlas's robot card is (its tabs and the round button's choice). choices: true
                        (an administrator's) adds Home Assistant's vacuums not yet one of them, to add.
    robot_fleet_add     add a robot: one of Home Assistant's vacuums (entity_id) or a robot running Valetudo at its
                        address (url). Behind the Robot vacuum add-on, as every robot feature is; one add-on covers
                        every robot. An administrator's.
    robot_fleet_remove  remove an added robot (never robot 1): its run ended, its files deleted. Never refused for the
                        add-on (taking something away never is). An administrator's.

Every other robot command takes an optional "robot" (robot_fleet.ROBOT); none is robot 1.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import robot_fleet as rf
from .ws_common import id_text
from .ws_vacuum import _refused


def _answer(hass: HomeAssistant, admin: bool, with_choices: bool) -> dict:
    out = {"max": rf.MAX_ROBOTS, "robots": rf.robots(hass)}
    if admin and with_choices:
        out["choices"] = rf.choices(hass)
    return out


def _is_admin(connection) -> bool:
    user = getattr(connection, "user", None)
    return bool(getattr(user, "is_admin", False))


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_fleet",
    vol.Optional("choices", default=False): bool,
})
@websocket_api.async_response
async def ws_robot_fleet(hass: HomeAssistant, connection, msg) -> None:
    """The house's robots, robot 1 first; choices (an administrator's): Home Assistant's vacuums to add."""
    await rf.first(hass)
    connection.send_result(msg["id"], _answer(hass, _is_admin(connection), msg.get("choices", False)))


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_fleet_add",
    vol.Optional("entity_id"): id_text,
    vol.Optional("url"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_fleet_add(hass: HomeAssistant, connection, msg) -> None:
    """Add a robot: one of Home Assistant's vacuums, or a Valetudo address. Its new entry ("robot") and the list."""
    if _refused(hass, connection, msg):
        return
    try:
        entry = await rf.async_add(hass, entity_id=msg.get("entity_id") or "", url=msg.get("url") or "")
    except rf.FleetRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], {"ok": True, "robot": entry, **_answer(hass, True, True)})


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_fleet_remove",
    vol.Required("robot"): vol.In(rf.ROBOT_IDS),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_robot_fleet_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove an added robot (robot 1 stays: unlinking it is its own card's). The list as it is then."""
    try:
        await rf.async_remove(hass, msg["robot"])
    except rf.FleetRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    except rf.UnknownRobot:
        connection.send_error(msg["id"], rf.UNKNOWN_CODE, rf.UNKNOWN_MESSAGE)
        return
    connection.send_result(msg["id"], {"ok": True, **_answer(hass, True, True)})


WS_COMMANDS = (ws_robot_fleet, ws_robot_fleet_add, ws_robot_fleet_remove)
