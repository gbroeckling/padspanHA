// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house: a person's figure, changed where they stand
// (the owner, 2026-12-12: "add a card that shows on a long click that allows
// changes to that sim character ... options for clothing, skin color, etc.").
// A hold on someone in the house opens it (live_aboard_use.js; a tap is their
// small card as ever):
//
//   Figure    how they are drawn: Simple (the token) or Lifelike (a body with
//             arms and legs that walks)
//   Body and skin   height, build, skin
//   Hair      its cut and colour, a beard
//   Clothes   the top and the bottom, each its kind and its colour, and the
//             shoes (the lifelike body's)
//   Extras    glasses, a cap
//
// with the figure beside them as it will be (walking, unless the screen asks
// for less motion, or Stand is pressed). Save writes that one figure to the
// 3D file (house3d_edit: the server checks it against the builders' own
// lists, as Furnish's Save does) and the house draws it at once; Remove takes
// the figure away (they are a soft marker again); Cancel leaves everything as
// it was, and so do Esc, ✕ or a tap beside the card, which ask first once
// something was changed (Save, Discard, Keep editing: unsaved_work.js, as the
// 3D editor asks). Someone with no figure yet gets a new
// one to start from. What places them in the house (their phone or tag) is
// not this card's: it says where that is picked.
//
// The settings are the builders' (live_aboard_furniture.js FIGURE), drawn with
// the editor's own controls and preview (live_aboard_people.js): one list of
// what a figure has, here and in Furnish. figureCardMachine is the card
// without a page (tests/js/figure_card.mjs runs both).

