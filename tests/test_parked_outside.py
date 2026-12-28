# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Parked things outside show as Outside (positioning_parked_outside, off by default).

The coverage rule (test_outside_by_coverage.py) says a parked car's tag is
outside: no receiver hears it well enough for it to be in the building. With
no outdoor receiver to name an area, the room vote still named the nearest
room inside. Whether a faint device is a parked thing, or a tag shielded inside
(a key tag in a pocket, a tag in a metal cabinet), is not in its readings: it
is left where it is parked, and nobody carries it, which only the owner knows.
So the owner chooses the parked things (parked_things.py, Settings
parked_things), and only a chosen thing outside by the coverage rule is moved:
to the house's outdoor area, or to no room in a house with none, where the area
sensor, the tracker, MQTT, the history and the alerts say "Outside". A thing
not chosen is placed exactly as with the switch off, whatever its kind, its
links or its silences; with nothing chosen nothing changes; and with the switch
off the poll is what it was before the feature. The guess that once decided
(presence_rules.looks_parked) is only a suggestion shown to the owner.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

from custom_components.padspan_ha import label_follow as LF
from custom_components.padspan_ha import parked_things as PT
from custom_components.padspan_ha import presence_coordinator as pc
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.guest_tags import DATA_GUESTS
from custom_components.padspan_ha import presence_rules as PR
from custom_components.padspan_ha.presence_rules import looks_parked, outside_area, room_or_outside
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

from tests.test_poll_level import ble_object, make_coordinator, run_poll, snapshot
from tests.test_thing_away import _hass, _person, _sensor, _state, _tracker

ROOT = Path(__file__).resolve().parents[1]
ON = {"positioning_parked_outside": True}

LOUNGE, HALL = "AA:00:00:00:00:01", "AA:00:00:00:00:02"
RADIOS = [{"source": LOUNGE, "area_name": "Lounge"}, {"source": HALL, "area_name": "Hall"}]
FAINT = {LOUNGE: -88.0, HALL: -93.0}       # through the walls: below the coverage floor
STRONG = {LOUNGE: -55.0, HALL: -75.0}      # in the lounge
MID = {LOUNGE: -80.0, HALL: -90.0}         # at the coverage floor: neither outside nor heard well
PASSING = {LOUNGE: -62.0, HALL: -90.0}     # heard loud, for a moment: driving in past the garage's receiver
CAR, CAR_ADDR = "car", "C0:FF:EE:00:00:01"          # a Tile in a car
KEYS, KEYS_ADDR = "keys", "C0:FF:EE:00:00:02"        # a Tile on keys, carried when a person is linked to it
PHONE, PHONE_ADDR = "phone", "C0:FF:EE:00:00:03"     # a visitor's phone: linked to nobody
UUID = "0a1b2c3d-0000-4000-8000-00000000cafe"
CHOSEN = {**ON, "parked_things": {CAR: ""}}         # the switch on, and the owner chose the car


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


def _entities(platforms: dict[str, str]) -> SimpleNamespace:
    """The entity registry: each entity's integration (platform)."""
    return SimpleNamespace(async_get=lambda eid: SimpleNamespace(entity_id=eid, platform=platforms[eid])
                           if eid in platforms else None)


