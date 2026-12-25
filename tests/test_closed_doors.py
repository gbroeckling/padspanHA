# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Closed doors are walls (closed_doors_are_walls, room_graph.walkable / door_sensors / closed_doors, the room vote's
presence_coordinator._room_link): a door whose sensor has read shut for the owner's delay is no way through while it
stays shut, so a move whose only way is that door is "far" (every vote in the window) and nothing more. Off, or with the
rooms' connections off, everything is as it was. Polls are 5 s apart (tests/test_room_connections_vote.py)."""

from __future__ import annotations

import copy
import time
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


def _coord(on=True, rooms_on=True, links=LINKS, reads=None, delay=None, wall=WALL, rcd=None):
    """reads: {entity id: (open, unflipped; seconds since that reading began)}, as the walls' resolver confirmed them
    (a door contact sensor)."""
    c = V._coord(on=rooms_on, links=links)
    st = c.hass.data[DOMAIN][DATA_SETTINGS]
    st.data["closed_doors_are_walls"] = on
    if delay is not None:
        st.data["closed_doors_delay_s"] = delay
    if rcd is not None:
        st.data["room_change_delay_s"] = rcd
    c.hass.data[DOMAIN][DATA_MODEL].rf_barriers_m = lambda: [dict(wall)]
    reads = SHUT_LONG if reads is None else reads
    c._door_read = {e: (r, time.time() - ago, "door") for e, (r, ago) in reads.items()}
    c.hass.states.get = lambda eid: pytest.fail(f"read {eid} again: the walls' confirmed reading is the one used")
    return c


SHUT_LONG = {EID: (False, 3600)}
OPEN = {EID: (True, 3600)}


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
             {**V._lk("Pantry", "Hall", "door"), "id": "rc_hand", "source": "owner"},
             {**V._lk("Pantry", "Hall", "opening"), "id": "rc_doorway", "from": "wall:w1"},
             {**V._lk("Pantry", "Hall", "door"), "id": "rc_off", "from": "wall:w1", "enabled": False},
             {**V._lk("Hall", "Kitchen", "door"), "id": "rc_inv", "from": "wall:w3"}]
    # The 3D view's own link on a wall with no sensor is no reading the walls take: that door stays untied.
    got = rg.door_sensors(links, walls, {"w2": {"link": "cover.garage"}})
    assert got == {DOOR["id"]: (EID, False), "rc_inv": ("binary_sensor.side", True)}


def test_a_live_aboard_door_follows_its_link_and_no_invert_is_guessed_for_it():
    openings = copy.deepcopy(OPENINGS)
    openings["door_00000001"]["link"] = "binary_sensor.side"
    links = rg.derive(_house(), openings=openings)
    door = next(lk for lk in links if lk["from"] == "opening:door_00000001")
    assert door["kind"] == "door"
    assert rg.door_sensors(links, [], openings) == {door["id"]: ("binary_sensor.side", False)}
    backwards = [{"id": "w3", "linked_entity_id": "binary_sensor.side", "invert_state": True}]
    assert rg.door_sensors(links, backwards, openings) == {}             # the walls read it backwards: not guessed
    openings["door_00000001"]["link"] = "cover.garage"                   # a cover is never flipped
    assert rg.door_sensors(links, [{**backwards[0], "linked_entity_id": "cover.garage"}], openings) == \
        {door["id"]: ("cover.garage", False)}


# ── when it reads shut ──────────────────────────────────────────────────────────────────────────────────────────────

def _confirmed(table):
    return lambda eid: table.get(eid)


def test_the_delay_counts_from_when_the_confirmed_reading_began():
    sensors = {"d": (EID, False)}
    assert rg.closed_doors(sensors, _confirmed({EID: (False, 1000.0, "door")}), 1060.0, 60.0) == {}   # longer than
    assert rg.closed_doors(sensors, _confirmed({EID: (False, 1000.0, "door")}), 1060.5, 60.0) == {"d": 1000.0}
    assert rg.closed_doors(sensors, _confirmed({EID: (False, 1000.0, "door")}), 1011.0, 10.0) == {"d": 1000.0}
    assert rg.closed_doors(sensors, _confirmed({EID: (True, 0.0, "door")}), 1e9, 60.0) == {}              # open


