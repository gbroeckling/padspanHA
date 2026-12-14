# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One device's marker never hides another's (views/marker_groups.js; the owner, 2026-12-14: "One beacon should never
hide another, put both in the label, or find a better solution").

On the owner's Overview MaschineBOX, last heard 18 hours earlier, was drawn bright on top of Nicole's iPhone in Nicole's
Office: each marker was drawn on its own, the later one's plate covering the first one's name, and the Tilted map used
its own away test instead of the one the rest of PadSpan uses.

tests/js/overview_marker_groups.mjs renders the real Overview: a present phone and an away beacon on one spot become
one group, one dot with a count and one plate listing both (the phone first, the beacon marked away), each line its
own marker; a car elsewhere is drawn alone as before; and the grouping rule itself.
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
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["drawn:", "group:", "plate:", "lines:", "alone:", "never hidden:", "rule:"])
def test_overview_marker_groups(ov, prefix):
    names = [n for n in ov["cases"] if n.startswith(prefix)]
    assert names, f"no case named {prefix!r}: {sorted(ov['cases'])}"
    bad = [f for f in ov["failures"] if f["name"].startswith(prefix)]
    assert not bad, json.dumps(bad, indent=1)[:3000]
