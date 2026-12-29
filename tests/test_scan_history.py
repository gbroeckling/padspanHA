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
from custom_components.padspan_ha.const import DATA_SCAN_HISTORY, DATA_SETTINGS, DOMAIN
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
    """A scan as build_place reads it: its details in the house's metres (placed by its upload unless said)."""
    return {"id": f"s{i}", "name": f"Scan {i}", "at": str(i), "placed": more.pop("placed", "upload"), "dropped": False, "day": more.pop("day", None),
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
    b = _place_scan(2, _square()[:3] + [[[4.0, 3.25], [0.0, 3.25]]])          # the back wall 25 cm further out
    m = SH.build_place([a, b])
    (c,) = m["changes"]
    assert c["kind"] == "wall_moved" and c["by_m"] == 0.25 and c["scan"] == "s2"
    assert any(w["line"][0][1] == 3.0 and w["line"][1][1] == 3.0 for w in m["walls"]), "the model keeps what it had"
    took = SH.build_place([a, b], {"accepted": [c["key"]]})
    assert took["changes"] == [] and any(abs(w["line"][0][1] - 3.25) < 1e-6 for w in took["walls"]) and took["answered"][0]["answer"] == "accepted"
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


def test_furniture_found_elsewhere_is_never_asked_the_newest_complete_scan_decides():
    """The owner, 2026-12-27: "If they look complete the new one wins" (it was a change asked about). A later scan that saw
    the room whole has the sofa elsewhere: its sofa stands and the old one is gone; one that saw only part of the room
    removes nothing."""
    sofa = lambda x: {"c": "sofa", "poly": _box(x, 1, x + 2, 2), "b": 0.0, "h": 0.8}  # noqa: E731
    whole = [{"poly": _box(0, 0, 4, 3)}]
    a = _place_scan(1, _square(), objects=[sofa(0.2)], outlines=whole, day="2026-12-21")
    b = _place_scan(2, _square(), objects=[sofa(1.8)], outlines=whole, day="2026-12-27")      # another day: another capture
    m = SH.build_place([a, b])
    assert m["changes"] == [] and len(m["objects"]) == 1 and m["objects"][0]["poly"][0][0] == 1.8
    assert m["objects_gone"] == [{"uid": "s1#0", "c": "sofa", "part": None, "by": "s2"}]
    half = _place_scan(2, _square()[1:3], objects=[sofa(1.8)], outlines=[{"poly": _box(2, 0, 4, 3)}], day="2026-12-27")
    assert len(SH.build_place([a, half])["objects"]) == 2, "a scan of half the room adds, never removes"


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
    assert "walls" not in rec and "doors" not in rec, "its walls are kept once, with their heights"
    assert all(0 <= v <= 1 for w in rec["s3"]["walls"] for v in w["w"]) and len(rec["outlines"]) == 1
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


def _take(h, conn, sid, room, **kw):
    """Take pressed as the card presses it: with the token the card's preview gave the room (its `shown`)."""
    row = next((r for r in _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid).get("rooms") or [] if r["room"] == room), {})
    return _call(SH.ws_scan_rescan_take, h, conn, map_id=sid, room=room, shown=row.get("shown", ""), **kw)


def _recs(h) -> dict:
    """The records kept (their own store, padspan_ha.scan_history)."""
    return h.data[DOMAIN][DATA_SCAN_HISTORY].data[SH.KEY]


