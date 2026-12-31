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
    for k in range(1, 4):                       # a#1 heard on, till the two are judged
        log.note([], {"a#1": {"s1": -61, "s2": -70}}, {"a#1": T0 + 80 + 60 * k}, T0 + 80 + 60 * k)
    assert log.ticks[1][2] == 1
    s = log.summary(T0 + 260)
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
    now = [T0]
    monkeypatch.setattr(_time, "time", lambda: now[0])
    h = _hass(monkeypatch, ads=guest, scanners=SCANNERS)
    h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
    assert _estimate(h)["visitors_24h"]["phones"] == 0        # not judged yet (B2)
    now[0] += VL.JUDGED_S
    v = _estimate(h)["visitors_24h"]
    assert v["phones"] == 1 and v["estimate"] == 1 and v["peak"] == 1
    assert list(log.addrs) == ["4F:49:7F:E7:CD:2B"]


def test_without_the_log_the_estimate_is_unchanged(monkeypatch):
    from tests.test_occupancy_people import _estimate, _the_house
    res = _estimate(_the_house(monkeypatch))
    assert res["visitors_24h"] is None and res["total_estimate"] == 2


# ── The independent review of a21d4476d: each of these failed there ──
# Every call below goes the way ws_occupancy.compute_occupancy_estimate goes:
# note(), then summary(), on every estimate, whether or not the note became a tick.

import time as _time  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from custom_components.padspan_ha.const import DATA_SETTINGS  # noqa: E402

FP_A = {"s1": -60.0, "s2": -70.0}
FP_X = {"s1": -61.0, "s2": -71.0}     # the next guest, a metre away


def ask(log, now, seen, claimed=()):
    """One occupancy estimate. seen: {address: (fingerprint, last heard)}."""
    log.note([], {a: fp for a, (fp, _h) in seen.items()}, {a: h for a, (_fp, h) in seen.items()}, now,
             **({"claimed": claimed} if claimed else {}))
    return log.summary(now)


def _two_phones(between_ticks_at: float, a_gap: float):
    """Guest A (address A0, then A1 from T+400) and guest X (X0, then X1 from T-1), side by side.
    At the tick at T, A0's freshest advert is a_gap seconds old. Someone else asks between_ticks_at seconds
    after that tick (a second screen, the card clicked, the Atlas's room sheet)."""
    log = VL.VisitorLog(None)
    T = T0 + 600
    ask(log, T - 60, {"A0": (FP_A, T - 61), "X0": (FP_X, T - 61)})
    ask(log, T, {"A0": (FP_A, T - a_gap), "X0": (FP_X, T - 2), "X1": (FP_X, T - 0.5)})
    x = T + between_ticks_at
    ask(log, x, {"A0": (FP_A, x - 1), "X0": (FP_X, T - 2), "X1": (FP_X, x - 1)})
    for k in range(1, 16):
        t = T + 60 * k
        seen = {"X1": (FP_X, t - 1)}
        if t - (T - 2) <= 120:
            seen["X0"] = (FP_X, T - 2)
        if t < T + 400:
            seen["A0"] = (FP_A, t - 1)
        else:
            seen["A1"] = (FP_A, t - 1)
            if t - (T + 399) <= 120:
                seen["A0"] = (FP_A, T + 399)
        s = ask(log, t, seen)
    return s


def test_control_with_no_call_between_ticks_two_phones_are_two():
    assert _two_phones(between_ticks_at=0.0, a_gap=3.0)["phones"] == 2


def test_the_card_clicked_48_s_after_a_tick_does_not_make_a_third_phone():
    """A1: summary() between ticks judged A0 ended on the tick's stale times and handed it X's new address."""
    assert _two_phones(between_ticks_at=48.0, a_gap=3.0)["phones"] == 2


def test_one_overview_screen_polling_at_30_s_does_not_make_a_third_phone():
    assert _two_phones(between_ticks_at=30.0, a_gap=16.0)["phones"] == 2


def test_a_phone_silent_for_40_s_across_its_address_change_is_one_phone():
    """B4: an address change inside a silence of 40 s (a bag, a coat room) is still one phone. (The review's
    first version had 70 s; a silence that long is the "out of reach counts again" the card states.)"""
    log = VL.VisitorLog(None)
    t = T0
    while t <= T0 + 600:
        ask(log, t, {"A0": (FP_A, t - 1)})
        t += 60
    last = T0 + 599
    while t <= T0 + 1800:                                      # silent 40 s, then A1
        seen = {}
        if t - last <= 120:
            seen["A0"] = (FP_A, last)
        seen["A1"] = (FP_A, last + 40 if t == T0 + 660 else t - 1)
        ask(log, t, seen)
        t += 60
    assert log.summary(t)["phones"] == 1


def test_a_known_phones_new_address_seen_before_padspan_claims_it_is_not_a_guest_for_the_day(monkeypatch):
    """B2: the presence coordinator resolves an IRK phone's new address at its next poll; an estimate in
    between saw it unclaimed. Once claimed it leaves the log."""
    from tests.test_occupancy_people import SCANNERS, _ad, _estimate, _hass, _obj
    now = [T0]
    monkeypatch.setattr(_time, "time", lambda: now[0])
    log = VL.VisitorLog(None)
    OLD, NEW = "4F:49:7F:E7:CD:2B", "5A:11:22:33:44:55"

    def ads(addr):
        return [_ad(addr, "s1", -60, apple="Nearby Info"), _ad(addr, "s2", -70, apple="Nearby Info")]

    def house(addr, every):
        h = _hass(monkeypatch, ads=ads(NEW), scanners=SCANNERS, objects={
            "private:p": _obj("private:p", "private_ble", label="Phone", room="Kitchen", address=addr,
                              all_addresses=every)})
        h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
        return h

    _estimate(house(OLD, [OLD]))             # the coordinator's last poll still has the old address
    for k in range(1, 10):
        now[0] = T0 + 60 * k
        v = _estimate(house(NEW, [OLD, NEW]))["visitors_24h"]
    assert v["phones"] == 0 and v["estimate"] == 1, v


def test_a_known_person_whose_phone_is_seen_before_home_assistant_says_home_is_one_person(monkeypatch):
    """B3: heard as a phone of its own ("iPhone") before the person is home, then as the person: one."""
    from tests.test_occupancy_people import PERSONS, SCANNERS, TRACKERS, _estimate, _hass, _obj, _person
    now = [T0]
    monkeypatch.setattr(_time, "time", lambda: now[0])
    log = VL.VisitorLog(None)
    phone = _obj("private:jordan", "private_ble", name="iPhone", room="Kitchen", address="4F:49:7F:E7:CD:2B")
    away = _person("person.jordan", "Jordan", "device_tracker.iphone", state="not_home")
    for k, person in enumerate([away, away, PERSONS[2], PERSONS[2], PERSONS[2]]):
        now[0] = T0 + 60 * k
        h = _hass(monkeypatch, persons=[person], trackers=TRACKERS, objects={"private:jordan": dict(phone)},
                  scanners=SCANNERS)
        h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
        res = _estimate(h)
        assert res["total_estimate"] == 1          # the live count is right every minute
    v = res["visitors_24h"]
    assert v["estimate"] == 1 and v["known"] == ["Jordan"], v["known"]


