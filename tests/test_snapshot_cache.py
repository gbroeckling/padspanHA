# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Tests for the shared TTL cache around snapshot_builder._live_snapshot."""

from __future__ import annotations

from typing import Any

from custom_components.padspan_ha import snapshot_builder as ws_mod
from custom_components.padspan_ha.const import DOMAIN
from tests.conftest import background_task


class _FakeHass:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.async_create_background_task = background_task


def _patch_builder(monkeypatch):
    """Replace the real pipeline with a counter that returns a fresh dict."""
    calls = {"n": 0}

    async def _fake_build(hass):
        calls["n"] += 1
        return {"source": "live", "build_no": calls["n"]}

    monkeypatch.setattr(ws_mod, "_build_live_snapshot", _fake_build)
    return calls


async def test_second_call_within_ttl_serves_cached(monkeypatch) -> None:
    hass = _FakeHass()
    calls = _patch_builder(monkeypatch)

    first = await ws_mod._live_snapshot(hass)
    second = await ws_mod._live_snapshot(hass)

    assert calls["n"] == 1
    assert first is second  # shared object, not a rebuild


async def test_expired_ttl_rebuilds(monkeypatch) -> None:
    hass = _FakeHass()
    calls = _patch_builder(monkeypatch)

    await ws_mod._live_snapshot(hass)
    # Age the cache entry past the TTL instead of sleeping.
    ts, snap = hass.data[DOMAIN][ws_mod._DATA_SNAPSHOT_CACHE]
    hass.data[DOMAIN][ws_mod._DATA_SNAPSHOT_CACHE] = (
        ts - ws_mod._SNAPSHOT_CACHE_TTL_S - 0.1,
        snap,
    )

    second = await ws_mod._live_snapshot(hass)
    assert calls["n"] == 2
    assert second["build_no"] == 2


async def test_invalidate_forces_rebuild(monkeypatch) -> None:
    hass = _FakeHass()
    calls = _patch_builder(monkeypatch)

    await ws_mod._live_snapshot(hass)
    ws_mod._invalidate_snapshot_cache(hass)
    second = await ws_mod._live_snapshot(hass)

    assert calls["n"] == 2
    assert second["build_no"] == 2


async def test_concurrent_callers_share_one_build(monkeypatch) -> None:
    import asyncio

    hass = _FakeHass()
    calls = {"n": 0}

    async def _slow_build(hass_):
        calls["n"] += 1
        await asyncio.sleep(0.05)
        return {"build_no": calls["n"]}

    monkeypatch.setattr(ws_mod, "_build_live_snapshot", _slow_build)

    results = await asyncio.gather(*[ws_mod._live_snapshot(hass) for _ in range(5)])
    assert calls["n"] == 1
    assert all(r is results[0] for r in results)


async def test_a_caller_that_stops_waiting_leaves_one_build_running(monkeypatch) -> None:
    """Setup's first refresh waits 8 s (__init__.py) and gives up after; on a
    slow machine the build takes longer. Its build's worker thread ran on
    while the next caller started a second build beside it (#118). The build
    is a task of its own: the caller that stops waiting leaves it running, and
    the next caller waits for that one. Never two at once."""
    import asyncio

    import pytest

    hass = _FakeHass()
    release = asyncio.Event()
    now = {"running": 0, "most": 0, "builds": 0}

    async def _slow_build(hass_):
        now["running"] += 1
        now["most"] = max(now["most"], now["running"])
        await release.wait()
        now["running"] -= 1
        now["builds"] += 1
        return {"build_no": now["builds"]}

    monkeypatch.setattr(ws_mod, "_build_live_snapshot", _slow_build)
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(ws_mod._live_snapshot(hass), timeout=0.05)
    later = [asyncio.ensure_future(ws_mod._live_snapshot(hass)) for _ in range(3)]
    await asyncio.sleep(0.05)
    assert now["most"] == 1, "a second build started beside the one the timeout left running"
    release.set()
    results = await asyncio.gather(*later)
    assert now["builds"] == 1 and all(r is results[0] for r in results) and results[0] == {"build_no": 1}


