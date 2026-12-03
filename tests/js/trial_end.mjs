// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// RUN the trial's end card (views/trial_end.js) and panel.js's _trialEndCard: when it is due (every case the plan
// names), what it says (this house's own list, the general list, never a free basic, the price on both sides of
// December 16), what it saves and counts. The clock is passed in, never read. Times are built in local time
// (new Date(y, m, d, h)), so the "last day" cases hold in any time zone.
//
// usage: trial_end.mjs <www-dir>
// prints one JSON line: { checks, failures, out }

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: trial_end.mjs <www-dir>"); process.exit(2); }
install(globalThis);

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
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
const checks = [], failures = [];
const check = (name, ok, detail) => { checks.push(name); if (!ok) failures.push({ name, detail: String(detail ?? "") }); };
const out = {};
const tick = async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); };

const TE = await import(pathToFileURL(join(WWW, "views", "trial_end.js")).href);
const ED = await import(pathToFileURL(join(WWW, "views", "editions.js")).href);

const H = 3600 * 1000, DAY = 24 * H;
// The trial's Pro stops Sunday December 27, 2026 at 15:00 local time: its key's date was December 13.
const STOP = new Date(2026, 11, 27, 15, 0).getTime();
const T = Object.freeze({ tier: "pro", edition: "full", free_basics: true, license_is_trial: true, pro_has_key: true,
  pro_active: true, pro_days_left: -10, pro_stops_at: new Date(STOP).toISOString(),
  trial_end_week_done: false, trial_end_day_done: false, trial_end_no_thanks: false });
const at = (d, h) => new Date(2026, 11, d, h, 0).getTime();
const without = (k) => { const s = { ...T }; delete s[k]; return s; };

// ── When ────────────────────────────────────────────────────────────────────
{
  const due = (s, now) => TE.trialEndDue(s, now);
  check("not a trial: a bought key, or none", due({ ...T, license_is_trial: false }, at(24, 12)) === null && due({ ...T, pro_has_key: false }, at(24, 12)) === null);
  check("more than 7 days left: nothing", due(T, STOP - 8 * DAY) === null && due(T, STOP - WEEK_MS() - 1) === null);
  check("the week: from exactly 7 days before", due(T, STOP - WEEK_MS()) === "week" && due(T, at(22, 9)) === "week");
  check("the evening before the last day is still the week", due(T, at(26, 23)) === "week");
  check("the last day, from its first minute", due(T, at(27, 0) + 60000) === "day" && due(T, at(27, 14)) === "day");
  check("after it stopped: nothing (at the moment and after)", due(T, STOP) === null && due(T, STOP + H) === null && due({ ...T, pro_active: false }, at(27, 14)) === null);
  // The grace days: the key's own date (Dec 13) is past (pro_days_left -10) and Pro still runs: the card counts to the
  // backend's stop moment, never to the key's date.
  check("inside the grace days it still counts to the true stop", due({ ...T, pro_days_left: -10 }, at(24, 12)) === "week"
    && due(T, new Date(2026, 11, 13, 12).getTime()) === null);
  const MID = new Date(2026, 11, 28, 0, 0).getTime();          // stops at local midnight: Dec 27 is the last day
  const mid = { ...T, pro_stops_at: new Date(MID).toISOString() };
  check("stopping at midnight: the day before is the last day", due(mid, at(27, 10)) === "day" && due(mid, MID) === null
    && TE.lastDay(MID).getDate() === 27);
  check("flags: the week's saved, the week shows nothing, the last day still shows",
    due({ ...T, trial_end_week_done: true }, at(24, 12)) === null && due({ ...T, trial_end_week_done: true }, at(27, 9)) === "day");
  check("flags: the last day's saved, it shows nothing", due({ ...T, trial_end_week_done: true, trial_end_day_done: true }, at(27, 9)) === null);
  check("No thanks on the week keeps the last day away", due({ ...T, trial_end_week_done: true, trial_end_no_thanks: true }, at(27, 9)) === null);
  check("an older backend: no stop moment, or a flag missing, is never due",
    due(without("pro_stops_at"), at(24, 12)) === null && due(without("trial_end_week_done"), at(24, 12)) === null
    && due(without("trial_end_no_thanks"), at(27, 9)) === null && due({ ...T, pro_stops_at: "soon" }, at(24, 12)) === null && due(null, at(24, 12)) === null);
  check("an extended trial (its stop moved on) shows nothing", due({ ...T, pro_stops_at: new Date(STOP + 60 * DAY).toISOString() }, at(24, 12)) === null);
}
function WEEK_MS() { return TE.WEEK_MS; }

