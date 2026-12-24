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


def test_a_model_saved_before_metres_never_fails():
    """A model computed before v0.32.0 (2026-08-13) has its errors in fractions of the picture, no metres: its rows
    come with no figure yet. A part of any other shape is left out. Before, plan_quality raised KeyError and the whole
    Calibration page failed to open, Compute too."""
    old = {"coverage_by_map": {
        "m1": {"point_count": 9, "loo_accuracy": {"mean_error_frac": 0.05, "max_error_frac": 0.2}},
        "m2": {"point_count": 4},                                   # no loo_accuracy at all
        "m3": "not a dict",
        "m4": {"point_count": 5, "loo_accuracy": ["not", "a", "dict"]},
        "m5": {"point_count": 6, "loo_accuracy": {"mean_error_m": "1.2", "max_error_m": None}},
    }}
    assert plan_quality(old, [{"id": "m1"}]) == [
        {"map_id": "m1", "map_name": "m1", "point_count": 9, "mean_error_m": None, "max_error_m": None},
        {"map_id": "m2", "map_name": "m2", "point_count": 4, "mean_error_m": None, "max_error_m": None},
        {"map_id": "m4", "map_name": "m4", "point_count": 5, "mean_error_m": None, "max_error_m": None},
        {"map_id": "m5", "map_name": "m5", "point_count": 6, "mean_error_m": None, "max_error_m": None},
    ]
    for bad in ({"coverage_by_map": ["m1"]}, {"coverage_by_map": None}, ["a list"], "text"):
        assert plan_quality(bad, []) == []


async def test_calibration_get_opens_with_a_model_saved_before_metres(monkeypatch):
    cal = CalibrationStore.__new__(CalibrationStore)
    cal.data = {"points": [], "model": {"coverage_by_map": {
        "m1": {"point_count": 9, "loo_accuracy": {"mean_error_frac": 0.05, "max_error_frac": 0.2}}}}}

    async def _store(h):
        return cal
    monkeypatch.setattr(ws_calibration, "_get_cal_store", _store)
    hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal}})
    conn = _Conn()
    await ws_calibration.ws_calibration_get.__wrapped__(hass, conn, {"id": 1})
    assert conn.result["plan_quality"] == [
        {"map_id": "m1", "map_name": "m1", "point_count": 9, "mean_error_m": None, "max_error_m": None}]


def test_model_tab_shows_no_figure_for_a_model_with_no_metres():
    """Model's own accuracy figure, from the house's loo_accuracy: one saved with no metres says Compute, never
    "~undefinedm"."""
    cal = (_PKG / "www" / "padspan-ha" / "views" / "calibration.js").read_text(encoding="utf-8")
    start = cal.index("function _modelTab(")
    model = cal[start:cal.index("\nfunction ", start + 1)]
    assert 'if (loo && typeof loo.mean_error_m === "number") {' in model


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
