// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// What the flat Atlas on the sidebar takes from Live Aboard (the owner,
// 2026-10-05: one house, two views — "add features back and forth"):
//
//   people, tags  with Show people / Show tags & scanners on (the same two
//                 switches as Live Aboard's, Pro), who and what is where:
//                 a tag is a small marker with its name and a faint ring as
//                 wide as PadSpan is unsure of its spot; a scanner a small
//                 square; a person a round marker with their initial in
//                 their figure's top colour, moving smoothly to where they
//                 are. A tap says what it is (the same card Live Aboard
//                 shows: live_aboard_tracked.js tagCard, scannerCard), and a
//                 person's says who, where and since when. Who carries what,
//                 someone known only by their room (faint, in its middle)
//                 and a tag pinned on the map (at its pin) are Live Aboard's
//                 own rules (wantedOf), so both views agree. The same live
//                 snapshot through the same reader as Live Aboard (one read
//                 serves both, never more often than Overview polls)
//   light kinds   with Live Aboard on, a light whose "What is this?" kind was
//                 set there, and whose Atlas shape the person never set, is
//                 drawn in the matching shape (an Atlas shape always wins)
//   furniture     with Live Aboard on and Show furniture, each piece's
//                 footprint, faint, on its floor, under the markers; the
//                 doors and windows drawn in Live Aboard as thin plain marks
//
// Read only: the 3D file through the host's own load, once each time the
// panel is opened and again when Settings removes the furniture; the map is
// never written. The card loads this module only once one of the above is
// on; off, nothing of it is fetched and the drawing is byte for byte as it
// was. Nothing here runs at rest: a person's move is a CSS transition.

