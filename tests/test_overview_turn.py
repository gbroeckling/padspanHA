# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview's tilted map turns a quarter at a time, and this browser keeps the turn.

The owner, 2026-12-24: "Sorry, I meant turning the house in overview. And when turned it needs to remember the
orientation". The tilted map had no turn; only the Atlas's 3D view did. Now its row has the Atlas's own "⟳ 90°":
each press turns the house a quarter about its own middle through the one frame the map is drawn with
(iso_lights.fabricFrame's turn, which keeps the house's size a metre), so rooms, storeys, outdoor areas, receivers,
walls, names, devices, trails, the badges and the Heat and Signal-distortion overlays all turn together, and a tap
still lands in the room it is on. His decision by form: kept in this browser at once (localStorage), never in the
map's shared Save or Reset; so the layout every screen shares is set at 0° (Gap, L/R, Save, Reset and Fit to screen
greyed while turned, review A1), and a turned map draws its floors at the Gap nearest the saved one where none hides
the rooms below, never one that hides more than the saved Gap (display only, reviews B1 and B). A wall draws it
unturned. Pure Live (Live Tracker) shows the Overview's map, turned the same way, and flies to the spot on the map it
shows.

tests/js/overview_turn.mjs runs the real Overview and the real Pure Live on a house of three storeys.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")

_PARTS = ["found:", "unturned:", "press:", "cycle:", "readable:", "spacing:", "lock:", "slab:", "scale:", "layers:", "empty:", "tap:",
          "trails:", "fit:", "kept:", "invalid:", "wall:", "purelive:"]


@pytest.fixture(scope="module")
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "overview_turn.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", _PARTS)
def test_the_overview_turn_harness_covers_each_part(run, prefix) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def test_every_overview_turn_case_passes(run) -> None:
    assert not run["failures"], json.dumps(run["failures"][:6], indent=2, ensure_ascii=False)


def test_the_help_says_what_the_turn_does() -> None:
    src = (_WWW / "help_content.js").read_text(encoding="utf-8")
    a = src.index("  overview_3d_controls: {")
    body = src[a: src.index("\n  },", a)]
    assert 't("⟳ 90° — ' in body and "Kept in this browser" in body and "set at 0°" in body and "greyed" in body
