# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Tightening's rules (robot_beacon_tighten.py, pure): the room's floor decided on its own, and the robot's room
corrections with their minimum data, cap, fade, held-out check and closed counter words.

2026-11-29, the owner: the robot's readings feed corrections into positioning: the floor decided separately from
the room, plus per-room corrections from the robot's stops; off by default, with undo; calibration untouched.

The records are robot_beacon_world's (the shape robot_beacon.py writes, every gate passing) in its small house:
Kitchen (0-4 x 0-3), Hall (4-8 x 0-3) and Office (0-5 x 3-6) on "main".
"""

from __future__ import annotations

import math
import statistics
from pathlib import Path

import pytest

from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import robot_beacon_tighten as T
from custom_components.padspan_ha.subzones import room_at
from tests.robot_beacon_world import FLOOR, ROOMS, outing, pause

T0 = 1_796_000_000.0
CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


# ── 1. the room's floor ───────────────────────────────────────────────────────

def _run(steps, state=None):
    out = []
    for base, top1 in steps:
        fl, state = T.room_floor_step(state, base, top1)
        out.append(fl)
    return out, state


def test_the_first_answer_is_the_solves_floor():
    fl, st = T.room_floor_step(None, "upper", {"upper": -70.0, "main": -80.0})
    assert fl == "upper" and st == {"floor": "upper", "prior": None, "n": 0}


def test_the_stairwell_case_stays_on_its_floor():
    """The owner's Entry: the solve went upstairs on two stairwell receivers about 3.4 dB louder than the Entry's
    own floor's best (deep dig §2.1: -75.1 against -78.5). The room's floor stays on the floor it was on."""
    steps = [("main", {"main": -78.5, "upper": -79.0})] + [("upper", {"upper": -75.1, "main": -78.5})] * 20
    out, st = _run(steps)
    assert out == ["main"] * 21 and st["prior"] is None


def test_a_floor_takes_it_only_on_8_db_held_for_2_polls_with_the_solve_there_too():
    start = [("main", {"main": -70.0, "upper": -85.0})]
    # 7.9 dB is not enough, however long.
    out, _ = _run(start + [("upper", {"upper": -70.0, "main": -77.9})] * 6)
    assert set(out) == {"main"}
    # 8 dB for one poll is not enough; the second poll takes it.
    out, st = _run(start + [("upper", {"upper": -70.0, "main": -78.0})] * 2)
    assert out == ["main", "main", "upper"] and st == {"floor": "upper", "prior": "main", "n": 0}
    # A lead the solve does not share (its floor still main) never moves it.
    out, _ = _run(start + [("main", {"upper": -60.0, "main": -78.0})] * 4)
    assert set(out) == {"main"}
    # A broken run starts again.
    out, _ = _run(start + [("upper", {"upper": -70.0, "main": -78.0}), ("upper", {"upper": -70.0, "main": -75.0}),
                           ("upper", {"upper": -70.0, "main": -78.0})])
    assert set(out) == {"main"}


def test_a_taken_floor_is_given_back_below_4_db_for_2_polls_or_when_the_solve_leaves():
    up = [("main", {"main": -70.0, "upper": -85.0})] + [("upper", {"upper": -68.0, "main": -80.0})] * 2
    _, st = _run(up)
    assert st["floor"] == "upper"
    # A real visit upstairs keeps it on 4.5 dB.
    out, st2 = _run([("upper", {"upper": -70.0, "main": -74.5})] * 8, st)
    assert set(out) == {"upper"} and st2["prior"] == "main"
    # Below 4 dB: one poll holds, the second gives it back.
    out, st3 = _run([("upper", {"upper": -70.0, "main": -73.9})] * 2, st)
    assert out == ["upper", "main"] and st3 == {"floor": "main", "prior": None, "n": 0}
    # The solve's floor back on main, however loud upstairs: given back after 2 polls.
    out, _ = _run([("main", {"upper": -60.0, "main": -80.0})] * 2, st)
    assert out == ["upper", "main"]
    # Main unheard: held upstairs.
    out, _ = _run([("upper", {"upper": -70.0})] * 4, st)
    assert set(out) == {"upper"}


def test_a_likely_real_office_visit_goes_upstairs():
    """The owner's one likely-real visit upstairs led by +10.5 dB on the strongest receiver (deep dig §2.1)."""
    out, _ = _run([("main", {"main": -72.0, "upper": -80.0})] + [("upper", {"upper": -66.0, "main": -76.5})] * 5)
    assert out[2:] == ["upper"] * 4


