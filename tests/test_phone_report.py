"""The opt-in report's health.phones (phone_report.py): does anything but a key
follow an iPhone, and how well does each way work?

The owner asked for real field data on it. A house sends, as words and counts:
each phone, watch or tablet by kind and by the way PadSpan follows it, and for
each Bluetooth way the share of polls with a fresh reading and with a room and
the gaps over 10 minutes, kept apart for the time its person was home (by a
location or router tracker, never a Bluetooth one) and all day where nothing
can tell. Never a name, an address, a key or a person.

The point is a fair comparison between a key and the ways without one, so the
rules are the same for every way: a device never heard in the window is its own
figure (silent, and its hours) beside the shares of those heard; an address someone named for a phone that has a key now is
a leftover; another integration following a phone by its key is a key way; a
bridging guess is never "heard"; one phone is never counted twice.

The house below is made up: an iPhone with a key from irk-capture tied to its
Companion app, an iPhone followed by a rotating address someone named, an
Android phone followed by the Companion app's beacon, an iPhone with only the
app's GPS, an iPad whose person carries a watch PadSpan follows by its key, and
a key ring that is no phone.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import phone_report as P
from custom_components.padspan_ha import private_ble_resolver as pbr
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_OBJECTS, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.label_follow import LabelLinks

_IRK_A = "00112233445566778899aabbccddeeff"          # the iPhone's key, from irk-capture
_IRK_C = "ffeeddccbbaa99887766554433221100"          # the watch's, from Private BLE Device
_MAC_SAM = "5A:11:22:33:44:55"                        # a rotating address, named by hand
_MAC_KEYS = "D4:11:22:33:44:66"                       # a key ring's fixed address
_UUID_J = "fda50693-a4e2-4fb1-afcf-c6eb07647825"      # the Android phone's Companion app beacon
_IB_J = f"ibeacon:{_UUID_J}:100:40004"
_KEY_A, _KEY_C, _SAM = "irk:" + _IRK_A, "irk:" + _IRK_C, f"ble:{_MAC_SAM}"
_SECRETS = [_IRK_A, _IRK_C, _MAC_SAM, _MAC_KEYS, _UUID_J, _UUID_J.replace("-", ""), "Alex", "Sam", "Jordan",
            "Robin", "Casey", "iPhone16,2", "Pixel 8", "Kitchen", "Den", "device_tracker", "person.", "dev-"]
_ROOT = Path(__file__).resolve().parents[1]


def _ent(eid, device_id=None, platform="mobile_app", entry=None):
    return SimpleNamespace(entity_id=eid, device_id=device_id, platform=platform, disabled_by=None,
                           config_entry_id=entry)


def _st(eid, state, **attrs):
    return SimpleNamespace(entity_id=eid, state=state, attributes=attrs)


def _house(monkeypatch, *, enabled=True):
    """A made-up house, registries and all. h.home(tracker, state) moves a tracker."""
    from homeassistant.helpers import device_registry as dr_mod, entity_registry as er_mod
    devices = {
        "dev-alex": SimpleNamespace(id="dev-alex", config_entry_id="e-alex", model="iPhone16,2", manufacturer="Apple",
                                    name="Alex's iPhone", name_by_user=None),
        "dev-jordan": SimpleNamespace(id="dev-jordan", config_entry_id="e-jordan", model="Pixel 8",
                                      manufacturer="Google", name="Jordan's Pixel 8", name_by_user=None),
        "dev-robin": SimpleNamespace(id="dev-robin", config_entry_id="e-robin", model="iPhone15,4",
                                     manufacturer="Apple", name="Robin's iPhone", name_by_user=None),
        "dev-casey": SimpleNamespace(id="dev-casey", config_entry_id="e-casey", model="iPad13,1", manufacturer="Apple",
                                     name="Casey's iPad", name_by_user=None),
        "dev-casey-watch": SimpleNamespace(id="dev-casey-watch", config_entry_id="e-pbd", model=None,
                                           manufacturer=None, name="Casey's Apple Watch", name_by_user=None),
        "dev-light": SimpleNamespace(id="dev-light", config_entry_id="e-hue", model="LCA001", manufacturer="Signify",
                                     name="Kitchen light", name_by_user=None),
    }
    ents = {e.entity_id: e for e in (
        _ent("device_tracker.alex_iphone", "dev-alex"), _ent("device_tracker.jordan_pixel", "dev-jordan"),
        _ent("sensor.jordan_pixel_ble_transmitter", "dev-jordan"), _ent("device_tracker.robin_iphone", "dev-robin"),
        _ent("device_tracker.casey_ipad", "dev-casey"),
        _ent("device_tracker.alex_padspan", None, DOMAIN),
        _ent("device_tracker.alex_router", None, "unifi"),
        _ent("device_tracker.casey_s_apple_watch", "dev-casey-watch", "private_ble_device", "e-pbd"),
    )}
    monkeypatch.setattr(dr_mod, "async_get", lambda hass: SimpleNamespace(devices=devices), raising=False)
    monkeypatch.setattr(er_mod, "async_get", lambda hass: SimpleNamespace(entities=ents, async_get=ents.get),
                        raising=False)
    states = {
        "device_tracker.alex_iphone": _st("device_tracker.alex_iphone", "home", source_type="gps"),
        "device_tracker.jordan_pixel": _st("device_tracker.jordan_pixel", "home", source_type="gps"),
        "device_tracker.robin_iphone": _st("device_tracker.robin_iphone", "not_home", source_type="gps"),
        "device_tracker.casey_ipad": _st("device_tracker.casey_ipad", "home", source_type="gps"),
        # Trackers that hear Bluetooth: never asked whether anyone is home.
        "device_tracker.casey_s_apple_watch": _st("device_tracker.casey_s_apple_watch", "not_home",
                                                  source_type="bluetooth_le"),
        "device_tracker.alex_padspan": _st("device_tracker.alex_padspan", "Kitchen", source_type="bluetooth_le"),
        # Alex's second tracker: the router's.
        "device_tracker.alex_router": _st("device_tracker.alex_router", "home", source_type="router"),
        "sensor.jordan_pixel_ble_transmitter": _st("sensor.jordan_pixel_ble_transmitter", "Transmitting",
                                                   UUID=_UUID_J, Major=100, Minor=40004),
    }
    persons = [
        _st("person.alex", "home", friendly_name="Alex", device_trackers=[
            "device_tracker.alex_iphone", "device_tracker.alex_padspan", "device_tracker.alex_router"]),
        _st("person.casey", "home", friendly_name="Casey",
            device_trackers=["device_tracker.casey_ipad", "device_tracker.casey_s_apple_watch"]),
    ]
    zones = [_st("zone.home", "2", friendly_name="Home", latitude=49.0, longitude=-123.0, radius=100),
             _st("zone.garden", "0", friendly_name="Garden", latitude=49.0001, longitude=-123.0, radius=5),
             _st("zone.work", "0", friendly_name="Work", latitude=49.2, longitude=-123.1, radius=100)]

    def _all(domain=None):
        return {"person": persons, "zone": zones}.get(domain, [])

    entries = [SimpleNamespace(entry_id="e-alex", data={"os_name": "iOS"}),
               SimpleNamespace(entry_id="e-jordan", data={"os_name": "Android"}),
               SimpleNamespace(entry_id="e-robin", data={"os_name": "iOS"}),
               SimpleNamespace(entry_id="e-casey", data={"os_name": "iPadOS"})]
    pbd = [SimpleNamespace(entry_id="e-pbd", data={})]
    labels = {_MAC_SAM: {"label": "Sam's iPhone"}, _MAC_KEYS: {"label": "Alex's keys"},
              _IB_J.upper(): {"label": "Jordan's Pixel"}}
    settings = SimpleNamespace(data={
        "telemetry_enabled": enabled,
        "telemetry_install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60",
        "irk_devices": [{"name": "Alex's iPhone", "irk_hex": _IRK_A, "via": "irk_capture", "device_id": "dev-alex"}],
        "followed_addrs": [_IB_J.upper()],
    })
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: settings, DATA_OBJECTS: SimpleNamespace(all=lambda: dict(labels))}}
    h.config_entries.async_entries = lambda domain: {"mobile_app": entries, "private_ble_device": pbd}.get(domain, [])
    h.states = SimpleNamespace(get=lambda eid, default=None: states.get(eid, default), async_all=_all)
    r = pbr.PrivateBLEResolver(h)
    r._devices = [{"canonical_id": _KEY_A, "name": "Alex's iPhone", "irk_bytes": bytes.fromhex(_IRK_A)},
                  {"canonical_id": _KEY_C, "name": "Casey's Apple Watch", "irk_bytes": bytes.fromhex(_IRK_C)}]
    r._source_info = [{"source": "padspan", "via": "irk_capture"},
                      {"source": "private_ble_device", "entry_id": "e-pbd"}]
    pbr._resolvers[id(h)] = r
    h.home = lambda tracker, state: setattr(states[tracker], "state", state)
    h.labels, h.ents, h.devices, h.states_by_id, h.persons = labels, ents, devices, states, persons
    return h


@pytest.fixture
def house(monkeypatch):
    h = _house(monkeypatch)
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
    yield h
    pbr._resolvers.pop(id(h), None)


_FIRST = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc).timestamp()
_real_persist = T._persist_counters           # the fixture stubs it; the tests of the file put it back


def _objects(*, alex_age=3.0, sam_age=2.0, jordan_age=1.0, casey_age=4.0, drop=()):
    """The poll's result as the coordinator hands it over: the house's devices and a stranger."""
    out = {
        _KEY_A: {"key": _KEY_A, "kind": "private_ble", "age_s": alex_age, "room": "Kitchen",
                 "private_ble_name": "Alex's iPhone"},
        _KEY_C: {"key": _KEY_C, "kind": "private_ble", "age_s": casey_age, "room": "Office",
                 "private_ble_name": "Casey's Apple Watch", "linked_entities": ["device_tracker.casey_s_apple_watch"]},
        _SAM: {"key": _SAM, "kind": "ble", "address": _MAC_SAM, "age_s": sam_age, "room": "Den",
               "user_label": "Sam's iPhone", "identified": True, "address_type": "random",
               "first_seen": datetime.fromtimestamp(_FIRST - 300, tz=timezone.utc).isoformat()},
        f"ble:{_MAC_KEYS}": {"key": f"ble:{_MAC_KEYS}", "kind": "ble", "address": _MAC_KEYS, "age_s": 5.0,
                             "room": "Den", "user_label": "Alex's keys", "identified": True, "address_type": "random"},
        _IB_J: {"key": _IB_J, "kind": "ibeacon", "age_s": jordan_age, "room": "Hall", "user_label": "Jordan's Pixel",
                "identified": True},
        "ble:7B:00:00:00:00:01": {"key": "ble:7B:00:00:00:00:01", "kind": "ble", "age_s": 1.0, "room": "Hall"},
    }
    for k in drop:
        out.pop(k, None)
    return out


def _mine(objects):
    return lambda key: bool((objects.get(key) or {}).get("identified") or (objects.get(key) or {}).get("user_label")
                            or (objects.get(key) or {}).get("kind") == "private_ble")


def _poll(h, objects, t, links=None):
    if links is not None:
        h.data[DOMAIN]["label_links"] = links
    P.note_poll(h, objects, _mine(objects), now=t, wall=_FIRST + t)


def _run_polls(h, n, t, objects, links=None, step=10.0):
    for _ in range(n):
        _poll(h, objects(t) if callable(objects) else objects, t, links)
        t += step
    return t


# ── what a device is, and whose ─────────────────────────────────────────────

def test_the_kind_comes_from_the_app_s_model_then_the_broadcast_then_kind_words():
    assert P.app_kind("iPhone16,2", "Apple", "iOS") == "iphone"
    assert P.app_kind("iPad13,1", "Apple", "iPadOS") == "ipad"
    assert P.app_kind("MacBookPro18,3", "Apple", "macOS") == "other_apple"
    assert P.app_kind("Pixel 8", "Google", "Android") == "android"
    assert P.app_kind("SM-S918B", "samsung", None) == "android"
    assert P.app_kind("", "", "") == "unknown"
    assert P.kind_from_words("Alex's iPhone 15") == "iphone"
    assert P.kind_from_words("Jordan's Galaxy S23") == "android"
    assert P.kind_from_words("Casey's Apple Watch") == "apple_watch"
    assert P.kind_from_words("Casey's Watch") is None and P.kind_from_words("Casey's Watch", keyed=True) == "apple_watch"
    assert P.kind_from_words("Galaxy Watch", keyed=True) == "android"
    # Kind words only: keys, a tag, earbuds, a maker alone, a person's name say no kind.
    for text in ("Alex's keys", "AirPods Pro", "Pixel Buds", "iPhone tag", "Samsung TV", "Xiaomi thermometer", "Alex"):
        assert P.kind_from_words(text) is None, text
    nearby = {"manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"}}
    assert P.own_kind(nearby, []) == "other_apple", "Nearby Info says Apple, never which"
    assert P.own_kind(nearby, ["Sam's iPhone"]) == "iphone", "an Apple word narrows it"
    assert P.own_kind(nearby, ["Sam's Galaxy"]) == "other_apple", "a name never overrides the broadcast"
    assert P.own_kind({"what_it_is": "iPhone"}, ["Pixel"]) == "iphone", "Microsoft's broadcast says it outright"
    assert P.own_kind({}, ["Sam's Pixel 7"]) == "android", "the last resort: a kind word"
    assert P.own_kind({}, ["Sam"]) == "unknown", "never a person's name"


def test_names_never_tie_anything_to_anything(house):
    """Review: name heuristics kept biasing the comparison. Only explicit links tie; every
    name-matching helper is gone, and things with no link are counted on their own."""
    for gone in ("same_phone_name", "ties_to", "_app_named", "kinds_agree", "said_kind", "_shares_owner"):
        assert not hasattr(P, gone), gone
    house.devices["dev-alex"].name = "Alex"
    house.data[DOMAIN][DATA_SETTINGS].data["irk_devices"] = []                # the key's own tie gone too
    objs = _objects()
    _label(house, objs, "5D:44:55:66:77:88", "Alex's iPhone")
    known = P.classify(house, objs, _mine(objs))
    assert known.tracks[_KEY_A].app is None and known.tracks["ble:5D:44:55:66:77:88"].app is None
    assert (known.tracks["ble:5D:44:55:66:77:88"].kind, known.tracks["ble:5D:44:55:66:77:88"].way) == ("iphone", "addr")
    out = P.section(house, P.window(house), objs, None, _mine(objs))
    assert out["ways"]["iphone"]["key_irk_capture"]["untied"] == 1 and out["ways"]["iphone"]["addr"]["untied"] == 2
    assert out["ways"]["iphone"]["gps"]["n"] == 2, "Alex's and Robin's app phones: no way tied to either"


def test_the_explicit_links_that_tie(house):
    """A key saved from the phone (device_id), the app's beacon UUID, a thing on the app's own
    Home Assistant device; and whose: a person's configured trackers, PadSpan's own among them."""
    objs = _objects()
    known = P.classify(house, objs, _mine(objs))
    assert known.tracks[_KEY_A].app.device_id == "dev-alex"                   # the key's own record
    assert known.tracks[_IB_J].app.device_id == "dev-jordan"                  # the beacon's UUID
    # An address on Robin's app device (a Bluetooth connection of it): Robin's phone, whatever its name.
    objs["ble:5B:22:33:44:55:66"] = {"key": "ble:5B:22:33:44:55:66", "kind": "ble", "address": "5B:22:33:44:55:66",
                                     "age_s": 2.0, "room": "Hall", "user_label": "Pocket", "identified": True,
                                     "address_type": "random", "device": {"device_id": "dev-robin"}}
    # Sam's address, whose person lists PadSpan's own tracker for it.
    house.ents["device_tracker.sam"] = SimpleNamespace(entity_id="device_tracker.sam", device_id=None, platform=DOMAIN,
                                                       disabled_by=None, config_entry_id=None,
                                                       unique_id=f"{DOMAIN}__{_MAC_SAM.replace(':', '_')}__tracker")
    objs[_SAM]["canonical_id"] = _MAC_SAM
    house.persons.append(_st("person.sam", "home", friendly_name="Sam", device_trackers=["device_tracker.sam"]))
    known = P.classify(house, objs, _mine(objs))
    t = known.tracks["ble:5B:22:33:44:55:66"]
    assert (t.kind, t.way, t.app.device_id, t.gate) == ("iphone", "addr", "dev-robin", "home")
    assert known.tracks[_SAM].person.entity_id == "person.sam" and known.tracks[_SAM].app is None


def test_each_phone_is_classified_by_kind_way_and_who_can_say_it_is_home(house):
    objs = _objects()
    known = P.classify(house, objs, _mine(objs))
    got = {k: (t.kind, t.way, t.own, t.people, t.gate) for k, t in known.tracks.items()}
    assert got == {
        # The key from irk-capture, tied to its Companion app: the phone's own GPS first, then Alex's router.
        # Never PadSpan's own tracker for it.
        _KEY_A: ("iphone", "key_irk_capture", ["device_tracker.alex_iphone"], ["device_tracker.alex_router"], "home"),
        # The watch's key: its own tracker is Private BLE Device's, which hears Bluetooth: never asked.
        # Its person (by that tracker) has another, the iPad's GPS, that says whether Casey is home.
        _KEY_C: ("apple_watch", "key_private_ble_device", [], ["device_tracker.casey_ipad"], "home"),
        # A rotating address someone named: nothing links it to anyone, so nothing says home: counted all day.
        _SAM: ("iphone", "addr", [], [], "day"),
        # The Android phone's Companion app beacon (its UUID is the transmitter's).
        _IB_J: ("android", "app", ["device_tracker.jordan_pixel"], [], "home"),
    }, "the key ring and the stranger are no one's phone"
    assert known.tracks[_SAM].root == _MAC_SAM
    app, others = P._app_rows(known, known.tracks, set())
    assert others == {"iphone/gps": 1, "ipad/person": 1}
    assert app == {"android": 1, "android_bt_set": 1, "ipad": 1, "iphone": 2, "iphone_bt_set": 1}


def test_an_old_address_named_for_a_phone_that_has_a_key_is_counted_on_its_own(house):
    """Review probe: an old rotating address of Alex's iPhone, named before its key. No explicit
    link says it is that phone, so no name supersedes it: it is its own row, said untied."""
    objs = _objects()
    _label(house, objs, "6E:12:34:56:78:9A", "Alex's iPhone")
    known = P.classify(house, objs, _mine(objs))
    t = known.tracks["ble:6E:12:34:56:78:9A"]
    assert (t.kind, t.way, t.app) == ("iphone", "addr", None)
    # Likewise an address named only for an owner, by an Android broadcast, beside an Apple Watch's key.
    _label(house, objs, "5F:12:34:56:78:9A", "Casey")
    objs["ble:5F:12:34:56:78:9A"]["what_it_is"] = "Android device"
    t = P.classify(house, objs, _mine(objs)).tracks["ble:5F:12:34:56:78:9A"]
    assert (t.kind, t.way, t.app) == ("android", "addr", None)


def test_another_integration_following_a_keyed_phone_is_a_key_way(house):
    """Another integration's room tracker for a phone it follows by a key: linked to a key's
    object, on or reached through a Private BLE Device's device (the key's phone and person
    then), or an Apple device placed by one that hears Bluetooth. Never by its name."""
    house.ents["sensor.alex_iphone_area"] = _ent("sensor.alex_iphone_area", "dev-bermuda", "bermuda")
    house.ents["sensor.casey_watch_room"] = _ent("sensor.casey_watch_room", "dev-casey-watch", "mqtt_room")
    house.ents["sensor.iphone_15_area"] = _ent("sensor.iphone_15_area", "dev-bermuda-3", "bermuda")
    house.ents["sensor.pats_pixel_area"] = _ent("sensor.pats_pixel_area", "dev-bermuda-4", "bermuda")
    house.ents["sensor.watch_room"] = _ent("sensor.watch_room", "dev-bermuda-5", "bermuda")
    house.ents["sensor.linked_area"] = _ent("sensor.linked_area", "dev-bermuda-6", "bermuda")
    # Bermuda's own device for the watch, reached through the Private BLE Device's device.
    house.devices["dev-bermuda-5"] = SimpleNamespace(id="dev-bermuda-5", config_entry_id="e-bermuda", model=None,
                                                     manufacturer=None, name="Wrist", name_by_user=None,
                                                     via_device_id="dev-casey-watch")
    objs = _objects()
    for eid, name in (("sensor.alex_iphone_area", "Alex's iPhone Area"),     # no link: an Apple device, Bermuda's
                      ("sensor.casey_watch_room", "C's watch"),              # on the Private BLE Device's device
                      ("sensor.iphone_15_area", "iPhone 15 Area"),
                      ("sensor.pats_pixel_area", "Pat's Pixel Area"),        # Android: Bermuda may follow its MAC
                      ("sensor.watch_room", "Wrist room"),                   # through the via device
                      ("sensor.linked_area", "Somewhere")):                  # linked to the key's own object
        objs[f"entity:{eid}"] = {"key": f"entity:{eid}", "kind": "entity", "entity_id": eid, "name": name,
                                 "room": "Kitchen", "identified": True}
    objs["entity:sensor.linked_area"]["canonical_id"] = _KEY_A
    known = P.classify(house, objs, _mine(objs))
    t = known.tracks["entity:sensor.alex_iphone_area"]
    assert (t.kind, t.way, t.app) == ("iphone", "key_bermuda", None), "an Apple device, but no link says whose"
    t = known.tracks["entity:sensor.casey_watch_room"]
    assert (t.kind, t.way, t.person is known.tracks[_KEY_C].person) == ("apple_watch", "key_espresense", True)
    assert known.tracks["entity:sensor.iphone_15_area"].way == "key_bermuda"
    assert known.tracks["entity:sensor.pats_pixel_area"].way == "entity"
    t = known.tracks["entity:sensor.watch_room"]
    assert (t.kind, t.way, t.person is known.tracks[_KEY_C].person) == ("apple_watch", "key_bermuda", True)
    t = known.tracks["entity:sensor.linked_area"]
    assert (t.kind, t.way, t.app.device_id) == ("iphone", "key_bermuda", "dev-alex")


def test_a_key_not_tied_to_an_app_phone_is_counted_on_its_own_and_said_untied(house):
    """No guessing whether an untied key is an app phone: both are counted, and the report
    says how many ways are untied so a reader knows how many may be counted twice."""
    pbr._resolvers[id(house)]._devices.append(
        {"canonical_id": "irk:" + "ab" * 16, "name": "Robin phone 2", "irk_bytes": bytes.fromhex("ab" * 16)})
    pbr._resolvers[id(house)]._source_info.append({"source": "private_ble_device"})
    objs = _objects()
    known = P.classify(house, objs, _mine(objs))
    assert known.tracks["irk:" + "ab" * 16].app is None
    out = P.section(house, P.window(house), objs, None, _mine(objs))
    assert out["ways"]["iphone"]["gps"]["n"] == 1
    assert out["ways"]["unknown"]["key_private_ble_device"] == {"n": 1, "untied": 1}


def test_a_key_that_never_matches_still_counts_as_set_up(house):
    objs = _objects(drop=(_KEY_A,))
    known = P.classify(house, objs, _mine(objs))
    assert (known.tracks[_KEY_A].kind, known.tracks[_KEY_A].way) == ("iphone", "key_irk_capture")


def test_the_app_s_beacon_from_an_iphone_would_show_as_an_iphone(house):
    """Expected Android only; the data is left to show it."""
    house.data[DOMAIN][DATA_SETTINGS].data["irk_devices"] = []
    house.devices["dev-jordan"].model, house.devices["dev-jordan"].manufacturer = "iPhone17,3", "Apple"
    house.config_entries.async_entries("mobile_app")[1].data["os_name"] = "iOS"
    objs = _objects()
    t = P.classify(house, objs, _mine(objs)).tracks[_IB_J]
    assert (t.kind, t.way) == ("iphone", "app")


def test_a_fixed_or_public_address_is_addr_fixed_and_never_timed(house):
    house.labels["0C:11:22:33:44:77"] = {"label": "Pat's Pixel 7"}       # public-shaped, no radio's word on it
    objs = _objects()
    objs["ble:0C:11:22:33:44:77"] = {"key": "ble:0C:11:22:33:44:77", "kind": "ble", "address": "0C:11:22:33:44:77",
                                     "age_s": 2.0, "room": "Den", "user_label": "Pat's Pixel 7", "identified": True}
    t = P.classify(house, objs, _mine(objs)).tracks["ble:0C:11:22:33:44:77"]
    assert (t.way, t.root) == ("addr_fixed", "")
    _run_polls(house, 30, 0.0, objs)
    assert "android/addr_fixed/day" in P.window(house).rows and not P.window(house).spans


# ── each poll: who is home, and fair counts ─────────────────────────────────

def test_the_counts_say_how_often_a_way_was_fresh_placed_and_lost_only_while_home(house):
    t = _run_polls(house, 60, 0.0, _objects())                            # 10 minutes heard, in a room
    t = _run_polls(house, 90, t, _objects(drop=(_KEY_A,)))                # 15 unheard at home: one gap
    house.home("device_tracker.alex_iphone", "Work")                      # out: not counted at all
    t = _run_polls(house, 30, t, _objects(drop=(_KEY_A,)))
    house.home("device_tracker.alex_iphone", "Garden")                    # a zone inside home is home
    t = _run_polls(house, 30, t, _objects())
    w = P.window(house)
    polls, aged, fresh, placed, gaps, secs, guess = w.rows["iphone/key_irk_capture/home"]
    assert (polls, aged, fresh, placed, gaps, guess) == (180, 180, 90, 90, 1, 0)
    assert secs == pytest.approx(1790.0) and w.secs == pytest.approx(2090.0)
    assert w.rows["android/app/home"][:5] == [210, 210, 210, 210, 0]
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert out["ways"]["iphone"]["key_irk_capture"] == {
        "n": 1, "home": {"n": 1, "hours": 0.5, "fresh": 50, "room": 50, "gaps": 1}}
    assert out["ways"]["iphone"]["addr"] == {"n": 1, "untied": 1, "day": {"n": 1, "hours": 0.6, "fresh": 100,
                                                                          "room": 100, "gaps": 0}}
    assert out["ways"]["iphone"]["gps"] == {"n": 1} and out["ways"]["ipad"]["person"] == {"n": 1}
    assert out["hours"] == 0.6
    assert out["app"] == {"android": 1, "android_bt_heard": 1, "android_bt_set": 1, "ipad": 1, "iphone": 2,
                          "iphone_bt_heard": 1, "iphone_bt_set": 1}
    P.check(out)


def test_the_phone_s_own_tracker_decides_before_its_person_s(house):
    """Review probe: Alex out with the iPhone while another of Alex's trackers stays home."""
    house.home("device_tracker.alex_iphone", "not_home")
    _run_polls(house, 60, 0.0, _objects(drop=(_KEY_A,)))
    assert "iphone/key_irk_capture/home" not in P.window(house).rows
    assert P.window(house).pending == {} or all("iphone/key_irk_capture/home" not in p
                                                for p in P.window(house).pending.values())
    # The phone's own tracker can't say (unavailable): the person's other one, the router, decides.
    house.home("device_tracker.alex_iphone", "unavailable")
    _run_polls(house, 6, 600.0, _objects())
    assert P.window(house).rows["iphone/key_irk_capture/home"][0] == 6
    # The person's trackers disagree (one of them out): nobody can say, nothing counted.
    house.persons[0].attributes["device_trackers"].append("device_tracker.alex_car")
    house.ents["device_tracker.alex_car"] = _ent("device_tracker.alex_car", None, "life360")
    house.states_by_id["device_tracker.alex_car"] = _st("device_tracker.alex_car", "Work", source_type="gps")
    house.data[DOMAIN][P._DATA].known = None                                # who is who, again
    _run_polls(house, 6, 700.0, _objects())
    assert P.window(house).rows["iphone/key_irk_capture/home"][0] == 6


