"""The Beacon improvement program's engine (robot_beacon.py; contracts §21.5-§21.6, §21.11.3).

The owner's rules, each held here: pause in place with the robot's own Pause and resume with its own Start, never a
go-to and never a button; 90 s readings, PadSpan's answer scored only from 40 s after the settle; at most pause time
so far + 105 s <= 30 % of cleaning time so far, never passed; only sweep cleans PadSpan started, never a mop job or a
clean started elsewhere (unless he allows it); Bypass for the next clean only; the first resume checked to carry on
the same job (F1); a restart during a pause resumes the robot; two failures turn the program off; the nightly 03:00
dock reading, never a command; measuring only, never calibration; off by default. The robot is scripted and the clock
is fake (tests/robot_beacon_rig.py).
"""

from __future__ import annotations

import asyncio
import copy
import random
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_mark as RM
from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN
from tests.robot_beacon_rig import DOCK, ENTITY, RX, T0, TAG, TRACK, TZ, Rig, rssi_at

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
BEACON_FILES = sorted(CC.glob("robot_beacon*.py")) + [CC / "ws_robot_beacon.py"]

# §21.3.3's pause record, key by key.
PAUSE_KEYS = {"v", "kind", "id", "ts", "outing", "stream", "cell", "value", "n", "of", "truth", "robot", "readings",
              "polls", "psm", "context", "versions", "gates", "tag"}
TRUTH_KEYS = {"x_m", "y_m", "spread_m", "drift_m", "floor_id", "room", "edge_m", "a0", "a1", "positions", "map_id",
              "robot_map_id", "link", "frame", "dock_m"}
ROBOT_KEYS = {"kind", "by", "how", "mode", "status0", "task0", "status1", "task1", "battery0", "battery1", "sent",
              "settled", "resume_sent", "resumed", "job0", "job1", "continued", "retried", "cut"}
VERSION_KEYS = {"padspan", "settings", "cal_n", "cal", "offsets", "poll_s", "integration", "adv_ms", "mount"}
OUTING_KEYS = {"v", "kind", "id", "ts", "started", "ended", "ended_by", "by", "how", "preset", "scope", "rooms",
               "floor_id", "robot_kind", "mode", "frame", "bypassed", "quiet", "cleaning_s", "pauses_s", "pct",
               "forecast_s", "planned", "pauses", "stills", "docks", "skips", "tag", "came_off", "track", "published",
               "versions", "judged"}
OPEN_KEYS = {"rec", "outing", "sent", "until", "x_m", "y_m", "floor_id", "room", "job", "asked"}


@pytest.fixture
def rig(monkeypatch, tmp_path):
    return Rig(monkeypatch, tmp_path)


async def _reading(rig: Rig, *, mark: bool = True, start: bool = True) -> None:
    """A clean PadSpan sent, to its first reading, and that reading to its end."""
    if start:
        rig.eng.start()
    if mark:
        rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()


async def _clean(rig: Rig, ticks: int, *, mark: bool = True) -> None:
    rig.eng.start()
    if mark:
        rig.mark()
    rig.begin()
    for _ in range(ticks):
        await rig.tick()
        await rig.drain()


async def _home(rig: Rig) -> dict:
    """The robot docks: the outing ends (after its dock listen) and its record is written."""
    await rig.dock()
    await rig.drain()
    outs = await rig.records("outing")
    return outs[-1] if outs else {}


def _pauses(rig: Rig) -> int:
    return len(rig.sent("pause"))


# ── off by default ──────────────────────────────────────────────────────────

async def test_off_by_default_nothing_listens_nothing_is_recorded_nothing_is_sent(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, beacon={})
    rig.vs.data["robot"].pop("beacon")
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(120):
        await rig.tick()
    await rig.drain()
    assert rig.robot.calls == [] and rig.tracked == [] and rig.pc.listeners == []
    assert rig.hass.bus.count(rb.EVENT_CALL_SERVICE) == 0
    # The one save is whose clean it is (robot_mark, for home on an error), with nothing of the program in it.
    assert rig.saves == [None] and await rig.records() == [] and rig.counted == [] and rig.daily == []
    assert rig.eng.o is None and "beacon" not in rig.vs.data["robot"]
    # The stop listener alone, and it does nothing unless a pause is open.
    assert rig.hass.bus.count(rb.EVENT_HOMEASSISTANT_STOP) == 1
    await rig.hass.bus.fire(rb.EVENT_HOMEASSISTANT_STOP)
    assert rig.robot.calls == []
    # Its blocks: the off one, and none on the Atlas.
    assert rb.status_block(rig.hass, rig.vs)["on"] is False and rb.atlas_block(rig.hass, rig.vs) is None


async def test_turned_on_it_listens_and_turned_off_it_lets_go(rig):
    rig.eng.start()
    assert [k for k, _i, _c in rig.tracked] == ["time"]                # a Valetudo-shaped link: no camera to follow
    rig.lk["read"] = "camera_attrs"
    rig.lk["ref"] = "camera.mova_p10_map"
    rig.vs.data["robot"]["url"] = ""
    await rig.eng.async_set({"on": False})
    assert rig.tracked == []
    await rig.eng.async_set({"on": True})
    assert sorted(k for k, _i, _c in rig.tracked) == ["state", "time"]
    assert [i for k, i, _c in rig.tracked if k == "state"] == [[ENTITY, "camera.mova_p10_map"]]


# ── the reading ─────────────────────────────────────────────────────────────

async def test_a_reading_pause_settle_listen_resume_check_and_its_record(rig):
    seen = []

    def paused():
        seen.append(copy.deepcopy(rig.saves[-1]))
        for dt in (20, 45, 70):                                        # the store's ticks go on while it listens
            rig.at(dt, lambda: rig.tick(move=False))
    rig.robot.on_pause = paused
    rig.robot.pause_delay, rig.robot.resume_delay = 3.0, 4.0
    rig.robot.battery = 39                                             # room in the budget: no pause before 450 s
    await _clean(rig, 47)
    rig.robot.battery = 80
    await _reading(rig, mark=False, start=False)
    # Write-ahead: the open pause was saved before Pause was sent.
    op = seen[0]["open"]
    assert set(op) == OPEN_KEYS and op["until"] == op["sent"] + 105.0 and op["asked"] is False
    assert seen[0]["outing_open"]["pauses"] == [op["rec"]]
    # Only the robot's own Pause and Start, each with the program's own context; never a go-to or a button.
    cmds = rig.commands()
    assert [c[0] for c in cmds] == ["pause", "resume"] and cmds[0][1].id != cmds[1][1].id
    (rec,) = await rig.records("pause")
    assert set(rec) == PAUSE_KEYS and set(rec["truth"]) == TRUTH_KEYS and set(rec["robot"]) == ROBOT_KEYS
    assert set(rec["versions"]) == VERSION_KEYS and set(rec["readings"]) == {"t0", "sampler", "rx", "silent"}
    assert set(rec["gates"]) == {"fresh", "drift", "dock", "frame", "rx3", "paused", "no_error"}
    assert all(rec["gates"].values()), rec["gates"]
    ro = rec["robot"]
    assert rec["id"] == op["rec"] and rec["tag"] == "pending" and rec["kind"] == "pause" and rec["v"] == 1
    assert ro["settled"] - ro["sent"] == pytest.approx(3.0, abs=1.01)
    assert ro["resume_sent"] - ro["settled"] == pytest.approx(rb.PAUSE_S, abs=1.01)            # 90 s from the settle
    assert ro["resumed"] - ro["resume_sent"] == pytest.approx(4.0, abs=1.01)
    assert ro["continued"] is True and ro["cut"] is None and ro["retried"] is False
    assert ro["job1"]["time"] >= ro["job0"]["time"] and ro["by"] == "padspan" and ro["how"] == "zones"
    assert rec["readings"]["sampler"] == "every" and set(rec["readings"]["rx"]) == set(RX)
    rows = rec["readings"]["rx"]["aa:bb:cc:dd:ee:01"]
    assert rows[0][0] == 0 and rows[-1][0] <= 90 and all(len(r) == 5 for r in rows)
    # PadSpan's answer every poll of the 90 s; scored only from 40 s after the settle.
    assert rec["polls"] and all(0 <= p[0] <= 90 for p in rec["polls"])
    pub = S.published(rec)
    assert pub is not None and pub["n"] == sum(1 for p in rec["polls"] if p[0] >= S.PUBLISHED_FROM_S)
    assert rig.counted == ["robot_dwell:skip_battery", "robot_dwell:pause_made", "robot_dwell:f1_passed",
                           "robot_dwell:pause_resumed"]
    assert rig.cfg["open"] is None and rig.cfg["f1"] == "passed"
    # The outing: pause time from Pause sent until Cleaning is seen again.
    out = await _home(rig)
    assert set(out) == OUTING_KEYS and out["ended_by"] == "docked" and out["pauses"] == [rec["id"]]
    assert out["pauses_s"] == pytest.approx(ro["resumed"] - ro["sent"], abs=0.2)
    assert out["pauses_s"] <= 0.30 * out["cleaning_s"]
    assert out["by"] == "padspan" and out["how"] == "zones" and out["scope"] == "rooms"
    assert rig.cfg["outing_open"] is None
    assert [c[0] for c in rig.commands()] == ["pause", "resume"]       # nothing more after: no home, ever


async def test_the_status_says_what_a_reading_is_doing(rig):
    blocks = []

    def look():
        blocks.append(rb.status_block(rig.hass, rig.vs))
        blocks.append(rb.atlas_block(rig.hass, rig.vs))
    rig.robot.on_pause = lambda: rig.at(46, look)
    await _reading(rig)
    st, at = blocks
    assert st["reading"]["n"] == 1 and st["reading"]["left_s"] == pytest.approx(44, abs=1)
    assert st["reading"]["room"] in ("Kitchen", "Hall") and st["outing"]["pauses"] == 1 and st["outing"]["by"] == "padspan"
    assert at == {"on": True, "reading": st["reading"], "stuck": None, "bypass": {"on": False, "next": False},
                  "can_bypass": True, "outing": True, "tag_off": False}
    done = rb.status_block(rig.hass, rig.vs)
    assert done["reading"] is None and done["outing"]["pauses"] == 1


async def test_the_30_percent_is_never_passed(monkeypatch, tmp_path):
    """A property: random cleans, slow settles and resumes (each shown within its 15 s), Skips and early ends."""
    rnd = random.Random(20261127)
    for case in range(12):
        rig = Rig(monkeypatch, tmp_path / str(case))
        rig.robot.pause_delay = rnd.choice([0.0, 2.0, 9.0, 14.0])
        rig.robot.resume_delay = rnd.choice([0.0, 5.0, 13.0])
        rig.eng.start()
        rig.mark(how="full", preset=None)
        rig.begin()
        for _ in range(rnd.randint(30, 400)):
            made = len(rig.sent("pause"))
            await rig.tick()
            if rig.eng.r is not None and rnd.random() < 0.3:
                rig.at(rnd.uniform(1, 80), lambda: rb.async_act(rig.hass, rig.vs, "beacon_skip"))
            await rig.drain()
            rig.robot.pause_delay = rnd.choice([0.0, 2.0, 9.0, 14.0])
            if len(rig.sent("pause")) > made and rnd.random() < 0.4:
                break                                                  # the clean ends right after a reading
        out = await _home(rig)
        assert out["pauses_s"] <= 0.30 * out["cleaning_s"] + 1e-6, (case, out["pauses_s"], out["cleaning_s"])
        assert out["pct"] <= 30.0


