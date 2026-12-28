"""Scans of one place, fix round 5 (a live check on a test Home Assistant and a re-check of round 4, 2026-12-28). Each held
here over made-up scans only (no real house's data):
  - F1   a scan that meets its place and won't line up with it (no line, or its walls there mostly lying on nothing of
         the place's, REG_AGREE) takes no part in the place: heard apart where it stands, its pieces drawn lighter as not
         lined up, no room link from it, nothing moved by itself; a place of one capture must lie on the plan instead
  - F2   two files are one capture only where where they came from says they may be (_one_session), and their
         geometry confirms it: two good scans of one room added days apart are two captures
  - F3   one plan is one file: a record read from a plan never stands beside the upload's own record of it, and an
         upload never keeps one
  - R-B  a scan nobody fitted stays not placed when its plan moves to another floor (the LiDAR walk's gate)
  - R-C  a third capture's piece pairs with the nearest place a capture saw the known piece, never twice
"""
from __future__ import annotations

from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_house3d_import as HI
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_scan_history import _box, _place_scan, _recs, _square
from tests.test_scan_places_round3 import _ROOMS, _T12, _rec, _snap


# ═══ R-B: a scan nobody fitted stays not placed ═══════════════════════════════

def test_a_scan_nobody_fitted_stays_not_placed_when_its_plan_moves_to_another_floor(monkeypatch, tmp_path, disk):  # noqa: F811
    """Its upload fitted it nowhere; its plan is then moved to another floor. Nobody fitted or lined it up: the walk's
    gate stays shut (no LiDAR calibration through a placement nobody made). A fitted one moved is placed by its upload,
    not known for certain there."""
    from custom_components.padspan_ha import lidar_walk as LW
    from tests.test_lidar_walk import PHONE, _walk_house
    rec = {"id": "imp_1", "placement": dict(_T12), "floor_id": "main"}
    assert SH._placed(rec, {"fit": False, "floor_id": "upper"}, dict(_T12)) is False
    assert SH._placed(rec, {"fit": True, "floor_id": "upper"}, dict(_T12)) == "upload"
    assert SH._upload_known(rec, {"fit": True, "floor_id": "upper"}) is False and SH._upload_known(rec, {"fit": True, "floor_id": "main"}) is True
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    m = ms.get_map(up["map"]["id"])
    m["scan"]["placed"] = {"fit": False}
    m["floor_id"] = "upper"
    assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=PHONE)["error"] == "not_placed"