def test_an_outdoor_floor_follows_the_solve_as_before():
    out = lambda f: f == "__outside__"  # noqa: E731
    fl, st = T.room_floor_step({"floor": "main", "prior": None, "n": 0}, "__outside__", {"main": -60.0}, out)
    assert fl == "__outside__" and st["prior"] is None
    fl, _ = T.room_floor_step(st, "main", {"main": -60.0}, out)
    assert fl == "main"


# ── 2. room corrections ───────────────────────────────────────────────────────

def _r(rid, tx, ty, gx, gy, *, ts, oid="bo_1", gfloor=FLOOR, kind="pause", tag="proven", src="spatial"):
    """A reading: the robot truly at (tx, ty), PadSpan's guess at (gx, gy) on gfloor."""
    rec = pause(rid, tx, ty, room_at(ROOMS, FLOOR, tx, ty), ts=ts, outing=oid,
                answer=(gx, gy, room_at(ROOMS, gfloor, gx, gy), gfloor))
    for p in rec["polls"]:
        p[6] = src
    if kind == "dock":
        rec["kind"] = "dock"
    return rec


def _world(recs, tags=None):
    outs = {}
    for r in recs:
        o = outs.setdefault(r["outing"], {})
        if r["kind"] == "pause":
            o[r["id"]] = (tags or {}).get(r["id"], "proven")
    return {oid: outing(oid, t, ts=T0 + 9e5, came_off=oid == "bo_off") for oid, t in outs.items()}


# The Bedroom Bath case in this house: the robot in the Kitchen, PadSpan steadily 2.4 m east, in the Hall.
SPOTS = [(2.25, 1.25), (2.75, 1.75), (3.25, 1.25), (2.25, 2.25), (3.25, 2.25), (2.75, 0.75)]


def _steady(n=6, dx=2.4, dy=0.0, t0=T0, oids=("bo_1", "bo_2")):
    return [_r(f"bp_{i}", x, y, x + dx + 0.05 * (i % 3), y + dy, ts=t0 + i * 100, oid=oids[i % len(oids)])
            for i, (x, y) in enumerate(SPOTS[:n])]


def _build(recs, tags=None):
    return T.build(recs, _world(recs, tags), {}, ROOMS)


def _room(b, room):
    return next(e for e in b["rooms"] if e["room"] == room)


def test_a_steady_offset_from_enough_spots_and_cleans_is_a_correction_toward_the_truth():
    b = _build(_steady())
    e = _room(b, "Hall")
    assert e["status"] == "applied" and e["readings"] == 6 and e["spots"] == 6 and e["outings"] == 2
    assert e["dx"] == pytest.approx(-2.45, abs=0.06) and abs(e["dy"]) < 1e-9 and not e["capped"]
    assert e["err_m"] == pytest.approx(2.45, abs=0.06) and e["spread_m"] < 0.1
    assert [x["room"] for x in b["rooms"]] == ["Hall"]          # keyed by the GUESS's room
    assert b["used"] == 6 and b["until"] == T0 + 500


@pytest.mark.parametrize("n, oids, need", [
    (3, ("bo_1", "bo_2"), {"readings": 1, "spots": 0, "outings": 0}),
    (4, ("bo_1",), {"readings": 0, "spots": 0, "outings": 1}),
])
def test_the_minimum_data_rule(n, oids, need):
    e = _room(_build(_steady(n, oids=oids)), "Hall")
    assert e["status"] == "waiting" and e["need"] == need and e["dx"] is None


def test_readings_from_one_spot_count_as_one_spot():
    recs = [_r(f"bp_{i}", 2.25, 1.25, 4.65, 1.25, ts=T0 + i, oid=f"bo_{i % 2}") for i in range(8)]
    e = _room(_build(recs), "Hall")
    assert e["status"] == "waiting" and e["readings"] == 8 and e["spots"] == 1 and e["need"]["spots"] == 2


def test_a_bigger_offset_is_capped_at_2_5_m():
    e = _room(_build(_steady(dx=3.14, dy=0.6)), "Hall")
    assert e["status"] == "applied" and e["capped"] and e["shift_m"] == pytest.approx(T.MAX_SHIFT_M)
    assert math.hypot(e["dx"], e["dy"]) == pytest.approx(T.MAX_SHIFT_M, abs=1e-3)
    assert e["offset_m"] > 3.1


def test_guesses_already_close_get_nothing():
    recs = [_r(f"bp_{i}", 5.0 + 0.5 * i, 1.0, 5.3 + 0.5 * i, 1.0, ts=T0 + i, oid=f"bo_{i % 2}") for i in range(5)]
    e = _room(_build(recs), "Hall")
    assert e["status"] == "close" and e["dx"] is None and e["offset_m"] == pytest.approx(0.3)


