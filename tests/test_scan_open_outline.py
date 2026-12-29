"""A room scan of an open-plan living room and kitchen (2026-12-21): one scan round two rooms, its walls open where they
meet.

  the outline       plan_file_import._outline: a DXF's wall centre lines that nearly run round, gaps up to PASSAGE_M closed
                    straight across and kept as openings, a stray stub left off; a clean ring as before; a wide gap refused
  several rooms     ws_maps_scan_create's `rooms` (scan.room_pick, a list; a room's name alone, as before, still read),
                    roomplan_import.autoplace over rooms that touch taken together, picked or found
  the correction    scan_correct: the picked rooms' outline together on one plan, the same preview, apply and Undo; a scan
                    with no outline said plainly and lined up by hand
  a whole floor     rooms on several plans of the floor: each plan corrected by its own rooms, or all together where the
                    scan has one outline round them, in one go, one Undo; a plan unticked left as it is
  the report        telemetry.SCAN_OUTLINE_EVENTS and scan_correct:pick_several

A made-up house only: no real house data.
"""
from __future__ import annotations

import json
import math
import random
import time
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import plan_file_import as PF
from custom_components.padspan_ha import roomplan_import as RP
from custom_components.padspan_ha import scan_correct as S
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_file_import import _b64, _door, _dxf, _ln, _pl
from tests.test_scale_nudge import _house as _upload_house
from tests.test_scan_correct import _CORNERS, _apply_any, _everything, _hand_apply, _hand_preview, _house, _tie
from tests.test_scan_correct_pick import _room
from tests.test_scan_correct_rooms import _RECT, _scan, _trace

C = "WALL-CENTERLINES"


def _open_plan(gap=True, stub=True, door=False) -> list[list]:
    """Two rooms in one scan, in OpenPlan3D's DXF (mm, y up): a 9 x 7 m outline with a 3 x 2 m corner left out (another
    room), its walls whole on WALL-CENTERLINES but for a 1.1 m gap where the two rooms meet (no wall, no door); a 0.86 m
    stub of wall standing alone inside (a half wall); `door`: a door's symbol standing in the gap."""
    walls = [_ln(C, (0, 0), (9000, 0)), _ln(C, (9000, 0), (9000, 7000)), _ln(C, (9000, 7000), (3000, 7000)),
             _ln(C, (3000, 7000), (3000, 5000)), _ln(C, (3000, 5000), (0, 5000))]
    walls += [_ln(C, (0, 5000 - 1100 if gap else 5000), (0, 0))]
    if stub:
        walls.append(_ln(C, (500, 4200), (500, 3340)))
    out = walls + [_ln("WALLS", (-60, -60), (9060, -60))]
    if door:
        out += _door((0, 4900), (0, 4000), (1, 0), [-90, -60, -30, 0])
    return out


def _corners(p: dict) -> set:
    return {tuple(q) for q in p["rooms"][0]["points_m"]}


# ═══ the outline ═══════════════════════════════════════════════════════════════

def _noisy(ents: list[list], seed: int, turn: float) -> list[list]:
    """The drawing as a real scan gives it (the owner's rule, review 2026-12-21: every outline test passes noisy too):
    the whole scene turned by `turn` radians, each wall's ends off by up to 2 cm on their own, every wall over a metre
    long in two pieces: in turn (by the seed, so each such wall is read both ways over a test's seeds) the two ends
    where they meet each off on their own, or the pieces overlapping in line, 1 cm past each other, the second 2 cm
    aside (review B1: each end joined to the other piece, a sliver of a face between). Doors and windows are drawn by
    the app round its walls: turned only."""
    rng = random.Random(seed)
    c, s = math.cos(turn), math.sin(turn)

    def put(x: float, y: float, by: float) -> tuple[float, float]:
        return (round(x * c - y * s + rng.uniform(-by, by), 1), round(x * s + y * c + rng.uniform(-by, by), 1))
    out, n = [], seed
    for ent in ents:
        wall = (8, C) in ent and (0, "LINE") in ent
        if wall:
            v = dict(ent)
            a, b = (v[10], v[20]), (v[11], v[21])
            if math.dist(a, b) > 1000:
                t = rng.uniform(0.3, 0.7)
                m = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                n += 1
                if n % 2:
                    u = ((b[0] - a[0]) / math.dist(a, b), (b[1] - a[1]) / math.dist(a, b))
                    k = rng.choice((-20, 20))
                    out += [_ln(C, put(*a, 20), put(m[0] + 10 * u[0], m[1] + 10 * u[1], 0)),
                            _ln(C, put(m[0] - k * u[1], m[1] + k * u[0], 0), put(b[0] - k * u[1], b[1] + k * u[0], 20))]
                else:
                    out += [_ln(C, put(*a, 20), put(*m, 20)), _ln(C, put(*m, 20), put(*b, 20))]
            else:
                out.append(_ln(C, put(*a, 20), put(*b, 20)))
            continue
        q, k = [], 0
        while k < len(ent):
            code, val = ent[k]
            if code in (10, 11) and k + 1 < len(ent) and ent[k + 1][0] == code + 10:
                x, y = put(float(val), float(ent[k + 1][1]), 0.0)
                q += [(code, x), (code + 10, y)]
                k += 2
            else:
                q.append((code, val))
                k += 1
        out.append(q)
    rng.shuffle(out)
    return out


def _each_way(ents: list[list]):
    """The drawing as given, then as real scans give it: turned 0.1, 0.52 and 0.785 rad, three noisy readings each."""
    yield PF.parse_plan_file(_dxf(ents))
    for turn in (0.1, 0.52, 0.785):
        for seed in range(3):
            yield PF.parse_plan_file(_dxf(_noisy(ents, seed, turn)))


def _m(walls: list) -> list[list]:
    """Wall centre lines given in metres (y up), as OpenPlan3D's DXF has them (mm)."""
    return [_ln(C, (round(a[0] * 1000), round(a[1] * 1000)), (round(b[0] * 1000), round(b[1] * 1000))) for a, b in walls]


def _rect(x0: float, y0: float, x1: float, y1: float) -> list:
    return [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]


def _about(p: dict, area: float) -> bool:
    """One room, of about this many square metres (a scan's 2 cm on every end)."""
    return len(p["rooms"]) == 1 and abs(PF._area(p["rooms"][0]["points_m"]) - area) <= 0.02 * area + 0.3  # noqa: SLF001


def _widths(p: dict, **flag: bool) -> list[float]:
    return sorted(round(math.dist(o["a_m"], o["b_m"]), 2) for o in p["openings"] if o.get("passage") and all(o.get(k, False) == v for k, v in flag.items()))


def test_a_gap_of_an_open_passage_is_closed_across_and_kept_as_an_opening():
    p = PF.parse_plan_file(_dxf(_open_plan()))
    assert len(p["rooms"]) == 1, p["warnings"]
    assert _corners(p) == {(0.0, 0.0), (9.0, 0.0), (9.0, -7.0), (3.0, -7.0), (3.0, -5.0), (0.0, -5.0), (0.0, -3.9)}
    assert p["outline"] == {"closed": True, "gaps": 1, "widest_m": 1.1}
    assert [o for o in p["openings"] if o["kind"] == "opening"] == [{"kind": "opening", "a_m": [0.0, -5.0], "b_m": [0.0, -3.9], "passage": True,
                                                                      "confirm": True}], "a passage, kept, to confirm (it may be glass)"
    # The walls stay what the phone measured: the passage is no wall, the stub is still one (only off the outline).
    assert {"a_m": [0.0, -5.0], "b_m": [0.0, -3.9]} not in p["walls"] and {"a_m": [0.5, -4.2], "b_m": [0.5, -3.34]} in p["walls"]
    assert any("open passage" in w for w in p["warnings"])
    # Placed on its picture, the passage is drawn as a doorway with nothing in it.
    fr = RP.plan_frame(p)
    assert len(fr["rooms"]) == 1 and RP.one_room(fr) is True
    for p in _each_way(_open_plan()):
        assert _about(p, 57.0) and p["outline"]["gaps"] == 1 and abs(_widths(p)[0] - 1.1) <= 0.06, p["outline"]


def _room_with_gap(behind: list) -> list[list]:
    """A 6 x 5 m room (mm, y up) whose left wall has a 1.1 m gap (y 2.0 to 3.1 m), and these walls behind it."""
    return [_ln(C, (0, 0), (6000, 0)), _ln(C, (6000, 0), (6000, 5000)), _ln(C, (6000, 5000), (0, 5000)), _ln(C, (0, 5000), (0, 3100)),
            _ln(C, (0, 2000), (0, 0))] + behind


def test_a_pocket_closed_only_by_missed_walls_is_flagged_for_the_owner_else_the_gap_is_a_passage():
    """Research 2026-12-21: an alcove or a chimney recess is as narrow as a passage but has a wall close behind it, where
    a doorway has a room; and a hall glimpsed through a doorway looks just like an alcove (review C2). Where the walls
    behind a gap close a pocket by missed pieces of wall alone (OUTLINE_JOIN_M), the outline goes round it and its mouth
    is kept to confirm: what lies behind it is the room's only if the owner says so. Else the gap is a passage."""
    for p in _each_way(_room_with_gap([])):
        assert _about(p, 30.0) and p["outline"]["gaps"] == 1 and [o["kind"] for o in p["openings"]] == ["opening"], "nothing behind: a passage"
    # An alcove's back wall 0.8 m behind, or a hall's far wall 0.9 m behind seen through the gap, its sides missed.
    for back, area in ((800, 30.88), (900, 30.99)):
        alcove = PF.parse_plan_file(_dxf(_room_with_gap([_ln(C, (-back, 3100), (-back, 2000))])))
        assert alcove["outline"] == {"closed": True, "gaps": 0, "widest_m": 0.0, "pockets": 1}, alcove["outline"]
        assert {(-back / 1000, -3.1), (-back / 1000, -2.0), (0.0, -3.1), (0.0, -2.0)} <= _corners(alcove), "round the pocket"
        assert alcove["openings"] == [{"kind": "opening", "a_m": [0.0, -3.1], "b_m": [0.0, -2.0], "passage": True, "confirm": True, "pocket": True}]
        assert any("pocket" in w and "confirm" in w for w in alcove["warnings"])
        assert [o.get("pocket") for o in RP.plan_frame(alcove)["openings"]] == [True], "placed, the mouth is still the pocket's"
        for p in _each_way(_room_with_gap([_ln(C, (-back, 3100), (-back, 2000))])):
            assert _about(p, area) and p["outline"]["gaps"] == 0 and p["outline"].get("pockets") == 1, p["outline"]
    # A hall beyond (review 2026-12-21's probes): its far wall running on past the gap, a metre off and a little past its
    # ends, one overhanging one end by 0.6 m, and a deep recess no missed piece of wall reaches: none closes a pocket, so
    # the gap is a passage, the outline closed across it, never refused.
    for behind in ([_ln(C, (-1000, 6000), (-1000, -1000))], [_ln(C, (-1000, 3400), (-1000, 1700))], [_ln(C, (-1000, 3700), (-1000, 2000))],
                   [_ln(C, (-1200, 3100), (-1200, 2000))]):
        for p in _each_way(_room_with_gap(behind)):
            assert _about(p, 30.0) and p["outline"]["gaps"] == 1 and not p["outline"].get("pockets"), (behind, p["outline"])
    # A 0.9 m piece a metre behind: its sides are a missed piece of wall long, give or take the scan's centimetres, so
    # read either way; never closed silently, the gap's ends on the outline either way.
    for p in _each_way(_room_with_gap([_ln(C, (-1000, 3000), (-1000, 2100))])):
        o = p["outline"]
        assert (o["gaps"], o.get("pockets", 0)) in ((1, 0), (0, 1)), o


