"""A floor's Move carries along everything recorded in the house's metres on that floor (review of floor_stack.py,
2026-12-21), so every other press's "still as left" test and gate answers as before the move: the lofts' and stairs'
upload pose (their "lined up without doubt" gate), their Keeps' recorded room, edges and piece, a room scan's record
(its placement, a Take's outlines and placements its Undo compares), carry-along's note, Live Aboard's light runs, and
the robovac (its map, its link, the points it recorded: a floor moved whole changes no size). Two moves of a floor are
two Undos; a ledger save that fails leaves no ledger in memory. Floors pair by the house's stack, never by base heights.

The made-up house of tests/test_floor_stack.py (an upper floor drawn 40 cm east of the main floor). No real house data.
"""
from __future__ import annotations

import asyncio
import copy
import json
import math
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import fabric_truth
from custom_components.padspan_ha import floor_stack as FS
from custom_components.padspan_ha import house3d_store as H
from custom_components.padspan_ha import plan_carry as PC
from custom_components.padspan_ha import robot_beacon_store as BS
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import scan_lofts as SL
from custom_components.padspan_ha import scan_stairs as SS
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_HOUSE3D, DOMAIN
from tests.test_floor_stack import _house as stack_house
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call

_T_S1 = {"scale_x_m": 4.0, "scale_y_m": 3.0, "rotation_rad": 0.0, "shear_rad": 0.0, "origin_x_m": 1.4, "origin_y_m": 1.0, "floor_id": "upper",
         "origin_anchored": True}
_T_RV = {"scale_x_m": 12.0, "scale_y_m": 9.0, "rotation_rad": 0.0, "shear_rad": 0.0, "origin_x_m": 0.4, "origin_y_m": 0.0, "floor_id": "upper",
         "origin_anchored": True}


class _Robovac:
    """A robovac's store as robot_fleet.loaded hands it over: its data, saved whole."""
    robot_id, gone = "1", False

    def __init__(self, data):
        self.data = data

    async def async_save(self):
        pass


