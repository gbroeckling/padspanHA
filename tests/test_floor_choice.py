# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The floor by more than the loudest receivers (floor_choice.py, positioning_floor_choice): only where a house's own
test finds it clearly better, on spots it had not seen."""

from __future__ import annotations

import random
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import fabric_refresh as fr
from custom_components.padspan_ha import floor_choice as fc
from custom_components.padspan_ha import radio_model as rm
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.presence_rules import loud_indoors, loudest_two
from tests import floor_sim as fs

ON = {"positioning_floor_choice": True}


def _judge(house, pts, **kw):
    return fc.judge(pts, house.site(), house.rooms, **{"kind": "visits", **kw})


def _made(house, pts):
    """The house as the poll holds it: the radio model from every point."""
    vs, site = rm.visits(pts), house.site()
    fits = rm.fits(rm.solve(rm.cells(vs, rm.terms(vs, site)), site), site)
    return fc.House(site, house.rooms, rm.merged(pts, copies_only=True), frozenset(), fits), fits


# ── the test ─────────────────────────────────────────────────────────────────

def test_a_house_whose_loudest_receivers_mislead_gets_the_sum_and_it_helps_on_fresh_spots():
    """Three floors, most receivers on the middle one: below and above it a device is often heard loudest there."""
    pts = fs.points(fs.THIN)
    r = _judge(fs.THIN, pts)
    assert r["use"] is True and r["why"] == "better" and r["spots"] == len(pts) and r["house"] >= r["today"] + 10
    assert all(h >= t - 1 for _n, t, h in r["by"].values())
    house, _fits = _made(fs.THIN, pts)
    rng, today, mine, n = random.Random(77), 0, 0, 0
    for _ in range(240):
        f = rng.choice(fs.THIN.floors)
        q = {s: v + rng.gauss(0.0, 3.0) for s, v in fs.THIN.heard(rng.uniform(0.5, 11.5), rng.uniform(0.5, 7.5), f).items()}
        loud = loud_indoors(loudest_two((fs.THIN.receivers[s][2], v) for s, v in q.items()), house.floors)
        got = house.scores(loud, q, tuple(r["weights"]))
        n, today, mine = n + 1, today + (max(loud, key=loud.get) == f), mine + (max(got, key=got.get) == f)
    assert mine >= today + 0.1 * n


def test_a_house_that_is_right_already_keeps_what_it_has():
    r = _judge(fs.EVEN, fs.points(fs.EVEN))
    assert r["use"] is False and r["why"] == "kept" and r["today"] == r["spots"] == r["house"]


def test_points_that_say_nothing_about_floors_are_not_believed():
    r = _judge(fs.THIN, fs.points(fs.THIN, mix_floors=True))
    assert r["use"] is False and r["why"] == "kept" and r["weights"][1:] == [0.0, 0.0]


def test_points_of_one_sitting_do_not_answer_for_each_other():
    """One tag carried round in a quarter of an hour: each spot is held out with all the others of that sitting, so there
    is nothing left to learn from or to match, and the house keeps what it had. Left in, the nearest point is right on
    nearly every spot, and it is the same tag minutes later."""
    pts = fs.points(fs.THIN, sitting=True)
    r = _judge(fs.THIN, pts)
    assert r["use"] is False and r["house"] == r["today"]


@pytest.mark.parametrize("what", ["none", "few", "one floor", "undrawn floor"])
def test_too_little_to_judge_by_keeps_exactly_todays_rule(what):
    house, pts = fs.THIN, fs.points(fs.THIN)
    geometry = house.rooms
    if what == "none":
        pts = []
    elif what == "few":
        pts = pts[:: len(pts) // 12]
    elif what == "one floor":
        pts = [p for p in pts if p["floor_id"] == "main"]
    else:
        geometry = {r: g for r, g in geometry.items() if g["floor_id"] != "basement"}     # a receiver stands there
    r = fc.judge(pts, house.site(), geometry, kind="visits")
    assert r["use"] is False and r["why"] == "too_few" and r["weights"] == list(fc.START)


def test_the_robots_exact_spots_can_only_veto():
    """They are all at floor level on one floor, so a choice that leans to that floor would shine on them."""
    house, pts = fs.THIN, fs.points(fs.THIN)
    rng, bad = random.Random(1), []
    for i in range(60):                      # spots "in the basement" heard as upstairs: the sum gets every one wrong
        x, y = rng.uniform(0.5, 11.5), rng.uniform(0.5, 7.5)
        rx = {s: v + (14.0 if house.receivers[s][2] == "basement" and i % 4 else 0.0) for s, v in house.heard(x, y, "upper").items()}
        bad.append({"id": f"r{i}", "label": f"[robot] run {i}", "device_id": "", "x_m": x, "y_m": y, "floor_id": "basement",
                    "scanner_readings": [{"source": s, "mean_rssi": v} for s, v in rx.items()]})
    r = _judge(house, pts, readings=bad)
    assert r["robot"][0] >= 40 and r["robot"][2] < r["robot"][1] and r["use"] is False and r["why"] == "kept"


def test_the_weights_lean_on_the_loudest_two_until_spots_say_otherwise():
    assert fc.learn([]) == tuple(round(v, 4) for v in fc.START)
    one = [({"main": (-11.0, -1.0, -2.0), "upper": (-12.0, -1.0, -2.0)}, "main")]
    assert fc.learn(one)[0] == pytest.approx(fc.START[0], abs=0.15)
    # Nothing but the fingerprints tells these floors apart: they get the weight, and never a negative one for the rest.
    rows = [({"main": (-11.0, -1.0, -a), "upper": (-11.0, -1.0, -b)}, "main" if a < b else "upper")
            for a, b in ((1.0, 4.0), (5.0, 2.0)) for _ in range(40)]
    w = fc.learn(rows)
    assert w[2] > 1.0 and min(w) >= 0.0


def test_the_sum_is_in_the_same_db_as_the_loudest_two():
    house, _fits = _made(fs.EVEN, fs.points(fs.EVEN))
    q = fs.EVEN.heard(3.0, 2.0, "main")
    loud = loud_indoors(loudest_two((fs.EVEN.receivers[s][2], v) for s, v in q.items()), house.floors)
    assert house.scores(loud, q, fc.START) == pytest.approx(loud)


def test_the_fit_finds_the_floor_with_the_devices_strength_unknown_and_uses_the_receivers_as_stored():
    house, _fits = _made(fs.EVEN, fs.points(fs.EVEN, shadow=0.0))
    before = dict(house.site.positions)
    for strength in (0.0, -15.0, 8.0):
        for floor in fs.EVEN.floors:
            m = house.misfits({s: v + strength for s, v in fs.EVEN.heard(7.0, 3.0, floor).items()})
            assert min(m, key=m.get) == floor
    assert house.site.positions == before
    assert house.misfits({"a": -60.0, "b": -70.0}) == {}                # two receivers fit anywhere


def test_the_match_measure_is_the_fingerprint_matchs_own():
    q, fp = {"a": -60.0, "b": -70.0, "c": -80.0}, {"a": -65.0, "b": -70.0, "d": -90.0}
    far, shared = CalibrationStore.match_distance(q, fp)
    assert shared == 2 and far == pytest.approx((2 * 2.5 ** 2 + 2 * 12.0 ** 2) / 4)
    assert CalibrationStore.match_distance(q, {"z": -60.0}) is None


# ── in use ───────────────────────────────────────────────────────────────────

def _radio(house, pts, judged):
    vs, site = rm.visits(pts), house.site()
    tm = rm.terms(vs, site)
    m = rm.solve(rm.cells(vs, tm), site)
    return {"kind": "visits", "why": "kept", "made": 1.0, "house": m["house"], "level": m["level"],
            "rx": {s: [*v, 0.5] for s, v in m["rx"].items()}, "floors": judged}


def test_devices_below_and_above_the_busy_floor_are_put_on_their_own():
    pts = fs.points(fs.THIN)
    radio = _radio(fs.THIN, pts, _judge(fs.THIN, pts))
    right = {}
    for name, settings in (("off", {}), ("on", ON)):
        n = ok = 0
        for k, spot in enumerate([(8.0, 3.0, "basement"), (9.0, 6.0, "basement"), (3.0, 6.0, "basement"), (3.0, 2.0, "upper"), (6.0, 6.0, "main")]):
            rows = fs.walk(fs.coordinator(fs.THIN, settings, points=pts, radio=radio), fs.THIN, [(900, spot)], seed=k)
            n, ok = n + len(rows), ok + sum(r.floor == spot[2] for r in rows)
        right[name] = ok / n
    assert right["on"] >= right["off"] + 0.15 and right["on"] > 0.8


def test_where_the_test_said_no_or_the_switch_is_off_nothing_is_made_and_nothing_changes():
    pts = fs.points(fs.THIN)
    yes = _judge(fs.THIN, pts)
    stays = [(600, (8.0, 3.0, "basement"))]
    plain = fs.walk(fs.coordinator(fs.THIN, {}, points=pts, radio=_radio(fs.THIN, pts, yes)), fs.THIN, stays)
    coord = fs.coordinator(fs.THIN, ON, points=pts, radio=_radio(fs.THIN, pts, {**yes, "use": False, "why": "kept"}))
    assert fs.walk(coord, fs.THIN, stays) == plain and coord._floor_house is None
    coord = fs.coordinator(fs.THIN, ON, points=pts, radio=_radio(fs.THIN, pts, yes))
    fs.walk(coord, fs.THIN, stays)
    assert coord._floor_house is not None
    coord.hass.data[DOMAIN][DATA_SETTINGS].data["positioning_floor_choice"] = False
    fs.walk(coord, fs.THIN, [(30, (8.0, 3.0, "basement"))])
    assert coord._floor_house is None


def test_the_daily_score_tests_the_choice_where_it_is_in_use():
    """location_truth's look at the owner's spots: its floors are the live rule's, so the choice's where that decides,
    each spot without the points that would answer for it."""
    from custom_components.padspan_ha import fabric_judge as fj
    from custom_components.padspan_ha import location_truth as LT
    pts = fs.points(fs.THIN)
    judged = _judge(fs.THIN, pts)

    def right(weighed):
        got = LT.spot_checks(pts, fs.THIN.site(), fj.rooms(fs.THIN.rooms), "visits", "2026-12-14", weighed=weighed)
        return sum(c["floor_ok"] for c in got), len(got)
    alone, mine = right(None), right((fs.THIN.rooms, tuple(judged["weights"])))
    assert alone == (judged["today"], len(pts)) and mine[1] == len(pts)
    assert abs(mine[0] - judged["house"]) <= 3 and mine[0] >= alone[0] + 10


def test_a_clear_choice_says_so_and_a_close_one_does_not():
    pts = fs.points(fs.THIN)
    coord = fs.coordinator(fs.THIN, {**ON, "positioning_stay_put": True}, points=pts, radio=_radio(fs.THIN, pts, _judge(fs.THIN, pts)))
    fs.walk(coord, fs.THIN, [(900, (6.0, 6.0, "main"))])
    assert coord._floor_lead[fs.KEY] > 6.0
    coord._evict_object(fs.KEY)
    assert coord._floor_lead == {}


def test_a_room_drawn_again_or_a_receiver_moved_is_used_at_the_next_poll():
    """Redrawing a room left the number of rooms as it was, and what the floors are weighed by was made from the old
    drawing until a restart."""
    from dataclasses import replace
    pts = fs.points(fs.THIN)
    coord = fs.coordinator(fs.THIN, ON, points=pts, radio=_radio(fs.THIN, pts, _judge(fs.THIN, pts)))
    fs.walk(coord, fs.THIN, [(30, (6.0, 6.0, "main"))])
    first = coord._floor_house[0]
    fs.walk(coord, fs.THIN, [(30, (6.0, 6.0, "main"))])
    assert coord._floor_house[0] is first                   # nothing changed: not made again
    model = coord.hass.data[DOMAIN]["model"]
    rooms = {r: {**g, "points_m": [[x, y / 2] for x, y in g["points_m"]]} if r == "upper 00" else g for r, g in fs.THIN.rooms.items()}
    model.room_geometry_m = lambda: rooms
    fs.walk(coord, fs.THIN, [(30, (6.0, 6.0, "main"))])
    second = coord._floor_house[0]
    assert second is not first
    model.h = replace(fs.THIN, receivers={**fs.THIN.receivers, "a": (4.0, 2.0, "basement", 2.2)})
    fs.walk(coord, fs.THIN, [(30, (6.0, 6.0, "main"))])
    assert coord._floor_house[0] is not second


def test_the_wall_correction_or_the_house_shape_changed_makes_it_again():
    """spatial_site builds the house with both (positioning_wall_materials' _wall_fix, the house_shape choices'
    _shape_of): the key the floors' house is made again by holds them."""
    import asyncio
    pts = fs.points(fs.THIN)
    coord = fs.coordinator(fs.THIN, ON, points=pts, radio=_radio(fs.THIN, pts, _judge(fs.THIN, pts)))
    fs.walk(coord, fs.THIN, [(30, (6.0, 6.0, "main"))])
    model = coord.hass.data[DOMAIN]["model"]
    first = coord._floor_house[0]
    asyncio.run(coord._async_floor_house(model))
    assert coord._floor_house[0] is first                   # nothing changed: not made again
    coord._wall_fix = {"brick": 3.0}
    asyncio.run(coord._async_floor_house(model))
    second = coord._floor_house[0]
    assert second is not first
    coord._shape_of = ("another shape",)
    asyncio.run(coord._async_floor_house(model))
    assert coord._floor_house[0] is not second


