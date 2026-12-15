"""Is this receiver placed right? (radio_check.py; the owner, 2026-12-11: three tests, "speaking only when two agree or
one is very strong").

A made-up house: five receivers, readings by distance (-25 log10 d), each sender at its own level (the robovac's tag,
the owner's phone 7 dB louder, at 1 m), a little noise. A receiver placed wrongly is named when the points and the
robovac's pauses say so separately, and only while the one test of the fabric says positions get no worse with it there;
one test alone says nothing; one very strong speaks, unless the other place test looked and didn't agree; a receiver
re-powered on a date is named by the step; a phone that always sees one receiver differently from the tag (height) is
named by nothing; a beacon's fifty copies of one spot are one look at it.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from custom_components.padspan_ha import fabric_judge as fj
from custom_components.padspan_ha import radio_check as rc
from custom_components.padspan_ha import vacuum_findings as vf
from custom_components.padspan_ha.heldout import SpatialSite

RX = {"a": (0.5, 0.5), "b": (9.5, 0.5), "c": (0.5, 7.5), "d": (9.5, 7.5), "e": (5.0, 4.0)}
LEVEL = {"robot": -45.0, "owner": -38.0}
Z = {"robot": vf.TAG_Z_M, "owner": 1.0}
T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _rssi(src, x, y, who, truth=None, extra=None, rng=None):
    tx, ty = (truth or RX)[src]
    d = math.sqrt((x - tx) ** 2 + (y - ty) ** 2 + (vf.RX_Z_M - Z[who]) ** 2)
    v = LEVEL[who] - 25 * math.log10(max(0.3, d)) + (extra or {}).get(src, 0.0)
    return v + (rng.gauss(0, 0.8) if rng else 0.0)


def _point(i, x, y, who, day, truth=None, extra=None, rng=None, label=None):
    return {"id": f"{who}{i}", "device_id": who, "label": label or ("[robot] rr_1 Kitchen" if who == "robot" else "By the sofa"),
            "x_m": round(x, 2), "y_m": round(y, 2), "floor_id": "main", "device_height_m": Z[who],
            "collected_at": (T0 + timedelta(days=day)).isoformat(),
            "scanner_readings": [{"source": s, "name": s.upper(), "mean_rssi": round(_rssi(s, x, y, who, truth, extra, rng), 1)}
                                 for s in RX]}


def _spots(n, rng):
    return [(rng.uniform(0.6, 9.4), rng.uniform(0.6, 7.4)) for _ in range(n)]


def _positions(**moved):
    out = {k: {"x_m": x, "y_m": y, "floor_id": "main"} for k, (x, y) in RX.items()}
    for k, (x, y) in moved.items():
        out[k] = {"x_m": x, "y_m": y, "floor_id": "main"}
    return out


ROOMS = {"Kitchen": {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [5, 0], [5, 8], [0, 8]]},
         "Hall": {"type": "poly", "floor_id": "main", "points_m": [[5, 0], [10, 0], [10, 8], [5, 8]]}}


def _site(positions):
    pos = {s: (p["x_m"], p["y_m"], p["floor_id"]) for s, p in positions.items()}
    return SpatialSite(positions=pos, fit_sources=set(pos), ref=-59.0, n_exp=2.5, stack_idx={"main": 0},
                       abs_z={s: vf.RX_Z_M for s in pos}, floor_bases={"main": 0.0}, dev_h=1.0, max_range_m=40.0)


def _heard(seed=7, n_robot=30):
    rng = random.Random(seed)
    return ([_point(i, x, y, "owner", 5, rng=rng) for i, (x, y) in enumerate(_spots(30, rng))],
            [_point(i, x, y, "robot", 30, rng=rng) for i, (x, y) in enumerate(_spots(n_robot, rng))])


def _pauses(points):
    """The robovac's spots as the Beacon program's readings: one clean's, none of them in calibration."""
    return [{**p, "id": f"beacon:{p['id']}", "outing": "ou_1", "label": "[robot] beacon Kitchen"} for p in points]


