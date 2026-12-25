# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Held readings count in all of positioning (positioning_held_readings, off by default).

Two parts of one positioning system disagreed about which readings still count: room scoring holds a receiver's last
reading of a device through its silence grace, the signal map took nothing older than its 10 s window, so the map
often placed a device without the receiver beside it. The rule (PresenceCoordinator._held_longer / _held_after): the
map takes the same held readings the rest of positioning takes, each with its age; a receiver gone quiet about every
device it was hearing keeps its readings longer, to one bound; a hold ends once the device is clearly heard elsewhere.
A held reading is never a measurement: nothing learns from it or records it (_miss counts every poll it was not heard).
Off, every poll is as before; the fixture is one phone's polls cut from a recording, receivers renamed, with the floor
per poll of the code before.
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
from custom_components.padspan_ha import signal_map as _sm
from custom_components.padspan_ha import telemetry as _tm
from custom_components.padspan_ha.const import DATA_ADAPTIVE, DATA_CALIBRATION, DATA_SETTINGS, DOMAIN
from tests import floor_sim as F

_FIXTURE = Path(__file__).parent / "fixtures" / "held_reading_phone.json"
_ON = {"positioning_held_readings": True}


def _coord(on: bool, **settings):
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"kalman_q": 3.0, "kalman_r": 8.0, **(_ON if on else {}),
                                                               **settings})}}
    c = _pc.PresenceCoordinator(hass)
    c.update_interval = timedelta(seconds=10)
    c._pending_room_changes = []
    c._known_objs["K"] = {"user_label": "Phone", "identified": True}
    return c


def _note(c, heard: dict[str, set[str]] | set[str], t: float, floored: dict[str, set[str]] | None = None) -> None:
    """What each receiver heard this poll (_rx_note): a set of receivers that each heard some other device, or
    {receiver: the addresses it heard}; floored: adverts as faint as a receiver's minimum signal keeps out."""
    by = {s: {"OTHER"} for s in heard} if isinstance(heard, set) else heard
    ads = [{"address": a, "source": s, "rssi": -70, "age_s": 0.0, "last_seen": t} for s, adrs in by.items() for a in adrs]
    ads += [{"address": a, "source": s, "rssi": -97, "age_s": 0.0, "last_seen": t}
            for s, adrs in (floored or {}).items() for a in adrs]
    c._rx_note({"ble": {"advertisements": ads}}, {}, set(), 30.0, t)


def _poll(c, live: dict[str, float], t: float, s2a=None, s2f=None) -> None:
    c._smooth_room("K", "DEV", {"DEV": live}, s2a or {s: "" for s in "qxy"}, 6, 4, s2f or {}, set(), now=t)


def _stands(c, src: str) -> bool:
    """A reading that stands: heard this poll, or held and handed to the map (_held_after)."""
    return src in c._held_next.get("DEV", {}) or (src in c._ema_rssi.get("DEV", {})
                                                  and not c._silence_miss.get("DEV", {}).get(src, 0))


def _grace(c, src: str) -> int:
    g = c._advert_gap.get("DEV", {}).get(src, 0.0)
    return 2 if g <= 1.0 else max(2, min(12, math.ceil(_pc._SILENCE_GAPS * g)))


def _replay(on: bool) -> tuple[list[str], dict]:
    """The fixture's polls through the real smoothing and the receivers' floor pick, as _async_update_data feeds them
    (what each receiver heard, _rx_note, before the device's own smoothing), on the readings that stand."""
    fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    floors = fx["floors"]
    c = _coord(on)
    shown, out = "", []
    for t, live, quiet, _want in fx["polls"]:
        _note(c, set(floors) - set(quiet), 1000.0 + t)
        c._smooth_room("K", "DEV", {"DEV": live}, {r: "" for r in floors}, 6, 4, floors, set(), now=1000.0 + t)
        ema, miss = c._ema_rssi.get("DEV", {}), c._silence_miss.get("DEV", {})
        held = c._held_next.get("DEV", {})          # on: the held readings that stand, besides those heard now
        stand = ({r: v for r, v in ema.items() if not miss.get(r, 0) or r in held} if on
                 else {r: v for r, v in ema.items() if miss.get(r, 0) < _grace(c, r)})
        heard = [(r, 0.0, 0.0, v, floors[r]) for r, v in stand.items()]
        shown = (c._select_floor("K", heard, shown) if len(heard) >= 3 else shown) or shown
        out.append(shown)
    return out, fx


