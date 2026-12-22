// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Room connections card (views/room_connections.js), RUN against a fake connection: the list by floor in the
// house's order, Outside, the kinds and where each came from in words, the rooms with no connection, the house's test
// in words; each change one room_connections_set (on/off, another kind, remove, back to worked out, add, Outside as a
// door to outside) and the card drawn again from what it returns; a refusal said in words; a read that fails; a user
// who is no administrator sees no switch; German.
//
// usage: room_connections.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: room_connections.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};
const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const RC = await import(pathToFileURL(join(WWW, "views", "room_connections.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 4; i++) await tick(); };
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const byKey = (node, key) => all(node).find(b => b.getAttribute && b.getAttribute("data-room-conn") === key);
const keyed = (node, re) => all(node).filter(b => b.getAttribute && re.test(b.getAttribute("data-room-conn") || "")).map(b => b.getAttribute("data-room-conn"));
const fire = async (n, type) => { for (const f of (n._listeners[type] || []).slice()) await f({ type, stopPropagation() {}, preventDefault() {}, target: n }); await settle(); };

const OUT = "__outside__";
const PAYLOAD = {
  version: 1, changed: false, enabled: true, in_use: true, outside: OUT,
  kinds: ["door", "opening", "passage", "loft", "stairs", "exterior", "divider"],
  test: { use: true, why: "better", by: "own", moves: 50, before: 40, after: 46, changes_before: 9, changes_after: 6 },
  rooms: [{ name: "Den", floor_id: "main", known: false }, { name: "Hall", floor_id: "main", known: true },
    { name: "Kitchen", floor_id: "main", known: true }, { name: "Landing", floor_id: "up", known: true },
    { name: "Loft", floor_id: "up", known: true }],
  links: [
    { id: "rc_up1", a: "Landing", b: "Loft", a_floor: "up", b_floor: "up", kind: "door", source: "owner", enabled: true },
    { id: "rc_a", a: "Kitchen", b: "Hall", a_floor: "main", b_floor: "main", kind: "opening", source: "derived", enabled: true },
    { id: "rc_b", a: "Hall", b: OUT, a_floor: "main", b_floor: OUT, kind: "exterior", source: "drawn", enabled: true },
    { id: "rc_c", a: "Hall", b: "Landing", a_floor: "main", b_floor: "up", kind: "stairs", source: "drawn", enabled: true },
    { id: "rc_d", a: "Loft", b: "Hall", a_floor: "up", b_floor: "main", kind: "loft", source: "derived", enabled: false, edited: true },
    { id: "rc_e", a: "Kitchen", b: "Landing", a_floor: "main", b_floor: "main", kind: "passage", source: "robovac", enabled: true },
  ],
};
const FLOORS = [{ id: "main", name: "Ground floor" }, { id: "up", name: "Upper floor" }];

/** A fake server: room_connections_get gives the payload; room_connections_set applies the op as room_graph.edit does. */
function host(over = {}) {
  const sent = [], toasts = [];
  const data = JSON.parse(JSON.stringify(over.payload || PAYLOAD));
  const h = {
    sent, toasts, data,
    callWS: async (m) => {
      sent.push(m);
      const ty = m.type.replace("padspan_ha/", "");
      if (over[ty]) return over[ty](m);
      if (ty === "room_connections_get") return JSON.parse(JSON.stringify(data));
      const lk = data.links.find(x => x.id === m.link);
      if (m.do === "add") data.links.push({ id: "rc_new", a: m.a, b: m.b, a_floor: "main", b_floor: m.b === OUT ? OUT : "main", kind: m.kind, source: "owner", enabled: true });
      else if (m.do === "set") { if ("kind" in m) lk.kind = m.kind; if ("enabled" in m) lk.enabled = m.enabled; if (lk.source !== "owner") lk.edited = true; }
      else if (m.do === "remove") { if (lk.source === "owner") data.links.splice(data.links.indexOf(lk), 1); else { lk.enabled = false; lk.edited = true; } }
      else if (m.do === "reset") delete lk.edited;
      return JSON.parse(JSON.stringify(data));
    },
    toast: (t, bad) => toasts.push([t, !!bad]),
    errorText: (e) => `host words: ${e && e.message}`,
    floors: () => FLOORS,
  };
  return h;
}
const sets = (h) => h.sent.filter(m => m.type === "padspan_ha/room_connections_set").map(({ type: _t, ...op }) => op);
const card = async (h) => { const c = RC.createRoomConnectionsCard(h); await c.open(); return c; };

// The list: by floor in the house's order, Outside, the words, the rooms with no connection, the test; read only.
{
  const h = host();
  const c = RC.createRoomConnectionsCard(h);
  check("list", c.node.textContent.includes("Room connections") && c.node.textContent.includes("Reading the rooms' connections") && h.sent.length === 0, c.node.textContent);
  await c.open();
  const txt = c.node.textContent;
  check("list", h.sent.length === 1 && h.sent[0].type === "padspan_ha/room_connections_get", h.sent);
  check("list", keyed(c.node, /^floor-/).join() === "floor-main,floor-up" && txt.includes("Ground floor") && txt.includes("Upper floor"), keyed(c.node, /^floor-/));
  // Under each floor, its links (stairs under the floor at their bottom); the house's floors first.
  check("list", keyed(c.node, /^(floor-|link-)/).join() === "floor-main,link-rc_a,link-rc_b,link-rc_c,link-rc_e,floor-up,link-rc_up1,link-rc_d", keyed(c.node, /^(floor-|link-)/));
  const row = (id) => byKey(c.node, "link-" + id).textContent;
  check("list", row("rc_a").includes("Kitchen ↔ Hall") && row("rc_a").includes("doorway or opening · worked out"), row("rc_a"));
  check("list", row("rc_b").includes("Hall ↔ Outside") && !row("rc_b").includes(OUT) && row("rc_b").includes("door to outside · drawn"), row("rc_b"));
  check("list", row("rc_c").includes("stairs (bottom → top) · drawn") && row("rc_d").includes("loft edge (seen into, not walked) · worked out · changed by you"), [row("rc_c"), row("rc_d")]);
  check("list", row("rc_e").includes("robovac passage · robovac") && row("rc_up1").includes("door · added by you"), [row("rc_e"), row("rc_up1")]);
  check("list", byKey(c.node, "unknown").textContent === "No connection known for Den: these rooms keep the usual rule.", byKey(c.node, "unknown")?.textContent);
  check("list", byKey(c.node, "test").textContent === "In use: your house's own test found it better (40 of 50 right before, 46 after).", byKey(c.node, "test")?.textContent);
  check("list", txt.includes("Settings → Tracking → Positioning Choices → \"Use the rooms' connections\"") && !/\brobot\b/i.test(txt), txt);
  // The controls each link has: on/off always; a kind only for an opening between two rooms; Remove for his own,
  // Back to worked out for a derived one he changed.
  const ctl = (id) => keyed(byKey(c.node, "link-" + id), /^(enabled|kind|remove|reset)$/).join();
  check("controls", ctl("rc_a") === "enabled,kind" && ctl("rc_b") === "enabled" && ctl("rc_c") === "enabled" && ctl("rc_d") === "enabled,reset"
    && ctl("rc_e") === "enabled,kind" && ctl("rc_up1") === "enabled,kind,remove", ["rc_a", "rc_b", "rc_c", "rc_d", "rc_e", "rc_up1"].map(ctl));
  const kinds = (id) => byKey(byKey(c.node, "link-" + id), "kind").children.map(o => o.value).join();
  check("controls", kinds("rc_a") === "door,opening,divider" && kinds("rc_e") === "passage,door,opening,divider" && byKey(byKey(c.node, "link-rc_a"), "kind").value === "opening", [kinds("rc_a"), kinds("rc_e")]);
  check("controls", byKey(byKey(c.node, "link-rc_a"), "enabled").checked === true && byKey(byKey(c.node, "link-rc_d"), "enabled").checked === false, "on/off as stored");
}
// The house's test in words.
{
  const line = async (over) => { const c = await card(host({ payload: { ...PAYLOAD, ...over } })); return byKey(c.node, "test").textContent; };
  check("test line", await line({ enabled: false, test: null, in_use: false }) === "Off: positioning does not use them.", "off");
  check("test line", await line({ in_use: false, test: { use: false, why: "kept", moves: 50, before: 40, after: 40 } }) === "Not used: your house's own test found it no better.", "kept");
  check("test line", await line({ in_use: false, test: { use: false, why: "too_few", moves: 3, before: 2, after: 2 } }) === "Not used yet: too few calibration spots to test it.", "too_few");
  check("test line", await line({ in_use: false, test: null }) === "Not used yet: your house's own test has not looked at these connections yet.", "not yet");
}
// Each change: one room_connections_set, and the card drawn again from what it returns.
{
  const h = host();
  const c = await card(h);
  const inRow = (id, key) => byKey(byKey(c.node, "link-" + id), key);
  const on = inRow("rc_a", "enabled");
  on.checked = false;
  await fire(on, "change");
  check("toggle", JSON.stringify(sets(h)) === JSON.stringify([{ do: "set", link: "rc_a", enabled: false }]), sets(h));
  check("toggle", inRow("rc_a", "enabled").checked === false && byKey(c.node, "link-rc_a").textContent.includes("changed by you") && inRow("rc_a", "reset"), byKey(c.node, "link-rc_a").textContent);
  const ks = inRow("rc_a", "kind");
  ks.value = "divider";
  await fire(ks, "change");
  check("kind", JSON.stringify(sets(h).slice(-1)) === JSON.stringify([{ do: "set", link: "rc_a", kind: "divider" }]), sets(h));
  check("kind", byKey(c.node, "link-rc_a").textContent.includes("open-plan divider · worked out · changed by you") && inRow("rc_a", "kind").value === "divider", byKey(c.node, "link-rc_a").textContent);
  await fire(inRow("rc_a", "reset"), "click");
  check("reset", JSON.stringify(sets(h).slice(-1)) === JSON.stringify([{ do: "reset", link: "rc_a" }]) && !byKey(c.node, "link-rc_a").textContent.includes("changed by you") && !inRow("rc_a", "reset"), sets(h));
  await fire(inRow("rc_up1", "remove"), "click");
  check("remove", JSON.stringify(sets(h).slice(-1)) === JSON.stringify([{ do: "remove", link: "rc_up1" }]) && !byKey(c.node, "link-rc_up1"), sets(h));
  // Add: the second room may be Outside, which is a door to outside whatever kind is picked.
  const b = byKey(c.node, "add-b");
  check("add", byKey(c.node, "add-a").children.map(o => o.value).join() === "Den,Hall,Kitchen,Landing,Loft" && b.children.map(o => o.textContent).slice(-1)[0] === "Outside"
    && !byKey(c.node, "add-kind").children.some(o => o.value === "passage"), b.children.map(o => o.value));
  byKey(c.node, "add-a").value = "Den";
  byKey(c.node, "add-b").value = "Kitchen";
  byKey(c.node, "add-kind").value = "divider";
  await fire(byKey(c.node, "add"), "click");
  check("add", JSON.stringify(sets(h).slice(-1)) === JSON.stringify([{ do: "add", a: "Den", b: "Kitchen", kind: "divider" }]) && byKey(c.node, "link-rc_new")
    && byKey(c.node, "link-rc_new").textContent.includes("Den ↔ Kitchen"), sets(h));
  h.data.links = h.data.links.filter(x => x.id !== "rc_new");
  byKey(c.node, "add-a").value = "Den";
  byKey(c.node, "add-b").value = OUT;
  byKey(c.node, "add-kind").value = "door";
  await fire(byKey(c.node, "add"), "click");
  check("add", JSON.stringify(sets(h).slice(-1)) === JSON.stringify([{ do: "add", a: "Den", b: OUT, kind: "exterior" }])
    && byKey(c.node, "link-rc_new").textContent.includes("Den ↔ Outside") && byKey(c.node, "link-rc_new").textContent.includes("door to outside · added by you"), sets(h));
  check("add", h.sent.every(m => /^padspan_ha\/room_connections_(get|set)$/.test(m.type)) && h.toasts.length === 0, [h.sent, h.toasts]);
}
// A refusal: said in the card's words where it has them, the host's otherwise; the list stays as it was.
{
  let err = { code: "exists", message: "exists" };
  const h = host({ room_connections_set: async () => { throw err; } });
  const c = await card(h);
  await fire(byKey(c.node, "add"), "click");
  check("refused", JSON.stringify(h.toasts) === JSON.stringify([["That connection is already there.", true]]) && byKey(c.node, "link-rc_a"), h.toasts);
  err = { code: "unauthorized", message: "Unauthorized" };
  const on = byKey(byKey(c.node, "link-rc_a"), "enabled");
  on.checked = false;
  await fire(on, "change");
  check("refused", JSON.stringify(h.toasts[1]) === JSON.stringify(["host words: Unauthorized", true]) && byKey(byKey(c.node, "link-rc_a"), "enabled").checked === true, h.toasts);
}
// A read that fails: said so, nothing else drawn.
{
  const h = host({ room_connections_get: async () => { throw { code: "unknown_command", message: "x" }; } });
  const c = await card(h);
  check("failed", c.node.textContent.includes("The rooms' connections could not be read.") && !byKey(c.node, "add") && !byKey(c.node, "test"), c.node.textContent);
}
// A user who is no administrator: the list and the test in words, no switch, kind, button or Add.
{
  const h = host();
  h.isAdmin = () => false;
  const c = await card(h);
  check("viewer", byKey(c.node, "link-rc_a") && byKey(c.node, "test") && byKey(c.node, "unknown") && !byKey(c.node, "enabled")
    && !byKey(c.node, "kind") && !byKey(c.node, "remove") && !byKey(c.node, "reset") && !byKey(c.node, "add") && !byKey(c.node, "add-a")
    && !c.node.textContent.includes("Add a connection") && byKey(c.node, "link-rc_d").textContent.includes("changed by you · Off")
    && !byKey(c.node, "link-rc_a").textContent.includes("Off"), c.node.textContent);
  const admin = await card(Object.assign(host(), { isAdmin: () => true }));
  check("viewer", byKey(admin.node, "enabled") && byKey(admin.node, "add"), admin.node.textContent);
}
// In German.
{
  const lang = await I.useLanguage({ language: "de" }, ["mapping"]);
  const c = await card(host());
  const de = c.node.textContent;
  check("german", lang === "de" && de.includes("Raumverbindungen") && de.includes("Kitchen ↔ Hall")
    && byKey(c.node, "link-rc_a").textContent.includes("Durchgang oder Öffnung · ermittelt") && byKey(c.node, "link-rc_b").textContent.includes("Hall ↔ Außen")
    && byKey(c.node, "test").textContent.startsWith("In Gebrauch:") && byKey(c.node, "add").textContent === "Hinzufügen"
    && !de.includes("Room connections"), de);
  await I.useLanguage({ language: "en" }, ["mapping"]);
}
console.log(JSON.stringify({ cases, failures }));