const TRACKED = await import(`./live_aboard_tracked.js${new URL(import.meta.url).search}`);
// Where names go (marker_groups.js placeNames): tags' names off each other, rooms' names off the tags.
const MG = await import(`./marker_groups.js${new URL(import.meta.url).search}`);
const PIECES = await import(`./live_aboard_pieces.js${new URL(import.meta.url).search}`);
// Who is in which room, as text for screen readers (map_text.js). If it can't
// load, the map is as it was, with no hidden text.
const MAP_TEXT = await import(`./map_text.js${new URL(import.meta.url).search}`).catch(() => null);
// Escape closes a card as ✕ does, and the focus goes back where it was (dialog_keys.js). Optional.
const KEYS = await import(`./dialog_keys.js${new URL(import.meta.url).search}`).catch(() => null);
// Its words in the panel's language (views/i18n.js; English is the key).
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`);

const NS = "http://www.w3.org/2000/svg";
const TAG = "#5eead4";                      // the flat Atlas's beacon teal (Live Aboard's tag)
const SCANNER = "#cbd5e1";                  // a plain scanner
const NEUTRAL = "#7dd3fc";                  // someone with no figure (Live Aboard's soft marker)
const GUEST = "#fbbf24";                    // a tag lent to a guest: its ring (amber, the panel's guest pill)
const PILL = "rgba(6,14,9,0.86)";           // the robot's clean-so-far badge: Live Aboard's name pill, teal-edged
const PILL_INK = "#e8f6f0";
const JUMP_M = 8;                           // further than this (or another floor): there at once
const HOLD_MS = 500;                        // a hold (lights_map.js HOLD_MS): the robot vacuum's card, on release
const HOLD_SLOP_PX = 10;                    // moved further than this, it is no hold
const C30 = Math.cos(Math.PI / 6);

// ── light kinds → Atlas shapes ──────────────────────────────────────────────
/** A Live Aboard kind ("What is this?") and the Atlas shape that draws it;
 *  the other kinds keep the Atlas's own choice. */
export const SHAPE_OF_KIND = {
  pot: "circle", strip: "bar", valance: "bar", undercab: "bar", kick: "bar", tv: "bar", fan: "fan", pendant: "pendant",
  sconce: "sconce", chandelier: "chandelier", spot: "triangle", track: "line", tube: "square", led: "diamond",
  pot_ring: "perimeter", cove: "perimeter",
};
// A sensor's glyph is its class's, never a fixture's.
const SENSOR_SHAPES = new Set(["motion", "tempreadout", "humidityreadout", "airquality", "lock", "door", "flood", "wifiap"]);
/** {entity id: shape} for the lights the 3D file gives a kind with an Atlas
 *  shape, whose Atlas shape the person never set (settings.light_shapes). */
export function kindShapes(file, lightsByEid, shapeOverrides){
  const out = {}, L = file && file.lights && typeof file.lights === "object" ? file.lights : {}, ov = shapeOverrides || {};
  for (const [eid, v] of Object.entries(L)) {
    const shape = SHAPE_OF_KIND[v && typeof v === "object" ? v.kind : null], l = lightsByEid ? lightsByEid[eid] : null;
    if (!shape || !l || (ov[eid] && ov[eid] !== "auto") || SENSOR_SHAPES.has(l.shape) || l.shape === shape) continue;
    out[eid] = shape;
  }
  return out;
}
/** The card's lights with those shapes: copies, never the host's own (none: the very same objects). */
export function drawnWith(lightsByEid, byRoom, shapes){
  const ks = Object.keys(shapes || {});
  if (!ks.length) return { lightsByEid, byRoom };
  const lbe = { ...lightsByEid };
  for (const k of ks) lbe[k] = { ...lightsByEid[k], shape: shapes[k] };
  const rooms = {};
  for (const [r, list] of Object.entries(byRoom || {})) rooms[r] = (list || []).map(l => (l && shapes[l.entity_id] ? lbe[l.entity_id] : l));
  return { lightsByEid: lbe, byRoom: rooms };
}

// ── furniture, doors and windows → the drawing's underlay ───────────────────
/** buildIsoSVG's opts.underlay for the 3D file: each piece's footprint
 *  (closed, faint; a sectional sofa's L or U as it stands: live_aboard_pieces.js
 *  outlineOf) and each door or window drawn in Live Aboard (a thin plain
 *  line on its wall, not a wall of the map). A room scan's piece the scans are
 *  unsure of, standing outside every drawn room, or seen through an opening
 *  beyond the room the scans measured (scan_seen: ws_house3d_import
 *  scan_pieces_of), lighter still and dashed: drawn, never left out. */
export function underlayOf(file){
  const out = [], f = file && typeof file === "object" ? file : {};
  for (const p of Object.values(f.pieces && typeof f.pieces === "object" ? f.pieces : {})) {
    if (!p || typeof p !== "object" || !Number.isFinite(Number(p.x_m)) || !Number.isFinite(Number(p.y_m))) continue;
    const pts = PIECES.outlineOf(p), s = p.scan_seen;
    const faint = !!(s && (s.unsure === true || s.outside === true || s.beyond === true));
    out.push({ floor_id: String(p.floor_id || "main"), pts, closed: true, color: "#94a3b8", width: 1, fill: faint ? 0.06 : 0.18, opacity: faint ? 0.4 : 0.75,
               ...(faint ? { dash: "4,3" } : {}) });
  }
  for (const o of Object.values(f.openings && typeof f.openings === "object" ? f.openings : {})) {
    if (!o || !Array.isArray(o.a_m) || !Array.isArray(o.b_m) || (o.kind !== "window" && o.kind !== "door")) continue;
    out.push({ floor_id: String(o.floor_id || "main"), pts: [o.a_m, o.b_m], closed: false,
               color: o.kind === "window" ? "#bae6fd" : "#fde68a", width: 2.2, opacity: 0.85 });
  }
  return out;
}

// ── the 3D file, read through the host ──────────────────────────────────────
const _files = new Map();                   // slot -> {data, p, for (the panel showing it was read for)}
let _changed = false;
if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
  // Settings → Remove all furniture: read again on the next card.
  window.addEventListener("padspan-ha-house3d-changed", () => { _changed = true; for (const f of _files.values()) f.stale = true; });
}
/**
 * The 3D file as last read for this screen (null before the first answer).
 * Read through load() when the panel was opened since (shownAt) or the file
 * changed; arrived(): draw again.
 */
export function fileOf(slot, load, shownAt, arrived){
  const k = String(slot || "atlas");
  let f = _files.get(k);
  if (!f) _files.set(k, f = { data: null, p: null, for: null, stale: true });
  if ((f.stale || f.for !== shownAt) && !f.p && typeof load === "function") {
    f.stale = false; f.for = shownAt;
    const mine = f.p = Promise.resolve().then(() => load()).then((r) => {
      if (f.p !== mine) return;
      f.p = null;
      const data = r && r.data && typeof r.data === "object" ? r.data : {};
      const scan = r && r.scan_pieces && typeof r.scan_pieces === "object" ? r.scan_pieces : null;     // a scanned plan's furniture, beside the file
      // Read again and nothing changed (views/house_live.js: something else in the house was saved): not drawn again.
      if (f.data !== null && JSON.stringify([data, scan]) === JSON.stringify([f.data, f.scan || null])) return;
      f.data = data; f.scan = scan;
      if (typeof arrived === "function") arrived();
    }, () => { if (f.p === mine) { f.p = null; f.stale = true; } });   // failed: the next card asks again
  }
  return f.data;
}
/** A scanned plan's furniture as last read for this screen ({id: piece}, or null): the ⋯ list's "Furniture from scans". */
export const scanOf = (slot) => ((_files.get(String(slot || "atlas")) || {}).scan || null);
/** What was last read for this screen, without asking again (null before the first answer). */
export const fileData = (slot) => ((_files.get(String(slot || "atlas")) || {}).data || null);
/** For the tests: forget what was read. */
export function dropFiles(){ _files.clear(); _changed = false; }
export const fileChanged = () => _changed;

// ── people, tags and scanners on the flat map ────────────────────────────────
const FLAT_LIVE_CSS = `
.lv-live-item{transition:transform 1.2s ease}
.lv-live-item.lv-live-jump{transition:none}
@media (prefers-reduced-motion:reduce){.lv-live-item{transition:none}}`;
/** The layer's own sheet, for a card that has the layer (the sidebar's). */
export function liveCss(){ const st = document.createElement("style"); st.textContent = FLAT_LIVE_CSS; return st; }

const svgEl = (tag, attrs) => {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
  return n;
};
/** Dark ink on a light colour, light ink on a dark one. */
function inkOn(hex){
  const m = /^#([0-9a-f]{6})$/i.exec(String(hex || ""));
  if (!m) return "#0a1a12";
  const n = parseInt(m[1], 16), lum = 0.2126 * (n >> 16) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255);
  return lum > 140 ? "#0a1a12" : "#f8fafc";
}
/** What a tapped person says: who, where, and since when (Live Aboard's own
 *  card, live_aboard_tracked.js, so both views say the same). */
export const personCard = TRACKED.personCard;

// The card a tap opens: Live Aboard's face (live_aboard_use.js), fixed by the
// spot that was tapped; the next press anywhere, ✕ or Escape closes it.
const CARD = "position:fixed;z-index:60;box-sizing:border-box;min-width:170px;max-width:min(280px,calc(100vw - 12px));padding:8px 10px 9px;"
  + "border-radius:10px;background:rgba(6,14,9,.95);border:1px solid rgba(94,234,212,.45);color:#e2e8f0;font:13px/1.45 Inter,system-ui,sans-serif;"
  + "box-shadow:0 12px 32px rgba(0,0,0,.5);pointer-events:auto";
// A button on it: Live Aboard's own (live_aboard_panel.js .la3d-cbtns).
const CARD_BTN = "all:unset;box-sizing:border-box;cursor:pointer;padding:5px 12px;border-radius:8px;font-weight:700;"
  + "background:rgba(82,183,136,.2);border:1px solid rgba(82,183,136,.45);color:#e2e8f0";
let _card = null;
export function closeCard(){
  if (!_card) return;
  try { _card.el.remove(); } catch (_) { /* gone with the page */ }
  if (_card.away) window.removeEventListener("pointerdown", _card.away, true);
  const release = _card.release;
  _card = null;
  if (release) release();
}
/** Show `c` ({title, lines}) by the screen box `at` (a DOMRect), in `home` (the panel's shadow root). */
export function showCard(c, at, home, key){
  closeCard();
  const el = document.createElement("div");
  el.className = "lv-live-card";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", c.title);
  el.setAttribute("data-live-card", key || "");
  el.style.cssText = CARD;
  const head = document.createElement("div"), name = document.createElement("b");
  head.style.cssText = "display:flex;gap:8px;align-items:flex-start;margin-bottom:3px";
  name.style.cssText = "flex:1;font-size:14px;color:#5eead4";
  name.textContent = c.title;
  // The ✕ every card the Atlas opens has (dialog_keys.js closeButton).
  let x;
  if (KEYS) x = KEYS.closeButton(closeCard);
  else {
    x = document.createElement("button");
    x.type = "button"; x.textContent = "✕"; x.title = t("Close");
    x.style.cssText = "all:unset;cursor:pointer;padding:0 4px;font-size:16px;line-height:1;color:rgba(226,240,232,.7)";
    x.addEventListener("click", (e) => { e.stopPropagation(); closeCard(); });
  }
  head.append(name, x);
  el.appendChild(head);
  for (const l of c.lines || []) { const d = document.createElement("div"); d.textContent = l; el.appendChild(d); }
  // A person's card has its buttons (Tell…: views/tell.js), as Live Aboard's has (live_aboard_use.js); one closes the card.
  if (Array.isArray(c.buttons) && c.buttons.length) {
    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:8px;margin-top:7px";
    for (const B of c.buttons) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = B.text; if (B.title) b.title = B.title;
      b.style.cssText = CARD_BTN;
      b.addEventListener("click", (e) => { e.stopPropagation(); closeCard(); B.act(); });
      row.appendChild(b);
    }
    el.appendChild(row);
  }
  for (const ev of ["pointerdown", "pointerup", "click", "wheel"]) el.addEventListener(ev, (e) => e.stopPropagation());
  // Put up as every card the Atlas opens is (dialog_keys.js showCard): in the page's card layer, at the wall's scale;
  // the next press anywhere else or Escape closes it and the focus goes back. Not modal: it floats by what was tapped.
  let release = null;
  if (KEYS) release = KEYS.showCard(el, { close: closeCard, modal: false, from: home || null });
  else (home || document.body).appendChild(el);
  // What the card reads as it opens (a message waiting for this person: views/tell.js), added to it when it comes.
  if (typeof c.opened === "function") c.opened(el);
  // In screen pixels; a card at a wall's scale is placed in its own (its left and top grow with it).
  const z = Number(el.currentCSSZoom) > 0 ? Number(el.currentCSSZoom) : 1;
  const box = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
  let W = window.innerWidth || 0, H = window.innerHeight || 0, w = (box && box.width) || el.offsetWidth || 200, h = (box && box.height) || el.offsetHeight || 80;
  // A turned wall (?wall_rotate): the card lies in the turned page, so the tapped spot and the screen's edges are taken
  // in the page's own terms (its turn undone), and the card's size as it is drawn there.
  let spot = at;
  const turned = _turnedPage(el);
  if (turned && at && typeof DOMMatrix === "function") {
    try {
      const m = new DOMMatrix(getComputedStyle(turned).transform).inverse();
      const pts = [[at.left, at.top], [at.right, at.top], [at.left, at.bottom], [at.right, at.bottom]].map(([x, y]) => m.transformPoint(new DOMPoint(x, y)));
      const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
      spot = { left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys) };
      spot.width = spot.right - spot.left; spot.height = spot.bottom - spot.top;
      W = turned.offsetWidth || W; H = turned.offsetHeight || H;
      w = (el.offsetWidth || 200) * z; h = (el.offsetHeight || 80) * z;
    } catch (_) { spot = at; }
  }
  const cx = spot ? spot.left + spot.width / 2 : W / 2, by = spot ? spot.bottom : H / 2;
  const left = W ? Math.max(6, Math.min(cx - w / 2, W - w - 6)) : cx - w / 2;
  let top = by + 8;
  if (H && top + h > H - 6) top = Math.max(6, (spot ? spot.top : H / 2) - h - 8);
  el.style.left = `${Math.round(left / z)}px`; el.style.top = `${Math.round(top / z)}px`;
  let away = null;
  if (!KEYS) { away = (e) => { if (!el.contains(e.target)) closeCard(); }; window.addEventListener("pointerdown", away, true); }
  _card = { el, away, key, release };
  return el;
}
/** The page `el` lies in when that page is a turned wall (?wall_rotate: data-wall-rotate on it), else null. */
function _turnedPage(el){
  for (let r = el && el.getRootNode ? el.getRootNode() : null, i = 0; r && r.host && i < 6; i++) {
    if (r.host.hasAttribute && r.host.hasAttribute("data-wall-rotate")) return r.host;
    r = r.host.getRootNode ? r.host.getRootNode() : null;
  }
  return null;
}
export const cardOpen = () => (_card ? { key: _card.key, text: _card.el.textContent } : null);

const _layers = new Map();                  // slot -> the long-lived layer, moved into each new drawing
/** The flat map's people and tags layer for a screen (one per slot). */
export function liveLayer(slot){
  const k = String(slot || "atlas");
  if (!_layers.has(k)) _layers.set(k, createLiveLayer(k));
  return _layers.get(k);
}
export function dropLayers(){ for (const L of _layers.values()) L.clear(); _layers.clear(); closeCard(); }

function createLiveLayer(slot){
  // One group per floor, each laid in the drawing just under the next
  // floor up (its plate covers what is under it, as the map's own markers
  // are covered), the top floor's last.
  const floorsG = new Map();                // z -> its group
  let svg = null;
  const groupOf = (z) => {
    let fg = floorsG.get(z);
    if (!fg) { floorsG.set(z, fg = svgEl("g", { class: "lv-live", "data-live": "", "data-z": z })); place(z); }
    return fg;
  };
  function place(z){
    const fg = floorsG.get(z);
    if (!svg || !fg) return;
    const above = d && d.frame ? d.frame.levels.filter(l => l > z).sort((a, b) => a - b)[0] : undefined;
    const next = above === undefined ? null : svg.querySelector(`g[data-role="floorslab"][data-z="${above}"]`);
    if (next && next.parentNode) next.parentNode.insertBefore(fg, next);
    else if (fg.parentNode !== svg || fg.nextSibling) svg.appendChild(fg);
  }
  const items = new Map();                  // key -> {g, kind, m: [x, y, z], at, ...}
  const since = new Map();                  // person -> {room, t (null: the room they were in when first seen)}
  let d = null, snap = null, frameKey = null;
  // The people and tags drawn, as text in a box no one sees, in the card's
  // own root; the drawing names it as its description.
  let text = null;
  const textId = `psAtlasText-${String(slot || "atlas").replace(/[^\w-]/g, "_")}`;
  function tell(wants){
    if (!MAP_TEXT || !d || typeof d.home !== "function" || !snap) return;
    const home = d.home();
    if (!home) return;
    if (!text) text = MAP_TEXT.createMapText(textId, t("Who is in which room"));
    if (text.el.parentNode !== home) home.appendChild(text.el);
    if (d.stage && d.stage.setAttribute) d.stage.setAttribute("aria-describedby", textId);
    text.update(MAP_TEXT.roomLines(MAP_TEXT.wantedEntries(wants, !!d.hideNames), MAP_TEXT.mapRooms(d.model)));
  }

  function make(w){
    const n = svgEl("g", { class: "lv-live-item lv-live-jump", "data-live": w.kind, "data-live-key": w.key });
    n.style.cursor = "pointer";
    const it = { g: n, kind: w.kind, m: null, parts: {} };
    if (w.kind === "beacon") {
      it.parts.ring = svgEl("ellipse", { cx: 0, cy: 0, rx: 10, ry: 6, fill: TAG, "fill-opacity": 0.13, stroke: TAG, "stroke-opacity": 0.42, "stroke-width": 0.8, "pointer-events": "none" });
      it.parts.dot = svgEl("circle", { cx: 0, cy: 0, r: 4, fill: TAG, stroke: "#0a1a12", "stroke-width": 1.2 });
      it.parts.name = svgEl("text", { x: 0, y: -8, "text-anchor": "middle", "font-family": "system-ui,sans-serif", "font-size": 9, "font-weight": 600,
                                      fill: TAG, "paint-order": "stroke", stroke: "#0a1a12", "stroke-width": 2.2, "stroke-linejoin": "round", "pointer-events": "none" });
      // The thin line back to the dot from a name that had to stand off it (clearNames); hidden while it touches the dot.
      it.parts.leader = svgEl("line", { x1: 0, y1: 0, x2: 0, y2: 0, stroke: TAG, "stroke-opacity": 0.7, "stroke-width": 0.8, "stroke-linecap": "round", "pointer-events": "none" });
      it.parts.leader.style.display = "none";
      n.append(it.parts.ring, it.parts.leader, it.parts.dot, it.parts.name);
      // The robot vacuum: how far its clean has got, a small pill to the right of its dot (hidden while it isn't
      // cleaning: wantedOf's badge is null then).
      if (TRACKED.isVacuumKey(w.key)) {
        it.parts.badge = svgEl("g", { "data-live-badge": "", "pointer-events": "none" });
        it.parts.badgeBox = svgEl("rect", { x: 6, y: -6, width: 22, height: 12, rx: 6, fill: PILL, stroke: TAG, "stroke-opacity": 0.55, "stroke-width": 0.8 });
        it.parts.badgeText = svgEl("text", { x: 17, y: 3.2, "text-anchor": "middle", "font-family": "system-ui,sans-serif", "font-size": 9, "font-weight": 700, fill: PILL_INK });
        it.parts.badge.append(it.parts.badgeBox, it.parts.badgeText);
        it.parts.badge.style.display = "none";
        n.append(it.parts.badge);
      }
    } else if (w.kind === "scanner") {
      n.append(svgEl("rect", { x: -3.5, y: -3.5, width: 7, height: 7, rx: 1.2, fill: SCANNER, stroke: "#0a1a12", "stroke-width": 1 }),
               svgEl("circle", { cx: 0, cy: 0, r: 1.3, fill: TAG, "pointer-events": "none" }));
    } else {
      it.parts.body = svgEl("circle", { cx: 0, cy: 0, r: 8, fill: NEUTRAL, stroke: "#0a1a12", "stroke-width": 1.5 });
      it.parts.initial = svgEl("text", { x: 0, y: 3.2, "text-anchor": "middle", "font-family": "system-ui,sans-serif", "font-size": 9, "font-weight": 800,
                                         fill: "#0a1a12", "pointer-events": "none" });
      n.append(it.parts.body, it.parts.initial);
    }
    // A finger's reach (the Atlas's 44 px target), invisible.
    n.insertBefore(svgEl("circle", { cx: 0, cy: 0, r: w.kind === "person" ? 12 : 10, fill: "transparent", "pointer-events": "all" }), n.firstChild);
    const tap = (e) => {
      e.stopPropagation();
      if (e.type !== "click") return;
      const I = items.get(w.key);
      if (I && I.card && d && typeof d.home === "function") {
        // The Atlas page's count of its controls (lights_panel.js _ctl, through its use api): a card opened by its kind.
        const api = typeof d.useApi === "function" ? d.useApi() : null;
        if (api && typeof api.ctl === "function") api.ctl(w.kind === "person" ? "card:person" : "card:tag");
        showCard(I.card, n.getBoundingClientRect(), d.home(), w.key);
      }
    };
    n.addEventListener("pointerdown", (e) => e.stopPropagation());
    // The robot vacuum (2026-11-24, the owner: "press and hold on a map to surface [it]"): a hold opens its robovac
    // card (robovac_card.js, loaded then) through the host's use api; the click that ends the hold is not a tap.
    // Timed from the press's own stamps, as 3D's is on release: nothing runs at rest, not even while pressed.
    // Each robot its own (2026-12-01, robot_fleet.py: "vacuum" robot 1, "vacuum:<id>" another): ITS card.
    if (TRACKED.isVacuumKey(w.key)) {
      let t0 = null, held = false, x0 = 0, y0 = 0;
      const stamp = (e) => (e && Number.isFinite(e.timeStamp) ? e.timeStamp : performance.now());
      n.addEventListener("pointerdown", (e) => { held = false; t0 = stamp(e); x0 = e.clientX; y0 = e.clientY; });
      for (const ev of ["pointercancel", "pointerleave"]) n.addEventListener(ev, () => { t0 = null; });
      // A finger that moves on is no hold (the Atlas's own slop, a touch's roll).
      n.addEventListener("pointermove", (e) => { if (t0 !== null && Math.hypot(e.clientX - x0, e.clientY - y0) > HOLD_SLOP_PX) t0 = null; });
      n.addEventListener("pointerup", (e) => {
        if (t0 === null || stamp(e) - t0 < HOLD_MS) { t0 = null; return; }
        t0 = null; held = true;
        const api = d && typeof d.useApi === "function" ? d.useApi() : null, I = items.get(w.key);
        if (api && typeof api.ctl === "function") api.ctl("card:robovac");
        if (api) import(`./robovac_card.js${new URL(import.meta.url).search}`)
          .then(m => m.openRobovacCard(api, { lines: (I && I.card && I.card.lines) || [], ...(w.robot ? { robot: w.robot } : {}) }))
          .catch(err => console.warn("PadSpan: robovac_card failed to load", err));
      });
      n.addEventListener("click", (e) => { if (held) { held = false; e.stopPropagation(); e.stopImmediatePropagation(); } });
    }
    n.addEventListener("click", tap);
    items.set(w.key, it);
    return it;
  }
  function paint(){
    if (!d) return;
    const fig = d.file && typeof d.file === "object" && d.file.figures && typeof d.file.figures === "object" ? d.file.figures : {};
    const fr = d.frame, wants = TRACKED.wantedOf({ model: d.model, looks: {}, figures: fig, snapshot: snap,
                                                  states: d.states || {}, people: !!d.people, tags: !!d.tags, carries: d.carries || null });
    const byEid = new Map(wants.filter(w => w.person).map(w => [w.key, w.person]));
    const keep = new Set();
    const S = fr.scale || 1, now = Date.now();
    for (const w of wants) {
      if (w.kind === "scanner" && (!d.tags || d.scanners === false)) continue;
      const fid = String(w.floor_id || "main");
      if (d.outdoor && d.outdoor(fid)) continue;
      const z = fr.levelOf(fid);
      if (!fr.levels.includes(z)) continue;
      keep.add(w.key);
      const it = items.get(w.key) || make(w);
      const [sx, sy] = fr.iso(w.x, w.y, z);
      const far = !it.m || it.m[2] !== z || Math.hypot(it.m[0] - w.x, it.m[1] - w.y) > JUMP_M || it.frame !== frameKey;
      const fg = groupOf(z);
      if (it.g.parentNode !== fg) fg.appendChild(it.g);
      it.m = [w.x, w.y, z]; it.frame = frameKey; it.at = [sx, sy];
      it.g.classList.toggle("lv-live-jump", far);
      it.g.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px)`;
      const shown = !d.focused || d.focused(z);
      it.g.style.display = shown ? "" : "none";
      if (w.kind === "beacon") {
        const r = w.halo || TRACKED.haloOf(null);
        it.parts.ring.setAttribute("rx", (Math.SQRT2 * C30 * S * r).toFixed(1));
        it.parts.ring.setAttribute("ry", (Math.SQRT2 * 0.5 * S * r).toFixed(1));
        it.parts.name.textContent = d.hideNames ? "" : String(w.name || "Tag").slice(0, 20);
        // A guest's tag (wantedOf's guest): an amber ring sets it apart; back to teal once returned.
        if (!!w.guest !== !!it.guest) {
          it.guest = !!w.guest;
          it.parts.ring.setAttribute("stroke", it.guest ? GUEST : TAG);
          it.parts.ring.setAttribute("stroke-opacity", it.guest ? 0.9 : 0.42);
          it.parts.ring.setAttribute("stroke-width", it.guest ? 1.4 : 0.8);
        }
        it.card = w.card; it.name = w.name;
        if (it.parts.badge) {
          const b = w.badge ? String(w.badge) : "";
          it.parts.badge.style.display = b ? "" : "none";
          if (it.parts.badgeText.textContent !== b) {
            it.parts.badgeText.textContent = b;
            const bw = Math.max(18, b.length * 5.4 + 8);
            it.parts.badgeBox.setAttribute("width", bw.toFixed(1));
            it.parts.badgeText.setAttribute("x", (6 + bw / 2).toFixed(1));
          }
          it.badgeW = b ? Number(it.parts.badgeBox.getAttribute("width")) : 0;
        }
      } else if (w.kind === "scanner") {
        it.card = w.card;
      } else {
        const P = byEid.get(w.key), name = P ? P.name : w.key;
        const top = w.figure && w.figure.colors && /^#[0-9a-f]{6}$/i.test(String(w.figure.colors.top || "")) ? w.figure.colors.top : NEUTRAL;
        it.parts.body.setAttribute("fill", top);
        it.parts.initial.setAttribute("fill", inkOn(top));
        it.parts.initial.textContent = String(name || "?").trim().charAt(0).toUpperCase() || "?";
        const room = P && P.at ? P.at.room || "" : "";
        const was = since.get(w.key);
        if (!was) since.set(w.key, { room, t: null });
        else if (was.room !== room) since.set(w.key, { room, t: now });
        it.card = P ? personCard(P, (d.states || {})[w.key], since.get(w.key).t) : { title: name, lines: [] };
        // Tell a person (d.tell, only while the house has it on): the card's button, and what waits for them.
        if (P && d.tell) it.card = { ...it.card, buttons: [{ text: t("Tell…"), title: t("Send them a message where they are"), act: () => d.tell.open(w.key) }],
                                     opened: (el) => d.tell.card(w.key, el) };
        it.name = name; it.color = top;
        // Known only by their room: faint, at the room's middle (live_aboard_tracked.js wantedOf).
        it.dim = !!w.dim;
        if (it.dim) it.g.setAttribute("opacity", String(TRACKED.ROOM_ONLY_OPACITY + 0.15)); else it.g.removeAttribute("opacity");
      }
    }
    for (const [k, it] of items) if (!keep.has(k)) { try { it.g.remove(); } catch (_) { /* gone */ } items.delete(k); }
    clearNames();
    // As drawn: on a floor on the map and in sight (the floor focus).
    tell(wants.filter(w => keep.has(w.key) && items.has(w.key) && items.get(w.key).g.style.display !== "none"));
  }
  // A tag's name is never on another's, and a room's name never under a badge or a tag's name (the owner,
  // 2026-11-21: "WALK-IN CLOSET" under Sam's badge, "LIVING ROOM" under "Jordan · Guest"; 2026-12-22: tags a step
  // apart each keep their own name). One placer for both (marker_groups.js placeNames). A tag's name stands over its
  // dot; where it would be on another tag's name or a marker, it goes to another side of its dot, or further out
  // with a thin line back to it. Then the rooms' names: the drawing says where each can stand in its room (d.names,
  // iso_lights.js opts.labelSpots: its own spot first, and its letters' half size): a name one of the markers or
  // tags' names covers goes to the first spot none covers and no other name is on, and back to its own once that is
  // free again. Its tap box goes with it. On a wall the tags' names are as big as its label scale makes the rooms'.
  function clearNames(){
    if (!svg || typeof svg.querySelectorAll !== "function" || !d) return;
    const k = Number(d.labelScale) > 1 ? Math.min(6, Number(d.labelScale)) : 1;
    // What is drawn on top of the names, as it stands now, with a little room around it (marks: the tags' own dots as
    // they are, for the tags' names); then each tag's name.
    const over = [], marks = [], tags = [];
    const box = (z, x0, y0, x1, y1, list = over) => list.push({ z, x0, y0, x1, y1 });
    for (const it of items.values()) {
      if (!it.at || it.g.style.display === "none") continue;
      const [x, y] = it.at, z = it.m[2];
      if (it.kind === "person") { box(z, x - 11, y - 11, x + 11, y + 11); box(z, x - 8, y - 8, x + 8, y + 8, marks); }
      else if (it.kind === "scanner") { box(z, x - 6, y - 6, x + 6, y + 6); box(z, x - 3.5, y - 3.5, x + 3.5, y + 3.5, marks); }
      else {
        box(z, x - 6.5, y - 6.5, x + 6.5, y + 6.5);
        box(z, x - 4, y - 4, x + 4, y + 4, marks);
        if (it.badgeW) for (const L of [over, marks]) box(z, x + 5, y - 7, x + 7 + it.badgeW, y + 7, L);   // the robovac's clean-so-far pill
        const n = it.parts.name ? it.parts.name.textContent.length : 0;
        if (n) {
          // 9 px type (times the wall's scale), its box from 4 over the dot: where it always stood, first.
          const hw = (n * 2.6 + 2.5) * k, hh = 6.25 * k;
          tags.push({ it, z, x, y, hw, hh, spots: MG.nameSpots(x, y, 4, hw, hh, 0) });
        }
      }
    }
    const tagAt = MG.placeNames(tags, marks);
    tags.forEach((T, i) => {
      const [nx, ny, step] = tagAt[i].at, P = T.it.parts;
      P.name.setAttribute("x", (nx - T.x).toFixed(1));
      P.name.setAttribute("y", (ny - T.y + 2.25 * k).toFixed(1));
      if (Number(P.name.getAttribute("font-size")) !== 9 * k) { P.name.setAttribute("font-size", 9 * k); P.name.setAttribute("stroke-width", 2.2 * k); }
      const ln = step > 0 ? MG.leaderOf(T.x, T.y, 4, nx, ny, T.hw, T.hh) : null;
      if (P.leader) {
        P.leader.style.display = ln ? "" : "none";
        if (ln) ["x1", "y1", "x2", "y2"].forEach((a, j) => P.leader.setAttribute(a, (ln[j] - (j % 2 ? T.y : T.x)).toFixed(1)));
      }
      box(T.z, nx - T.hw, ny - T.hh, nx + T.hw, ny + T.hh);
    });
    if (!(d.names instanceof Map)) return;
    // A name drawn over its room's markers (g.lroom-name: no spot in the room was clear) goes with its tap box.
    const over2 = new Map();
    for (const g of svg.querySelectorAll("g.lroom-name")) over2.set(`${g.getAttribute("data-z")}|${g.getAttribute("data-room")}`, g);
    const names = [];
    for (const g of svg.querySelectorAll("g.lroom")) {
      const key = `${g.getAttribute("data-z")}|${g.getAttribute("data-room")}`, n = d.names.get(key);
      if (!n || !n.spots.length) { for (const x of [g, over2.get(key)]) if (x) x.removeAttribute("transform"); continue; }
      names.push({ gs: [g, over2.get(key)].filter(Boolean), z: Number(g.getAttribute("data-z")), spots: n.spots, hw: n.ink[0], hh: n.ink[1] });
    }
    // Each spot: what of the badges and tags' names it is under, and never on another name. The first spot nothing
    // covers, else the one covered least (a narrow room where someone stands on every spot).
    const nameAt = MG.placeNames(names, over);
    names.forEach((N, i) => {
      const dx = nameAt[i].at[0] - N.spots[0][0], dy = nameAt[i].at[1] - N.spots[0][1];
      for (const g of N.gs) {
        if (dx || dy) g.setAttribute("transform", `translate(${dx.toFixed(1)} ${dy.toFixed(1)})`);
        else g.removeAttribute("transform");
      }
    });
  }
  return {
    /**
     * Into this card's drawing, as of now: d = {stage, frame (fabricFrame's),
     * frameKey (what moves every marker at once: spacing, L/R), model,
     * states, file (the 3D file: each person's figure), people, tags,
     * carries (settings.atlas_3d_carries: what each person carries),
     * names (the drawing's labelSpots: where each room name can stand),
     * labelScale (a wall's: the tags' names grow with it; 1 elsewhere),
     * tell (the host's Tell a person, {open(person), card(person, el)}, or none),
     * scanners (false: no scanner squares, as with the device codes hidden),
     * hideNames, focused(z), outdoor(fid),
     * home() (where a card goes)}; snapshot when a read came in (else the
     * last one).
     */
    draw(next, snapshot){
      if (next) {
        d = next;
        if (next.frameKey !== frameKey) frameKey = next.frameKey;
        const s2 = next.stage && next.stage.querySelector ? next.stage.querySelector("svg") : null;
        if (s2 && s2 !== svg) {
          svg = s2;
          for (const z of floorsG.keys()) place(z);
          if (floorsG.size && typeof svg.getBoundingClientRect === "function") void svg.getBoundingClientRect();
        }
      }
      if (snapshot !== undefined) snap = snapshot;
      paint();
    },
    /** Off (both switches): nothing of it stays in the drawing. */
    clear(){
      for (const fg of floorsG.values()) { try { fg.remove(); } catch (_) { /* gone */ } }
      // The names it moved go back to their own spots.
      if (svg && typeof svg.querySelectorAll === "function") for (const sel of ["g.lroom[transform]", "g.lroom-name[transform]"]) for (const g of svg.querySelectorAll(sel)) g.removeAttribute("transform");
      floorsG.clear(); items.clear(); since.clear(); d = null; snap = null; svg = null;
      if (text) { text.clear(); try { text.el.remove(); } catch (_) { /* gone */ } text = null; }
    },
    /** The floor groups (the tests). */
    groups: () => [...floorsG.entries()].map(([z, fg]) => ({ z, n: fg.children.length, parent: fg.parentNode })),
    /** What is drawn (the tests and the harness). */
    state: () => [...items.entries()].map(([key, it]) => ({ key, kind: it.kind, at: it.at, shown: it.g.style.display !== "none",
      jump: it.g.classList.contains("lv-live-jump"), name: it.name || null, label: it.parts.name ? it.parts.name.textContent : null, color: it.color || null,
      initial: it.parts.initial ? it.parts.initial.textContent : null, dim: !!it.dim, opacity: it.g.getAttribute("opacity"), ring: it.parts.ring ? [Number(it.parts.ring.getAttribute("rx")), Number(it.parts.ring.getAttribute("ry"))] : null,
      badge: it.parts.badge && it.parts.badge.style.display !== "none" ? it.parts.badgeText.textContent : null,
      card: it.card || null })),
    hasSnapshot: () => !!snap,
  };
}
