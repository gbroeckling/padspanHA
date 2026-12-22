"""More of each RoomPlan file read (research "House mapping hard cases", build 8, 2026-12-21): a scan of several storeys
is a level per storey, drawn one storey on one floor and matched to the house's floors; a curved wall is its arc where
the arc can be trusted; the scan's room labels suggest the floor's rooms; the stairs a scan shows are offered as stairs
for the 3D house (scan_stairs.py), kept after a backup and undone.

Held on scans made in code in RoomPlan's own JSON encoding (tests/test_roomplan_import.py's and test_scan_lofts.py's
builders). A made-up house only: no real house data.
"""
from __future__ import annotations

import base64
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import plan_file_import as PF
from custom_components.padspan_ha import roomplan_import as RP
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import scan_stairs as SS
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DATA_HOUSE3D, DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_roomplan_import import _bytes, _room, _scanned_room, _surface, _wall_tf

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _two_storeys(sections=True) -> dict:
    """A CapturedStructure of two storeys: a 4 x 3 m kitchen on the ground (its floor 1.4 m under the phone's start) and
    a 4 x 3 m bedroom straight over it, 2.7 m up, its walls turned 30 degrees (an angled wall stays angled)."""
    up = _scanned_room(0.0, 0.0, story=1, below=-1.3)
    up["sections"] = [{"label": {"bedroom": {}}, "center": [2.0, 1.3, 1.5], "story": 1}] if sections else []
    down = _scanned_room(0.0, 0.0, story=0)
    down["sections"] = [{"label": {"kitchen": {}}, "center": [2.0, -1.4, 1.5], "story": 0}] if sections else []
    return {"rooms": [down, up], "sections": []}


# ═══ several storeys ══════════════════════════════════════════════════════════

def test_each_storey_is_its_own_level_with_its_height_and_its_own_names():
    p = RP.parse_roomplan(_bytes(_two_storeys()))
    assert [(lv["id"], lv["name"], lv["n"], lv["elevation_m"]) for lv in p["levels"]] == [("story_0", "Storey 1", 1, 0.0), ("story_1", "Storey 2", 2, 2.7)]
    assert [(r["level_id"], r["name"]) for r in p["rooms"]] == [("story_0", "Kitchen"), ("story_1", "Bedroom")]
    assert sorted({w["level_id"] for w in p["walls"]}) == ["story_0", "story_1"] and len(p["walls"]) == 8
    assert {o["level_id"] for o in p["openings"]} == {"story_0", "story_1"}
    # Each storey's doors and windows measured from its own floor, as before.
    assert {(o["sill_m"], o["head_m"]) for o in p["openings"] if o["kind"] == "window"} == {(1.0, 2.0)}


def test_one_storey_alone_reads_exactly_as_a_one_storey_scan_does_on_its_own_level():
    one = RP.parse_roomplan(_bytes(_two_storeys()), "story_1")
    alone = RP.parse_roomplan(_bytes({"rooms": [_two_storeys()["rooms"][1]], "sections": []}))
    assert one["level"] == "story_1" and [lv["id"] for lv in one["levels"]] == ["story_0", "story_1"]
    assert [r["points_m"] for r in one["rooms"]] == [r["points_m"] for r in alone["rooms"]] and one["rooms"][0]["level_id"] == "story_1"
    assert one["walls"] == alone["walls"] and one["openings"] == alone["openings"] and one["scan3d"] == alone["scan3d"]


def test_a_one_storey_scan_reads_exactly_as_it_always_did():
    p = RP.parse_roomplan(_bytes(_room()))
    assert p["levels"] == [{"id": RP.LEVEL_ID, "name": RP.LEVEL_NAME, "elevation_m": 0.0}] and "level" not in p and "storeys" not in p
    assert "curves" not in p and {r["level_id"] for r in p["rooms"]} == {RP.LEVEL_ID}


