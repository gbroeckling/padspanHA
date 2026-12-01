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
reached it seeded, the robot's camera as it is then), never a hand-made one.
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
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_setup as wrs
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN
from tests import robot_beacon_rig as RG
from tests.conftest import MockStore
from tests.robot_fakes import P10_TO_M
from tests.robot_beacon_world import lawnmower
from tests.test_robot_dreame import ROOMS, _p10, _ticking, _turned
from tests.test_robot_ha import _wsc
from tests.test_vacuum_import import _Maps, _Model
from tests.test_vacuum_run import _bumps, _ws


def _owner(monkeypatch, tmp_path, *, rooms=None, **kw):
    """A new owner's house: the P10 picked, no link, the floor's rooms drawn, an empty plan store (the import's
    writers) and the Beacon program's store on disk in tmp_path. kw: the robot's (saved, turn_deg, ...)."""
    h, vs, dre, _rob = _p10(monkeypatch, link=False, battery=80, saved_camera=True, **kw)
    h.config = SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p)))
    ms = _Maps()
    h.data[DOMAIN].update({DATA_MAPS: ms, DATA_MODEL: _Model()})
    if rooms is not None:
        h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: rooms)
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


def _reached(o) -> set:
    return {tuple(c) for c in (o.store.data.get("reached") or {}).get("main") or []}


def _new_owner_chain(monkeypatch, tmp_path):
    """The card's steps in order, as a new owner presses them: Map this floor (its map saved in a NEW frame, turned
    90°), the line-up with no press, its rooms named, its map backed up. Returns the house at the end."""
    o = _owner(monkeypatch, tmp_path)
    s = _status(o)["driver"]["setup"]
    assert s["map"] == "unsaved" and s["lineup"]["state"] == "wait_saved"
    # A temporary map is never lined up from the card.
    assert _setup(o, action="lineup").error[0] == "map_not_saved" and o.vs.data["link"] is None
    assert _setup(o, action="map").error is None
    o.dre.tick(2)
    assert _status(o, rooms=False)["driver"]["setup"]["mapping"] and o.vs._mapping_run.get("seen") is True
    o.dre.set(**_turned())                                              # its map made in a frame of its own
    o.dre.tick(60)
    assert o.dre.saved and o.dre.status == "charging"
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
    assert lk["seeded"] == "1" and len(_reached(o)) > 500 and o.got.count("robot_dwell:seeded") == 1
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
    assert o.vs.data["link"] is None and _reached(o) == set() and "robot_link:auto_undone" in o.got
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


def test_a_fit_it_is_not_sure_of_is_shown_never_linked_until_pressed(monkeypatch, tmp_path):
    """Two floors with the same rooms: the best fit has no clear margin, so the card shows it with Link it."""
    both = {**ROOMS, **{f"{n} up": {**g, "floor_id": "upper"} for n, g in ROOMS.items()}}
    o = _owner(monkeypatch, tmp_path, rooms=both, saved=True)
    conn = _setup(o, action="lineup")
    assert conn.error is None and conn.result["done"] == {"done": "suggested", "why": "unclear"}
    assert o.vs.data["link"] is None and o.ms.added == [] and _reached(o) == set()
    lu = conn.result["driver"]["setup"]["lineup"]
    sug = lu["suggestion"]
    assert lu["state"] == "suggested" and sug["why"] == "unclear" and sug["score"] >= 0.5
    assert sug["matches"] and all({"robot_name", "room"} <= set(m) for m in sug["matches"])
    assert set(sug["rooms"]) and all(g["floor_id"] == sug["floor_id"] for g in sug["rooms"].values())
    assert len(sug["outline_m"]) >= 3 and "robot_link:lineup_suggested" in o.got
    # Linked by the owner's press, as shown.
    conn = _setup(o, action="link")
    lk = o.vs.data["link"]
    assert conn.error is None and lk["floor_id"] == sug["floor_id"] and "auto_linked" not in lk
    assert "robot_link:lineup_pressed" in o.got and len(o.ms.added) == 1
    assert _setup(o, action="link").error[0] == "no_fit"                # shown once


