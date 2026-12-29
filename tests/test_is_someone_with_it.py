# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One answer to "is someone with this device" (presence_rules.body_of), on evidence of what the device IS.

The radar asks it, and nothing else does ("Things keep their room" and the parked-things suggester keep 0.38.381's own
rules, the owner's choice of Dec 28). Someone is with a device only when a Home
Assistant person carries it, it is a tag lent in Guests, or its own evidence says phone, watch or earbuds (Apple's
pairing record, Microsoft CDP's device type, a phone app's iBeacon, or a key that belongs to a Companion app device by
the model the app registered). Never a name or a label, and anything unknown is a thing: an Apple TV, a HomePod,
another maker's HomeKit sensor or an IRK-tracked Mac sends Apple's records too and is nobody's body (the review of
0.38.382, B1: those had counted as someone).

Who the radar may MOVE is that sure body only. Who it COUNTS (so it holds back) also takes in what may be carried
(presence_rules.maybe_carried, the owner's choice of Dec 28): a key-tracked device, Apple's phone-type records (an Apple
TV or a HomePod sends them too: one in view keeps the radar from placing anyone, the cost he accepted), a tag lent in
Guests.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import presence_rules as PR
from custom_components.padspan_ha import subzones as SZ
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN


def _hex(*body: int) -> str:
    return " ".join(f"0x{b:02X}" for b in body)


UUID = "0a1b2c3d-0000-4000-8000-00000000cafe"
SENT = {(UUID.replace("-", ""), "1", "2")}                 # the iBeacon a phone's Companion app sends
APP_KEYS = {"irk:iphone": "iphone", "irk:watch": "apple_watch", "irk:galaxy": "android", "irk:mac": "other_apple",
            "irk:ipad": "ipad"}                            # phone_report.app_key_kinds: each key's app device kind

# (id, the device, "phone" / "watch" / "earbuds" or None)
DEVICES = [
    ("apple_tv", {"kind": "ble", "user_label": "Living room TV",
                  "manufacturer_data": {"76": _hex(0x10, 0x05, 0x01, 0x18, 0x44, 0x00, 0x00, 0x09, 0x06, *([0] * 6))}}, None),
    ("homepod", {"kind": "ble", "user_label": "Kitchen HomePod",
                 "manufacturer_data": {"76": _hex(0x09, 0x06, 0x03, 0x00, 0xC0, 0xA8, 0x01, 0x05)}}, None),
    ("homekit_sensor", {"kind": "ble", "user_label": "Eve Motion",
                        "manufacturer_data": {"76": _hex(0x06, 0x0D, 0x00, *([0] * 13))}}, None),
    ("mac_by_its_key", {"kind": "private_ble", "key": "irk:mac", "canonical_id": "irk:mac", "user_label": "Studio Mac",
                        "manufacturer_data": {"76": _hex(0x10, 0x05, 0x01, 0x18, 0x44, 0x00, 0x00)}}, None),
    ("ipad_by_its_key", {"kind": "private_ble", "key": "irk:ipad", "canonical_id": "irk:ipad", "user_label": "iPad"}, None),
    ("key_nobody_tied", {"kind": "private_ble", "key": "irk:loose", "canonical_id": "irk:loose", "user_label": "Phone"}, None),
    ("watch_winder", {"kind": "ble", "user_label": "Watch winder", "manufacturer_data": {"1660": _hex(0x01, 0x02)}}, None),
    ("ipad_stand", {"kind": "ibeacon", "user_label": "iPad stand", "ibeacon_uuid": UUID, "ibeacon_major": 9,
                    "ibeacon_minor": 9}, None),
    ("heart_rate_strap", {"kind": "ble", "user_label": "Strap", "service_uuids": ["0000180d-0000-1000-8000-00805f9b34fb"]}, None),
    ("iphone_by_its_key", {"kind": "private_ble", "key": "irk:iphone", "canonical_id": "irk:iphone", "user_label": "Kid",
                           "manufacturer_data": {"76": _hex(0x10, 0x05, 0x01, 0x18, 0x44, 0x00, 0x00)}}, "phone"),
    ("iphone_by_cdp", {"kind": "ble", "user_label": "Kid", "manufacturer_data": {"6": _hex(0x01, 0x06, 0x00)}}, "phone"),
    ("iphone_app_beacon", {"kind": "ibeacon", "user_label": "Kid", "ibeacon_uuid": UUID, "ibeacon_major": 1,
                           "ibeacon_minor": 2}, "phone"),
    ("apple_watch_by_its_key", {"kind": "private_ble", "key": "irk:watch", "canonical_id": "irk:watch", "user_label": "Kid"},
     "watch"),
    ("airpods", {"kind": "ble", "user_label": "Blue", "manufacturer_data": {"76": _hex(0x07, 0x19, *([0] * 25))}}, "earbuds"),
    ("android_phone", {"kind": "ble", "user_label": "Kid", "manufacturer_data": {"6": _hex(0x01, 0x08, 0x00)}}, "phone"),
    ("galaxy_watch_by_its_key", {"kind": "private_ble", "key": "irk:galaxy", "canonical_id": "irk:galaxy",
                                 "user_label": "Kid"}, "phone"),
]
IDS = [d[0] for d in DEVICES]
# Not sure, but may be carried: counted by the radar, never moved (presence_rules.maybe_carried).
MAYBE = {"apple_tv", "homepod", "mac_by_its_key", "ipad_by_its_key", "key_nobody_tied"}
HOUR = 3600.0


def _hass(settings=None):
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=dict(settings or {})),
                          "_carry_evidence": (float("-inf"), set(), {})}}
    hass.states.async_all.side_effect = lambda domain=None: []
    hass.states.get.side_effect = lambda eid: None
    return hass


