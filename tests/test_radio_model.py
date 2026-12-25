"""The radio model (radio_model.py), the one test (fabric_judge.py) and the one place that makes the model again
(fabric_refresh.py): the owner, 2026-12-11: "Make sure we are not patching everywhere, and that we have a cohesive
strategy around enhancing the location fabric", "You keep not using beacons that are portable properly", "in general
all beacons are portable, except the tv of course".

A made-up house of four rooms and six receivers; beacons of different strengths carried through it. One line per
receiver through all of them cannot say how far a reading is; the stays, each once and with its sender's own strength,
can. The same test judges every change, and the model is made again by itself when the points, a receiver or a wall
changed, and only then.
"""

from __future__ import annotations

import copy
import math
import random
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.padspan_ha import fabric_judge as fj
from custom_components.padspan_ha import fabric_refresh as fr
from custom_components.padspan_ha import radio_model as rm
from custom_components.padspan_ha import room_walk
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DOMAIN
from custom_components.padspan_ha.heldout import SpatialSite, evaluate

RX = {"a": (0.5, 0.5), "b": (11.5, 0.5), "c": (0.5, 8.5), "d": (11.5, 8.5), "e": (6.0, 4.5), "f": (6.0, 0.5)}
OFF = {"a": 0.0, "b": -6.0, "c": 4.0, "d": 0.0, "e": -3.0, "f": 2.0}
STRENGTH = {"keys": -50.0, "bag": -68.0, "phone": -59.0, "robot": -56.0}
ROOMS = {n: {"type": "poly", "floor_id": "main", "points_m": [[x, y], [x + 6, y], [x + 6, y + 4.5], [x, y + 4.5]]}
         for n, (x, y) in {"Kitchen": (0, 0), "Hall": (6, 0), "Office": (0, 4.5), "Bedroom": (6, 4.5)}.items()}


def _site(**moved):
    pos = {s: (*xy, "main") for s, xy in RX.items()}
    pos.update({s: (*xy, "main") for s, xy in moved.items()})
    return SpatialSite(positions=pos, fit_sources=set(pos), ref=-59.0, n_exp=2.5, stack_idx={"main": 0},
                       abs_z={s: 2.0 for s in pos}, floor_bases={"main": 0.0}, dev_h=1.0, max_range_m=40.0)


def _pt(i, who, x, y, rng, label=None, n=2.2, **kw):
    reads = []
    for s, (rx, ry) in RX.items():
        d = math.sqrt((x - rx) ** 2 + (y - ry) ** 2 + 1.0)
        v = STRENGTH.get(who, -59.0) + OFF[s] - 10 * n * math.log10(d) + rng.gauss(0, 1.2)
        if v > -93:
            reads.append({"source": s, "name": s, "mean_rssi": round(v, 1), "rssi_samples": [v] * 3, "sample_count": 3})
    return {"id": f"{who}{i}", "device_id": who, "label": label or who, "x_m": x, "y_m": y, "floor_id": "main", "room": "",
            "weight": 1.0, "collected_at": f"2026-11-{1 + i % 28:02d}T00:00:00+00:00", "scanner_readings": reads, **kw}


def _walked(seed=3, n=14):
    """Three portable beacons of their own strengths, each carried to spots of its own part of the house."""
    rng = random.Random(seed)
    part = {"keys": (0.6, 5.5), "bag": (6.5, 11.4), "phone": (0.6, 11.4)}
    return [_pt(i, who, rng.uniform(lo, hi), rng.uniform(0.6, 8.4), rng) for who, (lo, hi) in part.items() for i in range(n)]


def _robot(seed=5, n=40):
    rng = random.Random(seed)
    return [_pt(i, "robot", rng.uniform(0.6, 11.4), rng.uniform(0.6, 8.4), rng, label="[robot] bo_1 x") for i in range(n)]


# ── a portable beacon's stay ─────────────────────────────────────────────────

def test_fifty_copies_of_one_stay_are_one_look_at_the_place():
    rng = random.Random(1)
    copies = [_pt(i, "keys", 2.0, 2.0, rng, label="[auto] keys") for i in range(50)]
    (v,) = rm.visits(copies)
    assert len(v["ids"]) == 50 and v["w"] == 1.0 and v["auto"] and not v["robot"]
    # Carried on and set down again: another stay, and the first stays true of its place.
    assert len(rm.visits(copies + [_pt(60, "keys", 8.0, 6.0, rng)])) == 2
    # A beacon heard there only once by a receiver at the edge of its range: not part of the stay.
    copies[0]["scanner_readings"].append({"source": "far", "mean_rssi": -99.0})
    assert "far" not in rm.visits(copies)[0]["rx"]
    # A room walk's points are not where they were heard: never a stay.
    assert rm.visits([{**copies[0], "source": room_walk.SOURCE}]) == []


