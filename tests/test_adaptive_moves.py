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


def test_the_caller_never_counts_a_poll_that_did_not_hear_the_device():
    """One that is away stays listed in its last room with its old votes: those polls are no stay there."""
    import inspect
    src = inspect.getsource(PC.PresenceCoordinator._smooth_room)
    assert "confidence >= 0.7 and _live_ema and _is_identified_device:\n            self._adaptive_move(" in src


def test_the_flicker_limit_follows_the_houses_room_change_delay():
    """A flicker shows for about as long as the vote takes to turn it back: one window of polls (the Room Change Delay
    over the poll). A fixed 45 s, right for the default 40 s delay, counted no flicker in a house that lengthened its
    delay to calm one. The limit is that window and one poll more, so it is 45 s at the default as before."""
    from custom_components.padspan_ha.presence_rules import ROOM_CHANGE_DELAY_DEFAULT_S, vote_size
    assert PC.adaptive_flicker_s(vote_size(ROOM_CHANGE_DELAY_DEFAULT_S, 5.0)[0], 5.0) == 45.0
    for delay in (0.0, 10.0, 40.0, 90.0, 180.0, 300.0):
        for poll in (1.0, 5.0, 10.0, 30.0):
            window = vote_size(delay, poll)[0]
            limit = PC.adaptive_flicker_s(window, poll)
            assert window * poll < limit <= (window + 1) * poll, (delay, poll)
            # Shown for the window and straight back: a flicker; a window and two polls: not.
            for shown, flicker in ((window * poll, True), ((window + 2) * poll, False)):
                h = House(flicker_s=limit).stay("Kitchen", 600.0)
                for room, wait in (("Office", shown), ("Kitchen", 0.0)):     # one poll in each, as the vote shows them
                    h.c._room_dwell_start["k"] = h.t
                    h.c._adaptive_move("k", room, h.t, limit)
                    h.t += wait
                assert bool(h.bounces) is flicker, (delay, poll, shown)


def test_a_house_with_a_long_delay_counts_its_flicker():
    """Before: at a 90 s delay a flicker is shown about 90 s, over the fixed 45 s, and was never counted."""
    from custom_components.padspan_ha.presence_rules import vote_size
    window = vote_size(90.0, POLL)[0]
    h = House(flicker_s=PC.adaptive_flicker_s(window, POLL)).stay("Kitchen", 600)
    for _ in range(5):
        h.stay("Office", window * POLL).stay("Kitchen", 600)
    assert h.bounces == [("Kitchen", "Office")] * 5 and h.moves == []


def test_the_two_limits_are_one_number():
    """What an observation wants and what a move wants can't drift apart and cancel again."""
    import inspect
    assert "ADAPTIVE_DWELL_S" in inspect.getsource(PC.PresenceCoordinator._adaptive_obs_quality_ok)
    assert "ADAPTIVE_DWELL_S" in inspect.getsource(PC.PresenceCoordinator._adaptive_move)