# ── The review's fixes, one test each ──────────────────────────────────────

def test_after_a_restart_an_address_not_yet_heard_again_has_not_ended(monkeypatch):
    """A1, the start: silence is counted only from when this run began listening. A0, kept across the
    restart and not yet heard again, took X's new address at the first tick, and A's own next address
    then started a phone of its own."""
    before = VL.VisitorLog(None)
    T = T0 + 600
    for k in range(5):
        t = T0 + 360 + 60 * k
        ask(before, t, {"A0": (FP_A, t - 1), "X0": (FP_X, t - 1)})
    log = VL.VisitorLog(None)                     # Home Assistant restarted: the log as loaded
    log.known, log.addrs, log.ticks = before.known, before.addrs, before.ticks
    t = T + 100                                   # X changed address while it was down; A0 heard again at T+130
    ask(log, t, {"X1": (FP_X, t - 1)})
    for k in range(1, 12):
        t = T + 100 + 60 * k
        seen = {"X1": (FP_X, t - 1)}
        if t < T + 500:
            seen["A0"] = (FP_A, t - 1)
        else:
            seen["A1"] = (FP_A, t - 1)
            if t - (T + 499) <= 120:
                seen["A0"] = (FP_A, T + 499)
        s = ask(log, t, seen)
    assert s["phones"] == 2


class _Store:
    """Home Assistant's Store, written down."""

    def __init__(self, hass=None, version=1, key=""):
        self.key, self.saved, self.removed = key, [], 0

    async def async_load(self):
        return None

    async def async_save(self, data):
        import copy
        self.saved.append(copy.deepcopy(data))

    async def async_remove(self):
        self.removed += 1


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _event_helpers(monkeypatch, **fns):
    """homeassistant.helpers.event, with only what the test gives it."""
    import sys
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", SimpleNamespace(**fns))


def _house(monkeypatch, on: bool):
    sampler = {"started": 0, "stopped": 0}

    def _interval(hass, fn, every):
        sampler["started"] += 1
        return lambda: sampler.__setitem__("stopped", sampler["stopped"] + 1)

    _event_helpers(monkeypatch, async_track_time_interval=_interval,
                   async_call_later=lambda hass, delay, cb: (lambda: None))
    stores: list[_Store] = []
    monkeypatch.setattr(VL, "Store", lambda hass, v, key: stores.append(_Store(hass, v, key)) or stores[-1])
    tasks: list = []
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={VL.SETTING: on})}},
                           async_create_task=lambda c: tasks.append(c))
    return hass, sampler, stores, tasks


def test_counting_is_off_by_default_and_then_nothing_runs_or_is_kept(monkeypatch):
    """A2: off (the default), no sampler, no log, no file."""
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS[VL.SETTING] is False
    hass, sampler, stores, _tasks = _house(monkeypatch, on=False)
    _run(VL.async_setup_visitor_log(hass))
    assert sampler["started"] == 0 and VL.get_visitor_log(hass) is None and not stores


def test_switched_on_it_starts_from_now_and_switched_off_it_removes_the_log(monkeypatch):
    """A2: on starts an empty log ("since" the first tick) and the sampler; off stops the sampler and
    removes the log, from memory and from disk."""
    monkeypatch.setattr(_time, "time", lambda: T0)
    hass, sampler, stores, tasks = _house(monkeypatch, on=True)
    _run(VL.async_apply_setting(hass))
    for c in tasks:
        c.close()                                  # the first estimate, at once (not run here)
    log = VL.get_visitor_log(hass)
    assert log is not None and sampler["started"] == 1 and log.started == T0
    log.note([], {"a": FP_A}, {}, T0 + 5)
    s = log.summary(T0 + 5)
    assert s["since"] == T0 + 5 and s["full_day"] is False

    hass.data[DOMAIN][DATA_SETTINGS].data[VL.SETTING] = False
    _run(VL.async_apply_setting(hass))
    assert VL.get_visitor_log(hass) is None and sampler["stopped"] == 1 and stores[-1].removed == 1


def test_the_log_is_saved_within_five_minutes_while_ticks_keep_coming(monkeypatch):
    """B1: a tick a minute against Store.async_delay_save's five minutes restarted its wait for ever, so
    nothing was written until a clean stop. Now one save is due five minutes after a change, whatever
    comes meanwhile."""
    later = []
    _event_helpers(monkeypatch, async_call_later=lambda hass, delay, cb: later.append((delay, cb)) or (lambda: None))
    monkeypatch.setattr(VL, "Store", _Store)
    tasks: list = []
    log = VL.VisitorLog(SimpleNamespace(data={}, async_create_task=lambda c: tasks.append(c)))
    for k in range(10):
        log.note([], {"a": FP_A}, {}, T0 + 60 * k)
    assert [d for d, _cb in later] == [VL.SAVE_DELAY_S]
    later[0][1]()                                   # five minutes on
    _run(tasks.pop())
    assert len(log.store.saved) == 1 and len(log.store.saved[0]["ticks"]) == 10
    log.note([], {"a": FP_A}, {}, T0 + 660)
    assert len(later) == 2                          # the next change has its own save


def test_an_address_claimed_after_it_was_linked_leaves_and_its_predecessor_links_again():
    """B2: a known phone's new address, seen a poll before PadSpan knew it, took a guest's ended address
    as its predecessor. Once claimed it leaves the log, and the guest's address waits for its own next."""
    log = VL.VisitorLog(None)
    for k in range(5):
        ask(log, T0 + 60 * k, {"A0": (FP_A, T0 + 60 * k - 1)})
    t = T0 + 300            # A0 last heard T0+250; A1 first 40 s later; K1 (a known phone's) nearer to A0 by chance
    near_a = {"s1": -61.0, "s2": -71.0}
    ask(log, t, {"A0": (FP_A, T0 + 250), "K1": (FP_A, t - 2), "A1": (near_a, T0 + 290)})
    assert log.addrs["K1"]["p"] == "A0" and log.addrs["A1"]["p"] is None
    ask(log, t + 60, {"K1": (FP_A, t + 59), "A1": (near_a, t + 59)}, claimed={"K1"})
    s = ask(log, t + 120, {"A1": (near_a, t + 119)}, claimed={"K1"})
    assert "K1" not in log.addrs and log.addrs["A1"]["p"] == "A0" and s["phones"] == 1


