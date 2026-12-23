# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Atlas's beacons, each at its own spot (the owner, 2026-12-22).

"In a large room with lots of space for individual location spotting of
beacons, you code grabs a bunch and puts them together. Kinda killing the
purpose of the software. You need an in between step where beacons not right
on top of each other still can be displayed." Beacons whose NAMES would touch
were one group, judged in drawing units as if the map were never zoomed, and a
group's list grew with every name and took in the next beacon too: four tags
metres apart in his living room were one list at every zoom.

tests/js/atlas_beacon_groups.mjs runs it for real (iso_lights.js buildIsoSVG
and beaconLayout, marker_groups.js, atlas_aboard.js's tags layer) in a
10 x 9.3 m open living room and kitchen: two beacons 1.5 m apart at the
Atlas's usual size are two dots with two readable names not on each other;
two on one spot are one chip at any zoom that a tap opens; 0.3 m apart they
merge zoomed out and split zoomed in; his four tags at their 12-22 spots are
a group only where their dots overlap on the screen; a wall's label scale
makes the names as big as its rooms'; the sidebar's tags keep their names
apart too.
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
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "atlas_beacon_groups.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["apart:", "spot:", "zoom:", "house:", "names:", "wall:", "tags:"])
def test_each_part(run, prefix) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)[:4000]


def test_the_host_lays_the_beacons_out_again_for_their_size_on_the_screen() -> None:
    """After each drawing and each zoom (lights_map.js applyZoom), and after each Traceback frame."""
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    zoom = lm[lm.index("  const applyZoom = (byHand = false) => {"):]
    zoom = zoom[:zoom.index("\n  };\n")]
    assert "relayBeacons(isoDiv);" in zoom
    tb = (_WWW / "views" / "traceback.js").read_text(encoding="utf-8")
    assert "houseActivity.relayBeacons?.(mapDiv);" in tb
    ha = (_WWW / "views" / "house_activity.js").read_text(encoding="utf-8")
    assert "export { relayBeacons };" in ha