def _obj(name, dev):
    return {"key": f"k_{name}", "room": "Den", "floor_id": "main", "x_m": 4.0, "y_m": 2.0, "age_s": 1.0, **dev}


@pytest.mark.parametrize("name,dev,kind", DEVICES, ids=IDS)
def test_what_it_is_decides_never_its_name(name, dev, kind):
    obj = _obj(name, dev)
    assert PR.carried_kind(obj, SENT, APP_KEYS) == kind
    assert PR.body_of(_hass(), obj, persons=[], phone_beacons=SENT, app_keys=APP_KEYS) == \
        (f"worn:{obj['key']}" if kind else None)
    if not kind:
        assert PR.maybe_carried(obj) is (name in MAYBE)


@pytest.mark.parametrize("name,dev,kind", DEVICES, ids=IDS)
def test_things_keep_their_room_as_before_for_each(monkeypatch, name, dev, kind):
    """"Things keep their room" does not ask body_of (the owner's choice, Dec 28): as in 0.38.381, a device no Home
    Assistant person carries keeps its room for the hours, a phone, watch or earbuds nobody linked included."""
    def asked(*_a, **_k):
        raise AssertionError("Things keep their room asked body_of")
    monkeypatch.setattr(PR, "body_of", asked)
    monkeypatch.setattr(PR, "carry_evidence", asked)
    assert PR.device_away_timeout_s(_hass({"thing_away_timeout_h": 6}), _obj(name, dev)) == 6 * HOUR
    carried = _hass({"thing_away_timeout_h": 6, "atlas_3d_carries": {"person.alex": [_obj(name, dev)["key"]]}})
    assert PR.device_away_timeout_s(carried, _obj(name, dev)) == 300.0


RADAR = {"id": "rd_1", "floor_id": "main", "room": "Den", "x_m": 0.0, "y_m": 2.0, "facing_deg": None,
         "presence": "binary_sensor.p", "distance": "sensor.d"}
DEN = {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [6, 0], [6, 4], [0, 4]]}


@pytest.mark.parametrize("name,dev,kind", DEVICES, ids=IDS)
def test_the_radar_for_each(monkeypatch, name, dev, kind):
    """Alone in the radar's field: only a sure body (a phone, watch or earbuds) is moved onto the ring; one that may be
    carried is counted and not moved; a thing is nobody. Beside a linked person: a sure or a maybe body makes a crowd
    (the radar holds back), a thing never does."""
    monkeypatch.setattr(PR, "carry_evidence", lambda hass: (SENT, APP_KEYS), raising=False)
    alex = {"key": "alex", "kind": "private_ble", "user_label": "Alex", "room": "Den", "floor_id": "main",
            "x_m": 3.0, "y_m": 1.0, "age_s": 1.0}
    hass = _hass({"atlas_3d_carries": {"person.alex": ["alex"]}})
    counted = bool(kind) or name in MAYBE
    alone = SZ.bodies_in_view(hass, {"rd_1": RADAR}, {"Den": DEN}, [_obj(name, dev)], [])["rd_1"]
    assert bool(alone) is counted
    spots, status = SZ.radar_spots({"rd_1": RADAR}, {"Den": DEN}, [_obj(name, dev)], {"rd_1": alone},
                                   {"rd_1": (3.0, None)}, {})
    assert (0 in spots) is bool(kind)
    rows = [alex, _obj(name, dev)]
    both = SZ.bodies_in_view(hass, {"rd_1": RADAR}, {"Den": DEN}, rows, [])["rd_1"]
    assert len(both) == (2 if counted else 1)
    spots, status = SZ.radar_spots({"rd_1": RADAR}, {"Den": DEN}, rows, {"rd_1": both}, {"rd_1": (3.0, None)}, {})
    assert status["rd_1"] == ("crowd" if counted else "placed") and (spots == {}) is counted


