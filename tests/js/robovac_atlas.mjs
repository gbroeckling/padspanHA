// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The robot vacuum's card on the Atlas (views/robovac_atlas.js), RUN against
// the contract's fixture answers (tests/fixtures/robot/atlas_*.json, the same
// files the backend's own test builds from its handlers): hidden until the
// robot can be read, Full house first and the named presets after, a start
// always asked first and nothing sent on Cancel, Pause and Dock asking
// nothing, a room location run with Dock alone, every refusal worded, a wall
// with nowhere to go, its place over Live Aboard's bar and a wall's scene row,
// one element across renders, the reads stopping, and its words in German.
//
// usage: robovac_atlas.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, timerQueue } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_atlas.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String(e && e.stack || e)); } };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const RA = await import(pathToFileURL(join(WWW, "views", "robovac_atlas.js")).href);
const ED = await import(pathToFileURL(join(WWW, "views", "editions.js")).href);
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const DOCKED = FIX("atlas_docked"), CLEANING = FIX("atlas_cleaning"), RUN = FIX("atlas_location_run"), HIDDEN = FIX("atlas_hidden");
const CODES = FIX("atlas_errors").codes;
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 4; i++) await tick(); };
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const buttons = (el) => all(el).filter(n => n.localName === "button");
const words = (el) => buttons(el).map(b => b.textContent);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await settle(); };
const pending = () => timerQueue.filter(Boolean);

/** A card with a scripted backend. answers: what each read gives, in turn (the last one repeats); an Error throws. */
function make({ answers = [DOCKED], acted = null, ask = true, more = {} } = {}) {
  const log = { reads: 0, acts: [], counts: [], toasts: [], asks: [], redraws: 0 };
  const card = RA.createRobotCard({
    read: async () => { const a = answers[Math.min(log.reads, answers.length - 1)]; log.reads += 1; if (a instanceof Error) throw a; return JSON.parse(JSON.stringify(a)); },
    act: async (d) => { log.acts.push(d); if (acted instanceof Error) throw acted; return acted ? JSON.parse(JSON.stringify(acted)) : { ok: true, ...JSON.parse(JSON.stringify(answers[answers.length - 1])) }; },
    count: (w) => log.counts.push(w),
    toast: (m, bad) => log.toasts.push([m, !!bad]),
    redraw: () => { log.redraws += 1; },
    ...more,
  });
  const opts = (more = {}) => ({ on: true, wall: false, look: "flat", foot: 0,
    ask: async (q, yes) => { log.asks.push([q, yes]); return typeof ask === "function" ? ask(q) : ask; }, ...more });
  return { card, log, opts };
}
const reset = () => { timerQueue.length = 0; document.hidden = false; };

await tryCase("hidden", async () => {
  reset();
  // Not ticked: nothing at all, never read.
  let m = make();
  const off = m.card.node(m.opts({ on: false }));
  check("hidden", off === null && m.log.reads === 0 && pending().length === 0, { off, reads: m.log.reads });
  // Before the first answer: nothing yet; the answer in, the host is told to draw again.
  const first = m.card.node(m.opts());
  await settle();
  const after = m.card.node(m.opts());
  check("hidden", first === null && after !== null && m.log.redraws === 1 && m.log.reads === 1, { first: !!first, after: !!after, redraws: m.log.redraws });
  m.card.stop();
  // The backend says it cannot be shown (no robot, unreadable, not ready): nothing, and no words.
  for (const a of [HIDDEN, { shown: false, why: "no_robot" }, { shown: false, why: "not_ready" }]) {
    reset(); m = make({ answers: [a] });
    m.card.node(m.opts()); await settle();
    check("hidden", m.card.node(m.opts()) === null && m.log.toasts.length === 0, a);
    m.card.stop();
  }
  // A failed read hides a card that was shown.
  reset(); m = make({ answers: [DOCKED, new Error("gone")] });
  m.card.node(m.opts()); await settle();
  const was = m.card.node(m.opts());
  const t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  check("hidden", !!was && m.card.node(m.opts()) === null && was.style.display === "none" && m.log.redraws === 2, { redraws: m.log.redraws });
  m.card.stop();
});

await tryCase("docked-presets", async () => {
  reset();
  const m = make();
  m.card.node(m.opts()); await settle();
  const el = m.card.node(m.opts());
  const w = words(el);
  // Full house, then every room (2026-12-03), then the groups.
  check("docked-presets", JSON.stringify(w) === JSON.stringify(["Full house", "Closet", "Hall", "Kitchen", "Pantry", "Kitchen + hall"]), w);
  check("docked-presets", el.textContent.includes("Robovac") && el.textContent.includes("Docked · battery 100 % (charging)"), el.textContent);
  // Full house first and set apart by an accent outline, never filled (only a picked room is: review 2026-12-04); the
  // named one plain; every button a finger's size.
  const full = buttons(el)[0], named = buttons(el).find(b => b.textContent === "Kitchen + hall");
  check("docked-presets", full.style.getPropertyValue("background") !== "#2d6a4f" && full.style.getPropertyValue("border") === "2px solid #52b788"
    && named.style.getPropertyValue("background") !== "#2d6a4f"
    && buttons(el).every(b => b.style.getPropertyValue("min-height") === "44px"), [full.style.cssText, named.style.cssText]);
  // Named presets only while the robot can clean rooms from here.
  reset();
  const m2 = make({ answers: [{ ...DOCKED, can: { ...DOCKED.can, rooms: false } }] });
  m2.card.node(m2.opts()); await settle();
  check("docked-presets", JSON.stringify(words(m2.card.node(m2.opts()))) === JSON.stringify(["Full house"]), words(m2.card.node(m2.opts())));
  m.card.stop(); m2.card.stop();
});

await tryCase("confirm-start", async () => {
  reset();
  const m = make({ ask: true });
  m.card.node(m.opts()); await settle();
  let el = m.card.node(m.opts());
  // A group starts on its press, asking nothing (the owner, 2026-12-04: "Keep it on Full house only"); its press is the
  // screen's confirm.
  await press(buttons(el).find(b => b.textContent === "Kitchen + hall"));
  check("confirm-start", m.log.asks.length === 0
    && JSON.stringify(m.log.acts) === JSON.stringify([{ action: "preset", preset_id: "p_1a2b3c", confirm: true }])
    && JSON.stringify(m.log.toasts) === JSON.stringify([["Started: Kitchen + hall", false]]), m.log);
  el = m.card.node(m.opts());
  // Full house asks first.
  await press(buttons(el).find(b => b.textContent === "Full house"));
  check("confirm-start", JSON.stringify(m.log.asks) === JSON.stringify([["Start cleaning the whole house?", "Start"]]) && m.log.acts[1].preset_id === "full"
    && m.log.acts[1].confirm === true
    && m.log.toasts[1][0] === "Started: Full house" && m.log.counts.length === 0, m.log);
  // The answer to the start is the card's next look (robot_vacuum_clean answers a fresh Atlas read).
  reset();
  const m2 = make({ acted: { ok: true, ...CLEANING } });
  m2.card.node(m2.opts()); await settle();
  await press(buttons(m2.card.node(m2.opts()))[0]);
  check("confirm-start", JSON.stringify(words(m2.card.node(m2.opts()))) === JSON.stringify(["Pause", "Dock"]), words(m2.card.node(m2.opts())));
  m.card.stop(); m2.card.stop();
});

