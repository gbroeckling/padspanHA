# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The room-connection graph (room_graph.py): its data, what it is derived from, the owner's edits kept, what a move is,
and the house's own test of it."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import room_graph as rg


def _sq(x0, y0, x1, y1, floor, **kw):
    return {"type": "poly", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "floor_id": floor, **kw}


# A ground floor with a hall, a kitchen, a living room and a double-height atrium; an upper floor with an office and a
# loft beside the atrium; a yard outside.
ROOMS = {
    "Hall": _sq(0, 0, 4, 4, "g"), "Kitchen": _sq(4, 0, 8, 4, "g"), "Living": _sq(0, 4, 8, 10, "g"),
    "Atrium": _sq(8, 0, 12, 10, "g"),
    "Office": _sq(0, 0, 4, 10, "u"), "Loft": _sq(4, 0, 8, 10, "u"),
    "Yard": _sq(-6, 0, 0, 10, "__outside__"),
}
FLOORS = {"g": {"elev": 0.0, "h": 2.5}, "u": {"elev": 2.6, "h": 2.5}, "__outside__": {"elev": 0.0}}
META = {"Atrium": {"height_m": 5.5}}
OPENINGS = {
    "door_00000001": {"kind": "door", "floor_id": "g", "a_m": [4, 1.5], "b_m": [4, 2.5]},          # Hall | Kitchen
    "doorway_00000002": {"kind": "doorway", "floor_id": "g", "a_m": [5, 4], "b_m": [6, 4]},       # Kitchen | Living
    "door_00000003": {"kind": "door", "floor_id": "g", "a_m": [0, 1], "b_m": [0, 2]},             # Hall | the yard
    "door_00000004": {"kind": "door", "floor_id": "g", "a_m": [5, 0], "b_m": [6, 0]},             # Kitchen | nothing drawn
    "win_00000005": {"kind": "window", "floor_id": "g", "a_m": [1, 10], "b_m": [2, 10]},
}
BARRIERS = [
    {"id": "bar_front", "name": "Front door", "floor_id": "g", "points_m": [[0, 6], [0, 7]], "material": "metal"},
    {"id": "bar_wall", "name": "Wall", "floor_id": "g", "points_m": [[4, 5], [4, 9]], "material": "brick"},
    {"id": "bar_open", "name": "Open edge — Loft", "floor_id": "u", "points_m": [[8, 2], [8, 8]], "material": "open"},
]
PIECES = {
    "fur_stairs01": {"floor_id": "g", "x_m": 2.0, "y_m": 8.0, "rotation": 0,
                     "recipe": {"kind": "stairs", "width_m": 1.0, "depth_m": 3.0, "params": {"shape": "straight", "to_floor": "u"}}},
    "fur_sofa": {"floor_id": "g", "x_m": 2.0, "y_m": 6.0, "recipe": {"kind": "sofa"}},
}
PASSAGES = [("g", [1, 4, 2, 4]),                 # Hall | Living, where the robovac drove
            ("g", [4, 1.6, 4, 2.4])]             # through the Hall's door: that door, once
SCANS = [{"floor_id": "g", "a_m": [8, 1], "b_m": [8, 2], "ref": "map1:0", "confirm": True}]
CROSS = [{"rooms": ("Living", "Atrium"), "floor_id": "g", "a": (7.8, 6), "b": (8.2, 6), "mid": (8, 6), "outing": o}
         for o in ("clean1", "clean1", "clean2")] \
    + [{"rooms": ("Hall", "Atrium"), "floor_id": "g", "a": (3.8, 1), "b": (8.2, 1), "mid": (6, 1), "outing": "clean1"}] * 2


def _house():
    return rg.House(ROOMS, FLOORS, META)


def _derived():
    return rg.derive(_house(), barriers=BARRIERS, openings=OPENINGS, pieces=PIECES, passages=PASSAGES,
                     scan_passages=SCANS, crossings=CROSS)


def _pairs(links):
    return {(lk["kind"], lk["source"], frozenset((lk["a"], lk["b"]))): lk for lk in links}


# ── derived from what is drawn ───────────────────────────────────────────────────────────────────────────────────────

def test_each_drawn_way_through_is_a_link_of_its_kind():
    got = _pairs(_derived())
    assert ("door", "drawn", frozenset(("Hall", "Kitchen"))) in got
    assert ("opening", "drawn", frozenset(("Kitchen", "Living"))) in got
    assert ("stairs", "drawn", frozenset(("Living", "Office"))) in got
    assert ("passage", "robovac", frozenset(("Hall", "Living"))) in got
    assert ("loft", "drawn", frozenset(("Loft", "Atrium"))) in got


def test_a_door_with_no_room_beyond_goes_outdoors():
    got = _pairs(_derived())
    yard = got[("exterior", "drawn", frozenset(("Hall", "Yard")))]
    assert yard["a"] == "Hall" and yard["b_floor"] == "__outside__"
    assert ("exterior", "drawn", frozenset(("Kitchen", rg.OUTSIDE))) in got
    # A map wall named a door is a door: the front door, out to the yard.
    assert got[("exterior", "drawn", frozenset(("Living", "Yard")))]["from"] == "wall:bar_front"


def test_an_inside_door_to_a_space_nobody_drew_is_not_outdoors():
    # Two rooms with an undrawn corridor between them: the door into the corridor is no way out, the one on the far wall is.
    rooms = {"A": _sq(0, 0, 4, 4, "g"), "B": _sq(6, 0, 10, 4, "g")}
    house = rg.House(rooms, {"g": {"elev": 0.0, "h": 2.5}})
    doors = {"door_00000010": {"kind": "door", "floor_id": "g", "a_m": [4, 1.5], "b_m": [4, 2.5]},
             "door_00000011": {"kind": "door", "floor_id": "g", "a_m": [0, 1.5], "b_m": [0, 2.5]}}
    links = rg.derive(house, openings=doors)
    assert [(lk["from"], lk["b"]) for lk in links] == [("opening:door_00000011", rg.OUTSIDE)]
    assert rg.derive(house, passages=[("g", [4, 1.5, 4, 2.5])]) == []                 # a robovac's way there neither


def test_a_window_a_plain_wall_and_a_sofa_are_no_way_through():
    links = _derived()
    assert not any(lk.get("from") in ("opening:win_00000005", "wall:bar_wall", "stairs:fur_sofa") for lk in links)


