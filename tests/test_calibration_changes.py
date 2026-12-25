# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Calibration points changed by a press: CalibrationStore.async_change_points, and the table of every other place.

The review of 2026-12-22 found the backup before a change of points written at each button, and two of the Radio
verifier's buttons ("Remove them", "Remove this check") without one: they called the plain single delete, and their Undo
lived in the open tab, saving each point again with a new id and without the readings of a receiver disabled since.
The verifier now goes through the store: a calibration backup first, nothing changed without one; the change in one
save, with its Undo record beside the points; the Undo puts back exactly what was stored (the same ids, every reading,
the weight), from the server, whatever became of the tab. Every other place that changes points is walked from the code
and must say in CalibrationStore.CHANGERS how it is kept safe. Calibration's own backups have a slot of their own."""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import calibration_store as CS
from custom_components.padspan_ha import ws_backup as WB
from custom_components.padspan_ha.calibration_store import CalibrationStore, PointsChangeRefused
from custom_components.padspan_ha.const import CALIBRATION_STORE_KEY, DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.random_forest import RandomForestLocator

_CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


def _store(points: list[dict], saved: list | None = None) -> CalibrationStore:
    s = CalibrationStore.__new__(CalibrationStore)
    s.hass = MagicMock()
    s.hass.data = {}
    s.store = MagicMock()
    s.store.async_save = AsyncMock(side_effect=lambda d: (saved if saved is not None else []).append(copy.deepcopy(d)))
    s.data = {"points": copy.deepcopy(points), "model": {}}
    s._rf = RandomForestLocator()
    s._model = None
    return s


def _pt(pid: str, x: float, src: str | None = None, **kw) -> dict:
    p = {"id": pid, "map_id": "m", "x_m": x, "y_m": 1.0, "x_frac": 0.1, "y_frac": 0.2, "floor_id": "upper",
         "room": "Closet", "label": "Radio check · A" if src else "by hand", "device_id": "phone",
         "collected_at": "2026-12-21T10:00:00+00:00", "duration_s": 15, "weight": 0.7,
         "scanner_readings": [{"source": s, "name": s, "rssi_samples": [v, v - 1, v + 1], "mean_rssi": v, "std_rssi": 0.82,
                               "sample_count": 3} for s, v in (("A", -36.0), ("B", -61.0), ("C", -70.0))]}
    if src:
        p["receiver_check"] = {"source": src, "placed": None, "db": -36.0, "n": 15}
    p.update(kw)
    return p


def _checks_of(*names):
    return lambda p: isinstance(p.get("receiver_check"), dict) and p["receiver_check"].get("source") in names


@pytest.fixture
def backups(monkeypatch):
    """_auto_backup as the store calls it, recorded; .ok False: no backup can be made."""
    calls: list = []
    state = SimpleNamespace(ok=True, calls=calls)

    async def fake(hass, note, keys, **kw):
        calls.append((note, keys, kw))
        return f"bk_{len(calls)}" if state.ok else None
    monkeypatch.setattr(WB, "_auto_backup", fake)
    return state


async def test_a_removal_comes_back_exactly_as_it_was_after_a_reload(backups):
    """Removed after a backup, in one save that holds the Undo; put back from what was saved (a closed tab, a restart)
    with the same id, every reading and its weight, even a receiver's that is disabled since."""
    saved: list = []
    chk, other = _pt("cp_chk", 1.0, "A"), _pt("cp_hand", 3.0)
    s = _store([chk, other], saved)
    out = await s.async_change_points("Before the test removed a check", by="radio_verifier", delete=["cp_chk"],
                                      allow=_checks_of("A"))
    assert out["removed"] == 1 and out["moved"] == 0 and out["change_id"] and out["backup_id"] == "bk_1"
    assert backups.calls[0][1] == [CALIBRATION_STORE_KEY]
    assert backups.calls[0][2]["slot"] == CS.BACKUP_SLOT                       # calibration's own, whoever asks
    assert [p["id"] for p in s.data["points"]] == ["cp_hand"]
    assert len(saved) == 1 and saved[0]["undo"][-1]["removed"] == [chk]       # the change and its Undo: one save
    assert s.changes()[-1] == {"id": out["change_id"], "at": saved[0]["undo"][-1]["at"], "by": "radio_verifier",
                               "done": False, "removed": ["cp_chk"], "moved": []}
    # The tab closed, Home Assistant restarted: a store loaded from the file, and B disabled since.
    s2 = _store([], saved)
    s2.data = copy.deepcopy(saved[-1])
    s2.hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"disabled_radios": {"B": {}}})}}
    back = await s2.async_undo_change(out["change_id"])
    assert back == {"restored": 1, "moved": 0}
    assert s2.data["points"] == [other, chk]                                    # exactly: id, readings, weight
    assert len(backups.calls) == 2 and backups.calls[1][1] == [CALIBRATION_STORE_KEY]
    assert s2.changes()[-1]["done"] and s2.data["undo"][-1]["removed"] == []    # its copies go once back
    with pytest.raises(PointsChangeRefused) as e:
        await s2.async_undo_change(out["change_id"])
    assert e.value.code == "undone"
    with pytest.raises(PointsChangeRefused) as e:
        await s2.async_undo_change("pc_gone")
    assert e.value.code == "not_found"