// A group through Home Assistant's own room cleaning, the first on a kind of robot (2026-12-01): refused
// areas_untested, asked once more, and sent again with the OK; answered No, nothing more is sent and no "Started".
await tryCase("areas-ok-once", async () => {
  for (const yes of [true, false]) {
    reset();
    const acts = [];
    const m = make({ ask: () => yes, more: {
      act: async (d) => {
        acts.push(d);
        if (!d.ok_areas) throw Object.assign(new Error("server words"), { code: "areas_untested" });
        return { ok: true, ...DOCKED };
      } } });
    m.card.node(m.opts()); await settle();
    await press(buttons(m.card.node(m.opts())).find(b => b.textContent === "Kitchen + hall"));
    const first = { action: "preset", preset_id: "p_1a2b3c", confirm: true };
    check("areas-ok-once", m.log.asks.length === 1 && m.log.asks[0][0] === RA.areasQuestion()
      && JSON.stringify(acts) === JSON.stringify(yes ? [first, { ...first, ok_areas: true }] : [first])
      && JSON.stringify(m.log.toasts) === JSON.stringify(yes ? [["Started: Kitchen + hall", false]] : []), { yes, acts, log: m.log });
    m.card.stop();
  }
});

await tryCase("confirm-cancel", async () => {
  reset();
  const m = make({ ask: false });
  m.card.node(m.opts()); await settle();
  const el = m.card.node(m.opts());
  // No to Full house: nothing sent, nothing else changes (rooms picked stay picked).
  await press(buttons(el).find(b => b.textContent === "Hall"));
  await press(buttons(m.card.node(m.opts()))[0]);
  await press(buttons(m.card.node(m.opts()))[0]);
  const after = m.card.node(m.opts());
  check("confirm-cancel", m.log.asks.length === 2 && m.log.acts.length === 0 && JSON.stringify(m.log.counts) === JSON.stringify(["cancelled", "cancelled"])
    && m.log.toasts.length === 0 && buttons(after).some(b => b.textContent === "✓ Hall") && words(after).includes("Go · 1 room"), [m.log, words(after)]);
  // A confirm that fails to open is a Cancel, never a start.
  reset();
  const m2 = make({ ask: () => { throw new Error("no box"); } });
  m2.card.node(m2.opts()); await settle();
  await press(buttons(m2.card.node(m2.opts()))[0]);
  check("confirm-cancel", m2.log.acts.length === 0 && JSON.stringify(m2.log.counts) === JSON.stringify(["cancelled"]), m2.log);
  m.card.stop(); m2.card.stop();
});

await tryCase("cleaning-pause-dock", async () => {
  reset();
  const m = make({ answers: [CLEANING] });
  m.card.node(m.opts()); await settle();
  const el = m.card.node(m.opts());
  check("cleaning-pause-dock", JSON.stringify(words(el)) === JSON.stringify(["Pause", "Dock"]) && el.textContent.includes("Cleaning · battery 81 %")
    && !el.textContent.includes("(charging)"), [words(el), el.textContent]);
  await press(buttons(el).find(b => b.textContent === "Pause"));
  await press(buttons(m.card.node(m.opts())).find(b => b.textContent === "Dock"));
  check("cleaning-pause-dock", m.log.asks.length === 0 && JSON.stringify(m.log.acts) === JSON.stringify([{ action: "pause" }, { action: "home" }])
    && m.log.toasts.length === 0, m.log);
  m.card.stop();
});

await tryCase("location-run", async () => {
  reset();
  const m = make({ answers: [RUN] });
  m.card.node(m.opts()); await settle();
  const el = m.card.node(m.opts());
  check("location-run", JSON.stringify(words(el)) === JSON.stringify(["Dock (ends the run)"]) && el.textContent.includes("A room location run is going")
    && el.textContent.includes("Moving · battery 74 %"), [words(el), el.textContent]);
  await press(buttons(el)[0]);
  check("location-run", m.log.asks.length === 0 && JSON.stringify(m.log.acts) === JSON.stringify([{ action: "home" }]), m.log);
  m.card.stop();
});

await tryCase("refused", async () => {
  // Exactly the codes robot_vacuum_clean can send, each in words; nothing else falls back to a code.
  const keys = Object.keys(RA.ATLAS_REFUSED).sort();
  check("refused", JSON.stringify(keys) === JSON.stringify([...CODES].sort()), { keys, CODES });
  for (const code of CODES) {
    reset();
    const err = Object.assign(new Error("server words"), { code });
    const m = make({ acted: err });
    m.card.node(m.opts()); await settle();
    await press(buttons(m.card.node(m.opts()))[0]);
    const said = m.log.toasts[0] || [];
    check("refused", said[1] === true && said[0] === RA.ATLAS_REFUSED[code]() && said[0] !== "server words" && said[0].length > 12, { code, said });
    // The card stays as it was and can be pressed again.
    check("refused", buttons(m.card.node(m.opts())).every(b => !b.disabled), code);
    m.card.stop();
  }
  // A code outside the set (it cannot happen while atlas_errors.json holds): the host's words for it (ui_error.js
  // errorText), and the server's own sentence where the host has none.
  reset();
  const m = make({ acted: Object.assign(new Error("Something new"), { code: "brand_new" }) });
  m.card.node(m.opts()); await settle();
  await press(buttons(m.card.node(m.opts()))[0]);
  check("refused", m.log.toasts[0] && m.log.toasts[0][0] === "Something new" && m.log.toasts[0][1] === true, m.log.toasts);
  m.card.stop();
  reset();
  const said = [];
  const h = RA.createRobotCard({ read: async () => JSON.parse(JSON.stringify(DOCKED)), act: async () => { throw { code: 3 }; },
    toast: (t2, bad) => said.push([t2, bad]), errorText: (e) => `plain ${e.code}`, redraw: () => {} });
  h.node({ on: true, ask: async () => true }); await settle();
  await press(buttons(h.node({ on: true, ask: async () => true }))[0]);
  check("refused", JSON.stringify(said) === JSON.stringify([["plain 3", true]]), said);
  h.stop();
});

await tryCase("wall", async () => {
  reset();
  const m = make();
  m.card.node(m.opts({ wall: true })); await settle();
  const el = m.card.node(m.opts({ wall: true }));
  const nodes = all(el);
  // No link, no field, nothing that leads off the wall: buttons only, each acting through the host.
  check("wall", nodes.every(n => !["a", "input", "select", "textarea", "iframe"].includes(n.localName)) && !nodes.some(n => n.attributes && n.attributes.href)
    && el.style.getPropertyValue("zoom") === "var(--wall-ctl,var(--wall-ui,1))", { tags: [...new Set(nodes.map(n => n.localName))], zoom: el.style.getPropertyValue("zoom") });
  // Off a wall, no wall scale.
  const flat = m.card.node(m.opts({ wall: false }));
  check("wall", flat.style.getPropertyValue("zoom") === "", flat.style.cssText);
  m.card.stop();
});

