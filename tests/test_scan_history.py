"""Scan history (research "House mapping hard cases", build 11 and decision D; the owner agreed on 2026-12-21 that this
adds a record per scan): one record per room scan added, kept when its plan is deleted; a new scan of the same room or
floor a proposal in the house's frame, lined up on the older scan's walls and doors, its differences said, a room's
outline taken from it only on the owner's press (a backup first, Undo), and nothing attached to the house's coordinates
ever moved.

Held on the made-up house of tests/test_plan_carry.py (a plan of the main floor with Kitchen and Hall, receivers,
lights, signal walls, beacons and calibration points) and scans made in code in RoomPlan's JSON encoding. No real house
data.
"""
from __future__ import annotations

import base64
import copy
import json
import math

import pytest

from custom_components.padspan_ha import fabric_truth
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
from tests.test_roomplan_import import _bytes, _room, _surface, _wall_tf


# ═══ the arithmetic (pure) ════════════════════════════════════════════════════

def test_a_placement_moved_as_a_whole_moves_every_point_of_its_picture_the_same():
    t = {"origin_x_m": 2.0, "origin_y_m": -1.0, "scale_x_m": 10.0, "scale_y_m": 8.0, "rotation_rad": 0.3, "shear_rad": 0.02}
    move = (math.radians(3), (4.0, 2.0), (0.5, -0.25))
    t2 = SH.compose(t, *move)
    for f in ((0, 0), (1, 0), (0.3, 0.7), (1, 1)):
        assert fabric_truth.placement_metres(t2, *f) == pytest.approx(SH.moved(fabric_truth.placement_metres(t, *f), *move), abs=2e-3)


def _square(x0=0.0, y0=0.0, w=4.0, d=3.0):
    P = [[x0, y0], [x0 + w, y0], [x0 + w, y0 + d], [x0, y0 + d]]
    return [[P[i - 1], P[i]] for i in range(4)]


def test_lines_are_lined_up_by_a_turn_and_a_shift():
    fixed = _square() + [[[5.0, 0.0], [5.0, 3.0]], [[5.0, 0.0], [8.0, 0.0]]]           # an L of two rooms: one way to lie on it
    move = (math.radians(-2), (3.0, 1.5), (0.35, -0.2))
    moving = [[SH.moved(a, *move), SH.moved(b, *move)] for a, b in fixed]
    fit = SH.fit_lines(fixed, moving)
    assert fit["before"] < 0.5 and fit["score"] > 0.95
    back = [[SH.moved(a, fit["turn"], tuple(fit["about"]), tuple(fit["shift"])), SH.moved(b, fit["turn"], tuple(fit["about"]), tuple(fit["shift"]))] for a, b in moving]
    assert all(math.dist(p, q) < 0.06 for (a, b), (c, d) in zip(back, fixed) for p, q in ((a, c), (b, d)))
    assert SH.fit_lines([], moving) is None and SH.fit_lines(fixed, [[[0, 0], [0, 0.01]]]) is None


def test_the_differences_are_walls_moved_walls_and_doors_new_and_gone():
    old = _square()
    new = [old[0], old[1], old[2], [[4.0, 3.12], [0.0, 3.12]], [[6.0, 0.0], [6.0, 3.0]]]     # the back wall 12 cm out, a new wall
    d = SH.differences(old, new, [[[1.0, 0.0], [1.9, 0.0]]], [[[1.0, 0.0], [1.9, 0.0]], [[0.0, 1.0], [0.0, 1.9]]])
    assert d["counts"] == {"wall_moved": 1, "wall_new": 1, "door_new": 1}
    assert next(c for c in d["changes"] if c["kind"] == "wall_moved")["by_m"] == 0.12
    assert SH.differences(old, old, [], [])["counts"] == {}
    assert SH.differences(old, [*old[:3], [[4.0, 3.03], [0.0, 3.03]]], [], [])["counts"] == {}    # within a scan's own error