async def test_no_backup_nothing_changes(backups):
    """Without a backup nothing is removed or moved, and no Undo is kept; nor is an Undo made without one."""
    backups.ok = False
    pts = [_pt("cp_a", 1.0, "A"), _pt("cp_b", 2.0, "B")]
    s = _store(pts)
    for kw in ({"delete": ["cp_a"]}, {"moves": {"cp_b": (2.5, 1.0)}}, {"delete": ["cp_a"], "moves": {"cp_b": (2.5, 1.0)}}):
        with pytest.raises(PointsChangeRefused) as e:
            await s.async_change_points("x", by="radio_verifier", allow=_checks_of("A", "B"), **kw)
        assert e.value.code == "backup_failed"
        assert s.data["points"] == pts and "undo" not in s.data
        s.store.async_save.assert_not_awaited()
    backups.ok = True
    out = await s.async_change_points("x", by="radio_verifier", delete=["cp_a"], allow=_checks_of("A"))
    backups.ok = False
    with pytest.raises(PointsChangeRefused) as e:
        await s.async_undo_change(out["change_id"])
    assert e.value.code == "backup_failed" and [p["id"] for p in s.data["points"]] == ["cp_b"]
    assert not s.changes()[-1]["done"]


async def test_only_what_the_caller_allows_and_nothing_half_done(backups):
    """One point named that the caller does not allow refuses the whole change, before any backup; so do a place that
    is not two numbers and a point both removed and moved. Nothing named that is there: nothing done."""
    pts = [_pt("cp_a", 1.0, "A"), _pt("cp_b", 2.0, "B"), _pt("cp_hand", 3.0)]
    s = _store(pts)
    for kw, code in (({"delete": ["cp_a", "cp_hand"]}, "not_allowed"), ({"delete": ["cp_b"]}, "not_allowed"),
                     ({"moves": {"cp_a": (1.5, 1.0), "cp_hand": (1, 1)}}, "not_allowed"),
                     ({"moves": {"cp_a": (float("nan"), 1.0)}}, "invalid"), ({"moves": {"cp_a": "here"}}, "invalid"),
                     ({"moves": {"cp_a": [1.0]}}, "invalid"), ({"delete": ["cp_a"], "moves": {"cp_a": (1, 1)}}, "invalid")):
        with pytest.raises(PointsChangeRefused) as e:
            await s.async_change_points("x", by="radio_verifier", allow=_checks_of("A"), **kw)
        assert e.value.code == code, kw
    assert s.data["points"] == pts and not backups.calls and "undo" not in s.data
    assert (await s.async_change_points("x", by="radio_verifier", delete=["cp_gone"], allow=_checks_of("A")))["change_id"] is None
    assert not backups.calls


async def test_a_move_and_its_undo_change_only_where_the_points_are(backups):
    """Moved to its new metres, drawn again on its picture; the Undo puts the metres back as they were and touches
    nothing else of the point (a weight changed since stays)."""
    a, b = _pt("cp_a", 1.0, "A"), _pt("cp_b", 2.0, "A")
    s = _store([a, b])
    s.async_remap_from_metres = AsyncMock(return_value=1)
    out = await s.async_change_points("x", by="radio_verifier", moves={"cp_a": (1.3, 1.25)}, allow=_checks_of("A"))
    assert out["moved"] == 1 and (s.data["points"][0]["x_m"], s.data["points"][0]["y_m"]) == (1.3, 1.25)
    assert s.data["points"][1] == b
    s.async_remap_from_metres.assert_awaited_with("m")
    s.data["points"][0]["weight"] = 2.0
    assert (await s.async_undo_change(out["change_id"])) == {"restored": 0, "moved": 1}
    assert s.data["points"][0] == {**a, "weight": 2.0}


async def test_the_undo_list_is_capped_and_a_clear_takes_it(backups):
    s = _store([_pt(f"cp_{i}", 1.0 + i, "A") for i in range(CS.UNDO_KEPT + 3)])
    for i in range(CS.UNDO_KEPT + 3):
        await s.async_change_points("x", by="radio_verifier", delete=[f"cp_{i}"], allow=_checks_of("A"))
    assert len(s.data["undo"]) == CS.UNDO_KEPT and s.data["undo"][0]["removed"][0]["id"] == "cp_3"
    await s.async_clear_all()
    assert "undo" not in s.data


