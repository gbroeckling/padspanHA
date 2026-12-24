# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
When a temperature or humidity reading last counts as given, for the panel.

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

The rule, here and nowhere else (the panel only applies its hour): a reading
counts as given
  (a) when the sensor itself last reported (last_reported, else last_updated);
  (b) or, while the reading itself is no older than CARRY_S, when its device's
      OTHER measuring sensors or binary sensors last reported: the device's
      own (the same integration entry and platform as the reading: not a
      helper, template or other integration's entity linked to the device),
      measurements only (no entity_category: not uptime, Wi-Fi signal or
      last_seen), never one unavailable or unknown.
A relay that keeps sending its uptime does not keep a dead thermometer's last
number alive; an outlet's steady temperature holds while its humidity
reports, for at most CARRY_S past its own last report. Each reading's time is
capped so the panel's hour ends by then too.

One computation a tick for every subscriber (REPORT_EVERY_S, one timer from
the first subscriber to the last), its walks off the event loop, the device
map kept and made again only when the entity registry changes. Only readings whose time is newer than
their own last_updated and still inside the hour are sent. Read only: what
Home Assistant already holds, nothing stored.
"""

import functools
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .quiet_errors import note as _quiet_error

# The readings the hour rule gates (light_codes.js readingFresh: temperature and humidity readouts).
REPORTED_CLASSES: tuple[str, ...] = ("temperature", "humidity")
# A device's own measurements: its sensors and binary sensors (its buttons, selects and numbers are Home Assistant's
# and come back with a restart, not from the device).
_DEVICE_DOMAINS: tuple[str, ...] = ("sensor", "binary_sensor")
_GONE = ("unavailable", "unknown")
# The panel's hour (light_codes.js READING_FRESH_MS).
FRESH_S = 3600
# How long past its own last report a reading may be carried by its device's other measurements: six hours. The
# owner's to change (a longer time keeps a steady room's number through a longer quiet; a dead sensor's number shows
# that much longer too).
CARRY_S = 6 * 3600
# How often subscribers are told again: the hour rule is off by at most this much.
REPORT_EVERY_S = 120

_DATA = "_sensor_reports"


def _data(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(DOMAIN, {}).setdefault(_DATA, {"subs": {}, "last": None, "map": None, "unsub": [], "busy": False, "gen": 0})


def _gave(st: Any) -> Any:
    """When a state was last written: the newest of its last_reported and last_updated, or None."""
    ts = [t for t in (getattr(st, "last_reported", None), getattr(st, "last_updated", None)) if t is not None]
    return max(ts) if ts else None


def device_map_of(entries: list) -> tuple[dict[str, tuple], dict[tuple, list[str]]]:
    """entity_id -> its device's own group (device, integration entry, platform), and each group's measuring sensors
    and binary sensors (no entity_category, not disabled), from the entity registry's entries. Pure: run off the
    event loop."""
    of: dict[str, tuple] = {}
    on: dict[tuple, list[str]] = defaultdict(list)
    for e in entries:
        if not e.device_id or e.entity_id.split(".", 1)[0] not in _DEVICE_DOMAINS:
            continue
        key = (e.device_id, getattr(e, "config_entry_id", None), getattr(e, "platform", None))
        of[e.entity_id] = key
        if getattr(e, "entity_category", None) is None and getattr(e, "disabled_by", None) is None:
            on[key].append(e.entity_id)
    return of, dict(on)


def _entries(hass: HomeAssistant) -> list:
    """The entity registry's entries, copied on the event loop (a list of its frozen records); none without one."""
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        return list(er.async_get(hass).entities.values())
    except Exception:  # noqa: BLE001 — no registry: each reading by its own times
        _quiet_error("sensor_reports:registry")
        return []


def device_map(hass: HomeAssistant) -> tuple[dict[str, tuple], dict[tuple, list[str]]]:
    return device_map_of(_entries(hass))


def compute(states: list, dmap: tuple, now: datetime | None = None) -> dict[str, str]:
    """The rule above over `states` (Home Assistant's sensor and binary sensor states, a copy: State objects do not
    change) with the device map: {entity_id: ISO time} for each temperature or humidity reading that counts as given
    later than its own last_updated, while that time is inside the panel's hour. Pure: run off the event loop."""
    now = now or datetime.now(timezone.utc)
    by = {s.entity_id: s for s in states}
    of, on = dmap
    fresh, carry = timedelta(seconds=FRESH_S), timedelta(seconds=CARRY_S)
    out: dict[str, str] = {}
    for st in states:
        try:
            if not st.entity_id.startswith("sensor.") or st.attributes.get("device_class") not in REPORTED_CLASSES:
                continue
            own = _gave(st)
            if own is None:
                continue
            t = own
            if now - own <= carry:
                sib = None
                for x in on.get(of.get(st.entity_id), ()):
                    if x == st.entity_id:
                        continue
                    s = by.get(x)
                    if s is None or s.state in _GONE:
                        continue
                    g = _gave(s)
                    if g is not None and (sib is None or g > sib):
                        sib = g
                if sib is not None and sib > own:
                    # Carried at most CARRY_S past its own report: the panel's hour ends by then.
                    t = max(own, min(sib, own + carry - fresh))
            upd = getattr(st, "last_updated", None)
            if (upd is None or t > upd) and now - t < fresh:
                out[st.entity_id] = t.isoformat()
        except Exception:  # noqa: BLE001 — one odd state never stops the others
            _quiet_error("sensor_reports:reading")
            continue
    return out


def reports(hass: HomeAssistant, now: datetime | None = None, dmap: tuple | None = None) -> dict[str, str]:
    """compute() over Home Assistant's states now, on the event loop (the tests' and a one-off's)."""
    return compute(hass.states.async_all(_DEVICE_DOMAINS), dmap if dmap is not None else device_map(hass), now)


async def _refresh(hass: HomeAssistant) -> None:
    """One computation for every subscriber, its walks off the event loop (on it: two list copies); sent only when
    it changed. A registry change while the map is made leaves it to be made again."""
    d = _data(hass)
    if d["busy"]:
        return
    d["busy"] = True
    try:
        if d["map"] is None:
            gen = d["gen"]
            m = await hass.async_add_executor_job(device_map_of, _entries(hass))
            if gen == d["gen"]:
                d["map"] = m
        else:
            m = d["map"]
        now = await hass.async_add_executor_job(compute, hass.states.async_all(_DEVICE_DOMAINS), m)
    finally:
        d["busy"] = False
    if not d["subs"] or now == d["last"]:
        return
    d["last"] = now
    for send in list(d["subs"].values()):
        send(now)


@callback
def _on_registry(hass: HomeAssistant, _event: Any) -> None:
    """An entity added, removed or changed: the device map is made again on the next tick."""
    d = _data(hass)
    d["map"] = None
    d["gen"] += 1


def _start(hass: HomeAssistant) -> None:
    from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
    d = _data(hass)

    @callback
    def _tick(_now: Any = None) -> None:
        hass.async_create_task(_refresh(hass))

    d["unsub"] = [async_track_time_interval(hass, _tick, timedelta(seconds=REPORT_EVERY_S)),
                  hass.bus.async_listen("entity_registry_updated", functools.partial(_on_registry, hass))]


def _stop(hass: HomeAssistant) -> None:
    d = _data(hass)
    for u in d["unsub"]:
        try:
            u()
        except Exception:  # noqa: BLE001 — already gone with Home Assistant
            _quiet_error("sensor_reports:stop")
    d.update(unsub=[], last=None, map=None)


@websocket_api.websocket_command({"type": "padspan_ha/sensor_reports"})
@websocket_api.async_response
async def ws_sensor_reports(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    """Subscription: {entity_id: ISO time} now, then every REPORT_EVERY_S when it changed. One timer and one
    computation for all subscribers; the last to go stops them."""
    d = _data(hass)
    key = (id(connection), msg["id"])

    def _send(payload: dict) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], payload))

    def _leave() -> None:
        d["subs"].pop(key, None)
        if not d["subs"]:
            _stop(hass)

    first = not d["subs"]
    d["subs"][key] = _send
    connection.subscriptions[msg["id"]] = _leave
    connection.send_result(msg["id"])
    if first:
        _start(hass)
        await _refresh(hass)
    else:
        _send(d["last"] if d["last"] is not None else {})