def _counts(h) -> dict:
    return {k.split(":", 1)[1]: v for k, v in (h.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items() if k.startswith("scan_history:")}  # noqa: SLF001


def _attached(mdl, cal) -> str:
    """Everything stored in the house's metres but the rooms' outlines."""
    return json.dumps({"receivers": mdl.scanner_positions_m(), "lights": mdl.light_positions_m(), "walls": mdl.rf_barriers_m(),
                       "beacons": mdl.beacon_positions_m(), "points": cal.data["points"]}, sort_keys=True, default=str)


def test_each_scan_gets_a_record_and_a_new_scan_of_the_same_room_is_a_rescan(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, _scan())
    assert "rescan_of" not in first and len(_recs(h)) == 1
    second = _upload(h, conn, _scan(4.3, back_door=True))
    assert second["rescan_of"]["name"] == first["map"]["name"] and len(_recs(h)) == 2
    rec = next(r for r in _recs(h).values() if r["map_id"] == second["map"]["id"])
    assert rec["rooms"] == ["Kitchen"] and rec["rescan_of"] == next(r["id"] for r in _recs(h).values() if r["map_id"] == first["map"]["id"])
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
    out = _take(h, conn, sid, room="Kitchen")
    assert out["ok"] is True and out["room"] == "Kitchen" and len(_backups(tmp_path)) == n + 1
    now = mdl.room_geometry_m()["Kitchen"]["points_m"]
    xs, ys = [p[0] for p in now], [p[1] for p in now]
    assert (max(xs) - min(xs), max(ys) - min(ys)) == pytest.approx((4.3, 3.0), abs=0.03)
    assert _attached(mdl, cal) == attached, "receivers, lights, signal walls, beacons and calibration points stay"
    assert "Kitchen" in ms.get_map("n1")["room_bounds"]
    assert _take(h, conn, sid, room="Kitchen")["code"] == "decided"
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
    assert _take(h, conn, sid, room="Kitchen")["ok"] is True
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


def test_a_first_scan_is_no_rescan_and_its_record_outlives_its_plan_as_history_only(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-22 (1.1 to 1.3): a scan's plan deleted (often because the scan was wrong), its record is kept, and
    is history only: a later scan of the room is no new scan of it and lines up on nothing of it; a backup restored
    with the plan finds the record speaking again (nothing was written when the plan went)."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, _scan())
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=first["map"]["id"])["rescan"] is False
    from tests.test_house3d_store import _run
    plan, placed = copy.deepcopy(ms.get_map(first["map"]["id"])), copy.deepcopy(mdl.map_transform(first["map"]["id"]))
    kept = copy.deepcopy(_recs(h))
    _run(ms.async_delete_map(first["map"]["id"]))
    assert _recs(h) == kept, "deleting a plan writes nothing to its record"
    second = _upload(h, conn, _scan(4.3))
    assert "rescan_of" not in second and len(_recs(h)) == 2
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=second["map"]["id"])
    assert pv["rescan"] is False and pv["changes"] == []
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=first["map"]["id"])["code"] == "no_record", "a deleted plan's record answers for nothing"
    assert first["map"]["id"] not in _call(SH.ws_scan_history, h, conn)["scans"]
    ms.data["maps"].append(plan)                                 # as a backup restored with the plan has it
    mdl.data["map_transforms"][plan["id"]] = placed
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first["map"]["id"])
    assert pv["ok"] is True and [x["name"] for x in pv["scans"]][0] == first["map"]["name"]


