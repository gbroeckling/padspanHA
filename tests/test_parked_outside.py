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
tag no person is linked to, never a guest's tag or a robovac's own, and only
one that comes and goes (back from away, and not settled inside since, heard
well for longer than the coverage window: a car that drove in; one settled
inside since, or never away, is shielded where it is, not parked): to the house's outdoor area, or to no room in a house with none, where the area
sensor, the tracker, MQTT, the history and the alerts say "Outside". Off, and
for anything else, it is all as it was.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.padspan_ha import label_follow as LF
from custom_components.padspan_ha import presence_coordinator as pc
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.guest_tags import DATA_GUESTS
from custom_components.padspan_ha import presence_rules as PR
from custom_components.padspan_ha.presence_rules import may_be_parked, outside_area, room_or_outside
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
        self.sensor_reads = 0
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

        self.persons_fail = False

        def _all(domain=None):
            if domain == "sensor":
                self.sensor_reads += 1
            if domain == "person" and self.persons_fail:
                raise RuntimeError("states not ready")
            return list(persons) if domain == "person" else list(sensors) if domain == "sensor" else []
        hass.states.async_all.side_effect = _all
        hass.states.get.side_effect = lambda eid: states.get(eid)
        self.bumped: list[tuple[str, int]] = []
        # The room changes the poll hands on (to Follow's alerts, the history and the tag events).
        self.changes: list[tuple] = []

        async def _alerts(now, result, *a, **k):
            self.changes += [tuple(c) for c in self.coord._pending_room_changes]
        self.coord._process_room_alerts = _alerts

    def poll(self, readings: dict[str, float], times: int = 1, *, room: str = "Lounge", away: bool = False) -> dict:
        """`away`: every device is gone (unheard an hour) on these polls."""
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
        """Every device gone an hour, then back and heard so `times` polls: a car that drove in."""
        self.poll(readings, 3, away=True)
        return self.poll(readings, times)


# ── what it moves, and where to ──────────────────────────────────────────────

def test_a_parked_thing_is_in_the_houses_outside_area():
    house = _House(ON)
    house.poll(STRONG, 10)
    out = house.came_back()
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
    """The same polls with the choice on and off: the device's result, room and votes alike every time, also after
    it came back from away."""
    on, off = _House(ON, **house), _House(**house)
    for readings, n, away in ((FAINT, 20, False), (STRONG, 10, False), (FAINT, 30, False), (FAINT, 3, True),
                              (FAINT, 30, False)):
        got_on, got_off = on.poll(readings, n, away=away), off.poll(readings, n, away=away)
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
    assert house.came_back()[BEACON]["room"] == "Outside"


def test_a_tag_only_ever_faint_is_shielded_not_parked_and_stays_as_before():
    """A tag heard only faintly since PadSpan first heard it (in a metal cabinet, a freezer, under a bed) has not
    come and gone: its outside verdict is its spot, not a move, and it is placed exactly as with the choice off."""
    on, off = _House(ON), _House()
    got_on, got_off = on.poll(FAINT, 30), off.poll(FAINT, 30)
    assert got_on[CAR] == got_off[CAR] and got_on[CAR]["room"] == "Lounge" and got_on[CAR]["outside"] is True
    assert CAR in on.coord._parked_things and CAR not in on.coord._comes_and_goes and CAR not in on.coord._parked_now


def test_a_tag_heard_well_inside_then_shielded_stays_as_before():
    """A dog's collar tag in a crate, a RuuviTag put in the freezer, a bag tag in a metal cabinet: heard well inside,
    then only faintly, never away. Faint is its spot, not a move: placed exactly as with the choice off."""
    on, off = _House(ON), _House()
    for readings, n in ((STRONG, 10), (FAINT, 30)):
        got_on, got_off = on.poll(readings, n), off.poll(readings, n)
    assert got_on[CAR] == got_off[CAR] and got_on[CAR]["room"] == "Lounge" and got_on[CAR]["outside"] is True
    assert CAR in on.coord._parked_things and CAR not in on.coord._comes_and_goes and CAR not in on.coord._parked_now


def test_a_tag_that_came_back_from_away_and_stays_faint_is_parked():
    """A car that drove in and stayed on the driveway: back from away, and not settled inside since."""
    came = _House(ON)
    came.poll(FAINT, 30)                                        # only ever faint: stays
    came.poll(FAINT, 3, away=True)                              # gone an hour
    assert CAR not in came.coord._prev_present
    out = came.poll(FAINT, 25)                                  # back, faint: it arrived, and is parked
    assert CAR in came.coord._comes_and_goes and out[CAR]["room"] == "Outside"


