# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview's stacked floors follow Gap and L/R, Outdoor on or off.

The owner: "when i turned off outdoor on this view, all the floors now sit on
top of each other, and can't be adjusted with gap control. Even before gap was
not working as expected".

overview.js made its projection (fabricFrame) once per mount, holding the Gap
and L/R it was made with. The sliders changed only the slab depth and the
frame, so the floors stayed put; the next full render (Outdoor's settings
write, Save) jumped to wherever Gap had got to, a low one piling the floors on
one another, and the slider again did nothing. Every rebuild in place also
kept the frame frozen from the first build, so it fell back to a heuristic box
that cut the top floor off.

tests/js/overview_gap.mjs renders the real Overview on a house shaped like the
owner's (Basement, Main, Outside, Upper, no levels, elevations only) with the
same square room on every storey, and moves the sliders and the button.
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
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "overview_gap.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["found:", "load:", "gap:", "lr:", "outdoor:", "same:", "frame:", "cleanup:", "fit:", "wall:"])
def test_the_overview_gap_harness_covers_each_part(ov, prefix) -> None:
    got = {k: v for k, v in ov["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(ov['cases'])}"
    bad = [f for f in ov["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def test_every_overview_gap_case_passes(ov) -> None:
    assert not ov["failures"], json.dumps(ov["failures"][:6], indent=2, ensure_ascii=False)
