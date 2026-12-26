// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md): what a finger, a
// pen or a mouse does on the 3D view — the flat Atlas's use surface
// (lights_map.js wireUseSurface), on the same state machine
// (createHoldTracker) and calling the very same actions through the host's
// own api (lights_panel.js _useApi, maps.js previewApi). A tap switches a
// light (unless this screen's ⋯ "Tap a light to switch it" is unticked); a
// hold opens its controls; a hold then a drag dims it; a room's
// name opens the room (the view's panel beside the house, else the room
// sheet), a floor's badge the floor sheet, a door the
// barrier card (a garage door or a gate only its card of what it reads), a
// motion sensor its activity calendar; a read-only tile says it is read-only. Nothing here calls Home Assistant itself: the host's api
// and the Atlas's own helpers do, exactly as they do for the flat map.
//
// The 3D view finds what is under the pointer (live_aboard.js, its own
// picking) and where it is on screen; this file never touches three.js. A
// press that moves before its hold is armed is no press: it is handed back,
// and the drag turns the house.
//
// The hover box is the Atlas's (.lv-hoverhud): what a click would land on,
// and what is under it. The pressed ring is the Atlas's too (.lpress): it
// appears, fills while a hold counts and turns gold once armed. No timers:
// the 3D view's frames time the hold (tick), so nothing runs while nothing
// is pressed.

// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { createHoldTracker, dragBrightness, setLightBrightness, exactDeviceOf, lastBrightness, openBarrierCard, roomAggregate,
        HOLD_MS, PRESS_RING_MS, _exactBrightness, _tellProblems, isTapLight, readoutOf } =
  await import(`./lights_map.js${_shared}`);

const NS = "http://www.w3.org/2000/svg";
const RING_R = 18;                         // the pressed ring, px
const HOVER_R = 15;                        // the hover mark, px
const BTN_R = 15;                          // a light's button ("Lights as buttons"), px
const STEM_MIN = 22;                       // a fixture this far from its button on screen gets its plumb line, px
const TOUCH_SLOP_PX = 16;                  // a finger may roll this far and still be a press (a mouse: lights_map.js SLOP_PX)
const HIDE_GRACE_MS = 450;                 // the hover box lingers this long over nothing (as on the Atlas)
// A robot vacuum's target (the tracked layer's vacuumsOf): "vacuum" robot 1, "vacuum:<id>" another (robot_fleet.py).
const isVacuum = (key) => key === "vacuum" || String(key || "").startsWith("vacuum:");
/** A piece of furniture linked to a device the Atlas has no marker for (a TV,
 *  a washer, a robot; P5): a tap or a hold opens Home Assistant's own
 *  controls for it, never a blind switch (a washer on a plug must never go
 *  off from a stray tap). */
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => ({ t: _fill }));
export function moreInfo(node, eid){
  node.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: eid } }));
}
// The bubble wirePress shows while a drag dims, the same face.
const DIM_BUBBLE = "position:fixed;z-index:10001;padding:4px 10px;border-radius:999px;font-size:13px;font-weight:800;"
  + "font-variant-numeric:tabular-nums;color:#111827;background:linear-gradient(135deg,#f59e0b,#fbbf24);"
  + "box-shadow:0 0 18px rgba(251,191,36,.6);pointer-events:none;font-family:Inter,system-ui,sans-serif";

/** What can move a door: the barrier card's own opener (lights_map.js
 *  openBarrierCard: its linked opener, or its link itself when that is a
 *  cover) — a garage door, a gate. Such a door never goes to that card from
 *  a tap, since its Open, Close or Trigger is one press away there. bar: the
 *  barrier as its card is handed it (live_aboard_house.js barrierCardOf). */
export function doorMover(bar){
  if (!bar) return null;
  const link = String(bar.linked_entity_id || "");
  return bar.linked_opener_entity_id || (link.split(".")[0] === "cover" ? link : null);
}

