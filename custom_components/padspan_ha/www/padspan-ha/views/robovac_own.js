// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The robot's own map and settings on the robovac card (the owner, 2026-11-30:
// "any and all options", "and also the ability to see the map the robovac
// made"; and "Can you make a map that shows either the house map, robo map, or
// overlayed?"). Two parts of the card, an administrator's, on a wall too (the
// card's full controls there, 2026-11-30). Its words are group robot.
//
//   mapPart(kit, s, st)       The robot's map: Robot (its map camera's picture,
//                             the status's driver.camera, robot_ha._companions'
//                             pick), House (PadSpan's rooms on the floor its map
//                             is linked onto, the status's floor_map, and where
//                             the robot is now) and Both (its picture under
//                             those rooms, lined up by the camera's
//                             calibration_points and the link's to_m:
//                             robovac_link.js cameraToWorld). Each only where it
//                             can be drawn; the pick kept per browser. The
//                             picture is read again every MAP_EVERY_MS, only
//                             while the card is open (the card's own redraws).
//                             Where its camera serves its map data (Tasshack's
//                             dreame_vacuum, robovac_link.js readMapData), Robot
//                             and Both are drawn by PadSpan from that data: its
//                             floor and walls, small names in Robot and none in
//                             Both, never the picture's room bubbles, icons,
//                             numbers or furniture (the owner, 2026-11-30: "why
//                             on earth would you cover over so much of the map
//                             with this junk").
//   settingsPart(kit, s, st)  The robot's own settings: every select, switch,
//                             number, button and time entity its Home Assistant
//                             integration has on the robot's device, each with
//                             its control. Open, until folded by hand (the owner
//                             never saw them folded); inside, a button per group
//                             with its count, and the picked group's settings
//                             (2026-12-01: "the list below the map is too
//                             long"). What changes the robot's map or its rooms'
//                             names is setup: off a wall, asked first elsewhere.
//
// Calls only Home Assistant's own services from the browser (hass.callService),
// and only when a control is used: nothing is set on its own (the owner keeps
// the robot's volume at 0, and its cleaning mode is his to change).

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill }));
// The link's drawing and transforms (one path: the Mapping block's fit preview draws the same way).
const L = await import(`./robovac_link.js${_shared}`)
  .catch(() => import(`./robovac_link.js${new URL(import.meta.url).search}`)).catch(() => null);
// The robot's vacuum or mop choice (robovac_mode.js): its setting leads the Mopping group. Optional.
const M = await import(`./robovac_mode.js${_shared}`)
  .catch(() => import(`./robovac_mode.js${new URL(import.meta.url).search}`)).catch(() => null);

export const MAP_EVERY_MS = 10000;
export const VIEW_KEY = "padspan_ha.robot_map_view";
const VIEWS = [["robot", () => t("Robovac")], ["house", () => t("House")], ["both", () => t("Both")]];

/** Home Assistant as it is now: the page's own (its states change under the card), else the one the card was opened
 *  with. */
export function liveHass(api) {
  try {
    const h = typeof document !== "undefined" && document.querySelector ? document.querySelector("home-assistant") : null;
    if (h && h.hass && h.hass.states) return h.hass;
  } catch (_) { /* no page */ }
  return (api && api.hass) || null;
}

/** The card's robot as a Home Assistant vacuum: through Home Assistant its driver's entity; a robot running Valetudo
 *  at its address, its vacuum entity where one is known (the status's own_entity), else the link's. "" for none. */
export function vacuumOf(s) {
  return (s && s.driver && s.driver.entity_id) || (s && s.link && s.link.vacuum_entity) || (s && s.own_entity) || "";
}

/** A select's option in words: Home Assistant's own translation where the page has it (formatEntityState), else the
 *  option with its underscores as spaces ("sweeping_and_mopping": "Sweeping and mopping"). */
