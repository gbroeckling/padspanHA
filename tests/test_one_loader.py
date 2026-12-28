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
# end (another store still loading as it starts; its own load ends after the start) or that ends before it; the
# entry unloaded and set up again; and a failed start load with no call until the next start.
_ORDERS = ["start-loads-a-call-meanwhile", "a-call-first", "start-fails-then-a-call", "start-fails-a-call-ends-after-it",
           "start-fails-a-call-ends-before-it", "set-up-again"]
_ALL_ORDERS = _ORDERS + ["start-fails-no-call"]


def _slow_traceback(monkeypatch):
    """Another deferred store, still loading as the call comes, until the event is set."""
    from custom_components.padspan_ha import traceback_store
    slow = asyncio.Event()

    class _SlowTraceback:
        frames: list = []

        def __init__(self, hass):
            pass

        async def async_load(self):
            await slow.wait()
    monkeypatch.setattr(traceback_store, "TracebackStore", _SlowTraceback)
    return slow


async def _drive(order, hass, disk, slow):
    """One order of the start's deferred load and Calibration calls, to its end."""
    from custom_components.padspan_ha.ws_calibration import _get_cal_store

    async def ticks(n=8):
        for _ in range(n):
            await asyncio.sleep(0)
    if order == "set-up-again":
        # The start, then the entry unloaded and set up again (async_setup_entry loads the critical stores only), and
        # a call: nothing loads or asks again.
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
    elif order in ("start-fails-then-a-call", "start-fails-no-call"):
        disk.fail.add(1)
        slow.set()
        await pkg._ensure_deferred_stores(hass)
        if order == "start-fails-no-call":
            return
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
    await _get_cal_store(hass)                            # a later call loads, asks and trains nothing more


@pytest.mark.parametrize("order", _ORDERS, ids=_ORDERS)
def test_calibration_is_trained_exactly_once_after_its_one_load_in_every_order(disk, monkeypatch, order):
    """Whoever ends up loading it, the forest is asked to train once after that load (rf_train_if_used, which trains
    only if the setting uses it): by the start, once its loading is over, for a load that ended while it was loading;
    by the loader itself for one that ended after. A call that straddled the end of a start whose own load failed
    trained nothing: positioning kept k-NN all run. And the once-steps run in whichever load made the store, once,
    before it is in hass.data."""
    trained = []
    monkeypatch.setattr(CS.CalibrationStore, "rf_train_if_used", lambda self: trained.append(self))
    slow = _slow_traceback(monkeypatch)
    seen = []

    async def go():
        hass, settings = _hass()
        del hass.data[DOMAIN][C.DATA_TRACEBACK]

        async def step(points):
            seen.append(DATA_CALIBRATION in hass.data[DOMAIN])
        settings.async_room_walk_default_once = AsyncMock(side_effect=step)
        settings.async_auto_points_once = AsyncMock(side_effect=step)
        await _drive(order, hass, disk, slow)
        return hass
    hass = asyncio.run(go())
    cal = hass.data[DOMAIN][DATA_CALIBRATION]
    assert trained == [cal], (order, len(trained))
    assert disk.loads - len(disk.fail) == 1, "one load that read the file"
    assert seen == [False, False], (order, seen)          # each once-step once, never with calibration visible


class _Watched(dict):
    """hass.data[DOMAIN], noting the house's automatic-points choice (and whether the presence poll may take one) at
    the moment calibration is put in it: the first moment anything can use it."""

    def __init__(self, base, at):
        super().__init__(base)
        self.at = at

    def __setitem__(self, key, value):
        if key == DATA_CALIBRATION and DATA_CALIBRATION not in self:
            self.at(self)
        super().__setitem__(key, value)


# The houses: settings from before 0.38.353 (switch on, nobody's choice yet) with no automatic points, or with some;
# a house whose owner turned them off; one whose owner turned them on.
_HOUSES = {"before-353-none": ({"beacon_auto_calibrate": True, "beacon_auto_by": ""}, False, "start"),
           "before-353-has-some": ({"beacon_auto_calibrate": True, "beacon_auto_by": ""}, True, "kept"),
           "chose-off": ({"beacon_auto_calibrate": False, "beacon_auto_by": "chosen"}, False, "chosen"),
           "chose-on": ({"beacon_auto_calibrate": True, "beacon_auto_by": "chosen"}, False, "chosen")}