def test_a_real_count_scales_the_busiest_minute_by_this_logs_own_figure_at_that_minute():
    """B5: the owner's count at a busy moment against the log's own people figure at the nearest tick scales
    the busiest minute, an estimate shown apart. The count itself is a fact: the lower end is never under it,
    and the upper end is the day's count, never below the lower."""
    log = VL.VisitorLog(None)
    devs = [Device(f"g{i}", own_receivers(i), T0, T0 + 3600) for i in range(10)]
    evening(log, devs, T0, T0 + 3600)
    plain = log.summary(T0 + 3600)
    assert plain["scaled"] is None and plain["estimate"] == 8          # ten devices by one in four with a watch
    s = log.summary(T0 + 3600, [(T0 + 1810, 12)])                      # "12 here" at 30 minutes
    assert (s["scaled"], s["scaled_count"], s["scaled_at"], s["scaled_figure"]) == (12, 12, T0 + 1810, 8)
    # Ten devices at once, two to a person: at least 5; with the count of 12, at least 12.
    assert (s["at_least"], s["up_to"], plain["at_least"], plain["up_to"]) == (12, 12, 5, 8)
    assert (s["counted"], s["counted_at"], plain["counted"]) == (12, T0 + 1810, None)
    assert log.summary(T0 + 3600, [(T0 - 7200, 30)])["scaled"] is None   # before the log: not this day's


def test_a_count_for_one_room_does_not_scale_the_day(monkeypatch):
    """B5: Record the real count's history (settings.occupancy_training), whole-house counts only."""
    from datetime import datetime, timezone
    from tests.test_occupancy_people import SCANNERS, _ad, _estimate, _hass
    now = [T0]
    monkeypatch.setattr(_time, "time", lambda: now[0])
    log = VL.VisitorLog(None)
    guest = [_ad("4F:49:7F:E7:CD:2B", "s3", -60, apple="Nearby Info"), _ad("4F:49:7F:E7:CD:2B", "s2", -85, apple="Nearby Info")]
    iso = datetime.fromtimestamp(T0, timezone.utc).isoformat()
    for training, want in (([{"ts": iso, "actual": 3, "room": "Kitchen"}], None),
                           ([{"ts": iso, "actual": 3, "room": ""}], 3)):
        h = _hass(monkeypatch, ads=guest, scanners=SCANNERS, settings={"occupancy_training": training})
        h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
        now[0] = T0
        _estimate(h)
        now[0] = T0 + VL.JUDGED_S                 # the guest judged: the count's minute recounted to one
        assert _estimate(h)["visitors_24h"]["scaled"] == want


def test_most_at_once_does_not_count_an_address_and_the_one_carrying_it_on_as_two():
    """C1: for 45 s after a change both addresses are heard lately; once linked they are one device."""
    log = VL.VisitorLog(None)
    fp = {"s1": -60, "s2": -70}
    log.note([], {"a#0": fp}, {"a#0": T0 - 1}, T0)
    log.note([], {"a#0": fp, "a#1": fp}, {"a#0": T0 + 20, "a#1": T0 + 59}, T0 + 60)
    for k in range(2, 6):
        log.note([], {"a#1": fp}, {"a#1": T0 + 60 * k - 1}, T0 + 60 * k)
    assert log.addrs["a#1"]["p"] == "a#0"
    assert max(t[2] for t in log.ticks) == 1 and log.summary(T0 + 300)["peak"] == 1


def test_a_new_address_first_heard_by_fewer_receivers_still_links_once_they_hear_it():
    """C2: at first sight a new address is heard by two of the four receivers, a few dB under the old
    address's two-minute best; each receiver it lacked charged 20 dB, so its own phone failed to link."""
    log = VL.VisitorLog(None)
    full = {"s1": -60, "s2": -66, "s3": -72, "s4": -78}
    for k in range(4):
        log.note([], {"a#0": full}, {"a#0": T0 + 60 * k - 1}, T0 + 60 * k)
    thin = {"s1": -68, "s2": -74}                                # 8 dB under, two receivers
    log.note([], {"a#0": full, "a#1": thin}, {"a#0": T0 + 179, "a#1": T0 + 238}, T0 + 240)
    for k in range(5, 10):
        log.note([], {"a#1": full}, {"a#1": T0 + 60 * k - 1}, T0 + 60 * k)
    assert log.addrs["a#1"]["p"] == "a#0" and log.summary(T0 + 540)["phones"] == 1


def test_links_are_as_many_as_can_be_made_the_closest_breaking_ties():
    """C3: closest-first gave the earlier ended address the new address it was nearest by noise; the
    other ended address then had none in its window. Two phones counted three."""
    log = VL.VisitorLog(None)
    fa, fb = {"s1": -60, "s2": -70}, {"s1": -62, "s2": -73}
    ca, cb = {"s1": -63, "s2": -73}, {"s1": -61, "s2": -71}      # cb is nearer to fa than ca is
    log.note([], {"Ea": fa, "Eb": fb}, {"Ea": T0 - 1, "Eb": T0 - 1}, T0)
    log.note([], {"Ea": fa, "Eb": fb}, {"Ea": T0 + 59, "Eb": T0 + 59}, T0 + 60)
    log.note([], {"Ea": fa, "Eb": fb}, {"Ea": T0 + 119, "Eb": T0 + 119}, T0 + 120)
    log.note([], {"Ea": fa, "Eb": fb, "Ca": ca}, {"Ea": T0 + 150, "Eb": T0 + 179, "Ca": T0 + 160}, T0 + 180)
    log.note([], {"Ea": fa, "Eb": fb, "Ca": ca, "Cb": cb},
             {"Ea": T0 + 150, "Eb": T0 + 195, "Ca": T0 + 239, "Cb": T0 + 235}, T0 + 240)
    for k in range(5, 9):
        t = T0 + 60 * k
        log.note([], {"Ca": ca, "Cb": cb}, {"Ca": t - 1, "Cb": t - 1}, t)
    assert (log.addrs["Ca"]["p"], log.addrs["Cb"]["p"]) == ("Ea", "Eb")
    assert log.summary(T0 + 480)["phones"] == 2


def test_the_households_devices_heard_when_counting_began_are_left_out_along_their_chains():
    """C4: switched on, what the first tick hears is the household's (a watch, an iPad); followed across
    its address changes, it never counts as a guest. A known person home then, unplaced, is not taken as
    a guest's phone either."""
    log = VL.VisitorLog(None)
    log.start(T0)
    home = [{"name": "Alex", "entity_id": "person.alex", "room": None}]
    watch = Device("watch", own_receivers(1), T0, T0 + 4 * 3600, phase=300)
    guest = Device("guest", own_receivers(2), T0 + 3600, T0 + 3 * 3600, phase=100)
    evening(log, [watch, guest], T0, T0 + 4 * 3600, people=lambda t: home)
    s = log.summary(T0 + 4 * 3600)
    assert s["household"] == 1 and s["phones"] == 1 and s["absorbed"] == 0
    assert (s["estimate"], s["known"]) == (2, ["Alex"])            # Alex and the guest
    assert all(r["h"] for a, r in log.addrs.items() if a.startswith("watch"))