def test_a_bluetooth_tracker_never_says_whether_anyone_is_home(house):
    """The watch's own tracker is Private BLE Device's, which says not_home exactly when
    Bluetooth misses it; Casey's iPad's GPS says home, and that is what counts."""
    assert house.states_by_id["device_tracker.casey_s_apple_watch"].state == "not_home"
    _run_polls(house, 30, 0.0, _objects(drop=(_KEY_C,)))
    assert P.window(house).pending                                         # counted, waiting to be heard
    _run_polls(house, 30, 300.0, _objects())
    assert P.window(house).rows["apple_watch/key_private_ble_device/home"][0] == 60
    # A person whose only tracker hears Bluetooth: nothing can say, so the watch is counted all day.
    house.persons[1].attributes["device_trackers"] = ["device_tracker.casey_s_apple_watch"]
    known = P.classify(house, _objects(), _mine(_objects()))
    assert known.tracks[_KEY_C].gate == "day"


def test_home_and_all_day_are_never_one_row(house):
    """Review: a phone followed by an address with no tracker is not scored against its
    away time beside one counted only while home."""
    house.labels["5B:22:33:44:55:66"] = {"label": "Robin's iPhone"}
    objs = _objects()
    objs["ble:5B:22:33:44:55:66"] = {"key": "ble:5B:22:33:44:55:66", "kind": "ble", "address": "5B:22:33:44:55:66",
                                     "age_s": 2.0, "room": "Hall", "user_label": "Robin's iPhone", "identified": True,
                                     "address_type": "random", "device": {"device_id": "dev-robin"}}  # Robin's app
    house.home("device_tracker.robin_iphone", "home")
    _run_polls(house, 30, 0.0, objs)
    rows = P.window(house).rows
    assert rows["iphone/addr/home"][0] == 30 and rows["iphone/addr/day"][0] == 30
    out = P.section(house, P.window(house), objs, None, _mine(objs))
    assert out["ways"]["iphone"]["addr"]["n"] == 2
    assert out["ways"]["iphone"]["addr"]["home"]["n"] == 1 and out["ways"]["iphone"]["addr"]["day"]["n"] == 1


