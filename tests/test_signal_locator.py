# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The signal map at work (signal_locator.py): made from what a house has kept, speaking only where it knows, every packet
used, and nothing at all while the setting is off."""

from __future__ import annotations

import random
import time
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_beacon_store as BS
from custom_components.padspan_ha import robot_signal as RSIG
from custom_components.padspan_ha import signal_locator as sl
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from tests.conftest import MockStore
from tests.test_honest_accuracy import make_coord
from tests.test_signal_map import FLOOR_Z, ROOMS, RX, _drive, _field, _reading

IDS = ["main", "upper"]
KEY = "ibeacon:tag"


def _clean_file(heard, rng, oid="bo_1"):
    """A robot's clean of the whole ground floor, as robot_signal keeps it."""
    way = _drive(0)
    t = [10.0 * k for k in range(len(way))]
    rx = sorted(RX)
    rows = []
    for k, (x, y, f) in enumerate(way):
        q = _reading(heard, rng, x, y, f)
        rows += [[int(t[k] // 2) + j, [[rx.index(r), 2, round(v, 1)] for r, v in q.items()]] for j in (-1, 0, 1) if t[k] or j >= 0]
    return {"v": 1, "outing": oid, "t0": 1e9, "floor_id": "main", "frame": "ok", "bin_s": 2.0, "rx": rx, "rows": rows,
            "track": [[a, x, y, 0.0] for a, (x, y, _f) in zip(t, way, strict=True)], "published": []}


async def _keep(st, rec):
    """A clean ended: its file, and its record (the record decides what of the file may be used, S.drive_rule)."""
    RSIG.save_sync(st.dir, rec)
    await st.async_append({"v": 1, "kind": "outing", "id": rec["outing"], "ts": time.time(), "frame": rec["frame"],
                           "came_off": False, "tag": {}, "judged": 3})


@pytest.fixture
async def home(tmp_path):
    rng = random.Random(7)
    heard = _field(rng)
    h = SimpleNamespace(data={}, tasks=[])
    h.config = SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p)))

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    h.async_create_background_task = lambda coro, _name: h.tasks.append(coro)
    model = SimpleNamespace(
        room_geometry_m=lambda: {n: {"type": "poly", "floor_id": IDS[f], "points_m": [list(q) for q in p]} for n, f, p in ROOMS},
        scanner_positions_m=lambda: {r: {"x_m": x, "y_m": y, "floor_id": IDS[f], "z_m": z} for r, (x, y, f, z) in RX.items()},
        floor_base_elevations_m=lambda: dict(zip(IDS, FLOOR_Z, strict=True)), floor_stack_index=lambda: {"main": 0, "upper": 1})
    cal = SimpleNamespace(data={"points": []}, _rf_changes=0, excluded_sources=lambda: set(h.excluded))
    h.excluded = set()
    st = BS.BeaconStore(h)
    st.store = MockStore()
    vs = SimpleNamespace(data={"link": {"floor_id": "main", "dock": {"x_m": 0.2, "y_m": 0.2}}}, _beacon=SimpleNamespace(o=None))
    settings = SimpleNamespace(data={sl.SETTING: True})
    h.data = {DOMAIN: {DATA_SETTINGS: settings, DATA_MODEL: model, DATA_CALIBRATION: cal, BS.DATA_STORE: st, vi.DATA_VACUUM: vs}}
    await _keep(st, _clean_file(heard, rng))
    return SimpleNamespace(hass=h, loc=sl.SignalLocator(h), heard=heard, rng=rng, cal=cal, store=st, settings=settings)


async def _settle(home):
    """The looks asked for, done."""
    while home.hass.tasks:
        await home.hass.tasks.pop(0)


async def _walk(home, monkeypatch, way, **kw):
    """Polls every 10 s along a way; the last answer."""
    t = [5000.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: t[0])
    for x, y, f in way:
        t[0] += 10.0
        await home.loc.async_poll({KEY: ({"AA"}, _reading(home.heard, home.rng, x, y, f, **kw))})
        await _settle(home)
    return home.loc.now.get(KEY)


async def test_off_it_does_nothing_at_all(home, monkeypatch):
    home.settings.data[sl.SETTING] = False
    monkeypatch.setattr(sl, "Ears", lambda *a: 1 / 0)
    assert await _walk(home, monkeypatch, [(3, 2, 0)] * 3) is None and not home.hass.tasks and home.loc.map is None


