"""The opt-in report's health.phones (phone_report.py): does anything but a key
follow an iPhone, and how well does each way work?

The owner asked for real field data on it. A house sends, as words and counts:
each phone, watch or tablet by kind and by the way PadSpan follows it, and for
each Bluetooth way the share of polls with a fresh reading and with a room and
the gaps over 10 minutes, counted only while the person was home where Home
Assistant can tell. Never a name, an address, a key or a person.

The house below is made up: an iPhone with a key from irk-capture tied to its
Companion app, an iPhone followed by a rotating address someone named, an
Android phone followed by the Companion app's beacon, an iPhone with only the
app's GPS, an iPad whose person carries a watch PadSpan follows by its key, and
a key ring that is no phone.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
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
_SECRETS = [_IRK_A, _IRK_C, _MAC_SAM, _MAC_KEYS, _UUID_J, _UUID_J.replace("-", ""), "Alex", "Sam", "Jordan",
            "Robin", "Casey", "iPhone16,2", "Pixel 8", "Kitchen", "Den", "device_tracker", "person.", "dev-"]
_TRACKERS = ("device_tracker.alex_iphone", "device_tracker.jordan_pixel", "device_tracker.robin_iphone",
             "device_tracker.casey_ipad", "device_tracker.casey_s_apple_watch")


def _ent(eid, device_id, platform="mobile_app"):
    return SimpleNamespace(entity_id=eid, device_id=device_id, platform=platform, disabled_by=None)


def _house(monkeypatch, *, enabled=True):
    """A made-up house, registries and all. h.home(tracker, state) moves someone."""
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
        "dev-light": SimpleNamespace(id="dev-light", config_entry_id="e-hue", model="LCA001", manufacturer="Signify",
                                     name="Kitchen light", name_by_user=None),
    }
    ents = {e.entity_id: e for e in (
        _ent("device_tracker.alex_iphone", "dev-alex"), _ent("device_tracker.jordan_pixel", "dev-jordan"),
        _ent("sensor.jordan_pixel_ble_transmitter", "dev-jordan"), _ent("device_tracker.robin_iphone", "dev-robin"),
        _ent("device_tracker.casey_ipad", "dev-casey"),
        _ent("device_tracker.alex_padspan", None, DOMAIN),
        _ent("device_tracker.casey_s_apple_watch", None, "private_ble_device"),
    )}
    monkeypatch.setattr(dr_mod, "async_get", lambda hass: SimpleNamespace(devices=devices), raising=False)
    monkeypatch.setattr(er_mod, "async_get", lambda hass: SimpleNamespace(entities=ents, async_get=ents.get),
                        raising=False)
    states = {t: SimpleNamespace(entity_id=t, state="home", attributes={}) for t in _TRACKERS}
    states["device_tracker.robin_iphone"].state = "not_home"
    states["device_tracker.alex_padspan"] = SimpleNamespace(entity_id="device_tracker.alex_padspan", state="Kitchen",
                                                            attributes={})
    states["sensor.jordan_pixel_ble_transmitter"] = SimpleNamespace(
        entity_id="sensor.jordan_pixel_ble_transmitter", state="Transmitting",
        attributes={"UUID": _UUID_J, "Major": 100, "Minor": 40004})
    persons = [
        SimpleNamespace(entity_id="person.alex", state="home", attributes={
            "friendly_name": "Alex", "device_trackers": ["device_tracker.alex_iphone", "device_tracker.alex_padspan"]}),
        SimpleNamespace(entity_id="person.casey", state="home", attributes={
            "friendly_name": "Casey",
            "device_trackers": ["device_tracker.casey_ipad", "device_tracker.casey_s_apple_watch"]}),
    ]
    zones = [SimpleNamespace(entity_id="zone.home", state="2", attributes={"friendly_name": "Home"}),
             SimpleNamespace(entity_id="zone.work", state="0", attributes={"friendly_name": "Work"})]

    def _all(domain=None):
        return {"person": persons, "zone": zones}.get(domain, [])

    entries = [SimpleNamespace(entry_id="e-alex", data={"os_name": "iOS"}),
               SimpleNamespace(entry_id="e-jordan", data={"os_name": "Android"}),
               SimpleNamespace(entry_id="e-robin", data={"os_name": "iOS"}),
               SimpleNamespace(entry_id="e-casey", data={"os_name": "iPadOS"})]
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
    h.config_entries.async_entries = lambda domain: entries if domain == "mobile_app" else []
    h.states = SimpleNamespace(get=lambda eid, default=None: states.get(eid, default), async_all=_all)
    r = pbr.PrivateBLEResolver(h)
    r._devices = [{"canonical_id": "irk:" + _IRK_A, "name": "Alex's iPhone", "irk_bytes": bytes.fromhex(_IRK_A)},
                  {"canonical_id": "irk:" + _IRK_C, "name": "Casey's Apple Watch", "irk_bytes": bytes.fromhex(_IRK_C)}]
    r._source_info = [{"source": "padspan", "via": "irk_capture"}, {"source": "private_ble_device"}]
    pbr._resolvers[id(h)] = r
    h.home = lambda tracker, state: setattr(states[tracker], "state", state)
    return h


@pytest.fixture
def house(monkeypatch):
    h = _house(monkeypatch)
    yield h
    pbr._resolvers.pop(id(h), None)


_FIRST = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc).timestamp()


def _objects(*, alex_age=3.0, sam_age=2.0, jordan_age=1.0, casey_age=4.0, drop=()):
    """The poll's result as the coordinator hands it over: the house's devices and a stranger."""
    out = {
        "irk:" + _IRK_A: {"key": "irk:" + _IRK_A, "kind": "private_ble", "age_s": alex_age, "room": "Kitchen",
                          "private_ble_name": "Alex's iPhone"},
        "irk:" + _IRK_C: {"key": "irk:" + _IRK_C, "kind": "private_ble", "age_s": casey_age, "room": "Office",
                          "private_ble_name": "Casey's Apple Watch",
                          "linked_entities": ["device_tracker.casey_s_apple_watch"]},
        f"ble:{_MAC_SAM}": {"key": f"ble:{_MAC_SAM}", "kind": "ble", "address": _MAC_SAM, "age_s": sam_age,
                            "room": "Den", "user_label": "Sam's iPhone", "identified": True, "address_type": "random",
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


# ── what a device is ────────────────────────────────────────────────────────

def test_the_kind_comes_from_the_app_s_model_then_the_broadcast_then_the_name():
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
    # A tag, a pair of earbuds or a maker alone is no phone.
    for text in ("Alex's keys", "AirPods Pro", "Pixel Buds", "iPhone tag", "Samsung TV", "Xiaomi thermometer"):
        assert P.kind_from_words(text) is None, text
    nearby = {"manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"}}
    assert P.object_kind(nearby, []) == "other_apple", "Nearby Info says Apple, never which"
    assert P.object_kind(nearby, ["Sam's iPhone"]) == "iphone"
    assert P.object_kind({"what_it_is": "iPhone"}, ["Pixel"]) == "iphone", "Microsoft's broadcast says it outright"
    assert P.object_kind({}, ["Sam's iPhone"], app_k="ipad") == "ipad", "the app's model first"


# ── who is followed, and how ────────────────────────────────────────────────

def test_each_phone_is_classified_by_kind_and_way(house):
    objs = _objects()
    known = P.classify(house, objs, _mine(objs))
    got = {k: (t.kind, t.way, sorted(t.trackers)) for k, t in known.tracks.items()}
    assert got == {
        # An iPhone with a key from irk-capture, tied to its Companion app: its own tracker says home.
        "irk:" + _IRK_A: ("iphone", "key_irk_capture", ["device_tracker.alex_iphone"]),
        # A watch with a key, its person by the tracker its key made; gated by the person's trackers, not PadSpan's.
        "irk:" + _IRK_C: ("apple_watch", "key_private_ble_device",
                          ["device_tracker.casey_ipad", "device_tracker.casey_s_apple_watch"]),
        # An iPhone followed by a rotating address someone named: nothing says whose, so nothing gates it.
        f"ble:{_MAC_SAM}": ("iphone", "addr", []),
        # An Android phone by the Companion app's beacon (its UUID is the transmitter's).
        _IB_J: ("android", "app", ["device_tracker.jordan_pixel"]),
    }, "the key ring and the stranger are no one's phone"
    assert known.tracks[f"ble:{_MAC_SAM}"].root == _MAC_SAM
    # The app's phones PadSpan does not hear: one by GPS only, one whose person carries the watch.
    assert known.others == {"iphone/gps": 1, "ipad/person": 1}
    assert known.app == {"iphone": 2, "iphone_bt": 1, "android": 1, "android_bt": 1, "ipad": 1}
    assert known.away_zones == {"work"}


def test_a_key_that_never_matches_still_counts_as_a_way(house):
    """The failure worth seeing: a key with no object at all is unheard every poll."""
    objs = _objects(drop=("irk:" + _IRK_A,))
    known = P.classify(house, objs, _mine(objs))
    assert (known.tracks["irk:" + _IRK_A].kind, known.tracks["irk:" + _IRK_A].way) == ("iphone", "key_irk_capture")


def test_the_app_s_beacon_from_an_iphone_would_show_as_an_iphone(house, monkeypatch):
    """Expected Android only; the data is left to show it."""
    house.data[DOMAIN][DATA_SETTINGS].data["irk_devices"] = []
    from homeassistant.helpers import device_registry as dr_mod
    devs = dr_mod.async_get(house).devices
    devs["dev-jordan"].model, devs["dev-jordan"].manufacturer = "iPhone17,3", "Apple"
    house.config_entries.async_entries("mobile_app")[1].data["os_name"] = "iOS"
    objs = _objects()
    t = P.classify(house, objs, _mine(objs)).tracks[_IB_J]
    assert (t.kind, t.way) == ("iphone", "app")


# ── each poll ───────────────────────────────────────────────────────────────

def _poll(h, objects, t, links=None):
    if links is not None:
        h.data[DOMAIN]["label_links"] = links
    P.note_poll(h, objects, _mine(objects), now=t, wall=_FIRST + t)


def test_the_counts_say_how_often_a_way_was_fresh_placed_and_lost_and_only_while_home(house, monkeypatch):
    saves = []
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: saves.append(now))
    t = 0.0
    for _ in range(60):                                  # 10 minutes heard, in a room
        _poll(house, _objects(), t)
        t += 10
    for _ in range(90):                                  # 15 minutes unheard at home: one gap
        _poll(house, _objects(drop=("irk:" + _IRK_A,)), t)
        t += 10
    house.home("device_tracker.alex_iphone", "Work")     # 5 minutes out: not counted at all
    for _ in range(30):
        _poll(house, _objects(drop=("irk:" + _IRK_A,)), t)
        t += 10
    house.home("device_tracker.alex_iphone", "home")     # back, heard again
    for _ in range(30):
        _poll(house, _objects(), t)
        t += 10
    w = P.window(house)
    polls, aged, fresh, placed, gaps, secs = w.rows["iphone/key_irk_capture"]
    assert (polls, aged, fresh, placed, gaps) == (180, 180, 90, 90, 1)
    assert secs == pytest.approx(1790.0), "its time only while home"
    assert w.secs == pytest.approx(2090.0)
    # Heard all along by its app's beacon, never gapped.
    assert w.rows["android/app"][:5] == [210, 210, 210, 210, 0]
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert out["ways"]["iphone"]["key_irk_capture"] == {"n": 1, "hours": 0, "fresh": 50, "room": 50, "gaps": 1,
                                                        "home": 1}
    assert out["ways"]["android"]["app"] == {"n": 1, "hours": 1, "fresh": 100, "room": 100, "gaps": 0, "home": 1}
    assert out["ways"]["iphone"]["gps"] == {"n": 1} and out["ways"]["ipad"]["person"] == {"n": 1}
    assert out["hours"] == 1
    assert saves, "the window is saved with the report's counters"
    P.check(out)


def test_off_means_nothing_is_counted(monkeypatch):
    h = _house(monkeypatch, enabled=False)
    try:
        for i in range(10):
            _poll(h, _objects(), 10.0 * i)
        assert P.window(h).empty() and P._DATA not in h.data[DOMAIN]
    finally:
        pbr._resolvers.pop(id(h), None)


def test_a_stall_or_a_restart_is_not_counted_time(house, monkeypatch):
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
    _poll(house, _objects(), 0.0)
    _poll(house, _objects(), 3600.0)                     # an hour between two polls: one poll's worth at most
    assert P.window(house).secs == P.MAX_DT_S


def test_a_rotating_address_s_life_and_the_changes_carried_and_lost(house, monkeypatch):
    """Sam's iPhone, followed by an address with no key: how long each address
    was heard, and whether the name link carried it to the next one."""
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
    links = LabelLinks()
    t = 0.0
    for _ in range(60):                                   # its first address heard for 10 minutes
        _poll(house, _objects(), t, links)
        t += 10
    # It changes address; the name link carries it within the minute.
    links.links[_MAC_SAM] = {"path": [{"a": "6C:00:00:00:00:02", "by": "evidence", "ts": _FIRST + t}]}
    for _ in range(90):                                   # the new one heard for 15 minutes
        links._last["6C:00:00:00:00:02"] = {"ts": _FIRST + t - 3, "rssi": {}, "rec": {}}
        _poll(house, _objects(sam_age=t - 590), t, links)
        t += 10
    for _ in range(70):                                   # then it changes again and nothing carries it
        _poll(house, _objects(sam_age=t - 590), t, links)
        t += 10
    w = P.window(house)
    assert (w.carried, w.lost) == (1, 1)
    first, second = w.spans
    assert first == pytest.approx((590 - 2 + 300) / 60, abs=0.1), "first seen 5 minutes before, last heard at 588 s"
    assert second == pytest.approx((1487 - 600) / 60, abs=0.2)
    out = P.section(house, w, _objects(), None, _mine(_objects()))
    assert out["addr"] == {"spans": 2, "carried": 1, "bridged": 0, "lost": 1, "span": "5_15m"}
    # The address way's own counts are the engine's: it follows the first address, which went quiet.
    assert out["ways"]["iphone"]["addr"]["gaps"] == 1


def test_mac_rotation_bridging_carrying_the_phone_counts_as_bridged_and_keeps_it_heard(house, monkeypatch):
    """With MAC Rotation Bridging on, a named rotating address is carried onto
    its next one as an object of its own, keyed by the first address: the map
    shows the phone there, so the way's counts do too."""
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
    t = 0.0
    for _ in range(30):                                   # 5 minutes on its first address
        _poll(house, _objects(), t)
        t += 10
    for _ in range(60):                                   # the bridge carries it on for 10 more
        objs = _objects(sam_age=t - 290)
        objs[_MAC_SAM] = {"key": _MAC_SAM, "kind": "private_ble", "bridge_match": True, "address": "6D:00:00:00:00:03",
                          "canonical_id": _MAC_SAM, "age_s": 1.0, "room": "Den", "user_label": "Sam's iPhone",
                          "identified": True}
        _poll(house, objs, t)
        t += 10
    w = P.window(house)
    assert (w.carried, w.bridged, w.lost) == (0, 1, 0)
    assert w.spans == [pytest.approx((288 + 300) / 60, abs=0.1)]
    polls, aged, fresh, placed, gaps, _secs = w.rows["iphone/addr"]
    assert (polls, aged, fresh, placed, gaps) == (90, 90, 90, 90, 0)
    known = P.classify(house, objs, _mine(objs))
    assert [t.key for t in known.tracks.values() if t.way == "addr"] == [f"ble:{_MAC_SAM}"], "one phone, one row"