/**
 * o = {
 *   root            the 3D view's element (the marks and the box go in it)
 *   pick(x, y)      → {hit, under} | null: the target under client (x, y)
 *                     and the devices under it. A target is {kind: "device" |
 *                     "room" | "floor" | "door" | "entity" | "tag" | "scanner" |
 *                     "person", key, label, eid?, room?, z?, bar?, card?,
 *                     live?} — z is the
 *                     plate's storey as the Atlas's badge carries it, bar the
 *                     barrier as its card is handed it; "entity" a piece of
 *                     furniture linked to a device the Atlas has no marker
 *                     for (P5); a tag or a scanner says what it is (card:
 *                     {title, lines, buttons?: [{text, title?, act}]})
 *                     beside it when tapped (P6), a person their card
 *                     (live() → where they are now, as they walk), and
 *                     a door something moves its read-only card (doorMover).
 *   screenOf(t)     → {x, y} | {poly: [[x, y], …]} | null, in px from root
 *   api()           → the host's use api, or null (then nothing is pressed)
 *   frame()         asks the view for a frame (the hold is timed on frames)
 *   cursor(on)      the pointer over something to press, or not
 *   marked(t)       optional: what is hovered or pressed now (t), or null
 *   lightTaps()     optional: false while a tap switches no light (the ⋯
 *                     list's "Tap a light to switch it" unticked); a tap is
 *                     then picked again with pick(x, y, true): no lights
 *   switched(ok)    optional: a light was switched by a press (ok), or the
 *                     switch failed (the opt-in report's count)
 *   switchedTo(eid, on, undo)  optional: a tap switched light `eid` on or off;
 *                     undo() switches it back (the host says so, with Undo)
 *   buttons()       optional: the ⋯ list's "Lights as buttons" as they stand,
 *                     [{x, y (px from root), n, on: "all" | "some" | "none" |
 *                     "gone"}] ([] while it is off): painted over the house on
 *                     every frame; a press on one is pick()'s (its target has
 *                     btn: "light", or kind "lights" with eids and btn:
 *                     "several"; a room's floor btn: "room")
 *   roomTaps(t)     optional: true while a tap on device `t` is its room's
 *                     instead (the buttons on, t no button): picked again
 *                     with pick(x, y, "room")
 *   tapped(what)    optional: a tap on a button ("light", "several") or on a
 *                     room's floor ("room"), for the opt-in report's count
 *   roomSwitched(room, what, n, undo)  optional: the ⋯ list's "Rooms as light
 *                     switches": a tap on a room's floor (pick()'s target has
 *                     sw: true) switched its n lights "on" or "off" (undo()
 *                     puts them back), or a hold then a drag dimmed them ("dim")
 *   openRoom(room)  optional: the view's own room panel for `room` (true: it
 *                     opened); else, or false, the host's room sheet (api.openRoom)
 *   said(text)      optional: a tap on a sensor says what it reads (the view's own note); without it, the host's toggle
 *   person(t)       optional: a hold on a person opens their figure's card
 *                     (figure_card.js; true: it opened). Without it, or false
 *                     (a wall), a hold is a tap: their small card
 * }
 */
