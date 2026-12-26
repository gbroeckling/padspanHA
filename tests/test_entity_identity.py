# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One label on two keys (the phone wizard names a phone's iBeacon key and
its IRK the same; naming a device copies the label onto several keys).

- The Area/Distance sensors re-targeted only when a NEW key appeared, so once
  both were known they stayed on the one that went quiet (not_home) while
  the tracker followed the live one.
- The unique_id came from whichever key polled first, so a restart with the
  other key fresher created a second set of entities (device_tracker.phone_2).
- Entities created before PadSpan's device list loaded were named after the
  plain address instead of the saved id.
"""

from __future__ import annotations

import asyncio
import functools
import sys
import types
from collections import OrderedDict
from unittest.mock import MagicMock

import pytest

import tests.conftest  # noqa: F401  (HA stubs)
from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY, DATA_SETTINGS, DOMAIN


_ENT_REG = MagicMock()


@pytest.fixture(autouse=True)
def _stubs(monkeypatch):
    mod = sys.modules["homeassistant.components.sensor"]
    monkeypatch.setattr(mod, "SensorStateClass", types.SimpleNamespace(MEASUREMENT="measurement"), raising=False)
    from homeassistant.helpers import entity_registry as er
    monkeypatch.setattr(er, "async_get", lambda h: _ENT_REG, raising=False)


def _boot(data, registry=True, registered=(), known_pids=(), resolves=None):
    from custom_components.padspan_ha import device_tracker as T, sensor as S
    coord = MagicMock()
    listeners = []
    coord.async_add_listener = lambda cb: (listeners.append(cb), (lambda: None))[1]
    st = MagicMock()
    st.data = {}
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: st}}
    if registry:
        reg = MagicMock()
        reg.get = lambda pid: {"padspan_id": pid} if pid in known_pids else None
        reg.resolve = lambda key: (resolves or {}).get(key)
        hass.data[DOMAIN][DATA_DEVICE_REGISTRY] = reg
    coord.hass = hass
    coord.data = data
    hass.data[DOMAIN]["presence_coordinator"] = coord
    _ENT_REG.async_get_entity_id = lambda domain, platform, uid: "x" if uid in registered else None
    added = []

    async def go():
        await S.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e))
        await T.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e))
    asyncio.run(go())
    return added, coord, listeners


_IRK = {"kind": "private_ble", "user_label": "Phone", "room": "Kitchen", "address": "5A:11:22:33:44:55",
        "_source_rssi": {"proxy_kitchen": -60}}
_IB = {"kind": "ibeacon", "user_label": "Phone", "room": "Kitchen", "address": "ibeacon:u:1:2",
       "_source_rssi": {"proxy_kitchen": -61}}


def _uids(added):
    return sorted(e.unique_id for e in added)


def test_the_same_entities_whichever_key_is_fresher_at_startup():
    a, _, _ = _boot({"irk:abc": {**_IRK, "age_s": 1}, "ibeacon:u:1:2": {**_IB, "age_s": 2}})
    b, _, _ = _boot({"irk:abc": {**_IRK, "age_s": 2}, "ibeacon:u:1:2": {**_IB, "age_s": 1}})
    assert _uids(a) == _uids(b)
    # Named after the PadSpan ID worked out from the IRK (none is saved here), never the IRK itself.
    from custom_components.padspan_ha.device_registry import key_padspan_id
    assert f"padspan_ha__{key_padspan_id('irk:abc')}__tracker" in _uids(a)
    assert not any("irk" in u for u in _uids(a))


def test_an_entity_already_registered_keeps_its_name():
    a, _, _ = _boot({"irk:abc": {**_IRK, "age_s": 1}, "ibeacon:u:1:2": {**_IB, "age_s": 2}},
                    registered={"padspan_ha__ibeacon_u_1_2__tracker", "padspan_ha__ibeacon_u_1_2__area"})
    assert "padspan_ha__ibeacon_u_1_2__tracker" in _uids(a)
    assert "padspan_ha__ibeacon_u_1_2__area" in _uids(a)


def test_the_area_sensor_follows_the_live_key_every_poll():
    data = {"irk:abc": {**_IRK, "age_s": 1}, "ibeacon:u:1:2": {**_IB, "age_s": 50, "room": "Bedroom"}}
    added, coord, listeners = _boot(data)
    area = next(e for e in added if e.unique_id.endswith("__area"))
    assert area._key == "irk:abc"
    coord.data = {"irk:abc": {**_IRK, "age_s": 5000}, "ibeacon:u:1:2": {**_IB, "age_s": 1, "room": "Bedroom"}}
    for cb in listeners:
        cb()
    assert area._key == "ibeacon:u:1:2"
    assert area.native_value == "Bedroom"


def test_entities_wait_for_the_device_list():
    added, _, _ = _boot({"irk:abc": {**_IRK, "age_s": 1}}, registry=False)
    assert added == []


def test_a_scanner_sensor_already_registered_keeps_its_name():
    """Scanner sensors took the label's area-sensor identity without looking
    in the registry, so one an older version had named after the other key
    came back as a new entity."""
    a, _, _ = _boot({"irk:abc": {**_IRK, "age_s": 1}, "ibeacon:u:1:2": {**_IB, "age_s": 2}},
                    registered={"padspan_ha__ibeacon_u_1_2__dist__proxy_kitchen"})
    assert "padspan_ha__ibeacon_u_1_2__dist__proxy_kitchen" in _uids(a)


def test_a_plain_address_device_named_by_its_address_keeps_it():
    """Before the wait for the device list, a plain-address device could be
    registered under its address; once the list loads its saved id became
    the name and a second set of entities appeared."""
    from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY
    obj = {"kind": "ble", "user_label": "Keys", "room": "Hall", "address": "AA:BB:CC:DD:EE:01",
           "padspan_id": "ps_000000000001", "_source_rssi": {}, "age_s": 1}
    fresh, _, _ = _boot({"ble:AA:BB:CC:DD:EE:01": obj}, known_pids={"ps_000000000001"})
    assert "padspan_ha__ps_000000000001__tracker" in _uids(fresh)    # a new install: the saved id
    added, _, _ = _boot({"ble:AA:BB:CC:DD:EE:01": obj}, known_pids={"ps_000000000001"},
                        registered={"padspan_ha__ble_AA_BB_CC_DD_EE_01__tracker",
                                    "padspan_ha__ble_AA_BB_CC_DD_EE_01__area"})
    assert "padspan_ha__ble_AA_BB_CC_DD_EE_01__tracker" in _uids(added)
    assert "padspan_ha__ble_AA_BB_CC_DD_EE_01__area" in _uids(added)


def test_a_bermuda_entity_never_names_a_new_tracker():
    """A Bermuda entity object takes the label through its device's MAC and
    beat the saved id alphabetically; a restart without it (Bermuda Ignore
    on, Bermuda removed) made device_tracker.keys_2. One an older version
    already named after it keeps that name."""
    ble = {"kind": "ble", "user_label": "Keys", "room": "Hall", "address": "AA:BB:CC:DD:EE:01",
           "padspan_id": "ps_000000000001", "_source_rssi": {}, "age_s": 5}
    ent = {"kind": "entity", "user_label": "Keys", "room": "Hall", "entity_id": "sensor.keys_area",
           "address": "AA:BB:CC:DD:EE:01", "age_s": 1}
    data = {"ble:AA:BB:CC:DD:EE:01": ble, "entity:sensor.keys_area": ent}
    fresh, _, _ = _boot(data, known_pids={"ps_000000000001"})
    assert [e.unique_id for e in fresh if e.unique_id.endswith("__tracker")] == [
        "padspan_ha__ps_000000000001__tracker"]
    old = "padspan_ha__entity_sensor.keys_area__tracker"
    added, _, _ = _boot(data, known_pids={"ps_000000000001"}, registered={old})
    assert [e.unique_id for e in added if e.unique_id.endswith("__tracker")] == [old]


# ── Named after the PadSpan ID, never the key (entity_identity.move_to_padspan_ids) ──────────────────────────────
# The owner's choice (2026-12-22, phones' keys only from 2026-12-23): every signed-in user reads unique_ids and device
# identifiers, and a phone added by its key had its IRK in them. As the device list loads, each label entity an older
# version named after an IRK goes by the thing's PadSpan ID; only those hidden ids change. An iBeacon's id, an address
# and a Bermuda entity's key stay as they were: a device broadcasts them openly. A test of the rule itself, whatever
# the kinds moved, runs with every kind moved too (_EVERY_KIND). tests_ha/test_padspan_ids.py does it in a real Home
# Assistant.

# Every kind of key entity_identity reads, for the tests of a rule that holds whichever kinds are moved.
_EVERY_KIND = ("irk", "ibeacon", "ble", "mac", "entity")

_HEX = "0123456789abcdef0123456789abcdef"            # a made-up IRK
_PHONE, _TAG, _KEYS = "ps_aaaaaaaaaaa1", "ps_aaaaaaaaaaa2", "ps_aaaaaaaaaaa3"


class _Entry(types.SimpleNamespace):
    """An entity registry entry as move_to_padspan_ids reads it, with the customisations it must leave alone."""


# An entry this version named or ran carries its mark in its own registry options (entity_identity.NamedHere).
_MARKED = {DOMAIN: {"padspan_id_naming": True}}


class _Ents:
    """Rows (entity_id, unique_id[, marked by this version])."""

    def __init__(self, rows):
        self.entities = {}
        for eid, uid, *marked in rows:
            self.entities[eid] = _Entry(entity_id=eid, unique_id=uid, platform=DOMAIN, domain=eid.split(".")[0],
                                        name="Mine", icon="mdi:phone", area_id="kitchen", hidden_by="user",
                                        disabled_by=None, device_id=None,
                                        options={"sensor": {"display_precision": 2}, **(_MARKED if marked else {})})

    def async_get_entity_id(self, domain, platform, uid):
        return next((e.entity_id for e in self.entities.values()
                     if (e.domain, e.platform, e.unique_id) == (domain, platform, uid)), None)

    def async_get(self, eid):
        return self.entities.get(eid)

    def async_update_entity(self, eid, new_unique_id):
        # Home Assistant refuses a unique_id another entry of the domain has.
        assert self.async_get_entity_id(self.entities[eid].domain, DOMAIN, new_unique_id) is None, new_unique_id
        self.entities[eid].unique_id = new_unique_id

    def async_update_entity_options(self, eid, domain, options):
        self.entities[eid].options = {**self.entities[eid].options, domain: dict(options)}

    def async_remove(self, eid):
        raise AssertionError(f"{eid} was deleted")

    def uids(self):
        return {e.entity_id: e.unique_id for e in self.entities.values()}

    def marked(self):
        return {e.entity_id for e in self.entities.values() if (e.options.get(DOMAIN) or {}).get("padspan_id_naming")}


class _Devs:
    def __init__(self, devices):
        self.devices = {i: types.SimpleNamespace(id=i, identifiers=set(ids), connections=set())
                        for i, ids in devices.items()}

    def async_get_device(self, identifiers=frozenset(), connections=frozenset()):
        return next((d for d in self.devices.values()
                     if d.identifiers & set(identifiers) or d.connections & set(connections or ())), None)

    def async_get(self, did):
        return self.devices.get(did)

    def async_update_device(self, did, new_identifiers):
        assert not any(d.identifiers & new_identifiers for d in self.devices.values() if d.id != did)
        self.devices[did].identifiers = set(new_identifiers)

    def get_or_create(self, identifiers, connections):
        """As Home Assistant adds an entity's device_info: the device holding one of its identifiers or connections,
        with the rest merged in, or a new device."""
        dev = self.async_get_device(identifiers, connections)
        if dev is None:
            dev = self.devices.setdefault(f"dev{len(self.devices) + 1}", types.SimpleNamespace(
                id=f"dev{len(self.devices) + 1}", identifiers=set(), connections=set()))
        dev.identifiers |= set(identifiers)
        dev.connections |= set(connections or ())
        return dev


class _EntryDevs(_Devs):
    """Home Assistant's device registry from 2026.8 on: a device belongs to one config entry, an identifier is unique
    within an entry only, and `async_get_device` logs a warning telling the owner to report a bug to PadSpan (from
    2026.9), so calling it here fails the test."""

    def __init__(self, devices, entries=None):
        super().__init__(devices)
        for i, d in self.devices.items():
            d.config_entry_id = (entries or {}).get(i, "padspan_entry")

    def async_get_device(self, identifiers=frozenset(), connections=frozenset()):
        raise AssertionError("async_get_device is deprecated: Home Assistant asks the owner to report a bug")

    def async_get_device_by_identifier(self, identifier, config_entry_id):
        return next((d for d in self.devices.values()
                     if identifier in d.identifiers and d.config_entry_id == config_entry_id), None)

    def async_update_device(self, did, new_identifiers):
        entry = self.devices[did].config_entry_id
        assert not any(d.identifiers & new_identifiers for d in self.devices.values()
                       if d.id != did and d.config_entry_id == entry)
        self.devices[did].identifiers = set(new_identifiers)


@pytest.fixture(params=["before 2026.8", "2026.8 on"])
def devs_cls(request):
    """Each device test runs against both shapes of Home Assistant's device registry (util.ha_device_by_identifier)."""
    return _Devs if request.param == "before 2026.8" else _EntryDevs


