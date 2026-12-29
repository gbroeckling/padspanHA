"""The floor-stacking check (research "House mapping hard cases", build 10, 2026-12-21): each floor against the one below,
by every kind of evidence the house holds (a scan of both storeys, the stairwell drawn on both floors, the outside walls)
through one method, said plainly; a floor found off moved as a whole only on the owner's press, after a backup, with an
Undo; the robovac's map and points moved with it (a floor moved whole changes no size); a doubtful suggestion asking a
second press.

Held on made-up floors (pure) and on the made-up house of tests/test_plan_carry.py with an upper floor added. No real
house data.
"""
from __future__ import annotations

import copy
import json
import math

import pytest

from custom_components.padspan_ha import floor_stack as FS
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# A floor of three rooms making an L, 10 m by 8 m at its widest.
_ROOMS = [_rect(0, 0, 6, 5), _rect(6, 0, 10, 5), _rect(0, 5, 7, 8)]


def _off(rooms, dx, dy, turn=0.0, about=(5.0, 4.0)):
    return [[SH.moved(p, turn, about, (dx, dy)) for p in P] for P in rooms]


def _floor(fid, rooms, wells=(), scans=()):
    return {"id": fid, "name": fid.title(), "rooms": rooms, "stairwells": list(wells), "scans": list(scans)}


def _edges(rooms):
    return [[P[i - 1], P[i]] for P in rooms for i in range(len(P))]


def _move(h, conn, floor_id, **kw):
    """Move pressed as the card presses it: with the token the check gave the pair it showed (its `shown`)."""
    pair = next((p for p in _call(FS.ws_floor_stack_check, h, conn).get("pairs") or [] if p["upper"] == floor_id), {})
    return _call(FS.ws_floor_stack_move, h, conn, floor_id=floor_id, shown=pair.get("shown", ""), **kw)


def _undo(h, conn, floor_id):
    """Undo pressed as the card presses it: with the token of the newest move the check listed."""
    moves = (_call(FS.ws_floor_stack_check, h, conn).get("moved") or {}).get(floor_id) or []
    return _call(FS.ws_floor_stack_undo, h, conn, floor_id=floor_id, shown=moves[-1]["shown"] if moves else "")


# ═══ the check (pure) ═════════════════════════════════════════════════════════

def test_an_upper_floor_drawn_off_the_one_below_is_found_by_its_outside_walls():
    p = FS.check_pair(_floor("main", _ROOMS), _floor("upper", _off(_ROOMS, 0.4, -0.25)))
    assert p["verdict"] == "offset" and p["source"] == "outline" and p["disagree"] == []
    s = p["suggest"]
    assert s["shift"] == pytest.approx([-0.4, 0.25], abs=0.03) and abs(s["turn"]) < math.radians(0.2) and s["moves_m"] == pytest.approx(0.47, abs=0.04)


def test_a_turned_floor_is_found_turned():
    p = FS.check_pair(_floor("main", _ROOMS), _floor("upper", _off(_ROOMS, 0.0, 0.0, math.radians(1.5))))
    assert p["verdict"] == "offset" and p["suggest"]["turn"] == pytest.approx(math.radians(-1.5), abs=math.radians(0.2))


def test_floors_that_line_up_are_said_to_and_a_floor_too_small_to_tell_is_unsure():
    assert FS.check_pair(_floor("main", _ROOMS), _floor("upper", copy.deepcopy(_ROOMS)))["verdict"] == "lined_up"
    small = FS.check_pair(_floor("main", _ROOMS), _floor("upper", [_rect(3, 2, 5, 4)]))
    assert small["verdict"] == "unsure" and "suggest" not in small
    assert FS.check_pair(_floor("main", []), _floor("upper", []))["verdict"] == "no_evidence"
    # Within a wall's thickness is lined up: no move under SHIFT_SAID_M.
    assert FS.check_pair(_floor("main", _ROOMS), _floor("upper", _off(_ROOMS, 0.08, 0.0)))["verdict"] == "lined_up"


def test_the_stairwell_decides_before_the_outside_walls_and_a_disagreement_is_said():
    well = _rect(2, 2, 3, 4.5)
    p = FS.check_pair(_floor("main", _ROOMS, [well]), _floor("upper", copy.deepcopy(_ROOMS) + [_off([well], 0.3, 0)[0]], [_off([well], 0.3, 0)[0]]))
    assert p["source"] == "stairs" and p["verdict"] == "offset" and p["suggest"]["shift"] == pytest.approx([-0.3, 0.0], abs=0.03)
    assert p["sources"]["outline"]["verdict"] == "lined_up" and p["disagree"] == ["outline"]


