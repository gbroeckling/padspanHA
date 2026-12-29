"""A room scan corrects its floor plan's scale (scan_correct.py, 2026-12-18; the owner: "Get the lidar data and correct
the room").

A LiDAR scan is in true metres; a plan's scale is often a guess. The scan is matched to the room traced on a plan of its
floor, says how far off the plan is, and on the owner's press the plan takes the scale the room says while everything
on it stays on its spot of the picture. Held here: the fit reads a room as a rectangle from its walls, so a bay the
scanner put out does not move a side; each direction measured apart when the room's walls run along the picture's
edges, one scale for both otherwise; the preview writes nothing; apply takes a backup first and moves each kind of thing
on the plan to its same picture spot, readings untouched; points the robovac recorded stay where its own map put them;
one Undo puts every record back, and refuses whole once the plan was moved or measured since; a plan with no matching
room says so. After review (2026-12-20): a near-square room keeps its sides the right way round on a plan off by different
amounts across and down; an L-shaped room takes one scale from its area; a poor match or another room is refused; a
receiver in a room only another plan of the floor traces stays; Undo after an edit, a restart, or a failure partway.
A made-up house only: no real house data.
"""
from __future__ import annotations

import copy
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import house3d_store as H3
from custom_components.padspan_ha import plan_carry as PC
from custom_components.padspan_ha import scan_correct as S
from custom_components.padspan_ha import subzones as SZ
from custom_components.padspan_ha import ws_fabric as F
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_HOUSE3D, DATA_SUBZONES, DOMAIN, MODEL_STORE_KEY
from tests.test_house3d_edit import _DOOR, disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_pieces import _sofa
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_carry import _house as _carry_house
from tests.test_plan_build_write import _backups

# The kitchen as it really is: 3.4 m by 2.4 m, with a bay on its long side pushed 0.4 m out along a metre of it.
_TRUE = (3.4, 2.4)
_BAY = [[0, 0], [3.4, 0], [3.4, 2.4], [2.2, 2.4], [2.2, 2.8], [1.2, 2.8], [1.2, 2.4], [0, 2.4]]
# The plan "n1" (1000 x 800 px, 10 x 8 m, square pixels) has it traced 4 m by 3 m, at [1, 1] - [5, 4]: 15 % too big
# across and 25 % too big down. Corrected, the plan is 8.5 x 6.4 m and the kitchen's middle (3, 2.5) stays where it is,
# so a spot at fraction f of the picture goes from (10 fx, 8 fy) to (0.45 + 8.5 fx, 0.5 + 6.4 fy).
_to = lambda x, y: [round(0.45 + 0.85 * x, 3), round(0.5 + 0.8 * y, 3)]  # noqa: E731
_ROBOT = "[robot] rr_1a2b3c Kitchen (tag 0.12 m above the floor)"
_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")

_NO_ROOM = ("No plan of this floor has a room traced that this scan could be. Trace the room on the floor's plan "
            "(Mapping, Edit, Rooms), then check again.")


def _scan_map(pts: list, name: str = "Kitchen scan", floor: str = "main", walls: list | None = None) -> tuple[dict, dict]:
    """A room scan as ws_maps_scan_create stores it: the outline in fractions of its picture, the walls' ends (`walls`,
    else the outline's corners), its placement its size."""
    walls = walls or pts
    across, down = max(p[0] for p in walls), max(p[1] for p in walls)
    m = {"id": "s1", "name": name, "kind": "scan", "floor_id": floor, "image": {"filename": "room-scan.png", "width": 340, "height": 280},
         "updated": "2026-12-18", "room_bounds": {}, "receivers": [], "beacons": [], "lights": [],
         "scan": {"rooms": [{"name": "Kitchen", "points": [[round(x / across, 4), round(y / down, 4)] for x, y in pts]}],
                  "corners": [[round(x / across, 4), round(y / down, 4)] for x, y in walls], "room_checked": True}}
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": across, "scale_y_m": down, "rotation_rad": 0.0, "floor_id": floor,
         "origin_anchored": True}
    return m, t


def _house(monkeypatch, tmp_path, disk, scan=_BAY):  # noqa: F811
    """test_plan_carry's house (n1, its kitchen and hall, a receiver, lights, signal walls, beacons, three calibration
    points), with a robovac's point in the kitchen, sub-zones, a sofa and a door, a light in no room, and the scan."""
    h, conn, mdl, ms, cal = _carry_house(monkeypatch, tmp_path, disk)
    ms.get_map("g1")["floor_id"] = "upper"         # the fixture's other plan of the main floor covers n1: nothing would stand free
    sm, st = _scan_map(scan)
    ms.data["maps"].append(sm)
    mdl.data["map_transforms"]["s1"] = st
    # A robovac's stop: where its own map, lined up with the house, says it stood (vacuum_use.stop_point).
    cal.data["points"].append({"id": "cp_r", "label": _ROBOT, "room": "Kitchen", "map_id": "", "floor_id": "main", "x_m": 3.0, "y_m": 2.0,
                               "x_frac": 0.5, "y_frac": 0.5, "scanner_readings": {"AA:BB": -58}, "weight": 0.5,
                               "collected_at": "2026-12-01T00:00:00+00:00"})
    _run(mdl.async_set_light_position_m("light.porch", 0.5, 7.0, "main"))          # on the picture, in no room
    zs = _run(SZ.async_get_store(h))
    for z in ({"name": "Desk", "floor_id": "main", "points_m": [[2, 2], [3, 2], [3, 3]]},
              {"name": "Sink", "floor_id": "main", "type": "circle", "cx_m": 4.0, "cy_m": 3.0, "r_m": 0.5},
              {"name": "Bench", "floor_id": "main", "type": "circle", "cx_m": 8.0, "cy_m": 3.0, "r_m": 0.5}):
        _run(zs.async_put(None, z))
    h3 = _run(H3.async_get_store(h))
    assert _run(h3.async_write({**h3.data, "pieces": {"fur_00000001": _sofa(id="fur_00000001", floor_id="main", x_m=2.5, y_m=2.5),
                                                      "fur_00000002": _sofa(id="fur_00000002", floor_id="main", x_m=7.5, y_m=4.0)},
                                "openings": {"door_0a1b2c3d": {**_DOOR, "a_m": [1.0, 2.0], "b_m": [1.0, 2.9]}}}))
    PC.attach(h)
    return h, conn, mdl, ms, cal


def _everything(h, mdl, ms, cal) -> str:
    """Every store a correction writes, as bytes."""
    dom = h.data[DOMAIN]
    return json.dumps({"model": mdl.data, "maps": ms.data, "cal": cal.data, "fabric": dom[DATA_FABRIC].data,
                       "zones": dom[DATA_SUBZONES].data, "h3": dom[DATA_HOUSE3D].data}, sort_keys=True, default=str)


def _preview(h, conn, **kw):
    return _call(S.ws_scan_correct_preview, h, conn, scan_id="s1", **kw)


def _laid_as_offered(h, conn, kw: dict) -> dict:
    """A correction's answer to "which way round does the scan lie" where it is laid afresh and ways tie (scan_correct's
    which_lay): the LAST way offered, never the one that covers the room most (what the fit would take on its own), so
    a test of something else can't pass because his pick is ignored (review 2026-12-29 A1). The question itself is
    tests/test_scan_correct_rooms.py's ("Where a scan lies")."""
    if "lay" in kw or kw.get("hand") is not None:
        return kw
    p = _call(S.ws_scan_correct_preview, h, conn, **{k: v for k, v in kw.items() if k != "accept_warning"})
    return {**kw, "lay": p["lays"][-1]["lay"]} if p.get("which_lay") else kw


def _apply_any(h, conn, **kw):
    """ws_scan_correct_apply, the way round the scan lies answered as offered (_laid_as_offered)."""
    return _call(S.ws_scan_correct_apply, h, conn, **_laid_as_offered(h, conn, kw))


def _apply(h, conn, **kw):
    return _apply_any(h, conn, **{"scan_id": "s1", "map_id": "n1", "room": "Kitchen", **kw})


def _near(P: list, Q: list, tol: float) -> bool:
    return len(P) == len(Q) and all(math.dist(a[:2], b[:2]) <= tol for a, b in zip(P, Q))


def _xy(v: dict) -> list[float]:
    return [round(float(v["x_m"]), 3), round(float(v["y_m"]), 3)]


# ═══ the fit, pure ════════════════════════════════════════════════════════════

def test_a_short_stretch_pushed_out_does_not_move_a_side():
    r = S.rect_of(_BAY)
    assert (round(r["w"], 3), round(r["h"], 3)) == _TRUE and r["box"][3] == pytest.approx(2.4), "the bay is not the wall"
    assert S.outline_kind(_BAY, r) == {"kind": "stepped", "step_m": 0.4, "along_m": 1.0, "side_m": 3.4}
    slanted = [[0, 0], [3.4, 0], [3.4, 2.4], [2.4, 2.4], [2.1, 2.8], [1.3, 2.8], [1.0, 2.4], [0, 2.4]]    # a bay window
    assert S.outline_kind(slanted, S.rect_of(slanted)) == {"kind": "stepped", "step_m": 0.4, "along_m": 1.4, "side_m": 3.4}
    rect = [[0, 0], [3.4, 0], [3.4, 2.4], [0, 2.4]]
    assert S.outline_kind(rect, S.rect_of(rect)) == {"kind": "rectangle"}
    ell = [[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]]                              # half of it is the "step": a shape
    assert S.outline_kind(ell, S.rect_of(ell))["kind"] == "shaped"


def test_each_direction_its_own_when_the_walls_run_along_the_picture():
    drawn = [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 8.0, "rotation_rad": 0.0}
    fit = S.fit_plan(drawn, t, (1000, 800), _BAY)
    assert fit["how"] == "measured" and fit["factor"] == [0.85, 0.8]
    assert fit["plan_m"] == {"now": [10.0, 8.0], "new": [8.5, 6.4]} and fit["room_m"] == {"scan": [3.4, 2.4], "plan": [4.0, 3.0]}
    new = fit["transform"]
    assert (new["origin_x_m"], new["origin_y_m"], new["rotation_rad"]) == (0.45, 0.5, 0.0)
    assert [round(v, 4) for v in S._frac(new, (3.0, 2.5))] == [0.3, 0.3125], "the room's middle stays where it is in the house"  # noqa: SLF001
    assert fit["outline"]["kind"] == "stepped" and fit["match"] > 0.9
    # Within SQUARE of square pixels, the picture is taken as square: a traced outline is not more exact than that.
    near = S.fit_plan(drawn, t, (1000, 800), [[0, 0], [3.4, 0], [3.4, 2.6], [0, 2.6]])
    assert near["how"] == "square" and near["factor"][0] == pytest.approx(near["factor"][1])