@pytest.mark.parametrize("eid,device_class,door", [
    ("binary_sensor.d", None, True), ("binary_sensor.d", "door", True), ("binary_sensor.d", "opening", True),
    ("binary_sensor.d", "garage_door", True), ("binary_sensor.d", "window", True),
    ("binary_sensor.d", "motion", False), ("binary_sensor.d", "occupancy", False),
    ("cover.d", "door", True), ("cover.d", "garage", True), ("cover.d", "gate", True),
    ("cover.d", "blind", False), ("cover.d", "shade", False), ("cover.d", "curtain", False), ("cover.d", None, False),
    ("switch.d", None, False), ("input_boolean.d", None, False),
])
def test_only_a_contact_sensor_or_a_door_cover_stands_for_a_door(eid, device_class, door):
    assert rg.door_like(eid, device_class) is door
    got = rg.closed_doors({"d": (eid, False)}, _confirmed({eid: (False, 0.0, device_class)}), 1e9, 10.0)
    assert bool(got) is door


def test_no_confirmed_reading_leaves_the_door_walkable():
    assert rg.closed_doors({"d": (EID, False)}, _confirmed({}), 1e9, 10.0) == {}


@pytest.mark.parametrize("eid,inverted,reading,shut", [
    ("binary_sensor.d", False, False, True),
    ("binary_sensor.d", False, True, False),
    ("binary_sensor.d", True, True, True),               # Invert: the sensor's "open" is shut
    ("binary_sensor.d", True, False, False),
    ("cover.garage", False, False, True),
    ("cover.garage", True, False, True),                 # a cover reports its own position: never flipped
    ("cover.garage", True, True, False),
])
def test_each_door_takes_the_reading_its_own_way(eid, inverted, reading, shut):
    dc = "garage" if eid.startswith("cover.") else "door"
    got = rg.closed_doors({"d": (eid, inverted)}, _confirmed({eid: (reading, 0.0, dc)}), 1e9, 10.0)
    assert bool(got) is shut


def test_the_owners_delay_is_kept_10_to_600():
    assert rc.closed_delay_s({}) == 60.0
    assert rc.closed_delay_s({"closed_doors_delay_s": 1}) == 10.0
    assert rc.closed_delay_s({"closed_doors_delay_s": 9999}) == 600.0
    assert rc.closed_delay_s({"closed_doors_delay_s": "x"}) == 60.0
    assert rc.closed_delay_s({"closed_doors_delay_s": 120}) == 120.0


# ── one reading for the walls and the doors ─────────────────────────────────────────────────────────────────────────

def _poll(c, eid, state, last_changed, inverted=False, **attrs):
    """One poll of the walls' resolver: the wall as drawn, the state read once; the wall's dB it gave."""
    c._rf_barriers = [{"points": [(2.5, -1.0), (2.5, 1.0)], "attenuation_dbm": 3.0, "material": "stud", "floor_id": "g",
                       "linked_entity_id": eid, "invert_state": inverted, "name": "Pantry door"}]
    st = SimpleNamespace(state=state, attributes=attrs, last_changed=last_changed)
    c.hass.states.get = lambda e: st if e == eid else None
    c._resolve_door_attenuation()
    return c._rf_barriers[0]["attenuation_dbm"]


T0 = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=2)   # long past any delay


