# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A store is loaded once, by whoever asks first (2026-12-26): calibration first.

A Calibration call in the first seconds of a start (ws_calibration._get_cal_store) made and loaded a CalibrationStore
of its own while the start's deferred load (__init__._ensure_stores, _init_calibration) was loading another; the
start's was then put over the first. A point the owner saved into the first was in the file, but the second had been
read without it, and its next save wrote the file without that point: a calibration point lost without a press.

Held here: the two loads interleaved, a point saved between, the later save: the point is kept; every asker gets the
one instance; and the start still loads fast and trains in the background, with "Walk a room" on by default once."""
from __future__ import annotations

import asyncio
import copy
from unittest.mock import AsyncMock, MagicMock

import pytest

import custom_components.padspan_ha as pkg
from custom_components.padspan_ha import calibration_store as CS
from custom_components.padspan_ha import const as C
from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN


class _Disk:
    """The calibration file: what a save wrote is what a load reads. A load reads the file at once and may be held
    before it returns (the start's slow first seconds)."""

    def __init__(self, points):
        self.doc = {"points": copy.deepcopy(points), "model": {}}
        self.loads = 0
        self.hold: asyncio.Event | None = None
        self.fail: set[int] = set()                     # the loads (1, 2, ...) that raise: a file that cannot be read
        self.gates: dict[int, asyncio.Event] = {}       # the loads held until their event is set

    def store(self):
        disk = self

        class _Store:
            def __init__(self, hass, version, key):
                pass

            async def async_load(self):
                disk.loads += 1
                n, read = disk.loads, copy.deepcopy(disk.doc)
                if disk.hold is not None and n == 1:
                    await disk.hold.wait()
                if n in disk.gates:
                    await disk.gates[n].wait()
                if n in disk.fail:
                    raise OSError("could not read .storage/padspan_ha.calibration")
                return read

            async def async_save(self, data):
                disk.doc = copy.deepcopy(data)
        return _Store


def _hass():
    hass = MagicMock()
    settings = MagicMock()
    settings.data = {}
    settings.async_room_walk_default_once = AsyncMock()
    settings.async_auto_points_once = AsyncMock()
    hass.data = {DOMAIN: {k: MagicMock() for k in (
        C.DATA_MAPS, C.DATA_MODEL, C.DATA_OBJECTS, C.DATA_DEVICE_REGISTRY, C.DATA_ALERTS, C.DATA_MOVEMENT,
        C.DATA_LOST_AND_FOUND, C.DATA_FORENSICS, C.DATA_CAPTURE, C.DATA_ADAPTIVE, C.DATA_TRACEBACK,
        C.DATA_TAG_INTEGRATION, C.DATA_WLED_LOOKS, "vacuum_import")}}
    hass.data[DOMAIN][C.DATA_SETTINGS] = settings
    return hass, settings


def _point(i):
    return {"map_id": "m1", "x_frac": 0.1 * i, "y_frac": 0.5, "x_m": 1.0 * i, "y_m": 2.0, "floor_id": "f1",
            "room": "Kitchen", "label": f"spot {i}", "duration_s": 10,
            "scanner_readings": [{"source": "s1", "mean_rssi": -60.0, "rssi_samples": [-60.0] * 3}]}


@pytest.fixture
def disk(monkeypatch):
    d = _Disk([{**_point(0), "id": "cp_kept"}])
    monkeypatch.setattr(CS, "Store", d.store())
    monkeypatch.setattr(CS, "wrap_store", lambda raw, hass, name="": raw)
    monkeypatch.setattr(CS.CalibrationStore, "rf_train_if_used", lambda self: None)
    return d


# Who asks first while the other's load is still under way: the start (a Calibration press comes during its load),
# or a Calibration call (the start's load comes during its own).
@pytest.mark.parametrize("first", ["the start", "a Calibration call"], ids=["start-first", "call-first"])
def test_a_point_saved_while_the_start_loads_calibration_is_never_lost(disk, first):
    from custom_components.padspan_ha.ws_calibration import _get_cal_store

    async def go():
        hass, _settings = _hass()
        disk.hold = asyncio.Event()
        if first == "the start":
            start = asyncio.ensure_future(pkg._ensure_stores(hass, critical_only=False))
            await asyncio.sleep(0)
            ask = asyncio.ensure_future(_get_cal_store(hass))
        else:
            ask = asyncio.ensure_future(_get_cal_store(hass))
            await asyncio.sleep(0)
            start = asyncio.ensure_future(pkg._ensure_stores(hass, critical_only=False))
        for _ in range(5):
            await asyncio.sleep(0)
        if not ask.done():                         # it waits for the one load under way: let that one end
            disk.hold.set()
        cal = await ask
        await cal.async_add_point(_point(1))       # the owner's press, in the first seconds
        disk.hold.set()
        await start
        later = await _get_cal_store(hass)
        await later.async_add_point(_point(2))     # the next save, through what hass.data holds
        return hass, cal, later
    hass, cal, later = asyncio.run(go())
    labels = [p["label"] for p in disk.doc["points"]]
    assert labels == ["spot 0", "spot 1", "spot 2"], labels          # none dropped, none re-ordered
    assert later is cal and hass.data[DOMAIN][DATA_CALIBRATION] is cal, "one instance, whoever asked"
    assert disk.loads == 1, "one load of the file"


def test_many_askers_at_once_get_one_load_and_one_instance(disk):
    from custom_components.padspan_ha.ws_calibration import _get_cal_store

    async def go():
        hass, _settings = _hass()
        disk.hold = asyncio.Event()
        asks = [asyncio.ensure_future(_get_cal_store(hass)) for _ in range(4)]
        await asyncio.sleep(0)
        disk.hold.set()
        return await asyncio.gather(*asks)
    got = asyncio.run(go())
    assert len({id(s) for s in got}) == 1 and disk.loads == 1


def test_the_start_still_loads_fast_and_walk_a_room_is_set_once_with_the_points_read(disk, monkeypatch):
    """The start's load reads the points without training (async_setup_fast), then asks for "Walk a room" by default
    once and for the house's automatic points, with the points as read; the training is the start's own, once its
    loading is over (calibration_store.rf_train_if_used, from __init__._start_loading_over)."""
    trained = []
    monkeypatch.setattr(CS.CalibrationStore, "rf_train_if_used", lambda self: trained.append(len(self.data["points"])))
    hass, settings = _hass()
    asyncio.run(pkg._ensure_stores(hass, critical_only=False))
    cal = hass.data[DOMAIN][DATA_CALIBRATION]
    assert [p["id"] for p in cal.data["points"]] == ["cp_kept"]
    assert settings.async_room_walk_default_once.await_count == 1
    assert settings.async_auto_points_once.await_count == 1
    assert [p["id"] for p in settings.async_room_walk_default_once.await_args.args[0]] == ["cp_kept"]
    assert trained == [], "not while the start is still loading"
    pkg._start_loading_over(hass)
    assert trained == [1], "trained once, by the start, once its loading is over"
    # A later start of the same run (a reload) finds it loaded: nothing loaded, asked or trained again by the load.
    asyncio.run(pkg._ensure_stores(hass, critical_only=False))
    assert disk.loads == 1 and settings.async_room_walk_default_once.await_count == 1 and trained == [1]


# Every order the start's load and a Calibration call can come in: the start's load first (a call meanwhile), a call
# first, the start's load failing and a call after the start; and, after it failed, a call that straddles the start's
# end (another store still loading as it starts; its own load ends after the start) or that ends before it.
_ORDERS = ["start-loads-a-call-meanwhile", "a-call-first", "start-fails-then-a-call", "start-fails-a-call-ends-after-it",
           "start-fails-a-call-ends-before-it", "set-up-again"]
# Whether the start's once-steps ("Walk a room" on by default, the automatic points) run this run: only from the start's
# own load, as in 0.38.378; after the start's load failed they wait for the next start, whoever loads it later.
_STAMPS = {"start-loads-a-call-meanwhile": 1, "a-call-first": 1, "start-fails-then-a-call": 0,
           "start-fails-a-call-ends-after-it": 0, "start-fails-a-call-ends-before-it": 0, "set-up-again": 1}


@pytest.mark.parametrize("order", _ORDERS, ids=_ORDERS)
def test_calibration_is_trained_exactly_once_after_its_one_load_in_every_order(disk, monkeypatch, order):
    """Whoever ends up loading it, the forest is asked to train once after that load (rf_train_if_used, which trains
    only if the setting uses it): by the start, once its loading is over, for a load that ended while it was loading;
    by the loader itself for one that ended after. A call that straddled the end of a start whose own load failed
    trained nothing: positioning kept k-NN all run. And the start's once-steps run from the start's load only."""
    from custom_components.padspan_ha import traceback_store
    from custom_components.padspan_ha.ws_calibration import _get_cal_store
    trained = []
    monkeypatch.setattr(CS.CalibrationStore, "rf_train_if_used", lambda self: trained.append(self))
    slow = asyncio.Event()
    settings_seen = []

    class _SlowTraceback:                                 # another deferred store, still loading as the call comes
        frames: list = []

        def __init__(self, hass):
            pass

        async def async_load(self):
            await slow.wait()
    monkeypatch.setattr(traceback_store, "TracebackStore", _SlowTraceback)

    async def ticks(n=8):
        for _ in range(n):
            await asyncio.sleep(0)

    async def go():
        hass, settings = _hass()
        settings_seen.append(settings)
        del hass.data[DOMAIN][C.DATA_TRACEBACK]
        if order == "set-up-again":
            # The start, then the entry unloaded and set up again (async_setup_entry loads the critical stores only),
            # and a call: nothing loads or asks again.
            slow.set()
            await pkg._ensure_deferred_stores(hass)
            await pkg._ensure_stores(hass, critical_only=True)
            await _get_cal_store(hass)
        elif order == "start-loads-a-call-meanwhile":
            disk.gates[1] = asyncio.Event()
            start = asyncio.ensure_future(pkg._ensure_deferred_stores(hass))
            await ticks()
            ask = asyncio.ensure_future(_get_cal_store(hass))
            await ticks()
            disk.gates[1].set(); slow.set()
            await start; await ask
        elif order == "a-call-first":
            disk.gates[1] = asyncio.Event()
            ask = asyncio.ensure_future(_get_cal_store(hass))
            await ticks()
            start = asyncio.ensure_future(pkg._ensure_deferred_stores(hass))
            await ticks()
            disk.gates[1].set()
            await ticks()
            slow.set()
            await start; await ask
        elif order == "start-fails-then-a-call":
            disk.fail.add(1)
            slow.set()
            await pkg._ensure_deferred_stores(hass)
            await _get_cal_store(hass)
        else:
            disk.fail.add(1)
            disk.gates[2] = asyncio.Event()
            start = asyncio.ensure_future(pkg._ensure_deferred_stores(hass))
            await ticks()
            ask = asyncio.ensure_future(_get_cal_store(hass))
            await ticks()
            if order == "start-fails-a-call-ends-after-it":
                slow.set(); await start
                disk.gates[2].set(); await ask
            else:
                disk.gates[2].set(); await ask
                await ticks()
                slow.set(); await start
        await _get_cal_store(hass)                        # a later call trains nothing more
        return hass
    hass = asyncio.run(go())
    cal = hass.data[DOMAIN][DATA_CALIBRATION]
    assert trained == [cal], (order, len(trained))
    assert disk.loads - len(disk.fail) == 1, "one load that read the file"
    settings = settings_seen[0]
    assert settings.async_room_walk_default_once.await_count == _STAMPS[order], order
    assert settings.async_auto_points_once.await_count == _STAMPS[order], order


def test_the_start_s_mark_and_its_training_ask_are_one_block_nothing_awaited_between():
    """Exactly one of the start and the loader asks for the training (above) only while nothing can be awaited between
    the start's "loading is over" mark and its ask, nor between the loader reading that mark and its store being in
    hass.data. Held by the code's shape, so an await put there later is red here: the mark is written in one place, a
    plain function (an await cannot be written in it) that asks right after; and in the loader, the check is the last
    thing before its store is returned to async_load_once, which puts it in hass.data with no await between."""
    import ast
    import inspect
    from pathlib import Path
    from custom_components.padspan_ha import safe_store

    pkg_dir = Path(pkg.__file__).parent
    writers = []
    for path in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign) and any(
                        isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Name) and t.slice.id == "STORE_LOADING_OVER"
                        for t in node.targets):
                    writers.append((path.name, fn.name, type(fn).__name__))
    assert writers == [("__init__.py", "_start_loading_over", "FunctionDef")], writers
    assert not inspect.iscoroutinefunction(pkg._start_loading_over)
    body = inspect.getsource(pkg._start_loading_over)
    assert body.index("STORE_LOADING_OVER] = True") < body.index("rf_train_if_used()")

    # The loader: after its check of the mark, nothing awaited before make() returns.
    make = next(n for n in ast.walk(ast.parse(inspect.getsource(CS.async_get_store).lstrip()))
                if isinstance(n, ast.AsyncFunctionDef) and n.name == "make")
    at = next(i for i, s in enumerate(make.body) if isinstance(s, ast.If) and "STORE_LOADING_OVER" in ast.dump(s.test))
    assert not any(isinstance(n, ast.Await) for s in make.body[at:] for n in ast.walk(s)), "an await after the check"
    # And async_load_once puts what make returned in hass.data at once.
    once = inspect.getsource(safe_store.async_load_once)
    assert "store = await make()\n            held()[key] = store" in once

    # The start uses that one block (and no other ask of its own).
    deferred = inspect.getsource(pkg._ensure_deferred_stores)
    assert "_start_loading_over(hass)" in deferred
    assert "rf_train_if_used" not in inspect.getsource(pkg._ensure_stores)


