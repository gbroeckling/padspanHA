# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Beacon improvement program's scores (robot_beacon_score.py, contracts §21.2.2).

- Wilson intervals and quantiles, written out (no numpy);
- PadSpan's published answer: from 40 s, fresh inputs only (age_s), never a
  repeat poll, cut to any length;
- the raw fingerprint from 5 s and its nearest-neighbour answer, which never
  leans on a survey record or one at the same spot;
- the quality gates and the tag check;
- the scoreboard: survey cells only, each cell's most recent scorable visit,
  rooms with too few cells, the mean of the rooms, the room core, EvAAL;
- results() in the shape both builders share (beacon_results.json), and the
  empty answer byte for byte;
- the owner's dwell tour scored the same way (skipped unless PADSPAN_P10_DATA is set).
"""

from __future__ import annotations

import copy
import math
import statistics

import pytest

from custom_components.padspan_ha import robot_beacon_plan as P
from custom_components.padspan_ha import robot_beacon_score as S
from tests.robot_beacon_world import (
    DOCK, FLOOR, ROOMS, SRC, answer, fixture, key_tree, outing, p10, pause,
)

T0 = 1_796_000_000.0


# ── numbers ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("k, n, lo, hi", [
    (0, 0, 0, 100), (1, 2, 9, 91), (3, 4, 30, 95), (4, 4, 51, 100), (6, 6, 61, 100), (0, 5, 0, 43),
    (5, 6, 44, 97), (4, 6, 30, 90), (3, 3, 44, 100), (1, 3, 6, 79), (4, 5, 38, 96),     # beacon_results.json
])
def test_wilson_in_whole_percents(k, n, lo, hi):
    assert S.wilson(k, n) == (lo, hi)


def test_quantiles_are_linear_between_order_statistics():
    assert S.quantile([], 0.5) is None
    assert S.quantile([3.0], 0.9) == 3.0
    assert S.quantile([4.0, 1.0, 3.0, 2.0], 0.5) == 2.5
    assert S.quantile([1.0, 2.0, 3.0, 4.0], 0.75) == pytest.approx(3.25)
    assert S.quantile([1.0, 2.0, 3.0, 4.0], 0.0) == 1.0 and S.quantile([1.0, 2.0, 3.0, 4.0], 1.0) == 4.0


# ── PadSpan's published answer ───────────────────────────────────────────────

def _rec(rows, **kw):
    r = pause("bp_q", 2.25, 1.25, "Kitchen", **kw)
    r["polls"] = rows
    return r


def test_published_counts_only_polls_from_40_s():
    rows = [[t, 9.0, 9.0, "upper", "Office", 0.7, "knn", 1.0] for t in (4.0, 14.0, 24.0, 34.0)]
    rows += [[t, 2.0 + 0.01 * t, 1.0, FLOOR, "Kitchen", 0.7, "spatial", 1.0] for t in (44.0, 54.0, 64.0)]
    a = S.published(_rec(rows))
    assert a == {"x_m": 2.54, "y_m": 1.0, "floor_id": FLOOR, "room": "Kitchen", "n": 3}


def test_published_leaves_out_stale_inputs_by_age():
    rows = [[44.0, 2.0, 1.0, FLOOR, "Kitchen", 0.7, "spatial", 12.0],       # poll_s 10 + 2: fresh
            [54.0, 9.0, 9.0, FLOOR, "Hall", 0.7, "spatial", 12.1],           # stale
            [64.0, 2.1, 1.0, FLOOR, "Kitchen", 0.7, "spatial", None]]        # unknown age: never counted
    assert S.published(_rec(rows))["n"] == 1


def test_published_never_counts_a_repeat_of_the_poll_before():
    rows = [[44.0, 2.0, 1.0, FLOOR, "Kitchen", 0.7, "spatial", 1.0],
            [54.0, 2.004, 1.0, FLOOR, "Kitchen", 0.7, "spatial", 1.0],      # the same to 0.01 m: a repeat
            [64.0, 2.0, 1.0, FLOOR, "Kitchen", 0.7, "spatial", 1.0],
            [74.0, 3.0, 1.0, FLOOR, "Kitchen", 0.7, "spatial", 1.0]]
    assert S.published(_rec(rows))["n"] == 2


def test_published_takes_the_most_given_room_and_floor_ties_to_the_later():
    rows = [[40.0 + 5 * i, 2.0 + i, 1.0, FLOOR, room, 0.7, "spatial", 1.0]
            for i, room in enumerate(["Hall", "Kitchen", "Hall", "Kitchen"])]
    assert S.published(_rec(rows))["room"] == "Kitchen"
    assert S.published(_rec(rows[:3]))["room"] == "Hall"


def test_published_cut_short_and_before_40_s_what_padspan_said_then():
    rows = [[t, float(t), 1.0, FLOOR, "Kitchen" if t > 30 else "Hall", 0.7, "spatial", 1.0]
            for t in (4.0, 14.0, 24.0, 34.0, 44.0, 54.0, 64.0)]
    rec = _rec(rows)
    assert S.published(rec, 60)["n"] == 2
    assert S.published(rec, 45)["n"] == 1
    assert S.published(rec, 20) == {"x_m": 14.0, "y_m": 1.0, "floor_id": FLOOR, "room": "Hall", "n": 1}
    assert S.published(rec, 3) is None
    assert S.published(_rec([])) is None


def test_the_fingerprint_starts_at_5_s():
    rec = pause("bp_f", 2.25, 1.25, "Kitchen")
    rec["readings"]["rx"] = {"a": [[t, 2, -60.0 if t < 5 else -80.0, -81, -79] for t in range(90)],
                             "b": [[t, 1 + (t % 2), -70.0 - (t % 2) * 3, -74, -69] for t in range(90)]}
    fp = S.fingerprint(rec)
    assert fp["a"] == -80.0
    assert fp["b"] == pytest.approx(round((-70.0 * 42 + -73.0 * 2 * 43) / (42 + 86), 2))
    assert S.fingerprint(rec, until_s=4) == {}
    still = {"kind": "still", "readings": {"sampler": "buffer", "rx": {"a": [[0, 6, -71.5, -74, -70]]}}}
    assert S.fingerprint(still) == {"a": -71.5}


# ── the raw answer ───────────────────────────────────────────────────────────

def _fp(*vals):
    return tuple(zip(SRC, vals))


def test_the_raw_answer_is_the_nearest_fingerprints_weighted():
    q = pause("bp_q", 2.25, 1.25, "Kitchen", fp=_fp(-70, -75, -80, -85))
    a = pause("bp_a", 1.25, 1.25, "Kitchen", stream="probe", fp=_fp(-70, -75, -80, -86))       # 0.5 dB
    b = pause("bp_b", 3.25, 1.25, "Kitchen", stream="probe", fp=_fp(-71, -75, -80, -85))       # 0.5 dB
    c = pause("bp_c", 6.25, 1.25, "Hall", stream="probe", fp=_fp(-60, -65, -90, -95))          # far
    d = pause("bp_d", 7.25, 2.25, "Hall", stream="probe", fp=_fp(-61, -66, -91, -96))
    got = S.raw_answer(q, [a, b, c, d], ROOMS)
    assert got["n"] == 3 and got["floor_id"] == FLOOR
    assert 2.0 < got["x_m"] < 3.5 and got["room"] == "Kitchen"


def test_the_raw_answer_never_leans_on_a_survey_record_or_one_at_the_same_spot():
    q = pause("bp_q", 2.25, 1.25, "Kitchen", fp=_fp(-70, -75, -80, -85))
    twin = pause("bp_t", 2.25, 1.6, "Kitchen", stream="probe", fp=_fp(-70, -75, -80, -85))     # 0.35 m away
    judge = pause("bp_s", 6.25, 1.25, "Hall", stream="survey", fp=_fp(-70, -75, -80, -85))
    other = pause("bp_o", 6.25, 2.25, "Hall", stream="probe", fp=_fp(-60, -65, -70, -75))
    got = S.raw_answer(q, [twin, judge, other], ROOMS)
    assert got["n"] == 1 and (got["x_m"], got["y_m"]) == (6.25, 2.25)
    assert S.raw_answer(q, [twin, judge], ROOMS) is None


def test_the_raw_answer_needs_three_shared_receivers():
    q = pause("bp_q", 2.25, 1.25, "Kitchen", fp=_fp(-70, -75, -80, -85))
    r = pause("bp_r", 6.25, 1.25, "Hall", stream="probe", fp=_fp(-70, -75))
    assert S.raw_answer(q, [r], ROOMS) is None


def test_the_raw_answer_cut_short_reads_only_its_first_seconds():
    q = pause("bp_q", 2.25, 1.25, "Kitchen", fp=_fp(-70, -75, -80, -85))
    for src in SRC:
        q["readings"]["rx"][src] = [[t, 2, -70.0, -71, -69] if t < 30 else [t, 2, -40.0, -41, -39] for t in range(90)]
    near = pause("bp_n", 6.25, 1.25, "Hall", stream="probe", fp=_fp(-70, -70, -70, -70))
    far = pause("bp_f", 1.25, 4.25, "Office", stream="probe", fp=_fp(-40, -40, -40, -40))
    assert S.raw_answer(q, [near, far], ROOMS, until_s=20)["room"] == "Hall"
    assert S.raw_answer(q, [near, far], ROOMS, until_s=90)["x_m"] < 3.0


# ── gates and the tag ────────────────────────────────────────────────────────

def test_a_good_pause_passes_every_gate():
    assert S.gates(pause("bp_1", 2.25, 1.25, "Kitchen")) == {g: True for g in S.GATES}


@pytest.mark.parametrize("gate, change", [
    ("fresh", lambda r: r["truth"].update(positions=1)),
    ("drift", lambda r: r["truth"].update(drift_m=0.11)),
    ("drift", lambda r: r["truth"].update(spread_m=0.2)),
    ("dock", lambda r: r["truth"].update(dock_m=1.4)),
    ("frame", lambda r: r["truth"].update(frame="moved")),
    ("rx3", lambda r: r["readings"].update(rx={k: v for k, v in list(r["readings"]["rx"].items())[:2]})),
    ("rx3", lambda r: r["readings"].update(rx={k: [[t, 1, -70, -70, -70] for t in range(7)]
                                               for k in r["readings"]["rx"]})),
    ("paused", lambda r: r["robot"].update(cut="moved")),
    ("paused", lambda r: r["robot"].update(cut="landed_on_return")),
    ("paused", lambda r: r["robot"].update(settled=None)),
    ("no_error", lambda r: r["robot"].update(status1="error")),
])
def test_each_gate_fails_alone(gate, change):
    rec = pause("bp_1", 2.25, 1.25, "Kitchen")
    change(rec)
    g = S.gates(rec)
    assert not g[gate] and all(v for k, v in g.items() if k != gate)


def test_a_reading_cut_short_by_a_skip_still_stayed_paused():
    rec = pause("bp_1", 2.25, 1.25, "Kitchen")
    rec["robot"]["cut"] = "skip"
    assert S.gates(rec)["paused"]


def test_a_dock_reading_is_at_the_dock_by_design():
    rec = pause("bd_1", *DOCK, "Office", dock_m=0.0, positions=0)
    rec["kind"] = "dock"
    assert S.gates(rec) == {g: True for g in S.GATES}


def test_the_tag_check():
    rec = pause("bp_1", 2.25, 1.25, "Kitchen", outing="bo_1")
    o_ts = 1_796_000_500.0
    assert not S.tag_ok(rec, {}, {}), "pending: its outing is not written yet"
    assert S.tag_ok(rec, {"bo_1": outing("bo_1", {"bp_1": "proven"})}, {})
    # It counts as on, whatever a clean from before 2026-12-15 said of one it could not prove...
    for word in ("held", "left_out", "pending", None):
        o = {"bo_1": outing("bo_1", {"bp_1": word}, ts=o_ts)}
        assert S.tag_ok(rec, o, {}) and S.tag_ok(rec, o, {"bo_1": answer("bo_1", True, o_ts + 8 * 86400)}), word
        # ...but after it was shown to come off, or with the owner's No, only one known to be from before.
        assert not S.tag_ok(rec, o, {"bo_1": answer("bo_1", False, o_ts + 3600)}), word
        assert not S.tag_ok(rec, {"bo_1": outing("bo_1", {"bp_1": word}, came_off=True)}, {}), word
    assert S.tag_ok(rec, {"bo_1": outing("bo_1", {"bp_1": "proven"}, came_off=True)}, {})
    still = {"kind": "still", "id": "bs_1", "outing": "bo_1"}
    assert S.tag_ok(still, {"bo_1": outing("bo_1", {"bp_1": "proven"})}, {})
    assert not S.tag_ok(still, {"bo_1": outing("bo_1", {"bp_1": "proven"}, came_off=True)}, {})
    assert not S.tag_ok({"kind": "dock", "id": "bd_1", "outing": None}, {}, {}), "a night dock reading"


def test_scorable_is_every_gate_and_the_tag():
    rec = pause("bp_1", 2.25, 1.25, "Kitchen", outing="bo_1")
    outs = {"bo_1": outing("bo_1", {"bp_1": "proven"})}
    assert S.scorable(rec, outs, {})
    bad = copy.deepcopy(rec)
    bad["gates"]["frame"] = False
    assert not S.scorable(bad, outs, {}), "the record's own gates, as written"


def test_a_reading_of_an_outing_whose_frame_was_not_ok_is_never_scored():
    """The owner, 2026-11-30: readings count only with the map check passed. A still logged before a mapping run's
    frame was settled says frame ok itself; its outing, written at the end, says moved: not scored."""
    for kind in ("pause", "still"):
        rec = pause("bp_1", 2.25, 1.25, "Kitchen", outing="bo_1")
        rec["kind"] = kind
        rec["gates"] = S.gates(rec)
        assert rec["gates"]["frame"] is True
        assert S.scorable(rec, {"bo_1": outing("bo_1", {"bp_1": "proven"})}, {}), kind
        for frame in ("moved", None):
            outs = {"bo_1": outing("bo_1", {"bp_1": "proven"}, frame=frame)}
            assert not S.scorable(rec, outs, {}), (kind, frame)


def test_split_sorts_readings_outings_and_the_latest_answer():
    recs = [pause("bp_1", 2.25, 1.25, "Kitchen"), outing("bo_1", {}), answer("bo_1", True, 10.0),
            answer("bo_1", False, 20.0), {"kind": "other"}]
    data, outs, ans = S.split(recs)
    assert [r["id"] for r in data] == ["bp_1"] and list(outs) == ["bo_1"] and ans["bo_1"]["on"] is False


# ── the scoreboard and the results ───────────────────────────────────────────

SURVEY = [{"id": c["id"], "x_m": c["x_m"], "y_m": c["y_m"], "room": c["room"], "seq": c["seq"], "made": "bo_0"}
          for c in fixture("beacon_results.json")["cells"]]


def _scripted():
    """beacon_results.json's survey, scored: Kitchen 3 of 3 right, Hall 1 of 3
    (one wrong room, one wrong floor), Office one visit left out and one cell
    never visited; probes for the raw answer; three dock readings."""
    plan = {  # cell: (error, answer room, answer floor, tag, edge_m)
        "main:2:2": (0.6, "Kitchen", FLOOR, "proven", 0.8),
        "main:5:1": (1.1, "Kitchen", FLOOR, "proven", 0.8),
        "main:6:4": (1.4, "Kitchen", FLOOR, "proven", 0.8),
        "main:10:2": (2.3, "Kitchen", FLOOR, "proven", 0.8),
        "main:13:1": (0.9, "Hall", FLOOR, "proven", 0.8),
        "main:12:4": (3.0, "Hall", "upper", "proven", 0.2),
        "main:3:8": (0.5, "Office", FLOOR, "left_out", 0.8),
    }
    recs, tags = [], {}
    for i, c in enumerate(SURVEY):
        if c["id"] not in plan:
            continue
        err, room, floor, tag, edge = plan[c["id"]]
        rid = f"bp_{i:08x}"
        recs.append(pause(rid, c["x_m"], c["y_m"], c["room"], cell=c["id"], ts=T0 + 100 * i, edge_m=edge,
                          answer=(c["x_m"] + err, c["y_m"], room, floor)))
        tags[rid] = tag
    old = pause("bp_old00001", 1.25, 1.25, "Kitchen", cell="main:2:2", ts=T0 - 1000,
                answer=(4.0, 1.25, "Hall"))                                  # an older, wrong visit
    tags["bp_old00001"] = "proven"
    probes = [pause(f"bp_p{i:07x}", x, y, room, stream="probe", ts=T0 + 2000 + i)
              for i, (x, y, room) in enumerate([(0.75, 0.75, "Kitchen"), (3.25, 0.75, "Kitchen"),
                                                (5.75, 2.25, "Hall"), (7.25, 0.75, "Hall"),
                                                (1.25, 3.75, "Office"), (4.25, 5.25, "Office")])]
    for p in probes:
        tags[p["id"]] = "proven"
    docks = []
    for i, (room, shift) in enumerate([("Office", 0.0), ("Kitchen", 0.6), ("Kitchen", 1.2)]):
        d = pause(f"bd_{i:08x}", *DOCK, "Office", ts=T0 + 5000 + i, dock_m=0.0, answer=(DOCK[0], DOCK[1], room),
                  fp=tuple((s, -60.0 - 3 * j + shift) for j, s in enumerate(SRC)))
        d["kind"] = "dock"
        d["outing"] = None
        d["robot"]["status1"] = "docked"
        d["gates"] = S.gates(d)
        docks.append(d)
    recs = recs + [old] + probes + docks
    lost = {k for k, w in tags.items() if w == "left_out"}                        # its clean lost the tag before it
    for r in recs:
        if r["id"] in lost:
            r["outing"] = "bo_00000002"
    outs = {"bo_00000001": outing("bo_00000001", {k: w for k, w in tags.items() if k not in lost}),
            "bo_00000002": outing("bo_00000002", {k: tags[k] for k in lost}, came_off=True)}
    return recs, outs


def test_the_scoreboard_reads_survey_cells_only():
    recs, outs = _scripted()
    sb = S.scoreboard(recs, outs, {}, SURVEY, FLOOR, ROOMS)
    assert sb["survey"] == {"total": 8, "visited": 7, "scored": 6}
    assert sb["floor"] == {"right": 5, "n": 6, "lo": 44, "hi": 97}
    assert sb["room"] == {"right": 4, "n": 6, "lo": 30, "hi": 90, "mean_pc": 67}
    assert sb["room_core"] == {"right": 4, "n": 5, "lo": 38, "hi": 96}
    assert sb["rooms"] == [{"room": "Kitchen", "right": 3, "n": 3, "lo": 44, "hi": 100},
                           {"room": "Hall", "right": 1, "n": 3, "lo": 6, "hi": 79}]
    assert sb["few"] == ["Office"]
    assert sb["error_m"] == {"p50": 1.25, "p75": 2.07, "p90": 2.65, "p95": None, "evaal": 2.07}
    assert sb["raw_m"]["n"] == 6
    more = recs + [pause("bp_extra001", 4.75, 4.75, "Office", stream="probe", answer=(9.0, 9.0, "Hall"))]
    assert S.scoreboard(more, outs, {}, SURVEY, FLOOR, ROOMS)["room"]["n"] == 6, "a probe is never in the score"


def test_a_cells_result_is_its_most_recent_scorable_visit():
    recs, outs = _scripted()
    res = S.results(recs, outs, {}, SURVEY, FLOOR, ROOMS, DOCK)
    first = res["cells"][0]
    assert (first["id"], first["visits"], first["result"], first["err_m"]) == ("main:2:2", 2, "right", 0.6)
    newer_bad = pause("bp_new00001", 1.25, 1.25, "Kitchen", cell="main:2:2", ts=T0 + 9000)
    newer_bad["gates"]["drift"] = False
    outs["bo_00000001"]["tag"]["bp_new00001"] = "proven"
    res = S.results(recs + [newer_bad], outs, {}, SURVEY, FLOOR, ROOMS, DOCK)
    assert res["cells"][0]["visits"] == 3 and res["cells"][0]["err_m"] == 0.6, "an unscorable visit is passed over"


def test_evaal_adds_15_m_for_each_wrong_floor():
    cells = [{"id": P.cell_of(FLOOR, x, 1.25), "x_m": x, "y_m": 1.25, "room": "Kitchen", "seq": i + 1}
             for i, x in enumerate((0.75, 1.75, 2.75, 3.75))]
    floors = (FLOOR, FLOOR, "upper", "upper")
    recs = [pause(f"bp_{i:08x}", c["x_m"], 1.25, "Kitchen", cell=c["id"], answer=(c["x_m"] + 0.5, 1.25, "Kitchen", f))
            for i, (c, f) in enumerate(zip(cells, floors))]
    outs = {"bo_00000001": outing("bo_00000001", {r["id"]: "proven" for r in recs})}
    em = S.scoreboard(recs, outs, {}, cells, FLOOR, ROOMS)["error_m"]
    assert em["p75"] == 0.5 and em["evaal"] == 15.5
    assert S.scoreboard(recs[:2], outs, {}, cells, FLOOR, ROOMS)["error_m"]["evaal"] == 0.5


def test_p95_only_from_100_cells():
    survey = [{"id": P.cell_of(FLOOR, 0.25 + 0.5 * (i % 16), 0.25 + 0.5 * (i // 16)),
               "x_m": 0.25 + 0.5 * (i % 16), "y_m": 0.25 + 0.5 * (i // 16), "room": "Kitchen", "seq": i + 1}
              for i in range(100)]
    recs = [pause(f"bp_{i:08x}", c["x_m"], c["y_m"], "Kitchen", cell=c["id"], answer=(c["x_m"] + 0.01 * i,
                                                                                       c["y_m"], "Kitchen"))
            for i, c in enumerate(survey)]
    outs = {"bo_00000001": outing("bo_00000001", {r["id"]: "proven" for r in recs})}
    assert S.scoreboard(recs, outs, {}, survey, FLOOR, ROOMS)["error_m"]["p95"] is not None
    assert S.scoreboard(recs[:99], outs, {}, survey[:99], FLOOR, ROOMS)["error_m"]["p95"] is None


def test_results_has_the_shape_both_builders_share():
    recs, outs = _scripted()
    man = {"rev": 57, "months": {"2026-11": {"bytes": 482113, "n": 61}}}
    res = S.results(recs, outs, {}, SURVEY, FLOOR, ROOMS, DOCK, manifest=man)
    want = fixture("beacon_results.json")
    assert key_tree(res) == key_tree(want)
    assert [c["result"] for c in res["cells"]] == [c["result"] for c in want["cells"]]
    assert [(c["id"], c["seq"], c["room"]) for c in res["cells"]] == [(c["id"], c["seq"], c["room"])
                                                                      for c in want["cells"]]
    assert set(r for c in res["cells"] for r in [c["result"]]) <= set(fixture("beacon_codes.json")["results_cell"])
    assert (res["bytes"], res["rev"], res["dock_xy"]) == (482113, 57, [0.3, 5.6])
    assert res["outlines"] == want["outlines"]
    assert res["dock"] == {"n": 3, "room_right": 1, "drift_db": 1.2}


def test_truncation_scores_each_cut():
    recs, outs = _scripted()
    tr = S.results(recs, outs, {}, SURVEY, FLOOR, ROOMS, DOCK)["truncation"]
    assert [t["s"] for t in tr] == list(S.CUTS) == [10, 20, 30, 45, 60, 90]
    assert all(t["n"] == 6 for t in tr)
    assert tr[-1]["p50_m"] == 1.25 and tr[-1]["room_right"] == 4 and tr[-1]["floor_right"] == 5
    assert all(t["raw_p50_m"] is not None for t in tr)


def test_the_empty_answer_is_the_fixture_byte_for_byte():
    assert S.empty(FLOOR) == fixture("beacon_results_empty.json")
    assert S.results([], {}, {}, [], FLOOR, ROOMS, None)["survey"] == {"total": 0, "visited": 0, "scored": 0}


def test_settling_is_when_the_error_stays_within_one_and_a_half_times_its_last():
    rec = pause("bp_s", 2.25, 1.25, "Kitchen")
    errs = [3.9, 3.0, 2.2, 1.9, 1.4, 1.1, 1.2, 1.0, 1.0]
    rec["polls"] = [[4.0 + 10 * i, 2.25 + e, 1.25, FLOOR, "Kitchen", 0.7, "spatial", 1.0] for i, e in enumerate(errs)]
    assert S.settle_s(rec) == 44.0
    rec["polls"] = []
    assert S.settle_s(rec) is None


def test_room_counts_for_the_probe_value_never_read_a_survey_record():
    recs, outs = _scripted()
    rw = S.room_rw(recs, outs, {}, SURVEY, FLOOR)
    assert rw == {"Kitchen": [2, 0], "Hall": [2, 0], "Office": [2, 0]}, "the six probes, all right"


def test_the_scores_read_no_clock_and_write_nothing():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(S))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"time", "monotonic", "open", "hass", "async_add_executor_job", "datetime"}


# ── the owner's dwell tour (skipped without PADSPAN_P10_DATA) ────────────────

def test_the_owners_dwell_tour_scored_as_the_card_would():
    """The 2026-11-27 tour's eight stops (45 s each, the robot's position as the
    truth) become eight survey visits, PadSpan's answers as the tour logged them:
    the scoreboard gives back the tour's own room judgement and its errors."""
    d = p10()
    survey, recs, tags = [], [], {}
    for i, stop in enumerate(d.tour):
        x, y = stop["true_m"]
        cid = P.cell_of(d.floor_id, x, y)
        survey.append({"id": cid, "x_m": x, "y_m": y, "room": stop["room"], "seq": i + 1})
        said = [room for room, n in sorted(stop["rooms_said"].items(), key=lambda kv: kv[1]) for _ in range(n)]
        rid = f"bp_{i:08x}"
        rec = pause(rid, x, y, stop["room"], cell=cid, floor_id=d.floor_id, ts=T0 + i,
                    edge_m=S.edge_m(d.rooms, stop["room"], x, y))
        err = stop["median_err_m"]
        rec["polls"] = [[40.0 + 49.0 * k / max(1, len(said) - 1), x + err + 0.01 * (k % 2), y,
                         d.floor_id, room, 0.7, "spatial", 1.0] for k, room in enumerate(said)]
        recs.append(rec)
        tags[rid] = "proven"
    outs = {"bo_00000001": outing("bo_00000001", tags)}
    sb = S.scoreboard(recs, outs, {}, survey, d.floor_id, d.rooms)
    right = sum(1 for s in d.tour if int(s["right_room"].split("/")[0]) * 2 > int(s["right_room"].split("/")[1]))
    assert sb["survey"]["scored"] == len(d.tour) == 8
    assert sb["floor"]["right"] == 8, "the tour: Main 111 of 111"
    assert (sb["room"]["right"], sb["room"]["lo"], sb["room"]["hi"]) == (right, *S.wilson(right, 8))
    assert sb["error_m"]["p50"] == pytest.approx(statistics.median(s["median_err_m"] for s in d.tour), abs=0.02)
    assert [r["room"] for r in sb["rooms"]] == ["Living Room"] and "Entry" in sb["few"]
    entry = next(c for c, s in zip(survey, d.tour) if s["room"] == "Entry")
    assert math.isfinite(entry["x_m"])


