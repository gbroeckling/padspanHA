# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Finger sizes on the Atlas, measured in a real browser (the UI review of 2026-12-24: on the owner's wall the rail's
buttons were 32x32 with 4 px gaps, the drawers' 18 to 21 px tall, the person card's ✕ 21x16, drawer labels 10 px).

On the public demo built from this checkout (tests/gfx_browser.py; skipped without Playwright and Chrome, as in CI), a
touch screen as the owner's wall (1264x621, ?kiosk=1) and a phone (390x844): every control of the page, each drawer
of the rail and each card the map opens is walked and measured. Where the screen is touched each is at least 44x44
CSS px, its words at least 12 px, 8 px from its neighbours; the wall's rail buttons 56 px or more, with their words;
the house still whole on the wall, nothing scrolling. A mouse keeps its sizes (not measured here).
"""

from __future__ import annotations

import pytest

from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: F401  (the shared browser fixtures)

# Every control on screen in `scope` (a selector, through shadow roots), the drawing's own left out (the markers grow
# with the zoom and have their own 44 px halo): on top at its middle, its box, its smallest words; and each pair of
# neighbours closer than 8 px (one inside the other, as the emergency dial's centre in its ring, is one control).
_MEASURE = r"""(scope) => {
  const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const W = innerWidth, H = innerHeight;
  const topAt = (x, y) => { let e = document.elementFromPoint(x, y); while (e && e.shadowRoot) { const f = e.shadowRoot.elementFromPoint(x, y); if (!f || f === e) break; e = f; } return e; };
  const inScope = (n) => { for (let p = n; p; p = p.parentNode || p.host) if (p.matches && p.matches(scope)) return true; return false; };
  // A tick is its label (the target), a bare tick is measured as it is.
  const tick = (n) => n.tagName === 'INPUT' && n.type === 'checkbox';
  const ctl = all.filter(n => n instanceof HTMLElement && !(n.closest && n.closest('svg')) && inScope(n) && (
    (['BUTTON','SELECT','INPUT','TEXTAREA','SUMMARY'].includes(n.tagName) && !['radio','range','hidden'].includes(n.type) && !(tick(n) && n.parentElement && n.parentElement.tagName === 'LABEL'))
    || (n.tagName === 'LABEL' && [...n.children].some(tick))));
  const out = [];
  for (const n of ctl) {
    const r = n.getBoundingClientRect(); if (r.width < 2 || r.height < 2 || r.right < 0 || r.bottom < 0 || r.left > W || r.top > H) continue;
    const cs = getComputedStyle(n); if (cs.visibility === 'hidden' || +cs.opacity === 0 || cs.pointerEvents === 'none') continue;
    const cx = Math.min(W - 1, Math.max(0, r.left + r.width / 2)), cy = Math.min(H - 1, Math.max(0, r.top + r.height / 2));
    const t = topAt(cx, cy); if (!t || !(t === n || n.contains(t) || t.contains(n) && n.tagName === 'INPUT' || (t.getRootNode().host && n.contains(t.getRootNode().host)))) continue;
    let fs = parseFloat(cs.fontSize) * (n.currentCSSZoom || 1);
    for (const k of n.querySelectorAll('*')) if ([...k.childNodes].some(x => x.nodeType === 3 && x.textContent.trim())) fs = Math.min(fs, parseFloat(getComputedStyle(k).fontSize) * (k.currentCSSZoom || 1));
    out.push({ el: n, l: (n.getAttribute('aria-label') || n.textContent || n.value || n.tagName).trim().replace(/\s+/g, ' ').slice(0, 30),
      x: r.left, y: r.top, w: r.width, h: r.height, fs: Math.round(fs * 10) / 10 });
  }
  const gaps = [];
  for (let i = 0; i < out.length; i++) for (let j = i + 1; j < out.length; j++) { const a = out[i], b = out[j];
    if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
    const dx = Math.max(0, Math.max(a.x, b.x) - Math.min(a.x + a.w, b.x + b.w)), dy = Math.max(0, Math.max(a.y, b.y) - Math.min(a.y + a.h, b.y + b.h));
    const inside = (p, q) => p.x >= q.x - .5 && p.y >= q.y - .5 && p.x + p.w <= q.x + q.w + .5 && p.y + p.h <= q.y + q.h + .5;
    if (dx === 0 && dy === 0 && (inside(a, b) || inside(b, a))) continue;
    if ((dx === 0 || dy === 0) && Math.max(dx, dy) < 7.5) gaps.push([a.l, b.l, Math.round(Math.max(dx, dy))]); }
  return { n: out.length, small: out.filter(q => q.w < 43.5 || q.h < 43.5).map(q => [q.l, Math.round(q.w), Math.round(q.h)]),
           smallText: out.filter(q => q.fs < 12).map(q => [q.l, q.fs]), gaps }; }"""
_RAIL = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  return all.filter(n => n.classList && n.classList.contains('lv-railbtn')).map(n => { const r = n.getBoundingClientRect(), w = n.querySelector('.lv-railword');
    return { icon: (n.querySelector('.lv-railicon') || n).textContent.trim(), word: w ? w.textContent : '', x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height }; }); }"""
