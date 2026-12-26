// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Followed and carried by the snapshot's own word (a phone's key is an administrator's alone): what a screen whose
// settings carry no followed list or no carries goes by, each object known by its PadSpan ID and the snapshot's
// followed / carried_by (snapshot_builder.mark_followed_and_carried). A screen whose settings carry them goes by
// its own copy, as before (it changes at once when Follow or People & devices does).
//
//   followed   whos_where.followedOf: the panel's own list; with none in the settings, the flag as well
//   whos       Who's where counts a followed thing as known by the flag on a screen given no list
//   carried    live_aboard_tracked: trackedOf keeps carried_by, carriedOf reads it, peopleOf places each person by
//              what the snapshot says they carry when the settings carry no carries, and by the settings' when they do
//
// usage: followed_by_id.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: followed_by_id.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const WW = await import(pathToFileURL(join(WWW, "views", "whos_where.js")).href);
const TR = await import(pathToFileURL(join(WWW, "views", "live_aboard_tracked.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

// What a member's screen is sent: the phone's key as its stand-in, and the snapshot's own word beside it.
const phone = { key: "irk:hidden-0123456789ab", canonical_id: "irk:hidden-0123456789ab", padspan_id: "ps_aaaaaaaaaaaa",
                kind: "private_ble", private_ble_name: "Alex's phone", room: "Kitchen", x_m: 1, y_m: 1, floor_id: "main",
                age_s: 1, followed: true, carried_by: ["person.alex"] };
const tag = { key: "ble:AA:BB:CC:DD:EE:FF", address: "AA:BB:CC:DD:EE:FF", padspan_id: "ps_bbbbbbbbbbbb", kind: "ble",
              user_label: "Keys", room: "Hall", x_m: 2, y_m: 1, floor_id: "main", age_s: 1 };

// ── followed ────────────────────────────────────────────────────────────────
const no = () => false, yes = () => true;
check("followed: no list in the settings, the snapshot's flag says so", WW.followedOf(phone, {}, no) === true
  && WW.followedOf(tag, {}, no) === false && WW.followedOf(phone, null, no) === true);
check("followed: no list in the settings, the panel's own test still counts", WW.followedOf(tag, {}, yes) === true);
check("followed: a list in the settings is the screen's own, changed at once by Follow (the flag is a poll behind)",
  WW.followedOf(phone, { followed_addrs: [] }, no) === false
  && WW.followedOf(tag, { followed_addrs: ["AA:BB:CC:DD:EE:FF"] }, yes) === true);
check("followed: an object with no flag and no list is not followed", WW.followedOf({ key: "x" }, {}, no) === false
  && WW.followedOf(null, {}, no) === false);

// ── who's where ─────────────────────────────────────────────────────────────
const stranger = { key: "ble:11:22:33:44:55:66", address: "11:22:33:44:55:66", kind: "ble", room: "Kitchen", age_s: 1 };
const followedOnly = { ...stranger, key: "ble:12:22:33:44:55:66", address: "12:22:33:44:55:66", followed: true };
const snap = { ble: { radios: [{ source: "R1", name: "Kitchen proxy", area_name: "Kitchen" }] }, objects: { list: [stranger, followedOnly] } };
const settings = {};
const rows = WW.whoIsWhere(snap, WW.scannersOf(snap), { followed: (o) => WW.followedOf(o, settings, no) });
const kitchen = rows.find(r => r.room === "Kitchen");
check("whos: a thing followed by the flag counts as known on a screen given no list, a stranger stays one of the others",
  kitchen && kitchen.people.length === 1 && kitchen.others === 1, rows);

// ── carried ─────────────────────────────────────────────────────────────────
const tracked = TR.trackedOf({ objects: { list: [phone, tag] } });
check("carried: trackedOf keeps who carries a thing", tracked.length === 2 && JSON.stringify(tracked[0].carriedBy) === '["person.alex"]'
  && tracked[1].carriedBy === undefined, tracked);
check("carried: carriedOf reads it by person", JSON.stringify(TR.carriedOf(tracked)) === JSON.stringify({ "person.alex": [phone.key] }));
const states = { "person.alex": { attributes: { friendly_name: "Alex" } }, "person.sam": { attributes: { friendly_name: "Sam" } } };
const byFlag = TR.peopleOf(states, tracked, null);
const alex = byFlag.find(p => p.eid === "person.alex");
check("carried: no carries in the settings, Alex is placed by the phone the snapshot says he carries",
  alex && alex.at && alex.at.key === phone.key && JSON.stringify(alex.carries) === JSON.stringify([phone.key]), byFlag);
const bySettings = TR.peopleOf(states, tracked, { "person.sam": [phone.key] });
check("carried: carries in the settings are the screen's own (People & devices changes them at once)",
  bySettings.find(p => p.eid === "person.sam").at?.key === phone.key && !bySettings.find(p => p.eid === "person.alex").carries, bySettings);
check("carried: an empty carries in the settings is an answer too, not a reason to read the snapshot",
  !TR.peopleOf(states, tracked, {}).find(p => p.eid === "person.alex").carries);

console.log(JSON.stringify({ cases, failures }));