def test_a_car_that_drove_in_past_the_garage_and_stayed_in_the_driveway_is_parked():
    """The owner's car, its shape (values made up): in the garage, gone an hour, heard well by the garage's receiver
    for a moment on the way in, then in the driveway heard only faintly. Passing a receiver is not settling inside:
    it is Outside once the outside verdict is in. Driven into the garage instead, it is heard well for as long as it
    is there: settled inside, a faint spell after that is a shielded spot, and it stays."""
    house = _House(ON)
    house.poll(STRONG, 20)                                      # in the garage
    house.poll(FAINT, 3, away=True)                             # gone an hour
    house.poll(MID)                                             # back: heard at the floor
    house.poll(PASSING, 2)                                      # past the garage's receiver
    out = house.poll(FAINT, 30)                                 # in the driveway
    assert CAR in house.coord._comes_and_goes and out[CAR]["room"] == "Outside"
    house.poll(FAINT, 3, away=True)                             # off again, and back into the garage
    house.poll(MID)
    house.poll(STRONG, 20)
    assert CAR not in house.coord._comes_and_goes and CAR not in house.coord._settling
    out = house.poll(FAINT, 30)
    assert out[CAR]["room"] == "Lounge" and CAR not in house.coord._parked_now


def test_the_robovacs_tag_stays_without_a_special_case():
    """A robovac's tag with nothing saying whose it is (no Beacon program): back from away, heard well while it
    cleans, then docked under a bed and heard only faintly. Settled inside since it came back: it stays where it is."""
    on, off = _House(ON), _House()
    on.came_back(2)
    assert CAR in on.coord._comes_and_goes
    on.poll(STRONG, 10)                                         # cleaning
    assert CAR not in on.coord._comes_and_goes
    off.came_back(2)
    off.poll(STRONG, 10)
    got_on, got_off = on.poll(FAINT, 30), off.poll(FAINT, 30)    # docked
    assert got_on[CAR]["room"] == got_off[CAR]["room"] == "Lounge" and got_on[CAR]["outside"] is True
    assert CAR not in on.coord._parked_now


def test_a_tag_lent_to_a_guest_is_placed_exactly_as_with_the_choice_off():
    """A visitor asleep in a bedroom at the edge of the house is heard as faintly as a car: never moved Outside."""
    _same_with_it_off(CAR, guest=True)


def test_the_robovacs_own_tag_is_placed_exactly_as_with_the_choice_off():
    """Its Beacon program scores where PadSpan puts the robovac's tag: the choice never moves it, also when the docked
    tag went unheard past the away timeout and is heard faintly again."""
    _same_with_it_off(CAR, robovac=True)


def test_one_device_that_cannot_be_read_leaves_the_others_moved():
    house = _House(ON)
    house.poll(FAINT, 2)
    real = PR.is_carried

    def _carried(hass, obj, data=None, own=None, persons=None):
        if obj.get("key") == BEACON:
            raise ValueError("an odd object")
        return real(hass, obj, data, own, persons)
    with patch.object(PR, "is_carried", _carried), \
            patch.object(pc.ar, "async_get", lambda _hass: SimpleNamespace(async_list_areas=lambda: WITH_OUTSIDE)):
        house.coord._parked_ok = {}
        room, things = house.coord._parked_outside_inputs(
            [ble_object(CAR, CAR_ADDR, manufacturer_data=TILE), {"key": BEACON, "kind": "ibeacon"}], {})
    assert room == "Outside" and things == {CAR}
    assert BEACON not in house.coord._parked_ok                 # not kept: judged again next poll


def test_what_could_not_be_read_is_never_kept_as_an_answer():
    """Guests not read yet, or Home Assistant's people not there to read: "not a guest" and "nobody carries it"
    would be guesses. Nothing is judged, and the next poll tries again."""
    house = _House(ON, guest=True)
    store = house.coord.hass.data[DOMAIN][DATA_GUESTS]
    house.coord.hass.data[DOMAIN][DATA_GUESTS] = SimpleNamespace(loaded=False, tags=store.tags)
    house.came_back()
    assert CAR not in house.coord._parked_ok and CAR not in house.coord._parked_now
    house.coord.hass.data[DOMAIN][DATA_GUESTS] = store           # read now: the car is a guest tag
    house.poll(FAINT, 2)
    assert house.coord._parked_ok[CAR] is False and house.coord._parked_ok[KEYS] is True
    other = _House(ON)
    other.persons_fail = True
    other.came_back()
    assert not other.coord._parked_ok and CAR not in other.coord._parked_now
    other.persons_fail = False
    other.poll(FAINT, 2)
    assert other.coord._parked_ok[CAR] is True and CAR in other.coord._parked_now