await tryCase("3d", async () => {
  reset();
  const m = make();
  m.card.node(m.opts({ look: "3d", foot: 64 })); await settle();
  const el = m.card.node(m.opts({ look: "3d", foot: 64 }));
  check("3d", el.style.getPropertyValue("bottom") === "76px" && el.style.getPropertyValue("right") === "12px" && el.style.getPropertyValue("z-index") === "4"
    && el.style.getPropertyValue("position") === "absolute" && el.getAttribute("data-look") === "3d", el.style.cssText);
  // Back to the flat look: down to the corner.
  const flat = m.card.node(m.opts({ look: "flat", foot: 0 }));
  check("3d", flat === el && el.style.getPropertyValue("bottom") === "12px" && el.getAttribute("data-look") === "flat", el.style.cssText);
  m.card.stop();
});

await tryCase("wall-foot", async () => {
  reset();
  const m = make();
  // The wall's scene row is laid out only after the card is built: foot is read again whenever the card is drawn.
  let row = 0;
  const foot = () => row;
  m.card.node(m.opts({ wall: true, foot })); await settle();
  const el = m.card.node(m.opts({ wall: true, foot }));
  const before = el.style.getPropertyValue("bottom");
  row = 58;
  m.card.node(m.opts({ wall: true, foot }));
  check("wall-foot", before === "12px" && el.style.getPropertyValue("bottom") === "70px" && el.style.getPropertyValue("z-index") === "4", [before, el.style.cssText]);
  // A foot that throws is no foot.
  m.card.node(m.opts({ wall: true, foot: () => { throw new Error("gone"); } }));
  check("wall-foot", el.style.getPropertyValue("bottom") === "12px", el.style.cssText);
  // The map's foot below the screen (a tall house at 100 %): pinned at the panel's bottom right, where ⛶ waits, and
  // back to the map's corner once its foot shows.
  let below = true;
  m.card.node(m.opts({ foot: 44, pin: () => below }));
  const pinned = [el.style.getPropertyValue("position"), el.style.getPropertyValue("right"), el.style.getPropertyValue("bottom")];
  below = false;
  m.card.node(m.opts({ foot: 44, pin: () => below }));
  const back = [el.style.getPropertyValue("position"), el.style.getPropertyValue("right")];
  check("wall-foot", JSON.stringify(pinned) === JSON.stringify(["fixed", "var(--lv-pin-r,12px)", "56px"])
    && JSON.stringify(back) === JSON.stringify(["absolute", "12px"]), { pinned, back });
  m.card.stop();
});

await tryCase("same-node", async () => {
  reset();
  const m = make({ answers: [DOCKED, CLEANING] });
  m.card.node(m.opts()); await settle();
  const a = m.card.node(m.opts()), b = m.card.node(m.opts({ look: "3d", foot: 64 }));
  const t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  const c = m.card.node(m.opts());
  // Its own redraw in place: the next answer's buttons in the same element, the host not asked again.
  check("same-node", a && a === b && b === c && JSON.stringify(words(c)) === JSON.stringify(["Pause", "Dock"]) && m.log.redraws === 1, { redraws: m.log.redraws, w: words(c) });
  m.card.stop();
});

await tryCase("poll-stops", async () => {
  reset();
  const m = make();
  m.card.node(m.opts()); await settle();
  // One read waiting, at the answer's poll_s; renders in between start no second one.
  m.card.node(m.opts()); m.card.node(m.opts());
  check("poll-stops", pending().length === 1 && pending()[0].ms === 5000 && m.log.reads === 1, pending().map(x => x.ms));
  // The page hidden: the robot is not read, and looked at again later.
  document.hidden = true;
  let t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  check("poll-stops", m.log.reads === 1 && pending().length === 1, { reads: m.log.reads, n: pending().length });
  document.hidden = false;
  t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  check("poll-stops", m.log.reads === 2, m.log.reads);
  // Unticked: the waiting read goes; nothing more is read.
  check("poll-stops", m.card.node(m.opts({ on: false })) === null && pending().length === 0, pending().length);
  // Ticked again: read at once. stop() (the page left): no more reads.
  m.card.node(m.opts()); await settle();
  check("poll-stops", m.log.reads === 3 && pending().length === 1, m.log.reads);
  m.card.stop();
  check("poll-stops", pending().length === 0, pending().length);
  // Three failed reads in a row: the reads slow to SLOW_MS; one that works brings poll_s back.
  reset();
  const e = new Error("down");
  const f = make({ answers: [e, e, e, DOCKED] });
  f.card.node(f.opts()); await settle();
  for (let i = 0; i < 2; i++) { t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle(); }
  const slow = pending()[0] && pending()[0].ms;
  t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  check("poll-stops", f.log.reads === 4 && slow === RA.SLOW_MS && pending()[0].ms === 5000, { reads: f.log.reads, slow, next: pending().map(x => x.ms) });
  f.card.stop();
  // A read still on its way when the line is unticked: its answer is nobody's, and ticking again reads afresh.
  reset();
  let release = null, reads = 0;
  const late = RA.createRobotCard({ read: () => { reads += 1; return reads === 1 ? new Promise(r => { release = r; }) : Promise.resolve(CLEANING); },
    act: async () => ({}), redraw: () => {} });
  late.node({ on: true, foot: 0 });
  late.node({ on: false });
  release(JSON.parse(JSON.stringify(DOCKED))); await settle();
  const off = late.node({ on: false });
  const back = late.node({ on: true, foot: 0 });
  await settle();
  const fresh = late.node({ on: true, foot: 0 });
  check("poll-stops", off === null && back === null && reads === 2 && fresh && JSON.stringify(words(fresh)) === JSON.stringify(["Pause", "Dock"]),
    { reads, back: !!back, w: fresh && words(fresh) });
  late.stop();
});

await tryCase("addon-on-sale-unlicensed", async () => {
  // The gate the host uses (lights_panel.js _robotCardHouse): with the add-on on sale, a free house without it has none.
  const no = ED.vacuumAllowed({ tier: "free", addons_licensed: [], addons_on_sale: ["vacuum"] });
  const yes = ED.vacuumAllowed({ tier: "free", addons_licensed: ["vacuum"], addons_on_sale: ["vacuum"] });
  const pro = ED.vacuumAllowed({ tier: "pro", addons_licensed: [], addons_on_sale: ["vacuum"] });
  check("addon-on-sale-unlicensed", no === false && yes === true && pro === true, { no, yes, pro });
});

