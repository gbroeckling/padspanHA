"""iso_motion.js — the keyed morph and breadcrumb trails that give the
string-built iso maps actual movement instead of teleporting dots every poll
(gap #1 of the best-in-class roadmap, docs/BEST_IN_CLASS_ROADMAP.md).

Split in two on purpose (see iso_motion.js's own header):
  planObjectLayerMerge is PURE — plain {key, x, y, departing} descriptors in,
  a {kept, added, removed, swapped} plan out. No DOM, so it is tested
  directly here, the same way the rest of this codebase's pure logic is.
  mergeObjectLayer is the DOM-touching wrapper. It relies on innerHTML
  actually parsing markup into real nodes, which tests/js/dom_shim.mjs
  deliberately does not do (see that file's own header) — matching every
  other innerHTML-rebuild view in this codebase (overview.js's old object
  swap, traceback.js's frame renderer), it is verified live, not unit
  tested, except for the defensive null/undefined-input paths below which
  take the same short-circuit in the shim as in a real browser.

trailPush/trailSvg are pure data + string functions, tested directly.

Skipped (not failed) when node is unavailable.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_VIEWS = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
_SHIM = Path(__file__).parent / "js" / "dom_shim.mjs"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _run(tmp_path: Path, script_body: str) -> dict:
    shutil.copy(_VIEWS / "iso_motion.js", tmp_path / "iso_motion.mjs")
    shutil.copy(_SHIM, tmp_path / "dom_shim.mjs")
    script = (
        "import { install } from './dom_shim.mjs';\n"
        "install(globalThis);\n"
        "const IM = await import('./iso_motion.mjs');\n"
        + script_body
    )
    (tmp_path / "run.mjs").write_text(script, encoding="utf-8")
    res = subprocess.run([_NODE, str(tmp_path / "run.mjs")], capture_output=True,
                         text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, f"node failed:\n{res.stderr[-4000:]}"
    return json.loads(res.stdout.strip().splitlines()[-1])


# ── planObjectLayerMerge (pure) ──────────────────────────────────────────────

def test_matched_key_glides_instead_of_teleporting(tmp_path):
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge("
        "[{key:'a', x:10, y:10}], [{key:'a', x:50, y:10}]);\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert out["added"] == [] and out["removed"] == [] and out["swapped"] == 0, out
    assert out["kept"] == [{"key": "a", "index": 0, "from": [10, 10], "to": [50, 10], "glide": True}], out


def test_a_jump_larger_than_max_glide_snaps_instead(tmp_path):
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge("
        "[{key:'a', x:0, y:0}], [{key:'a', x:9999, y:0}], {maxGlidePx: 400});\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert len(out["kept"]) == 1 and out["kept"][0]["glide"] is False, \
        f"a re-layout (floor change, tether flip) must snap, not animate clear across the map: {out}"


def test_an_unmatched_fresh_key_is_added_and_a_missing_live_key_is_removed(tmp_path):
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge("
        "[{key:'a', x:0, y:0}], [{key:'b', x:5, y:5}]);\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert out["kept"] == [] and out["swapped"] == 0, out
    assert out["added"] == [{"key": "b", "index": 0}], out
    assert out["removed"] == ["a"], out


def test_a_departing_live_key_is_not_matched_as_a_live_predecessor(tmp_path):
    """The departing flag (set on a node mid-fade-out by mergeObjectLayer) is
    what stops a resurrected key from being glided from a half-faded corpse:
    planObjectLayerMerge must treat it as absent, so the same key reappearing
    is a fresh add, not a glide."""
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge("
        "[{key:'a', x:0, y:0, departing:true}], [{key:'a', x:5, y:5}]);\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert out["kept"] == [], out
    assert out["added"] == [{"key": "a", "index": 0}], out
    assert out["removed"] == [], "a departing node was never counted live, so it can't also be 'removed'"


def test_unkeyed_entries_are_counted_as_plain_swaps(tmp_path):
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge("
        "[{key:null, x:0, y:0}], [{key:null, x:9, y:9}]);\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert out == {"kept": [], "added": [], "removed": [], "swapped": 1}, \
        "markup with no key is never animated, only swapped"


def test_multiple_keys_preserve_fresh_order_via_index_after_a_reshuffle(tmp_path):
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge("
        "[{key:'a', x:0, y:0}, {key:'b', x:10, y:0}],"
        "[{key:'b', x:10, y:1}, {key:'c', x:20, y:0}, {key:'a', x:0, y:1}]);\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert out["removed"] == [], "both a and b are still present in the fresh set"
    assert out["added"] == [{"key": "c", "index": 1}], out
    # index reflects each key's position in the FRESH array, which is what
    # the DOM wrapper walks in order to rebuild z-order — b first, a last.
    kept_by_key = {k["key"]: k for k in out["kept"]}
    assert kept_by_key["b"]["index"] == 0 and kept_by_key["b"]["glide"] is True
    assert kept_by_key["a"]["index"] == 2 and kept_by_key["a"]["glide"] is True


def test_an_empty_fresh_set_marks_every_live_key_removed(tmp_path):
    out = _run(tmp_path, (
        "const plan = IM.planObjectLayerMerge([{key:'a', x:0, y:0}], []);\n"
        "console.log(JSON.stringify(plan));\n"
    ))
    assert out == {"kept": [], "added": [], "removed": ["a"], "swapped": 0}


def test_null_or_undefined_live_and_fresh_do_not_throw(tmp_path):
    out = _run(tmp_path, (
        "const p1 = IM.planObjectLayerMerge(null, null);\n"
        "const p2 = IM.planObjectLayerMerge(undefined, undefined);\n"
        "console.log(JSON.stringify({p1, p2}));\n"
    ))
    empty = {"kept": [], "added": [], "removed": [], "swapped": 0}
    assert out["p1"] == empty and out["p2"] == empty, out


# ── mergeObjectLayer — defensive plumbing only ───────────────────────────────
# Real node moves (glide/fade/z-order) are DOM surgery on innerHTML-parsed
# markup; the shim never parses innerHTML (see its own header), so that path
# is verified live, matching every other poll-swap view in this codebase.
# Only the short-circuit paths below take the identical branch in the shim
# as in a real browser (a null group, or html that parses to zero children).

def test_a_null_group_or_missing_html_does_not_throw(tmp_path):
    out = _run(tmp_path, (
        "const r1 = IM.mergeObjectLayer(null, '<g data-obj-key=\"a\"/>');\n"
        "const group = document.createElementNS('http://www.w3.org/2000/svg', 'g');\n"
        "const r2 = IM.mergeObjectLayer(group, undefined);\n"
        "console.log(JSON.stringify({r1, r2}));\n"
    ))
    assert out["r1"] == {"moved": 0, "added": 0, "removed": 0, "swapped": 0}
    assert out["r2"] == {"moved": 0, "added": 0, "removed": 0, "swapped": 0}


# ── trailPush / trailSvg ─────────────────────────────────────────────────────

def test_trail_push_dedupes_jitter_but_keeps_real_movement(tmp_path):
    out = _run(tmp_path, (
        "const trails = new Map();\n"
        "IM.trailPush(trails, 'k', 0, 0, 1000);\n"
        "IM.trailPush(trails, 'k', 1, 0, 1100, {minStepPx: 6});\n"  # sub-jitter, same point
        "IM.trailPush(trails, 'k', 50, 0, 1200, {minStepPx: 6});\n"  # real move
        "console.log(JSON.stringify(trails.get('k')));\n"
    ))
    assert len(out) == 2, f"a sub-threshold wobble must not become a second trail point: {out}"
    assert out[0]["x"] == 0 and out[0]["t"] == 1100, \
        "the jittered point's timestamp refreshes (the object is still here), its position does not"
    assert out[1] == {"x": 50, "y": 0, "t": 1200}


def test_trail_push_caps_length_and_prunes_by_age(tmp_path):
    out = _run(tmp_path, (
        "const trails = new Map();\n"
        "for (let i = 0; i < 20; i++) IM.trailPush(trails, 'k', i * 100, 0, i * 1000, {maxPoints: 5, maxAgeMs: 999999999});\n"
        "const capped = trails.get('k').length;\n"
        "const trails2 = new Map();\n"
        "IM.trailPush(trails2, 'k', 0, 0, 0, {maxAgeMs: 1000});\n"
        "IM.trailPush(trails2, 'k', 100, 0, 5000, {maxAgeMs: 1000});\n"  # far enough later the first ages out
        "console.log(JSON.stringify({capped, agedLen: trails2.get('k').length}));\n"
    ))
    assert out["capped"] == 5, out
    assert out["agedLen"] == 1, "a point older than maxAgeMs must be pruned on the next push"


def test_trail_svg_needs_at_least_two_points_and_fades_with_age(tmp_path):
    out = _run(tmp_path, (
        "const trails = new Map();\n"
        "IM.trailPush(trails, 'k', 0, 0, 0);\n"
        "const single = IM.trailSvg(trails, () => '#fbbf24', 100);\n"
        "IM.trailPush(trails, 'k', 10, 0, 100);\n"
        "const pair = IM.trailSvg(trails, () => '#fbbf24', 100);\n"
        "console.log(JSON.stringify({single, hasPair: pair.includes('<line'), hasColor: pair.includes('#fbbf24')}));\n"
    ))
    assert out["single"] == "", "one point is a position, not yet a trail — nothing to draw"
    assert out["hasPair"] and out["hasColor"], out


def test_trail_svg_prunes_aged_points_before_drawing(tmp_path):
    out = _run(tmp_path, (
        "const trails = new Map();\n"
        "IM.trailPush(trails, 'k', 0, 0, 0, {maxAgeMs: 1000});\n"
        "IM.trailPush(trails, 'k', 10, 0, 100, {maxAgeMs: 1000});\n"
        "const svg = IM.trailSvg(trails, () => '#fbbf24', 5000, {maxAgeMs: 1000});\n"  # both points now ancient
        "console.log(JSON.stringify({svg, remaining: trails.get('k').length}));\n"
    ))
    assert out["svg"] == "", "a trail whose points have all aged out draws nothing"
    assert out["remaining"] == 0, out


def test_trail_reframe_places_every_kept_point_again_from_where_it_was(tmp_path):
    """The Overview turned with ⟳ 90° (2026-12-24): a point keeps its map-own place (`at`) and is drawn again
    where the turned map puts it, with its age; one kept without it, or with no spot now, is let go."""
    out = _run(tmp_path, (
        "const trails = new Map();\n"
        "IM.trailPush(trails, 'k', 10, 20, 100, {at: {x: 1, y: 2}});\n"
        "IM.trailPush(trails, 'k', 11, 21, 200, {at: {x: 9, y: 9}});\n"     # jitter: the first point, its age refreshed
        "IM.trailPush(trails, 'k', 30, 40, 300, {at: {x: 3, y: 4}});\n"
        "IM.trailPush(trails, 'old', 5, 5, 300);\n"                         # kept before anything said where
        "IM.trailPush(trails, 'gone', 6, 6, 300, {at: {x: -1, y: 0}});\n"
        "IM.trailReframe(trails, (a) => (a.x < 0 ? null : [a.y * 100, -a.x * 100]));\n"
        "console.log(JSON.stringify({k: trails.get('k'), keys: [...trails.keys()]}));\n"
    ))
    assert out["k"] == [{"x": 200, "y": -100, "t": 200, "at": {"x": 1, "y": 2}},
                        {"x": 400, "y": -300, "t": 300, "at": {"x": 3, "y": 4}}], out
    assert out["keys"] == ["k"], "a trail left with no point it can place goes"


# ── keepLoopPhase / reduce motion (graphics review 2026-12-05, items 2 and 10) ─

def test_keep_loop_phase_counts_only_the_maps_loops_from_the_page_clock(tmp_path):
    """The maps' CSS loops (styles.css lv-loop-*) run from the page's clock
    (startTime 0), as SMIL's did, so a part a poll puts in again carries on in
    step; any other animation is left alone, as is one already counted."""
    out = _run(tmp_path, (
        "const mk = (name, startTime) => ({ animationName: name, startTime });\n"
        "const list = [mk('lv-loop-pool', 1234.5), mk('lv-loop-blink', null), mk('lv-wx-fall', 99), mk('lv-loop-air', 0), {}];\n"
        "const root = { getAnimations: (o) => (o && o.subtree ? list : []) };\n"
        "IM.keepLoopPhase(root); IM.keepLoopPhase(null); IM.keepLoopPhase({});\n"
        "console.log(JSON.stringify(list.map(a => a.startTime === undefined ? 'none' : a.startTime)));\n"
    ))
    assert out == [0, 0, 99, 0, "none"], out


def test_the_follow_ring_holds_its_first_frame_under_reduce_motion():
    """Follow's ring stays SMIL (it grows its radius under a 1.5 px line, which
    the compositor would thicken); when the device asks for reduced motion it
    is drawn still at its first frame (r 18, opacity 0.4), by the panel's one
    check, iso_motion.js prefersStill."""
    src = (_VIEWS / "follow.js").read_text(encoding="utf-8")
    assert "const { prefersStill } = await import(`./iso_motion.js${new URL(import.meta.url).search}`);" in src
    still = src[src.index("if (prefersStill()) s += "):]
    assert still.startswith('if (prefersStill()) s += `<circle cx="${tx}" cy="${ty}" r="18" fill="none" stroke="#5eead4" stroke-width="1.5" opacity="0.4"/>`;')
    assert '<animate attributeName="r" values="18;30;18"' in src and '<animate attributeName="opacity" values="0.4;0.1;0.4"' in src


def test_calibrations_endless_loops_hold_still_under_reduce_motion():
    """D2 (follow the OS everywhere): Calibration's endless SMIL (the live
    timer's ring, the guided walk's target and its capture ring) is left out
    under the panel's one check, iso_motion.js prefersStill, each ring held at
    its first frame (the target's disc at r 24, the rings unturned)."""
    src = (_VIEWS / "calibration.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "const { prefersStill } = await import(`./iso_motion.js${new URL(import.meta.url).search}`);" in src
    assert 'const _loop = (tag) => (prefersStill() ? "" : tag);' in src
    lines = src.split("\n")
    loops = [i for i, ln in enumerate(lines) if 'repeatCount="indefinite"' in ln]
    assert len(loops) == 5, loops
    for i in loops:
        assert "_loop(`<animate" in lines[i] or "(prefersStill() ? " in lines[i - 1], lines[i].strip()[:120]
    assert '(prefersStill() ? `<circle cx="${tx}" cy="${ty}" r="24" fill="rgba(59,130,246,.12)"/>`' in src
