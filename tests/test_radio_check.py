"""I think this radio is incorrectly placed (radio_check.py; the owner, 2026-12-11: "in the background builds for a 'i
think this radio is incorrectly placed' ... This requires some smart calculations, dig deep", and "make sure none of
this creates fabric issues").

A made-up house: five receivers, readings by distance (-25 log10 d), each sender at its own level (the robot's tag,
the owner's phone 7 dB louder, at 1 m), a little noise. A receiver placed wrongly is named where the two fits agree;
one that changed on a date (re-powered: 10 dB weaker from then) is named by the step; a phone that always sees a
receiver differently from the tag (height) is named by nothing; one weak look alone is never a verdict.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from custom_components.padspan_ha import radio_check as rc
from custom_components.padspan_ha import vacuum_findings as vf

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
    return {"id": f"{who}{i}", "label": label or ("[robot] rr_1 Kitchen" if who == "robot" else "By the sofa"),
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


def test_a_receiver_placed_wrongly_is_named_where_both_fits_agree():
    rng = random.Random(7)
    runs = [_point(i, x, y, "robot", 30, rng=rng) for i, (x, y) in enumerate(_spots(25, rng))]
    pauses = [_point(100 + i, x, y, "robot", 31, rng=rng) for i, (x, y) in enumerate(_spots(25, rng))]
    mine = [_point(i, x, y, "owner", 5, rng=rng) for i, (x, y) in enumerate(_spots(30, rng))]
    out = rc.check(mine, _positions(e=(2.0, 6.5)), {}, [], runs, pauses)
    (r,) = out["radios"]
    assert r["source"] == "e" and r["kind"] == "misplaced" and r["strong"] and {"fits", "pauses"} <= set(r["agree"])
    assert math.dist((r["found"]["x_m"], r["found"]["y_m"]), RX["e"]) < 1.0       # where it really is
    assert (r["placed"]["x_m"], r["placed"]["y_m"]) == (2.0, 6.5)


def test_a_receiver_re_powered_on_a_date_is_named_by_the_step_and_when():
    rng = random.Random(11)
    weaker = {"e": -10.0}
    places = _spots(10, rng)
    old = [_point(i, x, y, "owner", 2 + i % 5, rng=rng) for i, (x, y) in enumerate(places)]            # before Nov 15
    new = [_point(50 + i, x, y, "owner", 20 + i % 5, extra=weaker, rng=rng) for i, (x, y) in enumerate(places)]
    robot = [_point(200 + i, x + 0.2, y, "robot", 40, extra=weaker, rng=rng) for i, (x, y) in enumerate(places)]
    out = rc.check(old + new, _positions(), {}, [], robot, [])
    (r,) = out["radios"]
    assert r["source"] == "e" and r["kind"] == "changed" and r["strong"] and r["agree"] == ["changed"]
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
    assert rc.check(mine, _positions(), {}, [], robot, [])["radios"] == []


def test_one_weak_look_alone_is_never_a_verdict():
    rng = random.Random(5)
    runs = [_point(i, x, y, "robot", 30, rng=rng) for i, (x, y) in enumerate(_spots(7, rng))]   # few spots: not strong
    out = rc.check([], _positions(e=(2.0, 6.5)), {}, [], runs, [])
    fits = vf.find_mistakes(runs, _positions(e=(2.0, 6.5)), {})["findings"]
    assert all(not rc._strong_fit(f) for f in fits) and out["radios"] == []


def test_walls_drawn_between_are_given_back_before_the_fit():
    # A 12 dB wall down the middle: readings across it are weaker. With the wall known, the placed receiver fits
    # (nothing named); without it, the fit is worse at the true spot.
    rng = random.Random(9)
    wall = [{"id": "w1", "floor_id": "main", "attenuation_dbm": 12.0, "points_m": [[3.0, 0.0], [3.0, 8.0]]}]

    def across(i, x, y):
        p = _point(i, x, y, "robot", 30, rng=rng)
        for r in p["scanner_readings"]:
            tx, _ty = RX[r["source"]]
            if (tx < 3.0) != (x < 3.0):
                r["mean_rssi"] -= 12.0
        return p
    runs = [across(i, x, y) for i, (x, y) in enumerate(_spots(30, rng))]
    with_wall = vf.find_mistakes(runs, _positions(), {}, walls=wall)
    assert with_wall["findings"] == []
    rms_with = {f["source"]: f["rms"] for f in with_wall["fine"]}
    rms_without = {f["source"]: f["rms"] for f in vf.find_mistakes(runs, _positions(), {})["fine"]}
    assert rms_with["e"] < rms_without["e"] - 2.0


def test_the_robot_cards_findings_are_unchanged_without_owner_points_or_walls():
    rng = random.Random(2)
    runs = [_point(i, x, y, "robot", 30, rng=rng) for i, (x, y) in enumerate(_spots(20, rng))]
    a = vf.find_mistakes(runs, _positions(e=(2.0, 6.5)), {})
    b = vf.find_mistakes(runs, _positions(e=(2.0, 6.5)), {}, owner=None, walls=None)
    assert a == b and a["findings"] and a["findings"][0]["source"] == "e"
    # One sender: the fit is the one it always was.
    xs, ys = [1.0, 2.0, 4.0, 8.0], [-45.0, -52.5, -60.1, -67.6]
    assert vf.fit(ys, xs) == vf.fit(ys, xs, None)
    lvl, n, rms = vf.fit(ys + [v + 7 for v in ys], xs + xs, ["r"] * 4 + ["o"] * 4)
    assert abs(n - vf.fit(ys, xs)[1]) < 1e-9 and abs(rms - vf.fit(ys, xs)[2]) < 1e-9


def test_the_robots_readings_alone_never_say_another_floor(monkeypatch):
    # The owner's house (2026-12-11): two receivers on the floors above and below, heard on the main floor as loud as
    # its own through split levels and an open stair, were placed right.
    fake = {"findings": [{"source": "up", "name": "Up", "kind": "other_floor", "placed": {"x_m": 1, "y_m": 1, "floor_id": "upper"},
                          "found": {"x_m": 1, "y_m": 1, "floor_id": "main"}, "spots": 300, "rms_before": None, "rms_after": 4.0}],
            "fine": [], "thin": []}
    monkeypatch.setattr(vf, "find_mistakes", lambda pts, *a, **k: fake if not k.get("owner") else {"findings": [], "fine": [], "thin": []})
    monkeypatch.setattr(rc, "changed", lambda old, new: {"up": {"step_db": -16.3, "pairs_before": 20, "pairs_after": 4,
                                                                "since": {"after": "2026-05-05T00:00:00+00:00", "before": "2026-09-05T00:00:00+00:00"}}})
    pauses = [_point(1, 2, 2, "robot", 30)]
    assert rc.check([], {"up": {"x_m": 1, "y_m": 1, "floor_id": "upper"}}, {}, [], [], pauses)["radios"] == []