def test_spots_that_disagree_on_one_offset_get_nothing():
    """Half the spots: the robot 2.5 m west of the guess; half: right on it. The Hall's guesses mix two places, so
    no one move suits them."""
    recs = []
    for i, (x, y) in enumerate([(5.0, 1.0), (6.0, 1.0), (7.0, 1.0), (5.0, 2.0), (6.0, 2.0), (7.0, 2.0)]):
        recs.append(_r(f"bp_{i}", x - (2.5 if i < 3 else 0.0), y, x, y, ts=T0 + i, oid=f"bo_{i % 2}"))
    e = _room(_build(recs), "Hall")
    assert e["status"] == "disagree" and e["spread_m"] > T.AGREE_M and e["dx"] is None


def test_wrong_floor_knn_fallen_off_and_still_readings_are_never_used():
    good = _steady()
    wrong_floor = [_r(f"bw_{i}", x, y, x, y, ts=T0 + 50 + i, oid="bo_1", gfloor="upper")
                   for i, (x, y) in enumerate(SPOTS)]
    knn = [_r(f"bk_{i}", x, y, x + 5, y, ts=T0 + 60 + i, oid="bo_2", src="knn") for i, (x, y) in enumerate(SPOTS)]
    left_out = [_r(f"bl_{i}", x, y, x + 1, y + 1, ts=T0 + 70 + i, oid="bo_off") for i, (x, y) in enumerate(SPOTS)]
    still = _r("bs_1", 2.25, 1.25, 6.0, 1.25, ts=T0 + 90, oid="bo_1")
    still["kind"] = "still"
    recs = good + wrong_floor + knn + left_out + [still]
    b = _build(recs, {r["id"]: "left_out" for r in left_out})
    assert b["used"] == 6 and [e["room"] for e in b["rooms"]] == ["Hall"]
    assert _build(good)["hash"] == b["hash"]


def test_the_guess_is_the_one_before_any_correction():
    r = _r("bp_1", 2.25, 1.25, 2.3, 1.25, ts=T0)
    for p in r["polls"]:
        p.append([4.7, 1.25])                         # the coordinator moved a guess from (4.7, 1.25)
    g = T.guess(r)
    assert (g["x_m"], g["y_m"], g["floor_id"]) == (4.7, 1.25, FLOOR) and g["n"] == 5
    # Only from 40 s, as the scores (robot_beacon_score.PUBLISHED_FROM_S).
    assert T.guess({**r, "polls": [p for p in r["polls"] if p[0] < S.PUBLISHED_FROM_S]}) is None


def test_the_same_readings_make_the_same_batch():
    a, b = _build(_steady()), _build(list(reversed(_steady())))
    assert a == b
    c = _build(_steady() + [_r("bp_new", 3.75, 2.75, 6.15, 2.75, ts=T0 + 9000, oid="bo_3")])
    assert c["hash"] != a["hash"] and c["until"] == T0 + 9000


# ── moving a guess ────────────────────────────────────────────────────────────

def _room_of(x, y, f):
    return room_at(ROOMS, f, x, y)


def test_a_guess_is_moved_by_its_rooms_correction_and_fades_at_the_wall():
    sh = {(FLOOR, "Hall"): (-2.0, 0.0)}
    assert T.shifted(sh, _room_of, ROOMS, FLOOR, 6.0, 1.5) == pytest.approx((4.0, 1.5))
    # 0.15 m inside the Hall's wall: half the move.
    assert T.shifted(sh, _room_of, ROOMS, FLOOR, 4.15, 1.5) == pytest.approx((3.15, 1.5))
    # On the wall: nothing, so a guess never jumps at a line.
    assert T.shifted(sh, _room_of, ROOMS, FLOOR, 4.0, 1.5) is None
    # Another room, another floor, no correction: nothing.
    assert T.shifted(sh, _room_of, ROOMS, FLOOR, 2.0, 1.5) is None
    assert T.shifted(sh, _room_of, ROOMS, "upper", 6.0, 1.5) is None
    assert T.shifted({}, _room_of, ROOMS, FLOOR, 6.0, 1.5) is None


def test_a_move_that_would_leave_the_building_is_not_made():
    sh = {(FLOOR, "Hall"): (0.0, -2.5)}
    # 0.4 - 2.5 = -2.1: more than the footprint's 2 m outside every room.
    assert T.shifted(sh, _room_of, ROOMS, FLOOR, 6.0, 0.4) is None
    assert T.shifted(sh, _room_of, ROOMS, FLOOR, 6.0, 0.5) == pytest.approx((6.0, -2.0))


