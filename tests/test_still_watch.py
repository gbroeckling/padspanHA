# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Still things stay where they are (still_watch.py, positioning_stay_put).

A car parked downstairs was shown upstairs for days: its floor was picked afresh every poll from its two loudest
receivers, one swing put it upstairs, and the lead a floor needs to be left again kept it there. Its signal had not
changed all that time.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

import pytest

from custom_components.padspan_ha import still_watch as sw
from custom_components.padspan_ha.const import DATA_MODEL, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
from custom_components.padspan_ha.presence_rules import loud_indoors
from tests import floor_sim as fs

ON = {"positioning_stay_put": True}
NOISE = 8.0
LEVEL = {"a": -62.0, "b": -71.0, "c": -80.0, "d": -88.0}


def _feed(st, polls, rng, levels=LEVEL, sd=2.5, miss=0.2, alive=None):
    return [sw.step(st, {s: round(rng.gauss(v, sd)) for s, v in levels.items() if rng.random() > miss}, NOISE, alive)
            for _ in range(polls)]


def _changes(v):
    return sum(a != b for a, b in zip(v, v[1:]))


# ── has the signal changed? ──────────────────────────────────────────────────

def test_ordinary_noise_is_not_a_change_and_a_receivers_own_spread_is_what_counts():
    fired = 0
    for seed in range(20):
        st = sw.fresh(4)
        fired += sum(_feed(st, 400, random.Random(seed)))
    assert fired < 20 * 400 * 0.02
    # A receiver that always wobbles by 6 dB: the same wobble goes on being noise.
    st, rng = sw.fresh(4), random.Random(5)
    _feed(st, 200, rng, {"a": -70.0, "b": -80.0}, sd=6.0, miss=0.0)
    assert sum(_feed(st, 200, rng, {"a": -70.0, "b": -80.0}, sd=6.0, miss=0.0)) < 12


@pytest.mark.parametrize("after", [{"a": -68.0, "b": -65.0, "c": -80.0, "d": -88.0}, {"a": -62.0, "b": -71.0, "c": -80.0, "e": -80.0}])
def test_receivers_that_never_hear_it_do_not_hide_a_move(after):
    """Each one that is on and never hears the device counted as a comparison that found nothing, so in a house of 20
    or 40 receivers a change on two of the four that do hear it was not noticed for many minutes, or ever."""
    def noticed(silent):
        late = []
        for seed in range(20):
            rng, st, on = random.Random(seed), sw.fresh(4), set(LEVEL) | set(after) | {f"x{i}" for i in range(silent)}
            _feed(st, 90, rng, alive=on)
            while not sw.settled(st):
                _feed(st, 1, rng, alive=on)
            late.append((_feed(st, 30, rng, after, alive=on) + [True]).index(True))
        return late
    assert noticed(40) == noticed(0) and max(noticed(40)) <= 8


def test_a_real_move_is_noticed_at_once_and_everything_starts_again():
    late = []
    for seed in range(30):
        rng, st = random.Random(seed), sw.fresh(4)
        _feed(st, 60, rng)
        while not sw.settled(st):
            _feed(st, 1, rng)
        sw.vote(st, "Den")
        moved = _feed(st, 4, rng, {"a": -74.0, "b": -62.0, "c": -71.0, "d": -90.0})
        late.append(moved.index(True))
        assert not sw.settled(st) and not st["votes"] and not st["looks"]
    assert sorted(late)[15] <= 1 and sum(n <= 2 for n in late) >= 28


def test_a_receiver_that_goes_off_or_a_poll_with_nothing_new_is_not_a_move():
    rest, at_once = {k: v for k, v in LEVEL.items() if k != "a"}, {"unknown": 0, "off": 0, "back": 0, "silent": 0}
    for seed in range(20):
        rng, st = random.Random(seed), sw.fresh(4)
        _feed(st, 80, rng, alive=set(LEVEL))
        calm = st["calm"]
        assert sw.step(st, {}, NOISE) is False and st["calm"] == calm
        at_once["unknown"] += any(_feed(st, 6, rng, rest))                      # nobody says whether "a" hears anything
        at_once["off"] += any(_feed(st, 6, rng, rest, alive=set(rest)))         # it hears nothing at all: it is off
        at_once["back"] += any(_feed(st, 6, rng, alive=set(LEVEL)))             # on again, and the device as it was
        at_once["silent"] += any(_feed(st, 6, rng, {k: v for k, v in LEVEL.items() if k in "cd"}, alive=set(LEVEL)))
    assert at_once["unknown"] <= 1 and at_once["off"] <= 1 and at_once["back"] <= 2 and at_once["silent"] >= 15, at_once
    # (The last: its two loudest are on, hear other things, and no longer hear this one.)


