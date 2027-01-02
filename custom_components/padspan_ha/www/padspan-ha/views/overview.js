// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html

// The files the Overview is drawn with, asked for all at once (graphics review item 9, faster first open): each was
// awaited before the next was even asked for, one round trip after another, and the first map waited for all of them.
// Each keeps the ?b= of this file's own address (docs/06_UI_CACHE_BUSTING.md) and its own way of failing: one with a
// .catch is optional, as it always was; any other one failing fails this module, as before. The pattern on the left
// and the list on the right go in the same order (tests/test_first_open.py holds each pair to the file's exports).
const [
  { deviceName, deviceWhat, listWhat, addressBadge, fadeFor, groupRows, firstFew, serviceWords, serviceHow },
  { fabricFrame, barrierNoReading },
  FIT,
  { render2DMap },
  { mergeObjectLayer, trailPush, trailSvg, trailReframe, prefersStill, keepLoopPhase, drawnSpots, spotsMoved },
  { tierAtLeast: _ovTierAtLeast, surfacesForEdition: _ovSurfaces },
  HELD,
  { iphoneGuideOn, isApplePhone, iphoneRowMeta, iphoneRowButton, iphoneKeyHelp, keyFields, linkKey, linkFailedText, irkAdd, noPhonesText, helpNoteText, transmitterAdvice, phoneRowName },
  { t, tn },
  { whosWhereCard, followedOf },
  { locationHealthLine },
  { middleOf, placeDevices, atEdge },
  MG,
  PL,
  { switchedOffLines },
] = await Promise.all([
  // Shared stack transform (P2-5); query inherited from our own module URL so
  // the ?b= cache-buster propagates (see docs/06_UI_CACHE_BUSTING.md).
  import(`./device_name.js${new URL(import.meta.url).search}`),
  // The metric frame the lights map draws with. Metres in, screen out, no photo
  // anywhere in it — the 3D map below uses THIS, and the stack_transform import
  // above survives only for the experimental 2D map, which is swept next.
  import(`./iso_lights.js${new URL(import.meta.url).search}`),
  // How big the house is drawn on a screen (atlas_fit.js, the Atlas wall's own rule): Fit to screen, and the floors'
  // arrangement on a wall. Optional: without it, Fit to screen does nothing and a wall keeps the saved Gap and L/R.
  import(`./atlas_fit.js${new URL(import.meta.url).search}`).catch(() => null),
  // The plan viewer (plan_viewer.js): the experimental flat map, and how a floor is framed by its plans' placements.
  import(`./plan_viewer.js${new URL(import.meta.url).search}`),
  // Keyed morph + breadcrumb trails for the object layer — see its own header
  // for why this exists: without it, every tracked dot teleports each poll.
  // keepLoopPhase: the map's looping marks (an active radio's blink) counted from the page's clock once drawn.
  import(`./iso_motion.js${new URL(import.meta.url).search}`),
  import(`./editions.js${new URL(import.meta.url).search}`),
  // A big crowd's strangers not heard for 15 minutes, asked for when the list opens with the slider past 15 minutes.
  import(`./held_objects.js${new URL(import.meta.url).search}`),
  // The iPhone setup path (#69): an iPhone's row is told about its key, never the Android-only BLE Transmitter, and
  // its Setup opens the key reader's steps (iphoneRowButton); with iphone_irk_guide on, the card's own lines say so too.
  // keyFields and linkKey: a key saved from a row gets a name and a person, as every save does.
  // If it can't load, the Overview goes on as it always was (the guide reads as off).
  // transmitterAdvice: an Android phone's row says when its BLE Transmitter is
  // set too weak to be heard well.
  import(`./iphone_irk.js${new URL(import.meta.url).search}`)
    .catch(() => ({ iphoneGuideOn: () => false, isApplePhone: () => false, iphoneRowMeta: () => "", iphoneRowButton: (c, p, b) => b,
                    iphoneKeyHelp: () => "", keyFields: null, linkKey: async () => [], linkFailedText: () => "", irkAdd: null,
                    noPhonesText: () => "", helpNoteText: () => "", transmitterAdvice: () => "", phoneRowName: (p) => p.device_name || "Phone" })),
  // The panel's words in its language (views/i18n.js; English is the key).
  import(`./i18n.js${new URL(import.meta.url).search}`),
  // "Who's where now" (whos_where.js): a house with no rooms drawn yet sees who
  // is in which room from its scanners' Home Assistant areas. If it can't
  // load, the Overview goes on as it always was.
  import(`./whos_where.js${new URL(import.meta.url).search}`)
    .catch(() => ({ whosWhereCard: () => null, followedOf: (o, s, byList) => !!byList() })),
  // How often PadSpan was right this week, and the one thing to do about it (location_health.js). Optional.
  import(`./location_health.js${new URL(import.meta.url).search}`)
    .catch(() => ({ locationHealthLine: () => null })),
  // Where a device known only by its room stands in it (room_spot.js, Live
  // Aboard's own rule): inside the room, and apart from the others there.
  import(`./room_spot.js${new URL(import.meta.url).search}`),
  // One device's marker never hides another's (marker_groups.js): markers that would
  // touch become one group with every name on one plate.
  import(`./marker_groups.js${new URL(import.meta.url).search}`),
  import(`./placed.js${new URL(import.meta.url).search}`),
  // The reminder that a receiver switched off in PadSpan still works (views/switched_off.js).
  import(`./switched_off.js${new URL(import.meta.url).search}`),
]);

// "No rooms yet" names one next step everywhere on the Overview (2026-11-21): Setup's Draw the rooms step, the step
// Setup and Getting started name, in every mode. It named three places for the same fix (Mapping → Layout, Mapping →
// Edit, Setup's step). Each place says it in one whole sentence of its own (views/i18n.js t()).
/** "Draw the rooms": Setup's own step (setup.js openStep), where this build has Setup; else nothing. */
function _drawRoomsBtn(ctx) {
  if (!ctx.actions.openSetupStep || !_ovSurfaces(["setup"], ctx.state.settings).length) return null;
  return ctx.helpers.el("button", { class: "btn inline", "data-draw-rooms": "", style: "font-size:11px;padding:2px 10px",
    onclick: () => ctx.actions.openSetupStep("rooms") }, t("Draw the rooms"));
}
// A key typed on an Apple row (both cards): its name and whose it is, saved and linked as every save is, and tied to
// this phone (irk_add device_id) so its row reads tracked by its key, and followed on the map. Any other row saves
// exactly as it always did.
function _rowKeyFields(ctx, phone) {
  if (!keyFields || !irkAdd || !isApplePhone(phone)) return null;
  const f = keyFields(ctx, { name: phone.device_name || "", person: phone.person || "", style: "font-size:10px;padding:2px 6px" });
  f.node.style.display = "none";
  return f;
}
async function _rowKeySave(ctx, phone, f, irk, force, tie = false) {
  const name = f.name() || phone.device_name || "Phone";
  const r = await irkAdd(ctx, { name, irk_hex: irk, force, follow: true,
    ...(phone.device_id ? { device_id: phone.device_id, ...(tie ? { tie: true } : {}) } : {}) });
  return r && r.canonical_id ? linkFailedText(await linkKey(ctx, r.canonical_id, name, f.person(), "overview")) : "";
}
// Its key, in words, on the line under the name: an iPhone is followed by its key alone, so it says when there is
// none; an Android phone sends its own beacon and needs none, so only a key it has is said.
function phoneKeyWords(phone) {
  return phone.has_irk ? "IRK ✓" : isApplePhone(phone) ? t("no IRK") : "";
}
// An Android phone's Setup button (both Track Your Phone cards): the Companion app's steps.
function androidSetupAlert(){
  return t("To enable phone tracking:") + "\n\n" + [
    t("Open the HA Companion App on your phone"),
    t("Go to Settings > Companion App > Manage Sensors"),
    t("Find 'BLE Transmitter' and enable it"),
    t("Turn on 'Transmit enabled'"),
    t("Restart Home Assistant"),
  ].map((s, i) => `${i + 1}. ${s}`).join("\n") + "\n\n" + t("The BLE Transmitter sensor must be registered with HA before PadSpan can track the phone.");
}

// What the Overview tab actually drew, for the opt-in report (telemetry.py
// OVERVIEW_SHOWN, held equal by tests/test_telemetry.py): the classic screen
// changes with how far a house got through setup, which settings can't tell.
// Live data only, never Pure Live's classic side. With this browser's screen
// id (client_perf.js keeps it; read here, never made or changed), Home
// Assistant counts each screen once per report and lists the first five, so
// a word is sent again at most once an hour; without one, once per page.
export const OVERVIEW_SHOWN = ["house", "house_empty", "floor_plan", "room_grid",
                               "flat", "atlas", "atlas_3d", "basic"];
// A live map that followed the poll, for the opt-in report (telemetry.py
// OVERVIEW_LIVE_FORMS, held equal by tests/test_telemetry.py; the graphics
// review's G1): overview_live:<form>:moved, once per page load, when a poll
// moved a marker on that map. Each map's updater returns how many it moved
// and its element says its form (data-padspan-poll); panel.js _overviewPolled
// and Pure Live's map send the word. Pure Live counts as itself, whatever its map's form.
export const OVERVIEW_LIVE_FORMS = ["house", "flat", "room_grid", "purelive"];
/** overview_live:<form>:moved when `moved` markers is any, else null. */
export function liveMovedWord(form, moved) {
  return moved > 0 && OVERVIEW_LIVE_FORMS.includes(form) ? `overview_live:${form}:moved` : null;
}
const _ovShownAt = new Map();      // word -> when it was last sent (0: for good)
function _ovScreenId(){
  try {
    const id = localStorage.getItem("padspan_screen_id");
    return /^[0-9a-f]{16}$/.test(id || "") ? id : "";   // "" = not made yet
  } catch (_) { return null; }                          // no storage at all
}
function _ovShown(ctx, words){
  const s = ctx.state.settings;
  if (ctx.state.view !== "overview" || ctx.state.dataMode !== "live" || !ctx.state.live?.snapshot
      || !s || !s.telemetry_enabled || !ctx.actions.telemetryEvent) return;
  const sid = _ovScreenId();
  if (sid === "") return;          // client_perf makes it on its first tick: the next draw sends
  const now = Date.now();
  for (const w of words) {
    if (!OVERVIEW_SHOWN.includes(w)) continue;
    const at = _ovShownAt.get(w);
    if (at !== undefined && (at === 0 || now - at < 3600000)) continue;
    _ovShownAt.set(w, sid ? now : 0);
    ctx.actions.telemetryEvent("overview_shown:" + w, sid ? { screen: sid } : undefined);
  }
}
// The Atlas as Overview on 3D: this browser's own Map / 3D choice
// (lights_map.js _la3dPicked, the "atlas" screen), read only.
function _ovAtlas3d(ctx){
  if (!(ctx.state.settings && ctx.state.settings.atlas_3d_enabled === true)) return false;
  try { return localStorage.getItem("padspan_lv_3d_atlas") === "1"; } catch (_) { return false; }
}
// The tilted map's turn (its ⟳ 90° button; the owner, 2026-12-24: "when turned it needs to remember the orientation"):
// kept in this browser at each press, for this PC or phone only, so never in the map's Save, which is everyone's.
// 0, 90, 180 or 270: a whole number of quarters reads as its quarter (450 as 90, -90 as 270), anything else as 0.
const _OV_TURN_KEY = "padspan_ov_turn";
function _ovKeptTurn(){
  try {
    const n = Number(localStorage.getItem(_OV_TURN_KEY));
    return Number.isInteger(n) && n % 90 === 0 ? ((n % 360) + 360) % 360 : 0;
  } catch (_) { return 0; }
}
function _ovKeepTurn(deg){
  try { localStorage.setItem(_OV_TURN_KEY, String(deg)); } catch (_) { /* no storage: kept for this page load only */ }
}
// The Gap a turned map is drawn at (display only, never saved): the saved one while no floor hides the rooms below past
// Fit to screen's own limits at the saved L/R, else the clear Gap nearest it, up or down, else the one that hides least;
// never one that hides more than the saved Gap (atlas_fit.nearestClearSpacing; shapesOf: the house turned, at spacing
// 0). Worked out once per house, turn, Gap and L/R. Unturned: the saved Gap.
const _ovTurnGaps = new WeakMap();   // model -> Map("turn|Gap|L/R" -> the Gap drawn)
function _ovTurnedGap(model, turn, fg, hg, shapesOf){
  if (!turn || !FIT || !model || typeof model !== "object") return fg;
  let byTurn = _ovTurnGaps.get(model);
  if (!byTurn) _ovTurnGaps.set(model, byTurn = new Map());
  const key = `${turn}|${fg}|${hg}`;
  if (!byTurn.has(key)) byTurn.set(key, FIT.nearestClearSpacing(shapesOf(), hg, { from: fg }));
  return byTurn.get(key);
}

/** Pro, with Settings → UI Structure → "Overview shows the Atlas" on. */
export function atlasHomeOn(ctx){
  const s = (ctx && ctx.state && ctx.state.settings) || {};
  return s.overview_atlas === true && _ovTierAtLeast(s.tier, "pro");
}

/** The Atlas as Overview: the sidebar's own Atlas page (lights_panel.js,
 *  <padspan-lights-app>), so both are the same screen. ONE element, kept on
 *  ctx.state across redraws: a fresh one per redraw would reload its map and
 *  restart its poll every time. It polls for itself; the panel's poll leaves
 *  it alone (nothing in it carries data-padspan-poll), and panel.js hands it
 *  each new hass. */
function _renderAtlasHome(ctx){
  let app = ctx.state._overviewAtlas;
  if (!app) {
    app = ctx.state._overviewAtlas = document.createElement("padspan-lights-app");
    // Inside the panel: the panel owns the wall-screen count and the build
    // check, so the Atlas skips its own (set before hass, which boots it).
    app._embedded = true;
    import(`../lights_panel.js${new URL(import.meta.url).search}`)
      .catch(() => { if (ctx.toast) ctx.toast(t("The Atlas could not load. Turn \"Show the Atlas as Overview\" off in Settings → Atlas."), true); });
  }
  if (ctx.hass) app.hass = ctx.hass;
  const wrap = document.createElement("div");
  wrap.className = "ov-atlas";
  wrap.style.cssText = ctx.state.kioskMode ? "margin:0;" : "margin:-14px;";
  wrap.appendChild(app);
  return wrap;
}

/** Pure Live's switch while the Atlas is Overview: Pure Live, or the classic
 *  Overview (which would otherwise have nowhere to live). */
export function liveSwitch(ctx){
  const { el } = ctx.helpers;
  const classic = !!ctx.state._liveClassic;
  const btn = (on, label, title, val) => {
    const b = el("button", { class: "btn inline", title, "aria-pressed": String(on),
      style: "font-size:12px;padding:4px 12px;border-radius:999px;" + (on
        ? "background:#1b4332;border-color:#52b788;color:#d8f3dc;font-weight:700"
        : "background:transparent;border-color:#2d4a3a;color:#94a3b8") }, label);
    b.addEventListener("click", () => {
      if (ctx.state._liveClassic === val) return;
      ctx.state._liveClassic = val;
      if (ctx.actions.telemetryEvent) {
        if (val) ctx.actions.telemetryEvent("live_switch_classic");
        else ctx.actions.telemetryEvent("live_switch_purelive");
      }
      ctx.actions.renderRooms();
    });
    return b;
  };
  return el("div", { class: "live-switch", style: "display:flex;gap:6px;align-items:center;margin:0 0 12px" }, [
    btn(!classic, "⚡ " + t("Live Tracker"), t("The live view"), false),
    btn(classic, "▦ " + t("Overview"), t("The classic Overview (the Overview tab shows the Atlas)"), true),
    ctx.helpers.helpBtn ? ctx.helpers.helpBtn("live_tracker", t("Help: Live Tracker")) : null,
  ].filter(Boolean));
}

/**
 * Overview — "control tower" dashboard
 *
 * Basic mode:  summary bar (rooms, objects, radios) + 3D iso map with room/beacon dots.
 * Advanced mode:  KPI cards + renderRoomGrid() SVG with heatmap + beacon pins.
 *
 * Data flow:
 *   snapshot.ble.radios            → scanner count & list
 *   snapshot.ble.advertisements    → ad monitor stream
 *   snapshot.objects.list          → all tracked objects (entities + BLE)
 *   snapshot.objects.summary       → counts, OUI breakdown
 *
 * Design rules:
 *   - Every KPI metric is clickable → opens a detail modal with the full list.
 *   - Uses `liveSnap` (not `snap`) — differs from other views. See memory note.
 *   - 3D iso map re-uses the maps list + stack transforms from the Maps tab.
 */

// Who is IN a room is present tense. An object keeps its last known room
// forever so a dropout does not erase where it was, but listing a departed one
// as an occupant says it is still standing there — a car gone for hours stayed
// chipped into the Garage row long after both its entities read not_home.
function _presentInRoom(ctx, o, room){
  if(o.room !== room) return false;
  return !ctx.helpers.isAway(o, ctx.helpers.awayTimeoutS(ctx.state.settings));
}

// A tag lent to a guest: the snapshot carries o.guest = {name, session} only
// while Guest tags are on and the tag is out on loan. Wherever the object is
// named, the guest's name leads with a small amber "Guest" pill, and the
// tag's own label stays in the tooltip. No o.guest, nothing changes.
// A translation placed inside SVG markup: plain text, escaped.
const _escT = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
function _guestName(o){ return (o && o.guest && o.guest.name) ? String(o.guest.name) : ""; }
const _GUEST_PILL_CSS = "display:inline-block;font-size:10px;line-height:14px;padding:0 6px;border-radius:999px;"
  + "background:#f59e0b1f;color:#fbbf24;border:1px solid #f59e0b88;font-weight:600;white-space:nowrap;vertical-align:middle";
function _guestPillSvg(cx, cy){
  return `<rect x="${cx-17}" y="${cy-7}" width="34" height="14" rx="7" fill="#f59e0b" fill-opacity="0.14" stroke="#f59e0b" stroke-opacity="0.6"/>`
    + `<text x="${cx}" y="${cy+3.5}" text-anchor="middle" fill="#fbbf24" font-size="10" font-weight="600">${_escT(t("Guest"))}</text>`;
}

export function render(ctx){
  if (atlasHomeOn(ctx)) {
    const atlas = _renderAtlasHome(ctx);
    _ovShown(ctx, [_ovAtlas3d(ctx) ? "atlas_3d" : "atlas"]);
    return atlas;
  }
  return renderClassic(ctx);
}

/** The classic Overview's map alone (the Tilted map, the Flat map, the room
 *  grid, as the Overview would draw it), with its own poll updater: what Live
 *  Tracker shows (purelive.js). It asked render() for the whole Overview tab
 *  and took the map out of it, and with "Show the Atlas as Overview" on,
 *  render() is the Atlas page: no map, and the one shared Atlas element moved
 *  into a box never shown. This never goes by that switch. */
export function renderMap(ctx, opts){
  return renderClassic(ctx, { mapOnly: true, hostZooms: !!(opts && opts.hostZooms) });
}

/** The classic Overview: the Overview tab normally; Pure Live's "Overview"
 *  side while the Atlas is Overview. opts.mapOnly: its map alone (renderMap). */