const _q = new URL(import.meta.url).search;
// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const PE = await import(`./live_aboard_people.js${_q}`);
const { holdUnsaved, unsavedChoices } = await import(`./unsaved_work.js${_q}`);
const { el } = await import(`./live_aboard_photo.js${_shared}`).catch(() => import(`./live_aboard_photo.js${_q}`));
const { SHEET: C } = await import(`./robovac_card.js${_shared}`).catch(() => import(`./robovac_card.js${_q}`));
// prefers-reduced-motion: the panel's one check (it imports nothing itself).
const { prefersStill } = await import(`./iso_motion.js${_shared}`).catch(() => import(`./iso_motion.js${_q}`));
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${_shared}`).catch(() => ({ t: _fill }));

/** A choice's own word, by its setting ("long" is a haircut and a sleeve). */
const WORDS = {
  style: { simple: () => t("Simple"), lifelike: () => t("Lifelike") },
  build: { slim: () => t("Slim"), medium: () => t("Medium"), broad: () => t("Broad") },
  hair: { none: () => t("None"), short: () => t("Short"), long: () => t("Long"), bun: () => t("Bun"), ponytail: () => t("Ponytail"), curly: () => t("Curly") },
  top: { tee: () => t("T-shirt"), long: () => t("Long sleeves"), hoodie: () => t("Hoodie"), jacket: () => t("Jacket") },
  bottom: { trousers: () => t("Trousers"), shorts: () => t("Shorts"), skirt: () => t("Skirt") },
};
const COLOUR = { skin: () => t("Skin colour"), hair: () => t("Hair colour"), top: () => t("Top colour"), bottom: () => t("Bottom colour"),
                 shoes: () => t("Shoe colour"), eyes: () => t("Eye colour") };
/** The card's parts, in order: a setting by its key, a colour as "colour:<name>". */
export const LAYOUT = [
  [() => t("Body and skin"), ["height_m", "build", "colour:skin", "colour:eyes"]],
  [() => t("Hair"), ["hair", "colour:hair", "beard"]],
  [() => t("Clothes"), ["top", "colour:top", "bottom", "colour:bottom", "colour:shoes"]],
  [() => t("Extras"), ["glasses", "hat"]],
];
/** Why a card cannot save, in words. */
const READ_ONLY = {
  house3d_sample: () => t("This is the sample house; switch to Live to edit your own."),
  // The editor's own words for these (live_aboard_edit.js CANT_EDIT).
  house3d_newer: () => t("Can't edit: a newer PadSpan saved Live Aboard's file, and this version never changes it. Update PadSpan to edit it."),
  read_failed: () => t("Can't edit: Live Aboard's file couldn't be read (nothing in it was changed). Show Map, then Live Aboard, to try again."),
};
const WALK_TURN_MS = 1150;                 // one whole turn of the preview's walk (a step with each leg)

/**
 * The card without a page. F: the builders (live_aboard_furniture.js);
 * figure: {params, origin} as the 3D file has it, or null (no figure yet: a
 * new one). → {params, had, dirty(), set(key, v) (a colour as "colors.<name>"),
 * shows(key, colour), rows() ([{title, items: [{key, colour}]}]: what the
 * body picked has, in the card's order, anything LAYOUT does not name under
 * "More"), entry() (what Save writes)}.
 */
export function figureCardMachine(F, figure){
  const had = !!(figure && figure.params && typeof figure.params === "object");
  const first = JSON.stringify(PE.clampFigureParams(F, had ? figure.params : PE.figureDefaults(F)));
  const m = {
    had,
    params: JSON.parse(first),
    // A new figure is a change by itself: Save is there to make it.
    dirty: () => !had || JSON.stringify(m.params) !== first,
    // Something the person changed here: leaving without a choice asks first (unsaved_work.js).
    changed: () => JSON.stringify(m.params) !== first,
    set(key, v){
      if (key.startsWith("colors.")) m.params.colors[key.slice(7)] = v;
      else m.params[key] = v;
      m.params = PE.clampFigureParams(F, m.params);
    },
    shows: (key, colour = false) => PE.figureShows(F, m.params, key, colour),
    rows(){
      const named = new Set(["style"]), out = [];
      for (const [title, keys] of LAYOUT) {
        const items = [];
        for (const k of keys) {
          named.add(k);
          const colour = k.startsWith("colour:"), key = colour ? k.slice(7) : k;
          const known = colour ? key in F.FIGURE.colors : F.FIGURE.params.some(s => s.key === key);
          if (known && m.shows(key, colour)) items.push({ key, colour });
        }
        if (items.length) out.push({ title: title(), items });
      }
      const more = [...F.FIGURE.params.filter(s => !named.has(s.key)).map(s => ({ key: s.key, colour: false })),
                    ...Object.keys(F.FIGURE.colors).filter(k => !named.has("colour:" + k)).map(k => ({ key: k, colour: true }))]
        .filter(i => m.shows(i.key, i.colour));
      if (more.length) out.push({ title: t("More"), items: more });
      return out;
    },
    entry: () => ({ params: PE.clampFigureParams(F, m.params), origin: figure && figure.origin === "photo" ? "photo" : "build" }),
  };
  return m;
}

let _open = null;
export function closeFigureCard(){
  if (!_open) return;
  const o = _open;
  _open = null;
  if (o.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(o.raf);
  if (typeof window !== "undefined" && window.removeEventListener) window.removeEventListener("keydown", o.esc);
  try { o.preview.dispose(); } catch (_) { /* gone with the page */ }
  try { o.overlay.remove(); } catch (_) { /* gone with the page */ }
}
/** The card as it is now (for the tests), or null. */
export function figureCardState(){
  return _open ? { key: _open.key, params: _open.m.params, dirty: _open.m.dirty(), saving: _open.saving, asking: !!_open.asking, text: _open.sheet.textContent } : null;
}

/**
 * o = {
 *   hass            Home Assistant (callWS: the Save)
 *   F               the builders (live_aboard_furniture.js)
 *   key, name       the person ("person.<name>") and what they are called
 *   figure          their figure in the 3D file ({params, origin}), or null
 *   lines           optional: their small card's lines (where they are)
 *   problem         optional: why the 3D file cannot be saved (the view's code), or null
 *   saved(data)     the 3D file as the server answered a Save: the view draws from it
 *   toast(msg, bad) optional: the host's
 * }
 */
export function openFigureCard(o){
  closeFigureCard();
  const F = o.F, m = figureCardMachine(F, o.figure || null);
  const toast = (msg, bad) => { try { if (o.toast) o.toast(msg, bad); } catch (_) { /* the host's */ } };
  const why = o.problem ? (READ_ONLY[o.problem] ? READ_ONLY[o.problem]() : String(o.problem)) : null;
  const overlay = el("div", { style: C.overlay }), sheet = el("div", { class: "ps-figure-card", role: "dialog", style: C.sheet });
  sheet.setAttribute("aria-label", t("{name}'s figure", { name: o.name }));
  const desktop = typeof window !== "undefined" && window.innerWidth > 768;
  if (desktop) { overlay.style.alignItems = "center"; sheet.style.borderRadius = "16px"; sheet.style.maxWidth = "640px"; sheet.style.maxHeight = "90vh"; }
  overlay.appendChild(sheet);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) leave(); });
  for (const ev of ["pointerdown", "pointerup", "wheel"]) sheet.addEventListener(ev, (e) => e.stopPropagation());
  const PW = 230, PH = 330;
  const preview = PE.makePreview(F, PW, PH, true);
  // The editor's own frame for it (live_aboard_people.js .prev), which this card's page does not carry.
  preview.el.style.cssText = `width:${PW}px;height:${PH}px;border-radius:10px;background:linear-gradient(#69727c,#3b4148);display:flex;align-items:center;justify-content:center`;
  const still = prefersStill();
  const st = { key: o.key, m, overlay, sheet, preview, saving: false, error: null, sure: false, walk: !still, raf: 0, t0: 0, asking: null,
               esc: (e) => { if (e.key === "Escape") leave(); } };
  // Left without a choice (a tap beside it, Esc, ✕): changed, it asks first, as the 3D editor does; else it closes.
  function leave(){
    if (holdUnsaved(() => !why && m.changed(), (go) => { st.asking = go; foot(); }, closeFigureCard)) return;
    closeFigureCard();
  }
  _open = st;

  // The figure as it will be: walking on the spot while Walk is on (one whole turn every WALK_TURN_MS), standing and
  // breathing while it is off. A screen that asks for less motion shows it still.
  const show = () => { preview.show((T) => F.buildFigure(T, m.params, { quality: "high" })); pace(); };
  const step = (now) => {
    st.raf = 0;
    if (_open !== st || still || m.params.style !== "lifelike") return;
    if (!st.t0) st.t0 = now;
    const s = (now - st.t0) / 1000;
    preview.tick((g) => (st.walk ? F.poseFigure(g, 2 * Math.PI * s * 1000 / WALK_TURN_MS, 1) : F.poseFigure(g, 0, 0, s * 1.7)));
    st.raf = requestAnimationFrame(step);
  };
  function pace(){
    const on = !still && m.params.style === "lifelike" && typeof requestAnimationFrame === "function";
    if (on && !st.raf) st.raf = requestAnimationFrame(step);
    if (!on) preview.tick((g) => F.poseFigure(g, 0, 0));
  }

  const body = el("div", {});
  sheet.appendChild(body);
  const setting = (key) => F.FIGURE.params.find(s => s.key === key);
  const wordOf = (key) => (c) => (WORDS[key] && WORDS[key][c] ? WORDS[key][c]() : c);
  function draw(){
    const style = setting("style"), locked = !!why || st.saving;
    const kids = [
      el("div", { style: C.head },
        el("div", {}, el("div", { style: C.title }, t("{name}'s figure", { name: o.name })),
          ...(o.lines || []).slice(0, 2).map(l => el("div", { style: C.muted }, l))),
        el("button", { style: C.close, title: t("Close"), "aria-label": t("Close"), onclick: () => leave() }, "✕")),
    ];
    if (!m.had) kids.push(el("div", { style: C.muted }, t("No figure yet: this is a new one. Save keeps it.")));
    // Simple or Lifelike: two buttons, the one picked pressed.
    if (style) {
      kids.push(el("div", { style: C.row, role: "group", "aria-label": style.label },
        ...style.choices.map(c => el("button", { style: m.params.style === c ? C.primary : C.btn, "aria-pressed": String(m.params.style === c),
          onclick: () => { m.set("style", c); show(); draw(); } }, wordOf("style")(c)))));
    }
    const grid = el("div", { class: "ctl", style: "display:grid;grid-template-columns:118px minmax(0,1fr) 54px;gap:6px 8px;align-items:center" });
    for (const part of m.rows()) {
      grid.append(el("div", { style: `${C.h};grid-column:1 / -1;margin:8px 0 0` }, part.title));
      for (const it of part.items) {
        if (it.colour) grid.append(...PE.colourControl(it.key, COLOUR[it.key] ? COLOUR[it.key]() : (F.FIGURE.colorNames[it.key] || it.key), m.params.colors[it.key],
          (v) => { m.set(`colors.${it.key}`, v); show(); foot(); }));
        else grid.append(...PE.control(setting(it.key), m.params[it.key], (v) => { m.set(it.key, v); show(); foot(); }, wordOf(it.key)));
      }
    }
    const walkBtn = m.params.style === "lifelike" && !still
      ? el("button", { style: C.btn, onclick: () => { st.walk = !st.walk; st.t0 = 0; pace(); draw(); } }, st.walk ? t("Stand") : t("Walk")) : null;
    kids.push(el("div", { style: `display:grid;grid-template-columns:${desktop ? `minmax(0,1fr) ${PW}px` : "1fr"};gap:14px;align-items:start` },
      grid, el("div", { style: "display:flex;flex-direction:column;align-items:center;gap:8px" + (desktop ? "" : ";order:-1") }, preview.el, walkBtn)));
    kids.push(el("div", { style: `${C.muted};margin-top:10px` },
      t("A figure is never a likeness. What places them in the house (their phone or tag) is picked in Furnish → People & devices.")));
    kids.push(footEl);
    body.replaceChildren(...kids.filter(Boolean));
    for (const tag of ["input", "select"]) for (const n of grid.querySelectorAll(tag)) n.disabled = locked;
    foot();
  }
  // Save, Cancel and Remove, and what stands in their way: kept in sight at the card's foot however long the card is.
  const footEl = el("div", { style: "position:sticky;bottom:-18px;padding:2px 0 14px;background:linear-gradient(180deg,rgba(11,23,16,0),#0b1710 30%)" });
  function foot(){
    const kids = [];
    if (st.asking && !st.saving) {
      // Not saved yet: the same three answers as the 3D editor's (unsaved_work.js).
      kids.push(el("div", { style: C.warn, role: "alert" }, t("Your changes to this figure are not saved yet.")));
      if (st.error) kids.push(el("div", { style: C.warn }, st.error));
      const row = el("div", { style: `${C.row};justify-content:flex-end;margin-top:12px` });
      for (const c of unsavedChoices({
        save: () => send(m.entry(), t("Saved {name}'s figure", { name: o.name })),
        discard: () => { const go = st.asking; st.asking = null; go(); },
        keep: () => { st.asking = null; foot(); },
      })) row.append(el("button", { style: c.key === "save" ? C.primary : C.btn, title: c.title, "data-unsaved": c.key, onclick: c.act }, c.text));
      kids.push(row);
      footEl.replaceChildren(...kids);
      return;
    }
    if (why) kids.push(el("div", { style: C.warn }, why));
    if (st.error) kids.push(el("div", { style: C.warn, role: "alert" }, st.error));
    const save = el("button", { style: C.primary, onclick: () => send(m.entry(), t("Saved {name}'s figure", { name: o.name })) }, st.saving ? t("Saving…") : t("Save"));
    save.disabled = !!why || st.saving || !m.dirty();
    if (save.disabled) save.style.opacity = "0.5";
    const row = el("div", { style: `${C.row};justify-content:flex-end;margin-top:12px` });
    if (m.had && !why) {
      // Remove asks once more on the same button: nothing else to read first.
      const rm = el("button", { style: `${C.btn};margin-right:auto`, onclick: () => { if (!st.sure) { st.sure = true; foot(); } else send(null, t("Removed {name}'s figure", { name: o.name })); } },
        st.sure ? t("Press again to remove it") : t("Remove figure"));
      rm.disabled = st.saving;
      row.append(rm);
    }
    row.append(el("button", { style: C.btn, onclick: () => closeFigureCard() }, t("Cancel")), save);
    kids.push(row);
    footEl.replaceChildren(...kids);
  }
  async function send(entry, done){
    if (st.saving || why) return;
    st.saving = true; st.error = null;
    foot();
    try {
      const r = await o.hass.callWS({ type: "padspan_ha/house3d_edit", figures: { [o.key]: entry } });
      if (_open === st) closeFigureCard();
      try { if (typeof o.saved === "function") o.saved(r && r.data); } catch (_) { /* the view's */ }
      toast(done, false);
    } catch (e) {
      st.saving = false;
      st.error = t("Not saved: {why}", { why: (e && e.message) || t("Home Assistant did not answer") });
      st.sure = false;
      if (_open === st) foot();
    }
  }

  (document.body || document.documentElement).appendChild(overlay);
  if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("keydown", st.esc);
  draw();
  show();
  return st;
}