// The fell-off alarm (the owner, 2026-12-11: "a flashing beacon fell off on last run"; by form: the Atlas's robot
// button): with the card on, the round button's ring and the card's line flash; "It's back on" is anyone's.
await tryCase("tag-off", async () => {
  reset();
  const ALARM = JSON.parse(JSON.stringify(DOCKED));
  ALARM.beacon = { on: true, reading: null, stuck: null, bypass: { on: false, next: false }, can_bypass: true, outing: false, tag_off: true };
  const m = make({ answers: [ALARM], more: { openCard: () => {}, admin: () => true } });
  m.card.node(m.opts()); await settle();
  const el = m.card.node(m.opts());
  const fab = buttons(el).find(b => b.getAttribute("data-robot-atlas") === "open-card");
  const line = all(el).find(n => n.getAttribute && n.getAttribute("data-robot-atlas") === "state");
  const css = all(el).find(n => n.localName === "style");
  check("tag-off", fab && fab.className === "padspan-tag-off-fab" && fab.getAttribute("aria-label").startsWith("Beacon fell off on last run")
    && line && line.className === "padspan-tag-off-line" && line.textContent.startsWith("Beacon fell off on last run")
    && css && css.textContent.includes("prefers-reduced-motion"), [fab && fab.className, line && line.textContent]);
  const back = buttons(el).find(b => b.textContent === "It's back on");
  await press(back);
  check("tag-off", m.log.acts.some(d => d.action === "beacon_tag_back"), m.log.acts);
  // Gone again: no flash, no style.
  const m2 = make({ answers: [DOCKED], more: { openCard: () => {}, admin: () => true } });
  m2.card.node(m2.opts()); await settle();
  const el2 = m2.card.node(m2.opts());
  check("tag-off", !all(el2).some(n => n.className === "padspan-tag-off-fab" || n.localName === "style"), words(el2));
});

// Settings and results (2026-11-29): an administrator off a wall opens the robot's own card, the one home of every other
// choice; anyone else, a wall, or a host without the card: no such button. The owner, 2026-11-30: a round button in the
// corner, below the card, there with the card unticked too (nothing read then) and while the robot does not answer.
await tryCase("open-card", async () => {
  reset();
  let opened = 0, admin = true;
  const m = make({ more: { openCard: () => { opened += 1; }, admin: () => admin } });
  m.card.node(m.opts()); await settle();
  let el = m.card.node(m.opts());
  const open = () => buttons(el).find(b => b.getAttribute("data-robot-atlas") === "open-card");
  check("open-card", open() && open().getAttribute("aria-label") === "Robovac: controls, map and settings"
    && buttons(el).indexOf(open()) === buttons(el).length - 1 && el.lastChild === open(), words(el));
  open().dispatchEvent(new Event("click"));
  check("open-card", opened === 1 && m.log.acts.length === 0, [opened, m.log.acts]);
  // Unticked, the button alone, and the robot not read.
  const readsBefore = m.log.reads;
  el = m.card.node(m.opts({ on: false, button: true })); await settle();
  check("open-card", !!el && !!open() && buttons(el).length === 1 && m.log.reads === readsBefore, [words(el), m.log.reads, readsBefore]);
  // The next refresh keeps the same button (never rebuilt under a finger; review 2026-11-30).
  const fab1 = open(); el = m.card.node(m.opts({ on: false, button: true }));
  check("open-card", open() === fab1, "rebuilt");
  // ...and keeps its holder a column (2026-11-30: an empty display dropped the flex and the button to the left).
  check("open-card", el.style.display === "flex", el.style.display);
  el = m.card.node(m.opts({ on: false, button: false }));
  check("open-card", el === null, el);
  // On a wall too (the owner, 2026-11-30: like the emergency button, which a wall shows).
  m.card.node(m.opts({ wall: true })); await settle();
  el = m.card.node(m.opts({ wall: true }));
  check("open-card", !!el && !!open(), words(el));
  admin = false;
  el = m.card.node(m.opts({ wall: false, foot: 1 }));
  check("open-card", !open(), words(el));
  const plain = make();
  plain.card.node(plain.opts()); await settle();
  el = plain.card.node(plain.opts());
  check("open-card", !open(), words(el));
  m.card.stop(); plain.card.stop();
});

await tryCase("german", async () => {
  reset();
  const en = Object.fromEntries(CODES.map(c => [c, RA.ATLAS_REFUSED[c]()]));
  const lang = await I.useLanguage({ language: "de" }, ["robot"]);
  check("german", lang === "de", lang);
  const m = make({ ask: false });
  m.card.node(m.opts()); await settle();
  const el = m.card.node(m.opts());
  check("german", JSON.stringify(words(el)) === JSON.stringify(["Ganzes Haus", "Closet", "Hall", "Kitchen", "Pantry", "Kitchen + hall"]) && el.textContent.includes("Saugroboter")
    && el.textContent.includes("In der Station · Akku 100 % (lädt)"), [words(el), el.textContent]);
  await press(buttons(el).find(b => b.textContent === "Ganzes Haus"));
  check("german", m.log.asks[0] && m.log.asks[0][0] === "Das ganze Haus reinigen?" && m.log.asks[0][1] === "Starten", m.log.asks);
  // Picked, then Go, in German; the rooms' count while it cleans.
  await press(buttons(m.card.node(m.opts())).find(b => b.textContent === "Kitchen"));
  await press(buttons(m.card.node(m.opts())).find(b => b.textContent === "Hall"));
  const goDe = buttons(m.card.node(m.opts())).find(b => b.getAttribute("data-robot-atlas") === "go");
  check("german", goDe && goDe.textContent === "Los · 2 Räume" && RA.goText(1) === "Los · 1 Raum"
    && RA.pickedText(["Kitchen", "Laundry", "Entry"]) === "Kitchen, Laundry und Entry" && RA.pickedText(["a", "b", "c", "d", "e"]) === "5 Räume"
    && RA.cleaningText({ rooms: 3 }) === "Saugt 3 Räume" && RA.PICKED_REFUSED.too_many_zones() !== "That is more rooms than the robovac cleans at once: pick fewer, then Go.",
    [goDe && goDe.textContent, RA.goText(1), RA.pickedText(["Kitchen", "Laundry", "Entry"]), RA.cleaningText({ rooms: 3 })]);
  const r = make({ answers: [RUN] });
  r.card.node(r.opts()); await settle();
  check("german", JSON.stringify(words(r.card.node(r.opts()))) === JSON.stringify(["Zur Station (beendet die Fahrt)"]), words(r.card.node(r.opts())));
  // Every refusal has its German words.
  const missing = CODES.filter(c => RA.ATLAS_REFUSED[c]() === en[c]);
  check("german", missing.length === 0, missing);
  m.card.stop(); r.card.stop();
  await I.useLanguage({ language: "en" }, ["robot"]);
});