class _House:
    """A coordinator polled by hand: two receivers inside, the coverage floor held at -80 dBm."""

    def __init__(self, settings: dict | None = None, areas: list | None = None, carried: bool = False,
                 app_beacon: bool = False, guest: bool = False, robovac: bool = False) -> None:
        self.coord = make_coordinator({**(settings or {}), **({"guest_tags_enabled": True} if guest else {})})
        self.areas = list(WITH_OUTSIDE if areas is None else areas)
        hass = self.coord.hass
        if guest:       # the car's tag lent to a visitor (Guests)
            hass.data[DOMAIN][DATA_GUESTS] = SimpleNamespace(
                loaded=True, tags=lambda: {"g1": {"label": "Guest tag 1", "keys": [CAR], "pid": None}})
        if robovac:     # the car's tag is the robovac's own (its Beacon program)
            hass.data[DOMAIN][vi.DATA_VACUUM] = SimpleNamespace(data={"walker": {"tag": CAR_ADDR.lower()}})
        persons = [_person("Sam", ["device_tracker.keys"])] if carried else []
        states = {"device_tracker.keys": _state(user_label="Keys")}
        # Home Assistant's iBeacon Tracker hears the beacon too, and its sensor says the same uuid, major and minor.
        sensors = [SimpleNamespace(entity_id="sensor.bike_estimated_distance", state="2",
                                   attributes={"uuid": UUID, "major": 1, "minor": 2, "source": HALL})]
        self.platforms = {"sensor.bike_estimated_distance": "ibeacon"}
        if app_beacon:  # a phone's Companion app sending the iBeacon (its BLE Transmitter sensor), renamed
            sensors.append(SimpleNamespace(entity_id="sensor.handset_beacon", state="Transmitting",
                                           attributes={"id": f"{UUID}-1-2"}))
            self.platforms["sensor.handset_beacon"] = "mobile_app"

        def _all(domain=None):
            return list(persons) if domain == "person" else list(sensors) if domain == "sensor" else []
        hass.states.async_all.side_effect = _all
        hass.states.get.side_effect = lambda eid: states.get(eid)
        self.bumped: list[tuple[str, int]] = []
        # The room changes the poll hands on (to Follow's alerts, the history and the tag events).
        self.changes: list[tuple] = []

        async def _alerts(now, result, *a, **k):
            self.changes += [tuple(c) for c in self.coord._pending_room_changes]
        self.coord._process_room_alerts = _alerts

    @property
    def settings(self) -> dict:
        return self.coord.hass.data[DOMAIN][DATA_SETTINGS].data

    def poll(self, readings: dict[str, float], times: int = 1, *, room: str = "Lounge", away: bool = False) -> dict:
        """`away`: every device unheard an hour on these polls (gone, or every receiver that hears it restarting)."""
        age = 3600.0 if away else 1.0
        objs = [ble_object(CAR, CAR_ADDR, user_label="Car", manufacturer_data=TILE, room=room, age_s=age),
                ble_object(KEYS, KEYS_ADDR, user_label="Keys", manufacturer_data=TILE, room=room, age_s=age),
                ble_object(PHONE, PHONE_ADDR, user_label="Visitor", manufacturer_data=NEARBY_INFO, room=room, age_s=age),
                {"key": BEACON, "kind": "ibeacon", "address": BEACON, "all_addresses": [BEACON_ADDR],
                 "ibeacon_uuid": UUID, "ibeacon_major": 1, "ibeacon_minor": 2, "user_label": "Bike", "room": room,
                 "age_s": age}]
        ads = [] if away else [{"address": a, "source": s, "rssi": r, "age_s": 0.0}
                               for a in (CAR_ADDR, KEYS_ADDR, PHONE_ADDR, BEACON_ADDR) for s, r in readings.items()]
        snap = snapshot(objs, ads)
        snap["ble"]["radios"] = RADIOS
        registry = SimpleNamespace(async_list_areas=lambda: list(self.areas))
        result: dict = {}
        # The loop stays on the event loop however busy the machine running the tests is (test_slow_cycle.py
        # holds the move off it); hass here is a stand-in with no worker to move to.
        with patch.object(type(self.coord), "_refresh_coverage_floor", lambda self, *a, **k: None), \
                patch.object(pc, "_LOOP_ON_LOOP_MAX_S", float("inf")), \
                patch.object(pc.ar, "async_get", lambda _hass: registry), \
                patch.object(pc.er, "async_get", lambda _hass: _entities(self.platforms), create=True), \
                patch.object(T, "bump", lambda _h, ev, n=1: self.bumped.append((ev, n)) or True):
            for _ in range(times):
                self.coord._coverage_floor = -80.0
                result = run_poll(self.coord, snap)
        return result

    def came_back(self, times: int = 25, readings: dict[str, float] = FAINT) -> dict:
        """Every device unheard an hour, then heard so `times` polls."""
        self.poll(readings, 3, away=True)
        return self.poll(readings, times)


# Faint, heard well, faint, unheard past the away time (gone, or the receivers restarting), faint again.
_SPELLS = ((FAINT, 20, False), (STRONG, 10, False), (FAINT, 30, False), (FAINT, 3, True), (FAINT, 30, False))


def _same_with_it_off(key: str, settings: dict = ON, **house) -> tuple[dict, Any]:
    """The same polls with the switch on (and `settings`) and off: the device's result, room and votes alike every
    time, through every spell of _SPELLS."""
    on, off = _House(settings, **house), _House(**house)
    for readings, n, away in _SPELLS:
        got_on, got_off = on.poll(readings, n, away=away), off.poll(readings, n, away=away)
        assert got_on[key] == got_off[key], (key, readings, away)
        assert on.coord._confirmed_room.get(key) == off.coord._confirmed_room.get(key)
        assert list(on.coord._room_votes.get(key) or []) == list(off.coord._room_votes.get(key) or [])
    assert got_on[key]["outside"] is True and got_on[key]["room"] == "Lounge"
    assert key not in on.coord._parked_things and key not in on.coord._parked_now
    return got_on, on.coord


# ── the rule: a chosen thing outside, and nothing else ───────────────────────

def test_a_chosen_thing_outside_is_in_the_houses_outside_area():
    """From a fresh start (a restart: nothing about where it was is kept), once the coverage rule finds it outside."""
    house = _House(CHOSEN)
    house.poll(STRONG, 10)
    out = house.poll(FAINT, 30)
    assert out[CAR]["outside"] is True
    assert out[CAR]["room"] == "Outside"
    assert house.coord._confirmed_room[CAR] == "Outside"
    assert "parked=Outside" in house.coord._spatial_debug[CAR]
    # Not drawn inside: no position from inside the house.
    assert out[CAR].get("x_m") is None and CAR not in house.coord._knn_position
    fresh = _House(CHOSEN)                                      # never heard well, never away
    assert fresh.poll(FAINT, 30)[CAR]["room"] == "Outside"


def test_off_it_is_the_nearest_room_inside_as_before():
    house = _House({"parked_things": {CAR: ""}})
    out = house.poll(FAINT, 20)
    assert out[CAR]["outside"] is True
    assert out[CAR]["room"] == "Lounge"
    assert house.coord._parked_room is None and not house.coord._parked_things and not house.coord._parked_now


