# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Atlas readable and reachable, nothing moved (the UI review of 2026-12-24, step 1).

tests/js/atlas_readable.mjs runs the sidebar's map card for real: words on the rail, Escape on its drawers, the type
filter's sign and its dimmed taps, the real zoom, wheel zoom, the floor badge's name. tests/js/dialog_keys.mjs runs
the one close every card has and where a card goes (its "close" and "home" cases). What a run under the DOM shim cannot
see (finger sizes need a real layout) is held here as the rules that make it, and measured in a real browser by
tests/test_atlas_touch_sizes.py.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "atlas_readable.mjs"
_NODE = shutil.which("node")


def _src(rel: str) -> str:
    return (_WWW / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["words", "drawer", "filter", "dimmed", "zoom", "wheel", "badge"])
def test_the_atlas_readable(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1, ensure_ascii=False)[:4000]


def test_the_house_button_says_where_it_takes_you():
    """🏠's word is the place it leads to: Live Aboard from the flat map, the flat map ("Map") from 3D."""
    js = _src("views/lights_map.js")
    assert 'const word = b3.querySelector(".lv-railword"), want = on ? t("Map") : t("Live Aboard");' in js


def test_the_first_run_box_and_the_tip_say_what_a_press_does_now():
    """A tap on a light's code switches it (it is the light); brightness and colour are a hold; a hold on a motion tile
    opens its week, so the tiles are not read-only (real-atlas.md finding 19)."""
    lp = _src("lights_panel.js")
    assert "Tap its code, or press and hold" not in lp and "tiles are read-only" not in lp
    assert 't("Tap a light to switch it. Press and hold it for brightness, colour, effects and fan speed;' in lp
    assert "hold a motion tile for its last 7 days.\")" in lp
    assert 't("hold it for brightness and colour")' in lp and 't("tap a sensor to read it, hold a motion tile for its week")' in lp


def test_one_wall_scale_for_every_card():
    """The room sheet and the robovac card grew a fixed 1.35x on a wall and the other cards did not (atlas-inventory
    B9): one rule for every card where it is mounted (dialog_keys.js CARD_CSS): the wall's own --wall-ui, never under
    that 1.35, so no card on a wall is smaller than it was."""
    for rel in ("views/lights_map.js", "views/robovac_card.js"):
        assert '"1.35"' not in _src(rel) and "/ 1.35)" not in _src(rel), rel
    dk = _src("views/dialog_keys.js")
    assert '".ps-card{--ps-z:1;zoom:var(--ps-z)}.ps-card.ps-wall{--ps-z:max(1.35,var(--wall-ui,1))}"' in dk
    assert 'if (onWall(inLayer && !onBody ? inLayer : root && root.host ? root : from)) box.classList.add("ps-wall");' in dk
    lp = _src("lights_panel.js")
    # The page's card layer, in a shadow root of its own, not as the panel's Overview (moved between its redraws).
    assert 'layer.setAttribute("data-ps-cards", "");' in lp and 'layer.attachShadow({ mode:"open" });' in lp
    assert "if(!this._embedded){" in lp[lp.index("// The cards and sheets this page opens go here"):][:600]
    # The wall's pixel shift never moves the layer (its cards' fixed boxes would be held to its empty one).
    assert '!(el.hasAttribute && el.hasAttribute("data-ps-cards"))' in _src("views/wall_mode.js")


def test_the_emergency_card_and_the_robovac_card_close_as_the_others():
    """The two cards the shim cannot open on its own: the same ✕, tap outside and Escape, inside the page."""
    lp = _src("lights_panel.js")
    assert lp.count('KEYS ? KEYS.closeButton(close) : el("button",{style:act, title:t("Close"), onclick:close},"✕"),') == 2
    assert "release = KEYS.showCard(sheet, { overlay, close, from: this.shadowRoot });" in lp
    # The robot's card takes the keys from the host (a 3D view's heal reaches robovac_card.js: one copy of the keys).
    assert "cards:KEYS, from:this.shadowRoot" in lp
    rc = _src("views/robovac_card.js")
    assert "import(`./dialog_keys.js" not in rc
    assert 'if (K) o.release = K.showCard(sheet, { overlay, close: closeRobovacCard, from: api.from || null, modal: false });' in rc


