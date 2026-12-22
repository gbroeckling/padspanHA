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
                   {"main": 0, "upper": 1})


def _clean(pattern, start=0.0):
    """A clean as stairs_polls gives it, its votes as an older record's (the floor shown)."""
    return [(start + 10.0 * i, f, f, (8.0, 6.0), "main") for i, f in enumerate(pattern)]


DAY = 86400.0


def test_the_stairs_are_judged_on_the_robovacs_cleans():
    flicker = [_clean(["main", "upper", "main"] * 20, start=DAY * c) for c in range(6)]
    got = hs.judge_stairs(flicker, STAIRS, 40.0)
    assert got["use"] is True and got["why"] == "better" and got["after"] > got["before"] and got["polls"] == 360
    assert got["cleans"] == 6 and got["days"] == 6 and got["fixed"] == 120 and got["held"] == 0 and "people" not in got
    assert hs.judge_stairs([_clean(["main"] * 60, start=DAY * c) for c in range(6)], STAIRS, 40.0)["why"] == "kept"
    assert hs.judge_stairs(flicker, sg.Stairs({}, {"main": 0}), 40.0)["why"] == "too_few"


def test_the_stairs_test_needs_several_cleans_over_several_days():
    """Polls come in long runs: many polls of one clean, or of one day, are not many tests."""
    one_day = [_clean(["main", "upper", "main"] * 20, start=1000.0 * c) for c in range(6)]
    assert hs.judge_stairs(one_day, STAIRS, 40.0)["why"] == "too_few"
    few = [_clean(["main", "upper", "main"] * 60, start=DAY * c) for c in range(3)]
    assert hs.judge_stairs(few, STAIRS, 40.0)["why"] == "too_few"
    # One clean's long wrong stretch put right, the others as they were: one clean is not enough to use it.
    one_stretch = [_clean(["main"] * 20 + ["upper"] * 8 + ["main"] * 20, start=DAY * c) if c == 0 else
                   _clean(["main"] * 48, start=DAY * c) for c in range(6)]
    got = hs.judge_stairs(one_stretch, STAIRS, 40.0)
    assert got["fixed"] == 8 and got["helped"] == 1 and got["why"] == "kept"
    # Six cleans helped and four hurt: no more than chance would give (a sign test), so not used.
    assert hs.sign_p(6, 4) > hs.STAIRS_SIGN_P >= hs.sign_p(5, 0) and hs.sign_p(4, 0) > hs.STAIRS_SIGN_P


def test_the_stairs_test_starts_from_what_was_shown_and_counts_what_it_holds_back():
    """A clean that began on the wrong floor and came right: the gate holds the correction back, a cost the test
    sees as it starts from what PadSpan showed, never from the floor the robovac was truly on."""
    came_right = [_clean(["upper"] * 3 + ["main"] * 45, start=DAY * c) for c in range(6)]
    got = hs.judge_stairs(came_right, STAIRS, 40.0)
    hold_polls = int(sg.limits(40.0)[1] / 10.0)
    assert got["held"] == 6 * hold_polls and got["fixed"] == 0 and got["hurt"] == 6
    assert got["after"] < got["before"] and got["why"] == "kept"


def test_the_cleans_are_what_padspan_showed_each_poll_and_where_the_robovac_was():
    recs = [{"kind": "still", "id": "a", "outing": "o1", "truth": {"floor_id": "main", "x_m": 1, "y_m": 2},
             "readings": {"t0": 100.0}, "polls": [[1.0, 2.0, 3.0, "upper", "Room", None, "spatial", 0.1],
                                                  [11.0, None, None, "main", "", None, "knn", 0.1]]},
            {"kind": "outing", "id": "o1"}, {"kind": "still", "id": "b", "outing": "o1", "truth": {"floor_id": "main"},
                                             "readings": {"t0": 50.0}, "polls": [[0.0, 1.0, 1.0, "main", "Room"]]}]
    assert hs.stairs_polls(recs) == [[(50.0, "main", "main", (1.0, 1.0), "main"), (101.0, "upper", "upper", (2.0, 3.0), "main"),
                                      (111.0, "main", "main", None, "main")]]


