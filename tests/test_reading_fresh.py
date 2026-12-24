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
    return SimpleNamespace(states=SimpleNamespace(async_all=lambda domain=None: [s for s in states if s.entity_id.startswith(f"{domain}.")],
                                                  get=by.get))


def _registry(monkeypatch, devices):
    """The entity registry: {device_id: [entity ids]}."""
    from homeassistant.helpers import entity_registry as er
    ents = {e: SimpleNamespace(entity_id=e, device_id=d) for d, es in devices.items() for e in es}
    monkeypatch.setattr(er, "async_get", lambda _h: SimpleNamespace(entities=ents), raising=False)


def test_a_reading_holds_while_its_device_keeps_giving(monkeypatch) -> None:
    """The owner's wall: a Matter outlet's temperature held at 22.17 for 75 minutes (Home Assistant wrote nothing:
    last_reported was last_updated), while the same outlet's humidity came 6 minutes ago."""
    states = [_st("sensor.bath_temp", "temperature", 75, 75), _st("sensor.bath_rh", "humidity", 6, 6),
              _st("button.bath_identify", None, 1, state="unknown"),                 # Home Assistant's, never the device's
              # A Zigbee2MQTT sensor: its device's last_seen 2 minutes ago, the temperature itself 90.
              _st("sensor.shed_temp", "temperature", 90), _st("sensor.shed_last_seen", "timestamp", 2),
              # A device gone quiet: every sensor of it over the hour; and one whose other sensor went unavailable.
              _st("sensor.flood_temp", "temperature", 1150, 1150), _st("sensor.flood_battery", "battery", 1150),
              _st("sensor.gone_temp", "temperature", 80), _st("sensor.gone_rh", "humidity", 1, state="unavailable"),
              _st("sensor.own", "temperature", 75, 1), _st("sensor.same", "temperature", 5, 5),
              _st("sensor.power", "power", 75, 1)]
    _registry(monkeypatch, {"bath": ["sensor.bath_temp", "sensor.bath_rh", "button.bath_identify"],
                            "shed": ["sensor.shed_temp", "sensor.shed_last_seen"],
                            "flood": ["sensor.flood_temp", "sensor.flood_battery"], "gone": ["sensor.gone_temp", "sensor.gone_rh"]})
    got = SR.reports(_hass(states))
    at = lambda m: (_NOW - timedelta(minutes=m)).isoformat()  # noqa: E731
    assert got == {"sensor.bath_temp": at(6), "sensor.shed_temp": at(2), "sensor.own": at(1)}, got
    assert SR.REPORTED_CLASSES == ("temperature", "humidity")


def test_without_a_registry_each_reading_goes_by_its_own_report(monkeypatch) -> None:
    from homeassistant.helpers import entity_registry as er

    def _no(_h):
        raise RuntimeError("no registry")
    monkeypatch.setattr(er, "async_get", _no, raising=False)
    h = _hass([_st("sensor.bath_temp", "temperature", 75, 1), _st("sensor.bath_rh", "humidity", 80, 3),
               _st("sensor.same", "temperature", 5, 5), _st("sensor.old_ha", "temperature", 75),
               _st("binary_sensor.door", "temperature", 75, 1)])
    assert SR.reports(h) == {"sensor.bath_temp": (_NOW - timedelta(minutes=1)).isoformat(),
                             "sensor.bath_rh": (_NOW - timedelta(minutes=3)).isoformat()}


async def test_the_subscription_answers_now_and_then_only_when_something_changed(monkeypatch) -> None:
    monkeypatch.setattr(SR.websocket_api, "event_message", lambda i, p: {"id": i, "event": p}, raising=False)
    ticks = []
    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_track_time_interval = lambda _h, cb, every: ticks.append((cb, every)) or "unsub"
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    _registry(monkeypatch, {})
    states = [_st("sensor.bath_temp", "temperature", 75, 1)]
    conn = SimpleNamespace(subscriptions={}, send_message=MagicMock(), send_result=MagicMock())
    await SR.ws_sensor_reports(_hass(states), conn, {"id": 7, "type": "padspan_ha/sensor_reports"})
    conn.send_result.assert_called_once_with(7)
    assert conn.subscriptions[7] == "unsub", "the timer goes with the subscription"
    assert ticks and ticks[0][1] == timedelta(seconds=SR.REPORT_EVERY_S) and SR.REPORT_EVERY_S <= 300
    assert [c.args[0]["event"] for c in conn.send_message.call_args_list] == [
        {"sensor.bath_temp": (_NOW - timedelta(minutes=1)).isoformat()}]
    tick = ticks[0][0]
    tick(None)
    assert conn.send_message.call_count == 1, "nothing changed: nothing sent"
    states[0].last_reported = _NOW
    tick(None)
    assert conn.send_message.call_count == 2 and conn.send_message.call_args.args[0]["event"] == {"sensor.bath_temp": _NOW.isoformat()}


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
