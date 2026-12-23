# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security in PadSpan's entities, in a real Home Assistant.

A labelled device's entities as every signed-in user reads them (get_states):
with the switch off they carry its address, PadSpan ID and signal as always;
the administrator's press takes those out at once, with no poll and no
restart, and the room stays; pressed off again, they are back.
"""

from __future__ import annotations

import asyncio

from homeassistant.helpers import entity_registry as er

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
        assert state["state"] == before[kind]["state"], kind          # the room, the distance: as they were
    assert on["area"]["attributes"]["last_room"] == "Kitchen" and on["tracker"]["attributes"]["user_label"] == "Keys"
    assert ADDR not in str(on)
    # A receiver's sensor is named after the receiver, so its friendly_name may hold the receiver's address (the
    # Settings card says so); nothing else does.
    assert SRC not in str([{k: v for k, v in s["attributes"].items() if k != "friendly_name"} for s in on.values()])

    assert (await call(admin, {"type": "padspan_ha/settings_set", "enhanced_security": False}))["success"]
    off = await _seen_by(member, ids)
    assert off["area"]["attributes"]["address"] == ADDR and off["receiver"]["attributes"]["rssi"] == -61.5
