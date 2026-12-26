# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""A device is never named by a phone's key in words that leave the administrators' own screens
(entity_identity.device_words): a Follow alert's title and message, on a room change (also one the 60 s cooldown held
and sent later) and on arrive or leave, the label of each event on Home Assistant's bus (padspan_room_change,
padspan_device_arrived, padspan_device_departed), and a new device's name in Home Assistant (ha_device_name). An ESPresense phone
with no alias is named by its key (espresense_mqtt: the device id, irk:<hex>); its alert names it by its PadSpan ID, as
its link, entities and tag id do. A named phone and a device whose id is no key keep their words. Whether an alert goes,
to whom, and its link are unchanged. Keys are made up for the run."""
from __future__ import annotations

import json
import sys
import types
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import entity_identity as EI
from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY, DOMAIN
from custom_components.padspan_ha.device_registry import key_padspan_id
from tests.test_alert_links import ADDR, KEY, FOLLOW, House, Ids, tap
from tests.test_follow_arrive_depart_alerts import _make_coordinator

_HEX = "00112233445566778899aabbccddeeff"
IRK = f"irk:{_HEX}"
ESP = f"ble:IRK:{_HEX.upper()}"


class Saved(Ids):
    """The device registry with the devices it holds (padspan_id_of asks it for the ID's device)."""
    def get(self, pid):
        return pid in self.ids.values() or None


def _coord(monkeypatch, reg=None, under=ADDR):
    h = House(monkeypatch)
    coord = _make_coordinator({under: {"on_arrive": True, "on_depart": True, "on_room_change": True,
                                       "notify_service": "notify.mobile_app_pixel"}})
    h.hass.data[DOMAIN] = {**coord.hass.data[DOMAIN], **h.hass.data[DOMAIN], DATA_DEVICE_REGISTRY: reg}
    coord.hass = h.hass
    return h, coord


def _words(h) -> str:
    return json.dumps([(c[2].get("title"), c[2].get("message")) for c in h.calls]).lower()


@pytest.mark.parametrize("key", [IRK, ESP])
async def test_an_espresense_phone_with_no_alias_is_named_by_its_padspan_id(monkeypatch, key):
    h, coord = _coord(monkeypatch, reg=Ids())
    obj = {"name": IRK, "room": "Hall", "address": ADDR}          # ESPresense: no alias, its device id as its name
    coord._known_objs = {key: obj}
    coord._pending_room_changes = [(key, "Hall", "Kitchen")]
    await coord._process_room_alerts(3000.0, {key: obj})
    pid = key_padspan_id(key)
    assert [c[2]["title"] for c in h.calls] == [f"PadSpan: {pid} moved"]
    assert _HEX not in _words(h) and "irk:" not in _words(h)
    assert h.links() == [tap(f"/padspan-ha?follow={pid}")]          # the link as before


async def test_a_held_room_change_sent_later_with_only_the_key_names_no_key(monkeypatch):
    h, coord = _coord(monkeypatch, reg=Saved(**{ESP: "ps_0a1b2c3d4e5f"}), under=ESP)
    coord._known_objs = {}
    coord._room_alert_reported = {ESP: "Hall"}
    coord._room_alert_held = {ESP: "Kitchen"}
    coord._alert_last_sent = {f"{ESP}:room": 1000.0}
    await coord._flush_held_room_alerts(3000.0, {})                  # the phone gone from result and _known_objs
    assert [c[2]["title"] for c in h.calls] == ["PadSpan: ps_0a1b2c3d4e5f moved"]
    assert _HEX not in _words(h)


async def test_arrive_and_leave_with_a_label_that_is_a_key_name_no_key(monkeypatch):
    h, coord = _coord(monkeypatch, reg=Ids())
    obj = {"user_label": ESP, "room": "Hall", "address": ADDR}
    await coord._run_automations({IRK}, set(), {IRK: obj}, now=1000.0)
    await coord._run_automations(set(), {IRK}, {IRK: obj}, now=2000.0)
    pid = key_padspan_id(IRK)
    assert [c[2]["title"] for c in h.calls] == [f"PadSpan: {pid} arrived", f"PadSpan: {pid} left"]
    assert _HEX not in _words(h)


def _fired(hass, event: str) -> list[dict]:
    return [c.args[1] for c in hass.bus.async_fire.call_args_list if c.args and c.args[0] == event]


@pytest.mark.parametrize("key", [IRK, ESP])
async def test_a_room_change_event_names_a_phone_whose_only_name_is_its_key_by_its_padspan_id(monkeypatch, key):
    """padspan_room_change, which automations and anyone listening on Home Assistant's bus get: its label is the
    device's words, as the phone's alert, entities and tag id go by. A named phone keeps its name."""
    from unittest.mock import MagicMock  # noqa: PLC0415
    from custom_components.padspan_ha.tag_integration import TagIntegration  # noqa: PLC0415

    async def _scan(_hass, tag_id, device_id=None, context=None):
        return None
    monkeypatch.setitem(sys.modules, "homeassistant.components.tag", SimpleNamespace(async_scan_tag=_scan))
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_DEVICE_REGISTRY: Ids()}}
    ti = TagIntegration(hass)
    assert await ti._emit_room_change(key, "Hall", "Kitchen", {key: {"name": key, "room": "Kitchen"}}, 1000.0)
    assert await ti._emit_room_change(key, "Kitchen", "Hall", {}, 1100.0)          # held, sent with only the key
    assert await ti._emit_room_change(key, "Hall", "Den", {key: {"user_label": "Pixel 8"}}, 1200.0)
    labels = [d["label"] for d in _fired(hass, "padspan_room_change")]
    assert labels == [key_padspan_id(key), key_padspan_id(key), "Pixel 8"]
    assert _HEX not in json.dumps(labels).lower()