def test_a_stay_keeps_its_id_as_its_copies_come_and_go_and_weighs_as_it_should():
    rng = random.Random(1)
    copies = [_pt(i, "keys", 2.0, 2.0, rng, label="[auto] keys") for i in range(6)]
    a, b = rm.merged(copies)[0], rm.merged(copies[2:] + [_pt(90, "keys", 2.0, 2.0, rng, label="[auto] keys")])[0]
    assert a["id"] == b["id"] and a["id"].startswith("stay_") and len(a["ids"]) == 6 and a["weight"] == 1.0
    one = rm.merged([copies[0]])[0]
    assert one["id"] == copies[0]["id"] and one["ids"] == [copies[0]["id"]]
    # The robot's passes over one spot share its weight: together they weigh it.
    passes = [{**p, "weight": 0.25} for p in (_pt(i, "robot", 4.0, 4.0, rng, label="[robot] rr_1 x") for i in range(2))]
    assert rm.merged(passes)[0]["weight"] == 0.5 and rm.visits(passes)[0]["w"] == 0.5


def test_each_beacon_has_its_own_strength_and_one_line_for_all_has_none():
    pts, site = _walked(), _site()
    vs = rm.visits(pts)
    model = rm.solve(rm.cells(vs, rm.terms(vs, site)), site)
    lv = model["level"]
    # Strengths apart as they are (the model leans each a little on the usual one).
    assert 10 < lv["keys"] - lv["bag"] < 20 and lv["keys"] > lv["phone"] > lv["bag"]
    assert set(model["rx"]) == set(RX) and all(rm.N_MIN <= n <= rm.N_MAX for _o, n, _c in model["rx"].values())
    assert model["rx"]["c"][0] - model["rx"]["b"][0] > 6.0                   # 10 dB apart in truth
    assert rm.r_squared(vs, rm.terms(vs, site), model, "e") > 0.7
    assert rm.fits(model)["a"][0] == pytest.approx(model["house"] + model["rx"]["a"][0], abs=0.06)


def _wrong(n=12, who="keys", pinned=(2.0, 2.0), really=(10.5, 8.0), label="[auto] Keys"):
    """A pinned beacon's own points, read while it was somewhere else: keys pinned in one place and carried to another."""
    rng = random.Random(21)
    return [{**_pt(i, who, *really, rng, label=label), "id": f"auto_{who}{i}", "x_m": pinned[0], "y_m": pinned[1]} for i in range(n)]


def test_automatic_points_go_with_their_pin_and_only_those():
    """The owner's house, 2026-12-11: 513 of 690 points were the automatic points of keys, a phone and two cars,
    unpinned weeks before and still believed. With its pin gone nothing says a beacon was ever at that spot."""
    mine, robot = _walked(), [_pt(1, "robot", 3.0, 3.0, random.Random(1), label="[robot] r1 Kitchen")]
    keys, tv = _wrong(), _wrong(4, "tv", label="[auto] [TV] Samsung 8 Series")
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.data, cs.store = {"points": mine + keys + robot + tv, "model": {}}, SimpleNamespace(async_save=AsyncMock())
    assert cs.unpinned_auto({"tv": {}}) == {"keys": 12} and cs.unpinned_auto({"keys": {}, "tv": {}}) == {}
    assert cs.unpinned_auto(None) == {"keys": 12, "tv": 4}

    async def go():
        assert await cs.async_remove_auto({"keys"}) == 12 and cs.data["points"] == mine + robot + tv
        assert await cs.async_remove_auto({"keys", "phone", "robot"}) == 0       # never the owner's own, or the robot's
        assert cs.store.async_save.await_count == 1
    import asyncio
    asyncio.run(go())