async def test_a_clean_makes_the_map_and_the_map_follows_a_device(home, monkeypatch):
    got = await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 8)
    assert home.loc.map.squares > 80 and got["floor_id"] == "main" and got["nearest_room"] == "Living"
    assert abs(got["x_m"] - 3.0) < 1.5 and abs(got["y_m"] - 2.5) < 1.5 and 0.5 <= got["confidence"] <= 1
    got = await _walk(home, monkeypatch, [(3.0 + k, 2.5, 0) for k in range(8)] + [(10.5, 2.5, 0)] * 4)
    assert got["nearest_room"] == "Kitchen"


async def test_it_leaves_the_floor_nobody_measured_to_the_other_methods(home, monkeypatch):
    assert await _walk(home, monkeypatch, [(3.0, 3.0, 1)] * 8) is None
    path = home.loc._paths[KEY][0]
    assert path.where()["floor"] == 1 and not sl.speaks(path.where()), "it thinks so, and says nothing"


def test_when_it_speaks():
    w = {"know": 3.0, "floor_p": 0.9, "alone": 0.9, "room_p": 0.7}
    assert sl.speaks(w) and not sl.speaks(None)
    for k, v in (("know", 1.0), ("floor_p", 0.6), ("alone", 0.6), ("room_p", 0.4)):
        assert not sl.speaks({**w, k: v}), k
    assert sl.speaks({**w, "know": 0.6, "room_p": 0.9}) and not sl.speaks({**w, "know": 0.4, "room_p": 1.0}), "little known: surer"


def test_a_device_begins_on_the_map_when_it_is_sure_twice_and_stays_through_a_few_doubtful_polls():
    """Reviewed 2026-12-16: one unsure poll handed the place to another method, 2.9 m away, and the next one took it back."""
    def w(sure, floor=0):
        return {"know": 3.0, "floor_p": 0.9, "alone": 0.9 if sure else 0.5, "room_p": 0.9, "floor": floor}

    def run(steps, every=10.0):
        v = sl.Voice()
        return [v.hears(x, every * k, None if x is None else {"n": k}) for k, x in enumerate(steps)]

    def shown(steps, every=10.0):
        return [x is not None for x in run(steps, every)]
    assert shown([w(s) for s in (1, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0, 0, 1, 1)]) == \
        [False, False, False, True, True, True, True, True, True, True, True, False, False, True]
    assert shown([w(1), w(1), w(0, 1), w(1)]) == [False, True, False, False], "unsure, and on another floor: not held there"
    up = run([w(1), w(1), w(1, 1), w(1, 1), w(1, 1)])
    assert [x and x["n"] for x in up] == [None, 1, 1, 3, 4], "another floor takes two sure polls as well"
    assert [x and x["n"] for x in run([w(1), w(1), w(1, 1), w(1), w(1)])] == [None, 1, 1, 3, 4], "one look at it was no move"
    slow = [w(1) if k % 6 == 0 else None for k in range(40)]
    assert shown(slow, 5.0) == [False] * 6 + [True] * 34, "a beacon heard every 30 s"
    gone = run([w(1), w(1)] + [None] * 9)
    assert [x and x["n"] for x in gone] == [None, 1, 1, 1, 1, 1, 1, 1, None, None, None], "a minute after the last sure one it is over"


async def test_one_good_minute_in_each_room_is_enough_to_speak_in_a_house_without_a_robot(home, monkeypatch):
    (home.store.dir / "signal" / "bo_1.json.gz").unlink()
    # Collected yesterday, whatever day the suite runs: a fixed date grew older than signal_evidence's OLD_DAYS
    # (120) from mid-April 2027 and the points counted as old.
    yesterday = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 86400))
    home.cal.data["points"] = [
        {"id": n, "label": "Phone", "x_m": x, "y_m": y, "floor_id": "main", "collected_at": yesterday,
         "scanner_readings": [{"source": r, "mean_rssi": v, "rssi_samples": [v, v - 1, v + 1]}
                              for r, v in _reading(home.heard, home.rng, x, y, 0, noise=1.0).items()]}
        for n, x, y in (("l", 4.0, 2.5), ("k", 10.0, 2.5), ("h", 3.0, 6.0), ("o", 9.0, 6.0))]
    got = await _walk(home, monkeypatch, [(10.0, 2.0, 0)] * 8)
    assert got and got["nearest_room"] == "Kitchen" and got["floor_id"] == "main"