def test_one_scale_both_ways_when_the_room_is_turned_on_the_picture():
    a = math.radians(30)
    c, s = math.cos(a), math.sin(a)
    # The 4 x 3 m room traced at 30 degrees on a 10 x 10 m square picture.
    drawn = [[(5 + c * x - s * y) / 10, (5 + s * x + c * y) / 10] for x, y in ((-2, -1.5), (2, -1.5), (2, 1.5), (-2, 1.5))]
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 10.0, "rotation_rad": 0.0}
    fit = S.fit_plan(drawn, t, (1000, 1000), _BAY)
    f = math.sqrt(3.4 * 2.4 / 12)
    assert fit["how"] == "one" and fit["why_one"] == "turned" and fit["factor"] == [round(f, 4), round(f, 4)]
    leaning = S.fit_plan([[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]], {**t, "shear_rad": 0.05}, (1000, 1000), _BAY)
    assert leaning["how"] == "one" and leaning["why_one"] == "leaning"


def test_not_the_same_room_is_no_fit():
    drawn = [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 8.0, "rotation_rad": 0.0}
    assert S.fit_plan(drawn, t, (1000, 800), [[0, 0], [40, 0], [40, 30], [0, 30]]) is None, "ten times the room: not it"
    assert S.fit_plan(drawn, t, (1000, 800), [[0, 0], [1, 0]]) is None


def _box(a: float, b: float, at: float = 0.2, plan: tuple[float, float] = (10.0, 10.0)) -> list:
    """A room a x b m as traced on a picture that is `plan` metres across and down: fractions."""
    return [[at, at], [at + a / plan[0], at], [at + a / plan[0], at + b / plan[1]], [at, at + b / plan[1]]]


def _turn(P: list, deg: float) -> list:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[x * c - y * s, x * s + y * c] for x, y in P]


# A 10 x 10 m plan on a square picture given 11.4 x 13.3 m: 14 % too big across, 33 % too big down (as the owner's was).
_OFF = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 11.4, "scale_y_m": 13.3, "rotation_rad": 0.0}


@pytest.mark.parametrize("scan_turned", [0, 90])
def test_a_near_square_room_keeps_its_sides_on_a_plan_off_by_different_amounts(scan_turned):
    """Review 2026-12-20: 3.4 x 3.0 m traced on that plan is 3.88 x 3.99, its long side the other way; matched long side
    to long side the plan came out about 12 % wrong each way. The way round that leaves a metre the same share of the
    picture both ways is the room's."""
    scan = [[0, 0], [3.4, 0], [3.4, 3.0], [0, 3.0]]
    fit = S.fit_plan(_box(3.4, 3.0), _OFF, (1000, 1000), _turn(scan, scan_turned))
    assert fit["room_m"]["plan"] == pytest.approx([3.876, 3.99], abs=0.001) and fit["room_m"]["scan"] == pytest.approx([3.4, 3.0], abs=0.001)
    assert fit["plan_m"]["new"] == pytest.approx([10.0, 10.0], abs=0.01) and fit["how"] == "square"
    assert fit["factor"] == pytest.approx([1 / 1.14, 1 / 1.33], abs=0.001) and fit["doubt"] is None
    assert fit["both_ways"] is False and fit["turned"] is False, "the other way would stretch the plan 28 %: not offered"
    assert S.fit_plan(_box(3.4, 3.0), _OFF, (1000, 1000), scan, turn=True)["plan_m"]["new"] == fit["plan_m"]["new"], \
        "a turn asked for where the scan can lie only one way changes nothing"


def test_a_long_room_stays_right_on_the_same_plan():
    fit = S.fit_plan(_box(4.5, 3.0), _OFF, (1000, 1000), [[0, 0], [3.0, 0], [3.0, 4.5], [0, 4.5]])
    assert fit["plan_m"]["new"] == pytest.approx([10.0, 10.0], abs=0.01) and fit["room_m"]["scan"] == pytest.approx([4.5, 3.0], abs=0.001)
    assert fit["both_ways"] is False and fit["doubt"] is None


@pytest.mark.parametrize("plan,room", [((10.0, 11.0), (3.8, 4.0)), ((10.0, 12.0), (4.0, 4.4))])
def test_a_plan_measured_right_on_a_stretched_picture_is_left_as_it_is(plan, room):
    """Review 2026-12-20: on a picture whose pixels are themselves stretched, a plan measured right leaves its metre a
    different share of the picture each way; read by that alone, a near-square room came out the other way round and
    a right plan was called 5 to 9 % off. The way round that leaves the plan as it is (or square) is the room's."""
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": plan[0], "scale_y_m": plan[1], "rotation_rad": 0.0}
    scan = [[0, 0], [room[0], 0], [room[0], room[1]], [0, room[1]]]
    for turned in (0, 90):
        fit = S.fit_plan(_box(*room, plan=plan), t, (1000, 1000), _turn(scan, turned))
        assert fit["factor"] == pytest.approx([1.0, 1.0], abs=0.002) and fit["plan_m"]["new"] == pytest.approx(list(plan), abs=0.02)
        assert fit["room_m"]["scan"] == pytest.approx(list(room), abs=0.001) and fit["turned"] is False


def test_a_room_that_could_lie_either_way_says_so_and_turns_on_request():
    """3.2 x 3.1 m: either way round leaves the plan within a few % of a drawing to scale, so the card says so and the
    owner can turn it a quarter."""
    scan = [[0, 0], [3.2, 0], [3.2, 3.1], [0, 3.1]]
    fit = S.fit_plan(_box(3.2, 3.1), _OFF, (1000, 1000), scan)
    assert fit["both_ways"] is True and fit["turned"] is False and fit["plan_m"]["new"] == pytest.approx([10.0, 10.0], abs=0.01)
    other = S.fit_plan(_box(3.2, 3.1), _OFF, (1000, 1000), scan, turn=True)
    assert other["turned"] is True and other["room_m"]["scan"] == pytest.approx([3.1, 3.2], abs=0.001) and other["doubt"] is None
    assert other["plan_m"]["new"] != pytest.approx(fit["plan_m"]["new"], abs=0.05), "turned, the plan takes the other scales"


_ELL = [[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]]                     # 4 x 4 m, a 2 x 2 corner cut out
_ELL_LONG = [[0, 0], [5, 0], [5, 1.5], [3, 1.5], [3, 3], [0, 3]]           # 5 x 3 m, a 2 x 1.5 notch
_RIGHT = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 10.0, "rotation_rad": 0.0}


@pytest.mark.parametrize("deg", [0, 90, 180, 270])
@pytest.mark.parametrize("ell", [_ELL, _ELL_LONG], ids=["square_L", "long_L"])
def test_an_l_shaped_room_takes_one_scale_from_its_area_however_the_scan_lies(ell, deg):
    """Review 2026-12-20: on an L the notch's wall and the outer wall compete for a side, and read by its longest wall
    line the plan came out 2x or 0.6x on a plan that was right. Read by its area, one scale both ways."""
    drawn = [[0.2 + x / 10, 0.2 + y / 10] for x, y in ell]
    fit = S.fit_plan(drawn, _RIGHT, (1000, 1000), _turn(ell, deg))
    assert fit["outline"]["kind"] == "shaped" and (fit["how"], fit["why_one"]) == ("one", "shaped")
    assert fit["factor"] == pytest.approx([1.0, 1.0], abs=0.01) and fit["match"] >= S.MATCH and fit["doubt"] is None
    big = {**_RIGHT, "scale_x_m": 12.0, "scale_y_m": 12.0}                  # the same plan 20 % too big
    assert S.fit_plan(drawn, big, (1000, 1000), _turn(ell, deg))["factor"] == pytest.approx([1 / 1.2, 1 / 1.2], abs=0.01)


def test_an_l_whose_notch_is_drawn_a_little_off_still_reads_right():
    """The notch 1.52 m deep as traced, 1.48 m as scanned: by its longest wall lines the plan came out 0.6 across."""
    drawn = [[0.2 + x / 10, 0.2 + y / 10] for x, y in [[0, 0], [5, 0], [5, 1.52], [3, 1.52], [3, 3], [0, 3]]]
    fit = S.fit_plan(drawn, _RIGHT, (1000, 1000), [[0, 0], [5, 0], [5, 1.48], [3, 1.48], [3, 3], [0, 3]])
    assert fit["factor"] == pytest.approx([1.0, 1.0], abs=0.01) and fit["doubt"] is None


def test_an_l_scanned_for_a_room_traced_as_a_rectangle_is_a_poor_match():
    fit = S.fit_plan(_box(4, 4), _RIGHT, (1000, 1000), _ELL)
    assert fit["doubt"] == "match" and fit["match"] < S.MATCH


# ═══ the house ════════════════════════════════════════════════════════════════

def test_the_preview_says_how_far_off_and_changes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before, writes = _everything(h, mdl, ms, cal), len(disk.writes)
    p = _preview(h, conn)
    assert p["ok"] is True and (p["map_id"], p["room"]) == ("n1", "Kitchen") and p["rooms"][0]["suggested"] is True, "named after the room"
    assert p["fit"]["factor"] == [0.85, 0.8] and p["fit"]["room_m"]["plan"] == [4.0, 3.0] and p["fit"]["room_m"]["scan"] == pytest.approx([3.4, 2.4], abs=0.002)
    assert p["outline"]["kind"] == "stepped" and p["outline"]["options"] == ["drawn", "rectangle", "scanned"] and p["outline"]["chosen"] is None, \
        "a scan with a step: the owner says which outline the room takes"
    assert p["changes"] == {"rooms": 1, "receivers": 1, "points": 2, "devices": 2, "walls": 1, "beacons": 1, "zones": 2, "furniture": 1, "openings": 1}
    assert p["kept"] == {"robovac_points": 1} and p["undo"] is None and p["already"] is False
    # Drawn as the plan stands now: the traced room where it is on the picture, the true room smaller, on the same middle.
    ov = p["overlay"]
    assert ov["drawn"] == [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]
    xs, ys = [q[0] for q in ov["rectangle"]], [q[1] for q in ov["rectangle"]]
    assert (round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3)) == (0.34, 0.3) and round((max(xs) + min(xs)) / 2, 3) == 0.3
    assert _everything(h, mdl, ms, cal) == before and len(disk.writes) == writes, "a preview writes nothing"


