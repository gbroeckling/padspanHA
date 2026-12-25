// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A person's figure card (views/figure_card.js), RUN: the card without a page
// (figureCardMachine) and the card itself over a fake Home Assistant.
//
//   machine   someone with no figure gets a new, lifelike one (a change by
//             itself); a figure saved before the lifelike body stays simple
//             and unchanged; the body picked decides what there is to set
//             (no clothes on a simple one); what Save writes is the builders'
//             own clamp, a photo's figure still a photo's
//   card      their name and where they are; Save greyed until something
//             changed; a choice, then Save: one house3d_edit with that one
//             person's figure, the answer handed to the view, the card gone,
//             a word said
//   remove    asked once more on the same button; then the figure is removed
//   locked    the sample house, or a file from a newer PadSpan: its reason,
//             nothing to save or remove
//   refused   Home Assistant's own words, the card and the changes kept
//   cancel    Cancel and Escape send nothing
//   unsaved   changed, a tap beside the card, Escape or ✕ asks first, the 3D
//             editor's three answers (unsaved_work.js): Keep editing keeps
//             the card and the changes, Discard closes it, Save saves; with
//             nothing changed they close it at once
//   german    its words in German
//
// usage: figure_card.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: figure_card.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; Object.assign(this, o || {}); } };
globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String((e && e.stack) || e).slice(0, 700)); } };

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const F = await import(pathToFileURL(join(WWW, "views", "live_aboard_furniture.js")).href);
const FC = await import(pathToFileURL(join(WWW, "views", "figure_card.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-figure-card");
const btn = (label) => all(sheet(), "button").find(b => b.textContent === label);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); };
const pick = async (sel, v) => { sel.value = v; for (const f of (sel._listeners.change || []).slice()) await f({ target: sel }); await tick(); };
const clone = (v) => JSON.parse(JSON.stringify(v));

// A figure as a house saved it before 2026-12-12: no style, no clothes, no shoes.
const OLD = { params: { height_m: 1.8, build: "medium", hair: "short", glasses: true, hat: false,
                        colors: { hair: "#3a2a1a", skin: "#c8956d", top: "#224466", bottom: "#333333" } }, origin: "build" };
const LIFE = { params: { ...clone(OLD.params), style: "lifelike", top: "jacket", bottom: "trousers", beard: true }, origin: "photo" };
function open(figure, extra = {}){
  const sent = [], got = [], said = [];
  let refuse = null;
  const hass = { callWS: async (msg) => { sent.push(clone(msg)); if (refuse) throw refuse; return { data: { figures: { ...msg.figures } }, counts: {} }; } };
  FC.openFigureCard({ hass, F, key: "person.alex", name: "Alex", lines: ["In Kitchen", "Home since 10:30"], figure, problem: null,
    saved: (d) => got.push(d), toast: (m, bad) => said.push([m, !!bad]), ...extra });
  return { sent, got, said, refuse: (e) => { refuse = e; } };
}
const keysOf = (rows) => rows.flatMap(r => r.items.map(i => (i.colour ? "colour:" : "") + i.key));

await tryCase("machine", async () => {
  const fresh = FC.figureCardMachine(F, null);
  check("machine", !fresh.had && fresh.dirty() && fresh.params.style === "lifelike" && fresh.entry().origin === "build"
    && fresh.params.top === "long" && fresh.params.colors.shoes === F.FIGURE.colors.shoes, fresh.params);
  const old = FC.figureCardMachine(F, clone(OLD));
  check("machine", old.had && !old.dirty() && old.params.style === "simple" && old.params.height_m === 1.8 && old.params.glasses === true, old.params);
  // A simple figure has a body, hair and extras; no clothes to pick, no beard, no shoes.
  const simple = keysOf(old.rows());
  check("machine", simple.join() === "height_m,build,colour:skin,hair,colour:hair,colour:top,colour:bottom,glasses,hat", simple);
  old.set("style", "lifelike");
  const life = keysOf(old.rows());
  check("machine", old.dirty() && life.join() === "height_m,build,colour:skin,colour:eyes,hair,colour:hair,beard,top,colour:top,bottom,colour:bottom,colour:shoes,glasses,hat"
    && old.rows().map(r => r.title).join() === "Body and skin,Hair,Clothes,Extras", { life, titles: old.rows().map(r => r.title) });
  // Every setting and colour the builders have is on the card: nothing of FIGURE is left under "More".
  check("machine", !old.rows().some(r => r.title === "More"), old.rows().map(r => r.title));
  old.set("top", "hoodie"); old.set("colors.shoes", "#ff0000"); old.set("height_m", 9); old.set("bottom", "kilt");
  const e = old.entry();
  check("machine", e.origin === "build" && e.params.top === "hoodie" && e.params.colors.shoes === "#ff0000" && e.params.height_m === 2.1
    && e.params.bottom === "trousers" && JSON.stringify(Object.keys(e.params).sort()) === JSON.stringify([...F.FIGURE.params.map(s => s.key), "colors"].sort()), e);
  old.set("style", "simple"); old.set("top", "long"); old.set("colors.shoes", F.FIGURE.colors.shoes); old.set("height_m", 1.8);
  check("machine", !old.dirty(), old.params);                  // back as it was: nothing to save
  check("machine", FC.figureCardMachine(F, clone(LIFE)).entry().origin === "photo");
});

