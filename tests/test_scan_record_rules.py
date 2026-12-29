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


def _outer_functions(trees: dict[str, ast.Module]) -> dict[tuple[str, str], ast.AST]:
    """Each file's functions and its classes' methods, by (file, name): a function nested in one is part of it."""
    out = {}
    for n, t in trees.items():
        for node in t.body:
            for f in ([node] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else
                      [m for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))] if isinstance(node, ast.ClassDef) else []):
                out[(n, f.name)] = f
    return out


COUNTS = {"len", "sum", "bool", "int", "float", "round", "any", "all", "isinstance"}   # a count or a yes is no record


def _records_walk(files: dict[str, str]) -> tuple[set, set, set]:
    """Every function that reaches the stored scan records, found from the DATA, not by names (the review of batch 2,
    C3). The records are reached where they are kept: the store's field (scan_history.KEY, read as KEY or SH.KEY) and the
    snapshot's copy of it ("stored", in scan_history and the modules that import it). A value taken from them is raw, and
    so is anything made from a raw value (assigned, looped over, gathered) and anything a function returns that is raw
    (a carrier: _snapshot, _records_of, _every, ..., found by the walk itself), however the caller reaches it. A value
    stops being raw where it is asked in_force: a comprehension that keeps only records in_force, or a call of a function
    that asks in_force of what it is given and returns nothing raw (a filter: _find, _place_scans, record_of, ...).
    -> (functions that use a raw value: {(file, name)}, carriers, filters). A function nested in another is part of it."""
    # The files that can reach them: scan_history, and those that import it or name its store or its field.
    trees = {n: ast.parse(s) for n, s in files.items() if any(w in s for w in ("scan_history", "DATA_SCAN_HISTORY", SH.KEY))}
    sh = "scan_history.py"
    alias = {n: {a.asname or a.name for x in ast.walk(t) if isinstance(x, ast.ImportFrom) and x.level and x.module is None
                 for a in x.names if a.name == "scan_history"} for n, t in trees.items()}
    funcs = _outer_functions(trees)

    def callee(n, x):
        """The function a call (or a function handed on by name, as to the executor) names: (file, name), or None."""
        f = x.func if isinstance(x, ast.Call) else x
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in alias[n]:
            return (sh, f.attr)
        if isinstance(f, ast.Name) and (n, f.id) in funcs:
            return (n, f.id)
        return None

    def kept(n, x):
        key = x.slice if isinstance(x, ast.Subscript) and isinstance(x.ctx, ast.Load) else \
            x.args[0] if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "get" and x.args else None
        return (isinstance(key, ast.Name) and key.id == "KEY" and n == sh) \
            or (isinstance(key, ast.Attribute) and key.attr == "KEY" and isinstance(key.value, ast.Name) and key.value.id in alias[n]) \
            or (isinstance(key, ast.Constant) and (key.value == SH.KEY or (key.value == "stored" and (n == sh or bool(alias[n])))))

    def in_force_call(x):
        return isinstance(x, ast.Call) and getattr(x.func, "id", getattr(x.func, "attr", None)) == "in_force"

    carriers: set = set()
    filters: set = set()

    def asked(n, x):
        if isinstance(x, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return any(in_force_call(c) for g in x.generators for i in g.ifs for c in ast.walk(i))
        return isinstance(x, ast.Call) and callee(n, x) in filters and callee(n, x) not in carriers

    def handed(n, x):
        """The package function a call runs: its own callee, or the one it hands to the executor (or functools.partial)."""
        if isinstance(x, ast.Call) and getattr(x.func, "attr", getattr(x.func, "id", None)) in ("async_add_executor_job", "partial") and x.args:
            return callee(n, x.args[0])
        return callee(n, x) if isinstance(x, ast.Call) else None

    def live(n, x, out, value=False):
        """x's nodes outside what asks in_force. value: only those its value is made of; a package function's answer is
        made of its own work, so a call of one is a node and nothing under it (raw only when it carries the records)."""
        if not asked(n, x):
            out.append(x)
            if not (value and (handed(n, x) is not None or (isinstance(x, ast.Call) and getattr(x.func, "id", None) in COUNTS))):
                for c in ast.iter_child_nodes(x):
                    live(n, c, out, value)
        return out

    def study(k):
        """(uses a raw value, returns one, asks in_force): with the carriers and filters known so far."""
        n, fn = k[0], funcs[k]
        nodes = live(n, fn, [])
        raw_names: set = set()
        seeds = {id(x) for x in nodes if kept(n, x) or (isinstance(x, ast.Call) and handed(n, x) in carriers - {k})
                 or (isinstance(x, (ast.Name, ast.Attribute)) and callee(n, x) in carriers - {k})}
        flows = []                                   # (the names a value goes into, the live nodes of that value)
        for x in nodes:
            pairs = [(t, x.value) for t in x.targets] if isinstance(x, ast.Assign) else \
                [(x.target, x.value)] if isinstance(x, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and x.value is not None else \
                [(x.target, x.iter)] if isinstance(x, (ast.For, ast.AsyncFor, ast.comprehension)) else []
            for t, v in pairs:
                while isinstance(t, (ast.Subscript, ast.Attribute)):
                    t = t.value
                flows.append(({y.id for y in ast.walk(t) if isinstance(y, ast.Name)}, live(n, v, [], True)))

        def raw(vals):
            return any(id(x) in seeds or (isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load) and x.id in raw_names) for x in vals)
        grew = True
        while grew:
            grew = False
            for names, vals in flows:
                if not names <= raw_names and raw(vals):
                    raw_names |= names
                    grew = True
        returns = any(raw(live(n, x.value, [], True)) for x in nodes if isinstance(x, (ast.Return, ast.Yield)) and x.value is not None)
        asks = any(in_force_call(x) or handed(n, x) in filters - {k} for x in ast.walk(fn))
        return raw(nodes), returns, asks

    # The filters first (asking does not depend on what is raw), then the carriers: each round reads every function with
    # the carriers found so far, and more carriers only make more raw, so the rounds settle on the fewest that hold.
    for into, which in ((filters, 2), (carriers, 1)):
        grew = True
        while grew:
            grew = False
            for k in funcs:
                if k not in into and study(k)[which]:
                    into.add(k)
                    grew = True
    return {k for k in funcs if study(k)[0]}, carriers, filters


# Every function that uses the records raw, with how it keeps the rule. ("in_force", why): it asks in_force itself, on
# each record before it decides (the walk checks the call is there). ("through", names, why): it hands them to these,
# each a filter (checked). ("nothing", why): it decides nothing from a record (history, a copy, a write, a carry).
RAW_READERS = {
    ("scan_history.py", "_stored"): ("nothing", "the store's field itself, for the readers"),
    ("scan_history.py", "data"): ("nothing", "the store's own property and its loading"),
    ("scan_history.py", "_snapshot"): ("nothing", "copies every record for the work off the loop; its readers ask"),
    ("scan_history.py", "_records_of"): ("nothing", "every record, the ones read from plans too, with their places "
                                                    "(_linked asks); hands them on: its callers are walked"),
    ("scan_history.py", "_every"): ("nothing", "the snapshot and every record, handed on: its callers are walked"),
    ("scan_history.py", "records"): ("nothing", "every record as history, for the place's card"),
    ("scan_history.py", "history"): ("in_force", "a Library row and a place's count only for a record in force; the "
                                                 "others go to summary as history"),
    ("scan_history.py", "storey_links"): ("in_force", "a link only where every record in force agrees"),
    ("scan_history.py", "_link_new"): ("through", ("_linked",), "the earlier scans a new one is a scan of"),
    ("scan_history.py", "async_record_import"): ("through", ("_link_new",), "the new record, its place from the "
                                                                             "records in force (_linked); writes"),
    ("scan_history.py", "async_after_upload"): ("through", ("_built_on",), "the record of the plan just uploaded "
                                                                           "(its plan is made before it), whose "
                                                                           "place _built_on builds from records in "
                                                                           "force"),
    ("scan_history.py", "_built_on"): ("through", ("_model_for", "_place_scans"), "a later scan's place, at its upload "
                                                                                  "(its floor's, for a scan on another floor)"),
    ("scan_history.py", "_work"): ("through", ("_find", "_place_scans", "_model_for"), "a scan's place and what each "
                                                                                      "room would take"),
    ("scan_history.py", "ws_scan_rescan_preview"): ("through", ("preview",), "preview works through _work"),
    ("scan_history.py", "ws_scan_history"): ("through", ("history",), "the Library rows, a place's re-place said on them "
                                                                      "(history asks; places_now's places are in force)"),
    ("scan_history.py", "take"): ("through", ("_find", "_keep_place"), "Take, on the scan _find finds in force"),
    ("scan_history.py", "keep_drawn"): ("through", ("_find", "_keep_place"), "Keep as drawn, the same"),
    ("scan_history.py", "undo"): ("through", ("_find",), "a room's answer put back, on the scan _find finds"),
    ("scan_history.py", "_place_decisions"): ("through", ("_find", "_place_scans"), "the place's answers"),
    ("scan_history.py", "drop"): ("through", ("_find", "_place_scans"), "a scan left out of its place"),
    ("scan_history.py", "places_of"): ("in_force", "every place once, from a record in force; its scans through place_model"),
    ("scan_history.py", "places_now"): ("through", ("places_of",), "the snapshot handed to places_of, off the loop"),
    ("scan_history.py", "_update_plans"): ("in_force", "every place the update's pass hasn't looked at, from a record in force"),
    ("scan_history.py", "async_replace_after_update"): ("through", ("_update_plans",), "the places in force, off the loop"),
    ("scan_history.py", "async_after_restore"): ("nothing", "only whether the house has any record, to say the update's "
                                                            "pass done after a restore"),
    ("scan_history.py", "_replace_at_upload"): ("through", ("_place_of",), "the uploaded plan's place, on the scan _find finds"),
    ("scan_history.py", "replace_press"): ("through", ("_place_of",), "a place's re-place, on the scan _find finds"),
    ("scan_history.py", "replace_undo"): ("through", ("_find", "_place_scans"), "a place's re-place undone, on the scan _find finds"),
    ("ws_maps.py", "ws_maps_scan_create"): ("through", ("storey_links", "async_record_import"),
                                            "the storeys an upload remembers, and the new record"),
    ("floor_stack.py", "_input"): ("nothing", "copies the records with the house for the check off the loop; floors_of "
                                              "keeps only those in force"),
    ("floor_stack.py", "check"): ("through", ("_check_all",), "the check, off the loop: floors_of keeps only the "
                                                               "records in force"),
    ("floor_stack.py", "_the_move"): ("through", ("_pair_for",), "the move a pair's check suggests, the same way"),
    ("floor_stack.py", "_records_on"): ("nothing", "the records a floor's move carries with it, history too"),
    ("floor_stack.py", "move_floor"): ("nothing", "carries every record of the floor with it, history too"),
    ("floor_stack.py", "preview_move"): ("nothing", "counts the records a move would carry"),
}


def _check_records_walk(files: dict[str, str]) -> list[str]:
    """What is wrong with the records' readers in these files: a function using them raw that keeps the rule in no way
    named, a claim the code does not bear out, a name for a function that no longer uses them."""
    raw, _carriers, filters = _records_walk(files)
    bodies = _outer_functions({n: ast.parse(files[n]) for n in {k[0] for k in raw | set(RAW_READERS)} if n in files})
    said = lambda k, name: any(getattr(x, "id", getattr(x, "attr", None)) == name for x in ast.walk(bodies[k]))  # noqa: E731
    wrong = [f"{k}: uses the scan records raw and is not named with how it keeps the rule" for k in sorted(raw - set(RAW_READERS))]
    wrong += [f"{k}: named, but no longer uses them raw: take it off" for k in sorted(set(RAW_READERS) - raw)]
    for k in sorted(raw & set(RAW_READERS)):
        how = RAW_READERS[k]
        if how[0] == "in_force" and not said(k, "in_force"):
            wrong.append(f"{k}: said to ask in_force, and does not")
        if how[0] == "through":
            for name in how[1]:
                if not said(k, name) or not any(f[1] == name for f in filters):
                    wrong.append(f"{k}: said to go through {name}, which it does not call or which does not ask in_force")
    return wrong


def _package_files() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(_PKG.glob("*.py"))}


