# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The graphics review's opt-in report words (2026-12-22, decision D4; the
owner's pick, "Also a GPU family").

client_fps could not say which page was slow (three classes: the Atlas, the 3D
house, anything else) nor whether the main thread or the drawing was the
trouble, and nothing said the browser's engine or graphics chip. Now, beside
it and from the same 3 s window: the frame rate and the main thread's busy
share by the page the screen shows, and once per page load the engine and the
chip's maker family. And whether a live map followed the poll
(overview_live:<form>:moved) on the maps whose updaters G1 gave each its own.
Counts and buckets only: never a GPU model, a browser string or a page address.

tests/js/gfx_report_words.mjs runs client_perf.js and iso_motion.js in node,
the probe on a pretend clock. Skipped (not failed) when node is unavailable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def got() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "gfx_report_words.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_the_lists_are_the_backend_s(got) -> None:
    assert tuple(got["lists"]["pages"]) == T.CLIENT_PAGES
    assert tuple(got["lists"]["busy"]) == T.CLIENT_BUSY
    assert tuple(got["lists"]["dev"]) == T.CLIENT_DEV
    assert tuple(got["lists"]["load"]) == T.CLIENT_LOAD
    assert tuple(got["lists"]["loadEntries"]) == T.CLIENT_LOAD_ENTRIES
    assert tuple(got["lists"]["poll"]) == T.ATLAS_POLL_MS
    # The 3D view's counters: its own list is the backend's house3d_ fix counters, each also on the view's own allow-list.
    assert set(got["house"]["gfx"]) == {e for e in T.GFX_FIX_EVENTS if e.startswith("house3d_")}
    assert tuple(got["house"]["fallbacks"]) == T.HOUSE3D_FALLBACK_KINDS and "house3d_fallback:load" in T.HOUSE3D_EVENTS
    assert got["house"]["counted"] == ["house3d_frame:lt17"], "the view counts a listed word, and nothing else"


def test_a_renderer_string_becomes_its_maker_family_and_nothing_more(got) -> None:
    g = got["gpu"]
    assert g["chrome_intel"] == g["firefox_intel"] == g["linux_mesa_intel"] == "intel"
    assert g["chrome_nvidia"] == "nvidia"
    assert g["chrome_amd"] == g["mac_ati"] == "amd"
    assert g["mac_amd_metal"] == "amd", "a Mac's AMD chip, named after Apple in Metal's string"
    assert g["mac_m1"] == g["safari"] == "apple"
    assert g["android_mali"] == "mali" and g["android_adreno"] == "adreno"
    assert g["swiftshader"] == g["llvmpipe"] == g["basic_render"] == "software"
    assert g["raspberry_pi"] == g["powervr"] == "other"
    # The browser won't say: nothing is sent, so "other" stays a real chip of another maker.
    assert g["masked_webkit"] is None and g["masked_mozilla"] is None and g["empty"] is None and g["none"] is None
    for fam in {v for v in g.values() if v}:
        assert T.event_allowed(f"client_dev:gpu_{fam}"), fam


def test_the_renderer_is_read_in_a_throwaway_context_given_back_at_once(got) -> None:
    r = got["renderer"]
    assert r["chromium"][0].startswith("ANGLE (NVIDIA") and r["chromium"][1] == ["WEBGL_debug_renderer_info", "WEBGL_lose_context"]
    assert r["firefox"][1] == ["WEBGL_lose_context"], "Firefox's own RENDERER is coarse already: no debug extension asked"
    assert r["masked_no_ext"][0] is None
    assert r["no_webgl"][0] is None and r["throws"][0] is None
    assert len(r["lost"]) == 3, "every context made is lost again (WEBGL_lose_context)"


def test_the_engine_comes_from_feature_tests(got) -> None:
    e = got["engine"]
    assert e["firefox"] == "engine_gecko" and e["safari"] == "engine_webkit" and e["chrome"] == "engine_chromium"
    assert e["ios_chrome"] == "engine_webkit", "every browser on an iPhone is WebKit underneath"
    assert e["webview_ua_only"] == "engine_chromium", "the user agent's engine token, only when no feature says"
    assert e["nothing"] is None and e["no_window"] is None