def test_a_device_never_heard_in_the_window_is_its_own_figure_beside_the_shares(house):
    """Review: a device set up and counted while home and never heard is the failure
    being measured: it is reported as such (silent, and its hours), for every way,
    and kept out of the shares of those heard."""
    t = _run_polls(house, 40, 0.0, _objects(sam_age=99999.0, drop=(_KEY_A,)))
    w = P.window(house)
    assert "iphone/addr/day" not in w.rows and "iphone/key_irk_capture/home" not in w.rows
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert out["ways"]["iphone"]["addr"] == {"n": 1, "untied": 1, "day": {"silent": 1, "silent_hours": 0.1}}
    assert out["ways"]["iphone"]["key_irk_capture"] == {"n": 1, "home": {"silent": 1, "silent_hours": 0.1}}
    assert "iphone_bt_heard" not in out["app"] and out["app"]["iphone_bt_set"] == 1
    P.check(out)
    # Heard at last: its waiting polls count, unheard ones and all, and it is silent no more.
    _run_polls(house, 2, t, _objects())
    w = P.window(house)
    assert w.rows["iphone/key_irk_capture/home"][:3] == [42, 42, 2]
    assert "silent" not in P.section(house, w, _objects(), None, _mine(_objects()))["ways"]["iphone"][
        "key_irk_capture"]["home"]


