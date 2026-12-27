# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Adaptive Learning counts moves between rooms again (presence_coordinator._adaptive_move).

Two limits cancelled each other: a move was added only at the poll a room changed, beside an observation, and an
observation wants the device two minutes in its room. No move had been counted since the two minutes came in, and its
"usual moves" ran on the counts from before (2026-12-14).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha.const import DATA_ADAPTIVE, DOMAIN

POLL = 10.0


class House:
    """A coordinator with just what a move needs, walked room by room on its own clock."""

    def __init__(self, bad=(), empty=(), flicker_s=PC.adaptive_flicker_s(8, 5.0)) -> None:
        self.moves: list[tuple[str, str]] = []
        self.bounces: list[tuple[str, str]] = []
        self.saves = self.asked = 0
        self.empty = set(empty)
        c = self.c = object.__new__(PC.PresenceCoordinator)
        store = SimpleNamespace(record_transition=lambda a, b: self.moves.append((a, b)),
                                record_bounce=lambda a, b: self.bounces.append((a, b)))
        c.hass = SimpleNamespace(data={DOMAIN: {DATA_ADAPTIVE: store}})
        c._room_dwell_start, c._adaptive_settled, c._adaptive_look, c._stay_did = {}, {}, {}, []
        c._learned_ok = lambda room: room not in bad
        def sensor(room):
            self.asked += 1
            return False if room in self.empty else None
        c._room_corroborated = sensor
        c._adaptive_saved = lambda ad: setattr(self, "saves", self.saves + 1)
        self.t, self.room, self.flicker_s = 1000.0, None, flicker_s

    def stay(self, room: str, seconds: float) -> "House":
        if room != self.room:
            if self.room is not None:
                self.c._room_dwell_start["k"] = self.t           # as _smooth_room sets it at a change
            self.room = room
        end = self.t + seconds
        while self.t < end:
            self.c._adaptive_move("k", room, self.t, self.flicker_s)
            self.t += POLL
        return self

    def gone(self, seconds: float) -> "House":
        self.t += seconds
        return self


def test_a_move_counts_once_when_the_device_has_settled():
    h = House().stay("Kitchen", 600).stay("Office", 110)
    assert h.moves == [], "two minutes are not up yet"
    h.stay("Office", 600)
    assert h.moves == [("Kitchen", "Office")] and h.saves == 1
    h.stay("Kitchen", 300)
    assert h.moves == [("Kitchen", "Office"), ("Office", "Kitchen")]


def test_six_moves_are_six_counts():
    h = House()
    for _ in range(3):
        h.stay("Kitchen", 400).stay("Office", 400)
    assert len(h.moves) == 5 and h.stay("Kitchen", 400).moves.count(("Office", "Kitchen")) == 3


def test_flicker_between_two_rooms_is_never_a_usual_move():
    h = House().stay("Kitchen", 600)
    for _ in range(40):
        h.stay("Office", 30).stay("Kitchen", 30)
    assert h.moves == [] and h.bounces == [("Kitchen", "Office")] * 40, "flicker, counted as that"


def test_an_errand_of_a_minute_or_two_is_neither():
    h = House().stay("Kitchen", 600)
    for s in (60, 90, 110):
        h.stay("Bath", s).stay("Kitchen", 600)
    assert h.moves == [] and h.bounces == []


def test_the_room_passed_through_is_not_where_it_went():
    assert House().stay("Kitchen", 600).stay("Hall", 30).stay("Office", 300).moves == [("Kitchen", "Office")]


def test_away_and_back_elsewhere_is_no_move():
    h = House().stay("Kitchen", 600).gone(3 * 3600).stay("Office", 600)
    assert h.moves == []
    assert h.stay("Kitchen", 300).moves == [("Office", "Kitchen")], "the next real one counts"


def test_rooms_padspan_is_wrong_about_or_that_are_empty_count_nothing():
    assert House(bad={"Office"}).stay("Kitchen", 600).stay("Office", 600).stay("Kitchen", 600).moves == []
    assert House(empty={"Office"}).stay("Kitchen", 600).stay("Office", 600).moves == []


def test_a_motion_sensor_gone_quiet_is_asked_again_not_taken_for_an_answer():
    """Somebody sat down: the sensor has cleared when the two minutes are up, and goes on again later."""
    h = House(empty={"Office"}).stay("Kitchen", 600).stay("Office", 200)
    assert h.moves == [] and 1 < h.asked <= 4, "asked again, at most every half minute"
    h.empty.clear()
    assert h.stay("Office", 60).moves == [("Kitchen", "Office")]
    n = h.asked
    assert h.stay("Office", 1800).moves == [("Kitchen", "Office")] and h.asked == n, "counted once, then left alone"


