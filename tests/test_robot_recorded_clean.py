# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A real clean, played through the code that turns a robovac's readings into calibration points: it must add some.

2026-12-14: a 101-minute clean stood still 54 times, made 3 pauses and added nothing, and every test was green: each held
one limit on its own (a pause is this long, a reading this still, a tag proven so), none that a clean gets anywhere. The
owner: "How after all this work is it even possible that you collected zero points". This file holds the whole chain
together on that clean's own record (tests/fixtures/robot/recorded_clean.json, nobody's house any more: receivers, rooms,
ids and times renamed, the plan turned and moved), at every setting of the slider.
"""

from __future__ import annotations

import collections
import json
import math
from pathlib import Path

import pytest

from custom_components.padspan_ha import robot_beacon as RB
from custom_components.padspan_ha import robot_beacon_plan as P
from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import vacuum_use as vu

_CLEAN = json.loads((Path(__file__).parent / "fixtures" / "robot" / "recorded_clean.json").read_text(encoding="utf-8"))


def _stop(r: dict) -> dict | None:
    """A reading as the engine hands it to the tag watch: its samples. A stand-still's are kept as one bin per receiver
    (how many, mean, least, most): spread evenly between its least and most here, as many as there were."""
    if r["kind"] != "still":
        return RB.pause_stop(r, top=math.inf)
    reads = []
    for src, rows in r["readings"]["rx"].items():
        v = [lo + (hi - lo) * (i + 0.5) / n for _t, n, _mean, lo, hi in rows for i in range(int(n))]
        if v:
            reads.append({"source": src, "rssi_samples": v[:vu.STOP_SAMPLES_KEPT]})
    t = r["truth"]
    return vu.stop_record(t["x_m"], t["y_m"], t["floor_id"], t["room"], "", "", reads) if reads and "x_m" in t else None


def _play(level: str, records: list[dict], points: list[dict] | None = None) -> tuple[int, collections.Counter]:
    """As robot_beacon does it: each reading through the tag watch as it comes, the clean's tag words at its end, then
    each reading's reason or its place in calibration. (points added, why the others were not)."""
    watch, proven, left, came = vu.TagWatch(), set(), set(), False
    for r in records:
        stop = _stop(r)
        if stop is None:
            continue
        stop["rec"] = r["id"]
        good, out, off = watch.add(stop) if r["kind"] == "pause" else watch.probe(stop)
        proven |= {s["rec"] for s in good}
        left |= {s["rec"] for s in out}
        came = came or off
    riding = {s.get("rec") for s in watch.riding()}
    good, _held, out, _unsure = watch.rest()
    proven |= {s["rec"] for s in good}
    left |= {s["rec"] for s in out}
    mine = [r for r in records if r["kind"] in ("pause", "still")]
    tag = {r["id"]: "proven" if r["id"] in proven or r["id"] in riding else "left_out" if r["id"] in left else "held" for r in mine
           if r["kind"] == "pause" or r["id"] in riding}
    outing = {**_CLEAN["outing"], "tag": tag, "came_off": came}
    _data, outings, answers = S.split([*_CLEAN["earlier_pauses"], *mine, outing])
    cal, me, why = list(points or []), {"id": outing["id"], "undone": False, "beacon": True}, collections.Counter()
    for r in mine:
        w = RB.BeaconEngine._point_why(r, level, outings[outing["id"]], outings, answers, [])
        if w is None:
            stop = RB.pause_stop(r, top=math.inf) if r["kind"] == "still" else RB.pause_stop(r)
            w = "rx3" if stop is None else "added" if vu.decide_stop(level, stop, cal, {}, [me], me, None) is not None else "covered"
            if w == "added":
                cal.append({"x_m": stop["x_m"], "y_m": stop["y_m"], "floor_id": stop["floor_id"], "room": stop["room"],
                            "label": f"[robot] {outing['id']} {stop['room']} (tag 0.1 m above the floor)"})
        why[w] += 1
    return why.pop("added", 0), why


def test_the_recorded_clean_adds_points_on_heavy():
    added, why = _play("heavy", _CLEAN["records"])
    assert added >= 15, (added, dict(why))
    assert not why["fell_off"], "the tag rode the whole clean"


@pytest.mark.parametrize("level", ["light", "medium"])
def test_its_one_pause_that_can_count_is_not_lost_on_the_other_settings(level):
    """Light and Medium take pauses only, and two of this clean's three were the survey's: what is left must not be lost
    to a limit that no robovac meets."""
    added, why = _play(level, _CLEAN["records"])
    assert added + why["covered"] >= 1, (added, dict(why))


def test_off_adds_nothing():
    stills = [r for r in _CLEAN["records"] if r["kind"] == "still"]
    assert stills and all(vu.decide_stop("off", RB.pause_stop(r, top=math.inf), [], {}, [], {"id": "x"}, None) is None for r in stills)


def test_a_clean_like_it_gets_the_stops_its_30_percent_allows():
    """The limits together on this clean's own length: what the budget allows is what it plans, on every setting."""
    cleaning = _CLEAN["outing"]["cleaning_s"] - _CLEAN["outing"]["pauses_s"]
    assert P.planned(cleaning) >= 15
    assert _CLEAN["outing"]["pauses_s"] / cleaning < 0.12, "what it got on the day, with a fixed 3 on top of the 30 %"


def test_the_record_says_nothing_of_whose_house_it_is():
    raw = json.dumps(_CLEAN)
    assert all(m.startswith("AA:00:00:00:00:") for r in _CLEAN["records"] for m in r["readings"]["rx"])
    assert {r["truth"]["room"] for r in _CLEAN["records"] if r["truth"].get("room")} <= {f"Room {c}" for c in "ABCDEFGH"}
    assert "bo_" not in raw and "bs_" not in raw and "map_id" not in raw