def test_apply_moves_everything_on_the_plan_to_its_same_spot_on_the_picture(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    dom = h.data[DOMAIN]
    t0, pts0 = copy.deepcopy(mdl.map_transform("n1")), copy.deepcopy({p["id"]: p for p in cal.data["points"]})
    assert _apply(h, conn)["code"] == "pick_outline", "nothing is done until the outline is chosen"
    out = _apply(h, conn, outline="rectangle", lay=0)          # the scan laid with its bay where the plan's picture has it
    assert out["ok"] is True and out["moved"] == {"rooms": 1, "receivers": 1, "points": 2, "devices": 2, "walls": 1, "beacons": 1, "zones": 2,
                                                  "furniture": 1, "openings": 1}, out
    bk = {b["id"]: b for b in _backups(tmp_path)}          # calibration's own backup is in its own slot beside it
    assert out["backup_id"] in bk and "from a room scan" in bk[out["backup_id"]]["note"]
    assert bk[out["backup_id"]]["stores"][MODEL_STORE_KEY]["map_transforms"]["n1"]["scale_x_m"] == 10.0, "a backup first, of the house as it was"
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"], t["origin_x_m"], t["origin_y_m"]] == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.001)
    assert (t["rotation_rad"], t.get("shear_rad")) == (t0["rotation_rad"], t0.get("shear_rad")), "its turn and lean stay"
    assert t["reference_measurements"][:-2] == t0["reference_measurements"] and [r["source"] for r in t["reference_measurements"][-2:]] == ["scan", "scan"]
    at = lambda x, y: pytest.approx(_to(x, y), abs=0.002)  # noqa: E731
    geo = mdl.room_geometry_m()
    assert _near(geo["Kitchen"]["points_m"], [[1.3, 1.3], [4.7, 1.3], [4.7, 3.7], [1.3, 3.7]], 0.002), \
        "the room: the scan's rectangle, where the traced room's middle was"
    assert [list(q[:2]) for q in geo["Hall"]["points_m"]] == [[6, 1], [9, 1], [9, 7], [6, 7]], "a room not traced on the plan stays"
    pos = mdl.scanner_positions_m()
    assert _xy(pos["AA:BB"]) == at(2.0, 2.0) and pos["AA:BB"]["z_m"] == 2.2 and _xy(pos["CC:DD"]) == [8.0, 6.0]
    lp = mdl.light_positions_m()
    assert _xy(lp["light.kitchen"]) == at(3.0, 3.0) and lp["light.kitchen"]["label"] == "Kitchen light" and _xy(lp["light.hall"]) == [8.0, 2.0]
    assert _xy(lp["light.porch"]) == at(0.5, 7.0), "on the picture in no room, where no other plan of the floor reaches: it goes with the picture"
    bars = {b["name"]: b["points_m"] for b in mdl.rf_barriers_m()}
    assert bars["Kitchen north"] == [at(1, 1), at(5, 1)] and bars["Hall wall"] == [[6.0, 1.0], [6.0, 7.0]]
    bp = mdl.beacon_positions_m()
    assert _xy(bp["bk"]) == at(2.0, 3.5) and bp["bk"]["label"] == "Fridge tag" and _xy(bp["bh"]) == [8.0, 5.0]
    by = {p["id"]: p for p in cal.data["points"]}
    assert _xy(by["cp_a"]) == at(2.0, 3.0) and _xy(by["cp_b"]) == at(4.0, 2.0) and _xy(by["cp_c"]) == [7.0, 5.0]
    assert [by["cp_a"]["x_frac"], by["cp_a"]["y_frac"]] == pytest.approx([0.2, 0.375], abs=1e-3), "back on the spot of the picture it was clicked on"
    assert [c["by"] for c in cal.changes()] == ["plan_carry"], "the points by the calibration store's one way, its Undo kept"
    for pid in ("cp_a", "cp_b", "cp_c"):
        assert {k: v for k, v in by[pid].items() if k not in ("x_m", "y_m", "x_frac", "y_frac")} == \
               {k: v for k, v in pts0[pid].items() if k not in ("x_m", "y_m", "x_frac", "y_frac")}, "only a point's place changes"
    assert by["cp_r"] == pts0["cp_r"], "the robovac's point stays where its own map put it, readings and all"
    zs = {z["name"]: z for z in dom[DATA_SUBZONES].zones().values()}
    assert zs["Desk"]["points_m"] == [at(2, 2), at(3, 2), at(3, 3)] and [zs["Sink"]["cx_m"], zs["Sink"]["cy_m"]] == at(4.0, 3.0)
    assert zs["Sink"]["r_m"] == 0.5 and zs["Bench"]["cx_m"] == 8.0
    h3 = dom[DATA_HOUSE3D].data
    assert _xy(h3["pieces"]["fur_00000001"]) == at(2.5, 2.5) and _xy(h3["pieces"]["fur_00000002"]) == [7.5, 4.0]
    door = h3["openings"]["door_0a1b2c3d"]
    assert [door["a_m"], door["b_m"]] == [at(1.0, 2.0), at(1.0, 2.9)] and door["hinge"] == "left"
    # The pictures' own copies: the kitchen traced where the rectangle is, the receiver's pin on the spot it was pinned.
    m = ms.get_map("n1")
    assert _near(m["room_bounds"]["Kitchen"]["points"], [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]], 0.001)
    assert [m["receivers"][0]["x"], m["receivers"][0]["y"]] == pytest.approx([0.2, 0.25], abs=1e-3)
    st = mdl.map_transform("s1")
    assert (st["scale_x_m"], st["scale_y_m"]) == (3.4, 2.8) and (st["origin_x_m"], st["origin_y_m"]) == pytest.approx((1.3, 1.3), abs=0.002), \
        "the scan placed on its room, its size its own"


