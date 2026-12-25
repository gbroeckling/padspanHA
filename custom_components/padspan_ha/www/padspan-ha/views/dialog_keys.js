// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * The keyboard for the panel's cards, sheets, drawers and dialogs.
 *
 * The click-through test of 2026-11-20 found that Escape did nothing on the
 * phone menu, the Atlas builder guide, the flat Atlas's room, door and
 * receiver cards and Live Aboard's receiver cards (their ✕ and a tap outside
 * worked), and that the panel's dialog never took the keyboard: Tab walked
 * the page behind it, and on closing the focus fell to the page.
 *
 * holdKeys(box, o) gives one of them, once it is on the page:
 *   - Escape does what its close does (o.close): only the one opened last,
 *     and only when the key was pressed in it or with nothing focused, so an
 *     editor's own Escape or the 3D view's keys elsewhere keep theirs. One
 *     opened without o.close keeps its own Escape (the panel's dialog).
 *   - It takes the focus (o.focus, or the box itself, which shows no ring),
 *     so the keyboard is in it; o.take === false leaves the focus alone.
 *   - o.modal: Tab and Shift+Tab stay inside it while it is open.
 *   - When it closes (the release it returns), the focus goes back to what
 *     was pressed on the page to open it just now (a tile or a room on the
 *     map takes the focus without joining the Tab order), else to what had
 *     the focus when it opened, or to what replaced that if the view was
 *     drawn again meanwhile.
 * Nothing about how they look changes.
 *
 * showCard(box, o) / closeButton(close): the one way every card and sheet the
 * Atlas opens is put up and closed (the UI review of 2026-12-24 found five
 * different ✕, from 21x16 to 53x49 on the wall, a tap outside on some and not
 * others, and the room sheet 1.35x bigger on a wall than the light card):
 *   - it goes where the page's own scale reaches it (cardHome): on the Atlas
 *     page, its card layer, inside the wall's scale (--wall-ui), its turn
 *     (?wall_rotate) and its full screen; anywhere else document.body;
 *   - the same ✕ top right (closeButton), with a hidden "Close" for screen
 *     readers, at least 44x44 where the screen is touched (CARD_CSS);
 *   - a tap outside closes it, but only a tap that both began and ended
 *     outside: the release of the hold that opened it is no tap outside;
 *   - Escape closes it and the focus goes back to what opened it (holdKeys).
 *
 * keyOf / findKey: a view drawn again replaces the control that had the
 * focus; the panel puts the focus on its replacement (panel.js
 * _renderCurrentView, lights_panel.js _render), found by its id, its data-*
 * attributes, or failing those by its tag, words and title when no other
 * control there has the same.
 *
 * tests/js/dialog_keys.mjs drives it.
 */

// Its one word ("Close") in the panel's language (views/i18n.js; English is the key); loaded on its own, the English.
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: (s) => s }));

const TABBABLE = 'a[href],button,input,select,textarea,summary,[tabindex],[contenteditable=""],[contenteditable="true"]';

/** The element that has the focus, inside shadow roots too (null: nothing). */
export function deepActive(){
  const doc = globalThis.document;
  let a = doc ? doc.activeElement : null;
  while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  if (!a || a === doc.body || a === doc.documentElement) return null;
  if (a.shadowRoot) return null;               // a shadow host with nothing focused inside it
  return a;
}
/** n is box or inside it, across shadow roots. */
export function within(n, box){
  for (let p = n; p; p = p.parentNode || p.host) if (p === box) return true;
  return false;
}
const shown = (n) => !n.getClientRects || n.getClientRects().length > 0;
/** The controls Tab reaches inside box, in order. */
export function tabbables(box){
  return [...box.querySelectorAll(TABBABLE)].filter((n) => !n.disabled && n.tabIndex >= 0 && shown(n));
}
function put(n){
  try { n.focus({ preventScroll: true }); } catch (_) { /* focus is a nicety */ }
}
const up = (n) => (n.parentNode && n.parentNode.nodeType === 1 ? n.parentNode : (n.parentNode && n.parentNode.host) || null);

