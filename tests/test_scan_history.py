"""Scan history and the place (research "House mapping hard cases", build 11 and decision D; the owner agreed on
2026-12-21 that this adds a record per scan, and asked that "every lidar scan of the same place will have a different set
of details, make sure they build on each other"): one record per room scan added, kept when its plan is deleted; the
scans of one place (a room, an area, a floor) built into one model in the house's frame, each detail matched by its
geometry, what a later scan adds kept, what it confirms counted by capture (one capture exported twice counted once), a
disagreement shown as a change the owner takes or keeps, the lofts found from the scans together; nothing attached to
the house's coordinates moved; a room's outline taken only on the owner's press (a backup first, Undo).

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


def _place_scan(i, walls, **more):
    """A scan as build_place reads it: its details in the house's metres."""
    return {"id": f"s{i}", "name": f"Scan {i}", "at": str(i), "placed": True, "dropped": False, "day": more.pop("day", None),
            "details": {"walls": [{"line": [list(a), list(b)], **more.get("heights", {})} for a, b in walls],
                        **{k: v for k, v in more.items() if k != "heights"}}}


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def test_two_scans_of_one_room_build_on_each_other():
    """The first saw the walls and the stairs; the second looked up and saw a raised floor, and a door the first missed.
    The model keeps both, confirms the walls they share, and says what each added."""
    stairs = {"c": "stairs", "poly": _box(1, 1, 1.9, 2.4), "b": 0.0, "h": 2.6}
    a = _place_scan(1, _square(), objects=[stairs])
    wider = [[[p[0] + (0.02 if p[0] > 2 else -0.02), p[1]] for p in q] for q in _square()]     # another capture: 4 cm wider, within 5 cm
    b = _place_scan(2, wider, floors=[{"poly": _box(0, 0, 1.5, 3), "h": 2.7}],
                    openings=[{"line": [[1.0, 0.0], [1.9, 0.0]], "kind": "door"}])
    m = SH.build_place([a, b])
    assert len(m["walls"]) == 4 and all(w["captures"] == 2 and w["seen_by"] == ["s1", "s2"] for w in m["walls"])
    assert [o["c"] for o in m["objects"]] == ["stairs"] and m["objects"][0]["seen_by"] == ["s1"], "nothing seen before is lost"
    assert len(m["floors"]) == 1 and len(m["openings"]) == 1 and m["changes"] == []
    rows = {r["id"]: r for r in m["scans"]}
    assert rows["s1"]["added"] == {"walls": 4, "stairs": 1} and rows["s2"]["added"] == {"floors": 1, "openings": 1} and rows["s2"]["confirmed"] == {"walls": 4}


def test_a_wall_further_off_than_a_scans_own_error_is_a_change_never_merged():
    a = _place_scan(1, _square())
    b = _place_scan(2, _square()[:3] + [[[4.0, 3.15], [0.0, 3.15]]])          # the back wall 15 cm further out
    m = SH.build_place([a, b])
    (c,) = m["changes"]
    assert c["kind"] == "wall_moved" and c["by_m"] == 0.15 and c["scan"] == "s2"
    assert any(w["line"][0][1] == 3.0 and w["line"][1][1] == 3.0 for w in m["walls"]), "the model keeps what it had"
    took = SH.build_place([a, b], {"accepted": [c["key"]]})
    assert took["changes"] == [] and any(abs(w["line"][0][1] - 3.15) < 1e-6 for w in took["walls"])
    assert SH.build_place([a, b], {"kept": [c["key"]]})["changes"] == []
    assert SH.build_place([a, _place_scan(2, _square()[:3] + [[[4.0, 3.03], [0.0, 3.03]]])])["changes"] == [], "3 cm is a scan's own error"


