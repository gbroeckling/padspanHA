// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The 90-day trial card (views/trial_offer.js), RUN rather than read — and
// the Overview's Getting started card's new "someone on the map" step,
// lifted out of panel.js by text the way onboarding_gate.mjs lifts its gate.
//
// The card is the one place outside Settings that asks for an email, so what
// it does is driven here under the DOM shim: who is offered it at all (never
// a house with a key, never before settings have loaded), that a non-admin
// never reaches padspan_ha/trial_start, that a bad address is refused before
// anything is sent, that success and failure each say so and are counted
// once, and that no usage event ever carries the email.
//
// Run:  node tests/js/trial_offer.mjs <views-dir> <panel.js>
// Prints ok/FAIL per check, then one JSON line {passed, failed, surfaces, steps}.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const VIEWS = process.argv[2], PANEL = process.argv[3];
if (!VIEWS || !PANEL) { console.error("usage: trial_offer.mjs <views-dir> <panel.js>"); process.exit(2); }
install(globalThis);

const T = await import(pathToFileURL(join(VIEWS, "trial_offer.js")).href);
const ED = await import(pathToFileURL(join(VIEWS, "editions.js")).href);
const LOCATE = await import(pathToFileURL(join(VIEWS, "locate.js")).href);
const BUSY = await import(pathToFileURL(join(VIEWS, "busy_times.js")).href);

const ok = [], fail = [];
async function check(name, fn) {
  T._resetTrialOffer();
  try { await fn(); ok.push(name); } catch (e) { fail.push(`${name}: ${e && e.message ? e.message : e}`); }
}
function assert(cond, msg) { if (!cond) throw new Error(msg); }
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
async function settle() { for (let i = 0; i < 5; i++) await tick(); }

// panel.js el(), as views get it.
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "id") n.id = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) {
    if (c === null || c === undefined) continue;
    if (typeof c === "string" || typeof c === "number") n.appendChild(document.createTextNode(String(c)));
    else n.appendChild(c);
  }
  return n;
}
const FREE = { tier: "free", pro_has_key: false, telemetry_enabled: true };
const find = (root, key) => root && root.querySelector(`[data-trial=${key}]`);

/** A host that records every call; `answer` is the trial_start result, or a
 *  function that throws. */
function makeHost({ admin = true, settings = FREE, answer = null } = {}) {
  const calls = [], events = [], toasts = [];
  let renders = 0, started = 0;
  const host = {
    el, settings, isAdmin: admin,
    callWS: async (type, data) => {
      calls.push({ type, ...data });
      if (typeof answer === "function") return answer();
      return answer;
    },
    telemetry: (n) => events.push(n),
    toast: (m, e) => toasts.push({ m, e: !!e }),
    rerender: () => { renders++; },
    onStarted: () => { started++; },
  };
  return { host, calls, events, toasts, renders: () => renders, started: () => started };
}
function type(card, value) {
  const i = find(card, "email");
  i.value = value;
  i.dispatchEvent({ type: "input" });
}

await check("a wall screen gets the buy option as text, never a new tab it can't close", () => {
  const W = (iw, ih, sw, sh) => ({ innerWidth: iw, innerHeight: ih, screen: { width: sw, height: sh } });
  assert(T.newTabOk(false, W(1400, 900, 1920, 1080)) === true, "a desktop browser window opens tabs");
  assert(T.newTabOk(true, W(1400, 900, 1920, 1080)) === false, "?kiosk=1 never opens tabs");
  assert(T.newTabOk(false, W(1080, 1920, 1080, 1920)) === false, "Chrome --kiosk fills the screen: no tabs");
  assert(T.newTabOk(false, W(1919, 1080, 1920, 1080)) === false, "a pixel of display-scaling slack");
  assert(T.newTabOk(false, {}) === true, "nothing to measure: a normal browser");
  const kiosk = makeHost();
  kiosk.host.kiosk = true;
  const card = T.trialOfferCard(kiosk.host, "update_banner");
  assert(!find(card, "buy"), "no link on a kiosk");
  assert(find(card, "buy-text") && /padspan\.traks\.ca/.test(find(card, "buy-text").textContent), "names the site instead");
});

