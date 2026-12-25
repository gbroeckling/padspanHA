# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Tightening on a house (robot_tighten.py, ws_robot_tighten.py): the two switches, off by default; the corrections
versioned apart from calibration; what the coordinator applies; Undo and roll back; the held-out effect; the
opt-in counters; and the program's hooks (a clean written, the held question answered, a poll's guess kept).

Runs on the program's own rig (tests/robot_beacon_rig.py: a fake clock, store and Home Assistant), with readings
shaped as robot_beacon.py writes them (tests/robot_beacon_world.py).
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_tighten as RT
from custom_components.padspan_ha import telemetry as TEL
from custom_components.padspan_ha import ws_robot_tighten as W
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.subzones import room_at
from tests.conftest import MockStore
from tests.robot_beacon_rig import Rig
from tests.robot_beacon_world import FLOOR, ROOMS, outing, pause

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
T0 = 1_796_000_000.0
SPOTS = [(2.25, 1.25), (2.75, 1.75), (3.25, 1.25), (2.25, 2.25), (3.25, 2.25), (2.75, 0.75)]


class FakeSettings:
    def __init__(self) -> None:
        self.data = {"positioning_room_floor": False}
        self.sets: list[dict] = []

    async def async_set(self, **kw):
        self.sets.append(kw)
        self.data = {**self.data, **kw}
        return self.data


@pytest.fixture
def rig(monkeypatch, tmp_path):
    r = Rig(monkeypatch, tmp_path)
    ts = RT.TightenStore(r.hass)
    ts.store = MockStore()
    r.hass.data[DOMAIN][RT.DATA_STORE] = ts
    r.settings = FakeSettings()
    r.hass.data[DOMAIN][DATA_SETTINGS] = r.settings
    r.ts = ts
    return r


def _reading(rid, tx, ty, gx, gy, ts, oid):
    """A probe pause: a survey one is the scoreboard's held-out set, which no correction learns from."""
    return pause(rid, tx, ty, room_at(ROOMS, FLOOR, tx, ty), ts=ts, outing=oid, stream="probe",
                 answer=(gx, gy, room_at(ROOMS, FLOOR, gx, gy)))


async def _clean_written(rig, oid, spots, *, dx=2.4, t0=T0, tag="proven", came_off=False):
    """A clean's pauses and its outing record in the store, as robot_beacon.py writes them; the robot truly in the
    Kitchen, PadSpan's guesses dx east, in the Hall."""
    recs = [_reading(f"bp_{oid}_{i}", x, y, x + dx + 0.03 * i, y, t0 + i * 60, oid) for i, (x, y) in enumerate(spots)]
    for rec in recs:
        await rig.store.async_append(rec)
    await rig.store.async_append(outing(oid, {r["id"]: tag for r in recs}, ts=t0 + 3000, came_off=came_off))
    return recs


async def _two_cleans(rig):
    await _clean_written(rig, "bo_1", SPOTS[:3])
    await _clean_written(rig, "bo_2", SPOTS[3:], t0=T0 + 10_000)


async def test_the_robovacs_survey_is_never_learnt_from(rig):
    """The scoreboard is scored at the survey's pauses: a correction learnt there would be graded as if unseen."""
    for oid, t0, spots in (("bo_1", T0, SPOTS[:3]), ("bo_2", T0 + 10_000, SPOTS[3:])):
        recs = [{**_reading(f"bp_{oid}_{i}", x, y, x + 2.4, y, t0 + i * 60, oid), "stream": "survey"} for i, (x, y) in enumerate(spots)]
        for rec in recs:
            await rig.store.async_append(rec)
        await rig.store.async_append(outing(oid, {r["id"]: "proven" for r in recs}, ts=t0 + 3000))
    await RT.async_rebuild(rig.hass, rig.vs)
    assert not rig.ts.data.get("batches"), "nothing to learn from but the held-out survey"


# ── off by default ────────────────────────────────────────────────────────────

async def test_off_by_default_nothing_is_applied(rig):
    assert RT.tighten_on(rig.vs) is False and RT.room_floor_on(rig.hass) is False
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["positioning_room_floor"] is False
    await _two_cleans(rig)
    await RT.async_rebuild(rig.hass, rig.vs)
    # A batch is worked out (so the card can say what it would do), but nothing is applied with the switch off.
    assert rig.ts.data["active"] == 1 and RT.active(rig.hass) is None
    assert RT.DATA_ACTIVE not in rig.hass.data[DOMAIN]
    st = await RT.async_status(rig.hass, rig.vs)
    assert st["tighten"] is False and st["live"] is False and st["rooms"][0]["status"] == "applied"