async def test_a_slow_settle_at_the_budgets_edge_shortens_the_listen_never_the_budget(rig):
    rig.robot.pause_delay, rig.robot.resume_delay = 6.0, 14.0
    await _reading(rig)
    (rec,) = await rig.records("pause")
    ro = rec["robot"]
    cs0 = rig.eng.o["cleaning_s"]
    assert 350 <= cs0 < 365                                            # the first pause came at the budget's edge
    assert ro["resume_sent"] - ro["sent"] <= 0.30 * cs0 - rb.RESUME_ALLOW_S + 1.01
    assert rb.PAUSE_S - 7 <= ro["resume_sent"] - ro["settled"] < rb.PAUSE_S
    out = await _home(rig)
    assert out["pauses_s"] <= 0.30 * out["cleaning_s"]


async def test_the_budget_waits_and_is_counted_once(rig):
    await _clean(rig, 30)                                              # 300 s of cleaning: under the 350 s
    assert _pauses(rig) == 0 and rig.counted.count("robot_dwell:skip_budget") == 1
    await rig.until_reading()
    await rig.drain()
    assert rig.counted.count("robot_dwell:skip_budget") == 1
    o = rig.eng.o
    assert o["cleaning_s"] >= 350 and o["track"]


# ── the gates ───────────────────────────────────────────────────────────────

async def test_no_pause_without_the_addon_and_nothing_recorded(rig):
    rig.licensed = False
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o is None and await rig.records() == []


async def test_a_driver_that_cannot_pause_and_resume_makes_no_pause_but_records(rig):
    rig.robot.can = False
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o["quiet"] == "no_pause_resume" and len(rig.eng.o["track"]) > 30
    assert rb.status_block(rig.hass, rig.vs)["why"] == "no_pause_resume"
    out = await _home(rig)
    assert out["quiet"] == "no_pause_resume" and out["track"]


async def test_a_clean_started_outside_padspan_makes_no_pause_unless_allowed(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path / "a")
    await _clean(rig, 80, mark=False)
    assert _pauses(rig) == 0 and rig.eng.o["by"] == "outside" and rig.eng.o["quiet"] == "outside"
    assert rig.counted.count("robot_dwell:skip_outside") == 1 and len(rig.eng.o["track"]) > 30
    out = await _home(rig)
    assert out["by"] == "outside" and out["how"] is None and "robot_dwell:outing_outside" in rig.counted
    # A clean the robot's own schedule started is outside, whatever PadSpan sent.
    rig = Rig(monkeypatch, tmp_path / "b")
    rig.robot.scheduled = True
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o["by"] == "outside"
    # With the owner's "also pause cleans started outside PadSpan", it pauses.
    rig = Rig(monkeypatch, tmp_path / "c", beacon={"on": True, "outside": True})
    await _reading(rig, mark=False)
    assert _pauses(rig) == 1 and "robot_dwell:skip_outside" not in rig.counted


@pytest.mark.parametrize("mode", ["mop", "both", None])
async def test_a_mop_job_or_an_unknown_mode_never_pauses(rig, mode):
    rig.robot.mode = mode
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o["quiet"] == "mop" and rig.counted.count("robot_dwell:skip_mop") == 1


async def test_mop_pauses_only_when_the_store_says_so(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, beacon={"on": True, "mop": True})
    rig.robot.mode = "both"
    await _reading(rig)
    assert _pauses(rig) == 1


async def test_low_battery_waits_and_is_counted_once(rig):
    rig.robot.battery = 39
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.counted.count("robot_dwell:skip_battery") == 1 and rig.eng.o["track"]
    rig.robot.battery = 40
    await rig.until_reading()
    await rig.drain()
    assert _pauses(rig) == 1


async def test_not_moving_or_near_the_dock_is_not_cleaning(rig):
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(80):
        await rig.tick(move=False)                                     # cleaning, the robot standing
    await rig.drain()
    assert _pauses(rig) == 0
    assert rig.eng._cleaning_now({"status": "cleaning", "kind": "clean"}, (0.5, 5.5), rig.lk) is False   # 0.6 m of the dock


async def test_a_moved_frame_stops_the_outing_and_grows_nothing(rig):
    rig.robot.map_bad = "map_changed"
    before = copy.deepcopy(rig.store.data["reached"])
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o["stopped"] == "frame" and rig.counted.count("robot_dwell:skip_frame") == 1
    out = await _home(rig)
    assert out["frame"] == "moved" and out["quiet"] == "frame"
    assert rig.store.data["reached"] == before and not (rig.store.data.get("survey") or {}).get("main")


async def test_a_kept_rooms_link_whose_map_moved_stops_the_outing_with_frame(rig, monkeypatch):
    """contracts §21.12 hook 8: RL's whole-frame check runs after the driver's own (map_changed says nothing here)."""
    asked: list = []

    async def moved(hass, lk, vmap=None):
        asked.append(bool(lk.get("kept_rooms")))
        return "map_changed" if lk.get("kept_rooms") else None
    monkeypatch.setattr(rb.vr, "frame_moved", moved)
    rig.lk["kept_rooms"] = True
    await _clean(rig, 80)
    assert asked and all(asked)
    assert _pauses(rig) == 0 and rig.eng.o["stopped"] == "frame" and rig.counted.count("robot_dwell:skip_frame") == 1
    out = await _home(rig)
    assert out["frame"] == "moved" and out["quiet"] == "frame"


async def test_a_stale_pose_waits(rig):
    """Gate 12 alone: every other gate passes, but the last new sample is more than 10 s old."""
    rig.robot.battery = 39                                             # hold the first pause while the clean runs
    await _clean(rig, 60)
    rig.robot.battery = 80
    job = rig.robot.job(False)
    spot = {"x": rig.robot.x, "y": rig.robot.y, "a": 90.0}
    rig.eng._pose["fresh_t"] = rig.t - 11
    await rig.eng._decide(rig.t, job, rig.lk, spot)
    assert rig.eng.r is None and _pauses(rig) == 0
    rig.eng._pose["fresh_t"] = rig.t - 9
    await rig.eng._decide(rig.t, job, rig.lk, spot)
    assert rig.eng.r is not None
    await rig.drain()
    assert _pauses(rig) == 1


async def test_unknown_job_numbers_make_no_pause(rig):
    rig.robot.stats = False
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o["quiet"] == "no_pause_resume"


async def test_a_tag_not_heard_stops_the_outing_and_is_counted_once(rig):
    rig.heard_age = 200.0
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o["stopped"] == "not_heard"
    assert rig.counted.count("robot_dwell:skip_not_heard") == 1
    rig.heard_age = 1.0
    for _ in range(40):
        await rig.tick()
    assert _pauses(rig) == 0                                           # stopped for this outing


async def test_an_error_stops_the_readings_only_while_it_lasts(rig):
    """2026-12-15: the owner's clean had no more readings after its brush caught, however it went on."""
    await _clean(rig, 10)
    rig.robot.status, rig.robot.error = "error", "Wheel stuck"
    for _ in range(40):
        await rig.tick(move=False)
    await rig.drain()
    assert _pauses(rig) == 0 and rig.eng.o["stopped"] == "error" and rig.counted.count("robot_dwell:skip_error") == 1
    oid = rig.eng.o["id"]
    assert await rig.records("outing") == []                                  # its record is written once, at its end
    rig.robot.status, rig.robot.error = "cleaning", None
    for _ in range(80):
        await rig.tick()
    await rig.drain()
    assert _pauses(rig) > 0 and rig.eng.o["id"] == oid and rig.counted.count("robot_dwell:error_went_on") == 1
    out = await _home(rig)
    assert out["id"] == oid and out["ended_by"] == "docked" and out["quiet"] != "error"


async def test_an_error_gone_by_itself_saves_nothing_early(rig):
    await _clean(rig, 10)
    rig.robot.status, rig.robot.error = "error", "Drop"
    await rig.tick(move=False)
    rig.robot.status, rig.robot.error = "cleaning", None
    for _ in range(5):
        await rig.tick()
        await rig.drain()
    assert await rig.records("outing") == [] and rig.eng.o["stopped"] is None


async def test_a_mapping_run_is_never_an_outing(rig):
    rig.robot.task = "fast_mapping"
    await _clean(rig, 80)
    assert rig.eng.o is None and _pauses(rig) == 0


# ── PadSpan's own mapping run (Map this floor; the owner, 2026-11-30: "The map house should by default have the 90
# pauses for beacon data") ──

async def _mapping(rig: Rig, *, start: bool = True) -> None:
    """Map this floor pressed (ws_robot_setup marks it first), the robot fast mapping from its dock."""
    rig.robot.task = "fast_mapping"
    if start:
        rig.eng.start()
    rb.note_mapping(rig.hass, rig.vs)
    rig.begin()


async def test_padspans_mapping_run_is_an_outing_with_its_90_s_readings(rig):
    f1 = rig.cfg.get("f1")
    await _mapping(rig)
    await rig.until_reading()
    await rig.drain()
    o = rig.eng.o
    assert (o["by"], o["how"], o["scope"]) == ("padspan", "mapping", "house")
    (rec,) = await rig.records("pause")
    assert rec["robot"]["how"] == "mapping" and rec["robot"]["continued"] is True and rec["robot"]["task0"] == "fast_mapping"
    # Its own Pause and Start, nothing else (Start resumes a paused fast mapping: Tasshack's device.start).
    assert [c[0] for c in rig.commands()] == ["pause", "resume"]
    assert rig.counted.count("robot_dwell:mapping_outing") == 1 and "robot_dwell:pause_resumed" in rig.counted
    # F1 is about cleans: a mapping run's resume never settles it.
    assert rig.cfg.get("f1") == f1
    out = await _home(rig)
    assert out["how"] == "mapping" and out["by"] == "padspan" and len(out["pauses"]) == 1


async def test_the_mapping_mark_is_its_runs_and_never_touches_a_clean_going(rig):
    await _mapping(rig)
    await rig.tick()
    assert rig.eng.o["how"] == "mapping" and RM.mark(rig.vs)["how"] == "mapping" and RM.padspans(rig.vs)
    await _home(rig)
    assert RM.mark(rig.vs) is None                                      # docked, its job over: the mark with it
    # A clean going: Map this floor (refused for a busy robot anyway) marks nothing and stops nothing.
    rig.robot.task = "zone_cleaning"
    await _clean(rig, 3)
    o = rig.eng.o
    rb.note_mapping(rig.hass, rig.vs)
    assert RM.mark(rig.vs)["how"] == "zones" and rig.eng.o is o and not o["stopped"]