async def test_the_map_is_made_again_only_when_something_changed(home, monkeypatch):
    made = []
    real = home.loc._build
    monkeypatch.setattr(home.loc, "_build", lambda *a: made.append(1) or real(*a))
    t = [0.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: t[0])

    async def look(after=sl.REMAKE_S + 1):
        t[0] += after
        await home.loc.async_poll({})
        await _settle(home)
        await home.loc.async_poll({})                   # the poll that takes it
        return len(made)
    assert await look() == 1 and await look() == 1
    home.loc.look()
    assert not home.hass.tasks, "not before LOOK_S is over"
    pin = {"id": "p", "label": "[auto] TV", "device_id": "tv", "x_m": 2.0, "y_m": 2.0, "floor_id": "main",
           "scanner_readings": [{"source": r, "mean_rssi": -60.0, "rssi_samples": [-60, -61]} for r in ("a", "b")]}
    home.cal.data["points"], home.cal._rf_changes = [pin], 1
    assert await look() == 2
    home.cal.data["points"], home.cal._rf_changes = [pin, {**pin, "id": "q"}], 2
    assert await look() == 2, "a pinned beacon's next copy of its one spot is no news"
    await _keep(home.store, _clean_file(home.heard, home.rng, "bo_2"))
    assert await look() == 3 and len(home.loc._files) == 2
    home.hass.data[DOMAIN][DATA_MODEL].floor_stack_index = lambda: {"main": 1, "upper": 2}
    assert await look(sl.LOOK_S + 1) == 3, "at most every REMAKE_S"
    assert await look() == 4, "the storeys changed"
    home.hass.excluded = {"a"}
    assert await look() == 5 and "a" not in home.loc.map.mu, "a receiver switched off is out of the map"


async def test_no_new_map_while_a_robot_cleans_and_the_clean_is_no_judge_of_itself(home, monkeypatch):
    from custom_components.padspan_ha.robot_beacon import beacon_for
    t = [0.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: t[0])
    bk = beacon_for(home.hass.data[DOMAIN][vi.DATA_VACUUM])

    async def look():
        t[0] += sl.REMAKE_S + 1
        await home.loc.async_poll({})
        await _settle(home)
        await home.loc.async_poll({})
        return set(home.loc._files)
    RSIG.save_sync(home.store.dir, _clean_file(home.heard, home.rng, "bo_2"))
    bk.o = {"id": "bo_2", "t_start": sl.time.time()}
    assert await look() == {"bo_1"}, "the first map after a restart, without the clean going on"
    was = home.loc.map
    await _keep(home.store, _clean_file(home.heard, home.rng, "bo_3"))
    assert await look() == {"bo_1"} and home.loc.map is was
    bk.o["t_start"] -= sl.CLEAN_MAX_S + 1
    assert await look() == {"bo_1", "bo_3"} and home.loc.map is not was, "stuck under a bed since yesterday is not cleaning"
    was = home.loc.map
    RSIG.save_sync(home.store.dir, _clean_file(home.heard, random.Random(1), "bo_2"))
    assert await look() == {"bo_1", "bo_3"} and home.loc.map is was, "its own file, saved every 5 minutes, makes no new map"
    home.cal._rf_changes, home.cal.data["points"] = 1, [{"id": "n", "label": "Phone", "x_m": 1.0, "y_m": 1.0, "floor_id": "main"}]
    bk.o = None
    assert await look() == {"bo_1", "bo_2", "bo_3"} and home.loc.map is not was


async def test_a_new_map_waits_for_the_next_poll_and_the_paths_go_on_over_it(home, monkeypatch):
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 6)
    path, old = home.loc._paths[KEY][0], home.loc.map
    new = home.loc._build(*_inputs(home))
    home.loc._made = [new]
    assert home.loc.map is old
    await home.loc.async_poll({})
    assert home.loc.map is new[0] and home.loc._paths[KEY][0] is path and path.m is new[0]
    home.loc._made = [(new[0], ["cellar", *new[1]])]
    await home.loc.async_poll({})
    assert not home.loc._paths, "other floors: every path starts afresh"
    home.loc._made = [None]
    await home.loc.async_poll({})
    assert home.loc.map is None and not home.loc.now, "nothing left to make one from: the old one is over"