async def test_two_removals_at_once_keep_one_undo_the_real_one(monkeypatch):
    """Two "Remove them" landing together (two tabs): the first removes the checks, the second finds nothing left after
    its backup's wait and keeps no Undo, so the newest Undo is the one that puts the checks back."""
    import asyncio
    gate, n = asyncio.Event(), []

    async def slow(hass, note, keys, **kw):
        n.append(note)
        await gate.wait()
        return f"bk_{len(n)}"
    monkeypatch.setattr(WB, "_auto_backup", slow)
    s = _store([_pt("cp_a", 1.0, "A"), _pt("cp_b", 2.0, "A"), _pt("cp_hand", 3.0)])
    both = [asyncio.ensure_future(s.async_change_points("x", by="radio_verifier", delete=["cp_a", "cp_b"],
                                                       allow=_checks_of("A"))) for _ in range(2)]
    await asyncio.sleep(0)
    gate.set()
    first, second = await asyncio.gather(*both)
    assert first["removed"] == 2 and first["change_id"]
    assert second == {"change_id": None, "removed": 0, "moved": 0, "backup_id": "bk_2"}
    assert [c["id"] for c in s.changes()] == [first["change_id"]]
    assert (await s.async_undo_change(first["change_id"]))["restored"] == 2


def test_the_verifier_changes_points_only_through_the_one_way():
    """Its two commands that change points go through async_change_points (backup and Undo there), and the panel no
    longer removes a check with the plain single delete nor puts one back by saving it again."""
    src = (_CC / "ws_calibration.py").read_text(encoding="utf-8")
    for name in ("ws_calibration_move_points", "ws_calibration_remove_checks"):
        body = src[src.index(f"async def {name}("):]
        body = body[:body.index("\n@websocket_api")]
        assert "cal.async_change_points(" in body and "_auto_backup" not in body and "async_move_points" not in body, name
    rv = (_CC / "www" / "padspan-ha" / "views" / "radio_verifier.js").read_text(encoding="utf-8")
    assert "calibrationDeletePoint" not in rv and "_resave" not in rv
    assert '"padspan_ha/calibration_remove_checks"' in rv and '"padspan_ha/calibration_change_undo"' in rv
    ws = (_CC / "websocket.py").read_text(encoding="utf-8")
    for name in ("ws_calibration_remove_checks", "ws_calibration_change_undo"):
        assert f"async_register_command(hass, {name})" in ws, name


# ── Every place that changes points, walked from the code, is in CalibrationStore's table (CS.CHANGERS) ────────────

def _own(fn) -> list:
    """The nodes of one function, without the functions and classes inside it."""
    import ast
    out, todo = [], list(ast.iter_child_nodes(fn))
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        out.append(n)
        todo.extend(ast.iter_child_nodes(n))
    return out