def test_where_a_device_is_heard_says_as_much_as_how_loud():
    """A weak tag: the next spot can have no receiver in common with the last one, or one that reads the same at both."""
    weak = {"e": -86.0, "f": -89.0, "g": -85.0}
    for moved, alive in (({"a": -84.0, "b": -90.0}, None),                          # others hear it now
                         ({"a": -84.0, "g": -85.0}, None),                          # ...and one that did, just as loud
                         ({"g": -85.0}, {"a", "b", "e", "f", "g"})):                # two that did no longer do, though on
        late = []
        for seed in range(20):
            rng, st = random.Random(seed), sw.fresh(4)
            _feed(st, 80, rng, weak, sd=1.5, alive=None if alive is None else set(weak) | alive)
            while not sw.settled(st):
                _feed(st, 1, rng, weak, sd=1.5, alive=None if alive is None else set(weak) | alive)
            got = _feed(st, 12, rng, moved, sd=1.5, alive=alive)
            late.append(got.index(True) if True in got else 99)
        assert sorted(late)[10] <= 4 and sum(n == 99 for n in late) <= 2, (moved, late)


def test_a_false_alarm_gives_back_what_was_known():
    """Somebody passes before a receiver: the alarm goes, and a moment later the signal is what it was."""
    again = went = 0
    for seed in range(20):
        rng, st = random.Random(seed), sw.fresh(4)
        _feed(st, 100, rng)
        while not sw.settled(st):
            _feed(st, 1, rng)
        for _ in range(8):
            sw.vote(st, "Den")
        if not any(_feed(st, 1, rng, {"a": -90.0, "b": -92.0, "c": -96.0}, miss=0.0)):
            continue
        went += 1
        assert not sw.settled(st) and not st["votes"]
        _feed(st, sw.BACK_WINDOWS * 4, rng)
        again += sw.settled(st) and st["votes"].count("Den") == 8
    assert went >= 15 and again >= 0.8 * went, (went, again)


def test_what_noise_usually_does_to_a_device_is_its_own():
    """Polls that fade together (a body near the phone, one every five seconds) are no string of small moves."""
    settled = polls = 0
    for seed in range(10):                                          # ten hours at a poll every five seconds
        rng, st, fade = random.Random(seed), sw.fresh(8), {k: 0.0 for k in LEVEL}
        for i in range(720):
            fade = {k: 0.75 * v + 0.66 * rng.gauss(0.0, 2.5) for k, v in fade.items()}
            sw.step(st, {k: round(v + fade[k] + rng.gauss(0.0, 2.0)) for k, v in LEVEL.items() if rng.random() > 0.2}, NOISE)
            if i >= 60:
                polls, settled = polls + 1, settled + sw.settled(st)
    assert settled > 0.75 * polls


def test_nothing_is_kept_of_a_device_but_its_last_few_minutes():
    rng, st = random.Random(3), sw.fresh(4)
    for _ in range(3000):
        _feed(st, 1, rng)
        sw.floor(st, {"main": -60.0, "upper": -66.0}, "main", 6.0)
        sw.vote(st, "Den")
    assert len(st["last"]) <= 4 and set(st["ref"]) == set(st["now"]) == set(LEVEL)
    assert all(r[0] <= sw.REF_WINDOWS * 4 and r[3] <= sw.REF_WINDOWS * 4 for r in st["ref"].values())
    assert len(st["looks"]) == sw.KEEP_WINDOWS and all(n <= 4 for n, _sums in st["looks"]) and len(st["votes"]) == sw.KEEP_WINDOWS * 4


# ── what everything since says together ──────────────────────────────────────

def _settled(window=4):
    st = sw.fresh(window)
    st["calm"] = sw.SETTLED_WINDOWS * window
    return st


def test_until_it_is_settled_a_device_is_as_it_is_without_this():
    st = sw.fresh(4)
    assert sw.floor(st, {"main": -60.0, "upper": -90.0}, "upper", 6.0) is None
    assert sw.allows(st, "Den", "Loft") is True