await tryCase("progress", async () => {
  // How far the clean has got (the answer's progress, robot_progress.py; the owner, 2026-11-29), on the status line, the
  // same number as the icon's badge: only while it cleans or holds a clean paused, held to 0-99.
  reset();
  const state = async (a) => {
    const m = make({ answers: [a] });
    m.card.node(m.opts()); await settle();
    const el = m.card.node(m.opts());
    const line = all(el).find(n => n.getAttribute && n.getAttribute("data-robot-atlas") === "state");
    m.card.stop();
    return line ? line.textContent : null;
  };
  const P = (progress, st = {}) => ({ ...CLEANING, state: { ...CLEANING.state, ...st }, progress });
  const got = {
    plain: await state(CLEANING), robot: await state(P({ pct: 42, source: "robot", name: null })),
    named: await state(P({ pct: 42, source: "estimate", name: "Kitchen" })),
    paused: await state(P({ pct: 42, source: "estimate", name: "Kitchen" }, { status: "paused" })),
    high: await state(P({ pct: 120, source: "estimate" })), low: await state(P({ pct: -4, source: "estimate" })),
    docked: await state(P({ pct: 42, source: "robot" }, { status: "docked", charging: true })),
    home: await state(P({ pct: 42, source: "robot" }, { status: "returning" })),
    text: await state(P({ pct: "42", source: "robot" })), none: await state(P({})),
  };
  check("progress", got.plain === "Cleaning · battery 81 %" && got.robot === "Cleaning · 42 % · battery 81 %"
    && got.named === "Cleaning Kitchen · 42 % · battery 81 %" && got.paused === "Paused · 42 % · battery 81 %"
    && got.high === "Cleaning · 99 % · battery 81 %" && got.low === "Cleaning · 0 % · battery 81 %"
    && got.docked === "Docked · battery 81 % (charging)" && got.home === "Returning to its dock · battery 81 %"
    && got.text === "Cleaning · battery 81 %" && got.none === "Cleaning · battery 81 %", got);
  check("progress", RA.progressOf({ state: { status: "cleaning" }, progress: { pct: 41.5 } }).pct === 42 && RA.progressOf(DOCKED) === null);
  // In German.
  await I.useLanguage({ language: "de" }, ["robot"]);
  const de = await state(P({ pct: 42, source: "estimate", name: "Kitchen" }));
  check("progress", de === "Saugt Kitchen · 42 % · Akku 81 %", de);
  await I.useLanguage({ language: "en" }, ["robot"]);
});

// Every room the robot cleans from here, a button each (the owner, 2026-12-03: "Card lists every room itself"):
// after Full house, side by side in their own wrapping row, each started as a preset is, after the same confirm.
await tryCase("rooms", async () => {
  reset();
  const m = make({ ask: true });
  m.card.node(m.opts()); await settle();
  let el = m.card.node(m.opts());
  const row = all(el).find(n => n.getAttribute && n.getAttribute("data-robot-atlas") === "rooms");
  const inRow = row ? buttons(row).map(b => b.textContent) : null;
  check("rooms", JSON.stringify(inRow) === JSON.stringify(["Closet", "Hall", "Kitchen", "Pantry"])
    && row.style.getPropertyValue("flex-wrap") === "wrap"
    // Four lines at most, the rest scrolled inside the row (a house of many rooms never takes the card off the map).
    && row.style.getPropertyValue("max-height") === "194px" && row.style.getPropertyValue("overflow-y") === "auto"
    && buttons(row).every(b => b.style.getPropertyValue("min-height") === "44px" && b.style.getPropertyValue("flex") === "1 1 96px"
      && b.getAttribute("data-robot-atlas") === "preset-" + DOCKED.presets.find(p => p.name === b.textContent).id), { inRow, row: row && row.style.cssText });
  // The row sits after Full house and before the groups.
  const list = row && row.parentNode;
  const kids = list ? [...list.children] : [];
  check("rooms", kids.indexOf(row) === 1 && kids[0].textContent === "Full house" && kids[2].textContent === "Kitchen + hall", kids.map(k => k.textContent));
  // A room is picked, not started (2026-12-04): a single room goes through Go, as the one id it is.
  await press(buttons(row).find(b => b.textContent === "Kitchen"));
  await press(buttons(m.card.node(m.opts())).find(b => b.getAttribute("data-robot-atlas") === "go"));
  check("rooms", m.log.asks.length === 0
    && JSON.stringify(m.log.acts) === JSON.stringify([{ action: "preset", preset_id: "rooms", room_ids: ["room:s::1:Kitchen:Kitchen"], confirm: true }])
    && JSON.stringify(m.log.toasts) === JSON.stringify([["Started: Kitchen", false]]), m.log);
  m.card.stop();
  reset();
  // A room gone since: its own words, nothing started, the robot read again at once (its rooms as they are now), not
  // at the next poll; the gone room drops out of the pick.
  const g = make({ answers: [DOCKED, { ...DOCKED, presets: DOCKED.presets.filter(p => p.name !== "Pantry") }],
    acted: Object.assign(new Error("server words"), { code: "room_gone" }) });
  g.card.node(g.opts()); await settle();
  await press(buttons(g.card.node(g.opts())).find(b => b.textContent === "Pantry"));
  await press(buttons(g.card.node(g.opts())).find(b => b.textContent === "Hall"));
  await press(buttons(g.card.node(g.opts())).find(b => b.getAttribute("data-robot-atlas") === "go"));
  check("rooms", g.log.reads === 2 && !words(g.card.node(g.opts())).includes("Pantry")
    && JSON.stringify(words(g.card.node(g.opts()))) === JSON.stringify(["Full house", "Closet", "✓ Hall", "Kitchen", "Go · 1 room", "Kitchen + hall"]),
    { reads: g.log.reads, words: words(g.card.node(g.opts())) });
  check("rooms", JSON.stringify(g.log.toasts) === JSON.stringify([[RA.ATLAS_REFUSED.room_gone(), true]])
    && RA.ATLAS_REFUSED.room_gone() === "That room is no longer one of the robovac's rooms: the card shows its rooms as they are now.", g.log.toasts);
  g.card.stop();
  reset();
  const o = make({ acted: Object.assign(new Error("server words"), { code: "not_charging" }) });
  o.card.node(o.opts()); await settle();
  await press(buttons(o.card.node(o.opts())).find(b => b.textContent === "Pantry"));
  await press(buttons(o.card.node(o.opts())).find(b => b.getAttribute("data-robot-atlas") === "go"));
  // Refused: said, not read again, and the pick kept to try again.
  check("rooms", o.log.reads === 1 && o.log.acts.length === 1 && words(o.card.node(o.opts())).includes("✓ Pantry"), { reads: o.log.reads });
  o.card.stop();
  // Not now (cleaning), or no room may be pressed: no room row; a wall: the same row, scaled with the card.
  for (const a of [CLEANING, { ...DOCKED, can: { ...DOCKED.can, rooms: false } }]) {
    reset();
    const n = make({ answers: [a] });
    n.card.node(n.opts()); await settle();
    const e = n.card.node(n.opts());
    check("rooms", !all(e).some(x => x.getAttribute && x.getAttribute("data-robot-atlas") === "rooms"), words(e));
    n.card.stop();
  }
  reset();
  const w = make();
  w.card.node(w.opts({ wall: true })); await settle();
  el = w.card.node(w.opts({ wall: true }));
  const wrow = all(el).find(x => x.getAttribute && x.getAttribute("data-robot-atlas") === "rooms");
  check("rooms", !!wrow && wrow.style.getPropertyValue("max-height") === "194px"
    && el.style.getPropertyValue("zoom") === "var(--wall-ctl,var(--wall-ui,1))", el.style.cssText);
  w.card.stop();
});