await check("who is offered the trial", () => {
  const cases = [
    [FREE, true],
    [{ tier: "free", pro_has_key: true, pro_active: false }, false],   // lapsed key: renew, not a new trial
    [{ tier: "bright", pro_has_key: true }, false],
    [{ tier: "pro", pro_has_key: true }, false],
    [{ tier: "bright", pro_has_key: false }, false],                    // a Bright floor already covers it
    [{ tier: "free" }, false],                                          // pro_has_key unknown
    [{}, false], [null, false], [undefined, false],
  ];
  for (const [s, want] of cases) {
    assert(T.trialOfferable(s) === want, `${JSON.stringify(s)} -> ${T.trialOfferable(s)}, want ${want}`);
  }
});

await check("every card says the presence tracking stays free, unless its host already did", () => {
  const { host } = makeHost();
  const card = T.trialOfferCard(host, "atlas");
  assert(find(card, "honesty") && find(card, "honesty").textContent === "The presence tracking you're using stays free.", "no honesty line");
  assert(!find(T.trialOfferCard(host, "milestone", { honesty: false }), "honesty"), "honesty:false still says it");
  const na = makeHost({ admin: false }).host;
  assert(find(T.trialOfferCard(na, "sidebar"), "honesty"), "a non-admin's card lacks it");
});

await check("the milestone is due once someone is on the map, or after a week", () => {
  const now = 1_800_000_000_000, day = 86400;
  const s = (o) => ({ ...FREE, trial_nudge_done: false, first_seen_ts: now / 1000, ...o });
  assert(T.trialMilestoneDue(s({}), true, now) === true, "positioned");
  assert(T.trialMilestoneDue(s({}), false, now) === false, "day one, nobody");
  assert(T.trialMilestoneDue(s({ first_seen_ts: now / 1000 - 6.9 * day }), false, now) === false, "6.9 days");
  assert(T.trialMilestoneDue(s({ first_seen_ts: now / 1000 - 7 * day }), false, now) === true, "7 days");
  assert(T.trialMilestoneDue(s({ first_seen_ts: 0 }), false, now) === false, "unstamped read as old");
  assert(T.trialMilestoneDue(s({ trial_nudge_done: true }), true, now) === false, "answered");
  const old = s({}); delete old.trial_nudge_done;
  assert(T.trialMilestoneDue(old, true, now) === false, "an older backend read as due");
  assert(T.trialMilestoneDue(s({ tier: "bright", pro_has_key: true }), true, now) === false, "keyed");
  assert(T.trialMilestoneDue(null, true, now) === false, "no settings");
});

await check("a placement counted as seen is not counted again when its card opens", () => {
  const { host, events } = makeHost();
  T.trialOfferSeen("milestone", host.telemetry);
  T.trialOfferSeen("milestone", host.telemetry);
  T.trialOfferCard(host, "milestone");
  assert(JSON.stringify(events) === '["trial_offer_shown:milestone"]', JSON.stringify(events));
});

await check("a licensed house gets no card at all", () => {
  const { host, events } = makeHost({ settings: { tier: "pro", pro_has_key: true } });
  assert(T.trialOfferCard(host, "atlas") === null, "card shown to a Pro house");
  assert(events.length === 0, "an offer was counted: " + events.join());
});

await check("the card says what it is, in the agreed words", () => {
  const { host } = makeHost();
  const card = T.trialOfferCard(host, "atlas");
  assert(/PadSpan Pro free for 90 days, no card/.test(card.textContent), "title");
  assert(find(card, "start").textContent === "Start 90-day free trial", "button: " + find(card, "start").textContent);
  assert(find(card, "note").textContent === "Your email is only used to send your key; one trial per home.", "note");
  assert(find(card, "buy") && /PadSpan Pro/.test(find(card, "buy").textContent), "buy link missing");
  assert(!find(T.trialOfferCard(host, "maps", { buy: false }), "buy"), "buy link shown with buy:false");
});

