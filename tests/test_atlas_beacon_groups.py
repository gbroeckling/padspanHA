# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Atlas's beacons, each at its own spot (the owner, 2026-12-22).

"In a large room with lots of space for individual location spotting of
beacons, you code grabs a bunch and puts them together. Kinda killing the
purpose of the software. You need an in between step where beacons not right
on top of each other still can be displayed(,text offset?) what you are
grouping now is way too aggressive." Beacons whose NAMES would touch were one
group, judged in drawing units as if the map were never zoomed, and a group's
list grew with every name and took in the next beacon too: four tags metres
apart in his living room were one list at every zoom.

tests/js/atlas_beacon_groups.mjs runs it for real (iso_lights.js buildIsoSVG,
beaconLayout and relayBeacons, marker_groups.js, lights_map.js's card,
atlas_aboard.js's tags layer) in a 10 x 9.3 m open living room and kitchen:
two beacons 1.5 m apart are two dots with two readable names not on each
other; two on one spot are one chip naming both that a tap opens; a shut
chip names two or three, else the first and how many more, and nobody with
Hide codes; 0.3 m apart they merge zoomed out and split zoomed in; his
trailer's tag and Pixel 0.32 m apart are two dots with their names apart at
the builder's usual size (dots are one group only where they overlap by more
than half); a pair wobbling round that line stays one chip; a name a crowd
pushed out onto a line comes back beside its dot once the crowd has gone, and
names in a still crowd settle within a few polls and stay put;
names and an opened group stay on the drawing; a faded floor's chips take no tap; a
guest's name keeps off its ring; a chain's chip stands on one of its
beacons; a layer drawn for its size is not laid out again, one with no size
yet is once it has one, and the size the host's box was last measured at is
the next poll's (one watch on the box, not on each drawing); a wall's --wall-ui makes them that much bigger
through the real card; the sidebar's tags keep their names apart too.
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


@pytest.mark.parametrize("prefix", ["apart:", "spot:", "chip:", "zoom:", "house:", "names:", "steady:", "edge:", "ghost:",
                                    "guest:", "chain:", "relay:", "wall:", "tags:"])
def test_each_part(run, prefix) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)[:4000]


def test_the_host_lays_the_beacons_out_once_for_their_size_on_the_screen() -> None:
    """relayBeacons writes the size it measured in the map's memo (memo.ppu), after each drawing and each zoom
    (lights_map.js applyZoom) and when its watch on the map's box sees it sized; the Atlas's card hands that to the
    next drawing as opts.beaconPx, with the map's memory and, on a wall, its --wall-ui (the sidebar Atlas's wallUi);
    Traceback the same through its house state, after each frame."""
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    zoom = lm[lm.index("  const applyZoom = (byHand = false) => {"):]
    zoom = zoom[:zoom.index("\n  };\n")]
    assert "relayBeacons(isoDiv, _beaconsOf(view).memo);" in zoom
    build = lm[lm.index("  const rebuildISO = () => {"):]
    build = build[:build.index("    const svgStr = buildIsoSVG(")]
    assert "beaconPx: _beaconsOf(view).memo.ppu || 0, beaconMemo: _beaconsOf(view).memo," in build
    assert "screenScale: WALL && host.wallUi ? host.wallUi() : 1," in build
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert "wallUi: ()=>Math.max(1, this._wallMode.ui || 1)," in lp
    tb = (_WWW / "views" / "traceback.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "houseActivity.relayBeacons?.(mapDiv, hs.beaconMemo);" in tb
    ha = (_WWW / "views" / "house_activity.js").read_text(encoding="utf-8")
    assert "export { relayBeacons };" in ha
    assert "beaconPx: hs.beaconMemo?.ppu || 0, beaconMemo: hs.beaconMemo || (hs.beaconMemo = {})," in ha
