# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A phone's entities go by its PadSpan ID, in a real Home Assistant (entity_identity.move_to_padspan_ids).

Home Assistant shows every entity's unique_id and every device's identifiers to everyone signed in, and an older
version named a phone added by its key after that key, its IRK. Here a registry as that version left it, with the
owner's own name, icon, area and hidden state on an entity and a state already recorded, is loaded by today's code:
the hidden ids go by the PadSpan ID before any entity is made, the entity_ids, customisations and history stay, no
second entity appears when the phone is heard, and a second run changes nothing. Then the way back and forth: an
older version run after this one makes a second entity beside each renamed one; back on this version the renamed
one stays the phone's and the older version's is set aside, kept, under an id without the IRK.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

import pytest
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_storage

from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY

from .conftest import DOMAIN

HEX = "0123456789abcdef0123456789abcdef"     # a made-up IRK
KEY = f"irk:{HEX}"
PID = "ps_00000000a001"
SRC = "scanner_example_kitchen"
ENDS = {"tracker": ("device_tracker", "phone"), "area": ("sensor", "phone_area"),
        f"dist__{SRC}": ("sensor", f"phone_distance_{SRC}")}
OBJ = {"key": KEY, "kind": "private_ble", "padspan_id": PID, "canonical_id": KEY, "user_label": "Phone",
       "address": "5A:11:22:33:44:55", "rssi": -60.0, "_source_rssi": {SRC: -60.0}, "room": "Kitchen", "age_s": 1.0}


@pytest.fixture(autouse=True)
def _custom_integrations(recorder_mock, enable_custom_integrations) -> None:
    """conftest's, with Home Assistant's recorder first: it must start before Home Assistant does, and
    enable_custom_integrations starts it. The history test reads what it recorded."""


@pytest.fixture
def hass_storage():
    """PadSpan's own device list holding the phone, saved under its PadSpan ID with its IRK as one of its keys."""
    devices = {PID: {"padspan_id": PID, "created_at": "2026-11-20T20:04:25+00:00", "label": "Phone",
                     "labeled_at": "2026-11-20T20:04:25+00:00", "device_type": "unknown",
                     "identities": [{"kind": "irk", "value": KEY}], "merged_from": [], "meta": {}}}
    stored = {"padspan_ha.devices": {"version": 1, "minor_version": 1, "key": "padspan_ha.devices",
                                     "data": {"version": 1, "devices": devices}}}
    with mock_storage(stored) as data:
        yield data


async def _entry(hass) -> MockConfigEntry:
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "websocket_api", {})
    entry = MockConfigEntry(domain=DOMAIN, title="PadSpan HA", data={})
    entry.add_to_hass(hass)
    return entry


def _register(hass, entry, uid_of, device_ids, suffix="") -> dict[str, er.RegistryEntry]:
    """The phone's device and its three entities as a version left them: {end: entry}."""
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers=device_ids, name="Phone",
                                                 manufacturer="PadSpan HA", model="BLE Presence Tracker")
    ents = er.async_get(hass)
    return {end: ents.async_get_or_create(domain, DOMAIN, uid_of(end), suggested_object_id=obj + suffix,
                                          config_entry=entry, device_id=dev.id, has_entity_name=True)
            for end, (domain, obj) in ENDS.items()}