# ── the robovacs: robot 1's store has two askers too (the start's _init_vacuum, robot_fleet.first), and an added
# robot's (the start's async_start_all, a call naming it) ──────────────────────────────────────────────────────────

def test_a_robovac_store_asked_twice_while_it_loads_is_one_store_read_by_one_timer(monkeypatch):
    from custom_components.padspan_ha import robot_fleet as RF
    from custom_components.padspan_ha import vacuum_import as vi
    made, started = [], []
    gate = asyncio.Event()

    class _Vac:
        def __init__(self, hass, rid="1"):
            self.robot_id, self.data = rid, {"fleet": [{"id": "r2"}]}
            made.append(rid)

        async def async_load(self):
            await gate.wait()

        def start(self):
            started.append(self.robot_id)
    monkeypatch.setattr(vi, "VacuumStore", _Vac)

    async def go():
        hass = MagicMock()
        hass.data = {DOMAIN: {}}
        ones = [asyncio.ensure_future(RF.first(hass)) for _ in range(2)]
        twos = [asyncio.ensure_future(RF._load(hass, "r2")) for _ in range(2)]
        await asyncio.sleep(0)
        gate.set()
        return hass, await asyncio.gather(*ones), await asyncio.gather(*twos)
    hass, ones, twos = asyncio.run(go())
    assert ones[0] is ones[1] is hass.data[DOMAIN][vi.DATA_VACUUM]
    assert twos[0] is twos[1] is hass.data[DOMAIN][RF.DATA_FLEET]["r2"]
    assert sorted(made) == ["1", "r2"] and started == ["r2"], (made, started)


