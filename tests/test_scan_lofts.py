"""Lofts in a LiDAR room scan (loft_finder.py, scan_lofts.py, roomplan_import's heights and Full Dataset ZIP; the owner's
ask, 2026-12-21: an open-plan living room and kitchen with two lofts over it, "identifying the two lofts in that space
... build that intelligence").

Held here, on scans made in code in RoomPlan's own JSON encoding (an open-plan room 10 x 6 m, its floor 1.3 m under the
phone's start height, two lofts 2.75 m up: one over the kitchen end, one in the far corner of the living room):
  the finder    railings seen from below: two lofts cut from the room along them; walked onto: two lofts from their own
                floors, sure; wall heights only (or one iOS 17 wall whose top steps): a hint, no loft; a plain room with
                an island and a cabinet over the fridge: nothing; a double-height room with no loft: its rise, no loft
  the reading   heights from the scan's own main floor, apart from the plan (whose walls, rooms and openings read as
                before); a Full Dataset ZIP read by its room.json (in a folder); a plain USDZ as before
  the record    the lofts in the scan picture's fractions, as plan_frame put its walls
  Keep          a backup first; the loft a room on the floor at its height, placed by the scan's own placement; its open
                edges Open (Loft) walls, railed where seen; the room below its rise; Undo puts each back; refused before
                the scan is lined up, with no floor at its height, or with a name a room has; a room already drawn there
                is the loft; Not a loft and its Undo; the usage report's words
A made-up house only: no real house data.
"""
from __future__ import annotations

import base64
import copy
import io
import json
import math
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from custom_components.padspan_ha import loft_finder as LF
from custom_components.padspan_ha import plan_file_import as PF
from custom_components.padspan_ha import roomplan_import as RP
from custom_components.padspan_ha import scan_lofts as SL
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")

# ── The scans, in RoomPlan's JSON (Swift's JSONEncoder: 16-number column-major transforms, Y up, metres, the vertical
# origin the phone's start height; floors' local XY plane the world's XZ; enums as {"wall": {}}) ─────────────────────
FLOOR_Y = -1.30      # the main floor, in the scan's world
LOFT = 2.75          # the lofts' floor over the main floor
UNDER = 2.45         # their underside (a 0.30 m slab)
TALL = 5.20          # the double-height walls
_ids = iter(range(1, 10_000))


def _id() -> str:
    return f"00000000-0000-4000-8000-{next(_ids):012d}"


def _wall(a, b, foot, height, kind="wall", poly=None):
    """A vertical surface from plan point a = (x, z) to b, its foot `foot` metres over the main floor."""
    dx, dz = b[0] - a[0], b[1] - a[1]
    w = math.hypot(dx, dz)
    ux, uz = dx / w, dz / w
    t = [ux, 0, uz, 0, 0, 1, 0, 0, uz, 0, -ux, 0, (a[0] + b[0]) / 2, FLOOR_Y + foot + height / 2, (a[1] + b[1]) / 2, 1]
    return {"category": {kind: {"isOpen": False}} if kind == "door" else {kind: {}}, "confidence": {"high": {}}, "dimensions": [w, height, 0],
            "identifier": _id(), "polygonCorners": poly or [], "story": 0, "transform": t}


def _floor(poly, rel_y):
    xs, zs = [p[0] for p in poly], [p[1] for p in poly]
    cx, cz = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2
    t = [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, cx, FLOOR_Y + rel_y, cz, 1]       # local x -> +X, y -> -Z, z (normal) -> +Y
    return {"category": {"floor": {}}, "confidence": {"high": {}}, "dimensions": [max(xs) - min(xs), max(zs) - min(zs), 0], "identifier": _id(),
            "polygonCorners": [[p[0] - cx, -(p[1] - cz), 0.0] for p in poly], "story": 0, "transform": t}


def _obj(cat, cx, cz, size, foot, yaw_deg=0.0):
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    t = [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, cx, FLOOR_Y + foot + size[1] / 2, cz, 1]
    return {"attributes": {}, "category": {cat: {}}, "confidence": {"high": {}}, "dimensions": list(size), "identifier": _id(), "story": 0, "transform": t}


def _section(label, x, z):
    return {"center": [x, FLOOR_Y, z], "label": label, "story": 0}


def _doc(walls, floors, objects, doors=()):
    return {"coreModel": "", "doors": list(doors), "floors": floors, "objects": objects, "openings": [],
            "sections": [_section("kitchen", 1.6, 3.0), _section("livingRoom", 6.0, 3.2)], "story": 0, "version": 2, "walls": walls, "windows": []}


# The plan: x across 0..10, z 0..6. Loft A over the kitchen end (x 0..3, all of z: one straight edge at x = 3); loft B
# in the living room's far corner (x 7.5..10, z 0..3.5: an L-shaped edge). Walls under a loft 2.45 m, round the open part 5.20 m.
def _outer():
    return [_wall((0, 0), (3, 0), 0, UNDER), _wall((3, 0), (7.5, 0), 0, TALL), _wall((7.5, 0), (10, 0), 0, UNDER),
            _wall((10, 0), (10, 3.5), 0, UNDER), _wall((10, 3.5), (10, 6), 0, TALL),
            _wall((10, 6), (3, 6), 0, TALL), _wall((3, 6), (0, 6), 0, UNDER), _wall((0, 6), (0, 0), 0, UNDER)]


def _rails_below():
    h = (LOFT + 1.0) - UNDER                    # from below: the fascia from the underside up to the rail's top
    return [_wall((3, 0), (3, 6), UNDER, h), _wall((7.5, 0), (7.5, 3.5), UNDER, h), _wall((7.5, 3.5), (10, 3.5), UNDER, h)]


def _objects(stairs=True, upto=None):
    objs = [_obj("sofa", 5.5, 4.2, (2.1, 0.85, 0.95), 0), _obj("table", 5.4, 2.8, (1.2, 0.45, 0.7), 0),
            _obj("refrigerator", 0.45, 1.0, (0.9, 1.8, 0.75), 0), _obj("stove", 0.45, 3.0, (0.76, 0.92, 0.65), 0),
            _obj("storage", 0.45, 1.0, (0.9, 0.45, 0.4), 1.95),                 # a cabinet over the fridge: a classic false alarm
            _obj("television", 9.7, 4.8, (1.4, 0.8, 0.08), 1.75, 90)]
    if stairs:
        objs.append(_obj("stairs", 3.6, 4.9, (0.8, LOFT, 2.0), 0))
    return objs[:upto] if upto else objs


def scene(name: str) -> dict:
    base = [_floor([(0, 0), (10, 0), (10, 6), (0, 6)], 0.0)]
    if name == "below":
        return _doc(_outer() + _rails_below(), base, _objects())
    if name == "walked":
        own = [_wall((0, 0), (3, 0), LOFT, TALL - LOFT), _wall((0, 6), (0, 0), LOFT, TALL - LOFT),
               _wall((7.5, 0), (10, 0), LOFT, TALL - LOFT), _wall((10, 0), (10, 3.5), LOFT, TALL - LOFT)]
        floors = base + [_floor([(0, 0), (3, 0), (3, 6), (0, 6)], LOFT), _floor([(7.5, 0), (10, 0), (10, 3.5), (7.5, 3.5)], LOFT)]
        objs = _objects() + [_obj("bed", 1.4, 3.0, (1.6, 0.5, 2.1), LOFT), _obj("chair", 8.6, 1.4, (0.7, 0.9, 0.7), LOFT),
                             _obj("table", 9.2, 0.6, (1.2, 0.75, 0.6), LOFT)]
        return _doc(_outer() + _rails_below() + own, floors, objs)
    if name == "heights":
        return _doc(_outer(), base, _objects(stairs=False))
    if name == "polywall":                       # the z = 0 side one iOS 17 wall whose top steps down under each loft
        lo = UNDER - TALL / 2
        poly = [[-5, -TALL / 2, 0], [5, -TALL / 2, 0], [5, lo, 0], [2.5, lo, 0], [2.5, TALL / 2, 0], [-2, TALL / 2, 0], [-2, lo, 0], [-5, lo, 0]]
        return _doc([_wall((0, 0), (10, 0), 0, TALL, poly=poly)] + _outer()[3:], base, _objects(upto=6))
    if name == "plain":                          # 2.44 m, a kitchen island read as a short wall, a cabinet up high
        W = [_wall((0, 0), (10, 0), 0, 2.44), _wall((10, 0), (10, 6), 0, 2.44), _wall((10, 6), (0, 6), 0, 2.44), _wall((0, 6), (0, 0), 0, 2.44),
             _wall((2, 2), (4.5, 2), 0, 0.92)]
        return _doc(W, base, _objects(upto=6))
    if name == "tall":                           # double height all round, no loft
        W = [_wall((0, 0), (10, 0), 0, TALL), _wall((10, 0), (10, 6), 0, TALL), _wall((10, 6), (0, 6), 0, TALL), _wall((0, 6), (0, 0), 0, TALL)]
        return _doc(W, base, _objects(upto=5))
    raise ValueError(name)