def test_stairs_join_the_room_at_the_foot_and_the_room_at_the_top():
    lk = next(lk for lk in _derived() if lk["kind"] == "stairs")
    assert (lk["a"], lk["a_floor"], lk["b"], lk["b_floor"]) == ("Living", "g", "Office", "u")
    assert rg.stairs([lk]) == [{"bottom": "Living", "bottom_floor": "g", "top": "Office", "top_floor": "u", "line_m": lk["line_m"]}]


@pytest.mark.parametrize("shape,turn", [("l", "left"), ("l", "right"), ("u", "left"), ("l2", "left"), ("l3", "right")])
def test_every_stair_shape_has_a_foot_and_a_top_on_its_footprint(shape, turn):
    p = {"x_m": 0.0, "y_m": 0.0, "rotation": 90, "recipe": {"width_m": 2.0, "depth_m": 2.0, "params": {"shape": shape, "turn": turn}}}
    foot, front, top, out, w = rg._stair_ends(p)
    for x, y in (foot, top):
        assert max(abs(x), abs(y)) <= 1.0 + 1e-9          # on the footprint's edge
    assert abs(front[0] ** 2 + front[1] ** 2 - 1) < 1e-9 and abs(out[0] ** 2 + out[1] ** 2 - 1) < 1e-9 and 0 < w <= 2


def test_a_few_steps_within_one_floor_join_two_rooms_of_it():
    pieces = {"fur_steps": {"floor_id": "g", "x_m": 4.0, "y_m": 2.0, "rotation": 270,
                            "recipe": {"kind": "stairs", "width_m": 1.0, "depth_m": 0.6, "params": {"shape": "straight", "to_floor": "g"}}}}
    lk = rg.derive(_house(), pieces=pieces)[0]
    assert lk["kind"] == "stairs" and lk["a_floor"] == lk["b_floor"] == "g" and {lk["a"], lk["b"]} == {"Hall", "Kitchen"}


def test_a_robovac_passage_through_a_drawn_door_is_that_door():
    links = _derived()
    assert sum(1 for lk in links if {lk["a"], lk["b"]} == {"Hall", "Kitchen"}) == 1


def test_a_scan_passage_it_was_unsure_of_is_off_until_the_owner_says():
    lk = _pairs(_derived())[("opening", "scan", frozenset(("Kitchen", "Atrium")))]
    assert lk["enabled"] is False


def test_the_robovac_crossing_often_with_nothing_else_there_is_a_passage():
    got = _pairs(_derived())
    assert ("passage", "robovac", frozenset(("Living", "Atrium"))) in got
    assert not any(k[2] == frozenset(("Hall", "Atrium")) for k in got)            # twice is not enough


def _cross(n, mid, cleans):
    return [{"rooms": ("Living", "Atrium"), "floor_id": "g", "a": (mid[0] - 0.2, mid[1]), "b": (mid[0] + 0.2, mid[1]),
             "mid": mid, "outing": cleans[i % len(cleans)]} for i in range(n)]


def test_a_robovac_way_is_one_place_crossed_in_more_than_one_clean():
    house = _house()
    passages = lambda cs: [lk for lk in rg.derive(house, crossings=cs) if lk["kind"] == "passage"]   # noqa: E731
    assert passages(_cross(6, (8, 6), ["clean1"])) == []                          # one clean's back and forth
    # Three crossings, but each a metre and more from the next: three places once each, no way.
    assert passages(_cross(1, (8, 5), ["c1"]) + _cross(1, (8, 6.5), ["c2"]) + _cross(1, (8, 8), ["c3"])) == []
    one = passages(_cross(2, (8, 5), ["c1"]) + _cross(1, (8, 5.3), ["c2"]) + _cross(2, (8, 8.5), ["c3"]))
    assert len(one) == 1 and round(rg._mid(one[0])[1]) == 5                       # the place crossed in two cleans
    # Crossings all along a boundary (vacuum_findings' open space): one way.
    assert len(passages(_cross(3, (8, 5), ["c1", "c2"]) + _cross(3, (8, 8.5), ["c3", "c4"]))) == 1
    # An unsure scan passage there (off) is no way yet: the robovac's still counts. One turned on is that way.
    unsure = [{"floor_id": "g", "a_m": [8, 6.5], "b_m": [8, 7.5], "ref": "m:0", "confirm": True}]
    assert len([lk for lk in rg.derive(house, scan_passages=unsure, crossings=_cross(3, (8, 5), ["c1", "c2"]))
                if lk["source"] == "robovac"]) == 1
    sure = [{**unsure[0], "confirm": False}]
    assert not [lk for lk in rg.derive(house, scan_passages=sure, crossings=_cross(3, (8, 5), ["c1", "c2"]))
                if lk["source"] == "robovac"]


def test_a_robovac_way_the_owner_turned_off_stays_off_as_its_crossings_grow():
    # A north-south boundary (x = 8): the way's line is centred on the crossings' mean whatever their order, and the
    # owner's "off" holds as one doorway's crossings grow into an open space and on.
    house = _house()

    def refresh(view, cs):
        return rg.merge(view, rg.derive(house, crossings=cs))[0]
    first = _cross(3, (8, 5), ["c1", "c2"])
    view = refresh(None, first)
    lk = next(x for x in view["links"] if x["source"] == "robovac")
    assert rg._mid(lk) == pytest.approx((8, 5)) and lk["line_m"][0][0] == lk["line_m"][1][0] == 8   # along the wall
    view, _ = rg.edit(view, {"do": "set", "id": lk["id"], "enabled": False}, {})
    six = first + _cross(3, (8, 7.5), ["c3", "c4"])
    ten = six + _cross(2, (8, 6), ["c5"]) + _cross(2, (8, 9), ["c6"])
    for cs in (six, ten, ten[::-1]):
        view = refresh(view, cs)
        assert [(x["id"], x["enabled"]) for x in view["links"] if x["source"] == "robovac"] == [(lk["id"], False)]
    # Not turned off: an open space keeps one id however many crossings it has, in whatever order they come.
    ids = {x["id"] for cs in (six, ten, ten[::-1]) for x in refresh(None, cs)["links"] if x["source"] == "robovac"}
    assert len(ids) == 1