def test_off_every_poll_is_as_today() -> None:
    got, fx = _replay(False)
    assert got == [p[3] for p in fx["polls"]]


def test_on_the_phone_beside_a_receiver_that_goes_quiet_stays_on_its_floor() -> None:
    off, fx = _replay(False)
    on, _ = _replay(True)
    # The receivers' own pick (the signal map, which the live house mostly shows, is in the map test below and the
    # replay on the recording): each of the near receiver's silences about every device put it downstairs.
    assert off.count("upper") == 328
    assert on.count("upper") >= 375, on.count("upper")      # the rule before the review: 359
    flips = lambda s: sum(1 for a, b in zip(s, s[1:]) if a != b)   # noqa: E731
    assert flips(on) < flips(off)


def test_off_nothing_is_read_or_kept() -> None:
    c = _coord(False)
    _note(c, {"a"}, 0.0)
    _note(c, set(), 10.0)
    assert (c._rx_quiet, c._rx_rate, c._rx_last, c._rx_seen, c._held_for_map) == ({}, {}, {}, {}, {})
    assert c._held_longer("K", "DEV", {"a": -55.0}, {}, None) == ({}, frozenset())


# ── A1: a held reading is no measurement ─────────────────────────────────────────────────────────────────────────────

class _Learner:
    """Adaptive learning and the calibration points' match, as _smooth_room calls them: what each was handed."""

    def __init__(self) -> None:
        self.seen: list[dict] = []
        self.data = {"points": [{}] * 50}
        self.rf_trained = False

    def observe(self, room, floor, vec, *a, **k):
        self.seen.append(dict(vec))

    def knn_locate(self, vec, *a, **k):
        self.seen.append(dict(vec))

    def score_rooms(self, vec, *a, **k):
        self.seen.append(dict(vec))
        return {}

    def maturity(self):
        return 0.0

    def __getattr__(self, n):
        return lambda *a, **k: None


def test_a_held_reading_is_never_learned_matched_or_judged_as_heard() -> None:
    """q, beside the phone, heard it for 400 s and then went quiet about every device for 40 polls while x and y went on
    hearing it. On, q's reading stands (positioning), but adaptive learning, the calibration match, the novelty record
    and the receivers' reliability are handed only what was heard this poll. (Before the review's fix, q's -55 reached
    observe() as a live reading for as long as q stayed quiet.)"""
    for on in (False, True):
        c = _coord(on, adaptive_learning_enabled=True)
        ad = _Learner()
        c.hass.data[DOMAIN][DATA_ADAPTIVE] = ad
        c.hass.data[DOMAIN][DATA_CALIBRATION] = ad
        c._adaptive_obs_quality_ok = lambda *a, **k: True
        c._learned_ok = lambda *a, **k: True
        c._adaptive_saved = lambda *a, **k: None
        s2a, s2f = {"q": "Closet", "x": "Garage", "y": "Office"}, {"q": "upper", "x": "main", "y": "upper"}
        t = 0.0
        for _ in range(40):
            _note(c, {"q", "x", "y"}, t)
            _poll(c, {"q": -55.0, "x": -80.0, "y": -78.0}, t, s2a, s2f)
            t += 10.0
        n, agree = len(ad.seen), len(c._scanner_agree.get("q", ()))
        c._adaptive_last_obs["K"] = -1e9
        stood = 0
        for _ in range(20):
            _note(c, {"x", "y"}, t)
            _poll(c, {"x": -80.0, "y": -78.0}, t, s2a, s2f)
            stood += on and _stands(c, "q")
            t += 10.0
        late = ad.seen[n:]
        assert late and not any("q" in v for v in late), (on, late[:3])
        assert "q" not in c._adaptive_last_vec.get("K", {})
        assert c._silence_miss["DEV"].get("q", 99) >= 1          # it counts as not heard, every poll
        if on:
            assert stood == 20                                   # ...and still places the phone
            assert len(c._scanner_agree.get("q", ())) == agree   # the receivers' reliability judged no held reading
            assert set(c._reading_ages("DEV")) >= {"q"} and c._reading_ages("DEV")["q"] > 0.0