def test_a_pocket_reaching_into_the_room_is_gone_round_and_one_thinner_than_a_wall_is_no_space():
    """Review B1: a chimney breast whose sides the scan missed (0.7 m deep): the outline goes round it by missed pieces
    of wall, never across its front as a passage. A stub of wall standing 0.3 m inside a doorless opening, or outside it:
    no space between it and the wall's line (thinner on average than a wall, WALL_M), the outline runs along the line,
    the opening a passage; never pulled in or out to the stub."""
    base = [((5, 0), (5, 4)), ((5, 4), (0, 4)), ((0, 4), (0, 0))]
    chimney = base + [((0, 0), (2, 0)), ((2, 0.7), (3.2, 0.7)), ((3.2, 0), (5, 0))]
    for p in _each_way(_m(chimney)):
        assert _about(p, 19.16) and p["outline"]["gaps"] == 0 and p["openings"] == [], p["outline"]
    room = [((0, 0), (6, 0)), ((6, 0), (6, 5)), ((6, 5), (0, 5)), ((0, 5), (0, 3.1)), ((0, 2.0), (0, 0))]
    for stub in (((0.3, 2.9), (0.3, 2.2)), ((-0.3, 2.9), (-0.3, 2.2))):
        for p in _each_way(_m(room + [stub])):
            assert _about(p, 30.0) and p["outline"]["gaps"] == 1 and abs(_widths(p)[0] - 1.1) <= 0.06, (stub, p["outline"])


def _in_two(a: tuple, b: tuple, side: int = 1) -> list:
    """A wall (metres) measured in two pieces overlapping in line: the first 1 cm past the middle, the second 2 cm aside."""
    u = _unit_of(a, b)
    m, n = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (-u[1] * 0.02 * side, u[0] * 0.02 * side)
    return [(a, (m[0] + 0.01 * u[0], m[1] + 0.01 * u[1])), ((m[0] + n[0], m[1] + n[1]), (b[0] + n[0], b[1] + n[1]))]


def _unit_of(a: tuple, b: tuple) -> tuple[float, float]:
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


def test_a_wall_in_two_overlapping_pieces_is_one_wall():
    """Review B1: a wall measured in two pieces overlapping in line has each end joined to the other piece, a sliver of a
    face between: no space, it has no say in what its neighbours are, and the ends inside the wall are no corner a gap
    runs to. A hall glimpsed through a doorway, its far wall in two such pieces, is still a pocket to confirm; a stub
    outside a doorway, in two, leaves the passage where it was; a room's own wall in two beside the doorway, a hall
    behind, still leaves the doorway a passage, never the hall taken in."""
    room = [((0, 0), (6, 0)), ((6, 0), (6, 5)), ((6, 5), (0, 5)), ((0, 5), (0, 3.1)), ((0, 2.0), (0, 0))]
    for side in (1, -1):
        p = PF.parse_plan_file(_dxf(_m(room + _in_two((-0.9, 3.1), (-0.9, 2.0), side))))
        assert _about(p, 30.99) and p["outline"]["gaps"] == 0 and p["outline"].get("pockets") == 1 and _widths(p, pocket=True) == [1.1], p["outline"]
        p = PF.parse_plan_file(_dxf(_m(room + _in_two((-0.3, 2.9), (-0.3, 2.2), side))))
        assert _about(p, 30.0) and p["outline"]["gaps"] == 1 and _widths(p) == [1.1], p["outline"]
        p = PF.parse_plan_file(_dxf(_m(room[:3] + _in_two((0, 5), (0, 3.1), side) + room[4:] + [((-1, 3.7), (-1, 2.0))])))
        assert _about(p, 30.0) and p["outline"]["gaps"] == 1 and not p["outline"].get("pockets"), p["outline"]


def test_a_wall_drawn_over_and_over_is_read_once_and_a_grid_of_lines_is_refused_in_seconds():
    """Review B4: walls are counted once each against the limit, and read once each: 1,200 copies of a room's four walls
    read as the room, in a second (before, 35 s). The work is bounded by the walls' neighbours and their crossings too: a
    grid of 1,400 centre lines each way (2,802 walls, within the limit) is refused as no floor of a house, never minutes."""
    p = PF.parse_plan_file(_dxf(_m(_rect(0, 0, 5, 4) * 1200)))
    assert _corners(p) == {(0.0, 0.0), (5.0, 0.0), (5.0, -4.0), (0.0, -4.0)} and len(p["walls"]) == 4
    t = time.process_time()     # this process's CPU time, not the wall clock: a busy CI runner runs many times slower
    grid = [((0, k * 30 / 1400), (30, k * 30 / 1400)) for k in range(1401)] + [((k * 30 / 1400, 0), (k * 30 / 1400, 30)) for k in range(1401)]
    with pytest.raises(PF.PlanFileError) as e:
        PF.parse_plan_file(_dxf(_m(grid)))
    assert e.value.code == "too_large" and time.process_time() - t < 20


def test_a_corner_the_scan_missed_by_more_than_a_doorway_is_said_as_that():
    """Review C1: an outline that would close only round a corner whose walls stop 2 m short of it is no gap 0.0 m wide:
    the outline says the corner and how far short, and the correction's words say it."""
    walls = [((0, 0), (4, 0)), ((6, 2), (6, 5)), ((6, 5), (0, 5)), ((0, 5), (0, 0))]
    p = PF.parse_plan_file(_dxf(_m(walls)))
    assert p["rooms"] == [] and p["outline"] == {"closed": False, "why": "gap", "gap_m": 2.0, "corner": True}, p["outline"]
    words = S.say(*S._no_outline_words({"scan": {"outline": p["outline"], "source": "dxf"}}))  # noqa: SLF001
    assert "stop 2.0 m short of the corner" in words and "gap" not in words, words


def test_a_corner_the_scan_missed_is_that_corner_never_a_diagonal():
    """Review 2026-12-21: two walls stopping short of the corner they meet at, a gap wider than a missed piece of wall
    between their ends: the corner where their lines cross, no passage across the room's corner. A gap running along a
    wall from a corner is still a passage."""
    walls = [_ln(C, (0, 0), (6000, 0)), _ln(C, (6000, 0), (6000, 5000)), _ln(C, (6000, 5000), (300, 5000)), _ln(C, (0, 3900), (0, 0))]
    p = PF.parse_plan_file(_dxf(walls))
    assert _corners(p) == {(0.0, 0.0), (6.0, 0.0), (6.0, -5.0), (0.0, -5.0)} and p["openings"] == [], _corners(p)
    assert p["outline"] == {"closed": True, "gaps": 0, "widest_m": 0.0, "corners": 1}
    for p in _each_way(walls):
        assert _about(p, 30.0) and len(p["rooms"][0]["points_m"]) == 4 and p["outline"].get("corners") == 1 and p["openings"] == [], p["outline"]


def test_a_corner_is_closed_only_where_it_extends_both_walls():
    """Review A1: a 6 x 5 m room with its whole left wall missed and a wall standing 1 m (or 0.5 m) in from it: the
    lines of the bottom wall and that wall cross behind the bottom wall's end, so no corner is made there, and the 5 m
    gap is refused as it always was (never closed round the inner wall at 25 m²)."""
    for x in (0.5, 1.0):
        for p in _each_way(_m([((0, 0), (6, 0)), ((6, 0), (6, 5)), ((6, 5), (0, 5)), ((x, 4.5), (x, 0.5))])):
            assert p["rooms"] == [] and p["outline"]["why"] == "gap" and abs(p["outline"]["gap_m"] - 5.0) <= 0.06, p["outline"]


def test_a_window_standing_in_a_gap_closes_it_as_glass_not_an_opening():
    win = [_pl("WINDOWS", [(-60, 2000), (60, 2000)]), _pl("WINDOWS", [(-60, 3100), (60, 3100)]), _pl("WINDOWS", [(0, 2000), (0, 3100)])]
    for p in _each_way(_room_with_gap(win)):
        assert len(p["rooms"]) == 1 and p["outline"]["gaps"] == 1
        assert [o["kind"] for o in p["openings"]] == ["window"], "a full-height window: glass, the outline closed as by a wall"


def test_an_angled_wall_keeps_its_angle_and_a_wall_arriving_twice_is_one_partition():
    """No squaring (research 2026-12-21): a 45 degree corner wall stays at 45 degrees. A wall between two scanned rooms
    comes from each side, twice: it is a partition inside the outline, never a stray."""
    chamfer = [_ln(C, (0, 0), (5000, 0)), _ln(C, (5000, 0), (6000, 1000)), _ln(C, (6000, 1000), (6000, 4000)), _ln(C, (6000, 4000), (0, 4000)),
               _ln(C, (0, 4000), (0, 0))]
    p = PF.parse_plan_file(_dxf(chamfer))
    assert {(5.0, 0.0), (6.0, -1.0)} <= _corners(p) and (6.0, 0.0) not in _corners(p)
    for p in _each_way(chamfer):
        assert _about(p, 23.5) and len(p["rooms"][0]["points_m"]) == 5
    two = [_ln(C, (0, 0), (8000, 0)), _ln(C, (8000, 0), (8000, 4000)), _ln(C, (8000, 4000), (0, 4000)), _ln(C, (0, 4000), (0, 0)),
           _ln(C, (4000, 0), (4000, 4000)), _ln(C, (4100, 4000), (4100, 0))]
    p = PF.parse_plan_file(_dxf(two))
    assert _corners(p) == {(0.0, 0.0), (8.0, 0.0), (8.0, -4.0), (0.0, -4.0)} and p["outline"]["closed"] is True
    for p in _each_way(two):
        assert _about(p, 32.0) and len(p["rooms"][0]["points_m"]) == 4