def test_an_open_space_he_turned_off_that_splits_into_doorways_stays_off():
    house = _house()

    def refresh(view, cs):
        return rg.merge(view, rg.derive(house, crossings=cs))[0]
    view = refresh(None, _cross(3, (8, 5), ["c1", "c2"]) + _cross(3, (8, 7.5), ["c3", "c4"]))   # an open space
    space = next(x for x in view["links"] if x["source"] == "robovac")
    view, _ = rg.edit(view, {"do": "set", "id": space["id"], "enabled": False}, {})
    view = refresh(view, _cross(3, (8, 5), ["c1", "c2"]) + _cross(3, (8, 6.5), ["c3", "c4"]))   # two doorways now
    robo = [x for x in view["links"] if x["source"] == "robovac"]
    assert len(robo) == 2 and all(x["enabled"] is False and x["edited"] is True for x in robo)
    assert space["id"] in {x["id"] for x in robo}
    assert len([x for x in refresh(None, _cross(3, (8, 5), ["c1", "c2"]) + _cross(3, (8, 6.5), ["c3", "c4"]))["links"]
                if x["source"] == "robovac" and x["enabled"]]) == 2                  # not his: both on, as derived


def test_the_signature_tells_the_robovacs_own_links_apart():
    lk = {"a": "Hall", "b": "Living", "kind": "passage", "a_floor": "g", "b_floor": "g", "source": "drawn"}
    assert rg.signature([lk]) != rg.signature([{**lk, "source": "robovac"}])
    assert rg.signature([lk]) == rg.signature([{**lk, "source": "scan"}])


def test_the_robovacs_spots_never_judge_the_robovacs_own_ways():
    links = rg.merge(None, _derived())[0]["links"]
    mine = [lk for lk in links if lk["source"] == "robovac"]
    assert {lk["from"].split(":")[0] for lk in mine} == {"robovac", "crossing"}       # its map's and its tracks'
    assert rg.judged(links, "own") == links and rg.judged(links, None) == links
    assert rg.judged(links, "robot") == [lk for lk in links if lk["source"] != "robovac"]


def test_a_loft_is_worked_out_from_heights_where_no_edge_is_drawn():
    links = rg.derive(_house())                       # nothing drawn: outlines and heights alone
    lofts = [lk for lk in links if lk["kind"] == "loft"]
    assert [(lk["a"], lk["b"], lk["source"]) for lk in lofts] == [("Loft", "Atrium", "derived")]


def test_a_sunk_room_beside_a_lower_floor_is_no_loft():
    # A garage sunk half a metre beside a basement room of full height: the basement's ceiling is above the garage's
    # floor, but not above the floor's own slab. No loft.
    rooms = {"Garage": _sq(0, 0, 4, 4, "g"), "Suite": _sq(4, 0, 8, 4, "b")}
    house = rg.House(rooms, {"b": {"elev": 0.0, "h": 3.0}, "g": {"elev": 3.0, "h": 2.5}}, {"Garage": {"floor_raise_m": -0.55}})
    assert rg.derive(house) == []


def test_derived_ids_are_the_same_every_time():
    assert [lk["id"] for lk in _derived()] == [lk["id"] for lk in _derived()]


# ── stored, cleaned, and the owner's edits kept ─────────────────────────────────────────────────────────────────────

def test_a_house_with_nothing_stored_has_no_links():
    assert rg.clean(None) == {"version": 1, "links": []}
    assert rg.clean({"links": [{"a": "A", "b": "A", "kind": "door", "source": "drawn"},
                               {"a": "A", "b": "B", "kind": "teleporter", "source": "drawn"},
                               {"a": "A", "b": "B", "kind": "door", "source": "magic"}, "junk"]})["links"] == []


def test_a_stored_link_keeps_its_keys_and_loses_others():
    lk = rg.clean({"links": [{"id": "rc_0123456789", "a": "A", "b": "B", "a_floor": "g", "b_floor": "g", "kind": "divider",
                              "source": "owner", "enabled": True, "line_m": [[0, 0], [1, 0]], "width_m": 1.0,
                              "secret": "x"}]})["links"][0]
    assert set(lk) == {"id", "a", "b", "a_floor", "b_floor", "kind", "source", "enabled", "line_m", "width_m"}


def test_merge_adds_what_is_derived_and_keeps_the_owners():
    mine = {"id": "rc_mine000000", "a": "Hall", "b": "Atrium", "a_floor": "g", "b_floor": "g", "kind": "door",
            "source": "owner", "enabled": True}
    view, changed = rg.merge({"version": 1, "links": [mine]}, _derived())
    assert changed and mine in view["links"] and len(view["links"]) == len(_derived()) + 1
    again, changed2 = rg.merge(view, _derived())
    assert not changed2 and again == view


def test_merge_never_changes_a_link_the_owner_edited():
    view, _ = rg.merge(None, _derived())
    door = next(lk for lk in view["links"] if lk["kind"] == "door" and {lk["a"], lk["b"]} == {"Hall", "Kitchen"})
    view, err = rg.edit(view, {"do": "set", "id": door["id"], "kind": "divider"}, {"Hall": "g", "Kitchen": "g"})
    assert err is None
    moved = copy.deepcopy(OPENINGS)
    del moved["door_00000001"]                                        # the door is no longer drawn
    after, _ = rg.merge(view, rg.derive(_house(), openings=moved))
    kept = next(lk for lk in after["links"] if lk["id"] == door["id"])
    assert kept["kind"] == "divider" and kept["edited"] is True


def test_a_derived_link_no_longer_derived_goes():
    view, _ = rg.merge(None, _derived())
    after, changed = rg.merge(view, [])
    assert changed and after["links"] == []


def test_a_passage_read_again_a_little_way_off_keeps_its_id():
    a = rg.derive(_house(), passages=[("g", [1, 4, 2, 4])])
    b = rg.derive(_house(), passages=[("g", [1.3, 4.02, 2.3, 4.02])])
    view, _ = rg.merge(None, a)
    view, _ = rg.edit(view, {"do": "set", "id": a[0]["id"], "enabled": False}, {})
    after, _ = rg.merge(view, b)
    ways = [lk for lk in after["links"] if lk["kind"] == "passage"]
    assert [lk["id"] for lk in ways] == [a[0]["id"]] and ways[0]["enabled"] is False


def test_a_loft_the_owner_edited_stays_one_after_a_rename():
    view, _ = rg.merge(None, rg.derive(_house()))
    loft = view["links"][0]
    view, _ = rg.edit(view, {"do": "set", "id": loft["id"], "enabled": False}, {})
    rg.rename(view, "Loft", "Gallery")
    rooms = {("Gallery" if k == "Loft" else k): v for k, v in ROOMS.items()}
    after, _ = rg.merge(view, rg.derive(rg.House(rooms, FLOORS, META)))
    assert [(lk["a"], lk["enabled"]) for lk in after["links"]] == [("Gallery", False)]