def test_one_swing_does_not_change_the_floor_and_a_wrong_one_is_put_right():
    st = _settled()
    for _ in range(20):
        assert sw.floor(st, {"main": -70.0, "upper": -73.0}, "main", 6.0) == "main"
    for _ in range(3):              # three polls far louder upstairs: on their own they would have been a floor change
        assert sw.floor(st, {"main": -72.0, "upper": -63.0}, "main", 6.0) == "main"
    # The other way round: shown upstairs by some swing long ago, the main floor 3 dB louder on average. One look would
    # need 6 dB; all of them together need less the more there are.
    st, got = _settled(), []
    for _ in range(60):
        got.append(sw.floor(st, {"main": -70.0, "upper": -73.0}, "upper", 6.0))
    assert got[0] == "upper" and got[-1] == "main" and _changes(got) == 1 and got.index("main") >= 8
    # And whatever was heard before, two windows of a clear lead are enough: a move its signal did not show.
    st = _settled()
    for _ in range(60):
        assert sw.floor(st, {"main": -70.0, "upper": -90.0}, "main", 6.0) == "main"
    got = [sw.floor(st, {"main": -75.0, "upper": -68.0}, "main", 6.0) for _ in range(16)]
    assert got.index("upper") < (sw.RECENT_WINDOWS + 1) * 4
    # A floor a hair louder than the one it is on is no reason to change it.
    st = _settled()
    assert {sw.floor(st, {"main": -70.0, "upper": -71.5}, "upper", 6.0) for _ in range(500)} == {"upper"}


def test_a_new_room_has_to_lead_by_more_than_chance_and_a_new_floors_rooms_start_level():
    st = _settled()
    for room in ["Den", "Hall"] * 12 + ["Hall"] * 2:
        sw.vote(st, room)
    assert sw.allows(st, "Den", "Hall") is False            # half and half: a wall it lies beside
    for _ in range(sw.VOTE_WINDOWS * 4 - 2):
        sw.vote(st, "Hall")
    assert sw.allows(st, "Den", "Hall") is True             # never held longer than this
    st = _settled()
    for _ in range(20):
        sw.vote(st, "Loft")
    while sw.floor(st, {"main": -70.0, "upper": -75.0}, "upper", 6.0) != "main":
        pass
    for _ in range(4):
        sw.vote(st, "Den")
    assert sw.allows(st, "Loft", "Den") is True


USUAL_FLOORS = {"main": -70.0, "upper": -78.0}


def _sixty_polls_on_main():
    st = _settled()
    for _ in range(60):
        assert sw.floor(st, USUAL_FLOORS, "main", 6.0) == "main"
    return st


def test_a_floor_left_out_of_a_poll_says_nothing_there():
    """Each floor's sum was divided by every poll, so a poll that scored no number for a floor counted it at 0 dB, louder
    than any real score (a review, 2026-12-22). A floor heard once took a still device there, and the room it held let go."""
    st = _sixty_polls_on_main()
    for room in ["Den", "Hall"] * 12:
        sw.vote(st, room)
    assert sw.allows(st, "Den", "Hall") is False                                # half and half: held
    assert sw.floor(st, {**USUAL_FLOORS, "basement": -95.0}, "main", 6.0) == "main"   # heard there once, faintly
    assert sw.means(st) == {"main": -70.0, "upper": -78.0, "basement": -95.0}
    assert sw.allows(st, "Den", "Hall") is False                                # ...and the room it holds still is
    # Heard there on every third poll, 25 dB behind each time: on the other polls it says nothing.
    st = _settled()
    assert {sw.floor(st, {**USUAL_FLOORS, **({"basement": -95.0} if i % 3 == 0 else {})}, "main", 6.0)
            for i in range(600)} == {"main"}
    # A floor's first room drawn: it is scored on every poll from then on, though nothing on it hears the device.
    st, silent = _sixty_polls_on_main(), loud_indoors({}, {"basement"})
    assert {sw.floor(st, {**USUAL_FLOORS, **silent}, "main", 6.0) for _ in range(60)} == {"main"}
    # A floor scored once is one look, however long the others were heard: a 4 dB swing is not the 6 dB one look needs.
    st = _sixty_polls_on_main()
    assert sw.floor(st, {**USUAL_FLOORS, "basement": -66.0}, "main", 6.0) == "main"
    # And one scored only lately but clearly ahead in each of the last windows is taken as soon as any other.
    st = _sixty_polls_on_main()
    got = [sw.floor(st, {"main": -75.0, "upper": -78.0, "basement": -65.0}, "main", 6.0) for _ in range(16)]
    assert got.index("basement") < (sw.RECENT_WINDOWS + 1) * 4


