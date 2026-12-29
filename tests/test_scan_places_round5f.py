"""Scans of one place, fix round 5f (the re-check of round 5e, 2026-12-29: B-1, B-2, C-1). Made-up scans only (no real
house's data), the snapshots made by scan_history's own _snapshot from made-up stores (round 5e's):
  - B-1  a scan a correction only moved is never what a place stands on: the place stands on the oldest scan no
         correction merely carried, and the carried one is lined up on it (looked for wide) and offered its line-up;
         where a correction only moved every scan of a place, the oldest is what it stands on and nothing is laid on it
         but on the owner's press
  - B-2  a wall across the floor the other scan saw open is read as one through a doorway, a T-junction or a crossing
         corner, and any walls round part of that floor count: round 5's own chance match with doorways, a wall with a
         doorway, a cross wall met by two others in T-junctions, a room whose corners overshoot, and a box with a wall
         leaving it refuse the line-up (a partition from one wall still doesn't: round 5e)
  - C-1  a scan a correction was made from is never laid on a newer line-up by itself, even where the correction left it
         where its upload had it
"""
from __future__ import annotations

from custom_components.padspan_ha import scan_correct as SC
from custom_components.padspan_ha import scan_history as SH
from tests.test_scan_history import _box, _place_scan
from tests.test_scan_places_round3 import _T12, _rec
from tests.test_scan_places_round5d import _FLIP, _ID, _L, _l_rec, _rect
from tests.test_scan_places_round5e import _F, _owners, _plan, _replace, _snap

_LROOM = {"L": [list(p) for p in _L]}


def _side(lines):
    return SH._side([{"line": q} for q in lines], [])


def _refused(fixed, moving):
    return SH.free_space(_side(fixed), _side(moving))(*_ID) is False


# ═══ B-1 ═══════════════════════════════════════════════════════════════════════

def test_a_place_stands_on_the_oldest_scan_no_correction_merely_carried():
    """The re-check's case: s1, read from its plan, turned half round by another room's correction ("scan:s1" in its
    ledger); imp_2 of the same L-shaped room placed right by its upload. The place stands on imp_2: its sofa drawn where
    imp_2 measured it, s1 lined up on it (looked for wide) and offered its line-up (c589e5dda stood the place on s1 and
    drew the sofa turned round 10 m off, nothing offered)."""
    right = {**_l_rec(2, _T12), "place": "old_s1"}
    plans = [_plan("s1", {"rooms": [{"points": [_F(*p) for p in _L]}], "room_pick": "L"}), _plan("s2")]
    ledger = {"plan_laundry": {"scan_id": "s9", "at": "2026-12-27T19:00:00Z", "placements": {"plan": {}, "scan": {}, "scan:s1": {}}}}
    snap = _snap([right], plans, {"s1": dict(_FLIP), "s2": dict(_T12)}, _LROOM, ledger)
    (p,) = SH.places_of(snap)
    (sofa,) = p["objects"]
    assert abs(sofa["at"][0] - 8.0) < 0.1 and abs(sofa["at"][1] - 7.5) < 0.1, sofa["at"]
    model = _replace(snap)
    assert model["anchor"] == "imp_2" and model["anchored_by"] is None
    old = next(r for r in model["scans"] if r["id"] == "old_s1")
    assert old["lined_up"] is True and abs(abs(old["turn_deg"]) - 180) < 1, old
    rp = model["replace"]
    assert rp["state"] == "suggest" and [(w["map_id"], w["upload"]) for w in rp["writes"]] == [("s1", False)] and rp["fit"]["onto"] == "s2", rp["state"]


def test_where_a_correction_only_moved_every_scan_of_a_place_nothing_is_laid_on_one_by_itself():
    """Both scans of the place moved by corrections laying other scans' rooms, one of them half turned: the place stands
    on the oldest, and laying the other on it is only offered (c589e5dda offered nothing)."""
    one = {**_l_rec(1, {**_T12, "origin_x_m": 0.5}), "place": "imp_1"}
    two = {**_l_rec(2, {**_FLIP, "origin_x_m": 19.5}), "place": "imp_1"}
    ledger = {"plan_a": {"scan_id": "s8", "at": "2026-12-27T19:00:00Z", "placements": {"plan": {}, "scan": {}, "scan:s1": {}}},
              "plan_b": {"scan_id": "s9", "at": "2026-12-27T20:00:00Z", "placements": {"plan": {}, "scan": {}, "scan:s2": {}}}}
    snap = _snap([one, two], [_plan("s1"), _plan("s2")], {"s1": dict(_T12), "s2": dict(_FLIP)}, _LROOM, ledger)
    model = _replace(snap)
    rp = model["replace"]
    assert rp["state"] == "suggest" and rp["fit"]["onto_by"] == "carried" and [w["map_id"] for w in rp["writes"]] == ["s2"], rp["state"]
    assert model["anchor"] == "imp_1" and model["anchored_by"] == "carried"