# The wall's map: the stage from the rail to the card's right edge and the card's whole height, the house's floors in
# it, nothing scrolling sideways (the demo's own bar above the page is the demo's, not the wall's).
_FILL = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const R = (n) => { const r = n.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const st = all.find(n => n.classList && n.classList.contains('lv-stage')), card = all.find(n => n.classList && n.classList.contains('lv-mapcard'));
  const rail = all.find(n => n.classList && n.classList.contains('lv-rail')); const se = document.scrollingElement;
  const slabs = all.filter(n => n.getAttribute && n.getAttribute('data-role') === 'floorslab').map(R).filter(q => q[2] > q[0]);
  return { sideways: se.scrollWidth > se.clientWidth, stage: st && R(st), card: card && R(card), rail: rail && R(rail), slabs }; }"""
# Each rail button's word: on as many lines as it has words (never broken inside one), inside its button, and the button
# inside the rail's row (a phone) or column (the wall).
_RAIL_WORDS = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const rail = all.find(n => n.classList && n.classList.contains('lv-rail')); if (!rail) return null; const R = rail.getBoundingClientRect();
  return [...rail.querySelectorAll('.lv-railbtn')].filter(b => b.getBoundingClientRect().width > 0 && getComputedStyle(b).display !== 'none').map(b => {
    const w = b.querySelector('.lv-railword'), r = b.getBoundingClientRect(), q = w.getBoundingClientRect(), cs = getComputedStyle(w);
    const lines = Math.round(q.height / (parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.15));
    return { word: w.textContent, words: w.textContent.trim().split(/\s+/).length, lines, cut: w.scrollWidth > w.clientWidth + 1,
      inside: q.left >= r.left - 0.5 && q.right <= r.right + 0.5 && q.top >= r.top - 0.5 && q.bottom <= r.bottom + 0.5,
      inRail: r.top >= R.top - 0.5 && r.bottom <= R.bottom + 0.5 }; }); }"""
# The Atlas in another language: its Home Assistant's language (the demo's is English).
_LANG = r"""(lang) => { const a = window.__demo.app, d = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(a), 'hass');
  Object.defineProperty(a, 'hass', { configurable: true, get() { return a._hass; }, set(v) { d.set.call(a, { ...v, language: lang, locale: { language: lang } }); } });
  a.hass = window.__demo.hass; return true; }"""
