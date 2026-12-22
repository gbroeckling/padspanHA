# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""MQTT publish (Settings: mqtt_publish_enabled): padspan/devices/<label>/...

The label went into the topic with only spaces replaced. "#" and "+" are
wildcards a publish topic may not contain, so a label like "Tag #2" made the
publish raise — and the try wrapped the whole loop, so every device after it
stopped publishing, every poll, logged only at debug. "/" split a label into
topic levels.
"""

from __future__ import annotations

import sys
import types
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator, mqtt_topic_slug


def test_topics_people_already_use_do_not_move():
    assert mqtt_topic_slug("Alex's Keys") == "alex's_keys"
    assert mqtt_topic_slug("Ölfass") == "ölfass"
    assert mqtt_topic_slug("Car-1") == "car-1"


def test_characters_a_topic_cannot_carry_are_replaced():
    for label in ("Tag #2", "Dog + Cat", "Bag/Left"):
        slug = mqtt_topic_slug(label)
        assert not any(c in slug for c in "#+/"), slug


@pytest.mark.asyncio
async def test_one_failing_device_does_not_stop_the_rest(monkeypatch):
    hass = MagicMock()
    hass.config.components = {"mqtt"}
    st = MagicMock()
    st.data = {"mqtt_publish_enabled": True}
    hass.data = {DOMAIN: {DATA_SETTINGS: st}}
    coord = PresenceCoordinator(hass)
    sent = []

    async def _publish(h, topic, payload, retain=False):
        if topic.startswith("padspan/devices/first/"):
            raise ValueError("broker said no")
        sent.append(topic)
    mod = types.ModuleType("homeassistant.components.mqtt")
    mod.async_publish = _publish
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)
    result = {"a": {"user_label": "First", "room": "Hall"}, "b": {"user_label": "Tag #2", "room": "Den"}}
    await coord._async_mqtt_publish(result)
    assert "padspan/devices/tag__2/state" in sent and "padspan/devices/tag__2/area" in sent


@pytest.mark.asyncio
async def test_away_and_distance_match_the_ha_sensors(monkeypatch):
    """home used a fixed 300 s, /area kept the last room while the HA Area
    sensor said not_home, and /distance (advertised in Manage) was never
    sent because nothing set obj["distance"]."""
    hass = MagicMock()
    hass.config.components = {"mqtt"}
    st = MagicMock()
    st.data = {"mqtt_publish_enabled": True, "ble_away_timeout_s": 900}
    hass.data = {DOMAIN: {DATA_SETTINGS: st}}
    coord = PresenceCoordinator(hass)
    sent = {}

    async def _publish(h, topic, payload, retain=False):
        sent[topic] = payload
    mod = types.ModuleType("homeassistant.components.mqtt")
    mod.async_publish = _publish
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)
    result = {"ble:A": {"user_label": "Here", "room": "Hall", "kind": "ble", "age_s": 5, "rssi": -60},
              "ble:B": {"user_label": "Gone", "room": "Den", "kind": "ble", "age_s": 99999, "rssi": -80}}
    await coord._async_mqtt_publish(result)
    assert sent["padspan/devices/here/area"] == "Hall" and "padspan/devices/here/distance" in sent
    assert sent["padspan/devices/gone/area"] == "not_home" and "padspan/devices/gone/distance" not in sent
    import json
    assert json.loads(sent["padspan/devices/gone/state"])["home"] is False


def _mqtt_stub(monkeypatch, sent, connected):
    mod = types.ModuleType("homeassistant.components.mqtt")

    async def _publish(h, topic, payload, retain=False):
        sent.append(topic)
    mod.async_publish = _publish
    if connected is not None:
        def _is_connected(h):
            if connected == "not set up":
                raise KeyError("mqtt")          # hass.data[DATA_MQTT] missing: MQTT not set up
            return connected
        mod.is_connected = _is_connected
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)


def _coord_publishing(components=("mqtt",)):
    hass = MagicMock()
    hass.config.components = set(components)
    st = MagicMock()
    st.data = {"mqtt_publish_enabled": True}
    hass.data = {DOMAIN: {DATA_SETTINGS: st}}
    return PresenceCoordinator(hass)


@pytest.mark.asyncio
@pytest.mark.parametrize("state", [False, "not set up"])
async def test_mqtt_down_skips_the_round_and_counts_it_once(monkeypatch, state):
    """The opt-in reports: one install counted up to 116,291 failed publishes a day, every device on every update,
    while Home Assistant's MQTT was not set up or not connected. Now nothing is tried, and the round counts once."""
    from custom_components.padspan_ha import telemetry
    sent, bumped = [], []
    monkeypatch.setattr(telemetry, "bump", lambda h, name, *a, **k: bumped.append(name))
    _mqtt_stub(monkeypatch, sent, state)
    coord = _coord_publishing()
    result = {k: {"user_label": f"Tag {k}", "room": "Hall"} for k in "abcde"}
    await coord._async_mqtt_publish(result)
    assert sent == []
    assert bumped == ["mqtt_publish_skipped"]