def _house(monkeypatch, tmp_path, disk):  # noqa: F811
    """tests/test_floor_stack.py's house, and on its upper floor: a room scan s1 left where its upload put it with a
    doubt (the lofts' gate closed), a loft and a stairs flight kept from it, its record with a Take of the Office, the
    record of a scan whose plan was deleted, carry-along's note of where the upper plan stood before, a light run, a
    robovac linked to its map rv there with two recorded points, a walker's point waiting and a Wi-Fi reading, and the
    Beacon program's survey cells on both floors (its manifest as loaded)."""
    h, conn, mdl, ms, cal = stack_house(monkeypatch, tmp_path, disk)
    office = copy.deepcopy(mdl.room_geometry_m()["Office"]["points_m"])
    bar = next(b for b in mdl.rf_barriers_m() if b.get("name") == "Office wall")
    house = h.data[DOMAIN][DATA_HOUSE3D]
    piece = copy.deepcopy(house.data["pieces"]["fur_00000001"])
    mdl.data["map_transforms"]["s1"] = dict(_T_S1)
    ms.data["maps"].append({"id": "s1", "name": "Office scan", "kind": "scan", "floor_id": "upper", "image": {"width": 400, "height": 300},
                            "room_bounds": {}, "receivers": [],
                            "scan": {"rooms": [], "placed": {"fit": False, "room": None}, "lofts_pose": SL.pose(_T_S1), "stairs_pose": SL.pose(_T_S1),
                                     "lofts": [{"n": 1, "state": "kept", "kept": {"room": "Office", "floor_id": "upper", "floor": "Upper", "made": False,
                                                                                   "outline_m": office, "barriers": [bar["id"]],
                                                                                   "barrier_points": {bar["id"]: copy.deepcopy(bar["points_m"])},
                                                                                   "barrier_records": {}, "heights": {}}}],
                                     "stairs": [{"n": 1, "state": "kept", "kept": {"piece_id": "fur_00000001", "piece": piece, "floor": "Upper", "to_floor": None}}]}})
    ms.get_map("u1")["room_bounds"] = {"Office": {"type": "poly", "points": [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]}}
    hs = _run(SH.async_get_store(h))
    took = {"state": "taken", "at": "2026-12-10T00:00:00Z", "backup_id": "bk_x", "outline_before": [[1.5, 1.1], [5.3, 1.1], [5.3, 3.9], [1.5, 3.9]],
            "outline_after": copy.deepcopy(office), "placement_before": {**_T_S1, "origin_x_m": 1.3}, "placement_after": dict(_T_S1), "note": None, "plans": []}
    hs.data[SH.KEY].update({
        "imp_00000001": {"id": "imp_00000001", "map_id": "gone", "at": "2026-12-01T00:00:00Z", "name": "Deleted scan", "floor_id": "upper",
                         "placement": {**_T_S1, "origin_x_m": 6.4}, "walls": [], "doors": [], "outlines": []},
        "imp_00000002": {"id": "imp_00000002", "map_id": "s1", "at": "2026-12-02T00:00:00Z", "name": "Office scan", "floor_id": "upper",
                         "placement": dict(_T_S1), "walls": [], "doors": [], "outlines": [], "proposal": {"rooms": {"Office": took}}}})
    t_u1 = mdl.map_transform("u1")
    mdl.data["plans_moved_from"] = {"u1": {**fabric_truth.placement_snapshot(t_u1), "origin_x_m": 0.9, "at": "2026-12-01T00:00:00Z",
                                           "stood": {"rooms": {"Office": copy.deepcopy(office), "Kitchen": copy.deepcopy(mdl.room_geometry_m()["Kitchen"]["points_m"])},
                                                     "receivers": {"EE:FF": [3.4, 2.0]}, "devices": {}, "walls": {}, "beacons": {}}}}
    assert _run(house.async_write(H.apply_edit(house.data, {"lights": {"light.office": {"z_m": 2.4, "run": {"pts": [[1.6, 1.2, 2.3], [5.0, 1.2, 2.3]],
                                                                                                         "face": "down", "loop": False}}}})))
    ms.data["maps"].append({"id": "rv", "name": "Robovac map", "floor_id": "upper", "image": {"width": 240, "height": 180, "original_filename": "vacuum_map.png"},
                            "room_bounds": {}, "receivers": []})
    mdl.data["map_transforms"]["rv"] = dict(_T_RV)
    h.data[DOMAIN][vi.DATA_VACUUM] = _Robovac({
        "link": {"enabled": True, "map_id": "rv", "floor_id": "upper", "to_m": [0.05, 0.0, 1.0, 0.0, 0.05, 1.0],
                 "dock": {"x_frac": 0.1, "y_frac": 0.1, "x_m": 2.0, "y_m": 2.0}, "fit": {"origin_x_m": 1.0, "origin_y_m": 1.0, "rotation_rad": 0.0, "score": 0.9},
                 "auto_linked": {"at": "2026-12-01T00:00:00+00:00", "floor_id": "upper",
                                 "before": {"floor_id": "upper", "map_id": "rv", "to_m": [0.05, 0.0, 0.5, 0.0, 0.05, 0.5]}}},
        "pending": [{"id": "vp_1", "x_m": 3.0, "y_m": 2.0, "floor_id": "upper"}, {"id": "vp_2", "x_m": 3.0, "y_m": 2.0, "floor_id": "main"}],
        "wifi": {"readings": [{"x_m": 3.0, "y_m": 2.5, "floor_id": "upper", "signal": -50}], "robot_ip": ""}, "fleet": []})
    bst = BS.BeaconStore.__new__(BS.BeaconStore)

    async def _keep(data):
        pass
    bst.hass, bst.data, bst._lock, bst.store = h, BS.empty_manifest(), asyncio.Lock(), SimpleNamespace(async_save=_keep)
    bst.data["survey"] = {"upper": [{"id": "upper:5:4", "x_m": 2.75, "y_m": 2.25, "room": "Office", "seq": 1, "made": "bo_1"}],
                          "main": [{"id": "main:4:4", "x_m": 2.25, "y_m": 2.25, "room": "Kitchen", "seq": 1, "made": "bo_1"}]}
    h.data[DOMAIN][BS.DATA_STORE] = bst
    return h, conn, mdl, ms, cal


def _state(h, mdl, ms, cal) -> str:
    """Everything a floor's move writes, as text: what an Undo must put back exactly."""
    return json.dumps({"t": mdl.data["map_transforms"], "notes": mdl.data.get("plans_moved_from"), "geo": mdl.room_geometry_m(), "bars": mdl.rf_barriers_m(),
                       "maps": ms.data["maps"], "cal": cal.data["points"], "h3": {k: h.data[DOMAIN][DATA_HOUSE3D].data.get(k) for k in ("pieces", "lights")},
                       "recs": h.data[DOMAIN]["scan_history"].data[SH.KEY], "robovac": h.data[DOMAIN][vi.DATA_VACUUM].data,
                       "survey": (getattr(h.data[DOMAIN].get(BS.DATA_STORE), "data", None) or {}).get("survey")}, sort_keys=True, default=str)