async def test_the_rooms_over_one_it_measured_that_it_never_did_are_named_once_a_map(home, monkeypatch):
    """For "Floor unsure" (presence_coordinator._placed): the robovac cleaned the ground floor and nothing upstairs."""
    assert home.loc.unmeasured("Living") == [], "no map yet"
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 3)
    assert home.loc.unmeasured("Living") == [{"floor_id": "upper", "room": "Bedroom"}]
    assert home.loc.unmeasured("Kitchen") == [{"floor_id": "upper", "room": "Office"}]
    assert home.loc.unmeasured("Bedroom") == home.loc.unmeasured("Gone") == home.loc.unmeasured("") == home.loc.unmeasured(None) == []
    asked = []
    real = sl.SignalMap.unmeasured_stacked
    monkeypatch.setattr(sl.SignalMap, "unmeasured_stacked", lambda m, *a: asked.append(m) or real(m, *a))
    home.loc.unmeasured("Living")
    assert not asked, "worked out once a map"
    home.loc._made = [home.loc._build(*_inputs(home))]
    await home.loc.async_poll({})
    assert home.loc.unmeasured("Hall") == [{"floor_id": "upper", "room": "Bedroom"}] and asked == [home.loc.map]
    home.settings.data[sl.SETTING] = False
    await home.loc.async_poll({})
    assert home.loc.unmeasured("Living") == [], "turned off: nothing"


def _inputs(home, points=(), adjusted=frozenset()):
    d = home.hass.data[DOMAIN][DATA_MODEL]
    files = RSIG.list_sync(home.store.dir)
    outings = [{"kind": "outing", "id": f["outing"], "frame": "ok", "came_off": False, "tag": {}} for f in files]
    return (d.room_geometry_m(), d.scanner_positions_m(), d.floor_base_elevations_m(), d.floor_stack_index(), {}, home.store.dir,
            files, outings, points, frozenset(), adjusted, 2e9)


def test_a_pinned_beacons_points_give_nothing_for_a_receiver_with_an_adjustment(home, monkeypatch):
    """The program took them with it; the robot's cleans, the packets and the owner's points are as heard."""
    seen = []
    monkeypatch.setattr(sl, "SignalMap", lambda _c, _r, ev, *_a: seen.append({e[6]: sorted(e[4]) for e in ev}) or SimpleNamespace(mu={}))
    rd = [{"source": r, "mean_rssi": -60.0, "rssi_samples": [-60, -61]} for r in ("a", "b", "c")]
    pts = [{"id": "1", "label": "[auto] TV", "device_id": "tv", "x_m": 2.0, "y_m": 2.0, "floor_id": "main", "scanner_readings": rd},
           {"id": "2", "label": "Phone", "x_m": 3.0, "y_m": 2.0, "floor_id": "main", "scanner_readings": rd}]
    home.loc._build(*_inputs(home, pts, frozenset({"a"})))
    assert seen[0]["pinned:tv"] == ["b", "c"] and seen[0]["own:2"] == ["a", "b", "c"]


async def test_a_step_under_way_when_it_is_stopped_leaves_nothing_behind(home, monkeypatch):
    """And a second poll does not step the same paths at the same time."""
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 6)
    q, seen = {KEY: ({"AA"}, _reading(home.heard, home.rng, 3.0, 2.5, 0))}, []

    async def slow(fn, *a):
        got = fn(*a)
        await home.loc.async_poll(q)
        seen.append(dict(home.loc.now))
        home.loc.stop()
        return got
    home.hass.async_add_executor_job = slow
    await home.loc.async_poll(q)
    assert seen == [{}] and not home.loc.now and not home.loc._paths and not home.loc._ears
    await home.loc.async_poll(q)
    assert not home.loc._ears and not home.hass.tasks, "stopped is stopped"