def test_a_held_reading_carries_its_age_to_the_object_and_its_sensor() -> None:
    from custom_components.padspan_ha import sensor as _sensor
    obj = {"_source_rssi": {"q": -55.0}, "_source_rssi_age_s": {"q": 40.0}, "age_s": 1.0, "room": "Closet"}

    class Sensor(_sensor.PadSpanScannerDistanceSensor):
        _obj = property(lambda self: obj)
        hass = property(lambda self: _coord(True).hass)
    s = Sensor.__new__(Sensor)
    s._source = "q"
    assert s.extra_state_attributes.get("rssi_age_s") == 40.0
    obj.pop("_source_rssi_age_s")
    assert "rssi_age_s" not in s.extra_state_attributes


# ── B2: gone quiet is the receiver's own habit ───────────────────────────────────────────────────────────────────────

def _steady_then_quiet(c, heard_by, quiet_polls: int, floored=None):
    """q heard every poll for 10 minutes (its usual gap one poll), then q's own record of what it heard (heard_by(t))."""
    t = 0.0
    for _ in range(60):
        _note(c, heard_by(t, True), t, floored)
        t += 10.0
    for _ in range(quiet_polls):
        _note(c, heard_by(t, False), t, floored)
        t += 10.0
    return t


def test_a_receiver_silent_about_every_device_beyond_its_usual_gap_is_quiet() -> None:
    c = _coord(True)
    _steady_then_quiet(c, lambda t, up: {"q", "x"} if up else {"x"}, 4)
    more, _ = c._held_longer("K", "DEV", {"q": -55.0, "x": -80.0}, {"x": -80.0}, ({"q": -55.0, "x": -80.0}, {"q": 3}))
    assert more == {"q": 3}                                       # 4 polls unheard and quiet, its usual gap one


def test_a_receiver_that_heard_only_this_device_is_never_quiet_for_it() -> None:
    """One with an include list, or a house with one device on the air: its silence is the device's own."""
    c = _coord(True)
    _steady_then_quiet(c, lambda t, up: {"q": {"DEV"}, "x": {"DEV"}} if up else {"x": {"DEV"}}, 6)
    assert c._held_longer("K", "DEV", {"q": -55.0, "x": -80.0}, {"x": -80.0}, ({"q": -55.0}, {}))[0] == {}


def test_a_receiver_that_hears_only_faint_devices_is_not_taken_for_quiet() -> None:
    """Readings under the receiver's minimum signal (scanner_min_rssi) are kept out of positioning, not out of what the
    receiver heard: q still hears its faint neighbours, so the phone's silence there is the phone's."""
    c = _coord(True)
    _steady_then_quiet(c, lambda t, up: {"q": {"DEV"}, "x": {"X"}} if up else {"x": {"X"}}, 6, floored={"q": {"FAINT"}})
    assert c._rx_quiet["q"] == 0
    assert c._held_longer("K", "DEV", {"q": -55.0, "x": -80.0}, {"x": -80.0}, ({"q": -55.0}, {}))[0] == {}


def test_a_receiver_that_reports_in_bursts_is_quiet_only_past_its_usual_gap() -> None:
    c = _coord(True)
    t = 0.0
    for k in range(361):                                          # an hour: it hears something one poll in four
        _note(c, {"q", "x"} if k % 4 == 0 else {"x"}, t)
        t += 10.0
    for k in range(1, 9):
        _note(c, {"x"}, t)
        t += 10.0
        more = c._held_longer("K", "DEV", {"q": -55.0}, {}, ({"q": -55.0}, {}))[0]
        assert ("q" in more) is (k > 4), (k, more)


# ── B3: the habit fades with time and one outage does not set it ──────────────────────────────────────────────────────

def test_one_outage_does_not_set_a_receivers_habit_and_an_old_one_is_forgotten() -> None:
    c = _coord(True)
    t = 0.0
    for _ in range(360):                                          # an hour heard every poll
        _note(c, {"q", "x"}, t)
        t += 10.0
    for _ in range(12):                                           # everything off for two minutes (an access point)
        _note(c, set(), t)
        t += 10.0
    r, w = c._rx_rate["q"]
    assert 1.0 / (r / w) < 1.1                                    # its usual gap is still about one poll
    for _ in range(360 * 6):                                      # six hours later: back to one, the outage forgotten
        _note(c, {"q", "x"}, t)
        t += 10.0
    r, w = c._rx_rate["q"]
    assert 1.0 / (r / w) < 1.001