def test_an_address_that_went_quiet_while_its_person_was_out_is_not_a_loss(house, monkeypatch):
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
    from homeassistant.helpers import entity_registry as er_mod
    # Sam's iPhone tied to Robin's app by name, so Robin's tracker gates it.
    house.data[DOMAIN][DATA_OBJECTS] = SimpleNamespace(all=lambda: {_MAC_SAM: {"label": "Robin's iPhone"}})
    objs = _objects()
    objs[f"ble:{_MAC_SAM}"]["user_label"] = "Robin's iPhone"
    house.home("device_tracker.robin_iphone", "home")
    t = 0.0
    for _ in range(30):
        _poll(house, objs, t)
        t += 10
    house.home("device_tracker.robin_iphone", "not_home")
    for _ in range(120):
        objs[f"ble:{_MAC_SAM}"]["age_s"] = t - 290
        _poll(house, objs, t)
        t += 10
    w = P.window(house)
    assert (w.lost, w.spans) == (0, [])
    assert er_mod.async_get(house).entities["device_tracker.robin_iphone"].device_id == "dev-robin"


# ── the window: a send takes it, a failed one gives it back, a restart keeps it ──

def test_the_window_survives_a_restart_and_goes_with_the_report(house, monkeypatch):
    import asyncio

    class _Store:
        data = None

        async def async_load(self):
            return self.data

        async def async_save(self, data):
            self.data = json.loads(json.dumps(data))

    st = _Store()
    tasks = []
    house.async_create_task = tasks.append
    house.data[DOMAIN][T._DATA_COUNTERS_STORE] = st
    monkeypatch.setattr(T, "_persist_counters", T._persist_counters)
    for i in range(31):
        P.note_poll(house, _objects(), _mine(_objects()), now=10.0 * i, wall=_FIRST + 10.0 * i)
    T._persist_counters(house, now=True)
    while tasks:
        asyncio.run(tasks.pop(0))
    assert st.data["phones"]["rows"]["iphone/key_irk_capture"][0] == 31
    # Home Assistant restarts: what was saved goes under the new run's.
    h2 = _house(monkeypatch)
    try:
        h2.async_create_task = tasks.append
        h2.data[DOMAIN][T._DATA_COUNTERS_STORE] = st
        asyncio.run(T.async_restore_counters(h2))
        assert P.window(h2).rows["iphone/key_irk_capture"][0] == 31
        # A send takes it; a failed one gives it back; an accepted one leaves the file without it.
        taken = T._take_windows(h2)
        assert P.window(h2).empty()
        T._give_back_windows(h2, taken)
        assert P.window(h2).rows["iphone/key_irk_capture"][0] == 31
        T._take_windows(h2)
        while tasks:
            asyncio.run(tasks.pop(0))
        assert "phones" not in st.data
        # Opting in again starts it empty.
        P.window(h2).secs = 5.0
        T.reset_windows(h2)
        assert P.window(h2).empty()
        while tasks:
            asyncio.run(tasks.pop(0))
    finally:
        pbr._resolvers.pop(id(h2), None)