def _padspan_list(saved):
    """PadSpan's own device list holding `saved` ({PadSpan ID: [its keys]})."""
    from custom_components.padspan_ha.device_registry import DeviceRegistry
    reg = DeviceRegistry.__new__(DeviceRegistry)
    reg._devices = {pid: {"padspan_id": pid, "identities": [{"kind": "mac", "value": k} for k in keys]}
                    for pid, keys in saved.items()}
    reg._index, reg._ephemeral, reg._dirty = {}, OrderedDict(), False
    reg._rebuild_index()
    return reg


def _move(monkeypatch, rows, devices=None, saved=None, live=(), devs_cls=_Devs):
    from homeassistant.helpers import device_registry as dr, entity_platform as ep, entity_registry as er
    from custom_components.padspan_ha.entity_identity import move_to_padspan_ids
    ents, devs = _Ents(rows), devs_cls(devices or {})
    monkeypatch.setattr(er, "async_get", lambda h: ents, raising=False)
    monkeypatch.setattr(dr, "async_get", lambda h: devs, raising=False)
    monkeypatch.setattr(ep, "async_get_platforms",
                        lambda h, d: [types.SimpleNamespace(entities={e: None for e in live})], raising=False)
    reg = _padspan_list(saved if saved is not None else {
        _PHONE: [f"irk:{_HEX}", "ibeacon:u:1:2"], _TAG: ["ble:AA:BB:CC:DD:EE:01"], _KEYS: ["entity:sensor.keys"]})
    run = lambda: move_to_padspan_ids(MagicMock(data={}), reg)  # noqa: E731
    return ents, devs, run


_OLD = [("device_tracker.phone", f"padspan_ha__irk_{_HEX}__tracker"),
        ("sensor.phone_area", f"padspan_ha__irk_{_HEX}__area"),
        ("sensor.phone_distance_kitchen", "padspan_ha__ibeacon_u_1_2__dist__proxy_kitchen"),
        ("sensor.tag_distance", "padspan_ha__ble_AA_BB_CC_DD_EE_01__distance"),
        ("sensor.keys_area", "padspan_ha__entity_sensor.keys__area"),
        ("sensor.padspan_occupancy_occupancy", "padspan_ha__occupancy_estimate"),
        ("sensor.padspan_couch_who", "padspan_ha__subzone__sz_1__who")]


