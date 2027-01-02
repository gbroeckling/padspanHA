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
    """Arriving half an hour after counting began (the house's own level is nothing): one device at every minute,
    one person in the building and for the day."""
    log = VL.VisitorLog(None)
    evening(log, [Device("a", {"s1": -60, "s2": -75}, T0 + 1800, T0 + 3 * 3600, phase=120)], T0, T0 + 3 * 3600)
    assert len(log.addrs) >= 10          # ten addresses ...
    s = log.summary(T0 + 3 * 3600)
    assert s["phones"] == 1               # ... one phone
    assert max(t[2] for t in log.ticks) == 1
    assert (s["building"], s["at_least"], s["up_to"], s["background"]) == (1, 1, 1, 0)


def test_two_phones_side_by_side_changing_at_different_times_are_two():
    log = VL.VisitorLog(None)
    devs = [Device("a", {"s1": -60, "s2": -75}, T0, T0 + 2 * 3600, phase=0),
            Device("b", {"s1": -62, "s2": -74}, T0, T0 + 2 * 3600, phase=400)]
    evening(log, devs, T0, T0 + 2 * 3600)
    s = log.summary(T0 + 2 * 3600)
    assert s["phones"] == 2 and max(t[2] for t in log.ticks) == 2


def test_guests_coming_and_going_as_fast_as_each_other_are_not_seen_by_up_to_and_came_in_all_says_it():
    """Twelve phones, one arriving every 20 minutes, each staying 90: never more than five in at once. The chains
    follow each of the twelve, but the range takes nothing from chains (a chain breaks, or is joined to another an
    hour later, so a count from them moved by itself and saw a phantom at every break). Guests leaving as fast as
    others arrive hold the count level: at least is what it held (four devices, at the low end) and up to what its
    rises show, at the high end, well under the twelve. That is the design's limit, said on the card: a count of
    how many came is the day's number."""
    log = VL.VisitorLog(None)
    log.start(T0 - 1800)
    evening(log, [], T0 - 1800, T0)                                   # the house alone: nothing of its own
    devs = [Device(f"g{i}", own_receivers(i), T0 + i * 1200, T0 + i * 1200 + 5400, phase=137 * i) for i in range(12)]
    end = T0 + 11 * 1200 + 5400 + 600
    evening(log, devs, T0, end)
    s = log.summary(end)
    assert s["phones"] == 12
    assert max(t[2] for t in log.ticks) == 5
    # Four held for a quarter-hour: three as heard (the house's noise), one more at SCALE (SCALE_LOW for at least);
    # up to, the five at most beyond the noise at SCALE_HIGH.
    assert s["most"] == s["at_least"] == 4 and s["up_to"] == round(3 / VL.DEVICES_PER_PERSON + 2 * VL.SCALE_HIGH) == 8
    real = log.summary(end, [(end - 600, 12, True)])                  # "twelve came"
    assert (real["at_least"], real["up_to"], real["total"], real["scale_by"]) == (12, 12, 12, None)


def test_a_crowd_as_the_model_takes_one_reads_between_its_two_ends():
    """Twenty guests, about half of them heard (ten phones: the rest Android phones, or in coats), after a quiet
    start. The count is the model's point, at least its low end held, up to its high end: the twenty inside all
    three ranges, the wall's and the day's."""
    log = VL.VisitorLog(None)
    log.start(T0 - 1800)
    devs = [Device(f"p{i}", own_receivers(i), T0 + i * 300, T0 + 4 * 3600, phase=50 * i) for i in range(10)]
    evening(log, devs, T0 - 1800, T0 + 4 * 3600)                      # the house alone for half an hour first
    s = log.summary(T0 + 3 * 3600)
    assert s["noise"] == VL.NOISE_MIN == 3.0
    assert (s["building_low"], s["building"], s["building_high"]) == (13, 16, 23)      # 3 as heard, 7 at 1.5/2/2.9
    assert s["building_low"] <= 20 <= s["building_high"]
    day = log.summary(T0 + 4 * 3600)
    assert day["at_least"] == 13 <= 20 <= day["up_to"] == 23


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
    assert s["phones"] == 1 and max(t[2] for t in log.ticks) == 1


def test_known_people_count_once_and_an_unplaced_ones_phone_is_theirs_not_a_strangers():
    """Jordan comes home half an hour in, nothing of theirs placing them, with a phone nobody claims."""
    log = VL.VisitorLog(None)
    def people(t):
        return [{"name": "Alex", "room": "Kitchen"}] + ([{"name": "Jordan", "room": None}] if t >= T0 + 1800 else [])

    evening(log, [Device("jordans", {"s1": -60, "s2": -70}, T0 + 1800, T0 + 3600)], T0, T0 + 3600, people=people)
    s = log.summary(T0 + 3600)
    assert s["known"] == ["Alex", "Jordan"] and s["phones"] == 1
    assert (s["building"], s["building_high"], s["at_least"], s["up_to"]) == (2, 2, 2, 2)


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
    res = _estimate(h)
    v = res["visitors_24h"]
    assert v["phones"] == 1 and list(log.addrs) == ["4F:49:7F:E7:CD:2B"]
    # Heard from the first minute of counting: the house's own, as the switch says, and the count is the log's.
    assert res["total_estimate"] == v["building"] == 0 and log.ticks[-1][5] == 0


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
    assert v["phones"] == 0 and v["building"] == 1, v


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
    assert v["building"] == 1 and v["known"] == ["Jordan"], v["known"]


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


