"""Room readings: a small room's whole visit as one beacon reading, with no stop (robot_beacon.py ROOM_READ_M2,
_room_step, _room_end).

The owner, 2026-12-22: "even on a small job like the pantry, 1 calibration point should be collected", then by form
"Read as it cleans": "No stop. In a small room (the Pantry is about 3.5 m²), the robovac's whole time inside counts as
one reading, filed in that room. No extra time, the 30% untouched, works while mopping. Half weight, like the stills it
makes on its own." His 2-minute Pantry mop job stood still nowhere and had no room in its 30 % for a pause, so it gave
no reading from the Pantry at all.

The robot is scripted and the clock is fake (tests/robot_beacon_rig.py). The rig's track runs lanes 0.5 m apart, a step
each 10 s tick: over the 5 m² Pantry below it makes a first visit of 8 positions (70 s) and, two lanes on, a second of 4.
"""

from __future__ import annotations

import asyncio
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import location_truth as LT
from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import robot_beacon_tighten as RBT
from custom_components.padspan_ha import signal_evidence as SE
from custom_components.padspan_ha import vacuum_findings as vf
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_use as vu
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DOMAIN
from tests.robot_beacon_rig import RX, Rig, rssi_at
from tests.robot_beacon_world import FLOOR, ROOMS, poly
from tests.test_robot_calibration_slider import _Cal

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


def _house(pantry_y1: float = 2.0) -> dict:
    """The rig's house with a Pantry cut out of the Hall's east end (2.5 m wide, pantry_y1 deep: 2.0 is 5 m²)."""
    pantry = {"floor_id": FLOOR, "type": "poly", "points_m": [[5.5, 0.0], [8.0, 0.0], [8.0, pantry_y1], [5.5, pantry_y1]]}
    hall = {"floor_id": FLOOR, "type": "poly",
            "points_m": [[4.0, 0.0], [5.5, 0.0], [5.5, pantry_y1], [8.0, pantry_y1], [8.0, 3.0], [4.0, 3.0]]}
    return {"Kitchen": ROOMS["Kitchen"], "Hall": hall, "Pantry": pantry, "Office": ROOMS["Office"]}


def _rooms(rig: Rig, rooms: dict) -> None:
    rig.hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: rooms)


def _calibration(rig: Rig, monkeypatch) -> None:
    rig.cal, rig.backups = _Cal(), []
    rig.hass.data[DOMAIN][DATA_CALIBRATION] = rig.cal

    async def _backup(hass, note, keys, **kw):
        rig.backups.append(kw.get("slot"))
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)


@pytest.fixture
def rig(monkeypatch, tmp_path):
    """The program on, small rooms on, Heavy, a mop job (which never pauses), and calibration to take points."""
    rig = Rig(monkeypatch, tmp_path, beacon={"on": True, "small_rooms": True})
    _rooms(rig, _house())
    rig.robot.mode = "mop"
    rig.vs.data["robot"]["level"] = "heavy"
    _calibration(rig, monkeypatch)
    return rig


async def _clean(rig: Rig, ticks: int) -> None:
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(ticks):
        await rig.tick()
        await rig.drain()


async def _home(rig: Rig) -> dict:
    await rig.dock()
    await rig.drain()
    return (await rig.records("outing"))[-1]


async def _room_reads(rig: Rig) -> list[dict]:
    return [s for s in await rig.records("still") if s.get("room_read")]


async def _goto(rig: Rig, x: float, y: float) -> None:
    """One tick with the robot put at (x, y), cleaning."""
    rig.robot.x, rig.robot.y = x, y
    await rig.tick(move=False)
    await rig.drain()


async def _at(rig: Rig, x: float, y: float, dt: float) -> None:
    """The robot's place read dt seconds after the last (a Dreame reports one every ~3 s, a tick is 10 s)."""
    rig._advance(dt)
    rig.robot.x, rig.robot.y = x, y
    rig.vs.live = {"x_m": x, "y_m": y, "floor_id": FLOOR, "map_id": "m1", "angle": rig.robot.a, "ts": rig.t}
    await rig.eng.async_after_tick((x, y), rig.lk, {"x": x, "y": y, "a": rig.robot.a}, {"map": 1})
    await asyncio.sleep(0)
    await rig.drain()


async def _start(rig: Rig) -> None:
    rig.eng.start()
    rig.mark()
    rig.begin()


# ── one reading of a small room ─────────────────────────────────────────────────────────────────────────────────

async def test_a_small_room_while_mopping_is_one_reading_filed_in_it_and_a_half_weight_point_on_heavy(rig):
    await _clean(rig, 45)
    out = await _home(rig)
    (r,) = await _room_reads(rig)
    assert r["kind"] == "still" and r["room_read"] is True and r["room_m2"] == 5.0
    assert r["truth"]["room"] == "Pantry" and r["outing"] == out["id"] and r["id"] in out["stills"]
    # The whole first visit, moving all through it: its place the mean, its spread kept, every gate held.
    assert r["truth"]["positions"] == 8 and r["still_s"] == 70.0 and 0.5 < r["truth"]["spread_m"] <= S.ROOM_SPREAD_M
    assert (r["truth"]["x_m"], r["truth"]["y_m"]) == (6.5, 1.0)
    assert all(r["gates"].values()), r["gates"]
    assert set(r["readings"]["rx"]) == set(RX) and r["readings"]["sampler"] == "every"
    assert all(v[0][1] == 16 for v in r["readings"]["rx"].values())          # every packet of the visit, as one bin
    # No stop and no command, in a mop job; its clean's own words as ever.
    assert rig.commands() == [] and out["quiet"] == "mop" and out["tag"][r["id"]] == "proven"
    assert rig.counted.count("robot_dwell:room_read") == 1 and "robot_dwell:natural_still" not in rig.counted
    # On Heavy: one new point, half the slider's weight, at its place, filed in the Pantry, after one backup.
    (p,) = rig.cal.points
    assert p["weight"] == vu.HEAVY_W * rb.ROOM_READ_W == 0.5 and p["robot_weight"] == 0.5
    assert p["label"].startswith(f"[robot] {out['id']} Pantry ") and p["room"] == "Pantry" and p["duration_s"] == 70
    assert (p["x_m"], p["y_m"]) == (r["truth"]["x_m"], r["truth"]["y_m"]) and rig.backups == ["robot_beacon"]
    assert "robot_dwell:point_added" in rig.counted
    # Its clean's Undo takes it out, as any of its points.
    assert (await rig.eng.async_undo_points(out["id"]))["removed"] == 1 and rig.cal.points == []