def test_nothing_chosen_nothing_moves_whatever_its_kind_links_or_silences():
    """The switch on and nothing chosen (the one house with it on today, until its owner picks): a Tile linked to
    nobody, a phone, a beacon, a guest tag, the robovac's tag, through faint spells and a gap past the away time,
    each placed exactly as with the switch off."""
    for house in ({}, {"carried": True}, {"app_beacon": True}, {"guest": True}, {"robovac": True}):
        for key in (CAR, KEYS, PHONE, BEACON):
            _same_with_it_off(key, **house)


def test_a_thing_not_chosen_is_never_moved_after_a_receiver_outage():
    """The review's two cases, with the car chosen beside them. A tag shielded where it is (heard only faintly, a
    Tile in a metal cabinet) and a key tag nobody is linked to: the receivers that hear them go quiet past the away
    time and come back, and their readings are as before. So is where they are shown."""
    for key in (KEYS, BEACON):
        got, _coord = _same_with_it_off(key, CHOSEN)
        assert got[CAR]["room"] == "Outside"                      # the chosen car beside them was moved


def test_what_the_owner_chose_is_moved_whatever_it_looks_like():
    """The owner's word is the fact. No kind list, person link or guess overrides it: a beacon a phone's app sends and
    a tag a person is linked to, both chosen, are moved; the car beside them, not chosen, is not."""
    house = _House({**ON, "parked_things": {KEYS: "", BEACON: ""}}, carried=True, app_beacon=True)
    out = house.poll(FAINT, 30)
    assert out[KEYS]["room"] == "Outside" and out[BEACON]["room"] == "Outside"
    assert out[CAR]["room"] == "Lounge" and CAR not in house.coord._parked_now


def test_a_receiver_outage_changes_nothing_for_a_chosen_thing():
    """What decides is the coverage rule on what is heard, as for every device; going unheard says nothing. In the
    garage it stays inside after its receivers restart; on the driveway it is Outside again once the window is in."""
    inside = _House(CHOSEN)
    inside.poll(STRONG, 20)
    inside.poll(STRONG, 3, away=True)
    out = inside.poll(STRONG, 20)
    assert out[CAR]["room"] == "Lounge" and not out[CAR].get("outside") and CAR not in inside.coord._parked_now
    drive, still = _House(CHOSEN), _House(CHOSEN)
    drive.poll(FAINT, 30)
    still.poll(FAINT, 63)
    assert drive.came_back(30)[CAR]["room"] == still.poll(FAINT)[CAR]["room"] == "Outside"


def test_a_car_that_drove_in_past_the_garages_receiver_is_outside_once_the_window_is_in():
    """Heard well for a moment on the way in, then on the driveway heard only faintly: the coverage window, which
    every device's outside verdict waits for, is all that waits. Driven into the garage, it is heard well and inside."""
    house = _House(CHOSEN)
    house.poll(STRONG, 20)                                      # in the garage
    house.poll(FAINT, 3, away=True)                             # gone an hour
    house.poll(MID)                                             # back: heard at the floor
    house.poll(PASSING, 2)                                      # past the garage's receiver
    out = house.poll(FAINT, 30)                                 # on the driveway
    assert out[CAR]["room"] == "Outside"
    house.poll(FAINT, 3, away=True)                             # off again, and back into the garage
    house.poll(MID)
    out = house.poll(STRONG, 20)
    assert out[CAR]["room"] == "Lounge" and CAR not in house.coord._parked_now
    out = house.poll(FAINT, 30)                                 # the same car, faint again: Outside, as chosen
    assert out[CAR]["room"] == "Outside"


def test_switch_off_with_things_chosen_is_the_poll_before_the_feature():
    """Byte for byte: every device's result, room and votes as in a house that never had the feature."""
    picked, plain = _House({"parked_things": {CAR: "", BEACON: "", KEYS: ""}}), _House()
    for readings, n, away in _SPELLS:
        for _ in range(n):
            a, b = picked.poll(readings, away=away), plain.poll(readings, away=away)
            assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert picked.coord._confirmed_room == plain.coord._confirmed_room
    assert {k: list(v) for k, v in picked.coord._room_votes.items()} == {k: list(v) for k, v in plain.coord._room_votes.items()}
    assert picked.coord._parked_room is None and not picked.coord._parked_things and not picked.coord._parked_now


def test_turned_off_nothing_is_parked_and_on_again_the_choice_stands():
    house = _House(CHOSEN)
    assert house.poll(FAINT, 30)[CAR]["room"] == "Outside"
    house.settings["positioning_parked_outside"] = False
    out = house.poll(FAINT, 2)
    assert CAR not in house.coord._parked_now and out[CAR].get("parked_outside") is None
    house.settings["positioning_parked_outside"] = True
    assert house.poll(FAINT, 2)[CAR]["room"] == "Outside"
    house.settings["parked_things"] = {}                         # taken off the list: placed as any device
    out = house.poll(FAINT, 2)
    assert CAR not in house.coord._parked_now and not out[CAR].get("parked_outside")


def test_areas_that_cannot_be_read_park_nothing():
    house = _House(CHOSEN)
    house.poll(FAINT, 30)
    with patch.object(pc.ar, "async_get", side_effect=RuntimeError("not ready")):
        assert house.coord._parked_outside_inputs([ble_object(CAR, CAR_ADDR)], {}) == (None, set())


