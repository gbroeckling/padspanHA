# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""What the robot found on the robovac card (views/robovac_found.js; tests/js/robovac_found.mjs runs it)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_found.mjs"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["off", "read-once", "words", "buttons", "show-me", "acts", "german"])
def test_robovac_found(run, case):
    assert run["cases"].get(case) is True, [f for f in run["failures"] if f["name"] == case]


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_section_is_optional_on_the_card_and_calls_only_its_two_commands():
    card = _src("robovac_card.js")
    assert "const F = await import(`./robovac_found.js${_shared}`)\n  .catch(() => import(`./robovac_found.js${new URL(import.meta.url).search}`)).catch(() => null);" in card
    assert "if (F) { const fp = F.foundPart(kit, s, st); if (fp) sheet.appendChild(fp); }" in card
    src = _src("robovac_found.js")
    assert set(re.findall(r'call\("([a-z_]+)"', src)) == {"vacuum_findings", "vacuum_found_act"}
    assert "fetch(" not in src and "/api/v2" not in src and "callWS" not in src
    assert "if (!(s && s.beacon && s.beacon.on)) return null;" in src             # off by default: nothing read