// Pick, then Go (the owner, 2026-12-04: "choose multiple rooms and then hit go"; "Keep it on Full house only"): a tap
// picks a room or lets it go; Go, after the rooms' row, starts the rooms picked together, in the order picked, asking
// nothing; the pick lives on this screen only, across reads, until the clean starts or the card goes.
await tryCase("pick-go", async () => {
  reset();
  const SIX = { ...DOCKED, presets: [{ id: "full" }, ...["Bath", "Closet", "Entry", "Hall", "Kitchen", "Laundry"].map((n, i) =>
    ({ id: `room:s::${i + 1}:${n}:${n}`, name: n, rooms: 1, room: true })), DOCKED.presets[DOCKED.presets.length - 1]] };
  const id = (n) => SIX.presets.find(p => p.name === n).id;
  const answers = [SIX];
  const m = make({ answers });
  m.card.node(m.opts()); await settle();
  const el = () => m.card.node(m.opts());
  const row = () => all(el()).find(n => n.getAttribute && n.getAttribute("data-robot-atlas") === "rooms");
  const room = (n) => buttons(row()).find(b => b.textContent.replace(/^✓ /, "") === n);
  const goBtn = () => buttons(el()).find(b => b.getAttribute("data-robot-atlas") === "go");
  // Nothing picked: no Go.
  check("pick-go", !goBtn() && buttons(row()).every(b => b.getAttribute("aria-pressed") === "false"), words(el()));
  // A tap picks: filled with the accent and a ✓; Go after the row (not inside its scrolled part), with the count.
  await press(room("Kitchen"));
  const k = room("Kitchen");
  check("pick-go", k.textContent === "✓ Kitchen" && k.getAttribute("aria-pressed") === "true" && k.style.getPropertyValue("background") === "#2d6a4f"
    && k.style.getPropertyValue("border") === "2px solid #52b788"
    && room("Hall").style.getPropertyValue("background") !== "#2d6a4f" && m.log.acts.length === 0 && m.log.asks.length === 0, k.style.cssText);
  check("pick-go", !!goBtn() && goBtn().textContent === "Go · 1 room" && goBtn().parentNode === row().parentNode
    && [...row().parentNode.children].indexOf(goBtn()) === [...row().parentNode.children].indexOf(row()) + 1
    // Its own look (2026-12-12, GO_LOOK): a tall amber pill, never a picked room's green chip.
    && goBtn().style.getPropertyValue("min-height") === "52px" && goBtn().style.getPropertyValue("border-radius") === "999px"
    && goBtn().style.cssText === `${RA.GO_LOOK};width:100%;margin-top:4px` && !goBtn().style.cssText.includes("#2d6a4f"), [words(el()), goBtn() && goBtn().style.cssText]);
  // A second tap lets it go; Go goes with the last.
  await press(room("Kitchen"));
  check("pick-go", room("Kitchen").textContent === "Kitchen" && !goBtn(), words(el()));
  // Picked in this order: Laundry, Entry, Kitchen.
  for (const n of ["Laundry", "Entry", "Kitchen"]) await press(room(n));
  check("pick-go", goBtn().textContent === "Go · 3 rooms", goBtn() && goBtn().textContent);
  // A read every 5 s whose answer changed (the battery) draws the card again, a new rooms' row: the pick stays.
  const rowBefore = row();
  answers.push({ ...SIX, state: { ...SIX.state, battery: 99 } });
  let t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  check("pick-go", row() !== rowBefore && m.log.reads === 2 && el().textContent.includes("battery 99 %") && goBtn().textContent === "Go · 3 rooms"
    && ["Laundry", "Entry", "Kitchen"].every(n => room(n).textContent === "✓ " + n), words(el()));
  // Go: at once, no question, the ids in the order picked, one start; the pick cleared once it started.
  await press(goBtn());
  check("pick-go", m.log.asks.length === 0 && JSON.stringify(m.log.acts) === JSON.stringify([{ action: "preset", preset_id: "rooms",
    room_ids: [id("Laundry"), id("Entry"), id("Kitchen")], confirm: true }])
    && JSON.stringify(m.log.toasts) === JSON.stringify([["Started: Laundry, Entry and Kitchen", false]])
    && !goBtn() && buttons(row()).every(b => !b.textContent.startsWith("✓")), [m.log, words(el())]);
  // More than four: "5 rooms".
  for (const n of ["Bath", "Closet", "Entry", "Hall", "Kitchen"]) await press(room(n));
  await press(goBtn());
  check("pick-go", m.log.toasts[1] && m.log.toasts[1][0] === "Started: 5 rooms" && m.log.acts[1].room_ids.length === 5, m.log.toasts);
  // Full house: still one tap and its question.
  await press(buttons(el()).find(b => b.textContent === "Full house"));
  check("pick-go", JSON.stringify(m.log.asks) === JSON.stringify([["Start cleaning the whole house?", "Start"]]) && m.log.acts[2].preset_id === "full", m.log);
  m.card.stop();

  // A picked room the robot no longer offers drops out at the next read; Go's count follows.
  reset();
  const v = make({ answers: [SIX, { ...SIX, presets: SIX.presets.filter(p => p.name !== "Entry") }] });
  v.card.node(v.opts()); await settle();
  const vel = () => v.card.node(v.opts());
  const vroom = (n) => buttons(vel()).find(b => b.textContent.replace(/^✓ /, "") === n);
  await press(vroom("Entry")); await press(vroom("Hall"));
  t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle();
  const vgo = buttons(vel()).find(b => b.getAttribute("data-robot-atlas") === "go");
  check("pick-go", !vroom("Entry") && vgo && vgo.textContent === "Go · 1 room" && vroom("Hall").textContent === "✓ Hall", words(vel()));
  await press(vgo);
  check("pick-go", JSON.stringify(v.log.acts[0].room_ids) === JSON.stringify([id("Hall")]), v.log.acts);
  v.card.stop();

  // The card closed (unticked, or the page left): the pick is gone.
  for (const close of ["untick", "stop"]) {
    reset();
    const c = make({ answers: [SIX] });
    c.card.node(c.opts()); await settle();
    await press(buttons(c.card.node(c.opts())).find(b => b.textContent === "Hall"));
    if (close === "untick") c.card.node(c.opts({ on: false })); else c.card.stop();
    c.card.node(c.opts()); await settle();
    const cel = c.card.node(c.opts());
    check("pick-go", !buttons(cel).some(b => b.getAttribute("data-robot-atlas") === "go") && buttons(cel).some(b => b.textContent === "Hall"), [close, words(cel)]);
    c.card.stop();
  }

  // Refused for too many zones at once: words that say pick fewer (not the preset's administrator words); the pick
  // kept. The one-time OK for rooms through Home Assistant: asked, then sent again with the same rooms.
  reset();
  const z = make({ answers: [SIX], acted: Object.assign(new Error("server words"), { code: "too_many_zones" }) });
  z.card.node(z.opts()); await settle();
  await press(buttons(z.card.node(z.opts())).find(b => b.textContent === "Hall"));
  await press(buttons(z.card.node(z.opts())).find(b => b.getAttribute("data-robot-atlas") === "go"));
  check("pick-go", JSON.stringify(z.log.toasts) === JSON.stringify([["That is more rooms than the robovac cleans at once: pick fewer, then Go.", true]])
    && words(z.card.node(z.opts())).includes("✓ Hall"), z.log.toasts);
  z.card.stop();
  // Go's own words for the refusals whose preset words send the screen to an administrator.
  for (const [code, said] of [["no_zones", "One of the rooms picked is too small to clean from here: leave it out, then Go."],
    ["preset_stale", "One of the rooms picked is no longer on the robovac's map: pick the rooms again."],
    ["areas_untested", "PadSpan has not cleaned rooms through Home Assistant on a robovac of this kind yet: press Go again and confirm."]]) {
    reset();
    const r = make({ answers: [SIX], acted: Object.assign(new Error("server words"), { code }) });
    r.card.node(r.opts()); await settle();
    await press(buttons(r.card.node(r.opts())).find(b => b.textContent === "Hall"));
    await press(buttons(r.card.node(r.opts())).find(b => b.getAttribute("data-robot-atlas") === "go"));
    check("pick-go", JSON.stringify(r.log.toasts) === JSON.stringify([[said, true]]) && said !== RA.ATLAS_REFUSED[code](), [code, r.log.toasts]);
    r.card.stop();
  }
  reset();
  const acts = [];
  const a = make({ answers: [SIX], ask: true, more: { act: async (d) => {
    acts.push(d);
    if (!d.ok_areas) throw Object.assign(new Error("server words"), { code: "areas_untested" });
    return { ok: true, ...SIX };
  } } });
  a.card.node(a.opts()); await settle();
  await press(buttons(a.card.node(a.opts())).find(b => b.textContent === "Hall"));
  await press(buttons(a.card.node(a.opts())).find(b => b.textContent === "Bath"));
  await press(buttons(a.card.node(a.opts())).find(b => b.getAttribute("data-robot-atlas") === "go"));
  const first = { action: "preset", preset_id: "rooms", room_ids: [id("Hall"), id("Bath")], confirm: true };
  check("pick-go", a.log.asks.length === 1 && a.log.asks[0][0] === RA.areasQuestion(true)
    && a.log.asks[0][0] !== RA.areasQuestion() && a.log.asks[0][0].includes("the rooms picked")
    && JSON.stringify(acts) === JSON.stringify([first, { ...first, ok_areas: true }])
    && !words(a.card.node(a.opts())).some(w => w.startsWith("✓")), [acts, a.log]);
  a.card.stop();

  // A wall: the rooms' row keeps its height and inner scroll, Go after it, all scaled with the card.
  reset();
  const w = make({ answers: [SIX] });
  w.card.node(w.opts({ wall: true })); await settle();
  await press(buttons(w.card.node(w.opts({ wall: true }))).find(b => b.textContent === "Hall"));
  const wel = w.card.node(w.opts({ wall: true }));
  const wrow = all(wel).find(x => x.getAttribute && x.getAttribute("data-robot-atlas") === "rooms");
  const wgo = buttons(wel).find(b => b.getAttribute("data-robot-atlas") === "go");
  check("pick-go", wrow.style.getPropertyValue("max-height") === "194px" && wrow.style.getPropertyValue("overflow-y") === "auto"
    && wgo && !all(wrow).includes(wgo) && wel.style.getPropertyValue("zoom") === "var(--wall-ctl,var(--wall-ui,1))", wel.style.cssText);
  w.card.stop();

  // How far it has got, by the rooms started together.
  check("pick-go", RA.cleaningText(RA.progressOf({ state: { status: "cleaning" }, progress: { pct: 42, name: "Kitchen, Laundry", rooms: 2 } })) === "Cleaning Kitchen, Laundry"
    && RA.cleaningText(RA.progressOf({ state: { status: "cleaning" }, progress: { pct: 42, name: null, rooms: 3 } })) === "Cleaning 3 rooms"
    && RA.cleaningText(RA.progressOf({ state: { status: "cleaning" }, progress: { pct: 42, name: null } })) === null);
  reset();
  const pg = make({ answers: [{ ...CLEANING, progress: { pct: 42, source: "estimate", name: null, rooms: 3 } }] });
  pg.card.node(pg.opts()); await settle();
  const line = all(pg.card.node(pg.opts())).find(n => n.getAttribute && n.getAttribute("data-robot-atlas") === "state");
  check("pick-go", line && line.textContent === "Cleaning 3 rooms · 42 % · battery 81 %", line && line.textContent);
  pg.card.stop();
  // At most PICKED_MAX, the server's limit.
  let many = [];
  for (let i = 0; i < 45; i++) many = RA.togglePicked(many, "r" + i);
  check("pick-go", many.length === RA.PICKED_MAX && RA.PICKED_MAX === 40, many.length);
});

