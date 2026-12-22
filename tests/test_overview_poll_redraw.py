# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview on the poll (panel.js _overviewPolled, views/overview.js: each
part's own updater, the map drawn again and People in building's 30 s).

tests/js/overview_poll_redraw.mjs runs the real Overview under the DOM shim on
a house with no rooms drawn (the room grid, which does not update in place):
the poll draws only the map again, after 20 s, with a device new in the
snapshot; an open Track Your Phone card stays the same node and open;
occupancy_estimate and companion_discover are not asked again by the poll;
People in building asks again only once its 30 s are up, and the Overview drawn
again within them shows the last answer. The Rooms card counts the house's
rooms, and the ones with a device in them now on the line under it. Two views
drawing the same map (Pure Live's, then the Overview tab's): the first map's own
updater still draws the first map, in its own place.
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


@pytest.fixture(scope="module")
def polled() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "overview_poll_redraw.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["found:", "map:", "cards:", "calls:", "people:", "rooms:", "own:"])
def test_the_poll_redraws_only_the_live_parts(polled, prefix) -> None:
    got = [k for k in polled["cases"] if k.startswith(prefix)]
    assert got, (prefix, sorted(polled["cases"]))
    bad = [f for f in polled["failures"] if f["name"].startswith(prefix)]
    assert all(polled["cases"][k] for k in got) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)[:4000]


def test_the_harness_itself_ran(polled) -> None:
    assert not [f for f in polled["failures"] if f["name"] == "run"], polled["failures"]
    assert len(polled["cases"]) >= 7, sorted(polled["cases"])
