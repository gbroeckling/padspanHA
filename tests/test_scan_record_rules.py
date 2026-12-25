"""The week review's rules for room scans' records, storeys and presses (review 2026-12-22, scan-structure findings 1.1,
1.2, 2.1, 2.2 and 3.1), each held as a rule over several cases, not one sample:

  A record speaks only while its plan is on the house (scan_history.in_force). A record whose plan is gone is history:
  no reader of the records takes evidence or a default from it (floor stacking, the place's model and its line-up,
  "builds on the ones before", the storeys an upload remembers, a plan's own record), wherever it stood. Among the
  records in force, no list order decides: the scans of both storeys are weighed together.

  A file's storeys go on the house's floors by what is measured (their heights) and, where nothing is, by their order
  among the storeys that hold something: a storey with nothing on it never shifts the others.

  Move, its Undo and Take go ahead only on what their card showed (scan_history.same_as_shown): when the server works
  out something else now, the press is refused and nothing is written.

Made-up floors, records and scans only (the builders of tests/test_floor_stack.py, test_scan_history.py,
test_scan_storeys.py and test_roomplan_import.py). No real house data.
"""
from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import pytest

from custom_components.padspan_ha import floor_stack as FS
from custom_components.padspan_ha import plan_file_import as PF
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
from tests.test_roomplan_import import _bytes, _scanned_room

_PKG = Path(SH.__file__).parent


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _fracs(rooms, w, d):
    """Rooms' edges as a record keeps lines: fractions of a picture w by d metres, [ax, ay, bx, by]."""
    return [[P[i - 1][0] / w, P[i - 1][1] / d, P[i][0] / w, P[i][1] / d] for P in rooms for i in range(len(P))]


