"""People in building's day count: different people over the last 24 hours.

A phone changes its rotating address about every 15 minutes, so a day of
addresses is many times its phones; visitor_log.py follows each phone across
its changes. These tests run evenings through it: one phone all evening is one,
guests coming and going are each one, a phone and its watch widen the range,
and what is older than a day is gone.
"""
from __future__ import annotations

import asyncio

from custom_components.padspan_ha import visitor_log as VL
from custom_components.padspan_ha.const import DOMAIN

T0 = 1_767_000_000.0
ROTATE_S = 900


class Device:
    """One phone or watch: here from `arrive` to `leave`, its address changing every ROTATE_S from `phase`."""

    def __init__(self, ident: str, fp: dict[str, float], arrive: float, leave: float, phase: float = 0.0) -> None:
        self.ident, self.fp, self.arrive, self.leave, self.phase = ident, fp, arrive, leave, phase

    def address(self, t: float) -> str | None:
        if not self.arrive <= t < self.leave:
            return None
        return f"{self.ident}#{int((t - self.arrive + self.phase) // ROTATE_S)}"


def evening(log: VL.VisitorLog, devices: list[Device], start: float, end: float, step: float = 60.0,
            people=lambda t: []) -> None:
    t = start
    while t < end:
        prints = {}
        for d in devices:
            a = d.address(t)
            if a:
                prints[a] = d.fp
        log.note(people(t), prints, {a: t for a in prints}, t)
        t += step


def own_receivers(i: int) -> dict[str, float]:
    """Receivers nobody else is heard by: never mistaken for another guest's phone."""
    return {f"r{i}": -60.0, f"q{i}": -72.0}


def test_one_phone_all_evening_is_one_however_often_it_changes_its_address():
    log = VL.VisitorLog(None)
    evening(log, [Device("a", {"s1": -60, "s2": -75}, T0, T0 + 3 * 3600, phase=120)], T0, T0 + 3 * 3600)
    assert len(log.addrs) >= 12          # a dozen addresses ...
    s = log.summary(T0 + 3 * 3600)
    assert s["phones"] == 1               # ... one phone
    assert (s["estimate"], s["low"], s["high"], s["peak"]) == (1, 1, 1, 1)


def test_two_phones_side_by_side_changing_at_different_times_are_two():
    log = VL.VisitorLog(None)
    devs = [Device("a", {"s1": -60, "s2": -75}, T0, T0 + 2 * 3600, phase=0),
            Device("b", {"s1": -62, "s2": -74}, T0, T0 + 2 * 3600, phase=400)]
    evening(log, devs, T0, T0 + 2 * 3600)
    s = log.summary(T0 + 2 * 3600)
    assert s["phones"] == 2 and s["high"] == 2


def test_guests_coming_and_going_are_each_followed_and_the_day_is_more_than_were_ever_in_at_once():
    """Twelve phones, one arriving every 20 minutes, each staying 90: never more than five in at once."""
    log = VL.VisitorLog(None)
    devs = [Device(f"g{i}", own_receivers(i), T0 + i * 1200, T0 + i * 1200 + 5400, phase=137 * i) for i in range(12)]
    end = T0 + 11 * 1200 + 5400 + 600
    evening(log, devs, T0, end)
    s = log.summary(end)
    assert s["phones"] == 12
    # Twelve devices: every one a person at the top, one guest in four with a watch as
    # well in the estimate, every guest with one at the bottom. At once: five devices.
    assert (s["estimate"], s["low"], s["high"]) == (10, 6, 12)
    assert s["peak"] == 4 and s["peak"] < s["estimate"]


def test_six_guests_each_with_a_phone_and_a_watch_are_inside_the_range():
    """Nothing on the air tells a watch from a phone: 12 devices, 6 people, at the bottom of the range."""
    log = VL.VisitorLog(None)
    devs = []
    for i in range(6):
        fp = own_receivers(i)
        devs.append(Device(f"p{i}", fp, T0 + i * 600, T0 + 4 * 3600, phase=50 * i))
        devs.append(Device(f"w{i}", fp, T0 + i * 600, T0 + 4 * 3600, phase=50 * i + 450))
    evening(log, devs, T0, T0 + 4 * 3600)
    s = log.summary(T0 + 4 * 3600)
    assert s["phones"] == 12
    assert s["low"] == 6 <= s["estimate"] <= s["high"] == 12