# ── B4: one bound ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_no_reading_stands_past_the_one_bound_after_its_receiver_last_heard_it() -> None:
    """q heard every poll, then quiet about everything for six minutes, the phone still. Off, q's reading goes after its
    grace (20 s); on, it stands while q is quiet, and at _HELD_MAX_S after q last heard the phone it is gone: the
    normal grace does not start again on top of it."""
    for on in (False, True):
        c = _coord(on)
        t = 0.0
        for _ in range(60):
            _note(c, {"q", "x"}, t)
            _poll(c, {"q": -55.0, "x": -80.0}, t)
            t += 10.0
        last = t - 10.0
        stood = []
        for _ in range(36):
            _note(c, {"x"}, t)
            _poll(c, {"x": -80.0}, t)
            ema, miss = c._ema_rssi["DEV"], c._silence_miss["DEV"]
            standing = "q" in ema and miss.get("q", 0) < (_grace(c, "q") if not on else 10 ** 6) and (not on or _stands(c, "q"))
            stood.append((t - last, standing))
            t += 10.0
        longest = max((s for s, ok in stood if ok), default=0.0)
        assert longest == (10.0 if not on else _pc._HELD_MAX_S - 10.0), (on, longest)


# ── A hold ends once the device is clearly heard elsewhere ───────────────────────────────────────────────────────────

def test_a_hold_ends_when_another_receiver_hears_the_device_clearly_louder() -> None:
    c = _coord(True)
    t = 0.0
    for _ in range(60):
        _note(c, {"q", "x", "y"}, t)
        _poll(c, {"q": -55.0, "x": -80.0, "y": -78.0}, t)
        t += 10.0
    for _ in range(3):                                            # q quiet; x swings by 6 dB: nothing ends
        _note(c, {"x", "y"}, t)
        _poll(c, {"x": -74.0, "y": -78.0}, t)
        t += 10.0
        assert _stands(c, "q")
    for _ in range(4):                                            # x rises slowly past q's held -55 by 3 dB
        _note(c, {"x", "y"}, t)
        _poll(c, {"x": -50.0, "y": -78.0}, t)
        t += 10.0
    assert not _stands(c, "q")
    assert "held_elsewhere" in c._stay_did


def test_the_counts_say_how_each_hold_of_the_loudest_receiver_ended() -> None:
    c = _coord(True)
    t = 0.0
    for _ in range(30):
        _note(c, {"q", "x", "y"}, t)
        _poll(c, {"q": -55.0, "x": -80.0, "y": -78.0}, t)
        t += 10.0
    _note(c, {"x", "y"}, t)                                       # q misses one poll (not quiet yet) and is back
    _poll(c, {"x": -80.0, "y": -78.0}, t)
    _note(c, {"q", "x", "y"}, t + 10.0)
    _poll(c, {"q": -55.0, "x": -80.0, "y": -78.0}, t + 10.0)
    assert c._stay_did.count("held_back") == 1
    t += 20.0
    for _ in range(6):                                            # q hears others, not the phone: its grace runs out
        _note(c, {"q", "x", "y"}, t)
        _poll(c, {"x": -80.0, "y": -78.0}, t)
        t += 10.0
    assert c._stay_did.count("held_bound") == 1
    assert set(_tm.HELD_READINGS_WORDS) >= {w[len("held_"):] for w in c._stay_did if w.startswith("held_")}
    assert all(_tm.event_allowed(f"held_readings:{w}") for w in _tm.HELD_READINGS_WORDS)


def test_a_held_reading_that_decided_the_floor_is_counted() -> None:
    stand = {"q": -55.0, "x": -80.0, "y": -82.0}
    s2f, s2a = {"q": "upper", "x": "main", "y": "main"}, {"q": "Closet", "x": "Garage", "y": "Hall"}
    assert _pc.PresenceCoordinator._held_changed(stand, {"x": -80.0, "y": -82.0}, s2a, s2f) == (True, True)
    assert _pc.PresenceCoordinator._held_changed(stand, {"q": -55.0, "x": -80.0}, s2a, s2f) == (False, False)
    assert _pc.PresenceCoordinator._held_changed(stand, stand, s2a, s2f) == (False, False)


