# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The drawn house's shape in positioning, each choice judged by the house's own test before use (house_shape.py).

positioning_floor_loss, positioning_heights and positioning_stairs are off by default. On, fabric_refresh's run asks
the house's own test about each: the first two on spots held out with their neighbours (fabric_judge, its rule for
"clearly better"), the stairs on the robovac's cleans replayed. Positions use only the ones it found better. The opt-in
report gets closed words and bands. Nothing here is anybody's house.
"""

from __future__ import annotations

import copy

import pytest

from custom_components.padspan_ha import fabric_refresh as fr
from custom_components.padspan_ha import house_shape as hs
from custom_components.padspan_ha import stairs_gate as sg
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests import floor_sim as fs


def _score(spots, right, loss, n=None):
    return {"spots": spots, "median_m": 1.0, "room_spots": n or spots, "rooms_right": right, "loss": loss}


def test_every_choice_is_off_by_default_and_off_nothing_is_read():
    assert hs.wanted(DEFAULT_SETTINGS) == ()
    assert DEFAULT_SETTINGS["device_heights"] == {}
    assert hs.wanted({"positioning_stairs": True, "positioning_heights": "yes"}) == ("stairs",)
    assert hs.live_of(None, {"stairs": {"use": True}}) is None


def test_clearly_better_is_the_radio_models_rule():
    k = "visits"
    before = {"own": {k: _score(20, 8, 0.50)}, "robot": {k: _score(40, 20, 0.40)}}
    assert hs.clearly_better(before, {"own": {k: _score(20, 10, 0.47)}, "robot": {k: _score(40, 20, 0.40)}}, k) == (True, "better")
    assert hs.clearly_better(before, {"own": {k: _score(20, 9, 0.49)}, "robot": {k: _score(40, 20, 0.40)}}, k) == (False, "kept")
    # The deciding set better, the other clearly worse: kept.
    assert hs.clearly_better(before, {"own": {k: _score(20, 10, 0.45)}, "robot": {k: _score(40, 15, 0.45)}}, k) == (False, "kept")
    few = {"own": {k: _score(3, 1, 0.5)}, "robot": {k: _score(5, 2, 0.4)}}
    assert hs.clearly_better(few, few, k) == (False, "too_few")


STAIRS = sg.Stairs({"fur_00000001": {"recipe": {"kind": "stairs", "params": {"to_floor": "upper"}, "width_m": 1.0, "depth_m": 2.0,
                                                "height_m": 2.8}, "floor_id": "main", "x_m": 1.0, "y_m": 1.0, "rotation": 0.0}},
                   ["main", "upper"], {"main": 0, "upper": 1})


def _clean(pattern, start=0.0):
    return [(start + 10.0 * i, f, (8.0, 6.0), "main") for i, f in enumerate(pattern)]


def test_the_stairs_are_judged_on_the_robovacs_cleans():
    flicker = [_clean(["main", "upper", "main"] * 20, start=1000.0 * c) for c in range(3)]
    got = hs.judge_stairs(flicker, STAIRS, 40.0)
    assert got["use"] is True and got["why"] == "better" and got["after"] > got["before"] and got["polls"] == 180
    assert hs.judge_stairs([_clean(["main"] * 60)] * 2, STAIRS, 40.0)["why"] == "kept"
    assert hs.judge_stairs(flicker[:1], STAIRS, 40.0)["why"] == "too_few"
    assert hs.judge_stairs(flicker, sg.Stairs({}, ["main"], {"main": 0}), 40.0)["why"] == "too_few"


def test_the_cleans_are_what_padspan_showed_each_poll_and_where_the_robovac_was():
    recs = [{"kind": "still", "id": "a", "outing": "o1", "truth": {"floor_id": "main", "x_m": 1, "y_m": 2},
             "readings": {"t0": 100.0}, "polls": [[1.0, 2.0, 3.0, "upper", "Room", None, "spatial", 0.1],
                                                  [11.0, None, None, "main", "", None, "knn", 0.1]]},
            {"kind": "outing", "id": "o1"}, {"kind": "still", "id": "b", "outing": "o1", "truth": {"floor_id": "main"},
                                             "readings": {"t0": 50.0}, "polls": [[0.0, 1.0, 1.0, "main", "Room"]]}]
    assert hs.stairs_polls(recs) == [[(50.0, "main", (1.0, 1.0), "main"), (101.0, "upper", (2.0, 3.0), "main"),
                                      (111.0, "main", None, "main")]]


def test_only_what_the_test_chose_is_used_live():
    inp = hs.Inputs(geometry={}, room_meta={}, bases={"main": 0.0, "upper": 2.8}, stack={"main": 0, "upper": 1},
                    pieces={"fur_00000001": {"recipe": {"kind": "stairs", "params": {}, "width_m": 1, "depth_m": 2, "height_m": 2.8},
                                             "floor_id": "main", "x_m": 1.0, "y_m": 1.0, "rotation": 0.0}},
                    on=("floor_loss", "heights", "stairs"))
    radio = {"floor_loss": {"use": True, "db": 6.5}, "heights": {"use": False}, "stairs": {"use": True}}
    live = hs.live_of(inp, radio)
    assert live.slabs is not None and live.slabs.db == 6.5 and live.heights is None and live.stairs is not None
    assert live.class_of("x") == "carried"
    assert hs.live_of(inp, {"floor_loss": {"use": False}}) is None
    assert hs.live_of(hs.Inputs(**{**inp.__dict__, "on": ("heights",)}), radio) is None   # chosen, but switched off
    assert inp.sig() and hs.Inputs(**{**inp.__dict__, "on": ()}).sig() == ""


def test_the_reports_words_are_all_on_the_closed_list(monkeypatch):
    sent = []
    monkeypatch.setattr("custom_components.padspan_ha.vacuum_import.count_event_daily", lambda _h, e: sent.append(e))
    monkeypatch.setattr("custom_components.padspan_ha.telemetry.bump", lambda _h, e, n=1: sent.append(e))
    k = "visits"
    for why in ("better", "kept"):
        hs.count_judged(None, {
            "floor_loss": {"why": why, "db": 3.0, "before": {"own": _score(20, 8, 0.5)}, "after": {"own": _score(20, 12, 0.4)}},
            "heights": {"why": why, "before": {"own": _score(20, 8, 0.5)}, "after": {"own": _score(20, 4, 0.6)}},
            "stairs": {"why": why, "polls": 200, "before": 150, "after": 180}})
    hs.count_judged(None, {"floor_loss": {"why": "too_few", "db": 12.0, "before": {}, "after": None}})
    hs.count(None, ["held", "held", "stairs", "lasting"])
    assert sent and all(T.event_allowed(e) for e in sent), [e for e in sent if not T.event_allowed(e)]
    assert {"floor_loss:rooms_up", "heights:rooms_down", "stairs:robovac_up", "floor_loss:db_lt4", "stairs:at_stairs"} <= set(sent)
    assert "floor_loss:db_ge10" not in sent and k
    for key in ("positioning_floor_loss", "positioning_heights", "positioning_stairs"):
        assert key in T._FEATURE_ON_ONLY


def test_with_every_choice_off_the_fabrics_run_is_what_it_was():
    house = fs.EVEN
    pts = fs.points(house, per_floor=8, days=2)
    base = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits")
    again = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits", False, None, None)
    assert base == again and not {"floor_loss", "heights", "stairs"} & set(base)


def test_switched_on_the_run_judges_each_and_makes_the_model_with_the_chosen_ones():
    house = fs.EVEN
    pts = fs.points(house, per_floor=8, days=2)
    inp = hs.Inputs(geometry=house.rooms, room_meta={}, bases={f: house.base(f) for f in house.floors},
                    stack={f: i for i, f in enumerate(house.floors)}, pieces={}, on=("floor_loss", "heights", "stairs"))
    got = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits", False, inp, [])
    assert {"floor_loss", "heights", "stairs"} <= set(got)
    assert got["floor_loss"]["why"] in ("better", "kept", "too_few") and got["floor_loss"]["holes"] is False
    assert got["stairs"]["why"] == "too_few"
    assert got["floor_loss"]["learnt"] is True or got["floor_loss"]["rows"] < 20 or got["floor_loss"]["from_fit"] in (True, False)
    # Nothing of the points changed.
    assert pts == fs.points(house, per_floor=8, days=2)


def test_moving_on_counts_a_floor_value_or_heights_newly_used():
    old = {"kind": "visits", "floor_loss": {"use": False}}
    assert fr.moved_on(old, {"kind": "visits", "floor_loss": {"use": True, "db": 5.0}}, False)
    assert fr.moved_on({"kind": "visits", "floor_loss": {"use": True, "db": 5.0}}, {"kind": "visits", "floor_loss": {"use": True, "db": 6.0}}, False)
    assert not fr.moved_on(old, {"kind": "visits", "floor_loss": {"use": False}, "stairs": {"use": True}}, False)


# ── live: a device lying away from the stairs, the floor above loud over it ────────────────────────────────────────

LOUD_ABOVE = fs.House({"a": (1.0, 1.0, "main", 1.5), "b": (1.0, 7.0, "main", 1.5), "c": (4.0, 4.0, "main", 1.5),
                       "e": (10.5, 2.0, "upper", 0.3), "f": (10.5, 6.5, "upper", 0.3)}, slab=5.0)
STAIR_WEST = {"fur_00000001": {"recipe": {"kind": "stairs", "params": {"to_floor": "upper"}, "width_m": 1.0, "depth_m": 3.0,
                                          "height_m": 2.8}, "floor_id": "main", "x_m": 6.0, "y_m": 0.6, "rotation": 90.0}}


def _coord(on: bool):
    from types import SimpleNamespace
    from custom_components.padspan_ha.const import DATA_HOUSE3D, DOMAIN
    from custom_components.padspan_ha.house3d_store import House3dStore
    settings = {"positioning_stairs": True} if on else {}
    coord = fs.coordinator(LOUD_ABOVE, settings, points=[], radio={"made": 1.0, "stairs": {"use": True}} if on else None)
    store = House3dStore.__new__(House3dStore)
    store._data = {"pieces": copy.deepcopy(STAIR_WEST)}
    coord.hass.data[DOMAIN][DATA_HOUSE3D] = store
    coord.hass.data[DOMAIN][fs.DATA_MODEL].room_meta = lambda: {}
    return coord, SimpleNamespace


@pytest.fixture(scope="module")
def lying_east():
    out = {}
    for on in (False, True):
        coord, _ns = _coord(on)
        rows = fs.walk(coord, LOUD_ABOVE, [(120, (3.0, 4.0, "main")), (1800, (10.5, 4.0, "main"))], seed=7, noise=4.0)
        out[on] = rows[12:]
    return out


def test_live_a_device_lying_away_from_the_stairs_is_held_on_its_floor(lying_east):
    """It came in on its own floor and lies at the end the floor above hears loudly: shown upstairs nearly all the
    time without the gate; with it, as long as now and then a reading still says its own floor, it stays there."""
    up = {on: sum(1 for r in rows if r.floor == "upper") for on, rows in lying_east.items()}
    assert up[False] > 0.8 * len(lying_east[False]), "the made-up house must show the problem without the gate"
    assert up[True] < 0.1 * len(lying_east[True])


def test_live_a_device_carried_up_the_stairs_changes_floor_and_one_that_missed_them_comes_right():
    coord, _ns = _coord(True)
    walked = fs.walk(coord, LOUD_ABOVE, [(300, (5.0, 4.0, "main")), (60, (6.0, 1.6, "main")), (600, (9.0, 4.0, "upper"))], seed=3)
    coord, _ns = _coord(True)
    missed = fs.walk(coord, LOUD_ABOVE, [(360, (5.0, 4.0, "main")), (600, (9.0, 4.0, "upper"))], seed=3)
    first = {name: next(r.t for r in rows if r.floor == "upper" and r.t >= 360) for name, rows in (("walked", walked), ("missed", missed))}
    assert walked[-1].floor == missed[-1].floor == "upper"
    assert first["walked"] < first["missed"], first        # at the stairs at once; away from them once it has held


@pytest.mark.parametrize("on", [("heights",), ("stairs",), ("floor_loss", "heights", "stairs")])
def test_the_watch_and_the_run_agree_on_what_the_answers_came_from(on):
    """fabric_refresh.watch makes the model again while the stored "shape" differs from what it reads now: the run must
    store exactly that, or it would be made again and again."""
    import asyncio
    from types import SimpleNamespace
    from custom_components.padspan_ha.const import DATA_HOUSE3D, DATA_SETTINGS, DOMAIN
    from custom_components.padspan_ha.house3d_store import House3dStore
    store = House3dStore.__new__(House3dStore)
    store._data = {"pieces": copy.deepcopy(STAIR_WEST)}
    st = {**DEFAULT_SETTINGS, **{hs.SWITCHES[k]: True for k in on}, "device_heights": {"a": "table"}}
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=st), DATA_HOUSE3D: store}})
    mdl = SimpleNamespace(room_geometry_m=lambda: LOUD_ABOVE.rooms, room_meta=lambda: {"main 01": {"floor_raise_m": 0.5}},
                          floor_base_elevations_m=lambda: {"main": 0.0, "upper": 2.8}, floor_stack_index=lambda: {"main": 0, "upper": 1})
    inp = asyncio.run(hs.async_inputs(hass, mdl))
    assert fr.shape_sig(hass, mdl) == "." + inp.sig() and inp.sig()
    st["positioning_heights"] = st["positioning_stairs"] = st["positioning_floor_loss"] = False
    assert fr.shape_sig(hass, mdl) == "" and asyncio.run(hs.async_inputs(hass, mdl)) is None