def test_the_record_keeps_the_scan_in_its_pictures_fractions_and_what_made_it():
    from custom_components.padspan_ha import plan_file_import as PF
    from custom_components.padspan_ha import roomplan_import as RP
    doc = _room()
    doc["coreModel"] = ""
    raw = _bytes(doc)
    p = PF.parse_plan_file(raw)
    frame = RP.plan_frame(p)
    rec = SH.build_record(raw=raw, parsed=p, frame=frame, map_id="s1", name="Kitchen scan", floor_id="main", rooms=["Kitchen"], placement={"scale_x_m": 5})
    assert rec["id"].startswith("imp_") and rec["file"] == "json" and rec["app"] == "RoomPlan" and len(rec["sha"]) == 16
    assert len(rec["walls"]) == 4 and all(0 <= v <= 1 for q in rec["walls"] for v in q) and len(rec["doors"]) == 1 and len(rec["outlines"]) == 1
    assert rec["level"] is None and rec["rescan_of"] is None and rec["corrected"] == [] and rec["placement"] == {"scale_x_m": 5.0}


# ═══ the house ════════════════════════════════════════════════════════════════

def _house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_plan_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True
    return h, conn, mdl, ms, cal


def _scan(w=4.0, back_door=False) -> str:
    doc = _room(0.0, 0.0, w, 3.0)
    if back_door:
        doc["doors"].append(_surface({"door": {"isOpen": True}}, _wall_tf(w - 1.0, 3.0, 180, cy=1.0), [0.9, 2.0, 0]))
    for i, k in enumerate(("walls", "doors", "windows", "floors")):
        for j, e in enumerate(doc[k]):
            e["identifier"] = f"00000000-0000-0000-{i:04d}-{j:012d}"
    return base64.b64encode(_bytes(doc)).decode("ascii")


def _upload(h, conn, b64, **kw):
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=b64, name="", room="Kitchen", **kw)
    assert out["ok"] is True, out
    return out


def _counts(h) -> dict:
    return {k.split(":", 1)[1]: v for k, v in (h.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items() if k.startswith("scan_history:")}  # noqa: SLF001


def _attached(mdl, cal) -> str:
    """Everything stored in the house's metres but the rooms' outlines."""
    return json.dumps({"receivers": mdl.scanner_positions_m(), "lights": mdl.light_positions_m(), "walls": mdl.rf_barriers_m(),
                       "beacons": mdl.beacon_positions_m(), "points": cal.data["points"]}, sort_keys=True, default=str)


def test_each_scan_gets_a_record_and_a_new_scan_of_the_same_room_is_a_rescan(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, _scan())
    assert "rescan_of" not in first and len(ms.data[SH.KEY]) == 1
    second = _upload(h, conn, _scan(4.3, back_door=True))
    assert second["rescan_of"]["name"] == first["map"]["name"] and len(ms.data[SH.KEY]) == 2
    rec = next(r for r in ms.data[SH.KEY].values() if r["map_id"] == second["map"]["id"])
    assert rec["rooms"] == ["Kitchen"] and rec["rescan_of"] == next(r["id"] for r in ms.data[SH.KEY].values() if r["map_id"] == first["map"]["id"])
    assert _counts(h) == {"record": 2, "rescan": 1}
    hist = _call(SH.ws_scan_history, h, conn)
    assert hist["ok"] is True and hist["scans"][second["map"]["id"]]["rescan_of"]["gone"] is False and hist["scans"][first["map"]["id"]]["rescan_of"] is None


def test_the_comparison_lines_the_new_scan_up_on_the_old_and_says_what_changed_writing_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    second = _upload(h, conn, _scan(4.3, back_door=True))
    before = json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str)
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=second["map"]["id"])
    assert pv["ok"] is True and pv["rescan"] is True and pv["lined_up"]["ok"] is True and pv["lined_up"]["score"] >= SH.REG_MIN
    assert pv["counts"].get("wall_moved") and any(c["kind"] == "wall_moved" and c["by_m"] == pytest.approx(0.3, abs=0.03) for c in pv["drawing"]["changes"])
    assert pv["counts"].get("door_new") and len(pv["drawing"]["old"]) == 4
    (room,) = pv["rooms"]
    assert room["room"] == "Kitchen" and room["can_take"] is True and room["area_new"] == pytest.approx(12.9, abs=0.05) and room["state"] == "open"
    assert json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str) == before