def test_the_owners_edits():
    rooms = {"Hall": "g", "Kitchen": "g", "Living": "g", "Office": "u"}
    view, err = rg.edit(None, {"do": "add", "a": "Kitchen", "b": "Living", "kind": "divider"}, rooms)
    assert err is None and view["links"][0]["source"] == "owner" and view["links"][0]["kind"] == "divider"
    assert rg.edit(view, {"do": "add", "a": "Kitchen", "b": "Living", "kind": "divider"}, rooms)[1] == "exists"
    assert rg.edit(view, {"do": "add", "a": "Kitchen", "b": "Nowhere", "kind": "door"}, rooms)[1] == "bad_room"
    assert rg.edit(view, {"do": "add", "a": "Hall", "b": rg.OUTSIDE, "kind": "door"}, rooms)[1] == "bad_room"
    assert rg.edit(view, {"do": "add", "a": "Hall", "b": rg.OUTSIDE, "kind": "exterior"}, rooms)[1] is None
    assert rg.edit(view, {"do": "set", "id": "rc_nope", "enabled": False}, rooms)[1] == "not_found"
    gone, err = rg.edit(view, {"do": "remove", "id": view["links"][0]["id"]}, rooms)
    assert err is None and gone["links"] == []
    derived, _ = rg.merge(None, _derived())
    off, _ = rg.edit(derived, {"do": "remove", "id": derived["links"][0]["id"]}, rooms)
    assert off["links"][0]["enabled"] is False and off["links"][0]["edited"] is True      # kept, turned off
    back, _ = rg.edit(off, {"do": "reset", "id": derived["links"][0]["id"]}, rooms)
    assert "edited" not in back["links"][0]


def test_the_owners_links_come_first_wherever_the_cap_cuts():
    many = [{"id": f"rc_d{i:07d}", "a": f"R{i}", "b": f"R{i + 1}", "kind": "door", "source": "drawn"} for i in range(rg.MAX_LINKS)]
    his = {"id": "rc_owner0001", "a": "X", "b": "Y", "kind": "door", "source": "owner"}
    assert his["id"] in {lk["id"] for lk in rg.clean({"links": many + [his]})["links"]}
    kept, _ = rg.merge({"links": [his]}, many)
    assert len(kept["links"]) == rg.MAX_LINKS and kept["links"][0]["id"] == his["id"]
    full, _ = rg.merge(None, many)
    added, err = rg.edit(full, {"do": "add", "a": "R1", "b": "R5", "kind": "door"}, {f"R{i}": "g" for i in range(9)})
    assert err is None and rg.merge(added, many)[0]["links"][0]["source"] == "owner"


def test_merge_matches_every_exact_id_before_a_near_one():
    # Two robovac passages between the same rooms 0.8 m apart; the first read again 0.4 m on (a new id), as near the
    # second as its own: the second, read again as it was, keeps its id, and the moved one takes the first's.
    p1 = rg._link("passage", "Hall", "Living", "g", "g", "robovac", "robovac:g:3:8", [[1, 4], [2, 4]])
    p2 = rg._link("passage", "Hall", "Living", "g", "g", "robovac", "robovac:g:5:8", [[1.8, 4], [2.8, 4]])
    moved = rg._link("passage", "Hall", "Living", "g", "g", "robovac", "robovac:g:4:8", [[1.4, 4], [2.4, 4]])
    got, _ = rg.merge({"links": [p2, p1]}, [moved, p2])
    assert {lk["id"]: rg._mid(lk)[0] for lk in got["links"]} == {p1["id"]: 1.9, p2["id"]: 2.3}


def test_a_set_that_changes_nothing_leaves_a_derived_link_derived():
    view, _ = rg.merge(None, _derived())
    door = next(lk for lk in view["links"] if {lk["a"], lk["b"]} == {"Hall", "Kitchen"})
    for op in ({}, {"enabled": True}, {"kind": "door"}):
        same, err = rg.edit(view, {"do": "set", "id": door["id"], **op}, {})
        assert err is None and "edited" not in next(lk for lk in same["links"] if lk["id"] == door["id"])


def test_stairs_he_adds_go_bottom_to_top_and_a_few_steps_are_no_floor_change():
    rooms, elev = {"Hall": "g", "Office": "u"}, {"g": 0.0, "u": 2.6}
    view, _ = rg.edit(None, {"do": "add", "a": "Office", "b": "Hall", "kind": "stairs"}, rooms, elev)
    lk = view["links"][0]
    assert (lk["a"], lk["a_floor"], lk["b"], lk["b_floor"]) == ("Hall", "g", "Office", "u")
    assert rg.stairs(view["links"])[0]["bottom"] == "Hall"
    steps = {"id": "rc_steps", "a": "Hall", "b": "Living", "a_floor": "g", "b_floor": "g", "kind": "stairs", "source": "drawn"}
    assert rg.stairs([steps]) == [] and _graph([steps]).level("Hall", "Living") == "near"


def test_a_newer_padspans_value_is_read_and_never_taken_for_this_ones():
    assert rg.newer({"version": rg.VERSION + 1, "links": []}) and not rg.newer({"version": rg.VERSION})
    assert not rg.newer(None) and not rg.newer({"version": True}) and not rg.newer({"version": "9"})


def test_a_rename_and_a_removed_room():
    view, _ = rg.merge(None, _derived())
    n = rg.rename(view, "Hall", "Foyer")
    assert n >= 3 and not any("Hall" in (lk["a"], lk["b"]) for lk in view["links"])
    assert rg.drop_room(view, "Foyer") and not any("Foyer" in (lk["a"], lk["b"]) for lk in view["links"])
    assert rg.drop_room(None, "x") is False


# ── what a move is ──────────────────────────────────────────────────────────────────────────────────────────────────

def _graph(links=None):
    return rg.Graph(rg.merge(None, _derived() if links is None else links)[0]["links"], rg.centres(ROOMS), ROOMS)