@pytest.mark.parametrize("house", list(_HOUSES), ids=list(_HOUSES))
@pytest.mark.parametrize("order", _ALL_ORDERS, ids=_ALL_ORDERS)
def test_no_automatic_point_before_the_house_s_choice_in_any_order(disk, monkeypatch, order, house):
    """The house's automatic-points choice (settings_store.auto_points_stamp) is made once, by whichever load makes
    calibration, before calibration is in hass.data; and the one place that decides whether the presence poll may take
    an automatic point (presence_coordinator._auto_points_on) says no while the choice is not made. So in no order of
    events (a failed start load with no call until the next start too) can a point be taken that the house had not
    chosen, and a house that chose none never takes one. The points on disk are never touched."""
    import copy as _copy
    import json
    from types import SimpleNamespace
    from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS, SettingsStore
    settings_in, has_auto, by = _HOUSES[house]
    if has_auto:
        disk.doc["points"].append({**_point(3), "id": "cp_auto", "label": f"{CS.AUTO_LABEL} B1"})
    on_disk = json.dumps(disk.doc)
    monkeypatch.setattr(CS.CalibrationStore, "rf_train_if_used", lambda self: None)
    slow = _slow_traceback(monkeypatch)
    st = SettingsStore.__new__(SettingsStore)          # the real once-steps, with their own marks
    st.data = {**_copy.deepcopy(DEFAULT_SETTINGS), **settings_in}
    st.store = SimpleNamespace(async_save=AsyncMock())
    decided = []
    real_once = st.async_auto_points_once

    async def once(points):
        if not st.data.get("beacon_auto_by"):
            decided.append(len(points))
        await real_once(points)
    st.async_auto_points_once = once
    at_visible = []

    async def go():
        hass, _settings = _hass()
        del hass.data[DOMAIN][C.DATA_TRACEBACK]
        hass.data[DOMAIN][C.DATA_SETTINGS] = st
        may_take = lambda: PresenceCoordinator._auto_points_on(SimpleNamespace(hass=hass))  # noqa: E731
        hass.data[DOMAIN] = _Watched(hass.data[DOMAIN], lambda dom: at_visible.append((st.data["beacon_auto_by"], may_take())))
        await _drive(order, hass, disk, slow)
        return may_take()
    may_take_after = asyncio.run(go())
    loaded = order != "start-fails-no-call"
    assert len(at_visible) == (1 if loaded else 0), at_visible
    assert decided == ([] if settings_in["beacon_auto_by"] or not loaded else [len(disk.doc["points"])]), decided
    if loaded:
        assert at_visible[0][0] == by, at_visible          # made before anything could use calibration
    # On only where the owner chose it, or where the house has such points (kept as it was); never undecided.
    want_on = house == "chose-on" or (loaded and by == "kept")
    assert all(take is want_on for _by, take in at_visible) and may_take_after is want_on, (at_visible, may_take_after)
    assert json.dumps(disk.doc) == on_disk, "the points on disk untouched"