def test_the_page_word_is_what_the_screen_shows(got) -> None:
    p = got["pages"]
    assert p["ov_house"] == p["ov_empty"] == "overview_house"
    assert p["ov_flat"] == "overview_flat" and p["ov_grid"] == p["ov_plan"] == "overview_grid"
    assert p["ov_nomap"] == "other", "an Overview with no map drawn is none of the map forms"
    assert p["atlas_flat"] == "atlas_flat" and p["atlas_3d"] == "atlas_3d"
    assert (p["purelive"], p["training"], p["traceback"], p["calibration"], p["mapping"]) == (
        "purelive", "training", "traceback", "calibration", "mapping")
    assert p["settings"] == p["sim_elsewhere"] == "other"
    assert set(p.values()) <= set(T.CLIENT_PAGES)


def test_the_busy_share_reads_timer_lateness(got) -> None:
    b = got["busy"]
    assert b["idle"] == 0 and b["empty"] == 0
    assert b["coarse_timer"] == 0, "a browser whose timers keep a 15.6 ms step is not busy for it"
    assert 0.3 < b["one_long_task"] < 0.36, "one 1 s task in 3 s"
    assert b["heavy"] > 0.6
    assert b["buckets"] == ["lt10", "lt10", "10_30", "10_30", "30_60", "30_60", "60up", "60up"]
    assert b["load"] == ["lt1", "lt1", "1_3", "1_3", "3_6", "3_6", "6up", "6up"]
    assert b["poll"] == [None, "lt20", "20_50", "20_50", "50_100", "50_100", "100up"], "the middle of a minute's polls"


def test_a_whole_minute_s_words_on_a_pretend_clock(got) -> None:
    r = got["runs"]
    idle = r["idle_overview_flat"]
    assert "client_fps:other:45up" in idle, "client_fps keeps its meaning"
    assert "client_fps_view:overview_flat:45up" in idle and "client_busy:overview_flat:lt10" in idle
    assert "client_dev:engine_webkit" in idle and "client_dev:gpu_apple" in idle
    heavy = r["heavy_atlas_3d"]
    assert "client_fps:sim:lt10" in heavy and "client_fps_view:atlas_3d:lt10" in heavy and "client_busy:atlas_3d:60up" in heavy
    assert not any(n.startswith(("client_dev:engine_", "client_dev:gpu_")) for n in heavy), "no feature, no WebGL: nothing"
    assert "client_busy:traceback:30_60" in r["long_task_traceback"]
    assert "client_busy:purelive:lt10" in r["coarse_timers_purelive"]
    # The Atlas inside the panel's Overview: the panel says the page, so each page load counts once.
    for k in ("embedded_atlas", "no_page_option"):
        assert not any(n.startswith(("client_fps_view:", "client_busy:", "client_dev:engine_", "client_dev:gpu_")) for n in r[k]), k
        assert any(n.startswith("client_fps:") for n in r[k]), k
    for run in r.values():
        for n in run:
            assert T.event_allowed(n), n


def test_the_atlas_poll_is_each_minute_s_middle_by_its_look(got) -> None:
    """atlas_poll (the graphics review's G3): lights_panel.js times each poll's redraw (notePoll); the probe sends the
    minute's middle at its tick, flat or 3d by the 3D house on screen."""
    r = got["runs"]
    assert [n for n in r["atlas_flat_polls"] if n.startswith("atlas_poll:")] == ["atlas_poll:flat:20_50"]
    assert [n for n in r["atlas_3d_polls"] if n.startswith("atlas_poll:")] == ["atlas_poll:3d:100up"]
    assert not any(n.startswith("atlas_poll:") for n in r["idle_overview_flat"]), "no poll noted, nothing sent"
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    poll = lp[lp.index("  async _poll(){"):lp.index("  async _loadModel(){")]
    assert "const t0 = performance.now();" in poll and "this._clientPerf.notePoll(performance.now() - t0)" in poll


