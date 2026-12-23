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
import sys
import types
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


def _boot(data, registry=True, registered=(), known_pids=()):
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
        reg.resolve = lambda key: None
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
# The owner's choice (2026-12-22): every signed-in user reads unique_ids and device identifiers, and a phone added by
# its key had its IRK in them. As the device list loads, each label entity an older version named after a key goes by
# the thing's PadSpan ID; only those hidden ids change. tests_ha/test_padspan_ids.py does it in a real Home Assistant.

_HEX = "0123456789abcdef0123456789abcdef"            # a made-up IRK
_PHONE, _TAG, _KEYS = "ps_aaaaaaaaaaa1", "ps_aaaaaaaaaaa2", "ps_aaaaaaaaaaa3"


class _Entry(types.SimpleNamespace):
    """An entity registry entry as move_to_padspan_ids reads it, with the customisations it must leave alone."""


class _Ents:
    def __init__(self, rows):
        self.entities = {}
        for eid, uid in rows:
            self.entities[eid] = _Entry(entity_id=eid, unique_id=uid, platform=DOMAIN, domain=eid.split(".")[0],
                                        name="Mine", icon="mdi:phone", area_id="kitchen", hidden_by="user",
                                        disabled_by=None, options={"sensor": {"display_precision": 2}})

    def async_get_entity_id(self, domain, platform, uid):
        return next((e.entity_id for e in self.entities.values()
                     if (e.domain, e.platform, e.unique_id) == (domain, platform, uid)), None)

    def async_get(self, eid):
        return self.entities.get(eid)

    def async_update_entity(self, eid, new_unique_id):
        # Home Assistant refuses a unique_id another entry of the domain has.
        assert self.async_get_entity_id(self.entities[eid].domain, DOMAIN, new_unique_id) is None, new_unique_id
        self.entities[eid].unique_id = new_unique_id

    def async_remove(self, eid):
        raise AssertionError(f"{eid} was deleted")

    def uids(self):
        return {e.entity_id: e.unique_id for e in self.entities.values()}


class _Devs:
    def __init__(self, devices):
        self.devices = {i: types.SimpleNamespace(id=i, identifiers=set(ids)) for i, ids in devices.items()}

    def async_get_device(self, identifiers):
        return next((d for d in self.devices.values() if d.identifiers & identifiers), None)

    def async_update_device(self, did, new_identifiers):
        assert not any(d.identifiers & new_identifiers for d in self.devices.values() if d.id != did)
        self.devices[did].identifiers = set(new_identifiers)


def _padspan_list(saved):
    """PadSpan's own device list holding `saved` ({PadSpan ID: [its keys]})."""
    from custom_components.padspan_ha.device_registry import DeviceRegistry
    reg = DeviceRegistry.__new__(DeviceRegistry)
    reg._devices = {pid: {"padspan_id": pid, "identities": [{"kind": "mac", "value": k} for k in keys]}
                    for pid, keys in saved.items()}
    reg._index, reg._ephemeral, reg._dirty = {}, {}, False
    reg._rebuild_index()
    return reg


def _move(monkeypatch, rows, devices=None, saved=None, live=()):
    from homeassistant.helpers import device_registry as dr, entity_platform as ep, entity_registry as er
    from custom_components.padspan_ha.entity_identity import move_to_padspan_ids
    ents, devs = _Ents(rows), _Devs(devices or {})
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


def test_an_old_registry_moves_to_the_padspan_ids_once_and_keeps_everything_else(monkeypatch):
    ents, devs, run = _move(monkeypatch, _OLD, devices={"d1": {(DOMAIN, f"irk:{_HEX}")}, "d2": {(DOMAIN, _TAG)},
                                                         "occ": {(DOMAIN, "padspan_occupancy")}})
    before = {eid: dict(vars(e)) for eid, e in ents.entities.items()}
    assert run() == {"renamed": 5, "aside": 0, "devices": 1, "devices_left": 0}
    assert ents.uids() == {
        "device_tracker.phone": f"padspan_ha__{_PHONE}__tracker", "sensor.phone_area": f"padspan_ha__{_PHONE}__area",
        "sensor.phone_distance_kitchen": f"padspan_ha__{_PHONE}__dist__proxy_kitchen",
        "sensor.tag_distance": f"padspan_ha__{_TAG}__distance", "sensor.keys_area": f"padspan_ha__{_KEYS}__area",
        "sensor.padspan_occupancy_occupancy": "padspan_ha__occupancy_estimate",       # not a label's: as it was
        "sensor.padspan_couch_who": "padspan_ha__subzone__sz_1__who"}
    for eid, e in ents.entities.items():          # the entity_id, name, icon, area, hidden and the rest: unchanged
        assert {k: v for k, v in vars(e).items() if k != "unique_id"} == \
            {k: v for k, v in before[eid].items() if k != "unique_id"}
    assert devs.devices["d1"].identifiers == {(DOMAIN, _PHONE)}
    assert devs.devices["occ"].identifiers == {(DOMAIN, "padspan_occupancy")}
    assert _HEX not in str(ents.uids()) + str([d.identifiers for d in devs.devices.values()])
    # A second run finds nothing to do.
    after = ents.uids()
    assert run() == {"renamed": 0, "aside": 0, "devices": 0, "devices_left": 0}
    assert ents.uids() == after


