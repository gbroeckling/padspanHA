# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A new owner's robot set up from its card alone (robot_lineup.py, ws_robot_setup.py; the owner, 2026-11-30): map the
floor, its saved map lined up with the floor by itself, its rooms named, its map backed up, and the Beacon program's
first clean taking several readings because the floor it reaches was seeded from that saved map.

The robot is tests/robot_fakes.FakeDreame (the owner's P10 as Tasshack's integration shows it, on the fixture's
invented floor), driven through the card's real commands and status (test_robot_dreame's house). The clean is the
Beacon program's rig (tests/robot_beacon_rig.py), which scripts its own robot: the two fakes do not share a Home
Assistant, so the chain is two parts, the second starting from the first's real end state (its link, the floor
reached it seeded, the robot's camera as it is then, and the route the fake robot drives on a clean), never a
hand-made one.
"""

from __future__ import annotations

import asyncio
import copy
import math
from types import SimpleNamespace

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_beacon_plan as P
from custom_components.padspan_ha import robot_beacon_store as BS
from custom_components.padspan_ha import robot_lineup as rl
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import ws_robot_setup as wrs
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN
from tests import robot_beacon_rig as RG
from tests.conftest import MockStore
from tests.robot_fakes import P10_TO_M, _inside
from tests.test_robot_dreame import ROOMS, _link, _p10, _ticking, _turned
from tests.test_robot_ha import _wsc
from tests.test_vacuum_import import _Maps, _Model
from tests.test_vacuum_run import _bumps, _ws

MAIN = [{"id": "main", "name": "Main floor"}]


class _Floors(_Model):
    """The model with Home Assistant's floors (ModelStore.floors)."""

    def __init__(self, floors):
        super().__init__()
        self._floors = floors

    def floors(self):
        return list(self._floors)


class _Fab:
    """The fabric's rooms (rooms_flat, and its floors' rooms as the import's empty-floor rule reads them), and the
    import's room writer (for a floor made from the robot's map)."""

    def __init__(self, rooms=None):
        self.rooms: dict = dict(rooms or {})

    @property
    def data(self):
        floors: dict = {}
        for n, g in self.rooms.items():
            floors.setdefault(g.get("floor_id") or "main", {"rooms": {}})["rooms"][n] = g
        return {"floors": floors}

    def rooms_flat(self):
        return self.rooms

    async def async_correct_room(self, floor_id, room, geometry, committed_by="correction", **kw):
        self.rooms[room] = {**geometry, "floor_id": floor_id}
        return {"ok": True}


def _owner(monkeypatch, tmp_path, *, rooms=None, floors=MAIN, **kw):
    """A new owner's house: the P10 picked, no link, the floor's rooms drawn, Home Assistant's floors, an empty plan
    store (the import's writers) and the Beacon program's store in tmp_path. kw: the robot's (saved, turn_deg, ...)."""
    h, vs, dre, _rob = _p10(monkeypatch, link=False, battery=80, saved_camera=True, **kw)
    h.config = SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p)))
    ms = _Maps()
    h.data[DOMAIN].update({DATA_MAPS: ms, DATA_MODEL: _Floors(floors), DATA_FABRIC: _Fab(ROOMS if rooms is None else rooms)})
    st = BS.BeaconStore(h)
    st.store = MockStore()
    h.data[DOMAIN][BS.DATA_STORE] = st
    started: list = []
    monkeypatch.setattr(vi.VacuumStore, "start", lambda self: started.append(True))   # Home Assistant's timers
    return SimpleNamespace(h=h, vs=vs, dre=dre, ms=ms, store=st, started=started, got=_bumps(monkeypatch))


def _status(o, rooms=True) -> dict:
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_status, o.h, rooms=rooms))
    assert conn.error is None, conn.error
    return conn.result


def _setup(o, **msg):
    return asyncio.run(_wsc(wrs.ws_robot_setup, o.h, **msg))


