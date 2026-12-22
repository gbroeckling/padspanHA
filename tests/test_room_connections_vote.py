# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""positioning_room_connections in the room vote (presence_coordinator._room_link): the house's room-connection graph
says what a move is instead of the 8 m rule, only while the setting is on and the house's own test found it better for
the links stored now. Polls are 5 s apart because the test says so."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import room_graph as rg
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

# Kitchen and Pantry 5 m apart on one floor (near by the 8 m rule) with no way between them but through the Hall.
S2A = {"sk": "Kitchen", "sp": "Pantry", "sh": "Hall", "so": "Loft"}
S2F = {"sk": "g", "sp": "g", "sh": "g", "so": "u"}
ROOMS = set(S2A.values())
CENTRES = {"Kitchen": (0.0, 0.0, "m1"), "Pantry": (5.0, 0.0, "m1"), "Hall": (2.5, 3.0, "m1"), "Loft": (2.5, 3.0, "m2")}


def _sq(cx, cy, floor):
    return {"type": "poly", "points_m": [[cx - 1, cy - 1], [cx + 1, cy - 1], [cx + 1, cy + 1], [cx - 1, cy + 1]], "floor_id": floor}


# The rooms as drawn: none touches another (2 m squares round their centres).
GEO = {r: _sq(x, y, "u" if r == "Loft" else "g") for r, (x, y, _m) in CENTRES.items()}


def _lk(a, b, kind, fa="g", fb="g"):
    return {"id": rg.link_id(a, b, kind), "a": a, "b": b, "a_floor": fa, "b_floor": fb, "kind": kind, "source": "drawn", "enabled": True}


DOORS = [_lk("Kitchen", "Hall", "door"), _lk("Pantry", "Hall", "door")]


def _coord(on=True, links=DOORS, use=True, sig=None, by="own") -> PresenceCoordinator:
    hass = MagicMock()
    st = MagicMock()
    st.data = {**DEFAULT_SETTINGS, "positioning_room_connections": on}
    model = SimpleNamespace(data={rg.KEY: {"version": 1, "links": list(links)}}, adjacency=lambda: {},
                            room_geometry_m=lambda: dict(GEO))
    cal = SimpleNamespace(data={"radio": {"connections": {"use": use, "by": by, "sig": sig or rg.signature(links)}}})
    hass.data = {DOMAIN: {DATA_SETTINGS: st, DATA_MODEL: model, DATA_CALIBRATION: cal}}
    c = PresenceCoordinator(hass)
    c.update_interval = timedelta(seconds=5)
    c._pending_room_changes = []
    c._room_centroids = dict(CENTRES)
    c._use_metres = True
    return c


class _Walk:
    def __init__(self, coord: PresenceCoordinator) -> None:
        self.c, self.t = coord, 1000.0

    def poll(self, readings: dict[str, float]) -> str | None:
        self.t += 5.0
        return self.c._smooth_room("dev", "D", {"D": dict(readings)}, S2A, 4, 3, S2F, ROOMS, self.t)

    def polls_to(self, room: str, readings: dict[str, float], most: int = 20) -> int:
        for n in range(1, most + 1):
            if self.poll(readings) == room:
                return n
        return most + 1


AT_KITCHEN = {"sk": -55.0, "sp": -80.0, "sh": -75.0, "so": -90.0}
AT_PANTRY = {"sk": -80.0, "sp": -55.0, "sh": -75.0, "so": -90.0}


def _move(coord, start=AT_KITCHEN, to="Pantry", readings=AT_PANTRY) -> int:
    w = _Walk(coord)
    for _ in range(40):                       # settled: long past every dwell rule
        w.poll(start)
    return w.polls_to(to, readings)


def test_a_move_between_rooms_with_no_way_between_them_waits_for_every_vote():
    off, on = _move(_coord(on=False)), _move(_coord())
    assert on > off                           # the 8 m rule calls it near; the graph knows it is through the hall


def test_a_move_through_a_door_is_as_quick_as_before():
    links = DOORS + [_lk("Kitchen", "Pantry", "door")]
    assert _move(_coord(links=links)) == _move(_coord(on=False, links=links))


def test_where_the_robovacs_spots_decided_its_own_ways_stay_out_of_the_vote():
    robovac = [{**lk, "source": "robovac"} for lk in DOORS]
    off = _move(_coord(on=False, links=robovac))
    assert _move(_coord(links=robovac, by="robot")) == off                 # judged without them: read without them
    assert _move(_coord(links=robovac, by="own")) > off                    # the owner's spots judged them