await check("the buy line is a small grey link where nobody hit a wall, amber on the paywalls", () => {
  const { host } = makeHost();
  const style = (surface) => find(T.trialOfferCard(host, surface), "buy").getAttribute("style");
  for (const quiet of ["update_banner", "milestone", "sidebar"]) {
    assert(/color:#94a3b8/.test(style(quiet)) && !/#fbbf24|font-weight/.test(style(quiet)), `${quiet}: ${style(quiet)}`);
  }
  for (const wall of ["atlas", "maps", "placement", "locate", "busy_times", "settings", "overview"]) {
    assert(/color:#fbbf24/.test(style(wall)), `${wall} lost the amber line: ${style(wall)}`);
  }
  assert(/PadSpan Pro/.test(find(T.trialOfferCard(host, "sidebar"), "buy").textContent), "the quiet link lost its words");
});

await check("a non-admin sees one line and never reaches trial_start", () => {
  const { host, calls } = makeHost({ admin: false });
  const card = T.trialOfferCard(host, "atlas");
  assert(card && find(card, "not-admin"), "no line for a non-admin");
  assert(/administrator/.test(find(card, "not-admin").textContent), "line does not name the administrator");
  assert(!find(card, "email") && !find(card, "start"), "a non-admin got the form");
  assert(calls.length === 0, "a call was made");
});

await check("the offer is counted once per surface, never with the email", async () => {
  const { host, events } = makeHost({ answer: { ok: true, days_left: 90 } });
  const first = T.trialOfferCard(host, "overview");
  T.trialOfferCard(host, "overview");
  T.trialOfferCard(host, "locate", { feature: "Locate" });
  type(first, "someone@example.com");
  find(first, "start").click();
  await settle();
  assert(JSON.stringify(events) === JSON.stringify(["trial_offer_shown:overview", "trial_offer_shown:locate", "trial_started:overview"]),
    JSON.stringify(events));
  assert(!events.some(e => /@|example/.test(e)), "an event carries the email");
});

await check("a bad email is refused before anything is sent", async () => {
  const { host, calls } = makeHost({ answer: { ok: true } });
  const card = T.trialOfferCard(host, "atlas");
  for (const bad of ["", "alex", "alex@", "alex@localhost", "al ex@example.com"]) {
    type(card, bad);
    find(card, "start").click();
    await settle();
  }
  assert(calls.length === 0, "sent: " + JSON.stringify(calls));
  const again = T.trialOfferCard(host, "atlas");
  assert(/doesn't look right/.test(find(again, "error").textContent), "no reason shown");
});

await check("success: one call, counted, settings handed back, then the started card", async () => {
  const h = makeHost({ answer: { ok: true, days_left: 90, settings: { tier: "bright", pro_has_key: true } } });
  const card = T.trialOfferCard(h.host, "maps");
  type(card, "  someone@example.com ");
  find(card, "start").click();
  await settle();
  assert(h.calls.length === 1 && h.calls[0].type === "padspan_ha/trial_start", JSON.stringify(h.calls));
  assert(h.calls[0].email === "someone@example.com", "email not trimmed: " + h.calls[0].email);
  assert(h.started() === 1, "onStarted not called");
  assert(h.toasts.some(t => !t.e && /90-day PadSpan Pro trial has started/.test(t.m)), JSON.stringify(h.toasts));
  // Even though the house is now licensed, this surface says it worked.
  h.host.settings = { tier: "bright", pro_has_key: true };
  const after = T.trialOfferCard(h.host, "maps");
  assert(after && after.getAttribute("data-trial") === "started" && /90 days left/.test(after.textContent), after.textContent);
  // ...and another surface, not the one it started on, shows nothing.
  assert(T.trialOfferCard(h.host, "atlas") === null, "another surface still offers it");
  // Review 2026-11-11 (C5): Basic's Mapping has no Atlas builder, so in Basic the card says it is in Advanced mode.
  assert(!/Advanced mode/.test(after.textContent) && /Mapping → Atlas builder — drag/.test(after.textContent), after.textContent);
  const basic = T.trialOfferCard({ ...h.host, basic: true }, "maps");
  assert(/Mapping → Atlas builder \(in Advanced mode\) — drag/.test(basic.textContent), basic.textContent);
  assert(T.trialHostFromCtx({ helpers: { el }, state: { complexity: "basic" }, actions: {} }).basic === true
    && T.trialHostFromCtx({ helpers: { el }, state: { complexity: "advanced" }, actions: {} }).basic === false, "host.basic");
});

await check("the server says no: the reason stays, the form stays, counted as failed", async () => {
  const h = makeHost({ answer: { ok: false, status: "used", message: "This home has already had its trial." } });
  const card = T.trialOfferCard(h.host, "settings", { buy: false });
  type(card, "someone@example.com");
  find(card, "start").click();
  await settle();
  const again = T.trialOfferCard(h.host, "settings", { buy: false });
  assert(/already had its trial/.test(find(again, "error").textContent), "reason not shown");
  assert(find(again, "email") && find(again, "email").value === "someone@example.com", "the typed email was lost");
  assert(h.events.includes("trial_failed:settings") && !h.events.some(e => e.startsWith("trial_started")), JSON.stringify(h.events));
  assert(h.started() === 0, "onStarted called on a refusal");
});

await check("a free_offers_used refusal in the panel's words; without pro_invite.js the card still works, in the server's", async () => {
  const words = async (TM) => {
    const h = makeHost({ answer: { ok: false, status: "free_offers_used", message: "The server's own words." } });
    const card = TM.trialOfferCard(h.host, "settings", { buy: false });
    type(card, "someone@example.com");
    find(card, "start").click();
    await settle();
    return find(TM.trialOfferCard(h.host, "settings", { buy: false }), "error").textContent;
  };
  const said = await words(T);
  assert(/already had 2 free PadSpan offers in a row/.test(said), said);
  // The same views without pro_invite.js, as when it fails to load: the card loads and works.
  const { mkdtempSync, readdirSync, copyFileSync, rmSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const dir = mkdtempSync(join(tmpdir(), "trial-no-invite-"));
  try {
    for (const f of readdirSync(VIEWS)) if (f.endsWith(".js") && f !== "pro_invite.js") copyFileSync(join(VIEWS, f), join(dir, f));
    const T2 = await import(pathToFileURL(join(dir, "trial_offer.js")).href);
    const alone = await words(T2);
    assert(alone === "The server's own words.", alone);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

await check("a network failure is a failure too, and nothing retries by itself", async () => {
  const h = makeHost({ answer: () => { throw { code: "network", message: "Could not reach the licence server." }; } });
  const card = T.trialOfferCard(h.host, "placement");
  type(card, "someone@example.com");
  find(card, "start").click();
  await settle();
  assert(h.calls.length === 1, "retried: " + h.calls.length);
  assert(h.events.includes("trial_failed:placement"), JSON.stringify(h.events));
  assert(/licence server/.test(find(T.trialOfferCard(h.host, "placement"), "error").textContent), "reason not shown");
});

await check("while a request is out the button cannot send a second", async () => {
  let release;
  const h = makeHost({ answer: () => new Promise(r => { release = r; }) });
  const card = T.trialOfferCard(h.host, "atlas");
  type(card, "someone@example.com");
  find(card, "start").click();
  find(card, "start").click();
  await settle();
  const busy = T.trialOfferCard(h.host, "atlas");
  assert(find(busy, "start").disabled === true && /Starting/.test(find(busy, "start").textContent), "not shown busy");
  release({ ok: true, days_left: 90 });
  await settle();
  assert(h.calls.length === 1, "sent twice: " + h.calls.length);
});

await check("Not now is offered only where the host asks for it", () => {
  const { host } = makeHost();
  let hidden = 0;
  assert(!find(T.trialOfferCard(host, "maps"), "dismiss"), "dismiss shown without onDismiss");
  const card = T.trialOfferCard(host, "atlas", { onDismiss: () => { hidden++; } });
  find(card, "dismiss").click();
  assert(hidden === 1, "onDismiss not called");
});

await check("the started card gives the price and its end: $89 to Nov 30, $168 to Dec 15, then the pass and the year, then all three with $235 for life", async () => {
  const h = makeHost({ answer: { ok: true, days_left: 90, settings: { tier: "pro", pro_has_key: true } } });
  const card = T.trialOfferCard(h.host, "maps");
  type(card, "someone@example.com");
  find(card, "start").click();
  await settle();
  h.host.settings = { tier: "pro", pro_has_key: true };
  const realNow = Date.now;
  try {
    Date.now = () => Date.parse("2026-11-15T12:00:00Z");
    const before = T.trialOfferCard(h.host, "maps").textContent;
    assert(/PadSpan Pro trial has started/.test(before), before);
    assert(/for life is \$\d+ CAD, once, until November 30/.test(before) && before.includes(T.trialLaunchLine()), "no launch line: " + before);
    Date.now = () => Date.parse("2026-12-02T12:00:00Z");
    const dec = T.trialOfferCard(h.host, "maps").textContent;
    assert(dec.includes("PadSpan Pro for life is $168 until December 15; after that it's $85 for two years or $49 a year.")
      && !dec.includes("$89"), "the December line: " + dec);
    Date.now = () => Date.parse("2026-12-16T08:00:00Z");
    const after = T.trialOfferCard(h.host, "maps").textContent;
    assert(after.includes("PadSpan Pro is $85 for two years or $49 a year. Whenever you buy, everything you set up stays.")
      && !/for life/.test(after), "the line once lifetime ended: " + after);
    // Pro for life on sale again for good (the owner, 2026-12-31): the year, two years and life, each with its bracket.
    Date.now = () => Date.parse(ED.PRO_LIFETIME_FROM);
    const life = T.trialOfferCard(h.host, "maps").textContent;
    assert(life.includes("PadSpan Pro is $49 CAD/year (about €32 / US$34), $85 CAD (about €55 / US$59) for two years, or $235 CAD "
      + "(about €152 / US$163) for life. Whenever you buy, everything you set up stays."), "the line from PRO_LIFETIME_FROM: " + life);
  } finally {
    Date.now = realNow;
  }
});

await check("the paywall's buy line names the year, two years and Pro for life from PRO_LIFETIME_FROM, not before", () => {
  const realNow = Date.now;
  const line = () => find(T.trialOfferCard(makeHost({ answer: { ok: true } }).host, "maps"), "buy").textContent;
  try {
    Date.now = () => Date.parse(ED.PRO_LIFETIME_FROM) - 1;
    const before = line();
    Date.now = () => Date.parse(ED.PRO_LIFETIME_FROM);
    const from = line();
    assert(before === "Or buy PadSpan Pro — $49 CAD/year (about €32 / US$34), or $85 CAD (about €55 / US$59) for two years", before);
    assert(from === before + ", or for life $235 CAD (about €152 / US$163), once", from);
  } finally {
    Date.now = realNow;
  }
});

await check("the card sells all of Pro, and a Bright build's card leaves out Forensics", () => {
  const full = T.trialOfferCard(makeHost({ answer: { ok: true } }).host, "maps");
  const fullPitch = find(full, "pitch").textContent;
  assert(/all of PadSpan Pro/.test(fullPitch) && /3D house/.test(fullPitch) && /Forensics/.test(fullPitch), fullPitch);
  const h = makeHost({ answer: { ok: true } });
  h.host.settings = { ...h.host.settings, edition: "bright" };
  const bright = T.trialOfferCard(h.host, "atlas");
  const brightPitch = find(bright, "pitch").textContent;
  assert(/every light/.test(brightPitch) && /3D house/.test(brightPitch) && !/Forensics/.test(brightPitch), brightPitch);
  const s = T.trialPitch("settings");
  assert(/all of PadSpan Pro/.test(s) && /nothing you set up is deleted/i.test(s) && !/editing just goes back/.test(s), s);
});

await check("from the free basics the pitch and the milestone card name what Pro adds on top; before, word for word", () => {
  // settings.free_basics from December 1 (editions.js freeBasics): placement, the plain wall and the 3D house are free.
  const BEFORE = "Try all of PadSpan Pro on your own house: every light exactly where it hangs on your floor plan, the 3D house (Live Aboard), the wall screen and Forensics.";
  const BEFORE_BRIGHT = "Try all of PadSpan Pro on your own house: every light exactly where it hangs on your floor plan, the 3D house (Live Aboard) and the wall screen.";
  const FROM = "Try all of PadSpan Pro on your own house: each light's shape, size and Showcase look, the 3D editor, Furnish and people in 3D, and Forensics.";
  const FROM_BRIGHT = "Try all of PadSpan Pro on your own house: each light's shape, size and Showcase look, the 3D editor and Furnish, and the wall screen's night dimming.";
  for (const fb of [undefined, false]) {
    assert(T.trialPitch("maps", undefined, { ...FREE, free_basics: fb }) === BEFORE, "before: " + fb);
    assert(T.trialPitch("atlas", undefined, { ...FREE, edition: "bright", free_basics: fb }) === BEFORE_BRIGHT, "before, Bright: " + fb);
    assert(T.trialMilestoneBody({ ...FREE, free_basics: fb }) === T.TRIAL_MILESTONE_BODY, "milestone before: " + fb);
  }
  assert(T.trialPitch("maps", undefined, { ...FREE, free_basics: true }) === FROM, "from");
  assert(T.trialPitch("atlas", undefined, { ...FREE, edition: "bright", free_basics: true }) === FROM_BRIGHT, "from, Bright");
  assert(T.TRIAL_MILESTONE_BODY === "Try all of PadSpan Pro on it: every light where it hangs on this map, the 3D house, the wall screen and Forensics. 90 days free, no card.",
    "the milestone's words before the moment changed");
  assert(T.trialMilestoneBody({ ...FREE, free_basics: true }) === "Try all of PadSpan Pro on it: each light's shape, size and Showcase look, the 3D editor, Furnish and people in 3D, and Forensics. 90 days free, no card.",
    "milestone from: " + T.trialMilestoneBody({ ...FREE, free_basics: true }));
  // The card itself reads its host's settings.
  const h = makeHost({ answer: { ok: true } });
  h.host.settings = { ...h.host.settings, free_basics: true };
  const pitch = find(T.trialOfferCard(h.host, "maps"), "pitch").textContent;
  assert(pitch === FROM, pitch);
  // The surfaces whose words never named the free basics are the same either way.
  for (const [surface, feature] of [["settings"], ["locate", "Locate"], ["ai_wizard"]]) {
    assert(T.trialPitch(surface, feature, { ...FREE, free_basics: true }) === T.trialPitch(surface, feature, FREE), surface);
  }
});

await check("a Pro gate's pitch says the trial unlocks that feature", () => {
  const p = T.trialPitch("locate", "Locate");
  assert(/The trial unlocks Locate/.test(p) && /PadSpan Pro/.test(p), p);
  // The gate right above already says Locate needs Pro; the card must not
  // say it a second time.
  assert(!/needs a PadSpan Pro key/.test(p), "the gate's own line, repeated: " + p);
});

await check("the update banner's trial line is news once, never on a kiosk or after an answer", () => {
  const s = { ...FREE, trial_nudge_done: false };
  assert(T.trialNewsDue(s, "0.38.185", false) === true, "the update that made the trial all of Pro");
  assert(T.trialNewsDue(s, "0.38.86", false) === true, "an install from before the first trial");
  assert(T.trialNewsDue(s, "0.9.3", false) === true, "an older install updating straight past it");
  for (const seen of ["0.38.186", "0.38.187", "0.39.0", "1.0.0"]) {
    assert(T.trialNewsDue(s, seen, false) === false, "said again in the banner from " + seen);
  }
  assert(T.trialNewsDue(s, "", false) === false, "no previous version: no banner, no line");
  assert(T.trialNewsDue(s, "0.38.86", true) === false, "on a kiosk");
  assert(T.trialNewsDue({ ...s, trial_nudge_done: true }, "0.38.86", false) === false, "after No thanks");
  assert(T.trialNewsDue({ tier: "pro", pro_has_key: true }, "0.38.86", false) === false, "with a key");
  const old = { ...FREE }; delete old.trial_nudge_done;
  assert(T.trialNewsDue(old, "0.38.86", false) === true, "an older backend (no flag) reads as not answered");
});

await check("a Bright build's card leaves out the presence line unless presence is shown", () => {
  const bright = { ...FREE, edition: "bright" };
  assert(T.trialHonestyShown(FREE) && !T.trialHonestyShown(bright), "edition rule");
  assert(T.trialHonestyShown({ ...bright, bright_reveal_presence: true }), "revealed presence");
  const card = T.trialOfferCard(makeHost({ settings: bright }).host, "sidebar");
  assert(card && !find(card, "honesty"), "a Bright card says the presence tracking stays free");
  const shown = T.trialOfferCard(makeHost({ settings: { ...bright, bright_reveal_presence: true } }).host, "settings");
  assert(find(shown, "honesty"), "the presence line is missing with presence revealed");
});

await check("trialStartedHere says whether this surface started the trial", async () => {
  const h = makeHost({ answer: { ok: true, days_left: 90 } });
  assert(T.trialStartedHere("milestone") === false, "before");
  const card = T.trialOfferCard(h.host, "milestone");
  type(card, "someone@example.com");
  find(card, "start").click();
  await settle();
  assert(T.trialStartedHere("milestone") === true && T.trialStartedHere("atlas") === false, "after");
});

// ── the real views: the gate cards carry the trial, and only without a key ──
function viewCtx(settings, admin = true) {
  const calls = [];
  return {
    calls,
    ctx: {
      hass: { user: { is_admin: admin }, states: {} },
      state: { settings, live: { snapshot: null } },
      helpers: { el, helpBtn: () => el("span") },
      actions: { renderRooms() {}, renderNav() {}, telemetryEvent() {}, wsCall: async (t, d) => { calls.push({ type: t, ...d }); return {}; } },
      toast() {},
    },
  };
}
await check("Locate and Busy Times gates carry the trial card with their own surface", () => {
  for (const [mod, surface, word] of [[LOCATE, "locate", "Locate"], [BUSY, "busy_times", "Busy Times"]]) {
    const { ctx } = viewCtx(FREE);
    const root = mod.render(ctx, {});
    const card = root.querySelector("[data-trial=card]");
    assert(card && card.getAttribute("data-surface") === surface, `${surface}: no trial card`);
    assert(new RegExp("The trial unlocks " + word).test(card.textContent), `${surface}: pitch`);
    assert(!/3-month/.test(root.textContent), `${surface}: old 3-month wording`);
    const keyed = mod.render(viewCtx({ tier: "bright", pro_has_key: true }).ctx, {});
    assert(!keyed.querySelector("[data-trial=card]"), `${surface}: offered with a key`);
  }
});

const { t: I18N_T, tn: I18N_TN } = await import(pathToFileURL(join(VIEWS, "i18n.js")).href);
// ── Locate's "no mapped route" (review 2026-11-11, C5): Basic has no Mapping → Layout, so it says Advanced mode ──
await check("Locate's no-route line names Mapping → Layout as Advanced mode's in Basic", () => {
  const LS = readFileSync(join(VIEWS, "locate.js"), "utf8").replace(/\r\n/g, "\n");
  const fn = (head) => { const a = LS.indexOf(head); assert(a >= 0, head); return LS.slice(a, LS.indexOf("\n}\n", a) + 3); };
  // locate.js's words come through views/i18n.js t()/tn(): the module itself, in English.
  const guide = new Function("t", "tn", ["_buildGuidance", "_shortestRoomPath", "_floorDelta"].map(n => fn(`function ${n}(`)).join("\n") + "\nreturn _buildGuidance;")(I18N_T, I18N_TN);
  const say = (complexity) => guide({ helpers: { el }, state: { complexity, model: { floors: [], room_adjacency: {} } } },
    { room: "Kitchen", floor_id: "main" }, { room: "Office", floor_id: "main" }).textContent;
  assert(/Mapping → Layout \(in Advanced mode\) to get/.test(say("basic")), say("basic"));
  assert(/Mapping → Layout to get/.test(say("advanced")), say("advanced"));
});

// ── Getting started (panel.js): the "someone on the map" step ───────────────
const SRC = readFileSync(PANEL, "utf8").replace(/\r\n/g, "\n");   // a Windows checkout is CRLF
const lift = (name) => {
  const m = SRC.match(new RegExp(`const\\s+${name}\\s*=\\s*([\\s\\S]*?);\\n`));
  if (!m) throw new Error(`panel.js no longer defines ${name}`);
  return m[1];
};
await check("the Getting started card waits for a live answer, and counts only the house", () => {
  const SAMPLE = { objects: { list: [{ identified: true, x_m: 1, y_m: 1 }] } };
  const fn = new Function("state", "SAMPLE_SNAPSHOT", `
    const _liveSnap = ${lift("_liveSnap").replace(/this\.state/g, "state")};
    const _posKnown = ${lift("_posKnown").replace(/this\.state/g, "state")};
    const _hasPositioned = ${lift("_hasPositioned").replace(/this\.state/g, "state")};
    return { known: _posKnown, done: _hasPositioned };`);
  const at = (o) => ({ objects: { list: [o] } });
  const run = (state) => fn({ _dataModeKnown: true, dataMode: "live", live: { snapshot: null }, ...state }, SAMPLE);
  let r = run({ _dataModeKnown: false });
  assert(r.known === false, "mode unknown read as known");
  r = run({});
  assert(r.known === false && r.done === false, "no live snapshot yet read as an answer");
  r = run({ live: { snapshot: SAMPLE } });
  assert(r.known === false && r.done === false, "the demo house counted as live");
  r = run({ dataMode: "sample", live: { snapshot: SAMPLE } });
  assert(r.known === true && r.done === false, "sample mode: known, never done");
  r = run({ live: { snapshot: at({ identified: true, x_m: 2, y_m: 3 }) } });
  assert(r.known && r.done, "an identified, positioned device did not count");
  r = run({ live: { snapshot: at({ kind: "private_ble", x_m: 0, y_m: 0 }) } });
  assert(r.done, "an IRK phone at (0,0) did not count");
  for (const o of [{ x_m: 2, y_m: 3 }, { identified: true, x_m: null, y_m: 3 }, { identified: true, x_m: 2, y_m: 3, _stale: true },
                   { user_label: "Keys", x_m: 2, y_m: 3, _ghost: true }, { identified: true, x_m: NaN, y_m: 1 }]) {
    assert(run({ live: { snapshot: at(o) } }).done === false, "counted: " + JSON.stringify(o));
  }
  assert(/if\s*\(\s*_setupKnown\s*&&\s*!_onboardingDone[^)]*&&\s*_posKnown\b/.test(SRC), "the card is not gated on _posKnown");
});
await check("the card's dismiss and done are persisted, not optional-chained into nothing", () => {
  const i = SRC.indexOf("// ── Onboarding wizard");
  const block = SRC.slice(i, SRC.indexOf("if(!mod || typeof mod.render", i));
  assert(!/this\.actions\?\.settingsSet|this\.actions\.settingsSet/.test(block), "still calls the non-existent this.actions.settingsSet");
  assert(/padspan_ha\/settings_set", onboarding_completed: true/.test(block), "onboarding_completed is never saved");
  assert(/"getting_started_dismissed"/.test(block) && /"getting_started_shown"/.test(block) && /"getting_started_step:"/.test(block),
    "a Getting started event is not fired");
});

// Every free offer needs the opt-in usage report on (2026-10-27).
await check("report off: the card asks in the same step, and refuses without the tick", async () => {
  T._resetTrialOffer();
  const h = makeHost({ settings: { tier: "free", pro_has_key: false, telemetry_enabled: false },
                       answer: { ok: true, days_left: 90 } });
  const card = T.trialOfferCard(h.host, "overview");
  assert(find(card, "optin-row") && find(card, "optin"), "no opt-in box with the report off");
  type(card, "someone@example.com");
  find(card, "start").click();
  await settle();
  assert(h.calls.length === 0, "a trial was asked for without the opt-in: " + JSON.stringify(h.calls));
  const again = T.trialOfferCard(h.host, "overview");
  assert(/needs the usage report on/.test(find(again, "error").textContent), "no reason shown");
});
await check("report off and ticked: the report goes on first, then the trial", async () => {
  T._resetTrialOffer();
  const h = makeHost({ settings: { tier: "free", pro_has_key: false, telemetry_enabled: false },
                       answer: { ok: true, days_left: 90 } });
  const card = T.trialOfferCard(h.host, "overview");
  type(card, "someone@example.com");
  const box = find(card, "optin");
  box.checked = true;
  box.dispatchEvent({ type: "change" });
  find(card, "start").click();
  await settle();
  assert(h.calls.length === 2 && h.calls[0].type === "padspan_ha/settings_set" && h.calls[0].telemetry_enabled === true
    && h.calls[1].type === "padspan_ha/trial_start", JSON.stringify(h.calls));
  assert(h.events.includes("trial_optin:overview"), JSON.stringify(h.events));
});
await check("report already on: no box, one call", () => {
  T._resetTrialOffer();
  const h = makeHost();
  const card = T.trialOfferCard(h.host, "overview");
  assert(!find(card, "optin-row"), "the box shows with the report already on");
});

// The step ids, for the wrapper to hold equal to telemetry.py's.
const steps = [...SRC.matchAll(/\{\s*id:\s*"([a-z_]+)",\s*label:/g)].map(m => m[1]);
if (/"step-trial"/.test(SRC)) steps.push("trial");

for (const o of ok) console.log(`  ok   ${o}`);
for (const f of fail) console.log(`  FAIL ${f}`);
process.stdout.write(JSON.stringify({ passed: ok.length, failed: fail, surfaces: [...T.TRIAL_SURFACES], steps }) + "\n", () => process.exit(fail.length ? 1 : 0));   // exit only once the result is written (a pipe holds 64 KiB)
