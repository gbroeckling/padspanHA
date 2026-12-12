# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A map save carrying beacons must not write one-reading auto points.

inject_immediate_calibration saved each scanner's smoothed RSSI as a single
sample; async_add_point then kept one scanner and marked the point
undersampled — the exact auto point the AUTOCAL_HYGIENE migration deletes.
Restore-from-backup and the migration Revert both send beacons through
maps_update, so each one wrote a fresh bad point per live beacon.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha.const import DOMAIN, DATA_CALIBRATION, DATA_MODEL
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator


def _coord():
    hass = MagicMock()
    cal = MagicMock()
    cal.async_add_point = AsyncMock()
    cal.async_prune_auto_points = AsyncMock()
    model = MagicMock()
    model.beacon_positions_m.return_value = {"ble:B1": {"x_m": 2.0, "y_m": 3.0, "room": "Kitchen"}}
    hass.data = {DOMAIN: {DATA_CALIBRATION: cal, DATA_MODEL: model}}
    coord = PresenceCoordinator(hass)
    return coord, cal


@pytest.mark.asyncio
async def test_smoothed_rssi_alone_writes_nothing():
    coord, cal = _coord()
    coord._ema_rssi["ble:B1"] = {"s1": -60.0, "s2": -70.0}
    n = await coord.inject_immediate_calibration([{"key": "ble:B1"}], "m1", "f1", {})
    assert n == 0
    cal.async_add_point.assert_not_awaited()


@pytest.mark.asyncio
async def test_buffered_fingerprint_is_saved_with_its_samples():
    coord, cal = _coord()
    coord._beacon_autocal_buf["ble:B1"] = {"s1": [-60.0, -61.0, -59.0], "s2": [-70.0, -71.0, -72.0], "s3": [-80.0]}
    n = await coord.inject_immediate_calibration([{"key": "ble:B1"}], "m1", "f1", {})
    assert n == 1
    pt = cal.async_add_point.await_args.args[0]
    assert {r["source"]: len(r["rssi_samples"]) for r in pt["scanner_readings"]} == {"s1": 3, "s2": 3}
    assert coord._beacon_autocal_buf["ble:B1"] == {}


@pytest.mark.asyncio
async def test_auto_point_drops_a_pin_room_that_is_not_a_room():
    """Legacy pins stamped a device label into room; the live pass refuses
    it, and the auto points must too."""
    import time
    coord, cal = _coord()
    buf = {"s1": [-60.0] * 3, "s2": [-70.0] * 3}
    for pin_room, live_room, want in (("Alex's Keys", "Kitchen", ""), ("Kitchen", "Kitchen", "Kitchen")):
        cal.async_add_point.reset_mock()
        coord._beacon_autocal_last = {}
        coord._beacon_autocal_buf = {"ble:B1": {k: list(v) for k, v in buf.items()}}
        pinned = {"ble:B1": {"room": pin_room, "x_m": 1.0, "y_m": 2.0, "floor_id": "f1"}}
        result = {"ble:B1": {"room": live_room, "address": "B1"}}
        # Well past the 10-minute rate limit whatever the clock: a CI machine
        # booted a few minutes ago has a monotonic clock below 600 s.
        await coord._inject_beacon_calibration(time.monotonic() + 1e6, pinned, result, {}, {})
        assert cal.async_add_point.await_args.args[0]["room"] == want


@pytest.mark.asyncio
async def test_map_save_point_drops_a_pin_room_that_is_not_a_room():
    """A map save carrying beacons (Revert migration, Restore) stamped the
    pin's room unchecked: a legacy pin's device label became the room of a
    permanent [auto] point. Same rule as the periodic pass."""
    buf = {"s1": [-60.0] * 3, "s2": [-70.0] * 3}
    for pin_room, live_room, want in (("Car Keys", "Kitchen", ""), ("Kitchen", "Kitchen", "Kitchen")):
        # Fabric metres, and the map-fraction fallback.
        for fb, bk in (({"x_m": 2.0, "y_m": 3.0}, {"key": "ble:B1"}), ({}, {"key": "ble:B1", "x": 0.4, "y": 0.6})):
            coord, cal = _coord()
            coord.hass.data[DOMAIN][DATA_MODEL].beacon_positions_m.return_value = {"ble:B1": dict(fb, room=pin_room)}
            coord.data = {"ble:B1": {"room": live_room, "address": "B1"}}
            coord._beacon_autocal_buf["ble:B1"] = {k: list(v) for k, v in buf.items()}
            assert await coord.inject_immediate_calibration([bk], "m1", "f1", {}) == 1
            assert cal.async_add_point.await_args.args[0]["room"] == want, (pin_room, fb)