# A room's name pressed as a finger does (pointerdown, then the click), without needing its 2 px label under a finger.
_PRESS_ROOM = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const n = all.find(n => n.classList && n.classList.contains('lroom')); if (!n) return false;
  n.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, composed: true, pointerType: 'touch', isPrimary: true }));
  n.dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); return true; }"""


def _open_touch(gfx_demo, query: str, viewport, mobile: bool, init: str | None = None, wait: int = 3500):
    ctx = gfx_demo.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, locale="en-US", has_touch=True,
                                       is_mobile=mobile, device_scale_factor=2 if mobile else 1.5)
    if init:
        ctx.add_init_script(script=init)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    pg.goto(gfx_demo.base + "index.html?" + query)
    pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
    pg.wait_for_timeout(wait)
    return pg, errors


def _walk(pg) -> dict:
    """The page closed, then each rail drawer open, then a room's sheet: measured."""
    got = {"closed": pg.evaluate(_MEASURE, ".lv-mapcard")}
    rail = pg.evaluate(_RAIL)
    got["rail"] = rail
    for icon, name in (("☰", "layers"), ("★", "presets"), ("⚙", "view")):
        b = next((r for r in pg.evaluate(_RAIL) if r["icon"] == icon), None)
        if not b:
            continue
        pg.touchscreen.tap(b["x"], b["y"])
        pg.wait_for_timeout(700)
        got[name] = pg.evaluate(_MEASURE, ".lv-drawer.open")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
    if pg.evaluate(_PRESS_ROOM):
        pg.wait_for_timeout(900)
        got["room sheet"] = pg.evaluate(_MEASURE, ".ps-card")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
    return got


def _assert_rail_words(pg, where: str) -> None:
    for lang in ("en", "de", "nl", "fr"):
        if lang != "en":
            pg.evaluate(_LANG, lang)
            pg.wait_for_timeout(1500)
        words = pg.evaluate(_RAIL_WORDS)
        assert words, (where, lang, "no rail")
        bad = [w for w in words if w["lines"] > w["words"] or w["cut"] or not w["inside"] or not w["inRail"]]
        assert not bad, (where, lang, "a rail word broken, cut off or out of its button", bad)


def _assert_finger_sized(got: dict) -> None:
    for name, m in got.items():
        if name == "rail":
            continue
        assert m["n"] > 0, (name, "nothing measured")
        assert not m["small"], (name, "under 44x44", m["small"][:8])
        assert not m["smallText"], (name, "words under 12 px", m["smallText"][:8])
        assert not m["gaps"], (name, "neighbours under 8 px apart", m["gaps"][:8])


def test_the_wall_is_finger_sized_and_its_rail_says_what_each_button_is(gfx_demo):
    pg, errors = _open_touch(gfx_demo, "page=atlas&kiosk=1", (1264, 621), mobile=False)
    try:
        got = _walk(pg)
        rail = got["rail"]
        assert len(rail) >= 4 and all(r["word"] for r in rail), rail
        assert all(r["w"] >= 56 and r["h"] >= 56 for r in rail), [(r["icon"], round(r["w"]), round(r["h"])) for r in rail]
        _assert_finger_sized(got)
        f = pg.evaluate(_FILL)
        st, card, rl = f["stage"], f["card"], f["rail"]
        assert not f["sideways"], ("the wall scrolls sideways", f)
        assert abs(st[0] - rl[2]) <= 1 and st[2] >= card[2] - 1 and abs(st[1] - card[1]) <= 1 and abs(st[3] - card[3]) <= 1, ("the map not edge to edge", f)
        # The house across the narrower stage, side to side, and filling it one way at least (a wall's regular view cuts
        # its top and bottom floors a bit, by design: lights_map.js wallCut).
        sl = f["slabs"]
        assert sl and all(q[0] >= st[0] - 2 and q[2] <= st[2] + 2 for q in sl), ("the house cut at the sides", f)
        span = (max(q[2] for q in sl) - min(q[0] for q in sl)) / (st[2] - st[0]), (max(q[3] for q in sl) - min(q[1] for q in sl)) / (st[3] - st[1])
        assert max(span) >= 0.9, ("the house far back on the wall", span, f)
        assert not errors, errors
    finally:
        pg.context.close()


@pytest.mark.parametrize("width", [390, 360])
def test_the_phones_rail_words_are_whole_in_every_language(gfx_demo, width):
    """A1, B5: on a phone the panel's `.card{word-break:break-word}` broke each rail word one letter a line and the row
    cut them off; German's "Ausblenden" ran out of its button. Each word is whole, inside its button, in its row; a
    phone too narrow for the row slides it sideways, whole."""
    pg, errors = _open_touch(gfx_demo, "page=atlas", (width, 844), mobile=True)
    try:
        _assert_rail_words(pg, f"phone {width}")
        assert not errors, errors
    finally:
        pg.context.close()