def test_walls_meeting_at_a_slight_turn_or_a_curve_keep_every_corner():
    """Review C1: walls turning under 30 degrees end to end are two walls, never one (a 20 degree kink, never a diagonal
    cut across it); a curved bay keeps its curve, a round room its round: every corner further from a straight line
    than a scan's noise (NOISE_M; the bay's 12 pieces and the room's 36 are each under 5 cm off one)."""
    k = math.radians(20)
    top = (5 - 2 * math.sin(k), 2 + 2 * math.cos(k))
    kink = [((0, 0), (5, 0)), ((5, 0), (5, 2)), ((5, 2), top), (top, (0, top[1])), ((0, top[1]), (0, 0))]
    arc = [(2.5 + 1.5 * math.cos(math.pi + i * math.pi / 12), -1.5 * math.sin(i * math.pi / 12)) for i in range(13)]
    bay = [((0, 0), (1.0, 0))] + list(zip(arc, arc[1:])) + [((4.0, 0), (5, 0)), ((5, 0), (5, 4)), ((5, 4), (0, 4)), ((0, 4), (0, 0))]
    ring = [(3 * math.cos(i * math.pi / 18), 3 * math.sin(i * math.pi / 18)) for i in range(37)]
    for walls, area, corners in ((kink, PF._area([w[0] for w in kink]), 5), (bay, 20 + math.pi * 1.5 ** 2 / 2, 10), (list(zip(ring, ring[1:])), 28.1, 16)):  # noqa: SLF001
        p = PF.parse_plan_file(_dxf(_m(walls)))
        assert _about(p, area) and len(p["rooms"][0]["points_m"]) >= corners, (corners, p["rooms"])
        for p in _each_way(_m(walls)):
            assert _about(p, area) and len(p["rooms"][0]["points_m"]) >= corners, (corners, len(p["rooms"][0]["points_m"]))
    p = PF.parse_plan_file(_dxf(_m(kink)))
    assert (5.0, -2.0) in _corners(p), "the kink is a corner"


def test_a_door_standing_in_the_passage_is_that_door_and_no_opening_besides():
    for p in _each_way(_open_plan(door=True)):
        assert len(p["rooms"]) == 1 and p["outline"]["gaps"] == 1
        assert [o["kind"] for o in p["openings"]] == ["door"], p["openings"]


def test_a_clean_ring_reads_as_before():
    """Walls that meet all round: the same room, no passage, no opening added; a stub left off it as no wall of it."""
    for stub in (False, True):
        p = PF.parse_plan_file(_dxf(_open_plan(gap=False, stub=stub)))
        assert _corners(p) == {(0.0, 0.0), (9.0, 0.0), (9.0, -7.0), (3.0, -7.0), (3.0, -5.0), (0.0, -5.0)}
        assert p["outline"] == {"closed": True, "gaps": 0, "widest_m": 0.0} and p["openings"] == []
        assert not any("open passage" in w for w in p["warnings"])
        for q in _each_way(_open_plan(gap=False, stub=stub)):
            assert _about(q, 57.0) and len(q["rooms"][0]["points_m"]) == 6 and q["outline"]["gaps"] == 0 and q["openings"] == []
    # The ring starts at the file's first wall on it, the way it is drawn: as the old chain read it, point for point.
    assert p["rooms"][0]["points_m"][0] == [9.0, 0.0]


def test_a_gap_wider_than_a_doorway_is_still_refused_and_says_how_wide():
    walls = [_ln(C, (0, 0), (9000, 0)), _ln(C, (9000, 0), (9000, 7000)), _ln(C, (9000, 7000), (0, 7000)), _ln(C, (0, 7000), (0, 3000))]
    p = PF.parse_plan_file(_dxf(walls))
    assert p["rooms"] == [] and p["outline"] == {"closed": False, "why": "gap", "gap_m": 3.0}
    assert p["warnings"] == ["No rooms with a usable outline were found in this file"]
    assert [o for o in p["openings"] if o["kind"] == "opening"] == []
    for p in _each_way(walls):
        assert p["rooms"] == [] and p["outline"]["why"] == "gap" and abs(p["outline"]["gap_m"] - 3.0) <= 0.06


def test_walls_outside_the_outline_make_it_no_room_and_rooms_apart_are_said():
    """A ring that is one room of a floor whose other rooms lie outside it (more wall outside than STRAY_SHARE) is no
    room; a floor's inner walls inside its outline are its partitions. A small room enclosed apart is said, never dropped
    silently (review B1); a room beside another, each scanned closed on its own, the wall between them twice, is one
    outline round both."""
    room = [_ln(C, (0, 0), (4000, 0)), _ln(C, (4000, 0), (4000, 3000)), _ln(C, (4000, 3000), (0, 3000)), _ln(C, (0, 3000), (0, 0))]
    far = [_ln(C, (8000, 0), (14000, 0)), _ln(C, (14000, 0), (14000, 5000))]
    for p in _each_way(room + far):
        assert p["rooms"] == [] and p["outline"] == {"closed": False, "why": "stray"}
    walls = [_ln(C, (0, 0), (12000, 0)), _ln(C, (12000, 0), (12000, 9000)), _ln(C, (12000, 9000), (0, 9000)), _ln(C, (0, 9000), (0, 0))]
    walls += [_ln(C, (x, 0), (x, 9000)) for x in (3000, 6000, 9000)] + [_ln(C, (0, 4500), (12000, 4500))]
    p = PF.parse_plan_file(_dxf(walls))
    assert _corners(p) == {(0.0, 0.0), (12.0, 0.0), (12.0, -9.0), (0.0, -9.0)}, "the floor's outline, its partitions inside"
    for p in _each_way(walls):
        assert _about(p, 108.0) and len(p["rooms"][0]["points_m"]) == 4
    for p in _each_way(_m(_rect(0, 0, 6, 5) + _rect(7.5, 0, 9, 1.5))):
        assert _about(p, 30.0) and p["outline"]["apart"] == 1 and any("apart" in w for w in p["warnings"]), p["outline"]
    for p in _each_way(_m(_rect(0, 0, 6, 5) + _rect(6.12, 0, 8.12, 2.5))):
        assert _about(p, 30 + 0.12 * 2.5 + 5.0) and not p["outline"].get("apart"), p["outline"]


def test_a_whole_floor_is_read_in_bounded_time():
    """Review B2: the work is bounded by the walls' neighbours, never by every pair of their ends: a floor of 120 rooms
    (600 walls, each room closed on its own with a doorway, the scan's 2 cm on every end) is read in seconds."""
    rng = random.Random(4)
    walls = []
    for i in range(12):
        for k in range(10):
            x0, y0 = i * 4.12, k * 3.62
            j = lambda x, y: (x + rng.uniform(-0.02, 0.02), y + rng.uniform(-0.02, 0.02))  # noqa: E731
            walls += [(j(x0, y0), j(x0 + 1.55, y0)), (j(x0 + 2.45, y0), j(x0 + 4, y0)), (j(x0 + 4, y0), j(x0 + 4, y0 + 3.5)),
                      (j(x0 + 4, y0 + 3.5), j(x0, y0 + 3.5)), (j(x0, y0 + 3.5), j(x0, y0))]
    t = time.process_time()     # this process's CPU time, not the wall clock: a busy CI runner runs many times slower
    p = PF.parse_plan_file(_dxf(_m(walls)))
    assert time.process_time() - t < 20, "seconds, never minutes"
    assert _about(p, (12 * 4.12 - 0.12) * (10 * 3.62 - 0.12)), p["outline"]


# ═══ several rooms at upload ═══════════════════════════════════════════════════

# The floor: a living room (6 x 7 m) with its kitchen beside it (3 x 5 m), touching, a utility room (3 x 2 m) in the
# corner the scan leaves out, and a bedroom of the scan's own size far off.
_FLOOR = {"Living": [[0, 0], [6, 0], [6, 7], [0, 7]], "Kitchen": [[6, 0], [9, 0], [9, 5], [6, 5]],
          "Utility": [[6, 5], [9, 5], [9, 7], [6, 7]], "Far": [[30, 0], [39, 0], [39, 7], [30, 7]]}
# One scan round the living room and kitchen together: 9 x 7 m but for the utility room's corner.
_SCANNED = [[0, 0], [9, 0], [9, 5], [6, 5], [6, 7], [0, 7]]


def _frame(rooms):
    walls = [[P[i - 1], P[i]] for P in rooms for i in range(len(P))]
    return {"walls": walls, "rooms": [{"name": None, "points_m": P} for P in rooms], "openings": []}


def test_autoplace_takes_rooms_that_touch_together_over_one_room():
    floor = {k: v for k, v in _FLOOR.items() if k != "Far"}
    got = RP.autoplace(_frame([[[x + 0.3, y + 0.2] for x, y in _SCANNED]]), floor)
    assert got["room"] is None and got["rooms"] == ["Living", "Kitchen"] and got["score"] >= 0.9, got
    # Its living room alone, scanned: that room, as before (a room and the same room with its neighbour are one place).
    alone = RP.autoplace(_frame([[[x + 0.3, y + 0.2] for x, y in _FLOOR["Living"]]]), floor)
    assert alone["room"] == "Living" and "rooms" not in alone, alone
    # Two places that share no room and fit about as well: a near tie, the rooms named.
    said = {}
    twin = {**floor, "Living 2": [[x + 40, y] for x, y in _FLOOR["Living"]], "Kitchen 2": [[x + 40, y] for x, y in _FLOOR["Kitchen"]]}
    assert RP.autoplace(_frame([_SCANNED]), twin, said=said) is None
    assert set(said["near_tie"]) == {"Living", "Kitchen", "Living 2", "Kitchen 2"}, said


