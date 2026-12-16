# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The signal map at work (signal_locator.py): made from what a house has kept, speaking only where it knows, every packet
used, and nothing at all while the setting is off."""

from __future__ import annotations

import random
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


@pytest.fixture
async def home(tmp_path):
    rng = random.Random(7)
    heard = _field(rng)
    h = SimpleNamespace(data={}, tasks=[])
    h.config = SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p)))

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    h.async_create_task = h.tasks.append
    model = SimpleNamespace(
        room_geometry_m=lambda: {n: {"type": "poly", "floor_id": IDS[f], "points_m": [list(q) for q in p]} for n, f, p in ROOMS},
        scanner_positions_m=lambda: {r: {"x_m": x, "y_m": y, "floor_id": IDS[f], "z_m": z} for r, (x, y, f, z) in RX.items()},
        floor_base_elevations_m=lambda: dict(zip(IDS, FLOOR_Z, strict=True)), floor_stack_index=lambda: {"main": 0, "upper": 1})
    cal = SimpleNamespace(data={"points": []}, _rf_changes=0, excluded_sources=lambda: set(h.excluded))
    h.excluded = set()
    st = BS.BeaconStore(h)
    st.store = MockStore()
    vs = SimpleNamespace(data={"link": {"floor_id": "main", "dock": {"x_m": 0.2, "y_m": 0.2}}})
    settings = SimpleNamespace(data={sl.SETTING: True})
    h.data = {DOMAIN: {DATA_SETTINGS: settings, DATA_MODEL: model, DATA_CALIBRATION: cal, BS.DATA_STORE: st, vi.DATA_VACUUM: vs}}
    RSIG.save_sync(st.dir, _clean_file(heard, rng))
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
    w = {"know": 3.0, "floor_p": 0.9, "room_p": 0.7}
    assert sl.speaks(w) and not sl.speaks(None)
    for k, v in (("know", 1.0), ("floor_p", 0.6), ("room_p", 0.4)):
        assert not sl.speaks({**w, k: v}), k


async def test_the_map_is_made_again_only_when_something_changed(home, monkeypatch):
    made = []
    real = home.loc._build
    monkeypatch.setattr(home.loc, "_build", lambda *a: made.append(1) or real(*a))
    t = [0.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: t[0])

    async def look():
        t[0] += sl.LOOK_S + 1
        home.loc.look()
        await _settle(home)
        return len(made)
    assert await look() == 1 and await look() == 1
    home.loc.look()
    assert not home.hass.tasks, "not before LOOK_S is over"
    home.cal._rf_changes += 1
    assert await look() == 2
    RSIG.save_sync(home.store.dir, _clean_file(home.heard, home.rng, "bo_2"))
    assert await look() == 3 and len(home.loc._files) == 2
    home.hass.excluded = {"a"}
    assert await look() == 4 and "a" not in home.loc.map.mu, "a receiver switched off is out of the map"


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
    assert home.loc._reading({"AA", "BB"}, 100.0) == {"k": -70.0, "m": -90.0}, "the one of 10 s ago is over"
    assert home.loc._reading({"CC"}, 100.0) == {}
    off = []
    a._unsub = lambda: off.append(1)
    home.loc._listen({"BB"}, 100.0 + sl.KEEP_S + 1)
    assert off == [1] and set(home.loc._ears) == {"BB"}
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


def test_whose_steps_it_takes():
    """The house's own devices, heard now; never a stranger, never one pinned to its place."""
    c = make_coord({})
    c._known_objs = {"a": {"user_label": "Keys"}, "p": {"user_label": "TV"}}
    objs = [{"key": "a", "kind": "ibeacon", "all_addresses": ["aa:1", "aa:2"]}, {"key": "p", "kind": "ble", "address": "PP"},
            {"key": "s", "kind": "ble", "address": "SS"}, {"key": "e", "kind": "entity"}]
    ads = {"AA:1": {"k1": -60.0}, "AA:2": {"k1": -70.0, "h1": -80.0}, "PP": {"k1": -50.0}, "SS": {"k1": -50.0}}
    assert c._signal_devices(objs, ads, {"p": {}}) == {"a": ({"AA:1", "AA:2"}, {"k1": -60.0, "h1": -80.0})}