def _t(x=0.0, w=10.0, d=8.0):
    return {"origin_x_m": x, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": w, "scale_y_m": d}


# ═══ A record whose plan is gone is history: no reader takes evidence from it ═══════════════════════════════════

_LOWER = [_rect(0, 0, 5, 8), _rect(5, 0, 10, 8)]
_UPPER_DRAWN = [_rect(0.4, 0, 5.4, 8), _rect(5.4, 0, 10.4, 8)]       # the upper floor drawn 0.4 m right of where it is
_LEVELS = [{"id": "story_0", "name": "Storey 1", "n": 1, "elevation_m": 0.0}, {"id": "story_1", "name": "Storey 2", "n": 2, "elevation_m": 2.8}]


def _two_storey_record(i, map_id, at, placement):
    """A scan of both storeys drawn on Main: its upper storey's walls lie over the lower floor's (the floors truly stack)."""
    return {"id": f"imp_{i}", "map_id": map_id, "at": at, "name": f"Scan {i}", "floor_id": "main", "level": _LEVELS[0], "levels": _LEVELS,
            "other_storeys": [{**_LEVELS[1], "walls": _fracs(_LOWER, 10.0, 8.0)}], "placement": placement, "rooms": [], "outlines": [],
            "s3": {"walls": []}}


def _stack_input(records, plans):
    return {"floors": [{"id": "main", "name": "Main", "storey": 0, "base_m": 0.0}, {"id": "upper", "name": "Upper", "storey": 1, "base_m": 2.8}],
            "rooms": [{"floor_id": "main", "points": P, "stairwell": False} for P in _LOWER]
            + [{"floor_id": "upper", "points": P, "stairwell": False} for P in _UPPER_DRAWN],
            "snap": {"stored": {r["id"]: r for r in records}, "places": {}, "maps": {m: {"id": m, "kind": "scan"} for m in plans},
                     "t": {m: _t() for m in plans}, "cache": {}}}


@pytest.mark.parametrize("stale_at", ["2026-12-01T00:00:00Z", "2026-12-30T00:00:00Z"])
def test_floor_stacking_takes_nothing_from_a_record_whose_plan_is_gone(stale_at):
    """2.1, the reviewer's own case: one good scan of both storeys says move the upper floor 0.4 m left. A record of a
    deleted plan, standing 0.8 m off, older or newer, changes nothing (it gave -1.2 m when it was the older)."""
    good = _two_storey_record(2, "good", "2026-12-15T00:00:00Z", _t())
    stale = _two_storey_record(1, "gone", stale_at, _t(-0.8))
    (alone,) = FS._check_all(_stack_input([good], ["good"]))  # noqa: SLF001
    (both,) = FS._check_all(_stack_input([stale, good], ["good"]))  # noqa: SLF001
    assert alone["source"] == "scan" and alone["suggest"]["shift_m"] == pytest.approx([-0.4, 0.0], abs=0.03)
    assert both == alone
    # Its plan back (a backup restored with it): it speaks again, and the two scans disagree, so neither moves the floor.
    restored = _stack_input([stale, good], ["good", "gone"])
    restored["snap"]["t"]["gone"] = _t(-0.8)
    (back,) = FS._check_all(restored)  # noqa: SLF001
    assert back["source"] != "scan" and back["sources"]["scan"]["verdict"] == "unsure"


def test_the_scans_of_both_storeys_are_weighed_together_never_by_their_order():
    """2.1's other half: every scan in force speaks. Two that agree (within AGREE_M) give the newest's move whichever
    is listed first; two that disagree give no move from the scans, and the pair says they disagree."""
    edges = lambda rooms: [[P[i - 1], P[i]] for P in rooms for i in range(len(P))]  # noqa: E731
    up = {"id": "upper", "name": "Upper", "rooms": _UPPER_DRAWN, "stairwells": [], "scans": []}
    scan = lambda at, dx: {"at": at, "other": {"upper": [[[a[0] + dx, a[1]], [b[0] + dx, b[1]]] for a, b in edges(_LOWER)]}}  # noqa: E731
    for order in ((scan("1", 0.0), scan("2", 0.1)), (scan("2", 0.1), scan("1", 0.0))):
        p = FS.check_pair({"id": "main", "name": "Main", "rooms": _LOWER, "stairwells": [], "scans": list(order)}, up)
        assert p["source"] == "scan" and p["suggest"]["shift"] == pytest.approx([-0.3, 0.0], abs=0.03), "the newest of two that agree"
    for order in ((scan("1", 0.0), scan("2", -0.8)), (scan("2", -0.8), scan("1", 0.0))):
        p = FS.check_pair({"id": "main", "name": "Main", "rooms": _LOWER, "stairwells": [], "scans": list(order)}, up)
        assert p["sources"]["scan"]["verdict"] == "unsure" and p["source"] != "scan"
        assert not p["source"] or "scan" in p["disagree"], "a disagreement is said, so a move asks first"


def _room_record(i, map_id, at, placement):
    return {"id": f"imp_{i}", "map_id": map_id, "at": at, "name": f"Kitchen scan {i}", "floor_id": "main", "rooms": ["Kitchen"],
            "placement": placement, "place": "imp_1", "outlines": [[[0, 0], [1, 0], [1, 1], [0, 1]]],
            "s3": {"walls": [{"w": q} for q in _fracs([_rect(0, 0, 4, 3)], 4.0, 3.0)]}}


def test_the_place_lines_up_on_no_record_whose_plan_is_gone_and_lists_it_as_history():
    """1.2 and 1.3: the place's first scan was lined up by hand and its plan then deleted. Its record still holds where it
    stood at its upload, 0.5 m off. The place is built from the scans on the house only: the later scan is lined up on
    nothing of it (so a Take would carry no stale offset), and the deleted one is listed as history."""
    gone = _room_record(1, "gone", "2026-12-01T00:00:00Z", _t(0.5, 4.0, 3.0))
    live = _room_record(2, "live", "2026-12-02T00:00:00Z", _t(0.0, 4.0, 3.0))
    snap = {"stored": {r["id"]: r for r in (gone, live)}, "places": {}, "maps": {"live": {"id": "live", "kind": "scan", "fit": True}},
            "t": {"live": _t(0.0, 4.0, 3.0)}, "cache": {}}
    every = SH._records_of(snap)  # noqa: SLF001
    model = SH.place_model(snap, next(r for r in every if r["id"] == "imp_2"), every)
    assert [x["id"] for x in model["scans"]] == ["imp_2"] and [x["id"] for x in model["gone"]] == ["imp_1"]
    assert model["moves"]["imp_2"] == (0.0, (0.0, 0.0), (0.0, 0.0)), "lined up on nothing that is gone"
    assert SH._linked(every, every[-1], snap) == [], "a scan whose plan is gone is no later scan's older twin"  # noqa: SLF001
    assert SH._where_s(snap, gone) is None, "it stands nowhere, never where it was added"  # noqa: SLF001
    with pytest.raises(SH.Refused):
        SH._find(every, "gone", snap["maps"])  # noqa: SLF001
    # Its plan back (a backup restored with it): it is one of the place's scans again.
    snap["maps"]["gone"], snap["t"]["gone"] = {"id": "gone", "kind": "scan", "fit": True}, _t(0.5, 4.0, 3.0)
    assert [r["id"] for r in SH._linked(every, every[-1], snap)] == ["imp_1"]  # noqa: SLF001


def test_in_force_is_the_plan_being_there_and_nothing_else():
    assert SH.in_force({"map_id": "a"}, {"a"}) and SH.in_force({"map_id": "a"}, {"a": {}})
    assert not SH.in_force({"map_id": "a"}, set()) and not SH.in_force({"map_id": None}, {None}) and not SH.in_force(None, {"a"})


def _storey_house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_storeys import _upload_house
    return _upload_house(monkeypatch, tmp_path, disk)


def test_a_wrong_storey_pick_is_never_reused_once_its_plan_is_deleted(monkeypatch, tmp_path, disk):  # noqa: F811
    """1.1: the owner adds a scan of two storeys on Main and picks the wrong storey, deletes the plan, and adds the same
    file on Main again: he is asked again, never handed his wrong pick unasked; its record is kept, as history."""
    from tests.test_scan_storeys import _b64, _two_storeys
    h, conn, mdl, ms, cal = _storey_house(monkeypatch, tmp_path, disk)
    wrong = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_two_storeys()), level="story_1", name="")
    assert wrong["ok"] is True and wrong["storeys"]["level"]["id"] == "story_1"
    assert SH.record_of(h, wrong["map"]["id"])["level"]["id"] == "story_1"
    _run(ms.async_delete_map(wrong["map"]["id"]))
    assert SH.record_of(h, wrong["map"]["id"]) is None and len(SH._stored(SH._hist(h))) == 1, "kept, as history only"  # noqa: SLF001
    assert SH.storey_links(h) == {}
    again = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_two_storeys()), name="")
    assert again["ok"] is False and again["code"] == "pick_level", "asked again"
    right = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_two_storeys()), level="story_0", name="")
    assert right["ok"] is True
    up = _call(WM.ws_maps_scan_create, h, conn, floor_id="upper", file_base64=_b64(_two_storeys()), name="")
    assert up["ok"] is True and up["storeys"]["level"]["id"] == "story_1", "the pick in force is the one remembered"