def test_the_walls_rail_words_are_whole_in_every_language(gfx_demo):
    pg, errors = _open_touch(gfx_demo, "page=atlas&kiosk=1", (1264, 621), mobile=False)
    try:
        _assert_rail_words(pg, "wall")
        assert not errors, errors
    finally:
        pg.context.close()


def test_the_phone_is_finger_sized_and_its_rail_row_has_words(gfx_demo):
    pg, errors = _open_touch(gfx_demo, "page=atlas", (390, 844), mobile=True)
    try:
        got = _walk(pg)
        rail = got["rail"]
        assert len(rail) >= 4 and all(r["word"] for r in rail), rail
        # The row: words under the icons, every button on the phone's width.
        assert len({round(r["y"]) for r in rail}) <= 2 and all(r["x"] + r["w"] / 2 <= 390 for r in rail), rail
        _assert_finger_sized(got)
        assert not errors, errors
    finally:
        pg.context.close()


# Every control of the map card's (the flat map's and Live Aboard's, by the rule lights_map.js lays overlays by) that the
# "Showing: … only" sign or the hidden rail's › lies over; and the hidden ›'s box.
_OVER = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const card = all.find(n => n.classList && n.classList.contains('lv-mapcard')); if (!card) return null;
  const R = (n) => { const r = n.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const shown = (n) => { const r = n.getBoundingClientRect(), cs = getComputedStyle(n); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity > 0; };
  const sign = card.querySelector('.lv-filter-sign'), rail = card.querySelector('.lv-rail'), hid = rail && rail.classList.contains('hidden') ? rail.querySelector('.lv-railbtn:last-child') : null;
  const ctl = [...card.querySelectorAll('button,select,input,[role=button],.lv-emerg-dial,.la3d-chiprow > *,.la3d-mchip,.la3d-pchip,.la3d-rchips > *,.la3d-compass,.la3d-bar > *,.la3d-card,.la3d-hud,.ps-robot-atlas,.ps-visitors-atlas,.psc-tile')]
    .filter(n => shown(n) && !(n.closest('.lv-drawer')) && !(n.closest('svg')) && !(sign && sign.contains(n)) && !(rail && rail.contains(n)));
  const meet = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
  const lab = (n) => (n.getAttribute('aria-label') || n.getAttribute('title') || n.className || n.tagName).toString().slice(0, 40);
  return { sign: sign && shown(sign) ? R(sign) : null, la3d: !!card.querySelector('.la3d') && shown(card.querySelector('.la3d')),
           signOver: sign && shown(sign) ? ctl.filter(n => meet(R(n), R(sign))).map(lab) : [],
           hidden: hid ? R(hid) : null, hiddenOver: hid ? ctl.filter(n => meet(R(n), R(hid))).map(lab) : [],
           signUnderHidden: hid && sign && shown(sign) ? meet(R(hid), R(sign)) : false,
           // Live Aboard's compass: tappable beside the › (the old 32 px › always lay over its top left, its middle too).
           compassFree: (() => { const c = card.querySelector('.la3d-compass'); if (!c || !shown(c)) return null; const r = c.getBoundingClientRect();
             const x = r.left + r.width * 0.8, y = r.top + r.height * 0.8;
             let e = document.elementFromPoint(x, y); while (e && e.shadowRoot) { const f = e.shadowRoot.elementFromPoint(x, y); if (!f || f === e) break; e = f; }
             return !!e && (e === c || c.contains(e)); })() }; }"""
_TAP_RAIL = r"""(icon) => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const b = all.find(n => n.classList && n.classList.contains('lv-railbtn') && (n.querySelector('.lv-railicon') || n).textContent.trim() === icon); if (!b) return false; b.click(); return true; }"""


@pytest.mark.parametrize("query,size,mobile", [("page=atlas&kiosk=1", (1264, 621), False), ("page=atlas3d&kiosk=1", (1264, 621), False),
                                               ("page=atlas", (390, 844), True), ("page=atlas3d", (1600, 900), False)])
def test_the_type_sign_and_the_hidden_rail_cover_no_control(gfx_demo, query, size, mobile):
    """A2, A3: in 3D with a type picked, the sign lay over Live Aboard's compass, ⋯ and Rooms ▾; with the rail hidden, the
    new 66x56 "› Controls" lay over the sign and the whole compass. The sign takes the first free place by rule, on
    the flat map and in 3D; the hidden › keeps the 32 px it always had, its word beside it only where free."""
    pg, errors = _open_touch(gfx_demo, query, size, mobile, init="localStorage.setItem('padspan_ha_lights_class','motion');", wait=9000)
    try:
        got = pg.evaluate(_OVER)
        assert got and got["sign"], ("no sign", got)
        assert not got["signOver"], ("the sign covers", got)
        assert pg.evaluate(_TAP_RAIL, "‹")
        pg.wait_for_timeout(900)
        got = pg.evaluate(_OVER)
        h = got["hidden"]
        assert h and h[2] - h[0] <= 33 and h[3] - h[1] <= 33, ("the hidden › larger than it was", got)
        # Its old place and size: over the compass's top left as it always was, the rest of it free; over nothing else.
        assert got["compassFree"] is not False and not [o for o in got["hiddenOver"] if not o.startswith("Compass")], ("the hidden › covers", got)
        assert not got["signUnderHidden"] and not got["signOver"], ("the sign covers", got)
        assert not errors, errors
    finally:
        pg.context.close()


def test_the_classic_layout_the_vacation_ticks_and_the_index_are_finger_sized(gfx_demo):
    """B2, B4, B3: the classic layout's bars stayed 25-36 px with 11 px words on a phone; the Vacation Mode options'
    ticks were bare 24 px boxes; the Light Index's ⋯ and Hide stood 1 px apart on a phone."""
    pg, errors = _open_touch(gfx_demo, "page=atlas", (390, 844), mobile=True)
    try:
        got = {}
        pg.evaluate("() => { const a = window.__demo.app; a.state._atlasLayoutV2 = false; a._render(); }")
        pg.wait_for_timeout(1500)
        got["classic"] = pg.evaluate(_MEASURE, ".lv-mapcard")
        pg.evaluate("() => { const a = window.__demo.app; a.state._atlasLayoutV2 = true; a._render(); }")
        pg.wait_for_timeout(1500)
        pg.evaluate(_TAP_RAIL, "★")
        pg.wait_for_timeout(700)
        opt = pg.evaluate("""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
          const b = all.find(n => n.tagName === 'BUTTON' && n.textContent.trim() === 'Options' && n.getBoundingClientRect().width > 0); if (b) b.click(); return !!b; }""")
        if opt:
            pg.wait_for_timeout(900)
            got["vacation options"] = pg.evaluate(_MEASURE, ".lv-vacation-opts")
            pg.keyboard.press("Escape"); pg.keyboard.press("Escape")
            pg.wait_for_timeout(500)
        pg.evaluate("""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
          const t = all.find(n => n.classList && n.classList.contains('lv-table')); if (t) t.scrollIntoView({ block: 'start' }); }""")
        pg.wait_for_timeout(700)
        got["light index"] = pg.evaluate(_MEASURE, ".lv-tablecard")
        _assert_finger_sized(got)
        assert not errors, errors
    finally:
        pg.context.close()