# ── every store loaded on first use: one loader (safe_store.async_load_once) ─────────────────────────────────────────
# (module, getter, store class). Guests and tell put their store in hass.data before it was loaded, and two first
# askers at once each read the file into it: the second read put back over a change made between them what the file
# held. The others each kept a lock of their own for the same rule.
_FIRST_USE = [("guest_tags", "async_get_store", "GuestStore"), ("tell", "async_get_store", "TellStore"),
              ("house3d_store", "async_get_store", "House3dStore"),
              ("location_truth_store", "async_get_store", "LocationTruthStore"),
              ("plan_ai", "async_get_store", "PlanAiStore"), ("robot_beacon_store", "store_for", "BeaconStore"),
              ("robot_tighten", "store_for", "TightenStore"), ("scan_history", "async_get_store", "ScanHistoryStore"),
              ("subzones", "async_get_store", "SubzoneStore"), ("wled_exact", "async_get_store", "WledLooksStore")]


@pytest.mark.parametrize("mod,getter,cls", _FIRST_USE, ids=[m for m, _g, _c in _FIRST_USE])
def test_two_first_askers_of_a_store_get_one_load_and_a_change_between_them_is_kept(monkeypatch, mod, getter, cls):
    import importlib
    m = importlib.import_module(f"custom_components.padspan_ha.{mod}")
    store_cls = getattr(m, cls)
    loads = []
    gates = {1: asyncio.Event(), 2: asyncio.Event()}

    async def load(self, *_a, **_k):
        # What each store's load does to the instance: the file's content read into it. A store that keeps its own
        # "loaded" guard (guests, tell) checks it first and sets it last, as its real load does.
        if getattr(self, "loaded", False):
            return None
        loads.append(self)
        n = len(loads)
        if n in gates:
            await gates[n].wait()
        self.t_file = ["as saved"]
        if hasattr(self, "loaded"):
            self.loaded = True
        return None
    monkeypatch.setattr(store_cls, "async_load", load)

    async def go():
        from types import SimpleNamespace
        hass = SimpleNamespace(data={}, config=MagicMock())   # not a Mock: a store's Store(hass, ...) takes it as is
        first = asyncio.ensure_future(getattr(m, getter)(hass))
        for _ in range(3):
            await asyncio.sleep(0)
        second = asyncio.ensure_future(getattr(m, getter)(hass))
        for _ in range(3):
            await asyncio.sleep(0)
        gates[1].set()
        a = await first
        a.t_file.append("changed")             # a change through the first asker's store, before the second has it
        gates[2].set()
        b = await second
        return a, b
    a, b = asyncio.run(go())
    assert a is b, "one instance for every asker"
    assert len(loads) == 1, "one load of the file"
    assert a.t_file == ["as saved", "changed"], a.t_file


