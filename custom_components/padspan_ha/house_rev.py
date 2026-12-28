# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
The house's revision: every open screen reads the house again when any device has saved it.

A screen read the 3D house, the plans and the rooms when it opened, and drew them until it was reloaded: a room scan's
furniture saved from the iPhone app at night was not on the wall screen until it was reloaded the next afternoon. Now
every save of what the screens draw the house from moves one revision: the 3D house file (house3d), the plans and
their scans (maps), the plans' placements and the floors (model), the rooms' outlines and the devices placed in metres
(fabric) and the scans' records (scan_history): HOUSE_KEYS. SafeStore moves it after a save of one of those it found
on the disk (safe_store.SafeStore.async_save), so a failed save moves nothing. What writes those files whole, with a
Store of its own (a backup's restore, a factory reset, the Bright import, a restore to no 3D file), says so once it has
(wrote). None of them saves from background learning: the model's and the fabric's own syncs save only when something
in them changed.

Every page subscribes (padspan_ha/house_rev, views/house_live.js) and reads again what it draws once the revision
differs from the one it last saw. A subscription and not a field of a poll: the Atlas page, where a wall screen runs,
polls no status or live snapshot, and its settings only every 30 seconds. Any signed-in user may subscribe (it says
only that something was saved, never what), and push_subscription.js subscribes again after every reconnect.

Memory only. The revision is "<start>-<n>": a start id made once per Home Assistant start, and the saves counted
since, so a screen that reconnects after a restart sees a revision it has not seen and reads the house again.
"""

import functools
import secrets

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import (DOMAIN, FABRIC_STORE_KEY, HOUSE3D_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY,
                    SCAN_HISTORY_STORE_KEY)
from .quiet_errors import note as _quiet_error

_DATA = "_house_rev"
# The stores the screens draw the house from: a save of any of them is a change of the house.
HOUSE_KEYS: frozenset[str] = frozenset({HOUSE3D_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY, FABRIC_STORE_KEY,
                                        SCAN_HISTORY_STORE_KEY})


def _data(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(DOMAIN, {}).setdefault(_DATA, {"start": secrets.token_hex(4), "n": 0, "subs": {}})


def rev(hass: HomeAssistant) -> str:
    """The revision now: this start's id and the saves since."""
    d = _data(hass)
    return f"{d['start']}-{d['n']}"


def bump(hass: HomeAssistant) -> None:
    """A save of the house reached the disk: the revision moves and every subscriber is told. Never raises: the save
    is done whatever a screen's connection does."""
    d = _data(hass)
    d["n"] += 1
    now = {"rev": rev(hass)}
    for send in list(d["subs"].values()):
        try:
            send(now)
        except Exception:  # noqa: BLE001 — a connection going away; the save stands
            _quiet_error("house_rev:send")


def wrote(hass: HomeAssistant, keys) -> None:
    """Store files written whole by something other than their store's own save (a restore, a factory reset, an
    import), the stores in memory set to them: one bump if any of `keys` is the house's."""
    if HOUSE_KEYS.intersection(keys or ()):
        bump(hass)


@websocket_api.websocket_command({"type": "padspan_ha/house_rev"})
@websocket_api.async_response
async def ws_house_rev(hass: HomeAssistant, connection, msg) -> None:
    """Subscription: the house's revision now, then after every save of the house."""
    d = _data(hass)
    key = (id(connection), msg["id"])

    def _send(payload: dict) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], payload))

    connection.subscriptions[msg["id"]] = functools.partial(d["subs"].pop, key, None)
    d["subs"][key] = _send
    connection.send_result(msg["id"])
    _send({"rev": rev(hass)})