def _store_writers() -> set[str]:
    """CalibrationStore's public methods that save the store, themselves or through another of its methods."""
    import ast
    tree = ast.parse((_CC / "calibration_store.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CalibrationStore")
    meths = {f.name: f for f in cls.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def calls(f) -> set[str]:
        return {n.func.attr for n in _own(f) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and ast.unparse(n.func.value) in ("self", "self.store")}
    out = {m for m, f in meths.items() if "async_save" in calls(f)}
    while more := {m for m, f in meths.items() if m not in out and calls(f) & out}:
        out |= more
    return {m for m in out if not m.startswith("_")}


_CAL_NAMES = {"cal", "cal_store", "_cal"}
_CAL_WORDS = _CAL_NAMES | {"DATA_CALIBRATION", "_get_cal_store", "CALIBRATION_STORE_KEY"}


def _fns(node, qual=""):
    """(qualified name, node) of every function in a module, methods as "Class.method"."""
    import ast
    for ch in ast.iter_child_nodes(node):
        if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            q = f"{qual}.{ch.name}" if qual else ch.name
            if not isinstance(ch, ast.ClassDef):
                yield q, ch
            yield from _fns(ch, q)
        else:
            yield from _fns(ch, qual)


def _modules() -> dict[str, object]:
    """Every module of the integration but calibration_store.py, parsed: {file name: tree}."""
    import ast
    return {path.name: ast.parse(path.read_text(encoding="utf-8")) for path in sorted(_CC.glob("*.py"))
            if path.name != "calibration_store.py"}


def _callee(n, file: str, qual: str, imports: tuple[dict, dict]) -> tuple[str, str] | None:
    """The function a call names, as (file name, qualified name): one of this module's own functions by its name or a
    method of the same class through self, another module's through its module or the name it was imported as."""
    import ast
    mods, names = imports
    f = n.func
    if isinstance(f, ast.Name):
        return (f"{names[f.id][0]}.py", names[f.id][1]) if f.id in names else (file, f.id)
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        if f.value.id in mods:
            return f"{mods[f.value.id]}.py", f.attr
        if f.value.id == "self" and "." in qual:
            return file, f"{qual.rsplit('.', 1)[0]}.{f.attr}"
    return None


def _imports(tree) -> tuple[dict, dict]:
    """A module's imports of the integration's own: ({alias: module}, {name: (module, function)})."""
    import ast
    mods, names = {}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level == 1:
            for a in n.names:
                if n.module is None:
                    mods[a.asname or a.name] = a.name
                else:
                    names[a.asname or a.name] = (n.module, a.name)
    return mods, names


def _changers() -> dict[str, int]:
    """Every place outside calibration_store.py that changes stored calibration points, as "file.py:function:what":
    a call of one of the store's writers (what: its name); a function that writes the store's data itself, saves a
    store other than its own where calibration is at hand, or opens a Store of its own and saves it where calibration
    is at hand (a restore, a factory reset) (what: "direct"); and every caller of a place that leaves its backup to its
    caller (CS.CALLER), up to a place that says how it is kept safe (what: "module.function" it calls)."""
    import ast
    writers, sites, mods = _store_writers(), {}, _modules()
    for file, tree in mods.items():
        for q, f in _fns(tree):
            nodes = _own(f)
            for n in nodes:
                if isinstance(n, ast.Call):
                    name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None)
                    if name in writers:
                        sites.setdefault(f"{file}:{q}:{name}", n.lineno)
            words = {n.id for n in nodes if isinstance(n, ast.Name)} | {n.value for n in nodes if isinstance(n, ast.Constant) and n.value == "cal"}
            saved = {ast.unparse(n.func.value) for n in nodes if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Attribute) and n.func.attr == "async_save"}
            saves = any(s.endswith(".store") and s != "self.store" for s in saved)
            opened = {ast.unparse(t) for n in nodes if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                      and (getattr(n.value.func, "id", None) or getattr(n.value.func, "attr", None)) in ("Store", "_St")
                      for t in n.targets}
            targets = [ast.unparse(t) for n in nodes if isinstance(n, (ast.Assign, ast.AugAssign))
                       for t in (n.targets if isinstance(n, ast.Assign) else [n.target])]
            if ((saves or opened & saved) and words & _CAL_WORDS) or any(
                    t.split(".")[0] in _CAL_NAMES and ".data" in t for t in targets):
                sites.setdefault(f"{file}:{q}:direct", f.lineno)
    # The callers of a place that leaves its backup to them, walked up until a place says how it is kept safe.
    done: set[tuple[str, str]] = set()
    while todo := {(k.split(":")[0], k.split(":")[1]) for k in sites
                   if CS.CHANGERS.get(k, ("",))[0] == CS.CALLER} - done:
        done |= todo
        for file, tree in mods.items():
            imports = _imports(tree)
            for q, f in _fns(tree):
                for n in _own(f):
                    if isinstance(n, ast.Call) and (to := _callee(n, file, q, imports)) in todo and (file, q) != to:
                        sites.setdefault(f"{file}:{q}:{to[0][:-3]}.{to[1]}", n.lineno)
    return sites


