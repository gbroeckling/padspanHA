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
  const ctl = all.filter(n => n instanceof HTMLElement && ['BUTTON','SELECT','INPUT','TEXTAREA','SUMMARY'].includes(n.tagName)
    && !['checkbox','radio','range','hidden'].includes(n.type) && !(n.closest && n.closest('svg')) && inScope(n));
  const out = [];
  for (const n of ctl) {
    const r = n.getBoundingClientRect(); if (r.width < 2 || r.height < 2 || r.right < 0 || r.bottom < 0 || r.left > W || r.top > H) continue;
    const cs = getComputedStyle(n); if (cs.visibility === 'hidden' || +cs.opacity === 0 || cs.pointerEvents === 'none') continue;
    const cx = Math.min(W - 1, Math.max(0, r.left + r.width / 2)), cy = Math.min(H - 1, Math.max(0, r.top + r.height / 2));
    const t = topAt(cx, cy); if (!t || !(t === n || n.contains(t) || (t.getRootNode().host && n.contains(t.getRootNode().host)))) continue;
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
# A room's name pressed as a finger does (pointerdown, then the click), without needing its 2 px label under a finger.
_PRESS_ROOM = r"""() => { const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);
  const n = all.find(n => n.classList && n.classList.contains('lroom')); if (!n) return false;
  n.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, composed: true, pointerType: 'touch', isPrimary: true }));
  n.dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); return true; }"""


def _open_touch(gfx_demo, query: str, viewport, mobile: bool):
    ctx = gfx_demo.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, locale="en-US", has_touch=True,
                                       is_mobile=mobile, device_scale_factor=2 if mobile else 1.5)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    pg.goto(gfx_demo.base + "index.html?" + query)
    pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
    pg.wait_for_timeout(3500)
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