await tryCase("card", async () => {
  const h = open(clone(LIFE));
  const s = sheet(), text = s.textContent;
  check("card", !!s && s.getAttribute("role") === "dialog" && text.includes("Alex's figure") && text.includes("In Kitchen") && text.includes("Home since 10:30")
    && ["Simple", "Lifelike", "Body and skin", "Hair", "Clothes", "Extras", "Top style", "Shoe colour", "Remove figure", "Cancel", "Save"].every(w => text.includes(w))
    && !text.includes("No figure yet"), text);
  check("card", btn("Save").disabled === true && btn("Lifelike").getAttribute("aria-pressed") === "true" && btn("Simple").getAttribute("aria-pressed") === "false");
  const sels = all(s, "select");
  check("card", sels.map(x => x.value).join() === "medium,short,jacket,trousers", sels.map(x => x.value));
  // Each choice in its own word.
  check("card", all(sels[2], "option").map(o => o.textContent).join() === "T-shirt,Long sleeves,Hoodie,Jacket", all(sels[2], "option").map(o => o.textContent));
  await pick(sels[2], "hoodie");
  check("card", btn("Save").disabled === false && FC.figureCardState().dirty && FC.figureCardState().params.top === "hoodie");
  await press(btn("Save"));
  const m = h.sent[0];
  check("card", h.sent.length === 1 && m.type === "padspan_ha/house3d_edit" && JSON.stringify(Object.keys(m)) === JSON.stringify(["type", "figures"])
    && JSON.stringify(Object.keys(m.figures)) === JSON.stringify(["person.alex"]) && m.figures["person.alex"].origin === "photo"
    && m.figures["person.alex"].params.top === "hoodie" && m.figures["person.alex"].params.style === "lifelike" && m.figures["person.alex"].params.beard === true, m);
  check("card", h.got.length === 1 && h.got[0].figures["person.alex"].params.top === "hoodie" && !sheet() && FC.figureCardState() === null
    && h.said.length === 1 && h.said[0][0] === "Saved Alex's figure" && h.said[0][1] === false, { got: h.got, said: h.said });
  // Someone with no figure: a new one, said so, Save there at once and nothing to remove.
  const n = open(null);
  check("card", sheet().textContent.includes("No figure yet") && btn("Save").disabled === false && !btn("Remove figure"));
  // Simple picked: the clothes go from the card.
  await press(btn("Simple"));
  check("card", !sheet().textContent.includes("Top style") && !sheet().textContent.includes("Shoe colour") && sheet().textContent.includes("Top colour")
    && btn("Simple").getAttribute("aria-pressed") === "true");
  await press(btn("Save"));
  check("card", n.sent.length === 1 && n.sent[0].figures["person.alex"].params.style === "simple" && n.sent[0].figures["person.alex"].origin === "build", n.sent);
});

await tryCase("remove", async () => {
  const h = open(clone(OLD));
  await press(btn("Remove figure"));
  check("remove", h.sent.length === 0 && !!btn("Press again to remove it") && !btn("Remove figure"));
  await press(btn("Press again to remove it"));
  check("remove", h.sent.length === 1 && h.sent[0].figures["person.alex"] === null && !sheet() && h.said[0][0] === "Removed Alex's figure" && h.got.length === 1, h.sent);
});

await tryCase("locked", async () => {
  for (const [problem, word] of [["house3d_sample", "sample house"], ["house3d_newer", "newer PadSpan"], ["read_failed", "couldn't be read"]]) {
    const h = open(clone(LIFE), { problem });
    const s = sheet();
    check("locked", s.textContent.includes(word) && btn("Save").disabled === true && !btn("Remove figure")
      && all(s, "select").every(x => x.disabled === true), { problem, text: s.textContent.slice(-300) });
    await press(btn("Save"));
    check("locked", h.sent.length === 0, problem);
    FC.closeFigureCard();
  }
});

