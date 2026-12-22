# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Closed doors are walls (closed_doors_are_walls, room_graph.walkable / door_sensors / closed_doors, the room vote's
presence_coordinator._room_link): a door whose sensor has read shut for the owner's delay is no way through while it
stays shut, so a move whose only way is that door is "far" (every vote in the window) and nothing more. Off, or with the
rooms' connections off, everything is as it was. Polls are 5 s apart (tests/test_room_connections_vote.py)."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import room_connections as rc
from custom_components.padspan_ha import room_graph as rg
from custom_components.padspan_ha.const import DATA_MODEL, DATA_SETTINGS, DOMAIN
from tests import test_room_connections_vote as V
from tests.test_room_graph import OPENINGS, _house

EID = "binary_sensor.pantry_door"
# Kitchen | Pantry through one door drawn on the map's wall w1, with its contact sensor; the hall's doors as before.
DOOR = {**V._lk("Kitchen", "Pantry", "door"), "from": "wall:w1"}
LINKS = V.DOORS + [DOOR]
WALL = {"id": "w1", "name": "Pantry door", "floor_id": "g", "points_m": [[2.5, -1], [2.5, 1]], "material": "stud",
        "linked_entity_id": EID}


def _state(state, ago_s, **attrs):
    return SimpleNamespace(state=state, attributes=attrs, last_changed=datetime.now(timezone.utc) - timedelta(seconds=ago_s))


def _coord(on=True, rooms_on=True, links=LINKS, states=None, delay=None, wall=WALL):
    c = V._coord(on=rooms_on, links=links)
    st = c.hass.data[DOMAIN][DATA_SETTINGS]
    st.data["closed_doors_are_walls"] = on
    if delay is not None:
        st.data["closed_doors_delay_s"] = delay
    c.hass.data[DOMAIN][DATA_MODEL].rf_barriers_m = lambda: [dict(wall)]
    states = {EID: _state("off", 3600)} if states is None else states
    c.hass.states.get = lambda eid: states.get(eid)
    return c


SHUT_LONG = {EID: _state("off", 3600)}
OPEN = {EID: _state("on", 3600)}


# ── the predicate ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_walkable_predicate():
    assert rg.walkable("door", "d1") and rg.walkable("door", "d1", {"d2": 1.0})
    assert not rg.walkable("door", "d1", {"d1": 1.0})
    assert not rg.walkable("loft", "l1")
    for k in ("opening", "passage", "stairs", "exterior", "divider"):
        assert rg.walkable(k, "d1", {"d1": 1.0}), k            # only a door shuts


def _graph(links, touching=False):
    geo = {"Kitchen": V._sq(0, 0, "g"), "Pantry": V._sq(2.0 if touching else 5.0, 0, "g"), "Hall": V._sq(2.5, 3.0, "g")}
    return rg.Graph(links, {"Kitchen": (0, 0), "Pantry": (5, 0), "Hall": (2.5, 3)}, geo)


@pytest.mark.parametrize("touching", [False, True])
def test_a_pair_whose_only_way_is_a_shut_door_goes_from_near_to_far(touching):
    g = _graph(LINKS, touching)
    assert g.level("Kitchen", "Pantry") == "near"
    assert g.level("Kitchen", "Pantry", shut={DOOR["id"]: 1.0}) == "far"       # two rooms wall to wall too
    assert g.level("Kitchen", "Pantry", shut={"rc_other": 1.0}) == "near"
    assert g.level("Kitchen", "Hall", shut={DOOR["id"]: 1.0}) == "near"        # only the pair the door joins
    assert g.shut_between("Kitchen", "Pantry", {DOOR["id"]: 1.0}) == [DOOR["id"]]


def test_another_walkable_way_keeps_the_pair_near():
    shut = {DOOR["id"]: 1.0}
    g = _graph(LINKS + [V._lk("Kitchen", "Pantry", "opening")])
    assert g.level("Kitchen", "Pantry", shut=shut) == "near"
    g = _graph(LINKS + [V._lk("Kitchen", "Pantry", "divider")])
    assert g.level("Kitchen", "Pantry") == "near" and g.level("Kitchen", "Pantry", shut=shut) == "divider"
    assert g.shared_doors(shut) and not _graph(LINKS).shared_doors(shut)
    two = {**V._lk("Pantry", "Kitchen", "door"), "id": "rc_second"}
    g = _graph(LINKS + [two])
    assert g.level("Kitchen", "Pantry", shut=shut) == "near"
    assert g.level("Kitchen", "Pantry", shut={**shut, "rc_second": 1.0}) == "far"


def test_a_loft_between_them_still_says_see():
    g = _graph(LINKS + [V._lk("Kitchen", "Pantry", "loft")])
    assert g.level("Kitchen", "Pantry", shut={DOOR["id"]: 1.0}) == "see"


