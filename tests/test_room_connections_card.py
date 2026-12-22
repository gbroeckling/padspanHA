# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Room connections card (views/room_connections.js), RUN by tests/js/room_connections.mjs against a fake connection,
where it is mounted (Mapping → Layout, an optional module), and the setting's row in Settings → Tracking → Positioning
Choices (positioning_room_connections).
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
_SCRIPT = Path(__file__).parent / "js" / "room_connections.mjs"
_NODE = shutil.which("node")
_CASES = ["list", "controls", "test line", "toggle", "kind", "reset", "remove", "add", "refused", "failed", "viewer", "german"]


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", _CASES)
def test_room_connections_card(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1, ensure_ascii=False)[:4000]


def test_every_case_ran(run):
    assert set(run["cases"]) == set(_CASES), sorted(set(run["cases"]) ^ set(_CASES))


def test_it_is_on_layout_as_an_optional_card():
    maps = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    assert "const RC = await import(`./room_connections.js${new URL(import.meta.url).search}`).catch(() => null);" in maps
    tab = maps[maps.index("function _roomsTab(ctx, maps) {"):]
    tab = tab[:tab.index("\n}\n")]
    assert "RC.createRoomConnectionsCard(" in tab and "card.appendChild(mapState._roomConn.node)" in tab
    # One card while Layout is open (a change shows at once); read anew on the next visit.
    assert 'if (activeTab !== "rooms" && ctx.state.maps) ctx.state.maps._roomConn = null;' in maps


def test_it_sends_only_the_room_connections_commands():
    src = (_WWW / "views" / "room_connections.js").read_text(encoding="utf-8")
    assert set(re.findall(r'type: "padspan_ha/([a-z_]+)"', src)) == {"room_connections_get", "room_connections_set"}
    assert "fetch(" not in src and "/api/" not in src
    assert not re.search(r"\brobot\b", " ".join(re.findall(r't\("((?:[^"\\]|\\.)*)"', src)), re.I)   # "robovac" to the owner


def test_the_setting_has_its_row_in_positioning_choices():
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    rows = src[src.index('["positioning_pick_better",'):src.index('t("Positioning Choices")')]
    assert rows.index('["positioning_signal_map",') < rows.index('["positioning_room_connections", t("Use the rooms\' connections"),')
    # Its words are in tracking2 (tracking.json is at its budget): the part goes there for the row and back after it.
    start = rows.rindex("// i18n part: tracking2", 0, rows.index('["positioning_room_connections",'))
    row = rows[start:rows.index("// i18n part: tracking\n", start)]
    assert '"positioning_room_connections"' in row
    for lang in ("de", "fr", "nl"):
        words = json.loads((_WWW / "i18n" / lang / "tracking2.json").read_text(encoding="utf-8"))
        assert "Use the rooms' connections" in words, lang