async def test_on_it_applies_the_active_batch_and_counts_a_live_day(rig):
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    assert rig.vs.data["robot"]["beacon"]["tighten"] is True
    a = RT.active(rig.hass)
    assert a["v"] == 1 and set(a["shifts"]) == {(FLOOR, "Hall")}
    dx, dy = a["shifts"][(FLOOR, "Hall")]
    assert dx == pytest.approx(-2.43, abs=0.05) and dy == pytest.approx(0.0, abs=1e-6)
    assert "robot_tighten:on" in rig.daily and "robot_tighten:batch_made" in rig.counted
    # Without the add-on nothing is applied.
    rig.licensed = False
    RT.refresh(rig.hass, rig.vs, rig.ts)
    assert RT.active(rig.hass) is None


async def test_the_same_readings_make_no_new_version_and_new_ones_do(rig):
    await _two_cleans(rig)
    await RT.async_rebuild(rig.hass, rig.vs)
    await RT.async_rebuild(rig.hass, rig.vs)
    assert [b["v"] for b in rig.ts.data["batches"]] == [1]
    await _clean_written(rig, "bo_3", [(3.75, 2.75)], t0=T0 + 20_000)
    await RT.async_rebuild(rig.hass, rig.vs)
    assert [b["v"] for b in rig.ts.data["batches"]] == [1, 2] and rig.ts.data["active"] == 2
    assert rig.counted.count("robot_tighten:batch_made") == 2


async def test_nothing_without_enough_readings(rig):
    await _clean_written(rig, "bo_1", SPOTS[:3])
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    st = await RT.async_status(rig.hass, rig.vs)
    (room,) = st["rooms"]
    assert room["status"] == "waiting" and room["need"] == {"readings": 1, "spots": 0, "outings": 1}
    assert RT.active(rig.hass) is None and st["live"] is False and st["tighten"] is True


async def test_readings_from_after_the_tag_came_off_are_never_used(rig):
    await _clean_written(rig, "bo_1", SPOTS[:3], tag="left_out", came_off=True)
    await _clean_written(rig, "bo_2", SPOTS[3:], t0=T0 + 10_000, tag="left_out", came_off=True)
    await RT.async_rebuild(rig.hass, rig.vs)
    assert rig.ts.data["batches"] == [] and rig.ts.data["active"] is None


# ── the held-out effect ───────────────────────────────────────────────────────

async def test_the_card_says_how_much_closer_on_readings_the_batch_never_saw(rig):
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    st = await RT.async_status(rig.hass, rig.vs)
    assert st["all"] is None and st["new"] == 0 and st["rooms"][0]["effect"] is None   # nothing to say yet
    await _clean_written(rig, "bo_3", [(2.25, 1.25), (3.25, 2.25), (2.75, 1.75)], t0=T0 + 20_000)
    await RT.async_after_records(rig.hass, rig.vs)
    st = await RT.async_status(rig.hass, rig.vs)
    assert st["active"] == 2 and st["new"] == 3
    assert st["all"]["n"] == 3 and st["all"]["gain_m"] > 2.0 and st["all"]["with_m"] < 0.3
    hall = next(r for r in st["rooms"] if r["room"] == "Hall")
    assert hall["effect"]["n"] == 3 and hall["effect"]["room_with"] == 3 and hall["effect"]["room_without"] == 0
    # Counted once, when the batch after them was made: in the bucket of more than 1 m closer.
    assert rig.counted.count("robot_tighten:heldout_closer_1m") == 1


async def test_a_room_that_got_worse_is_held_back_and_no_longer_moved(rig):
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    # Later the robot really stands where PadSpan guesses, in the Hall: the correction now moves the wrong way.
    recs = [_reading(f"bp_w_{i}", x, y, x, y, T0 + 20_000 + i, "bo_3")
            for i, (x, y) in enumerate([(5.25, 1.25), (5.75, 1.75), (6.25, 1.25)])]
    for r in recs:
        await rig.store.async_append(r)
    await rig.store.async_append(outing("bo_3", {r["id"]: "proven" for r in recs}, ts=T0 + 23_000))
    await RT.async_after_records(rig.hass, rig.vs)
    assert rig.ts.data["held_back"] == [[FLOOR, "Hall"]]
    st = await RT.async_status(rig.hass, rig.vs)
    hall = next(r for r in st["rooms"] if r["room"] == "Hall")
    assert hall["status"] == "held_back" and RT.active(rig.hass) is None
    assert rig.counted.count("robot_tighten:heldout_worse") == 1