def test_a_failed_read_at_the_ten_minute_rejudge_keeps_the_answers():
    """Every 10 minutes the answers are made again. A read that fails then keeps the old ones until one does: dropped
    first, every parked thing went back in for a poll (Outside, the lounge, Outside)."""
    house = _House(ON)
    house.came_back()
    assert CAR in house.coord._parked_now and house.coord._confirmed_room[CAR] == "Outside"
    house.persons_fail = True
    with patch.object(pc, "_PARKED_REJUDGE_S", 0.0):
        for _ in range(3):
            house.poll(FAINT)
            assert house.coord._parked_ok[CAR] is True and CAR in house.coord._parked_now
            assert house.coord._confirmed_room[CAR] == "Outside"
        house.persons_fail = False
        house.coord.hass.states.async_all.side_effect = lambda domain=None: (
            [_person("Sam", ["device_tracker.car"])] if domain == "person" else [])
        house.coord.hass.states.get.side_effect = lambda eid: _state(user_label="Car") if eid == "device_tracker.car" else None
        house.poll(FAINT)                                       # read: judged anew, and now a person carries it
    assert house.coord._parked_ok[CAR] is False and CAR not in house.coord._parked_now


def test_what_it_is_is_worked_out_once_while_it_stays_outside():
    """Who carries it and whether a phone's app sends it are read from Home Assistant once a stay, not every poll."""
    house = _House(ON)
    house.poll(FAINT, 25)
    assert house.coord._parked_ok.get(BEACON) is True and house.sensor_reads == 1
    house.poll(STRONG, 20)                                      # back in: forgotten
    assert BEACON not in house.coord._parked_ok
    house.poll(FAINT, 30)
    assert house.sensor_reads == 2
    with patch.object(pc, "_PARKED_REJUDGE_S", 0.0):          # every 10 minutes it is all worked out again
        house.poll(FAINT, 3)
    assert house.sensor_reads == 5


def test_turned_off_the_marks_go_so_turned_on_again_nothing_moves_on_an_old_one():
    house = _House(ON)
    house.came_back()
    assert CAR in house.coord._comes_and_goes and CAR in house.coord._parked_now
    settings = house.coord.hass.data[DOMAIN][DATA_SETTINGS].data
    settings["positioning_parked_outside"] = False
    house.poll(STRONG, 2)
    assert not house.coord._comes_and_goes and not house.coord._settling
    settings["positioning_parked_outside"] = True               # on again, the car never away since: it stays
    out = house.poll(FAINT, 30)
    assert out[CAR]["room"] == "Lounge" and CAR not in house.coord._parked_now


def test_a_house_with_no_outside_area_has_it_in_no_room_and_its_entities_say_outside():
    house = _House(ON, areas=INDOORS + [_area("shed", "Shed", "outside")])   # a named place outside is not "Outside"
    house.poll(STRONG, 10)
    out = house.came_back()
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
    house = _House(ON, areas=INDOORS)
    house.came_back(10, MID)                                    # drove in: placed in the lounge, not heard well
    house.poll(FAINT, 30)
    house.poll(STRONG, 20)
    assert [c for c in house.changes if c[0] == CAR] == [(CAR, None, "Lounge"), (CAR, "Lounge", "Outside"),
                                                       (CAR, "Outside", "Lounge")]
    assert CAR not in house.coord._room_before_gap and not house.coord._parked_out   # nothing held on show


def test_back_inside_the_room_vote_is_as_ever():
    for areas in (WITH_OUTSIDE, INDOORS):
        house = _House(ON, areas=areas)
        house.poll(STRONG, 10)
        assert house.came_back()[CAR]["room"] in ("Outside", "")
        out = house.poll(STRONG, 20)
        assert not out[CAR].get("outside")
        assert out[CAR]["room"] == "Lounge", areas
        assert CAR not in house.coord._parked_now