def test_one_place_test_alone_says_nothing():
    """The owner's points put "e" 3.9 m from where it is placed, plainly, and it is the truth. It is one test, under the
    margin, and the robovac never stood anywhere: no second look, no name."""
    mine, _robot = _heard()
    wrong = _positions(e=(2.0, 6.5))
    out = rc.check(mine, wrong, ROOMS, [], [], _site(wrong))
    assert out["radios"] == [] and "e" in out["doubted"]


def test_two_place_tests_agreeing_name_it_with_where_its_signal_fits():
    mine, robot = _heard(n_robot=60)
    wrong = _positions(e=(2.0, 6.5))
    out = rc.check(mine, wrong, ROOMS, [], _pauses(robot), _site(wrong))
    (r,) = out["radios"]
    assert r["source"] == "e" and r["kind"] == "misplaced" and r["agree"] == ["fits", "pauses"] and r["name"] == "E"
    assert math.dist((r["found"]["x_m"], r["found"]["y_m"]), RX["e"]) < 1.2       # where it really is
    assert (r["placed"]["x_m"], r["placed"]["y_m"]) == (2.0, 6.5) and r["found"]["distance_m"] > rc.FAR_M
    assert r["live"]["after"] >= r["live"]["before"] and not r["live"]["worse"]


def test_receivers_placed_right_are_never_named():
    for seed in (7, 8, 9):
        mine, robot = _heard(seed, n_robot=60)
        assert rc.check(mine, _positions(), ROOMS, [], _pauses(robot), _site(_positions()))["radios"] == []


def test_a_pause_that_became_a_calibration_point_is_still_one_look():
    """On the slider's Heavy the program's readings are calibration points too. Read as "fits" as well, one set of
    readings would agree with itself."""
    _mine, robot = _heard(n_robot=60)
    wrong = _positions(e=(2.0, 6.5))
    pauses = _pauses(robot)
    in_cal = [{**p, "id": f"cp{i}", "label": "[robot] ou_1 Kitchen (tag 0.1 m above the floor)"} for i, p in enumerate(robot)]
    out = rc.check(in_cal, wrong, ROOMS, in_cal, pauses, _site(wrong))
    assert out["radios"] == [] and "e" in out["doubted"]
    # Its records gone since, the clean is still known as the program's.
    out = rc.check(in_cal, wrong, ROOMS, in_cal, [], _site(wrong), cleans=frozenset({"ou_1"}))
    assert out["radios"] == [] and out["doubted"] == []


# ── the rule itself, on the tests' answers ───────────────────────────────────

def _doubt(x=5.0, y=4.0, before=7.0, after=4.0, stays=30, robovac=0):
    return {"found": {"x_m": x, "y_m": y, "floor_id": "main", "room": "Hall", "distance_m": 4.0}, "spots": stays + robovac,
            "stays": stays, "rms_before": before, "rms_after": after}


STEP = {"step_db": -7.0, "pairs_before": 4, "pairs_after": 4, "since": {"after": "a", "before": "b"}}
BIG_STEP = {**STEP, "step_db": -9.5, "pairs_before": 8, "pairs_after": 9}
VERY = {"before": 11.0, "after": 4.0}


def _said(fits=None, pauses=None, ch=None, holds=True, looked=()):
    f = {"e": fits} if fits or "fits" in looked else {}
    p = {"e": pauses} if pauses or "pauses" in looked else {}
    got = rc.said("e", f, p, ch, lambda _place: holds)
    return None if got is None else (got["agree"], got["found"] and (got["found"]["x_m"], got["found"]["y_m"]))


def test_two_of_the_three_must_agree():
    ours, robovacs = _doubt(), _doubt(6.0, 5.0, stays=0, robovac=60)
    assert _said(fits=ours) is None and _said(pauses=robovacs) is None and _said(ch=STEP) is None
    assert _said(fits=ours, pauses=robovacs) == (["fits", "pauses"], (5.5, 4.5))
    assert _said(fits=ours, ch=STEP) == (["changed", "fits"], (5.0, 4.0))
    assert _said(pauses=robovacs, ch=STEP) == (["changed", "pauses"], (6.0, 5.0))
    assert _said(fits=ours, pauses=robovacs, ch=STEP) == (["changed", "fits", "pauses"], (5.5, 4.5))


