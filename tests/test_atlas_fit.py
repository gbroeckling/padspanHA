"""How big the house is drawn on a wall (views/atlas_fit.js), 2026-11-19.

The owner, for the sixth time: the wall "keeps loading with the view in the
map very small, with tons of space around it". Every earlier fix tuned one
saved spacing that every screen and two views shared. The rule now: a wall
arranges its floors for its own shape each time it draws, and checks after
every drawing that the house is as large as the screen allows.

tests/js/atlas_fit.mjs runs the rule and the measure (no DOM). Here: each part
of it passes, and the wall is wired to it and to nothing saved.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _js(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def fit() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    args = [_NODE, str(Path(__file__).parent / "js" / "atlas_fit.mjs"), str(_WWW)]
    dump = os.environ.get("PADSPAN_FIT_DUMP", "")       # a real house's model_get, to hold it there too
    if dump:
        args.append(dump)
    # timeout: only a guard against a hang (the harness times nothing). About 40 s alone on the developer's PC; on a
    # machine busy with the whole suite (-n auto) it ran past the 300 s this was.
    res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=1200)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["box:", "best:", "saved:", "judge:", "plate:", "edge:", "cut:", "puzzle:"])
def test_each_part_of_the_rule(fit, prefix) -> None:
    got = {k: v for k, v in fit["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(fit['cases'])[:8]}"
    bad = [f for f in fit["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def test_every_house_was_tried_on_every_screen(fit) -> None:
    names = [k for k in fit["cases"] if k.startswith("best:") and "nearly every room in sight" in k]
    assert len(names) >= 5 * 6, names                   # four fixture houses and the estate, six screen shapes


def test_a_wall_that_asks_arranges_its_own_floors_and_every_other_wall_stacks_them_as_saved() -> None:
    lm = _js(_WWW / "views" / "lights_map.js")
    # before the frame is built, every time a card is; and again when a kept card's wall changed shape
    assert "  if (WALL) _fitWall(host, view, floors);\n" in lm
    assert lm.index("if (WALL) _fitWall(host, view, floors);") < lm.index("let _frame = frameOfView();")
    assert "if (WALL && _fitWall(lightsHostForTier(next), view, next.floors || [])) return false;" in lm
    # optional: without the module a wall draws as it did
    assert 'const FIT = await import(`./atlas_fit.js${new URL(import.meta.url).search}`)\n  .catch(' in lm
    # a hand on Spacing or L/R stands for this page; Reset view gives the fit back
    assert lm.count("if (WALL) view.fitByHand = true;") == 2 and "view.fitByHand = false;" in lm
    # the box hugs the house on a wall only
    assert "...(WALL ? { hugX: true } : {})," in lm
    panel = _js(_WWW / "lights_panel.js")
    # only a wall that asks (?arrange=1): the owner wants the floors stacked as saved, one on top of the other
    assert 'if (view.fitByHand || host.wallArrange !== true) { view.fitted = false; return false; }' in lm
    assert '_wallArranges(){ try { return new URLSearchParams(location.search).get("arrange") === "1"; } catch(_) { return false; } }' in panel
    assert '_wallFitted(){ return this.hasAttribute("data-wall") && this._wallArranges() && !this._view.fitByHand; }' in panel
    assert "wallArrange: this._wallArranges()," in panel
    load = panel[panel.index("async _loadSettings(applyView=true){"):panel.index("// Per-light shape overrides")]
    assert "if(!this._wallFitted()){\n          this._view.floorGap = s.overview_iso_floor_gap ?? 150;" in load
    save = panel[panel.index("async _saveSettings(){"):panel.index("async _saveSettings(){") + 900]
    assert "const gaps = this._wallFitted() ? {} : { overview_iso_floor_gap: this._view.floorGap, overview_iso_horiz_gap: this._view.horizGap };" in save
    assert "wallStage: ()=>{" in panel and 'r === "90" || r === "270" ? [h, w] : [w, h]' in panel


def test_the_wall_checks_itself_after_every_drawing_and_never_stays_far_back() -> None:
    lm = _js(_WWW / "views" / "lights_map.js")
    draw = lm[lm.index("  const rebuildISO = () => {"):lm.index("  // Pinch on the drawing zooms about the fingers")]
    assert "    applyZoom();\n" in draw and "    if (edgecutOn()) edgecut(); else { edgecutOff(); wallCut(); }\n    if (WALL) checkFill();\n" in draw
    assert draw.index("    applyZoom();\n") < draw.index("    if (edgecutOn()) edgecut(); else { edgecutOff(); wallCut(); }")
    check = lm[lm.index("  const checkFill = () => {"):lm.index("  let drawnWhole = false;")]
    # judged against the size THIS stage allows, at 100%, for the whole house, and never over a person's own zoom
    assert "FIT.bestLayout(shapes, sw, sh)" in check and "FIT.shortfall(drawnAt100(), best && best.px)" in check
    # and only over an arrangement the wall made itself: a saved stack is measured and left alone
    # and never on a screen with Edgecut ticked, which goes further in by its own rule
    assert "if (short.known && short.low && whole && view.fitted && (view.zoom || 1) === 1 && !view.zoomByHand && !edgecutOn()) {" in check
    assert "if (h3 && la3dOn())" in check or "(h3 && la3dOn())" in check          # not while the 3D house shows
    for key in ("fillRatio", "fillLow", "fillCloser", "fillZoom", "fitted"):
        assert f"isoDiv.dataset.{key} = " in check, key
    assert "if (byHand) view.zoomByHand = (view.zoom || 1) !== 1;" in lm
    # said once a page in the opt-in report, from what the stage carries
    panel = _js(_WWW / "lights_panel.js")
    assert 'querySelector(".lv-stage[data-fill-ratio]")' in panel
    assert 'send("wall_fill:" + (st.dataset.fillCloser === "1" ? "closer" : st.dataset.fillLow === "1" ? "low" : "ok"));' in panel
    from custom_components.padspan_ha import telemetry as T
    assert {"wall_fill:ok", "wall_fill:low", "wall_fill:closer"} <= T.SCREEN_EVENTS
    assert all(T.event_allowed(e) for e in ("wall_fill:ok", "wall_fill:low", "wall_fill:closer"))


def test_a_wall_has_no_scroll_bars() -> None:
    css = _js(_WWW / "styles.css")
    assert ".lv-mapcard.lv-display.lv-wall > .lv-stage{scrollbar-width:none}" in css
    assert ".lv-mapcard.lv-display.lv-wall > .lv-stage::-webkit-scrollbar{display:none}" in css


def test_the_tool_that_checks_a_wall_reads_what_the_page_says() -> None:
    tool = _ROOT / "tools" / "wall_fill_check.py"
    if not tool.exists():
        pytest.skip("no tools/ in this tree (the Bright derivation carries none)")
    src = tool.read_text(encoding="utf-8")
    assert "[data-fill-ratio]" in src and "padspan-lights?kiosk=1" in src and "page=atlas&kiosk=1" in src
    assert "return 1 if bad else 0" in src


def test_edgecut_100_percent_goes_back_to_edgecut_not_the_whole_house() -> None:
    """The owner, 2026-11-24: moved the map, pressed Fit, and "it seems to completely forget it's in edgecut mode".
    With Edgecut ticked, 100% lets go of the hand's zoom and pan and frames Edgecut again, centred; without it, 100%."""
    lm = _js(_WWW / "views" / "lights_map.js")
    mid = lm[lm.index('const zoomMid = el("button"'):lm.index('}, zoomPct());')]
    assert "if (edgecutOn()) { view.zoomByHand = false; view.edgecut = false; edgecut(); return; }" in mid
    assert mid.index("edgecutOn()") < mid.index("view.zoom = 1.0; applyZoom(true);")
    la = _js(_WWW / "views" / "live_aboard.js")
    assert "function angle(n){\n    preset(n, true);\n    if (edgecutOn()) edgeFrame(true);\n  }" in la
    assert 'if (how === "fit") { angle("fit"); return true; }' in la
    assert "edgeLeave(); preset(" not in la                           # an angle no longer turns it off