def test_undo_puts_every_record_back_exactly(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    assert _apply(h, conn, outline="scanned")["ok"] is True
    p = _preview(h, conn)
    assert p["undo"]["map_id"] == "n1" and p["undo"]["room"] == "Kitchen"
    out = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert out["ok"] is True and out["left_as_is"] == 0 and out["backup_id"], out
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["code"] == "nothing", "one Undo"


@pytest.mark.parametrize("since", ["moved", "measured"])
def test_undo_refuses_whole_once_the_plan_was_moved_or_measured_since(monkeypatch, tmp_path, disk, since):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    if since == "moved":
        assert _run(mdl.async_reanchor_map("n1", ms.get_map("n1"), cal, origin_x_m=0.6)).get("ok")
    else:
        _run(F.async_write_measured_transform(h, "n1", {"scale_x_m": 8.0, "scale_y_m": 6.4, "floor_id": "main"}))     # Edit → Measure's writer
    was = _everything(h, mdl, ms, cal)
    out = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert out["ok"] is False and out["code"] == "moved_since" and "backup" in out["message"]
    assert _everything(h, mdl, ms, cal) == was, "nothing put back: not one record"


def test_a_scan_with_no_room_to_match_says_so_plainly(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("n1")["room_bounds"] = {}
    p = _preview(h, conn)
    assert p["ok"] is True and p["map_id"] is None and p["rooms"] == [] and p["message"] == _NO_ROOM and p["why"] == "no_room_on_floor"
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "no_room" and out["message"] == "That room is not traced on the plan."
    ms.get_map("n1")["room_bounds"] = {"Den": {"type": "poly", "points": [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]}}
    p = _preview(h, conn)
    assert p["map_id"] is None and [(c["room"], c["suggested"]) for c in p["rooms"]] == [("Den", False)] and "message" not in p, \
        "a room the scan's name doesn't say: offered, not chosen for the owner"
    mdl.data["map_transforms"].pop("n1")
    assert _preview(h, conn, map_id="n1", room="Den")["code"] == "no_scale"


@pytest.mark.parametrize("beyond", [2.5, 3.0, 3.5, 5.0], ids=["2.5m", "3m", "3.5m", "5m"])
def test_a_wall_seen_through_the_doorway_never_refuses_the_room(monkeypatch, tmp_path, disk, beyond):  # noqa: F811
    """Review 2026-12-22 B5: the correction measured the room against the box round every wall end the scan kept, so a
    wall seen through the doorway 3 m or more beyond it refused a good scan ("covers only part of its walls") and said to
    import it again, which could not help. What the scan's room is was decided at its upload, from its walls; the
    correction fits it, whatever was glimpsed beyond."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sm, st = _scan_map(_BAY, walls=_BAY + [[1.0, 2.8 + beyond], [2.6, 2.8 + beyond]])
    ms.data["maps"][-1], mdl.data["map_transforms"]["s1"] = sm, st
    p = _preview(h, conn)
    assert p["ok"] is True and p["room"] == "Kitchen" and p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=0.01), p
    assert _apply(h, conn, outline="rectangle")["ok"] is True


_BED = [[1.2, 0.3], [2.6, 0.3], [2.6, 2.3], [1.2, 2.3]]


def _old_scan(h, mdl, ms, room, record: bool, **scan):
    """The scan as a version before 0.38.382 stored it (no upload check: no room_checked), its one room `room`, its
    walls the kitchen's (_BAY); `record`: its scan record (kept since 2026-12-21) holding those walls, else none."""
    from custom_components.padspan_ha import scan_history as SH
    from custom_components.padspan_ha.const import DATA_SCAN_HISTORY
    sm, st = _scan_map(room, walls=_BAY)
    sm["scan"].pop("room_checked")
    sm["scan"].update(scan)
    ms.data["maps"][-1], mdl.data["map_transforms"]["s1"] = sm, st
    hs = SH.ScanHistoryStore(h)
    A, D = st["scale_x_m"], st["scale_y_m"]
    edges = [[_BAY[i - 1][0] / A, _BAY[i - 1][1] / D, _BAY[i][0] / A, _BAY[i][1] / D] for i in range(len(_BAY))]
    hs.data = {SH.KEY: {"imp_1": {"id": "imp_1", "map_id": "s1", "at": "2026-12-22T10:00:00Z", "s3": {"walls": [{"w": e} for e in edges]}}}} if record else {}
    h.data[DOMAIN][DATA_SCAN_HISTORY] = hs
    return sm


def test_a_scan_stored_before_the_upload_check_whose_one_room_is_the_bed_is_checked_once_and_never_fitted(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review of 0.38.382, B2: the owner's first scan as an earlier version stored it, its one "room" the bed (a third
    of its walls' extent), which 0.38.381 refused. It never went through the upload's check, so the first time it is
    used it gets that check (holds_its_walls) on the walls its record kept, the answer kept on the scan; failing, it
    is as a new upload that fails: no outline, said why, the line-up by hand offered, nothing fitted or changed."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sm = _old_scan(h, mdl, ms, _BED, record=True)
    was = json.loads(_everything(h, mdl, ms, cal))
    for out in (_preview(h, conn), _apply(h, conn, outline="rectangle"), _preview(h, conn)):
        assert out["ok"] is False and out["code"] == "no_outline" and "more of its walls stand outside the outline" in out["message"], out
        assert "by hand" in out["message"]
    assert sm["scan"]["room_checked"] == "stray", "the answer kept"
    now = json.loads(_everything(h, mdl, ms, cal))
    now["maps"]["maps"][-1]["scan"].pop("room_checked")
    assert now == was, "only the answer is written"
    assert _hand_preview(h, conn, {"with": "n1"})["ok"] is True, "the line-up by hand still offered"


@pytest.mark.parametrize("how", ["record", "outline-read-from-walls"])
def test_a_good_scan_stored_before_the_upload_check_passes_it_and_is_fitted_as_before(monkeypatch, tmp_path, disk, how):  # noqa: F811
    """The same check from the other side: an old scan whose outline is its room holds its walls (or was read from them
    by the outline method, which already holds this rule) and is corrected as it always was."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sm = _old_scan(h, mdl, ms, _BAY, record=how == "record", **({"outline": {"closed": True, "gaps": 0, "widest_m": 0.0}} if how != "record" else {}))
    p = _preview(h, conn)
    assert p["ok"] is True and p["fit"]["factor"] == [0.85, 0.8], p
    assert sm["scan"]["room_checked"] is True


@pytest.mark.parametrize("room,refused", [(_BAY, False), (_BED, True)], ids=["good-scan", "bed"])
def test_a_scan_stored_before_scan_records_is_checked_as_0_38_381_checked_it(monkeypatch, tmp_path, disk, room, refused):  # noqa: F811
    """A scan whose walls were kept nowhere (added before scan records, 0.38.369) can't get the upload's check, and a
    good one corrected fine on 0.38.381: it must not start being refused (the owner's rule, 2026-12-28). So it keeps
    0.38.381's own check: the good scan is fitted as before; the bed, which 0.38.381 refused, is still refused so."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sm = _old_scan(h, mdl, ms, room, record=False)
    was = json.loads(_everything(h, mdl, ms, cal))
    for out in (_preview(h, conn), _preview(h, conn)):
        if refused:
            assert out["ok"] is False and out["code"] == "not_the_room" and "Import the scan again" in out["message"], out
        else:
            assert out["ok"] is True and out["fit"]["factor"] == [0.85, 0.8], out
    assert sm["scan"]["room_checked"] == "unknown"
    if refused:
        assert _apply(h, conn, outline="rectangle")["code"] == "not_the_room"
        now = json.loads(_everything(h, mdl, ms, cal))
        now["maps"]["maps"][-1]["scan"].pop("room_checked")
        assert now == was
    else:
        assert _apply(h, conn, outline="rectangle")["ok"] is True


def _bed_dxf(bed: list) -> bytes:
    """A DXF naming no layers (every closed shape a room, every line a wall): a 4.04 x 6.13 m bedroom's walls as lines,
    a 0.9 m doorway in one, and the bed, `bed`, drawn as a closed shape (the owner's first scan as an earlier version
    read it: the bed was the only closed shape, so it was taken for the room)."""
    from tests.test_plan_file_import import _dxf, _ln, _pl
    walls = [((0, 0), (1.0, 0)), ((1.9, 0), (4.04, 0)), ((4.04, 0), (4.04, 6.13)), ((4.04, 6.13), (0, 6.13)), ((0, 6.13), (0, 0))]
    return _dxf([_ln("0", a, b) for a, b in walls] + [_pl("0", bed, closed=True)], units=6)


@pytest.mark.parametrize("bed", [[(1.0, 3.8), (2.7, 3.8), (2.7, 6.1), (1.0, 6.1)], [(0.0, 0.0), (1.7, 0.0), (1.7, 2.3), (0.0, 2.3)],
                                 [(1.2, 2.0), (2.9, 2.0), (2.9, 4.3), (1.2, 4.3)]], ids=["against-a-wall", "in-a-corner", "in-the-middle"])
def test_a_scan_whose_one_room_is_a_piece_of_furniture_has_no_outline_from_its_upload(monkeypatch, tmp_path, disk, bed):  # noqa: F811
    """What the guard was made for, decided where the walls are known: a closed shape holding too little of the walls the
    scan saw is no room (plan_file_import.holds_its_walls, the outline reader's own rule), so the scan is kept with no
    outline, and its correction says why and offers the line-up by hand (which can help; importing it again can't)."""
    from custom_components.padspan_ha import plan_file_import as PF
    from custom_components.padspan_ha import ws_maps as WM
    from tests.test_plan_file_import import _b64
    from tests.test_scale_nudge import _house as _upload_house
    parsed = PF.parse_plan_file(_bed_dxf(bed))
    assert len(parsed["rooms"]) == 1 and PF._area(parsed["rooms"][0]["points_m"]) < 4.0, "the reader alone takes the bed"  # noqa: SLF001
    h, conn, mdl, ms, cal = _upload_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_bed_dxf(bed)), name="Bedroom scan")
    assert out["ok"] is True, out
    rec = ms.get_map(out["map"]["id"])
    assert rec["scan"]["rooms"] == [] and rec["scan"]["outline"] == {"closed": False, "why": "stray"}, rec["scan"]
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id=rec["id"])
    assert p["ok"] is False and p["code"] == "no_outline" and "more of its walls stand outside the outline" in p["message"], p
    assert "by hand" in p["message"] and "Import the scan again" not in p["message"]


def test_a_bedroom_with_a_wall_seen_through_its_doorway_keeps_its_outline_at_upload(monkeypatch, tmp_path, disk):  # noqa: F811
    """The same rule from the other side: the reviewer's bedroom (3 x 4 m, walls by centre lines, a 0.9 m doorway) with
    the far wall of the next room seen through the doorway, near or far, keeps its one room as its outline."""
    from custom_components.padspan_ha import ws_maps as WM
    from tests.test_plan_file_import import _b64, _dxf, _ln
    from tests.test_scale_nudge import _house as _upload_house
    h, conn, mdl, ms, cal = _upload_house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    room = [((0, 0), (1.0, 0)), ((1.9, 0), (3, 0)), ((3, 0), (3, 4)), ((3, 4), (0, 4)), ((0, 4), (0, 0))]
    for beyond in (1.5, 2.5, 3.0, 3.5, 5.0):
        walls = room + [((0.4, -beyond), (2.5, -beyond))]
        out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", name="Bedroom scan",
                    file_base64=_b64(_dxf([_ln("WALL_CENTERLINE", a, b) for a, b in walls], units=6)))
        rec = ms.get_map(out["map"]["id"])
        assert out["ok"] is True and len(rec["scan"]["rooms"]) == 1 and rec["scan"]["outline"]["closed"] is True, (beyond, rec["scan"]["outline"])
        assert rec["scan"]["room_checked"] is True, "checked at its upload: never again at its first use"


def test_a_second_apply_changes_nothing_and_the_first_undo_still_holds(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    after = _everything(h, mdl, ms, cal)
    p = _preview(h, conn, map_id="n1", room="Kitchen", outline="rectangle")
    assert p["already"] is True and p["fit"]["factor"] == pytest.approx([1.0, 1.0], abs=0.001) and p["outline"]["kind"] == "stepped"
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "already" and _everything(h, mdl, ms, cal) == after
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    assert json.loads(_everything(h, mdl, ms, cal)) == before, "the Undo is still the first correction's"


def test_another_room_is_a_warning_said_plainly_and_can_be_corrected_anyway(monkeypatch, tmp_path, disk):  # noqa: F811
    """The kitchen's scan asked of a room of other proportions is matched only by bending the plan to it; asked of a room
    traced as an L, they share too little. Each is a warning with its reason and the rooms to pick from (the owner's
    rule, 2026-12-20: gates inform, they don't block, where there is a backup and an Undo): nothing is written until he
    says to correct it anyway, and then the same backup and Undo hold."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    rb = ms.get_map("n1")["room_bounds"]
    rb["Pantry"] = {"type": "poly", "points": [[0.6, 0.125], [0.7, 0.125], [0.7, 0.5], [0.6, 0.5]]}                 # 1 x 3 m
    rb["Den"] = {"type": "poly", "points": [[0.55, 0.55], [0.9, 0.55], [0.9, 0.7], [0.7, 0.7], [0.7, 0.95], [0.55, 0.95]]}  # an L
    before = json.loads(_everything(h, mdl, ms, cal))
    was = _everything(h, mdl, ms, cal)
    for room, code, says in (("Pantry", "not_this_room", "would stretch the plan"), ("Den", "poor_match", "share only")):
        p = _preview(h, conn, map_id="n1", room=room)
        assert p["ok"] is True and p["warning"]["code"] == code and says in p["warning"]["message"] and room in p["warning"]["message"], p
        assert "correct it anyway" in p["warning"]["message"] and {c["room"] for c in p["rooms"]} == {"Kitchen", "Pantry", "Den"}
        assert p["changes"] and p["fit"]["doubt"], "said in full, as any correction"
        out = _apply(h, conn, room=room, outline="drawn")
        assert out["ok"] is False and out["code"] == code and out["needs"] == "accept_warning", out
        assert _everything(h, mdl, ms, cal) == was, "nothing written until it is accepted"
        out = _apply(h, conn, room=room, outline="drawn", accept_warning=True)
        assert out["ok"] is True, out
        assert mdl.data[S.LEDGER]["n1"]["accepted"] == code and _preview(h, conn)["undo"]["accepted"] == code
        assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
        now = json.loads(_everything(h, mdl, ms, cal))
        assert now == before, [k for k in before if now[k] != before[k]]
    p = _preview(h, conn)
    assert p["room"] == "Kitchen" and "warning" not in p, "the room the scan is of: no warning"
    big = dict(scan_id="s1", map_id="n1", room="Pantry", across="40 m", down="40 m")
    assert _call(S.ws_scan_correct_preview, h, conn, **big)["code"] == "no_fit", "a plan more than four times off is still refused"
    assert _call(S.ws_scan_correct_preview, h, conn, **{**big, "across": "a lot"})["code"] == "size", "and a size that isn't one"


def test_a_room_that_could_lie_either_way_round_is_never_guessed(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: one rectangle can't tell a plan off evenly from one off unevenly with the room a quarter turn
    round. 3.24 x 3.0 m traced on a plan 14 % too big across and 33 % too big down: both ways are plausible, so both
    are said and drawn, nothing is picked, and the plan is corrected only once the owner says which way it lies."""
    assert S.fit_plan(_box(3.24, 3.0), _OFF, (1000, 1000), [[0, 0], [3.24, 0], [3.24, 3.0], [0, 3.0]])["both_ways"] is True
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=[[0, 0], [3.24, 0], [3.24, 3.0], [0, 3.0]])
    mdl.data["map_transforms"]["n1"].update(scale_x_m=11.4, scale_y_m=10.64)
    ms.get_map("n1")["room_bounds"]["Kitchen"]["points"] = [[0.1, 0.125], [0.424, 0.125], [0.424, 0.5], [0.1, 0.5]]
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert p["which_way"] is True and p["turn"] is None and [w["turn"] for w in p["ways"]] == [False, True]
    laid, turned = p["ways"]
    assert laid["factor"] == pytest.approx([1 / 1.14, 1 / 1.33], abs=0.002) and turned["factor"] == pytest.approx([0.812, 0.812], abs=0.002)
    assert all(w["overlay"]["scanned"] and w["overlay"]["drawn"] for w in p["ways"]), "each drawn, to pick from"
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "which_way" and "which way" in out["message"]
    assert json.loads(_everything(h, mdl, ms, cal)) == before
    q = _preview(h, conn, map_id="n1", room="Kitchen", turn=True)
    assert q["which_way"] is False and q["turn"] is True and q["fit"]["factor"] == turned["factor"]
    out = _apply(h, conn, outline="rectangle", turn=False)
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([10.0, 8.0], abs=0.02), out
    assert mdl.data[S.LEDGER]["n1"]["turn"] is False, "the way he said, kept with the correction"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    # A room that can lie only one way is still read without asking.
    h2, conn2, mdl2, ms2, cal2 = _house(monkeypatch, tmp_path, disk)
    p2 = _preview(h2, conn2)
    assert "which_way" not in p2 and "ways" not in p2 and _apply(h2, conn2, outline="rectangle")["ok"] is True


