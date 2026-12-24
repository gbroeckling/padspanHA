// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview on the poll, run: a house with no rooms drawn (a new install),
// so the map is the room grid, which does not update in place. The poll
// (panel.js _overviewPolled) draws THAT element again from the newest
// snapshot and touches nothing else on the Overview:
//
//   map      a device new in the snapshot shows on the room grid, in a new
//            map element swapped in where the old one was, after 20 s
//   cards    the open Track Your Phone card is the same node, still open
//   calls    neither occupancy_estimate nor companion_discover is asked again
//   people   People in building asks again only once its 30 s are up, and
//            the Overview drawn again within them (a settings save) shows
//            the last answer instead of asking
//   rooms    the Rooms card counts the house's rooms, with how many have a
//            device in them now on its own line
//   own      each part's updater is its own element's (data-padspan-poll):
//            Pure Live builds its map with this same render, then the
//            Overview tab draws its own; the first map's updater still draws
//            the first map, in its own place, and leaves the second alone
//
// usage: overview_poll_redraw.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: overview_poll_redraw.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

let now = 1_800_000_000_000;
Date.now = () => now;

const OV = await import(pathToFileURL(join(WWW, "views", "overview.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

function recorder(){
  const fn = () => document.createElement("span");
  return new Proxy(fn, {
    get(_t, k){ if (k === Symbol.toPrimitive || k === "toString") return () => ""; if (k === "then") return undefined; return recorder(); },
    apply(){ return fn(); },
  });
}
function el(tag, attrs = {}, children = []){
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "id") n.id = v;
    else if (k === "style") { n.setAttribute("style", v); n.style.cssText = v; }
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c === null || c === undefined || c === false) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  areas: [{ id: "kitchen", name: "Kitchen", floor_id: "main" }, { id: "den", name: "Den", floor_id: "main" }],
  room_geometry_m: {}, room_meta: {}, room_adjacency: {}, rf_barriers_m: [], light_positions_m: {}, beacon_positions_m: {},
  scanner_positions_m: {}, scanners: {}, map_transforms: {}, floor_elevations: {},
};
const OBJ = (n, label, room) => ({ key: `ble:AA:00:00:00:00:0${n}`, address: `AA:00:00:00:00:0${n}`, kind: "ble", name: label,
  user_label: label, identified: true, room, age_s: 2, rssi: -60, all_addresses: [`AA:00:00:00:00:0${n}`], sources: [] });
const snap = (list) => ({ objects: { list, summary: { total: list.length } }, ble: { radios: [], advertisements: [] }, rooms: [], tags: [], data_mode: "live" });

const calls = [];
const state = {
  view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "advanced",
  timing: {}, buildId: "t", appVersion: "0.0.0-t",
  live: { snapshot: snap([OBJ(1, "Keys", "Kitchen")]) },
  model: MODEL, maps: { list: [] },
  settings: { data_mode: "live", overview_2d_mode: false, hidden_map_ids: [], followed_addrs: [] },
  roomTagMap: {}, calibration: { points: [] }, _ctx: {},
};
let occName = "Sam", occHold = null;              // who People in building names; a promise the call waits on
const answer = (type) => type === "padspan_ha/occupancy_estimate"
  ? { total_estimate: 1, total_low: 1, total_high: 1, confidence: "high", people: [{ kind: "known", name: occName, room: "Kitchen" }], evidence: {} }
  : type === "padspan_ha/companion_discover" ? { phones: [] } : {};
const ws = async (m) => {
  calls.push(m.type);
  if (m.type === "padspan_ha/occupancy_estimate" && occHold) await occHold;
  return answer(m.type);
};
const helpers = { el, esc, pill: (t) => el("span", {}, String(t ?? "")), HELP: {}, radioShortId: (s) => String(s || "").slice(-5),
  awayTimeoutS: () => 300, isAway: () => false, radioName: () => "", scannerStatus: () => "ok", roomColor: () => "#52b788",
  helpBtn: () => el("button", {}, "?"), scannerAddrs: () => new Set(), isScanner: () => false, errorText: (e) => String(e) };
const actions = { renderRooms: () => {}, renderNav: () => {}, callWS: ws, wsCall: (type, data = {}) => ws({ type, ...data }),
  calibrationGet: async () => ({ points: [] }), followedHas: () => false, settingsSet: async () => ({}) };
const ctx = new Proxy({
  hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state,
  helpers: new Proxy(helpers, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  toast: () => {},
}, { get: (t, k) => (k in t ? t[k] : recorder()) });

const all = (n, out = []) => { for (const c of (n.children || [])) { out.push(c); all(c, out); } return out; };
const text = (n) => (n.textContent || "") + (n.innerHTML || "") + (n.children || []).map(text).join("");
const count = (type) => calls.filter(c => c === type).length;

try {
  const root = OV.render(ctx);
  await flush();
  const nodes = () => [root, ...all(root)];
  const mapOf = () => nodes().find(n => n.getAttribute && n.getAttribute("data-padspan-map") === "true");
  const hdrText = nodes().find(n => n.localName === "span" && n.textContent === "Track Your Phone" && n.parentNode && n.parentNode.parentNode
    && n.parentNode.parentNode.children.length >= 2);
  const card = hdrText && hdrText.parentNode.parentNode;
  const body = card && card.children[1];
  if (body && body.style.display === "none") hdrText.parentNode.click();
  const map0 = mapOf();
  // Each part's own updater (data-padspan-poll), as panel.js _overviewPolled finds them on screen.
  const occCard = nodes().find(n => n.className === "card" && text(n).includes("People in building"));
  const occ0 = count("padspan_ha/occupancy_estimate"), disc0 = count("padspan_ha/companion_discover");
  check("found: the room grid as the map, the Track Your Phone card open, People and phones asked once",
    !!map0 && !!body && body.style.display === "block" && occ0 === 1 && disc0 === 1 && typeof map0._padspanPoll === "function"
      && map0.hasAttribute("data-padspan-poll") && !!occCard && typeof occCard._padspanPoll === "function"
      && !("_mapRedraw" in state) && !("_occupancyUpdate" in state) && !("_isoUpdateObjects" in state),
    { map: !!map0, body: body && body.style.display, occ0, disc0, redraw: map0 && typeof map0._padspanPoll, occ: !!occCard });

  // A device new in the snapshot; the poll before 20 s draws nothing again.
  state.live.snapshot = snap([OBJ(1, "Keys", "Kitchen"), OBJ(2, "Wallet", "Den")]);
  now += 10_000;
  mapOf()._padspanPoll(Infinity); occCard._padspanPoll(); await flush();
  check("map: within 20 s the poll leaves the map as it is", mapOf() === map0);
  now += 11_000;
  mapOf()._padspanPoll(2_000); await flush();
  check("map: within 3 s of a press or a drag the poll leaves the map as it is", mapOf() === map0);
  mapOf()._padspanPoll(Infinity); occCard._padspanPoll(); await flush();
  const map1 = mapOf();
  check("map: after 20 s the device new in the snapshot shows, in a new map element where the old one was",
    !!map1 && map1 !== map0 && text(map1).includes("Wallet") && !text(map0).includes("Wallet") && !nodes().includes(map0), { has: map1 && text(map1).includes("Wallet") });
  check("cards: the open Track Your Phone card is the same node and still open",
    nodes().includes(card) && card.children[1] === body && body.style.display === "block", { display: body && body.style.display });
  // Something on the map keeps the focus: the swap waits while it was used lately (panel.js passes how long since
  // the last press), and goes ahead once it has been left 2 minutes (a wall screen tapped once still updates).
  {
    const m = mapOf(), knob = document.createElement("input");
    m.appendChild(knob);
    const was = document.activeElement;
    document.activeElement = knob;
    state.live.snapshot = snap([OBJ(1, "Keys", "Kitchen"), OBJ(2, "Wallet", "Den"), OBJ(3, "Bag", "Den")]);
    now += 21_000;
    m._padspanPoll(5_000); await flush();
    const held = mapOf() === m;
    m._padspanPoll(130_000); await flush();
    const went = mapOf() !== m && text(mapOf()).includes("Bag");
    document.activeElement = was;
    check("map: focus on it, used in the last 2 minutes: the swap waits; left longer: it goes ahead", held && went, { held, went });
  }
  // The map's own pan and zoom box has the focus (pan_zoom.js makes it a key stop; a device's card gives the focus
  // back there when it closes): that is no slider or box being used, so the map is drawn again 25 s after the last
  // press as always. It held off for two minutes.
  {
    const m = mapOf(), box = document.createElement("div");
    box.tabIndex = 0;
    m.appendChild(box);
    const was = document.activeElement;
    state.live.snapshot = snap([OBJ(1, "Keys", "Kitchen"), OBJ(2, "Wallet", "Den"), OBJ(3, "Bag", "Den"), OBJ(4, "Coat", "Den")]);
    now += 21_000;
    document.activeElement = box;
    m._padspanPoll(25_000); await flush();
    const boxWent = mapOf() !== m && text(mapOf()).includes("Coat");
    const m2 = mapOf();
    state.live.snapshot = snap([OBJ(1, "Keys", "Kitchen"), OBJ(2, "Wallet", "Den"), OBJ(3, "Bag", "Den"), OBJ(4, "Coat", "Den"), OBJ(5, "Hat", "Den")]);
    now += 21_000;
    document.activeElement = m2;
    m2._padspanPoll(25_000); await flush();
    const mapWent = mapOf() !== m2 && text(mapOf()).includes("Hat");
    document.activeElement = was;
    check("map: the focus on the map's own pan and zoom box (no slider, no text box): drawn again 25 s after the last press",
      boxWent && mapWent, { boxWent, mapWent });
  }
  check("calls: the poll asked neither occupancy_estimate nor companion_discover",
    count("padspan_ha/occupancy_estimate") === occ0 && count("padspan_ha/companion_discover") === disc0, calls);

  // People in building's own 30 s.
  now += 10_000;
  occCard._padspanPoll(); await flush();
  check("people: once its 30 s are up, the poll asks People in building again, once",
    count("padspan_ha/occupancy_estimate") === occ0 + 1, calls);
  // The whole Overview drawn again within the 30 s (a settings save): the last answer, no new ask.
  // Two views draw the same map: Pure Live's (built with this render, its
  // map moved into its own viewport), then the Overview tab's. The first
  // map's own updater draws the first map again, where it is, and leaves the
  // second as it was: a slot on ctx.state held the second's, so Pure Live's
  // poll redrew the Overview's map, off screen, and its own stood still.
  {
    const live = OV.render(ctx); await flush();
    const liveMap = [live, ...all(live)].find(n => n.getAttribute && n.getAttribute("data-padspan-map") === "true");
    const viewport = document.createElement("div");
    viewport.appendChild(liveMap);
    const tab = OV.render(ctx); await flush();
    const tabMap = [tab, ...all(tab)].find(n => n.getAttribute && n.getAttribute("data-padspan-map") === "true");
    state.live.snapshot = snap([OBJ(4, "Mitts", "Kitchen")]);
    now += 21_000;
    liveMap._padspanPoll(); await flush();
    const liveNow = viewport.firstElementChild;
    check("own: after the Overview tab draws its map, the first map's updater draws the first map again in its own place, the tab's left alone",
      liveNow !== liveMap && liveNow.getAttribute("data-padspan-map") === "true" && text(liveNow).includes("Mitts")
        && !text(tabMap).includes("Mitts") && [tab, ...all(tab)].includes(tabMap) && typeof liveNow._padspanPoll === "function",
      { swapped: liveNow !== liveMap, has: text(liveNow).includes("Mitts"), tabHas: text(tabMap).includes("Mitts") });
  }
  const again = OV.render(ctx);
  await flush();
  const people = [again, ...all(again)].find(n => n.className === "card" && text(n).includes("People in building"));
  check("people: the Overview drawn again within its 30 s shows the last answer and does not ask",
    count("padspan_ha/occupancy_estimate") === occ0 + 1 && !!people && text(people).includes("Sam"), { calls, people: !!people });

  // Drawn again while the call is still out: that drawing does not ask again, and shows the answer when it comes.
  now += 31_000;
  let release; occHold = new Promise(r => { release = r; }); occName = "Alex";
  OV.render(ctx); await flush();                                   // its 30 s are up: asks, and the call waits
  const third = OV.render(ctx); await flush();                     // drawn again meanwhile (a settings save)
  const asked = count("padspan_ha/occupancy_estimate");
  release(); occHold = null; await flush(); await flush();
  const people3 = [third, ...all(third)].find(n => n.className === "card" && text(n).includes("People in building"));
  check("people: drawn again while the call is out, the new drawing asks nothing and shows the answer when it comes",
    asked === occ0 + 2 && !!people3 && text(people3).includes("Alex"), { asked, occ0, people: people3 && text(people3).slice(0, 300) });

  // The Rooms card counts the house's rooms; the ones with a device in them now are a line under it.
  const roomsCard = async () => {
    const r = OV.render(ctx); await flush();
    return [r, ...all(r)].find(n => n.className === "ov-kpi" && (n.children[0] || {}).textContent === "Rooms");
  };
  state.roomTagMap = { Kitchen: ["ble:1"], Porch: ["ble:2"] };
  state.model = { ...MODEL, room_geometry_m: { Kitchen: {}, Den: {}, Bath: {}, Hall: {} } };
  const drawn = await roomsCard();
  check("rooms: the drawn rooms are counted, not the ones with a device in them, which are the line under it",
    !!drawn && drawn.children[1].textContent === "4" && text(drawn.parentNode).includes("1 with a device in them now"), drawn && text(drawn.parentNode));
  let modal = null; actions.openModal = (_title, b) => { modal = b; };
  [...all(drawn.parentNode)].find(n => n.localName === "button" && n.textContent === "View rooms list").click();
  const listed = modal ? all(modal).filter(n => n.localName === "tr").length - 1 : 0;
  check("rooms: the list has every room, an empty one too, and one with a device that isn't drawn",
    listed === 5 && text(modal).includes("Bath") && text(modal).includes("Porch"), { listed, text: modal && text(modal) });
  state.model = MODEL;
  state.live.snapshot = { ...state.live.snapshot, rooms_discovered: ["Kitchen", "Den", "Porch"] };
  const areas = await roomsCard();
  check("rooms: with none drawn, Home Assistant's areas are counted",
    !!areas && areas.children[1].textContent === "3", areas && text(areas.parentNode));
} catch (e) {
  failures.push({ name: "run", detail: String(e && e.stack || e).slice(0, 900) });
}

console.log(JSON.stringify({ cases, failures }));