def test_a_real_count_of_how_many_are_here_scales_the_count_beyond_the_houses_own_noise():
    """The owner's count at a busy moment, against this log's own count then, gives the scale: how many people each
    person the devices stand for is, beyond the house's own noise (two devices here, taken as heard). One scale:
    the count now, the most at once and the day's upper end. The count itself is a fact: the lower end is never
    under it."""
    log = VL.VisitorLog(None)
    log.start(T0)
    devs = [Device(f"g{i}", own_receivers(i), T0 + 1800, T0 + 5400) for i in range(10)]
    evening(log, devs, T0, T0 + 5400)
    plain = log.summary(T0 + 5400)
    assert (plain["scale"], plain["scale_by"]) == (VL.SCALE, None)
    assert (plain["building"], plain["most"], plain["noise"]) == (16, 16, 3.0)      # 3 / 1.25 + 7 x 2
    s = log.summary(T0 + 5400, [(T0 + 3610, 24)])                      # "24 here" an hour in
    # 24 = 3 / 1.25 + 7 k, the three devices of the house's noise as heard: k = 3.09, said to a tenth.
    assert (s["scale"], s["scale_count"], s["scale_at"], s["scale_by"]) == (3.1, 24, T0 + 3610, "count")
    assert (s["building"], s["most"], s["counted"]) == (24, 24, 24)
    # The day at the count's own range (22 %): at least the count itself, up to its high end.
    assert s["at_least"] == 24 and s["up_to"] == round(3 / 1.25 + 7 * (24 - 3 / 1.25) / 7 * 1.22) == 29
    assert log.summary(T0 + 5400, [(T0 - 7200, 30)])["scale_by"] is None   # before the log: not this day's


def test_a_count_for_one_room_is_not_the_days(monkeypatch):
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
        assert _estimate(h)["visitors_24h"]["counted"] == want


def test_most_at_once_does_not_count_an_address_and_the_one_carrying_it_on_as_two():
    """C1: for 45 s after a change both addresses are heard lately; once linked they are one device."""
    log = VL.VisitorLog(None)
    fp = {"s1": -60, "s2": -70}
    log.note([], {"a#0": fp}, {"a#0": T0 - 1}, T0)
    log.note([], {"a#0": fp, "a#1": fp}, {"a#0": T0 + 20, "a#1": T0 + 59}, T0 + 60)
    for k in range(2, 6):
        log.note([], {"a#1": fp}, {"a#1": T0 + 60 * k - 1}, T0 + 60 * k)
    assert log.addrs["a#1"]["p"] == "a#0"
    assert max(t[2] for t in log.ticks) == 1 and log.summary(T0 + 300)["phones"] == 1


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
    assert s["household"] == 1 and s["phones"] == 1 and s["known"] == ["Alex"]
    assert (s["at_least"], s["up_to"], s["building"]) == (2, 2, 1)   # Alex and the guest; Alex alone now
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


def test_the_scale_is_the_count_taken_when_the_log_counted_most():
    """A count of 2 taken just after switching on, when the log heard nobody beyond its own, scales nothing (it
    doubled the whole evening once). Of the counts in the day, the one at the busiest moment is used (the latest of
    equals), not the latest."""
    log = VL.VisitorLog(None)
    log.start(T0 - 1800)
    for k in range(-30, 60):
        t = T0 + 60 * k
        seen = {"A0": (FP_A, t - 1)}
        if 0 <= k < 45:                               # guests arrive one a minute, and are gone by 45 minutes
            for g in range(min(k, 20)):
                seen[f"G{g}"] = ({f"r{g}": -60.0, f"q{g}": -70.0}, t - 1)
        ask(log, t, seen)
    counts = [(T0 + 5, 2), (T0 + 1500, 20), (T0 + 1700, 30), (T0 + 2900, 2)]
    s = log.summary(t, counts)
    assert s["scale_count"] == 30 and s["scale_at"] == T0 + 1700          # the latest of the busiest
    assert s["at_least"] == s["counted"] == 30                            # the largest count: a fact
    assert log.summary(t, [(T0 + 5, 2)])["scale_by"] is None             # nobody beyond the house's own then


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
    assert _estimate(h)["visitors_24h"]["building"] == 1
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
    assert max(t[2] for t in log.ticks) == 0     # not at any minute either
    assert s["most"] == s["up_to"] == 0          # nor in the count: the house's own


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


def test_what_the_house_adds_on_its_own_does_not_raise_the_day():
    """A1: strangers' devices heard for minutes now and then (a passer-by, a neighbour's phone at the wall: the
    house's own drift, a few an hour) are each one more chain for the day, and none of them the count or the range,
    which go by the devices heard at once. A guest who stays is one."""
    log = VL.VisitorLog(None)
    log.start(T0)
    watch = Device("watch", own_receivers(1), T0, T0 + 3 * 3600, phase=300)
    drift = [Device(f"d{i}", own_receivers(2 + i), T0 + 1200 + 900 * i, T0 + 1500 + 900 * i) for i in range(10)]
    evening(log, [watch, *drift], T0, T0 + 3 * 3600)
    s = log.summary(T0 + 3 * 3600)
    assert s["phones"] >= 10 and s["household"] == 1                   # ten chains more for the day ...
    assert (s["most"], s["at_least"], s["up_to"]) == (0, 0, 0)        # ... and nobody came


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