def test_a_row_of_the_wrong_kind_in_the_file_is_left_out_and_the_rest_kept():
    """C7: a time written as text made the load raise, so the feature never started and the file was
    never rewritten."""
    log = VL.VisitorLog(None)
    evening(log, [Device("a", {"s1": -60, "s2": -75}, T0, T0 + 3600)], T0, T0 + 3600)
    data = log._data()
    good = dict(next(iter(data["addrs"].values())))
    data["addrs"]["text time"] = {**good, "f": "yesterday"}
    data["addrs"]["text print"] = {**good, "fp0": {"s1": "-60"}}
    data["known"]["person.x"] = {"f": "x", "l": T0, "u": False, "n": "X", "k": [], "s": False}
    data["ticks"] = [list(t) for t in data["ticks"]] + [[T0 + 3600, "2", 0, 0]]

    class _S:
        async def async_load(self):
            return data

    again = VL.VisitorLog(None)
    again.store = _S()
    VL.time.time, real = (lambda: T0 + 3600), VL.time.time
    try:
        _run(again.async_load())
    finally:
        VL.time.time = real
    assert "text time" not in again.addrs and "text print" not in again.addrs and "person.x" not in again.known
    assert len(again.ticks) == len(log.ticks) and again.summary(T0 + 3600)["phones"] == 1


def test_an_address_from_long_before_a_restart_does_not_wait_across_it():
    """A1, the start: the wait across a restart is one address change at most; a log loaded after a day
    off does not hand yesterday's last addresses today's first ones."""
    before = VL.VisitorLog(None)
    for k in range(3):
        ask(before, T0 + 60 * k, {"A0": (FP_A, T0 + 60 * k - 1)})
    log = VL.VisitorLog(None)
    log.known, log.addrs, log.ticks = before.known, before.addrs, before.ticks
    t = T0 + 6 * 3600                             # six hours later
    for k in range(4):
        ask(log, t + 60 * k, {"B0": (FP_A, t + 60 * k - 1)})
    assert log.addrs["B0"]["p"] is None and log.summary(t + 180)["phones"] == 2


# ── The re-check of 47267f65a ──────────────────────────────────────────────

def test_link_window_is_the_silence_plus_one_tick():
    """B7: an ended address waits for its next only as long as that next needs to be noted."""
    assert VL.LINK_S == VL.DEAD_S + VL.SAMPLE_EVERY_S


def test_a_guest_leaving_while_another_arrives_by_the_same_door_are_two():
    """B7: L's last address ends at the door; A is first heard at the door 100 s later. No phone changes
    address: two people came. Waiting 180 s, L took A as its next."""
    log = VL.VisitorLog(None)
    door = {"s1": -66.0, "s2": -71.0}
    t = T0
    while t <= T0 + 1800:
        seen = {}
        if t <= T0 + 900:
            seen["L0"] = (door if t >= T0 + 840 else FP_A, min(t - 1, T0 + 899))
        elif t - (T0 + 899) <= 120:
            seen["L0"] = (door, T0 + 899)
        if t >= T0 + 1000:
            seen["A0"] = (door if t < T0 + 1100 else FP_X, t - 1)
        ask(log, t, seen)
        t += 60
    assert log.summary(t)["phones"] == 2


def test_after_a_restart_silence_counts_from_when_the_receivers_hear_again():
    """Restart grace: after a restart the receivers delivered nothing for two minutes. X changed address
    while Home Assistant was down; A kept its address, heard again 30 s after the receivers came back. Counted
    from the run's first tick, A0 had ended and took X's new address (nearest now): three phones for two."""
    log = VL.VisitorLog(None)
    T = T0 + 600
    t = T0
    while t <= T:
        ask(log, t, {"A0": (FP_A, t - 1), "X0": (FP_X, t - 1)})
        t += 60
    log.listen_from = None                           # a new run
    back = T + 120
    for k in range(20):
        t = back + 60 * k
        seen = {}
        if k >= 2:                                    # the receivers deliver again from back+120
            seen["X1"] = (FP_A, t - 1)
            if k >= 3:
                seen["A0"] = (FP_A, t - 1) if k < 12 else (FP_A, back + 659)
            if k >= 12:
                seen["A1"] = (FP_A, t - 1)
        ask(log, t, seen)
    assert log.listen_from == back + 120
    assert log.summary(t)["phones"] == 2


def test_the_day_is_scaled_by_the_count_taken_when_the_log_counted_most():
    """The scale: a count of 2 taken just after switching on, when the log's own figure was 1, doubled the
    whole evening. Of the counts in the window, the one at the busiest moment is used, not the latest."""
    log = VL.VisitorLog(None)
    for k in range(50):
        t = T0 + 60 * k
        seen = {"A0": (FP_A, t - 1)}
        if k < 35:                                    # guests arrive one a minute, and are gone by 35 minutes
            for g in range(min(k, 20)):
                seen[f"G{g}"] = ({f"r{g}": -60.0, f"q{g}": -70.0}, t - 1)
        ask(log, t, seen)
    counts = [(T0 + 5, 2), (T0 + 1500, 20), (T0 + 1700, 30), (T0 + 2900, 2)]
    s = log.summary(t, counts)
    assert s["scaled_count"] == 30 and s["scaled_at"] == T0 + 1700        # the latest of the busiest
    assert s["scaled"] == int(s["peak"] * 30 / s["scaled_figure"] + 0.5)
    assert s["at_least"] == s["counted"] == 30                            # the largest count: a fact
    alone = log.summary(t, [(T0 + 5, 2)])
    assert alone["scaled_figure"] == 1 and s["scaled_figure"] > 10       # the early count's figure was 1


def test_a_phones_key_is_kept_only_as_a_one_way_hash(monkeypatch):
    """An IRK phone's object key holds its IRK; the log needs only sameness, and its file goes into Home
    Assistant's backups while counting is on."""
    import json
    from tests.test_occupancy_people import SCANNERS, _estimate, _hass, _obj
    monkeypatch.setattr(_time, "time", lambda: T0)
    key = "irk:00112233445566778899aabbccddeeff"
    log = VL.VisitorLog(None)
    h = _hass(monkeypatch, scanners=SCANNERS, objects={key: _obj(key, "private_ble", name="iPhone", room="Kitchen",
                                                                 address="4F:49:7F:E7:CD:2B")})
    h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
    assert _estimate(h)["visitors_24h"]["estimate"] == 1
    text = json.dumps(log._data())
    assert "00112233445566778899aabbccddeeff" not in text and key not in text
    assert list(log.known) == ["key:" + VL._key_hash(key)]