def test_the_type_sign_keeps_its_place_in_3d_while_free(gfx_demo):
    """Re-check B-b: on the wall in 3D the sign hopped between top left and top right (4 times a minute) as the Motion
    line changed width and the idle fade hid the 3D controls. It keeps its place while that is free: a control growing
    beside it or the fade does not move it; one coming over its spot does, to a free place."""
    pg, errors = _open_touch(gfx_demo, "page=atlas3d&kiosk=1", (1264, 621), False, init="localStorage.setItem('padspan_ha_lights_class','motion');", wait=9000)
    try:
        at0 = pg.evaluate(_OVER)["sign"]
        assert at0, "no sign"
        # The Motion line wider (still clear of the sign), and the wall gone idle (its controls faded).
        pg.evaluate("""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
          const m = all.find(n => n.classList && (n.classList.contains('la3d-mchip') || n.classList.contains('la3d-chiprow'))); if (m) m.style.paddingRight = '60px';
          const app = all.find(n => n.localName === 'padspan-lights-app'); if (app) app.removeAttribute('data-wall-active'); }""")
        pg.wait_for_timeout(11000)                                     # two polls: the card placed again each time
        at1 = pg.evaluate(_OVER)["sign"]
        assert at1 and abs(at1[0] - at0[0]) < 1 and abs(at1[1] - at0[1]) < 1, ("the sign moved with nothing over it", at0, at1)
        # A control over its spot: it goes, and to a free place.
        pg.evaluate("""(s) => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
          const card = all.find(n => n.classList && n.classList.contains('lv-mapcard')); const b = document.createElement('button');
          b.textContent = 'x'; b.style.cssText = `position:fixed;left:${s[0]}px;top:${s[1]}px;width:${s[2] - s[0]}px;height:${s[3] - s[1]}px;z-index:2`; card.appendChild(b); }""", at1)
        pg.wait_for_timeout(6000)
        got = pg.evaluate(_OVER)
        assert got["sign"] and abs(got["sign"][0] - at1[0]) + abs(got["sign"][1] - at1[1]) > 1 and not got["signOver"], ("the sign stayed under a control", got)
        assert not errors, errors
    finally:
        pg.context.close()


