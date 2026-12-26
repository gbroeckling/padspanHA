# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
When a temperature or humidity reading last counts as given, for the panel.

The Atlas and Live Aboard show a reading only while it was given within the
house's window ("if they gave the temperature in the last hour", the owner;
an hour unless picked longer; light_codes.js readingFresh). Home Assistant moves last_changed only when the
number changes, last_updated also on an attribute change, and last_reported
(2024.3 on) on every report it writes. The browser sees none of that past the
last change: its states never carry last_reported, and nothing is sent when
only it moves. And many integrations write nothing at all while the number
holds (Matter, MQTT, a Zigbee sensor set to report on change: on the owner's
house last_reported was last_updated for every one of them). So a room holding
22.17 °C showed "–°" on the owner's wall (2026-12-24) while the outlet that
measures it went on reporting its humidity and occupancy minutes before.

The rule, here and nowhere else (the panel only applies the window): a reading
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
capped so the panel's window ends by then too.

And a reading is never given later than its own device was last heard
(2026-12-25: Home Assistant's restart renewed last_updated on a soil sensor
dead for five weeks, and its old number showed as given at the restart).
Where the device has a last-seen sensor of its own (is_last_seen: the same
integration entry and platform as the reading, a diagnostic timestamp sensor
whose key is "last seen", as Zigbee2MQTT's last_seen and Z-Wave JS's Last
seen are), the reading's time, its own and any carried, is capped at when
that sensor says the device was heard, on Home Assistant's clock (heard_times):
  - its value is the bridge's own clock (Zigbee2MQTT's or Z-Wave JS's host,
    often a Pi with no network time), never compared raw;
  - a last-seen value PadSpan watched change while Home Assistant runs: the
    device was heard when Home Assistant wrote that change (no bridge clock);
  - one not seen changing (restored or resent at a start: a dead device's):
    its value plus its bridge's lag, learnt per bridge (the device it is linked
    through, else its integration entry and platform) from those watched changes (write time minus value: the clock offset plus the
    message's delay, which is never below zero, so the smallest of the last
    LAG_SAMPLES is the truest, and a late message cannot move it);
  - no change watched yet on that bridge (just after a start): no cap, never
    a blank live sensor on a guess.
The cap only makes a reading older: a last-seen time never keeps a reading
shown or carries it, nor makes one older than its own time. A last-seen value
that is not a time caps nothing; one within SAME_REPORT_S of the reading is
the same report.

The window, "given in the last hour" unless the owner picks longer: Settings
→ Atlas, atlas_reading_fresh_h (WINDOW_HOURS), read every tick (window_s),
and sent to the panel with the times, so the server and every view go by the
one window (light_codes.js readingFresh); a change reaches an open page at
the next tick.

One computation a tick for every subscriber (REPORT_EVERY_S, one timer from
the first subscriber to the last), its walks off the event loop, the device
map kept and made again only when the entity registry changes. What is sent
(compute): {"window_s": the window in seconds, entity_id: ISO time} for a
reading given later than its own last_updated and still inside the window,
or entity_id: [ISO time, its last_updated] for a reading older than its
last_updated says (capped) while that last_updated is inside the window: the
panel takes the older time while the state has not been written since. Read
only: what Home Assistant already holds, nothing stored (the bridges' lags
and the last-seen values watched are kept in memory while Home Assistant runs).
"""

import functools
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error
from .settings_store import DEFAULT_SETTINGS

# The readings the window gates (light_codes.js readingFresh: temperature and humidity readouts).
REPORTED_CLASSES: tuple[str, ...] = ("temperature", "humidity")
# A device's own measurements: its sensors and binary sensors (its buttons, selects and numbers are Home Assistant's
# and come back with a restart, not from the device).
_DEVICE_DOMAINS: tuple[str, ...] = ("sensor", "binary_sensor")
_GONE = ("unavailable", "unknown")
# The window's choices in hours (Settings → Atlas); its default is DEFAULT_SETTINGS', 1: "in the last hour", the owner.
WINDOW_KEY = "atlas_reading_fresh_h"
WINDOW_HOURS: tuple[int, ...] = (1, 2, 4, 6)
# How long past its own last report a reading may be carried by its device's other measurements: six hours. The
# owner's to change (a longer time keeps a steady room's number through a longer quiet; a dead sensor's number shows
# that much longer too).
CARRY_S = 6 * 3600
# How often subscribers are told again: the window is off by at most this much.
REPORT_EVERY_S = 120
# A last-seen time this close before a reading's own is the same report (a bridge writes them a moment apart).
SAME_REPORT_S = 120
# How many watched last-seen changes each bridge's lag is the smallest of: recent enough to follow a clock corrected.
LAG_SAMPLES = 16
# A last-seen sensor's key (its translation key or unique id, lower case): "last seen" as a word of its own, so
# "last_seen", "statistics_last_seen", "0x00…_last_seen_zigbee2mqtt" or "lastSeen", never "last_restart" or "uptime".
_LAST_SEEN_KEY = re.compile(r"(?:^|[^a-z0-9])last_?seen(?:$|[^a-z0-9])")

_DATA = "_sensor_reports"


def _data(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(DOMAIN, {}).setdefault(_DATA, {"subs": {}, "last": None, "map": None, "unsub": [], "busy": False, "gen": 0,
                                                              "clocks": {}})


def _gave(st: Any) -> Any:
    """When a state was last written: the newest of its last_reported and last_updated, or None."""
    ts = [t for t in (getattr(st, "last_reported", None), getattr(st, "last_updated", None)) if t is not None]
    return max(ts) if ts else None


def window_s(hass: Any) -> int:
    """The house's window in seconds: Settings → Atlas's atlas_reading_fresh_h when it is one of WINDOW_HOURS, else
    the default's."""
    st = ((getattr(hass, "data", None) or {}).get(DOMAIN) or {}).get(DATA_SETTINGS)
    h = (getattr(st, "data", None) or {}).get(WINDOW_KEY)
    if isinstance(h, bool) or h not in WINDOW_HOURS:
        h = DEFAULT_SETTINGS[WINDOW_KEY]
    return int(h) * 3600