def test_the_household_alone_reads_nobody_and_guests_read_within_their_devices():
    """Household alone (a device that wakes with two addresses at once, two watches): nobody at any ten minutes,
    however its chains break. Guests coming and going with a phone or a phone and a watch, and a guest's own waking
    device: at no ten minutes is "at least" above the count's top for the most guests' devices in at once by then
    (SCALE_HIGH beyond the house's noise), and at the end it is within the count's range of them."""
    most = [0]

    def top(devices):
        return devices / VL.DEVICES_PER_PERSON if devices <= VL.NOISE_MIN else \
            VL.NOISE_MIN / VL.DEVICES_PER_PERSON + VL.SCALE_HIGH * (devices - VL.NOISE_MIN)

    def check(log, t, here):
        most[0] = max(most[0], here)
        s = log.summary(t)
        assert s["at_least"] <= top(most[0]) + 0.5, (t - T0, s["at_least"], most[0])

    for seed in range(3):
        most[0] = 0
        log = _floor_day(seed, check=check)                            # the household alone
        s = log.summary(T0 + 4 * 3600)
        assert s["most"] == s["at_least"] == 0 and s["up_to"] <= 1
        rnd = _random.Random(seed)
        guests = []
        for _g in range(16):
            a = T0 + 1800 + rnd.uniform(0, 5400)
            guests.append((a, min(T0 + 4 * 3600 - 600, a + rnd.uniform(1800, 7200)), 2 if rnd.random() < 0.3 else 1))
        def devices(t):
            return sum(n for a, leave, n in guests if a <= t < leave) + (T0 + 2400 <= t < T0 + 3 * 3600)

        peak = max(devices(T0 + 60 * m) for m in range(240))
        most[0] = 0
        log = _floor_day(seed, guests=guests, guest_wakes=[(T0 + 2400, T0 + 3 * 3600)],
                         check=lambda log, t, _here: check(log, t, devices(t - 60)))
        s = log.summary(T0 + 4 * 3600)
        assert 0 < s["at_least"] <= s["most"] <= top(peak) + 0.5, (s["at_least"], s["most"], peak)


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
    assert s["phones"] >= 1                                            # the day's chains took it as new ...
    assert s["at_least"] == s["up_to"] == 0                            # ... the count did not: one device a minute


def test_a_known_person_arriving_later_with_two_devices_nobody_claims_is_one_person():
    """Their phone and watch rotate unclaimed: two devices that are theirs, not two guests'."""
    sam = [Device(f"sam{k}", own_receivers(5), T0 + 1800, T0 + 3 * 3600, phase=100 + 400 * k) for k in range(2)]
    log = VL.VisitorLog(None)
    log.start(T0)
    _day_of_wakes(log, [], T0, T0 + 3 * 3600, others=sam,
                  people=lambda t: [{"name": "Sam", "room": None}] if t >= T0 + 1800 else [])
    s = log.summary(T0 + 3 * 3600)
    assert s["known"] == ["Sam"] and (s["building"], s["at_least"], s["up_to"]) == (1, 1, 1)


def test_the_lower_end_is_never_below_the_owners_count():
    log = VL.VisitorLog(None)
    log.start(T0)
    evening(log, [Device(f"g{i}", own_receivers(i), T0 + 1200, T0 + 3600) for i in range(4)], T0, T0 + 3600)
    assert log.summary(T0 + 3600)["at_least"] == 4                     # four devices: three as heard, one at SCALE
    s = log.summary(T0 + 3600, [(T0 + 2000, 9), (T0 + 2500, 7)])
    # Four devices beyond the house's own are too few to scale by (SCALE_MIN_DEVICES); the larger count is the lower
    # end (9).
    assert (s["at_least"], s["counted"], s["counted_at"], s["most"], s["scale_by"]) == (9, 9, T0 + 2000, 4, None)


def test_a_tick_keeps_every_device_heard_and_a_file_of_four_field_ticks_still_loads():
    """The household's a (heard while counting settled) in the fifth field from the first minute; b, first heard
    after, in the third once judged. The two are the devices heard at a minute. Six fields, as 0.38.391 loads."""
    log = VL.VisitorLog(None)
    log.start(T0)
    evening(log, [Device("a", own_receivers(1), T0, T0 + 1800), Device("b", own_receivers(2), T0 + 1200, T0 + 1800)],
            T0, T0 + 1800)
    assert all(len(t) == 6 for t in log.ticks)
    assert (log.ticks[0][2], log.ticks[0][4], log.ticks[-3][2], log.ticks[-3][4]) == (0, 1, 1, 1)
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
    assert len(again.ticks) == len(log.ticks) and {len(t) for t in again.ticks} == {4, 6}
    assert again.ticks[-3][4] == 1                                     # this version's file: the household's kept
    assert again.summary(T0 + 1800) is not None                        # four-field ticks: their devices alone, no error
    again.note([], {}, {}, T0 + 1860)
    assert len(again.ticks[-1]) == 6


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
    assert s["phones"] == 1 and max(tk[2] for tk in log.ticks) == 1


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
    assert s["phones"] == 2 and max(tk[2] for tk in log.ticks) == 2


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
                              "visitors_24h": {**dict.fromkeys(VL.DAY_ON_THE_SNAPSHOT), "at_least": 4, "up_to": 12}}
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
                   "visitors_24h": {k: v[k] for k in VL.DAY_ON_THE_SNAPSHOT},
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
    evening(log, [Device("a", own_receivers(1), T0, T0 + 600)], T0, T0 + 600)
    log.ticks = [t[:5] for t in log.ticks]                                      # a file from before: five fields
    assert log.timeline(T0 + 600) is None
    log.note([], {}, {}, T0 + 660, building=2)
    tl = log.timeline(T0 + 660)
    assert tl["since"] == T0 + 660 and [b for b in tl["building"] if b is not None] == [2]


def test_the_snapshot_carries_the_timeline_only_while_counting(monkeypatch):
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={VL.SETTING: True})}})
    tl = {"step": 300, "start": T0, "building": [3], "known": [2], "peak": 3, "peak_at": T0, "since": T0,
          "full_day": False, "counts": []}
    day = {"at_least": 3, "up_to": 5, "since": T0, "full_day": False, "most": 3, "most_at": T0, "scale": 2.5,
           "scale_low": 2.0, "scale_high": 3.0, "scale_by": "count", "scale_count": 9, "scale_at": T0, "total": None,
           "total_at": None,
           "known": ["Someone"], "phones": 4, "background": 7.0}
    VL.note_building(hass, 3, day, T0, tl)
    got = VL.building_now(hass, T0 + 30)
    assert got["timeline"] == tl and got["visitors_24h"] == {k: day[k] for k in VL.DAY_ON_THE_SNAPSHOT}
    assert "known" not in got["visitors_24h"] and "phones" not in got["visitors_24h"]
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


