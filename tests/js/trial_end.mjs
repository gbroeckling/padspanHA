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
// The trial key's own date: Sunday December 13, 2026 at 15:00 local time. Pro keeps working through the 14 grace days
// every key gets, until Sunday December 27 at 15:00 (the backend's pro_stops_at, the moment the Pro gate turns off).
const END = new Date(2026, 11, 13, 15, 0).getTime();
const STOP = END + 14 * DAY;
const T = Object.freeze({ tier: "pro", edition: "full", free_basics: true, license_is_trial: true, pro_has_key: true,
  pro_active: true, pro_days_left: 3, pro_ends_at: new Date(END).toISOString(), pro_stops_at: new Date(STOP).toISOString(),
  trial_end_week_done: false, trial_end_day_done: false, trial_end_no_thanks: false });
const at = (d, h) => new Date(2026, 11, d, h, 0).getTime();
const without = (k) => { const s = { ...T }; delete s[k]; return s; };
const fmt = (ms) => new Date(ms).toLocaleDateString("en", { weekday: "long", month: "long", day: "numeric" });
const clock = (ms) => new Date(ms).toLocaleTimeString("en", { hour: "numeric", minute: "2-digit" });

// ── When: by the trial key's own date ────────────────────────────────────────
{
  const due = (s, now) => TE.trialEndDue(s, now);
  check("not a trial: a bought key, or none", due({ ...T, license_is_trial: false }, at(10, 12)) === null && due({ ...T, pro_has_key: false }, at(10, 12)) === null);
  check("more than 7 days before the key's date: nothing", due(T, END - 8 * DAY) === null && due(T, END - TE.WEEK_MS - 1) === null);
  check("the week: from exactly 7 days before the key's date", due(T, END - TE.WEEK_MS) === "week" && due(T, at(10, 12)) === "week");
  check("the evening before the key's date is still the week", due(T, at(12, 23)) === "week");
  check("the day card on the key's date, from its first minute, before and after the key's moment",
    due(T, at(13, 0) + 60000) === "day" && due(T, at(13, 14)) === "day" && due(T, at(13, 16)) === "day");
  check("the day card in the grace days after a missed week (an install that updated late)",
    due(T, at(20, 12)) === "day" && due({ ...T, pro_days_left: -7 }, at(20, 12)) === "day" && due(T, at(27, 14)) === "day");
  check("nothing after the switch-off (at the moment and after), nor once Pro is off",
    due(T, STOP) === null && due(T, STOP + H) === null && due({ ...T, pro_active: false }, at(20, 12)) === null);
  const MID = new Date(2026, 11, 14, 0, 0).getTime();          // a key ending at midnight: its date is the day before
  const mid = { ...T, pro_ends_at: new Date(MID).toISOString(), pro_stops_at: new Date(MID + 14 * DAY).toISOString() };
  check("a key ending at midnight: the day before is its date", due(mid, at(13, 10)) === "day" && due(mid, at(12, 10)) === "week"
    && TE.lastDay(MID).getDate() === 13);
  check("flags: the week's saved, the week shows nothing, the key's date still shows",
    due({ ...T, trial_end_week_done: true }, at(10, 12)) === null && due({ ...T, trial_end_week_done: true }, at(13, 9)) === "day");
  check("flags: the day's saved, nothing on the key's date or in the grace days",
    due({ ...T, trial_end_week_done: true, trial_end_day_done: true }, at(13, 9)) === null && due({ ...T, trial_end_day_done: true }, at(20, 9)) === null);
  check("No thanks on the week keeps the day card away, on the key's date and in the grace days",
    due({ ...T, trial_end_week_done: true, trial_end_no_thanks: true }, at(13, 9)) === null
    && due({ ...T, trial_end_week_done: true, trial_end_no_thanks: true }, at(20, 9)) === null);
  check("an older backend: no key date, no stop moment, or a flag missing, is never due",
    due(without("pro_ends_at"), at(10, 12)) === null && due(without("pro_stops_at"), at(10, 12)) === null
    && due(without("trial_end_week_done"), at(10, 12)) === null && due(without("trial_end_no_thanks"), at(13, 9)) === null
    && due({ ...T, pro_ends_at: "soon" }, at(10, 12)) === null && due(null, at(10, 12)) === null);
  check("an extended trial (its dates moved on) shows nothing",
    due({ ...T, pro_ends_at: new Date(END + 60 * DAY).toISOString(), pro_stops_at: new Date(STOP + 60 * DAY).toISOString() }, at(10, 12)) === null);
}

