"""The Beacon improvement program's commands and blocks (ws_robot_beacon.py, robot_beacon.status_block/atlas_block;
contracts §21.7, §21.11.3).

Administrators only; the add-on gate first, except for the safe direction (turning things off, the download, the
held answer's No); every refusal a closed code of beacon_codes.json and no other; the status block's shape the one
the card reads (the hand-off fixtures), from the real vacuum_robot_status handler over the scripted robot; the
results the scoreboard's shape, kept per manifest rev.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import voluptuous as vol

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import ws_robot_beacon as wrb
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.robot_beacon_rig import T0, Rig
from tests.robot_beacon_world import fixture, key_tree
from tests.test_robot_beacon_engine import _home, _reading, _restarted
from tests.test_robot_beacon_score import SURVEY, _scripted
from tests.test_vacuum_run import _ws

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
SRC = (CC / "ws_robot_beacon.py").read_text(encoding="utf-8")
CODES = fixture("beacon_codes.json")


@pytest.fixture
def rig(monkeypatch, tmp_path):
    return Rig(monkeypatch, tmp_path)


def _shape(got, want, path="") -> None:
    """The fixture's shape: the same keys and JSON types, null where it has null; a list's items compared where both
    have one (how many there are is the house's, not the shape's)."""
    if isinstance(want, dict):
        assert isinstance(got, dict) and set(got) == set(want), (path, sorted(got or {}), sorted(want))
        for k in want:
            _shape(got[k], want[k], f"{path}.{k}")
    elif isinstance(want, list):
        assert isinstance(got, list), path
        if got and want:
            _shape(got[0], want[0], path + "[0]")
    else:
        assert key_tree(got) == key_tree(want), (path, got, want)


async def _status(rig: Rig) -> dict:
    conn = await _ws(wsv.ws_vacuum_robot_status, rig.hass)
    assert conn.error is None, conn.error
    assert conn.result["beacon"] == rb.status_block(rig.hass, rig.vs)
    return conn.result["beacon"]


# ── admin, the gate, the closed codes ───────────────────────────────────────

def test_every_command_is_admin_only_and_registered():
    cmds = re.findall(r'"type": "padspan_ha/([a-z_]+)"', SRC)
    assert cmds == ["robot_beacon_set", "robot_beacon_results", "robot_beacon_export", "robot_beacon_answer",
                    "robot_beacon_undo", "robot_beacon_earlier"]
    for chunk in SRC.split("@websocket_api.websocket_command(")[1:]:
        head = chunk[:chunk.index("async def")]
        assert "@websocket_api.require_admin" in head and "@websocket_api.async_response" in head
    assert [f.__name__ for f in wrb.WS_COMMANDS] == [f"ws_{c}" for c in cmds]
    reg = (CC / "websocket.py").read_text(encoding="utf-8")
    assert "from .ws_robot_beacon import WS_COMMANDS as _robot_beacon_commands" in reg


def test_the_gate_comes_first_except_in_the_safe_direction():
    def body(name):
        s = SRC[SRC.index(f"async def {name}("):]
        return s[:s.index("\n\n\n")]
    for name in ("ws_robot_beacon_results",):
        b = body(name)
        assert b.index("_gate(hass)") < min(b.index(w) for w in ("_ready(", "_vs(", "store_for("))
    b = body("ws_robot_beacon_set")
    assert "if any(changes.values()):\n            _gate(hass)" in b and b.index("_gate(") < b.index("async_set(")
    b = body("ws_robot_beacon_answer")
    assert 'if msg["on"]:\n            _gate(hass)' in b and b.index("_gate(") < b.index("async_answer(")
    assert "_gate(" not in body("ws_robot_beacon_export")


async def test_without_the_addon_only_the_safe_direction_goes_through(rig):
    rig.licensed = False
    for handler, msg in ((wrb.ws_robot_beacon_set, {"on": True}), (wrb.ws_robot_beacon_set, {"outside": True}),
                         (wrb.ws_robot_beacon_results, {}), (wrb.ws_robot_beacon_answer, {"outing": "bo_1", "on": True})):
        conn = await _ws(handler, rig.hass, **msg)
        assert conn.error[0] == "addon_required", handler.__name__
    conn = await _ws(wrb.ws_robot_beacon_set, rig.hass, on=False, outside=False, mop=False)
    assert conn.error is None and conn.result["on"] is False
    conn = await _ws(wrb.ws_robot_beacon_export, rig.hass)
    assert conn.error is None and conn.result["eof"] is True
    conn = await _ws(wrb.ws_robot_beacon_answer, rig.hass, outing="bo_00000001", on=False)
    assert conn.error[0] == "not_found"                                # refused for the answer, never for the add-on


async def test_not_ready_until_padspan_has_loaded(rig):
    rig.hass.data[DOMAIN].pop(DATA_FABRIC)
    for handler, msg in ((wrb.ws_robot_beacon_results, {}), (wrb.ws_robot_beacon_export, {}),
                         (wrb.ws_robot_beacon_answer, {"outing": "bo_1", "on": False})):
        conn = await _ws(handler, rig.hass, **msg)
        assert conn.error[0] == "not_ready", handler.__name__


def test_every_refusal_is_a_closed_code_and_no_other():
    allowed = set(CODES["set"]) | set(CODES["results"]) | set(CODES["export"]) | set(CODES["answer"]) | set(CODES["undo"]) | set(
        CODES["earlier"])
    for name in ("ws_robot_beacon.py", "robot_beacon.py"):
        src = (CC / name).read_text(encoding="utf-8")
        used = set(re.findall(r'RunRefused\("([a-z_]+)"', src))
        assert used <= allowed, (name, used - allowed)
    every = SRC + (CC / "robot_beacon.py").read_text(encoding="utf-8")
    assert set(re.findall(r'RunRefused\("([a-z_]+)"', every)) | {"addon_required"} == allowed   # each one reachable
    assert CODES["act"] == [] and set(rb.ACTS) == {"beacon_skip", "beacon_bypass", "beacon_unbypass", "beacon_tag_back"}


def test_the_schemas_bounds():
    def schema(handler):
        return vol.Schema(handler.ws_schema)
    s = schema(wrb.ws_robot_beacon_answer)
    s({"type": "padspan_ha/robot_beacon_answer", "outing": "b" * 200, "on": True})
    for bad in ("b" * 201, "bo\x00x", 5):
        with pytest.raises(vol.Invalid):
            s({"type": "padspan_ha/robot_beacon_answer", "outing": bad, "on": True})
    with pytest.raises(vol.Invalid):
        s({"type": "padspan_ha/robot_beacon_answer", "outing": "bo_1"})
    e = schema(wrb.ws_robot_beacon_export)
    assert e({"type": "padspan_ha/robot_beacon_export"}) == {"type": "padspan_ha/robot_beacon_export", "offset": 0,
                                                            "limit": 500}
    e({"type": "padspan_ha/robot_beacon_export", "month": "2026-11", "limit": 2000})
    for bad in ({"month": "2026-1"}, {"month": "2026-11x"}, {"limit": 0}, {"limit": 2001}, {"offset": -1}):
        with pytest.raises(vol.Invalid):
            e({"type": "padspan_ha/robot_beacon_export", **bad})
    st = schema(wrb.ws_robot_beacon_set)
    with pytest.raises(vol.Invalid):
        st({"type": "padspan_ha/robot_beacon_set", "detour": True})     # stage 3 has no switch
    with pytest.raises(vol.Invalid):
        st({"type": "padspan_ha/robot_beacon_set", "on": "yes"})
    with pytest.raises(vol.Invalid):
        schema(wrb.ws_robot_beacon_results)({"type": "padspan_ha/robot_beacon_results", "floor_id": "f" * 201})


# ── robot_beacon_set ────────────────────────────────────────────────────────

async def test_set_turns_it_on_and_off_and_answers_the_status_block(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, beacon={})
    conn = await _ws(wrb.ws_robot_beacon_set, rig.hass, on=True, outside=True)
    assert conn.result == rb.status_block(rig.hass, rig.vs) and conn.result["on"] is True and conn.result["outside"]
    assert rig.cfg["since"] and sorted(k for k, _i, _c in rig.tracked) == ["time"]
    since = rig.cfg["since"]
    conn = await _ws(wrb.ws_robot_beacon_set, rig.hass, on=False)
    assert conn.result["on"] is False and rig.tracked == [] and rig.cfg["outside"] is True
    await _ws(wrb.ws_robot_beacon_set, rig.hass, on=True, mop=True)
    assert rig.cfg["since"] == since and rig.cfg["mop"] is True        # since: the first time only


# ── the status block, shape by shape ────────────────────────────────────────

async def test_the_status_block_off(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, beacon={})
    b = await _status(rig)
    _shape(b, fixture("beacon_off.json"))
    assert b == {**fixture("beacon_off.json"), "can": True}


async def test_the_status_block_docked_reading_and_bypassed(rig):
    await rig.eng.async_set({"on": True})
    rig.cfg["f1"] = "passed"                                           # the fixtures' house is past its first check
    got = []
    rig.robot.on_pause = lambda: rig.at(45, lambda: got.append(rb.status_block(rig.hass, rig.vs)))
    await _reading(rig)
    _shape(got[0], fixture("beacon_reading.json"))
    await _home(rig)
    b = await _status(rig)
    _shape(b, fixture("beacon_docked.json"))
    assert b["last"]["pauses"] == 1 and b["last"]["by"] == "padspan" and b["counts"]["pauses"] == 1
    await rb.async_act(rig.hass, rig.vs, "beacon_bypass")
    b = await _status(rig)
    _shape(b, fixture("beacon_bypassed.json"))
    assert b["bypass"] == {"on": True, "next": True}
    _shape(rb.atlas_block(rig.hass, rig.vs), fixture("atlas_beacon_docked.json")["beacon"])


async def test_the_status_block_stuck(rig):
    await rig.eng.async_set({"on": True})
    rig.cfg["f1"] = "passed"
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    b = await _status(rig)
    _shape(b, fixture("beacon_stuck.json"))
    _shape(rb.atlas_block(rig.hass, rig.vs), fixture("atlas_beacon_stuck.json")["beacon"])


async def test_the_status_block_after_a_restart(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 400)
    rig.cfg["since"] = "2026-11-28T09:00:00+00:00"
    rig.eng.start()
    await rig.drain()
    _shape(await _status(rig), fixture("beacon_restart.json"))


async def test_the_status_block_auto_off(rig):
    await rig.eng.async_set({"on": True})
    rig.robot.resume_effect = "new_job"
    await _reading(rig)
    await rig.drain()
    b = await _status(rig)
    _shape(b, fixture("beacon_auto_off.json"))
    assert rb.atlas_block(rig.hass, rig.vs) is None                    # off: nothing on the Atlas


async def test_the_status_block_no_pause_resume(rig):
    await rig.eng.async_set({"on": True})
    rig.robot.can = False
    b = await _status(rig)
    _shape(b, fixture("beacon_no_pause.json"))
    assert b["why"] == "no_pause_resume" and rb.atlas_block(rig.hass, rig.vs) is None


async def test_the_atlas_block_while_a_reading_runs(rig):
    got = []
    rig.robot.on_pause = lambda: rig.at(45, lambda: got.append(rb.atlas_block(rig.hass, rig.vs)))
    await _reading(rig)
    _shape(got[0], fixture("atlas_beacon_reading.json")["beacon"])


@pytest.mark.parametrize("change, why", [
    (lambda r: r.lk.update(enabled=False), "no_link"), (lambda r: r.vs.data["walker"].update(tag=""), "no_tag"),
    (lambda r: r.lk.pop("dock"), "no_dock"), (lambda r: setattr(r.robot, "can", False), "no_pause_resume"),
    (lambda r: setattr(r, "heard_age", 91.0), "not_heard"), (lambda r: None, None)])
def test_why_in_its_order(rig, change, why):
    change(rig)
    assert rb.status_block(rig.hass, rig.vs)["why"] == why
    assert why is None or why in CODES["why"]
    assert (rb.atlas_block(rig.hass, rig.vs) or {}).get("can_bypass", False) is (why is None)


# ── robot_beacon_results ────────────────────────────────────────────────────

async def test_results_have_the_scoreboards_shape_and_are_kept_per_rev(rig):
    recs, outs = _scripted()
    for r in recs:
        await rig.store.async_append(r)
    for o in outs.values():
        await rig.store.async_append(o)
    rig.store.data["survey"] = {"main": SURVEY}
    conn = await _ws(wrb.ws_robot_beacon_results, rig.hass)
    assert conn.error is None
    want = fixture("beacon_results.json")
    assert key_tree({k: v for k, v in conn.result.items()}) == key_tree(want)
    assert conn.result["floor_id"] == "main" and conn.result["floors"] == ["main"]
    assert [c["result"] for c in conn.result["cells"]] == [c["result"] for c in want["cells"]]

    async def boom(*a, **kw):
        raise AssertionError("read again")
    rig.store.async_records = boom
    again = await _ws(wrb.ws_robot_beacon_results, rig.hass)
    assert again.result is conn.result                                 # the same rev: nothing read


async def test_results_with_no_record_or_a_scoring_failure_are_the_empty_answer(rig, monkeypatch):
    conn = await _ws(wrb.ws_robot_beacon_results, rig.hass)
    assert conn.result == fixture("beacon_results_empty.json")
    await rig.store.async_append({"v": 1, "kind": "pause", "id": "bp_00000001", "ts": T0})
    monkeypatch.setattr(wrb.S, "split", lambda *a, **kw: 1 / 0)
    conn = await _ws(wrb.ws_robot_beacon_results, rig.hass)
    assert conn.result == fixture("beacon_results_empty.json")


# ── robot_beacon_export ─────────────────────────────────────────────────────

async def test_export_pages_a_month_at_a_time_with_the_manifest_first(rig):
    nov, dec = 1_795_000_000.0, 1_797_000_000.0                        # 2026-11-19, 2026-12-12 (UTC)
    rig.t = dec
    for i in range(3):
        await rig.store.async_append({"v": 1, "kind": "still", "id": f"bs_{i:08x}", "ts": nov + i})
    await rig.store.async_append({"v": 1, "kind": "still", "id": "bs_dec00001", "ts": dec})
    a = (await _ws(wrb.ws_robot_beacon_export, rig.hass, limit=2)).result
    assert a["months"] == ["2026-11", "2026-12"] and a["month"] == "2026-11" and a["offset"] == 0
    assert len(a["lines"]) == 2 and a["eof"] is False and a["manifest"]["rev"] == 4
    b = (await _ws(wrb.ws_robot_beacon_export, rig.hass, month="2026-11", offset=2, limit=2)).result
    assert len(b["lines"]) == 1 and b["eof"] is True and b["manifest"] is None
    c = (await _ws(wrb.ws_robot_beacon_export, rig.hass, month="2026-12")).result
    assert [json.loads(x)["id"] for x in c["lines"]] == ["bs_dec00001"] and c["manifest"] is None
    empty = (await _ws(wrb.ws_robot_beacon_export, rig.hass, month="2025-01")).result
    assert empty["lines"] == [] and empty["eof"] is True


# ── robot_beacon_answer ─────────────────────────────────────────────────────

async def test_the_held_answer_writes_an_answer_record_and_no_calibration(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100)
    rig.eng.start()
    await rig.drain()
    assert rig.store.data["held"]["bo_0a0b0c0d"]["n"] == 1
    conn = await _ws(wrb.ws_robot_beacon_answer, rig.hass, outing="bo_0a0b0c0d", on=True)
    assert conn.result == {"ok": True, "held": 1, "on": True} and "bo_0a0b0c0d" not in rig.store.data["held"]
    (ans,) = await rig.records("answer")
    assert ans["outing"] == "bo_0a0b0c0d" and ans["on"] is True and ans["id"].startswith("ba_")
    conn = await _ws(wrb.ws_robot_beacon_answer, rig.hass, outing="bo_0a0b0c0d", on=False)
    assert conn.error[0] == "nothing_held"
    conn = await _ws(wrb.ws_robot_beacon_answer, rig.hass, outing="bo_ffffffff", on=False)
    assert conn.error[0] == "not_found"
    assert rig.vs.data["pending"] == []


async def test_a_hold_older_than_a_week_is_nothing_held(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100)
    rig.eng.start()
    await rig.drain()
    rig.t += 8 * 86400
    conn = await _ws(wrb.ws_robot_beacon_answer, rig.hass, outing="bo_0a0b0c0d", on=True)
    assert conn.error[0] == "nothing_held"


# ── Skip, Bypass and Turn back on (robot_vacuum_clean's closed actions) ─────

async def test_the_three_actions_answer_closed_words_and_never_refuse(rig):
    rig.eng.start()
    words = []
    for act in ("beacon_skip", "beacon_bypass", "beacon_bypass", "beacon_unbypass", "beacon_unbypass", "nonsense"):
        words.append((await rb.async_act(rig.hass, rig.vs, act))["done"])
    assert words == ["nothing", "bypassed", "bypassed", "unbypassed", "unbypassed", "nothing"]
    rig.licensed = False                                               # the engine itself never refuses for it
    assert (await rb.async_act(rig.hass, rig.vs, "beacon_bypass"))["done"] == "bypassed"