def test_autoplace_puts_a_scan_into_the_rooms_picked_together():
    floor = dict(_FLOOR)
    got = RP.autoplace(_frame([[[y + 1, -x + 3] for x, y in _SCANNED]]), floor, room=["Living", "Kitchen"])   # turned a quarter
    assert got["picked"] is True and got["room"] is None and got["rooms"] == ["Living", "Kitchen"] and got["fit_score"] > 0.9, got
    assert "turn_unsure" not in got, "the outline's shape says its turn"
    assert got["size_ratio_x"] == pytest.approx(1.0, abs=0.03) and got["size_ratio_y"] == pytest.approx(1.0, abs=0.03)
    # A scan holding the two rooms' outlines apart, picked for both: their outline together.
    two = RP.autoplace(_frame([[[0, 0], [6, 0], [6, 7], [0, 7]], [[6, 0], [9, 0], [9, 5], [6, 5]]]), floor, room=["Living", "Kitchen"])
    assert two["rooms"] == ["Living", "Kitchen"] and two["fit_score"] > 0.9, two
    assert RP.rooms_touch([_FLOOR["Living"], _FLOOR["Kitchen"]]) is True and RP.rooms_touch([_FLOOR["Living"], _FLOOR["Far"]]) is False
    assert RP.union_outline([_FLOOR["Living"], _FLOOR["Far"]]) is None and RP.union_outline([_FLOOR["Living"]]) == [tuple(p) for p in _FLOOR["Living"]]


def test_several_rooms_picked_are_kept_as_a_list_and_a_rooms_name_alone_still_read(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _upload_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    rooms = {k: {"floor_id": "main", "points_m": v} for k, v in _FLOOR.items()}
    monkeypatch.setattr(mdl, "room_geometry_m", lambda: rooms)
    h.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"telemetry_enabled": True})
    n = len(ms.list_maps())
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_dxf(_open_plan())), name="", rooms=["Living", "Far"])
    assert out == {"ok": False, "code": "rooms_apart", "message": WM.SCAN_WORDS["rooms_apart"]} and len(ms.list_maps()) == n
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_dxf(_open_plan())), name="", rooms=["Living", "Nowhere"])
    assert out["code"] == "unknown_room" and len(ms.list_maps()) == n
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_dxf(_open_plan())), name="", rooms=["Living", "Kitchen"])
    assert out["ok"] is True and out["map"]["scan"]["room_pick"] == ["Living", "Kitchen"], out
    rec = ms.get_map(out["map"]["id"])
    assert rec["scan"]["room_pick"] == ["Living", "Kitchen"] and rec["scan"]["outline"] == {"closed": True, "gaps": 1, "widest_m": 1.1}
    assert [(q["width_m"], q["confirm"]) for q in rec["scan"]["passages"]] == [(1.1, True)], "the passage kept on the scan, to confirm"
    assert out["placed"]["picked"] is True and out["placed"]["rooms"] == ["Living", "Kitchen"] and out["placed"]["room"] is None
    assert S._pick_names(rec) == ["Living", "Kitchen"]  # noqa: SLF001
    assert S._pick_names({"scan": {"room_pick": "Kitchen"}}) == ["Kitchen"], "a scan from before: the room's name alone"  # noqa: SLF001
    assert S._pick_names({"scan": {"room_pick": None}}) == [] and S._pick_names({"scan": {}}) == []  # noqa: SLF001
    counted = {k: v for k, v in h.data[DOMAIN][T._DATA_COUNTERS].items() if k.startswith("scan_outline:")}  # noqa: SLF001
    assert counted == {"scan_outline:closed_across": 1, "scan_outline:gaps": 1, "scan_outline:picked_several": 1,
                       "scan_outline:placed_several": 1}, counted
    # Rooms drawn on two plans of the floor (a whole floor's scan): they may be apart, the scan's correction sorts them.
    for mid, room in (("n1", "Living"), ("g1", "Far")):
        ms.get_map(mid)["floor_id"] = "main"
        ms.get_map(mid).setdefault("room_bounds", {})[room] = {"type": "poly", "points": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]]}
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_dxf(_open_plan())), name="", rooms=["Living", "Far"])
    assert out["ok"] is True and out["map"]["scan"]["room_pick"] == ["Living", "Far"], out
    assert h.data[DOMAIN][T._DATA_COUNTERS].get("scan_outline:whole_floor") == 1  # noqa: SLF001
    # A robovac's own map is no plan to correct (review C5): rooms on it and one plan are one plan's, and must touch.
    g1 = ms.get_map("g1")
    g1["image"] = {**(g1.get("image") or {}), "original_filename": "vacuum_map.png"}
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_dxf(_open_plan())), name="", rooms=["Living", "Far"])
    assert out["code"] == "rooms_apart", out


def test_the_outline_words_are_a_closed_list():
    assert T.SCAN_OUTLINE_EVENTS == {f"scan_outline:{w}" for w in T.SCAN_OUTLINE_WORDS}
    assert all(T.event_allowed(e) for e in T.SCAN_OUTLINE_EVENTS) and not T.event_allowed("scan_outline:open_None")
    assert "scan_correct:pick_several" in T.SCAN_CORRECT_EVENTS and "scan_correct:refused_no_outline" in T.SCAN_CORRECT_EVENTS


# ═══ the correction ════════════════════════════════════════════════════════════

# n1 (10 x 8 m as given, truly 8.5 x 6.4) traces the kitchen at [0.1, 0.125]-[0.5, 0.5] and, below it, touching, the
# dining room at [0.1, 0.5]-[0.5, 0.75]: 3.4 x 2.4 m and 3.4 x 1.6 m truly, one scan round both (3.4 x 4.0 m).
def _together(monkeypatch, tmp_path, disk, plan="n1"):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.data["maps"] = [m for m in ms.data["maps"] if m["id"] != "s1"]
    _trace(ms, "Dining", 0.1, 0.5, 0.5, 0.75, plan=plan)
    _room(h, "Dining", [[1, 4], [5, 4], [5, 6], [1, 6]])
    _scan(ms, mdl, "s3", "Open plan scan", [(None, _RECT(3.4, 4.0))])
    ms.get_map("s3")["scan"]["room_pick"] = ["Kitchen", "Dining"]
    return h, conn, mdl, ms, cal