# ── A crowd counted by its devices (review of the New Year's count) ──
# A house full of guests read about as many as it had rooms with strangers in
# them (ws_occupancy._fuse joins a room's clusters into one body, and a body in
# a room with a known person adds nobody). While counting is on, the count is
# the devices heard at once less the house's own level, beyond its noise each
# standing for SCALE people, or for what a real count of the moment says.
# Synthetic, in the shapes seen: no house's data.

def _heard(log, start, end, at, people=lambda t: [], step=60.0):
    """A tick every `step`: at(t) gives {address: fingerprint} heard then (each heard a second before the tick)."""
    t = start
    while t < end:
        seen = at(t)
        log.note(people(t), dict(seen), {a: t - 1 for a in seen}, t)
        t += step


def _rotating(ident, fp, arrive, leave, phase, t):
    """A device's address at t (one every ROTATE_S from `phase`), or None outside its stay."""
    return f"{ident}#{int((t - arrive + phase) // ROTATE_S)}" if arrive <= t < leave else None


def test_a_crowd_of_80_with_a_quarter_of_its_devices_heard_reads_a_full_house_not_one_a_room():
    """Two known people, keyed; six phones and watches of the household nobody claims; then eighty guests over an
    hour, of whose devices about a quarter are heard (27), staying five hours. The rooms' count made them one a
    room; the log's reads the 27 beyond the house's own: 3 as heard, 24 at SCALE. A real count of 80 at the busiest
    minute takes SCALE's place."""
    from custom_components.padspan_ha import ws_occupancy as O
    rnd = _random.Random(7)

    def known(t):
        return [{"name": n, "entity_id": f"person.{n.lower()}", "room": "Kitchen"} for n in ("Alex", "Sam")]

    house = [(f"h{i}", own_receivers(50 + i), T0 - 600, T0 + 8 * 3600, rnd.uniform(0, 900)) for i in range(6)]
    guests = [(f"g{i}", own_receivers(i), T0 + 3600 + rnd.uniform(0, 3600), T0 + 6.5 * 3600 + rnd.uniform(0, 1800),
               rnd.uniform(0, 900)) for i in range(27)]

    def at(t):
        return {a: fp for d in house + guests if (a := _rotating(*d[:4], d[4], t)) for fp in [d[1]]}

    log = VL.VisitorLog(None)
    log.start(T0)
    _heard(log, T0, T0 + 8 * 3600, at, people=known)
    busy = T0 + 4 * 3600
    rooms = [{"room": f"Room {i % 4}", "addresses": [g[0]]} for i, g in enumerate(guests)]
    assert O._fuse(rooms, known(busy), {"occupancy_rooms": [], "motion_rooms": []})["estimate"] == 2 + 4
    s = log.summary(busy)
    assert s["background"] == 6 and s["noise"] == VL.NOISE_MIN
    assert s["building"] == 2 + round(3 / VL.DEVICES_PER_PERSON + 24 * VL.SCALE) == 52
    assert (s["building_low"], s["building_high"]) == (2 + 2 + 36, 2 + 2 + 70)     # SCALE_LOW, SCALE_HIGH
    real = log.summary(busy, [(busy - 30, 80)])
    assert real["building"] == 80 and real["scale_by"] == "count" and real["at_least"] == 80
    end = log.summary(T0 + 8 * 3600)                                   # the guests gone: the house's own again
    assert end["building"] == 2 and 50 <= end["most"] <= 52
    # At least at the low end (SCALE_LOW), up to at the high end (SCALE_HIGH): about 40 and 74 around the 52.
    assert end["at_least"] == 2 + round(3 / 1.25 + 24 * VL.SCALE_LOW) and 72 <= end["up_to"] <= 80


