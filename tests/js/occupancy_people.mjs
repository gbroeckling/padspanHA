// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// RUN the occupancy card (overview.js) and the Occupancy tab (occupancy.js)
// against the estimator's real answer, and read what they print.
//
// The old tab printed "multiplier undefinedx → undefinedx", "Total BLE 0" and
// a history of "?" for months, because it read keys the backend never sent
// and nothing ever executed it with a real payload. So this executes both
// surfaces with the payload the Python estimator produces for the pinned
// house (tests/test_occupancy_people.py builds it, the pytest wrapper hands
// it over as JSON), then with a failing call, and requires the text to say
// what the number is and never say "undefined".
//
// usage: occupancy_people.mjs <views-dir> <estimate.json>
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const VIEWS_DIR = process.argv[2];
const ESTIMATE = process.argv[3];
if (!VIEWS_DIR || !ESTIMATE) { console.error("usage: occupancy_people.mjs <views-dir> <estimate.json>"); process.exit(2); }
install(globalThis);

const LIVE = JSON.parse(readFileSync(ESTIMATE, "utf8"));
const results = [];
let failed = 0;
function check(name, cond, detail = "") {
  results.push({ case: name, ok: !!cond });
  if (!cond) { failed++; console.error(`FAIL ${name}${detail ? ": " + detail : ""}`); }
}

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "id") n.id = v;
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

/** A ctx whose callWS answers from `answer` (a value, or a function of the message). */
function makeCtx(answer, settings = {}) {
  const modals = [], toasts = [], saved = [];
  const ctx = {
    hass: { states: {} },
    state: { settings, live: {}, maps: { list: [] }, model: {} },
    // errorText as the panel hands it (views/ui_error.js): a failure in plain words.
    helpers: { el, esc: s => String(s ?? ""), roomColor: () => "#52b788", errorText: (e) => String((e && e.message) || e) },
    actions: {
      callWS: async (msg) => (typeof answer === "function" ? answer(msg) : answer),
      openModal: (title, body, subtitle) => modals.push({ title, body, subtitle }),
      settingsSet: async (payload) => { saved.push(payload); return {}; },
    },
    toast: (m) => toasts.push(String(m)),
  };
  return { ctx, modals, toasts, saved };
}