// Review 2026-12-04: a pick low in a long rooms' row keeps the row's scroll; a pick left alone for 5 minutes, or a robot
// seen cleaning, lets the pick go (a shared wall).
await tryCase("pick-keep", async () => {
  reset();
  const EIGHT = { ...DOCKED, presets: [{ id: "full" }, ...["Bedroom", "Bedroom Bath", "Bedroom Closet", "Entry", "Kitchen", "Laundry",
    "Living Room", "PowderRoom"].map((n, i) => ({ id: `room:s:Map%201:${i + 1}:${n}:${n}`, name: n, rooms: 1, room: true }))] };
  const m = make({ answers: [EIGHT] });
  m.card.node(m.opts({ wall: true })); await settle();
  const el = () => m.card.node(m.opts({ wall: true }));
  const row = () => all(el()).find(n => n.getAttribute && n.getAttribute("data-robot-atlas") === "rooms");
  const room = (n) => buttons(row()).find(b => b.textContent.replace(/^✓ /, "") === n);
  // As a browser does: an element no longer on the page answers 0 for its scroll (the shim's removeChild keeps parentNode).
  const onPage = (n) => { for (; n.parentNode; n = n.parentNode) if (!n.parentNode.children.includes(n)) return false; return true; };
  const real = (n) => { let v = 0; Object.defineProperty(n, "scrollTop", { configurable: true,
    get() { return onPage(this) ? v : 0; }, set(x) { v = Number(x) || 0; } }); return n; };
  // Scrolled down to the last line, PowderRoom picked: the new row is at the same place, the ✓ in view.
  real(row()).scrollTop = 40;
  const was = row();
  await press(room("PowderRoom"));
  check("pick-keep", row() !== was && row().scrollTop === 40 && room("PowderRoom").textContent === "✓ PowderRoom", { top: row().scrollTop });
  // Let go again, scrolled elsewhere: that place kept too.
  real(row()).scrollTop = 12;
  await press(room("PowderRoom"));
  check("pick-keep", row().scrollTop === 12 && room("PowderRoom").textContent === "PowderRoom", row().scrollTop);
  m.card.stop();

  // Five minutes without a tap on the rooms: let go at the next read; a tap starts the five minutes again.
  const realNow = Date.now;
  let now = 1_000_000;
  Date.now = () => now;
  try {
    reset();
    const i = make({ answers: [EIGHT] });
    i.card.node(i.opts()); await settle();
    const iel = () => i.card.node(i.opts());
    const ir = (n) => buttons(iel()).find(b => b.textContent.replace(/^✓ /, "") === n);
    const read = async () => { const t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle(); };
    await press(ir("Kitchen"));
    now += 4 * 60 * 1000; await read();
    check("pick-keep", ir("Kitchen").textContent === "✓ Kitchen", "4 min: kept");
    await press(ir("Entry"));                               // a tap: five minutes from now
    now += 4 * 60 * 1000; await read();
    check("pick-keep", ir("Kitchen").textContent === "✓ Kitchen" && ir("Entry").textContent === "✓ Entry", words(iel()));
    now += RA.PICK_IDLE_MS - 4 * 60 * 1000; await read();
    check("pick-keep", !words(iel()).some(w => w.startsWith("✓")) && !buttons(iel()).some(b => b.getAttribute("data-robot-atlas") === "go"), words(iel()));
    i.card.stop();
  } finally { Date.now = realNow; }
  check("pick-keep", RA.pickExpired(0, "docked") === false && RA.pickExpired(1, "docked", 1 + RA.PICK_IDLE_MS) === true
    && RA.pickExpired(1, "docked", RA.PICK_IDLE_MS) === false && RA.PICK_IDLE_MS === 300000);

  // The robot seen cleaning (started from its app, another screen or a schedule) while a pick is held: let go, and not
  // back once it docks again.
  for (const status of ["cleaning", "moving"]) {
    reset();
    const busyAnswer = { ...EIGHT, state: { status, battery: 80, charging: false }, can: { start: false, rooms: false, pause: true, home: true } };
    const c = make({ answers: [EIGHT, busyAnswer, EIGHT] });
    c.card.node(c.opts()); await settle();
    await press(buttons(c.card.node(c.opts())).find(b => b.textContent === "Laundry"));
    for (let k = 0; k < 2; k++) { const t = pending()[0]; timerQueue.length = 0; await t.fn(); await settle(); }
    const back = c.card.node(c.opts());
    check("pick-keep", c.log.reads === 3 && buttons(back).some(b => b.textContent === "Laundry") && !words(back).some(w => w.startsWith("✓")), [status, words(back)]);
    c.card.stop();
  }
  check("pick-keep", RA.pickExpired(Date.now(), "cleaning") && RA.pickExpired(Date.now(), "moving") && !RA.pickExpired(Date.now(), "paused"));
});