def test_a_flat_file_by_its_elements_own_storeys_and_the_apps_names_with_no_height_to_tell():
    """OpenPlan3D's own layout: one list of everything, each element its storey, the storeys named, each on its own zero."""
    doc = _room()
    upper = _room(x0=0.0)["walls"]
    for w in upper:
        w["story"] = 2
    doc["walls"] += upper
    doc["stories"] = [{"index": 0, "name": "Entry"}, {"index": 2, "name": "Loft"}]
    p = RP.parse_roomplan(_bytes(doc))
    assert [(lv["id"], lv["name"], lv["named"], lv["elevation_m"]) for lv in p["levels"]] == [("story_0", "Entry", True, None), ("story_2", "Loft", True, None)]


def test_an_angled_wall_keeps_its_angle_through_the_storeys():
    doc = _two_storeys()
    w = doc["rooms"][1]["walls"][0]
    w["transform"] = _wall_tf(2.0, 0.0, 30.0, cy=w["transform"][13])
    a, b = (RP.parse_roomplan(_bytes(doc), "story_1")["walls"][0][k] for k in ("a_m", "b_m"))
    assert math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) == pytest.approx(30.0, abs=0.01)


def test_a_plan_file_asks_which_storey_unless_one_is_said_or_linked():
    raw = _bytes(_two_storeys())
    with pytest.raises(PF.PlanFileError) as e:
        PF.parse_plan_file(raw, floor_id="main")
    assert e.value.code == "pick_level" and [lv["id"] for lv in e.value.levels] == ["story_0", "story_1"]
    assert PF.parse_plan_file(raw, level="story_1")["level"] == "story_1"
    assert PF.parse_plan_file(raw, floor_id="upper", storey_links={"story_0": "main", "story_1": "upper"})["level"] == "story_1"
    only = _two_storeys()
    only["rooms"][1] = {"story": 1, "walls": [], "floors": [], "doors": [], "windows": [], "openings": [], "objects": [], "sections": []}
    assert PF.parse_plan_file(_bytes(only))["levels"] == [{"id": RP.LEVEL_ID, "name": RP.LEVEL_NAME, "elevation_m": 0.0}]


def _nothing_to_draw(room: dict) -> dict:
    """A storey's room left with its table and its label only: no wall, floor, door, window or opening to draw."""
    for k in ("walls", "floors", "doors", "windows", "openings"):
        room[k] = []
    return room


