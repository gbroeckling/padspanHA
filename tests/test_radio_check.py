"""I think this radio is incorrectly placed (radio_check.py; the owner, 2026-12-11: "in the background builds for a 'i
think this radio is incorrectly placed' ... This requires some smart calculations, dig deep", and "make sure none of
this creates fabric issues").

A made-up house: five receivers, readings by distance (-25 log10 d), each sender at its own level (the robot's tag,
the owner's phone 7 dB louder, at 1 m), a little noise. A receiver placed wrongly is named where its signal fits, by the
radio model positions use, and only while the one test says positions get no worse with it there; one that changed on a
date (re-powered: 10 dB weaker from then) is named by the step; a phone that always sees a receiver differently from
the tag (height) is named by nothing; a beacon's fifty copies of one spot are one look at it.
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


def _heard(seed=7):
    rng = random.Random(seed)
    return ([_point(i, x, y, "owner", 5, rng=rng) for i, (x, y) in enumerate(_spots(30, rng))],
            [_point(i, x, y, "robot", 30, rng=rng) for i, (x, y) in enumerate(_spots(30, rng))])


def test_a_receiver_placed_wrongly_is_named_with_where_its_signal_fits():
    mine, robot = _heard()
    wrong = _positions(e=(2.0, 6.5))
    out = rc.check(mine, wrong, ROOMS, [], robot, _site(wrong))
    (r,) = out["radios"]
    assert r["source"] == "e" and r["kind"] == "misplaced" and r["agree"] == ["fits"] and r["name"] == "E"
    assert math.dist((r["found"]["x_m"], r["found"]["y_m"]), RX["e"]) < 1.2       # where it really is
    assert (r["placed"]["x_m"], r["placed"]["y_m"]) == (2.0, 6.5) and r["found"]["distance_m"] > rc.FAR_M
    live = r["tests"]["fits"]["live"]
    assert live["after"] >= live["before"] and not live["worse"]


def test_receivers_placed_right_are_never_named():
    for seed in (7, 8, 9):
        mine, robot = _heard(seed)
        assert rc.check(mine, _positions(), ROOMS, [], robot, _site(_positions()))["radios"] == []


def test_a_better_fit_that_positions_would_pay_for_is_not_a_place(monkeypatch):
    mine, robot = _heard()
    wrong = _positions(e=(2.0, 6.5))
    real, calls = fj.judge, []

    def _judge(points, site, at, **kw):
        out = real(points, site, at, **kw)
        calls.append(1)
        if len(calls) > 1:                          # with it moved: the owner's spots get worse
            out["own"]["visits"]["loss"] += 0.6
        return out
    monkeypatch.setattr(fj, "judge", _judge)
    assert rc.check(mine, wrong, ROOMS, [], robot, _site(wrong))["radios"] == [] and len(calls) == 2


def test_fifty_copies_of_one_spot_are_not_fifty_looks_at_a_receiver():
    # One pinned beacon heard only by "e" and one more, its points all copies: nothing to name a receiver on.
    rng = random.Random(1)
    copies = [{**_point(i, 3.0, 3.0, "owner", 1, rng=rng, label="[auto] Keys"), "device_id": "keys"} for i in range(50)]
    wrong = _positions(e=(2.0, 6.5))
    assert rc.check(copies, wrong, ROOMS, [], [], _site(wrong))["radios"] == []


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
    mine, robot = _heard()
    assert rc.check(mine, wrong, ROOMS, [], robot, None)["radios"] == []