def test_a_correction_fits_the_rooms_picked_together_on_their_plan(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _together(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    traced = json.dumps(ms.get_map("n1")["room_bounds"], sort_keys=True)
    words = S.report_words(_run(S._prepare(h, "s3", None, None, None, None, None)), None, False)  # noqa: SLF001
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and (p["map_id"], p["room"]) == ("n1", "Kitchen + Dining"), p
    assert p["pick"] == {"room": "Kitchen + Dining", "state": "traced"} and p["rooms"][0]["picked"] is True
    assert p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01) and p["fit"]["match"] > 0.95 and "warning" not in p
    assert p["outline"]["options"] == ["drawn"] and p["outline"]["chosen"] == "drawn", "each room keeps its own outline"
    out = _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
    assert out["ok"] is True and out["room"] == "Kitchen + Dining", out
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"]] == pytest.approx([8.5, 6.4], abs=0.08)
    assert json.dumps(ms.get_map("n1")["room_bounds"], sort_keys=True) == traced, "each room's outline as traced"
    assert mdl.data[S.LEDGER]["n1"]["room"] == "Kitchen + Dining"
    assert words[:3] == ["applied_fit", "pick_used", "pick_several"], words
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def _no_outline(ms, **scan):
    sm = ms.get_map("s1")
    sm["scan"]["rooms"] = []
    sm["scan"].update(scan)


def test_a_scan_with_no_outline_says_what_is_wrong_and_offers_the_line_up(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    for scan, says in (({}, "its walls don't run round a room"),
                       ({"source": "dxf"}, "added by an earlier version"),
                       ({"source": "dxf", "outline": {"closed": False, "why": "gap", "gap_m": 3.0}}, "a gap 3.0 m wide, wider than a doorway (1.5 m at most)"),
                       ({"source": "dxf", "outline": {"closed": False, "why": "stray"}}, "more of its walls stand outside the outline")):
        _no_outline(ms, **scan)
        p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s1")
        assert p["ok"] is False and p["code"] == "no_outline" and p["message"].startswith("PadSpan couldn't close this scan's outline: "), p
        assert says in p["message"] and "by hand" in p["message"] and "this version of PadSpan" not in p["message"], p["message"]
        assert [m["id"] for m in p["maps"]] == ["n1"] and p["floor_id"] == "main", "the line-up's maps"


@pytest.mark.parametrize("how", ["overlay", "points"])
def test_a_scan_with_no_outline_is_lined_up_by_hand_by_its_walls(monkeypatch, tmp_path, disk, how):  # noqa: F811
    """No room outline: the line-up needs none. Its walls' box stands in for it (drawn as a frame), and the plan's size
    and stretch come from the owner's line-up, through the same preview, backup and Undo."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _no_outline(ms, source="dxf")
    before = json.loads(_everything(h, mdl, ms, cal))
    start = _hand_preview(h, conn, {"with": "n1"})
    assert start["ok"] is True and start["hand"]["box"] is True and start["hand"]["outline_m"] == [[0, 0], [3.4, 0], [3.4, 2.8], [0, 2.8]], start
    # The box round its walls is 3.4 x 2.8 m (the bay's 0.4 m in it): its middle (1.7, 1.4) truly on n1 at (0.3, 0.34375).
    hand = ({"with": "n1", "overlay": {"factor": [0.85, 0.8], "turn_rad": 0.0, "at": [0.3, 0.125 + 1.4 / 6.4]}} if how == "overlay"
            else {"with": "n1", "pairs": _tie(*_CORNERS)})
    p = _hand_preview(h, conn, hand, map_id="n1", room="Kitchen")
    assert p["ok"] is True and p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=1e-3) and p["outline"]["options"] == ["drawn"], p
    out = _hand_apply(h, conn, hand, room="Kitchen", outline="drawn")
    assert out["ok"] is True, out
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"]] == pytest.approx([8.5, 6.4], abs=0.01)
    assert math.dist(_spot(mdl, "s1", (0.0, 0.0)), _spot(mdl, "n1", (0.1, 0.125))) < 0.02, "the scan's corner on the kitchen's"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def _spot(mdl, map_id, f):
    from custom_components.padspan_ha import fabric_truth
    return fabric_truth.placement_metres(mdl.map_transform(map_id), f[0], f[1])


# ═══ a whole floor ═════════════════════════════════════════════════════════════

# The floor drawn on two plans (as pages of one set, both 15 % too big across and 25 % down): n1 traces the kitchen at
# [1, 1]-[5, 4] of the house, g1 (640 x 480 px, from x = 5 m) the dining room beside it at [5, 1]-[8, 4]. Truly the two
# together are 5.95 x 2.4 m. Corrected together about their middle (4.5, 2.5): both plans 85 % across and 80 % down,
# n1 from (0.675, 0.5), g1 from (4.925, 0.5), the two meeting where they met.
_G1 = {"origin_x_m": 5.0, "origin_y_m": 0.0, "scale_x_m": 6.4, "scale_y_m": 4.8, "rotation_rad": 0.0, "floor_id": "main"}


def _floor(monkeypatch, tmp_path, disk, rooms=None):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.data["maps"] = [m for m in ms.data["maps"] if m["id"] != "s1"]
    g1 = ms.get_map("g1")
    g1["floor_id"] = "main"
    g1["room_bounds"] = {"Dining": {"type": "poly", "points": [[0.0, 1 / 4.8], [3 / 6.4, 1 / 4.8], [3 / 6.4, 4 / 4.8], [0.0, 4 / 4.8]]}}
    mdl.data["map_transforms"]["g1"] = dict(_G1)
    _room(h, "Dining", [[5, 1], [8, 1], [8, 4], [5, 4]])
    _scan(ms, mdl, "s3", "Floor scan", rooms or [(None, _RECT(5.95, 2.4))])
    ms.get_map("s3")["scan"]["room_pick"] = ["Kitchen", "Dining"]
    return h, conn, mdl, ms, cal


def _scales(mdl, mid):
    t = mdl.map_transform(mid)
    return [t["scale_x_m"], t["scale_y_m"], t["origin_x_m"], t["origin_y_m"]]


def test_a_whole_floor_scan_corrects_each_plan_in_one_go_and_one_undo_puts_both_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    h.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"telemetry_enabled": True})
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and (p["map_id"], p["room"]) == ("n1", "Kitchen + Dining") and "warning" not in p, p
    fl = p["floor"]
    assert fl["mode"] == "together" and fl["why"] == "one_outline", "one outline round both: the plans together, said so"
    by = {q["map_id"]: q for q in fl["plans"]}
    assert set(by) == {"n1", "g1"} and by["n1"]["rooms"] == ["Kitchen"] and by["g1"]["rooms"] == ["Dining"] and all(q["used"] for q in by.values())
    assert by["n1"]["new"] == pytest.approx([8.5, 6.4], abs=0.02) and by["g1"]["new"] == pytest.approx([5.44, 3.84], abs=0.02)
    assert by["n1"]["now"] == [10.0, 8.0] and by["g1"]["match"] > 0.9 and by["n1"]["match"] > 0.9
    out = _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
    assert out["ok"] is True and [q["map_id"] for q in out["plans"]] == ["n1", "g1"], out
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.675, 0.5], abs=0.01)
    assert _scales(mdl, "g1") == pytest.approx([5.44, 3.84, 4.925, 0.5], abs=0.01)
    assert mdl.data[S.LEDGER]["g1"] == {"with": "n1", "room": "Kitchen + Dining", "at": mdl.data[S.LEDGER]["n1"]["at"]}
    # Each plan corrected is a measured one: its two true lengths kept as Measure keeps them (review B1).
    for mid in ("n1", "g1"):
        refs = mdl.map_transform(mid)["reference_measurements"]
        assert len(refs) == len(before["model"]["map_transforms"][mid].get("reference_measurements") or []) + 2 and refs[-1]["source"] == "scan"
    # An earlier PadSpan finds no Undo in it (review B4): no scan_id, no "plan" placement it would take for the only one.
    head = mdl.data[S.LEDGER]["n1"]
    assert "scan_id" not in head and head["floor_scan"] == "s3" and "plan" not in head["placements"] and {"plan:n1", "plan:g1"} <= set(head["placements"])
    undo = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")["undo"]
    assert undo["map_id"] == "n1" and undo["plan"] == ms.get_map("n1")["name"] + ", " + ms.get_map("g1")["name"], "the Undo names every plan (C10)"
    assert S._check(mdl, ms, "g1", "s9", {"own": {"factor": [1.0, 1.0]}})["from"] == ["Floor scan"], "a check on the other plan reads its correction (C2)"  # noqa: SLF001
    counted = {k for k in h.data[DOMAIN][T._DATA_COUNTERS] if k.startswith("scan_correct:")}  # noqa: SLF001
    assert {"scan_correct:applied_fit", "scan_correct:pick_used", "scan_correct:pick_several", "scan_correct:plans_together"} <= counted, counted
    # The Undo on either plan puts the whole correction back.
    back = _call(S.ws_scan_correct_undo, h, conn, map_id="g1")
    assert back["ok"] is True and back["left_as_is"] == 0, back
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_a_plan_unticked_is_left_as_it_is(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    g1 = dict(mdl.map_transform("g1"))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", leave_plans=["g1"])
    by = {q["map_id"]: q for q in p["floor"]["plans"]}
    assert by["g1"]["used"] is False and by["n1"]["used"] is True and by["n1"]["new"] == pytest.approx([8.5, 6.4], abs=0.02)
    out = _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", leave_plans=["g1"])
    assert out["ok"] is True and [q["map_id"] for q in out["plans"]] == ["n1"]
    assert mdl.map_transform("g1") == g1 and "g1" not in mdl.data[S.LEDGER], "left as it is"
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.675, 0.5], abs=0.01)
    assert _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", leave_plans=["g1", "n1"])["code"] == "no_rooms_used"


def test_a_whole_floor_scan_with_its_rooms_apart_corrects_each_plan_by_its_own(monkeypatch, tmp_path, disk):  # noqa: F811
    """The scan holds the two rooms apart (a wall between them): each plan is fitted to its own scanned room."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk, rooms=[(None, _RECT(3.4, 2.4)), (None, [[3.4, 0], [5.95, 0], [5.95, 2.4], [3.4, 2.4]])])
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["floor"]["mode"] == "each" and p["floor"]["why"] is None, p["floor"]
    by = {q["map_id"]: q for q in p["floor"]["plans"]}
    assert by["n1"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01) and by["g1"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01)


def test_a_plan_whose_own_rooms_could_lie_either_way_takes_the_way_the_scan_lays_them(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review C6, then 2026-12-29 B1: g1's dining room is near square (3 x 3 m drawn, 2.55 x 2.4 truly), so on its own
    it could lie either way round. But the scan holds it and the kitchen in one frame, and that frame lies one way on
    the rooms together: it says g1's way, so g1's own fit decides nothing and nothing is asked of g1. Not placed, the
    scan is laid by the rooms together, and their tie (which long wall) is asked, both shown, the correction waiting
    for his pick: it decides which scanned room is which plan's. His own answer for g1 (an earlier card's) stays his."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk, rooms=[(None, _RECT(3.4, 2.4)), (None, [[3.4, 0], [5.95, 0], [5.95, 2.4], [3.4, 2.4]])])
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    rows = {r["map_id"]: r for r in p["floor"]["plans"]}
    assert p["floor"]["mode"] == "each" and not p.get("which_way") and "ways" not in rows["n1"], p
    assert rows["g1"]["turn_placed"] is True and [w["factor"] for w in rows["g1"]["ways"]][1 if rows["g1"]["turn"] else 0] == pytest.approx([0.85, 0.8], abs=0.01), \
        "g1's way shown, picked as the scan lays it"
    assert rows["g1"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01) and rows["n1"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01)
    assert p["which_lay"] is True and [w["lay"] for w in p["lays"]] == [0, 2] and all(w["overlay"]["scanned"] for w in p["lays"]), p.get("lays")
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
    assert out["code"] == "which_way" and out["why"] == "which_lay" and json.loads(_everything(h, mdl, ms, cal)) == before, out
    # An answer for g1 alone (an earlier card's) would turn g1's part of one rigid scan, which can't be: g1 follows the
    # scan (re-check 2026-12-29 C-f); the scan's own way is the floor's pick.
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", turns={"g1": True}, lay=0)
    by = {r["map_id"]: r for r in q["floor"]["plans"]}
    assert not q.get("which_way") and q["which_lay"] is False and by["g1"]["turn_placed"] is True
    assert by["g1"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01) and by["n1"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01), by
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", lay=0)["ok"] is True
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.01)
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    assert json.loads(_everything(h, mdl, ms, cal)) == before


_DINING_ROOM = lambda x0, x1: [[x0, 0], [x1, 0], [x1, 2.4], [x0, 2.4]]  # noqa: E731


def _floor_frames(monkeypatch, tmp_path, disk, frame: str, wd: float, placed: bool = True):  # noqa: F811
    """The floor house, the dining room on g1 truly `wd` x 2.4 m (g1 given 6.4 x 4.8 m, truly 5.888 x 3.84: traced 8 %
    too wide), one scan holding the kitchen (3.4 x 2.4) and the dining room apart, placed where they truly lie: the
    kitchen's part on the traced kitchen's middle (3, 2.5). `frame`: where the phone started, the same walls either way:
    "east", the kitchen at its own x 0, placed at 0 degrees; "west", the scan's frame half round, placed at 180."""
    from tests.test_scan_correct_rooms import _placed
    rooms, at, turn = (([(None, _DINING_ROOM(0, 3.4)), (None, _DINING_ROOM(3.4, 3.4 + wd))], (1.7, 1.2), 0.0) if frame == "east"
                       else ([(None, _DINING_ROOM(wd, wd + 3.4)), (None, _DINING_ROOM(0, wd))], (wd + 1.7, 1.2), math.pi))
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk, rooms=rooms)
    tw = wd / 0.92
    ms.get_map("g1")["room_bounds"]["Dining"]["points"] = [[0.0, 1 / 4.8], [tw / 6.4, 1 / 4.8], [tw / 6.4, 4 / 4.8], [0.0, 4 / 4.8]]
    _room(h, "Dining", [[5, 1], [5 + tw, 1], [5 + tw, 4], [5, 4]])
    if placed:
        _placed(mdl, "s3", turn, at, (3.0, 2.5))
    return h, conn, mdl, ms, cal, at