async def test_a_fresh_start_during_a_step_is_kept_fresh(home, monkeypatch):
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 6)
    real = home.hass.async_add_executor_job

    async def meanwhile(fn, *a):
        got = await real(fn, *a)
        home.loc.fresh()
        return got
    home.hass.async_add_executor_job = meanwhile
    await home.loc.async_poll({KEY: ({"AA"}, _reading(home.heard, home.rng, 3.0, 2.5, 0))})
    assert not home.loc._paths and not home.loc.now and home.loc.map is not None


async def test_suspended_it_listens_to_nothing_and_turned_off_meanwhile_it_forgets(home, monkeypatch):
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 6)
    assert home.loc._ears
    home.loc.rest()
    assert not home.loc._ears and not home.loc.now and home.loc.map is not None
    home.settings.data[sl.SETTING] = False
    home.loc.rest()
    assert home.loc.map is None and not home.loc._files


async def test_one_device_whose_step_fails_does_not_silence_the_others(home, monkeypatch):
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 6)
    q = _reading(home.heard, home.rng, 3.0, 2.5, 0)
    home.loc._paths["bad"] = (SimpleNamespace(p=None, t=0.0, step=lambda *a: 1 / 0), 0.0)
    await home.loc.async_poll({"bad": ({"BB"}, q), KEY: ({"AA"}, q)})
    assert set(home.loc.now) == {KEY} and "bad" not in home.loc._paths


async def test_turned_off_it_forgets_everything_and_starts_again_when_turned_on(home, monkeypatch):
    await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 6)
    home.settings.data[sl.SETTING] = False
    await home.loc.async_poll({})
    assert home.loc.map is None and not home.loc._ears and not home.loc._paths and not home.loc._files
    home.settings.data[sl.SETTING] = True
    assert (await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 8))["nearest_room"] == "Living"


async def test_a_map_that_cannot_be_made_leaves_everything_to_the_others(home, monkeypatch):
    monkeypatch.setattr(home.loc, "_build", lambda *a: 1 / 0)
    assert await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 4) is None and home.loc.map is None and not home.loc._building
    (home.store.dir / "signal" / "bo_1.json.gz").unlink()
    fresh = sl.SignalLocator(home.hass)
    home.loc = fresh
    assert await _walk(home, monkeypatch, [(3.0, 2.5, 0)] * 4) is None, "nothing measured yet: no map"