def is_last_seen(e: Any) -> bool:
    """Is this registry entry a device's own "last seen" time: a sensor, timestamp class, in the diagnostic category,
    whose translation key or unique id says last seen (Zigbee2MQTT's last_seen, Z-Wave JS's Last seen)? Home
    Assistant has no class of its own for it; the class and category alone would also take a "last restart" or a
    "last boot", and the key alone a name. Not one disabled (it has no state)."""
    if e.entity_id.split(".", 1)[0] != "sensor" or getattr(e, "disabled_by", None) is not None:
        return False
    if (getattr(e, "device_class", None) or getattr(e, "original_device_class", None)) != "timestamp":
        return False
    if getattr(e, "entity_category", None) != "diagnostic":
        return False
    keys = (getattr(e, "translation_key", None), getattr(e, "unique_id", None))
    return any(k and _LAST_SEEN_KEY.search(str(k).lower()) for k in keys)


def device_map_of(entries: list, vias: dict | None = None) -> tuple[dict, dict, dict, dict]:
    """entity_id -> its device's own group (device, integration entry, platform), each group's measuring sensors and
    binary sensors (no entity_category, not disabled), each group's last-seen sensors (is_last_seen), and each such
    group's bridge: the device it is linked through in the device registry (`vias`: device id -> via_device_id;
    Zigbee2MQTT links each device to its bridge, Z-Wave JS each node to its controller), else its (entry, platform).
    One clock per bridge: Home Assistant's MQTT integration is one entry for every bridge. From the registries'
    entries. Pure: run off the event loop."""
    vias = vias or {}
    of: dict[str, tuple] = {}
    on: dict[tuple, list[str]] = defaultdict(list)
    seen: dict[tuple, list[str]] = defaultdict(list)
    bridge: dict[tuple, tuple] = {}
    for e in entries:
        if not e.device_id or e.entity_id.split(".", 1)[0] not in _DEVICE_DOMAINS:
            continue
        key = (e.device_id, getattr(e, "config_entry_id", None), getattr(e, "platform", None))
        of[e.entity_id] = key
        if getattr(e, "entity_category", None) is None and getattr(e, "disabled_by", None) is None:
            on[key].append(e.entity_id)
        elif is_last_seen(e):
            seen[key].append(e.entity_id)
            bridge[key] = ("via", vias[e.device_id]) if vias.get(e.device_id) else key[1:]
    return of, dict(on), dict(seen), bridge


