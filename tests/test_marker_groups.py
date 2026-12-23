# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview's maps: one device's marker never hides another's, and one a step from another keeps its own spot
(views/marker_groups.js layoutMarks, the rule the Atlas's beacons go by too).

The owner, 2026-12-14: "One beacon should never hide another, put both in the label, or find a better solution"
(MaschineBOX, last heard 18 hours earlier, drawn bright on top of Alex's iPhone in the Office). Then 2026-12-22: "In a
large room with lots of space for individual location spotting of beacons, you code grabs a bunch and puts them
together. Kinda killing the purpose of the software. You need an in between step where beacons not right on top of
each other still can be displayed". The Tilted and Flat maps grouped devices whose NAME plates would touch, and a
group's taller plate took in the next device too: his four living-room tags metres apart were one list on the Tilted
map, and every device in a room one list on the Flat map.

tests/js/overview_marker_groups.mjs renders both maps for real: two devices 5 cm apart are one chip that names both
beside it and in its hover, and opens on a tap round itself; his four tags at his Overview's size on the screen each
have their own dot and name, the trailer's tag and the Pixel 0.32 m apart too (dots are one group only where they
overlap by more than half: the owner's "text offset?", the names stepping aside); a wider screen shows all four apart;
a pair that was one chip stays one a little apart (the map's memory); in Pure Live's zoom the markers are laid out for
the size they show at; the Flat map's five devices in one room each have their own dot and name, are one chip naming
the first and four more only when the map is so small their dots are on top of each other, part again when a wheel
zooms in, and a tap reaches the chip (the drag box no longer holds every press, and a mouse let go elsewhere ends the
drag); and the rule itself.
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
def ov() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "overview_marker_groups.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["drawn:", "spot:", "open:", "alone:", "house:", "size:", "steady:", "zoomed:",
                                    "flat apart:", "flat chip:", "flat zoom:", "flat tap:", "rule:"])
def test_overview_marker_groups(ov, prefix):
    names = [n for n in ov["cases"] if n.startswith(prefix)]
    assert names, f"no case named {prefix!r}: {sorted(ov['cases'])}"
    bad = [f for f in ov["failures"] if f["name"].startswith(prefix)]
    assert all(ov["cases"][n] for n in names) and not bad, json.dumps(bad, indent=1)[:3000]