@pytest.mark.parametrize("wd", [2.55, 3.0], ids=["dining_near_square", "dining_wide"])
@pytest.mark.parametrize("frame", ["east", "west"])
def test_a_whole_floor_is_corrected_from_where_its_placed_scan_lies(monkeypatch, tmp_path, disk, frame, wd):  # noqa: F811
    """Review 2026-12-29 B1, B2: the same walls in the same place, the phone started at either end. A fresh fit of the
    whole scan tied with its half turn and decided which scanned room measured which plan: one frame gave both plans
    right, the other n1 12 % too small and g1 13 % too big, nothing asked. The placed scan decides it: which room is which
    plan's, each plan's way round and where each goes, so both frames give both plans their true size, nothing asked;
    the scan is carried by the first plan's move at its own part, its kitchen staying on the kitchen exactly (it had
    ended 0.2 m off, carried by where the first plan took the middle of the whole scan)."""
    h, conn, mdl, ms, cal, at = _floor_frames(monkeypatch, tmp_path, disk, frame, wd)
    turn0 = mdl.map_transform("s3")["rotation_rad"]
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["floor"]["mode"] == "each" and p["placing"]["scan"]["why"] == "carried", p
    assert not p.get("which_way") and not p.get("which_lay"), "nothing asked"
    assert all(r.get("turn_placed") for r in p["floor"]["plans"] if r.get("ways")), "a plan's way round shown as the scan lays it, picked"
    assert p["lay_placed"] is True and len(p["lays"]) == 2, "the scan's half turn shown, its own way picked"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", accept_warning=True)
    assert out["ok"] is True, out
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.01)
    assert _scales(mdl, "g1")[:2] == pytest.approx([5.888, 3.84], abs=0.01), "g1 its true size"
    st = mdl.map_transform("s3")
    assert math.cos(st["rotation_rad"] - turn0) > 0.99999, "its turn kept"
    kitchen = S.fabric_truth.placement_metres(st, at[0] / st["scale_x_m"], at[1] / st["scale_y_m"])
    assert kitchen == pytest.approx((3.0, 2.5), abs=0.005), "its kitchen part still on the kitchen"
    din = S._on_plan(mdl.map_transform("g1"), ms.get_map("g1")["room_bounds"]["Dining"]["points"])  # noqa: SLF001
    scan_din = S.fabric_truth.placement_metres(st, (at[0] + (1.7 + wd / 2 if frame == "east" else -1.7 - wd / 2)) / st["scale_x_m"], 1.2 / st["scale_y_m"])
    assert S._middle(din) == pytest.approx(scan_din, abs=0.02), "g1's dining room under the scan's dining part"  # noqa: SLF001


@pytest.mark.parametrize("wd", [2.55, 3.0, 3.2], ids=["dining_near_square", "dining_wide", "dining_wider"])
def test_a_whole_floors_scan_placed_half_round_is_shown_and_his_other_pick_gives_true_sizes(monkeypatch, tmp_path, disk, wd):  # noqa: F811
    """Recheck 2026-12-29 A-1: the scan placed half round (its dining part on the kitchen, as the old fault left a scan)
    put its rooms on the wrong plans, both 3.5-6 % off, nothing shown. Its way is pre-picked but shown beside the other
    (the B4 rule): the card draws both, his other pick gives both plans their true size and lays the scan that way, and
    applying without looking applies exactly what the card showed."""
    h, conn, mdl, ms, cal, at = _floor_frames(monkeypatch, tmp_path, disk, "east", wd, placed=False)
    from tests.test_scan_correct_rooms import _placed
    _placed(mdl, "s3", math.pi, ((3.4 + wd) / 2, 1.2), (1.3 + (3.4 + wd) / 2, 2.5))     # half round about its middle
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["which_lay"] is False and p["lay_placed"] is True and len(p["lays"]) == 2, p
    assert all(w["overlay"]["scanned"] and w["overlay"]["picture"] for w in p["lays"]), "each way drawn"
    shown = {r["map_id"]: r["new"] for r in p["floor"]["plans"]}
    other = next(w["lay"] for w in p["lays"] if w["lay"] != p["lay"])
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", lay=other)
    by = {r["map_id"]: r["new"] for r in q["floor"]["plans"]}
    assert by["n1"] == pytest.approx([8.5, 6.4], abs=0.01) and by["g1"] == pytest.approx([5.888, 3.84], abs=0.01), by
    assert q["placing"]["scan"]["why"] == "laid" and "lay_placed" not in q
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", accept_warning=True)
    assert out["ok"] is True, out
    assert {m: _scales(mdl, m)[:2] for m in ("n1", "g1")} == {m: pytest.approx(v, abs=0.001) for m, v in shown.items()}, "what the card showed"
    assert "lay" not in mdl.data[S.LEDGER]["n1"], "not a pick of his"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True and json.loads(_everything(h, mdl, ms, cal)) == before
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", lay=other, accept_warning=True)
    assert out["ok"] is True and _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.01)
    assert _scales(mdl, "g1")[:2] == pytest.approx([5.888, 3.84], abs=0.01)
    st = mdl.map_transform("s3")
    assert S.fabric_truth.placement_metres(st, at[0] / st["scale_x_m"], at[1] / st["scale_y_m"]) == pytest.approx((3.0, 2.5), abs=0.02), \
        "laid his way: its kitchen part on the kitchen"
    assert mdl.data[S.LEDGER]["n1"]["lay"] == other


def _deeper_floor(monkeypatch, tmp_path, disk, dh: float, wrong: bool, frame: str):  # noqa: F811
    """The floor house with the dining room 2.55 m wide and `dh` deep (the kitchen 2.4: a floor that is not half-turn
    alike once `dh` differs), one scan holding both, in the phone's frame `frame`, placed where it truly lies or (`wrong`)
    half round about its middle, its dining part on the kitchen."""
    from tests.test_scan_correct_rooms import _placed
    wd, L, H = 2.55, 3.4 + 2.55, max(2.4, dh)
    east = [[[0, 0], [3.4, 0], [3.4, 2.4], [0, 2.4]], [[3.4, 0], [L, 0], [L, dh], [3.4, dh]]]
    own = (lambda p: [p[0], p[1]]) if frame == "east" else (lambda p: [round(L - p[0], 6), round(H - p[1], 6)])
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk, rooms=[(None, [own(p) for p in P]) for P in east])
    tw, th = wd / 0.92, dh / 0.8
    ms.get_map("g1")["room_bounds"]["Dining"]["points"] = [[0.0, 1 / 4.8], [tw / 6.4, 1 / 4.8], [tw / 6.4, (1 + th) / 4.8], [0.0, (1 + th) / 4.8]]
    _room(h, "Dining", [[5, 1], [5 + tw, 1], [5 + tw, 1 + th], [5, 1 + th]])
    turn = 0.0 if frame == "east" else math.pi
    _placed(mdl, "s3", turn, own((1.7, 1.2)), (3.0, 2.5))
    if wrong:
        st = mdl.map_transform("s3")
        mid = S.fabric_truth.placement_metres(st, *[v / s for v, s in zip(own((L / 2, H / 2)), (st["scale_x_m"], st["scale_y_m"]))])
        _placed(mdl, "s3", turn + math.pi, own((L / 2, H / 2)), mid)
    return h, conn, mdl, ms, cal


@pytest.mark.parametrize("frame", ["east", "west"])
@pytest.mark.parametrize("wrong", [False, True], ids=["placed_right", "placed_half_round"])
@pytest.mark.parametrize("dh", [2.4, 2.5, 2.7], ids=["as_deep", "10cm_deeper", "30cm_deeper"])
def test_a_whole_floors_placed_scan_always_shows_its_ways_tie_or_not(monkeypatch, tmp_path, disk, dh, wrong, frame):  # noqa: F811
    """Re-check 2026-12-29 B-1: the floor's ways were shown only where its half turn tied within 3 %; the dining room 10 cm
    deeper and a half-round scan resized both plans 3.4 % and 4.5 % wrong unseen. Placed, every way is shown, the way it
    lies marked, tie or not: pre-picked where it fits about as well as the best, else asked with the best marked (a fit's
    preference never overrides a placed scan unseen, nor the scan the fit). The other way gives both plans their true
    size; what is applied unseen is what was shown."""
    h, conn, mdl, ms, cal = _deeper_floor(monkeypatch, tmp_path, disk, dh, wrong, frame)
    true = {"n1": [8.5, 6.4], "g1": [5.888, 3.84]}
    kw = {"scan_id": "s3", "map_id": "n1", "outline": "drawn", "accept_warning": True}
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    mine = [w for w in p.get("lays") or [] if w.get("placed")]
    assert p["ok"] is True and len(p["lays"]) >= 2 and len(mine) == 1, p.get("lays")
    kw["room"] = p["room"]
    if not wrong:
        assert p["lay_placed"] is True and p["which_lay"] is False and p["lay"] == mine[0]["lay"]
        assert {r["map_id"]: r["new"] for r in p["floor"]["plans"]} == {m: pytest.approx(v, abs=0.01) for m, v in true.items()}
        assert _call(S.ws_scan_correct_apply, h, conn, **kw)["ok"] is True
        assert {m: _scales(mdl, m)[:2] for m in true} == {m: pytest.approx(v, abs=0.01) for m, v in true.items()}
        return
    other = next(w["lay"] for w in p["lays"] if not w.get("placed") and (w.get("best") or not any(x.get("best") for x in p["lays"])))
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", lay=other)
    assert {r["map_id"]: r["new"] for r in q["floor"]["plans"]} == {m: pytest.approx(v, abs=0.01) for m, v in true.items()}, "his other pick: true sizes"
    shown = {r["map_id"]: r["new"] for r in p["floor"]["plans"]}
    out = _call(S.ws_scan_correct_apply, h, conn, **kw)
    if p.get("lay_placed"):                          # a tie: pre-picked, and applied unseen exactly as shown
        assert out["ok"] is True and {m: _scales(mdl, m)[:2] for m in shown} == {m: pytest.approx(v, abs=0.001) for m, v in shown.items()}
        assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    else:                                            # where it lies and the best fit differ: asked, nothing done
        assert p["which_lay"] is True and any(w.get("best") for w in p["lays"]) and out["why"] == "which_lay", out
    assert json.loads(_everything(h, mdl, ms, cal)) == before
    assert _call(S.ws_scan_correct_apply, h, conn, **kw, lay=other)["ok"] is True
    assert {m: _scales(mdl, m)[:2] for m in true} == {m: pytest.approx(v, abs=0.01) for m, v in true.items()}


def test_a_floors_plan_way_round_follows_the_one_scan(monkeypatch, tmp_path, disk):  # noqa: F811
    """Re-check 2026-12-29 C-f: g1's way round, shown as the scan lays it, was a pick of its own that resized g1 and never
    turned the scan, while the card said it did. One rigid scan lays every plan: an answer for g1 alone is not taken, and
    the plan and the scan agree."""
    h, conn, mdl, ms, cal, at = _floor_frames(monkeypatch, tmp_path, disk, "east", 2.55)
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    g = {r["map_id"]: r for r in p["floor"]["plans"]}["g1"]
    assert g["turn_placed"] is True and len(g["ways"]) == 2
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", accept_warning=True,
                turns={"g1": not g["turn"]})
    assert out["ok"] is True and _scales(mdl, "g1")[:2] == pytest.approx([5.888, 3.84], abs=0.01), "g1 as the scan lays it"
    st = mdl.map_transform("s3")
    din = S._on_plan(mdl.map_transform("g1"), ms.get_map("g1")["room_bounds"]["Dining"]["points"])  # noqa: SLF001
    assert S.overlap(S._in_house(st, [[3.4, 0], [5.95, 0], [5.95, 2.4], [3.4, 2.4]]), din) > 0.95, "the scan and g1 agree"  # noqa: SLF001