def test_a_first_screen_s_time_is_from_where_the_wait_began(got) -> None:
    """client_load (the graphics review's G7, first_open.js): from navigation when PadSpan's page began within 15 s of
    it, else from that page's start; the earliest page start; each entry once; a page pressed first is no first open."""
    f = got["first"]
    assert f["opened_on_padspan"] == 4000 and f["clicked_in_later"] == 1200
    assert f["no_start_said"] == 500, "no page start said yet: the drawing itself is the start, soon after navigation"
    assert f["no_origin"] == 700
    assert f["earliest_start"] == 300
    assert f["untouched_before"] is True and f["untouched_after"] is False
    assert f["words"] == ["client_load:atlas_flat:lt1", None, None]
    assert T.event_allowed(f["words"][0])
    panel = (_WWW / "panel.js").read_text(encoding="utf-8")
    assert "_afterFirstDraw();\n      this._loadNote(v);" in panel.replace("\r\n", "\n")
    note = panel[panel.index("  _loadNote(v){"):panel.index("  /** A poll update that threw")]
    assert 'if (v !== "overview") { this._loadDone = true; this._loadMap = null; return; }' in note and '[data-padspan-map]' in note
    assert 'FIRST_OPEN.loadWord("overview")' in note
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert 'this._loadWord = FIRST_OPEN.loadWord("atlas_flat");' in lp and '$c.querySelector(".lv-mapcard")' in lp
    assert "this.state._telemetryOn = !!s.telemetry_enabled;\n        this._loadSay();" in lp.replace("\r\n", "\n")
    for page in (panel, lp):
        assert "m.notePageStart(_OPENED_AT);" in page
    # A press or a click ends a first open, said by the pages' own handlers: first_open.js hangs nothing on the window.
    fo = (_WWW / "first_open.js").read_text(encoding="utf-8")
    assert "addEventListener" not in fo and "export function noteTouched(){" in fo
    assert 'this.$content.addEventListener("pointerdown", _markPress, true);' in panel and "FIRST_OPEN.noteTouched();" in panel
    assert 'for(const kind of ["pointerdown", "click"]) this.addEventListener(kind, ()=>{ if(FIRST_OPEN) FIRST_OPEN.noteTouched(); }, true);' in lp