def test_a_saved_window_brings_back_only_words_on_the_lists():
    w = P.Window.from_state({"secs": 100.0, "rows": {
        "iphone/key_padspan": [10, 10, 5, 5, 1, 100.0],
        "iphone/Alex's way": [1, 1, 1, 1, 0, 1.0],
        "toaster/addr": [1, 1, 1, 1, 0, 1.0],
        "iphone/addr": [1, -1, 1, 1, 0, 1.0],
        "iphone/app": [1, 1, 1],
        "iphone/gps": [1, 1, 1, 1, 0, 1.0]},
        "spans": [3.0, "x", -1, 12.5], "carried": True, "bridged": 4, "lost": 2})
    assert w.rows == {"iphone/key_padspan": [10.0, 10.0, 5.0, 5.0, 1.0, 100.0]}
    assert w.spans == [3.0, 12.5] and w.carried == 0 and w.bridged == 4 and w.lost == 2
    assert P.Window.from_state("junk").empty() and P.Window.from_state(None).empty()


# ── the report ──────────────────────────────────────────────────────────────

def test_the_report_carries_kinds_ways_and_counts_and_nothing_from_the_house(house, monkeypatch):
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
    for i in range(40):
        _poll(house, _objects(), 10.0 * i)
    ads = [
        # Two Apple devices sending Nearby Info: the house's own iPhone and a neighbour's something.
        {"address": "4A:00:00:00:00:01", "age_s": 5, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x66"},
         "_xref": {"kind": "private_ble", "identified": False, "label": "Alex's iPhone"}},
        {"address": "4A:00:00:00:00:02", "age_s": 20, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x77"},
         "_xref": None},
        {"address": "4A:00:00:00:00:02", "age_s": 21, "manufacturer_data": {"76": "0x10 0x05 0x01 0x18 0x44 0x55 0x77"}},
        # Not counted: too old, AirPods, an iBeacon, no Apple block.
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
    # A few hundred bytes for a house with six phones.
    assert len(text) < 700, len(text)


def test_the_whole_report_stays_valid_with_the_phones_in_it(house, monkeypatch):
    """Built the way a send builds it: the top-level keys the receiver accepts
    are the same, and nothing from the house is in it."""
    from tests.test_telemetry import _hass as _report_hass
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: None)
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
        for i in range(31):
            P.note_poll(h, objs, _mine(objs), now=10.0 * i, wall=_FIRST + 10.0 * i)
        p = T.build_payload(h)
        phones = p["health"]["phones"]
        assert phones["ways"]["iphone"]["key_irk_capture"]["fresh"] == 100
        T.assert_shareable(p)
        assert set(p) <= T._TOP_KEYS
        text = json.dumps(p)
        for secret in _SECRETS:
            assert secret not in text, secret
        # A preview leaves the window; a send's build takes it.
        assert not P.window(h).empty()
        T.build_payload(h, consume=True)
        assert P.window(h).empty()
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
    {"ways": {"iphone": {"addr": {"fresh": 101}}}},
    {"ways": {"iphone": {"addr": {"n": -1}}}},
    {"ways": {"iphone": {"addr": {"n": 1.5}}}},
    {"ways": {"iphone": {"addr": {"n": True}}}},
    {"app": {"iphone": 1, "Alex": 1}},
    {"air": {"apple": 1, "neighbours": 1}},
    {"addr": {"span": "20 minutes"}},
    {"addr": {"lost": "1"}},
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