def test_after_a_gap_the_first_readings_say_whether_it_is_where_it_was():
    rng, st = random.Random(4), sw.fresh(4)
    _feed(st, 40, rng)
    assert sw.same_as_before(st, {"a": -63.0, "b": -70.0}, NOISE) is True
    assert sw.same_as_before(st, {"a": -85.0, "b": -55.0}, NOISE) is False
    assert sw.same_as_before(st, {"new": -70.0}, NOISE) is False     # nothing to compare with
    assert sw.same_as_before(None, {"a": -63.0}, NOISE) is False and sw.same_as_before(sw.fresh(4), {"a": -63.0}, NOISE) is False


# ── in a house, through real polls ───────────────────────────────────────────

# A thin floor between: at LEVEL_SPOT the main floor is about 3 dB ahead of the one above, as beside a stairwell.
THIN_FLOOR = replace(fs.EVEN, slab=3.0)
LEVEL_SPOT = (4.5, 1.5, "main")


def _walks(settings, house, stays, seeds=range(4), **kw):
    return [fs.walk(fs.coordinator(house, settings), house, stays, seed=s, **kw) for s in seeds]


def test_something_put_down_is_shown_on_its_own_floor_within_minutes_and_stays():
    stays = [(300, (9.0, 6.0, "upper")), (3000, LEVEL_SPOT)]
    was, now = (_walks(st, THIN_FLOOR, stays, noise=1.5) for st in ({}, ON))

    def late(rows):
        return next((r.t - 300 for r in rows if r.t >= 300 and r.floor == "main"), 3000.0)
    assert sum(map(late, now)) < 0.6 * sum(map(late, was))
    assert max(map(late, now)) <= 480
    assert all(_changes([r.floor for r in rows[40:]]) <= 1 for rows in now)
    assert sum(_changes([r.room for r in rows]) for rows in now) < 0.6 * sum(_changes([r.room for r in rows]) for rows in was)


@pytest.mark.parametrize("rest", [300, 2400])
def test_a_real_move_upstairs_shows_as_soon_as_it_did(rest):
    """After five minutes at rest and after forty: the move is noticed, and then everything is as without this."""
    stays = [(rest, (3.0, 2.0, "main")), (300, (9.0, 6.0, "upper"))]

    def late(rows):
        return next(r.t - rest for r in rows if r.t >= rest and r.floor == "upper")
    assert [late(r) for r in _walks(ON, fs.EVEN, stays)] == [late(r) for r in _walks({}, fs.EVEN, stays)]


def test_a_receiver_that_drops_out_moves_nothing_it_did_not_move_before():
    stays, off = [(3600, (4.0, 0.5, "main"))], {"a": (1200, 2400)}
    was, now = (_walks(st, THIN_FLOOR, stays, off=off) for st in ({}, ON))
    for a, b in zip(was, now):
        assert _changes([r.floor for r in b]) <= _changes([r.floor for r in a])
        assert _changes([r.room for r in b]) <= _changes([r.room for r in a])


def test_one_receiver_a_floor_and_no_calibration_points():
    for spot in ((3.0, 5.0, "main"), (8.0, 5.0, "upper")):
        for rows in _walks(ON, fs.ONE_EACH, [(1800, spot)], seeds=range(3)):
            assert {r.floor for r in rows[6:]} == {spot[2]}


def test_a_tag_heard_now_and_then_is_not_placed_afresh_each_time():
    """A tag outside, silent for a minute and a half every three: every time it was heard again its room was cleared and
    found again from whichever receiver heard it first."""
    quiet = [(k * 180 + 200, k * 180 + 290) for k in range(12)]
    was, now = (_walks(st, THIN_FLOOR, [(2400, (4.0, 0.5, "main"))], quiet=quiet) for st in ({}, ON))

    def cleared(rows):
        return sum(a.room is not None and b.room is None for a, b in zip(rows, rows[1:]))
    assert sum(map(cleared, now)) <= 0.4 * sum(map(cleared, was)) and sum(map(cleared, was)) >= 20


def test_gone_for_a_minute_and_back_elsewhere_it_is_placed_afresh():
    stays = [(700, (3.0, 2.0, "main")), (300, (9.0, 6.0, "upper"))]
    for rows in _walks(ON, fs.EVEN, stays, quiet=[(600, 700)]):
        assert next(r.t for r in rows if r.t >= 700 and r.floor == "upper") <= 730


@dataclass
class _Bare(fs.House):
    """A floor with nothing on it yet: no receiver placed there and no room drawn."""
    bare: str = ""

    @property
    def rooms(self) -> dict[str, dict]:
        return {r: g for r, g in super().rooms.items() if g["floor_id"] != self.bare}


