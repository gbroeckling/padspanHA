# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview's location line (views/location_health.js), run in Node by tests/js/location_health.mjs: who sees it,
when it is quiet, its words, its one button, ✕ for 7 days; and that it is on the Overview and nowhere a wall shows."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def ran() -> dict:
    if not _NODE:
        pytest.skip("node not available")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "location_health.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_the_line_does_what_it_says(ran) -> None:
    assert not ran["failures"], ran["failures"]
    for part in ("who:", "quiet:", "words:", "one:", "once:", "hide:"):
        assert any(k.startswith(part) for k in ran["cases"]), part


def test_it_is_on_the_overview_and_the_cleanup_card_opens_from_it() -> None:
    ov = (_WWW / "views" / "overview.js").read_text(encoding="utf-8")
    assert ov.count("locationHealthLine(ctx),") == 1
    cal = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert "if (ctx.state._cleanupAsked)" in cal
    src = (_WWW / "views" / "location_health.js").read_text(encoding="utf-8")
    assert '"receivers"' not in src