async def _start(hass, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(200):            # the device list loads in the background; the renaming runs as it does
        if DATA_DEVICE_REGISTRY in hass.data[DOMAIN]:
            break
        await asyncio.sleep(0.05)
    assert DATA_DEVICE_REGISTRY in hass.data[DOMAIN]


async def _hear_the_phone(hass) -> None:
    hass.data[DOMAIN]["presence_coordinator"].async_set_updated_data({KEY: dict(OBJ)})
    await hass.async_block_till_done()


def _padspan_entities(hass) -> dict[str, str]:
    """A label's entities, {entity_id: unique_id} (the Vacation Mode and guest sensors are the house's)."""
    return {e.entity_id: e.unique_id for e in er.async_get(hass).entities.values()
            if e.platform == DOMAIN and str(e.unique_id).startswith("padspan_ha__")}


async def test_an_old_registry_goes_by_the_padspan_id_and_keeps_the_rest(recorder_mock, hass, hass_storage):  # noqa: PLR0915
    from homeassistant.components.recorder import history

    entry = await _entry(hass)
    old = _register(hass, entry, lambda end: f"padspan_ha__irk_{HEX}__{end}", {(DOMAIN, KEY)})
    ents = er.async_get(hass)
    kitchen = ar.async_get(hass).async_create("Kitchen")
    area_eid = old["area"].entity_id
    ents.async_update_entity(area_eid, name="Where the phone is", icon="mdi:cellphone", area_id=kitchen.id,
                             hidden_by=er.RegistryEntryHider.USER)
    mine = ents.async_get(area_eid)
    start = dt_util.utcnow() - timedelta(minutes=1)
    hass.states.async_set(area_eid, "Hall")             # recorded before the update
    await hass.async_block_till_done()
    await recorder_mock.async_block_till_done()
    hass.states.async_remove(area_eid)                  # a state no entity wrote would keep the entity from being added
    await hass.async_block_till_done()

    await _start(hass, entry)
    now = _padspan_entities(hass)
    for end, e in old.items():                          # the same entity_ids, the PadSpan ID in the hidden id
        assert now[e.entity_id] == f"padspan_ha__{PID}__{end}", end
    after = ents.async_get(area_eid)
    assert (after.id, after.name, after.icon, after.area_id, after.hidden_by, after.device_id) == \
        (mine.id, mine.name, mine.icon, mine.area_id, mine.hidden_by, mine.device_id)
    device = dr.async_get(hass).async_get(mine.device_id)
    assert device.identifiers == {(DOMAIN, PID)}
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert HEX not in str(now) + str([d.identifiers for d in devices])

    # Heard again: the same entities are live, and no second one is made beside any of them.
    await _hear_the_phone(hass)
    after_heard = _padspan_entities(hass)
    assert {eid: uid for eid, uid in after_heard.items() if eid in now} == now
    added = sorted(set(after_heard) - set(now))
    assert added == ["sensor.phone_distance"], added    # the one the old registry never had, under the PadSpan ID
    assert after_heard["sensor.phone_distance"] == f"padspan_ha__{PID}__distance"
    assert hass.states.get(area_eid).state == "Kitchen"
    assert hass.states.get(old["tracker"].entity_id).state == "Kitchen"

    # The history from before the update is the same entity's history.
    await hass.async_block_till_done()
    await recorder_mock.async_block_till_done()
    hist = await recorder_mock.async_add_executor_job(
        lambda: history.state_changes_during_period(hass, start, None, entity_id=area_eid))
    assert [s.state for s in hist[area_eid]][:1] == ["Hall"] and "Kitchen" in [s.state for s in hist[area_eid]]

    # Each carries this version's mark in its own registry options: the renamed ones, and the one made new.
    assert all(ents.async_get(eid).options.get(DOMAIN, {}).get("padspan_id_naming") for eid in after_heard), \
        {eid: dict(ents.async_get(eid).options) for eid in after_heard}

    # A second run finds nothing to do.
    from custom_components.padspan_ha.entity_identity import move_to_padspan_ids
    assert move_to_padspan_ids(hass, hass.data[DOMAIN][DATA_DEVICE_REGISTRY]) == {
        "renamed": 0, "aside": 0, "devices": 0}
    assert _padspan_entities(hass) == after_heard


async def test_back_from_an_older_version_the_renamed_entities_stay_the_phone_s(hass, hass_storage):
    """This version renamed them (and marked them so); an older one, run after it, made a second set named after the
    IRK (device_tracker.phone_2 ...). Back on this version: the renamed ones are the phone's, live; the second set
    keeps its entity_ids, no longer provided, under the PadSpan ID with a number after it. Nothing is deleted."""
    entry = await _entry(hass)
    kept = _register(hass, entry, lambda end: f"padspan_ha__{PID}__{end}", {(DOMAIN, PID)})
    for e in kept.values():                         # as this version left them
        er.async_get(hass).async_update_entity_options(e.entity_id, DOMAIN, {"padspan_id_naming": True})
    second = {end: er.async_get(hass).async_get_or_create(
        domain, DOMAIN, f"padspan_ha__irk_{HEX}__{end}", suggested_object_id=obj, config_entry=entry,
        device_id=kept[end].device_id, has_entity_name=True) for end, (domain, obj) in ENDS.items()}
    assert {e.entity_id for e in second.values()} == {f"{e.entity_id}_2" for e in kept.values()}

    await _start(hass, entry)
    await _hear_the_phone(hass)
    now = _padspan_entities(hass)
    for end in ENDS:
        assert now[kept[end].entity_id] == f"padspan_ha__{PID}__{end}"
        assert now[second[end].entity_id] == f"padspan_ha__{PID}__{end}__2"
        assert hass.states.get(kept[end].entity_id).state not in (None, "unavailable", "unknown"), end
    assert hass.states.get(kept["tracker"].entity_id).state == "Kitchen"
    assert HEX not in str(now)
    assert set(now) - {e.entity_id for e in (*kept.values(), *second.values())} == {"sensor.phone_distance"}


async def test_one_an_older_version_named_by_the_padspan_id_gives_way_to_the_one_it_ran(hass, hass_storage):
    """0.38.370 named a phone it knew only by its address after that address's saved PadSpan ID (device_tracker.phone
    ...), then, once it knew the phone's IRK, a second set after the IRK (device_tracker.phone_2 ...), the one it ran
    and automations use. Neither carries this version's mark: the second set takes the PadSpan ID and stays live,
    and the address-era set is set aside, kept. Nothing is deleted."""
    entry = await _entry(hass)
    early = _register(hass, entry, lambda end: f"padspan_ha__{PID}__{end}", {(DOMAIN, PID)})
    ran = {end: er.async_get(hass).async_get_or_create(
        domain, DOMAIN, f"padspan_ha__irk_{HEX}__{end}", suggested_object_id=obj, config_entry=entry,
        device_id=early[end].device_id, has_entity_name=True) for end, (domain, obj) in ENDS.items()}

    await _start(hass, entry)
    await _hear_the_phone(hass)
    now = _padspan_entities(hass)
    for end in ENDS:
        assert now[ran[end].entity_id] == f"padspan_ha__{PID}__{end}", end
        assert now[early[end].entity_id] == f"padspan_ha__{PID}__{end}__2", end
        assert hass.states.get(ran[end].entity_id).state not in (None, "unavailable", "unknown"), end
    assert HEX not in str(now)


def _reports_against_padspan(caplog) -> list[str]:
    """What Home Assistant logged telling the owner to report a bug to PadSpan (its frame helper, on a call it has
    deprecated: from 2026.9, device_registry.async_get_device)."""
    return [r.getMessage() for r in caplog.records
            if r.levelno >= logging.WARNING and "custom integration 'padspan_ha'" in r.getMessage()]


async def test_the_rename_asks_home_assistant_nothing_it_warns_about(hass, hass_storage, caplog, monkeypatch):
    """The first start after the update renames the devices too, and from Home Assistant 2026.9 the old way of asking
    which device holds an identifier logged a warning telling the owner to report a bug to PadSpan. Both questions the
    rename asks are asked here: is the PadSpan ID held by another device (it is: an older version made one under it),
    and which PadSpan ID with a number after it is free. Home Assistant says nothing against PadSpan, the old device
    takes the free one without its IRK, and a second run changes nothing."""
    from homeassistant.helpers import frame

    from custom_components.padspan_ha.entity_identity import move_to_padspan_ids

    monkeypatch.setattr(frame, "_REPORTED_INTEGRATIONS", set())     # said once a process: an earlier test may have
    entry = await _entry(hass)
    devs = dr.async_get(hass)
    held = devs.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, PID)}, name="Phone")
    old = devs.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, KEY)}, name="Phone (old)")
    caplog.clear()
    await _start(hass, entry)
    assert devs.async_get(old.id).identifiers == {(DOMAIN, f"{PID}__2")}
    assert devs.async_get(held.id).identifiers == {(DOMAIN, PID)}
    assert move_to_padspan_ids(hass, hass.data[DOMAIN][DATA_DEVICE_REGISTRY]) == {
        "renamed": 0, "aside": 0, "devices": 0}
    assert _reports_against_padspan(caplog) == []


