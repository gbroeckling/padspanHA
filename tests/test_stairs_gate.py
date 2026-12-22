# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The stairs are the way between floors: a soft gate on a device's floor (stairs_gate.py; positioning_stairs).

A device that was at the drawn stairs on the floor it is shown on changes floor as before; one that was not needs every
vote of the window to say the other floor, held for three vote windows (the house's Room Change Delay). Never refused:
the evidence holding is enough. A robovac's tag (class floor) climbs no stairs and always waits. Floors no stair
joins are as before. Nothing here is anybody's house.
"""

from __future__ import annotations

from custom_components.padspan_ha import stairs_gate as sg

STACK = {"basement": 0, "main": 1, "upper": 2}
PIECES = {
    "fur_00000001": {"recipe": {"kind": "stairs", "params": {"to_floor": "upper"}, "width_m": 1.0, "depth_m": 3.0, "height_m": 2.8},
                     "floor_id": "main", "x_m": 1.0, "y_m": 2.0, "rotation": 0.0},
    # A stair with no floor named goes one floor up; steps within a floor and other pieces are no stairs between floors.
    "fur_00000002": {"recipe": {"kind": "stairs", "params": {}, "width_m": 1.0, "depth_m": 2.0, "height_m": 2.8},
                     "floor_id": "basement", "x_m": 9.0, "y_m": 9.0, "rotation": 90.0},
    "fur_00000003": {"recipe": {"kind": "stairs", "params": {"to_floor": "main"}, "width_m": 1.0, "depth_m": 0.8, "height_m": 0.5},
                     "floor_id": "main", "x_m": 5.0, "y_m": 5.0, "rotation": 0.0},
    "fur_00000004": {"recipe": {"kind": "sofa", "params": {}, "width_m": 2.0, "depth_m": 1.0, "height_m": 0.8},
                     "floor_id": "main", "x_m": 5.0, "y_m": 1.0, "rotation": 0.0},
}
W = 40.0
MEMORY, HOLD = sg.limits(W)


def _stairs():
    return sg.Stairs(PIECES, list(STACK), STACK)


def test_the_drawn_stairs_join_their_floors_and_their_landings_are_at_the_stairs():
    st = _stairs()
    assert st.joins("main", "upper") and st.joins("upper", "main") and st.joins("basement", "main")
    assert not st.joins("basement", "upper") and len(st.flights) == 2
    assert st.near("main", 1.0, 2.0) and st.near("upper", 1.0, 2.0)              # its footprint, on both floors
    assert st.near("main", 1.0, 2.0 + 1.5 + sg.NEAR_M - 0.05)                    # its landing
    assert not st.near("main", 6.0, 6.0) and not st.near("basement", 1.0, 2.0)


def test_the_times_are_the_houses_room_change_delay():
    assert sg.limits(40.0) == (sg.MEMORY_WINDOWS * 40.0, sg.HOLD_WINDOWS * 40.0)
    assert sg.limits(0.0) == (sg.MEMORY_WINDOWS * sg.MIN_WINDOW_S, sg.HOLD_WINDOWS * sg.MIN_WINDOW_S)


def test_at_the_stairs_a_floor_changes_as_before():
    st, s = _stairs(), {}
    sg.seen(s, 100.0, "main", (1.2, 2.5, "main"), st)
    assert sg.allows(s, 100.0 + MEMORY, "main", "upper", False, st, window_s=W) == (True, "stairs")
    # Placed by a solve on the other floor, it says nothing about where on its own floor it was.
    s2 = {}
    sg.seen(s2, 100.0, "main", (1.2, 2.5, "upper"), st)
    assert sg.allows(s2, 101.0, "main", "upper", False, st, window_s=W) == (False, "held")


def test_away_from_the_stairs_a_floor_change_waits_for_every_vote_held_and_then_goes():
    st, s = _stairs(), {}
    sg.seen(s, 0.0, "main", (8.0, 8.0, "main"), st)
    assert sg.allows(s, 10.0, "main", "upper", False, st, window_s=W) == (False, "held")
    assert sg.allows(s, 20.0, "main", "upper", True, st, window_s=W) == (False, "held")
    assert sg.allows(s, 20.0 + HOLD - 1, "main", "upper", True, st, window_s=W) == (False, "held")
    assert sg.allows(s, 20.0 + HOLD, "main", "upper", True, st, window_s=W) == (True, "lasting")


def test_a_vote_for_the_old_floor_starts_the_wait_again():
    st, s = _stairs(), {}
    assert sg.allows(s, 0.0, "main", "upper", True, st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD / 2, "main", "upper", False, st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD / 2 + 1, "main", "upper", True, st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD + 1, "main", "upper", True, st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD / 2 + 1 + HOLD, "main", "upper", True, st, window_s=W) == (True, "lasting")


def test_a_robovacs_tag_climbs_no_stairs_and_floors_no_stair_joins_are_as_before():
    st, s = _stairs(), {}
    sg.seen(s, 0.0, "main", (1.0, 2.0, "main"), st)
    assert sg.allows(s, 1.0, "main", "upper", False, st, "floor", W) == (False, "held")
    assert sg.allows({}, 1.0, "main", "__outside__", False, st, window_s=W) == (True, "no_stairs")
    assert sg.allows({}, 1.0, "basement", "upper", False, st, window_s=W) == (True, "no_stairs")
    assert sg.allows({}, 1.0, "main", "upper", False, sg.Stairs({}, list(STACK), STACK), window_s=W) == (True, "no_stairs")


def test_replayed_a_flicker_away_from_the_stairs_is_held_and_a_lasting_change_goes_through():
    st = _stairs()
    flick = [(t * 10.0, "upper" if t % 3 == 1 else "main", (8.0, 8.0)) for t in range(60)]
    assert set(sg.replay(flick, st, W, "carried")) == {"main"}
    carried_up = [(t * 10.0, "main" if t < 5 else "upper", (8.0, 8.0)) for t in range(60)]
    got = sg.replay(carried_up, st, W, "carried")
    assert got[5:5 + int(HOLD / 10)] == ["main"] * int(HOLD / 10) and got[-1] == "upper"
    walked_up = [(t * 10.0, "main" if t < 5 else "upper", (1.2, 2.5) if t < 5 else (1.2, 3.0)) for t in range(10)]
    assert sg.replay(walked_up, st, W, "carried")[5] == "upper"