def test_the_vote_reads_anew_when_other_spots_judged_the_same_links():
    robovac = [{**lk, "source": "robovac"} for lk in DOORS]
    c = _coord(links=robovac, by="own")
    assert c._room_link("Kitchen", "Pantry", 999.0) == "far"
    c.hass.data[DOMAIN][DATA_CALIBRATION].data["radio"]["connections"]["by"] = "robot"   # same links, same run
    assert c._room_link("Kitchen", "Pantry", 999.0) is None


def test_nothing_changes_while_the_house_test_has_not_found_it_better():
    off = _move(_coord(on=False))
    assert _move(_coord(use=False)) == off
    assert _move(_coord(sig="something_else")) == off           # links changed since they were judged
    assert _move(_coord(links=[])) == off                       # nothing stored


def test_stairs_never_make_a_floor_change_easier():
    # A floor change is the floor rules' to judge (the stairs are kept for them): stairs at the kitchen change nothing.
    stairs = DOORS + [_lk("Kitchen", "Loft", "stairs", "g", "u")]
    at_loft = {"sk": -80.0, "sp": -85.0, "sh": -78.0, "so": -55.0}
    assert _move(_coord(links=stairs), to="Loft", readings=at_loft) == _move(_coord(on=False, links=stairs), to="Loft", readings=at_loft)


def test_a_loft_beside_stairs_never_makes_the_floor_change_easier():
    # A loft link and stairs between the same two rooms: still a floor change the graph only ever makes harder.
    both = DOORS + [_lk("Loft", "Kitchen", "loft", "u", "g"), _lk("Kitchen", "Loft", "stairs", "g", "u")]
    at_loft = {"sk": -80.0, "sp": -85.0, "sh": -78.0, "so": -55.0}
    on = _move(_coord(links=both), to="Loft", readings=at_loft)
    assert on >= _move(_coord(on=False, links=both), to="Loft", readings=at_loft)
    # Whatever a link stored on one floor says, rooms on two floors are the floor's own rules' (a guard of its own).
    stale = DOORS + [_lk("Kitchen", "Loft", "door", "g", "g")]
    assert _move(_coord(links=stale), to="Loft", readings=at_loft) == _move(_coord(on=False, links=stale), to="Loft", readings=at_loft)


def _no_loft_centre(c):
    c._room_centroids.pop("Loft")             # drawn on no plan the 8 m rule can measure: it has nothing to go on
    return c


def test_a_loft_seen_into_needs_the_whole_window():
    loft = DOORS + [_lk("Loft", "Kitchen", "loft", "u", "g")]
    at_loft = {"sk": -80.0, "sp": -85.0, "sh": -78.0, "so": -55.0}
    c = _no_loft_centre(_coord(links=loft))
    w = _Walk(c)
    for _ in range(40):
        w.poll(at_loft)
    assert c._confirmed_room["dev"] == "Loft"
    n = w.polls_to("Kitchen", AT_KITCHEN)
    assert n > _move(_no_loft_centre(_coord(on=False, links=loft)), start=at_loft, to="Kitchen", readings=AT_KITCHEN)
    assert list(c._room_votes["dev"]) == ["Kitchen"] * 4         # it took all four


def test_a_held_move_is_counted_once_for_the_report(monkeypatch):
    c = _coord()
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    bumps = []
    import custom_components.padspan_ha.telemetry as T
    monkeypatch.setattr(T, "bump", lambda hass, name, n=1: bumps.append((name, n)))
    _move(c)
    assert c._link_held == {}                                   # the move went through: a next hold counts anew
    c._count_room_links()
    assert bumps == [("room_connections:held_far", 1)]
    c._count_room_links()
    assert bumps == [("room_connections:held_far", 1)]


def test_a_move_the_old_rule_held_back_too_is_not_counted(monkeypatch):
    # The pantry 20 m off: the 8 m rule holds the move back as the graph does; the graph changed nothing.
    c = _coord()
    c._room_centroids["Pantry"] = (20.0, 0.0, "m1")
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    bumps = []
    import custom_components.padspan_ha.telemetry as T
    monkeypatch.setattr(T, "bump", lambda hass, name, n=1: bumps.append((name, n)))
    _move(c)
    c._count_room_links()
    assert bumps == []


@pytest.mark.parametrize("on", [False, True])
def test_the_setting_off_never_reads_the_graph(on, monkeypatch):
    c = _coord(on=on)
    called = []
    monkeypatch.setattr(rg, "clean", lambda v: called.append(1) or {"version": 1, "links": list(DOORS)})
    _move(c)
    assert bool(called) is on