def test_a_quiet_house_of_unkeyed_ipads_macs_and_watches_reads_its_known_people():
    """Two known people, keyed. Nobody claims the household's two watches (each chain breaks every hour or so: the
    fingerprint jumps at an address change), its iPad waking now and then with two addresses, its Mac on power nap,
    and a third watch that leaves with its wearer, Sam, for three hours and comes back unmarked. The marks are lost,
    so by them every one of these would count as a guest; by the house's own level (with as many of the known people
    home), nobody does."""
    def known(t):
        out = not T0 + 3 * 3600 <= t < T0 + 6 * 3600
        return [{"name": n, "entity_id": f"person.{n.lower()}", "room": "Kitchen"} for n in ("Alex", "Sam") if n == "Alex" or out]

    wakes = _wakes(13, T0 - 300, T0 + 10 * 3600 - 600)
    naps = [(T0 + k * 5400 + 700, T0 + k * 5400 + 730) for k in range(7)]

    def at(t):
        seen = {}
        for w in range(2):
            jump = int((t - T0 + 1500 * w) // (3600 + 900 * w))            # a fingerprint like no earlier one every hour or so
            fp = {f"r{60 + w}x{jump}": -60.0, f"q{60 + w}x{jump}": -72.0}
            seen[_rotating(f"watch{w}.{jump}", fp, T0 - 600, T0 + 11 * 3600, 300 * w, t)] = fp
        if not T0 + 3 * 3600 <= t < T0 + 6 * 3600:
            seen[_rotating("away", own_receivers(65), T0 - 600, T0 + 11 * 3600, 100, t)] = own_receivers(65)
        for first, last, addrs in wakes:
            if first <= t and t - last <= 120:
                seen.update({x: WAKER for x in addrs})
        for k, (first, last) in enumerate(naps):
            if first <= t <= last + 60:
                seen[f"nap{k}"] = own_receivers(66)
        return seen

    log = VL.VisitorLog(None)
    log.start(T0)
    reads = []
    t = T0
    while t < T0 + 10 * 3600:
        _heard(log, t, t + 600, at, people=known)
        t += 600
        if t >= T0 + 3600:
            reads.append(log.summary(t)["building"])
    s = log.summary(t)
    assert s["phones"] >= 4                                           # the marks lost: chains a guest's would be
    assert max(reads) <= 2 + 1 and sum(r > 2 for r in reads) <= 3, reads      # while Sam is out it reads 1
    assert s["at_least"] <= 2 + 1 and s["up_to"] <= 2 + 2, s


def test_one_person_with_a_phone_a_watch_and_an_ipad_is_never_multiplied():
    """A visitor's phone, watch and iPad, side by side: three devices, under the house's own noise, so each is as
    heard (DEVICES_PER_PERSON): two, where the old day's share also said two and nothing on the air tells their
    three from two people's. The household's own three, heard when counting began, are nobody."""
    kit = (("phone", own_receivers(1), 100), ("watch", {"r1": -63.0, "q1": -70.0}, 500),
           ("ipad", {"r1": -66.0, "q1": -76.0}, 800))

    def visitor(arrive):
        def at(t):
            return {_rotating(k, fp, arrive, T0 + 9000, ph, t): fp for k, fp, ph in kit} if t >= arrive else {}
        return at

    guest = VL.VisitorLog(None)
    guest.start(T0)
    _heard(guest, T0, T0 + 7200, visitor(T0 + 1800))
    assert max(t[2] for t in guest.ticks) == 3 and guest.summary(T0 + 7200)["building"] == 2
    home = VL.VisitorLog(None)
    home.start(T0)
    _heard(home, T0, T0 + 7200, visitor(T0 - 60))
    assert home.summary(T0 + 7200)["building"] == home.summary(T0 + 7200)["at_least"] == 0


def test_chains_that_break_every_45_minutes_neither_raise_the_count_nor_the_day():
    """Twenty guests dancing: each device's fingerprint jumps by 25 dB every 45 minutes, so the log starts a new
    chain each time (over a hundred chains for the day). At a minute each is still one device, so the count and the
    day read the twenty devices, not the hundred chains."""
    rnd = _random.Random(5)
    guests = [(f"g{i}", T0 + 1800 + rnd.uniform(0, 900), T0 + 5.5 * 3600, rnd.uniform(0, 900), rnd.uniform(0, 2700))
              for i in range(20)]

    def at(t):
        seen = {}
        for ident, arrive, leave, phase, shift in guests:
            jump = int((t - arrive + shift) // 2700)
            fp = own_receivers(int(ident[1:])) if jump % 2 == 0 else {f"r{ident}": -50.0, f"q{ident}": -95.0}
            a = _rotating(f"{ident}.{jump}", fp, arrive, leave, phase, t)
            if a:
                seen[a] = fp
        return seen

    log = VL.VisitorLog(None)
    log.start(T0)
    _heard(log, T0, T0 + 6 * 3600, at)
    s = log.summary(T0 + 6 * 3600)
    assert s["phones"] >= 100
    full = round(3 / VL.DEVICES_PER_PERSON + 17 * VL.SCALE)              # twenty devices: 36
    low = round(3 / VL.DEVICES_PER_PERSON + 17 * VL.SCALE_LOW)           # ... 28 at the low end
    high = round(3 / VL.DEVICES_PER_PERSON + 17 * VL.SCALE_HIGH)         # ... 52 at the high end
    assert full - 4 <= s["most"] <= full and low - 3 <= s["at_least"] <= low and high - 4 <= s["up_to"] <= high + 2, s


def test_a_count_at_a_moment_scales_and_is_kept_for_the_next_event_and_a_total_is_the_days_number():
    """A count of how many are here, at the busiest minute, takes SCALE's place. The next event, a day later, has
    no count of its own: the scale kept with the last one reads it as it happens. A count of how many came in all is
    the day's own number (and whoever the rises say came after it), never a scale."""
    def event(log, start):
        log.start(start)
        devs = [Device(f"e{int(start)}.{i}", own_receivers(i), start + 1800, start + 3 * 3600) for i in range(10)]
        evening(log, devs, start, start + 4 * 3600)

    log = VL.VisitorLog(None)
    event(log, T0)
    first = log.summary(T0 + 4 * 3600, [(T0 + 2 * 3600, 30)])
    assert (first["scale_by"], first["scale"], first["most"]) == ("count", 3.9, 30)    # 30 = 3 / 1.25 + 7 k
    nxt = VL.VisitorLog(None)
    event(nxt, T0 + 2 * 86400)
    on_its_own = nxt.summary(T0 + 2 * 86400 + 2 * 3600)
    kept = nxt.summary(T0 + 2 * 86400 + 2 * 3600, kept=first["scale"])
    assert (on_its_own["building"], on_its_own["scale_by"]) == (16, None)
    assert (kept["building"], kept["scale_by"], kept["scale"]) == (30, "kept", 3.9)
    total = log.summary(T0 + 4 * 3600, [(T0 + 3.5 * 3600, 40, True)])
    assert (total["at_least"], total["up_to"], total["total"], total["scale_by"]) == (40, 40, 40, None)
    assert total["most"] == 16 and total["scale"] == VL.SCALE         # the total scales nothing
    after = log.summary(T0 + 4 * 3600, [(T0 + 1000, 5, True)])          # "5 came" before they all had
    assert after["up_to"] == 5 + round(3 / VL.DEVICES_PER_PERSON + 7 * VL.SCALE_HIGH)


def test_a_total_is_no_point_on_the_buildings_graph():
    log = VL.VisitorLog(None)
    log.start(T0)
    _building_day(log, range(60), lambda m: 3)
    tl = log.timeline(T0 + 3600, [(T0 + 600, 5), (T0 + 1200, 40, True)])
    assert tl["counts"] == [{"at": int(T0 + 600), "n": 5}]


def test_with_counting_on_a_crowd_in_one_room_is_counted_by_its_devices_and_with_it_off_by_the_room(monkeypatch):
    """ws_occupancy: twelve guests' phones in the living room. Off (no log): one body in a room, one person, as
    every house has it. On: the house's own level first (nothing), then the twelve beyond it."""
    from tests.test_occupancy_people import SCANNERS, _ad, _estimate, _hass
    now = [T0]
    monkeypatch.setattr(_time, "time", lambda: now[0])
    crowd = [ad for i in range(12) for ad in (_ad(f"4F:00:00:00:00:{i:02X}", "s1", -60, apple="Nearby Info"),
                                              _ad(f"4F:00:00:00:00:{i:02X}", "s2", -72, apple="Nearby Info"))]
    assert _estimate(_hass(monkeypatch, ads=crowd, scanners=SCANNERS))["total_estimate"] == 1
    log = VL.VisitorLog(None)
    log.start(T0)
    for k in range(40):
        now[0] = T0 + 60 * k
        h = _hass(monkeypatch, ads=crowd if k >= 20 else [], scanners=SCANNERS)
        h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
        res = _estimate(h)
    assert res["visitors_24h"]["building"] == round(3 / VL.DEVICES_PER_PERSON + 9 * VL.SCALE) == 20
    assert res["total_estimate"] == 20 and res["unknown"] == 20 and res["confidence"] == "low"
    assert res["total_low"] < 20 < res["total_high"] and log.ticks[-1][5] == 20


def test_the_real_counts_are_the_whole_houses_with_each_ones_kind_and_the_last_kept_scale():
    from datetime import datetime, timezone
    from custom_components.padspan_ha import ws_occupancy as O
    def iso(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    # Anyone's count is the house's: recording is an administrator's only while Enhanced security is on.
    training = [{"ts": iso(T0), "actual": 5, "room": "Kitchen", "scale": 9.0},
                {"ts": iso(T0 + 60), "actual": 30, "room": "", "scale": 2.5},
                {"ts": iso(T0 + 120), "actual": 80, "room": "", "came": True},
                {"ts": iso(T0 + 180), "actual": 40, "room": "", "scale": 3.1},
                {"ts": iso(T0 + 240), "actual": 45, "room": "", "scale": 3.6, "by_admin": False},   # a member's too
                {"ts": iso(T0 + 300), "actual": 50, "room": "", "scale": 0.0},                    # never 0
                {"ts": "not a time", "actual": 3, "room": ""}, {"actual": 3}, "nothing"]
    counts, kept = O._real_counts(training)
    assert counts == [(T0 + 60, 30, False, True), (T0 + 120, 80, True, True), (T0 + 180, 40, False, True),
                      (T0 + 240, 45, False, True), (T0 + 300, 50, False, True)] and kept == (3.6, T0 + 240)
    cleared = [dict(o, cleared=True) if isinstance(o, dict) else o for o in training]
    assert all(not c[3] for c in O._real_counts(cleared)[0]) and O._real_counts(cleared)[1] is None
    assert O._accuracy_stats([{"estimated": 10, "actual": 80, "came": True}]) is None


def test_recording_how_many_came_keeps_it_beside_the_days_upper_end_and_a_moments_count_keeps_its_scale(monkeypatch):
    from tests.test_occupancy_people import SCANNERS, _ad, _hass
    from unittest.mock import MagicMock
    from custom_components.padspan_ha import ws_occupancy as O
    now = [T0]
    monkeypatch.setattr(_time, "time", lambda: now[0])
    monkeypatch.setattr(O, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: __import__("datetime").datetime.fromtimestamp(now[0], tz)),
                                                     "fromisoformat": staticmethod(__import__("datetime").datetime.fromisoformat)}))
    crowd = [ad for i in range(12) for ad in (_ad(f"4F:00:00:00:00:{i:02X}", "s1", -60, apple="Nearby Info"),
                                              _ad(f"4F:00:00:00:00:{i:02X}", "s2", -72, apple="Nearby Info"))]
    from tests.test_occupancy_people import _estimate
    log = VL.VisitorLog(None)
    log.start(T0)
    for k in range(40):
        now[0] = T0 + 60 * k
        h = _hass(monkeypatch, ads=crowd if k >= 20 else [], scanners=SCANNERS)
        h.data[DOMAIN][VL.DATA_VISITOR_LOG] = log
        _estimate(h)
    now[0] += 60

    def train(admin=True, **msg):
        conn = MagicMock()
        conn.user = SimpleNamespace(is_admin=admin)
        _run(O.ws_occupancy_train(h, conn, {"id": 1, **msg}))
        answer = conn.send_result.call_args[0][1]
        return answer["observation"], answer["scale_note"]

    # With Enhanced security off (the default) a member's count is the house's, as an administrator's.
    here, note = train(admin=False, actual_count=30)
    assert here["scale"] == round((30 - 3 / VL.DEVICES_PER_PERSON) / 9, 1) and "came" not in here and note == "scales"
    assert "by_admin" not in here
    up_to = _estimate(h)["visitors_24h"]["up_to"]
    came, note = train(admin=False, actual_count=50, came=True)
    assert came["came"] is True and "scale" not in came and came["estimated"] == up_to and note is None
    assert _estimate(h)["visitors_24h"]["total"] == 50                 # their Came in all is the day's number
    room, note = train(actual_count=4, room="Kitchen", came=True)
    assert "came" not in room and "scale" not in room
    # Back to the default, by whoever may record (a member too, with Enhanced security off): nothing scales, kept or
    # in the day; the counts stay.
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=False)
    _run(O.ws_occupancy_scale_clear(h, conn, {"id": 2}))
    assert conn.send_result.call_args[0][1] == {"ok": True, "cleared": 1}
    v = _estimate(h)["visitors_24h"]
    assert (v["scale_by"], v["scale"], v["counted"]) == (None, VL.SCALE, 50)
    assert len(h.data[DOMAIN][DATA_SETTINGS].data["occupancy_training"]) == 3