def test_levels():
    g = _graph()
    assert g.level("Hall", "Kitchen") == "near"                 # a door
    assert g.level("Hall", "Living") == "near"                  # the robovac drove through
    assert g.level("Hall", "Atrium") == "far"                   # through the living room at least
    assert g.level("Kitchen", "Atrium") is None                 # drawn touching, no way known: may well be open
    assert g.level("Loft", "Atrium") == "see"                   # seen into, never walked
    assert g.level("Living", "Office") is None                  # the stairs: a floor change is the floor rules' to judge
    assert g.level("Office", "Hall") is None                    # another floor, no stairs between: as before
    assert g.level("Hall", "Hall") is None and g.level(None, "Hall") is None
    assert g.hops("Hall", "Atrium") == 2 and g.hops("Office", "Kitchen") == 2 and g.hops("Office", "Loft") is None


def test_stairs_beside_a_loft_never_make_it_a_walk():
    # A loft link and stairs between the same two rooms on two floors: still only "see", never "near".
    links = [{"id": "rc_l", "a": "Loft", "b": "Atrium", "a_floor": "u", "b_floor": "g", "kind": "loft", "source": "drawn"},
             {"id": "rc_s", "a": "Atrium", "b": "Loft", "a_floor": "g", "b_floor": "u", "kind": "stairs", "source": "owner"}]
    g = _graph(links)
    assert g.level("Loft", "Atrium") == "see" and g.level("Atrium", "Loft") == "see"
    assert _graph(links[1:]).level("Atrium", "Loft") is None                       # stairs alone: the floor's rules


def test_a_rooms_floor_is_where_it_is_drawn_now():
    # A link stored while the office was on the ground floor; it has moved up since: no longer a walk on one floor.
    links = [{"id": "rc_o", "a": "Kitchen", "b": "Office", "a_floor": "g", "b_floor": "g", "kind": "door", "source": "owner"}]
    assert rg.Graph(links).level("Kitchen", "Office") == "near"                    # the link's own floors
    assert _graph(links).level("Kitchen", "Office") is None                        # the plan's: another floor
    assert "Office" not in _graph(links).known


def test_a_room_with_no_link_on_its_floor_is_as_before():
    g = _graph([lk for lk in _derived() if "Atrium" not in (lk["a"], lk["b"])])
    assert g.level("Hall", "Atrium") is None


def test_an_open_plan_divider_is_near_with_a_wider_band():
    view, _ = rg.edit(None, {"do": "add", "a": "Kitchen", "b": "Living", "kind": "divider"}, {"Kitchen": "g", "Living": "g"})
    assert rg.Graph(view["links"]).level("Kitchen", "Living") == "divider"
    both = view["links"] + [lk for lk in _derived() if lk["kind"] == "opening" and lk["source"] == "drawn"]
    assert rg.Graph(both).level("Kitchen", "Living") == "near"   # a real opening there too


def test_a_link_turned_off_counts_for_nothing():
    view, _ = rg.merge(None, _derived())
    door = next(lk for lk in view["links"] if {lk["a"], lk["b"]} == {"Hall", "Kitchen"})
    view, _ = rg.edit(view, {"do": "set", "id": door["id"], "enabled": False}, {})
    assert rg.Graph(view["links"], geometry=ROOMS).level("Hall", "Kitchen") is None     # as with none: they touch
    assert rg.signature(view["links"]) != rg.signature(rg.merge(None, _derived())[0]["links"])


def test_faster_than_a_person_runs_is_no_walk():
    g = _graph()
    assert g.path_m("Hall", "Kitchen") == pytest.approx(4.0)
    assert rg.too_fast(30.0, 5.0) and not rg.too_fast(30.0, 6.0) and not rg.too_fast(None, 0.1)
    assert g.level("Hall", "Kitchen", seconds=0.5) == "see"
    assert g.level("Hall", "Kitchen", seconds=10.0) == "near"


# ── the house's own test ────────────────────────────────────────────────────────────────────────────────────────────

def test_replay_takes_a_move_as_the_live_vote_does():
    """A plain room is a spot whose solved position is in the room it votes for: live, a far move then needs only the
    majority (presence_rules.votes_needed), one spot. A spot given as (the room it votes for, the room its solved
    position is in) whose solved position is elsewhere, or in no room, makes a far move wait for the whole window: a
    second spot. Near moves take the majority either way."""
    lvl = {("A", "B"): "near", ("A", "C"): "far", ("A", "D"): "see"}.get

    def level(a, b):
        return lvl((a, b), "near")
    assert rg.replay(["A", "B"], level) == ["A", "B"]
    assert rg.replay(["A", "C", "A"], level) == ["A", "C", "A"]
    assert rg.replay(["A", "D", "D"], level) == ["A", "D", "D"]
    assert rg.replay(["", "A", "", "C", "C"], lambda a, b: "far") == ["", "A", "A", "C", "C"]
    # The solved position in no room, or in another room: the far move waits a spot, the near one does not.
    for solved in ("", "A", "B"):
        assert rg.replay(["A", ("C", solved), "A"], level) == ["A", "A", "A"]
        assert rg.replay(["A", ("C", solved), ("C", solved)], level) == ["A", "A", "C"]
        assert rg.replay(["A", ("D", solved), ("D", solved)], level) == ["A", "A", "D"]
        assert rg.replay(["A", ("B", solved)], level) == ["A", "B"]
    # A floor change in its first minute asks one vote more than the majority, so the whole window: a second spot.
    # Later it is the far rule's, the majority. With a window of one vote there is nothing more to ask.
    def floors(a, b):
        return False, True
    assert rg.replay(["A", "C", "C"], level, times=[0.0, 10.0, 20.0], crossing=floors) == ["A", "A", "C"]
    assert rg.replay(["A", "C", "A"], level, times=[0.0, 70.0, 80.0], crossing=floors) == ["A", "C", "C"]
    assert rg.replay(["A", "C"], level, vote=(1, 1), times=[0.0, 10.0], crossing=floors) == ["A", "C"]