@pytest.mark.parametrize("frame", ["east", "west"])
def test_a_whole_floor_scan_laid_afresh_asks_which_way_its_rooms_lie(monkeypatch, tmp_path, disk, frame):  # noqa: F811
    """Review 2026-12-29 B1: not placed, the scan is laid by the rooms together, and its half turn ties: which scanned
    room is which plan's is his pick, both ways shown, never the fit's first try. The way that lays the kitchen on the
    kitchen gives both plans their true size, from either frame."""
    h, conn, mdl, ms, cal, at = _floor_frames(monkeypatch, tmp_path, disk, frame, 3.0, placed=False)
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["which_lay"] is True and len(p["lays"]) == 2 and p["placing"]["scan"]["why"] == "laid", p
    sizes = {}
    for w in p["lays"]:
        q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", lay=w["lay"])
        sizes[w["lay"]] = {r["map_id"]: r["new"] for r in q["floor"]["plans"]}
    right = [k for k, v in sizes.items() if v["n1"] == pytest.approx([8.5, 6.4], abs=0.01) and v["g1"] == pytest.approx([5.888, 3.84], abs=0.01)]
    assert len(right) == 1, sizes
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", lay=right[0],
                 accept_warning=True)["ok"] is True
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.01) and _scales(mdl, "g1")[:2] == pytest.approx([5.888, 3.84], abs=0.01)


def _two_square_plans():
    """The review's floor (2026-12-22 B3): one scan of two near-square rooms side by side, A 3.3 x 3.0 m on n1 (traced 5 %
    too big across, 15 % down) and B 3.1 x 3.3 m on g1 (traced 12 % across, 4 % down). Each plan's own room fits either
    way round; A truly lies as laid, B turned."""
    R = lambda x0, y0, a, b: [[x0, y0], [x0 + a, y0], [x0 + a, y0 + b], [x0, y0 + b]]  # noqa: E731
    srooms = [(0, R(0, 0, 3.3, 3.0)), (1, R(3.4, 0, 3.1, 3.3))]
    n1 = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 8.0, "rotation_rad": 0.0}
    ta = R(0.1, 0.125, 3.3 * 1.05 / 10, 3.0 * 1.15 / 8)
    g1 = {"origin_x_m": 1 + 3.3 * 1.05 + 0.1 - 0.8, "origin_y_m": 0.0, "scale_x_m": 8.0, "scale_y_m": 8.0, "rotation_rad": 0.0}
    tb = R(0.1, 0.125, 3.1 * 1.12 / 8, 3.3 * 1.04 / 8)
    return [{"map_id": "n1", "t": n1, "img": (1000, 800), "traced": [ta], "used": True},
            {"map_id": "g1", "t": g1, "img": (800, 800), "traced": [tb], "used": True}], srooms


@pytest.mark.parametrize("turns", [{"n1": False, "g1": True}, {"n1": True, "g1": False}, {"n1": False, "g1": False}, {"n1": True, "g1": True}],
                         ids=["laid-turned", "turned-laid", "laid-laid", "turned-turned"])
def test_each_plan_of_a_whole_floor_takes_its_own_way_round(turns):
    """Review 2026-12-22 B3: one way-round answer went to every plan of a whole floor corrected "each", and only the
    first plan was drawn: with A's true answer (as laid) B was corrected about 6 % wrong each way, never asked. Each
    plan's way round is its own, read from where the one scan lays its rooms (2026-12-29 B1), never borrowed: B takes its
    own true way, not A's. An answer for one plan alone would turn that plan's part of one rigid scan, which can't be
    (re-check C-f): whatever is sent, each plan its own true factors, its two ways drawn, picked as the scan lays it."""
    plans, srooms = _two_square_plans()
    geo = S._floor_geometry(plans, srooms, 1, False, turns)  # noqa: SLF001
    assert geo["mode"] == "each" and geo["both_ways"] is False
    for q, (_j, room) in zip(plans, srooms):
        g = geo["plans"][q["map_id"]]
        assert g["turn_placed"] is True and len(g["ways"]) == 2, (q["map_id"], turns)
        assert [w["factor"] for w in g["ways"]] == [pytest.approx(S.fit_plan(q["traced"][0], q["t"], q["img"], room, turn=w)["factor"], abs=1e-3)
                                                     for w in (False, True)], "its two ways, as laid first"
        assert g["fit"]["factor"] == pytest.approx(g["ways"][1 if g["turn"] else 0]["factor"], abs=1e-3), "the one picked"
    assert geo["plans"]["n1"]["fit"]["factor"] == pytest.approx([0.952, 0.870], abs=0.002)
    assert geo["plans"]["g1"]["fit"]["factor"] == pytest.approx([0.893, 0.962], abs=0.002), "B's own true factors, not A's way"
    right = S._floor_geometry(plans, srooms, 1, False, {"n1": False, "g1": True})  # noqa: SLF001
    assert right["plans"]["n1"]["fit"]["factor"] == pytest.approx([0.952, 0.870], abs=0.002)
    assert right["plans"]["g1"]["fit"]["factor"] == pytest.approx([0.893, 0.962], abs=0.002), "B's own true factors, not A's way"
    said = S._floor_geometry(plans, srooms, 1, False, {}, None, 0)  # noqa: SLF001
    assert said["both_ways"] is False and [w["lay"] for w in said["lays"]] == [0, 2]
    assert all(g.get("turn_placed") and g.get("ways") for g in said["plans"].values()), "shown as the scan lays them, picked, nothing asked"
    assert [said["plans"][m]["fit"]["factor"] for m in ("n1", "g1")] == [pytest.approx([0.952, 0.870], abs=0.002), pytest.approx([0.893, 0.962], abs=0.002)]