def test_a_thing_no_longer_saved_goes_by_the_id_worked_out_from_its_key(monkeypatch):
    """Its device was deleted from PadSpan's list: its entity is not provided any more, and its IRK still leaves the
    id, for the PadSpan ID stable_uid_key would name the thing after if it came back. An entity's key cannot be
    read back from its unique_id, so that one stays."""
    from custom_components.padspan_ha.device_registry import key_padspan_id
    ents, devs, run = _move(monkeypatch, _OLD[:1] + _OLD[4:5], devices={"d1": {(DOMAIN, f"irk:{_HEX}")}}, saved={})
    assert run()["renamed"] == 1
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{key_padspan_id(f'irk:{_HEX}')}__tracker",
                           "sensor.keys_area": "padspan_ha__entity_sensor.keys__area"}
    assert devs.devices["d1"].identifiers == {(DOMAIN, key_padspan_id(f"irk:{_HEX}"))}
    # And one named after that worked-out ID before it was saved moves to the saved one once it is.
    ents2, _devs2, run2 = _move(monkeypatch, [("device_tracker.phone", ents.uids()["device_tracker.phone"])])
    assert run2()["renamed"] == 1 and ents2.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker"}


def test_back_from_an_older_version_its_second_entity_is_set_aside_not_deleted(monkeypatch):
    """Going back to a version before this one: it names the phone's entities after its IRK again, finds none, and
    makes a second set (device_tracker.phone_2) while the renamed ones stay unavailable. Updating again, the one on
    the PadSpan ID stays the phone's, with its entity_id and history; the older version's keeps its own entity_id,
    is no longer provided, and goes by the PadSpan ID with a number after it, so the IRK leaves it too."""
    rows = [("device_tracker.phone", f"padspan_ha__{_PHONE}__tracker"),
            ("device_tracker.phone_2", f"padspan_ha__irk_{_HEX}__tracker")]
    ents, _devs, run = _move(monkeypatch, rows)
    assert run() == {"renamed": 0, "aside": 1, "devices": 0, "devices_left": 0}
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker",
                           "device_tracker.phone_2": f"padspan_ha__{_PHONE}__tracker__2"}
    assert run() == {"renamed": 0, "aside": 0, "devices": 0, "devices_left": 0}


def test_two_old_entries_for_one_entity_keep_the_one_without_a_number(monkeypatch):
    """The phone's IRK and its iBeacon key are on one saved device, and an older version named a tracker after
    each: the one with the shortest entity_id takes the PadSpan ID (as pick_uid_key keeps it)."""
    rows = [("device_tracker.phone_3", f"padspan_ha__irk_{_HEX}__tracker"),
            ("device_tracker.phone", "padspan_ha__ibeacon_u_1_2__tracker")]
    ents, _devs, run = _move(monkeypatch, rows)
    assert run()["renamed"] == 1
    assert ents.uids() == {"device_tracker.phone": f"padspan_ha__{_PHONE}__tracker",
                           "device_tracker.phone_3": f"padspan_ha__{_PHONE}__tracker__2"}


def test_an_entity_running_already_is_left_for_the_next_start(monkeypatch):
    ents, _devs, run = _move(monkeypatch, _OLD[:2], live={"device_tracker.phone"})
    assert run()["renamed"] == 1
    assert ents.uids()["device_tracker.phone"] == f"padspan_ha__irk_{_HEX}__tracker"


def test_a_device_whose_padspan_id_another_device_holds_only_loses_its_key(monkeypatch):
    devices = {"new": {(DOMAIN, _PHONE)}, "old": {(DOMAIN, f"irk:{_HEX}"), (DOMAIN, "ps_000000000009")},
               "bare": {(DOMAIN, "ibeacon:u:1:2")}}
    _ents, devs, run = _move(monkeypatch, [], devices=devices)
    assert run() == {"renamed": 0, "aside": 0, "devices": 1, "devices_left": 1}
    assert devs.devices["old"].identifiers == {(DOMAIN, "ps_000000000009")}
    assert devs.devices["bare"].identifiers == {(DOMAIN, "ibeacon:u:1:2")}     # nothing else to go by: left
    assert devs.devices["new"].identifiers == {(DOMAIN, _PHONE)}


def test_new_entities_are_named_after_the_saved_id_and_their_device_too():
    obj = {**_IRK, "age_s": 1, "padspan_id": _PHONE}
    added, _, _ = _boot({f"irk:{_HEX}": obj}, known_pids={_PHONE})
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
    rest = src[src.index("data_key, store, msg = await _init_device_registry()"):]
    assert rest.index("hass.data[DOMAIN][data_key] = store") < rest.index("await", len("data_key, store, msg = await"))


def test_a_key_saved_twice_in_two_cases_goes_by_the_device_the_snapshot_names_it_after(monkeypatch):
    """The label store held a beacon's key in capitals too (IBEACON:...), and the start's backfill saved that as a
    device of its own under another name. The snapshot finds the beacon's own device by its key (stable_uid_key,
    dev_reg.resolve), so its entities go by that one, never the other: else the next poll makes new ones beside them
    (the real Home Assistant upgrade test caught it, sensor.example_companion_area)."""
    from custom_components.padspan_ha.entity_identity import stable_uid_key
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