def test_scans_added_before_records_were_kept_are_read_from_their_plans(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _upload(h, conn, _scan())["map"]["id"]
    b = _upload(h, conn, _scan(4.3))["map"]["id"]
    _recs(h).clear()                                           # as an install from before this version has it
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


# ═══ review fixes (2026-12-21): line-up by the overlap, placed by hand, flips, change keys, walls beside walls ═════

def _moved_lines(lines, move):
    return [[SH.moved(a, *move), SH.moved(b, *move)] for a, b in lines]


def _floor_scan(dx=0.0, dy=0.0):
    """A 16 x 8 m floor whose corner room is the 4 x 3 m room: outside walls, the room's two inner walls, two more."""
    lines = [[[0, 0], [16, 0]], [[16, 0], [16, 8]], [[16, 8], [0, 8]], [[0, 8], [0, 0]], [[4, 0], [4, 3]], [[4, 3], [0, 3]],
             [[8, 0], [8, 8]], [[8, 5], [16, 5]], [[11, 0], [11, 5]]]
    return [[[a[0] + dx, a[1] + dy], [b[0] + dx, b[1] + dy]] for a, b in lines]


def test_a_whole_floor_scanned_after_a_room_lines_up_on_that_room():
    """A1: the later scan covers far more than the place knew; scored on what the two share (the room), it lines up, and
    every wall it adds is laid where the room puts it, with no false change."""
    a = _place_scan(1, _square())
    b = _place_scan(2, _floor_scan(0.2, -0.1), placed="upload")
    fit = SH.fit_lines(_square(), _floor_scan(0.2, -0.1))
    assert fit["score"] < SH.REG_MIN <= fit["overlap"], "most of the floor lies on nothing known: the overlap is what counts"
    m = SH.build_place([a, b])
    row = m["scans"][1]
    assert row["lined_up"] is True and row["moved_m"] == pytest.approx(0.22, abs=0.03) and m["changes"] == []
    inner = [w for w in m["walls"] if w["seen_by"] == ["s2"] and abs(w["line"][0][0] - w["line"][1][0]) < 0.05]
    assert inner and all(abs(w["line"][0][0] - round(w["line"][0][0])) < 0.03 for w in inner), "added where the room puts them"


def test_a_scan_that_wont_line_up_is_left_out_never_merged_where_it_stands():
    diamond = [[[2, 0], [4, 1.5]], [[4, 1.5], [2, 3]], [[2, 3], [0, 1.5]], [[0, 1.5], [2, 0]]]
    m = SH.build_place([_place_scan(1, _square()), _place_scan(2, diamond, placed="upload")])
    row = m["scans"][1]
    assert row["lined_up"] is False and row["left_out"] == "not_lined_up" and "s2" not in m["moves"]
    assert len(m["walls"]) == 4 and all(w["seen_by"] == ["s1"] for w in m["walls"]), "nothing of it merged"
    apart = SH.build_place([_place_scan(1, _square()), _place_scan(2, _square(30.0, 0.0), placed="upload")])
    assert apart["scans"][1]["left_out"] == "apart"


def test_a_door_less_room_is_never_turned_round_by_its_own_symmetry():
    """A2 (symmetric): a room with no door is the same turned half round; the walls can't tell, so the placement the
    house has stands. Jittered thirty ways, placed by nothing (the wide search, each quarter turn)."""
    import random
    rnd = random.Random(7)
    for _ in range(30):
        move = (math.radians(rnd.uniform(-3, 3)), (2.0, 1.5), (rnd.uniform(-0.3, 0.3), rnd.uniform(-0.3, 0.3)))
        m = SH.build_place([_place_scan(1, _square()), _place_scan(2, _moved_lines(_square(), move), placed=False)])
        assert m["scans"][1]["lined_up"] is True and abs(m["scans"][1]["turn_deg"]) < 5, m["scans"][1]


def test_a_wide_search_turn_is_said_as_the_least_turn_never_most_of_a_full_turn():
    """B2: walls lying at 40 degrees, a scan of them at 50 placed by nothing: the wide search's quarter-turn starts run
    up to nearly a full turn, so the line-up was found as 350 degrees, and the least-turn choice between it and its
    half-turn twin (the room is the same turned half round) took the 170 degree flip. Said as -10, it is no flip."""
    known = _moved_lines(_square(), (math.radians(40), (2.0, 1.5), (0.0, 0.0)))
    scan = _moved_lines(_square(), (math.radians(50), (2.0, 1.5), (0.0, 0.0)))
    row = SH.build_place([_place_scan(1, known), _place_scan(2, scan, placed=False)])["scans"][1]
    assert row["lined_up"] is True and row["turn_deg"] == pytest.approx(-10.0, abs=1.0) and row["flip"] is False and row["ask"] is True, row
    fit = SH.fit_lines(known, scan, turn_max=0.1, shift_max=0.5, starts=[(math.radians(350), (0.0, 0.0))])
    assert fit["turn"] == pytest.approx(math.radians(-10), abs=0.02), "what fit_lines returns is the least turn too"
    assert SH.wrap(math.pi) == pytest.approx(math.pi) and SH.wrap(-math.pi) == pytest.approx(math.pi) and SH.wrap(math.radians(-370)) == pytest.approx(math.radians(-10))


def test_a_scan_lined_up_by_hand_is_only_refined_where_it_stands():
    """A2 (hand-lined): its placement is no longer the one it came with, so the owner lined it up: looked for near there
    only (never the wide search, which could turn it round or carry it metres)."""
    t0 = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 4.0, "scale_y_m": 3.0}
    t1 = {**t0, "origin_x_m": 0.4}
    assert SH._placed({"placement": t0}, {"fit": False}, t1) == "hand"
    assert SH._placed({"placement": t0}, {"fit": False}, t0) is False and SH._placed({"placement": t0}, {"fit": True}, t0) == "upload"
    # Fitted by its upload, then nudged by hand: the owner's (the change asked first, to the millimetre, not the
    # agreement predicate's 20 cm), so the wide search never runs on it; the stores' rounding is not a nudge.
    for nudged in ({**t0, "origin_x_m": 0.03}, {**t0, "rotation_rad": math.radians(0.5)}, {**t0, "scale_x_m": 4.01}):
        assert SH._placed({"placement": t0}, {"fit": True}, nudged) == "hand", nudged
    assert SH._placed({"placement": t0}, {"fit": True}, {**t0, "origin_x_m": 0.00004}) == "upload"
    assert SH._placed({"placement": None}, {"fit": True}, t0) == "hand", "placed since a record with none"
    door = [{"line": [[1.0, 3.0], [1.9, 3.0]], "kind": "door"}]
    known = _place_scan(1, _square(), openings=door)
    far = _moved_lines(_square(), (0.0, (2.0, 1.5), (1.6, 1.2)))
    far_door = [{"line": [[2.6, 4.2], [3.5, 4.2]], "kind": "door"}]
    by_hand = SH.build_place([known, _place_scan(2, far, placed="hand", openings=far_door)])
    # The owner's line-up is where the place stands (review 2026-12-28 of round 5c): never carried to the older scan, it
    # anchors the place, and the older scan, placed by its upload, is lined up on it (its own wide search) instead.
    assert by_hand["anchor"] == "s2" and by_hand["moves"]["s2"] == (0.0, (0.0, 0.0), (0.0, 0.0)), "where the owner put it"
    assert by_hand["scans"][0]["lined_up"] is True and by_hand["scans"][0]["shift_m"] == pytest.approx(2.0, abs=0.05)
    by_upload = SH.build_place([known, _place_scan(2, far, placed="upload", openings=far_door)])
    assert by_upload["scans"][1]["lined_up"] is True and by_upload["scans"][1]["shift_m"] == pytest.approx(2.0, abs=0.05)