// What was pressed last. A tile, a row or a room on the map that opens a card
// is often no control, so nothing has the focus after a tap on it; the card
// gives the focus back to what was pressed.
let pressed = null;
{
  const w = globalThis.window;
  if (w && typeof w.addEventListener === "function") {
    w.addEventListener("pointerdown", (e) => {
      const p = typeof e.composedPath === "function" ? e.composedPath() : [];
      pressed = { t: p[0] || e.target, at: Date.now() };
    }, true);
  }
}
/** What a press just now was on, outside box: its nearest focusable element, else the element that is the
 *  clickable thing (where cursor: pointer starts). Null when there was no press just now. */
function pressedControl(box){
  if (!pressed || Date.now() - pressed.at > 2000) return null;
  let n = pressed.t;
  if (n && n.nodeType !== 1) n = up(n);
  if (!n || !n.isConnected || within(n, box)) return null;
  for (let p = n; p; p = up(p)) if (p.tabIndex >= 0 && !p.disabled) return p;
  const cursor = (x) => { try { return globalThis.getComputedStyle(x).cursor; } catch (_) { return ""; } };
  if (cursor(n) !== "pointer") return null;
  // The innermost that makes itself clickable (a row in a clickable card), else where cursor: pointer starts.
  for (let p = n; p && cursor(p) === "pointer"; p = up(p)) if (p.style && p.style.cursor === "pointer") return p;
  while (up(n) && cursor(up(n)) === "pointer") n = up(n);
  return n;
}