def test_no_store_keeps_a_load_lock_of_its_own():
    """The rule lives in one place (safe_store.async_load_once): a getter that loads on first use goes through it, not
    through a lock of its own beside it."""
    from pathlib import Path
    own = [p.name for p in sorted(Path(pkg.__file__).parent.glob("*.py"))
           if p.name != "safe_store.py" and "_LOAD_LOCK" in p.read_text(encoding="utf-8")]
    assert own == [], own


def test_the_start_s_once_steps_decide_before_anything_can_use_calibration(disk):
    """When the start makes the load, "Walk a room" and the automatic points are decided before the store is in
    hass.data, as in 0.38.378: nothing (the presence poll taking an automatic point) can use calibration before the
    house's choice is made, so a house that never took them never gets one in between."""
    hass, settings = _hass()
    visible = []

    async def step(points):
        visible.append(DATA_CALIBRATION in hass.data[DOMAIN])
        await asyncio.sleep(0)                      # a settings save: the loop runs on meanwhile
    settings.async_room_walk_default_once = AsyncMock(side_effect=step)
    settings.async_auto_points_once = AsyncMock(side_effect=step)
    asyncio.run(pkg._ensure_stores(hass, critical_only=False))
    assert visible == [False, False], visible
    assert DATA_CALIBRATION in hass.data[DOMAIN]