const settle = () => new Promise(r => globalThis._realSetTimeout(r, 10));
const text = (n) => n.textContent;
const clean = (s) => !/undefined|NaN|\[object/.test(s);

// ── the overview card, as the source ships it ────────────────────────────────
const overviewSrc = readFileSync(join(VIEWS_DIR, "overview.js"), "utf8");
const start = overviewSrc.indexOf("  // ── People in building (clickable)");
const end = overviewSrc.indexOf("  // Put occupancy + companion on the same row");
if (start < 0 || end < 0) { console.error("card markers not found in overview.js — moved? update this harness"); process.exit(2); }
const cardBlock = overviewSrc.slice(start, end);
// overview.js's words come through views/i18n.js t()/tn(): the module itself, in English.
const { t: I18N_T, tn: I18N_TN } = await import(pathToFileURL(join(VIEWS_DIR, "i18n.js")).href);
const buildCard = new Function("el", "ctx", "section", "document", "t", "tn", cardBlock + "\n  return occCard;");

async function card(answer) {
  const { ctx, modals, toasts } = makeCtx(answer);
  const section = el("div");
  const node = buildCard(el, ctx, section, document, I18N_T, I18N_TN);
  await settle();
  return { node, section, modals, toasts, txt: text(node) };
}

{
  const c = await card(LIVE);
  check("card: mounted into the section", c.section.children.includes(c.node));
  check("card: says what the number is", c.txt.includes("People in building") && c.txt.includes("people"));
  check("card: shows the estimate", c.txt.includes(String(LIVE.total_estimate)));
  check("card: shows the range only when it is real", LIVE.total_low !== LIVE.total_high
    ? c.txt.includes(`${LIVE.total_low}–${LIVE.total_high}`)
    : !c.txt.includes("–"), c.txt);
  check("card: names the people and the room that places one", c.txt.includes("Living Room") && c.txt.includes("Jordan"));
  check("card: marks an assumed room as assumed", c.txt.includes("Jordan · Bedroom (assumed)"), c.txt);
  check("card: says who is not placed by a device", c.txt.includes("Jordan not placed by a device"), c.txt);
  check("card: says a phone was heard", c.txt.includes("1 phone heard"));
  check("card: names the sensed rooms", c.txt.includes("sensors: Living Room, Bedroom"));
  check("card: counts the tagged things as things", c.txt.includes("5 tagged things seen, not people"));
  check("card: prints no undefined", clean(c.txt), c.txt);

  c.node.click();
  await settle();
  check("modal: opened with the people title", c.modals.length === 1 && c.modals[0].title === "People in building", JSON.stringify(c.modals.map(m => m.title)));
  const body = c.modals[0] ? text(c.modals[0].body) : "";
  check("modal: has the sections", ["Counted", "Rooms with evidence", "How", "Seen, not people (5)"].every(s => body.includes(s)), body);
  check("modal: lists the truck once, as a thing", (body.match(/\bBronco\b/g) || []).length === 1, body);
  check("modal: explains the unknown count", body.includes("0 unknown people beyond the known"), body);
  check("modal: names the held-on sensor", body.includes("binary_sensor.alarm_di1"), body);
  check("modal: prints no undefined", clean(body), body);
}

// The day's count (visitor_log.py): different people over the last 24 hours.
{
  const c0 = await card(LIVE);
  check("card: no day line while counting is off (no day's count)", LIVE.visitors_24h === null && !c0.txt.includes("Different people"), c0.txt);
  const nowS = Date.now() / 1000;
  const day = { ...LIVE, visitors_24h: { building: 20, building_low: 16, building_high: 28, background: 7.4, noise: 3, beyond: 12,
    known: ["Alex", "Jordan"], phones: 65, household: 2, since: nowS - 86400, full_day: true, at_least: 23, up_to: 52,
    most: 29, most_at: nowS - 600, counted: null, counted_at: null, scale: 2, scale_low: 1.5, scale_high: 2.9, scale_by: null,
    scale_count: null, scale_at: null, total: null, total_at: null } };
  const c = await card(day);
  check("card: how many came, as a range", c.txt.includes("Different people, last 24 h") && c.txt.includes("at least 23, up to 52")
    && c.txt.includes("at least: the most held for a quarter of an hour, at the low end, at "), c.txt);
  check("card: says what the upper end is", c.txt.includes("up to: by the count's rises, at the high end"), c.txt);
  // While different people are counted, the others are the devices' count, not one a room ("+1 unknown phone · room").
  // Only the devices' own share, and a sensed room's "someone" only as far as it raised the total past it: the line
  // never adds up to more than the number.
  const crowdCard = await card({ ...day, unknown: 49, total_estimate: (LIVE.known || 0) + 49,
    visitors_24h: { ...day.visitors_24h, building: (LIVE.known || 0) + 48 },
    people: [...(LIVE.people || []), { name: "Unknown phone", kind: "unknown", room: "Den" },
             { name: "Someone", kind: "unknown", room: "Pantry", via: "occupancy sensor" },
             { name: "Someone", kind: "unknown", room: "Office", via: "occupancy sensor" }] });
  check("card: who is the devices' count, not one a room", crowdCard.txt.includes("+48 by the phones and watches heard")
    && !crowdCard.txt.includes("unknown phone · Den") && crowdCard.txt.includes("someone · Pantry")
    && !crowdCard.txt.includes("someone · Office"), crowdCard.txt);
  const noSensed = await card({ ...day, unknown: 48, total_estimate: (LIVE.known || 0) + 48,
    visitors_24h: { ...day.visitors_24h, building: (LIVE.known || 0) + 48 },
    people: [...(LIVE.people || []), { name: "Someone", kind: "unknown", room: "Pantry", via: "occupancy sensor" }] });
  check("card: no sensed room beyond the total", noSensed.txt.includes("+48 by the phones and watches heard")
    && !noSensed.txt.includes("someone · Pantry"), noSensed.txt);
  check("card: no range of the count here (the details')", !c.txt.includes("possibly"), c.txt);
  check("card: says what each device stands for, Android on the card",
    c.txt.includes("Each phone or watch heard beyond the house's own stands for about 2 people: most Android phones stay silent."), c.txt);
  check("card: no count named without a real count", !c.txt.includes("by your count"), c.txt);
  check("card: the day prints no undefined", clean(c.txt), c.txt);
  c.node.click();
  await settle();
  const body = c.modals[0] ? text(c.modals[0].body) : "";
  check("modal: the day's section", body.includes("2 known people: Alex, Jordan") && body.includes("Android")
    && body.includes("The house's own phones and watches nobody claims (about 7 at its quiet times) are taken off first.")
    && !body.includes("65 phones"), body);
  check("modal: the range, each end said", body.includes("at least 23, up to 52")
    && body.includes("At least is the most in the building that held for a quarter of an hour, read at the low end of what each device heard stands for (1.5 people)")
    && body.includes("the real number is usually at or above it")
    && body.includes("It is never below a count you recorded.") && body.includes("The most at once, estimated: about 29 at ")
    && body.includes("Up to: everyone the count's rises show came (each rise after it fell), read at the high end (2.9 people a device)")
    && body.includes("People who leave while others arrive keep the count level, so it does not see them"), body);
  check("modal: no undo without a count's scale", !body.includes("Use the default again"), body);
  check("modal: each device's people, until a count", body.includes("stands for about 2 people: most Android phones are not heard")
    && body.includes("Record how many are here at the busiest moment, and your count takes over."), body);
  check("modal: the total's entry, while the day is counted", body.includes("After an event: how many different people came in all.")
    && body.includes("Came in all:"), body);
  check("modal: the day prints no undefined", clean(body), body);

  // A count of how many were here at a busy moment scales the count and is the lower end; one of how many came in
  // all is the upper end.
  const counted = { ...day, visitors_24h: { ...day.visitors_24h, at_least: 40, up_to: 80, counted: 80, counted_at: nowS - 300,
    scale: 3.1, scale_low: 2.4, scale_high: 3.8, scale_by: "count", scale_count: 40, scale_at: nowS - 7200, total: 80,
    total_at: nowS - 300 } };
  const cs = await card(counted);
  check("card: the lower end by the real count, labelled", cs.txt.includes("at least 40, up to 80")
    && cs.txt.includes("at least: your count of 80 at ") && cs.txt.includes("up to: your count of how many came, and whoever came after it")
    && cs.txt.includes("stands for 3.1 people, by your count."), cs.txt);
  cs.node.click();
  await settle();
  const bs = cs.modals[0] ? text(cs.modals[0].body) : "";
  check("modal: the counts said", bs.includes("Your count of 80 at ") && bs.includes(" is the lower end.")
    && bs.includes("Up to: your count of 80 who came in all, at ") && bs.includes("stands for 3.1 people, by your count of 40 at "), bs);
  check("modal: the counted day prints no undefined", clean(bs), bs);
  const kept = await card({ ...day, visitors_24h: { ...day.visitors_24h, scale: 2.6, scale_by: "kept", scale_at: nowS - 5 * 86400 } });
  kept.node.click();
  await settle();
  const bk = kept.modals[0] ? text(kept.modals[0].body) : "";
  check("modal: a kept scale says so, and when", bk.includes("stands for 2.6 people, by your count at a busy moment on "), bk);
  // In counting's first quarter of an hour there is no held count yet.
  const early = await card({ ...day, visitors_24h: { ...day.visitors_24h, at_least: 0, most: null, most_at: null } });
  check("card: nothing held in counting's first quarter of an hour, said", early.txt.includes("at least 0, up to 52")
    && early.txt.includes("at least: from a quarter of an hour after counting began, the most in the building"), early.txt);

  const young = await card({ ...day, visitors_24h: { ...day.visitors_24h, full_day: false, since: nowS - 1200 } });
  check("card: a young log says since when", young.txt.includes("Different people since "), young.txt);
  const begun = new Date((nowS - 30 * 3600) * 1000);         // always an earlier day
  const yday = await card({ ...day, visitors_24h: { ...day.visitors_24h, full_day: false, since: nowS - 30 * 3600 } });
  const dayWord = begun.toLocaleDateString([], { month: "short", day: "numeric" });
  check("card: a log begun on an earlier day says the day", yday.txt.includes("Different people since " + dayWord), yday.txt);
  check("card: a log begun today says only the time", !young.txt.includes(dayWord), young.txt);
}

// Sample mode answers the day's count, so the demo shows the line.
{
  const sample = await import(pathToFileURL(join(VIEWS_DIR, "..", "sample_house.js")).href);
  const house = sample.createSampleHouse();
  const ans = house.route({ type: "padspan_ha/occupancy_estimate" });
  const c = await card(ans);
  const v = ans.visitors_24h;
  check("sample mode: the day's line shows", c.txt.includes("Different people, last 24 h")
    && c.txt.includes(`at least ${v.at_least}, up to ${v.up_to}`) && v.at_least >= ans.total_estimate && v.up_to >= v.at_least, c.txt);
  check("sample mode: prints no undefined", clean(c.txt), c.txt);
  // Live Aboard's people chip and its card read the same day off the snapshot, with counting on in the sample's settings.
  const b = house.snapshot().building, tl = b && b.timeline;
  check("sample mode: the snapshot carries the building's count, the same range and a day's timeline",
    house.settingsFor({}).visitors_24h_enabled === true && b && b.total_estimate === ans.total_estimate
    && b.visitors_24h.at_least === v.at_least && b.visitors_24h.up_to === v.up_to
    && tl && tl.full_day === true && tl.building.length === 288 && tl.building.every((n, i) => n >= tl.known[i])
    && tl.peak === Math.max(...tl.building) && tl.counts.length === 1, b && { ...b, timeline: tl && { ...tl, building: tl.building.length } });
}

{
  const one = { ...LIVE, total_estimate: 1, total_low: 1, total_high: 1, known: 1, unknown: 0,
    people: [LIVE.people[0]], evidence: { ...LIVE.evidence, persons_unlocated: [], phone_clusters: 0, things_seen: [] } };
  const c = await card(one);
  check("card: one person is 'person' with no pill", c.txt.includes("1person") || c.txt.includes("1 person") || /1\s*person/.test(c.txt));
  check("card: no degenerate range", !c.txt.includes("1–1"), c.txt);
}

{
  const c = await card(() => { throw new Error("socket closed"); });
  check("card: failure is stated", c.txt.includes("Unavailable") && c.txt.includes("socket closed") && c.txt.includes("—"), c.txt);
  check("card: failure prints no undefined", clean(c.txt), c.txt);
}

// ── the Occupancy tab ────────────────────────────────────────────────────────
const tab = await import(pathToFileURL(join(VIEWS_DIR, "occupancy.js")).href);
{
  const history = [{ ts: "2026-08-27T23:10:00+00:00", actual: 2, estimated: 2, known: 2, unknown: 0 }];
  const { ctx, toasts } = makeCtx((msg) => msg.type === "padspan_ha/occupancy_train"
    ? { ok: true, observation: { ...history[0], actual: 3, estimated: 2 }, total_observations: 2 }
    : LIVE, { occupancy_training: history });
  const root = tab.render(ctx);
  await settle();
  const txt = text(root);
  check("tab: headline", txt.includes("People in building") && txt.includes(`${LIVE.total_estimate}people`) || txt.includes(String(LIVE.total_estimate)));
  check("tab: the KPIs are the new ones", ["Known home", "Unknown", "Phones heard", "Sensed rooms", "Things, not people"].every(s => txt.includes(s)), txt);
  check("tab: the old KPIs are gone", !/Identified|Unidentified|Clusters|Total BLE|Multiplier/.test(txt), txt);
  check("tab: sections", ["Counted", "Rooms with evidence", "How the number was reached", "Seen, not people (5)", "Record the real count"].every(s => txt.includes(s)), txt);
  check("tab: history row prints the observation", txt.includes("History (1 observations)") && txt.includes("2 / 0"), txt);
  check("tab: prints no undefined, NaN or ?", clean(txt) && !txt.includes("?"), txt);

  // Save a real count: the toast must quote what the estimate said.
  const all = [];
  (function walk(n) { all.push(n); for (const c of n.children || []) walk(c); })(root);
  const saveBtn = all.find(n => n.tagName === "BUTTON" && text(n) === "Save");
  const numInput = all.find(n => n.tagName === "INPUT" && n.type === "number" && n.placeholder === "Actual headcount");
  check("tab: has the save row", !!saveBtn && !!numInput);
  if (saveBtn && numInput) {
    numInput.value = "3";
    saveBtn.click();
    await settle();
    check("tab: save toast quotes the estimate", toasts.some(t => t.includes("actual 3") && t.includes("estimate said 2")), JSON.stringify(toasts));
  }
}

// The day's count's switch on the Occupancy tab: off unless the setting is on; a press saves the setting.
for (const on of [false, true]) {
  const { ctx, saved } = makeCtx(LIVE, on ? { visitors_24h_enabled: true } : {});
  const root = tab.render(ctx);
  await settle();
  check(`tab: the day's switch is there (${on ? "on" : "off"})`, text(root).includes("Count different people over the day")
    && text(root).includes("counts the phones and watches it hears instead of one person a room")
    && text(root).includes("switch it on while only your household is home, at least 15 minutes before guests arrive"), text(root));
  const all = [];
  (function walk(n) { all.push(n); for (const c of n.children || []) walk(c); })(root);
  const row = all.find(n => n.tagName === "DIV" && (n.children || []).some(k => k.tagName === "INPUT" && k.type === "checkbox")
    && text(n).includes("Count different people over the day"));
  const cb = row && row.children.find(k => k.tagName === "INPUT");
  check(`tab: the day's switch reads the setting (${on ? "on" : "off"})`, !!cb && cb.checked === on);
  if (cb) {
    cb.checked = !on;
    cb.dispatchEvent(new Event("change"));
    await settle();
    check(`tab: the day's switch saves the setting (${on ? "off" : "on"})`, saved.some(p => p.visitors_24h_enabled === !on), JSON.stringify(saved));
  }
}

for (const r of results) console.log(JSON.stringify(r));
process.stdout.write(JSON.stringify({ summary: true, cases: results.length, failed }) + "\n", () => process.exit(failed ? 1 : 0));   // exit only once the result is written (a pipe holds 64 KiB)