// ── The three titles and the "keeps working until" line ─────────────────────
{
  out.title_before = TE.titleText(T, at(10, 12));
  out.title_on = TE.titleText(T, at(13, 9));
  out.title_after = TE.titleText(T, at(20, 12));
  check("before the key's date: ends on it", out.title_before === `Your PadSpan Pro trial ends on ${fmt(END)}`, out.title_before);
  check("on the key's date: ends today (before and after its moment)", out.title_on === "Your PadSpan Pro trial ends today"
    && TE.titleText(T, at(13, 20)) === out.title_on, out.title_on);
  check("after it, in the grace days: ended on it", out.title_after === `Your PadSpan Pro trial ended on ${fmt(END)}`, out.title_after);
  out.until_before = TE.untilText(T, at(10, 12), "X");
  check("until the day the Pro gate turns off", out.until_before === `Pro keeps working until ${fmt(STOP)}. Then these stop: X.`, out.until_before);
  check("the day before it: still its date", TE.untilText(T, at(26, 22), "X") === out.until_before);
  const time = clock(STOP);
  out.until_today = TE.untilText(T, at(27, 9), "X");
  check("on that day: the time it turns off, today", out.until_today === `Pro keeps working until ${time} today. Then these stop: X.`, out.until_today);
  const M = new Date(2026, 11, 28, 0, 0).getTime();            // turns off at midnight: all of today still works
  const m = { ...T, pro_stops_at: new Date(M).toISOString() };
  out.until_midnight = TE.untilText(m, at(27, 9), "X");
  check("turning off at midnight: until the end of today", out.until_midnight === "Pro keeps working until the end of today. Then these stop: X.", out.until_midnight);
  check("turning off at midnight, the day before: until that last day", TE.untilText(m, at(26, 9), "X") === `Pro keeps working until ${fmt(M - 1)}. Then these stop: X.`);
}

// ── What it names ───────────────────────────────────────────────────────────
{
  const used = { used: { furnish: 23, fixture_shapes: 12, audio: 1, showcase: 1, locate: 1 } };
  const mine = TE.namedItems(T, used);
  check("this house's own: at most four, most significant first", JSON.stringify(mine.map(i => i.id)) === JSON.stringify(["furnish", "fixture_shapes", "audio", "showcase"]), JSON.stringify(mine));
  out.mine = TE.cardTexts(T, used, at(10, 12)).stops;
  check("this house's own words, with their counts", out.mine === `Pro keeps working until ${fmt(STOP)}. Then these stop: Furnish (23 pieces of furniture), fixture shapes on 12 lights, Audio and Showcase.`, out.mine);
  out.one = TE.cardTexts(T, { used: { furnish: 1 } }, at(10, 12)).stops;
  check("one piece, said as one", out.one === `Pro keeps working until ${fmt(STOP)}. Then these stop: Furnish (1 piece of furniture).`, out.one);
  out.general = TE.cardTexts(T, {}, at(10, 12)).stops;
  check("nothing known: the general list, proPitch's own (PRO_LAPSE_LIST)",
    JSON.stringify(TE.namedItems(T, {}).map(i => i.id)) === JSON.stringify(ED.PRO_LAPSE_LIST.map(i => i.id)), out.general);
  const bright = TE.namedItems({ ...T, edition: "bright" }, {}).map(i => i.id);
  check("a Bright build's general list names only what it shows", !bright.includes("locate") && !bright.includes("forensics") && bright.includes("furnish"), bright);
  check("every word has its words", [...TE.USED_WORDS, ...ED.PRO_LAPSE_LIST.map(i => i.id)].every(w => TE.phrase(w, 0) && TE.phrase(w, 3)));
  // The free basics (placing lights, the plain wall screen, the 3D house's basics) are never named: a word for them
  // (a newer or a wrong backend) is dropped, and neither list holds one.
  const free = TE.cardTexts(T, { used: { placement: 9, wall: 1, house_3d: 1, house3d: 1, lights: 4 } }, at(10, 12)).stops;
  check("free basics: an unknown word names nothing, the general list instead", free === out.general, free);
  const FREE_IDS = ["placement", "placing", "wall", "wall_screen", "house_3d", "house3d", "live_aboard"];
  check("free basics: in neither list", !TE.USED_WORDS.some(w => FREE_IDS.includes(w)) && !ED.PRO_LAPSE_LIST.some(i => FREE_IDS.includes(i.id)));
  const all = TE.USED_WORDS.concat(ED.PRO_LAPSE_LIST.map(i => i.id)).map(w => TE.phrase(w, 2)).join(" | ");
  check("free basics: no words for them", !/placing|placement|plain wall|Live Aboard|wall screen,|\bthe 3D house\b(?! )/i.test(all.replace("people in the 3D house", "")), all);
  check("the answer not in yet: no list line", TE.cardTexts(T, null, at(10, 12)).stops === "");
}