def test_a_receiver_the_model_has_not_heard_is_read_at_the_houses_strength():
    """Beside the receivers of the model at the settings' own number, it sat a house's whole difference off."""
    pts, site = _walked(), _site(z=(3.0, 3.0))                          # "z": placed, and in no point
    vs = rm.visits(pts)
    model = rm.solve(rm.cells(vs, rm.terms(vs, site)), site)
    got = rm.fits(model, site)
    assert got["z"] == (model["house"], site.n_exp) and set(rm.fits(model)) == set(RX) and rm.fits(None, site) == {}
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.hass = SimpleNamespace(data={DOMAIN: {}})
    cs.data = {"points": pts, "radio": {"kind": "visits", "why": "better", "house": model["house"],
                                         "rx": {s: [*v, 0.9] for s, v in model["rx"].items()}}}
    cs._model = SimpleNamespace(scanner_positions_m=lambda: {**{s: {} for s in RX}, "z": {}})
    live = cs.path_loss_by_source()
    assert live["z"] == {"rssi_1m": model["house"], "n": 2.5, "points": 0}
    assert {s: (v["rssi_1m"], v["n"]) for s, v in live.items()} == got


# ── the one test ─────────────────────────────────────────────────────────────

def test_the_test_prefers_the_stays_model_where_beacons_differ_and_says_so_on_both_sets():
    res = fj.judge(_walked(), _site(), fj.rooms(ROOMS), readings=_robot())
    own, rob = res["own"], res["robot"]
    assert own["visits"]["loss"] < own["lines"]["loss"] - fj.MARGIN and own["visits"]["loss"] < own["default"]["loss"]
    assert rob["visits"]["rooms_right"] >= rob["lines"]["rooms_right"] and rob["visits"]["spots"] >= 35
    assert fj.choose(res, "lines") == ("visits", "better") and fj.choose(res, "visits") == ("visits", "kept")


def _s(loss, n=50):
    return {"loss": loss, "spots": n, "room_spots": n, "rooms_right": int(n * (1 - loss)), "median_m": 3.0}


def test_the_kind_in_use_stays_unless_another_is_clearly_better_and_worse_for_nobody():
    r = lambda own, rob, n=50, m=50: {"own": {k: _s(v, n) for k, v in own.items()}, "robot": {k: _s(v, m) for k, v in rob.items()}}  # noqa: E731
    assert fj.choose(r({"lines": .50, "visits": .49}, {"lines": .5, "visits": .4}), "lines") == ("lines", "kept")
    assert fj.choose(r({"lines": .50, "visits": .40}, {"lines": .5, "visits": .6}), "lines") == ("lines", "kept")
    # The best is worse on the other set, the next best is not.
    assert fj.choose(r({"lines": .50, "visits_robot": .38, "visits": .40}, {"lines": .5, "visits_robot": .6, "visits": .5}),
                     "lines") == ("visits", "better")
    # Too few of the owner's spots: the robot's decide; too few of both: as it was.
    assert fj.choose(r({"lines": .5, "visits": .6}, {"lines": .5, "visits": .4}, n=3), "lines") == ("visits", "better")
    assert fj.choose(r({"lines": .5, "visits": .1}, {"lines": .5, "visits": .1}, n=3, m=3), "lines") == ("lines", "too_few")


def test_a_change_is_judged_on_the_same_spots_before_and_after():
    pts, site, at = _walked(), _site(), fj.rooms(ROOMS)
    gone = {pts[0]["id"]}
    before = fj.judge(pts, site, at, readings=_robot(), kinds=("visits",), leave=gone)
    after = fj.judge(pts[1:], site, at, readings=_robot(), kinds=("visits",), leave=gone)
    got = fj.compared(before, after, "visits")
    assert got["n"] == sum(before[k]["visits"]["room_spots"] for k in before) and got["worse"] is False
    # A receiver moved to the wrong end of the house is worse, and says so.
    wrong = fj.moved_receivers(site, {"e": {"x_m": 0.6, "y_m": 8.4, "floor_id": "main"}, "a": {"x_m": 11, "y_m": 8}})
    bad = fj.compared(before, fj.judge(pts, wrong, at, readings=_robot(), kinds=("visits",), leave=gone), "visits")
    assert bad["worse"] is True and bad["after"] < bad["before"]
    assert site.positions["e"] == (6.0, 4.5, "main")                            # tried, never stored


def test_the_calibration_pages_test_scores_the_model_in_use():
    pts, site = _walked(), _site()
    at = fj.rooms(ROOMS)
    lines = evaluate(pts, room_at=at, site=site)["spatial"]
    site.kind = "visits"
    mine = evaluate(pts, room_at=at, site=site)["spatial"]
    assert mine["median_error_m"] < lines["median_error_m"]


# ── made again by itself ─────────────────────────────────────────────────────

