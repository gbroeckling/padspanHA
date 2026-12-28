// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// What a household member's screens draw with Enhanced security on, against what an administrator's draw, from the
// same house: the panel's own pure readers of the live snapshot, run on the administrator's answer and on the member's
// (the guard's copy, member_answers.py, made by tests/test_member_views.py). Devices are named for a member by their
// stand-ins, so a key is compared by the device it stands for; signal readings a member is not sent are left out of
// the comparison. Everything else must be the same: who is where on the Overview and in Who's where, who and what the
// Atlas and Live Aboard place (people, tags, beacons, the robovac), and Follow's and the Overview's own draws must not
// fail.
//
//   whos_where       whos_where.js whoIsWhere + scannersOf: each room, the people in it by name, how many others
//   overview_map     map_text.js overviewEntries: the Overview map's people and their rooms
//   atlas_tracked    live_aboard_tracked.js trackedOf: who and what the Atlas places, where, how sure, carried by
//   atlas_beacons    live_aboard_people.js beaconsOf: the beacons it lists
//   robovac          live_aboard_tracked.js vacuumsOf: the robovac's spot
//   overview_draws   overview.js render, as a member, live: draws, and names every room the admin's draw names
//   follow_draws, live_tracker_draws, training_draws   follow.js, purelive.js (Live Tracker) and training.js render, as
//                    a member: each draws
//
// usage: member_views.mjs <www/padspan-ha dir> <answers.json>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, flush } from "./dom_shim.mjs";

const [WWW, FIXTURE] = process.argv.slice(2);
if (!WWW || !FIXTURE) { console.error("usage: member_views.mjs <www/padspan-ha dir> <answers.json>"); process.exit(2); }
install(globalThis);
const view = (name) => import(pathToFileURL(join(WWW, "views", name)).href);
const WW = await view("whos_where.js"), MT = await view("map_text.js"), TR = await view("live_aboard_tracked.js");
const LP = await view("live_aboard_people.js"), OV = await view("overview.js"), FO = await view("follow.js");
const PL = await view("purelive.js"), TRN = await view("training.js");

const A = JSON.parse(readFileSync(FIXTURE, "utf-8"));
const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

// What each stand-in stands for (the fixture's own table, made where the stand-ins were made): a member's answer read
// back with the real value in each stand-in's place, to compare with an administrator's.
const real = (s) => String(s).replace(/(?:hidden-|ps_)[0-9a-f]{12}/gi, (tok) => {
  const v = A.tokens[tok.toLowerCase()];
  return v === undefined ? tok : v;
});
const readBack = (v) => JSON.parse(real(JSON.stringify(v)));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const el = (tag, attrs = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(kids) ? kids : [kids]) if (c != null) n.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
  return n;
};
const any = () => new Proxy(() => el("span"), { get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive ? () => "" : any()) });
const orAny = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });

function followedIn(settings) {
  const set = new Set((settings.followed_addrs || []).map(a => String(a).toUpperCase()));
  return (o) => [o.key, o.address, o.entity_id, o.canonical_id, ...(o.all_addresses || [])]
    .some(a => a && set.has(String(a).toUpperCase()));
}

for (const who of ["admin", "member"]) check(`${who}: the fixture has a house in it`,
  (A[who].snapshot.objects.list || []).length > 3 && Object.keys(A[who].settings).length > 50);

// ── the readers, on both answers ─────────────────────────────────────────────
const run = (who, f) => { try { return { out: f(A[who]) }; } catch (e) { return { error: String(e && e.stack || e) }; } };
const both = (name, f, norm) => {
  const a = run("admin", f), m = run("member", f);
  check(`${name}: runs on a member's answer`, !m.error, m.error);
  if (a.error || m.error) return;
  const na = norm(a.out, "admin"), nm = readBack(norm(m.out, "member"));
  check(`${name}: a member's screen shows what an administrator's does`, same(na, nm), { admin: na, member: nm });
  check(`${name}: there is something to compare`, JSON.stringify(na).length > 20, na);
};

both("whos_where", (x) => WW.whoIsWhere(x.snapshot, WW.scannersOf(x.snapshot), { followed: followedIn(x.settings) }),
  (rooms) => rooms.map(r => ({ room: r.room, people: r.people.map(p => [p.name, p.key, p.track]), others: r.others })));
both("overview_map", (x) => MT.overviewEntries(x.snapshot.objects.list, { followed: followedIn(x.settings) }),
  (list) => list);
