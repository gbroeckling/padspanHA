# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The preset bars in Mapping → Atlas builder (review 2026-12-24, re-check B-R1).

Mapping keeps its copy of the settings while it is open. When another screen had saved the name typed, the server said
so, but Mapping drew its tab again on the refusal: the armed "Yes, replace it" went with the old card, the name field was
emptied, and its copy still lacked the name, so every retry was refused again. Now a host only sends (presetCall); it
takes the server's list and draws again only from an answer that carries it (presetsStored), the one rule in the bar.
tests/js/mapping_preset_bars.mjs runs Mapping's own host under the DOM shim. Skipped, not failed, without node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


@pytest.fixture(scope="module")
def run() -> dict:
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "mapping_preset_bars.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_every_case_passes(run) -> None:
    assert not run["failures"], json.dumps(run["failures"], indent=1, ensure_ascii=False)[:4000]
    assert len(run["cases"]) == 3 and all(run["cases"].values()), run["cases"]


def test_hosts_only_send_and_the_bar_alone_redraws_after_an_answer() -> None:
    maps = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    panel = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert "presetCall: (msg) => { const { type, ...rest } = msg; return ctx.actions.wsCall(type, rest); }," in maps
    assert "presetsStored: (s) => { ctx.state.settings = s; ctx.actions.renderRooms(); }," in maps
    assert "presetCall: (msg) => this._ws(msg)," in panel
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    assert lm.count("host.presetsStored(r.settings)") == 1 and lm.count("presetVia(") == 4   # Set, Delete, Save current, Delete