# ── which sensor a door is ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_door_is_tied_to_its_sensor_by_what_it_was_derived_from():
    walls = [WALL, {"id": "w2", "name": "Back door", "floor_id": "g", "points_m": [[0, 0], [0, 1]]},
             {"id": "w3", "name": "Side door", "linked_entity_id": "binary_sensor.side", "invert_state": True}]
    links = [DOOR,
             {**V._lk("Kitchen", "Hall", "door"), "id": "rc_nosensor", "from": "wall:w2"},
             {**V._lk("Kitchen", "Hall", "door"), "id": "rc_override", "from": "wall:w2"},
             {**V._lk("Pantry", "Hall", "door"), "id": "rc_hand", "source": "owner"},
             {**V._lk("Pantry", "Hall", "opening"), "id": "rc_doorway", "from": "wall:w1"},
             {**V._lk("Pantry", "Hall", "door"), "id": "rc_off", "from": "wall:w1", "enabled": False},
             {**V._lk("Hall", "Kitchen", "door"), "id": "rc_inv", "from": "wall:w3"}]
    got = rg.door_sensors(links, walls, {"w2": {"link": "cover.garage"}})
    assert got == {DOOR["id"]: (EID, False), "rc_nosensor": ("cover.garage", False), "rc_override": ("cover.garage", False),
                   "rc_inv": ("binary_sensor.side", True)}


def test_a_live_aboard_door_follows_its_link_read_as_the_map_reads_that_sensor():
    openings = copy.deepcopy(OPENINGS)
    openings["door_00000001"]["link"] = "binary_sensor.side"
    links = rg.derive(_house(), openings=openings)
    door = next(lk for lk in links if lk["from"] == "opening:door_00000001")
    assert door["kind"] == "door"
    plain = rg.door_sensors(links, [], openings)
    assert plain == {door["id"]: ("binary_sensor.side", False)}
    inv = rg.door_sensors(links, [{"id": "w3", "linked_entity_id": "binary_sensor.side", "invert_state": True}], openings)
    assert inv == {door["id"]: ("binary_sensor.side", True)}


# ── when it reads shut ──────────────────────────────────────────────────────────────────────────────────────────────

def _read(table):
    return lambda eid: table.get(eid)


def test_the_delay_counts_from_the_states_last_change():
    sensors = {"d": (EID, False)}
    assert rg.closed_doors(sensors, _read({EID: ("off", None, 1000.0)}), 1059.0, 60.0) == {}
    assert rg.closed_doors(sensors, _read({EID: ("off", None, 1000.0)}), 1060.0, 60.0) == {"d": 1000.0}
    assert rg.closed_doors(sensors, _read({EID: ("off", None, 1000.0)}), 1010.0, 10.0) == {"d": 1000.0}
    assert rg.closed_doors(sensors, _read({EID: ("on", None, 0.0)}), 1e9, 60.0) == {}           # open


@pytest.mark.parametrize("state", ["unavailable", "unknown", "locked", None, "jammed"])
def test_a_sensor_that_reads_neither_leaves_the_door_walkable(state):
    sensors = {"d": (EID, False), "e": ("lock.front", False)}
    assert rg.closed_doors(sensors, _read({EID: (state, None, 0.0), "lock.front": ("locked", None, 0.0)}), 1e9, 10.0) == {}
    assert rg.closed_doors(sensors, _read({}), 1e9, 10.0) == {}                                # no such entity


@pytest.mark.parametrize("eid,inverted,state,pos,shut", [
    ("binary_sensor.d", True, "on", None, True),          # Invert: "on" is shut
    ("binary_sensor.d", True, "off", None, False),
    ("binary_sensor.d", False, "off", None, True),
    ("cover.garage", False, "closed", 0, True),
    ("cover.garage", True, "closed", 0, True),            # a cover reports its own position: never flipped
    ("cover.garage", False, "closed", None, True),
    ("cover.garage", False, "open", 0, True),             # its position says shut
    ("cover.garage", False, "closed", 30, False),         # part of it open
    ("cover.garage", False, "closing", 0, False),         # moving: open
    ("cover.garage", False, "unavailable", None, False),
])
def test_invert_and_covers_are_read_through_opening_open(eid, inverted, state, pos, shut):
    got = rg.closed_doors({"d": (eid, inverted)}, _read({eid: (state, pos, 0.0)}), 1e9, 10.0)
    assert bool(got) is shut


def test_the_owners_delay_is_kept_10_to_600():
    assert rc.closed_delay_s({}) == 60.0
    assert rc.closed_delay_s({"closed_doors_delay_s": 1}) == 10.0
    assert rc.closed_delay_s({"closed_doors_delay_s": 9999}) == 600.0
    assert rc.closed_delay_s({"closed_doors_delay_s": "x"}) == 60.0
    assert rc.closed_delay_s({"closed_doors_delay_s": 120}) == 120.0


# ── in the room vote ────────────────────────────────────────────────────────────────────────────────────────────────

def test_in_the_vote_a_shut_door_is_far_and_an_open_one_near():
    assert _coord(states=SHUT_LONG)._room_link("Kitchen", "Pantry", 999.0) == "far"
    assert _coord(states=OPEN)._room_link("Kitchen", "Pantry", 999.0) == "near"
    assert _coord(states={EID: _state("off", 30)})._room_link("Kitchen", "Pantry", 999.0) == "near"       # not yet 60 s
    assert _coord(states={EID: _state("off", 30)}, delay=20)._room_link("Kitchen", "Pantry", 999.0) == "far"
    assert _coord(states={EID: _state("unavailable", 3600)})._room_link("Kitchen", "Pantry", 999.0) == "near"
    assert _coord(states={})._room_link("Kitchen", "Pantry", 999.0) == "near"