def test_an_old_registry_moves_to_the_padspan_ids_once_and_keeps_everything_else(monkeypatch, devs_cls):
    ents, devs, run = _move(monkeypatch, _OLD, devs_cls=devs_cls, devices={"d1": {(DOMAIN, f"irk:{_HEX}")}, "d2": {(DOMAIN, _TAG)},
                                                         "occ": {(DOMAIN, "padspan_occupancy")},
                                                         "d3": {(DOMAIN, "ibeacon:u:1:2")}})
    before = {eid: dict(vars(e)) for eid, e in ents.entities.items()}
    assert run() == {"renamed": 2, "aside": 0, "devices": 1}
    assert ents.uids() == {
        "device_tracker.phone": f"padspan_ha__{_PHONE}__tracker", "sensor.phone_area": f"padspan_ha__{_PHONE}__area",
        # An iBeacon's id, an address and a Bermuda entity's key: as they were.
        "sensor.phone_distance_kitchen": "padspan_ha__ibeacon_u_1_2__dist__proxy_kitchen",
        "sensor.tag_distance": "padspan_ha__ble_AA_BB_CC_DD_EE_01__distance",
        "sensor.keys_area": "padspan_ha__entity_sensor.keys__area",
        "sensor.padspan_occupancy_occupancy": "padspan_ha__occupancy_estimate",       # not a label's: as it was
        "sensor.padspan_couch_who": "padspan_ha__subzone__sz_1__who"}
    for eid, e in ents.entities.items():          # the entity_id, name, icon, area, hidden and the rest: unchanged
        assert {k: v for k, v in vars(e).items() if k not in ("unique_id", "options")} == \
            {k: v for k, v in before[eid].items() if k not in ("unique_id", "options")}
        assert e.options["sensor"] == {"display_precision": 2}       # another integration's options: as they were
    assert ents.marked() == {"device_tracker.phone", "sensor.phone_area"}     # the two this version renamed
    assert devs.devices["d1"].identifiers == {(DOMAIN, _PHONE)}
    assert devs.devices["occ"].identifiers == {(DOMAIN, "padspan_occupancy")}
    assert devs.devices["d3"].identifiers == {(DOMAIN, "ibeacon:u:1:2")}
    assert _HEX not in str(ents.uids()) + str([d.identifiers for d in devs.devices.values()])
    # A second run finds nothing to do.
    after = ents.uids()
    assert run() == {"renamed": 0, "aside": 0, "devices": 0}
    assert ents.uids() == after


def test_a_thing_no_longer_saved_goes_by_the_id_worked_out_from_its_key(monkeypatch, devs_cls):
    """Its device was deleted from PadSpan's list: its entity is not provided any more, and its IRK still leaves the
    id, for the PadSpan ID stable_uid_key would name the thing after if it came back. A Bermuda entity's key stays."""
    from custom_components.padspan_ha.device_registry import key_padspan_id
    ents, devs, run = _move(monkeypatch, _OLD[:1] + _OLD[4:5], devs_cls=devs_cls, devices={"d1": {(DOMAIN, f"irk:{_HEX}")}}, saved={})
    assert run()["renamed"] == 1
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{key_padspan_id(f'irk:{_HEX}')}__tracker",
                           "sensor.keys_area": "padspan_ha__entity_sensor.keys__area"}
    assert devs.devices["d1"].identifiers == {(DOMAIN, key_padspan_id(f"irk:{_HEX}"))}
    # And one this version named after that worked-out ID before it was saved moves to the saved one once it is.
    ents2, _devs2, run2 = _move(monkeypatch, [("device_tracker.phone", ents.uids()["device_tracker.phone"], "ours")])
    assert run2()["renamed"] == 1 and ents2.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker"}


def test_an_entity_an_older_version_named_after_a_padspan_id_keeps_it(monkeypatch):
    """0.38.370 named an address device after its saved PadSpan ID, and a saved ID can be the one worked out from its
    address (an unsaved device's ID, kept when it was saved). Once that address is on another saved device, the
    entity is not renamed after it: only one this version named after a worked-out ID (its mark) moves, and only a
    phone's IRK's worked-out ID counts."""
    from custom_components.padspan_ha.device_registry import key_padspan_id
    for kinds in (None, _EVERY_KIND):
        from custom_components.padspan_ha import entity_identity as EI
        if kinds:
            monkeypatch.setattr(EI, "MOVED_KINDS", kinds)
        own = f"padspan_ha__{key_padspan_id('AA:BB:CC:DD:EE:01')}__area"
        ents, _devs, run = _move(monkeypatch, [("sensor.keys_area", own)], saved={_TAG: ["AA:BB:CC:DD:EE:01"]})
        assert run() == {"renamed": 0, "aside": 0, "devices": 0} and ents.uids() == {"sensor.keys_area": own}, kinds


def test_a_saved_key_whose_spelling_reads_back_wrong_goes_by_its_own_device(monkeypatch):
    """uid_safe turns a " " or "/" into "_" too, so a key that held one reads back with ":" there. A saved key spelt
    as the unique_id spells it is that key's, as the platforms find it (alternates_of, by the key itself). An IRK has
    neither, so this is the rule with every kind moved."""
    from custom_components.padspan_ha import entity_identity as EI
    from custom_components.padspan_ha.entity_identity import alternates_of
    monkeypatch.setattr(EI, "MOVED_KINDS", _EVERY_KIND)
    key = "ble:name:hall tag"
    ents, _devs, run = _move(monkeypatch, [("sensor.hall_tag_area", "padspan_ha__ble_name_hall_tag__area")],
                             saved={_TAG: [key]})
    assert run()["renamed"] == 1 and ents.uids() == {"sensor.hall_tag_area": f"padspan_ha__{_TAG}__area"}
    house = MagicMock(data={DOMAIN: {DATA_DEVICE_REGISTRY: _padspan_list({_TAG: [key]})}})
    assert _TAG in alternates_of(house, key, {"kind": "ble"})


def test_back_from_an_older_version_its_second_entity_is_set_aside_not_deleted(monkeypatch):
    """Going back to a version before this one: it names the phone's entities after its IRK again, finds none, and
    makes a second set (device_tracker.phone_2) while the renamed ones stay unavailable. Updating again, the one on
    the PadSpan ID stays the phone's, with its entity_id and history; the older version's keeps its own entity_id,
    is no longer provided, and goes by the PadSpan ID with a number after it, so the IRK leaves it too."""
    rows = [("device_tracker.phone", f"padspan_ha__{_PHONE}__tracker", "this version renamed it"),
            ("device_tracker.phone_2", f"padspan_ha__irk_{_HEX}__tracker")]
    ents, _devs, run = _move(monkeypatch, rows)
    assert run() == {"renamed": 0, "aside": 1, "devices": 0}
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker",
                           "device_tracker.phone_2": f"padspan_ha__{_PHONE}__tracker__2"}
    assert run() == {"renamed": 0, "aside": 0, "devices": 0}


def test_one_an_older_version_named_after_the_padspan_id_gives_way_to_the_one_it_ran(monkeypatch):
    """0.38.370 named a phone it knew only by its address after that address's saved PadSpan ID (sensor.phone_area),
    then, its IRK added to the same device, a second set after the IRK (sensor.phone_area_2), the one it ran. The
    first is on the PadSpan ID already but without this version's mark: the one it ran takes the PadSpan ID, so
    automations on _2 go on working, and the address-era one is set aside."""
    rows = [("sensor.phone_area", f"padspan_ha__{_PHONE}__area"),
            ("sensor.phone_area_2", f"padspan_ha__irk_{_HEX}__area")]
    ents, _devs, run = _move(monkeypatch, rows)
    assert run() == {"renamed": 1, "aside": 1, "devices": 0}
    assert ents.uids() == {"sensor.phone_area_2": f"padspan_ha__{_PHONE}__area",
                           "sensor.phone_area": f"padspan_ha__{_PHONE}__area__2"}
    assert ents.marked() == {"sensor.phone_area", "sensor.phone_area_2"}
    assert run() == {"renamed": 0, "aside": 0, "devices": 0}


def test_two_old_entries_for_one_entity_keep_the_one_without_a_number(monkeypatch):
    """The phone's IRK is saved twice on its device, in two cases, and an older version named a tracker after each:
    the one with the shortest entity_id takes the PadSpan ID (as pick_uid_key keeps it)."""
    rows = [("device_tracker.phone_3", f"padspan_ha__irk_{_HEX}__tracker"),
            ("device_tracker.phone", f"padspan_ha__irk_{_HEX.upper()}__tracker")]
    ents, _devs, run = _move(monkeypatch, rows, saved={_PHONE: [f"irk:{_HEX}", f"irk:{_HEX.upper()}"]})
    assert run()["renamed"] == 1
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker",
                           "device_tracker.phone_3": f"padspan_ha__{_PHONE}__tracker__2"}