def _house(points):
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.data = {"points": copy.deepcopy(points), "model": {"path_loss": {}}}
    cs.store = SimpleNamespace(async_save=AsyncMock())
    cs._rf_changes = 0
    positions = {s: {"x_m": x, "y_m": y, "z_m": 2.0, "floor_id": "main"} for s, (x, y) in RX.items()}
    walls: list = []
    mdl = SimpleNamespace(scanner_positions_m=lambda: positions, rf_barriers_m=lambda: walls, room_geometry_m=lambda: ROOMS)
    cs._model = mdl
    hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cs, DATA_MODEL: mdl}})
    cs.hass = hass

    async def _exec(fn, *a):
        return fn(*a)
    hass.async_add_executor_job = _exec
    tasks: list = []
    hass.async_create_background_task = lambda coro, name: tasks.append(coro)
    coord = SimpleNamespace(hass=hass, spatial_site=lambda src, walls=None: _site(
        **{s: (p["x_m"], p["y_m"]) for s, p in positions.items()}), update_interval=timedelta(seconds=5))
    return SimpleNamespace(hass=hass, cal=cs, coord=coord, tasks=tasks, positions=positions, walls=walls)


@pytest.fixture
def house(monkeypatch):
    h = _house(_walked())
    h.now = 1000.0
    monkeypatch.setattr(fr.time, "monotonic", lambda: h.now)

    async def _none(hass):
        return []
    monkeypatch.setattr(fr, "_readings", _none)
    h.counted = []
    from custom_components.padspan_ha import vacuum_import as vi
    monkeypatch.setattr(vi, "count_event_daily", lambda hass, w: h.counted.append(w))
    return h


async def _settle(h, seconds=fr.SETTLE_S + fr.LOOK_S):
    """The polls of so many seconds, and whatever they started."""
    end = h.now + seconds
    while h.now <= end:
        fr.watch(h.coord)
        h.now += 10.0
    n = len(h.tasks)
    while h.tasks:
        await h.tasks.pop(0)
    return n


async def test_the_model_is_made_by_itself_and_positions_use_it(house):
    before = copy.deepcopy(house.cal.data["points"])
    assert await _settle(house, fr.FIRST_S - 20) == 0                            # the house settles first
    assert await _settle(house) == 1
    r = house.cal.data["radio"]
    assert r["kind"] == "visits" and r["why"] == "better" and r["by"] == "own" and "radio_model:visits" in house.counted
    fits = house.cal.path_loss_by_source()
    assert set(fits) == set(RX) and fits["a"]["rssi_1m"] == round(r["house"] + r["rx"]["a"][0], 1)
    assert set(house.cal.data["model"]["path_loss"]) == set(RX)                  # what the Calibration page shows
    assert house.cal.data["points"] == before                                    # no point is ever changed
    assert fr.summary(house.hass)["visits"] == len(rm.visits(before))
    assert await _settle(house, 600) == 0                                        # nothing changed: not made again


async def test_any_change_to_the_fabric_makes_it_again_and_copies_of_a_stay_do_not(house):
    await _settle(house, fr.FIRST_S + 120)
    first = dict(house.cal.data["radio"])
    rng = random.Random(9)

    def changed():
        house.cal._rf_changes += 1
    # A pinned beacon's point every ten minutes: the first at a spot, then copies of it.
    house.cal.data["points"].append(_pt(1, "bag", 3.0, 3.0, rng, label="[auto] bag"))
    changed()
    assert await _settle(house) == 1
    for i in range(2, 3):
        house.cal.data["points"].append(_pt(i, "bag", 3.0, 3.0, rng, label="[auto] bag"))
        changed()
    assert await _settle(house) == 0
    # A receiver moved on the map: made again, and the guesses have changed for good.
    house.positions["e"]["x_m"] = 5.0
    assert await _settle(house) == 1
    assert house.cal.data["radio"]["since"] > first["since"]
    # A wall drawn.
    house.walls.append({"id": "w", "points_m": [[6, 0], [6, 4]], "attenuation_dbm": 6, "floor_id": "main"})
    assert await _settle(house) == 1
    # A point moved or weighed less by the owner.
    house.cal.data["points"][0]["weight"] = 0.5
    changed()
    assert await _settle(house) == 1