@pytest.mark.parametrize("eid,inverted,shut_state,open_state,attrs", [
    (EID, False, "off", "on", {}),
    (EID, True, "on", "off", {}),
    ("cover.garage", False, "closed", "open", {"device_class": "garage"}),
    ("cover.garage", True, "closed", "opening", {"device_class": "garage"}),   # moving: open; Invert: nothing to a cover
])
def test_the_doors_read_the_walls_confirmed_reading_and_never_disagree(eid, inverted, shut_state, open_state, attrs):
    wall = {**WALL, "linked_entity_id": eid, "invert_state": inverted}
    c = _coord(reads={}, wall=wall)
    link = lambda: c._room_link("Kitchen", "Pantry", 999.0)        # noqa: E731

    def agree(db):
        # Confirmed, a wall that costs is a shut door and the reverse. Unconfirmed, the wall keeps its dB as drawn and
        # the door stays walkable: neither is moved on a reading not yet confirmed.
        if c.door_confirmed(eid) is not None:
            assert (db > 0.0) == (link() == "far"), (db, link())
        c._count_room_links()                                       # the next poll reads the doors again
    agree(_poll(c, eid, shut_state, T0, inverted, **attrs))         # one reading: nothing confirmed yet
    assert c.door_confirmed(eid) is None and link() == "near"
    c._count_room_links()
    agree(_poll(c, eid, shut_state, T0, inverted, **attrs))         # confirmed: since the state's last change
    assert c.door_confirmed(eid)[1] == T0.timestamp() and link() == "far"
    c._count_room_links()
    later = T0 + timedelta(minutes=5)
    agree(_poll(c, eid, open_state, later, inverted, **attrs))      # opened: the wall still shut for one poll
    agree(_poll(c, eid, open_state, later, inverted, **attrs))
    assert link() == "near"
    c._count_room_links()
    agree(_poll(c, eid, shut_state, later + timedelta(seconds=30), inverted, **attrs))
    agree(_poll(c, eid, shut_state, later + timedelta(seconds=30), inverted, **attrs))
    assert c.door_confirmed(eid)[1] == (later + timedelta(seconds=30)).timestamp()     # a new closing


def test_a_quick_pass_through_a_shut_door_starts_a_new_closing():
    c = _coord(reads={})
    _poll(c, EID, "off", T0)
    _poll(c, EID, "off", T0)
    assert c.door_confirmed(EID) == (False, T0.timestamp(), None)
    # Opened and shut between two polls: never confirmed open, but the shut it reads now began at its last change.
    t1 = T0 + timedelta(minutes=30)
    _poll(c, EID, "off", t1)
    assert c.door_confirmed(EID)[1] == t1.timestamp()
    # Seen open for one poll: waiting to be confirmed, the closing it had is kept...
    _poll(c, EID, "on", t1 + timedelta(seconds=10))
    assert c.door_confirmed(EID) == (False, t1.timestamp(), None)
    # ...and shut again: a new closing from then.
    t2 = t1 + timedelta(seconds=14)
    _poll(c, EID, "off", t2)
    assert c.door_confirmed(EID) == (False, t2.timestamp(), None)
    # Never earlier than it was: a state whose last change is older than the closing kept changes nothing.
    _poll(c, EID, "off", T0)
    assert c.door_confirmed(EID)[1] == t2.timestamp()


BASE = 1.8e9


def _pass_walk(monkeypatch, mode):
    """A walk from the kitchen to the pantry through the door, polls 5 s apart, the walls' resolver reading the sensor
    each poll and the report handed over after it, as a poll does. mode: the door open all along, shut all along, or
    shut and opened for the pass only: between two polls (unseen) or seen open by one poll (seen_once). How many polls
    until the pantry shows."""
    c = _coord(reads={})
    clock = {"t": 1000.0}
    monkeypatch.setattr(rc, "time", SimpleNamespace(time=lambda: BASE + clock["t"]))
    t0, walk = clock["t"] - 3600, None
    opened = {"unseen": (1, 4), "seen_once": (1, 8)}

    def state():
        t = clock["t"]
        if mode == "open":
            return "on", t0
        if mode == "shut" or walk is None or t < walk + opened[mode][0]:
            return "off", t0
        a, b = opened[mode]
        return ("on", walk + a) if t < walk + b else ("off", walk + b)

    w = V._Walk(c)

    def poll(readings):
        clock["t"] += 5.0
        st, lc = state()
        _poll(c, EID, st, datetime.fromtimestamp(BASE + lc, timezone.utc), device_class="door")
        return _step(w, readings)
    for _ in range(40):
        poll(V.AT_KITCHEN)
    walk = clock["t"]
    for n in range(1, 41):
        if poll(V.AT_PANTRY) == "Pantry":
            return n
    return 41