# ── Undo and roll back ────────────────────────────────────────────────────────

async def test_undo_turns_both_off_archives_every_batch_and_stops_applying_at_once(rig):
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True, room_floor=True)
    assert RT.active(rig.hass) is not None and rig.settings.data["positioning_room_floor"] is True
    kept = [dict(b) for b in rig.ts.data["batches"]]
    await RT.async_undo(rig.hass, rig.vs)
    assert RT.active(rig.hass) is None and RT.tighten_on(rig.vs) is False
    assert rig.settings.data["positioning_room_floor"] is False
    assert rig.ts.data["batches"] == [] and rig.ts.data["active"] is None
    (arch,) = rig.ts.data["archived"]
    assert arch["batches"] == kept and arch["active"] == 1                  # kept, never deleted
    assert rig.counted.count("robot_tighten:undo") == 1
    st = await RT.async_status(rig.hass, rig.vs)
    assert st["archived"] == 1 and st["rooms"] == [] and st["tighten"] is False and st["room_floor"] is False


async def test_after_undo_turning_on_again_brings_back_no_old_batch_and_keeps_a_worse_room_held_back(rig):
    """The card says new corrections come from the next cleans: the same readings make nothing again (not the batch
    in use, not one rolled back), and a room its readings said got worse stays held back."""
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    await _clean_written(rig, "bo_3", [(3.75, 2.75)], dx=-1.0, t0=T0 + 20_000)
    await RT.async_after_records(rig.hass, rig.vs)
    assert await RT.async_rollback(rig.hass, rig.vs) is True
    await RT.async_undo(rig.hass, rig.vs)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    assert rig.ts.data["batches"] == [] and rig.ts.data["active"] is None and RT.active(rig.hass) is None


async def test_a_room_held_back_stays_held_back_after_undo_and_on_again(rig):
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    recs = [_reading(f"bp_w_{i}", x, y, x, y, T0 + 20_000 + i, "bo_3")
            for i, (x, y) in enumerate([(5.25, 1.25), (5.75, 1.75), (6.25, 1.25)])]
    for r in recs:
        await rig.store.async_append(r)
    await rig.store.async_append(outing("bo_3", {r["id"]: "proven" for r in recs}, ts=T0 + 23_000))
    await RT.async_after_records(rig.hass, rig.vs)
    assert rig.ts.data["held_back"] == [[FLOOR, "Hall"]]
    await RT.async_undo(rig.hass, rig.vs)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    await _clean_written(rig, "bo_4", [(2.25, 1.25)], t0=T0 + 40_000)
    await RT.async_after_records(rig.hass, rig.vs)
    assert rig.ts.data["active"] is not None and rig.ts.data["held_back"] == [[FLOOR, "Hall"]]
    assert RT.active(rig.hass) is None


async def test_undo_keeps_at_most_five_archives(rig):
    for i in range(7):
        rig.ts.data["batches"] = [{"v": i, "hash": f"h{i}", "rooms": []}]
        await RT.async_undo(rig.hass, rig.vs)
    assert [a["batches"][0]["v"] for a in rig.ts.data["archived"]] == [2, 3, 4, 5, 6]


async def test_roll_back_puts_the_batch_before_back_and_never_reuses_the_bad_one(rig):
    await _two_cleans(rig)
    await RT.async_set(rig.hass, rig.vs, tighten=True)
    await _clean_written(rig, "bo_3", [(3.75, 2.75)], dx=-1.0, t0=T0 + 20_000)
    await RT.async_after_records(rig.hass, rig.vs)
    assert rig.ts.data["active"] == 2
    st = await RT.async_status(rig.hass, rig.vs)
    assert st["can_rollback"] is True
    assert await RT.async_rollback(rig.hass, rig.vs) is True
    assert rig.ts.data["active"] == 1 and rig.ts.batch(2)["rolled_back"] is True
    assert RT.active(rig.hass)["v"] == 1 and rig.counted.count("robot_tighten:rollback") == 1
    # Nothing older left: no further roll back.
    assert await RT.async_rollback(rig.hass, rig.vs) is False
    # The same readings never make the rolled-back batch again.
    await RT.async_rebuild(rig.hass, rig.vs)
    assert rig.ts.data["active"] == 1 and len(rig.ts.data["batches"]) == 2