async def test_a_mapping_runs_resume_that_did_not_carry_on_ends_its_readings_only(rig):
    rig.robot.resume_effect = "new_job"
    f1, on, failed = rig.cfg.get("f1"), rig.cfg["on"], int(rig.cfg.get("resume_failed") or 0)
    await _mapping(rig)
    await rig.until_reading()
    await rig.drain()
    (rec,) = await rig.records("pause")
    assert rec["robot"]["continued"] is False and rig.eng.o["stopped"] == "resume_failed"
    # Never F1, never the program's auto-off: those are about cleans.
    assert rig.cfg.get("f1") == f1 and rig.cfg["on"] is on and int(rig.cfg.get("resume_failed") or 0) == failed
    assert rig.counted.count("robot_dwell:mapping_resume_failed") == 1 and "robot_dwell:resume_failed" not in rig.counted
    assert "robot_dwell:auto_off" not in rig.counted


async def test_a_mapping_runs_frame_is_checked_again_while_its_map_grows(rig):
    rig.robot.map_bad = "map_not_ready"
    await _mapping(rig)
    for _ in range(14):
        await rig.tick()
        await rig.drain()
    o = rig.eng.o
    assert o["stopped"] is None and int(o.get("frame_tries") or 0) >= 1 and _pauses(rig) == 0
    rig.robot.map_bad = None
    await rig.until_reading()
    await rig.drain()
    assert _pauses(rig) == 1 and rig.eng.o["frame"] == "ok"


async def test_a_mapping_runs_frame_never_ok_ends_its_readings_after_five_tries(rig):
    rig.robot.map_bad = "map_changed"
    await _mapping(rig)
    for _ in range(60):
        await rig.tick()
        await rig.drain()
    o = rig.eng.o
    assert o["stopped"] == "frame" and o["frame_tries"] == rb.FRAME_TRIES and _pauses(rig) == 0
    assert rig.counted.count("robot_dwell:skip_frame") == 1


async def test_a_mapping_mark_never_binds_to_a_clean(rig):
    # Map this floor pressed, the robot did not map, and someone starts a clean in the maker's app (review 2026-11-30).
    rig.eng.start()
    rb.note_mapping(rig.hass, rig.vs)
    rig.robot.task = "zone_cleaning"
    rig.begin()
    await rig.tick()
    assert rig.eng.o["by"] == "outside" and rig.eng.o["how"] is None and RM.mark(rig.vs) is None


async def test_after_a_mapping_resume_that_failed_no_mapping_run_reads_until_the_program_is_on_again(rig):
    rig.robot.resume_effect = "new_job"
    await _mapping(rig)
    await rig.until_reading()
    await rig.drain()
    assert rig.cfg["mapping_failed"] is True
    await _home(rig)
    rig.robot.resume_effect = "resume"
    await _mapping(rig, start=False)
    for _ in range(80):
        await rig.tick()
        await rig.drain()
    assert _pauses(rig) == 1 and rig.eng.o["how"] == "mapping" and rig.eng.o["quiet"] == "resume_failed"
    await _home(rig)
    # A clean still reads as ever.
    rig.robot.task = "zone_cleaning"
    await _reading(rig, start=False)
    assert _pauses(rig) == 2
    await _home(rig)
    await rig.eng.async_set({"on": False})
    await rig.eng.async_set({"on": True})
    assert "mapping_failed" not in rig.cfg


async def test_a_mapping_runs_track_check_runs_again_after_every_retry(rig, monkeypatch):
    # A retry once forgot a failed track check (review 2026-11-30): it now runs again each time.
    monkeypatch.setattr(rb.BeaconEngine, "_frame_track_ok", lambda self, o, lk: False)
    await _mapping(rig)
    for _ in range(120):
        await rig.tick()
        await rig.drain()
    o = rig.eng.o
    assert _pauses(rig) == 0 and o["stopped"] == "frame" and o["frame_tries"] == rb.FRAME_TRIES


async def test_a_mapping_run_lined_up_from_its_dock_has_its_frame_checked_again_with_its_tries_back(rig):
    """The owner, 2026-11-30: PadSpan's mapping run lined up from its dock (vacuum_import's tick sets the link's
    anchored): the frame is checked again from the start, its tries back and the track so far (the frame before)
    dropped, then its readings go on as any mapping run's."""
    rig.robot.map_bad = "map_changed"
    await _mapping(rig)
    for _ in range(14):
        await rig.tick()
        await rig.drain()
    o = rig.eng.o
    assert o["stopped"] is None and int(o.get("frame_tries") or 0) >= 1 and len(o["track"]) > 3
    rig.lk = {**rig.lk, "anchored": {"at": "2026-11-30T18:00:00+00:00", "turn_deg": 89.0, "from_robot_map_id": "10"}}
    rig.vs.data["link"] = rig.lk
    rig.robot.map_bad = None
    await rig.tick()
    await rig.drain()
    assert o["frame_anchor"] == "2026-11-30T18:00:00+00:00" and o["frame_tries"] == 0 and len(o["track"]) <= 1
    await rig.until_reading()
    await rig.drain()
    assert _pauses(rig) == 1 and rig.eng.o["frame"] == "ok"


async def test_a_mapping_runs_frame_tries_wait_for_its_dock_to_show(rig):
    """The camera may show no dock for the first seconds of a fast mapping run (its map is lined up from the dock
    once it does): a retry then is not one of its tries."""
    shown = {"pose": None}
    rig.drv.charger_pose = lambda: shown["pose"]
    rig.robot.map_bad = "map_changed"
    await _mapping(rig)
    for _ in range(60):
        await rig.tick()
        await rig.drain()
    o = rig.eng.o
    assert o["stopped"] is None and int(o.get("frame_tries") or 0) == 0 and _pauses(rig) == 0
    shown["pose"] = {"x": 0.0, "y": 0.0, "a": 0.0}
    for _ in range(60):
        await rig.tick()
        await rig.drain()
    assert o["stopped"] == "frame" and o["frame_tries"] == rb.FRAME_TRIES and _pauses(rig) == 0


async def test_a_room_location_run_opens_no_outing_and_ends_one(rig):
    rig.run._task = asyncio.get_running_loop().create_future()          # a run going
    await _clean(rig, 20)
    assert rig.eng.o is None
    rig.run._task.set_result(None)
    for _ in range(3):
        await rig.tick()
    assert rig.eng.o is not None
    rig.run._starting = True
    await rig.tick()
    await rig.drain()
    assert rig.eng.o is None and (await rig.records("outing"))[-1]["ended_by"] == "run"
    assert _pauses(rig) == 0


async def test_the_mark_binds_within_300_s_and_ends_with_its_clean(rig):
    """robot_mark.START_S, the one window home on an error has always had: a start not shown by then was not taken."""
    rig.eng.start()
    rig.mark(how="full", preset=None)
    rig.robot.status = "docked"
    for _ in range(28):                                                # 280 s at the dock, preparing
        await rig.tick(move=False)
    rig.begin()
    await rig.tick()
    assert rig.eng.o["by"] == "padspan" and rig.eng.o["how"] == "full" and rig.eng.o["scope"] == "house"
    await _home(rig)
    assert RM.mark(rig.vs) is None
    rig.begin()                                                        # the next clean: no new mark
    await rig.tick()
    assert rig.eng.o["by"] == "outside"


async def test_an_expired_mark_is_dropped(rig):
    rig.eng.start()
    rig.mark()
    for _ in range(31):
        await rig.tick(move=False)
    rig.begin()
    await rig.tick()
    assert rig.eng.o["by"] == "outside"


async def test_the_cards_start_marks_the_clean_and_a_start_during_one_is_someone_elses(rig):
    rig.eng.start()
    rb.note_sent(rig.hass, rig.vs, "start", how="card")
    rig.begin()
    await rig.tick()
    assert rig.eng.o["by"] == "padspan" and rig.eng.o["how"] == "card" and rig.eng.o["scope"] == "house"
    rb.note_sent(rig.hass, rig.vs, "start", how="card")
    assert rig.eng.o["stopped"] == "owner"


async def test_a_padspan_start_seen_before_its_note_is_still_padspans(rig):
    # Home Assistant's state listener can open the outing before the card's note_sent runs (seen on a real HA).
    rig.eng.start()
    rig.begin()
    await rig.tick()
    assert rig.eng.o["by"] == "outside"
    rb.note_sent(rig.hass, rig.vs, "preset", how="full")
    o = rig.eng.o
    assert o["by"] == "padspan" and o["how"] == "full" and o["scope"] == "house" and o["stopped"] is None
    assert RM.padspans(rig.vs)
    await rig.until_reading()
    await rig.drain()
    assert _pauses(rig) == 1


async def test_an_adopted_outing_takes_its_presets_rooms_and_keeps_them(rig):
    # A preset's start whose outing opened first as an outside one (ADOPT_S): its rooms, kept for a restart too.
    rig.vs.data["robot"]["presets"] = [{"id": "p_00000b", "name": "Kitchen", "rooms": ["Kitchen"]}]
    rig.eng.start()
    rig.begin()
    await rig.tick()
    assert rig.eng.o["by"] == "outside" and rig.eng.o["rooms"] == []
    rb.note_sent(rig.hass, rig.vs, "preset", how="zones", preset_id="p_00000b")
    assert rig.eng.o["by"] == "padspan" and rig.eng.o["rooms"] == ["Kitchen"] and rig.eng.o["scope"] == "rooms"
    assert rig.cfg["outing_open"]["rooms"] == ["Kitchen"] and rig.cfg["outing_open"]["preset"] == "p_00000b"


async def test_a_padspan_start_long_after_an_outside_clean_began_is_someone_elses(rig):
    rig.eng.start()
    rig.begin()
    for _ in range(5):                                                 # opened 40 s ago: past ADOPT_S
        await rig.tick()
    rb.note_sent(rig.hass, rig.vs, "start", how="card")
    assert rig.eng.o is None or rig.eng.o["stopped"] == "owner"


# ── Skip and Bypass ─────────────────────────────────────────────────────────

async def test_skip_resumes_at_once_with_the_pressers_context(rig):
    presser = SimpleNamespace(id="ctx_presser", user_id="someone")
    got = []

    async def press():
        got.append(await rb.async_act(rig.hass, rig.vs, "beacon_skip", context=presser))
    rig.robot.on_pause = lambda: rig.at(20, press)
    await _reading(rig)
    assert got == [{"done": "skipped"}]
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "skip" and rec["robot"]["resume_sent"] - rec["robot"]["settled"] < 25
    assert rig.sent("resume")[0][1] is presser and "robot_dwell:skip_pressed" in rig.counted
    assert rig.eng.o["stopped"] is None                                # Skip ends this reading only
    assert "ctx_presser" in rig.eng._own
    assert await rb.async_act(rig.hass, rig.vs, "beacon_skip") == {"done": "nothing"}


