# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The stairs are the way between floors: a soft gate on a device's floor (stairs_gate.py; positioning_stairs).

A device that was at the drawn stairs on the floor it is shown on changes floor as before; one that was not changes
floor once the room vote has named the other floor, by the usual threshold, for three vote windows (the house's Room
Change Delay). A poll with no vote (a dropout, a split vote) neither ends nor restarts the wait; a vote for the shown
floor ends it. Never refused. A robovac's tag (class floor) climbs no stairs and always waits. Floors joined by any
chain of stairs are joined; floors no stair joins are as before. Live positions and the replay take the same calls,
the replay fed the floor the vote named as recorded beside the floor shown. Nothing here is anybody's house.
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
    return sg.Stairs(PIECES, STACK)


def _shown(polls):
    """Polls of (time, floor shown, place) as an older record keeps them: the vote's floor is the floor shown."""
    return [(t, f, f, xy) for t, f, xy in polls]


def test_the_drawn_stairs_join_their_floors_and_their_landings_are_at_the_stairs():
    st = _stairs()
    assert st.joins("main", "upper") and st.joins("upper", "main") and st.joins("basement", "main")
    assert len(st.flights) == 2
    assert st.near("main", 1.0, 2.0) and st.near("upper", 1.0, 2.0)              # its footprint, on both floors
    assert st.near("main", 1.0, 2.0 + 1.5 + sg.NEAR_M - 0.05)                    # its landing
    assert not st.near("main", 6.0, 6.0) and not st.near("basement", 1.0, 2.0)


def test_two_flights_join_the_floors_at_their_ends_and_the_stairs_lead_on_through():
    """Basement to upper goes up two flights: they are joined, and so gated, as one flight's floors are. At the
    basement's stair a device may come out on either floor above; at main's stair up, not in the basement."""
    st = _stairs()
    assert st.joins("basement", "upper") and st.joins("upper", "basement")
    assert sg.allows({}, 1.0, "basement", "upper", st, window_s=W) == (False, "held")
    assert st.near("basement", 9.0, 9.0) == {STACK["main"], STACK["upper"]}
    assert st.near("main", 1.0, 2.0) == {STACK["upper"]}


def test_a_split_level_is_one_place_in_the_floor_order():
    """Two floors of one storey share a place (model_store.floor_stack_index): a stair from either joins both to the
    floor above, as floor_loss.stairs_between reads it; outdoors is joined to nothing."""
    stack = {"main": 0, "garage": 0, "__outside__": 0, "upper": 1}
    st = sg.Stairs({"s": PIECES["fur_00000001"]}, stack, outdoor=lambda f: f == "__outside__")
    assert st.joins("garage", "upper") and st.joins("main", "upper") and not st.joins("main", "garage")
    assert not st.joins("upper", "__outside__")


def test_the_times_are_the_houses_room_change_delay():
    assert sg.limits(40.0) == (sg.MEMORY_WINDOWS * 40.0, sg.HOLD_WINDOWS * 40.0)
    assert sg.limits(0.0) == (sg.MEMORY_WINDOWS * sg.MIN_WINDOW_S, sg.HOLD_WINDOWS * sg.MIN_WINDOW_S)


def test_at_the_stairs_a_floor_changes_as_before():
    st, s = _stairs(), {}
    sg.heard(s, 100.0, "main", None, (1.2, 2.5, "main"), st)
    sg.heard(s, 100.0 + MEMORY, "main", "upper", None, st)
    assert sg.allows(s, 100.0 + MEMORY, "main", "upper", st, window_s=W) == (True, "stairs")
    # Placed by a solve on the other floor, it says nothing about where on its own floor it was.
    s2 = {}
    sg.heard(s2, 100.0, "main", "upper", (1.2, 2.5, "upper"), st)
    assert sg.allows(s2, 101.0, "main", "upper", st, window_s=W) == (False, "held")


def test_away_from_the_stairs_a_floor_change_waits_for_the_vote_held_and_then_goes():
    st, s = _stairs(), {}
    sg.heard(s, 0.0, "main", "upper", (8.0, 8.0, "main"), st)
    assert sg.allows(s, 0.0, "main", "upper", st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD - 1, "main", "upper", st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD, "main", "upper", st, window_s=W) == (True, "lasting")