async def test_only_the_last_twenty_batches_are_kept(rig):
    await _two_cleans(rig)
    for i in range(22):
        await _clean_written(rig, f"bo_x{i}", [(2.25 + 0.01 * i, 2.75)], t0=T0 + 30_000 + 5000 * i)
        await RT.async_rebuild(rig.hass, rig.vs)
    vs = [b["v"] for b in rig.ts.data["batches"]]
    assert len(vs) == RT.KEEP_BATCHES and vs == list(range(3, 23)) and rig.ts.data["active"] == 22


# ── the program's hooks ───────────────────────────────────────────────────────

async def test_a_clean_written_brings_the_batch_up_to_date(rig, monkeypatch):
    calls = []

    async def spy(hass, vs):
        calls.append(vs)
    monkeypatch.setattr(RT, "async_after_records", spy)
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(5):
        await rig.tick()
        await rig.drain()
    await rig.dock()
    await rig.drain()
    assert calls == [rig.vs]


async def test_the_hooks_never_raise_into_the_program(rig, monkeypatch):
    async def boom(hass, vs):
        raise RuntimeError("x")
    monkeypatch.setattr(RT, "async_rebuild", boom)
    await RT.async_after_records(rig.hass, rig.vs)
    RT.on_start(SimpleNamespace(data={}), None)


def test_a_poll_keeps_the_guess_a_correction_moved():
    pc = SimpleNamespace(data={"ble:AA": {"address": "AA", "x_m": 3.0, "y_m": 1.0, "floor_id": FLOOR, "room": "Kitchen",
                                          "age_s": 1.0, "tighten_from": [5.4, 1.0]}})
    est = rb._estimate(pc, "AA")
    assert est["from"] == [5.4, 1.0]
    r = {"settled": 100.0, "resume_sent": None, "polls": [], "psm": []}
    rb.BeaconEngine._poll_into(r, est, 150.0)
    assert r["polls"][0][8] == [5.4, 1.0] and len(r["polls"][0]) == 11      # then the vote's floor and the gate
    del pc.data["ble:AA"]["tighten_from"]
    est = rb._estimate(pc, "AA")
    assert "from" not in est
    rb.BeaconEngine._poll_into(r, est, 160.0)
    assert r["polls"][1][8] is None and len(r["polls"][1]) == 11    # nothing moved: no guess before it


# ── the commands ──────────────────────────────────────────────────────────────

def test_four_admin_commands_registered_beside_the_programs():
    names = [f.__name__ for f in W.WS_COMMANDS]
    assert names == ["ws_robot_tighten_status", "ws_robot_tighten_set", "ws_robot_tighten_undo",
                     "ws_robot_tighten_rollback"]
    src = (CC / "ws_robot_tighten.py").read_text(encoding="utf-8")
    assert src.count("@websocket_api.require_admin") == 4
    reg = (CC / "websocket.py").read_text(encoding="utf-8")
    assert "from .ws_robot_tighten import WS_COMMANDS as _robot_tighten_commands" in reg


def _call(handler):
    """The handler under the decorators (as tests/test_robot_beacon_ws.py reaches them)."""
    f = handler
    while hasattr(f, "__wrapped__"):
        f = f.__wrapped__
    return f


@pytest.fixture
def wsrig(rig, monkeypatch):
    import custom_components.padspan_ha.ws_vacuum as WV

    async def _store(hass, msg=None):        # msg: the request, naming its robot (robot_fleet.py)
        return rig.vs
    monkeypatch.setattr(WV, "_store", _store)
    return rig


async def _send(handler, hass, **msg):
    conn = MagicMock()
    await _call(handler)(hass, conn, {"id": 1, **msg})
    return conn