def test_every_place_that_changes_points_is_in_the_table_and_says_how_it_is_kept_safe():
    """Walked from the code, not typed by hand: every caller of the store's writers, every direct write and every
    caller of a place that leaves its backup to its caller is in CalibrationStore.CHANGERS, as the one way, a backup
    first by a route it names, by its caller (each caller then a line of its own), the owner's single delete, all of
    calibration replaced or erased, or no backup needed (with why). A new one in neither fails here."""
    sites = _changers()
    assert len(sites) > 40 and {"async_delete_points", "async_move_points", "async_clear_map"} <= _store_writers()
    assert set(sites) - set(CS.CHANGERS) == set(), "a new place changes calibration points: say in CS.CHANGERS how"
    assert set(CS.CHANGERS) - set(sites) == set(), "listed in CS.CHANGERS but no longer in the code"
    for key, (kind, why) in CS.CHANGERS.items():
        assert kind in (CS.ONE_WAY, CS.BACKUP, CS.CALLER, CS.SINGLE, CS.WHOLE, CS.NONE) and why.strip(), key
        what = key.rsplit(":", 1)[1]
        assert (kind == CS.ONE_WAY) == (what in ("async_change_points", "async_undo_change")), key
        if kind == CS.BACKUP:
            src = (_CC / key.split(":")[0]).read_text(encoding="utf-8")
            assert any(r in src for r in ("async_backup_first", "_auto_backup", "_backup(")), key
    # A place that leaves its backup to its caller has its callers walked: each is a line of the table.
    for key in (k for k, (kind, _) in CS.CHANGERS.items() if kind == CS.CALLER):
        file, fn = key.split(":")[:2]
        assert any(k.endswith(f":{file[:-3]}.{fn}") for k in sites), f"{key}: no caller found"
    assert {k for k, (kind, _) in CS.CHANGERS.items() if kind == CS.SINGLE} == {
        "ws_calibration.py:ws_calibration_delete_point:async_delete_point"}
    # The review of 2026-12-23 (C2): a restore and a factory reset change every point with no backup, as before.
    assert {k for k, (kind, _) in CS.CHANGERS.items() if kind == CS.WHOLE} == {
        "ws_backup.py:ws_store_backup_restore:direct", "ws_factory_reset.py:ws_factory_reset:direct"}
    # The owner decided (2026-12-24): deleting a map, either way, and a robovac's Undo take calibration's backup by the
    # store's one route; a clean's points found bad, PadSpan's own take-back, one in a slot of its own. None is left
    # waiting on a decision.
    assert not hasattr(CS, "PENDING")
    for key in ("ws_maps.py:ws_maps_delete:async_clear_map", "ws_maps.py:ws_maps_delete_migrate:direct",
                "robot_beacon.py:BeaconEngine._undo_points:vacuum_use.async_take_out",
                "vacuum_run.py:RunEngine.async_undo:vacuum_use.async_take_out"):
        assert CS.CHANGERS[key][0] == CS.BACKUP and "async_backup_first" in CS.CHANGERS[key][1], key
    take_back = CS.CHANGERS["robot_beacon.py:BeaconEngine._take_back:vacuum_use.async_take_out"]
    assert take_back[0] == CS.BACKUP and "slot robot_beacon_take_back" in take_back[1]


# ── The writers that changed points by a press with no backup at all (found while listing every writer) ────────────

def _bare(fn):
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    return fn


def _walk(pid: str, room: str) -> dict:
    return {**_pt(pid, 2.0), "room": room, "label": f"[walk] {room}", "source": "room_walk", "walk_id": "rw_1"}


@pytest.mark.parametrize("case", ["swap", "relearn", "walk_remove", "walk_replace", "radio_reset"])
async def test_the_five_presses_found_without_a_backup_take_one_now(backups, monkeypatch, case):
    """Replace a receiver's readings with another's, shift them after an antenna change, remove or replace a room's
    walk, reset a receiver: each changes the owner's points, and each took no backup. Now each takes calibration's
    backup first; without one, nothing at all is changed."""
    from custom_components.padspan_ha import room_walk as RW
    from custom_components.padspan_ha import ws_calibration as W
    from custom_components.padspan_ha import ws_radios as WR
    pts = [_pt("cp_a", 1.0, "A"), _pt("cp_hand", 3.0), _walk("cp_walk", "Office")]
    msgs = {"swap": (W.ws_calibration_swap_radio, {"old_source": "B", "new_source": "D"}),
            "relearn": (W.ws_calibration_relearn_radio, {"source": "B", "gain_db": 3.0}),
            "walk_remove": (W.ws_calibration_room_walk_remove, {"room": "Office"}),
            "walk_replace": (W.ws_calibration_room_walk_save, {"room": "Office", "map_id": "", "device_id": "phone",
                                                                "duration_s": 90, "replace": True,
                                                                "polls": [{"t": i, "readings": {"A": -50.0, "B": -60.0}}
                                                                          for i in range(40)]}),
            "radio_reset": (WR.ws_radio_reset, {"source": "B"})}
    handler, m = msgs[case]
    for ok in (False, True):
        backups.ok, backups.calls[:] = ok, []
        s = _store(pts)
        s.compute_model = MagicMock(return_value={})
        s.async_prepare_model = AsyncMock()
        model = MagicMock()
        model.room_geometry_m.return_value = {"Office": {"floor_id": "upper", "points_m": [[0, 0], [4, 0], [4, 3], [0, 3]]}}
        hass = MagicMock()
        hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"calibration_room_walk": True}, async_set=AsyncMock()),
                             DATA_MODEL: model}}
        s.hass = hass
        monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=s))
        monkeypatch.setattr(WR, "_get_cal_store", AsyncMock(return_value=s))
        monkeypatch.setattr(RW, "MIN_POLLS", 1, raising=False)
        conn = MagicMock()
        await _bare(handler)(hass, conn, {"id": 1, **m})
        if not ok:
            assert conn.send_error.call_args.args[1] == "backup_failed", (case, conn.mock_calls)
            assert s.data["points"] == pts, case                         # nothing at all changed
            s.store.async_save.assert_not_awaited()
        else:
            assert conn.send_result.called, (case, conn.mock_calls)
            assert backups.calls and backups.calls[0][1] == [CALIBRATION_STORE_KEY], case
            assert s.data["points"] != pts, case