# ═══ B-2 ═══════════════════════════════════════════════════════════════════════

def test_round_5s_chance_match_with_doorways_is_still_refused():
    """Round 5's own chance match (tests/test_scan_places_round5.py), each wall across the room's floor with a 0.9 m
    doorway in it: not lined up, never merged (c589e5dda merged it: each wall's halves counted as stubs)."""
    room = _rect(0.0, 0.0, 4.0, 3.0)
    grid = [[[x, -3.0], [x, 6.0]] for x in (0.0, 4.0, 8.0)] + [[[-4.0, y], [8.0, y]] for y in (0.0, 3.0, 6.0)]
    crossing = [q for x in (1.0, 2.0, 3.0) for q in ([[x, 0.0], [x, 1.05]], [[x, 1.95], [x, 3.0]])] \
        + [[[0.0, 1.5], [1.55, 1.5]], [[2.45, 1.5], [4.0, 1.5]]]
    m = SH.build_place([_place_scan(1, room), _place_scan(2, grid + crossing)])
    assert m["scans"][1].get("left_out") == "not_lined_up" and "s2" not in m["moves"], m["scans"][1]


def test_walls_across_the_floor_through_doorways_t_junctions_and_crossings_refuse_a_line_up():
    """Against a 6 x 4 m room (the floor it saw open): a wall across it with a 0.9 m doorway; a cross wall with a doorway
    met by two walls from the south wall in T-junctions; a box standing in it with a wall leaving it; and, in a 10 x 8 m
    room, a 3 x 3 m room's four walls whose corners overshoot each other by 0.2 m: each refuses (c589e5dda accepted each).
    A partition from one wall into it still doesn't (round 5e)."""
    room = _rect(0.0, 0.0, 6.0, 4.0)
    door = [[[3.0, 0.0], [3.0, 1.55]], [[3.0, 2.45], [3.0, 4.0]]]
    tees = [[[0.0, 2.0], [2.55, 2.0]], [[3.45, 2.0], [6.0, 2.0]], [[1.5, 0.0], [1.5, 2.0]], [[4.5, 0.0], [4.5, 2.0]]]
    box = _rect(2.0, 1.2, 4.0, 2.8) + [[[4.0, 2.0], [6.0, 2.0]]]
    for extra in (door, tees, box):
        assert _refused(room, room + extra), extra
    big = _rect(0.0, 0.0, 10.0, 8.0)
    for o in (0.0, 0.1, 0.2, 0.3, 0.5):
        over = [[[3.5 - o, 2.5], [6.5 + o, 2.5]], [[6.5, 2.5 - o], [6.5, 5.5 + o]], [[6.5 + o, 5.5], [3.5 - o, 5.5]], [[3.5, 5.5 + o], [3.5, 2.5 - o]]]
        assert _refused(big, big + over), o
    assert not _refused(room, room + [[[3.0, 0.0], [3.0, SH.FREE_WALL_M + 2.5]]]), "a partition from one wall"


# ═══ C-1 ═══════════════════════════════════════════════════════════════════════

def test_a_scan_a_correction_was_made_from_is_never_laid_on_a_newer_line_up_by_itself():
    """imp_1: a correction was made from it, and left it where its upload had it (it reads placed by its upload); imp_2,
    the same room, lined up by the owner since (kept on its plan), 0.3 m from it. imp_1 is his: offered, never moved by
    itself (c589e5dda laid it on imp_2 by itself, and the correction's Undo would have found it changed)."""
    t1 = {**_T12, "origin_x_m": 0.3}
    one = _rec(1, 2.0, 2.0, 4.0, 3.0)
    one["placement"] = dict(t1)
    two = _rec(2, 2.0, 2.0, 4.0, 3.0)
    two["placement"] = {**_T12, "origin_x_m": 0.5}
    ledger = {"plan_r": {"scan_id": "s1", "at": "2026-12-27T19:00:00Z", "placements": {"plan": {"after": "x"}, "scan": {"after": SC._fp(t1)}}}}
    snap = _snap([one, two], [_plan("s1"), _plan("s2", _owners(_T12, two["placement"]))], {"s1": dict(t1), "s2": dict(_T12)},
                 {"R": _box(2.0, 2.0, 6.0, 5.0)}, ledger)
    assert snap["maps"]["s1"].get("owner") is True
    model = _replace(snap)
    rp = model["replace"]
    assert rp["state"] == "suggest" and [(w["map_id"], w["upload"]) for w in rp["writes"]] == [("s1", False)], rp["state"]
