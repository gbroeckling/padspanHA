"""A room scan corrects its floor plan's scale (scan_correct.py, 2026-12-18; the owner: "Get the lidar data and correct
the room").

A LiDAR scan is in true metres; a plan's scale is often a guess. The scan is matched to the room traced on a plan of its
floor, says how far off the plan is, and on the owner's press the plan takes the scale the room says while everything
on it stays on its spot of the picture. Held here: the fit reads a room as a rectangle from its walls, so a bay the
scanner put out does not move a side; each direction measured apart when the room's walls run along the picture's
edges, one scale for both otherwise; the preview writes nothing; apply takes a backup first and moves each kind of thing
on the plan to its same picture spot, readings untouched; points the robovac recorded stay where its own map put them;
one Undo puts every record back, and refuses whole once the plan was moved or measured since; a plan with no matching
room says so. A made-up house only: no real house data.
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


def _scan_map(pts: list, name: str = "Kitchen scan", floor: str = "main", walls: list | None = None) -> tuple[dict, dict]:
    """A room scan as ws_maps_scan_create stores it: the outline in fractions of its picture, the walls' ends (`walls`,
    else the outline's corners), its placement its size."""
    walls = walls or pts
    across, down = max(p[0] for p in walls), max(p[1] for p in walls)
    m = {"id": "s1", "name": name, "kind": "scan", "floor_id": floor, "image": {"filename": "room-scan.png", "width": 340, "height": 280},
         "updated": "2026-12-18", "room_bounds": {}, "receivers": [], "beacons": [], "lights": [],
         "scan": {"rooms": [{"name": "Kitchen", "points": [[round(x / across, 4), round(y / down, 4)] for x, y in pts]}],
                  "corners": [[round(x / across, 4), round(y / down, 4)] for x, y in walls]}}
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


def _apply(h, conn, **kw):
    return _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", room="Kitchen", **kw)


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
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is True and out["moved"] == {"rooms": 1, "receivers": 1, "points": 2, "devices": 2, "walls": 1, "beacons": 1, "zones": 2,
                                                  "furniture": 1, "openings": 1}, out
    bk = _backups(tmp_path)
    assert bk and bk[-1]["id"] == out["backup_id"] and "from a room scan" in bk[-1]["note"]
    assert bk[-1]["stores"][MODEL_STORE_KEY]["map_transforms"]["n1"]["scale_x_m"] == 10.0, "a backup first, of the house as it was"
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
    assert p["ok"] is True and p["map_id"] is None and p["rooms"] == [] and p["message"] == S.NO_ROOM
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "no_room" and out["message"] == "That room is not traced on the plan."
    ms.get_map("n1")["room_bounds"] = {"Den": {"type": "poly", "points": [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]}}
    p = _preview(h, conn)
    assert p["map_id"] is None and [(c["room"], c["suggested"]) for c in p["rooms"]] == [("Den", False)] and "message" not in p, \
        "a room the scan's name doesn't say: offered, not chosen for the owner"
    mdl.data["map_transforms"].pop("n1")
    assert _preview(h, conn, map_id="n1", room="Den")["code"] == "no_scale"


def test_a_scan_whose_one_room_is_a_piece_of_furniture_is_refused(monkeypatch, tmp_path, disk):  # noqa: F811
    """The owner's first scan, read by an earlier version: its one "room" was the bed, a third of its walls' extent."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sm, st = _scan_map([[1.2, 0.3], [2.6, 0.3], [2.6, 2.3], [1.2, 2.3]], walls=_BAY)
    ms.data["maps"][-1], mdl.data["map_transforms"]["s1"] = sm, st
    was = _everything(h, mdl, ms, cal)
    for out in (_preview(h, conn), _apply(h, conn, outline="rectangle")):
        assert out["ok"] is False and out["code"] == "not_the_room" and "Import the scan again" in out["message"]
    assert _everything(h, mdl, ms, cal) == was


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


def test_a_backup_that_fails_changes_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import ws_backup
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)

    async def no_backup(*a, **k):
        return None

    monkeypatch.setattr(ws_backup, "_auto_backup", no_backup)
    was = _everything(h, mdl, ms, cal)
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is False and out["code"] == "backup_failed" and _everything(h, mdl, ms, cal) == was


def test_the_commands_are_an_administrators_and_registered():
    from custom_components.padspan_ha import websocket as W
    src = open(W.__file__, encoding="utf-8").read()
    assert "scan_correct" in src
    assert S.WS_COMMANDS == (S.ws_scan_correct_preview, S.ws_scan_correct_apply, S.ws_scan_correct_undo)


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_panel_card_and_the_size_note():
    """tests/js/scan_correct.mjs: the card and the note through the real Mapping view, against a fake server."""
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_correct.mjs"), str(_WWW)], capture_output=True, text=True, timeout=180)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert len(out["cases"]) >= 30 and not out["failures"], json.dumps(out["failures"], indent=1)