// The vacuum-or-mop chips (robovac_mode.js; the owner, 2026-12-08: "move basic mop to the top of the card"): with the
// answer's Home Assistant vacuum and the host's hass, Vacuum, Mop and Vacuum + mop above Full house, the robot's own
// setting filled with a ✓; a press on another sets its select through Home Assistant and draws again; none without the
// entity, without hass, or during a room location run.
await tryCase("mode", async () => {
  reset();
  const services = [];
  const H = {
    entities: { "vacuum.p10": { device_id: "d" }, "select.p10_cleaning_mode": { device_id: "d", translation_key: "cleaning_mode" } },
    states: { "vacuum.p10": { state: "docked", attributes: {} },
      "select.p10_cleaning_mode": { state: "sweeping", attributes: { options: ["sweeping", "mopping", "sweeping_and_mopping"] } } },
    callService: async (domain, service, data) => { services.push({ domain, service, data }); },
  };
  const WITH = { ...DOCKED, entity: "vacuum.p10" };
  let m = make({ answers: [WITH], more: { hass: () => H } });
  m.card.node(m.opts()); await settle();
  let el = m.card.node(m.opts());
  const w = words(el);
  check("mode", JSON.stringify(w.slice(0, 4)) === JSON.stringify(["✓ Vacuum", "Mop", "Vacuum + mop", "Full house"])
    && el.textContent.includes("Cleaning mode"), w);
  const chip = (k) => buttons(m.card.node(m.opts())).find(b => b.getAttribute("data-mode") === k);
  check("mode", chip("vacuum").getAttribute("aria-checked") === "true" && chip("mop").style.getPropertyValue("min-height") === "44px", chip("vacuum").getAttribute("aria-checked"));
  // The one picked sends nothing; Mop sets the select, through Home Assistant, never through PadSpan's robot calls.
  await press(chip("vacuum"));
  check("mode", services.length === 0 && m.log.acts.length === 0, services);
  await press(chip("mop"));
  check("mode", JSON.stringify(services) === JSON.stringify([{ domain: "select", service: "select_option",
    data: { entity_id: "select.p10_cleaning_mode", option: "mopping" } }]) && m.log.acts.length === 0, services);
  // Home Assistant has it now: drawn with Mop picked (no read of the robot needed).
  H.states["select.p10_cleaning_mode"] = { state: "mopping", attributes: H.states["select.p10_cleaning_mode"].attributes };
  m.card.node(m.opts());
  check("mode", chip("mop").getAttribute("aria-checked") === "true" && chip("mop").textContent === "✓ Mop", chip("mop").textContent);
  m.card.stop();
  // A standing choice ("New cleans start as", the answer's start_mode): the line under the chips says which mode the next
  // clean goes by; a chip pressed is that one clean's, and its start says so once.
  reset();
  H.states["select.p10_cleaning_mode"] = { state: "sweeping", attributes: H.states["select.p10_cleaning_mode"].attributes };
  (await import(pathToFileURL(join(WWW, "views", "robovac_mode.js")).href)).pickUsed("1");      // the press of the case above
  H.callService = async (_d, _s, data) => { H.states["select.p10_cleaning_mode"] = { ...H.states["select.p10_cleaning_mode"], state: data.option }; };
  m = make({ answers: [{ ...WITH, start_mode: "vacuum" }], more: { hass: () => H } });
  m.card.node(m.opts()); await settle();
  const note = () => { const n = all(m.card.node(m.opts())).find(x => x.getAttribute && x.getAttribute("data-robot-atlas") === "mode-note"); return n ? n.textContent : ""; };
  check("mode", note() === "", note());
  await press(chip("mop"));
  check("mode", note() === "For the next clean only. After it, new cleans start as: Vacuum", note());
  const full = () => buttons(m.card.node(m.opts())).find(b => b.textContent === "Full house");
  await press(full()); await settle(); await press(full()); await settle();
  const acts = m.log.acts.map(a => (Array.isArray(a) ? a[0] : a)).filter(a => a && a.action === "preset");
  check("mode", acts.length === 2 && acts[0].mode_picked === "mop" && !("mode_picked" in acts[1]), acts);
  check("mode", note() === "The next clean PadSpan starts: Vacuum (New cleans start as, on the robovac's card)", note());
  m.card.stop();
  // No entity in the answer, no hass, or a room location run: no chips.
  for (const [ans, more] of [[DOCKED, { hass: () => H }], [WITH, {}], [{ ...RUN, entity: "vacuum.p10" }, { hass: () => H }]]) {
    reset(); m = make({ answers: [ans], more });
    m.card.node(m.opts()); await settle();
    el = m.card.node(m.opts());
    check("mode", !buttons(el).some(b => b.getAttribute("data-mode")), words(el));
    m.card.stop();
  }
});

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(0));