def _err_m(to_m: list[float], turn_deg: float) -> float:
    """How far a link puts the robot's points (in a frame turned turn_deg) from where the fixture's fit has them."""
    t = math.radians(turn_deg)
    worst = 0.0
    for x, y in ((-137, 4), (2500, -3000), (6000, 1000), (-2000, 5000)):
        nx, ny = math.cos(t) * x - math.sin(t) * y, math.sin(t) * x + math.cos(t) * y
        worst = max(worst, math.dist(vi._apply(to_m, nx, ny), vi._apply(P10_TO_M, x, y)))
    return worst


def _reached(store) -> set:
    return {tuple(c) for c in (store.data.get("reached") or {}).get("main") or []}


def _new_owner_chain(monkeypatch, tmp_path):
    """The card's steps in order, as a new owner presses them: Map this floor (its map saved in a NEW frame, turned
    90°, a little after it docks), the line-up with no press, its rooms named, its map backed up."""
    o = _owner(monkeypatch, tmp_path)
    s = _status(o)["driver"]["setup"]
    assert s["map"] == "unsaved" and s["lineup"]["state"] == "wait_saved"
    # A temporary map is never lined up from the card.
    assert _setup(o, action="lineup").error[0] == "map_not_saved" and o.vs.data["link"] is None
    o.dre.save_after_dock = 3
    assert _setup(o, action="map").error is None
    o.dre.tick(2)
    assert _status(o, rooms=False)["driver"]["setup"]["mapping"] and o.vs._mapping_run.get("seen") is True
    o.dre.set(**_turned())                                              # its map made in a frame of its own
    while o.dre.job is not None:
        o.dre.tick()
    assert not o.dre.saved and o.dre.status == "charging"               # docked, its map not saved yet
    _status(o)
    assert o.vs.data["link"] is None and not o.vs._mapping_run.get("lined")   # waits for the saved map, tries again
    o.dre.tick(3)
    assert o.dre.saved
    # Back on its dock with its map saved: the card's read lines it up, no press.
    r = _status(o)
    lk = o.vs.data["link"]
    assert lk is not None and lk["auto_linked"]["before"] is None and lk["auto_linked"]["floor_id"] == "main"
    assert lk["auto_linked"]["score"] >= rl.AUTO_SCORE and lk["robot_map_id"] == "1" and lk["kept_rooms"] is True
    assert _err_m(lk["to_m"], 90.0) < 0.3                               # in the saved map's own frame
    assert lk["enabled"] is True and o.started                          # its place and the program read from now
    assert r["driver"]["setup"]["lineup"]["state"] == "linked" and r["driver"]["setup"]["lineup"]["auto"]["score"]
    assert "robot_link:auto_linked" in o.got and len(o.ms.added) == 1
    # Seeded: the floor reached, from the saved map, once.
    assert lk["seeded"] == "1" and len(_reached(o.store)) > 500 and o.got.count("robot_dwell:seeded") == 1
    # Its rooms named, matched through the new link, then backed up.
    names = [{"segment_id": str(g["segment_id"]), "name": g["room"]} for g in r["driver"]["setup"]["names"] if g.get("room")]
    assert len(names) >= 5
    assert _setup(o, action="names", names=names).error is None
    assert {n["name"] for n in names} <= set(o.dre.names.values())
    assert o.vs.data["link"]["backup"]["map_id"] == "1" and "robot_drv:map_backed_up" in o.got
    return o


def test_a_new_owner_maps_lines_up_names_and_backs_up_from_the_card(monkeypatch, tmp_path):
    o = _new_owner_chain(monkeypatch, tmp_path)
    s = _status(o)["driver"]["setup"]
    assert s["lineup"]["state"] == "linked" and s["backup"]["map_id"] == "1" and s["map_differs"] is False
    # Undo puts back what was there (nothing) and takes the seeded floor back.
    conn = _setup(o, action="undo")
    assert conn.error is None and conn.result["done"] == {"done": "undone"}
    assert o.vs.data["link"] is None and _reached(o.store) == set() and "robot_link:auto_undone" in o.got
    assert _setup(o, action="undo").error[0] == "no_link"