@pytest.mark.asyncio
async def test_mqtt_connected_publishes_every_device(monkeypatch):
    from custom_components.padspan_ha import telemetry
    sent, bumped = [], []
    monkeypatch.setattr(telemetry, "bump", lambda h, name, *a, **k: bumped.append(name))
    _mqtt_stub(monkeypatch, sent, True)
    coord = _coord_publishing()
    await coord._async_mqtt_publish({"a": {"user_label": "Keys", "room": "Hall"}, "b": {"user_label": "Bag", "room": "Den"}})
    assert "padspan/devices/keys/state" in sent and "padspan/devices/bag/area" in sent
    assert bumped == ["mqtt_publish_ok"]                    # one round that reached the broker, nothing failed


def _mqtt_watched(monkeypatch):
    """homeassistant.components.mqtt as a module that writes down every name taken from it: an import of it."""
    taken = []
    mod = types.ModuleType("homeassistant.components.mqtt")

    def _take(name):
        if not name.startswith("__"):
            taken.append(name)
        raise AttributeError(name)
    mod.__getattr__ = _take
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)
    return taken


@pytest.mark.asyncio
async def test_mqtt_not_loaded_is_never_imported(monkeypatch):
    """A Home Assistant without MQTT, publishing on: PadSpan's import of homeassistant.components.mqtt was the first,
    so it loaded the package on the event loop and Home Assistant logged "Detected blocking call to listdir ... by
    integration 'mqtt'" at every start (a test Home Assistant, with 0.38.332, 0.38.360 and 0.38.370). Publishing,
    ESPresense and Tasmota now ask whether MQTT is loaded before they import it; the round still counts as skipped."""
    from custom_components.padspan_ha import telemetry
    from custom_components.padspan_ha.espresense_mqtt import EspresenseMqtt
    from custom_components.padspan_ha.presence_coordinator import mqtt_ready
    from custom_components.padspan_ha.tasmota_ble import TasmotaBle
    bumped = []
    monkeypatch.setattr(telemetry, "bump", lambda h, name, *a, **k: bumped.append(name))
    taken = _mqtt_watched(monkeypatch)
    coord = _coord_publishing(components=("sensor", "mqtt_statestream"))   # not MQTT itself
    await coord._async_mqtt_publish({"a": {"user_label": "Keys", "room": "Hall"}})
    await EspresenseMqtt(coord.hass).async_start()
    await TasmotaBle(coord.hass).async_start()
    assert taken == []
    assert bumped == ["mqtt_publish_skipped"]
    assert mqtt_ready(coord.hass) is False and taken == []


@pytest.mark.asyncio
async def test_mqtt_loaded_the_feeds_subscribe(monkeypatch):
    subscribed = []
    mod = types.ModuleType("homeassistant.components.mqtt")

    async def _sub(hass, topic, cb, qos=0):
        subscribed.append(topic)
        return lambda: None
    mod.async_subscribe = _sub
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)
    from custom_components.padspan_ha.espresense_mqtt import EspresenseMqtt
    from custom_components.padspan_ha.tasmota_ble import TasmotaBle
    hass = _coord_publishing().hass
    await EspresenseMqtt(hass).async_start()
    await TasmotaBle(hass).async_start()
    assert subscribed == ["espresense/devices/#", "espresense/rooms/#", "stat/+/BLE", "tele/+/BLE"]