def test_an_entity_running_already_is_left_for_the_next_start(monkeypatch):
    ents, _devs, run = _move(monkeypatch, _OLD[:2], live={"device_tracker.phone"})
    assert run()["renamed"] == 1
    assert ents.uids()["device_tracker.phone"] == f"padspan_ha__irk_{_HEX}__tracker"


def test_a_device_whose_padspan_id_another_device_holds_loses_its_key_all_the_same(monkeypatch, devs_cls):
    """It keeps an id of PadSpan's it has; with none, it takes the PadSpan ID with a number after it, as an entity
    set aside does, never keeping the key (it can be an IRK)."""
    devices = {"new": {(DOMAIN, _PHONE)}, "old": {(DOMAIN, f"irk:{_HEX}"), (DOMAIN, "ps_000000000009")},
               "bare": {(DOMAIN, "ibeacon:u:1:2")}, "bare irk": {(DOMAIN, f"irk:{_HEX}")}}
    _ents, devs, run = _move(monkeypatch, [], devices=devices, devs_cls=devs_cls)
    assert run() == {"renamed": 0, "aside": 0, "devices": 2}
    assert devs.devices["old"].identifiers == {(DOMAIN, "ps_000000000009")}
    assert devs.devices["bare irk"].identifiers == {(DOMAIN, f"{_PHONE}__2")}
    assert devs.devices["bare"].identifiers == {(DOMAIN, "ibeacon:u:1:2")}       # an iBeacon's id: as it was
    assert devs.devices["new"].identifiers == {(DOMAIN, _PHONE)}
    assert run() == {"renamed": 0, "aside": 0, "devices": 0}


def test_from_2026_8_the_padspan_id_is_free_or_held_in_the_device_s_own_config_entry(monkeypatch):
    """From Home Assistant 2026.8 an identifier is unique within a config entry only, and that is what its
    async_update_device refuses a second holder for. A device of another entry holding the PadSpan ID (a split of a
    device two integrations shared) leaves it free for PadSpan's own; one of PadSpan's entry holding it takes it, as
    before. Asked without async_get_device, which Home Assistant warns about."""
    devs_cls = functools.partial(_EntryDevs, entries={"split": "other_entry"})
    _ents, devs, run = _move(monkeypatch, [], devices={"split": {(DOMAIN, _PHONE)}, "mine": {(DOMAIN, f"irk:{_HEX}")}},
                             devs_cls=devs_cls)
    assert run() == {"renamed": 0, "aside": 0, "devices": 1}
    assert devs.devices["mine"].identifiers == {(DOMAIN, _PHONE)}
    assert devs.devices["split"].identifiers == {(DOMAIN, _PHONE)}
    _ents, devs, run = _move(monkeypatch, [], devices={"held": {(DOMAIN, _PHONE)}, "mine": {(DOMAIN, f"irk:{_HEX}")}},
                             devs_cls=_EntryDevs)
    assert run() == {"renamed": 0, "aside": 0, "devices": 1}
    assert devs.devices["mine"].identifiers == {(DOMAIN, f"{_PHONE}__2")}
    assert run() == {"renamed": 0, "aside": 0, "devices": 0}


def test_new_entities_are_named_after_the_saved_id_and_their_device_too():
    """A phone's IRK saved on its device: named after that device's PadSpan ID, as the migration names its key's."""
    obj = {**_IRK, "age_s": 1, "padspan_id": _PHONE}
    added, _, _ = _boot({f"irk:{_HEX}": obj}, known_pids={_PHONE}, resolves={f"irk:{_HEX}": _PHONE})
    assert {u.split("__")[1] for u in _uids(added)} == {_PHONE}
    assert all(e._init_uid == _PHONE for e in added)


def test_the_start_moves_them_before_the_platforms_see_the_device_list():
    """move_to_padspan_ids runs inside _init_device_registry, after the list loads and before it is returned to be
    put in hass.data, with no await between: registry_ready is false until it has run."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "__init__.py").read_text(
        encoding="utf-8")
    body = src[src.index("async def _init_device_registry"):src.index("async def _init_tag")]
    assert body.index("await dev_reg.async_migrate_from_object_store") < body.index("move_to_padspan_ids(hass, dev_reg)")
    assert "await" not in body[body.index("move_to_padspan_ids(hass, dev_reg)"):]
    rest = src[src.index("data_key, store, msg = await _init()"):]
    assert rest.index("hass.data[DOMAIN][data_key] = store") < rest.index("await", len("data_key, store, msg = await"))


def test_the_device_list_loads_right_after_the_objects_store_never_after_the_others():
    """The label entities wait for it: it waited for every deferred store (calibration, the forensics, ...), which
    on a big house kept them waiting long after the list itself was read. Now the objects store (its migration reads
    it), then the list, then the rest; one failing stops neither the other nor the rest."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "__init__.py").read_text(
        encoding="utf-8")
    body = src[src.index("async def _ensure_stores"):src.index("async def _ensure_deferred_stores")]
    first = body.index("((DATA_OBJECTS, _init_objects), (DATA_DEVICE_REGISTRY, _init_device_registry))")
    assert first < body.index("await _load_all(deferred)")
    assert body.count("_init_objects") == body.count("_init_device_registry") == 2       # its definition, the loop
    loop = body[first:body.index("# ── Deferred stores")]
    assert "await _load(_key, _init)" in loop
    # Each load catches its own failure (_load, every store's): one failing stops neither the other nor the rest.
    load = body[body.index("async def _load(key, _init)"):body.index("async def _load_all")]
    assert "except Exception as err:" in load and "raise" not in load


def test_a_key_saved_twice_in_two_cases_goes_by_the_device_the_snapshot_names_it_after(monkeypatch):
    """The label store held a beacon's key in capitals too (IBEACON:...), and the start's backfill saved that as a
    device of its own under another name. The snapshot finds the beacon's own device by its key (stable_uid_key,
    dev_reg.resolve), so its entities go by that one, never the other: else the next poll makes new ones beside them
    (the real Home Assistant upgrade test caught it, sensor.example_companion_area). With every kind moved: an
    iBeacon's id stays now, and the rule is the same for any kind."""
    from custom_components.padspan_ha import entity_identity as EI
    from custom_components.padspan_ha.entity_identity import stable_uid_key
    monkeypatch.setattr(EI, "MOVED_KINDS", _EVERY_KIND)
    saved = {_PHONE: ["ibeacon:u:1:2"], _TAG: ["IBEACON:U:1:2"]}
    ents, _devs, run = _move(monkeypatch, [("device_tracker.beacon", "padspan_ha__ibeacon_u_1_2__tracker"),
                                           ("sensor.beacon_area", "padspan_ha__IBEACON_U_1_2__area")], saved=saved)
    run()
    reg = _padspan_list(saved)
    house = MagicMock(data={DOMAIN: {DATA_DEVICE_REGISTRY: reg}})
    named = stable_uid_key(house, "ibeacon:u:1:2", {"padspan_id": reg.resolve("ibeacon:u:1:2")})
    assert named == _PHONE
    assert ents.uids() == {"device_tracker.beacon": f"padspan_ha__{_PHONE}__tracker",
                           "sensor.beacon_area": f"padspan_ha__{_TAG}__area"}


# ── The rule: however the snapshot names a thing, the entities live before the update are live after it ──────────
# The snapshot names a thing's device by its key, its address, its canonical id, then any address it has used
# (snapshot_builder._registry_ids). For each way, in a house the previous version (0.38.370, its naming, its
# pick_uid_key and its devices) ran, perhaps more than once with the thing shown another way: this version renames
# (move_to_padspan_ids) and starts. The same entity_ids are live on the same devices, no entity or device is made
# beside them, no key of a kind it moves is left in a label's unique_id or a device's identifiers, and every other
# entity keeps its unique_id. A phone's again on another address too. With IRKs only, as shipped, and with every kind
# of key moved (entity_identity.MOVED_KINDS, the one place that says which).