const words = (n) => String(n.textContent || "").replace(/\s+/g, " ").trim().slice(0, 120);
/** What finds n again after a redraw: its id, its data-* attributes, or its tag and words. */
export function keyOf(n){
  if (!n || typeof n.getAttribute !== "function") return null;
  const id = n.getAttribute("id");
  if (id) return { id };
  const tag = String(n.tagName || "").toLowerCase();
  const names = typeof n.getAttributeNames === "function" ? n.getAttributeNames() : [];
  const data = names.filter((k) => k.startsWith("data-")).map((k) => [k, n.getAttribute(k)]);
  if (data.length) return { tag, data };
  const text = words(n), label = n.getAttribute("aria-label") || n.getAttribute("title") || "";
  if (!text && !label) return null;
  // Words alone are often not enough (a Rename on every row): the nearest
  // element round it that has an id or data-* attributes (the row) says which.
  let anc = null;
  for (let p = up(n), i = 0; p && i < 6 && !anc; p = up(p), i++) {
    if (typeof p.getAttribute !== "function") break;
    const pn = typeof p.getAttributeNames === "function" ? p.getAttributeNames() : [];
    if (p.getAttribute("id") || pn.some((k) => k.startsWith("data-"))) anc = keyOf(p);
  }
  return { tag, text, label, anc };
}
const q = (v) => String(v).replace(/["\\]/g, "\\$&");
/** The one element in root that key names (null: none, or more than one). */
export function findKey(root, key){
  if (!root || !key || typeof root.querySelectorAll !== "function") return null;
  const sel = key.id ? `[id="${q(key.id)}"]` : key.data ? key.tag + key.data.map(([k, v]) => `[${k}="${q(v)}"]`).join("") : key.tag;
  let all;
  try { all = [...root.querySelectorAll(sel)]; } catch (_) { return null; }
  if (key.text !== undefined) all = all.filter((n) => words(n) === key.text && (n.getAttribute("aria-label") || n.getAttribute("title") || "") === key.label);
  // Some data-* change from one drawing to the next (a row's age): one of the
  // others alone that still names exactly one element.
  if (all.length !== 1 && key.data && key.data.length > 1) {
    // The most particular first (a short value, like an age, can name another one).
    for (const [k, v] of [...key.data].sort((a, b) => String(b[1]).length - String(a[1]).length)) {
      let one;
      try { one = root.querySelectorAll(`${key.tag}[${k}="${q(v)}"]`); } catch (_) { continue; }
      if (one.length === 1) return one[0];
    }
  }
  if (all.length !== 1 && key.anc) {
    const row = findKey(root, key.anc);
    return row ? findKey(row, { ...key, anc: null }) : null;
  }
  return all.length === 1 ? all[0] : null;
}
/** Focus what had it (from), or its replacement; false when neither is there. */
export function refocus(from){
  if (!from) return false;
  let n = from.el && from.el.isConnected ? from.el : null;
  if (!n && from.root && from.root.isConnected !== false) n = findKey(from.root, from.key);
  if (!n || n.disabled || typeof n.focus !== "function") return false;
  put(n);
  // What was pressed was no control (a tile, a room on the map): it takes the
  // focus back without joining the Tab order, and shows no ring for it.
  if (deepActive() !== n && typeof n.hasAttribute === "function" && !n.hasAttribute("tabindex")) {
    n.setAttribute("tabindex", "-1");
    if (n.style) n.style.outline = "none";
    put(n);
  }
  // A text field keeps where the caret was.
  if (from.sel && n !== from.el && typeof n.setSelectionRange === "function") {
    try { n.setSelectionRange(from.sel[0], from.sel[1]); } catch (_) { /* not a text field */ }
  }
  return deepActive() === n;
}
/** What refocus needs to find n again later. */
export function remember(n){
  if (!n) return null;
  let sel = null;
  try { if (typeof n.selectionStart === "number") sel = [n.selectionStart, n.selectionEnd]; } catch (_) { /* not a text field */ }
  return { el: n, key: keyOf(n), root: typeof n.getRootNode === "function" ? n.getRootNode() : null, sel };
}

// Open ones, the last opened last.
const stack = [];
// o.open, when given, says whether it is still open, on the page or not (a box the poll moves into its new map card is
// off the page for a moment); without it, while its box is on the page.
const alive = (h) => (h.o.open ? !!h.o.open() : h.box.isConnected);
function onKey(e){
  while (stack.length && !alive(stack[stack.length - 1])) stack.pop();
  if (!stack.length) { stop(); return; }
  const top = stack[stack.length - 1];
  const path = typeof e.composedPath === "function" ? e.composedPath() : [];
  const t = path[0] || e.target;
  const doc = globalThis.document;
  const nowhere = !t || t === doc || t === doc.body || t === doc.documentElement || t === globalThis.window;
  if (e.key === "Escape") {
    if (e.defaultPrevented || typeof top.o.close !== "function") return;
    // Pressed somewhere else (an editor's field, the 3D view): that one's Escape.
    if (!nowhere && !within(t, top.box)) return;
    e.preventDefault();
    e.stopPropagation();
    top.o.close();
    return;
  }
  if (e.key !== "Tab" || !top.o.modal || e.altKey || e.ctrlKey || e.metaKey) return;
  const list = tabbables(top.box);
  const a = deepActive();
  if (!list.length) { e.preventDefault(); put(top.box); return; }
  const first = list[0], last = list[list.length - 1];
  if (!a || !within(a, top.box)) { e.preventDefault(); put(e.shiftKey ? last : first); }
  else if (e.shiftKey && (a === first || a === top.box)) { e.preventDefault(); put(last); }
  else if (!e.shiftKey && a === last) { e.preventDefault(); put(first); }
}
let listening = false;
function start(){
  const w = globalThis.window;
  if (listening || !w || typeof w.addEventListener !== "function") return;
  // Capture: the open one hears its key before the page behind it does.
  w.addEventListener("keydown", onKey, true);
  listening = true;
}
function stop(){
  const w = globalThis.window;
  if (!listening || !w) return;
  w.removeEventListener("keydown", onKey, true);
  listening = false;
}

/**
 * Hold the keyboard for box (on the page already). o = { close, modal, focus,
 * take, opener, open, swap }: see above; o.opener is what gets the focus back
 * (default: what was just pressed on the page, else what has the focus), o.open() says whether it is still open
 * (false: closed some other way, a drawer that stays on the page; true: open while its box is moved). Returns release(restore = true),
 * called by its close; release.opener is the opener, for a dialog that
 * replaces another.
 */
export function holdKeys(box, o = {}){
  // What was pressed just now on the page opened it, before what has the focus: a press on the map moves no focus, so
  // the focus can still sit on what a card before gave it back to (a floor's badge), not on the light just held. A
  // press inside a card that is open is that card's: the focus it has there.
  const hit = pressedControl(box);
  const inCard = !!hit && stack.some((h) => alive(h) && within(hit, h.box));
  const opener = o.opener !== undefined ? o.opener : ((!inCard && hit) || deepActive() || hit);
  const back = remember(opener && !within(opener, box) ? opener : null);
  const h = { box, o };
  // o.swap: the release of one this takes the place of (a drawer drawn again by the poll): in its place in the order,
  // not over a card opened since.
  const was = o.swap && o.swap.entry ? stack.indexOf(o.swap.entry) : -1;
  if (was >= 0) stack[was] = h; else stack.push(h);
  for (let i = stack.length - 1; i >= 0; i--) if (stack[i] !== h && !alive(stack[i])) stack.splice(i, 1);
  start();
  if (o.take !== false) {
    let to = o.focus || null;
    if (!to) {
      to = box;
      if (box.getAttribute && !box.hasAttribute("tabindex")) {
        box.setAttribute("tabindex", "-1");
        // The box takes the focus to hold the keyboard; it shows no ring for it.
        if (box.style) box.style.outline = "none";
      }
    }
    put(to);
  }
  let done = false;
  const release = (restore = true) => {
    if (done) return;
    done = true;
    const i = stack.indexOf(h);
    if (i >= 0) stack.splice(i, 1);
    if (!stack.length) stop();
    if (!restore) return;
    // Only when the focus went with it (or nowhere): a press outside may have put it somewhere on purpose.
    const a = deepActive();
    if (!a || within(a, box) || !a.isConnected) refocus(back);
  };
  release.opener = opener;
  release.entry = h;
  return release;
}
/** Let go of the ones no longer on the page (their view drawn over or left without closing them: panel.js calls this
 *  after each swap of its content). Held until the next key or the next one opened, each kept the whole view it sat
 *  in (a Mapping Atlas card's guide: the old Atlas) and the window's keydown listener. */
export function prune(){
  for (let i = stack.length - 1; i >= 0; i--) if (!alive(stack[i])) stack.splice(i, 1);
  if (!stack.length) stop();
}
/** For the tests: how many are held. */
export const held = () => stack.length;

// ── One close for every card and sheet the Atlas opens ──────────────────────
// Each card is styled inline (they were mounted on document.body, outside every shadow root): only what is the same
// for all of them is here. Finger sizes where the screen is touched (the Atlas page's data-touch: CSS any-pointer:
// coarse, and always on a wall; a card opened there carries ps-touch; on the body the media query itself): every
// control at least 44x44 and its words at least 12 px (a card's own inline size under that is lifted, hence
// !important). On a wall (a card opened there carries ps-wall) the whole card at the wall's own scale (--wall-ui, set
// on the Atlas page by views/wall_mode.js), never under the 1.35 the room sheet and the robovac card had on every wall
// before every card took one scale: --ps-z, and its height and width caps divided back by it (showCard), so it stays
// on the screen. Anywhere else 1.
const CTL = ":is(button,select,textarea,summary,[role=button],input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=hidden]))";
const SMALL_FONT = ["9", "9.5", "10", "10.5", "11", "11.5"].flatMap((n) => [`[style*="font-size:${n}px"]`, `[style*="font-size: ${n}px"]`]).join(",");
const touchRules = (c) => `${c} ${CTL}{min-height:44px!important;min-width:44px!important}`
  + `${c} ${CTL}:is(${SMALL_FONT}),${c} ${CTL} :is(${SMALL_FONT}){font-size:12px!important}`
  + `${c} .ps-x{width:44px;height:44px}`
  + `${c} label:has(> input[type=checkbox]){display:inline-flex;align-items:center;gap:8px;min-height:44px;min-width:44px}`;
export const CARD_CSS = ".ps-card{--ps-z:1;zoom:var(--ps-z)}.ps-card.ps-wall{--ps-z:max(1.35,var(--wall-ui,1))}"
  + ".ps-x{all:unset;box-sizing:border-box;flex:none;display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;"
  + "margin-left:auto;border-radius:8px;cursor:pointer;font:600 16px/1 Inter,system-ui,sans-serif;color:rgba(226,240,232,.8);"
  + "background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.22)}"
  + ".ps-x:hover,.ps-x:focus-visible{color:#fff;border-color:rgba(120,190,155,.6)}"
  + ".ps-x:focus-visible{outline:2px solid #52b788;outline-offset:2px}"
  + `@media (any-pointer:coarse){${touchRules(".ps-card")}}${touchRules(".ps-card.ps-touch")}`;

/** The ✕ every card and sheet closes with: top right of the row it is put in, "Close" for screen readers and as its
 *  tip, at least 44x44 where the screen is touched. A press on it goes no further (a card under a card stays). */
export function closeButton(close){
  const x = globalThis.document.createElement("button");
  x.type = "button";
  x.className = "ps-x";
  x.textContent = "✕";
  x.setAttribute("aria-label", t("Close"));
  x.title = t("Close");
  x.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); close(); });
  return x;
}