def test_the_houses_test_and_the_live_vote_ask_one_rule_for_the_votes_a_move_needs():
    """One function says how many votes a move needs, for the live vote and for the replay, so they cannot drift: many
    random moves, the solved position in the new room, in the room shown, in a third room or in none, each taken by
    the replay at the spot that function's answer gives (one spot carries a window's majority, two in a row the whole
    window). And neither keeps a table of steps of its own; each names a poll's room by the same functions."""
    import inspect
    import random

    from custom_components.padspan_ha import presence_coordinator as pc
    from custom_components.padspan_ha import presence_rules as pr
    assert pc.votes_needed is pr.votes_needed and rg.votes_needed is pr.votes_needed
    live, test = inspect.getsource(pc.PresenceCoordinator._smooth_room), inspect.getsource(rg.judge)
    assert "votes_needed(" in live and "votes_needed(" in inspect.getsource(rg.replay) and not hasattr(rg, "NEED")
    for fn in ("spatial_margin(", "room_scores(", "scored_room(", "fingerprint_room("):
        assert fn in live and fn in test, fn
    rnd = random.Random(20261224)
    agreed = {True: 0, False: 0}
    for _ in range(4000):
        delay, poll = rnd.choice((0.0, 10.0, 20.0, 40.0, 90.0, 300.0)), rnd.choice((1.0, 5.0, 10.0, 30.0))
        vote = pr.vote_size(delay, poll)
        level = rnd.choice(rg.LEVELS)
        outdoor, floor_change = rnd.random() < 0.2, rnd.random() < 0.3
        dwell = rnd.choice((5.0, 29.0, 31.0, 59.0, 61.0, 119.0, 121.0, 600.0))
        solved = rnd.choice(("B", "", "A", "C"))
        need = pr.votes_needed(*vote, far=level in rg.FAR, outdoor=outdoor, floor_change=floor_change, dwell_s=dwell,
                               solved_agrees=solved == "B")
        agreed[solved == "B"] += 1
        spots = 1 if need <= vote[1] else 2
        got = rg.replay(["A", ("B", solved), ("B", solved)], lambda a, b, lv=level: lv, vote=vote,
                        times=[0.0, dwell, dwell + 1.0], crossing=lambda a, b, c=(outdoor, floor_change): c)
        assert got.index("B") == spots, (vote, level, outdoor, floor_change, dwell, solved, need)
    assert min(agreed.values()) > 500


def test_the_graph_wins_where_the_solved_position_is_right_and_loses_where_it_is_wrong():
    """Built from the rule: live, the graph changes a move only when the solved position is not in the room the vote
    goes to. The Atrium is near the Kitchen by the 8 m rule and far by the graph. A spot whose vote says the Atrium
    while its solved position is in the Kitchen: where the phone is in the Kitchen (the solved position right), the
    graph holds it there and wins; where the phone is in the Atrium (the solved position wrong), the graph holds it
    back and loses. Where the solved position agrees with the vote, neither."""
    def old(a, b):
        return "near"

    def new(a, b):
        return "far" if {a, b} == {"Kitchen", "Atrium"} else "near"

    def sitting(true, spots):
        return [[(t, sp, 60.0 * i) for i, (t, sp) in enumerate(zip(true, spots))]]
    pulled = ("Atrium", "Kitchen")
    right = rg.compare(sitting(["Kitchen"] * 5, ["Kitchen", pulled, "Kitchen", pulled, "Kitchen"]), old, new)
    assert (right["won"], right["lost"]) == (2, 0)
    wrong = rg.compare(sitting(["Kitchen", "Atrium", "Atrium", "Atrium"], ["Kitchen", pulled, pulled, pulled]), old, new)
    assert (wrong["won"], wrong["lost"]) == (0, 1)
    agrees = rg.compare(sitting(["Kitchen"] * 5, ["Kitchen", "Atrium", "Kitchen", "Atrium", "Kitchen"]), old, new)
    assert agrees["won"] == agrees["lost"] == 0


def test_votes_needed_is_the_live_vote_as_it_was():
    """The live vote's steps moved into presence_rules.votes_needed unchanged: every case against the gate as it read
    before (presence_coordinator._smooth_room's _gate, v0.38.372)."""
    import random

    from custom_components.padspan_ha import presence_rules as pr

    def before(votes, thr, distant, outdoor, cross_floor, dwell, agrees):
        if outdoor:
            return votes if not agrees else thr
        if cross_floor and dwell < 60.0:
            return votes if not agrees else min(votes, thr + 1)
        if dwell < 30.0 or distant:
            return votes if not agrees else thr
        if cross_floor and dwell < 120.0:
            return min(votes, thr + 1)
        return thr
    rnd = random.Random(7)
    for _ in range(20000):
        window = rnd.randint(1, 60)
        votes, thr = rnd.randint(1, window), window // 2 + 1
        args = (rnd.random() < 0.5, rnd.random() < 0.2, rnd.random() < 0.3, rnd.uniform(0.0, 200.0), rnd.random() < 0.5)
        assert pr.votes_needed(votes, thr, far=args[0], outdoor=args[1], floor_change=args[2], dwell_s=args[3],
                               solved_agrees=args[4]) == before(votes, thr, *args)
    assert pr.vote_size(40.0, 5.0) == (8, 5) and pr.vote_size(0.0, 5.0) == (1, 1) and pr.vote_size(30.0, 10.0) == (3, 2)


def _spots(n, true_rooms, guesses, who="phone"):
    """n spots of one sender a minute apart. A guess is the room the solver placed the spot in (its loudest receiver's
    room too), or (the solver's room, "" none, and its loudest receiver's room)."""
    return [{"id": f"p{i}", "device_id": who, "collected_at": f"2026-12-01T10:{i:02d}:00+00:00", "x_m": 1, "y_m": 1}
            for i in range(n)], [(f"p{i}", t, g) for i, (t, g) in enumerate(zip(true_rooms, guesses))]


# The atrium a metre off the kitchen and the living room: no wall shared, and its middle still under 8 m from the
# kitchen's (near by the old rule).
APART = {**ROOMS, "Atrium": _sq(9, 0, 12, 10, "g")}


def _live(geometry, **kw):
    """One receiver in each room (rx_<room>), on its room's floor."""
    return rg.LivePoll(source_area={f"rx_{r}": r for r in geometry},
                       source_floor={f"rx_{r}": g["floor_id"] for r, g in geometry.items()}, **kw)


def _judge(monkeypatch, own, robot=(), links=None, geometry=APART, outdoor=None, live=None):
    from custom_components.padspan_ha import fabric_judge as fj

    pts = [p for p, _r in own] + [p for p, _r in robot]
    rows = [("own", r) for _p, rs in own for r in rs] + [("robot", r) for _p, rs in robot for r in rs]

    def fake(points, site, room_at, *, each, **kw):
        for name, (pid, true, guess) in rows:
            solved, heard = guess if isinstance(guess, tuple) else (guess, guess)
            # Heard loudest by its room's receiver, by 40 dB: room scoring's room past any margin.
            rx = {f"rx_{r}": -50.0 if r == heard else -90.0 for r in geometry}
            each(name, {"ids": [pid], "sender": "x", "rx": rx, "x_m": 1, "y_m": 1, "floor_id": "g"}, true, "g",
                 (0, 0) if solved else None, solved)
    monkeypatch.setattr(fj, "judge", fake)
    site = SimpleNamespace(positions={})
    return rg.judge([p for ps in pts for p in ps], site, geometry, links if links is not None else rg.merge(None, _derived())[0]["links"], kind="lines",
                    outdoor=outdoor, live=live if live is not None else _live(geometry))