def test_the_cleans_carry_the_floor_the_vote_named_and_leave_out_the_ones_the_gate_was_in():
    """A poll keeps the floor the room vote named beside the floor shown (robot_beacon._poll_into: its tenth field,
    "" for a split vote); an older poll has none and gives the floor shown. A clean with a poll recorded while the gate
    was in use (its eleventh field) is left out: its floors are the gate's already, so replaying the gate on them would
    judge the gate by itself."""
    def poll(t, shown, vote, gated=0):
        return [t, 1.0, 1.0, shown, "Room", 0.9, "knn", 0.1, None, vote, gated]
    recs = [{"kind": "pause", "id": "a", "outing": "o1", "truth": {"floor_id": "main"}, "readings": {"t0": 0.0},
             "polls": [poll(1.0, "main", "upper"), poll(2.0, "main", ""), [3.0, 1.0, 1.0, "upper", "Room", 0.9, "knn", 0.1]]},
            {"kind": "pause", "id": "b", "outing": "o2", "truth": {"floor_id": "main"}, "readings": {"t0": DAY},
             "polls": [poll(1.0, "main", "main"), poll(2.0, "main", "upper", 1)]}]
    assert hs.stairs_polls(recs) == [[(1.0, "main", "upper", (1.0, 1.0), "main"), (2.0, "main", "", (1.0, 1.0), "main"),
                                      (3.0, "upper", "upper", (1.0, 1.0), "main")]]


STAIRS_PIECES = {"fur_00000001": {"recipe": {"kind": "stairs", "params": {}, "width_m": 1, "depth_m": 2, "height_m": 2.8},
                                  "floor_id": "main", "x_m": 1.0, "y_m": 1.0, "rotation": 0.0}}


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


WALKER = "AA:00:00:00:00:52"        # a robovac's walker tag as vacuum_import keeps it: its bare address


@pytest.mark.parametrize("key, obj", [
    ("ble:aa:00:00:00:00:52", {"key": "ble:aa:00:00:00:00:52", "kind": "ble", "address": "aa:00:00:00:00:52"}),
    # An iBeacon's key names no address; its object's address is that same name, the tag's own only in all_addresses.
    ("ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:1:2",
     {"key": "ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:1:2", "kind": "ibeacon",
      "address": "ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:1:2", "all_addresses": ["aa:00:00:00:00:52"]}),
])
def test_a_robovacs_tag_is_found_under_the_key_and_addresses_live_positions_have(monkeypatch, key, obj):
    """robot_tags gives the walker's bare address; live positions ask by the object's key with its addresses
    (house_shape.addresses), and robot_beacon._estimate finds the tag's object by the same names (device_heights.find)."""
    from custom_components.padspan_ha import device_heights as dh
    from types import SimpleNamespace
    monkeypatch.setattr("custom_components.padspan_ha.robot_fleet.loaded",
                        lambda _h: [SimpleNamespace(data={"walker": {"enabled": True, "tag": WALKER}})])
    tags = hs.robot_tags(None)
    assert tags == (WALKER,)
    inp = hs.Inputs(geometry={}, room_meta={}, bases={"main": 0.0, "upper": 2.8}, stack={"main": 0, "upper": 1},
                    pieces=STAIRS_PIECES, robots=tags, on=("heights", "stairs"))
    live = hs.live_of(inp, {"heights": {"use": True}, "stairs": {"use": True}})
    assert live.class_of(key, hs.addresses(obj)) == "floor"
    assert live.heights.device_z(0.0, "main", None, None, key, None, hs.addresses(obj)) == pytest.approx(0.1)
    other = {**obj, "address": "bb:00:00:00:00:01", "all_addresses": ["bb:00:00:00:00:01"]}
    assert live.class_of(key.replace("aa:", "bb:").replace(":1:2", ":9:9"), hs.addresses(other)) == "carried"
    assert dh.find({"ble:BB:00:00:00:00:01": other, key: obj}, WALKER) == (key, obj)
    assert dh.find({"ble:BB:00:00:00:00:01": other}, WALKER) is None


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


def _inp(house, on, **kw):
    return hs.Inputs(geometry=house.rooms, room_meta={}, bases={f: house.base(f) for f in house.floors},
                     stack={f: i for i, f in enumerate(house.floors)}, pieces={}, on=on, **kw)


def test_the_model_made_with_the_shape_is_kept_apart_and_rx_is_the_one_made_without(monkeypatch):
    """Switched off, or read by an older PadSpan, "rx" must be the model positions solve with: the one made without
    the shape, exactly what the run makes with every choice off. The shaped one is kept under "shaped"."""
    from custom_components.padspan_ha import fabric_judge as fj
    house = fs.NEAREST_ABOVE
    pts = fs.points(house, per_floor=12, days=3)
    monkeypatch.setattr(fj, "choose", lambda *_a: ("visits", "better"))      # the radio model in use, whatever won
    off = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits")
    assert off["why"] != "too_few" and "rx" in off and "shaped" not in off
    monkeypatch.setattr(hs, "clearly_better", lambda *_a: (True, "better"))
    on = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits", False, _inp(house, ("floor_loss",)), [])
    assert on["floor_loss"]["use"] is True
    assert (on["rx"], on["level"], on["house"]) == (off["rx"], off["level"], off["house"])
    assert on["shaped"]["rx"] != on["rx"]