def test_the_overview_s_first_open_runs_until_its_map_is_drawn() -> None:
    """client_load:overview was sent at the first draw holding the map's element, which for the tilted map is its
    "Drawing the tilted map…" placeholder: the SVG is built two frames later (the review's C5). The tilted map now
    says when it is drawn (overview.js _padspanDrawn) and the time runs to then; a map that left the page first
    says nothing; a map drawn at once (the flat map, the room grid) is timed as it goes in. The Overview drawn again
    before its tilted map was in (the review's C1): the time runs to the new map. It was done at the first, which was
    gone, so nothing was sent and the new one was never timed. Another view drawn first still ends it. Run under node:
    panel.js's own _loadNote against a page holding each kind of map."""
    if _NODE is None:
        pytest.skip("node is not installed")
    panel = (_WWW / "panel.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    note = panel[panel.index("  _loadNote(v){"):panel.index("  /** A poll update that threw")]
    body = note[note.index("{") + 1:note.rindex("}")]
    ov = (_WWW / "views" / "overview.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    build = ov[ov.index("            isoDiv.innerHTML = buildIsoSVG(focusZ);"):]
    assert build.index("if (_drawn) { _drawn(); _drawn = null; }") < build.index("_isoProgressFill.style.transition = \"width 0.2s\";") < 2000
    assert "    outer._padspanDrawn = new Promise((r) => { _drawn = r; });" in ov
    script = """
const body = %s;
const run = async (map) => {
  const sent = [];
  let clock = 1000;
  const FIRST_OPEN = { loadWord: (e) => `client_load:${e}:${clock}` };
  const self = { _loadDone: false, $content: { querySelector: () => map }, _telemetryEvent: (w) => sent.push(w) };
  new Function("FIRST_OPEN", "v", body).call(self, FIRST_OPEN, "overview");
  const atSwap = sent.slice();
  clock = 2500;
  if (map && map.draw) map.draw();
  await new Promise((r) => setTimeout(r, 5));
  return { atSwap, after: sent };
};
const tilted = () => { const m = { isConnected: true }; m._padspanDrawn = new Promise((r) => { m.draw = r; }); return m; };
const left = tilted(); left.isConnected = false;
const out = { tilted: await run(tilted()), left: await run(left), flat: await run({ isConnected: true }) };
// Drawn again before the first map was in: the first is gone, the second is timed when it is drawn, once.
const again = async (thenView) => {
  const sent = [];
  let clock = 1000, map = tilted();
  const FIRST_OPEN = { loadWord: (e) => `client_load:${e}:${clock}` };
  const self = { _loadDone: false, $content: { querySelector: () => map }, _telemetryEvent: (w) => sent.push(w) };
  const note = (v) => new Function("FIRST_OPEN", "v", body).call(self, FIRST_OPEN, v);
  note("overview");
  const first = map;
  map = tilted(); first.isConnected = false;
  note("overview");
  if (thenView) note(thenView);
  clock = 2500; first.draw();
  await new Promise((r) => setTimeout(r, 5));
  clock = 3000; map.draw();
  await new Promise((r) => setTimeout(r, 5));
  note("overview");
  return sent;
};
out.again = await again(null);
out.elsewhere = await again("health");
console.log(JSON.stringify(out));
""" % json.dumps(body)
    res = subprocess.run([_NODE, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out["tilted"] == {"atSwap": [], "after": ["client_load:overview:2500"]}, out
    assert out["left"] == {"atSwap": [], "after": []}, out
    assert out["flat"] == {"atSwap": ["client_load:overview:1000"], "after": ["client_load:overview:1000"]}, out
    assert out["again"] == ["client_load:overview:3000"], out
    assert out["elsewhere"] == [], out

def test_the_3d_view_s_runs_and_words(got) -> None:
    h = got["house"]
    assert h["frames"] == ["house3d_frame:lt17", "house3d_frame:34_67"], "a run of 30 or more back to back, by its middle"
    assert h["ambient"] == ["house3d_ambient:pulse:lt1", "house3d_ambient:rain:60up", "house3d_ambient:people:60up"]
    assert h["quality"] == ["high_fast", "high_fast", "high", "low", "flat"]
    assert h["frame"] == ["lt17", "lt17", "17_34", "17_34", "34_67", "34_67", "67up"]
    assert h["rebuild"] == ["lt100", "lt100", "100_250", "100_250", "250_500", "250_500", "500up"]
    assert h["ambientB"] == ["lt1", "lt1", "1_10", "1_10", "10_60", "10_60", "60up"]


def test_the_3d_view_counts_where_each_thing_happens() -> None:
    """Where views/live_aboard.js counts (the browser-level proof is live_aboard_card.mjs report and heal)."""
    la = (_WWW / "views" / "live_aboard.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    restored = la[la.index("const onRestored = guard(() => {"):la.index('canvas.addEventListener("webglcontextlost", onLost);')]
    assert 'lost = null;\n      HOUSE.countHouse3dOnce("house3d_context_restored", send);' in restored
    live = la[la.index("  function animateLive(t){"):la.index("  function sizeSprites(){")]
    assert "liveMs = liveRate(t);\n    ambient.note(t, liveKinds);" in live
    rate = la[la.index("  function liveRate(now){"):la.index("  function animateLive(t){")]
    assert "liveKinds = { rain:" in rate and "wx.fallingKinds()" in rate
    frame = la[la.index("  const frame = guard((t) => {"):la.index("  // ── Furnish: the plan beside the 3D view (P2)")]
    assert "rafN++;" in frame and "frames++;\n      frameRun.drawn(rafN, t);" in frame
    assert "frameRun.end(); ambient.end(performance.now());" in frame, "a hidden view's runs end"
    assert 'FIRST_OPEN.loadWord("atlas_3d")' in frame and "house3d_rebuild:" in frame
    upd = la[la.index("  function update(p){"):]
    assert "if (shell) rebuildMs = Math.max(rebuildMs || 0, performance.now() - buildFrom);" in upd
    dq = la[la.index("  function decideQuality(){"):la.index("  // ── the camera: PadSpan's own orbit")]
    assert "HOUSE.qualityWord(step.use, quality.measured.high)" in dq and "HOUSE.qualityWord(null)" in dq
    assert "house3d_retry:${retryFrom}:ok" in dq and "house3d_retry:${retryFrom}:fail" in la
    td = la[la.index("  function teardown(){"):la.index("  function teardown(){") + 400]
    assert "frameRun.end(); ambient.end(performance.now());" in td
    assert "detach(){ try { fileLoad = null; frameRun.end(); ambient.end(performance.now());" in la
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    assert "_laRetryFor.set(h3.slot, why);" in lm and "la3dSlot().attach(isoDiv, { ...la3dData(), retry: _laRetryTake(h3.slot) });" in lm
    wx = (_WWW / "views" / "live_aboard_weather.js").read_text(encoding="utf-8")
    assert "fallingKinds(){" in wx


def test_a_redraw_s_moved_markers_are_new_centres(got) -> None:
    m = got["moves"]
    assert m["same"] == 0 and m["one_moved"] == 1 and m["one_came"] == 1 and m["one_left"] == 0
    assert m["rings_count_once"] == 3 and m["no_element"] == 0


def test_each_live_map_says_its_form_and_how_many_it_moved() -> None:
    ov = (_WWW / "views" / "overview.js").read_text(encoding="utf-8")
    assert 'outer.setAttribute("data-padspan-poll", _ovForm);' in ov and "return merged.moved;" in ov
    assert 'next.setAttribute("data-padspan-poll", _ovForm);' in ov and 'mapEl.setAttribute("data-padspan-poll", _ovForm);' in ov
    assert "spotsMoved(drawnSpots(shown), drawnSpots(next))" in ov
    assert '_ovForm = "house";' in ov.split("function renderIsoFloorStack(){", 1)[1].split("const TILE=", 1)[0], \
        "a room grid's map drawn again as the house is the house"
    panel = (_WWW / "panel.js").read_text(encoding="utf-8")
    polled = panel[panel.index("  _overviewPolled(){"):panel.index("  _patchError(e){")]
    assert 'this.state.view === "purelive" ? "purelive" : part.getAttribute("data-padspan-poll")' in polled
    assert "VIEWS.overview.liveMovedWord(form, moved)" in polled and "this._telemetryOnce(word)" in polled
    assert "page: () => this._perfPage()," in panel
    pl = (_WWW / "views" / "purelive.js").read_text(encoding="utf-8")
    assert 'liveMovedWord?.("purelive", moved)' in pl and "ctx.actions.telemetryOnce(word)" in pl
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert 'page: ()=>this._embedded ? null : { page:"atlas" },' in lp


def test_the_install_base_page_and_the_summary_name_every_new_word(tmp_path) -> None:
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    for fam in ("client_fps_view", "client_busy", "client_load", "overview_live", "atlas_poll", "house3d_retry",
                "house3d_frame", "house3d_quality", "house3d_rebuild", "house3d_ambient"):
        assert f'a === "{fam}"' in ib, fam
    for key in ('"house3d_fallback:load"', "house3d_context_restored:", '"ui_error_kind:patch"'):
        assert key in ib, key
    for w in T.CLIENT_DEV:
        if w.startswith(("engine_", "gpu_")):
            assert f"{w}:" in ib, w
    script = _ROOT / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    day = date.today().isoformat()
    usage = {"client_fps_view:overview_house:lt10": 98, "client_busy:overview_house:60up": 90, "client_busy:atlas_3d:lt10": 30,
             "client_dev:engine_chromium": 4, "client_dev:gpu_software": 1, "client_dev:gpu_intel": 3,
             "overview_live:purelive:moved": 1, "ui_error_kind:patch": 2, "house3d_fallback:load": 1}
    rep = {"install_id": "aaaaaaaa-1111-4111-8111-111111111111", "version": "0.38.371", "day": day,
           "env": {"hw": {"cpus": 4, "ram": "4g", "arch": "x86_64", "install": "os", "board": "generic_x86"}}, "usage": usage}
    d = tmp_path / "r"
    d.mkdir()
    (d / f"{day}.jsonl").write_text(json.dumps({"recv_day": day, "report": rep}) + "\n", encoding="utf-8")
    out = subprocess.run([sys.executable, str(script), str(d)], capture_output=True, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60)
    assert out.returncode == 0, out.stderr
    s = out.stdout[out.stdout.index("Graphics: minutes by frame rate"):]
    assert "overview_house  fps lt10 98 | busy 60up% 90" in s, s
    assert "atlas_3d        fps - | busy lt10% 30" in s, s
    assert "engines (page loads): chromium 4" in s and "graphics chips (page loads): intel 3, software 1" in s, s
    assert "overview_live:purelive:moved" in s and "ui_error_kind:patch" in s and "house3d_fallback:load" in s, s


def test_the_readme_says_what_the_page_words_carry_and_never() -> None:
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    if "the complete list:" not in readme:
        pytest.skip("this README only summarises the report (the Bright derivation's)")
    for text in ("how busy the browser's main thread was", "the browser's engine (Chromium, WebKit or Gecko)",
                 "graphics chip's maker family", "never a device model, a browser string, a GPU name or a page address",
                 "whether a live map moved a marker after a poll", "how long the first screen took to draw",
                 "how long the Atlas's updates take", "whether it got its graphics back or tried again by itself",
                 "its files didn't load",
                 # A chip of none: the processor draws (software rendering), not "none" (the review's C6).
                 "Qualcomm Adreno, drawn by the processor, or another maker"):
        assert text in readme, text
