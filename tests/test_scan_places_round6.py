"""Scans of one place, the two choices after round 5's live check (2026-12-28), on the safe side ("calibration is
sacred"; a scan that isn't lined up takes no part). Made-up scans only (no real house's data):
  - a scan its upload fitted, whose plan was moved to another floor since, is no placement for a LiDAR walk until it is
    lined up on that floor (line_up_here, its own words); lined up there again, it is
  - Place it moves every scan of the place that lines up and leaves one that won't where it is (round 3's test, changed
    to it: tests/test_scan_places_round3.py)
"""
from __future__ import annotations

from custom_components.padspan_ha import lidar_walk as LW
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import scan_lofts as SL
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_lidar_walk import PHONE, _walk_house
from tests.test_plan_build import _call


def _start(h, conn, sid):
    return _call(LW.ws_walk_start, h, conn, map_id=sid, device_id=PHONE)


def test_a_fitted_scan_moved_to_another_floor_waits_for_its_line_up_there_before_a_walk(monkeypatch, tmp_path, disk):  # noqa: F811
    """Its upload fitted it to the kitchen; its plan is then moved upstairs. A walk on it is refused with its own words
    (line it up on this floor first), the arkit block saying it isn't placed; lined up there (a nudge of 3 cm), the walk
    starts."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    sid = up["map"]["id"]
    _call(WM.ws_maps_update, h, conn, map_id=sid, floor_id="upper")
    assert ms.get_map(sid)["floor_id"] == "upper" and ms.get_map(sid)["scan"]["floor_pose"] == SL.pose(mdl.map_transform(sid))
    got = _start(h, conn, sid)
    assert got["error"] == "line_up_here" and "line it up on this floor first" in got["message"], got
    now = _run(SH.async_arkit_now(h, sid))
    assert now["placed"] is False and now["line_up_here"] is True
    t = mdl.map_transform(sid)
    mdl.data["map_transforms"][sid] = {**t, "origin_x_m": t["origin_x_m"] + 0.03}      # lined up on its new floor
    assert _run(SH.async_arkit_now(h, sid))["placed"] == "hand"
    assert _start(h, conn, sid).get("walk_id"), "the walk starts"
    # Moved back to the floor it was added to: placed as before.
    _call(WM.ws_maps_update, h, conn, map_id=sid, floor_id="main")
    assert "line_up_here" not in _run(SH.async_arkit_now(h, sid))


def test_a_scan_lined_up_before_it_was_moved_to_another_floor_waits_for_a_line_up_there_too(monkeypatch, tmp_path, disk):  # noqa: F811
    """Lined up by hand on the kitchen's floor, then moved upstairs: that line-up was the other floor's. Refused until it
    is lined up again upstairs. A plan moved before PadSpan kept where it stood at the move (no floor_pose) counts a
    line-up since its upload."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    sid = up["map"]["id"]
    t = mdl.map_transform(sid)
    mdl.data["map_transforms"][sid] = {**t, "origin_x_m": t["origin_x_m"] + 0.03}
    _call(WM.ws_maps_update, h, conn, map_id=sid, floor_id="upper")
    assert _start(h, conn, sid)["error"] == "line_up_here"
    t = mdl.map_transform(sid)
    mdl.data["map_transforms"][sid] = {**t, "origin_y_m": t["origin_y_m"] + 0.03}
    assert _start(h, conn, sid).get("walk_id")
    ms.get_map(sid)["scan"].pop("floor_pose")
    assert _run(SH.async_arkit_now(h, sid))["placed"] == "hand", "moved since its upload: lined up"


def test_an_unfitted_scan_moved_to_another_floor_is_still_not_placed(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    sid = up["map"]["id"]
    ms.get_map(sid)["scan"]["placed"] = {"fit": False}
    _call(WM.ws_maps_update, h, conn, map_id=sid, floor_id="upper")
    assert _start(h, conn, sid)["error"] == "not_placed"


def test_a_floors_move_carries_where_a_moved_scan_stood_so_it_still_waits_for_its_line_up():
    """Pure: the floor's move takes the scan's plan with it, and where it stood at its move to this floor (floor_pose)
    with it: still not lined up since."""
    from custom_components.padspan_ha import floor_stack as FS
    before = {"origin_x_m": 1.4, "origin_y_m": 1.0, "rotation_rad": 0.0, "scale_x_m": 4.0, "scale_y_m": 3.0, "shear_rad": 0.0}
    move = (0.0, (0.0, 0.0), (-0.4, 0.0))
    after = SH.compose(before, *move)
    carried = FS._moved_pose(SL.pose(before), before, after, move)
    rec = {"placement": dict(before), "floor_id": "main"}
    assert SH._lined_up_here(rec, {"floor_pose": carried}, after) is False
    assert SH._lined_up_here(rec, {"floor_pose": SL.pose(before)}, after) is True, "left behind, the move would read as a line-up"