async def test_bypass_during_a_reading_resumes_and_holds_the_rest_of_that_clean_only(rig):
    got = []

    async def press():
        got.append(await rb.async_act(rig.hass, rig.vs, "beacon_bypass"))
    rig.robot.on_pause = lambda: rig.at(10, press)
    await _reading(rig)
    assert got == [{"done": "bypassed"}] and "robot_dwell:bypass_on" in rig.counted
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "bypass" and len(rig.sent("resume")) == 1
    assert rig.cfg["bypass"]["outing"] == rig.eng.o["id"]
    st = rb.status_block(rig.hass, rig.vs)
    assert st["bypass"] == {"on": True, "next": False}
    for _ in range(200):
        await rig.tick()
        await rig.drain()
    assert _pauses(rig) == 1
    out = await _home(rig)
    assert out["bypassed"] is True and "bypass" not in rig.cfg      # cleared with its outing


async def test_bypass_while_docked_is_the_next_clean_only(rig):
    rig.eng.start()
    assert await rb.async_act(rig.hass, rig.vs, "beacon_bypass") == {"done": "bypassed"}
    assert rig.cfg["bypass"]["outing"] is None
    assert rb.status_block(rig.hass, rig.vs)["bypass"] == {"on": True, "next": True}
    assert rb.atlas_block(rig.hass, rig.vs)["bypass"] == {"on": True, "next": True}
    rig.mark()
    rig.begin()
    for _ in range(120):
        await rig.tick()
        await rig.drain()
    assert _pauses(rig) == 0 and rig.eng.o["quiet"] == "bypassed"
    out = await _home(rig)
    assert out["bypassed"] is True and out["quiet"] == "bypassed" and "bypass" not in rig.cfg
    # The clean after it: the program is back by itself.
    await _reading(rig, start=False)
    assert _pauses(rig) == 1


async def test_turn_back_on_removes_the_bypass(rig):
    rig.eng.start()
    await rb.async_act(rig.hass, rig.vs, "beacon_bypass")
    assert await rb.async_act(rig.hass, rig.vs, "beacon_unbypass") == {"done": "unbypassed"}
    assert "bypass" not in rig.cfg
    assert await rb.async_act(rig.hass, rig.vs, "beacon_unbypass") == {"done": "unbypassed"}    # idempotent
    await _reading(rig, start=False)
    assert _pauses(rig) == 1


# ── a Pause that does not do what was asked ─────────────────────────────────

async def test_a_pause_that_lands_on_a_return_is_resumed_at_once(rig):
    rig.robot.pause_effect = "return"
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "landed_on_return" and rec["robot"]["settled"] is None
    assert len(rig.sent("resume")) == 1 and "robot_dwell:landed_on_return" in rig.counted
    assert rig.eng.o["stopped"] is None                                # the outing goes on
    assert not rec["gates"]["paused"]


async def test_a_late_pause_is_resumed_at_once(rig):
    rig.robot.pause_effect = "late"
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "late_pause" and len(rig.sent("resume")) == 1
    assert rec["robot"]["resume_sent"] - rec["robot"]["sent"] <= 22


async def test_a_pause_that_never_shows_sends_nothing_more(rig):
    rig.robot.pause_effect = "ignore"
    await _reading(rig)
    assert rig.sent("resume") == [] and rig.eng.o["stopped"] == "no_pause"
    assert "robot_dwell:pause_failed" in rig.counted and rig.cfg["open"] is None
    assert rig.cfg["outing_open"]["pauses"] == []                      # a restart holds nothing for it
    assert await rig.records("pause") == []


async def test_a_refused_pause_ends_that_cleans_readings(rig):
    rig.robot.pause_effect = "raise"
    await _reading(rig)
    assert rig.sent("resume") == [] and rig.eng.o["stopped"] == "no_pause" and rig.cfg["open"] is None
    for _ in range(100):
        await rig.tick()
    assert _pauses(rig) == 1


# ── a resume that does not show, F1, the two-failure off ────────────────────

async def test_a_resume_not_shown_is_retried_then_stuck_and_tap_resume_works(rig):
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    assert len(rig.sent("resume")) == 2                                # the resume and one retry
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "no_resume" and rec["robot"]["retried"] is True
    assert "robot_dwell:resume_failed" in rig.counted and rig.cfg["resume_failed"] == 1 and rig.cfg["on"] is True
    st = rb.status_block(rig.hass, rig.vs)
    assert st["stuck"]["why"] == "no_resume" and st["outing"]["quiet"] == "resume_failed"
    assert rig.cfg["open"] is not None                                 # kept until Cleaning is seen
    rig.robot.resume_effect = "resume"
    assert await rb.async_act(rig.hass, rig.vs, "beacon_skip") == {"done": "resumed"}
    await rig.drain()
    assert rig.eng.stuck is None and rig.cfg["open"] is None and rig.robot.status == "cleaning"


async def test_a_stuck_line_clears_once_cleaning_is_seen(rig):
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    rig.robot.status = "cleaning"                                      # someone pressed Start in the app
    await rig.tick()
    await rig.drain()
    assert rig.eng.stuck is None and rig.cfg["open"] is None


async def test_two_resume_failures_turn_the_program_off(rig):
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    assert rig.cfg["on"] is True and rig.cfg["resume_failed"] == 1
    rig.robot.resume_effect = "resume"
    rig.robot.status = "cleaning"                                      # resumed in the app: the stuck line goes
    await rig.tick()
    await _home(rig)
    rig.robot.resume_effect = "ignore"
    await _reading(rig, start=False)
    assert rig.cfg["on"] is False and rig.cfg["off_why"] == "resume_failed"
    assert rig.counted.count("robot_dwell:auto_off") == 1 and rig.tracked == []
    # The robot is still paused: the Atlas keeps the stuck words and Resume for anyone, the program off or not.
    ab = rb.atlas_block(rig.hass, rig.vs)
    assert ab["on"] is False and ab["stuck"]["why"] == "no_resume" and ab["reading"] is None
    # A tap brings it back: the count starts again.
    await rig.eng.async_set({"on": True})
    assert rig.cfg["on"] is True and rig.cfg["off_why"] is None and rig.cfg["resume_failed"] == 0


async def test_a_good_resume_between_two_failures_keeps_the_program_on(rig):
    """2026-12-14, the owner: Heavy "stays on unless changed by user": two failures in a row turn it off, not two ever."""
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    assert rig.cfg["resume_failed"] == 1
    rig.robot.resume_effect = "resume"
    rig.robot.status = "cleaning"
    await rig.tick()
    await _home(rig)
    await _reading(rig, start=False)                                   # this one carries on: the count starts again
    assert rig.cfg["resume_failed"] == 0
    await _home(rig)
    rig.robot.resume_effect = "ignore"
    await _reading(rig, start=False)
    assert rig.cfg["on"] is True and rig.cfg["resume_failed"] == 1


async def test_f1_failure_turns_the_program_off_and_leaves_the_robot_cleaning(rig):
    rig.robot.resume_effect = "new_job"
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["continued"] is False
    assert rig.cfg["f1"] == "failed" and rig.cfg["on"] is False and rig.cfg["off_why"] == "f1_failed"
    for w in ("f1_failed", "auto_off", "resume_failed"):
        assert rig.counted.count(f"robot_dwell:{w}") == 1, w
    assert "robot_dwell:pause_resumed" not in rig.counted
    assert rig.robot.status == "cleaning" and [c[0] for c in rig.commands()] == ["pause", "resume"]   # never home
    assert (await rig.records("outing"))[-1]["ended_by"] == "off"
    st = rb.status_block(rig.hass, rig.vs)
    assert st["on"] is False and st["off_why"] == "f1_failed" and st["f1"] == "failed"
    await rig.eng.async_set({"on": True})
    assert rig.cfg["f1"] is None and rig.cfg["off_why"] is None and rig.cfg["resume_failed"] == 0


async def test_f1_runs_once_per_install(rig):
    await _reading(rig)
    await _home(rig)
    rig.robot.resume_effect = "new_job"
    await _reading(rig, start=False)
    assert rig.cfg["f1"] == "passed" and rig.counted.count("robot_dwell:f1_passed") == 1
    assert rig.cfg["on"] is True and rig.cfg["resume_failed"] == 1    # a resume failure, not F1's


# ── someone else's command ──────────────────────────────────────────────────

async def _let_go(rig: Rig, act, after: float = 30) -> dict:
    rig.robot.on_pause = lambda: rig.at(after, act)
    await _reading(rig)
    for _ in range(200):
        await rig.tick()
        await rig.drain()
    (rec,) = await rig.records("pause")
    return rec


async def _first_reading(rig: Rig, act, after: float = 30) -> dict:
    """As _let_go, for a reading the program resumes and carries on after: the first pause's record."""
    rig.robot.on_pause = lambda: rig.at(after, act)
    await _reading(rig)
    for _ in range(200):
        await rig.tick()
        await rig.drain()
    return min(await rig.records("pause"), key=lambda r: float(r.get("ts") or 0))


async def test_padspans_own_pause_button_lets_go_and_sends_nothing(rig):
    rec = await _let_go(rig, lambda: rb.note_sent(rig.hass, rig.vs, "pause"))
    assert rec["robot"]["cut"] == "owner" and rig.sent("resume") == [] and _pauses(rig) == 1
    assert rig.eng.o["stopped"] == "owner" and "robot_dwell:cut_by_owner" in rig.counted and rig.cfg["open"] is None


async def test_a_foreign_service_call_lets_go_and_the_programs_own_never_does(rig):
    async def call():
        own = rig.sent("pause")[0][1]
        data = {"domain": "vacuum", "service": "pause", "service_data": {"entity_id": ENTITY}}
        await rig.hass.bus.fire(rb.EVENT_CALL_SERVICE, data, own)                       # the program's own: ignored
        await rig.hass.bus.fire(rb.EVENT_CALL_SERVICE, {**data, "service_data": {"entity_id": "vacuum.other"}},
                                SimpleNamespace(id="x"))                                 # another robot: ignored
        assert rig.eng.r["end"] is None
        await rig.hass.bus.fire(rb.EVENT_CALL_SERVICE, {**data, "service_data": {"entity_id": [ENTITY]}},
                                SimpleNamespace(id="ctx_the_ha_ui"))
    rec = await _let_go(rig, call)
    assert rec["robot"]["cut"] == "owner" and rig.sent("resume") == [] and _pauses(rig) == 1