def test_a_quick_pass_through_a_door_shut_before_and_after_is_as_quick_as_an_open_door(monkeypatch):
    _reported(monkeypatch)
    opened = _pass_walk(monkeypatch, "open")
    assert _pass_walk(monkeypatch, "shut") > opened
    assert _pass_walk(monkeypatch, "unseen") == opened
    assert _pass_walk(monkeypatch, "seen_once") == opened


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
def test_a_sensor_that_reads_neither_leaves_the_door_walkable(state):
    c = _coord(reads={})
    _poll(c, EID, "off", T0)
    _poll(c, EID, "off", T0)
    assert c._room_link("Kitchen", "Pantry", 999.0) == "far"
    c._count_room_links()
    if state is None:
        c.hass.states.get = lambda e: None
        c._resolve_door_attenuation()
    else:
        _poll(c, EID, state, T0 + timedelta(hours=1))
    assert c.door_confirmed(EID) is None and c._room_link("Kitchen", "Pantry", 999.0) == "near"


def test_a_live_aboard_door_whose_sensor_no_wall_reads_stays_walkable():
    openings = {"door_00000009": {"kind": "door", "link": "binary_sensor.shed"}}
    door = {**V._lk("Kitchen", "Pantry", "door"), "from": "opening:door_00000009"}
    c = _coord(links=V.DOORS + [door], reads={})
    c.hass.data[DOMAIN]["house3d"] = SimpleNamespace(data={"openings": openings})
    _poll(c, EID, "off", T0)                                       # the map's wall has another sensor
    _poll(c, EID, "off", T0)
    assert rc.door_sensors(c.hass, V.DOORS + [door]) == {door["id"]: ("binary_sensor.shed", False)}
    assert c._room_link("Kitchen", "Pantry", 999.0) == "near"      # nothing confirmed it: no second reader


# ── in the room vote ────────────────────────────────────────────────────────────────────────────────────────────────

def test_in_the_vote_a_shut_door_is_far_and_an_open_one_near():
    assert _coord(reads=SHUT_LONG)._room_link("Kitchen", "Pantry", 999.0) == "far"
    assert _coord(reads=OPEN)._room_link("Kitchen", "Pantry", 999.0) == "near"
    assert _coord(reads={EID: (False, 30)})._room_link("Kitchen", "Pantry", 999.0) == "near"       # not yet 60 s
    assert _coord(reads={EID: (False, 30)}, delay=20)._room_link("Kitchen", "Pantry", 999.0) == "near"   # RCD 40
    assert _coord(reads={EID: (False, 30)}, delay=20, rcd=10)._room_link("Kitchen", "Pantry", 999.0) == "far"
    assert _coord(reads={EID: (False, 90)}, delay=60, rcd=120)._room_link("Kitchen", "Pantry", 999.0) == "near"
    assert _coord(reads={EID: (False, 130)}, delay=60, rcd=120)._room_link("Kitchen", "Pantry", 999.0) == "far"
    assert _coord(reads={})._room_link("Kitchen", "Pantry", 999.0) == "near"
    inv = _coord(reads={EID: (True, 3600)}, wall={**WALL, "invert_state": True})
    assert inv._room_link("Kitchen", "Pantry", 999.0) == "far"


def _trace(c, polls=30):
    """The rooms shown over a settled stay in the kitchen and a walk to the pantry."""
    w = V._Walk(c)
    return [w.poll(V.AT_KITCHEN) for _ in range(40)] + [w.poll(V.AT_PANTRY) for _ in range(polls)]


@pytest.mark.parametrize("on,rooms_on", [(False, True), (True, False), (False, False)])
def test_off_is_unchanged_and_never_reads_a_door(on, rooms_on, monkeypatch):
    # Stubbed: the hook on, with no door it could read (door_sensors finds none), the door itself shut.
    with monkeypatch.context() as m:
        m.setattr(rc, "door_sensors", lambda *a, **k: {})
        stubbed = _trace(_coord(on=True, rooms_on=rooms_on))
    called = []
    for name in ("door_sensors", "closed_doors"):
        real = getattr(rc, name)
        monkeypatch.setattr(rc, name, lambda *a, _real=real, **k: called.append(1) or _real(*a, **k))
    c = _coord(on=on, rooms_on=rooms_on)
    assert _trace(c) == stubbed and called == []
    assert c._door_did == [] and c._door_turned == {}
    if rooms_on:                                                  # the graph in use, and the door is far when on
        assert "Pantry" in stubbed and _trace(_coord()) != stubbed