def test_every_reader_of_the_records_is_one_that_asks_in_force():
    """The rule's reach, walked: every function that reads the records' store (scan_history's _stored, _records_of,
    record_of, storey_links; floor_stack and scan_stairs through scan_history) is named here with how it keeps the rule.
    A new reader fails here until it is named, with its way of asking in_force (or why it decides nothing)."""
    asks = {
        ("scan_history.py", "storey_links"): "in_force on each record; a link only where every record in force agrees",
        ("scan_history.py", "record_of"): "in_force: a plan's own record, only while the plan is there",
        ("scan_history.py", "_snapshot"): "copies the records for the readers off the loop; decides nothing",
        ("scan_history.py", "records"): "every record as history; decides nothing",
        ("scan_history.py", "_link_new"): "_linked, which skips a record not in force on either side",
        ("scan_history.py", "_built_on"): "place_model and _place_scans: only records in force",
        ("scan_history.py", "history"): "in_force: Library rows and the scans each place counts",
        ("scan_history.py", "_work"): "_find and _place_scans: only records in force",
        ("scan_history.py", "_every"): "hands every record to callers that ask _find and _place_scans",
        ("scan_history.py", "undo"): "after _find (in force): only that its answer is stored",
        ("scan_history.py", "async_arkit_now"): "record_of",
        ("floor_stack.py", "floors_of"): "in_force on each record before it speaks",
        ("scan_stairs.py", "_measured"): "record_of",
        ("ws_maps.py", "ws_maps_scan_create"): "storey_links: the storeys an upload remembers, from records in force only",
    }
    readers = set()
    for p in sorted(_PKG.glob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for n in ast.walk(fn):
                own = p.name == "scan_history.py" and isinstance(n, ast.Name) and n.id in ("_stored", "_records_of", "record_of")
                via = isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "SH" \
                    and n.attr in ("_stored", "_records_of", "record_of", "storey_links", "KEY")
                if own or via:
                    readers.add((p.name, fn.name))
    # floor_stack's move and its Undo read the records to carry them with the floor (as history too), never as evidence.
    carried = {("floor_stack.py", "_records_on"), ("floor_stack.py", "move_floor")}
    assert readers - carried - set(asks) == set(), "a reader of the records that isn't named with how it asks in_force"
    assert set(asks) - readers == set(), "named, but no longer a reader: take it off"


# ═══ A storey with nothing on it never shifts the others ═══════════════════════════════════════════════════════

_THREE = [{"id": "main", "name": "Main", "base_m": 0.0, "storey": 0}, {"id": "upper", "name": "Upper", "base_m": 2.8, "storey": 1},
          {"id": "attic", "name": "Attic", "base_m": 5.6, "storey": 2}]


def _held(ns, heights):
    return [{"id": f"story_{n - 1}", "name": f"Storey {n}", "n": n, "elevation_m": h} for n, h in zip(ns, heights)]


@pytest.mark.parametrize("ns", [(1, 2, 3), (1, 3, 4), (2, 3, 5), (1, 2, 4), (3, 6, 9)])
@pytest.mark.parametrize("heights", [(0.0, 2.7, 5.5), (None, None, None)])
@pytest.mark.parametrize("drawn,on", [(0, "main"), (1, "upper"), (2, "attic")])
def test_a_storey_with_nothing_on_it_never_shifts_the_others(ns, heights, drawn, on):
    """Whatever storeys of the file held nothing (the gaps in n: before, between or after), with or without heights, the
    three that hold something go on Main, Upper and Attic, from whichever of them is drawn."""
    held = _held(ns, heights)
    got = {o["id"]: o["floor_id"] for o in SH.storey_floors(_THREE, held, held[drawn]["id"], on)}
    want = {lv["id"]: f["id"] for lv, f in zip(held, _THREE) if lv is not held[drawn]}
    assert got == want


def test_the_reviewers_scan_kitchen_a_chair_on_the_stairs_and_the_bedroom():
    """3.1, run through the file reader: the chair's storey (nothing to draw) is dropped, and the bedroom storey goes on
    the floor above Main, not two floors up; floor stacking reads it the same way."""
    down = _scanned_room(0.0, 0.0, story=0)
    mid = _scanned_room(0.0, 0.0, story=1, below=-2.0)
    for k in ("walls", "floors", "doors", "windows", "openings"):
        mid[k] = []
    up = _scanned_room(0.0, 0.0, story=2, below=-1.3)
    p = PF.parse_plan_file(_bytes({"rooms": [down, mid, up], "sections": []}), level="story_0", floor_id="main")
    assert [lv["id"] for lv in p["levels"]] == ["story_0", "story_2"]
    for order in (_THREE[:2], _THREE):
        (bed,) = SH.storey_floors(order, SH._levels_said(p), p["level"], "main")  # noqa: SLF001
        assert bed["id"] == "story_2" and bed["floor_id"] == "upper" and bed["height_differs"] is False
    # Floor stacking, from that scan's record: its bedroom storey's walls are judged against Upper.
    levels = SH._levels_said(p)  # noqa: SLF001
    rec = {"id": "imp_1", "map_id": "s", "floor_id": "main", "level": levels[0], "levels": levels, "at": "2026-12-01T00:00:00Z",
           "other_storeys": [{**levels[1], "walls": _fracs(_LOWER, 10.0, 8.0)}], "placement": _t()}
    inp = _stack_input([rec], ["s"])
    main = next(f for f in FS.floors_of(inp) if f["id"] == "main")
    assert set(main["scans"][0]["other"]) == {"upper"}


def test_a_measured_height_beats_counting_and_counting_stands_where_nothing_is_measured():
    """By height where the file measured it and a floor of the house stands there; else by order among the storeys that
    hold something, said (height_differs) where the heights disagree."""
    held = _held((1, 2), (0.0, 5.5))                                 # the phone went from the kitchen straight to the attic
    assert [o["floor_id"] for o in SH.storey_floors(_THREE, held, "story_0", "main")] == ["attic"]
    assert [o["floor_id"] for o in SH.storey_floors(_THREE, _held((1, 2), (0.0, None)), "story_0", "main")] == ["upper"]
    odd = SH.storey_floors(_THREE, _held((1, 2), (0.0, 4.2)), "story_0", "main")      # between two floors: no floor at it
    assert [(o["floor_id"], o["height_differs"]) for o in odd] == [("upper", True)]
    down = SH.storey_floors(_THREE, _held((1, 2), (0.0, 2.6)), "story_1", "attic")    # drawn on the attic: the storey below
    assert [o["floor_id"] for o in down] == ["upper"]
    assert SH.storey_floors(_THREE, _held((1,), (0.0,)), "story_0", "main") == [], "one storey: no other"


# ═══ A press goes ahead only on what its card showed ═══════════════════════════════════════════════════════════

def test_move_and_its_undo_are_refused_when_the_server_now_works_out_another_than_the_card_showed(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_floor_stack import _house as stack_house
    from tests.test_floor_stack import _move, _undo
    h, conn, mdl, ms, cal = stack_house(monkeypatch, tmp_path, disk)
    (pair,) = _call(FS.ws_floor_stack_check, h, conn)["pairs"]
    assert pair["shown"] and pair["suggest"]["shift_m"] == pytest.approx([-0.4, 0.0], abs=0.03)
    # The evidence changes after the card was shown: the upper floor's rooms redrawn another 0.3 m east.
    for name in ("Office", "Den"):
        pts = [[x + 0.3, y] for x, y in mdl.room_geometry_m()[name]["points_m"]]
        _run(mdl.fabric.async_correct_room("upper", name, {"type": "poly", "points_m": pts}))
    before, n = json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str), len(_backups(tmp_path))
    for shown in (pair["shown"], "", None):
        out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper", **({} if shown is None else {"shown": shown}))
        assert out["ok"] is False and out["code"] == "changed", shown
    assert json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str) == before and len(_backups(tmp_path)) == n, "nothing written, no backup"
    (now,) = _call(FS.ws_floor_stack_check, h, conn)["pairs"]
    assert now["shown"] != pair["shown"] and now["suggest"]["shift_m"] == pytest.approx([-0.7, 0.0], abs=0.03)
    assert _move(h, conn, floor_id="upper")["ok"] is True, "pressed on what the card shows now"
    led = copy.deepcopy(mdl.data[FS.LEDGER])
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper", shown=now["shown"])["code"] == "changed"
    assert mdl.data[FS.LEDGER] == led
    assert _undo(h, conn, floor_id="upper")["ok"] is True