def test_the_old_address_still_in_the_estimates_two_minutes_is_not_a_second_device():
    log = VL.VisitorLog(None)
    log.note([], {"a#0": {"s1": -60, "s2": -70}}, {"a#0": T0}, T0)
    # Changed address 10 s later: the estimate still holds the old one, heard 70 s ago.
    log.note([], {"a#0": {"s1": -60, "s2": -70}, "a#1": {"s1": -61, "s2": -70}},
             {"a#0": T0 + 10, "a#1": T0 + 78}, T0 + 80)
    assert log.ticks[-1][2] == 1
    s = log.summary(T0 + 80)
    assert s["phones"] == 1 and s["peak"] == 1


def test_known_people_count_once_and_an_unplaced_ones_phone_is_theirs_not_a_strangers():
    log = VL.VisitorLog(None)
    people = lambda t: [{"name": "Alex", "room": "Kitchen"}, {"name": "Jordan", "room": None}]
    evening(log, [Device("jordans", {"s1": -60, "s2": -70}, T0, T0 + 3600)], T0, T0 + 3600, people=people)
    s = log.summary(T0 + 3600)
    assert s["known"] == ["Alex", "Jordan"] and s["absorbed"] == 1
    assert s["phones"] == 1 and s["others_high"] == 0
    assert (s["estimate"], s["low"], s["high"]) == (2, 2, 2)


def test_a_day_is_a_day_and_a_young_log_says_since_when():
    log = VL.VisitorLog(None)
    evening(log, [Device("old", own_receivers(1), T0, T0 + 3600)], T0, T0 + 3600)
    later = T0 + 30 * 3600
    evening(log, [Device("new", own_receivers(2), later, later + 3600)], later, later + 3600)
    s = log.summary(later + 3600)
    assert s["phones"] == 1 and not any(a.startswith("old") for a in log.addrs)
    assert s["full_day"] is False and s["since"] == later

    full = VL.VisitorLog(None)
    evening(full, [Device("x", own_receivers(3), T0, T0 + 25 * 3600)], T0, T0 + 25 * 3600, step=300)
    assert full.summary(T0 + 25 * 3600 - 300)["full_day"] is True


def test_an_address_that_can_link_nothing_more_keeps_only_its_times_and_link():
    log = VL.VisitorLog(None)
    evening(log, [Device("a", {"s1": -60, "s2": -75}, T0, T0 + 3 * 3600)], T0, T0 + 3 * 3600)
    old = [r for r in log.addrs.values() if T0 + 3 * 3600 - r["l"] > VL.FP_KEEP_S + 60]
    assert old and all(r["fp0"] == {} and r["fp1"] == {} for r in old)
    assert log.summary(T0 + 3 * 3600)["phones"] == 1


def test_estimates_closer_than_a_tick_add_no_tick():
    log = VL.VisitorLog(None)
    assert log.note([], {"a": {"s1": -60}}, {}, T0) is True
    assert log.note([], {"a": {"s1": -60}}, {}, T0 + 20) is False
    assert len(log.ticks) == 1
    assert VL.VisitorLog(None).summary(T0) is None


def test_the_file_comes_back_and_a_bad_row_in_it_is_left_out():
    log = VL.VisitorLog(None)
    evening(log, [Device("a", {"s1": -60, "s2": -75}, T0, T0 + 3600)], T0, T0 + 3600)
    data = log._data()
    data["addrs"]["broken"] = {"f": 1}
    data["known"]["Nobody"] = "x"

    class _Store:
        async def async_load(self):
            return data

    again = VL.VisitorLog(None)
    again.store = _Store()
    VL.time.time, real = (lambda: T0 + 3600), VL.time.time
    try:
        asyncio.new_event_loop().run_until_complete(again.async_load())
    finally:
        VL.time.time = real
    assert "broken" not in again.addrs and "Nobody" not in again.known
    assert again.summary(T0 + 3600)["phones"] == 1


def test_the_estimate_notes_its_phones_and_answers_with_the_day(monkeypatch):
    from tests.test_occupancy_people import SCANNERS, _ad, _estimate, _hass
    log = VL.VisitorLog(None)
    guest = [_ad("4F:49:7F:E7:CD:2B", "s3", -60, apple="Nearby Info"),
             _ad("4F:49:7F:E7:CD:2B", "s2", -85, apple="Nearby Info")]
    h = _hass(monkeypatch, ads=guest, scanners=SCANNERS)
    h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
    res = _estimate(h)
    v = res["visitors_24h"]
    assert v["phones"] == 1 and v["estimate"] == 1 and v["peak"] == 1
    assert list(log.addrs) == ["4F:49:7F:E7:CD:2B"]


def test_without_the_log_the_estimate_is_unchanged(monkeypatch):
    from tests.test_occupancy_people import _estimate, _the_house
    res = _estimate(_the_house(monkeypatch))
    assert res["visitors_24h"] is None and res["total_estimate"] == 2