async def test_the_position_catching_up_just_after_the_pause_is_no_move(monkeypatch, tmp_path):
    """2026-12-08, the owner's P10 in the Bedroom Bath: the position reported before the Pause showed was seconds old
    (Home Assistant's Dreame integration reports one every ~3 s); the first one after it, 0.41 m on, read as moved two
    seconds in, nothing was sent and the clean stood paused for 40 minutes. The first position reported within
    POSE_CATCHUP_S of the Pause showing is where it stopped: the reading goes on and the robot is resumed. A move from
    there still cuts the reading, and a first position reported later than that is measured from before; the robot,
    still in PadSpan's pause, is resumed either way (2026-12-14: never left standing paused)."""
    async def report(rig, dx):
        r = rig.robot
        r.x += dx
        rig.vs.live = {"x_m": r.x, "y_m": r.y, "floor_id": "main", "map_id": "m1", "angle": r.a, "ts": rig.t}
        await rig.eng.async_after_tick((r.x, r.y), rig.lk, {"x": r.x, "y": r.y, "a": r.a}, {"map": 1})

    rig = Rig(monkeypatch, tmp_path / "a")
    rig.robot.on_pause = lambda: rig.at(3, lambda: report(rig, 0.41))        # every reading's Pause catches up so
    await _reading(rig)
    for _ in range(200):
        await rig.tick()
        await rig.drain()
    recs = await rig.records("pause")
    assert recs and all(x["robot"]["cut"] is None for x in recs), [x["robot"]["cut"] for x in recs]
    assert len(rig.sent("resume")) == _pauses(rig) == len(recs) and rig.eng.stuck is None

    # Caught up, then moved 0.4 m more: the reading is cut, and the robot resumed.
    rig = Rig(monkeypatch, tmp_path / "b")

    async def both():
        await report(rig, 0.41)
        rig.at(20, lambda: report(rig, 0.4))
    rec = await _first_reading(rig, both, after=3)
    assert rec["robot"]["cut"] == "moved" and rig.sent("resume") and rig.eng.stuck is None, rec["robot"]

    # The first position after the Pause comes late (past POSE_CATCHUP_S): a jump then is still a move.
    rig = Rig(monkeypatch, tmp_path / "c")
    rec = await _first_reading(rig, lambda: report(rig, 0.41), after=rb.POSE_CATCHUP_S + 10)
    assert rec["robot"]["cut"] == "moved" and rig.sent("resume") and rig.eng.stuck is None, rec["robot"]


async def test_an_unasked_move_or_status_change_lets_go(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path / "a")

    async def moved():
        rig.robot.x += 1.0
        await rig.tick(move=False)
    # Its position moved while its status still says paused: the reading is cut (no point from it) and the robot, still
    # in PadSpan's pause, is resumed (2026-12-14: the owner's P10 left standing paused by its own map's wobble).
    rec = await _first_reading(rig, moved)
    assert rec["robot"]["cut"] == "moved" and rig.sent("resume") and rig.eng.stuck is None and rig.cfg["open"] is None
    assert not S.scorable(rec, {}, {})
    rig = Rig(monkeypatch, tmp_path / "b")

    def started():
        rig.robot.status = "cleaning"
    rec = await _let_go(rig, started)
    assert rec["robot"]["cut"] == "not_paused" and rig.sent("resume") == []


async def test_an_error_while_paused_sends_nothing(rig):
    def err():
        rig.robot.status, rig.robot.error = "error", "Wheel stuck"
    rig.robot.on_pause = lambda: rig.at(30, err)
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "error" and rig.sent("resume") == []
    await rig.tick(move=False)
    assert rig.eng.o["stopped"] == "error"                                    # no other reading while the error lasts
    assert "robot_dwell:skip_error" in rig.counted and rig.cfg["open"] is None


# ── the safe direction: each resumes at once ────────────────────────────────

@pytest.mark.parametrize("what, cut", [("battery", "battery"), ("addon", "addon"), ("link", "link_off"),
                                       ("off", "off")])
async def test_each_of_these_resumes_at_once(rig, what, cut):
    def act():
        if what == "battery":
            rig.robot.battery = 35
        elif what == "addon":
            rig.licensed = False
        elif what == "link":
            rig.lk["enabled"] = False
        else:
            return rig.eng.async_set({"on": False})
    rig.robot.on_pause = lambda: rig.at(30, act)
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == cut and len(rig.sent("resume")) == 1
    assert rec["robot"]["resume_sent"] - rec["robot"]["sent"] < 40 and rig.cfg["open"] is None
    if what == "off":
        assert (await rig.records("outing"))[-1]["ended_by"] == "off" and rig.eng.o is None


async def test_unload_resumes_clears_the_open_pause_and_writes_the_outing(rig):
    done = []

    async def unload():
        await rb.async_shutdown(rig.hass)
        done.append(copy.deepcopy(rig.cfg))
    rig.robot.on_pause = lambda: rig.at(30, unload)
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()
    assert len(rig.sent("resume")) == 1 and done and done[0]["open"] is None
    outs = await rig.records("outing")
    assert outs[-1]["ended_by"] == "unload"


async def test_home_assistant_stopping_resumes_a_reading(rig):
    rig.robot.on_pause = lambda: rig.at(30, lambda: rig.hass.bus.fire(rb.EVENT_HOMEASSISTANT_STOP))
    await _reading(rig)
    assert len(rig.sent("resume")) == 1 and rig.cfg["open"] is None


async def test_the_store_stopping_resumes_a_reading(rig):
    rig.robot.on_pause = lambda: rig.at(30, rig.vs.stop)
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "unload" and len(rig.sent("resume")) == 1


# ── restart recovery ────────────────────────────────────────────────────────

def _open(sent: float) -> dict:
    return {"rec": "bp_0a0b0c0d", "outing": "bo_0a0b0c0d", "sent": sent, "until": sent + 105.0, "x_m": 2.25,
            "y_m": 1.25, "floor_id": "main", "room": "Kitchen",
            "job": {"status": "cleaning", "task": "zone_cleaning", "area": 7.0, "time": 400.0, "mode": "vacuum"},
            "asked": False}


def _restarted(monkeypatch, tmp_path, *, sent: float, on: bool = True, outing: bool = True) -> Rig:
    b = {"on": on, "f1": "passed", "open": _open(sent)}
    if outing:
        b["outing_open"] = {"id": "bo_0a0b0c0d", "started": "2026-11-30T00:00:00+00:00", "by": "padspan",
                            "how": "zones", "preset": "p_0d1e2f", "pauses": ["bp_11111111", "bp_0a0b0c0d"],
                            "pauses_s": 95.0, "cleaning_s": 900.0, "floor_id": "main", "frame": "ok"}
    rig = Rig(monkeypatch, tmp_path, beacon=b)
    if outing:
        # Its mark, saved with the store (robot_mark): out on its clean since the start, 20 min before the restart.
        rig.vs.data["robot"][RM.MARK] = {"at": T0 - 1200, "how": "zones", "preset": "p_0d1e2f", "seen": True,
                                         "shown": True, "job": None}
    rig.robot.status, rig.robot.x, rig.robot.y = "paused", 2.25, 1.25
    rig.robot.active, rig.robot.on_power = True, False                 # paused out on its clean, off its dock
    return rig


async def test_a_restart_within_3_minutes_resumes_the_robot_once(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 200)              # 95 s past its planned end
    rig.eng.start()
    await rig.drain()
    assert [c[0] for c in rig.commands()] == ["resume"] and rig.robot.status == "cleaning"
    assert "robot_dwell:resume_after_restart" in rig.counted and rig.cfg["open"] is None
    (p,) = await rig.records("pause")
    assert p["id"] == "bp_0a0b0c0d" and p["robot"]["cut"] == "restart" and not all(p["gates"].values())
    # The outing open at the restart: written with its map check, its readings counting, nobody asked anything.
    (o,) = await rig.records("outing")
    assert o["ended_by"] == "restart" and o["frame"] == "ok" and o["came_off"] is False and "held" not in rig.store.data
    assert S.tag_ok({"kind": "pause", "id": "bp_11111111", "outing": o["id"]}, {o["id"]: o}, {}) is True
    assert rig.cfg["outing_open"] is None
    # The rest of that clean is still PadSpan's, never an outside one.
    await rig.tick()
    await rig.drain()
    assert rig.eng.o["by"] == "padspan" and rig.eng.o["how"] == "zones" and rig.eng.o["preset"] == "p_0d1e2f"


async def test_a_room_buttons_clean_resumed_after_a_restart_keeps_its_rooms(monkeypatch, tmp_path):
    # An Atlas room button's clean (its id names no saved preset; the room started is kept in memory only): its rooms
    # are kept with the open outing, so after a restart its resumed clean plans on that room, never the whole floor.
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 200)
    rid = "room:s::3:Kitchen:Kitchen"
    rig.cfg["outing_open"].update(how="rooms", preset=rid, rooms=["Kitchen"])
    rig.vs.data["robot"][RM.MARK].update(how="rooms", preset=rid, rooms=["Kitchen"])
    assert getattr(rig.vs, "_room_started", None) is None
    rig.eng.start()
    await rig.drain()
    await rig.tick()
    await rig.drain()
    assert rig.eng.o["by"] == "padspan" and rig.eng.o["preset"] == rid
    assert rig.eng.o["rooms"] == ["Kitchen"] and rig.eng.o["scope"] == "rooms"
    # ...and kept again with the outing that opened now, for a second restart.
    assert rig.cfg["outing_open"]["rooms"] == ["Kitchen"]


_KEPT = {"area": 5.0, "time": 300.0, "task": "zone_cleaning"}


@pytest.mark.parametrize("kept, area, by", [(None, 7.0, "outside"), ({**_KEPT, "at": T0 - 60}, 7.0, "padspan"),
                                            ({**_KEPT, "at": T0 - 60}, 0.0, "outside"), ({**_KEPT, "at": T0 - 600}, 7.0, "outside"),
                                            (_KEPT, 7.0, "outside")],
                         ids=["no-count", "its-count-kept", "its-count-started-again", "a-clean-begun-while-away",
                              "kept-with-no-time-read"])
async def test_after_a_restart_the_rest_is_padspans_for_the_program_only_where_the_same_job_is_shown(monkeypatch, tmp_path,
                                                                                                    kept, area, by):
    """The owner, 2026-12-28, "Only when sure", and calibration points never added against his choice: after a restart
    with no pause open, the rest of PadSpan's clean is PadSpan's outing only where what the robovac reports shows the
    same job carried on (or a pause PadSpan left open was resumed: the tests above): its count not started again, and
    its own time (400 s) longer than the time since PadSpan read the count kept. A clean begun while Home Assistant was
    away (the kept count read 600 s ago) has passed that count but not that time (review of 0.38.382, C-new-8); a count
    kept with no time it was read (0.38.383's) shows nothing. Someone else's for the program, as before. Home on an
    error keeps its mark either way: this robovac reports its job."""
    b = {"on": True, "f1": "passed", "outing_open": {
        "id": "bo_0a0b0c0d", "started": "2026-11-30T00:00:00+00:00", "by": "padspan", "how": "zones", "preset": "p_0d1e2f",
        "pauses": [], "pauses_s": 0.0, "cleaning_s": 900.0, "floor_id": "main", "frame": "ok"}}
    rig = Rig(monkeypatch, tmp_path, beacon=b)
    rig.vs.data["robot"][RM.MARK] = {"at": T0 - 1200, "how": "zones", "preset": "p_0d1e2f", "seen": True, "shown": True,
                                     "job": kept}
    rig.begin()
    rig.robot.area, rig.robot.time = area, 400.0 if area else 0.0
    rig.eng.start()
    await rig.drain()
    await rig.tick()
    await rig.drain()
    assert rig.eng.o["by"] == by and RM.padspans(rig.vs) and RM.padspans(rig.vs, sure=True) is (by == "padspan")