def test_off_means_nothing_is_counted(monkeypatch):
    h = _house(monkeypatch, enabled=False)
    try:
        _run_polls(h, 10, 0.0, _objects())
        assert P.window(h).empty() and P._DATA not in h.data[DOMAIN]
    finally:
        pbr._resolvers.pop(id(h), None)


def test_a_stall_or_a_restart_is_not_counted_time(house):
    _poll(house, _objects(), 0.0)
    _poll(house, _objects(), 3600.0)                     # an hour between two polls: one poll's worth at most
    assert P.window(house).secs == P.MAX_DT_S


def test_classifying_a_big_crowd_stays_cheap(house):
    """Every REFRESH_S, not every poll: 10,000 objects, half of them someone's."""
    import time as _t
    objs = _objects()
    for i in range(10000):
        mac = "C%X:%02X:%02X:01:02:03" % (i % 16, (i >> 8) & 255, i & 255)
        objs[f"ble:{mac}"] = {"key": f"ble:{mac}", "kind": "ble", "address": mac, "age_s": 5.0, "room": "Hall",
                              "identified": i < 5000, "name": f"Bermuda device {i}", "address_type": "random",
                              "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"} if i % 3 == 0 else {}}
    t0 = _t.perf_counter()
    known = P.classify(house, objs, _mine(objs))
    took = _t.perf_counter() - t0
    # Someone's Apple devices sending Nearby Info are "other_apple" devices followed by a fixed address;
    # the strangers are nobody's.
    assert {(t.kind, t.way) for t in known.tracks.values()} >= {("other_apple", "addr_fixed")}
    assert all(objs[k]["identified"] for k in known.tracks if k.startswith("ble:C"))
    assert took < 1.0, took                     # about 0.15 s on the developer's PC
    _poll(house, objs, 0.0)
    counted = []
    real = P._Counter.count
    try:
        P._Counter.count = lambda self, hass, w, t, *a: (counted.append(t.key), real(self, hass, w, t, *a))
        t0 = _t.perf_counter()
        _poll(house, objs, 5.0)
        took = _t.perf_counter() - t0
    finally:
        P._Counter.count = real
    followed = house.data[DOMAIN][P._DATA].known.tracks
    assert sorted(counted) == sorted(followed), "a poll between refreshes counts the followed and nothing more"
    assert took < 0.1, took


# ── a phone followed by a rotating address ──────────────────────────────────

def test_a_rotating_address_s_life_and_the_changes_carried_and_lost(house):
    """Sam's iPhone, followed by an address with no key: how long each address was heard,
    from when it was first heard, and whether the name link carried it to the next one."""
    links = LabelLinks()
    t = _run_polls(house, 60, 0.0, _objects(), links)                     # its first address heard for 10 minutes
    # It changes address 30 s before the link lands; the link carries it.
    new = "6C:00:00:00:00:02"
    links.first_heard[new] = _FIRST + t - 30
    links.links[_MAC_SAM] = {"path": [{"a": new, "by": "evidence", "ts": _FIRST + t}]}
    for _ in range(90):                                                   # the new one heard for 15 minutes
        links._last[new] = {"ts": _FIRST + t - 3, "rssi": {}, "rec": {}}
        _poll(house, _objects(sam_age=t - 590), t, links)
        t += 10
    t = _run_polls(house, 200, t, lambda tt: _objects(sam_age=tt - 590), links)  # then nothing carries it on
    w = P.window(house)
    assert w.addr == {"iphone/day": [1, 0, 1]}
    # 5 minutes first seen before the start + 588 s; the second from 30 s before its link to 1487 s.
    assert w.spans == {"iphone/day": {"5_15m": 1, "15_30m": 1}}
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert out["addr"] == {"iphone": {"day": {"carried": 1, "bridged": 0, "lost": 1,
                                              "spans": {"5_15m": 1, "15_30m": 1}}}}
    # The way's own counts are the engine's: it follows the first address, which went quiet.
    assert out["ways"]["iphone"]["addr"]["day"]["gaps"] == 1


def test_the_same_address_heard_again_after_a_silence_is_the_same_span(house):
    """Review probe: 11 minutes unheard, then the same address again: not lost."""
    t = _run_polls(house, 30, 0.0, _objects())
    last = t - 10
    t = _run_polls(house, 66, t, lambda tt: _objects(sam_age=tt - last))
    t = _run_polls(house, 30, t, _objects())
    w = P.window(house)
    assert w.addr == {} and w.spans == {}
    # Quiet for LOST_S at last: one span, from first seen to last heard, and one lost.
    t = _run_polls(house, 200, t, lambda tt: _objects(sam_age=tt - 1250))
    assert w.addr == {"iphone/day": [0, 0, 1]} and w.spans == {"iphone/day": {"15_30m": 1}}


def test_going_out_closes_the_address_s_span_and_is_no_loss(house):
    """A phone followed by an address, tied to its app device: going out closes the
    address it was on as a span (how long it was heard while home); while Robin is out
    it is not watched, and nothing it did then counts."""
    house.labels["5B:22:33:44:55:66"] = {"label": "Robin's iPhone"}
    objs = _objects()
    objs["ble:5B:22:33:44:55:66"] = {"key": "ble:5B:22:33:44:55:66", "kind": "ble", "address": "5B:22:33:44:55:66",
                                     "age_s": 2.0, "room": "Hall", "user_label": "Robin's iPhone", "identified": True,
                                     "address_type": "random", "device": {"device_id": "dev-robin"}}
    house.home("device_tracker.robin_iphone", "home")
    t = _run_polls(house, 30, 0.0, objs)
    house.home("device_tracker.robin_iphone", "not_home")
    for _ in range(300):
        objs["ble:5B:22:33:44:55:66"]["age_s"] = t - 290
        _poll(house, objs, t)
        t += 10
    w = P.window(house)
    assert "iphone/home" not in w.addr, "no change carried, none lost"
    assert w.spans["iphone/home"] == {"lt5m": 1}, "first heard at 0 s, last at 288 s, then out"
    assert w.rows["iphone/addr/home"][0] == 30, "nothing counted while Robin was out"