def test_every_function_that_reaches_the_scan_records_keeps_the_in_force_rule():
    """The rule's reach, walked from the data (_records_walk): every function that uses the stored records raw, however
    it reaches them, is named with how it keeps the rule, and each claim is checked against its code."""
    assert _check_records_walk(_package_files()) == []


def test_the_records_walk_finds_the_readers_the_old_walk_missed_and_the_original_bug():
    """It would have caught the reviewer's case (floor_stack.floors_of at 09cebea38 read every record, its plan gone or
    not, and check_pair took the first scan in the list: `scan = scan or j`), in both of the ways it could come back:
    floors_of reaching the records through _records_of, or through the snapshot's "stored" itself. And a reader of
    _snapshot()["stored"] (async_after_upload, which the walk by names did not find) is found."""
    files = _package_files()
    now = "every = [r for r in SH._records_of(snap) if SH.in_force(r, snap[\"maps\"])]  # noqa: SLF001"
    assert now in files["floor_stack.py"]
    for then in ("every = SH._records_of(snap)  # noqa: SLF001", "every = list(snap[\"stored\"].values())"):
        wrong = _check_records_walk({**files, "floor_stack.py": files["floor_stack.py"].replace(now, then)})
        assert wrong == ["('floor_stack.py', 'floors_of'): uses the scan records raw and is not named with how it keeps "
                         "the rule"], (then, wrong)
    raw, carriers, filters = _records_walk(files)
    assert ("scan_history.py", "async_after_upload") in raw
    assert {("scan_history.py", "_snapshot"), ("scan_history.py", "_records_of"), ("scan_history.py", "_every")} <= carriers
    assert {("scan_history.py", "record_of"), ("scan_history.py", "_find"), ("scan_history.py", "_place_scans")} <= filters
    # Readers that ask through a filter are not named: they keep the rule by their code alone.
    assert not {("floor_stack.py", "floors_of"), ("scan_stairs.py", "_measured"), ("scan_history.py", "record_of")} & raw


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