async def test_the_owners_pantry_job_cleaning_there_then_heading_home_gives_its_reading(rig):
    """His 2026-12-22 job: a mop job of the Pantry alone, 2 minutes there and back to the dock. It ends by heading home,
    the job no longer a clean ("returning", its kind "other"), still in the Pantry: the visit is its reading."""
    rig.eng.start()
    rig.mark()
    rig.begin()
    for xy in ((2.0, 1.5), (4.5, 1.5)):                         # on its way, through the Kitchen and the Hall
        await _goto(rig, *xy)
    pantry = [(5.8 + 0.3 * (i % 7), 0.4 + 0.25 * (i // 7)) for i in range(13)]
    for xy in pantry:                                           # 2 minutes, moving the whole time
        await _goto(rig, *xy)
        assert rig.eng._room is not None and rig.eng._room["room"] == "Pantry"
    rig.robot.status = "returning"                              # done: heading home, still in the Pantry
    await _goto(rig, 5.9, 0.9)
    for xy in ((4.5, 2.5), (2.0, 4.0)):
        await _goto(rig, *xy)
    out = await _home(rig)
    (r,) = await _room_reads(rig)
    assert r["truth"]["room"] == "Pantry" and r["truth"]["positions"] == 13 and r["still_s"] == 120.0
    assert r["outing"] == out["id"] and rig.commands() == [] and out["quiet"] == "mop"
    (p,) = rig.cal.points
    assert p["weight"] == 0.5 and p["label"].startswith(f"[robot] {out['id']} Pantry ")


@pytest.mark.parametrize("level, points", [("heavy", 1), ("medium", 0), ("light", 0), ("off", 0), (None, 0)])
async def test_it_goes_into_calibration_exactly_when_a_still_would(rig, level, points):
    """A still: only Heavy adds it (robot_beacon._point_why "level"); the reading is recorded whatever the slider says."""
    rig.vs.data["robot"]["level"] = level
    await _clean(rig, 20)
    await _home(rig)
    assert len(await _room_reads(rig)) == 1 and len(rig.cal.points) == points


@pytest.mark.parametrize("y1, made", [(2.0, 1), (2.4, 1), (2.6, 0)])
async def test_only_a_room_of_room_read_m2_or_less(rig, y1, made):
    """5 m² and 6 m² (the limit) are small; 6.5 m² is not. The big rooms never are."""
    _rooms(rig, _house(y1))
    await _clean(rig, 45)
    await _home(rig)
    got = await _room_reads(rig)
    assert len(got) == made and all(r["truth"]["room"] == "Pantry" for r in got)
    assert rig.counted.count("robot_dwell:room_read") == made


async def test_a_visit_too_short_makes_none_and_says_so(rig):
    """A 1 m² closet the track crosses once, in two positions (10 s): no reading, and the field's word for it."""
    closet = {"floor_id": FLOOR, "type": "poly", "points_m": [[6.0, 0.0], [7.0, 0.0], [7.0, 1.0], [6.0, 1.0]]}
    hall = {"floor_id": FLOOR, "type": "poly",
            "points_m": [[4.0, 0.0], [6.0, 0.0], [6.0, 1.0], [7.0, 1.0], [7.0, 0.0], [8.0, 0.0], [8.0, 3.0], [4.0, 3.0]]}
    _rooms(rig, {"Kitchen": ROOMS["Kitchen"], "Hall": hall, "Closet": closet, "Office": ROOMS["Office"]})
    await _clean(rig, 45)
    opened = sum(1 for s in rig.samplers if s.timed_on)
    await _home(rig)
    assert opened == 1 and await _room_reads(rig) == [] and "robot_dwell:room_read" not in rig.counted
    assert rig.counted.count("robot_dwell:room_short") == 1


@pytest.mark.parametrize("min_s, min_pos, made", [(70.0, 8, 1), (71.0, 8, 0), (70.0, 9, 0)])
async def test_the_minimum_time_and_positions_inside(rig, monkeypatch, min_s, min_pos, made):
    monkeypatch.setattr(rb, "ROOM_READ_MIN_S", min_s)
    monkeypatch.setattr(rb, "ROOM_READ_MIN_POS", min_pos)
    await _clean(rig, 20)                                       # the first visit alone: 8 positions over 70 s
    assert len(await _room_reads(rig)) == made


async def test_a_second_visit_to_the_same_room_in_one_clean_makes_none(rig):
    await _clean(rig, 20)                                       # the first visit, written as the robot left
    assert len(await _room_reads(rig)) == 1 and "Pantry" in rig.eng.o["read_rooms"]
    for _ in range(25):                                         # two lanes on, through the Pantry again (4 positions)
        await rig.tick()
        await rig.drain()
        assert rig.eng._room is None, rig.ti                    # none opens there: no sampler, nothing read
    await _home(rig)
    (r,) = await _room_reads(rig)
    assert r["truth"]["positions"] == 8 and rig.counted.count("robot_dwell:room_read") == 1


async def test_the_next_clean_reads_the_room_again(rig):
    await _clean(rig, 20)
    await _home(rig)
    rig.begin()
    rig.mark()
    for _ in range(20):
        await rig.tick()
        await rig.drain()
    await _home(rig)
    outs = await rig.records("outing")
    assert [r["outing"] for r in await _room_reads(rig)] == [o["id"] for o in outs] and len(outs) == 2


# ── what comes first: a pause, a still ──────────────────────────────────────────────────────────────────────────

async def test_a_still_in_the_room_is_its_reading_and_ends_the_visit_unwritten(rig):
    """A still is read standing, the better reading: made in the room during the visit, it ends the visit there and
    then, and no room reading is made of that room in that clean."""
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(12):
        await rig.tick()
        await rig.drain()
    v = rig.eng._room
    assert v is not None and v["room"] == "Pantry"
    stopped = rig.stopped_samplers
    for _ in range(3):
        await rig.tick(move=False)                              # 30 s standing still in the Pantry
        await rig.drain()
    await rig.tick()                                            # it moves on: the still is made...
    await rig.drain()
    assert rig.eng._room is None and rig.stopped_samplers > stopped     # ...and the visit given up, its sampler stopped
    for _ in range(32):
        await rig.tick()
        await rig.drain()
    await _home(rig)
    stills = await rig.records("still")
    assert [s["truth"]["room"] for s in stills] == ["Pantry"] and not any(s.get("room_read") for s in stills)
    assert "robot_dwell:natural_still" in rig.counted and "robot_dwell:room_read" not in rig.counted


async def test_a_pause_in_the_room_is_its_reading_and_ends_the_visit_unwritten(rig, monkeypatch):
    """A pause too (here forced into the Pantry): the visit that opened there is given up as the pause begins, and
    none opens there again in that clean."""
    rig.robot.mode = "vacuum"
    monkeypatch.setattr(rb.P, "budget_ok", lambda paused_s, cleaning_s: True)
    monkeypatch.setattr(rb.P, "pick", lambda here, st: {"stream": "probe", "cell": here["id"], "value": 1.0}
                        if here and here.get("room") == "Pantry" and not st["pauses"] else {"stream": None})
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    assert rig.eng.r is not None and rig.eng._room is None              # the visit given up as the pause began
    await rig.drain()
    (p,) = await rig.records("pause")
    assert p["truth"]["room"] == "Pantry" and "Pantry" in rig.eng.o["read_rooms"]
    for _ in range(30):
        await rig.tick()
        await rig.drain()
        assert rig.eng._room is None or rig.eng._room["room"] != "Pantry"
    await _home(rig)
    assert await _room_reads(rig) == []


async def test_a_pause_just_after_the_robot_left_the_room_ends_the_visit_as_an_exit(rig, monkeypatch):
    """Out of the Pantry, its ROOM_OUT_S not up yet, and a pause begins in the Hall: the Pantry's visit is its reading
    as on any exit, never given up for a pause in another room."""
    rig.robot.mode = "vacuum"
    monkeypatch.setattr(rb.P, "budget_ok", lambda paused_s, cleaning_s: True)
    monkeypatch.setattr(rb.P, "pick", lambda here, st: {"stream": "probe", "cell": here["id"], "value": 1.0}
                        if here and rig.eng._room is not None and rig.eng._room["out"] and not st["pauses"]
                        else {"stream": None})
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()
    (p,) = await rig.records("pause")
    (r,) = await _room_reads(rig)
    assert p["truth"]["room"] == "Hall" and r["truth"]["room"] == "Pantry" and r["truth"]["positions"] == 8


# ── the switch, the dock, the link ──────────────────────────────────────────────────────────────────────────────

async def test_off_by_default_no_visit_no_sampler_no_reading(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path)                            # the program on, small rooms never turned on
    _rooms(rig, _house())
    rig.robot.mode = "mop"
    assert "small_rooms" not in rig.cfg and rb.status_block(rig.hass, rig.vs)["small_rooms"] is False
    await _clean(rig, 45)
    assert rig.eng._room is None and not any(s.timed_on for s in rig.samplers)
    await _home(rig)
    assert await _room_reads(rig) == [] and "robot_dwell:room_read" not in rig.counted


async def test_turned_off_mid_visit_the_visit_goes_with_its_sampler(rig):
    await _clean(rig, 12)
    assert rig.eng._room is not None
    stopped = rig.stopped_samplers
    await rig.eng.async_set({"small_rooms": False})
    assert rig.eng._room is None and rig.stopped_samplers == stopped + 1 and rig.cfg["small_rooms"] is False
    for _ in range(10):
        await rig.tick()
        await rig.drain()
    await _home(rig)
    assert await _room_reads(rig) == []


async def test_a_position_at_the_dock_is_none_of_a_visit(rig):
    """A closet holding the dock: positions within DOCK_NEAR_M of it open no visit and, during one, neither count nor
    end it."""
    closet = poly(0.0, 4.0, 2.0, 6.0)                           # 4 m², the dock (0.3, 5.6) in it
    _rooms(rig, {"Closet": closet, **ROOMS})                    # first: its own name where it lies in the Office
    rig.eng.start()
    rig.mark()
    rig.begin()
    for xy in ((0.5, 5.5), (0.6, 5.3), (0.4, 5.4)):             # leaving the dock: at it still
        await _goto(rig, *xy)
        assert rig.eng._room is None
    for xy in ((1.2, 4.6), (1.5, 4.4), (1.2, 4.2), (0.5, 5.4), (1.6, 4.8), (1.3, 4.3), (1.7, 4.5)):
        await _goto(rig, *xy)
        assert rig.eng._room is not None and rig.eng._room["room"] == "Closet"
    for xy in ((3.0, 4.5), (3.5, 4.5), (4.0, 4.5)):             # into the Office: the visit ends ROOM_OUT_S on
        await _goto(rig, *xy)
    (r,) = await _room_reads(rig)
    assert r["truth"]["room"] == "Closet" and r["truth"]["positions"] == 6 and r["still_s"] == 60.0


async def test_a_clean_that_ends_in_the_room_ends_its_visit_as_its_reading(rig):
    """Stopped there, the clean over at once (idle and not active): the visit so far is the room's reading, of that
    clean, and becomes its point as the clean is written."""
    await _clean(rig, 15)                                       # 6 positions in the Pantry, 50 s
    rig.robot.status, rig.robot.active = "idle", False
    await rig.tick(move=False)
    await rig.drain()
    (r,) = await _room_reads(rig)
    (out,) = await rig.records("outing")
    assert r["outing"] == out["id"] and r["truth"]["positions"] == 6 and out["ended_by"] == "idle"
    (p,) = rig.cal.points
    assert p["weight"] == 0.5 and p["label"].startswith(f"[robot] {out['id']} Pantry ")


async def test_a_visit_through_a_link_changed_since_is_given_up(rig):
    await _clean(rig, 12)
    assert rig.eng._room is not None
    rig.lk = {**rig.lk, "to_m": [1.0, 0, 0.001, 0, 1.0, 0]}
    rig.vs.data["link"] = rig.lk
    await rig.tick()
    await rig.drain()
    v = rig.eng._room                                           # given up: a new one from here, through the new link
    assert v is not None and len(v["pos"]) == 1 and v["lk"]["to_m"] == rig.lk["to_m"]


async def test_the_switch_is_set_and_shown_as_outside_and_mop_are(monkeypatch, tmp_path):
    import voluptuous as vol

    from custom_components.padspan_ha import ws_robot_beacon as wrb
    from tests.test_vacuum_run import _ws
    rig = Rig(monkeypatch, tmp_path, beacon={})
    conn = await _ws(wrb.ws_robot_beacon_set, rig.hass, small_rooms=True)
    assert conn.error is None and conn.result["small_rooms"] is True and rig.cfg["small_rooms"] is True
    assert conn.result["on"] is False                           # its own switch: the program stays as it was
    assert (await _ws(wrb.ws_robot_beacon_set, rig.hass, small_rooms=False)).result["small_rooms"] is False
    rig.licensed = False
    assert (await _ws(wrb.ws_robot_beacon_set, rig.hass, small_rooms=True)).error[0] == "addon_required"
    assert (await _ws(wrb.ws_robot_beacon_set, rig.hass, small_rooms=False)).error is None      # off: never refused
    with pytest.raises(vol.Invalid):
        vol.Schema(wrb.ws_robot_beacon_set.ws_schema)({"type": "padspan_ha/robot_beacon_set", "small_rooms": "yes"})


# ── a step past an edge is no exit (review, 2026-12-22) ────────────────────────────────────────────────────────────

async def test_single_places_just_past_the_edge_do_not_split_the_visit(rig):
    """The reviewer's probe: the owner's Pantry job, 13 places inside over 2 minutes, with two single places 5 cm past
    its west edge between them (his P10 wobbles up to 0.27 m, its link has its own error, a mop runs along the walls).
    One visit, all 13 places, none of the two."""
    await _start(rig)
    for xy in ((2.0, 1.5), (4.5, 1.5)):
        await _at(rig, *xy, 10.0)
    inside = [(5.8 + 0.3 * (i % 7), 0.4 + 0.25 * (i // 7)) for i in range(13)]
    plan = inside[:5] + [(5.45, 1.0)] + inside[5:9] + [(5.45, 0.6)] + inside[9:]
    for xy in plan:
        await _at(rig, *xy, 10.0)
        assert rig.eng._room is not None and rig.eng._room["room"] == "Pantry"
    rig.robot.status = "returning"
    await _at(rig, 5.9, 0.9, 10.0)
    (r,) = await _room_reads(rig)
    assert r["truth"]["positions"] == 13 and r["still_s"] == 140.0
    assert r["truth"]["x_m"] == round(sum(x for x, _y in inside) / 13, 3), "the places past the edge are none of it"
    assert "robot_dwell:room_short" not in rig.counted


@pytest.mark.parametrize("dt, outside", [(3.0, 2), (10.0, 1)])
async def test_a_short_step_outside_at_either_read_rate_keeps_the_visit(rig, dt, outside):
    """Read every ~3 s (a Dreame) two places outside in a row, or one at the 10 s tick, are under ROOM_OUT_S: the visit
    goes on, its sampler running."""
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    for i in range(12):
        await _at(rig, 5.8 + 0.15 * i, 0.8, dt)
    v, stops = rig.eng._room, []
    v["sampler"].stop = lambda: stops.append(1)
    for _ in range(outside):
        await _at(rig, 5.4, 0.8, dt)
    assert rig.eng._room is v and stops == [] and len(v["out"]) == outside
    await _at(rig, 6.0, 0.9, dt)
    assert rig.eng._room is v and v["out"] == [] and len(v["pos"]) == 13


@pytest.mark.parametrize("dt", [3.0, 10.0])
async def test_a_real_exit_still_ends_the_visit_and_leaves_its_packets_out(rig, dt):
    """Out of the room ROOM_OUT_S over ROOM_OUT_POS places or more: the visit is the room's reading, of its places inside
    alone, and of the packets heard until it left (half-way to its first place outside)."""
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    n = 15 if dt == 3.0 else 6
    for i in range(n):
        await _at(rig, 5.8 + 1.5 * i / n, 0.8, dt)
    hall = [(5.2 - 0.3 * k, 2.5) for k in range(10)]
    k = 0
    while rig.eng._room is not None:
        assert k < len(hall), "never ended"
        await _at(rig, *hall[k], dt)
        k += 1
    assert (k - 1) * dt >= rb.ROOM_OUT_S and k >= rb.ROOM_OUT_POS
    (r,) = await _room_reads(rig)
    assert r["truth"]["positions"] == n and r["truth"]["room"] == "Pantry"
    assert all(v[0][1] == 2 * n for v in r["readings"]["rx"].values()), r["readings"]["rx"]     # two a place inside


async def test_a_visit_opens_only_at_a_place_inside(rig):
    await _start(rig)
    for xy in ((5.45, 1.0), (5.4, 0.6), (5.45, 1.5)):          # just past the Pantry's edge, in the Hall
        await _at(rig, *xy, 3.0)
        assert rig.eng._room is None
    await _at(rig, 5.8, 1.0, 3.0)
    assert rig.eng._room is not None and len(rig.eng._room["pos"]) == 1


# ── the clean ending in the room, a lookup failing ─────────────────────────────────────────────────────────────

async def test_a_clean_ending_in_the_room_lists_its_reading_when_writing_takes_time(rig):
    """A record's write a real wait, as on Home Assistant's executor: the reading of the room the clean ended in is
    written first all the same, so the clean's record lists it with its tag's word (written in a task of its own beside
    the clean's write-up, it was not yet in the clean's list when that was copied)."""
    real = rig.hass.async_add_executor_job

    async def _slow(fn, *a):
        for _ in range(50 if getattr(fn, "__name__", "") == "_write_sync" else 0):
            await asyncio.sleep(0)
        return await real(fn, *a)
    rig.hass.async_add_executor_job = _slow
    await _clean(rig, 15)                                       # 6 places in the Pantry
    rig.robot.status, rig.robot.active = "idle", False
    await rig.tick(move=False)
    await rig.drain()
    (r,) = await _room_reads(rig)
    (out,) = await rig.records("outing")
    assert r["id"] in out["stills"] and out["tag"][r["id"]] == "proven"
    assert len(rig.cal.points) == 1


async def test_a_room_lookup_that_fails_never_stops_the_clean(rig, monkeypatch):
    """Naming a room raising (a fabric reloading, say) as a still is decided in the room: noted, never into the
    observing, and the clean goes on and is written."""
    real, boom = vi.room_of, {"on": False}

    def room_of(*a, **k):
        if boom["on"] and sys._getframe(1).f_code.co_filename.endswith("robot_beacon.py"):     # the engine's lookups
            raise ValueError("no rooms just now")
        return real(*a, **k)
    monkeypatch.setattr(vi, "room_of", room_of)
    before = {k: Q.COUNTS.get(k, 0) for k in ("robot_beacon:read_in", "robot_beacon:room")}
    await _clean(rig, 12)
    for _ in range(3):
        await rig.tick(move=False)                              # standing still in the Pantry
        await rig.drain()
    boom["on"] = True
    await rig.tick()                                            # it moves on: the still is decided here
    boom["on"] = False
    await rig.drain()
    assert {k: Q.COUNTS.get(k, 0) - n for k, n in before.items()} == {"robot_beacon:read_in": 1, "robot_beacon:room": 1}
    for _ in range(10):
        await rig.tick()
        await rig.drain()
    out = await _home(rig)
    assert out["ended_by"] == "docked"


# ── survey cells in small rooms set aside while the switch is on (the owner, 2026-12-22, by form: "Points win") ────

def _cell(cid: str, room: str, seq: int) -> dict:
    """A survey cell as extend_survey lays one: its id, its centre, its room."""
    from custom_components.padspan_ha import robot_beacon_plan as P
    _f, x, y = P.cell_centre(cid)
    return {"id": cid, "x_m": x, "y_m": y, "room": room, "seq": seq, "made": "bo_00000000"}


PANTRY_CELL, KITCHEN_CELL = "main:13:2", "main:4:2"         # (6.75, 1.25) in the 5 m² Pantry, (2.25, 1.25) in the Kitchen


async def test_a_small_rooms_survey_cell_is_set_aside_everywhere_while_the_switch_is_on(rig):
    """Not to pause at, not in the card's counts, not in the scores; the Kitchen's (12 m²) as ever; and with the switch
    off it is all back as it was, the manifest never touched."""
    import copy

    from custom_components.padspan_ha import ws_robot_beacon as wrb
    from tests.test_vacuum_run import _ws
    cells = [_cell(PANTRY_CELL, "Pantry", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]
    rig.store.data["survey"] = {FLOOR: copy.deepcopy(cells)}
    await rig.store.async_append({"v": 1, "kind": "pause", "id": "bp_00000001", "ts": rig.t, "outing": "bo_00000000"})
    rig.eng.start()                                             # a record: the results are scored, not the empty answer
    rig.mark()
    rig.begin()
    await rig.tick()
    await rig.drain()
    o = rig.eng.o

    async def seen(on: bool) -> tuple:
        await rig.eng.async_set({"small_rooms": on})
        assert o["plan"] is None                                # a switch changed: planned anew
        plan = await rig.eng._plan_ctx(o, rig.lk)
        res = (await _ws(wrb.ws_robot_beacon_results, rig.hass)).result
        counts = rb.status_block(rig.hass, rig.vs)["counts"]
        return ([c["id"] for c in plan["survey"]], set(plan["by_id"]), {c["id"] for c in plan["area"]},
                [c["id"] for c in res["cells"]], res["survey"]["total"], counts["survey_total"], res)
    off = await seen(False)
    on = await seen(True)
    again = await seen(False)
    assert off[0] == [PANTRY_CELL, KITCHEN_CELL] and off[3] == [PANTRY_CELL, KITCHEN_CELL] and off[4] == off[5] == 2
    assert PANTRY_CELL in off[1] and PANTRY_CELL in off[2]                 # a cell the robot can pause at, with it off
    assert on[0] == [KITCHEN_CELL] and on[3] == [KITCHEN_CELL] and on[4] == on[5] == 1
    assert PANTRY_CELL not in on[1] and PANTRY_CELL not in on[2]           # no pause planned at it
    assert KITCHEN_CELL in on[1] or KITCHEN_CELL not in off[1]             # the big room's as it was
    assert again == off and rig.store.data["survey"] == {FLOOR: cells}     # back exactly, the manifest as it was
    # The pick itself, given the very cell (the plan's with the switch off) and the plan's own lists with it on: no
    # pause there, and none within PROBE_CLEAR_M of it; one a little farther still can be (the pick is no empty no).
    from custom_components.padspan_ha import robot_beacon_plan as P
    await rig.eng.async_set({"small_rooms": False})
    cell = (await rig.eng._plan_ctx(o, rig.lk))["by_id"][PANTRY_CELL]
    await rig.eng.async_set({"small_rooms": True})
    plan = await rig.eng._plan_ctx(o, rig.lk)
    st = {"survey": plan["survey"], "survey_clear": plan["survey_clear"], "area": [], "pauses": [], "recent": [],
          "visits": {}, "reference": {}}
    assert P.pick(cell, st) == {"stream": None, "why": "spent"}
    d = {c["id"]: math.hypot(c["x_m"] - cell["x_m"], c["y_m"] - cell["y_m"]) for c in plan["area"]}
    near = [c for c in plan["area"] if d[c["id"]] < P.PROBE_CLEAR_M]
    far = [c for c in plan["area"] if P.PROBE_CLEAR_M <= d[c["id"]] < 2.0]
    assert near and far
    assert all(P.pick(c, st)["stream"] is None for c in near), [(c["id"], P.pick(c, st)) for c in near]
    assert any(P.pick(c, st)["stream"] == "probe" for c in far)


async def test_a_room_reading_by_a_set_aside_cell_becomes_its_point(rig):
    """The Pantry's survey cell lies 0.35 m from its room reading: kept for the scores with the switch off, a point
    with it on."""
    rig.store.data["survey"] = {FLOOR: [_cell(PANTRY_CELL, "Pantry", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]}
    await _clean(rig, 45)
    out = await _home(rig)
    (r,) = await _room_reads(rig)
    (p,) = rig.cal.points
    assert p["label"].startswith(f"[robot] {out['id']} Pantry ") and p["weight"] == 0.5
    assert rig.store.data["added"][out["id"]]["why"] == {"added": 1}
    assert [c["id"] for c in rig.store.data["survey"][FLOOR][:2]] == [PANTRY_CELL, KITCHEN_CELL]     # still there


@pytest.mark.parametrize("on, points", [(True, 1), (False, 0)])
async def test_a_still_by_a_small_rooms_survey_cell_is_a_point_only_while_the_switch_is_on(monkeypatch, tmp_path,
                                                                                          on, points):
    """A natural still in the Pantry beside its survey cell: on Heavy a point with the switch on (as any still, at the
    slider's weight), "survey" with it off, as on every house before."""
    rig = Rig(monkeypatch, tmp_path, beacon={"on": True, "small_rooms": on})
    _rooms(rig, _house())
    rig.robot.mode = "mop"
    rig.vs.data["robot"]["level"] = "heavy"
    _calibration(rig, monkeypatch)
    rig.buffer = lambda: [{"source": s, "rssi_samples": [-60.0] * 10} for s in RX]
    rig.store.data["survey"] = {FLOOR: [_cell(PANTRY_CELL, "Pantry", 1)]}
    await _clean(rig, 12)
    for _ in range(3):
        await rig.tick(move=False)                              # 30 s standing still at (6.75, 0.75)
        await rig.drain()
    for _ in range(10):
        await rig.tick()
        await rig.drain()
    out = await _home(rig)
    (s,) = [x for x in await rig.records("still") if not x.get("room_read")]
    assert s["truth"]["room"] == "Pantry" and await _room_reads(rig) == []
    assert len(rig.cal.points) == points
    assert rig.store.data["added"][out["id"]]["why"] == ({"added": 1} if on else {"survey": 1})


async def test_with_the_switch_off_the_survey_the_refusals_and_the_scores_are_as_on_main(monkeypatch, tmp_path):
    """The scoreboard's scripted house (beacon_results.json), a small Nook drawn round one of its Hall cells: with the
    switch off the results are what main makes of the manifest's survey (S.results over it), the card counts every
    cell, and a still by the Nook's cell is refused as "survey"; on, that cell alone is set aside; off again, every
    number is as before."""
    from custom_components.padspan_ha import ws_robot_beacon as wrb
    from tests.test_robot_beacon_score import SURVEY, _scripted
    from tests.test_vacuum_run import _ws
    rig = Rig(monkeypatch, tmp_path, beacon={"on": True})
    nook = poly(6.5, 0.5, 7.0, 1.0)                             # round the Hall cell main:13:1 (6.75, 0.75)
    rooms = {"Nook": nook, **ROOMS}
    _rooms(rig, rooms)
    recs, outs = _scripted()
    for r in [*recs, *outs.values()]:
        await rig.store.async_append(r)
    rig.store.data["survey"] = {FLOOR: [dict(c) for c in SURVEY]}
    data, outings, answers = S.split(await rig.records())
    main = S.results(data, outings, answers, SURVEY, FLOOR, rooms, rb._dock_xy(rig.lk), rig.store.data)
    still = {"kind": "still", "id": "bs_x", "outing": "bo_x", "truth": {"x_m": 6.9, "y_m": 0.9, "floor_id": FLOOR}}

    async def seen() -> tuple:
        res = (await _ws(wrb.ws_robot_beacon_results, rig.hass)).result
        kept = rig.eng.survey_kept(rig.store.data["survey"][FLOOR], FLOOR)
        why = rb.BeaconEngine._point_why(still, "heavy", {}, {}, {}, kept)
        return res, rb.status_block(rig.hass, rig.vs)["counts"], why
    res, counts, why = await seen()
    assert {k: v for k, v in res.items() if k not in ("floor_id", "floors")} == \
        {k: v for k, v in main.items() if k not in ("floor_id", "floors")}
    assert counts["survey_total"] == len(SURVEY) and why == "survey"
    await rig.eng.async_set({"small_rooms": True})
    on, on_counts, on_why = await seen()
    assert [c["id"] for c in on["cells"]] == [c["id"] for c in SURVEY if c["id"] != "main:13:1"]
    assert on["survey"]["total"] == on_counts["survey_total"] == len(SURVEY) - 1 and on_why != "survey"
    await rig.eng.async_set({"small_rooms": False})
    assert await seen() == (res, counts, why)
    assert rig.store.data["survey"] == {FLOOR: SURVEY}


# ── review round 2 (2026-12-22) ─────────────────────────────────────────────────────────────────────────────────

def _two_rooms(rig: Rig) -> None:
    """Two 4 m² rooms side by side, A (4-6 m) and B (6-8 m), a hall along them."""
    _rooms(rig, {"Kitchen": ROOMS["Kitchen"], "A": poly(4, 0, 6, 2), "B": poly(6, 0, 8, 2), "Hall": poly(4, 2, 12, 3)})


async def test_straight_from_one_small_room_into_the_next_each_gets_its_whole_visit(rig):
    """Read every 3 s, A for 42 s then B for 39 s with no step between: B starts from its first place (it lost 15 s
    and more, and was given up as too short), on A's sampler from half-way between them, and each has its own packets."""
    _two_rooms(rig)
    await _start(rig)
    await _at(rig, 2.0, 1.0, 10.0)
    for i in range(15):
        await _at(rig, 4.3 + 0.1 * i, 1.0, 3.0)
    for i in range(14):
        await _at(rig, 6.3 + 0.1 * i, 1.0, 3.0)
    for _ in range(10):
        await _at(rig, 7.0, 2.5, 3.0)
    a, b = await _room_reads(rig)
    assert (a["truth"]["room"], a["truth"]["positions"], a["still_s"]) == ("A", 15, 42.0)
    assert (b["truth"]["room"], b["truth"]["positions"], b["still_s"]) == ("B", 14, 39.0)
    assert all(v[0][1] == 30 for v in a["readings"]["rx"].values()), a["readings"]["rx"]       # two a place inside
    assert all(v[0][1] == 28 for v in b["readings"]["rx"].values()), b["readings"]["rx"]
    assert "robot_dwell:room_short" not in rig.counted


async def test_by_way_of_the_hall_the_next_small_room_starts_at_its_first_place(rig):
    _two_rooms(rig)
    await _start(rig)
    await _at(rig, 2.0, 1.0, 10.0)
    for i in range(12):
        await _at(rig, 4.3 + 0.1 * i, 1.0, 3.0)
    for x in (5.5, 6.5):
        await _at(rig, x, 2.5, 3.0)                             # the hall, 6 s
    for i in range(12):
        await _at(rig, 6.3 + 0.1 * i, 1.0, 3.0)
    for _ in range(10):
        await _at(rig, 7.0, 2.5, 3.0)
    a, b = await _room_reads(rig)
    assert (a["truth"]["positions"], b["truth"]["positions"]) == (12, 12)
    assert all(v[0][1] == 24 for r in (a, b) for v in r["readings"]["rx"].values())       # the hall's in neither


async def test_a_trip_outside_and_back_leaves_its_packets_out(rig):
    """16 places inside with a 9 s trip about 2 m into the Hall between them: 32 packets a receiver, two a place, none
    of the trip's (40 before)."""
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    for i in range(10):
        await _at(rig, 5.8 + 0.2 * i, 0.8, 3.0)
    for _ in range(4):
        await _at(rig, 4.2, 2.8, 3.0)
    for i in range(6):
        await _at(rig, 6.0 + 0.2 * i, 1.2, 3.0)
    for _ in range(10):
        await _at(rig, 4.5, 2.5, 3.0)
    (r,) = await _room_reads(rig)
    assert r["truth"]["positions"] == 16 and all(v[0][1] == 32 for v in r["readings"]["rx"].values())


async def test_a_room_where_the_tag_was_never_heard_is_no_reading_of_the_outside(rig, monkeypatch):
    """The tag silent in the Pantry, heard again once it left: nothing of the outside stands in for it (the sampler's
    samples, uncut, or the buffer), so the reading has no receiver, fails rx3, and becomes no point."""
    from tests import robot_beacon_rig as RIG

    def poll(self):                                             # a sampler keeping its plain samples too, as the real one
        x, y = self.rig.tag_xy()
        for src in RX:
            if src not in self.rig.silent:
                for dt in (0.0, 0.5):
                    self.timed.setdefault(src, []).append((self.rig.m + dt, rssi_at(x, y, src)))
                    self.samples.setdefault(src, []).append(rssi_at(x, y, src))
    monkeypatch.setattr(RIG.FakeSampler, "poll", poll)
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    rig.silent = set(RX)
    for i in range(12):
        await _at(rig, 5.8 + 0.15 * i, 0.8, 3.0)
    rig.silent = set()
    for _ in range(8):
        await _at(rig, 4.2, 2.8, 3.0)
    out = await _home(rig)
    (r,) = await _room_reads(rig)
    assert r["readings"]["rx"] == {} and r["gates"]["rx3"] is False and rig.cal.points == []
    assert rig.store.data["added"][out["id"]]["why"] == {"rx3": 1}


async def test_ended_in_the_room_with_nothing_heard_the_buffer_stands_in_as_ever(rig):
    """Nothing to cut (it ended in the room): the buffer's samples, as for a still, are the room's."""
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    rig.silent = set(RX)                                        # the sampler hears nothing...
    rig.buffer = lambda: [{"source": s, "rssi_samples": [-60.0] * 10} for s in RX]         # ...the buffer does
    for i in range(12):
        await _at(rig, 5.8 + 0.15 * i, 0.8, 3.0)
    rig.robot.status = "returning"
    await _at(rig, 6.5, 0.8, 3.0)
    (r,) = await _room_reads(rig)
    assert r["readings"]["sampler"] == "buffer" and set(r["readings"]["rx"]) == set(RX)


async def test_a_link_changed_while_outside_ends_the_visit_as_an_exit(rig):
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    for i in range(15):
        await _at(rig, 5.8 + 0.1 * i, 0.8, 3.0)
    await _at(rig, 4.5, 2.5, 3.0)                               # out: its ROOM_OUT_S counting
    rig.lk = {**rig.lk, "to_m": [1.0, 0, 0.0001, 0, 1.0, 0]}
    rig.vs.data["link"] = rig.lk
    await _at(rig, 4.5, 2.5, 3.0)
    (r,) = await _room_reads(rig)
    assert r["truth"]["positions"] == 15 and all(v[0][1] == 30 for v in r["readings"]["rx"].values())
    assert r["truth"]["link"] != rb._h8(rig.lk["to_m"])         # its own link's: by _todo's rule, out while it differs


async def test_places_at_the_dock_count_as_outside_for_the_end_and_the_cut(rig):
    """A closet holding the dock: the robot parked at the dock in it ends the visit ROOM_OUT_S on, and what it heard
    there is none of the reading."""
    _rooms(rig, {"Closet": poly(0.0, 4.0, 2.0, 6.0), **ROOMS})
    await _start(rig)
    for i in range(12):                                         # moving on, 0.1 m a read: no still
        await _at(rig, 1.0 + 0.1 * (i % 8), 4.3 + 0.3 * (i // 8), 3.0)
    k = 0
    while rig.eng._room is not None:
        await _at(rig, 0.4, 5.5, 3.0)                           # at the dock
        k += 1
        assert k < 10
    assert k == 6
    (r,) = await _room_reads(rig)
    assert r["truth"]["positions"] == 12 and all(v[0][1] == 24 for v in r["readings"]["rx"].values())


async def test_a_reading_written_just_before_the_clean_ends_is_in_its_record(rig):
    """The visit ends as it heads home, written in a task of its own; the clean ends one tick on, with that write still
    going (a record's write a real wait): the clean's record waits for it, and lists it with its tag's word."""
    real = rig.hass.async_add_executor_job

    async def _slow(fn, *a):
        for _ in range(50 if getattr(fn, "__name__", "") == "_write_sync" else 0):
            await asyncio.sleep(0)
        return await real(fn, *a)
    await _clean(rig, 15)
    rig.hass.async_add_executor_job = _slow
    rig.robot.status = "returning"
    await rig.tick(move=False)
    rig.robot.status, rig.robot.active = "idle", False
    await rig.tick(move=False)
    await rig.drain()
    (r,) = await _room_reads(rig)
    (out,) = await rig.records("outing")
    assert r["id"] in out["stills"] and out["tag"][r["id"]] == "proven" and len(rig.cal.points) == 1


async def test_a_cell_is_set_aside_while_any_robovac_of_the_house_reads_small_rooms(rig, monkeypatch):
    """Survey cells and calibration are the house's: robovac 2 with the switch on sets the Pantry's cell aside for
    robovac 1 too, whose own switch is off; both off, it is back."""
    from custom_components.padspan_ha import robot_fleet
    from custom_components.padspan_ha import vacuum_import as VI
    vs2 = VI.VacuumStore.__new__(VI.VacuumStore)
    vs2.hass, vs2.data, vs2.robot_id = rig.hass, VI._default_data(), "2"
    vs2.data["robot"]["beacon"] = {"on": True, "small_rooms": True}
    monkeypatch.setattr(robot_fleet, "loaded", lambda hass: [rig.vs, vs2])
    rig.cfg["small_rooms"] = False
    cells = [_cell(PANTRY_CELL, "Pantry", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]
    rig.store.data["survey"] = {FLOOR: cells}
    assert [c["id"] for c in rig.eng.survey_kept(cells, FLOOR)] == [KITCHEN_CELL]
    assert rb.status_block(rig.hass, rig.vs)["counts"]["survey_total"] == 1
    vs2.data["robot"]["beacon"]["small_rooms"] = False
    assert rig.eng.survey_kept(cells, FLOOR) == cells and rb.status_block(rig.hass, rig.vs)["counts"]["survey_total"] == 2


async def test_the_stairwell_reference_cell_goes_on_from_the_cells_not_set_aside(rig, monkeypatch):
    """A stair drawn in the Pantry, its set-aside cell the eligible one nearest it: with the switch on the reference is
    the nearest of the others, so the stairwell's reading goes on; off, it is that cell again."""
    from custom_components.padspan_ha import robot_beacon_plan as P
    stair = [[[6.5, 0.0], [7.0, 0.0], [7.0, 0.5], [6.5, 0.5]]]
    monkeypatch.setattr(rig.eng, "_stairs", lambda fl: stair)
    rig.store.data["survey"] = {FLOOR: [_cell(PANTRY_CELL, "Pantry", 1)]}
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.tick()
    await rig.drain()
    o = rig.eng.o
    refs = {}
    for on in (False, True, False):
        await rig.eng.async_set({"small_rooms": on})
        refs.setdefault(on, []).append((await rig.eng._plan_ctx(o, rig.lk))["reference"].get("cell"))
    assert refs[False] == [PANTRY_CELL, PANTRY_CELL] and refs[True][0] not in (None, PANTRY_CELL)
    assert P.reference_cell([c for c in o["plan"]["by_id"].values()], stair) == PANTRY_CELL



# ── a neighbouring room's survey spot never holds a small room's reading back (the owner, 2026-12-22: "Point wins") ──

HALL_CELL = "main:13:4"                                        # (6.75, 2.25): the 7 m² Hall, just past the Pantry's top


def _small_room_rig(monkeypatch, tmp_path, on: bool) -> Rig:
    rig = Rig(monkeypatch, tmp_path, beacon={"on": True, "small_rooms": on})
    _rooms(rig, _house())
    rig.robot.mode = "mop"
    rig.vs.data["robot"]["level"] = "heavy"
    _calibration(rig, monkeypatch)
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    rig.store.data["survey"] = {FLOOR: [_cell(HALL_CELL, "Hall", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]}
    return rig


async def test_a_room_reading_by_the_next_rooms_survey_spot_becomes_its_point(monkeypatch, tmp_path):
    """The Pantry read along its top wall, its place 0.6 m from the Hall's kept cell: a point all the same."""
    rig = _small_room_rig(monkeypatch, tmp_path, True)
    await _start(rig)
    await _at(rig, 4.5, 1.5, 10.0)
    for i in range(12):
        await _at(rig, 5.8 + 0.15 * i, 1.6 + 0.1 * (i % 3), 3.0)
    rig.robot.status = "returning"
    await _at(rig, 7.0, 1.7, 3.0)
    out = await _home(rig)
    (r,) = await _room_reads(rig)
    hall = _cell(HALL_CELL, "Hall", 1)
    assert math.hypot(r["truth"]["x_m"] - hall["x_m"], r["truth"]["y_m"] - hall["y_m"]) < rb.P.PROBE_CLEAR_M
    (p,) = rig.cal.points
    assert p["room"] == "Pantry" and p["weight"] == 0.5 and rig.store.data["added"][out["id"]]["why"] == {"added": 1}
    assert [c["id"] for c in rig.store.data["survey"][FLOOR][:2]] == [HALL_CELL, KITCHEN_CELL]     # the Hall's cell kept


async def _still_at(rig: Rig, x: float, y: float) -> dict:
    """A clean that stands still 30 s at (x, y), then goes on and docks; its clean's record."""
    await _start(rig)
    await _at(rig, 4.5, 2.5, 10.0)
    for _ in range(4):
        await _at(rig, x, y, 10.0)
    for xy in ((x - 0.6, y - 0.6), (x - 1.2, y - 0.9), (3.0, 2.5), (2.0, 2.0)):
        await _at(rig, *xy, 10.0)
    return await _home(rig)


@pytest.mark.parametrize("on, why", [(True, {"added": 1}), (False, {"survey": 1})])
async def test_a_still_in_a_small_room_by_the_next_rooms_survey_spot_is_a_point_with_the_switch_on(monkeypatch, tmp_path,
                                                                                                  on, why):
    """A natural still in the Pantry 0.5 m from the Hall's cell: it takes the Pantry's reading for the clean, so with the
    switch on it is a point; off, refused as "survey", as on main."""
    rig = _small_room_rig(monkeypatch, tmp_path, on)
    out = await _still_at(rig, 6.75, 1.75)
    (s,) = [x for x in await rig.records("still") if not x.get("room_read")]
    assert s["truth"]["room"] == "Pantry" and await _room_reads(rig) == []
    assert rig.store.data["added"][out["id"]]["why"] == why and len(rig.cal.points) == (1 if on else 0)


async def test_a_still_in_a_big_room_by_its_own_survey_spot_is_refused_as_ever(monkeypatch, tmp_path):
    rig = _small_room_rig(monkeypatch, tmp_path, True)
    out = await _still_at(rig, 2.5, 1.5)                      # the Kitchen (12 m²), 0.35 m from its cell
    (s,) = await rig.records("still")
    assert s["truth"]["room"] == "Kitchen" and rig.store.data["added"][out["id"]]["why"] == {"survey": 1}
    assert rig.cal.points == []


def test_pauses_and_bigger_rooms_keep_clear_of_every_kept_cell(rig):
    """Only a still-kind reading in a small room is given its own room's cells alone."""
    cells = [_cell(HALL_CELL, "Hall", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]
    pantry = {"floor_id": FLOOR, "x_m": 6.75, "y_m": 1.75}
    assert rig.eng._survey_near({"kind": "still", "truth": pantry}, cells) == []
    assert rig.eng._survey_near({"kind": "pause", "truth": pantry}, cells) == cells
    assert rig.eng._survey_near({"kind": "still", "truth": {**pantry, "x_m": 2.5, "y_m": 1.5}}, cells) == cells
    rig.cfg["small_rooms"] = False
    assert rig.eng._survey_near({"kind": "still", "truth": pantry}, cells) == cells


# ── review round 3 (2026-12-22) ─────────────────────────────────────────────────────────────────────────────────

def _robovac_2(rig: Rig, monkeypatch, beacon: dict, engine=None):
    """A second robovac in the house (robot_fleet.loaded), its program's settings these."""
    from custom_components.padspan_ha import robot_fleet
    from custom_components.padspan_ha import vacuum_import as VI
    vs2 = VI.VacuumStore.__new__(VI.VacuumStore)
    vs2.hass, vs2.data, vs2.robot_id = rig.hass, VI._default_data(), "2"
    vs2.data["robot"]["beacon"] = dict(beacon)
    if engine is not None:
        vs2._beacon = engine
    monkeypatch.setattr(robot_fleet, "loaded", lambda hass: [rig.vs, vs2])
    return vs2


async def test_the_stairwell_reference_keeps_its_cadence_when_its_nearest_cell_is_set_aside(rig, monkeypatch):
    """A stair in the Pantry, its set-aside cell the nearest: the plan and the clean's write-up both take the nearest
    kept cell as the reference, so its time is stamped on the cell read, and the next clean finds it read (no reference
    pause again for REFERENCE_DAYS), where before every clean read it anew."""
    from custom_components.padspan_ha import robot_beacon_plan as P
    stair = [[[6.5, 0.0], [7.0, 0.0], [7.0, 0.5], [6.5, 0.5]]]
    monkeypatch.setattr(rig.eng, "_stairs", lambda fl: stair)
    rig.store.data["survey"] = {FLOOR: [_cell(PANTRY_CELL, "Pantry", 1)]}
    rig.robot.mode = "vacuum"
    monkeypatch.setattr(rb.P, "budget_ok", lambda paused_s, cleaning_s: True)
    refs: list = []

    def pick(here, st):                                         # a reading only where the reference is due, by its rule
        refs.append(dict(st["reference"]))
        due = here and P._stream_of(here, st, None, set(), [], check_heading=False) == "reference"
        return {"stream": "reference", "cell": here["id"], "value": 1.0} if due else {"stream": None}
    monkeypatch.setattr(rb.P, "pick", pick)
    await _clean(rig, 30)
    await _home(rig)
    (p,) = await rig.records("pause")
    ref = rig.store.data["reference"][FLOOR]
    assert p["stream"] == "reference" and ref == {"cell": p["cell"], "last": p["ts"]} and p["cell"] != PANTRY_CELL
    refs.clear()
    rig.begin()
    rig.mark()
    for _ in range(30):
        await rig.tick()
        await rig.drain()
    assert refs and all(r == {"cell": p["cell"], "last": p["ts"]} for r in refs)
    assert len(rig.sent("pause")) == 1, "no reference reading due again"


async def test_the_next_small_room_has_the_samplers_whole_room_after_a_long_first_visit(rig, monkeypatch):
    """A sampler keeps at most TIMED_MAX packets a receiver (40 here): the first room's long visit fills it, and the
    next room's visit, on the same sampler, still gets its own (none before: it failed rx3)."""
    from custom_components.padspan_ha import vacuum_sampler as VS
    from tests import robot_beacon_rig as RIG
    monkeypatch.setattr(VS, "TIMED_MAX", 40)

    def poll(self):                                             # the real sampler's cap (vacuum_sampler.StopSampler._add)
        x, y = self.rig.tag_xy()
        for src in RX:
            tt = self.timed.setdefault(src, [])
            for dt in (0.0, 0.5):
                if len(tt) < VS.TIMED_MAX:
                    tt.append((self.rig.m + dt, rssi_at(x, y, src)))
    monkeypatch.setattr(RIG.FakeSampler, "poll", poll)
    _two_rooms(rig)
    await _start(rig)
    await _at(rig, 2.0, 1.0, 10.0)
    for i in range(24):                                         # 24 places, 48 packets a receiver heard: 40 kept
        await _at(rig, 4.2 + 0.07 * i, 1.0, 3.0)
    for i in range(14):
        await _at(rig, 6.3 + 0.1 * i, 1.0, 3.0)
    for _ in range(10):
        await _at(rig, 7.0, 2.5, 3.0)
    a, b = await _room_reads(rig)
    assert all(v[0][1] == 40 for v in a["readings"]["rx"].values())
    # Its first 6 places (A's ROOM_OUT_S) heard nothing more, the sampler full; the 8 after it hand-over, two each.
    assert b["truth"]["positions"] == 14 and all(v[0][1] == 16 for v in b["readings"]["rx"].values())
    assert b["gates"]["rx3"] is True


def test_a_packet_at_the_boundary_of_two_rooms_counts_in_the_first_alone():
    sm = SimpleNamespace(timed_on=True, mode="every", timed={"rx1": [(10.0, -60.0), (11.5, -61.0), (13.0, -62.0)]})
    a = {"sampler": sm, "mono": 10.0, "out": [(0.0, 13.0, None, (0.0, 0.0), None)], "gaps": [], "since": None}
    b = {"sampler": sm, "mono": 13.0, "out": [], "gaps": [], "since": 11.5}              # A's cut: half-way, 11.5
    rb.BeaconEngine._room_packets(a, False)
    rb.BeaconEngine._room_packets(b, False)
    assert a["packets"] == {"rx1": [-60.0, -61.0]} and b["packets"] == {"rx1": [-62.0]}


async def test_a_robovac_whose_program_is_off_sets_no_cell_aside(rig, monkeypatch):
    """The card shows "Also read small rooms" only while the program is on: one left on in a program turned off sets
    nothing aside for the house."""
    rig.cfg["small_rooms"] = False
    vs2 = _robovac_2(rig, monkeypatch, {"on": False, "small_rooms": True})
    cells = [_cell(PANTRY_CELL, "Pantry", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]
    assert rig.eng._small_rooms_on() is False and rig.eng.survey_kept(cells, FLOOR) == cells
    vs2.data["robot"]["beacon"]["on"] = True
    assert rig.eng._small_rooms_on() is True and [c["id"] for c in rig.eng.survey_kept(cells, FLOOR)] == [KITCHEN_CELL]
    rig.cfg.update(on=False, small_rooms=True)                  # this robovac's own, its program off: the same
    vs2.data["robot"]["beacon"]["small_rooms"] = False
    assert rig.eng._small_rooms_on() is False


async def test_with_robovac_2_reading_small_rooms_robovac_1s_still_by_the_next_rooms_spot_is_a_point(monkeypatch,
                                                                                                    tmp_path):
    """Robovac 1's switch off, robovac 2's on: the house's cells are set aside, and robovac 1's natural still in the
    Pantry 0.5 m from the Hall's cell is no "survey" refusal either."""
    rig = _small_room_rig(monkeypatch, tmp_path, False)
    _robovac_2(rig, monkeypatch, {"on": True, "small_rooms": True})
    out = await _still_at(rig, 6.75, 1.75)
    assert rig.store.data["added"][out["id"]]["why"] == {"added": 1} and len(rig.cal.points) == 1
    assert await _room_reads(rig) == []                         # robovac 1 reads no room: its own switch is off


async def test_a_switch_changed_on_one_robovac_replans_every_robovacs_open_clean(rig, monkeypatch):
    """Its small rooms switch, or its program (with the switch saved on, _small_rooms_on counts it only while its
    program is on): either moves the house's set-aside cells, so every robovac's open clean plans anew."""
    other = SimpleNamespace(o={"plan": {"by_id": {}}})          # robovac 2's engine, a clean going
    _robovac_2(rig, monkeypatch, {"on": True}, engine=other)
    await _clean(rig, 2)
    rig.eng.o["plan"] = {"by_id": {}}
    await rig.eng.async_set({"small_rooms": False})
    assert rig.eng.o["plan"] is None and other.o["plan"] is None
    await rig.eng.async_set({"small_rooms": True})
    for on in (False, True):                                    # this robovac's program off, then on again
        other.o["plan"] = {"by_id": {}}
        assert rig.eng._small_rooms_on() is not on
        await rig.eng.async_set({"on": on})
        assert other.o["plan"] is None and rig.eng._small_rooms_on() is on


async def test_a_still_decided_on_a_cleans_last_tick_is_in_its_record_when_writing_takes_time(monkeypatch, tmp_path):
    """Small rooms off, as on every house: a natural still decided on the clean's last tick, the clean over at once (no
    dock listen), the still's write a real wait: the clean's record waits for it (origin/main's lists it only when the
    write is done at once: tests/test_robot_beacon_switch_off.py)."""
    rig = Rig(monkeypatch, tmp_path)
    rig.robot.mode = "mop"
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    await _clean(rig, 12)
    for _ in range(3):
        await rig.tick(move=False)
        await rig.drain()
    real = rig.hass.async_add_executor_job

    async def _slow(fn, *a):
        for _ in range(50 if getattr(fn, "__name__", "") == "_write_sync" else 0):
            await asyncio.sleep(0)
        return await real(fn, *a)
    rig.hass.async_add_executor_job = _slow
    await rig.tick()                                            # it moves on: the still is decided
    rig.robot.status, rig.robot.active = "idle", False
    await rig.tick(move=False)                                  # the clean over one tick on
    await rig.drain()
    (s,) = await rig.records("still")
    (o,) = await rig.records("outing")
    assert s["id"] in o["stills"] and o["tag"][s["id"]] == "proven" and o["ended_by"] == "idle"


# ── review round 4 (2026-12-22) ─────────────────────────────────────────────────────────────────────────────────

def _reference_due(monkeypatch):
    """A pause only where the stairwell's reference is due (robot_beacon_plan._stream_of's own rule), anywhere."""
    from custom_components.padspan_ha import robot_beacon_plan as P
    monkeypatch.setattr(rb.P, "budget_ok", lambda paused_s, cleaning_s: True)

    def pick(here, st):
        due = here and P._stream_of(here, st, None, set(), [], check_heading=False) == "reference"
        return {"stream": "reference", "cell": here["id"], "value": 1.0} if due else {"stream": None}
    monkeypatch.setattr(rb.P, "pick", pick)


async def test_a_reference_read_by_a_kept_cell_is_stamped_there_when_the_program_goes_off_mid_clean(rig, monkeypatch):
    """The reference read at the nearest kept cell (the Pantry's set aside), then the program turned off before the
    clean is written up: nothing is set aside then, but the write-up goes by the cells set aside when the reading was
    planned, so the time is the cell's it was read at. A clean with it off later reads the Pantry's cell, never read
    (it had been taken as read, and was skipped for up to REFERENCE_DAYS)."""
    stair = [[[6.5, 0.0], [7.0, 0.0], [7.0, 0.5], [6.5, 0.5]]]
    monkeypatch.setattr(rig.eng, "_stairs", lambda fl: stair)
    rig.store.data["survey"] = {FLOOR: [_cell(PANTRY_CELL, "Pantry", 1)]}
    rig.robot.mode = "vacuum"
    _reference_due(monkeypatch)
    await _clean(rig, 20)
    (p,) = await rig.records("pause")
    assert p["stream"] == "reference" and p["cell"] != PANTRY_CELL and rig.eng.o is not None
    await rig.eng.async_set({"on": False})                      # mid-clean: it is written up now
    await rig.drain()
    assert rig.store.data["reference"][FLOOR] == {"cell": p["cell"], "last": p["ts"]}
    await rig.eng.async_set({"on": True, "small_rooms": False})
    rig.cfg["f1"] = "passed"
    await rig.dock()
    await rig.drain()
    rig.begin()
    rig.mark()
    for _ in range(25):
        await rig.tick()
        await rig.drain()
    second = [x for x in await rig.records("pause") if x["id"] != p["id"]]
    assert [(x["stream"], x["cell"]) for x in second] == [("reference", PANTRY_CELL)]


async def test_a_switch_changed_while_the_plan_waits_is_in_the_plan_it_stores(rig, monkeypatch):
    """Another robovac's switch, say, turned on while this clean's plan waits for the records: the plan stored after
    the wait sets the Pantry's cell aside (it was worked out before the wait, and stored the old survey)."""
    rig.cfg["small_rooms"] = False
    rig.store.data["survey"] = {FLOOR: [_cell(PANTRY_CELL, "Pantry", 1), _cell(KITCHEN_CELL, "Kitchen", 2)]}
    await _clean(rig, 2)
    o = rig.eng.o
    real = rig.store.async_records

    async def records(*a, **kw):
        rig.cfg["small_rooms"] = True
        o["plan"] = None
        return await real(*a, **kw)
    monkeypatch.setattr(rig.store, "async_records", records)
    o["plan"] = None
    plan = await rig.eng._plan_ctx(o, rig.lk)
    assert [c["id"] for c in plan["survey"]] == [KITCHEN_CELL] and PANTRY_CELL not in plan["by_id"]


async def test_a_still_written_after_its_clean_closed_is_that_cleans(rig, monkeypatch):
    """A still's write that starts only after its clean has closed (the loop busy: it waits here on a gate) is written
    as that clean's, which waits for it: it is given its outing, never the one open then (none)."""
    rig.cfg["small_rooms"] = False
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    gate, real = asyncio.Event(), rig.eng._side_task

    def side(coro, name):
        if name != "padspan_ha beacon still":
            return real(coro, name)

        async def later():
            await gate.wait()
            await coro
        return real(later(), name)
    monkeypatch.setattr(rig.eng, "_side_task", side)
    await _clean(rig, 12)
    for _ in range(3):
        await rig.tick(move=False)
        await rig.drain()
    await rig.tick()                                            # it moves on: the still is decided, its write held
    rig.robot.status, rig.robot.active = "idle", False
    await rig.tick(move=False)                                  # the clean closed, its write-up waiting for it
    assert rig.eng.o is None and await rig.records("still") == []
    gate.set()
    await rig.drain()
    (s,) = await rig.records("still")
    (o,) = await rig.records("outing")
    assert s["outing"] == o["id"] and s["id"] in o["stills"] and o["tag"][s["id"]] == "proven"


# ── after a restart ─────────────────────────────────────────────────────────────────────────────────────────────

async def test_a_clean_cut_by_a_restart_still_gives_its_room_reading_its_point(rig):
    rig.robot.mode = "vacuum"                                   # its map checked as it cleans (gate 11)
    await _clean(rig, 20)                                       # through the Pantry; the 30 % has no room for a pause yet
    assert len(await _room_reads(rig)) == 1 and rig.sent("pause") == [] and rig.cfg["outing_open"]["frame"] == "ok"
    rig.vs._beacon = None                                       # Home Assistant restarted: a new engine, the clean open
    rig.eng = rb.beacon_for(rig.vs)
    rig.eng.start()
    await rig.drain()
    (o,) = await rig.records("outing")
    (p,) = rig.cal.points
    assert o["ended_by"] == "restart" and p["weight"] == 0.5 and p["label"].startswith(f"[robot] {o['id']} Pantry ")


# ── every reader of the records ─────────────────────────────────────────────────────────────────────────────────

async def test_every_reader_of_the_records_takes_a_room_reading_as_it_should(rig):
    """A room reading is a still with "room_read": it counts as a still does (the gates, the scores, the raw answer, the
    tag watch, the location checks, What the robovac found, Undo), but where a reading read standing is meant, it is
    none (the signal map's stands, the room corrections)."""
    await _clean(rig, 20)
    out = await _home(rig)
    (r,) = await _room_reads(rig)
    recs = await rig.records()
    data, outings, answers = S.split(recs)
    assert r in data and S.scorable(r, outings, answers) and S.why_not(r, outings, answers) is None
    # The drift gate by its spread: moving is no fault, a reading spread along a hall is.
    assert S.gates({**r, "truth": {**r["truth"], "drift_m": 1.4}})["drift"] is True
    assert S.gates({**r, "truth": {**r["truth"], "spread_m": 2.0}})["drift"] is False
    assert S.gates({k: v for k, v in r.items() if k != "room_read"})["drift"] is False      # a still must stand
    assert r in S.refs_of(recs, outings, answers, [])
    assert S.results(data, outings, answers, [], FLOOR, _house(), None)["records"] >= 1
    # The tag watch judges it again as it was watched live.
    tag, came = rb.judge(recs)
    assert tag[r["id"]] == "proven" and came is False
    # The location checks: a "clean" check of the room it was in.
    checks = LT.robovac_checks(recs, lambda ts: datetime.fromtimestamp(ts, timezone.utc).date().isoformat())
    assert any(c["source"] == "clean" and c["room"] == "Pantry" for c in checks)
    # What the robovac found: its spot, as a still's (ws_vacuum leaves a Beacon clean's calibration points to these).
    (b,) = vf.beacon_points([r, out])
    assert (b["x_m"], b["y_m"]) == (r["truth"]["x_m"], r["truth"]["y_m"]) and b["label"] == "[robot] beacon Pantry"
    spots = vf.beacon_points(recs)                              # with the dock reading after the clean
    assert f"beacon:{r['id']}" in {x["id"] for x in spots} and vf.found([], {}, _house(), recs, [], [])["spots"] == len(spots)
    # Read moving: not a stand of the signal map (its clean's file has it as the drive it was), never a room correction.
    plain = {k: v for k, v in r.items() if k != "room_read"}
    assert SE.from_stands([r], outings, answers, {FLOOR: 0}, set(), {}) == []
    assert len(SE.from_stands([plain], outings, answers, {FLOOR: 0}, set(), {})) == 1
    assert "still" not in RBT.KINDS
    # The store counts it with the stills; the download has it as written.
    assert rig.store.data["counts"]["stills"] == 1
    month = rig.store.months()[-1]
    lines = (await rig.store.async_read_month(month))["lines"]
    assert any('"room_read":true' in ln and r["id"] in ln for ln in lines)
    # Its Undo, and the card's row: one reading, one point.
    row = rb.status_block(rig.hass, rig.vs)["points"]["cleans"][0]
    assert row["outing"] == out["id"] and row["readings"] == 1 and row["n"] == 1
    assert (await rig.eng.async_undo_points(out["id"]))["removed"] == 1 and rig.cal.points == []


def test_the_card_says_the_limit_the_engine_uses():
    js = (CC / "www" / "padspan-ha" / "views" / "robovac_beacon.js").read_text(encoding="utf-8")
    assert f"A room of {rb.ROOM_READ_M2:g} m² or less" in js
    assert 'call("robot_beacon_set", { small_rooms: !b.small_rooms })' in js