// ── The price, both sides of December 16 ────────────────────────────────────
{
  const before = Date.parse("2026-12-10T20:00:00Z"), after = Date.parse("2026-12-20T20:00:00Z");
  out.price_before = TE.priceText(before);
  out.price_after = TE.priceText(after);
  check("until December 15: a year or Pro for life, from editions.js",
    out.price_before === `PadSpan Pro is ${ED.withAbout(ED.proPrice(before))}, or ${ED.withAbout(ED.PRO_LIFETIME_FULL_PRICE)} once for life (sold until December 15).`
    && out.price_before === "PadSpan Pro is $45 CAD/year (about €29 / US$31), or $168 CAD (about €108 / US$117) once for life (sold until December 15).", out.price_before);
  // From December 16 until Boxing Day: two years or a year, and Boxing Day's lifetime said ahead (the owner, 2026-12-03).
  check("from December 16: two years or a year, Boxing Day said ahead",
    out.price_after === `PadSpan Pro is ${ED.withAbout(ED.PRO_PASS_PRICE)} for two years, or ${ED.withAbout(ED.proPrice(after))}. Pro for life comes back for one day: Boxing Day (December 26), ${ED.withAbout(ED.PRO_LIFETIME_BOXING_PRICE)}, once.`
    && out.price_after === "PadSpan Pro is $85 CAD (about €55 / US$59) for two years, or $49 CAD/year (about €32 / US$34). Pro for life comes back for one day: Boxing Day (December 26), $99 CAD (about €64 / US$69), once.", out.price_after);
  const PASS = Date.parse(ED.PRO_PASS_FROM);
  check("the switch is editions.js's moment", /sold until December 15/.test(TE.priceText(PASS - 1)) && !/sold until/.test(TE.priceText(PASS)));
  const AFTER = Date.parse(ED.BOXING_DAY_UNTIL);
  check("after Boxing Day: two years or a year, no lifetime", TE.priceText(AFTER) === "PadSpan Pro is $85 CAD (about €55 / US$59) for two years, or $49 CAD/year (about €32 / US$34)."
    && !/life/.test(TE.priceText(AFTER)), TE.priceText(AFTER));
  // Pro for life on sale again for good (the owner, 2026-12-31): from editions.js's moment the year, two years and life.
  const USED_EARLY = { used: { furnish: 23 } };
  const LIFE = Date.parse(ED.PRO_LIFETIME_FROM);
  out.price_standing = TE.priceText(LIFE);
  check("from PRO_LIFETIME_FROM: the year, two years and Pro for life, from editions.js",
    out.price_standing === `PadSpan Pro is ${ED.withAbout(ED.proPrice(LIFE))}, ${ED.withAbout(ED.PRO_PASS_PRICE)} for two years, or ${ED.withAbout(ED.PRO_LIFETIME_PRICE)} once, for life.`
    && TE.priceText(LIFE + 90 * 86400e3) === out.price_standing && !/life/.test(TE.priceText(LIFE - 1))
    && TE.cardTexts(T, USED_EARLY, LIFE).price === out.price_standing, out.price_standing);
}