def _marked(hass, eid) -> bool:
    return bool((dict(er.async_get(hass).async_get(eid).options).get(DOMAIN) or {}).get("padspan_id_naming"))


async def test_a_set_made_while_new_entities_are_off_carries_the_mark(hass, hass_storage):
    """With the entry's "Enable newly added entities" off, Home Assistant makes the phone's entities disabled and
    never runs them. Their registry entries carry this version's mark all the same (it comes with the options Home
    Assistant asks for as it makes each entry), so once turned on they stay the phone's before any an older version
    makes beside them."""
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "websocket_api", {})
    entry = MockConfigEntry(domain=DOMAIN, title="PadSpan HA", data={}, pref_disable_new_entities=True)
    entry.add_to_hass(hass)
    await _start(hass, entry)
    await _hear_the_phone(hass)
    made = _padspan_entities(hass)
    assert made
    for eid in made:
        assert er.async_get(hass).async_get(eid).disabled_by is not None and _marked(hass, eid), eid


async def test_an_entity_deleted_and_made_again_carries_the_mark(hass, hass_storage):
    """Deleted by the owner while PadSpan was unloaded, then made again as the phone is heard: Home Assistant brings
    the entry back from its deleted ones, with the mark it kept or with the options it asks for again."""
    entry = await _entry(hass)
    await _start(hass, entry)
    await _hear_the_phone(hass)
    assert _marked(hass, "sensor.phone_area")
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    er.async_get(hass).async_remove("sensor.phone_area")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await _hear_the_phone(hass)
    assert _marked(hass, "sensor.phone_area")