def test_take_gives_the_room_the_new_outline_after_a_backup_and_nothing_attached_moves(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan(4.3, back_door=True))["map"]["id"]
    was = copy.deepcopy(mdl.room_geometry_m()["Kitchen"]["points_m"])
    attached, n = _attached(mdl, cal), len(_backups(tmp_path))
    out = _call(SH.ws_scan_rescan_take, h, conn, map_id=sid, room="Kitchen")
    assert out["ok"] is True and out["room"] == "Kitchen" and len(_backups(tmp_path)) == n + 1
    now = mdl.room_geometry_m()["Kitchen"]["points_m"]
    xs, ys = [p[0] for p in now], [p[1] for p in now]
    assert (max(xs) - min(xs), max(ys) - min(ys)) == pytest.approx((4.3, 3.0), abs=0.03)
    assert _attached(mdl, cal) == attached, "receivers, lights, signal walls, beacons and calibration points stay"
    assert "Kitchen" in ms.get_map("n1")["room_bounds"]
    assert _call(SH.ws_scan_rescan_take, h, conn, map_id=sid, room="Kitchen")["code"] == "decided"
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["rooms"][0]["state"] == "taken"
    u = _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen")
    assert u["ok"] is True and u["left_as_is"] == 0
    assert [c for p in mdl.room_geometry_m()["Kitchen"]["points_m"] for c in p] == pytest.approx([c for p in was for c in p], abs=1e-3)
    assert _counts(h)["taken"] == 1 and _counts(h)["undone"] == 1


def test_undo_leaves_what_was_changed_since(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    from tests.test_house3d_store import _run
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan(4.3))["map"]["id"]
    assert _call(SH.ws_scan_rescan_take, h, conn, map_id=sid, room="Kitchen")["ok"] is True
    _run(mdl.fabric.async_correct_room("main", "Kitchen", {"type": "poly", "points_m": [[1, 1], [6, 1], [6, 4], [1, 4]]}))
    u = _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen")
    assert u["ok"] is True and u["left_as_is"] >= 1 and mdl.room_geometry_m()["Kitchen"]["points_m"][1] == [6, 1]


def test_keep_as_drawn_writes_nothing_to_the_house_and_undo_asks_again(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan(4.3))["map"]["id"]
    rooms = json.dumps(mdl.room_geometry_m(), sort_keys=True)
    assert _call(SH.ws_scan_rescan_keep, h, conn, map_id=sid, room="Kitchen") == {"ok": True}
    assert json.dumps(mdl.room_geometry_m(), sort_keys=True) == rooms
    assert _call(SH.ws_scan_history, h, conn)["scans"][sid]["answered"] == ["Kitchen"]
    assert _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen") == {"ok": True, "put_back": 0, "left_as_is": 0}
    assert _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen")["code"] == "nothing"


def test_a_first_scan_is_no_rescan_and_its_record_outlives_its_plan(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, _scan())
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=first["map"]["id"]) == {"ok": True, "rescan": False}
    from tests.test_house3d_store import _run
    _run(ms.async_delete_map(first["map"]["id"]))
    second = _upload(h, conn, _scan(4.3))
    assert second["rescan_of"]["name"] == first["map"]["name"]
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=second["map"]["id"])
    assert pv["rescan"] is True and pv["old"]["gone"] is True and pv["counts"].get("wall_moved")


def test_scans_added_before_records_were_kept_are_read_from_their_plans(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _upload(h, conn, _scan())["map"]["id"]
    b = _upload(h, conn, _scan(4.3))["map"]["id"]
    ms.data.pop(SH.KEY)                                        # as an install from before this version has it
    hist = _call(SH.ws_scan_history, h, conn)
    assert hist["scans"][a]["backfilled"] is True and hist["scans"][b]["rescan_of"]["name"] == ms.get_map(a)["name"]
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=b)
    assert pv["rescan"] is True and pv["rooms"][0]["can_take"] is True


def test_the_plans_corrected_from_a_scan_are_its_history(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sid = _upload(h, conn, _scan())["map"]["id"]
    mdl.data["scan_corrections"] = {"n1": {"scan_id": sid, "room": "Kitchen", "at": "2026-12-21T10:00:00Z", "items": []}}
    got = _call(SH.ws_scan_history, h, conn)["scans"][sid]["corrected"]
    assert got == [{"plan": ms.get_map("n1")["name"], "at": "2026-12-21T10:00:00Z", "state": "made"}]
    mdl.data.pop("scan_corrections")
    assert _call(SH.ws_scan_history, h, conn)["scans"][sid]["corrected"][0]["state"] == "not_last"