# ── the robot's own wobble (2026-12-14) ──────────────────────────────────────

def _wobbly(rid, drift, spread=None, cut=None, robot_id=None):
    r = pause(rid, 2.25, 1.25, "Kitchen", drift_m=drift, spread_m=drift if spread is None else spread)
    r["robot"]["cut"] = cut
    if robot_id:
        r["robot_id"] = robot_id
    return r


def test_the_drift_gate_follows_the_robots_own_wobble():
    """The owner's P10 wobbled 0.016 to 0.274 m in pauses that stayed paused: the fixed 0.1 m failed 7 of its 12."""
    his = [0.058, 0.025, 0.016, 0.069, 0.083, 0.274, 0.254, 0.116, 0.124, 0.224]
    recs = [_wobbly(f"bp_{i}", d) for i, d in enumerate(his)] + [_wobbly("bp_cut", 0.41, cut="moved")]
    w = S.wobble_m(recs)
    assert set(w) == {"1"} and 0.25 < w["1"] < 0.28                         # the cut one never counts
    assert S.still_m(w["1"]) == pytest.approx(w["1"]) and S.still_m(None) == S.DRIFT_M
    assert S.still_m(0.02) == S.DRIFT_M and S.still_m(0.9) == S.STILL_MAX_M  # never under 0.1 m nor over 0.3 m
    assert S.wobble_m(recs[:4]) == {}                                        # under WOBBLE_MIN_N: not known yet
    assert set(S.wobble_m([_wobbly(f"b{i}", 0.05, robot_id="2") for i in range(5)])) == {"2"}   # robot by robot
    # A pause 0.124 m adrift: out by the fixed gate, in by its robot's own.
    rec = _wobbly("bp_x", 0.124)
    _data, outs, answers = S.split(recs + [rec, outing("bo_00000001", {"bp_x": "proven"})])
    assert S.gates(rec)["drift"] is False and S.scorable(rec, outs, answers)
    assert not S.scorable(rec, {"bo_00000001": outing("bo_00000001", {"bp_x": "proven"})}, {})   # unknown: 0.1 m