async def test_the_arrive_and_leave_events_name_no_key(monkeypatch):
    h, coord = _coord(monkeypatch, reg=Ids())
    obj = {"user_label": ESP, "room": "Hall", "address": ADDR}
    await coord._run_automations({IRK}, set(), {IRK: obj}, now=1000.0)
    await coord._run_automations(set(), {IRK}, {IRK: obj}, now=2000.0)
    pid = key_padspan_id(IRK)
    assert [d["label"] for d in _fired(coord.hass, "padspan_device_arrived")] == [pid]
    assert [d["label"] for d in _fired(coord.hass, "padspan_device_departed")] == [pid]


async def test_a_named_phone_and_a_device_whose_id_is_no_key_are_unchanged(monkeypatch):
    h, coord = _coord(monkeypatch, reg=Ids())
    named = {"name": "Pixel 8", "room": "Hall", "address": ADDR}
    plain = {"name": "", "room": "Hall", "address": ADDR}             # no name: its id, an address, as ever
    coord._known_objs = {IRK: named, KEY: plain}
    coord._pending_room_changes = [(IRK, "Hall", "Kitchen"), (KEY, "Hall", "Kitchen")]
    await coord._process_room_alerts(3000.0, {IRK: named, KEY: plain})
    assert [c[2]["title"] for c in h.calls] == ["PadSpan: Pixel 8 moved", f"PadSpan: {KEY} moved"]
    h, coord = _coord(monkeypatch, reg=Ids(**{KEY: "ps_0a1b2c3d4e5f"}))
    obj = {"user_label": "Keys", "room": "Hall", "address": ADDR}
    await coord._run_automations({KEY}, set(), {KEY: obj}, now=1000.0)
    assert [c[2]["title"] for c in h.calls] == ["PadSpan: Keys arrived"] and h.links() == [tap(FOLLOW)]
    assert [d["label"] for d in _fired(coord.hass, "padspan_device_arrived")] == ["Keys"]


def test_device_words_itself():
    hass = SimpleNamespace(data={DOMAIN: {DATA_DEVICE_REGISTRY: Saved(**{IRK: "ps_0a1b2c3d4e5f"})}})
    assert EI.device_words(hass, IRK, IRK) == "ps_0a1b2c3d4e5f"
    assert EI.device_words(hass, IRK, f"Phone {ESP}") == "ps_0a1b2c3d4e5f"
    assert EI.device_words(hass, IRK, "") == "ps_0a1b2c3d4e5f"           # nothing but the key
    assert EI.device_words(hass, IRK, "Pixel 8") == "Pixel 8"
    assert EI.device_words(hass, KEY, KEY) == KEY and EI.device_words(hass, KEY, "Keys") == "Keys"


def _devices(monkeypatch, devices):
    dr = types.ModuleType("homeassistant.helpers.device_registry")
    dr.async_get = lambda _h: SimpleNamespace(devices={i: d for i, d in enumerate(devices)})
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.device_registry", dr)
    import homeassistant.helpers as HH
    monkeypatch.setattr(HH, "device_registry", dr, raising=False)


def test_a_new_device_is_never_named_by_a_phones_key_and_an_old_one_keeps_its_name(monkeypatch):
    hass = SimpleNamespace(data={DOMAIN: {DATA_DEVICE_REGISTRY: Ids()}})
    ident = {(DOMAIN, "ps_x")}
    _devices(monkeypatch, [])
    assert EI.ha_device_name(hass, ESP, IRK, ident) == key_padspan_id(ESP)            # new: its PadSpan ID
    _devices(monkeypatch, [SimpleNamespace(identifiers=ident, name=key_padspan_id(ESP))])
    assert EI.ha_device_name(hass, ESP, IRK, ident) == key_padspan_id(ESP)            # and at every start after
    # Named by the key by an older version: not renamed in this version (said in the review).
    _devices(monkeypatch, [SimpleNamespace(identifiers=ident, name=IRK)])
    assert EI.ha_device_name(hass, ESP, IRK, ident) == IRK
    assert EI.ha_device_name(hass, KEY, "Keys", ident) == "Keys"
    assert EI.ha_device_name(hass, KEY, KEY, ident) == KEY


def test_the_tracker_and_the_sensors_name_their_device_through_it():
    from pathlib import Path
    cc = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    for f, n in (("device_tracker.py", 1), ("sensor.py", 3)):
        src = (cc / f).read_text(encoding="utf-8")
        assert src.count('"name": ha_device_name(getattr(self, "hass", None), self._key, self._label(), identifiers),') == n, f
        assert '"name": self._label(),' not in src, f