// ── What it names ───────────────────────────────────────────────────────────
{
  const used = { furnish: 23, fixture_shapes: 12, audio: 1, showcase: 1, locate: 1, forensics: 1 };
  const mine = TE.namedItems(T, used);
  check("this house's own: at most four, most significant first", JSON.stringify(mine.map(i => i.id)) === JSON.stringify(["furnish", "fixture_shapes", "audio", "showcase"]), JSON.stringify(mine));
  out.mine = TE.cardTexts(T, "week", used, at(24, 12)).stops;
  check("this house's own words, with their counts", out.mine === "When it ends, these stop: Furnish (23 pieces of furniture), fixture shapes on 12 lights, Audio and Showcase.", out.mine);
  out.one = TE.cardTexts(T, "week", { furnish: 1 }, at(24, 12)).stops;
  check("one piece, said as one", out.one === "When it ends, these stop: Furnish (1 piece of furniture).", out.one);
  out.general = TE.cardTexts(T, "week", {}, at(24, 12)).stops;
  check("nothing known: the general list, proPitch's own (PRO_LAPSE_LIST)",
    JSON.stringify(TE.namedItems(T, {}).map(i => i.id)) === JSON.stringify(ED.PRO_LAPSE_LIST.map(i => i.id)), out.general);
  const bright = TE.namedItems({ ...T, edition: "bright" }, {}).map(i => i.id);
  check("a Bright build's general list names only what it shows", !bright.includes("locate") && !bright.includes("forensics") && bright.includes("furnish"), bright);
  check("every word has its words", [...TE.USED_WORDS, ...ED.PRO_LAPSE_LIST.map(i => i.id)].every(w => TE.phrase(w, 0) && TE.phrase(w, 3)));
  // The free basics (placing lights, the plain wall screen, the 3D house's basics) are never named: a word for them
  // (a newer or a wrong backend) is dropped, and neither list holds one.
  const free = TE.cardTexts(T, "week", { placement: 9, wall: 1, house_3d: 1, house3d: 1, lights: 4 }, at(24, 12)).stops;
  check("free basics: an unknown word names nothing, the general list instead", free === out.general, free);
  const FREE_IDS = ["placement", "placing", "wall", "wall_screen", "house_3d", "house3d", "live_aboard"];
  check("free basics: in neither list", !TE.USED_WORDS.some(w => FREE_IDS.includes(w)) && !ED.PRO_LAPSE_LIST.some(i => FREE_IDS.includes(i.id)));
  const all = TE.USED_WORDS.concat(ED.PRO_LAPSE_LIST.map(i => i.id)).map(w => TE.phrase(w, 2)).join(" | ");
  check("free basics: no words for them", !/placing|placement|plain wall|Live Aboard|wall screen,|\bthe 3D house\b(?! )/i.test(all.replace("people in the 3D house", "")), all);
  check("the answer not in yet: no list line", TE.cardTexts(T, "week", null, at(24, 12)).stops === "");
}

// ── The price, both sides of December 16 ────────────────────────────────────
{
  const before = Date.parse("2026-12-10T20:00:00Z"), after = Date.parse("2026-12-20T20:00:00Z");
  out.price_before = TE.priceText(before);
  out.price_after = TE.priceText(after);
  check("until December 15: a year or Pro for life, from editions.js",
    out.price_before === `PadSpan Pro is ${ED.proPrice(before)}, or ${ED.PRO_LIFETIME_FULL_PRICE} once for life (sold until December 15).`
    && out.price_before === "PadSpan Pro is $45 CAD/year, or $168 CAD once for life (sold until December 15).", out.price_before);
  check("from December 16: two years or a year, no lifetime",
    out.price_after === `PadSpan Pro is ${ED.PRO_PASS_PRICE} for two years, or ${ED.proPrice(after)}.`
    && out.price_after === "PadSpan Pro is $85 CAD for two years, or $49 CAD/year." && !/life/.test(out.price_after), out.price_after);
  const PASS = Date.parse(ED.PRO_PASS_FROM);
  check("the switch is editions.js's moment", /for life/.test(TE.priceText(PASS - 1)) && !/for life/.test(TE.priceText(PASS)));
}

// ── The card, run ───────────────────────────────────────────────────────────
function ctx(settings, { admin = true, state = {}, used = { furnish: 23, fixture_shapes: 12, audio: 1, showcase: 1 }, fail = false } = {}) {
  const saved = [], events = [], asked = [];
  let renders = 0;
  const c = {
    hass: { user: { is_admin: admin } },
    state: { settings, _dataModeKnown: true, dataMode: "live", ...state },
    helpers: { el },
    actions: {
      wsCall: (type, data) => {
        if (type === "padspan_ha/settings_set") { saved.push(data); return Promise.resolve({ settings: { ...c.state.settings, ...data } }); }
        asked.push(type);
        return fail ? Promise.reject(new Error("no")) : Promise.resolve({ used });
      },
      telemetryEvent: (n) => events.push(n),
      renderRooms: () => { renders++; },
    },
  };
  return { c, saved, events, asked, renders: () => renders };
}
const find = (root, key) => root && root._all().find(n => n.getAttribute && n.getAttribute("data-trial-end") === key);
const text = (n) => (n ? n.textContent : null);