async def test_nothing_to_change_takes_no_backup(backups, monkeypatch):
    """A receiver no point heard, a room with no walk: nothing to back up, and nothing refused for want of a backup."""
    from custom_components.padspan_ha import ws_calibration as W
    backups.ok = False
    s = _store([_pt("cp_hand", 3.0)])
    monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=s))
    for handler, m in ((W.ws_calibration_swap_radio, {"old_source": "X", "new_source": "D"}),
                       (W.ws_calibration_room_walk_remove, {"room": "Office"})):
        conn = MagicMock()
        await _bare(handler)(MagicMock(), conn, {"id": 1, **m})
        assert not backups.calls and (conn.send_result.called or conn.send_error.call_args.args[1] != "backup_failed")


# ── Calibration's own backups never crowd out another operation's (the review of the four fixes, 2026-12-22) ──────

async def test_presses_here_never_push_out_another_operations_backup_and_every_open_undo_keeps_its_own(monkeypatch):
    """The real _auto_backup over a backup list in memory. A floor move's backup in the shared pool, the plan AI's in its
    slot and one the owner made: any number of calibration presses (with an Undo or without), and Undos, push out
    none of them; every Undo not yet used still has the backup from before its change; calibration's other backups
    are the newest few, as many as the shared pool keeps."""
    from custom_components.padspan_ha.const import DATA_CALIBRATION
    from custom_components.padspan_ha.ws_common import _MAX_AUTO_BACKUPS
    disk = {"backups": [{"id": "bk_floor", "auto": True, "note": "Before moving the floor", "stores": {}},
                        {"id": "bk_plan", "auto": True, "slot": "plan_ai", "stores": {}},
                        {"id": "bk_owner", "note": "the owner's own", "stores": {}}]}

    async def _load(_hass):
        return copy.deepcopy(disk)

    async def _save(_hass, data):
        disk.clear()
        disk.update(copy.deepcopy(data))
    monkeypatch.setattr(WB, "_load_backups", _load)
    monkeypatch.setattr(WB, "_save_backups", _save)
    n = CS.UNDO_KEPT + 6
    s = _store([_pt(f"cp_{i}", 1.0 + i, "A") for i in range(n)])
    s.hass.data = {DOMAIN: {DATA_CALIBRATION: s}}
    for i in range(n):
        out = await s.async_change_points("x", by="radio_verifier", delete=[f"cp_{i}"], allow=_checks_of("A"))
        await s.async_backup_first(f"Before the receiver B{i} was relearned")      # a press with no Undo of its own
        mine = [b for b in disk["backups"] if b.get("slot") == CS.BACKUP_SLOT]
        assert len(mine) == len(disk["backups"]) - 3                                # none in the shared pool
        assert len(mine) - len(s._undo_backups()) <= _MAX_AUTO_BACKUPS, i          # trimmed at each backup
        if i % 3 == 0:
            await s.async_undo_change(out["change_id"])
        ids = {b["id"] for b in disk["backups"]}
        assert {"bk_floor", "bk_plan", "bk_owner"} <= ids, i
        assert all(c["backup_id"] in ids for c in s.data["undo"] if not c["done"]), i
    assert len(s.data["undo"]) == CS.UNDO_KEPT                                       # the Undo's own cap still holds
    # Each open Undo holds a whole copy of calibration: no more are kept than the slot keeps of the others.
    assert CS.UNDO_KEPT == _MAX_AUTO_BACKUPS


def test_no_backup_of_calibration_alone_goes_into_the_shared_pool():
    """Every automatic backup of calibration alone has a slot: calibration's own (async_backup_first, the one place),
    or a robovac run's. A new call of _auto_backup with calibration alone and no slot fails here."""
    import ast
    found = []
    for path in sorted(_CC.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "_auto_backup"):
                continue
            stores = node.args[2] if len(node.args) > 2 else None
            if isinstance(stores, ast.List) and [ast.unparse(e) for e in stores.elts] == ["CALIBRATION_STORE_KEY"]:
                found.append(path.name)
                assert any(k.arg == "slot" for k in node.keywords), f"{path.name}:{node.lineno}"
    assert "calibration_store.py" in found


# ── Deleting a map and a robovac's Undo: calibration's backup first, or refused (the owner's decision, 2026-12-24) ──

