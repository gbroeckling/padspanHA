# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Beacon improvement program's plan (robot_beacon_plan.py, contracts §21.2.1).

- cells and the reached-floor raster;
- where a pause is allowed (the wall proxy, boundaries, the dock, stairs);
- the survey: about one cell per 5 m², at least two a room, deterministic,
  append-only, never next to another record;
- the probe value's six terms;
- the owner's 30 % budget, at its edge and as a property over random cleans;
- the forecast and every rule of the pick;
- the same on the owner's real P10 (skipped unless PADSPAN_P10_DATA is set).
"""

from __future__ import annotations

import math
import random
import statistics

import pytest

from custom_components.padspan_ha import robot_beacon_plan as P
from custom_components.padspan_ha import subzones
from tests.robot_beacon_world import DOCK, FLOOR, ROOMS, lawnmower, p10, p10_centre_tracks, poly

DAY = 86400.0
NOW = 1_796_000_000.0


def _world(rooms=ROOMS):
    reached = P.raster_add(set(), lawnmower(0.2, 0.2, 7.8, 5.8))
    return reached, P.candidates(FLOOR, reached, rooms, DOCK, [])


# ── cells and the raster ─────────────────────────────────────────────────────

@pytest.mark.parametrize("x, y, cid, centre", [
    (6.12, 3.71, "main:12:7", (6.25, 3.75)),
    (-0.01, -0.5, "main:-1:-1", (-0.25, -0.25)),
    (-1.2, 0.0, "main:-3:0", (-1.25, 0.25)),
])
def test_a_cell_and_its_centre_round_trip(x, y, cid, centre):
    assert P.cell_of(FLOOR, x, y) == cid
    assert P.cell_centre(cid) == (FLOOR,) + centre
    assert P.cell_of(FLOOR, *P.cell_centre(cid)[1:]) == cid


def test_a_floor_id_with_a_colon_survives_the_round_trip():
    cid = P.cell_of("house:upper", 1.3, 2.2)
    assert cid == "house:upper:2:4" and P.cell_centre(cid) == ("house:upper", 1.25, 2.25)


def test_the_raster_marks_the_line_between_samples_up_to_1_m_apart_and_not_beyond():
    near = P.raster_add(set(), [(0.125, 0.125), (1.125, 0.125)])
    far = P.raster_add(set(), [(0.125, 0.125), (1.225, 0.125)])
    assert {(i, 0) for i in range(5)} <= near, "1 m apart: driven, every cell between marked"
    assert (2, 0) not in far and (4, 0) in far and (0, 0) in far, "1.1 m apart: only the two ends"


def test_the_raster_is_the_track_widened_by_the_robots_half_width():
    on = P.raster_add(set(), [(0.0, 0.375 - 0.169), (1.0, 0.375 - 0.169)])
    off = P.raster_add(set(), [(0.0, 0.375 - 0.171), (1.0, 0.375 - 0.171)])
    assert (3, 1) in on and (3, 1) not in off, "a raster cell is reached when its centre was under the robot"
    assert (3, 0) in on and (3, 0) in off


def test_raster_add_returns_a_new_set_and_keeps_the_old_cells():
    old = {(40, 40)}
    new = P.raster_add(old, [(0.1, 0.1)])
    assert old == {(40, 40)} and (40, 40) in new and (0, 0) in new


# ── eligibility ──────────────────────────────────────────────────────────────

def test_a_cell_the_robot_never_reached_is_not_eligible():
    reached, _c = _world()
    assert P.eligible("main:30:30", reached, ROOMS, DOCK, []) == "unreached"


def test_the_wall_proxy_wants_three_quarters_of_the_floor_round_the_cell_reached():
    cid = "main:4:2"                      # centre (2.25, 1.25), well inside the Kitchen
    _f, cx, cy = P.cell_centre(cid)
    ring = P._near_raster(cx, cy, P.WALL_CLEAR_M)
    assert len(ring) == 12
    others = [c for c in sorted(ring) if c != P._raster_ix(cx, cy)]
    full = {(i, j) for i in range(0, 32) for j in range(0, 12)}
    assert P.eligible(cid, full - set(others[:3]), ROOMS, DOCK, []) is None,         "9 of 12 reached: the robot has been round it"
    assert P.eligible(cid, full - set(others[:4]), ROOMS, DOCK, []) == "unreached",         "8 of 12: a wall or furniture is that close"


def test_a_cell_across_a_room_boundary_is_not_eligible():
    rooms = {"Kitchen": poly(0, 0, 4.25, 3), "Hall": poly(4.25, 0, 8, 3), "Office": poly(0, 3, 5, 6)}
    reached, _c = _world(rooms)
    assert P.eligible("main:8:2", reached, rooms, DOCK, []) == "straddles"     # 4.0-4.5 across 4.25
    assert P.eligible("main:9:2", reached, rooms, DOCK, []) is None


def test_no_pause_within_1_5_m_of_the_dock_and_none_at_all_without_a_dock():
    reached, _c = _world()
    cid = "main:3:8"                       # centre (1.75, 4.25)
    assert P.eligible(cid, reached, ROOMS, (1.75 + 1.49, 4.25), []) == "dock"
    assert P.eligible(cid, reached, ROOMS, (1.75 + 1.5, 4.25), []) is None
    assert P.eligible(cid, reached, ROOMS, None, []) == "dock"


def test_no_pause_within_0_6_m_of_a_drawn_stair():
    reached, _c = _world()
    stair = [[5.0, 1.0], [6.0, 1.0], [6.0, 1.5], [5.0, 1.5]]
    assert P.eligible("main:10:3", reached, ROOMS, DOCK, [stair]) == "stair"         # (5.25, 1.75): 0.25 m
    assert P.eligible("main:10:4", reached, ROOMS, DOCK, [stair]) is None            # (5.25, 2.25): 0.75 m
    assert P.eligible("main:10:3", reached, ROOMS, DOCK, []) is None


def test_the_reasons_come_in_their_order():
    rooms = {"Kitchen": poly(0, 0, 4.25, 3), "Hall": poly(4.25, 0, 8, 3)}
    reached, _c = _world(rooms)
    near_dock = (4.25, 1.25)
    assert P.eligible("main:8:2", reached, rooms, near_dock, []) == "straddles"
    assert P.eligible("main:30:2", reached, rooms, near_dock, []) == "unreached"


def test_candidates_are_the_eligible_cells_sorted_with_their_rooms():
    reached, cands = _world()
    assert [c["id"] for c in cands] == sorted(c["id"] for c in cands)
    assert cands and all(P.eligible(c["id"], reached, ROOMS, DOCK, []) is None for c in cands)
    assert {c["room"] for c in cands} == {"Kitchen", "Hall", "Office", ""}, "x 5-8, y 3-6 is in no room"
    every = {f"main:{i // 2}:{j // 2}" for i, j in reached}
    assert {c["id"] for c in cands} == {cid for cid in every if P.eligible(cid, reached, ROOMS, DOCK, []) is None}


def test_a_cell_in_no_room_is_a_candidate_with_no_room():
    rooms = {"Kitchen": poly(0, 0, 4, 3)}
    reached, cands = _world(rooms)
    assert any(c["room"] == "" for c in cands)


def test_room_areas_count_the_reached_floor_in_each_room():
    reached = P.raster_add(set(), lawnmower(0.2, 0.2, 3.8, 2.8))
    areas = P.room_areas(reached, ROOMS, FLOOR)
    assert set(areas) == {"Kitchen"} and 10.0 < areas["Kitchen"] <= 12.0


# ── the survey ───────────────────────────────────────────────────────────────

def test_the_survey_is_about_one_cell_per_5_m2_and_at_least_two_a_room():
    reached, cands = _world()
    areas = P.room_areas(reached, ROOMS, FLOOR)
    sv = P.extend_survey([], cands, [], areas, "bo_1")
    per = {r: sum(1 for c in sv if c["room"] == r) for r in areas}
    assert per == {r: max(2, round(a / 5.0)) for r, a in areas.items()}, (per, areas)
    assert [c["seq"] for c in sv] == list(range(1, len(sv) + 1)) and {c["made"] for c in sv} == {"bo_1"}
    assert len({c["id"] for c in sv}) == len(sv)
    assert P.extend_survey([], cands, [], areas, "bo_1") == sv, "the same inputs, the same survey"


def test_a_room_with_little_reached_floor_still_gets_two_and_a_small_one_what_fits():
    reached, cands = _world()
    one = [c for c in cands if c["room"] != "Office"] + [next(c for c in cands if c["room"] == "Office")]
    sv = P.extend_survey([], one, [], {"Kitchen": 1.0, "Hall": 1.0, "Office": 30.0}, "bo_1")
    assert sum(1 for c in sv if c["room"] == "Kitchen") == 2
    assert sum(1 for c in sv if c["room"] == "Office") == 1, "capped by its candidates"


def test_the_first_cell_of_a_room_is_nearest_its_middle_and_the_next_ones_spread_out():
    reached, cands = _world()
    kitchen = [c for c in cands if c["room"] == "Kitchen"]
    mx, my = statistics.fmean(c["x_m"] for c in kitchen), statistics.fmean(c["y_m"] for c in kitchen)
    sv = P.extend_survey([], kitchen, [], {"Kitchen": 12.0}, "bo_1")
    first = sv[0]
    assert math.hypot(first["x_m"] - mx, first["y_m"] - my) == min(
        math.hypot(c["x_m"] - mx, c["y_m"] - my) for c in kitchen)
    second = sv[1]
    assert math.hypot(second["x_m"] - first["x_m"], second["y_m"] - first["y_m"]) == max(
        math.hypot(c["x_m"] - first["x_m"], c["y_m"] - first["y_m"]) for c in kitchen)


def test_the_survey_is_only_ever_appended_to():
    small = P.raster_add(set(), lawnmower(0.2, 0.2, 3.8, 5.8))
    c1 = P.candidates(FLOOR, small, ROOMS, DOCK, [])
    s1 = P.extend_survey([], c1, [], P.room_areas(small, ROOMS, FLOOR), "bo_1")
    grown = P.raster_add(small, lawnmower(0.2, 0.2, 7.8, 5.8))
    c2 = P.candidates(FLOOR, grown, ROOMS, DOCK, [])
    s2 = P.extend_survey(s1, c2, [], P.room_areas(grown, ROOMS, FLOOR), "bo_2")
    assert s2[:len(s1)] == s1, "every old cell keeps its id, place and seq"
    assert len(s2) > len(s1) and {c["made"] for c in s2[len(s1):]} == {"bo_2"}
    assert [c["seq"] for c in s2] == list(range(1, len(s2) + 1))
    shrunk = P.extend_survey(s2, c1, [], {}, "bo_3")
    assert shrunk[:len(s2)] == s2, "a smaller raster never removes a cell"


def test_no_survey_cell_within_1_m_of_another_record():
    reached, cands = _world()
    areas = P.room_areas(reached, ROOMS, FLOOR)
    others = [(c["x_m"], c["y_m"]) for c in cands[::7]]
    sv = P.extend_survey([], cands, others, areas, "bo_1")
    assert sv and all(math.hypot(c["x_m"] - ox, c["y_m"] - oy) >= P.PROBE_CLEAR_M for c in sv for ox, oy in others)


# ── the probe value ──────────────────────────────────────────────────────────

def _ctx(**kw):
    base = {"floor_id": FLOOR, "rooms_flat": ROOMS, "room_rw": {}, "overlap": {}, "stairs": [],
            "records_xy": [], "visits": {}, "utc_offset_s": 0.0}
    base.update(kw)
    return base


MID = {"id": "main:4:2", "x_m": 2.25, "y_m": 1.25, "room": "Kitchen"}      # 1.25 m from the Kitchen's edge


def test_each_value_term_is_0_to_1_and_they_add_up():
    far = [[9.0, 9.0]]
    base = P.value(MID, _ctx(records_xy=far, room_rw={"Kitchen": [500, 0]}))
    assert base == pytest.approx(P._beta_width(500, 0) + 1.0, abs=1e-3), "only gap at 1 (and a sliver of doubt)"
    assert P._beta_width(0, 0) == pytest.approx(0.95, abs=0.01) and P._beta_width(3, 3) < P._beta_width(0, 0)
    assert P._beta_width(0, 0) <= 1.0 and P._beta_width(10_000, 10_000) < 0.05
    near = P.value(MID, _ctx(records_xy=[[2.25, 1.75]], room_rw={"Kitchen": [500, 0]}))
    assert near - P._beta_width(500, 0) == pytest.approx(0.5, abs=1e-3), "gap: half of 1 m"
    stair = P.value(MID, _ctx(records_xy=far, room_rw={"Kitchen": [500, 0]},
                              stairs=[[[4.5, 1.0], [5.0, 1.0], [5.0, 1.5], [4.5, 1.5]]]))
    assert stair - base == pytest.approx(1.0), "floor need: within 3 m of a stair"
    over = P.value(MID, _ctx(records_xy=far, room_rw={"Kitchen": [500, 0]}, overlap={"Kitchen": 0.5}))
    assert over - base == pytest.approx(1.0), "floor need: half the room under another floor's"
    edge = {"id": "main:1:1", "x_m": 0.75, "y_m": 0.75, "room": "Kitchen"}
    assert P.value(edge, _ctx(records_xy=far, room_rw={"Kitchen": [500, 0]})) - base == pytest.approx(1.0)


def test_heading_and_time_need_count_only_once_visited():
    far = [[9.0, 9.0]]
    rw = {"Kitchen": [500, 0]}
    base = P.value(MID, _ctx(records_xy=far, room_rw=rw))
    one = {"main:4:2": [{"a": 10.0, "ts": NOW, "kind": "pause", "hour": 9}]}
    assert P.value(MID, _ctx(records_xy=far, room_rw=rw, visits=one)) - base == pytest.approx(2.0)
    two = {"main:4:2": [{"a": 10.0, "ts": NOW, "kind": "pause", "hour": 9},
                        {"a": 190.0, "ts": NOW, "kind": "pause", "hour": 20}]}
    assert P.value(MID, _ctx(records_xy=far, room_rw=rw, visits=two)) == pytest.approx(base)
    by_ts = {"main:4:2": [{"a": 10.0, "ts": 0.0, "kind": "pause"}, {"a": 20.0, "ts": 13 * 3600.0, "kind": "pause"}]}
    assert P.value(MID, _ctx(records_xy=far, room_rw=rw, visits=by_ts)) - base == pytest.approx(1.0), \
        "one heading bin, two parts of the day (from ts and the offset)"
    still = {"main:4:2": [{"a": 10.0, "ts": NOW, "kind": "still"}]}
    assert P.value(MID, _ctx(records_xy=far, room_rw=rw, visits=still)) == pytest.approx(base), \
        "a still or dock reading is no visit"


def test_a_cell_in_no_room_has_no_room_or_edge_term():
    cell = {"id": "main:30:30", "x_m": 15.25, "y_m": 15.25, "room": ""}
    assert P.value(cell, _ctx()) == pytest.approx(1.0), "only the gap"


# ── the budget ───────────────────────────────────────────────────────────────

def test_the_first_pause_waits_for_350_s_of_cleaning():
    assert P.budget_ok(0, 350.0) and not P.budget_ok(0, 349.0)
    assert P.budget_ok(105.0, 700.0) and not P.budget_ok(105.1, 700.0)
    assert (P.PAUSE_S, P.RESUME_ALLOW_S, P.BUDGET_SHARE) == (90.0, 15.0, 0.30)


@pytest.mark.parametrize("seed", range(40))
def test_pauses_made_by_the_rule_never_pass_30_percent_of_the_cleaning_time(seed):
    """Random cleans: lengths, Pause taking up to 15 s to show, Resume up to 15 s,
    Skips and early ends. The engine resumes PAUSE_S after Pause was sent, so a
    pause (Pause sent to Cleaning seen) lasts at most PAUSE_S + RESUME_ALLOW_S."""
    rng = random.Random(seed)
    for _clean in range(50):
        length = rng.uniform(60, 5400)
        cleaning = pauses = t = 0.0
        while t < length:
            if P.budget_ok(pauses, cleaning) and rng.random() < 0.2:
                listen = P.PAUSE_S if rng.random() > 0.2 else rng.uniform(0, P.PAUSE_S)       # a Skip
                took = listen + rng.uniform(0, P.RESUME_ALLOW_S)
                if t + took > length and rng.random() < 0.5:                                  # the clean ends
                    took = rng.uniform(0, took)
                pauses += took
                t += took
            else:
                dt = rng.uniform(0.5, 30)
                cleaning += dt
                t += dt
            assert pauses <= P.BUDGET_SHARE * cleaning + 1e-9, (seed, pauses, cleaning)


def test_planned_and_the_forecast():
    assert P.planned(None) == 0
    assert P.planned(1050.0) == 3 and P.planned(10_000.0) == 28
    assert P.planned(349.0) == 0
    assert P.forecast_s([900.0, 1200.0, 600.0, 3000.0], 50.0) == 1200.0, "the median of the last 3"
    assert P.forecast_s([], 30.0) == pytest.approx(1200.0), "30 m² at 1.5 m² a minute"
    assert P.forecast_s([], None) is None and P.forecast_s([], 0) is None


# ── the pick ─────────────────────────────────────────────────────────────────

def _cell(x, y, room="Kitchen", a=None):
    return {"id": P.cell_of(FLOOR, x, y), "x_m": P.cell_centre(P.cell_of(FLOOR, x, y))[1],
            "y_m": P.cell_centre(P.cell_of(FLOOR, x, y))[2], "room": room, "a": a}


def _st(**kw):
    base = {"scope": "rooms", "now": NOW, "cleaning_s": 600.0, "forecast_s": None, "pauses": [], "recent": [],
            "survey": [], "visits": {}, "reference": {}, "area": [], "ctx": _ctx()}
    base.update(kw)
    return base


def _visit(a=0.0, ts=NOW - DAY):
    return {"rec": "bp_x", "ts": ts, "a": a, "stream": "survey", "kind": "pause"}


S1, S2, PR = _cell(1.25, 1.25), _cell(6.25, 1.25, "Hall"), _cell(3.25, 4.25, "Office")


def test_no_cell_no_pause():
    assert P.pick(None, _st()) == {"stream": None, "why": "no_cell"}


def test_pauses_in_one_outing_are_2_m_apart():
    st = _st(survey=[S1, S2], area=[S1, S2], pauses=[{"x_m": 4.5, "y_m": 1.25, "stream": "probe", "new": True}])
    assert P.pick(S1, st).get("why") != "apart"                              # 3.25 m
    assert P.pick(S2, st) == {"stream": None, "why": "apart"}                 # 1.75 m


@pytest.mark.parametrize("level", [None, "off", "light", "medium", "heavy"])
@pytest.mark.parametrize("scope", ["rooms", "house"])
def test_no_fixed_number_of_pauses_on_any_setting(scope, level):
    """Twenty made already, all far away: the next is still picked. Only the 30 % budget (budget_ok) and the 2 m between
    pauses say no (the owner, 2026-12-14)."""
    far = [{"x_m": 100.0 + 10 * i, "y_m": 0.0, "stream": "probe", "new": True} for i in range(20)]
    assert P.pick(S1, _st(scope=scope, level=level, survey=[S1], area=[S1], pauses=far)).get("stream") == "survey"


def test_the_30_percent_is_reached_on_a_101_minute_clean():
    """The limits worked together, not each alone: pauses taken whenever the budget allows reach what `planned` says and
    fill the 30 %, to within one pause. (A fixed 3 sat on top of the budget and this clean got 4.5 %.)"""
    made, cleaning = 0, 6060.0
    for minute in range(102):
        while P.budget_ok(made * (P.PAUSE_S + P.RESUME_ALLOW_S), minute * 60.0):
            made += 1
    assert made == P.planned(cleaning) == 17
    assert 0.30 - (P.PAUSE_S + P.RESUME_ALLOW_S) / cleaning <= made * (P.PAUSE_S + P.RESUME_ALLOW_S) / cleaning <= 0.30


@pytest.mark.parametrize("level", ["light", "medium", "heavy"])
@pytest.mark.parametrize("made", [0, 1, 2, 3, 4])
def test_a_setting_that_adds_points_holds_no_spot_back_for_the_scores(made, level):
    """The owner, 2026-12-16: "why is there only 1 point". Every stop becomes a point there, so none waits a turn, and
    the floor within 1 m of a survey cell can be stopped in like any other."""
    far = [{"x_m": 100.0 + 10 * i, "y_m": 0.0, "stream": "probe", "new": True} for i in range(made)]
    beside = _cell(1.75, 1.25)                                # 0.5 m from S1
    st = _st(level=level, survey=[S1], area=[S1, PR, beside], pauses=far,
             values={S1["id"]: 1.0, PR["id"]: 1.0, beside["id"]: 1.0})
    assert P.pick(S1, st)["stream"] == "survey" and P.pick(PR, st)["stream"] == "probe"
    assert P.pick(beside, st)["stream"] == "probe"
    off = {**st, "level": "off"}
    assert P.pick(beside, off)["why"] == "spent", "Off adds no points: the scores keep their floor"


def test_slot_one_is_a_survey_cell():
    st = _st(survey=[S1], area=[S1, PR])
    assert P.pick(S1, st)["stream"] == "survey"
    assert P.pick(PR, st) == {"stream": None, "why": "wait_survey"}


def test_slot_one_takes_a_probe_when_the_area_has_no_survey_cell_left():
    assert P.pick(PR, _st(area=[PR]))["stream"] == "probe"


def test_slot_one_takes_anything_once_70_percent_of_the_forecast_is_gone():
    assert P.pick(PR, _st(survey=[S1], area=[S1, PR], forecast_s=1000.0, cleaning_s=699.0))["why"] == "wait_survey"
    assert P.pick(PR, _st(survey=[S1], area=[S1, PR], forecast_s=1000.0, cleaning_s=700.0))["stream"] == "probe"


def test_the_reference_cell_every_14_days():
    ref = _cell(6.25, 2.25, "Hall")
    assert P.pick(ref, _st(reference={"cell": ref["id"], "last": None}, area=[ref, S1], survey=[S1]))["stream"]         == "reference", "never visited: due, and slot 1 takes it"
    made = [{"x_m": 99.0, "y_m": 99.0, "stream": "survey", "new": True}]
    seen = {ref["id"]: [_visit(0.0, NOW - 14 * DAY)]}
    st = _st(reference={"cell": ref["id"], "last": NOW - 14 * DAY}, area=[ref, S1], survey=[S1], visits=seen,
             pauses=made, values={ref["id"]: 2.0, S1["id"]: 1.0})
    assert P.pick(ref, st)["stream"] == "reference", "14 days on: due again"
    st13 = {**st, "reference": {"cell": ref["id"], "last": NOW - 13 * DAY}}
    assert P.pick(ref, st13) == {"stream": None, "why": "spent"}, "13 days: an ordinary visited cell"


def test_a_survey_cell_takes_three_visits_each_from_a_new_heading():
    new = [{"x_m": 99.0, "y_m": 99.0, "stream": "probe", "new": True}, {"x_m": 199.0, "y_m": 9.0,
                                                                        "stream": "probe", "new": True}]
    one = {S1["id"]: [_visit(10.0)]}
    st = _st(survey=[S1], area=[S1], visits=one, pauses=new)
    assert P.pick({**S1, "a": 80.0}, st) == {"stream": None, "why": "spent"}, "70° round: the same heading"
    assert P.pick({**S1, "a": 100.0}, st)["stream"] == "survey"
    assert P.pick({**S1, "a": None}, st)["why"] == "spent", "a later visit needs a known heading"
    three = {S1["id"]: [_visit(0.0), _visit(120.0), _visit(240.0)]}
    assert P.pick({**S1, "a": 60.0}, _st(survey=[S1], area=[S1], visits=three, pauses=new))["why"] == "spent"


def test_a_probe_cell_is_never_within_1_m_of_a_survey_cell_and_revisits_need_a_new_heading():
    near = _cell(2.25, 1.25)                                  # 1.0 m from S1 exactly: allowed
    nearer = _cell(1.75, 1.25)                                # 0.5 m
    st = _st(survey=[S1], area=[near, nearer], pauses=[{"x_m": 99, "y_m": 9, "stream": "survey", "new": True}])
    assert P.pick(nearer, st)["why"] == "spent"
    assert P.pick(near, st)["stream"] == "probe"
    seen = {PR["id"]: [_visit(0.0)]}
    st2 = _st(area=[PR], visits=seen, pauses=[{"x_m": 99, "y_m": 9, "stream": "survey", "new": True}])
    assert P.pick({**PR, "a": 45.0}, st2)["why"] == "spent"
    assert P.pick({**PR, "a": 135.0}, st2)["stream"] == "revisit"


def test_a_different_spot_every_time_except_revisits_and_the_reference():
    recent = [[PR["x_m"] + 0.7, PR["y_m"]]]
    assert P.pick(PR, _st(area=[PR], recent=recent)) == {"stream": None, "why": "recent"}
    assert P.pick(PR, _st(area=[PR], recent=[[PR["x_m"] + 0.75, PR["y_m"]]]))["stream"] == "probe"
    seen = {PR["id"]: [_visit(0.0)]}
    newp = [{"x_m": 99, "y_m": 9, "stream": "survey", "new": True}]
    assert P.pick({**PR, "a": 135.0}, _st(area=[PR], recent=recent, visits=seen, pauses=newp))["stream"] == "revisit"
    ref = {"cell": PR["id"], "last": None}
    assert P.pick(PR, _st(area=[PR], recent=recent, reference=ref))["stream"] == "reference"


def test_each_outing_pauses_at_a_never_visited_cell_first_where_its_area_has_one():
    revisit = {PR["id"]: [_visit(0.0)]}
    st = _st(area=[PR, S2], survey=[S2], visits=revisit,
             pauses=[{"x_m": 99, "y_m": 9, "stream": "survey", "new": False}])
    assert P.pick({**PR, "a": 135.0}, st) == {"stream": None, "why": "not_new"}
    st_new = {**st, "pauses": [{"x_m": 99, "y_m": 9, "stream": "survey", "new": True}]}
    assert P.pick({**PR, "a": 135.0}, st_new)["stream"] == "revisit"
    all_seen = {**revisit, S2["id"]: [_visit(0.0), _visit(120.0), _visit(240.0)]}
    assert P.pick({**PR, "a": 135.0}, {**st, "visits": all_seen})["stream"] == "revisit", \
        "nothing new left in the area: a visited cell will do"


def test_later_slots_alternate_survey_and_probe():
    p1 = [{"x_m": 99, "y_m": 9, "stream": "survey", "new": True}]
    st = _st(survey=[S1], area=[S1, PR], pauses=p1, values={S1["id"]: 1.0, PR["id"]: 1.0})
    assert P.pick(S1, st) == {"stream": None, "why": "wait_turn"}, "slot 2 is a probe's"
    assert P.pick(PR, st)["stream"] == "probe"
    p2 = p1 + [{"x_m": 199, "y_m": 9, "stream": "probe", "new": True}]
    st3 = {**st, "pauses": p2}
    assert P.pick(PR, st3) == {"stream": None, "why": "wait_turn"}, "slot 3 is a survey cell's"
    assert P.pick(S1, st3)["stream"] == "survey"
    assert P.pick(S1, {**st, "area": [S1]})["stream"] == "survey", "no probe left: the survey cell will do"


def test_later_slots_take_the_top_third_by_value():
    cells = [_cell(0.25 + 0.5 * i, 4.75, "Office") for i in range(9)]
    vals = {c["id"]: float(i) for i, c in enumerate(cells)}
    st = _st(area=cells, values=vals, pauses=[{"x_m": 99, "y_m": 9, "stream": "survey", "new": True}])
    assert [P.pick(c, st).get("stream") for c in cells] == [None] * 6 + ["probe"] * 3
    assert P.pick(cells[0], st)["why"] == "low_value"
    assert P.pick(cells[8], st)["value"] == 8.0


def test_with_nothing_new_left_the_farthest_from_earlier_pauses_go_first():
    cells = [_cell(0.25 + 0.5 * i, 4.75, "Office") for i in range(9)]
    seen = {c["id"]: [_visit(0.0)] for c in cells}
    vals = {c["id"]: 9.0 - i for i, c in enumerate(cells)}          # value would favour the left
    st = _st(area=cells, values=vals, visits=seen, pauses=[{"x_m": -2.0, "y_m": 4.75, "stream": "survey",
                                                            "new": True}])
    got = [P.pick({**c, "a": 135.0}, st).get("stream") for c in cells]
    assert got == [None] * 6 + ["revisit"] * 3


def test_every_why_word_is_in_the_closed_list():
    assert set(P.WHY) == {"no_cell", "apart", "spent", "recent", "not_new", "wait_survey", "wait_turn",
                          "low_value"}
    assert P.STREAMS == ("survey", "probe", "revisit", "reference")


# ── stairs, floors and the reference ─────────────────────────────────────────

def test_stairs_to_another_floor_count_and_steps_within_the_floor_do_not():
    pieces = {"a": {"floor_id": "main", "x_m": 1.0, "y_m": 1.0, "rotation": 0,
                    "recipe": {"kind": "stairs", "width_m": 1.0, "depth_m": 2.0, "params": {"to_floor": "upper"}}},
              "b": {"floor_id": "main", "x_m": 5.0, "y_m": 1.0, "rotation": 0,
                    "recipe": {"kind": "stairs", "width_m": 1.0, "depth_m": 0.5, "params": {"to_floor": "main"}}},
              "c": {"floor_id": "upper", "x_m": 1.0, "y_m": 1.0, "recipe": {"kind": "stairs", "params": {}}},
              "d": {"floor_id": "main", "x_m": 1.0, "y_m": 1.0, "recipe": {"kind": "sofa"}}}
    assert P.stairs_of(pieces, "main") == [subzones.piece_footprint(pieces["a"])]
    assert P.stairs_of(list(pieces.values()), "main") == [subzones.piece_footprint(pieces["a"])]


def test_overlap_is_the_share_of_a_room_under_another_floors_rooms():
    rooms = {**ROOMS, "Study": poly(0, 0, 2, 3, "upper"), "Yard": poly(0, 0, 8, 6, "__outside__")}
    ov = P.overlap(rooms, FLOOR)
    assert ov["Kitchen"] == pytest.approx(0.5, abs=0.05) and ov["Hall"] == 0.0 and ov["Office"] == 0.0


def test_the_reference_cell_is_the_eligible_cell_nearest_a_stair():
    reached, _c = _world()
    stair = [[5.0, 1.0], [6.0, 1.0], [6.0, 1.5], [5.0, 1.5]]
    cands = P.candidates(FLOOR, reached, ROOMS, DOCK, [stair])
    ref = P.reference_cell(cands, [stair])
    d = {c["id"]: P._stair_dist([stair], c["x_m"], c["y_m"]) for c in cands}
    assert ref is not None and d[ref] == min(d.values()) and d[ref] >= P.STAIR_CLEAR_M
    assert P.reference_cell(cands, []) is None


def test_recent_xy_is_the_last_three_outings_pauses():
    outs = [{"pauses": [[float(i), 0.0]]} for i in range(5)]
    assert P.recent_xy(outs) == [[2.0, 0.0], [3.0, 0.0], [4.0, 0.0]]


def test_the_plan_reads_no_clock_and_does_no_io():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(P))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"time", "monotonic", "now", "open", "hass", "async_add_executor_job", "datetime"}
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
        n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert mods <= {"__future__", "math", "statistics", "typing", "subzones", "vacuum_run", "vacuum_use"}


# ── the owner's real P10 (skipped without PADSPAN_P10_DATA) ──────────────────

@pytest.fixture(scope="module")
def real():
    d = p10()
    reached: set = set()
    for track in p10_centre_tracks(d):
        reached = P.raster_add(reached, track)
    d.reached = reached
    d.cands = P.candidates(d.floor_id, reached, d.rooms, d.dock, [])
    d.areas = P.room_areas(reached, d.rooms, d.floor_id)
    d.survey = P.extend_survey([], d.cands, [], d.areas, "bo_p10")
    return d


def test_the_fit_carries_the_p10s_map_onto_the_plan(real):
    d = real
    assert d.dock == pytest.approx((7.12, -6.27))
    for r in d.fit["rooms"]:
        for (xm, ym), (px, py) in zip(r["polygon_robot_mm"], r["polygon_padspan_m"]):
            assert d.to_m(xm, ym) == pytest.approx((px, py), abs=0.002), r["name"]
    for stop in d.tour:
        assert d.to_m(stop["x"], stop["y"]) == pytest.approx(tuple(stop["true_m"]), abs=0.006)
        assert subzones.room_at(d.rooms, d.floor_id, *stop["true_m"]) == stop["room"], \
            "the tour's own room for each stop is the plan's room at the fitted spot"


def test_on_the_p10s_floor_the_survey_is_about_one_cell_per_5_m2(real):
    d = real
    reached_m2 = len(d.reached) * P.RASTER_M ** 2
    assert 100 < reached_m2 < 140, "the robot's own 118.6 m² of floor, as its centre covers it"
    sv = d.survey
    assert 20 <= len(sv) <= 40, len(sv)
    free = {r: sum(1 for c in d.cands if c["room"] == r) for r in d.areas}
    for room, area in d.areas.items():
        got = sum(1 for c in sv if c["room"] == room)
        assert got == min(max(2, round(area / 5.0)), free[room]), (room, area, got)
    assert not any(c["room"] in ("Garage", "Upper Deck") for c in sv), "the robot never went there"
    assert all(math.hypot(c["x_m"] - d.dock[0], c["y_m"] - d.dock[1]) >= P.DOCK_CLEAR_M for c in d.cands)
    assert P.extend_survey([], d.cands, [], d.areas, "bo_p10") == sv


def test_on_the_p10s_floor_every_eligible_cell_is_floor_the_robot_mapped(real):
    """The wall proxy, against the robot's own map: every candidate's centre is
    floor the robot reached, and the survey keeps clear of walls, furniture and
    the outside (the 0.25 m raster cannot see an obstacle thinner than itself,
    so a few sit closer than WALL_CLEAR_M)."""
    d = real
    blocked = [d.to_m(*d.cell_mm(r, c)) for r in range(d.rows) for c in range(d.cols)
               if d.grid[r * d.cols + c] not in (1, 4)]
    on_floor = [d.grid[r * d.cols + c] in (1, 4) for r, c in (d.to_rc(cc["x_m"], cc["y_m"]) for cc in d.cands)]
    assert sum(on_floor) >= 0.98 * len(on_floor), "an eligible cell's centre is on the robot's own floor..."
    assert all(d.grid[r * d.cols + c] != 0 for r, c in (d.to_rc(cc["x_m"], cc["y_m"]) for cc in d.cands)),         "...and never outside its map; the few on a wall pixel are walls thinner than the raster"

    def _clear(c):
        return min(math.hypot(c["x_m"] - bx, c["y_m"] - by) for bx, by in blocked
                   if abs(c["x_m"] - bx) < 1.5 and abs(c["y_m"] - by) < 1.5)

    clear = sorted(_clear(c) for c in d.survey)
    assert statistics.median(clear) >= 0.25, clear
    assert sum(1 for v in clear if v >= 0.15) >= 0.9 * len(clear), clear
    near = [c for c in d.cands if _clear(c) < 0.05]
    assert len(near) <= 0.05 * len(d.cands), "a cell centre on a wall pixel is the rare thin obstacle"


def test_the_p10s_stairs_and_the_floor_above(real):
    d = real
    if d.geometry is None or d.pieces is None:
        pytest.skip("the plan's rooms and stairs (model_get.json, house3d_get.json) are not in PADSPAN_P10_DATA")
    stairs = P.stairs_of(d.pieces, d.floor_id)
    every = [p for p in (d.pieces.values() if isinstance(d.pieces, dict) else d.pieces)
             if (p.get("recipe") or {}).get("kind") == "stairs" and p.get("floor_id") == d.floor_id]
    assert 0 < len(stairs) < len(every), "the stairs up count, the steps within the floor do not"
    cands = P.candidates(d.floor_id, d.reached, d.geometry, d.dock, stairs)
    assert len(cands) < len(P.candidates(d.floor_id, d.reached, d.geometry, d.dock, []))
    assert all(P._stair_dist(stairs, c["x_m"], c["y_m"]) >= P.STAIR_CLEAR_M for c in cands)
    ref = P.reference_cell(cands, stairs)
    assert ref is not None and ref in {c["id"] for c in cands}
    ov = P.overlap(d.geometry, d.floor_id)
    assert ov["Entry"] >= P.OVERLAP_NEED, "the Entry lies under the floor above"
    entry = next(c for c in cands if c["room"] == "Entry")
    ctx = _ctx(rooms_flat=d.geometry, overlap=ov, records_xy=[[entry["x_m"], entry["y_m"]]],
               room_rw={"Entry": [10_000, 0]})
    assert P.value(entry, ctx) >= 1.0, "floor need counts in the Entry"