def _bytes(doc: dict) -> bytes:
    return json.dumps(doc).encode("utf-8")


def _found(name: str) -> dict:
    return LF.find_lofts(RP.parse_roomplan(_bytes(scene(name)))["scan3d"])


def _ring(P) -> set:
    return {(round(p[0], 2), round(p[1], 2)) for p in P}


# ═══ the finder ══════════════════════════════════════════════════════════════

def test_railings_seen_from_below_give_two_lofts_cut_from_the_room():
    got = _found("below")
    assert len(got["lofts"]) == 2, got
    a, b = sorted(got["lofts"], key=lambda lf: lf["outline_m"][0][0])
    assert _ring(a["outline_m"]) == {(0, 0), (3, 0), (3, 6), (0, 6)} and _ring(b["outline_m"]) == {(7.5, 0), (10, 0), (10, 3.5), (7.5, 3.5)}
    assert a["floor_m"] == b["floor_m"] == LOFT and a["confidence"] == b["confidence"] == "medium"
    assert (a["over"], b["over"]) == ("Kitchen", "Living room"), "the scan's room label nearest each"
    assert {"railing", "wall_heights"} <= set(a["evidence"]) and "raised_floor" not in a["evidence"]
    assert [(e["a_m"], e["b_m"], e["railing_seen"]) for e in a["open_edges"]] == [([3.0, 0.0], [3.0, 6.0], True)], "its edge along the walls is no open edge"
    assert len(b["open_edges"]) == 2 and all(e["railing_seen"] for e in b["open_edges"])
    assert got["rises"]["to_m"] == TALL and got["rises"]["open_area_m2"] == pytest.approx(60 - 18 - 8.75, abs=0.1)
    assert got["hints"] == [] and got["normal_top_m"] == UNDER
    assert got["stairs"] and got["stairs"][0]["rises_m"] == LOFT


def test_walked_onto_the_lofts_are_their_own_floors_and_sure():
    got = _found("walked")
    assert len(got["lofts"]) == 2 and {lf["confidence"] for lf in got["lofts"]} == {"high"}
    for lf in got["lofts"]:
        assert {"raised_floor", "railing", "raised_wall", "furniture"} <= set(lf["evidence"]) and lf["floor_m"] == LOFT
    assert sorted(lf["area_m2"] for lf in got["lofts"]) == [8.8, 18.0]


@pytest.mark.parametrize("name", ["heights", "polywall"])
def test_wall_heights_alone_are_a_hint_and_no_loft(name):
    got = _found(name)
    assert got["lofts"] == [] and got["hints"] == [{"underside_m": UNDER, "why": "wall_heights"}], "the underside the walls stop at, as measured"
    assert got["rises"]["to_m"] == TALL


def test_a_plain_room_with_an_island_and_a_high_cabinet_has_nothing():
    got = _found("plain")
    assert got["lofts"] == [] and got["hints"] == [] and got["rises"] is None and got["normal_top_m"] == 2.44


def test_a_double_height_room_with_no_loft_rises_and_has_no_loft():
    got = _found("tall")
    assert got["lofts"] == [] and got["hints"] == [] and got["rises"]["to_m"] == TALL and got["rises"]["open_area_m2"] == 60.0


def test_a_railing_with_nothing_saying_which_side_is_a_hint_not_a_guess():
    """Conservative: a railing up high in a plain room of one height can't say which side the loft is on."""
    W = [_wall((0, 0), (10, 0), 0, 2.6), _wall((10, 0), (10, 6), 0, 2.6), _wall((10, 6), (0, 6), 0, 2.6), _wall((0, 6), (0, 0), 0, 2.6),
         _wall((5, 0), (5, 6), LOFT, 1.0)]
    got = LF.find_lofts(RP.parse_roomplan(_bytes(_doc(W, [_floor([(0, 0), (10, 0), (10, 6), (0, 6)], 0.0)], [])))["scan3d"])
    assert got["lofts"] == [] and got["hints"] == [{"level_m": LOFT, "why": "side_unknown"}]


def test_the_finder_takes_anything():
    assert LF.find_lofts(None)["lofts"] == [] and LF.find_lofts({"walls": [{"a_m": "x"}]})["lofts"] == []
    assert LF.main_floor_y([], []) is None and LF.main_floor_y([], [-1.0, 1.5]) == -1.0


# ═══ the reading: heights beside the plan, and the Full Dataset ZIP ════════════

def test_the_heights_are_from_the_scans_own_floor_and_the_plan_is_as_before():
    p = RP.parse_roomplan(_bytes(scene("walked")))
    s3 = p["scan3d"]
    assert s3["floor_y"] == FLOOR_Y, "the phone started 1.3 m over the floor"
    assert all(set(w) == {"a_m", "b_m"} for w in p["walls"]), "the plan's walls are their two ends, as before"
    assert len(s3["walls"]) == len(p["walls"]) and {(w["foot_m"], w["top_m"]) for w in s3["walls"]} == {
        (0.0, UNDER), (0.0, TALL), (UNDER, LOFT + 1.0), (LOFT, TALL)}
    assert sorted(f["height_m"] for f in s3["floors"]) == [0.0, LOFT, LOFT]
    bed = next(o for o in s3["objects"] if o["category"] == "bed")
    assert bed["base_m"] == LOFT and bed["height_m"] == 0.5 and len(bed["points_m"]) == 4
    stairs = next(o for o in s3["objects"] if o["category"] == "stairs")
    assert stairs["base_m"] == 0.0 and stairs["height_m"] == LOFT
    assert [s["label"] for s in s3["sections"]] == ["Kitchen", "Living room"]
    poly = RP.parse_roomplan(_bytes(scene("polywall")))["scan3d"]["walls"][0]
    tops = {h for _t, h in poly["profile"]}
    assert (poly["foot_m"], poly["top_m"]) == (0.0, TALL) and min(tops) == UNDER and max(tops) == TALL, "an iOS 17 wall's top along it"


def _dataset(doc: dict, folder="Scan-2026-12-21/") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{folder}room.json", json.dumps(doc))
        z.writestr(f"{folder}session.json", "{}")
        z.writestr(f"{folder}images/frame_0001.jpg", b"\xff\xd8 not read")
    return buf.getvalue()


def test_a_full_dataset_zip_is_read_by_its_room_json():
    doc = scene("walked")
    p = PF.parse_plan_file(_dataset(doc))
    j = PF.parse_plan_file(_bytes(doc))
    assert p["file"] == "json" and p["dataset"] is True and "dataset" not in j
    for k in ("rooms", "walls", "openings", "objects", "heights_m", "scan3d"):
        assert p[k] == j[k], k
    assert len(LF.find_lofts(p["scan3d"])["lofts"]) == 2
    flat = PF.parse_plan_file(_dataset(doc, folder=""))
    assert flat["dataset"] is True and flat["walls"] == j["walls"], "room.json at the top of the zip too"