// ── The card, run ───────────────────────────────────────────────────────────
function ctx(settings, { admin = true, state = {}, used = { furnish: 23, fixture_shapes: 12, audio: 1, showcase: 1 }, general = undefined, fail = false } = {}) {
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
        return fail ? Promise.reject(new Error("no")) : Promise.resolve(general ? { used, general } : { used });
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
  const now = at(10, 12);
  const k = ctx(T);
  const card = TE.overviewCard(k.c, now);
  check("week: shown to an administrator in live data", !!card, "no card");
  out.week_title = text(find(card, "title"));
  check("week: the title names the key's date in the reader's locale", out.week_title === `Your PadSpan Pro trial ends on ${fmt(END)}`, out.week_title);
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
  check("after No thanks, the key's date and the grace days show nothing", TE.overviewCard(ctx({ ...T, trial_end_week_done: true, trial_end_no_thanks: true }).c, at(13, 9)) === null
    && TE.overviewCard(ctx({ ...T, trial_end_week_done: true, trial_end_no_thanks: true }).c, at(20, 9)) === null);
}
{
  TE._reset();
  const k = ctx(T);
  const card = TE.overviewCard(k.c, at(10, 12));
  find(card, "close").click();
  check("✕: gone for this page, nothing more saved or counted", TE.overviewCard(k.c, at(10, 12)) === null
    && k.saved.length === 1 && JSON.stringify(k.events) === JSON.stringify(["trial_end_card:shown_week"]));
  TE._reset();
  const d = ctx({ ...T, trial_end_week_done: true });
  const day = TE.overviewCard(d.c, at(13, 9));
  out.day_title = text(find(day, "title"));
  check("closed without an answer: the key's date still shows, once", !!day && out.day_title === "Your PadSpan Pro trial ends today"
    && JSON.stringify(d.saved) === JSON.stringify([{ trial_end_day_done: true }]) && JSON.stringify(d.events) === JSON.stringify(["trial_end_card:shown_day"]), out.day_title);
  TE._reset();
  check("the day's flag saved: never again", TE.overviewCard(ctx({ ...T, trial_end_week_done: true, trial_end_day_done: true }).c, at(13, 10)) === null);
  TE._reset();
  const late = ctx(T);                                           // updated after the week: one card, in the grace days
  const g = TE.overviewCard(late.c, at(20, 12));
  check("a missed week: one card in the grace days, said as ended", !!g && text(find(g, "title")) === `Your PadSpan Pro trial ended on ${fmt(END)}`
    && JSON.stringify(late.saved) === JSON.stringify([{ trial_end_day_done: true }]) && JSON.stringify(late.events) === JSON.stringify(["trial_end_card:shown_day"]));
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
    check(`never: ${name}, nothing saved or asked`, TE.overviewCard(k.c, at(10, 12)) === null && !k.saved.length && !k.asked.length && !k.events.length);
  }
  TE._reset();
  const w = ctx(T);
  check("never: a wall screen (the panel's own test, passed in)", TE.overviewCard(w.c, at(10, 12), { kiosk: true }) === null && !w.saved.length);
}
{
  // The answer failed: the general list.
  TE._reset();
  const k = ctx(T, { fail: true });
  TE.overviewCard(k.c, at(10, 12));
  await tick();
  check("the answer failed: the general list", text(find(TE.overviewCard(k.c, at(10, 12)), "stops")) === out.general);
  // Bought while the page was open (no longer a trial): gone.
  k.c.state.settings = { ...T, license_is_trial: false };
  check("bought while open: gone", TE.overviewCard(k.c, at(10, 13)) === null);
}
{
  // A window that fills the screen can't close a new tab: the site is named instead (trial_offer.js newTabOk).
  TE._reset();
  const old = { screen: globalThis.screen, w: globalThis.innerWidth, h: globalThis.innerHeight };
  globalThis.screen = { width: 1000, height: 800 }; globalThis.innerWidth = 1000; globalThis.innerHeight = 800;
  const card = TE.overviewCard(ctx(T).c, at(10, 12));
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
  const FIXED = { ...TE, overviewCard: (c) => realOverview(c, at(10, 12)) };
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
  // Beside Getting started (setup not finished): Getting started claims the slot on every draw, which the trial's end
  // card alone does not wait for; every other card still does.
  TE._reset();
  h = host(T, { _overviewCardShown: true });
  const beside = make(FIXED)._trialEndCard.call(h, true);
  check("panel: beside Getting started it shows although the slot is claimed", !!beside && h._k.saved.length === 1);
  TE._reset();
  h = host(T, { _overviewCardShown: true });
  check("panel: in the line of cards it still waits for the slot", make(FIXED)._trialEndCard.call(h) === null);
  const gsAt = src.indexOf('if (_setupKnown && !_onboardingDone && !_allDone && _posKnown && _ss && !this.state._onboardingDismissed');
  const gs = gsAt < 0 ? "" : src.slice(gsAt, src.indexOf('const bar = el("div",{"data-getting-started":"card"', gsAt));
  const callAt = gs.indexOf("const _trialEnd = this._trialEndCard(true);"), claimAt = gs.indexOf("this._overviewCardShown = true;");
  check("panel: Getting started draws the trial's end card before it takes the slot, and only that card",
    callAt > 0 && claimAt > callAt && gs.includes("if (_trialEnd) frag.appendChild(_trialEnd);")
    && !/_launchPriceCard|_addonSaleCard|_freeHouseCard|_trialMilestoneCard|_proInviteOverviewCard|_testerOverviewCard/.test(gs), gs.slice(0, 300));
  // After Skip setup the update banner or the usage report's ask may hold the slot: the trial's end card, once up on
  // this page, stays up beside them; nothing else in the line does.
  check("panel: a trial's end card already up stays up beside the update banner and the report's ask",
    src.includes("if ((!_new && !_ask || this._trialEndVisible) && _setupKnown && _posKnown) {"));
  const chain = /const _ms = this\._trialEndCard\(\) \|\| this\._launchPriceCard\(\)/.test(src);
  check("panel: first in the Overview's chain, before the generic pitches", chain);
}

