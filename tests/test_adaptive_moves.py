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

    def __init__(self, bad=(), empty=()) -> None:
        self.moves: list[tuple[str, str]] = []
        self.saves = 0
        c = self.c = object.__new__(PC.PresenceCoordinator)
        store = SimpleNamespace(record_transition=lambda a, b: self.moves.append((a, b)))
        c.hass = SimpleNamespace(data={DOMAIN: {DATA_ADAPTIVE: store}})
        c._room_dwell_start, c._adaptive_settled = {}, {}
        c._learned_ok = lambda room: room not in bad
        c._room_corroborated = lambda room: False if room in empty else None
        c._adaptive_saved = lambda ad: setattr(self, "saves", self.saves + 1)
        self.t, self.room = 1000.0, None

    def stay(self, room: str, seconds: float) -> "House":
        if room != self.room:
            if self.room is not None:
                self.c._room_dwell_start["k"] = self.t           # as _smooth_room sets it at a change
            self.room = room
        end = self.t + seconds
        while self.t < end:
            self.c._adaptive_move("k", room, self.t)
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
    assert h.moves == []


def test_the_room_passed_through_is_not_where_it_went():
    assert House().stay("Kitchen", 600).stay("Hall", 30).stay("Office", 300).moves == [("Kitchen", "Office")]


def test_away_and_back_elsewhere_is_no_move():
    h = House().stay("Kitchen", 600).gone(3 * 3600).stay("Office", 600)
    assert h.moves == []
    assert h.stay("Kitchen", 300).moves == [("Office", "Kitchen")], "the next real one counts"


def test_rooms_padspan_is_wrong_about_or_that_are_empty_count_nothing():
    assert House(bad={"Office"}).stay("Kitchen", 600).stay("Office", 600).stay("Kitchen", 600).moves == []
    assert House(empty={"Office"}).stay("Kitchen", 600).stay("Office", 600).moves == []


def test_the_two_limits_are_one_number():
    """What an observation wants and what a move wants can't drift apart and cancel again."""
    import inspect
    assert "ADAPTIVE_DWELL_S" in inspect.getsource(PC.PresenceCoordinator._adaptive_obs_quality_ok)
    assert "ADAPTIVE_DWELL_S" in inspect.getsource(PC.PresenceCoordinator._adaptive_move)