def test_a_receiver_in_a_room_only_the_floors_other_plan_traces_stays(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: a plan's pins are every receiver of its floor that lands on its picture. With a second plan of
    the same floor tracing the hall, the hall's receiver is pinned on n1 too, and was moved with it. It goes only as a
    light does: standing in a room traced on this plan, or in no room where no other plan reaches."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    g1 = ms.get_map("g1")
    g1["floor_id"] = "main"
    g1["room_bounds"] = {"Hall": {"type": "poly", "points": [[0.6, 0.125], [0.9, 0.125], [0.9, 0.875], [0.6, 0.875]]}}
    _run(mdl.async_rederive_map_fracs("n1", ms.get_map("n1")))
    assert [r["source"] for r in ms.get_map("n1")["receivers"]] == ["AA:BB", "CC:DD"], "as the house has it: both pinned on n1"
    p = _preview(h, conn)
    assert p["changes"]["receivers"] == 1 and p["changes"]["devices"] == 1, p["changes"]
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is True and out["moved"]["receivers"] == 1
    pos = mdl.scanner_positions_m()
    assert _xy(pos["AA:BB"]) == pytest.approx(_to(2.0, 2.0), abs=0.002) and _xy(pos["CC:DD"]) == [8.0, 6.0], "the hall's receiver stays in the hall"
    assert _xy(mdl.light_positions_m()["light.hall"]) == [8.0, 2.0]


def test_carry_along_and_the_correction_move_the_same_receivers(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: the correction picked a plan's receivers by its rooms while carry-along moved every receiver
    pinned on it. One rule for both now: the same house, corrected from the scan or moved and carried along, moves the
    same receivers (in a room traced on n1, or in no room where the floor's other plan doesn't reach)."""
    from tests.test_plan_carry import _POSE, _second_plan
    moved = {}
    for path in ("scan", "carry"):
        h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
        _second_plan(mdl, ms)
        before = {s: _xy(v) for s, v in mdl.scanner_positions_m().items()}
        if path == "scan":
            assert _apply(h, conn, outline="rectangle")["ok"] is True
        else:
            assert _run(mdl.async_reanchor_map("n1", ms.get_map("n1"), cal, **_POSE)).get("ok")
            assert _call(PC.ws_plan_carry_apply, h, conn, map_id="n1", kinds=["receivers"])["ok"] is True
        moved[path] = {s for s, v in mdl.scanner_positions_m().items() if _xy(v) != before[s]}
    assert moved["scan"] == moved["carry"] == {"AA:BB", "EE:FF"}, moved


def test_hide_keeps_the_size_note_away_on_the_plans_own_record(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    writes = len(disk.writes)
    assert _call(S.ws_scan_correct_hide_note, h, conn, map_id="n1") == {"ok": True}
    assert ms.get_map("n1")["size_note_hidden"] is True and len(disk.writes) == writes + 1, "saved"
    assert _call(S.ws_scan_correct_hide_note, h, conn, map_id="n1") == {"ok": True} and len(disk.writes) == writes + 1, "once is enough"
    assert _call(S.ws_scan_correct_hide_note, h, conn, map_id="gone")["code"] == "not_found"


def test_hiding_the_size_note_after_a_correction_is_not_an_edit_to_undo(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: Hide wrote onto the plan's record, and Undo took that for an edit and left the plan's
    drawing. Hide is no part of the drawing: Undo puts everything back, and the note stays hidden."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    assert _apply(h, conn, outline="scanned")["ok"] is True
    assert _call(S.ws_scan_correct_hide_note, h, conn, map_id="n1") == {"ok": True}
    out = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert out["ok"] is True and out["left_as_is"] == 0, out
    assert ms.get_map("n1").pop("size_note_hidden") is True, "hidden it stays"
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_undo_after_the_plan_is_edited_leaves_its_drawing_and_puts_back_the_rest(monkeypatch, tmp_path, disk):  # noqa: F811
    """A room traced on the corrected plan since: Undo puts the plan's scale and everything in metres back, and leaves
    the plan's drawing (its record) as it is, saying so; the backup is the full way back."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    t0, before = copy.deepcopy(mdl.map_transform("n1")), json.loads(_everything(h, mdl, ms, cal))
    assert _apply(h, conn, outline="scanned")["ok"] is True
    traced = copy.deepcopy(ms.get_map("n1")["room_bounds"]["Kitchen"])
    rb = copy.deepcopy(ms.get_map("n1")["room_bounds"])
    rb["Pantry"] = {"type": "poly", "points": [[0.6, 0.6], [0.7, 0.6], [0.7, 0.7], [0.6, 0.7]]}
    _run(ms.async_update_map("n1", room_bounds=rb))                                  # Edit → Rooms → Save
    out = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert out["ok"] is True and out["left_as_is"] == 1, out
    assert mdl.map_transform("n1") == t0, "the plan's scale and place back exactly"
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now["fabric"] == before["fabric"] and now["cal"] == before["cal"] and now["zones"] == before["zones"] and now["h3"] == before["h3"]
    m = ms.get_map("n1")
    assert "Pantry" in m["room_bounds"] and m["room_bounds"]["Kitchen"] == traced, "the drawing as it is now: the edit and the scan's outline stay"
    assert S.LEDGER not in mdl.data


def test_undo_after_a_restart_puts_every_record_back(monkeypatch, tmp_path, disk):  # noqa: F811
    """Every store read back from its JSON, as after a restart: the ledger's copies and fingerprints still hold."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    assert _apply(h, conn, outline="scanned")["ok"] is True
    dom = h.data[DOMAIN]
    for st in (mdl, ms, cal, dom[DATA_FABRIC], dom[DATA_SUBZONES], dom[DATA_HOUSE3D]):
        st.data = json.loads(json.dumps(st.data))
    out = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert out["ok"] is True and out["left_as_is"] == 0, out
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_a_correction_that_fails_partway_puts_everything_back(monkeypatch, tmp_path, disk):  # noqa: F811
    """The plan's scale and everything on it already written when the calibration store fails: all of it put back, no
    Undo left behind, and the backup taken first is there."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))

    async def boom(_map_id):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(cal, "async_remap_from_metres", boom)
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "failed" and "put back" in out["message"]
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]
    assert _backups(tmp_path) and _preview(h, conn)["undo"] is None


def test_a_backup_that_fails_changes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import ws_backup
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)

    async def no_backup(*a, **k):
        return None

    monkeypatch.setattr(ws_backup, "_auto_backup", no_backup)
    was = _everything(h, mdl, ms, cal)
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "backup_failed" and _everything(h, mdl, ms, cal) == was


# ═══ by hand (owner, 2026-12-20: "a tool for overlay alignment and maybe tie point to another map") ═══════════════

# The kitchen as it truly is on n1's picture: its 3.4 x 2.4 m from [0.1, 0.125] to [0.5, 0.5], so a spot (x, y) of the
# scan's room is at the plan's fraction (0.1 + x / 8.5, 0.125 + y / 6.4); the scan's own picture is 3.4 x 2.8 m.
_PLAN_AT = lambda x, y: [0.1 + x / 8.5, 0.125 + y / 6.4]  # noqa: E731
_SCAN_AT = lambda x, y: [x / 3.4, y / 2.8]  # noqa: E731
_CORNERS = [(0, 0), (3.4, 0), (3.4, 2.4), (0, 2.4)]
_N1 = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 8.0, "rotation_rad": 0.0}


def _tie(*spots, off=None):
    """Tie points at these spots of the room, each the same spot on the scan and on n1 (`off`: {i: [dx, dy]} a tap
    that missed on the plan, in fractions)."""
    return [[_SCAN_AT(x, y), [a + (off or {}).get(i, [0, 0])[0], b + (off or {}).get(i, [0, 0])[1]]]
            for i, (x, y) in enumerate(spots) for a, b in [_PLAN_AT(x, y)]]


def _hand_preview(h, conn, hand, **kw):
    return _call(S.ws_scan_correct_preview, h, conn, scan_id="s1", hand=hand, **kw)


def _hand_apply(h, conn, hand, map_id=None, **kw):
    return _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id=map_id or hand["with"], hand=hand, **kw)