def test_two_storeys_of_one_file_never_land_on_one_floor():
    """The review of batch 2, C1 (run there): storeys at 0, 2.2 and 3.2 m in a house with floors at 0 and 2.8 put both
    upper storeys on Upper (each within FLOOR_HEIGHT_TOL_M), and Floors stacked kept the walls of whichever it read last.
    The one nearest by height keeps Upper; the other goes on no floor and says which floor it was nearest (clash)."""
    two = _THREE[:2]
    got = SH.storey_floors(two, _held((1, 2, 3), (0.0, 2.2, 3.2)), "story_0", "main")
    assert [(o["id"], o["floor_id"], o["clash"]) for o in got] == [("story_1", None, "Upper"), ("story_2", "upper", None)]
    # A storey that agrees by height keeps the floor before one only counted there (no height said).
    got = SH.storey_floors(two, _held((1, 2, 3), (0.0, None, 2.9)), "story_0", "main")
    assert [(o["id"], o["floor_id"], o["clash"]) for o in got] == [("story_1", None, "Upper"), ("story_2", "upper", None)]
    # Floors stacked, from that scan's record: Upper is judged against the nearer storey's walls, whichever comes last.
    levels = _held((1, 2, 3), (0.0, 2.2, 3.2))
    near, far = _fracs(_LOWER, 10.0, 8.0), _fracs([_rect(0, 0, 2, 2)], 10.0, 8.0)
    for others in ([{**levels[1], "walls": far}, {**levels[2], "walls": near}], [{**levels[2], "walls": near}, {**levels[1], "walls": far}]):
        rec = {"id": "imp_1", "map_id": "s", "floor_id": "main", "level": levels[0], "levels": levels, "at": "2026-12-01T00:00:00Z",
               "other_storeys": others, "placement": _t()}
        main = next(f for f in FS.floors_of(_stack_input([rec], ["s"])) if f["id"] == "main")
        assert len(main["scans"][0]["other"]["upper"]) == len(_fracs(_LOWER, 10.0, 8.0)), "the nearer storey's walls"