def test_off_the_graph_reads_exactly_as_before():
    g = _graph(LINKS)
    for a in ("Kitchen", "Pantry", "Hall"):
        for b in ("Kitchen", "Pantry", "Hall"):
            for s in (None, 0.1, 999.0):
                assert g.level(a, b, seconds=s) == g.level(a, b, seconds=s, shut={}) == g.level(a, b, seconds=s, shut=())


def test_steady_evidence_moves_a_person_through_a_shut_door_within_the_far_rules_time():
    shut, opened = V._move(_coord(reads=SHUT_LONG)), V._move(_coord(reads=OPEN))
    # The far rule's time: the same move where the graph has no way between the two rooms at all (through the hall).
    far = V._move(_coord(links=V.DOORS, reads={}))
    assert opened < shut == far <= 20
    c = _coord(reads=SHUT_LONG)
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


def _step(w, readings):
    """One poll of the walk, and the report's hand-over after it, as the coordinator does after each poll."""
    room = w.poll(readings)
    w.c._count_room_links()
    return room


def _walk_over(c, start, to, readings, most=20, w=None):
    """Settled at start, then polls until shown in to: how many. w: a walk to go on with (its clock runs on)."""
    w = w or V._Walk(c)
    for _ in range(40):
        _step(w, start)
    for n in range(1, most + 1):
        if _step(w, readings) == to:
            return n
    return most + 1


def test_a_held_move_is_counted_once_per_device_door_and_closing(monkeypatch):
    got = _reported(monkeypatch)
    c = _coord(reads=SHUT_LONG)
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    w = V._Walk(c)
    n = _walk_over(c, V.AT_KITCHEN, "Pantry", V.AT_PANTRY, w=w)
    assert 1 < n <= 20
    assert [g for g in got if g[0] == "closed_doors:held"] == [("closed_doors:held", 1)]
    assert not [g for g in got if g[0].startswith("room_connections:held")]      # a door's hold is its own word
    c._door_read[EID] = (False, time.time() - 120, "door")                        # opened and shut again
    _walk_over(c, V.AT_PANTRY, "Kitchen", V.AT_KITCHEN, w=w)
    assert [g for g in got if g[0] == "closed_doors:held"] == [("closed_doors:held", 1), ("closed_doors:held", 1)]
    assert set(c._door_turned) == {"dev"}
    c._evict_object("dev")
    assert c._door_turned == {}


def test_a_door_that_held_nothing_or_a_stranger_is_not_counted(monkeypatch):
    got = _reported(monkeypatch)
    c = _coord(reads=SHUT_LONG)
    monkeypatch.setattr(c, "is_identified_object", lambda key: False)
    _walk_over(c, V.AT_KITCHEN, "Pantry", V.AT_PANTRY)                            # not one of the house's own
    c = _coord(reads=SHUT_LONG)
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    c._room_link("Kitchen", "Pantry", 999.0)                                      # far, but no move was held
    c._count_room_links()
    assert [g for g in got if g[0] == "closed_doors:held"] == []