def test_a_robot_that_already_has_a_saved_map_goes_straight_to_the_line_up(monkeypatch, tmp_path):
    o = _owner(monkeypatch, tmp_path, saved=True, **_turned(90.0))
    s = _status(o)["driver"]["setup"]
    assert s["map"] == "saved" and s["lineup"]["state"] == "needed" and s["lineup"]["relink"] is False
    conn = _setup(o, action="lineup")
    assert conn.error is None and conn.result["done"] == {"done": "linked", "why": None}
    lk = o.vs.data["link"]
    assert _err_m(lk["to_m"], 90.0) < 0.3 and lk["auto_linked"]["before"] is None and lk["seeded"] == "1"
    assert conn.result["driver"]["setup"]["lineup"]["state"] == "linked"
    # Nothing to do again: seeding is once a map.
    assert asyncio.run(rb.async_seed_reached(o.h, o.vs)) is False and o.got.count("robot_dwell:seeded") == 1


def test_mappings_own_import_seeds_from_a_saved_map_and_never_from_a_temporary_one(monkeypatch, tmp_path):
    for saved, want in ((False, None), (True, "1")):
        o = _owner(monkeypatch, tmp_path / str(saved), saved=saved)
        assert asyncio.run(_ws(wsv.ws_vacuum_import_preview, o.h, entity_id=o.dre.cam, floor_id="main")).error is None
        conn = asyncio.run(_ws(wsv.ws_vacuum_import_commit, o.h, floor_id="main", keep_rooms=True))
        assert conn.error is None and "replaced" not in conn.result and o.vs.data["link"]["enabled"] is False
        assert o.vs.data["link"].get("seeded") == want and bool(_reached(o.store)) is saved


def test_line_up_link_and_undo_wait_while_the_robot_cleans_or_its_beacon_clean_is_open(monkeypatch, tmp_path):
    o = _owner(monkeypatch, tmp_path, saved=True)
    asyncio.run(o.h.services.async_call("vacuum", "start", {"entity_id": o.dre.eid}, blocking=True))
    o.dre.tick()
    for action in ("lineup", "link", "undo", "make_floor"):
        assert _setup(o, action=action).error[0] == "robot_busy", action
    o.dre.set(job=None, status="charging", ha="docked", charging_status="charging", x=o.dre.dock[0], y=o.dre.dock[1])
    rb.beacon_for(o.vs).o = {"id": "bo_open"}                            # the program's clean still open on its dock
    conn = _setup(o, action="lineup")
    assert conn.error[0] == "robot_busy" and "Beacon" in conn.error[1] and o.vs.data["link"] is None
    rb.beacon_for(o.vs).o = None
    assert _setup(o, action="lineup").result["done"]["done"] == "linked"


def test_a_fit_it_is_not_sure_of_is_shown_never_linked_until_pressed(monkeypatch, tmp_path):
    """Two floors with the same rooms: the best fit has no clear margin, so the card shows it with Link it."""
    both = {**ROOMS, **{f"{n} up": {**g, "floor_id": "upper"} for n, g in ROOMS.items()}}
    o = _owner(monkeypatch, tmp_path, rooms=both, floors=MAIN + [{"id": "upper", "name": "Upper"}], saved=True)
    conn = _setup(o, action="lineup")
    assert conn.error is None and conn.result["done"] == {"done": "suggested", "why": "unclear"}
    assert o.vs.data["link"] is None and o.ms.added == [] and _reached(o.store) == set()
    lu = conn.result["driver"]["setup"]["lineup"]
    sug = lu["suggestion"]
    assert lu["state"] == "suggested" and sug["why"] == "unclear" and sug["score"] >= 0.5
    assert sug["matches"] and all({"robot_name", "room"} <= set(m) for m in sug["matches"])
    assert set(sug["rooms"]) and all(g["floor_id"] == sug["floor_id"] for g in sug["rooms"].values())
    assert len(sug["outline_m"]) >= 3 and "robot_link:lineup_suggested" in o.got
    conn = _setup(o, action="link")
    lk = o.vs.data["link"]
    assert conn.error is None and lk["floor_id"] == sug["floor_id"] and "auto_linked" not in lk
    assert "robot_link:lineup_pressed" in o.got and len(o.ms.added) == 1
    assert _setup(o, action="link").error[0] == "no_fit"                # shown once