def test_after_a_restart_an_address_delivered_two_minutes_late_is_not_taken_as_ended():
    """Restart grace (the re-check's probe): the receivers deliver X's new address at the first tick and A's
    unchanged address two minutes later; X now sits where A does. An address last heard before the run
    listened waits its silence plus a tick, as a new one does, so A0 does not take X1."""
    log = VL.VisitorLog(None)
    T = T0 + 600
    t = T0
    while t <= T:
        ask(log, t, {"A0": (FP_A, t - 1), "X0": (FP_X, t - 1)})
        t += 60
    log.listen_from = None
    back = T + 120
    t = back
    while t <= back + 1200:
        seen = {"X1": (FP_A, t - 1)}
        if t - back >= 120:
            if t < back + 600:
                seen["A0"] = (FP_A, t - 1)
            else:
                seen["A1"] = (FP_A, t - 1)
                if t - (back + 599) <= 120:
                    seen["A0"] = (FP_A, back + 599)
        if t < back + 30 and t - T <= 120:
            seen["X0"] = (FP_X, T - 1)
        ask(log, t, seen)
        t += 60
    assert log.summary(t)["phones"] == 2


# ── A device that comes and goes (the first house it ran on, 12-30) ──
# A Mac, an iPad or a watch on its charger takes a new address each time it
# wakes. There, one woke every one to six minutes with two addresses at once,
# each heard for seconds, now and then for ten minutes, and the day climbed by
# one or two at every wake more than LINK_S after the last, with nobody
# arriving. Synthetic, with that shape: no house's data.

import random as _random  # noqa: E402

WAKER = {"w1": -66.0, "w2": -75.0, "w3": -77.0}


def _wakes(seed: int, start: float, end: float, n: int = 2) -> list[tuple[float, float, list[str]]]:
    """A device that wakes after a silence of 40-400 s with n new addresses at once, each heard for 3-110 s,
    and once in ten wakes stays awake for ten minutes."""
    rnd, out, t, k = _random.Random(seed), [], start, 0
    while t < end:
        life = 600.0 if k % 10 == 9 else rnd.uniform(3, 110)
        out.append((t, t + life, [f"wake{k}.{i}" for i in range(n)]))
        t += life + rnd.uniform(40, 400)
        k += 1
    return out


def _day_of_wakes(log, wakes, start, end, others=(), people=lambda t: [], seed=1):
    """Ticks a minute apart; each address is in the estimate until 120 s after its last advert. `others`:
    Devices (heard all along, changing address every ROTATE_S)."""
    rnd = _random.Random(seed)
    t = start
    while t < end:
        seen = {}
        for first, last, addrs in wakes:
            if first <= t and t - last <= 120:
                for a in addrs:
                    seen[a] = ({k: v + rnd.uniform(-1, 1) for k, v in WAKER.items()}, min(t, last))
        for d in others:
            a = d.address(t)
            if a:
                seen[a] = (d.fp, t - 1)
                old = d.address(t - 120)
                if old and old != a:
                    seen[old] = (d.fp, d.arrive + (int(old.split("#")[1]) + 1) * ROTATE_S - d.phase - 1)
        log.note(people(t), {a: fp for a, (fp, _h) in seen.items()}, {a: h for a, (_fp, h) in seen.items()}, t)
        t += 60


def test_a_device_that_wakes_now_and_then_with_new_addresses_does_not_climb():
    """Three hours of a device that comes and goes, beside a guest's phone heard all along: two phones (the
    device, its two addresses at once a pair, and the guest's). A wake or an address change not yet judged does
    not count (B2); only a wake still awake when judged, before the device has come back twice, can show for a
    minute, its two addresses until both have ended (C3)."""
    log = VL.VisitorLog(None)
    end = T0 + 3 * 3600
    wakes = _wakes(3, T0, end - 600)
    guest = Device("guest", own_receivers(1), T0, end, phase=200)
    assert len(wakes) > 25                       # ... over fifty addresses
    minutes, t = [], T0
    while t < end:
        _day_of_wakes(log, wakes, t, t + 60, others=[guest])
        minutes.append(log.summary(t)["phones"])
        t += 60
    assert log.summary(end)["phones"] == 2
    assert max(minutes) <= 2 + 2 and sum(p > 2 for p in minutes) <= 2


def test_the_households_device_that_wakes_now_and_then_stays_the_households():
    """Switched on while the household's device is awake: every later wake is that device, not a guest."""
    log = VL.VisitorLog(None)
    log.start(T0)
    wakes = _wakes(5, T0 - 10, T0 + 4 * 3600 - 600)
    t = T0
    while t < T0 + 4 * 3600:
        _day_of_wakes(log, wakes, t, t + 60, seed=int(t))
        assert log.summary(t)["phones"] == 0, t - T0    # on the card at no minute either (B2)
        t += 60
    s = log.summary(T0 + 4 * 3600)
    assert s["phones"] == 0 and s["household"] == 1          # its two addresses at once: one device (C3)
    assert s["estimate"] == s["peak"] == 0
    assert max(t[2] for t in log.ticks) == 0     # not at any minute either


def test_a_guest_arriving_where_a_stranger_passed_or_a_device_woke_is_still_a_guest():
    """Somebody passing the door is heard for seconds; a guest arrives by that door five minutes later and
    stays. A device that comes and goes, quiet for ten minutes, is only taken by another that comes and goes:
    a guest heard all along is somebody new."""
    log = VL.VisitorLog(None)
    door = {"s1": -66.0, "s2": -71.0}
    passer = [(T0 + 100, T0 + 108, ["passer"])]
    guest = Device("guest", door, T0 + 400, T0 + 3600, phase=300)
    t = T0
    while t < T0 + 3600:
        seen = {}
        for first, last, addrs in passer:
            if first <= t and t - last <= 120:
                seen[addrs[0]] = (door, min(t, last))
        a = guest.address(t)
        if a:
            seen[a] = (door, t - 1)
        ask(log, t, seen)
        t += 60
    assert log.summary(t)["phones"] == 2


def _timed(log, wakes, end, step=60.0, start=T0):
    """Ticks every `step` from `start`; wakes: [(first, last, address)], one address each, heard from first to
    last, in the estimate until 120 s after."""
    t = start
    while t < end:
        seen = {a: (WAKER, min(t, last)) for first, last, a in wakes if first <= t and t - last <= 120}
        ask(log, t, seen)
        t += step
    return log.summary(end)


def test_a_device_whose_silence_fell_between_ticks_is_still_one_device():
    """B1: w1 and w2 are linked across a 70-s silence, but the tick after w1 came 31 s after its last advert, so
    nothing at a tick says the device went quiet. w2 then goes quiet with nothing carrying it on: the device
    has shown it comes and goes, whatever ticks fell in its silences, and is the one that went quiet before
    (w0). Judged by the ticks alone, w1-w2 stayed a device of its own all day."""
    log = VL.VisitorLog(None)
    wakes = [(T0, T0 + 20, "w0"), (T0 + 200, T0 + 209, "w1"), (T0 + 279, T0 + 372, "w2"), (T0 + 700, T0 + 710, "w3")]
    s = _timed(log, wakes, T0 + 1500)
    assert log.addrs["w2"]["p"] == "w1" and log.addrs["w1"]["p"] == "w0"
    assert s["phones"] == 1