{
  TE._reset();
  const now = at(24, 12);
  const k = ctx(T);
  const card = TE.overviewCard(k.c, now);
  check("week: shown to an administrator in live data", !!card, "no card");
  const date = TE.lastDay(STOP).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
  out.week_title = text(find(card, "title"));
  check("week: the title names the true last day in the reader's locale", out.week_title === `Your PadSpan Pro trial ends on ${date}`, out.week_title);
  check("week: its flag saved at once, and counted once", JSON.stringify(k.saved) === JSON.stringify([{ trial_end_week_done: true }])
    && JSON.stringify(k.events) === JSON.stringify(["trial_end_card:shown_week"]), JSON.stringify([k.saved, k.events]));
  check("week: what this house used is asked once", JSON.stringify(k.asked) === JSON.stringify(["padspan_ha/trial_end_used"]));
  check("week: no list line before the answer", !find(card, "stops"));
  await tick();
  const card2 = TE.overviewCard(k.c, now);
  check("week: the answer is drawn, nothing saved or counted again", text(find(card2, "stops")) === out.mine
    && k.saved.length === 1 && k.events.length === 1 && k.asked.length === 1 && k.renders() >= 1, text(find(card2, "stops")));
  out.kept = text(find(card2, "kept"));
  check("week: nothing is lost, presence stays free", out.kept === "Nothing is lost: everything you set up stays here and comes back as you left it when you buy. Presence tracking stays free.");
  out.price = text(find(card2, "price"));
  check("week: the price from editions.js", out.price === TE.priceText(now));
  const buy = find(card2, "buy");
  check("one button, to the site, in a new tab", buy && buy.localName === "a" && buy.getAttribute("href") === ED.BUY_URL
    && buy.getAttribute("target") === "_blank" && buy.getAttribute("rel") === "noopener" && text(buy) === "Keep PadSpan Pro");
  out.buy = text(buy);
  buy.click();
  check("the button is counted", k.events.at(-1) === "trial_end_card:buy");
  out.no = text(find(card2, "no"));
  find(card2, "no").click();
  check("No thanks: saved, counted, gone for this page", JSON.stringify(k.saved.at(-1)) === JSON.stringify({ trial_end_no_thanks: true })
    && k.events.at(-1) === "trial_end_card:no_thanks" && TE.overviewCard(k.c, now) === null);
  // The next page load on the last day: No thanks was saved.
  TE._reset();
  check("after No thanks, the last day shows nothing", TE.overviewCard(ctx({ ...T, trial_end_week_done: true, trial_end_no_thanks: true }).c, at(27, 9)) === null);
}
{
  TE._reset();
  const k = ctx(T);
  const card = TE.overviewCard(k.c, at(24, 12));
  find(card, "close").click();
  check("✕: gone for this page, nothing more saved or counted", TE.overviewCard(k.c, at(24, 12)) === null
    && k.saved.length === 1 && JSON.stringify(k.events) === JSON.stringify(["trial_end_card:shown_week"]));
  TE._reset();
  const d = ctx({ ...T, trial_end_week_done: true });
  const day = TE.overviewCard(d.c, at(27, 9));
  out.day_title = text(find(day, "title"));
  check("closed without an answer: the last day still shows, once", !!day && out.day_title === "Your PadSpan Pro trial ends today"
    && JSON.stringify(d.saved) === JSON.stringify([{ trial_end_day_done: true }]) && JSON.stringify(d.events) === JSON.stringify(["trial_end_card:shown_day"]), out.day_title);
  TE._reset();
  check("the last day's flag saved: never again", TE.overviewCard(ctx({ ...T, trial_end_week_done: true, trial_end_day_done: true }).c, at(27, 10)) === null);
}
{
  const never = [
    ["sample mode", ctx(T, { state: { dataMode: "sample" } })],
    ["data mode not known yet", ctx(T, { state: { _dataModeKnown: false } })],
    ["a kiosk", ctx(T, { state: { kioskMode: true } })],
    ["not an administrator", ctx(T, { admin: false })],
    ["no settings", ctx(null)],
  ];
  for (const [name, k] of never) {
    TE._reset();
    check(`never: ${name}, nothing saved or asked`, TE.overviewCard(k.c, at(24, 12)) === null && !k.saved.length && !k.asked.length && !k.events.length);
  }
  TE._reset();
  const w = ctx(T);
  check("never: a wall screen (the panel's own test, passed in)", TE.overviewCard(w.c, at(24, 12), { kiosk: true }) === null && !w.saved.length);
}
{
  // The answer failed: the general list.
  TE._reset();
  const k = ctx(T, { fail: true });
  TE.overviewCard(k.c, at(24, 12));
  await tick();
  check("the answer failed: the general list", text(find(TE.overviewCard(k.c, at(24, 12)), "stops")) === out.general);
  // Bought while the page was open (no longer a trial): gone.
  k.c.state.settings = { ...T, license_is_trial: false };
  check("bought while open: gone", TE.overviewCard(k.c, at(24, 13)) === null);
}
{
  // A window that fills the screen can't close a new tab: the site is named instead (trial_offer.js newTabOk).
  TE._reset();
  const old = { screen: globalThis.screen, w: globalThis.innerWidth, h: globalThis.innerHeight };
  globalThis.screen = { width: 1000, height: 800 }; globalThis.innerWidth = 1000; globalThis.innerHeight = 800;
  const card = TE.overviewCard(ctx(T).c, at(24, 12));
  check("a full-screen window: no new tab, the site named", !find(card, "buy") && text(find(card, "buy-text")) === "At padspan.traks.ca");
  globalThis.screen = old.screen; globalThis.innerWidth = old.w; globalThis.innerHeight = old.h;
}
check("the counters are the four words", JSON.stringify(TE.TRIAL_END_EVENTS) === JSON.stringify(["shown_week", "shown_day", "buy", "no_thanks"]));

