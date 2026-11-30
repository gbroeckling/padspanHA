"""A robot's own rooms matched to PadSpan's by the floor they share (robot_names.py; the owner, 2026-11-29: "Make sure
the add on is able to name rooms in the robovac memory … from existing mapping").

The floor is the invented one of tests/fixtures/vacuum/dreame_p10_house.json (PadSpan's rooms drawn a wall's
thickness apart); the robot's rooms are grids of points on it, in metres (the link's to_m the identity), each point
5 cm square.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from custom_components.padspan_ha import robot_names as rn

HOUSE = json.loads((Path(__file__).parent / "fixtures" / "vacuum" / "dreame_p10_house.json").read_text(encoding="utf-8"))
ROOMS = {n: {"type": "poly", "floor_id": "main", "points_m": r["points_m"]} for n, r in HOUSE["rooms"].items()}
SAME = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
CELL = 0.05 ** 2


def _grid(x0, y0, x1, y1, s=0.05):
    return [(x0 + (i + 0.5) * s, y0 + (j + 0.5) * s) for i in range(round((x1 - x0) / s)) for j in range(round((y1 - y0) / s))]


def _seg(sid, name, *boxes):
    return {"id": sid, "name": name, "points": [p for b in boxes for p in _grid(*b)]}


def _plan(*segs, to_m=SAME):
    return {e["segment_id"]: e for e in rn.plan(list(segs), to_m, ROOMS, CELL)}


def test_one_robot_room_in_one_of_padspans_is_named_after_it():
    got = _plan(_seg("4", "Room 4", (3.8, -3.8, 5.8, 2.8)), _seg("7", "Room 7", (6.0, -2.4, 9.8, 3.0)))
    assert got["4"] == {"segment_id": "4", "robot_name": "Room 4", "room": "Kitchen", "case": "one", "rooms": ["Kitchen"],
                        "group": [], "wall": False, "merge": False, "merge_order": []}
    assert got["7"]["room"] == "Entry" and got["7"]["case"] == "one"


def test_a_robot_room_over_the_walls_edge_is_matched_by_its_floor_not_its_centre():
    """A robot room drawn a little past its walls (into the gap and 30 cm of the next room) is still the room most of
    its floor lies in; a sliver of the neighbour is not a room it covers."""
    got = _plan(_seg("4", "Room 4", (3.8, -3.8, 5.8, 2.8), (5.8, -2.4, 6.3, 2.8)))
    assert (got["4"]["case"], got["4"]["rooms"]) == ("one", ["Kitchen"])


def test_one_robot_room_over_two_of_padspans_is_split_along_the_wall_between_them():
    got = _plan(_seg("1", "Room 1", (8.0, -9.0, 9.8, -4.6)))       # the laundry and the pantry, one room on the robot
    assert got["1"]["case"] == "split" and got["1"]["rooms"] == ["Laundry", "Pantry"] and got["1"]["wall"] is True
    assert got["1"]["room"] == "Laundry"                          # the larger part's name, if not split
    (ax, ay), (bx, by) = rn.wall_between(ROOMS["Laundry"], ROOMS["Pantry"])
    # Down the middle of the 20 cm between the laundry's top edge (y -6.6) and the pantry's bottom one (y -6.4), from
    # past one end of that wall to past the other, so it crosses the robot's room.
    assert math.isclose(ay, -6.5, abs_tol=1e-9) and math.isclose(by, -6.5, abs_tol=1e-9)
    assert min(ax, bx) < 8.0 and max(ax, bx) > 9.8


def test_no_wall_between_two_rooms_is_said_and_never_guessed():
    assert rn.wall_between(ROOMS["Kitchen"], ROOMS["Garage"]) is None          # drawn far apart
    assert rn.wall_between(ROOMS["Laundry"], ROOMS["Laundry"]) is not None     # an edge on itself is a wall: same room
    got = _plan(_seg("9", "Room 9", (3.8, -3.8, 5.8, 2.8), (3.8, -16.0, 5.8, -9.6)))   # kitchen and garage, apart
    assert got["9"]["case"] == "split" and got["9"]["wall"] is False


def test_two_robot_rooms_in_one_of_padspans_are_several_largest_first_and_merged_only_when_they_touch():
    got = _plan(_seg("2", "Room 2", (0.6, -9.0, 3.0, -4.0)), _seg("3", "Room 3", (3.0, -9.0, 7.8, -4.0)))
    assert got["2"]["case"] == got["3"]["case"] == "several" and got["2"]["room"] == got["3"]["room"] == "Living Room"
    assert got["2"]["group"] == got["3"]["group"] == ["3", "2"] and got["2"]["merge"] is True
    apart = _plan(_seg("2", "Room 2", (0.6, -9.0, 1.6, -4.0)), _seg("3", "Room 3", (6.0, -9.0, 7.8, -4.0)))
    assert apart["2"]["case"] == "several" and apart["2"]["merge"] is False and apart["2"]["merge_order"] == []


def test_rooms_in_a_row_are_merged_each_with_one_it_touches_not_by_size():
    """Four robot rooms in a row in one of PadSpan's (largest at one end): merged by size, the second merge would be
    of two that do not touch, which a robot refuses without a word."""
    got = _plan(_seg("1", "Room 1", (0.6, -9.0, 3.0, -4.0)), _seg("2", "Room 2", (3.0, -9.0, 5.0, -4.0)),
                _seg("4", "Room 4", (5.0, -9.0, 6.2, -4.0)), _seg("3", "Room 3", (6.2, -9.0, 7.8, -4.0)))
    assert {e["case"] for e in got.values()} == {"several"} and got["1"]["group"] == ["1", "2", "3", "4"]
    order = got["1"]["merge_order"]
    assert got["1"]["merge"] is True and order == ["1", "2", "4", "3"]


def test_a_robot_room_in_none_of_padspans_keeps_its_name():
    got = _plan(_seg("5", "Deck", (-3.5, -3.0, 0.3, 6.0)))         # PadSpan's Upper Deck is drawn there: one
    assert got["5"]["room"] == "Upper Deck"
    got = _plan(_seg("6", "Room 6", (20.0, 20.0, 23.0, 23.0)), _seg("8", "Room 8", (8.0, -4.4, 9.8, -2.6)))
    assert (got["6"]["case"], got["6"]["room"], got["6"]["rooms"]) == ("none", "", [])
    assert got["8"]["room"] == "PowderRoom"                         # a small room wholly in it
    assert _plan(_seg("0", "Room 0"))["0"]["case"] == "none"       # no floor read for it


def test_the_match_goes_through_the_link():
    """The robot's own frame (millimetres, turned half round, as the owner's P10 is linked): the same answers."""
    to_m = HOUSE["fit"]["to_m"]
    a, b, c, d, e, f = to_m
    det = a * e - b * d
    inv = [e / det, -b / det, (b * f - c * e) / det, -d / det, a / det, (c * d - a * f) / det]
    mm = lambda seg: {**seg, "points": [(inv[0] * x + inv[1] * y + inv[2], inv[3] * x + inv[4] * y + inv[5])
                                         for x, y in seg["points"]]}
    got = _plan(mm(_seg("1", "Room 1", (8.0, -9.0, 9.8, -4.6))), mm(_seg("4", "Room 4", (3.8, -3.8, 5.8, 2.8))), to_m=to_m)
    assert (got["1"]["case"], got["1"]["rooms"], got["4"]["room"]) == ("split", ["Laundry", "Pantry"], "Kitchen")