async def test_every_packet_of_the_last_seconds_not_one(home, monkeypatch):
    t = [100.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: t[0])
    home.loc._listen({"AA", "BB"}, t[0])
    a, b = home.loc._ears["AA"][0], home.loc._ears["BB"][0]
    for at, ears, src, v in ((90.0, a, "k", -20), (95.0, a, "k", -60), (96.0, a, "k", -70), (97.0, b, "k", -80), (99.0, a, "m", -90)):
        t[0] = at
        ears._on_adv(SimpleNamespace(source=src, rssi=v))
    t[0] = 100.0
    assert home.loc._reading({"AA", "BB"}, 100.5, {}) == {"k": -70.0, "m": -90.0}, "the one of 10 s ago is over"
    one = {"k": -50.0, "m": -50.0, "node": -66.0}
    assert home.loc._reading({"AA", "BB"}, 100.5, one) == {"k": -70.0, "m": -90.0, "node": -66.0}, "a node gives no packets"
    assert home.loc._reading({"CC"}, 100.5, one) == one, "no packets at all: the poll's own reading"
    assert home.loc._reading({"AA"}, 200.0, one) == one
    off = []
    a._unsub = lambda: off.append(1)
    home.loc._listen({"BB"}, 100.0 + sl.EARS_S + 1)
    assert off == [1] and set(home.loc._ears) == {"BB"}
    for k in range(6):                                   # phones that change their address
        t[0] += 60
        home.loc._listen({f"{k}:{n}" for n in range(sl.EARS_MAX // 4)}, t[0])
        assert len(home.loc._ears) <= sl.EARS_MAX and f"{k}:0" in home.loc._ears, "the longest unseen makes room"
    home.loc.stop()
    assert not home.loc._ears and not home.loc._paths


def test_where_the_map_speaks_its_room_goes_to_the_votes_and_its_place_is_shown():
    c = make_coord({})
    q = {"o1": -55.0, "o2": -60.0, "h1": -75.0}                                  # heard as in the Office
    args = (c, KEY, "AA", {"AA": q}, {"k1": "Kitchen", "o1": "Office", "o2": "Office", "h1": "Hall"}, 1, 1)

    def room(now):
        c.signal.now = now
        for k in range(3):
            got = type(c)._smooth_room(*args, {}, {"Kitchen", "Hall", "Office"}, 10.0 * k)
        return got
    assert room({}) == "Office"
    says = {"x_m": 2.0, "y_m": 2.0, "floor_id": "main", "nearest_room": "Kitchen", "confidence": 0.9}
    assert room({KEY: says}) == "Kitchen" and c._placed(KEY, says) == {"placed_by": "map"}
    assert room({KEY: {**says, "nearest_room": "Gone"}}) == "Office", "a room that is no room here"


def test_outside_the_map_is_silent_and_its_place_not_shown(monkeypatch):
    c = make_coord({})
    q = {"o1": -55.0, "o2": -60.0, "h1": -75.0}
    says = {"x_m": 2.0, "y_m": 2.0, "floor_id": "main", "nearest_room": "Kitchen", "confidence": 0.9}
    monkeypatch.setattr("custom_components.padspan_ha.presence_coordinator.outside_by_coverage", lambda *a: True)
    c._coverage_floor = -80.0
    for k in range(3):
        c.signal.now = {KEY: says}
        got = type(c)._smooth_room(c, KEY, "AA", {"AA": q}, {"k1": "Kitchen", "o1": "Office", "o2": "Office", "h1": "Hall"}, 1, 1,
                                   {}, {"Kitchen", "Hall", "Office"}, 10.0 * k)
    assert got != "Kitchen" and c._map_says(KEY) is None


def test_with_the_databases_suspended_the_map_is_silent_too():
    from tests.test_poll_level import ble_object, make_coordinator, run_poll, snapshot
    c = make_coordinator({sl.SETTING: True})
    asked = []

    async def poll(devices):
        asked.append(devices)
    c.signal.async_poll = poll
    snap = snapshot([ble_object("tag", "AA:BB:CC:DD:EE:FF")])
    run_poll(c, snap)
    assert len(asked) == 1
    c.signal._paths["tag"] = (None, 0.0)
    c.suspend_databases(5)
    assert not c.signal._paths, "a fresh start is one for its paths too"
    c.signal.now = {"tag": {"nearest_room": "Kitchen"}}
    run_poll(c, snap)
    assert len(asked) == 1 and not c.signal.now


def test_whose_steps_it_takes():
    """The house's own devices, heard now; never a stranger, never one pinned to its place."""
    c = make_coord({})
    c._known_objs = {"a": {"user_label": "Keys"}, "p": {"user_label": "TV"}}
    objs = [{"key": "a", "kind": "ibeacon", "all_addresses": ["aa:1", "aa:2"]}, {"key": "p", "kind": "ble", "address": "PP"},
            {"key": "s", "kind": "ble", "address": "SS"}, {"key": "e", "kind": "entity"}]
    ads = {"AA:1": {"k1": -60.0}, "AA:2": {"k1": -70.0, "h1": -80.0}, "PP": {"k1": -50.0}, "SS": {"k1": -50.0}}
    assert c._signal_devices(objs, ads, {"p": {}}, {}) == {"a": ({"AA:1", "AA:2"}, {"k1": -60.0, "h1": -80.0})}


def test_a_phone_known_by_its_key_is_followed_and_receivers_are_taken_as_heard():
    """Its address changes every 15 minutes: its readings are filed under its own name, its packets come from the address.
    Until the second review (2026-12-16) no phone reached the map at all."""
    c = make_coord({"scanner_offsets": {"k1": 8.0}})
    phone = {"key": "irk:ab", "kind": "private_ble", "address": "5A:1", "user_label": "Phone"}
    tag = {"key": "ble:FM", "kind": "private_ble", "address": "F1:0", "current_address": "F2:2", "user_label": "Bag"}
    ads = {"IRK:AB": {"k1": -52.0, "h1": -70.0}, "F1:0": {"h1": -66.0}}
    assert c._signal_devices([phone, tag], ads, {}, {"5A:1": "IRK:AB", "F2:2": "F1:0"}) == \
        {"irk:ab": ({"5A:1"}, {"k1": -60.0, "h1": -70.0}), "ble:FM": ({"F2:2"}, {"h1": -66.0})}