def _mark_writers(sources: dict) -> list:
    """Every way the integration's files (`sources`: {file name: text}) could write the "loading is over" mark other
    than the one writer: ws_common.mark_store_loading_over sets it, and only __init__._start_loading_over calls that.
    The key and the setter are followed under any name an import gives them (`... import STORE_LOADING_OVER as _x`,
    `import ...ws_common as wc` then `wc.STORE_LOADING_OVER`), and assigning either to another name is itself a
    finding. A mention of the key is allowed only as a read (x.get(key)), its definition, or the one assignment in the
    setter; a mention of the setter only as its definition and the start's one call. The key's value, or either name,
    written as text (a getattr, a literal key) is a finding too."""
    import ast
    from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER as KEY
    out = []
    for name, src in sources.items():
        tree = ast.parse(src)
        parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}

        def fn_of(node):
            while node in parent and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                node = parent[node]
            return node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else ""
        keys, setters = {"STORE_LOADING_OVER"}, {"mark_store_loading_over"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name == "STORE_LOADING_OVER":
                        keys.add(a.asname or a.name)
                    elif a.name == "mark_store_loading_over":
                        setters.add(a.asname or a.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in (KEY, "STORE_LOADING_OVER", "mark_store_loading_over"):
                if not (name == "ws_common.py" and isinstance(parent.get(node), ast.Assign) and node.value == KEY):
                    out.append(f"{name}:{node.lineno} the key or a name as text")
                continue
            ref = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
            if ref is None:
                continue
            up, where = parent.get(node), fn_of(node)
            if ref in keys:
                if isinstance(up, ast.Call) and isinstance(up.func, ast.Attribute) and up.func.attr == "get" and up.args[:1] == [node]:
                    continue                                                    # a read
                if name == "ws_common.py" and isinstance(up, ast.Assign) and up.targets == [node]:
                    continue                                                    # its definition
                if name == "ws_common.py" and isinstance(up, ast.Subscript) and isinstance(parent.get(up), ast.Assign) \
                        and where == "mark_store_loading_over":
                    continue                                                    # the one writer
                out.append(f"{name}:{node.lineno} the key in {where or 'the module'}")
            elif ref in setters:
                if name == "__init__.py" and isinstance(up, ast.Call) and up.func is node and where == "_start_loading_over":
                    continue                                                    # the start's one call
                out.append(f"{name}:{node.lineno} the setter in {where or 'the module'}")
    return out


_AT_THE_START = "    _start_loading_over(hass)\n    dom = hass.data[DOMAIN]\n"
_CAL_GETTER = "async def _get_cal_store(hass: HomeAssistant) -> CalibrationStore:\n"


@pytest.mark.parametrize("file,anchor,added", [
    ("__init__.py", _AT_THE_START, "    await asyncio.sleep(0)\n    from .ws_common import STORE_LOADING_OVER as _SLO\n"
                                   "    hass.data[DOMAIN].setdefault(_SLO, True)\n"),
    ("__init__.py", _AT_THE_START, "    await asyncio.sleep(0)\n    from .ws_common import STORE_LOADING_OVER\n"
                                   "    hass.data[DOMAIN].setdefault(STORE_LOADING_OVER, True)\n"),
    ("ws_calibration.py", _CAL_GETTER, "    from .ws_common import mark_store_loading_over as _done\n    _done(hass)\n"),
    ("ws_calibration.py", _CAL_GETTER, "    from . import ws_common as _wc\n    _wc.mark_store_loading_over(hass)\n"),
    ("ws_calibration.py", _CAL_GETTER, "    from . import ws_common as _wc\n    hass.data[DOMAIN][_wc.STORE_LOADING_OVER] = True\n"),
    ("ws_calibration.py", _CAL_GETTER, "    from . import ws_common as _wc\n    getattr(_wc, 'mark_store_loading_over')(hass)\n"),
    ("ws_calibration.py", _CAL_GETTER, "    from .ws_common import STORE_LOADING_OVER as _k\n    k2 = _k\n"
                                       "    hass.data[DOMAIN][k2] = True\n"),
    ("__init__.py", _AT_THE_START, "    later = mark_store_loading_over\n"),
], ids=["aliased-key-after-an-await", "bare-key-setdefault", "setter-under-another-name", "setter-through-the-module",
        "key-through-the-module", "setter-by-getattr", "key-passed-on-to-another-name", "setter-kept-for-later"])
def test_a_second_writer_of_the_mark_is_found_however_it_is_reached(file, anchor, added):
    """The re-check's mutations (an aliased key after an await, a bare-name setdefault, the setter imported under
    another name and called from a calibration call) and more ways to the mark: each is found."""
    from pathlib import Path
    src = (Path(pkg.__file__).parent / file).read_text(encoding="utf-8")
    assert _mark_writers({file: src}) == [] and src.count(anchor) == 1, (file, anchor)     # each file is judged alone
    src = src.replace(anchor, anchor + added) if anchor == _CAL_GETTER else src.replace(anchor, added + anchor)
    assert _mark_writers({file: src}), "found"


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
    # The mark has one writer, however it is reached (_mark_writers: aliases resolved from the imports, calls found in
    # the code, not by text).
    sources = {p.name: p.read_text(encoding="utf-8") for p in sorted(pkg_dir.glob("*.py"))}
    assert _mark_writers(sources) == []
    assert not inspect.iscoroutinefunction(pkg._start_loading_over)
    body = inspect.getsource(pkg._start_loading_over)
    assert body.index("mark_store_loading_over(hass)") < body.index("rf_train_if_used()")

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


@pytest.mark.parametrize("second_load", ["reads", "fails-too"], ids=["reads", "fails-too"])
def test_a_robovac_command_loads_calibration_before_it_refuses(disk, second_load):
    """After the start's own calibration load failed, a robovac command that needs calibration loads it through the one
    loader (ws_vacuum._load_calibration) instead of saying to restart Home Assistant, which one more load may make
    untrue; only when that load fails too does it refuse, with the restart words (store_refusal). The points are only
    read."""
    import inspect
    import json
    from custom_components.padspan_ha import ws_vacuum
    from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER, STORES_NOT_LOADED, store_refusal
    hass, _settings = _hass()
    hass.data[DOMAIN][STORES_NOT_LOADED] = {DATA_CALIBRATION}
    hass.data[DOMAIN][STORE_LOADING_OVER] = True
    on_disk = json.dumps(disk.doc)
    if second_load == "fails-too":
        disk.fail.add(1)
    asyncio.run(ws_vacuum._load_calibration(hass))
    if second_load == "reads":
        assert hass.data[DOMAIN][DATA_CALIBRATION].data["points"][0]["id"] == "cp_kept"
    else:
        assert DATA_CALIBRATION not in hass.data[DOMAIN]
        assert store_refusal(hass, DATA_CALIBRATION)[0] == "not_loaded"
    assert json.dumps(disk.doc) == on_disk
    # Each robovac command that refuses for calibration loads it first.
    src = inspect.getsource(ws_vacuum)
    for refusal in ("*store_refusal(hass, DATA_CALIBRATION))", "*store_refusal(hass, DATA_CALIBRATION, DATA_MODEL))",
                    "*store_refusal(hass, DATA_MODEL, DATA_CALIBRATION))"):
        at = src.index(refusal)
        before = src[src.rindex("\nasync def ", 0, at):at]
        assert "await _load_calibration(hass)" in before, refusal
