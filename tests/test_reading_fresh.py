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
    return SimpleNamespace(states=SimpleNamespace(async_all=_all, get=by.get))


def _registry(monkeypatch, entries):
    """The entity registry: [(entity_id, device_id, config_entry_id, platform, entity_category)]."""
    from homeassistant.helpers import entity_registry as er
    ents = {e: SimpleNamespace(entity_id=e, device_id=d, config_entry_id=c, platform=p, entity_category=cat, disabled_by=None)
            for e, d, c, p, cat in entries}
    monkeypatch.setattr(er, "async_get", lambda _h: SimpleNamespace(entities=ents), raising=False)


_at = lambda m: (_NOW - timedelta(minutes=m)).isoformat()  # noqa: E731


def test_an_outlet_s_steady_temperature_holds_while_its_humidity_reports(monkeypatch) -> None:
    """The owner's wall: a Matter outlet's temperature held at 22.17 for 75 minutes (Home Assistant wrote nothing:
    last_reported was last_updated), while the same outlet's humidity came 6 minutes ago: it stays shown."""
    _registry(monkeypatch, [("sensor.bath_temp", "bath", "m1", "matter", None), ("sensor.bath_rh", "bath", "m1", "matter", None),
                            ("binary_sensor.bath_occupancy", "bath", "m1", "matter", None)])
    h = _hass([_st("sensor.bath_temp", "temperature", 75, 75), _st("sensor.bath_rh", "humidity", 6, 6),
               _st("binary_sensor.bath_occupancy", None, 20)])
    assert SR.reports(h, now=_NOW) == {"sensor.bath_temp": _at(6)}


def test_a_relay_node_s_uptime_never_keeps_a_dead_thermometer_alive(monkeypatch) -> None:
    """An ESPHome node relaying a BLE thermometer whose battery died: the node's uptime and Wi-Fi signal (diagnostic)
    go on every minute; the thermometer's last number goes to "–" after its hour, as before."""
    _registry(monkeypatch, [("sensor.node_ble_temp", "node", "e1", "esphome", None), ("sensor.node_ble_rh", "node", "e1", "esphome", None),
                            ("sensor.node_uptime", "node", "e1", "esphome", "diagnostic"),
                            ("sensor.node_wifi_signal", "node", "e1", "esphome", "diagnostic")])
    h = _hass([_st("sensor.node_ble_temp", "temperature", 70, 70), _st("sensor.node_ble_rh", "humidity", 70, 70),
               _st("sensor.node_uptime", "duration", 1, 1), _st("sensor.node_wifi_signal", "signal_strength", 1, 1)])
    assert SR.reports(h, now=_NOW) == {}


def test_a_reading_carried_by_its_device_stops_six_hours_after_its_own_report(monkeypatch) -> None:
    """The humidity reports on; the temperature itself last reported 5.5 hours ago: carried, but only so far that the
    panel's hour ends six hours after its own report; 7 hours old: not carried at all."""
    _registry(monkeypatch, [("sensor.a_temp", "a", "z", "mqtt", None), ("sensor.a_rh", "a", "z", "mqtt", None),
                            ("sensor.b_temp", "b", "z", "mqtt", None), ("sensor.b_rh", "b", "z", "mqtt", None)])
    h = _hass([_st("sensor.a_temp", "temperature", 330), _st("sensor.a_rh", "humidity", 2),
               _st("sensor.b_temp", "temperature", 420), _st("sensor.b_rh", "humidity", 2)])
    got = SR.reports(h, now=_NOW)
    assert got == {"sensor.a_temp": _at(330 - (SR.CARRY_S - SR.FRESH_S) // 60)}, got   # 30 minutes ago: shown 30 more
    assert SR.CARRY_S == 6 * 3600 and SR.FRESH_S == 3600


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
    assert SR.reports(h, now=_NOW) == {"sensor.own": _at(1)}
    assert SR.REPORTED_CLASSES == ("temperature", "humidity")


def test_without_a_registry_each_reading_goes_by_its_own_report(monkeypatch) -> None:
    from homeassistant.helpers import entity_registry as er

    def _no(_h):
        raise RuntimeError("no registry")
    monkeypatch.setattr(er, "async_get", _no, raising=False)
    h = _hass([_st("sensor.bath_temp", "temperature", 75, 1), _st("sensor.bath_rh", "humidity", 80, 3),
               _st("sensor.same", "temperature", 5, 5), _st("sensor.old_ha", "temperature", 75),
               _st("binary_sensor.door", "temperature", 75, 1)])
    assert SR.reports(h, now=_NOW) == {"sensor.bath_temp": _at(1), "sensor.bath_rh": _at(3)}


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
    monkeypatch.setattr(SR, "device_map_of", lambda e: maps.append(1) or real_map(e))
    monkeypatch.setattr(SR, "compute", lambda st, m, now=None: computed.append(1) or real_compute(st, m, now))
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
    assert len(timers) == 1 and len(h.bus.listening) == 1 and len(computed) == 1 and len(maps) == 1
    assert [c.args[0]["event"] for c in a.send_message.call_args_list] == [{"sensor.bath_temp": states[0].last_reported.isoformat()}]
    assert b.send_message.call_args.args[0]["event"] == a.send_message.call_args.args[0]["event"], "the second is told at once, nothing computed"
    await tick()
    assert len(jobs) == 3, "the map and each computation in the executor"
    assert len(computed) == 2 and len(maps) == 1 and a.send_message.call_count == 1, "nothing changed: nothing sent"
    h.bus.listening[0][1](SimpleNamespace(data={"action": "update"}))     # the entity registry changed
    states[0].last_reported = datetime.now(timezone.utc)
    await tick()
    assert len(maps) == 2 and a.send_message.call_count == 2 and b.send_message.call_count == 2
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


def test_the_report_word_is_allowed_and_said_in_the_summary() -> None:
    assert T.event_allowed("reading_reported:shown") and not T.event_allowed("reading_reported:sensor.bath_temp")
    lp = _code(_WWW / "lights_panel.js")
    assert lp.count('event:"reading_reported:shown"') == 1 and "freshByReportOnly(l, st[l.entity_id], now)" in lp
    summary = (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")
    assert '("reading_reported:", ' in summary