def test_the_skip_is_in_the_report_vocabulary():
    from custom_components.padspan_ha import telemetry
    assert telemetry.event_allowed("mqtt_publish_skipped")


@pytest.mark.asyncio
async def test_the_opt_in_pieces_ok_recovered_and_why_it_failed(monkeypatch):
    """A round that reached the broker counts ok; the first one after MQTT was down counts recovered (once); a failed
    publish says why (ha: Home Assistant refused it, value: a topic or payload, other)."""
    from custom_components.padspan_ha import telemetry
    from custom_components.padspan_ha.presence_coordinator import mqtt_fail_kind
    bumped = []
    monkeypatch.setattr(telemetry, "bump", lambda h, name, *a, **k: bumped.append(name))
    state = {"up": False}
    mod = types.ModuleType("homeassistant.components.mqtt")

    async def _publish(h, topic, payload, retain=False):
        if topic.startswith("padspan/devices/bad/"):
            raise ValueError("no")
    mod.async_publish = _publish
    mod.is_connected = lambda h: state["up"]
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)
    coord = _coord_publishing()
    result = {"a": {"user_label": "Keys", "room": "Hall"}, "b": {"user_label": "Bad", "room": "Den"}}
    await coord._async_mqtt_publish(result)                 # down
    state["up"] = True
    await coord._async_mqtt_publish(result)                 # back: ok, recovered; Bad fails (value)
    await coord._async_mqtt_publish(result)                 # ok again, no second recovered
    assert bumped == ["mqtt_publish_skipped",
                      "mqtt_publish_failed", "mqtt_publish_failed_kind:value", "mqtt_publish_ok", "mqtt_publish_recovered",
                      "mqtt_publish_failed", "mqtt_publish_failed_kind:value", "mqtt_publish_ok"]

    class HomeAssistantError(Exception):
        pass

    class ServiceValidationError(HomeAssistantError):
        pass
    assert mqtt_fail_kind(HomeAssistantError("MQTT not set up")) == "ha"
    assert mqtt_fail_kind(ServiceValidationError("x")) == "ha"
    assert mqtt_fail_kind(TypeError("x")) == "value" and mqtt_fail_kind(RuntimeError("x")) == "other"
    for w in ("mqtt_publish_ok", "mqtt_publish_recovered", "mqtt_publish_failed_kind:ha",
              "mqtt_publish_failed_kind:value", "mqtt_publish_failed_kind:other"):
        assert telemetry.event_allowed(w), w


def test_the_summary_has_an_mqtt_section():
    import importlib.util
    import pathlib
    p = pathlib.Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py"
    spec = importlib.util.spec_from_file_location("telemetry_summary_mqtt", p)
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    latest = {"a": {"features": {"mqtt_publish_enabled": True}, "version": "x"}, "b": {"features": {}}, "me": {"features": {"mqtt_publish_enabled": True}}}
    reports = [{"install_id": "a", "usage": {"mqtt_publish_ok": 90, "mqtt_publish_skipped": 10, "mqtt_publish_recovered": 1,
                                             "mqtt_publish_failed": 3, "mqtt_publish_failed_kind:ha": 3}},
               {"install_id": "me", "usage": {"mqtt_publish_ok": 500}}]
    out = "\n".join(ts.mqtt_section(latest, reports, {"me"}))
    assert "installs publishing now                  1  / 2" in out
    assert "ok 90 (1 installs), skipped 10 (1 installs), recovered 1 (1 installs), failed 3 (1 installs)" in out
    assert "failed, why: ha 3, value 0, other 0" in out and "10.0 %  of 100" in out


@pytest.mark.asyncio
async def test_nothing_labelled_counts_nothing_even_while_mqtt_is_down(monkeypatch):
    """The real-HA test: a house with publishing on and no labelled device would read 100 % skipped (a down round
    counted, a connected one never). With nothing to publish there is no round at all."""
    from custom_components.padspan_ha import telemetry
    sent, bumped = [], []
    monkeypatch.setattr(telemetry, "bump", lambda h, name, *a, **k: bumped.append(name))
    _mqtt_stub(monkeypatch, sent, False)
    coord = _coord_publishing()
    await coord._async_mqtt_publish({"a": {"room": "Hall"}, "b": {"user_label": "", "room": "Den"}})
    assert sent == [] and bumped == []