def test_the_refresh_asks_only_while_the_switch_is_on_and_once_it_is_turned_on(monkeypatch):
    pts = fs.points(fs.THIN)
    geo, site = fs.THIN.rooms, fs.THIN.site()
    assert "floors" not in fr.work(pts, site, geo, [], frozenset(), "visits")
    got = fr.work(pts, site, geo, [], frozenset(), "visits", True)
    assert got["floors"]["use"] is True
    settings = SimpleNamespace(data={"positioning_floor_choice": False})
    cal = SimpleNamespace(data={"points": pts, "radio": {"sig": "s", "kind": "visits", "made": 1.0}}, _rf_changes=0, excluded_sources=lambda: frozenset())
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: settings, DATA_CALIBRATION: cal, fr.DATA_MODEL: object()}}, async_create_background_task=None)
    started = []
    hass.async_create_background_task = lambda coro, name: (started.append(name), coro.close())
    clock = [1000.0]
    monkeypatch.setattr(fr.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(fr, "signature", lambda *a: "s")
    coord = SimpleNamespace(hass=hass)

    def polls(n=40):
        for _ in range(n):
            fr.watch(coord)
            clock[0] += 10.0
    polls()
    assert started == []                                        # nothing changed, and nobody asked about floors
    settings.data["positioning_floor_choice"] = True
    polls(12)
    assert len(started) == 1                                    # turned on: the house is asked
    cal.data["radio"]["floors"] = got["floors"]
    hass.data[DOMAIN][fr.DATA_STATE]["busy"] = False
    polls()
    assert len(started) == 1
    assert fr.summary(hass)["floors"] == {k: got["floors"][k] for k in ("use", "why", "spots", "today", "house")}
    settings.data["positioning_floor_choice"] = False
    assert "floors" not in fr.summary(hass)
    assert fr.moved_on({"kind": "visits"}, {"kind": "visits", "floors": {"use": True}}, False) is True


def test_the_report_has_its_closed_words():
    from custom_components.padspan_ha import telemetry as T
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["positioning_floor_choice"] is False and T._FEATURE_ON_ONLY["positioning_floor_choice"] == "floor_choice"
    assert all(T.event_allowed(f"floor_choice:{w}") for w in ("better", "kept", "too_few")) and not T.event_allowed("floor_choice:upper")
