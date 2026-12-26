"""A slow cycle does not stall Home Assistant, and never runs twice at once (#91).

An install next to a street (three ESPresense receivers) had each presence
cycle take 13 s, every one of them on Home Assistant's event loop: a request
to /api/ took 13 s two thirds of the time. Here:

  * a per-object loop slower than _LOOP_ON_LOOP_MAX_S on the event loop runs
    on the compute worker from the next cycle on, so the loop keeps answering;
  * a refresh asked for while a cycle is still running is skipped;
  * the snapshot build hands the event loop back between its parts.

Each with its opt-in counter at its literal name.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from custom_components.padspan_ha import bluetooth_live as _bl
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import snapshot_builder as SB
from custom_components.padspan_ha import telemetry as T
from tests import golden_snapshot as gs
from tests import room_speed_sim as sim
from tests.test_poll_level import ble_object, make_coordinator, snapshot

SLOW_S = 0.7     # one object's smoothing, here: past _LOOP_ON_LOOP_MAX_S on its own
_REAL_MAX_S = PC._LOOP_ON_LOOP_MAX_S     # read at import, before any fixture


@pytest.fixture(autouse=True)
def _the_real_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """tests/conftest.py puts the limit out of reach for every test; these are
    the tests of the limit itself."""
    monkeypatch.setattr(PC, "_LOOP_ON_LOOP_MAX_S", _REAL_MAX_S)


@pytest.fixture
def bumped(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    out: list[str] = []
    monkeypatch.setattr(T, "bump", lambda _h, event, n=1: out.append(event) or True)
    return out


async def _ticker(gaps: list[float], stop: asyncio.Event) -> None:
    """How long the event loop goes without running anything else."""
    last = time.perf_counter()
    while not stop.is_set():
        await asyncio.sleep(0.005)
        now = time.perf_counter()
        gaps.append(now - last)
        last = now


def _polls(coord: PC.PresenceCoordinator, snap: dict[str, Any], n: int) -> list[float]:
    """n real cycles over snap, one after another, on one event loop with a
    ticker beside them: the longest stall the ticker saw in each cycle."""
    resolver = MagicMock()
    resolver.has_devices.return_value = False

    async def _snap(_hass):
        return snap

    async def _get_resolver(_hass):
        return resolver

    async def _run() -> list[float]:
        coord.hass.loop = asyncio.get_running_loop()
        worst: list[float] = []
        for _ in range(n):
            gaps: list[float] = []
            stop = asyncio.Event()
            tick = asyncio.create_task(_ticker(gaps, stop))
            await asyncio.sleep(0.02)
            gaps.clear()
            await coord._async_update_data()
            stop.set()
            await tick
            worst.append(max(gaps or [0.0]))
        return worst

    with patch("custom_components.padspan_ha.websocket._live_snapshot", _snap), \
         patch("custom_components.padspan_ha.private_ble_resolver.get_resolver", _get_resolver):
        try:
            return asyncio.run(_run())
        finally:
            coord.shutdown_compute_executor()


def _slow_smoothing(monkeypatch: pytest.MonkeyPatch, seconds: float) -> list[str]:
    """Each smoothing takes `seconds` of CPU-bound work, and notes the thread."""
    threads: list[str] = []
    import threading

    def _smooth(self, *a, **kw):
        threads.append(threading.current_thread().name)
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            pass
        return None

    monkeypatch.setattr(PC.PresenceCoordinator, "_smooth_room", _smooth)
    return threads


def _one_device() -> dict[str, Any]:
    addr = "C4:00:00:00:00:01"
    return snapshot([ble_object(f"ble:{addr}", addr, age_s=1.0)],
                    [{"address": addr, "source": "kitchen", "rssi": -60, "age_s": 1.0}])


def test_a_slow_per_object_loop_moves_off_the_event_loop(monkeypatch: pytest.MonkeyPatch,
                                                          bumped: list[str]) -> None:
    threads = _slow_smoothing(monkeypatch, SLOW_S)
    coord = make_coordinator()
    worst = _polls(coord, _one_device(), 3)
    assert len(threads) == 3, "the object was not smoothed each cycle"
    # The first slow loop is on the event loop (nothing knew yet), and says so.
    assert threads[0] == "MainThread" and worst[0] >= SLOW_S * 0.9
    assert coord._loop_off_event_loop is True
    # From then on the loop runs on the worker, so Home Assistant keeps answering. Told by the thread, not by a
    # time bound: a CI runner busy with the rest of the suite runs many times slower (af6a3e72).
    assert all(t.startswith("padspan_compute") for t in threads[1:]), threads
    assert bumped.count("poll_loop_moved_off") == 1


def test_a_quick_loop_stays_where_it_was(monkeypatch: pytest.MonkeyPatch, bumped: list[str]) -> None:
    threads = _slow_smoothing(monkeypatch, 0.0)
    coord = make_coordinator()
    _polls(coord, _one_device(), 3)
    assert threads == ["MainThread"] * 3
    assert coord._loop_off_event_loop is False and "poll_loop_moved_off" not in bumped


def test_a_refresh_asked_for_during_a_cycle_is_skipped(monkeypatch: pytest.MonkeyPatch,
                                                         bumped: list[str]) -> None:
    coord = make_coordinator()
    coord.data = last = {"ble:C4:00:00:00:00:01": {"room": "Kitchen"}}
    started: list[int] = []

    async def _run() -> tuple:
        release = asyncio.Event()

        async def _poll():
            started.append(1)
            await release.wait()
            return {"new": True}

        monkeypatch.setattr(coord, "_async_poll", _poll)
        first = asyncio.create_task(coord._async_update_data())
        await asyncio.sleep(0)
        assert started == [1]
        during = await coord._async_update_data()    # the timer, an entity's update...
        release.set()
        done = await first
        after_task = asyncio.create_task(coord._async_update_data())
        await asyncio.sleep(0)
        release.set()
        after = await after_task
        return during, done, after

    during, done, after = asyncio.run(_run())
    assert during is last, "a skipped cycle hands back the last result"
    assert done == {"new": True} and after == {"new": True}
    assert len(started) == 2, "the skipped refresh ran a cycle of its own"
    assert bumped == ["poll_skipped_busy"]
    assert coord._cycle_running is False


def test_a_cycle_that_fails_does_not_leave_the_next_one_skipped(monkeypatch: pytest.MonkeyPatch,
                                                                  bumped: list[str]) -> None:
    coord = make_coordinator()

    async def _fails():
        raise RuntimeError("snapshot")

    monkeypatch.setattr(coord, "_async_poll", _fails)
    with pytest.raises(RuntimeError):
        asyncio.run(coord._async_update_data())
    assert coord._cycle_running is False and "poll_skipped_busy" not in bumped


def test_the_snapshot_build_hands_the_event_loop_back_between_its_parts() -> None:
    clock = sim.Clock()
    scanners = {gs.KITCHEN: gs.ESPHomeScanner(gs.KITCHEN, "Kitchen Proxy", "active")}
    manager = sim.FakeManager(list(scanners.values()))
    hass, _stores = gs._house()
    bl_box: list = [None]

    async def _run() -> int:
        turns = [0]
        stop = asyncio.Event()

        async def _other():
            while not stop.is_set():
                turns[0] += 1
                await asyncio.sleep(0)

        other = asyncio.create_task(_other())
        await asyncio.sleep(0)
        turns[0] = 0
        await SB._build_live_snapshot(hass)
        n = turns[0]
        stop.set()
        await other
        return n

    with gs._pinned(clock, manager, list(scanners.values()), bl_box, [gs.PrivateBLEResolver(hass)]):
        bl = bl_box[0] = _bl.BluetoothLive(hass)
        gs._hear(gs._h(1.0, "C4:00:00:00:00:E1", {gs.KITCHEN: -50}, name="Doorbell"), clock, scanners, bl)
        clock.t = 2.0
        loop = asyncio.new_event_loop()
        try:
            turns = loop.run_until_complete(_run())
        finally:
            loop.close()
    # After the radios, Home Assistant's registries, the merges and the object
    # list: four turns at least for anything else waiting on the loop.
    assert turns >= 4, turns