def test_a_scan_turned_half_round_is_lined_up_by_its_door_and_asked_first():
    """A2 (flipped): a scan whose file lies half turned, placed by nothing: its door says which way round, and the
    line-up is a flip the card asks about before Take turns its plan."""
    door = [{"line": [[1.0, 3.0], [1.9, 3.0]], "kind": "door"}]
    flip = (math.pi, (2.0, 1.5), (0.1, 0.05))
    b = _place_scan(2, _moved_lines(_square(), flip), placed=False,
                    openings=[{"line": _moved_lines([door[0]["line"]], flip)[0], "kind": "door"}])
    m = SH.build_place([_place_scan(1, _square(), openings=door), b])
    row = m["scans"][1]
    assert row["lined_up"] is True and abs(abs(row["turn_deg"]) - 180) < 5 and row["ask"] is True and row["flip"] is True and row["doors"] >= 1


def test_one_change_per_known_wall_named_by_that_wall_and_kept_with_it():
    """B3: two pieces of one scan's wall along one known wall are one change; taking it doesn't cut the wall; the
    answer is named by the known wall (the scan that first saw it, its place there), so it never lands on another."""
    a = _place_scan(1, _square())
    pieces = _square()[:3] + [[[4.0, 3.25], [2.2, 3.25]], [[1.8, 3.25], [0.0, 3.25]]]
    m = SH.build_place([a, _place_scan(2, pieces)])
    (c,) = m["changes"]
    assert c["key"] == "wall:s1#3:s2" and c["to"][0][0] == pytest.approx(4.0) and c["to"][1][0] == pytest.approx(0.0)
    took = SH.build_place([a, _place_scan(2, pieces)], {"accepted": [c["key"]]})
    back = [w for w in took["walls"] if abs(w["line"][0][1] - 3.25) < 1e-6]
    assert len(back) == 1 and abs(back[0]["line"][0][0] - back[0]["line"][1][0]) == pytest.approx(4.0), "the whole wall, not a piece"
    # The first scan left out: the walls are now the second scan's own, and the answer given about the first's wall
    # applies to none of them (asked again, nothing moved silently).
    s2 = _place_scan(2, list(reversed(_square())) + [[[0.0, 1.0], [1.0, 1.0]]])
    s3 = _place_scan(3, _square()[:3] + [[[4.0, 3.25], [0.0, 3.25]]])
    full = SH.build_place([a, s2, s3], {"accepted": ["wall:s1#3:s3"]})
    assert full["changes"] == [] and full["answered"][0]["key"] == "wall:s1#3:s3"
    left = SH.build_place([{**a, "dropped": True}, s2, s3], {"accepted": ["wall:s1#3:s3"]})
    assert [c["key"] for c in left["changes"]] == ["wall:s2#0:s3"] and not any(abs(w["line"][0][1] - 3.25) < 1e-6 for w in left["walls"])