def test_only_after_one_poll_outside_and_never_a_pinned_thing():
    """Who carries it is read on the event loop before the poll, of the devices outside at the last one: the first
    poll outside is the vote's as before."""
    house = _House(ON)
    house.poll(FAINT, 3, away=True)
    for _ in range(40):
        house.poll(FAINT, 1)
        if house.coord._outside_by_cov.get(CAR):
            break
    assert house.coord._outside_by_cov[CAR] is True
    assert CAR not in house.coord._parked_things and CAR not in house.coord._parked_now
    house.poll(FAINT, 1)
    assert CAR in house.coord._parked_now
    with patch.object(pc.ar, "async_get", lambda _hass: SimpleNamespace(async_list_areas=lambda: WITH_OUTSIDE)):
        room, things = house.coord._parked_outside_inputs([ble_object(CAR, CAR_ADDR, manufacturer_data=TILE)], {CAR: {}})
    assert room == "Outside" and things == set()


def test_counted_once_each_time_its_room_becomes_outside():
    """When the room shown changes to Outside, once a move: not on the polls the vote is still out, and not for a
    first placement."""
    for areas, word in ((WITH_OUTSIDE, "parked_outside:area"), (INDOORS, "parked_outside:no_room")):
        house = _House(ON, areas=areas, carried=True, app_beacon=True)   # the car alone: the keys carried, the rest phones'
        house.poll(STRONG, 10)
        house.came_back(10, MID)                                # drove in: placed in the lounge, not heard well
        assert house.coord._confirmed_room[CAR] == "Lounge" and CAR in house.coord._comes_and_goes
        house.poll(FAINT, 3)
        assert not [b for b in house.bumped if b[0].startswith("parked_outside:")]
        house.poll(FAINT, 27)
        house.poll(STRONG, 20)
        house.came_back(10, MID)
        house.poll(FAINT, 30)
        assert [b for b in house.bumped if b[0].startswith("parked_outside:")] == [(word, 1)] * 2, areas
    first = _House(ON, carried=True, app_beacon=True)
    first.poll(FAINT, 30, away=True)
    first.poll(FAINT, 30)                                       # first placed back from away: Outside, not a move
    assert first.coord._confirmed_room[CAR] == "Outside"
    assert not [b for b in first.bumped if b[0].startswith("parked_outside:")]


# ── the rules it reads ───────────────────────────────────────────────────────

def test_one_rule_a_steady_signal_carried_by_nobody_placed_by_nothing_else():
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
        assert may_be_parked(hass, {**obj, "user_label": "Car"}), obj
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
        assert not may_be_parked(hass, {**obj, "user_label": "Car"}), obj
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
        assert not may_be_parked(hass, beacon, phone_beacons=sent)
        assert may_be_parked(hass, {**beacon, "ibeacon_minor": 3}, phone_beacons=sent)   # the tracker's: a tag
    assert _sent(tracker) == set()
    # (b) carried by nobody: a person (People's trackers), or a visitor it is lent to (Guests).
    tile = {"key": CAR, "kind": "ble", "address": CAR_ADDR, "manufacturer_data": TILE, "user_label": "Keys"}
    assert not may_be_parked(_hass(persons=[_person("Sam", ["device_tracker.keys"])],
                                   states={"device_tracker.keys": _state(user_label="Keys")}), tile)
    assert not may_be_parked(hass, tile, guests={CAR})
    # (c) placed by nothing else: a robovac's own beacon tag, by its address or one of them.
    assert not may_be_parked(hass, tile, placed_by_others={CAR_ADDR})
    assert not may_be_parked(hass, {**tile, "key": BEACON, "kind": "ibeacon", "address": BEACON,
                                    "all_addresses": [CAR_ADDR.lower()]}, placed_by_others={CAR_ADDR})
    assert may_be_parked(hass, tile, guests={KEYS}, placed_by_others={KEYS_ADDR})
    # The safety net, after all three: a steady kind named as a phone or a worn thing.
    for name in ("Pixel 8", "Galaxy Watch", "Earbuds", "My iPhone", "Work phone", "Fitness band"):
        assert not may_be_parked(hass, {"kind": "ibeacon", "user_label": name}), name
    assert not may_be_parked(hass, None)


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
        outside = json.loads((www / "i18n" / lang / "devices.json").read_text(encoding="utf-8"))["Outside"]
        # The switch says the word the panel then shows for it.
        assert outside in words["Parked things outside show as Outside"], lang
    row = src[src.index('["positioning_parked_outside"'):src.index("    ];", src.index('["positioning_parked_outside"'))]
    assert "not linked to a person in Home Assistant" in row and "your outdoor area" in row and "called Outside" not in row


def test_the_mark_goes_with_a_name_following_a_new_address():
    """label_follow shows a followed name on its current address's row: the parked mark is one of what it carries."""
    assert "parked_outside" in LF._LIVE_FIELDS