def test_one_capture_exported_twice_counts_once_and_another_day_is_another_capture():
    a = _place_scan(1, _square(), day="2026-12-21")
    b = _place_scan(2, _square())                     # the same capture in another file: no day said
    m = SH.build_place([a, b])
    assert m["scans"][1]["same_capture_as"] == "s1" and all(w["captures"] == 1 for w in m["walls"])
    other = SH.build_place([a, _place_scan(2, _square(), day="2026-12-28")])
    assert "same_capture_as" not in other["scans"][1] and all(w["captures"] == 2 for w in other["walls"])
    near = SH.build_place([a, _place_scan(2, [[[p[0] + 0.03, p[1]] for p in q] for q in _square()[:2]] + _square()[2:])])
    assert "same_capture_as" not in near["scans"][1], "3 cm apart: two captures that agree"


def test_furniture_found_elsewhere_is_a_gentle_change_the_later_place_kept_once_seen():
    sofa = lambda x: {"c": "sofa", "poly": _box(x, 1, x + 2, 2), "b": 0.0, "h": 0.8}  # noqa: E731
    a, b = _place_scan(1, _square(), objects=[sofa(0.2)]), _place_scan(2, _square(), objects=[sofa(1.8)])
    (c,) = SH.build_place([a, b])["changes"]
    assert c["kind"] == "furniture_moved" and c["what"] == "sofa"
    seen = SH.build_place([a, b], {"accepted": [c["key"]]})
    assert len(seen["objects"]) == 1 and seen["objects"][0]["poly"][0][0] == 1.8


def test_a_dropped_scan_adds_nothing_and_put_back_it_does():
    a, b = _place_scan(1, _square()), _place_scan(2, _square(), floors=[{"poly": _box(0, 0, 1, 1), "h": 2.7}])
    assert SH.build_place([a, {**b, "dropped": True}])["floors"] == [] and len(SH.build_place([a, b])["floors"]) == 1


def test_a_loft_seen_partly_in_two_scans_is_found_from_both_together():
    """One scan looked along the room and saw the railings, but never up (every wall cut at the lofts' underside): which
    side the lofts are on, it can't say. The other saw the walls' full heights, but no railing. Each alone is a hint;
    together, the loft finder (its own input: the place's heights as one scan's) finds the two lofts."""
    from custom_components.padspan_ha import loft_finder as LF
    from custom_components.padspan_ha import plan_file_import as PF
    from custom_components.padspan_ha import roomplan_import as RP
    from tests.test_scan_lofts import UNDER, _doc, _floor, _objects, _outer, _rails_below, _wall
    from tests.test_scan_lofts import _bytes as lbytes
    room = [((0, 0), (3, 0)), ((3, 0), (7.5, 0)), ((7.5, 0), (10, 0)), ((10, 0), (10, 3.5)), ((10, 3.5), (10, 6)), ((10, 6), (3, 6)), ((3, 6), (0, 6)), ((0, 6), (0, 0))]
    base = [_floor([(0, 0), (10, 0), (10, 6), (0, 6)], 0.0)]
    looked_along = _doc([_wall(a, b, 0, UNDER) for a, b in room] + _rails_below(), base, _objects(stairs=False, upto=4))
    looked_up = _doc(_outer(), base, _objects(stairs=False, upto=4))
    scans = []
    for i, doc in enumerate((looked_along, looked_up), 1):
        raw = lbytes(doc)
        p = PF.parse_plan_file(raw)
        fr = RP.plan_frame(p)
        assert LF.find_lofts(p["scan3d"])["lofts"] == [], "alone, no loft"
        rec = SH.build_record(raw=raw, parsed=p, frame=fr, map_id=f"s{i}", name="", floor_id="main", rooms=[], placement=None)
        t = {"origin_x_m": fr["shift_m"][0], "origin_y_m": fr["shift_m"][1], "rotation_rad": 0.0, "scale_x_m": fr["across_m"], "scale_y_m": fr["down_m"]}
        scans.append({"id": f"s{i}", "at": str(i), "placed": True, "dropped": False, "details": SH._house_details(rec, t)})
    m = SH.build_place(scans)
    assert m["scans"][1]["added"].get("tops") and m["changes"] == []
    got = LF.find_lofts(SH.combined_heights(m))
    assert len(got["lofts"]) == 2 and {lf["confidence"] for lf in got["lofts"]} == {"medium"}