def _same(a, b):
    return SL._same(a, b)  # noqa: SLF001 — the lofts' Undo's own test, to the millimetre


# ═══ B1: the lofts' and stairs' gate stays closed ═════════════════════════════

def test_a_floors_move_keeps_a_scan_left_where_its_upload_put_it_not_lined_up(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    m, pose = ms.get_map("s1"), SL.pose(_T_S1)
    assert not SL._lined_up(m, mdl.map_transform("s1")) and not SS._lined_up(m, mdl.map_transform("s1"))  # noqa: SLF001
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    t = mdl.map_transform("s1")
    assert t["origin_x_m"] == pytest.approx(1.0, abs=0.03), "the scan moved with its floor"
    assert not SL._lined_up(m, t) and not SS._lined_up(m, t), "moved with the floor is not lined up by hand"  # noqa: SLF001
    assert SL._lined_up({**m, "scan": {**m["scan"], "lofts_pose": pose}}, t), "the upload's pose left behind would have opened the gate"  # noqa: SLF001
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["ok"] is True
    assert ms.get_map("s1")["scan"]["lofts_pose"] == pose == ms.get_map("s1")["scan"]["stairs_pose"] and mdl.map_transform("s1")["origin_x_m"] == 1.4


# ═══ B2: what other presses and the robovac recorded on the floor ═════════════

def test_the_keeps_the_scan_records_and_the_note_are_carried_so_their_undos_still_work(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    offer = PC.carry_plan(h, "u1")
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is True and out["moved"]["scans"] == 2 and out["moved"]["runs"] == 1
    geo, house = mdl.room_geometry_m(), h.data[DOMAIN][DATA_HOUSE3D].data
    # The lofts' Keep: its room and edge still as it left them (its Undo takes them away), the stairs' piece too.
    kept = ms.get_map("s1")["scan"]["lofts"][0]["kept"]
    bar = next(b for b in mdl.rf_barriers_m() if b.get("name") == "Office wall")
    assert _same(geo["Office"]["points_m"], kept["outline_m"]) and _same(bar["points_m"], kept["barrier_points"][bar["id"]])
    assert kept["outline_m"][0][0] == pytest.approx(1.0, abs=0.03)
    kp, now = ms.get_map("s1")["scan"]["stairs"][0]["kept"]["piece"], house["pieces"]["fur_00000001"]
    assert all(kp[k] == now[k] for k in ("floor_id", "x_m", "y_m", "rotation", "recipe")) and kp["x_m"] == pytest.approx(8.0, abs=0.03)
    # The records: one whose plan was deleted moved; the Take's outline and placement still the house's.
    recs = h.data[DOMAIN]["scan_history"].data[SH.KEY]
    assert recs["imp_00000001"]["placement"]["origin_x_m"] == pytest.approx(6.0, abs=0.03)
    took = recs["imp_00000002"]["proposal"]["rooms"]["Office"]
    assert _same(geo["Office"]["points_m"], took["outline_after"]) and fabric_truth.placements_agree(mdl.map_transform("s1"), took["placement_after"])
    # Carry-along's note: the offer still waiting is the same, moved with the floor.
    after = PC.carry_plan(h, "u1")
    assert [v for p in after["rooms"]["Office"] for v in p] == pytest.approx([v for x, y in offer["rooms"]["Office"] for v in (x - 0.4, y)], abs=0.03)
    assert after["points"]["cp_u"] == pytest.approx([offer["points"]["cp_u"][0] - 0.4, offer["points"]["cp_u"][1]], abs=0.03)
    assert mdl.data["plans_moved_from"]["u1"]["origin_x_m"] == pytest.approx(0.5, abs=0.03)
    assert mdl.data["plans_moved_from"]["u1"]["stood"]["rooms"]["Kitchen"][0] == mdl.room_geometry_m()["Kitchen"]["points_m"][0], "another floor's stay"
    # Live Aboard's light run moved with its light's floor.
    assert house["lights"]["light.office"]["run"]["pts"][0] == pytest.approx([1.2, 1.2, 2.3], abs=0.03)
    # The Take's Undo still finds the house as it left it, and puts back where it was before, in the new frame.
    u = _call(SH.ws_scan_rescan_undo, h, conn, map_id="s1", room="Office")
    assert u["ok"] is True and u["left_as_is"] == 0 and u["put_back"] == 2
    assert mdl.map_transform("s1")["origin_x_m"] == pytest.approx(0.9, abs=0.03) and mdl.room_geometry_m()["Office"]["points_m"][0][0] == pytest.approx(1.1, abs=0.03)


def test_the_robovac_moves_with_its_floor_and_undo_puts_every_part_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    was = _state(h, mdl, ms, cal)
    pv = _call(FS.ws_floor_stack_preview, h, conn, floor_id="upper")
    assert (pv["plans"], pv["points"], pv["robovac_points"], pv["robovac_maps"], pv["robovacs"], pv["scans"], pv["runs"]) == (2, 1, 1, 1, 1, 2, 1)
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is True and (out["moved"]["robovac_maps"], out["moved"]["robovac_points"], out["moved"]["robovacs"]) == (1, 1, 1)
    lk = h.data[DOMAIN][vi.DATA_VACUUM].data["link"]
    assert vi._apply(lk["to_m"], 100, 100) == pytest.approx((5.6, 6.0), abs=0.03), "a spot of its own map lands where the floor went"  # noqa: SLF001
    assert (lk["dock"]["x_m"], lk["dock"]["x_frac"], lk["fit"]["origin_x_m"]) == (pytest.approx(1.6, abs=0.03), 0.1, pytest.approx(0.6, abs=0.03))
    assert lk["auto_linked"]["before"]["to_m"][2] == pytest.approx(0.1, abs=0.03), "the link its line-up's Undo puts back, in the new frame"
    vs = h.data[DOMAIN][vi.DATA_VACUUM].data
    assert [p["x_m"] for p in vs["pending"]] == [pytest.approx(2.6, abs=0.03), 3.0] and vs["wifi"]["readings"][0]["x_m"] == pytest.approx(2.6, abs=0.03)
    assert mdl.map_transform("rv")["origin_x_m"] == pytest.approx(0.0, abs=0.03)
    assert next(p for p in cal.data["points"] if p["id"] == "cp_r")["x_m"] == pytest.approx(2.0, abs=0.03)
    survey = h.data[DOMAIN][BS.DATA_STORE].data["survey"]
    assert (survey["upper"][0]["x_m"], survey["upper"][0]["id"], survey["main"][0]["x_m"]) == (pytest.approx(2.35, abs=0.03), "upper:5:4", 2.25), \
        "the Beacon program's test spots on the floor move with it, the floor below's stay"
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["left_as_is"] == 0
    assert _state(h, mdl, ms, cal) == was, "everything as it was"


def test_two_moves_of_a_floor_are_two_undos_each_putting_its_own_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _state(h, mdl, ms, cal)
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    second = _state(h, mdl, ms, cal)
    # The second: the check made to say the floor sits 30 cm off again, down the page.
    monkeypatch.setattr(FS, "check_pair", lambda lo, up: {"lower": lo["id"], "upper": up["id"], "verdict": "offset", "source": "outline", "disagree": [],
                                                          "sources": {"outline": {"verdict": "offset", "score": 0.9, "moves_m": 0.3, "before": 0.2}},
                                                          "suggest": {"turn": 0.0, "about": [5.0, 4.0], "shift": [0.0, -0.3], "moves_m": 0.3}})
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    assert mdl.map_transform("u1")["origin_y_m"] == pytest.approx(-0.3, abs=1e-3)
    moved = _call(FS.ws_floor_stack_check, h, conn)["moved"]["upper"]
    assert len(moved) == 2 and [m["moves_m"] for m in moved][1] == 0.3 and all(m["robovac"] for m in moved) and moved[0]["lower_name"] == "Main"
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["left_as_is"] == 0 and _state(h, mdl, ms, cal) == second
    assert len(_call(FS.ws_floor_stack_check, h, conn)["moved"]["upper"]) == 1
    # A ledger kept before moves were listed (one entry) is read as a list of one.
    mdl.data[FS.LEDGER]["upper"] = mdl.data[FS.LEDGER]["upper"][0]
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["left_as_is"] == 0 and _state(h, mdl, ms, cal) == first
    assert FS.LEDGER not in mdl.data and _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["code"] == "nothing"


def test_a_piece_from_the_plans_tools_draft_never_reaches_the_file_to_be_moved():
    """Why the move leaves plan_ai_pending alone: the 3D house refuses the note on every save, so no stored piece holds
    one (only the editor's unsaved draft does)."""
    piece = {"id": "fur_00000002", "recipe": {"kind": "stairs", "params": {"shape": "straight"}, "colors": [], "width_m": 1.0, "depth_m": 3.0, "height_m": 2.7},
             "origin": "build", "label": "Stairs", "floor_id": "upper", "x_m": 1.0, "y_m": 1.0, "z_m": 0.0, "rotation": 0.0,
             "plan_ai_pending": {"session": "s", "sugs": {}}}
    with pytest.raises(H.EditError):
        H.apply_edit(H.empty(), {"pieces": {"fur_00000002": piece}})


# ═══ C5: a failed ledger save leaves no ledger in memory ═══════════════════════

def test_a_move_whose_ledger_cannot_be_saved_is_put_back_and_leaves_no_ledger(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    was = _state(h, mdl, ms, cal)
    real = mdl.store.async_save

    async def failing(data):
        if FS.LEDGER in data:
            raise OSError("disk full")
        return await real(data)
    monkeypatch.setattr(mdl.store, "async_save", failing)
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "failed"
    assert FS.LEDGER not in mdl.data, "memory keeps no ledger of a move put back"
    assert _state(h, mdl, ms, cal) == was


# ═══ C8: floors pair by the house's stack ═════════════════════════════════════

def _f(fid, storey, rooms=()):
    return {"id": fid, "name": fid.title(), "storey": storey, "rooms": list(rooms), "stairwells": [], "scans": []}


def test_floors_pair_with_the_storey_below_in_the_stack_never_with_one_beside_them():
    # Equal (or no) base heights: two floors of one storey are side by side; the floor above stands on both.
    pairs = FS.stack_pairs([_f("main", 0, [[[0, 0], [1, 0], [1, 1]]]), _f("garage", 0, [[[2, 0], [3, 0], [3, 1]]]), _f("upper", 1)])
    assert [(lo["id"], lo["name"], up["id"]) for lo, up in pairs] == [("main", "Main + Garage", "upper")] and len(pairs[0][0]["rooms"]) == 2
    # Listed in any order, a gap in the stack (an outdoor storey) skipped, a floor the stack doesn't hold left out.
    pairs = FS.stack_pairs([_f("upper", 3), _f("basement", 0), _f("main", 2), _f("new", None)])
    assert [(lo["id"], up["id"]) for lo, up in pairs] == [("basement", "main"), ("main", "upper")]
    assert FS.stack_pairs([_f("main", 0)]) == []


def test_a_mezzanine_on_the_ground_storey_is_read_with_it_whatever_its_base_height(monkeypatch, tmp_path, disk):  # noqa: F811
    """A mezzanine given the ground storey's level in Home Assistant and a base height of its own between the storeys:
    by base heights it would sit between main and upper and pair with both; by the stack it is the ground storey's."""
    h, conn, mdl, ms, cal = stack_house(monkeypatch, tmp_path, disk)
    mdl.data["floors"] = [{"id": "main", "name": "Main", "level": 0}, {"id": "mezzanine", "name": "Mezzanine", "level": 0, "base_elevation_m": 1.4},
                          {"id": "upper", "name": "Upper", "level": 1}]
    _run(mdl.fabric.async_correct_room("mezzanine", "Gallery", {"type": "poly", "points_m": [[1.5, 1.5], [3, 1.5], [3, 3], [1.5, 3]]}))
    assert [f["id"] for f in SH.floor_order(h)] == ["main", "mezzanine", "upper"], "the base heights' order"
    (pair,) = _call(FS.ws_floor_stack_check, h, conn)["pairs"]
    assert (pair["lower"], pair["lower_name"], pair["upper"], pair["verdict"]) == ("main", "Main + Mezzanine", "upper", "offset")


def test_a_scans_other_storey_is_the_floor_that_many_storeys_away_in_the_stack():
    """floors_of maps a scan of several storeys by the stack: its storey above the drawn one is every floor of the
    storey above (here two, side by side), never the next floor by base height."""
    rec = {"id": "imp_1", "map_id": "s", "floor_id": "main", "level": {"n": 0}, "other_storeys": [{"n": 1, "walls": [[0.0, 0.0, 1.0, 0.0]]}],
           "placement": {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 10.0, "scale_y_m": 10.0}, "at": "2026-12-01T00:00:00Z"}
    inp = {"floors": [{"id": "main", "name": "Main", "storey": 0}, {"id": "garage", "name": "Garage", "storey": 0},
                      {"id": "upper", "name": "Upper", "storey": 1}, {"id": "loft", "name": "Loft", "storey": 1}],
           "rooms": [], "snap": {"stored": {"imp_1": rec}, "places": {}, "maps": {}, "t": {}, "cache": None}}
    main = next(f for f in FS.floors_of(inp) if f["id"] == "main")
    assert set(main["scans"][0]["other"]) == {"upper", "loft"} and main["scans"][0]["other"]["upper"] == [[[0.0, 0.0], [10.0, 0.0]]]


# ═══ Final review: the robovac's run, its Undo field by field, a ledger kept small ═══

def _turned(monkeypatch):
    """The check made to suggest a move turned 3 degrees, so turning it back isn't always the millimetre it was."""
    monkeypatch.setattr(FS, "check_pair", lambda lo, up: {"lower": lo["id"], "upper": up["id"], "verdict": "offset", "source": "outline", "disagree": [],
                                                          "sources": {"outline": {"verdict": "offset", "score": 0.9, "moves_m": 0.4, "before": 0.2}},
                                                          "suggest": {"turn": math.radians(3), "about": [5.0, 4.0], "shift": [0.2, -0.1], "moves_m": 0.4}})


def _cleaned(h, n=60):
    """The robovac's Wi-Fi read on the move while it cleaned the upper floor (and once on the main floor)."""
    vs = h.data[DOMAIN][vi.DATA_VACUUM].data
    vs["wifi"]["moving"] = [{"kind": "moving", "ts": 1000.0 + 5 * i, "x_m": round(1.0 + 0.137 * i, 3), "y_m": round(2.0 + 0.071 * i, 3),
                             "floor_id": "upper", "room": "Office", "signal": -60 - i % 7} for i in range(n)] \
        + [{"kind": "moving", "ts": 999.0, "x_m": 1.0, "y_m": 1.0, "floor_id": "main", "room": "Kitchen", "signal": -55}]
    return vs


class _Engine:
    """A robovac's room location run engine (vacuum_run.engine_now): running from the given look at it on."""

    def __init__(self, from_look=0):
        self.looks, self.from_look, self._starting = 0, from_look, False

    @property
    def running(self):
        self.looks += 1
        return self.looks > self.from_look


def test_a_robovac_on_a_run_refuses_the_move_and_its_undo_plainly_never_ends_the_run(monkeypatch, tmp_path, disk):  # noqa: F811
    """A2: a run works through a copy of the link taken at its start, so what it records after a move or an Undo would
    land in the frame the floor left, outside the ledger. Refused plainly (its clean and its data stay whole), never
    ended; one started while the move was under way puts everything back."""
    from custom_components.padspan_ha import vacuum_run as VR
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    was = _state(h, mdl, ms, cal)
    h.data[DOMAIN][VR.DATA_RUN] = eng = _Engine()
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "robovac_running" and out["robovac"] == "Robovac 1" and _state(h, mdl, ms, cal) == was
    assert eng.looks >= 1 and h.data[DOMAIN][VR.DATA_RUN] is eng, "the run is left going"
    # Started after the first look, while the move was under way: everything put back, the same plain answer.
    h.data[DOMAIN][VR.DATA_RUN] = _Engine(from_look=1)
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "robovac_running" and _state(h, mdl, ms, cal) == was and FS.LEDGER not in mdl.data
    # Moved with no run going; a run then going refuses the Undo, nothing put back.
    h.data[DOMAIN][VR.DATA_RUN] = _Engine(from_look=10 ** 6)
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    moved = _state(h, mdl, ms, cal)
    h.data[DOMAIN][VR.DATA_RUN] = _Engine()
    out = _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "robovac_running" and _state(h, mdl, ms, cal) == moved
    h.data[DOMAIN][VR.DATA_RUN] = _Engine(from_look=10 ** 6)
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["left_as_is"] == 0 and _state(h, mdl, ms, cal) == was


def test_undo_puts_the_robovac_back_field_by_field_and_reading_by_reading(monkeypatch, tmp_path, disk):  # noqa: F811
    """B1: the robovac's link is rewritten by its own work and Wi-Fi readings are added every few seconds while it
    cleans, so whole records are never still as the move left them. Each field the move changed and each reading it
    moved goes back exactly (a turned move too). What it recorded since went through the moved link, which went back
    exactly: turned back with it (final check B2), so nothing is left in the frame the floor left."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _turned(monkeypatch)
    vs = _cleaned(h)
    want = json.loads(_state(h, mdl, ms, cal))
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    assert vs["wifi"]["moving"][3]["x_m"] != want["robovac"]["wifi"]["moving"][3]["x_m"], "moved with the floor"
    # Its own work since: the link written in place, a reading taken on the move, a walker's point.
    vs["link"]["footprint"] = {"w": 10}
    vs["link"]["backup"] = {"at": "2026-12-22 01:00", "pending": True}
    new = {"kind": "moving", "ts": 9999.0, "x_m": 4.0, "y_m": 3.0, "floor_id": "upper", "room": "Office", "signal": -50}
    vs["wifi"]["moving"].append(new)
    vs["pending"].append({"id": "vp_3", "x_m": 2.2, "y_m": 2.2, "floor_id": "upper"})
    led = mdl.data[FS.LEDGER]["upper"][-1]["move"]
    mv = (led["turn"], tuple(led["about"]), tuple(led["shift"]))
    out = _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")
    assert out["ok"] is True and out["left_as_is"] == 0 and "left_robovac" not in out
    want["robovac"]["link"].update(footprint={"w": 10}, backup={"at": "2026-12-22 01:00", "pending": True})
    nx, ny = FS._back((4.0, 3.0), mv)  # noqa: SLF001
    px, py = FS._back((2.2, 2.2), mv)  # noqa: SLF001
    want["robovac"]["wifi"]["moving"].append({**new, "x_m": nx, "y_m": ny})
    want["robovac"]["pending"].append({"id": "vp_3", "x_m": px, "y_m": py, "floor_id": "upper"})
    assert (nx, ny) != (4.0, 3.0)
    assert json.loads(_state(h, mdl, ms, cal)) == want, "every part the move moved back to the millimetre, what came since turned back with it"


def test_a_link_made_again_since_is_left_and_the_robovac_is_named(monkeypatch, tmp_path, disk):  # noqa: F811
    """B1: the link's turn and shift made again since the move (the owner lined the robovac up again): left as it is,
    and the answer names the robovac; the rest of the link and its readings go back. A reading recorded since through
    the link made again is left too, counted (final check B2)."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    vs = h.data[DOMAIN][vi.DATA_VACUUM].data
    dock = copy.deepcopy(vs["link"]["dock"])
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    vs["link"] = {**vs["link"], "to_m": [0.05, 0.0, 2.0, 0.0, 0.05, 2.0]}
    vs["wifi"]["readings"].append({"x_m": 4.0, "y_m": 3.0, "floor_id": "upper", "signal": -48})
    out = _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")
    assert out["ok"] is True and out["left_as_is"] == 2 and out["left_robovac"] == "Robovac 1"
    assert vs["link"]["to_m"] == [0.05, 0.0, 2.0, 0.0, 0.05, 2.0] and vs["link"]["dock"] == dock and vs["wifi"]["readings"][0]["x_m"] == 3.0
    assert vs["wifi"]["readings"][1] == {"x_m": 4.0, "y_m": 3.0, "floor_id": "upper", "signal": -48}


def test_the_ledger_keeps_what_undo_needs_and_only_the_newest_moves(monkeypatch, tmp_path, disk):  # noqa: F811
    """B3: the ledger lives in the model store (loaded at start, in nearly every backup): a scan record's fields and a
    robovac's link fields the move changed, each reading as a fingerprint (its place only where turning back misses
    it), never whole records or thousands of readings; and MOVES_KEPT moves a floor."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _turned(monkeypatch)
    _cleaned(h, n=400)
    h.data[DOMAIN]["scan_history"].data[SH.KEY]["imp_00000002"]["s3"] = {"walls": [{"w": [0.1, 0.1, 0.9, 0.1], "top": 2.4}] * 300}
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    (led,) = mdl.data[FS.LEDGER]["upper"]
    mine = [it for it in led["items"] if it["store"] == FS.RECORDS or it["store"].startswith(FS.ROBOVAC)]
    assert mine and all("before" not in it for it in mine)
    rec = next(it for it in mine if it["path"] == [SH.KEY, "imp_00000002"])
    assert sorted(f["at"][0] for f in rec["fields"]) == ["placement", "proposal"] and "s3" not in json.dumps(rec)
    link = next(it for it in mine if it["path"] == ["link"])
    assert {tuple(f["at"]) for f in link["fields"]} == {("to_m",), ("dock",), ("fit",), ("auto_linked", "before")}
    moving = next(it for it in mine if it["path"] == ["wifi", "moving"])
    assert len(moving["entries"]) == 400 and all(len(e) in (1, 3) for e in moving["entries"])
    assert len(json.dumps(moving)) < 400 * 40, "a fingerprint a reading, not the reading"
    for _ in range(FS.MOVES_KEPT + 1):
        assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    assert len(mdl.data[FS.LEDGER]["upper"]) == FS.MOVES_KEPT


def test_a_floors_move_and_its_undo_hold_the_scan_records_lock(monkeypatch, tmp_path, disk):  # noqa: F811
    """C: a Take or a scan's answer meanwhile would work on the floor where it was and write after the move."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    held = []

    async def look(hass, floor_id, *a):
        held.append(SH._lock(hass).locked())  # noqa: SLF001
        return {"ok": True}
    monkeypatch.setattr(FS, "move_floor", look)
    monkeypatch.setattr(FS, "undo", look)
    _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")
    assert held == [True, True]


# ═══ Final check, 2026-12-22: the Beacon program's clean, the robovac written at once ═══

def _meanwhile(monkeypatch, do):
    """`do` run while the move is under way: after the plans moved, before anything of the robovac."""
    real = PC.write_moves

    async def wrapped(*a, **k):
        do()
        return await real(*a, **k)
    monkeypatch.setattr(PC, "write_moves", wrapped)


def test_a_robovac_cleaning_with_the_beacon_program_refuses_the_move_and_its_undo_plainly(monkeypatch, tmp_path, disk):  # noqa: F811
    """A1: the program records each pause and still through the link of the moment into its own store, which no move
    carries: a move or an Undo under its clean would leave them in the frame the floor left. Refused plainly while its
    clean is open, never ended; one opening while the move is under way puts everything back, the reading the robovac
    recorded meanwhile kept (C2: no robovac is written before every one is looked at)."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    rv = h.data[DOMAIN][vi.DATA_VACUUM]
    was = _state(h, mdl, ms, cal)
    rv._beacon = SimpleNamespace(o=None, closing={"bo_0"})                   # a clean ended, its write-up still going
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "robovac_running" and _state(h, mdl, ms, cal) == was
    rv._beacon = SimpleNamespace(o={"id": "bo_1"})
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "robovac_running" and out["robovac"] == "Robovac 1" and _state(h, mdl, ms, cal) == was
    assert rv._beacon.o == {"id": "bo_1"}, "the clean is left going"
    rv._beacon.o = None
    new = {"x_m": 4.0, "y_m": 3.0, "floor_id": "upper", "signal": -48}

    def opens():
        rv.data["wifi"]["readings"].append(dict(new))
        rv._beacon.o = {"id": "bo_2"}
    real = PC.write_moves
    _meanwhile(monkeypatch, opens)
    out = _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")
    want = json.loads(was)
    want["robovac"]["wifi"]["readings"].append(new)
    assert out["ok"] is False and out["code"] == "robovac_running" and FS.LEDGER not in mdl.data
    assert json.loads(_state(h, mdl, ms, cal)) == want, "everything put back, the reading recorded meanwhile kept where it was"
    monkeypatch.setattr(PC, "write_moves", real)
    rv._beacon.o = None
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    moved = _state(h, mdl, ms, cal)
    rv._beacon.o = {"id": "bo_3"}
    out = _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "robovac_running" and _state(h, mdl, ms, cal) == moved
    rv._beacon.o = None
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["left_as_is"] == 0
    assert json.loads(_state(h, mdl, ms, cal)) == want


def test_readings_kept_and_dropped_while_the_floor_moved_each_go_back_to_their_own_spot(monkeypatch, tmp_path, disk):  # noqa: F811
    """B1: the robovac's Wi-Fi readings on the move are capped, the oldest dropped as each new one comes. One coming
    while the rest of the floor moved shifts the list by one: the Undo's pairs are made when the robovac is written, so
    each reading goes back to its own spot, never its neighbour's."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _turned(monkeypatch)
    vs = _cleaned(h)
    want = json.loads(_state(h, mdl, ms, cal))

    def recorded():
        mv = vs["wifi"]["moving"]
        mv.append({"kind": "moving", "ts": 2000.0, "x_m": 3.3, "y_m": 2.2, "floor_id": "upper", "room": "Office", "signal": -52})
        del mv[:1]
        want["robovac"]["wifi"]["moving"] = copy.deepcopy(mv)
    _meanwhile(monkeypatch, recorded)
    assert _call(FS.ws_floor_stack_move, h, conn, floor_id="upper")["ok"] is True
    assert _call(FS.ws_floor_stack_undo, h, conn, floor_id="upper")["left_as_is"] == 0
    assert json.loads(_state(h, mdl, ms, cal)) == want, "each reading back on its own spot, to the millimetre"