@pytest.mark.asyncio
async def test_the_report_counts_a_pin_room_kept_off_an_auto_point():
    """#149 from the field: autocal_pin_room_dropped, from both paths. A pin
    whose room the live object carries, or with no room, is not counted."""
    import time
    from types import SimpleNamespace
    from custom_components.padspan_ha.const import DATA_SETTINGS
    from custom_components.padspan_ha.telemetry import _DATA_COUNTERS
    buf = {"s1": [-60.0] * 3, "s2": [-70.0] * 3}
    for pin_room, want in (("Car Keys", 2), ("Kitchen", None), ("", None)):
        coord, cal = _coord()
        dom = coord.hass.data[DOMAIN]
        dom[DATA_SETTINGS] = SimpleNamespace(data={"telemetry_enabled": True})
        coord.data = {"ble:B1": {"room": "Kitchen", "address": "B1"}}
        coord._beacon_autocal_buf = {"ble:B1": {k: list(v) for k, v in buf.items()}}
        pinned = {"ble:B1": {"room": pin_room, "x_m": 1.0, "y_m": 2.0, "floor_id": "f1"}}
        await coord._inject_beacon_calibration(time.monotonic() + 1e6, pinned, coord.data, {}, {})
        dom[DATA_MODEL].beacon_positions_m.return_value = {"ble:B1": {"x_m": 2.0, "y_m": 3.0, "room": pin_room}}
        coord._beacon_autocal_buf["ble:B1"] = {k: list(v) for k, v in buf.items()}
        assert await coord.inject_immediate_calibration([{"key": "ble:B1"}], "m1", "f1", {}) == 1
        assert cal.async_add_point.await_count == 2
        assert (dom.get(_DATA_COUNTERS) or {}).get("autocal_pin_room_dropped") == want, pin_room


@pytest.mark.asyncio
async def test_a_portable_beacon_adds_points_only_while_it_is_at_its_spot():
    """The owner, 2026-12-11: "in general all beacons are portable, except the tv of course". Keys pinned in the Bedroom
    and carried to the car had added "Bedroom" points read in the garage."""
    import time
    home = {"s1": -55.0, "s2": -62.0, "s3": -75.0, "s4": -80.0}
    far = {"s1": -85.0, "s2": -80.0, "s3": -58.0, "s4": -54.0}
    coord, cal = _coord()
    cal.data = {"points": [{"id": f"cp{i}", "device_id": "ble:B1", "label": "[auto] Keys", "x_m": 1.0, "y_m": 2.0, "floor_id": "f1",
                            "scanner_readings": [{"source": s, "mean_rssi": v} for s, v in home.items()]} for i in range(5)]}
    pinned = {"ble:B1": {"room": "Kitchen", "x_m": 1.0, "y_m": 2.0, "floor_id": "f1"}}
    online = {"ZZ": {s: -70.0 for s in home}}                          # the receivers are all up: something else is heard
    clock = time.monotonic() + 1e6

    async def window(reads, name="Keys"):
        nonlocal clock
        clock += 700.0
        cal.async_add_point.reset_mock()
        coord._beacon_autocal_buf = {"ble:B1": {s: [v] * 3 for s, v in reads.items()}}
        await coord._inject_beacon_calibration(clock, pinned, {"ble:B1": {"room": "Kitchen", "address": "B1", "name": name}}, online, {})
        return cal.async_add_point.await_count
    assert await window(home) == 1 and coord._autocal_away["ble:B1"] is False
    assert await window({s: v - 8 for s, v in home.items()}) == 1       # its battery is low: still there
    assert await window(far) == 0 and coord._autocal_away["ble:B1"] is True
    assert await window(home) == 1 and coord._autocal_away["ble:B1"] is False       # back: by itself
    # The TV never moves, whatever its readings say.
    assert await window(far, name="[TV] Samsung 8 Series") == 1
    # Set down and pinned somewhere else: a new spot, nothing there to hold it against.
    pinned["ble:B1"].update(x_m=8.0, y_m=1.0)
    assert await window(far) == 1