def test_an_old_zip_is_a_usdz_as_before():
    from tests.test_roomplan_import import _room, _usdz
    doc = _room(1.0, 2.0, 4.0, 3.0)
    p = PF.parse_plan_file(_usdz(doc))
    assert p["file"] == "usdz" and "dataset" not in p and p["rooms"][0]["name"] == "Kitchen" and len(p["walls"]) == 4
    assert p["scan3d"]["walls"] and all(w["foot_m"] == 0.0 for w in p["scan3d"]["walls"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("photos/a.jpg", b"no scan here")
    with pytest.raises(RP.RoomPlanParseError, match="No walls or floors were found in this USDZ"):
        PF.parse_plan_file(buf.getvalue())


def test_a_dataset_zip_is_read_within_its_bounds(monkeypatch):
    monkeypatch.setattr(RP, "ROOM_JSON_MAX", 1000)
    with pytest.raises(RP.RoomPlanParseError, match="too large"):
        RP.parse_roomplan(_dataset(scene("below")))
    monkeypatch.undo()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a/room.json", "not json")
    with pytest.raises(RP.RoomPlanParseError, match="could not read it as JSON"):
        RP.parse_roomplan(buf.getvalue())


# ═══ the record: in the scan picture's fractions ════════════════════════════

def test_the_record_is_in_the_pictures_fractions_as_its_walls_are():
    p = RP.parse_roomplan(_bytes(scene("below")))
    frame = RP.plan_frame(p)
    rec = SL.scan_record(p, frame)
    assert set(rec) == {"lofts", "rises"} and [lf["n"] for lf in rec["lofts"]] == [1, 2]
    ends = {(round(x / frame["across_m"], 4), round(y / frame["down_m"], 4)) for w in frame["walls"] for x, y in w}
    for lf in rec["lofts"]:
        assert lf["state"] == "open" and {tuple(q) for q in lf["outline"]} <= ends, "each corner a wall's end, on the picture"
        assert all(e["railing_seen"] for e in lf["edges"])
    assert rec["rises"]["to_m"] == TALL and len(rec["rises"]["outline"]) == 4
    assert SL.scan_record({"walls": []}, frame) == {} and SL.scan_record(p, None) == {}
    assert set(SL.scan_record(RP.parse_roomplan(_bytes(scene("heights"))), frame)) == {"rises", "loft_hints"}


# ═══ Keep ═════════════════════════════════════════════════════════════════════
# The made-up house of tests/test_plan_carry.py, with the scan "below" put 20 m east of its plan (world = scan + (20, 0)),
# the great room it is of drawn on the main floor, and an upper floor 2.80 m up.
_EAST = 20.0


def _house(monkeypatch, tmp_path, disk, *, placed=True, upper=True, scan="below"):  # noqa: F811
    """`placed`: True (placed on its room at upload, no doubt), False (not placed: where every new plan starts), a dict
    (the upload's own `placed`), or None (its floor had no rooms at upload)."""
    from tests.test_plan_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True
    p = RP.parse_roomplan(_bytes(scene(scan)))
    frame = RP.plan_frame(p)
    at = placed is not False
    sc = {"rooms": [], "corners": [], "heights_m": p["heights_m"], "source": "json", "room_pick": None,
          "placed": {"fit": True, "room": "Great room"} if placed is True else {"fit": False, "room": None} if placed is False else placed,
          **SL.scan_record(p, frame)}
    ms.data["maps"].append({"id": "s9", "name": "Great room scan", "kind": "scan", "floor_id": "main", "image": {"width": 1100, "height": 700},
                            "room_bounds": {}, "receivers": [], "scan": sc})
    x0, y0 = frame["shift_m"]
    mdl.data["map_transforms"]["s9"] = {"scale_x_m": frame["across_m"], "scale_y_m": frame["down_m"], "rotation_rad": 0.0, "floor_id": "main",
                                        "origin_x_m": x0 + _EAST if at else 0.0, "origin_y_m": y0 if at else 0.0, "origin_anchored": True}
    sc["lofts_pose"] = SL.pose(mdl.data["map_transforms"]["s9"])          # where the upload left it
    mdl.data["floors"] = [{"id": "main", "name": "Main", "level": 0}] + ([{"id": "upper", "name": "Upper", "level": 1}] if upper else [])
    fab = h.data[DOMAIN][DATA_FABRIC]
    _run(fab.async_correct_room("main", "Great room", {"type": "poly", "points_m": [[20, 0], [30, 0], [30, 6], [20, 6]]}))
    _run(mdl.async_ensure_rooms(["Great room"]))
    return h, conn, mdl, ms, cal


def _keep(h, conn, n=1, **kw):
    return _call(SL.ws_scan_lofts_keep, h, conn, map_id="s9", loft=n, **kw)


def _counts(h) -> dict:
    return {k.split(":", 1)[1]: v for k, v in (h.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items() if k.startswith("scan_lofts:")}  # noqa: SLF001


def _state(mdl, ms) -> str:
    fab = mdl.fabric
    return json.dumps({"rooms": mdl.room_geometry_m(), "meta": mdl.room_meta(), "bars": fab.rf_barriers_m()}, sort_keys=True, default=str)


def test_the_preview_says_where_each_loft_goes_and_writes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = _state(mdl, ms)
    out = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")
    assert out["ok"] is True and out["lined_up"] is True and len(out["lofts"]) == 2
    one = out["lofts"][0]
    assert (one["state"], one["floor"], one["room"], one["existing"]) == ("open", "Upper", "Kitchen loft", False) and "why" not in one
    assert out["lofts"][1]["room"] == "Living room loft"
    assert out["rises"] == {"to_m": TALL, "rooms": ["Great room"]}
    assert _state(mdl, ms) == before and not _backups(tmp_path)
    ms.get_map("s9")["scan"]["lofts"][1]["over"] = "Kitchen"          # two lofts over one room: two names
    assert [x["room"] for x in _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lofts"]] == ["Kitchen loft", "Kitchen loft 2"]


def test_keep_writes_the_room_its_edges_and_the_rise_after_a_backup_and_undo_puts_them_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = _state(mdl, ms)
    out = _keep(h, conn, 1)
    assert out["ok"] is True and (out["room"], out["floor"], out["made"], out["edges"]) == ("Kitchen loft", "Upper", True, 1), out
    assert out["rises"] == ["Great room"] and out["rises_m"] == TALL
    bk = _backups(tmp_path)
    assert len(bk) == 1 and bk[0]["id"] == out["backup_id"] and {"padspan_ha.fabric", "padspan_ha.model", "padspan_ha.maps"} <= set(bk[0]["stores"])
    geo = mdl.room_geometry_m()["Kitchen loft"]
    assert geo["floor_id"] == "upper" and _ring(geo["points_m"]) == {(20, 0), (23, 0), (23, 6), (20, 6)}, "placed by the scan's own placement"
    assert mdl.room_meta()["Kitchen loft"]["floor_id"] == "upper"
    bars = [b for b in mdl.fabric.rf_barriers_m() if b["name"] == "Open edge — Kitchen loft"]
    assert len(bars) == 1 and bars[0]["material"] == "open" and bars[0]["attenuation_dbm"] == 0 and bars[0]["rail"] == "glass"
    assert bars[0]["floor_id"] == "upper" and _ring(bars[0]["points_m"]) == {(23, 0), (23, 6)}
    assert mdl.room_meta()["Great room"]["height_m"] == TALL
    lf = ms.get_map("s9")["scan"]["lofts"][0]
    assert lf["state"] == "kept" and lf["kept"]["backup_id"] == out["backup_id"]
    assert _counts(h) == {"kept": 1, "kept_medium": 1}
    # The second: the rise is already there, so it is left as it is.
    two = _keep(h, conn, 2, name="  Reading   nook ")
    assert two["ok"] is True and two["room"] == "Reading nook" and two["edges"] == 2 and two["rises"] == []
    assert {b["rail"] for b in mdl.fabric.rf_barriers_m() if b["name"] == "Open edge — Reading nook"} == {"glass"}
    # Undo, newest first: everything back as it was.
    assert _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=2) == {"ok": True, "put_back": 3, "left_as_is": 0}
    u = _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=1)
    assert u == {"ok": True, "put_back": 3, "left_as_is": 0}, u
    assert _state(mdl, ms) == before
    assert [x["state"] for x in ms.get_map("s9")["scan"]["lofts"]] == ["open", "open"] and "kept" not in ms.get_map("s9")["scan"]["lofts"][0]
    assert _counts(h)["undone"] == 2


def test_undo_leaves_what_was_changed_since(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _keep(h, conn, 1)["ok"] is True
    _run(mdl.async_set_scanner_position_m("EE:FF", 21.0, 3.0, 4.5, "upper"))
    mdl.data.setdefault("scanners", {})["EE:FF"] = {"room": "Kitchen loft", "floor_id": "upper"}
    _run(mdl.async_set_room_height("Great room", 6.0))
    u = _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=1)
    assert u == {"ok": True, "put_back": 1, "left_as_is": 2}, "the edge goes; the room with a receiver in it, and the height set since, stay"
    assert "Kitchen loft" in mdl.room_geometry_m() and mdl.room_meta()["Great room"]["height_m"] == 6.0


def test_keep_waits_for_the_scan_to_be_lined_up(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, placed=False)
    before = _state(mdl, ms)
    pv = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")
    assert pv["lined_up"] is False and {x["why"] for x in pv["lofts"]} == {"not_lined_up"}
    out = _keep(h, conn, 1)
    assert out["ok"] is False and out["code"] == "not_lined_up"
    assert _state(mdl, ms) == before and not _backups(tmp_path) and _counts(h) == {"refused_not_lined_up": 1}
    # Lined up by hand since (its placement moved): ready.
    mdl.data["map_transforms"]["s9"].update(origin_x_m=_EAST - 0.5, origin_y_m=-0.5)
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lined_up"] is True


def test_with_no_floor_at_its_height_keep_says_so_and_never_makes_one(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, upper=False)
    pv = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")
    assert [x["why"] for x in pv["lofts"]] == ["no_floor", "no_floor"] and pv["lofts"][0]["above"] is None
    out = _keep(h, conn, 1)
    assert out["ok"] is False and out["code"] == "no_floor" and not _backups(tmp_path)
    # An upper floor 3.20 m up: too far from 2.75 m, and said with its height.
    mdl.data["floors"] = [{"id": "main", "name": "Main", "level": 0, "floor_to_floor_m": 3.2}, {"id": "upper", "name": "Upper", "level": 1}]
    one = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lofts"][0]
    assert one["why"] == "no_floor" and one["above"] == {"floor": "Upper", "height_m": 3.2}
    # A mezzanine floor made by hand at the loft's height takes it.
    mdl.data["floors"].append({"id": "mezz", "name": "Mezzanine", "level": 1, "base_elevation_m": 2.7})
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lofts"][0]["floor"] == "Mezzanine"


def test_a_room_already_drawn_there_is_the_loft(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _run(mdl.fabric.async_correct_room("upper", "Studio", {"type": "poly", "points_m": [[19.9, -0.1], [23.2, -0.1], [23.2, 6.1], [19.9, 6.1]]}))
    one = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lofts"][0]
    assert (one["room"], one["existing"]) == ("Studio", True)
    out = _keep(h, conn, 1, name="Ignored")
    assert out["ok"] is True and (out["room"], out["made"]) == ("Studio", False)
    assert _ring(mdl.room_geometry_m()["Studio"]["points_m"]) == {(19.9, -0.1), (23.2, -0.1), (23.2, 6.1), (19.9, 6.1)}, "its shape as drawn"
    assert _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=1)["ok"] is True and "Studio" in mdl.room_geometry_m()


def test_a_name_a_room_has_is_refused(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    out = _keep(h, conn, 1, name="great ROOM")
    assert out["ok"] is False and out["code"] == "name_taken" and not _backups(tmp_path)
    assert "Great room loft" not in mdl.room_geometry_m()


def test_not_a_loft_sets_it_aside_and_undo_asks_again(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = _state(mdl, ms)
    assert _call(SL.ws_scan_lofts_not, h, conn, map_id="s9", loft=2) == {"ok": True}
    assert ms.get_map("s9")["scan"]["lofts"][1]["state"] == "not_a_loft" and _state(mdl, ms) == before
    assert _keep(h, conn, 2)["code"] == "decided"
    assert _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=2)["ok"] is True
    assert ms.get_map("s9")["scan"]["lofts"][1]["state"] == "open" and not _backups(tmp_path)
    assert _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=2)["code"] == "nothing"
    assert _counts(h) == {"not_a_loft": 1, "not_a_loft_medium": 1}
    assert _call(SL.ws_scan_lofts_keep, h, conn, map_id="s9", loft=7)["code"] == "no_loft"
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="n1")["code"] == "not_scan"


def test_a_keep_that_fails_partway_is_put_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = _state(mdl, ms)

    async def broken(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(mdl, "async_set_room_height", broken)
    out = _keep(h, conn, 1)
    assert out["ok"] is False and out["code"] == "failed"
    monkeypatch.undo()
    assert _state(mdl, ms) == before and ms.get_map("s9")["scan"]["lofts"][0]["state"] == "open"


# ═══ the upload ═══════════════════════════════════════════════════════════════

def test_a_dataset_zip_uploaded_keeps_its_lofts_on_the_scan_and_writes_nothing_to_the_house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scale_nudge import _house as nudge_house
    h, conn, mdl, ms, cal = nudge_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True
    rooms_before = json.dumps(mdl.room_geometry_m(), sort_keys=True)
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=base64.b64encode(_dataset(scene("walked"))).decode("ascii"), name="")
    assert out["ok"] is True and out["file"] == "json", out
    sc = ms.get_map(out["map"]["id"])["scan"]
    assert [lf["confidence"] for lf in sc["lofts"]] == ["high", "high"] and sc["rises"]["to_m"] == TALL
    assert json.dumps(mdl.room_geometry_m(), sort_keys=True) == rooms_before
    assert _counts(h) == {"dataset": 1, "found_2": 1}
    plain = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=base64.b64encode(_bytes(scene("heights"))).decode("ascii"), name="")
    assert "lofts" not in ms.get_map(plain["map"]["id"])["scan"] and _counts(h)["hint"] == 1