def test_a_device_asleep_longer_than_an_hour_is_one_device_when_it_wakes():
    """B3: a Mac on power nap, awake 30 s every 90 minutes for eight hours. Its last address keeps its last
    fingerprint for the day, so each wake is the device back; with fingerprints gone after an hour each was a
    new one."""
    log = VL.VisitorLog(None)
    wakes = [(T0 + k * 5400, T0 + k * 5400 + 30, f"nap{k}") for k in range(6)]
    s = _timed(log, wakes, T0 + 6 * 5400)
    assert s["phones"] == 1
    old = [r for a, r in log.addrs.items() if a != "nap5"]
    assert all(r["fp0"] == {} and r["fp1"] == {} for r in old)        # the inner addresses keep no fingerprint
    assert log.addrs["nap5"]["fp1"]


def test_a_household_device_asleep_when_counting_began_is_the_households():
    """B4: switched on while the household's Mac sleeps; it wakes five minutes later and every few minutes
    after. What is heard while counting settles (one address change) is the household's."""
    log = VL.VisitorLog(None)
    log.start(T0)
    wakes = _wakes(7, T0 + 300, T0 + 3 * 3600 - 600)
    _day_of_wakes(log, wakes, T0, T0 + 3 * 3600)
    s = log.summary(T0 + 3 * 3600)
    assert s["phones"] == 0 and s["household"] == 1


def test_the_houses_own_drift_is_what_it_added_in_its_first_hour():
    """A1: two strangers' devices first heard in the first hour after switching on (the household alone, as
    the switch asks) are this house's drift; a guest arriving later is not. Shown once the hour is over."""
    log = VL.VisitorLog(None)
    log.start(T0)
    watch = Device("watch", own_receivers(1), T0, T0 + 3 * 3600, phase=300)
    drift = [Device(f"d{i}", own_receivers(2 + i), T0 + 1200 * (i + 1), T0 + 1200 * (i + 1) + 300) for i in range(2)]
    guest = Device("guest", own_receivers(9), T0 + 5000, T0 + 3 * 3600)
    evening(log, [watch, *drift], T0, T0 + 3500)
    assert log.summary(T0 + 3500)["drift"] is None
    evening(log, [watch, *drift, guest], T0 + 3500, T0 + 3 * 3600)
    s = log.summary(T0 + 3 * 3600)
    assert s["drift"] == 2 and s["phones"] == 3 and s["household"] == 1
    # At least: never more than two devices at a minute, the watch the household's: one device, which by two
    # to a person is nobody for sure. The drift does not reach it.
    assert s["at_least"] == 0 and s["peak"] <= s["up_to"] == s["estimate"]


# ── The lower end: a floor that keeps no identity (review of e7c42c169, A1) ──
# "At least" was the busiest minute of the log's own chains, and a household
# device whose chain broke after counting settled counted at every minute it
# was heard: 15 with 7 in the house. Now: at a minute, the known people plus
# every device heard then less the household's, two devices to a person.

def _floor_day(seed, guests=(), household_wakes=True, guest_wakes=(), end=T0 + 4 * 3600, people=lambda t: [],
               check=None):
    """Counting switched on at T0. The household: a device that comes and goes (two addresses at each wake) and
    two watches heard all along. guests: [(arrive, leave, devices 1 or 2)], each device a phone or watch heard
    all along in a room of its own; guest_wakes: [(arrive, leave)], a guest's own device that comes and goes.
    check(log, t, here): called every ten minutes with the guests in the house then."""
    log = VL.VisitorLog(None)
    log.start(T0)
    rnd = _random.Random(seed)
    others = [Device(f"hw{i}", own_receivers(40 + i), T0 - 3600, end, phase=rnd.uniform(0, 900)) for i in range(2)]
    for g, (a, l, n) in enumerate(guests):
        others += [Device(f"g{g}.{k}", own_receivers(g), a, l, phase=rnd.uniform(0, 900)) for k in range(n)]
    wakes = _wakes(seed, T0 - 300, end - 600) if household_wakes else []
    for g, (a, l) in enumerate(guest_wakes):
        wakes += [(f, la, [f"gw{g}.{x}" for x in ad]) for f, la, ad in _wakes(seed + 100 + g, a, l)]
    t = T0
    while t < end:
        _day_of_wakes(log, wakes, t, t + 60, others=others, people=people, seed=int(t))
        if check and int(t - T0) % 600 == 0:
            check(log, t + 60, sum(1 for a, l, _n in guests if a <= t < l) + sum(1 for a, l in guest_wakes if a <= t < l))
        t += 60
    return log


def test_the_lower_end_never_exceeds_who_was_there():
    """Household alone, the household's waking device, guests coming and going with a phone or a phone and a
    watch, a guest's own waking device: at no ten minutes is "at least" above the most guests in at once by
    then (nobody known is home)."""
    most = [0]

    def check(log, t, here):
        most[0] = max(most[0], here)
        s = log.summary(t)
        assert s["at_least"] <= most[0], (t - T0, s["at_least"], most[0])

    for seed in range(3):
        most[0] = 0
        log = _floor_day(seed, check=check)                            # the household alone
        assert log.summary(T0 + 4 * 3600)["at_least"] == 0
        rnd = _random.Random(seed)
        guests = []
        for _g in range(16):
            a = T0 + 1800 + rnd.uniform(0, 5400)
            guests.append((a, min(T0 + 4 * 3600 - 600, a + rnd.uniform(1800, 7200)), 2 if rnd.random() < 0.3 else 1))
        most[0] = 0
        log = _floor_day(seed, guests=guests, guest_wakes=[(T0 + 2400, T0 + 3 * 3600)], check=check)
        s = log.summary(T0 + 4 * 3600)
        assert 0 < s["at_least"] <= most[0]                               # a floor, and of use


