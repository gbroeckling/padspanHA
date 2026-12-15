# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The public demo's whole-house control (tools/demo/controls.js): PadSpan
Pro's parts beyond the lights, working on the flat Atlas over the fake Home
Assistant. Whole house presets (Good night, Evening) in the ★ bar and the
scene row, the Living Room's speaker (Audio, with Room off), shades and
thermostat in its sheet, the left garage door's opener and lock on its wall's
card, and an alarm panel with a code on the emergency button.

tests/js/demo_controls.mjs runs the module for real on the estate, read by the
panel's own rules (scene_row.js, room_controls.js, alarm_panel.js), each
service call changing the house in memory. Held here: how fake_hass.js folds
it in, and that the build ships it. tools/demo/check_render.py presses each
part in the real panel in Chrome."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_DEMO = _ROOT / "tools" / "demo"
if not (_DEMO / "build.py").is_file():
    # A generated PadSpan Bright tree carries the integration and the tests, not tools/.
    pytest.skip("no tools/ in this tree (a Bright build)", allow_module_level=True)
_NODE = shutil.which("node")


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def harness() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "demo_controls.mjs"), str(_ROOT)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_every_case_in_the_harness_passes(harness) -> None:
    assert not harness["failures"], json.dumps(harness["failures"][:6], indent=2, ensure_ascii=False)
    assert len(harness["cases"]) >= 50


def test_the_fake_folds_the_controls_into_the_estate_only() -> None:
    fake = _src(_DEMO / "fake_hass.js")
    assert 'import { estateControls } from "./controls.js";' in fake
    assert "const controls = classic ? null : estateControls(STATES);" in fake
    # Their states, the garage lock's place, the garage wall's links; the estate's own data is never changed.
    assert "Object.assign(states, clone(controls.states));" in fake
    assert "Object.assign(model.light_positions_m, clone(controls.positions));" in fake
    assert "model.rf_barriers_m = controls.linkBarriers(model.rf_barriers_m);" in fake
    assert "}, controls ? clone(controls.settings) : {});" in fake


def test_the_panel_finds_each_device_by_its_room() -> None:
    """room_controls.js reads hass.entities (area_id, platform); the registry route answers the same."""
    fake = _src(_DEMO / "fake_hass.js")
    assert "states, entities, user:" in fake
    assert "const entities = registryOf();" in fake
    assert "return Object.values(registryOf()).map(e => ({ ...e }));" in fake
    assert "platform: own ? own.platform : \"demo\", area_id: own ? own.area_id : room ? slug(room) : null" in fake


def test_service_calls_reach_the_controls_first() -> None:
    fake = _src(_DEMO / "fake_hass.js")
    body = fake[fake.index("const callService = async"):]
    body = body[:body.index("\n  };\n")]
    assert body.index("controls.call(own, domain, service, eid, attrs)") < body.index('if (service === "turn_on")')
    # A preset's scene.apply sets its attributes, never a "state" attribute.
    assert "const { state, ...a } = typeof v === \"object\" && v ? v : { state: v };" in body


def test_the_atlas_shows_the_parts() -> None:
    fake = _src(_DEMO / "fake_hass.js")
    # The screen's ⋯ lines for the sheet's Audio, Shades and Thermostats, written at every load (the Atlas's own prefs).
    assert 'localStorage.setItem("padspan_la3d_show_atlas", JSON.stringify({ ...(controls ? controls.shown : {}),' in fake
    # The garage lock stays on the map when the calm Atlas hides the other locks.
    assert ".filter(eid => !(controls && controls.positions[eid]))" in fake


def test_people_can_be_left_off_the_map() -> None:
    """?people=0: no people, tags or trails, by the house's own switches and each screen's lines; the bar names no visitor."""
    fake = _src(_DEMO / "fake_hass.js")
    assert 'const noPeople = q.get("people") === "0";' in fake
    assert "if (noPeople) Object.assign(settings, { atlas_3d_people: false, atlas_3d_tags: false });" in fake
    assert "...(noPeople ? { people: false, tags: false, trails: false } : {})" in fake
    page = _src(_DEMO / "index.html")
    assert "const shown = (o) => !String(o.name || \"\").endsWith(\"'s phone\") && !(noPeople && o.guest);" in page


def test_the_build_ships_it(tmp_path) -> None:
    import sys
    sys.path.insert(0, str(_DEMO))
    import build as demo_build  # noqa: PLC0415

    assert "controls.js" in demo_build.DEMO_FILES
    out = demo_build.build(tmp_path / "dist")
    assert (out / "controls.js").is_file()
    # Loaded with its contents' stamp, as fake_hass.js and fixture.js are.
    fake = (out / "fake_hass.js").read_text(encoding="utf-8")
    assert 'from "./controls.js?v=' in fake and 'from "./fixture.js?v=' in fake
