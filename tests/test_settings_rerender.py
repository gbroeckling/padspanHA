# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Settings drawn again asks the server nothing.

The panel draws Settings again at every refresh and after every save. A box that asks the server each time it is
drawn sends a websocket call at each of them: Settings' "Where alarms go" did (2026-12-25), and every harness that
records the calls a page makes saw one it did not expect. A box asks once when it opens, or when the person changes
something, and keeps the answer (Where alarms go: its view comes with the settings, alert_recipients.notices_view).

tests/js/settings_rerender.mjs draws every tab, as an administrator and as anyone else, lets that draw's promises
finish, draws it again with the same page state and prints the calls the second draw sent.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Boxes that asked the server at every drawing before this test was written, each named by the call it sends: left
# as they were (a stats line, the AI usage, the plan helper, the IRK table, the HA Tags line and the parked things
# read fresh each time Settings is drawn). This list may only get shorter: a box added or changed asks once.
ASKED_BEFORE = {
    "presence": {"padspan_ha/private_ble_status", "padspan_ha/tags_status", "padspan_ha/parked_things"},
    "features": {"padspan_ha/forensics_stats"},
    "ai": {"padspan_ha/ai_usage_get", "padspan_ha/plan_build_info"},
}


@pytest.fixture(scope="module")
def drawn() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    res = subprocess.run([node, str(ROOT / "tests" / "js" / "settings_rerender.mjs"), str(ROOT)],
                         capture_output=True, text=True, timeout=180, encoding="utf-8")
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_every_tab_draws(drawn):
    assert {k: v["error"] for k, v in drawn.items() if "error" in v} == {}


def test_a_tab_drawn_again_asks_nothing_new(drawn):
    asked = {k: sorted(set(v["again"]) - ASKED_BEFORE.get(k.split(":", 1)[1], set())) for k, v in drawn.items()}
    assert {k: v for k, v in asked.items() if v} == {}


def test_where_alarms_go_is_drawn_and_asks_nothing(drawn):
    """Settings → Atlas draws the box for both, from what came with the settings; anyone but an administrator reads
    only who chooses it."""
    admin, member = drawn["admin:atlas"], drawn["member:atlas"]
    assert "From your Follow alerts" in (admin["alarms"] or "") and admin["first"] == admin["again"] == []
    assert member["alarms"] == "Where alarms goAn administrator chooses where alarms go." and member["first"] == []


def test_the_list_of_boxes_that_asked_before_only_shrinks(drawn):
    """A box on the list that no longer asks at a second drawing comes off it."""
    for tab, calls in ASKED_BEFORE.items():
        again = set(drawn[f"admin:{tab}"]["again"])
        assert calls <= again, (tab, sorted(calls - again))