class _Maps:
    def __init__(self) -> None:
        self.maps = {"m": {"id": "m", "receivers": [], "beacons": [], "room_bounds": {}},
                     "t": {"id": "t", "receivers": [], "beacons": [], "room_bounds": {}}}
        self.data = {"maps": list(self.maps.values())}

    def get_map(self, mid):
        return self.maps.get(mid)

    async def async_update_map(self, mid, **kw):
        self.maps[mid].update(kw)

    async def async_delete_map(self, mid):
        self.maps.pop(mid, None)


@pytest.mark.parametrize("way", ["delete", "migrate"])
@pytest.mark.parametrize("on_map", [True, False])
async def test_a_map_deleted_either_way_takes_calibrations_backup_first_only_when_points_are_on_it(backups, way, on_map):
    """A map with calibration points on it is deleted (its points without metres go, the rest are detached or taken to
    the plan that stays) only after calibration's own backup; none could be made: refused, the map and every point as
    they were. A map with no point on it changes nothing of calibration: no backup, and never refused for want of one."""
    from custom_components.padspan_ha import ws_maps as WM
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MAPS
    pts = [_pt("cp_metres", 1.0, map_id="m" if on_map else "other"),
           _pt("cp_frac", 2.0, map_id="m" if on_map else "other", x_m=None, y_m=None), _pt("cp_else", 3.0, map_id="t")]
    handler, m = ((WM.ws_maps_delete, {"map_id": "m"}) if way == "delete"
                  else (WM.ws_maps_delete_migrate, {"map_id": "m", "target_map_id": "t", "extend_canvas": False}))
    for ok in (False, True):
        backups.ok, backups.calls[:] = ok, []
        s, ms = _store(pts), _Maps()
        hass = MagicMock()
        hass.data = {DOMAIN: {DATA_CALIBRATION: s, DATA_MAPS: ms}}
        s.hass = hass
        conn = MagicMock()
        await _bare(handler)(hass, conn, {"id": 1, **m})
        if on_map and not ok:
            assert conn.send_error.call_args.args[1] == "backup_failed", (way, conn.mock_calls)
            assert "nothing was changed" in conn.send_error.call_args.args[2]
            assert "m" in ms.maps and s.data["points"] == pts, way                # nothing at all changed
            s.store.async_save.assert_not_awaited()
            continue
        assert conn.send_result.called and "m" not in ms.maps, (way, ok, conn.mock_calls)
        if on_map:
            ((note, keys, kw),) = backups.calls
            assert keys == [CALIBRATION_STORE_KEY] and kw["slot"] == CS.BACKUP_SLOT, way
            # Said where a restore is chosen: it holds calibration, not the map (its picture is deleted with it).
            assert "The map itself is not in this backup" in note and len(note) <= 200, note
            assert all(p.get("map_id") != "m" for p in s.data["points"]), way
        else:
            assert not backups.calls and s.data["points"] == pts, way


async def test_a_map_is_never_deleted_with_its_points_left_behind(backups):
    """The calibration step failing stops the delete: the map stays (the backup just made holds the points)."""
    from custom_components.padspan_ha import ws_maps as WM
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MAPS
    s, ms = _store([_pt("cp_a", 1.0)]), _Maps()
    s.async_clear_map = AsyncMock(side_effect=OSError("disk"))
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_CALIBRATION: s, DATA_MAPS: ms}}
    with pytest.raises(OSError):
        await _bare(WM.ws_maps_delete)(hass, MagicMock(), {"id": 1, "map_id": "m"})
    assert "m" in ms.maps and backups.calls


@pytest.mark.parametrize("way", ["delete", "migrate"])
async def test_a_map_is_not_deleted_while_calibration_is_not_loaded(backups, way):
    """Calibration not loaded yet (starting up) or not readable: whether points are on the map can't be told, and a map
    deleted then left its points on a map that is gone (the review of 2026-12-24). Refused, as a robovac's Undo is: the
    map as it was, no backup tried, the words PadSpan says while it loads."""
    from custom_components.padspan_ha import ws_maps as WM
    from custom_components.padspan_ha.const import DATA_MAPS, NOT_LOADED_MESSAGE
    handler, m = ((WM.ws_maps_delete, {"map_id": "m"}) if way == "delete"
                  else (WM.ws_maps_delete_migrate, {"map_id": "m", "target_map_id": "t", "extend_canvas": False}))
    ms = _Maps()
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_MAPS: ms}}
    conn = MagicMock()
    await _bare(handler)(hass, conn, {"id": 1, **m})
    assert conn.send_error.call_args.args[1:] == ("not_ready", NOT_LOADED_MESSAGE) and not conn.send_result.called
    assert set(ms.maps) == {"m", "t"} and not ms.maps["t"]["receivers"] and not backups.calls


