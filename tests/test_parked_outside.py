# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Parked things outside show as Outside (positioning_parked_outside, off by default).

The coverage rule (test_outside_by_coverage.py) says a parked car's tag is
outside: no receiver hears it well enough for it to be in the building. With
no outdoor receiver to name an area, the room vote still named the nearest
room inside, so the car was shown in a room inside while flagged outside. The
flag cannot be trusted for a carried phone (in a pocket, at night, it is heard
as faintly from inside), and that is so of any phone, watch or earbuds,
linked to a person or not (a visitor's), the choice moves only a beacon or a
tag nobody carries: to the house's Outside area, or to no room in a house with
none, where the area sensor and the tracker read "Outside". Off, and for
anything else, it is all as it was.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.padspan_ha import presence_coordinator as pc
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.phone_report import is_tag_or_beacon
from custom_components.padspan_ha.presence_rules import outside_area, room_or_outside
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

from tests.test_poll_level import ble_object, make_coordinator, run_poll, snapshot
from tests.test_thing_away import _hass, _person, _sensor, _state, _tracker

ROOT = Path(__file__).resolve().parents[1]
ON = {"positioning_parked_outside": True}

LOUNGE, HALL = "AA:00:00:00:00:01", "AA:00:00:00:00:02"
RADIOS = [{"source": LOUNGE, "area_name": "Lounge"}, {"source": HALL, "area_name": "Hall"}]
FAINT = {LOUNGE: -88.0, HALL: -93.0}       # through the walls: below the coverage floor
STRONG = {LOUNGE: -55.0, HALL: -75.0}      # in the lounge
CAR, CAR_ADDR = "car", "C0:FF:EE:00:00:01"          # a Tile in a car nobody carries: what the choice moves
KEYS, KEYS_ADDR = "keys", "C0:FF:EE:00:00:02"        # a Tile on keys, carried when a person is linked to it
PHONE, PHONE_ADDR = "phone", "C0:FF:EE:00:00:03"     # a visitor's phone: linked to nobody
UUID = "0a1b2c3d-0000-4000-8000-00000000cafe"


def _hex(*body: int) -> str:
    return " ".join(f"0x{b:02X}" for b in body)


TILE = {"1660": _hex(0x01, 0x02)}                                   # Tile's company number
NEARBY_INFO = {"76": _hex(0x10, 0x05, 0x01, 0x18, 0x44, 0x00, 0x00)}  # what an iPhone sends all day
AIRTAG = {"76": _hex(0x12, 0x19, 0x10, *([0] * 24))}                 # Find My, type bits 1
AIRPODS = {"76": _hex(0x07, 0x19, *([0] * 25))}                      # AirPods' pairing record
BEACON, BEACON_ADDR = f"ibeacon:{UUID}:1:2", "C0:FF:EE:00:00:04"   # an iBeacon, a tag's or a phone app's


def _area(aid: str, name: str, floor: str | None):
    return SimpleNamespace(id=aid, name=name, floor_id=floor)


INDOORS = [_area("lounge", "Lounge", "ground"), _area("hall", "Hall", "ground")]
WITH_OUTSIDE = INDOORS + [_area("shed", "Shed", "outside"), _area("outside", "Outside", "outside")]


class _House:
    """A coordinator polled by hand: two receivers inside, the coverage floor held at -80 dBm."""

    def __init__(self, settings: dict | None = None, areas: list | None = None, carried: bool = False,
                 app_beacon: bool = False) -> None:
        self.coord = make_coordinator(settings)
        self.areas = list(WITH_OUTSIDE if areas is None else areas)
        hass = self.coord.hass
        persons = [_person("Sam", ["device_tracker.keys"])] if carried else []
        states = {"device_tracker.keys": _state(user_label="Keys")}
        # A phone's Companion app sending the iBeacon (its BLE Transmitter sensor), as Home Assistant has it.
        sensors = [SimpleNamespace(entity_id="sensor.handset_ble_transmitter", state=f"{UUID}-1-2",
                                   attributes={"id": UUID})] if app_beacon else []
        hass.states.async_all.side_effect = lambda domain=None: (list(persons) if domain == "person"
                                                                 else list(sensors) if domain == "sensor" else [])
        hass.states.get.side_effect = lambda eid: states.get(eid)
        self.bumped: list[tuple[str, int]] = []

    def poll(self, readings: dict[str, float], times: int = 1, *, room: str = "Lounge") -> dict:
        objs = [ble_object(CAR, CAR_ADDR, user_label="Car", manufacturer_data=TILE, room=room, age_s=1.0),
                ble_object(KEYS, KEYS_ADDR, user_label="Keys", manufacturer_data=TILE, room=room, age_s=1.0),
                ble_object(PHONE, PHONE_ADDR, user_label="Visitor", manufacturer_data=NEARBY_INFO, room=room, age_s=1.0),
                {"key": BEACON, "kind": "ibeacon", "address": BEACON, "all_addresses": [BEACON_ADDR],
                 "ibeacon_uuid": UUID, "user_label": "Bike", "room": room, "age_s": 1.0}]
        ads = [{"address": a, "source": s, "rssi": r, "age_s": 0.0}
               for a in (CAR_ADDR, KEYS_ADDR, PHONE_ADDR, BEACON_ADDR) for s, r in readings.items()]
        snap = snapshot(objs, ads)
        snap["ble"]["radios"] = RADIOS
        registry = SimpleNamespace(async_list_areas=lambda: list(self.areas))
        result: dict = {}
        with patch.object(type(self.coord), "_refresh_coverage_floor", lambda self, *a, **k: None), \
                patch.object(pc.ar, "async_get", lambda _hass: registry), \
                patch.object(T, "bump", lambda _h, ev, n=1: self.bumped.append((ev, n)) or True):
            for _ in range(times):
                self.coord._coverage_floor = -80.0
                result = run_poll(self.coord, snap)
        return result


# ── what it moves, and where to ──────────────────────────────────────────────

def test_a_parked_thing_is_in_the_houses_outside_area():
    house = _House(ON)
    out = house.poll(FAINT, 20)
    assert out[CAR]["outside"] is True
    assert out[CAR]["room"] == "Outside"
    assert house.coord._confirmed_room[CAR] == "Outside"
    assert "parked=Outside" in house.coord._spatial_debug[CAR]
    # Not drawn inside: no position from inside the house.
    assert out[CAR].get("x_m") is None and CAR not in house.coord._knn_position


def test_off_it_is_the_nearest_room_inside_as_before():
    house = _House()
    out = house.poll(FAINT, 20)
    assert out[CAR]["outside"] is True
    assert out[CAR]["room"] == "Lounge"
    assert house.coord._parked_room is None and not house.coord._parked_now


def _same_with_it_off(key: str, **house) -> tuple[dict, dict]:
    """The same polls with the choice on and off: the device's result, room and votes alike every time."""
    on, off = _House(ON, **house), _House(**house)
    for readings, n in ((FAINT, 20), (STRONG, 10), (FAINT, 30)):
        got_on, got_off = on.poll(readings, n), off.poll(readings, n)
        assert got_on[key] == got_off[key]
        assert on.coord._confirmed_room.get(key) == off.coord._confirmed_room.get(key)
        assert list(on.coord._room_votes.get(key) or []) == list(off.coord._room_votes.get(key) or [])
    assert got_on[key]["outside"] is True and got_on[key]["room"] == "Lounge"
    assert key not in on.coord._parked_things and key not in on.coord._parked_now
    return got_on, on.coord


def test_a_carried_tag_is_placed_exactly_as_with_the_choice_off():
    got, _coord = _same_with_it_off(KEYS, carried=True)
    # The car beside it, which nobody carries, went outside.
    assert got[CAR]["room"] == "Outside"


def test_a_phone_linked_to_nobody_is_placed_exactly_as_with_the_choice_off():
    """A visitor's phone: no person is linked to it, and it is still a phone, flagged outside from a pocket inside."""
    got, _coord = _same_with_it_off(PHONE)
    assert got[CAR]["room"] == "Outside"


def test_a_phone_apps_ibeacon_is_placed_exactly_as_with_the_choice_off():
    """An iBeacon is a tag's, unless a phone's Companion app sends it (its BLE Transmitter sensor)."""
    _same_with_it_off(BEACON, app_beacon=True)
    house = _House(ON)
    assert house.poll(FAINT, 20)[BEACON]["room"] == "Outside"


def test_a_house_with_no_outside_area_has_it_in_no_room_and_its_entities_say_outside():
    house = _House(ON, areas=INDOORS + [_area("shed", "Shed", "outside")])   # a named place outside is not "Outside"
    out = house.poll(FAINT, 20)
    assert out[CAR]["outside"] is True
    assert out[CAR]["room"] == ""               # never the snapshot's nearest receiver's room
    assert house.coord._confirmed_room.get(CAR) is None
    hass = _hass(ON)
    assert _sensor(out[CAR], hass).native_value == "Outside"
    assert _tracker(out[CAR], hass).state == "Outside"


def test_back_inside_the_room_vote_is_as_ever():
    for areas in (WITH_OUTSIDE, INDOORS):
        house = _House(ON, areas=areas)
        house.poll(FAINT, 20)
        out = house.poll(STRONG, 20)
        assert not out[CAR].get("outside")
        assert out[CAR]["room"] == "Lounge", areas
        assert CAR not in house.coord._parked_now


def test_only_after_one_poll_outside_and_never_a_pinned_thing():
    """Who carries it is read on the event loop before the poll, of the devices outside at the last one: the first
    poll outside is the vote's as before."""
    house = _House(ON)
    house.poll(FAINT, 1)
    assert CAR not in house.coord._parked_things and CAR not in house.coord._parked_now
    house.poll(FAINT, 1)
    assert CAR in house.coord._parked_now
    with patch.object(pc.ar, "async_get", lambda _hass: SimpleNamespace(async_list_areas=lambda: WITH_OUTSIDE)):
        room, things = house.coord._parked_outside_inputs([ble_object(CAR, CAR_ADDR, manufacturer_data=TILE)], {CAR: {}})
    assert room == "Outside" and things == set()


def test_counted_once_each_time_it_goes_outside():
    house = _House(ON, carried=True, app_beacon=True)         # the car alone: the keys carried, the rest phones'
    house.poll(FAINT, 20)
    house.poll(STRONG, 20)
    house.poll(FAINT, 30)
    assert [b for b in house.bumped if b[0].startswith("parked_outside:")] == [("parked_outside:area", 1)] * 2
    none = _House(ON, areas=INDOORS, carried=True, app_beacon=True)
    none.poll(FAINT, 20)
    assert [b for b in none.bumped if b[0].startswith("parked_outside:")] == [("parked_outside:no_room", 1)]


# ── the rules it reads ───────────────────────────────────────────────────────

def test_only_a_beacon_or_a_tag_by_its_own_broadcast_and_never_when_unsure():
    svc = "0000{}-0000-1000-8000-00805f9b34fb".format
    tags = [{"kind": "ibeacon", "key": BEACON},                                     # an iBeacon says so by its kind
            {"kind": "ble", "manufacturer_data": TILE},
            {"kind": "ble", "manufacturer_data": {"1177": _hex(0x05)}},             # RuuviTag
            {"kind": "ble", "manufacturer_data": AIRTAG},
            {"kind": "ble", "service_uuids": [svc("feaa")]},                        # Eddystone
            {"kind": "ble", "service_data": {svc("feaa"): _hex(0x40, 0x00)}},       # Find Hub tag
            {"kind": "ble", "service_data": {svc("fd5a"): _hex(0x10, 0x00)}},       # SmartTag
            {"kind": "private_ble", "findmy": True, "manufacturer_data": AIRTAG}]   # a Find My tag followed by its key
    for obj in tags:
        assert is_tag_or_beacon({**obj, "user_label": "Car"}), obj
    not_tags = [{"kind": "ble", "manufacturer_data": NEARBY_INFO},                  # an iPhone, a Mac, a watch
                {"kind": "ble", "manufacturer_data": {"6": _hex(0x01, 0x08, 0x00)}},  # an Android phone (Microsoft CDP)
                {"kind": "ble", "manufacturer_data": {"6": _hex(0x01, 0x06, 0x00)}},  # an iPhone (Microsoft CDP)
                {"kind": "ble", "manufacturer_data": AIRPODS},
                {"kind": "ble", "service_data": {svc("fe2c"): _hex(0x00)}},         # Fast Pair: earbuds, mostly
                {"kind": "ble", "manufacturer_data": {"76": _hex(0x12, 0x19, 0x00, *([0] * 24))}},  # Find My: an Apple device
                {"kind": "ble", "name": "SBBT-002C"},                               # a Shelly button: not a tag
                {"kind": "ble"},                                                    # nothing said: unsure
                {"kind": "ble", "what_it_is": "Tile"},                              # the screens' word alone: not read
                {"kind": "private_ble", "manufacturer_data": TILE},                 # a phone's or watch's key
                {"kind": "ibeacon", "manufacturer_data": {"76": _hex(0x02, 0x15, *([0] * 21), 0x10, 0x02, 0x01, 0x18)}}]
    for obj in not_tags:                                                             # (an iBeacon beside Nearby Info: an iPhone's)
        assert not is_tag_or_beacon({**obj, "user_label": "Car"}), obj
    # A tag's kind, named as a phone or a worn thing.
    for name in ("Pixel 8", "Galaxy Watch", "Earbuds", "My iPhone", "Work phone", "Fitness band"):
        assert not is_tag_or_beacon({"kind": "ibeacon", "user_label": name}), name
    # An iBeacon a phone's Companion app sends.
    sent = [f"{UUID}-1-2 {UUID}".lower().replace("-", "")]
    assert not is_tag_or_beacon({"kind": "ibeacon", "ibeacon_uuid": UUID}, sent)
    assert is_tag_or_beacon({"kind": "ibeacon", "ibeacon_uuid": UUID}, ["somethingelse"])
    assert not is_tag_or_beacon(None)


def test_the_outside_area_is_the_generic_one_on_an_outdoor_floor():
    assert outside_area(WITH_OUTSIDE) == "Outside"
    assert outside_area(INDOORS + [_area("garden", "Garden", "outside")]) == "Garden"
    assert outside_area(INDOORS + [_area("garden", "Garden", "yard"), _area("outside", "Outside", "yard")]) == "Outside"
    assert outside_area(INDOORS + [_area("shed", "Shed", "outside"), _area("driveway", "Driveway", "outside")]) == ""
    assert outside_area(INDOORS + [_area("outside", "Outside", "ground")]) == ""      # not on an outdoor floor
    assert outside_area(INDOORS + [_area("outside", "Outside", None)]) == ""
    assert outside_area([_area("area_7", "Outside", "outside")]) == "Outside"       # by its name
    assert outside_area(None) == "" and outside_area([]) == ""


def test_an_entity_reads_its_room_or_outside():
    assert room_or_outside({"room": "Kitchen", "outside": True}) == "Kitchen"
    assert room_or_outside({"room": "", "outside": True}) == "Outside"
    assert room_or_outside({"room": "", "outside": False}) == ""
    assert room_or_outside({}) == ""
    hass = _hass()
    assert _sensor({"key": "k", "room": "", "age_s": 1.0}, hass).native_value == "unknown"
    assert _sensor({"key": "k", "room": "", "outside": True, "age_s": 99999.0}, hass).native_value == "not_home"


# ── the setting, the report, the words ───────────────────────────────────────

def test_the_choice_is_off_by_default_and_a_yes_or_no():
    """What settings_set does with it is held in tests/golden/settings (golden_settings.VALUES), and that only an
    admin may change it with Enhanced security on in test_enhanced_security.py."""
    assert DEFAULT_SETTINGS["positioning_parked_outside"] is False
    src = (ROOT / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("positioning_parked_outside"): bool,' in src
    assert '"positioning_signal_map", "positioning_parked_outside"):' in src
    assert "positioning_parked_outside" not in WS._EVERYONE_KEYS


def test_the_report_counts_words_only_and_the_switch():
    assert T._FEATURE_ON_ONLY["positioning_parked_outside"] == "parked_outside"
    assert T.PARKED_OUTSIDE_EVENTS == {"parked_outside:area", "parked_outside:no_room"}
    assert all(T.event_allowed(e) for e in T.PARKED_OUTSIDE_EVENTS)
    assert not T.event_allowed("parked_outside:Lounge") and not T.event_allowed("parked_outside:moved")
    import importlib.util
    spec = importlib.util.spec_from_file_location("telemetry_summary", ROOT / "server" / "telemetry_summary.py")
    summ = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summ)
    assert set(summ._PARKED_OUTSIDE) == T.PARKED_OUTSIDE_EVENTS
    lines = summ.parked_outside_section(
        {"a": {"features": {"parked_outside": True}}, "b": {"features": {}}},
        [{"install_id": "a", "usage": {"parked_outside:area": 3}}])
    assert "on in 1 installs" in lines[0] and any(ln.split()[:2] == ["area", "3"] for ln in lines[1:])
    ib = (ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    for word in ('"parked_outside:area":', '"parked_outside:no_room":', "parked_outside: "):
        assert word in ib, word


def test_the_settings_page_says_it_in_plain_words_in_every_language():
    www = ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    src = (www / "views" / "settings.js").read_text(encoding="utf-8")
    assert '["positioning_parked_outside", t("Parked things outside show as Outside"),' in src
    assert "robot" not in src[src.index('["positioning_parked_outside"'):src.index("    ];", src.index('["positioning_parked_outside"'))]
    for lang in ("de", "fr", "nl"):
        words = json.loads((www / "i18n" / lang / "tracking2.json").read_text(encoding="utf-8"))
        assert "Parked things outside show as Outside" in words, lang