def test_a_scan_of_both_storeys_is_the_strongest_say_drawn_on_either_floor():
    truth = _off(_ROOMS, 0.0, 0.0)
    drawn_off = _off(_ROOMS, 0.5, 0.0)
    # Drawn on the lower floor: its upper storey's walls where they truly are; the upper floor drawn half a metre off.
    p = FS.check_pair(_floor("main", _ROOMS, scans=[{"other": {"upper": _edges(truth)}}]), _floor("upper", drawn_off))
    assert p["source"] == "scan" and p["suggest"]["shift"] == pytest.approx([-0.5, 0.0], abs=0.03)
    # Drawn on the upper floor (placed with it, half a metre off): its lower storey's walls are off by as much.
    p = FS.check_pair(_floor("main", _ROOMS), _floor("upper", drawn_off, scans=[{"other": {"main": _edges(_off(_ROOMS, 0.5, 0.0))}}]))
    assert p["source"] == "scan" and p["suggest"]["shift"] == pytest.approx([-0.5, 0.0], abs=0.03)


def test_outside_walls_are_the_edges_with_a_room_on_one_side_only():
    walls = FS.outside_walls(_ROOMS)
    length = sum(math.dist(a, b) for a, b in walls)
    assert length == pytest.approx(2 * (10 + 8) - 0.0, abs=0.6)            # the L's outline: 36 m, the shared edges inside left out
    assert all(not (abs(a[0] - 6) < 0.05 and abs(b[0] - 6) < 0.05 and 0.3 < a[1] < 4.7) for a, b in walls)


# ═══ the house: move a floor, and its Undo ═════════════════════════════════════

def _house(monkeypatch, tmp_path, disk):  # noqa: F811
    """test_plan_carry's house (its plan n1 of the main floor: Kitchen and Hall), with an upper floor drawn 40 cm off:
    its plan u1, Office and Den over Kitchen and Hall, a receiver, a light, a signal wall, a hand-taken calibration point,
    one the robovac recorded, and a stairs piece in the 3D house."""
    from custom_components.padspan_ha import house3d_store as H
    from custom_components.padspan_ha.calibration_store import ROBOT_LABEL
    from tests.test_plan_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    h.data[DOMAIN][DATA_SETTINGS].data.update(telemetry_enabled=True, atlas_3d_enabled=True)
    mdl.data["floors"] = [{"id": "main", "name": "Main", "level": 0}, {"id": "upper", "name": "Upper", "level": 1}]
    u1 = copy.deepcopy(ms.get_map("n1"))
    u1.update(id="u1", name="Upper plan", floor_id="upper", room_bounds={}, receivers=[])
    ms.data["maps"].append(u1)
    mdl.data["map_transforms"]["u1"] = {**copy.deepcopy(mdl.map_transform("n1")), "origin_x_m": 0.4, "floor_id": "upper"}
    fab = mdl.fabric
    _run(fab.async_correct_room("upper", "Office", {"type": "poly", "points_m": [[1.4, 1], [5.4, 1], [5.4, 4], [1.4, 4]]}))
    _run(fab.async_correct_room("upper", "Den", {"type": "poly", "points_m": [[6.4, 1], [9.4, 1], [9.4, 7], [6.4, 7]]}))
    _run(mdl.async_set_scanner_position_m("EE:FF", 3.4, 2.0, 2.4, "upper"))
    _run(mdl.async_set_light_position_m("light.office", 3.4, 3.0, "upper"))
    _run(mdl.async_set_rf_barrier_m({"name": "Office wall", "floor_id": "upper", "points_m": [[1.4, 1], [5.4, 1]], "attenuation_dbm": 6}))
    for pid, label in (("cp_u", "Phone"), ("cp_r", ROBOT_LABEL + " stop")):
        cal.data["points"].append({"id": pid, "label": label, "room": "Office", "map_id": "u1" if pid == "cp_u" else "", "floor_id": "upper",
                                   "x_m": 2.4, "y_m": 2.0, "x_frac": 0.2, "y_frac": 0.25, "scanner_readings": {}, "collected_at": "2026-01-01T00:00:00+00:00"})
    house = _run(H.async_get_store(h))
    piece = {"id": "fur_00000001", "recipe": {"kind": "stairs", "params": {"shape": "straight"}, "colors": [], "width_m": 1.0, "depth_m": 3.0, "height_m": 2.7},
             "origin": "build", "label": "Stairs", "floor_id": "upper", "x_m": 8.4, "y_m": 4.0, "z_m": 0.0, "rotation": 90.0}
    assert _run(house.async_write(H.apply_edit(house.data, {"pieces": {"fur_00000001": piece}})))
    return h, conn, mdl, ms, cal