both("atlas_tracked", (x) => TR.trackedOf(x.snapshot),
  (list) => list.map(({ heard, ...t }) => t));          // (heard: each receiver's reading, which a member is not sent)
both("atlas_beacons", (x) => LP.beaconsOf(x.snapshot), (list) => list);
both("robovac", (x) => TR.vacuumsOf(x.snapshot), (list) => list);

// ── two views drawn, as a member ─────────────────────────────────────────────
function ctxFor(who, viewName) {
  const x = A[who];
  const state = {
    view: viewName, complexity: "advanced", dataMode: "live", _dataModeKnown: true, live: { snapshot: x.snapshot },
    settings: x.settings, model: x.model || { floors: [] }, maps: { list: [] }, timing: {}, wsCounts: {},
    roomTagMap: x.snapshot.room_tag_map || {}, savedRoomTagMap: x.snapshot.room_tag_map_saved || {},
  };
  const helpers = { el, esc: (s) => String(s ?? ""), pill: (t) => el("span", {}, String(t ?? "")), HELP: {},
    helpBtn: () => el("button", {}, "?"), radioShortId: (s) => String(s || "").slice(-3), awayTimeoutS: () => 300,
    isAway: () => false, roomColor: () => "#52b788", scannerStatus: () => "ok", scannerAddrs: () => new Set(),
    isScanner: () => false, radioName: () => "", radioDataNote: () => null };
  return { hass: { states: {}, user: { is_admin: who === "admin" }, connection: { sendMessagePromise: async () => ({}) } },
    state, helpers: orAny(helpers), toast: () => {},
    actions: orAny({ callWS: async () => ({}), wsCall: async () => ({}), followedHas: (a) => followedIn(x.settings)({ key: a }) }) };
}

async function drawn(who, mod, viewName) {
  try {
    const root = mod.render(ctxFor(who, viewName));
    await flush();
    return { text: (root && root.textContent) || "" };
  } catch (e) {
    return { error: String(e && e.stack || e) };
  }
}

for (const [name, mod, viewName, words] of [
  ["overview_draws", OV, "overview", (x) => [...new Set(x.snapshot.objects.list.map(o => o.room).filter(Boolean))]],
  // Drawn with this harness's bare panel, these name no device yet (their lists come from later reads): each must
  // still draw for a member.
  ["follow_draws", FO, "follow", null],
  ["live_tracker_draws", PL, "purelive", null],
  ["training_draws", TRN, "training", null],
]) {
  const a = await drawn("admin", mod, viewName), m = await drawn("member", mod, viewName);
  check(`${name}: draws for a member`, !m.error, m.error);
  if (a.error || m.error || !words) continue;
  const named = words(A.admin).filter(w => a.text.includes(w));
  const missing = named.filter(w => !m.text.includes(w));
  check(`${name}: a member's draw names what an administrator's does`, named.length > 0 && !missing.length, { missing, named });
}

// ── a big crowd's held strangers (#91): asked for and listed for a member as for an administrator ──
// held_objects.js withHeld, as Devices, Follow and the other lists call it (always), on the update and objects_held's
// answer each as that person gets them.
const HELD = await view("held_objects.js");
async function heldListed(who) {
  const x = A[who].held, asked = [];
  const ctx = { state: { view: "devices", _viewVisit: 1, objAgeMax: 86400 },
    actions: { wsCall: async (type) => { asked.push(type); return x.answer; }, renderRooms: () => {} } };
  try {
    HELD.withHeld(ctx, x.update, () => {}, { always: true });
    await flush();
    const out = HELD.withHeld(ctx, x.update, () => {}, { always: true });
    return { out: { asked, keys: (out.list || []).map(o => o.key), total: HELD.totalCount(x.update, x.update.list.length) } };
  } catch (e) {
    return { error: String(e && e.stack || e) };
  }
}
{
  const a = await heldListed("admin"), m = await heldListed("member");
  check("held_listed: runs on a member's answer", !m.error, m.error);
  if (!a.error && !m.error) {
    const nm = readBack(m.out);
    check("held_listed: a member's lists hold the held strangers an administrator's do", same(a.out, nm), { admin: a.out, member: nm });
    check("held_listed: there are held strangers to list", a.out.keys.length === 3 && a.out.total === 2401, a.out);
  }
}

console.log(JSON.stringify({ cases, failures }));