def test_two_places_far_apart_do_not_agree():
    far = _doubt(5.0, 4.0 + rc.AGREE_M + 0.1, stays=0, robovac=60)
    assert _said(fits=_doubt(), pauses=far) is None
    assert _said(fits=_doubt(**VERY), pauses=far) is None                 # very strong, and the other says elsewhere
    assert _said(fits=_doubt(), pauses=far, ch=STEP) == (["changed", "fits", "pauses"], None)     # no place given


def test_one_very_strong_speaks_alone_and_nothing_short_of_it_does():
    assert _said(fits=_doubt(**VERY)) == (["fits"], (5.0, 4.0))
    assert _said(pauses=_doubt(stays=0, robovac=80, **VERY)) == (["pauses"], (5.0, 4.0))
    assert _said(fits=_doubt(before=10.0, after=4.1)) is None             # under STRONG_GAP_DB: one wall not on the map
    assert _said(fits=_doubt(before=13.0, after=6.6)) is None             # over half the misfit stays
    assert _said(fits=_doubt(stays=23, **VERY)) is None and _said(pauses=_doubt(stays=0, robovac=79, **VERY)) is None
    assert _said(fits=_doubt(**VERY), looked=("pauses",)) is None         # the other one looked, and found nothing
    assert _said(ch=BIG_STEP) == (["changed"], None)
    for weaker in ({"step_db": -8.9}, {"pairs_before": 7}, {"pairs_after": 7}):
        assert _said(ch={**BIG_STEP, **weaker}) is None, weaker


def test_a_place_positions_would_pay_for_is_never_said():
    robovacs = _doubt(6.0, 5.0, stays=0, robovac=60)
    for kw in ({"fits": _doubt(**VERY)}, {"fits": _doubt(), "pauses": robovacs}, {"fits": _doubt(), "ch": STEP}):
        assert _said(**kw, holds=False) is None
    assert _said(fits=_doubt(), ch=BIG_STEP, holds=False) == (["changed"], None)


def test_one_very_strong_in_the_made_up_house():
    """A receiver 9 m from where it is placed, only a person's points to say so."""
    rng = random.Random(3)
    mine = [_point(i, x, y, "owner", 5, rng=rng) for i, (x, y) in enumerate(_spots(40, rng))]
    wrong = _positions(a=(9.0, 4.0))
    (r,) = rc.check(mine, wrong, ROOMS, [], [], _site(wrong))["radios"]
    f = r["tests"]["fits"]
    assert r["source"] == "a" and r["agree"] == ["fits"] and f["rms_before"] - f["rms_after"] >= rc.STRONG_GAP_DB
    assert math.dist((r["found"]["x_m"], r["found"]["y_m"]), RX["a"]) < 1.5


def test_walls_nobody_drew_and_fading_never_make_one_test_strong():
    """The margin's reason: four houses with walls missing from the map, 5 dB of fading, every receiver placed right."""
    from custom_components.padspan_ha.presence_coordinator import _barrier_attenuation as through
    doubts = 0
    for seed in range(4):
        rng = random.Random(seed)
        walls = [{"points": [(x, 0.0), (x, 5.5)], "attenuation_dbm": rng.uniform(5, 11), "floor_id": "main"} for x in (3.0, 6.5)]

        def heard(who, n):
            out = []
            for i, (x, y) in enumerate(_spots(n, rng)):
                p = _point(i, x, y, who, 5)
                for r in p["scanner_readings"]:
                    tx, ty = RX[r["source"]]
                    r["mean_rssi"] = round(r["mean_rssi"] - through(tx, ty, "main", x, y, "main", walls) + rng.gauss(0, 5), 1)
                out.append(p)
            return out
        out = rc.check(heard("owner", 40), _positions(), ROOMS, [], _pauses(heard("robot", 90)), _site(_positions()))
        assert out["radios"] == [], seed
        doubts += len(out["doubted"])
    assert doubts > 0                                                     # one test alone would have spoken


