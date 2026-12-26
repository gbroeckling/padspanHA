# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Counting never changes what PadSpan does (2026-12-26).

The usage counters (telemetry.bump) are counted right beside real work all over PadSpan: an alert's send, a tag's
arrival or departure (presence_coordinator._run_automations), a saved label. Some callers wrap the call, most do not,
and a counter that raised could lose the alert it sat beside. So the rule is bump's own: whatever it is given and
whatever state the counters are in, it never raises, counts nothing wrong, and a failure is noted as a quiet error
(quiet_errors.py, its own site). The same for the counting functions callers use the same way: enabled (the switch
callers ask before they count) and count_house_notice (an alarm's notice counted)."""
from __future__ import annotations

import threading
from types import SimpleNamespace as NS

import pytest

from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN

GOOD = "wall_placed"          # a word on the list (tests/test_telemetry.py counts it too)


def _house(on=True):
    return NS(data={DOMAIN: {DATA_SETTINGS: NS(data={"telemetry_enabled": on})}}, loop_thread_id=threading.get_ident())


@pytest.fixture(autouse=True)
def _no_disk(monkeypatch):
    """The save is held apart (its own test below): a count is a dict increment, then a save asked for."""
    saves = []
    monkeypatch.setattr(T, "_persist_counters", lambda hass, now=False: saves.append(now))
    return saves


def _counters(h):
    return h.data[DOMAIN].get(T._DATA_COUNTERS)


class _Raises:
    def __str__(self):
        raise RuntimeError("no words")

    __format__ = lambda self, spec: str(self)   # noqa: E731
    __int__ = lambda self: 1 // 0               # noqa: E731

    def __bool__(self):
        raise RuntimeError("no truth")


BAD_NAMES = [None, 7, 2.5, ["wall_placed"], {"wall_placed": 1}, {"wall_placed"}, b"wall_placed", _Raises(), ""]
# Fixed ids, never a value's repr: an object's has its address in it, which differs per xdist worker.
BAD_NAME_IDS = ["None", "int", "float", "list", "dict", "set", "bytes", "raises", "empty"]
BAD_AMOUNTS = ["abc", None, float("nan"), float("inf"), -float("inf"), object(), [1], {"n": 1}, _Raises(), "1e999"]
BAD_AMOUNT_IDS = ["text", "None", "nan", "inf", "minus_inf", "object", "list", "dict", "raises", "huge_text"]


@pytest.mark.parametrize("name", BAD_NAMES, ids=BAD_NAME_IDS)
def test_a_bad_name_counts_nothing_and_never_raises(name):
    h = _house()
    assert T.bump(h, name) is False
    assert T.bump(h, name, 3) is False
    assert not _counters(h)
    assert T.bump(h, GOOD) is True and _counters(h) == {GOOD: 1}, "a good count still counts after it"


@pytest.mark.parametrize("n", BAD_AMOUNTS, ids=BAD_AMOUNT_IDS)
def test_a_bad_amount_counts_nothing_and_never_raises(n):
    h = _house()
    assert T.bump(h, GOOD, 2) is True
    before = Q.COUNTS["telemetry:bump"]
    assert T.bump(h, GOOD, n) is False
    assert _counters(h) == {GOOD: 2}, "nothing counted for it, and what was counted is kept"
    assert Q.COUNTS["telemetry:bump"] == before + 1, "noted as a quiet error at its own site"
    assert T.bump(h, GOOD) is True and _counters(h) == {GOOD: 3}


def test_amounts_count_as_they_always_did():
    """Not a change of what is counted: a whole number counts that many, anything at or under one counts one, a
    number written as text or with a fraction counts its whole part (bump's max(1, int(n)), as before)."""
    h = _house()
    for n, total in ((1, 1), (5, 6), (0, 7), (-3, 8), (2.9, 10), ("4", 14), (True, 15)):
        assert T.bump(h, GOOD, n) is True
        assert _counters(h) == {GOOD: total}, (n, _counters(h))


# The house's state, damaged: none of these is off, yet nothing can be counted.
def _no_domain(h): del h.data[DOMAIN]
def _domain_a_list(h): h.data[DOMAIN] = ["not", "a", "dict"]
def _settings_without_data(h): h.data[DOMAIN][DATA_SETTINGS] = NS()
def _settings_data_a_list(h): h.data[DOMAIN][DATA_SETTINGS] = NS(data=["telemetry_enabled"])
def _no_data(h): del h.data


@pytest.mark.parametrize("damage", [_no_domain, _domain_a_list, _settings_without_data, _settings_data_a_list, _no_data],
                         ids=lambda f: f.__name__)
def test_damaged_settings_or_domain_never_raise_and_count_nothing(damage):
    h = _house()
    damage(h)
    assert T.bump(h, GOOD) is False
    assert T.enabled(h) is False, "not known to be on: off"


@pytest.mark.parametrize("counters", [[], None, "x", {GOOD: "lots", "tab:overview": 4}, {GOOD: _Raises(), "tab:overview": 4}],
                         ids=["a list", "None", "a string", "a count not a number", "a count that raises"])
def test_damaged_counters_never_raise_and_are_never_counted_wrong(counters):
    h = _house()
    h.data[DOMAIN][T._DATA_COUNTERS] = counters
    was = repr(counters)
    assert T.bump(h, GOOD) is False
    assert repr(h.data[DOMAIN][T._DATA_COUNTERS]) == was, "a damaged count is left as it was"
    if isinstance(counters, dict):
        assert T.bump(h, "tab:overview") is True and h.data[DOMAIN][T._DATA_COUNTERS]["tab:overview"] == 5, \
            "the other counts still count"


def test_a_house_that_is_off_counts_nothing():
    h = _house(on=False)
    assert T.bump(h, GOOD) is False and not _counters(h)


def test_a_save_that_raises_never_reaches_the_caller(monkeypatch, _no_disk):
    """The counters' save (_persist_counters) failing in any way: its loop gone, its store raising."""
    monkeypatch.undo()
    h = _house()

    class _Loop:
        def call_soon_threadsafe(self, *a):
            raise RuntimeError("Event loop is closed")

    class _Store:
        async def async_save(self, data):
            raise OSError("disk full")

        def __getattr__(self, name):
            raise OSError("disk gone")

    h.loop = _Loop()
    h.loop_thread_id = threading.get_ident() + 1          # counted from another thread: handed to the loop, which is gone
    assert T.bump(h, GOOD) is True and _counters(h) == {GOOD: 1}, "counted in memory, the save's failure noted"
    h.loop_thread_id = threading.get_ident()
    h.data[DOMAIN][T._DATA_COUNTERS_STORE] = _Store()
    def _no_task(coro):
        coro.close()
        raise RuntimeError("no tasks now")
    h.async_create_task = _no_task
    T._persist_counters(h, now=True)
    assert T.bump(h, GOOD) is True and _counters(h) == {GOOD: 2}


def test_count_house_notice_never_raises():
    """The alarm's notice is counted beside its send (presence_coordinator._notice_counted): its words off the list,
    or ones that cannot even be written, count nothing."""
    h = _house()
    T.count_house_notice(h, _Raises(), "sent")
    T.count_house_notice(h, "alarm", _Raises())
    T.count_house_notice(h, None, None)
    assert not _counters(h)
    T.count_house_notice(h, "alarm", "sent")
    assert _counters(h) == {"house_notice:alarm:sent": 1}


def test_every_counting_function_is_one_guarded_place():
    """The rule lives in the counting functions themselves: bump, enabled and count_house_notice each catch and note
    their own failure (their own site in quiet_errors.SITES)."""
    for site in ("telemetry:bump", "telemetry:enabled", "telemetry:count_house_notice"):
        assert site in Q.SITES, site