def test_a_whole_floor_scan_placed_with_nothing_picked_finds_its_rooms(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    ms.get_map("s3")["scan"]["room_pick"] = None
    mdl.data["map_transforms"]["s3"].update({"origin_x_m": 1.525, "origin_y_m": 1.3})      # where it truly lies
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["room"] == "Kitchen + Dining" and {q["map_id"] for q in p["floor"]["plans"]} == {"n1", "g1"}, p
    assert "pick" not in p and p["rooms"][0]["suggested"] is True


# ═══ review 2026-12-21 ═════════════════════════════════════════════════════════

def test_the_rooms_together_are_drawn_in_the_executor_never_on_the_event_loop(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review A1: rooms drawn as one outline go on a fine grid, seconds on a floor; a preview's own wait never holds the
    event loop for it. Finding a floor's rooms under a placed scan draws no outline at all."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    ran, inside = [], []
    real = h.async_add_executor_job

    async def ex(fn, *args):
        ran.append(getattr(fn, "__name__", ""))
        inside.append(True)
        try:
            return await real(fn, *args)
        finally:
            inside.pop()
    h.async_add_executor_job = ex
    union = RP.union_outline

    def guarded(*a, **k):
        assert inside, "a union drawn on the event loop"
        return union(*a, **k)
    monkeypatch.setattr(RP, "union_outline", guarded)
    assert _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")["ok"] is True and "_floor_geometry" in ran
    ms.get_map("s3")["scan"]["room_pick"] = None
    mdl.data["map_transforms"]["s3"].update({"origin_x_m": 1.525, "origin_y_m": 1.3})
    assert _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")["ok"] is True


def test_a_whole_floors_moves_are_read_from_a_copy_taken_on_the_event_loop(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review B3: what moves with each plan is read in the executor from a copy of the stores taken on the event loop
    (plan_carry.snapshot), never from the live stores: a calibration point put down on n1 while it runs, as the event
    loop may, is no part of this reading, and a change to the live stores leaves the copy as it was."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    changes = lambda p: {q["map_id"]: q["changes"] for q in p["floor"]["plans"]}  # noqa: E731
    ref = changes(_call(S.ws_scan_correct_preview, h, conn, scan_id="s3"))
    real, seen = h.async_add_executor_job, []

    async def ex(fn, *args):
        if getattr(fn, "__name__", "") == "_floor_moves":
            seen.append(args[0])
            cal.data.setdefault("points", []).append({"id": "late", "map_id": "n1", "x_m": 2.0, "y_m": 2.0, "label": "late"})
            mdl.data["map_transforms"]["n1"]["origin_x_m"] += 1.0
            try:
                return await real(fn, *args)
            finally:
                cal.data["points"].pop()
                mdl.data["map_transforms"]["n1"]["origin_x_m"] -= 1.0
        return await real(fn, *args)
    h.async_add_executor_job = ex
    assert changes(_call(S.ws_scan_correct_preview, h, conn, scan_id="s3")) == ref
    copy_of = seen[0].data[DOMAIN]
    assert seen[0] is not h and copy_of[DATA_MODEL] is not mdl and copy_of[DATA_CALIBRATION] is not cal
    was = copy_of[DATA_MODEL].map_transform("n1")["origin_x_m"]
    mdl.data["map_transforms"]["n1"]["origin_x_m"] += 1.0
    assert copy_of[DATA_MODEL].map_transform("n1")["origin_x_m"] == was


def test_rooms_the_upload_placed_a_scan_over_together_stand_for_a_pick(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review A2: an open-plan scan left to PadSpan, placed over the kitchen and dining room together, is checked against
    them together, never the kitchen alone (that said [1.0, 1.13], match 1.0, no warning; truly [0.85, 0.8])."""
    h, conn, mdl, ms, cal = _together(monkeypatch, tmp_path, disk)
    sm = ms.get_map("s3")
    sm["scan"]["room_pick"] = None
    sm["scan"]["placed"] = {"fit": True, "room": None, "rooms": ["Kitchen", "Dining"], "picked": False}
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["room"] == "Kitchen + Dining" and p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01), p
    assert "pick" not in p and p["rooms"][0]["picked"] is False, "found by the placing, never said to be the owner's pick"
    words = S.report_words(_run(S._prepare(h, "s3", None, None, None, None, None)), None, False)  # noqa: SLF001
    assert "pick_used" not in words and "pick_several" not in words, words


@pytest.mark.parametrize("far", [0.0, 20.0])
@pytest.mark.parametrize("deg", [1.0, 10.0])
def test_plans_corrected_together_keep_meeting_whatever_their_turn_or_distance(monkeypatch, tmp_path, disk, far, deg):  # noqa: F811
    """Review A3 (one transform model): a plan turned a little takes the floor's factors on its own axes; turned more,
    one scale, its rooms' middle where the floor's mapping takes it, never about the house's origin. The two plans still
    meet where they met (they met within a few cm; the old way pulled them 17-24 cm apart, 0.9 m 20 m from the origin)."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    for mid in ("n1", "g1"):
        mdl.data["map_transforms"][mid]["origin_x_m"] += far
    mdl.data["map_transforms"]["g1"]["rotation_rad"] = math.radians(deg)
    for n in ("Kitchen", "Dining"):
        mid = "n1" if n == "Kitchen" else "g1"
        _room(h, n, S._on_plan(mdl.map_transform(mid), ms.get_map(mid)["room_bounds"][n]["points"]))  # noqa: SLF001
    def seam() -> float:
        k = S._on_plan(mdl.map_transform("n1"), ms.get_map("n1")["room_bounds"]["Kitchen"]["points"])  # noqa: SLF001
        d = S._on_plan(mdl.map_transform("g1"), ms.get_map("g1")["room_bounds"]["Dining"]["points"])  # noqa: SLF001
        return max(min(math.dist(a, b) for b in (d[0], d[3])) for a in (k[1], k[2]))
    was = seam()
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["floor"]["mode"] == "together", p
    out = _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", accept_warning=True)
    assert out["ok"] is True, out
    # As far apart as they were, the floor a little smaller: never more than the turned plan's one scale moves a corner.
    assert seam() < was + 0.05, (deg, far, was, seam())


def test_plans_corrected_each_by_their_own_rooms_stay_together(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review B2: each plan placed from the one scan placement after its own factors, never scaled about its own rooms'
    middle (that left the two 0.5 m apart); its rooms' cover measured as they end up."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk, rooms=[(None, _RECT(3.4, 2.4)), (None, [[3.4, 0], [5.95, 0], [5.95, 2.4], [3.4, 2.4]])])
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["floor"]["mode"] == "each" and all(q["match"] > 0.95 for q in p["floor"]["plans"]), p["floor"]
    assert _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", turns={"g1": False},
                      lay=p["lays"][0]["lay"])["ok"] is True     # the way the kitchen's part lies on the kitchen
    k = S._on_plan(mdl.map_transform("n1"), ms.get_map("n1")["room_bounds"]["Kitchen"]["points"])  # noqa: SLF001
    d = S._on_plan(mdl.map_transform("g1"), ms.get_map("g1")["room_bounds"]["Dining"]["points"])  # noqa: SLF001
    assert math.dist(k[1], d[0]) < 0.03 and math.dist(k[2], d[3]) < 0.03, (k, d)
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.01), "the first plan as its own fit has it"


def test_a_stale_pointer_undoes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review C1: the other plan's pointer is followed only where the correction it points at lists that plan; a plan's
    correction written over drops what pointed at it."""
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    assert _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")["ok"] is True
    led = mdl.data[S.LEDGER]
    led["n1"] = {**led["n1"], "floor": {"mode": "together", "plans": ["n1"]}}      # a correction no longer listing g1
    assert S._led_head(led, "g1") == ("g1", None)  # noqa: SLF001
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="g1")["code"] == "nothing"
    S._drop_pointers(led, "n1")  # noqa: SLF001
    assert "g1" not in led


def test_a_whole_floor_outline_with_its_partitions_is_no_one_room_whatever_its_lines_order():
    """Review B3: a whole floor's DXF reads as one outline round its partitions (12 x 9 m, eight rooms); it is of several
    rooms, so a single room picked can't take it; and the outline is the floor's whatever order its lines come in."""
    walls = [_ln(C, (0, 0), (4000, 0)), _ln(C, (4000, 0), (8000, 0)), _ln(C, (8000, 0), (12000, 0)), _ln(C, (12000, 0), (12000, 9000)),
             _ln(C, (12000, 9000), (0, 9000)), _ln(C, (0, 9000), (0, 0))]
    walls += [_ln(C, (4000, 0), (4000, 9000)), _ln(C, (8000, 0), (8000, 9000)), _ln(C, (0, 4500), (12000, 4500)), _ln(C, (2000, 4500), (2000, 9000))]
    outlines = set()
    for seed in range(6):
        order = walls[:]
        random.Random(seed).shuffle(order)
        p = PF.parse_plan_file(_dxf(order))
        outlines.add(frozenset(_corners(p)))
        assert RP.one_room(RP.plan_frame(p)) is False
    assert outlines == {frozenset({(0.0, 0.0), (12.0, 0.0), (12.0, -9.0), (0.0, -9.0)})}, outlines
    # And as a real scan gives it (review B1): walls ending where others meet, a few centimetres off.
    for p in _each_way(walls):
        assert _about(p, 108.0) and len(p["rooms"][0]["points_m"]) == 4 and RP.one_room(RP.plan_frame(p)) is False, p["outline"]


# ═══ review 2026-12-22 B4: one room or several, by the rooms its walls enclose ═══

def _two_rooms(share: float, door: bool) -> list:
    """Two rooms side by side, 4 m and 3 m wide, sharing a wall `share` long (metres, y up); `door`: a 0.8 m doorway in
    that wall."""
    walls = _rect(0, 0, 7, share)
    walls += [((4, 0), (4, share / 2 - 0.4)), ((4, share / 2 + 0.4), (4, share))] if door else [((4, 0), (4, share))]
    return walls


@pytest.mark.parametrize("share,door", [(2.5, False), (3.0, False), (4.0, False), (3.0, True), (4.0, True)],
                         ids=["2.5m", "3m", "4m", "3m-door", "4m-door"])
def test_two_rooms_sharing_a_wall_are_two_rooms_whatever_its_length(share, door):
    """Review 2026-12-22 B4: a scan of two rooms sharing a wall read as one room where the wall was under 5 m (a length of
    wall inside the outline decided). A wall dividing the outline into two rooms makes it two, whatever its length, with
    a doorway in it or not; the outline round both stays as it was (by design), noisy and turned too."""
    for p in _each_way(_m(_two_rooms(share, door))):
        assert _about(p, 7 * share), p["outline"]
        assert RP.one_room(RP.plan_frame(p)) is False, (share, door)
        assert PF.rooms_within(p["rooms"][0]["points_m"], [(w["a_m"], w["b_m"]) for w in p["walls"]]) == 2


def _shared_wall(gaps: list) -> list:
    """The 4 x 3 m and 3 x 3 m rooms side by side (metres, y up), their shared wall at x 4 with openings at `gaps`
    [(from, to)] along it (y)."""
    walls, y = _rect(0, 0, 7, 3), 0.0
    for g0, g1 in sorted(gaps):
        if g0 > y:
            walls.append(((4, y), (4, g0)))
        y = g1
    return walls + ([((4, y), (4, 3))] if y < 3 else [])


_DOORS = [(at, w) for w in (0.7, 0.9, 1.2, 1.45) for at in (0.0, 0.05, 0.1, 0.3, 0.6, 1.0, round(3 - w - 0.3, 2), round(3 - w, 2))]


@pytest.mark.parametrize("at,width", _DOORS, ids=[f"{w}m-at-{at}" for at, w in _DOORS])
def test_two_rooms_stay_two_wherever_the_door_in_their_shared_wall_is(at, width):
    """Review of 0.38.382, B1: a door hung at one end of the wall two rooms share (against the outer wall, the usual
    place) left the shared wall stopping short of a wall, not of another wall's end, and the rooms read as one. A wall
    stopping short of another, in its own line, by no more than the widest opening between rooms (PASSAGE_M, a double
    doorway) has a doorway there: two rooms wherever the door is along the wall, and whatever its width up to that."""
    walls = _shared_wall([(at, at + width)])
    assert PF.rooms_within([[0, 0], [7, 0], [7, 3], [0, 3]], walls) == 2, (at, width)
    fr = {"rooms": [{"points_m": [[0, 0], [7, 0], [7, 3], [0, 3]]}], "walls": [[list(a), list(b)] for a, b in walls]}
    assert RP.one_room(fr) is False


@pytest.mark.parametrize("gaps,rooms", [([(0.0, 0.9), (2.1, 3.0)], 2), ([(0.0, 0.8), (1.2, 2.0)], 2), ([(0.3, 2.7)], 1), ([(0.0, 2.0)], 1),
                                        ([(1.0, 3.0)], 1)], ids=["door-each-end", "two-doors", "opening-2.4m", "opening-2m-at-end", "opening-2m-at-top"])
def test_two_doors_keep_two_rooms_and_an_opening_wider_than_a_double_doorway_makes_one(gaps, rooms):
    """The same rule at its edges: two doors in the shared wall are still two rooms; an opening wider than PASSAGE_M
    (1.5 m), wherever it is, makes them one open-plan room."""
    assert PF.rooms_within([[0, 0], [7, 0], [7, 3], [0, 3]], _shared_wall(gaps)) == rooms


@pytest.mark.parametrize("at", [0.0, 0.2, 2.1], ids=["at-the-bottom-end", "near-the-bottom-end", "at-the-top-end"])
def test_a_door_at_the_end_of_the_shared_wall_reads_two_rooms_from_a_real_scan(at):
    """...read from a DXF as real scans give it: noisy, turned, walls in pieces."""
    for p in _each_way(_m(_shared_wall([(at, at + 0.9)]))):
        assert _about(p, 21.0), p["outline"]
        assert RP.one_room(RP.plan_frame(p)) is False, at


@pytest.mark.parametrize("inside", ["island", "stub", "island-and-stub"], ids=["island", "stub", "island-and-stub"])
def test_a_room_with_an_island_or_a_stub_inside_is_one_room(inside):
    """The same rule from the other side: walls inside a room that divide nothing (a kitchen island, 2.4 x 1 m, its 6.8 m
    of wall all inside; a half wall standing off one wall) leave it one room, so a room picked for it takes it. By a
    length of wall inside, the island made the kitchen several rooms."""
    walls = _rect(0, 0, 6, 5)
    if "island" in inside:
        walls += _rect(1.8, 2.0, 4.2, 3.0)
    if "stub" in inside:
        walls.append(((0, 4.0), (1.2, 4.0)))
    for p in _each_way(_m(walls)):
        assert _about(p, 30.0), p["outline"]
        assert RP.one_room(RP.plan_frame(p)) is True, inside


def test_a_rooms_glimpse_through_its_doorway_makes_no_second_room():
    """Walls seen through a doorway, outside the outline, are no part of what it holds."""
    walls = [((0, 0), (1.0, 0)), ((1.9, 0), (3, 0))] + _rect(0, 0, 3, 4)[1:] + [((0.4, -2.0), (2.5, -2.0)), ((0.4, -2.0), (0.4, -0.5))]
    for p in _each_way(_m(walls)):
        assert _about(p, 12.0), p["outline"]
        assert RP.one_room(RP.plan_frame(p)) is True
