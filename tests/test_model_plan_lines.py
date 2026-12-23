# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Calibration → Model's per-plan lines, from metres.

Model lost each plan's accuracy line with the plan selector when its floors were drawn from their traced rooms
(fix/no-plan-pictures, 2026-12-22). The owner, asked, chose to keep them: "Model shows per-plan accuracy again, from
metres, no pictures". They are the rows Health → Map Calibration Quality shows (each plan's points checked against each
other, leave-one-out in metres), made once (calibration_store.plan_quality) and drawn by one table (health.js
planQualityTable); tests/test_photo_divorce.py renders them under each floor with no plan picture.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from custom_components.padspan_ha import ws_calibration
from custom_components.padspan_ha.calibration_store import CalibrationStore, plan_quality
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MAPS, DOMAIN

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
_MODEL = {"coverage_by_map": {
    "ground": {"point_count": 9, "loo_accuracy": {"mean_error_m": 1.04, "max_error_m": 2.3}},
    "attic": {"point_count": 3, "loo_accuracy": None},
    "lost": {"point_count": 2, "loo_accuracy": {"mean_error_m": 0.5, "max_error_m": 0.9}},
}}
_MAPS = [{"id": "ground", "name": "Ground floor"}, {"id": "attic", "name": "Attic"}]


def test_each_plan_gets_one_row_in_metres():
    assert plan_quality(_MODEL, _MAPS) == [
        {"map_id": "ground", "map_name": "Ground floor", "point_count": 9, "mean_error_m": 1.04, "max_error_m": 2.3},
        {"map_id": "attic", "map_name": "Attic", "point_count": 3, "mean_error_m": None, "max_error_m": None},
        # A plan no longer in the list keeps its id as its name.
        {"map_id": "lost", "map_name": "lost", "point_count": 2, "mean_error_m": 0.5, "max_error_m": 0.9},
    ]
    assert plan_quality({}, _MAPS) == [] and plan_quality(None, None) == []


class _Conn:
    result = None

    def send_result(self, _id, r):
        self.result = r


async def test_calibration_get_gives_the_rows_health_shows(monkeypatch):
    cal = CalibrationStore.__new__(CalibrationStore)
    cal.data = {"points": [], "model": _MODEL}

    async def _store(h):
        return cal
    monkeypatch.setattr(ws_calibration, "_get_cal_store", _store)
    hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal, DATA_MAPS: SimpleNamespace(list_maps=lambda: _MAPS)}})
    conn = _Conn()
    await ws_calibration.ws_calibration_get.__wrapped__(hass, conn, {"id": 1})
    assert conn.result["plan_quality"] == plan_quality(_MODEL, _MAPS)
    # No maps store yet: the rows still come, named by their ids.
    hass.data[DOMAIN].pop(DATA_MAPS)
    await ws_calibration.ws_calibration_get.__wrapped__(hass, conn, {"id": 1})
    assert [r["map_name"] for r in conn.result["plan_quality"]] == ["ground", "attic", "lost"]


def test_one_copy_of_the_rows_and_of_the_table():
    """Health makes its rows with the same function, and Model draws them with Health's own table: no second copy."""
    diag = (_PKG / "ws_diagnostics.py").read_text(encoding="utf-8")
    assert "per_map_quality = plan_quality(calib.compute_model(maps_data), maps_data)" in diag
    assert "map_name_lookup" not in diag
    views = _PKG / "www" / "padspan-ha" / "views"
    health = (views / "health.js").read_text(encoding="utf-8")
    assert "export function planQualityTable(el, rows) {" in health
    assert "mqCard.appendChild(planQualityTable(el, per_map_quality))" in health
    cal = (views / "calibration.js").read_text(encoding="utf-8")
    start = cal.index("function _modelTab(")
    model = cal[start:cal.index("\nfunction ", start + 1)]
    assert "HEALTH.planQualityTable(el, planRows)" in model
    assert "(calData.plan_quality || []).filter(r => floorPts.some(p => p.map_id === r.map_id))" in model
    # From metres: no plan's picture, and not the per-plan coverage on a picture's grid it had before.
    code = "\n".join(l for l in model.splitlines() if not l.strip().startswith("//"))
    for banned in ("mapImageUrl", "<image", "image.filename", "coverage_by_map"):
        assert banned not in code, banned