def _stamp(s: Any) -> datetime | None:
    """A last-seen sensor's value read as a time with its zone (the bridge's clock); else None."""
    if s is None or s.state in _GONE:
        return None
    try:
        t = datetime.fromisoformat(str(s.state).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo is not None else None


def heard_times(by: dict, sees: dict, now: datetime, clocks: dict, bridges: dict | None = None) -> dict[str, datetime]:
    """{last-seen entity_id: when its device was heard, on Home Assistant's clock} (the docstring above), learning from
    this tick into `clocks` ({"seen": {entity_id: (its time, Home Assistant's time of a watched change, or None)},
    "lags": {its bridge (device_map_of): [write time - value, ...]}}). None known: left out (no cap)."""
    bridges = bridges or {}
    seen, lags = clocks.setdefault("seen", {}), clocks.setdefault("lags", {})
    raw: dict[str, datetime] = {}
    for key, eids in sees.items():
        for eid in eids:
            s = by.get(eid)
            v = _stamp(s)
            if v is None:
                continue
            raw[eid] = v
            was = seen.get(eid)
            # The time itself, not its text: the same time written again differently (a bridge resending) is no change.
            if was is None:
                seen[eid] = (v, None)
            elif was[0] != v and getattr(s, "last_updated", None) is not None:
                seen[eid] = (v, s.last_updated)
                b = bridges.get(key, key[1:])
                lags[b] = (lags.get(b, []) + [s.last_updated - v])[-LAG_SAMPLES:]
    out: dict[str, datetime] = {}
    for key, eids in sees.items():
        b = bridges.get(key, key[1:])
        lag = min(lags[b]) if lags.get(b) else None
        for eid in eids:
            if eid not in raw:
                continue
            at = seen[eid][1]
            h = at if at is not None else (raw[eid] + lag if lag is not None else None)
            if h is not None and h <= now:
                out[eid] = h
    return out


def _capped(t: datetime, heard: datetime | None, same: timedelta) -> datetime:
    """t, or when the device was heard where that is older by more than `same` (the same report)."""
    return heard if heard is not None and t - heard > same else t


def _entries(hass: HomeAssistant) -> list:
    """The entity registry's entries, copied on the event loop (a list of its frozen records); none without one."""
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        return list(er.async_get(hass).entities.values())
    except Exception:  # noqa: BLE001 — no registry: each reading by its own times
        _quiet_error("sensor_reports:registry")
        return []


def _vias(hass: HomeAssistant) -> dict[str, str]:
    """The device registry's links, device id -> the device it is linked through (via_device_id), copied on the event
    loop; none without one (each bridge then by its entry and platform)."""
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

        from .util import ha_devices  # noqa: PLC0415 — the registry's shape by Home Assistant version
        return {d.id: d.via_device_id for d in ha_devices(dr.async_get(hass)) if getattr(d, "via_device_id", None)}
    except Exception:  # noqa: BLE001 — no device registry: a bridge by its entry and platform
        _quiet_error("sensor_reports:devices")
        return {}


def device_map(hass: HomeAssistant) -> tuple[dict, dict, dict, dict]:
    return device_map_of(_entries(hass), _vias(hass))


def compute(states: list, dmap: tuple, now: datetime | None = None, fresh_s: int | None = None,
            clocks: dict | None = None) -> dict[str, Any]:
    """The rule above over `states` (Home Assistant's sensor and binary sensor states, a copy: State objects do not
    change) with the device map, the window (fresh_s, window_s's; the default's without one) and what was learnt of
    the bridges' clocks (clocks, heard_times'; updated here; none: nothing learnt, no cap): the message the docstring
    above says. Run off the event loop, one at a time."""
    now = now or datetime.now(timezone.utc)
    fresh_s = int(fresh_s or DEFAULT_SETTINGS[WINDOW_KEY] * 3600)
    by = {s.entity_id: s for s in states}
    of, on, sees = dmap[:3]
    bridges = dmap[3] if len(dmap) > 3 else {}
    fresh, carry, same = timedelta(seconds=fresh_s), timedelta(seconds=CARRY_S), timedelta(seconds=SAME_REPORT_S)
    try:
        heard_at = heard_times(by, sees, now, clocks if clocks is not None else {}, bridges)
    except Exception:  # noqa: BLE001 — an odd last-seen never stops the readings: no cap
        _quiet_error("sensor_reports:heard")
        heard_at = {}
    out: dict[str, Any] = {"window_s": fresh_s}
    for st in states:
        try:
            if not st.entity_id.startswith("sensor.") or st.attributes.get("device_class") not in REPORTED_CLASSES:
                continue
            own = _gave(st)
            if own is None:
                continue
            # Never later than its device was last heard (the newest of its last-seen sensors): only ever older.
            heard = max((heard_at[x] for x in sees.get(of.get(st.entity_id), ()) if x in heard_at), default=None)
            own = _capped(own, heard, same)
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
                    # Carried at most CARRY_S past its own report: the panel's window ends by then.
                    t = max(own, _capped(max(own, min(sib, own + carry - fresh)), heard, same))
            upd = getattr(st, "last_updated", None)
            if (upd is None or t > upd) and now - t < fresh:
                out[st.entity_id] = t.isoformat()
            elif upd is not None and t < upd and now - upd < fresh:
                # Older than its state says, while the state alone would still show it: the time and the state's own.
                out[st.entity_id] = [t.isoformat(), upd.isoformat()]
        except Exception:  # noqa: BLE001 — one odd state never stops the others
            _quiet_error("sensor_reports:reading")
            continue
    return out


def reports(hass: HomeAssistant, now: datetime | None = None, dmap: tuple | None = None) -> dict[str, Any]:
    """compute() over Home Assistant's states now, on the event loop (the tests' and a one-off's)."""
    return compute(hass.states.async_all(_DEVICE_DOMAINS), dmap if dmap is not None else device_map(hass), now,
                   window_s(hass), _data(hass).setdefault("clocks", {}))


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
            m = await hass.async_add_executor_job(device_map_of, _entries(hass), _vias(hass))
            if gen == d["gen"]:
                d["map"] = m
        else:
            m = d["map"]
        now = await hass.async_add_executor_job(compute, hass.states.async_all(_DEVICE_DOMAINS), m, None, window_s(hass),
                                                d.setdefault("clocks", {}))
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
                  hass.bus.async_listen("entity_registry_updated", functools.partial(_on_registry, hass)),
                  # A device linked to another bridge: its clock is that bridge's.
                  hass.bus.async_listen("device_registry_updated", functools.partial(_on_registry, hass))]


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
    """Subscription: the window and when each reading counts as given, now, then every REPORT_EVERY_S when it changed.
    One timer and one computation for all subscribers; the last to go stops them."""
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
