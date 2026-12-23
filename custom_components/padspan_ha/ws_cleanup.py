# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The Cleanup card's commands (cleanup.py; the robot's card and Calibration), administrators only.

    padspan_ha/cleanup_get        {force?}            suspected bad points and receivers, the LiDAR walks, the last changes
    padspan_ha/cleanup_preview    {point, action}     what a change does, before anything is written
    padspan_ha/cleanup_act        {point, action}     keep, less, move or delete one point, or delete a LiDAR walk (each
                                                      with a backup, an Undo)
    padspan_ha/cleanup_radio_act  {source, action}    move, aside or right for one receiver
    padspan_ha/cleanup_undo       {undo}              one change put back exactly

A change needs the Robot vacuum add-on (the evidence is the robot's), but a LiDAR walk's removal; reading the list and
every Undo never does.
Every refusal is a closed code (cleanup.CleanupRefused).
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import cleanup as cu
from . import vacuum_import as vi
from .lidar_walk import WALK_ID_PREFIX
from .ws_common import id_text

CODES = ("not_ready", "not_listed", "bad_action", "no_place", "no_date", "backup_failed", "not_found", "undone",
         "addon_required")


def _gate(hass: HomeAssistant) -> None:
    if not vi.licensed(hass):
        raise cu.CleanupRefused("addon_required", vi.ADDON_MESSAGE)


async def _answer(connection, msg, coro) -> None:
    try:
        out = await coro
    except cu.CleanupRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({"type": "padspan_ha/cleanup_get", vol.Optional("force", default=False): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cleanup_get(hass: HomeAssistant, connection, msg) -> None:
    """The Cleanup card's list: the receivers and the points its check suspects, and the changes made from it."""
    await _answer(connection, msg, cu.async_check(hass, force=msg["force"]))


@websocket_api.websocket_command({"type": "padspan_ha/cleanup_preview", vol.Optional("point"): id_text,
                                  vol.Optional("source"): id_text,
                                  vol.Optional("action", default="move"): vol.In(("less", "move", "delete"))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cleanup_preview(hass: HomeAssistant, connection, msg) -> None:
    """What a change on the Cleanup card would do, before it is made: to a listed point, or to a receiver (source)."""
    await _answer(connection, msg, cu.async_preview(hass, msg["point"], msg["action"]) if msg.get("point")
                  else cu.async_radio_preview(hass, msg.get("source") or ""))


@websocket_api.websocket_command({"type": "padspan_ha/cleanup_act", vol.Required("point"): id_text,
                                  vol.Required("action"): vol.In(cu.ACTIONS)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cleanup_act(hass: HomeAssistant, connection, msg) -> None:
    """Keep, count less, move or delete a listed point, calibration backed up first."""
    async def go():
        # A LiDAR walk's removal needs no add-on: its points are the owner's walk, not the robot's evidence.
        if msg["action"] != "keep" and not msg["point"].startswith(WALK_ID_PREFIX):
            _gate(hass)
        return await cu.async_act(hass, msg["point"], msg["action"])
    await _answer(connection, msg, go())


@websocket_api.websocket_command({"type": "padspan_ha/cleanup_radio_act", vol.Required("source"): id_text,
                                  vol.Required("action"): vol.In(cu.RADIO_ACTIONS)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cleanup_radio_act(hass: HomeAssistant, connection, msg) -> None:
    """A listed receiver: move it where its signal fits, set its older readings aside, or say it is placed right."""
    async def go():
        if msg["action"] != "right":
            _gate(hass)
        return await cu.async_radio_act(hass, msg["source"], msg["action"])
    await _answer(connection, msg, go())


@websocket_api.websocket_command({"type": "padspan_ha/cleanup_undo", vol.Required("undo"): id_text})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cleanup_undo(hass: HomeAssistant, connection, msg) -> None:
    """Put back one change made on the Cleanup card, exactly as it was."""
    await _answer(connection, msg, cu.async_undo(hass, msg["undo"]))


WS_COMMANDS = (ws_cleanup_get, ws_cleanup_preview, ws_cleanup_act, ws_cleanup_radio_act, ws_cleanup_undo)
