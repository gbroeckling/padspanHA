# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Several robot vacuums in one house on the panel (views/robovac_fleet.js; robot_fleet.py), RUN
(tests/js/robovac_fleet.mjs).

The owner, 2026-12-01, by form: up to five robots; one round robot button on the Atlas that opens the robot cleaning,
else the one last used; tabs on the robot card only with two robots or more; each robot drawn under its own name with
its own hold; Add another robot and Remove this robot under Setup and results, administrators only, never on a wall;
one Robot vacuum add-on for all; with one robot everything exactly as before.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_fleet.mjs"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["helpers", "one-robot", "tabs", "remove", "wall", "pick", "atlas", "tracked", "german",
                                  # after review (2026-12-01): the Mapping block acts only on the robot it shows; the
                                  # Atlas card falls back to robot 1 when its robot is removed, and a tab picked while a
                                  # read is out reads again
                                  "mapping", "atlas-removed", "atlas-midread",
                                  # review round 2: a tab tap redraws at once and an old button never acts on the new
                                  # robot; the full card's camera hand-off survives the block's change of robot
                                  "atlas-tap", "camera-handoff",
                                  # review round 3: a start confirmed after a tab switch goes to the robot it was pressed
                                  # for; a camera picked for one robot is never another's
                                  "atlas-confirm", "camera-robot", "atlas-rooms"])
def test_robovac_fleet(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_fleet_helper_sends_nothing_itself_and_its_words_are_group_robot2():
    src = _src("robovac_fleet.js")
    assert "callWS" not in src and "fetch(" not in src and "type:" not in src
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    assert "views/robovac_fleet.js" in cov.GROUPS["robot2"]


def test_every_robot_screen_names_its_robot_and_robot_1_names_none():
    card = _src("robovac_card.js")
    assert ('const call = (type, data) => hass.callWS({ type: `padspan_ha/${type}`, ...(data || {}), '
            '...(robot !== "1" ? { robot } : {}) });') in card
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert 'read: (robot)=>this._ws({ type:"padspan_ha/robot_vacuum_atlas", ...(robot && robot !== "1" ? { robot } : {}) }),' in lp
    assert "robot ? { lines: [], robot } : { lines: [], pick: true }" in lp
    vi = _src("vacuum_import.js")
    assert "ctx = robotCtx(ctx);" in vi and 'if (robot === "1") return base;' in vi
    assert "openFindings(api, robot)" in card
    assert '...(robot && String(robot) !== "1" ? { robot: String(robot) } : {})' in _src("robovac_findings.js")


def test_furnish_hides_a_robot_piece_by_where_a_placed_piece_stands_not_by_its_id():
    """Review round 2: with two robots, an earlier robot's piece stands for a later one's seeing the same furniture
    (robot_furnish.robot_pieces), so the id offered can change from robot 2's to robot 1's. Furnish never offers it
    again once a piece is placed there: it leaves out the robot shapes a placed piece stands on, by place."""
    furnish = _src("live_aboard_furnish.js")
    left = furnish[furnish.index("function robotLeft(fid){"):]
    left = left[:left.index("\n  }\n")]
    # By place, through the rug-aware rule (2026-12-13): a rug never hides what stands on it, nor that its rug.
    assert "!covered(placed, q)" in left and "placedOn(c, String(fid))" in left
    assert ("const covered = (placed, q) => placed.some(x => x.rug === isRug(q) && standsOn(x.b, q));" in furnish
            and "map(q => ({ b: PIECES.boxOf(q), rug: isRug(q) }))" in furnish)