async def test_a_house_too_small_to_test_still_gets_its_lines_from_the_points_it_has(house):
    """Too few spots to choose a model by: what the house had stays, but lines of points no longer there are nobody's."""
    cal = house.cal
    cal.data["points"] = _walked(n=1) + _wrong(20, "tagA", (2.0, 2.0), (2.0, 2.0)) + _wrong(20, "tagB", (9.0, 6.0), (9.0, 6.0), "[auto] B")
    cal.data["model"]["path_loss"] = {"a": {"n": 2.0, "rssi_1m": -50.0, "point_count": 40, "units": "m"}}
    await _settle(house, fr.FIRST_S + 120)
    assert cal.data["radio"]["why"] == "too_few" and cal.data["model"]["path_loss"]["a"]["n"] == 2.0      # as it was
    assert await cal.async_remove_auto({"tagB"}) == 20
    assert await _settle(house, 600) == 1 and cal.data["radio"]["why"] == "too_few"
    assert cal.data["model"]["path_loss"] == cal.path_loss_lines() and "a" in cal.data["model"]["path_loss"]


async def test_a_burst_of_changes_is_one_making_once_it_is_quiet(house):
    house.now += fr.FIRST_S
    fr.watch(house.coord)
    for _ in range(6):
        house.now += fr.LOOK_S
        house.cal.data["points"][0]["weight"] = round(random.random() + 1, 3)
        house.cal._rf_changes += 1
        fr.watch(house.coord)
    assert not house.tasks
    assert await _settle(house) == 1


async def test_a_house_with_too_few_spots_keeps_what_it_had(house):
    house.cal.data["points"] = house.cal.data["points"][:4]
    lines = {"a": {"n": 2.0, "rssi_1m": -60.0, "point_count": 9, "units": "m"}}
    house.cal.data["model"]["path_loss"] = copy.deepcopy(lines)
    was = house.cal.path_loss_by_source()
    assert await _settle(house, fr.FIRST_S + 120) == 1
    assert house.cal.data["radio"]["why"] == "too_few" and house.cal.path_loss_by_source() == was == {
        "a": {"rssi_1m": -60.0, "n": 2.0, "points": 9}}
    assert house.cal.data["model"]["path_loss"] == lines


async def test_a_failure_leaves_positions_alone_and_waits(house, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(fr, "work", _boom)
    assert await _settle(house, fr.FIRST_S + 120) == 1
    assert "radio" not in house.cal.data and await _settle(house, 900) == 0
    assert await _settle(house, fr.RETRY_S) == 1


def test_only_a_real_change_of_the_guesses_resets_what_was_learnt_from_them():
    m = {"kind": "visits", "house": -60.0, "rx": {"a": [0.0, 2.0, 30, .8], "b": [1.0, 2.0, 2, .8]}}
    near = {**m, "rx": {"a": [1.5, 2.1, 31, .8], "b": [9.0, 3.0, 2, .8]}}        # b: two readings, says nothing
    assert fr.moved_on(m, near, False) is False and fr.moved_on(m, near, True) is True
    assert fr.moved_on(m, {**m, "rx": {"a": [3.5, 2.0, 30, .8]}}, False) is True
    assert fr.moved_on({"kind": "lines"}, m, False) is True


async def test_the_robots_room_corrections_stop_when_the_guesses_change(house):
    """Tighten (robot_tighten.py) learns where PadSpan's guesses are wrong; new guesses, new learning."""
    from custom_components.padspan_ha import robot_tighten as rt
    from custom_components.padspan_ha import robot_beacon_tighten as T
    dom = house.hass.data[DOMAIN]
    batch = {"v": 1, "made": 500.0, "rooms": [{"floor_id": "main", "room": "Hall", "status": "applied", "dx": 1.0, "dy": 0.0}]}
    store = SimpleNamespace(data={"held_back": []}, active_batch=lambda: batch)
    dom[rt.DATA_STORE] = store
    vs = SimpleNamespace(data={"robot": {"beacon": {"tighten": True}}})
    assert T.shifts_of(batch)                                                   # it would move guesses
    import unittest.mock as um
    with um.patch.object(rt, "tighten_on", lambda v: True), um.patch.object(rt.vi, "licensed", lambda h: True), \
            um.patch("custom_components.padspan_ha.robot_fleet.loaded", lambda h: [vs]):
        house.cal.data["radio"] = {"since": 400.0}
        rt.refresh(house.hass, vs, store)
        assert dom[rt.DATA_ACTIVE]["v"] == 1
        house.cal.data["radio"] = {"since": 600.0}
        await rt.async_fabric_changed(house.hass)
        assert rt.DATA_ACTIVE not in dom