_IRK_KEY, _ADDR = f"irk:{_HEX}", "5A:11:22:33:44:55"
_BEACON, _BEACON_ADDR = "ibeacon:u:1:2", "C1:22:33:44:55:66"
_SHARED, _APART_ADDR = "ibeacon:u:5:6", "C0:22:33:44:55:77"
_APART = f"{_SHARED}:{_APART_ADDR}"
_SRC = {"_source_rssi": {"proxy_kitchen": -60}, "age_s": 1}
_PHONE_OBJ = {"key": _IRK_KEY, "kind": "private_ble", "canonical_id": _IRK_KEY, "address": _ADDR, "user_label": "Phone",
              **_SRC}
_ROTATING = {"key": "5B:11:22:33:44:66", "kind": "private_ble", "canonical_id": _IRK_KEY, "address": "5B:11:22:33:44:66",
             "user_label": "Phone", **_SRC}
_TAG_OBJ = {"key": _BEACON, "kind": "ibeacon", "address": _BEACON, "all_addresses": [_BEACON_ADDR], "user_label": "Tag",
            **_SRC}
_KEYS_OBJ = {"key": "ble:AA:BB:CC:DD:EE:01", "kind": "ble", "address": "AA:BB:CC:DD:EE:01", "user_label": "Keys", **_SRC}
_BOX_APART = {"key": _APART, "kind": "ibeacon", "address": _APART, "all_addresses": [_APART_ADDR], "user_label": "Box",
              "ibeacon_shared": True, **_SRC}
_BOX_PLAIN = {"key": f"ble:{_APART_ADDR}", "kind": "ble", "address": _APART_ADDR, "user_label": "Box", **_SRC}
_BOX_ONE = {"key": _SHARED, "kind": "ibeacon", "address": _SHARED, "all_addresses": [_APART_ADDR], "user_label": "Box",
            **_SRC}
_PHONE_BY_ADDR = {"key": f"ble:{_ADDR}", "kind": "ble", "address": _ADDR, "user_label": "Phone", **_SRC}
_PHONE_MOVED_ON = {**_PHONE_OBJ, "address": "5C:11:22:33:44:77"}            # its address rotated on
_ESP_KEY = f"ble:IRK:{_HEX.upper()}"                                          # ESPresense's key for a phone's IRK
_ESP_WATCH = {"key": _ESP_KEY, "kind": "ble", "address": f"IRK:{_HEX.upper()}", "user_label": "Watch", **_SRC}
_ADDR_OWN_ID = __import__("custom_components.padspan_ha.device_registry", fromlist=["x"]).key_padspan_id(
    _KEYS_OBJ["address"])

# {way: [(PadSpan's device list at that start, the snapshot's things), ...]}: the previous version's starts, in order;
# this version starts on the last one.
_WAYS = {
    "a phone, its key saved": [({_PHONE: [_IRK_KEY]}, [_PHONE_OBJ])],
    "a phone, only its address saved": [({_PHONE: [_ADDR]}, [_PHONE_OBJ])],
    "a phone, nothing saved": [({}, [_PHONE_OBJ])],
    "a phone, its key saved in capitals": [({_PHONE: [f"irk:{_HEX.upper()}"]}, [_PHONE_OBJ])],
    "a phone, saved after its entities were made": [({}, [_PHONE_OBJ]), ({_PHONE: [_IRK_KEY]}, [_PHONE_OBJ])],
    "a phone on a rotating address, nothing saved": [({}, [_ROTATING])],
    "a phone on a rotating address, its key saved": [({_PHONE: [_IRK_KEY]}, [_ROTATING])],
    "an iBeacon, its key saved": [({_TAG: [_BEACON]}, [_TAG_OBJ])],
    "an iBeacon, only its address saved": [({_TAG: [_BEACON_ADDR]}, [_TAG_OBJ])],
    "an iBeacon, nothing saved": [({}, [_TAG_OBJ])],
    "an iBeacon, its key saved in capitals": [({_TAG: [_BEACON.upper()]}, [_TAG_OBJ])],
    "an iBeacon, its key saved twice in two cases": [({_TAG: [_BEACON], _KEYS: [_BEACON.upper()]}, [_TAG_OBJ])],
    "an address, saved": [({_KEYS: [_KEYS_OBJ["address"]]}, [_KEYS_OBJ])],
    "an address, nothing saved": [({}, [_KEYS_OBJ])],
    "an address, saved after its entities were made": [({}, [_KEYS_OBJ]), ({_KEYS: [_KEYS_OBJ["address"]]}, [_KEYS_OBJ])],
    "a beacon told apart, its key saved": [({_TAG: [_APART]}, [_BOX_APART])],
    "a beacon told apart, only its address saved": [({_TAG: [_APART_ADDR]}, [_BOX_APART])],
    "a beacon told apart, nothing saved": [({}, [_BOX_APART])],
    # Shown merged and apart in turn: a second set, under its saved PadSpan ID while it showed as a plain address.
    "a beacon told apart, a second set, its address saved": [
        ({}, [_BOX_APART]), ({_TAG: [_APART_ADDR]}, [_BOX_PLAIN]), ({_TAG: [_APART_ADDR]}, [_BOX_APART])],
    "a beacon told apart, a second set, its key saved": [
        ({}, [_BOX_APART]), ({_TAG: [_APART_ADDR]}, [_BOX_PLAIN]), ({_TAG: [_APART, _APART_ADDR]}, [_BOX_APART])],
    # The one that took the name the pack had as one object: its saved id moved to its own key (shared_beacons).
    "a beacon told apart that took the shared id's name": [
        ({_TAG: [_SHARED]}, [_BOX_ONE]), ({_TAG: [_APART]}, [{**_BOX_APART, "was_key": _SHARED}])],
    "a beacon told apart that took the name, its address a device of its own": [
        ({_TAG: [_SHARED]}, [_BOX_ONE]), ({_KEYS: [_APART_ADDR]}, [{**_BOX_APART, "was_key": _SHARED}])],
    # Named after its address's saved PadSpan ID before its IRK was known, then a second set after the IRK, which
    # 0.38.370 ran: the IRK saved on that device later, or only heard (the snapshot names it by its address).
    "a phone first named by its address, its IRK saved on that device later": [
        ({_PHONE: [_ADDR]}, [_PHONE_BY_ADDR]), ({_PHONE: [_ADDR, _IRK_KEY]}, [_PHONE_MOVED_ON])],
    "a phone first named by its address, its IRK only heard": [
        ({_PHONE: [_ADDR]}, [_PHONE_BY_ADDR]), ({_PHONE: [_ADDR]}, [_PHONE_OBJ])],
    # ESPresense's key for a phone it resolves itself (ble:IRK:<hex>), the IRK in it.
    "a phone by ESPresense's key, saved": [({_PHONE: [_ESP_KEY]}, [_ESP_WATCH])],
    "a phone by ESPresense's key, nothing saved": [({}, [_ESP_WATCH])],
    # Named after its saved PadSpan ID, a stale second set after its key at a start before the device list loaded
    # (usual before 2026-10-12), then the saved one again: 0.38.370 runs the PadSpan ID's.
    "a phone by ESPresense's key, saved, a start without the list, saved again": [
        ({_PHONE: [_ESP_KEY]}, [_ESP_WATCH]), ({}, [_ESP_WATCH]), ({_PHONE: [_ESP_KEY]}, [_ESP_WATCH])],
    # Saved under the ID worked out from its address (an ephemeral one kept), then merged into another saved device.
    "an address saved under the ID worked out from it, later merged into another device": [
        ({_ADDR_OWN_ID: [_KEYS_OBJ["address"]]}, [_KEYS_OBJ]), ({_TAG: [_KEYS_OBJ["address"]]}, [_KEYS_OBJ])],
}


def _previous_uid_key(hass, key, obj):
    """The previous version's name for a label's entities (0.38.370's sensor.py and device_tracker.py)."""
    if key.startswith(("irk:", "ibeacon:", "entity:")):
        return key
    dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
    if dev_reg:
        for pid in (obj.get("padspan_id"), dev_reg.resolve(key)):
            if pid and dev_reg.get(pid):
                return str(pid)
    return str(obj.get("canonical_id") or key)


