# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
""""Tighten PadSpan's guesses" on the robovac card (views/robovac_tighten.js), RUN through the real card by
tests/js/robovac_tighten.mjs, and what its source may and may not do.

2026-11-29, the owner: the robot's readings feed corrections into positioning; off by default, with Undo; the
choices on the robot card; his calibration points untouched.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_tighten.mjs"
_NODE = shutil.which("node")

_CASES = ["drawn", "effect", "rooms", "reread", "switch", "floor-switch", "rollback", "undo", "not-enough", "no-block",
          "german"]


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", _CASES)
def test_robovac_tighten(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def test_every_case_ran(run):
    assert set(run["cases"]) == set(_CASES), sorted(set(run["cases"]) ^ set(_CASES))


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_block_calls_exactly_its_four_commands_and_imports_only_its_words():
    src = _src("robovac_tighten.js")
    calls = set(re.findall(r'(?:call|act)\("([a-z_]+)"', src))
    assert calls == {"robot_tighten_status", "robot_tighten_set", "robot_tighten_rollback", "robot_tighten_undo"}, calls
    assert re.findall(r"(?<!=> )import\(`\./([a-z0-9_]+\.js)", src) == ["i18n.js"]
    assert "fetch(" not in src and "callWS" not in src and "padspan_ha/" not in src and "innerHTML" not in src


def test_it_is_one_contained_hook_at_the_end_of_the_programs_block():
    b = _src("robovac_beacon.js")
    assert b.count("TG.") == 1 and len(re.findall(r"(?<!=> )import\(`\./robovac_tighten\.js", b)) == 1
    hook = "  if (TG) { const tp = TG.tightenPart(kit, s, st); if (tp) box.appendChild(tp); }\n  return box;\n}"
    assert b.rstrip().endswith(hook.rstrip())
    card = _src("robovac_card.js")
    assert "tighten" not in card


def test_the_words_are_group_robot_in_german():
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    assert "views/robovac_tighten.js" in cov.GROUPS["robot"]
    keys = cov.keys_in([cov._part("views/robovac_tighten.js")])
    de = json.loads((_WWW / "i18n" / "de" / "robot.json").read_text(encoding="utf-8"))
    assert keys and not [k for k in keys if k not in de]
    from custom_components.padspan_ha import telemetry as T
    assert "robovac_tighten" in T.UI_ERROR_HELPERS and T.event_allowed("ui_error:robovac_tighten")


def test_the_settings_card_offers_the_rooms_floor_beside_the_other_positioning_choices():
    js = _src("settings.js")
    card = js[js.index("// ── Honest accuracy"):js.index("// ── Presence Poll Interval")]
    assert '"positioning_room_floor"' in card and "Decide the room's floor on its own" in card
    from custom_components.padspan_ha import ws_settings as WS
    src = Path(WS.__file__).read_text(encoding="utf-8")
    assert 'vol.Optional("positioning_room_floor"): bool' in src
    assert 'payload["positioning_room_floor"] = bool(msg.get("positioning_room_floor"))' in src