def test_storey_floors_is_one_to_one_for_the_storeys_that_hold_something():
    """The property, over made-up houses (one to four floors, a stack with two floors on a storey or none, heights from
    2.2 to 3.4 m a storey) and files (two to five storeys that hold something, gaps in their numbers, heights measured,
    missing or off): no two storeys on one floor, none on the drawn floor's own storey, and a storey left off for a
    clash names a floor another storey holds."""
    import random  # noqa: PLC0415
    rnd = random.Random(20261224)
    for _ in range(3000):
        floors, base, storey = [], 0.0, 0
        for i in range(rnd.randint(1, 4)):
            floors.append({"id": f"f{i}", "name": f"Floor {i}", "base_m": round(base, 2), "storey": storey})
            if rnd.random() < 0.2:                     # a wing on the same storey, a little higher
                floors.append({"id": f"w{i}", "name": f"Wing {i}", "base_m": round(base + 0.4, 2), "storey": storey})
            base += rnd.uniform(2.2, 3.4)
            storey += 1
        if rnd.random() < 0.3:
            floors = [{**f, "storey": None} for f in sorted(floors, key=lambda f: f["base_m"])]
        ns = sorted(rnd.sample(range(1, 8), rnd.randint(2, 5)))
        h, heights = 0.0, []
        for _n in ns:
            heights.append(None if rnd.random() < 0.15 else round(h + rnd.uniform(-0.7, 0.7), 2))
            h += rnd.uniform(1.0, 3.6)
        held = _held(ns, heights)
        drawn = rnd.choice(held)["id"]
        on = rnd.choice(floors)
        got = SH.storey_floors(floors, held, drawn, on["id"])
        ids = [o["floor_id"] for o in got if o["floor_id"]]
        assert len(ids) == len(set(ids)), (floors, held, drawn, on, got)
        mine = {f["id"] for f in floors if f["id"] == on["id"] or (on["storey"] is not None and f["storey"] == on["storey"])}
        assert not set(ids) & mine, (floors, held, drawn, on, got)
        for o in got:
            if o["clash"]:
                assert o["floor_id"] is None and any(x["floor"] == o["clash"] for x in got if x is not o), got


