# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The robovac card's Set up step (views/robovac_setup.js), RUN (tests/js/robovac_setup.mjs), and its wiring.

2026-11-27, the owner: "I need most of this to work without the mova app" (robot_driver_plan.md §15). After the
robot is paired in its maker's app once, its card maps the floor (only while it charges on its dock with enough
battery, the reason said), shows the mapping's progress and whether a map was saved, names the robot's rooms from
the floor plan after a review (or says they come from the plan as zones, §16), then points to the presets. The
setup block is the driver block's (robot_dreame.DreameDriver.map_state) and the command padspan_ha/robot_setup
(ws_robot_setup.py): the WP5 note of robot_contracts.md, which its §25 makes the one contract (it supersedes §21's
top-level block and vacuum_robot_control actions). The fixtures are tests/fixtures/robot/status_dreame_setup.json and
status_dreame_mapping.json.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_setup.mjs"
_FIX = Path(__file__).parent / "fixtures" / "robot"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["setup-map", "setup-refused", "setup-progress", "setup-again", "setup-saved",
                                  "setup-name", "setup-moved", "setup-zones", "setup-absent", "setup-german",
                                  "setup-working", "setup-split", "setup-merge", "setup-unsaved", "setup-kept",
                                  "setup-differs", "setup-anchored", "setup-lineup", "setup-beacon", "setup-steps",
                                  # A robot running Valetudo at its address (brief 2026-12-05 item 2).
                                  "rest-setup", "rest-gated", "rest-moved", "rest-later", "rest-refused", "rest-german"])
