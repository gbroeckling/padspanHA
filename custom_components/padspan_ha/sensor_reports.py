# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
When each temperature and humidity sensor last REPORTED, for the panel.

The Atlas and Live Aboard show a reading only while the device gave it in the
last hour ("if they gave the temperature in the last hour", the owner;
light_codes.js readingFresh). Home Assistant moves last_changed only when the
number changes and last_updated also on an attribute change; last_reported
(2024.3 on) moves on every report. The browser never sees last_reported: Home
Assistant's frontend subscription leaves it out and sends nothing when only it
moves. So a room holding 22.17 °C for 75 minutes showed "–°" on the owner's
wall (2026-12-24) while its sensor kept reporting.

This subscription hands the panel {entity_id: ISO time} for each such sensor
whose last_reported is newer than its last_updated (the panel has that one
already), now and then every REPORT_EVERY_S while anything changed. Read only:
the states Home Assistant already holds, nothing stored.
"""

from datetime import timedelta
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback as ha_callback

# The readings the hour rule gates (light_codes.js readingFresh: temperature and humidity readouts).
REPORTED_CLASSES: tuple[str, ...] = ("temperature", "humidity")
# How often a subscription is told again: the hour rule is off by at most this much.
REPORT_EVERY_S = 120


def reports(hass: HomeAssistant) -> dict[str, str]:
    """{entity_id: last_reported ISO} for each temperature or humidity sensor
    that reported since its last update. Empty on a Home Assistant without
    last_reported."""
    out: dict[str, str] = {}
    for st in hass.states.async_all("sensor"):
        try:
            if st.attributes.get("device_class") not in REPORTED_CLASSES:
                continue
            rep, upd = getattr(st, "last_reported", None), getattr(st, "last_updated", None)
            if rep is not None and (upd is None or rep > upd):
                out[st.entity_id] = rep.isoformat()
        except Exception:  # noqa: BLE001 — one odd state never stops the others
            continue
    return out


@websocket_api.websocket_command({"type": "padspan_ha/sensor_reports"})
@websocket_api.async_response
async def ws_sensor_reports(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    """Subscription: {entity_id: ISO time} now, then every REPORT_EVERY_S when it changed."""
    from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
    sent: dict[str, Any] = {"last": None}

    @ha_callback
    def _push(_now: Any = None) -> None:
        now = reports(hass)
        if now == sent["last"]:
            return
        sent["last"] = now
        connection.send_message(websocket_api.event_message(msg["id"], now))

    connection.subscriptions[msg["id"]] = async_track_time_interval(hass, _push, timedelta(seconds=REPORT_EVERY_S))
    connection.send_result(msg["id"])
    _push()