def test_a_wall_cuts_its_top_and_bottom_floors_a_bit_and_keeps_its_own_frame() -> None:
    # The owner, 2026-12-07: "edgecut is for left to right, the regular mode should always have cut the top and bottom
    # floors a bit ... and gets remembered".
    lm = _js(_WWW / "views" / "lights_map.js")
    cut = lm[lm.index("  const WALL_FRAME = "):lm.index("  let drawnWhole = false;")]
    # the whole house only, never over Edgecut or the 3D house, never over a hand at work
    assert "const wallFrameOk = () => WALL && !!FIT && !edgecutOn() && !puzzleOn() && getFocusZ(view.focusIdx) === null" in cut
    assert "if (!wallFrameOk() || view.zoomByHand || Date.now() - handAt < 3000) return;" in cut
    # the frame this screen kept, else the regular cut, centred
    assert "const goal = kept || { zoom: FIT.cutZoom(view.zoom || 1, R, st), fx: 0.5, fy: 0.5 };" in cut
    assert 'const WALL_FRAME = "padspan_wall_frame";' in cut and "localStorage.setItem(WALL_FRAME, JSON.stringify(f))" in cut
    # a zoom or a pan by hand on a wall is kept; Edgecut turned off frames the regular view again
    assert "if (byHand && WALL) { handAt = Date.now(); keepFrame(); }" in lm
    assert 'isoDiv.addEventListener("scroll", () => { if (Date.now() - handAt < 3000) keepFrame(); }, { passive: true });' in cut
    assert "view.wallCut = false;" in lm[lm.index("  const edgecutOff = () => {"):lm.index("  const WALL_FRAME = ")]
    # never the saved view the other screens share
    assert "overview_iso_zoom" not in cut


