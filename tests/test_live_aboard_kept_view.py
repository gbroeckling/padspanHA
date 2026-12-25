# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The view a hand left in Live Aboard, kept in this browser.

The owner, 2026-12-22: "when the atlas house is rotated, that rotation is lost
everytime the browser is restarted, that's not right", and "Same issue on the
3d view". The camera lived only in memory.

tests/js/live_aboard_kept_view.mjs runs the real 3D view, a page load being
its slot made again over the same storage: a drag on Mapping's builder is the
view it opens on next time; the Atlas's sidebar opens on its home turned as it
was left, and a home set by hand stays as set; a view kept looking off the
house is framed whole at its turn; a floor picked again gets its own back
(by its name: a floor deleted under it keeps it, a renamed one has none, and
no floor takes another's), and a flight to another floor never jumps to its
kept view first; a wall keeps none, so going home by itself
it rests on its Set as home view or the Atlas's angle, never a passer-by's
turn; going home, flights, Edgecut's framing and a walk are never kept, and
Edgecut opens at the kept turn; it is written at most once a second while a
hand is down on the house and as it lifts, and a wheel step or a bar press
(no lift to wait for) as it happens.

Held here too: one place for every screen (the view's slot, never a copy per
host), and the hosts' storage is the browser's.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_NODE = shutil.which("node")


def _js(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def harness() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "live_aboard_kept_view.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["reload:", "house:", "floors:", "wall:", "app:", "own:", "throttle:"])
def test_the_kept_view_harness_covers_each_part(harness, prefix) -> None:
    got = {k: v for k, v in harness["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(harness['cases'])}"
    bad = [f for f in harness["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)


def test_every_kept_view_case_passes(harness) -> None:
    assert not harness["failures"], json.dumps(harness["failures"][:4], indent=2, ensure_ascii=False)


def test_one_place_for_every_screen() -> None:
    """The view keeps it (live_aboard.js), by its slot: the Atlas's sidebar,
    full screen and wall ("atlas") and Mapping's builder ("builder") alike;
    the hosts only hand in the browser's storage, which they already did."""
    la = _js(_VIEWS / "live_aboard.js")
    assert 'const PREF_CAM = "cam_", CAM_KEEP_MS = 1000' in la
    assert "prefSet(PREF_CAM + slotKey, JSON.stringify(k));" in la and la.count("PREF_CAM + slotKey") == 2
    # Only a hand's moves are kept: the gestures, the bar's buttons by hand and north up; never while walking or
    # flying, and never on a wall (written or read: keepsCam).
    assert la.count("ownCam();") == 5 and "if (byHand) ownCam();" in la
    assert "if (walking() || cam.fly || !keepsCam()) return;" in la[la.index("function ownCam(){"):]
    # At most once a second only while a hand is down on the house (its lift writes the last): the view has no
    # timer for a write "a second later" (one timer only, the live read's clock).
    assert "writeCam(camPts.size > 0);" in la and la.count("setTimeout(") == 1
    assert "if (!keepsCam()) return null;" in la[la.index("function keptCams(){"):] and "const keepsCam = () => !wallScreen();" in la
    # A screen opens on it; the sidebar's home with none set is turned as it was left.
    assert "const a = keptTurn() || isoAngle(), g = frameFor(a.theta, a.phi, visiblePoints());" in la
    assert "const kept = edgecutOn() ? null : keptCam(camKey());" in la
    lm = _js(_VIEWS / "lights_map.js")
    assert 'get: (k) => { try { return localStorage.getItem("padspan_la3d_" + k); }' in lm and "prefs: _laPrefs," in lm
    for host in (_WWW / "lights_panel.js", _VIEWS / "maps.js"):
        assert "PREF_CAM" not in _js(host) and "cam_" not in _js(host), host.name