@pytest.mark.parametrize("kept", [None, {**_KEPT, "at": T0 - 60}], ids=["no-count", "its-count-kept"])
async def test_after_a_restart_a_first_cleaning_that_also_says_on_power_is_not_sure(monkeypatch, tmp_path, kept):
    """Review of 0.38.382's last fixes, N1: the restart is decided at a Cleaning off its dock, and until then the
    program's sure answer took the clean as PadSpan's, so a first Cleaning that also said on power opened PadSpan's
    outing. Not decided is not sure: someone else's outing, as before 0.38.382, whatever its count says later."""
    b = {"on": True, "f1": "passed"}
    rig = Rig(monkeypatch, tmp_path, beacon=b)
    rig.vs.data["robot"][RM.MARK] = {"at": T0 - 1200, "how": "zones", "preset": "p_0d1e2f", "seen": True, "shown": True,
                                     "job": kept}
    rig.begin()
    rig.robot.area, rig.robot.time, rig.robot.on_power = 7.0, 400.0, True
    rig.eng.start()
    await rig.drain()
    await rig.tick()
    await rig.drain()
    assert RM.mark(rig.vs)["restart"] == "check" and not RM.padspans(rig.vs, sure=True)
    assert rig.eng.o is not None and rig.eng.o["by"] == "outside"


@pytest.mark.parametrize("count, app, by", [(True, False, "padspan"), (False, False, "outside"), (True, True, "outside")],
                         ids=["its-count-goes-on", "no-count", "app-clean"])
async def test_the_rest_of_a_clean_after_a_long_stay_on_its_dock_is_whose_the_mark_says(rig, count, app, by):
    """A robovac that doesn't say whether its job goes on (active None): a stay on its dock longer than OUTING_END_S
    ends the outing. What goes on after it is PadSpan's only where robot_mark says so, as home on an error reads it:
    its clean's own count going on from where it was. With no count it is unknown, so someone else's; a clean begun
    from its app starts its count again (review of the week of 2026-12-22, 1.2: the program opened the rest of PadSpan's
    own clean as someone else's whatever it showed)."""
    r = rig.robot
    r.stats = count
    rig.eng.start()
    rig.mark()
    rig.begin()
    r.active = None
    for _ in range(6):
        await rig.tick()
        await rig.drain()
    assert rig.eng.o["by"] == "padspan"
    r.status, r.on_power, (r.x, r.y) = "docked", True, DOCK
    for _ in range(int(rb.OUTING_END_S / 10) + 3):
        await rig.tick(move=False)
        await rig.drain()
    assert rig.eng.o is None
    if app:
        r.area, r.time = 0.0, 0.0
    r.status, r.on_power, (r.x, r.y) = "cleaning", False, TRACK[0]
    await rig.tick()
    await rig.drain()
    assert rig.eng.o["by"] == by


async def test_recovery_runs_whatever_the_switch_and_the_addon_say(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100, on=False, outing=False)
    rig.licensed = False
    rig.eng.start()
    await rig.drain()
    assert [c[0] for c in rig.commands()] == ["resume"] and rig.cfg["open"] is None


async def test_recovery_waits_for_the_robot_to_be_readable(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100, outing=False)
    rig.robot.unready = True
    rig.at(65, lambda: setattr(rig.robot, "unready", False))
    rig.eng.start()
    await rig.drain()
    assert [c[0] for c in rig.commands()] == ["resume"]


async def test_a_restart_found_late_asks_and_sends_nothing(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 400, outing=False)    # 295 s past its planned end
    rig.eng.start()
    await rig.drain()
    assert rig.commands() == [] and rig.cfg["open"]["asked"] is True and "robot_dwell:restart_asked" in rig.counted
    st = rb.status_block(rig.hass, rig.vs)
    assert st["stuck"]["why"] == "restart" and st["stuck"]["room"] == "Kitchen"
    assert rb.atlas_block(rig.hass, rig.vs)["stuck"]["why"] == "restart"
    # Resume is Skip's button.
    assert await rb.async_act(rig.hass, rig.vs, "beacon_skip") == {"done": "resumed"}
    assert [c[0] for c in rig.commands()] == ["resume"] and rig.cfg["open"] is None and rig.eng.stuck is None
    (p,) = await rig.records("pause")
    assert p["robot"]["cut"] == "restart"


async def test_a_restart_away_from_the_spot_asks(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100, outing=False)
    rig.vs.live = {"x_m": 4.0, "y_m": 2.0, "ts": T0}
    rig.eng.start()
    await rig.drain()
    assert rig.commands() == [] and rig.eng.stuck["why"] == "restart"
    rig.robot.status = "cleaning"                                       # someone dealt with it
    await rig.tick()
    await rig.drain()
    assert rig.eng.stuck is None and rig.cfg["open"] is None


async def test_a_restart_with_the_robot_no_longer_paused_sends_nothing(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100, outing=False)
    rig.robot.status = "docked"
    rig.eng.start()
    await rig.drain()
    assert rig.commands() == [] and rig.cfg["open"] is None and rig.eng.stuck is None
    (p,) = await rig.records("pause")
    assert p["robot"]["cut"] == "restart"


# ── natural stills, the walker, TagWatch ────────────────────────────────────

async def test_a_natural_still_is_recorded_and_never_a_pending_point(rig):
    rig.vs.data["walker"]["enabled"] = True
    pending = copy.deepcopy(rig.vs.data["pending"])
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(3):
        await rig.tick()
    for _ in range(3):
        await rig.tick(move=False)                                     # still for 20 s
    await rig.tick()
    await rig.drain()
    (s,) = await rig.records("still")
    assert s["kind"] == "still" and s["still_s"] >= rb.NATURAL_STILL_S and s["readings"]["sampler"] == "buffer"
    assert all(len(v) == 1 for v in s["readings"]["rx"].values()) and s["outing"] == rig.eng.o["id"]
    assert rig.eng.o["stills"] == [s["id"]] and "robot_dwell:natural_still" in rig.counted
    assert rig.vs.data["pending"] == pending and _pauses(rig) == 0


async def test_the_first_clean_on_a_floor_says_it_learns_where_the_robot_cleans(monkeypatch, tmp_path):
    """No reached floor yet (the owner's P10, 2026-11-29: a Kitchen sweep with no pause and no word why): no pause, and
    the clean says it is learning; with the floor reached before, it pauses as ever."""
    rig = Rig(monkeypatch, tmp_path / "first", seed_reached=False)
    await _clean(rig, 40)
    assert _pauses(rig) == 0 and rig.eng.o["quiet"] == "learning" and rig.eng.status_block()["outing"]["quiet"] == "learning"
    seeded = Rig(monkeypatch, tmp_path / "seeded")
    await _reading(seeded)
    assert _pauses(seeded) == 1 and seeded.eng.o["quiet"] is None


async def test_a_natural_still_keeps_what_its_stop_sampler_heard(rig, monkeypatch):
    """The sample buffer holds next to nothing for a tag that repeats one packet (the owner's P10 tag, 2026-11-29:
    three stills, no receiver in any): a still polls the stop sampler a reading uses at every fresh position, and
    every sampler it starts is stopped."""
    made = []

    class PollSampler:
        def __init__(self, hass, tag, timed=False):
            self.samples, self.mode, self.stopped = {}, "buffer", False
            made.append(self)

        def start(self):
            self.mode = "poll"

        def poll(self):
            x, y = rig.tag_xy()
            for src in RX:
                if src not in rig.silent:
                    self.samples.setdefault(src, []).append(rssi_at(x, y, src))

        def stop(self):
            self.stopped = True
    monkeypatch.setattr(rb, "StopSampler", PollSampler)
    monkeypatch.setattr(vi, "tag_samples", lambda *a, **k: [])          # the buffer: nothing, as on the P10
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(3):
        await rig.tick()
    for _ in range(3):
        await rig.tick(move=False)
    await rig.tick()
    await rig.drain()
    (s,) = await rig.records("still")
    rx = s["readings"]["rx"]
    assert s["readings"]["sampler"] == "poll" and set(rx) == set(RX) and all(v[0][1] >= 3 for v in rx.values())
    # Its one bin counts, whatever sampler heard it (a still recorded "poll" or "every" was unscorable before).
    fp = rb.S.fingerprint(s)
    assert set(fp) == set(RX) and rb.S._rx_ok(s) == (sum(v[0][1] >= rb.S.RX_MIN_N for v in rx.values()) >= rb.S.RX_MIN)
    assert rb.S._rx_ok({**s, "readings": {**s["readings"], "rx": {k: [[0, 9, -70, -72, -68]] for k in RX}}})
    rig.eng.cancel()
    assert made and all(m.stopped for m in made if m is not (rig.eng._still or {}).get("sampler"))
    assert rig.eng._live is None                                       # the live fell-off check's sampler too
    assert rig.eng._still is None


async def test_a_program_pause_is_never_a_walker_point(rig, monkeypatch):
    rig.vs.data["walker"]["enabled"] = True
    walks = []

    async def walk():
        walks.append(await rig.vs.async_walk(rig.robot.x, rig.robot.y, rig.lk))
        walks.append(await rig.vs.async_walk(rig.robot.x, rig.robot.y, rig.lk))
    rig.robot.on_pause = lambda: rig.at(30, walk)
    await _reading(rig)
    assert walks == [None, None] and rig.vs.data["pending"] == []
    assert rig.eng.holding() is False


async def test_the_tag_come_off_stops_the_outing(rig):
    await _clean(rig, 5)
    o = rig.eng.o
    rig.eng._watch(o, ([], [], True))
    assert o["came_off"] is True and o["stopped"] == "tag_off" and rig.counted.count("robot_dwell:tag_off") == 1
    rig.eng._watch(o, ([], [], True))
    assert rig.counted.count("robot_dwell:tag_off") == 1


@pytest.mark.parametrize("came_off, said", [(False, ["proven"] * 3), (True, ["proven", "left_out", "left_out"])])
async def test_the_tag_counts_as_on_unless_it_was_shown_to_come_off(rig, came_off, said):
    """The owner, 2026-12-15: "Why do you keep thinking you dropped the beacon": a reading nothing confirms counts; only a
    clean whose tag did come off leaves some out, and then not those known to be from before."""
    await _clean(rig, 5)
    o = rig.eng.o
    o["pauses"], o["stills"], o["came_off"] = ["bp_1", "bp_2"], ["bs_3"], came_off
    o["known"] = ["bp_1"] if came_off else None                               # fixed when it was shown (_known)
    out = await _home(rig)
    assert [out["tag"][k] for k in ("bp_1", "bp_2", "bs_3")] == said and "held" not in rig.store.data


# ── the dock readings ───────────────────────────────────────────────────────

