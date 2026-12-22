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
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import plan_file_import as PF
from custom_components.padspan_ha import roomplan_import as RP
from custom_components.padspan_ha import scan_correct as S
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_plan_file_import import _b64, _door, _dxf, _ln, _pl
from tests.test_scale_nudge import _house as _upload_house
from tests.test_scan_correct import _CORNERS, _everything, _hand_apply, _hand_preview, _house, _tie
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


def _room_with_gap(behind: list) -> list[list]:
    """A 6 x 5 m room (mm, y up) whose left wall has a 1.1 m gap (y 2.0 to 3.1 m), and these walls behind it."""
    return [_ln(C, (0, 0), (6000, 0)), _ln(C, (6000, 0), (6000, 5000)), _ln(C, (6000, 5000), (0, 5000)), _ln(C, (0, 5000), (0, 3100)),
            _ln(C, (0, 2000), (0, 0))] + behind


def test_a_gap_with_a_wall_close_behind_is_a_recess_not_a_passage():
    """Research 2026-12-21 (width is the wrong test): an alcove or a chimney recess is as narrow as a passage but has a
    wall close behind it, where a doorway has a room."""
    passage = PF.parse_plan_file(_dxf(_room_with_gap([])))
    assert passage["outline"]["gaps"] == 1 and [o["kind"] for o in passage["openings"]] == ["opening"], "nothing behind: a passage, closed"
    hall = PF.parse_plan_file(_dxf(_room_with_gap([_ln(C, (-1000, 6000), (-1000, -1000))])))
    assert hall["outline"]["gaps"] == 1, "a wall behind that runs on past the gap both ways: a hall beyond, still a passage"
    # A shallow alcove, its back wall 0.8 m behind and its two short side walls missed: the outline goes round it.
    alcove = PF.parse_plan_file(_dxf(_room_with_gap([_ln(C, (-800, 3100), (-800, 2000))])))
    assert alcove["outline"] == {"closed": True, "gaps": 0, "widest_m": 0.0} and alcove["openings"] == [], alcove["outline"]
    assert {(-0.8, -3.1), (-0.8, -2.0), (0.0, -3.1), (0.0, -2.0)} <= _corners(alcove), "the alcove is part of the room"
    # A deep recess (1.2 m), reached only by more gaps: not bridged, the outline left open and said why.
    deep = PF.parse_plan_file(_dxf(_room_with_gap([_ln(C, (-1200, 3100), (-1200, 2000))])))
    assert deep["rooms"] == [] and deep["outline"] == {"closed": False, "why": "recess"}, deep["outline"]


def test_a_window_standing_in_a_gap_closes_it_as_glass_not_an_opening():
    win = [_pl("WINDOWS", [(-60, 2000), (60, 2000)]), _pl("WINDOWS", [(-60, 3100), (60, 3100)]), _pl("WINDOWS", [(0, 2000), (0, 3100)])]
    p = PF.parse_plan_file(_dxf(_room_with_gap(win)))
    assert len(p["rooms"]) == 1 and p["outline"]["gaps"] == 1
    assert [o["kind"] for o in p["openings"]] == ["window"], "a full-height window: glass, the outline closed as by a wall"


def test_an_angled_wall_keeps_its_angle_and_a_wall_arriving_twice_is_one_partition():
    """No squaring (research 2026-12-21): a 45 degree corner wall stays at 45 degrees. A wall between two scanned rooms
    comes from each side, twice: it is a partition inside the outline, never a stray."""
    chamfer = [_ln(C, (0, 0), (5000, 0)), _ln(C, (5000, 0), (6000, 1000)), _ln(C, (6000, 1000), (6000, 4000)), _ln(C, (6000, 4000), (0, 4000)),
               _ln(C, (0, 4000), (0, 0))]
    p = PF.parse_plan_file(_dxf(chamfer))
    assert {(5.0, 0.0), (6.0, -1.0)} <= _corners(p) and (6.0, 0.0) not in _corners(p)
    two = [_ln(C, (0, 0), (8000, 0)), _ln(C, (8000, 0), (8000, 4000)), _ln(C, (8000, 4000), (0, 4000)), _ln(C, (0, 4000), (0, 0)),
           _ln(C, (4000, 0), (4000, 4000)), _ln(C, (4100, 4000), (4100, 0))]
    p = PF.parse_plan_file(_dxf(two))
    assert _corners(p) == {(0.0, 0.0), (8.0, 0.0), (8.0, -4.0), (0.0, -4.0)} and p["outline"]["closed"] is True


def test_a_door_standing_in_the_passage_is_that_door_and_no_opening_besides():
    p = PF.parse_plan_file(_dxf(_open_plan(door=True)))
    assert len(p["rooms"]) == 1 and p["outline"]["gaps"] == 1
    assert [o["kind"] for o in p["openings"]] == ["door"], p["openings"]