# ── The signal map takes the same held readings ──────────────────────────────────────────────────────────────────────

def test_the_map_is_handed_what_stood_with_its_age_only_with_the_switch_on() -> None:
    obj = {"key": "K", "kind": "ble", "address": "AA:00:00:00:00:01", "user_label": "Phone", "identified": True}
    for on in (False, True):
        c = _coord(on)
        c.signal = SimpleNamespace(now={})
        _note(c, set(), 0.0)
        c._held_for_map = {"AA:00:00:00:00:01": {"near": (-55.0, 2)}} if on else {}
        got = c._signal_devices([obj], {"AA:00:00:00:00:01": {"x": -80.0}}, {}, {})
        assert got == ({"K": ({"AA:00:00:00:00:01"}, {"x": -80.0}, {"near": (-55.0, 30.0)})} if on
                       else {"K": ({"AA:00:00:00:00:01"}, {"x": -80.0})})


def test_the_map_is_handed_the_held_readings_with_their_age_and_not_the_ones_just_heard() -> None:
    """A reading heard at the poll before is in the map's own packets; the smoothed value of it is not handed over."""
    c = _coord(True)
    for k in range(30):                                           # q heard it every poll, then goes quiet
        _note(c, {"q", "x"}, 10.0 * k)
        _poll(c, {"q": -55.0, "x": -80.0}, 10.0 * k)
    _note(c, {"x"}, 300.0)
    assert c._held_for_map == {"DEV": {}}
    _poll(c, {"x": -80.0}, 300.0)
    _note(c, {"x"}, 310.0)
    assert c._held_for_map == {"DEV": {"q": (-55.0, 1)}}
    _poll(c, {"x": -80.0}, 310.0)
    _note(c, {"x"}, 320.0)
    assert c._held_for_map["DEV"]["q"] == (-55.0, 2)
    _note(c, {"x"}, 330.0)                                        # a poll in which the device was not smoothed
    assert c._held_for_map == {}


def test_the_map_reading_takes_a_held_reading_only_where_it_has_nothing() -> None:
    loc = _sl.SignalLocator(MagicMock())
    one = {"a": -80.0, "b": -84.0}
    assert loc._reading(set(), 0.0, one) == one
    got = loc._reading(set(), 0.0, one, {"near": (-55.0, 20.0), "a": (-60.0, 10.0)})
    assert got == {"a": -80.0, "b": -84.0, "near": -55.0}


# ── A made-up house (floor_sim) with a signal map built in it ─────────────────────────────────────────────────────────
# A device upstairs beside receiver u, the floor's other receiver far off, two below heard through the floor. u reports
# in bursts: quiet 50 s of every minute, and some minutes out for over three. The map is made from a robovac's clean of
# every room (each half metre, what each receiver hears there), so it speaks everywhere.

_HOUSE = F.House({"u": (11.0, 6.0, "upper", 1.5), "v": (1.0, 1.0, "upper", 1.5), "b": (10.5, 6.0, "main", 2.4),
                  "a": (8.0, 6.0, "main", 1.5), "c": (2.0, 2.0, "main", 1.5)})
_UP = (10.5, 6.2, "upper")


def _bursts(t_end: float) -> list[tuple[float, float]]:
    out, t = [], 10.0
    while t < t_end:
        long = int(t) % 600 < 60
        out.append((t, t + (190.0 if long else 50.0)))
        t += 200.0 if long else 60.0
    return out


@pytest.fixture(scope="module")
def signal_map():
    h = _HOUSE
    rooms = [(name, h.floors.index(g["floor_id"]), g["points_m"]) for name, g in h.rooms.items()]
    rx = {s: (x, y, h.floors.index(f), z) for s, (x, y, f, z) in h.receivers.items()}
    ev = [(x, y, h.floors.index(f), 1.0, h.heard(x, y, f), 2.0, "robot:sim")
          for f in h.floors for x in [0.5 + i for i in range(12)] for y in [0.5 + j for j in range(8)]]
    return _sm.SignalMap(_sm.cells_of(rooms), rx, ev, [h.base(f) for f in h.floors]), list(h.floors)