def test_the_ways_are_every_identity_source_and_the_receiver_accepts_the_section():
    """A new key source travels as key_<source> once it is on the resolver's list,
    and the receiver's own shape checks (server/telemetry.php) pass these words."""
    import re
    from pathlib import Path
    assert set(P.KEY_WAYS) == {f"key_{s}" for s in pbr.PrivateBLEResolver.IDENTITY_SOURCES}
    php = Path(__file__).resolve().parents[1] / "server" / "telemetry.php"
    if php.exists():
        assert "'health'" in php.read_text(encoding="utf-8")
    sample = json.dumps({"phones": {"hours": 23, "app": {k: 1 for k in P.KINDS},
                                    "ways": {k: {w: dict.fromkeys(P.ROW_STATS, 1) for w in P.WAYS} for k in P.KINDS},
                                    "addr": {"spans": 1, "span": "15_30m", "carried": 1, "bridged": 1,
                                             "lost": 1}}})
    for rx in (r"\b[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}\b", r"\b[0-9A-Fa-f]{32}\b", r"\b\d{1,3}(?:\.\d{1,3}){3}\b",
               r"\b[a-z_]{2,}\.[a-z0-9_]{2,}\b"):
        assert not re.search(rx, sample), rx


# ── the developer's side ────────────────────────────────────────────────────

