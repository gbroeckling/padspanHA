# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A pinned beacon's automatic points go with its pin.

The owner's house, 2026-12-11: 513 of its 690 calibration points were automatic points of keys, a phone, a toiletry
bag and two cars, each pinned once (most by a save nobody meant as a pin, before 0.38.278) and unpinned weeks before.
Nothing took them out, so every estimate went on believing a spot those things had long left. Unpinning a beacon now
removes its automatic points after a backup, and the ones left by beacons unpinned before are removed by one press on
Calibration's Model tab. PadSpan never guesses which beacon is where it was pinned, and nothing changes in a house by
itself (the owner, 2026-12-12: "Don't screw up peoples houses!").
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.padspan_ha import ws_backup, ws_calibration, ws_fabric
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DOMAIN


def _pt(i, label, device="", x=1.0):
    return {"id": f"cp{i}", "label": label, "device_id": device, "x_m": x, "y_m": 2.0, "floor_id": "main",
            "scanner_readings": [{"source": "a", "mean_rssi": -60.0}]}


class _Conn:
    def __init__(self):
        self.result = self.error = None

    def send_result(self, _id, r):
        self.result = r

    def send_error(self, _id, code, text):
        self.error = (code, text)


@pytest.fixture
def house(monkeypatch):
    mine = [_pt(1, "by hand", "keys"), _pt(2, "Kitchen walk", "tag7"), _pt(3, "[robot] r1 Kitchen (tag 0.1 m above the floor)", "rt")]
    points = (mine + [_pt(10 + i, "[auto] Keys", "keys") for i in range(5)] + [_pt(20 + i, "[auto] [TV] Samsung", "tv") for i in range(4)]
              + [_pt(30 + i, "[auto] Bag", "bag") for i in range(3)])
    cal = CalibrationStore.__new__(CalibrationStore)
    cal.data, cal.store = {"points": list(points), "model": {}}, SimpleNamespace(async_save=AsyncMock())
    pins = {"keys": {"room": "Bedroom"}, "tv": {"room": "Living Room"}}

    async def _unpin(key):
        pins.pop(key, None)
    mdl = SimpleNamespace(beacon_positions_m=lambda: dict(pins), async_remove_beacon_position_m=_unpin)
    hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal, DATA_MODEL: mdl}})
    cal.hass = hass
    backups: list = []

    async def _backup(h, note, keys, **kw):
        backups.append((note, tuple(keys)))
        return "bk_1" if house_ok["backup"] else None
    house_ok = {"backup": True}
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)      # calibration's own backup (async_backup_first)

    async def _store(h):
        return cal
    monkeypatch.setattr(ws_calibration, "_get_cal_store", _store)
    return SimpleNamespace(hass=hass, cal=cal, pins=pins, mine=mine, backups=backups, ok=house_ok)


async def _ws(handler, h, **msg):
    conn = _Conn()
    await handler.__wrapped__(h.hass, conn, {"id": 1, **msg}) if hasattr(handler, "__wrapped__") else await handler(h.hass, conn, {"id": 1, **msg})
    return conn


def _labels(h):
    return sorted(p["label"] for p in h.cal.data["points"] if p["label"].startswith("[auto]"))


async def test_unpinning_a_beacon_takes_its_automatic_points_with_it_after_a_backup(house):
    got = await _ws(ws_fabric.ws_fabric_beacon_remove, house, key="keys")
    assert got.result == {"ok": True, "auto_removed": 5} and "keys" not in house.pins
    assert house.backups == [("Before an unpinned beacon's automatic points were removed", ("padspan_ha.calibration",))]
    # Only PadSpan's own points of that beacon: the owner's own point with the same keys stays, and every other beacon's.
    assert [p for p in house.cal.data["points"] if not p["label"].startswith("[auto]")] == house.mine
    assert _labels(house) == ["[auto] Bag"] * 3 + ["[auto] [TV] Samsung"] * 4
    # Not pinned: nothing of it is touched (the leftovers are the owner's press, below).
    assert (await _ws(ws_fabric.ws_fabric_beacon_remove, house, key="bag")).result == {"ok": True, "auto_removed": 0}
    assert _labels(house).count("[auto] Bag") == 3 and len(house.backups) == 1


async def test_no_backup_no_point_removed_and_the_pin_still_goes(house):
    house.ok["backup"] = False
    got = await _ws(ws_fabric.ws_fabric_beacon_remove, house, key="keys")
    assert got.result == {"ok": True, "auto_removed": 0} and "keys" not in house.pins and len(house.cal.data["points"]) == 15


async def test_the_leftovers_of_beacons_unpinned_before_go_by_one_press(house):
    seen = (await _ws(ws_calibration.ws_calibration_get, house)).result
    assert seen["unpinned_auto"] == {"beacons": 1, "points": 3} and len(seen["points"]) == 15      # shown, nothing removed
    house.ok["backup"] = False
    refused = await _ws(ws_calibration.ws_calibration_unpinned_auto_remove, house)
    assert refused.error[0] == "backup_failed" and len(house.cal.data["points"]) == 15
    house.ok["backup"] = True
    done = (await _ws(ws_calibration.ws_calibration_unpinned_auto_remove, house)).result
    assert done == {"ok": True, "removed": 3, "unpinned_auto": {"beacons": 0, "points": 0}}
    # The pinned beacons' points stay, whatever they are called, and so do the owner's and the robot's.
    assert _labels(house) == ["[auto] Keys"] * 5 + ["[auto] [TV] Samsung"] * 4
    assert [p for p in house.cal.data["points"] if not p["label"].startswith("[auto]")] == house.mine
    again = (await _ws(ws_calibration.ws_calibration_unpinned_auto_remove, house)).result
    assert again["removed"] == 0 and len(house.backups) == 2                                         # nothing to do: no backup made


async def test_pins_that_cannot_be_read_remove_nothing(house):
    """An unreadable pin list is not an empty one: nothing is offered and the press is refused, or every pinned
    beacon's points would go."""
    def _broken():
        raise RuntimeError("pins unreadable")
    house.hass.data[DOMAIN][DATA_MODEL].beacon_positions_m = _broken
    seen = (await _ws(ws_calibration.ws_calibration_get, house)).result
    assert seen["unpinned_auto"] == {"beacons": 0, "points": 0}
    refused = await _ws(ws_calibration.ws_calibration_unpinned_auto_remove, house)
    assert refused.error[0] == "no_model" and len(house.cal.data["points"]) == 15 and not house.backups