def _at_local(rig: Rig, hour: int, minute: int = 0) -> None:
    """The clock on to the next hour:minute in Home Assistant's own time zone."""
    want = datetime.fromtimestamp(rig.t, TZ).replace(hour=hour, minute=minute, second=0, microsecond=0)
    while want.timestamp() <= rig.t:
        want += timedelta(days=1)
    rig._advance(want.timestamp() - rig.t)


async def _nightly(rig: Rig) -> None:
    (cb,) = [c for k, _i, c in rig.tracked if k == "time"]
    cb(datetime.fromtimestamp(rig.t, TZ))
    await rig.drain()


async def test_the_nightly_dock_reading_at_3_after_30_minutes_on_power_once_a_night(rig):
    rig.eng.start()
    src = (CC / "robot_beacon.py").read_text(encoding="utf-8")
    assert "async_track_time_change(hass, cb, hour=DOCK_HOUR, minute=0, second=0)" in src and rb.DOCK_HOUR == 3
    _at_local(rig, 2, 0)
    for _ in range(4):                                                 # docked, read at 02:00 on (Valetudo: 300 s)
        await rig.tick(move=False)
    _at_local(rig, 2, 20)
    await rig.tick(move=False)
    _at_local(rig, 3, 0)
    await rig.tick(move=False)
    await _nightly(rig)
    (d,) = await rig.records("dock")
    assert d["when"] == "night" and d["outing"] is None and d["readings"]["rx"] and rig.robot.calls
    assert all(c[0] == "job" for c in rig.robot.calls)                 # never a command of any kind
    assert rig.cfg["last_dock"] == datetime.fromtimestamp(rig.t, TZ).date().isoformat()
    assert rig.counted == ["robot_dwell:dock_reading"]
    await _nightly(rig)
    assert len(await rig.records("dock")) == 1                         # once a night


async def test_no_nightly_reading_before_30_minutes_on_power(rig):
    rig.eng.start()
    _at_local(rig, 2, 45)
    await rig.tick(move=False)
    _at_local(rig, 3, 0)
    await rig.tick(move=False)
    await _nightly(rig)
    assert await rig.records("dock") == [] and rig.counted == []


async def test_no_nightly_reading_with_an_outing_open(rig):
    rig.eng.start()
    _at_local(rig, 2, 0)
    await rig.tick(move=False)
    _at_local(rig, 3, 0)
    rig.begin()
    await rig.tick()
    await _nightly(rig)
    assert await rig.records("dock") == []


async def test_after_a_clean_the_dock_listen_is_a_tag_watch_confirmer(rig):
    await _reading(rig)
    probes = []
    real = rig.eng.o["watch"].probe
    rig.eng.o["watch"].probe = lambda stop: probes.append(stop) or real(stop)
    out = await _home(rig)
    (d,) = await rig.records("dock")
    assert d["when"] == "after" and d["outing"] == out["id"] and out["docks"] == [d["id"]] and len(probes) == 1
    assert d["polls"] and d["truth"]["dock_m"] is not None
    assert [c[0] for c in rig.commands()] == ["pause", "resume"]


# ── PadSpan's answer, calibration, one path per job ─────────────────────────

def test_padspans_answer_is_read_from_the_coordinators_data_alone():
    pc = SimpleNamespace(data={"ble:" + TAG: {"x_m": 1.0, "y_m": 2.0, "floor_id": "main", "room": "Hall",
                                              "room_scores": {"Hall": 0.9}, "room_confidence": 0.9, "age_s": 2.0,
                                              "_source_rssi": {"a": -70.04}},
                               "other": {"address": "11:22", "x_m": 9.0}},
                         _confirmed_room={TAG: "Kitchen"}, _known_objs={TAG: {"room": "Kitchen"}})
    assert rb._estimate(pc, TAG) == {"x_m": 1.0, "y_m": 2.0, "floor_id": "main", "room": "Hall",
                                     "room_confidence": 0.9, "src": "knn", "age_s": 2.0, "smoothed": {"a": -70.0},
                                     "vote": "", "gated": False}
    # Beside it, for the stairs gate's test: the floor the room vote named this poll and whether the gate was in use
    # for the tag (the coordinator's vote_floor, by the object's key), kept in each poll's tenth and eleventh fields.
    pc.vote_floor = {"ble:" + TAG: ("upper", True)}
    e = rb._estimate(pc, TAG)
    assert (e["vote"], e["gated"]) == ("upper", True)
    r = {"settled": 100.0, "polls": [], "psm": []}
    rb.BeaconEngine._poll_into(r, e, 110.0)
    assert r["polls"][0][8:] == [None, "upper", 1] and r["polls"][0][3] == "main"
    del pc.vote_floor
    pc.data = {"x": {"address": TAG.lower(), "x_m": 3.0, "y_m": 4.0, "room": "Office"}}
    e = rb._estimate(pc, TAG)
    assert e["x_m"] == 3.0 and e["src"] == "spatial"
    assert rb._estimate(SimpleNamespace(data={}), TAG) is None
    # An iBeacon's answer: under ibeacon:<uuid>:<major>:<minor>:<address>, its address there that same name, the tag's
    # own only in all_addresses (the owner's P10 tag, 2026-11-29: no answer recorded at all).
    name = "ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:10001:12345:" + TAG
    pc.data = {name: {"key": name, "address": name, "all_addresses": [TAG.lower()], "x_m": 5.0, "y_m": 6.0, "room": "Kitchen"},
               "twin": {"address": "x", "all_addresses": ["AA:00:00:00:00:53"], "x_m": 0.0, "y_m": 0.0}}
    e = rb._estimate(pc, TAG)
    assert e is not None and (e["x_m"], e["room"]) == (5.0, "Kitchen")
    src = (CC / "robot_beacon.py").read_text(encoding="utf-8")
    for word in ("_confirmed_room", "_known_objs", "presence_coordinator."):
        assert word not in src, word


async def test_nothing_writes_calibration(rig):
    class Spy:
        def __getattr__(self, name):
            raise AssertionError(f"calibration touched: {name}")
    rig.hass.data[DOMAIN][DATA_CALIBRATION] = Spy()
    pending = copy.deepcopy(rig.vs.data["pending"])
    await _reading(rig)
    await _home(rig)
    assert rig.vs.data["pending"] == pending
    # Calibration only through the slider (the owner, 2026-12-11): vacuum_use's add and take-out, each from one
    # method of robot_beacon.py, and never calibration's own writers, the pending list or a take.
    for p in BEACON_FILES:
        src = p.read_text(encoding="utf-8")
        for word in ("async_add_point", "async_delete_points", "async_set_weights", "take_pending", '["pending"]',
                     'get("pending")'):
            assert word not in src, (p.name, word)
        # Each from one method: the method whose body holds the call, a function nested in it being part of it (the
        # take-back's backup callback, 2026-12-24); read from the code's tree, not from the nearest "async def" above.
        callers = _methods_calling(src)
        for callee, homes in (("vu.async_add_stop", {"_points_in"}), ("self._points_in", {"_add_points"}),
                              # Out again: by the owner's Undo, or what went in as a clean went and turned out not good
                              # (2026-12-15).
                              ("vu.async_take_out", {"_undo_points", "_take_back"})):
            assert callers.get(callee, set()) <= homes, (p.name, callee, callers.get(callee))
            assert p.name == "robot_beacon.py" or callee not in callers, (p.name, callee)


def _methods_calling(src: str) -> dict[str, set[str]]:
    """Each callee (as written, e.g. "vu.async_take_out") and the names of the outermost functions (a module's
    functions, a class's methods) whose bodies call it; "<module>" for a call outside any function."""
    import ast  # noqa: PLC0415
    out: dict[str, set[str]] = {}

    def visit(node, owner):
        for child in ast.iter_child_nodes(node):
            here = owner
            if owner is None and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                here = child.name
            if isinstance(child, ast.Call):
                out.setdefault(ast.unparse(child.func), set()).add(here or "<module>")
            visit(child, here)
    visit(ast.parse(src), None)
    return out


def test_one_path_per_job_every_command_through_the_driver():
    for p in BEACON_FILES:
        src = p.read_text(encoding="utf-8")
        for word in ("robot_call(", "services.async_call", "hass.states.async_set", ".goto(", ".control(",
                     "fetch_url_json"):
            assert word not in src, (p.name, word)
    src = (CC / "robot_beacon.py").read_text(encoding="utf-8")
    # charger_pose: whether its dock shows yet, read in-process (a mapping run's frame tries wait for it, 2026-11-30).
    assert set(re.findall(r"drv\.(\w+)\(", src)) <= {"pause_job", "resume_job", "beacon_job", "can_pause_resume",
                                                    "check_link", "plan_map", "map_changed", "ready", "charger_pose"}


async def test_every_hook_is_safe_and_quiet_with_no_store():
    h = SimpleNamespace(data={DOMAIN: {}})
    rb.note_sent(h, None, "start")
    assert await rb.async_act(h, None, "beacon_skip") == {"done": "nothing"}
    assert rb.status_block(h, None)["on"] is False and rb.atlas_block(h, None) is None
    await rb.async_shutdown(h)
    assert vi.DATA_VACUUM not in h.data[DOMAIN]


# ── the outing's end, its words and its counts ──────────────────────────────

async def test_a_refused_resume_is_tried_every_30_s_with_the_stuck_line_shown(rig):
    seen = []

    def refuse():
        rig.robot.resume_effect = "raise"
        rig.at(150, lambda: setattr(rig.robot, "resume_effect", "resume"))
        rig.at(110, lambda: seen.append(rb.status_block(rig.hass, rig.vs)["stuck"]))
    rig.robot.on_pause = refuse
    await _reading(rig)
    assert seen and seen[0]["why"] == "no_resume"
    assert len(rig.sent("resume")) == 3                                # refused, refused, then it took
    assert rig.eng.stuck is None and rig.robot.status == "cleaning" and not rig.cfg.get("resume_failed")


async def test_a_clean_ends_docked_with_its_counts_one_literal_each(rig):
    await _reading(rig)
    out = await _home(rig)
    assert out["ended_by"] == "docked" and out["quiet"] is None
    assert rig.counted.count("robot_dwell:outing_padspan") == 1
    assert sum(rig.counted.count(f"robot_dwell:pct_{b}") for b in ("0_9", "10_19", "20_30")) == 1
    assert sum(rig.counted.count(f"robot_dwell:secs_{b}") for b in ("0_119", "120_299", "300_plus")) == 1
    assert "robot_dwell:secs_0_119" in rig.counted                     # one 90 s reading
    assert rig.daily and set(rig.daily) == {"robot_dwell:on"}
    man = rig.store.data
    assert man["outings"][-1]["id"] == out["id"] and man["visits"] and man["survey"]["main"]
    assert man["rev"] >= 3


async def test_a_short_clean_says_so(rig):
    await _clean(rig, 20)
    out = await _home(rig)
    assert out["pauses"] == [] and out["quiet"] == "short" and out["cleaning_s"] < 350
    assert "robot_dwell:pct_0_9" in rig.counted and "robot_dwell:secs_0_119" in rig.counted