def test_a_wall_beside_a_known_one_is_added_unless_the_known_one_should_have_been_seen():
    """B4: a closet's wall 30 cm in front of the back wall, the back wall seen too, is another wall (both kept, no change).
    A wall built in front of the back wall, the back wall now behind it and unseen, is added too (it can't be seen, so its
    absence says nothing). A back wall found further out, where the old one should have been seen in the space scanned,
    has moved: a change."""
    a = _place_scan(1, _square())
    closet = _place_scan(2, _square() + [[[0.0, 2.7], [1.5, 2.7]]])
    m = SH.build_place([a, closet])
    assert m["changes"] == [] and len(m["walls"]) == 5 and m["scans"][1]["added"] == {"walls": 1}
    shorter = _place_scan(2, _square(d=2.7), outlines=[{"poly": _box(0, 0, 4, 2.7)}])
    m2 = SH.build_place([a, shorter])
    assert m2["changes"] == [] and any(abs(w["line"][0][1] - 3.0) < 1e-6 for w in m2["walls"]), "the room never shrinks on a scan's say"
    longer = _place_scan(2, _square(d=3.3), outlines=[{"poly": _box(0, 0, 4, 3.3)}])
    assert [c["kind"] for c in SH.build_place([a, longer])["changes"]] == ["wall_moved"]


def test_a_wall_within_a_walls_thickness_is_the_same_wall():
    """B5: a scan repeats to about 5 cm and apps put a wall on its face or its middle: within a wall's thickness it is the
    same wall, confirmed, never a change."""
    assert SH.WALL_MOVED_M == 0.15
    a = _place_scan(1, _square())
    b = _place_scan(2, _square()[:3] + [[[4.0, 3.08], [0.0, 3.08]]])
    m = SH.build_place([a, b])
    assert m["changes"] == [] and m["scans"][1]["confirmed"] == {"walls": 4}


def test_a_scan_is_linked_to_every_earlier_scan_of_its_place():
    """B4: a floor's scan after a kitchen and a dining room scanned on their own is a scan of both."""
    snap = {"stored": {}, "maps": {f"m{i}": {"id": f"m{i}", "kind": "scan"} for i in (1, 2, 3)}, "t": {}, "places": {}, "cache": {}}
    recs = [{"id": f"imp_{i}", "map_id": f"m{i}", "at": f"2026-12-2{i}", "floor_id": "main", "rooms": rooms}
            for i, rooms in ((1, ["Kitchen"]), (2, ["Dining"]), (3, ["Kitchen", "Dining"]))]
    assert [r["id"] for r in SH._linked(recs, recs[2], snap)] == ["imp_1", "imp_2"]