def test_a_door_opening_or_shutting_in_the_middle_of_a_walk(monkeypatch):
    _reported(monkeypatch)
    opened, shut = _walk_over(_coord(reads=OPEN), V.AT_KITCHEN, "Pantry", V.AT_PANTRY), \
        _walk_over(_coord(reads=SHUT_LONG), V.AT_KITCHEN, "Pantry", V.AT_PANTRY)
    assert opened < shut
    # Shut while the walk to the pantry is held back... then opened: the next poll reads it open, and the move is as
    # quick as through an open door from there.
    c = _coord(reads=SHUT_LONG)
    w = V._Walk(c)
    for _ in range(40):
        _step(w, V.AT_KITCHEN)
    assert _step(w, V.AT_PANTRY) == "Kitchen"
    c._door_read[EID] = (True, time.time(), "door")
    rest = 1
    while _step(w, V.AT_PANTRY) != "Pantry":
        rest += 1
    assert rest < shut
    # Open at the start, shut just now: not yet a wall (the delay), so the walk goes through as through an open door.
    c = _coord(reads=OPEN)
    w = V._Walk(c)
    for _ in range(40):
        _step(w, V.AT_KITCHEN)
    c._door_read[EID] = (False, time.time(), "door")
    n = 1
    while _step(w, V.AT_PANTRY) != "Pantry":
        n += 1
    assert n == opened


def test_nothing_is_learned_while_a_shut_door_holds_a_move(monkeypatch):
    _reported(monkeypatch)
    learned = []
    for reads in (SHUT_LONG, OPEN):
        c = _coord(reads=reads)
        c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = True
        monkeypatch.setattr(c, "is_identified_object", lambda key: True)
        monkeypatch.setattr(c, "_adaptive_move", lambda key, room, t, flicker_s, _r=reads: learned.append((_r is SHUT_LONG, room)))
        w = V._Walk(c)
        for _ in range(40):
            _step(w, V.AT_KITCHEN)
        mark = len(learned)
        held = []
        while _step(w, V.AT_PANTRY) != "Pantry":
            votes = list(c._room_votes["dev"])
            held.append((c._room_confidence["dev"], round(votes.count("Kitchen") / len(votes), 2)))
        # Held back: the kitchen shown is never learned from the pantry's readings, and its confidence is its own share
        # of the votes, not the pantry's.
        if reads is SHUT_LONG:
            assert all(room != "Kitchen" for _s, room in learned[mark:]), learned[mark:]
            assert held and all(got == own for got, own in held), held
    assert any(not s and room == "Kitchen" for s, room in learned)                # learning itself goes on


def test_a_door_with_another_way_beside_it_is_a_daily_word(monkeypatch):
    got = _reported(monkeypatch)
    c = _coord(links=LINKS + [V._lk("Kitchen", "Pantry", "opening")])
    assert c._room_link("Kitchen", "Pantry", 999.0) == "near"
    c._count_room_links()
    assert got == [("closed_doors:not_alone", "day")]
    got.clear()
    c = _coord()
    c._room_link("Kitchen", "Pantry", 999.0)
    c._count_room_links()
    assert ("closed_doors:not_alone", "day") not in got
    # Two doors between them, each with its sensor: shutting both makes the move far, so neither is "not alone".
    second = {**V._lk("Pantry", "Kitchen", "door"), "id": "rc_second", "from": "wall:w2"}
    g = _graph(LINKS + [second])
    assert not g.shared_doors({DOOR["id"]: 1, "rc_second": 1}) and g.shared_doors({DOOR["id"]: 1})


def test_a_shut_door_to_an_outdoor_room_changes_neither_the_moves_time_nor_the_counts(monkeypatch):
    """A move into or out of the outdoors needs every vote whatever the graph says (the vote's outdoor rule, and
    room_graph.judge's outdoor= takes it as far by both rules). Checked here: the walk to the patio takes as many polls
    with its door shut, open or without a sensor, and neither closed_doors:held nor room_connections:held_far is
    counted. Not checked, and on purpose: on those polls a shut patio door still pins the confidence to the room shown
    and stops learning (_door_holds), the safe direction."""
    got = _reported(monkeypatch)

    def walk(reads):
        c = _coord(reads=reads)
        monkeypatch.setattr(c, "_is_outdoor_room", lambda room, floor: room == "Pantry")
        monkeypatch.setattr(c, "is_identified_object", lambda key: True)
        return _walk_over(c, V.AT_KITCHEN, "Pantry", V.AT_PANTRY)
    assert walk(SHUT_LONG) == walk(OPEN) == walk({})
    assert [g for g in got if g[0] in ("closed_doors:held", "room_connections:held_far")] == []