def _summary():
    import importlib.util
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    return S


def test_the_summary_totals_the_ways_across_houses(tmp_path):
    S = _summary()

    def rep(iid, day, phones):
        return {"recv_day": day, "report": {
            "schema": 1, "install_id": iid, "day": day, "version": "0.38.361", "edition": "padspan", "tier": "free",
            "ha_version": "2026.12.2", "env": {}, "features": {}, "usage": {}, "errors": {},
            "health": {"phones": phones}}}
    a, b, c = ("8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f6" + x for x in "012")
    lines = [
        rep(a, "2026-12-17", {"hours": 24, "app": {"iphone": 1, "iphone_bt": 1},
                              "ways": {"iphone": {"key_irk_capture": {"n": 1, "hours": 24, "fresh": 90, "room": 80,
                                                                      "gaps": 2, "home": 1}}}}),
        rep(a, "2026-12-18", {"hours": 24, "app": {"iphone": 1, "iphone_bt": 1},
                              "ways": {"iphone": {"key_irk_capture": {"n": 1, "hours": 12, "fresh": 70, "room": 60,
                                                                      "gaps": 1, "home": 1}}}}),
        rep(b, "2026-12-18", {"hours": 20, "app": {"iphone": 1, "android": 1, "android_bt": 1},
                              "air": {"apple": 6, "own": 1},
                              "ways": {"iphone": {"addr": {"n": 1, "hours": 20, "fresh": 20, "room": 15, "gaps": 9},
                                                  "gps": {"n": 1}},
                                       "android": {"app": {"n": 1, "hours": 20, "fresh": 95, "room": 95, "gaps": 0,
                                                           "home": 1}}},
                              "addr": {"spans": 3, "span": "15_30m", "carried": 1, "bridged": 1, "lost": 2}}),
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
    assert "iphone 2 (1 heard over Bluetooth; 2 installs)" in out and "android 1 (1 heard over Bluetooth; 1 installs)" in out
    assert "6 in 1 installs, 1 of them the house's own" in out
    key_line = next(x for x in out.splitlines() if "key_irk_capture" in x)
    assert key_line.split()[2:] == ["1", "1", "1.5", "80%", "70%", "2.0", "1/1"], key_line
    addr_line = next(x for x in out.splitlines() if " addr " in x)
    assert addr_line.split()[2:] == ["1", "1", "0.8", "20%", "15%", "10.8", "0/1"], addr_line
    assert "3 addresses went quiet" in out and "15_30m 1" in out
    assert "carried by a name link 1, by MAC Rotation Bridging 1, lost 2" in out
    assert S.phones_section({}, []) == ["iPhones: ways followed and how well (0 installs report it)",
                                        "  none yet (0.38.361 and later)"]
