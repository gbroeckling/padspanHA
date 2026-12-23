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

import copy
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


def _changers() -> dict[str, int]:
    """Every place outside calibration_store.py that changes stored calibration points, as "file.py:function:what":
    a call of one of the store's writers (what: its name), or a function that writes the store's data itself or saves a
    store other than its own where calibration is at hand (what: "direct")."""
    import ast
    writers, sites = _store_writers(), {}

    def fns(node, qual):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = f"{qual}.{ch.name}" if qual else ch.name
                if not isinstance(ch, ast.ClassDef):
                    yield q, ch
                yield from fns(ch, q)
            else:
                yield from fns(ch, qual)
    for path in sorted(_CC.glob("*.py")):
        if path.name == "calibration_store.py":
            continue
        for q, f in fns(ast.parse(path.read_text(encoding="utf-8")), ""):
            nodes = _own(f)
            for n in nodes:
                if isinstance(n, ast.Call):
                    name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None)
                    if name in writers:
                        sites.setdefault(f"{path.name}:{q}:{name}", n.lineno)
            words = {n.id for n in nodes if isinstance(n, ast.Name)} | {n.value for n in nodes if isinstance(n, ast.Constant) and n.value == "cal"}
            saves = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "async_save"
                        and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == "store"
                        and ast.unparse(n.func.value.value) != "self" for n in nodes)
            targets = [ast.unparse(t) for n in nodes if isinstance(n, (ast.Assign, ast.AugAssign))
                       for t in (n.targets if isinstance(n, ast.Assign) else [n.target])]
            if (saves and words & _CAL_WORDS) or any(t.split(".")[0] in _CAL_NAMES and ".data" in t for t in targets):
                sites.setdefault(f"{path.name}:{q}:direct", f.lineno)
    return sites


def test_every_place_that_changes_points_is_in_the_table_and_says_how_it_is_kept_safe():
    """Walked from the code, not typed by hand: every caller of the store's writers and every direct write is in
    CalibrationStore.CHANGERS, as the one way, a backup first by a route it names, the owner's single delete, no
    backup needed (with why), or no backup by the owner's decision pending. A new one in neither fails here."""
    sites = _changers()
    assert len(sites) > 40 and {"async_delete_points", "async_move_points", "async_clear_map"} <= _store_writers()
    assert set(sites) - set(CS.CHANGERS) == set(), "a new place changes calibration points: say in CS.CHANGERS how"
    assert set(CS.CHANGERS) - set(sites) == set(), "listed in CS.CHANGERS but no longer in the code"
    for key, (kind, why) in CS.CHANGERS.items():
        assert kind in (CS.ONE_WAY, CS.BACKUP, CS.SINGLE, CS.NONE, CS.PENDING) and why.strip(), key
        what = key.rsplit(":", 1)[1]
        assert (kind == CS.ONE_WAY) == (what in ("async_change_points", "async_undo_change")), key
        if kind == CS.BACKUP and not why.startswith("by its caller"):
            src = (_CC / key.split(":")[0]).read_text(encoding="utf-8")
            assert any(r in src for r in ("async_backup_first", "_auto_backup", "_backup(")), key
    assert {k for k, (kind, _) in CS.CHANGERS.items() if kind == CS.SINGLE} == {
        "ws_calibration.py:ws_calibration_delete_point:async_delete_point"}
    # The owner's to decide (the review of 2026-12-22): deleting a map, and a robovac clean's Undo. No more, silently.
    assert {k for k, (kind, _) in CS.CHANGERS.items() if kind == CS.PENDING} == {
        "ws_maps.py:ws_maps_delete:async_clear_map", "vacuum_use.py:async_take_out:async_delete_points"}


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
