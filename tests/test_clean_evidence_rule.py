# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One rule for what of a robovac's clean may be used (robot_beacon_score.refused and drive_rule), asked by every reader.

The week's review (2026-12-22) found the rule "a clean proven wrong gives nothing" written in the reader that first needed
it and missing in the one added later: a clean whose tag came off still taught the signal map its whole drive
(signal_evidence.from_clean had no test of it). Here every reader of a clean gets the same answer, and the readers are
found by walking the code, so a new one that reads past the rule is caught. Held out has one meaning for every model and
score (robot_beacon_score, "Held out"): what a score grades is in no model that gave the graded answer, and nothing is
kept from a live model to make a score possible."""

from __future__ import annotations

import ast
from pathlib import Path

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import robot_beacon_tighten as T
from custom_components.padspan_ha import signal_evidence as se
from custom_components.padspan_ha import vacuum_findings as vf
from tests.robot_beacon_world import FLOOR, ROOMS, outing, pause

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
T0 = 1_796_000_000.0
FLOORS = {FLOOR: 0}


def _read(rid, x, start, end, oid="bo_1", **kw):
    """A pause of the clean read from start to end (seconds into it), at (x, 1.5), every gate passing."""
    r = pause(rid, x, 1.5, "Kitchen", ts=T0 + end, outing=oid, stream=kw.pop("stream", "probe"), **kw)
    r["readings"]["t0"] = T0 + start
    return r


def _file(oid="bo_1", seconds=120, y=1.5):
    """Its clean's file: east at 0.05 m/s from x = 0.5, four receivers heard every two seconds."""
    return {"v": 1, "outing": oid, "t0": T0, "bin_s": 2.0, "frame": "ok", "rx": ["a", "b", "c", "d"],
            "track": [[2.0 * k, 0.5 + 0.1 * k, y, 0.0] for k in range(seconds // 2 + 1)],
            "rows": [[b, [[0, 2, -60.0], [1, 2, -70.0], [2, 2, -80.0], [3, 2, -90.0]]] for b in range(seconds // 2)]}


def _drive(o, readings, answers=None, rec=None):
    """The (from, to) seconds of each window of the clean's file the map may learn from."""
    wins = se.windows(rec or _file(o["id"]), 0, None)
    ok = S.drive_rule(o, readings, answers or {})
    return [(round(a - T0), round(b - T0)) for a, b, e in wins if e in se.from_clean(wins, ok)]


# ── its tag came off ─────────────────────────────────────────────────────────

# A clean whose tag watch showed a fall: two readings known taken with it on, one after it (left out).
P1, P2, P3 = _read("bp_1", 1.0, 20, 30), _read("bp_2", 2.0, 50, 60), _read("bp_3", 3.0, 80, 90)
CAME_OFF = outing("bo_1", {"bp_1": "proven", "bp_2": "proven", "bp_3": "left_out"}, came_off=True)
CAME_OFF["judged"] = 3


def test_a_clean_whose_tag_came_off_gives_its_drive_only_up_to_its_last_reading_with_the_tag_on():
    got = _drive(CAME_OFF, [P1, P2, P3])
    assert got and max(b for _a, b in got) <= 60, "nothing after the last reading known taken with the tag on"
    assert (0, 6) in got and (54, 60) in got, "a tag never climbs back on: the drive before it had it on too"
    # The same clean with no fall shown: its whole drive.
    fine = {**CAME_OFF, "came_off": False, "tag": {"bp_1": "proven", "bp_2": "proven", "bp_3": "proven"}}
    assert len(_drive(fine, [P1, P2, P3])) == 20
    # No reading known taken with it on (a clean begun under the standing alarm, never shown back on): none of it.
    assert _drive({**CAME_OFF, "tag": {k: "left_out" for k in CAME_OFF["tag"]}}, [P1, P2, P3]) == []
    # The owner's own No (cleans before 2026-12-15 were asked): the same as a fall shown.
    said = _drive(fine, [P1, P2], answers={"bo_1": {"on": False}})
    assert said and max(b for _a, b in said) <= 60


def test_a_clean_begun_under_the_last_cleans_alarm_counts_from_when_it_was_back_on():
    out = {**CAME_OFF, "came_off": False, "tag": {"bp_1": "left_out", "bp_2": "proven", "bp_3": "proven"}}
    got = _drive({**out, "on_at": T0 + 40}, [P1, P2, P3])
    assert got and min(a for a, _b in got) >= 40, "the drive while the tag lay is no reading of where the robovac was"
    # Shown back on before any reading was made: still only from then.
    assert min(a for a, _b in _drive({**out, "tag": {}, "on_at": T0 + 13}, [])) >= 13
    # Never shown back on: nothing; a record from before the moment was kept, with readings left out for the alarm:
    # when it came back is not known, so nothing either.
    assert _drive({**out, "on_at": None}, [P1, P2, P3]) == [] and _drive(out, [P1, P2, P3]) == []


def test_no_record_of_the_clean_or_its_map_check_failed_gives_nothing():
    assert _drive({**CAME_OFF, "frame": "moved"}, [P1]) == [] and S.drive_rule(None, [], {}) is None


def _readers(records, outs, answers, survey):
    """What each reader of a clean's readings uses of them, by id (survey: the cells the points keep clear of)."""
    stands = {e[6] + ":" + str(e[0]) for e in se.from_stands(records, outs, answers, FLOORS, set())}
    xs = {r["id"]: f"{r['outing']}:{r['truth']['x_m']}" for r in records if r.get("kind") in ("pause", "still")}
    return {
        "map_stands": {rid for rid, k in xs.items() if k in stands},
        "points": {r["id"] for r in records if r.get("kind") in ("pause", "still") and rb.BeaconEngine._point_why(
            r, "heavy", outs[r["outing"]], outs, answers, survey) not in ("fell_off", "survey")},
    }


def test_every_reader_of_a_clean_uses_exactly_what_the_rule_lets_through():
    records = [P1, P2, P3]
    outs = {"bo_1": CAME_OFF}
    ok = {r["id"] for r in records if not S.refused(r, outs, {}, [])}
    assert ok == {"bp_1", "bp_2"}
    got = _readers(records, outs, {}, [])
    for reader, used in got.items():
        assert used == ok, reader
    # A score's own test (scorable: the room corrections, the location checks, the scoreboard) never lets through what
    # the rule refuses.
    assert {r["id"] for r in records if S.scorable(r, outs, {})} <= ok
    # The robovac's spots the Cleanup card and the receiver check test with: the same, the survey aside (S.refused
    # without it: they teach nothing).
    assert {p["id"] for p in vf.beacon_points(records + [CAME_OFF])} == {"beacon:bp_1", "beacon:bp_2"}
    # A clean whose map check failed: no reader uses any of it (beacon_points before 2026-12-24 did).
    moved = {"bo_1": {**CAME_OFF, "frame": "moved", "came_off": False}}
    assert vf.beacon_points(records + [moved["bo_1"]]) == []
    assert not se.from_stands(records, moved, {}, FLOORS, set())


def test_a_dock_reading_after_a_clean_whose_tag_came_off_is_no_reading_of_the_tag_on_the_robovac():
    dock = _read("bd_1", 0.3, 100, 130)
    dock.update(kind="dock", truth={**dock["truth"], "dock_m": 0.1}, robot={**dock["robot"], "status1": "docked"})
    dock["gates"] = S.gates(dock)
    assert S.dock_ok(dock)
    assert se.from_stands([dock], {"bo_1": CAME_OFF}, {}, FLOORS, set()) == []
    assert len(se.from_stands([dock], {"bo_1": {**CAME_OFF, "came_off": False}}, {}, FLOORS, set())) == 1
    night = {**dock, "outing": None, "when": "night"}
    assert len(se.from_stands([night], {}, {}, FLOORS, set())) == 1, "a night reading is no clean's"


# ── held out ─────────────────────────────────────────────────────────────────

CELL = {"id": "main:6:3", "x_m": 3.25, "y_m": 1.75, "room": "Kitchen", "seq": 1}


def test_the_survey_teaches_the_map_and_the_corrections_as_the_rest_of_a_clean_does():
    """Held out means what a score grades is in no model that gave the graded answer, and nothing is kept from a live
    model to make a score possible (robot_beacon_score, "Held out"). The review of 2026-12-24: keeping the drive within
    1 m of each survey cell out of the map took about half of it, and all of a room under 4 m²."""
    survey = [CELL]
    sp = _read("bp_s", 3.25, 20, 30, stream="survey", cell=CELL["id"])
    near = {**_read("bs_n", 3.6, 40, 50), "kind": "still"}                       # 0.40 m from the cell
    far = {**_read("bs_f", 1.0, 60, 70), "kind": "still"}
    for r in (near, far):
        r["gates"] = S.gates(r)
    records = [sp, near, far]
    o = {**outing("bo_1", {}), "judged": 3}
    outs = {"bo_1": o}
    got = _readers(records, outs, {}, survey)
    assert got["map_stands"] == {"bp_s", "bs_n", "bs_f"}
    # The drive: every window of it, the cell's own ground and its survey pause too.
    wins = se.windows(_file(), 0, None)
    assert se.from_clean(wins, S.drive_rule(o, records, {})) == [e for _a, _b, e in wins] and len(wins) == 20
    # The room corrections learn from the survey's pauses as from any other.
    recs = [pause(f"bp_{i}", 4.5 + 0.5 * i, 1.5, "Hall", ts=T0 + 100 * i, outing=f"bo_{i % 2}",
                  answer=(2.0 + 0.5 * i, 1.5, "Kitchen"), stream="survey" if i == 0 else "probe") for i in range(6)]
    two = {f"bo_{k}": outing(f"bo_{k}", {r["id"]: "proven" for r in recs if r["outing"] == f"bo_{k}"}) for k in (0, 1)}
    assert T.build(recs, two, {}, ROOMS)["used"] == 6
    # The calibration points from cleans, the one learner that takes a clean's readings while it goes, keep their rule:
    # no survey reading, no still within 1 m of a survey cell (a later pause of the same clean there is graded).
    assert [S.held_out(r, survey) for r in records] == [True, True, False] and got["points"] == {"bs_f"}
    # A test or a score is no learner: the robovac's spots for the Cleanup card keep the survey's.
    assert "beacon:bp_s" in {p["id"] for p in vf.beacon_points(records + [o])}


def test_no_live_map_holds_the_clean_it_grades():
    """The scoreboard grades PadSpan's answer while a survey pause was read: a clean going is in no live model. Its
    record is written at its end, and until then the rule gives nothing of it (tag_ok: never a clean not written), so
    neither its file nor its stands reach the map (nor the corrections or the fabric's test: scorable, beacon_points);
    the map is not made again while it cleans (test_signal_locator: the clean is no judge of itself)."""
    sp = _read("bp_s", 3.25, 20, 30, stream="survey", cell=CELL["id"])
    wins = se.windows(_file(), 0, None)
    assert se.from_clean(wins, S.drive_rule(None, [sp], {})) == []
    assert se.from_stands([sp], {}, {}, FLOORS, set()) == [] and not S.scorable(sp, {}, {})
    assert vf.beacon_points([sp]) == []
    # Once it is written, all of it may be learned from: by the next clean's answers.
    o = {**outing("bo_1", {}), "judged": 3}
    assert len(se.from_clean(wins, S.drive_rule(o, [sp], {}))) == 20 and len(se.from_stands([sp], {"bo_1": o}, {}, FLOORS, set())) == 1


# ── the readers, found by walking the code ───────────────────────────────────

def _calls(fn: ast.AST) -> set[str]:
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            out.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return out


def _functions():
    for path in sorted(CC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield path.name, n


def test_no_reader_of_a_clean_asks_the_tag_past_the_one_rule():
    """tag_ok is one part of the rule: a reader asks refused (or scorable, a score's own, built on the same parts)."""
    past = [f"{m}:{fn.name}" for m, fn in _functions() if m != "robot_beacon_score.py" and "tag_ok" in _calls(fn)]
    assert past == [], past


def test_whoever_reads_a_cleans_file_as_evidence_asks_its_rule():
    readers = [(m, fn) for m, fn in _functions() if "windows" in _calls(fn) and m != "signal_evidence.py"]
    assert readers, "the signal map reads cleans' files"
    for m, fn in readers:
        assert {"drive_rule", "from_clean"} <= _calls(fn), f"{m}:{fn.name}"