def test_a_house_with_a_floor_that_has_no_rooms_is_never_linked_without_a_press(monkeypatch, tmp_path):
    """Its rooms on "main" only, and an upstairs Home Assistant knows with none drawn: the robot's floor may be that
    one, so the clear fit on "main" is shown for a press."""
    o = _owner(monkeypatch, tmp_path, floors=MAIN + [{"id": "up", "name": "Upstairs"}], saved=True)
    conn = _setup(o, action="lineup")
    assert conn.result["done"] == {"done": "suggested", "why": "floor_empty"} and o.vs.data["link"] is None
    assert conn.result["driver"]["setup"]["lineup"]["suggestion"]["floor_id"] == "main"


def test_the_verdict_takes_score_inside_margin_floors_and_the_link_it_must_agree_with():
    fit = {"score": 0.9, "inside": 0.95, "origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0}
    cand = {"to_m": [0.001, 0, 0, 0, 0.001, 0], "dock_pose": {"x": 0.0, "y": 0.0, "a": 0.0}}
    assert rl.verdict({"fit": fit, "second": None}, cand) is None
    assert rl.verdict({"fit": None}, cand) == "no_fit"
    assert rl.verdict({"fit": {**fit, "score": 0.45}}, cand) == "weak"
    assert rl.verdict({"fit": {**fit, "inside": 0.8}}, cand) == "weak"
    assert rl.verdict({"fit": fit, "second": 0.8}, cand) == "unclear"
    assert rl.verdict({"fit": fit, "second": 0.7}, cand) is None
    assert rl.verdict({"fit": fit}, cand, None, False) == "floor_empty"
    # The link it must agree with, in its own frame (here turned 90° with its dock at (1000, 0)): its dock in world
    # metres, and its heading there.
    c90 = [0, -0.001, 0, 0.001, 0, -1.0]
    link = {"to_m": c90, "dock_pose": {"x": 1000.0, "y": 0.0, "a": -90.0}}
    assert rl.verdict({"fit": fit}, cand, link) is None
    assert rl.verdict({"fit": fit}, cand, {**link, "to_m": [0, -0.001, 0.25, 0.001, 0, -1.0]}) is None    # 0.25 m
    assert rl.verdict({"fit": fit}, cand, {**link, "to_m": [0, -0.001, 0.5, 0.001, 0, -1.0]}) == "far"
    assert rl.verdict({"fit": fit}, cand, {**link, "dock_pose": {"x": 1000.0, "y": 0.0, "a": -85.0}}) == "far"
    assert rl.verdict({"fit": fit}, cand, {**link, "dock_pose": {"x": 1000.0, "y": 0.0, "a": None}}) == "far"
    assert rl.verdict({"fit": fit}, cand, {"to_m": c90}) == "far"                  # nothing to compare: a press


def test_no_rooms_drawn_yet_the_floor_is_made_from_the_robots_map_on_home_assistants_floor(monkeypatch, tmp_path):
    """Home Assistant's floors (the model's): one floor, "ground", not "main"; it is the one made."""
    o = _owner(monkeypatch, tmp_path, rooms={}, floors=[{"id": "ground", "name": "Ground floor"}], saved=True)
    lu = _status(o)["driver"]["setup"]["lineup"]
    assert lu["state"] == "make_floor" and lu["floors"] == [{"id": "ground", "name": "Ground floor"}]
    assert _setup(o, action="lineup").result["done"] == {"done": "make_floor", "why": None}
    conn = _setup(o, action="make_floor")
    lk = o.vs.data["link"]
    fab = o.h.data[DOMAIN][DATA_FABRIC]
    assert conn.error is None and lk["floor_id"] == "ground" and lk["enabled"] is True and len(fab.rooms) >= 5
    assert {g["floor_id"] for g in fab.rooms.values()} == {"ground"} and o.ms.added[0]["floor_id"] == "ground"
    assert "robot_link:floor_made" in o.got and conn.result["driver"]["setup"]["lineup"]["state"] == "linked"
    assert _setup(o, action="make_floor").error[0] == "no_fit"          # it has rooms now


def test_with_several_floors_the_owner_picks_which_and_a_floor_with_a_plan_is_not_offered(monkeypatch, tmp_path):
    floors = [{"id": "ground", "name": "Ground floor"}, {"id": "up", "name": "Upstairs"}, {"id": "attic", "name": "Attic"}]
    o = _owner(monkeypatch, tmp_path, rooms={}, floors=floors, saved=True)
    o.ms.data["maps"].append({"id": "plan", "floor_id": "ground"})       # a plan picture there: drawn first
    lu = _status(o)["driver"]["setup"]["lineup"]
    assert lu["state"] == "make_floor" and [f["id"] for f in lu["floors"]] == ["up", "attic"]
    assert _setup(o, action="make_floor").error[0] == "no_floor" and o.vs.data["link"] is None
    assert _setup(o, action="make_floor", floor_id="ground").error[0] == "no_floor"
    assert _setup(o, action="make_floor", floor_id="attic").error is None and o.vs.data["link"]["floor_id"] == "attic"
    # Every floor with a plan already: the way to draw rooms.
    o2 = _owner(monkeypatch, tmp_path / "b", rooms={}, saved=True)
    o2.ms.data["maps"].append({"id": "plan", "floor_id": "main"})
    assert _status(o2)["driver"]["setup"]["lineup"]["state"] == "no_rooms"


# ── PadSpan's own mapping run over a robot linked before ──

def _linked_saved(monkeypatch, tmp_path):
    """A robot with its saved map (id 1) linked through the card's line-up, its link on."""
    o = _owner(monkeypatch, tmp_path, saved=True)
    assert _setup(o, action="lineup").result["done"]["done"] == "linked"
    return o


def _remap(o, monkeypatch, *, turn: float | None, save_after_dock: int = 3, shift_m: float = 0.0):
    """Map this floor over its saved map: its new map turned `turn` degrees (None: the same frame), saved under a new
    id a few ticks after it docks; the vacuum store's tick reads it all along. shift_m moves the line-up PadSpan made
    from its dock while it mapped."""
    tick = _ticking(monkeypatch, o.h, o.vs)
    o.dre.save_after_dock = save_after_dock
    assert _setup(o, action="map").error is None
    o.dre.tick(2)
    tick()
    if turn is not None:
        o.dre.set(**_turned(turn))
        tick()
        tick()
        o.vs.data["link"]["to_m"][2] += shift_m
    while o.dre.job is not None:
        o.dre.tick()
    monkeypatch.setattr(vi, "MAPPING_DOCKED_S", 0.0)
    return tick


def test_a_re_map_over_its_saved_map_is_lined_up_once_its_new_map_shows_and_agrees(monkeypatch, tmp_path):
    o = _linked_saved(monkeypatch, tmp_path)
    first = o.vs.data["link"]
    tick = _remap(o, monkeypatch, turn=90.0)
    anchored = o.vs.data["link"]
    assert anchored is not first and anchored["anchored"]
    # Docked, its camera still showing the saved map from before the run: nothing lined up, the mark kept.
    tick()
    assert o.vs.data["link"] is anchored and o.vs._mapping_run is not None and not o.vs._mapping_run.get("lined")
    assert asyncio.run(rb.async_seed_reached(o.h, o.vs)) is False       # a line-up from its dock never seeds
    o.dre.tick(3)
    assert o.dre.saved_id == 2
    tick()
    lk = o.vs.data["link"]
    assert lk["robot_map_id"] == "2" and lk["auto_linked"]["before"]["anchored"] == anchored["anchored"]
    assert _err_m(lk["to_m"], 90.0) < 0.3 and "anchored" not in lk and o.vs._mapping_run is None
    assert lk["seeded"] == "2" and len(o.ms.added) == 2


def test_a_re_map_off_the_link_it_had_keeps_that_link_and_shows_the_fit_for_one_press(monkeypatch, tmp_path):
    o = _linked_saved(monkeypatch, tmp_path)
    tick = _remap(o, monkeypatch, turn=90.0, shift_m=1.0)
    anchored = o.vs.data["link"]
    o.dre.tick(3)
    tick()
    assert o.vs.data["link"] is anchored and o.vs._lineup["why"] == "far"
    s = _status(o)["driver"]["setup"]
    assert s["lineup"]["state"] == "suggested" and s["lineup"]["suggestion"]["why"] == "far"
    assert _setup(o, action="link").error is None and _err_m(o.vs.data["link"]["to_m"], 90.0) < 0.3


def test_a_re_map_in_the_same_frame_keeps_its_link_which_takes_the_new_saved_map(monkeypatch, tmp_path):
    o = _linked_saved(monkeypatch, tmp_path)
    lk = o.vs.data["link"]
    to_m = list(lk["to_m"])
    tick = _remap(o, monkeypatch, turn=None)
    o.dre.tick(3)
    tick()
    assert o.vs.data["link"] is lk and lk["to_m"] == to_m and lk["robot_map_id"] == "2" and lk["robot_rooms"]
    assert len(o.ms.added) == 1 and o.got.count("robot_link:auto_linked") == 1 and o.vs._mapping_run is None


# ── the floor reached, seeded ──

def test_seeding_again_takes_the_earlier_seeding_off_and_undo_takes_back_what_it_added(monkeypatch, tmp_path):
    """A line-up of a new saved map in another frame seeds the floor again: the earlier map's cells go first (never two
    frames stacked); undone, its cells go and the link put back seeds again from its own map on its next clean."""
    o = _linked_saved(monkeypatch, tmp_path)
    one = _reached(o.store)
    tick = _remap(o, monkeypatch, turn=90.0)
    # The new line-up a little off the first (0.2 m): its seeding must not leave the first one's cells beside it.
    o.dre.tick(3)
    o.h.data[DOMAIN][DATA_FABRIC] = _Fab({n: {**g, "points_m": [[x + 0.2, y] for x, y in g["points_m"]]}
                                          for n, g in ROOMS.items()})
    tick()
    two = _reached(o.store)
    assert o.vs.data["link"]["seeded"] == "2" and two != one
    seeded = {tuple(c) for c in o.store.data["seeded"]["main"]["cells"]}
    assert two == seeded and not one <= two                             # nothing of the first seeding is left
    assert _setup(o, action="undo").error is None
    assert _reached(o.store) == set() and "seeded" not in o.vs.data["link"] and "main" not in o.store.data["seeded"]


def _route(o) -> list[tuple[float, float]]:
    """The route the fake robot drives on a clean (Home Assistant's vacuum.start: every room it has, from its dock and
    home), a sample every 0.4 m, through the link into PadSpan's metres."""
    dre, to_m = o.dre, o.vs.data["link"]["to_m"]
    dre.SPEED_MM = 400.0
    asyncio.run(o.h.services.async_call("vacuum", "start", {"entity_id": dre.eid}, blocking=True))
    out = []
    while dre.job is not None:
        dre.tick()
        out.append(vi._apply(to_m, dre.x, dre.y))
    return out


def _rig_from(o, monkeypatch, tmp_path, lk: dict, reached: list, route: list) -> RG.Rig:
    """The Beacon rig over the first part's end: its link, the floor reached (what the program's store holds at the
    start), the floor's rooms, the robot's map camera as Home Assistant shows it then, and the fake robot's route."""
    rig = RG.Rig(monkeypatch, tmp_path / "rig", seed_reached=False)
    rig.hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: ROOMS)
    st = o.h.states.get(o.dre.cam)
    rig.hass.states.set(o.dre.cam, st.state, st.attributes)
    rig.lk = rig.vs.data["link"] = copy.deepcopy(lk)
    rig.store.data["reached"] = {"main": copy.deepcopy(reached)}
    monkeypatch.setattr(RG, "TRACK", route)
    return rig