def test_a_floor_set_up_while_a_device_lies_still_does_not_take_it_there():
    """The owner places the basement's receiver, which had heard the tag on the floor above all along, and draws its first
    room. The basement was in none of the polls judged together before and in every one after: it counted 0 dB in those
    before, so it led, and the tag was shown in the basement for a minute and a half, then moved back."""
    done = fs.House({**fs.EVEN.receivers, "z": (3.0, 2.0, "basement", 0.3)}, floors=("basement", "main", "upper"))
    spot = (3.0, 2.0, "main")
    for seed in range(3):
        coord = fs.coordinator(done, ON)
        model = coord.hass.data[DOMAIN][DATA_MODEL]
        model.h = _Bare(fs.EVEN.receivers, floors=done.floors, bare="basement")
        fs.walk(coord, done, [(900, spot)], seed=seed)
        assert coord._confirmed_room[fs.KEY] == "main 00" and sw.settled(coord._still[fs.KEY])
        model.h = done
        rows = fs.walk(coord, done, [(600, spot)], seed=seed + 10)
        assert {(r.floor, r.room) for r in rows} == {("main", "main 00")}, seed


class _LearnedWrong:
    """An adaptive learning store taught by PadSpan's own wrong answers: it is sure the device is in one room upstairs."""

    def __init__(self, room):
        self.room = room

    def maturity(self):
        return 1.0

    def score_rooms(self, ema, source_to_area):
        return {self.room: 0.95}

    def learned_floor_attenuation(self, *_a):
        return None

    def transition_prior(self, *_a):
        return {}

    def observe(self, *_a):
        return None

    def record_transition(self, *_a):
        return None

    record_bounce = record_floor_transition = record_transition


def test_adaptive_learning_that_learned_a_wrong_floor_does_not_take_a_still_thing_there():
    """A tag on the main floor was shown upstairs a whole evening: in a near tie, adaptive learning voted for the room it
    had learned from that same wrong answer, and the floor followed the room."""
    from custom_components.padspan_ha.const import DATA_ADAPTIVE, DOMAIN
    share = {}
    for name, settings in (("was", {}), ("now", ON)):
        n = ok = 0
        for seed in range(4):
            coord = fs.coordinator(THIN_FLOOR, {"adaptive_learning_enabled": True, **settings})
            coord.hass.data[DOMAIN][DATA_ADAPTIVE] = _LearnedWrong("upper 10")          # over the spot, with a receiver in it
            coord._room_corroborated = lambda _room: None
            rows = fs.walk(coord, THIN_FLOOR, [(2400, LEVEL_SPOT)], seed=seed)
            n, ok = n + len(rows), ok + sum(r.floor == "main" for r in rows)
        share[name] = ok / n
    assert share["was"] < 0.4 and share["now"] > 0.9


def test_a_settled_devices_room_is_on_its_floor_however_the_room_was_found(monkeypatch):
    """The solve lands in no drawn room this poll, so the strongest receiver names one, and it is the one upstairs."""
    candidate = {}
    for name, settings in (("was", {}), ("now", ON)):
        coord = fs.coordinator(THIN_FLOOR, settings)
        fs.walk(coord, THIN_FLOOR, [(300, LEVEL_SPOT)])
        if settings:
            coord._still[fs.KEY].update(calm=100, floor="main")
            monkeypatch.setattr(sw, "step", lambda *_a: False)
        monkeypatch.setattr(fs.Model, "beacon_room_from_geometry", lambda self, *_a: "")
        s2a, s2f = fs.Model(THIN_FLOOR).get_scanner_mappings()
        now = {s: v for s, v in THIN_FLOOR.heard(*LEVEL_SPOT).items()}
        coord._confirmed_room[fs.KEY] = None if not settings else "main 10"
        coord._smooth_room(fs.KEY, fs.KEY, {fs.KEY: {**now, "g": max(now.values()) + 12.0}}, s2a, 4, 3, s2f)
        candidate[name] = coord._room_floor_of(coord._last_candidate[fs.KEY]["candidate"])
        monkeypatch.undo()
    assert candidate == {"was": "upper", "now": "main"}


# ── nothing is held against what is heard (a review, 2026-12-15) ─────────────