# ═══ A press goes ahead only on what its card showed ═══════════════════════════════════════════════════════════

def test_move_and_its_undo_are_refused_when_the_server_now_works_out_another_than_the_card_showed(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_floor_stack import _house as stack_house
    from tests.test_floor_stack import _move, _undo
    h, conn, mdl, ms, cal = stack_house(monkeypatch, tmp_path, disk)
    (pair,) = _call(FS.ws_floor_stack_check, h, conn)["pairs"]
    assert pair["shown"] and pair["suggest"]["shift_m"] == pytest.approx([-0.4, 0.0], abs=0.03)
    # The evidence changes after the card was shown: the upper floor's rooms redrawn 0.2 m west.
    for name in ("Office", "Den"):
        pts = [[x - 0.2, y] for x, y in mdl.room_geometry_m()[name]["points_m"]]
        _run(mdl.fabric.async_correct_room("upper", name, {"type": "poly", "points_m": pts}))
    before, n = json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str), len(_backups(tmp_path))
    for shown in (pair["shown"], "", None):
        out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper", **({} if shown is None else {"shown": shown}))
        assert out["ok"] is False and out["code"] == ("old_page" if shown is None else "changed"), shown
    assert json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str) == before and len(_backups(tmp_path)) == n, "nothing written, no backup"
    (now,) = _call(FS.ws_floor_stack_check, h, conn)["pairs"]
    assert now["shown"] != pair["shown"] and now["suggest"]["shift_m"] == pytest.approx([-0.2, 0.0], abs=0.03)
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
    for shown in ("", 7, SH.shown_token({**what, "shift": [-0.41, 0.0]})):
        with pytest.raises(SH.Refused) as err:
            SH.same_as_shown(shown, what)
        assert err.value.code == "changed"
    with pytest.raises(SH.Refused) as err:                   # nothing shown at all: a page from before the update
        SH.same_as_shown(None, what)
    assert err.value.code == "old_page" and "Reload the page" in str(err.value)


def test_a_press_from_a_page_older_than_the_update_is_answered_in_words(monkeypatch, tmp_path, disk):  # noqa: F811
    """The review of batch 2, C2: a tab open since before the update presses Move, Undo or Take without `shown`. Every
    command whose press asks same_as_shown takes `shown` as optional (Home Assistant answered a required one with its
    raw "required key not provided"), and the press is refused in words that say to reload the page, nothing written:
    the same refusal as "changed", which the old page shows as the server words it (its card shows a message it has no
    words of its own for)."""
    # The schemas, read from the code: no websocket command requires `shown`.
    for p in sorted(_PKG.glob("*.py")):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "websocket_command" and node.args \
                    and isinstance(node.args[0], ast.Dict):
                for key in node.args[0].keys:
                    if isinstance(key, ast.Call) and getattr(key.func, "attr", "") == "Required" \
                            and isinstance(key.args[0], ast.Constant):
                        assert key.args[0].value != "shown", (p.name, "a page from before the update cannot send it")
    from tests.test_floor_stack import _house as stack_house
    from tests.test_floor_stack import _move
    h, conn, mdl, ms, cal = stack_house(monkeypatch, tmp_path, disk)
    before, n = json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str), len(_backups(tmp_path))
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "old_page" and out["message"] == SH.OLD_PAGE_MESSAGE, out
    assert json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str) == before and len(_backups(tmp_path)) == n
    assert _move(h, conn, floor_id="upper")["ok"] is True
    led = copy.deepcopy(mdl.data[FS.LEDGER])
    out = _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "old_page" and out["message"] == SH.OLD_PAGE_MESSAGE, out
    assert mdl.data[FS.LEDGER] == led, "nothing undone"


def test_a_take_from_a_page_older_than_the_update_is_answered_in_words(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _house, _scan, _upload
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan(4.3, back_door=True))["map"]["id"]
    geo, n = json.dumps(mdl.room_geometry_m(), sort_keys=True), len(_backups(tmp_path))
    out = _call(SH.ws_scan_rescan_take, h, conn, map_id=sid, room="Kitchen")
    assert out["ok"] is False and out["code"] == "old_page" and out["message"] == SH.OLD_PAGE_MESSAGE
    assert json.dumps(mdl.room_geometry_m(), sort_keys=True) == geo and len(_backups(tmp_path)) == n, "nothing written"