def test_a_plan_from_another_app_is_no_scans_older_twin_spatial_context_included():
    """Review B1 (#108): every kind of plan file plan_file_import reads but DXF (which a LiDAR scan may be exported as) is a
    drawing, never linked into a place's scans, Spatial Context's layouts too; and the scans' list names each kind."""
    from pathlib import Path
    assert set(WM.SCAN_NAMES) - {"dxf"} <= set(SH.PLAN_FILES) and "spatial_context" in SH.PLAN_FILES
    snap = {"stored": {}, "maps": {f"m{i}": {"id": f"m{i}", "kind": "scan"} for i in (1, 2, 3)}, "t": {}, "places": {}, "cache": {}}
    recs = [{"id": f"imp_{i}", "map_id": f"m{i}", "at": f"2026-12-2{i}", "floor_id": "main", "rooms": ["Kitchen"], "file": f}
            for i, f in ((1, "json"), (2, "spatial_context"), (3, "usdz"))]
    assert SH._linked(recs, recs[1], snap) == [], "a Spatial Context plan is linked to the scans before it"
    assert [r["id"] for r in SH._linked(recs, recs[2], snap)] == ["imp_1"], "a scan is linked to a Spatial Context plan"
    js = (Path(SH.__file__).parent / "www" / "padspan-ha" / "views" / "scan_history.js").read_text(encoding="utf-8")
    words = js[js.index("const FILES = () => ({"):js.index("});", js.index("const FILES = () => ({"))]
    assert all(f"{kind}: t(" in words for kind in WM.SCAN_NAMES) and 'spatial_context: t("Spatial Context")' in words


def test_a_places_model_is_built_once_for_the_same_scans_and_answers():
    """B6: the card, Take, Keep and the upload read one model, rebuilt only when a record, placement or answer differs."""
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 4.0, "scale_y_m": 3.0}
    s3 = {"walls": [{"w": [q[0][0] / 4, q[0][1] / 3, q[1][0] / 4, q[1][1] / 3]} for q in _square()]}
    stored = {f"imp_{i}": {"id": f"imp_{i}", "map_id": f"m{i}", "at": str(i), "floor_id": "main", "rooms": ["Kitchen"], "placement": t,
                           "s3": s3, "place": "imp_1"} for i in (1, 2)}
    snap = {"stored": stored, "maps": {f"m{i}": {"id": f"m{i}", "kind": "scan"} for i in (1, 2)}, "t": {"m1": t, "m2": t}, "places": {}, "cache": {}}
    every = SH._records_of(snap)
    one = SH.place_model(snap, every[1], every)
    assert SH.place_model(snap, every[1], every) is one and len(snap["cache"]) == 1
    snap["places"] = {"imp_1": {"dropped": ["imp_2"]}}
    assert SH.place_model(snap, every[1], every) is not one and len(snap["cache"]) == 1, \
        "rebuilt for the answer, replacing the place's older model (2026-12-27: every reader asks places_now)"


def test_a_records_size_is_bounded_and_its_walls_kept_once():
    """B7: each kind capped; the walls are kept with their heights only."""
    from custom_components.padspan_ha import ws_common
    from custom_components.padspan_ha.const import SCAN_HISTORY_STORE_KEY
    frame = {"across_m": 10.0, "down_m": 10.0, "turn_rad": 0.0, "shift_m": [0.0, 0.0], "walls": [], "openings": [], "rooms": []}
    ring = [[5 + 4 * math.cos(k / 100), 5 + 4 * math.sin(k / 100)] for k in range(629)]
    parsed = {"scan3d": {"walls": [{"a_m": [0, k * 0.01], "b_m": [5, k * 0.01], "foot_m": 0, "top_m": 2.5,
                                    "profile": [[j / 100, 2.5] for j in range(100)]} for k in range(500)],
                         "floors": [{"points_m": ring, "height_m": 0.0}] * 40, "objects": [{"category": "table", "points_m": ring}] * 200,
                         "doors": [{"a_m": [0, 0], "b_m": [1, 0]}] * 100, "sections": [{"label": "Kitchen", "center_m": [1, 1]}] * 40}}
    d = SH.details_of(parsed, frame)
    assert len(d["walls"]) == SH.WALLS_MAX and sum(1 for w in d["walls"] if w.get("profile")) == SH.TOPS_MAX
    assert max(len(w.get("profile") or []) for w in d["walls"]) <= SH.TOP_POINTS_MAX + 1
    assert len(d["floors"]) == SH.FLOORS_MAX and max(len(f["p"]) for f in d["floors"]) <= SH.POINTS_MAX + 1
    assert len(d["objects"]) == SH.OBJECTS_MAX and len(d["doors"]) == SH.DOORS_MAX and len(d["sections"]) == SH.SECTIONS_MAX
    assert ws_common._DATA_KEY_MAP[SCAN_HISTORY_STORE_KEY] == DATA_SCAN_HISTORY and SCAN_HISTORY_STORE_KEY in ws_common._BACKUP_ONLY_ONCE_WRITTEN
    assert SCAN_HISTORY_STORE_KEY in ws_common._ALL_STORE_KEYS