def test_puzzle_pieces_is_a_screens_own_line_worked_out_in_slices_and_kept() -> None:
    # The owner, 2026-12-07: "Add a layout mode called puzzle pieces, off by default".
    lm = _js(_WWW / "views" / "lights_map.js")
    assert 'const puzzleOn = () => DISPLAY && flatShow("puzzle") === true;' in lm
    # the whole house only, worked out for the stage as measured, again at every drawing
    assert "if (puzzleOn() && (view.focusIdx || 0) === 0) {" in lm
    assert "if (puzzleView(isoDiv)) _frame = frameOfView();" in lm
    # in slices, never in one go, kept by the screen, drawn again when ready
    assert "FIT.puzzleLayoutAsync(frameAt, w, h, { names, keepOut })" in lm
    assert 'const _PUZZLE_KEEP = "padspan_puzzle_v2";' in lm and "localStorage.setItem(_PUZZLE_KEEP, JSON.stringify([{ key, fit }, ...keptList().filter(e => e.key !== key)].slice(0, 4)))" in lm
    assert "fit = _puzzleLayout(host, floors, st[0], st[1], () => { if (isoDiv.isConnected) rebuildISO(); }, keepOut);" in lm
    # the frame, the weather's plates and the drawing all draw the same pieces
    assert lm.count("frameOfView()") >= 4 and "...(view.place ? { turn: view.turn || 0, place: view.place, roomPlates: true } : {})," in lm
    show = (_WWW / "views" / "live_aboard_show.js").read_text(encoding="utf-8")
    assert '{ key: "puzzle", group: "house",' in show and 'flat: true, dflt: false },' in show[show.index('{ key: "puzzle"'):show.index('{ key: "puzzle"') + 400]
    la = _js(_WWW / "views" / "live_aboard.js")
    assert 'for (const g of groups) g.rows = g.rows.filter(r => r.key !== "puzzle");' in la      # not in the 3D look's list


def test_a_drawing_made_whole_again_keeps_the_pan_of_the_floor_it_shows() -> None:
    """The owner's wall, Edgecut on (2026-12-25): the house ran off the right, under the regrouped edge column, with bare
    forest on the left, in the rail layout too (off the screen's edge). Edgecut centres the house once for its zoom and
    then moves only when that changes; a redraw that drew the whole <svg> again (Live Aboard's file arriving, the edge
    column measured) emptied the stage for a moment and the browser took the pan back to 0,0. Every redraw of the same
    floor now puts the pan back where it was, as a poll's does (keep.refresh), before Edgecut and the wall's frame look."""
    lm = _js(_WWW / "views" / "lights_map.js")
    draw = lm[lm.index("  const rebuildISO = () => {"):lm.index("  // Pinch on the drawing zooms about the fingers")]
    assert "const panX = isoDiv.scrollLeft, panY = isoDiv.scrollTop, sameFloor = drawnFloor === view.focusIdx;" in draw
    keep = "if (drawnWhole && sameFloor && (panX || panY)) { isoDiv.scrollLeft = panX; isoDiv.scrollTop = panY; }"
    assert keep in draw
    assert draw.index("const panX") < draw.index("drawStageSvg(isoDiv") < draw.index("    applyZoom();\n") < draw.index(keep) < draw.index("if (edgecutOn()) edgecut();")