def test_a_file_of_several_storeys_with_one_to_draw_reads_that_one_and_says_it(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-21: such a file was read as every storey together, so its one storey was drawn with no storey said
    and without its heights (its lofts and stairs); and a storey picked kept the empty ones, each then sent to a floor."""
    for empty, drawn, name in ((1, "story_0", "Storey 1"), (0, "story_1", "Storey 2")):
        doc = _two_storeys()
        _nothing_to_draw(doc["rooms"][empty])
        p = PF.parse_plan_file(_bytes(doc), floor_id="main")
        assert p["level"] == drawn and [(lv["id"], lv["name"]) for lv in p["levels"]] == [(drawn, name)]
        assert {r["level_id"] for r in p["rooms"]} == {drawn} and "scan3d" in p
    # Three storeys, the top one with nothing to draw: the two that have are asked, and once one is picked only the
    # other is said.
    doc = _two_storeys()
    doc["rooms"].append(_nothing_to_draw(_scanned_room(0.0, 0.0, story=2, below=-4.0)))
    with pytest.raises(PF.PlanFileError) as e:
        PF.parse_plan_file(_bytes(doc), floor_id="main")
    assert [lv["id"] for lv in e.value.levels] == ["story_0", "story_1"]
    assert [lv["id"] for lv in PF.parse_plan_file(_bytes(doc), level="story_0")["levels"]] == ["story_0", "story_1"]
    # Uploaded: drawn unasked, said as the storey drawn, with no other storey to send anywhere.
    h, conn, mdl, ms, cal = _upload_house(monkeypatch, tmp_path, disk)
    doc = _two_storeys()
    _nothing_to_draw(doc["rooms"][1])
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(doc), name="")
    assert out["ok"] is True and out["storeys"]["level"]["id"] == "story_0" and out["storeys"]["others"] == []
    assert out["map"]["scan"]["level"]["name"] == "Storey 1"


# ═══ curved walls ═════════════════════════════════════════════════════════════

def _curved(r=2.0, a0=0.0, a1=math.pi / 2, unit="rad", trust=True) -> dict:
    """A quarter-round room: two straight walls from the origin, (0,0)-(2,0) and (0,0)-(0,2), closed by a curved wall
    round the origin from (2,0) to (0,2). Its transform at the origin, as the apps read a curve; trust False puts the
    straight walls elsewhere (the arc then meets no wall end)."""
    off = 0.0 if trust else 5.0
    walls = [_surface({"wall": {}}, _wall_tf(1.0 + off, 0.0, 0), [2.0, 2.5, 0]), _surface({"wall": {}}, _wall_tf(0.0 + off, 1.0, 90), [2.0, 2.5, 0])]
    ang = (lambda v: {"value": v, "unit": {"symbol": "rad"}}) if unit == "rad" else (lambda v: {"value": math.degrees(v), "unit": {"symbol": "°"}}) \
        if unit == "deg" else (lambda v: {"value": v, "unit": {"symbol": "?", "converter": {"coefficient": 180 / math.pi, "constant": 0}}})
    curve = _surface({"wall": {}}, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 1.25, 0, 1], [2 * r * math.sin((a1 - a0) / 2), 2.5, 0],
                     curve={"radius": r, "startAngle": ang(a0), "endAngle": ang(a1)})
    for i, w in enumerate(walls + [curve]):
        w["identifier"] = f"00000000-0000-0000-0000-00000000000{i}"
    return {"walls": walls + [curve], "doors": [], "windows": [], "openings": [], "floors": [], "objects": [], "sections": [], "story": 0}


@pytest.mark.parametrize("unit", ["rad", "deg", "converter"])
def test_a_curved_wall_is_its_arc_in_short_pieces_and_kept_with_the_heights(unit):
    p = RP.parse_roomplan(_bytes(_curved(unit=unit)))
    assert p["curves"] == {"arc": 1, "chord": 0}
    pieces = p["walls"][2:]
    assert len(pieces) >= 8 and all(math.hypot(*w["a_m"]) == pytest.approx(2.0, abs=0.01) for w in pieces)
    assert len(p["rooms"]) == 1 and len(p["rooms"][0]["points_m"]) >= 10            # the outline follows the curve
    cv = [w["curve"] for w in p["scan3d"]["walls"] if "curve" in w]
    assert len(cv) == 1 and cv[0]["radius_m"] == 2.0 and cv[0]["end_deg"] == pytest.approx(90.0) and len(cv[0]["arc_m"]) == len(pieces) + 1


def test_a_curve_whose_arc_meets_no_wall_stays_its_chord_as_before():
    p = RP.parse_roomplan(_bytes(_curved(trust=False)))
    assert p["curves"] == {"arc": 0, "chord": 1} and len(p["walls"]) == 3
    assert [w["curve"]["arc_m"] for w in p["scan3d"]["walls"] if "curve" in w] == [None]


def test_a_curve_that_is_not_one_is_read_as_a_straight_wall():
    for bad in ({"radius": 0, "startAngle": 0, "endAngle": 1}, {"radius": 2, "startAngle": "x", "endAngle": 1}, {"radius": 2, "startAngle": 0, "endAngle": 0}):
        doc = _room()
        doc["walls"][0]["curve"] = bad
        assert "curves" not in RP.parse_roomplan(_bytes(doc))


# ═══ the upload: the storey drawn, the others matched, the same file again; labels ════════════════════════════════

def _upload_house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scale_nudge import _house as nudge_house
    h, conn, mdl, ms, cal = nudge_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True
    mdl.data["floors"] = [{"id": "main", "name": "Main", "level": 0}, {"id": "upper", "name": "Upper", "level": 1}]
    return h, conn, mdl, ms, cal


def _counts(h, prefix: str) -> dict:
    return {k.split(":", 1)[1]: v for k, v in (h.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items() if k.startswith(prefix + ":")}  # noqa: SLF001


def _b64(doc) -> str:
    return base64.b64encode(_bytes(doc)).decode("ascii")


def test_a_scan_of_two_storeys_asks_draws_the_one_picked_and_says_where_the_other_goes(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _upload_house(monkeypatch, tmp_path, disk)
    n = len(ms.list_maps())
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_two_storeys()), name="")
    assert out["ok"] is False and out["code"] == "pick_level" and len(ms.list_maps()) == n
    assert [(lv["id"], lv["n"], lv["elevation_m"]) for lv in out["levels"]] == [("story_0", 1, 0.0), ("story_1", 2, 2.7)]
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_two_storeys()), level="story_0", name="")
    assert out["ok"] is True and out["rooms"] == 1
    assert out["storeys"]["level"]["id"] == "story_0" and [(o["id"], o["floor_id"], o["height_differs"]) for o in out["storeys"]["others"]] == [("story_1", "upper", False)]
    rec = next(r for r in SH._stored(SH._hist(h)).values() if r["map_id"] == out["map"]["id"])  # noqa: SLF001
    assert rec["level"]["id"] == "story_0" and [o["id"] for o in rec["other_storeys"]] == ["story_1"] and len(rec["other_storeys"][0]["walls"]) == 4
    # The same file on the floor above: its storey there drawn unasked.
    again = _call(WM.ws_maps_scan_create, h, conn, floor_id="upper", file_base64=_b64(_two_storeys()), name="")
    assert again["ok"] is True and again["storeys"]["level"]["id"] == "story_1" and again["map"]["scan"]["rooms"][0]["name"] == "Bedroom"
    assert _counts(h, "scan_storey") == {"asked": 1, "drawn": 2, "picked": 1, "linked": 1, "others_matched": 2}


def test_a_scans_room_label_names_the_floors_room_it_suggests(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _upload_house(monkeypatch, tmp_path, disk)
    _run(mdl.async_ensure_rooms(["Kitchen", "Study"]))
    for r in ("Kitchen", "Study"):
        mdl.data["room_meta"][r]["floor_id"] = "main"
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_room()), name="")
    assert out["ok"] is True and out["map"]["scan"]["rooms"][0]["suggest"] == ["Kitchen"]
    assert _counts(h, "scan_storey").get("labels_named") == 1


# ═══ stairs ═══════════════════════════════════════════════════════════════════

def _stairs_house(monkeypatch, tmp_path, disk, **kw):  # noqa: F811
    from tests.test_scan_lofts import _house as lofts_house
    h, conn, mdl, ms, cal = lofts_house(monkeypatch, tmp_path, disk, **kw)
    m = ms.get_map("s9")
    from tests.test_scan_lofts import _bytes as lbytes
    from tests.test_scan_lofts import scene
    p = RP.parse_roomplan(lbytes(scene("below")))
    m["scan"].update(SS.scan_record(p, RP.plan_frame(p)))
    h.data[DOMAIN][DATA_SETTINGS].data["atlas_3d_enabled"] = True
    monkeypatch.setattr(SS, "_allowed", lambda hass: True)
    return h, conn, mdl, ms, cal


def _pieces(h) -> dict:
    house = h.data[DOMAIN].get(DATA_HOUSE3D)
    return dict((getattr(house, "data", None) or {}).get("pieces") or {})


def test_the_stairs_a_scan_shows_are_kept_on_its_record_and_nothing_else():
    from tests.test_scan_lofts import _bytes as lbytes
    from tests.test_scan_lofts import scene
    p = RP.parse_roomplan(lbytes(scene("below")))
    got = SS.scan_record(p, RP.plan_frame(p))
    assert [(s["n"], s["rise_m"], s["base_m"], s["state"]) for s in got["stairs"]] == [(1, 2.75, 0.0, "open")] and len(got["stairs"][0]["outline"]) == 4
    assert SS.scan_record(RP.parse_roomplan(lbytes(scene("heights"))), RP.plan_frame(RP.parse_roomplan(lbytes(scene("heights"))))) == {}


def test_keep_puts_the_stairs_in_the_3d_house_after_a_backup_and_undo_takes_them_away(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_plan_build_write import _backups
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk)
    pv = _call(SS.ws_scan_stairs_preview, h, conn, map_id="s9")
    assert pv["ok"] is True and pv["lined_up"] is True and [(s["floor"], s["to_floor"], s.get("why")) for s in pv["stairs"]] == [("Main", "Upper", None)]
    assert _pieces(h) == {}
    before = len(_backups(tmp_path))
    out = _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)
    assert out["ok"] is True and out["floor"] == "Main" and out["to_floor"] == "Upper" and len(_backups(tmp_path)) == before + 1
    (pid, piece), = _pieces(h).items()
    assert piece["recipe"]["kind"] == "stairs" and piece["floor_id"] == "main" and piece["origin"] == "import" and piece["recipe"]["params"]["to_floor"] == "upper"
    assert piece["recipe"]["height_m"] == 2.75 and max(piece["recipe"]["width_m"], piece["recipe"]["depth_m"]) == pytest.approx(2.0, abs=0.01)
    assert (piece["x_m"], piece["y_m"]) == pytest.approx((3.6 + 20.0, 4.9), abs=0.02)        # the scan's own placement, 20 m east
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["code"] == "decided"
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id="s9", stairs=1) == {"ok": True, "put_back": 1, "left_as_is": 0}
    assert _pieces(h) == {} and ms.get_map("s9")["scan"]["stairs"][0]["state"] == "open"


def test_keep_says_why_not_and_never_guesses_past_it(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk, placed=False)
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["code"] == "not_lined_up"
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk)
    h.data[DOMAIN][DATA_SETTINGS].data["atlas_3d_enabled"] = False
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["code"] == "off"
    h.data[DOMAIN][DATA_SETTINGS].data["atlas_3d_enabled"] = True
    monkeypatch.setattr(SS, "_allowed", lambda hass: False)
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["code"] == "not_allowed" and _pieces(h) == {}
    assert _counts(h, "scan_stairs") == {"refused_off": 1, "refused_not_allowed": 1}


def test_a_flight_already_there_is_not_added_twice_and_not_stairs_sets_one_aside(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk)
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["ok"] is True
    ms.get_map("s9")["scan"]["stairs"][0]["state"] = "open"            # asked again, the piece still there
    assert _call(SS.ws_scan_stairs_preview, h, conn, map_id="s9")["stairs"][0]["already"] is True
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["code"] == "already" and len(_pieces(h)) == 1
    assert _call(SS.ws_scan_stairs_not, h, conn, map_id="s9", stairs=1) == {"ok": True}
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id="s9", stairs=1)["ok"] is True
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id="s9", stairs=1)["code"] == "nothing"


def test_a_flight_whose_top_is_at_the_scans_floor_goes_on_the_floor_below(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk)
    st = ms.get_map("s9")["scan"]["stairs"][0]
    st["base_m"] = -2.75
    ms.get_map("s9")["floor_id"] = "upper"
    mdl.data["map_transforms"]["s9"]["floor_id"] = "upper"
    pv = _call(SS.ws_scan_stairs_preview, h, conn, map_id="s9")
    assert (pv["stairs"][0]["floor"], pv["stairs"][0]["to_floor"]) == ("Main", "Upper")


def _where(floors, base, rise, here):
    on, to, z = SS._where(floors, base, rise, here)  # noqa: SLF001
    return on and on["id"], to and to["id"], z


def test_a_flight_leaves_the_floor_its_middle_stands_over_from_its_landing_where_it_has_one():
    """Pure. Review 2026-12-21: read by whether its top or its foot was at the scan's floor, a dog-leg down from the
    scan's floor had its upper flight set on the floor below at floor level (not on its landing), and its lower flight,
    which reaches only the landing, on the scan's own floor. Main at 0 and Upper 2.8 m up, as the house says them."""
    main, upper, mid = ({"id": "main", "name": "Main", "base_m": 0.0}, {"id": "upper", "name": "Upper", "base_m": 2.8},
                        {"id": "mid", "name": "Mid", "base_m": 1.4})
    from_main = [(main, 0.0, SS.FOOT_TOL_M), (upper, 2.8, SH.FLOOR_HEIGHT_TOL_M)]
    from_upper = [(main, -2.8, SH.FLOOR_HEIGHT_TOL_M), (upper, 0.0, SS.FOOT_TOL_M)]
    # A dog-leg scanned on the floor it leaves: the lower flight from the floor, the upper from its landing 1.4 m up.
    assert _where(from_main, 0.0, 1.4, "main") == ("main", "upper", 0.0)
    assert _where(from_main, 1.4, 1.4, "main") == ("main", "upper", 1.4)
    # ...and scanned on the floor it reaches: the same two flights, both leaving the floor below.
    assert _where(from_upper, -2.8, 1.4, "upper") == ("main", "upper", 0.0)
    assert _where(from_upper, -1.4, 1.4, "upper") == ("main", "upper", 1.4)
    # A storey of 3.1 m in a house left at the default 2.8 m: a whole flight down still leaves the floor below, from it.
    assert _where(from_upper, -3.1, 3.1, "upper") == ("main", "upper", 0.0)
    # A split level the house has as a floor 1.4 m up: the flight to it goes up to it, the flight from it leaves it.
    split = [(main, 0.0, SS.FOOT_TOL_M), (mid, 1.4, SH.FLOOR_HEIGHT_TOL_M), (upper, 2.8, SH.FLOOR_HEIGHT_TOL_M)]
    assert _where(split, 0.0, 1.4, "main") == ("main", "mid", 0.0) and _where(split, 1.4, 1.4, "main") == ("mid", "upper", 0.0)
    # Two floors at the scan's floor's height: the scan's own. No floor under the flight: none.
    twin = {"id": "wing", "name": "Wing", "base_m": 0.0}
    assert _where([(twin, 0.0, SH.FLOOR_HEIGHT_TOL_M), *from_main], 0.0, 2.8, "main") == ("main", "upper", 0.0)
    assert _where(from_main, -2.8, 2.8, "main") == (None, None, 0.0)


def test_a_flight_from_a_landing_is_said_and_kept_from_it(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk)
    m = ms.get_map("s9")
    st = m["scan"]["stairs"][0]
    st["base_m"], st["rise_m"] = -1.4, 1.4                 # the upper flight of a dog-leg down from the scan's floor
    m["floor_id"] = mdl.data["map_transforms"]["s9"]["floor_id"] = "upper"
    pv = _call(SS.ws_scan_stairs_preview, h, conn, map_id="s9")["stairs"][0]
    assert (pv["floor"], pv["to_floor"], pv["landing_m"]) == ("Main", "Upper", 1.4)
    out = _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)
    assert out["ok"] is True and (out["floor"], out["to_floor"], out["landing_m"]) == ("Main", "Upper", 1.4)
    (piece,) = _pieces(h).values()
    assert piece["floor_id"] == "main" and piece["z_m"] == 1.4 and piece["recipe"]["params"]["to_floor"] == "upper"
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id="s9", stairs=1)["put_back"] == 1
    # A scan of several storeys measured the floor below 2.5 m down (its record's storeys): that height, not the house's
    # 2.8 m, says how high the landing is.
    _run(SH.async_get_store(h)).data[SH.KEY]["imp_00000001"] = {
        "map_id": "s9", "level": {"id": "story_1", "name": "Storey 2", "n": 2, "elevation_m": 2.5, "named": False},
        "levels": [{"id": "story_0", "name": "Storey 1", "n": 1, "elevation_m": 0.0, "named": False},
                   {"id": "story_1", "name": "Storey 2", "n": 2, "elevation_m": 2.5, "named": False}]}
    st["base_m"], st["rise_m"] = -1.2, 1.2
    pv = _call(SS.ws_scan_stairs_preview, h, conn, map_id="s9")["stairs"][0]
    assert (pv["floor"], pv["to_floor"], pv["landing_m"]) == ("Main", "Upper", 1.3)
    # A whole flight from the floor: no landing said.
    st["base_m"], st["rise_m"] = -2.5, 2.5
    assert "landing_m" not in _call(SS.ws_scan_stairs_preview, h, conn, map_id="s9")["stairs"][0]


