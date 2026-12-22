# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The drawn house's shape in the panel (views/house_shape.js, 2026-12-21): the three Positioning Choices in Settings →
Tracking, a device's Height in its own window, and Calibration → Model's words for what the house's own test said.
tests/js/house_shape.mjs runs the module for real."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WWW = ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def ran() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(ROOT / "tests" / "js" / "house_shape.mjs"), str(ROOT)], capture_output=True, text=True,
                       encoding="utf-8", timeout=120)
    lines = [ln for ln in r.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, r.stderr[-3000:]
    return json.loads(lines[-1])


@pytest.mark.parametrize("case", ["three_rows", "rows_say_off_by_default", "robovac_not_robot", "height_select", "height_note_off",
                                  "height_saves_whole_map", "height_back_to_default_removes_it", "height_note_on",
                                  "no_row_for_a_light", "model_words", "model_words_none", "model_words_too_few",
                                  "stairs_both_sides", "heights_judged_with_floor_loss", "prior_not_learnt"])
def test_the_module_runs(ran, case):
    assert ran[case]["ok"], ran[case]["detail"]


def _read(rel: str) -> str:
    return (WWW / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_screens_use_it_and_keep_going_without_it():
    s = _read("views/settings.js")
    assert "const SHAPE = await import(`./house_shape.js${new URL(import.meta.url).search}`).catch(() => null);" in s
    assert "...(SHAPE ? SHAPE.choiceRows() : [])" in s
    p = _read("panel.js")
    assert "views/house_shape.js?b=${BUILD_ID}" in p and "HOUSE_SHAPE && HOUSE_SHAPE.heightRow(el, obj, this.state.settings" in p
    c = _read("views/calibration.js")
    assert "SHAPE ? \" \" + SHAPE.modelLines(calData.radio) : \"\"" in c