def test_the_verdict_takes_score_inside_margin_and_the_line_up_from_its_dock():
    fit = {"score": 0.9, "inside": 0.95, "origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0}
    cand = {"to_m": [0.001, 0, 0, 0, 0.001, 0], "dock_pose": {"x": 0.0, "y": 0.0, "a": 0.0}}
    assert rl.verdict({"fit": fit, "second": None}, cand, None, "1") is None
    assert rl.verdict({"fit": None}, cand, None, "1") == "no_fit"
    assert rl.verdict({"fit": {**fit, "score": 0.45}}, cand, None, "1") == "weak"
    assert rl.verdict({"fit": {**fit, "inside": 0.8}}, cand, None, "1") == "weak"
    assert rl.verdict({"fit": fit, "second": 0.8}, cand, None, "1") == "unclear"
    assert rl.verdict({"fit": fit, "second": 0.7}, cand, None, "1") is None
    anchored = {"robot_map_id": "1", "anchored": {"at": "x"}, "to_m": [0.001, 0, 0.2, 0, 0.001, 0]}
    assert rl.verdict({"fit": fit}, cand, anchored, "1") is None                         # 0.2 m off: within
    assert rl.verdict({"fit": fit}, cand, {**anchored, "to_m": [0.001, 0, 0.5, 0, 0.001, 0]}, "1") == "far"
    c, s = math.cos(math.radians(5)), math.sin(math.radians(5))
    assert rl.verdict({"fit": fit}, cand, {**anchored, "to_m": [0.001 * c, -0.001 * s, 0, 0.001 * s, 0.001 * c, 0]},
                      "1") == "far"                                                     # turned 5°
    assert rl.verdict({"fit": fit}, cand, {**anchored, "robot_map_id": "7", "to_m": [1, 0, 9, 0, 1, 9]}, "1") is None


def test_no_rooms_drawn_yet_the_floor_is_made_from_the_robots_map(monkeypatch, tmp_path):
    class _Fab:
        def __init__(self):
            self.rooms: dict = {}

        def rooms_flat(self):
            return self.rooms

        async def async_correct_room(self, floor_id, room, geometry, committed_by="correction", **kw):
            self.rooms[room] = {**geometry, "floor_id": floor_id}
            return {"ok": True}
    o = _owner(monkeypatch, tmp_path, saved=True)
    o.h.data[DOMAIN][DATA_FABRIC] = fab = _Fab()
    assert _status(o)["driver"]["setup"]["lineup"]["state"] == "make_floor"
    assert _setup(o, action="lineup").result["done"] == {"done": "make_floor", "why": None}
    conn = _setup(o, action="make_floor")
    lk = o.vs.data["link"]
    assert conn.error is None and lk and lk["floor_id"] == "main" and lk["enabled"] is True and len(fab.rooms) >= 5
    assert "robot_link:floor_made" in o.got and conn.result["driver"]["setup"]["lineup"]["state"] == "linked"
    assert _setup(o, action="make_floor").error[0] == "no_fit"          # it has rooms now
    # A plan picture there already and no rooms: drawn first.
    o2 = _owner(monkeypatch, tmp_path / "b", saved=True)
    o2.h.data[DOMAIN][DATA_FABRIC] = _Fab()
    o2.h.data[DOMAIN][DATA_MAPS] = _Maps([{"id": "plan", "floor_id": "main"}])
    assert _status(o2)["driver"]["setup"]["lineup"]["state"] == "no_rooms"


def _remapped(monkeypatch, tmp_path, *, shift_m: float = 0.0):
    """The owner's P10 linked before (its dock's pose kept), Map this floor pressed, its new map made turned 90° and
    lined up from its dock while it maps; shift_m moves that dock line-up, then it docks with its map saved."""
    o = _owner(monkeypatch, tmp_path)
    from tests.test_robot_dreame import _link
    o.vs.data["link"] = _link(o.dre, dock_pose={"x": -137.0, "y": 4.0, "a": 0.0}, kept_rooms=True)
    tick = _ticking(monkeypatch, o.h, o.vs)
    assert _setup(o, action="map").error is None
    o.dre.tick(2)
    tick()
    o.dre.set(**_turned())
    tick()
    tick()
    anchored = o.vs.data["link"]
    assert anchored.get("anchored")
    anchored["to_m"][2] += shift_m
    o.dre.tick(60)
    assert o.dre.saved
    monkeypatch.setattr(vi, "MAPPING_DOCKED_S", 0.0)
    tick()
    return o, anchored


def test_padspans_own_re_map_is_lined_up_with_no_press_when_it_agrees_with_its_dock(monkeypatch, tmp_path):
    o, anchored = _remapped(monkeypatch, tmp_path)
    lk = o.vs.data["link"]
    assert lk is not anchored and lk["auto_linked"]["before"]["anchored"] == anchored["anchored"]
    assert _err_m(lk["to_m"], 90.0) < 0.3 and "anchored" not in lk and o.vs._mapping_run is None


def test_a_re_map_off_its_dock_line_up_keeps_that_and_shows_the_fit_for_one_press(monkeypatch, tmp_path):
    o, anchored = _remapped(monkeypatch, tmp_path, shift_m=1.0)
    assert o.vs.data["link"] is anchored and o.vs._lineup["why"] == "far"
    s = _status(o)["driver"]["setup"]
    assert s["lineup"]["state"] == "suggested" and s["lineup"]["suggestion"]["why"] == "far"
    assert _setup(o, action="link").error is None and _err_m(o.vs.data["link"]["to_m"], 90.0) < 0.3


# ── the Beacon program's first clean, from the floor seeded by the line-up ──

def _rig_from(o, monkeypatch, tmp_path, lk: dict, reached: list) -> RG.Rig:
    """The Beacon rig over the first part's end: its link, the floor reached (reached: what the program's store holds
    at the start), the floor's rooms and the robot's map camera as Home Assistant shows it then; a whole-house clean's
    track over the floor its saved map shows (the first part's seeding)."""
    rig = RG.Rig(monkeypatch, tmp_path / "rig", seed_reached=False)
    rig.hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: ROOMS)
    st = o.h.states.get(o.dre.cam)
    rig.hass.states.set(o.dre.cam, st.state, st.attributes)
    rig.lk = rig.vs.data["link"] = copy.deepcopy(lk)
    rig.store.data["reached"] = {"main": copy.deepcopy(reached)}
    cells = {tuple(c) for c in o.store.data["reached"]["main"]}
    track = [p for p in lawnmower(1.2, -8.4, 7.2, 0.4, lane=0.5, step=0.5) + lawnmower(1.2, 3.8, 4.4, 9.8, lane=0.5, step=0.5)
             if (math.floor(p[0] / P.RASTER_M), math.floor(p[1] / P.RASTER_M)) in cells]
    assert len(track) > 200
    monkeypatch.setattr(RG, "TRACK", track)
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
    lk, reached = o.vs.data["link"], o.store.data["reached"]["main"]
    rig = _rig_from(o, monkeypatch, tmp_path, lk, reached)
    asyncio.run(_whole_house(rig))
    assert rig.eng.o["frame"] == "ok" and rig.eng.o["scope"] == "house"
    assert rig.eng.o["planned"] >= 3 and len(rig.sent("pause")) >= 3, (rig.eng.o["planned"], rig.eng.o["quiet"])