def test_escape_puts_the_drawers_away_held_again_in_place():
    js = _src("views/lights_map.js")
    assert "view._drawerKeys = _holdKeys(d, {" in js and "...(take ? {} : { swap: before })" in js
    dk = _src("views/dialog_keys.js")
    assert "if (was >= 0) stack[was] = h; else stack.push(h);" in dk


def test_finger_sizes_follow_touch_not_the_screen_width():
    """Where the screen is touched (CSS any-pointer: coarse) and always on a wall, the page carries data-touch and its
    controls take at least 44x44, 12 px words and 8 px between neighbours; a wall's rail buttons 56 px at its scale.
    One place per kind: the page's controls (styles.css :host([data-touch])), the cards (dialog_keys.js CARD_CSS)."""
    lp = _src("lights_panel.js")
    assert 'window.matchMedia("(any-pointer: coarse)")' in lp
    assert 'if(!!(mq && mq.matches) || this.hasAttribute("data-wall")) this.setAttribute("data-touch", "");' in lp
    css = _src("styles.css")
    assert ":host([data-touch]) :is(.lv-drawer,.lv-toolbar,.lv-presetbar,.lv-layerbar,.lv-hero,.lv-coach,.lv-vacation,.lv-filter-sign,.lv-tablecard,.lv-alone-anchor)" in css
    assert "min-height:44px;min-width:44px;box-sizing:border-box;font-size:max(12px,1em)}" in css
    assert ":host([data-touch]) .lv-railword{font-size:12px}" in css and ":host([data-touch]) .lv-railbtn{min-height:48px}" in css
    assert ":host(:not([data-app])) .lv-mapcard.lv-display.lv-wall .lv-railbtn{min-height:56px}" in css
    assert ":host([data-touch]) .lv-zoomseg{gap:8px;" in css
    # The stage, the legend and the drawers make room for the rail as wide as its words need.
    assert ".lv-mapcard.lv-display .lv-stage{border-radius:0;border:none;width:calc(100% - var(--lv-rail-w));margin-left:var(--lv-rail-w);" in css
    assert "margin-left:calc(var(--lv-rail-w) * var(--wall-ctl,var(--wall-ui,1)))}" in css
    dk = _src("views/dialog_keys.js")
    assert "min-height:44px!important;min-width:44px!important" in dk and "font-size:12px!important" in dk


def test_the_rail_and_filter_are_counted_closed_words_only():
    """The review: the rail was not counted at all. Which drawer is opened, the sign's ✕, a tap on a dimmed device and
    wheel zoom, each a closed word the report allows and the nightly summary names."""
    want = {"atlas_rail:layers", "atlas_rail:presets", "atlas_rail:view", "atlas_filter:clear", "atlas_filter:dimmed_tap",
            "atlas_zoom:wheel"}
    assert T.ATLAS_RAIL_EVENTS == want
    assert all(T.event_allowed(e) for e in want) and not T.event_allowed("atlas_rail:kitchen")
    js = _src("views/lights_map.js")
    for word in ("`atlas_rail:${view.drawer}`", '"atlas_filter:clear"', '"atlas_filter:dimmed_tap"', '"atlas_zoom:wheel"'):
        assert word in js, word
    script = _ROOT / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    assert {k for k, _ in S._ATLAS_RAIL} == want
    out = S.atlas_rail_section([{"install_id": "a", "usage": {"atlas_rail:layers": 3, "atlas_zoom:wheel": 1}},
                                {"install_id": "b", "usage": {"atlas_rail:layers": 2, "atlas_filter:clear": 1}}])
    assert out[0].startswith("Atlas rail, type filter and wheel zoom")
    assert any("☰ Filter drawer opened" in x and " 5 " in x and "2 installs" in x for x in out)
    assert any("✕ pressed" in x and " 1 " in x for x in out) and not any("dimmed" in x for x in out)
    assert S.atlas_rail_section([])[-1].strip() == "none reported"


def test_wheel_zoom_takes_the_maps_shared_step():
    """pan_zoom.js's attachPanZoom does not fit the flat map (a transform with its own drag, pinch and double-click,
    where the flat map zooms by the drawing's width and the stage's scroll and has its own pinch and double tap); its
    wheel zoom (ctrl or ⌘ + the wheel, stepped by how far it turned) lives there instead."""
    pz = _src("views/pan_zoom.js")
    assert "export function wheelFactor(e)" in pz and "zoomAt(e.clientX - r.left, e.clientY - r.top, wheelFactor(e));" in pz
    js = _src("views/lights_map.js")
    assert "export function wheelZoom(e)" in pz and "PZ.wheelZoom(e)" in js and "if (!(e.ctrlKey || e.metaKey) || (h3 && la3dOn())) return;" in js


