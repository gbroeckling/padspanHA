# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""prefers-reduced-motion (0.38.165): with the browser asking for less motion,
the Overview's dots (and Traceback's, the same iso_motion.js merge) stand where
they are instead of gliding and fading, and the Overview map is swapped without
its crossfade. Without the preference nothing changes."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.js_imports import together

_VIEWS = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
_NODE = shutil.which("node")


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_prefers_still_follows_the_browser(tmp_path):
    shutil.copy(_VIEWS / "iso_motion.js", tmp_path / "iso_motion.mjs")
    code = ("const IM = await import('./iso_motion.mjs');\n"
            "const none = IM.prefersStill();\n"
            "globalThis.matchMedia = (q) => ({ matches: q === '(prefers-reduced-motion: reduce)' });\n"
            "const on = IM.prefersStill();\n"
            "globalThis.matchMedia = () => ({ matches: false });\n"
            "const off = IM.prefersStill();\n"
            "globalThis.matchMedia = () => { throw new Error('x'); };\n"
            "const broken = IM.prefersStill();\n"
            # Asked every frame by the 3D view: one query made, its .matches read live (the review's C2).
            "let made = 0; const mq = { matches: false };\n"
            "globalThis.matchMedia = function (q) { made++; return this === globalThis ? mq : null; };\n"
            "for (let i = 0; i < 500; i++) IM.prefersStill();\n"
            "const before = IM.prefersStill(); mq.matches = true; const after = IM.prefersStill();\n"
            "console.log(JSON.stringify([none, on, off, broken, made, before, after]));\n")
    (tmp_path / "run.mjs").write_text(code, encoding="utf-8")
    res = subprocess.run([_NODE, str(tmp_path / "run.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout.strip().splitlines()[-1]) == [False, True, False, False, 1, False, True]


def test_the_merge_is_still_only_with_the_preference():
    im = _src(_VIEWS / "iso_motion.js")
    assert "const still = opts.still != null ? !!opts.still : prefersStill();" in im
    assert "const moveMs = still ? 0 : opts.moveMs != null ? opts.moveMs : 900;" in im
    assert "const fadeMs = still ? 0 : opts.fadeMs != null ? opts.fadeMs : 300;" in im
    # The glide and fade themselves are as they were.
    assert "node.style.transition = `translate ${moveMs}ms cubic-bezier(.22,.9,.35,1)`;" in im
    assert "node.style.transition = `opacity ${fadeMs}ms ease`;" in im


def test_the_overview_skips_its_crossfade_only_with_the_preference():
    ov = _src(_VIEWS / "overview.js")
    # (2026-12-22, the report's D4: drawnSpots and spotsMoved say what a redrawn map moved; 2026-12-24: the map's own
    # trailPush keeps each point's metres and storey, and trailReframe places the trails again when it is turned.)
    assert "{ mergeObjectLayer, trailPush: _ovTrailPush, trailSvg, trailReframe, prefersStill, keepLoopPhase, drawnSpots, spotsMoved }" in [
        p for p, _, f in together("views/overview.js") if f.name == "iso_motion.js"]
    assert ("      if (!_isoRebuiltOnce || prefersStill()) {\n        _isoRebuiltOnce = true;\n        doBuild();\n        return;\n      }\n"
            '      isoDiv.style.transition = "opacity 150ms ease";') in ov


def test_the_weather_and_the_3d_view_ask_the_one_check():
    """Graphics review 2026-12-05, item 10 (D2: follow the OS everywhere): the flat Atlas's weather, the 3D
    weather and the 3D view and its layers ask iso_motion.js prefersStill, never a copy of their own (the
    no-duplicate-code rule); the 3D view reaches it through live_aboard_house.js, which its layers import."""
    q = "(prefers-reduced-motion: reduce)"
    for name in ("atlas_weather.js", "live_aboard_weather.js", "live_aboard.js", "live_aboard_house.js", "live_aboard_devices.js",
                 "live_aboard_motion.js", "live_aboard_marks.js", "live_aboard_tracked.js", "live_aboard_panel.js",
                 "figure_card.js", "radio_verifier.js"):
        src = _src(_VIEWS / name)
        assert q not in src and "function reducedMotion" not in src, name
    # Nor anywhere else in the panel's code: the one matchMedia query is iso_motion.js's (CSS @media rules aside).
    www = _VIEWS.parent
    asking = sorted(str(p.relative_to(www)).replace("\\", "/") for p in www.rglob("*.js") if "vendor" not in p.parts
                    and re.search(r"matchMedia\(\s*[\"'`]\(prefers-reduced-motion", p.read_text(encoding="utf-8")))
    assert asking == ["views/iso_motion.js"], asking
    # The flat Atlas's weather the same way, as a module a 3D heal can reach (tests/test_import_stamps.py).
    imp = ("const { prefersStill } = await import(`./iso_motion.js${_shared}`)\n"
           "  .catch(() => import(`./iso_motion.js${new URL(import.meta.url).search}`))")
    assert imp + "\n  .catch(() => ({ prefersStill: () => false }));" in _src(_VIEWS / "atlas_weather.js")
    # The 3D view's files ask for the panel's own copy (_shared: never a retry's second one, the review's B1).
    assert "const { prefersStill } = await import(`./iso_motion.js${_shared}`)\n" in _src(_VIEWS / "live_aboard_weather.js")
    assert "export const { prefersStill } = await import(`./iso_motion.js${_shared}`)\n" in _src(_VIEWS / "live_aboard_house.js")
    la = _src(_VIEWS / "live_aboard.js")
    # Flights land at once; fans stand; a swing is at its end, a flash and a pulse still; Studio's arrival is skipped.
    assert "const u = HOUSE.prefersStill() ? 1 : Math.min(1, Math.max(0, (now - f.t0) / (f.ms || FLY_MS)))" in la
    assert "const now = HOUSE.prefersStill() ? [] : lights.filter(" in la
    assert "const k = still ? 1 : Math.min(1, Math.max(0, (t - o.t0) / (o.ms || SWING_MS)));" in la
    assert "if (HOUSE.prefersStill()) return;" in la[la.index("  function arrive(){"):la.index("  function arrive(){") + 400]
    assert la.count("still: HOUSE.prefersStill") == 2, "the people layer and the follow glide"