def test_two_tie_points_give_one_scale_both_ways_and_no_check_yet():
    rel = S.solve_points(_N1, (3.4, 2.8), _tie((0, 0), (3.4, 2.4)))
    # The scan lies on the plan a quarter turn at a time; one scale both ways, by least squares along the diagonal.
    assert rel["scales"] == "one" and rel["why_one"] == "two_points" and rel["quarter"] == 0 and rel["a"] == 0
    assert rel["k"][0] == rel["k"][1] == pytest.approx((3.4 * 2 + 2.4 * 1.5) / (4 * 2 + 3 * 1.5), abs=1e-6)
    assert rel["misses"] == [None, None], "two pairs: nothing to check one against"


def test_three_tie_points_or_more_spread_across_and_down_give_each_direction_its_own():
    for spots in (_CORNERS[:3], _CORNERS, _CORNERS + [(1.7, 0)]):
        rel = S.solve_points(_N1, (3.4, 2.8), _tie(*spots))
        assert rel["scales"] == "two" and rel["k"] == pytest.approx((0.85, 0.8), abs=1e-6) and rel["a"] == 0, spots
        assert all(m is not None for m in rel["misses"])
    # Four corners: each checked against a fit of the other three, which also give each direction its own.
    assert max(S.solve_points(_N1, (3.4, 2.8), _tie(*_CORNERS))["misses"]) < 1e-6
    # Turned and leaning plans read the same: the points say each direction of the picture.
    lean = {**_N1, "shear_rad": 0.04, "rotation_rad": 0.3}
    f = lambda x, y: [(x + y * math.tan(0.04)) / 8.5, y / (6.4 * math.cos(0.04))]  # noqa: E731
    rel = S.solve_points(lean, (3.4, 2.8), [[_SCAN_AT(x, y), [0.1 + f(x, y)[0], 0.125 + f(x, y)[1]]] for x, y in _CORNERS])
    assert rel["scales"] == "two" and rel["k"] == pytest.approx((0.85, 0.8), abs=1e-6) and max(rel["misses"]) < 1e-6


def test_a_scan_lying_a_quarter_turn_round_is_found_without_a_search():
    """The scan's picture with the room's across down it: of the four quarter turns, the one that leaves nothing."""
    pairs = [[[y / 2.8, (3.4 - x) / 3.4], _PLAN_AT(x, y)] for x, y in _CORNERS]
    rel = S.solve_points(_N1, (2.8, 3.4), pairs)
    assert rel["quarter"] == 1 and rel["a"] == pytest.approx(math.pi / 2) and rel["k"] == pytest.approx((0.85, 0.8), abs=1e-6)
    assert max(rel["misses"]) < 1e-6


def test_points_along_one_wall_give_that_direction_and_say_the_other_is_a_guess():
    line = S.solve_points(_N1, (3.4, 2.8), _tie((0, 0), (1.7, 0), (3.4, 0)))
    assert line["guess"] == "down" and line["k"] == pytest.approx((0.85, 0.85), abs=1e-6), "down takes across's: a guess, said"
    side = S.solve_points(_N1, (3.4, 2.8), _tie((0, 0), (0, 1.2), (0, 2.4)))
    assert side["guess"] == "across" and side["k"] == pytest.approx((0.8, 0.8), abs=1e-6)
    both = S.solve_points(_N1, (3.4, 2.8), _tie(*_CORNERS))
    assert both["guess"] is None and both["why_one"] is None


_SPOTS = [*_CORNERS, (1.7, 2.4), (1.7, 0), (0, 1.2), (3.4, 1.2)]       # the corners and the middle of each wall


@pytest.mark.parametrize("bad", range(len(_SPOTS)))
def test_a_bad_tap_shows_by_its_miss_from_the_others(bad):
    """One tap 43 cm off on the plan, wherever it is: each pair's miss is from a fit made without it, so the bad one
    misses by what it is off and can't spread over the good ones; taken out (its tick off), the rest agree, and it is
    still said how far it is from them. Nothing is left out but by the owner."""
    pairs = _tie(*_SPOTS, off={bad: [0.05, 0.0]})
    rel = S.solve_points(_N1, (3.4, 2.8), pairs)
    miss = [round(e * 100, 1) for e in rel["misses"]]
    worst = max(range(len(miss)), key=lambda i: miss[i])
    assert worst == bad and miss[bad] == pytest.approx(42.5, abs=1.5) and all(miss[bad] > 1.5 * e for i, e in enumerate(miss) if i != bad), miss
    assert rel["used"] == len(_SPOTS), "the bad one is pointed out, not dropped"
    off = S.solve_points(_N1, (3.4, 2.8), [[*pr, i != bad] for i, pr in enumerate(pairs)])
    assert off["used"] == len(_SPOTS) - 1 and off["k"] == pytest.approx((0.85, 0.8), abs=1e-6)
    assert off["misses"][bad] == pytest.approx(0.425, abs=0.005) and max(m for i, m in enumerate(off["misses"]) if i != bad) < 1e-6


def test_points_too_close_on_the_scan_say_nothing():
    assert S.solve_points(_N1, (3.4, 2.8), [[[0.5, 0.5], [0.3, 0.3]], [[0.52, 0.51], [0.4, 0.3]]]) is None
    assert S.solve_points(_N1, (3.4, 2.8), _tie((0, 0))) is None


def test_a_measured_map_turns_and_moves_the_scan_only():
    robo = {"origin_x_m": -0.7, "origin_y_m": 0.4, "scale_x_m": 12.0, "scale_y_m": 9.6, "rotation_rad": 0.2}
    # The kitchen truly from (1.3, 1.3), turned 0.1 rad: where the robovac's map has each corner.
    true = lambda x, y: (1.3 + x * math.cos(0.1) - y * math.sin(0.1), 1.3 + x * math.sin(0.1) + y * math.cos(0.1))  # noqa: E731
    pairs = [[_SCAN_AT(x, y), list(S._frac(robo, true(x, y)))] for x, y in _CORNERS]  # noqa: SLF001
    rig = S.solve_rigid((3.4, 2.8), robo, pairs)
    assert rig["rotation_rad"] == pytest.approx(0.1, abs=1e-6) and rig["origin"] == pytest.approx((1.3, 1.3), abs=1e-6)
    assert max(rig["misses"]) < 1e-6
    assert S.solve_rigid((3.4, 2.8), robo, pairs[:2])["misses"] == [None, None]


def test_tie_points_on_one_spot_of_a_measured_map_say_nothing():
    """Review 2026-12-20: two taps on one spot of the robovac's map gave it a size of 0 ("-100 %") and still placed the
    scan. Points must be apart on both maps."""
    robo = {"origin_x_m": -0.7, "origin_y_m": 0.4, "scale_x_m": 12.0, "scale_y_m": 9.6, "rotation_rad": 0.2}
    assert S.solve_rigid((3.4, 2.8), robo, [[[0.1, 0.1], [0.5, 0.5]], [[0.9, 0.9], [0.5, 0.5]]]) is None