# Three receivers upstairs at one end, two downstairs at the other: a weak tag is never heard by both lots.
APART = fs.House({"a": (11.0, 1.0, "main", 1.5), "b": (11.0, 7.0, "main", 1.5), "e": (1.0, 1.0, "upper", 1.5),
                  "f": (1.0, 7.0, "upper", 1.5), "g": (4.0, 4.0, "upper", 1.5)}, n=3.0, slab=12.0, strength=-72.0)


def _shown_after(rows, t0, spot, rooms):
    from custom_components.padspan_ha.model_store import room_from_geometry
    want = room_from_geometry(rooms, *spot)
    return next((r.t - t0 for r in rows if r.t >= t0 and r.room == want), 9999.0)


@pytest.mark.parametrize("noise", [1.0, 1.5, 2.5])
def test_a_weak_tag_carried_where_other_receivers_hear_it_is_not_left_behind(noise):
    """Upstairs three receivers heard it, downstairs two others do. With no receiver in common nothing was compared, so
    nothing had changed, and it was shown upstairs for hours."""
    stays = [(900, (1.5, 3.5, "upper")), (3600, (11.0, 3.0, "main"))]

    def late(rows):
        return next((r.t - 900 for r in rows if r.t >= 900 and r.floor == "main"), 9999.0)
    was, now = (sorted(map(late, _walks(st, APART, stays, seeds=range(6), noise=noise))) for st in ({}, ON))
    assert now[-1] <= was[-1] + 20.0 and was[-1] < 200.0, (was, now)


def test_a_move_the_signal_never_showed_is_not_held_long(monkeypatch):
    """The movement test says nothing at all: steady evidence for RECENT_WINDOWS (a floor) or VOTE_WINDOWS (a room) is enough."""
    real = sw.step

    def deaf(st, readings, noise, alive=None):
        kept = sw.CHANGED
        sw.CHANGED = 1e9
        try:
            return real(st, readings, noise, alive)
        finally:
            sw.CHANGED = kept
    stays = [(900, (3.0, 2.0, "main")), (900, (9.0, 6.0, "upper"))]
    was = _walks({}, fs.EVEN, stays)
    monkeypatch.setattr(sw, "step", deaf)
    for a, b in zip(was, _walks(ON, fs.EVEN, stays)):
        late = [next(r.t - 900 for r in rows if r.t >= 900 and r.floor == "upper") for rows in (a, b)]
        assert late[1] <= late[0] + (sw.RECENT_WINDOWS + 2) * sw.WINDOW_S
    for spot in ((9.0, 6.0, "main"), (1.0, 7.0, "main")):           # another room on the same floor
        stays = [(900, (3.0, 2.0, "main")), (900, spot)]
        for rows in _walks(ON, fs.EVEN, stays, seeds=range(3)):
            assert _shown_after(rows, 900, spot, fs.EVEN.rooms) <= 60 + (sw.VOTE_WINDOWS + 1) * sw.WINDOW_S


def test_one_shown_in_the_wrong_room_by_a_wall_does_not_stay_there():
    """Both put down a step from a wall and first shown on its other side. The room shown won every near tie twice, at the
    wall and again in the votes, so it was the wrong one for an hour."""
    from custom_components.padspan_ha.model_store import room_from_geometry
    for p, q, seed in (((5.4, 5.4, "main"), (7.7, 3.5, "upper"), 22), ((10.4, 2.5, "upper"), (4.3, 1.4, "main"), 208),
                       ((1.8, 3.2, "main"), (8.0, 1.1, "upper"), 21)):
        want = room_from_geometry(fs.EVEN.rooms, *q)
        rows = [r for r in fs.walk(fs.coordinator(fs.EVEN, ON), fs.EVEN, [(900, p), (1800, q)], seed=seed) if r.t >= 1500]
        assert sum(r.room == want for r in rows) >= 0.5 * len(rows), (q, want)


def test_too_few_receivers_to_judge_a_floor_hold_none(monkeypatch):
    """Two receivers hear it this poll: no floor is worked out, so the one before does not keep its rooms out."""
    coord = fs.coordinator(fs.EVEN, ON)
    fs.walk(coord, fs.EVEN, [(600, (9.0, 6.0, "upper"))])
    st = coord._still[fs.KEY]
    st.update(calm=100, floor="upper")
    monkeypatch.setattr(sw, "step", lambda *_a: False)          # and the movement test has noticed nothing
    s2a, s2f = fs.Model(fs.EVEN).get_scanner_mappings()
    coord._ema_rssi[fs.KEY] = {}
    coord._smooth_room(fs.KEY, fs.KEY, {fs.KEY: {"a": -60.0, "d": -64.0}}, s2a, 4, 3, s2f)
    assert coord._room_floor_of(coord._last_candidate[fs.KEY]["candidate"]) == "main" and coord._still[fs.KEY]["floor"] == ""


