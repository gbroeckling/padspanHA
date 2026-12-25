# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A receiver that goes quiet keeps its reading (positioning_quiet_receivers, off by default).

What ended the reading of the receiver beside a still device was evidence that said nothing about where the device
was: the receiver's own silence when it heard no device at all (it reports in bursts, or drops out), and the signal
map, which keeps no reading past 10 s. One rule in one place (PresenceCoordinator._quiet_receivers): such a receiver's
readings stand while its silence is no longer than it usually is, and the map reads them too. Off, every poll is as
before; the fixture is one phone's polls cut from a recording, receivers renamed, with origin/main's floor per poll.
"""

from __future__ import annotations

import json
import math
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import presence_coordinator as _pc
from custom_components.padspan_ha import signal_locator as _sl
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests import floor_sim as F

_FIXTURE = Path(__file__).parent / "fixtures" / "quiet_receiver_phone.json"
_ON = {"positioning_quiet_receivers": True}


def _coord(on: bool):
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"kalman_q": 3.0, "kalman_r": 8.0, **(_ON if on else {})})}}
    c = _pc.PresenceCoordinator(hass)
    c.update_interval = timedelta(seconds=10)
    c._pending_room_changes = []
    c._known_objs["K"] = {"user_label": "Phone", "identified": True}
    return c


def _grace(c, src: str) -> int:
    g = c._advert_gap.get("DEV", {}).get(src, 0.0)
    return 2 if g <= 1.0 else max(2, min(12, math.ceil(_pc._SILENCE_GAPS * g)))


def _replay(on: bool) -> tuple[list[str], dict]:
    """The fixture's polls through the real smoothing and the receivers' floor pick, as _async_update_data feeds them
    (the receivers that heard any device, _note_quiet_receivers, before the device's own smoothing)."""
    fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    floors = fx["floors"]
    c = _coord(on)
    shown, out = "", []
    for t, live, quiet, _want in fx["polls"]:
        c._note_quiet_receivers(set(floors) - set(quiet))
        c._smooth_room("K", "DEV", {"DEV": live}, {r: "" for r in floors}, 6, 4, floors, set(), now=1000.0 + t)
        ema, miss = c._ema_rssi.get("DEV", {}), c._silence_miss.get("DEV", {})
        heard = [(r, 0.0, 0.0, v, floors[r]) for r, v in ema.items() if miss.get(r, 0) < _grace(c, r)]
        shown = (c._select_floor("K", heard, shown) if len(heard) >= 3 else shown) or shown
        out.append(shown)
    return out, fx


def test_off_every_poll_is_as_today() -> None:
    got, fx = _replay(False)
    assert got == [p[3] for p in fx["polls"]]


def test_on_the_phone_beside_a_receiver_that_goes_quiet_stays_on_its_floor() -> None:
    off, fx = _replay(False)
    on, _ = _replay(True)
    n = len(fx["polls"])
    # Today 328 of 420 polls upstairs from its receivers: each of the near receiver's long silences put it downstairs
    # (6 times). With the choice 359, 5 times: the first long silences come before the receiver's habit is known, and
    # those beyond five minutes are let go. (This is the receivers' own pick; the signal map, which the live house
    # mostly shows, is where the choice does most: see the review's numbers.)
    assert off.count("upper") == 328
    assert on.count("upper") >= 355, on.count("upper")
    flips = lambda s: sum(1 for a, b in zip(s, s[1:]) if a != b)   # noqa: E731
    assert flips(on) < flips(off)
    assert on.count("upper") / n > off.count("upper") / n


def test_off_no_silence_is_set_aside() -> None:
    c = _coord(False)
    c._note_quiet_receivers({"a"})
    c._note_quiet_receivers(set())
    assert c._quiet_receivers({"a": -55.0, "b": -90.0}, {"b": -88.0}, False, 10.0) == frozenset()
    assert c._rx_quiet == {} and c._held_for_map == {}


def test_a_receivers_silence_is_its_own_only_as_long_as_its_habit() -> None:
    c = _coord(True)
    ema = {"q": -55.0, "x": -80.0}
    c._note_quiet_receivers({"x", "q"})
    for _ in range(5):                       # q goes quiet five polls, then is heard again
        c._note_quiet_receivers({"x"})
    c._note_quiet_receivers({"x", "q"})
    assert c._rx_quiet_long["q"] == 5.0
    for i in range(1, 16):                   # quiet again: kept up to 2.5 times its longest, 13 polls
        c._note_quiet_receivers({"x"})
        assert ("q" in c._quiet_receivers(ema, {"x": -80.0}, False, 10.0)) is (i <= 13), i
    c2 = _coord(True)                        # one that never went quiet before is judged as today
    c2._note_quiet_receivers({"q", "x"})
    c2._note_quiet_receivers({"x"})
    assert c2._quiet_receivers(ema, {"x": -80.0}, False, 10.0) == frozenset()
    # ...a move ends every hold, a quiet receiver's too; one heard this poll is not quiet; nothing heard, nothing held
    assert c._quiet_receivers(ema, {"x": -50.0}, True, 10.0) == frozenset()
    assert c._quiet_receivers(ema, {"q": -56.0, "x": -80.0}, False, 10.0) == frozenset()
    assert c._quiet_receivers({}, {}, False, 10.0) == frozenset()


def test_a_quiet_receivers_reading_neither_ages_nor_decays_but_grows_less_sure() -> None:
    """In the smoothing itself: q reported once, then heard no device for eight polls (its habit allows them). Off its
    reading decays past its grace; on it stands at what was heard, its miss count does not grow, its doubt does."""
    got = {}
    for on in (False, True):
        c = _coord(on)
        c._note_quiet_receivers({"q", "x"})
        c._rx_quiet_long = {"q": 10.0} if on else {}
        c._smooth_room("K", "DEV", {"DEV": {"q": -55.0, "x": -80.0}}, {"q": "", "x": ""}, 6, 4, {}, set(), now=0.0)
        p0 = c._kalman_p["DEV"]["q"]
        for k in range(1, 9):
            c._note_quiet_receivers({"x"})
            c._smooth_room("K", "DEV", {"DEV": {"x": -80.0}}, {"q": "", "x": ""}, 6, 4, {}, set(), now=10.0 * k)
        got[on] = (c._ema_rssi["DEV"].get("q"), c._silence_miss["DEV"].get("q"), c._kalman_p["DEV"].get("q", 0) > p0)
    assert got[True] == (-55.0, None, True)
    assert got[False][0] is None or got[False][0] < -70.0


def test_the_map_reads_only_what_the_last_poll_held() -> None:
    """A device that went away and came back hands the map nothing from before: only the poll before's held readings."""
    c = _coord(True)
    c._note_quiet_receivers({"q", "x"})
    c._smooth_room("K", "DEV", {"DEV": {"q": -55.0, "x": -80.0}}, {"q": "", "x": ""}, 6, 4, {}, set(), now=0.0)
    c._smooth_room("K", "DEV", {"DEV": {"x": -80.0}}, {"q": "", "x": ""}, 6, 4, {}, set(), now=10.0)
    c._note_quiet_receivers({"x"})
    assert c._held_for_map == {"DEV": {"q": -55.0}}
    c._note_quiet_receivers({"x"})           # a poll in which the device was not smoothed
    assert c._held_for_map == {}


def test_the_map_reading_takes_a_held_reading_only_where_it_has_nothing() -> None:
    loc = _sl.SignalLocator(MagicMock())
    one = {"a": -80.0, "b": -84.0}
    assert loc._reading(set(), 0.0, one) == one
    got = loc._reading(set(), 0.0, one, {"near": -55.0, "a": -60.0})
    assert got == {"a": -80.0, "b": -84.0, "near": -55.0} and loc._held_taken == 1


def test_the_map_is_handed_held_readings_only_with_the_choice_on() -> None:
    obj = {"key": "K", "kind": "ble", "address": "AA:00:00:00:00:01", "user_label": "Phone", "identified": True}
    for on in (False, True):
        c = _coord(on)
        c.signal = SimpleNamespace(now={})
        c._note_quiet_receivers(set())
        c._held_for_map = {"AA:00:00:00:00:01": {"near": -55.0}} if on else {}
        got = c._signal_devices([obj], {"AA:00:00:00:00:01": {"x": -80.0}}, {}, {})
        assert got == ({"K": ({"AA:00:00:00:00:01"}, {"x": -80.0}, {"near": -55.0})} if on
                       else {"K": ({"AA:00:00:00:00:01"}, {"x": -80.0})})


# A made-up house (floor_sim) like the case it was built for: a device upstairs beside receiver u, the floor's other
# receiver far off, two below heard through the floor. u reports in bursts: quiet 50 s of every minute, and some minutes
# out for over three.
_HOUSE = F.House({"u": (11.0, 6.0, "upper", 1.5), "v": (1.0, 1.0, "upper", 1.5), "b": (10.5, 6.0, "main", 2.4),
                  "a": (8.0, 6.0, "main", 1.5)})
_UP = (10.5, 6.2, "upper")


def _bursts(t_end: float) -> list[tuple[float, float]]:
    out, t = [], 10.0
    while t < t_end:
        long = int(t) % 600 < 60
        out.append((t, t + (190.0 if long else 50.0)))
        t += 200.0 if long else 60.0
    return out


def test_a_still_device_beside_a_bursting_receiver_keeps_its_floor() -> None:
    share = {}
    for on in (False, True):
        rows = F.walk(F.coordinator(_HOUSE, _ON if on else {}), _HOUSE, [(1200, _UP)], off={"u": _bursts(1200)},
                      others=True, seed=1)
        rows = [r for r in rows if r.t >= 300]
        share[on] = sum(r.floor == "upper" for r in rows) / len(rows)
    assert share[False] < 0.6 and share[True] > 0.9, share


@pytest.mark.parametrize("dest", [(8.0, 6.6, "main"), (2.0, 6.0, "main")])
def test_a_device_carried_away_from_a_steady_receiver_is_followed_as_today(dest) -> None:
    """With the receiver beside it heard steadily, the choice changes nothing: the same polls, the same answers."""
    got = []
    for on in (False, True):
        rows = F.walk(F.coordinator(_HOUSE, _ON if on else {}), _HOUSE, [(600, _UP), (300, dest)], others=True, seed=2)
        got.append([(r.room, r.floor) for r in rows])
    assert got[0] == got[1]


def test_a_device_carried_from_a_bursting_receiver_to_another_receiver_is_followed_as_from_a_steady_one() -> None:
    """The cost the choice has, measured: from beside a receiver that reports in bursts, a device carried to where
    another receiver hears it clearly closer is shown there about as soon as from beside a steady one. (Carried to where
    no receiver hears it closer, it waits for the near receiver's own readings: minutes, not seconds.)"""
    dest = (8.0, 6.6, "main")
    leave = 907.0
    steady = F.walk(F.coordinator(_HOUSE, _ON), _HOUSE, [(leave, _UP), (300, dest)], others=True, seed=3)
    burst = F.walk(F.coordinator(_HOUSE, _ON), _HOUSE, [(leave, _UP), (300, dest)], off={"u": _bursts(leave + 300)},
                   others=True, seed=3)
    when = [next(r.t for r in rows if r.t >= leave and r.floor == "main") - leave for rows in (steady, burst)]
    assert when[1] <= when[0] + 20.0, when
