# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
When each temperature and humidity sensor's device last gave anything, for the panel.

The Atlas and Live Aboard show a reading only while it was given in the last
hour ("if they gave the temperature in the last hour", the owner;
light_codes.js readingFresh). Home Assistant moves last_changed only when the
number changes, last_updated also on an attribute change, and last_reported
(2024.3 on) on every report it writes. The browser sees none of that past the
last change: its states never carry last_reported, and nothing is sent when
only it moves. And many integrations write nothing at all while the number
holds (Matter, MQTT, a Zigbee sensor set to report on change: on the owner's
house last_reported was last_updated for every one of them). So a room holding
22.17 °C showed "–°" on the owner's wall (2026-12-24) while the outlet that
measures it went on reporting its humidity and occupancy minutes before.

A reading holds while the device that gives it keeps giving: this subscription
hands the panel {entity_id: ISO time} for each temperature or humidity sensor,
the newest report of the sensor itself or of its device's other sensors and
binary sensors (a Zigbee2MQTT device's last_seen, a Matter outlet's humidity,
an ESPHome node's uptime), one that is unavailable or unknown never counting,
where that is newer than the reading's own last_updated (the panel has that
one already). Now, then every REPORT_EVERY_S when it changed. Read only: what
Home Assistant already holds, nothing stored. A device that has gone quiet
(every one of its sensors over the hour) still reads "–" after the hour.
"""

from collections import defaultdict
from datetime import timedelta
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .quiet_errors import note as _quiet_error

# The readings the hour rule gates (light_codes.js readingFresh: temperature and humidity readouts).
REPORTED_CLASSES: tuple[str, ...] = ("temperature", "humidity")
# A device's own measurements: what its sensors and binary sensors report (its buttons, selects and numbers are
# Home Assistant's and come back with a restart, not from the device).
_DEVICE_DOMAINS: tuple[str, ...] = ("sensor", "binary_sensor")
_GONE = ("unavailable", "unknown")
# How often a subscription is told again: the hour rule is off by at most this much.
REPORT_EVERY_S = 120


def _gave(st: Any) -> Any:
    """When a state was last written: the newest of its last_reported and last_updated, or None."""
    ts = [t for t in (getattr(st, "last_reported", None), getattr(st, "last_updated", None)) if t is not None]
    return max(ts) if ts else None


def _devices(hass: HomeAssistant) -> tuple[dict[str, str], dict[str, list[str]]]:
    """entity_id -> device_id, and device_id -> its sensors and binary sensors (the entity registry's); empty without one."""
    of: dict[str, str] = {}
    on: dict[str, list[str]] = defaultdict(list)
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        for e in er.async_get(hass).entities.values():
            if e.device_id and e.entity_id.split(".", 1)[0] in _DEVICE_DOMAINS:
                of[e.entity_id] = e.device_id
                on[e.device_id].append(e.entity_id)
    except Exception:  # noqa: BLE001 — no registry: each reading by its own times
        _quiet_error("sensor_reports:registry")
        return {}, {}
    return of, on


def reports(hass: HomeAssistant) -> dict[str, str]:
    """{entity_id: ISO time} for each temperature or humidity sensor whose device gave something (itself included)
    after the reading's own last_updated."""
    readings = [st for st in hass.states.async_all("sensor") if st.attributes.get("device_class") in REPORTED_CLASSES]
    if not readings:
        return {}
    of, on = _devices(hass)
    out: dict[str, str] = {}
    for st in readings:
        try:
            best = _gave(st)
            for sib in on.get(of.get(st.entity_id, ""), ()):
                s = hass.states.get(sib)
                if s is None or s.state in _GONE:
                    continue
                t = _gave(s)
                if t is not None and (best is None or t > best):
                    best = t
            upd = getattr(st, "last_updated", None)
            if best is not None and (upd is None or best > upd):
                out[st.entity_id] = best.isoformat()
        except Exception:  # noqa: BLE001 — one odd state never stops the others
            _quiet_error("sensor_reports:reading")
            continue
    return out


@websocket_api.websocket_command({"type": "padspan_ha/sensor_reports"})
@websocket_api.async_response
async def ws_sensor_reports(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    """Subscription: {entity_id: ISO time} now, then every REPORT_EVERY_S when it changed."""
    from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
    sent: dict[str, Any] = {"last": None}

    @callback
    def _push(_now: Any = None) -> None:
        now = reports(hass)
        if now == sent["last"]:
            return
        sent["last"] = now
        connection.send_message(websocket_api.event_message(msg["id"], now))

    connection.subscriptions[msg["id"]] = async_track_time_interval(hass, _push, timedelta(seconds=REPORT_EVERY_S))
    connection.send_result(msg["id"])
    _push()