def test_a_household_device_whose_chain_breaks_after_settling_does_not_raise_the_lower_end():
    """The cause at the first house: the household's phone, its fingerprint drifting at an address change an
    hour in, became a new device for the rest of the day. It is still one device at a minute, and the household
    is taken off whole."""
    log = VL.VisitorLog(None)
    log.start(T0)
    t = T0
    while t < T0 + 3 * 3600:
        n = int((t - T0) // ROTATE_S)
        fp = {"s1": -60.0, "s2": -70.0} if t < T0 + 3600 else {"s1": -80.0, "s2": -52.0}   # 28 dB away
        ask(log, t, {f"phone#{n}": (fp, t - 1), f"watch#{n}": ({"r9": -61.0}, t - 1)})
        t += 60
    s = log.summary(t)
    assert s["phones"] >= 1                                            # the day's count took it as new ...
    assert s["at_least"] == 0                                          # ... the floor did not


def test_a_known_person_arriving_later_with_two_devices_nobody_claims_is_one_person():
    """Their phone and watch rotate unclaimed: two devices that are theirs, not two guests'."""
    sam = [Device(f"sam{k}", own_receivers(5), T0 + 1800, T0 + 3 * 3600, phase=100 + 400 * k) for k in range(2)]
    log = VL.VisitorLog(None)
    log.start(T0)
    _day_of_wakes(log, [], T0, T0 + 3 * 3600, others=sam,
                  people=lambda t: [{"name": "Sam", "room": None}] if t >= T0 + 1800 else [])
    s = log.summary(T0 + 3 * 3600)
    assert s["known"] == ["Sam"] and s["at_least"] == 1


def test_the_lower_end_is_never_below_the_owners_count():
    log = VL.VisitorLog(None)
    log.start(T0)
    evening(log, [Device(f"g{i}", own_receivers(i), T0 + 1200, T0 + 3600) for i in range(4)], T0, T0 + 3600)
    assert log.summary(T0 + 3600)["at_least"] == 2                     # four devices, two to a person
    s = log.summary(T0 + 3600, [(T0 + 2000, 9), (T0 + 2500, 7)])
    assert (s["at_least"], s["counted"], s["counted_at"], s["floor"]) == (9, 9, T0 + 2000, 2)


def test_a_tick_keeps_every_device_heard_and_a_file_of_four_field_ticks_still_loads():
    log = VL.VisitorLog(None)
    log.start(T0)
    evening(log, [Device("a", own_receivers(1), T0, T0 + 1800), Device("b", own_receivers(2), T0 + 600, T0 + 1800)],
            T0, T0 + 1800)
    assert all(len(t) == 5 for t in log.ticks)
    # Heard all along for one address change by then: the household's a from 15 minutes on, b from 25.
    assert log.ticks[14][4] == 0 and log.ticks[16][4] == 1 and log.ticks[-3][4] == 2
    data = log._data()
    data["ticks"] = [t[:4] for t in data["ticks"][:10]] + [list(t) for t in data["ticks"][10:]] \
        + [[T0 + 1800, 1, 0, 0, 2, 9, 3]]                                # seven fields: not as written

    class _S:
        async def async_load(self):
            return data

    again = VL.VisitorLog(None)
    again.store = _S()
    VL.time.time, real = (lambda: T0 + 1800), VL.time.time
    try:
        _run(again.async_load())
    finally:
        VL.time.time = real
    assert len(again.ticks) == len(log.ticks) and {len(t) for t in again.ticks} == {4, 5}
    assert again.summary(T0 + 1800) is not None                        # four-field ticks have no floor, and no error
    again.note([], {}, {}, T0 + 1860)
    assert len(again.ticks[-1]) == 5


def test_a_pair_is_one_device_in_both_ends_and_most_at_once():
    """C3: a guest's iPad sends two addresses at each wake, first and last heard together, alike at every
    receiver: one device in the day's count, in the most at once and in the devices heard at a minute."""
    log = VL.VisitorLog(None)
    log.start(T0)
    fp = {"s1": -64.0, "s2": -70.0}
    t = T0
    while t < T0 + 3900:
        seen = {}
        for k, (f, l) in enumerate(((T0 + 1200, T0 + 1500), (T0 + 1800, T0 + 1830), (T0 + 2100, T0 + 3300))):
            if f <= t and t - l <= 120:
                for i in range(2):
                    seen[f"ipad{k}.{i}"] = (fp, min(t, l))
        ask(log, t, seen)
        t += 60
    assert sum(1 for r in log.addrs.values() if r.get("w")) == 3
    s = log.summary(t)
    assert s["phones"] == 1 and s["peak"] == 1
    assert max(tk[4] for tk in log.ticks) == 1                        # awake 20 minutes at its last wake


def test_two_guests_devices_first_heard_in_the_same_second_are_not_a_pair():
    """Two guests side by side (one fingerprint), their phones first heard at the same tick in the same second:
    they end apart, so they are two devices. First heard alone took them for one."""
    log = VL.VisitorLog(None)
    log.start(T0)
    fp = {"s1": -64.0, "s2": -70.0}
    t = T0
    while t < T0 + 3600:
        seen = {}
        if T0 + 1200 <= t <= T0 + 2400 + 120:
            seen["a#0"] = (fp, min(t - 1, T0 + 2400))
        if T0 + 1200 <= t <= T0 + 2200 + 120:
            seen["b#0"] = (fp, min(t - 1, T0 + 2200))
        ask(log, t, seen)
        t += 60
    assert log.addrs["a#0"]["f"] == log.addrs["b#0"]["f"]
    assert not any(r.get("w") for r in log.addrs.values())
    s = log.summary(t)
    assert s["phones"] == 2 and max(tk[4] for tk in log.ticks) == 2


def test_household_devices_that_slept_through_settling_and_wake_together_do_not_raise_the_lower_end():
    """B6: a Mac on power nap and iPads asleep through the first 15 minutes are not the household's; four of them
    woke together for ten minutes and the floor read two people more. A wake is never heard all along for an
    address change, so the floor counts none of it."""
    log = VL.VisitorLog(None)
    log.start(T0)
    t = T0
    while t < T0 + 3 * 3600:
        n = int((t - T0) // ROTATE_S)
        seen = {f"watch{i}#{n}": (own_receivers(i), t - 1) for i in range(2)}
        for k in range(4):
            if T0 + 3600 + 7 * k <= t and t - (T0 + 4200 + 11 * k) <= 120:
                seen[f"ipad{k}"] = (own_receivers(10 + k), min(t - 1, T0 + 4200 + 11 * k))
        ask(log, t, seen)
        t += 60
    s = log.summary(t)
    assert s["household"] == 2 and s["at_least"] == 0


# ── Live Aboard's people chip: the building's count on the live snapshot ──
# The 3D view reads nothing of its own and keeps no timer but its people
# read's (tests/test_live_aboard.py), so the count rides that read.

def _snapshot_answer(monkeypatch, settings, now):
    from unittest.mock import MagicMock, patch
    from custom_components.padspan_ha import snapshot_builder as SB
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=settings)}})
    VL.note_building(hass, 7, {"at_least": 4, "up_to": 12, "known": ["Someone"]}, T0)
    conn = MagicMock(spec=["send_result", "send_error", "user"])

    async def _snap(_h, fresh=False):
        return {"objects": {"list": []}}

    monkeypatch.setattr(SB.time, "time", lambda: now)
    with patch.object(SB, "_live_snapshot", _snap), \
            patch("custom_components.padspan_ha.perf_sampler.note_snapshot_request", lambda h: None):
        _run(SB.ws_live_snapshot(hass, conn, {"id": 1}))
    return conn.send_result.call_args[0][1]["snapshot"]


def test_the_live_snapshot_carries_the_buildings_count_only_while_counting(monkeypatch):
    on = _snapshot_answer(monkeypatch, {VL.SETTING: True}, T0 + 60)
    assert on["building"] == {"total_estimate": 7, "timeline": None,                              # numbers, no names
                              "visitors_24h": {"at_least": 4, "up_to": 12, "drift": None, "since": None, "full_day": None}}
    assert "building" not in _snapshot_answer(monkeypatch, {}, T0 + 60)                           # off: nothing
    assert "building" not in _snapshot_answer(monkeypatch, {VL.SETTING: True}, T0 + 3 * VL.SAMPLE_EVERY_S + 1)