def test_never_a_pinned_thing():
    """A pin is the owner's word on where a device is."""
    house = _House(CHOSEN)
    with patch.object(pc.ar, "async_get", lambda _hass: SimpleNamespace(async_list_areas=lambda: WITH_OUTSIDE)):
        objs = [ble_object(CAR, CAR_ADDR), ble_object(KEYS, KEYS_ADDR)]
        assert house.coord._parked_outside_inputs(objs, {}) == ("Outside", {CAR})
        assert house.coord._parked_outside_inputs(objs, {CAR: {}}) == ("Outside", set())


def test_a_house_with_no_outside_area_has_it_in_no_room_and_its_entities_say_outside():
    house = _House(CHOSEN, areas=INDOORS + [_area("shed", "Shed", "outside")])   # a named place outside is not "Outside"
    house.poll(STRONG, 10)
    out = house.poll(FAINT, 30)
    assert out[CAR]["outside"] is True
    assert out[CAR]["room"] == ""               # never the snapshot's nearest receiver's room
    assert out[CAR]["parked_outside"] is True and "parked_outside" not in out[PHONE]
    assert house.coord._confirmed_room.get(CAR) is None
    hass = _hass(ON)
    assert _sensor(out[CAR], hass).native_value == "Outside"
    assert _tracker(out[CAR], hass).state == "Outside"


def test_with_no_outdoor_area_going_outside_and_back_is_in_the_history():
    """Its room is "Outside" in what the poll hands on: the history, Follow's alerts and the tag events say it left
    the lounge and came back from outside, not a first placement from nowhere."""
    house = _House(CHOSEN, areas=INDOORS)
    house.came_back(10, MID)                                    # drove in: placed in the lounge, not heard well
    house.poll(FAINT, 30)
    house.poll(STRONG, 20)
    assert [c for c in house.changes if c[0] == CAR] == [(CAR, None, "Lounge"), (CAR, "Lounge", "Outside"),
                                                       (CAR, "Outside", "Lounge")]
    assert CAR not in house.coord._room_before_gap and not house.coord._parked_out   # nothing held on show


def test_back_inside_the_room_vote_is_as_ever():
    for areas in (WITH_OUTSIDE, INDOORS):
        house = _House(CHOSEN, areas=areas)
        house.poll(STRONG, 10)
        assert house.poll(FAINT, 30)[CAR]["room"] in ("Outside", "")
        out = house.poll(STRONG, 20)
        assert not out[CAR].get("outside")
        assert out[CAR]["room"] == "Lounge", areas
        assert CAR not in house.coord._parked_now


def test_counted_once_each_time_its_room_becomes_outside():
    """When the room shown changes to Outside, once a move: not on the polls the vote is still out, and not for a
    first placement."""
    for areas, word in ((WITH_OUTSIDE, "parked_outside:area"), (INDOORS, "parked_outside:no_room")):
        house = _House(CHOSEN, areas=areas)
        house.poll(STRONG, 10)
        house.came_back(10, MID)                                # drove in: placed in the lounge, not heard well
        assert house.coord._confirmed_room[CAR] == "Lounge"
        house.poll(FAINT, 3)
        assert not [b for b in house.bumped if b[0].startswith("parked_outside:")]
        house.poll(FAINT, 27)
        house.poll(STRONG, 20)
        house.came_back(10, MID)
        house.poll(FAINT, 30)
        assert [b for b in house.bumped if b[0].startswith("parked_outside:")] == [(word, 1)] * 2, areas
    first = _House(CHOSEN)
    first.poll(FAINT, 30, away=True)
    first.poll(FAINT, 30)                                       # first placed back from away: Outside, not a move
    assert first.coord._confirmed_room[CAR] == "Outside"
    assert not [b for b in first.bumped if b[0].startswith("parked_outside:")]


# ── the choice: kept, matched, removed with the device ───────────────────────

