# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A reading counts while its device GAVE it in the last hour: one rule, everywhere.

The owner's wall, 2026-12-24: a room at 22.17 °C in Home Assistant, unchanged
for 75 minutes, showed "–°" in Live Aboard as if its sensor were dead. Home
Assistant moves last_changed only when the number changes; a browser's states
never carry last_reported (its own subscription leaves it out), so the panel
could not tell a steady room from a dead sensor; and Matter, MQTT and many
Zigbee sensors write nothing at all while the number holds. The integration now
tells it when each temperature and humidity sensor's device last gave anything,
itself included (sensor_reports.py: the outlet's humidity minutes ago),
gatherLights stamps each reading with the newest time it has
(light_codes.js reportedAt), and every view asks light_codes.js readingFresh.

Held here: the subscription's answer and pushes; every reader of a sensor
reading's age in the panel's code goes through readingFresh (a walk over the
panel's files), so the flat map and Live Aboard cannot drift apart again.
The drawing itself, flat and in 3D, is tests/js/live_aboard_live.mjs
("readouts: a steady reading ...").
"""

from __future__ import annotations

import re
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.padspan_ha import sensor_reports as SR
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)


def _st(eid, dc, updated_min, reported_min=None, state="22.17"):
    s = SimpleNamespace(entity_id=eid, state=state, attributes={"device_class": dc} if dc else {},
                        last_updated=_NOW - timedelta(minutes=updated_min))
    if reported_min is not None:
        s.last_reported = _NOW - timedelta(minutes=reported_min)
    return s


def _hass(states):
    by = {s.entity_id: s for s in states}
    def _all(domains=None):
        ds = (domains,) if isinstance(domains, str) else tuple(domains or ())
        return [s for s in states if not ds or s.entity_id.split(".", 1)[0] in ds]
    return SimpleNamespace(states=SimpleNamespace(async_all=_all, get=by.get), data={})


def _registry(monkeypatch, entries):
    """The entity registry: [(entity_id, device_id, config_entry_id, platform, entity_category[, {more fields}])]."""
    from homeassistant.helpers import entity_registry as er
    ents = {r[0]: SimpleNamespace(**{"entity_id": r[0], "device_id": r[1], "config_entry_id": r[2], "platform": r[3],
                                     "entity_category": r[4], "disabled_by": None, **(r[5] if len(r) > 5 else {})})
            for r in entries}
    monkeypatch.setattr(er, "async_get", lambda _h: SimpleNamespace(entities=ents), raising=False)


_at = lambda m: (_NOW - timedelta(minutes=m)).isoformat()  # noqa: E731


def _settings(h, hours):
    """The house's window (Settings → Atlas), as the settings store holds it."""
    if not isinstance(getattr(h, "data", None), dict):
        h.data = {}
    h.data.setdefault(SR.DOMAIN, {})[DATA_SETTINGS] = SimpleNamespace(data={"atlas_reading_fresh_h": hours})


def test_an_outlet_s_steady_temperature_holds_while_its_humidity_reports(monkeypatch) -> None:
    """The owner's wall: a Matter outlet's temperature held at 22.17 for 75 minutes (Home Assistant wrote nothing:
    last_reported was last_updated), while the same outlet's humidity came 6 minutes ago: it stays shown."""
    _registry(monkeypatch, [("sensor.bath_temp", "bath", "m1", "matter", None), ("sensor.bath_rh", "bath", "m1", "matter", None),
                            ("binary_sensor.bath_occupancy", "bath", "m1", "matter", None)])
    h = _hass([_st("sensor.bath_temp", "temperature", 75, 75), _st("sensor.bath_rh", "humidity", 6, 6),
               _st("binary_sensor.bath_occupancy", None, 20)])
    assert SR.reports(h, now=_NOW) == {"window_s": 3600, "sensor.bath_temp": _at(6)}


def test_a_relay_node_s_uptime_never_keeps_a_dead_thermometer_alive(monkeypatch) -> None:
    """An ESPHome node relaying a BLE thermometer whose battery died: the node's uptime and Wi-Fi signal (diagnostic)
    go on every minute; the thermometer's last number goes to "–" after its hour, as before."""
    _registry(monkeypatch, [("sensor.node_ble_temp", "node", "e1", "esphome", None), ("sensor.node_ble_rh", "node", "e1", "esphome", None),
                            ("sensor.node_uptime", "node", "e1", "esphome", "diagnostic"),
                            ("sensor.node_wifi_signal", "node", "e1", "esphome", "diagnostic")])
    h = _hass([_st("sensor.node_ble_temp", "temperature", 70, 70), _st("sensor.node_ble_rh", "humidity", 70, 70),
               _st("sensor.node_uptime", "duration", 1, 1), _st("sensor.node_wifi_signal", "signal_strength", 1, 1)])
    assert SR.reports(h, now=_NOW) == {"window_s": 3600}


def test_a_reading_carried_by_its_device_stops_six_hours_after_its_own_report(monkeypatch) -> None:
    """The humidity reports on; the temperature itself last reported 5.5 hours ago: carried, but only so far that the
    panel's hour ends six hours after its own report; 7 hours old: not carried at all."""
    _registry(monkeypatch, [("sensor.a_temp", "a", "z", "mqtt", None), ("sensor.a_rh", "a", "z", "mqtt", None),
                            ("sensor.b_temp", "b", "z", "mqtt", None), ("sensor.b_rh", "b", "z", "mqtt", None)])
    h = _hass([_st("sensor.a_temp", "temperature", 330), _st("sensor.a_rh", "humidity", 2),
               _st("sensor.b_temp", "temperature", 420), _st("sensor.b_rh", "humidity", 2)])
    got = SR.reports(h, now=_NOW)
    assert got == {"window_s": 3600, "sensor.a_temp": _at(330 - (SR.CARRY_S - 3600) // 60)}, got   # 30 minutes ago: shown 30 more
    assert SR.CARRY_S == 6 * 3600 and SR.window_s(h) == 3600
    # With a 2-hour window the carry stops 4 hours past its own report, so the window still ends 6 hours after it.
    _settings(h, 2)
    assert SR.reports(h, now=_NOW) == {"window_s": 7200, "sensor.a_temp": _at(330 - (SR.CARRY_S - 7200) // 60)}


def test_only_the_device_s_own_measurements_carry(monkeypatch) -> None:
    """A diagnostic sibling (Zigbee2MQTT's last_seen), a helper or another integration's entity linked to the device,
    and one unavailable never carry a reading; its own report still counts."""
    _registry(monkeypatch, [("sensor.shed_temp", "shed", "z", "mqtt", None), ("sensor.shed_last_seen", "shed", "z", "mqtt", "diagnostic"),
                            ("sensor.shed_integral", "shed", "helper", "integration", None),
                            ("sensor.shed_rh", "shed", "z", "mqtt", None),
                            ("sensor.own", "o", "z", "mqtt", None)])
    h = _hass([_st("sensor.shed_temp", "temperature", 90), _st("sensor.shed_last_seen", "timestamp", 2),
               _st("sensor.shed_integral", "energy", 1), _st("sensor.shed_rh", "humidity", 1, state="unavailable"),
               _st("sensor.own", "temperature", 75, 1), _st("sensor.same", "temperature", 5, 5), _st("sensor.power", "power", 75, 1)])
    assert SR.reports(h, now=_NOW) == {"window_s": 3600, "sensor.own": _at(1)}
    assert SR.REPORTED_CLASSES == ("temperature", "humidity")


def test_without_a_registry_each_reading_goes_by_its_own_report(monkeypatch) -> None:
    from homeassistant.helpers import entity_registry as er

    def _no(_h):
        raise RuntimeError("no registry")
    monkeypatch.setattr(er, "async_get", _no, raising=False)
    h = _hass([_st("sensor.bath_temp", "temperature", 75, 1), _st("sensor.bath_rh", "humidity", 80, 3),
               _st("sensor.same", "temperature", 5, 5), _st("sensor.old_ha", "temperature", 75),
               _st("binary_sensor.door", "temperature", 75, 1)])
    assert SR.reports(h, now=_NOW) == {"window_s": 3600, "sensor.bath_temp": _at(1), "sensor.bath_rh": _at(3)}


# ── The owner's wall, 2026-12-25 (BC time; Home Assistant restarted at 14:15) ──
_BC = timezone(timedelta(hours=-7))


def _bc(h, m, day=25):
    return datetime(2026, 12, day, h, m, tzinfo=_BC)


def _s(eid, dc, written, state="4.6", reported=None):
    return SimpleNamespace(entity_id=eid, state=state, attributes={"device_class": dc} if dc else {},
                           last_updated=written, last_reported=reported or written)


_Z2M_SEEN = {"original_device_class": "timestamp", "unique_id": "0x00124b0029aa1234_last_seen_zigbee2mqtt"}


def test_case_a_a_steady_outdoor_temperature_follows_the_house_s_window(monkeypatch) -> None:
    """16:22: "Entry Outside" (Zigbee2MQTT) holds 4.6 °C, unchanged for 120 minutes; its humidity was given 89
    minutes ago; its last_seen says 1 minute ago. The humidity carries the temperature to 89 minutes ago (6-hour carry:
    own + 6 h - window is far later); a 1-hour window: past it, nothing sent, "–°" as the wall showed; the owner's 2
    hours: sent, shown 31 minutes more. The last_seen a minute ago keeps nothing shown: at 2:01 since the humidity it
    goes."""
    _registry(monkeypatch, [("sensor.entry_temp", "entry", "z2m", "mqtt", None), ("sensor.entry_rh", "entry", "z2m", "mqtt", None),
                            ("sensor.entry_last_seen", "entry", "z2m", "mqtt", "diagnostic", _Z2M_SEEN),
                            ("sensor.entry_linkquality", "entry", "z2m", "mqtt", "diagnostic")])
    now = _bc(16, 22)
    h = _hass([_s("sensor.entry_temp", "temperature", now - timedelta(minutes=120)),
               _s("sensor.entry_rh", "humidity", now - timedelta(minutes=89), state="81"),
               _s("sensor.entry_last_seen", "timestamp", now - timedelta(minutes=1), state=(now - timedelta(minutes=1)).isoformat()),
               _s("sensor.entry_linkquality", None, now - timedelta(minutes=1), state="120")])
    assert SR.reports(h, now=now) == {"window_s": 3600}
    _settings(h, 2)
    assert SR.reports(h, now=now) == {"window_s": 7200, "sensor.entry_temp": (now - timedelta(minutes=89)).isoformat()}
    later = now + timedelta(minutes=32)                                  # 121 minutes since the humidity: past 2 hours
    assert SR.reports(h, now=later) == {"window_s": 7200}


_DEAD = datetime(2026, 11, 19, 16, 40, tzinfo=timezone.utc)      # when the soil sensor was last heard


def _bridge(monkeypatch, skew=timedelta(0)):
    """A Zigbee2MQTT bridge whose clock is Home Assistant's + skew, just after the restart at 14:15: the soil sensor
    dead since 2026-11-19 (case b), "Entry Outside" heard at 14:15:30, and a third device last heard at 14:10, all
    resent at the restart. Returns (hass, the states by entity_id); `speak(eid, at)`: a device heard at `at`."""
    _registry(monkeypatch, [(f"sensor.{d}_{k}", d, "z2m", "mqtt", None) for d in ("biggy", "entry", "porch") for k in ("temp", "soil")]
              + [(f"sensor.{d}_seen", d, "z2m", "mqtt", "diagnostic", _Z2M_SEEN) for d in ("biggy", "entry", "porch")]
              + [("sensor.biggy_battery", "biggy", "z2m", "mqtt", "diagnostic")])
    restart = _bc(14, 15)
    heard = {"biggy": _DEAD, "entry": restart + timedelta(seconds=30), "porch": _bc(14, 10)}
    sts = [_s("sensor.biggy_temp", "temperature", restart, state="19.2"), _s("sensor.biggy_soil", "moisture", restart, state="31"),
           _s("sensor.biggy_battery", "battery", restart, state="0"),
           _s("sensor.entry_temp", "temperature", heard["entry"]), _s("sensor.entry_soil", "moisture", heard["entry"], state="20"),
           _s("sensor.porch_temp", "temperature", restart, state="3.1"), _s("sensor.porch_soil", "moisture", restart, state="40")]
    sts += [_s(f"sensor.{d}_seen", "timestamp", max(restart, at), state=(at + skew).isoformat()) for d, at in heard.items()]
    return _hass(sts), {x.entity_id: x for x in sts}


def _speak(by, dev, at, skew=timedelta(0), late=timedelta(0)):
    """A device heard at `at` (Home Assistant's clock): its temperature and its last seen written (`late` after it)."""
    by[f"sensor.{dev}_temp"].last_updated = by[f"sensor.{dev}_temp"].last_reported = at + late
    by[f"sensor.{dev}_seen"].state, by[f"sensor.{dev}_seen"].last_updated = (at + skew).isoformat(), at + late
    by[f"sensor.{dev}_seen"].last_reported = at + late


def test_case_b_a_state_restored_at_a_restart_is_as_old_as_its_device_s_last_seen(monkeypatch) -> None:
    """The soil sensor dead since 2026-11-19 (its last_seen's value; battery 0): the restart at 14:15 renewed every
    state's last_updated, so at 14:23 and 15:07 its 19° counted as given at the restart. At 14:16 nothing is known of
    the bridge's clock yet: no cap. Once another device on it has spoken (Entry Outside at 14:17), its time is its
    last_seen's: sent as [that, the state's last_updated] while the state alone would show it; at 16:22 (past the
    window since the restart) the state alone says "–°" already, so nothing is sent."""
    h, by = _bridge(monkeypatch)
    restart = _bc(14, 15)
    assert SR.reports(h, now=_bc(14, 16)) == {"window_s": 3600}, "no change watched yet: no cap"
    _speak(by, "entry", _bc(14, 17))
    capped = {"sensor.biggy_temp": [_DEAD.isoformat(), restart.isoformat()],
              "sensor.porch_temp": [_bc(14, 10).isoformat(), restart.isoformat()]}          # heard at 14:10, really
    assert SR.reports(h, now=_bc(14, 18)) == {"window_s": 3600, **capped}
    assert SR.reports(h, now=_bc(14, 23)) == {"window_s": 3600, **capped}
    assert SR.reports(h, now=_bc(15, 7)) == {"window_s": 3600, **capped}  # the porch's shown until 15:10, not 15:15
    assert SR.reports(h, now=_bc(16, 22)) == {"window_s": 3600}
    _settings(h, 2)                                                      # 2 hours: the state alone shows it until 16:15
    assert SR.reports(h, now=_bc(16, 0)) == {"window_s": 7200, **capped}
    assert SR.reports(h, now=_bc(16, 22)) == {"window_s": 7200}


def test_a_bridge_clock_behind_or_ahead_never_hides_a_live_reading(monkeypatch) -> None:
    """The review's probe: the bridge's clock 3 hours behind Home Assistant's, 3 hours ahead, or right. Its values are
    never compared raw: the live device (Entry Outside, heard at 14:17) is never capped, at 1, 2, 4 and 6 hours; the
    dead one is capped at its true 2026-11-19 on Home Assistant's clock; a device that has not spoken since the
    restart at its true 14:10."""
    for skew in (timedelta(hours=-3), timedelta(0), timedelta(hours=3)):
        for hours in SR.WINDOW_HOURS:
            h, by = _bridge(monkeypatch, skew)
            _settings(h, hours)
            assert SR.reports(h, now=_bc(14, 16)) == {"window_s": hours * 3600}, (skew, hours)
            _speak(by, "entry", _bc(14, 17), skew)
            got = SR.reports(h, now=_bc(14, 19))
            assert got == {"window_s": hours * 3600, "sensor.biggy_temp": [_DEAD.isoformat(), _bc(14, 15).isoformat()],
                           "sensor.porch_temp": [_bc(14, 10).isoformat(), _bc(14, 15).isoformat()]}, (skew, hours, got)
            _speak(by, "entry", _bc(14, 21), skew)                       # it speaks again: still never capped
            assert "sensor.entry_temp" not in SR.reports(h, now=_bc(14, 22)), (skew, hours)


def _devices(monkeypatch, vias):
    """The device registry: {device id: the device it is linked through (its bridge)}."""
    from homeassistant.helpers import device_registry as dr
    devs = {d: SimpleNamespace(id=d, via_device_id=v) for d, v in vias.items()}
    monkeypatch.setattr(dr, "async_get", lambda _h: SimpleNamespace(devices=devs), raising=False)


def test_two_bridges_on_one_mqtt_entry_each_keep_their_own_clock(monkeypatch) -> None:
    """The review's two-bridges probe: Home Assistant's MQTT integration is one entry for both Zigbee2MQTT bridges, A
    on time and B 3 hours behind; the lag is learnt per bridge (the device registry's link), so after the restart at
    14:15 no live sensor on either is capped wrongly, and each bridge's quiet and dead devices are capped at their true
    times once that bridge has spoken, not before."""
    devs = {"a_live": "bridge_a", "a_dead": "bridge_a", "b_live": "bridge_b", "b_quiet": "bridge_b", "b_dead": "bridge_b"}
    _devices(monkeypatch, devs)
    _registry(monkeypatch, [(f"sensor.{d}_temp", d, "mqtt_entry", "mqtt", None) for d in devs]
              + [(f"sensor.{d}_seen", d, "mqtt_entry", "mqtt", "diagnostic", _Z2M_SEEN) for d in devs])
    restart, behind = _bc(14, 15), {"bridge_a": timedelta(0), "bridge_b": timedelta(hours=-3)}
    heard = {"a_live": restart + timedelta(seconds=30), "a_dead": _DEAD, "b_live": restart + timedelta(seconds=40),
             "b_quiet": _bc(14, 5), "b_dead": _DEAD}
    sts = [_s(f"sensor.{d}_temp", "temperature", max(restart, at)) for d, at in heard.items()]
    sts += [_s(f"sensor.{d}_seen", "timestamp", max(restart, at), state=(at + behind[devs[d]]).isoformat()) for d, at in heard.items()]
    h, by = _hass(sts), {x.entity_id: x for x in sts}
    assert SR.reports(h, now=_bc(14, 16)) == {"window_s": 3600}, "no change watched yet: no cap"
    _speak(by, "a_live", _bc(14, 17))                                    # bridge A speaks: only A's clock is known
    assert SR.reports(h, now=_bc(14, 18)) == {"window_s": 3600, "sensor.a_dead_temp": [_DEAD.isoformat(), restart.isoformat()]}
    _speak(by, "b_live", _bc(14, 19), skew=behind["bridge_b"])          # bridge B speaks, its clock 3 hours behind
    got = SR.reports(h, now=_bc(14, 20))
    assert got == {"window_s": 3600, "sensor.a_dead_temp": [_DEAD.isoformat(), restart.isoformat()],
                   "sensor.b_dead_temp": [_DEAD.isoformat(), restart.isoformat()],
                   "sensor.b_quiet_temp": [_bc(14, 5).isoformat(), restart.isoformat()]}, got
    assert set(h.data[SR.DOMAIN][SR._DATA]["clocks"]["lags"]) == {("via", "bridge_a"), ("via", "bridge_b")}


def test_the_bridge_s_lag_survives_a_late_message(monkeypatch) -> None:
    """The lag is the smallest of the watched changes (a message's delay is never below zero): one written 7 minutes
    late moves nothing; the device not heard since the restart stays capped at its true 14:10, not 7 minutes later."""
    h, by = _bridge(monkeypatch)
    SR.reports(h, now=_bc(14, 16))
    _speak(by, "entry", _bc(14, 17), late=timedelta(seconds=1))
    _speak(by, "biggy", _bc(14, 17), late=timedelta(minutes=7))         # a message 7 minutes late, at 14:24
    got = SR.reports(h, now=_bc(14, 25))
    assert got["sensor.porch_temp"] == [(_bc(14, 10) + timedelta(seconds=1)).isoformat(), _bc(14, 15).isoformat()], got
    assert "sensor.biggy_temp" not in got and "sensor.entry_temp" not in got, "a device heard is never capped"
    assert h.data[SR.DOMAIN][SR._DATA]["clocks"]["lags"][("z2m", "mqtt")] in ([timedelta(seconds=1), timedelta(minutes=7)],
                                                                              [timedelta(minutes=7), timedelta(seconds=1)])


def test_a_last_seen_only_ever_makes_a_reading_older(monkeypatch) -> None:
    """The cap never carries: a reading 70 minutes old with a last_seen a minute ago is not shown; one carried by its
    humidity is capped at the last_seen too, never older than its own time; a last_seen within SAME_REPORT_S of the
    reading is the same report (nothing sent); one that is not a time, has no zone, is unknown, or is another
    integration's on the same device caps nothing. Every last seen here was watched changing (a tick before)."""
    seen = lambda d: ("sensor." + d + "_seen", d, "z", "mqtt", "diagnostic", _Z2M_SEEN)  # noqa: E731
    _registry(monkeypatch, [("sensor.a_t", "a", "z", "mqtt", None), seen("a"),
                            ("sensor.b_t", "b", "z", "mqtt", None), ("sensor.b_rh", "b", "z", "mqtt", None), seen("b"),
                            ("sensor.c_t", "c", "z", "mqtt", None), seen("c"),
                            ("sensor.k_t", "k", "z", "mqtt", None), ("sensor.k_rh", "k", "z", "mqtt", None), seen("k"),
                            *[(f"sensor.{d}_t", d, "z", "mqtt", None) for d in "degh"], *[seen(d) for d in "deg"],
                            ("sensor.h_seen", "h", "tpl", "template", "diagnostic", _Z2M_SEEN)])
    now, m = _bc(16, 22), lambda n: _bc(16, 22) - timedelta(minutes=n)
    sec = lambda n: now - timedelta(seconds=n)  # noqa: E731
    sts = [_s("sensor.a_t", "temperature", m(70)), _s("sensor.a_seen", "timestamp", m(1), state=m(1).isoformat()),
           _s("sensor.b_t", "temperature", m(200)), _s("sensor.b_rh", "humidity", m(5)),
           _s("sensor.b_seen", "timestamp", m(40), state=m(40).isoformat()),
           _s("sensor.c_t", "temperature", m(10)), _s("sensor.c_seen", "timestamp", m(11), state=m(11).isoformat()),
           # The review's P2: own 30 s ago, last seen 130 s ago (the same report), humidity now: never older than own.
           _s("sensor.k_t", "temperature", sec(30)), _s("sensor.k_rh", "humidity", now),
           _s("sensor.k_seen", "timestamp", sec(130), state=sec(130).isoformat()),
           *[_s(f"sensor.{d}_t", "temperature", m(10)) for d in "degh"],
           _s("sensor.d_seen", "timestamp", m(1), state="not a time"),
           _s("sensor.e_seen", "timestamp", m(1), state="2026-11-19T16:40:00"),
           _s("sensor.g_seen", "timestamp", m(1), state="unknown"),
           _s("sensor.h_seen", "timestamp", m(1), state="2026-11-19T16:40:00+00:00")]
    h = _hass(sts)
    was = {x.entity_id: x.state for x in sts}
    for x in sts:                                                         # a tick before, each last seen older
        if x.entity_id.endswith("_seen") and x.state[:1].isdigit():
            x.state = "2026-12-25T00:00:00+00:00"
    SR.reports(h, now=m(100))
    for x in sts:
        x.state = was[x.entity_id]
    assert SR.reports(h, now=now) == {"window_s": 3600, "sensor.b_t": m(40).isoformat(),            # carried, capped
                                      "sensor.b_rh": [m(40).isoformat(), m(5).isoformat()],          # its own, capped
                                      "sensor.k_rh": [sec(30).isoformat(), now.isoformat()]}         # never below own


def test_at_4_and_6_hours_a_steady_reading_still_ends_6_hours_after_its_own_report(monkeypatch) -> None:
    """The carry stops at own + 6 h - window, so at every window the reading ends 6 hours after its own report; at
    6 hours the carry gives nothing (it ends there by its own time)."""
    _registry(monkeypatch, [("sensor.a_temp", "a", "z", "mqtt", None), ("sensor.a_rh", "a", "z", "mqtt", None)])
    h = _hass([_st("sensor.a_temp", "temperature", 330), _st("sensor.a_rh", "humidity", 2)])
    _settings(h, 4)
    assert SR.reports(h, now=_NOW) == {"window_s": 14400, "sensor.a_temp": _at(330 - (SR.CARRY_S - 14400) // 60)}
    _settings(h, 6)
    assert SR.reports(h, now=_NOW) == {"window_s": 21600}


def test_what_counts_as_a_device_s_last_seen() -> None:
    """Zigbee2MQTT's and Z-Wave JS's last seen; never a last restart or boot, an uptime, a next alarm, a last seen
    that is no diagnostic timestamp (Bermuda's area last seen is a room name), or one disabled."""
    e = lambda eid="sensor.x", **kw: SimpleNamespace(**{"entity_id": eid, "disabled_by": None, "device_class": None,  # noqa: E731
                                                       "original_device_class": "timestamp", "entity_category": "diagnostic",
                                                       "translation_key": None, "unique_id": "", **kw})
    yes = [e(unique_id="0x00124b0029aa1234_last_seen_zigbee2mqtt"), e(translation_key="last_seen", unique_id="3967.12.statistics_last_seen"),
           e(unique_id="node-lastSeen"), e(original_device_class=None, device_class="timestamp", unique_id="a_last_seen")]
    no = [e(translation_key="last_restart", unique_id="shellyplus-last_restart"), e(unique_id="esp_last_boot"),
          e(unique_id="unifi_uptime"), e(entity_category=None, unique_id="phone_next_alarm"),
          e(entity_category=None, unique_id="my_last_seen"), e(original_device_class=None, unique_id="bermuda_aa_area_last_seen"),
          e(unique_id="0x00_last_seen_zigbee2mqtt", disabled_by="integration"), e("binary_sensor.x", unique_id="x_last_seen"),
          e(unique_id="lastseenx"), e(unique_id="blast_seen")]
    assert all(SR.is_last_seen(x) for x in yes) and not any(SR.is_last_seen(x) for x in no)


def test_the_window_is_one_house_setting() -> None:
    """Settings → Atlas: 1, 2, 4 or 6 hours, 1 unless the owner picks; anything else stored reads as the default. The
    panel offers the same choices and its default before the integration says is the same hour."""
    assert DEFAULT_SETTINGS["atlas_reading_fresh_h"] == 1 and SR.WINDOW_HOURS == (1, 2, 4, 6)
    h = SimpleNamespace()
    assert SR.window_s(h) == 3600
    for v, want in ((2, 7200), (6, 21600), (3, 3600), (True, 3600), ("2", 3600), (None, 3600)):
        _settings(h, v)
        assert SR.window_s(h) == want, v
    src = (_ROOT / "custom_components" / "padspan_ha" / "sensor_reports.py").read_text(encoding="utf-8")
    assert "FRESH_S" not in src.replace("fresh_s", ""), "no hour of its own"
    st = _code(_WWW / "views" / "settings.js")
    assert '[[1, t("1 hour")], ...[2, 4, 6].map(h => [h, t("{hours} hours", { hours: h })])]' in st
    assert "atlas_reading_fresh_h: Number(freshSel.value)" in st
    assert DEFAULT_SETTINGS["atlas_reading_fresh_h"] * 3600 * 1000 == 60 * 60 * 1000   # light_codes.js READING_FRESH_MS


class _Bus:
    def __init__(self):
        self.listening = []

    def async_listen(self, event, fn):
        self.listening.append((event, fn))
        return lambda: self.listening.remove((event, fn))


def _conn():
    return SimpleNamespace(subscriptions={}, send_message=MagicMock(), send_result=MagicMock())


async def test_one_timer_and_one_computation_for_every_subscriber(monkeypatch) -> None:
    """Several screens subscribe: one timer, one registry listener, one computation a tick; each told; the last to
    leave stops them all, nothing left behind. The device map is made again only after the registry changes."""
    monkeypatch.setattr(SR.websocket_api, "event_message", lambda i, p: {"id": i, "event": p}, raising=False)
    timers = []
    ev = types.ModuleType("homeassistant.helpers.event")

    def _track(_h, cb, every):
        timers.append(cb)
        return lambda: timers.remove(cb)
    ev.async_track_time_interval = _track
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    _registry(monkeypatch, [])
    maps, computed, jobs, tasks = [], [], [], []
    real_map, real_compute = SR.device_map_of, SR.compute
    monkeypatch.setattr(SR, "device_map_of", lambda e, v=None: maps.append(1) or real_map(e, v))
    monkeypatch.setattr(SR, "compute", lambda st, m, now=None, fresh_s=None, clocks=None: computed.append(1) or real_compute(st, m, now, fresh_s, clocks))
    real = datetime.now(timezone.utc)                                    # the tick reads the clock itself
    states = [SimpleNamespace(entity_id="sensor.bath_temp", state="22.17", attributes={"device_class": "temperature"},
                              last_updated=real - timedelta(minutes=75), last_reported=real - timedelta(minutes=1))]
    h = _hass(states)
    h.data, h.bus = {}, _Bus()

    async def _job(fn, *a):                        # Home Assistant's executor: the walks run there
        jobs.append(getattr(fn, "__name__", "job"))
        return fn(*a)
    h.async_add_executor_job = _job
    h.async_create_task = tasks.append

    async def tick():
        timers[0](None)
        while tasks:
            await tasks.pop(0)
    a, b = _conn(), _conn()
    await SR.ws_sensor_reports(h, a, {"id": 7, "type": "padspan_ha/sensor_reports"})
    await SR.ws_sensor_reports(h, b, {"id": 3, "type": "padspan_ha/sensor_reports"})
    assert len(timers) == 1 and len(h.bus.listening) == 2 and len(computed) == 1 and len(maps) == 1   # entity and device registry
    assert [c.args[0]["event"] for c in a.send_message.call_args_list] == [{"window_s": 3600, "sensor.bath_temp": states[0].last_reported.isoformat()}]
    assert b.send_message.call_args.args[0]["event"] == a.send_message.call_args.args[0]["event"], "the second is told at once, nothing computed"
    await tick()
    assert len(jobs) == 3, "the map and each computation in the executor"
    assert len(computed) == 2 and len(maps) == 1 and a.send_message.call_count == 1, "nothing changed: nothing sent"
    h.bus.listening[0][1](SimpleNamespace(data={"action": "update"}))     # the entity registry changed
    states[0].last_reported = datetime.now(timezone.utc)
    await tick()
    assert len(maps) == 2 and a.send_message.call_count == 2 and b.send_message.call_count == 2
    # The owner picks 2 hours in Settings: the next tick tells every open page, no reload of Home Assistant.
    h.data[SR.DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"atlas_reading_fresh_h": 2})
    await tick()
    assert a.send_message.call_args.args[0]["event"]["window_s"] == 7200 and b.send_message.call_count == 3
    a.subscriptions[7]()
    assert len(timers) == 1, "one subscriber left: still running"
    b.subscriptions[3]()
    assert timers == [] and h.bus.listening == [] and h.data[SR.DOMAIN][SR._DATA]["subs"] == {}


def test_the_command_is_registered_read_only_and_a_read_for_sample_mode() -> None:
    ws = (_ROOT / "custom_components" / "padspan_ha" / "websocket.py").read_text(encoding="utf-8")
    assert "websocket_api.async_register_command(hass, ws_sensor_reports)" in ws
    src = (_ROOT / "custom_components" / "padspan_ha" / "sensor_reports.py").read_text(encoding="utf-8")
    for word in ("async_set", "async_save", "Store(", "call_service", "require_admin"):
        assert word not in src, word
    assert " sensor_reports " in (_WWW / "panel.js").read_text(encoding="utf-8"), "panel.js READS: a read"


def _code(p: Path) -> str:
    return "\n".join(ln for ln in p.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith(("//", "*", "/*")))


# A sensor reading's age: last_changed read on the same line as a temperature, humidity or reading word, or as an
# hour; and an hour-long freshness window of a file's own.
_READING = re.compile(r"last_(?:changed|updated|reported)[^\n]*(?:isTemp|isHumidity|temperature|humidity|readout|reading|FRESH|3600)"
                      r"|(?:isTemp|isHumidity|temperature|humidity|readout|reading|FRESH)[^\n]*last_(?:changed|updated|reported)", re.I)
_OWN_HOUR = re.compile(r"\b\w*FRESH\w*\s*=\s*(?:60\s*\*\s*60\s*\*\s*1000|3600000|3600e3)\b")


def test_every_reader_of_a_reading_age_goes_through_the_one_rule() -> None:
    """Walk the panel's code: no file but light_codes.js reads a reading's age or keeps an hour of its own; the
    files that show readings ask readingFresh; gatherLights stamps sensors with reportedAt."""
    bad = []
    for p in sorted(_WWW.rglob("*.js")):
        rel = p.relative_to(_WWW).as_posix()
        if rel.startswith(("vendor/", "lib/")) or rel == "views/light_codes.js":
            continue
        for i, ln in enumerate(_code(p).splitlines(), 1):
            if _OWN_HOUR.search(ln) or (_READING.search(ln) and "readingFresh" not in ln and "reportedAt" not in ln
                                        and "freshByReportOnly" not in ln):
                bad.append(f"{rel}: {ln.strip()[:140]}")
    # Sample data and the demo's states are a reading's source, not a reader of its age.
    bad = [b for b in bad if not b.startswith(("estate.js:", "sample_house.js:"))]
    assert not bad, "a reading's age read outside light_codes.js readingFresh:\n" + "\n".join(bad)
    lc = _code(_WWW / "views" / "light_codes.js")
    assert "export const READING_FRESH_MS = 60 * 60 * 1000;" in lc and "export function readingFresh(l, nowMs){" in lc
    for rel, n in (("views/iso_lights.js", 4), ("views/live_aboard_house.js", 1), ("views/atlas_heatmap.js", 1)):
        assert _code(_WWW / rel).count("readingFresh(") >= n, rel
    assert lc.count("readingFresh(l, now)") == 1, "healthOf's fresh kind asks the same rule"
    lm = _code(_WWW / "views" / "lights_map.js")
    assert 'last_changed:  eid.startsWith("sensor.") ? reportedAt(states[eid], reports && reports[eid])' in lm


def test_every_host_hands_gather_lights_the_reports() -> None:
    for rel, word in (("lights_panel.js", "this.state._sensorReports"), ("views/maps.js", "ctx.state._sensorReports"),
                      ("views/rooms.js", "st._sensorReports")):
        src = _code(_WWW / rel)
        at = src.index("gatherLights(")
        assert word in src[at:at + 500], rel


def test_the_replay_and_the_report_follow_the_window() -> None:
    """House activity's replay draws by the house's window (its own times, the live window); the usage report says a
    window other than 1 hour, once."""
    ha = _code(_WWW / "views" / "house_activity.js")
    assert "{ window_s: (ctx.state._sensorReports || {}).window_s }" in ha
    assert T._overview_features({"atlas_reading_fresh_h": 1}) == {}
    assert T._overview_features({"atlas_reading_fresh_h": 2}) == {"ov_atlas": ["reading_2h"]}
    assert T._overview_features({"atlas_reading_fresh_h": True}) == {}
    assert {"reading_2h", "reading_4h", "reading_6h"} <= set(T.OVERVIEW_SET["ov_atlas"])


def test_the_report_word_is_allowed_and_said_in_the_summary() -> None:
    assert T.event_allowed("reading_reported:shown") and not T.event_allowed("reading_reported:sensor.bath_temp")
    lp = _code(_WWW / "lights_panel.js")
    assert lp.count('event:"reading_reported:shown"') == 1 and "freshByReportOnly(l, st[l.entity_id], now)" in lp
    summary = (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")
    assert '("reading_reported:", ' in summary