_EDGE_ROW = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const e = all.find(n => n.hasAttribute && n.hasAttribute('data-homes-edge')); if (!e) return null;
  const R = (n) => { const r = n.getBoundingClientRect(); return { l: r.left, r: r.right, t: Math.round(r.top), w: r.width, h: r.height }; };
  return { buttons: [...e.querySelectorAll('button')].filter(b => b.getClientRects().length).map(b => ({ word: (b.textContent || '').trim().slice(0, 20), ...R(b) })),
           boxes: [...e.children].filter(b => b.getClientRects().length).map(b => ({ word: (b.textContent || '').trim().slice(0, 20), ...R(b) })),
           cut: [...e.querySelectorAll('button')].filter(b => b.scrollWidth > b.clientWidth + 1).map(b => (b.textContent || '').trim()) }; }"""


def test_the_regrouped_phone_edge_row_fits_any_phone_in_every_language(gfx_demo):
    """The regrouped Atlas on a phone: the edge row (the floors, Flat | 3D, − Fit +, Go to ▾) lies inside the screen
    from 360 px wide, in en, de, nl and fr, as ONE row wherever it fits (the owner's pick: review Choice 7, B4): at
    390 px in English it is one row. Where it cannot be, two even rows, never one box alone. Every press stays 44 px."""
    seen = {}
    for width in (360, 390):
        pg, errors = _open_touch(gfx_demo, "page=atlas&layout=homes", (width, 800), mobile=True)
        try:
            for lang in ("en", "de", "nl", "fr"):
                if lang != "en":
                    pg.evaluate(_LANG, lang)
                    pg.wait_for_timeout(1500)
                row = pg.evaluate(_EDGE_ROW)
                assert row, (width, lang, "no edge row")
                out = [b for b in row["buttons"] if b["l"] < -0.5 or b["r"] > width + 0.5]
                small = [b for b in row["buttons"] if b["w"] < 43.5 or b["h"] < 43.5]
                assert not out, (width, lang, "past the screen's edge", out)
                assert not small, (width, lang, "under 44 px", small)
                tops = sorted({b["t"] for b in row["boxes"]})
                rows = [[b["word"] for b in row["boxes"] if b["t"] == t] for t in tops]
                seen[(width, lang)] = rows
                assert all(len(r) >= 2 for r in rows), (width, lang, "a box alone on its row", rows)
            assert not errors, errors
        finally:
            pg.context.close()
    print({f"{w} {lang}": len(r) for (w, lang), r in seen.items()})
    assert len(seen[(390, "en")]) == 1, ("390 px English is not one row", seen[(390, "en")])