def test_an_estimate_while_counting_keeps_the_buildings_count_and_switching_off_drops_it(monkeypatch):
    from tests.test_occupancy_people import _estimate, _the_house
    h = _the_house(monkeypatch)
    h.data[DOMAIN][DATA_SETTINGS].data[VL.SETTING] = True
    assert VL.building_now(h, _time.time()) is None
    h.data[DOMAIN][VL.DATA_VISITOR_LOG] = VL.VisitorLog(None)
    res = _estimate(h)
    got = VL.building_now(h, _time.time())
    v = res["visitors_24h"]
    assert got == {"total_estimate": res["total_estimate"],
                   "visitors_24h": {k: v[k] for k in ("at_least", "up_to", "drift", "since", "full_day")},
                   "timeline": VL.VisitorLog.timeline(h.data[DOMAIN][VL.DATA_VISITOR_LOG], _time.time())}
    # The timeline holds the estimate's own count of the building at its tick, and the known people of it.
    tl = got["timeline"]
    assert [b for b in tl["building"] if b is not None] == [res["total_estimate"]] and tl["peak"] == res["total_estimate"]
    assert [k for k in tl["known"] if k is not None] == [min(res["known"], res["total_estimate"])]
    _run(VL.async_stop_visitor_log(h, clear=True))
    assert VL.building_now(h, _time.time()) is None


# ── Live Aboard's card of people in building over the day (the timeline) ──

def _building_day(log, minutes, building, known=lambda m: 0, start=T0):
    """One estimate a minute: the building's count and the known people of it, minute m from start."""
    for m in minutes:
        people = [{"name": f"P{i}", "entity_id": f"person.p{i}", "room": "Kitchen"} for i in range(known(m))]
        log.note(people, {}, {}, start + 60 * m, building=building(m))


def test_each_tick_keeps_the_buildings_count_and_the_timeline_takes_each_buckets_busiest_minute():
    log = VL.VisitorLog(None)
    start = (T0 // VL.TIMELINE_STEP_S) * VL.TIMELINE_STEP_S            # on a bucket's edge
    log.start(start)
    _building_day(log, range(30), lambda m: 3 + (m % 5 == 2) + 6 * (13 <= m < 15), known=lambda m: 2, start=start)
    assert all(len(t) == 6 for t in log.ticks) and log.ticks[2][5] == 4
    tl = log.timeline(start + 60 * 29)
    assert (tl["step"], tl["start"], tl["since"], tl["full_day"]) == (300, start, start, False)
    assert tl["building"] == [4, 4, 9, 4, 4, 4] and tl["known"] == [2] * 6
    assert (tl["peak"], tl["peak_at"]) == (9, start + 60 * 13)          # the first of the busiest minutes
    assert tl["counts"] == []
    # Counts only: no name anywhere in it.
    assert "P0" not in repr(tl) and "person." not in repr(tl)


def test_a_bucket_with_no_tick_is_a_gap_and_known_people_are_never_more_than_the_building():
    log = VL.VisitorLog(None)
    start = (T0 // VL.TIMELINE_STEP_S) * VL.TIMELINE_STEP_S
    log.start(start)
    _building_day(log, list(range(5)) + list(range(15, 20)), lambda m: 2, known=lambda m: 3, start=start)
    tl = log.timeline(start + 60 * 19)
    assert tl["building"] == [2, None, None, 2] and tl["known"] == [2, None, None, 2]


def test_the_timeline_is_the_last_day_with_the_owners_counts_in_it_and_says_when_it_is_whole():
    log = VL.VisitorLog(None)
    log.start(T0)
    _building_day(log, range(0, 26 * 60, 5), lambda m: 1 + (m // 60) % 4)
    now = T0 + 26 * 3600
    tl = log.timeline(now, [(T0 + 3600, 6), (now - 7200, 5), (now - 600, 0), (now + 60, 4)])
    assert tl["full_day"] is True and tl["since"] >= now - VL.WINDOW_S and len(tl["building"]) <= 289
    assert tl["counts"] == [{"at": int(now - 7200), "n": 5}]            # in the day, real, not in the future
    assert tl["start"] <= tl["since"] < tl["start"] + VL.TIMELINE_STEP_S


def test_ticks_from_before_the_buildings_count_still_load_and_draw_no_timeline():
    log = VL.VisitorLog(None)
    log.start(T0)
    evening(log, [Device("a", own_receivers(1), T0, T0 + 600)], T0, T0 + 600)   # no building: five fields
    assert {len(t) for t in log.ticks} == {5} and log.timeline(T0 + 600) is None
    log.note([], {}, {}, T0 + 660, building=2)
    tl = log.timeline(T0 + 660)
    assert tl["since"] == T0 + 660 and [b for b in tl["building"] if b is not None] == [2]


def test_the_snapshot_carries_the_timeline_only_while_counting(monkeypatch):
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={VL.SETTING: True})}})
    tl = {"step": 300, "start": T0, "building": [3], "known": [2], "peak": 3, "peak_at": T0, "since": T0,
          "full_day": False, "counts": []}
    day = {"at_least": 3, "up_to": 5, "drift": 1, "since": T0, "full_day": False, "known": ["Someone"], "phones": 4}
    VL.note_building(hass, 3, day, T0, tl)
    got = VL.building_now(hass, T0 + 30)
    assert got["timeline"] == tl and got["visitors_24h"] == {"at_least": 3, "up_to": 5, "drift": 1, "since": T0, "full_day": False}
    hass.data[DOMAIN][DATA_SETTINGS].data[VL.SETTING] = False
    assert VL.building_now(hass, T0 + 30) is None


def test_a_member_receives_the_timelines_counts_and_nothing_else():
    from custom_components.padspan_ha import member_answers as MA
    from custom_components.padspan_ha import ws_common as WC
    decl = MA.declaration("padspan_ha/live_snapshot")
    snap = {"snapshot": {"building": {"total_estimate": 3, "secret": "x",
            "visitors_24h": {"at_least": 3, "up_to": 5, "drift": 1, "since": T0, "full_day": False, "known": ["Someone"]},
            "timeline": {"step": 300, "start": T0, "building": [3, None], "known": [2, None], "peak": 3, "peak_at": T0,
                         "since": T0, "full_day": False, "counts": [{"at": int(T0), "n": 4, "who": "Someone"}], "names": ["Someone"]}}}}
    out = WC.member_view({}, decl, snap)["snapshot"]["building"]
    assert out["timeline"]["building"] == [3, None] and out["timeline"]["counts"] == [{"at": int(T0), "n": 4}]
    assert "Someone" not in repr(out) and "secret" not in out