@pytest.mark.parametrize("ways", [("delete", "delete"), ("migrate", "migrate"), ("delete", "migrate")])
async def test_two_deletes_of_one_map_at_once_take_one_backup(monkeypatch, ways):
    """A double-clicked Delete, or a second tab (the review of 2026-12-24): two deletes of one map landing together,
    either way, make one calibration backup, not two (each pushes an older one out of calibration's slot). The second
    finds the map as the first left it."""
    from custom_components.padspan_ha import ws_maps as WM
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MAPS
    calls: list = []

    async def slow_backup(hass, note, keys, **kw):
        calls.append(kw.get("slot"))
        await asyncio.sleep(0.01)                       # the backup file's write and read-back: the other call runs
        return f"bk_{len(calls)}"
    monkeypatch.setattr(WB, "_auto_backup", slow_backup)
    s, ms = _store([_pt("cp_metres", 1.0), _pt("cp_frac", 2.0, x_m=None, y_m=None)]), _Maps()
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_CALIBRATION: s, DATA_MAPS: ms}}
    s.hass = hass
    msgs = {"delete": (WM.ws_maps_delete, {"map_id": "m"}),
            "migrate": (WM.ws_maps_delete_migrate, {"map_id": "m", "target_map_id": "t", "extend_canvas": False})}
    await asyncio.gather(*(_bare(msgs[w][0])(hass, MagicMock(), {"id": i, **msgs[w][1]}) for i, w in enumerate(ways)))
    assert calls == [CS.BACKUP_SLOT] and "m" not in ms.maps and all(p.get("map_id") != "m" for p in s.data["points"])


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_map_dialogs_delete_buttons_are_all_off_while_one_runs():
    """The panel's side of the same, run in the real view (tests/js/maps_delete_presses.mjs): in each of the delete
    dialog's three shapes, every button that deletes, pressed, sends one call; while it runs every one of them is off
    and a press of any sends nothing; refused by the server, the dialog stays and they are on again; done, it closes."""
    res = subprocess.run([shutil.which("node"), str(Path(__file__).parent / "js" / "maps_delete_presses.mjs"),
                          str(_CC / "www" / "padspan-ha" / "views")],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert res.returncode == 0, res.stderr[-2000:]
    got = json.loads(res.stdout.strip().splitlines()[-1])
    # Four buttons that delete over the three dialogs, eight checks each, and one per dialog.
    assert len(got) == 4 * 8 + 3, sorted(got)
    bad = {k: v for k, v in got.items() if not v["ok"]}
    assert not bad, bad


def _robot_pt(pid: str, owner: str, spot: str | None = None) -> dict:
    from custom_components.padspan_ha.calibration_store import ROBOT_LABEL
    return {**_pt(pid, 1.0), "label": f"{ROBOT_LABEL} {owner} Kitchen", **({"robot_spot": spot} if spot else {})}


async def test_a_robovac_take_out_backs_up_first_only_when_it_has_a_point_to_take_out(backups):
    """vacuum_use.async_take_out, the one write of a robovac's Undo and of a clean's points found bad: the caller's
    backup first, and only when a point of that run is there; the backup refusing (raising) takes nothing out."""
    from custom_components.padspan_ha import vacuum_use as vu
    run, other = {"id": "rr_1"}, {"id": "rr_2"}
    pts = [_robot_pt("cp_1", "rr_1", "s#1"), _robot_pt("cp_2", "rr_2", "s#1"), _pt("cp_hand", 3.0)]

    def backup_of(s):
        return lambda: s.async_backup_first("Before a robovac run's calibration points were taken out by its Undo")
    for ok in (False, True):
        backups.ok, backups.calls[:] = ok, []
        s = _store(pts)
        if not ok:
            with pytest.raises(PointsChangeRefused):
                await vu.async_take_out(s, [run, other], run, backup=backup_of(s))
            assert s.data["points"] == pts and backups.calls
            s.store.async_save.assert_not_awaited()
            continue
        assert await vu.async_take_out(s, [run, other], run, backup=backup_of(s)) == 1
        assert [p["id"] for p in s.data["points"]] == ["cp_2", "cp_hand"]
        assert backups.calls[0][1] == [CALIBRATION_STORE_KEY] and backups.calls[0][2]["slot"] == CS.BACKUP_SLOT
    # Nothing of that run there (taken out already, or only other points asked for): no backup, nothing refused.
    backups.ok, backups.calls[:] = False, []
    s = _store(pts)
    assert await vu.async_take_out(s, [run, other], {"id": "rr_9"}, backup=backup_of(s)) == 0
    assert await vu.async_take_out(s, [run, other], run, only={"cp_hand"}, backup=backup_of(s)) == 0
    assert not backups.calls and s.data["points"] == pts