// ── The price on both sides of December 16, on the day the card shows ───────
{
  const k = ctx(T);
  TE._reset();
  const week = TE.overviewCard(k.c, at(10, 12));      // Dec 10: lifetime still sold
  check("a card shown December 10: a year or Pro for life", text(find(week, "price")) === "PadSpan Pro is $45 CAD/year (about €29 / US$31), or $168 CAD (about €108 / US$117) once for life (sold until December 15).");
  TE._reset();
  const day = TE.overviewCard(ctx({ ...T, trial_end_week_done: true }).c, at(20, 12));   // Dec 20, in the grace days
  check("a card shown December 20: two years or a year, Boxing Day said ahead", text(find(day, "price")) === "PadSpan Pro is $85 CAD (about €55 / US$59) for two years, or $49 CAD/year (about €32 / US$34). Pro for life comes back for one day: Boxing Day (December 26), $99 CAD (about €64 / US$69), once.");
}

// Every sentence of the three cards, for the owner's approval (tests/test_trial_end.py holds them).
const USED = { used: { furnish: 23, fixture_shapes: 12, audio: 1, showcase: 1 } };
out.texts_week = TE.cardTexts(T, USED, at(10, 12));
out.texts_day = TE.cardTexts(T, USED, at(13, 12));
out.texts_grace = TE.cardTexts(T, {}, at(20, 12));
out.texts_last = TE.cardTexts(T, USED, at(27, 9));
out.dates = { key: fmt(END), stop: fmt(STOP), stop_time: clock(STOP) };