def test_a_bridging_guess_is_never_the_phone_heard(house):
    """With MAC Rotation Bridging on, a named rotating address is carried onto a new one as
    an object keyed by the first address: a guess. It is counted as one, apart."""
    t = _run_polls(house, 30, 0.0, _objects())
    for _ in range(60):
        objs = _objects(sam_age=t - 290)
        objs[_MAC_SAM] = {"key": _MAC_SAM, "kind": "private_ble", "bridge_match": True, "address": "6D:00:00:00:00:03",
                          "canonical_id": _MAC_SAM, "age_s": 1.0, "room": "Den", "user_label": "Sam's iPhone",
                          "identified": True}
        _poll(house, objs, t)
        t += 10
    w = P.window(house)
    polls, aged, fresh, placed, gaps, _secs, guess = w.rows["iphone/addr/day"]
    assert (polls, fresh, guess) == (90, 36, 54), "heard on its own address 6 polls past its last report, never by the guess"
    assert w.addr == {"iphone/day": [0, 1, 0]} and w.spans == {"iphone/day": {"5_15m": 1}}
    assert P.section(house, w, objs, None, _mine(objs))["ways"]["iphone"]["addr"]["day"]["guess"] == 60
    known = P.classify(house, objs, _mine(objs))
    assert [t.key for t in known.tracks.values() if t.way == "addr"] == [_SAM], "one phone, one row"


def test_the_spans_are_counted_over_the_whole_window():
    w = P.Window()
    for _ in range(100):
        w.add_span("iphone", "home", 900)
    assert w.spans == {"iphone/home": {"15_30m": 100}}


# ── the window: a send takes it, a failed one gives it back, a restart keeps it ──

class _Store:
    data = None
    saves: list

    def __init__(self):
        self.saves = []

    async def async_load(self):
        return self.data

    async def async_save(self, data):
        self.data = json.loads(json.dumps(data))
        self.saves.append(self.data)


def _drain(tasks):
    while tasks:
        asyncio.run(tasks.pop(0))


def test_the_window_survives_a_restart_and_is_kept_only_as_ids(house, monkeypatch):
    st = _Store()
    tasks = []
    house.async_create_task = tasks.append
    house.data[DOMAIN][T._DATA_COUNTERS_STORE] = st
    _run_polls(house, 31, 0.0, _objects())
    monkeypatch.setattr(T, "_persist_counters", _real_persist)
    T._persist_counters(house, now=True)
    _drain(tasks)
    assert st.data["phones"]["rows"]["iphone/key_irk_capture/home"][0] == 31
    text = json.dumps(st.data)
    for secret in (_IRK_A, _MAC_SAM, "Alex"):
        assert secret not in text, "the file keeps short ids, never an address or a key"
    h2 = _house(monkeypatch)
    try:
        h2.async_create_task = tasks.append
        h2.data[DOMAIN][T._DATA_COUNTERS_STORE] = st
        # Production order: the first polls come before the saved counters are read back. Unheard since the
        # restart, they wait; read back, the key was heard before it, so they count.
        _run_polls(h2, 2, 0.0, _objects(drop=(_KEY_A,)))
        assert P.window(h2).pending
        asyncio.run(T.async_restore_counters(h2))
        assert P.window(h2).rows["iphone/key_irk_capture/home"][0] == 33
        assert not any("iphone/key_irk_capture/home" in p for p in P.window(h2).pending.values())
        _drain(tasks)
    finally:
        pbr._resolvers.pop(id(h2), None)


def test_the_send_takes_the_window_a_failed_one_gives_it_back_and_two_at_once_lose_nothing(house, monkeypatch):
    """The production path: build_payload(consume=False), then _take_windows, the POST."""
    import sys
    import types
    from tests.test_telemetry import _hass as _report_hass
    monkeypatch.setattr(T, "_persist_counters", _real_persist)
    st = _Store()
    tasks = []
    h = _report_hass()
    h.async_create_task = tasks.append
    h.data[DOMAIN].update({k: v for k, v in house.data[DOMAIN].items() if k != DATA_SETTINGS})
    h.data[DOMAIN][DATA_SETTINGS].data.update({k: house.data[DOMAIN][DATA_SETTINGS].data[k]
                                               for k in ("irk_devices", "followed_addrs")})
    h.data[DOMAIN][T._DATA_COUNTERS_STORE] = st
    h.config_entries.async_entries = house.config_entries.async_entries
    h.states = house.states
    objs = _objects()
    h.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(_coverage_floor=None, data=objs,
                                                             is_identified_object=_mine(objs))
    pbr._resolvers[id(h)] = pbr._resolvers[id(house)]
    sent = []

    class _Resp:
        def __init__(self, status): self.status = status
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self, content_type=None): return {"ok": True}

    class _Session:
        def __init__(self, status): self._s = status

        def post(self, url, data=None, **k):
            sent.append(json.loads(data))
            return _Resp(self._s)
    fake = types.ModuleType("homeassistant.helpers.aiohttp_client")
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake)

    async def _no(*a, **k):
        return None
    monkeypatch.setattr(T, "ensure_snapshot", _no)
    monkeypatch.setattr(T, "ensure_hw", _no)
    monkeypatch.setattr(T, "ensure_plan_ai", _no)
    try:
        _run_polls(h, 31, 0.0, objs)
        fake.async_get_clientsession = lambda hass: _Session(500)
        assert asyncio.run(T.send_now(h, force=True))["sent"] is False
        phones = sent[-1]["health"]["phones"]
        assert phones["ways"]["iphone"]["key_irk_capture"]["home"]["fresh"] == 100
        assert P.window(h).rows["iphone/key_irk_capture/home"][0] == 31, "a failed send gives it back"
        fake.async_get_clientsession = lambda hass: _Session(200)
        assert asyncio.run(T.send_now(h, force=True))["sent"] is True
        assert P.window(h).empty(), "an accepted send took it"
        _drain(tasks)
        assert "phones" not in st.data, "and the counters file is saved without it"
        # Two sends at once: each holds its own window, and only a failed one's comes back.
        _run_polls(h, 10, 400.0, objs)
        first = T._take_windows(h)
        _run_polls(h, 5, 600.0, objs)
        second = T._take_windows(h)
        assert first[4].rows["iphone/key_irk_capture/home"][0] == 10
        assert second[4].rows["iphone/key_irk_capture/home"][0] == 5
        T._give_back_windows(h, second)
        T._give_back_windows(h, first)
        assert P.window(h).rows["iphone/key_irk_capture/home"][0] == 15
        _drain(tasks)
    finally:
        pbr._resolvers.pop(id(h), None)


def test_opting_in_again_clears_the_phones_from_the_counters_file_too(house, monkeypatch):
    """Review probe: the old window was written after the opt-in reset."""
    monkeypatch.setattr(T, "_persist_counters", _real_persist)
    st = _Store()
    tasks = []
    house.async_create_task = tasks.append
    house.data[DOMAIN][T._DATA_COUNTERS_STORE] = st
    _run_polls(house, 31, 0.0, _objects())
    T._persist_counters(house, now=True)
    _drain(tasks)
    assert "phones" in st.data
    T.reset_windows(house)
    _drain(tasks)
    assert "phones" not in st.saves[-1] and P.window(house).empty()


def test_a_bad_count_drops_the_phones_alone_never_the_report(house):
    from custom_components.padspan_ha import quiet_errors as Q
    from tests.test_telemetry import _hass as _report_hass
    h = _report_hass()
    before = Q.COUNTS["phone_report:refused"]
    P.window(h).rows["iphone/addr/day"] = [10, 5, 9, 3, 0, 100.0, 0]           # fresh above the polls aged: can't be
    p = T.build_payload(h)
    assert "phones" not in p["health"] and P.window(h).empty()
    assert Q.COUNTS["phone_report:refused"] == before + 1
    T.assert_shareable(p)
    # A saved window with impossible counts is not read back at all.
    bad = P.Window()
    bad.rows["iphone/addr/day"] = [10, 5, 3, 11, 0, 100.0, 0]                  # placed above the polls
    assert P.Window.from_state(bad.to_state()).empty()
    good = P.Window()
    good.rows["iphone/addr/day"] = [10, 5, 3, 4, 1, 100.0, 2]
    assert P.Window.from_state(good.to_state()).rows == good.rows


def test_a_saved_window_brings_back_only_words_on_the_lists():
    w = P.Window.from_state({"secs": 100.0, "rows": {
        "iphone/key_padspan/home": [10, 10, 5, 5, 1, 100.0, 0],
        "iphone/Alex's way/home": [1, 1, 1, 1, 0, 1.0, 0],
        "toaster/addr/day": [1, 1, 1, 1, 0, 1.0, 0],
        "iphone/gps/day": [1, 1, 1, 1, 0, 1.0, 0]},
        "pending": {"0123456789ab": {"iphone/addr/day": [3, 3, 0, 0, 0, 30.0, 0]}, "AA:BB:CC:DD:EE:FF": {}},
        "heard": {"iphone/key_padspan/home": ["abcdefabcdef", "Alex"]},
        "addr": {"iphone/home": [1, 0, 2], "toaster/home": [1, 1, 1], "iphone/home2": [0, 0, 1]},
        "spans": {"iphone/home": {"15_30m": 2, "20 minutes": 1}}})
    assert w.rows == {"iphone/key_padspan/home": [10.0, 10.0, 5.0, 5.0, 1.0, 100.0, 0.0]}
    assert w.pending == {"0123456789ab": {"iphone/addr/day": [3.0, 3.0, 0.0, 0.0, 0.0, 30.0, 0.0]}}
    assert w.heard == {"iphone/key_padspan/home": {"abcdefabcdef"}}
    assert w.addr == {"iphone/home": [1, 0, 2]} and w.spans == {"iphone/home": {"15_30m": 2}}
    assert P.Window.from_state("junk").empty() and P.Window.from_state(None).empty()


# ── the report ──────────────────────────────────────────────────────────────