def test_switched_off_positions_solve_with_the_model_made_without_the_shape_at_once():
    """Live: the coordinator reads the shaped model while it uses the shape, and the plain one the poll after the
    choice is switched off; what an older PadSpan reads ("rx") is the plain one all along."""
    radio = {"made": 1.0, "kind": "visits", "why": "better", "house": -60.0, "level": {}, "visits": 10,
             "rx": {"a": [1.0, 2.0, 30, 0.9]}, "floor_loss": {"use": True, "db": 5.0},
             "shaped": {"rx": {"a": [3.0, 2.5, 30, 0.9]}, "level": {}, "house": -61.0}}
    coord = fs.coordinator(LOUD_ABOVE, {"positioning_floor_loss": True}, points=[], radio=radio)
    coord.hass.data[fs.DOMAIN][fs.DATA_MODEL].room_meta = lambda: {}
    fs.walk(coord, LOUD_ABOVE, [(30, (3.0, 4.0, "main"))])
    assert coord._shape is not None and coord._shape.slabs is not None
    assert coord._pl_fits["a"] == {"rssi_1m": -58.0, "n": 2.5, "points": 30}
    coord.hass.data[fs.DOMAIN][fs.DATA_SETTINGS].data["positioning_floor_loss"] = False
    fs.walk(coord, LOUD_ABOVE, [(30, (3.0, 4.0, "main"))])
    assert coord._shape is None and coord._pl_fits["a"] == {"rssi_1m": -59.0, "n": 2.0, "points": 30}
    cal = coord.hass.data[fs.DOMAIN][fs.DATA_CALIBRATION]
    assert cal._radio_fits()["a"]["rssi_1m"] == -59.0           # an older PadSpan's read: "rx"
    # Calibration → Model shows the model positions use: the shaped one only while the shape is.
    assert cal.path_loss_shown({})["a"]["rssi_1m"] == -59.0
    coord.hass.data[fs.DOMAIN][fs.DATA_SETTINGS].data["positioning_floor_loss"] = True
    assert cal.path_loss_shown({})["a"]["rssi_1m"] == -58.0


def test_the_floor_choice_is_judged_with_each_site_and_read_with_the_one_in_use(monkeypatch):
    """"floors" is judged with the plain site, as a run with every choice off judges it, so a choice switched off (or
    an older PadSpan) reads the answer that goes with the site it solves with; the one judged with the house's shape is
    kept under "shaped" and read only while the shape is in use."""
    from custom_components.padspan_ha import fabric_judge as fj
    from custom_components.padspan_ha import floor_choice as fc
    house = fs.NEAREST_ABOVE
    pts = fs.points(house, per_floor=12, days=3)
    sites = []
    real = fc.judge
    monkeypatch.setattr(fc, "judge", lambda p, s, *a, **k: sites.append(getattr(s, "slabs", None) is not None) or real(p, s, *a, **k))
    monkeypatch.setattr(fj, "choose", lambda *_a: ("visits", "better"))
    off = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits", True)
    monkeypatch.setattr(hs, "clearly_better", lambda *_a: (True, "better"))
    on = fr.work(pts, house.site(), house.rooms, [], frozenset(), "visits", True, _inp(house, ("floor_loss",)), [])
    assert sites == [False, False, True]
    assert on["floors"] == off["floors"] and on["shaped"]["floors"]
    assert hs.floors_answer(on, hs.site_chosen(on, ("floor_loss",))) is on["shaped"]["floors"]
    assert hs.floors_answer(on, hs.site_chosen(on, ())) is on["floors"]           # switched off, before the next run
    # A shaped answer with no model of its own made (too few spots for one): the plain model is the one there is.
    plain = {"rx": {"a": [1.0, 2.0, 30, 0.9]}, "house": -60.0, "shaped": {"floors": {"use": True}}}
    assert hs.made_with(plain, True) is plain