def test_records_live_in_their_own_store_not_the_maps_store(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    assert SH.KEY not in ms.data and SH.PLACES not in ms.data and len(_recs(h)) == 1
    assert (tmp_path / ".storage" / "padspan_ha.scan_history").exists()


def test_take_asks_before_turning_a_plan_round(monkeypatch, tmp_path, disk):  # noqa: F811
    """A2: a scan whose upload didn't place it, lying half turned: its door lines it up the other way round, the card
    shows the turn, and Take asks before it turns the plan; asked again with the turn accepted, it takes."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan())["map"]["id"]                 # one door, on the front wall: the walls alone can't tell
    t = mdl.map_transform(sid)
    mid = fabric_truth.placement_metres(t, 0.5, 0.5)
    turned = SH.compose(t, math.pi, (mid[0], mid[1]), (0.0, 0.0))
    mdl.data["map_transforms"][sid] = turned
    ms.get_map(sid)["scan"]["placed"] = {**(ms.get_map(sid)["scan"].get("placed") or {}), "fit": None}
    rid = next(k for k, r in _recs(h).items() if r["map_id"] == sid)
    _recs(h)[rid] = {**_recs(h)[rid], "placement": SH._placement(turned)}
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    lu = pv["lined_up"]
    assert lu["ok"] is True and abs(abs(lu["turn_deg"]) - 180) < 5 and lu["ask"] is True and lu["flip"] is True and lu["door"] is True
    r = _take(h, conn, sid, room="Kitchen")
    assert r["ok"] is False and r["code"] == "turn" and r["needs"] == "accept_turn"
    assert mdl.map_transform(sid) == turned, "nothing changed"
    assert r["turn_deg"] == lu["turn_deg"], "the turn asked about is the one the card shows"
    # "Take it, turned" goes ahead only on the turn the owner was shown: another turn (the line-up changed since), or
    # none said, is asked again, nothing changed.
    for said in ({}, {"turn_deg": r["turn_deg"] + 5.0}):
        again = _take(h, conn, sid, room="Kitchen", accept_turn=True, **said)
        assert again["ok"] is False and again["code"] == "turn" and again["turn_deg"] == r["turn_deg"] and mdl.map_transform(sid) == turned
    ok = _take(h, conn, sid, room="Kitchen", accept_turn=True, turn_deg=r["turn_deg"])
    assert ok["ok"] is True and ok["laid"] is True and _counts(h)["turn_asked"] == 3


def test_take_keeps_what_an_earlier_scan_saw_and_writes_every_plan_the_room_is_on(monkeypatch, tmp_path, disk):  # noqa: F811
    """B4 and C9: the later scan is narrower (it never saw the wall 30 cm further out, behind its own): the room takes
    the outline the two show together, not the later one's alone; and every plan the room is traced on gets it, Undo
    putting each back."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan(4.3))
    second = copy.deepcopy(ms.get_map("n1"))
    second.update(id="n2", name="Second plan")
    ms.data["maps"].append(second)
    mdl.data["map_transforms"]["n2"] = copy.deepcopy(mdl.map_transform("n1"))
    sid = _upload(h, conn, _scan(4.0))["map"]["id"]
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    assert pv["changes"] == [] and pv["rooms"][0]["area_new"] == pytest.approx(12.9, abs=0.1)
    before = {p: copy.deepcopy(ms.get_map(p)["room_bounds"]["Kitchen"]) for p in ("n1", "n2")}
    assert _take(h, conn, sid, room="Kitchen")["ok"] is True
    now = mdl.room_geometry_m()["Kitchen"]["points_m"]
    assert max(p[0] for p in now) - min(p[0] for p in now) == pytest.approx(4.3, abs=0.05)
    assert all(ms.get_map(p)["room_bounds"]["Kitchen"] != before[p] for p in ("n1", "n2"))
    assert _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen")["left_as_is"] == 0
    assert all(ms.get_map(p)["room_bounds"]["Kitchen"] == before[p] for p in ("n1", "n2"))