# ═══ the usage report ═════════════════════════════════════════════════════════

def test_the_words_are_a_closed_list_named_everywhere():
    assert T.SCAN_LOFTS_EVENTS == {f"scan_lofts:{w}" for w in T.SCAN_LOFTS_WORDS} and len(set(T.SCAN_LOFTS_WORDS)) == len(T.SCAN_LOFTS_WORDS)
    for name in T.SCAN_LOFTS_EVENTS:
        assert T.event_allowed(name) and re.fullmatch(r"scan_lofts:[a-z0-9_]+", name)
    assert not T.event_allowed("scan_lofts:kept_low") and not T.event_allowed("scan_lofts:Kitchen loft")
    src = (_ROOT / "custom_components" / "padspan_ha" / "scan_lofts.py").read_text(encoding="utf-8")
    said = set(re.findall(r'_report\(hass, \["([a-z_]+)"', src)) | set(re.findall(r'"(refused_[a-z_]+)"', src))
    assert said <= set(T.SCAN_LOFTS_WORDS), said - set(T.SCAN_LOFTS_WORDS)
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    block = ib[ib.index('if (a === "scan_lofts")'):ib.index("      if (a === ", ib.index('if (a === "scan_lofts")') + 10)]
    assert all(f"{w}:" in block for w in T.SCAN_LOFTS_WORDS), [w for w in T.SCAN_LOFTS_WORDS if f"{w}:" not in block]
    path = _ROOT / "server" / "telemetry_summary.py"
    if path.is_file():
        import importlib.util
        spec = importlib.util.spec_from_file_location("telemetry_summary", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert set(mod._SCAN_LOFTS) == T.SCAN_LOFTS_EVENTS  # noqa: SLF001
        out = "\n".join(mod.scan_correct_section([{"install_id": "a", "usage": {"scan_lofts:found_2": 1, "scan_lofts:kept": 2}}]))
        assert re.search(r"found_2\s+1\s+1 installs", out) and re.search(r"kept\s+2\s+1 installs", out)


# ═══ the panel's card ═════════════════════════════════════════════════════════

@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_card_runs_in_the_mapping_view():
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_lofts.mjs"), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert not out["failures"], json.dumps(out["failures"], indent=1)
    assert len(out["cases"]) >= 10, out["cases"]


def test_the_hook_in_the_mapping_view_is_one_line():
    src = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    assert src.count("LOFTS.line(ctx, m)") == 1 and src.count("./scan_lofts.js") == 1


# ═══ after the independent review (2026-12-21) ════════════════════════════════

def _two_unequal(x1=2.0, x2=5.0, L=12.0, rails=(True, True)):
    """A room L x 6 m: a loft x 0..x1 and another x x2..L at opposite ends, the open part x x1..x2 between; each loft's
    railing seen from below where `rails` says."""
    h = LOFT + 1.0 - UNDER
    W = [_wall((0, 0), (x1, 0), 0, UNDER), _wall((x1, 0), (x2, 0), 0, TALL), _wall((x2, 0), (L, 0), 0, UNDER), _wall((L, 0), (L, 6), 0, UNDER),
         _wall((L, 6), (x2, 6), 0, UNDER), _wall((x2, 6), (x1, 6), 0, TALL), _wall((x1, 6), (0, 6), 0, UNDER), _wall((0, 6), (0, 0), 0, UNDER)]
    W += [_wall((x, 0), (x, 6), UNDER, h) for x, seen in zip((x1, x2), rails) if seen]
    return _doc(W, [_floor([(0, 0), (L, 0), (L, 6), (0, 6)], 0.0)], [])


@pytest.mark.parametrize("x1,x2,L", [(2.0, 5.0, 12.0), (7.0, 10.0, 12.0), (3.0, 5.5, 9.0), (1.5, 9.0, 10.0)])
def test_two_unequal_lofts_at_opposite_ends_come_back_as_themselves(x1, x2, L):
    """Each railing's side is said by the walls that belong to it (in its span, nearer it than any other railing of its
    level) and by its loft's own evidence: a big loft's low walls no longer outvote a small one's, whichever end it is."""
    got = LF.find_lofts(RP.parse_roomplan(_bytes(_two_unequal(x1, x2, L)))["scan3d"])
    assert len(got["lofts"]) == 2, got
    assert {frozenset(_ring(lf["outline_m"])) for lf in got["lofts"]} == {frozenset({(0, 0), (x1, 0), (x1, 6), (0, 6)}),
                                                                          frozenset({(x2, 0), (L, 0), (L, 6), (x2, 6)})}


def test_a_loft_whose_railing_was_not_seen_never_bends_the_other():
    """Only the small loft's railing seen: the big loft's low walls are all behind it and say "east"; the cut that would
    make runs along the open part's tall walls, so it is a hint, never a loft over the open part."""
    got = LF.find_lofts(RP.parse_roomplan(_bytes(_two_unequal(rails=(True, False))))["scan3d"])
    assert all(_ring(lf["outline_m"]) == {(0, 0), (2, 0), (2, 6), (0, 6)} for lf in got["lofts"]), got["lofts"]
    assert got["lofts"] or {"level_m": LOFT, "why": "outline_unsure"} in got["hints"]


def _rail(x):
    return {"kind": "railing", "w": 3.0, "lvl": LOFT, "g": ((x, 0.0), (x, 6.0))}


def _base(a, b, role):
    return {"a": a, "b": b, "len": math.dist(a, b), "foot": 0.0, "top": TALL if role == "tall" else UNDER, "role": role}


def test_a_cut_holding_another_railing_or_along_tall_walls_is_a_hint():
    room = [(0.0, 0.0), (12.0, 0.0), (12.0, 6.0), (0.0, 6.0)]
    # The walls near x = 2 say the loft is east of it: cut so, it would hold the railing at x = 8 too.
    east = [_base((2, 0), (4, 0), "low"), _base((2, 6), (4, 6), "low"), _base((0, 0), (2, 0), "tall"), _base((0, 6), (2, 6), "tall")]
    a, b = _rail(2.0), _rail(8.0)
    assert LF._outline([a], LOFT, room, east, [a, b])["why"] == "outline_unsure"  # noqa: SLF001
    assert LF._outline([a], LOFT, room, east, [a])["outline"], "alone at its level, that cut stands"  # noqa: SLF001
    # A railing at x = 3 with low walls west of it, but a tall wall all along the cut's far side (x = 0): it takes in
    # an open part.
    c = _rail(3.0)
    west = [_base((0, 0), (3, 0), "low"), _base((0, 6), (3, 6), "low"), _base((3, 0), (5, 0), "tall"), _base((3, 6), (5, 6), "tall")]
    assert LF._outline([c], LOFT, room, west, [c])["outline"], "west of it, as its walls say"  # noqa: SLF001
    assert LF._outline([c], LOFT, room, west + [_base((0, 0), (0, 6), "tall")], [c]) == {"why": "outline_unsure"}  # noqa: SLF001


def test_an_edge_along_the_lofts_own_wall_is_no_open_edge():
    floor = {"kind": "raised_floor", "w": 5.0, "lvl": LOFT, "g": [(0.0, 0.0), (3.0, 0.0), (3.0, 6.0), (0.0, 6.0)]}
    back = {"kind": "raised_wall", "w": 3.0, "lvl": LOFT, "g": ((0.0, 0.0), (0.0, 6.0))}
    rail = {"kind": "railing", "w": 3.0, "lvl": LOFT, "g": ((3.0, 0.0), (3.0, 6.0))}
    below = [_base((0, 0), (3, 0), "low"), _base((0, 6), (3, 6), "low")]          # no wall scanned under its back
    got = LF._outline([floor, back, rail], LOFT, None, below, [rail])  # noqa: SLF001
    assert [(e["a_m"], e["b_m"], e["railing_seen"]) for e in got["edges"]] == [([3.0, 0.0], [3.0, 6.0], True)]


def test_the_rise_is_the_tall_walls_typical_height_not_one_peak():
    W = [_wall((0, 0), (10, 0), 0, 5.0), _wall((10, 0), (10, 6), 0, 5.0), _wall((10, 6), (0, 6), 0, 5.0), _wall((0, 6), (0, 0), 0, 5.0),
         _wall((4, 6), (5, 6), 0, 6.2)]                       # one short wall up into a skylight
    got = LF.find_lofts(RP.parse_roomplan(_bytes(_doc(W, [_floor([(0, 0), (10, 0), (10, 6), (0, 6)], 0.0)], [])))["scan3d"])
    assert got["rises"]["to_m"] == 5.0


def _archive(doc: dict, deflate=False) -> bytes:
    """A Full Dataset ZIP shaped as the real one: stored, a manifest first naming every file by its original path, the
    camera frames, and the scan as payload/file_N.json; nothing in it named room.json."""
    frames = [("payload/file_00000.heic", b"\x00" * 500, "frame_00000.heic", "frame-image"),
              ("payload/file_00001.json", b'{"t": 1}', "frame_00000.json", "frame-metadata"),
              ("payload/file_00002.json", json.dumps(doc).encode(), "room.json", "original-geometry-json"),
              ("payload/file_00003.usdz", b"PK not read", "room.usdz", "original-geometry-model")]
    manifest = {"archiveProfile": "stored-zip-v1", "format": "openplan3d-scan", "version": 1,
                "files": [{"archivePath": a, "byteCount": len(b), "originalPath": o, "role": r} for a, b, o, r in frames]}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED if deflate else zipfile.ZIP_STORED) as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for a, b, _o, _r in frames:
            z.writestr(a, b)
    return buf.getvalue()