def test_the_record_keeps_the_scan_in_its_pictures_fractions_and_what_made_it():
    from custom_components.padspan_ha import plan_file_import as PF
    from custom_components.padspan_ha import roomplan_import as RP
    doc = _room()
    doc["coreModel"] = ""
    for i, k in enumerate(("walls", "doors", "windows", "floors", "objects")):
        for j, e in enumerate(doc[k]):
            e["identifier"] = f"00000000-0000-0000-{i:04d}-{j:012d}"
    raw = _bytes(doc)
    p = PF.parse_plan_file(raw)
    frame = RP.plan_frame(p)
    rec = SH.build_record(raw=raw, parsed=p, frame=frame, map_id="s1", name="Kitchen scan", floor_id="main", rooms=["Kitchen"], placement={"scale_x_m": 5})
    assert rec["id"].startswith("imp_") and rec["file"] == "json" and rec["app"] == "RoomPlan" and len(rec["sha"]) == 16
    assert len(rec["walls"]) == 4 and all(0 <= v <= 1 for q in rec["walls"] for v in q) and len(rec["doors"]) == 1 and len(rec["outlines"]) == 1
    assert rec["level"] is None and rec["rescan_of"] is None and rec["corrected"] == [] and rec["placement"] == {"scale_x_m": 5.0}
    d = rec["s3"]
    assert len(d["walls"]) == 4 and all(w["top"] == 2.5 and w["foot"] == 0.0 for w in d["walls"]) and [o["kind"] for o in d["openings"]] == ["door", "window"]
    assert {o["sill"] for o in d["openings"]} == {0.0, 1.0} and [o["c"] for o in d["objects"]] == ["table"] and d["sections"][0]["l"] == "Kitchen"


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
    assert _counts(h)["record"] == 2 and _counts(h)["rescan"] == 1 and _counts(h)["place_2"] == 1
    hist = _call(SH.ws_scan_history, h, conn)
    assert hist["ok"] is True and hist["scans"][second["map"]["id"]]["rescan_of"]["gone"] is False and hist["scans"][first["map"]["id"]]["rescan_of"] is None


def test_the_places_card_lines_the_new_scan_up_and_says_what_it_added_and_changed_writing_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, _scan())
    second = _upload(h, conn, _scan(4.3, back_door=True))
    before = json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str)
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=second["map"]["id"])
    assert pv["ok"] is True and pv["rescan"] is True and pv["lined_up"]["ok"] is True and pv["this"] != pv["place"]
    assert [x["name"] for x in pv["scans"]] == [first["map"]["name"], second["map"]["name"]] and pv["scans"][1]["added"].get("openings")
    (c,) = [c for c in pv["changes"] if c["kind"] == "wall_moved"]
    assert c["by_m"] == pytest.approx(0.3, abs=0.03) and len(c["to"]) == 2
    assert pv["known"]["walls"]["agreed"] >= 2 and len(pv["drawing"]["walls"]) >= 4
    (room,) = pv["rooms"]
    assert room["room"] == "Kitchen" and room["can_take"] is True and room["area_new"] == pytest.approx(12.9, abs=0.05) and room["state"] == "open"
    assert json.dumps([mdl.data, ms.data, cal.data], sort_keys=True, default=str) == before