async def test_a_build_that_never_finishes_is_stopped_and_the_next_caller_builds_again(monkeypatch, caplog) -> None:
    """Nothing else stops a build now: a caller that stops waiting leaves it
    running (#118). One waiting on something that never answers held every
    caller after it, for good. It is stopped after _SNAPSHOT_BUILD_TIMEOUT_S,
    logged and counted. Its caller and every one waiting for it get the
    TimeoutError: built again for each in turn, the last of c callers waited
    about c times the limit. The next caller builds again."""
    import asyncio

    from custom_components.padspan_ha import quiet_errors as Q

    hass = _FakeHass()
    calls = {"n": 0}

    async def _build(hass_):
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.Event().wait()        # never answers
        return {"build_no": calls["n"]}

    monkeypatch.setattr(ws_mod, "_build_live_snapshot", _build)
    monkeypatch.setattr(ws_mod, "_SNAPSHOT_BUILD_TIMEOUT_S", 0.05)
    before = Q.COUNTS["snapshot:build_timeout"]
    first = asyncio.ensure_future(ws_mod._live_snapshot(hass))
    await asyncio.sleep(0)                      # its build is running
    waiting = [asyncio.ensure_future(ws_mod._live_snapshot(hass)) for _ in range(3)]
    got = await asyncio.gather(first, *waiting, return_exceptions=True)
    assert all(isinstance(g, TimeoutError) for g in got) and calls["n"] == 1, got
    assert Q.COUNTS["snapshot:build_timeout"] == before + 1 and Q.COUNTS["snapshot:shared_build"] == 0
    assert "was stopped" in caplog.text
    assert await ws_mod._live_snapshot(hass) == {"build_no": 2} and calls["n"] == 2


async def test_a_timeout_inside_the_build_goes_on_as_it_is(monkeypatch, caplog) -> None:
    """A TimeoutError raised inside the build (a step's own wait) was logged
    and counted as the build stopped at _SNAPSHOT_BUILD_TIMEOUT_S. It goes on
    unchanged, counted as a build that failed."""
    import asyncio
    import logging

    import pytest

    from custom_components.padspan_ha import quiet_errors as Q

    hass = _FakeHass()
    inner = TimeoutError("a step's own wait")

    async def _build(hass_):
        await asyncio.sleep(0)
        raise inner

    monkeypatch.setattr(ws_mod, "_build_live_snapshot", _build)
    caplog.set_level(logging.DEBUG, logger=ws_mod._LOGGER.name)
    with pytest.raises(TimeoutError) as got:
        await ws_mod._live_snapshot(hass)
    assert got.value is inner
    assert Q.COUNTS["snapshot:build_timeout"] == 0 and Q.COUNTS["snapshot:build_failed"] == 1
    assert "was stopped" not in caplog.text


async def test_a_build_that_fails_after_its_caller_stopped_waiting_is_counted_once(monkeypatch, caplog) -> None:
    """Setup's first refresh stops waiting after 8 s and the build goes on. One
    that then fails (stopped at _SNAPSHOT_BUILD_TIMEOUT_S) had its error
    reported by asyncio too: as one of a shielded future, or never retrieved.
    One that fails otherwise went unseen: nobody was waiting for it. Its error
    is counted and logged at debug, taken when it ends, and asyncio says
    nothing more of it."""
    import asyncio
    import gc
    import logging

    import pytest

    from custom_components.padspan_ha import quiet_errors as Q

    caplog.set_level(logging.DEBUG, logger=ws_mod._LOGGER.name)
    loop = asyncio.get_running_loop()
    reported: list = []
    handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, ctx: reported.append(ctx["message"]))
    try:
        hass = _FakeHass()
        release = asyncio.Event()

        async def _failing(hass_):
            await release.wait()
            raise RuntimeError("the build failed")

        monkeypatch.setattr(ws_mod, "_build_live_snapshot", _failing)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(ws_mod._live_snapshot(hass), timeout=0.05)
        release.set()
        task = hass.data[DOMAIN].pop(ws_mod._DATA_SNAPSHOT_BUILD)
        while not task.done():
            await asyncio.sleep(0)
        await asyncio.sleep(0)                  # its done callbacks
        del task
        gc.collect()
        await asyncio.sleep(0)
        assert reported == []
        assert Q.COUNTS["snapshot:build_failed"] == 1 and Q.COUNTS["snapshot:build_timeout"] == 0
        assert "The live snapshot build failed" in caplog.text and "the build failed" in caplog.text
    finally:
        loop.set_exception_handler(handler)


async def test_no_build_starts_once_home_assistant_is_stopping(monkeypatch) -> None:
    """Home Assistant cancels its background tasks as it stops and waits for
    none started after: the last build serves, however old, and with none
    there is no snapshot."""
    import pytest

    from homeassistant.exceptions import HomeAssistantError

    hass = _FakeHass()
    calls = _patch_builder(monkeypatch)
    first = await ws_mod._live_snapshot(hass)
    ts, snap = hass.data[DOMAIN][ws_mod._DATA_SNAPSHOT_CACHE]
    hass.data[DOMAIN][ws_mod._DATA_SNAPSHOT_CACHE] = (ts - 3600.0, snap)      # long past its time
    hass.is_stopping = True
    assert await ws_mod._live_snapshot(hass) is first and calls["n"] == 1
    ws_mod._invalidate_snapshot_cache(hass)
    with pytest.raises(HomeAssistantError):
        await ws_mod._live_snapshot(hass)
    assert calls["n"] == 1