@pytest.mark.parametrize("deflate", [False, True], ids=["stored", "deflated"])
def test_a_real_shaped_dataset_zip_is_read_by_its_manifest(deflate):
    p = PF.parse_plan_file(_archive(scene("walked"), deflate))
    assert p["file"] == "json" and p["dataset"] is True and len(LF.find_lofts(p["scan3d"])["lofts"]) == 2
    assert p["walls"] == PF.parse_plan_file(_bytes(scene("walked")))["walls"]


def test_the_heights_never_fail_a_scan_that_read_before(monkeypatch):
    def broken(_doc):
        raise ValueError("a malformed element")
    monkeypatch.setattr(RP, "_scan3d", broken)
    p = RP.parse_roomplan(_bytes(scene("below")))
    assert "scan3d" not in p and len(p["walls"]) == 11 and SL.scan_record(p, RP.plan_frame(p)) == {}


def test_the_roomplan_import_answer_leaves_the_heights_out():
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_floorplan_import.py").read_text(encoding="utf-8")
    assert 'result.pop("scan3d", None)' in src
    assert RP.ROOM_JSON_MAX == 8_000_000


def test_a_cut_turned_or_extended_picture_takes_the_lofts_asked_and_keeps_the_kept():
    from custom_components.padspan_ha.maps_store import _scan_stale
    p = RP.parse_roomplan(_bytes(scene("below")))
    sc = SL.scan_record(p, RP.plan_frame(p))
    sc["loft_hints"] = [{"level_m": 2.75, "why": "side_unknown"}]
    sc["lofts"][0].update(state="kept", kept={"room": "Kitchen loft", "barriers": ["bar_1"]})
    m = {"kind": "scan", "scan": {**sc, "rooms": [], "corners": []}}
    _scan_stale(m)
    assert set(m["scan"]) == {"lofts"} and len(m["scan"]["lofts"]) == 1
    kept = m["scan"]["lofts"][0]
    assert kept["state"] == "kept" and kept["kept"]["room"] == "Kitchen loft" and "outline" not in kept and "edges" not in kept
    sc["lofts"][0]["state"] = "open"
    m = {"kind": "scan", "scan": dict(sc)}
    _scan_stale(m)
    assert "lofts" not in m["scan"] and "rises" not in m["scan"]


def test_after_a_picture_change_a_kept_loft_still_undoes(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha.maps_store import _scan_stale
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = _state(mdl, ms)
    assert _keep(h, conn, 1)["ok"] is True
    _scan_stale(ms.get_map("s9"))
    pv = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")
    assert [x["state"] for x in pv["lofts"]] == ["kept"]
    assert _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=1)["ok"] is True and _state(mdl, ms) == before
    assert "lofts" not in ms.get_map("s9")["scan"] or ms.get_map("s9")["scan"]["lofts"] == [], "nothing left to ask: it goes"


@pytest.mark.parametrize("doubt", ["fits_both_ways", "turn_unsure"])
def test_a_scan_placed_with_a_doubt_waits_for_a_line_up(monkeypatch, tmp_path, disk, doubt):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, placed={"fit": True, "room": "Great room", doubt: True})
    pv = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")
    assert pv["lined_up"] is False and _keep(h, conn, 1)["code"] == "not_lined_up"
    mdl.data["map_transforms"]["s9"]["rotation_rad"] = 0.02                     # lined up by hand since
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lined_up"] is True


def test_a_scan_from_a_floor_with_no_rooms_waits_when_the_lofts_floor_has_rooms(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, placed=None)
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lined_up"] is False, "rooms drawn on its floor's other plans: their frame, not its own"
    ms.get_map("s9")["room_bounds"] = {n: {"type": "poly", "points": [[0, 0], [1, 0], [1, 1]]} for n in mdl.room_geometry_m()}
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lined_up"] is True, "its floor's rooms drawn on it, none upstairs: its frame is the house's"
    _run(mdl.fabric.async_correct_room("upper", "Landing", {"type": "poly", "points_m": [[40, 0], [42, 0], [42, 2], [40, 2]]}))
    pv = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")
    assert pv["lined_up"] is False and {x["why"] for x in pv["lofts"]} == {"not_lined_up"}


def test_keep_takes_the_name_shown_and_the_cards_words_for_it(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("s9")["scan"]["lofts"][1]["over"] = "Kitchen"
    pv = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9", bases={"1": "Galerie (Küche)", "2": "Galerie (Küche)"})
    assert [x["room"] for x in pv["lofts"]] == ["Galerie (Küche)", "Galerie (Küche) 2"]
    out = _keep(h, conn, 2)                                        # no name sent: the one the card would show
    assert out["ok"] is True and out["room"] == "Kitchen loft 2"
    assert _keep(h, conn, 1, name="Galerie (Küche)")["room"] == "Galerie (Küche)"


@pytest.mark.parametrize("change", ["height", "colour", "neighbour", "point"])
def test_undo_leaves_the_room_once_it_was_changed(monkeypatch, tmp_path, disk, change):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _keep(h, conn, 1)["ok"] is True
    if change == "height":
        _run(mdl.async_set_room_height("Kitchen loft", 2.4))
    elif change == "colour":
        mdl.data["room_meta"]["Kitchen loft"]["color"] = "#123456"
    elif change == "neighbour":
        mdl.data["room_adjacency"]["Kitchen loft"] = ["Landing"]
    else:
        cal.data.setdefault("points", []).append({"id": "cp_l", "room": "Kitchen loft", "floor_id": "upper", "x_m": 21, "y_m": 3})
    u = _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=1)
    assert u["ok"] is True and u["left_as_is"] == 1 and "Kitchen loft" in mdl.room_geometry_m(), u