// ── An add-on key kept aside for the trial (license_addons_kept) ────────────
{
  const K = { ...T, license_addons_kept: true };
  // The backend's general list without what the kept key (Presence insights here) brings back.
  const answer = { used: {}, general: ["fixture_shapes", "showcase", "editor_3d", "furnish", "people_3d", "wall_dim"] };
  const ids = TE.namedItems(K, answer).map(i => i.id);
  check("kept key: the general list is the backend's, nothing it brings back named",
    JSON.stringify(ids) === JSON.stringify(answer.general) && !ids.includes("locate") && !ids.includes("forensics"), ids);
  check("kept key, the answer failed: nothing named, no list line", TE.namedItems(K, {}).length === 0 && TE.cardTexts(K, {}, at(10, 12)).stops === "");
  check("no kept key, the answer failed: the general list", TE.namedItems(T, {}).length === ED.PRO_LAPSE_LIST.length);
  out.kept_before = TE.cardTexts(K, USED, at(10, 12)).stops;
  out.kept_on = TE.cardTexts(K, USED, at(13, 9)).stops;
  out.kept_after = TE.cardTexts(K, USED, at(20, 9)).stops;
  const L = "Furnish (23 pieces of furniture), fixture shapes on 12 lights, Audio and Showcase";
  // The owner's words (2026-12-03): the switch-off moment as the latest, never as a promise of the grace days.
  check("kept key, on or before the key's date: by the switch-off day at the latest",
    out.kept_before === `When it ends, these stop by ${fmt(STOP)} at the latest: ${L}.` && out.kept_on === out.kept_before, out.kept_before);
  check("kept key, after the key's date: at any time now, by the switch-off day at the latest",
    out.kept_after === `These can stop at any time now, and by ${fmt(STOP)} at the latest: ${L}.`, out.kept_after);
  out.kept_last = TE.cardTexts(K, USED, at(27, 9)).stops;
  check("kept key, on the switch-off day: by its time today at the latest",
    out.kept_last === `These can stop at any time now, and by ${clock(STOP)} today at the latest: ${L}.`, out.kept_last);
  const KM = { ...K, pro_stops_at: new Date(new Date(2026, 11, 28, 0, 0).getTime()).toISOString() };
  out.kept_midnight = TE.cardTexts(KM, USED, at(27, 9)).stops;
  check("kept key, switching off at midnight: by the end of today at the latest",
    out.kept_midnight === `These can stop at any time now, and by the end of today at the latest: ${L}.`, out.kept_midnight);
  const G = TE.cardTexts(K, answer, at(20, 9)).stops;
  check("kept key, the general (filtered) list: the same words",
    G === `These can stop at any time now, and by ${fmt(STOP)} at the latest: fixture shapes, Showcase, the 3D editor, Furnish, people in the 3D house and the wall screen's night dimming.`, G);
  check("without a kept key the switch-off day stays", TE.cardTexts(T, USED, at(20, 9)).stops === `Pro keeps working until ${fmt(STOP)}. Then these stop: ${L}.`);
}

// ── Forensics is never this house's own ─────────────────────────────────────
check("Forensics is not a used word (a trial switches it on itself)", !TE.USED_WORDS.includes("forensics"));
check("a 'forensics' word from the backend names nothing of its own", JSON.stringify(TE.namedItems(T, { used: { forensics: 3 } }).map(i => i.id)) === JSON.stringify(ED.PRO_LAPSE_LIST.map(i => i.id)));