def test_a_better_fit_that_positions_would_pay_for_is_not_a_place(monkeypatch):
    mine, robot = _heard(n_robot=60)
    wrong = _positions(e=(2.0, 6.5))
    real, calls = fj.judge, []

    def _judge(points, site, at, **kw):
        out = real(points, site, at, **kw)
        calls.append(1)
        if len(calls) > 1:                          # with it moved: the owner's spots get worse
            out["own"]["visits"]["loss"] += 0.6
        return out
    monkeypatch.setattr(fj, "judge", _judge)
    assert rc.check(mine, wrong, ROOMS, [], _pauses(robot), _site(wrong))["radios"] == [] and len(calls) == 2


def test_fifty_copies_of_one_spot_are_not_fifty_looks_at_a_receiver():
    rng = random.Random(1)
    copies = [{**_point(i, 3.0, 3.0, "owner", 1, rng=rng), "device_id": "keys"} for i in range(50)]
    wrong = _positions(e=(2.0, 6.5))
    out = rc.check(copies, wrong, ROOMS, [], [], _site(wrong))
    assert out["radios"] == [] and out["doubted"] == []


def test_the_points_padspan_takes_by_itself_are_no_evidence_against_a_receiver():
    """Nobody checked that the beacon was there (the owner, 2026-12-11: "Keys are keys, they move around!!!"). The same
    readings collected by a person are."""
    mine, robot = _heard(n_robot=60)
    wrong = _positions(e=(2.0, 6.5))
    auto = [{**p, "label": "[auto] Keys"} for p in mine]
    assert [r["agree"] for r in rc.check(mine, wrong, ROOMS, [], _pauses(robot), _site(wrong))["radios"]] == [["fits", "pauses"]]
    out = rc.check(auto, wrong, ROOMS, [], _pauses(robot), _site(wrong))
    assert out["radios"] == [] and out["doubted"] == ["e"]                # the robovac's pauses alone


def test_a_receiver_re_powered_on_a_date_is_named_by_the_step_and_when():
    rng = random.Random(11)
    weaker = {"e": -10.0}
    places = _spots(10, rng)
    old = [_point(i, x, y, "owner", 2 + i % 5, rng=rng) for i, (x, y) in enumerate(places)]            # before Nov 15
    new = [_point(50 + i, x, y, "owner", 20 + i % 5, extra=weaker, rng=rng) for i, (x, y) in enumerate(places)]
    robot = [_point(200 + i, x + 0.2, y, "robot", 40, extra=weaker, rng=rng) for i, (x, y) in enumerate(places)]
    out = rc.check(old + new, _positions(), {}, robot, [])
    (r,) = out["radios"]
    assert r["source"] == "e" and r["kind"] == "changed" and r["agree"] == ["changed"] and r["found"] is None
    ch = r["tests"]["changed"]
    assert ch["step_db"] < -7.0 and ch["pairs_before"] >= rc.STRONG_PAIRS and ch["pairs_after"] >= rc.STRONG_PAIRS   # weaker since
    assert ch["since"]["after"] < (T0 + timedelta(days=15)).isoformat() < ch["since"]["before"]


def test_a_phone_that_always_sees_one_receiver_differently_names_nothing():
    # The tag on the floor always hears "c" 6 dB weaker than a phone at 1 m does there: no date, no step, no verdict.
    rng = random.Random(3)
    places = _spots(12, rng)
    mine = [_point(i, x, y, "owner", 1 + i, rng=rng) for i, (x, y) in enumerate(places)]
    robot = [_point(100 + i, x, y + 0.2, "robot", 40, extra={"c": -6.0}, rng=rng) for i, (x, y) in enumerate(places)]
    assert rc.changed(mine, robot) == {}
    assert rc.check(mine, _positions(), {}, robot, [])["radios"] == []


def test_too_few_spots_and_no_coordinator_name_nothing_by_fit():
    rng = random.Random(5)
    few = [_point(i, x, y, "robot", 30, rng=rng) for i, (x, y) in enumerate(_spots(7, rng))]
    wrong = _positions(e=(2.0, 6.5))
    assert rc.check([], wrong, ROOMS, few, [], _site(wrong))["radios"] == []
    mine, robot = _heard(n_robot=60)
    assert rc.check(mine, wrong, ROOMS, [], _pauses(robot), None)["radios"] == []