def test_a_clean_ring_reads_as_before():
    """Walls that meet all round: the same room, no passage, no opening added; a stub left off it as no wall of it."""
    for stub in (False, True):
        p = PF.parse_plan_file(_dxf(_open_plan(gap=False, stub=stub)))
        assert _corners(p) == {(0.0, 0.0), (9.0, 0.0), (9.0, -7.0), (3.0, -7.0), (3.0, -5.0), (0.0, -5.0)}
        assert p["outline"] == {"closed": True, "gaps": 0, "widest_m": 0.0} and p["openings"] == []
        assert not any("open passage" in w for w in p["warnings"])
    # The ring starts at the file's first wall on it, the way it is drawn: as the old chain read it, point for point.
    assert p["rooms"][0]["points_m"][0] == [9.0, 0.0]


def test_a_gap_wider_than_a_doorway_is_still_refused_and_says_how_wide():
    walls = [_ln(C, (0, 0), (9000, 0)), _ln(C, (9000, 0), (9000, 7000)), _ln(C, (9000, 7000), (0, 7000)), _ln(C, (0, 7000), (0, 3000))]
    p = PF.parse_plan_file(_dxf(walls))
    assert p["rooms"] == [] and p["outline"] == {"closed": False, "why": "gap", "gap_m": 3.0}
    assert p["warnings"] == ["No rooms with a usable outline were found in this file"]
    assert [o for o in p["openings"] if o["kind"] == "opening"] == []


def test_walls_outside_the_outline_make_it_no_room():
    """A ring that is one room of a floor whose other rooms lie outside it (more wall outside than STRAY_SHARE) is no
    room; a floor's inner walls inside its outline are its partitions."""
    room = [_ln(C, (0, 0), (4000, 0)), _ln(C, (4000, 0), (4000, 3000)), _ln(C, (4000, 3000), (0, 3000)), _ln(C, (0, 3000), (0, 0))]
    far = [_ln(C, (8000, 0), (14000, 0)), _ln(C, (14000, 0), (14000, 5000))]
    p = PF.parse_plan_file(_dxf(room + far))
    assert p["rooms"] == [] and p["outline"] == {"closed": False, "why": "stray"}
    walls = [_ln(C, (0, 0), (12000, 0)), _ln(C, (12000, 0), (12000, 9000)), _ln(C, (12000, 9000), (0, 9000)), _ln(C, (0, 9000), (0, 0))]
    walls += [_ln(C, (x, 0), (x, 9000)) for x in (3000, 6000, 9000)] + [_ln(C, (0, 4500), (12000, 4500))]
    p = PF.parse_plan_file(_dxf(walls))
    assert _corners(p) == {(0.0, 0.0), (12.0, 0.0), (12.0, -9.0), (0.0, -9.0)}, "the floor's outline, its partitions inside"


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
    words = S.report_words(S._prepare(h, "s3", None, None, None, None, None), None, False)  # noqa: SLF001
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and (p["map_id"], p["room"]) == ("n1", "Kitchen + Dining"), p
    assert p["pick"] == {"room": "Kitchen + Dining", "state": "traced"} and p["rooms"][0]["picked"] is True
    assert p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01) and p["fit"]["match"] > 0.95 and "warning" not in p
    assert p["outline"]["options"] == ["drawn"] and p["outline"]["chosen"] == "drawn", "each room keeps its own outline"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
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
                       ({"source": "dxf", "outline": {"closed": False, "why": "stray"}}, "more of its walls stand outside the outline"),
                       ({"source": "dxf", "outline": {"closed": False, "why": "recess"}}, "a wall close behind it, as an alcove, a bay or a chimney recess")):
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
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
    assert out["ok"] is True and [q["map_id"] for q in out["plans"]] == ["n1", "g1"], out
    assert _scales(mdl, "n1") == pytest.approx([8.5, 6.4, 0.675, 0.5], abs=0.01)
    assert _scales(mdl, "g1") == pytest.approx([5.44, 3.84, 4.925, 0.5], abs=0.01)
    assert mdl.data[S.LEDGER]["g1"] == {"with": "n1", "room": "Kitchen + Dining", "at": mdl.data[S.LEDGER]["n1"]["at"]}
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
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", leave_plans=["g1"])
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


def test_a_whole_floor_scan_placed_with_nothing_picked_finds_its_rooms(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _floor(monkeypatch, tmp_path, disk)
    ms.get_map("s3")["scan"]["room_pick"] = None
    mdl.data["map_transforms"]["s3"].update({"origin_x_m": 1.525, "origin_y_m": 1.3})      # where it truly lies
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["room"] == "Kitchen + Dining" and {q["map_id"] for q in p["floor"]["plans"]} == {"n1", "g1"}, p
    assert "pick" not in p and p["rooms"][0]["suggested"] is True