// ── A page left open from the week into the key's date ──────────────────────
{
  TE._reset();
  const k = ctx(T);
  const w = TE.overviewCard(k.c, at(12, 20));
  await tick();
  check("open in the week: the week card", text(find(w, "title")) === `Your PadSpan Pro trial ends on ${fmt(END)}` && k.c.state.settings.trial_end_week_done === true);
  const d = TE.overviewCard(k.c, at(13, 9));                     // the same page, the next morning
  await tick();
  check("still open on the key's date: the day card, saved and counted", !!d && text(find(d, "title")) === "Your PadSpan Pro trial ends today"
    && JSON.stringify(k.saved) === JSON.stringify([{ trial_end_week_done: true }, { trial_end_day_done: true }])
    && JSON.stringify(k.events) === JSON.stringify(["trial_end_card:shown_week", "trial_end_card:shown_day"]), JSON.stringify([k.saved, k.events]));
  const again = TE.overviewCard(k.c, at(13, 10));
  check("…and only once", !!again && k.saved.length === 2 && k.events.length === 2);
  TE._reset();
  const n = ctx(T);
  find(TE.overviewCard(n.c, at(12, 20)), "no").click();
  await tick();
  check("No thanks in the week, the page left open: no day card", TE.overviewCard(n.c, at(13, 9)) === null && !n.events.includes("trial_end_card:shown_day"));
  TE._reset();
  const x = ctx(T);
  find(TE.overviewCard(x.c, at(12, 20)), "close").click();
  await tick();
  check("✕ in the week, the page left open: the day card still comes", !!TE.overviewCard(x.c, at(13, 9)) && x.events.includes("trial_end_card:shown_day"));
}