def test_a_change_answered_and_a_scan_left_out_are_kept_after_a_backup_never_touching_the_house(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan(4.3))["map"]["id"]
    house, n = json.dumps([mdl.room_geometry_m(), _attached(mdl, cal)], sort_keys=True), len(_backups(tmp_path))
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    key = next(c["key"] for c in pv["changes"] if c["kind"] == "wall_moved")
    assert _call(SH.ws_scan_place_change, h, conn, map_id=sid, key=key, answer="accept") == {"ok": True}
    assert not any(c["key"] == key for c in _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["changes"])
    assert _call(SH.ws_scan_place_change, h, conn, map_id=sid, key=key, answer="ask") == {"ok": True}
    assert any(c["key"] == key for c in _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["changes"])
    first = pv["scans"][0]["id"]
    assert _call(SH.ws_scan_place_drop, h, conn, map_id=sid, scan=first, drop=True) == {"ok": True, "dropped": [first]}
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["scans"][0]["dropped"] is True
    assert _call(SH.ws_scan_place_drop, h, conn, map_id=sid, scan=first, drop=False) == {"ok": True, "dropped": []}
    assert _call(SH.ws_scan_place_drop, h, conn, map_id=sid, scan="imp_nothere", drop=True)["code"] == "not_in_place"
    assert len(_backups(tmp_path)) > n and json.dumps([mdl.room_geometry_m(), _attached(mdl, cal)], sort_keys=True) == house
    assert {k: v for k, v in _counts(h).items() if k in ("change_accepted", "change_asked", "dropped", "restored")} == \
        {"change_accepted": 1, "change_asked": 1, "dropped": 1, "restored": 1}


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
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=first["map"]["id"])["rescan"] is False
    from tests.test_house3d_store import _run
    _run(ms.async_delete_map(first["map"]["id"]))
    second = _upload(h, conn, _scan(4.3))
    assert second["rescan_of"]["name"] == first["map"]["name"]
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=second["map"]["id"])
    assert pv["rescan"] is True and len(pv["scans"]) == 2 and any(c["kind"] == "wall_moved" for c in pv["changes"])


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


def test_a_later_scan_gets_the_lofts_its_place_shows_together_on_its_own_record(monkeypatch, tmp_path, disk):  # noqa: F811
    """Uploaded one after the other on the same room: the first scan saw the railings and never looked up, the second saw
    the walls' heights and no railing. The second's record gets the lofts the two show together, for its own card (the
    lofts' Keep); nothing is written to the house."""
    from tests.test_scan_lofts import UNDER, _doc, _floor, _objects, _outer, _rails_below, _wall
    from tests.test_scan_lofts import _bytes as lbytes
    from tests.test_scan_lofts import _house as lofts_house
    h, conn, mdl, ms, cal = lofts_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    ms.data["maps"] = [m for m in ms.data["maps"] if m.get("id") != "s9"]      # its own scan of the room: these two alone here
    mdl.data["map_transforms"].pop("s9", None)
    room = [((0, 0), (3, 0)), ((3, 0), (7.5, 0)), ((7.5, 0), (10, 0)), ((10, 0), (10, 3.5)), ((10, 3.5), (10, 6)), ((10, 6), (3, 6)), ((3, 6), (0, 6)), ((0, 6), (0, 0))]
    base = [_floor([(0, 0), (10, 0), (10, 6), (0, 6)], 0.0)]
    along = _doc([_wall(a, b, 0, UNDER) for a, b in room] + _rails_below(), base, _objects(stairs=False, upto=4))
    up = _doc(_outer(), base, _objects(stairs=False, upto=4))
    rooms = json.dumps(mdl.room_geometry_m(), sort_keys=True)
    b64 = lambda d: base64.b64encode(lbytes(d)).decode("ascii")  # noqa: E731
    one = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=b64(along), name="")
    two = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=b64(up), name="")
    assert one["ok"] and two["ok"] and two["rescan_of"]["name"] == one["map"]["name"]
    assert "lofts" not in ms.get_map(one["map"]["id"])["scan"], "alone, the first shows none"
    sc = ms.get_map(two["map"]["id"])["scan"]
    assert len(sc["lofts"]) == 2 and sc["lofts_from"] == 2 and sc["lofts_pose"]
    assert json.dumps(mdl.room_geometry_m(), sort_keys=True) == rooms and _counts(h).get("added_lofts") == 1