def test_a_save_that_fails_leaves_the_stairs_entry_as_the_file_has_it(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-21: SafeStore answers a write that didn't reach the disk with False, which went unread, so memory
    said kept or set aside while the file did not."""
    h, conn, mdl, ms, cal = _stairs_house(monkeypatch, tmp_path, disk)
    st = ms.get_map("s9")["scan"]["stairs"][0]
    saves = ms.store.async_save

    async def fails(data):
        return False

    monkeypatch.setattr(ms.store, "async_save", fails)
    assert _call(SS.ws_scan_stairs_not, h, conn, map_id="s9", stairs=1)["code"] == "save_failed" and st["state"] == "open"
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["code"] == "failed"
    assert st["state"] == "open" and "kept" not in st and _pieces(h) == {}          # and what it wrote put back
    monkeypatch.setattr(ms.store, "async_save", saves)
    assert _call(SS.ws_scan_stairs_keep, h, conn, map_id="s9", stairs=1)["ok"] is True
    monkeypatch.setattr(ms.store, "async_save", fails)
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id="s9", stairs=1)["code"] == "save_failed"
    assert st["state"] == "kept" and st["kept"]["piece_id"] and _pieces(h) == {}     # as the file says; the piece taken away
    monkeypatch.setattr(ms.store, "async_save", saves)
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id="s9", stairs=1) == {"ok": True, "put_back": 0, "left_as_is": 0}
    assert st["state"] == "open" and "kept" not in st


# ═══ the usage report ═════════════════════════════════════════════════════════

@pytest.mark.parametrize("prefix,words,events,module", [
    ("scan_storey", "SCAN_STOREY_WORDS", "SCAN_STOREY_EVENTS", "_SCAN_STOREY"),
    ("scan_stairs", "SCAN_STAIRS_WORDS", "SCAN_STAIRS_EVENTS", "_SCAN_STAIRS"),
    ("scan_history", "SCAN_HISTORY_WORDS", "SCAN_HISTORY_EVENTS", "_SCAN_HISTORY"),
    ("floor_stack", "FLOOR_STACK_WORDS", "FLOOR_STACK_EVENTS", "_FLOOR_STACK")])
def test_the_words_are_closed_lists_named_everywhere(prefix, words, events, module):
    W, E = getattr(T, words), getattr(T, events)
    assert E == {f"{prefix}:{w}" for w in W} and len(set(W)) == len(W)
    assert all(T.event_allowed(n) for n in E) and not T.event_allowed(f"{prefix}:Kitchen")
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    start = ib.index(f'if (a === "{prefix}")')
    block = ib[start:ib.index("      if (a === ", start + 10)]
    assert all(f"{w}:" in block for w in W), [w for w in W if f"{w}:" not in block]
    import importlib.util
    spec = importlib.util.spec_from_file_location("telemetry_summary", _ROOT / "server" / "telemetry_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert set(getattr(mod, module)) == E
    one = sorted(E)[0]
    assert re.search(rf"{one.split(':', 1)[1]}\s+2\s+1 installs", "\n".join(mod.scan_history_section([{"install_id": "a", "usage": {one: 2}}])))


def test_every_word_is_said_somewhere_and_every_simple_word_said_is_on_its_list():
    """Each list's words are said by the code that counts them (no stale word), and each plain word a module reports is
    on its list (the counts themselves are held by the tests above)."""
    pkg = _ROOT / "custom_components" / "padspan_ha"
    where = {"scan_storey": ["ws_maps.py", "www/padspan-ha/views/rough_plan.js"], "scan_stairs": ["scan_stairs.py"], "scan_history": ["scan_history.py"],
             "floor_stack": ["floor_stack.py", "www/padspan-ha/views/floor_stack.js"]}
    lists = {"scan_storey": T.SCAN_STOREY_WORDS, "scan_stairs": T.SCAN_STAIRS_WORDS, "scan_history": T.SCAN_HISTORY_WORDS, "floor_stack": T.FLOOR_STACK_WORDS}
    for prefix, files in where.items():
        src = "\n".join((pkg / f).read_text(encoding="utf-8") for f in files)
        for w in lists[prefix]:
            stem = re.sub(r"_(scan|stairs|outline|offset|lined_up|unsure|none|not_lined_up|no_floor|off|not_allowed|already|backup_failed|failed)$", "", w)
            assert f'"{w}"' in src or f':{w}"' in src or f'"{w.split("_")[0]}_{{' in src or f'"{stem}_' in src or f"{stem}_{{" in src or "refused_" in src and w.startswith("refused_"), (prefix, w)
        for words in re.findall(r"_report\(hass, \[([^\]]*)\]\)", src):
            for w in re.findall(r'^\s*"([a-z0-9_]+)"\s*$', words.replace(",", "\n"), re.M):
                assert w in lists[prefix], (prefix, w)


def test_the_cards_load_in_the_mapping_view_one_line_each():
    src = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    for hook in ("STAIRS.line(ctx, m)", "RESCAN.line(ctx, m)", "STACK.line(ctx)"):
        assert src.count(hook) == 1, hook
    assert json.loads(json.dumps(sorted(T.SCAN_STAIRS_WORDS)))


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_stairs_history_and_stacking_cards_run_in_the_mapping_view():
    """tests/js/scan_next.mjs: views/scan_stairs.js, scan_history.js, floor_stack.js and rough_plan.js's storey words."""
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_next.mjs"), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert not out["failures"], json.dumps(out["failures"], indent=1)
    assert len(out["cases"]) >= 30, out["cases"]


# ═══ sloped and stepped wall tops kept (2026-12-21) ═══════════════════════════════════════════════════════════════

def _stepped_room():
    """A 10 x 6 m room every wall of which steps along its top: 2.45 m over half its length (under something), 5.2 m
    over the other half (the open part). Each wall's own top is 5.2 m, so by tops alone it is one tall room."""
    from tests.test_scan_lofts import _doc, _floor, _wall
    def stepped(a, b):
        L = math.dist(a, b)
        lo = 2.45 - 5.2 / 2
        return _wall(a, b, 0, 5.2, poly=[[-L / 2, -2.6, 0], [L / 2, -2.6, 0], [L / 2, 2.6, 0], [0, 2.6, 0], [0, lo, 0], [-L / 2, lo, 0]])
    walls = [stepped((0, 0), (10, 0)), stepped((10, 0), (10, 6)), stepped((10, 6), (0, 6)), stepped((0, 6), (0, 0))]
    return _doc(walls, [_floor([(0, 0), (10, 0), (10, 6), (0, 6)], 0.0)], [])


def test_a_scans_record_keeps_its_sloped_and_stepped_wall_tops():
    from tests.test_scan_lofts import _bytes as lbytes
    raw = lbytes(_stepped_room())
    p = PF.parse_plan_file(raw)
    rec = SH.build_record(raw=raw, parsed=p, frame=RP.plan_frame(p), map_id="s1", name="", floor_id="main", rooms=[], placement=None)
    walls = rec["s3"]["walls"]
    assert len(walls) == 4 and all(w["top"] == 5.2 and {y for _t, y in w["profile"]} == {2.45, 5.2} for w in walls)
    flat = PF.parse_plan_file(_bytes(_room()))
    assert not any(w.get("profile") for w in SH.build_record(raw=_bytes(_room()), parsed=flat, frame=RP.plan_frame(flat), map_id="s2", name="",
                                                             floor_id="main", rooms=[], placement=None)["s3"]["walls"])