def test_the_iphone_apps_page_is_touched_and_no_wall():
    """A5: the iPhone app's page sets data-wall beside data-app (a phone in a hand): it gets finger sizes (data-touch),
    never the wall's card scale or the wall's 56 px rail."""
    lp = _src("lights_panel.js")
    app = lp[lp.index("    if(this._app()){\n      this.setAttribute(\"data-wall\", \"\");"):]
    assert "this._touchOn();" in app[:app.index("return;")]
    dk = _src("views/dialog_keys.js")
    assert 'if (h.hasAttribute && h.hasAttribute("data-app")) return false;' in dk
    assert ":host(:not([data-app])) .lv-mapcard.lv-display.lv-wall .lv-railbtn{min-height:56px}" in _src("styles.css")


def test_neighbours_and_ticks_keep_apart_on_touch():
    """B3: the robovac's corner clears ⛶ at ⛶'s own height (they touched at 0 px once ⛶ grew to 44); the index's row
    buttons 8 px apart. B4: a tick's label is its target."""
    js = _src("views/lights_map.js")
    assert "return Math.max(full ? (Number(full.offsetHeight) || 32) + 12 : 0, row, rows);" in js
    assert 'return el("label", { class: "lv-vac-check" }, [c]);' in js
    css = _src("styles.css")
    assert ":host([data-touch]) label:has(> input[type=checkbox]){" in css and ":host([data-touch]) .lv-table td.lv-map > :is(button,.lv-act){margin:4px}" in css


def test_the_sign_keeps_its_place_while_it_is_free():
    """Re-check B-b: in 3D the sign hopped between corners as the Motion line changed width and the wall's idle fade hid
    controls. Its own place is the first one tried (kept across a card built anew), faded controls still count."""
    js = _src("views/lights_map.js")
    assert "const places = sign.style.left ? [[s.left, s.top]] : [], step = 12;" in js and "view._signAt = [left, top];" in js
    free = js[js.index("function _freePlace("):]
    free = free[:free.index("\n}\n")]
    assert 'cs.visibility === "hidden" || cs.display === "none"' in free and "opacity" not in free


def test_the_sign_keeps_clear_of_the_3d_bar_and_live_aboard_reads_the_rail():
    """At the merge with the 3D view's finger-sized bar: the sign's avoid list holds the bar's groups, the chips, the
    compass and the cards; Live Aboard's view takes the rail's width from --lv-rail-w itself (no override from here)."""
    js = _src("views/lights_map.js")
    avoid = js[js.index("const _AVOID = "):js.index("function _freePlace(")]
    for sel in (".la3d-bar > *", ".la3d-pchip", ".la3d-rchips > *", ".la3d-compass", ".la3d-card", ".la3d-chiprow > *"):
        assert sel in avoid, sel
    assert "RAIL_3D_CSS" not in js
    la = _src("views/live_aboard.js")
    assert "width:calc(100% - var(--lv-rail-w,44px));margin-left:var(--lv-rail-w,44px)" in la
    assert "margin-left:calc(var(--lv-rail-w,44px) * var(--wall-ctl,var(--wall-ui,1)))" in la


def test_each_rail_word_has_one_translation_whichever_group_comes_last():
    """B5 again: the German rail read "Verbergen" or the cut-off "Ausblenden" by which of the lights panel's groups
    arrived last (i18n.js useLanguage merges them as they come), as "Hide" stood in atlas1.json and atlasmap2.json with
    two words. In each language a rail word has one translation across the groups the lights panel loads."""
    groups = json.loads(re.search(r"const I18N_GROUPS = (\[.*?\]);", _src("lights_panel.js")).group(1))
    for lang in ("de", "nl", "fr"):
        cats = {g: json.loads((_WWW / "i18n" / lang / f"{g}.json").read_text(encoding="utf-8")) for g in groups
                if (_WWW / "i18n" / lang / f"{g}.json").exists()}
        for word in ("Filter", "Presets", "View", "Live Aboard", "Map", "Show", "Hide", "Controls", "Announce"):
            seen = {g: c[word] for g, c in cats.items() if word in c}
            assert len(set(seen.values())) <= 1, (lang, word, seen)