async def _whole_house(rig: RG.Rig, ticks: int = 400) -> None:
    rig.eng.start()
    rig.mark(how="full", preset=None)
    rig.begin()
    for _ in range(ticks):
        await rig.tick()
        await rig.drain()


def test_the_first_clean_after_setup_takes_three_readings_or_more(monkeypatch, tmp_path):
    o = _new_owner_chain(monkeypatch, tmp_path)
    route = _route(o)
    assert len(route) > 60
    rig = _rig_from(o, monkeypatch, tmp_path, o.vs.data["link"], o.store.data["reached"]["main"], route)
    asyncio.run(_whole_house(rig))
    assert rig.eng.o["frame"] == "ok" and rig.eng.o["frame2"] is True and rig.eng.o["scope"] == "house"
    assert rig.eng.o["planned"] >= 3 and len(rig.sent("pause")) >= 3, (rig.eng.o["planned"], rig.eng.o["quiet"])
    # The same clean with the floor unseeded learns it and makes no reading (the owner's "of 1").
    bare = _rig_from(o, monkeypatch, tmp_path / "bare", o.vs.data["link"], [], route)
    asyncio.run(_whole_house(bare))
    assert len(bare.sent("pause")) == 0


def test_a_link_made_before_is_seeded_on_its_first_clean_once_both_frame_checks_pass(monkeypatch, tmp_path):
    """The owner's house: a link from its saved map made before seeding existed, its floor reached grown by one
    earlier clean along the same route (raster_add of it). Its next clean seeds the floor once its frame and its track
    check pass (against the floor reached as it was), and that clean plans from it again; a frame not ok, or a track
    off the floor (the track check fails), seeds nothing and pauses nowhere."""
    o = _new_owner_chain(monkeypatch, tmp_path)
    route = _route(o)
    lk = {k: v for k, v in o.vs.data["link"].items() if k not in ("seeded", "auto_linked")}
    bad = _rig_from(o, monkeypatch, tmp_path / "bad", lk, [], route)
    bad.robot.map_bad = "map_changed"
    asyncio.run(_whole_house(bad, 60))
    assert bad.eng.o["frame"] != "ok" and not bad.store.data["reached"]["main"] and "seeded" not in bad.lk
    # The robot's route 40 m off every room (its frame read ok, its track nowhere near the floor): the track check
    # fails before any seeding, so nothing is seeded and it never pauses.
    off = _rig_from(o, monkeypatch, tmp_path / "off", lk, [], [(x + 40.0, y) for x, y in route])
    asyncio.run(_whole_house(off, 200))
    assert off.eng.o["frame2"] is True and off.eng.o["frame"] == "moved"
    assert not off.store.data["reached"]["main"] and "seeded" not in off.lk and len(off.sent("pause")) == 0
    earlier = sorted([list(c) for c in P.raster_add(set(), route)])
    rig = _rig_from(o, monkeypatch, tmp_path / "good", lk, earlier, route)
    asyncio.run(_whole_house(rig))
    assert rig.lk["seeded"] == "1" and len(rig.store.data["reached"]["main"]) > len(earlier) + 500
    assert len(rig.sent("pause")) >= 3 and rig.counted.count("robot_dwell:seeded") == 1
    # Idempotent: the same map seeds nothing again, and the floor reached stays as it is.
    before = copy.deepcopy(rig.store.data["reached"]["main"])
    assert asyncio.run(rb.async_seed_reached(rig.hass, rig.vs, rig.lk)) is False
    assert rig.store.data["reached"]["main"] == before


def test_the_seeded_floor_keeps_off_the_walls(monkeypatch, tmp_path):
    """Seeding adds the floor the robot's centre can reach: no cell it marks lies outside the saved map's floor, and
    almost none within 0.12 m of its walls."""
    o = _owner(monkeypatch, tmp_path, saved=True)
    st = o.h.states.get(o.dre.cam)
    attrs, _ = vi.plain_attrs(st.attributes)
    tracks = vi.centre_floor(o.dre.picture(), attrs, P.ROBOT_R_M)
    pts = [p for t in tracks for p in t]
    floor = o.dre.floor()
    assert pts and all(any(_inside(x, y, poly) for poly in floor.values()) for x, y in pts)
    near = [(x, y) for x, y in pts if not any(_inside(x + dx, y + dy, poly) for poly in floor.values()
                                              for dx, dy in ((120, 0), (-120, 0), (0, 120), (0, -120)))]
    assert len(near) < 0.02 * len(pts)