// ── German: the card's words from i18n/de, the price never in English ───────
{
  const { readFileSync: rf } = await import("node:fs");
  const { fileURLToPath } = await import("node:url");
  const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (u) => {
    try { return { ok: true, json: async () => JSON.parse(rf(fileURLToPath(String(u).split("?")[0]), "utf8")) }; }
    catch (_) { return { ok: false }; }
  };
  // The groups the panel itself asks for (panel.js _loadPanelLanguage), so the words other screens translate are in too.
  const panelSrc = rf(join(WWW, "panel.js"), "utf8");
  const GROUPS = JSON.parse(/_loadPanelLanguage\(\)\{[\s\S]*?useLanguage\(this\._hass, (\[[^\]]*\])\)/.exec(panelSrc)[1]);
  check("the panel's own group list, tips among them", GROUPS.length > 30 && GROUPS.includes("tips") && GROUPS.includes("features"), GROUPS);
  const lang = await I.useLanguage({ locale: { language: "de" } }, GROUPS);
  check("German loads", lang === "de", lang);
  const before = TE.priceText(Date.parse("2026-12-10T20:00:00Z")), after = TE.priceText(Date.parse("2026-12-20T20:00:00Z"));
  out.de_price_before = before; out.de_price_after = after;
  out.de_price_standing = TE.priceText(Date.parse(ED.PRO_LIFETIME_FROM));
  check("German price until December 15: no English year", before === "PadSpan Pro kostet $45 CAD im Jahr (etwa 29 € / 31 US$) oder einmalig $168 CAD (etwa 108 € / 117 US$) für immer (erhältlich bis 15. Dezember).", before);
  check("German price from December 16: no English year", after === "PadSpan Pro kostet $85 CAD (etwa 55 € / 59 US$) für zwei Jahre oder $49 CAD im Jahr (etwa 32 € / 34 US$). Pro auf Lebenszeit gibt es noch einmal für einen Tag: am zweiten Weihnachtsfeiertag (26. Dezember), $99 CAD (etwa 64 € / 69 US$), einmalig.", after);
  const de = [TE.cardTexts(T, USED, at(10, 12)), TE.cardTexts(T, USED, at(13, 12)), TE.cardTexts(T, {}, at(20, 12)), TE.cardTexts(T, USED, at(27, 9))];
  out.de = de;
  const all = de.map(x => Object.values(x).join(" ")).join(" ");
  check("German: no English in the card's sentences", !/\/year|\bthese stop\b|\bkeeps working\b|\btrial ends\b|\bNothing is lost\b|\bNo thanks\b/.test(all), all);
  out.de_title = TE.titleText(T, at(10, 12));
  check("German: the dates in German", out.de_title === "Deine PadSpan Pro-Testphase endet am Sonntag, 13. Dezember"
    && TE.untilText(T, at(10, 12), "X").startsWith("Pro funktioniert noch bis Sonntag, 27. Dezember."), out.de_title);
  check("German: the list joined in German", TE.andList(["A", "B", "C"]) === "A, B und C");
  const K = { ...T, license_addons_kept: true };
  out.de_kept = [TE.untilText(K, at(10, 12), "X"), TE.untilText(K, at(20, 12), "X"), TE.untilText(K, at(27, 9), "X"),
    TE.untilText({ ...K, pro_stops_at: new Date(new Date(2026, 11, 28, 0, 0).getTime()).toISOString() }, at(27, 9), "X")];
  check("German: the kept-key lines", JSON.stringify(out.de_kept) === JSON.stringify([
    "Wenn sie endet, fällt Folgendes spätestens am Sonntag, 27. Dezember weg: X.",
    "Das kann jetzt jederzeit wegfallen, spätestens am Sonntag, 27. Dezember: X.",
    `Das kann jetzt jederzeit wegfallen, spätestens heute um ${new Date(STOP).toLocaleTimeString("de", { hour: "numeric", minute: "2-digit" })}: X.`,
    "Das kann jetzt jederzeit wegfallen, spätestens zum Ende des heutigen Tages: X."]), JSON.stringify(out.de_kept));
  // French and Dutch: their card is not translated yet, so every word on it is English, although the panel's other
  // groups translate some of the same words (they are loaded here as the panel loads them).
  const MIX = { used: { vacuum: 1, climate: 1, alarm: 1, locate: 1 } };
  const MIX_EN = `Pro keeps working until ${fmt(STOP)}. Then these stop: Robot vacuum, Climate & air quality, Alarm & security and Locate.`;
  for (const code of ["fr", "nl"]) {
    const got = await I.useLanguage({ locale: { language: code } }, GROUPS);
    const bites = ["Robot vacuum", "Climate & air quality", "Locate", "No thanks"].filter(w => I.t(w) !== w);
    check(`${code}: the panel's groups translate words the card has (the test bites)`, got === code && bites.length >= 3, bites);
    out[code] = TE.cardTexts(T, MIX, at(10, 12));
    check(`${code}: English throughout, the list, its "and" and the dates too`, out[code].stops === MIX_EN
      && out[code].title === `Your PadSpan Pro trial ends on ${fmt(END)}` && out[code].no === "No thanks" && out[code].buy === "Keep PadSpan Pro"
      && out[code].kept.startsWith("Nothing is lost") && out[code].price === "PadSpan Pro is $45 CAD/year (about €29 / US$31), or $168 CAD (about €108 / US$117) once for life (sold until December 15).", JSON.stringify(out[code]));
    TE._reset();
    const k = ctx(T, { used: MIX.used });
    TE.overviewCard(k.c, at(10, 12));
    await tick();
    const card = TE.overviewCard(k.c, at(10, 12));
    check(`${code}: the card drawn: its buttons and ✕ in English`, text(find(card, "no")) === "No thanks" && text(find(card, "buy")) === "Keep PadSpan Pro"
      && find(card, "close").getAttribute("title") === "Hide this" && text(find(card, "stops")) === MIX_EN, text(card));
    const old = { screen: globalThis.screen, w: globalThis.innerWidth, h: globalThis.innerHeight };
    globalThis.screen = { width: 1000, height: 800 }; globalThis.innerWidth = 1000; globalThis.innerHeight = 800;
    TE._reset();
    check(`${code}: on a full-screen window the site named in English`, text(find(TE.overviewCard(ctx(T).c, at(10, 12)), "buy-text")) === "At padspan.traks.ca");
    globalThis.screen = old.screen; globalThis.innerWidth = old.w; globalThis.innerHeight = old.h;
  }
  await I.useLanguage({ locale: { language: "en" } }, GROUPS);
  check("back in English: the price exactly editions.js's", TE.priceText(Date.parse("2026-12-10T20:00:00Z")) === "PadSpan Pro is $45 CAD/year (about €29 / US$31), or $168 CAD (about €108 / US$117) once for life (sold until December 15).");
  globalThis.fetch = realFetch;
}

process.stdout.write(JSON.stringify({ checks, failures, out }) + "\n", () => process.exit(failures.length ? 1 : 0));