@pytest.mark.parametrize("unheard", [1, 3, 8], ids=["one-poll", "three-polls", "eight-polls"])
def test_the_caller_never_counts_a_poll_that_did_not_hear_the_device(monkeypatch, unheard):
    """One that is away stays listed in its last room with its old votes: those polls are no stay there. Held by what
    the real poll (_smooth_room) does: every heard poll in the room shown goes to _adaptive_move, a poll in which no
    receiver heard the device goes to it never, whatever the vote still says, and the next heard poll counts again."""
    from tests import test_room_connections_vote as V
    from tests.test_held_move_learns_nothing import _learning
    c = V._coord(on=False)
    got = _learning(c, monkeypatch)
    w = V._Walk(c)

    def moves_in(readings):
        mark = len(got)
        shown = w.poll(readings)
        return shown, [g for g in got[mark:] if g[0] == "move"]
    for _ in range(12):
        shown, counted = moves_in(V.AT_KITCHEN)
    assert shown == "Kitchen" and counted == [("move", "Kitchen")], "a heard poll in the room shown is counted"
    for n in range(unheard):
        shown, counted = moves_in({})
        assert counted == [], (n, shown)
    shown, counted = moves_in(V.AT_KITCHEN)
    assert shown == "Kitchen" and counted == [("move", "Kitchen")], "heard again: counted again"


def test_the_flicker_limit_follows_the_houses_room_change_delay():
    """A flicker shows for about as long as the vote takes to turn it back: one window of polls (the Room Change Delay
    over the poll) and one poll more, 45 s at the default as before. A fixed 45 s counted no flicker in a house that
    lengthened its delay a little to calm one. And never as long as anybody's errand: a minute or two in another room
    is somebody fetching something (ADAPTIVE_ERRAND_S, half the two minutes that make a stay)."""
    from custom_components.padspan_ha.presence_rules import ROOM_CHANGE_DELAY_DEFAULT_S, vote_size
    assert PC.adaptive_flicker_s(vote_size(ROOM_CHANGE_DELAY_DEFAULT_S, 5.0)[0], 5.0) == 45.0
    assert PC.ADAPTIVE_ERRAND_S == PC.ADAPTIVE_DWELL_S / 2
    for delay in (0.0, 10.0, 40.0, 50.0, 90.0, 180.0, 300.0):
        for poll in (1.0, 5.0, 10.0, 30.0):
            window = vote_size(delay, poll)[0]
            limit = PC.adaptive_flicker_s(window, poll)
            assert limit == min(max((window + 1) * poll, PC.ADAPTIVE_FLICKER_MIN_S), PC.ADAPTIVE_ERRAND_S), (delay, poll)
            # Never under what it was for every house before (45 s), never an errand's time or more.
            assert 45.0 <= limit <= PC.ADAPTIVE_ERRAND_S, (delay, poll)
            # Shown for less than the limit and straight back: a flicker; for the limit or longer: not.
            for shown, flicker in ((limit - poll, limit > poll), (limit, False), (limit + poll, False)):
                h = House(flicker_s=limit).stay("Kitchen", 600.0)
                for room, wait in (("Office", shown), ("Kitchen", 0.0)):     # one poll in each, as the vote shows them
                    h.c._room_dwell_start["k"] = h.t
                    h.c._adaptive_move("k", room, h.t, limit)
                    h.t += wait
                assert bool(h.bounces) is flicker, (delay, poll, shown)


def test_a_house_with_a_longer_delay_counts_its_flicker_and_no_errand():
    """Before: at a 90 s delay a swing is shown up to about 90 s, and one over the fixed 45 s was never counted. A swing
    under a minute is now; a stay of a minute or two is somebody's errand at every delay, never rooms mixed up (the
    week review's C2: with the window alone as the limit, a 90 s delay counted a 90 s errand as a flicker)."""
    from custom_components.padspan_ha.presence_rules import vote_size
    for delay in (90.0, 180.0, 300.0):
        window = vote_size(delay, POLL)[0]
        h = House(flicker_s=PC.adaptive_flicker_s(window, POLL)).stay("Kitchen", 600)
        for _ in range(5):
            h.stay("Office", 50).stay("Kitchen", 600)
        assert h.bounces == [("Kitchen", "Office")] * 5 and h.moves == [], delay
        h = House(flicker_s=PC.adaptive_flicker_s(window, POLL)).stay("Kitchen", 600)
        for s in (60, 90, 110):
            h.stay("Bath", s).stay("Kitchen", 600)
        assert h.moves == [] and h.bounces == [], delay


def test_the_two_limits_are_one_number():
    """What an observation wants and what a move wants can't drift apart and cancel again."""
    import inspect
    assert "ADAPTIVE_DWELL_S" in inspect.getsource(PC.PresenceCoordinator._adaptive_obs_quality_ok)
    assert "ADAPTIVE_DWELL_S" in inspect.getsource(PC.PresenceCoordinator._adaptive_move)