await tryCase("refused", async () => {
  const h = open(clone(LIFE));
  h.refuse(Object.assign(new Error("Live Aboard (experimental) needs PadSpan Pro."), { code: "house3d_off" }));
  await pick(all(sheet(), "select")[3], "skirt");
  await press(btn("Save"));
  check("refused", h.sent.length === 1 && !!sheet() && sheet().textContent.includes("Not saved: Live Aboard (experimental) needs PadSpan Pro.")
    && FC.figureCardState().params.bottom === "skirt" && FC.figureCardState().saving === false && btn("Save").disabled === false
    && h.got.length === 0 && h.said.length === 0, { text: sheet() && sheet().textContent.slice(-300), said: h.said });
  FC.closeFigureCard();
});

await tryCase("cancel", async () => {
  const h = open(clone(LIFE));
  await pick(all(sheet(), "select")[2], "tee");
  await press(btn("Cancel"));
  check("cancel", !sheet() && h.sent.length === 0 && h.got.length === 0);
  // Opening one closes another: never two.
  open(clone(LIFE)); open(clone(OLD));
  check("cancel", all(document.body, "div").filter(d => d.className === "ps-figure-card").length === 1);
  FC.closeFigureCard();
  check("cancel", !sheet());
});

await tryCase("unsaved", async () => {
  // Escape is the window's keydown (figure_card.js st.esc), a tap beside the card the overlay's click on itself.
  const keys = [];
  const realAdd = globalThis.addEventListener, realRemove = globalThis.removeEventListener;
  globalThis.addEventListener = (type, f) => { if (type === "keydown") keys.push(f); };
  globalThis.removeEventListener = (type, f) => { const i = keys.indexOf(f); if (i >= 0) keys.splice(i, 1); };
  const beside = async () => { const o = sheet().parentNode; for (const f of (o._listeners.click || []).slice()) await f({ target: o }); await tick(); };
  const escape = async () => { for (const f of keys.slice()) await f({ key: "Escape" }); await tick(); };
  try {
    // Nothing changed: a tap beside it closes it at once, as before.
    open(clone(LIFE));
    await beside();
    check("unsaved", !sheet(), "unchanged: closed by a tap beside it");
    // Changed: a tap beside it asks the three things; Keep editing keeps the card and the change.
    const h = open(clone(LIFE));
    await pick(all(sheet(), "select")[2], "hoodie");
    await beside();
    const asked = { open: !!sheet(), text: sheet() && sheet().textContent, state: FC.figureCardState(),
                    answers: all(sheet(), "button").filter(b => b.getAttribute("data-unsaved")).map(b => b.textContent) };
    check("unsaved", asked.open && asked.state.asking && asked.text.includes("Your changes to this figure are not saved yet.")
      && asked.answers.join() === "Save,Discard,Keep editing" && h.sent.length === 0, asked);
    await press(btn("Keep editing"));
    check("unsaved", !!sheet() && !FC.figureCardState().asking && FC.figureCardState().params.top === "hoodie" && h.sent.length === 0, FC.figureCardState());
    // Escape asks the same; Discard closes it and sends nothing.
    await escape();
    check("unsaved", !!sheet() && FC.figureCardState().asking, "Escape asks");
    await press(btn("Discard"));
    check("unsaved", !sheet() && h.sent.length === 0 && h.got.length === 0, h.sent);
    // ✕ asks too; Save saves that one figure and closes the card.
    const s2 = open(clone(LIFE));
    await pick(all(sheet(), "select")[3], "skirt");
    await press(all(sheet(), "button").find(b => b.getAttribute("aria-label") === "Close"));
    check("unsaved", !!sheet() && FC.figureCardState().asking, "✕ asks");
    await press(btn("Save"));
    check("unsaved", !sheet() && s2.sent.length === 1 && s2.sent[0].figures["person.alex"].params.bottom === "skirt" && s2.said[0][0] === "Saved Alex's figure", s2.sent);
  } finally {
    globalThis.addEventListener = realAdd; globalThis.removeEventListener = realRemove;
    FC.closeFigureCard();
  }
});

await tryCase("german", async () => {
  await I.useLanguage({ language: "de" }, ["aboard2", "furniture"]);
  open(clone(LIFE));
  const text = sheet().textContent;
  check("german", ["Figur von Alex", "Lebensecht", "Einfach", "Kleidung", "Speichern", "Abbrechen", "Jacke", "Schuhfarbe"].every(w => text.includes(w))
    && !["Clothes", "Lifelike", "Shoe colour", "Top style"].some(w => text.includes(w)), text);
  FC.closeFigureCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "furniture"]);
});

console.log(JSON.stringify({ cases, failures }));