async def test_a_bypassed_clean_counts_no_share(rig):
    rig.eng.start()
    await rb.async_act(rig.hass, rig.vs, "beacon_bypass")
    await _clean(rig, 80)
    await _home(rig)
    assert not [w for w in rig.counted if w.startswith(("robot_dwell:pct_", "robot_dwell:secs_"))]


async def test_a_kind_with_no_active_flag_ends_after_600_s_docked(rig):
    await _clean(rig, 5)
    rig.robot.active = None
    rig.robot.status, rig.robot.on_power = "docked", True
    for _ in range(59):
        await rig.tick(move=False)
    assert rig.eng.o is not None
    await rig.tick(move=False)
    await rig.tick(move=False)
    await rig.drain()
    assert rig.eng.o is None and (await rig.records("outing"))[-1]["ended_by"] == "docked"


async def test_a_mid_clean_return_to_the_dock_keeps_the_outing(rig):
    await _clean(rig, 5)
    rig.robot.status, rig.robot.on_power = "docked", True               # emptying or washing; the job still active
    for _ in range(70):
        await rig.tick(move=False)
    assert rig.eng.o is not None


# ── final review: B2 in Home Assistant's real stop order, out-of-date lines, lost answers ──────────────────────────

async def test_home_assistant_stopping_in_its_real_order_resumes_a_reading(rig, monkeypatch):
    """Home Assistant runs its shutdown jobs, then cancels its background tasks (a reading is one), then fires
    homeassistant_stop (core.py async_stop): the shutdown job resumes the robot and the pause is in its outing."""
    jobs = []
    monkeypatch.setattr(rb, "_shutdown_job", lambda hass, cb: jobs.append(cb) or (lambda: None))

    async def stop():
        for cb in jobs:
            await cb()
        me = asyncio.current_task()
        for t in rig.tasks:
            if t is not me and not t.done():
                t.cancel()
        await rig.hass.bus.fire(rb.EVENT_HOMEASSISTANT_STOP)
    rig.robot.on_pause = lambda: rig.at(30, stop)
    await _reading(rig)
    assert rig.hass.bus.count(rb.EVENT_HOMEASSISTANT_STOP) == 0 and len(jobs) == 1     # the job, not the event
    assert len(rig.sent("resume")) == 1 and rig.robot.status == "cleaning" and rig.cfg["open"] is None
    (rec,) = await rig.records("pause")
    out = (await rig.records("outing"))[-1]
    assert rec["robot"]["cut"] == "unload" and out["ended_by"] == "unload" and out["pauses"] == [rec["id"]]


async def test_a_reading_cancelled_mid_listen_resumes_the_robot_and_keeps_open_for_the_restart(rig):
    rig.robot.on_pause = lambda: rig.at(30, lambda: rig.eng._task.cancel())
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()
    assert rig.eng._task.cancelled() and len(rig.sent("resume")) == 1 and rig.robot.status == "cleaning"
    assert rig.cfg["open"] is not None and rig.eng.r is None


async def test_the_stop_hook_goes_with_the_store(rig):
    rig.eng.start()
    rig.eng.start()
    assert rig.hass.bus.count(rb.EVENT_HOMEASSISTANT_STOP) == 1
    rig.eng.cancel()
    assert rig.hass.bus.count(rb.EVENT_HOMEASSISTANT_STOP) == 0


async def test_the_listeners_run_on_home_assistants_event_loop(rig):
    """An unmarked listener is run in a worker thread, where Home Assistant refuses the tasks it makes."""
    rig.lk["read"] = "camera_attrs"
    rig.lk["ref"] = "camera.mova_p10_map"
    await _clean(rig, 3)
    assert sorted(k for k, _i, _c in rig.tracked) == ["state", "time"]
    assert all(getattr(cb, "_hass_callback", False) for _k, _i, cb in rig.tracked)
    calls = [e[1] for e in rig.hass.bus.listeners if e[0] == rb.EVENT_CALL_SERVICE]
    assert calls and all(getattr(cb, "_hass_callback", False) for cb in calls)
    assert rig.pc.listeners and all(getattr(cb, "_hass_callback", False) for cb in rig.pc.listeners)


async def test_no_pause_with_the_houses_robot_switch_off(rig):
    rig.switch = False
    await _clean(rig, 80)
    assert _pauses(rig) == 0 and rig.eng.o is None


async def test_the_robot_switch_turned_off_mid_reading_resumes_at_once(rig):
    rig.robot.on_pause = lambda: rig.at(30, lambda: setattr(rig, "switch", False))
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "addon" and len(rig.sent("resume")) == 1 and rig.cfg["open"] is None


async def test_an_out_of_date_resume_line_sends_nothing_and_goes(rig):
    """The robot docked since (dealt with in its maker's app): a Start now would begin a whole new clean."""
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    assert rig.eng.stuck["why"] == "no_resume"
    rig.robot.status, rig.robot.active = "docked", False
    n = len(rig.sent("resume"))
    assert await rb.async_act(rig.hass, rig.vs, "beacon_skip") == {"done": "nothing"}
    assert len(rig.sent("resume")) == n and rig.eng.stuck is None and rig.cfg["open"] is None


async def test_a_restart_ask_out_of_date_sends_nothing(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 400, outing=False)
    rig.eng.start()
    await rig.drain()
    assert rig.eng.stuck["why"] == "restart"
    rig.robot.status = "idle"
    assert await rb.async_act(rig.hass, rig.vs, "beacon_skip") == {"done": "nothing"}
    assert rig.commands() == [] and rig.eng.stuck is None and rig.cfg["open"] is None


@pytest.mark.parametrize("status", ["docked", "idle", "returning"])
async def test_a_no_resume_line_goes_once_the_robot_is_seen_not_paused(rig, status):
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    rig.robot.status = status
    await rig.tick(move=False)
    await rig.drain()
    assert rig.eng.stuck is None and rig.cfg["open"] is None


async def test_an_error_keeps_the_no_resume_line(rig):
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    rig.robot.status = "error"
    await rig.tick(move=False)
    await rig.drain()
    assert rig.eng.stuck["why"] == "no_resume"


async def test_a_pause_whose_answer_was_lost_is_resumed_once_it_shows(rig):
    rig.robot.pause_effect = "lost"
    await _reading(rig)
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "late_pause" and len(rig.sent("resume")) == 1 and rig.robot.status == "cleaning"
    assert rig.cfg["open"] is None and rig.eng.stuck is None and "robot_dwell:pause_failed" not in rig.counted


async def test_a_pause_never_read_again_asks_rather_than_letting_go(rig):
    """The Pause landed, then not one read in 30 s (its Wi-Fi gone): whether it paused can't be told."""
    rig.robot.on_pause = lambda: setattr(rig.robot, "unready", True)
    await _reading(rig)
    assert rig.sent("resume") == [] and rig.robot.status == "paused"
    assert rig.eng.stuck["why"] == "no_resume" and rig.cfg["open"] is not None and rig.eng.o["stopped"] == "no_pause"
    (rec,) = await rig.records("pause")
    assert rec["robot"]["cut"] == "no_resume" and "robot_dwell:pause_failed" in rig.counted
    rig.robot.unready = False
    assert await rb.async_act(rig.hass, rig.vs, "beacon_skip") == {"done": "resumed"}
    await rig.drain()
    assert rig.robot.status == "cleaning" and rig.eng.stuck is None and rig.cfg["open"] is None


async def test_recovery_that_cannot_read_the_robot_in_10_minutes_asks(monkeypatch, tmp_path):
    rig = _restarted(monkeypatch, tmp_path, sent=T0 - 100, outing=False)
    rig.robot.unready = True
    rig.eng.start()
    await rig.drain()
    assert rig.commands() == [] and rig.eng.stuck["why"] == "restart" and rig.cfg["open"]["asked"] is True
    assert "robot_dwell:restart_asked" in rig.counted and rig.eng.holding()
    rig.robot.unready = False
    rig.robot.status = "docked"
    await rig.tick(move=False)
    await rig.drain()
    assert rig.eng.stuck is None and rig.cfg["open"] is None and not rig.eng.holding()


async def test_a_move_while_paused_is_never_resumed_over_someone_elses_command(monkeypatch, tmp_path):
    """Review, 2026-12-14: a move while paused may be someone's Home in the maker's app, which never passes through Home
    Assistant. The robot is read again MOVED_RECHECK_S later; resumed only if still paused."""
    rig = Rig(monkeypatch, tmp_path / "a")

    async def moved_then_home():
        rig.robot.x += 1.0
        # Home shows in its status 2 s after the move is seen (a tick is 10 s), within the re-check's MOVED_RECHECK_S.
        rig.at(rb.vi.TICK_S + 2, lambda: setattr(rig.robot, "status", "returning"))
        await rig.tick(move=False)
    rec = await _first_reading(rig, moved_then_home)
    assert rec["robot"]["cut"] == "moved" and rig.sent("resume") == [], rec["robot"]


def test_cleans_with_no_point_never_push_out_the_ones_with_points():
    added = {f"bo_p{i:02d}": {"n": 2, "at": f"2026-12-{1 + i % 28:02d}T{i:02d}:00:00"} for i in range(rb.ADDED_KEPT + 3)}
    added.update({f"bo_z{i:02d}": {"n": 0, "readings": 9, "at": "2026-12-30T00:00:00"} for i in range(rb.ZERO_KEPT + 4)})
    kept = rb._kept(added)
    assert sum(1 for v in kept.values() if v["n"]) == rb.ADDED_KEPT + 3, "each with points in calibration keeps its Undo"
    assert sum(1 for v in kept.values() if not v["n"]) == rb.ZERO_KEPT


def test_a_reading_is_left_out_for_the_tag_only_where_it_was_shown_to_come_off():
    still = {"kind": "still", "id": "bs_1", "outing": "bo_1", "truth": {"x_m": 1.0, "y_m": 1.0}, "gates": {g: True for g in S.GATES}}
    still["truth"].update(drift_m=0.0, spread_m=0.0)

    def why(tag, answers=None, **o):
        o = {"id": "bo_1", "frame": "ok", "tag": tag, **o}
        return rb.BeaconEngine._point_why(still, "heavy", o, {"bo_1": o}, answers or {}, [])
    assert why({"bp_1": "proven"}) is None and why({"bs_1": "left_out"}) is None and why({"bs_1": "held"}) is None
    assert why({"bs_1": "left_out"}, came_off=True) == "fell_off" and why({"bs_1": "proven"}, came_off=True) is None
    # The owner's own No, from before 2026-12-15: his answer, said as his (review, 2026-12-17). "tag" (an earlier version's
    # "not proven") is never a reason any more; it stays only in older cleans' rows, offered to add.
    assert why({"bs_1": "held"}, {"bo_1": {"on": False, "ts": 1.0}}) == "said_off"
    assert why({}, {"bo_1": {"on": False, "ts": 1.0}}) == "said_off"