// ── panel.js's _trialEndCard, lifted and run with the scope panel.js gives it ─
{
  const src = readFileSync(join(WWW, "panel.js"), "utf8");
  const m = /^\s{2}_trialEndCard\s*\(/m.exec(src);
  let body = "";
  if (m) {
    const start = src.indexOf("{", src.indexOf(")", m.index));
    let depth = 0;
    for (let j = start; j < src.length; j++) {
      if (src[j] === "{") depth++;
      else if (src[j] === "}" && !--depth) { body = src.slice(m.index, j + 1); break; }
    }
  }
  check("panel.js has _trialEndCard", !!body);
  const make = (TRIAL_END, wall = false) => new Function("TRIAL_END", "wallScreen", `return { ${body} };`)(TRIAL_END, () => wall);
  const host = (settings, extra = {}) => {
    const k = ctx(settings);
    return Object.assign({ state: k.c.state, _ctx: () => k.c, _k: k }, extra);
  };
  const realOverview = TE.overviewCard;
  // The module's own card at a fixed moment (the panel passes none: it is the real clock there).
  const FIXED = { ...TE, overviewCard: (c) => realOverview(c, at(24, 12)) };
  TE._reset();
  let h = host(T);
  const card = make(FIXED)._trialEndCard.call(h);
  check("panel: shows and takes the one-card slot", !!card && h._overviewCardShown === true && h._trialEndVisible === true);
  check("panel: keeps it on the next draw of this page", !!make(FIXED)._trialEndCard.call(h));
  TE._reset();
  h = host(T, { _overviewCardShown: true });
  check("panel: waits when another card has this page load", make(FIXED)._trialEndCard.call(h) === null && !h._k.saved.length);
  TE._reset();
  h = host(T);
  check("panel: never on a wall screen", make(FIXED, true)._trialEndCard.call(h) === null && !h._k.saved.length);
  TE._reset();
  h = host(T); h.state.kioskMode = true;
  check("panel: never on a kiosk", make(FIXED)._trialEndCard.call(h) === null);
  TE._reset();
  h = host(T); h.state.dataMode = "sample";
  check("panel: never in sample mode", make(FIXED)._trialEndCard.call(h) === null);
  check("panel: the module not loaded, nothing", make(null)._trialEndCard.call(host(T)) === null);
  const chain = /const _ms = this\._trialEndCard\(\) \|\| this\._launchPriceCard\(\)/.test(src);
  check("panel: first in the Overview's chain, before the generic pitches", chain);
}

// Every sentence, for the owner's approval (tests/test_trial_end.py prints none; it reads them here).
out.texts_week_before = TE.cardTexts(T, "week", { furnish: 23, fixture_shapes: 12, audio: 1, showcase: 1 }, Date.parse("2026-12-10T20:00:00Z"));
out.texts_day_after = TE.cardTexts(T, "day", {}, Date.parse("2026-12-27T18:00:00Z"));

process.stdout.write(JSON.stringify({ checks, failures, out }) + "\n", () => process.exit(failures.length ? 1 : 0));