export function renderClassic(ctx, opts){
  const { el, esc, pill, helpBtn, radioShortId } = ctx.helpers;
  const _sid = (source) => radioShortId ? radioShortId(source || "") : "";
  // The Overview as a wall screen (panel.js _ovWallOn: ?kiosk=1 at the wall's tier): the map with People in building
  // and the counts beside it, nothing to set up; Basic or not, the wall is one layout.
  const ovWall = !!(ctx.state.kioskMode && ctx.state._ovWall);
  const isBasic = ctx.state.complexity === "basic" && !ovWall;

  const fmtNum = (n)=>{
    try{ return new Intl.NumberFormat().format(Number(n||0)); }catch(e){ return String(n||0); }
  };
  const fmtAgo = (sec)=>{
    if(sec==null || isNaN(sec)) return "";
    const s = Math.max(0, Math.round(Number(sec)));
    if(s < 60) return t("{n}s ago", { n: s });
    const m = Math.round(s/60);
    if(m < 60) return t("{n}m ago", { n: m });
    const h = Math.round(m/60);
    if(h < 48) return t("{n}h ago", { n: h });
    const d = Math.round(h/24);
    return t("{n}d ago", { n: d });
  };

  const dataMode = ctx.state.dataMode || "sample";
  // let, not const: the Flat map and the room grid are drawn again from the
  // newest snapshot on the poll (the map's own updater below), without the rest.
  let liveSnap = ctx.state.live?.snapshot || null;

  // When live mode is active but snapshot hasn't arrived yet, show placeholder.
  // Same while the server has not said which mode (#88): the "sample"
  // default is not an answer, so no Sample layout either.
  const modeKnown = !!ctx.state._dataModeKnown;
  const liveLoading = (dataMode === "live" || !modeKnown) && !liveSnap;

  // Each part that follows the poll in place (the map, Who's where, People in
  // building) carries its own updater on its own element: data-padspan-poll,
  // with the updater as the element's _padspanPoll(quietMs). panel.js
  // _overviewPolled calls those on screen; Pure Live calls its own map's.
  // They were slots on ctx.state, which every Overview draw overwrote: Pure
  // Live builds its map with this same render, so after a visit to the
  // Overview tab its poll moved the dots on the Overview's map, no longer on
  // screen, and its own people stood still.
  const _noRoomsDrawn = !Object.keys((ctx.state.model || {}).room_geometry_m || {}).length;
  const whosWhere = (dataMode === "live" && liveSnap && _noRoomsDrawn) ? whosWhereCard(ctx) : null;
  // The demo house says so, with the way back, where it can't be missed.
  const sampleBanner = (modeKnown && dataMode === "sample")
    ? el("div",{style:"display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:8px 12px;border:1px solid #92400e;background:rgba(245,158,11,.08);border-radius:8px;margin-bottom:10px","data-sample-banner":"1"},[
        el("span",{style:"font-size:13px;color:#fde68a;flex:1;min-width:12em"}, t("You're looking at a sample house, with every feature set up.")),
        // The first-run question's sample line shows its own "Back to my house" above (views/first_question.js): one only.
        ctx.state._fqSampleLineShown ? null : (() => {
          const b = el("button",{class:"btn inline",style:"font-size:12px;font-weight:700"}, t("Back to my house"));
          b.addEventListener("click", () => ctx.actions.setDataMode("live"));
          return b;
        })(),
        helpBtn("data_mode"),
      ])
    : null;

  // Fallback counts based on roomTagMap (works in sample mode too).
  const roomTagMap = liveLoading ? {} : (ctx.state.roomTagMap || {});
  // Rooms: the house's own rooms, the drawn ones (or Home Assistant's areas while none is drawn). The room-tag map
  // holds only the rooms with a device in them now (snapshot_builder leaves away devices out), so its count is its own line.
  const _drawnRooms = Object.keys((ctx.state.model || {}).room_geometry_m || {});
  const houseRooms = _drawnRooms.length ? _drawnRooms
    : ((liveSnap && (liveSnap.rooms_discovered || []).length) ? liveSnap.rooms_discovered : Object.keys(roomTagMap));
  const roomsCount = houseRooms.length;
  const roomsInUse = houseRooms.filter(r => (roomTagMap[r] || []).length).length;      // of those, never more than them
  const tagsCount = (() => {
    const s = new Set();
    for(const r of Object.keys(roomTagMap)){
      (roomTagMap[r]||[]).forEach(eid=>s.add(eid));
    }
    return s.size;
  })();

  const objSummary = (liveSnap && liveSnap.objects && liveSnap.objects.summary) ? liveSnap.objects.summary : null;
  const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
  // Quiet mode counts what every other view shows: labelled, identified or followed.
  const objectsTotal = objSummary ? (_quietMode
    ? ((liveSnap.objects.list || []).filter(o => o.user_label || o.identified
        || followedOf(o, ctx.state.settings, () => ctx.actions.followedHas && ctx.actions.followedHas(o.address || o.key || ""))).length)
    : objSummary.total) : tagsCount;
  const unidentifiedCount = objSummary ? objSummary.unidentified : 0;

  let radios = (liveSnap && liveSnap.ble && Array.isArray(liveSnap.ble.radios)) ? liveSnap.ble.radios : [];
  const radiosCount = radios.length;
  // Active-to-passive split. ACTIVE means the radio TRANSMITS — it sends
  // SCAN_REQ and reads the SCAN_RSP that comes back; PASSIVE only listens.
  // Counted from `scan_mode`, which bleak-esphome sets from the proxy's own
  // firmware state report, so it is what the radio says it is doing.
  // "auto" is NOT folded into either: HA promotes an auto scanner to active
  // in short windows, so calling it passive would be wrong most of the time
  // and right none of it. Unknown stays unknown for the same reason.
  const _modeOf = (r) => String((r && r.scan_mode) || "").toLowerCase();
  const radiosActive = radios.filter(r => _modeOf(r) === "active").length;
  const radiosPassive = radios.filter(r => _modeOf(r) === "passive").length;
  const radiosAuto = radios.filter(r => _modeOf(r) === "auto").length;
  const radioModeLabel = radiosCount
    ? t("{active} active / {passive} passive", { active: radiosActive, passive: radiosPassive }) + (radiosAuto ? " / " + t("{n} auto", { n: radiosAuto }) : "")
    : "";

  // ---------- Modal helpers ----------
  // The Rooms KPI's "View rooms list" modal: every room of the house
  // (houseRooms), empty ones too, and any other room with a device in it
  // now, with a followed-entity marker and a click-through to the same room
  // detail view the iso map's own room click opens. It works before any
  // room has been drawn: houseRooms is then Home Assistant's areas.
  function openRoomsList(){
    const body = el("div",{});
    const rows = [...new Set([...houseRooms, ...Object.keys(roomTagMap)])].sort().map((room)=>{
      const eids = roomTagMap[room] || [];
      const hasFollowed = eids.some(eid => ctx.actions.followedHas(String(eid)));
      const roomLabel = el("td",{},[
        el("span",{}, room),
        hasFollowed ? el("span",{style:"margin-left:6px;font-size:10px;color:#fbbf24;font-weight:700"}, "\u25C9 " + t("tracked")) : null,
      ].filter(Boolean));
      const row = el("tr",{},[
        roomLabel,
        el("td",{}, String(eids.length)),
        el("td",{}, eids.join(", "))
      ]);
      row.style.cursor = "pointer";
      row.title = t("Click for room details");
      row.addEventListener("click", ()=>{ ctx.actions.closeModal(); ctx.actions.showRoomDetail(room); });
      return row;
    });

    body.appendChild(el("div",{class:"controls"},[
      el("span",{class:"badge"}, tn(rows.length, "{n} room", "{n} rooms")),
      el("span",{class:"badge"}, t("{n} with a device in them now", { n: roomsInUse })),
      el("span",{class:"badge"}, tn(tagsCount, "{n} mapped entity", "{n} mapped entities"))
    ]));

    // On a phone the table scrolls sideways in its own box (.table-scroll), not the whole sheet.
    body.appendChild(el("div",{class:"table-scroll"}, el("table",{class:"table"},[
      el("thead",{}, el("tr",{},[
        el("th",{}, t("Room")),
        el("th",{}, t("Mapped entities")),
        el("th",{}, t("Entity IDs"))
      ])),
      el("tbody",{}, rows.length?rows:el("tr",{}, el("td",{colspan:3}, t("No rooms in current map."))))
    ])));

    ctx.actions.openModal(t("Rooms"), body, t("Current room→entity map"));
  }

  // The Bluetooth radios KPI's "View radios list" modal: every scanner HA
  // knows about, live or not, with its HA-registry area and a way to
  // (re)assign, mark Lost, or mark Disabled from one place — the same
  // three-state area value openAreaAssign below writes. A row's click
  // target excludes the Assign/Change button itself so the two actions
  // (open scanner detail vs. open the area picker) don't fight over the
  // same click.
  function openRadiosList(){
    const body = el("div",{});
    const r = radios || [];
    const areas = (liveSnap && Array.isArray(liveSnap.rooms_discovered)) ? liveSnap.rooms_discovered : [];
    body.appendChild(el("div",{class:"controls"},[
      el("span",{class:"badge"}, tn(r.length, "{n} radio", "{n} radios")),
      el("span",{class:"badge"}, t("Areas read from HA device registry")),
    ]));
    const rows = r.map((x)=>{
      const assignBtn = el("button",{class:"btn tiny"}, x.area_name ? t("Change") : t("Assign"));
      assignBtn.addEventListener("click",(e)=>{
        e.stopPropagation();
        openAreaAssign(x, areas);
      });
      const areaCell = el("td",{});
      if(x.disabled){
        areaCell.appendChild(el("span",{class:"badge warn",style:"background:rgba(148,100,220,.18);color:#c084fc;margin-right:4px"},"⊘ " + t("Disabled")));
      } else if(x.lost){
        areaCell.appendChild(el("span",{class:"badge warn",style:"background:rgba(245,158,11,.18);color:#f59e0b;margin-right:4px"},"⚠ " + t("Lost")));
      }
      areaCell.appendChild(document.createTextNode(x.area_name || (x.disabled||x.lost ? "" : "—")));
      const _ovRn = ctx.helpers.radioName(x.source);
      const tr = el("tr",{},[
        el("td",{style:"font-family:monospace;font-weight:700;font-size:12px;letter-spacing:.04em",title:(_ovRn?_ovRn+" \u00b7 ":"")+(x.source||"")}, _sid(x.source)),
        el("td",{}, x.display_name || x.name || ""),
        el("td",{}, x.source || ""),
        el("td",{}, (x.adapter!=null?String(x.adapter):"")),
        el("td",{}, (x.scanning==null?"":String(x.scanning))),
        el("td",{}, (x.connectable==null?"":String(x.connectable))),
        areaCell,
        el("td",{}, assignBtn),
      ]);
      tr.style.cursor = "pointer";
      tr.title = t("Click for receiver details");
      tr.addEventListener("click",(e)=>{
        if(e.target.tagName==="BUTTON") return;
        ctx.actions.closeModal(); ctx.actions.showScannerDetail(x);
      });
      return tr;
    });

    // On a phone the table scrolls sideways in its own box (.table-scroll), not the whole sheet.
    body.appendChild(el("div",{class:"table-scroll"}, el("table",{class:"table"},[
      el("thead",{}, el("tr",{},[
        el("th",{}, t("ID")),
        el("th",{}, t("Name")),
        el("th",{}, t("Source")),
        el("th",{}, t("Adapter")),
        el("th",{}, t("Scanning")),
        el("th",{}, t("Connectable")),
        el("th",{}, t("Area")),
        el("th",{}, ""),
      ])),
      el("tbody",{}, rows.length?rows:el("tr",{}, el("td",{colspan:8}, t("No radios found. (Switch to Live mode + ensure Bluetooth is enabled in HA.)"))))
    ])));
    ctx.actions.openModal(t("Bluetooth Radios"), body, t("ID = 3-letter label code · Areas read from HA device registry"));
  }

  // The area-picker sub-modal opened from a radio's Assign/Change button.
  // A radio's area is really a three-state value, not just "which HA
  // area": a normal area name, "__lost__" (excluded from location math —
  // the scanner is physically gone or unreliable but its config should
  // stay), or "__disabled__" (intentionally turned off). Lost and
  // Disabled are modelled as sentinel option VALUES in the same <select>
  // rather than a separate checkbox so the three states stay mutually
  // exclusive by construction — a real area is always cleared when either
  // sentinel is chosen, and vice versa, without extra code to enforce it.
  function openAreaAssign(radio, areas){
    const sid = _sid(radio.source);
    if(dataMode !== "live"){
      ctx.toast(t("Area assignment requires Live mode."), true);
      return;
    }
    const sel = el("select",{class:"select"});
    sel.appendChild(el("option",{value:""},t("— No area (clear) —")));
    for(const a of areas){
      const opt = el("option",{value:a}, a);
      if(a === radio.area_name && !radio.lost && !radio.disabled) opt.selected = true;
      sel.appendChild(opt);
    }
    // Lost sentinel — always at bottom, visually distinct
    const lostOpt = el("option",{value:"__lost__"}, t("⚠  Lost  —  exclude from location math"));
    lostOpt.style.color = "#f59e0b";
    if(radio.lost) lostOpt.selected = true;
    sel.appendChild(lostOpt);
    // Disabled sentinel — below Lost
    const disabledOpt = el("option",{value:"__disabled__"}, t("⊘  Disabled  —  intentionally off"));
    disabledOpt.style.color = "#c084fc";
    if(radio.disabled) disabledOpt.selected = true;
    sel.appendChild(disabledOpt);

    const status = el("div",{class:"muted", style:"min-height:20px;margin-top:6px"});
    const saveBtn = el("button",{class:"btn"}, t("Save"));
    const cancelBtn = el("button",{class:"btn inline"}, t("Cancel"));
    cancelBtn.addEventListener("click", ()=>ctx.actions.closeModal());
    saveBtn.addEventListener("click", async ()=>{
      const v = sel.value;
      saveBtn.disabled = true;
      try {
        if(v === "__lost__"){
          if(radio.disabled) await ctx.actions.radioDisabledSet(radio.source, false);
          await ctx.actions.radioLostSet(radio.source, true);
          ctx.actions.closeModal();
          ctx.toast(t("\"{name}\" marked as Lost", { name: radio.display_name || radio.name || radio.source }));
        } else if(v === "__disabled__"){
          if(radio.lost) await ctx.actions.radioLostSet(radio.source, false);
          await ctx.actions.radioDisabledSet(radio.source, true);
          ctx.actions.closeModal();
          ctx.toast(t("\"{name}\" marked as Disabled", { name: radio.display_name || radio.name || radio.source }));
        } else {
          // Restore from lost/disabled if needed, then set area
          if(radio.lost)     await ctx.actions.radioLostSet(radio.source, false);
          if(radio.disabled) await ctx.actions.radioDisabledSet(radio.source, false);
          const payload = { area_name: v };
          if(radio.device_id) payload.device_id = radio.device_id;
          else if(radio.source) payload.source = radio.source;
          await ctx.actions.radioAreaSet(payload);
          ctx.actions.closeModal();
          ctx.toast(v ? t("Area set to \"{area}\"", { area: v }) : t("Area cleared"));
        }
        await ctx.actions.refreshSnapshot();
      } catch(e) {
        // Show what the server said. radio_area_set refuses when two scanners
        // are named so that one contains the other, and that message names
        // them — swallowing it leaves the user with a dead end instead of the
        // one thing that fixes it (issue #65).
        status.textContent = (e && e.message) ? ctx.helpers.errorText(e) : t("Failed to update. Check HA logs.");
        saveBtn.disabled = false;
      }
    });
    const radioLabel = [sid, radio.display_name || radio.name || radio.source].filter(Boolean).join("  ·  ");
    const body = el("div",{},[
      el("div",{class:"muted", style:"margin-bottom:8px"}, t("Radio: {name}", { name: radioLabel })),
      radio.lost     ? el("div",{style:"color:#f59e0b;font-size:12px;margin-bottom:8px"}, t("⚠ Currently marked as Lost. Select a room to restore it.")) : null,
      radio.disabled ? el("div",{style:"color:#c084fc;font-size:12px;margin-bottom:8px"}, t("⊘ Currently Disabled. Select a room to re-enable it.")) : null,
      el("div",{style:"color:#94a3b8;font-size:12px;margin-bottom:10px"}, areas.length ? t("Select an HA area for this receiver:") : t("No HA areas found. Add areas in HA Settings → Areas, labels & zones.")),
      el("div",{class:"row",style:"gap:8px;flex-wrap:wrap"},[sel, saveBtn, cancelBtn]),
      status,
    ].filter(Boolean));
    ctx.actions.openModal(t("Assign Area"), body, t("HA area for \"{name}\"", { name: radio.display_name || radio.name || radio.source }));
  }

  // A first byte with bit 0x02 (locally administered) or 0x01 (multicast) set
  // isn't an address any maker was assigned (ble_enrichment.apply_address_maker).
  function isRandomAddress(mac){
    const first = parseInt(String(mac || "").split(":")[0], 16);
    return Number.isFinite(first) && (first & 0x03) !== 0;
  }

  // The Maker cell, from what the server worked out for the object. Nothing is
  // asked or sent: the broadcast and PadSpan's built-in lists are the only sources.
  const MAKER_HOW = {
    company_id: t("From the company number in its broadcast"),
    espresense: t("From ESPresense's id for this device"),
    address: t("From the built-in list of address makers. A receiver confirmed this address is fixed"),
  };
  function makerCell(o, kind, addr){
    if(kind !== "ble" && kind !== "private_ble" && kind !== "ibeacon") return el("span",{class:"badge"}, t("n/a"));
    if(o.company_name) return el("span",{class:"badge", title: MAKER_HOW[o.maker_source] || ""}, o.company_name);
    if(o.service_owner) return el("span",{class:"badge", title: serviceHow()}, serviceWords(o));
    if(o.maker_guess) return el("span",{class:"badge", title:t("From the built-in list of address makers. No receiver has confirmed this address is fixed, so a random address could match by chance")}, t("Probably {maker}", { maker: o.maker_guess }));
    if(kind === "private_ble" || o.address_type === "random" || (kind === "ble" && isRandomAddress(addr))) return el("span",{class:"badge warn"}, t("random address"));
    return el("span",{class:"badge"}, t("maker unknown"));
  }

  // The Objects KPI's modal — every tracked object (HA entities plus raw
  // BLE/iBeacon/private_ble advertisements), filterable by kind, status,
  // OUI commonness and a "how far back" age slider.
  // Live-mode only: sample mode has no BLE advertisement monitor stream to
  // list. `initialFilter` lets a caller (the Unidentified count button)
  // open the modal pre-filtered instead of the viewer having to set it by
  // hand every time.
  function openObjectsList(initialFilter="all", keep=null){
    if(!liveSnap || !liveSnap.objects){
      const body = el("div",{},[
        el("p",{}, t("This list is only available in Live mode (it includes BLE advertisement monitor data).")),
        el("p",{}, t("Switch to Live in Settings, then reopen this list."))
      ]);
      ctx.actions.openModal(t("All objects"), body, t("Live snapshot required"));
      return;
    }

    if (ctx.state.objAgeMax == null) ctx.state.objAgeMax = 604800;
    // A big crowd's older strangers (views/held_objects.js): once they are in,
    // or the slider is let go past 15 minutes or back, the list is opened
    // again as it was left. Not the slim update's list (Optimize for scale):
    // it lists only what it carries.
    const _held = liveSnap.slim ? null : liveSnap.objects;
    const _withOld = HELD.wantsOld(ctx, _held);
    const _again = () => {
      if (!body.isConnected) return;
      openObjectsList(initialFilter, { q: search.value, k: kindSel.value, st: statusSel.value,
        co: commonOnly.querySelector("input").checked, opening: _opening });
    };
    const _opening = (keep && keep.opening) || "overview-list:" + (ctx.state._heldListOpens = (ctx.state._heldListOpens || 0) + 1);
    const list = (HELD.withHeld(ctx, _held, _again, { opening: _opening }) || liveSnap.objects).list || [];
    const summary = liveSnap.objects.summary || {};
    const commonPrefixes = summary.common_prefixes || {};

    // Dedup: suppress entity rows whose device already has a BLE/iBeacon/private_ble row
    const _ovBleAddrSet = new Set();
    for (const o of list) {
      if (o.kind !== "ble" && o.kind !== "private_ble" && o.kind !== "ibeacon") continue;
      if (o.address) _ovBleAddrSet.add(o.address);
      if (Array.isArray(o.all_addresses)) {
        for (const a of o.all_addresses) _ovBleAddrSet.add(String(a).toUpperCase());
      }
    }
    const _ovLinkedSet = new Set(
      list.flatMap(o => Array.isArray(o.linked_entities) ? o.linked_entities : [])
    );
    const _ovIsDup = (o) =>
      o.kind === "entity" && (
        (o.address && _ovBleAddrSet.has(String(o.address).toUpperCase())) ||
        (o.entity_id && _ovLinkedSet.has(o.entity_id))
      );

    // Away detection — the shared rule (panel.js / presence_rules.py)
    const awayTimeoutS = ctx.helpers.awayTimeoutS(ctx.state.settings);
    const _isAway = (o) => ctx.helpers.isAway(o, awayTimeoutS);

    // Time range slider
    const _ageSteps = [300, 900, 3600, 21600, 86400, 259200, 604800];
    const _ageLabels = [t("5 min"), t("15 min"), t("1 hour"), t("6 hours"), t("1 day"), t("3 days"), t("1 week")];
    const _ageIdx = _ageSteps.indexOf(ctx.state.objAgeMax);
    const _curIdx = _ageIdx >= 0 ? _ageIdx : _ageSteps.length - 1;

    const body = el("div",{});
    const controls = el("div",{class:"controls"});
    const search = el("input",{type:"text", placeholder:t("Search address, name, label…")});
    const kindSel = el("select",{},[
      el("option",{value:"all"}, t("All kinds")),
      el("option",{value:"entity"}, t("Entities only")),
      el("option",{value:"ble"}, t("BLE / beacon devices")),
    ]);
    const statusSel = el("select",{},[
      el("option",{value:"all"}, t("All statuses")),
      el("option",{value:"identified"}, t("Identified")),
      el("option",{value:"unidentified"}, t("Unidentified")),
      el("option",{value:"away"}, t("Away")),
    ]);
    statusSel.value = initialFilter === "unidentified" ? "unidentified" : "all";
    if (keep) { search.value = keep.q; kindSel.value = keep.k; statusSel.value = keep.st; }

    const commonOnly = el("label",{style:"display:flex;align-items:center;gap:6px"},[
      el("input",{type:"checkbox"}),
      el("span",{}, t("Only common OUIs (≥3)"))
    ]);
    if (keep && keep.co) commonOnly.querySelector("input").checked = true;

    const ageLabel = el("span",{class:"muted",style:"white-space:nowrap;font-size:12px"}, _ageLabels[_curIdx]);
    const ageSlider = el("input",{
      type:"range", min:"0", max:String(_ageSteps.length - 1), step:"1",
      value: String(_curIdx),
      style: "width:120px;accent-color:#52b788",
    });
    ageSlider.addEventListener("input", ()=>{
      const idx = Number(ageSlider.value);
      ctx.state.objAgeMax = _ageSteps[idx];
      ageLabel.textContent = _ageLabels[idx];
      apply();
    });
    ageSlider.addEventListener("change", ()=>{
      if (HELD.wantsOld(ctx, _held) !== _withOld) _again();
    });

    const stats = el("div",{class:"spacer"});
    controls.appendChild(el("span",{class:"badge"}, t("{n} total", { n: fmtNum(summary.total||0) })));
    controls.appendChild(el("span",{class:"badge"}, t("{n} unidentified", { n: fmtNum(summary.unidentified||0) })));
    controls.appendChild(search);
    controls.appendChild(kindSel);
    controls.appendChild(statusSel);
    controls.appendChild(commonOnly);
    controls.appendChild(el("div",{style:"display:flex;align-items:center;gap:6px"},
      [el("span",{class:"muted",style:"font-size:12px;white-space:nowrap"}, t("History:")), ageSlider, ageLabel]));
    controls.appendChild(stats);

    const table = el("table",{class:"table"});
    const thead = el("thead",{}, el("tr",{},[
      el("th",{}, t("Kind")),
      el("th",{}, t("Name / Entity")),
      el("th",{}, t("Address")),
      el("th",{}, t("Room")),
      el("th",{}, t("Signal")),
      el("th",{}, t("Last seen")),
      el("th",{}, t("OUI freq")),
      el("th",{}, t("Follow")),
      el("th",{}, t("Tag")),
      el("th",{}, t("Maker")),
    ]));
    const tbody = el("tbody",{});
    table.appendChild(thead);
    table.appendChild(tbody);

    // Build rows once, then filter by show/hide (fast, no re-render).
    const _listRows = [];
    const rowEls = list.map((o)=>{
      // Skip entity rows that duplicate a BLE row for the same physical device
      if(_ovIsDup(o)) return null;

      const kind = o.kind || "";
      const identified = !!o.identified;
      const addr = o.address || "";
      const userLabel = o.user_label || "";
      const name = deviceName(o, "");
      const room = o.room || "";
      const rssi = (o.rssi==null?"":String(o.rssi));
      const lastSeen = o.age_s!=null ? fmtAgo(o.age_s) : (o.last_seen || "");
      const pfxCount = o.prefix_count || 0;
      const pfx = (o.prefix || "").toUpperCase();
      const isCommon = pfx && (commonPrefixes[pfx] || 0) >= 3;

      const vendorCell = el("td",{}, makerCell(o, kind, addr));

      // Follow button
      const followKey = addr || o.entity_id || "";
      const followCell = (() => {
        if (!followKey) return el("td",{}, "");
        const isF = ctx.actions.followedHas(followKey);
        const btn = el("button",{
          class: "btn tiny",
          style: isF ? "background:#1a3a2a;border-color:#52b788;color:#52b788" : "",
        }, isF ? "✓ " + t("Following") : t("Follow"));
        btn.addEventListener("click",(e)=>{
          e.stopPropagation();
          ctx.actions.followedToggle(followKey);
          const nowF = ctx.actions.followedHas(followKey);
          btn.textContent = nowF ? "✓ " + t("Following") : t("Follow");
          btn.style.cssText = nowF ? "background:#1a3a2a;border-color:#52b788;color:#52b788" : "";
        });
        return el("td",{}, btn);
      })();

      // Tag button for BLE/iBeacon/private_ble rows
      const tagCell = (() => {
        const tagAddr = kind === "private_ble" ? (o.canonical_id || addr)
                      : kind === "ibeacon"     ? (o.key || "")
                      : addr;
        if ((kind !== "ble" && kind !== "private_ble" && kind !== "ibeacon") || !tagAddr) return el("td",{}, "");
        const btn = el("button",{class:"btn tiny"}, userLabel ? t("Relabel") : t("Tag"));
        btn.addEventListener("click",(e)=>{
          e.stopPropagation();
          ctx.actions.tagObjectPrompt(tagAddr, userLabel);
        });
        const wrap = el("div",{style:"display:flex;align-items:center;gap:6px"});
        if(userLabel) wrap.appendChild(el("span",{style:"color:#94a3b8;font-size:12px"}, userLabel));
        wrap.appendChild(btn);
        return el("td",{}, wrap);
      })();

      const isAway = _isAway(o);
      const tr = el("tr",{
        "data-kind": kind,
        "data-identified": identified ? "1":"0",
        "data-common": isCommon ? "1":"0",
        "data-age": String(o.age_s != null ? Math.round(o.age_s) : 0),
        "data-search": [
          kind, name, addr, room, userLabel, o.entity_id, _guestName(o),
          o.ibeacon_uuid, o.company_name, o.device_type, o.auto_class, o.what_it_is,
          (o.service_names||[]).join(" "),
          o.canonical_id, o.key, o.name, o.private_ble_name,
          (o.all_addresses||[]).join(" "),
          (o.linked_entities||[]).join(" "),
          o.ibeacon_major, o.ibeacon_minor,
          o.vendor, o.device, o.prefix,
          o.first_seen,
          (o.service_uuids||[]).join(" "),
          isAway ? "away" : "",
        ].filter(Boolean).join(" ").toLowerCase(),
      },[
        el("td",{}, kind==="ble" ? pill("BLE","") : pill(t("Entity"),"")),
        el("td",{}, [
          (_guestName(o)
            ? el("div",{title:t("Tag: {name}", { name })}, [_guestName(o), " ", el("span",{style:_GUEST_PILL_CSS}, t("Guest")),
                el("span",{style:"color:#94a3b8;margin-left:6px"}, name)])
            : el("div",{}, name)),
          (userLabel && o.broadcast_name && o.broadcast_name !== userLabel ? el("div",{style:"color:#94a3b8"}, t("Broadcasts as {name}", { name: o.broadcast_name })) : null),
          (o.entity_id ? el("div",{style:"color:#94a3b8"}, o.entity_id) : null),
          (Array.isArray(o.linked_entities) && o.linked_entities.length ? el("div",{style:"color:#94a3b8"}, t("Linked: {list}", { list: o.linked_entities.join(", ") })) : null),
          (kind==="ble" && Array.isArray(o.sources) && o.sources.length ? (() => { const _by = o.sources.map(s=>{const _src=typeof s==="object"?(s.source||""):String(s);const id=_sid(_src);const _fn=ctx.helpers.radioName(_src);return id?id+" "+(_fn||_src):(_fn||_src);}); return el("div",{style:"color:#94a3b8",title:_by.join(", ")}, t("Seen by: {list}", { list: firstFew(_by) })); })() : null),
          ((o.company_name || o.service_owner || deviceWhat(o) || o.address_kind || (o.service_names && o.service_names.length))
            ? el("div",{style:"display:flex;flex-wrap:wrap;gap:4px;margin-top:2px"}, [
                addressBadge(el, o),
                o.company_name ? el("span",{style:"font-size:10px;padding:1px 5px;border-radius:4px;background:#1a2a3a;color:#7dd3fc;border:1px solid #1e4976"}, o.company_name)
                  : o.service_owner ? el("span",{style:"font-size:10px;padding:1px 5px;border-radius:4px;background:#1a2a3a;color:#94a3b8;border:1px solid #334155",title:serviceHow()}, serviceWords(o)) : null,
                listWhat(o) ? el("span",{style:"font-size:10px;padding:1px 5px;border-radius:4px;background:#2a1a3a;color:#c4b5fd;border:1px solid #5b21b6"}, listWhat(o)) : null,
                ...(o.service_names || []).slice(0,3).map(sn =>
                  el("span",{style:"font-size:10px;padding:1px 5px;border-radius:4px;background:#1a3a2a;color:#a7f3d0;border:1px solid #166534"}, sn)
                ),
              ].filter(Boolean))
            : (kind==="ble" && o.manufacturer_data && Object.keys(o.manufacturer_data).length ? el("div",{style:"color:#94a3b8;font-size:11px"}, t("Manuf ID: {list}", { list: Object.keys(o.manufacturer_data).slice(0,3).join(", ") })) : null)),
          (o.device && (o.device.manufacturer || o.device.model) ? el("div",{style:"color:#94a3b8"}, `${o.device.manufacturer||""} ${o.device.model||""}`.trim()) : null),
          (o.connectable === true ? el("span",{style:"font-size:10px;color:#52b788"}, t("connectable")) : null),
        ].filter(Boolean)),
        el("td",{}, addr || "—"),
        // An object keeps its last known room forever — deliberately, so
        // "last seen in the Garage" survives a dropout. But printing it bare
        // asserts the device is THERE: a car gone for an hour still read as
        // "Garage" in this column while its own entities said not_home.
        el("td",{}, isAway
          ? el("span",{style:"color:#94a3b8"},[
              el("span",{style:"color:#f87171;font-size:10px;font-weight:600"},t("Away")),
              o.last_room ? el("span",{}," · " + t("last: {room}", { room: o.last_room })) : null,
            ].filter(Boolean))
          : (room || (o.parked_outside ? t("Outside") : "—"))),
        el("td",{}, rssi ? `${rssi} dBm` : "—"),
        el("td",{}, lastSeen || "—"),
        el("td",{}, pfxCount>=3 ? el("span",{class:"badge warn"}, `${pfxCount}×`) : (pfxCount? String(pfxCount):"")),
        followCell,
        tagCell,
        vendorCell,
      ]);

      tr.style.cursor = "pointer";
      tr.addEventListener("click",(ev)=>{
        if(ev.target.tagName==="BUTTON"||ev.target.tagName==="A") return;
        ctx.actions.closeModal(); ctx.actions.showObjectDetail(o);
      });
      tr.style.opacity = String(fadeFor(o));
      _listRows.push({ node: tr, obj: o });
      return tr;
    }).filter(Boolean);

    rowEls.forEach(tr=>tbody.appendChild(tr));

    // Rotating addresses nobody named, gathered by kind: "169 Windows PC addresses".
    const _listGroups = groupRows(el, _listRows, tbody, {
      openKeys: new Set(),
      isKept: (o) => ctx.actions.followedHas(o.address || ""),
      makeShell: (content) => el("tr",{},[el("td",{colspan:"10"}, content)]),
      reapply: () => apply(),
    });

    function apply(){
      const q = (search.value||"").trim().toLowerCase();
      const k = kindSel.value;
      const st = statusSel.value;
      const co = commonOnly.querySelector("input").checked;
      const maxAge = ctx.state.objAgeMax || 604800;

      let shown = 0;

      for(const tr of rowEls){
        const kind = tr.getAttribute("data-kind");
        const idf = tr.getAttribute("data-identified")==="1";
        const common = tr.getAttribute("data-common")==="1";
        const hay = tr.getAttribute("data-search") || "";
        const away = hay.includes(" away");
        const age = Number(tr.getAttribute("data-age") || "0");

        let ok = true;
        // Entity objects always pass the age filter
        if(kind !== "entity" && age > maxAge) ok = false;
        if(q && !hay.includes(q)) ok=false;
        // "ble" filter covers ble, private_ble, and ibeacon (all physical BLE devices)
        if(k === "ble" && kind !== "ble" && kind !== "private_ble" && kind !== "ibeacon") ok = false;
        else if(k!=="all" && k!=="ble" && kind!==k) ok=false;
        if(st==="identified" && !idf) ok=false;
        if(st==="unidentified" && idf) ok=false;
        if(st==="away" && !away) ok=false;
        if(co && !common) ok=false;

        tr.style.display = ok ? "" : "none";
        if(ok) shown++;
      }
      _listGroups.refresh(!!q);
      stats.textContent = t("{shown} of {total}", { shown, total: rowEls.length });
    }

    search.addEventListener("input", apply);
    kindSel.addEventListener("change", apply);
    statusSel.addEventListener("change", apply);
    commonOnly.querySelector("input").addEventListener("change", apply);
    apply();

    body.appendChild(controls);
    // On a phone the table scrolls sideways in its own box (.table-scroll), not the whole sheet.
    body.appendChild(el("div",{class:"table-scroll"}, table));

    ctx.actions.openModal(initialFilter === "unidentified" ? t("Unidentified") : (_quietMode ? t("Tracked objects") : t("All objects")), body, t("Filter"));
  }

  // The experimental 2D flat map lives in views/plan_viewer.js — it is a
  // PLAN VIEWER, not the house view, and keeping it here made this file
  // impossible to certify photo-free. Called through _render2DMap below.

  // ---------- 3D Iso Floor Stack (uses uploaded maps data + live presence) ----------
  // Which form the map below took (_ovShown's word).
  let _ovForm = "house";
  function renderIsoFloorStack(){
    // ── Experimental 2D mode gate ── (never on a wall: the wall is the stacked house fitted to its screen)
    if(ctx.state.settings && ctx.state.settings.overview_2d_mode && !ovWall){
      _ovForm = "flat";
      return render2DMap(ctx, {
        esc: s2 => String(s2||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"),
        renderRoomGrid,
        radios,
        sid: _sid,
        isScanner: ctx.helpers.isScanner,
        // Live Tracker zooms the map itself (renderMap's hostZooms): the Flat map then adds no zoom of its own.
        hostZooms: !!(opts && opts.hostZooms),
      });
    }
    // The house view needs a HOUSE, not a photograph of one. It used to bail
    // here when no image had been uploaded, however complete the fabric was.
    const _fabRooms0 = (ctx.state.model || {}).room_geometry_m || {};
    if(!Object.keys(_fabRooms0).length){
      _ovForm = (liveSnap && liveSnap.floor_plan) ? "floor_plan" : "room_grid";
      if(liveSnap && liveSnap.floor_plan) return renderFloorPlan(liveSnap.floor_plan);
      return renderRoomGrid();
    }
    _ovForm = "house";      // again on a redraw: a room grid's map drawn as the house once rooms are

    const TILE=220, CX=380, CY=590, W=760, BASE_H=940;
    // Annotations — room labels, scanner and beacon markers, badges — are
    // drawn in svg units, and the frame is fitted to the building, so a
    // tighter frame or a wider panel makes every one of them bigger on
    // screen. They should read at a constant size whatever the frame does.
    // Each annotation group is scaled about its own anchor by
    // designed-px-per-unit / actual-px-per-unit, where actual is the
    // container width the svg fills divided by the frame's viewBox width.
    // The label sizes in this file were designed at ~0.84 px per unit.
    // Never enlarges: a small screen keeps its designed sizes.
    //
    // The factor is not known until the frame is — and the frame is the
    // tracked extent of everything drawn, known only at the end. So every
    // group carries ANN_K as a placeholder and _finishIso() substitutes the
    // one final value when it composes the svg. One number, one place, no
    // dependence on what was drawn before which.
    //
    // Every annotation is marked `data-ann="x y"` (its anchor) and the root
    // svg carries `data-ann-k` (the scale applied). That is the contract
    // Pure Live's pan/zoom uses to counter-scale: it re-derives each
    // transform as anchor × (k / zoom) rather than guessing anchors from a
    // child circle and overwriting the transform — which discarded k and
    // brought the giant labels back the moment the map was zoomed.
    const _REF_PX_PER_UNIT = 0.84;
    const ANN_K = "__ANNK__";
    // ONE expression for k, used by the build and by the live resize update.
    // Two copies would drift, and the symptom of drift here is text that is
    // the wrong size until something forces a rebuild — which is exactly the
    // bug the live update exists to fix.
    // On a wall, times the wall's scale (--wall-ui): the labels read from across the room, as the Atlas's do.
    const _annWall = ovWall ? Math.max(1, Number(ctx.state._wallUi) || 1) : 1;
    const _annScaleFor = (hostW, vw) =>
      ((hostW > 0 && vw) ? Math.min(1, _REF_PX_PER_UNIT / (hostW / vw)) : 1) * _annWall;
    /** The svg's content width in CSS px — clientWidth minus the 6% padding
     *  each side, or every unit measures 12% too wide. */
    const _annHostW = () => {
      try {
        const cs = getComputedStyle(isoDiv);
        return (isoDiv.clientWidth || 0) - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
      } catch (e) { return 0; }
    };
    const _annT = (x, y) => {
      const ax = Math.round(x), ay = Math.round(y);
      return `data-ann="${ax} ${ay}" transform="translate(${ax} ${ay}) scale(${ANN_K}) translate(${-ax} ${-ay})"`;
    };
    /** Every annotation under root scaled by f about its own anchor (data-ann), as the build writes it. */
    const _scaleAnns = (root, f) => {
      for(const g of root.querySelectorAll("[data-ann]")){
        const [ax, ay] = (g.getAttribute("data-ann") || "0 0").split(" ").map(Number);
        g.setAttribute("transform", `translate(${ax} ${ay}) scale(${f}) translate(${-ax} ${-ay})`);
      }
    };
    /** How much a host that zooms the map itself (Pure Live's pan and zoom) shows it bigger than it was built: the
     *  svg as wide on the screen as the width it was drawn for, else that over it. 1 here on the Overview. */
    const _hostZoom = () => {
      try {
        const svgEl = isoDiv.querySelector("svg"), w = _annHostW();
        const r = svgEl && typeof svgEl.getBoundingClientRect === "function" ? svgEl.getBoundingClientRect().width : 0;
        const z = w > 0 && r > 0 ? r / w : 1;
        return Math.abs(z - 1) < 0.02 ? 1 : z;
      } catch (e) { return 1; }
    };
    const LAYER_PAL = ["#52b788","#f59e0b","#60a5fa","#e879f9","#fb923c","#34d399","#f87171","#a78bfa"];
    const roomColorFn = ctx.helpers.roomColor;
    const _esc = s=>String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
    // Locate flash (gap #10, best-in-class roadmap) — ported from
    // iso_lights.js's locateSvg (the Lights map's own "flash to find it"
    // ring): that helper is scoped inside buildIsoSVG, a different
    // renderer entirely, so the same expanding/fading one-shot ring is
    // reproduced here rather than imported.
    const _locateKey = ctx.state._overviewLocateKey || null;
    const _isLocated = (k) => _locateKey && k === _locateKey;
    const _locateRingSvg = (cx, cy) =>
      `<circle class="llocate" pointer-events="none" cx="${Math.round(cx)}" cy="${Math.round(cy)}" `+
      `r="18" fill="none" stroke="#e879f9" stroke-width="2.2" opacity="0">`+
      `<animate attributeName="r" values="18;70" dur="1.9s" repeatCount="2" fill="freeze"/>`+
      `<animate attributeName="opacity" values="0;0.75;0" dur="1.9s" repeatCount="2" fill="freeze"/>`+
      `</circle>`;
    if(ctx.state._overviewFloorGap===undefined) ctx.state._overviewFloorGap = ctx.state.settings?.overview_iso_floor_gap ?? 150;
    if(ctx.state._overviewHorizGap===undefined) ctx.state._overviewHorizGap = ctx.state.settings?.overview_iso_horiz_gap ?? 0;
    let _ovFG=ctx.state._overviewFloorGap, _ovHG=ctx.state._overviewHorizGap;
    // The house turned a quarter at a time (⟳ 90°, in the row below), as this browser keeps it (_ovKeptTurn). A wall
    // draws it unturned: it arranges its floors for its screen, and keeps no passer-by's turn, as the Atlas's wall
    // (review A1 of 0.38.371).
    if(ctx.state._overviewTurn===undefined){
      ctx.state._overviewTurn = _ovKeptTurn();
      // Opened already turned, as this browser keeps it: once a page load in the opt-in report (telemetry.py OVERVIEW_TURN_EVENTS).
      if (ctx.state._overviewTurn && !ovWall && ctx.actions.telemetryOnce) ctx.actions.telemetryOnce("overview_turn:opened_turned");
    }
    // The turn this map is drawn at: this browser's, 0 on a wall.
    const _turnNow = () => (ovWall ? 0 : ctx.state._overviewTurn);
    // The one maker of this map's frames: the house at a Gap and L/R and a turn, the map's own unless said
    // (fabricFrame's turn, about the house's own middle: every metre in and out stays the house's own). The frame
    // below, the turned view's Gap, Fit to screen's and a wall's measure all come from here.
    const _frameAt = (fg, hg, turn = _turnNow()) => fabricFrame(ctx.state.model, (ctx.state.model || {}).floors || [], fg, hg, turn);
    // On a wall the floors are arranged for the screen, never by the saved Gap and L/R: atlas_fit.bestLayout for the
    // map's space, the screen less the side column (styles.css .ov-wall-side: 300 px at the wall's scale), as the
    // Atlas's wall does (atlas_fit.js THE RULE). Nothing is saved.
    if (ovWall && FIT) {
      try {
        const ui = Number(ctx.state._wallUi) || 1;
        const W = Math.max(320, (window.innerWidth || 0) - Math.round(300 * ui) - Math.round(34 * ui));
        const H = Math.max(240, (window.innerHeight || 0) - Math.round(20 * ui));
        const b = FIT.bestLayout(FIT.floorShapes(_frameAt(0, 0, 0), 0, 0), W, H);
        _ovFG = b.floorGap; _ovHG = b.horizGap;
      } catch (e) { /* the saved arrangement, as before */ }
    }
    // Track the actual projected extent — stitched maps can extend well past
    // the fixed W×BASE_H canvas (world x beyond the master's unit square),
    // which used to clip the north-east of the layout.  Reset per build.
    let _isoBB = null;
    // The frame is sized by the BUILDING, never by what is standing outside it.
    // A truck parked in the driveway is legitimately 30 m from the house, and
    // letting its marker grow the bounding box zoomed the whole map out to
    // contain it — the house shrank into the middle and the map stopped being
    // readable. Frozen once the structure is drawn; object markers are then
    // tethered to the edge instead (see _tetherOutside).
    let _isoBBFrozen = false;
    // THE frame. Built from room_geometry_m and the floor registry, so it
    // exists for a house that has never had a photograph uploaded. This
    // replaces a projection that took world coordinates derived from where
    // someone had dragged a picture — which is why deleting a plan used to
    // move the house, and why an unmeasured install drew nothing at all.
    //
    // The projection holds the Gap and L/R it was made with, so the sliders
    // make it again (_regap). With one made per mount, moving Gap changed only
    // the slab depth and the frame while every floor stayed put; the next full
    // render (Outdoor's settings write, Save) then jumped to wherever Gap had
    // got to — a low Gap left the floors piled on one another — and the
    // slider again did nothing. Same rooms and storeys for any gap: only
    // where they land moves.
    // Turned, the map is drawn at its own Gap, never saved (_ovTurnedGap): the saved L/R, and the Gap nearest the saved
    // one at which no floor hides the rooms below past Fit to screen's own limits. Gap and L/R are set for the house
    // unturned (the layout, Save and Reset are everyone's), and a turn can bring one floor over another's rooms.
    // Unturned, and on a wall, the layout's own Gap.
    let _drawFG = _ovFG;
    const _frameAtGaps = () => {
      _drawFG = _ovTurnedGap(ctx.state.model, _turnNow(), _ovFG, _ovHG, () => FIT.floorShapes(_frameAt(0, 0), 0, 0));
      return _frameAt(_drawFG, _ovHG);
    };
    let _fabF = _frameAtGaps();
    const _fabOK = !!(_fabF && !_fabF.empty && _fabF.levels && _fabF.levels.length);
    // ── Fabric helpers ──────────────────────────────────────────────────────
    // The storey a floor is drawn at; undefined for a floor the fabric has no
    // rooms on, which cannot be drawn.
    const _fabZOf = (fid) => {
      if(!_fabOK) return undefined;
      const r = _fabF.rooms.find(rr => String(rr.floor_id) === String(fid));
      return r ? r.z : undefined;
    };

    // Every point drawn passes through here, and `_isoBB` records where they
    // land so the frame can be fitted to the drawing afterwards. The tracking
    // has to happen on BOTH branches. It used to sit below the fabric
    // early-return, so on any install with a fabric — which is every install
    // — the box was never grown, `isFinite(_isoBB.minX)` stayed false, and the
    // svg header silently fell back to its heuristic frame: a fixed 880 units
    // wide whatever the building measured. Around a ~500-unit drawing that is
    // ~57% fill, and it is why the sides stayed blank through every attempt to
    // fit the drawing more tightly INSIDE fabricFrame — the frame that
    // actually composes the svg had never once looked at the drawing.
    const _trackIso = (p)=>{
      if(_isoBB && !_isoBBFrozen){
        if(p[0]<_isoBB.minX)_isoBB.minX=p[0]; if(p[0]>_isoBB.maxX)_isoBB.maxX=p[0];
        if(p[1]<_isoBB.minY)_isoBB.minY=p[1]; if(p[1]>_isoBB.maxY)_isoBB.maxY=p[1];
      }
      return p;
    };
    const iso = (wx,wy,wz)=>{
      if(_fabOK) return _trackIso(_fabF.iso(wx, wy, wz));
      return _trackIso([CX+(wx-wy)*TILE*0.866+wz*_ovHG, CY+(wx+wy)*TILE*0.5-wz*_drawFG]);
    };
    // The building's own screen extent, captured when the frame is frozen.
    let _bldgBB = null;
    const OUTSIDE_RING_PX = 34;   // how far past the building an outsider sits
    /**
     * Keep a marker that lies beyond the building visible at the edge.
     *
     * Returns the drawing position and whether the object is genuinely
     * outside. The real position is preserved in the tooltip — this only
     * decides where the dot is painted, so one distant object cannot dictate
     * the zoom level for everything else.
     */
    // room_spot.js atEdge: the one outside rule, the Flat map's too.
    const _tetherOutside = (px, py) => {
      if(!_bldgBB || !isFinite(_bldgBB.minX)) return {x:px, y:py, outside:false};
      return atEdge(px, py, [_bldgBB.minX-OUTSIDE_RING_PX, _bldgBB.minY-OUTSIDE_RING_PX, _bldgBB.maxX+OUTSIDE_RING_PX, _bldgBB.maxY+OUTSIDE_RING_PX]);
    };
    const pt  = c=>`${Math.round(c[0])},${Math.round(c[1])}`;
    const pts = cs=>cs.map(pt).join(" ");
    // Which room a point in metres is in: ray-cast against the polygon.
    const _ptInPoly = (x, y, poly) => {
      let inside = false;
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const [xi, yi] = poly[i], [xj, yj] = poly[j];
        if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi)) inside = !inside;
      }
      return inside;
    };

    const _isScanner = ctx.helpers.isScanner;
    // Re-readable object list — refreshed before each buildIsoSVG call so the
    // 5s poll _updateIsoObjects renders current snapshot data, not stale closure.
    let allObjects = [];
    let allRadios_live = radios;
    function _refreshIsoObjects() {
      const _snap = ctx.state.live?.snapshot;
      const _rawList = (_snap?.objects?.list || []);
      const _allObjRaw = _rawList.filter(o => !_isScanner(o));
      const _isoAddrSet = new Set();
      const _entityRoomByAddr = {};
      for (const o of _allObjRaw) {
        if (o.kind !== "ble" && o.kind !== "private_ble" && o.kind !== "ibeacon") continue;
        if (o.address) _isoAddrSet.add(String(o.address).toUpperCase());
        if (Array.isArray(o.all_addresses)) for (const a of o.all_addresses) _isoAddrSet.add(String(a).toUpperCase());
      }
      const _isoLinkedSet = new Set(_allObjRaw.flatMap(o => Array.isArray(o.linked_entities) ? o.linked_entities : []));
      for (const o of _allObjRaw) {
        if (o.kind !== "entity") continue;
        if (o.room && o.room !== "unknown" && o.room !== "not_home" && o.address) {
          _entityRoomByAddr[String(o.address).toUpperCase()] = o.room;
        }
      }
      allObjects = _allObjRaw.filter(o => {
        if (o.kind === "entity" && (
          (o.address && _isoAddrSet.has(String(o.address).toUpperCase())) ||
          (o.entity_id && _isoLinkedSet.has(o.entity_id))
        )) return false;
        return true;
      }).map(o => {
        // A pinned beacon is drawn where it was pinned (issue #89). The
        // server sends the solver's live estimate in x_m/y_m and the pin
        // itself in anchor_true_* (the drift check compares the two); for a
        // fixed object the pin is where it is.
        if (o._pinned && typeof o.anchor_true_x_m === "number" && typeof o.anchor_true_y_m === "number") {
          o = Object.assign({}, o, { x_m: o.anchor_true_x_m, y_m: o.anchor_true_y_m,
            floor_id: o.anchor_true_floor_id || o.floor_id });
        }
        if ((o.kind === "ble" || o.kind === "private_ble" || o.kind === "ibeacon") &&
            (!o.room || o.room === "unknown" || o.room === "not_home") && o.address) {
          const eRoom = _entityRoomByAddr[String(o.address).toUpperCase()];
          if (eRoom) return Object.assign({}, o, { room: eRoom });
        }
        return o;
      });
      allRadios_live = (_snap?.ble?.radios) || radios;
    }
    _refreshIsoObjects();

    // The storeys are the fabric's: one per distinct height its rooms occupy.
    // They used to be the z-levels the uploaded photographs were grouped at,
    // so a floor that had rooms but no picture was not a floor at all — it
    // drew nothing, and neither did anything on it.
    const sortedIsoLevels = _fabOK ? [..._fabF.levels] : [];
    if(!sortedIsoLevels.length) _ovForm = "house_empty";
    const levelColor = (z) => LAYER_PAL[sortedIsoLevels.indexOf(z) % LAYER_PAL.length];
    // The floor ids the fabric places at a storey.
    const _floorIdsAt = (z) => {
      const ids = [];
      for (const r of (_fabOK ? _fabF.rooms : [])) {
        if (r.z === z && !ids.includes(r.floor_id)) ids.push(r.floor_id);
      }
      return ids;
    };

    // A storey is named by the FLOOR it is, never by the photo someone happened
    // to upload for it: the HA floor registry, by the floor ids the fabric
    // puts at that storey. The fallback is the storey number, NEVER a map name.
    const _floorLabelForLevel = (z) => {
      const haFloors = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
      const names = _floorIdsAt(z)
        .map(fid => haFloors.find(f => String(f.id) === String(fid)))
        .filter(Boolean)
        .map(f => f.name || f.id);
      if (names.length) return names.join(" + ");
      const byLvl = haFloors.find(f => Number(f.level) === Number(z));
      return byLvl ? (byLvl.name || byLvl.id) : t("Floor {n}", { n: sortedIsoLevels.indexOf(z) + 1 });
    };

    // ── Slider positions: all → l0 → l0+l1 → l1 → l1+l2 → l2 → … ───────────
    // Each position is null (all), a single z-level, or [z0, z1] (adjacent pair).
    const _isoPos = [null];
    for(let _fi=0; _fi<sortedIsoLevels.length; _fi++){
      _isoPos.push(sortedIsoLevels[_fi]);
      if(_fi < sortedIsoLevels.length-1)
        _isoPos.push([sortedIsoLevels[_fi], sortedIsoLevels[_fi+1]]);
    }
    const _getFocusZ   = (idx) => _isoPos[Math.max(0,Math.min(idx,_isoPos.length-1))];
    const _getFocusLbl = (idx) => {
      const pos = _getFocusZ(idx);
      if(pos === null) return t("All floors");
      const zArr = Array.isArray(pos) ? pos : [pos];
      return zArr.map(_floorLabelForLevel).join(" + ");
    };

    // Each room's middle, for an object that has a room but no position:
    // room_spot.js's, a point inside the room even when the mean of its
    // corners is not (an L-shaped room). Rebuilt whenever the projection
    // changes (sliders). Straight out of the fabric, in metres; the storey is
    // the room's own. roomIsoPos is the middle on screen, _roomMidM in metres
    // (floor_id: its storey) for spreading several out (placeDevices).
    const _isoFabricW = _fabOK
      ? Object.fromEntries(_fabF.rooms.map(r => [r.room, { floor_id: r.floor_id, pts: r.pts }]))
      : null;
    const roomIsoPos = {};
    const _roomMidM = {};
    function _rebuildPositions(){
      for(const k of Object.keys(roomIsoPos)) delete roomIsoPos[k];
      for(const k of Object.keys(_roomMidM)) delete _roomMidM[k];
      for(const r of (_fabOK ? _fabF.rooms : [])){
        const m = middleOf(r.pts);
        if(!m) continue;
        _roomMidM[r.room] = { x: m[0], y: m[1], floor_id: r.z, pts: r.pts };
        roomIsoPos[r.room] = iso(m[0], m[1], r.z);
      }
    }

    if(ctx.state._overviewIsoFocusIdx === undefined)
      ctx.state._overviewIsoFocusIdx = Math.max(0, Math.min(ctx.state.settings?.overview_iso_focus ?? 0, _isoPos.length-1));

    // ── Fingerprint positioning ─────────────────────────────────────────────
    // Load calibration data the first time (non-blocking; re-renders when ready)
    if(!ctx.state.calibration){
      ctx.actions.calibrationGet().then(d=>{
        ctx.state.calibration = d;
        ctx.actions.renderRooms();
      }).catch(()=>{});
    }
    const calPoints = (ctx.state.calibration?.points) || [];

    // ── Lazy-load radio_map module for 3D heatmap overlay ──────────────────
    const _isoRadioMapOn = !!(ctx.state.settings && ctx.state.settings.radio_map_enabled);
    let _isoRadioMapMod = ctx.state._2dRadioMapMod || null; // reuse same cache
    if (_isoRadioMapOn && !_isoRadioMapMod) {
      import(`./radio_map.js${new URL(import.meta.url).search}`).then(mod => {
        ctx.state._2dRadioMapMod = mod;
        ctx.actions.renderRooms();
      }).catch(e => console.warn("PadSpan: radio_map module load failed", e));
    }

    // The extent of the BUILDING — the union of its rooms in metres. Outdoor
    // areas are fitted into it when shown.
    let _indoorBB = {minX:Infinity,minY:Infinity,maxX:-Infinity,maxY:-Infinity};
    for(const r of (_fabOK ? _fabF.rooms : [])){
      for(const p of r.pts){
        _indoorBB.minX=Math.min(_indoorBB.minX,p[0]); _indoorBB.minY=Math.min(_indoorBB.minY,p[1]);
        _indoorBB.maxX=Math.max(_indoorBB.maxX,p[0]); _indoorBB.maxY=Math.max(_indoorBB.maxY,p[1]);
      }
    }
    if(!isFinite(_indoorBB.minX)){_indoorBB={minX:0,minY:0,maxX:1,maxY:0.75};}

    // The storey an object is drawn on: the floor the server put it on, or
    // failing that the floor of the room it is in. Positions are metres and
    // the frame takes metres, so there is no other conversion. A floor the
    // fabric has no rooms on cannot be drawn, so it does not draw.
    const _objZ = (o) => {
      let z = _fabZOf(o.floor_id);
      if(z === undefined && o.room && _isoFabricW && _isoFabricW[o.room]) z = _fabZOf(_isoFabricW[o.room].floor_id);
      return z;
    };
    _rebuildPositions();

    const LEGEND_H = 30;  // single-row compact legend

    if(ctx.state._overviewPersistentPins === undefined) ctx.state._overviewPersistentPins = !!(ctx.state.settings && ctx.state.settings.overview_persistent_pins);
    if(ctx.state._overviewShowWalls === undefined) ctx.state._overviewShowWalls = !!(ctx.state.settings && ctx.state.settings.overview_show_walls);
    // Off by default (2026-09-06): the amber trail line reads as
    // clutter until asked for.
    if(ctx.state._overviewShowTrails === undefined) ctx.state._overviewShowTrails = !!(ctx.state.settings && ctx.state.settings.overview_show_trails);
    // Outdoor areas are OFF by default. They are drawn fitted into the
    // building's footprint rather than at their true metres — a shed 50 m down
    // the garden cannot share a frame with the house and leave either readable
    // — so showing them is a deliberate choice, not the resting state.
    if(ctx.state._overviewShowOutdoor === undefined) ctx.state._overviewShowOutdoor = !!(ctx.state.settings && ctx.state.settings.overview_show_outdoor);
    if(ctx.state._overviewShowHeatmap === undefined) ctx.state._overviewShowHeatmap = false;
    if(ctx.state._overviewShowDistortion === undefined) ctx.state._overviewShowDistortion = false;

    const buildIsoSVG = (focusZ, opts)=>{
      // _updateIsoObjects (every poll) runs this for the objects markup ONLY
      // — it discards everything before ISO_OBJECTS_START, including the
      // whole heat/warp pass. That pass now costs a canvas PNG encode per
      // storey, not just string building, so paying it every poll for output
      // that is immediately thrown away is real, measured main-thread cost
      // on top of the normal poll work. skipOverlays lets that path opt out;
      // a real rebuild (toggle, slider, initial mount) never sets it.
      const _skipOverlays = !!(opts && opts.skipOverlays);
      // Re-read objects from current snapshot (not stale closure)
      _refreshIsoObjects();
      // Deliberately cancels _drawFG's own multiplier in the iso projection, so
      // the room-slab extrusion keeps a fixed ~18px on-screen depth no matter
      // where the Floor Gap slider is set.
      const slabWZ = 18/_drawFG;
      // Dynamic viewBox: expand to fit all floors.
      // Vertical: expand upward for tall floor stacks.
      // Horizontal: expand rightward for L/R offset on upper floors + labels.
      const maxIsoZ = sortedIsoLevels.length ? sortedIsoLevels[sortedIsoLevels.length-1] : 0;
      const viewY   = Math.min(0, CY - maxIsoZ*_drawFG - 50);   // 50 px top padding
      const horizExtra = Math.abs(maxIsoZ * _ovHG) + 60;       // 60 px padding for labels
      const viewX   = _ovHG < 0 ? Math.floor(_ovHG * maxIsoZ) - 30 : -30;
      const viewW   = W + horizExtra + 60;  // extra breathing room on both sides
      const HTOTAL  = BASE_H + LEGEND_H - viewY;
      // The <svg> header is composed at return time: the heuristic box above
      // covers floor-gap/offset growth, but only the tracked bounding box
      // knows how far stitched-map geometry actually reaches.  Union of both
      // — framing never shrinks, content can no longer be clipped.
      _isoBB = {minX:Infinity,minY:Infinity,maxX:-Infinity,maxY:-Infinity};
      // Frozen per BUILD, once the building is drawn (below). Left frozen from
      // the first build, every rebuild in place (Outdoor, Gap, L/R, a floor)
      // tracked nothing and fell back to the heuristic box, which cut the top
      // floor off.
      _isoBBFrozen = false;
      // The frame. Content decides, both axes: the tracked extent of what was
      // drawn plus a pad, the heuristic box only as the fallback for a build
      // that drew nothing. The legend is laid out from _isoBB.minX and sits
      // just under the geometry, so LEGEND_H covers it.
      const _isoFrame = ()=>{
        let vx=viewX, vy=viewY, vw=viewW, vh=HTOTAL;
        if(_isoBB && isFinite(_isoBB.minX)){
          // ── Frame padding dial ────────────────────────────────────────
          // PAD was a flat 60 units. 60 is a constant; the drawing's width is
          // not — the same mistake as the beacon name plate's fixed 140. On a
          // compact ~500-unit drawing, 60 a side is 12% blank EACH side, and
          // that stacks with the container's own 6% CSS padding: the map ended
          // up filling ~70% of the panel. On a 2500-unit drawing the same 60 is
          // 2% and invisible, which is why this reads as "only on some screens"
          // when it is really "only on some houses".
          //
          // Proportional holds the fill constant instead: ~85% of the panel at
          // every drawing size. Clamped so a tiny drawing still gets a visible
          // margin and a huge one does not run to the edge. Lower FRAME_PAD_F
          // for a tighter fit, raise it for more breathing room.
          const FRAME_PAD_F = 0.02;
          const PAD = Math.max(12, Math.min(60, FRAME_PAD_F * (_isoBB.maxX - _isoBB.minX)));
          const x0=_isoBB.minX-PAD;
          const x1=_isoBB.maxX+PAD;
          // The top is the drawing's too. min() with the heuristic's y, which
          // never rises above 0, kept the frame's top at 0 whatever was drawn:
          // the lower the Gap, the more empty band above the house, so Gap
          // slid the whole map down the screen instead of closing the stack.
          // Above the drawing, room for what an annotation draws over its
          // anchor at this frame's annotation scale (ANN_ABOVE: an away
          // crosshair 27 units up, a scanner's name plate 22, a tag's
          // confidence ring 24), so a scanner or a tag at the top floor's far
          // corner is not cut off now that the top is the drawing's.
          const ANN_ABOVE = 28;
          const y0=_isoBB.minY-Math.max(PAD, Math.ceil(ANN_ABOVE * _annScaleFor(_annHostW(), x1 - x0)));
          const y1=_isoBB.maxY + 24 + LEGEND_H + 20;
          vx=x0; vy=y0; vw=x1-x0; vh=y1-y0;
        }
        return {vx, vy, vw, vh};
      };
      // Composes the final svg: header sized to the frame, body with every
      // ANN_K placeholder replaced by the one annotation scale for this frame.
      //
      // The svg takes the full width it is given and the height follows —
      // an svg keeps its aspect ratio, so any cap on height is a cap on
      // width, and that was the blank space down both sides. Width is the
      // scarce dimension; the page already scrolls.
      const _finishIso = (body)=>{
        const {vx, vy, vw, vh} = _isoFrame();
        // isoDiv is declared further down in this scope; the map is only
        // ever built after it exists, but the reference is guarded so a call
        // from anywhere earlier degrades to "no scaling" rather than a throw.
        // The svg fills isoDiv's CONTENT box: clientWidth includes the 6%
        // side padding, so subtract it or every unit is measured 12% wide.
        const k = _annScaleFor(_annHostW(), vw);
        const kStr = k.toFixed(3);
        return `<svg viewBox="${vx} ${vy} ${vw} ${vh}" xmlns="http://www.w3.org/2000/svg" width="100%" data-ann-k="${kStr}" style="height:auto;display:block;font-family:system-ui,sans-serif">`
          + `<rect x="${vx}" y="${vy}" width="${vw}" height="${vh}" fill="#071008"/>`
          + body.split(ANN_K).join(kStr)
          + `</svg>`;
      };
      let s = ``;
      // Where each room's name is drawn: [x, y, its name], for the devices' names to keep clear of (below).
      const _roomNamesAt = [];

      // Floor surface patterns — defined once per level, referenced by fill="url(#...)"
      s += `<defs>`;
      sortedIsoLevels.forEach((z2, li) => {
        const c2 = levelColor(z2);
        if(li === 0){
          // Ground floor: subtle paisley (teardrop + curl + inner dot)
          s += `<pattern id="flrpat_${li}" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">`;
          s += `<path d="M12,2 C16,2 19,6 19,11 C19,16 16,21 12,22 C8,21 5,16 5,11 C5,6 8,2 12,2 Z" fill="none" stroke="${c2}" stroke-width="0.7" opacity="0.14"/>`;
          s += `<path d="M12,2 C13.5,0 15.5,0.5 14.5,2.5 C13.5,1.5 12,2 12,2 Z" fill="${c2}" opacity="0.11"/>`;
          s += `<circle cx="12" cy="15" r="1.4" fill="${c2}" opacity="0.1"/>`;
          s += `</pattern>`;
        } else if(li === 2){
          // Level 2: crosshatch (two diagonal sets of lines)
          s += `<pattern id="flrpat_${li}" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">`;
          s += `<line x1="0" y1="12" x2="12" y2="0" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
          s += `<line x1="0" y1="0" x2="12" y2="12" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
          s += `</pattern>`;
        } else if(li >= 3){
          // Level 3+: hex dot grid
          s += `<pattern id="flrpat_${li}" x="0" y="0" width="16" height="13.86" patternUnits="userSpaceOnUse">`;
          s += `<circle cx="0"  cy="0"     r="1.5" fill="${c2}" opacity="0.14"/>`;
          s += `<circle cx="8"  cy="6.93"  r="1.5" fill="${c2}" opacity="0.14"/>`;
          s += `<circle cx="16" cy="0"     r="1.5" fill="${c2}" opacity="0.14"/>`;
          s += `<circle cx="0"  cy="13.86" r="1.5" fill="${c2}" opacity="0.14"/>`;
          s += `<circle cx="16" cy="13.86" r="1.5" fill="${c2}" opacity="0.14"/>`;
          s += `</pattern>`;
        }
        // li === 1: no pattern (clean slab)
      });
      s += `</defs>`;

      if(!sortedIsoLevels.length){
        // One next step for every mode: Setup's rooms step, which Basic has too.
        s += `<text x="${W/2}" y="${BASE_H/2}" text-anchor="middle" fill="#4a6052" font-size="13">${esc(t("No rooms yet. Draw them in Setup's Draw the rooms step."))}</text>`;
        return _finishIso(s);
      }

      // ── The storeys, in the shape the overlays take ─────────────────────
      // radio_map's iso overlays draw ON the building, so they are handed the
      // building the way it is drawn: a storey from the fabric, in metres —
      // its rooms, the scanners within reach (with their vertical offset from
      // a device on this storey, and how many storeys away they are), the
      // barriers, and the calibration points taken on it. Nothing here comes
      // from a photograph.
      const _model = ctx.state.model || {};
      const _bases = _model.floor_elevations || {};
      const _carryM = Number(ctx.state.settings?.assumed_device_height_m ?? 1.0);
      const _scanPos = _model.scanner_positions_m || {};
      const _storeyOf = (z) => {
        const rooms = _fabF.rooms.filter(r => r.z === z).map(r => ({ room: r.room, pts: r.pts }));
        const rank = _fabF.rankOf(z);
        const drawnFid = _floorIdsAt(z)[0];
        const deviceZ = (Number(_bases[drawnFid]) || 0) + _carryM;
        const scanners = [];
        for (const [source, p] of Object.entries(_scanPos)) {
          if (!p || typeof p.x_m !== "number" || typeof p.y_m !== "number") continue;
          const sz = _fabZOf(p.floor_id);
          if (sz === undefined) continue;                 // floor with no rooms: not drawable
          const floorDist = Math.abs(_fabF.rankOf(sz) - rank);
          // Deliberate render-time filter, not an oversight: scanners more
          // than 2 storeys from the one being drawn are dropped, not shown.
          if (floorDist > 2) continue;
          const absZ = (Number(_bases[String(p.floor_id)]) || 0) + Number(p.z_m != null ? p.z_m : 2.4);
          scanners.push({ source, x_m: p.x_m, y_m: p.y_m, dz_m: absZ - deviceZ, dz: absZ - deviceZ, floorDist });
        }
        const barriers = [];
        for (const b of (_model.rf_barriers_m || [])) {
          const bz = _fabZOf(b.floor_id);
          if (bz === undefined) continue;
          // Same shape as scanners above: kept within 2 storeys because
          // radio_map.js needs the walls between a device and a scanner on
          // another floor for its attenuation math — but carrying floorDist
          // so the DRAW loop below can keep only this storey's own walls.
          // Without that, every wall within 2 storeys was painted onto every
          // nearby storey at that storey's height: the upstairs walls drawn
          // across the main floor, and vice versa (2026-09-09: "some
          // of the walls are OK, maybe a floor to floor bleed?").
          const floorDist = Math.abs(_fabF.rankOf(bz) - rank);
          if (floorDist > 2) continue;
          const points = (b.points_m || []).map(p => [Number(p[0]), Number(p[1])]);
          if (points.length < 2) continue;
          // A linked door/window's live open/closed reads straight off the
          // entity — the SAME field iso_lights.js's own barrier pass reads,
          // so the two views can never disagree about whether a given door
          // reads open (docs/IDEA_DOOR_WINDOW_BARRIERS.md, step 5). Same
          // invert_state flip as iso_lights.js's barrier pass, for the same
          // reason: at least one real sensor reports backwards.
          // No reading (barrierNoReading) is neither open nor closed: an
          // offline inverted door must not read open (round 5).
          const linkedSt = b.linked_entity_id ? ctx.hass?.states?.[b.linked_entity_id] : null;
          const linkedNoReading = !!b.linked_entity_id && barrierNoReading(linkedSt);
          barriers.push({
            points, attenuation_dbm: b.attenuation_dbm ?? 6, floorDist,
            linked_entity_id: b.linked_entity_id || null,
            linkedNoReading,
            linkedOpen: b.linked_entity_id && !linkedNoReading
              ? (linkedSt.state === "on") !== !!b.invert_state
              : false,
          });
        }
        const calPts = [];
        for (const p of calPoints) {
          if (p.x_m == null || p.y_m == null || _fabZOf(p.floor_id) !== z) continue;
          const query = {};
          for (const r of (p.scanner_readings || [])) if (r.source && r.mean_rssi != null) query[r.source] = r.mean_rssi;
          if (Object.keys(query).length) calPts.push({ x_m: p.x_m, y_m: p.y_m, query });
        }
        return { z, rooms, scanners, barriers, calPoints: calPts };
      };
      const _storeys = new Map(sortedIsoLevels.map(z => [z, _storeyOf(z)]));

      // Overlays: configure the module once, then find the RSSI range across
      // ALL storeys so they share one colour scale — scaled to itself, a badly
      // covered floor looks as green as a good one.
      const _heatOn = !_skipOverlays && _isoRadioMapOn && _isoRadioMapMod && ctx.state._overviewShowHeatmap;
      const _warpOn = !_skipOverlays && !!(ctx.state.settings && ctx.state.settings.distortion_map_enabled) && _isoRadioMapMod && ctx.state._overviewShowDistortion;
      let _ovRange = null;
      if (_heatOn || _warpOn) {
        const M = _isoRadioMapMod;
        M.setUserGainContrast(ctx.state._heatGain ?? ctx.state.settings?.heatmap_gain ?? 0, ctx.state._heatContrast ?? ctx.state.settings?.heatmap_contrast ?? 0);
        M.setSourceBlend(ctx.state._heatSource ?? ctx.state.settings?.heatmap_source ?? 0);
        M.setAdaptiveData(ctx.state._adaptiveFps || null);
        M.setDistortionIntensity(ctx.state._distIntensity ?? ctx.state.settings?.distortion_intensity ?? 50);
        for (const st of _storeys.values()) {
          const r = M.isoStoreyRssiRange(st, liveSnap, ctx.state.settings);
          if (!r) continue;
          _ovRange = _ovRange ? { minR: Math.min(_ovRange.minR, r.minR), maxR: Math.max(_ovRange.maxR, r.maxR) } : r;
        }
        if (_heatOn) s += M.isoHatchDefs();
      }

      for(const z of sortedIsoLevels){
        const storey = _storeys.get(z);
        const isFocused = focusZ===null || (Array.isArray(focusZ) ? focusZ.includes(z) : focusZ===z);
        const go = isFocused ? 1.0 : 0.1;
        const lyrColor = levelColor(z);
        const lidx = sortedIsoLevels.indexOf(z);

        // The slab is the floor's FOOTPRINT, not the box around it.
        //
        // It used to be the bounding rectangle of the floor's rooms, which is
        // only the same thing for a building that happens to be rectangular
        // and solid. Measured on a real house: main 260 m² of rooms inside a
        // 567 m² rectangle, upper 102 m² inside 259 m². A stairwell void or
        // one room off at the far corner — a front door bay, a deck — inflates
        // the rectangle to more than twice the floor, and the surplus draws as
        // a large empty plate that reads as a box in the wrong place and
        // pushes the whole building's silhouette out to the sides.
        //
        // Drawing each room's own footprint instead needs no polygon-union
        // library: painted with one fill and no per-room stroke, abutting
        // rooms merge into one surface, and rooms genuinely separated by a
        // void stay separate — which is what the floor actually looks like.
        const zRooms = _fabOK ? _fabF.rooms.filter(rr=>rr.z===z) : [];
        let x0=Infinity,y0_=Infinity,x1=-Infinity,y1_=-Infinity;
        for(const r of zRooms){
          for(const p of r.pts){
            x0=Math.min(x0,p[0]); y0_=Math.min(y0_,p[1]);
            x1=Math.max(x1,p[0]); y1_=Math.max(y1_,p[1]);
          }
        }
        // Level with only outside maps: use global indoor BB
        if(!isFinite(x0)){x0=_indoorBB.minX;y0_=_indoorBB.minY;x1=_indoorBB.maxX;y1_=_indoorBB.maxY;}
        if(!isFinite(x0)){x0=0;y0_=0;x1=1;y1_=0.75;}

        // The storey's four extent corners. Declared HERE, not inside the
        // branch that draws the slab, because the layer-number badge further
        // down anchors to BL — putting them in a branch left it undefined on
        // the normal path and took the whole map down with it.
        // Named by where they land on the screen (TL the top, TR the right,
        // BR the bottom, BL the left): the box's corners in turn from the one
        // drawn highest. Unturned that is (x0, y0) as ever; a house turned with
        // ⟳ 90° keeps its badge at the storey's left corner and an empty
        // storey's near sides in front, not at whichever corner turned there.
        const _box = [[x0,y0_],[x1,y0_],[x1,y1_],[x0,y1_]];
        const _cnr = _box.map(c=>iso(c[0],c[1],z));
        const _k0 = _cnr.reduce((b,p,i)=>(p[1] < _cnr[b][1] ? i : b), 0);
        const [TL, TR, BR, BL] = [0,1,2,3].map(i=>_cnr[(i+_k0)%4]);

        s += `<g opacity="${go}">`;
        if(zRooms.length){
          // Thickness first, so the top surface paints over the near edges.
          // Each room is extruded straight down; an interior edge is covered
          // by its neighbour's own slab, leaving the outline of the floor.
          for(const r of zRooms){
            const top = r.pts.map(p=>iso(p[0],p[1],z));
            const bot = r.pts.map(p=>iso(p[0],p[1],_fabF.rankOf(z)-slabWZ));
            for(let i=0;i<top.length;i++){
              const j=(i+1)%top.length;
              s += `<polygon points="${pts([top[i],top[j],bot[j],bot[i]])}" `
                 + `fill="#0d2318" fill-opacity="0.35" stroke="none"/>`;
            }
          }
          // Same opacity the rectangular plate always had. The heat and
          // distortion overlays are drawn ON this surface a few lines below,
          // and at 0.5 the plate hid them — the footprint change is about the
          // slab's SHAPE, not its density.
          for(const r of zRooms){
            const top = r.pts.map(p=>iso(p[0],p[1],z));
            s += `<polygon points="${pts(top)}" fill="#0f2017" fill-opacity="0.06" stroke="none"/>`;
          }
          if(lidx !== 1){
            for(const r of zRooms){
              const top = r.pts.map(p=>iso(p[0],p[1],z));
              s += `<polygon points="${pts(top)}" fill="url(#flrpat_${lidx})" stroke="none"/>`;
            }
          }
          // The storey's own dashed outline stays a rectangle on purpose: it
          // is the floor's EXTENT, which is what the level colour and the
          // focus affordance refer to, and tracing it around every room would
          // fight the room outlines drawn on top of it moments later.
          s += `<polygon points="${pts([TL,TR,BR,BL])}" fill="none" `
             + `stroke="${lyrColor}" stroke-width="1.5" stroke-dasharray="10,5" opacity="0.22"/>`;
        } else {
          const zb=_fabF.rankOf(z)-slabWZ;
          const _under = (i) => { const c = _box[(i+_k0)%4]; return iso(c[0],c[1],zb); };
          const TR_b=_under(1), BR_b=_under(2), BL_b=_under(3);
          s += `<polygon points="${pts([TR,BR,BR_b,TR_b])}" fill="#0d2318" fill-opacity="0.35" stroke="#253e2e" stroke-width="0.8"/>`;
          s += `<polygon points="${pts([BL,BR,BR_b,BL_b])}" fill="#0a1a12" fill-opacity="0.3" stroke="#253e2e" stroke-width="0.8"/>`;
          s += `<polygon points="${pts([TL,TR,BR,BL])}" fill="#0f2017" fill-opacity="0.06" stroke="${lyrColor}" stroke-width="1.5" stroke-dasharray="10,5" opacity="0.5"/>`;
        }

        // ── Coverage heat / positioning warp, on the slab, under the rooms ──
        if (_heatOn) s += _isoRadioMapMod.isoStoreyHeatmapSVG(storey, iso, liveSnap, ctx.state.settings, _ovRange);
        if (_warpOn) s += _isoRadioMapMod.isoStoreyDistortionSVG(storey, iso, liveSnap, ctx.state.settings, _ovRange);

        // Room polygons — fabric-first (per-photo bounds only as fallback
        // and for outside maps, whose stacks aren't in the world frame).
        // A room's name sits at its middle (room_spot.js middleOf, where its
        // room-only devices stand too): inside the room, even an L-shaped one
        // whose corners' mean falls outside it.
        const _labelAt = (P) => middleOf(P)
          || [P.reduce((a,p)=>a+p[0],0)/P.length, P.reduce((a,p)=>a+p[1],0)/P.length];
        const _emitIsoRoom = (room, pp, lix, liy) => {
          const color = roomColorFn(room);
          const _objsHere = allObjects.filter(o=>_presentInRoom(ctx,o,room));
          const _roomTip = `${room}\n` + tn(_objsHere.length, "{n} object detected", "{n} objects detected");
          s += `<g data-tip="${_esc(_roomTip)}" data-room="${_esc(room)}" style="cursor:pointer"><polygon points="${pp}" fill="${color}" fill-opacity="0.2" stroke="${color}" stroke-width="2" opacity="0.9"/></g>`;
          s += `<text x="${Math.round(lix)}" y="${Math.round(liy)+lidx*2}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="9" font-weight="600" `
             + `${_annT(Math.round(lix), Math.round(liy)+lidx*2)}>${_esc(room)}</text>`;
          _roomNamesAt.push([Math.round(lix), Math.round(liy)+lidx*2, String(room)]);
        };
        // Outdoor areas — the shed, the driveway — drawn as an overlay fitted
        // into the building's own footprint, exactly as they were before, but
        // from their metres instead of their photo bounds. fabricFrame keeps
        // them OUT of the storey stack (a shed 50 m down the garden must not
        // size the house) and hands them back separately for this.
        //
        // Deleting the per-photo path without this took them off the map
        // entirely: three rooms that had always been there quietly vanished.
        const _outdoorFab = (_fabOK && Array.isArray(_fabF.outdoor)) ? _fabF.outdoor : [];
        const _drawOutdoor = () => {
          if(!_outdoorFab.length || !isFinite(_indoorBB.minX)) return;
          let ox0=Infinity, oy0=Infinity, ox1=-Infinity, oy1=-Infinity;
          for(const r of _outdoorFab) for(const p of r.pts){
            ox0=Math.min(ox0,p[0]); oy0=Math.min(oy0,p[1]);
            ox1=Math.max(ox1,p[0]); oy1=Math.max(oy1,p[1]);
          }
          if(!isFinite(ox0)) return;
          const sx = (ox1-ox0) || 1, sy = (oy1-oy0) || 1;
          const indoorW = _indoorBB.maxX-_indoorBB.minX, indoorH = _indoorBB.maxY-_indoorBB.minY;
          // One uniform scale (not separate sx/sy) so the outdoor shape's
          // real aspect ratio survives the fit instead of being stretched to
          // match the indoor bounding box; center it on whichever axis has
          // slack left over.
          const scale = Math.min(indoorW/sx, indoorH/sy);
          const padX = (indoorW - sx*scale)/2, padY = (indoorH - sy*scale)/2;
          const fit = (px,py) => [
            _indoorBB.minX + padX + (px-ox0)*scale,
            _indoorBB.minY + padY + (py-oy0)*scale,
          ];
          for(const r of _outdoorFab){
            const pp = r.pts.map(p=>{const q=fit(p[0],p[1]);return pt(iso(q[0],q[1],z));}).join(" ");
            const [cx,cy]=_labelAt(r.pts);
            const c=fit(cx,cy);
            const [lix,liy]=iso(c[0],c[1],z);
            _emitIsoRoom(r.room, pp, lix, liy);
          }
        };
        // The storey's rooms, from the fabric.
        for(const r of storey.rooms){
          const pp = r.pts.map(p=>pt(iso(p[0],p[1],z))).join(" ");
          const [cx,cy]=_labelAt(r.pts);
          const [lix,liy]=iso(cx,cy,z);
          _emitIsoRoom(r.room, pp, lix, liy);
        }
        if(z === sortedIsoLevels[0] && ctx.state._overviewShowOutdoor) _drawOutdoor();

        // Barriers are walls. A wall is in the fabric, in metres — drawn once
        // per storey. This used to run once per PHOTOGRAPH at the storey, so a
        // floor traced from two pictures drew every wall twice.
        if(ctx.state._overviewShowWalls){
          for(const bar of storey.barriers){
            // Only this storey's own walls — the neighbours are in the list
            // for radio_map.js, not for drawing (same filter scanners use).
            if(bar.floorDist !== 0) continue;
            const bp = bar.points.map(p=>pt(iso(p[0], p[1], z))).join(" ");
            if(!bar.linked_entity_id){
              s += `<polyline points="${bp}" fill="none" stroke="#ffffff" stroke-opacity="0.85" stroke-width="3" stroke-dasharray="5 8" stroke-linecap="round"/>`;
              continue;
            }
            // Linked: closed reads as the ordinary wall above; open fades to
            // a thin rose dash (iso_lights.js's DOOR_BORDER, #fb7185, inlined
            // — this file has no light_codes.js import of its own) rather
            // than vanishing outright, so a viewer can still see WHERE the
            // opening is while it's open.
            s += bar.linkedNoReading
              ? `<polyline points="${bp}" fill="none" stroke="#64748b" stroke-opacity="0.7" stroke-width="2" stroke-dasharray="3 4" stroke-linecap="round"/>`
              : bar.linkedOpen
              ? `<polyline points="${bp}" fill="none" stroke="#fb7185" stroke-opacity="0.5" stroke-width="2" stroke-dasharray="3 6" stroke-linecap="round"/>`
              : `<polyline points="${bp}" fill="none" stroke="#ffffff" stroke-opacity="0.85" stroke-width="3" stroke-dasharray="5 8" stroke-linecap="round"/>`;
            // The two points where this opening meets the rest of the wall —
            // in BOTH states, same purple as iso_lights.js's own pass.
            for(const p of [bar.points[0], bar.points[bar.points.length-1]]){
              const [dx,dy] = iso(p[0], p[1], z);
              s += `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="2.6" fill="#9333ea" stroke="#1b0f24" stroke-width="0.8"/>`;
            }
          }
        }

        // Scanners ON this storey, from the fabric. Every placed radio, live
        // or not — a radio that is offline is still where it is. They used to
        // be read off each photograph's receiver list, so a scanner placed in
        // metres but never pinned on a picture had no marker.
        for(const sc of storey.scanners){
          if(sc.floorDist !== 0) continue;
          const liveRadio = allRadios_live.find(rd=>rd.source===sc.source);
          const isLive = !!liveRadio;
          const [px,py] = iso(sc.x_m, sc.y_m, z);
          const rsid = (_sid(sc.source) || "R").toUpperCase();
          const inRoom = storey.rooms.find(r => _ptInPoly(sc.x_m, sc.y_m, r.pts));
          const _rTip = `${rsid} · ${(isLive ? (liveRadio.display_name||liveRadio.name) : null)||sc.source}`
            + (inRoom ? "\n" + t("Area: {area}", { area: inRoom.room }) : "")
            + ((isLive && liveRadio.scanning!=null) ? "\n" + t("Scanning: {yes}", { yes: liveRadio.scanning ? t("Yes") : t("No") }) : "")
            + ((isLive && liveRadio.scan_mode) ? "\n" + t("Mode: {mode}", { mode: liveRadio.scan_mode === "active" ? t("Active — transmits scan requests") : liveRadio.scan_mode === "passive" ? t("Passive — listens only") : liveRadio.scan_mode }) : "")
            + (isLive ? "" : "\n" + t("(offline)"));
          const rxColor = isLive ? "#52b788" : "#4a6052";
          // ACTIVE scanning means the radio TRANSMITS — it sends SCAN_REQ and
          // reads the SCAN_RSP that comes back. PASSIVE only listens. That is
          // habluetooth's BluetoothScanningMode, forwarded by ws_radios as
          // `scan_mode`. It is NOT `connectable` (can open GATT connections)
          // and NOT `scanning` (the scanner is running) — three separate
          // facts, and the other two are easy to mistake for this one.
          //
          // Four states, not two: "auto" means the manager promotes it to
          // active on demand, and null means we were not told. Only a
          // confirmed "active" is drawn red; an unknown mode must never be
          // presented as either transmitting or silent.
          const rxActive = isLive && liveRadio.scan_mode === "active";
          const rxInner = rxActive ? "#f87171" : rxColor;
          const rxOp = isLive ? 1.0 : 0.45;
          s += `<g data-scanner-src="${_esc(sc.source)}" data-tip="${_esc(_rTip)}" opacity="${rxOp}" style="cursor:pointer" ${_annT(Math.round(px), Math.round(py))}>`;
          s += `<circle cx="${Math.round(px)}" cy="${Math.round(py)}" r="15" fill="none" stroke="${rxColor}" stroke-width="1.3" opacity="0.3"/>`;
          // The blink is a CSS animation (styles.css lv-blink), which the
          // compositor runs; as an SVG <animate> it cost the main thread
          // every frame. No timer, no extra render, nothing for the panel to
          // track. Scanner markers are emitted BEFORE the ISO_OBJECTS_START
          // marker, so they sit in the static half of the SVG that the
          // 5-second object poll does not replace: the animation runs
          // uninterrupted rather than restarting every poll. A non-active
          // radio emits exactly the markup it always did, so nothing changes
          // for the common case. Reduce motion: the red ring, steady.
          s += rxActive
            ? `<circle${prefersStill() ? "" : ` class="lv-blink"`} cx="${Math.round(px)}" cy="${Math.round(py)}" r="9"  fill="none" stroke="${rxInner}" stroke-width="1.8"/>`
            : `<circle cx="${Math.round(px)}" cy="${Math.round(py)}" r="9"  fill="none" stroke="${rxColor}" stroke-width="1.5" opacity="0.6"/>`;
          s += `<circle cx="${Math.round(px)}" cy="${Math.round(py)}" r="4.5" fill="${rxColor}" opacity="0.9"/>`;
          s += `<text x="${Math.round(px)}" y="${Math.round(py)-13}" text-anchor="middle" fill="${rxColor}" font-size="9" style="cursor:pointer" font-weight="700">${_esc(rsid)}</text>`;
          s += `</g>`;
        }

        // Layer index dot at bottom-left corner (BL = front-left of top face)
        s += `<g ${_annT(Math.round(BL[0]), Math.round(BL[1]))}>`;
        s += `<circle cx="${Math.round(BL[0])}" cy="${Math.round(BL[1])}" r="15" fill="${lyrColor}" opacity="0.95"/>`;
        s += `<text x="${Math.round(BL[0])}" y="${Math.round(BL[1])+6}" text-anchor="middle" fill="#071008" font-size="14" font-weight="700">${lidx+1}</text>`;
        s += `</g>`;
        s += `</g>`;
      }

      // ── Helper: build tooltip string for any object ────────────────────────
      const _objTip = (o) => {
        const parts = [];
        const n = deviceName(o, t("Unknown"));
        if(_guestName(o)) parts.push(t("{name} (Guest)", { name: _guestName(o) }), t("Tag: {name}", { name: n }));
        else parts.push(n);
        if(o.kind) parts.push(t("Kind: {kind}", { kind: o.kind }));
        if(o.address && o.address !== n) parts.push(t("Addr: {address}", { address: o.address }));
        if(o.room) parts.push(t("Room: {room}", { room: o.room }));
        // Below the site's indoor coverage envelope: no scanner hears it well
        // enough for it to be inside the covered building. The room named is
        // the nearest scanner's, or the outdoor area that hears it best.
        if(o.outside) parts.push(t("Outside the covered building"));
        if(PL.placedLine(o).text) parts.push(PL.placedLine(o).text);
        if(o.rssi != null) parts.push(`RSSI: ${o.rssi} dBm`);
        if(o.age_s != null){
          const a = Number(o.age_s);
          parts.push(t("Seen: {ago}", { ago: a<60 ? t("{n}s ago", { n: Math.round(a) }) : t("{n}m ago", { n: Math.floor(a/60) }) }));
        }
        if(o.sources && o.sources.length) parts.push(t("Receivers: {list}", { list: o.sources.map(s => typeof s === "object" ? (s.source || "") : String(s)).join(", ") }));
        if(!o.user_label) parts.push(t("Click to tag / view details"));
        return parts.join("|");  // pipe-delimited for data attribute, rendered as lines
      };

      s += `<!-- ISO_OBJECTS_START -->`;
      // Track which object keys are rendered (to avoid duplicate dots for unlabeled layer)
      const _renderedObjKeys = new Set();

      // Followed beacons — positioned using server k-NN first (same as calibration
      // beacon tune), with client-side fingerprint as high-confidence enhancement only.
      const followedObjects = allObjects.filter(o => followedOf(o, ctx.state.settings, () =>
        ctx.actions.followedHas(o.address || "") || ctx.actions.followedHas(o.entity_id || "") || ctx.actions.followedHas(o.key || "")
      ));
      const _keyOf = (o) => o.key || o.address || o.entity_id || "";
      // Persistent pins + unlabeled objects with known room positions.
      // When persistent ON: show followed items at their last known room (away = red crosshair, active = teal dot).
      // When persistent OFF: only unlabeled objects shown as dim amber dots.
      // Show objects that are currently present (have a position and are not stale)
      const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
      const _followedKeys = new Set(followedObjects.map(_keyOf));
      const _mapObjs = allObjects.filter(o => {
        if (_followedKeys.has(_keyOf(o))) return false;
        // Stale/ghost objects don't belong on the map
        if (o._stale || o._ghost) return false;
        const hasKnn = typeof o.x_m === "number" && typeof o.y_m === "number";
        const hasRoom = o.room && o.room !== "unknown" && o.room !== "not_home" && roomIsoPos[o.room];
        if (!hasKnn && !hasRoom) return false;

        // Quiet mode: only show labeled/identified objects
        if (_quietMode && !o.user_label && !o.identified) return false;
        // Only show labeled/identified objects (not random BLE noise)
        if (!o.user_label && !o.identified) return false;
        return true;
      });
      // Where each one stands: the one rule every map goes by (room_spot.js
      // placeDevices, the Flat map's too): the server's position on its
      // storey, else its own spot inside its room (the first at the room's
      // middle and the next stepping out round it, clear of every object drawn
      // at its own position and of each other), else not on the map. They all
      // used to sit on the mean of the room's corners, one on top of another,
      // and outside an L-shaped room.
      const _placed = placeDevices([...followedObjects, ..._mapObjs], _roomMidM, _objZ);
      // Everything from here on is an OBJECT, not structure. The building is
      // fully drawn, so its extent is the frame — freeze it before any marker
      // can stretch it.
      if(_isoBB && isFinite(_isoBB.minX)) _bldgBB = {..._isoBB};
      _isoBBFrozen = true;

      // Breadcrumb trails — a small per-object memory of recent positions,
      // kept on ctx.state so it survives the poll-to-poll rebuild (this
      // whole function reruns from scratch every 5s; the trail buffer
      // must not). Only real server-positioned points go in (never the
      // in-room spot placeDevices gives one with no position) — that spot is a
      // layout fan-out for objects with no known position, and its little
      // per-render jitter is not movement worth remembering.
      if(!ctx.state._overviewTrails) ctx.state._overviewTrails = new Map();
      const _trails = ctx.state._overviewTrails;
      const _trailNow = Date.now();
      // Off by default (2026-09-06): reads as clutter until asked
      // for. Recording (trailPush, below) is ALSO gated on this same flag
      // — this buffer is plain in-memory client state with no time-based
      // cap of its own (trailSvg is what prunes aged-out points, and it
      // does not run while hidden), so a kiosk tab left open for days with
      // trails off must not accumulate points nobody will ever see.
      if(ctx.state._overviewShowTrails) s += trailSvg(_trails, () => "#fbbf24", _trailNow);
      // trailSvg prunes each array's aged-out POINTS in place; an object
      // gone for good (no longer tracked at all) leaves an empty array
      // behind rather than a departed Map entry — drop those so the
      // buffer does not grow for the lifetime of the HA process.
      for(const [k, arr] of _trails) if(!arr.length) _trails.delete(k);

      const BEACON_CLR = "#fbbf24";
      // ── Beacon size dial ──────────────────────────────────────────────
      // Every dimension of a beacon marker — rings, dot, confidence badge,
      // name plate and both text sizes — is multiplied by this. It exists as
      // ONE number because "the beacons are too big" is a judgement about the
      // whole marker, and tuning six literals separately guarantees they stop
      // agreeing with each other.
      //
      // 1.0 is the size shipped up to v0.38.7. Lower it to shrink beacons;
      // nothing else on the map is affected. The counter-scale (ANN_K) still
      // holds the result at a constant on-screen size, so this changes how big
      // a beacon is RELATIVE to the map, which is the actual complaint.
      const BEACON_F = 0.70;
      const _bf = (n) => Math.round(n * BEACON_F * 100) / 100;
      const _awayTimeoutS2 = ctx.helpers.awayTimeoutS(ctx.state.settings);
      // ── Every marker placed first, then drawn: one never hides another ──
      // (the owner, 2026-12-14: "One beacon should never hide another, put
      // both in the label"), and one a step from another keeps its own spot
      // (2026-12-22: "In a large room with lots of space for individual
      // location spotting of beacons, you code grabs a bunch and puts them
      // together"). Markers whose NAME plates would touch were one group with
      // every name on one plate, and a group's taller plate took in the next
      // marker too: four tags metres apart in his living room were one list.
      // Now the one rule every map goes by (views/marker_groups.js
      // layoutMarks, as the Atlas and the Flat map): each marker its own dot
      // at its own spot; its name beside it, stepping to another side or
      // further out with a thin line back where names would meet; only
      // markers whose DOTS would overlap by more than half at the size the
      // map shows are a group, a chip with how many and who beside it that a
      // tap opens round itself.
      //
      // Away is the one rule the rest of PadSpan uses (helpers.isAway: not
      // heard for longer than the away timeout). This map had its own, which
      // also wanted the server to have flagged the device stale with no
      // signal left: a device last heard 18 hours earlier still drew bright,
      // on top of whatever stood where it was last seen.
      const _isAwayO = (o) => ctx.helpers.isAway(o, _awayTimeoutS2);
      // The longest name a plate shows: a share of the map, not a fixed size
      // (the plate's own reasoning is at _plateMax below).
      const _plateMax = _bf(Math.max(48, Math.min(140, 0.16 * _isoFrame().vw)));
      const _plateChars = Math.max(4, Math.floor((_plateMax - 10) / (7*BEACON_F)));
      const _marks = [];

      // Followed devices: the server's position on its storey, else a spot
      // inside its room, else not on the map (_placed above).
      for(const o of followedObjects){
        _renderedObjKeys.add(_keyOf(o));
        // The server is the one authority on where a thing is; the map only
        // draws it. There used to be a client-side fingerprint match and an
        // RSSI-weighted centroid of scanner SCREEN positions behind this — a
        // second and third opinion computed from raw advertisements — so a
        // beacon the server had not placed was put somewhere by the browser,
        // in a spot no other view agreed with.
        const at = _placed.get(o);
        if(!at) continue;
        let [bx, by] = iso(at.x, at.y, at.floor_id);
        // Confidence for the dashed circle: only a real solver-placed point.
        const posConf = at.by === "position" ? (o.knn_confidence || 0) : 0;
        // A real solver-placed point, not a spot in its room, is the one
        // condition under which a trail is memory of actual movement rather
        // than layout noise. Gated on the same toggle as trailSvg above — off
        // by default, so nothing is recorded until it is actually asked for.
        // Its spot in metres and storey goes with it, for ⟳ 90° to place it
        // again on the turned frame (iso_motion.js trailReframe).
        if(at.by === "position" && ctx.state._overviewShowTrails) trailPush(_trails, _keyOf(o), bx, by, _trailNow, { at: { x: at.x, y: at.y, z: at.floor_id } });

        // Outside the building: tether to the edge so one distant object
        // cannot set the zoom for the whole map. Marked with a blue ring.
        const _t = _tetherOutside(bx, by);
        if(_t.outside){ bx = _t.x; by = _t.y; }
        const isAway = _isAwayO(o);
        const name = _guestName(o) || deviceName(o, "?");
        const fullLbl = name + (isAway ? " " + t("(Away)") : "");
        const shownLbl = MG.shortName(fullLbl, _plateChars);
        const lblW = Math.min(shownLbl.length * (7*BEACON_F) + 10, _plateMax);
        const how = PL.placedWord(o), confLabel = how.text;
        const cW = _bf(Math.min(confLabel.length * 6.5 + 8, 90));
        _marks.push({ key: _keyOf(o), o, layer: "followed", x: Math.round(bx), y: Math.round(by), outside: _t.outside,
                      posConf, isAway, name, how, confLabel, shownLbl, lblW, cW });
      }

      const _dimDots = [];
      for(const obj of _mapObjs){
        const oKey = _keyOf(obj);
        _renderedObjKeys.add(oKey);
        // The server's position, else a spot inside its room (_placed), so
        // several room-only objects do not stack on one point.
        let px, py;
        const at = _placed.get(obj);
        if(at){
          const [ix,iy] = iso(at.x, at.y, at.floor_id);
          [px,py] = [Math.round(ix), Math.round(iy)];
          if(at.by === "position" && ctx.state._overviewShowTrails) trailPush(_trails, oKey, px, py, _trailNow, { at: { x: at.x, y: at.y, z: at.floor_id } });
        }
        // Skip if no position could be determined
        if(px == null || py == null) continue;

        // Outside the building: draw it at the edge with a blue ring rather
        // than at its true distance, so a truck in the driveway cannot set
        // the zoom for the whole map.
        const _teth = _tetherOutside(px, py);
        px = _teth.x; py = _teth.y;
        if(ctx.state._overviewPersistentPins){
          const isAway = _isAwayO(obj);
          const name = _guestName(obj) || deviceName(obj, "");
          _marks.push({ key: oKey, o: obj, layer: "pin", x: px, y: py, outside: _teth.outside, isAway, name });
        } else if(!obj.user_label){
          _dimDots.push({ key: oKey, o: obj, x: px, y: py, outside: _teth.outside });
        }
      }

      // The ring that says "outside the building, drawn at the edge". It goes
      // INSIDE the marker's group: it scales with the marker, and it is only
      // drawn when a marker is. Emitted on its own it stayed full size while
      // the dot shrank, and for a labelled object with persistent pins off it
      // was a ring around nothing.
      const _outRing = (x, y, r) =>
        `<circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="#38bdf8" stroke-width="2" opacity="0.85">`
        + `<title>${_esc(t("Outside the building — shown at the edge, actual distance is further out"))}</title></circle>`;

      // Sizes, in marker units (_annT draws a marker in them round its spot): its dot's radius (dots that would
      // overlap are a group), how far its drawing reaches (names stand clear of it), its name and the badge under it
      // (half sizes, and their space from it), where a marker alone always had them. A guest's pill stands over its name.
      const _CHIP_R = _bf(13);
      const _nameBox = (hw, hh, gap, guest) => ({ hw: guest ? Math.max(hw, 17) : hw, hh: guest ? hh + 8 : hh, gap });
      const _sizeOf = (m) => {
        const guest = !!_guestName(m.o);
        if(m.layer === "followed") return { r: _bf(11), ink: _bf(11), name: _nameBox(m.lblW / 2, _bf(8), _bf(5), guest),
                                            under: m.isAway ? null : { hw: m.cW / 2, hh: _bf(6.5), gap: _bf(7) } };
        return { r: m.isAway ? 12 : 9, ink: m.isAway ? 27 : 9, under: null,
                 name: m.name ? _nameBox(m.name.length * 3, 5, m.isAway ? 3 : 5, guest) : null };
      };
      // What is drawn for one marker beyond its own glyph, in its group's units (round its anchor, scaled with it):
      // an opened group's member its dashed line back to its own spot; a name standing off its dot its thin line.
      // d: the marker as laid out (MG.layoutMarks), in drawing units; at(x, y): a drawing point in the group's units.
      const _atOf = (ax, ay) => (x, y) => [ax + (x - ax) / _mu, ay + (y - ay) / _mu];
      const _line = (p, col, extra) => `<line x1="${p[0].toFixed(1)}" y1="${p[1].toFixed(1)}" x2="${p[2].toFixed(1)}" y2="${p[3].toFixed(1)}" `
        + `stroke="${col}" stroke-width="1.2" stroke-opacity="0.7" stroke-linecap="round"${extra || ""}/>`;
      const _legSvg = (d, at, col) => {
        if(!d.leg) return "";
        const [x1, y1] = at(d.leg[0], d.leg[1]), [x2, y2] = at(d.leg[2], d.leg[3]);
        return _line([x1, y1, x2, y2], col, ` stroke-dasharray="3,2" pointer-events="none"`);
      };
      const _leaderSvg = (n, at, col) => {
        if(!n || !n.leader) return "";
        const [x1, y1] = at(n.leader[0], n.leader[1]), [x2, y2] = at(n.leader[2], n.leader[3]);
        return _line([x1, y1, x2, y2], col, ` data-name-leader="${_esc(n.key)}" pointer-events="none"`);
      };
      // Where a name's text stands in its placed box: under a guest's pill when it has one.
      const _nameAt = (n, at, guest) => { const [x, y] = at(n.x, n.y); return [x, y + (guest ? 8 : 0)]; };

      // A followed device: its rings, its dot, the badge under it (where that is clear) and its name plate.
      const _followedSvg = (m, d, lab) => {
        const o = m.o, bx = Math.round(d.x), by = Math.round(d.y), isAway = m.isAway, posConf = m.posConf;
        const at = _atOf(bx, by);
        const confColor = m.how.colour;
        const dotOp = isAway ? "0.35" : "0.97";
        const glowOp = isAway ? "0.08" : "0.18";
        const lblColor = isAway ? "#a0845c" : BEACON_CLR;
        // Everything that marks this object — rings, dot, badge, label — is
        // in ONE group so it scales as a unit about the object's anchor. A
        // ring drawn outside the group kept its full size while the dot
        // shrank: dashed circles floating around markers a third their size.
        let g = `<g data-obj-key="${_esc(m.key)}" data-tip="${_esc(_objTip(o))}" style="cursor:pointer" `
           + `${_annT(bx, by)}>`;
        g += _legSvg(d, at, BEACON_CLR);
        if(m.outside) g += _outRing(bx, by, 17);
        // Confidence circle (only when we have a real positioned match)
        if(posConf > 0){
          const cr = Math.round(_bf(10 + (1-posConf)*24));
          const op = (0.3 + posConf*0.55).toFixed(2);
          g += `<circle cx="${bx}" cy="${by}" r="${cr}" fill="none" stroke="${BEACON_CLR}" stroke-width="1.5" stroke-dasharray="5,3" opacity="${op}"/>`;
        }
        // Confidence badge below the dot (skip for away), where nothing else is
        if(!isAway){
          if(lab.under){
            const [ux, uy] = at(lab.under.x, lab.under.y);
            g += `<rect x="${(ux-m.cW/2).toFixed(1)}" y="${(uy-_bf(6.5)).toFixed(1)}" width="${m.cW}" height="${_bf(13)}" rx="3" fill="#071008" opacity="0.8"/>`;
            g += `<text x="${ux.toFixed(1)}" y="${(uy+_bf(3.5)).toFixed(1)}" text-anchor="middle" fill="${confColor}" font-size="${_bf(9)}" font-weight="600">${_esc(m.confLabel)}</text>`;
          }
          // Red warning ring only when truly bad (< 30% or no data)
          if(m.how.poor){
            g += `<circle cx="${bx}" cy="${by}" r="${_bf(20)}" fill="none" stroke="${confColor}" stroke-width="1.5" stroke-dasharray="6,3" opacity="0.5"/>`;
          }
        }
        g += `<circle cx="${bx}" cy="${by}" r="${_bf(16)}" fill="${BEACON_CLR}" opacity="${glowOp}"/>`;
        g += `<circle cx="${bx}" cy="${by}" r="${_bf(11)}" fill="${BEACON_CLR}" stroke="#071008" stroke-width="1.5" opacity="${dotOp}"/>`;
        g += `<circle cx="${bx}" cy="${by}" r="${_bf(3.5)}" fill="#071008" opacity="0.7"/>`;
        // The name plate is a share of the MAP, not a fixed 140 units.
        //
        // 140 is a constant; the map's width is not. A compact layout projects
        // to ~600 units, so a full plate was 23% of the drawing — and because
        // annotations are counter-scaled to a constant ON-SCREEN size, that is
        // 23% of the panel too. Invisible at 1920px, a quarter of the width at
        // 480px. Measured across the fleet of screen widths, the plate runs
        // 6% -> 28% while the beacon's own rings stay between 1.4% and 6.4%:
        // the plate is what makes a beacon look oversized, not the marker.
        //
        // The TEXT is shortened to match rather than the font being shrunk.
        // Scaling the annotation down is the other way to cap the footprint
        // and it costs legibility on exactly the small screens that need it —
        // it puts the label at ~6px. A shorter name at a readable size beats a
        // full name nobody can read; hover and the objects list still have it.
        //
        // Deliberately NOT a height cap on the svg. That caps the rendered
        // width and puts blank bars down the sides — see 1f31908, which
        // removed exactly that after five attempts had failed to fit the
        // drawing any other way.
        if(lab.name){
          const guest = !!_guestName(o), [nx, ny] = _nameAt(lab.name, at, guest);
          g += _leaderSvg(lab.name, at, lblColor);
          g += `<rect x="${(nx-m.lblW/2).toFixed(1)}" y="${(ny-_bf(8)).toFixed(1)}" width="${m.lblW}" height="${_bf(16)}" rx="3" fill="#071008" opacity="0.7"/>`;
          g += `<text x="${nx.toFixed(1)}" y="${(ny+_bf(4)).toFixed(1)}" text-anchor="middle" fill="${lblColor}" font-size="${_bf(12)}" font-weight="700">${_esc(m.shownLbl)}</text>`;
          if(guest) g += _guestPillSvg(nx, ny-_bf(8)-9);
        }
        // Locate flash (gap #10) — inside the marker's own <g> so it
        // inherits the same counter-scale transform as everything else
        // drawn at this anchor.
        if (_isLocated(m.key)) g += _locateRingSvg(bx, by);
        return g + `</g>`;
      };
      // A persistent pin: an away one's red crosshair, a present one's teal dot, its name.
      const _pinSvg = (m, d, lab) => {
        const obj = m.o, px = Math.round(d.x), py = Math.round(d.y), _ok = _esc(m.key), objLabel = m.name;
        const at = _atOf(px, py), guest = !!_guestName(obj);
        const _ring = m.outside ? _outRing(px, py, 17) : "";
        const nameSvg = (fill) => {
          if(!objLabel || !lab.name) return "";
          const [nx, ny] = _nameAt(lab.name, at, guest);
          // Its box takes a tap between its letters (MG.hitBox): a followed one's name has its plate for that.
          return _leaderSvg(lab.name, at, fill) + MG.hitBox(nx, ny, objLabel.length * 3 + 1, 6)
            + `<text x="${nx.toFixed(1)}" y="${(ny+3.5).toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="10" font-weight="600">${_esc(objLabel)}</text>`
            + (guest ? _guestPillSvg(nx, ny-5-9) : "");
        };
        let g;
        if(m.isAway){
          // Red crosshair for away objects (persistent mode)
          g = `<g data-obj-key="${_ok}" data-tip="${_esc(_objTip(obj))}" style="cursor:pointer" opacity="0.92" ${_annT(px, py)}>`;
          g += _legSvg(d, at, "#ef4444");
          g += _ring;
          g += `<circle cx="${px}" cy="${py}" r="22" fill="none" stroke="#ef4444" stroke-width="1.5"/>`;
          g += `<circle cx="${px}" cy="${py}" r="12" fill="none" stroke="#ef4444" stroke-width="2"/>`;
          g += `<circle cx="${px}" cy="${py}" r="4.5" fill="#ef4444"/>`;
          g += `<line x1="${px-27}" y1="${py}" x2="${px-14}" y2="${py}" stroke="#ef4444" stroke-width="1.5"/>`;
          g += `<line x1="${px+14}" y1="${py}" x2="${px+27}" y2="${py}" stroke="#ef4444" stroke-width="1.5"/>`;
          g += `<line x1="${px}" y1="${py-27}" x2="${px}" y2="${py-14}" stroke="#ef4444" stroke-width="1.5"/>`;
          g += `<line x1="${px}" y1="${py+14}" x2="${px}" y2="${py+27}" stroke="#ef4444" stroke-width="1.5"/>`;
          g += nameSvg("#fca5a5");
        } else {
          // Teal dot for active objects (persistent mode)
          g = `<g data-obj-key="${_ok}" data-tip="${_esc(_objTip(obj))}" style="cursor:pointer" opacity="0.88" ${_annT(px, py)}>`;
          g += _legSvg(d, at, "#5eead4");
          g += _ring;
          g += `<circle cx="${px}" cy="${py}" r="13" fill="#5eead4" opacity="0.15"/>`;
          g += `<circle cx="${px}" cy="${py}" r="9" fill="#5eead4" stroke="#071008" stroke-width="1.5" opacity="0.95"/>`;
          g += `<circle cx="${px}" cy="${py}" r="2.5" fill="#071008" opacity="0.7"/>`;
          g += nameSvg("#5eead4");
        }
        if(_isLocated(m.key)) g += _locateRingSvg(px, py);
        return g + `</g>`;
      };
      // Markers whose dots would overlap by more than half: ONE chip with how many (marker_groups.js chipSVG), and
      // shut, who beside it (MG.chipLabel: two or three names, else the first and how many more; the owner,
      // 2026-12-14: "put both in the label"); its hover names them all. A tap opens it, each member round it with its
      // name and a dashed line to its own spot; a tap on it again closes it (ctx.state._ovOpenGroups, through every
      // poll). It carries its members' keys as its own (MG.groupKey), so the 5-second glide keeps it in place and
      // swaps it whole when someone joins or leaves.
      const _chipText = (ms) => MG.chipLabel(ms.map(m => MG.shortName(m.name || "?", _plateChars)), ms.length);
      const _chipSvg = (c, lab) => {
        const members = c.ms.map(x => x.mk), n = members.length;
        const cx = Math.round(c.x), cy = Math.round(c.y), at = _atOf(cx, cy);
        const allAway = members.every(m => m.isAway);
        const clr = members.some(m => m.layer === "followed") ? BEACON_CLR : "#5eead4";
        const names = members.map(m => (m.name || "?") + (m.isAway ? " " + t("(Away)") : "")).join(", ");
        const say = c.open ? t("Tap to put them back together")
          : t("{n} devices too close to show apart: {names}. Tap to show each one.", { n, names });
        let g = `<g data-obj-key="${_esc(c.key)}" data-group="${n}" data-group-key="${_esc(c.key)}" data-tip="${_esc(say)}" `
          + `role="button" tabindex="0" aria-label="${_esc(say)}" style="cursor:pointer" ${_annT(cx, cy)}>`;
        if(members.some(m => m.outside)) g += _outRing(cx, cy, 17);
        if(lab){
          const [nx, ny] = at(lab.x, lab.y), w = _chipText(members).length * (7*BEACON_F) + 10, fill = allAway ? "#a0845c" : clr;
          g += _leaderSvg(lab, at, fill);
          g += `<rect x="${(nx-w/2).toFixed(1)}" y="${(ny-_bf(8)).toFixed(1)}" width="${w.toFixed(1)}" height="${_bf(16)}" rx="3" fill="#071008" opacity="0.7"/>`;
          g += `<text data-group-name="${_esc(c.key)}" x="${nx.toFixed(1)}" y="${(ny+_bf(4)).toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="${_bf(12)}" font-weight="700">${_esc(_chipText(members))}</text>`;
        }
        g += `<g transform="translate(${cx} ${cy})"${allAway ? ' opacity="0.45"' : ""}>${MG.chipSVG(n, _CHIP_R, clr, c.open, _bf(11))}</g>`;
        if(members.some(m => _isLocated(m.key))) g += _locateRingSvg(cx, cy);
        return g + `</g>`;
      };

      // Small dim amber dots for unlabeled objects: nameless, so they never
      // cover a name; drawn first, under everything that has one.
      for(const d of _dimDots){
        s += `<g data-obj-key="${_esc(d.key)}" data-tip="${_esc(_objTip(d.o))}" style="cursor:pointer" opacity="0.6" ${_annT(d.x, d.y)}>`;
        if(d.outside) s += _outRing(d.x, d.y, 17);
        s += `<circle cx="${d.x}" cy="${d.y}" r="6" fill="#f59e0b" stroke="#071008" stroke-width="1" opacity="0.7"/>`;
        if(_isLocated(d.key)) s += _locateRingSvg(d.x, d.y);
        s += `</g>`;
      }
      // One marker unit in drawing units as the map shows it now: the scale annotations are drawn at (_annT), over
      // the zoom of a host that zooms the map itself (Pure Live keeps every annotation's size on the screen with
      // k / zoom); and one screen pixel. "Would overlap" is judged as the screen shows it.
      const _zoomNow = _hostZoom();
      const _mu = _annScaleFor(_annHostW(), _isoFrame().vw) / _zoomNow;
      const _pxNow = _annHostW() > 0 ? _isoFrame().vw / (_annHostW() * _zoomNow) : _mu;
      if(!(ctx.state._ovOpenGroups instanceof Set)) ctx.state._ovOpenGroups = new Set();
      // What this map drew last time (which were one group, where each name stood), from poll to poll.
      if(!ctx.state._ovMarkMemo || typeof ctx.state._ovMarkMemo !== "object") ctx.state._ovMarkMemo = {};
      const _sc = (b) => b && { hw: b.hw * _mu, hh: b.hh * _mu, gap: b.gap * _mu };
      const _fr = _isoFrame();
      const _lay = MG.layoutMarks(_marks.map(m => {
        const S = _sizeOf(m);
        return { key: m.key, x: m.x, y: m.y, r: S.r * _mu, ink: S.ink * _mu, chip: _CHIP_R * _mu,
                 name: _sc(S.name), under: _sc(S.under), away: m.isAway, label: m.name, mk: m };
      }), { open: ctx.state._ovOpenGroups, px: _pxNow, memo: ctx.state._ovMarkMemo,
            // A shut chip's names, a plate as a marker's name has.
            chipName: (ms) => { const text = _chipText(ms.map(x => x.mk)); return { text, ...(_sc(_nameBox((text.length * (7*BEACON_F) + 10) / 2, _bf(8), _bf(5), false))) }; },
            // The names keep clear of the rooms' names (9-unit type round its spot, as drawn above), and of the map's edges.
            over: _roomNamesAt.map(([x, y, room]) => { const hw = (room.length * 2.7 + 2) * _mu, hh = 5.5 * _mu; return [x - hw, y - hh, x + hw, y + hh]; }),
            bounds: [_fr.vx, _fr.vy, _fr.vx + _fr.vw, _fr.vy + _fr.vh] });
      const _labOf = new Map();
      for(const n of _lay.labels){ const L = _labOf.get(n.key) || {}; L[n.kind] = n; _labOf.set(n.key, L); }
      // Away ones first, so a present marker is never under one; the chips over them all.
      const _awayFirst = (p, q) => (q ? 1 : 0) - (p ? 1 : 0);
      for(const d of [..._lay.dots].sort((p, q) => _awayFirst(p.m.away, q.m.away))){
        const m = d.m.mk, lab = _labOf.get(d.key) || {};
        s += m.layer === "followed" ? _followedSvg(m, d, lab) : _pinSvg(m, d, lab);
      }
      for(const c of [..._lay.chips].sort((p, q) => _awayFirst(p.ms.every(x => x.away), q.ms.every(x => x.away)))) s += _chipSvg(c, (_labOf.get(c.key) || {}).chip);

      // Legend at bottom — compact single row, BELOW THE DRAWING.
      //
      // It used to be nailed to y = BASE_H + 4, and BASE_H is a fixed 940
      // design constant. Since the frame has to contain the legend, that
      // pinned the viewBox to ~970 units tall however short the building
      // actually drew — measured on a real house, 970 units of frame around
      // 466 units of content.
      //
      // That is what left the sides blank. The svg carries the default
      // preserveAspectRatio, so a frame that is tall and narrow (740 x 970)
      // rendered into a panel that is wide and short (1532 x 602) scales to
      // fit the HEIGHT and centres, using about 48% of the width available.
      // No amount of re-fitting the drawing inside that frame could help,
      // because the frame itself was the wrong shape.
      //
      // `_isoBB` has tracked every point drawn by the time we get here, so
      // "below the drawing" is a thing we can actually ask.
      const _legendTop = (_isoBB && isFinite(_isoBB.maxY))
        ? Math.max(_isoBB.maxY + 24, 120)
        : BASE_H;
      // The legend spans the DRAWING, not the fixed design width: it used to
      // run from x=10 to x=W-10, which forced the frame to stay at least that
      // wide and put a strip of dead space back on both sides of any building
      // narrower than the canvas constant.
      const _legL = (_isoBB && isFinite(_isoBB.minX)) ? _isoBB.minX : 10;
      const _legR = (_isoBB && isFinite(_isoBB.maxX)) ? _isoBB.maxX : W-10;
      s += `<line x1="${_legL}" y1="${_legendTop+4}" x2="${_legR}" y2="${_legendTop+4}" stroke="#1b3526" stroke-width="0.8"/>`;
      // The legend row is an annotation like any label: scaled about its
      // left end so it reads at a constant size.
      s += `<g ${_annT(Math.round(_legL), Math.round(_legendTop))}>`;
      {
        const ly = _legendTop + 10;
        let lx = _legL + 2;
        sortedIsoLevels.forEach((z, i)=>{
          const color = levelColor(z);
          const groupLabel = _floorLabelForLevel(z);
          s += `<circle cx="${lx+7}" cy="${ly+7}" r="7" fill="${color}" opacity="0.9"/>`;
          s += `<text x="${lx+7}" y="${ly+10}" text-anchor="middle" fill="#071008" font-size="9" font-weight="700">${i+1}</text>`;
          s += `<text x="${lx+18}" y="${ly+10}" fill="${color}" font-size="11" font-weight="500">${_esc(groupLabel)}</text>`;
          lx += 22 + groupLabel.length * 6;
          if (i < sortedIsoLevels.length - 1) {
            s += `<text x="${lx}" y="${ly+10}" fill="#4a6052" font-size="10">\u00B7</text>`;
            lx += 10;
          }
        });
      }
      s += `</g>`;

      return _finishIso(s);
    };

    // Wrapper with floor focus slider + room list toggle
    const outer = document.createElement("div");
    outer.style.cssText = "margin-bottom:16px";

    const focusLbl = document.createElement("span");
    focusLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:80px;display:inline-block";
    focusLbl.textContent = _getFocusLbl(ctx.state._overviewIsoFocusIdx);

    const focusSlider = document.createElement("input");
    focusSlider.type = "range"; focusSlider.min = "0"; focusSlider.max = String(_isoPos.length-1);
    focusSlider.style.cssText = "width:130px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
    focusSlider.value = String(ctx.state._overviewIsoFocusIdx);

    const isoWrap = document.createElement("div");
    isoWrap.style.cssText = "position:relative;margin-top:6px";

    const isoDiv = document.createElement("div");
    // The annotation scale is computed from isoDiv's width when the svg is
    // built. If that width changes afterwards — sidebar collapse, window
    // resize, browser zoom — the baked factor is stale until something else
    // rebuilds the map. So the container is observed, and a width change of
    // more than a few percent rebuilds the svg in place. In place, not via a
    // view re-render: this same isoDiv is what Pure Live mounts, and the map
    // must recover its labels wherever it is hosted. The builder owns the
    // maths; this only decides when to run it again. One observer per map.
    let _annRO = null, _annBuiltAtW = 0;
    /** Re-scale every annotation to the CURRENT width, without rebuilding.
     *
     * k is otherwise fixed at build time, and the rebuild below only fires
     * past a 4% width change — so a smaller resize never corrected the text
     * at all, and a drag left it wrong until the threshold tripped and an
     * expensive rebuild finished. Labels, beacon glyphs and markers looked
     * too big while the panel was being scaled.
     *
     * The transform contract is already in the markup — `data-ann="x y"` is
     * each annotation's anchor and `data-ann-k` is the factor applied — so
     * this re-derives what the build would have written. Same thing Pure
     * Live does to counter zoom (see purelive.js _counterScaleSVG); this
     * counters the container instead. Attribute writes on nodes that already
     * exist: no layout, no re-render, safe to run on every resize tick.
     *
     * Deliberately NOT a replacement for the rebuild: k only fixes the size
     * of annotations, while a large resize also changes what fits, so the
     * threshold rebuild stays.
     */
    const _applyAnnScale = ()=>{
      const svgEl = isoDiv.querySelector("svg");
      if(!svgEl) return;
      const vb = (svgEl.getAttribute("viewBox") || "").split(/\s+/).map(Number);
      const vw = vb.length === 4 ? vb[2] : 0;
      if(!vw) return;
      const k = _annScaleFor(_annHostW(), vw);
      const kStr = k.toFixed(3);
      if(svgEl.getAttribute("data-ann-k") === kStr) return;   // nothing moved
      svgEl.setAttribute("data-ann-k", kStr);
      _scaleAnns(svgEl, kStr);
    };
    ctx.state._isoApplyAnnScale = _applyAnnScale;

    const _watchAnnScale = ()=>{
      _annBuiltAtW = isoDiv.clientWidth || 0;
      if(_annRO || typeof ResizeObserver === "undefined") return;
      _annRO = new ResizeObserver(()=>{
        const w = isoDiv.clientWidth || 0;
        if(!w || !_annBuiltAtW) return;
        // Correct the text size on EVERY tick — cheap, and it is what makes
        // the map read correctly while it is still being resized.
        _applyAnnScale();
        // A big change also changes what fits, so that still earns a rebuild.
        if(Math.abs(w - _annBuiltAtW) / _annBuiltAtW > 0.04){
          _annBuiltAtW = w;
          _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
        }
      });
      _annRO.observe(isoDiv);
    };
    // ── Side margin dial ──────────────────────────────────────────────
    // The svg is width:100% of this box, so its horizontal padding IS the side
    // margin. This was 6% each side — 12% of the panel — described as room to
    // breathe. In use it was not breathing room, it was the reason the map had
    // to be BROWSER-ZOOMED to fill the screen, and browser zoom is what made
    // the beacons look oversized: zoom shrinks clientWidth, k = 0.84*vw/hostW
    // rises, and annotations grow relative to a map that is already width:100%.
    // So the blank sides were the cause and the big beacons were the symptom.
    //
    // 2% each side keeps the drawing off the edge without costing screen. With
    // the frame padding now proportional too, the map fills ~93% of the panel
    // instead of ~70%, which is the whole point: less blank, less zoom needed,
    // beacons stay the size they were designed to be.
    //
    // Percent, not px, so it holds its proportion on any screen. Raise it if
    // the map feels cramped against the edges.
    const MAP_SIDE_PAD_PCT = 2;
    isoDiv.style.cssText = "overflow:auto;border-radius:8px;background:#071008;padding:8px " + MAP_SIDE_PAD_PCT + "%";
    // For screen readers: the map is a figure, described by who is in which
    // room (panel.js _updateMapText, a box no one sees). Nothing drawn changes.
    isoDiv.setAttribute("role", "figure");
    isoDiv.setAttribute("aria-label", t("House map"));
    isoDiv.setAttribute("aria-describedby", "psMapText");

    // ── 3D map loading indicator ────────────────────────────────────────
    const _isoProgressFill = { style: {} }; // stub — no visual progress bar

    /** Rebuild the 3D SVG with a progress indicator. */
    /** Full rebuild: replaces entire SVG (expensive — used for initial load + control changes) */
    // Gap #18, best-in-class roadmap: a floor-focus change (or any other
    // control toggle) used to swap the whole SVG instantly, which read as a
    // flicker rather than a deliberate transition. A true "explode the
    // stack apart" 3D animation would need the rebuild to preserve DOM
    // continuity between the old and new content — a much larger change to
    // the most heavily-shared rendering path in the codebase (the same
    // risk gap #11 already declined to take here). A short opacity
    // crossfade around the SAME instant innerHTML swap gets most of the
    // visual benefit for none of that risk. Skipped on the very first
    // build (nothing to fade FROM) via this one-shot flag.
    let _isoRebuiltOnce = false;
    function _rebuildIso(focusZ) {
      const doBuild = () => {
        _isoProgressFill.style.transition = "none";
        _isoProgressFill.style.width = "40%";
        _isoProgressFill.style.background = "#a855f7";
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            isoDiv.innerHTML = buildIsoSVG(focusZ);
            // Must run HERE, not at any of _rebuildIso's callers: buildIsoSVG
            // just ran synchronously (this line), so setHatchRange has set
            // this build's scale — a caller reading it before this deferred
            // rAF pair runs would show the PREVIOUS build's dBm range.
            if (_heatLegendRefresh) _heatLegendRefresh();
            _watchAnnScale();
            ctx.state._isoBuildPending = false;
            // Inject a <g> wrapper for objects so we can swap it on polls
            const svgEl = isoDiv.querySelector("svg");
            if (svgEl) {
              const marker = "<!-- ISO_OBJECTS_START -->";
              const html = svgEl.innerHTML;
              const idx = html.indexOf(marker);
              if (idx >= 0) {
                const staticPart = html.substring(0, idx);
                const dynPart = html.substring(idx + marker.length);
                svgEl.innerHTML = staticPart + `<g id="iso-objects">${dynPart}`;
              }
              keepLoopPhase(svgEl);
            }
            if (_drawn) { _drawn(); _drawn = null; }
            _isoProgressFill.style.transition = "width 0.2s";
            _isoProgressFill.style.width = "100%";
            _isoProgressFill.style.background = "#52b788";
            setTimeout(() => { _isoProgressFill.style.width = "0"; }, 600);
            // Fade back in after the swap — the other half of the crossfade
            // started below. Only runs once isoDiv was actually faded out.
            if (isoDiv.style.opacity === "0") {
              requestAnimationFrame(() => { isoDiv.style.opacity = "1"; });
            }
          });
        });
      };

      // prefers-reduced-motion: the new map in place, without the crossfade.
      if (!_isoRebuiltOnce || prefersStill()) {
        _isoRebuiltOnce = true;
        doBuild();
        return;
      }
      isoDiv.style.transition = "opacity 150ms ease";
      isoDiv.style.opacity = "0";
      setTimeout(doBuild, 150);
    }

    /** Light update: only rebuilds object dots (cheap — used for 5s polls).
     *  Returns how many markers glided somewhere new (liveMovedWord). */
    function _updateIsoObjects() {
      const svgEl = isoDiv.querySelector("svg");
      const objGroup = svgEl && svgEl.querySelector("#iso-objects");
      if (!svgEl || !objGroup) return 0; // no static base yet, skip
      // Build the full SVG and extract just the objects portion. skipOverlays:
      // the heat/warp markup this builds lands entirely before the marker
      // below and is discarded, so there is no reason to pay for it here.
      const fullSvg = buildIsoSVG(_getFocusZ(ctx.state._overviewIsoFocusIdx), { skipOverlays: true });
      const marker = "<!-- ISO_OBJECTS_START -->";
      const idx = fullSvg.indexOf(marker);
      if (idx < 0) return 0;
      const endSvg = fullSvg.lastIndexOf("</svg>");
      if (endSvg < 0) return 0;
      const dynHtml = fullSvg.substring(idx + marker.length, endSvg);
      // Keyed morph, not destroy-and-rebuild: an object keeps its own DOM
      // node across polls and GLIDES from its old anchor to its new one
      // (mergeObjectLayer, iso_motion.js) instead of teleporting. Trail
      // lines and other unkeyed markup still get the plain swap they
      // always had.
      const merged = mergeObjectLayer(objGroup, dynHtml);
      // In a host that zooms the map itself (Pure Live), the new markers at the size it keeps every annotation at,
      // k / zoom (purelive.js _counterScaleSVG), as the layout above measured them; as built here on the Overview.
      const zoom = _hostZoom();
      if (zoom !== 1) _scaleAnns(objGroup, ((parseFloat(svgEl.getAttribute("data-ann-k")) || 1) / zoom).toFixed(4));

      // ── Scanner markers ────────────────────────────────────────────────
      // They are emitted BEFORE the marker above, so everything up to it was
      // just discarded — which is what keeps an active radio's blink running
      // instead of restarting every poll. The cost is that a radio changing
      // scan mode would not repaint until a full rebuild, and a scan mode CAN
      // change at any time: every radio requests AUTO, meaning the manager
      // promotes it to active on demand.
      //
      // So sync them here, and ONLY the ones whose markup actually differs.
      // Comparing rendered markup rather than re-deriving the colour keeps
      // buildIsoSVG the single source of truth — there is no second copy of
      // the rule to drift — and leaving an unchanged group untouched is what
      // keeps its blink running (a new one joins in step: keepLoopPhase).
      const freshStatic = fullSvg.substring(0, idx);
      if (freshStatic.includes("data-scanner-src")) {
        const holder = document.createElement("div");
        holder.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg">${freshStatic}</svg>`;
        let swapped = false;
        for (const fresh of holder.querySelectorAll("[data-scanner-src]")) {
          const src = fresh.getAttribute("data-scanner-src");
          if (!src) continue;
          const live = svgEl.querySelector(`[data-scanner-src="${CSS.escape(src)}"]`);
          if (live && live.outerHTML !== fresh.outerHTML) { live.replaceWith(fresh.cloneNode(true)); swapped = true; }
        }
        if (swapped) keepLoopPhase(svgEl);
      }
      return merged.moved;
    }

    // This map's own poll updater (the dots only), on its own element, with its form.
    outer._padspanPoll = _updateIsoObjects;
    outer.setAttribute("data-padspan-poll", _ovForm);
    // And the frame it is drawn with now (its turn, its Gap and L/R): where a spot is on this map, for a host that
    // finds one on it (Live Tracker's search flies there).
    outer._padspanFrame = () => _fabF;
    // Drawn: its first build is in (two frames after it is on the page; until then it says "Drawing the tilted
    // map…"). What a first open's time runs to (panel.js _loadNote, client_load:overview).
    let _drawn = null;
    outer._padspanDrawn = new Promise((r) => { _drawn = r; });

    // Initial load: show loading placeholder, defer heavy SVG build until DOM is ready
    // Set a flag so the 5s poll doesn't clobber us before the first build finishes
    ctx.state._isoBuildPending = true;
    isoDiv.innerHTML = `<div style="text-align:center;padding:60px 0;color:#52b788;font-size:13px">${t("Drawing the tilted map…")}</div>`;
    _isoProgressFill.style.transition = "none";
    _isoProgressFill.style.width = "40%";
    _isoProgressFill.style.background = "#a855f7";

    // Hover info overlay — upper-left corner of the map
    const isoTipEl = document.createElement("div");
    isoTipEl.style.cssText = "position:absolute;top:8px;left:8px;background:rgba(7,16,8,0.92);" +
      "border:1px solid #2d6a4f;border-radius:8px;padding:6px 10px;font-size:11px;color:#a7f3d0;" +
      "pointer-events:none;white-space:pre-line;max-width:min(260px,calc(100vw - 40px));z-index:5;display:none;" +
      "font-family:ui-monospace,SFMono-Regular,Consolas,monospace;line-height:1.5";
    isoWrap.appendChild(isoDiv);
    isoWrap.appendChild(isoTipEl);

    // Event delegation: hover → show info overlay, click → open detail modal
    isoDiv.addEventListener("mouseover", (e) => {
      const g = e.target.closest("[data-tip]");
      if(g){
        isoTipEl.textContent = "";
        const lines = g.getAttribute("data-tip").split("|");
        lines.forEach((line, i) => {
          if(i > 0) isoTipEl.appendChild(document.createElement("br"));
          isoTipEl.appendChild(document.createTextNode(line));
        });
        isoTipEl.style.display = "block";
      }
    });
    isoDiv.addEventListener("mouseout", (e) => {
      const g = e.target.closest("[data-tip]");
      if(!g || !isoDiv.contains(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest("[data-tip]")))
        isoTipEl.style.display = "none";
    });
    // A group's chip (marker_groups.js layoutMarks): a tap, or Enter, opens it round itself, a tap on it again closes
    // it; the markers are laid out again at once.
    const _toggleGroup = (chip) => {
      const open = ctx.state._ovOpenGroups instanceof Set ? ctx.state._ovOpenGroups : (ctx.state._ovOpenGroups = new Set());
      const k = chip.getAttribute("data-group-key");
      if (open.has(k)) open.delete(k); else open.add(k);
      _updateIsoObjects();
    };
    isoDiv.addEventListener("keydown", (e) => {
      const chip = e.target && e.target.closest ? e.target.closest("[data-group-key]") : null;
      if (!chip || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      _toggleGroup(chip);
    });
    isoDiv.addEventListener("click", (e) => {
      // The thing drawn on top where the tap landed takes it, on a mouse and a finger alike (marker_groups.js hitOf,
      // the Flat map's rule too): it asked "a receiver here?" before "a device here?".
      let hit = MG.hitOf(e.target);
      // A receiver with no live record opens nothing: the tap goes on to what holds it (its room), as before.
      const radio = hit && hit.kind === "receiver" && hit.key ? allRadios_live.find(r => r.source === hit.key) : null;
      if (hit && hit.kind === "receiver" && !radio) hit = MG.hitOf(hit.el.parentNode);
      if (!hit) return;
      if (hit.kind === "group") { _toggleGroup(hit.el); return; }
      if (hit.kind === "receiver") {
        if (radio) ctx.actions.showScannerDetail(radio);
        return;
      }
      if (hit.kind === "device") {
        const objKey = hit.key;
        if(!objKey) return;
        const obj = allObjects.find(o =>
          (o.key||"") === objKey || (o.address||"") === objKey || (o.entity_id||"") === objKey);
        if(obj) ctx.actions.showObjectDetail(obj);
        return;
      }
      // Click-to-focus (gap #18, best-in-class roadmap): a room polygon
      // with no marker/scanner under the click point focuses its own
      // floor — the direct way in, instead of the slider being the only
      // path. A plain instant switch, matching the slider's own behaviour;
      // the crossfade in _rebuildIso is what makes it read as deliberate.
      const room = hit.key;
      const fid = room && _fabOK && _isoFabricW[room] && _isoFabricW[room].floor_id;
      if(!fid) return;
      const z = _fabF.levelOf(fid);
      const lvlIdx = _fabF.levels.indexOf(z);
      if(lvlIdx < 0) return;
      const focusIdx = 2 * lvlIdx + 1;
      if(ctx.state._overviewIsoFocusIdx === focusIdx) return;
      ctx.state._overviewIsoFocusIdx = focusIdx;
      focusSlider.value = String(focusIdx);
      focusLbl.textContent = _getFocusLbl(focusIdx);
      _rebuildIso(_getFocusZ(focusIdx));
    });

    const haFloors2 = ctx.state.model?.floors || [];
    focusSlider.addEventListener("input", ()=>{
      ctx.state._overviewIsoFocusIdx = parseInt(focusSlider.value, 10);
      focusLbl.textContent = _getFocusLbl(ctx.state._overviewIsoFocusIdx);
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
    });

    // Room list toggle
    if(ctx.state._overviewShowRoomList === undefined) ctx.state._overviewShowRoomList = false;
    const roomListPanel = document.createElement("div");
    roomListPanel.style.cssText = `margin-top:10px;display:${ctx.state._overviewShowRoomList?"block":"none"}`;

    // The room list is the fabric's roster — every room with geometry,
    // indoors and out, named by its floor.
    const ovRoomRows = [];
    for(const [room, g] of Object.entries((ctx.state.model||{}).room_geometry_m || {})){
      const floorId = String((g && g.floor_id) || "");
      const haFlr = haFloors2.find(f=>String(f.id)===floorId);
      const flLbl = haFlr ? (haFlr.name||haFlr.id) : (floorId==="__outside__" ? t("Outside") : (floorId||"—"));
      const objsInRoom = allObjects.filter(o=>_presentInRoom(ctx,o,room));
      ovRoomRows.push({ room, floor: flLbl, count: objsInRoom.length, objects: objsInRoom });
    }
    ovRoomRows.sort((a,b)=>a.room.localeCompare(b.room));

    if(ovRoomRows.length){
      const thStyle = "padding:5px 8px;color:#94a3b8;font-weight:500;text-align:left";
      const tbl = el("table",{style:"width:100%;border-collapse:collapse;font-size:13px"},[
        el("thead",{},el("tr",{style:"border-bottom:1px solid #1b3526"},[
          el("th",{style:thStyle+";width:24px"}),
          el("th",{style:thStyle},t("Room")),
          el("th",{style:thStyle},t("Floor")),
          el("th",{style:thStyle},t("Objects")),
        ])),
      ]);
      const tbody2 = document.createElement("tbody");
      const roomColorFn2 = ctx.helpers.roomColor;
      for(const rr of ovRoomRows){
        const color = roomColorFn2(rr.room);
        const hasFollowed = rr.objects.some(o=> followedOf(o, ctx.state.settings, () => ctx.actions.followedHas(o.address||"") || ctx.actions.followedHas(o.entity_id||"")));
        // Build object summary chips
        const objChips = el("div",{style:"display:flex;flex-wrap:wrap;gap:3px;margin-top:2px"});
        for(const o of (rr.objects||[]).slice(0,6)){
          const oKey = o.address || o.entity_id || "";
          const isF = followedOf(o, ctx.state.settings, () => ctx.actions.followedHas(oKey));
          const tagLbl = deviceName(o, "?");
          const lbl = (_guestName(o) || tagLbl).substring(0,16);
          const oc = isF ? "#fbbf24" : (o.identified ? "#5eead488" : "#f59e0b88");
          const chip = el("span",{style:`font-size:10px;padding:1px 5px;border-radius:3px;background:${oc}22;color:${isF?"#fbbf24":"#94a3b8"};border:1px solid ${oc};white-space:nowrap${isF?";font-weight:700":""}`}, isF ? lbl + " \u25C9" : lbl);
          if(_guestName(o)){
            chip.title = t("Tag: {name}", { name: tagLbl });
            chip.appendChild(el("span",{style:_GUEST_PILL_CSS+";margin-left:4px;line-height:12px"}, t("Guest")));
          }
          objChips.appendChild(chip);
        }
        if(rr.objects.length > 6) objChips.appendChild(el("span",{style:"font-size:10px;color:#64748b"}, `+${rr.objects.length-6}`));

        const roomCell = el("td",{style:"padding:5px 8px"},[
          el("span",{style:"font-weight:600;color:#e2e8f0"}, rr.room),
          hasFollowed ? el("span",{style:"margin-left:6px;font-size:10px;color:#fbbf24;font-weight:700"}, "\u25C9 " + t("tracked")) : null,
        ].filter(Boolean));

        const tr2 = el("tr",{style:"border-bottom:1px solid #0f2017;cursor:pointer"},[
          el("td",{style:"padding:5px 8px"},el("span",{style:`display:inline-block;width:14px;height:14px;border-radius:50%;background:${color};vertical-align:middle`})),
          roomCell,
          el("td",{style:"padding:5px 8px;color:#94a3b8"}, rr.floor),
          el("td",{style:"padding:5px 8px"}, [
            el("span",{style:"color:#94a3b8"}, rr.count ? String(rr.count) : ""),
            objChips,
          ]),
        ]);
        tr2.addEventListener("click",()=>ctx.actions.showRoomDetail(rr.room));
        tbody2.appendChild(tr2);
      }
      tbl.appendChild(tbody2);
      roomListPanel.appendChild(tbl);
    } else {
      const msg = document.createElement("div");
      msg.className = "muted"; msg.style.cssText = "font-size:12px;padding:8px";
      msg.textContent = t("No rooms drawn yet. Draw them in Setup's Draw the rooms step.") + " ";
      const draw = _drawRoomsBtn(ctx);
      if (draw) msg.appendChild(draw);
      roomListPanel.appendChild(msg);
    }

    const roomToggleBtn = document.createElement("button");
    roomToggleBtn.className = "btn inline";
    roomToggleBtn.style.cssText = "padding:1px 6px;font-size:11px";
    roomToggleBtn.textContent = ctx.state._overviewShowRoomList ? t("Rooms") + " \u25BC" : t("Rooms");
    roomToggleBtn.addEventListener("click", ()=>{
      ctx.state._overviewShowRoomList = !ctx.state._overviewShowRoomList;
      roomToggleBtn.textContent = ctx.state._overviewShowRoomList ? t("Rooms") + " \u25BC" : t("Rooms");
      roomListPanel.style.display = ctx.state._overviewShowRoomList ? "block" : "none";
    });

    // Spacing sliders (Gap, L/R below) share this debounce timer — see the
    // comment on ovGapSlider's own "input" handler.
    let _ovGapDebounce = null;
    // Spacing slider
    const ovGapLbl = document.createElement("span");
    ovGapLbl.style.cssText = "font-size:11px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
    ovGapLbl.textContent = String(ctx.state._overviewFloorGap);
    const ovGapSlider = document.createElement("input");
    // The same spacings as the Atlas's fit (atlas_fit.js SPACING and SIDEWAYS), so Fit to screen's answer is a slider value.
    ovGapSlider.type="range"; ovGapSlider.min="60"; ovGapSlider.max="420"; ovGapSlider.step="10";
    ovGapSlider.style.cssText = "width:110px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
    ovGapSlider.value = String(ctx.state._overviewFloorGap);
    // Debounced, not called on every tick (2026-09-09: "the screen
    // goes so light you can't see what you are adjusting"). _rebuildIso
    // crossfades the map to opacity 0 and back on EVERY call; dragging a
    // slider fires "input" far faster than that 150ms fade can complete,
    // so each tick re-armed the fade-out before the previous one ever
    // reached fade-back-in — the map stayed near-invisible for the whole
    // drag. Same 150ms debounce the heat/contrast sliders already use
    // below, for the identical reason.
    // The projection follows the spacing sliders (and ⟳ 90°): a new frame at
    // the current Gap, L/R and turn, and every room's middle placed in it again,
    // and every trail's kept point too, from its metres and storey
    // (iso_motion.js trailReframe): a trail stays with its device.
    const _regap = () => {
      _ovFG = ctx.state._overviewFloorGap;
      _ovHG = ctx.state._overviewHorizGap;
      _fabF = _frameAtGaps();
      _rebuildPositions();
      if (ctx.state._overviewTrails) trailReframe(ctx.state._overviewTrails, (a) => _fabF.iso(a.x, a.y, a.z));
    };
    ovGapSlider.addEventListener("input",()=>{
      ctx.state._overviewFloorGap = parseInt(ovGapSlider.value, 10);
      ovGapLbl.textContent = String(ctx.state._overviewFloorGap);
      _regap();
      if (_ovGapDebounce) clearTimeout(_ovGapDebounce);
      _ovGapDebounce = setTimeout(() => { _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx)); }, 150);  // _overviewIsoFocus was never set: every floor drew unfocused, at 10%
    });

    // L/R horizontal offset slider
    const ovHorizLbl = document.createElement("span");
    ovHorizLbl.style.cssText = "font-size:11px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
    ovHorizLbl.textContent = String(ctx.state._overviewHorizGap);
    const ovHorizSlider = document.createElement("input");
    ovHorizSlider.type="range"; ovHorizSlider.min="-520"; ovHorizSlider.max="520"; ovHorizSlider.step="10";
    ovHorizSlider.style.cssText = "width:110px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
    ovHorizSlider.value = String(ctx.state._overviewHorizGap);
    ovHorizSlider.addEventListener("input",()=>{
      ctx.state._overviewHorizGap = parseInt(ovHorizSlider.value, 10);
      ovHorizLbl.textContent = String(ctx.state._overviewHorizGap);
      _regap();
      if (_ovGapDebounce) clearTimeout(_ovGapDebounce);
      _ovGapDebounce = setTimeout(() => { _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx)); }, 150);  // _overviewIsoFocus was never set: every floor drew unfocused, at 10%
    });

    const ctrlRow = document.createElement("div");
    // One text size for the whole row (2026-12-13 review: labels and buttons were 10 px, the values 12 px): 11 px,
    // whole px, as the Atlas's own buttons.
    ctrlRow.style.cssText = "display:flex;align-items:center;gap:4px;flex-wrap:wrap;font-size:11px";
    // On a wall the row lies over the map's top and fades while nobody is there (views/wall_mode.js, styles.css);
    // what sets the map up (Gap, L/R, Save, Reset, Fit to screen, the help) is not shown there.
    ctrlRow.classList.add("ov-ctrl", "ov-wall-fade");
    // A label, its slider and its value are one unit: when the row wraps (a
    // phone) the whole unit moves to the next line, never the slider alone.
    // Same 4px gap as the row, so an unwrapped row is spaced as it always was.
    const _ctrlUnit = () => {
      const g = document.createElement("span");
      g.style.cssText = "display:inline-flex;align-items:center;gap:4px;white-space:nowrap";
      ctrlRow.appendChild(g);
      return g;
    };
    const floorUnit = _ctrlUnit();
    const floorLbl = document.createElement("span");
    floorLbl.style.cssText = "color:#94a3b8";
    floorLbl.textContent = t("Floor:");
    floorUnit.appendChild(floorLbl);
    // Step buttons (gap #18, best-in-class roadmap) — the practical benefit
    // of "swipe floor switching" without the gesture-conflict risk: a
    // single-finger swipe on the map is already how Pure Live's viewport
    // pans, so a real swipe-to-change-floor detector would have to fight
    // that existing, load-bearing gesture. A tap target sidesteps it.
    // Always lands on a single floor, never an adjacent-pair position.
    const _stepFloor = (dir) => {
      const cur = ctx.state._overviewIsoFocusIdx ?? 0;
      const next = Math.max(0, Math.min(_isoPos.length - 1, cur === 0 ? (dir > 0 ? 1 : 0) : cur + dir * 2));
      if (next === cur) return;
      ctx.state._overviewIsoFocusIdx = next;
      focusSlider.value = String(next);
      focusLbl.textContent = _getFocusLbl(next);
      _rebuildIso(_getFocusZ(next));
    };
    const floorPrevBtn = document.createElement("button");
    floorPrevBtn.className = "btn inline";
    floorPrevBtn.style.cssText = "padding:1px 6px;font-size:11px;color:#94a3b8";
    floorPrevBtn.textContent = "◀";
    floorPrevBtn.title = t("Previous floor");
    floorPrevBtn.addEventListener("click", () => _stepFloor(-1));
    floorUnit.appendChild(floorPrevBtn);
    focusSlider.style.cssText = "width:90px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
    focusLbl.style.cssText = "color:#94a3b8;min-width:60px;display:inline-block";
    floorUnit.appendChild(focusSlider);
    const floorNextBtn = document.createElement("button");
    floorNextBtn.className = "btn inline";
    floorNextBtn.style.cssText = "padding:1px 6px;font-size:11px;color:#94a3b8";
    floorNextBtn.textContent = "▶";
    floorNextBtn.title = t("Next floor");
    floorNextBtn.addEventListener("click", () => _stepFloor(1));
    floorUnit.appendChild(floorNextBtn);
    floorUnit.appendChild(focusLbl);
    // Outdoor — sits with the floor control because that is what it is: the
    // areas that are not a storey of the building.
    const ovOutBtn = document.createElement("button");
    ovOutBtn.className = "btn inline";
    const _outStyle = (on) => `padding:1px 6px;font-size:11px;margin-left:4px;${on ? "background:#0f2a1a;border-color:#4ade80;color:#a7f3d0;font-weight:700" : "color:#94a3b8"}`;
    const _outLabel = (on) => on ? t("Outdoor ON") : t("Outdoor");
    ovOutBtn.style.cssText = _outStyle(ctx.state._overviewShowOutdoor);
    ovOutBtn.textContent = _outLabel(ctx.state._overviewShowOutdoor);
    ovOutBtn.title = t("Show sheds, driveways and other areas that are not a storey. They are fitted into the building's footprint, not drawn at their true distance.");
    ovOutBtn.addEventListener("click", ()=>{
      ctx.state._overviewShowOutdoor = !ctx.state._overviewShowOutdoor;
      ovOutBtn.style.cssText = _outStyle(ctx.state._overviewShowOutdoor);
      ovOutBtn.textContent = _outLabel(ctx.state._overviewShowOutdoor);
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
      ctx.actions.settingsSet({ overview_show_outdoor: ctx.state._overviewShowOutdoor });
    });
    ctrlRow.appendChild(ovOutBtn);
    // Spacing
    const ovSpacingLbl = document.createElement("span");
    ovSpacingLbl.style.cssText = "color:#94a3b8;margin-left:4px";
    ovSpacingLbl.textContent = t("Gap:");
    const gapUnit = _ctrlUnit();
    gapUnit.appendChild(ovSpacingLbl);
    ovGapSlider.style.cssText = "width:70px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
    gapUnit.appendChild(ovGapSlider);
    gapUnit.appendChild(ovGapLbl);
    // L/R
    const ovLRLbl = document.createElement("span");
    ovLRLbl.style.cssText = "color:#94a3b8;margin-left:4px";
    ovLRLbl.textContent = t("L/R:");
    const lrUnit = _ctrlUnit();
    lrUnit.appendChild(ovLRLbl);
    ovHorizSlider.style.cssText = "width:70px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
    lrUnit.appendChild(ovHorizSlider);
    lrUnit.appendChild(ovHorizLbl);
    // Save button — persists all three slider values to settings store
    const ovSaveLbl = document.createElement("span");
    ovSaveLbl.style.cssText = "color:#94a3b8;min-width:40px";
    const ovSaveBtn = document.createElement("button");
    ovSaveBtn.className = "btn inline";
    ovSaveBtn.style.cssText = "padding:1px 6px;font-size:11px";
    ovSaveBtn.title = t("Save these slider positions so the view reopens with the same layout");
    ovSaveBtn.textContent = t("Save");
    ovSaveBtn.addEventListener("click", async ()=>{
      ovSaveBtn.disabled = true;
      try{
        await ctx.actions.settingsSet({
          overview_iso_floor_gap: ctx.state._overviewFloorGap,
          overview_iso_horiz_gap: ctx.state._overviewHorizGap,
          overview_iso_focus:     ctx.state._overviewIsoFocusIdx,
        });
        ovSaveLbl.textContent = t("Saved ✓");
        setTimeout(()=>{ ovSaveLbl.textContent = ""; }, 2000);
      }catch(e){ ovSaveLbl.textContent = t("Error"); }
      ovSaveBtn.disabled = !!_turnNow();   // greyed again if the house was turned meanwhile (the layout is set at 0°)
    });
    const ovResetBtn = document.createElement("button");
    ovResetBtn.className = "btn inline";
    ovResetBtn.style.cssText = "padding:1px 6px;font-size:11px";
    ovResetBtn.title = t("Reset sliders to default values and clear the saved layout");
    ovResetBtn.textContent = t("Reset");
    // Reset asks first, in the panel's own sheet (no browser confirm(): unreadable on a kiosk), and says what it
    // changes: the saved Gap, L/R and floor are the house's, every screen's, and the Atlas opens on the same ones.
    // It saved them for every screen at once, beside Save, with nothing asked.
    const _resetNow = async ()=>{
      ctx.state._overviewFloorGap = 150;
      ctx.state._overviewHorizGap = 0;
      ctx.state._overviewIsoFocusIdx = 0;
      ovGapSlider.value   = "150"; ovGapLbl.textContent   = "150";
      ovHorizSlider.value = "0";   ovHorizLbl.textContent = "0";
      focusSlider.value   = "0";   focusLbl.textContent   = t("All floors");
      _regap();
      _rebuildIso(null);
      ovResetBtn.disabled = true;
      try{
        await ctx.actions.settingsSet({ overview_iso_floor_gap:150, overview_iso_horiz_gap:0, overview_iso_focus:0 });
        ovSaveLbl.textContent = t("Reset ✓");
        setTimeout(()=>{ ovSaveLbl.textContent = ""; }, 2000);
      }catch(e){ ovSaveLbl.textContent = t("Error"); }
      ovResetBtn.disabled = !!_turnNow();   // greyed again if the house was turned meanwhile
    };
    ovResetBtn.addEventListener("click", ()=>{
      const yes = el("button", { class: "btn inline", "data-ov-reset-yes": "", style: "background:#7f1d1d;border-color:#dc2626;color:#fecaca;font-weight:700" },
        t("Reset for every screen"));
      const no = el("button", { class: "btn inline", "data-ov-reset-no": "" }, t("Cancel"));
      yes.addEventListener("click", () => { ctx.actions.closeModal(); _resetNow(); });
      no.addEventListener("click", () => ctx.actions.closeModal());
      ctx.actions.openModal(t("Reset the saved view?"), el("div", { "data-ov-reset-ask": "" }, [
        el("p", { style: "margin:0 0 10px" }, t("This puts Gap, L/R and the floor back to the start and saves that for every screen of the house.")),
        el("p", { style: "margin:0 0 14px" }, t("The Atlas opens on the same saved view, so it changes there too.")),
        el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, [yes, no]),
      ]));
    });
    // Fit to screen (2026-12-13 review: the empty bands beside the map came from the arrangement, a saved Gap and L/R
    // that stack the floors into a tall tower, not from padding): the Gap and L/R that draw this house largest in the
    // map's width and the screen's height under its top (atlas_fit.bestLayout, the Atlas wall's own rule). The two
    // sliders move as a hand would move them; Save keeps it, Reset undoes it. The projection and its angles stay.
    const ovFitBtn = document.createElement("button");
    ovFitBtn.className = "btn inline";
    ovFitBtn.style.cssText = "padding:1px 6px;font-size:11px";
    ovFitBtn.setAttribute("data-ov-fit", "");
    ovFitBtn.title = t("Set Gap and L/R so the whole house is drawn as large as this screen allows; Save keeps it");
    ovFitBtn.textContent = t("Fit to screen");
    ovFitBtn.addEventListener("click", ()=>{
      if (!FIT) return;
      // The house unturned: Gap and L/R are the layout every screen shares, set at 0° (a turned map draws its own Gap).
      const shapes = FIT.floorShapes(_frameAt(0, 0, 0), 0, 0);
      const r = isoDiv.getBoundingClientRect();
      const w = _annHostW() || r.width;
      const h = Math.max(300, (window.innerHeight || 0) - Math.max(0, r.top) - 20);
      const best = FIT.bestLayout(shapes, w, h);
      ctx.state._overviewFloorGap = best.floorGap;
      ctx.state._overviewHorizGap = best.horizGap;
      ovGapSlider.value = String(best.floorGap); ovGapLbl.textContent = String(best.floorGap);
      ovHorizSlider.value = String(best.horizGap); ovHorizLbl.textContent = String(best.horizGap);
      _regap();
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
    });
    // ⟳ 90° (the owner, 2026-12-24: "turning the house in overview. And when turned it needs to remember the
    // orientation"): each press turns the house a quarter about its own middle, the way the Atlas's 3D ⟳ 90° turns it,
    // and this browser keeps the turn at once (_ovKeepTurn): this PC or phone only, after a restart too. Not in Save or
    // Reset, which set the map up for everyone; not on a wall, which draws the house unturned. Everything on the map
    // turns with it, as it is all drawn through the one frame (_frameAt). Where each name stood (_ovMarkMemo) belongs
    // to the old drawing: the names are laid out afresh, as on a first draw.
    const ovTurnBtn = document.createElement("button");
    ovTurnBtn.className = "btn inline";
    ovTurnBtn.style.cssText = "padding:1px 6px;font-size:11px";
    ovTurnBtn.setAttribute("data-ov-turn", "");
    ovTurnBtn.title = t("Turn the house a quarter");
    ovTurnBtn.textContent = "⟳ 90°";
    // While turned, the layout every screen shares is set at 0° (the owner's pick: the turn is this browser's view,
    // Save and Reset the shared layout): Gap, L/R, Save, Reset and Fit to screen stay in the row, greyed and dimmed
    // (the panel's buttons keep their colours when disabled), their tooltips saying why, so a turned view never writes
    // its layout for everyone (review A1: a turned Fit, saved, hid rooms unturned). ⟳ 90° is lit while the house is
    // turned, and the Gap's figure is the one drawn (the slider and the setting keep the saved one). Nothing is added to
    // the row, which keeps its width turned: a note there (88 px with its gap) overflowed a 1600 px screen's row, which
    // had 23 px to spare, so its last two buttons wrapped onto a second line and the map moved down. Unturned, as ever.
    const _lockTip = t("The layout is set at 0°: turn the house back to change it");
    const _tips = new Map([ovGapSlider, ovHorizSlider, ovSaveBtn, ovResetBtn, ovFitBtn].map(n => [n, n.title]));
    // A tooltip, or none at all (the sliders and the Gap's figure have none unturned: no empty title is added).
    const _tip = (n, s) => { n.title = s; if (!s) n.removeAttribute("title"); };
    const _syncTurnLock = () => {
      const turned = !!_turnNow();
      for (const [n, tip] of _tips) { n.disabled = turned; n.style.opacity = turned ? "0.45" : ""; _tip(n, turned ? _lockTip : tip); }
      // The figure drawn, marked as the turn's (⟳, as the lit button), in the label's own width; the tooltip says it.
      const moved = turned && _drawFG !== ctx.state._overviewFloorGap;
      ovGapLbl.textContent = moved ? `${_drawFG} ⟳` : String(ctx.state._overviewFloorGap);
      _tip(ovGapLbl, moved ? t("Drawn at {n} while the house is turned (saved: {saved})", { n: _drawFG, saved: ctx.state._overviewFloorGap }) : "");
      ovTurnBtn.style.cssText = "padding:1px 6px;font-size:11px" + (turned ? ";background:#0f2a1a;border-color:#4ade80;color:#a7f3d0" : "");
      ovTurnBtn.title = turned ? `${t("Turn the house a quarter")}. ${_lockTip}` : t("Turn the house a quarter");
    };
    _syncTurnLock();
    ovTurnBtn.addEventListener("click", ()=>{
      if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("overview_turn:pressed");
      ctx.state._overviewTurn = (ctx.state._overviewTurn + 90) % 360;
      _ovKeepTurn(ctx.state._overviewTurn);
      ctx.state._ovMarkMemo = {};
      _regap();
      _syncTurnLock();
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
    });
    for (const n of [gapUnit, lrUnit, ovSaveBtn, ovResetBtn, ovFitBtn, ovTurnBtn, ovSaveLbl]) n.classList.add("ov-wall-hide");
    ctrlRow.appendChild(ovSaveBtn);
    ctrlRow.appendChild(ovResetBtn);
    ctrlRow.appendChild(ovFitBtn);
    ctrlRow.appendChild(ovTurnBtn);
    ctrlRow.appendChild(ovSaveLbl);
    ctrlRow.appendChild(roomToggleBtn);

    // View-mode toggle — flip to the top-down overhead (2D) map.
    const ovTo2d = document.createElement("button");
    ovTo2d.className = "btn inline";
    ovTo2d.style.cssText = "padding:1px 6px;font-size:11px;color:#94a3b8";
    ovTo2d.textContent = "▣ " + t("Flat map");
    ovTo2d.title = t("Switch to the Flat map, seen from straight above");
    ovTo2d.addEventListener("click", async ()=>{
      ovTo2d.disabled = true;
      try { await ctx.actions.settingsSet({ overview_2d_mode: true }); }
      catch(e){ ovTo2d.disabled = false; if(ctx.toast) ctx.toast(t("Failed to switch view"), true); }
    });
    // A control whose result can't show on this screen is not drawn on it: a wall always draws the Tilted map (the
    // Flat map gate above, !ovWall), so there this button only changed every other screen of the house.
    ovTo2d.classList.add("ov-wall-hide");
    ctrlRow.appendChild(ovTo2d);

    const ovPersistentBtn = document.createElement("button");
    ovPersistentBtn.className = "btn inline";
    const _pinStyle = (on) => `padding:1px 6px;font-size:11px;${on ? "background:#7f1d1d;border-color:#ef4444;color:#fca5a5;font-weight:700" : "color:#94a3b8"}`;
    ovPersistentBtn.style.cssText = _pinStyle(ctx.state._overviewPersistentPins);
    ovPersistentBtn.textContent = ctx.state._overviewPersistentPins ? t("Pins ON") : t("Pins");
    ovPersistentBtn.addEventListener("click", ()=>{
      ctx.state._overviewPersistentPins = !ctx.state._overviewPersistentPins;
      ovPersistentBtn.style.cssText = _pinStyle(ctx.state._overviewPersistentPins);
      ovPersistentBtn.textContent = ctx.state._overviewPersistentPins ? t("Pins ON") : t("Pins");
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
      // Persist to settings so it survives reboots
      ctx.actions.settingsSet({ overview_persistent_pins: ctx.state._overviewPersistentPins });
    });
    ctrlRow.appendChild(ovPersistentBtn);

    const ovWallsBtn = document.createElement("button");
    ovWallsBtn.className = "btn inline";
    const _wallStyle = (on) => `padding:1px 6px;font-size:11px;${on ? "background:#1a1a2e;border-color:#6366f1;color:#a5b4fc;font-weight:700" : "color:#94a3b8"}`;
    ovWallsBtn.style.cssText = _wallStyle(ctx.state._overviewShowWalls);
    ovWallsBtn.textContent = ctx.state._overviewShowWalls ? t("Walls ON") : t("Walls");
    ovWallsBtn.addEventListener("click", ()=>{
      ctx.state._overviewShowWalls = !ctx.state._overviewShowWalls;
      ovWallsBtn.style.cssText = _wallStyle(ctx.state._overviewShowWalls);
      ovWallsBtn.textContent = ctx.state._overviewShowWalls ? t("Walls ON") : t("Walls");
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
      ctx.actions.settingsSet({ overview_show_walls: ctx.state._overviewShowWalls });
    });
    ctrlRow.appendChild(ovWallsBtn);

    // Fading movement trail — off by default (2026-09-06): "the
    // tracking line" reads as clutter until asked for.
    const ovTrailsBtn = document.createElement("button");
    ovTrailsBtn.className = "btn inline";
    const _trailStyle = (on) => `padding:1px 6px;font-size:11px;${on ? "background:#422006;border-color:#fbbf24;color:#fde68a;font-weight:700" : "color:#94a3b8"}`;
    ovTrailsBtn.style.cssText = _trailStyle(ctx.state._overviewShowTrails);
    ovTrailsBtn.textContent = ctx.state._overviewShowTrails ? t("Trails ON") : t("Trails");
    ovTrailsBtn.addEventListener("click", ()=>{
      ctx.state._overviewShowTrails = !ctx.state._overviewShowTrails;
      ovTrailsBtn.style.cssText = _trailStyle(ctx.state._overviewShowTrails);
      ovTrailsBtn.textContent = ctx.state._overviewShowTrails ? t("Trails ON") : t("Trails");
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
      ctx.actions.settingsSet({ overview_show_trails: ctx.state._overviewShowTrails });
    });
    ctrlRow.appendChild(ovTrailsBtn);

    // ── Radio Map + Distortion toggles (mutually exclusive) ────────────────
    const _heatStyle = (on) => `padding:1px 6px;font-size:11px;${on ? "background:#2d1b4e;border-color:#a855f7;color:#d8b4fe;font-weight:700" : "color:#94a3b8"}`;
    const _distStyle = (on) => `padding:1px 6px;font-size:11px;${on ? "background:#431407;border-color:#f97316;color:#fdba74;font-weight:700" : "color:#94a3b8"}`;
    let _ovHeatBtn = null, _ovDistBtn = null;
    let _isoOverlayCtrl = null; // slider bar — toggled by _syncOverlayBtns
    let _heatLegendRefresh = null; // dBm legend in that bar — set once it exists

    const _syncOverlayBtns = () => {
      if (_ovHeatBtn) {
        _ovHeatBtn.style.cssText = _heatStyle(ctx.state._overviewShowHeatmap);
        _ovHeatBtn.textContent = ctx.state._overviewShowHeatmap ? t("Heat ON") : t("Heat");
      }
      if (_ovDistBtn) {
        _ovDistBtn.style.cssText = _distStyle(ctx.state._overviewShowDistortion);
        _ovDistBtn.textContent = ctx.state._overviewShowDistortion ? t("Warp ON") : t("Warp");
      }
      // Show/hide the slider control bar based on active overlay
      if (_isoOverlayCtrl) {
        const show = ctx.state._overviewShowHeatmap || ctx.state._overviewShowDistortion;
        _isoOverlayCtrl.style.display = show ? "flex" : "none";
      }
      // _heatLegendRefresh is NOT called here — buildIsoSVG (and the
      // setHatchRange call inside it) has not run yet at this point;
      // _rebuildIso's own doBuild calls it once the new scale actually
      // exists. Calling it here would show the PREVIOUS build's dBm range.
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
    };

    if (_isoRadioMapOn) {
      _ovHeatBtn = document.createElement("button");
      _ovHeatBtn.className = "btn inline";
      _ovHeatBtn.style.cssText = _heatStyle(ctx.state._overviewShowHeatmap);
      _ovHeatBtn.textContent = ctx.state._overviewShowHeatmap ? t("Heat ON") : t("Heat");
      _ovHeatBtn.addEventListener("click", () => {
        ctx.state._overviewShowHeatmap = !ctx.state._overviewShowHeatmap;
        if (ctx.state._overviewShowHeatmap) ctx.state._overviewShowDistortion = false; // mutual exclusion
        _syncOverlayBtns();
      });
      ctrlRow.appendChild(_ovHeatBtn);
    }

    const _isoDistortionOn = !!(ctx.state.settings && ctx.state.settings.distortion_map_enabled);
    if (_isoDistortionOn) {
      _ovDistBtn = document.createElement("button");
      _ovDistBtn.className = "btn inline";
      _ovDistBtn.style.cssText = _distStyle(ctx.state._overviewShowDistortion);
      _ovDistBtn.textContent = "\u2192 " + (ctx.state._overviewShowDistortion ? t("Signal distortion ON") : t("Signal distortion"));
      _ovDistBtn.addEventListener("click", () => {
        ctx.state._overviewShowDistortion = !ctx.state._overviewShowDistortion;
        if (ctx.state._overviewShowDistortion) ctx.state._overviewShowHeatmap = false; // mutual exclusion
        _syncOverlayBtns();
      });
      ctrlRow.appendChild(_ovDistBtn);
    }
    { const h = helpBtn("overview_3d_controls"); if (h && h.classList) h.classList.add("ov-wall-hide"); ctrlRow.appendChild(h); }

    outer.appendChild(ctrlRow);

    // ── Overlay controls: Gain, Contrast, Distortion Intensity, Save ──────
    // Shared bar for both heatmap and distortion — visible when either is active
    if (_isoRadioMapOn || _isoDistortionOn) {
      _isoOverlayCtrl = document.createElement("div");
      const isoOverlayCtrl = _isoOverlayCtrl;
      isoOverlayCtrl.classList.add("ov-wall-hide");   // the heatmap's gain and contrast: setting up, not on a wall
      isoOverlayCtrl.style.cssText = (ctx.state._overviewShowHeatmap || ctx.state._overviewShowDistortion)
        ? "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;padding:6px 10px;background:#0a1a12;border:1px solid #1a4228;border-radius:8px"
        : "display:none";

      const _mkSlider = (label, min, max, value, color, width) => {
        const lbl = document.createElement("span");
        lbl.style.cssText = `font-size:10px;color:${color};min-width:${width}px`;
        lbl.textContent = label;
        const sl = document.createElement("input");
        sl.type = "range"; sl.min = String(min); sl.max = String(max); sl.step = "1";
        sl.value = String(value);
        sl.style.cssText = `width:80px;accent-color:${color}`;
        return { lbl, sl };
      };

      const g = _mkSlider(t("Gain: {v}", { v: ctx.state._heatGain ?? ctx.state.settings?.heatmap_gain ?? 0 }), -20, 20, ctx.state._heatGain ?? ctx.state.settings?.heatmap_gain ?? 0, "#d8b4fe", 50);
      const c = _mkSlider(t("Contrast: {v}", { v: ctx.state._heatContrast ?? ctx.state.settings?.heatmap_contrast ?? 0 }), -15, 15, ctx.state._heatContrast ?? ctx.state.settings?.heatmap_contrast ?? 0, "#d8b4fe", 65);
      const d = _mkSlider(t("Warp: {v}%", { v: ctx.state._distIntensity ?? ctx.state.settings?.distortion_intensity ?? 50 }), 0, 100, ctx.state._distIntensity ?? ctx.state.settings?.distortion_intensity ?? 50, "#fdba74", 55);
      const src = _mkSlider(t("Source: {v}%", { v: ctx.state._heatSource ?? ctx.state.settings?.heatmap_source ?? 0 }), 0, 100, ctx.state._heatSource ?? ctx.state.settings?.heatmap_source ?? 0, "#5eead4", 60);

      const iSaveBtn = document.createElement("button");
      iSaveBtn.className = "btn inline";
      iSaveBtn.style.cssText = "font-size:10px;padding:2px 8px;color:#52b788;border-color:#2d6a4f";
      iSaveBtn.textContent = t("Save");
      iSaveBtn.addEventListener("click", async () => {
        try {
          await ctx.actions.settingsSet({
            heatmap_gain: parseInt(g.sl.value, 10),
            heatmap_contrast: parseInt(c.sl.value, 10),
            distortion_intensity: parseInt(d.sl.value, 10),
            heatmap_source: parseInt(src.sl.value, 10),
          });
          ctx.toast(t("Overlay settings saved"));
        } catch(e) { ctx.toast(t("Failed to save"), true); }
      });

      // Loading progress bar for overlay rendering
      const progressBar = document.createElement("div");
      progressBar.style.cssText = "width:60px;height:4px;background:#1a2e1e;border-radius:2px;overflow:hidden;flex-shrink:0";
      const progressFill = document.createElement("div");
      progressFill.style.cssText = "width:0;height:100%;background:#52b788;border-radius:2px;transition:width 0.3s";
      progressBar.appendChild(progressFill);

      const statusLbl = document.createElement("span");
      statusLbl.style.cssText = "font-size:10px;color:#64748b;min-width:40px";
      statusLbl.textContent = "";

      const _showProgress = (pct, text) => {
        progressFill.style.width = pct + "%";
        statusLbl.textContent = text || "";
      };

      // Fetch adaptive fingerprints once for the source blend
      if (!ctx.state._adaptiveFpLoaded) {
        ctx.state._adaptiveFpLoaded = true;
        _showProgress(20, t("Loading..."));
        ctx.actions.callWS({ type: "padspan_ha/adaptive_fingerprints_get" }).then(res => {
          if (res?.fingerprints) {
            ctx.state._adaptiveFps = res.fingerprints;
            ctx.state._adaptiveObs = res.total_observations || 0;
            const rooms = Object.keys(res.fingerprints).length;
            _showProgress(100, t("{obs} obs, {rooms} rooms", { obs: res.total_observations, rooms }));
          } else {
            _showProgress(100, t("No data"));
          }
        }).catch(() => { _showProgress(100, t("Error")); });
      } else if (ctx.state._adaptiveObs) {
        const rooms = Object.keys(ctx.state._adaptiveFps || {}).length;
        statusLbl.textContent = t("{obs} obs, {rooms} rooms", { obs: ctx.state._adaptiveObs, rooms });
        progressFill.style.width = "100%";
      }

      // Debounced update — prevents rebuilding SVG on every slider pixel move
      let _overlayTimer = null;
      const _isoOverlayUpdate = () => {
        const gv = parseInt(g.sl.value, 10), cv = parseInt(c.sl.value, 10), dv = parseInt(d.sl.value, 10), sv = parseInt(src.sl.value, 10);
        g.lbl.textContent = t("Gain: {v}", { v: `${gv > 0 ? "+" : ""}${gv}` });
        c.lbl.textContent = t("Contrast: {v}", { v: `${cv > 0 ? "+" : ""}${cv}` });
        d.lbl.textContent = t("Warp: {v}%", { v: dv });
        src.lbl.textContent = sv === 0 ? t("Source: Model") : sv >= 100 ? t("Source: Historical") : t("Source: {v}% hist", { v: sv });
        ctx.state._heatGain = gv;
        ctx.state._heatContrast = cv;
        ctx.state._distIntensity = dv;
        ctx.state._heatSource = sv;
        // The builder configures the overlay module from this state on
        // every rebuild, so the sliders only need to record their values.
        // Debounce: wait 150ms after last slider move before rebuilding SVG
        _showProgress(30, t("Rendering..."));
        if (_overlayTimer) clearTimeout(_overlayTimer);
        _overlayTimer = setTimeout(() => {
          // _rebuildIso's own doBuild calls _heatLegendRefresh once the new
          // scale exists — see the comment on that call.
          _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
          _showProgress(100, sv > 0 && ctx.state._adaptiveObs ? t("{obs} obs", { obs: ctx.state._adaptiveObs }) : t("Ready"));
        }, 150);
      };
      g.sl.addEventListener("input", _isoOverlayUpdate);
      c.sl.addEventListener("input", _isoOverlayUpdate);
      d.sl.addEventListener("input", _isoOverlayUpdate);
      src.sl.addEventListener("input", _isoOverlayUpdate);

      // The coverage legend: the ramp as a bar, its two ends labelled with the
      // dBm they stand for on the CURRENT scale (gain/contrast move them).
      // Heat only — the warp overlay draws lines, not a fill.
      const legendWrap = document.createElement("span");
      legendWrap.style.cssText = "display:none;align-items:center;gap:5px;margin-left:4px";
      const legendLo = document.createElement("span");
      legendLo.style.cssText = "font-size:10px;color:#94a3b8;font-variant-numeric:tabular-nums";
      const legendBar = document.createElement("span");
      legendBar.style.cssText = "display:inline-block;width:96px;height:8px;border-radius:4px;border:1px solid #1a4228";
      const legendHi = document.createElement("span");
      legendHi.style.cssText = legendLo.style.cssText;
      legendWrap.append(legendLo, legendBar, legendHi);
      _heatLegendRefresh = () => {
        const M = _isoRadioMapMod;
        // Same gate as _heatOn (buildIsoSVG) — otherwise the legend can keep
        // showing (with a stale scale) after radio_map_enabled is turned off
        // while Heat's own toggle state is still true from before.
        const on = _isoRadioMapOn && !!ctx.state._overviewShowHeatmap && M && typeof M.heatScale === "function";
        legendWrap.style.display = on ? "inline-flex" : "none";
        if (!on) return;
        const sc = M.heatScale();
        legendBar.style.background = M.heatRampCSS();
        legendLo.textContent = `${Math.round(sc.worst)} dBm`;
        legendHi.textContent = `${Math.round(sc.best)} dBm`;
      };

      isoOverlayCtrl.append(g.lbl, g.sl, c.lbl, c.sl, d.lbl, d.sl, src.lbl, src.sl, legendWrap, progressBar, statusLbl, iSaveBtn);
      outer.appendChild(isoOverlayCtrl);
    }

    outer.appendChild(isoWrap);
    outer.appendChild(roomListPanel);

    // Deferred initial build: outer is now fully constructed with all elements.
    // When the browser appends it to the DOM, the rAF fires and builds the SVG
    // with the progress bar visible.
    requestAnimationFrame(() => {
      _rebuildIso(_getFocusZ(ctx.state._overviewIsoFocusIdx));
    });

    return outer;
  }
  // ---------- Room + radio grid (auto-generated from live HA data) ----------
  // The last-resort fallback view: reached when renderIsoFloorStack finds
  // no fabric (no rooms drawn in Mapping → Rooms yet) AND no legacy
  // per-photo floor plan either. Built purely from HA's own area/floor
  // registry plus whatever roomTagMap already knows, so an install can see
  // ITS radios and objects grouped by area before ever touching Mapping —
  // the whole point being that Overview has something meaningful to show
  // from day one, not a blank card telling the user to go map their house
  // first.
  function renderRoomGrid(){
    const haAreas  = (ctx.state.model && Array.isArray(ctx.state.model.areas))  ? ctx.state.model.areas  : [];
    const haFloors = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];

    const allRadios  = (liveSnap && liveSnap.ble && Array.isArray(liveSnap.ble.radios)) ? liveSnap.ble.radios : [];
    const _rgIsScanner = ctx.helpers.isScanner;
    const _rgRaw = ((liveSnap && liveSnap.objects && Array.isArray(liveSnap.objects.list)) ? liveSnap.objects.list : [])
      .filter(o => !_rgIsScanner(o));
    // Dedup entity rows + filter stale history for room grid
    const _rgAddrSet = new Set();
    for (const o of _rgRaw) {
      if (o.kind !== "ble" && o.kind !== "private_ble" && o.kind !== "ibeacon") continue;
      if (o.address) _rgAddrSet.add(String(o.address).toUpperCase());
      if (Array.isArray(o.all_addresses)) for (const a of o.all_addresses) _rgAddrSet.add(String(a).toUpperCase());
    }
    const _rgLinkedSet = new Set(_rgRaw.flatMap(o => Array.isArray(o.linked_entities) ? o.linked_entities : []));
    const _rgAwayS = ctx.helpers.awayTimeoutS(ctx.state.settings);
    const allObjects = _rgRaw.filter(o => {
      if (o.kind === "entity" && (
        (o.address && _rgAddrSet.has(String(o.address).toUpperCase())) ||
        (o.entity_id && _rgLinkedSet.has(o.entity_id))
      )) return false;
      // Skip objects from deep history (>2x away timeout) for room grid dots
      const age = typeof o.age_s === "number" ? o.age_s : 0;
      if (o.kind !== "entity" && age > Math.max(_rgAwayS * 2, 3600)) return false;
      return true;
    });

    // Build room list from HA areas + roomTagMap (union)
    const roomSet = new Set(haAreas.map(a => a.name));
    for(const r of Object.keys(roomTagMap)) roomSet.add(r);
    const rooms = Array.from(roomSet).sort();

    if(!rooms.length && !allRadios.length) return null;

    // Group radios + objects by room
    const radiosByRoom = {}, objByRoom = {};
    for(const r of allRadios){
      const a = r.area_name || ""; if(a){ (radiosByRoom[a] = radiosByRoom[a]||[]).push(r); }
    }
    for(const o of allObjects){
      const r = o.room || ""; if(r){ (objByRoom[r] = objByRoom[r]||[]).push(o); }
    }
    const unassignedRadios = allRadios.filter(r => !r.area_name);

    // Layout constants — 2 columns, large boxes
    const COLS = 2, BW = 380, BH = 170, GAP = 16, PX = 14, PY = 14;
    const rows = Math.ceil(rooms.length / COLS);
    const svgW  = COLS * (BW + GAP) - GAP + PX * 2;
    const svgH  = rows * (BH + GAP) - GAP + PY * 2;
    const extraH = unassignedRadios.length ? BH * 0.6 + GAP : 0;
    const PALETTE = ["#52b788","#4caf50","#43a047","#388e3c","#66bb6a","#81c784","#a5d6a7","#2e7d32"];

    const _esc = s => String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");

    let s = `<svg viewBox="0 0 ${svgW} ${svgH + extraH}" xmlns="http://www.w3.org/2000/svg" width="100%" style="display:block;font-family:system-ui,sans-serif">`;
    s += `<rect width="${svgW}" height="${svgH + extraH}" fill="#071008" rx="8"/>`;

    rooms.forEach((room, idx) => {
      const col = idx % COLS;
      const row = Math.floor(idx / COLS);
      const x = PX + col * (BW + GAP);
      const y = PY + row * (BH + GAP);
      const color = PALETTE[idx % PALETTE.length];

      // Box
      s += `<rect x="${x}" y="${y}" width="${BW}" height="${BH}" fill="${color}10" stroke="${color}" stroke-width="1.5" rx="10"/>`;

      // Room name
      s += `<text x="${x + BW/2}" y="${y + 22}" text-anchor="middle" fill="${color}" font-size="16" font-weight="700">${_esc(room)}</text>`;

      // Floor label from HA
      const haArea = haAreas.find(a => a.name === room);
      const haFloor = haFloors.find(f => f.id === (haArea?.floor_id||""));
      if(haFloor){
        s += `<text x="${x + BW/2}" y="${y + 37}" text-anchor="middle" fill="${color}88" font-size="11">${_esc(haFloor.name)}</text>`;
      }

      // Radios (antenna rings) — spread across the box width
      const roomRadios = radiosByRoom[room] || [];
      roomRadios.slice(0,5).forEach((r, ri) => {
        const rx = x + 22 + ri * 52, ry = y + 105;
        const sid = _sid(r.source || "");
        const rName = (r.display_name || r.name || r.source || "radio").substring(0, 12);
        s += `<circle cx="${rx}" cy="${ry}" r="14" fill="none" stroke="#52b788" stroke-width="0.7" opacity="0.2"/>`;
        s += `<circle cx="${rx}" cy="${ry}" r="8"  fill="none" stroke="#52b788" stroke-width="1"   opacity="0.5"/>`;
        s += `<circle cx="${rx}" cy="${ry}" r="4"  fill="#52b788"/>`;
        s += `<text x="${rx}" y="${ry - 18}" text-anchor="middle" fill="#52b788" font-size="9" font-weight="600">${sid ? _esc(sid)+" " : ""}${_esc(rName)}</text>`;
        const lbl = (r.display_name || r.name || r.source || "").substring(0, 9);
        s += `<text x="${rx}" y="${ry + 20}" text-anchor="middle" fill="#52b788" font-size="8" opacity="0.7">${_esc(lbl)}</text>`;
      });

      // Objects (dots on the right side)
      const roomObjs = objByRoom[room] || [];
      roomObjs.slice(0,6).forEach((o, oi) => {
        const ox = x + BW - 16 - oi * 28, oy = y + 100;
        const oc = o.identified ? "#5eead4" : "#f59e0b";
        s += `<circle cx="${ox}" cy="${oy}" r="7" fill="${oc}" opacity="0.9"/>`;
        // Guest tag: an amber ring and the guest's name; tag label in the hover.
        if(_guestName(o)) s += `<circle cx="${ox}" cy="${oy}" r="10" fill="none" stroke="#fbbf24" stroke-width="1.5"><title>${_esc(t("{name} (Guest)", { name: _guestName(o) }))} · ${_esc(t("Tag: {name}", { name: o.user_label || o.private_ble_name || o.name || "?" }))}</title></circle>`;
        const lbl = (_guestName(o) || deviceName(o, "?")).substring(0, 6);
        s += `<text x="${ox}" y="${oy + 18}" text-anchor="middle" fill="${oc}" font-size="9">${_esc(lbl)}</text>`;
      });

      // Bottom summary
      const rc = roomRadios.length, oc = roomObjs.length;
      const sumTxt = [rc ? tn(rc, "{n} radio", "{n} radios") : "", oc ? tn(oc, "{n} obj", "{n} objs") : ""].filter(Boolean).join(" · ") || t("no devices");
      s += `<text x="${x + BW - 8}" y="${y + BH - 7}" text-anchor="end" fill="${color}77" font-size="10">${_esc(sumTxt)}</text>`;
    });

    // Unassigned radios row
    if(unassignedRadios.length){
      const uy = svgH + GAP;
      s += `<text x="${PX}" y="${uy + 14}" fill="#94a3b8" font-size="12" font-weight="600">${_esc(t("Radios not yet assigned to an HA area"))}</text>`;
      unassignedRadios.slice(0,6).forEach((r, ri) => {
        const rx = PX + 20 + ri * 140, ry = uy + 42;
        const rName = (r.display_name || r.name || r.source || t("Unknown")).substring(0, 16);
        s += `<circle cx="${rx}" cy="${ry}" r="8" fill="none" stroke="#52b788" stroke-width="0.8" opacity="0.3"/>`;
        s += `<circle cx="${rx}" cy="${ry}" r="5" fill="none" stroke="#52b788" stroke-width="1"   opacity="0.6"/>`;
        s += `<circle cx="${rx}" cy="${ry}" r="3" fill="#52b78888"/>`;
        s += `<text x="${rx + 14}" y="${ry - 2}" fill="#52b788" font-size="10" font-weight="600">${_esc(rName)}</text>`;
        s += `<text x="${rx + 14}" y="${ry + 12}" fill="#94a3b8" font-size="9">${_esc(r.display_name || r.name || r.source || t("Unknown"))}</text>`;
      });
    }

    s += `</svg>`;
    const wrap = document.createElement("div");
    wrap.style.cssText = "margin-bottom:16px";
    wrap.innerHTML = s;
    return wrap;
  }

  // ---------- Floor plan SVG ----------
  // Legacy fallback, sitting between the fabric-driven 3D stack and the
  // registry-only room grid: renders `liveSnap.floor_plan`, a single flat
  // per-photo layout the server can still hand back for an install that
  // has a floor plan but no room_geometry_m fabric yet. Only reached from
  // renderIsoFloorStack's own no-fabric branch, and only if the server
  // actually sent one — otherwise renderRoomGrid is the fallback instead.
  function renderFloorPlan(fp){
    if(!fp) return null;
    const vw = fp.vw || 800;
    const vh = fp.vh || 440;
    let s = `<svg viewBox="0 0 ${vw} ${vh}" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;border-radius:8px;background:#091209;display:block">`;

    // Rooms
    for(const r of (fp.rooms||[])){
      s += `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" fill="${r.color}18" stroke="${r.color}" stroke-width="1.5" rx="3"/>`;
      const tx = r.x + r.w/2, ty = r.y + 16;
      s += `<text x="${tx}" y="${ty}" text-anchor="middle" fill="${r.color}" font-size="12" font-family="system-ui,sans-serif" font-weight="600">${esc(r.name)}</text>`;
    }

    // Radio markers (concentric rings = scanning BT proxy)
    for(const radio of (fp.radios||[])){
      const {x,y} = radio;
      const rxName = (radio.name || radio.id || "radio").substring(0, 16);
      s += `<circle cx="${x}" cy="${y}" r="22" fill="none" stroke="#52b788" stroke-width="0.8" opacity="0.2"/>`;
      s += `<circle cx="${x}" cy="${y}" r="14" fill="none" stroke="#52b788" stroke-width="1" opacity="0.4"/>`;
      s += `<circle cx="${x}" cy="${y}" r="8"  fill="none" stroke="#52b788" stroke-width="1.5" opacity="0.7"/>`;
      s += `<circle cx="${x}" cy="${y}" r="4"  fill="#52b788" opacity="1"/>`;
      s += `<text x="${x}" y="${y-26}" text-anchor="middle" fill="#52b788" font-size="10" font-weight="600">${esc(rxName)}</text>`;
      s += `<text x="${x}" y="${y+30}" text-anchor="middle" fill="#94a3b8" font-size="9" font-family="system-ui,sans-serif">${esc(radio.name)}</text>`;
    }

    // Objects (phones, keys, trackers)
    for(const obj of (fp.objects||[])){
      const {x,y,color,name} = obj;
      s += `<circle cx="${x}" cy="${y}" r="7" fill="${color}" opacity="0.95"/>`;
      s += `<text x="${x}" y="${y-11}" text-anchor="middle" fill="${color}" font-size="9" font-family="system-ui,sans-serif">${esc(name)}</text>`;
    }

    s += `</svg>`;
    const wrap = document.createElement("div");
    wrap.style.cssText = "margin-bottom:16px";
    wrap.innerHTML = s;
    if(fp.name){
      const lbl = document.createElement("div");
      lbl.style.cssText = "color:#94a3b8;font-size:11px;margin-top:4px;text-align:center";
      lbl.textContent = fp.name;
      wrap.appendChild(lbl);
    }
    return wrap;
  }

  // Always try iso floor stack first; falls back to sample floor plan or room grid if no maps
  const mapEl = renderIsoFloorStack();
  if (mapEl) mapEl.setAttribute("data-padspan-map", "true");
  // A map that does not update in place (the Flat map, the room grid, the
  // sample floor plan): the poll draws THAT element again from the newest
  // snapshot, every 20 s at most (panel.js _overviewPolled), and swaps it in.
  // Nothing else on the Overview is drawn again, so no card reloads, closes
  // or loses what is typed in it. It was never drawn again at all, so
  // nothing new showed on it until a click or a reload.
  if (mapEl && typeof mapEl._padspanPoll !== "function") {
    let shown = mapEl, drawnAt = Date.now();
    // Returns how many markers the new drawing put somewhere new (liveMovedWord).
    const redraw = (quietMs = Infinity) => {
      // Not within 3 s of a press or a drag (quietMs: panel.js _overviewPolled;
      // Pure Live passes none).
      if (quietMs < 3000 || !shown.parentNode || shown.isConnected === false || Date.now() - drawnAt < 20000) return 0;
      // Not while a control on it that holds what is slid or typed has the
      // focus (a slider let go, a box typed in), as long as it was used in the
      // last 2 minutes: a browser leaves the focus on what was tapped, and a
      // wall screen tapped once must not stop showing new devices for good.
      // Only those: the Flat map's own pan and zoom box takes the focus too
      // (pan_zoom.js, for its keys; and a device's card gives it back there
      // when it closes), and holding off for it left the map standing still
      // for two minutes after every tap or drag. The panel is in a shadow root,
      // so its own activeElement, not the document's.
      const rootNode = typeof shown.getRootNode === "function" ? shown.getRootNode() : null;
      const focused = (rootNode && rootNode.activeElement) || (typeof document !== "undefined" ? document.activeElement : null);
      const holdsInput = !!(focused && typeof focused.matches === "function" && focused.matches("input,select,textarea"));
      if (quietMs < 120000 && holdsInput && typeof shown.contains === "function" && shown.contains(focused)) return 0;
      drawnAt = Date.now();
      liveSnap = ctx.state.live?.snapshot || null;
      radios = (liveSnap && liveSnap.ble && Array.isArray(liveSnap.ble.radios)) ? liveSnap.ble.radios : [];
      const next = renderIsoFloorStack();
      if (!next) return 0;
      next.setAttribute("data-padspan-map", "true");
      // The new map takes this updater with it, unless it is the tilted map,
      // drawn now that rooms are (it carries its own, which moves its dots).
      const same = typeof next._padspanPoll !== "function";
      if (same) {
        next._padspanPoll = redraw;
        next.setAttribute("data-padspan-poll", _ovForm);
      }
      const moved = same ? spotsMoved(drawnSpots(shown), drawnSpots(next)) : 0;
      shown.parentNode.replaceChild(next, shown);
      shown = next;
      return moved;
    };
    mapEl._padspanPoll = redraw;
    mapEl.setAttribute("data-padspan-poll", _ovForm);
  }
  if (mapEl && !liveLoading) _ovShown(ctx, isBasic ? [_ovForm, "basic"] : [_ovForm]);
  if (opts && opts.mapOnly) return mapEl;

  // ── SUSPENDED banner builder (used by both basic + advanced sections) ──
  const _buildSuspendBanner = () => {
    if (liveSnap?.suspended !== true) return null;
    const _remS = liveSnap.suspend_remaining_s ?? 0;
    const _mm = Math.floor(_remS / 60);
    const _ss = _remS % 60;
    const _countdown = _remS > 0 ? t("Raw radio only · {time} remaining", { time: `${_mm}:${String(_ss).padStart(2,"0")}` }) : t("Raw radio only · ending soon");

    if (!document.getElementById("padspan-suspend-flash-style")) {
      const _sty = document.createElement("style");
      _sty.id = "padspan-suspend-flash-style";
      _sty.textContent = [
        `@keyframes padspan-suspend-pulse { 0%,100%{box-shadow:0 0 8px rgba(251,191,36,.3)} 50%{box-shadow:0 0 18px rgba(251,191,36,.7)} }`,
        `@keyframes padspan-suspend-dot { 0%,100%{opacity:1} 50%{opacity:0.3} }`,
      ].join("\n");
      document.head.appendChild(_sty);
    }

    const cancelBtn = el("button",{style:
      "background:#991b1b;color:#fecaca;border:1px solid #b91c1c;border-radius:4px;" +
      "padding:3px 12px;font-size:11px;font-weight:600;cursor:pointer;margin-left:12px"
    }, t("Resume Normal"));
    cancelBtn.addEventListener("click", async () => {
      cancelBtn.disabled = true; cancelBtn.textContent = t("Resuming...");
      try {
        const r = await ctx.actions.wsCall("padspan_ha/unsuspend_databases");
        if (r && r.ok === false) { ctx.toast(t("Not resumed: {why}", { why: r.error || t("try again in a moment") }), true); }
        else ctx.toast(t("Normal pipeline resumed"));
      } catch(e) { ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
      finally {
        // Left disabled after a failure, the only way back was a reload.
        cancelBtn.disabled = false; cancelBtn.textContent = t("Resume Normal");
      }
    });

    return el("div",{style:
      "display:flex;align-items:center;justify-content:center;gap:10px;" +
      "padding:8px 16px;margin-bottom:10px;border-radius:8px;" +
      "background:linear-gradient(135deg,#78350f,#92400e);" +
      "border:1px solid #b45309;" +
      "animation:padspan-suspend-pulse 2s ease-in-out infinite"
    },[
      el("span",{style:"font-size:16px;animation:padspan-suspend-dot 1s ease-in-out infinite"}, "\u26a0"),
      el("span",{style:"color:#fbbf24;font-weight:700;font-size:13px;letter-spacing:0.3px"},
        t("DATABASES SUSPENDED")),
      el("span",{"data-suspend-countdown":"1",style:"color:#fde68a;font-size:12px;font-weight:400"},
        _countdown),
      cancelBtn,
    ]);
  };

  // ── Positioning Diagnostics panel ────────────────────────────────────
  const _buildDiagPanel = () => {
    const wrap = el("div",{class:"card",style:"border-color:#2d4a38"});
    const hdr = el("div",{style:"display:flex;align-items:center;gap:8px;cursor:pointer"});
    const arrow = el("span",{style:"font-size:11px;color:#52b788;transition:transform .2s"},"\u25B6");
    hdr.appendChild(arrow);
    hdr.appendChild(el("span",{style:"font-weight:700;font-size:13px;color:#52b788"},t("Positioning Diagnostics")));
    hdr.appendChild(el("span",{class:"muted",style:"font-size:11px;flex:1"},t("Tap to load")));
    wrap.appendChild(hdr);
    const body = el("div",{style:"display:none;margin-top:8px"});
    wrap.appendChild(body);
    hdr.addEventListener("click", async () => {
      const open = body.style.display !== "none";
      if (open) { body.style.display = "none"; arrow.style.transform = ""; return; }
      body.style.display = "block"; arrow.style.transform = "rotate(90deg)";
      body.textContent = t("Loading...");
      try {
        const res = await ctx.actions.wsCall("padspan_ha/positioning_diag");
        const devices = res.devices || [];
        if (!devices.length) { body.textContent = t("No labelled devices found."); return; }
        body.textContent = "";
        const pre = el("pre",{style:"font-size:11px;color:#e2e8f0;background:#071008;padding:10px;border-radius:6px;overflow-x:auto;white-space:pre-wrap;max-height:400px;overflow-y:auto;user-select:all;cursor:text"});
        const lines = [];
        // System health summary
        const st = res.stats || {};
        const seed = res.ble_seed || {};
        const ag = res.all_room_geometry || {};
        const agKeys = Object.keys(ag);
        lines.push(`=== PadSpan Positioning Diagnostics ===`);
        lines.push(`BLE: ${seed.method||"?"} | ${seed.scanner_count||0} scanners | ${st.active||0} active devices of ${st.total||0}`);
        lines.push(`Scanner positions: ${res.scanner_positions||0} | Room polygons: ${agKeys.length} | Spatial OK: ${st.spatial_ok||0} | OUTSIDE_ALL: ${st.outside_all||0}`);
        if (seed.error) lines.push(`BLE ERROR: ${seed.error}`);
        lines.push("");
        // Per device: decision chain
        for (const d of devices) {
          const conf = d.confirmed || "---";
          const cand = d.candidate || "---";
          const sp = d.spatial_room || "";
          // Flag: does spatial disagree with confirmed?
          const flag = (sp && conf !== "---" && sp !== conf) ? " \u26A0" : (sp && sp === conf) ? " \u2713" : "";
          lines.push(`[${d.label}] ${d.kind}${flag}`);
          // Line 2: decision chain
          const src = d.cand_source || "?";
          lines.push(`  confirmed: ${conf} | candidate: ${cand} (${src}) | spatial: ${sp || "none"}`);
          // Line 3: spatial detail if computed
          if (d.spatial_xy) {
            lines.push(`  position: ${d.spatial_xy}`);
          }
          // Line 4: top scanners
          // No rssi for a non-admin with Enhanced security on: the room and floor alone.
          const top = (d.scanners || []).map(s => s.rssi != null ? `${s.room}=${s.rssi}[${s.floor}]` : `${s.room}[${s.floor}]`).join(", ");
          lines.push(`  scanners(${d.ema_count}/${d.ema_with_pos}pos): ${top}`);
          // Line 5: vote window
          if (d.votes && d.votes.length) {
            // Abbreviate room names for compactness
            const abbr = (r) => {
              if (!r) return "?";
              const words = r.split(/[\s']+/);
              return words.length > 1 ? words.map(w => w[0]).join("").toUpperCase() : r.slice(0, 8);
            };
            const voteStr = d.votes.map(abbr).join(" ");
            const counts = {};
            d.votes.forEach(v => { counts[v] = (counts[v]||0) + 1; });
            const topVote = Object.entries(counts).sort((a,b) => b[1]-a[1])[0];
            lines.push(`  votes: [${voteStr}] ${topVote ? topVote[0]+"="+topVote[1]+"/"+d.votes.length : ""}`);
          }
          // Line 6: RSSI scores if available
          if (d.rssi_top3 && d.rssi_top3.length) {
            lines.push(`  rssi_scores: ${d.rssi_top3.map(([r,s]) => `${r}=${s}`).join(", ")}`);
          }
          lines.push("");
        }
        pre.textContent = lines.join("\n");
        body.appendChild(pre);
        const copyBtn = el("button",{class:"btn",style:"margin-top:6px;font-size:11px;padding:4px 10px"},t("Copy to Clipboard"));
        copyBtn.addEventListener("click", () => {
          const text = pre.textContent;
          // Use textarea + execCommand as primary (works in HA shadow DOM)
          const ta = document.createElement("textarea");
          ta.value = text;
          ta.style.cssText = "position:fixed;left:-9999px;top:-9999px";
          document.body.appendChild(ta);
          ta.select();
          try { document.execCommand("copy"); ctx.toast(t("Copied")); }
          catch(e) {
            // Fallback: try clipboard API
            navigator.clipboard.writeText(text).then(() => ctx.toast(t("Copied"))).catch(() => ctx.toast(t("Copy failed — select text manually"), true));
          }
          document.body.removeChild(ta);
        });
        body.appendChild(copyBtn);
        // data loaded
      } catch(e) { body.textContent = t("Error: {why}", { why: ctx.helpers.errorText(e) }); }
    });
    return wrap;
  };

  // ---------- Basic mode layout ----------
  if(isBasic){   // never on a wall (ovWall: one layout)
    const summary = el("div",{class:"basic-summary"},[
      el("div",{style:"text-align:center"},[
        el("div",{class:"basic-summary-num"}, liveLoading ? "--" : String(roomsCount)),
        el("div",{class:"basic-summary-lbl"}, t("Rooms")),
      ]),
      el("div",{style:"text-align:center"},[
        el("div",{class:"basic-summary-num"}, liveLoading ? "--" : String(objectsTotal)),
        el("div",{class:"basic-summary-lbl"}, t("Objects")),
      ]),
      el("div",{style:"text-align:center"},[
        el("div",{class:"basic-summary-num"}, liveLoading ? "--" : String(radiosCount)),
        el("div",{class:"basic-summary-lbl"}, t("Receivers")),
      ]),
      (() => {
        const cs = liveSnap?.calibration_status;
        if (!cs) return null;
        const total = cs.total_points || 0;
        const empty = cs.empty_points || 0;
        const usable = total - empty;
        const color = !usable ? "#f87171" : usable >= (cs.knn_min_required||5) ? "#52b788" : "#f59e0b";
        const algoName = cs.positioning_algorithm === "rf" ? t("Learned model") : t("Calibration match");
        const knnLabel = cs.store_initialized === false ? t("Store not loaded") :
          !cs.knn_active ? t("Need {n} more", { n: (cs.knn_min_required||5) - usable }) :
          cs.knn_positioned_objects > 0 ? t("{method} active ({n})", { method: algoName, n: cs.knn_positioned_objects }) : t("{method} ready", { method: algoName });
        const knnColor = cs.store_initialized === false ? "#f87171" :
          cs.knn_active && cs.knn_positioned_objects > 0 ? "#52b788" :
          cs.knn_active ? "#f59e0b" : "#94a3b8";
        return el("div",{style:"text-align:center"},[
          el("div",{class:"basic-summary-num",style:`color:${color}`}, liveLoading ? "--" : String(usable)),
          el("div",{class:"basic-summary-lbl"}, t("Cal pts")),
          el("div",{style:`font-size:10px;color:${knnColor};margin-top:2px`}, knnLabel),
        ]);
      })(),
    ].filter(Boolean));

    const mapCard = el("div",{class:"card"},[
      el("div",{class:"card-head"},[
        el("div",{class:"h2"}, t("Your home")),
        helpBtn("overview_grid"),
      ]),
      el("div",{class:"muted",style:"font-size:12px;margin-bottom:10px"},
        dataMode === "live" ? t("Live view · updates every 5s")
          : !modeKnown ? t("Connecting to Home Assistant…")
          : t("Sample data — switch to Live for your real home.")),
    ]);
    if(mapEl) mapCard.appendChild(mapEl);

    // Companion phone discovery (basic mode) — collapsed by default
    const basicCompanionCard = el("div",{class:"card",style:"border-color:#2563eb"});
    if (dataMode === "live") {
      // Collapsed header row — click to expand
      const _phoneHdr = el("div",{style:"display:flex;align-items:center;gap:8px;cursor:pointer"});
      const _phoneArrow = el("span",{style:"font-size:11px;color:#60a5fa;transition:transform .2s"}, "\u25B6");
      _phoneHdr.appendChild(_phoneArrow);
      _phoneHdr.appendChild(el("span",{style:"font-weight:600;font-size:13px;color:#60a5fa"}, t("Track Your Phone")));
      _phoneHdr.appendChild(el("span",{class:"muted",style:"font-size:11px;flex:1"}, t("Tap to expand")));
      _phoneHdr.appendChild(helpBtn("phone_tracking"));
      basicCompanionCard.appendChild(_phoneHdr);
      const _phoneBody = el("div",{style:"display:none;margin-top:8px"});
      basicCompanionCard.appendChild(_phoneBody);
      _phoneHdr.addEventListener("click", () => {
        const open = _phoneBody.style.display !== "none";
        _phoneBody.style.display = open ? "none" : "block";
        _phoneArrow.style.transform = open ? "" : "rotate(90deg)";
        _phoneHdr.querySelector(".muted").textContent = open ? t("Tap to expand") : "";
      });
      // Before any room is drawn (Who's where now above), it starts open:
      // tracking a phone is the next thing a new house does.
      if (whosWhere || ctx.state._trackPhoneOpen) _phoneHdr.click();   // _trackPhoneOpen: Setup's phone step sent them here
      const _bLoadMsg = el("div",{class:"muted",style:"font-size:12px"}, t("Discovering phones..."));
      _phoneBody.appendChild(_bLoadMsg);
      (async () => {
        try {
          const res = await ctx.actions.wsCall("padspan_ha/companion_discover", {});
          const phones = res.phones || [];
          if (!phones.length) {
            _bLoadMsg.textContent = iphoneGuideOn(ctx.state.settings) ? noPhonesText()
              : t("No phones detected. Enable the HA Companion App with BLE Transmitter.");
            _bLoadMsg.style.color = "#64748b";
            return;
          }

          _bLoadMsg.textContent = t("Phones with the HA Companion App. Track or unfollow below.");

          for (const phone of phones) {
            const row = document.createElement("div");
            row.style.cssText = "display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:6px;background:#071008;margin-bottom:6px";

            // Name + status
            const info = document.createElement("div");
            info.style.cssText = "flex:1;min-width:0";
            const nameEl = document.createElement("div");
            nameEl.style.cssText = "font-weight:600;font-size:13px;color:#e2e8f0";
            nameEl.textContent = phoneRowName(phone);
            info.appendChild(nameEl);
            const meta = document.createElement("div");
            meta.style.cssText = "font-size:11px;color:#64748b;margin-top:2px";
            const parts = [];
            if (phone.is_disabled) parts.push(t("Entity disabled"));
            else if (phone.is_transmitting) parts.push(t("BLE active"));
            else parts.push(t("BLE: {state}", { state: phone.state || t("off") }));
            if (!phone.is_disabled) parts.push(phone.is_visible ? t("visible") : t("not seen"));
            if (phone.is_followed) parts.push(t("tracked"));
            if (phone.existing_label) parts.push(phone.existing_label);
            if (phoneKeyWords(phone)) parts.push(phoneKeyWords(phone));
            meta.textContent = parts.join(" · ");
            info.appendChild(meta);
            // The Companion app's own transmitter settings, when they are too weak.
            const weak = transmitterAdvice(phone.attributes);
            if (weak) info.appendChild(el("div", { "data-phone-weak": "", style: "font-size:11px;color:#f59e0b;margin-top:3px;line-height:1.4" }, weak));

            // IRK section — add button or show status
            if (!phone.has_irk && !phone.is_disabled) {
              const irkRow = document.createElement("div");
              irkRow.style.cssText = "margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap";

              if (isApplePhone(phone)) {   // an Android phone needs no key: Add IRK alone, no warning
                const irkHint = document.createElement("span");
                irkHint.style.cssText = "font-size:10px;color:#f59e0b";
                irkHint.textContent = t("No IRK") + " \u2014 ";
                irkRow.appendChild(irkHint);
              }

              const addIrkBtn = document.createElement("button");
              addIrkBtn.style.cssText = "font-size:10px;padding:2px 8px;border-radius:3px;cursor:pointer;border:1px solid #2563eb;background:#1e3a5f;color:#93c5fd";
              addIrkBtn.textContent = t("Add IRK");

              const irkInput = document.createElement("input");
              irkInput.type = "text";
              irkInput.placeholder = t("Paste IRK (hex or base64)");
              // "Save unverified" is for the key it was offered for: an edited key is checked again.
              irkInput.addEventListener("input", () => { if (irkSaveBtn._force || irkSaveBtn._tie || irkSaveBtn._dead) { irkSaveBtn._force = false; irkSaveBtn._tie = false; irkSaveBtn._dead = false; irkSaveBtn.disabled = false; irkSaveBtn.textContent = t("Save"); irkSaveBtn.style.color = "#4ade80"; irkSaveBtn.style.borderColor = "#16a34a"; } });
              irkInput.style.cssText = "font-size:10px;padding:2px 6px;background:#071008;color:#e2e8f0;border:1px solid #2d4a38;border-radius:3px;width:220px;box-sizing:content-box;display:none;font-family:monospace";

              const irkSaveBtn = document.createElement("button");
              irkSaveBtn.style.cssText = "font-size:10px;padding:2px 8px;border-radius:3px;cursor:pointer;border:1px solid #16a34a;background:#052e16;color:#4ade80;display:none";
              irkSaveBtn.textContent = t("Save");

              const keyF = _rowKeyFields(ctx, phone);
              addIrkBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                addIrkBtn.style.display = "none";
                irkInput.style.display = "inline";
                irkSaveBtn.style.display = "inline";
                if (keyF) keyF.node.style.display = "inline-flex";
                irkInput.focus();
              });

              irkSaveBtn.addEventListener("click", async (e) => {
                e.stopPropagation();
                const irk = irkInput.value.trim();
                if (!irk) return;
                irkSaveBtn.textContent = t("Saving...");
                irkSaveBtn.disabled = true;
                try {
                  let why = "";
                  if (keyF) why = await _rowKeySave(ctx, phone, keyF, irk, irkSaveBtn._force === true, irkSaveBtn._tie === true);
                  else await ctx.actions.wsCall("padspan_ha/irk_add", {
                    name: phone.device_name || "Phone",
                    irk_hex: irk,
                    force: irkSaveBtn._force === true,
                  });
                  irkRow.innerHTML = "";
                  const ok = document.createElement("span");
                  ok.style.cssText = "font-size:10px;color:#4ade80";
                  ok.textContent = "\u2713 " + t("IRK saved — tracking will activate within 60 seconds") + (why ? " " + why : "");
                  irkRow.appendChild(ok);
                } catch (err) {
                  irkSaveBtn.textContent = t("Error");
                  irkSaveBtn.style.color = "#f87171";
                  irkSaveBtn.style.borderColor = "#dc2626";
                  const errMsg = ctx.helpers.errorText(err);
                  const errDiv = document.createElement("div");
                  errDiv.style.cssText = "font-size:10px;color:#f87171;width:100%;margin-top:2px";
                  errDiv.textContent = errMsg;
                  irkRow.appendChild(errDiv);
                  irkSaveBtn.disabled = false;
                  // A phone asleep or away can't be checked against live traffic; the
                  // backend asks for "save unverified", which Retry never sent.
                  if (err && err.code === "unverified") { irkSaveBtn._force = true; irkSaveBtn.textContent = t("Save unverified"); }
                  // A key PadSpan already has: this row's phone's only by the person's say (the steps' own button).
                  else if (err && err.code === "duplicate" && keyF && phone.device_id) { irkSaveBtn._tie = true; irkSaveBtn.textContent = t("It's this phone's key"); }
                  // Another phone's key: it stays that phone's, so nothing to press again until another key is typed.
                  else if (err && err.code === "tied_elsewhere") { irkSaveBtn._tie = false; irkSaveBtn._dead = true; irkSaveBtn.disabled = true; irkSaveBtn.textContent = t("Save"); }
                  else irkSaveBtn.textContent = t("Retry");
                }
              });

              irkRow.appendChild(addIrkBtn);
              if (keyF) irkRow.appendChild(keyF.node);
              irkRow.appendChild(irkInput);
              irkRow.appendChild(irkSaveBtn);

              // Help text: an iPhone is followed by its key alone, so never "already tracked via iBeacon".
              const helpText = document.createElement("div");
              helpText.style.cssText = "font-size:10px;color:#64748b;width:100%;margin-top:2px;display:none";
              helpText.textContent = isApplePhone(phone) ? iphoneKeyHelp() : t("IRK is optional — your phone is already tracked via iBeacon. For IRK (enhanced tracking), see Settings \u2192 Phone Tracking for extraction methods.");
              irkRow.appendChild(helpText);
              addIrkBtn.addEventListener("click", () => { helpText.style.display = "block"; });

              info.appendChild(irkRow);
            }
            row.appendChild(info);

            // Action button
            const btn = document.createElement("button");
            btn.className = "btn tiny";
            btn.style.cssText = "white-space:nowrap;font-size:12px;padding:4px 14px";

            // Helper to wire button as Track or Unfollow (allows toggling)
            const _setTrack = () => {
              btn.textContent = t("Track");
              btn.style.color = "#60a5fa";
              btn.style.borderColor = "#2563eb";
              btn.disabled = false;
              btn.onclick = async () => {
                btn.disabled = true;
                btn.textContent = t("Setting up...");
                try {
                  const r = await ctx.actions.wsCall("padspan_ha/companion_follow", {
                    ibeacon_key: phone.ibeacon_key,
                    device_name: phone.device_name,
                    entity_id: phone.entity_id,
                  });
                  if (r.follow_key) {
                    ctx.state.followedAddrs.add(r.follow_key);
                    try { localStorage.setItem("padspan_followed", JSON.stringify([...ctx.state.followedAddrs])); } catch(e){}
                  }
                  if (r.verified_label && r.verified_followed) {
                    phone.is_followed = true;
                    meta.textContent = meta.textContent.replace(t("not tracked"), t("tracked"));
                    _setUnfollow();
                  } else {
                    btn.textContent = t("Error — retry");
                    btn.style.color = "#f87171";
                    btn.disabled = false;
                  }
                } catch (e) {
                  btn.textContent = t("Error — retry");
                  btn.style.color = "#f87171";
                  btn.disabled = false;
                }
              };
            };
            const _setUnfollow = () => {
              btn.textContent = t("Unfollow");
              btn.style.color = "#f87171";
              btn.style.borderColor = "#7f1d1d";
              btn.disabled = false;
              btn.onclick = async () => {
                if (!confirm(phone.device_name ? t("Stop tracking {name} and remove its label?", { name: phone.device_name }) : t("Stop tracking this phone and remove its label?"))) return;
                btn.disabled = true;
                btn.textContent = t("Removing...");
                try {
                  await ctx.actions.wsCall("padspan_ha/companion_unfollow", {
                    ibeacon_key: phone.ibeacon_key,
                    device_name: phone.device_name,
                  });
                  ctx.state.followedAddrs.delete(phone.ibeacon_key);
                  ctx.state.followedAddrs.delete(phone.ibeacon_key.toUpperCase());
                  try { localStorage.setItem("padspan_followed", JSON.stringify([...ctx.state.followedAddrs])); } catch(e){}
                  phone.is_followed = false;
                  meta.textContent = meta.textContent.replace(t("tracked"), t("not tracked"));
                  _setTrack();
                } catch (e) {
                  btn.textContent = t("Error");
                  btn.style.color = "#f87171";
                  btn.disabled = false;
                }
              };
            };

            if (phone.state === "sensor_not_registered" && isApplePhone(phone)) {
              // An iPhone: no BLE Transmitter exists for it, so the key reader's steps, or done once its key is linked.
              meta.textContent = iphoneRowMeta(ctx, phone);
              iphoneRowButton(ctx, phone, btn);
            } else if (phone.state === "sensor_not_registered") {
              // Phone is registered with HA but BLE Transmitter sensor isn't enabled
              meta.textContent = (phone.model ? phone.model + " · " : "") + t("BLE Transmitter sensor not enabled");
              btn.textContent = t("Setup");
              btn.style.color = "#f59e0b";
              btn.style.borderColor = "#92400e";
              btn.addEventListener("click", () => {
                alert(androidSetupAlert());
              });
            } else if (phone.is_disabled) {
              btn.textContent = t("Enable & Track");
              btn.style.color = "#f59e0b";
              btn.style.borderColor = "#92400e";
              btn.addEventListener("click", async () => {
                btn.disabled = true;
                btn.textContent = t("Enabling...");
                try {
                  await ctx.actions.wsCall("config/entity_registry/update", {
                    entity_id: phone.entity_id,
                    disabled_by: null,
                  });
                  // Also auto-follow so the notify command turns on BLE transmitter
                  if (phone.ibeacon_key) {
                    await ctx.actions.wsCall("padspan_ha/companion_follow", {
                      ibeacon_key: phone.ibeacon_key,
                      device_name: phone.device_name,
                      entity_id: phone.entity_id,
                    });
                  }
                  btn.textContent = t("Enabled — restart HA");
                  btn.style.color = "#4ade80"; btn.style.borderColor = "#065f46";
                  // A disabled phone is found with no iBeacon key, so the command is
                  // only sent when there is one: say which happened.
                  meta.textContent = phone.ibeacon_key ? t("Entity enabled & BLE command sent. Restart HA to complete.")
                    : t("Entity enabled. Restart HA, then turn on the BLE Transmitter in the Companion app (or follow the phone here).");
                } catch (e) {
                  btn.textContent = t("Enable manually in HA");
                  btn.style.color = "#f59e0b";
                  btn.disabled = false;
                }
              });
            } else if (phone.is_followed) {
              _setUnfollow();
            } else {
              _setTrack();
            }
            row.appendChild(btn);
            _phoneBody.appendChild(row);
          }
        } catch (e) { _bLoadMsg.textContent = t("Phone discovery error: {why}", { why: ctx.helpers.errorText(e) }); _bLoadMsg.style.color = "#f87171"; }
      })();
    } else {
      basicCompanionCard.style.display = "none";
    }

    // Basic mode quiet toggle
    const bQuietToggle = el("input",{type:"checkbox",style:"width:14px;height:14px;accent-color:#52b788;cursor:pointer;margin:0"});
    bQuietToggle.checked = _quietMode;
    bQuietToggle.addEventListener("change", async()=>{
      try {
        await ctx.actions.settingsSet({ quiet_mode: bQuietToggle.checked });
        ctx.toast(bQuietToggle.checked ? t("Quiet mode on") : t("Quiet mode off"));
        ctx.actions.renderRooms();
      } catch(e){ ctx.toast(t("Failed to save"), true); }
    });
    const bQuietRow = el("div",{style:"display:flex;align-items:center;gap:5px;cursor:pointer;font-size:11px;color:" + (_quietMode ? "#52b788" : "#64748b")},[
      bQuietToggle,
      el("span",{style:"user-select:none"}, t("Quiet")),
    ]);
    bQuietRow.addEventListener("click", (e)=>{ if(e.target !== bQuietToggle){ bQuietToggle.checked = !bQuietToggle.checked; bQuietToggle.dispatchEvent(new Event("change")); } });

    const section = el("section",{},[
      _buildSuspendBanner(),
      switchedOffLines(ctx),
      el("div",{style:"display:flex;align-items:center;justify-content:space-between;margin-bottom:10px"},[
        el("div",{class:"row",style:"align-items:center;gap:8px"},[
          el("h2",{style:"margin:0"}, t("Overview")),
          helpBtn("overview"),
        ]),
        bQuietRow,
      ]),
      sampleBanner,
      whosWhere,
      summary,
      _buildDiagPanel(),
      basicCompanionCard,
      mapCard,
    ].filter(Boolean));
    return section;
  }

  // ---------- Advanced mode layout ----------
  // The stat cards (2026-12-13 review: their labels were drawn as big as their numbers, two .kpi rules meeting):
  // their own classes, ov-stats and ov-kpi (styles.css), the label like People in building's, the row filled.
  const grid = el("div",{class:"grid ov-stats"},[
    el("div",{class:"card"},[
      el("div",{class:"ov-kpi"},[
        el("div",{class:"k"}, t("Rooms")),
        el("div",{class:"v"}, liveLoading ? "--" : String(roomsCount)),
      ]),
      liveLoading ? null : el("div",{style:"margin-top:-2px;color:#94a3b8;font-size:12px"}, t("{n} with a device in them now", { n: roomsInUse })),
      el("div",{class:"row ov-wall-hide"},[
        el("button",{class:"btn", style:"width:auto", onclick: openRoomsList}, t("View rooms list")),
      ])
    ]),
    el("div",{class:"card"},[
      el("div",{class:"ov-kpi"},[
        el("div",{class:"k"}, t("Objects")),
        el("div",{class:"v"}, liveLoading ? "--" : String(objectsTotal)),
      ]),
      el("div",{class:"row ov-wall-hide"},[
        el("button",{class:"btn", style:"width:auto", onclick: ()=>openObjectsList("all")}, _quietMode ? t("Tracked objects") : t("All objects")),
        _quietMode ? null : el("button",{class:"btn", style:"width:auto", onclick: ()=>openObjectsList("unidentified")}, t("Unidentified ({n})", { n: liveLoading ? "--" : unidentifiedCount })),
      ].filter(Boolean)),
      unidentifiedCount > 0 ? el("div",{class:"ov-wall-hide",style:"margin-top:6px"},[
        el("button",{class:"btn inline",style:"font-size:11px;color:#f87171;border-color:#7f1d1d", onclick: async function(){
          if(!confirm(t("Clear all unidentified objects? Tagged and followed devices will be kept."))) return;
          this.disabled = true; this.textContent = t("Clearing...");
          try {
            const r = await ctx.actions.wsCall("padspan_ha/objects_clear_history",{});
            ctx.toast(tn(r.removed, "Cleared {n} object, kept {kept} tagged/followed", "Cleared {n} objects, kept {kept} tagged/followed", { kept: r.kept }));
            await ctx.actions.refreshSnapshot();
          } catch(e){ ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
          this.disabled = false; this.textContent = t("Clear unidentified");
        }}, t("Clear unidentified")),
      ]) : null,
    ]),
    el("div",{class:"card"},[
      el("div",{class:"ov-kpi"},[
        el("div",{class:"k"}, t("Bluetooth radios")),
        el("div",{class:"v"}, liveLoading ? "--" : String(radiosCount)),
      ]),
      (!liveLoading && radioModeLabel)
        ? el("div",{style:"margin-top:-2px;color:#94a3b8;font-size:12px",
             title:t("Active radios transmit scan requests and read the replies. Passive radios only listen. Set per device in Settings → Devices & Services → ESPHome → Configure.")},
            radioModeLabel)
        : null,
      el("div",{class:"row ov-wall-hide"},[
        el("button",{class:"btn", style:"width:auto", onclick: openRadiosList}, t("View radios list")),
      ]),
      el("div",{style:"margin-top:8px;color:#94a3b8;font-size:12px"}, dataMode==="live" ? t("Live snapshot") : !modeKnown ? t("Connecting to Home Assistant…") : t("Sample data — switch to Live to see your real devices"))
    ]),
    // Calibration status card
    (() => {
      const cs = liveSnap?.calibration_status;
      if (!cs) return null;
      const total = cs.total_points || 0;
      const empty = cs.empty_points || 0;
      const usable = total - empty;
      const ready = usable >= (cs.knn_min_required || 5);
      const storeOk = cs.store_initialized !== false;
      const knnPos = cs.knn_positioned_objects || 0;
      const color = !storeOk ? "#f87171" : !total ? "#f87171" : empty > 0 ? "#f59e0b" : ready ? "#52b788" : "#f59e0b";
      const algoLabel = cs.positioning_algorithm === "rf" ? t("Learned model") : t("Matched to calibration points");
      const algoTech = cs.positioning_algorithm === "rf" ? "Random Forest" : t("k-NN (k-nearest neighbours)");
      const statusText = !storeOk ? t("Store not loaded (restart HA)") :
        !total ? t("No data") : !ready ? t("Need {n} more", { n: (cs.knn_min_required||5) - usable }) :
        knnPos > 0 ? tn(knnPos, "{method} — {n} object positioned", "{method} — {n} objects positioned", { method: algoLabel }) : t("{method} — ready (no objects matched yet)", { method: algoLabel });
      const parts = [];
      if (cs.manual_points > 0) parts.push(t("{n} manual", { n: cs.manual_points }));
      if (cs.auto_points > 0) parts.push(t("{n} auto", { n: cs.auto_points }));
      if (empty > 0) parts.push(t("{n} empty (no RSSI)", { n: empty }));
      return el("div",{class:"card"},[
        el("div",{class:"ov-kpi"},[
          el("div",{class:"k"}, t("Calibration")),
          el("div",{class:"v",style:`color:${color}`}, t("{n} pts", { n: usable })),
        ]),
        el("div",{style:"font-size:11px;color:#94a3b8;margin-top:4px"},
          parts.join(" · ") + (cs.scanners ? " · " + tn(cs.scanners, "{n} scanner", "{n} scanners") : "") + (cs.maps ? " · " + tn(cs.maps, "{n} map", "{n} maps") : "")),
        el("div",{style:`font-size:11px;margin-top:4px;color:${color}`,title:algoTech},
          t("Positioning: {status}", { status: statusText })),
        !storeOk ? el("div",{style:"font-size:11px;margin-top:4px;color:#f87171;font-weight:600"},
          t("CalibrationStore was not loaded at startup. Restart Home Assistant to turn on positioning from calibration points.")) : null,
        empty > 0 ? el("div",{style:"font-size:11px;margin-top:4px;color:#f59e0b"},
          tn(empty, "{n} point has no RSSI data — re-calibrate to fix", "{n} points have no RSSI data — re-calibrate to fix")) : null,
        // k-NN diagnostic: collapsible
        cs.source_overlap !== undefined ? (() => {
          const diagWrap = el("div",{class:"ov-wall-hide",style:"font-size:10px;margin-top:6px;padding:6px;background:#071008;border:1px solid #1b3526;border-radius:4px;color:#94a3b8"});
          const diagHdr = el("div",{style:"display:flex;align-items:center;gap:6px;cursor:pointer"});
          const diagArrow = el("span",{style:"font-size:10px;color:#52b788;transition:transform .2s"}, "\u25B6");
          diagHdr.appendChild(diagArrow);
          diagHdr.appendChild(el("span",{style:"font-weight:600;color:#e2e8f0"}, t("{method}: details", { method: algoLabel })));
          diagWrap.appendChild(diagHdr);
          const diagBody = el("div",{style:"display:none;margin-top:4px"});
          diagBody.appendChild(el("div",{}, t("Cal sources: {cal} · Live signal sources: {live} · Overlap: {both}", { cal: (cs.cal_sources||[]).length, live: (cs.ema_sources||[]).length, both: cs.source_overlap })));
          if (cs.source_overlap === 0) diagBody.appendChild(el("div",{style:"color:#f87171;font-weight:600;margin-top:3px"},
            t("No scanner overlap between calibration data and live objects — cannot match!")));
          if (cs.source_overlap === 0 && (cs.cal_sources||[]).length > 0 && (cs.ema_sources||[]).length > 0)
            diagBody.appendChild(el("div",{style:"color:#f59e0b;margin-top:3px"},
              `Cal: ${(cs.cal_sources||[]).slice(0,3).join(", ")} · Live: ${(cs.ema_sources||[]).slice(0,3).join(", ")}`));
          (cs.knn_diag||[]).forEach(d => {
            diagBody.appendChild(el("div",{style:"margin-top:3px;border-top:1px solid #1b3526;padding-top:3px"}, [
              el("div",{}, t("{key}: {n} smoothed, {shared} overlap cal", { key: d.key, n: d.ema_scanners, shared: d.shared_with_cal })),
              d.knn_result ? el("div",{style:"color:#52b788"},
                `→ conf=${(d.knn_result.confidence*100).toFixed(0)}% room=${d.knn_result.room} k=${d.knn_result.k_used} shared=${d.knn_result.shared_scanners||"?"}`) :
                el("div",{style:"color:#f87171"}, "→ " + (d.shared_with_cal > 0 ? t("locate returned null") : t("no shared scanners"))),
            ]));
          });
          diagWrap.appendChild(diagBody);
          diagHdr.addEventListener("click", () => {
            const open = diagBody.style.display !== "none";
            diagBody.style.display = open ? "none" : "block";
            diagArrow.style.transform = open ? "" : "rotate(90deg)";
          });
          return diagWrap;
        })() : null,
      ].filter(Boolean));
    })(),
  ].filter(Boolean));

  // ---------- Companion App Phone Discovery ----------
  const companionCard = el("div",{class:"card",style:"border-color:#2563eb"});
  if (dataMode === "live") {
    // Collapsed header — click to expand
    const _aPhoneHdr = el("div",{style:"display:flex;align-items:center;gap:8px;cursor:pointer"});
    const _aPhoneArrow = el("span",{style:"font-size:11px;color:#60a5fa;transition:transform .2s"}, "\u25B6");
    _aPhoneHdr.appendChild(_aPhoneArrow);
    _aPhoneHdr.appendChild(el("span",{style:"font-weight:700;font-size:14px;color:#60a5fa"}, t("Track Your Phone")));
    _aPhoneHdr.appendChild(el("span",{class:"muted",style:"font-size:11px;flex:1"}, t("Tap to expand")));
    _aPhoneHdr.appendChild(helpBtn("phone_tracking"));
    companionCard.appendChild(_aPhoneHdr);
    const _aPhoneBody = el("div",{style:"display:none;margin-top:8px"});
    companionCard.appendChild(_aPhoneBody);
    _aPhoneHdr.addEventListener("click", () => {
      const open = _aPhoneBody.style.display !== "none";
      _aPhoneBody.style.display = open ? "none" : "block";
      _aPhoneArrow.style.transform = open ? "" : "rotate(90deg)";
      _aPhoneHdr.querySelector(".muted").textContent = open ? t("Tap to expand") : "";
    });
    // Before any room is drawn (Who's where now above), it starts open:
    // tracking a phone is the next thing a new house does.
    if (whosWhere || ctx.state._trackPhoneOpen) _aPhoneHdr.click();   // _trackPhoneOpen: Setup's phone step sent them here
    const _aLoadMsg = el("div",{class:"muted",style:"font-size:12px;margin-bottom:10px"}, t("Discovering phones..."));
    _aPhoneBody.appendChild(_aLoadMsg);
    (async () => {
      try {
        const res = await ctx.actions.wsCall("padspan_ha/companion_discover", {});
        const phones = res.phones || [];
        if (!phones.length) {
          _aLoadMsg.textContent = iphoneGuideOn(ctx.state.settings) ? noPhonesText()
            : t("No phones detected. Enable the HA Companion App with BLE Transmitter.");
          _aLoadMsg.style.color = "#64748b";
          return;
        }

        // An iPhone in the list is told about whatever the setting says (its row shows Setup, never BLE Transmitter).
        const _anyIphone = phones.some(p => isApplePhone(p));
        _aLoadMsg.textContent = (iphoneGuideOn(ctx.state.settings) || _anyIphone) ? t("Phones running the HA Companion App. Click to track; an iPhone shows Setup.")
          : t("Phones running the HA Companion App with BLE Transmitter. Click to track.");

        for (const phone of phones) {
          const row = document.createElement("div");
          row.style.cssText = "display:flex;align-items:center;gap:10px;padding:8px;border-radius:6px;background:#071008;margin-bottom:6px";

          // Phone icon + name
          const info = document.createElement("div");
          info.style.cssText = "flex:1;min-width:0";
          const nameEl = document.createElement("div");
          nameEl.style.cssText = "font-weight:600;font-size:14px;color:#e2e8f0";
          nameEl.textContent = phoneRowName(phone);
          info.appendChild(nameEl);

          const meta = document.createElement("div");
          meta.style.cssText = "font-size:11px;color:#64748b;margin-top:2px";
          const statusParts = [];
          if (phone.is_disabled) statusParts.push(t("Entity disabled in HA"));
          else if (phone.is_transmitting) statusParts.push(t("BLE active"));
          else statusParts.push(t("BLE off"));
          if (!phone.is_disabled) {
            if (phone.is_visible) statusParts.push(t("visible to receivers"));
            else statusParts.push(t("not seen yet"));
          }
          if (phone.existing_label) statusParts.push(t("labelled: {label}", { label: phone.existing_label }));
          if (phoneKeyWords(phone)) statusParts.push(phoneKeyWords(phone));
          meta.textContent = statusParts.join(" · ");
          info.appendChild(meta);
          // The Companion app's own transmitter settings, when they are too weak.
          const weak = transmitterAdvice(phone.attributes);
          if (weak) info.appendChild(el("div", { "data-phone-weak": "", style: "font-size:11px;color:#f59e0b;margin-top:3px;line-height:1.4" }, weak));

          // IRK add form for phones without IRK (advanced view)
          if (!phone.has_irk && !phone.is_disabled) {
            const irkRow = document.createElement("div");
            irkRow.style.cssText = "margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap";
            if (isApplePhone(phone)) {   // an Android phone needs no key: Add IRK alone, no warning
              const irkHint = document.createElement("span");
              irkHint.style.cssText = "font-size:10px;color:#f59e0b";
              irkHint.textContent = t("No IRK") + " \u2014 ";
              irkRow.appendChild(irkHint);
            }
            const addIrkBtn = document.createElement("button");
            addIrkBtn.style.cssText = "font-size:10px;padding:2px 8px;border-radius:3px;cursor:pointer;border:1px solid #2563eb;background:#1e3a5f;color:#93c5fd";
            addIrkBtn.textContent = t("Add IRK");
            const keyF = _rowKeyFields(ctx, phone);
            const irkInput = document.createElement("input");
            irkInput.type = "text";
            irkInput.placeholder = t("Paste IRK (hex or base64)");
            // "Save unverified" is for the key it was offered for: an edited key is checked again.
            irkInput.addEventListener("input", () => { if (irkSaveBtn._force || irkSaveBtn._tie || irkSaveBtn._dead) { irkSaveBtn._force = false; irkSaveBtn._tie = false; irkSaveBtn._dead = false; irkSaveBtn.disabled = false; irkSaveBtn.textContent = t("Save"); irkSaveBtn.style.color = "#4ade80"; irkSaveBtn.style.borderColor = "#16a34a"; } });
            irkInput.style.cssText = "font-size:10px;padding:2px 6px;background:#071008;color:#e2e8f0;border:1px solid #2d4a38;border-radius:3px;width:220px;box-sizing:content-box;display:none;font-family:monospace";
            const irkSaveBtn = document.createElement("button");
            irkSaveBtn.style.cssText = "font-size:10px;padding:2px 8px;border-radius:3px;cursor:pointer;border:1px solid #16a34a;background:#052e16;color:#4ade80;display:none";
            irkSaveBtn.textContent = t("Save");
            addIrkBtn.addEventListener("click", (e) => {
              e.stopPropagation();
              addIrkBtn.style.display = "none";
              irkInput.style.display = "inline";
              irkSaveBtn.style.display = "inline";
              if (keyF) keyF.node.style.display = "inline-flex";
              irkHelp.style.display = "block";
              irkInput.focus();
            });
            irkSaveBtn.addEventListener("click", async (e) => {
              e.stopPropagation();
              const irk = irkInput.value.trim();
              if (!irk) return;
              irkSaveBtn.textContent = t("Saving...");
              irkSaveBtn.disabled = true;
              try {
                let why = "";
                if (keyF) why = await _rowKeySave(ctx, phone, keyF, irk, irkSaveBtn._force === true, irkSaveBtn._tie === true);
                else await ctx.actions.wsCall("padspan_ha/irk_add", {
                  name: phone.device_name || "Phone",
                  irk_hex: irk,
                  force: irkSaveBtn._force === true,
                });
                irkRow.innerHTML = "";
                const ok = document.createElement("span");
                ok.style.cssText = "font-size:10px;color:#4ade80";
                ok.textContent = "\u2713 " + t("IRK saved — tracking will activate within 60 seconds") + (why ? " " + why : "");
                irkRow.appendChild(ok);
              } catch (err) {
                irkSaveBtn.textContent = t("Error");
                irkSaveBtn.style.color = "#f87171";
                irkSaveBtn.style.borderColor = "#dc2626";
                const errDiv = document.createElement("div");
                errDiv.style.cssText = "font-size:10px;color:#f87171;width:100%;margin-top:2px";
                errDiv.textContent = ctx.helpers.errorText(err);
                irkRow.appendChild(errDiv);
                irkSaveBtn.disabled = false;
                // A phone asleep or away can't be checked against live traffic; the
                  // backend asks for "save unverified", which Retry never sent.
                  if (err && err.code === "unverified") { irkSaveBtn._force = true; irkSaveBtn.textContent = t("Save unverified"); }
                  // A key PadSpan already has: this row's phone's only by the person's say (the steps' own button).
                  else if (err && err.code === "duplicate" && keyF && phone.device_id) { irkSaveBtn._tie = true; irkSaveBtn.textContent = t("It's this phone's key"); }
                  // Another phone's key: it stays that phone's, so nothing to press again until another key is typed.
                  else if (err && err.code === "tied_elsewhere") { irkSaveBtn._tie = false; irkSaveBtn._dead = true; irkSaveBtn.disabled = true; irkSaveBtn.textContent = t("Save"); }
                  else irkSaveBtn.textContent = t("Retry");
              }
            });
            irkRow.appendChild(addIrkBtn);
            if (keyF) irkRow.appendChild(keyF.node);
            irkRow.appendChild(irkInput);
            irkRow.appendChild(irkSaveBtn);
            const irkHelp = document.createElement("div");
            irkHelp.style.cssText = "font-size:10px;color:#64748b;width:100%;margin-top:2px;display:none";
            irkHelp.textContent = isApplePhone(phone) ? iphoneKeyHelp() : t("IRK is optional — your phone is already tracked via iBeacon. For IRK (enhanced tracking), see Settings \u2192 Phone Tracking for extraction methods.");
            irkRow.appendChild(irkHelp);
            info.appendChild(irkRow);
          }
          row.appendChild(info);

          // Phone registered but BLE sensor not enabled (common on Android)
          if (phone.state === "sensor_not_registered") {
            // An iPhone gets the key reader's steps instead (or done, once its key is linked).
            const _iphone = isApplePhone(phone);
            meta.textContent = _iphone ? iphoneRowMeta(ctx, phone) : (phone.model ? phone.model + " · " : "") + t("BLE Transmitter sensor not enabled in Companion App");
            const setupBtn = document.createElement("button");
            setupBtn.className = "btn inline";
            setupBtn.style.cssText = "font-size:12px;padding:4px 14px;color:#f59e0b;border-color:#92400e;font-weight:600;white-space:nowrap";
            setupBtn.textContent = t("Setup");
            if (_iphone) iphoneRowButton(ctx, phone, setupBtn);
            else setupBtn.addEventListener("click", () => {
              alert(androidSetupAlert());
            });
            row.appendChild(setupBtn);
            _aPhoneBody.appendChild(row);
            continue;
          }

          // Disabled entity — enable + auto-follow
          if (phone.is_disabled) {
            const enableBtn = document.createElement("button");
            enableBtn.className = "btn inline";
            enableBtn.style.cssText = "font-size:12px;padding:4px 14px;color:#f59e0b;border-color:#92400e;font-weight:600;white-space:nowrap";
            enableBtn.textContent = t("Enable & Track");
            enableBtn.addEventListener("click", async () => {
              enableBtn.disabled = true;
              enableBtn.textContent = t("Enabling...");
              try {
                // Enable the entity via HA entity registry
                await ctx.actions.wsCall("config/entity_registry/update", {
                  entity_id: phone.entity_id,
                  disabled_by: null,
                });
                // Also auto-follow so the notify command turns on BLE transmitter
                if (phone.ibeacon_key) {
                  await ctx.actions.wsCall("padspan_ha/companion_follow", {
                    ibeacon_key: phone.ibeacon_key,
                    device_name: phone.device_name,
                    entity_id: phone.entity_id,
                  });
                }
                enableBtn.textContent = t("Enabled — restart HA");
                enableBtn.style.color = "#4ade80";
                enableBtn.style.borderColor = "#065f46";
                meta.textContent = phone.ibeacon_key ? t("Entity enabled & BLE command sent. Restart Home Assistant to complete setup.")
                  : t("Entity enabled. Restart Home Assistant, then turn on the BLE Transmitter in the Companion app (or follow the phone here).");
              } catch (e) {
                enableBtn.textContent = t("Enable manually");
                enableBtn.disabled = false;
                meta.textContent = t("Go to HA → Settings → Devices → {name} → Entities → BLE Transmitter → Enable", { name: phone.device_name });
              }
            });
            row.appendChild(enableBtn);
            _aPhoneBody.appendChild(row);
            continue;
          }

          // Status badge + untrack
          if (phone.is_followed) {
            const btnWrap = document.createElement("div");
            btnWrap.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap";
            const badge = document.createElement("span");
            if (phone.is_visible) {
              badge.style.cssText = "font-size:11px;color:#4ade80;font-weight:600;padding:3px 8px;border:1px solid #065f46;border-radius:4px";
              badge.textContent = t("Tracked");
            } else if (phone.is_transmitting) {
              badge.style.cssText = "font-size:11px;color:#fbbf24;font-weight:600;padding:3px 8px;border:1px solid #92400e;border-radius:4px";
              badge.textContent = t("Waiting for signal");
            } else {
              badge.style.cssText = "font-size:11px;color:#f87171;font-weight:600;padding:3px 8px;border:1px solid #7f1d1d;border-radius:4px";
              badge.textContent = t("BLE off");
            }
            btnWrap.appendChild(badge);
            const unBtn = document.createElement("button");
            unBtn.className = "btn inline";
            unBtn.style.cssText = "font-size:11px;padding:3px 10px;color:#f87171;border-color:#7f1d1d";
            unBtn.textContent = t("Untrack");
            unBtn.addEventListener("click", async () => {
              if (!confirm(phone.device_name ? t("Stop tracking {name} and remove its label?", { name: phone.device_name }) : t("Stop tracking this phone and remove its label?"))) return;
              unBtn.disabled = true;
              unBtn.textContent = t("Removing...");
              try {
                await ctx.actions.wsCall("padspan_ha/companion_unfollow", {
                  ibeacon_key: phone.ibeacon_key,
                });
                // Sync local state
                const fk = phone.ibeacon_key.toUpperCase();
                ctx.state.followedAddrs.delete(fk);
                try { localStorage.setItem("padspan_followed", JSON.stringify([...ctx.state.followedAddrs])); } catch(e){}
                badge.textContent = t("Removed");
                badge.style.color = "#64748b";
                badge.style.borderColor = "#2d4a38";
                unBtn.style.display = "none";
                setTimeout(() => ctx.actions.renderRooms(), 1500);
              } catch (e) {
                unBtn.textContent = "Error";
                unBtn.disabled = false;
              }
            });
            btnWrap.appendChild(unBtn);
            row.appendChild(btnWrap);
          } else {
            // Follow button
            const btn = document.createElement("button");
            btn.className = "btn inline";
            btn.style.cssText = "font-size:12px;padding:4px 14px;color:#60a5fa;border-color:#2563eb;font-weight:600";
            btn.textContent = t("Track this phone");
            btn.addEventListener("click", async () => {
              btn.disabled = true;
              btn.textContent = t("Setting up...");
              try {
                const r = await ctx.actions.wsCall("padspan_ha/companion_follow", {
                  ibeacon_key: phone.ibeacon_key,
                  device_name: phone.device_name,
                  entity_id: phone.entity_id,
                });
                // Sync local followed set so Follow view + overview see it immediately
                if (r.follow_key) {
                  ctx.state.followedAddrs.add(r.follow_key);
                  try { localStorage.setItem("padspan_followed", JSON.stringify([...ctx.state.followedAddrs])); } catch(e){}
                }
                // Show status based on actual phone state
                if (r.verified_label && r.verified_followed) {
                  if (phone.is_visible) {
                    btn.textContent = t("Tracked!");
                    btn.style.cssText = "font-size:12px;padding:4px 14px;color:#4ade80;border-color:#065f46;font-weight:600";
                    meta.textContent = t("Tagged as \"{label}\" · visible to receivers", { label: r.verified_label });
                  } else if (phone.is_transmitting || r.transmitter_enabled) {
                    btn.textContent = t("Registered — waiting for signal");
                    btn.style.cssText = "font-size:12px;padding:4px 14px;color:#fbbf24;border-color:#92400e;font-weight:600";
                    meta.textContent = t("Tagged as \"{label}\" · BLE active but not yet seen by receivers. Walk near a receiver.", { label: r.verified_label });
                  } else {
                    btn.textContent = t("Registered — enable BLE");
                    btn.style.cssText = "font-size:12px;padding:4px 14px;color:#f59e0b;border-color:#92400e;font-weight:600";
                    meta.textContent = t("Tagged as \"{label}\" · BLE transmitter is OFF. Enable it in Companion App → Settings → Companion app → Manage sensors → BLE Transmitter.", { label: r.verified_label });
                  }
                } else {
                  btn.textContent = t("Error saving — retry");
                  btn.style.cssText = "font-size:12px;padding:4px 14px;color:#f87171;border-color:#7f1d1d;font-weight:600";
                  btn.disabled = false;
                }
                // Refresh to update map + follow view
                setTimeout(() => ctx.actions.renderRooms(), 1500);
              } catch (e) {
                btn.textContent = t("Error — try again");
                btn.style.color = "#f87171";
                btn.disabled = false;
              }
            });
            row.appendChild(btn);
          }

          _aPhoneBody.appendChild(row);
        }

        // Help note
        const helpNote = el("div",{style:"font-size:11px;color:#64748b;margin-top:8px"},
          (iphoneGuideOn(ctx.state.settings) || _anyIphone) ? helpNoteText() :
          t("Not seeing your phone? Open Companion App \u2192 Settings \u2192 Companion App \u2192 Manage Sensors \u2192 BLE Transmitter \u2192 Enable. The phone will appear here once the transmitter is active."));
        _aPhoneBody.appendChild(helpNote);
      } catch (e) {
        _aLoadMsg.textContent = t("Phone discovery error: {why}", { why: ctx.helpers.errorText(e) });
        _aLoadMsg.style.color = "#f87171";
      }
    })();
  } else {
    companionCard.style.display = "none";
  }

  // Quiet Mode toggle for top-right
  const quietToggle = el("input",{type:"checkbox",style:"width:14px;height:14px;accent-color:#52b788;cursor:pointer;margin:0"});
  quietToggle.checked = _quietMode;
  quietToggle.addEventListener("change", async()=>{
    try {
      await ctx.actions.settingsSet({ quiet_mode: quietToggle.checked });
      ctx.toast(quietToggle.checked ? t("Quiet mode on") : t("Quiet mode off"));
      ctx.actions.renderRooms();
    } catch(e){ ctx.toast(t("Failed to save"), true); }
  });
  const quietRow = el("div",{style:"display:flex;align-items:center;gap:5px;cursor:pointer;font-size:11px;color:" + (_quietMode ? "#52b788" : "#64748b")},[
    quietToggle,
    el("span",{style:"user-select:none"}, t("Quiet")),
  ]);
  quietRow.addEventListener("click", (e)=>{ if(e.target !== quietToggle){ quietToggle.checked = !quietToggle.checked; quietToggle.dispatchEvent(new Event("change")); } });

  // The top of the page (2026-12-13 review: 41 % of the screen came before the map): the Mode line small on the
  // title row, and Positioning Diagnostics beside People in building, over Track Your Phone (_topRow below).
  const diagPanel = _buildDiagPanel();
  const section = el("section",{},[
    _buildSuspendBanner(),
    switchedOffLines(ctx),
    el("div",{style:"display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px"},[
      el("div",{class:"row",style:"align-items:baseline;gap:8px;min-width:0"},[
        el("h2",{style:"margin:0"}, t("Overview")),
        helpBtn("overview"),
        el("span",{"data-ov-mode":"",style:"font-size:11px;color:#64748b;margin-left:4px"}, t("Mode: {mode}", { mode: modeKnown ? (dataMode === "live" ? t("Live") : t("Sample")).toUpperCase() : "…" }) + ` · ${ctx.state.versionInfo?.version || ""} (${ctx.state.versionInfo?.build_id || ""})`),
      ]),
      quietRow,
    ]),
    sampleBanner,
    whosWhere,
    locationHealthLine(ctx),
  ].filter(Boolean));
  // Migration banner — show on overview if fabric is empty but maps have data
  {
    const _maps2 = ctx.state.maps?.list || [];
    const _hasMaps = _maps2.some(m => (m.receivers||[]).length > 0 || (m.has_room_bounds === true));
    const _hasFabric = Object.keys(ctx.state.model?.scanner_positions_m || {}).length > 0 || Object.keys(ctx.state.model?.room_geometry_m || {}).length > 0;
    if (_hasMaps && !_hasFabric) {
      section.appendChild(el("div",{style:"padding:10px 14px;border:2px solid #f59e0b;background:rgba(245,158,11,.08);border-radius:8px;margin-bottom:10px"},[
        el("div",{style:"font-weight:700;color:#fbbf24;font-size:13px"},"\u26a0 " + t("Room and receiver layout not built yet")),
        el("div",{style:"font-size:11px;color:#e2e8f0;margin-top:4px;display:flex;align-items:center;gap:8px;flex-wrap:wrap"},[
          el("span",{},t("Your floor plans have rooms or receivers on them, but the room layout PadSpan works from is still empty. It isn't built by itself: press Put it on the map on Setup's Finish step (in Advanced and Development modes, Commit this layout in Mapping → Layout does it too). There is nothing separate to migrate.")),
          _drawRoomsBtn(ctx),
        ].filter(Boolean)),
      ]));
    }
  }
  // ── People in building (clickable) ─────────────────────────────────────
  // The number is people. Known people come from HA person entities (one
  // per phone), unknown people from unclaimed phones on the air and rooms
  // whose sensors say someone; tagged things are listed, never counted.
  let occCard;
  {
    const _confColor = c => c === "high" ? "#52b788" : c === "medium" ? "#f59e0b" : "#f87171";
    occCard = el("div",{class:"card",style:"cursor:pointer;border-color:#5eead433;transition:border-color 0.2s;padding:10px 12px"});
    occCard.addEventListener("mouseenter",()=>{occCard.style.borderColor="#5eead4";});
    occCard.addEventListener("mouseleave",()=>{occCard.style.borderColor="#5eead433";});
    occCard.appendChild(el("div",{style:"display:flex;justify-content:space-between;align-items:baseline;gap:8px"},[
      el("span",{style:"font-size:10px;text-transform:uppercase;letter-spacing:.04em;color:#94a3b8"},t("People in building")),
      el("span",{style:"font-size:10px;color:#5eead4;white-space:nowrap"},t("Details ›")),
    ]));
    const occNum = el("span",{style:"font-weight:800;font-size:26px;line-height:1;color:#5eead4"},"…");
    const occUnit = el("span",{style:"font-size:12px;color:#94a3b8"},"");
    const occBadge = el("span",{style:"display:none;font-size:10px;padding:1px 6px;border-radius:10px;background:#0a2a2a;border:1px solid #5eead433;color:#5eead4;white-space:nowrap"});
    occCard.appendChild(el("div",{style:"display:flex;align-items:baseline;gap:8px;margin-top:2px"},[occNum,occUnit,occBadge]));
    const occWho = el("div",{style:"font-size:11px;color:#e2e8f0;margin-top:4px;line-height:1.4"},t("Loading…"));
    const occWhy = el("div",{style:"font-size:11px;color:#94a3b8;margin-top:2px;line-height:1.4"},"");
    occCard.appendChild(occWho);
    occCard.appendChild(occWhy);
    // The day (visitor_log.py): different people over the last 24 hours, or since the log began.
    const occDayLabel = el("span",{style:"font-size:10px;text-transform:uppercase;letter-spacing:.04em;color:#94a3b8"},"");
    const occDayNum = el("div",{style:"font-weight:800;font-size:15px;line-height:1.2;color:#5eead4"},"");
    const occDayLow = el("div",{style:"font-size:11px;color:#94a3b8"},"");
    const occDayHigh = el("div",{style:"font-size:11px;color:#94a3b8"},"");
    const occDayNote = el("div",{style:"font-size:10px;color:#64748b"},"");
    const occDay = el("div",{"data-occ-day":"",style:"display:none;margin-top:6px;padding-top:6px;border-top:1px solid #1b3526;line-height:1.4"},
      [occDayLabel, occDayNum, occDayLow, occDayHigh, occDayNote]);
    occCard.appendChild(occDay);
    section.appendChild(occCard);
    const _hm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    // A time of the day's count, with its date when it was not today (the log began yesterday evening).
    const _when = (ts) => new Date(ts * 1000).toDateString() === new Date().toDateString() ? _hm(ts)
      : new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric" }) + " " + _hm(ts);
    const _dayWhen = (v) => v.full_day ? t("Different people, last 24 h") : t("Different people since {time}", { time: _when(v.since) });
    // How many came, as a range (visitor_log.summary): at least the most in the building that held a quarter of an
    // hour, never below the owner's own count; up to the people the count's rises say came, or the owner's count of
    // how many came and whoever came after it.
    const _dayBoth = (v) => t("at least {low}, up to {high}", { low: v.at_least, high: v.up_to });
    const _byCount = (v) => Number.isFinite(v.counted) && v.counted >= (v.most || 0);
    const _dayLow = (v) => _byCount(v)
      ? t("at least: your count of {count} at {time}", { count: v.counted, time: _when(v.counted_at) })
      : Number.isFinite(v.most_at)
        ? t("at least: the most held for a quarter of an hour, at the low end, at {time}", { time: _when(v.most_at) })
        : t("at least: from a quarter of an hour after counting began, the most in the building");
    // What each phone or watch heard beyond the house's own stands for (visitor_log.SCALE, or the owner's count).
    const _dayScale = (v) => v.scale_by === "count"
      ? t("Each phone or watch heard beyond the house's own stands for {n} people, by your count of {count} at {time}.", { n: v.scale, count: v.scale_count, time: _when(v.scale_at) })
      : v.scale_by === "kept"
        ? t("Each phone or watch heard beyond the house's own stands for {n} people, by your count at a busy moment on {time}.", { n: v.scale, time: _when(v.scale_at) })
        : t("Each phone or watch heard beyond the house's own stands for about {n} people: most Android phones are not heard, and in a crowd bodies hide the rest. Record how many are here at the busiest moment, and your count takes over.", { n: v.scale });

    const _fill = (res) => {
      // No estimate in the answer (an older backend, a failed read): a dash, never "undefined".
      const n = Number.isFinite(res.total_estimate) ? res.total_estimate : null;
      const col = n === null ? "#94a3b8" : _confColor(res.confidence);
      const ev = res.evidence || {};
      occNum.textContent = n === null ? "–" : String(n); occNum.style.color = col;
      occUnit.textContent = n === 1 ? t("person") : t("people");
      if (n !== null && res.total_low !== res.total_high) {
        occBadge.textContent = `${res.total_low}–${res.total_high}`;
        occBadge.title = t("possible range");
        occBadge.style.display = ""; occBadge.style.borderColor = col + "44"; occBadge.style.color = col;
      } else {
        occBadge.style.display = "none";
      }
      // Who: every counted person, with a room when something places them.
      // While different people are counted (visitor_log.py) the others are the devices' count, not one a room.
      const byDevices = !!res.visitors_24h;
      // A sensed room's "someone" only as far as it raised the number past the devices' count (never more than the total).
      let sensed = byDevices ? Math.max(0, (res.total_estimate ?? 0) - (res.visitors_24h.building ?? 0)) : 0;
      const who = (res.people || []).filter(p => !byDevices || p.kind === "known" || (p.name === "Someone" && sensed-- > 0)).map(p => p.kind === "known"
        ? p.name + (p.room ? ` · ${p.room}${p.assumed ? " " + t("(assumed)") : ""}` : "")
        : "+1 " + (p.name === "Someone" ? t("someone") : t("unknown phone")) + (p.room ? ` · ${p.room}` : ""));
      // The devices' own share of it (a sensed room nobody is placed in can raise the number past it: its "someone" stays).
      const byHeard = byDevices ? Math.max(0, (res.visitors_24h.building ?? 0) - (res.known ?? 0)) : 0;
      if (byHeard > 0) who.push(t("+{n} by the phones and watches heard", { n: byHeard }));
      occWho.textContent = who.length ? who.join("  •  ") : t("Nobody home");
      // Why: the evidence that was weighed — not addends.
      const why = [];
      if ((ev.persons_unlocated || []).length) why.push(t("{names} not placed by a device", { names: ev.persons_unlocated.join(", ") }));
      if (ev.phone_clusters) why.push(tn(ev.phone_clusters, "{n} phone heard", "{n} phones heard"));
      const rooms = (ev.occupancy_rooms || []).concat((ev.motion_rooms || []).filter(r => !(ev.occupancy_rooms || []).includes(r)));
      if (rooms.length) why.push(t("sensors: {rooms}", { rooms: rooms.join(", ") }));
      if ((ev.things_seen || []).length) why.push(tn(ev.things_seen.length, "{n} tagged thing seen, not a person", "{n} tagged things seen, not people"));
      occWhy.textContent = why.join(" · ") || (res.hybrid_enabled === false ? t("phones only — hybrid off") : t("no sensors active"));
      const v = res.visitors_24h;
      if (v && Number.isFinite(v.at_least) && Number.isFinite(v.up_to)) {
        occDayLabel.textContent = _dayWhen(v);
        occDayNum.textContent = _dayBoth(v);
        occDayLow.textContent = _dayLow(v);
        occDayHigh.textContent = Number.isFinite(v.total) ? t("up to: your count of how many came, and whoever came after it")
          : t("up to: by the count's rises, at the high end");
        occDayNote.textContent = v.scale_by ? t("Each phone or watch heard beyond the house's own stands for {n} people, by your count.", { n: v.scale })
          : t("Each phone or watch heard beyond the house's own stands for about {n} people: most Android phones stay silent.", { n: v.scale });
        occDay.style.display = "";
      } else {
        occDay.style.display = "none";
      }
    };

    // Async load, then again with the poll (panel.js _overviewPolled): who
    // came in, a phone given to someone, a guest, without a reload. At most
    // every 30 s, as the Atlas's room sheet asks it (occupancy_estimate does
    // real work), and the 30 s are the page's, not this drawing's
    // (ctx.state._occLast): the Overview drawn again within them shows the
    // last answer at once instead of asking again. A failed refresh keeps
    // what the card shows.
    // A call still out after a minute counts as lost.
    const _occLast = () => {
      const l = ctx.state._occLast || { at: 0, res: null, busy: false };
      return (l.busy && Date.now() - l.at > 60000) ? { ...l, busy: false } : l;
    };
    // The answer goes to the card on screen when it comes (ctx.state._occFill:
    // each drawing puts in its own), not only to the drawing that asked: one
    // drawn while the call was still out showed "Loading…" until its own 30 s.
    // A call that is no longer the page's latest (the house switched meanwhile:
    // panel.js _dropHouseCaches; or lost after a minute and asked again) is dropped.
    ctx.state._occFill = (res, err) => {
      if (occCard.isConnected === false) return;
      if (res) { _fill(res); return; }
      occNum.textContent = "—"; occNum.style.color = "#64748b"; occUnit.textContent = "";
      occWho.textContent = t("Unavailable"); occWhy.textContent = ctx.helpers.errorText(err);
    };
    const _occLoad = async (first) => {
      const prev = _occLast();
      const mine = { at: Date.now(), res: prev.res, busy: true };
      ctx.state._occLast = mine;
      try {
        const res = await ctx.actions.callWS({type:"padspan_ha/occupancy_estimate"});
        if (ctx.state._occLast !== mine) return;
        ctx.state._occLast = { at: mine.at, res, busy: false };
        if (typeof ctx.state._occFill === "function") ctx.state._occFill(res);
      } catch(e) {
        if (ctx.state._occLast !== mine) return;
        ctx.state._occLast = { ...mine, busy: false };
        if (first && !prev.res && typeof ctx.state._occFill === "function") ctx.state._occFill(null, e);
      }
    };
    {
      const last = _occLast();
      if (last.res) _fill(last.res);
      if (!last.busy && (!last.res || Date.now() - last.at >= 30000)) _occLoad(true);
    }
    occCard._padspanPoll = () => {
      const last = _occLast();
      if (occCard.isConnected === false || last.busy || Date.now() - last.at < 30000) return;
      _occLoad(false);
    };
    occCard.setAttribute("data-padspan-poll", "");

    // Click → detail modal
    occCard.addEventListener("click", async () => {
      try {
        const res = await ctx.actions.callWS({type:"padspan_ha/occupancy_estimate"});
        const col = _confColor(res.confidence);
        const ev = res.evidence || {};
        const body = el("div",{style:"max-width:520px"});
        const H = (txt) => el("div",{style:"font-weight:700;font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.04em;margin:12px 0 4px"},txt);

        body.appendChild(el("div",{style:"display:flex;align-items:baseline;gap:10px"},[
          el("div",{style:`font-weight:800;font-size:28px;color:${col}`},String(res.total_estimate)),
          el("div",{},[
            el("div",{style:"font-size:13px;color:#e2e8f0"},res.total_estimate === 1 ? t("person in the building") : t("people in the building")),
            el("div",{style:"font-size:11px;color:#94a3b8"},
              (res.total_low !== res.total_high ? t("possibly {low}–{high}", { low: res.total_low, high: res.total_high }) + " · " : "")
                + t("confidence {level}", { level: ({ high: t("high"), medium: t("medium"), low: t("low") })[res.confidence] || res.confidence })),
          ]),
        ]));

        body.appendChild(H(t("Counted")));
        if (!(res.people || []).length) body.appendChild(el("div",{style:"font-size:12px;color:#64748b"},t("Nobody")));
        for (const p of res.people || []) {
          body.appendChild(el("div",{style:"display:flex;gap:8px;font-size:12px;align-items:baseline;flex-wrap:wrap"},[
            el("span",{style:`color:${p.kind === "known" ? "#52b788" : "#f59e0b"};font-weight:600;min-width:110px`},
              p.name + ((p.aliases || []).length ? ` (${p.aliases.join(", ")})` : "")),
            el("span",{style:"color:#e2e8f0"},(p.room || t("not placed")) + (p.assumed ? " " + t("(assumed)") : "")),
            el("span",{style:"color:#64748b;font-size:11px"},p.via || ""),
          ]));
        }

        if ((res.rooms || []).length) {
          body.appendChild(H(t("Rooms with evidence")));
          const tbl = el("div",{style:"display:grid;grid-template-columns:1fr auto;gap:3px 12px;font-size:11px;align-items:baseline"});
          for (const r of res.rooms) {
            const rc = ctx.helpers.roomColor ? ctx.helpers.roomColor(r.room) : "#5eead4";
            const chips = [];
            if ((r.people || []).length) chips.push(r.people.join(", "));
            if (r.phones) chips.push(tn(r.phones, "{n} phone", "{n} phones"));
            if (r.occupancy) chips.push(t("occupancy"));
            if (r.motion) chips.push(t("motion"));
            tbl.appendChild(el("div",{style:`color:${rc};font-weight:600`},r.room));
            tbl.appendChild(el("div",{style:"color:#94a3b8;text-align:right"},chips.join(" · ")));
          }
          body.appendChild(tbl);
        }

        body.appendChild(H(t("How")));
        const unacc = ev.unaccounted_rooms || [];
        const how = [
          tn(res.known || 0, "{n} known person home", "{n} known people home") +
            ((ev.persons_unlocated || []).length ? " — " + t("{names} not placed by a device", { names: ev.persons_unlocated.join(", ") }) : ""),
          tn(ev.phone_clusters || 0, "{n} unclaimed phone heard", "{n} unclaimed phones heard") +
            (ev.phone_addresses ? " (" + tn(ev.phone_addresses, "{n} rotating address", "{n} rotating addresses") + ")" : ""),
          tn(unacc.length, "{n} sensed room with nobody placed", "{n} sensed rooms with nobody placed") + (unacc.length ? `: ${unacc.join(", ")}` : ""),
          "→ " + tn(res.unknown || 0, "{n} unknown person beyond the known", "{n} unknown people beyond the known"),
        ];
        if ((ev.stuck_sensors || []).length) how.push(t("ignored, held on for over an hour: {list}", { list: ev.stuck_sensors.join(", ") }));
        for (const line of how) body.appendChild(el("div",{style:"font-size:11px;color:#94a3b8;line-height:1.5"},line));

        // Whoever may record a count (and clear its scale): everyone, or only an administrator while Enhanced security
        // is on (ws_occupancy_train, ws_occupancy_scale_clear).
        const canRecord = !(ctx.state.settings?.enhanced_security === true && ctx.hass?.user?.is_admin === false);
        // The day (visitor_log.py).
        const v = res.visitors_24h;
        if (v && Number.isFinite(v.at_least) && Number.isFinite(v.up_to)) {
          const line = (txt) => el("div",{style:"font-size:11px;color:#94a3b8;line-height:1.5"},txt);
          body.appendChild(H(_dayWhen(v)));
          body.appendChild(el("div",{style:"font-weight:800;font-size:20px;color:#5eead4"},_dayBoth(v)));
          body.appendChild(line(t("At least is the most in the building that held for a quarter of an hour, read at the low end of what each device heard stands for ({n} people), so a device waking for a few minutes never sets it and the real number is usually at or above it (a crowd who all carry an iPhone and an Apple Watch can be fewer). It is never below a count you recorded.", { n: v.scale_low }) + " "
            + (Number.isFinite(v.most_at) ? t("The most at once, estimated: about {n} at {time}.", { n: v.most, time: _when(v.most_at) })
              : t("It counts from a quarter of an hour after counting began."))
            + (_byCount(v) ? " " + t("Your count of {count} at {time} is the lower end.", { count: v.counted, time: _when(v.counted_at) }) : "")));
          body.appendChild(line(Number.isFinite(v.total)
            ? t("Up to: your count of {count} who came in all, at {time}, and whoever the count says came after it.", { count: v.total, time: _when(v.total_at) })
            : t("Up to: everyone the count's rises show came (each rise after it fell), read at the high end ({n} people a device). People who leave while others arrive keep the count level, so it does not see them: enter how many came in all below, and your count is the day's number.", { n: v.scale_high })));
          const scaleLine = line(_dayScale(v) + (Number.isFinite(v.background) ? " " + t("The house's own phones and watches nobody claims (about {n} at its quiet times) are taken off first.", { n: Math.round(v.background) }) : ""));
          body.appendChild(scaleLine);
          // A count's scale, seen and undone in one place, by whoever may record a count.
          if (v.scale_by && canRecord) {
            const undo = el("button",{class:"btn",style:"width:auto;padding:3px 12px;font-size:11px;margin:4px 0"});
            undo.textContent = t("Use the default again");
            undo.addEventListener("click", async () => {
              undo.disabled = true;
              try {
                await ctx.actions.callWS({type:"padspan_ha/occupancy_scale_clear"});
                ctx.toast(t("Each phone or watch heard stands for the default number of people again."));
                undo.remove();
              } catch(e) {
                ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e) }));
                undo.disabled = false;
              }
            });
            body.appendChild(undo);
          }
          const kn = v.known || [];
          body.appendChild(el("div",{style:"font-size:11px;color:#94a3b8;line-height:1.5"},
            tn(kn.length, "{n} known person", "{n} known people") + (kn.length ? ": " + kn.join(", ") : "")));
        }

        if ((ev.things_seen || []).length) {
          body.appendChild(H(t("Seen, not people ({n})", { n: ev.things_seen.length })));
          body.appendChild(el("div",{style:"font-size:11px;color:#64748b;line-height:1.5"},
            ev.things_seen.map(th => th.label + (th.room ? ` · ${th.room}` : "")).join("  •  ")));
        }

        body.appendChild(el("div",{style:"margin-top:12px;font-size:10px;color:#64748b"},
          t("Training: {n} obs · Hybrid: {state}", { n: res.training_count, state: res.hybrid_enabled === false ? t("off") : t("on") })));

        // Training input. Refused to a non-admin while Enhanced security is on (ws_occupancy_train): not offered then.
        if (canRecord) {
        body.appendChild(el("div",{style:"margin-top:12px;padding-top:12px;border-top:1px solid #1b3526"}));
        body.appendChild(el("div",{style:"font-weight:700;font-size:12px;color:#5eead4;margin-bottom:6px"},"🎯 " + t("Record the real count")));
        body.appendChild(el("div",{style:"font-size:11px;color:#94a3b8;margin-bottom:8px"},
          t("Enter how many people are actually in the building right now. It is stored beside what the estimate said, so the two can be compared.")));
        const trainRow = el("div",{style:"display:flex;align-items:center;gap:8px"});
        const trainInput = document.createElement("input");
        trainInput.type="number";trainInput.min="0";trainInput.max="500";trainInput.step="1";
        trainInput.placeholder=t("people");
        trainInput.style.cssText="width:80px;padding:4px 8px;border:1px solid #2d4a38;border-radius:4px;background:#1b3526;color:#e2e8f0;font-size:12px";
        trainRow.appendChild(el("span",{style:"font-size:11px;color:#94a3b8"},t("Actual count:")));
        trainRow.appendChild(trainInput);
        const trainBtn = el("button",{class:"btn save-pulse",style:"width:auto;padding:4px 14px;font-size:11px"});
        trainBtn.textContent = "💾 " + t("Save");
        trainBtn.addEventListener("click", async () => {
          const v = parseInt(trainInput.value);
          if (isNaN(v) || v < 0) { ctx.toast(t("Enter a valid count")); return; }
          trainBtn.disabled = true; trainBtn.textContent = t("Saving…"); trainBtn.classList.remove("save-pulse");
          try {
            const tr = await ctx.actions.callWS({type:"padspan_ha/occupancy_train",actual_count:v});
            ctx.toast(t("Saved: actual {actual}, estimate said {est} ({n} observations)", { actual: v, est: tr.observation.estimated, n: tr.total_observations }));
            // While different people are counted, whether the count now scales it (ws_occupancy_train's scale_note).
            const note = tr.scale_note === "scales"
              ? t("It now scales the count: each phone or watch heard beyond the house's own stands for {n} people.", { n: tr.observation.scale })
              : tr.scale_note === "few" ? t("It does not scale the count: fewer than {n} phones and watches were heard beyond the house's own then.", { n: tr.scale_min_devices })
              : tr.scale_note === "low" ? t("It does not scale the count: it is no more than the known people and the house's own already make.")
              : tr.scale_note === "none" ? t("It does not scale the count: PadSpan had no count of its own near that moment.") : null;
            if (note) ctx.toast(note);
            trainBtn.textContent = "✔ " + t("Saved");
          } catch(e) {
            ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }));
            trainBtn.disabled=false; trainBtn.textContent=t("Save"); trainBtn.classList.add("save-pulse");
          }
        });
        trainRow.appendChild(trainBtn);
        body.appendChild(trainRow);
        // How many came in all (visitor_log.py), while different people are counted: the day's own number, never a
        // scale (only a count of how many are here now scales the count).
        if (res.visitors_24h) {
          body.appendChild(el("div",{style:"font-size:11px;color:#94a3b8;margin:10px 0 8px"},
            t("After an event: how many different people came in all. It becomes today's number; only a count of how many are here now scales the count.")));
          const cameRow = el("div",{style:"display:flex;align-items:center;gap:8px"});
          const cameInput = document.createElement("input");
          cameInput.type="number";cameInput.min="0";cameInput.max="1000";cameInput.step="1";
          cameInput.placeholder=t("people");
          cameInput.style.cssText=trainInput.style.cssText;
          cameRow.appendChild(el("span",{style:"font-size:11px;color:#94a3b8"},t("Came in all:")));
          cameRow.appendChild(cameInput);
          const cameBtn = el("button",{class:"btn",style:"width:auto;padding:4px 14px;font-size:11px"});
          cameBtn.textContent = "💾 " + t("Save");
          cameBtn.addEventListener("click", async () => {
            const v = parseInt(cameInput.value);
            if (isNaN(v) || v < 0) { ctx.toast(t("Enter a valid count")); return; }
            cameBtn.disabled = true; cameBtn.textContent = t("Saving…");
            try {
              await ctx.actions.callWS({type:"padspan_ha/occupancy_train",actual_count:v,came:true});
              ctx.toast(t("Saved: {n} came in all", { n: v }));
              cameBtn.textContent = "✔ " + t("Saved");
            } catch(e) {
              ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }));
              cameBtn.disabled=false; cameBtn.textContent=t("Save");
            }
          });
          cameRow.appendChild(cameBtn);
          body.appendChild(cameRow);
        }
        }

        ctx.actions.openModal(t("People in building"), body, res.hybrid_enabled === false ? t("Phones only — hybrid counting is off") : t("People, not devices"));
      } catch(e) {
        ctx.toast(t("Failed to load occupancy: {why}", { why: ctx.helpers.errorText(e) }));
      }
    });
  }

  // Put occupancy + companion on the same row to save vertical space; Positioning Diagnostics stacked over Track Your
  // Phone in its right cell (it had a row of its own above, with no gap under it).
  const _topRow = el("div",{class:"grid-2",style:"margin-bottom:10px"});
  // occCard was already appended to section — remove and re-add to row
  if (occCard.parentNode) occCard.parentNode.removeChild(occCard);
  _topRow.appendChild(occCard);
  companionCard.style.marginBottom = "0";
  diagPanel.style.marginBottom = "0";
  companionCard.style.flex = "1 1 auto";
  _topRow.appendChild(el("div",{"data-ov-side":"",style:"display:flex;flex-direction:column;gap:8px;min-width:0"},[diagPanel, companionCard]));
  section.appendChild(_topRow);
  if (ovWall) {
    // The wall (panel.js _ovWallOn): the map as large as the screen allows, People in building and the counts in a
    // column beside it at the wall's scale (styles.css .ov-wall); the title, the cards that set things up and the
    // counts' list buttons stay off it.
    occCard.style.marginBottom = "0";
    return el("section",{class:"ov-wall"},[
      mapEl ? el("div",{class:"ov-wall-map"},[mapEl]) : null,
      el("div",{class:"ov-wall-side"},[whosWhere, occCard, grid].filter(Boolean)),
    ].filter(Boolean));
  }
  if(mapEl) section.appendChild(mapEl);
  section.appendChild(grid);
  return section;
}