def test_the_overlay_from_the_fit_is_the_fit(monkeypatch, tmp_path, disk):  # noqa: F811
    """Opened on a plan whose room the fit reads, the overlay starts where the fit is; sent as it is, it is the same
    correction, through the same preview."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    auto = _preview(h, conn, map_id="n1", room="Kitchen", outline="rectangle")
    start = _hand_preview(h, conn, {"with": "n1"}, map_id="n1", room="Kitchen")
    assert start["ok"] is True and "fit" not in start and [m["id"] for m in start["maps"]] == ["n1"]
    ov = start["hand"]["overlay"]
    assert ov["factor"] == [0.85, 0.8] and abs(ov["turn_rad"]) < 1e-6 and ov["at"] == pytest.approx([0.3, 0.3125], abs=1e-4)
    p = _hand_preview(h, conn, {"with": "n1", "overlay": ov}, map_id="n1", room="Kitchen", outline="rectangle")
    assert p["ok"] is True and p["fit"]["how"] == "hand" and p["fit"]["factor"] == [0.85, 0.8]
    assert p["fit"]["plan_m"]["new"] == pytest.approx(auto["fit"]["plan_m"]["new"], abs=0.001) and p["changes"] == auto["changes"]
    assert p["kept"] == auto["kept"]
    assert p["outline"]["options"] == auto["outline"]["options"] and p["shift_m"] == pytest.approx(auto["shift_m"], abs=0.01)
    assert p["fit"]["room_m"]["scan"] == pytest.approx([3.4, 2.4], abs=0.002)


def test_a_hand_line_up_is_refused_when_it_isnt_readable_and_writes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    was, writes = _everything(h, mdl, ms, cal), len(disk.writes)
    ov = {"factor": [0.85, 0.8], "turn_rad": 0.0, "at": [0.3, 0.3]}
    bad = [({"with": "nope"}, "no_map"), ({"with": "g1"}, "no_map"),                            # not there; another floor
           ({"with": "s1"}, "no_map"),                                                           # the scan itself
           ({"with": "n1", "overlay": {**ov, "factor": [5.0, 0.8]}}, "hand_size"),
           ({"with": "n1", "overlay": {**ov, "factor": [0.2, 0.8]}}, "hand_size"),
           ({"with": "n1", "overlay": {**ov, "turn_rad": float("nan")}}, "hand"),
           ({"with": "n1", "overlay": {**ov, "at": [float("inf"), 0.3]}}, "hand"),
           ({"with": "n1", "overlay": {**ov, "factor": ["0.85", 0.8]}}, "hand"),
           ({"with": "n1", "pairs": [[[0.1, 0.1], [3.0, 0.2]], [[0.9, 0.9], [0.5, 0.5]]]}, "hand"),   # a point off the picture
           ({"with": "n1", "pairs": [[[0.5, 0.5], [0.3, 0.3]], [[0.51, 0.5], [0.4, 0.3]]]}, "close"),
           ({"with": "n1", "pairs": [[[0.0, 0.0], [0.1, 0.1]], [[1.0, 1.0], [0.9, 0.9]]] * 13}, "hand"),   # too many
           ({"with": "n1", "pairs": [[[0.0, 0.0], [0.1, 0.1]], [[1.0, 0.0], [0.112, 0.1]]]}, "hand_size")]   # the plan 28 x too big
    for hand, code in bad:
        for out in (_hand_preview(h, conn, hand), _hand_apply(h, conn, hand, map_id=hand["with"] if hand["with"] != "nope" else "n1")):
            assert out["ok"] is False and out["code"] == code, (hand, out)
    out = _hand_apply(h, conn, {"with": "n1", "overlay": ov}, map_id="g1")
    assert out["ok"] is False and out["code"] == "no_map", "the map pressed for is the map lined up with"
    assert _hand_apply(h, conn, {"with": "n1"})["code"] == "hand_empty", "nothing lined up yet: nothing to correct"
    assert _everything(h, mdl, ms, cal) == was and len(disk.writes) == writes


def test_tie_points_correct_the_plan_with_the_same_backup_carry_and_undo(monkeypatch, tmp_path, disk):  # noqa: F811
    """Four corners tapped on the scan and on the plan: the plan's two scales, everything on it to its same spot on the
    picture, a backup first, the robovac's points staying, and one Undo putting every record back."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    pts0 = copy.deepcopy({p["id"]: p for p in cal.data["points"]})
    hand = {"with": "n1", "pairs": _tie(*_CORNERS)}
    p = _hand_preview(h, conn, hand, map_id="n1", room="Kitchen")
    assert p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=1e-4) and p["hand"]["scales"] == "two" and max(p["hand"]["misses_cm"]) < 0.1
    assert p["changes"]["receivers"] == 1 and p["kept"] == {"robovac_points": 1} and p["outline"]["chosen"] is None
    assert _hand_apply(h, conn, hand, room="Kitchen")["code"] == "pick_outline", "a room traced on the plan: its outline is chosen first"
    out = _hand_apply(h, conn, hand, room="Kitchen", outline="rectangle")
    assert out["ok"] is True and out["moved"] == {"rooms": 1, "receivers": 1, "points": 2, "devices": 2, "walls": 1, "beacons": 1, "zones": 2,
                                                  "furniture": 1, "openings": 1}, out
    bk = {b["id"]: b for b in _backups(tmp_path)}
    assert out["backup_id"] in bk and bk[out["backup_id"]]["stores"][MODEL_STORE_KEY]["map_transforms"]["n1"]["scale_x_m"] == 10.0
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"], t["origin_x_m"], t["origin_y_m"]] == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.001)
    assert _xy(mdl.scanner_positions_m()["AA:BB"]) == pytest.approx(_to(2.0, 2.0), abs=0.002)
    assert _near(mdl.room_geometry_m()["Kitchen"]["points_m"], [[1.3, 1.3], [4.7, 1.3], [4.7, 3.7], [1.3, 3.7]], 0.002)
    assert {p["id"]: p for p in cal.data["points"]}["cp_r"] == pts0["cp_r"], "the robovac's point stays"
    st = mdl.map_transform("s1")
    assert (st["scale_x_m"], st["scale_y_m"]) == (3.4, 2.8) and (st["origin_x_m"], st["origin_y_m"]) == pytest.approx((1.3, 1.3), abs=0.002)
    led = mdl.data[S.LEDGER]["n1"]
    assert led["hand"] == {"with": "n1", "via": "points", "pairs": [[list(a), list(b), True] for a, b in hand["pairs"]],
                           "map": {"id": "n1", "picture": led["hand"]["map"]["picture"], "robot_map_id": None}}
    assert led["backup_id"] == out["backup_id"]
    info = _preview(h, conn)["undo"]
    assert info["map_id"] == "n1" and info["hand"] == {**led["hand"], "changed": False}, "the tie points kept, so the card can open them again"
    back = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert back["ok"] is True and back["left_as_is"] == 0, back
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_an_overlay_corrects_a_plan_with_no_room_traced(monkeypatch, tmp_path, disk):  # noqa: F811
    """No room traced: nothing for the fit to read, but the owner can still lay the scan over the plan. The plan's
    scales and origin change, its drawing keeps its rooms (none), everything on it stays on its spot."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("n1")["room_bounds"] = {}
    before = json.loads(_everything(h, mdl, ms, cal))
    assert _preview(h, conn)["message"] == _NO_ROOM
    start = _hand_preview(h, conn, {"with": "n1"})
    assert start["hand"]["overlay"] == {"factor": [1.0, 1.0], "turn_rad": 0.0, "at": [0.5, 0.5]}, "no fit and the scan nowhere yet: the picture's middle"
    ov = {"factor": [0.85, 0.8], "turn_rad": 0.0, "at": [0.3, 0.3125]}
    p = _hand_preview(h, conn, {"with": "n1", "overlay": ov})
    assert p["ok"] is True and p["room"] is None and p["outline"]["options"] == [] and p["fit"]["factor"] == [0.85, 0.8]
    out = _hand_apply(h, conn, {"with": "n1", "overlay": ov})
    assert out["ok"] is True and out["room"] is None, out
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"], t["origin_x_m"], t["origin_y_m"]] == pytest.approx([8.5, 6.4, 0.45, 0.5], abs=0.001)
    assert ms.get_map("n1")["room_bounds"] == {}
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def _measured_maps(h, mdl, ms):
    """A robovac's map (imported: its picture's name says so) and another room scan of the kitchen, both on the main floor."""
    for mid, name, extra in (("rv1", "Robovac map", {"image": {"filename": "rv1.png", "original_filename": "vacuum_map.png", "width": 500, "height": 400}}),
                             ("s2", "Kitchen again", {"kind": "scan", "image": {"filename": "s2.png", "original_filename": "room-scan.png", "width": 500, "height": 400},
                                                      "scan": {"rooms": [{"name": "Kitchen", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}], "corners": [],
                                                               "room_checked": True}})):
        ms.data["maps"].append({"id": mid, "name": name, "floor_id": "main", "room_bounds": {}, "receivers": [], "beacons": [], "lights": [], **extra})
    mdl.data["map_transforms"]["rv1"] = {"origin_x_m": -0.7, "origin_y_m": 0.4, "scale_x_m": 12.0, "scale_y_m": 9.6, "rotation_rad": 0.2,
                                        "shear_rad": 0.0, "floor_id": "main"}
    mdl.data["map_transforms"]["s2"] = {"origin_x_m": 0.5, "origin_y_m": 0.8, "scale_x_m": 5.0, "scale_y_m": 4.0, "rotation_rad": -0.05,
                                        "floor_id": "main", "origin_anchored": True}     # the kitchen scanned again, with the hall door


@pytest.mark.parametrize("other", ["rv1", "s2"])
def test_tied_to_a_measured_map_only_the_scan_moves_and_no_size_changes(monkeypatch, tmp_path, disk, other):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _measured_maps(h, mdl, ms)
    before = json.loads(_everything(h, mdl, ms, cal))
    kinds = {m["id"]: m["kind"] for m in _preview(h, conn)["maps"]}
    assert kinds == {"n1": "plan", "rv1": "robovac", "s2": "scan"}
    true = lambda x, y: (1.3 + x * math.cos(0.1) - y * math.sin(0.1), 1.3 + x * math.sin(0.1) + y * math.cos(0.1))  # noqa: E731
    hand = {"with": other, "pairs": [[_SCAN_AT(x, y), list(S._frac(mdl.map_transform(other), true(x, y)))] for x, y in _CORNERS]}  # noqa: SLF001
    assert _hand_preview(h, conn, {"with": other, "overlay": {"factor": [1.0, 1.0], "turn_rad": 0.0, "at": [0.5, 0.5]}})["code"] == "measured"
    p = _hand_preview(h, conn, hand)
    assert p["ok"] is True and p["fit"]["how"] == "placed" and p["changes"] == {} and p["hand"]["mode"] == "place"
    assert p["fit"]["turned_deg"] == pytest.approx(math.degrees(0.1), abs=0.05) and max(p["hand"]["misses_cm"]) < 0.1
    sizes = {k: (v["scale_x_m"], v["scale_y_m"]) for k, v in mdl.data["map_transforms"].items()}
    others = {k: copy.deepcopy(v) for k, v in mdl.data["map_transforms"].items() if k != "s1"}
    out = _hand_apply(h, conn, hand)
    assert out["ok"] is True and out["moved"] == {} and out["placed"]["with"] in ("Robovac map", "Kitchen again"), out
    assert {k: (v["scale_x_m"], v["scale_y_m"]) for k, v in mdl.data["map_transforms"].items()} == sizes, "no map's size changed"
    assert {k: v for k, v in mdl.data["map_transforms"].items() if k != "s1"} == others, "nothing but the scan moved"
    st = mdl.map_transform("s1")
    assert (st["origin_x_m"], st["origin_y_m"], st["rotation_rad"]) == pytest.approx((1.3, 1.3, 0.1), abs=1e-4)
    assert _everything(h, mdl, ms, cal) != json.dumps(before, sort_keys=True)
    info = _preview(h, conn)["undo"]
    assert info["map_id"] == "s1" and info["lined_up_with"] in ("Robovac map", "Kitchen again"), info
    assert _hand_apply(h, conn, hand)["code"] == "already"
    back = _call(S.ws_scan_correct_undo, h, conn, map_id="s1")
    assert back["ok"] is True and back["left_as_is"] == 0, back
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_a_robovacs_linked_map_counts_as_measured(monkeypatch, tmp_path, disk):  # noqa: F811
    from types import SimpleNamespace

    from custom_components.padspan_ha import vacuum_import as vi
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _measured_maps(h, mdl, ms)
    ms.get_map("rv1")["image"]["original_filename"] = "robot.png"
    assert {m["id"]: m["kind"] for m in _preview(h, conn)["maps"]}["rv1"] == "plan"
    h.data[DOMAIN][vi.DATA_VACUUM] = SimpleNamespace(data={"link": {"map_id": "rv1"}})
    assert {m["id"]: m["kind"] for m in _preview(h, conn)["maps"]}["rv1"] == "robovac"


# ═══ the owner's picks, 2026-12-20: size and stretch apart, check points, corners, a measured map's size and identity ═══

def test_size_and_stretch_are_said_apart_and_a_stretch_under_three_percent_is_one_scale():
    from custom_components.padspan_ha.plan_ai import SCALE_AXES_AGREE
    said = S.size_said([1 / 1.14, 1 / 1.33])
    assert said["overall"] == pytest.approx(0.812, abs=0.001) and said["stretch"] == pytest.approx(1.1667, abs=0.001)
    assert said["stretched"] is True and said["rooms"] == 1, "drawn 17 % too tall, from one room"
    assert S.size_said([0.85, 0.84])["stretched"] is False and S._axes_agree() == SCALE_AXES_AGREE == 0.03  # noqa: SLF001
    # Tie points that say two scales within 3 % of each other: one scale, the plan's size alone.
    f = lambda x, y: [0.1 + x / 8.5, 0.125 + y / 6.688]  # noqa: E731  (the plan 15 % too big across, 16.4 % down)
    rel = S.solve_points(_N1, (3.4, 2.8), [[_SCAN_AT(x, y), f(x, y)] for x, y in _CORNERS])
    assert rel["scales"] == "one" and rel["why_one"] == "agree" and rel["k"][0] == rel["k"][1]
    assert math.sqrt(0.85 * 0.836) == pytest.approx(rel["k"][0], abs=0.003)
    assert S.solve_points(_N1, (3.4, 2.8), _tie(*_CORNERS))["scales"] == "two", "6 % apart: two"
    # Laid over the plan and stretched 1.2 % more one way than the other: one scale too, as the card says.
    fit = S.hand_fit(_N1, (1000, 800), _BAY, S._overlay_rel(_N1, _BAY, {"factor": (0.85, 0.84), "turn_rad": 0.0, "at": (0.3, 0.3125)}))  # noqa: SLF001
    assert fit["factor"][0] == fit["factor"][1] == pytest.approx(math.sqrt(0.85 * 0.84), abs=1e-4) and fit["hand"]["why_one"] == "agree"


def test_a_check_point_is_left_out_of_the_fit_and_said_by_its_miss():
    pairs = _tie(*_CORNERS, (1.7, 2.4), off={4: [0.0047, 0.0]})                   # the check point 4 cm off
    pairs[4] = [*pairs[4], "check"]
    rel = S.solve_points(_N1, (3.4, 2.8), pairs)
    assert rel["used"] == 4 and rel["k"] == pytest.approx((0.85, 0.8), abs=1e-6), "the check point plays no part in the fit"
    assert rel["misses"][4] == pytest.approx(0.04, abs=0.002) and max(rel["misses"][:4]) < 1e-6
    assert S._hand_in({"with": "n1", "pairs": pairs})["pairs"][4][2] == "check"  # noqa: SLF001
    with pytest.raises(S.Refused):
        S._hand_in({"with": "n1", "pairs": [[*pairs[0][:2], "maybe"], pairs[1]]})  # noqa: SLF001


def test_a_measured_map_that_disagrees_on_size_is_said_and_never_applied(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _measured_maps(h, mdl, ms)
    rv = mdl.map_transform("rv1")
    for big, said in ((1.06, 6.0), (1.02, None)):
        true = lambda x, y: (1.3 + big * x, 1.3 + big * y)  # noqa: E731,B023
        hand = {"with": "rv1", "pairs": [[_SCAN_AT(x, y), list(S._frac(rv, true(x, y)))] for x, y in _CORNERS]}  # noqa: SLF001
        p = _hand_preview(h, conn, hand)
        assert p["ok"] is True and p["hand"].get("size_off_pct") == (pytest.approx(said, abs=0.2) if said else None), p["hand"]
        assert p["fit"]["how"] == "placed" and p["changes"] == {}, "a size said, never applied"


def test_each_picture_offers_its_corners_to_snap_to(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _measured_maps(h, mdl, ms)
    start = _hand_preview(h, conn, {"with": "n1"}, map_id="n1", room="Kitchen")["hand"]["corners"]
    scan = ms.get_map("s1")["scan"]
    assert sorted(map(tuple, start["scan"])) == sorted({(round(x, 4), round(y, 4)) for x, y in scan["corners"] + scan["rooms"][0]["points"]})
    assert sorted(map(tuple, start["other"])) == sorted({(0.1, 0.125), (0.5, 0.125), (0.5, 0.5), (0.1, 0.5)}), "the plan's traced room"
    assert _hand_preview(h, conn, {"with": "rv1"})["hand"]["corners"]["other"] == [], "a robovac's map with no rooms of its own: free taps"
    _run(h.data[DOMAIN][DATA_FABRIC].async_correct_room("main", "Robot den", {"type": "poly", "points_m": [[2, 5], [4, 5], [4, 7]]},
                                                         committed_by="external_import"))
    got = _hand_preview(h, conn, {"with": "rv1"})["hand"]["corners"]["other"]
    assert len(got) == 3 and got[0] == pytest.approx(list(S._frac(mdl.map_transform("rv1"), (2, 5))), abs=1e-4), "its own rooms' corners"  # noqa: SLF001


def test_a_line_up_with_the_robovacs_map_says_when_that_map_has_changed(monkeypatch, tmp_path, disk):  # noqa: F811
    from types import SimpleNamespace

    from custom_components.padspan_ha import vacuum_import as vi
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _measured_maps(h, mdl, ms)
    link = {"map_id": "rv1", "robot_map_id": "robot-map-7"}
    h.data[DOMAIN][vi.DATA_VACUUM] = SimpleNamespace(data={"link": link})
    true = lambda x, y: (1.3 + x, 1.3 + y)  # noqa: E731
    hand = {"with": "rv1", "pairs": [[_SCAN_AT(x, y), list(S._frac(mdl.map_transform("rv1"), true(x, y)))] for x, y in _CORNERS]}  # noqa: SLF001
    assert _hand_apply(h, conn, hand)["ok"] is True
    led = mdl.data[S.LEDGER]["s1"]["hand"]
    assert led["map"]["robot_map_id"] == "robot-map-7" and led["map"]["id"] == "rv1" and "placement" in led["map"], "kept against the robovac's map"
    assert _preview(h, conn)["undo"]["hand"]["changed"] is False
    link["robot_map_id"] = "robot-map-8"                                     # the robovac mapped the floor again
    assert _preview(h, conn)["undo"]["hand"]["changed"] is True
    link["robot_map_id"] = "robot-map-7"
    mdl.data["map_transforms"]["rv1"]["origin_x_m"] += 0.5                  # or its map was lined up again
    assert _preview(h, conn)["undo"]["hand"]["changed"] is True


def test_the_commands_are_an_administrators_and_registered():
    from custom_components.padspan_ha import websocket as W
    src = open(W.__file__, encoding="utf-8").read()
    assert "scan_correct" in src
    assert S.WS_COMMANDS == (S.ws_scan_correct_preview, S.ws_scan_correct_apply, S.ws_scan_correct_undo, S.ws_scan_correct_hide_note)


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_panel_card_and_the_size_note():
    """tests/js/scan_correct.mjs: the card and the note through the real Mapping view, against a fake server."""
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_correct.mjs"), str(_WWW)], capture_output=True, text=True, timeout=180)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert len(out["cases"]) >= 60 and not out["failures"], json.dumps(out["failures"], indent=1)


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_panel_line_up_by_hand():
    """tests/js/scan_lineup.mjs: the overlay's maths, the tie points and their misses, the floor's maps, what a line-up
    sends, through the real Mapping view, against a fake server."""
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_lineup.mjs"), str(_WWW)], capture_output=True, text=True, timeout=180)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert len(out["cases"]) >= 55 and not out["failures"], json.dumps(out["failures"], indent=1)


# ═══ review 2026-12-21 ═════════════════════════════════════════════════════════

def test_a_scan_with_no_placement_is_refused_plainly_never_with_a_type_error(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review C8: the box round a scan's walls needs its size; with no placement it is refused in the module's own words
    ("This room scan has no size."), as the check and the line-up by hand are."""
    sm, _t = _scan_map(_BAY)
    for t in (None, {}, {"scale_x_m": None, "scale_y_m": 2.8}):
        with pytest.raises(S.Refused) as err:
            S._walls_box(sm, t)  # noqa: SLF001
        assert err.value.code == "not_scan" and str(err.value) == "This room scan has no size.", t
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("s1")["scan"].update(rooms=[], source="dxf")
    del mdl.data["map_transforms"]["s1"]
    for p in (_preview(h, conn), _hand_preview(h, conn, {"with": "n1"})):
        assert p["ok"] is False and p["code"] == "not_scan" and p["message"] == "This room scan has no size.", p