def _previous_alternates(_hass, key, obj):
    own = (obj.get("padspan_id"), obj.get("was_key")) if obj.get("ibeacon_shared") else ()
    return [str(u) for u in (key, obj.get("canonical_id"), *own) if u]


def _previous_device_uid(obj):
    """The previous version's id for a label's device (0.38.370's _device_uid)."""
    return obj.get("padspan_id") or obj.get("canonical_id") or obj.get("address") or obj.get("entity_id") or obj.get("key")


def _previous_pick_uid_key(hass, platform, unique_ids, candidates, alternates=None, fallback=None, plain_first=False):
    """0.38.370's entity_identity.pick_uid_key, as it was."""
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    tried, found = set(), []
    for uid in [u for _k, u in candidates] + list(alternates or []):
        if not uid or uid in tried:
            continue
        tried.add(uid)
        for unique_id in unique_ids(uid):
            entity_id = reg.async_get_entity_id(platform, DOMAIN, unique_id)
            if entity_id:
                if not plain_first:
                    return uid
                found.append((len(entity_id), uid))
                break
    if found:
        return min(found, key=lambda f: f[0])[1]
    if fallback:
        return fallback
    return min(candidates, key=lambda c: (next((i for i, p in enumerate(("irk:", "ibeacon:")) if c[0].startswith(p)), 2),
                                          c[1]))[1]


class _House(_Ents):
    """The entity registry, adding what the platforms make as Home Assistant names it: the label and the entity's
    kind, with a number after it when that entity_id is taken."""

    def add(self, domain, uid, label, options=None):
        kind = uid.split("__", 2)[2]
        ends = {"tracker": "", "area": "_area", "distance": "_distance"}
        base = f"{domain}.{label.lower()}{ends[kind] if kind in ends else '_distance_' + kind[6:].lower()}"
        eid, n = base, 1
        while eid in self.entities:
            n += 1
            eid = f"{base}_{n}"
        from datetime import datetime, timedelta, timezone
        made = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=len(self.entities))
        self.entities[eid] = _Entry(entity_id=eid, unique_id=uid, platform=DOMAIN, domain=domain, device_id=None,
                                    options=dict(options or {}), created_at=made)
        return eid


def _start(monkeypatch, ents, devs, saved, things, previous):
    """One start of the sensor and tracker platforms on the snapshot's `things`, named as the snapshot names them:
    {(entity class, receiver): the entity_id it runs}. What it makes is added to `ents`, each entity's device to
    `devs` as Home Assistant adds a device_info; one this version makes gets its initial options (NamedHere's mark)
    as Home Assistant makes its registry entry."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from custom_components.padspan_ha import device_tracker as T, entity_identity as EI, sensor as S
    from custom_components.padspan_ha.snapshot_builder import _registry_ids
    monkeypatch.setattr(er, "async_get", lambda h: ents, raising=False)
    monkeypatch.setattr(dr, "async_get", lambda h: devs, raising=False)
    for mod in (S, T):
        monkeypatch.setattr(mod, "stable_uid_key", _previous_uid_key if previous else EI.stable_uid_key)
        monkeypatch.setattr(mod, "alternates_of", _previous_alternates if previous else EI.alternates_of)
        monkeypatch.setattr(mod, "pick_uid_key", _previous_pick_uid_key if previous else EI.pick_uid_key)
    reg = _padspan_list(saved)
    objs = [dict(o) for o in things]
    _registry_ids(reg, objs)
    coord = MagicMock()
    coord.async_add_listener = lambda cb: (lambda: None)
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: MagicMock(data={}), DATA_DEVICE_REGISTRY: reg, "presence_coordinator": coord}}
    coord.hass, coord.data = hass, {o["key"]: o for o in objs}
    added = []

    async def go():
        await S.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e))
        await T.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e))
    asyncio.run(go())
    runs = {}
    for e in added:
        domain = "device_tracker" if type(e).__name__ == "PadSpanDeviceTracker" else "sensor"
        eid = ents.async_get_entity_id(domain, DOMAIN, e.unique_id) or ents.add(
            domain, e.unique_id, e._init_label, None if previous else e.get_initial_entity_options())
        runs[(type(e).__name__, getattr(e, "_source", ""))] = eid
        e.hass = hass
        if previous:                                # its device as 0.38.370 named it
            e._init_uid = _previous_device_uid(e._obj) or e._init_uid
        info = e.device_info
        ents.entities[eid].device_id = devs.get_or_create(info["identifiers"], info.get("connections")).id
    return runs


def _moved_name(uid):
    from custom_components.padspan_ha import entity_identity as EI
    key = EI._key_of(uid.split("__")[1])
    return bool(key) and EI.moved(key)


@pytest.mark.parametrize("kinds", [None, _EVERY_KIND], ids=["IRKs only, as shipped", "every kind moved"])
@pytest.mark.parametrize("way", list(_WAYS))
def test_the_entities_live_before_the_update_are_live_after_it(monkeypatch, way, kinds):
    import re
    from homeassistant.helpers import entity_platform as ep
    from custom_components.padspan_ha import entity_identity as EI
    if kinds:
        monkeypatch.setattr(EI, "MOVED_KINDS", kinds)
    monkeypatch.setattr(ep, "async_get_platforms", lambda h, d: [], raising=False)
    ents, devs = _House([]), _Devs({})
    for saved, things in _WAYS[way]:
        before = _start(monkeypatch, ents, devs, saved, things, previous=True)
    assert len(before) == 4, before              # tracker, area, distance, one receiver's distance
    made, on = set(ents.entities), {eid: ents.entities[eid].device_id for eid in before.values()}
    saved, things = _WAYS[way][-1]
    old = ents.uids()
    EI.move_to_padspan_ids(MagicMock(data={}), _padspan_list(saved))
    now = ents.uids()
    took = {now[eid] for eid, uid in old.items() if _moved_name(uid)}    # the ids the IRK-named ones took
    for eid, uid in ((e, u) for e, u in old.items() if not _moved_name(u)):   # every other: as it was, or set aside
        assert now[eid] == uid or (uid in took and re.fullmatch(re.escape(uid) + r"__\d+", now[eid])), (eid, uid, now[eid])
    devices = set(devs.devices)
    after = _start(monkeypatch, ents, devs, saved, things, previous=False)
    assert after == before
    assert set(ents.entities) == made, "made beside them: " + str(sorted(set(ents.entities) - made))
    assert set(devs.devices) == devices, "a device made beside them"
    assert {eid: ents.entities[eid].device_id for eid in after.values()} == on
    for e in ents.entities.values():              # one set aside too (padspan_ha__<id>__area__2)
        assert not _moved_name(e.unique_id), (e.entity_id, e.unique_id)
    for d in devs.devices.values():
        assert not any(dom == DOMAIN and EI.moved(str(v)) for dom, v in d.identifiers), d.identifiers
    if "irk" in EI.MOVED_KINDS:                   # the IRK itself, however a key spelt it
        held = str(ents.uids()) + str([d.identifiers for d in devs.devices.values()])
        assert _HEX not in held.lower(), "an IRK is still in a unique_id or a device identifier"
    # A phone heard again on another address, the snapshot no longer finding it by an address: the same ones.
    moved_on = [{**o, "address": "5D:11:22:33:44:88", "all_addresses": []} if o.get("kind") == "private_ble" else o
                for o in things]
    assert _start(monkeypatch, ents, devs, saved, moved_on, previous=False) == before
    assert set(ents.entities) == made
    assert EI.move_to_padspan_ids(MagicMock(data={}), _padspan_list(saved)) == {"renamed": 0, "aside": 0, "devices": 0}


def test_which_kinds_are_moved_is_said_in_one_place():
    """Narrowing it (to IRKs, say) is the one line: the test above runs every way both as it is and with IRKs only."""
    from pathlib import Path
    cc = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    said = {p.name: p.read_text(encoding="utf-8").count("MOVED_KINDS =") for p in cc.glob("*.py")}
    assert {k: v for k, v in said.items() if v} == {"entity_identity.py": 1}


# ── PadSpan's device list late, or not loaded ───────────────────────────────────────────────────────────────────

def test_entities_wait_for_the_device_list_however_late():
    """It waited 60 s and then named entities without it, so a phone already renamed to its saved PadSpan ID got a
    second tracker. Now nothing is made until the list is in, and then the phone's own entities are found."""
    obj = {**_PHONE_OBJ, "padspan_id": _PHONE}
    mine = {f"padspan_ha__{_PHONE}__{end}" for end in ("tracker", "area", "distance", "dist__proxy_kitchen")}
    added, coord, listeners = _boot({_IRK_KEY: obj}, registry=False, registered=mine)
    for cb in listeners:
        cb()
    assert added == []
    reg = MagicMock()
    reg.get = lambda pid: {"padspan_id": pid} if pid == _PHONE else None
    reg.resolve = lambda key: _PHONE if key == _IRK_KEY else None
    coord.hass.data[DOMAIN][DATA_DEVICE_REGISTRY] = reg
    for cb in listeners:
        cb()
    assert set(_uids(added)) == mine