/** Where a card goes: the card layer of the page `from` is in ([data-ps-cards], the sidebar Atlas's: inside its
 *  wall's scale, turn and full screen), else document.body. `from`: a node or shadow root of the page that opens it;
 *  none, what has the focus or was pressed just now; none of them on the page any more (a button of a card that
 *  closed as it opened this one), the layer the last card went to while it is on the page. */
// Held weakly: a page left (its layer with it) is never kept in memory by this module.
let lastLayer = null;
const lastLayerNow = () => { const l = lastLayer && (typeof lastLayer.deref === "function" ? lastLayer.deref() : lastLayer); return l && l.isConnected ? l : null; };
export function cardHome(from){
  const doc = globalThis.document;
  const on = (n) => !!n && (n.nodeType === 11 ? !!(n.host && n.host.isConnected) : n.isConnected !== false);
  let n = [from, deepActive(), pressed && Date.now() - pressed.at < 2000 ? pressed.t : null].find(on) || null;
  if (!n && lastLayerNow()) return lastLayerNow().shadowRoot || lastLayerNow();
  for (let i = 0; n && i < 8; i++) {
    const root = n.nodeType === 11 ? n : (typeof n.getRootNode === "function" ? n.getRootNode() : null);
    if (!root || root === doc || typeof root.querySelector !== "function") break;
    const layer = root.querySelector("[data-ps-cards]");
    if (layer && layer.isConnected) { lastLayer = typeof WeakRef === "function" ? new WeakRef(layer) : layer; return layer.shadowRoot || layer; }
    n = root.host;
  }
  return doc.body || doc.documentElement;
}
function cardCss(home){
  const doc = globalThis.document;
  const into = home === doc.body || home === doc.documentElement ? (doc.head || home) : home;
  if (!into || typeof into.querySelector !== "function" || into.querySelector("style[data-ps-card-css]")) return;
  const s = doc.createElement("style");
  s.setAttribute("data-ps-card-css", "");
  s.textContent = CARD_CSS;
  into.appendChild(s);
}
// The page a card is in (its layer's own shadow root → the layer → the page's shadow root → the page): touched?
const pageOf = (home) => { const h = home && home.host; const p = h && h.getRootNode ? h.getRootNode() : null; return p && p.host && p.host.hasAttribute ? p.host : null; };
/** Is the card opened on a wall: the page it opens from, or one it lies in, is a wall (data-wall: the Atlas page's, the
 *  panel's Overview's), or the address asks for one (?kiosk=1: every kiosk page, whatever its layout); never the
 *  iPhone app's page (data-app: a phone in a hand). `at`: a node or shadow root of that page. */