@pytest.mark.parametrize("name,dev,kind", DEVICES, ids=IDS)
def test_the_suggester_still_refuses_on_doubt(name, dev, kind):
    """The parked-things suggester asks a different question, "may this be parked?", and refuses on doubt (not a steady
    tag's kind, or anything that might be worn): nothing it suggests is something someone is with, and it is 0.38.381's
    check, unchanged."""
    obj = _obj(name, dev)
    if kind:
        assert not PR.looks_parked(_hass(), obj, phone_beacons=SENT)
    if name in ("watch_winder",):
        assert PR.looks_parked(_hass(), obj, phone_beacons=SENT) is False, "named like a worn thing: still refused"


def test_a_person_is_someone_and_a_lent_guest_tag_may_be_whatever_the_device():
    tv = _obj("tv", DEVICES[0][1])
    hass = _hass({"atlas_3d_carries": {"person.alex": [tv["key"]]}})
    assert PR.body_of(hass, tv, persons=[], phone_beacons=(), app_keys={}) == "person.alex"
    tile = _obj("winder", DEVICES[6][1])
    assert PR.body_of(_hass(), tile, persons=[], phone_beacons=(), app_keys={}) is None
    assert PR.maybe_carried(tile, {tile["key"]}) and not PR.maybe_carried(tile, set())


def test_a_key_is_a_phone_s_by_the_model_its_app_registered(monkeypatch):
    """phone_report.app_key_kinds: a key saved from a phone, given by its Companion app's entry, or by its BLE
    Transmitter sensor, is that app device's kind; a key no app device holds is not in it."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from custom_components.padspan_ha import phone_report as PRep
    from custom_components.padspan_ha import private_ble_resolver as R

    def dev(did, model, maker, entry):
        return SimpleNamespace(id=did, model=model, manufacturer=maker, config_entry_id=entry)
    devices = [dev("d_iphone", "iPhone17,1", "Apple", "e_iphone"), dev("d_watch", "Watch7,1", "Apple", "e_watch"),
               dev("d_mac", "Mac15,3", "Apple", "e_mac"), dev("d_galaxy", "SM-R930", "samsung", "e_galaxy")]
    sensor = SimpleNamespace(entity_id="sensor.galaxy_ble_transmitter", device_id="d_galaxy", platform="mobile_app")
    reg = SimpleNamespace(entities={"sensor.galaxy_ble_transmitter": sensor},
                          async_get=lambda eid: sensor if eid == sensor.entity_id else None)
    monkeypatch.setattr(er, "async_get", lambda hass: reg, raising=False)
    monkeypatch.setattr(dr, "async_get", lambda hass: SimpleNamespace(devices={d.id: d for d in devices}), raising=False)
    hass = _hass({"irk_devices": [{"irk_hex": "00" * 15 + "01", "device_id": "d_watch"}]})
    entries = [SimpleNamespace(entry_id=e, data={"os_name": os}) for e, os in
               (("e_iphone", "iOS"), ("e_watch", "watchOS"), ("e_mac", "macOS"), ("e_galaxy", "Android"))]
    hass.config_entries.async_entries.side_effect = lambda domain: entries if domain == "mobile_app" else []
    watch = "irk:" + ("00" * 15 + "01")
    res = SimpleNamespace(has_devices=lambda: True, identities=lambda: [
        ("irk:AA", "mobile_app", "", "e_iphone", ""), (watch, "padspan", "", "", ""), ("irk:MM", "mobile_app", "", "e_mac", ""),
        ("irk:GG", "companion_sensor", "", "", "sensor.galaxy_ble_transmitter"), ("irk:LOOSE", "padspan", "", "", "")])
    monkeypatch.setitem(R._resolvers, id(hass), res)
    assert PRep.app_key_kinds(hass) == {"irk:aa": "iphone", watch: "apple_watch", "irk:mm": "other_apple",
                                        "irk:gg": "android"}