def test_a_link_made_before_is_seeded_once_on_its_first_clean_and_never_with_its_frame_not_ok(monkeypatch, tmp_path):
    """The owner's house: a link from its saved map made before seeding existed. Its first clean's frame check found
    ok seeds the floor from it, and the clean plans from it; a frame not ok seeds nothing."""
    o = _new_owner_chain(monkeypatch, tmp_path)
    lk = {k: v for k, v in o.vs.data["link"].items() if k not in ("seeded", "auto_linked")}
    bad = _rig_from(o, monkeypatch, tmp_path / "bad", lk, [])
    bad.robot.map_bad = "map_changed"
    asyncio.run(_whole_house(bad, 30))
    assert bad.eng.o["frame"] != "ok" and not bad.store.data["reached"]["main"] and "seeded" not in bad.lk
    rig = _rig_from(o, monkeypatch, tmp_path / "good", lk, [])
    asyncio.run(_whole_house(rig))
    assert rig.lk["seeded"] == "1" and len(rig.store.data["reached"]["main"]) > 500
    assert len(rig.sent("pause")) >= 3 and rig.counted.count("robot_dwell:seeded") == 1
    # Idempotent: the same map seeds nothing again, and the floor reached stays as it is.
    before = copy.deepcopy(rig.store.data["reached"]["main"])
    assert asyncio.run(rb.async_seed_reached(rig.hass, rig.vs, rig.lk)) is False
    assert rig.store.data["reached"]["main"] == before


def test_the_seeded_floor_keeps_off_the_walls(monkeypatch, tmp_path):
    """Seeding adds the floor the robot's centre can reach: no cell it marks lies outside the saved map's floor, and
    the wall rule still holds (eligible cells have the floor reached all round them)."""
    o = _owner(monkeypatch, tmp_path, saved=True)
    st = o.h.states.get(o.dre.cam)
    attrs, _ = vi.plain_attrs(st.attributes)
    tracks = vi.centre_floor(o.dre.picture(), attrs, P.ROBOT_R_M)
    pts = [p for t in tracks for p in t]
    floor = o.dre.floor()
    from tests.robot_fakes import _inside
    assert pts and all(any(_inside(x, y, poly) for poly in floor.values()) for x, y in pts)
    # 0.17 m in from every wall of its floor (a few samples' give at the drawn wall's width).
    near = [(x, y) for x, y in pts if not any(_inside(x + dx, y + dy, poly) for poly in floor.values()
                                              for dx, dy in ((120, 0), (-120, 0), (0, 120), (0, -120)))]
    assert len(near) < 0.02 * len(pts)