def _trace(c, polls=30):
    """The rooms shown over a settled stay in the kitchen and a walk to the pantry."""
    w = V._Walk(c)
    return [w.poll(V.AT_KITCHEN) for _ in range(40)] + [w.poll(V.AT_PANTRY) for _ in range(polls)]


@pytest.mark.parametrize("on,rooms_on", [(False, True), (True, False), (False, False)])
def test_off_is_unchanged_and_never_reads_a_door(on, rooms_on, monkeypatch):
    # Stubbed: the hook on, with no door it could read (door_sensors finds none), the door itself shut.
    with monkeypatch.context() as m:
        m.setattr(rc, "door_sensors", lambda *a, **k: {})
        stubbed = _trace(_coord(on=True, rooms_on=rooms_on, states=SHUT_LONG))
    called = []
    for name in ("door_sensors", "closed_doors"):
        real = getattr(rc, name)
        monkeypatch.setattr(rc, name, lambda *a, _real=real, **k: called.append(1) or _real(*a, **k))
    c = _coord(on=on, rooms_on=rooms_on, states=SHUT_LONG)
    assert _trace(c) == stubbed and called == []
    assert c._door_did == [] and c._door_turned == {}
    if rooms_on:                                                  # the graph in use, and the door is far when on
        assert "Pantry" in stubbed and _trace(_coord(states=SHUT_LONG)) != stubbed


def test_off_the_graph_reads_exactly_as_before():
    g = _graph(LINKS)
    for a in ("Kitchen", "Pantry", "Hall"):
        for b in ("Kitchen", "Pantry", "Hall"):
            for s in (None, 0.1, 999.0):
                assert g.level(a, b, seconds=s) == g.level(a, b, seconds=s, shut={}) == g.level(a, b, seconds=s, shut=())


def test_steady_evidence_moves_a_person_through_a_shut_door_within_the_far_rules_time():
    shut, opened = V._move(_coord(states=SHUT_LONG)), V._move(_coord(states=OPEN))
    # The far rule's time: the same move where the graph has no way between the two rooms at all (through the hall).
    far = V._move(_coord(links=V.DOORS, states={}))
    assert opened < shut == far <= 20
    c = _coord(states=SHUT_LONG)
    V._move(c)
    assert c._confirmed_room["dev"] == "Pantry"                  # nobody is trapped


# ── the report ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _reported(monkeypatch):
    import custom_components.padspan_ha.telemetry as T
    from custom_components.padspan_ha import vacuum_import as vi
    got = []
    monkeypatch.setattr(T, "bump", lambda _h, name, n=1: got.append((name, n)))
    monkeypatch.setattr(vi, "count_event_daily", lambda _h, name: got.append((name, "day")))
    return got


def test_a_turned_move_is_counted_once_per_device_door_and_closing(monkeypatch):
    got = _reported(monkeypatch)
    states = dict(SHUT_LONG)
    c = _coord(states=states)
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    for _ in range(3):
        assert c._room_link("Kitchen", "Pantry", 999.0, "dev") == "far"
        assert c._room_link("Kitchen", "Pantry", 999.0, "other") == "far"
        c._count_room_links()
    assert [g for g in got if g[0] == "closed_doors:held"] == [("closed_doors:held", 2)]
    states[EID] = _state("off", 120)                                                # opened and shut again
    c._room_link("Kitchen", "Pantry", 999.0, "dev")
    c._count_room_links()
    assert [g for g in got if g[0] == "closed_doors:held"] == [("closed_doors:held", 2), ("closed_doors:held", 1)]
    assert set(c._door_turned) == {"dev"}                        # the other device's closing is over
    c._evict_object("dev")
    assert c._door_turned == {}


def test_a_move_far_anyway_or_a_stranger_is_not_counted(monkeypatch):
    got = _reported(monkeypatch)
    c = _coord(states=SHUT_LONG)
    monkeypatch.setattr(c, "is_identified_object", lambda key: key == "dev")
    c._room_link("Kitchen", "Hall", 999.0, "dev")                 # through another door: near
    c._room_link("Kitchen", "Pantry", 999.0, "stranger")
    c._count_room_links()
    assert got == []


def test_a_door_with_another_way_beside_it_is_a_daily_word(monkeypatch):
    got = _reported(monkeypatch)
    c = _coord(links=LINKS + [V._lk("Kitchen", "Pantry", "opening")])
    assert c._room_link("Kitchen", "Pantry", 999.0, "dev") == "near"
    c._count_room_links()
    assert got == [("closed_doors:not_alone", "day")]
    got.clear()
    c = _coord()
    c._room_link("Kitchen", "Pantry", 999.0)
    c._count_room_links()
    assert ("closed_doors:not_alone", "day") not in got
