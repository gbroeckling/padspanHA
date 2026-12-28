# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One floor a device a poll: its room and its place are never on different floors.

With "stay on its floor" (positioning_stay_put) and the signal map (positioning_signal_map) both on, the map moved a
settled device to the floor above after two sure polls; the stay-put rule kept its room on the floor it had judged, and
the place shown was still the map's: its spot upstairs, drawn on the room's floor (the object's floor is its room's),
so in another room of that floor. The floor was decided twice.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from custom_components.padspan_ha import signal_locator as sl
from tests import floor_sim as fs

THIN_FLOOR = replace(fs.EVEN, slab=3.0)
SPOT = (4.5, 1.5, "main")


def _walk_with_map(settings, says, seed):
    """A tag put down on the main floor; after five minutes the signal map says, every poll, that it is upstairs."""
    coord = fs.coordinator(THIN_FLOOR, {sl.SETTING: True, **settings})
    fs.walk(coord, THIN_FLOOR, [(300, SPOT)], seed=seed)

    async def poll(_devices):
        coord.signal.now = {fs.KEY: dict(says)}
    coord.signal.async_poll = poll
    return coord, fs.walk(coord, THIN_FLOOR, [(300, SPOT)], seed=seed + 10)


UPSTAIRS = {"x_m": 9.0, "y_m": 6.0, "floor_id": "upper", "nearest_room": "upper 21", "confidence": 0.9}


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_room_and_the_place_are_on_one_floor(seed):
    coord, rows = _walk_with_map({"positioning_stay_put": True}, UPSTAIRS, seed)
    rooms = THIN_FLOOR.rooms
    assert rows and all(rooms[r.room]["floor_id"] == r.floor == "main" for r in rows), "held on its floor, as before"
    assert not any(r.x == UPSTAIRS["x_m"] for r in rows), "never the map's spot upstairs"
    assert coord._known_objs[fs.KEY]["floor_id"] == "main" and coord._known_objs[fs.KEY].get("placed_by") != "map"


def test_without_stay_put_the_map_s_floor_is_shown_as_before():
    _coord, rows = _walk_with_map({}, UPSTAIRS, 1)
    assert rows[-1].floor == "upper" and rows[-1].room == "upper 21"