export function createUseSurface(o){
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "la3d-ov");
  svg.setAttribute("aria-hidden", "true");
  const btnG = document.createElementNS(NS, "g");
  const hoverG = document.createElementNS(NS, "g");
  svg.appendChild(btnG);
  svg.appendChild(hoverG);
  o.root.appendChild(svg);
  const hudBox = document.createElement("div");
  hudBox.className = "la3d-hud";
  const hud = document.createElement("div");
  hud.className = "lv-hoverhud";
  hud.hidden = true;
  hudBox.appendChild(hud);
  o.root.appendChild(hudBox);
  // Leaving the box for anywhere but the house is done with it.
  hudBox.addEventListener("pointerleave", (e) => {
    if (!press && !(e && e.relatedTarget && o.root.contains(e.relatedTarget))) hideHud();
  });

  let press = null, hover = null, hudKey = "", emptySince = null, rerender = null, lastHover = null, card = null;
  const now = () => (typeof performance !== "undefined" ? performance.now() : Date.now());
  const stamp = (e) => (e && Number.isFinite(e.timeStamp) ? e.timeStamp : now());

  // ── the marks over the house ──────────────────────────────────────────────
  function shape(tag, attrs){
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
    return n;
  }
  function mark(t, g){
    if (g === hoverG && typeof o.marked === "function") o.marked(t || null);   // what is hovered or pressed
    while (g.firstChild) g.removeChild(g.firstChild);
    const at = t ? o.screenOf(t) : null;
    if (!at) return;
    const st = { fill: "none", stroke: "#e879f9", "stroke-width": "2", "stroke-opacity": "0.9", "stroke-linejoin": "round" };
    if (at.poly) g.appendChild(shape("polygon", { ...st, points: at.poly.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ") }));
    else g.appendChild(shape("circle", { ...st, cx: at.x.toFixed(1), cy: at.y.toFixed(1), r: HOVER_R }));
  }
  // "Lights as buttons": one disc a light (lit: gold), or its count where several overlap, on the floor under it; a
  // dotted plumb line from the disc up to each fixture and a dot on the fixture, so where the light itself is shows
  // (none for a fixture nearer than STEM_MIN: it is under the disc). The nodes are kept and moved, so a turning
  // house makes none.
  function paintButtons(){
    const list = typeof o.buttons === "function" ? o.buttons() || [] : [];
    while (btnG.childNodes.length > list.length) btnG.removeChild(btnG.lastChild);
    list.forEach((b, i) => {
      let g = btnG.childNodes[i];
      if (!g) {
        g = shape("g", { class: "la3d-btn" });
        g.appendChild(shape("path", { class: "stem" }));
        g.appendChild(shape("path", { class: "tip" }));
        g.appendChild(shape("circle", { r: BTN_R }));
        g.appendChild(shape("text", {}));
        btnG.appendChild(g);
      }
      g.setAttribute("transform", `translate(${b.x.toFixed(1)},${b.y.toFixed(1)})`);
      g.setAttribute("data-on", b.on);
      const far = (b.stems || []).filter(s => Math.hypot(s[0], s[1]) >= STEM_MIN);
      g.childNodes[0].setAttribute("d", far.map(s => { const k = BTN_R / Math.hypot(s[0], s[1]); return `M${(s[0] * k).toFixed(1)},${(s[1] * k).toFixed(1)}L${s[0].toFixed(1)},${s[1].toFixed(1)}`; }).join(""));
      g.childNodes[1].setAttribute("d", far.map(s => `M${s[0].toFixed(1)},${s[1].toFixed(1)}h0`).join(""));
      const words = b.n > 1 ? String(b.n) : "";
      if (g.lastChild.textContent !== words) g.lastChild.textContent = words;
    });
  }
  // What is pressed says its name beside the finger (proposal 3), so a finger that has landed on the wrong thing sees
  // it before it lifts (sliding away hands the press back: nothing happens). Gone with the press.
  function nameTag(t){
    const at = t && t.label ? o.screenOf(t) : null;
    if (!at) return;
    const p = pointOf(at), n = shape("text", { class: "la3d-pressname", x: p[0].toFixed(1), y: (p[1] - HOVER_R - 12).toFixed(1) });
    n.textContent = t.label;
    hoverG.appendChild(n);
  }
  // Where a target stands on the screen: its point, or the middle of its
  // outline (a door, a room). The pressed ring and a card both go there.
  const pointOf = (at) => (at.poly ? at.poly.reduce((a, q) => [a[0] + q[0] / at.poly.length, a[1] + q[1] / at.poly.length], [0, 0]) : [at.x, at.y]);
  // The pressed ring (lights_map.js pressRing's own circle and classes, so
  // styles.css's .lpress animation fills it and .armed turns it gold).
  function ringFor(t){
    const at = o.screenOf(t);
    if (!at) return null;
    const p = pointOf(at);
    const circ = (2 * Math.PI * RING_R).toFixed(1);
    const c = shape("circle", { class: "lpress", cx: p[0].toFixed(1), cy: p[1].toFixed(1), r: RING_R, fill: "none",
      stroke: "#fbbf24", "stroke-width": "3", "pointer-events": "none", "stroke-dasharray": circ, "stroke-dashoffset": circ });
    c.style.setProperty("--lv-ring-ms", `${HOLD_MS - PRESS_RING_MS}ms`);
    svg.appendChild(c);
    return c;
  }
  function placeRing(c, t){
    const at = c && o.screenOf(t);
    if (!at) return;
    const p = pointOf(at);
    c.setAttribute("cx", p[0].toFixed(1)); c.setAttribute("cy", p[1].toFixed(1));
  }

  // ── the hover box ─────────────────────────────────────────────────────────
  const line = (k, text, tag = "div", cls = "lv-hoverhud-hit") => {
    const n = document.createElement(tag);
    n.className = cls;
    const kk = document.createElement("span");
    kk.className = "lv-hoverhud-k";
    kk.textContent = k;
    n.appendChild(kk);
    n.appendChild(document.createTextNode(text));
    return n;
  };
  function showHud(top, under){
    const key = [top, ...under].map(u => u.key + "=" + u.label).join("|");
    emptySince = null;
    if (key === hudKey && !hud.hidden) return;
    hudKey = key;
    while (hud.firstChild) hud.removeChild(hud.firstChild);
    hud.hidden = false;
    hud.appendChild(line(t("Click"), top.label));
    for (const u of under) {
      const b = line(t("Under"), u.label, "button", "lv-hoverhud-under");
      b.type = "button";
      b.title = t("Act on this one instead — it's under the marker on top");
      b.addEventListener("click", (e) => { e.stopPropagation(); actUnder(u); });
      hud.appendChild(b);
    }
  }
  function hideHud(){ hudKey = ""; emptySince = null; hud.hidden = true; }

  // ── a tag's or a scanner's card (P6) ──────────────────────────────────────
  // What a tapped tag says (its name, room, when last seen, which scanners
  // hear it) or a tapped scanner (where it is, how high), beside it. It
  // follows it as the house turns; the next press anywhere, or ✕, closes it.
  const CARD = "position:absolute;z-index:7;box-sizing:border-box;min-width:170px;max-width:min(280px,calc(100% - 12px));padding:8px 10px 9px;"
    + "border-radius:10px;background:rgba(6,14,9,.95);border:1px solid rgba(94,234,212,.45);color:#e2e8f0;font:13px/1.45 Inter,system-ui,sans-serif;"
    + "box-shadow:0 12px 32px rgba(0,0,0,.5);pointer-events:auto";
  function placeCard(){
    if (!card) return;
    const at = o.screenOf(card.t);
    if (!at) { card.el.style.visibility = "hidden"; return; }
    // Under it (its name is over it), or over its name when there is no room below.
    const [ax, ay] = pointOf(at);
    const W = o.root.clientWidth || 0, H = o.root.clientHeight || 0, w = card.el.offsetWidth || 200, h = card.el.offsetHeight || 80;
    const x = W ? Math.max(6, Math.min(ax - w / 2, W - w - 6)) : ax - w / 2;
    let y = ay + 22;
    if (H && y + h > H - 6) y = Math.max(6, ay - h - 52);
    card.el.style.left = `${Math.round(x)}px`; card.el.style.top = `${Math.round(y)}px`; card.el.style.visibility = "";
  }
  // Escape closes the card, as ✕ does (a keyboard has no other way to it).
  const onEsc = (e) => { if (e.key === "Escape") closeCard(); };
  const keys = () => (typeof window !== "undefined" && typeof window.addEventListener === "function" ? window : null);
  function closeCard(){
    if (!card) return;
    { const w = keys(); if (w) w.removeEventListener("keydown", onEsc); }
    try { card.el.remove(); } catch (_) { /* gone with the view */ }
    card = null;
  }
  function showCard(tgt){
    closeCard();
    const c = tgt.card || { title: tgt.label, lines: [] }, el = document.createElement("div");
    el.className = "la3d-tagcard";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-label", c.title);
    el.style.cssText = CARD;
    const head = document.createElement("div"), name = document.createElement("b"), x = document.createElement("button");
    head.style.cssText = "display:flex;gap:8px;align-items:flex-start;margin-bottom:3px";
    name.style.cssText = "flex:1;font-size:14px;color:#5eead4";
    name.textContent = c.title;
    x.type = "button"; x.textContent = "✕"; x.title = t("Close");
    x.setAttribute("aria-label", t("Close"));
    x.className = "la3d-cardx";                 // its look and its finger size: the 3D view's own sheet
    x.addEventListener("click", (e) => { e.stopPropagation(); closeCard(); });
    head.append(name, x);
    el.appendChild(head);
    for (const l of c.lines || []) { const d = document.createElement("div"); d.textContent = l; el.appendChild(d); }
    // A person's card has its buttons (Follow: live_aboard_panel.js); one closes the card.
    if (Array.isArray(c.buttons) && c.buttons.length) {
      const row = document.createElement("div");
      row.className = "la3d-cbtns";
      for (const B of c.buttons) {
        const b = document.createElement("button");
        b.type = "button"; b.textContent = B.text; if (B.title) b.title = B.title;
        b.addEventListener("click", (e) => { e.stopPropagation(); closeCard(); B.act(); });
        row.appendChild(b);
      }
      el.appendChild(row);
    }
    for (const ev of ["pointerdown", "pointerup", "click", "wheel"]) el.addEventListener(ev, (e) => e.stopPropagation());
    o.root.appendChild(el);
    card = { t: tgt, el };
    // What the card reads as it opens (a message waiting for this person: views/tell.js), added to it when it comes.
    if (typeof c.opened === "function") c.opened(el);
    { const w = keys(); if (w) w.addEventListener("keydown", onEsc); }
    placeCard();
  }
  // An "Under" pick does what a tap on that device does (the sidebar's
  // onPickUnder): motion its activity, a device with controls its controls,
  // anything else switches.
  function actUnder(u){
    if (u.kind === "entity") { moreInfo(o.root, u.eid); return; }
    const api = o.api();
    const l0 = api && api.lightsByEid ? api.lightsByEid[u.eid] : null;
    if (!l0) return;
    if (l0.isMotion) api.openActivity(u.eid);
    else if (api.controlsFor(l0)) api.openControls(u.eid);
    else tapSwitch(api, u.eid, l0, u);
  }
  // Where the flat Atlas switches (api.toggle), here too; a light or an LED
  // strip (lights_map.js isTapLight) not while this screen's ⋯ "Tap a light
  // to switch it" is unticked (o.lightTaps), and each one switched counted
  // (o.switched). The switch is the Atlas's own: its look flipped at once,
  // its "Could not toggle" on a failure.
  // A sensor read by a tap says what it reads in the view's own note, over the bar (o.said), not in the panel's, which
  // lay on the floor stepper (2026-12-24); the words are the flat Atlas's (lights_map.js readoutOf, as toggleEntity says
  // them). Anything else, and a view that hands no o.said, goes to the host's toggle as ever.
  function readOut(api, eid){
    const dom = String(eid).split(".")[0];
    if (typeof o.said === "function" && api.hass && (dom === "sensor" || dom === "binary_sensor")) { o.said(readoutOf(api.hass, eid)); return; }
    api.toggle(eid);
  }
  function tapSwitch(api, eid, l0, t){
    if (!isTapLight(eid, l0)) { readOut(api, eid); return; }
    if (o.lightTaps && !o.lightTaps()) return;
    // Counted and ringed only once it switched (toggleEntity: true); a failure counted; nothing sent (no hass), neither.
    const wasOn = l0.state === "on";
    const done = (ok) => {
      if (ok === true) { pulse(t); if (o.switchedTo) o.switchedTo(eid, !wasOn, () => api.toggle(eid)); }
      if (o.switched && typeof ok === "boolean") o.switched(ok);
    };
    Promise.resolve(api.toggle(eid)).then(done, () => done(false));
  }
  // A light switched by a tap: one ring opening out from it in the pressed
  // ring's gold, so a tap that worked is seen even where its glow changes
  // little (a wall at a distance). One Web Animation on the overlay, gone
  // when it ends: no frames of the 3D view, nothing running between taps.
  function pulse(t){
    const at = t && o.screenOf(t);
    if (!at) return;
    const p = pointOf(at);
    const c = shape("circle", { class: "la3d-tapped", cx: p[0].toFixed(1), cy: p[1].toFixed(1), r: RING_R, fill: "none",
      stroke: "#fbbf24", "stroke-width": "3", "pointer-events": "none" });
    svg.appendChild(c);
    if (typeof c.animate !== "function") { c.remove(); return; }
    c.style.transformBox = "fill-box"; c.style.transformOrigin = "center";
    const a = c.animate([{ transform: "scale(0.6)", opacity: 0.95 }, { transform: "scale(1.8)", opacity: 0 }], { duration: 520, easing: "ease-out" });
    a.onfinish = () => c.remove();
  }

  // "Rooms as light switches": a room's lights as the Atlas's sheets count them (roomAggregate), switched the way the
  // room sheet's "All lights on / off" does (the host's api.setMany). A tap: all on, or all off if any is on.
  const roomLights = (api, room) => roomAggregate(Object.values(api.lightsByEid || {}).filter(Boolean), room).lightEids.map(e => api.lightsByEid[e]);
  // A room's panel beside the house (the view's: o.openRoom), else the host's room sheet.
  const openRoom = (api, room) => { if (!(typeof o.openRoom === "function" && o.openRoom(room))) api.openRoom(room); };
  function roomSwitch(api, t){
    const all = roomLights(api, t.room), lit = all.filter(l => l.state === "on");
    if (!all.length || typeof api.setMany !== "function") { openRoom(api, t.room); return; }
    const on = !lit.length, eids = (on ? all : lit).map(l => l.entity_id);
    api.setMany(eids, on);
    pulse(t);
    if (o.roomSwitched) o.roomSwitched(t.room, on ? "on" : "off", eids.length, () => api.setMany(eids, !on));
  }

  // ── a press ───────────────────────────────────────────────────────────────
  function endPress(){
    const p = press;
    press = null;
    if (!p) return;
    if (p.ring) { try { p.ring.remove(); } catch (_) { /* gone with the view */ } }
    if (p.bubble) { try { p.bubble.remove(); } catch (_) { /* gone already */ } }
    if (p.touch) hideHud();
  }
  // What the release meant, done the Atlas's way (wirePress's finish, the
  // room / floor / barrier clicks).
  function act(p, r){
    const api = p.api, tgt = p.target;
    if (r === "tap" && tgt.btn && typeof o.tapped === "function") o.tapped(tgt.btn);
    if (tgt.kind === "entity") { if (r === "tap" || r === "open") moreInfo(o.root, tgt.eid); return; }
    if (tgt.kind === "device") {
      const eid = tgt.eid, l0 = api.lightsByEid[eid];
      if (l0.isMotion) { if (r === "tap") readOut(api, eid); else if (r === "open") api.openActivity(eid); return; }   // a tap reads it, a hold opens its activity
      if (l0.isLock) { if (r === "tap" || r === "open") api.openControls(eid); return; }   // never turned by a tap: its card has Lock and Unlock
      if (r === "tap") { tapSwitch(api, eid, l0, tgt); return; }
      if (r === "open") { if (p.holdable) api.openControls(eid); else tapSwitch(api, eid, l0, tgt); return; }
      if (r === "drag-end") {
        const b = p.dragTo;
        if (typeof b === "number" && api.hass) setLightBrightness(api.hass, eid, b).then(q => _tellProblems(api.toast, q)).catch(() => api.toast(t("Could not set brightness"), true));
        rerender = { at: now() + 500, api };
        o.frame();
      }
      return;
    }
    if (r === "drag-end" && tgt.kind === "room" && tgt.sw) {
      const b = p.dragTo;
      if (typeof b === "number" && api.hass) for (const eid of p.dimEids) setLightBrightness(api.hass, eid, b).then(q => _tellProblems(api.toast, q)).catch(() => api.toast(t("Could not set brightness"), true));
      if (typeof b === "number" && o.roomSwitched) o.roomSwitched(tgt.room, "dim", p.dimEids.length, null);
      rerender = { at: now() + 500, api };
      o.frame();
      return;
    }
    if (r !== "tap" && r !== "open") return;
    // The robot vacuum (2026-11-24, the owner: "press and hold on a map to surface [it]"): a hold opens its robovac
    // card (robovac_card.js, loaded then), a tap its small card as ever.
    // Each robot its own (2026-12-01, robot_fleet.py): "vacuum" is robot 1, "vacuum:<id>" another, whose card opens.
    if (isVacuum(tgt.key) && r === "open") {
      if (typeof api.ctl === "function") api.ctl("card:robovac");        // the Atlas page's count of its controls
      const robot = String(tgt.key).startsWith("vacuum:") ? String(tgt.key).slice("vacuum:".length) : null;
      import(`./robovac_card.js${_shared}`)
        .then(m => m.openRobovacCard(api, { lines: (tgt.card && tgt.card.lines) || [], ...(robot ? { robot } : {}) }))
        .catch(err => console.warn("PadSpan: robovac_card failed to load", err));
      return;
    }
    // A person (2026-12-12, the owner: "a card that shows on a long click that allows changes to that sim character"):
    // a hold opens their figure's card where the view has one (o.person), a tap their small card as ever.
    if (tgt.kind === "person" && r === "open" && typeof o.person === "function" && o.person(tgt)) return;
    // A group's chip (dots on each other, live_aboard_raised.js layoutNames): a tap or a hold opens it round itself, or closes it.
    if (tgt.kind === "group") { if (typeof tgt.toggle === "function") tgt.toggle(); return; }
    // Its card opened, counted by its kind on the Atlas page (api.ctl: lights_panel.js _ctl).
    if ((tgt.kind === "tag" || tgt.kind === "scanner" || tgt.kind === "person") && typeof api.ctl === "function") api.ctl(tgt.kind === "person" ? "card:person" : "card:tag");
    if (tgt.kind === "tag" || tgt.kind === "scanner" || tgt.kind === "person") { showCard(tgt); return; }
    // A button standing for several lights: each with its switch, on the Atlas's own sheet.
    if (tgt.kind === "lights" && typeof api.ctl === "function") api.ctl("card:light");   // the Atlas page's count, as above
    if (tgt.kind === "lights") { if (typeof api.openLights === "function") api.openLights(tgt.eids); return; }
    if (tgt.kind === "room" && tgt.sw && r === "tap") roomSwitch(api, tgt);
    else if (tgt.kind === "room") openRoom(api, tgt.room);
    else if (tgt.kind === "floor") api.openFloor(tgt.z);
    // A door something can move (a garage door, a gate: doorMover) never
    // moves from a tap, nor from anything a tap shows: a tap shows what it
    // reads (its card: state, last moved; nothing on it to press but its
    // close); a hold opens Home Assistant's own controls for what moves it.
    else if (tgt.kind === "door" && doorMover(tgt.bar)) { if (r === "open") moreInfo(o.root, doorMover(tgt.bar)); else showCard(tgt); }
    else if (tgt.kind === "door" && tgt.bar && tgt.bar.linked_entity_id && api.hass) openBarrierCard(api.hass, tgt.bar, api);
  }
  // The hold is armed once HOLD_MS has passed still (the Atlas's timer).
  // Checked on the frames, and on the next move too, so a slow screen whose
  // frame comes late never turns a held drag into a cancelled press.
  function arm(p, t){
    if (!p.holdable || p.armed || t - p.t0 < HOLD_MS || p.tracker.tick(t) !== "arm") return;
    p.armed = true;
    if (p.ring) p.ring.classList.add("armed");
    p.dragBri = null;
  }
  // A hold then a drag (dimmable lights): relative brightness, sent at most
  // every 180 ms, the bubble showing the level — wirePress's own.
  function dim(e, r){
    const p = press, api = p.api, eid = p.dimEids ? p.dimEids[0] : p.target.eid;   // a room starts from its first light's level
    if (e.preventDefault) e.preventDefault();
    if (p.dragBri === null) {
      const st = api.hass && api.hass.states ? api.hass.states[eid] : null;
      const ex = exactDeviceOf(eid);
      p.dragBri = ex ? (_exactBrightness(api.hass && api.hass.states, ex) ?? ex.lookBri ?? 128)
        : typeof st?.attributes?.brightness === "number" ? st.attributes.brightness : (lastBrightness(eid) || 128);
      if (p.ring) { p.ring.remove(); p.ring = null; }
      p.bubble = document.createElement("div");
      p.bubble.style.cssText = DIM_BUBBLE;
      document.body.appendChild(p.bubble);
    }
    const b = dragBrightness(p.dragBri, r.dy);
    p.bubble.textContent = `${Math.round(b / 255 * 100)}%`;
    p.bubble.style.left = `${e.clientX + 16}px`; p.bubble.style.top = `${e.clientY - 14}px`;
    p.dragTo = b;
    const t = Date.now();
    // A room's lights each get the level, less often (several calls a time).
    if (t - p.lastSend > (p.dimEids ? 400 : 180) && api.hass) {
      p.lastSend = t;
      for (const one of p.dimEids || [eid]) setLightBrightness(api.hass, one, b).catch(() => {});
    }
  }

  return {
    /** A pointer went down on the house. True: a press on something has
     *  started, and the camera waits; false: nothing to press there. */
    down(e){
      if (press || (e.pointerType === "mouse" && e.button !== undefined && e.button !== 0)) return false;
      closeCard();
      const api = o.api();
      const found = api ? o.pick(e.clientX, e.clientY) : null;
      const t = found && found.hit;
      if (!t) return false;
      let holdable = false, canDrag = false;
      if (t.kind === "device") {
        // The Atlas wires a press only for a device it knows (wirePress).
        const l0 = api.lightsByEid ? api.lightsByEid[t.eid] : null;
        if (!l0) return false;
        holdable = !!api.controlsFor(l0);
        canDrag = !!l0.dimmable && String(t.eid).startsWith("light.");
      }
      if (t.kind === "door" && doorMover(t.bar)) holdable = true;   // a door that moves: hold for Home Assistant's own controls
      if (isVacuum(t.key)) holdable = true;                          // a robot vacuum: hold for its robovac card
      if (t.kind === "person" && typeof o.person === "function") holdable = true;   // a person: hold for their figure's card
      // "Rooms as light switches": a hold is the room's sheet, a hold then a drag dims its dimmable lights.
      let dimEids = null;
      if (t.kind === "room" && t.sw) {
        holdable = true;
        const dim = roomLights(api, t.room).filter(l => l.dimmable && String(l.entity_id).startsWith("light.")).map(l => l.entity_id);
        if (dim.length) { dimEids = dim; canDrag = true; }
      }
      // A finger rolls a few millimetres as it lands and lifts: on a wall screen that passed the mouse's 8 px, the press
      // was dropped for a turn of the house too small to see, and the tap did nothing at all (his wall, 2026-11-12).
      const tracker = createHoldTracker(e.pointerType === "touch" ? { canDrag, slopPx: TOUCH_SLOP_PX } : { canDrag });
      tracker.down(e.clientX, e.clientY, stamp(e));
      press = { target: t, api, tracker, holdable, t0: stamp(e), x: e.clientX, y: e.clientY, ring: null, armed: false, dragBri: null, dragTo: null,
                bubble: null, lastSend: 0, touch: e.pointerType === "touch", dimEids };
      hover = null;
      mark(t, hoverG);
      nameTag(t);
      showHud(t, []);
      o.frame();
      return true;
    },
    /** The pressed pointer moved: "cancel" hands it back to the camera,
     *  "dim" is a drag dimming the light, null is nothing yet. */
    move(e){
      if (!press) return null;
      arm(press, stamp(e));
      const r = press.tracker.move(e.clientX, e.clientY);
      if (r === "cancel") { mark(null, hoverG); endPress(); return "cancel"; }
      if (r && r.action === "drag") { dim(e, r); return "dim"; }
      return null;
    },
    up(e){
      if (!press) return;
      const p = press, r = p.tracker.up(stamp(e));
      if (p.touch) mark(null, hoverG);
      endPress();
      // "Tap a light to switch it" unticked: a tap is never a light's (review 2026-11-11); what is there without the
      // lights answers it (a door, a room's name, a marker), as before the lights were tappable. A hold is the light's.
      const t = p.target, l0 = t.kind === "device" && p.api.lightsByEid ? p.api.lightsByEid[t.eid] : null;
      if (r === "tap" && l0 && isTapLight(t.eid, l0) && o.lightTaps && !o.lightTaps()) {
        const again = o.pick(p.x, p.y, true), h = again && again.hit;
        if (h && (h.kind !== "device" || p.api.lightsByEid[h.eid])) act({ ...p, target: h }, r);
        return;
      }
      // "Lights as buttons": a tap is a button's or the room's. A sensor, a readout or a lock under the finger opens
      // its room (its own line is on that sheet); outside every room it answers as ever. A hold is still its own.
      if (r === "tap" && t.kind === "device" && typeof o.roomTaps === "function" && o.roomTaps(t)) {
        const again = o.pick(p.x, p.y, "room"), h = again && again.hit;
        if (h) { act({ ...p, target: h }, r); return; }
      }
      act(p, r);
    },
    cancel(){
      if (!press) return;
      press.tracker.cancel();
      mark(null, hoverG);
      endPress();
    },
    /** A mouse or pen moving over the house (no button down). */
    hover(e){
      if (press) return;
      lastHover = { clientX: e.clientX, clientY: e.clientY };
      const found = o.api() ? o.pick(e.clientX, e.clientY) : null;
      if (found && found.hit) {
        hover = found;
        mark(found.hit, hoverG);
        showHud(found.hit, found.under || []);
        o.cursor(true);
        return;
      }
      hover = null;
      mark(null, hoverG);
      o.cursor(false);
      // Crossing empty space on the way to the box must not hide it at once.
      if (!hud.hidden && emptySince === null) { emptySince = stamp(e); o.frame(); }
    },
    /** The house changed under a still pointer (a poll): what is there now,
     *  in its words now — a door just opened says so. */
    rehover(){
      if (press || !hover || !lastHover) return;
      const found = o.api() ? o.pick(lastHover.clientX, lastHover.clientY) : null;
      if (found && found.hit) { hover = found; mark(found.hit, hoverG); showHud(found.hit, found.under || []); }
    },
    /** The pointer left the house (into the box itself: kept). */
    leave(e){
      if (e && e.relatedTarget && hudBox.contains(e.relatedTarget)) return;
      lastHover = null;
      hover = null;
      mark(null, hoverG);
      o.cursor(false);
      if (!press) hideHud();
    },
    /** Called on the view's frames: the ring, the arming, the box's grace,
     *  the redraw after a dim. True while it still needs frames. */
    tick(t){
      let more = false;
      const p = press;
      if (p && p.holdable && p.tracker.active && !p.armed) {
        if (!p.ring && t - p.t0 >= PRESS_RING_MS) p.ring = ringFor(p.target);
        arm(p, t);
        more = !p.armed;
      }
      if (emptySince !== null && !press) {
        if (t - emptySince >= HIDE_GRACE_MS) hideHud(); else more = true;
      }
      if (rerender) {
        if (t >= rerender.at) { const r = rerender; rerender = null; try { r.api.rerender(); } catch (_) { /* the host's */ } }
        else more = true;
      }
      return more;
    },
    /** Open the card of `t` (a tag, a scanner or a person, as pick() gives it). */
    show(t){ if (t) showCard(t); },
    /** The camera moved: the marks follow what they mark. */
    layout(){
      if (press) { mark(press.target, hoverG); if (press.ring) placeRing(press.ring, press.target); }
      else if (hover) mark(hover.hit, hoverG);
      paintButtons();
      placeCard();
    },
    /** Forget what is shown (the house was rebuilt, or the view left). */
    clear(){
      if (press) this.cancel();
      hover = null;
      mark(null, hoverG);
      hideHud();
      closeCard();
    },
    dispose(){
      this.clear();
      while (btnG.firstChild) btnG.removeChild(btnG.firstChild);
      try { svg.remove(); hudBox.remove(); } catch (_) { /* gone with the view */ }
    },
    get pressing(){ return !!press; },
    state(){
      return { hover: hover && hover.hit ? hover.hit.key : null, hud: hud.hidden ? null : hud.textContent,
               under: hover && hover.under ? hover.under.map(u => u.key) : [],
               press: press ? { key: press.target.key, armed: press.armed, ring: !!press.ring, dimming: press.dragBri !== null } : null,
               card: card ? { key: card.t.key, text: card.el.textContent } : null,
               buttons: Array.from(btnG.childNodes).map(g => ({ at: g.getAttribute("transform"), on: g.getAttribute("data-on"), words: g.lastChild.textContent,
                 stems: (g.childNodes[1].getAttribute("d") || "").split("M").length - 1 })) };
    },
  };
}