def test_take_is_refused_when_it_would_now_take_another_outline_than_the_card_showed(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _house, _scan, _take, _upload
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, _scan())["map"]["id"]
    sid = _upload(h, conn, _scan(4.3, back_door=True))["map"]["id"]
    (room,) = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["rooms"]
    assert room["can_take"] is True and room["shown"]
    # The place's first scan lined up again by hand, half a metre east, after the card was shown: the place's frame, and
    # so the outline Take would give the Kitchen, moved with it.
    mdl.data["map_transforms"][first]["origin_x_m"] += 0.5
    geo, n = json.dumps(mdl.room_geometry_m(), sort_keys=True), len(_backups(tmp_path))
    for shown in (room["shown"], ""):
        out = _call(SH.ws_scan_rescan_take, h, conn, map_id=sid, room="Kitchen", shown=shown)
        assert out["ok"] is False and out["code"] == "changed"
    assert json.dumps(mdl.room_geometry_m(), sort_keys=True) == geo and len(_backups(tmp_path)) == n, "nothing written, no backup"
    (now,) = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["rooms"]
    assert now["shown"] != room["shown"]
    assert _take(h, conn, sid, room="Kitchen")["ok"] is True, "pressed on what the card shows now"


def test_one_token_rule_for_every_press():
    what = {"turn": 0.0, "shift": [-0.4, 0.0]}
    assert SH.shown_token(what) == SH.shown_token(json.loads(json.dumps(what))) and len(SH.shown_token(what)) == 16
    SH.same_as_shown(SH.shown_token(what), what)
    for shown in (None, "", SH.shown_token({**what, "shift": [-0.41, 0.0]})):
        with pytest.raises(SH.Refused) as err:
            SH.same_as_shown(shown, what)
        assert err.value.code == "changed"