def test_the_set_up_step(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_it_calls_only_the_setup_command_and_never_the_robot():
    """padspan_ha/robot_setup (ws_robot_setup.ACTIONS: map, the line-up's lineup, link, make_floor and undo, names,
    backup, restore) and the Beacon program's switch (robot_beacon_set), never the card's vacuum_robot_control, whose
    actions stay start, pause and home (plan §2.13)."""
    src = _src("robovac_setup.js")
    assert "fetch(" not in src and "XMLHttpRequest" not in src and "/api/v2" not in src and "padspan_ha/" not in src
    assert set(re.findall(r'call\("([a-z_]+)"', src)) == {"robot_setup", "robot_beacon_set"}
    assert set(re.findall(r'action: "([a-z_]+)"', src)) == {"map", "names", "backup", "restore"}
    # The line-up's actions go through one sender (lineupPart's send), each named once.
    assert set(re.findall(r'send\("([a-z_]+)"', src)) == {"lineup", "link", "make_floor", "undo"}
    from custom_components.padspan_ha import ws_robot_setup as wrs
    assert set(wrs.ACTIONS) == {"map", "names", "backup", "restore", "lineup", "link", "make_floor", "undo"}
    assert "segment_id: id(g), name: want" in src and 'msg.splits = splits' in src and 'msg.merges = merges' in src
    # Its only imports: its words, the robot's other parts (for the step link) and the line-up's drawing, all optional.
    assert re.findall(r"(?<!=> )import\(`\./([a-z0-9_]+)\.js", src) == ["i18n", "robovac_works", "robovac_link"]
    assert "\nimport " not in src


def test_the_card_draws_it_only_where_the_status_has_one():
    card = _src("robovac_card.js")
    assert "const S = await import(`./robovac_setup.js${_shared}`)\n  .catch(() => import(`./robovac_setup.js${new URL(import.meta.url).search}`)).catch(() => null);" in card
    assert card.count("S.setupPart(") == 1 and "if (S && drv && drv.setup) sheet.appendChild(S.setupPart(kit, s, st));" in card
    # After What works and after the wall's early return, so a wall and a non-administrator never get it.
    render = card[card.index("  function render(){"):]
    at = render.index("S.setupPart(")
    assert render.index("if (!admin) {") < at and render.index("    if (wall) return;\n") < at
    assert render.index("W.worksPart(kit, s)") < at
    # The card's own call set stays as it is (tests/test_robovac_card.py): Set up's calls are in its own file.
    assert "robot_setup" not in card and '"map"' not in card
    works = _src("robovac_works.js")
    assert "export function linked(kit, link, text, opts) {" in works   # opts: what openImport is handed (2026-11-29)


def test_its_refusals_are_codes_the_backend_sends():
    """MAP_REFUSED and NAME_REFUSED word only codes of the contract's closed list (errors.json), in a mapping's
    words; anything else falls back to the card's own words. WP5's naming codes are worded with the robot's others
    (robovac_works.js REFUSED_MORE)."""
    errors = json.loads((_FIX / "errors.json").read_text(encoding="utf-8"))
    known = set(errors["worded"])
    src = _src("robovac_setup.js")
    spec = importlib.util.spec_from_file_location("ui_codes", _ROOT / "tests" / "test_robot_ui_codes.py")
    codes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(codes)
    mapw, namew = codes.js_keys(src, "MAP_REFUSED"), codes.js_keys(src, "NAME_REFUSED")
    linew = codes.js_keys(src, "LINEUP_REFUSED")
    assert mapw == {"busy", "not_charging", "battery_low_run", "not_supported"} and namew == {"not_supported"}
    assert linew == {"map_not_saved", "no_fit", "robot_busy"}
    assert mapw <= known and namew <= known and linew <= known
    # The codes driver.setup.can_map gives (the leave-dock rule's, and unavailable) and those of "names" all have a
    # mapping's words, or the robot's (robovac_works.js REFUSED_MORE).
    more = codes.js_keys(_src("robovac_works.js"), "REFUSED_MORE")
    assert {"robot_busy", "unavailable", "map_not_saved", "segment_gone", "rooms_changed", "map_edit_unseen"} <= more <= known


def test_the_fixtures_hold_the_setup_block():
    """WP5's driver.setup (robot_dreame.DreameDriver.map_state; tests/test_robot_dreame.py holds the handler to the
    same keys), key for key, in both fixtures, inside the driver block and nowhere else; the rest is §20's P10
    status (status_dreame_zones.json: no rooms of its own, presets as zones, zone_rooms)."""
    keys = {"map", "map_count", "mapping", "stopped_away", "can_map", "names", "names_from", "working", "has_rooms",
            "linked_map", "backup", "recovery", "anchored", "map_differs", "lineup"}
    ready = json.loads((_FIX / "status_dreame_setup.json").read_text(encoding="utf-8"))
    mapping = json.loads((_FIX / "status_dreame_mapping.json").read_text(encoding="utf-8"))
    rs, ms = ready["driver"]["setup"], mapping["driver"]["setup"]
    assert set(rs) == set(ms) == keys and "setup" not in ready and "setup" not in mapping
    assert rs["map"] == ms["map"] == "unsaved" and rs["map_count"] == 0 and rs["names"] == ms["names"] == []
    assert rs["names_from"] is ms["names_from"] is None
    assert rs["mapping"] is None and set(ms["mapping"]) == {"area_m2", "minutes", "battery", "at_dock"}
    assert rs["can_map"] is None and ms["can_map"] == "robot_busy" and rs["stopped_away"] is ms["stopped_away"] is False
    assert "segments" not in ready and "segments" not in mapping   # the owner's P10: no rooms of its own yet
    assert ready["presets"]["can_zones"] is True and ready["zone_rooms"] == mapping["zone_rooms"] != []
    base = json.loads((_FIX / "status_dreame.json").read_text(encoding="utf-8"))
    assert set(ready) == set(mapping) == set(base) - {"segments"} | {"zone_rooms"}
    assert {k: v for k, v in ready["driver"].items() if k != "setup"} == base["driver"]
    zones = _FIX / "status_dreame_zones.json"
    if zones.is_file():   # §20's fixture, the WP11 UI lane's: the same status, without the setup block
        z = json.loads(zones.read_text(encoding="utf-8"))
        assert {**ready, "driver": base["driver"]} == z


def test_its_words_are_group_robot2():
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    # Its own group since the guided line-up (2026-12-01): robot had reached its size budget.
    # ...and, since 2026-12-01, the robots' tabs and adding or removing one (robovac_fleet.js, robot_fleet.py).
    # ...and, since 2026-12-11, the Cleanup card (cleanup_card.js); since 2026-12-13, the Beacon program's words.
    assert cov.GROUPS["robot2"] == ("views/robovac_setup.js", "views/robovac_fleet.js", "views/cleanup_card.js",
                                    "views/robovac_beacon.js", "views/robovac_beacon_line.js") \
        and "views/robovac_setup.js" not in cov.GROUPS["robot"]
    keys = cov.keys_in([_WWW / "views" / "robovac_setup.js"])
    de = json.loads((_WWW / "i18n" / "de" / "robot2.json").read_text(encoding="utf-8"))
    assert keys and not [k for k in keys if k not in de]
    import custom_components.padspan_ha.telemetry as T
    assert "robovac_setup" in T.UI_ERROR_HELPERS and T.event_allowed("ui_error:robovac_setup")