def test_a_vote_for_the_old_floor_starts_the_wait_again_and_no_vote_does_not():
    st, s = _stairs(), {}
    sg.heard(s, 0.0, "main", "upper", None, st)
    sg.heard(s, HOLD / 2, "main", None, None, st)               # a dropout, a split vote: the wait goes on
    assert sg.allows(s, HOLD, "main", "upper", st, window_s=W) == (True, "lasting")
    s = {}
    sg.heard(s, 0.0, "main", "upper", None, st)
    s["held_to"] = "upper"                                       # what the coordinator counted of this wait
    sg.heard(s, HOLD / 2, "main", "main", None, st)              # the vote is back on the shown floor: it ends
    assert "held_to" not in s and "since" not in s
    sg.heard(s, HOLD / 2 + 1, "main", "upper", None, st)
    assert sg.allows(s, HOLD + 1, "main", "upper", st, window_s=W) == (False, "held")
    assert sg.allows(s, HOLD / 2 + 1 + HOLD, "main", "upper", st, window_s=W) == (True, "lasting")


def test_a_robovacs_tag_climbs_no_stairs_and_floors_no_stair_joins_are_as_before():
    st, s = _stairs(), {}
    sg.heard(s, 0.0, "main", "upper", (1.0, 2.0, "main"), st)
    assert sg.allows(s, 1.0, "main", "upper", st, "floor", W) == (False, "held")
    assert sg.allows({}, 1.0, "main", "__outside__", st, window_s=W) == (True, "no_stairs")
    assert sg.allows({}, 1.0, "main", "upper", sg.Stairs({}, STACK), window_s=W) == (True, "no_stairs")


def test_replayed_a_flicker_away_from_the_stairs_is_held_and_a_lasting_change_goes_through():
    st = _stairs()
    flick = _shown([(t * 10.0, "upper" if t % 3 == 1 else "main", (8.0, 8.0)) for t in range(60)])
    assert set(sg.replay(flick, st, W, "carried")) == {"main"}
    carried_up = _shown([(t * 10.0, "main" if t < 5 else "upper", (8.0, 8.0)) for t in range(60)])
    got = sg.replay(carried_up, st, W, "carried")
    assert got[5:5 + int(HOLD / 10)] == ["main"] * int(HOLD / 10) and got[-1] == "upper"
    walked_up = _shown([(t * 10.0, "main" if t < 5 else "upper", (1.2, 2.5) if t < 5 else (1.2, 3.0)) for t in range(10)])
    assert sg.replay(walked_up, st, W, "carried")[5] == "upper"


def test_replayed_a_dropout_does_not_start_the_wait_again():
    """Polls with no floor (the device not heard) in the middle of a lasting change: it goes through on time, as
    live, where a poll with no vote is the same call (heard with no floor)."""
    st = _stairs()
    polls = _shown([(t * 10.0, "main" if t < 5 else ("" if t % 4 == 0 else "upper"), None) for t in range(40)])
    got = sg.replay(polls, st, W, "carried")
    assert got[5 + int(HOLD / 10)] == "upper"
    assert got[5 + int(HOLD / 10) - 1] == "main"


def test_live_and_the_replay_give_the_same_floors_on_one_vote_stream():
    """The coordinator's calls each poll (heard with the floor the vote named, allows where it names another floor and
    passes the other checks a floor change needs) and the replay of the same polls recorded without the gate (the
    floor shown, the vote's floor beside it) give the same floors. A split vote is no vote, and a vote for the shown
    floor ends the wait even where the floor shown without the gate stayed on the other one (the way back was not let
    through then). Fed the floor shown in the vote's place, as before, the replay let the change through early."""
    st = _stairs()

    def vote(t):
        return "main" if t < 50 or t == 110 else "" if t in (100, 170, 240) else "upper"
    live, s, shown = [], {}, "main"
    rec, off = [], "main"
    for t in range(0, 300, 10):
        v, passes = vote(t), t != 110
        sg.heard(s, float(t), shown, v or None, (8.0, 8.0, shown), st)
        if v and v != shown and passes:
            ok, _why = sg.allows(s, float(t), shown, v, st, "floor", W)
            if ok:
                shown = v
                sg.moved(s)
        live.append(shown)
        if v and v != off and passes:
            off = v
        rec.append((float(t), off, v, (8.0, 8.0)))
    assert live.index("upper") == 25                            # 130 s after the wait began again at 120 s
    assert sg.replay(rec, st, W, "floor") == live
    assert sg.replay([(t, f, f, xy) for t, f, _v, xy in rec], st, W, "floor") != live