# ── The review of 0e7858dec: each of these failed there ──
# A house of 2 known people and 6 devices of its own nobody claims; 26 guests' devices heard, arriving over an hour,
# staying 7 hours, each chain breaking every 45 minutes. The model's own answer at the peak is 50 (2 + 3 / 1.25 +
# 23 x 2); its day's range at SCALE_LOW and SCALE_HIGH is 39 to about 71.

def _party_parts(lead_s, known=lambda t: 2, stay=0, until_h=11.0, quiet_s=0):
    """The party house, counting switched on lead_s before the guests (not yet run): the log, the guests' first
    minute, what is heard at a minute and who is known then. `stay` of the guests stay on to until_h, each unheard
    for quiet_s at every break of its chain (in a pocket, behind a crowd) once the party is over."""
    rnd = _random.Random(2)
    on = T0
    p0 = on + lead_s
    house = [(f"h{i}", own_receivers(500 + i), on - 3600, p0 + 40 * 3600, rnd.uniform(0, 900)) for i in range(6)]
    guests = [(f"g{i}", own_receivers(i), p0 + rnd.uniform(0, 3600), p0 + 7 * 3600 + rnd.uniform(0, 1800),
               rnd.uniform(0, 900)) for i in range(26)]
    guests = [(g[0], g[1], g[2], p0 + until_h * 3600 if i < stay else g[3], g[4]) for i, g in enumerate(guests)]

    def at(t):
        seen = {}
        for ident, fp, arrive, leave, phase in house:
            a = _rotating(ident, fp, arrive, leave, phase, t)
            if a:
                seen[a] = fp
        for n, (ident, fp, arrive, leave, phase) in enumerate(guests):
            jump = int((t - arrive + phase) // 2700)
            if n < stay and t >= p0 + 7.5 * 3600 and (t - arrive + phase) % 2700 < quiet_s:
                continue
            jfp = fp if jump % 2 == 0 else {k + "x": v - 20 for k, v in fp.items()}
            a = _rotating(f"{ident}.{jump}", jfp, arrive, leave, phase, t)
            if a:
                seen[a] = jfp
        return seen

    def people(t):
        return [{"name": f"K{i}", "entity_id": f"person.k{i}", "room": "Kitchen"} for i in range(known(t))]

    log = VL.VisitorLog(None)
    log.start(on)
    return log, p0, at, people


def _party_house(lead_s, known=lambda t: 2, hours_after=3.0):
    """The party house, run to hours_after the party's end (7.5 h). Returns the log and the guests' first minute."""
    log, p0, at, people = _party_parts(lead_s, known)
    _heard(log, T0, p0 + (7.5 + hours_after) * 3600, at, people=people)
    return log, p0


def test_switched_on_fifteen_minutes_before_guests_the_party_is_never_the_houses_own():
    """B1: the level was ranked within the log, so a log mostly of the party took the party for the house: switched
    on 15 minutes before, the wall read 30-34 from 5 1/4 hours. The level heard while counting settled is kept
    (the household's, as the switch says), and a young log goes by it."""
    for lead in (15 * 60, 30 * 60, 3600):
        log, p0 = _party_house(lead, hours_after=0.5)
        reads = [log.summary(p0 + h * 3600)["building"] for h in (2, 3, 4, 5, 6, 7)]
        assert all(44 <= r <= 52 for r in reads), (lead, reads)
        assert log.own["level"] == 6 and log.own["at"] == T0


def test_a_known_guest_at_the_party_lifts_the_houses_level_by_their_own_devices_at_most():
    """B2: the level for three known people home came only from quarter-hours with three home: the party's own. One
    known guest more lifts it by their phone and watch at most (OWN_DEVICES), and their leaving moves nothing."""
    def known(t):
        return 2 + (p0[0] + 1800 <= t < p0[0] + 7 * 3600)
    p0 = [T0 + 24 * 3600]
    log, start = _party_house(24 * 3600, known=known, hours_after=0.5)
    assert start == p0[0]
    reads = [log.summary(start + h * 3600)["building"] for h in (2, 3, 4, 5, 6, 6.9)]
    assert all(41 <= r <= 52 for r in reads), reads


def test_the_days_range_holds_still_until_the_party_leaves_the_day():
    """B3: every minute was read again against the day's level now, so the range moved by itself hours later (up to
    80, 78, 70, 80). A minute no longer recounted keeps what it gave: from the party's end until the party leaves
    the window, at least and up to do not move."""
    log, p0 = _party_house(24 * 3600, hours_after=0.5)
    reads = set()
    t = p0 + 8 * 3600
    rnd_end = p0 + 20 * 3600
    while t < rnd_end:
        _heard(log, t, t + 3600, lambda x: {a: fp for ident, fp in ((f"h{i}", own_receivers(500 + i)) for i in range(6))
                                            for a in [f"{ident}#late{int(x // 900)}"]})
        t += 3600
        s = log.summary(t)
        reads.add((s["at_least"], s["up_to"], s["most"]))
    assert len(reads) == 1, reads


def test_a_count_at_a_thin_moment_or_of_one_room_scales_nothing_and_a_scale_is_held_to_its_band():
    """B4: a count's scale had no guard: "4 here" kept a scale of 0 (every later party read about 4), "20 here" at a
    thin moment kept 5.2. A count scales only with SCALE_MIN_DEVICES beyond the house's own then, never from 0, is
    held to SCALE_MIN-SCALE_MAX, and a newer one takes its place."""
    log, p0 = _party_house(24 * 3600, hours_after=0.5)
    busy, thin = p0 + 3 * 3600, p0 + 20 * 60
    assert log.summary(thin)["beyond"] < VL.SCALE_MIN_DEVICES
    for counts, why in (([(thin, 20)], "few"), ([(thin, 5)], "few"), ([(busy, 2)], "low")):   # thin; thin; not above
                                                                                            # the known people
        s = log.summary(busy + 60, counts)
        assert (s["scale_by"], s["scale"], s["scale_refused"]) == (None, VL.SCALE, why), counts
    assert log.summary(busy + 60, [(busy, 20)])["scale"] == VL.SCALE_MIN      # one floor counted: held to one a device
    assert log.summary(busy + 60, [(busy, 400)])["scale"] == VL.SCALE_MAX     # a typo: held to four
    both = log.summary(busy + 3600, [(busy, 120), (busy + 1800, 60)])
    assert (both["scale_count"], both["scale_at"]) == (60, busy + 1800)       # the newer count
    assert log.summary(busy + 60, kept=(0.0, busy))["scale_by"] is None        # a kept 0 is none
    assert log.summary(busy + 60, kept=(9.0, busy))["scale"] == VL.SCALE_MAX


def test_a_file_from_0_38_391_loads_and_this_versions_ticks_are_ones_it_loads():
    """C1: 0.38.391 loads only ticks of four to six fields, and kept the old lower end's devices heard all along in
    the fifth. This version keeps six, the household's devices heard in the fifth, and says so (FORMAT); a file
    without that reads no household's devices heard."""
    log = VL.VisitorLog(None)
    log.start(T0)
    evening(log, [Device("a", own_receivers(1), T0, T0 + 3600)], T0, T0 + 3600)
    data = log._data()
    assert data["v"] == VL.FORMAT and all(len(t) == 6 for t in data["ticks"]) and data["own"]["level"] == 1
    assert data["over"] and all(len(r) == 4 for r in data["over"])
    old = {k: data[k] for k in ("known", "addrs", "started")}
    old["ticks"] = [list(t[:4]) + [9] + [t[5]] for t in data["ticks"]]       # 0.38.391's: 9 heard all along

    class _S:
        async def async_load(self):
            return old

    again = VL.VisitorLog(None)
    again.store = _S()
    VL.time.time, real = (lambda: T0 + 3600), VL.time.time
    try:
        _run(again.async_load())
    finally:
        VL.time.time = real
    assert len(again.ticks) == len(log.ticks) and all(t[4] == 0 for t in again.ticks)
    assert again.own is None and again.over == {} and again.summary(T0 + 3600) is not None


def test_the_range_read_every_five_minutes_for_twelve_hours_after_a_party_does_not_move():
    """B9 of the second review: up to still moved by itself, through chains counted again at every read (113 to 130
    over the real night's quiet day, 80 to 95 after "80 came"). Four of the guests stay on to 11 h, their chains
    breaking every 45 minutes while the count is still up, each unheard for 8 minutes at a break (the real night's
    tail: chains begun after a silence longer than the old path bridged), and household devices wake now and then
    on the quiet day: from the party's last quarter-hour on, at least and up to hold still, a recorded total with
    them. On 53285657a's chain path it fails."""
    log, p0, at, people = _party_parts(24 * 3600, stay=4, until_h=11.0, quiet_s=480)
    _heard(log, T0, p0 + 8 * 3600, at, people=people)
    wakes = _wakes(21, p0 + 8 * 3600, p0 + 20 * 3600)

    def later(t):
        seen = at(t)
        for first, last, addrs in wakes:
            if first <= t and t - last <= 120:
                seen.update({a: WAKER for a in addrs})
        return seen

    total = [(p0 + 7.5 * 3600, 80, True)]
    reads, with_total = set(), set()
    t = p0 + 8 * 3600
    while t < p0 + 20 * 3600:
        _heard(log, t, t + 300, later, people=people)
        t += 300
        if t >= p0 + 8.5 * 3600:                 # the party's last quarter-hour over and settled
            s, c = log.summary(t), log.summary(t, total)
            reads.add((s["at_least"], s["up_to"]))
            with_total.add((c["at_least"], c["up_to"]))
    assert len(reads) == 1 and with_total == {(80, 80)}, (sorted(reads), sorted(with_total))


def test_up_to_keeps_the_noise_its_rises_were_read_with():
    """C17 of the third review: up to took the house's noise from the latest minute, measured again at every read,
    so in a house whose own devices swung the day before a party (noise about 6) and were steady after it (3), up
    to went 63 to 60 hours later with nobody coming or going. It keeps the noise of the quarter-hour of its top.
    The minutes are written as the estimate would, the log learning and freezing every 5 minutes as note() does."""
    rnd = _random.Random(5)
    start = T0 - 300
    p0 = start + 26 * 3600
    log = VL.VisitorLog(None)
    log.start(start)
    log.listen_from = None
    reads, noises = set(), set()
    t = start
    while t < p0 + 23 * 3600:
        if t < p0:
            others = rnd.randint(2, 10)                 # the house's own, unsteady
        elif t < p0 + 3 * 3600:
            others = 6 + 24 + rnd.randint(-1, 1)        # a party: 24 devices beyond
        else:
            others = rnd.randint(4, 6)                  # the house's own, steady
        log.ticks.append([t, 3, others, 0, 0, 3])
        if int(t - start) % 300 == 0:
            lv = log._levels(t)
            log._learn(lv, t)
            log._freeze(log._levels(t), t)
            if t >= p0 + 4 * 3600:
                s = log.summary(t)
                reads.add((s["at_least"], s["up_to"]))
                noises.add(s["noise"])
        t += 60
    assert len(noises) > 1 and len(reads) == 1, (noises, reads)