def test_a_device_list_that_could_not_load_lets_the_entities_be_made_without_it(monkeypatch):
    """The start says so (ws_common.store_state: failed once its loading is over) rather than wait for ever: the
    entities are made under the IDs worked out from their keys, never a key; one already under the PadSpan ID the
    snapshot gives the thing is found."""
    import custom_components.padspan_ha as pkg
    from custom_components.padspan_ha.device_registry import key_padspan_id
    from custom_components.padspan_ha.entity_identity import registry_ready
    from custom_components.padspan_ha.ws_common import store_state

    async def fails(hass, critical_only=False):
        raise OSError("could not read .storage/padspan_ha.devices")
    monkeypatch.setattr(pkg, "_ensure_stores", fails)
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    assert not registry_ready(hass)
    asyncio.run(pkg._ensure_deferred_stores(hass))
    assert store_state(hass, DATA_DEVICE_REGISTRY) == "failed" and registry_ready(hass)
    # Loaded, it is never set.
    async def loads(hass, critical_only=False):
        hass.data[DOMAIN][DATA_DEVICE_REGISTRY] = MagicMock()
    monkeypatch.setattr(pkg, "_ensure_stores", loads)
    ok = MagicMock()
    ok.data = {DOMAIN: {}}
    asyncio.run(pkg._ensure_deferred_stores(ok))
    assert store_state(ok, DATA_DEVICE_REGISTRY) == "loaded"
    # Made without it.
    from custom_components.padspan_ha import device_tracker as T, sensor as S
    coord = MagicMock()
    coord.async_add_listener = lambda cb: (lambda: None)
    hass.data[DOMAIN].update({DATA_SETTINGS: MagicMock(data={}), "presence_coordinator": coord})
    coord.hass, coord.data = hass, {_IRK_KEY: dict(_PHONE_OBJ)}
    _ENT_REG.async_get_entity_id = lambda domain, platform, uid: None
    added = []

    async def go():
        await S.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e))
        await T.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e))
    asyncio.run(go())
    assert {e.unique_id.split("__")[1] for e in added} == {key_padspan_id(_IRK_KEY)}
    # The snapshot's PadSpan ID for the thing is one of the names its entities are looked for under.
    coord.data = {_IRK_KEY: {**_PHONE_OBJ, "padspan_id": _PHONE}}
    _ENT_REG.async_get_entity_id = lambda domain, platform, uid: "x" if uid == f"padspan_ha__{_PHONE}__tracker" else None
    added.clear()
    asyncio.run(T.async_setup_entry(hass, MagicMock(), lambda e: added.extend(e)))
    assert [e.unique_id for e in added] == [f"padspan_ha__{_PHONE}__tracker"]


def test_a_device_list_that_fails_is_said_at_once_not_after_the_slower_stores(monkeypatch):
    """The flag was set only once every deferred store had loaded, so the entities still waited for the slowest
    (and the minute's warning said the list was "still loading"). It is set as the list fails, before those load."""
    import custom_components.padspan_ha as pkg
    from custom_components.padspan_ha import const as C
    from custom_components.padspan_ha import traceback_store
    from custom_components.padspan_ha.ws_common import store_state

    class Unreadable:
        def __init__(self, hass):
            pass

        async def async_load(self):
            raise OSError("could not read .storage/padspan_ha.devices")
    seen = []

    class SlowStore:                                     # a deferred store, loaded after the list
        frames = []

        def __init__(self, hass):
            pass

        async def async_load(self):
            seen.append(store_state(hass, C.DATA_DEVICE_REGISTRY))
    monkeypatch.setattr(pkg, "DeviceRegistry", Unreadable)
    monkeypatch.setattr(traceback_store, "TracebackStore", SlowStore)
    hass = MagicMock()
    hass.data = {DOMAIN: {k: MagicMock() for k in (
        C.DATA_SETTINGS, C.DATA_MAPS, C.DATA_MODEL, C.DATA_OBJECTS, C.DATA_ALERTS, C.DATA_MOVEMENT,
        C.DATA_LOST_AND_FOUND, C.DATA_FORENSICS, C.DATA_CAPTURE, C.DATA_ADAPTIVE, C.DATA_CALIBRATION,
        C.DATA_TAG_INTEGRATION, C.DATA_WLED_LOOKS, "vacuum_import")}}
    asyncio.run(pkg._ensure_stores(hass, critical_only=False))
    assert seen == ["failed"] and store_state(hass, C.DATA_DEVICE_REGISTRY) == "failed"


def test_after_a_start_without_the_device_list_the_next_one_sets_the_second_set_aside(monkeypatch):
    """What a start without the list made for a phone already renamed: a tracker under the ID worked out from its
    key, beside its own. The next start with the list loaded keeps its own and sets the other aside."""
    from custom_components.padspan_ha.device_registry import key_padspan_id
    rows = [("device_tracker.phone", f"padspan_ha__{_PHONE}__tracker", "this version renamed it"),
            ("device_tracker.phone_2", f"padspan_ha__{key_padspan_id(_IRK_KEY)}__tracker", "and made this one")]
    ents, _devs, run = _move(monkeypatch, rows)
    assert run() == {"renamed": 0, "aside": 1, "devices": 0}
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker",
                           "device_tracker.phone_2": f"padspan_ha__{_PHONE}__tracker__2"}


# ── The keep rule, one for the migration and the platforms ──────────────────────────────────────────────────────

def test_a_beacon_told_apart_keeps_its_shortest_entity_whichever_the_migration_finds_first(monkeypatch):
    """The migration kept the entry on the PadSpan ID; for a beacon told apart the platforms keep the shortest
    entity_id. So once its key was saved, the live one was set aside. Both go by kept_entry now. With every kind
    moved: an iBeacon's id stays now, and the rule is the same for any kind."""
    from custom_components.padspan_ha import entity_identity as EI
    monkeypatch.setattr(EI, "MOVED_KINDS", _EVERY_KIND)
    rows = [("sensor.box_distance_proxy", f"padspan_ha__{EI_uid(_APART)}__dist__proxy"),
            ("sensor.box_distance_proxy_2", f"padspan_ha__{_TAG}__dist__proxy")]
    ents, _devs, run = _move(monkeypatch, rows, saved={_TAG: [_APART]})
    assert run() == {"renamed": 1, "aside": 1, "devices": 0}
    assert ents.uids() == {"sensor.box_distance_proxy": f"padspan_ha__{_TAG}__dist__proxy",
                           "sensor.box_distance_proxy_2": f"padspan_ha__{_TAG}__dist__proxy__2"}
    from custom_components.padspan_ha.entity_identity import kept_entry
    assert kept_entry(["sensor.box_area_2", "sensor.box_area"], True) == "sensor.box_area"
    assert kept_entry(["sensor.box_area_2", "sensor.box_area"], False) == "sensor.box_area_2"


def EI_uid(key):
    from custom_components.padspan_ha.entity_identity import uid_safe
    return uid_safe(key)


# ── Every way PadSpan spells a key: one rule for its kind ───────────────────────────────────────────────────────