def test_the_report_carries_kinds_ways_and_counts_and_nothing_from_the_house(house):
    _run_polls(house, 40, 0.0, _objects())
    ads = [
        {"address": "4A:00:00:00:00:01", "age_s": 5, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"},
         "_xref": {"kind": "private_ble", "identified": False, "label": "Alex's iPhone"}},
        {"address": "4A:00:00:00:00:02", "age_s": 20, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x77"},
         "_xref": None},
        {"address": "4A:00:00:00:00:02", "age_s": 21, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x77"}},
        {"address": "4A:00:00:00:00:03", "age_s": 200, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"}},
        {"address": "4A:00:00:00:00:04", "age_s": 1, "manufacturer_data": {"76": "0x07 0x05 0x01 0x18 0x44 0x55 0x66"}},
        {"address": "4A:00:00:00:00:05", "age_s": 1, "manufacturer_data": {"76": "0x02 0x15 0x01 0x18 0x44 0x55 0x66"}},
        {"address": "4A:00:00:00:00:06", "age_s": 1, "manufacturer_data": {}},
    ]
    out = P.section(house, P.window(house), _objects(), ads, _mine(_objects()))
    assert out["air"] == {"apple": 2, "own": 1}
    assert set(out) == {"hours", "app", "air", "ways"}
    assert set(out["ways"]) == {"iphone", "android", "apple_watch", "ipad"}
    assert set(out["ways"]["iphone"]) == {"key_irk_capture", "addr", "gps"}
    P.check(out)
    T.assert_shareable({"health": {"phones": out}})
    text = json.dumps(out)
    for secret in _SECRETS:
        assert secret not in text, secret
    assert len(text) < 800, len(text)


def test_the_whole_report_passes_the_receiver_s_own_checks(house):
    """server/telemetry.php's own lists, read from the file: the top-level keys it
    allows and every identifier shape it refuses, run over a report built the way a
    send builds it (consume=False). PHP itself is not run here."""
    from tests.test_telemetry import _hass as _report_hass
    php_path = _ROOT / "server" / "telemetry.php"
    if not php_path.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    php = php_path.read_text(encoding="utf-8")
    allowed = set(re.findall(r"'([a-z_]+)'", php[php.index("$allowed = array("):].split(");")[0]))
    shapes_src = php[php.index("$shapes = array("):].split(");\n")[0]
    patterns = [m.group(1).replace("\\'", "'") for m in re.finditer(r"'((?:[^'\\]|\\.)*)'", shapes_src)]
    assert len(patterns) == 6
    h = _report_hass()
    objs = _objects()
    h.data[DOMAIN].update({k: v for k, v in house.data[DOMAIN].items() if k != DATA_SETTINGS})
    h.data[DOMAIN][DATA_SETTINGS].data.update({k: house.data[DOMAIN][DATA_SETTINGS].data[k]
                                               for k in ("irk_devices", "followed_addrs")})
    h.config_entries.async_entries = house.config_entries.async_entries
    h.states = house.states
    h.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(_coverage_floor=None, data=objs,
                                                             is_identified_object=_mine(objs))
    pbr._resolvers[id(h)] = pbr._resolvers[id(house)]
    try:
        _run_polls(h, 31, 0.0, objs)
        p = T.build_payload(h)
        assert p["health"]["phones"]["ways"]["iphone"]["key_irk_capture"]["home"]["fresh"] == 100
        assert set(p) <= allowed, set(p) - allowed
        flat = json.dumps({k: v for k, v in p.items() if k != "install_id"}, separators=(",", ":"))
        for pat in patterns:
            body, flags = pat[1:pat.rindex("/")], pat[pat.rindex("/") + 1:]
            assert not re.search(body, flat, re.I if "i" in flags else 0), f"telemetry.php would refuse: {pat}"
        T.assert_shareable(p)
        text = json.dumps(p)
        for secret in _SECRETS:
            assert secret not in text, secret
        assert not P.window(h).empty(), "building a report (the Preview) keeps the window"
    finally:
        pbr._resolvers.pop(id(h), None)


def test_a_house_with_no_phones_says_so_with_an_empty_section(monkeypatch):
    from homeassistant.helpers import device_registry as dr_mod, entity_registry as er_mod
    monkeypatch.setattr(dr_mod, "async_get", lambda hass: SimpleNamespace(devices={}), raising=False)
    monkeypatch.setattr(er_mod, "async_get", lambda hass: SimpleNamespace(entities={}, async_get=lambda e: None),
                        raising=False)
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": True})}}
    h.config_entries.async_entries = lambda domain: []
    h.states = SimpleNamespace(get=lambda eid, default=None: default, async_all=lambda domain=None: [])
    out = P.section(h, P.Window(), {}, [])
    assert out == {}
    P.check(out)


@pytest.mark.parametrize("bad", [
    {"ways": {"iphone": {"key_Alex": {"n": 1}}}},
    {"ways": {"toaster": {"addr": {"n": 1}}}},
    {"ways": {"iphone": {"addr": {"n": 1, "name": 3}}}},
    {"ways": {"iphone": {"addr": {"home": {"fresh": 101}}}}},
    {"ways": {"iphone": {"addr": {"day": {"n": -1}}}}},
    {"ways": {"iphone": {"addr": {"day": {"gaps": 1.5}}}}},
    {"ways": {"iphone": {"addr": {"home": {"hours": "1"}}}}},
    {"ways": {"iphone": {"addr": {"away": {"n": 1}}}}},
    {"ways": {"iphone": {"addr": {"n": True}}}},
    {"app": {"iphone": 1, "Alex": 1}},
    {"air": {"apple": 1, "neighbours": 1}},
    {"addr": {"iphone": {"home": {"spans": {"20 minutes": 1}}}}},
    {"addr": {"iphone": {"away": {"lost": 1}}}},
    {"addr": {"iphone": {"home": {"lost": "1"}}}},
    {"hours": -1},
    {"rooms": {"Kitchen": 1}},
    [],
])
def test_the_check_refuses_anything_off_the_lists(bad):
    with pytest.raises(ValueError):
        P.check(bad)
    with pytest.raises(ValueError):
        T.assert_shareable({"health": {"phones": bad}})


def test_the_span_buckets_and_the_shares():
    assert [P.span_bucket(m) for m in (0, 4.9, 5, 14.9, 15, 29, 30, 59, 60, 239, 240, 10000)] == [
        "lt5m", "lt5m", "5_15m", "5_15m", "15_30m", "15_30m", "30_60m", "30_60m", "1_4h", "1_4h", "4h_up", "4h_up"]
    assert [P._pct5(p, 100) for p in (0, 2, 3, 49, 51, 97, 98, 100)] == [0, 0, 5, 50, 50, 95, 100, 100]
    assert P._pct5(1, 0) == 0


def test_the_ways_are_every_identity_source_and_no_way_looks_like_an_identifier():
    assert set(P.KEY_WAYS) == {f"key_{s}" for s in pbr.PrivateBLEResolver.IDENTITY_SOURCES}
    sample = json.dumps({"phones": {
        "hours": 23.4, "app": {k: 1 for k in P.KINDS},
        "ways": {k: {w: {"n": 1, "home": dict.fromkeys(P.GATE_STATS, 1), "day": dict.fromkeys(P.GATE_STATS, 1)}
                     for w in P.WAYS if not (w == "addr_fixed" and k in ("iphone", "ipad", "apple_watch"))}
                 for k in P.KINDS},
        "addr": {k: {g: {"spans": dict.fromkeys(P.SPAN_BUCKETS, 1), "carried": 1, "bridged": 1, "lost": 1}
                     for g in P.GATES} for k in P.KINDS}}})
    T.assert_shareable({"health": json.loads(sample)})


# ── the developer's side ────────────────────────────────────────────────────

def _summary():
    import importlib.util
    script = _ROOT / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    return S


def test_the_summary_weighs_by_device_hours_keeps_home_and_day_apart_and_drops_no_short_row(tmp_path):
    S = _summary()

    def rep(iid, day, phones):
        return {"recv_day": day, "report": {
            "schema": 1, "install_id": iid, "day": day, "version": "0.38.361", "edition": "padspan", "tier": "free",
            "ha_version": "2026.12.2", "env": {}, "features": {}, "usage": {}, "errors": {},
            "health": {"phones": phones}}}
    a, b, c = ("8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f6" + x for x in "012")
    key = "key_irk_capture"
    lines = [
        rep(a, "2026-12-17", {"app": {"iphone": 1, "iphone_bt_set": 1, "iphone_bt_heard": 1},
                              "ways": {"iphone": {key: {"n": 1, "home": {"n": 1, "hours": 18.0, "fresh": 90, "room": 80,
                                                                         "gaps": 2}}}}}),
        rep(a, "2026-12-18", {"app": {"iphone": 1, "iphone_bt_set": 1, "iphone_bt_heard": 1},
                              "ways": {"iphone": {key: {"n": 1, "home": {"n": 1, "hours": 6.0, "fresh": 50, "room": 40,
                                                                         "gaps": 1}}}}}),
        rep(b, "2026-12-18", {"app": {"iphone": 1, "android": 1, "android_bt_set": 1}, "air": {"apple": 6, "own": 1},
                              "misnamed": 1,
                              "ways": {"iphone": {"addr": {"n": 2, "untied": 2,
                                                           "day": {"n": 1, "hours": 0.3, "fresh": 20, "room": 15,
                                                                   "gaps": 0, "guess": 40, "silent": 1,
                                                                   "silent_hours": 2.5}},
                                                  "gps": {"n": 1}},
                                       "android": {"app": {"n": 1, "home": {"n": 1, "hours": 12.0, "fresh": 95,
                                                                            "room": 95, "gaps": 0},
                                                           "day": {"n": 1, "hours": 12.0, "fresh": 55, "room": 50,
                                                                   "gaps": 6}}}},
                              "addr": {"iphone": {"day": {"spans": {"15_30m": 3, "5_15m": 1}, "carried": 1,
                                                          "bridged": 1, "lost": 2}}}}),
        rep(c, "2026-12-18", []),                     # counted, nothing here (an empty one, as stored)
    ]
    d = tmp_path / "spool"
    d.mkdir()
    (d / "2026-12-18.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    rows, reports = S.load(d, 10000)
    latest = {}
    for (iid, _day), r in sorted(rows.items(), key=lambda kv: kv[0][1]):
        latest[iid] = r
    out = "\n".join(S.phones_section(latest, reports))
    assert "(3 installs report it)" in out
    assert "iphone 2 (1 with a Bluetooth way tied to it, 1 of them heard in the window; 2 installs)" in out
    assert "android 1 (1 with a Bluetooth way tied to it, 0 of them heard in the window; 1 installs)" in out
    assert "6 in 1 installs, 1 of them the house's own" in out
    assert "named for an iPhone, iPad or Watch (never one of those): 1" in out
    assert "addr: fresh is what the owner sees" in out
    assert "-- devices, each install last report --" in out and "-- device-hours, every report --" in out
    rows_out = {tuple(x.split()[:3]): x.split()[3:] for x in out.splitlines() if x.startswith("  ") and len(x.split()) > 7}
    # Devices from the last report: installs, set up, untied, heard, silent. Device-hours over every report:
    # weighted (90*18 + 50*6) / 24 = 80, (80*18 + 40*6) / 24 = 70; 3 gaps in one device-day.
    assert rows_out[("iphone", key, "home")] == ["1", "1", "0", "1", "0", "24.0", "80%", "70%", "3.0", "-", "0.0"]
    # A row under half an hour is shown, never dropped; beside its shares, the device never heard and its hours.
    assert rows_out[("iphone", "addr", "day")] == ["1", "2", "2", "1", "1", "0.3", "20%", "15%", "0.0", "40%", "2.5"]
    # Home and all day apart, for the same phones.
    assert rows_out[("android", "app", "home")][6:8] == ["95%", "95%"]
    assert rows_out[("android", "app", "day")] == ["1", "0", "12.0", "55%", "50%", "12.0", "-", "0.0"]
    assert "iphone day: 5_15m 1, 15_30m 3; carried by a name link 1, by MAC Rotation Bridging 1, lost 2" in out
    assert S.phones_section({}, []) == ["iPhones: ways followed and how well (0 installs report it)",
                                        "  none yet (0.38.361 and later)"]


# ── the second review ───────────────────────────────────────────────────────

def _label(house, objs, mac, label, address_type="random"):
    house.labels[mac] = {"label": label}
    objs[f"ble:{mac}"] = {"key": f"ble:{mac}", "kind": "ble", "address": mac, "age_s": 2.0, "room": "Den",
                          "user_label": label, "identified": True, **({"address_type": address_type}
                                                                       if address_type else {})}


def test_an_owner_s_name_ties_nothing_and_a_mac_never_blocks_a_gps_row(house):
    """Review: an app device named just "Alex" tied "Alex's keys", "Alex's MacBook Pro" and
    "Alex's Watch" as iPhones; an untied MacBook suppressed Robin's iPhone's GPS row."""
    house.devices["dev-alex"].name = "Alex"
    r = pbr._resolvers[id(house)]
    r._devices, r._source_info = r._devices[1:], r._source_info[1:]          # no key for Alex's iPhone
    objs = _objects()
    _label(house, objs, "0C:22:33:44:55:66", "Alex's MacBook Pro", None)    # public-shaped: fixed
    _label(house, objs, "5C:33:44:55:66:77", "Alex's Watch")                # rotating
    _label(house, objs, "5D:44:55:66:77:88", "Alex's iPhone 15")            # rotating
    _label(house, objs, "0E:22:33:44:55:66", "Robin's MacBook Pro", None)
    known = P.classify(house, objs, _mine(objs))
    assert f"ble:{_MAC_KEYS}" not in known.tracks, "keys are no phone"
    mac = known.tracks["ble:0C:22:33:44:55:66"]
    assert (mac.kind, mac.way, mac.app) == ("other_apple", "addr_fixed", None)
    assert "ble:5C:33:44:55:66:77" not in known.tracks, "a watch by its name, with no key: no kind word for a phone"
    phone = known.tracks["ble:5D:44:55:66:77:88"]
    assert (phone.kind, phone.way, phone.app) == ("iphone", "addr", None), "never tied by a name"
    _app, others = P._app_rows(known, known.tracks, set())
    assert others["iphone/gps"] == 2, "Alex's and Robin's iPhones: a Mac named for Robin blocks nothing"


def test_a_fixed_address_named_for_an_iphone_is_misnamed_never_a_row(house):
    """iPhones, iPads and Watches only ever send rotating addresses: a fixed or public one
    named for one is some other device. Counted apart; the check refuses such a row."""
    objs = _objects()
    _label(house, objs, "0D:55:66:77:88:99", "Pat's iPhone", None)
    known = P.classify(house, objs, _mine(objs))
    assert "ble:0D:55:66:77:88:99" not in known.tracks and known.misnamed == 1
    out = P.section(house, P.window(house), objs, None, _mine(objs))
    assert out["misnamed"] == 1
    P.check(out)
    with pytest.raises(ValueError):
        P.check({"ways": {"iphone": {"addr_fixed": {"n": 1}}}})


def test_a_device_someone_s_only_by_a_link_is_still_counted_when_it_goes_quiet(house):
    """Review: an Android Companion beacon someone's only by a Home Assistant link stops being
    claimed a minute after it is last heard. Its silent hour counts, as a key's does."""
    house.labels.pop(_IB_J.upper())
    house.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = []

    def objs_at(heard: bool):
        o = _objects(drop=() if heard else (_IB_J,))
        if heard:
            o[_IB_J] = {"key": _IB_J, "kind": "ibeacon", "age_s": 1.0, "room": "Hall", "identified": True}
        return o
    t = _run_polls(house, 30, 0.0, objs_at(True))
    _run_polls(house, 360, t, objs_at(False))                                 # an hour unheard, no longer claimed
    polls, aged, fresh, placed, gaps, _secs, _guess = P.window(house).rows["android/app/home"]
    assert (polls, fresh, placed, gaps) == (390, 30, 30, 1)
    out = P.section(house, P.window(house), objs_at(False), None, _mine(objs_at(False)))
    assert out["ways"]["android"]["app"]["n"] == 1 and out["ways"]["android"]["app"]["home"]["fresh"] == 10


def test_a_device_keeps_its_kind_while_its_object_is_missing(house):
    """Review: a key whose kind only its broadcast said (an iPhone, by Microsoft's) turned
    unknown at a refresh while it was unheard."""
    key = "irk:" + "cd" * 16
    r = pbr._resolvers[id(house)]
    r._devices.append({"canonical_id": key, "name": "Pat", "irk_bytes": bytes.fromhex("cd" * 16)})
    r._source_info.append({"source": "private_ble_device"})
    objs = _objects()
    objs[key] = {"key": key, "kind": "private_ble", "age_s": 3.0, "room": "Hall", "what_it_is": "iPhone"}
    _poll(house, objs, 0.0)
    assert house.data[DOMAIN][P._DATA].known.tracks[key].kind == "iphone"
    _poll(house, _objects(), 300.0)                                           # a refresh, the object missing
    assert house.data[DOMAIN][P._DATA].known.tracks[key].kind == "iphone"
    assert P.window(house).rows["iphone/key_private_ble_device/day"][0] == 2


def test_another_integration_s_tracker_missing_for_a_poll_is_not_a_stale_reading(house):
    """Review: an entity way got fresh 0 when its object was not in a poll's list; it has no age."""
    house.ents["sensor.pats_pixel_area"] = _ent("sensor.pats_pixel_area", "dev-bermuda-4", "bermuda")
    entity = {"key": "entity:sensor.pats_pixel_area", "kind": "entity", "entity_id": "sensor.pats_pixel_area",
              "name": "Pat's Pixel Area", "room": "Kitchen", "identified": True}
    t = _run_polls(house, 5, 0.0, lambda _t: {**_objects(), entity["key"]: entity})
    _run_polls(house, 5, t, _objects())
    c = P.window(house).rows["android/entity/day"]
    assert (c[0], c[1], c[3]) == (10, 0, 5), "ten polls, none with an age, placed five times"
    out = P.section(house, P.window(house), _objects(), None, _mine(_objects()))
    assert "fresh" not in out["ways"]["android"]["entity"]["day"]


def test_the_row_limit_keeps_the_iphones_and_drops_other_apple_and_unknown_first(house):
    _run_polls(house, 3, 0.0, _objects())
    w = P.window(house)
    extra = [("other_apple", way) for way in P.BT_WAYS[:10]] + [("unknown", way) for way in P.BT_WAYS[:3]]
    for kind, way in extra:
        w.rows[f"{kind}/{way}/day"] = [100, 100, 90, 90, 0, 360000.0, 0]          # far more hours than any phone
        w.heard[f"{kind}/{way}/day"] = {"0123456789ab"}
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert set(out["ways"]["iphone"]) == {"key_irk_capture", "addr", "gps"}
    assert "unknown" not in out["ways"] and len(out["ways"]["other_apple"]) == 6 and out["more"] == 7
    P.check(out)


def test_a_failing_classification_waits_for_the_next_refresh(house, monkeypatch):
    from custom_components.padspan_ha import quiet_errors as Q
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("registry not ready")
    monkeypatch.setattr(P, "classify", boom)
    before = Q.COUNTS["phone_report:classify"]
    _run_polls(house, 20, 0.0, _objects())                                    # 200 s: one try, no more
    assert len(calls) == 1 and Q.COUNTS["phone_report:classify"] == before + 1
    _run_polls(house, 1, 300.0, _objects())
    assert len(calls) == 2
    assert P.window(house).empty()


def test_an_address_left_is_never_followed_again_and_the_list_is_bounded(house):
    """Review: an A -> B -> A flip stretched B's span over A's later readings."""
    links = LabelLinks()
    t = _run_polls(house, 30, 0.0, _objects(), links)                         # A heard to 288 s
    new = "6C:00:00:00:00:02"
    links.first_heard[new] = _FIRST + t
    links.links[_MAC_SAM] = {"path": [{"a": new, "by": "evidence", "ts": _FIRST + t}]}
    for i in range(10):                                                       # B heard 100 s
        links._last[new] = {"ts": _FIRST + t - 2, "rssi": {}, "rec": {}}
        _poll(house, _objects(sam_age=t - 290), t, links)
        t += 10
    b_last = _FIRST + t - 12
    for _ in range(30):                                                       # A heard again, fresher than B
        _poll(house, _objects(sam_age=1.0), t, links)
        t += 10
    dev = house.data[DOMAIN][P._DATA].devs[_SAM]
    assert dev.addr == new and dev.addr_last == b_last, "still on B, B's span not stretched by A"
    assert dev.left == [_MAC_SAM]
    for i in range(40):
        dev.left = (dev.left + [f"6E:00:00:00:00:{i:02X}"])[-P._LEFT_KEPT:]
    assert len(dev.left) == P._LEFT_KEPT


def test_merging_windows_settles_every_waiting_poll(house):
    """Review: a device heard in one window and waiting in the other kept its waiting polls
    stranded: at every restart and every failed send."""
    row, dev = "iphone/addr/day", "0123456789ab"
    for first_heard in (True, False):
        a, b = P.Window(), P.Window()
        waiting, heard = (b, a) if first_heard else (a, b)
        waiting.cell(row, dev, False)[0] += 3
        heard.cell(row, dev, True)[0] += 1
        a.merge(b)
        assert a.rows[row][0] == 4 and not a.pending, first_heard


# ── the third review ────────────────────────────────────────────────────────

_NEARBY = {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"}


def test_an_app_phone_followed_in_the_window_is_counted_once_heard_at_send_or_not(house):
    """Review probe: a Companion beacon heard all window and unheard at send time was counted
    under app and again as gps. The app's rows come from every track of the window."""
    house.labels.pop(_IB_J.upper())
    house.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = []

    def objs_at(heard):
        o = _objects(drop=() if heard else (_IB_J,))
        if heard:
            o[_IB_J] = {"key": _IB_J, "kind": "ibeacon", "age_s": 1.0, "room": "Hall", "identified": True}
        return o
    t = _run_polls(house, 300, 0.0, objs_at(True))
    _run_polls(house, 2, t, objs_at(False))
    for at_send in (objs_at(False), objs_at(True)):
        out = P.section(house, P.window(house), at_send, None, _mine(at_send))
        assert set(out["ways"]["android"]) == {"app"}, "never also as gps"
        assert (out["app"]["android_bt_set"], out["app"]["android_bt_heard"]) == (1, 1)


def test_an_apple_device_from_espresense_through_mqtt_is_a_key_way(house):
    """Review probe: ESPresense Companion's mqtt trackers and mqtt_room sensors, alike."""
    house.ents["device_tracker.pats_iphone"] = _ent("device_tracker.pats_iphone", "dev-espc", "mqtt")
    house.ents["sensor.pats_iphone_room"] = _ent("sensor.pats_iphone_room", "dev-espr", "mqtt_room")
    objs = _objects()
    for eid in ("device_tracker.pats_iphone", "sensor.pats_iphone_room"):
        objs[f"entity:{eid}"] = {"key": f"entity:{eid}", "kind": "entity", "entity_id": eid, "name": "Pat's iPhone",
                                 "room": "Kitchen", "identified": True}
    known = P.classify(house, objs, _mine(objs))
    assert {(t.kind, t.way) for k, t in known.tracks.items() if k.startswith("entity:")} == {("iphone", "key_espresense")}


def _pat_key(house):
    key = "irk:" + "cd" * 16
    r = pbr._resolvers[id(house)]
    r._devices.append({"canonical_id": key, "name": "Pat", "irk_bytes": bytes.fromhex("cd" * 16)})
    r._source_info.append({"source": "private_ble_device"})
    return key


def test_a_key_s_kind_comes_from_the_history_and_stays_across_a_window_start(house):
    """Review probes: a key known as an Apple device only by its broadcast was counted as one
    and reported as unknown when unheard at send; a new window started while it was unheard
    put its polls under unknown and then dropped them."""
    key = _pat_key(house)

    def objs(heard):
        o = _objects()
        if heard:
            o[key] = {"key": key, "kind": "private_ble", "age_s": 3.0, "room": "Hall", "manufacturer_data": _NEARBY}
        return o
    t = _run_polls(house, 60, 0.0, objs(True))
    out = P.section(house, P.window(house), objs(False), None, _mine(objs(False)))
    assert "unknown" not in out["ways"] and out["ways"]["other_apple"]["key_private_ble_device"]["n"] == 1
    P.take_window(house)                                                      # a send
    t = _run_polls(house, 360, t, objs(False))                                # an hour unheard in the new window
    t = _run_polls(house, 60, t, objs(True))                                  # heard again, 10 minutes
    w = P.window(house)
    assert w.rows["other_apple/key_private_ble_device/day"][:3] == [420, 420, 60], "all its polls, one row"
    assert not w.pending
    out = P.section(house, w, objs(True), None, _mine(objs(True)))
    assert "unknown" not in out["ways"]
    # With nothing remembered (a fresh window), what the object history kept says what it is.
    house.data[DOMAIN]["object_history"] = {key: {"key": key, "kind": "private_ble", "manufacturer_data": _NEARBY}}
    fresh = P.Window()
    assert P.classify(house, objs(False), _mine(objs(False)), fresh.kinds).tracks[key].kind == "other_apple"


def test_a_device_s_kind_is_kept_across_a_restart(house, monkeypatch):
    key = _pat_key(house)
    objs = _objects()
    objs[key] = {"key": key, "kind": "private_ble", "age_s": 3.0, "room": "Hall", "manufacturer_data": _NEARBY}
    _run_polls(house, 3, 0.0, objs)
    state = P.saved(house)
    assert P._dev_id(key) in state["kinds"]
    h2 = _house(monkeypatch)
    try:
        r = pbr._resolvers[id(h2)]
        r._devices.append({"canonical_id": key, "name": "Pat", "irk_bytes": bytes.fromhex("cd" * 16)})
        r._source_info.append({"source": "private_ble_device"})
        P.restore(h2, state)
        _run_polls(h2, 3, 0.0, _objects())                                    # unheard since the restart
        assert h2.data[DOMAIN][P._DATA].known.tracks[key].kind == "other_apple"
    finally:
        pbr._resolvers.pop(id(h2), None)


def test_a_device_whose_gate_changed_keeps_every_unheard_poll(house):
    """Review: section() dropped the waiting polls of a device heard in another row."""
    w = P.Window()
    w.cell("iphone/addr/day", "0123456789ab", False)[0] += 4                  # waiting, counted all day
    w.cell("iphone/addr/home", "0123456789ab", True)[0] += 1                  # then heard, now gated by home
    assert w.rows["iphone/addr/day"][0] == 4 and w.rows["iphone/addr/home"][0] == 1 and not w.pending
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert out["ways"]["iphone"]["addr"]["day"]["n"] == 1 and "silent" not in out["ways"]["iphone"]["addr"]["day"]


def test_the_address_way_counts_what_the_owner_sees(house):
    """Review: a phone a name link carried to a new address is shown on the map under its
    name; those polls are heard. Once nothing carries it, unheard. Carried and the shares agree."""
    links = LabelLinks()
    t = _run_polls(house, 30, 0.0, _objects(), links)                         # its own address heard, 5 minutes
    new = "6C:00:00:00:00:02"
    links.first_heard[new] = _FIRST + t
    links.links[_MAC_SAM] = {"path": [{"a": new, "by": "evidence", "ts": _FIRST + t}]}
    for _ in range(60):                                                       # carried: the new one heard 10 min
        links._last[new] = {"ts": _FIRST + t - 3, "rssi": {}, "rec": {}}
        _poll(house, _objects(sam_age=t - 290), t, links)
        t += 10
    t = _run_polls(house, 30, t, lambda tt: _objects(sam_age=tt - 290), links)  # then nothing: unheard
    w = P.window(house)
    polls, aged, fresh, placed, gaps, _s, _g = w.rows["iphone/addr/day"]
    # Its own address 30 polls, carried 60, then the new one's last report stays fresh for 5 more polls.
    assert (polls, fresh) == (120, 95)
    assert placed < fresh, "the engine places only the first address"
    assert w.addr["iphone/day"][0] == 1, "one change carried"


def test_one_failing_track_stops_no_other(house, monkeypatch):
    from custom_components.padspan_ha import quiet_errors as Q
    real = P._Counter.count

    def count(self, hass, w, t, *a):
        if t.key == _SAM:
            raise RuntimeError("one bad object")
        return real(self, hass, w, t, *a)
    monkeypatch.setattr(P._Counter, "count", count)
    before = Q.COUNTS["phone_report:count"]
    _run_polls(house, 5, 0.0, _objects())
    rows = P.window(house).rows
    assert rows["iphone/key_irk_capture/home"][0] == 5 and rows["android/app/home"][0] == 5
    assert "iphone/addr/day" not in rows and Q.COUNTS["phone_report:count"] == before + 5