def _with_map(coord, made, monkeypatch):
    # The map's steps on the house's clock (the poll's), not the wall clock: one walk is seconds of real time.
    monkeypatch.setattr(_sl, "time", SimpleNamespace(monotonic=lambda: _pc.time.monotonic(), time=lambda: 0.0))
    coord.signal.map, coord.signal.floors = made
    coord.signal.look = coord.signal._take = lambda: None
    coord.signal.on = lambda: True
    coord.signal._listen = lambda *a: None
    taken: dict[float, set[str]] = {}
    reading = coord.signal._reading

    def spy(adrs, t, one, held=None):       # the poll's reading (the one without held readings comes second)
        got = reading(adrs, t, one, held)
        taken.setdefault(t, set(got))
        return got
    coord.signal._reading = spy
    return coord, taken


def test_with_the_map_a_still_device_beside_a_bursting_receiver_keeps_its_floor(signal_map, monkeypatch) -> None:
    share, has_u = {}, {}
    for on in (False, True):
        coord, taken = _with_map(F.coordinator(_HOUSE, {"positioning_signal_map": True, **(_ON if on else {})}), signal_map,
                                  monkeypatch)
        rows = F.walk(coord, _HOUSE, [(1200, _UP)], off={"u": _bursts(1200)}, others=True, seed=1)
        rows = [r for r in rows if r.t >= 300]
        share[on] = sum(r.floor == "upper" for r in rows) / len(rows)
        late = [q for t, q in sorted(taken.items())][30:]
        has_u[on] = sum("u" in q for q in late) / max(1, len(late))
    # (Not the poll after each burst: there the map has the burst's packets, not the smoothed value. The made-up
    # house gives the map no packets of its own, so here it has nothing then.)
    assert has_u[False] < 0.4 and has_u[True] > 0.85, has_u
    assert share[True] >= share[False] and share[True] > 0.9, share


@pytest.mark.parametrize("dest", [(8.0, 6.6, "main"), (2.5, 2.5, "main")])
def test_with_the_map_a_device_carried_from_a_bursting_receiver_is_followed_within_the_votes_delay(signal_map, dest,
                                                                                                   monkeypatch) -> None:
    """The cost, measured in the house: from beside a receiver that reports in bursts, a device carried to a room where
    another receiver hears it is shown on its new floor about as soon as with the switch off."""
    leave, when = 907.0, {}
    for on in (False, True):
        coord, _taken = _with_map(F.coordinator(_HOUSE, {"positioning_signal_map": True, **(_ON if on else {})}), signal_map,
                                  monkeypatch)
        rows = F.walk(coord, _HOUSE, [(leave, _UP), (400, dest)], off={"u": _bursts(leave + 400)}, others=True, seed=3)
        when[on] = next(r.t for r in rows if r.t >= leave and r.floor == "main") - leave
    assert when[True] <= when[False] + 20.0, when


def test_the_report_counts_words_only_and_the_switch() -> None:
    root = Path(__file__).resolve().parent.parent
    assert _tm._FEATURE_ON_ONLY["positioning_held_readings"] == "held_readings"
    assert _tm.HELD_READINGS_EVENTS == {f"held_readings:{w}" for w in ("floor", "room", "back", "elsewhere", "bound")}
    assert all(_tm.event_allowed(e) for e in _tm.HELD_READINGS_EVENTS)
    assert not _tm.event_allowed("held_readings:Closet") and not _tm.event_allowed("quiet_receivers:kept")
    import importlib.util
    spec = importlib.util.spec_from_file_location("telemetry_summary", root / "server" / "telemetry_summary.py")
    summ = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summ)
    assert {k for k, _name in summ._HELD_READINGS} == _tm.HELD_READINGS_EVENTS
    lines = summ.held_readings_section({"a": {"features": {"held_readings": True}}, "b": {"features": {}}},
                                       [{"install_id": "a", "usage": {"held_readings:floor": 3, "held_readings:bound": 1}}])
    assert "on in 1 installs" in lines[0] and len(lines) == 3
    ib = (root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    assert "held_readings: " in ib and all(f'"{e}":' in ib for e in _tm.HELD_READINGS_EVENTS)