async def test_turning_the_corrections_on_needs_the_addon_and_nothing_else_does(wsrig):
    rig = wsrig
    rig.licensed = False
    c = await _send(W.ws_robot_tighten_set, rig.hass, tighten=True)
    assert c.send_error.call_args.args[1] == "addon_required" and not RT.tighten_on(rig.vs)
    # The room's floor is a Settings key, free of the add-on: never refused here.
    c = await _send(W.ws_robot_tighten_set, rig.hass, room_floor=True)
    assert not c.send_error.called and rig.settings.data["positioning_room_floor"] is True
    c = await _send(W.ws_robot_tighten_set, rig.hass, tighten=False, room_floor=False)
    assert c.send_result.called and not c.send_error.called
    c = await _send(W.ws_robot_tighten_undo, rig.hass)
    assert c.send_result.called and c.send_result.call_args.args[1]["tighten"] is False
    c = await _send(W.ws_robot_tighten_rollback, rig.hass)
    assert c.send_error.call_args.args[1] == "nothing_to_roll_back"


async def test_the_switches_through_the_command_answer_the_status(wsrig):
    rig = wsrig
    await _two_cleans(rig)
    c = await _send(W.ws_robot_tighten_set, rig.hass, tighten=True, room_floor=True)
    out = c.send_result.call_args.args[1]
    assert out["tighten"] is True and out["room_floor"] is True and out["live"] is True and out["active"] == 1
    assert set(out) >= {"rooms", "all", "batches", "can_rollback", "archived", "limits", "new"}
    assert out["limits"] == {"readings": 4, "spots": 3, "outings": 2, "heldout": 3, "max_shift_m": 2.5,
                             "agree_m": 1.0, "close_m": 0.5}
    c = await _send(W.ws_robot_tighten_status, rig.hass)
    assert c.send_result.call_args.args[1]["live"] is True


async def test_not_ready_before_the_fabric(wsrig):
    rig = wsrig
    from custom_components.padspan_ha.const import DATA_FABRIC
    rig.hass.data[DOMAIN].pop(DATA_FABRIC)
    for h in W.WS_COMMANDS:
        c = await _send(h, rig.hass)
        assert c.send_error.call_args.args[1] == "not_ready"


# ── calibration, counters ─────────────────────────────────────────────────────

def test_nothing_here_writes_calibration():
    for name in ("robot_tighten.py", "ws_robot_tighten.py", "robot_beacon_tighten.py"):
        src = (CC / name).read_text(encoding="utf-8")
        for word in ("DATA_CALIBRATION", "calibration_store", "async_add_point", "async_delete_points",
                     "async_set_weights", "take_pending", "scanner_offsets"):
            assert word not in src, (name, word)


SITE = re.compile(r'count_event(?:_daily)?\([^,()]*,\s*"robot_tighten:([a-z0-9_]+)"')


def test_every_counter_word_has_one_literal_site_and_nothing_a_house_could_put_there():
    sites: dict[str, list[str]] = {}
    for p in sorted(CC.glob("*.py")):
        for w in SITE.findall(p.read_text(encoding="utf-8")):
            sites.setdefault(w, []).append(p.name)
    assert set(sites) == set(TEL.ROBOT_TIGHTEN_WORDS), set(sites) ^ set(TEL.ROBOT_TIGHTEN_WORDS)
    assert all(v == ["robot_tighten.py"] for v in sites.values()), sites
    for w in TEL.ROBOT_TIGHTEN_WORDS:
        assert TEL.event_allowed(f"robot_tighten:{w}")
    for bad in ("robot_tighten:Kitchen", "robot_tighten:main", "robot_tighten:", "robot_tighten:on:Hall",
                "robot_tighten:2.4"):
        assert not TEL.event_allowed(bad), bad
    for p in sorted(CC.glob("*.py")):
        src = p.read_text(encoding="utf-8").replace(
            'ROBOT_TIGHTEN_EVENTS: frozenset[str] = frozenset(f"robot_tighten:{w}" for w in ROBOT_TIGHTEN_WORDS)', "")
        assert not re.search(r'f"robot_tighten:\{', src), p.name
    daily = re.findall(r'count_event_daily\([^,()]*,\s*"robot_tighten:([a-z0-9_]+)"',
                       (CC / "robot_tighten.py").read_text(encoding="utf-8"))
    assert sorted(daily) == ["applied", "floor_on", "on"]


def test_the_report_says_what_the_counters_are():
    src = (CC / "telemetry.py").read_text(encoding="utf-8")
    assert "(ROBOT_TIGHTEN_EVENTS); counts only" in " ".join(src.split())
    assert "\n            or name in ROBOT_TIGHTEN_EVENTS\n" in src
    assert TEL._FEATURE_ON_ONLY["positioning_room_floor"] == "room_floor"