def test_shifts_of_leaves_out_rooms_held_back_and_rooms_not_applied():
    b = _build(_steady())
    assert T.shifts_of(b) == {(FLOOR, "Hall"): (_room(b, "Hall")["dx"], _room(b, "Hall")["dy"])}
    assert T.shifts_of(b, {(FLOOR, "Hall")}) == {}
    assert T.shifts_of(_build(_steady(3))) == {}


# ── the held-out check ────────────────────────────────────────────────────────

def _batch(recs, v=1):
    return {"v": v, **_build(recs), "rolled_back": False}


def test_readings_a_batch_saw_never_judge_it_and_later_ones_are_scored_exactly():
    old = _steady()
    b = _batch(old)
    new = [_r(f"bn_{i}", x, y, x + 2.4, y, ts=T0 + 10_000 + i, oid="bo_3") for i, (x, y) in enumerate(SPOTS[:4])]
    recs = old + new
    ho = T.heldout(recs, _world(recs), {}, ROOMS, [b])
    e = ho["rooms"][T.room_key(FLOOR, "Hall")]
    assert e["n"] == 4                                 # only the four new ones
    # Exactly: the error of the guess as moved by shifted(), against the error of the guess.
    sh = T.shifts_of(b)
    exp = []
    for r in new:
        g = T.guess(r)
        mx, my = T.shifted(sh, _room_of, ROOMS, FLOOR, g["x_m"], g["y_m"])
        tx, ty = r["truth"]["x_m"], r["truth"]["y_m"]
        exp.append(math.hypot(tx - g["x_m"], ty - g["y_m"]) - math.hypot(tx - mx, ty - my))
    assert e["gain_m"] == pytest.approx(statistics.median(exp), abs=0.01)
    assert e["gain_m"] > 2.0 and e["with_m"] < 0.2 and e["without_m"] > 2.3
    assert e["room_without"] == 0 and e["room_with"] == 4
    assert ho["all"]["n"] == 4 and T.bucket(ho) == "closer_1m"


def test_each_reading_is_judged_by_the_newest_batch_made_without_it_and_rolled_back_ones_never():
    old = _steady()
    b1 = _batch(old, 1)
    mid = [_r("bm_1", 2.25, 1.25, 4.65, 1.25, ts=T0 + 5000, oid="bo_3")]
    b2 = {**_batch(old + mid, 2), "rolled_back": True}
    new = [_r("bn_1", 2.75, 1.75, 5.15, 1.75, ts=T0 + 9000, oid="bo_4")]
    recs = old + mid + new
    ho = T.heldout(recs, _world(recs), {}, ROOMS, [b1, b2])
    assert ho["rooms"][T.room_key(FLOOR, "Hall")]["n"] == 2       # both by b1: b2 is rolled back
    assert T.heldout(recs, _world(recs), {}, ROOMS, [b2])["all"] is None


def test_a_room_whose_new_readings_got_worse_is_held_back_and_counted_worse():
    old = _steady()
    b = _batch(old)
    # Later, the robot really is where PadSpan guesses (in the Hall): the correction now moves guesses the wrong way.
    new = [_r(f"bn_{i}", x, y, x, y, ts=T0 + 10_000 + i, oid="bo_3")
           for i, (x, y) in enumerate([(5.25, 1.25), (5.75, 1.75), (6.25, 1.25), (6.75, 2.25)])]
    recs = old + new
    ho = T.heldout(recs, _world(recs), {}, ROOMS, [b])
    assert T.held_back(ho) == {(FLOOR, "Hall")} and T.bucket(ho) == "worse"


@pytest.mark.parametrize("gain, word", [(-0.3, "worse"), (-0.2, "same"), (0.2, "same"), (0.25, "closer"),
                                        (0.99, "closer"), (1.0, "closer_1m")])
def test_the_counter_buckets(gain, word):
    assert T.bucket({"all": {"n": 3, "gain_m": gain}}) == word
    assert T.bucket({"all": {"n": 2, "gain_m": gain}}) is None
    assert T.bucket({"all": None}) is None


# ── what it never does ────────────────────────────────────────────────────────

def test_the_rules_are_pure_and_write_no_calibration():
    src = (CC / "robot_beacon_tighten.py").read_text(encoding="utf-8")
    for word in ("homeassistant", "hass", "open(", "time.time", "async ", "DATA_CALIBRATION", "calibration_store",
                 "async_add_point", "async_delete_points", "async_set_weights"):
        assert word not in src.replace("hass_", ""), word