export function optionWords(h, st, option) {
  try { if (h && typeof h.formatEntityState === "function" && st) { const w = h.formatEntityState(st, option); if (w) return String(w); } } catch (_) { /* its own below */ }
  const s = String(option).replace(/_/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** The robot's map camera with a picture: {id, pic, cal}, or null. A robot running Valetudo over MQTT has none: its
 *  camera carries Valetudo's map data, not a picture of the map. */
function cameraOf(s, h) {
  const d = s && s.driver, cam = d && d.kind !== "valetudo_mqtt" ? d.camera : null;
  const cs = cam && h && h.states ? h.states[cam] : null;
  const pic = cs && cs.state !== "unavailable" && cs.attributes ? cs.attributes.entity_picture : null;
  return pic ? { id: cam, pic: String(pic), cal: cs.attributes.calibration_points } : null;
}

const stored = () => { try { return localStorage.getItem(VIEW_KEY) || ""; } catch (_) { return ""; } };
const store = (v) => { try { localStorage.setItem(VIEW_KEY, v); } catch (_) { /* private browsing */ } };

/** What the map can draw now: {cam, md, rooms, toWorld, views: ["robot" | "house" | "both", ...]}. A robot running
 *  Valetudo at its address has no camera: its map data comes with the status (map_data, from the map PadSpan reads
 *  from it), so Robot and Both are drawn from that, as for a camera serving map data. */
export function mapViews(s, st, h) {
  const fm = st && st.floorMap, cam = cameraOf(s, h);
  // The status carries it on the reads that ask for it; the card keeps it in between (st.mapData).
  const sm = (s && s.map_data) || (st && st.mapData) || null;
  const md = !cam && sm && typeof sm === "object" && Number(sm.grid) > 0 ? sm : null;
  const rooms = fm && L ? L.roomShapes(fm.rooms, fm.floor_id) : [];
  const toWorld = cam && rooms.length && L ? L.cameraToWorld(fm.to_m, cam.cal) : null;
  const linked = !!(md && rooms.length && Array.isArray(fm.to_m) && fm.to_m.length === 6);
  const views = VIEWS.map(v => v[0]).filter(k => (k === "robot" ? !!(cam || md) : k === "house" ? rooms.length > 0 : !!toWorld || linked));
  return { cam, md, rooms, toWorld, fm, views };
}

/** The drawing for House or Both (robovac_link.js houseSvg, in world metres): the rooms, the robot's map under them
 *  for Both (its own data where its camera serves it, without a name of its own: the house's names are there; else
 *  its picture), and where the robot is now. */
function drawing(M, g, live) {
  const spot = live && Number.isFinite(live.x_m) && Number.isFinite(live.y_m) && (!live.floor_id || live.floor_id === g.fm.floor_id)
    ? [live.x_m, live.y_m] : null;
  const both = M.view === "both";
  const md = both && M.md && Array.isArray(g.fm.to_m) && g.fm.to_m.length === 6 ? M.md : null;
  const m = md ? L.compose(g.fm.to_m, L.gridToRobot(md)) : both && M.url ? g.toWorld : null;
  const [w, h] = md ? [md.w, md.h] : [M.w, M.h];
  const corners = m ? [[0, 0], [w, 0], [0, h], [w, h]].map(([x, y]) => L.apply(m, x, y)) : [];
  const vb = L.viewBox(g.rooms, null, null, spot ? [...corners, spot] : corners);
  const under = !m ? "" : md
    ? `<g data-robot-map-data="1" transform="${L.svgMatrix(m)}">${L.mapDataSvg(md, true)}</g>`
    : `<image data-robot-picture="1" href="${L.xml(M.url)}" x="0" y="0" width="${M.w}" height="${M.h}" preserveAspectRatio="none" opacity="0.8"`
      // At full precision: a metre per pixel is about 0.016, and 3 decimals would move a far corner by half a metre.
      + ` transform="${L.svgMatrix(m)}"/>`;
  const html = L.houseSvg(g.rooms, vb, (u) => under
    + (spot ? `<circle data-robot-now="1" cx="${L.q(spot[0])}" cy="${L.q(spot[1])}" r="${L.q(u * 1.6)}" fill="#5eead4" stroke="#0a140e" stroke-width="${L.q(u * 0.4)}"/>` : ""));
  return { html, ratio: vb[2] / vb[3] };
}

/** Robot, from its map data: its rooms in soft colours, its walls, its rooms' names small, its dock and where it is,
 *  in its own frame (y up: turned as its picture is; Valetudo's y runs down, as its own app draws it: y_down). */
function robotDrawing(md) {
  const down = md.y_down === true;
  const sx = (X) => (X - md.left) / md.grid, sy = (Y) => (down ? (Y - md.top) / md.grid : md.h - (Y - md.top) / md.grid);
  const fs = Math.max(md.w, md.h) / 48, n = (v) => L.q(v);
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${md.w} ${md.h}" preserveAspectRatio="xMidYMid meet" style="width:100%;height:100%;display:block">`,
    down ? `<g>${L.mapDataSvg(md, false)}</g>` : `<g transform="matrix(1 0 0 -1 0 ${md.h})">${L.mapDataSvg(md, false)}</g>`];
  for (const r of md.names) {
    out.push(`<text data-robot-room="1" x="${n(sx(r.x))}" y="${n(sy(r.y))}" font-size="${n(fs)}" text-anchor="middle" dominant-baseline="middle" fill="#e2e8f0" stroke="#0a140e" stroke-width="${n(fs * 0.3)}" paint-order="stroke" font-family="Inter,system-ui,sans-serif">${L.xml(r.name)}</text>`);
  }
  if (md.dock) out.push(`<circle data-dock="1" cx="${n(sx(md.dock[0]))}" cy="${n(sy(md.dock[1]))}" r="${n(fs * 0.45)}" fill="#fbbf24" stroke="#0a140e" stroke-width="${n(fs * 0.12)}"/>`);
  if (md.robot) out.push(`<circle data-robot-now="1" cx="${n(sx(md.robot[0]))}" cy="${n(sy(md.robot[1]))}" r="${n(fs * 0.55)}" fill="#5eead4" stroke="#0a140e" stroke-width="${n(fs * 0.15)}"/>`);
  out.push("</svg>");
  return { html: out.join(""), ratio: md.w / md.h };
}

/** The robot's map section (see the top). st.robotMap keeps its picture and drawing between the card's redraws, so
 *  nothing flickers and the picture is read only every MAP_EVERY_MS. */
export function mapPart(kit, s, st) {
  const { mk, C } = kit;
  const M = st.robotMap || (st.robotMap = { node: mk("div", "margin:6px 0"), img: null, cam: "", want: "", url: "", w: 0, h: 0, err: false, html: "" });
  const g = mapViews(s, st, liveHass(kit.api));
  // A wall with nothing to draw: no section (the note below is setup guidance, and setup stays off a wall).
  if (!g.views.length && kit.api && kit.api.kiosk) return null;
  const box = mk("div");
  box.appendChild(mk("div", C.h, t("The robovac's map")));
  if (!g.views.length) {
    box.appendChild(mk("div", C.muted, s && s.driver
      ? t("Its Home Assistant integration has no map camera for it, and its map isn't linked onto a floor yet.")
      : t("The robovac's map shows here for a robovac through Home Assistant with a map camera, or once its map is linked onto a floor.")));
    return box;
  }
  if (g.cam && g.cam.id !== M.cam) Object.assign(M, { cam: g.cam.id, want: "", url: "", err: false, md: null, mdKey: "" });

  const paint = () => {
    const n = M.node;
    if (M.view === "robot" && M.md) {
      const d = robotDrawing(M.md);
      n.style.cssText = `margin:6px 0;width:100%;aspect-ratio:${L.q(d.ratio)};max-height:46vh;border-radius:8px;background:#0a140e`;
      if (d.html !== M.html) { M.html = d.html; n.innerHTML = d.html; }
      return;
    }
    if (M.view === "robot" || (M.view === "both" && !M.url && !M.md)) {
      n.style.cssText = "margin:6px 0";
      if (!M.url) { n.innerHTML = ""; n.appendChild(mk("div", C.muted, M.err ? t("The robovac's map could not be read just now.") : t("Reading the robovac's map…"))); M.html = ""; return; }
      if (!M.img) { M.img = mk("img", "display:block;width:100%;height:auto;max-height:46vh;object-fit:contain;border-radius:8px;background:#0a140e"); M.img.alt = t("The robovac's map"); }
      if (M.imgUrl !== M.url) { M.imgUrl = M.url; M.img.src = M.url; }
      if (n.firstChild !== M.img || n.children.length !== 1) { n.innerHTML = ""; n.appendChild(M.img); }
      M.html = "";
      return;
    }
    const d = drawing(M, g, s && s.live);
    n.style.cssText = `margin:6px 0;width:100%;aspect-ratio:${L.q(d.ratio)};max-height:46vh;border-radius:8px;background:#0a140e`;
    if (d.html !== M.html) { M.html = d.html; n.innerHTML = d.html; }
  };

  const fill = () => {
    while (box.children.length > 1) box.removeChild(box.lastChild);
    // A robot running Valetudo at its address: its map data as the status brought it (no read of its own).
    if (!g.cam && g.md) M.md = g.md;
    M.view = g.views.includes(stored()) ? stored() : g.views[0];
    if (g.views.length > 1) {
      const row = mk("div", C.row);
      row.setAttribute("data-robovac", "map-views");
      for (const [k, name] of VIEWS.filter(v => g.views.includes(v[0]))) {
        const b = kit.button(name(), async () => { store(k); fill(); }, k === M.view);
        b.setAttribute("aria-pressed", k === M.view ? "true" : "false");
        b.setAttribute("data-view", k);
        row.appendChild(b);
      }
      box.appendChild(row);
    }
    // Its map data, read again once each MAP_EVERY_MS where its camera serves it: drawn by PadSpan (see the top). An
    // image entity (Roborock's, Ecovacs's map picture: robot_ha._companions) serves none, so it is never asked.
    if (M.view !== "house" && g.cam && g.cam.id.startsWith("camera.")) {
      const tick = Math.floor(Date.now() / MAP_EVERY_MS), cam = g.cam.id;
      if (M.mdKey !== `${cam}:${tick}`) {
        M.mdKey = `${cam}:${tick}`;
        L.readMapData(liveHass(kit.api), cam).then((md) => { if (md && M.cam === cam) { M.md = md; paint(); } });
      }
    }
    // The picture, read again once each MAP_EVERY_MS: loaded aside, then swapped in with its size (Both needs it);
    // drawn only where its camera serves no map data.
    if (M.view !== "house" && g.cam) {
      const want = g.cam.pic + (g.cam.pic.includes("?") ? "&" : "?") + "ps=" + Math.floor(Date.now() / MAP_EVERY_MS);
      if (want !== M.want) {
        M.want = want;
        const im = new Image();
        im.onload = () => { if (M.want !== want) return; Object.assign(M, { url: want, w: im.naturalWidth || 0, h: im.naturalHeight || 0, err: false }); paint(); };
        im.onerror = () => { if (M.want !== want) return; M.err = true; paint(); };
        im.src = want;
      }
    }
    paint();
    box.appendChild(M.node);
  };
  fill();
  return box;
}

// ── the robot's own settings ──

const DOMAINS = ["select", "switch", "number", "button", "time"];
// Each setting's group (the owner, 2026-12-01: "sort the robovac card options into groups, the list below the map is
// too long": his P10 has 93), by whole words in its translation key (always English, whatever language Home Assistant
// writes entity ids in), its entity id without the robot's own name in front, and its name: the first group that
// matches; the rest are Other. Checked against the owner's P10 (Tasshack dreame_vacuum) and the sources of Roborock,
// Ecovacs, Valetudo over MQTT and xiaomi_miio (2026-12-01): a mop setting never in Sound, the station's never in
// Cleaning, a robot named "Robot Mop" or "ModernQuietHedgehog" sorted like any other.
const GROUPS = [
  ["rooms", /\broom \d+\b/, () => t("Rooms")],
  ["map", /\b(maps?|mapping)\b/, () => t("Map")],
  ["dnd", /\b(dnd|do not disturb)\b/, () => t("Do not disturb")],
  ["care", /\b(reset|consumables?|lifespan|clear warning|resolve dock error|self repair)\b/, () => t("Maintenance")],
  ["dock", /\b(dock|station|base|empty|emptying|dustbin|dust collection|dust collecting|self clean|drying|dry|wash|washing|rewashing|detergent|water tank|refilling|draining|sterilization|electrolysis|water temperature|mount mop|change mop|charging)\b/, () => t("Dock & station")],
  ["mop", /\b(mop|mops|mopping|water|wetness|wet|humidity|swing|extend)\b/, () => t("Mopping")],
  ["sound", /\b(volume|voice|sound|audio|language|speaker|locate|prompt)\b/, () => t("Sound")],
  ["clean", /\b(clean|cleaning|recleaning|cleangenius|suction|fan|carpets?|route|mode|edge|corners?|coverage|intensity|repeats?|cycles|times|count|sequence|resume|continuous|customized|preference|boost|passes|particles|side reach|gap)\b/, () => t("Cleaning settings")],
  ["obstacle", /\b(obstacles?|avoidance|detection|detect|ai|pet|camera|fill light|pictures?|human|collision|stain|recognition|furniture|crossing)\b/, () => t("Obstacles & camera")],
];
const ORDER = ["clean", "mop", "dock", "obstacle", "sound", "dnd", "care", "map", "rooms", "other"];
/** The group whose settings show, kept per browser ("" or none: only the groups' buttons). */
export const GROUP_KEY = "padspan_ha.robot_settings_group";
// A button that resets or deletes something asks first.
const RESETS = /\b(reset|delete|clear|remove|erase|forget|factory|wipe)\b/;
// What changes the robot's map or its rooms' names (setup: off a wall, asked first everywhere else). The robot's map
// picked: another map breaks PadSpan's link to this floor. Its rooms' names and whether they show: what Name the rooms
// set up from PadSpan's floor plan.
const MAP_PICK = /\b(selected|active|current) map\b/;
const ROOM_SETUP = /\b(name|visibility)\b/;
const words = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

/** The robot's own settings, from Home Assistant's entity registry on the page (hass.entities): every select, switch,
 *  number, button and time entity on the device of `vacuum`, shown (not hidden or disabled) and available now, as
 *  [{eid, dom, name, group, room, st, resets, setup}] by group, then room, then name. Its name without the device's
 *  name in front. */
export function ownSettings(h, vacuum) {
  const ents = (h && h.entities) || {}, states = (h && h.states) || {};
  const dev = vacuum && ents[vacuum] ? ents[vacuum].device_id : null;
  if (!dev) return [];
  const d = (h.devices || {})[dev] || {}, vs = states[vacuum];
  const prefix = String(d.name_by_user || d.name || (vs && vs.attributes && vs.attributes.friendly_name) || "").trim().toLowerCase();
  const out = [];
  for (const [eid, e] of Object.entries(ents)) {
    const dom = eid.split(".")[0], st = states[eid];
    if (!e || e.device_id !== dev || !DOMAINS.includes(dom) || e.hidden === true || e.hidden_by || e.disabled_by) continue;
    if (!st || st.state === "unavailable") continue;
    let name = String((st.attributes && st.attributes.friendly_name) || e.name || eid).trim();
    if (prefix && name.toLowerCase().startsWith(prefix + " ")) name = name.slice(prefix.length + 1).trim();
    out.push({ eid, dom, name, st, tk: String(e.translation_key || "") });
  }
  // A device name that is not the start of its settings' names (an integration naming its robot "P10  P10"): the
  // robot's own name once, where its friendly name is that name twice.
  const fn = String((vs && vs.attributes && vs.attributes.friendly_name) || "").trim().split(/\s+/);
  const half = fn.length % 2 === 0 && fn.slice(0, fn.length / 2).join(" ").toLowerCase() === fn.slice(fn.length / 2).join(" ").toLowerCase()
    ? fn.slice(0, fn.length / 2).join(" ").toLowerCase() : "";
  if (half && half !== prefix) for (const x of out) if (x.name.toLowerCase().startsWith(half + " ")) x.name = x.name.slice(half.length + 1).trim();
  // The robot's own name off its entity ids too, so a robot named "Robot Mop" puts nothing in Mopping by its name.
  const mine = [slug(prefix), slug(half), slug(vacuum.split(".")[1])].filter(Boolean);
  for (const x of out) {
    let id = x.eid.split(".")[1];
    for (const p of mine) if (id.startsWith(p + "_")) { id = id.slice(p.length + 1); break; }
    let said = x.name.toLowerCase();
    for (const p of [prefix, half]) if (p && said.startsWith(p + " ")) said = said.slice(p.length + 1);
    const w = ` ${words(x.tk)} ${words(id)} ${words(said)} `;
    x.group = (GROUPS.find(gr => gr[1].test(w)) || ["other"])[0];
    const rn = x.group === "rooms" ? /\broom (\d+)\b/.exec(words(id)) : null;
    x.room = rn ? Number(rn[1]) : 0;
    x.resets = x.dom === "button" && RESETS.test(w);
    x.setup = x.group === "map" || (x.group === "rooms" && x.dom === "select" && ROOM_SETUP.test(` ${words(x.tk)} ${words(id)} `));
    x.mapPick = x.group === "map" && x.dom === "select" && MAP_PICK.test(w);
    x.mapping = x.group === "map" && x.dom === "button" && /\bmapping\b/.test(w);
    x.name = x.name.charAt(0).toUpperCase() + x.name.slice(1);
  }
  // Each room's settings under the robot's name for the room: its name setting's state, else its number.
  const label = {};
  for (const x of out) {
    if (!x.room || label[x.room]) continue;
    const nm = out.find(y => y.room === x.room && y.dom === "select" && /\bname\b/.test(` ${words(y.tk)} ${words(y.eid)} `));
    const s = nm && nm.st && typeof nm.st.state === "string" ? nm.st.state.trim() : "";
    label[x.room] = s && !["unknown", "none", ""].includes(s.toLowerCase()) ? s : "";
  }
  for (const x of out) if (x.room) x.roomName = label[x.room] || t("Room {n}", { n: x.room });
  // The setting that says vacuum, mop or both (robovac_mode.js) leads Mopping (the owner, 2026-12-08: "Mop extend: on"
  // there read as mopping while this, under Cleaning settings, said Sweeping).
  const mode = M ? M.modeOf(h, vacuum) : null;
  for (const x of out) if (mode && x.eid === mode.eid) { x.group = "mop"; x.lead = true; }
  return out.sort((a, b) => ORDER.indexOf(a.group) - ORDER.indexOf(b.group) || (b.lead ? 1 : 0) - (a.lead ? 1 : 0)
    || a.room - b.room || a.name.localeCompare(b.name));
}

const storedGroup = () => { try { return localStorage.getItem(GROUP_KEY) || ""; } catch (_) { return ""; } };
const storeGroup = (v) => { try { if (v) localStorage.setItem(GROUP_KEY, v); else localStorage.removeItem(GROUP_KEY); } catch (_) { /* private browsing */ } };

/** The robot's own settings section, or null where its integration has none (or it is not through Home Assistant).
 *  Open until folded by hand (st.ownOpen false): the owner never found them folded. Inside, one button per group with
 *  its count, and the settings of the group picked (the owner, 2026-12-01: there can be 90 and more). */
export function settingsPart(kit, s, st) {
  const { mk } = kit;
  const vacuum = vacuumOf(s);
  // On a wall, nothing that changes the robot's map or its rooms' names: that is setup (the card keeps setup off a wall).
  const wallNow = !!(kit.api && kit.api.kiosk);
  const h = liveHass(kit.api), list = ownSettings(h, vacuum).filter(x => !(wallNow && x.setup));
  if (!list.length) return null;
  const box = mk("div");
  const head = mk("button", "all:unset;box-sizing:border-box;display:block;cursor:pointer;width:100%;font-weight:700;font-size:14px;"
    + "margin:14px 0 4px;padding-top:10px;border-top:1px solid rgba(120,190,155,.15)");
  head.type = "button";
  head.setAttribute("data-robovac", "own-settings");
  const open = () => st.ownOpen !== false;
  head.addEventListener("click", (e) => { e.stopPropagation(); st.ownOpen = !open(); fill(); });
  const fill = () => {
    while (box.firstChild) box.removeChild(box.firstChild);
    head.textContent = `${open() ? "▾" : "▸"} ${t("The robovac's own settings ({n})", { n: list.length })}`;
    head.setAttribute("aria-expanded", open() ? "true" : "false");
    box.appendChild(head);
    if (open()) groups(kit, box, list, fill);
  };
  fill();
  return box;
}

/** The robot's obstacle photos switch (the Dreame integration's "AI obstacle picture", on the robot's device), or
 *  null where it has none. */
export function photoSwitchOf(h, vacuum) {
  return ownSettings(h, vacuum).find(x => x.dom === "switch" && (x.tk === "ai_obstacle_picture" || /_ai_obstacle_picture$/.test(x.eid))) || null;
}
/** Its camera's spoken message (the Dreame integration's "Streaming voice prompt", on the robot's device): what speaks
 *  when its camera patrol takes it to a spot, whatever its volume (robot_dreame.DreameDriver.patrols). Null where it
 *  has none. */
export function voicePromptOf(h, vacuum) {
  return ownSettings(h, vacuum).find(x => x.dom === "switch" && (x.tk === "streaming_voice_prompt" || /_streaming_voice_prompt$/.test(x.eid))) || null;
}
/** In 3D (2026-12-13, the owner: "setup control to turn this on in the card"): where the robot's map goes in the 3D
 *  house (Furnish's From the robot's map: furniture, rugs, doorways and openings, floors; its furniture and floors one
 *  press away), and where the robot keeps photos of what it finds, their switch, for each room's floor colour. A tap
 *  sets the robot's own setting through its Home Assistant integration, as its settings below do. Null on a wall, or
 *  for a robot with neither. */
export function floorsPart(kit, s, opts) {
  const { mk, C } = kit;
  if (kit.api && kit.api.kiosk) return null;
  const vacuum = vacuumOf(s), h = liveHass(kit.api), sw = photoSwitchOf(h, vacuum);
  if (!vacuum || !(s && s.link && s.link.map && s.link.on !== false)) return null;      // its map linked onto a floor
  const box = mk("div", "margin-top:12px");
  box.setAttribute("data-robovac", "in-3d");
  box.appendChild(mk("div", "font-weight:700;font-size:14px", t("In 3D")));
  // Build furniture from its map (2026-12-13, the owner): straight to Furnish, its map under the house and the plain
  // pieces it found placed as one step to keep with Save (live_aboard_furnish.js robotBuild). Only where Furnish can
  // show this robot's map (the status's furnish block: PadSpan Pro, Live Aboard on, its map linked).
  const fb = s.furnish || {};
  // What its map really carries, counted (robot_furnish.arrived): a photo that never came is never left to be guessed.
  const got = fb.arrived;
  if (got) {
    const n = (k) => Number(got[k]) || 0;
    const line = mk("div", C.muted, t("Its map has sent PadSpan: rooms {rooms}, rugs {rugs}, furniture {furniture}, obstacles {obstacles}, photos {photos}.",
      { rooms: n("rooms"), rugs: n("rugs"), furniture: n("furniture"), obstacles: n("obstacles"), photos: n("photos") }));
    line.setAttribute("data-robovac", "arrived");
    box.appendChild(line);
    if (!n("photos")) box.appendChild(mk("div", C.muted, t("No photo has come from it yet, so it can't give your floors their colours. A photo from your phone can: Mapping → Furnish, tap a room's floor, Read the floor from a photo.")));
  }
  if (fb.allowed && opts && typeof opts.build === "function") {
    // Rugs and Furniture (the owner, 2026-12-14: "Add a switch to import rugs in the robovac card and furniture page"):
    // what Build lays out, one house setting each (robot_build_rugs / robot_build_furniture, both on by default),
    // the same two switches as Furnish's. Rugs alone: Build lays out just its rugs.
    const rugsOn = fb.rugs !== false, furnOn = fb.furniture !== false;
    const nRugs = Number(fb.plain_rugs) || 0, nFurn = Math.max(0, (Number(fb.plain) || 0) - nRugs);
    const n = (rugsOn ? nRugs : 0) + (furnOn ? nFurn : 0);
    const label = furnOn ? (n ? t("Build furniture from its map ({n})", { n }) : t("Build furniture from its map"))
      : (n ? t("Lay out its rugs ({n})", { n }) : t("Lay out its rugs"));
    const b = kit.button(label, () => opts.build(), true, !rugsOn && !furnOn);
    b.setAttribute("data-robovac", "build-furniture");
    b.style.cssText += ";margin-top:6px";
    box.appendChild(b);
    const picks = mk("div", C.row);
    picks.setAttribute("data-robovac", "build-kinds");
    const setPick = (key, on) => (typeof opts.setKind === "function" ? kit.doing(() => opts.setKind(key, on))() : null);
    for (const [key, on, name] of [["robot_build_rugs", rugsOn, t("Rugs")], ["robot_build_furniture", furnOn, t("Furniture")]]) {
      const pb = kit.button(`${on ? "✓ " : ""}${name}`, () => setPick(key, !on), on);
      pb.setAttribute("role", "switch");
      pb.setAttribute("aria-checked", on ? "true" : "false");
      pb.setAttribute("data-robovac", key);
      picks.appendChild(pb);
    }
    box.appendChild(picks);
    box.appendChild(mk("div", C.muted, fb.plain
      ? t("Opens Mapping → Furnish with its map under the house and places the beds, sofas, tables, counters and rugs it found, to drag and change. One Undo takes them back; nothing is kept until Save.")
      : fb.pieces
        ? t("Opens Mapping → Furnish with its map under the house: tap each shape it found to say what it is.")
        : t("Opens Mapping → Furnish with its map under the house. What it drove round shows there after two cleans, its rugs after one.")));
  }
  // Floors from the robot (2026-12-13, the owner: "need a shortcut to there from robovac card"): straight to Furnish,
  // its Build ▾ → Floors from the robot pressed there (live_aboard_furnish.js robotBuild → robotFloors). Only where
  // Furnish offers it for this robot (the furnish block's floors).
  if (fb.allowed && fb.floors && opts && typeof opts.build === "function") {
    const f = kit.button(t("Floors from the robovac"), () => opts.build("floors"), true);
    f.setAttribute("data-robovac", "build-floors");
    f.style.cssText += ";margin-top:6px";
    box.appendChild(f);
    box.appendChild(mk("div", C.muted, t("Opens Mapping → Furnish and gives each room with no floor chosen yet the floor type the robovac's app keeps for it. Where it has photos of what it found, Send there gives the floors their colours too. One Undo takes them back; nothing is kept until Save.")));
  }
  box.appendChild(mk("div", C.muted, t("In the 3D house, Mapping → Furnish → Build ▾ → From the robovac's map has its furniture, rugs, doorways and openings, and each room's floor.")));
  if (!sw) return box;
  const on = sw.st.state === "on";
  const row = mk("div", C.row);
  const b = kit.button(on ? t("On") : t("Off"), () => kit.doing(() => h.callService("switch", on ? "turn_off" : "turn_on", { entity_id: sw.eid }))(), on);
  b.setAttribute("role", "switch");
  b.setAttribute("aria-checked", on ? "true" : "false");
  b.setAttribute("data-robovac", "floor-photos");
  row.append(mk("span", "font-size:12px;flex:1 1 160px", t("Photos of what it finds, for each floor's colour")), b);
  box.appendChild(row);
  box.appendChild(mk("div", C.muted, t("Its photos go through the robovac maker's cloud and can show people or pets. PadSpan sends them to the AI in Settings → AI only when you press Send in Furnish's Floors from the robovac.")));
  return box;
}

/** The groups' buttons, then the picked group's settings, each with its control. */
function groups(kit, box, list, fill) {
  const { mk, C } = kit;
  box.appendChild(mk("div", C.muted, t("From its own Home Assistant integration: a change here goes straight to the robovac.")));
  const present = ORDER.filter(g => list.some(x => x.group === g));
  const pick = present.includes(storedGroup()) ? storedGroup() : "";
  const row = mk("div", C.row);
  row.setAttribute("data-robovac", "own-groups");
  for (const g of present) {
    const gr = GROUPS.find(x => x[0] === g), n = list.filter(x => x.group === g).length;
    const b = kit.button(`${gr ? gr[2]() : t("Other")} · ${n}`, async () => { storeGroup(g === pick ? "" : g); fill(); }, g === pick);
    b.setAttribute("data-group", g);
    b.setAttribute("aria-pressed", g === pick ? "true" : "false");
    row.appendChild(b);
  }
  box.appendChild(row);
  if (pick) controls(kit, box, list.filter(x => x.group === pick));
}

/** Each setting's row, with its control (a room's under the room's name). */
function controls(kit, box, list) {
  const { mk, C } = kit;
  // A service call, then the card read again (its redraw shows the state Home Assistant has then).
  const svc = (dom, service, data) => kit.doing(() => liveHass(kit.api).callService(dom, service, data))();
  // A yes or no in the card's own box (kit.ask: the host's, which never freezes a wall), else the browser's confirm.
  const ask = async (q) => {
    try { return typeof kit.ask === "function" ? (await kit.ask(q, t("Go ahead"))) === true : confirm(q); } catch (_) { return false; }
  };
  // What changes the robot's map or its rooms' setup is asked first, in words that say what it touches.
  const setupAsk = (x) => ask(x.mapPick
    ? t("{name}: another map breaks PadSpan's link to this floor and its presets until it is linked again. Go ahead?", { name: x.name })
    : x.mapping
      ? t("{name}: the robovac starts mapping now, without the checks Map this floor makes first (the robovac charging on its dock, with enough battery). Go ahead?", { name: x.name })
      : x.group === "rooms"
        ? t("{name}: PadSpan's presets and room names go by the robovac's rooms as they were named from your floor plan. Go ahead?", { name: x.name })
        : t("{name}: this changes the robovac's map, which PadSpan's link to this floor and its presets go by. Go ahead?", { name: x.name }));
  const keep = (i) => { i.addEventListener("keydown", (e) => e.stopPropagation()); return i; };
  let room = -1;
  for (const x of list) {
    if (x.room && x.room !== room) {
      room = x.room;
      box.appendChild(mk("div", "font-size:13px;font-weight:700;margin-top:8px", x.roomName));
    }
    // A room's setting by what it is: "Order Laundry" under Laundry reads "Order".
    let said = x.name;
    if (x.room) {
      const esc = (v) => String(v).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      said = said.replace(new RegExp(`\\b${esc(x.roomName)}\\b`, "i"), " ").replace(/\broom \d+\b/i, " ").replace(/\s+/g, " ").trim() || x.name;
      said = said.charAt(0).toUpperCase() + said.slice(1);
    }
    const row = mk("div", C.row), a = x.st.attributes || {};
    row.setAttribute("data-entity", x.eid);
    row.appendChild(mk("span", "font-size:12px;flex:1 1 160px", said));
    const id = { entity_id: x.eid };
    if (x.dom === "select") {
      const sel = keep(mk("select", C.input));
      // Each option in words (2026-12-08: "make the card modes far more clear"), its value the robot's own.
      const hn = liveHass(kit.api);
      for (const o of Array.isArray(a.options) ? a.options : []) { const op = mk("option", null, optionWords(hn, x.st, o)); op.value = String(o); sel.appendChild(op); }
      sel.value = x.st.state;
      sel.addEventListener("change", async () => {
        if (sel.blur) sel.blur();
        const want = sel.value;
        if (x.setup && !(await setupAsk(x))) { sel.value = x.st.state; return; }
        svc("select", "select_option", { ...id, option: want });
      });
      row.appendChild(sel);
    } else if (x.dom === "switch") {
      const on = x.st.state === "on";
      const b = kit.button(on ? t("On") : t("Off"), async () => {
        if (x.setup && !(await setupAsk(x))) return;
        await svc("switch", on ? "turn_off" : "turn_on", id);
      }, on);
      b.setAttribute("role", "switch");
      b.setAttribute("aria-checked", on ? "true" : "false");
      row.appendChild(b);
    } else if (x.dom === "number") {
      const unit = a.unit_of_measurement ? " " + a.unit_of_measurement : "";
      // A number box and Set: a slider on a phone changes the robot's volume from a stray tap while scrolling.
      const i = keep(mk("input", `${C.input};min-width:80px;width:90px`)), val = mk("span", "font-size:12px;min-width:24px", unit.trim());
      i.type = "number";
      for (const k of ["min", "max", "step"]) if (Number.isFinite(Number(a[k])) && a[k] !== null && a[k] !== undefined) i[k] = String(a[k]);
      i.value = x.st.state;
      const set = kit.button(t("Set"), async () => {
        const v = Number(i.value), lo = Number(a.min), hi = Number(a.max);
        if (!Number.isFinite(v) || (Number.isFinite(lo) && v < lo) || (Number.isFinite(hi) && v > hi)) { i.value = x.st.state; return; }
        if (String(v) !== String(Number(x.st.state))) await svc("number", "set_value", { ...id, value: v });
      });
      row.append(i, val, set);
    } else if (x.dom === "time") {
      const i = keep(mk("input", `${C.input};min-width:110px`));
      i.type = "time"; i.step = "1"; i.value = x.st.state;
      i.addEventListener("change", () => {
        if (i.blur) i.blur();
        if (/^\d\d:\d\d(:\d\d)?$/.test(i.value)) svc("time", "set_value", { ...id, time: i.value.length === 5 ? i.value + ":00" : i.value });
      });
      row.appendChild(i);
    } else {
      row.appendChild(kit.button(t("Press"), async () => {
        if (x.resets && !(await ask(t("{name}: this resets or deletes something on the robovac. Go ahead?", { name: said })))) return;
        if (!x.resets && x.setup && !(await setupAsk(x))) return;
        await svc("button", "press", id);
      }));
    }
    box.appendChild(row);
  }
}
