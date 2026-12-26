# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security in PadSpan's entities, in a real Home Assistant.

A labelled device's entities as every signed-in user reads them (get_states):
with the switch off they carry its address, PadSpan ID and signal as always;
the administrator's press takes those out at once, with no poll and no
restart, and the room stays, while a distance sensor for one receiver goes
unavailable; pressed off again, they are back. And every
entity class in the package, found as Home Assistant's own Entity, writes its
attributes only through its @shown_to_everyone list.
"""

from __future__ import annotations

import asyncio
import importlib
import pkgutil

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity

from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY

from .conftest import DOMAIN, call

ADDR = "AA:BB:CC:DD:EE:01"
SRC = "C4:7C:8D:6A:12:34"           # a receiver, by its Bluetooth address
K = "ble:" + ADDR
OBJ = {
    "key": K, "kind": "ble", "address": ADDR, "padspan_id": "ps_0123456789ab", "user_label": "Keys",
    "rssi": -61.5, "tx_power": -59, "age_s": 2.0, "sources": [{"source": SRC, "rssi": -61.5, "age_s": 2.0}],
    "_source_rssi": {SRC: -61.5}, "room": "Kitchen", "room_confidence": 0.8, "rssi_margin_confidence": 0.6,
}
RADIO = {"address", "padspan_id", "rssi", "sources", "tx_power", "scanner"}


async def _labelled_device(hass) -> dict[str, str]:
    """The coordinator hears the labelled device once; its entities, by kind (area, distance, receiver, tracker)."""
    dom = hass.data[DOMAIN]
    for _ in range(200):            # the device list decides the entities' ids (entity_identity.registry_ready)
        if DATA_DEVICE_REGISTRY in dom:
            break
        await asyncio.sleep(0.05)
    dom["presence_coordinator"].async_set_updated_data({K: dict(OBJ)})
    await hass.async_block_till_done()
    ids: dict[str, str] = {}
    for e in er.async_get(hass).entities.values():
        if e.platform != DOMAIN:
            continue
        for kind, end in (("area", "__area"), ("distance", "__distance"), ("receiver", "__dist__" + SRC.replace(":", "_")),
                          ("tracker", "__tracker")):
            if e.unique_id.endswith(end):
                ids[kind] = e.entity_id
    assert set(ids) == {"area", "distance", "receiver", "tracker"}, ids
    return ids


async def _seen_by(client, ids: dict[str, str]) -> dict[str, dict]:
    states = (await call(client, {"type": "get_states"}))["result"]
    by_id = {s["entity_id"]: s for s in states}
    return {kind: by_id[eid] for kind, eid in ids.items()}


async def test_the_switch_takes_the_radio_data_out_of_the_entities_at_once(hass, admin, member):
    ids = await _labelled_device(hass)
    before = await _seen_by(member, ids)
    assert before["area"]["attributes"]["address"] == ADDR and before["tracker"]["attributes"]["rssi"] == -61.5
    assert before["receiver"]["attributes"]["scanner"] == SRC

    assert (await call(admin, {"type": "padspan_ha/settings_set", "enhanced_security": True}))["success"]
    on = await _seen_by(member, ids)
    for kind, state in on.items():
        assert not RADIO & set(state["attributes"]), (kind, state["attributes"])
        if kind != "receiver":
            assert state["state"] == before[kind]["state"], kind      # the room, the distance: as they were
    # A distance sensor for one receiver is that receiver's reading in metres: unavailable while the switch is on.
    assert before["receiver"]["state"] not in ("unavailable", "unknown") and on["receiver"]["state"] == "unavailable"
    assert on["area"]["attributes"]["last_room"] == "Kitchen" and on["tracker"]["attributes"]["user_label"] == "Keys"
    assert ADDR not in str(on)
    # A receiver's sensor is named after the receiver, so its friendly_name may hold the receiver's address (the
    # Settings card says so); nothing else does.
    assert SRC not in str([{k: v for k, v in s["attributes"].items() if k != "friendly_name"} for s in on.values()])

    assert (await call(admin, {"type": "padspan_ha/settings_set", "enhanced_security": False}))["success"]
    off = await _seen_by(member, ids)
    assert off["area"]["attributes"]["address"] == ADDR and off["receiver"]["attributes"]["rssi"] == -61.5
    assert off["receiver"]["state"] == before["receiver"]["state"]


async def test_on_with_no_choice_on_record_hides_nothing_until_keep_it_on(hass, admin, member):
    """A house that had the switch on before presses were recorded (a first run of 0.38.270-0.38.367, every stable
    up to 0.38.360): its entities are as with the switch off while the one question is due; "Keep it on" takes the
    radio data out at once, with no poll and no restart (ws_common.entities_hidden)."""
    ids = await _labelled_device(hass)
    await hass.data[DOMAIN]["settings"].async_set(enhanced_security=True, enhanced_security_ask="due",
                                                  enhanced_security_presses=[])
    hass.data[DOMAIN]["presence_coordinator"].async_set_updated_data({K: dict(OBJ)})
    await hass.async_block_till_done()
    due = await _seen_by(member, ids)
    assert due["area"]["attributes"]["address"] == ADDR and due["tracker"]["attributes"]["rssi"] == -61.5
    assert due["receiver"]["state"] not in ("unavailable", "unknown") and due["receiver"]["attributes"]["scanner"] == SRC

    assert (await call(admin, {"type": "padspan_ha/settings_set", "enhanced_security_ask": "kept"}))["success"]
    kept = await _seen_by(member, ids)
    for kind, state in kept.items():
        assert not RADIO & set(state["attributes"]), (kind, state["attributes"])
    assert kept["receiver"]["state"] == "unavailable" and kept["area"]["state"] == due["area"]["state"]


def test_every_entity_class_in_the_package_writes_its_attributes_through_its_list():
    """Each module of the package imported, each class of its own that is a Home Assistant Entity: its
    extra_state_attributes carries @shown_to_everyone (entity_attributes.py), and none of the package's classes
    writes state_attributes, capability_attributes or _attr_extra_state_attributes past it.
    tests/test_entity_attributes_secure.py holds what each one's list lets through."""
    import custom_components.padspan_ha as pkg

    found: dict[str, type] = {}
    for m in pkgutil.walk_packages(pkg.__path__, pkg.__name__ + "."):
        mod = importlib.import_module(m.name)
        for c in vars(mod).values():
            if isinstance(c, type) and c.__module__ == mod.__name__ and issubclass(c, Entity):
                found[c.__name__] = c
    assert {"PadSpanAreaSensor", "PadSpanDeviceTracker", "PadSpanTeamLight", "PadSpanGuestHome"} <= set(found), found
    for name, cls in found.items():
        prop = next(vars(k)["extra_state_attributes"] for k in cls.__mro__ if "extra_state_attributes" in vars(k))
        assert getattr(getattr(prop, "fget", None), "shown_to_everyone", None) is not None, name
        for k in cls.__mro__:
            if k.__module__.startswith(pkg.__name__):
                assert not {"state_attributes", "capability_attributes", "_attr_extra_state_attributes"} & set(vars(k)), \
                    (name, k.__name__)