NO_ROOM_ATRIUM = ("", "Atrium")      # the solved position in no room (between rooms), the Atrium's receiver loudest


def test_judge_uses_the_graph_where_it_is_clearly_better(monkeypatch):
    # The phone sits in the kitchen; one spot in two its solved position is in no room and the Atrium's receiver is the
    # loudest (5 m off: near by the 8 m rule, two rooms away by the graph). Live, that poll votes by room scoring, the
    # solved position not agreeing: the old rule follows it to the Atrium, the graph holds the kitchen.
    true = ["Kitchen"] * 30
    guesses = ["Kitchen", NO_ROOM_ATRIUM] * 15
    res = _judge(monkeypatch, [_spots(30, true, guesses)])
    assert res["why"] == "better" and res["use"] is True and res["by"] == "own"
    assert res["after"] > res["before"] and res["won"] > res["lost"] and res["changes_after"] < res["changes_before"]
    assert res["sig"] == rg.signature(rg.merge(None, _derived())[0]["links"])


def test_judge_keeps_the_old_rule_where_the_graph_only_slows_real_moves(monkeypatch):
    # The phone really goes kitchen → atrium and stays, its solved position in no room: the graph makes it wait a spot,
    # and wins nothing.
    true = ["Kitchen"] * 2 + ["Atrium"] * 3 + ["Kitchen"] * 2 + ["Atrium"] * 3
    guesses = [("", r) for r in true]
    res = _judge(monkeypatch, [_spots(10, true, guesses), _spots(10, true, guesses, "tag")])
    assert res["why"] == "kept" and res["use"] is False and res["lost"] > 0


def test_judge_credits_the_graph_with_nothing_where_the_solved_position_agrees(monkeypatch):
    # The same sittings, every spot's solved position in the room it votes for: live a far move then takes the usual
    # votes with the graph as without it, so the graph neither wins nor loses (the week review's B8: the replay had
    # held such moves a spot and called the graph better on wins that never happen live).
    true = ["Kitchen"] * 30
    res = _judge(monkeypatch, [_spots(30, true, ["Kitchen", "Atrium"] * 15)])
    assert res["by"] == "own" and res["why"] == "kept" and res["use"] is False
    assert res["won"] == res["lost"] == 0 and res["after"] == res["before"] and res["changes_after"] == res["changes_before"]
    moving = ["Kitchen"] * 2 + ["Atrium"] * 3 + ["Kitchen"] * 2 + ["Atrium"] * 3
    res = _judge(monkeypatch, [_spots(10, moving, moving), _spots(10, moving, moving, "tag")])
    assert res["won"] == res["lost"] == 0


def test_judge_gives_no_vote_where_live_asks_what_cannot_be_had(monkeypatch):
    """The random forest (trained on the spot itself) and adaptive learning's loss between floors as learned then
    cannot be worked out for a test spot: where live would ask them, the spot gives no vote, as before, and the graph
    is credited with nothing there."""
    spots = [_spots(30, ["Kitchen"] * 30, ["Kitchen", NO_ROOM_ATRIUM] * 15)]
    assert _judge(monkeypatch, spots, live=_live(APART, fingerprints=True, forest=True))["won"] == 0
    # A receiver placed on another floor than its room's, with the learned loss on: not had. Without one: as live.
    odd = _live(APART, floor_loss=True)
    odd.source_floor["rx_Atrium"] = "u"
    assert _judge(monkeypatch, spots, live=odd)["won"] == 0
    assert _judge(monkeypatch, spots, live=_live(APART, floor_loss=True))["won"] > 0
    # Nothing known of the receivers: a spot in no room gives no vote, the test as it was before it read polls.
    assert _judge(monkeypatch, spots, live=rg.LivePoll())["won"] == 0


def test_judge_takes_a_move_into_or_out_of_the_outdoors_as_the_vote_does(monkeypatch):
    # A deck of the house (positioning_outdoor_rooms) 4 m off the hall, no wall shared, its door to the living room; the
    # phone sits in the hall and one spot in two its solved position is in no room and the deck's receiver loudest.
    # The vote's outdoor rule takes that move before the graph is asked (every vote): the graph is credited with
    # nothing there.
    geometry = {"Hall": _sq(0, 0, 4, 4, "g"), "Deck": _sq(-3, 0, -1, 4, "g"), "Living": _sq(-3, 4, 4, 10, "g")}
    links = [rg._link("door", "Hall", "Living", "g", "g", "owner", "o1"), rg._link("door", "Deck", "Living", "g", "g", "owner", "o2")]
    spots = [_spots(30, ["Hall"] * 30, ["Hall", ("", "Deck")] * 15)]
    plain = _judge(monkeypatch, spots, links=links, geometry=geometry)
    assert plain["use"] is True and (plain["won"], plain["lost"]) == (15, 0)          # the deck taken for a room
    res = _judge(monkeypatch, spots, links=links, geometry=geometry, outdoor=frozenset({"Deck"}))
    assert res["use"] is False and res["won"] == res["lost"] == 0 and res["before"] == res["after"] == res["moves"] == 29
    # A room on an Outside floor is outdoors always: another floor, far by both rules as it was.
    yard = {**geometry, "Deck": _sq(-3, 0, -1, 4, "__outside__")}
    assert _judge(monkeypatch, spots, links=links, geometry=yard)["won"] == 0


def test_clearly_better_is_an_exact_sign_test():
    assert not rg._clear(4, 0) and not rg._clear(5, 0) and rg._clear(6, 0)        # 1 in 16, 1 in 32, 1 in 64
    assert not rg._clear(7, 3) and rg._clear(15, 3) and not rg._clear(3, 3) and not rg._clear(0, 0)
    assert rg.ODDS == 0.025