def test_weak_tags_show_their_moves_about_as_soon_as_without_it():
    """Thirty moves of tags so weak that most spots have no receiver in common."""
    weak, late = replace(fs.EVEN, strength=-78.0), {"was": [], "now": []}
    for seed in range(30):
        rng = random.Random(seed * 101 + 7)
        p, q = ((rng.uniform(0.5, 11.5), rng.uniform(0.5, 7.5), rng.choice(weak.floors)) for _ in range(2))
        both = {n: fs.walk(fs.coordinator(weak, st), weak, [(900, p), (600, q)], seed=seed) for n, st in (("was", {}), ("now", ON))}
        shown = {n: _shown_after(rows, 900, q, weak.rooms) for n, rows in both.items()}
        if 0.0 < shown["was"] < 600.0:
            for n, v in shown.items():
                late[n].append(v)
    was, now = sorted(late["was"]), sorted(late["now"])
    n = len(was)
    assert n >= 10 and now[n // 2] <= was[n // 2] + 20.0, (was, now)
    assert sum(b - a > 60.0 for a, b in zip(late["was"], late["now"])) <= 0.2 * n, (late["was"], late["now"])


@pytest.mark.parametrize("poll_s", [5.0, 10.0])
def test_it_holds_in_time_whatever_the_poll(poll_s):
    """The same still phone, polled every five seconds or every ten: settled nearly always, and hardly ever moved."""
    from tests import room_speed_sim as sim
    n, on, rooms = 0, 0, {"was": 0, "now": 0}
    for name, settings in (("was", {}), ("now", ON)):
        for seed in range(2):
            def look(t, coord, _bl):
                nonlocal n, on
                st = coord._still.get(sim.PHONE.address)
                if st and t > 300:
                    n, on = n + 1, on + sw.settled(st)
            rows = sim.run_walk(sim.PHONE, seed, settings=settings, fabric=True, stays=[sim.Stay("Bedroom", 6.5, 6.0, 2400)],
                                poll_s=poll_s, on_poll=look)
            rooms[name] += _changes([r for t, r in rows.shown if t > 120])
    assert on / n > 0.85 and rooms["now"] <= 0.5 * rooms["was"] and rooms["was"] >= 4


def test_settling_takes_as_long_whatever_the_room_change_delay():
    for delay in (10, 40, 300):
        coord = fs.coordinator(fs.EVEN, {**ON, "room_change_delay_s": delay})
        fs.walk(coord, fs.EVEN, [(400, (3.0, 2.0, "main"))], seed=3)
        assert coord._still[fs.KEY]["window"] * 10.0 == sw.WINDOW_S
    assert [sw.window_polls(s) for s in (1.0, 5.0, 10.0, 15.0, 60.0)] == [40, 8, 4, 3, 3]


def _with_learning(coord):
    from custom_components.padspan_ha.const import DATA_ADAPTIVE, DOMAIN
    ad = _LearnedWrong("nowhere")
    ad.filed = []
    ad.observe = lambda room, *_a: ad.filed.append(room)
    coord.hass.data[DOMAIN][DATA_ADAPTIVE] = ad
    coord._room_corroborated = lambda _room: None
    coord._adaptive_obs_quality_ok = lambda *_a: True
    return ad


def test_while_a_room_is_held_its_own_confidence_is_shown_and_nothing_is_learned():
    """The votes name the hall, the den is held: the den had the hall's share of them, 0.75, and its readings."""
    coord = fs.coordinator(fs.EVEN, {**ON, "adaptive_learning_enabled": True})
    ad = _with_learning(coord)
    rows = fs.walk(coord, fs.EVEN, [(600, (3.0, 2.0, "main"))], seed=2)
    den, hall = rows[-1].room, next(r for r in fs.EVEN.rooms if r.startswith("main") and r != rows[-1].room)
    st = coord._still[fs.KEY]
    st.update(calm=100)
    st["votes"].extend([den] * 8)
    coord._room_votes[fs.KEY].extend([den, hall, hall, hall])
    coord._adaptive_last_obs.clear()
    ad.filed.clear()
    s2a, s2f = fs.Model(fs.EVEN).get_scanner_mappings()
    heard = {s: v for s, v in fs.EVEN.heard(3.0, 2.0, "main").items()}
    real = coord.hass.data["padspan_ha"]["model"]
    real.beacon_room_from_geometry = lambda *_a: hall
    coord._spatial_smooth_xy.clear()
    coord._room_centroids = {}
    coord._room_centroids = real.room_centroids_m()
    coord._floor_rooms = {"main": {r: g for r, g in fs.EVEN.rooms.items() if r == hall}, "upper": {}}
    assert coord._smooth_room(fs.KEY, fs.KEY, {fs.KEY: heard}, s2a, 4, 3, s2f) == den          # held
    assert coord._room_confidence[fs.KEY] <= 0.25 and ad.filed == []


def test_a_room_that_is_gone_is_not_held():
    coord = fs.coordinator(fs.EVEN, ON)
    rows = fs.walk(coord, fs.EVEN, [(900, (3.0, 2.0, "main"))], seed=2)
    old = rows[-1].room
    coord._still[fs.KEY].update(calm=100)
    renamed = {("Study" if r == old else r): g for r, g in fs.EVEN.rooms.items()}
    house = replace(fs.EVEN)
    model = coord.hass.data["padspan_ha"]["model"]
    model.h = type("Renamed", (), {**{k: getattr(house, k) for k in ("receivers", "floors", "slab", "n", "strength", "walls")},
                                   "rooms": renamed, "base": house.base})()
    later = fs.walk(coord, house, [(200, (3.0, 2.0, "main"))], seed=4)
    assert next(r.t for r in later if r.room == "Study") <= 60


def test_off_is_the_default_and_leaves_no_trace():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["positioning_stay_put"] is False
    coord = fs.coordinator(fs.EVEN)
    fs.walk(coord, fs.EVEN, [(300, (3.0, 2.0, "main"))])
    assert coord._still == {} and coord._floor_house is None
    coord = fs.coordinator(fs.EVEN, ON)
    fs.walk(coord, fs.EVEN, [(300, (3.0, 2.0, "main"))])
    assert list(coord._still) == [fs.KEY]
    coord._evict_object(fs.KEY)
    assert coord._still == {}


def test_the_floor_held_is_the_shown_rooms_own():
    """A room with no receiver in it: _device_floor still names the floor the device was on before."""
    coord = fs.coordinator(fs.EVEN, ON)
    coord._floor_rooms = {"main": {"Garage": {}}, "upper": {"Loft": {}}}
    coord._confirmed_room["dev"], coord._device_floor["dev"] = "Garage", "upper"
    src = [("a", 0.0, 0.0, -70.0, "main"), ("b", 0.0, 0.0, -72.0, "main"), ("e", 0.0, 0.0, -68.0, "upper"), ("f", 0.0, 0.0, -70.0, "upper")]
    assert coord._select_floor("dev", src, "upper") == "upper"
    assert coord._judged_floor("dev", src, "upper", sw.fresh(4)) == "main"


def test_outdoors_is_left_as_it_is():
    """The loudest receivers are outside: the floor is the ordinary rule's, and a settled floor keeps no outdoor room out."""
    coord = fs.coordinator(fs.EVEN, ON)
    coord._floor_rooms = {"main": {"Den": {}}, "__outside__": {"Shed": {}}}
    coord._confirmed_room["dev"] = "Den"
    st = {**sw.fresh(4), "calm": 100, "floor": "main"}
    src = [("o", 0.0, 0.0, -50.0, "__outside__"), ("p", 0.0, 0.0, -55.0, "__outside__"), ("a", 0.0, 0.0, -80.0, "main"), ("b", 0.0, 0.0, -82.0, "main")]
    assert coord._judged_floor("dev", src, "main", st) == coord._select_floor("dev", src, "main") == "__outside__"
    assert st["floor"] == "" and not st["looks"]


def test_what_it_did_is_counted_for_the_house_s_own_devices_only(monkeypatch):
    from custom_components.padspan_ha import telemetry as T
    assert all(T.event_allowed(f"stay_put:{w}") for w in ("held", "corrected", "gap_kept")) and not T.event_allowed("stay_put:Garage")
    assert T._FEATURE_ON_ONLY["positioning_stay_put"] == "stay_put"
    got = []
    monkeypatch.setattr(T, "bump", lambda _h, name, n=1: got.append((name, n)))
    coord = fs.coordinator(fs.EVEN, ON)
    monkeypatch.setattr(PresenceCoordinator, "is_identified_object", lambda self, key: key == "mine")
    coord._stayed("mine", "held")
    coord._stayed("street", "held")
    coord._count_stay_put()
    assert got == [("stay_put:held", 1)] and coord._stay_did == []