def test_switched_off_the_watch_makes_the_model_again_and_the_plain_floors_are_read_meanwhile(monkeypatch):
    from types import SimpleNamespace
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_SETTINGS, DOMAIN
    settings = SimpleNamespace(data={**DEFAULT_SETTINGS, "positioning_floor_loss": True, "positioning_floor_choice": True})
    floors = {"use": True, "why": "better", "spots": 20, "today": 10, "house": 14, "weights": [1.0]}
    cal = SimpleNamespace(data={"points": [{"id": "p"}], "radio": {
        "sig": "s", "shape": ".abc", "kind": "visits", "made": 1.0, "floor_loss": {"use": True, "db": 5.0},
        "floors": floors, "shaped": {"floors": {**floors, "house": 16}}}}, _rf_changes=0, excluded_sources=lambda: frozenset())
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: settings, DATA_CALIBRATION: cal, fr.DATA_MODEL: object()}})
    started = []
    hass.async_create_background_task = lambda coro, name: (started.append(name), coro.close())
    clock = [1000.0]
    monkeypatch.setattr(fr.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(fr, "signature", lambda *a: "s")
    real = fr.shape_sig
    monkeypatch.setattr(fr, "shape_sig", lambda h, m: ".abc" if hs.wanted(settings.data) else real(h, m))
    coord = SimpleNamespace(hass=hass)

    def polls(n=40):
        for _ in range(n):
            fr.watch(coord)
            clock[0] += 10.0
    polls()
    assert started == [] and fr.summary(hass)["floors"]["house"] == 16    # the shape in use: floors judged with it
    settings.data["positioning_floor_loss"] = False
    assert fr.summary(hass)["floors"]["house"] == 14                      # off: the plain answer at once
    polls(12)
    assert started == ["padspan_ha radio model"]                          # and the model made again


def test_the_floor_value_judged_is_one_chosen_before_the_test(monkeypatch):
    """Learnt where there are enough readings through a floor, else the prior; never the better of two picked on the
    same held-out spots."""
    from custom_components.padspan_ha import fabric_judge as fj
    house = fs.NEAREST_ABOVE
    pts = fs.points(house, per_floor=12, days=3)
    site = house.site()
    before = fj.judge(pts, site, fj.rooms(house.rooms), kinds=("visits",))
    judged = []
    real = fj.judge
    monkeypatch.setattr(fj, "judge", lambda p, s, *a, **k: judged.append(s.slabs.db) or real(p, s, *a, **k))
    got, _res = hs.judge_floor_loss(pts, site, fj.rooms(house.rooms), [], frozenset(), "visits", _inp(house, ("floor_loss",)), before)
    assert judged == [got["learnt"]] and got["db"] == got["learnt"]
    assert got["learnt"] != 10.0 or got["from_fit"] is True


def test_heights_are_judged_on_top_of_the_floor_loss_that_is_used(monkeypatch):
    """Both switched on: what runs together is judged together, heights against the site with the floor loss in it."""
    from custom_components.padspan_ha import fabric_judge as fj
    house = fs.NEAREST_ABOVE
    pts = fs.points(house, per_floor=12, days=3)
    site = house.site()
    before = fj.judge(pts, site, fj.rooms(house.rooms), kinds=("visits",))
    seen = []
    real = fj.judge
    monkeypatch.setattr(fj, "judge", lambda p, s, *a, **k: seen.append((s.slabs is not None, s.shape_heights is not None)) or real(p, s, *a, **k))
    monkeypatch.setattr(hs, "clearly_better", lambda *_a: (True, "better"))
    got, used = hs.judge_all(pts, site, house.rooms, [], frozenset(), "visits", _inp(house, ("floor_loss", "heights")), before)
    assert seen == [(True, False), (True, True)] and got["heights"]["with_floor_loss"] is True
    assert used.slabs is not None and used.shape_heights is not None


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


def _coord(on: bool, cls: str | None = None):
    """The made-up house with the stairs gate chosen by its test (on), the device of height class cls (None: as
    guessed, carried)."""
    from types import SimpleNamespace
    from custom_components.padspan_ha.const import DATA_HOUSE3D, DOMAIN
    from custom_components.padspan_ha.house3d_store import House3dStore
    settings = {"positioning_stairs": True} if on else {}
    if cls:
        settings["device_heights"] = {fs.KEY: cls}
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
        coord, _ns = _coord(on, "floor")
        rows = fs.walk(coord, LOUD_ABOVE, [(120, (3.0, 4.0, "main")), (1800, (10.5, 4.0, "main"))], seed=7, noise=4.0)
        out[on] = rows[12:]
    return out


def test_live_a_device_lying_away_from_the_stairs_is_held_on_its_floor_while_the_vote_swings(lying_east):
    """A floor-level device came in on its own floor and lies at the end the floor above hears loudly: shown upstairs nearly all the
    time without the gate; with it, the stretches the vote says upstairs for less than the hold stay downstairs. Not
    for ever: a vote that holds upstairs long enough moves it (the next test)."""
    up = {on: sum(1 for r in rows if r.floor == "upper") for on, rows in lying_east.items()}
    assert up[False] > 0.8 * len(lying_east[False]), "the made-up house must show the problem without the gate"
    assert up[True] < 0.5 * up[False], up


def test_live_a_device_upstairs_that_missed_the_stairs_gets_there_through_dropouts():
    """A floor-level device taken up away from the drawn stairs and then not heard for a poll every 90 s (less than the
    hold): a poll with no vote does not start the wait again, so it is shown upstairs about the hold after the vote
    first says so, not held downstairs for as long as the dropouts go on. Each poll's vote is kept for the Beacon
    program, and that the gate was in use for it."""
    quiet = [(float(t), float(t) + 10.0) for t in range(390, 1260, 90)]
    got = {}
    for on in (False, True):
        coord, _ns = _coord(on, "floor")
        rows = fs.walk(coord, LOUD_ABOVE, [(360, (5.0, 4.0, "main")), (900, (9.0, 4.0, "upper"))], seed=3, quiet=quiet)
        got[on] = next((r.t for r in rows if r.floor == "upper" and r.t >= 360), None)
        assert coord.vote_floor[fs.KEY] == ("upper", on)
    hold = sg.limits(40.0)[1]
    assert got[False] is not None and got[True] is not None, got
    assert got[True] - got[False] <= hold + 40.0, got


def test_live_a_robovacs_tag_waits_even_at_the_stairs(monkeypatch):
    """The made-up device is an iBeacon (fs.KEY, its address fs.ADDR only in all_addresses): named as a robovac's
    walker tag, it is class floor live, so taking it past the stairs is no reason to change floor at once; carried, the
    gate leaves it alone."""
    from types import SimpleNamespace
    path = [(300, (5.0, 4.0, "main")), (60, (6.0, 1.6, "main")), (600, (9.0, 4.0, "upper"))]
    coord, _ns = _coord(True)
    carried = fs.walk(coord, LOUD_ABOVE, path, seed=3)
    monkeypatch.setattr("custom_components.padspan_ha.robot_fleet.loaded",
                        lambda _h: [SimpleNamespace(data={"walker": {"enabled": True, "tag": fs.ADDR}})])
    coord, _ns = _coord(True)
    robovac = fs.walk(coord, LOUD_ABOVE, path, seed=3)
    first = {n: next(r.t for r in rows if r.floor == "upper" and r.t >= 360) for n, rows in (("carried", carried), ("robovac", robovac))}
    assert first["robovac"] >= first["carried"] + sg.limits(40.0)[1] - 40.0, first


def test_live_a_carried_devices_floor_change_is_not_gated_even_with_the_switch_on():
    """For now the gate is only for floor-level devices, the class its test (the robovac's cleans) measures: a
    carried device lying where the floor above is loud, its vote swinging, is shown on exactly the floors it is shown
    on without the switch, and no wait is kept for it."""
    path = [(120, (3.0, 4.0, "main")), (600, (10.5, 4.0, "main"))]
    got = {}
    for on in (False, True):
        coord, _ns = _coord(on)
        got[on] = [r.floor for r in fs.walk(coord, LOUD_ABOVE, path, seed=7, noise=4.0)]
    assert coord._shape is not None and coord._shape.stairs is not None and coord._stairs_state == {}
    assert coord.vote_floor[fs.KEY][1] is False
    assert "upper" in got[True] and got[True] == got[False]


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
    # A room redrawn or a floor raised: asked again where floor loss or heights read them; the floors' order changed:
    # also where the stairs read it (which floors a stair joins).
    was = fr.shape_sig(hass, mdl)
    for reads, change in (({"floor_loss", "heights"}, dict(room_geometry_m=lambda: {**LOUD_ABOVE.rooms, "main 00": fs.House.rooms.fget(LOUD_ABOVE)["main 01"]})),
                          ({"floor_loss", "heights"}, dict(floor_base_elevations_m=lambda: {"main": 0.0, "upper": 3.1})),
                          ({"floor_loss", "heights", "stairs"}, dict(floor_stack_index=lambda: {"main": 1, "upper": 0}))):
        other = SimpleNamespace(**{**mdl.__dict__, **change})
        assert (fr.shape_sig(hass, other) != was) == bool(reads & set(on)), change
        assert fr.shape_sig(hass, other) == "." + asyncio.run(hs.async_inputs(hass, other)).sig()
    st["positioning_heights"] = st["positioning_stairs"] = st["positioning_floor_loss"] = False
    assert fr.shape_sig(hass, mdl) == "" and asyncio.run(hs.async_inputs(hass, mdl)) is None