def _l_room_usdz(partition: bool = False) -> bytes:
    """A RoomPlan USDZ of one L-shaped room, 7 x 6 m with a 3.5 x 3 m corner out of it (its notch's two walls, 6.5 m,
    inside the rectangle round it), whose floor mesh doesn't close into one ring: its floor is only that rectangle.
    `partition`: a wall across it besides (two rooms)."""
    import io
    import zipfile

    from tests.test_roomplan_import import _floor_tf, _surface, _usd_matrix, _usdz, _wall_tf
    L = [(0, 0), (7, 0), (7, 3), (3.5, 3), (3.5, 6), (0, 6)]
    edges = [(L[i], L[(i + 1) % len(L)]) for i in range(len(L))] + ([((0, 3), (3.5, 3))] if partition else [])
    walls = [_surface({"wall": {}}, _wall_tf((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))),
                      [math.dist(a, b), 2.5, 0]) for a, b in edges]
    buf = io.BytesIO(_usdz({"walls": walls}, forms=("Parametric",)))
    pts = ", ".join(f"({x - 3.5}, {y - 3.0}, 0.0)" for x, y in L)
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("assets/Parametric/Floors/Floor0.usda",
                   '#usda 1.0\ndef Xform "Floor0" (\n    customData = {\n        string Category = "Floor"\n        string UUID = "F-1"\n    }\n)\n{\n'
                   '    def Mesh "Floor0"\n    {\n        int[] faceVertexIndices = []\n'
                   f"        point3f[] points = [{pts}]\n        matrix4d xformOp:transform = {_usd_matrix(_floor_tf(3.5, 3.0))}\n    }}\n}}\n")
    return buf.getvalue()


def test_a_picked_l_shaped_room_whose_floor_is_only_its_rectangle_is_one_room():
    """Review C7: an L-shaped room's USDZ whose floor mesh didn't close has only the rectangle round it for a floor, and
    its own notch walls stand inside that rectangle: no evidence of partitions, so a room picked for it may take it (its
    walls' own ring is its outline for the check). A wall across it besides is still two rooms."""
    from custom_components.padspan_ha import roomplan_import as RP
    parsed = RP.parse_roomplan(_l_room_usdz())
    room = parsed["rooms"][0]
    assert room.get("boxed") is True and len(room["points_m"]) == 4, room
    frame = RP.plan_frame(parsed)
    assert frame["rooms"][0]["boxed"] is True and RP.one_room(frame) is True
    assert RP.one_room({**frame, "rooms": [{k: v for k, v in frame["rooms"][0].items() if k != "boxed"}]}) is False, \
        "the rectangle as the room's own outline: its notch walls read as partitions"
    assert RP.one_room(RP.plan_frame(RP.parse_roomplan(_l_room_usdz(partition=True)))) is False