export function onWall(at){
  for (let r = at && (at.nodeType === 11 ? at : typeof at.getRootNode === "function" ? at.getRootNode() : null), i = 0; r && r.host && i < 10; i++) {
    const h = r.host;
    if (h.hasAttribute && h.hasAttribute("data-app")) return false;
    if (h.hasAttribute && h.hasAttribute("data-wall")) return true;
    r = typeof h.getRootNode === "function" ? h.getRootNode() : null;
  }
  try { return new URLSearchParams(globalThis.location.search).get("kiosk") === "1"; } catch (_) { return false; }
}

/**
 * Put a card up. box: the card; o = {
 *   overlay   the backdrop it sits in (a tap on it closes); none: a card that floats by what was tapped
 *   close()   what its ✕ does (it removes the card and calls the release this returns)
 *   from      a node of the page that opens it (cardHome)
 *   modal, focus, opener, open   as holdKeys (modal unless said)
 * } → release, as holdKeys's. The card's own ✕ comes from closeButton(close).
 */
export function showCard(box, o = {}){
  const top = o.overlay || box;
  const home = top.isConnected ? null : cardHome(o.from);
  if (box.classList) {
    box.classList.add("ps-card");
    const root = typeof box.getRootNode === "function" ? box.getRootNode() : null;
    // In the card layer (home, or where it already is), else laid in the page itself (its own shadow root's host).
    const inLayer = home || (root && root.host && root.host.hasAttribute && root.host.hasAttribute("data-ps-cards") ? root : null);
    const page = inLayer ? pageOf(inLayer) : (root && root.host && root.host.hasAttribute ? root.host : null);
    if (page && page.hasAttribute("data-touch")) box.classList.add("ps-touch");
    // On a wall at the wall's card scale (CARD_CSS): the page it is in, else the page it was opened from.
    const from = o.from || deepActive() || (pressed && Date.now() - pressed.at < 2000 ? pressed.t : null);
    const onBody = !!inLayer && inLayer.nodeType !== 11;
    if (onWall(inLayer && !onBody ? inLayer : root && root.host ? root : from)) box.classList.add("ps-wall");
  }
  // A cap in the screen's units grows with the wall's scale: divided back by it, the card's edges stay on the screen.
  if (box.style) for (const k of ["maxHeight", "maxWidth", "height", "width"]) {
    const v = box.style[k];
    if (v && /v[hw]\b|vmin|vmax/.test(v) && !/--ps-z/.test(v)) box.style[k] = `calc(${v} / var(--ps-z, 1))`;
  }
  if (home) { cardCss(home); home.appendChild(top); }
  else cardCss(typeof box.getRootNode === "function" ? box.getRootNode() : null);
  let away = null, release = null;
  if (o.overlay && typeof o.close === "function") {
    // A tap outside: pressed and let go on the backdrop. The click that ends the hold which opened the card lands
    // on the backdrop too, but its press began on the map.
    let downOn = false;
    o.overlay.addEventListener("pointerdown", (e) => { downOn = e.target === o.overlay; });
    o.overlay.addEventListener("click", (e) => { if (e.target === o.overlay && downOn) o.close(); downOn = false; });
  } else if (typeof o.close === "function" && globalThis.window && typeof globalThis.window.addEventListener === "function") {
    // No backdrop (a card that floats by what was tapped, one laid in the page): the next press anywhere else.
    // A press on what opened it is that control's own (Options again closes the Vacation Mode box, not reopens it).
    away = (e) => {
      const p = typeof e.composedPath === "function" ? e.composedPath() : [];
      if (p.includes(box) || within(e.target, box)) return;
      if (release && release.opener && (p.includes(release.opener) || within(e.target, release.opener))) return;
      o.close();
    };
    globalThis.window.addEventListener("pointerdown", away, true);
  }
  release = holdKeys(box, { close: o.close, modal: o.modal !== false, focus: o.focus, ...(o.opener !== undefined ? { opener: o.opener } : {}),
    ...(o.open ? { open: o.open } : {}) });
  const done = (restore = true) => {
    if (away) { globalThis.window.removeEventListener("pointerdown", away, true); away = null; }
    release(restore);
  };
  done.opener = release.opener;
  return done;
}