def _upper(mdl, cal, h):
    from custom_components.padspan_ha.const import DATA_HOUSE3D
    p = h.data[DOMAIN][DATA_HOUSE3D].data["pieces"]["fur_00000001"]
    return {"office": mdl.room_geometry_m()["Office"]["points_m"][0], "rx": [mdl.scanner_positions_m()["EE:FF"][k] for k in ("x_m", "y_m")],
            "light": [mdl.light_positions_m()["light.office"][k] for k in ("x_m", "y_m")],
            "wall": next(b["points_m"][0] for b in mdl.rf_barriers_m() if b.get("name") == "Office wall"),
            "points": {p_["id"]: [p_["x_m"], p_["y_m"]] for p_ in cal.data["points"] if p_["id"] in ("cp_u", "cp_r")},
            "piece": [p["x_m"], p["y_m"], p["rotation"]], "plan": mdl.map_transform("u1")["origin_x_m"]}


def _main(mdl):
    return json.dumps({n: g for n, g in mdl.room_geometry_m().items() if g.get("floor_id") == "main"}, sort_keys=True)


def test_the_check_finds_the_upper_floor_off_and_writes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str)
    out = _call(FS.ws_floor_stack_check, h, conn)
    (pair,) = out["pairs"]
    assert (pair["lower"], pair["upper"], pair["verdict"], pair["source"]) == ("main", "upper", "offset", "outline")
    assert pair["suggest"]["shift_m"] == pytest.approx([-0.4, 0.0], abs=0.03) and pair["missing"] == ["scan", "stairs"]
    pv = _call(FS.ws_floor_stack_preview, h, conn, floor_id="upper")
    assert pv["ok"] is True and (pv["plans"], pv["rooms"], pv["receivers"], pv["points"], pv["furniture"], pv["robovac_points"]) == (1, 2, 1, 1, 1, 1)
    assert json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str) == before


def test_move_carries_the_floor_whole_after_a_backup_and_undo_puts_it_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    shared = lambda: [b for b in _backups(tmp_path) if not b.get("slot")]  # noqa: E731 — calibration's own is in its slot
    was, main, n = _upper(mdl, cal, h), _main(mdl), len(shared())
    out = _move(h, conn, floor_id="upper")
    assert out["ok"] is True and out["lower"] == "Main" and len(shared()) == n + 1
    assert [c["by"] for c in cal.changes()] == ["plan_carry"], "the points by calibration's one way, its own backup and Undo"
    now = _upper(mdl, cal, h)
    for k in ("office", "rx", "light", "wall"):
        assert now[k][0] == pytest.approx(was[k][0] - 0.4, abs=0.03) and now[k][1] == pytest.approx(was[k][1], abs=0.03), k
    assert now["points"]["cp_u"][0] == pytest.approx(2.0, abs=0.03) and now["points"]["cp_r"][0] == pytest.approx(2.0, abs=0.03), "the robovac's point too"
    assert now["piece"][0] == pytest.approx(8.0, abs=0.03) and now["piece"][2] == pytest.approx(90.0, abs=0.5) and now["plan"] == pytest.approx(0.0, abs=0.03)
    assert _main(mdl) == main, "the floor below never moves"
    assert _call(FS.ws_floor_stack_check, h, conn)["pairs"][0]["verdict"] == "lined_up"
    u = _undo(h, conn, floor_id="upper")
    assert u["ok"] is True and u["left_as_is"] == 0
    back = _upper(mdl, cal, h)
    assert all(back[k] == pytest.approx(was[k], abs=1e-3) for k in ("rx", "light", "wall", "office", "piece")) and back["plan"] == pytest.approx(0.4)
    assert back["points"] == was["points"]
    counts = {k.split(":", 1)[1]: v for k, v in (h.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items() if k.startswith("floor_stack:")}  # noqa: SLF001
    assert counts == {"moved": 1, "moved_by_outline": 1, "shift_20_50": 1, "undone": 1}


def test_undo_is_refused_once_a_plan_of_the_floor_moved_again(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _move(h, conn, floor_id="upper")["ok"] is True
    mdl.data["map_transforms"]["u1"]["origin_x_m"] += 1.0
    assert _undo(h, conn, floor_id="upper")["code"] == "moved_since"
    assert _undo(h, conn, floor_id="main")["code"] == "nothing"


def test_a_doubtful_suggestion_asks_a_second_press_and_nothing_to_move_is_said(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    monkeypatch.setattr(FS, "_warning", lambda p: {"code": "weak", "message": "Only the outside walls say so, and few of them line up. Check it before you move it."})
    first = _move(h, conn, floor_id="upper")
    assert first["ok"] is False and first["code"] == "weak" and first["needs"] == "accept_warning" and mdl.map_transform("u1")["origin_x_m"] == 0.4
    assert _move(h, conn, floor_id="upper", accept_warning=True)["ok"] is True
    assert _move(h, conn, floor_id="upper", accept_warning=True)["code"] == "nothing"
    assert _move(h, conn, floor_id="main")["code"] == "no_pair"
