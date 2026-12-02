# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Tightening's commands (robot_tighten.py; the robot card's "Tighten PadSpan's guesses" block), administrators only.

    padspan_ha/robot_tighten_status    {}                     both switches, the rooms, the versions, the effect
    padspan_ha/robot_tighten_set       {tighten?, room_floor?} the switches; only turning the corrections on needs
                                                              the add-on
    padspan_ha/robot_tighten_undo      {}                     both off and every correction archived; never refused
    padspan_ha/robot_tighten_rollback  {}                     the batch before back in use; never refused for the
                                                              add-on (the safe direction)

Each answers the status (robot_tighten.async_status). Refusals are closed codes: addon_required, not_ready,
nothing_to_roll_back. Nothing here writes calibration.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DATA_FABRIC, DOMAIN
from . import robot_tighten as RT
from . import vacuum_import as vi
from . import vacuum_run as vr
from .quiet_errors import note as _quiet_error
from .robot_fleet import ROBOT, robot_known

NOT_READY = "PadSpan is still loading"


async def _vs(hass: HomeAssistant, msg: dict | None = None) -> vi.VacuumStore:
    from .ws_vacuum import _store  # noqa: PLC0415 — ws_vacuum imports a lot
    return await _store(hass, msg)


def _ready(hass: HomeAssistant) -> None:
    if hass.data.get(DOMAIN, {}).get(DATA_FABRIC) is None:
        raise vr.RunRefused("not_ready", NOT_READY)


async def _answer(hass: HomeAssistant, connection, msg, vs) -> None:
    try:
        out = await RT.async_status(hass, vs)
    except Exception:  # noqa: BLE001 — the card shows the switches off, never a failure
        _quiet_error("ws_robot_tighten:status")
        out = RT.off_status()
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({"type": "padspan_ha/robot_tighten_status", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_tighten_status(hass: HomeAssistant, connection, msg) -> None:
    """What the corrections are and do: read only."""
    try:
        _ready(hass)
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    await _answer(hass, connection, msg, await _vs(hass, msg))


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_tighten_set",
    **ROBOT,
    vol.Optional("tighten"): bool,
    vol.Optional("room_floor"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_tighten_set(hass: HomeAssistant, connection, msg) -> None:
    """The two switches. Turning the corrections on needs the add-on; the room's floor is a Settings key anyone's
    administrator may set without it (Settings → Positioning Choices), so it is never refused here."""
    try:
        _ready(hass)
        changes = {k: msg[k] for k in ("tighten", "room_floor") if k in msg}
        if changes.get("tighten") and not vi.licensed(hass):
            raise vr.RunRefused("addon_required", vi.ADDON_MESSAGE)
        vs = await _vs(hass, msg)
        await RT.async_set(hass, vs, **changes)
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    await _answer(hass, connection, msg, vs)


@websocket_api.websocket_command({"type": "padspan_ha/robot_tighten_undo", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_tighten_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo: both switches off and every correction archived (kept, never deleted). Never refused for the add-on."""
    try:
        _ready(hass)
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    vs = await _vs(hass, msg)
    await RT.async_undo(hass, vs)
    await _answer(hass, connection, msg, vs)


@websocket_api.websocket_command({"type": "padspan_ha/robot_tighten_rollback", **ROBOT})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_tighten_rollback(hass: HomeAssistant, connection, msg) -> None:
    """The corrections before the active ones back in use. Never refused for the add-on."""
    try:
        _ready(hass)
        vs = await _vs(hass, msg)
        if not await RT.async_rollback(hass, vs):
            raise vr.RunRefused("nothing_to_roll_back", "There are no earlier corrections to go back to")
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    await _answer(hass, connection, msg, vs)


WS_COMMANDS = (ws_robot_tighten_status, ws_robot_tighten_set, ws_robot_tighten_undo, ws_robot_tighten_rollback)