def test_an_outdoor_floor_never_takes_a_loft(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, upper=False)
    mdl.data["floors"].append({"id": "outside", "name": "Outside", "level": 0, "base_elevation_m": 2.75})
    one = _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lofts"][0]
    assert one["why"] == "no_floor"


def test_the_rise_takes_only_rooms_mostly_in_the_open_part(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    # 37.5 % of the cook's corner is in the open part (x 23..24.5 of 20.5..24.5), the rest under the kitchen loft: no rise.
    _run(mdl.fabric.async_correct_room("main", "Cook's corner", {"type": "poly", "points_m": [[20.5, 0.5], [24.5, 0.5], [24.5, 1.5], [20.5, 1.5]]}))
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["rises"]["rooms"] == ["Great room"]


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_browser_reads_a_full_dataset_zip_and_sends_only_its_scan():
    """A real Full Dataset ZIP is hundreds of MB (its camera frames), far past what the upload takes: the panel reads its
    directory and its scan only (views/scan_zip.js, tests/js/scan_zip.mjs), and the scan upload and the plan file go
    through it before their size check."""
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_zip.mjs"), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert not out["failures"], json.dumps(out["failures"], indent=1)
    assert len(out["cases"]) >= 12, out["cases"]
    # The scan the browser packed (larger than one upload) reads on the server as the scan it is.
    p = PF.parse_plan_file(base64.b64decode(out["packed"]))
    assert p["dataset"] is True and p["file"] == "json" and len(p["walls"]) == out["packed_walls"]
    rough = (_WWW / "views" / "rough_plan.js").read_text(encoding="utf-8")
    assert rough.count("SZ.scanOf(") == 2 and rough.count("z.refused") == 4
    assert rough.index("const z = SZ && await SZ.scanOf(file);") < rough.index("if (file.size > SCAN_MAX_BYTES)")
    assert rough.index("const z = SZ && await SZ.scanOf(picked);") < rough.index("if (f.size > SCAN_MAX_BYTES)")



# ═══ after the second review (2026-12-21): the rules, not the examples ═══════

def _plain(a, b, foot, h, profile=None):
    return {"a_m": list(a), "b_m": list(b), "foot_m": foot, "top_m": foot + h, **({"profile": profile} if profile else {})}


def _s3(dA=0.0, dB=0.0, rot=0.0, jit=0.0, B=None):
    """The scene "below" as heights alone: loft A's railing moved dA, loft B's dB, the walls' step moved jit, the whole
    turned rot; `B`: loft B's railings instead."""
    s, h = jit, LOFT + 1.0 - UNDER
    walls = [_plain((0, 0), (3 + s, 0), 0, UNDER), _plain((3 + s, 0), (7.5 - s, 0), 0, TALL), _plain((7.5 - s, 0), (10, 0), 0, UNDER),
             _plain((10, 0), (10, 3.5 + s), 0, UNDER), _plain((10, 3.5 + s), (10, 6), 0, TALL), _plain((10, 6), (3 + s, 6), 0, TALL),
             _plain((3 + s, 6), (0, 6), 0, UNDER), _plain((0, 6), (0, 0), 0, UNDER), _plain((3 + dA, 0), (3 + dA, 6), UNDER, h)]
    walls += [_plain(a, b, UNDER, h) for a, b in (B or [((7.5 + dB, 0), (7.5 + dB, 3.5 + dB)), ((7.5 + dB, 3.5 + dB), (10, 3.5 + dB))])]
    floors = [{"points_m": [[0, 0], [10, 0], [10, 6], [0, 6]], "height_m": 0.0}]
    c, sn = math.cos(rot), math.sin(rot)
    R = lambda p: [p[0] * c - p[1] * sn, p[0] * sn + p[1] * c]  # noqa: E731
    for w in walls:
        w["a_m"], w["b_m"] = R(w["a_m"]), R(w["b_m"])
    floors[0]["points_m"] = [R(p) for p in floors[0]["points_m"]]
    return {"walls": walls, "floors": floors, "doors": [], "objects": [], "sections": []}


@pytest.mark.parametrize("kw", [{"rot": 0.1}, {"rot": 0.52}, {"rot": 0.785}, {"dA": 0.05}, {"dA": -0.05}, {"dB": 0.05}, {"dB": -0.05},
                                {"dA": 0.01}, {"jit": 0.05}, {"jit": -0.05}, {"rot": 0.52, "dA": 0.05, "dB": -0.05}],
                         ids=lambda kw: ",".join(f"{k}{v:+}" for k, v in kw.items()))
def test_both_lofts_are_found_whichever_way_the_scan_lies_and_wherever_the_railing_stands(kw):
    """A tall wall that only meets a cut at its corner (where the railing does) runs along nothing: a railing a few cm
    off the walls' step, or the scene turned, still gives both lofts."""
    got = LF.find_lofts(_s3(**kw))
    assert len(got["lofts"]) == 2 and not got["hints"], (got["lofts"], got["hints"])
    a, b = sorted(lf["area_m2"] for lf in got["lofts"])
    assert abs(b - 18.0) <= 0.4 and abs(a - 8.8) <= 0.3


def _facing(gap: float, rails=True) -> dict:
    """Two lofts facing each other across a void `gap` wide (x 4 .. 4 + gap) in a room 10 x 6 m."""
    x1, x2, L, h = 4.0, 4.0 + gap, 10.0, LOFT + 1.0 - UNDER
    W = [_plain((0, 0), (x1, 0), 0, UNDER), _plain((x1, 0), (x2, 0), 0, TALL), _plain((x2, 0), (L, 0), 0, UNDER), _plain((L, 0), (L, 6), 0, UNDER),
         _plain((L, 6), (x2, 6), 0, UNDER), _plain((x2, 6), (x1, 6), 0, TALL), _plain((x1, 6), (0, 6), 0, UNDER), _plain((0, 6), (0, 0), 0, UNDER),
         _plain((x1, 0), (x1, 6), UNDER, h), _plain((x2, 0), (x2, 6), UNDER, h)]
    return {"walls": W, "floors": [{"points_m": [[0, 0], [L, 0], [L, 6], [0, 6]], "height_m": 0.0}]}


@pytest.mark.parametrize("gap", [0.8, 1.2, 1.6, 2.0])
def test_lofts_facing_across_a_narrow_void_stay_two(gap):
    """Railings join only where they meet end to end, never by being near: two parallel railings across a void
    are two lofts, however narrow it is."""
    got = LF.find_lofts(_facing(gap))
    assert {frozenset(_ring(lf["outline_m"])) for lf in got["lofts"]} == {
        frozenset({(0, 0), (4, 0), (4, 6), (0, 6)}), frozenset({(4 + gap, 0), (10, 0), (10, 6), (4 + gap, 6)})}, got


@pytest.mark.parametrize("gap", [1.0, 2.0, 3.0])
def test_a_railing_broken_by_a_stair_gap_is_one_loft(gap):
    h = LOFT + 1.0 - UNDER
    W = [_plain((0, 0), (3, 0), 0, UNDER), _plain((3, 0), (10, 0), 0, TALL), _plain((10, 0), (10, 8), 0, TALL), _plain((10, 8), (3, 8), 0, TALL),
         _plain((3, 8), (0, 8), 0, UNDER), _plain((0, 8), (0, 0), 0, UNDER),
         _plain((3, 0), (3, 4 - gap / 2), UNDER, h), _plain((3, 4 + gap / 2), (3, 8), UNDER, h)]
    got = LF.find_lofts({"walls": W, "floors": [{"points_m": [[0, 0], [10, 0], [10, 8], [0, 8]], "height_m": 0.0}]})
    assert len(got["lofts"]) == 1 and _ring(got["lofts"][0]["outline_m"]) == {(0, 0), (3, 0), (3, 8), (0, 8)}, got


def test_a_corner_gap_in_an_l_shaped_railing_is_no_wrong_loft():
    """Loft B's two railings don't meet (a gap at its corner) nor lie on one line: each alone cuts the room too far, so
    each is a hint, and loft A beside them stays as it is; never a loft over the open part."""
    got = LF.find_lofts(_s3(B=[((7.5, 0), (7.5, 2.5)), ((8.5, 3.5), (10, 3.5))]))
    assert [_ring(lf["outline_m"]) for lf in got["lofts"]] == [{(0, 0), (3, 0), (3, 6), (0, 6)}], got["lofts"]
    assert {h["why"] for h in got["hints"]} == {"outline_unsure"}


def test_two_lofts_that_are_mostly_one_are_one():
    """A loft whose floor was scanned, and a railing of it standing off that floor (not touching it): their outlines are
    mostly one, so one loft, its floor's outline."""
    floor = {"kind": "raised_floor", "w": 5.0, "lvl": LOFT, "g": [(0.0, 0.0), (3.0, 0.0), (3.0, 6.0), (0.0, 6.0)]}
    rail = {"kind": "railing", "w": 3.0, "lvl": LOFT, "g": ((3.5, 0.0), (3.5, 6.0))}
    room = [(0.0, 0.0), (10.0, 0.0), (10.0, 6.0), (0.0, 6.0)]
    below = [_base((0, 0), (3.5, 0), "low"), _base((0, 6), (3.5, 6), "low"), _base((3.5, 0), (10, 0), "tall"), _base((3.5, 6), (10, 6), "tall")]
    got = LF._lofts_at([floor, rail], LOFT, room, below, [rail])  # noqa: SLF001
    assert len(got) == 1 and got[0]["confidence"] == "high" and _ring(got[0]["outline"]) == {(0, 0), (3, 0), (3, 6), (0, 6)}, got


def test_a_railing_that_cuts_away_the_rest_is_a_hint_never_dropped():
    room = [(0.0, 0.0), (10.0, 0.0), (10.0, 6.0), (0.0, 6.0)]
    west = [_base((0, 0), (3, 0), "low"), _base((0, 6), (3, 6), "low")]
    east = [_base((8, 0), (10, 0), "low"), _base((8, 6), (10, 6), "low")]
    a, b = _rail(3.0), _rail(8.0)
    assert LF._outline([a, b], LOFT, room, west + east, [a, b]) == {"why": "outline_unsure"}  # noqa: SLF001


def _room_with(objects=(), walls=None):
    W = walls or [_plain((0, 0), (8, 0), 0, 2.6), _plain((8, 0), (8, 5), 0, 2.6), _plain((8, 5), (0, 5), 0, 2.6), _plain((0, 5), (0, 0), 0, 2.6)]
    return {"walls": W, "floors": [{"points_m": [[0, 0], [8, 0], [8, 5], [0, 5]], "height_m": 0.0}], "objects": list(objects)}


def _stairs(foot, h):
    return {"category": "stairs", "points_m": [[1, 1], [2, 1], [2, 3], [1, 3]], "base_m": foot, "height_m": h}


def test_a_flight_counts_by_its_top_and_alone_is_a_hint():
    """A flight split at a landing (0.89 m up, rising 1.29 m) reaches 2.18 m: its top is what says a level."""
    got = LF.find_lofts(_room_with([_stairs(0.89, 1.29)]))
    assert got["lofts"] == [] and got["hints"] == [{"level_m": 2.18, "why": "stairs"}]
    assert LF.find_lofts(_room_with([_stairs(0.0, 1.0)]))["hints"] == [], "a few steps reach no level"
    assert LF.find_lofts(_room_with([_stairs(0.5, 3.0)]))["hints"] == [], "higher than the room's walls: up through its ceiling"
    below = RP.parse_roomplan(_bytes(scene("below")))["scan3d"]
    below["objects"] = [o for o in below["objects"] if o["category"] != "stairs"] + [_stairs(0.0, 1.4), _stairs(1.4, LOFT - 1.4)]
    got = LF.find_lofts(below)
    assert len(got["lofts"]) == 2 and not got["hints"], "a flight in two reaching the lofts' level supports it"


def test_a_wall_whose_top_steps_along_it_is_read_piece_by_piece():
    """A step in a wall's top (an iOS 17 polygon wall) from an ordinary height to a double one, by the rules the wall
    heights follow (low top over 1.9 m, tall one TALL_MIN or more, TALL_GAP apart), is an underside, a hint; a sloped
    top, a wall running on as a half wall, or one ceiling meeting a slightly higher one is no step."""
    def stepped(lo, hi, rest=2.4):
        prof = [[i / 24, lo if i <= 12 else hi] for i in range(25)]
        return [_plain((0, 0), (8, 0), 0, max(lo, hi), profile=prof), _plain((8, 0), (8, 5), 0, rest),
                _plain((8, 5), (0, 5), 0, rest), _plain((0, 5), (0, 0), 0, rest)]
    assert LF.find_lofts(_room_with(walls=stepped(2.4, 3.6)))["hints"] == [{"underside_m": 2.4, "why": "wall_heights"}], \
        "its pieces are the walls' low and tall groups, as separate walls would be"
    assert LF.find_lofts(_room_with(walls=stepped(2.4, 3.6, rest=3.0)))["hints"] == [{"underside_m": 2.4, "why": "wall_step"}], \
        "the other walls between the two heights: the step along the one wall still says it"
    assert LF.find_lofts(_room_with(walls=stepped(2.4, 1.0)))["hints"] == [], "a half wall: no ceiling over it"
    assert LF.find_lofts(_room_with(walls=stepped(2.4, 3.3, rest=3.0)))["hints"] == [], "3.3 m is no double height"
    assert LF.find_lofts(_room_with(walls=stepped(3.6, 4.8, rest=4.8)))["hints"] == [], "double height both sides"
    # A mono-pitch roof: its two long walls' tops slope from 2.4 m to 4.4 m, its ends 2.4 m and 4.4 m. No step anywhere.
    sloped = [[i / 24, 2.4 + 2.0 * i / 24] for i in range(25)]
    W = [_plain((0, 0), (8, 0), 0, 4.4, profile=sloped), _plain((8, 0), (8, 5), 0, 4.4),
         _plain((0, 5), (8, 5), 0, 4.4, profile=sloped), _plain((0, 5), (0, 0), 0, 2.4)]
    got = LF.find_lofts(_room_with(walls=W))
    assert got["hints"] == [] and got["lofts"] == []



@pytest.mark.parametrize("files", [5, True, "x", {"a": 1}, None])
def test_a_malformed_manifest_falls_back_to_a_room_json_by_name(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps({"files": files}))
        z.writestr("Scan/room.json", json.dumps(scene("below")))
    p = PF.parse_plan_file(buf.getvalue())
    assert p["dataset"] is True and len(p["walls"]) == 11
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", "{not json")
        z.writestr("room.json", json.dumps(scene("below")))
    assert PF.parse_plan_file(buf.getvalue())["dataset"] is True


@pytest.mark.parametrize("change", [{"scale_x_m": 11.3}, {"shear_rad": 0.01}])
def test_a_line_up_that_only_rescales_or_straightens_the_scan_counts(monkeypatch, tmp_path, disk, change):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, placed={"fit": True, "room": "Great room", "turn_unsure": True})
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lined_up"] is False
    mdl.data["map_transforms"]["s9"].update(change)
    assert _call(SL.ws_scan_lofts_preview, h, conn, map_id="s9")["lined_up"] is True


def test_an_empty_name_is_refused_never_replaced(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    out = _keep(h, conn, 1, name="   ")
    assert out["ok"] is False and out["code"] == "name_empty" and not _backups(tmp_path)


@pytest.mark.parametrize("change", [{"rail": "none"}, {"material": "drywall", "attenuation_dbm": 3}, {"name": "Balustrade"}])
def test_undo_leaves_an_edge_changed_since(monkeypatch, tmp_path, disk, change):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _keep(h, conn, 1)["ok"] is True
    bar = next(b for b in mdl.fabric.rf_barriers_m() if b["name"] == "Open edge — Kitchen loft")
    _run(mdl.fabric.async_spatial_update(set_barriers=[{**bar, **change}]))
    u = _call(SL.ws_scan_lofts_undo, h, conn, map_id="s9", loft=1)
    assert u["ok"] is True and u["left_as_is"] == 1 and any(b["id"] == bar["id"] for b in mdl.fabric.rf_barriers_m())


def test_heights_read_and_nothing_found_is_counted(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scale_nudge import _house as nudge_house
    h, conn, mdl, ms, cal = nudge_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True
    assert _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=base64.b64encode(_bytes(scene("plain"))).decode("ascii"), name="")["ok"]
    assert _counts(h) == {"nothing_found": 1}


# ═══ after the third review (2026-12-21): every grouping bounded ═════════════

def _turned(s3: dict, rot: float) -> dict:
    c, sn = math.cos(rot), math.sin(rot)
    R = lambda p: [p[0] * c - p[1] * sn, p[0] * sn + p[1] * c]  # noqa: E731
    for w in s3["walls"]:
        w["a_m"], w["b_m"] = R(w["a_m"]), R(w["b_m"])
    for f in s3["floors"]:
        f["points_m"] = [R(p) for p in f["points_m"]]
    return s3


def _corners(apart: float, b_front: float = 3.0) -> dict:
    """Two corner lofts at the two ends of one wall (y = 6), `apart` metres between them: loft A x 0..4, loft B x
    4 + apart .. 8 + apart, each from y 3 (B's front at `b_front`) to the wall; each railed along its front and its side
    facing the open middle. Their fronts lie on one line when b_front is 3."""
    h, xb = LOFT + 1.0 - UNDER, 4.0 + apart
    L = xb + 4.0
    W = [_plain((0, 0), (L, 0), 0, TALL), _plain((0, 0), (0, 3), 0, TALL), _plain((0, 3), (0, 6), 0, UNDER),
         _plain((L, 0), (L, b_front), 0, TALL), _plain((L, b_front), (L, 6), 0, UNDER),
         _plain((0, 6), (4, 6), 0, UNDER), _plain((4, 6), (xb, 6), 0, TALL), _plain((xb, 6), (L, 6), 0, UNDER),
         _plain((0, 3), (4, 3), UNDER, h), _plain((4, 3), (4, 6), UNDER, h),
         _plain((xb, b_front), (L, b_front), UNDER, h), _plain((xb, b_front), (xb, 6), UNDER, h)]
    return {"walls": W, "floors": [{"points_m": [[0, 0], [L, 0], [L, 6], [0, 6]], "height_m": 0.0}]}


@pytest.mark.parametrize("apart", [4.0, 8.0])
@pytest.mark.parametrize("rot", [0.0, 0.4])
@pytest.mark.parametrize("b_front", [3.0, 3.2])
def test_two_corner_lofts_whose_fronts_lie_on_one_line_stay_two(apart, rot, b_front):
    """Railings join only end to end: two lofts at the two ends of one wall, their front railings on one line (or a
    little off it), are two lofts, never one cut that takes away everything."""
    got = LF.find_lofts(_turned(_corners(apart, b_front), rot))
    assert sorted(lf["area_m2"] for lf in got["lofts"]) == sorted([12.0, round(4 * (6 - b_front), 1)]) and not got["hints"], got
    if rot == 0.0:
        assert {frozenset(_ring(lf["outline_m"])) for lf in got["lofts"]} == {
            frozenset({(0, 3), (4, 3), (4, 6), (0, 6)}), frozenset({(4 + apart, b_front), (8 + apart, b_front), (8 + apart, 6), (4 + apart, 6)})}


def test_a_corner_lofts_front_broken_by_a_stair_gap_is_one_loft():
    """Each piece of a front broken by a stair gap cuts the room on its own; the loft is the one the joined railings
    outline, whole, and the piece standing apart is said as a hint, never a second loft."""
    h = LOFT + 1.0 - UNDER
    W = [_plain((0, 0), (10, 0), 0, TALL), _plain((10, 0), (10, 8), 0, TALL), _plain((10, 8), (4, 8), 0, TALL), _plain((4, 8), (0, 8), 0, UNDER),
         _plain((0, 8), (0, 4), 0, UNDER), _plain((0, 4), (0, 0), 0, TALL),
         _plain((0, 4), (1.5, 4), UNDER, h), _plain((2.5, 4), (4, 4), UNDER, h), _plain((4, 4), (4, 8), UNDER, h)]
    got = LF.find_lofts({"walls": W, "floors": [{"points_m": [[0, 0], [10, 0], [10, 8], [0, 8]], "height_m": 0.0}]})
    assert [_ring(lf["outline_m"]) for lf in got["lofts"]] == [{(0, 4), (4, 4), (4, 8), (0, 8)}], got
    assert {h["why"] for h in got["hints"]} <= {"outline_unsure"}, got["hints"]


def _beside(b_walls: int, beds: int, low_under_b: bool) -> dict:
    """Loft A (x 0..4, its railing seen at x = 4) and, at its level, loft B at the far end (x 8..12) with no railing
    seen: only walls standing on it and beds on it."""
    h, b = LOFT + 1.0 - UNDER, UNDER if low_under_b else TALL
    W = [_plain((0, 0), (4, 0), 0, UNDER), _plain((4, 0), (8, 0), 0, TALL), _plain((8, 0), (12, 0), 0, b), _plain((12, 0), (12, 6), 0, b),
         _plain((12, 6), (8, 6), 0, b), _plain((8, 6), (4, 6), 0, TALL), _plain((4, 6), (0, 6), 0, UNDER), _plain((0, 6), (0, 0), 0, UNDER),
         _plain((4, 0), (4, 6), UNDER, h)]
    W += [_plain((12, 0), (12, 6), LOFT, 2.4), _plain((8.5, 6), (12, 6), LOFT, 2.4)][:b_walls]
    bed = lambda x0, y0, x1, y1: {"category": "bed", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "base_m": LOFT, "height_m": 0.5}  # noqa: E731
    return {"walls": W, "floors": [{"points_m": [[0, 0], [12, 0], [12, 6], [0, 6]], "height_m": 0.0}],
            "objects": [bed(9, 1, 11, 3), bed(9, 3.5, 11, 5.5)][:beds]}


@pytest.mark.parametrize("b_walls,beds,low_under_b", [(1, 1, True), (2, 2, True), (1, 1, False), (2, 2, False)])
def test_evidence_of_another_loft_never_joins_a_loft_it_is_not_in(b_walls, beds, low_under_b):
    """A piece of evidence joins the loft whose own outline holds it, never merely the nearest railing: loft B's walls
    and beds, far from loft A's outline, never vote A's side; they are a level of their own, a hint."""
    got = LF.find_lofts(_beside(b_walls, beds, low_under_b))
    assert [_ring(lf["outline_m"]) for lf in got["lofts"]] == [{(0, 0), (4, 0), (4, 6), (0, 6)}], got["lofts"]
    assert got["lofts"][0]["evidence"] == ["railing", "wall_heights"] and {"level_m": LOFT, "why": "no_outline"} in got["hints"]


def test_a_railing_the_walls_cant_side_is_sided_only_by_evidence_touching_it():
    """Walls of one height can't say a railing's side. Evidence touching the railing (within SPAN_TOL: a wall standing
    on the loft from its end, a bed against it) says it; evidence further off, behind it or across the void (where it
    is as likely another loft's), says nothing: the railing stays a hint, never a loft over the void."""
    plain = [_plain((0, 0), (12, 0), 0, 2.6), _plain((12, 0), (12, 6), 0, 2.6), _plain((12, 6), (0, 6), 0, 2.6), _plain((0, 6), (0, 0), 0, 2.6)]
    floors = [{"points_m": [[0, 0], [12, 0], [12, 6], [0, 6]], "height_m": 0.0}]
    rail = _plain((4, 0), (4, 6), UNDER, LOFT + 1.0 - UNDER)
    bed = lambda x0, y0, x1, y1: {"category": "bed", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "base_m": LOFT, "height_m": 0.5}  # noqa: E731
    find = lambda walls, objects=(): LF.find_lofts({"walls": plain + [rail] + walls, "floors": floors, "objects": list(objects)})  # noqa: E731
    for got in (find([_plain((4, 0), (0, 0), LOFT, 2.4)]), find([], [bed(2.0, 2.0, 3.8, 4.0)])):
        assert [_ring(lf["outline_m"]) for lf in got["lofts"]] == [{(0, 0), (4, 0), (4, 6), (0, 6)}], got
    for got in (find([_plain((12, 0), (12, 6), LOFT, 2.4)], [bed(9, 1, 11, 3)]),       # across the void: another loft's
                find([_plain((0, 0), (0, 6), LOFT, 2.4)]),                            # behind it, 4 m off
                find([_plain((12, 0), (12, 6), LOFT, 2.4), _plain((0, 0), (0, 6), LOFT, 2.4)], [bed(9, 1, 11, 3)])):
        assert got["lofts"] == [] and {h["why"] for h in got["hints"]} == {"side_unknown", "no_outline"}, got


@pytest.mark.parametrize("tall", [5.2, 4.6, 4.2, 3.9])
def test_a_polygon_wall_whose_top_steps_is_never_averaged_across_the_step(tall):
    """The scene "below" as heights alone, its south side one iOS 17 wall whose top is low under loft A, tall over the
    open part and low under loft B: each station its own height, so no piece of it is between the two (which would
    join the low walls and the tall ones in one group at a lower double height)."""
    h = LOFT + 1.0 - UNDER
    prof = [[i / 24, tall if 0.3 <= i / 24 <= 0.75 else UNDER] for i in range(25)]
    W = [_plain((0, 0), (10, 0), 0, tall, prof), _plain((10, 0), (10, 3.5), 0, UNDER), _plain((10, 3.5), (10, 6), 0, tall),
         _plain((10, 6), (3, 6), 0, tall), _plain((3, 6), (0, 6), 0, UNDER), _plain((0, 6), (0, 0), 0, UNDER),
         _plain((3, 0), (3, 6), UNDER, h), _plain((7.5, 0), (7.5, 3.5), UNDER, h), _plain((7.5, 3.5), (10, 3.5), UNDER, h)]
    got = LF.find_lofts({"walls": W, "floors": [{"points_m": [[0, 0], [10, 0], [10, 6], [0, 6]], "height_m": 0.0}]})
    assert sorted(lf["area_m2"] for lf in got["lofts"]) == [8.8, 18.0] and not got["hints"] and got["rises"]["to_m"] == tall, got