def test_judge_four_won_none_lost_is_not_enough(monkeypatch):
    true = ["Kitchen"] * 12
    guesses = ["Kitchen", "Kitchen", NO_ROOM_ATRIUM] * 4                           # four spots only the graph gets
    res = _judge(monkeypatch, [_spots(12, true, guesses)])
    assert (res["won"], res["lost"]) == (4, 0) and res["why"] == "kept" and res["use"] is False


def test_the_robovacs_spots_are_judged_without_the_links_of_its_own_tracks(monkeypatch):
    # The atrium is known on its floor only through the robovac's crossings: its own spots cannot judge that link.
    true, guesses = ["Kitchen"] * 30, ["Kitchen", NO_ROOM_ATRIUM] * 15
    links = rg.merge(None, rg.derive(_house(), openings=OPENINGS, crossings=CROSS))[0]["links"]
    assert any(lk["from"].startswith("crossing:") for lk in links)
    robot = _judge(monkeypatch, [], robot=[_spots(30, true, guesses, "robot")], links=links)
    assert robot["by"] == "robot" and robot["won"] == 0 and robot["use"] is False
    own = _judge(monkeypatch, [_spots(30, true, guesses)], links=links)
    assert own["by"] == "own" and own["won"] > 0 and own["use"] is True


def test_judge_tests_whole_sittings(monkeypatch):
    from custom_components.padspan_ha import fabric_judge as fj
    # Four sittings of one phone, an hour apart: 60, 60, 60 and 20 spots.
    sizes = [60, 60, 60, 20]
    pts, starts, n = [], [], 0
    for k, size in enumerate(sizes):
        starts.append(n)
        for i in range(size):
            pts.append({"id": f"p{n}", "device_id": "phone", "collected_at": f"2026-12-01T{10 + k:02d}:{i // 60:02d}:{i % 60:02d}+00:00"})
            n += 1
    got = []

    def fake(points, site, room_at, *, pick, **kw):
        got.extend(pick([{"ids": [p["id"]]} for p in points]))
    monkeypatch.setattr(fj, "judge", fake)
    rg.judge(pts, SimpleNamespace(positions={}), ROOMS, [], kind="lines")
    assert len(got) == fj.MAX_SPOTS and got == sorted(got)
    for s0, size in zip(starts, sizes):
        mine = [i for i in got if s0 <= i < s0 + size]
        assert mine == list(range(s0, s0 + len(mine)))                             # each sitting from its start, unbroken


def test_judge_with_too_few_moves_says_so(monkeypatch):
    res = _judge(monkeypatch, [_spots(5, ["Hall"] * 5, ["Hall", "Atrium"] * 2 + ["Hall"])])
    assert res["why"] == "too_few" and res["use"] is False


def test_judge_sittings_split_on_time_and_sender():
    rows = [("a", 0.0, "Hall", "Hall"), ("a", 60.0, "Hall", "Kitchen"), ("a", 60.0 + rg.SEQ_GAP_S + 1, "Hall", "Hall"),
            ("b", 30.0, "Living", "Living")]
    assert rg._sittings(rows) == [[("Hall", "Hall", 0.0), ("Hall", "Kitchen", 60.0)], [("Hall", "Hall", 60.0 + rg.SEQ_GAP_S + 1)],
                                  [("Living", "Living", 30.0)]]


# ── one model: every number is one PadSpan already uses for the same question, or the cited one ─────────────────────

def test_each_number_is_held_to_its_source():
    import re
    from pathlib import Path

    from custom_components.padspan_ha import fabric_judge as fj
    from custom_components.padspan_ha import floor_choice as fc
    from custom_components.padspan_ha import presence_coordinator as pc
    from custom_components.padspan_ha import vacuum_findings as vf
    js = (Path(__file__).resolve().parents[1] / "custom_components/padspan_ha/www/padspan-ha/views/live_aboard_house.js").read_text(encoding="utf-8")
    assert float(re.search(r"const SHARE_TOL = ([0-9.]+);", js).group(1)) == rg.TOUCH_M
    assert float(re.search(r"export const GUARD_DROP_M = ([0-9.]+);", js).group(1)) == rg.GUARD_DROP_M
    assert float(re.search(r"RAIL_H = ([0-9.]+);", js).group(1)) == rg.RAIL_H
    assert (rg.CROSS_MIN, rg.SAME_M, rg.TOUCH_MIN_M) == (vf.CROSS_MIN, vf.CROSS_JOIN_M, vf.DOOR_W[0])
    assert rg.CENTRE_M == pc._VG_ADJACENT_THRESHOLD_M
    assert rg.SEQ_GAP_S == fc.SITTING_S
    import math
    assert abs(rg.ODDS - 0.5 * math.erfc(fc.SIGMAS / math.sqrt(2))) < 0.003   # floor_choice's bar, made exact
    assert rg.CLEANS_MIN == vf.NO_ROOM_OUTINGS
    assert fj.OWN_MIN and fj.ROBOT_MIN                  # judge() asks as many spots as the radio model's test
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert rg.POLL_S == DEFAULT_SETTINGS["presence_poll_interval_s"]     # the replay's vote where it is not told one
    assert rg.FAR == {"far", "see"}


def test_no_room_or_house_is_named_in_the_rules():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "custom_components/padspan_ha/room_graph.py").read_text(encoding="utf-8")
    for word in ("Entry", "Garage", "Kitchen", "Living", "Office", "Bedroom", "Loft\"", "Atrium"):
        assert word not in src


# ── the opt-in report ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_report_is_bands_and_words_only():
    view, _ = rg.merge(None, _derived())
    view, _ = rg.edit(view, {"do": "add", "a": "Kitchen", "b": "Living", "kind": "divider"}, {"Kitchen": "g", "Living": "g"})
    out = rg.report(view, {"why": "better", "moves": 40, "before": 20, "after": 31, "sig": rg.signature(view["links"])})
    assert "test" not in rg.report(view, {"why": "better", "moves": 40, "before": 20, "after": 31, "sig": "stale"})
    from custom_components.padspan_ha.heldout import COUNT_BUCKETS, ROOM_BUCKETS
    assert out["door"] == "1_2" and out["divider"] == "1_2" and out["owner"] == "1_2" and out["test"] == "better"
    assert out["before"] == "50_70" and out["after"] == "70_85"
    words = set(rg.KINDS) | {"derived", "owner", "edited", "off", "test", "before", "after"}
    assert set(out) <= words and all(v in COUNT_BUCKETS + ROOM_BUCKETS + ("better", "kept", "too_few") for v in out.values())
    assert rg.report(None) is None
