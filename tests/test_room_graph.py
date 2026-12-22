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
CROSS = [{"rooms": ("Living", "Atrium"), "floor_id": "g", "a": (7.8, 6), "b": (8.2, 6), "mid": (8, 6)}] * 3 \
    + [{"rooms": ("Hall", "Atrium"), "floor_id": "g", "a": (3.8, 1), "b": (8.2, 1), "mid": (6, 1)}] * 2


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


def test_a_rename_and_a_removed_room():
    view, _ = rg.merge(None, _derived())
    n = rg.rename(view, "Hall", "Foyer")
    assert n >= 3 and not any("Hall" in (lk["a"], lk["b"]) for lk in view["links"])
    assert rg.drop_room(view, "Foyer") and not any("Foyer" in (lk["a"], lk["b"]) for lk in view["links"])
    assert rg.drop_room(None, "x") is False


# ── what a move is ──────────────────────────────────────────────────────────────────────────────────────────────────

def _graph(links=None):
    return rg.Graph(rg.merge(None, _derived() if links is None else links)[0]["links"], rg.centres(ROOMS))


def test_levels():
    g = _graph()
    assert g.level("Hall", "Kitchen") == "near"                 # a door
    assert g.level("Hall", "Living") == "near"                  # the robovac drove through
    assert g.level("Hall", "Atrium") == "far"                   # through the living room at least
    assert g.level("Loft", "Atrium") == "see"                   # seen into, never walked
    assert g.level("Living", "Office") is None                  # the stairs: a floor change is the floor rules' to judge
    assert g.level("Office", "Hall") is None                    # another floor, no stairs between: as before
    assert g.level("Hall", "Hall") is None and g.level(None, "Hall") is None
    assert g.hops("Hall", "Atrium") == 2 and g.hops("Office", "Kitchen") == 2 and g.hops("Office", "Loft") is None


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
    assert rg.Graph(view["links"]).level("Hall", "Kitchen") == "far"
    assert rg.signature(view["links"]) != rg.signature(rg.merge(None, _derived())[0]["links"])


def test_faster_than_a_person_runs_is_no_walk():
    g = _graph()
    assert g.path_m("Hall", "Kitchen") == pytest.approx(4.0)
    assert rg.too_fast(30.0, 5.0) and not rg.too_fast(30.0, 6.0) and not rg.too_fast(None, 0.1)
    assert g.level("Hall", "Kitchen", seconds=0.5) == "see"
    assert g.level("Hall", "Kitchen", seconds=10.0) == "near"


# ── the house's own test ────────────────────────────────────────────────────────────────────────────────────────────

def test_replay_holds_a_far_move_until_the_next_spot_agrees():
    lvl = {("A", "B"): "near", ("A", "C"): "far", ("A", "D"): "see"}.get
    assert rg.replay(["A", "B"], lambda a, b: lvl((a, b), "near")) == ["A", "B"]
    assert rg.replay(["A", "C", "A"], lambda a, b: lvl((a, b), "near")) == ["A", "A", "A"]
    assert rg.replay(["A", "C", "C"], lambda a, b: lvl((a, b), "near")) == ["A", "A", "C"]
    assert rg.replay(["A", "D", "D"], lambda a, b: lvl((a, b), "near")) == ["A", "A", "D"]
    assert rg.replay(["", "A", "", "C", "C"], lambda a, b: "far") == ["", "A", "A", "A", "C"]


def _spots(n, true_rooms, guesses, who="phone"):
    return [{"id": f"p{i}", "device_id": who, "collected_at": f"2026-12-01T10:{i:02d}:00+00:00", "x_m": 1, "y_m": 1}
            for i in range(n)], [(f"p{i}", t, g) for i, (t, g) in enumerate(zip(true_rooms, guesses))]


def _judge(monkeypatch, own, robot=(), links=None):
    from custom_components.padspan_ha import fabric_judge as fj

    pts = [p for p, _r in own] + [p for p, _r in robot]
    rows = [("own", r) for _p, rs in own for r in rs] + [("robot", r) for _p, rs in robot for r in rs]

    def fake(points, site, room_at, *, each, **kw):
        for name, (pid, true, guess) in rows:
            each(name, {"ids": [pid], "sender": "x"}, true, "g", (0, 0), guess)
    monkeypatch.setattr(fj, "judge", fake)
    site = SimpleNamespace(positions={})
    return rg.judge([p for ps in pts for p in ps], site, ROOMS, links if links is not None else rg.merge(None, _derived())[0]["links"], kind="lines")


def test_judge_uses_the_graph_only_where_it_is_clearly_better(monkeypatch):
    # The phone sits in the kitchen; one spot in two is guessed in the atrium (5 m off: near by the 8 m rule, two rooms
    # away by the graph). The old rule follows each guess; the graph holds the kitchen.
    true = ["Kitchen"] * 30
    guesses = ["Kitchen", "Atrium"] * 15
    res = _judge(monkeypatch, [_spots(30, true, guesses)])
    assert res["why"] == "better" and res["use"] is True and res["by"] == "own"
    assert res["after"] > res["before"] and res["won"] > res["lost"] and res["changes_after"] < res["changes_before"]
    assert res["sig"] == rg.signature(rg.merge(None, _derived())[0]["links"])


def test_judge_keeps_the_old_rule_where_the_graph_only_slows_real_moves(monkeypatch):
    # The phone really goes kitchen → atrium and stays: the graph makes it wait a spot, and wins nothing.
    true = ["Kitchen"] * 2 + ["Atrium"] * 3 + ["Kitchen"] * 2 + ["Atrium"] * 3
    res = _judge(monkeypatch, [_spots(10, true, true), _spots(10, true, true, "tag")])
    assert res["why"] == "kept" and res["use"] is False and res["lost"] > 0


def test_judge_with_too_few_moves_says_so(monkeypatch):
    res = _judge(monkeypatch, [_spots(5, ["Hall"] * 5, ["Hall", "Atrium"] * 2 + ["Hall"])])
    assert res["why"] == "too_few" and res["use"] is False


def test_judge_sittings_split_on_time_and_sender():
    rows = [("a", 0.0, "Hall", "Hall"), ("a", 60.0, "Hall", "Kitchen"), ("a", 60.0 + rg.SEQ_GAP_S + 1, "Hall", "Hall"),
            ("b", 30.0, "Living", "Living")]
    assert rg._sittings(rows) == [[("Hall", "Hall"), ("Hall", "Kitchen")], [("Hall", "Hall")], [("Living", "Living")]]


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
    assert (rg.SEQ_GAP_S, rg.SIGMAS) == (fc.SITTING_S, fc.SIGMAS)
    assert fj.OWN_MIN and fj.ROBOT_MIN                  # judge() asks as many spots as the radio model's test
    assert rg.NEED["far"] == rg.NEED["see"] == 2 and rg.NEED["near"] == rg.NEED["divider"] == 1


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
