# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Beacon improvement program on the robovac card (views/robovac_beacon.js, views/robovac_beacon_line.js), RUN
through the real card by tests/js/robovac_beacon.mjs against the contract's hand-off fixtures
(tests/fixtures/robot/beacon/, robot_contracts.md §21.11.2), and what its source may and may not do.

2026-11-27, the owner: the robot pauses in place for 90 s at a new spot during a clean PadSpan started, PadSpan
listens to the tag on it, then the same clean goes on; at most 30 % added; off by default; "Bypass beacon improvement
program" for the next clean only; Skip for anyone at the screen; nothing goes into calibration.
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
_SCRIPT = Path(__file__).parent / "js" / "robovac_beacon.mjs"
_FIX = Path(__file__).parent / "fixtures" / "robot" / "beacon"
_NODE = shutil.which("node")

_CASES = ["off", "on-docked", "reading", "stuck", "restart", "auto-off", "bypassed", "bypass", "no-pause", "outside-switch",
          "scoreboard", "scoreboard-empty", "results-map", "rev-reread", "download", "wall", "not-admin", "atlas-line",
          "words", "german", "tag_off", "trouble", "points", "alert", "earlier",
          # readings an earlier version held back: no doubt said, Add them (2026-12-16)
          "held",
          # a small room's whole visit as one reading, no stop (2026-12-22), off by default
          "small-rooms-switch"]


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", _CASES)
def test_robovac_beacon(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def test_every_case_ran(run):
    assert set(run["cases"]) == set(_CASES), sorted(set(run["cases"]) ^ set(_CASES))


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def _code(src: str) -> str:
    """The source without its // comments (the line module's header shows the integrator's hooks)."""
    return "\n".join(ln for ln in src.split("\n") if not ln.lstrip().startswith("//"))


def test_the_line_module_imports_nothing_but_i18n_and_names_no_command():
    """robovac_beacon_line.js is loaded by the card, the Atlas card and the §17 renderer: it stays small and sends
    through whoever draws it (contracts §21.9.2)."""
    src = _code(_src("robovac_beacon_line.js"))
    imports = re.findall(r"(?<!=> )import\(`\./([a-z0-9_]+\.js)", src)
    assert imports == ["i18n.js"], imports
    assert "\nimport " not in src and "type:" not in src and "padspan_ha/" not in src
    assert "fetch(" not in src and "callWS" not in src
    # Skip and Resume are the same closed action; the card sends it through its kit.
    assert src.count('kit.call("robot_vacuum_clean", { action: BEACON_ACTS.skip })') == 1


def test_the_block_calls_exactly_its_commands():
    src = _src("robovac_beacon.js")
    calls = set(re.findall(r'(?:call|ask)\("([a-z_]+)"', src))
    assert calls == {"robot_beacon_set", "robot_beacon_results", "robot_beacon_export", "robot_beacon_undo",
                     "robot_beacon_earlier", "robot_vacuum_clean", "vacuum_robot_home_set"}, calls
    # robot_vacuum_clean only for the program's own closed actions (2026-12-11: It's back on, the fell-off alarm).
    acts = set(re.findall(r'call\("robot_vacuum_clean", \{ action: "([a-z_]+)" \}\)', src))
    assert acts == {"beacon_bypass", "beacon_unbypass", "beacon_tag_back"} and src.count('call("robot_vacuum_clean"') == 3, acts
    assert "fetch(" not in src and "callWS" not in src and "padspan_ha/" not in src and "/api/" not in src
    # Its only imports: its words, its line module and its tightening (robovac_tighten.js, 2026-11-29), each with the
    # view's own ?v= stamp.
    assert re.findall(r"(?<!=> )import\(`\./([a-z0-9_]+\.js)", src) == ["i18n.js", "robovac_beacon_line.js", "robovac_tighten.js"]
    assert "const L = await import(`./robovac_beacon_line.js${_shared}`)\n  .catch(() => import(`./robovac_beacon_line.js${new URL(import.meta.url).search}`));" in src
    # The SVG is made as a string, and every name that goes into it is escaped.
    assert "createElementNS" not in src and "svg.innerHTML = mapSvg(res);" in src and "${esc(o.room)}" in src
    # The mop setting is stored by the server but not drawn in this beta (contracts §21.3.1, §21.13 item 9).
    assert "mop:" not in src.replace("mop: () =>", "") and '"robot_beacon_set", { mop' not in src


def test_the_card_has_exactly_its_hooks():
    card = _src("robovac_card.js")
    assert len(re.findall(r"(?<!=> )import\(`\./robovac_beacon", card)) == 1 and card.count("B.") == 6
    assert "const B = await import(`./robovac_beacon.js${_shared}`)\n  .catch(() => import(`./robovac_beacon.js${new URL(import.meta.url).search}`)).catch(() => null);" in card
    assert "      const bh = B && !s.derived ? B.headline(s.beacon) : null;\n" \
           "      const said = bh || (rs.status ? (STATUS[rs.status] ? STATUS[rs.status]() : rs.status) : t(\"Status unknown\"));" in card
    line = '      if (B && s.beacon && !s.derived) { const bl = B.statusLine(kit, s.beacon, { wall }); if (bl) sheet.appendChild(bl); }'
    state = 'sheet.appendChild(mk("div", "font-size:14px;font-weight:700;margin-top:8px", said + bat));\n'
    assert state + line in card
    # Readings that improve nothing are said right under it (pointsAlert, 2026-12-14), never on a wall.
    assert 'const nothing = !wall && B && !s.derived ? B.pointsAlert(s.beacon) : "";' in card
    # The line comes with the robot's state, before its buttons and the wall's return; the block after it, right above
    # Room location.
    assert card.index(line) < card.index('if (has("start")) row.append(') < card.index("    if (wall) return;")
    part = "    if (B && s.beacon) { const bp = B.beaconPart(kit, s, st); if (bp) sheet.appendChild(bp); }\n" \
           "    if (drv && !drv.can_run && !(s.runs || []).length) return;"
    assert part in card and card.index("    if (wall) return;") < card.index(part)
    # The card itself sends no new type: every program call is made by robovac_beacon.js through kit.call.
    assert "robot_beacon" not in card and "beacon_skip" not in card


def test_the_words_are_group_robot2_and_the_helpers_report_their_errors():
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    # robot2 since 2026-12-13 (the robot card's Floors from the robot took robot to its budget).
    assert cov.GROUPS["robot2"][-2:] == ("views/robovac_beacon.js", "views/robovac_beacon_line.js")
    assert "views/robovac_beacon.js" not in cov.GROUPS["robot"]
    keys = cov.keys_in([cov._part("views/robovac_beacon.js"), cov._part("views/robovac_beacon_line.js")])
    de = json.loads((_WWW / "i18n" / "de" / "robot2.json").read_text(encoding="utf-8"))
    assert not [k for k in keys if k not in de]
    assert de["Bypass beacon improvement program"] == "Beacon-Verbesserungsprogramm umgehen"
    assert de["This clean so far: {n} beacon readings, +{time} ({pct} %)"]["one"].startswith("Diese Reinigung bisher: 1 ")
    # None of the program's words in aboard2 (the card's group, near its budget).
    ab = json.loads((_WWW / "i18n" / "de" / "aboard2.json").read_text(encoding="utf-8"))
    assert "Bypass beacon improvement program" not in ab
    from custom_components.padspan_ha import telemetry as T
    assert {"robovac_beacon", "robovac_beacon_line"} <= T.UI_ERROR_HELPERS
    assert T.event_allowed("ui_error:robovac_beacon") and T.event_allowed("ui_error:robovac_beacon_line")


def test_the_hand_off_fixtures_are_the_contracts_fourteen():
    names = sorted(p.stem for p in _FIX.glob("*.json"))
    assert names == sorted(["beacon_off", "beacon_docked", "beacon_reading", "beacon_stuck", "beacon_restart", "beacon_auto_off",
                            "beacon_bypassed", "beacon_no_pause", "atlas_beacon_reading", "atlas_beacon_stuck",
                            "atlas_beacon_docked", "beacon_results", "beacon_results_empty", "beacon_codes"]), names
    for p in _FIX.glob("*.json"):
        raw = p.read_bytes().replace(b"\r\n", b"\n")
        assert raw.endswith(b"}\n") and not raw.endswith(b"\n\n"), p.name
        json.loads(raw)
    # The status states share one key tree (contracts §21.7.1).
    tree = set(json.loads((_FIX / "beacon_off.json").read_text(encoding="utf-8")))
    for n in ("beacon_docked", "beacon_reading", "beacon_stuck", "beacon_restart", "beacon_auto_off", "beacon_bypassed", "beacon_no_pause"):
        assert set(json.loads((_FIX / f"{n}.json").read_text(encoding="utf-8"))) == tree, n