def test_the_choice_follows_the_device_by_its_names_and_its_padspan_id():
    pid = "ps_0123456789ab"
    picks = PT.clean({f"ble:{CAR_ADDR}": pid, BEACON: "", "  ": "", 5: "", KEYS: "not an id", "k" * 201: ""})
    assert picks == {f"ble:{CAR_ADDR}": pid, BEACON: "", KEYS: ""}
    assert PT.is_chosen({"key": f"ble:{CAR_ADDR}"}, picks)
    assert PT.is_chosen({"key": CAR_ADDR.lower()}, picks)                     # the bare address, any case
    assert PT.is_chosen({"key": "ble:C0:FF:EE:00:00:99", "padspan_id": pid}, picks)   # a new address, the same device
    assert PT.is_chosen({"key": "irk:x", "all_addresses": [CAR_ADDR]}, picks)          # one of its addresses
    assert PT.is_chosen({"key": BEACON, "kind": "ibeacon"}, picks)
    assert not PT.is_chosen({"key": "ble:C0:FF:EE:00:00:99"}, picks)
    assert not PT.is_chosen({"key": "ble:other", "padspan_id": ""}, {"ble:x": ""})    # no ID matches no ID
    assert not PT.is_chosen({"key": CAR}, {}) and not PT.is_chosen(None, picks)
    assert PT.chosen({CAR: {"key": CAR}, KEYS: {"key": KEYS}}, {KEYS: ""}) == {KEYS}
    assert PT.forget_pid(picks, pid) == {BEACON: "", KEYS: ""}
    assert len(PT.clean({f"k{i}": "" for i in range(500)})) == PT.MAX_ENTRIES
    assert DEFAULT_SETTINGS["parked_things"] == {}
    src = (ROOT / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("parked_things"): vol.All(dict, vol.Length(max=100)),' in src
    assert "parked_things" not in WS._EVERYONE_KEYS
    from custom_components.padspan_ha.shared_beacons import _KEYED_SETTINGS
    assert "parked_things" in _KEYED_SETTINGS                   # a beacon told apart takes its choice with it


def test_the_choice_goes_with_the_device_deleted_from_the_registry():
    from custom_components.padspan_ha.ws_devices import ws_device_registry_delete
    pid = "ps_0123456789ab"
    hass = _hass({"parked_things": {CAR: pid, BEACON: ""}})
    st = hass.data[DOMAIN][DATA_SETTINGS]

    async def _set(**kw):
        st.data.update(kw)
    st.async_set = _set
    reg = MagicMock()
    reg.get.return_value = {"padspan_id": pid}

    async def _delete(_pid):
        return None
    reg.async_delete = _delete
    hass.data[DOMAIN][DATA_DEVICE_REGISTRY] = reg
    conn = MagicMock()
    asyncio.run(ws_device_registry_delete(hass, conn, {"id": 1, "type": "padspan_ha/device_registry_delete",
                                                       "padspan_id": pid}))
    assert conn.send_result.called and st.data["parked_things"] == {BEACON: ""}


def test_the_list_offers_the_houses_own_things_and_suggests_without_moving_anything():
    """padspan_ha/parked_things: the house's own Bluetooth devices, each chosen or not; the suggester's guess
    (looks_parked) marked, never acted on; a stranger's tag never offered; a chosen thing not listed now, kept so it
    can be taken off."""
    from custom_components.padspan_ha.ws_devices import ws_parked_things
    hass = _hass({"parked_things": {KEYS: "", "ble:gone": ""}})
    data = {CAR: {"key": CAR, "kind": "ble", "address": CAR_ADDR, "user_label": "Car", "manufacturer_data": TILE,
                  "outside": True, "padspan_id": "ps_00000000000a"},
            KEYS: {"key": KEYS, "kind": "ble", "address": KEYS_ADDR, "user_label": "Keys", "manufacturer_data": TILE},
            PHONE: {"key": PHONE, "kind": "ble", "address": PHONE_ADDR, "user_label": "Visitor",
                    "manufacturer_data": NEARBY_INFO},
            "stranger": {"key": "stranger", "kind": "ble", "address": "C0:FF:EE:00:00:09", "manufacturer_data": TILE},
            "light.x": {"key": "light.x", "kind": "entity", "user_label": "Lamp"}}
    hass.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(data=data)
    conn = MagicMock()
    asyncio.run(ws_parked_things(hass, conn, {"id": 1, "type": "padspan_ha/parked_things"}))
    got = {t["key"]: t for t in conn.send_result.call_args[0][1]["things"]}
    assert set(got) == {CAR, KEYS, PHONE, "ble:gone"}
    assert got[CAR] == {"key": CAR, "padspan_id": "ps_00000000000a", "name": "Car", "chosen": False,
                        "suggested": True, "outside": True}
    assert got[KEYS]["chosen"] and not got[KEYS]["suggested"]   # chosen already: not suggested again
    assert not got[PHONE]["suggested"] and not got[PHONE]["chosen"]
    assert got["ble:gone"]["chosen"] and got["ble:gone"]["name"] == "ble:gone"
    # A suggestion moves nothing: the car, suggested and outside, not chosen, stays where the usual rules put it.
    house = _House(ON)
    assert house.poll(FAINT, 30)[CAR]["room"] == "Lounge"
    assert looks_parked(_hass(), house.coord._known_objs[CAR])


# ── the suggester: what it guesses, to show the owner ───────────────────────

def test_the_suggester_a_steady_signal_carried_by_nobody_placed_by_nothing_else():
    """What looks_parked suggests: shown in the panel to add or not, never used to move anything."""
    hass = _hass()
    svc = "0000{}-0000-1000-8000-00805f9b34fb".format
    # (a) a steady signal, by what its own broadcast says it is.
    steady = [{"kind": "ibeacon", "key": BEACON},                                    # an iBeacon says so by its kind
              {"kind": "ble", "manufacturer_data": TILE},
              {"kind": "ble", "manufacturer_data": {"1177": _hex(0x05)}},           # RuuviTag
              {"kind": "ble", "manufacturer_data": AIRTAG},
              {"kind": "ble", "service_uuids": [svc("feaa")]},                      # Eddystone
              {"kind": "ble", "service_data": {svc("fd5a"): _hex(0x10, 0x00)}},     # SmartTag
              {"kind": "private_ble", "findmy": True, "manufacturer_data": AIRTAG}]  # a Find My tag followed by its key
    for obj in steady:
        assert looks_parked(hass, {**obj, "user_label": "Car"}), obj
    unsteady = [{"kind": "ble", "manufacturer_data": NEARBY_INFO},                  # an iPhone, a Mac, a watch
                {"kind": "ble", "manufacturer_data": {"6": _hex(0x01, 0x08, 0x00)}},  # an Android phone (Microsoft CDP)
                {"kind": "ble", "manufacturer_data": {"6": _hex(0x01, 0x06, 0x00)}},  # an iPhone (Microsoft CDP)
                {"kind": "ble", "manufacturer_data": AIRPODS},
                {"kind": "ble", "service_data": {svc("fe2c"): _hex(0x00)}},         # Fast Pair: earbuds, mostly
                # Worn things that speak a tag protocol: Find Hub's frame comes from earbuds and headphones as from
                # tags, and a tag's protocol beside Fast Pair, LE Audio or a heart-rate service is a worn thing's.
                {"kind": "ble", "service_data": {svc("feaa"): _hex(0x40, 0x00)}},   # Find Hub
                {"kind": "ble", "service_data": {svc("feaa"): _hex(0x41, 0x00)}},
                {"kind": "ble", "manufacturer_data": TILE, "service_uuids": [svc("fe2c")]},  # Tile in earbuds
                {"kind": "ble", "manufacturer_data": TILE, "service_data": {svc("184e"): _hex(0x00)}},  # LE Audio
                {"kind": "ble", "service_uuids": [svc("feaa"), svc("180d")]},       # a beacon on a heart-rate strap
                {"kind": "ble", "manufacturer_data": {"76": _hex(0x12, 0x19, 0x00, *([0] * 24))}},  # Find My: an Apple device
                {"kind": "ble", "name": "SBBT-002C"},                               # a Shelly button: not a beacon
                {"kind": "ble"},                                                    # nothing said: unsure
                {"kind": "ble", "what_it_is": "Tile"},                              # the screens' word alone: not read
                {"kind": "private_ble", "manufacturer_data": TILE},                 # a phone's or watch's key
                # an iBeacon beside Nearby Info: an iPhone's
                {"kind": "ibeacon", "manufacturer_data": {"76": _hex(0x02, 0x15, *([0] * 21), 0x10, 0x02, 0x01, 0x18)}}]
    for obj in unsteady:
        assert not looks_parked(hass, {**obj, "user_label": "Car"}), obj
    # A phone's Companion app sends it: its BLE Transmitter sensor, a Companion app (mobile_app) sensor whatever it is
    # called, in every shape the app gives it, read as Companion discovery reads it (ws_companion.transmitter_ibeacon).
    # Not iBeacon Tracker's sensor of a beacon it hears: the same uuid, major and minor, a tag's.
    beacon = {"kind": "ibeacon", "ibeacon_uuid": UUID, "ibeacon_major": 1, "ibeacon_minor": 2}
    tracker = SimpleNamespace(entity_id="sensor.car_estimated_distance", state="2",
                              attributes={"uuid": UUID, "major": 1, "minor": 3, "source": LOUNGE})

    def _sent(*states):
        platforms = {st.entity_id: ("ibeacon" if st is tracker else "mobile_app") for st in states}
        ha = SimpleNamespace(states=SimpleNamespace(async_all=lambda domain=None: list(states)))
        with patch.object(pc.er, "async_get", lambda _h: _entities(platforms), create=True):
            return PR.phone_app_beacons(ha)
    for attrs, state in (({"id": f"{UUID}-1-2"}, "Transmitting"),                # as an Android phone has it
                         ({"id": f"{UUID}-1-2", "UUID": UUID, "Major": 1, "Minor": 2}, "Transmitting"),  # test_notify_targets'
                         ({"id": f"{UUID.upper()}-1-2"}, "Transmitting"),
                         ({"transmitting_id": f"{UUID}_1_2"}, "Transmitting"),  # with underscores
                         ({}, f"{UUID}-1-2")):                                  # the state itself
        sent = _sent(SimpleNamespace(entity_id="sensor.anything", state=state, attributes=attrs), tracker,
                     SimpleNamespace(entity_id="sensor.ble_transmitter_off", state="off", attributes={}),
                     SimpleNamespace(entity_id="sensor.odd", state="on", attributes={"UUID": UUID, "Major": "a word"}))
        assert sent == {(UUID.replace("-", ""), "1", "2")}, attrs
        assert not looks_parked(hass, beacon, phone_beacons=sent)
        assert looks_parked(hass, {**beacon, "ibeacon_minor": 3}, phone_beacons=sent)   # the tracker's: a tag
    assert _sent(tracker) == set()
    # (b) carried by nobody: a person (People's trackers), or a visitor it is lent to (Guests).
    tile = {"key": CAR, "kind": "ble", "address": CAR_ADDR, "manufacturer_data": TILE, "user_label": "Keys"}
    assert not looks_parked(_hass(persons=[_person("Sam", ["device_tracker.keys"])],
                                   states={"device_tracker.keys": _state(user_label="Keys")}), tile)
    assert not looks_parked(hass, tile, guests={CAR})
    # (c) placed by nothing else: a robovac's own beacon tag, by its address or one of them.
    assert not looks_parked(hass, tile, placed_by_others={CAR_ADDR})
    assert not looks_parked(hass, {**tile, "key": BEACON, "kind": "ibeacon", "address": BEACON,
                                    "all_addresses": [CAR_ADDR.lower()]}, placed_by_others={CAR_ADDR})
    assert looks_parked(hass, tile, guests={KEYS}, placed_by_others={KEYS_ADDR})
    # The safety net, after all three: a steady kind named as a phone or a worn thing.
    for name in ("Pixel 8", "Galaxy Watch", "Earbuds", "My iPhone", "Work phone", "Fitness band"):
        assert not looks_parked(hass, {"kind": "ibeacon", "user_label": name}), name
    assert not looks_parked(hass, None)


def test_one_answer_to_is_someone_with_it():
    """presence_rules.body_of, asked by the radar, by how long a thing keeps its room and here: what the suggester may
    offer is exactly what nobody is with. A phone's own key, a worn or audio broadcast, a phone's Companion beacon or a
    worn name is someone's, linked to a person or not; a tag lent to a visitor is the visitor's; a steady tag nobody
    carries is nobody's."""
    hass = _hass()
    svc = "0000{}-0000-1000-8000-00805f9b34fb".format
    worn = [{"kind": "private_ble", "manufacturer_data": TILE}, {"kind": "ble", "manufacturer_data": NEARBY_INFO},
            {"kind": "ble", "manufacturer_data": AIRPODS}, {"kind": "ble", "service_data": {svc("fe2c"): _hex(0x00)}},
            {"kind": "ble", "manufacturer_data": TILE, "service_uuids": [svc("fe2c")]},
            {"kind": "ibeacon", "user_label": "Galaxy Watch"}]
    for n, obj in enumerate(worn):
        obj = {"user_label": "Car", **obj, "key": f"k{n}"}
        assert PR.body_of(hass, obj, phone_beacons=(), guests=()) == f"worn:k{n}" and not looks_parked(hass, obj), obj
    tile = {"key": CAR, "kind": "ble", "address": CAR_ADDR, "manufacturer_data": TILE, "user_label": "Keys"}
    assert PR.body_of(hass, tile, phone_beacons=(), guests=()) is None and looks_parked(hass, tile)
    assert PR.body_of(hass, tile, phone_beacons=(), guests={CAR}) == f"guest:{CAR}"
    sam = _hass(persons=[_person("Sam", ["device_tracker.keys"])], states={"device_tracker.keys": _state(user_label="Keys")})
    assert PR.body_of(sam, tile, phone_beacons=(), guests=()) == "person.sam"
    beacon = {"key": BEACON, "kind": "ibeacon", "ibeacon_uuid": UUID, "ibeacon_major": 1, "ibeacon_minor": 2, "user_label": "Car"}
    assert PR.body_of(hass, beacon, phone_beacons={(UUID.replace("-", ""), "1", "2")}, guests=()) == f"worn:{BEACON}"


def test_the_outside_area_is_the_generic_one_on_an_outdoor_floor():
    assert outside_area(WITH_OUTSIDE) == "Outside"
    assert outside_area(INDOORS + [_area("garden", "Garden", "outside")]) == "Garden"
    assert outside_area(INDOORS + [_area("garden", "Garden", "yard"), _area("outside", "Outside", "yard")]) == "Outside"
    assert outside_area(INDOORS + [_area("shed", "Shed", "outside"), _area("driveway", "Driveway", "outside")]) == ""
    assert outside_area(INDOORS + [_area("outside", "Outside", "ground")]) == ""      # not on an outdoor floor
    assert outside_area(INDOORS + [_area("outside", "Outside", None)]) == ""
    assert outside_area([_area("area_7", "Outside", "outside")]) == "Outside"       # by its name
    assert outside_area(None) == "" and outside_area([]) == ""


def test_an_entity_reads_its_room_or_outside_only_where_the_choice_put_it():
    assert room_or_outside({"room": "Kitchen", "parked_outside": True}) == "Kitchen"
    assert room_or_outside({"room": "", "outside": True, "parked_outside": True}) == "Outside"
    # Off: outside by the coverage rule with no room reads as it always did.
    assert room_or_outside({"room": "", "outside": True}) == ""
    assert room_or_outside({}) == ""
    hass = _hass()
    assert _sensor({"key": "k", "room": "", "outside": True, "age_s": 1.0}, hass).native_value == "unknown"
    assert _sensor({"key": "k", "room": "", "parked_outside": True, "age_s": 99999.0}, hass).native_value == "not_home"
    www = ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
    assert 'o.parked_outside && !o.away ? t("Outside")' in (www / "devices.js").read_text(encoding="utf-8")
    assert '(room || (o.parked_outside ? t("Outside") : "—"))' in (www / "overview.js").read_text(encoding="utf-8")
    sb = (ROOT / "custom_components" / "padspan_ha" / "snapshot_builder.py").read_text(encoding="utf-8")
    assert '"parked_outside",' in sb[sb.index("_MERGE_KEYS = ("):]


def test_a_parked_tag_keeps_the_things_hours():
    """Things keep their room (thing_away_timeout_h): a parked tag in a house with no outdoor area has no room, and
    went not_home after the people's timeout as if it had none to keep."""
    hass = _hass({"thing_away_timeout_h": 12})
    tag = {"key": "k", "kind": "ibeacon", "user_label": "Car", "room": "", "outside": True, "parked_outside": True,
           "age_s": 3600.0}
    assert _sensor(tag, hass).native_value == "Outside"
    assert _tracker(tag, hass).state == "Outside"
    off = {**tag}
    del off["parked_outside"]
    assert _sensor(off, hass).native_value == "not_home"      # no room to keep: as before


def test_mqtt_says_outside_in_its_state_as_on_its_area_topic(monkeypatch):
    coord = make_coordinator({"mqtt_publish_enabled": True})
    coord.hass.config.components = {"mqtt"}
    sent = {}

    async def _publish(_h, topic, payload, retain=False):
        sent[topic] = payload
    mod = types.ModuleType("homeassistant.components.mqtt")
    mod.async_publish = _publish
    monkeypatch.setitem(sys.modules, "homeassistant.components.mqtt", mod)
    asyncio.run(coord._async_mqtt_publish({
        CAR: {"user_label": "Car", "room": "", "outside": True, "parked_outside": True, "age_s": 1.0},
        KEYS: {"user_label": "Keys", "room": "", "outside": True, "age_s": 1.0}}))
    assert json.loads(sent["padspan/devices/car/state"])["room"] == "Outside" == sent["padspan/devices/car/area"]
    assert json.loads(sent["padspan/devices/keys/state"])["room"] == "" and sent["padspan/devices/keys/area"] == "unknown"


# ── the setting, the report, the words ───────────────────────────────────────

def test_the_choice_is_off_by_default_and_a_yes_or_no():
    """What settings_set does with it is held in tests/golden/settings (golden_settings.VALUES), and that only an
    admin may change it with Enhanced security on in test_enhanced_security.py."""
    assert DEFAULT_SETTINGS["positioning_parked_outside"] is False
    src = (ROOT / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("positioning_parked_outside"): bool,' in src
    assert re.search(r'for _pk in \("positioning_stay_put", "positioning_floor_choice", "positioning_signal_map",[^)]*'
                     r'"positioning_parked_outside"[^)]*\):', src)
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
    assert "on in 1 installs, 0 with things chosen" in lines[0] and any(ln.split()[:2] == ["area", "3"] for ln in lines[1:])
    lines = summ.parked_outside_section({"a": {"features": {"parked_outside": True}, "env": {"parked_things": 2}}}, [])
    assert "on in 1 installs, 1 with things chosen" in lines[0]
    ib = (ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    for word in ('"parked_outside:area":', '"parked_outside:no_room":', "parked_outside: ", "parked_things: "):
        assert word in ib, word


def test_the_report_says_how_many_things_are_chosen_only_while_on():
    """env.parked_things: a count, never which; left out with the switch off or nothing chosen, so such a house sends
    the report it always did."""
    from tests.test_telemetry import _hass as _t_hass
    hass = _t_hass()
    st = hass.data[DOMAIN][DATA_SETTINGS]
    base = dict(st.data or {})
    for settings, want in (({}, None), ({"parked_things": {CAR: ""}}, None), (ON, None),
                           ({**ON, "parked_things": {CAR: "", "Bike's tag": "ps_0123456789ab"}}, 2)):
        st.data = {**base, **settings}
        env = T.build_payload(hass)["env"]
        assert env.get("parked_things") == want, settings
        assert "Bike" not in json.dumps(T.build_payload(hass))


def test_the_settings_page_says_it_in_plain_words_in_every_language():
    www = ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    src = (www / "views" / "settings.js").read_text(encoding="utf-8")
    assert '["positioning_parked_outside", t("Parked things outside show as Outside"),' in src
    assert "robot" not in src[src.index('["positioning_parked_outside"'):src.index("    ];", src.index('["positioning_parked_outside"'))]
    for lang in ("de", "fr", "nl"):
        words = json.loads((www / "i18n" / lang / "tracking2.json").read_text(encoding="utf-8"))
        outside = json.loads((www / "i18n" / lang / "devices.json").read_text(encoding="utf-8"))["Outside"]
        # The switch says the word the panel then shows for it.
        assert outside in words["Parked things outside show as Outside"], lang
    row = src[src.index('["positioning_parked_outside"'):src.index("    ];", src.index('["positioning_parked_outside"'))]
    assert "A thing you choose below" in row and "with none chosen nothing changes" in row and "your outdoor area" in row
    assert "PARKED.parkedList(" in row
    # The list's own words, in a group of their own (tracking3), in every language.
    js = (www / "views" / "parked_things.js").read_text(encoding="utf-8")
    asked = set(re.findall(r'(?<![\w.$])t\("((?:[^"\\]|\\.)*)"', js))
    assert "Your parked things" in asked and len(asked) >= 8
    for lang in ("de", "fr", "nl"):
        words = json.loads((www / "i18n" / lang / "tracking3.json").read_text(encoding="utf-8"))
        assert asked <= set(words), (lang, asked - set(words))
        outside = json.loads((www / "i18n" / lang / "devices.json").read_text(encoding="utf-8"))["Outside"]
        assert outside in words["None chosen yet. Until you choose one, nothing is shown as Outside."], lang
    assert not [w for w in asked if "robot" in w or "\u2014" in w]       # the robovac; no em dashes


def test_the_mark_goes_with_a_name_following_a_new_address():
    """label_follow shows a followed name on its current address's row: the parked mark is one of what it carries."""
    assert "parked_outside" in LF._LIVE_FIELDS


def test_the_panels_list_runs():
    """tests/js/parked_things.mjs runs views/parked_things.js: the chosen things with Remove, the suggestions with
    Add, any other of the house's devices from a select, each saving the whole map; with none chosen it says nothing
    moves, and a failed read says so."""
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "tests" / "js" / "parked_things.mjs"), str(ROOT)], capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in r.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, r.stderr[-3000:]
    ran = json.loads(lines[-1])
    assert len(ran) == 10 and all(v["ok"] for v in ran.values()), {k: v for k, v in ran.items() if not v["ok"]}