@pytest.mark.parametrize("key,kind", [
    (f"irk:{_HEX}", "irk"), (f"IRK:{_HEX.upper()}", "irk"),
    (f"ble:IRK:{_HEX.upper()}", "irk"),                                  # ESPresense's, for a phone it resolves
    ("ibeacon:u:1:2", "ibeacon"), ("IBEACON:U:1:2", "ibeacon"), ("ibeacon:u:1:2:AA:BB:CC:DD:EE:FF", "ibeacon"),
    ("ble:IBEACON:00000000-0000-4000-8000-000000000001-100-1", "ibeacon"),  # ESPresense's
    ("ble:AA:BB:CC:DD:EE:FF", "ble"), ("ble:TILE:0123456789", "ble"), ("ble:name:hall tag", "ble"),
    ("ble:IRK", "ble"),                                                  # nothing after it: no key of that kind
    ("AA:BB:CC:DD:EE:FF", "mac"), ("aa:bb:cc:dd:ee:ff", "mac"),
    ("entity:sensor.keys_area", "entity"),
    ("ps_aaaaaaaaaaa1", ""), ("padspan_occupancy", ""), ("", ""),
])
def test_a_key_s_kind_is_read_the_same_whichever_way_it_is_spelt(key, kind):
    from custom_components.padspan_ha.entity_identity import key_kind, moved
    assert key_kind(key) == kind
    assert moved(key) == (kind == "irk")             # as shipped: phones' keys only


def test_an_espresense_phone_key_leaves_the_ids_too(monkeypatch, devs_cls):
    """ESPresense spells a phone it resolves ble:IRK:<hex>: read as an address's key, its IRK stayed in the unique_id
    and the device identifier, and a start without the device list named new entities after it."""
    from custom_components.padspan_ha.device_registry import key_padspan_id
    from custom_components.padspan_ha.entity_identity import stable_uid_key
    key = f"ble:IRK:{_HEX.upper()}"
    ents, devs, run = _move(monkeypatch, [("sensor.watch_area", f"padspan_ha__ble_IRK_{_HEX.upper()}__area")],
                            devices={"d": {(DOMAIN, key)}}, saved={_PHONE: [key]}, devs_cls=devs_cls)
    assert run() == {"renamed": 1, "aside": 0, "devices": 1}
    assert ents.uids() == {"sensor.watch_area": f"padspan_ha__{_PHONE}__area"}
    assert devs.devices["d"].identifiers == {(DOMAIN, _PHONE)}
    assert stable_uid_key(MagicMock(data={DOMAIN: {}}), key, {"kind": "ble"}) == key_padspan_id(key)


# ── The wait for the device list is said ────────────────────────────────────────────────────────────────────────

def test_a_minute_s_wait_for_the_device_list_is_logged_once(monkeypatch, caplog):
    import logging
    from custom_components.padspan_ha import entity_identity as EI
    clock = [1000.0]
    monkeypatch.setattr(EI.time, "monotonic", lambda: clock[0])
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    with caplog.at_level(logging.WARNING, logger=EI.__name__):
        assert not EI.registry_ready(hass)
        clock[0] += 59
        assert not EI.registry_ready(hass) and not caplog.records
        clock[0] += 2
        for _ in range(3):
            assert not EI.registry_ready(hass)
        assert len(caplog.records) == 1 and "waited 60 seconds for its device list" in caplog.records[0].getMessage()
        hass.data[DOMAIN][DATA_DEVICE_REGISTRY] = MagicMock()
        assert EI.registry_ready(hass)


def test_only_an_entity_this_version_creates_is_marked_not_one_it_runs():
    """The mark comes with the options Home Assistant asks for only as it makes an entity's registry entry (disabled
    or not): running one an older version made is not naming it. Marked on running, an address set shown for one
    start after the update kept the ID before the phone's own set once its IRK was saved. A sensor's own initial
    options stay beside it."""
    from custom_components.padspan_ha.entity_identity import NamedHere

    class Sensor:
        def get_initial_entity_options(self):
            return {"sensor.private": {"suggested_unit_of_measurement": "m"}}

    class Plain:
        def get_initial_entity_options(self):
            return None

    class PadSpanSensor(NamedHere, Sensor):
        pass

    class PadSpanTracker(NamedHere, Plain):
        pass
    assert PadSpanSensor().get_initial_entity_options() == {
        "sensor.private": {"suggested_unit_of_measurement": "m"}, DOMAIN: {"padspan_id_naming": True}}
    assert PadSpanTracker().get_initial_entity_options() == {DOMAIN: {"padspan_id_naming": True}}
    from custom_components.padspan_ha import device_tracker as T, sensor as S
    for cls in (S.PadSpanAreaSensor, S.PadSpanDistanceSensor, S.PadSpanScannerDistanceSensor, T.PadSpanDeviceTracker):
        assert cls.__mro__[1] is NamedHere, cls


def _made_by_this_version(monkeypatch, seq):
    """Starts in turn, [(previous version?, saved, things, Home Assistant asked for the initial options?)]: one this
    version made with its options asked for (made while new entities are off, or brought back from Home Assistant's
    deleted ones, are made so too) or not (as before the hook)."""
    from homeassistant.helpers import entity_platform as ep
    from custom_components.padspan_ha import entity_identity as EI
    monkeypatch.setattr(ep, "async_get_platforms", lambda h, d: [], raising=False)
    ents, devs, runs = _House([]), _Devs({}), []
    for previous, saved, things, asked in seq:
        if not previous:
            EI.move_to_padspan_ids(MagicMock(data={}), _padspan_list(saved))
        add = ents.add
        if not asked:
            monkeypatch.setattr(ents, "add", lambda d, u, label, options=None: add(d, u, label, None))
        runs.append(_start(monkeypatch, ents, devs, saved, things, previous=previous))
        monkeypatch.setattr(ents, "add", add)
    return runs, ents


def test_a_set_made_disabled_or_brought_back_carries_the_mark_too(monkeypatch):
    """Home Assistant runs no entity it makes disabled (the entry's new entities off), and 2024.8 brought deleted
    ones back with their old creation time and no options: marked as they were added, such a set was never marked.
    Made before the phone was saved, it then got a second set beside it; made, then an older version, then this one
    again, the sets swapped. Marked as Home Assistant makes the entry, the same set stays the phone's in both (and
    left unmarked, as before, it does not)."""
    saved = {_PHONE: [_IRK_KEY]}
    for asked in (True, False):
        runs, ents = _made_by_this_version(monkeypatch, [(False, {}, [_PHONE_MOVED_ON], asked),
                                                         (False, saved, [_PHONE_MOVED_ON], True)])
        assert (runs[1] == runs[0]) is asked, ents.uids()
        runs, ents = _made_by_this_version(monkeypatch, [(False, saved, [_PHONE_MOVED_ON], asked),
                                                         (True, saved, [_PHONE_MOVED_ON], True),
                                                         (False, saved, [_PHONE_MOVED_ON], True)])
        assert (runs[2] == runs[0]) is asked, ents.uids()


def test_a_phone_shown_once_by_its_address_after_the_update_keeps_its_own_set(monkeypatch):
    """0.38.370 named a phone by its address, then by its IRK (only heard), and ran the IRK's set. After the update
    it is shown once by its address (that start runs the address's set), then its IRK is saved on that device: the
    phone's own set stays its entities, as it was before the update."""
    from homeassistant.helpers import entity_platform as ep
    from custom_components.padspan_ha import entity_identity as EI
    monkeypatch.setattr(ep, "async_get_platforms", lambda h, d: [], raising=False)
    ents, devs, runs = _House([]), _Devs({}), []
    for previous, saved, things in ((True, {_PHONE: [_ADDR]}, [_PHONE_BY_ADDR]), (True, {_PHONE: [_ADDR]}, [_PHONE_MOVED_ON]),
                                    (False, {_PHONE: [_ADDR]}, [_PHONE_MOVED_ON]), (False, {_PHONE: [_ADDR]}, [_PHONE_BY_ADDR]),
                                    (False, {_PHONE: [_ADDR, _IRK_KEY]}, [_PHONE_MOVED_ON])):
        if not previous:
            EI.move_to_padspan_ids(MagicMock(data={}), _padspan_list(saved))
        runs.append(_start(monkeypatch, ents, devs, saved, things, previous=previous))
    assert runs[4] == runs[2] == runs[1]
