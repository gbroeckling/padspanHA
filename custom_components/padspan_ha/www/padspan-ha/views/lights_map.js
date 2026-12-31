// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// THE shared Lights view — data pipeline, map card (controls + iso SVG) and
// light index table used by BOTH the Lights sidebar panel and the
// Mapping → Lights tab. The sidebar DISPLAYS the house-lights representation;
// the Mapping tab BUILDS it — so the two must show the identical map: same
// maps, same rooms, same hexes, same codes, same controls, same table.
// Everything either view renders comes from here; the hosts differ only in
// what an interaction does (sidebar: control the light — tab: place it).

const { buildIsoSVG, shapeSvg, fabricFrame, floorIdAtLevel, floorNameAtLevel, sampleSceneField, pointInPolygon, offsetPolygonInward,
        lightClassOf, SHOWCASE_THEMES, AUTOMORPH_STYLE_LABELS, barrierNoReading,
        isOutdoorFloorId, relayBeacons, LAYER_PAL } =
  await import(`./iso_lights.js${new URL(import.meta.url).search}`);
const { assignLightCodes, resolveLightShape, LIGHT_SHAPES, LIGHT_TYPE_OVERRIDES, lightShapes, lightTypeOverrides,
        TEMP_BORDER, healthOf,
        AIR_QUALITY_CLASSES, AIR_BORDER, airQualityBadness, airQualityWord, isAirQualityEntity,
        classBorder, isControllable, hasFixedGlyph, isAtlasEntity, inWholeHousePresets, castsLight, deviceClassOf, emergencyWord, emergencyKind, openingOpen, coverPercent,
        floodLatchActive, floodAlarming, reportedAt, readingFresh, readingWindowMs } =
  await import(`./light_codes.js${new URL(import.meta.url).search}`);
const { tierAtLeast, addonAllowed, addonGate, addonPrice, addonOfferSeen, ADDONS_URL, vacuumAllowed, placementTier, house3dTier, tipUsed,
        ATLAS_LAYOUTS, atlasLayoutOf } =
  await import(`./editions.js${new URL(import.meta.url).search}`);
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own (tests copy this file
// alone), the English with its {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
// Atlas outdoor weather (atlas_weather.js). Optional: a module that fails to
// load must not take the house map with it — the map just has no weather.
const WX = await import(`./atlas_weather.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: atlas_weather failed to load", err); return null; });
// The sidebar as a screen (atlas_screen.js): the map alone, full screen, a
// double-tap on a room. Optional too: missing, the map is as it always was.
const SCREEN = await import(`./atlas_screen.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: atlas_screen failed to load", err); return null; });
// The words a toast shows for a failure (ui_error.js errorText): PadSpan's own
// sentence as it is, a plain line for a lost connection and the like.
const UI_ERROR = await import(`./ui_error.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: ui_error failed to load", err); return null; });
const errorText = (e) => (UI_ERROR && UI_ERROR.errorText) ? UI_ERROR.errorText(e)
  : String((e && (e.message || e.code)) || e);
// How big the house is drawn on a wall (atlas_fit.js: the rule, the measure, and why a saved spacing could never do
// it). Optional: missing, a wall draws with the saved spacing as it did.
const FIT = await import(`./atlas_fit.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: atlas_fit failed to load", err); return null; });
// The drawing's looping marks (pools, air bars, motion rings) counted from the page's clock once drawn
// (iso_motion.js keepLoopPhase). Optional: missing, each starts its cycle where it is put in.
const MOTION = await import(`./iso_motion.js${new URL(import.meta.url).search}`).catch(() => null);
// Escape, Tab and the focus for the cards and sheets below (dialog_keys.js):
// Escape does what ✕ does, Tab stays in the card, and the focus goes back to
// what opened it. Optional: missing, they close with ✕ or a tap outside, as before.
const KEYS = await import(`./dialog_keys.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: dialog_keys failed to load", err); return null; });
const _holdKeys = (box, o) => (KEYS ? KEYS.holdKeys(box, o) : () => {});
// The maps' shared wheel zoom (pan_zoom.js wheelZoom): ctrl or ⌘ + the wheel, stepped by how far it turned.
const PZ = await import(`./pan_zoom.js${new URL(import.meta.url).search}`).catch(() => null);
let _wheelCounted = false;          // the opt-in report's atlas_zoom:wheel, once a page load
// What a word or sign laid over the map must never cover: a control of the map's, flat or 3D (the rail, the alarm's
// dial and its label, Live Aboard's compass, ⋯, Rooms ▾ and its chips, its People and Motion line, its 44 px bar and each
// group on it, its cards, the robovac's corner, the visitors, the scene row, ⛶), the Vacation banner and a wall's alert
// bar. Not what is inside a drawer: a drawer lies over everything for a moment.
const _AVOID = "button,select,input,[role=button],.lv-emerg-dial,.lv-emerg-label.on,.lv-vacation,.lv-alertbar,.la3d-chiprow > *,"
  + ".la3d-mchip,.la3d-pchip,.la3d-rchips > *,.la3d-compass,.la3d-more,.la3d-bar > *,.la3d-card,.la3d-hud,"
  + ".ps-robot-atlas,.ps-visitors-atlas,.psc-tile,.psc-new,.lv-railword";
/** The first place, of `places` ([x, y] screen points, in order), where a w x h box lies inside `area` and covers none of
 *  `card`'s controls (_AVOID) but those inside `self`; null when there is none. One rule for every overlay. */
function _freePlace(card, self, w, h, area, places, avoid = _AVOID){
  const gap = 6, hit = [];
  // Live Aboard's view, wherever it is (full screen moves it out of the card to the top of the page).
  const la = card.querySelector(".la3d") || (card.getRootNode && card.getRootNode().querySelector ? card.getRootNode().querySelector(".la3d") : null);
  const all = [...card.querySelectorAll(avoid), ...(la && !card.contains(la) ? la.querySelectorAll(avoid) : [])];
  for (const n of all) {
    if (self && (self === n || self.contains(n))) continue;
    if (n.closest && (n.closest(".lv-drawer") || n.closest("svg"))) continue;
    const r = n.getBoundingClientRect();
    if (!(r.width > 0) || !(r.height > 0)) continue;
    // Faded is still there (a wall's idle fade: its controls come back on a touch); hidden is not.
    const cs = getComputedStyle(n);
    if (cs.visibility === "hidden" || cs.display === "none") continue;
    hit.push(r);
  }
  for (const [x, y] of places) {
    if (x < area.left || y < area.top || x + w > area.right || y + h > area.bottom) continue;
    if (!hit.some(r => x < r.right + gap && x + w > r.left - gap && y < r.bottom + gap && y + h > r.top - gap)) return [x, y];
  }
  return null;
}
// The one way a card or sheet is put up and closed (dialog_keys.js showCard, closeButton): inside the Atlas page where
// it is open (a wall's scale, turn and full screen reach it), the same ✕, a tap outside, Escape, the focus back.
// Without the module, on the body as before, closed by a tap on its backdrop.
const _showCard = (box, o) => {
  if (KEYS) return KEYS.showCard(box, o);
  if (!(o.overlay || box).isConnected) globalThis.document.body.appendChild(o.overlay || box);
  if (o.overlay && o.close) o.overlay.addEventListener("click", e => { if (e.target === o.overlay) o.close(); });
  return () => {};
};
const _closeX = (close, style) => {
  if (KEYS) return KEYS.closeButton(close);
  const x = document.createElement("button");
  x.type = "button"; x.textContent = "✕"; x.title = t("Close"); x.setAttribute("aria-label", t("Close"));
  if (style) x.style.cssText = style;
  x.addEventListener("click", (e) => { e.stopPropagation(); close(); });
  return x;
};
// The arrangement for a house on a stage, worked out once per model and stage shape (about 30 ms for three floors).
const _fitMemo = new WeakMap();
function _wallLayout(host, floors){
  if (!FIT || !host.model || typeof host.model !== "object") return null;
  const st = typeof host.wallStage === "function" ? host.wallStage() : [window.innerWidth || 0, window.innerHeight || 0];
  const w = Math.round(st[0] || 0), h = Math.round(st[1] || 0);
  if (!(w > 0) || !(h > 0)) return null;
  const key = `${w}x${h}`, had = _fitMemo.get(host.model);
  if (had && had.key === key && had.floors === floors) return had.fit;
  let fit = null;
  try {
    const shapes = FIT.floorShapes(fabricFrame(host.model, floors, 0, 0), 0, 0);
    if (shapes.length >= 2) fit = FIT.bestLayout(shapes, w, h);
  } catch (err) { console.warn("PadSpan: the wall's floors could not be arranged for this screen", err); fit = null; }
  _fitMemo.set(host.model, { key, floors, fit });
  return fit;
}
// Puzzle pieces (atlas_fit.puzzleLayoutAsync): worked out in slices, never in one go (a few seconds for three floors),
// once per house and stage size; kept by the screen (localStorage) so it opens with them at once next time. Until it
// is ready the floors stand as they do without it, then the map is drawn again.
const _PUZZLE_KEEP = "padspan_puzzle_v2";   // v2: slanted, leaning pieces (2026-12-08); a v1 arrangement is worked out again
const _puzzleMemo = new Map();          // key -> {fit} | {pending: Promise}
let _puzzleStage = null;                 // the stage the last drawing fitted to (a card drawn again has a new one)
const _hashOf = (str) => { let h = 2166136261; for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36); };
function _puzzleKey(host, floors, w, h){
  const m = host.model || {};
  return `${_hashOf(JSON.stringify([m.room_geometry_m || {}, m.floor_elevations || {}, (floors || []).map(f => [f.id, f.level, f.name])]))}|${Math.round(w)}x${Math.round(h)}`;
}
function _puzzleLayout(host, floors, w, h, redraw, keepOut = null){
  if (!FIT || typeof FIT.puzzleLayoutAsync !== "function" || !host.model || typeof host.model !== "object" || !(w > 0) || !(h > 0)) return null;
  const key = _puzzleKey(host, floors, w, h), had = _puzzleMemo.get(key);
  if (had && had.fit !== undefined) return had.fit;
  if (!had) {
    // Up to four kept (newest first): a screen draws at a second size while it opens, and one kept would be the wrong one.
    const keptList = () => { try { const k = JSON.parse(localStorage.getItem(_PUZZLE_KEEP) || "null"); return Array.isArray(k) ? k.filter(e => e && e.key && e.fit && e.fit.place) : []; } catch (_) { return []; } };
    const hit = keptList().find(e => e.key === key);
    if (hit) { _puzzleMemo.set(key, { fit: hit.fit }); return hit.fit; }
    const model = host.model, frameAt = (place) => fabricFrame(model, floors, 0, 0, 0, place);
    let names = {};
    try { const f0 = frameAt(null); for (const z of f0.levels) names[z] = floorNameAtLevel(f0, model, floors, z) || ""; } catch (_) { names = {}; }
    const pending = FIT.puzzleLayoutAsync(frameAt, w, h, { names, keepOut }).then((fit) => {
      _puzzleMemo.set(key, { fit: fit || null });
      if (fit) { try { localStorage.setItem(_PUZZLE_KEEP, JSON.stringify([{ key, fit }, ...keptList().filter(e => e.key !== key)].slice(0, 4))); } catch (_) { /* full: worked out again next time */ } }
      if (typeof redraw === "function") redraw();
    }, (err) => { console.warn("PadSpan: the floors could not be fitted together as puzzle pieces", err); _puzzleMemo.set(key, { fit: null }); });
    _puzzleMemo.set(key, { pending });
  }
  return null;
}
/** The drawing with room kept at its right for what stands over the map there (the regrouped Atlas's edge column,
 *  review C-1: on the owner's wall it lay over a puzzle piece and 4 of 73 lights): its frame (the viewBox, and its
 *  ground) widened on the right, so the house, fitted as ever (applyZoom), ends `px` short of the stage's right edge.
 *  The stage and the drawing's own styles stay as they are. w, h: the stage (px); wall: drawn as wide or as tall as
 *  the stage lets it (applyZoom's wallW), else as wide. A drawing with no viewBox comes back as it was. */
export function padRight(svgStr, px, w, h, wall){
  const m = /viewBox="(-?[\d.]+(?:e-?\d+)?) (-?[\d.]+(?:e-?\d+)?) ([\d.]+(?:e-?\d+)?) ([\d.]+(?:e-?\d+)?)"/.exec(svgStr);
  if (!m || !(px > 0) || !(w > px)) return svgStr;
  const vw = Number(m[3]), vh = Number(m[4]);
  if (!(vw > 0) || !(vh > 0)) return svgStr;
  const a = vw / vh;
  // The share of the drawing's width kept free: px of the stage's width, or, where a wall draws it as tall as the stage
  // with room to spare beside it, px of the drawing's own (centred, the house then ends px short of the edge).
  const f = wall && h > 0 && h * a + px <= w ? px / (h * a + px) : px / w;
  const vw2 = String(Math.round((vw / (1 - f)) * 100) / 100);
  return svgStr.replace(m[0], `viewBox="${m[1]} ${m[2]} ${vw2} ${m[4]}"`)
    .replace(`<rect x="${m[1]}" y="${m[2]}" width="${m[3]}"`, `<rect x="${m[1]}" y="${m[2]}" width="${vw2}"`);
}
/** A wall's floors arranged for its own shape, written into the card's view: true when that changed the view. ONLY where
 *  the screen asks for it (host.wallArrange === true: the wall's link carries ?arrange=1). The owner, 2026-11-19, an
 *  hour after it shipped as every wall's default: the floors belong one on top of the other, as saved; stepped
 *  sideways they "screw up the multi floor viewing". So a wall draws with the saved Spacing and L/R unless told
 *  otherwise, and never while someone has moved either by hand here (view.fitByHand). */
function _fitWall(host, view, floors){
  if (view.fitByHand || host.wallArrange !== true) { view.fitted = false; return false; }
  const fit = _wallLayout(host, floors);
  if (!fit) return false;
  const changed = view.floorGap !== fit.floorGap || view.horizGap !== fit.horizGap;
  view.floorGap = fit.floorGap; view.horizGap = fit.horizGap; view.fitted = true;
  return changed;
}
// A power team on the map (power_team_card.js): its wall dimmer, its bulbs and its own light are one thing — a tap
// switches the team, a drag dims it, a hold opens the team's card. Optional: missing, each is the light it is.
const TEAM = await import(`./power_team_card.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: power_team_card failed to load", err); return null; });
const _teamOf = (states, eid) => (TEAM ? TEAM.teamOf(states, eid) : null);
const _track = (hass, word) => { try { Promise.resolve(hass.callWS({ type: "padspan_ha/telemetry_event", event: word })).catch(() => {}); } catch (_) { /* no report */ } };
// The same Zigbee device in ZHA and Zigbee2MQTT (zigbee_twins.js): the duplicate copy
// stays off the map and out of the index unless it is placed. Optional, as the others are.
const TW = await import(`./zigbee_twins.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: zigbee_twins failed to load", err); return null; });
// The scene row under the map and in Live Aboard (scene_row.js). Optional:
// missing, the map is as it always was, with no row.
const SCENES = await import(`./scene_row.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: scene_row failed to load", err); return null; });
// Live Aboard's ⋯ "Show on this screen" list (live_aboard_show.js), also on
// the flat Map of the Atlas tab and its walls: loaded at the first press of ⋯
// (or at once where the screen already has a tick of its own, for ⋯'s dot),
// so a card nobody touches loads nothing it did not before.
let _showList = null, _showLoading = null;
// The regrouped arrangement (views/atlas_homes.js): asked for only where a screen shows it (host.layoutHomes), its
// page drawn again once it is in (host.homesReady). Never asked for otherwise. Until it is in, and if it never comes,
// the screen has the rail layout's controls, which need nothing more (buildLightsMapCard's HOMES): a page is never
// without controls (review D-1: a kiosk wall with no floors, zoom or Layers until someone reloaded it). A file that did
// not arrive is said once and counted once a page load, and asked for again by itself as the 3D code is (_laHealDue: a
// wait, doubled at each try, a few tries a page load), under a new address (_retryQ: a browser keeps a module that
// failed as failed); what it imports of the panel's it asks for under the page's stamp.
let _HOMES = null, _homesLoading = null, _homesFailed = false, _homesTry = 0, _homesSaid = false;
export const homesModule = (host = null) => {
  const count = host && typeof host.count === "function" ? host.count : null;
  if (!_homesLoading) _homesLoading = import(`./atlas_homes.js${_retryQ(_homesTry)}`)
    .then(m => { _HOMES = m; if (_homesTry) _laSay(count, "atlas_homes_retry:load:ok"); return m; }, err => {
      console.warn("PadSpan: atlas_homes failed to load", err);
      _homesLoading = null;
      _homesFailed = true;
      if (_homesTry) _laSay(count, "atlas_homes_retry:load:fail");
      if (!_homesSaid) {
        _homesSaid = true;
        _laSay(count, "atlas_homes_fallback:load");
        try { if (host && typeof host.toast === "function") host.toast(t("The regrouped controls didn't arrive. Showing the icon rail's until they do."), true); } catch (_) { /* said in the console */ }
      }
      return null;
    });
  if (host && typeof host.homesReady === "function") _homesLoading.then((m) => { if (m) host.homesReady(); });
  return _homesLoading;
};
/** A screen asking for the arrangement, at each drawing (a poll, a render): its file asked for if it is neither in nor
 *  on its way; one that failed, again only once its wait is over (_laHealDue, the 3D code's own rule). */
function _homesAsk(host){
  if (_HOMES || _homesLoading) return;
  if (_homesFailed) {
    if (!_laHealDue("homes", "load")) return;
    _homesFailed = false;
    _homesTry++;
  }
  homesModule(host);
}
const _loadShowList = () => _showLoading || (_showLoading = import(`./live_aboard_show.js${new URL(import.meta.url).search}`)
  .then(m => (_showList = m), err => { console.warn("PadSpan: live_aboard_show failed to load", err); _showLoading = null; return null; }));

// ── What a tier is shown ─────────────────────────────────────────────────────
// Below `bright` — PadSpan HA with no key, PadSpan Bright with no key — the
// lights map is rooms, floors and one default marker per light, clustered at
// its room centre. Placement, fixture shape, size and rotation, the W-series
// (WLED) distinction, Showcase, Fit room and Hide untouched are what a key
// buys: PadSpan Bright Pro or PadSpan Pro, one ladder (editions.js).
//
// This is a READ-TIME override of the inputs the renderer is handed. It
// copies; it never writes. Every placement a house already built stays in the
// fabric byte for byte and comes straight back the moment a key is entered —
// tests/test_lights_free_gate.py holds both functions below to that. Built as
// a filter on STORED data instead, a lapsed licence would delete a weekend's
// work; that is the one way this must never be done.
//
// An unknown or missing tier is free — the safe side. Both hosts pass the
// tier the backend computed (settings.tier); nothing here re-derives it.
export const LIGHTING_TIER = "bright";
export const lightingUnlocked = (tier) => tierAtLeast(tier, LIGHTING_TIER);
// The add-ons (editions.js ADDONS; the owner, 2026-11-25): each host hands the
// ones this install may use as host.addons (settings.addons_licensed) beside
// host.tier, and every add-on gate here asks this, the one way: PadSpan Pro
// has them all (editions.js addonAllowed).
export const hostAddon = (host, name) => addonAllowed({ tier: host && host.tier, addons_licensed: host && host.addons }, name);
// The light design tools (the owner, 2026-11-25): WLED's Advanced tab, the
// fixture shapes (and the W- and P-series strips), the type override,
// Automorph, Scene, Ripple, Light spread, Fit room and Hide untouched. Bright
// or Pro as before, or the Advanced smart lighting add-on. `who`: a host
// ({tier, addons}), or a tier alone (no add-ons).
export const designUnlocked = (who) => {
  const w = who && typeof who === "object" ? who : { tier: who };
  return lightingUnlocked(w.tier) || hostAddon(w, "lighting");
};
// The robot vacuum's features (editions.js vacuumAllowed): everyone's until the backend says the Robot vacuum add-on
// is on sale (host.addonsOnSale, settings.addons_on_sale), then Pro, the add-on or a Bright key.
export const hostVacuum = (host) => vacuumAllowed({ tier: host && host.tier, addons_licensed: host && host.addons,
  addons_on_sale: host && host.addonsOnSale });

/**
 * The host as the tier sees it. Bright or Pro: the host untouched. Below:
 *   placement (Bright or Pro alone): the fabric's light positions withheld
 *     (every light clusters in its room), the placement queue with them;
 *   the light design tools (designUnlocked: Fit room, Light spread,
 *     Automorph, Scene, Ripple, Hide untouched, the type override): only with
 *     the Advanced smart lighting add-on;
 *   Showcase: with the Looks pack, or as the stage Advanced smart lighting's
 *     Fit room, Light spread, Scene and Ripple draw on; its themes, the West
 *     Coast Forest and the Look presets are the Looks pack's alone (Classic
 *     without it).
 * The host's own objects are never mutated — the model is shallow-copied
 * with a fresh, empty light_positions_m.
 */
export function lightsHostForTier(host){
  if (lightingUnlocked(host.tier)) return host;
  const looks = hostAddon(host, "looks"), design = hostAddon(host, "lighting");
  // Placement alone moved down the ladder (editions.js placementTier,
  // host.freeBasics): each device where it was placed, drawn as the default
  // marker (its stored looks withheld, as below), and the placement queue
  // and the unplaced chips as a paid map has them.
  const place = tierAtLeast(host.tier, placementTier(host.freeBasics));
  return {
    ...host,
    model: host.model ? { ...host.model, light_positions_m: place ? placesOnly(host.model.light_positions_m) : {} } : host.model,
    // Placement is paid, so the placement queue is too. And at free EVERY
    // light is unplaced by construction — collapsing the piles would turn
    // the free map into a row of "N unplaced" chips with no lights on it.
    onPlaceRow: place ? host.onPlaceRow : null, placeQueue: place ? host.placeQueue : null,
    collapseUnplaced: place ? host.collapseUnplaced : false,
    ...(looks || design ? {} : { showcase: false, onShowcase: null }),
    ...(looks ? {} : { showcaseTheme: "classic", onShowcaseTheme: null, showcasePresets: [],
                       lookValues: null, onApplyPreset: null }),
    ...(design ? {} : {
      fitRooms: false, onFitRooms: null,
      hideUntouched: false, untouchedCount: 0, onHideUntouched: null, hiddenEidsMap: host.hiddenEids,
      onTypeOverride: null, typeOverrides: {},
      isolux: false, onIsolux: null,
      automorph: false, onAutomorph: null, automorphRoomPct: 0, onAutomorphRoomPct: null,
      automorphHardness: 0, onAutomorphHardness: null,
      automorphStyle: "glow", onAutomorphStyle: null,
      automorphSubtlety: 0, onAutomorphSubtlety: null,
      sceneName: null, onScene: null, onSceneAngle: null, onSceneApply: null,
      rippleArmed: false, onRipple: null, onRippleFire: null,
    }),
  };
}
/** Placement records with where each device is and nothing of its looks (a
 *  copy; the stored records are never touched): what a map with placement
 *  but not the lighting tier draws from. */
export function placesOnly(positions){
  const out = {};
  for (const [eid, p] of Object.entries(positions || {})) {
    if (!p || typeof p !== "object") continue;
    const q = { x_m: p.x_m, y_m: p.y_m, floor_id: p.floor_id };
    if (p.z_m !== undefined) q.z_m = p.z_m;
    if (p.source !== undefined) q.source = p.source;
    out[eid] = q;
  }
  return out;
}

// ── Spatial scenes ───────────────────────────────────────────────────────────
// A scene is a colour FIELD across the floor, not a list: each fixture takes
// the field's colour at its own metres (sampleSceneField in iso_lights.js —
// preview and apply share it, so the map never promises a colour the lights
// don't get). Stops run along the field's angle, whole-floor.
export const SCENE_FIELDS = {
  Sunset: { stops: [[255,147,41],[255,94,58],[64,78,160]] },
  Dusk:   { stops: [[120,140,255],[70,80,160],[25,30,70]] },
  Ember:  { stops: [[255,120,30],[210,60,25],[120,20,40]] },
  Ocean:  { stops: [[40,200,190],[30,120,200],[20,60,140]] },
};
export const SCENE_NAMES = Object.keys(SCENE_FIELDS);
export function sceneFieldFor(name, angleDeg){
  const f = SCENE_FIELDS[name];
  return f ? { stops: f.stops, angleDeg: Number(angleDeg)||0 } : null;
}

// ── Last dimmed level ────────────────────────────────────────────────────────
// HA drops the `brightness` attribute the moment a light turns off, so "turn
// it back on at the level it was dimmed to" needs a memory. gatherLights
// records every ON light's brightness as it passes; the toggle paths read it
// back when switching off→on. Best-effort persisted so it survives a reload;
// everything is guarded because this module also runs under node in tests
// and localStorage can be absent or full.
const _LAST_BRI_KEY = "padspan_ha_last_bri";
let _lastBri = null;
function _briStore(){
  if (_lastBri) return _lastBri;
  _lastBri = {};
  try { Object.assign(_lastBri, JSON.parse(localStorage.getItem(_LAST_BRI_KEY) || "{}")); } catch (_) {}
  return _lastBri;
}
function _recordBrightness(eid, bri){
  const s = _briStore();
  if (s[eid] === bri) return;
  s[eid] = bri;
  try { localStorage.setItem(_LAST_BRI_KEY, JSON.stringify(s)); } catch (_) {}
}
export function lastBrightness(eid){
  const v = _briStore()[eid];
  return typeof v === "number" && v >= 1 && v <= 255 ? v : null;
}

// ── Optimistic state ─────────────────────────────────────────────────────────
// A tap flips the marker NOW and the map reconciles on the next state. Waiting
// for HA's round-trip (Zigbee, Z-Wave, a cloud bulb) reads as a missed tap and
// invites a second one that undoes the first. The overlay is a short-lived
// claim: it wins over the reported state until HA agrees with it or it times
// out, whichever first — so a bulb that never answered falls back to the
// truth by itself, and a host that saw the service call FAIL clears it at
// once (and shakes the marker). Module-level like the brightness memory, so
// both views agree on what was just pressed.
const _optimistic = new Map();   // eid -> { state, until }
export const OPTIMISTIC_TTL_MS = 2500;
export function setOptimistic(eid, state, now = Date.now()){
  _optimistic.set(eid, { state, until: now + OPTIMISTIC_TTL_MS });
}
export function clearOptimistic(eid){ _optimistic.delete(eid); }
// The state a light should be DRAWN in: the claim while it stands, otherwise
// what HA reports. Reconciles (drops the claim) the moment HA catches up.
export function effectiveState(eid, reported, now = Date.now()){
  const o = _optimistic.get(eid);
  if (!o) return { state: reported, optimistic: false };
  if (o.until < now || reported === o.state) { _optimistic.delete(eid); return { state: reported, optimistic: false }; }
  return { state: o.state, optimistic: true };
}

// ── Exact look: WLED devices PadSpan runs ────────────────────────────────────
// 2026-09-27: "an exact, durable on/off that reproduces complex 5-6
// channel strings 100% every time". A WLED device switched to PadSpan
// (wled_exact.py) is turned on and off through padspan_ha/wled_power — its
// whole remembered look, one command per device, or per team PadSpan runs —
// never through HA's light services, whose partial writes are why the same
// "on" came up different. The list is padspan_ha/wled_exact_list: empty
// without the licence (and kept as it was on an error), so every path below
// then makes the plain HA call it always made. Module-level like the
// optimistic claims, so both hosts route alike.
const EXACT_TTL_MS = 60000;
const _exact = { byEid: new Map(), sig: "[]", at: -Infinity, loading: null, again: false };

// devices: wled_exact_list's [{device_id, name, main, lights: {eid: "main"|seg}, team_id, look_bri}].
// True when what PadSpan runs changed.
export function setExactDevices(devices){
  const list = Array.isArray(devices) ? devices.filter(d => d && d.device_id && d.lights && typeof d.lights === "object") : [];
  const sig = JSON.stringify(list);
  if (sig === _exact.sig) return false;
  _exact.sig = sig;
  _exact.byEid = new Map();
  const groups = new Map();
  for (const d of list) {
    const eids = Object.keys(d.lights).filter(e => e.startsWith("light."));
    const segs = eids.filter(e => d.lights[e] !== "main");
    // What the device IS on/off: its main light, or its only segment light.
    const master = (d.main && eids.includes(d.main)) ? d.main : (segs.length === 1 ? segs[0] : null);
    const key = d.team_id ? `team:${d.team_id}` : `device:${d.device_id}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(...eids);
    const entry = { device_id: d.device_id, name: d.name || d.device_id, eids, master, key,
                    lookBri: Number(d.look_bri) || null, group: groups.get(key) };
    for (const e of eids) _exact.byEid.set(e, entry);
  }
  return true;
}
export function exactDeviceOf(eid){ return _exact.byEid.get(eid) || null; }
export function isExactEntity(eid){ return _exact.byEid.has(eid); }

// Both hosts call this on render: at most one fetch a minute, or at once
// with force (the Advanced tab switched a device). onChange: re-render.
export function ensureExactDevices(hass, onChange, { force = false } = {}){
  if (!hass || typeof hass.callWS !== "function") return null;
  if (_exact.loading) { if (force) _exact.again = true; return _exact.loading; }
  if (!force && Date.now() - _exact.at < EXACT_TTL_MS) return null;
  _exact.at = Date.now();
  _exact.loading = (async () => {
    let changed = false;
    try { const r = await hass.callWS({ type: "padspan_ha/wled_exact_list" }); changed = setExactDevices(r && r.devices); }
    catch (_) { /* kept as it was; asked again after the TTL */ }
    _exact.loading = null;
    if (changed && onChange) onChange();
    if (_exact.again) { _exact.again = false; await ensureExactDevices(hass, onChange, { force: true }); }
  })();
  return _exact.loading;
}

// The state a light of an exact device is drawn and toggled from. HA's WLED
// segment light reads "on" from its segment flag alone while a main light
// exists — a lit marker on a dark strip (Far West) — so every light of the
// device follows the device's own on/off.
function _exactReported(states, eid){
  const d = _exact.byEid.get(eid);
  const m = d && d.master && states ? states[d.master] : null;
  if (m && (m.state === "on" || m.state === "off")) return m.state;
  return states && states[eid] ? states[eid].state : undefined;
}
function _exactBrightness(states, d){
  const m = d.master && states ? states[d.master] : null;
  return m && m.state === "on" && typeof m.attributes?.brightness === "number" ? m.attributes.brightness : null;
}

// On (with the look) or off, through the one backend path. Returns what
// went wrong, in plain words — the Atlas says nothing when it worked.
// `brightness` is as HA shows the light (the backend makes it the master's).
function _powerMsg(eid, on, { brightness, source = "atlas" } = {}){
  const msg = { type: "padspan_ha/wled_power", entity_id: eid, on: !!on, source };
  if (on && typeof brightness === "number") msg.brightness = Math.max(1, Math.min(255, Math.round(brightness)));
  return msg;
}
export async function exactPower(hass, eid, on, opts = {}){
  return exactProblems(await hass.callWS(_powerMsg(eid, on, opts)));
}
export function exactProblems(r){
  const out = [];
  for (const x of (r && r.results) || []) {
    if (x.ok) continue;
    // Waiting: offline in HA (sent when it reconnects), or it didn't answer
    // while HA still has it (PadSpan tries again itself).
    if (x.waiting) out.push({ text: x.retry_in ? t("{name} didn't answer — PadSpan tries again in {s} s", { name: x.name, s: x.retry_in })
      : t("{name} is offline — it gets its look when it reconnects", { name: x.name }), error: false });
    else out.push({ text: `${x.name}: ${x.message || (x.diffs || []).join("; ") || t("didn't take")}`, error: true });
  }
  return out;
}
function _tellProblems(toast, problems){
  if (toast && problems && problems.length) toast(problems.map(p => p.text).join(" · "), problems.some(p => p.error));
}
// A brightness from the Atlas (drag-dim, the card's slider): an exact device
// comes on with its look at this brightness; anything else is HA's turn_on.
export async function setLightBrightness(hass, eid, bri){
  // A power team's wall dimmer or bulb: the team is dimmed (its bulbs), never the dimmer (they need its full wave).
  const team = _teamOf(hass.states, eid);
  if (team && team !== eid) eid = team;
  if (exactDeviceOf(eid)) return exactPower(hass, eid, true, { brightness: bri, source: "atlas" });
  await hass.callService("light", "turn_on", { entity_id: eid, brightness: bri });
  return [];
}

// The primary tap action — flip a light/fan/strip on or off, lock/unlock a
// lock, refuse a read-only sensor — shared by both hosts (the sidebar's own
// _toggle and the builder's Preview-as-sidebar/marker-tap toggle used to be
// two independently hand-maintained copies; the builder's had never grown
// the lock branch, so a lock's Turn On/Off button called `lock.turn_on` —
// not a real HA service — and always failed). One copy, one lock branch,
// one read-only-sensor message. Resolves true once switched, false when the
// call failed (Live Aboard counts both), undefined when nothing was sent.
/** What a sensor reads now, in words: "Hall temperature: 21.4 °C"; a motion sensor adds how to see its activity. */
export function readoutOf(hass, eid){
  const st = hass.states && hass.states[eid], a = (st && st.attributes) || {};
  if (!st) return t("{eid}: no reading", { eid });
  const val = typeof hass.formatEntityState === "function" ? hass.formatEntityState(st) : `${st.state}${a.unit_of_measurement ? " " + a.unit_of_measurement : ""}`;
  const motion = String(eid).startsWith("binary_sensor.") && ["motion", "occupancy"].includes(a.device_class);
  return `${a.friendly_name || eid}: ${val}${motion ? " · hold for its activity" : ""}`;
}

// ── Unlock asks first ────────────────────────────────────────────────────────
// A door opened by one stray press on a wall screen or a phone in a pocket is
// the one switch that can't be put right by pressing again. Every unlock —
// toggleEntity (the room sheet's lock row, the index), the hold card's button
// and the barrier card's — waits for "Unlock {name}?" here; Lock never asks.
// In-page (window.confirm would freeze the wall screen's page and looks like
// a browser warning), on top of the card or sheet it came from. Resolves true
// for Unlock, false for Cancel, a tap beside the box or Escape.
export function confirmUnlock(name){
  return confirmAsk(t("Unlock {name}?", { name }), t("Unlock"));
}
// The same box for any switch that must not go on one stray press: the
// question, the button that does it, Cancel. The alarm on the emergency button
// (alarm_panel.js) asks here too, with a field for the panel's code when it
// wants one (code: "number" or "text"): then it resolves the code typed, and
// its button does nothing until there is one. The code is never kept.
export function confirmAsk(question, yesLabel, { code = null } = {}){
  return new Promise((resolve) => {
    const el = _mkEl;
    const overlay = document.createElement("div");
    overlay.style.cssText = "position:fixed;inset:0;background:rgba(3,8,5,.62);z-index:10002;"
      + "display:flex;align-items:center;justify-content:center;"
      + "backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)";
    let done = false, release = () => {}, field = null;
    const onKey = (e) => { if (e && e.key === "Escape") finish(false); };
    const finish = (ok) => {
      if (done) return;
      done = true;
      document.removeEventListener("keydown", onKey, true);
      overlay.remove();
      release();
      if (field) field.value = "";
      resolve(ok);
    };
    const yes = () => {
      if (!field) { finish(true); return; }
      const typed = String(field.value || "");
      if (!typed) { try { field.focus(); } catch (_) { /* no focus to give */ } return; }
      finish(typed);
    };
    const box = el("div", { role: "alertdialog", "aria-label": question, style:
      "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
      + "border-radius:16px;padding:20px;width:300px;max-width:90vw;"
      + "color:#e2e8f0;font-family:Inter,system-ui,sans-serif;"
      + "box-shadow:0 20px 60px rgba(0,0,0,.65)" });
    box.appendChild(el("div", { style: "font-weight:700;font-size:15px;margin-bottom:14px" }, question));
    if (code) {
      field = el("input", { type: "password", autocomplete: "off", "aria-label": t("Code"), placeholder: t("Code"),
        inputmode: code === "number" ? "numeric" : "text",
        style: "box-sizing:border-box;width:100%;margin-bottom:12px;padding:9px 10px;font-size:15px;border-radius:10px;"
          + "background:#0a140e;color:#e2e8f0;border:1px solid rgba(120,190,155,.3)",
        onkeydown: (e) => { if (e && e.key === "Enter") { e.preventDefault(); yes(); } } });
      box.appendChild(field);
    }
    const no = el("button", {
      style: "padding:9px 14px;font-size:13px;border-radius:10px;cursor:pointer;"
        + "background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.18);color:#94a3b8",
      onclick: (e) => { e.stopPropagation(); finish(false); },
    }, t("Cancel"));
    box.appendChild(el("div", { style: "display:flex;gap:8px" }, [
      el("button", {
        style: "flex:1;padding:9px;font-weight:700;font-size:13px;border-radius:10px;cursor:pointer;"
          + "background:#2d6a4f;color:#e2e8f0;border:1px solid #52b788",
        onclick: (e) => { e.stopPropagation(); yes(); },
      }, yesLabel),
      no,
    ]));
    overlay.appendChild(box);
    // Over the card it came from, in the same place (dialog_keys.js showCard). Escape is Cancel (without the module,
    // the listener here).
    release = _showCard(box, { overlay, close: () => finish(false), focus: field || no });
    if (!KEYS) document.addEventListener("keydown", onKey, true);
    // Enter on a keyboard must not say yes by itself: Cancel has the focus,
    // or the code field, where Enter says yes only once a code is typed.
    try { (field || no).focus(); } catch (_) { /* no focus to give */ }
  });
}

// Home Assistant's own more-info dialog for an entity. Home Assistant listens
// for hass-more-info on its <home-assistant> element; the Atlas's cards are
// mounted on document.body, outside it, where the event would bubble past
// without reaching it — so it is sent to that element itself.
export function openMoreInfo(eid){
  const target = document.querySelector("home-assistant") || document.body;
  target.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: eid } }));
}

export async function toggleEntity(hass, eid, { render, toast, shake } = {}){
  if (!hass) return;
  // A power team's wall dimmer or bulb (power_team_card.js): the tap switches the TEAM, through its light — its bulbs
  // over Zigbee when the team leaves the power on (2026-11-21: "when controlling the team with a single button press,
  // use hue"). Every member shows the switch at once.
  const team = _teamOf(hass.states, eid);
  if (team) {
    const members = TEAM.teamMembers(hass.states, team);
    const on = effectiveState(eid, hass.states[team]?.state).state === "on";
    for (const e of members) setOptimistic(e, on ? "off" : "on");
    if (render) render();
    try {
      await hass.callService("light", on ? "turn_off" : "turn_on", { entity_id: team });
      if (team !== eid) _track(hass, "team_tap");
      setTimeout(() => { if (render) render(); }, 600);
    } catch (e) {
      for (const m of members) clearOptimistic(m);
      if (render) render();
      if (shake) shake(eid);
      if (toast) toast(t("Could not switch {name}", { name: hass.states[team]?.attributes?.friendly_name || team }), true);
      return false;
    }
    return true;
  }
  // Service domain is the entity's own: light.* -> light, fan.* -> fan.
  const domain = String(eid).split(".")[0];
  // A sensor has nothing to switch: it says what it reads (2026-11-13: "tap show readout"; before, only that
  // it was read-only).
  if (domain === "binary_sensor" || domain === "sensor") { if (toast) toast(readoutOf(hass, eid)); return; }
  // lock.* has no on/off at all — "locked" is its normal state, lock/unlock
  // its services.
  const isLockDomain = domain === "lock";
  // The EFFECTIVE state, not the raw HA one (2026-09-11: a second tap
  // inside the same optimistic window re-decided from state that hadn't
  // caught up yet, so it silently repeated the first command instead of
  // reversing it) — prefers the standing optimistic claim over a reported
  // state that hasn't reconciled, so each tap toggles relative to what the
  // marker is ACTUALLY showing.
  const ex = domain === "light" ? exactDeviceOf(eid) : null;
  const eff = effectiveState(eid, ex ? _exactReported(hass.states, eid) : hass.states[eid]?.state).state;
  const on = isLockDomain ? eff === "locked" : eff === "on";
  // Unlock asks first (confirmUnlock); nothing is sent on Cancel.
  if (isLockDomain && on && !await confirmUnlock(hass.states[eid]?.attributes?.friendly_name || eid)) return;
  // An exact device: its whole look (or off) through the one path — every
  // light of the device, or of its PadSpan team, flips with it. Never a
  // remembered per-browser brightness: the look's own, the same everywhere.
  if (ex) {
    for (const e of ex.group) setOptimistic(e, on ? "off" : "on");
    if (render) render();
    try {
      _tellProblems(toast, await exactPower(hass, eid, !on, { source: "atlas" }));
      setTimeout(() => { if (render) render(); }, 600);
    } catch (e) {
      for (const e2 of ex.group) clearOptimistic(e2);
      if (render) render();
      if (shake) shake(eid);
      if (toast) toast(t("Could not toggle {name}", { name: eid }), true);
      return false;
    }
    return true;
  }
  // Optimistic: the marker flips NOW (this claim is read by both views, so
  // the index row flips with it), and HA's next state reconciles it.
  setOptimistic(eid, isLockDomain ? (on ? "unlocked" : "locked") : (on ? "off" : "on"));
  if (render) render();
  try {
    // Off->on restores the level it was dimmed to — HA drops `brightness`
    // while a light is off, so this comes from the shared memory above; a
    // light that never reported one (or a switch, or a fan) sends none.
    const data = { entity_id: eid };
    if (!on && domain === "light") {
      const bri = lastBrightness(eid);
      if (bri !== null) data.brightness = bri;
    }
    const svc = isLockDomain ? (on ? "unlock" : "lock") : (on ? "turn_off" : "turn_on");
    await hass.callService(domain, svc, data);
    setTimeout(() => { if (render) render(); }, 600);
  } catch (e) {
    clearOptimistic(eid);
    if (render) render();
    if (shake) shake(eid);
    if (toast) toast(t("Could not toggle {name}", { name: eid }), true);
    return false;
  }
  return true;
}

// ── Device classes on the map ────────────────────────────────────────────────
// The layer chips: the map keeps every class in view and DIMS the others,
// because a fan's place on the ceiling is context for the light beside it.
export const LIGHT_CLASSES = [["all","All"],["light","Lights"],["strip","Strips"],["fan","Fans"],["motion","Motion"],["temp","Temps"],["humidity","Humidity"],["air","Air"],["lock","Locks"],["door","Doors/Windows"],["flood","Emergency"],["wifi","Wi-Fi"]];
// The same list in the panel's language (LIGHT_CLASSES stays the English one), and each class's word inside a sentence.
// i18n context: homes
const LIGHT_CLASS_WORDS = { all: () => t("All"), light: () => t("Lights"), strip: () => t("Strips"), fan: () => t("Fans"), motion: () => t("Motion"), temp: () => t("Temps"),
  humidity: () => t("Humidity"), air: () => t("Air"), lock: () => t("Locks"), door: () => t("Doors/Windows"), flood: () => t("Emergency"), wifi: () => t("Wi-Fi") };
const LIGHT_CLASS_LOWER = { all: () => t("all"), light: () => t("lights"), strip: () => t("strips"), fan: () => t("fans"), motion: () => t("motion"), temp: () => t("temps"),
  humidity: () => t("humidity"), air: () => t("air"), lock: () => t("locks"), door: () => t("doors/windows"), flood: () => t("emergency"), wifi: () => t("wi-fi") };
// i18n context: -
const lightClasses = () => LIGHT_CLASSES.map(([cls]) => [cls, LIGHT_CLASS_WORDS[cls]()]);
// A press on one of the Atlas page's controls, by what it changes (lights_panel.js ATLAS_CONTROLS): counted where the
// host keeps that count (the Atlas page's host.count; Mapping's has none). Never changes what the press does.
const _ctl = (host, w) => { try { if (host && typeof host.count === "function") host.count(`ctl:${w}`); } catch (_) { /* never the error */ } };

// Automorph's style dropdown vocabulary — derived from AUTOMORPH_STYLE_LABELS
// itself (iso_lights.js) rather than a hand-copied list. A style added there
// used to also need updating here AND in the validation array iso_lights.js
// checked opts.automorphStyle against — miss either and the new style's
// if-block became unreachable with no error, exactly what happened while
// building the 9 shape styles below "glow"/"pulse". One registry now feeds
// both.
export const AUTOMORPH_STYLES = Object.entries(AUTOMORPH_STYLE_LABELS);
// Showcase's theme dropdown vocabulary — derived from SHOWCASE_THEMES itself
// (iso_lights.js) rather than a hand-copied list, so a theme added there
// shows up here for free and can never drift out of sync on the name/label.
export const SHOWCASE_THEME_OPTIONS = Object.entries(SHOWCASE_THEMES).map(([key, t]) => [key, t.label]);
export { lightClassOf, isOutdoorFloorId };
export function classMatches(l, cls){ return !cls || cls === "all" || lightClassOf(l) === cls; }

// The index/room-sheet text for an air-quality reading: "1450 ppm · Poor".
export function airQualityLabel(l){
  // An enum sensor's own word, as it grades itself: "Moderate".
  if (typeof l.air_level === "string" && l.air_level && !/^(unknown|unavailable|none)$/.test(l.air_level)) {
    const w = l.air_level.replace(/_/g, " ");
    return w.charAt(0).toUpperCase() + w.slice(1);
  }
  if (!Number.isFinite(l.air_value)) return "—";
  const v = Math.abs(l.air_value) >= 100 ? Math.round(l.air_value) : Math.round(l.air_value * 10) / 10;
  return `${v}${l.air_unit ? " " + l.air_unit : ""} · ${airQualityWord(airQualityBadness(l))}`;
}

// ── Room and floor aggregates ────────────────────────────────────────────────
// What a room sheet says: lights and fans counted SEPARATELY (so "all off"
// is never ambiguous about the fan), motion summarised. The eids handed back
// are what the aggregate actions act on.
// The counting pass roomAggregate and floorAggregate both need — they used
// to independently hand-filter by flag (l.isFan, l.isMotion, l.isAir,
// l.isFlood) with different code computing the same five numbers two ways
// (found in the Phase 2a registry audit, 2026-09-19; the direct root cause
// of the openFloorSheet item-list bug fixed the same day — floorAggregate's
// OWN copy never grew door/temp/humidity/lock at all). One pass, one
// source of the field names every consumer (openRoomSheet, openFloorSheet)
// already reads.
function _aggregateCounts(here, floodLatches){
  const lightsHere = here.filter(l => lightClassOf(l) === "light" || lightClassOf(l) === "strip");
  const fansHere = here.filter(l => l.isFan);
  const motionHere = here.filter(l => l.isMotion);
  const airHere = here.filter(l => l.isAir);
  const floodHere = here.filter(l => l.isFlood);
  return {
    lightsOn: lightsHere.filter(l => l.state === "on").length, lightsTotal: lightsHere.length,
    fansOn: fansHere.filter(l => l.state === "on").length, fansTotal: fansHere.length,
    motionActive: motionHere.filter(l => l.state === "on").length, motionTotal: motionHere.length,
    // Air quality: the worst reading (NaN = none reporting).
    airTotal: airHere.length, airWorst: airWorstOf(airHere),
    // Flood: binary, not a badness scale — how many are actively alarming
    // right now, live OR latched (flood_latch.py) — a sensor that dried out
    // but is still within its 2-day window must keep counting here, the
    // same reasoning as the ALARM label stateWordOf gives it.
    floodTotal: floodHere.length, floodActive: floodHere.filter(l => floodIsAlarming(l, floodLatches)).length,
    lightEids: lightsHere.map(l => l.entity_id), fanEids: fansHere.map(l => l.entity_id),
  };
}
export function roomAggregate(lights, roomName, floodLatches){
  const here = (lights || []).filter(l => l.area_name === roomName);
  return { room: roomName, ..._aggregateCounts(here, floodLatches), all: here };
}
// A device's floor: the room it is in (the fabric's room → floor), else the
// floor it was placed on. A device with neither is on no floor.
//
// An OUTDOOR room does not anchor (2026-09-14: devices "registered to
// the outside level" could not be placed "on a floor, just outside a room").
// Outdoors is not a storey and the Lights stack never draws it (fabricFrame
// drops outdoor rooms and lights before the levels are built), so a device
// whose only claim to a floor was "Shed" had no marker to grab and every
// placement path wrote it straight back onto __outside__ — it could never
// reach the map at all. Its stored placement wins instead: drop it on a real
// floor's plate beside the room it lives outside of, and that is where it
// draws. Never placed, it stays on the outside level exactly as before, so
// nothing already saved moves.
export function lightFloorId(l, model){
  const geo = (model && model.room_geometry_m) || {};
  const g = l.area_name && geo[l.area_name];
  const roomFid = g && g.floor_id ? String(g.floor_id) : null;
  if (roomFid && !isOutdoorFloorId(roomFid)) return roomFid;
  const p = ((model && model.light_positions_m) || {})[l.entity_id];
  if (p && p.floor_id) return String(p.floor_id);
  return roomFid;
}
export function floorAggregate(lights, model, floorId, floodLatches){
  // One floor id, or a Set of them (a whole slab: floorIdsOnSlab).
  const ids = floorId instanceof Set ? floorId : new Set([String(floorId)]);
  const here = (lights || []).filter(l => ids.has(lightFloorId(l, model)));
  return { floorId: String(floorId instanceof Set ? [...floorId][0] ?? "" : floorId), ..._aggregateCounts(here, floodLatches) };
}
// Every floor id the drawing puts on the plate at storey z — a floor badge or
// chip is the whole plate (two indoor floors can share one). Not the
// outdoor floor: fabricFrame draws it on no plate (Overview's overlay only),
// and a badge switching porch lights nobody can see on it was wrong (review
// rounds 14-15).
export function floorIdsOnSlab(frame, model, floors, z){
  const ids = new Set((floors || []).map(f => String(f.id)));
  for (const g of Object.values((model && model.room_geometry_m) || {})) if (g && g.floor_id) ids.add(String(g.floor_id));
  for (const p of Object.values((model && model.light_positions_m) || {})) if (p && p.floor_id) ids.add(String(p.floor_id));
  return new Set([...ids].filter(id => id !== "outside" && id !== "__outside__" && Number(frame.levelOf(id)) === Number(z)));
}
// The worst air-quality badness among these sensors, NaN when none reports.
export function airWorstOf(airLights){
  let worst = NaN;
  for (const l of airLights || []) {
    const b = airQualityBadness(l);
    if (Number.isFinite(b) && !(worst >= b)) worst = b;
  }
  return worst;
}
// ── Whole House Presets ─────────────────────────────────────────────────────────────
// 2026-09-21: "a pull down like presets, but call whole house presets.
// There will be a set, and a name on it. It will remember every setting in
// the house when set is hit, and bring all settings back when selected."
// A named snapshot of real DEVICE state — not the map's look (that is the
// Showcase Presets bar). Shared here so the Mapping tab and the sidebar
// capture and restore identically. Entities are kept in exactly the shape
// HA's own scene.apply takes, so restoring is ONE native service call and
// HA, not PadSpan, works out how to get each light/fan back there.
const _WHP_DOMAIN = /^(?:light|fan)\./;
// A light's colour lives under whichever attribute its CURRENT color_mode
// names; saving the others too would hand scene.apply a contradiction.
const _WHP_COLOR_ATTR = { hs: "hs_color", xy: "xy_color", rgb: "rgb_color", rgbw: "rgbw_color",
                          rgbww: "rgbww_color", color_temp: "color_temp_kelvin" };

// What Set remembers: every eligible device (DEVICE_CLASSES.inPresets — real
// lights and fans, never a lock) that is plainly on or off right now. An
// unavailable device has no state worth restoring and is counted, not stored.
// On or off as the map draws it (effectiveState): a light just tapped counts as
// the tap left it, before Home Assistant reports it; its look only once it has.
export function captureWholeHouse(lights, states){
  const entities = {}; let skipped = 0;
  for (const l of lights || []) {
    const eid = l && l.entity_id;
    if (!eid || !inWholeHousePresets(l) || !_WHP_DOMAIN.test(eid)) continue;
    const st = states && states[eid];
    if (!st || (st.state !== "on" && st.state !== "off")) { skipped++; continue; }
    const drawn = effectiveState(eid, st.state).state;
    if (drawn === "off") { entities[eid] = { state: "off" }; continue; }
    if (st.state === "off") { entities[eid] = { state: "on" }; continue; }
    const a = st.attributes || {}, e = { state: "on" };
    if (eid.startsWith("light.")) {
      if (typeof a.brightness === "number") e.brightness = a.brightness;
      if (typeof a.color_mode === "string") {
        e.color_mode = a.color_mode;
        const k = _WHP_COLOR_ATTR[a.color_mode];
        if (k && a[k] != null) e[k] = a[k];
      }
      // Only an effect the light itself lists can be asked for again.
      if (typeof a.effect === "string" && Array.isArray(a.effect_list) && a.effect_list.includes(a.effect)) e.effect = a.effect;
    } else {
      if (typeof a.percentage === "number") e.percentage = a.percentage;
      if (typeof a.preset_mode === "string" && a.preset_mode) e.preset_mode = a.preset_mode;
      if (typeof a.oscillating === "boolean") e.oscillating = a.oscillating;
      if (a.direction === "forward" || a.direction === "reverse") e.direction = a.direction;
    }
    entities[eid] = e;
  }
  return { entities, count: Object.keys(entities).length, skipped };
}

// Bring a saved preset back. The light./fan. test is the client-side twin of
// the backend sanitizer's allowlist — a preset can never drive any other
// domain even from hand-edited storage. A device that is gone or unavailable
// right now is skipped and counted rather than failing the whole call.
// An exact device is on if its main light (or its only segment light) is on
// in the preset, at the preset's brightness, with its look — one command per
// device or PadSpan team; scene.apply would write colours over the look.
// An exact light counts as applied only when its device took the look;
// `problems` says what didn't, in plain words (exactProblems).
export async function applyWholeHouse(hass, preset){
  const entities = {}; let skipped = 0;
  const exactCmds = new Map();   // device/team -> [eid, stored state]
  const exactLights = [];        // [device/team, device] for each exact light in the preset
  for (const [eid, s] of Object.entries((preset && preset.entities) || {})) {
    if (!_WHP_DOMAIN.test(eid) || !s || (s.state !== "on" && s.state !== "off")) continue;
    const live = hass && hass.states && hass.states[eid];
    if (!live || live.state === "unavailable") { skipped++; continue; }
    const ex = exactDeviceOf(eid);
    if (ex) {
      exactLights.push([ex.key, ex.device_id]);
      if (eid === ex.master && !exactCmds.has(ex.key)) exactCmds.set(ex.key, [eid, s]);
      continue;
    }
    entities[eid] = s;
  }
  const plain = Object.keys(entities).length;
  const took = new Set(), problems = [];
  const jobs = [...exactCmds.entries()].map(([key, [eid, s]]) => hass.callWS(_powerMsg(eid, s.state === "on",
    { brightness: s.state === "on" ? s.brightness : undefined, source: "preset" }))
    .then(r => {
      if (r && r.handled === false) { took.add(key); return; }     // passed to HA as a plain call
      for (const x of (r && r.results) || []) if (x.ok) took.add(x.device_id);
      problems.push(...exactProblems(r));
    })
    .catch(e => { problems.push({ text: `${exactDeviceOf(eid).name}: ${e ? errorText(e) : "didn't answer"}`, error: true }); }));
  try { if (plain) await hass.callService("scene", "apply", { entities }); }
  finally { await Promise.all(jobs); }
  const sent = exactLights.filter(([key]) => exactCmds.has(key));
  const exactApplied = sent.filter(([key, did]) => took.has(key) || took.has(did)).length;
  return { applied: plain + exactApplied, skipped, failed: sent.length - exactApplied, problems };
}

// What the preset bar says after applyWholeHouse.
export function wholeHouseText(r){
  const failed = r.failed || 0, probs = (r.problems || []).map(p => p.text);
  if (!r.skipped && !failed && !probs.length) return t("Applied to {n} ✓", { n: r.applied });
  return t("Applied {n} of {of}", { n: r.applied, of: r.applied + r.skipped + failed }) + (r.skipped ? " — " + t("{n} unavailable", { n: r.skipped }) : "")
    + (probs.length ? ` — ${probs.join(" · ")}` : "");
}

// ── Layout v2 (2026-09-21) ──────────────────────────────────────────────
// "the left to right use of space was often empty due to bad planning, the
// program should read the resolution of the monitor, and stack more in a
// row so less scrolling is needed." Driven by the panel's MEASURED width
// (ResizeObserver), not screen.width: the HA sidebar, PadSpan's own sidebar
// and a non-maximised window all take width the monitor's resolution never
// mentions. Reversible as a whole: settings.atlas_layout_v2 (host.layoutV2)
// — off, and every line below is skipped and the classic layout is
// byte-for-byte what it was.
export function layoutTierFor(widthPx){
  const w = Number(widthPx) || 0;
  return w < 900 ? "narrow" : w < 1500 ? "medium" : w < 2300 ? "wide" : "ultra";
}
// ── Which Atlas layout a screen shows (2026-12-25) ──────────────────────
// Three: classic (the bars above the map), rail (the display layout: atlas_layout_v2) and homes (the regrouped
// arrangement, views/atlas_homes.js: atlas_layout_homes, off for every house). A screen can try one without the house
// changing: its address's ?layout=classic|rail|homes, kept by this browser from then on (?layout=house forgets it).
// Neither asked nor kept, the house's, exactly as it always was. The tier still decides what may show (lights_panel.js).
export const LAYOUT_KEY = "padspan_atlas_layout";
export const LAYOUTS = ATLAS_LAYOUTS;                    // editions.js: the one list (Settings → Atlas offers the same)
/** This screen's own layout: the address's ?layout= (kept in `store`, or forgotten for "house"), else the one kept,
 *  else null (the house's). */
export function layoutAsked(search, store){
  let q = null;
  try { q = new URLSearchParams(search || "").get("layout"); } catch (_) { q = null; }
  if (q === "house") { try { if (store) store.removeItem(LAYOUT_KEY); } catch (_) { /* nothing kept */ } return null; }
  if (LAYOUTS.includes(q)) { try { if (store) store.setItem(LAYOUT_KEY, q); } catch (_) { /* this page load only */ } return q; }
  let kept = null;
  try { kept = store ? store.getItem(LAYOUT_KEY) : null; } catch (_) { kept = null; }
  return LAYOUTS.includes(kept) ? kept : null;
}
/** The layout wanted: this screen's own (layoutAsked), else the house's settings', by the one rule (editions.js
 *  atlasLayoutOf: homes only while the rail layout's switch is on). */
export function layoutOf(asked, s){
  if (LAYOUTS.includes(asked)) return asked;
  return atlasLayoutOf(s);
}
// Which folds are open is a per-browser habit, not a house setting.
const _foldOpen = (name) => { try { return localStorage.getItem("padspan_lv_fold_" + name) === "1"; } catch (_) { return false; } };
const _foldSave = (name, open) => { try { localStorage.setItem("padspan_lv_fold_" + name, open ? "1" : "0"); } catch (_) {} };

// One flood sensor's alarm state — live wet, OR still within its
// flood_latch.py latch window. The single place this "live OR latched"
// check lives, so the aggregate counts, the row labels and the Reset
// button's visibility can never quietly disagree with each other.
// A moisture sensor that is no leak sensor (a rain sensor, issue #112) never
// alarms: light_codes.js floodAlarming.
export function floodIsAlarming(l, floodLatches){
  return floodAlarming(l.state, (floodLatches || {})[l.entity_id], Date.now());
}
// "Not a leak sensor" (issue #112): on a leak alarm, where its host gives the
// action (an administrator's, lights_panel.js / maps.js). Asks once more, as
// Reset does: a stray tap must not silence a real leak sensor.
export function mayMarkNotLeak(l, floodLatches, onNotLeakSensor){
  return !!(onNotLeakSensor && l && l.isFlood && emergencyKind(l) === "water" && floodIsAlarming(l, floodLatches));
}
// The index row's (buildLightsTable, the el() idiom; the room sheet builds its own with mk()).
function notLeakButton(el, eid, onNotLeakSensor){
  const wrap = el("span", { style: "margin-left:6px;display:inline-block" });
  const small = { class: "btn tiny", style: "font-size:10px;padding:2px 8px" };
  const makeBtn = () => {
    const b = el("button", small, t("Not a leak sensor"));
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      wrap.innerHTML = "";
      const yes = el("button", small, t("Yes, not a leak sensor"));
      const no = el("button", small, t("No"));
      yes.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; onNotLeakSensor(eid); });
      no.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; wrap.appendChild(makeBtn()); });
      wrap.appendChild(yes); wrap.appendChild(no);
    });
    return b;
  };
  wrap.appendChild(makeBtn());
  return wrap;
}

// ── Alert pulse (Settings → Atlas → Atlas — Mapped Light Control, off by default) ──
// What needs someone now, worst first: a smoke, gas or CO alarm, a leak (both
// live or still latched, floodIsAlarming — the Atlas already rings their
// rooms), a window or cover open while it rains or snows (the Atlas's own
// weather decision, atlas_weather.js), then any door, window, gate or cover
// left open over 6 hours (the health check's "left open", healthOf). Each {eid, kind, what, where}: the
// banner's words ("Leak · Laundry") and, for an opening, its amber ring.
export const ALERT_KINDS = ["smoke", "gas", "co", "water", "rain_open", "left_open"];
const ALERT_WHAT = { smoke: () => t("Smoke"), gas: () => t("Gas"), co: () => t("CO"), water: () => t("Leak") };
const ALERT_EARLIER = { smoke: () => t("Smoke earlier"), gas: () => t("Gas earlier"), co: () => t("CO earlier"), water: () => t("Leak earlier") };
const OPENING_NOUN = { door: () => t("Door"), window: () => t("Window"), garage_door: () => t("Garage door"), garage: () => t("Garage door"), opening: () => t("Opening"),
                       gate: () => t("Gate"), blind: () => t("Blind"), shade: () => t("Shade"), shutter: () => t("Shutter"), curtain: () => t("Curtain"), awning: () => t("Awning") };
export function safetyAlerts(lights, { wet = null, floodLatches = {}, doorInvert = {}, nowMs = Date.now() } = {}){
  const out = [];
  for (const l of lights || []) {
    if (!l || !l.entity_id) continue;
    const where = l.area_name || l.friendly_name || l.entity_id;
    if (l.isFlood) {
      if (!floodIsAlarming(l, floodLatches)) continue;
      const k = emergencyKind(l);
      out.push({ eid: l.entity_id, kind: k, what: ((l.state === "on" ? ALERT_WHAT : ALERT_EARLIER)[k] || (() => String(k)))(), where });
    } else if (l.isDoor && !l.isLock) {
      if (l.state === "unavailable" || l.state === "unknown") continue;
      const inv = !!(doorInvert && doorInvert[l.entity_id]);
      if (!openingOpen(l, inv)) continue;
      const cover = String(l.entity_id).startsWith("cover.");
      const noun = (OPENING_NOUN[l.device_class] || (cover ? () => t("Cover") : () => t("Door")))();
      if (wet && (cover || l.device_class === "window")) {
        out.push({ eid: l.entity_id, kind: "rain_open", what: wet === "snow" ? t("{noun} open in the snow", { noun }) : t("{noun} open in the rain", { noun }), where });
      } else if (!healthOf(l, nowMs, inv).healthy) {
        out.push({ eid: l.entity_id, kind: "left_open", what: t("{noun} left open", { noun }), where });
      }
    }
  }
  return out.sort((a, b) => ALERT_KINDS.indexOf(a.kind) - ALERT_KINDS.indexOf(b.kind));
}
/** The banner's line: the worst alert, "and N more" after it. */
export function alertBannerText(alerts){
  if (!alerts || !alerts.length) return "";
  const first = `${alerts[0].what} · ${alerts[0].where}`;
  return alerts.length > 1 ? t("{first} (and {n} more)", { first, n: alerts.length - 1 }) : first;
}

// One class-driven answer to "what does this entity's state read as, and is
// it lit/active" — openAggregateSheet's render chain, buildLightsTable's
// render chain, and buildLightsTable's own separate sort-key chain each
// used to answer this with their own hand-written per-class if/else (found
// in the Phase 2a registry audit, 2026-09-19 — two live bugs already
// shipped from the three copies disagreeing: a locked lock read "Off" in
// one chain that had no lock branch, and the flood latch was invisible to
// the sort key in another).
//
// Returns null for the CONTROLLABLE classes without their own special word
// (light/wled/partition/fan) — those keep building their own generic
// On/Off (+ optional Controls "⋯") button, unchanged; lock IS controllable
// but has its own word (LOCKED/UNLOCKED/JAMMED) and its own Lock/Unlock
// button, so it's handled here like the read-only classes are.
//
// `locked`/`latched` are handed back, not baked into a button, because the
// two hosts build that button in genuinely different DOM idioms (mk() vs
// el()) — unifying the WORD and the SORT VALUE retires the actual
// duplicated logic; the markup stays each host's own.
// A door or lock reads by the same rules the Atlas draws it by (round 6):
// barrierNoReading's "no reading", and a door's own invert_state
// (doorInvert: {entity_id: true} — doorInvertOf(model)).
export const doorInvertOf = (model) => Object.fromEntries((model?.rf_barriers_m || [])
  .filter(b => b.linked_entity_id).map(b => [b.linked_entity_id, !!b.invert_state]));
export function stateWordOf(l, floodLatches, doorInvert){
  if (l.isMotion) {
    const on = l.state === "on";
    return { text: on ? t("MOTION") : t("clear"), lit: on, sortValue: on ? 1 : 0 };
  }
  if ((l.isLock || l.isDoor) && barrierNoReading(l)) {
    return { text: t("NO READING"), lit: false, sortValue: -1 };
  }
  if (l.isLock) {
    const jammed = l.state === "jammed";
    const locked = l.state === "locked";
    return { text: jammed ? t("JAMMED") : (locked ? t("LOCKED") : t("UNLOCKED")), lit: !jammed && locked, sortValue: locked ? 1 : 0, locked };
  }
  if (l.isTemp) {
    const v = Number.isFinite(l.temperature) ? l.temperature : null;
    return { text: v !== null ? `${v}°` : "—", lit: false, sortValue: v !== null ? v : -Infinity };
  }
  if (l.isHumidity) {
    const v = Number.isFinite(l.humidity) ? l.humidity : null;
    return { text: v !== null ? `${v}%` : "—", lit: false, sortValue: v !== null ? v : -Infinity };
  }
  if (l.isAir) {
    const b = airQualityBadness(l);
    return { text: airQualityLabel(l), lit: false, sortValue: Number.isFinite(b) ? b : -Infinity };
  }
  if (l.isDoor) {
    const on = openingOpen(l, doorInvert && doorInvert[l.entity_id]);
    // A cover part-way open says how far ("OPEN 40%").
    const pct = coverPercent(l);
    return { text: on ? (pct !== null && pct > 0 && pct < 100 ? t("OPEN {pct}%", { pct }) : t("OPEN")) : t("CLOSED"), lit: on, sortValue: on ? 1 : 0 };
  }
  if (l.isFlood) {
    // Latched (flood_latch.py) beats live state — a sensor that's dried
    // out but is still within its 2-day alarm window reads ALARM, not DRY;
    // the whole point of latching is not to look clear the moment it isn't.
    // One that is no leak sensor (issue #112) still reads WET/DRY; its going wet is no alarm (floodAlarming).
    const on = l.state === "on";
    const latch = (floodLatches || {})[l.entity_id];
    const latched = floodLatchActive(latch, Date.now());
    const alarm = floodAlarming(l.state, latch, Date.now());
    return { text: emergencyWord(l, on, latched), lit: alarm, sortValue: alarm ? 1 : 0, latched };
  }
  return null;
}

// ── Spread in room ───────────────────────────────────────────────────────────
// Bulk placement without dragging a pile apart: n evenly-spaced metre points
// inside a room polygon, inset from its walls, row-major from the top-left —
// the order the index lists them in, so a room of six pots lands as two rows
// of three. Pure geometry so it can be proven on real room polygons; the
// caller turns each point into a fabric_light_position_set.
export function spreadInRoom(pts, n, insetM = 0.5){
  if (!Array.isArray(pts) || pts.length < 3 || !(n > 0)) return [];
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const inset = offsetPolygonInward(pts, Math.min(insetM, Math.min(x1 - x0, y1 - y0) * 0.3));
  const inside = (x, y) => pointInPolygon(inset, x, y);
  // Find the coarsest grid whose interior points can hold n devices; then
  // take the first n in reading order. Starting coarse keeps them spread.
  for (let cells = Math.max(1, Math.ceil(Math.sqrt(n))); cells <= 40; cells++) {
    const sx = (x1 - x0) / cells, sy = (y1 - y0) / cells;
    const cand = [];
    for (let j = 0; j < cells; j++) for (let i = 0; i < cells; i++) {
      const x = x0 + sx * (i + 0.5), y = y0 + sy * (j + 0.5);
      if (inside(x, y)) cand.push([Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000]);
    }
    if (cand.length >= n) {
      // Pick n of them evenly along the reading order, not the first n, so
      // a 3-of-9 spread is the diagonal-ish spread and not one crowded row.
      const out = [];
      for (let k = 0; k < n; k++) out.push(cand[Math.floor((k + 0.5) * cand.length / n)]);
      return out;
    }
  }
  // A sliver of a room: stack them at the centroid rather than refuse.
  const cx = xs.reduce((a, b) => a + b, 0) / xs.length, cy = ys.reduce((a, b) => a + b, 0) / ys.length;
  return Array.from({ length: n }, () => [Math.round(cx * 1000) / 1000, Math.round(cy * 1000) / 1000]);
}

// ── Place a room's devices ───────────────────────────────────────────────────
// One tap places a room's unplaced devices instead of leaving them in a pile
// at its centre: what lights the room (lights, strips, fans) on an even grid
// inside it (spreadInRoom), and what hangs on a wall (sensors, locks, access
// points) spaced evenly round its walls, just inside them. Doors and windows
// are never points (they are linked to a wall in Rooms). Pure, like
// spreadInRoom; the host saves each point as a placement.
/** n points evenly round a room's walls, insetM inside them, in metres. */
export function alongWalls(pts, n, insetM = 0.3){
  if (!Array.isArray(pts) || pts.length < 3 || !(n > 0)) return [];
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  const span = Math.min(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
  const inner = offsetPolygonInward(pts, Math.min(insetM, span * 0.3));
  const ring = Array.isArray(inner) && inner.length >= 3 ? inner : pts;
  const seg = ring.map((p, i) => { const q = ring[(i + 1) % ring.length]; return Math.hypot(q[0] - p[0], q[1] - p[1]); });
  const total = seg.reduce((a, b) => a + b, 0);
  const r3 = (v) => Math.round(v * 1000) / 1000;
  if (!(total > 0)) return spreadInRoom(pts, n, 0);
  const out = [];
  for (let k = 0; k < n; k++) {
    let d = (k + 0.5) * total / n, i = 0;
    while (i < seg.length - 1 && d > seg[i]) { d -= seg[i]; i++; }
    const p = ring[i], q = ring[(i + 1) % ring.length], f = seg[i] > 0 ? Math.min(1, d / seg[i]) : 0;
    out.push([r3(p[0] + (q[0] - p[0]) * f), r3(p[1] + (q[1] - p[1]) * f)]);
  }
  return out;
}
/** {entity_id: [x_m, y_m]} for the devices given (the room's unplaced ones), inside the room polygon pts. */
export function placeRoomDevices(pts, devices){
  const devs = (devices || []).filter(l => l && l.entity_id && !l.isDoor);
  const lit = (l) => castsLight(l) || !!l.isFan;
  const mid = devs.filter(lit), wall = devs.filter(l => !lit(l));
  const a = spreadInRoom(pts, mid.length, 0.5), b = alongWalls(pts, wall.length, 0.3);
  const out = {};
  mid.forEach((l, i) => { if (a[i]) out[l.entity_id] = a[i]; });
  wall.forEach((l, i) => { if (b[i]) out[l.entity_id] = b[i]; });
  return out;
}

// ── Hold / tap / drag gesture ────────────────────────────────────────────────
// One state machine for every pressable thing on the use surface, so a tap,
// a hold and a hold-then-drag can never fire two actions for one gesture:
//   tap    — released before HOLD_MS, moved less than SLOP: the switch
//   hold   — HOLD_MS elapsed without moving: "armed" (the pressed ring
//            completes); releasing without moving OPENS the controls —
//            never on the way down, so an accidental hold can be abandoned
//            by sliding off, and the toggle never fires on the way up
//   drag   — moved past SLOP after arming (dimmables only): relative
//            brightness, no card; the release commits it
// Movement past SLOP BEFORE arming cancels the gesture and hands it to the
// map (pan). Pure: the host feeds it events and acts on what comes back.
export const HOLD_MS = 500, PRESS_RING_MS = 150, SLOP_PX = 8;
// `t` throughout is a timestamp, not wall-clock time — callers must pass
// e.timeStamp (down/up, from the real event the browser captured) or
// performance.now() (tick, called from a setTimeout with no event of its
// own); both share one epoch. 2026-09-16, live: "a single press...
// options are constantly popping up" — Date.now() sampled INSIDE the
// handler measures when the handler finally ran, not when the finger
// actually lifted; a busy main thread (this map is a large live SVG) can
// delay a queued pointerup handler well past the real release, inflating
// the measured hold past HOLD_MS for what was, physically, a clean fast
// tap. e.timeStamp is captured by the browser at the real event, immune to
// that delay.
export function createHoldTracker({ holdMs = HOLD_MS, slopPx = SLOP_PX, canDrag = false } = {}){
  let st = null;
  return {
    down(x, y, t){ st = { x, y, t, armed: false, dragging: false, moved: false }; return "pressed"; },
    // Returns "cancel" (pan takes over), "arm" (hold reached), "drag" with a
    // dy, or null. The caller decides when holdMs has elapsed by calling
    // tick(t); move() reports geometry only.
    tick(t){
      if (!st || st.armed || st.moved) return null;
      if (t - st.t >= holdMs) { st.armed = true; return "arm"; }
      return null;
    },
    move(x, y){
      if (!st) return null;
      const d = Math.hypot(x - st.x, y - st.y);
      if (!st.armed) {
        if (d > slopPx) { st.moved = true; const r = "cancel"; st = null; return r; }
        return null;
      }
      if (d > slopPx || st.dragging) {
        if (!canDrag) return null;
        st.dragging = true;
        return { action: "drag", dy: y - st.y, dx: x - st.x };
      }
      return null;
    },
    up(t){
      if (!st) return null;
      const r = st.dragging ? "drag-end" : (st.armed ? "open" : ((t - st.t) < holdMs ? "tap" : "open"));
      st = null;
      return r;
    },
    cancel(){ st = null; return "cancel"; },
    get armed(){ return !!(st && st.armed); },
    get active(){ return !!st; },
  };
}
// Relative brightness from a vertical drag: a full 160 px sweep is the whole
// range, so a thumb's reach covers 0-100% without lifting.
export function dragBrightness(startBri, dy, pxFullRange = 160){
  const b = Math.round((Number(startBri) || 128) - dy * (255 / pxFullRange));
  return Math.max(1, Math.min(255, b));
}

// ── Undo / redo for the builder ──────────────────────────────────────────────
// Snapshots of placement entries, oldest first. push() records the state
// BEFORE an edit; undo() hands back what to restore and moves it to redo.
export function createUndoStack(limit = 50){
  const past = [], future = [];
  return {
    push(entry){ past.push(entry); if (past.length > limit) past.shift(); future.length = 0; },
    undo(current){ if (!past.length) return null; const e = past.pop(); future.push(current); return e; },
    redo(current){ if (!future.length) return null; const e = future.pop(); past.push(current); return e; },
    peekUndo(){ return past.length ? past[past.length - 1] : null; },
    peekRedo(){ return future.length ? future[future.length - 1] : null; },
    clear(){ past.length = 0; future.length = 0; },
    // Every step kept, Undo's and Redo's alike (to amend them in place).
    forEach(fn){ past.forEach(fn); future.forEach(fn); },
    get canUndo(){ return past.length > 0; },
    get canRedo(){ return future.length > 0; },
  };
}

// Semantic zoom: codes are for the builder and the zoomed-in viewer; at
// overview zoom the glyph and the room name carry identity.
export function codesVisibleAtZoom(zoom){ return !(Number(zoom) < 0.999); }

// Pinch-zoom math: the zoom that keeps the point under the fingers' midpoint
// where it is. Pure so the gesture wiring below stays thin.
export function pinchZoom(zoom, prevDist, dist, min = 0.4, max = 2.5){
  if (!(prevDist > 0) || !(dist > 0)) return zoom;
  return Math.max(min, Math.min(max, Math.round(zoom * (dist / prevDist) * 100) / 100));
}

// Touch pipeline for the drawing stage: two fingers pinch the zoom about
// their midpoint; one finger on the ground pans (the stage scrolls). Markers
// set touch-action:none on themselves so a finger on a fixture is a gesture
// on that fixture, not a pan. onZoom(next, cx, cy) applies the zoom; the
// stage's own scroll does the panning.
export function wireStageTouch(stage, view, onZoom){
  if (!stage || stage._touchWired) return;
  stage._touchWired = true;
  const pts = new Map();
  let prevDist = 0;
  stage.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "touch") return;
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2) { const [a, b] = [...pts.values()]; prevDist = Math.hypot(a[0]-b[0], a[1]-b[1]); }
  });
  stage.addEventListener("pointermove", (e) => {
    if (e.pointerType !== "touch" || !pts.has(e.pointerId)) return;
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2) {
      const [a, b] = [...pts.values()];
      const d = Math.hypot(a[0]-b[0], a[1]-b[1]);
      const next = pinchZoom(view.zoom, prevDist, d);
      if (next !== view.zoom) {
        const r = stage.getBoundingClientRect();
        onZoom(next, (a[0]+b[0])/2 - r.left, (a[1]+b[1])/2 - r.top);
      }
      prevDist = d;
      e.preventDefault();
    }
  });
  const lift = (e) => { pts.delete(e.pointerId); if (pts.size < 2) prevDist = 0; };
  stage.addEventListener("pointerup", lift);
  stage.addEventListener("pointercancel", lift);
}

// ── The use surface (shared by the sidebar and the builder's Preview) ───────
// Everything a finger does on the drawing when the map is being USED rather
// than built. One implementation, so "Preview as sidebar" in the builder is
// the sidebar's behaviour by construction, not a copy of it.
//
// api = {
//   lightsByEid, lights           the pipeline's output for this render
//   toggle(eid)                   the switch (optimistic in both hosts)
//   openControls(eid)             the control card
//   controlsFor(l) → bool         does this device have more than on/off
//   openRoom(room, onlyEids?)     the room sheet (onlyEids: the unplaced chip)
//   openFloor(z)                  the storey sheet
//   hass                          for the live brightness at drag start
//   toast(msg, isErr)
//   rerender()
// }
// ── The hover HUD ─────────────────────────────────────────────────────────────
// Pinned to the upper-left of the stage's visible area: what a click on the
// map would land on, and what's stacked underneath it (2026-09-12:
// "add a mouse over in the upper left so I can clearly see the device a
// click would have me work on... make it so the device underneath can also
// be selected somehow, and showing in the mouseover text"). A true hit-test,
// not a bounding-box guess — elementsFromPoint returns exactly what the
// browser would give the click, topmost first, so "Click" is never wrong
// about which marker wins. Shared by BOTH hosts (2026-09-14: "the
// mouse over works in mapping, lights, but not in lights tab" — it had been
// builder-only glue in maps.js); what an "Under" pick DOES is the host's
// (opts.onPickUnder — the builder selects it for the inspector, the sidebar
// acts on it the way a tap would). Returns stackAt for the builder's
// Alt+click cycle.
//   opts.lightsByEid   eid -> light (for the labels)
//   opts.isDragging()  true while a marker drag is in flight: no HUD churn
//   opts.onPickUnder(eid)  the "Under" button
//   opts.underTitle / opts.stackHint (null = none) / opts.roomLine(room, n)
//   opts.heightOf(eid)  its height above its floor (Live Aboard's, on its
//                       placement record) or null: "2.40 m up" by its name
export function wireHoverHud(isoDiv, opts){
  const svg = isoDiv.querySelector("svg");
  if (!svg) return () => [];
  const lightsByEid = opts.lightsByEid || {};
  const mk = (tag, cls, kids) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    for (const k of (Array.isArray(kids) ? kids : [kids])) if (k != null) n.appendChild(typeof k === "string" ? document.createTextNode(k) : k);
    return n;
  };
  // The panel lives in shadow DOM: document.elementsFromPoint stops at the
  // shadow HOST and never sees the SVG. The stage's own root does — but
  // isoDiv is wired (this function runs) BEFORE it is necessarily inserted
  // into that shadow tree, so getRootNode() called once here can capture
  // isoDiv itself (a disconnected node is its own root) instead of the real
  // ShadowRoot, permanently — the fallback below then silently uses
  // `document`, which finds nothing every time (2026-09-13, live: "no
  // working mouse over" — the hover HUD's stack was always empty). Resolve
  // the root FRESH on every call instead of caching it once.
  const fromPoint = (x, y) => {
    const root = isoDiv.getRootNode();
    return (root && root.elementsFromPoint ? root : document).elementsFromPoint(x, y);
  };
  const stackAt = (x, y) => {
    const seen = new Set(), out = [];
    for (const n of fromPoint(x, y)) {
      // A tag, scanner or person on top (atlas_aboard.js) takes the click itself.
      if (n.closest && n.closest("[data-live]")) break;
      const g = n.closest ? n.closest("g.lhex[data-eid]") : null;
      if (!g || !svg.contains(g)) continue;
      const eid = g.getAttribute("data-eid");
      if (!seen.has(eid)) { seen.add(eid); out.push(eid); }
    }
    return out;
  };
  const roomAt = (x, y) => {
    for (const n of fromPoint(x, y)) {
      if (n.closest && n.closest("[data-live]")) break;
      const g = n.closest ? n.closest("g.lroom[data-room]") : null;
      if (g && svg.contains(g)) return g.getAttribute("data-room");
    }
    return null;
  };

  // A zero-height sticky anchor rides the stage's own scroll (both axes)
  // without pushing the drawing down; the box hangs off it.
  // A stage wired before (a kept card: the poll wires it again each tick)
  // loses the last box and its listeners first, so it holds one of each.
  if (isoDiv._psHudOff) isoDiv._psHudOff();
  const anchor = mk("div", "lv-hoverhud-anchor");
  const hud = mk("div", "lv-hoverhud");
  hud.hidden = true;
  anchor.appendChild(hud);
  isoDiv.insertBefore(anchor, svg);

  const label = (eid) => {
    const l = lightsByEid[eid];
    const name = l ? `${l.code ? l.code + " · " : ""}${l.friendly_name || eid}` : eid;
    const z = typeof opts.heightOf === "function" ? opts.heightOf(eid) : null;
    return z === null || z === undefined ? name : `${name} · ${(Math.round(z * 100) / 100).toFixed(2)} m up`;
  };
  // Pin the box to the top-left of the VISIBLE part of the stage. The anchor
  // is sticky within the stage's own scroll box, but the PAGE scrolls too,
  // and once the stage's top edge is above the viewport — the ordinary way
  // to look at the map under the toolbar — the anchor, and the box with it,
  // sits off-screen (2026-09-14: "mouse over no longer works"; live,
  // the box was filling correctly 291px above the window). Re-measured on
  // every hover, before the same-content early return, so a page scroll
  // mid-hover moves the box too.
  // …and below a sticky toolbar (.lv-toolbar-sticky, the builder's, z-index
  // 20, above this box's 5): pinned to the viewport top alone, the box landed
  // exactly under that bar — on-screen by the numbers, invisible in fact.
  // A host without that bar (the sidebar) measures 0 and pins to the top.
  const place = () => {
    const a = anchor.getBoundingClientRect();
    const root = isoDiv.getRootNode();
    const bar = root && root.querySelector ? root.querySelector(".lv-toolbar-sticky") : null;
    const barBottom = bar ? bar.getBoundingClientRect().bottom : 0;
    const visibleTop = Math.max(0, barBottom);
    hud.style.top = `${Math.max(visibleTop, a.top) - a.top + 6}px`;
    hud.style.left = `${Math.max(0, -a.left) + 6}px`;
  };
  let lastKey = "";
  // The HUD is pinned at the top-left; a marker it names can be anywhere on
  // the map. Every pointermove event on the way there — crossing empty
  // canvas between the marker and the box — used to call show([], null),
  // which hid the HUD on the very first such event, before the cursor could
  // ever arrive (2026-09-19: "how can I click on the mouse over???
  // ...the message needs to linger so it can be clicked on when the mouse
  // is moved"). A real "nothing at all" (crossing dead canvas, or genuinely
  // leaving the stage) now gets a short grace window instead of an instant
  // hide, cancelled the moment anything real — a device, a room, or the HUD
  // itself — is back under the cursor.
  const HIDE_GRACE_MS = 450;
  let hideTimer = null;
  const cancelHide = () => { if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } };
  const hideNow = () => { cancelHide(); lastKey = ""; hud.hidden = true; };
  const show = (stack, room) => {
    place();
    const key = stack.join("|") + "#" + (room || "");
    if (!stack.length && !room) {
      if (hud.hidden) return;                       // already hidden — nothing to debounce
      cancelHide();
      hideTimer = setTimeout(() => { hideTimer = null; lastKey = ""; hud.hidden = true; }, HIDE_GRACE_MS);
      return;
    }
    cancelHide();
    if (key === lastKey) return;
    lastKey = key;
    hud.innerHTML = "";
    hud.hidden = false;
    if (stack.length) {
      hud.appendChild(mk("div", "lv-hoverhud-hit", [mk("span", "lv-hoverhud-k", t("Click")), label(stack[0])]));
      for (const eid of stack.slice(1)) {
        const b = mk("button", "lv-hoverhud-under", [mk("span", "lv-hoverhud-k", t("Under")), label(eid)]);
        b.title = opts.underTitle || t("This one is under the marker on top");
        b.addEventListener("click", () => { if (opts.onPickUnder) opts.onPickUnder(eid); });
        hud.appendChild(b);
      }
      if (stack.length > 1 && opts.stackHint) hud.appendChild(mk("div", "lv-hoverhud-hint", opts.stackHint));
    } else {
      const n = Object.values(lightsByEid).filter(l => l.area_name === room).length;
      const line = opts.roomLine ? opts.roomLine(room, n) : tn(n, "{room} — {n} device", "{room} — {n} devices", { room });
      hud.appendChild(mk("div", "lv-hoverhud-hit", [mk("span", "lv-hoverhud-k", t("Click")), line]));
    }
  };
  const onMove = (ev) => {
    if (ev.pointerType === "touch") return;
    if (hud.contains(ev.target)) { cancelHide(); return; }   // reading the HUD must not clear it
    if (opts.isDragging && opts.isDragging()) return;
    show(stackAt(ev.clientX, ev.clientY), roomAt(ev.clientX, ev.clientY));
  };
  isoDiv.addEventListener("pointermove", onMove);
  // Genuinely leaving the stage IS an unambiguous "done" — no grace needed,
  // unlike the mid-transit case show() itself now debounces.
  isoDiv.addEventListener("pointerleave", hideNow);
  isoDiv._psHudOff = () => {
    isoDiv.removeEventListener("pointermove", onMove);
    isoDiv.removeEventListener("pointerleave", hideNow);
    cancelHide();
    if (anchor.parentNode) anchor.parentNode.removeChild(anchor);
    isoDiv._psHudOff = null;
  };
  return stackAt;
}

// The pressed ring: appears at PRESS_RING_MS, fills over the rest of the
// hold, and turns gold (the .armed CSS class) when the hold is armed — the
// affordance a bare setTimeout-driven long press never has on its own.
// Exported so every long-press site on the map — not just wireUseSurface's
// own marker taps — can show the SAME ring instead of each growing its own.
export function pressRing(svg, cx, cy, r){
  if (!svg) return null;
  const NS = "http://www.w3.org/2000/svg";
  const c = document.createElementNS(NS, "circle");
  c.setAttribute("class", "lpress"); c.setAttribute("cx", cx); c.setAttribute("cy", cy); c.setAttribute("r", r);
  c.setAttribute("fill", "none"); c.setAttribute("stroke", "#fbbf24"); c.setAttribute("stroke-width", "1.6");
  c.setAttribute("pointer-events", "none");
  const circ = (2 * Math.PI * r).toFixed(1);
  c.setAttribute("stroke-dasharray", circ); c.setAttribute("stroke-dashoffset", circ);
  c.style.setProperty("--lv-ring-ms", `${HOLD_MS - PRESS_RING_MS}ms`);
  svg.appendChild(c);
  return c;
}
// A second tap on the same marker hard on the first (a double-tap, to zoom or
// not) is not a second switch: a light double-tapped switches once.
let _lastTap = null;
function _tapAgain(eid, e){
  const t = Number.isFinite(e.timeStamp) ? e.timeStamp : performance.now();
  const again = !!_lastTap && _lastTap.eid === eid && t - _lastTap.t <= 420 && Math.hypot(e.clientX - _lastTap.x, e.clientY - _lastTap.y) <= 44;
  _lastTap = again ? null : { eid, t, x: e.clientX, y: e.clientY };
  return again;
}
/** A placed device's height above its floor for Live Aboard (z_m, or null
 *  for its default), as Live Aboard draws it: Mapping's unsaved Height-row
 *  one (a `draft` entry it marked _z) first, else its record's in
 *  `committed` (light_positions_m) when decided (a height, or Default
 *  chosen: null), else the 3D file's (`file`: {lights, devices}, the entry
 *  in `section`; one never set on the record, Live Aboard still reads it
 *  there). The one lookup for the Heights list (atlas_heights.js) and the
 *  hover box. */
export function heightNow(eid, committed, draft, file, section){
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const d = draft && draft[eid];
  if (d && d._z) return num(d.z_m);
  const c = (committed || {})[eid];
  if (c && typeof c === "object" && Object.prototype.hasOwnProperty.call(c, "z_m")) return num(c.z_m);
  return num((((file || {})[section] || {})[eid] || {}).z_m);
}
/** Live Aboard's file (`file`: {lights, devices, ...}) as every view reads
 *  its heights: without the ones out of date (`gone`, the model's
 *  light_heights_gone: the device's record had its height decided and was
 *  removed since, by Auto position). The file keeps them for an older
 *  PadSpan; no view here reads them, so the height Auto position cleared
 *  never comes back. The same object when none is out of date. */
export function withoutGone(file, gone){
  const ids = gone instanceof Set ? [...gone] : Array.isArray(gone) ? gone : [];
  if (!file || typeof file !== "object" || !ids.length) return file;
  let out = null;
  for (const s of ["lights", "devices"]) {
    const sec = file[s];
    if (!sec || typeof sec !== "object") continue;
    for (const k of ids) {
      const e = sec[k];
      if (!e || typeof e !== "object" || !Object.prototype.hasOwnProperty.call(e, "z_m")) continue;
      out = out || { ...file };
      if (out[s] === sec) out[s] = { ...sec };
      const { z_m, ...rest } = e;
      if (Object.keys(rest).length) out[s][k] = rest; else delete out[s][k];
    }
  }
  return out || file;
}
/** Is this Atlas device a light fixture in Live Aboard (a light, or a fan)?
 *  Its height is then in Live Aboard's file under "lights", else "devices"
 *  (live_aboard_house.js takes its isFixture from here). */
export function isFixture(l){
  return !!l && (castsLight(l) || deviceClassOf(l).key === "fan");
}
/** Live Aboard's file as this screen last read it (atlas_aboard.js fileData:
 *  read when the panel was opened with Live Aboard on at Pro); null before
 *  that, or where nothing reads it. Never a read of its own. */
export const screenFile = (slot) => (_AB ? _AB.fileData(slot) : null);
/** A device's height on a screen with no Mapping draft (the Lights screen's
 *  hover box): as Live Aboard draws it, its record's (in `model`), else
 *  Live Aboard's file's as this screen last read it (screenFile), from the
 *  section Live Aboard reads `l` from, never one out of date; null for its
 *  default, and for a device with no placement (Live Aboard draws only
 *  placed devices, and Mapping's hover says none for it either). */
export function screenHeight(slot, model, eid, l){
  const m = model || {}, rec = (m.light_positions_m || {})[eid];
  if (!rec || typeof rec !== "object") return null;
  return heightNow(eid, m.light_positions_m, null, withoutGone(screenFile(slot), m.light_heights_gone), isFixture(l) ? "lights" : "devices");
}
/** Is this what Live Aboard's ⋯ "Tap a light to switch it" covers: a light
 *  or an LED strip (never a fan, a lock or a reading)? Both looks ask it. */
export const isTapLight = (eid, l) => String(eid).startsWith("light.") && !!l && castsLight(l);
/** The screen's ⋯ "Tap a light to switch it" (buildLightsMapCard hands it over as isoDiv._psLightTaps; read at each
 *  tap): unticked, a tap on a light switches nothing. Without it (any other host), as ever. The marker's tap and the
 *  hover box's "Under" pick (lights_panel.js) both ask this. */
export const tapSwitches = (isoDiv, eid, l0) => !(isTapLight(eid, l0) && typeof isoDiv._psLightTaps === "function" && !isoDiv._psLightTaps());
export function wireUseSurface(isoDiv, api){
  const q = (sel) => isoDiv.querySelectorAll(sel);
  const switches = (eid, l0) => tapSwitches(isoDiv, eid, l0);
  const svg = isoDiv.querySelector("svg");
  // A drawing the poll patched keeps its parts (drawStageSvg): the last
  // wiring comes off them first, so each is wired once, to this api: its
  // listeners, a press under way (its timers, ring and readout) and the
  // hover dimming (a touch screen never sends the mouseout).
  if (svg && svg._psUnwire) svg._psUnwire();
  const offs = [];
  const on = (n, type, fn) => { n.addEventListener(type, fn); offs.push(() => n.removeEventListener(type, fn)); };
  if (svg) svg._psUnwire = () => { for (const off of offs.splice(0)) off(); };
  const ringAt = (cx, cy, r) => pressRing(svg, cx, cy, r);
  const wirePress = (g, eid, cx, cy, ringR = 12) => {
    const l0 = api.lightsByEid[eid];
    if (!l0) return;
    g.style.touchAction = "none";
    const holdable = api.controlsFor(l0);
    const tracker = createHoldTracker({ canDrag: !!l0.dimmable && String(eid).startsWith("light.") });
    let ring = null, ringT = null, armT = null, dragBri = null, readout = null, lastSend = 0;
    const clearAll = () => {
      if (ringT) { clearTimeout(ringT); ringT = null; }
      if (armT) { clearTimeout(armT); armT = null; }
      if (ring) { try { ring.remove(); } catch (_) {} ring = null; }
      if (readout) { try { readout.remove(); } catch (_) {} readout = null; }
    };
    offs.push(clearAll);
    on(g, "pointerdown", (e) => {
      if (e.button !== undefined && e.button !== 0 && e.pointerType === "mouse") return;
      e.stopPropagation();
      try { g.setPointerCapture(e.pointerId); } catch (_) {}
      tracker.down(e.clientX, e.clientY, Number.isFinite(e.timeStamp) ? e.timeStamp : performance.now());
      if (holdable) {
        ringT = setTimeout(() => { if (tracker.active) ring = ringAt(cx, cy, ringR); }, PRESS_RING_MS);
        armT = setTimeout(() => {
          if (tracker.tick(performance.now()) === "arm") { if (ring) ring.classList.add("armed"); dragBri = null; }
        }, HOLD_MS);
      }
    });
    on(g, "pointermove", (e) => {
      if (!tracker.active) return;
      const r = tracker.move(e.clientX, e.clientY);
      if (r === "cancel") { clearAll(); return; }
      if (r && r.action === "drag") {
        e.preventDefault();
        if (dragBri === null) {
          const st = api.hass && api.hass.states ? api.hass.states[_teamOf(api.hass.states, eid) || eid] : null;
          const ex = exactDeviceOf(eid);
          // An exact device starts from its own brightness, or its look's.
          dragBri = ex ? (_exactBrightness(api.hass && api.hass.states, ex) ?? ex.lookBri ?? 128)
            : typeof st?.attributes?.brightness === "number" ? st.attributes.brightness : (lastBrightness(eid) || 128);
          // A new dim answers at once: the 180 ms spacing is within one
          // press, as in Live Aboard (live_aboard_use.js), not carried over
          // from the press before on the same light.
          lastSend = 0;
          if (ring) { ring.remove(); ring = null; }
          readout = document.createElement("div");
          readout.style.cssText = "position:fixed;z-index:10001;padding:4px 10px;border-radius:999px;font-size:13px;font-weight:800;"
            + "font-variant-numeric:tabular-nums;color:#111827;background:linear-gradient(135deg,#f59e0b,#fbbf24);"
            + "box-shadow:0 0 18px rgba(251,191,36,.6);pointer-events:none;font-family:Inter,system-ui,sans-serif";
          document.body.appendChild(readout);
        }
        const b = dragBrightness(dragBri, r.dy);
        readout.textContent = `${Math.round(b / 255 * 100)}%`;
        readout.style.left = `${e.clientX + 16}px`; readout.style.top = `${e.clientY - 14}px`;
        g._dragTarget = b;
        const now = Date.now();
        if (now - lastSend > 180 && api.hass) {
          lastSend = now;
          setLightBrightness(api.hass, eid, b).catch(() => {});
        }
      }
    });
    const finish = (e) => {
      if (!tracker.active) return;
      const r = e.type === "pointercancel" ? tracker.cancel() : tracker.up(Number.isFinite(e.timeStamp) ? e.timeStamp : performance.now());
      clearAll();
      try { g.releasePointerCapture(e.pointerId); } catch (_) {}
      // Motion has nothing to switch — holdable is false for it, so it can
      // never arm below. A tap says what it reads (api.toggle: toggleEntity's
      // readout); a long press opens its activity history (2026-11-13:
      // a stray tap covered the house with the full-screen history).
      if (l0.isMotion) { if (r === "tap") api.toggle(eid); else if (r === "open") api.openActivity(eid); return; }
      // A lock is never turned by a tap: tap or hold, its card opens, and the
      // card has Lock and Unlock (2026-11-13).
      if (l0.isLock) { if (r === "tap" || r === "open") api.openControls(eid); return; }
      if (r === "tap") { if (!_tapAgain(eid, e) && switches(eid, l0)) api.toggle(eid); return; }
      if (r === "open") { if (holdable) api.openControls(eid); else if (switches(eid, l0)) api.toggle(eid); return; }
      if (r === "drag-end") {
        const b = g._dragTarget;
        if (typeof b === "number" && api.hass) setLightBrightness(api.hass, eid, b).then(p => _tellProblems(api.toast, p)).catch(() => api.toast(t("Could not set brightness"), true));
        setTimeout(() => api.rerender(), 500);
      }
    };
    on(g, "pointerup", finish);
    on(g, "pointercancel", finish);
    on(g, "contextmenu", e => e.preventDefault());
    // Click is swallowed: the tracker already decided what the release meant.
    on(g, "click", e => { e.stopPropagation(); e.preventDefault(); });
  };
  q(".lhex").forEach(g => {
    wirePress(g, g.dataset.eid, Number(g.dataset.cx), Number(g.dataset.cy));
    on(g, "mouseover", () => { g.style.opacity = String(Math.max(0.2, (parseFloat(g.getAttribute("opacity")) || 1) * 0.75)); });
    on(g, "mouseout", () => { g.style.opacity = ""; });
    offs.push(() => { g.style.opacity = ""; });
  });
  q(".lhalo").forEach(c => wirePress(c, c.dataset.eid, Number(c.getAttribute("cx")), Number(c.getAttribute("cy")), Number(c.getAttribute("r")) + 2));
  // The code chip is drawn INSIDE the marker's own group (see codeChipSvg in
  // iso_lights.js) and has no wiring of its own any more — a tap there
  // bubbles to the SAME pointerdown/up pair wirePress just attached to the
  // marker, so it is identical to tapping the glyph: quick switches, a
  // genuine 500ms hold opens the controls. It used to be its own always-open
  // target; the owner never asked for that split and it is gone.
  q(".lroom").forEach(r => on(r, "click", (e) => { e.stopPropagation(); api.openRoom(r.dataset.room); }));
  // A tap on a device ☰'s type dims (it takes no taps: iso_lights.js) says why, in Live Aboard's words (live_aboard.js
  // dimmedNote); the sign on the map has the way back. Only a tap nothing else took (a live marker, a room's name, a
  // badge each stop theirs), and only while a type is picked (isoDiv._psDimmedWord, lights_map.js buildLightsMapCard).
  if (svg) on(svg, "click", (e) => {
    const what = typeof isoDiv._psDimmedWord === "function" ? isoDiv._psDimmedWord() : null;
    if (!what || typeof api.toast !== "function") return;
    const near = (g) => { const r = g.getBoundingClientRect(); return e.clientX >= r.left - 4 && e.clientX <= r.right + 4 && e.clientY >= r.top - 4 && e.clientY <= r.bottom + 4; };
    if (![...q(".lhex")].some(g => g.getAttribute("pointer-events") === "none" && near(g))) return;
    api.toast(t("Only {what} takes taps now: the rest is dimmed.", { what }));
    if (typeof isoDiv._psCount === "function") isoDiv._psCount("atlas_filter:dimmed_tap");
  });
  q(".lstack").forEach(st => on(st, "click", (e) => { e.stopPropagation(); api.openRoom(st.dataset.room, String(st.dataset.eids || "").split(",").filter(Boolean)); }));
  q(".lfloor").forEach(f => on(f, "click", (e) => { e.stopPropagation(); api.openFloor(f.dataset.z); }));
  // Door/window/lock barrier line (2026-09-22: "the ability to click
  // on the line... bring up a card that clearly says this door/window is
  // open, and the ability to open/close it"). Only present at all when the
  // renderer was asked for barrierHit — Bright/Pro tier, same gate as every
  // other placement/editing feature; free never draws this hit-path, so
  // there is nothing here for free to wire up either. A plain click is
  // safe (it only shows a card, never itself toggles anything), unlike the
  // builder's own hold-to-select gesture on the same element.
  q(".lbarhit").forEach(hb => on(hb, "click", (e) => {
    e.stopPropagation();
    const eid = hb.dataset.eid;
    if (!eid || !api.hass) return;
    const bar = {
      linked_entity_id: eid, invert_state: hb.dataset.invert === "1", name: hb.dataset.name || null,
      linked_opener_entity_id: hb.dataset.opener || null, linked_lock_entity_id: hb.dataset.lock || null,
    };
    openBarrierCard(api.hass, bar, api);
  }));
}

// ── The room / floor sheet ───────────────────────────────────────────────────
// The aggregate control: every device in a room (or on a storey) with one
// button each, plus "All lights off/on" — and, separately, the fans. Mounted
// on document.body, outside both hosts' shadow roots, so it is styled inline
// (the same reason the control card is). A bottom sheet on a phone, a
// centred card on a desktop.
const _S = {
  overlay: "position:fixed;inset:0;z-index:10000;background:rgba(3,8,5,.58);backdrop-filter:blur(6px);"
    + "-webkit-backdrop-filter:blur(6px);display:flex;justify-content:center;align-items:flex-end",
  sheet: "width:100%;max-width:520px;max-height:78vh;overflow:auto;padding:14px 16px 18px;box-sizing:border-box;"
    + "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
    + "border-radius:18px 18px 0 0;color:#e2e8f0;font-family:Inter,system-ui,sans-serif;box-shadow:0 -12px 50px rgba(0,0,0,.6)",
  // In Live Aboard's room panel (openAggregateSheet's o.into): the panel is the card round it.
  inPanel: "padding:12px 14px 6px;box-sizing:border-box;color:#e2e8f0;font-family:Inter,system-ui,sans-serif",
  // The lights' heading beside room controls' parts (room_controls.js S.head).
  listHead: "font-size:10px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:#94a3b8;margin:2px 0 2px;padding:6px 2px 0",
  head: "display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:10px",
  title: "font-weight:800;font-size:16px;letter-spacing:-.01em",
  sub: "font-size:12px;color:#94a3b8;margin-top:2px",
  act: "font-size:12px;font-weight:600;padding:6px 14px;border-radius:8px;cursor:pointer;min-height:36px;"
    + "background:rgba(255,255,255,.03);border:1px solid rgba(120,190,155,.18);color:rgba(226,240,232,.75)",
  actPrimary: "font-size:12px;font-weight:600;padding:6px 14px;border-radius:8px;cursor:pointer;min-height:36px;"
    + "color:#e2e8f0;background:#2d6a4f;border:1px solid #52b788",
  actions: "display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px",
  row: "display:flex;align-items:center;gap:10px;padding:8px 2px;border-bottom:1px solid rgba(120,190,155,.08)",
  code: "font-family:ui-monospace,monospace;font-weight:700;font-size:12px;min-width:34px",
  name: "flex:1;font-size:13px",
  onoff: (on) => "min-width:54px;min-height:32px;font-size:11px;font-weight:700;letter-spacing:.04em;padding:4px 13px;border-radius:999px;cursor:pointer;"
    + (on ? "background:linear-gradient(135deg,#f59e0b,#fbbf24);color:#111827;border:1px solid rgba(255,255,255,.25);box-shadow:0 0 14px rgba(251,191,36,.3)"
          : "background:rgba(255,255,255,.05);color:#fbbf24;border:1px solid rgba(251,191,36,.35)"),
  state: (on) => "display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;font-size:10px;font-weight:700;letter-spacing:.06em;"
    + (on ? "color:#3b82f6;background:rgba(59,130,246,.14);border:1px solid rgba(59,130,246,.5)"
          : "color:#94a3b8;background:rgba(255,255,255,.03);border:1px solid rgba(120,190,155,.18)"),
};
// The sheet is drawn from the lights it is handed, and drawn again from newer
// ones through the handle it returns (update(api, spec) → false once it was
// closed) — the hosts keep the room sheet live that way (openRoomSheet). A
// button's word follows what Home Assistant took: one that failed, or sent
// nothing (an unlock cancelled), shows what it showed before. An unavailable
// device's button is greyed out and says so; Home Assistant can't reach it.
// o.into: drawn into that element instead of over the page (Live Aboard's
// room panel beside the house), where o.stay keeps it open after a button
// (it doesn't cover the house) and o.onClose hears its ✕.
export function openAggregateSheet(api, spec, o = {}){
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const into = o && o.into ? o.into : null, stay = !!(o && o.stay);
  const overlay = into ? null : mk("div", _S.overlay);
  const desktop = !into && typeof window !== "undefined" && window.innerWidth > 768;
  if (desktop) overlay.style.alignItems = "center";
  let open = true, release = () => {};
  // Room controls (room_controls.js): a slider held in the sheet ends when it closes (letGo).
  let lastApi = api;
  const rcOf = (a) => (a && a.roomControls) || null;
  const close = () => { if (!open) return; open = false; (overlay || sheet).remove(); release();
    const rc = rcOf(lastApi); if (rc && typeof rc.letGo === "function") rc.letGo();
    if (o && typeof o.onClose === "function") o.onClose(); };
  const sheet = mk("div", into ? _S.inPanel : _S.sheet + (desktop ? ";border-radius:16px" : ""));
  // On a wall it takes the wall's card scale, as every card the Atlas opens does (dialog_keys.js showCard: never under
  // 1.35 there); not on the iPhone app's page, a phone in a hand (its data-app).
  const greyed = ";opacity:.45;cursor:default";
  let drawn = null;
  // before / after (room controls, room_controls.js, only while a screen has them on): {sig, draw()} parts drawn
  // above the list and below it. Without them the sheet, and what it is compared by, are as they always were.
  const fill = (api, { title, sub, who, items, actions, before, after }) => {
    lastApi = api;
    // Never drawn again while one of its sliders is held (a light changing mid-drag rebuilt it under the finger).
    if (drawn !== null && rcOf(api) && typeof rcOf(api).held === "function" && rcOf(api).held()) return;
    // Drawn again only when something it shows changed: drawing it on every
    // update would take a Reset's "Yes, clear it" away while it is read.
    const base = [title, sub || "", who || "", (actions || []).map(a => [a.label, !!a.primary]),
      items.map(l => { const w = stateWordOf(l, api.floodLatches, api.doorInvertByEid);
        return [l.entity_id, l.code, l.friendly_name, l.state, w && [w.text, w.lit, !!w.latched], !w && !!api.controlsFor(l)]; })];
    const sig = JSON.stringify(before || after ? [...base, before ? before.sig : null, after ? after.sig : null] : base);
    if (sig === drawn) return;
    drawn = sig;
    sheet.replaceChildren();
    const head = mk("div", _S.head);
    const hl = mk("div"); hl.appendChild(mk("div", _S.title, title)); hl.appendChild(mk("div", _S.sub, sub || ""));
    if (who) hl.appendChild(mk("div", _S.sub, who));
    head.appendChild(hl);
    head.appendChild(_closeX(close, _S.act));
    sheet.appendChild(head);
    if (actions && actions.length) {
      const row = mk("div", _S.actions);
      for (const a of actions) {
        const b = mk("button", a.primary ? _S.actPrimary : _S.act, a.label);
        b.addEventListener("click", () => { a.run(); if (!stay) close(); });
        row.appendChild(b);
      }
      sheet.appendChild(row);
    }
    if (before) { const n = before.draw(); if (n) sheet.appendChild(n); }
    // With room controls' parts round it, the room's own list gets its heading as they have theirs.
    if ((before || after) && items.length) { const lh = mk("div", _S.listHead, t("Lights")); lh.setAttribute("data-room-lights", ""); sheet.appendChild(lh); }
    for (const l of items) {
      const row = mk("div", _S.row);
      const col = classBorder(l, "#52b788");
      const na = l.state === "unavailable";
      row.appendChild(mk("span", _S.code + `;color:${col}`, l.code));
      row.appendChild(mk("span", _S.name + (na ? ";opacity:.55" : ""), l.friendly_name));
      const unavailableBtn = () => { const b = mk("button", _S.onoff(false) + greyed, t("Unavailable")); b.disabled = true; return b; };
      const sw = stateWordOf(l, api.floodLatches, api.doorInvertByEid);
      if (sw) {
        row.appendChild(mk("span", _S.state(sw.lit), sw.text));
        if (l.isLock && na) row.appendChild(unavailableBtn());
        else if (l.isLock) {
          const b = mk("button", _S.onoff(sw.locked), sw.locked ? t("Unlock") : t("Lock"));
          let locked = sw.locked;   // the state, not the label: the label is in the panel's language
          b.addEventListener("click", async (e) => {
            e.stopPropagation();
            const wasLocked = locked;
            // Unlock asks first (toggleEntity): the word changes once Home Assistant took it, never on the press.
            if (await api.toggle(l.entity_id) === true) { locked = !wasLocked; b.style.cssText = _S.onoff(locked); b.textContent = locked ? t("Unlock") : t("Lock"); }
          });
          row.appendChild(b);
        } else if (l.isFlood && sw.latched && api.onFloodReset) {
          const wrap = mk("span");
          const makeResetBtn = () => {
            const b = mk("button", _S.act + ";padding:3px 10px;min-height:26px;font-size:10px", t("Reset"));
            b.addEventListener("click", (e) => {
              e.stopPropagation();
              wrap.innerHTML = "";
              const yes = mk("button", _S.act + ";padding:3px 10px;min-height:26px;font-size:10px;background:#7f1d1d;border-color:#dc2626;color:#fecaca", t("Yes, clear it"));
              const no = mk("button", _S.act + ";padding:3px 10px;min-height:26px;font-size:10px", t("No"));
              yes.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; api.onFloodReset(l.entity_id); });
              no.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; wrap.appendChild(makeResetBtn()); });
              wrap.appendChild(yes); wrap.appendChild(no);
            });
            return b;
          };
          wrap.appendChild(makeResetBtn());
          row.appendChild(wrap);
        }
        if (mayMarkNotLeak(l, api.floodLatches, api.onNotLeakSensor)) {
          const wrap = mk("span");
          const small = _S.act + ";padding:3px 10px;min-height:26px;font-size:10px";
          const makeBtn = () => {
            const b = mk("button", small, t("Not a leak sensor"));
            b.addEventListener("click", (e) => {
              e.stopPropagation();
              wrap.innerHTML = "";
              const yes = mk("button", small, t("Yes, not a leak sensor"));
              const no = mk("button", small, t("No"));
              yes.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; api.onNotLeakSensor(l.entity_id); });
              no.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; wrap.appendChild(makeBtn()); });
              wrap.appendChild(yes); wrap.appendChild(no);
            });
            return b;
          };
          wrap.appendChild(makeBtn());
          row.appendChild(wrap);
        }
      } else {
        // Controllable, no special word — light/wled/partition/fan's plain
        // generic On/Off (+ optional Controls "⋯") button.
        const on = l.state === "on";
        if (na) row.appendChild(unavailableBtn());
        else {
          const b = mk("button", _S.onoff(on), on ? t("On") : t("Off"));
          let isOn = on;   // the state, not the label: the label is in the panel's language
          b.addEventListener("click", async (e) => {
            e.stopPropagation();
            const nowOn = isOn;
            isOn = !nowOn; b.style.cssText = _S.onoff(isOn); b.textContent = isOn ? t("On") : t("Off");
            // The new word stays only if Home Assistant took it (toggleEntity resolves true).
            if (await api.toggle(l.entity_id) !== true) { isOn = nowOn; b.style.cssText = _S.onoff(nowOn); b.textContent = nowOn ? t("On") : t("Off"); }
          });
          row.appendChild(b);
        }
        if (api.controlsFor(l)) {
          const more = mk("button", _S.act + ";min-height:30px;padding:3px 10px", "⋯");
          more.title = t("Controls");
          more.addEventListener("click", () => { if (!stay) close(); api.openControls(l.entity_id); });
          row.appendChild(more);
        }
      }
      sheet.appendChild(row);
    }
    if (after) { const n = after.draw(); if (n) sheet.appendChild(n); }
  };
  fill(api, spec);
  if (overlay) { overlay.appendChild(sheet); release = _showCard(sheet, { overlay, close }); }
  else into.appendChild(sheet);
  return { update: (nextApi, nextSpec) => { if (!open) return false; fill(nextApi, nextSpec); return true; }, close };
}
// The two sheets the map opens. setMany(eids, on) is the host's aggregate
// action (optimistic, batched per domain).
/** The scenes and scripts Home Assistant puts in a room (its area: the
 *  entity's own, else its device's), by name, at most `max`: the room
 *  sheet's one-tap buttons, as neonplan3d's room panel offers them. */
export function roomScenes(hass, room, max = 6){
  const ents = (hass && hass.entities) || {}, devs = (hass && hass.devices) || {}, areas = (hass && hass.areas) || {};
  const want = String(room || "").trim().toLowerCase();
  if (!want) return [];
  const out = [];
  for (const [eid, e] of Object.entries(ents)) {
    if (!/^(scene|script)\./.test(eid) || !e || e.hidden || e.disabled_by || e.hidden_by) continue;
    const aid = e.area_id || (e.device_id && devs[e.device_id] && devs[e.device_id].area_id) || null;
    const area = aid && areas[aid];
    if (!area || String(area.name || "").trim().toLowerCase() !== want) continue;
    const st = hass.states && hass.states[eid];
    if (!st || st.state === "unavailable") continue;
    out.push({ eid, name: String((st.attributes && st.attributes.friendly_name) || e.name || eid.split(".")[1]) });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name)).slice(0, max);
}
/** Who PadSpan places in `room`, in a line for the room sheet: "Here: Alex,
 *  Sam, +1 unknown phone", or null with nobody there. est: what
 *  padspan_ha/occupancy_estimate answers — the people Overview's Occupancy
 *  card lists, each with the room their phone or tag puts them in (known
 *  people by name, anyone else as Overview words them). */
export function whoInRoom(est, room){
  const want = String(room || "").trim().toLowerCase();
  if (!want) return null;
  const names = [];
  let phones = 0, someone = 0;
  for (const p of (est && Array.isArray(est.people)) ? est.people : []) {
    if (!p || String(p.room || "").trim().toLowerCase() !== want) continue;
    if (p.kind === "known") names.push(String(p.name || t("Someone")));
    else if (p.name === "Someone") someone++;
    else phones++;
  }
  if (phones) names.push(tn(phones, "+{n} unknown phone", "+{n} unknown phones"));
  if (someone) names.push(t("+{n} someone", { n: someone }));
  return names.length ? t("Here: {names}", { names: names.join(", ") }) : null;
}
// How often an open room sheet asks again who is in it: the occupancy
// sensor's own interval (sensor.py PadSpanOccupancyCoordinator).
const WHO_EVERY_MS = 30000;
/** Are people shown on this screen: the Show people setting (PadSpan Pro)
 *  and this screen's ⋯ "People" line not unticked — the 3D view's own rule
 *  (live_aboard.js showP, over the same per-screen pref). slot: the screen
 *  ("atlas", the sidebar; "builder", Mapping). Hidden there, the room sheet
 *  names no one: its host hands this as api.peopleShown. */
export function peopleShownOn(slot, settings, tier){
  return tierAtLeast(tier, "pro") && !!settings && settings.atlas_3d_people === true && screenShowLine(slot, "people") !== false;
}
function _roomSheetSpec(api, lights, room, onlyEids, who){
  const agg = roomAggregate(lights, room, api.floodLatches);
  const only = onlyEids ? new Set(onlyEids) : null;
  const items = agg.all.filter(l => !only || only.has(l.entity_id));
  // All on and All off switch only what they would change, and never what
  // Home Assistant can't reach; with nothing to change, the button is not there.
  const reachable = new Set(items.filter(l => l.state !== "unavailable").map(l => l.entity_id));
  const byEid = new Map(items.map(l => [l.entity_id, l]));
  const split = (eids) => {
    const here = eids.filter(e => reachable.has(e));
    return { on: here.filter(e => byEid.get(e).state === "on"), off: here.filter(e => byEid.get(e).state !== "on") };
  };
  const lightSw = split(agg.lightEids), fanSw = split(agg.fanEids);
  // Room controls (room_controls.js; api.roomControls only while one of its parts is on for this screen, api.roomParts
  // saying which: Audio, Shades, Thermostats): a status line, Room off first in the row, Audio above the list, Shades and
  // Climate below it. Never on the unplaced chip's sheet.
  const rc = !only && api.roomControls ? api.roomControls.sheet(room, { lightsOn: lightSw.on, setMany: api.setMany, parts: api.roomParts }) : null;
  const parts = [];
  if (agg.lightsTotal) parts.push(t("Lights {on}/{n}", { on: agg.lightsOn, n: agg.lightsTotal }));
  if (agg.fansTotal) parts.push(t("Fans {on}/{n}", { on: agg.fansOn, n: agg.fansTotal }));
  if (agg.motionTotal) parts.push(agg.motionActive ? t("Motion ×{n}", { n: agg.motionActive }) : t("Motion clear"));
  if (agg.airTotal) parts.push(t("Air {word}", { word: airQualityWord(agg.airWorst) }));
  if (agg.floodActive) parts.push(t("⚠ Emergency ×{n}", { n: agg.floodActive }));
  const actions = [];
  if (rc && rc.roomOff) actions.push(rc.roomOff);
  if (lightSw.on.length) actions.push({ label: t("All lights off"), run: () => api.setMany(lightSw.on, false) });
  if (lightSw.off.length) actions.push({ label: t("All lights on"), primary: true, run: () => api.setMany(lightSw.off, true) });
  if (fanSw.on.length) actions.push({ label: t("Fans off"), run: () => api.setMany(fanSw.on, false) });
  if (fanSw.off.length) actions.push({ label: t("Fans on"), run: () => api.setMany(fanSw.off, true) });
  // The room's unplaced devices spread round it in one tap (placeRoomDevices).
  // The host hands placeRoom and unplacedIn only where this user may place
  // devices; otherwise there is no such button.
  const nPlace = typeof api.placeRoom === "function" && typeof api.unplacedIn === "function" ? api.unplacedIn(room) : 0;
  if (nPlace > 0) actions.push({ label: t("Place {n} around the room", { n: nPlace }), run: () => api.placeRoom(room) });
  // Announce in this room (views/tell.js openAnnounce): only while the house has Tell a person on (api.tell), never on
  // the unplaced chip's sheet. Whether something there can speak is the backend's to say when it is sent.
  if (!only && api.tell && typeof api.tell.room === "function") actions.push({ label: t("Announce…"), run: () => api.tell.room(room) });
  // The room's own scenes and scripts, one tap each (never on the unplaced chip's sheet).
  if (!only && api.hass && typeof api.hass.callService === "function") {
    for (const sc of roomScenes(api.hass, room)) {
      actions.push({ label: `▶ ${sc.name}`, run: () => {
        const [domain] = sc.eid.split(".");
        Promise.resolve(api.hass.callService(domain, "turn_on", { entity_id: sc.eid }))
          .then(() => api.toast && api.toast(sc.name))
          .catch((e) => api.toast && api.toast(t("Could not run {name}: {why}", { name: sc.name, why: errorText(e) }), true));
      } });
    }
  }
  const whoLine = only || api.peopleShown !== true ? null : who;
  // Energy (energy_map.js; api.energy only while this screen has it on): the room's metered devices below the rest.
  // Never on the unplaced chip's sheet; a room with no metering gains nothing.
  const en = !only && api.energy ? api.energy.sheet(room) : null;
  // The room's temperature and humidity are the status line's: their sensors' own rows would say it again.
  const shown = rc && rc.status ? items.filter(l => !l.isTemp && !l.isHumidity) : items;
  if (en) {
    const prev = rc ? rc.after : null;
    const after = { sig: JSON.stringify([prev ? prev.sig : null, en.sig]),
      draw: () => { const frag = document.createElement("div"); const a = prev ? prev.draw() : null; if (a) frag.appendChild(a); frag.appendChild(en.draw()); return frag; } };
    return { title: room, sub: parts.join(" · "), who: [rc && rc.status, whoLine].filter(Boolean).join(" · ") || null, items: shown, actions,
             before: rc ? rc.before : null, after };
  }
  if (rc) return { title: room, sub: parts.join(" · "), who: [rc.status, whoLine].filter(Boolean).join(" · ") || null,
    items: shown, actions, before: rc.before, after: rc.after };
  return { title: only ? t("Unplaced in {room}", { room }) : room, sub: parts.join(" · "), who: whoLine, items, actions };
}
/** A menu's rows, the one way the Atlas's menus are drawn: Live Aboard's Views ▾, Walls ▾, View ▾, Rooms ▾ and floor
 *  list (live_aboard.js openMenu) and the regrouped Atlas's Go to ▾, Walls ▾ and folded floors (views/atlas_homes.js,
 *  the host hands it in). Into `m`, each of `items`: {text, act, on?, check? (a switch: on is its tick), del? (its ✕
 *  forgets it), title?, data?, disabled?, badge? (a floor's number), swatch? ([background, ground, accent]: a look's),
 *  dot? (a floor's activity)}, {head} (a group's small heading), {note} (a plain line), {seg: [{text, on, act}]} (a row
 *  of choices) or null (a line between). o = {cls: {row, head, note, seg, x, sw}, pick(fn) (the click listener that runs
 *  fn), badge(n), dot(d)}. */
export function menuRows(m, items, o){
  const doc = m.ownerDocument || document, c = o.cls;
  const d = (tag, cls) => { const n = doc.createElement(tag); if (cls) n.className = cls; return n; };
  for (const it of items) {
    if (!it) { m.appendChild(d("hr")); continue; }
    if (it.head || it.note) { const h = d("div", it.head ? c.head : c.note); h.textContent = it.head || it.note; m.appendChild(h); continue; }
    if (it.seg) {
      const row = d("div", c.seg);
      row.setAttribute("role", "group");
      for (const s of it.seg) {
        const b = d("button");
        b.type = "button"; b.textContent = s.text;
        b.setAttribute("aria-pressed", String(!!s.on));
        b.addEventListener("click", o.pick(s.act));
        row.appendChild(b);
      }
      m.appendChild(row);
      continue;
    }
    const row = d("div", c.row), b = d("button");
    b.type = "button"; b.textContent = it.text;
    const fb = Number.isInteger(it.badge) && o.badge ? o.badge(it.badge) : null;
    if (fb) b.prepend(fb);
    if (Array.isArray(it.swatch)) {
      const sw = d("span", c.sw);
      sw.style.background = `linear-gradient(135deg,${it.swatch[0]} 0 42%,${it.swatch[1]} 42% 66%,${it.swatch[2]} 66%)`;
      b.prepend(sw);
    }
    const dot = it.dot && o.dot ? o.dot(it.dot) : null;
    if (dot) b.appendChild(dot);
    if (it.title) b.title = it.title;
    if (it.data) b.setAttribute(`data-${it.data}`, "");
    b.setAttribute("role", it.on === undefined ? "menuitem" : it.check ? "menuitemcheckbox" : "menuitemradio");
    if (it.on !== undefined) b.setAttribute("aria-checked", String(!!it.on));
    if (it.disabled) b.disabled = true;
    b.addEventListener("click", o.pick(it.act));
    row.appendChild(b);
    if (it.del) {
      const x = d("button", c.x);
      // i18n context: homes
      x.type = "button"; x.textContent = "✕"; x.title = t("Forget \"{name}\"", { name: it.text });
      // i18n context: -
      x.setAttribute("aria-label", x.title);
      x.addEventListener("click", o.pick(it.del));
      row.appendChild(x);
    }
    m.appendChild(row);
  }
}
/** The room sheet. Returns its handle: the host hands every newer api and
 *  lights to update(api, lights) while it is open (false once closed), so
 *  the sheet shows the house as it is now, not as it was when it opened.
 *  o: openAggregateSheet's (Live Aboard's room panel draws it into itself). */
export function openRoomSheet(api, lights, room, onlyEids, o = {}){
  let cur = { api, lights }, who = null, askedAt = -Infinity;
  const spec = () => _roomSheetSpec(cur.api, cur.lights, room, onlyEids, who);
  const sheet = openAggregateSheet(api, spec(), o);
  // Who is here (whoInRoom): asked on opening, then again at most every
  // WHO_EVERY_MS while open, and only while this screen shows people
  // (api.peopleShown, peopleShownOn). Never on the unplaced chip's sheet; a
  // failed call leaves the line as it was.
  const ask = () => {
    const hass = cur.api.hass;
    if (onlyEids || cur.api.peopleShown !== true || !hass || typeof hass.callWS !== "function" || Date.now() - askedAt < WHO_EVERY_MS) return;
    askedAt = Date.now();
    Promise.resolve().then(() => hass.callWS({ type: "padspan_ha/occupancy_estimate" }))
      .then((est) => { who = whoInRoom(est, room); sheet.update(cur.api, spec()); }, () => {});
  };
  ask();
  return {
    update(nextApi, nextLights){
      cur = { api: nextApi, lights: nextLights };
      if (!sheet.update(nextApi, spec())) return false;
      ask();
      return true;
    },
    close: sheet.close,
  };
}
/** The lights one button stands for where several overlap in the 3D look (live_aboard.js "Lights as buttons"):
 *  each with its own switch, and all of them on or off. */
export function openLightsSheet(api, lights, eids){
  const only = new Set(eids), items = lights.filter(l => only.has(l.entity_id)), ids = items.map(l => l.entity_id);
  const on = items.filter(l => l.state === "on").length;
  openAggregateSheet(api, { title: t("{n} lights here", { n: items.length }), sub: t("{n} on", { n: on }), items,
    actions: [{ label: t("All off"), run: () => api.setMany(ids, false) }, { label: t("All on"), primary: true, run: () => api.setMany(ids, true) }] });
}
// Read-only info classes the floor sheet always lists — not already counted
// via lightEids/fanEids, and not conditional the way motion/air/flood are
// just above (those earn their own clause because they also drive the
// summary line's word). By class key, so a new always-show class is one
// entry here, not another hand-typed flag on the filter line.
const _FLOOR_SHEET_ALWAYS = new Set(["door", "temp", "humidity", "lock"]);
export function openFloorSheet(api, lights, model, z){
  const floors = (model && model.floors) || [];
  // The floor the drawing put at this storey (floorIdAtLevel). Matching
  // x.level found nothing on a real install — HA floors usually have no
  // level, Number(null) is 0 — so every badge but the lowest said "No floor
  // record", and a floor listed first by name could open for another
  // storey's badge, its "All lights on" switching the wrong floor (review
  // round 13).
  const frame = fabricFrame(model || {}, floors, 150, 0);
  const fid = floorIdAtLevel(frame, model, floors, z);
  const f = fid ? floors.find(x => String(x.id) === fid) : null;
  if (!fid) { api.toast(t("No floor record for this storey")); return; }
  const onSlab = floorIdsOnSlab(frame, model, floors, z);
  const agg = floorAggregate(lights, model, onSlab, api.floodLatches);
  // The room sheet shows every class via agg.all; this hand-typed inclusion
  // list only ever named lights/fans/active-motion/air/alarming-flood, so a
  // door, temp, humidity or lock on this floor never appeared here at all —
  // found in the Phase 2a registry audit, 2026-09-19. By class KEY, not by
  // flag, so this stays one line however many classes end up in the set.
  // Motion on THIS plate — every active sensor in the house was listed on
  // every floor's sheet under a header counting only this one's (round 15).
  const items = lights.filter(l => agg.lightEids.includes(l.entity_id) || agg.fanEids.includes(l.entity_id)
    || (l.isMotion && l.state === "on" && onSlab.has(lightFloorId(l, model)))
    || (l.isAir && onSlab.has(lightFloorId(l, model))) || (l.isFlood && floodIsAlarming(l, api.floodLatches) && onSlab.has(lightFloorId(l, model)))
    || (_FLOOR_SHEET_ALWAYS.has(lightClassOf(l)) && onSlab.has(lightFloorId(l, model))));
  const parts = [`Lights ${agg.lightsOn}/${agg.lightsTotal}`];
  if (agg.fansTotal) parts.push(t("Fans {on}/{n}", { on: agg.fansOn, n: agg.fansTotal }));
  if (agg.motionActive) parts.push(t("Motion ×{n}", { n: agg.motionActive }));
  // Like motion: only worth a word on the floor line when something is up.
  if (agg.airTotal && agg.airWorst > 0) parts.push(t("Air {word}", { word: airQualityWord(agg.airWorst) }));
  if (agg.floodActive) parts.push(t("⚠ Emergency ×{n}", { n: agg.floodActive }));
  const actions = [];
  if (agg.lightEids.length) {
    actions.push({ label: t("All lights off"), run: () => api.setMany(agg.lightEids, false) });
    actions.push({ label: t("All lights on"), primary: true, run: () => api.setMany(agg.lightEids, true) });
  }
  if (agg.fanEids.length) actions.push({ label: t("Fans off"), run: () => api.setMany(agg.fanEids, false) });
  openAggregateSheet(api, { title: floorNameAtLevel(frame, model, floors, z) || (f && f.name) || t("Floor {n}", { n: z }), sub: parts.join(" · "), items, actions });
}

// ── Weekly activity calendar (motion sensors) ────────────────────────────────
// The owner: motion sensors have nothing to switch, so a quick tap opens this
// instead of the read-only toast — "a calendar saying when the room last saw
// activity in the last week... fully filled by the hour." Bucketing is pure
// (motionWeeklyGrid) so the day/hour maths is tested without a browser; the
// fetch + render sit next to it, same split as roomAggregate/openRoomSheet.
//
// Scoped to the ONE entity tapped — a paired motion+occupancy primary (see
// computeMotionOccupancyPairs) shows only its own half's history, not its
// secondary's too. Good enough for how most houses are wired; merging both
// halves is a real extension, just not this one.

// history: [{state, ts}], ts in ms, any order — "on" holds until the next
// entry (or endMs for the last one). dayStarts is local midnight, oldest
// first; grid[d][h] is true if the entity was "on" for any moment of that
// local hour on day d.
export function motionWeeklyGrid(history, endMs, days = 7) {
  const endDay = new Date(endMs);
  endDay.setHours(0, 0, 0, 0);
  const startDay = new Date(endDay);
  startDay.setDate(startDay.getDate() - (days - 1));

  const dayStarts = [];
  for (let d = 0; d < days; d++) {
    const ds = new Date(startDay);
    ds.setDate(ds.getDate() + d);
    dayStarts.push(ds.getTime());
  }
  const windowEnd = dayStarts[days - 1] + 86400000;

  const grid = dayStarts.map(() => new Array(24).fill(false));
  const events = (history || [])
    .filter(e => e && Number.isFinite(e.ts))
    .slice()
    .sort((a, b) => a.ts - b.ts);

  for (let i = 0; i < events.length; i++) {
    if (events[i].state !== "on") continue;
    const stop = Math.min(i + 1 < events.length ? events[i + 1].ts : endMs, windowEnd);
    let cur = Math.max(events[i].ts, dayStarts[0]);
    // Walk the "on" interval one local hour at a time — Date arithmetic
    // (not a fixed 3600000ms step) so a DST-shortened or -lengthened day
    // still lands each moment in the hour a wall clock would show.
    while (cur < stop) {
      const dt = new Date(cur);
      const dayIdx = Math.round(
        (new Date(dt.getFullYear(), dt.getMonth(), dt.getDate()).getTime() - dayStarts[0]) / 86400000
      );
      if (dayIdx >= 0 && dayIdx < days) grid[dayIdx][dt.getHours()] = true;
      const nextHour = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate(), dt.getHours() + 1, 0, 0, 0).getTime();
      cur = Math.min(nextHour, stop);
    }
  }
  return { dayStarts, days, grid };
}

const _CAL_S = {
  wrap: "display:grid;grid-template-columns:26px repeat(7,1fr);gap:2px;margin-top:6px",
  hourLbl: "font-size:10px;color:#94a3b8;text-align:right;padding-right:4px;line-height:14px",
  dayLbl: "font-size:10px;color:rgba(226,240,232,.65);text-align:center;font-weight:700;padding-bottom:3px",
  cellOff: "width:100%;aspect-ratio:1;border-radius:3px;background:rgba(255,255,255,.04)",
  cellOn: "width:100%;aspect-ratio:1;border-radius:3px;background:#3b82f6;box-shadow:0 0 5px rgba(59,130,246,.6)",
};
// How it works on the flat map, in the regrouped Atlas (views/atlas_homes.js, This screen): every tap and hold on it, by
// thing, in the words the first-run box and the header already use; Live Aboard has its own card (live_aboard.js showHint).
function _flatHowto(from){
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const overlay = mk("div", _S.overlay);
  if (typeof window !== "undefined" && window.innerWidth > 768) overlay.style.alignItems = "center";
  let release = () => {};
  const close = () => { overlay.remove(); release(); };
  const sheet = mk("div", _S.sheet + ";border-radius:16px;max-width:520px");
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("data-homes-howto", "");
  const head = mk("div", _S.head);
  head.appendChild(mk("div", _S.title, t("How it works")));
  head.appendChild(_closeX(close, _S.act));
  sheet.appendChild(head);
  const ul = mk("ul", "margin:0;padding:0 0 0 18px;font-size:14px;line-height:1.5;color:#e2e8f0");
  for (const line of [t("Tap a light to switch it. Press and hold it for brightness, colour, effects and fan speed; hold a dimmable light and slide up or down to dim it. Tap a room name for everything in the room. Tap a sensor to read it; hold a motion tile for its last 7 days."),
                      t("Tap a floor's numbered badge for everything on that floor. Double tap a room's floor to zoom in on it; pinch, or ctrl and the wheel, to zoom."),
                      t("Layers decides what this screen draws, Scenes changes the whole house, This screen holds the rest. The floors, Flat or 3D and the zoom are on the map's right edge.")]) {
    ul.appendChild(mk("li", "margin:0 0 8px", line));
  }
  sheet.appendChild(ul);
  overlay.appendChild(sheet);
  release = _showCard(sheet, { overlay, close, from });
}
// hass.callApi is the standard authenticated REST helper every HA frontend
// panel already has (the same connection object as callWS) — plain history
// isn't cleanly a websocket command, so this is the one place this file
// reaches for it instead.
export async function openActivityCalendar(hass, eid) {
  if (!hass) return;
  const st = hass.states[eid];
  const name = (st && st.attributes && st.attributes.friendly_name) || eid;
  const now = Date.now();
  const days = 7;
  const startOfWindow = new Date(now);
  startOfWindow.setDate(startOfWindow.getDate() - (days - 1));
  startOfWindow.setHours(0, 0, 0, 0);

  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const overlay = mk("div", _S.overlay);
  const desktop = typeof window !== "undefined" && window.innerWidth > 768;
  if (desktop) overlay.style.alignItems = "center";
  let release = () => {};
  const close = () => { overlay.remove(); release(); };
  const sheet = mk("div", _S.sheet + (desktop ? ";border-radius:16px" : ""));
  const head = mk("div", _S.head);
  const hl = mk("div"); hl.appendChild(mk("div", _S.title, name)); hl.appendChild(mk("div", _S.sub, t("Activity — last 7 days")));
  head.appendChild(hl);
  head.appendChild(_closeX(close, _S.act));
  sheet.appendChild(head);
  const body = mk("div", "font-size:12px;color:#94a3b8", t("Loading…"));
  sheet.appendChild(body);
  overlay.appendChild(sheet);
  release = _showCard(sheet, { overlay, close });

  try {
    const raw = await hass.callApi(
      "GET",
      `history/period/${encodeURIComponent(startOfWindow.toISOString())}?filter_entity_id=${encodeURIComponent(eid)}&minimal_response&no_attributes`
    );
    const history = ((raw && raw[0]) || [])
      .map(r => ({ state: r.state, ts: Date.parse(r.last_changed) }))
      .filter(r => Number.isFinite(r.ts));
    const { dayStarts, grid } = motionWeeklyGrid(history, now, days);

    body.textContent = "";
    const totalOnHours = grid.reduce((a, row) => a + row.filter(Boolean).length, 0);
    body.appendChild(mk("div", "font-size:12px;color:#94a3b8;margin-bottom:6px",
      totalOnHours ? tn(totalOnHours, "Tripped in {n} hour this week.", "Tripped in {n} hours this week.") : t("No activity in the last 7 days.")));

    const gridEl = mk("div", _CAL_S.wrap);
    gridEl.appendChild(mk("div"));
    for (const ds of dayStarts) gridEl.appendChild(mk("div", _CAL_S.dayLbl, new Date(ds).toLocaleDateString(undefined, { weekday: "short" })));
    for (let h = 0; h < 24; h++) {
      gridEl.appendChild(mk("div", _CAL_S.hourLbl, h % 3 === 0 ? String(h) : ""));
      for (let d = 0; d < dayStarts.length; d++) {
        const on = grid[d][h];
        const cell = mk("div", on ? _CAL_S.cellOn : _CAL_S.cellOff);
        cell.title = `${new Date(dayStarts[d]).toLocaleDateString()} ${String(h).padStart(2, "0")}:00 — ${on ? "activity" : "quiet"}`;
        gridEl.appendChild(cell);
      }
    }
    body.appendChild(gridEl);
  } catch (_err) {
    body.textContent = t("Could not load history.");
  }
}

// ── The control card ─────────────────────────────────────────────────────────
// Capability-driven: on/off always; brightness, RGB colour and effect each
// appear only when the light offers them; a fan gets speed, preset,
// oscillate and direction, each only when the entity offers it. Reached
// from the code chip, the "⋯" on an index row, or a hold, on strip-class
// lights (WLED, ESPHome partition), plain dimmables and fans alike. Mounted
// on document.body so it isn't clipped by a panel's scroll container —
// outside every shadow root, so it is styled inline.
// api = { toast(msg, isErr), rerender(), onEdit(eid)? (admin: the pencil) }
function _mkEl(tag, attrs = {}, children = []){
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
// Vacation Mode's banner. Disable asks first (2026-10-25: one tap on this
// banner, dead center on a wall screen, turned it off mid-trip and the house
// sat dark for 11 days). "Keep it on" takes Disable's place at the right
// end and "Turn off" sits at the far left, so a second stray tap keeps it
// on. The question outlasts the card's re-renders for 10 s.
let _vacAskUntil = 0, _vacAskTimer = null;
function _vacBanner(host) {
  const el = _mkEl;
  let node = null;
  const swap = () => { if (node && node.isConnected) node.replaceWith(_vacBanner(host)); };
  if (Date.now() < _vacAskUntil) {
    const turnOff = el("button", {
      class: "btn inline danger",
      onclick: async () => {
        turnOff.disabled = true;
        _vacAskUntil = 0;
        const ok = host.onVacationModeDisable && await host.onVacationModeDisable();
        if (!ok) swap();
      },
    }, t("Turn off"));
    node = el("div", { class: "lv-vacation", role: "alertdialog" }, [
      el("span", { class: "lv-vacation-label", style: "flex-basis:100%" }, t("Turn off Vacation Mode? The lights stop acting like someone is home.")),
      turnOff,
      el("button", { class: "btn inline", style: "margin-left:auto", onclick: () => { _vacAskUntil = 0; swap(); } }, t("Keep it on")),
    ]);
    clearTimeout(_vacAskTimer);
    _vacAskTimer = setTimeout(() => { if (Date.now() >= _vacAskUntil) swap(); }, _vacAskUntil - Date.now() + 50);
    return node;
  }
  const pctLbl = el("span", { style: "font-variant-numeric:tabular-nums;white-space:nowrap" }, `${host.vacationModeIntensity || 100}%`);
  const slider = document.createElement("input");
  slider.type = "range"; slider.min = "5"; slider.max = "100"; slider.step = "5";
  slider.className = "lv-vacation-slider";
  slider.value = String(host.vacationModeIntensity || 100);
  slider.addEventListener("input", () => { pctLbl.textContent = `${slider.value}%`; });
  slider.addEventListener("change", () => host.onVacationModeIntensity && host.onVacationModeIntensity(parseInt(slider.value, 10)));
  node = el("div", { class: "lv-vacation" }, [
    el("span", {}, "🌴"),
    el("span", { class: "lv-vacation-label" }, t("Vacation mode on")),
    // Turned back on within 3 weeks of a trip, it carries on with that
    // trip's routine (vacation_mode.resumable), and says so.
    host.vacationModeResumed ? el("span", { class: "muted", style: "font-size:11px" }, t("same routine as the last trip")) : null,
    host.vacationModeEnds ? el("span", { class: "muted", style: "font-size:11px" }, `ends ${host.vacationModeEnds}`) : null,
    el("span", { class: "lv-vacation-slider-wrap" }, [
      el("span", { class: "muted", style: "font-size:11px" }, t("Energy saving")),
      slider,
      pctLbl,
    ]),
    host.onVacationOptions ? el("button", { class: "btn inline", onclick: () => _vacOptsToggle(host, true, node.parentNode) }, t("Options")) : null,
    // Pinned right, where "Keep it on" comes up, even when the row wraps.
    el("button", { class: "btn inline", style: "margin-left:auto", onclick: () => _vacAskOff(host, node) }, t("Disable")),
  ]);
  return node;
}
/** Turn off asked for (the banner's Disable, the regrouped Atlas's Scenes → Turn off): the banner asks "Turn off
 *  Vacation Mode?" for 10 s, Turn off or Keep it on. */
function _vacAskOff(host, node){
  _vacAskUntil = Date.now() + 10000;
  if (node && node.isConnected) node.replaceWith(_vacBanner(host));
}
// Vacation Mode's trip options (0.38.172), each off until set: only after
// dark, an end date, pause while someone is home, a bedtime, a max on-time.
// One box, opened from the banner or the Whole house bar. The same node is
// kept across the card's re-renders, so a half-typed date is not lost.
// It closes as every card the Atlas opens does (dialog_keys.js showCard): its ✕, a press anywhere else, Escape; the
// focus goes back to Options. It stays in the map's card, where its looks are (styles.css .lv-vacation-opts).
let _vacOptsOpen = false, _vacOptsNode = null, _vacOptsRelease = null;
function _vacOptsToggle(host, open, card) {
  if (open && _vacOptsOpen && _vacOptsNode && _vacOptsNode.isConnected) open = false;   // Options again: it closes
  _vacOptsOpen = open;
  if (!open) {
    if (_vacOptsNode) _vacOptsNode.remove();
    _vacOptsNode = null;
    const r = _vacOptsRelease; _vacOptsRelease = null;
    if (r) r();
    return;
  }
  if (!card) return;
  const box = _vacOptionsBox(host);
  card.appendChild(box);
  // Open while it is (each new map card takes the same box: off the page for a moment as it moves).
  if (!_vacOptsRelease) _vacOptsRelease = _showCard(box, { close: () => _vacOptsToggle(host, false), modal: false, open: () => _vacOptsOpen && _vacOptsNode === box });
}
/** The Vacation Mode options box closed, if open: the page that shows it leaves (lights_panel.js disconnectedCallback),
 *  so its Escape is not left waiting for a box nobody sees. */
export function closeVacationOptions(){ if (_vacOptsOpen) _vacOptsToggle(null, false); }
// What both hosts hand the card about the options, from their settings.
export function vacationOptionsOf(s) {
  s = s || {};
  return { dark_only: !!s.vacation_mode_dark_only, dark_offset_min: s.vacation_mode_dark_offset_min || 0,
           end_at: s.vacation_mode_end_at || 0, pause_home: !!s.vacation_mode_pause_home,
           bedtime: s.vacation_mode_bedtime || "", max_on_min: s.vacation_mode_max_on_min || 0,
           max_lights: s.vacation_mode_max_lights || 0,
           anchors: Array.isArray(s.vacation_mode_anchors) ? s.vacation_mode_anchors.slice() : [],
           source: s.vacation_mode_source === "month" ? "month" : "last_week",
           running: !!s.vacation_mode_enabled,
           trip_source: s.vacation_mode_trip_source === "last_week" ? "last_week" : "month",
           zigbee_twins: s.zigbee_twins || null };   // the Evening lights leave a Zigbee device's duplicate copy out
}
export function vacationEndsText(s) {
  const ts = s && s.vacation_mode_end_at;
  if (!ts) return "";
  return new Date(ts * 1000).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
function _vacOptionsBox(host) {
  if (_vacOptsNode) return _vacOptsNode;
  const el = _mkEl;
  const o = host.vacationOptions || {};
  const status = el("span", { class: "lv-status" }, "");
  const save = async (patch) => {
    status.textContent = t("Saving…");
    const ok = host.onVacationOptions && await host.onVacationOptions(patch);
    const said = status.textContent = ok ? t("Saved ✓") : t("Not saved");
    setTimeout(() => { if (ok && status.textContent === said) status.textContent = ""; }, 2000);
    return ok;
  };
  const row = (label, control, note) => el("div", { class: "lv-vac-opt" }, [
    el("div", { class: "lv-vac-opt-main" }, [el("span", { class: "lv-vac-opt-lbl" }, label), control]),
    note ? el("div", { class: "muted lv-vac-opt-note" }, note) : null,
  ]);
  // A tick inside its own label, the label the target (finger-sized where the screen is touched: styles.css).
  const check = (key, on, name) => {
    const c = document.createElement("input");
    c.type = "checkbox"; c.checked = !!on;
    if (name) c.setAttribute("aria-label", name);
    c.addEventListener("change", async () => { if (!await save({ [key]: c.checked })) c.checked = !c.checked; });
    return el("label", { class: "lv-vac-check" }, [c]);
  };
  const select = (key, value, choices) => {
    const sel = document.createElement("select");
    sel.className = "lv-select";
    for (const [v, t] of choices) sel.appendChild(el("option", { value: String(v) }, t));
    sel.value = String(value);
    if (sel.value !== String(value)) sel.value = String(choices[0][0]);
    sel.addEventListener("change", () => save({ [key]: parseInt(sel.value, 10) }));
    return sel;
  };
  // Where each weekday's routine comes from (2026-10-31): last week
  // or the monthly average. Fixed for a trip when it is turned on.
  const SRC = { last_week: t("Last week"), month: t("Monthly average") };
  const srcNote = el("div", { class: "muted lv-vac-opt-note" }, "");
  const paintSrcNote = () => {
    srcNote.textContent = t("Last week: each day plays like the same day last week. Monthly average: each weekday from the last month's average.")
      + (o.running ? " " + (o.trip_source === "last_week" ? t("This trip plays from last week; a change applies the next time Vacation Mode is turned on.")
        : t("This trip plays from the monthly average; a change applies the next time Vacation Mode is turned on.")) : "");
  };
  const srcBtns = Object.entries(SRC).map(([v, t]) => {
    const b = el("button", { type: "button", "aria-pressed": String((o.source || "last_week") === v) }, t);
    b.addEventListener("click", async () => {
      const was = o.source || "last_week";
      const paint = (cur) => srcBtns.forEach((x, i) => x.setAttribute("aria-pressed", String(Object.keys(SRC)[i] === cur)));
      paint(v);
      if (await save({ vacation_mode_source: v })) o.source = v; else paint(was);
    });
    return b;
  });
  const srcSeg = el("span", { class: "lv-vac-seg", role: "group", "aria-label": t("Routine from") }, srcBtns);
  paintSrcNote();
  // After dark, with how long after sunset.
  const dark = el("span", { class: "lv-vac-inline" }, [
    check("vacation_mode_dark_only", o.dark_only, t("Only after dark")),
    select("vacation_mode_dark_offset_min", o.dark_offset_min || 0, [
      [-30, t("from 30 min before sunset")], [0, t("from sunset")], [15, t("from 15 min after")], [30, t("from 30 min after")],
      [60, t("from an hour after")], [90, t("from 90 min after")], [120, t("from 2 hours after")]]),
  ]);
  // The trip's end: a local date and time.
  const pad = (n) => String(n).padStart(2, "0");
  const toLocal = (ts) => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const end = document.createElement("input");
  end.type = "datetime-local";
  end.className = "lv-preset-name";
  if (o.end_at) end.value = toLocal(o.end_at);
  end.addEventListener("change", async () => {
    const ts = end.value ? Math.round(new Date(end.value).getTime() / 1000) : 0;
    if (!await save({ vacation_mode_end_at: ts })) end.value = o.end_at ? toLocal(o.end_at) : "";
    else o.end_at = ts;
  });
  const endClear = el("button", { class: "btn inline", onclick: async () => { end.value = ""; if (await save({ vacation_mode_end_at: 0 })) o.end_at = 0; } }, t("No end"));
  // Bedtime.
  const bed = document.createElement("input");
  bed.type = "time";
  bed.className = "lv-preset-name";
  bed.value = o.bedtime || "";
  bed.addEventListener("change", async () => { if (!await save({ vacation_mode_bedtime: bed.value })) bed.value = o.bedtime || ""; else o.bedtime = bed.value; });
  const bedClear = el("button", { class: "btn inline", onclick: async () => { bed.value = ""; if (await save({ vacation_mode_bedtime: "" })) o.bedtime = ""; } }, t("None"));
  // Evening lights (anchors): a tick per light Vacation Mode switches (the
  // server's list: no group helpers, no team followers), up to 10. A saved
  // one that is gone is listed too, so it can be unticked.
  const anchors = new Set(o.anchors || []);
  const anchorList = el("div", { class: "lv-vac-anchors", role: "group", "aria-label": t("Evening lights") }, t("Loading…"));
  const anchorTick = ([eid, name]) => {
    const c = document.createElement("input");
    c.type = "checkbox"; c.checked = anchors.has(eid);
    c.addEventListener("change", async () => {
      if (c.checked && anchors.size >= 10) { c.checked = false; status.textContent = t("Up to 10 evening lights"); return; }
      c.checked ? anchors.add(eid) : anchors.delete(eid);
      if (!await save({ vacation_mode_anchors: [...anchors] })) { c.checked ? anchors.delete(eid) : anchors.add(eid); c.checked = !c.checked; }
      else o.anchors = [...anchors];
    });
    return el("label", { class: "lv-vac-inline" }, [c, name]);
  };
  if (host.onVacationLights) {
    Promise.resolve().then(() => host.onVacationLights()).catch(() => null).then((lights) => {
      anchorList.textContent = "";
      const known = new Set((lights || []).map((l) => l[0]));
      const gone = [...anchors].filter((eid) => !known.has(eid)).map((eid) => [eid, t("{eid} (not found)", { eid })]);
      // A Zigbee device's duplicate copy is left out, unless it is ticked (zigbee_twins.js).
      const all = [...(lights || []).filter(([eid]) => anchors.has(eid) || !(TW && TW.duplicateOf(eid, o))), ...gone];
      if (!all.length) anchorList.textContent = lights ? t("No lights to choose from.") : t("Could not load the lights.");
      for (const l of all) anchorList.appendChild(anchorTick(l));
    });
  }
  // Preview: what the next 24 hours would look like.
  const previewOut = el("div", { class: "lv-vac-preview", "aria-live": "polite" }, "");
  const hm = (ts) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const showPreview = (r) => {
    previewOut.textContent = "";
    const lights = (r && r.lights) || [];
    if (r && r.source) previewOut.appendChild(el("div", { class: "lv-vac-opt-lbl" },
      r.source === "month" ? t("From the monthly average") : t("From last week")));
    if (!lights.length) {
      previewOut.appendChild(el("div", { class: "muted" },
        r && r.routine === "none" ? t("Nothing yet: there is no light history to learn a routine from.") : t("Nothing would be switched in the next 24 hours.")));
      return;
    }
    for (const l of lights) {
      previewOut.appendChild(el("div", { class: "lv-vac-preview-row" }, [
        el("span", { class: "lv-vac-opt-lbl" }, l.anchor ? t("{name} (evening light)", { name: l.name }) : l.name),
        el("span", { class: "muted" }, l.on.map(([a, b]) => `${hm(a)}–${hm(b)}`).join(", ")),
      ]));
    }
  };
  const previewBtn = el("button", { class: "btn inline", onclick: async () => {
    if (previewBtn.disabled) return;
    previewBtn.disabled = true;
    previewOut.textContent = t("Working it out…");
    let r = null;
    try { r = host.onVacationPreview ? await host.onVacationPreview() : null; } catch (e) { r = null; }
    finally { previewBtn.disabled = false; }
    if (r) showPreview(r); else previewOut.textContent = t("Could not make the preview.");
  } }, t("Show the next 24 hours"));
  _vacOptsNode = el("div", { class: "lv-vacation lv-vacation-opts", role: "dialog", "aria-label": t("Vacation Mode options") }, [
    el("div", { class: "lv-vac-opt-head" }, [
      el("span", { class: "lv-vacation-label" }, t("🌴 Vacation Mode options")),
      host.helpBtn ? host.helpBtn("vacation_mode") : null,
      status,
      _closeX(() => _vacOptsToggle(host, false), "margin-left:auto"),
    ]),
    el("div", { class: "lv-vac-opt" }, [
      el("div", { class: "lv-vac-opt-main" }, [el("span", { class: "lv-vac-opt-lbl" }, t("Routine from")), srcSeg]),
      srcNote,
    ]),
    row(t("Only after dark"), dark, t("Lights it would turn on during the day stay off.")),
    row(t("Ends"), el("span", { class: "lv-vac-inline" }, [end, endClear]),
      t("It turns itself off then, and you get the same notice as when it's turned off.")),
    row(t("Pause while someone is home"), check("vacation_mode_pause_home", o.pause_home, t("Pause while someone is home")),
      t("Anyone in Home Assistant's People at home: nothing is switched until they leave. Nothing is forced off.")),
    row(t("Bedtime"), el("span", { class: "lv-vac-inline" }, [bed, bedClear]),
      t("Every light it runs goes off from about then until 5 am. The time moves up to 20 minutes either way each night.")),
    row(t("Longest on"), select("vacation_mode_max_on_min", o.max_on_min || 0, [
      [0, t("no limit")], [60, t("1 hour")], [120, t("2 hours")], [180, t("3 hours")], [240, t("4 hours")], [360, t("6 hours")]]),
      t("A light it turned on goes off after this, and stays off as long.")),
    row(t("Most lights on at once"), select("vacation_mode_max_lights", o.max_lights || 0, [
      [0, t("no limit")], [1, "1"], [2, "2"], [3, "3"], [4, "4"], [6, "6"], [8, "8"], [12, "12"]]),
      t("Lights it already has on keep their place; the rest wait. Evening lights and lights turned on by hand don't count.")),
    host.onVacationLights ? row(t("Evening lights"), anchorList,
      t("On when they were on in the evening last week (or on average), like a porch or hall light, and off at bedtime; turned off in the evening, one comes back on within 5 minutes. Up to 10.")) : null,
    host.onVacationPreview ? row(t("Preview"), previewBtn,
      t("What it would switch over the next 24 hours, with these options. Nothing is switched.")) : null,
    previewOut,
    el("div", { class: "muted lv-vac-opt-note" },
      t("binary_sensor.padspan_vacation_mode shows it in Home Assistant, and the padspan_ha_vacation_mode event fires on every change, for your own automations.")),
  ]);
  return _vacOptsNode;
}
// What both hosts hand openControlCard about a light, from the one registry
// fetch they share — so the sidebar and the builder can't drift (they have
// before). `wled` is present only for a light of HA's WLED integration: it
// turns on the card's Advanced tab (views/wled_advanced.js).
export function controlApiFor(reg, eid, { tier, addons, isAdmin } = {}){
  const platform = reg && reg.platformMap ? reg.platformMap[eid] : null;
  return {
    ip: (reg && reg.ipMap && reg.ipMap[eid]) || null,
    // addons: the install's add-ons (settings.addons_licensed): WLED's Advanced tab is Advanced smart lighting's too.
    wled: platform === "wled" ? { tier: tier || null, addons: Array.isArray(addons) ? addons : [], isAdmin: !!isAdmin } : null,
  };
}

const COLOUR_SEND_MS = 900;   // how often a colour being picked is sent (openControlCard)

export function openControlCard(hass, eid, api){
  if (!hass) return;
  // A power team's wall dimmer or bulb opens the team's card: the team's light, with the power and each bulb in it.
  const team = _teamOf(hass.states, eid);
  const placed = eid;                  // what was held: the pencil edits it, where it is on the map
  if (team && team !== eid && hass.states[team]) eid = team;
  const st = hass.states[eid];
  if (!st) return;
  const el = _mkEl;
  const toast = api && api.toast ? api.toast : () => {};
  const rerender = api && api.rerender ? api.rerender : () => {};
  const attrs = st.attributes || {};
  const effectList = Array.isArray(attrs.effect_list) ? attrs.effect_list : [];
  const rgb = Array.isArray(attrs.rgb_color) ? attrs.rgb_color : [255, 255, 255];
  const toHex = (c) => "#" + c.map(v => Math.max(0, Math.min(255, v | 0)).toString(16).padStart(2, "0")).join("");
  const fromHex = (hex) => { const n = parseInt(hex.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };

  const overlay = document.createElement("div");
  overlay.style.cssText = "position:fixed;inset:0;background:rgba(3,8,5,.62);z-index:10000;"
    + "display:flex;align-items:center;justify-content:center;"
    + "backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)";
  let release = () => {}, teamStop = null;
  const close = () => { overlay.remove(); release(); if (teamStop) { teamStop(); teamStop = null; } };
  const isTeam = !!team && team === eid;

  const box = el("div", { style:
    "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
    + "border-radius:16px;padding:20px;width:300px;max-width:90vw;"
    + (isTeam ? "max-height:88vh;overflow:auto;box-sizing:border-box;" : "")
    + "color:#e2e8f0;font-family:Inter,system-ui,sans-serif;"
    + "box-shadow:0 20px 60px rgba(0,0,0,.65),0 0 30px rgba(82,183,136,.08),inset 0 1px 0 rgba(255,255,255,.05)" });

  const smallBtn = "background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.18);border-radius:8px;"
    + "color:#94a3b8;font-size:13px;cursor:pointer;padding:3px 8px;line-height:1;flex-shrink:0";
  box.appendChild(el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;gap:10px" }, [
    el("div", { style: "font-weight:700;font-size:15px;letter-spacing:-.01em" }, attrs.friendly_name || eid),
    // Admin only: the pencil jumps to Mapping → Lights with THIS light
    // selected — the build ↔ use loop closed from the use side.
    ...(api && api.onEdit ? [el("button", { title: t("Edit this light in Mapping → Lights"), style: smallBtn + ";margin-left:auto",
      onclick: () => { close(); api.onEdit(placed); } }, "✎")] : []),
    _closeX(close, smallBtn + (api && api.onEdit ? "" : ";margin-left:auto")),
  ]));

  // The service domain is the entity's own — this card serves fans too.
  const domain = String(eid).split(".")[0];
  // lock.* has no on/off at all (gap #8, best-in-class roadmap: the first
  // domain generalized beyond light/fan) — "locked" is its lit/normal
  // state, lock/unlock are its services, and a jammed lock is neither, so
  // it reads as "not locked" (offers Lock as the recovery action) with its
  // own warning line below rather than a misleading Turn On/Off button.
  const isLockDomain = domain === "lock";
  // An exact device: on/off and brightness go through its one path, and
  // "on" is the device's own (not a segment's flag).
  const ex = domain === "light" ? exactDeviceOf(eid) : null;
  const on = isLockDomain ? st.state === "locked" : (ex ? _exactReported(hass.states, eid) : st.state) === "on";
  // Home Assistant can't reach it: the card says so where Turn On was, and
  // every control on it is greyed out. Details (below) still opens.
  const na = st.state === "unavailable";
  const onBtn = el("button", {
    style: "width:100%;margin-bottom:14px;padding:10px;font-weight:700;font-size:13px;border-radius:10px;cursor:pointer;"
      + "letter-spacing:.02em;transition:filter .15s ease;"
      + (on ? "background:linear-gradient(135deg,#f59e0b,#fbbf24);color:#111827;border:1px solid rgba(255,255,255,.25);box-shadow:0 0 18px rgba(251,191,36,.35);"
            : "background:rgba(255,255,255,.05);color:#fbbf24;border:1px solid rgba(251,191,36,.35);")
      + (na ? "opacity:.45;cursor:default;" : ""),
    onclick: async () => {
      // Unlock asks first (confirmUnlock); Cancel leaves the card open.
      if (isLockDomain && on && !await confirmUnlock(attrs.friendly_name || eid)) return;
      if (ex) {
        for (const e of ex.group) setOptimistic(e, on ? "off" : "on");
        close();
        try { _tellProblems(toast, await exactPower(hass, eid, !on, { source: "atlas" })); }
        catch (e) { for (const e2 of ex.group) clearOptimistic(e2); toast(on ? t("Could not turn it off") : t("Could not turn it on"), true); }
        setTimeout(rerender, 400);
        return;
      }
      const data = { entity_id: eid };
      if (!on && domain === "light" && !isTeam) {
        const bri = lastBrightness(eid);
        if (bri !== null) data.brightness = bri;
      }
      const svc = isLockDomain ? (on ? "unlock" : "lock") : (on ? "turn_off" : "turn_on");
      for (const m of isTeam ? TEAM.teamMembers(hass.states, eid) : [eid]) setOptimistic(m, isLockDomain ? (on ? "unlocked" : "locked") : (on ? "off" : "on"));
      try { await hass.callService(domain, svc, data); } catch (e) { clearOptimistic(eid); }
      close();
      setTimeout(rerender, 400);
    },
  }, na ? t("Unavailable") : isLockDomain ? (on ? t("Unlock") : t("Lock")) : (on ? t("Turn Off") : t("Turn On")));
  onBtn.disabled = na;
  box.appendChild(onBtn);
  // Home Assistant's own dialog for this entity (history, settings, anything
  // this card doesn't offer): closes the card, then asks Home Assistant. Not
  // on a wall (api.kiosk, ?kiosk=1): nothing there leaves the page, as
  // scene_row.js keeps it, and the dialog's settings lead off it.
  const details = () => (api && api.kiosk ? null : el("button", {
    style: "display:block;margin:12px auto 0;padding:4px 8px;background:none;border:none;cursor:pointer;"
      + "font-size:12px;color:#8ee5b4;text-decoration:underline;font-family:inherit",
    onclick: () => { close(); openMoreInfo(eid); },
  }, t("Details")));
  if (isLockDomain && st.state === "jammed") {
    box.appendChild(el("div", { style: "font-size:12px;color:#f87171;margin:-8px 0 12px" }, t("⚠ Lock is jammed")));
  }

  // ── Fan card ─────────────────────────────────────────────────────────
  if (domain === "fan") {
    const lblStyle = "font-size:12px;color:#94a3b8;margin-bottom:4px";
    const selStyle = "width:100%;background:#1a2e1e;color:#52b788;border:1px solid #2d4a36;border-radius:8px;padding:6px";
    const pillStyle = (active) => "flex:1;padding:8px;border-radius:8px;cursor:pointer;font-weight:700;font-size:12px;"
      + (active ? "background:rgba(52,211,153,.18);color:#6ee7b7;border:1px solid rgba(52,211,153,.45);"
                : "background:rgba(255,255,255,.04);color:#94a3b8;border:1px solid rgba(120,190,155,.18);");
    const call = async (svc, data) => {
      try { await hass.callService("fan", svc, { entity_id: eid, ...data }); }
      catch (e) { toast(t("Could not set fan {what}", { what: svc }), true); }
      setTimeout(rerender, 400);
    };
    if (typeof attrs.percentage === "number" || Number.isFinite(Number(attrs.percentage))) {
      const cur = Math.max(0, Math.min(100, Number(attrs.percentage) || 0));
      const step = Math.max(1, Math.round(Number(attrs.percentage_step) || 1));
      const pctLbl = el("div", { style: lblStyle }, t("Speed: {pct}%", { pct: cur }));
      const pct = document.createElement("input");
      pct.type = "range"; pct.min = "0"; pct.max = "100"; pct.step = String(step); pct.value = String(cur);
      pct.style.cssText = "width:100%;accent-color:#34d399";
      pct.disabled = na;
      pct.addEventListener("input", () => { pctLbl.textContent = t("Speed: {pct}%", { pct: pct.value }); });
      pct.addEventListener("change", () => call("set_percentage", { percentage: parseInt(pct.value, 10) }));
      box.appendChild(el("div", { style: "margin-bottom:12px" }, [pctLbl, pct]));
    }
    if (Array.isArray(attrs.preset_modes) && attrs.preset_modes.length) {
      const sel = document.createElement("select");
      sel.style.cssText = selStyle;
      sel.disabled = na;
      for (const m of attrs.preset_modes) {
        const o = document.createElement("option"); o.value = m; o.textContent = m;
        if (m === attrs.preset_mode) o.selected = true;
        sel.appendChild(o);
      }
      sel.addEventListener("change", () => call("set_preset_mode", { preset_mode: sel.value }));
      box.appendChild(el("div", { style: "margin-bottom:12px" }, [el("div", { style: lblStyle }, t("Preset")), sel]));
    }
    const row = el("div", { style: "display:flex;gap:8px" });
    if (typeof attrs.oscillating === "boolean") {
      row.appendChild(el("button", { style: pillStyle(attrs.oscillating),
        onclick: () => call("oscillate", { oscillating: !attrs.oscillating }) }, attrs.oscillating ? t("Oscillating ✓") : t("Oscillate")));
    }
    if (attrs.direction === "forward" || attrs.direction === "reverse") {
      const nxt = attrs.direction === "forward" ? "reverse" : "forward";
      row.appendChild(el("button", { style: pillStyle(false), title: attrs.direction === "forward" ? t("Currently forward") : t("Currently reverse"),
        onclick: () => call("set_direction", { direction: nxt }) }, attrs.direction === "forward" ? t("⟳ Forward") : t("⟲ Reverse")));
    }
    for (const b of row.childNodes) b.disabled = na;
    if (row.childNodes.length) box.appendChild(row);
    const det = details();
    if (det) box.appendChild(det);
    overlay.appendChild(box);
    release = _showCard(box, { overlay, close });
    return;
  }

  // Dimmability is a CAPABILITY, not a current value: Home Assistant drops
  // the brightness attribute entirely while a light is off, so testing the
  // attribute hid the slider on every light that was off — which is exactly
  // when you open this card to set a level. supported_color_modes is
  // present in both states; every mode except onoff/unknown carries
  // brightness. ...and supported_color_modes is NOT stable for WLED: the
  // same unit reports ['rgb'] in one state and ['onoff'] in another as
  // segments and effects change. Three independent kinds of evidence, any
  // one of which is enough: the modes say so, the light is reporting a
  // brightness right now, or it is effect-capable (that hardware dims).
  const modes = Array.isArray(attrs.supported_color_modes) ? attrs.supported_color_modes : [];
  const dimmable = modes.some(m => m !== "onoff" && m !== "unknown")
    || typeof attrs.brightness === "number"
    || effectList.length > 0;
  const capLbl = "font-size:11px;color:#94a3b8;margin-bottom:5px;text-transform:uppercase;letter-spacing:.06em";
  if (dimmable) {
    const pct = (v) => Math.round((v / 255) * 100);
    const cur = ex ? (_exactBrightness(hass.states, ex) ?? ex.lookBri ?? 255)
      : typeof attrs.brightness === "number" ? attrs.brightness : 255;
    const briText = (v) => t("Brightness: {pct}%", { pct: pct(v) }) + (on ? "" : " · " + t("turns the light on"));
    const briLbl = el("div", { style: capLbl }, briText(cur));
    const bri = document.createElement("input");
    bri.type = "range"; bri.min = "1"; bri.max = "255"; bri.value = String(cur);
    bri.style.cssText = "width:100%;accent-color:#fbbf24;height:20px;cursor:pointer";
    bri.disabled = na;
    bri.addEventListener("input", () => { briLbl.textContent = briText(bri.value); });
    bri.addEventListener("change", async () => {
      try { _tellProblems(toast, await setLightBrightness(hass, eid, parseInt(bri.value, 10))); }
      catch (e) { toast(t("Could not set brightness"), true); }
      setTimeout(rerender, 400);
    });
    box.appendChild(el("div", { style: "margin-bottom:12px" }, [briLbl, bri]));
  }

  // White that goes from warm to cool (Hue White Ambiance and the like): a
  // slider over the light's own range, and for a bulb with no colour at all
  // a Warm and a Cool chip. Colour bulbs that also do white get the slider
  // beside their colour. A white-only bulb reports an rgb_color too while on
  // (Home Assistant works one out from its white), which is no colour it can
  // take: its modes decide, not that.
  const colourModes = modes.some(m => ["rgb", "rgbw", "rgbww", "hs", "xy"].includes(m));
  const whiteOnly = modes.includes("color_temp") && !colourModes;
  if (modes.includes("color_temp")) {
    const kMin = Math.round(Number(attrs.min_color_temp_kelvin)) || 2000;
    const kMax = Math.max(kMin, Math.round(Number(attrs.max_color_temp_kelvin)) || 6500);
    const clampK = (k) => Math.max(kMin, Math.min(kMax, Math.round(k)));
    const curK = Number(attrs.color_temp_kelvin);
    const ctText = (k) => (k ? t("Color temperature: {k} K", { k }) : t("Color temperature")) + (on ? "" : " · " + t("turns the light on"));
    const ctLbl = el("div", { style: capLbl }, ctText(curK > 0 ? clampK(curK) : null));
    const ct = document.createElement("input");
    ct.type = "range"; ct.min = String(kMin); ct.max = String(kMax); ct.step = "1";
    ct.value = String(curK > 0 ? clampK(curK) : Math.round((kMin + kMax) / 2));
    // Warm at the left, as the chips below read.
    ct.style.cssText = "width:100%;height:20px;cursor:pointer;accent-color:#fde68a";
    ct.disabled = na;
    const sendK = async (k) => {
      try { await hass.callService("light", "turn_on", { entity_id: eid, color_temp_kelvin: k }); }
      catch (e) { toast(t("Could not set color temperature"), true); }
      setTimeout(rerender, 400);
    };
    ct.addEventListener("input", () => { ctLbl.textContent = ctText(parseInt(ct.value, 10)); });
    ct.addEventListener("change", () => sendK(parseInt(ct.value, 10)));
    const ctBox = el("div", { style: "margin-bottom:12px" }, [ctLbl, ct]);
    if (whiteOnly) {
      const chip = (label, k) => {
        const b = el("button", {
          style: "flex:1;padding:7px;border-radius:8px;cursor:pointer;font-weight:700;font-size:12px;"
            + "background:rgba(255,255,255,.04);color:#e2e8f0;border:1px solid rgba(120,190,155,.18)",
          onclick: () => { ct.value = String(k); ctLbl.textContent = ctText(k); sendK(k); },
        }, label);
        b.disabled = na;
        return b;
      };
      ctBox.appendChild(el("div", { style: "display:flex;gap:8px;margin-top:8px" }, [chip(t("Warm"), clampK(2700)), chip(t("Cool"), clampK(6500))]));
    }
    box.appendChild(ctBox);
  }

  // Colour has the same instability: a currently reported rgb_color is
  // proof on its own, so either kind of evidence keeps the control.
  if (colourModes || (Array.isArray(attrs.rgb_color) && !whiteOnly)) {
    const colorInput = document.createElement("input");
    colorInput.type = "color";
    colorInput.value = toHex(rgb);
    colorInput.style.cssText = "width:52px;height:32px;border:1px solid rgba(120,190,155,.26);border-radius:8px;"
      + "background:rgba(255,255,255,.04);cursor:pointer;padding:2px";
    colorInput.disabled = na;
    // The light follows the picker while it is open. A browser says "change" only when the picker closes, so a colour
    // chosen there did nothing until then (the owner, 2026-12-11: "It worked but at some later point"). The first at
    // once, then the latest at most every COLOUR_SEND_MS: a team is a message to each of its bulbs.
    let colourSent = colorInput.value, colourWait = null;
    const sendColour = async () => {
      const hex = colourSent = colorInput.value;
      try { await hass.callService("light", "turn_on", { entity_id: eid, rgb_color: fromHex(hex) }); }
      catch (e) { toast(t("Could not set colour"), true); }
    };
    const follow = () => {
      if (colourWait || colorInput.value === colourSent) return;
      sendColour();
      colourWait = setTimeout(() => { colourWait = null; follow(); }, COLOUR_SEND_MS);
    };
    colorInput.addEventListener("input", follow);
    colorInput.addEventListener("change", () => {
      if (colourWait) { clearTimeout(colourWait); colourWait = null; }
      if (colorInput.value !== colourSent) sendColour();
      setTimeout(rerender, 400);
    });
    box.appendChild(el("div", { style: "margin-bottom:12px;display:flex;align-items:center;gap:10px" }, [
      el("span", { style: capLbl.replace("margin-bottom:5px;", "") }, t("Color")), colorInput,
    ]));
    // A light that shares a power team's colour (power_team_card.js colourTeamOf): whose, so its moving by itself is no surprise.
    const sharer = !isTeam && TEAM && TEAM.colourTeamOf ? TEAM.colourTeamOf(hass.states, eid) : null;
    if (sharer) {
      const tn = ((hass.states[sharer] || {}).attributes || {}).friendly_name || sharer;
      box.appendChild(el("div", { "data-colour-team": sharer, style: "font-size:11px;color:#94a3b8;margin:-6px 0 12px;line-height:1.45" },
        t("Shares its colour with {team}. On and off are its own.", { team: tn })));
    }
  }

  if (effectList.length && !isTeam) {
    const effSel = document.createElement("select");
    effSel.style.cssText = "width:100%;background:rgba(15,26,18,.9);color:#8ee5b4;border:1px solid rgba(120,190,155,.26);"
      + "border-radius:8px;padding:7px;font-size:12px;cursor:pointer";
    effSel.disabled = na;
    for (const eff of effectList) {
      const o = document.createElement("option");
      o.value = eff; o.textContent = eff;
      if (eff === attrs.effect) o.selected = true;
      effSel.appendChild(o);
    }
    effSel.addEventListener("change", async () => {
      try { await hass.callService("light", "turn_on", { entity_id: eid, effect: effSel.value }); } catch (e) {}
    });
    box.appendChild(el("div", {}, [el("div", { style: capLbl }, t("Effect")), effSel]));
    // The device registry's own configuration_url — WLED (and most ESPHome
    // devices) set this to the unit's local web UI, so it's already known
    // from the same registry fetch gatherLights uses for Brand, no extra
    // round trip. Only shown here, in the WLED-specific block, per the ask
    // ("when drilling into the wled controls") — a plain light has no
    // per-device web UI worth surfacing.
    if (api && api.ip) {
      box.appendChild(el("div", { style: "font-size:11px;color:#64748b;margin-top:8px;text-align:center" }, [
        "IP: ",
        el("a", {
          href: `http://${api.ip}`, target: "_blank", rel: "noopener noreferrer",
          style: "color:#8ee5b4;text-decoration:underline;cursor:pointer",
          onclick: (e) => e.stopPropagation(),
        }, api.ip),
      ]));
    }
  }

  // ── WLED: Controls | Advanced ────────────────────────────────────────
  // Advanced (Bright Pro, Pro or Advanced smart lighting: designUnlocked) is
  // the full WLED workbench — segments, effects from the device's own
  // metadata, and more (wled_advanced.js), reached through PadSpan's backend,
  // never the browser (ws_wled.py).
  if (api && api.wled && designUnlocked(api.wled)) {
    const controls = el("div");
    // Everything after the header moves into the Controls pane.
    for (const node of Array.from(box.children).slice(1)) { box.removeChild(node); controls.appendChild(node); }
    const advanced = el("div", { style: "display:none" });
    const tabBtn = (active) => "flex:1;padding:6px;border-radius:8px;cursor:pointer;font-size:12px;font-weight:700;"
      + (active ? "background:rgba(192,132,252,.16);color:#c084fc;border:1px solid #c084fc"
                : "background:rgba(255,255,255,.04);color:#94a3b8;border:1px solid rgba(120,190,155,.18)");
    const tControls = el("button", { style: tabBtn(true) }, t("Controls"));
    const tAdvanced = el("button", { style: tabBtn(false) }, t("Advanced"));
    let mounted = false;
    const show = async (adv) => {
      tControls.setAttribute("style", tabBtn(!adv)); tAdvanced.setAttribute("style", tabBtn(adv));
      controls.style.display = adv ? "none" : "";
      advanced.style.display = adv ? "" : "none";
      // The workbench needs room: a wide sheet, scrolling inside the viewport.
      box.style.width = adv ? "min(960px,96vw)" : "300px";
      box.style.maxHeight = adv ? "92vh" : "";
      box.style.overflow = adv ? "auto" : "";
      if (adv && !mounted) {
        mounted = true;
        tipUsed("wled_controls");   // its feature tip (views/tips.js) is done with: a real device's own workbench
        try {
          const mod = await import(`./wled_advanced.js${new URL(import.meta.url).search}`);
          // A switch made in there changes how the Atlas turns lights on.
          await mod.mountWledAdvanced(advanced, { hass, eid,
            api: { ...api, onExactChanged: () => ensureExactDevices(hass, rerender, { force: true }) } });
        } catch (e) {
          advanced.textContent = t("Couldn't open the WLED workbench: {why}", { why: errorText(e) });
        }
      }
    };
    tControls.addEventListener("click", () => show(false));
    tAdvanced.addEventListener("click", () => show(true));
    box.appendChild(el("div", { style: "display:flex;gap:6px;margin-bottom:12px" }, [tControls, tAdvanced]));
    box.appendChild(controls);
    box.appendChild(advanced);
  } else if (api && api.wled && api.wled.isAdmin && domain === "light") {
    // No licence, so no Advanced tab: a light PadSpan runs on its own still
    // has its WLED sync switched off — it can always be given back
    // (padspan_ha/wled_exact_set allows that without the licence). A team
    // PadSpan runs is still switched together (wled_power).
    const slot = el("div");
    box.appendChild(slot);
    (async () => {
      let x = null;
      try { x = await hass.callWS({ type: "padspan_ha/wled_look_get", entity_id: eid }); } catch (_) { return; }
      if (!x || x.join !== "padspan") return;
      if (x.team_mode === "padspan" && x.team_id) {
        // A team PadSpan runs: its members can't leave one by one
        // (wled_exact_set refuses in_team) and the Team card is in the
        // Advanced tab, so without this there was no way back. Switching a
        // team back to WLED sync never needs the licence (wled_team_mode).
        slot.appendChild(el("div", { style: "font-size:12px;color:#fbbf24;margin-top:10px" },
          t("PadSpan runs this light's team, with WLED's own sync switched off on every member. The licence for that has lapsed.")));
        slot.appendChild(el("button", {
          style: "width:100%;margin-top:8px;padding:8px;font-size:12px;font-weight:700;border-radius:10px;cursor:pointer;"
            + "background:rgba(255,255,255,.05);color:#e2e8f0;border:1px solid rgba(120,190,155,.45)",
          onclick: async () => {
            try {
              await hass.callWS({ type: "padspan_ha/wled_team_mode", team_id: x.team_id, mode: "mirror" });
              toast(t("The team is back on WLED sync — each member's sync settings from before the team are back"));
              ensureExactDevices(hass, rerender, { force: true });
              close();
            } catch (e) { toast(t("Couldn't switch: {why}", { why: errorText(e) }), true); }
          },
        }, t("Give the whole team back to WLED sync")));
        return;
      }
      slot.appendChild(el("div", { style: "font-size:12px;color:#fbbf24;margin-top:10px" },
        t("PadSpan gives this light its instructions, with WLED's own sync switched off. The licence for that has lapsed.")));
      slot.appendChild(el("button", {
        style: "width:100%;margin-top:8px;padding:8px;font-size:12px;font-weight:700;border-radius:10px;cursor:pointer;"
          + "background:rgba(255,255,255,.05);color:#e2e8f0;border:1px solid rgba(120,190,155,.45)",
        onclick: async () => {
          try {
            await hass.callWS({ type: "padspan_ha/wled_exact_set", entity_id: eid, exact: false });
            toast(t("WLED sync gives this light its instructions again — its sync settings are back"));
            ensureExactDevices(hass, rerender, { force: true });
            close();
          } catch (e) { toast(t("Couldn't switch: {why}", { why: errorText(e) }), true); }
        },
      }, t("Give this light back to WLED sync")));
    })();
  }

  if (isTeam && TEAM) {
    // lightingPrice: what the card says beside Advanced smart lighting where the install has none (editions.js), and
    // where to get it (never on a wall: nothing there leaves the page).
    const sec = TEAM.teamSection(eid, { el, hass, toast, errorText, close, rerender, track: (w) => _track(hass, w),
                                        // One of its colour-only lights: that light's own card in place of this one.
                                        open: (e) => { if (hass.states[e]) { close(); openControlCard(hass, e, { toast, rerender, kiosk: !!(api && api.kiosk) }); } },
                                        lightingPrice: addonPrice("lighting"), addonsUrl: api && api.kiosk ? "" : ADDONS_URL,
                                        // The usage report's add-on funnel (place team_card).
                                        onOffer: () => addonOfferSeen((w) => _track(hass, w), "team_card", "lighting"),
                                        onBuy: () => _track(hass, "addon_buy:team_card:lighting") });
    teamStop = sec.stop;
    box.appendChild(sec.node);
  }
  const det = details();
  if (det) box.appendChild(det);
  overlay.appendChild(box);
  release = _showCard(box, { overlay, close });
}

// The Lock/Unlock button + jammed note, factored out because the barrier
// card below needs it in two different shapes: a barrier linked STRAIGHT
// to a lock (no separate opening entity at all — the original, simpler
// case), and a barrier linked to a plain opening sensor that HAPPENS to
// have a paired lock (computeDoorLockPairs) on the same physical unit.
function _lockControlBlock(el, hass, lockEid, lockSt, { toast, rerender, close }){
  const nodes = [];
  const on = lockSt.state === "locked";
  nodes.push(el("button", {
    style: "width:100%;margin-bottom:6px;padding:10px;font-weight:700;font-size:13px;border-radius:10px;cursor:pointer;"
      + "letter-spacing:.02em;"
      + (on ? "background:linear-gradient(135deg,#f59e0b,#fbbf24);color:#111827;border:1px solid rgba(255,255,255,.25);box-shadow:0 0 18px rgba(251,191,36,.35);"
            : "background:rgba(255,255,255,.05);color:#fbbf24;border:1px solid rgba(251,191,36,.35);"),
    onclick: async () => {
      // Unlock asks first (confirmUnlock); Cancel leaves the card open.
      if (on && !await confirmUnlock(lockSt.attributes?.friendly_name || lockEid)) return;
      const svc = on ? "unlock" : "lock";
      setOptimistic(lockEid, on ? "unlocked" : "locked");
      try { await hass.callService("lock", svc, { entity_id: lockEid }); } catch (e) { clearOptimistic(lockEid); toast(on ? t("Could not unlock") : t("Could not lock"), true); }
      close();
      setTimeout(rerender, 400);
    },
  }, on ? t("Unlock") : t("Lock")));
  if (lockSt.state === "jammed") {
    nodes.push(el("div", { style: "font-size:12px;color:#f87171;margin-bottom:6px" }, t("⚠ Lock is jammed")));
  }
  return nodes;
}

// A small "pick one of these" overlay — the row-level "+ Opener"/"+ Lock"
// buttons below use it to attach a second (or third) role to an ALREADY
// linked wall opening without reaching for the on-map circle tool again.
function _pickEntityOverlay(title, candidates, onPick){
  const el = _mkEl;
  const overlay = document.createElement("div");
  overlay.style.cssText = "position:fixed;inset:0;background:rgba(3,8,5,.62);z-index:10000;"
    + "display:flex;align-items:center;justify-content:center;"
    + "backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)";
  let release = () => {};
  const close = () => { overlay.remove(); release(); };
  overlay.addEventListener("click", e => { if (e.target === overlay) close(); });
  const box = el("div", { style:
    "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
    + "border-radius:16px;padding:20px;width:300px;max-width:90vw;"
    + "color:#e2e8f0;font-family:Inter,system-ui,sans-serif;"
    + "box-shadow:0 20px 60px rgba(0,0,0,.65)" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:15px;margin-bottom:12px" }, title));
  if (!candidates.length) {
    box.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;margin-bottom:12px" },
      t("Nothing available to link yet.")));
  }
  const sel = document.createElement("select");
  sel.style.cssText = "width:100%;background:#1a2e1e;color:#e2e8f0;border:1px solid #2d4a36;"
    + "border-radius:8px;padding:7px;font-size:13px;margin-bottom:12px";
  const none = document.createElement("option"); none.value = ""; none.textContent = t("— choose —");
  sel.appendChild(none);
  for (const c of candidates) {
    const o = document.createElement("option");
    o.value = c.entity_id; o.textContent = c.friendly_name;
    sel.appendChild(o);
  }
  box.appendChild(sel);
  box.appendChild(el("div", { style: "display:flex;gap:8px" }, [
    el("button", {
      style: "flex:1;padding:9px;font-weight:700;font-size:13px;border-radius:10px;cursor:pointer;"
        + "background:#2d6a4f;color:#e2e8f0;border:1px solid #52b788",
      onclick: () => { if (!sel.value) return; onPick(sel.value); close(); },
    }, t("Link")),
    el("button", {
      style: "padding:9px 14px;font-size:13px;border-radius:10px;cursor:pointer;"
        + "background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.18);color:#94a3b8",
      onclick: close,
    }, t("Cancel")),
  ]));
  overlay.appendChild(box);
  document.body.appendChild(overlay);
  release = _holdKeys(box, { close, modal: true });
}

// ── The door/window/lock barrier card ───────────────────────────────────────
// A barrier is a section of WALL, not an entity of its own — up to THREE
// roles can be tied to it (2026-09-22: "three things need a logical
// link, door/window open/close sensors, door/window openers, and locks...
// all of these sit on the opening"): linked_entity_id (the sensor, ground
// truth for open/closed), linked_opener_entity_id (a cover, or a switch/
// button relay — what actually moves it), linked_lock_entity_id (locked/
// unlocked). Any of the three may be absent; the two older, simpler shapes
// still work unchanged — a barrier linked straight to a lock with nothing
// else, or straight to a cover with nothing else (the cover IS the sensor
// then, it self-reports). bar.invert_state flips the SENSOR's reading for
// just one barrier (the Upper Garage Car Door Contact reports backwards).
//
// Researched first: a lock+door-sensor combined into one card is a
// recurring want in the Home Assistant community with no core answer, and
// the couple of floor-plan cards that DO combine them pair by the same
// physical opening, same as this does — Control4's garage drivers and the
// Matter/HomeKit relay-kit pattern bind a relay + sensor to one door
// explicitly the same way. State priority: an OPEN reading leads
// regardless of lock state (the least-secure fact first); the lock only
// leads once closed; with no sensor AND no self-reporting cover opener,
// there is genuinely no open/closed reading, and this says so rather than
// guessing. A switch/button/script opener gets a plain "Trigger" — none of
// the three has a position of its own worth trusting (a relay's on/off is
// its own transient state, not the door's; a script's on/off means
// running/idle), so it is never labelled Open/Close; the sensor's real
// reading is shown as context right beside the button instead.
export function openBarrierCard(hass, bar, api){
  if (!hass || !bar) return;
  const el = _mkEl;
  const toast = api && api.toast ? api.toast : () => {};
  const rerender = api && api.rerender ? api.rerender : () => {};

  const sensorEid = bar.linked_entity_id || null;
  const sensorSt = sensorEid ? hass.states[sensorEid] : null;
  const sensorDomain = sensorEid ? String(sensorEid).split(".")[0] : null;
  // Explicit opener link, or — the older, simpler shape — the barrier's
  // OWN link being a cover directly (it needs no separate sensor field;
  // a cover already reports its own open/closed state).
  const openerEid = bar.linked_opener_entity_id || (sensorDomain === "cover" ? sensorEid : null);
  const openerSt = openerEid ? hass.states[openerEid] : null;
  const openerDomain = openerEid ? String(openerEid).split(".")[0] : null;
  // Explicit lock link, or — the original, simplest shape of all — the
  // barrier's own link being a lock directly, nothing else attached.
  const explicitLockEid = bar.linked_lock_entity_id || (sensorDomain === "lock" ? sensorEid : null);
  // Auto-suggested pairing (computeDoorLockPairs) only when nothing is
  // explicitly linked — the same physical unit as the sensor reporting
  // both facets. Unverified against real hardware: the owner has neither a
  // lock.* nor a cover.* entity in his real house yet.
  const suggestedLockEid = !explicitLockEid && sensorEid && api && api.doorLockMap ? api.doorLockMap[sensorEid] : null;
  const lockEid = explicitLockEid || suggestedLockEid;
  const lockSt = lockEid ? hass.states[lockEid] : null;

  if (!sensorSt && !openerSt && !lockSt) return; // nothing real to show a card for

  // ── Open/closed reading ────────────────────────────────────────────────
  // An offline sensor or lock reads as no reading, the same as the Atlas
  // draws it (barrierNoReading) — not "Open", not a red "Unlocked".
  let isOpen = null;
  if (sensorSt && sensorDomain !== "lock") {
    if (!barrierNoReading(sensorSt))
      isOpen = sensorDomain === "cover" ? sensorSt.state === "open" : (bar.invert_state ? sensorSt.state !== "on" : sensorSt.state === "on");
  } else if (openerSt && openerDomain === "cover" && openerEid !== sensorEid && !barrierNoReading(openerSt)) {
    isOpen = openerSt.state === "open";
  }
  const lockRead = lockSt && !barrierNoReading(lockSt) ? lockSt : null;

  const overlay = document.createElement("div");
  overlay.style.cssText = "position:fixed;inset:0;background:rgba(3,8,5,.62);z-index:10000;"
    + "display:flex;align-items:center;justify-content:center;"
    + "backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)";
  let release = () => {};
  const close = () => { overlay.remove(); release(); };

  const box = el("div", { style:
    "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
    + "border-radius:16px;padding:20px;width:300px;max-width:90vw;"
    + "color:#e2e8f0;font-family:Inter,system-ui,sans-serif;"
    + "box-shadow:0 20px 60px rgba(0,0,0,.65),0 0 30px rgba(82,183,136,.08),inset 0 1px 0 rgba(255,255,255,.05)" });

  const smallBtn = "background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.18);border-radius:8px;"
    + "color:#94a3b8;font-size:13px;cursor:pointer;padding:3px 8px;line-height:1;flex-shrink:0";
  const displayName = bar.name || (sensorSt||openerSt||lockSt).attributes?.friendly_name || sensorEid || openerEid || lockEid;
  box.appendChild(el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;gap:10px" }, [
    el("div", { style: "font-weight:700;font-size:15px;letter-spacing:-.01em" }, displayName),
    _closeX(close, smallBtn + ";margin-left:auto"),
  ]));

  let stateLabel, isAlert;
  if (isOpen === true) {
    stateLabel = "Open"; isAlert = true;
  } else if (isOpen === false) {
    if (lockRead) {
      stateLabel = lockRead.state === "locked" ? t("Closed & Locked") : lockRead.state === "jammed" ? t("Closed — Lock Jammed") : t("Closed, Unlocked");
      isAlert = lockRead.state !== "locked";
    } else { stateLabel = t("Closed"); isAlert = false; }
  } else if (lockRead) {
    stateLabel = lockRead.state === "locked" ? t("Locked") : lockRead.state === "jammed" ? t("Jammed") : t("Unlocked");
    isAlert = lockRead.state !== "locked";
  } else {
    stateLabel = t("No reading"); isAlert = false;
  }
  box.appendChild(el("div", {
    style: "display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:999px;"
      + "font-size:12px;font-weight:700;letter-spacing:.04em;margin-bottom:14px;"
      + (isAlert
        ? "color:#fca5a5;background:rgba(248,113,113,.14);border:1px solid rgba(248,113,113,.5)"
        : "color:#a7f3d0;background:rgba(52,211,153,.12);border:1px solid rgba(52,211,153,.4)"),
  }, stateLabel));

  const lockCtx = { toast, rerender, close };

  // ── Opener ──────────────────────────────────────────────────────────────
  if (openerSt && openerDomain === "cover") {
    const state = openerSt.state; // open | closed | opening | closing
    const busy = state === "opening" || state === "closing";
    const openerIsOpen = state === "open";
    box.appendChild(el("button", {
      style: "width:100%;margin-bottom:6px;padding:10px;font-weight:700;font-size:13px;border-radius:10px;"
        + "letter-spacing:.02em;" + (busy ? "opacity:.5;cursor:default;" : "cursor:pointer;")
        + (openerIsOpen ? "background:linear-gradient(135deg,#f59e0b,#fbbf24);color:#111827;border:1px solid rgba(255,255,255,.25);box-shadow:0 0 18px rgba(251,191,36,.35);"
                        : "background:rgba(255,255,255,.05);color:#fbbf24;border:1px solid rgba(251,191,36,.35);"),
      onclick: async () => {
        if (busy) return;
        const svc = openerIsOpen ? "close_cover" : "open_cover";
        try { await hass.callService("cover", svc, { entity_id: openerEid }); } catch (e) { toast(openerIsOpen ? t("Could not close") : t("Could not open"), true); }
        close();
        setTimeout(rerender, 400);
      },
    }, busy ? (state === "opening" ? t("Opening…") : t("Closing…")) : (openerIsOpen ? t("Close") : t("Open"))));
  } else if (openerSt && (openerDomain === "switch" || openerDomain === "button" || openerDomain === "script")) {
    // 2026-09-22, finding a real gap: "there is a garage door
    // controller in HA... nothing in the device list" — script.
    // garage_door_car/_truck, a wrapped controller (probably the correct
    // thing to trigger, whatever sequencing it does) rather than the raw
    // relay underneath it. None of these three domains have a position of
    // their own worth trusting: a switch/button's on/off is the relay's
    // own transient state, not the door's; a script's on/off means
    // "running" or "idle", not open or closed. So this stays a single
    // generic Trigger for all three — never labelled Open/Close — with
    // the caption naming what it actually does instead of assuming a
    // relay specifically.
    const svc = { switch: "toggle", button: "press", script: "turn_on" }[openerDomain];
    const running = openerDomain === "script" && openerSt.state === "on";
    box.appendChild(el("button", {
      style: "width:100%;margin-bottom:4px;padding:10px;font-weight:700;font-size:13px;border-radius:10px;"
        + "letter-spacing:.02em;" + (running ? "opacity:.5;cursor:default;" : "cursor:pointer;")
        + "background:rgba(255,255,255,.05);color:#fbbf24;border:1px solid rgba(251,191,36,.35);",
      onclick: async () => {
        if (running) return;
        try { await hass.callService(openerDomain, svc, { entity_id: openerEid }); }
        catch (e) { toast(t("Could not trigger the opener"), true); }
        close();
        setTimeout(rerender, 400);
      },
    }, running ? t("Running…") : t("Trigger")));
    const openWord = isOpen === true ? t("open") : isOpen === false ? t("closed") : t("unknown");
    const doneBy = openerDomain === "script" ? t("runs the same script this install's own automations use")
      : t("presses the same relay as the wall button");
    box.appendChild(el("div", { style: "font-size:11px;color:#94a3b8;line-height:1.4;margin-bottom:10px" },
      t("Currently {state} — this {how}, so it may open OR close depending on the door's current position.", { state: openWord, how: doneBy })));
  } else if (sensorSt && sensorDomain !== "lock" && !openerEid) {
    box.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;line-height:1.5;margin-bottom: 4px" },
      t("This is a plain contact sensor — it reports state only, there's no way to open or close it remotely.")));
  }

  // ── Lock ────────────────────────────────────────────────────────────────
  if (lockSt) {
    box.appendChild(el("div", { style: "font-size:11px;color:#64748b;text-transform:uppercase;letter-spacing:.06em;margin-bottom:5px" }, t("Lock")));
    for (const n of _lockControlBlock(el, hass, lockEid, lockSt, lockCtx)) box.appendChild(n);
  }

  overlay.appendChild(box);
  release = _showCard(box, { overlay, close });
}

// Aggregate action: every light (and, separately, every fan) in a room or
// on a floor — optimistic per device, one service call per domain. Fans are
// never swept up by "all lights off": the sheet gives them their own button.
// Exact devices get one command each — one per team PadSpan runs.
export async function setManyStates(hass, eids, turnOn, { toast, rerender } = {}){
  if (!hass || !eids.length) return;
  const exactCmds = new Map();   // device/team -> the first of its lights asked for
  const plain = [];
  const teams = new Set();
  for (const eid of eids) {
    // A power team's wall dimmer or bulb: its team's light, once (power_team_card.js). "All lights on" on a dimmer
    // already on, its bulbs told off, would otherwise change nothing.
    const team = eid.startsWith("light.") ? _teamOf(hass.states, eid) : null;
    if (team) {
      for (const m of TEAM.teamMembers(hass.states, team)) setOptimistic(m, turnOn ? "on" : "off");
      if (!teams.has(team)) { teams.add(team); plain.push(team); }
      continue;
    }
    const ex = eid.startsWith("light.") ? exactDeviceOf(eid) : null;
    if (!ex) { plain.push(eid); continue; }
    if (!exactCmds.has(ex.key)) exactCmds.set(ex.key, { eid, group: ex.group });
    for (const e of ex.group) setOptimistic(e, turnOn ? "on" : "off");
  }
  for (const eid of plain) setOptimistic(eid, turnOn ? "on" : "off");
  if (rerender) rerender();
  let fail = 0;
  const problems = [];
  const jobs = [...exactCmds.values()].map(({ eid, group }) => exactPower(hass, eid, turnOn, { source: "room" })
    .then(p => { problems.push(...p); })
    .catch(() => { fail += eids.filter(e => group.includes(e)).length; for (const e of group) clearOptimistic(e); }));
  const byDomain = {};
  for (const eid of plain) (byDomain[eid.split(".")[0]] = byDomain[eid.split(".")[0]] || []).push(eid);
  for (const [domain, ids] of Object.entries(byDomain)) {
    try { await hass.callService(domain, turnOn ? "turn_on" : "turn_off", { entity_id: ids }); }
    catch (e) { fail += ids.length; for (const eid of ids) clearOptimistic(eid); }
  }
  await Promise.all(jobs);
  if (fail && toast) toast(t("{n} did not respond", { n: fail }), true);
  _tellProblems(toast, problems);
  if (rerender) setTimeout(rerender, 700);
}

// Daylight for the Showcase ground, from the sun HA already tracks: 0 at
// civil-twilight end and below, 1 from +6° elevation up. Both hosts call
// this so the builder and the sidebar agree on what time it is.
export function sunAmbient(hass){
  return ambientFromElevation(Number(hass?.states?.["sun.sun"]?.attributes?.elevation));
}
// Daylight 0..1 from the sun's elevation: dark below -6° (civil dusk), full
// from +6°.
export const ambientFromElevation = (e) => isFinite(e) ? Math.max(0, Math.min(1, (e + 6) / 12)) : 0;

// The sun's elevation in degrees at a moment and place — the standard
// low-precision solar position (well under a degree). A replay's daylight is
// the replayed moment's, not tonight's (Traceback's Full house activity).
export function sunElevationDeg(latDeg, lonDeg, tMs){
  const r = Math.PI / 180;
  const d = tMs / 86400000 + 2440587.5 - 2451545.0;          // days since J2000
  const g = (357.529 + 0.98560028 * d) * r;                     // mean anomaly
  const q = 280.459 + 0.98564736 * d;                           // mean longitude
  const L = (q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * r;
  const eps = (23.439 - 0.00000036 * d) * r;                    // obliquity
  const ra = Math.atan2(Math.cos(eps) * Math.sin(L), Math.cos(L));
  const dec = Math.asin(Math.sin(eps) * Math.sin(L));
  const gmst = ((18.697374558 + 24.06570982441908 * d) % 24) * 15 * r;
  const ha = gmst + lonDeg * r - ra;
  const lat = latDeg * r;
  return Math.asin(Math.sin(lat) * Math.sin(dec) + Math.cos(lat) * Math.cos(dec) * Math.cos(ha)) / r;
}

// i18n part: atlasmap2
// ── The Atlas look ───────────────────────────────────────────────────────────
// 2026-09-23: "in traceback, full house activity should match the
// atlas tab settings and look". The look is set in Mapping → Atlas and
// saved in settings; every surface that draws the Atlas reads it through
// here — the sidebar panel and Traceback alike — so they can't disagree.
export function atlasLookFromSettings(s){
  s = s || {};
  return {
    showcase: !!s.lights_showcase,
    showcaseTheme: s.lights_showcase_theme || "classic",
    fitRooms: !!s.lights_fit_rooms,
    isolux: !!s.lights_isolux,
    hideUntouched: !!s.lights_hide_untouched,
    hideDeviceCodes: !!s.lights_hide_device_codes,
    automorph: !!s.lights_automorph_enabled,
    automorphRoomPct: Number(s.lights_automorph_room_pct) || 0,
    automorphHardness: Number(s.lights_automorph_hardness) || 0,
    automorphStyle: s.lights_automorph_style || "glow",
    automorphSubtlety: Number(s.lights_automorph_subtlety) || 0,
  };
}
// buildIsoSVG's options for that look (the same translation
// buildLightsMapCard's rebuildISO makes from its host), codes as chips like
// the Atlas panel. Unplaced devices are NOT folded into one chip per room as
// the panel does to stop mis-taps: a replay has no taps, and the fold hid
// what an unplaced lock or sensor did (round 10).
export function atlasIsoLookOpts(look, ambient){
  return {
    showcase: !!look.showcase, showcaseTheme: look.showcaseTheme || "classic",
    fitRooms: !!look.showcase && !!look.fitRooms, ambient,
    isolux: !!look.showcase && !!look.isolux,
    codeChip: true, hideCodes: !!look.hideDeviceCodes,
    automorph: !!look.automorph, automorphRoomPct: look.automorphRoomPct || 0,
    automorphHardness: look.automorphHardness || 0, automorphStyle: look.automorphStyle || "glow",
    automorphSubtlety: look.automorphSubtlety || 0,
  };
}

// Ripple: fire-order for a tap — each fixture's delay is its real screen
// distance over a wave speed. Pure computation so it can be tested without
// timers; the caller owns the service calls.
export function rippleDelays(items, tap, pxPerMs){
  const v = Math.max(0.05, Number(pxPerMs)||0.35);
  return items
    .map(it=>({ eid: it.eid, delayMs: Math.round(Math.hypot(it.x-tap.x, it.y-tap.y)/v) }))
    .sort((a,b)=>a.delayMs-b.delayMs);
}

// ── Motion + occupancy pairing ───────────────────────────────────────────────
// The owner: "some of the sensors have two elements, motion and presence ...
// merge into one in a logical way" — a single mmWave/radar unit commonly
// exposes BOTH a momentary "motion" reading and a sustained "occupancy"
// reading (occupancy stays on through stillness a pure motion algorithm
// would clear) — same physical sensor, same room, two facets. Two
// INDEPENDENT signals must both hold before folding them into one marker,
// because "shares a device_id" alone is not safe: an alarm panel's
// expander module is ALSO one device_id across several DIFFERENT rooms'
// PIR zones ("think about what an alarm panel is, and how it
// works" — the device_id groups by the INTEGRATION POINT, not by physical
// sensing location).
//   1. STRUCTURE: the device reports EXACTLY one motion entity and
//      EXACTLY one occupancy entity — never more of either. A one-unit
//      radar sensor can only ever report one of each; a multi-zone hub
//      can report any count of either class, so this alone rules out a
//      hub whose zones happen to split across both classes, which "has
//      both classes present" would have wrongly merged.
//   2. NAMING: the two entities' names must reduce to the same root once
//      the class words are stripped ("Living Room Motion"/"Living Room
//      Occupancy" -> "livingroom" both). A hub's unrelated zone names
//      (a real home's alarm panel: "Utility Room", "Jordan's Office",
//      "Spare Bedroom", "Master Bedroom Entry" — all one device_id, all
//      filed under the panel's OWN area "Utility") never coincide.
// Exported and pure so it is testable against synthetic registries.
function _nameRoot(name){
  return String(name || "").toLowerCase()
    .replace(/\b(motion|occupancy|presence|sensor)\b/g, "")
    .replace(/[^a-z0-9]/g, "");
}
export function computeMotionOccupancyPairs(entReg, states){
  const byDevice = {};
  for (const e of (entReg || [])) {
    if (!e.entity_id.startsWith("binary_sensor.") || !e.device_id) continue;
    const st = states && states[e.entity_id];
    const cls = st && st.attributes && st.attributes.device_class;
    if (cls !== "motion" && cls !== "occupancy") continue;
    (byDevice[e.device_id] = byDevice[e.device_id] || [])
      .push({ eid: e.entity_id, cls, name: st.attributes.friendly_name || e.entity_id });
  }
  const pairMap = {};   // secondary (occupancy) eid -> primary (motion) eid
  for (const group of Object.values(byDevice)) {
    const motionEnts = group.filter(g => g.cls === "motion");
    const occEnts = group.filter(g => g.cls === "occupancy");
    if (motionEnts.length !== 1 || occEnts.length !== 1) continue;
    const [m] = motionEnts, [o] = occEnts;
    const root = _nameRoot(m.name);
    if (!root || root !== _nameRoot(o.name)) continue;
    pairMap[o.eid] = m.eid;
  }
  return pairMap;
}

// Same shape, same hazard, one domain swapped in for the other: a barrier
// (Atlas door/window card) can only ever LINK to one entity, but a real
// door often has TWO — a plain contact reporting open/closed, and,
// separately, a smart lock reporting locked/unlocked. 2026-09-22:
// "the new card could have a lock control on it if the door has a smart
// lock" — researched first (HA community threads on combining a lock +
// door-sensor into one card is a recurring, unsolved-by-core-HA request;
// the couple of floor-plan cards that DO show both do it exactly this way,
// pairing by the same physical opening). Reusing computeMotionOccupancyPairs'
// exact two-part safety rule rather than a lighter version of it: a real home's
// own alarm panel (device_id "dev-alarm", entities alarm_di1..4) is
// the live proof the hazard is real here too — one device_id, several
// unrelated door/window zones for different rooms. A lock domain entity
// sharing that SAME device_id (an "arm/disarm" virtual lock some alarm
// integrations expose, say) must never get paired with a zone that just
// happens to sit on the same panel.
//   1. STRUCTURE: exactly one "opening" entity (binary_sensor door/window/
//      garage_door/opening, or a cover) and exactly one lock, per device.
//   2. NAMING: same root once "lock"/"door"/"window"/"contact"/"sensor"
//      are stripped, so a hub's unrelated names never coincide by luck.
// Auto-pairing only ever helps when the lock and its sensor are the SAME
// physical unit (an integrated smart lock reporting both facets, e.g.
// August/Schlage/Yale/Level via their official integration) — the owner has
// none of either domain in his real house yet, so this is unverified
// against real hardware; a lock and sensor from two different products
// share no device_id and this deliberately finds nothing for that case.
function _doorLockNameRoot(name){
  return String(name || "").toLowerCase()
    .replace(/\b(lock|door|window|contact|sensor|opening)\b/g, "")
    .replace(/[^a-z0-9]/g, "");
}
const _OPENING_CLASSES = new Set(["door", "window", "garage_door", "opening"]);
export function computeDoorLockPairs(entReg, states){
  const byDevice = {};
  for (const e of (entReg || [])) {
    if (!e.device_id) continue;
    const isLock = e.entity_id.startsWith("lock.");
    const isCover = e.entity_id.startsWith("cover.");
    const st = states && states[e.entity_id];
    const cls = st && st.attributes && st.attributes.device_class;
    const isOpening = isCover || (e.entity_id.startsWith("binary_sensor.") && _OPENING_CLASSES.has(cls));
    if (!isLock && !isOpening) continue;
    (byDevice[e.device_id] = byDevice[e.device_id] || [])
      .push({ eid: e.entity_id, facet: isLock ? "lock" : "opening", name: (st && st.attributes && st.attributes.friendly_name) || e.entity_id });
  }
  const doorLockMap = {};   // opening eid -> paired lock eid
  for (const group of Object.values(byDevice)) {
    const locks = group.filter(g => g.facet === "lock");
    const openings = group.filter(g => g.facet === "opening");
    if (locks.length !== 1 || openings.length !== 1) continue;
    const [lock] = locks, [opening] = openings;
    const root = _doorLockNameRoot(lock.name);
    if (!root || root !== _doorLockNameRoot(opening.name)) continue;
    doorLockMap[opening.eid] = lock.eid;
  }
  return doorLockMap;
}

// Brand column resolution (2026-09-08: "why are you not seeing the
// control4 lights as brand control4, sloppy... better logic for the search.
// Blanks in the brand column should be rare"). Root cause, verified live:
// manufacturer alone left ~60 Control4 devices behind an HC800 blank — HA's
// device registry genuinely has no manufacturer string for them — while a
// few C4 outlet modules DID report one, making the column read as
// inconsistently sloppy rather than uniformly empty. Every device still
// carries its OWNING INTEGRATION (identifiers[0][0], or the entity's own
// platform when no device exists at all), so that becomes the fallback
// brand — stylized for the integrations with a real retail name, title-
// cased for everything else so a future integration resolves with no code
// change ("control4" → "Control4" automatically). A small set of pure
// transport/container domains stay honestly blank — they carry no brand
// identity of their own to report.
const _BRAND_STYLED = {
  wled: "WLED", esphome: "ESPHome", hue: "Philips Hue", lifx: "LIFX",
  tplink: "TP-Link", tradfri: "IKEA", wiz: "WiZ", flux_led: "Magic Home",
  zha: "Zigbee", zwave_js: "Z-Wave", deconz: "deCONZ",
  lutron_caseta: "Lutron", homekit_controller: "HomeKit",
};
const _BRAND_BLANK = new Set([
  "mqtt", "template", "group", "light_group", "switch_as_x", "demo",
  "homeassistant", "input_boolean", "adaptive_lighting", "scene",
]);
export function resolveBrand(manufacturer, identDomain, platform){
  if (manufacturer) return manufacturer;
  const domain = identDomain || platform || null;
  if (!domain || _BRAND_BLANK.has(domain)) return null;
  if (_BRAND_STYLED[domain]) return _BRAND_STYLED[domain];
  return domain.split("_").map(w => w ? w[0].toUpperCase() + w.slice(1) : w).join(" ");
}

// ── Registry: entity_id → area name for every light ──────────────────────────
// One implementation with ONE staleness rule so the two views can never
// disagree about which room a light is in. `store` is a host-owned plain
// object ({reg, loading}); the map renders from the cached copy immediately
// and a background refresh (60s staleness) re-renders via onLoaded. The
// stale copy keeps serving while a refresh is in flight — the tab previously
// dropped every room assignment to "loading" placeholders during each
// refetch, so the two maps went visibly different for seconds at a time.
export function ensureLightsRegistry(store, hass, areas, onLoaded){
  const stale = !store.reg || Date.now() - store.reg.ts > 60000;
  const backoff = store.retryAfter && Date.now() < store.retryAfter;
  if (stale && hass && !store.loading && !backoff){
    store.loading = true;
    (async () => {
      try {
        // Multi-MB whole-house dump; bound it so a stale/half-open websocket
        // can't wedge `loading` true forever (both views already had this).
        const [reg, devReg] = await Promise.race([
          Promise.all([
            hass.callWS({ type: "config/entity_registry/list" }),
            hass.callWS({ type: "config/device_registry/list" }),
          ]),
          new Promise((_, rej) => setTimeout(() => rej(new Error("registry fetch timed out")), 30000)),
        ]);
        const areaIdToName = {};
        for (const a of (areas || [])) areaIdToName[a.id] = a.name;
        // device_id → area_id (entities commonly inherit area from device)
        const devAreaId = {};
        // device_id → manufacturer, for the index's Brand column. Many
        // Zigbee/Tuya devices report their manufacturer as a raw firmware
        // string (e.g. "_TZE204_ex3rcdha") rather than the name on the box
        // — that is what HA itself knows, so it is what this shows too;
        // sold-as branding for a white-label device is not something the
        // device registry has ever known. When a device has NO manufacturer
        // at all (every Control4 device behind an HC800, live-verified),
        // devIdentDomain below carries its owning integration instead —
        // resolveBrand is what turns either into the column's final text.
        const devManufacturer = {};
        // device_id → owning integration domain, from the device's own
        // identifiers (a list of [domain, unique_id] pairs — defensively
        // guarded, since a malformed/third-party entry could ship a bare
        // string or an empty tuple instead of the documented shape).
        const devIdentDomain = {};
        // device_id → IP/hostname, for the WLED control card. WLED (and most
        // ESPHome devices) set the device registry's own configuration_url
        // to the device's local web UI — http://<ip>/ — so this is already
        // in hand from the SAME fetch, no separate network call per device.
        const devHost = {};
        for (const d of (devReg || [])) {
          if (d.area_id) devAreaId[d.id] = d.area_id;
          if (d.manufacturer) devManufacturer[d.id] = d.manufacturer;
          const firstIdent = Array.isArray(d.identifiers) ? d.identifiers[0] : null;
          if (Array.isArray(firstIdent) && typeof firstIdent[0] === "string") devIdentDomain[d.id] = firstIdent[0];
          if (d.configuration_url) {
            try { devHost[d.id] = new URL(d.configuration_url).hostname || null; }
            catch (_) { devHost[d.id] = null; }
          }
        }
        const areaMap = {}, platformMap = {}, manufacturerMap = {}, ipMap = {};
        // Every entity by its registry id (Live Aboard: a piece of furniture
        // linked to a device follows it through a rename). Same fetch.
        const regIds = {};
        for (const e of (reg || [])) {
          if (e && e.id && e.entity_id) regIds[e.id] = e.entity_id;
          // Fans and motion sensors ride the lights pipeline now, so their
          // room assignment resolves the same way a light's does. Temperature
          // sensors too — same sensor.* + device_class=="temperature" test
          // gatherLights itself uses. Missing this meant "Assign room…" in
          // the index visibly saved (HA's own registry had it) but the light
          // never left the "no room" list: this areaMap is the ONLY source
          // gatherLights reads area_name from, so a sensor.* this loop never
          // touched could never cluster onto the map or be placed at all —
          // found live, 2026-09-03 ("don't see any way to move the
          // temp in mapping, lights").
          // Air-quality sensors (2026-09-14) ride the same admission — the
          // same class set gatherLights uses — or "Assign room…" would save
          // in HA and never move the Q-tile, the 2026-09-03 bug all over again.
          // Humidity (2026-09-15): same reasoning, same fix. Lock (found in
          // the Phase 2a registry audit, 2026-09-19): the SAME bug, a fourth
          // time — lock.* has ridden gatherLights' own admission since gap
          // #8, but this SEPARATE copy never grew a lock clause, so a lock's
          // "Assign room…" visibly saved (HA's own registry had it) and the
          // lock never left "no room" — this areaMap is the only source
          // gatherLights reads area_name from. Now the SAME predicate
          // gatherLights itself uses (isAtlasEntity, light_codes.js), not a
          // second hand-typed copy that can drift from it again.
          if (!isAtlasEntity(e.entity_id, hass.states[e.entity_id]?.attributes)) continue;
          const aid = e.area_id || devAreaId[e.device_id] || null;
          areaMap[e.entity_id] = aid ? (areaIdToName[aid] || null) : null;
          // The platform that CREATED the entity — "partition" for an
          // ESPHome-style split strip, whatever ELSE reports it is not our
          // business. Same registry fetch, no extra round trip.
          platformMap[e.entity_id] = e.platform || null;
          manufacturerMap[e.entity_id] = resolveBrand(devManufacturer[e.device_id], devIdentDomain[e.device_id], e.platform);
          ipMap[e.entity_id] = devHost[e.device_id] || null;
        }
        // Same registry fetch, no extra round trip — hass.states is already
        // in hand for the device_class/name each pairing decision needs.
        const pairMap = computeMotionOccupancyPairs(reg, hass.states);
        const doorLockMap = computeDoorLockPairs(reg, hass.states);
        store.reg = { ts: Date.now(), areaMap, platformMap, manufacturerMap, ipMap, pairMap, doorLockMap, regIds };
        store.retryAfter = 0;
      } catch (_) {
        // A failed fetch must never become the authoritative answer. With a
        // previous copy, keep serving it and back the retry off; with none,
        // stay in the loading state (the map keeps its placeholder) instead of
        // caching an empty areaMap for 60s, which would tell the user every
        // light in the house has no room.
        if (store.reg) store.reg = { ts: Date.now(), areaMap: store.reg.areaMap, platformMap: store.reg.platformMap, manufacturerMap: store.reg.manufacturerMap, ipMap: store.reg.ipMap, pairMap: store.reg.pairMap, doorLockMap: store.reg.doorLockMap, regIds: store.reg.regIds };
        else store.retryAfter = Date.now() + 10000;
      } finally {
        store.loading = false;
        if (onLoaded) onLoaded();
      }
    })();
  }
  return {
    areaMap: store.reg ? store.reg.areaMap : {},
    platformMap: store.reg ? store.reg.platformMap : {},
    manufacturerMap: store.reg ? store.reg.manufacturerMap || {} : {},
    ipMap: store.reg ? store.reg.ipMap || {} : {},
    pairMap: store.reg ? store.reg.pairMap || {} : {},
    doorLockMap: store.reg ? store.reg.doorLockMap || {} : {},
    loading: !store.reg,
  };
}

// A motion sensor back from an offline blip in the state it had before keeps
// its last REAL change — the live twin of Traceback's rule (house_activity.js
// buildStateTimeline): HA dates the return like a change, and the Atlas read
// it as motion that had just ended (live 2026-09-27: five markers pulsed, then
// wore the ring for 6 hours). It holds while HA's last_changed is still the
// return's own ("at", to the millisecond — the frontend rebuilds it from a
// float); a real change since moves last_changed on.
function _realLastChanged(lc, r){
  return r && lc && Math.abs(Date.parse(lc) - Date.parse(r.at)) <= 1 ? r.last_changed : (lc || null);
}

// ── Light list: every light entity, canonical codes, display sort ────────────
// shapeOverrides = settings.light_shapes ({entity_id: shape}); a light with no
// override wears its derived shape, so the whole house is typed on first paint.
// tier = settings.tier: below `bright` every light is the default marker in
// the plain series — no shape, no override, no WLED/partition (see
// lightsHostForTier). platformMap = registry platformMap from
// ensureLightsRegistry, entity_id → the integration that created it.
// typeOverrides = settings.light_type_overrides — a PRO control: below pro
// the stored map is ignored entirely (detection rules), at pro it decides a
// light's class outright (see isWledLight/isPartitionLight).
// fan.* entities ride the same pipeline: same codes discipline (F-series),
// same rooms, same table, same map — a ceiling has fans on it.
// manufacturerMap = registry manufacturerMap from ensureLightsRegistry,
// entity_id → the device registry's manufacturer string. Informational
// only (identifying hardware, not a placement or styling control), so it
// is ungated — free tier sees it same as everyone else.
// `historical`: the states are a replay (Traceback's Full house activity), not
// the house now — so no optimistic claim applies to them and nothing they
// say is remembered as a light's last dimmed level (review 2026-09-23: a
// replayed frame overwrote padspan_ha_last_bri, and the next tap turned a
// light on at last week's brightness).
// reconnects = the host's motion_reconnects subscription (motion_reconnects.py):
// {entity_id: {at, last_changed}} for each motion sensor back from an offline
// blip in the state it had before — see _realLastChanged.
// reports = the host's sensor_reports subscription (sensor_reports.py):
// {entity_id: ISO time} when each temperature or humidity sensor's device last
// gave anything, for a reading that holds steady (light_codes.js readingFresh),
// [ISO time, of] for one older than its state says, and window_s, the window.
/** gatherLights' devices without a Zigbee device's duplicate copy (zigbee_twins.js:
 *  the same unit in ZHA and Zigbee2MQTT, the Zigbee2MQTT one kept), unless that
 *  copy is in use (inUse(eid): placed, or linked to a wall): {lights, twins}.
 *  twins, for the index (host.zigbeeTwins): how many were left out and the line
 *  for each copy still in use, {hidden, note, rows: {eid: {text, twin, button}}};
 *  null with no map. Never anything Home Assistant has changed. */
export function withoutZigbeeDuplicates(lights, settings, inUse){
  if (!TW || !settings || !settings.zigbee_twins) return { lights, twins: null };
  const byEid = {};
  for (const l of lights) byEid[l.entity_id] = { attributes: { friendly_name: l.friendly_name } };
  const used = new Set(lights.filter(l => inUse(l.entity_id)).map(l => l.entity_id));
  const r = TW.dropDuplicates(lights.map(l => l.entity_id), settings, used);
  const ok = new Set(r.ids), rows = {};
  for (const eid of used) { const w = TW.duplicateWarning(eid, settings, byEid); if (w) rows[eid] = w; }
  return { lights: lights.filter(l => ok.has(l.entity_id)), twins: { hidden: r.hidden, note: TW.hiddenNote(r.hidden, r.via), rows } };
}
export function gatherLights(states, areaMap, shapeOverrides, tier, platformMap, typeOverrides, pairMap, manufacturerMap, nowMs, historical = false, reconnects = null, linkedCovers = null, reports = null){
  // tier: the tier, or {tier, addons} (the install's add-ons): the W- and P-series strips and the fixture shapes are
  // the light design tools (designUnlocked: Bright, Pro or Advanced smart lighting).
  const paid = designUnlocked(tier);
  // The type override: PadSpan Pro's, and Advanced smart lighting's (one of the light design tools); never Bright's.
  const pro = tierAtLeast(tier && typeof tier === "object" ? tier.tier : tier, "pro")
    || (!!tier && typeof tier === "object" && hostAddon(tier, "lighting"));
  // A verified motion+occupancy pair (see computeMotionOccupancyPairs) rides
  // the map as ONE marker on the motion entity — the occupancy half never
  // gets its own row. The owner: every motion-class marker should look and act
  // the same to a viewer, so the merged marker reads its OWN state and
  // last_changed only, below — an occupancy half that stays "on" after the
  // motion signal itself clears no longer holds the glow open. Without
  // this, a room with a dual-report sensor pulsed far longer than a room
  // with a plain PIR, for no difference a viewer looking at the map could
  // ever see (2026-09-04, live: G7TG and Living Room's paired occupancy
  // halves were both still "on" minutes after their own motion entities
  // had cleared, keeping those two markers lit while every unpaired PIR
  // in the house had already gone quiet).
  // primaryFor: secondary eid -> primary eid, used only to exclude the
  // occupancy half of a verified motion+occupancy pair from getting its own
  // row — it is not a separate device on this map, it is folded into its
  // motion partner (2026-09-04 finding: an unfolded occupancy half stayed
  // "on", and lit, minutes after its own motion entity had cleared).
  const primaryFor = pairMap || {};
  // isAtlasEntity (light_codes.js) is the one place "which entities does
  // Atlas admit at all" is declared — replaces a hand-typed OR-chain, one
  // clause per class, that used to live here AND, separately, in
  // ensureLightsRegistry's own areaMap filter above; the two had already
  // drifted once (lock admitted here since gap #8, never added to the
  // other copy — found in the Phase 2a registry audit, 2026-09-19).
  const lights = Object.keys(states || {})
    .filter(eid => isAtlasEntity(eid, states[eid].attributes) && !primaryFor[eid]
      // A cover (blind, garage door, gate) is on the Atlas only once it is
      // linked to a wall (Mapping → the door's wall section): until then a
      // house's blinds are not new rows, codes or "left open" warnings.
      && (!eid.startsWith("cover.") || !!(linkedCovers && linkedCovers.has(eid))))
    .map(eid => ({
      entity_id:     eid,
      friendly_name: states[eid].attributes?.friendly_name || eid,
      // UniFi Utopia's access points: their "Online" sensor says so (light_codes.js isWifiAccessPoint).
      wifi_access_point: states[eid].attributes?.wifi_access_point === true,
      state:         states[eid].state,   // "on" | "off" | "unavailable"
      // Captured now that binary_sensor. admits TWO distinct device_class
      // families (motion/occupancy and door/window) — isMotionSensor and
      // isDoorSensor (light_codes.js) both need this to tell their own
      // class apart post-gather; a bare domain-prefix check stopped being
      // sufficient the moment a second binary_sensor family was admitted.
      device_class:  states[eid].attributes?.device_class || null,
      area_name:     areaMap[eid] || null,
      // The user's word beats detection, at pro (or with Advanced smart
      // lighting): forced class from settings.light_type_overrides. Never
      // applies to a fan or a lock (the domain is the class).
      type_override: pro && !eid.startsWith("fan.") && !eid.startsWith("lock.") && !eid.startsWith("cover.") && typeOverrides ? (typeOverrides[eid] || null) : null,
      // The fan card's inputs, present only on fan.* entities.
      pct:           eid.startsWith("fan.") ? (Number.isFinite(Number(states[eid].attributes?.percentage)) ? Number(states[eid].attributes.percentage) : null) : null,
      preset_modes:  eid.startsWith("fan.") && Array.isArray(states[eid].attributes?.preset_modes) ? states[eid].attributes.preset_modes : null,
      preset_mode:   eid.startsWith("fan.") ? (states[eid].attributes?.preset_mode || null) : null,
      oscillating:   eid.startsWith("fan.") ? (typeof states[eid].attributes?.oscillating === "boolean" ? states[eid].attributes.oscillating : null) : null,
      direction:     eid.startsWith("fan.") ? (states[eid].attributes?.direction || null) : null,
      // How far open a cover is (blinds, a garage door), 0-100, when it says.
      position:      eid.startsWith("cover.") && Number.isFinite(Number(states[eid].attributes?.current_position))
                       ? Number(states[eid].attributes.current_position) : null,
      // When a motion/occupancy sensor last flipped state — while it is OFF
      // that IS when it last stopped tripping. The renderer fades a purple
      // "recently active" pulse over the 6h after this, past which it draws
      // nothing. For a temperature sensor this is instead "when did it last
      // REPORT" (last_updated, not last_changed — a steady room repeats the
      // same reading every poll, and last_changed would go stale even
      // though the device is actively still reporting), gating the "gave
      // the temperature in the last hour" rule before the number shows.
      // Either way it is HA's own top-level field, not an attribute. A
      // paired primary reads its OWN last_changed only — see the fold
      // comment above "state" for why the occupancy half is never
      // consulted, here or there.
      // When it last GAVE its reading (light_codes.js reportedAt): its state's
      // last_reported (never in a browser's states) or last_updated, or the
      // integration's report (`reports`, sensor_reports.py), the newest.
      last_changed:  eid.startsWith("sensor.") ? reportedAt(states[eid], reports && reports[eid])
                     : eid.startsWith("binary_sensor.") || eid.startsWith("cover.") ? _realLastChanged(states[eid].last_changed, reconnects && reconnects[eid])
                     : null,
      // The house's window for that reading (light_codes.js readingFresh: Settings → Atlas, sent with the reports).
      fresh_ms:      eid.startsWith("sensor.") ? readingWindowMs(reports) : null,
      // The reading itself, rounded — "inside is simply the temperature, 3
      // digit, and larger". Only sensor.* entities carry one; everything
      // else is null, same gating convention as the fan card's own fields.
      temperature:   eid.startsWith("sensor.") && states[eid].attributes?.device_class === "temperature"
                       && Number.isFinite(Number(states[eid].state))
                       ? Math.round(Number(states[eid].state)) : null,
      // The same reading, one class down — humidity, rounded the same way.
      humidity:      eid.startsWith("sensor.") && states[eid].attributes?.device_class === "humidity"
                       && Number.isFinite(Number(states[eid].state))
                       ? Math.round(Number(states[eid].state)) : null,
      // An air-quality reading, unrounded (airQualityBadness bands it), and
      // its unit for the index — only for the air-quality classes.
      air_value:     eid.startsWith("sensor.") && AIR_QUALITY_CLASSES.includes(states[eid].attributes?.device_class)
                       && Number.isFinite(Number(states[eid].state)) ? Number(states[eid].state) : null,
      air_unit:      eid.startsWith("sensor.") ? (states[eid].attributes?.unit_of_measurement || "") : "",
      // The graded WORD an enum air-quality sensor reports ("moderate") —
      // airQualityBadness bands it; the index shows the word itself.
      air_level:     states[eid].attributes?.device_class === "enum" && isAirQualityEntity(eid, states[eid].attributes)
                       ? String(states[eid].state).toLowerCase() : null,
      // The effect list is what makes a light WLED-class (W-series code,
      // purple border, effects dialog). Free tier: every light is a light.
      effect_list:   paid && Array.isArray(states[eid].attributes?.effect_list) ? states[eid].attributes.effect_list : null,
      // A power team's own light (power_team.py): its effects are the day and sleep, not a strip's (isWledLight).
      power_team:    !!states[eid].attributes?.padspan_power_team,
      // Which integration created the entity — "partition" is the P-series
      // signal (see isPartitionLight). Gated like effect_list: free tier
      // never sees a strip class at all.
      platform:      paid ? ((platformMap && platformMap[eid]) || null) : null,
      // The device registry's manufacturer string — identifying hardware,
      // never gated. Often a raw Zigbee/Tuya firmware signature rather than
      // a retail brand name; that is what HA itself knows, so it is what
      // this shows.
      brand:         (manufacturerMap && manufacturerMap[eid]) || null,
      // What the fixture is actually throwing right now. Showcase draws and
      // glows each light in its OWN colour at its OWN brightness; the working
      // map paints a default-amber marker in the colour, never the brightness.
      rgb:           Array.isArray(states[eid].attributes?.rgb_color) ? states[eid].attributes.rgb_color : null,
      bri:           Number(states[eid].attributes?.brightness) || null,
      // Kelvin, ungated like rgb/bri: a white-only bulb's pool should read
      // warm or cool as the bulb actually is, not default amber.
      ct:            Number(states[eid].attributes?.color_temp_kelvin) || null,
      // Dimmable is a CAPABILITY and ungated like rgb/bri — it gates whether
      // a long-press has anything to offer, which is control, not a paid map
      // feature. Same evidence rule the popup itself uses: the modes say so,
      // or the light is reporting a brightness right now.
      dimmable:      (Array.isArray(states[eid].attributes?.supported_color_modes)
                        && states[eid].attributes.supported_color_modes.some(m => m !== "onoff" && m !== "unknown"))
                     || typeof states[eid].attributes?.brightness === "number",
    }))
    .sort((a, b) =>
      (a.area_name || "\xff").localeCompare(b.area_name || "\xff") ||
      a.friendly_name.localeCompare(b.friendly_name));
  assignLightCodes(lights);
  for (const l of lights) {
    // An exact device's lights are drawn as the device is (see _exactReported).
    if (_exact.byEid.has(l.entity_id)) l.state = _exactReported(states, l.entity_id) ?? l.state;
    // A power team's wall dimmer or bulb is drawn as its team is (power_team_card.js): lit while the team is (a dimmer
    // left on with its bulbs told off is dark), in the team's brightness and colour.
    const look = TEAM ? TEAM.teamLook(states, l.entity_id) : null;
    if (look) {
      l.team = look.team; l.state = look.state; l.dimmable = true;
      if (look.rgb) l.rgb = look.rgb;
      if (look.bri) l.bri = look.bri;
      if (look.ct) l.ct = look.ct;
    }
    // A pressed switch shows pressed until HA agrees or the claim times out.
    const eff = historical ? { state: l.state, optimistic: false } : effectiveState(l.entity_id, l.state);
    l.state = eff.state; l.optimistic = eff.optimistic;
    l.shape = paid ? resolveLightShape(l, shapeOverrides) : "hex";
    // The last dimmed level is only visible while a light is on — remember
    // it here, on the pass both views already make, so off→on can restore it.
    // Not for an exact device: it comes on at its look's brightness, on every
    // phone, kiosk and desktop alike.
    if (!historical && l.state === "on" && typeof l.bri === "number" && l.bri >= 1 && !_exact.byEid.has(l.entity_id)) _recordBrightness(l.entity_id, l.bri);
    // Computed fresh on every gather (states poll), not cached on the
    // object across polls — a device recovering or going stale needs the
    // dot to move without waiting for something else to invalidate it.
    // nowMs is injectable (same pattern as buildIsoSVG's opts.nowMs) so a
    // test can pin elapsed time instead of racing the real clock.
    const h = healthOf(l, Number(nowMs) || Date.now());
    l.healthy = h.healthy; l.healthReason = h.reason;
  }
  return lights;
}

// Has this fixture actually been WORKED ON?
//
// Deliberately not "has a position": dropping a light where it really is is the
// baseline act of building the map, and on a finished house nearly every light
// has been dropped — so counting a move would leave the filter hiding nothing.
// Work means the fixture was described: given a size, an angle, a colour, or a
// shape of its own. The default amber every drop stamps is not a colour choice.
const _DROP_COLOR = "#fbbf24";
export function lightIsTouched(l, shapeOverrides, placements, linkedDoorEids) {
  // A door/window has no size, rotation or colour of its own to have
  // touched — that whole concept belonged to point-placement, which a door
  // stopped using in the step 1 correction (docs/IDEA_DOOR_WINDOW_BARRIERS.md).
  // Left unguarded, a door carrying a leftover light_positions_m entry from
  // BEFORE that correction (width_cm/rotation/colour, from when it still
  // drew as a draggable point) read as "touched": the Untouched count and
  // filter were both wrong, and its row offered a "Revert" that would have
  // re-written that same stale entry right back into the draft.
  //
  // 2026-09-10, live report: linking a door to a wall (the ONLY real
  // "work" a door has) still left it reading as untouched — "Hide untouched"
  // hid it right back, including the wall segment itself, with no way to
  // tell from the map that the link had actually worked. A door IS touched
  // once it is actually linked to a wall (rf_barriers_m.linked_entity_id) —
  // linkedDoorEids is that set, built by the caller from the fabric.
  if (l.isDoor) return !!(linkedDoorEids && linkedDoorEids.has(l.entity_id));
  const eid = l.entity_id;
  if (shapeOverrides && shapeOverrides[eid]) return true;
  const p = placements && placements[eid];
  if (!p) return false;
  // The same shape of problem as a door, for the same reason: a motion,
  // temperature, humidity, air-quality or lock sensor draws its class's
  // fixed glyph and border colour (TEMP_BORDER, AIR_BORDER, ...) — there is
  // no size, rotation or colour of its own to have touched, so the checks
  // below can never be satisfied by anything short of the undocumented
  // "bump the width to fake it" workaround every currently-visible one of
  // these was given by hand. Placement is the only real work these classes
  // have. 2026-09-15, live: "I did place the air sensors, the
  // placing tools don't work" — a fresh drop (draft or saved) sets x_m/y_m
  // alone, so it read as untouched and Hide-untouched hid it right back,
  // both while dragging and forever after, with no marker left to see or
  // save. Humidity is included pre-emptively — it draws the exact same
  // fixed glyph shape, so it would hit the identical trap the moment
  // anyone placed one. Flood joins the same list for the same reason
  // (2026-09-18) — its whole "reading" is the ring it draws while wet, no
  // shape/size/colour of its own either.
  if (hasFixedGlyph(l)) return true;
  if (Number(p.width_cm) > 0 || Number(p.height_cm) > 0) return true;
  if (Number(p.rotation)) return true;
  if (p.color && String(p.color).toLowerCase() !== _DROP_COLOR) return true;
  return false;
}

// Legend for the shape vocabulary — the map is only readable at a glance if
// the outlines are decodable. Only the kinds actually present are listed, so
// a house with no fans never shows a fan key.
function buildShapeLegend(el, lights){
  // "door" is deliberately never in this set: a door/window sensor never
  // draws a point marker on this map (see the barrier-drawing pass in
  // iso_lights.js) — a legend entry for a glyph that never appears would be
  // its own small case of "doesn't make sense" (2026-09-08).
  const present = new Set(lights.map(l => l.shape).filter(k => k !== "door"));
  const row = el("div", { class: "lv-legend" });
  for (const [kind, label] of lightShapes()) {
    if (kind === "auto" || !present.has(kind)) continue;
    const cell = el("span", { class: "lv-legend-chip" });
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", "16"); svg.setAttribute("height", "16");
    svg.setAttribute("viewBox", "0 0 18 18");
    svg.innerHTML = shapeSvg(kind, 9, 9, 6.5, 'fill="none" stroke="#94a3b8" stroke-width="1.6"');
    cell.appendChild(svg);
    cell.appendChild(el("span", {}, label));
    row.appendChild(cell);
  }
  return row.childNodes.length ? row : null;
}

// ── Live Aboard: the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md) ──────────────────
// Normally off (settings.atlas_3d_enabled). Off, the card is exactly what it
// always was: no switch, and views/live_aboard.js — three.js with it — is never
// even imported. On, a Map / 3D switch sits beside the zoom buttons (and in
// the rail on the edge-to-edge layout), and each screen remembers its choice
// per browser, so the wall PC can open in 3D. The 3D view is one long-lived
// element per screen (live_aboard.js liveAboardSlot), moved into each new
// card beside the stage, which it hides while it shows. It loads with
// import().catch, and every failure puts the flat Atlas back, counted once.
// The sidebar Atlas's scroll bars go away once nobody has touched the page for five minutes (2026-11-11: a map
// left showing, a wall above all, shouldn't keep two grey bars on it), and come back at the next touch, key or
// pointer move. One clock and one set of listeners for the page, on the newest sidebar card's stage; the map still
// scrolls and pans with its bars hidden. Mapping's map keeps its bars: someone is working there.
export const BARS_IDLE_MS = 5 * 60 * 1000;
// The stage is held weakly: a card the page has dropped (the panel's Overview as Atlas, left) is not kept for the
// clock's sake, with the whole Atlas under it.
const _bars = { last: Date.now(), stage: null, wired: false, timer: null };
export function barsQuiet(now, last) { return now - last >= BARS_IDLE_MS; }
function _barsPaint() {
  const st = _bars.stage && typeof _bars.stage.deref === "function" ? _bars.stage.deref() : _bars.stage;
  if (!st || !st.classList || typeof st.classList.toggle !== "function") return;
  st.classList.toggle("lv-quietbars", barsQuiet(Date.now(), _bars.last));
}
// Wired once, when this file loads (never by a card: every card sets up the same listeners and timers, tests/test_live_aboard.py).
// On the document, not the window: the window's key and resize listeners are the views' own, counted and taken
// away with them (tests/js/live_aboard_screen.mjs).
if (typeof document !== "undefined" && document.addEventListener) {
  _bars.wired = true;
  const woke = () => { _bars.last = Date.now(); _barsPaint(); };
  for (const ev of ["pointerdown", "pointermove", "wheel", "keydown", "touchstart"]) document.addEventListener(ev, woke, { passive: true, capture: true });
  if (typeof setInterval === "function") { _bars.timer = setInterval(_barsPaint, 30000); if (_bars.timer && _bars.timer.unref) _bars.timer.unref(); }
}
function _barsWatch(stage) {
  _bars.stage = typeof WeakRef === "function" && stage ? new WeakRef(stage) : stage;
  _barsPaint();
}
/** A surface's card has left the page for good (Mapping left: views/maps.js leave). What this module keeps per
 *  surface for its newest card (the 3D switch, a 3D view waiting to mount, a redraw once a picture lands) and the
 *  weather overlay sitting in its stage let go of it, so the old Atlas, some 11k page parts, can go. Each was
 *  replaced only by the next card for that surface, so leaving one kept the last copy for as long as the page stayed
 *  open. The next card sets each anew; the weather carries on where it was (its state is the slot's, not the
 *  stage's). */
export function releaseCard(slot) {
  const k = String(slot || "atlas");
  _laWaiting.delete(k); _la3dPickers.delete(k); _abRedraw.delete(k); _forestRedraw.delete(k);
  if (WX && WX.atlasWeatherSlot) { try { WX.atlasWeatherSlot(k).detach(); } catch (_) { /* nothing mounted */ } }
  if (_puzzleStage && _puzzleStage.isConnected === false) _puzzleStage = null;
}
const _LA_PICK = "padspan_lv_3d_";
const _la3dPicked = (slot) => { try { return localStorage.getItem(_LA_PICK + slot) === "1"; } catch (_) { return false; } };
const _la3dPick = (slot, on) => { try { localStorage.setItem(_LA_PICK + slot, on ? "1" : "0"); } catch (_) {} };
// Live Aboard's own small things kept per browser (its saved views, the
// first-time card seen): the view keeps nothing itself; the card keeps them.
const _laPrefs = {
  get: (k) => { try { return localStorage.getItem("padspan_la3d_" + k); } catch (_) { return null; } },
  set: (k, v) => { try { localStorage.setItem("padspan_la3d_" + k, String(v)); } catch (_) {} },
};
let _LA = null;                       // views/live_aboard.js, once loaded
/** A line new to a screen starts as what the screen had before it (Shades and Thermostats out of Audio, 2026-11-26:
 *  lights_panel.js _roomParts): ticked when `on` and the screen keeps nothing for it yet. Once per screen and line,
 *  whatever `on` is (its own mark, beside the list: the list keeps only its own lines), so a line unticked later stays
 *  unticked, and one that wasn't carried is never ticked by itself afterwards. */
export const carryShowLine = (slot, key, on) => {
  if (!slot || _laPrefs.get(`carried_${slot}_${key}`)) return;
  _laPrefs.set(`carried_${slot}_${key}`, "1");
  if (!on) return;
  try {
    const o = JSON.parse(_laPrefs.get(`show_${slot}`) || "{}");
    if (o && typeof o === "object" && typeof o[key] !== "boolean") { o[key] = true; _laPrefs.set(`show_${slot}`, JSON.stringify(o)); }
  } catch (_) { /* nothing kept, nothing carried */ }
};
/** What a screen's ⋯ list (live_aboard_show.js) says of a line it keeps per screen, or undefined: the flat map's
 *  flatShow, and the Atlas header's tip (lights_panel.js) for "light_taps" (review 2026-11-11, C10). */
export const screenShowLine = (slot, key) => {
  if (!slot) return undefined;
  try { const o = JSON.parse(_laPrefs.get(`show_${slot}`) || "{}"); return o && typeof o[key] === "boolean" ? o[key] : undefined; } catch (_) { return undefined; }
};
let _laLoading = null, _laLoadFailed = false, _laNoGl = false, _laNoGlSent = false;
const _laWaiting = new Map();         // slot -> the newest card's mount, while it loads
const _la3dPickers = new Map();       // slot -> the newest card's Map / 3D switch (pick3d)
// A screen that cannot draw 3D is remembered per PadSpan build (the
// cache-busting query this file was loaded with; a new build tries once
// more). No WebGL2 is kept for the browser: a reload neither downloads
// three.js nor looks again. Too slow is kept for this browser session only
// (one frame-time check: a tablet busy at boot, or a GPU process that crashed
// once, is not slow for good). A tap on the greyed 3D button, or on the
// reason beside it, tries once more, whatever stopped it (la3dRetry, _laTry).
// A browser that has drawn Live Aboard before (the view marks it "drawn" as
// it opens: live_aboard.js decideQuality) and has no WebGL2 now has switched
// its graphics off, as Chrome does after a graphics crash until it is
// restarted: kept for the session only, so a restarted browser looks again,
// and said so (_LA_WHY.no_webgl).
const _LA_FAILED = "padspan_la3d_failed", _LA_KEEP = ["no_webgl", "slow_gpu"];
const _LA_BUILD = new URL(import.meta.url).search;
const _laDrawn = () => _laPrefs.get("drawn") === "1";
const _laKeptIn = (why) => (why === "slow_gpu" || (why === "no_webgl" && _laDrawn()) ? sessionStorage : localStorage);   // may throw: used in try
// Chrome may bring a session's storage back with its tabs (a relaunch, "Continue where you left off", a crash
// restore): a drawn browser's "graphics off" is looked at once more on each page load, and dropped if WebGL2 is
// there again, so a wall restarted by itself shows Live Aboard without a tap (review 2026-12-20).
let _laRechecked = false;
// The "graphics switched off" line in the usage report (telemetry.py HOUSE3D_EVENTS house3d_gfx_off:*), each word once
// per page load as house3d_fallback is: shown (la3dWhyNot), the graphics back by the re-check here (back_auto) or after a
// tap (back_tap, la3dRetry). The re-check runs where no card's sender is to hand: its word waits for the next card with one.
const _laGfxSent = new Set(), _laGfxDue = new Set();
function _laGfxCount(word, telemetry){
  if (word) _laGfxDue.add(word);
  if (typeof telemetry !== "function") return;
  for (const w of [..._laGfxDue]) {
    _laGfxDue.delete(w);
    if (_laGfxSent.has(w)) continue;
    _laGfxSent.add(w);
    try { telemetry(`house3d_gfx_off:${w}`); } catch (_) { /* the report must never be the error */ }
  }
}
function _laStored(){
  for (const why of _LA_KEEP) {
    try {
      const r = JSON.parse(_laKeptIn(why).getItem(_LA_FAILED) || "null");
      if (r && r.build === _LA_BUILD && r.why === why) {
        if (why === "no_webgl" && _laDrawn() && !_laRechecked) {
          _laRechecked = true;
          if (_laHasGl()) { _laKeptIn(why).removeItem(_LA_FAILED); _laNoGl = false; _laGfxCount("back_auto"); continue; }
        }
        return why;
      }
    } catch (_) {}
  }
  return null;
}
const _laCannotHere = () => _laStored() || (_laNoGl ? "no_webgl" : null);
/** Why this device shows no 3D view (no WebGL, too slow), or null: the Furnish tab's way to the Plans list. */
export const la3dCannotHere = () => _laCannotHere();
function _laRemember(why){
  if (!_LA_KEEP.includes(why) || _laStored() === why) return;
  try { _laKeptIn(why).setItem(_LA_FAILED, JSON.stringify({ build: _LA_BUILD, why })); } catch (_) {}
}
function _laForget(){
  for (const why of _LA_KEEP) { try { _laKeptIn(why).removeItem(_LA_FAILED); } catch (_) {} }
  _laNoGl = false;
}
// WebGL2, tried on a canvas of its own before three.js is downloaded.
function _laHasGl(){
  try {
    const gl = document.createElement("canvas").getContext("webgl2");
    if (!gl) return false;
    try { const x = gl.getExtension("WEBGL_lose_context"); if (x) x.loseContext(); } catch (_) {}
    return true;
  } catch (_) { return false; }
}
// 3D that stopped is tried again by itself on a later poll (_laHeal, from mount3d), a few times per page load, waiting
// longer each time, so a wall nobody taps or reloads gets it back. On every screen: a code download that failed (load),
// a lost graphics context the browser never gave back (context_lost: the view waited for it first) and an error (one
// throw is not broken for good: a kiosk wall stayed flat until someone restarted its browser, 2026-12-24). On a wall
// also (_LA_WALL_ONLY) a "too slow" verdict (slow_gpu: one check, on a wall busy at boot or with a GPU that crashed
// once, is not slow for good) and no WebGL (no_webgl: a browser that switched its graphics off may switch them back
// on); elsewhere those two wait for a tap, so a slow desktop never flips into 3D and back by itself. A tap always
// tries now (la3dRetry); both go through _laTry. The first wait (ms); each try doubles it.
const _LA_HEAL_MS = { load: 30000, context_lost: 60000, error: 60000, slow_gpu: 180000, no_webgl: 180000 }, _LA_HEAL_TRIES = 3;
const _LA_WALL_ONLY = ["slow_gpu", "no_webgl"];
/** A wall: kiosk (?kiosk=1), and not the iPhone app's page (kiosk too, but a phone in a hand: lights_panel.js _app). */
const _laWall = (h3) => !!h3 && h3.kiosk === true && h3.app !== true;
/** Does `why` heal by itself on this screen (wall: _laWall)? */
const _laHealsHere = (why, wall) => !!_LA_HEAL_MS[why] && (wall || !_LA_WALL_ONLY.includes(why));
const _laHeals = new Map();           // "<from>" or "<from>:<slot>" -> {n: tries made, at: when the next is due}
// A screen whose 3D view then runs an hour without stopping (_LA_HEAL_LASTS) gets its tries back: a wall left on for
// weeks is not held flat for good by a few bad nights. A wall that really is too slow never runs that long, so it
// stays at its few tries a page load (on a wall: the 3D view for a moment, then flat again, about 3, 9 and 21 minutes in).
const _LA_HEAL_LASTS = 3600000;
const _laWorking = new Map();         // slot -> since when (ms) its 3D view has been seen working, poll after poll
// A slot made afresh by a try (context_lost, slow_gpu), until its next attach hands the view what the try was for: the
// view counts how it went (house3d_retry:<from>:ok when it is drawn, :fail when it stops again; live_aboard.js).
const _laRetryFor = new Map();
let _laLoadTry = 0, _laLoadSent = false;   // the code download's tries made (the next asks under &retry=n); its failure counted
/** The 3D code's address now. A browser keeps a module that failed as failed, so a later try asks under a new one:
 *  &retry=n on live_aboard.js and the files that are the 3D view's own only, each passing it on to the next; what
 *  they import of the panel's (its words, this file, the dialogs' keys) they ask for under the page's stamp, so the
 *  page never runs a second copy of those (each with its own listeners, timers and language). One the page may not
 *  hold yet, and the 3D file needs, is asked for again under that file's own address if the page's failed
 *  (`.catch(() => import(own))`): the only copy then, so a retry heals it too. A healed module asks for the panel's
 *  files the same way, and so does what it imports, so it never passes the retry on (tests/test_import_stamps.py). */
const _laQ = () => _retryQ(_laLoadTry);
/** A file's address after `n` failed tries (the regrouped Atlas's file asks the same way: homesModule). */
function _retryQ(n){ return _LA_BUILD + (n ? `${_LA_BUILD ? "&" : "?"}retry=${n}` : ""); }
/** A try at `key` (from: a _LA_HEAL_MS kind) due now? The first sight of a failure starts its wait; true takes the try. */
function _laHealDue(key, from, now = Date.now()){
  let h = _laHeals.get(key);
  if (!h) _laHeals.set(key, h = { n: 0, at: now + _LA_HEAL_MS[from] });
  if (h.n >= _LA_HEAL_TRIES || now < h.at) return false;
  h.n++;
  h.at = now + _LA_HEAL_MS[from] * 2 ** h.n;
  return true;
}
/** Forget what was kept (no WebGL, too slow) and make each of `slots`' failed views afresh. The next attach starts it again. */
function _laAfresh(slots){
  _laForget();
  if (_LA) for (const k of slots) if (_LA.liveAboardSlot(k).failed) _LA.releaseLiveAboardSlot(k);
}
/** Try 3D again now, whatever stopped it: the one way back, a tap's (la3dRetry) and by itself (_laHeal). The code
 *  download asked for again (under &retry=n), or what was kept forgotten and each of `slots`' failed views made afresh. */
function _laTry(slots){
  if (_laLoadFailed) { _laLoadFailed = false; _laLoading = null; _laLoadTry++; return; }
  _laAfresh(slots);
}
/** When `slot`'s next try by itself at `why` is due (ms), or null with none left this page load or none made by
 *  itself on this screen (wall: _laWall; elsewhere too slow and no WebGL wait for a tap). Not yet seen (the
 *  next poll starts its wait): a whole wait from now. */
function _laNextTry(why, slot, wall, now = Date.now()){
  if (!_laHealsHere(why, wall)) return null;
  const h = _laHeals.get(why === "load" ? "load" : `${why}:${slot}`);
  if (!h) return now + _LA_HEAL_MS[why];
  return h.n >= _LA_HEAL_TRIES ? null : h.at;
}
// A context lost in the view's first seconds (live_aboard.js .lostEarly): the GPU could not cope with the start, so the
// view starts lighter (p.lighter: Auto on Low) the next time in this browser session, for this build, as too slow is kept.
const _LA_LIGHTER = "padspan_la3d_lighter";
const _laLighter = () => { try { return sessionStorage.getItem(_LA_LIGHTER) === _LA_BUILD; } catch (_) { return false; } };
const _laLostEarly = (s) => { if (s && s.lostEarly && !_laLighter()) { try { sessionStorage.setItem(_LA_LIGHTER, _LA_BUILD); } catch (_) {} } };
/** The screen's 3D wanted and stopped: tried again once its wait is over (see above), whatever stopped it. */
function _laHeal(h3){
  if (_laLoadFailed) {
    if (_laHealDue("load", "load")) _laTry([]);
    return;
  }
  const why = _laCannotHere() || (_LA ? _LA.liveAboardSlot(h3.slot).failed : null);
  if (_LA && !why) { _laLasts(h3.slot); return; }
  _laWorking.delete(h3.slot);
  if (why && _laHealsHere(why, _laWall(h3)) && _laHealDue(`${why}:${h3.slot}`, why)) { _laTry([h3.slot]); _laRetryFor.set(h3.slot, why); }
}
/** The slot's 3D view seen working on this poll: an hour of it gives back the slot's tries (the code, once it has
 *  arrived, is never asked for again). */
function _laLasts(slot, now = Date.now()){
  const since = _laWorking.get(slot);
  if (since === undefined) { _laWorking.set(slot, now); return; }
  if (now - since < _LA_HEAL_LASTS) return;
  for (const why of Object.keys(_LA_HEAL_MS)) _laHeals.delete(`${why}:${slot}`);
}
function _laRetryTake(slot){ const r = _laRetryFor.get(slot) || null; _laRetryFor.delete(slot); return r; }
/** One report word through the card's sender; a try at the download that worked is counted in _laLoad's .then. */
function _laSay(telemetry, word){ try { if (typeof telemetry === "function") telemetry(word); } catch (_) { /* the report must never be the error */ } }
// quiet: asked only for the regrouped Layers' notes (lineRows), never by a press for 3D: a download that fails then
// records nothing, sends nothing and leaves the 3D button as it was; the next ask for 3D downloads again.
let _laQuiet = false, _laNotesAsked = false;
function _laLoad(slot, mount, telemetry, quiet = false){
  if (_laLoadFailed) return;
  if (!quiet) _laQuiet = false;
  if (!_laLoading && !_laHasGl()) {
    if (quiet) return;
    // No WebGL2 here: nothing to download. Counted once, as the view would.
    if (!_laNoGlSent) { _laNoGlSent = true; try { if (typeof telemetry === "function") telemetry("house3d_fallback:no_webgl"); } catch (_) {} }
    _laNoGl = true;
    _laRemember("no_webgl");
    // A try by itself at no WebGL (_laHeal) that found none again; one that found it is counted by the view it opens.
    if (_laRetryFor.get(slot) === "no_webgl") { _laRetryFor.delete(slot); _laSay(telemetry, "house3d_retry:no_webgl:fail"); }
    return;
  }
  _laWaiting.set(slot, mount);
  if (_laLoading) return;
  _laQuiet = quiet;
  _laLoading = import(`./live_aboard.js${_laQ()}`)
    .then(m => {
      _LA = m;
      if (_laLoadTry) _laSay(telemetry, "house3d_retry:load:ok");
      const waiting = [..._laWaiting.values()];
      _laWaiting.clear();
      for (const fn of waiting) { try { fn(); } catch (_) { /* each mount counts its own failures */ } }
    })
    .catch(err => {
      if (_laQuiet) { _laLoading = null; _laWaiting.clear(); return; }   // the notes' own: nothing recorded (see quiet)
      console.warn("PadSpan: live_aboard failed to load", err);
      _laLoadFailed = true;
      const waiting = [..._laWaiting.values()];
      _laWaiting.clear();
      // The one failure no 3D view can count: the module never arrived (load; error is the view's own guard). Once
      // per page load, as the view counts its own; and each try at it (_laHeal) that failed too.
      if (!_laLoadSent) { _laLoadSent = true; _laSay(telemetry, "house3d_fallback:load"); }
      if (_laLoadTry) _laSay(telemetry, "house3d_retry:load:fail");
      for (const fn of waiting) { try { fn(); } catch (_) {} }
    });
}
// What stopped 3D, said plainly; then what happens next (_laNextWords). wall: a wall (?kiosk=1, not the iPhone app's
// page: _laWall) with no try left by itself, where the graphics switched off get one line more (while a try is left the
// next-try words say what happens, and the two never contradict each other).
const _LA_WHY = {
  no_webgl: (wall) => (!_laDrawn() ? t("This screen can't draw Live Aboard (no WebGL).")
    : t("This browser has switched its graphics off (it does that after a graphics crash). Restart the browser to get Live Aboard back.")
      + (wall ? " " + t("This wall screen's browser needs restarting.") : "")),
  slow_gpu: () => t("This screen is too slow for Live Aboard."),
  context_lost: () => t("Live Aboard stopped (the graphics were reset)."),
  error: () => t("Live Aboard stopped with an error."),
  load: () => t("Live Aboard's files didn't arrive."),
};
/** What happens next, in words: the try it makes by itself while one is left, and that a tap tries now. */
function _laNextWords(why, slot, wall, now = Date.now()){
  const at = _laNextTry(why, slot, wall, now);
  if (at === null) return t("Tap to try again.");
  const min = Math.max(1, Math.ceil((at - now) / 60000));
  return tn(min, "Trying again by itself in {n} minute. Tap to try now.", "Trying again by itself in {n} minutes. Tap to try now.");
}
// A hold then a drag in 3D dims exactly as wirePress does, with its two helpers.
export { _exactBrightness, _tellProblems };

// ── The poll's redraw, patched (host.patchSvg: the sidebar's 5 s tick) ───────
// The sidebar builds a fresh card every poll, and the map's SVG with it. The
// drawing is one flat run of small parts under <svg> (floor plates, rooms,
// walls, each marker, the legend), and from one tick to the next almost all
// of them come out byte for byte the same. So the drawing is still made as one
// string, as ever; the last tick's <svg> moves into the new stage and only the
// parts whose markup changed are replaced. What is left is what a full rebuild
// would have made: the same markup, part for part. A different <svg> tag
// (size, viewBox), another key (floor, gaps, codes shown, settings, map), a stage
// that already holds something, or anything that does not split cleanly:
// the full rebuild, as before.

/** An <svg>…</svg> string as {open, kids, close}: its tag, each top-level
 *  part's markup (a text run is a part too), and "</svg>". null when it does
 *  not split cleanly (the caller rebuilds in full). */
export function svgParts(str){
  const s = String(str || "");
  if (!s.startsWith("<svg") || !s.endsWith("</svg>")) return null;
  const end = s.length - 6;
  // The end of the tag starting at i (its ">"), quotes respected; -1 if none.
  const tagEnd = (i) => {
    let q = "";
    for (let j = i + 1; j < s.length; j++) {
      const c = s[j];
      if (q) { if (c === q) q = ""; }
      else if (c === '"' || c === "'") q = c;
      else if (c === ">") return j;
    }
    return -1;
  };
  const o = tagEnd(0);
  if (o < 0 || o >= end || s[o - 1] === "/") return null;
  const kids = [];
  let i = o + 1, depth = 0, start = i;
  while (i < end) {
    if (s[i] !== "<") {
      const n = s.indexOf("<", i);
      const j = n < 0 || n > end ? end : n;
      if (depth === 0) kids.push(s.slice(i, j));
      i = j;
      continue;
    }
    if (s.startsWith("<!--", i) || s.startsWith("<![CDATA[", i)) {
      const close = s.startsWith("<!--", i) ? "-->" : "]]>";
      const j = s.indexOf(close, i);
      if (j < 0 || j + close.length > end) return null;
      if (depth === 0) kids.push(s.slice(i, j + close.length));
      i = j + close.length;
      continue;
    }
    const j = tagEnd(i);
    if (j < 0 || j >= end) return null;
    if (depth === 0) start = i;
    if (s[i + 1] === "/") depth--;
    else if (s[j - 1] !== "/") depth++;
    if (depth < 0) return null;
    if (depth === 0) kids.push(s.slice(start, j + 1));
    i = j + 1;
  }
  return depth === 0 ? { open: s.slice(0, o + 1), kids, close: "</svg>" } : null;
}

const _svgKept = new WeakMap();       // view -> the last drawing: {svg, open, kids, nodes, key}
/** Draws svgStr into stage, patching the last drawing for this view when it
 *  can (see above), else stage.innerHTML = svgStr. key = {text, model, floors}:
 *  a full rebuild whenever any of them is not what the last drawing had.
 *  Returns {full: true} or {full: false, replaced, kept} (the tests). */
export function drawStageSvg(stage, svgStr, view, key){
  const next = svgParts(svgStr);
  const prev = view ? _svgKept.get(view) : null;
  const same = prev && next && key && prev.key && prev.key.text === key.text && prev.key.model === key.model
    && prev.key.floors === key.floors && prev.open === next.open;
  // Only into a new, empty stage (the poll's new card), and never out of a
  // card still on screen; or where it is, in the stage it is in (a kept
  // card, host.keepCard: the rain, the hover box and the rest stay there).
  const inPlace = !!(same && prev.svg.parentNode === stage);
  if (same && (inPlace || (!stage.firstChild && !prev.svg.isConnected)) && prev.nodes.every(n => n.parentNode === prev.svg)) {
    const svg = prev.svg, old = prev.kids, kids = next.kids;
    // Each new part takes the first unused old node with the same markup,
    // in order; the rest are made, all in one parse.
    const pool = new Map();
    old.forEach((k, i) => { const a = pool.get(k); if (a) a.push(i); else pool.set(k, [i]); });
    const plan = [], made = [];
    let at = 0;
    for (const k of kids) {
      const a = pool.get(k);
      while (a && a.length && a[0] < at) a.shift();
      if (a && a.length) { at = a.shift() + 1; plan.push(at - 1); }
      else { plan.push(-1); made.push(k); }
    }
    let parsed = [];
    if (made.length) {
      const tmp = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      tmp.innerHTML = made.join("");
      parsed = [...tmp.childNodes];
    }
    if (parsed.length === made.length) {
      const used = new Set(plan.filter(i => i >= 0));
      const tail = prev.nodes.length ? prev.nodes[prev.nodes.length - 1].nextSibling : svg.firstChild;
      prev.nodes.forEach((n, i) => { if (!used.has(i)) svg.removeChild(n); });
      const nodes = new Array(kids.length);
      let ref = tail, m = parsed.length;
      for (let j = kids.length - 1; j >= 0; j--) {
        if (plan[j] >= 0) nodes[j] = prev.nodes[plan[j]];
        else { nodes[j] = parsed[--m]; svg.insertBefore(nodes[j], ref); }
        ref = nodes[j];
      }
      // Nothing else stays in the drawing but the people layer
      // (atlas_aboard.js, [data-live]): a press ring left by a hold the
      // poll cut short goes, as a full rebuild would take it.
      const mine = new Set(nodes);
      for (const n of [...svg.childNodes]) {
        if (!mine.has(n) && !(n.getAttribute && n.getAttribute("data-live") !== null)) svg.removeChild(n);
      }
      if (!inPlace) stage.appendChild(svg);
      _svgKept.set(view, { svg, open: next.open, kids, nodes, key });
      return { full: false, replaced: made.length, kept: used.size };
    }
  }
  stage.innerHTML = svgStr;
  const svg = stage.firstChild;
  if (view && key && next && svg && stage.childNodes.length === 1 && svg.childNodes.length === next.kids.length) {
    _svgKept.set(view, { svg, open: next.open, kids: next.kids, nodes: [...svg.childNodes], key });
  } else if (view) _svgKept.delete(view);
  return { full: true };
}

// ── The map card: control row + iso map ──────────────────────────────────────
// host = {
//   el(tag,attrs,children)            DOM builder
//   floors, model, byRoom, hiddenEids, lightsByEid, lightsLoading
//   view                              live {floorGap, horizGap, focusIdx, zoom}
//                                     object owned by the host (persists across
//                                     host re-renders)
//   saveView() → Promise              persist floorGap/horizGap/focusIdx
//   onHexesBuilt(isoDiv, rebuild)     wire hex interactions after every build
// }
// What the flat sidebar Atlas takes from Live Aboard (views/atlas_aboard.js):
// fetched only once Show people or Show tags & scanners is on, or Live Aboard
// is (its light kinds and furniture); off, never. A failure leaves the map as
// it always was. Loaded, the newest card of each screen draws again.
let _AB = null, _abLoading = null, _abFailed = false;
const _abRedraw = new Map();          // slot -> the newest card's redraw
function _abLoad(){
  if (_AB || _abFailed || _abLoading) return;
  _abLoading = import(`./atlas_aboard.js${new URL(import.meta.url).search}`)
    .then((m) => { _AB = m; for (const f of [..._abRedraw.values()]) { try { f(); } catch (_) { /* the next card draws */ } } })
    .catch((err) => { console.warn("PadSpan: atlas_aboard failed to load", err); _abFailed = true; });
}

// Showcase's West Coast Forest: the trees behind the flat map (atlas_forest.js),
// fetched the first time that theme is on and the Atlas draws it; any other
// theme never fetches it. A failure leaves the map without trees.
const FOREST_THEME = "west_coast_forest";
let _FOREST = null, _forestLoading = null, _forestFailed = false;
const _forestRedraw = new Map();          // slot -> the newest card's redraw
function _forestLoad(){
  if (_FOREST || _forestFailed || _forestLoading) return;
  _forestLoading = import(`./atlas_forest.js${new URL(import.meta.url).search}`)
    .then((m) => { _FOREST = m; for (const f of [..._forestRedraw.values()]) { try { f(); } catch (_) { /* the next card draws */ } } })
    .catch((err) => { console.warn("PadSpan: atlas_forest failed to load", err); _forestFailed = true; });
}

// How long Whole house's "Yes, change the whole house" stays armed untouched.
export const WH_ARM_MS = 10000;

// ── The preset bars' one rule (Look and Whole house, on the Atlas and in Mapping) ──
// A press says what the server answered: done, or not done and why. A press that deletes or overwrites what the house
// has saved asks first, in two taps on the same button (as Whole house Apply always did): never a confirm() box, which
// a wall screen can't be read from. The classic toolbar's Reset view asks the same way. A Set or a Delete changes one
// preset in the list as the server holds it now (padspan_ha/preset_save, preset_delete), never this screen's copy of
// the list: what another screen saved meanwhile is kept, and a name it saved asks before it is replaced.

/** Two taps on one button: ask(key, question) turns the button into its question and is false; the next press for the
 *  same key is true. Untouched for WH_ARM_MS, or disarm(), the button has its own words again. */
export function twoTap(btn, words){
  let armed = null, tm = null;
  const disarm = () => { armed = null; btn.textContent = words; if (tm) { clearTimeout(tm); tm = null; } };
  const ask = (key, question) => {
    if (armed === key) { disarm(); return true; }
    armed = key; btn.textContent = question;
    if (tm) clearTimeout(tm);
    tm = setTimeout(disarm, WH_ARM_MS);
    return false;
  };
  return { ask, disarm, armed: (key) => armed === key };
}

// How long a bar waits for an answer before it says none has come (the answer, when it comes, is said over it).
const BAR_ANSWER_MS = 15000;
/** A press's answer; meanwhile, past BAR_ANSWER_MS, the bar says no answer has come yet. */
async function barWait(say, run){
  const tm = setTimeout(() => say(t("No answer from Home Assistant yet"), 120000), BAR_ANSWER_MS);
  try { return await run(); }
  finally { clearTimeout(tm); }
}

/** One press from a preset bar to the server: the host's call (it sends `msg` and returns the answer, or throws the
 *  refusal), then whether the answer's settings hold what was meant (kept). A refused or failed call changed nothing.
 *  { stored: true, settings, trimmed } or { stored: false, why, code, settings } (code: the refusal's, e.g.
 *  preset_exists; settings: what the server holds, when its answer carried them; trimmed: {kept, of}, when it kept
 *  only the first lights a preset holds). */
export async function presetStore(say, call, msg, kept){
  let reply;
  try { reply = await barWait(say, () => call(msg)); }
  catch (e) { return { stored: false, why: errorText(e), code: e && e.code }; }
  const s = reply && reply.settings;
  if (s && kept(s)) return { stored: true, settings: s, trimmed: reply.trimmed || null };
  return { stored: false, why: t("the server did not take the change"), settings: s || null };
}

/** A preset bar's status line and its press in flight, kept on the view: a save draws the page again and a new card,
 *  whose line shows what the press got for as long as it was to show (view.barSaid), and whose buttons wait while the
 *  bar's own press is unanswered (view.barBusy). say(text, ms) writes on the newest card's line (view.barCards, held
 *  weakly: the view must not keep a card that was left); paint(fn) is called
 *  with true or false as the bar's press goes and comes back; run(press) says "Saving…" and holds the bar meanwhile. */
function barStatus(el, view, key){
  const node = el("span", { class: "lv-status" }, "");
  // What outlives a card is kept on the view as plain words and a flag (barSaid, barBusy). The newest card's own line
  // and button painters are reached through a weak hold (barCards): the view lives as long as the page, and a line or
  // a painter kept on it would keep the whole card, and Mapping's Atlas with it, after the card is left.
  const said = view.barSaid || (view.barSaid = {}), busy = view.barBusy || (view.barBusy = {});
  const cards = view.barCards || (view.barCards = {});
  const mine = { node, paints: [] };
  cards[key] = new WeakRef(mine);
  const newest = () => { const c = cards[key] && cards[key].deref(); return c || null; };
  const show = () => { const c = newest(); if (!c) return; const s = said[key]; c.node.textContent = s && s.until > Date.now() ? s.text : ""; };
  const later = (ms) => setTimeout(show, ms + 50);
  show();
  if (said[key] && said[key].until > Date.now()) later(said[key].until - Date.now());
  const say = (text, ms = 2600) => { said[key] = { text, until: Date.now() + ms }; show(); later(ms); };
  const paint = (fn) => { mine.paints.push(fn); fn(!!busy[key]); };
  const all = (on) => { const c = newest(); if (c) for (const f of c.paints) f(on); };
  const run = async (press) => {
    busy[key] = true;
    all(true);
    say(t("Saving…"), 120000);
    try { return await press(); }
    finally { busy[key] = false; all(false); }
  };
  return { node, say, paint, run, busy: () => !!busy[key] };
}
// The scene row's counts sent once a page load (the row shown).
const _sceneCounted = new Set();

// ── The poll's map card, kept (host.keepCard: the sidebar's 5 s tick) ───────
// The sidebar builds its page afresh every poll; the map card under it (its
// toolbar, rail, drawers, chips, legend and the stage) came out and went in
// again whole, and laying a new card out on a 4K wall was most of an update.
// So the sidebar hands in one object it keeps (host.keepCard), and a card
// still on screen and built from the same stays: the newest host goes into
// the card's own closures (every control reads it when used), the layer bar
// is built again only when what it shows changed (its counts, its dots), and
// the drawing is patched in place (drawStageSvg) with everything on the stage
// (the rain, the people, Live Aboard, the double-tap and the touch wiring)
// kept as it is. Anything else the card is built from (_cardSig: a setting,
// the tier, the layout, the floor, the spacing, an alert, the legend, another
// map) builds a new card, as before. The Mapping tab hands no keepCard.
const _CARD_DATA = new Set(["lightsByEid", "byRoom", "hiddenEids", "hiddenEidsMap", "ambient", "states", "entities", "config",
  "regIds", "emergency", "floodLatches", "model", "floors", "view", "lightsLoading", "shownAt", "keepTable", "keepFocused", "keepCard",
  "scenes"]);
function _cardSig(host, extra){
  return JSON.stringify([host, extra], (k, v) => (_CARD_DATA.has(k) ? undefined
    : typeof v === "function" ? "fn" : v instanceof Set ? [...v].sort() : v));
}
// Alert pulse's alerts (host.alertPulse; null while off) and the openings they flag.
function _cardAlerts(host){
  if (!host.alertPulse) return { alerts: null, openings: null };
  let wet = null;
  try {
    const w = host.weather;
    const d = WX && w && w.settings ? WX.decideAtlasWeather(WX.weatherSettingsFrom(w.settings), w.states, w.entities, Date.now()) : null;
    wet = d && (d.kind === "rain" || d.kind === "snow") ? d.kind : null;
  } catch (_) { wet = null; }
  const alerts = safetyAlerts(Object.values(host.lightsByEid || {}),
    { wet, floodLatches: host.floodLatches || {}, doorInvert: doorInvertOf(host.model), nowMs: Date.now() });
  const openings = {};
  for (const a of alerts) if (a.kind === "rain_open" || a.kind === "left_open") openings[a.eid] = a.kind;
  return { alerts, openings };
}
// The 3D house's part of the host while it is on (see h3 below), else null.
const _cardH3 = (host) => (host.house3d && host.house3d.settings && host.house3d.settings.atlas_3d_enabled === true
  && tierAtLeast(host.tier, house3dTier(host.house3d.settings)) ? host.house3d : null);
// An el() that also notes what it made (tag, attributes, text): what a part
// shows, as a key to compare from one tick to the next.
const _noting = (el, notes) => (tag, attrs, kids) => {
  notes.push([tag, Object.entries(attrs || {}).filter(([, v]) => typeof v !== "function"),
    (Array.isArray(kids) ? kids : [kids]).filter(c => typeof c === "string" || typeof c === "number")]);
  return el(tag, attrs, kids);
};

/** The Plans list there, from the 3D module (no GL asked of it): only ever on a press in that tab. The module the
 *  Atlas has (or is loading), else asked for at the address a load asks for now (_laQ): after a failed download and
 *  a retry that worked, it asked for the address that had failed. */
export const la3dPlansList = async (box, host) => {
  if (!_LA && _laLoading) await _laLoading;
  return (_LA || await import(`./live_aboard.js${_laQ()}`)).openPlansList(box, host);
};
/** Mapping → Layout's Save corrections (maps.js _carryOpenings): the doors and windows drawn in Live Aboard that go with
 *  the rooms it saved, from the 3D file as house3d_get gave it (live_aboard_draft.js carryOpenings), and whether this
 *  version may write that file. The rules are fetched only on that Save, only while Live Aboard is on. */
export const la3dCarryOpenings = async (got, floorId, before, after) => {
  const D = await import(`./live_aboard_draft.js${new URL(import.meta.url).search}`);
  return { ...D.carryOpenings(got && got.data && got.data.openings, floorId, before, after), writable: D.writable(got && got.data, got && got.writable) };
};
// The robot vacuum's card follows ⛶ as it pins to the panel's corner and back (atlas_screen.js paint): one watch per
// ⛶ button, which moves the newest map card's robot card (robotMount below).
const _robotPinWatch = new WeakMap();
// Each map's beacons from one drawing to the next (by its view, which outlives the poll's new cards): what they were
// drawn as (memo: which were one group, where each name stood; marker_groups.js layoutMarks) and the size the drawing
// last showed at (memo.ppu, which relayBeacons writes each time it measures it: after a drawing or a zoom, or when the
// map's box is shown or sized), so each drawing lays its beacons out once, for the size they show at.
const _beaconsByView = new WeakMap();
const _beaconsOf = (view) => {
  let b = _beaconsByView.get(view);
  if (!b) _beaconsByView.set(view, b = { memo: {} });
  return b;
};
export function buildLightsMapCard(hostIn){
  const keep = hostIn.keepCard || null;
  // The regrouped arrangement asked for and its file not in: asked for (again, once its wait is over), at every drawing.
  if (hostIn.layoutHomes && hostIn.layoutV2 && hostIn.displayMode && !_HOMES) _homesAsk(hostIn);
  if (keep && keep.refresh && keep.card && keep.card.isConnected && keep.refresh(hostIn)) return keep.card;
  // A new card: the last one leaves the page first, so its drawing can move
  // into this one (drawStageSvg patches only a drawing no longer on screen).
  if (keep) {
    if (keep.drop) keep.drop();               // its ⋯ list, if open, closed: its window listeners go with it
    if (keep.card && keep.card.parentNode) keep.card.parentNode.removeChild(keep.card);
    keep.card = null; keep.refresh = null; keep.drop = null;
  }
  // The tier decides what is drawn, whatever the host asked for. One place,
  // for both hosts — see lightsHostForTier.
  let host = lightsHostForTier(hostIn);
  const { el, view } = host;
  const floors = host.floors || [];
  // lv-atlascard: this card (the map and its bars) keeps its night colours in
  // the Day theme, whatever its size (day_theme.js OFF_MAP).
  const mapCard = el("div", { class: "card lv-mapcard lv-atlascard" });
  // Layout v2 — see layoutTierFor's note. DISPLAY is the sidebar panel's
  // variant: that screen IS the house map, so nothing sits beside it but a
  // slim icon rail, and every bar below opens OVER the map as a drawer.
  const V2 = !!host.layoutV2;
  const DISPLAY = V2 && !!host.displayMode;
  if (V2) mapCard.classList.add("lv-v2");
  if (DISPLAY) mapCard.classList.add("lv-display");
  // Wall mode (the sidebar Atlas on ?kiosk=1): the card is the whole screen
  // and the drawing fits it both ways, in CSS only (styles.css .lv-wall).
  const WALL = DISPLAY && !!host.wall;
  if (WALL) mapCard.classList.add("lv-wall");
  // The regrouped arrangement (views/atlas_homes.js; host.layoutHomes, lights_panel.js): the display layout's map with
  // the five homes (Layers, Scenes, Announce, This screen, the map's edge) in place of its rail and drawers. Never set,
  // nothing below that reads HOMES runs: the rail and classic layouts are drawn as they always were. Asked for, it is
  // drawn once its file is in; until then (and if it never comes) this card has the rail layout's controls, which need
  // nothing more (homesModule): the card the first render after the file builds anew (sigOf) has the arrangement.
  const HOMES_ASKED = DISPLAY && !!host.layoutHomes;
  const HOMES = HOMES_ASKED && !!_HOMES;
  // What the arrangement's edge column covers of the stage's right ({r, w, h} px, measured by it: atlas_homes.js free),
  // or null: the flat map's fits (the drawing's frame, Puzzle pieces, Edgecut, a wall's frame) take it out of the area
  // they fill, as the stage's own box leaves the rail out (review C-1). Plain numbers on the view: a card drawn anew
  // fits at once to what the last one measured.
  const homesFree = () => (HOMES && view.homesFree && view.homesFree.r > 0 ? view.homesFree : null);

  // Alert pulse (host.alertPulse: Settings → Atlas → Atlas — Mapped Light Control, off by
  // default; safetyAlerts above). Off, nothing here is read or drawn. On, a
  // flagged opening's room rings amber (rebuildISO's alertOpenings) and a
  // wall screen names the worst alert across its top until it clears. Rain
  // is the Atlas's own weather decision, as the rain over the map has it.
  let { alerts, openings: alertOpenings } = _cardAlerts(host);
  // What the wall's alert bar says (a kept card is one that says the same).
  const alertKeyOf = (a) => (WALL && a && a.length ? [a[0].kind, alertBannerText(a)] : null);
  if (alerts && WALL && alerts.length) {
    const top = alerts[0].kind;
    mapCard.appendChild(el("div", { class: "lv-alertbar" + (top === "rain_open" || top === "left_open" ? " lv-alertbar-open" : ""),
      role: "alert", "data-alert": top }, alertBannerText(alerts)));
  }

  // Vacation Mode banner — pinned dead-center of the screen, on both Atlas
  // surfaces (this shared card) and nowhere else (2026-09-21: "I
  // wanted the banner to show in the two atlas screens, and pinned dead
  // center until it is turned off"). Built fresh into the DOM only while
  // on, rather than toggled with a CSS class — panel.js's old top-bar
  // version used a bare `.hidden{display:none}` that a same-specificity
  // `.vacation-banner{display:flex}` declared later in the stylesheet
  // always beat, so the banner never actually hid or showed correctly.
  // Independent of V2/DISPLAY: it must show on the classic layout too.
  if (host.vacationModeEnabled) mapCard.appendChild(_vacBanner(host));
  if (_vacOptsOpen && host.onVacationOptions) mapCard.appendChild(_vacOptionsBox(host));
  const fold = (name, title) => {
    const d = document.createElement("details");
    d.className = "lv-fold";
    if (_foldOpen(name)) d.open = true;
    const sum = document.createElement("summary");
    sum.textContent = title;
    d.appendChild(sum);
    const body = el("div", { class: "lv-fold-body" });
    d.appendChild(body);
    d.addEventListener("toggle", () => _foldSave(name, !!d.open));
    return { d, body };
  };
  const drawers = {};
  const mount = (node, name) => {
    if (HOMES) return;                        // the regrouped arrangement hosts these parts in its own homes
    if (!DISPLAY) { mapCard.appendChild(node); return; }
    if (!drawers[name]) {
      drawers[name] = el("div", { class: "lv-drawer" + (view.drawer === name ? " open" : "") });
      mapCard.appendChild(drawers[name]);
    }
    drawers[name].appendChild(node);
  };

  // A wall that asks for it (?arrange=1) arranges its floors for ITS shape, every time it draws (atlas_fit.js). Every
  // other wall stacks them as saved (Spacing and L/R under Layout & view), one on top of the other.
  if (WALL) _fitWall(host, view, floors);
  // Floors come from the FABRIC (which floors actually contain rooms/lights),
  // never from which photos happen to be uploaded. A floor with no plan image
  // is still a floor; a plan image is not a floor.
  // Puzzle pieces (⋯ list, per screen, off unless ticked; the owner, 2026-12-07): the whole house as pieces the shape of
  // their floors, turned and fitted together to fill the stage (atlas_fit.puzzleLayout). A display screen's, never the
  // builder's; the whole house only (a floor chosen alone fills the screen already). Worked out for the stage as it
  // is measured at each drawing (the window's size before the card is in the page), so the frame is drawn again with it.
  // Read at each drawing (rebuildISO), once everything below is defined.
  const puzzleOn = () => DISPLAY && flatShow("puzzle") === true;
  const puzzleView = (stage = null) => {
    let fit = null;
    if (puzzleOn() && (view.focusIdx || 0) === 0) {
      const r = stage && stage.isConnected ? stage.getBoundingClientRect() : null;
      const st = r && r.width > 0 && r.height > 0 ? [r.width, Math.min(r.height, window.innerHeight || r.height)]
        : (typeof host.wallStage === "function" ? host.wallStage() : [window.innerWidth || 0, window.innerHeight || 0]);
      // The regrouped arrangement's edge column: the pieces fill what it leaves (the drawing keeps its room: padRight).
      if (homesFree()) st[0] = Math.max(0, st[0] - homesFree().r);
      // The round buttons standing over the map (the alarm's dial, the robot's): no piece is fitted under them. Asked
      // when the pieces are packed, a few seconds on, so a button that comes a moment after the map counts too.
      _puzzleStage = stage;
      const keepOut = () => {
        const on = _puzzleStage && _puzzleStage.isConnected ? _puzzleStage : stage;
        if (!on || !on.isConnected) return [];
        const s0 = on.getBoundingClientRect(), card = on.closest(".lv-mapcard") || on.parentNode;
        const els = card && card.querySelectorAll ? card.querySelectorAll('.lv-emerg-dial, [data-robot-atlas="open-card"]') : [];
        return [...els].map(e => e.getBoundingClientRect()).filter(q => q.width > 0 && q.height > 0)
          .map(q => [q.left - s0.left, q.top - s0.top, q.right - s0.left, q.bottom - s0.top]);
      };
      fit = _puzzleLayout(host, floors, st[0], st[1], () => { if (isoDiv.isConnected) rebuildISO(); }, keepOut);
    }
    const turn = 0, place = fit ? fit.place : null;
    const same = (view.turn || 0) === turn && JSON.stringify(view.place || null) === JSON.stringify(place);
    view.turn = turn; view.place = place; view.roomPlates = !!fit;
    return !same;
  };
  const frameOfView = () => fabricFrame(host.model, floors, view.floorGap, view.horizGap, view.turn || 0, view.place || null);
  const placeKey = () => `${view.floorGap}|${view.horizGap}|${view.turn || 0}|${JSON.stringify(view.place || null)}`;
  let _frame = frameOfView();                   // the view as the last card left it; each drawing works it out again
  const sortedLevels = _frame.levels;

  // Focus positions: All, each floor, each adjacent pair
  const isoPos = [null];
  for (let fi = 0; fi < sortedLevels.length; fi++) {
    isoPos.push(sortedLevels[fi]);
    if (fi < sortedLevels.length - 1) isoPos.push([sortedLevels[fi], sortedLevels[fi + 1]]);
  }
  const getFocusZ = (idx) => isoPos[Math.max(0, Math.min(idx, isoPos.length - 1))];
  const getFocusLbl = (idx) => {
    const pos = getFocusZ(idx);
    if (pos === null) return t("All floors");
    const zArr = Array.isArray(pos) ? pos : [pos];
    // The drawing's own level -> floor mapping (floorIdAtLevel): HA floors
    // usually have level null, and matching x.level named them "L0 / L1"
    // (live check 2026-09-24).
    return zArr.map(z => floorNameAtLevel(_frame, host.model, floors, z) || `L${z}`).join(" + ");
  };
  // No floors yet (the first card is drawn before the model is read): nothing to
  // check a saved floor against, and it has to last until there is. A floor no
  // longer there (past the end of the list) means All.
  if (sortedLevels.length && isoPos[view.focusIdx] === undefined) view.focusIdx = 0;
  // Mapping → Atlas asked for on one floor (the Plans tool's fixture symbol with no placed light), once.
  if (sortedLevels.length && typeof host.takeAtlasFloor === "function") {
    const askedFloor = host.takeAtlasFloor(), i = askedFloor ? isoPos.findIndex(p => p === _frame.levelOf(String(askedFloor))) : -1;
    if (i >= 0) view.focusIdx = i;
  }
  // A wall that cycles through its floors (lights_panel.js _wallCycle):
  // All and each floor on its own, not the pairs between them.
  if (host.wall) view.wallStops = isoPos.map((p, i) => (Array.isArray(p) ? -1 : i)).filter(i => i >= 0);

  // The container is always the full width of the panel. Zoom scales the
  // DRAWING inside it and scrolls — resizing this box instead just slid the
  // map from side to side, because the SVG was pinned to its natural size.
  const isoDiv = document.createElement("div");
  isoDiv.className = "lv-stage";
  // For screen readers: the map is a figure (with people or tags shown,
  // atlas_aboard.js names who is in which room as its description).
  isoDiv.setAttribute("role", "figure");
  isoDiv.setAttribute("aria-label", t("House map"));
  // A device type picked in ☰ dims every other kind and stops their taps (iso_lights.js): its word, for the sign on the
  // map and for what a tap on a dimmed device says (wireUseSurface), as Live Aboard says it (live_aboard.js dimmedNote).
  const classOn = host.onClassFilter && host.classFilter && host.classFilter !== "all" ? String(host.classFilter) : null;
  const classWord = classOn ? (LIGHT_CLASS_WORDS[classOn] ? LIGHT_CLASS_WORDS[classOn]() : classOn) : null;
  isoDiv._psDimmedWord = () => classWord;
  isoDiv._psCount = typeof host.count === "function" ? host.count : null;
  // Pan position, mirrored into view (the same persistent object zoom
  // already lives on) so it survives a full rebuild of this card, not just
  // an in-place rebuildISO() — the whole card (this isoDiv included) is
  // recreated FRESH on every poll-triggered re-render, and a fresh div
  // starts at scrollLeft/scrollTop 0 regardless of where the user had
  // panned to (2026-09-17 finding: this raced against a pinch-zoom just
  // finishing — the touch-action fix stopped the browser's own pinch from
  // fighting the app's, but a poll landing right after a real pinch could
  // still rebuild the card and silently reset the pan a second later,
  // reading as the exact same "placement auto-corrects" symptom through a
  // completely different mechanism). Restored once below, after the
  // initial rebuildISO() gives the stage something to scroll.
  isoDiv.addEventListener("scroll", () => {
    view.scrollLeft = isoDiv.scrollLeft;
    view.scrollTop = isoDiv.scrollTop;
  });

  // Outdoor weather (docs/IDEA_ATLAS_WEATHER.md): rain or snow outside the
  // floor plates, as an overlay laid over the SVG — never inside it, so the
  // drawing is byte-for-byte what it was. host.weather is the host's
  // {slot, settings (the settings payload), states, entities, telemetry}; no
  // host.weather (settings not in yet), no overlay. Both editions get it; a
  // paid tier animates it, the free map shows it still — the same licence
  // line as placement.
  const wxSlot = WX && host.weather && host.weather.settings ? WX.atlasWeatherSlot(host.weather.slot) : null;
  let wxOutdoorZ = null, wxOffsets = null, wxOffsetsKey = null;
  if (wxSlot) {
    try { wxOutdoorZ = WX.outdoorPlateLevels(_frame, isOutdoorFloorId); } catch (_) { wxOutdoorZ = null; }
  }
  // Showcase's West Coast Forest (see _forestLoad): its trees go first in the
  // stage, behind the drawing, which leaves out its ground for them. Any other
  // theme, or a tier without Showcase: none of this runs, and a forest shown
  // before lets go of its picture. The rain is laid over both, as ever.
  const forestKey = (host.weather && host.weather.slot) || (host.screen && host.screen.slot) || "atlas";
  const forestOn = () => !!host.showcase && host.showcaseTheme === FOREST_THEME;
  const forestSlot = () => (_FOREST && forestOn() ? _FOREST.atlasForestSlot(forestKey) : null);
  let forestGapKey = null, forestGeo = null;
  const mountForest = (svgStr) => {
    if (!forestOn()) { _forestRedraw.delete(forestKey); if (_FOREST) _FOREST.atlasForestSlot(forestKey).release(); return; }
    _forestRedraw.set(forestKey, () => rebuildISO());
    _forestLoad();
    const slot = forestSlot();
    if (!slot) return;
    // The same plates and stacks the rain's mask is made from.
    const gapKey = placeKey();
    if (gapKey !== forestGapKey) {
      forestGapKey = gapKey;
      try { forestGeo = WX ? { outdoorZ: WX.outdoorPlateLevels(_frame, isOutdoorFloorId), offsets: WX.plateOffsets(frameOfView()) } : null; }
      catch (_) { forestGeo = null; }
    }
    slot.attach(isoDiv, { svg: svgStr, model: host.model, outdoorZ: forestGeo && forestGeo.outdoorZ, plateOffsets: forestGeo && forestGeo.offsets });
  };
  const mountWeather = (svgStr) => {
    if (!wxSlot) return;
    // The plates move with the Spacing and L/R sliders (and Reset view),
    // which rebuild the drawing without rebuilding this card, so the offsets
    // are taken from the gaps the drawing was just made with.
    const gapKey = placeKey();
    if (gapKey !== wxOffsetsKey) {
      wxOffsetsKey = gapKey;
      try { wxOffsets = WX.plateOffsets(frameOfView()); } catch (_) { wxOffsets = null; }
    }
    try {
      const w = host.weather;
      const theme = host.showcase ? (SHOWCASE_THEMES[host.showcaseTheme] || SHOWCASE_THEMES.classic) : SHOWCASE_THEMES.classic;
      wxSlot.attach(isoDiv, { settings: WX.weatherSettingsFrom(w.settings), states: w.states, entities: w.entities, svg: svgStr,
        animate: lightingUnlocked(host.tier), colour: WX.weatherColourOf(theme), outdoorZ: wxOutdoorZ, plateOffsets: wxOffsets,
        zoom: view.zoom || 1, centred: V2, telemetry: w.telemetry });
    } catch (_) { /* attach counts its own failures; the map never sees one */ }
  };

  // The 3D house (see _laLoad above). host.house3d is the host's {slot,
  // settings (the settings payload), telemetry, states, config}; nothing
  // below draws or loads anything unless settings.atlas_3d_enabled is on and
  // the tier is Pro (PadSpan Pro or Bright Pro — 2026-09-30). Below Pro
  // it is exactly off; the stored setting is left alone, so a renewed key
  // brings it back as it was.
  let h3 = _cardH3(host);
  // Switched off since it was on (this page load): its GL context goes back,
  // and a 3D view still loading never mounts on a card from before.
  if (!h3 && host.house3d && host.house3d.slot) {
    _laWaiting.delete(host.house3d.slot); _la3dPickers.delete(host.house3d.slot);
    if (_LA) _LA.releaseLiveAboardSlot(host.house3d.slot);
  }
  const la3dPaints = [];
  let la3dCloseDrawer = null;
  let flatMenu = null;              // the flat Map's ⋯ list once wired (an open one keeps this card: refresh, keep.drop)
  let homes = null;                 // the regrouped arrangement once mounted (views/atlas_homes.js; HOMES only)
  let keepHomes = null;             // ...and its paint from the newest host (a kept card's refresh)

  // ── The scene row (scene_row.js) ─────────────────────────────────────────
  // host.scenes is the sidebar's {slot, states, entities, admin, kiosk,
  // callService, setMany, openHa, toast, rerender, telemetry}: Home
  // Assistant's scenes and the one-floor Whole house presets (PadSpan Pro's
  // and the Vacation Mode & presets add-on's, as the bar is), each a small map
  // under the flat map and in Live Aboard.
  // A tap runs it or turns its lights off through the host's own calls (the
  // map's: setMany, Home Assistant's services, applyWholeHouse).
  // openDrawer: the rail's drawers (the sidebar's layout); whFocus: the Whole house bar, a preset chosen.
  let openDrawer = null, whFocus = null;
  const scenesModel = (h) => {
    const sc = SCENES && h.scenes;
    if (!sc) return null;
    const states = sc.states || {}, lbe = h.lightsByEid || {};
    const isLight = (eid) => (lbe[eid] ? inWholeHousePresets(lbe[eid]) : /^(light|fan)\./.test(eid));
    const isOn = (eid) => {
      const st = states[eid];
      if (!st || st.state === "unavailable" || st.state === "unknown") return null;
      return effectiveState(eid, st.state).state === "on";
    };
    const floorOf = (eid) => { const f = lightFloorId(lbe[eid] || { entity_id: eid }, h.model); return f ? SCENES.canonFloor(f, floors) : null; };
    const presets = hostAddon(h, "vacation") && typeof h.onWholeHouseApply === "function" ? h.wholeHousePresets || [] : [];
    const admin = sc.admin === true, kiosk = sc.kiosk === true;
    return { tiles: SCENES.sceneTiles({ states, entities: sc.entities, model: h.model, floors, presets, isLight, isOn, floorOf }),
             admin, kiosk, editPresets: !!whFocus, count: sceneCount,
             act: (t) => sceneAct(t), edit: (t, row) => sceneEdit(t, row),
             add: admin && !kiosk ? (from) => sceneNew(from) : null };
  };
  let scenesMemo = null;
  const scenesNow = () => (scenesMemo && scenesMemo.h === host ? scenesMemo.m : (scenesMemo = { h: host, m: scenesModel(host) }).m);
  // Counted only while the host's opt-in report is on (its telemetry); the row shown once a page load.
  const sceneCount = (name, once) => {
    const sc = host.scenes;
    if (!sc || typeof sc.telemetry !== "function" || (once && _sceneCounted.has(name))) return;
    if (once) _sceneCounted.add(name);
    try { sc.telemetry(name); } catch (_) { /* the report is never the error */ }
  };
  const sceneHa = (path) => { const sc = host.scenes; return sc && typeof sc.openHa === "function" ? sc.openHa(path) : SCENES.openHaPage(path); };
  const sceneToast = (m, err) => { const sc = host.scenes; if (sc && typeof sc.toast === "function") sc.toast(m, err); };
  // "Toggles, on if mixed, then off" (2026-11-05).
  const sceneAct = (tile) => {
    const sc = host.scenes;
    if (!sc || !tile) return;
    const off = SCENES.tapOf(tile.state) === "off", kind = tile.kind === "preset" ? "preset" : "scene";
    sceneCount(`house3d_show:scene_${off ? "off" : "run"}:${kind}`);
    const later = () => { if (typeof sc.rerender === "function") setTimeout(() => sc.rerender(), 900); };
    if (off) { Promise.resolve(sc.setMany(tile.offEids, false)).catch(() => sceneToast(t("Couldn't turn {name} off", { name: tile.name }), true)); return; }
    if (tile.kind === "preset") {
      Promise.resolve(typeof host.onWholeHouseApply === "function" ? host.onWholeHouseApply(tile.applyPreset || tile.preset) : null)
        .then((r) => { if (r && ((r.problems || []).length || r.skipped || r.failed)) sceneToast(`${tile.name}: ${wholeHouseText(r)}`); later(); })
        .catch(() => sceneToast(t("Couldn't run {name}", { name: tile.name }), true));
      return;
    }
    Promise.resolve(sc.callService("scene", "turn_on", { entity_id: tile.eid })).then(later).catch(() => sceneToast(t("Couldn't run {name}", { name: tile.name }), true));
  };
  const sceneNew = (from) => {
    const sc = host.scenes;
    if (!sc || sc.admin !== true || sc.kiosk === true) return;
    sceneCount(`house3d_show:scene_new:${from === "show" ? "show" : "row"}`);
    sceneHa(SCENES.NEW_SCENE_PATH);
  };
  // ✎: a scene in Home Assistant's editor (an administrator's, never on a
  // wall), one not made there says so first; a preset on this page's bar.
  const sceneEdit = (tile, row) => {
    const sc = host.scenes;
    if (!sc || !tile) return;
    if (tile.kind === "preset") {
      sceneCount("house3d_show:scene_edit:preset");
      if (openDrawer) openDrawer("presets");
      if (whFocus) whFocus(tile.name);
      return;
    }
    if (sc.admin !== true || sc.kiosk === true) return;
    if (tile.id) { sceneCount("house3d_show:scene_edit:scene"); sceneHa(SCENES.sceneEditPath(tile.id)); return; }
    const say = t("{name} wasn't made in Home Assistant's scene editor (it comes from YAML or another integration), so it is changed where it was made.", { name: tile.name });
    const go = () => { sceneCount("house3d_show:scene_edit:yaml"); sceneHa(SCENES.SCENE_LIST_PATH); };
    if (row && typeof row.note === "function") row.note(say, t("Scene list ›"), go); else go();
  };
  // Under the flat map; hidden there too where this screen's ⋯ list hid it
  // in Live Aboard (its pref, show_<screen>).
  // On the sidebar (not a wall, whose card is the screen) it waits at the
  // screen's foot while the map runs on below it, clear of the rail and ⛶.
  const sceneRow = SCENES && host.scenes ? SCENES.createSceneRow({ doc: document, place: "atlas",
    pinRect: DISPLAY && !WALL ? () => {
      if (mapCard.classList.contains("lv-alone")) return null;
      const r = mapCard.getBoundingClientRect(), vh = window.innerHeight || r.bottom;
      return r.top > vh - 160 ? null : { left: r.left + (view.railHidden ? 8 : 52), right: r.right - 64, bottom: Math.min(vh, r.bottom) };
    } : null }) : null;
  // What this screen's ⋯ list (live_aboard_show.js) says of a line the flat map goes by, or undefined.
  // Its screen: Live Aboard's slot, else (Live Aboard off) the Atlas tab's own (host.screen).
  const showSlot = () => (h3 ? h3.slot : host.screen && host.screen.slot) || null;
  const flatShow = (key) => screenShowLine(showSlot(), key);
  // Edgecut (⋯ list, per screen): the rooms fill the screen, as far in as every button stays whole on it (edgecutFit).
  // A display screen's (the Atlas tab, the sidebar, a wall), never the builder's, which edits the whole house.
  const edgecutOn = () => DISPLAY && flatShow("edgecut") === true;
  // Room controls (⋯ list, per screen, off unless ticked; room_controls.js through host.roomControls, the Atlas tab's):
  // a speaker beside the name of a room whose player is on, and the room sheet's audio, shades and climate. The classic
  // layout has no ⋯ list: there the host's audioOn (Settings → Atlas → Audio, house-wide) says it.
  const roomControlsOn = () => !!host.roomControls && (DISPLAY ? flatShow("room_controls") === true : host.audioOn === true);
  // The ⋯ list's Audio line, offered where the host hands Audio: its Set up › opens the matching card over the map
  // (live_aboard_show.js goShow "audio_setup"), for an administrator (setup null for anyone else: no link).
  // Set up › never on a wall: nobody sets up from across the room (the owner's wall screens show what is set up). The
  // Audio line itself stays there, so a wall still ticks Audio for itself (null here would take the line away).
  const audioSetup = () => (host.roomControls ? { setup: !host.wall && host.roomControls.canMatch() ? () => host.roomControls.openMatch() : null } : null);
  // Energy (energy_map.js through host.energy, handed only where the house has Energy on and the add-on): the ⋯ list's
  // Energy line, per screen, off unless ticked; the classic layout has no ⋯ list: there the host's energyOn (Settings →
  // Atlas → Energy, house-wide) says it.
  const energyOn = () => !!host.energy && (DISPLAY ? flatShow("energy") === true : host.energyOn === true);
  // Ripple's radio links (ripple_links.js through host.ripple, handed only where the house reads Ripple): the ⋯ list's
  // line, per screen, off unless ticked; the classic layout has no ⋯ list: there the host's rippleOn (Settings → Atlas →
  // Ripple's radio links). Drawn in the underlay, never pressed.
  const rippleOn = () => !!host.ripple && (DISPLAY ? flatShow("ripple_links") === true : host.rippleOn === true);
  const sceneFlatHidden = () => flatShow("scenes") === false;
  const scenesFlat = () => { sceneRow.hide(sceneFlatHidden()); return scenesNow(); };
  // The drawers' Find active, Zoom and Save / Reset view act on Live Aboard
  // while it shows (fn gets its slot); false while the flat map shows.
  // Still loading, the flat map is what shows: its own controls act on it.
  const la3dDo = (fn) => { if (!la3dOn()) return false; const s = la3dSlot(); if (!s) return false; fn(s); return true; };
  let la3dZoomLbl = null;
  const la3dSlot = () => (_LA && h3 ? _LA.liveAboardSlot(h3.slot) : null);
  // Why this screen cannot show 3D right now: the fallback kind (load: the code never arrived), or null.
  const la3dWhy = () => {
    const s = la3dSlot(), failed = s && s.failed;
    if (failed) _laRemember(failed);                  // no WebGL, too slow: kept (see _LA_FAILED)
    return (_laLoadFailed ? "load" : _laCannotHere() || failed) || null;
  };
  // The same, said plainly, and what happens next ("" when it can). The graphics-off line counted as shown, and a word
  // waiting sent (_laGfxCount).
  const la3dWhyNot = () => {
    const why = la3dWhy();
    _laGfxCount(why === "no_webgl" && _laDrawn() ? "shown" : null, h3 && h3.telemetry);
    if (!why) return "";
    const kind = _LA_WHY[why] ? why : "error", wall = _laWall(h3), slot = h3 ? h3.slot : "";
    return `${_LA_WHY[kind](wall && _laNextTry(kind, slot, wall) === null)} ${_laNextWords(kind, slot, wall)}`;
  };
  // The 3D house's basics on the free rung (editions.js house3dTier): no longer called experimental.
  const la3dBasics = () => !!h3 && house3dTier(h3.settings) === "free";
  // Mapping → Furnish (P2) is the 3D view, whatever this screen last picked.
  const la3dWant = () => !!h3 && (h3.furnish === true || _la3dPicked(h3.slot));
  const la3dOn = () => la3dWant() && !la3dWhyNot();
  // The robot vacuum's card (robovac_atlas.js through host.robotCard, handed only where the house has Robot Vacuum
  // Import on and the Robot vacuum add-on): at the map's lower right, flat and in 3D, on a display screen (the Atlas
  // tab, the sidebar, a wall) whose ⋯ list has "Robot vacuum" ticked; per screen, off unless ticked there (the owner,
  // 2026-11-30: "Too cluttery to have that full card showing all the time"). The classic
  // layout has no ⋯ list, and Mapping's builder is not a display screen: neither shows it.
  const robotOn = () => !!host.robotCard && DISPLAY && flatShow("robot_vacuum") === true;
  // Its round button to the robot's full card (the owner, 2026-11-30), on every display screen of a house with the robot,
  // walls included, whether "Robot vacuum" is ticked or not, until the screen's own ⋯ line "Robot vacuum button" is
  // unticked; the card says whose it is (an administrator's).
  const robotButtonOn = () => !!host.robotCard && DISPLAY && flatShow("robot_button") !== false;
  // Where it sits, so it is on the map that shows: in 3D, in the 3D view's own element (laid over the whole panel
  // when the bars are aside, the card with it); on the flat map, at the stage's foot in the anchor ⛶ sits in (laid over
  // the panel with the stage when the map is alone, atlas_screen.js); else in this card.
  const robotHome = () => {
    const s = la3dOn() ? la3dSlot() : null;
    if (s && s.element) return s.element;
    return scr && scr.anchor ? scr.anchor : mapCard;
  };
  const robotFull = () => (!la3dOn() && scr && scr.anchor && scr.anchor.querySelector ? scr.anchor.querySelector(".lv-alone-full") : null);
  // What a card in a lower corner keeps clear of: Live Aboard's bar in 3D; on the flat map a wall's scene row, laid
  // across the map's bottom, and on the right ⛶ below it. Read each time the card is drawn: none of it is laid out as
  // this card is built.
  const cornerFoot = (right) => {
    // The regrouped arrangement's rows laid over the map's foot (a phone in full screen: atlas_homes.js rows): above them.
    const rows = HOMES && view.homesRows > 0 ? view.homesRows + 12 : 0;
    if (la3dOn()) return Math.max(64, rows);
    const row = WALL && sceneRow && sceneRow.el && sceneRow.el.parentNode === mapCard ? Number(sceneRow.el.offsetHeight) || 0 : 0;
    // Clear of ⛶ by 12 px, at ⛶'s own height (32 with a mouse, 44 where the screen is touched: they touched at 0 px).
    const full = right ? robotFull() : null;
    return Math.max(full ? (Number(full.offsetHeight) || 32) + 12 : 0, row, rows);
  };
  const robotFoot = () => cornerFoot(true);
  // The stage's foot below the screen (a tall house at 100 %): ⛶ waits at the panel's bottom right, and the card above it.
  const robotPin = () => { const f = robotFull(); return !!(f && f.classList && f.classList.contains("lv-alone-pin")); };
  // The card mounted or dropped as it is now: as the map card is built, on each poll's refresh of a kept card, when
  // the look flips and when its ⋯ line is ticked. node() hands the same element every time (null: not shown here).
  let robotEl = null;
  const robotMount = () => {
    const rc = host.robotCard ? host.robotCard.node({ on: robotOn(), button: robotButtonOn(), wall: !!host.wall, look: la3dOn() ? "3d" : "flat",
      ask: confirmAsk, foot: robotFoot, pin: robotPin }) : null;
    if (robotEl && robotEl !== rc && robotEl.parentNode) robotEl.parentNode.removeChild(robotEl);
    if (rc) { const home = robotHome(); if (rc.parentNode !== home) home.appendChild(rc); }
    robotEl = rc;
    pinWatch();
  };
  // A lower corner's card follows ⛶ as it pins to the panel's corner and back (the robot's and the visitors'): one
  // watch per ⛶ button, which places the newest map card's cards.
  const pinWatch = () => {
    const f = robotEl || visitorsEl ? robotFull() : null;
    if (f && typeof MutationObserver !== "undefined") {
      let w = _robotPinWatch.get(f);
      if (!w) {
        w = { mount: null };
        new MutationObserver(() => { try { if (w.mount) w.mount(); } catch (_) { /* the next poll places it */ } })
          .observe(f, { attributes: true, attributeFilter: ["class"] });
        _robotPinWatch.set(f, w);
      }
      w.mount = cornersMount;
    }
  };
  // The visitors in the house now (atlas_visitors.js through host.visitorsCard, handed only where the house has Guests
  // on: the owner, 2026-12-13): at the map's lower left, flat and in 3D, on a display screen (the Atlas tab, the
  // sidebar, a wall), whether Show people is on or not; the card draws nothing while no one is visiting. Where the
  // robot's card sits, on the other side.
  // The map's rail (☰ ★ ⚙ …) lies over the left edge of where the card sits: it starts past the rail, in px. Only a
  // rail that is a column down that side reaching the card's foot counts: on a phone it is a row across the top.
  const railClear = () => {
    const r = mapCard.querySelector ? mapCard.querySelector(".lv-rail") : null, home = robotHome();
    if (!r || !home || typeof r.getBoundingClientRect !== "function" || typeof home.getBoundingClientRect !== "function") return 0;
    const a = r.getBoundingClientRect(), b = home.getBoundingClientRect();
    const column = a.width > 0 && a.height > a.width && a.bottom >= b.bottom - 80;
    return column && a.right > b.left ? Math.round(a.right - b.left) : 0;
  };
  let visitorsEl = null;
  const visitorsMount = () => {
    const vc = host.visitorsCard ? host.visitorsCard.node({ on: DISPLAY, wall: !!host.wall, foot: () => cornerFoot(false), pin: robotPin,
      left: railClear }) : null;
    // The Visitors line (the regrouped arrangement's This screen) unticked on this screen: not placed (the card itself is as
    // ever). One key for the display layouts: the rail layout reads it too (review Choice 8), so a choice made there shows
    // here; a screen that never set it shows the card, as ever.
    const shown = DISPLAY && flatShow("visitors") === false ? null : vc;
    if (visitorsEl && visitorsEl !== shown && visitorsEl.parentNode) visitorsEl.parentNode.removeChild(visitorsEl);
    if (shown) { const home = robotHome(); if (shown.parentNode !== home) home.appendChild(shown); }
    visitorsEl = shown;
    pinWatch();
    // A map card mounted before it is on the page measures no rail yet: placed again once it is there.
    if (shown && mapCard.isConnected === false && typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => { if (mapCard.isConnected && visitorsEl === shown) visitorsMount(); });
    }
  };
  // Both lower corners, wherever the map is built, drawn again or flipped between flat and 3D.
  const cornersMount = () => { robotMount(); visitorsMount(); };
  la3dPaints.push(cornersMount);
  // What Live Aboard is handed (its attach): the 3D view's own data, and what the flat map's Layers asks it of a line
  // before 3D has shown here (live_aboard.js readyFor). The floor chips choose the top floor; the floors above it hide.
  const la3dData = () => {
    const focus = getFocusZ(view.focusIdx);
    const z = Array.isArray(focus) ? focus[focus.length - 1] : focus;
    return { model: host.model, floors, lightsByEid: host.lightsByEid || {},
          hidden: host.hiddenEidsMap || host.hiddenEids,
          // The Atlas shapes the person set: what a light is drawn as follows them.
          shapeOverrides: h3.settings.light_shapes || null,
          topFloorIds: z === null || z === undefined ? null : floorIdsOnSlab(_frame, host.model, floors, z),
          quality: h3.settings.atlas_3d_quality, lighter: _laLighter(), telemetry: h3.telemetry,
          // The sun (sun.sun, else hass.config) and true north (the GPS
          // Bridge's bearing), from what the host already holds.
          states: h3.states, config: h3.config, bearing: h3.settings.fabric_bearing_deg,
          // The director reads the states as they are now, between draws.
          liveStates: typeof h3.liveStates === "function" ? h3.liveStates : null,
          saveNorth: typeof h3.saveNorth === "function" ? h3.saveNorth : null,
          // Taps and holds act through the host's own use api (the flat
          // map's), and motion reads quiet after a restart as it does here.
          useApi: typeof h3.useApi === "function" ? h3.useApi : null,
          // Its menus' presses, counted by what they change (live_aboard.js ctl; the Atlas page's house3d.ctl).
          ctl: typeof h3.ctl === "function" ? h3.ctl : null,
          haStartedMs: Date.parse(host.model && host.model.ha_started_at) || 0,
          // The 3D file (house3d_get), read through the host; edit (its
          // Save, house3d_edit) only where the host lets lights be placed.
          load: typeof h3.load === "function" ? h3.load : null,
          edit: typeof h3.edit === "function" ? h3.edit : null,
          // Open edges from before get the railing they showed as their own
          // word, after a Save (live_aboard.js stampEdgeRails).
          barrierRail: typeof h3.barrierRail === "function" ? h3.barrierRail : null,
          // The setup wizard's way in (aboard_wizard.js): a tool to open Edit at, taken once.
          openTool: h3.openTool && typeof h3.openTool.take === "function" ? h3.openTool : null,
          // Its heights go on the placement records (fabric_light_height_set),
          // given with edit, on the same gate as placing a light.
          heights: typeof h3.heights === "function" ? h3.heights : null,
          // The placement records as saved (Mapping draws its unsaved ones over them).
          records: typeof h3.records === "function" ? h3.records : null,
          // Rain and snow, and the Showcase look (P8): the flat map's own
          // weather inputs with Live Aboard's Rain and snow switch, and the
          // Showcase theme this map shows. The view decides what they draw.
          weather: host.weather && host.weather.settings ? host.weather : null, weather3d: h3.settings.atlas_3d_weather,
          contrast3d: h3.settings.atlas_3d_contrast === true,
          showcase: { key: host.showcase ? (host.showcaseTheme || "classic") : "classic",
                      theme: (host.showcase && SHOWCASE_THEMES[host.showcaseTheme]) || SHOWCASE_THEMES.classic },
          // Live Aboard's look (atlas_3d_look): the same as this map unless
          // "own" or "studio" is chosen, and what this map wears: Showcase on
          // or off, and the theme it reads its colours from (buildIsoSVG's own THEME).
          look3d: h3.settings.atlas_3d_look === "own" || h3.settings.atlas_3d_look === "studio" ? h3.settings.atlas_3d_look : "atlas",
          atlasLook: { on: !!host.showcase, key: host.showcaseTheme || "classic",
                       theme: SHOWCASE_THEMES[host.showcaseTheme] || SHOWCASE_THEMES.classic },
          // Views ▾ → Look (live_aboard_looks.js): the Showcase themes a screen may pick, only for a
          // tier that has Showcase (lightingUnlocked, as the flat map's own Showcase); else none.
          showcaseThemes: lightingUnlocked(host.tier) ? SHOWCASE_THEMES : null,
          // Mapping → Furnish (P2): the Furnish tool open, what its flows and
          // "This is a device…" need of the host, and the floor chips a piece
          // moved up or down a floor takes along.
          furnish: h3.furnish === true ? { callWS: typeof h3.callWS === "function" ? h3.callWS : null,
            toast: typeof h3.toast === "function" ? h3.toast : null, settings: h3.settings, entities: h3.entities || null, twins: TW,
            robotBuild: h3.robotBuild || null } : null,
          // Add data via plans (experimental, 2026-11): the Plans tool in Edit, only with Settings → AI's
          // master switch on, an AI Task chosen, where Edit itself is offered, never on Sample mode's house, and
          // only for an administrator (every plan_ai_ command is one's).
          plans: h3.settings.ai_plans_enabled === true && h3.sample !== true && h3.admin !== false && String(h3.settings.atlas_3d_ai_task_entity || "").startsWith("ai_task.")
            && typeof h3.callWS === "function" && typeof h3.edit === "function" ? { callWS: h3.callWS, settings: h3.settings, telemetry: h3.telemetry || null,
              // The flat Atlas is where a pin is dropped: leave Edit (asking first if something is unsaved), then Map on that room.
              openAtlasRoom: typeof h3.openAtlasRoom !== "function" ? null : (fid, room) => {
                const go = () => { _la3dPick(h3.slot, false); h3.openAtlasRoom(fid, room); };
                const s = la3dSlot();
                if (!(s && s.holdLeave && s.holdLeave(go))) go();
              },
              // Where the tool stops, its next actions (maps.js plansGo): Measure a plan, the rooms helper, Settings → AI,
              // each leaving Edit first (asking if something is unsaved). None on a wall screen.
              go: !h3.plansGo ? null : (() => {
                const G = h3.plansGo, leave = (f) => (...a) => { const run = () => f(...a); const s = la3dSlot(); if (!(s && s.holdLeave && s.holdLeave(run))) run(); };
                return { measure: leave(G.measure), helperOffered: G.helperOffered, helperWords: G.helperWords, helper: leave(G.helper), settings: leave(G.settings) };
              })() } : null,
          setTopFloor: (fid) => la3dTopFloor(fid),
          // The view's floor stepper (▲ Main ▼ · All): the floor chips'
          // choice, a floor at a time, lowest first; and, on the sidebar,
          // the map alone when zoomed in and full screen (h3.mapOnly).
          floorSteps: sortedLevels.length > 1 ? {
            names: sortedLevels.map(lv => floorNameAtLevel(_frame, host.model, floors, lv) || `L${lv}`),
            zs: sortedLevels.map(lv => String(lv)),
            at: z === null || z === undefined ? sortedLevels.length - 1 : Math.max(0, sortedLevels.indexOf(z)),
            all: z === null || z === undefined,
            // Each floor's activity, the floor chips' own numbers: lights
            // and fans on, and motion.
            counts: sortedLevels.map(lv => {
              const a = floorIdAtLevel(_frame, host.model, floors, lv)
                ? floorAggregate(Object.values(host.lightsByEid || {}), host.model, floorIdsOnSlab(_frame, host.model, floors, lv)) : null;
              return { on: a ? a.lightsOn + a.fansOn : 0, motion: a ? a.motionActive : 0 };
            }),
            go: (i) => la3dFocus(i < 0 ? 0 : isoPos.findIndex(q => q === sortedLevels[i])) } : null,
          mapOnly: h3.mapOnly === true,
          // The regrouped arrangement (views/atlas_homes.js): the map's edge and its homes stand for the view's bar,
          // ⋯ and Rooms ▾ (its scene row and compass stay); only ever passed while it shows.
          ...(HOMES ? { homes: true } : {}),
          experimental: !la3dBasics(),
          prefs: _laPrefs,
          // P5: furniture that is a device follows a renamed entity (the
          // registry the Atlas already reads), and the emergency lights are
          // outlined while the Atlas's test runs.
          entities: h3.entities || null, regIds: h3.regIds || null, emergency: h3.emergency || null,
          // P6: the people layer, only while Show people is on: the live
          // snapshot through the host (off, it is never read).
          people: h3.settings.atlas_3d_people === true && h3.people ? abReader(h3.people) : null,
          // Show tags & scanners: the same snapshot, the same reader (read once for both).
          tags: h3.settings.atlas_3d_tags === true && h3.people ? abReader(h3.people) : null,
          // A linked robot vacuum: the same reader, for the robot alone (the tracked layer's vacuumOf).
          robot: h3.settings.vacuum_import_enabled === true && hostVacuum(host) && h3.people ? abReader(h3.people) : null,
          // Trails (people_trails.js): Traceback's last half hour, read only
          // while people or tags show and that screen turned Trails on.
          trails: (h3.settings.atlas_3d_people === true || h3.settings.atlas_3d_tags === true) && h3.trails ? h3.trails : null,
          // ☰'s class chips, the leak sensors' 2-day latch, the codes (none
          // while "Hide device codes" is on), and ⚙'s zoom label to keep up.
          classFilter: host.classFilter || null, floodLatches: host.floodLatches || {},
          // A tap on what those chips dim says so, and can show everything again (live_aboard.js dimmedNote).
          onClassFilter: typeof host.onClassFilter === "function" ? host.onClassFilter : null,
          classLabel: (lightClasses().find(([c]) => c === host.classFilter) || [])[1] || null,
          codes: host.hideDeviceCodes ? null : { showcase: !!host.showcase },
          // The wall panel and its people (live_aboard_panel.js): the settings
          // read there (who carries what, the return to the home view), and
          // Show people / Show tags & scanners from inside the view (admins).
          settings3d: h3.settings, admin: h3.admin === true, saveSetting: typeof h3.saveSetting === "function" ? h3.saveSetting : null,
          // People in building for the people chip ({read(), everyMs}): the host's, where it has one.
          occupancy: h3.occupancy && typeof h3.occupancy.read === "function" ? h3.occupancy : null,
          // Tell a person (views/tell.js) on a person's card: the host's, only while the house has it on.
          tell: h3.tell || null,
          // The same Zigbee device twice (zigbee_twins.js, handed in: the 3D modules import nothing): Edit's
          // Follows and Furnish's "This is a device…" leave the duplicate copy out, and twinUse is the host's
          // "Use the Zigbee2MQTT one" (zigbee_twins.js useTwin).
          twins: TW,
          twinUse: TW && typeof h3.callWS === "function" ? (eid, twin) => TW.useTwin((type, data) => h3.callWS({ type, ...data }), eid, twin) : null,
          // The ⋯ list's links and "Set it up" (live_aboard_show.js LINK_WORDS):
          // the host's way to that part of Settings or Mapping, or none.
          goTo: typeof h3.goTo === "function" ? h3.goTo : null, kiosk: h3.kiosk === true,
          // The iPhone app's page (lights_panel.js _app): kiosk, and a phone in a hand, never a wall (live_aboard.js
          // wallScreen: its framing, kept view, Explode and figure card are a phone's there).
          app: h3.app === true,
          // A feature tip in the ⋯ list while it is open (views/tips.js menuTip): the host's, none on a wall.
          tip: typeof h3.tip === "function" && h3.kiosk !== true ? h3.tip : null,
          // The scene row on its bottom bar (scene_row.js): the same tiles and taps as under the flat map.
          scenes: scenesNow(),
          // Audio's line in this view's ⋯ list, and its Set up › (the matching card over the map), where the host hands Audio
          // on the display layout. The classic layout has one switch for it, Settings → Atlas → Audio: no line of its own here.
          audio: DISPLAY ? audioSetup() : null,
          // A room sheet's Shades and Thermostats lines in this view's ⋯ list, where the host offers them (host.roomLines).
          roomLines: DISPLAY ? (host.roomLines || []) : [],
          // The flat map's speakers at the rooms' names (room_controls.js looks: {room: "on" | "muted"}) while Audio is on
          // for this screen as the flat map has it (roomControlsOn: the ⋯ tick, or the classic layout's setting); else null.
          roomAudio: host.roomControls ? () => (roomControlsOn() ? host.roomControls.looks() : null) : null,
          onZoom: (pct) => { if (la3dZoomLbl && la3dOn()) la3dZoomLbl.textContent = `${pct}%`; },
          onTouch: () => { if (la3dCloseDrawer) la3dCloseDrawer(); } };
  };
  const mount3d = () => {
    if (!h3) return;
    if (la3dWant()) _laHeal(h3);
    else _laWorking.delete(h3.slot);           // Map picked: the 3D view is not running, nor lasting
    if (_LA) _laLostEarly(la3dSlot());
    if (!la3dWant() || _laCannotHere()) { const s = la3dSlot(); if (s) s.detach(); }
    else if (!_LA) _laLoad(h3.slot, mount3d, h3.telemetry);
    else {
      try {
        // The try this slot was made afresh for (_laHeal), handed once: the view counts how it went.
        la3dSlot().attach(isoDiv, { ...la3dData(), retry: _laRetryTake(h3.slot) });
      } catch (_) { /* attach counts its own failures; the flat map stays */ }
    }
    for (const paint of la3dPaints) paint();
  };
  // A piece moved up or down a floor (Furnish): its floor becomes the top one
  // showing, as its floor chip would make it, so you see where it went.
  const la3dTopFloor = (fid) => la3dFocus(isoPos.findIndex(p => p === _frame.levelOf(String(fid))));
  // The floor chips' choice, from the 3D view (its floor stepper, or a piece moved a floor).
  const la3dFocus = (idx) => {
    if (idx < 0 || idx === view.focusIdx) return;
    view.focusIdx = idx;
    resetFocusCtl(idx);
    for (const b of mapCard.querySelectorAll("button.lv-chipbtn.floor")) if (b._floorIdx !== undefined) b.classList.toggle("on", b._floorIdx === idx);
    rebuildISO();
  };
  const pick3d = (on) => {
    // Unsaved 3D edits: the view asks first, in the view, and carries on
    // through the newest card's switch once they are saved or discarded.
    if (!on) {
      const s = la3dSlot();
      if (s && s.holdLeave && s.holdLeave(() => (_la3dPickers.get(h3.slot) || pick3d)(false))) return;
    }
    _la3dPick(h3.slot, on);
    if (!on) {
      const s = la3dSlot();
      if (s) s.detach();
      // The flat map comes back where it was left.
      if (view.scrollLeft !== undefined) isoDiv.scrollLeft = view.scrollLeft;
      if (view.scrollTop !== undefined) isoDiv.scrollTop = view.scrollTop;
    }
    mount3d();
  };
  // Greyed, whatever stopped it: a tap tries once more now (_laTry, the way a try by itself goes too). What was kept
  // is forgotten, a screen's view that failed is made afresh, a download that failed is asked for again; failing
  // again, the reason is back.
  // The graphics-off line tapped and the graphics there again: counted (back_tap).
  const la3dRetry = () => {
    const why = la3dWhy();
    if (!why) return;
    const off = why === "no_webgl" && _laDrawn();
    _laTry([..._la3dPickers.keys()]);
    pick3d(true);
    if (off && !_laCannotHere()) _laGfxCount("back_tap", h3 && h3.telemetry);
  };
  if (h3) _la3dPickers.set(h3.slot, pick3d);

  // The sidebar as a screen (atlas_screen.js; host.screen is the sidebar
  // host's alone, never Mapping's): zoomed in past the whole house, the bars
  // step aside for the map alone; ⛶ takes the panel full screen; a
  // double-tap on a room's empty floor zooms to that room. Not while Live
  // Aboard shows (it has its own).
  const scr = SCREEN && host.screen && host.screen.slot
    ? SCREEN.flatScreen({ slot: host.screen.slot, card: mapCard, stage: isoDiv, zoom: view.zoom, shown: () => !h3 || !la3dOn(),
        count: () => _ctl(host, "screen:full") }) : null;
  if (scr) {
    if (h3) la3dPaints.push(() => scr.paint());
    // The point under a finger, in the drawing's own units.
    const drawn = (cx, cy) => {
      const svg = isoDiv.querySelector("svg"), m = svg && svg.getScreenCTM ? svg.getScreenCTM() : null;
      if (!m || !svg.createSVGPoint) return null;
      const p = svg.createSVGPoint(); p.x = cx; p.y = cy;
      const q = p.matrixTransform(m.inverse());
      return [q.x, q.y];
    };
    SCREEN.flatDoubleTap(isoDiv, {
      roomAt: (cx, cy) => {
        const fz = getFocusZ(view.focusIdx);
        return SCREEN.roomUnder(_frame, drawn(cx, cy), (z) => fz === null || (Array.isArray(fz) ? fz.includes(z) : fz === z), pointInPolygon);
      },
      go: (r) => {
        const svg = isoDiv.querySelector("svg"), vb = svg && svg.viewBox && svg.viewBox.baseVal;
        if (!vb || !vb.width) return;
        const box = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
        for (const p of r.pts) {
          const [x, y] = _frame.iso(p[0], p[1], r.z);
          box.x0 = Math.min(box.x0, x); box.y0 = Math.min(box.y0, y); box.x1 = Math.max(box.x1, x); box.y1 = Math.max(box.y1, y);
        }
        const t = SCREEN.roomZoom(box, vb.width, Math.max(1, isoDiv.clientWidth - 20), Math.max(1, Math.min(isoDiv.clientHeight, window.innerHeight || isoDiv.clientHeight) - 20));
        view.zoom = t.zoom;
        applyZoom(true);
        // Its middle in the middle of the stage, wherever the stage is now.
        const svg2 = isoDiv.querySelector("svg"), m = svg2 && svg2.getScreenCTM ? svg2.getScreenCTM() : null;
        if (!m) return;
        const p = svg2.createSVGPoint(); p.x = t.cx; p.y = t.cy;
        const at = p.matrixTransform(m), sr = isoDiv.getBoundingClientRect();
        const vh = Math.min(sr.height, (window.innerHeight || sr.height) - Math.max(0, sr.top));
        isoDiv.scrollLeft += at.x - (sr.left + sr.width / 2);
        isoDiv.scrollTop += at.y - (sr.top + vh / 2);
      },
    });
  }

  // What the flat sidebar Atlas takes from Live Aboard (atlas_aboard.js; the
  // sidebar only): with Show people / Show tags & scanners on (Pro, the
  // Settings box's own gate; Live Aboard need not be on), who and what is
  // where, through the very reader Live Aboard reads (one read serves both);
  // with Live Aboard on, the light kinds set there and, with Show furniture,
  // its furniture, doors and windows. None of it on: nothing is fetched.
  let abSet = host.house3d && host.house3d.settings ? host.house3d.settings : {};
  const abSlot = scr ? host.screen.slot : null;
  // A linked robot vacuum (Robot Vacuum Import on, 2026-11-24): the same read, for the robot alone, where this
  // install has the Robot vacuum add-on (hostVacuum: everyone's until it is on sale; the backend sends no robot
  // without it either); people and tags stay behind their own switches (atlas_aboard.js draws them only when on).
  const abPro = tierAtLeast(host.tier, "pro");
  const abLive = !!(scr && host.house3d && host.house3d.people
    && ((abPro && (abSet.atlas_3d_people === true || abSet.atlas_3d_tags === true))
        || (abSet.vacuum_import_enabled === true && hostVacuum(host))));
  const abFile = !!(scr && h3 && typeof h3.load === "function");
  const abReader = (pp) => (scr && SCREEN ? SCREEN.sharedReader(abSlot, pp) : pp);
  const abFurnKey = `padspan_lv_furniture_${abSlot}`;
  const abFurn = () => { try { return localStorage.getItem(abFurnKey) === "1"; } catch (_) { return false; } };
  // A scanned plan's furniture (the ⋯ list's "Furniture from scans") comes beside the 3D file, and is for every house:
  // read through the host's own loader whether or not Live Aboard is on, but ONLY once this screen has the line ticked
  // (off unless ticked: with nothing on, nothing is fetched, as ever).
  // Furniture from scans is Advanced map creation's (PadSpan Pro or the maps add-on; house3d_get hands its pieces only then),
  // and every house's, as it was, while that add-on is not on sale (editions.js addonGate, which reads the host's
  // addonsOnSale: without it every add-on reads as not on sale).
  const scanLoad = scr && host.house3d && addonGate({ tier: host.tier, addons_licensed: host.addons, addons_on_sale: host.addonsOnSale }, "maps")
    && typeof host.house3d.load === "function" ? host.house3d.load : null;
  const scanOn = () => !!scanLoad && flatShow("scan_furniture") === true;
  if (abLive || abFile) { _abRedraw.set(abSlot, () => rebuildISO()); _abLoad(); }
  else if (scr) { _abRedraw.delete(abSlot); if (_AB) _AB.liveLayer(abSlot).clear(); }
  if (scanOn() && !(abLive || abFile)) { _abRedraw.set(abSlot, () => rebuildISO()); _abLoad(); }
  let abData = null, abNames = null;
  const abDraw = (snapshot) => {
    if (!_AB || !abLive) return;
    const fz = getFocusZ(view.focusIdx);
    _AB.liveLayer(abSlot).draw(snapshot !== undefined ? null : {
      stage: isoDiv, frame: _frame, frameKey: placeKey(), model: host.model,
      states: host.house3d.states || {}, file: abData,
      // People and tags exactly behind their old gate (Pro); the robot's own read draws the robot only.
      people: abPro && abSet.atlas_3d_people === true, tags: abPro && abSet.atlas_3d_tags === true,
      // Hiding the device codes hides the A01-style chips, never a person's or a tag's name; the
      // scanners' squares, technical markers like the codes, go with them.
      scanners: !host.hideDeviceCodes,
      carries: abSet.atlas_3d_carries || null, names: abNames,
      // A wall's label scale (as the room names'): the tags' names as big (atlas_aboard.js clearNames).
      labelScale: WALL && host.wallLabel ? host.wallLabel() : 1,
      // Tell a person (views/tell.js) on a person's card: the host's, only while the house has it on.
      tell: host.house3d.tell || null,
      // A hold on the robot vacuum opens its card through this map's use api (atlas_aboard.js, robovac_card.js).
      useApi: typeof host.house3d.useApi === "function" ? host.house3d.useApi : null,
      focused: (z) => fz === null || (Array.isArray(fz) ? fz.includes(z) : fz === z), outdoor: isOutdoorFloorId,
      home: () => { const rn = isoDiv.getRootNode ? isoDiv.getRootNode() : null; return rn && rn.host ? rn : document.body; } }, snapshot);
  };
  if (abLive && _AB) mapCard.appendChild(_AB.liveCss());

  // Semantic zoom (use surface): the codes leave the drawing below 100% and
  // come back above it, so a zoom change across that line is a rebuild, not
  // just a CSS width. The builder always shows codes (host.codeChip unset).
  let codesShown = null;
  // ⚙'s zoom read-out (the middle of − 100% +): the zoom as it is now, whatever changed it (a pinch, the wheel, a
  // double tap, Edgecut, a wall's own frame); still the button that resets it. Set once it is built (below).
  let zoomLbl = null, placeAsked = false;
  const zoomPct = () => `${Math.round((view.zoom || 1) * 100)}%`;
  // A wall's own frame (wallCut, keepFrame, below): when a hand last touched the stage, and the pending keep.
  let cutAsked = false, handAt = 0, keepTimer = null;
  const applyZoom = (byHand = false) => {
    if (byHand) view.zoomByHand = (view.zoom || 1) !== 1;
    if (byHand && WALL) { handAt = Date.now(); keepFrame(); }   // a wall keeps its own frame (wallCut, below)
    if (zoomLbl && !(h3 && la3dOn())) zoomLbl.textContent = zoomPct();
    placeSoon();                                              // the map alone or back: the sign's free place again
    // By hand past the whole house: the map alone; back out (any way): the bars.
    if (scr && !HOMES) scr.zoomed(view.zoom, byHand);   // the regrouped arrangement keeps its controls on the map
    const svg = isoDiv.querySelector("svg");
    if (!svg) return;
    // Width, V2 or classic alike: a plain CSS percentage of the stage,
    // exactly like classic always did. V2 used to compute this as a pixel
    // value instead (isoDiv.clientWidth, needing real layout — unavailable
    // until this card was attached, and even then only measurable from a
    // ResizeObserver callback or a deferred timer), but that pixel value
    // was always going to equal "100% of the stage" in the end anyway once
    // the fit-to-height shrink was removed (see git history) — a plain
    // 100% already says exactly that, synchronously, on the very first
    // paint, with nothing to defer and nothing that can race the height
    // cap below. That JS/ResizeObserver path was the source of two live
    // bugs at once: a visible flash every poll rebuild (default size →
    // measured fit, a moment apart) and, whenever the ResizeObserver or
    // the deferred correction failed to run at all (this Atlas panel is
    // routinely a wall-kiosk tab that may not be the OS's focused window),
    // the map simply never getting fitted — reading as "not reaching side
    // to side."
    // On a wall, as wide as the stage or as tall as it, whichever comes
    // first (the stage is a size container: 100cqh is its height), so the
    // whole house is on the screen at 100%; zoomed in, it grows from there.
    // cqw, not %: the forest and the rain take this width into a height and
    // a margin, where % means the stage's height in one and its width in the
    // other (zoomed past 100%, the drawing slid off the screen).
    const vb = svg.viewBox && svg.viewBox.baseVal;
    const wallW = WALL && vb && vb.width && vb.height
      ? `min(${Math.round((view.zoom || 1) * 100)}cqw, calc(${(view.zoom || 1)} * 100cqh * ${(vb.width / vb.height).toFixed(5)}))` : null;
    svg.style.width = wallW || `${Math.round((view.zoom || 1) * 100)}%`;
    // 2026-09-22, after three straight rounds of this still being wrong
    // live (a visible flash, then not filling the width, then the whole
    // map shrinking further and "stupid short" — the owner: "you really need
    // to rethink what you are doing here"): V2 also used to CAP isoDiv's
    // height to whatever vertical space the toolbar/presets chrome above
    // it happened to leave, computed from a real layout measurement that
    // could only run once this card was attached — every attempt to make
    // that measurement land before the user could see the gap (a
    // ResizeObserver, a deferred timer, seeding a cached value) fixed one
    // symptom and produced another, because the real problem was the cap
    // itself: capping height at all means the map's SIZE depends on how
    // much chrome happens to sit above it, which is exactly what kept
    // making it smaller as more got added there. Classic never had this
    // problem because it never had this cap — height simply follows the
    // drawing's own aspect ratio at 100% width, same as classic, and the
    // page scrolls for whatever doesn't fit, same as classic. No
    // measurement, no attachment, nothing left to get wrong here.
    if (V2) {
      svg.style.display = "block";
      svg.style.margin = "0 auto";
    }
    // The weather overlay takes the same width and centring as the SVG.
    if (wxSlot) wxSlot.fit(view.zoom, V2, wallW);
    if (forestSlot()) forestSlot().fit(view.zoom, V2, wallW);
    // The beacons keep their size on the screen at any zoom (iso_lights.js beaconLayerSVG): laid out again for it,
    // and that size kept for the next drawing (in the memo).
    relayBeacons(isoDiv, _beaconsOf(view).memo);
    if (host.codeChip && codesShown !== null && codesShown !== codesVisibleAtZoom(view.zoom)) rebuildISO();
  };
  // Zoom about a point (pinch midpoint / wheel): keep what is under the
  // fingers where it is by moving the stage's scroll with the size change.
  const zoomAbout = (next, cx, cy) => {
    const prev = view.zoom || 1;
    const bx = (isoDiv.scrollLeft + cx) / prev, by = (isoDiv.scrollTop + cy) / prev;
    view.zoom = next;
    applyZoom(true);
    isoDiv.scrollLeft = bx * next - cx;
    isoDiv.scrollTop = by * next - cy;
  };
  // Ctrl or ⌘ + the wheel (and a trackpad's pinch, which comes as one) zooms the flat map about the pointer, as embedded
  // maps do (UI review 2026-12-24); the plain wheel scrolls the page, as it always did. Stepped by how far it turned
  // (pan_zoom.js wheelZoom: a trackpad's small steps zoom a little each), within − and +'s 40 % to 250 %. Ctrl or ⌘ +
  // the wheel over the map is always the map's, at a limit too: left to the browser it would zoom the whole Home
  // Assistant page (and keep that zoom for the site) or scroll it. The sidebar's map only, never under Live Aboard.
  if (host.screen && host.screen.slot) {
    isoDiv.addEventListener("wheel", (e) => {
      if (!(e.ctrlKey || e.metaKey) || (h3 && la3dOn())) return;
      const f = PZ && typeof PZ.wheelZoom === "function" ? PZ.wheelZoom(e) : 1;
      const now = view.zoom || 1;
      // Never the other way: a zoom past a limit (Edgecut's own) is kept by a turn that would take it further.
      const next = f > 1 ? Math.max(now, Math.min(2.5, Math.round(now * f * 100) / 100))
        : f < 1 ? Math.min(now, Math.max(0.4, Math.round(now * f * 100) / 100)) : now;
      e.preventDefault();
      if (next === now) return;
      const r = isoDiv.getBoundingClientRect();
      zoomAbout(next, e.clientX - r.left, e.clientY - r.top);
      if (!_wheelCounted && typeof host.count === "function") { _wheelCounted = true; host.count("atlas_zoom:wheel"); }
    }, { passive: false });
  }

  // A wall says how full it is after every drawing, and never stays far back (atlas_fit.js: the measure). Read a
  // frame later, when the drawing has its size. The stage carries the answer (data-fill-*): tools/wall_fill_check.py
  // and the panel's once-a-page report read it there (lights_panel.js _screenReport: wall_fill:ok|low|closer).
  // Far back, at 100%, with nobody having zoomed by hand: the wall moves in on the house and centres it, once a
  // drawing, in memory only (Save view still saves what is on the screen, as ever).
  let fillAsked = false;
  const houseOnScreen = () => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const g of isoDiv.querySelectorAll('g[data-role="floorslab"]')) {
      const r = g.getBoundingClientRect();
      if (!(r.width > 0) || !(r.height > 0)) continue;
      x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom);
    }
    return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null;
  };
  const stageOnScreen = () => {
    const r = isoDiv.getBoundingClientRect(), fr = homesFree();
    return { x0: r.left, y0: r.top, x1: r.right - (fr ? fr.r : 0), y1: Math.min(r.bottom, window.innerHeight || r.bottom) };
  };
  let fillBest = null;   // {frame, key, best}: checkFill's last search
  const checkFill = () => {
    if (!FIT || fillAsked) return;
    fillAsked = true;
    const later = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 50);
    later(() => {
      fillAsked = false;
      if (!isoDiv.isConnected || (h3 && la3dOn())) return;
      const svg = isoDiv.querySelector("svg"), vb = svg && svg.viewBox && svg.viewBox.baseVal;
      const stage = stageOnScreen(), sw = stage.x1 - stage.x0, sh = stage.y1 - stage.y0;
      if (!vb || !(vb.width > 0) || !(sw > 0) || !(sh > 0)) return;
      const whole = getFocusZ(view.focusIdx) === null;
      // The size it is drawn at, at 100%, against the size this stage allows (the best arrangement for its real size).
      const drawnAt100 = () => (svg.getBoundingClientRect().width / vb.width) / (view.zoom || 1);
      // The best arrangement for this stage depends only on the frame, the gaps and the stage's size: worked out
      // once for each (bestLayout is a 37 x 53 search with point-in-shape tests, 30-55 ms), as _fitMemo does.
      const fillKey = `${view.floorGap}|${view.horizGap}|${Math.round(sw)}x${Math.round(sh)}`;
      if (!fillBest || fillBest.frame !== _frame || fillBest.key !== fillKey) {
        let best = null;
        try {
          const shapes = FIT.floorShapes(_frame, view.floorGap, view.horizGap);
          best = shapes.length >= 2 ? FIT.bestLayout(shapes, sw, sh) : { px: FIT.unitPx(FIT.drawingBox(shapes, view.floorGap, view.horizGap), sw, sh, 32) };
        } catch (_) { best = null; }
        fillBest = { frame: _frame, key: fillKey, best };
      }
      const best = fillBest.best;
      const short = FIT.shortfall(drawnAt100(), best && best.px);
      let closer = isoDiv.dataset.fillCloser === "1";
      if (short.known && short.low && whole && view.fitted && (view.zoom || 1) === 1 && !view.zoomByHand && !edgecutOn()) {
        const z = Math.min(2.5, Math.round((0.98 / short.ratio) * 100) / 100);
        if (z > 1.05) {
          view.zoom = z;
          applyZoom(false);
          const h2 = houseOnScreen(), s2 = stageOnScreen();
          if (h2) {
            isoDiv.scrollLeft += (h2.x0 + h2.x1) / 2 - (s2.x0 + s2.x1) / 2;
            isoDiv.scrollTop += (h2.y0 + h2.y1) / 2 - (s2.y0 + s2.y1) / 2;
          }
          closer = true;
          console.warn("PadSpan: the wall opened with the house far back (" + Math.round(short.ratio * 100) + "% of the size this screen allows); moved in to", z);
        }
      }
      const fill = FIT.fillOf(houseOnScreen(), stageOnScreen());
      if (!short.known) return;
      isoDiv.dataset.fillRatio = short.ratio.toFixed(3);
      isoDiv.dataset.fillLow = short.low && whole && !closer && view.fitted ? "1" : "0";
      isoDiv.dataset.fillCloser = closer ? "1" : "0";
      isoDiv.dataset.fillW = fill.known ? fill.w.toFixed(3) : "";
      isoDiv.dataset.fillH = fill.known ? fill.h.toFixed(3) : "";
      isoDiv.dataset.fillZoom = String(view.zoom || 1);
      isoDiv.dataset.fitted = view.fitted ? `${view.floorGap}/${view.horizGap}` : "";
    });
  };

  // Edgecut (⋯ list, per screen, off unless ticked; the owner, 2026-11-24: "Cut the edges left to right. Minimize empty
  // space"; the floors at the top and bottom of a stack may be cut off). After every drawing: zoomed until the rooms
  // cover the stage edge to edge both ways (atlas_fit.edgeZoom), centred on them. No ground beside the house; it runs
  // off the screen the other way. At the same zoom as last time nothing moves, so a drag to another floor is kept
  // (the card is drawn again on every poll). Zoomed by hand, the hand wins until 100%. In memory only, as the wall's
  // move in is.
  let edgeAsked = false;
  const unionOf = (nodes) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of nodes) {
      const r = n.getBoundingClientRect();
      if (!(r.width > 0) || !(r.height > 0)) continue;
      x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom);
    }
    return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null;
  };
  // The rooms as drawn (iso_lights' data-role="roomfloor" outlines), in screen pixels; the floor plates if none.
  const edgeRooms = () => FIT.roomsBox([...isoDiv.querySelectorAll('polygon[data-role="roomfloor"]')].map(pg => {
    const m = pg.getScreenCTM && pg.getScreenCTM();
    return m && pg.points ? [...pg.points].map(q => [m.a * q.x + m.c * q.y + m.e, m.b * q.x + m.d * q.y + m.f]) : null;
  }).filter(Boolean)) || unionOf(isoDiv.querySelectorAll('g[data-role="floorslab"]'));
  const edgecut = () => {
    if (edgeAsked) return;
    edgeAsked = true;
    const later = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 50);
    later(() => {
      edgeAsked = false;
      if (!FIT || !edgecutOn() || view.zoomByHand || !isoDiv.isConnected || (h3 && la3dOn())) return;
      const st = stageOnScreen(), R = edgeRooms();
      if (!R || !(st.x1 > st.x0) || !(st.y1 > st.y0)) return;
      const z = FIT.edgeZoom(view.zoom || 1, R, st);
      if (!(view.edgecut && Math.abs(z - (view.zoom || 1)) < 0.005)) {
        view.zoom = z; applyZoom(false);
        const R2 = edgeRooms();
        if (R2) {
          isoDiv.scrollLeft += (R2.x0 + R2.x1 - st.x0 - st.x1) / 2;
          isoDiv.scrollTop += (R2.y0 + R2.y1 - st.y0 - st.y1) / 2;
        }
        view.edgecut = true;
      }
      isoDiv.dataset.edgecut = String(view.zoom || 1);
    });
  };
  // Unticked (here, in the 3D look's ⋯ list or Views ▾, or by the list's reset): the whole house again, once.
  const edgecutOff = () => {
    if (!view.edgecut) return;
    view.edgecut = false;
    delete isoDiv.dataset.edgecut;
    view.zoom = 1; applyZoom(false);
    isoDiv.scrollLeft = 0; isoDiv.scrollTop = 0;
    view.wallCut = false;                     // a wall frames its regular view again (wallCut)
  };

  // A wall's regular view, Edgecut off (the owner, 2026-12-07: "edgecut is for left to right, the regular mode should
  // always have cut the top and bottom floors a bit ... and gets remembered"): the whole house a little closer than
  // whole, its top and bottom floors cut a bit (atlas_fit.cutZoom), centred; or the frame this wall was last zoomed or
  // moved to by hand, which the screen keeps across restarts (localStorage, this browser only: never the saved view
  // the other screens share). The whole house only (a floor chosen alone fills the screen already), never over
  // Edgecut's own frame or the 3D house. At the same zoom as last time nothing moves, so the card drawn again on every
  // poll keeps a pan, and a hand at work (the last 3 s) is never overruled.
  const WALL_FRAME = "padspan_wall_frame";
  const laterFrame = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 50);
  const wallFrameOk = () => WALL && !!FIT && !edgecutOn() && !puzzleOn() && getFocusZ(view.focusIdx) === null && isoDiv.isConnected && !(h3 && la3dOn());
  const wallCut = () => {
    if (cutAsked || !WALL) return;
    cutAsked = true;
    laterFrame(() => {
      cutAsked = false;
      if (!wallFrameOk() || view.zoomByHand || Date.now() - handAt < 3000) return;
      const st = stageOnScreen(), R = edgeRooms();
      if (!R || !(st.x1 > st.x0) || !(st.y1 > st.y0)) return;
      let kept = null;
      try { kept = FIT.frameOf(localStorage.getItem(WALL_FRAME)); } catch (_) { kept = null; }
      const goal = kept || { zoom: FIT.cutZoom(view.zoom || 1, R, st), fx: 0.5, fy: 0.5 };
      if (view.wallCut && Math.abs(goal.zoom - (view.zoom || 1)) < 0.005) { isoDiv.dataset.wallCut = String(view.zoom || 1); return; }
      view.zoom = goal.zoom; applyZoom(false);
      const R2 = edgeRooms();
      if (R2) {
        isoDiv.scrollLeft += R2.x0 + goal.fx * (R2.x1 - R2.x0) - (st.x0 + st.x1) / 2;
        isoDiv.scrollTop += R2.y0 + goal.fy * (R2.y1 - R2.y0) - (st.y0 + st.y1) / 2;
      }
      view.wallCut = true;
      isoDiv.dataset.wallCut = String(view.zoom || 1);
    });
  };
  // Zoomed or moved by hand on a wall (Edgecut off, the whole house): kept as this screen's frame, a moment after the
  // hand stops. 100% by hand keeps the whole house the same way.
  const keepFrame = () => {
    if (!WALL) return;
    clearTimeout(keepTimer);
    keepTimer = setTimeout(() => {
      if (!wallFrameOk()) return;
      const st = stageOnScreen(), R = edgeRooms();
      if (!R || !(R.x1 > R.x0) || !(R.y1 > R.y0)) return;
      const f = { zoom: view.zoom || 1, fx: ((st.x0 + st.x1) / 2 - R.x0) / (R.x1 - R.x0), fy: ((st.y0 + st.y1) / 2 - R.y0) / (R.y1 - R.y0) };
      if (!FIT.frameOf(f)) return;
      try { localStorage.setItem(WALL_FRAME, JSON.stringify(f)); } catch (_) { /* full or absent: the regular cut next time */ }
      view.wallCut = true;
      isoDiv.dataset.wallCut = String(f.zoom);
    }, 600);
  };
  if (WALL) {
    for (const ev of ["pointerdown", "wheel", "touchstart"]) isoDiv.addEventListener(ev, () => { handAt = Date.now(); }, { passive: true });
    isoDiv.addEventListener("scroll", () => { if (Date.now() - handAt < 3000) keepFrame(); }, { passive: true });
  }

  let drawnWhole = false;   // the last rebuildISO drew a new <svg> (not patched)
  let drawnFloor;           // the floor (view.focusIdx) the last rebuildISO drew
  // Live Aboard covering this stage (it hides the stage while it shows, live_aboard.js place): the flat map under it
  // is not drawn, only marked out of date (flatStale) and drawn as soon as the stage shows again, whichever way (the
  // Map button, a fallback to flat, the view let go: flatWatch), and the loops still SMIL in the drawing it holds are
  // paused (the CSS ones do not run in a hidden stage). Drawing it every poll was 12-28 ms of work, the people layer
  // and the weather mounted, and its loops restyled the hidden drawing 480 times a second, on every 3D screen.
  let flatStale = false, flatWatch = null;
  const flatCovered = () => !!h3 && isoDiv.style.display === "none" && la3dOn();
  const holdLoops = (hold) => {
    const svg = isoDiv.querySelector("svg");
    if (!svg || typeof svg.pauseAnimations !== "function") return;
    if (hold) svg.pauseAnimations();
    else if (svg.animationsPaused()) svg.unpauseAnimations();
  };
  // Covered: its loops held, and a watch for the stage showing again (let go once it has).
  const coverFlat = () => {
    holdLoops(true);
    if (flatWatch || typeof MutationObserver !== "function") return;
    flatWatch = new MutationObserver(() => {
      if (isoDiv.style.display === "none") return;
      flatWatch.disconnect();
      flatWatch = null;
      if (flatStale && isoDiv.isConnected) rebuildISO();
      else { holdLoops(false); if (MOTION) MOTION.keepLoopPhase(isoDiv); }
    });
    flatWatch.observe(isoDiv, { attributes: true, attributeFilter: ["style"] });
  };
  const rebuildISO = () => {
    if (puzzleView(isoDiv)) _frame = frameOfView();     // Puzzle pieces ticked, unticked, or a stage of another size
    if (flatCovered()) { flatStale = true; drawnWhole = false; coverFlat(); mount3d(); return; }
    flatStale = false;
    // Where the stage is panned to, for a drawing made whole again below (see after applyZoom).
    const panX = isoDiv.scrollLeft, panY = isoDiv.scrollTop, sameFloor = drawnFloor === view.focusIdx;
    drawnFloor = view.focusIdx;
    // The map may hide MORE than the index does — "Hide untouched" is a view
    // filter on the drawing, not the persisted hidden set, so the table still
    // lists every light and stays the way to reach one that is filtered out.
    codesShown = host.codeChip ? codesVisibleAtZoom(view.zoom) : true;
    // Live Aboard's light kinds and furniture (atlas_aboard.js; none: as ever).
    abData = _AB && abFile ? _AB.fileOf(abSlot, h3.load, host.screen.shownAt, () => { const f = _abRedraw.get(abSlot); if (f) f(); }) : null;
    if (_AB && scanOn() && !abFile) _AB.fileOf(abSlot, scanLoad, host.screen.shownAt, () => { const f = _abRedraw.get(abSlot); if (f) f(); });   // for scanOf below
    const abDrawn = abData ? _AB.drawnWith(host.lightsByEid, host.byRoom, _AB.kindShapes(abData, host.lightsByEid, h3.settings.light_shapes)) : null;
    const isoOpts =
      { showcase: !!host.showcase, showcaseTheme: host.showcaseTheme || "classic",
        // Puzzle pieces (puzzleView): the house turned, every floor a piece the shape of its rooms, set where it fits.
        ...(view.place ? { turn: view.turn || 0, place: view.place, roomPlates: true } : {}),
        ...(forestOn() ? { outsideBehind: true } : {}),
        liveColours: !!host.liveColours,
        fitRooms: !!host.showcase && !!host.fitRooms,
        ambient: host.ambient, isolux: !!host.showcase && !!host.isolux,
        sceneField: host.showcase ? sceneFieldFor(host.sceneName, host.sceneAngle) : null,
        // The use-surface ergonomics — see buildIsoSVG for each. hideCodes
        // combines the existing zoom-driven auto-hide (preview/sidebar only)
        // with an explicit, persisted user preference (2026-09-08:
        // "turn off the device identifier text") that applies everywhere,
        // build mode included — the two never fight, either one hiding is enough.
        codeChip: !!host.codeChip, hideCodes: !codesShown || !!host.hideDeviceCodes,
        classFilter: host.classFilter || null, hitHalo: !!host.hitHalo,
        collapseUnplaced: !!host.collapseUnplaced,
        // With people or tags on the map: where each room name can step to, for the people layer (atlas_aboard.js clearNames).
        labelSpots: abLive ? new Map() : null,
        locateEid: host.locateEid || null, dropMarker: !!host.onDropPlace,
        labelScale: WALL && host.wallLabel ? host.wallLabel() : 1,
        ...(WALL ? { hugX: true } : {}),
        // Temperature / humidity / CO2 heatmap (atlas_heatmap.js): off unless
        // the host's layer chip picked a kind.
        heatmap: host.heatmap || null,
        // When HA came up (model_get's ha_started_at) — a motion sensor whose
        // last_changed is just the restart's restored timestamp draws quiet.
        haStartedMs: Date.parse(host.model && host.model.ha_started_at) || 0,
        // In-progress door/window circle (see maps.js's _wireLightsBuild
        // click handler and _wireDoorCircle's drag handlers): drawn with a
        // live wall-gap preview so positioning it is visible feedback, not
        // a guess.
        barrierHit: !!host.barrierHit,
        // Alert pulse's flagged openings, {entity_id: kind}; null while off.
        alertOpenings,
        doorCircleArmedEid: host.doorCircleArmedEid || null,
        doorCircleM: host.doorCircleM || null,
        // Working, proven beacons (2026-09-09) — read-only, host
        // provides the already-filtered list or nothing at all. Off by
        // default (2026-09-09: "should be selectable, and off by
        // default") — showBeacons is the opt-in.
        beacons: host.showBeacons ? (host.beacons || null) : null,
        // Laid out once, for the size the drawing last showed at, as they were drawn last time; on a wall, as much
        // bigger as everything on it (its --wall-ui: the stable drew them in the drawing's units, which a wall's
        // whole-house fit made that much bigger).
        beaconPx: _beaconsOf(view).memo.ppu || 0, beaconMemo: _beaconsOf(view).memo,
        screenScale: WALL && host.wallUi ? host.wallUi() : 1,
        // {entity_id: epoch-s of its most recent "on"} — flood_latch.py.
        // Ungated: a flood alarm is safety-relevant, not a paid convenience.
        floodLatches: host.floodLatches || {},
        automorph: !!host.automorph,
        automorphRoomPct: view.automorphLivePct !== undefined ? view.automorphLivePct : (host.automorphRoomPct || 0),
        automorphHardness: view.automorphLiveHardness !== undefined ? view.automorphLiveHardness : (host.automorphHardness || 0),
        automorphStyle: host.automorphStyle || "glow",
        automorphSubtlety: view.automorphLiveSubtlety !== undefined ? view.automorphLiveSubtlety : (host.automorphSubtlety || 0),
        // Furnish's furniture (its own Show furniture button), and a scan's (the ⋯ list's "Furniture from scans", off unless ticked),
        // and Ripple's radio links (rippleOn).
        underlay: ((u) => (u.length ? u : null))([...(abData && abFurn() ? _AB.underlayOf(abData) : []),
                   ...(_AB && scanOn() && _AB.scanOf(abSlot) ? _AB.underlayOf({ pieces: _AB.scanOf(abSlot) }) : []),
                   ...(rippleOn() ? host.ripple.underlay() : [])]),
        // Live Aboard's own hinge, swing, type and Shown for a door, when it is on.
        doorOpenings: abData && abData.openings && typeof abData.openings === "object" ? abData.openings : null,
        // The sidebar Atlas draws a chosen floor alone, as big as the screen; Mapping keeps the others, faded.
        // Unless this screen's ⋯ list has "Other floors, faded" ticked.
        focusAlone: DISPLAY && flatShow("other_floors") !== true,
        // Room controls on: {room: "on" | "muted"}, a speaker beside those rooms' names (nothing passed: none).
        ...(roomControlsOn() ? { roomAudio: host.roomControls.looks() } : {}),
        // Energy on: {room: "120 W"} by those rooms' names, {entity id: "45 W"} by placed devices (nothing passed: none).
        ...(energyOn() ? { roomEnergy: host.energy.chips(), deviceWatts: host.energy.deviceWatts() } : {}) };
    let svgStr = buildIsoSVG(host.model, abDrawn ? abDrawn.byRoom : host.byRoom, host.hiddenEidsMap || host.hiddenEids, getFocusZ(view.focusIdx),
      view.floorGap, view.horizGap, abDrawn ? abDrawn.lightsByEid : host.lightsByEid, host.lightsLoading, floors, isoOpts);
    // The regrouped arrangement's edge column over the stage's right: the drawing keeps that room (padRight).
    if (homesFree()) { const fr = homesFree(); svgStr = padRight(svgStr, fr.r, fr.w, fr.h, WALL); }
    abNames = isoOpts.labelSpots;
    // The sidebar's poll patches the last drawing (drawStageSvg above); the
    // key is what makes it a different drawing: the floor shown, the gaps,
    // the wall, the settings that shape it, and the map itself. Not the zoom:
    // the drawing reads it only through hideCodes (codesVisibleAtZoom), which
    // is in the key; the zoom itself is the SVG's CSS width (applyZoom).
    if (host.patchSvg) {
      const o = isoOpts;
      drawnWhole = drawStageSvg(isoDiv, svgStr, view, { model: hostIn.model, floors: hostIn.floors, text: JSON.stringify([
        getFocusZ(view.focusIdx), view.floorGap, view.horizGap, view.turn || 0, view.place || null, V2, WALL, o.showcase, o.showcaseTheme, o.liveColours,
        o.fitRooms, o.isolux, o.sceneField, o.codeChip, o.hideCodes, o.classFilter, o.hitHalo, o.collapseUnplaced, o.dropMarker,
        o.labelScale, o.heatmap, o.barrierHit, o.automorph, o.automorphRoomPct, o.automorphHardness, o.automorphStyle,
        o.automorphSubtlety, o.underlay ? o.underlay.length : 0, o.focusAlone]) + (o.roomAudio ? JSON.stringify(o.roomAudio) : "")
        + (o.roomEnergy ? JSON.stringify([o.roomEnergy, o.deviceWatts]) : "") }).full;
    } else { isoDiv.innerHTML = svgStr; drawnWhole = true; }
    holdLoops(false);
    if (MOTION) MOTION.keepLoopPhase(isoDiv);
    // People, tags and scanners over it, then the newest positions (while
    // the flat map shows and the page is in sight).
    if (abLive && _AB) {
      abDraw();
      if (!(h3 && la3dOn()) && !(typeof document !== "undefined" && document.hidden)) {
        const live = abReader(host.house3d.people);
        Promise.resolve().then(() => live.read()).then((snap) => abDraw(snap && typeof snap === "object" ? snap : null), () => {});
      }
    }
    mountForest(svgStr);
    mountWeather(svgStr);
    applyZoom();
    // A drawing made whole again empties the stage for a moment and the browser takes the pan back to 0,0: put back
    // where it was, as a poll's redraw does (keep.refresh), for every redraw of the same floor (Live Aboard's file
    // arriving, the edge column measured). Edgecut, which moves only when its zoom changes, lost its centring to one:
    // on the owner's wall the house ran off the right and under the regrouped edge column, bare forest on the left.
    if (drawnWhole && sameFloor && (panX || panY)) { isoDiv.scrollLeft = panX; isoDiv.scrollTop = panY; }
    if (edgecutOn()) edgecut(); else { edgecutOff(); wallCut(); }
    if (WALL) checkFill();
    // The sidebar's flat map follows this screen's ⋯ "Tap a light to switch it" (wireUseSurface).
    isoDiv._psLightTaps = DISPLAY ? () => flatShow("light_taps") !== false : null;
    host.onHexesBuilt(isoDiv, rebuildISO);
    if (h3) mount3d();
    if (flatCovered()) coverFlat();   // covered just now: its loops held at once
  };
  // Pinch on the drawing zooms about the fingers; one finger pans (the stage
  // scrolls). Wired once per card — the stage element outlives rebuilds.
  wireStageTouch(isoDiv, view, zoomAbout);
  if (DISPLAY) _barsWatch(isoDiv);

  // Ripple: while armed, one tap anywhere on the drawing (a fixture hex
  // included — the wave starts THERE) hands the caller each placed fixture's
  // fire delay from its real distance to the tap. Coordinates go through the
  // SVG's own screen matrix so zoom and scroll cannot skew the wave.
  if (host.rippleArmed && host.onRippleFire) {
    isoDiv.addEventListener("click", (e) => {
      const svg = isoDiv.querySelector("svg");
      if (!svg || !svg.createSVGPoint) return;
      const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
      const ctm = svg.getScreenCTM && svg.getScreenCTM();
      if (!ctm) return;
      const tap = p.matrixTransform(ctm.inverse());
      const items = [...isoDiv.querySelectorAll('.lhex[data-placed="1"]')].map(g => ({
        eid: g.dataset.eid, x: Number(g.dataset.cx), y: Number(g.dataset.cy),
      }));
      if (items.length) host.onRippleFire(rippleDelays(items, tap, 0.35));
    }, { once: true });
  }

  // The zoom's presses (the ⚙ drawer's − 100% +, the regrouped arrangement's − Fit +): in Live Aboard its camera.
  // zoomFit is the middle button's own handler (below).
  let zoomFit = null;
  const zoomOut = () => {
    if (la3dDo(s => s.zoom("out"))) return;
    view.zoom = Math.max(0.4, Math.round((view.zoom - 0.1) * 10) / 10);
    applyZoom(true);
  };
  const zoomIn = () => {
    if (la3dDo(s => s.zoom("in"))) return;
    view.zoom = Math.min(2.5, Math.round((view.zoom + 0.1) * 10) / 10);
    applyZoom(true);
  };
  // Grouped, not a flat run of controls: view shaping, then saving, then zoom.
  // A single undifferentiated row of eight things reads as clutter and gives
  // no clue which control affects what. Everything here wears the lv-
  // vocabulary from styles.css (both hosts load that sheet) — the toggles are
  // quiet glass at rest and light up in their own tone when on, so which
  // modes are active reads at a glance.
  // Sticky only where the host asks for it (2026-09-09: "the scroll
  // hides the controls, needs fixing for mapping area, but works better
  // this way in lights and overview") — the builder tab is long enough to
  // scroll the controls out of reach; the sidebar card (host.stickyToolbar
  // unset) already stays reachable as it is, so it is left untouched.
  const ctrlRow = el("div", { class: "lv-toolbar" + (host.stickyToolbar ? " lv-toolbar-sticky" : "") });
  const SEP = () => el("span", { class: "lv-sep" }, "");
  // A GROUP header (see .lv-grouplbl) — "everything until the next one of
  // these is the same topic," not a value label for the one control beside
  // it. One per logical cluster: Presentation, Filters, Automorph, Layout &
  // view — the same clusters the SEP()s already split the row into, now
  // named so the split reads as intentional instead of just whitespace.
  const groupLbl = (text) => el("span", { class: "lv-grouplbl" }, text);

  // Showcase — first in the row because it changes everything to its right.
  // Only the Mapping tab offers it (the sidebar host passes no handler), and it
  // is a VIEW: every fixture stays exactly where it was put and stays editable.
  if (host.onShowcase) {
    ctrlRow.appendChild(groupLbl(t("Presentation")));
    ctrlRow.appendChild(el("button", {
      class: "lv-tgl tone-violet" + (host.showcase ? " on" : ""),
      title: t("Presentation rendering — real fixture colour, light pools, contact shadows"),
      onclick: () => host.onShowcase(!host.showcase),
    }, host.showcase ? t("✦ Showcase ✓") : t("✦ Showcase")));

    // v2: Theme / Fit room / Isolux / Scene / Ripple only exist while
    // Showcase is on — five more controls the moment it is. Folded.
    let presTarget = ctrlRow;
    if (V2 && host.showcase) {
      const pf = fold("showcase", t("Showcase options"));
      ctrlRow.appendChild(pf.d);
      presTarget = pf.body;
    }
    // Theme — which of 21 distinct palettes Showcase paints with (the owner,
    // 2026-09-10: "let's build all 20" — one design bake-off, judged live,
    // turned into a real dropdown the same way Automorph's Style pulldown
    // already works). "Classic" reproduces today's look exactly; every
    // other entry is a full re-skin of the same fixtures, rooms and floor
    // stack — nothing about WHAT draws changes, only the palette it draws
    // with.
    if (host.showcase && host.onShowcaseTheme) {
      const themeSel = document.createElement("select");
      themeSel.className = "lv-select";
      themeSel.title = t("Showcase's colour palette and material treatment");
      for (const [kind, label] of SHOWCASE_THEME_OPTIONS) {
        const o = el("option", { value: kind }, label);
        if (kind === (host.showcaseTheme || "classic")) o.selected = true;
        themeSel.appendChild(o);
      }
      themeSel.addEventListener("change", () => host.onShowcaseTheme(themeSel.value));
      presTarget.appendChild(el("span", { class: "lv-lbl" }, t("Theme")));
      presTarget.appendChild(themeSel);
    }

    // Fit to room — only offered while Showcase is on, because it is a
    // constraint on the presentation, not an edit. Stored measurements are
    // never rewritten: turn it off and the typed sizes come straight back.
    if (host.showcase && host.onFitRooms) {
      presTarget.appendChild(el("button", {
        class: "lv-tgl tone-ember" + (host.fitRooms ? " on" : ""),
        title: t("No fixture is drawn larger than the room it is in, with a small gap to the walls. Stored measurements are not changed."),
        onclick: () => host.onFitRooms(!host.fitRooms),
      }, host.fitRooms ? t("⊞ Fit room ✓") : t("⊞ Fit room")));
    }

    // Isolux — the engineer's overlay: relative-illuminance contours computed
    // on a metre grid from the fixtures' real positions and brightness.
    if (host.showcase && host.onIsolux) {
      presTarget.appendChild(el("button", {
        class: "lv-tgl tone-green" + (host.isolux ? " on" : ""),
        title: t("Relative illuminance (isolux) contours on a real-metre grid — three bands at fractions of this floor's own peak."),
        onclick: () => host.onIsolux(!host.isolux),
      }, host.isolux ? t("☼ Light spread ✓") : t("☼ Light spread")));
    }

    // Spatial scene — a colour field across the floor; each fixture PREVIEWS
    // the colour it would take at its own metres. Apply sends exactly the
    // previewed colours; nothing changes until then.
    if (host.showcase && host.onScene) {
      const cur = host.sceneName || null;
      presTarget.appendChild(el("button", {
        class: "lv-tgl tone-pink" + (cur ? " on" : ""),
        title: t("Cycle spatial scene previews — the field's colour at each fixture's own position. Nothing is applied until you press Apply."),
        onclick: () => {
          const i = SCENE_NAMES.indexOf(cur);
          host.onScene(i >= SCENE_NAMES.length - 1 ? null : SCENE_NAMES[i + 1]);
        },
      }, cur ? `✨ ${cur}` : t("✨ Scene")));
      if (cur && host.onSceneAngle) {
        presTarget.appendChild(el("button", {
          class: "lv-act",
          title: t("Rotate the scene's axis 45°"),
          onclick: () => host.onSceneAngle(((Number(host.sceneAngle)||0) + 45) % 360),
        }, "↻"));
      }
      if (cur && host.onSceneApply) {
        presTarget.appendChild(el("button", {
          class: "lv-act primary",
          title: t("Send every lit fixture the colour it is previewing"),
          onclick: () => host.onSceneApply(sceneFieldFor(cur, host.sceneAngle)),
        }, t("Apply")));
      }
    }

    // Ripple — arm, then tap the map: a wave lights outward from the tap at
    // real-distance timing. A brightness pulse only, and only on lights that
    // are already on.
    if (host.showcase && host.onRipple) {
      presTarget.appendChild(el("button", {
        class: "lv-tgl tone-blue" + (host.rippleArmed ? " on" : ""),
        title: t("Arm, then tap the map — lights pulse outward from the tap in real-distance order. Only lights already on take part."),
        onclick: () => host.onRipple(!host.rippleArmed),
      }, host.rippleArmed ? t("◉ Tap the map…") : t("◉ Ripple")));
    }
  }

  // A rendering mode (Showcase and its family) reads as one thing; "Hide
  // untouched" is an independent filter, not part of that family — split so
  // the row groups by what a button actually DOES, not just where it sits.
  if (host.onHideUntouched || host.onHideDeviceCodes || host.onShowBeacons) ctrlRow.appendChild(groupLbl(t("Filters")));

  // Hide untouched — show only the fixtures that have actually been worked on.
  // MOVING a light is not work on the light: dropping it where it really is is
  // the baseline, and on a full house nearly everything has been dropped, so
  // counting a move as "touched" would hide nothing.
  if (host.onHideUntouched) {
    const n = host.untouchedCount || 0;
    ctrlRow.appendChild(el("button", {
      class: "lv-tgl tone-teal" + (host.hideUntouched ? " on" : ""),
      title: t("Show only lights that have been resized, rotated, recoloured or given a shape. Moving a light does not count as touching it."),
      onclick: () => host.onHideUntouched(!host.hideUntouched),
    }, host.hideUntouched ? t("◫ Untouched ({n})", { n }) : t("◫ Hide untouched")));
  }
  // Hide device codes (2026-09-08: "turn off the device identifier
  // text") — a persisted preference, independent of the existing zoom-driven
  // auto-hide in preview/sidebar mode (codesVisibleAtZoom in rebuildISO
  // above); this toggle applies everywhere, build mode included, and either
  // mechanism hiding is enough — see the hideCodes line in rebuildISO.
  if (host.onHideDeviceCodes) {
    ctrlRow.appendChild(el("button", {
      class: "lv-tgl tone-teal" + (host.hideDeviceCodes ? " on" : ""),
      title: t("Hide the A01/M08-style code label on every marker, everywhere this map renders — a decluttered view when you just want the shapes."),
      onclick: () => host.onHideDeviceCodes(!host.hideDeviceCodes),
    }, host.hideDeviceCodes ? t("▤ Codes hidden") : t("▤ Hide codes")));
  }
  // Working, proven beacons (2026-09-09) — read-only overlay, off by
  // default: "Show beacons on lighting page should be selectable, and off
  // by default." Their name text follows the Hide codes toggle above (see
  // the HIDECODES check beside the beacon label in buildIsoSVG).
  if (host.onShowBeacons) {
    ctrlRow.appendChild(el("button", {
      class: "lv-tgl tone-teal" + (host.showBeacons ? " on" : ""),
      title: t("Show working, identified beacons on the map — a read-only dot at each one's last known position, same as Overview. Nothing to place."),
      onclick: () => host.onShowBeacons(!host.showBeacons),
    }, host.showBeacons ? t("◉ Beacons shown") : t("◉ Show beacons")));
  }
  // Automorph (2026-09-07) — its own family, independent of Showcase:
  // it works the same in either rendering mode, so it is not nested under
  // the Showcase gate above. An aesthetic-only aura for now (see
  // automorphAuraSvg in iso_lights.js): the icon itself is untouched.
  if (host.onAutomorph) {
    ctrlRow.appendChild(groupLbl(t("Automorph")));
    ctrlRow.appendChild(el("button", {
      class: "lv-tgl tone-pink" + (host.automorph ? " on" : ""),
      title: t("Grows a soft aura behind each placed fixture toward its own room's shape — an aesthetic overlay, the fixture's own icon is unchanged."),
      onclick: () => host.onAutomorph(!host.automorph),
    }, host.automorph ? t("◈ Automorph ✓") : t("◈ Automorph")));
    // The four Automorph tuning controls read as one cluster — a faint
    // shaded pill (lv-ctrlgroup, styles.css) sets them apart from the mode
    // toggles beside them, the same way lv-zoomseg already set the zoom
    // trio apart. 2026-09-09: "put sliders in sets with a slight
    // shading change to differentiate."
    const automorphGroup = host.automorph ? el("span", { class: "lv-ctrlgroup" }) : null;
    if (host.automorph && host.onAutomorphRoomPct) {
      // Live while dragging (rebuildISO directly, no network — same "fast
      // local preview" the Floor gap slider below uses), persisted only on
      // release, so a drag does not spam settingsSet.
      const pctLbl = el("span", { class: "lv-val", style: "min-width:34px" }, `${host.automorphRoomPct || 0}%`);
      const pctSlider = document.createElement("input");
      pctSlider.type = "range"; pctSlider.min = "0"; pctSlider.max = "100";
      pctSlider.className = "lv-range";
      pctSlider.style.width = "90px";
      pctSlider.value = String(host.automorphRoomPct || 0);
      pctSlider.addEventListener("input", () => {
        view.automorphLivePct = parseInt(pctSlider.value, 10);
        pctLbl.textContent = `${view.automorphLivePct}%`;
        rebuildISO();
      });
      pctSlider.addEventListener("change", () => host.onAutomorphRoomPct(parseInt(pctSlider.value, 10)));
      automorphGroup.appendChild(el("span", { class: "lv-lbl" }, t("Room %")));
      automorphGroup.appendChild(pctSlider);
      automorphGroup.appendChild(pctLbl);
    }
    // Slider 2 — hardness, centered at 0 ("this slider starts in the
    // center" — 2026-09-06): negative sharpens the aura's edges
    // outward into a spikier silhouette, positive smooths them into a
    // closed spline. Same live-preview-then-persist pattern as room_pct.
    if (host.automorph && host.onAutomorphHardness) {
      const hardLbl = el("span", { class: "lv-val", style: "min-width:34px" }, String(host.automorphHardness || 0));
      const hardSlider = document.createElement("input");
      hardSlider.type = "range"; hardSlider.min = "-100"; hardSlider.max = "100";
      hardSlider.className = "lv-range";
      hardSlider.style.width = "90px";
      hardSlider.title = t("Edge hardness — left sharpens, right softens, centre is unchanged");
      hardSlider.value = String(host.automorphHardness || 0);
      hardSlider.addEventListener("input", () => {
        view.automorphLiveHardness = parseInt(hardSlider.value, 10);
        hardLbl.textContent = String(view.automorphLiveHardness);
        rebuildISO();
      });
      hardSlider.addEventListener("change", () => host.onAutomorphHardness(parseInt(hardSlider.value, 10)));
      automorphGroup.appendChild(el("span", { class: "lv-lbl" }, t("Hardness")));
      automorphGroup.appendChild(hardSlider);
      automorphGroup.appendChild(hardLbl);
    }
    // Style — which of several distinct visual treatments paints the same
    // morphed ring (2026-09-07: "add a style pulldown to build more
    // morph concepts into the build, I can always remove them later").
    if (host.automorph && host.onAutomorphStyle) {
      const styleSel = document.createElement("select");
      styleSel.className = "lv-select";
      styleSel.title = t("Automorph's visual treatment");
      for (const [kind, label] of AUTOMORPH_STYLES) {
        const o = el("option", { value: kind }, label);
        if (kind === (host.automorphStyle || "glow")) o.selected = true;
        styleSel.appendChild(o);
      }
      styleSel.addEventListener("change", () => host.onAutomorphStyle(styleSel.value));
      automorphGroup.appendChild(el("span", { class: "lv-lbl" }, t("Style")));
      automorphGroup.appendChild(styleSel);
    }
    // Subtlety, 0-100 (2026-09-07: "a slider for subtlety, so you
    // can dial from objects looking full, to almost completely lost in
    // background... with shades, thinner lines"). Same live-preview-then-
    // persist pattern as the other two sliders.
    if (host.automorph && host.onAutomorphSubtlety) {
      const subLbl = el("span", { class: "lv-val", style: "min-width:34px" }, `${host.automorphSubtlety || 0}%`);
      const subSlider = document.createElement("input");
      subSlider.type = "range"; subSlider.min = "0"; subSlider.max = "100";
      subSlider.className = "lv-range";
      subSlider.style.width = "90px";
      subSlider.title = t("Subtlety — how much the aura fades toward the background");
      subSlider.value = String(host.automorphSubtlety || 0);
      subSlider.addEventListener("input", () => {
        view.automorphLiveSubtlety = parseInt(subSlider.value, 10);
        subLbl.textContent = `${view.automorphLiveSubtlety}%`;
        rebuildISO();
      });
      subSlider.addEventListener("change", () => host.onAutomorphSubtlety(parseInt(subSlider.value, 10)));
      automorphGroup.appendChild(el("span", { class: "lv-lbl" }, t("Subtlety")));
      automorphGroup.appendChild(subSlider);
      automorphGroup.appendChild(subLbl);
    }
    if (automorphGroup && automorphGroup.children.length) {
      if (V2) {
        const af = fold("automorph", t("Automorph tuning"));
        af.body.appendChild(automorphGroup);
        ctrlRow.appendChild(af.d);
      } else ctrlRow.appendChild(automorphGroup);
    }
  }
  if (!V2) ctrlRow.appendChild(groupLbl(t("Layout & view")));

  // Reset needs to put the focus control back too — see resetFocusCtl below.
  let resetFocusCtl = () => {};

  // Floor / Spacing / L-R are the other slider set — where the storeys sit,
  // not what's drawn on them — grouped in their own shaded pill for the
  // same reason Automorph's own three are (2026-09-09: "put sliders
  // in sets with a slight shading change to differentiate").
  const layoutGroup = el("span", { class: "lv-ctrlgroup" });

  // Floor focus slider
  if (sortedLevels.length > 1) {
    const focusLbl = el("span", { class: "lv-val", style: "min-width:80px" }, getFocusLbl(view.focusIdx));
    const focusSlider = document.createElement("input");
    focusSlider.type = "range"; focusSlider.min = "0"; focusSlider.max = String(isoPos.length - 1);
    focusSlider.className = "lv-range";
    focusSlider.style.width = "96px";
    focusSlider.value = String(view.focusIdx);
    focusSlider.addEventListener("input", () => {
      view.focusIdx = parseInt(focusSlider.value, 10);
      focusLbl.textContent = getFocusLbl(view.focusIdx);
      rebuildISO();
      // The floor chips below mirror the slider.
      for (const b of mapCard.querySelectorAll("button")) if (b._floorIdx !== undefined) b.classList.toggle("on", b._floorIdx === view.focusIdx);
    });
    layoutGroup.appendChild(el("span", { class: "lv-lbl" }, t("Floor")));
    layoutGroup.appendChild(focusSlider);
    layoutGroup.appendChild(focusLbl);
    resetFocusCtl = (idx = 0) => { focusSlider.value = String(idx); focusLbl.textContent = getFocusLbl(idx); };
  }

  // Floor gap slider
  const gapLbl = el("span", { class: "lv-val" }, String(view.floorGap));
  const gapSlider = document.createElement("input");
  // 60–340 matches the backend's clamp exactly. A wider slider silently stored
  // a different spacing than the one on screen.
  // The saved Overview spacing's range (ws_settings overview_iso_*: 60-420, ±520 since 2026-12-13, the Atlas's fit).
  gapSlider.type = "range"; gapSlider.min = "60"; gapSlider.max = "420"; gapSlider.step = "10";
  gapSlider.className = "lv-range";
  gapSlider.style.width = "78px";
  gapSlider.value = String(view.floorGap);
  gapSlider.addEventListener("input", () => {
    view.floorGap = parseInt(gapSlider.value, 10);
    if (WALL) view.fitByHand = true;
    gapLbl.textContent = String(view.floorGap);
    rebuildISO();
  });
  const gapName = el("span", { class: "lv-lbl" }, t("Spacing"));
  layoutGroup.appendChild(gapName);
  layoutGroup.appendChild(gapSlider);
  layoutGroup.appendChild(gapLbl);

  // L/R horizontal offset slider
  const horizLbl = el("span", { class: "lv-val" }, String(view.horizGap));
  const horizSlider = document.createElement("input");
  horizSlider.type = "range"; horizSlider.min = "-520"; horizSlider.max = "520"; horizSlider.step = "10";
  horizSlider.className = "lv-range";
  horizSlider.style.width = "78px";
  horizSlider.value = String(view.horizGap);
  horizSlider.addEventListener("input", () => {
    view.horizGap = parseInt(horizSlider.value, 10);
    if (WALL) view.fitByHand = true;
    horizLbl.textContent = String(view.horizGap);
    rebuildISO();
  });
  const horizName = el("span", { class: "lv-lbl" }, "L / R");
  layoutGroup.appendChild(horizName);
  layoutGroup.appendChild(horizSlider);
  layoutGroup.appendChild(horizLbl);
  // v2: set once when the floors are first stacked, so folded — and not on
  // the display panel at all: Save view writes EVERYONE's default, which
  // makes these setup controls, and setup lives in Mapping -> Atlas.
  const layoutFold = V2 && !DISPLAY ? fold("layout", t("Layout & view")) : null;
  const layoutTarget = layoutFold ? layoutFold.body : ctrlRow;
  if (!V2) { ctrlRow.appendChild(SEP()); ctrlRow.appendChild(layoutGroup); }
  else if (layoutFold) layoutFold.body.appendChild(layoutGroup);

  // Save / Reset view buttons + status label
  const saveLbl = el("span", { class: "lv-status" }, "");
  const saveBtn = el("button", { class: "lv-act", style: "margin-left:4px",
    onclick: async () => {
      // Live Aboard showing: its camera, kept in its Views.
      if (la3dDo(s => s.saveView())) { _ctl(host, "goto:save_view"); return; }
      // It saves the view every screen opens with: in the regrouped Atlas's This screen it says so and asks first (C-5).
      if (HOMES && !saveAsk.ask("save", t("Yes, save it for every screen"))) return;
      _ctl(host, "screen:save_view");
      saveBtn.disabled = true;
      try {
        await host.saveView();
        saveLbl.textContent = t("Saved ✓");
        setTimeout(() => { saveLbl.textContent = ""; }, 2000);
      } catch (e) { saveLbl.textContent = t("Error"); }
      saveBtn.disabled = false;
    },
  }, t("Save view"));
  const resetBtn = el("button", { class: "lv-act",
    onclick: async () => {
      // Live Aboard showing: the whole house.
      if (la3dDo(s => s.wholeHouse())) { _ctl(host, "goto:whole_house"); return; }
      // It saves the defaults as every screen's view (the Overview's and Mapping's too): two taps, as the preset bars.
      if (!resetAsk.ask("reset", t("Yes, reset it for every screen"))) return;
      _ctl(host, "screen:reset_view");
      view.floorGap = 150; view.horizGap = 0; view.focusIdx = 0; view.zoom = 1.0;
      view.fitByHand = false;
      gapSlider.value = "150"; gapLbl.textContent = "150";
      horizSlider.value = "0"; horizLbl.textContent = "0";
      resetFocusCtl();          // the map goes back to All floors — say so
      rebuildISO();
      resetBtn.disabled = true;
      try {
        await host.saveView();
        saveLbl.textContent = t("Reset ✓");
        setTimeout(() => { saveLbl.textContent = ""; resetBtn.disabled = false; }, 2000);
      } catch (e) { saveLbl.textContent = t("Not saved: {why}", { why: errorText(e) }); resetBtn.disabled = false; }
    },
  }, t("Reset view"));
  const resetAsk = twoTap(resetBtn, t("Reset view"));
  const saveAsk = twoTap(saveBtn, t("Save view"));
  if (!DISPLAY) {
    layoutTarget.appendChild(saveBtn);
    layoutTarget.appendChild(resetBtn);
    layoutTarget.appendChild(saveLbl);
  }
  if (layoutFold) ctrlRow.appendChild(layoutFold.d);
  // Spacing and L / R only stack the flat map's floors: while Live Aboard
  // shows they step aside, and Save / Reset view say what they do there.
  if (h3) {
    let la = false;
    la3dPaints.push(() => {
      const on = la3dOn();
      if (on === la) return;
      la = on;
      for (const n of [gapName, gapSlider, gapLbl, horizName, horizSlider, horizLbl]) n.style.display = on ? "none" : "";
      saveBtn.title = on ? t("Keep this view in Live Aboard's Views") : "";
      resetBtn.title = on ? t("Back to the whole house") : "";
      // There a press only moves the camera: a question left from the flat map goes.
      resetAsk.disarm();
    });
  }

  // Zoom controls — one segmented cluster rather than three loose buttons
  ctrlRow.appendChild(SEP());
  ctrlRow.appendChild(el("span", { class: "lv-lbl" }, t("Zoom")));
  // While Live Aboard shows they drive its camera: 100% is its whole-house
  // fit, and the middle says its zoom against that fit. One set of presses, the ⚙ drawer's and the regrouped
  // arrangement's map edge alike (zoomFit, zoomOut, zoomIn).
  const zoomMid = el("button", { title: t("Reset zoom"), onclick: zoomFit = () => {
    if (la3dDo(s => s.zoom("fit"))) return;
    // Edgecut on (the owner, 2026-11-24: moved, then Fit, and it forgot Edgecut): its own frame again, centred.
    if (edgecutOn()) { view.zoomByHand = false; view.edgecut = false; edgecut(); return; }
    view.zoom = 1.0; applyZoom(true);
  } }, zoomPct());
  zoomLbl = zoomMid;
  zoomMid.addEventListener("click", () => _ctl(host, "zoom_fit"));
  ctrlRow.appendChild(el("span", { class: "lv-zoomseg" }, [
    el("button", { title: t("Zoom out"), onclick: () => { _ctl(host, "zoom_out"); zoomOut(); } }, "−"),
    zoomMid,
    el("button", { title: t("Zoom in"), onclick: () => { _ctl(host, "zoom_in"); zoomIn(); } }, "+"),
  ]));
  if (h3) {
    la3dZoomLbl = zoomMid;
    let la = false;
    la3dPaints.push(() => {
      const s = la3dOn() ? la3dSlot() : null;
      if (!s && !la) return;
      la = !!s;
      zoomMid.textContent = s ? `${s.zoomPct()}%` : zoomPct();
      zoomMid.title = s ? t("The whole house") : t("Reset zoom");
    });
  }
  // The Map / 3D switch, right beside the zoom (only while the 3D house is on).
  if (h3) {
    // Why 3D cannot show, said in the page beside the greyed button (a
    // tooltip never shows on touch, and a disabled button takes no focus).
    // A tap on either tries once more (la3dRetry).
    const whyId = `la3d-why-${h3.slot}`;
    const whyEl = el("span", { id: whyId, "data-la3d-why": "", role: "note", onclick: () => la3dRetry(),
      style: "display:none;align-self:center;padding:0 8px;font-size:11px;line-height:1.25;opacity:.85;max-width:240px;white-space:normal;cursor:pointer" });
    const mapB = el("button", { onclick: () => { _ctl(host, "flat"); pick3d(false); } }, t("Map"));
    const d3B = el("button", { onclick: () => { _ctl(host, "3d"); if (!la3dWhyNot()) pick3d(true); else la3dRetry(); } }, t("Live Aboard"));
    ctrlRow.appendChild(el("span", { class: "lv-zoomseg", "data-la3d-switch": "" }, [mapB, d3B, whyEl]));
    // Its own help (Mapping only: the sidebar never sets host.helpBtn).
    if (host.helpBtn) ctrlRow.appendChild(host.helpBtn("aboard_3d", t("Help: Live Aboard")));
    la3dPaints.push(() => {
      const on = la3dOn(), why = la3dWhyNot(), lit = "background:rgba(82,183,136,.24);color:#e2e8f0";
      mapB.setAttribute("aria-pressed", String(!on)); mapB.style.cssText = h3.furnish === true ? "display:none" : on ? "" : lit;
      mapB.setAttribute("title", t("The flat map"));
      d3B.setAttribute("aria-pressed", String(on)); d3B.style.cssText = on ? lit : "";
      d3B.setAttribute("title", why || (la3dBasics() ? t("Live Aboard: your house in 3D, to turn, pan and zoom") : t("Live Aboard (experimental): your house in 3D, to turn, pan and zoom")));
      if (why) { d3B.setAttribute("aria-disabled", "true"); d3B.setAttribute("aria-describedby", whyId); d3B.style.opacity = "0.45"; }
      else { d3B.removeAttribute("aria-disabled"); d3B.removeAttribute("aria-describedby"); }
      whyEl.textContent = why;
      whyEl.style.display = why ? "inline-block" : "none";
    });
  }

  // Show furniture (Live Aboard on, the sidebar): each piece placed in Live
  // Aboard, faint on its floor, with its doors and windows; per browser.
  if (abFile) {
    const fb = el("button", { "data-lv-furniture": "", title: t("Show the furniture, doors and windows placed in Live Aboard on this map"),
      onclick: () => { try { localStorage.setItem(abFurnKey, abFurn() ? "0" : "1"); } catch (_) { /* kept for this card only */ } paintFb(); rebuildISO(); } }, t("Show furniture"));
    const paintFb = () => { const on = abFurn(); fb.setAttribute("aria-pressed", String(on)); fb.style.cssText = on ? "background:rgba(82,183,136,.24);color:#e2e8f0" : ""; };
    paintFb();
    ctrlRow.appendChild(el("span", { class: "lv-zoomseg" }, [fb]));
  }

  // 2026-09-09: "all sliders need a ? to bring up a card that
  // completely describes their function" — this row had none at all
  // (Overview's matching row does, via overview_3d_controls). Builder
  // only: the sidebar never sets host.helpBtn, since it never sets the
  // Automorph/Gap/Floor/L-R controls this card explains either.
  if (host.helpBtn) ctrlRow.appendChild(host.helpBtn("lights_build_controls", t("Help: build controls")));
  // Layout v2 is a trial ("let's try it, make it reversable") — one
  // click back to the classic layout, and one click forward again.
  // The Atlas's layout for the house's screens where the host offers the whole choice (Mapping, Pro: host.onAtlasLayout):
  // one choice with three values, the same three as Settings → Atlas → Atlas layout with the same names, and choosing one
  // saves both keys (editions.js atlasLayoutSave; review D-7, Choice 12). A host with only the old toggle: as ever.
  if (host.onAtlasLayout) {
    const sel = document.createElement("select");
    sel.className = "lv-select";
    sel.setAttribute("data-atlas-layout", "");
    sel.title = t("The Atlas's layout on the house's screens: the same choice as Settings → Atlas → Atlas layout");
    for (const [v, words] of [["classic", t("Classic")], ["rail", t("Icon rail")], ["homes", t("Regrouped (try it)")]]) sel.appendChild(el("option", { value: v }, words));
    sel.value = LAYOUTS.includes(host.atlasLayout) ? host.atlasLayout : "rail";
    sel.addEventListener("change", () => host.onAtlasLayout(sel.value));
    ctrlRow.appendChild(el("label", { class: "lv-lbl", style: "display:inline-flex;align-items:center;gap:6px" }, [t("Atlas layout"), sel]));
  } else if (host.onLayoutV2) {
    ctrlRow.appendChild(el("button", {
      class: "lv-act",
      title: V2 ? t("Go back to the classic Atlas layout") : t("Try the new Atlas layout — packed toolbar, the map fitted to the screen, the table beside it on a wide monitor"),
      onclick: () => host.onLayoutV2(!V2),
    }, V2 ? t("▦ Classic layout") : t("▦ New layout")));
  }

  mount(ctrlRow, "view");

  // Presets — a saved snapshot of the whole Showcase "look" bundle (Theme +
  // Automorph + Fit room/Isolux/Beacons/Codes/Untouched). 2026-09-10: "we now
  // have thousands of combinations in the mapping, lights setup, we need to
  // build a preset system... clearly separate from all other settings on
  // that tab." Deliberately its OWN box below the toolbar (see .lv-presetbar
  // in styles.css) rather than one more control folded into the row above —
  // applying a preset changes several unrelated settings at once, a bigger
  // action than any single toggle beside it, and it reads that way too.
  // Everyday panels (2026-09-11: "a small preset button in the lights
  // tab for quick changes") get quick-apply only — no Save/Delete, the same
  // read-only-for-modes line this card draws for showcase/automorph/etc.
  // elsewhere: editing the underlying looks stays in Mapping -> Lights.
  // A preset bar's press that was not done: said with its reason, long enough to read, and counted for the opt-in
  // report (through the host's telemetry, as the scene row's counts: closed words, never a name).
  const barRefused = (say, what, text) => { sceneCount(`preset_bar:refused:${what}`); say(text, 9000); };
  // A bar's Set, Save current or Delete through the host (host.presetCall only sends it): one rule for both pages. The
  // host takes the server's list and draws the page again only from an answer that carries it (host.presetsStored);
  // a refusal draws nothing, so the bar, the typed name and an armed "Yes, replace it" stay as they are.
  const presetVia = (status, msg, kept) => status.run(() => presetStore(status.say, host.presetCall, msg, kept)).then((r) => {
    if (r.settings && typeof host.presetsStored === "function") host.presetsStored(r.settings);
    return r;
  });
  const presetBars = [];
  if (host.showcase && (host.lookValues || host.onApplyPreset)) {
    const presets = host.showcasePresets || [];
    const presetBar = el("div", { class: "lv-presetbar" });
    presetBar.appendChild(el("span", { class: "lv-lbl" }, t("Presets")));

    const presetSel = document.createElement("select");
    presetSel.className = "lv-select";
    presetSel.title = t("A saved combination of Theme, Automorph, the other Showcase controls, and the Floor / Spacing / L-R layout");
    // "▾" in the option text, because this select and the name box beside it
    // are styled as the same dark pill (lv-select / lv-preset-name) and read
    // as two typing fields — 2026-09-16: "you are asking for typing in
    // two places, one works, other not". The one that "didn't" was this
    // dropdown eating keystrokes. The chevron says which is which.
    presetSel.appendChild(el("option", { value: "" }, presets.length ? t("▾ Choose a saved look") : t("▾ No saved looks yet")));
    for (const p of presets) presetSel.appendChild(el("option", { value: p.name }, p.name));
    presetBar.appendChild(presetSel);

    const presetStatus = barStatus(el, view, "look");
    const flashPreset = presetStatus.say;

    const lookApply = el("button", {
      class: "lv-act primary",
      title: t("Apply this preset's Theme, Automorph, other Showcase settings and layout (Floor / Spacing / L-R)"),
    }, t("Apply"));
    // One tap (a quick button, 2026-09-11): another look undoes it. What the server answered is said. In the regrouped
    // Atlas it sits in This screen, whose lines change this screen only: there it says it is the whole house's and asks
    // first (review C-5).
    const lookAsk = twoTap(lookApply, t("Apply"));
    lookApply.addEventListener("click", async () => {
      const p = presets.find((x) => x.name === presetSel.value);
      if (!p) { flashPreset(t("Pick a preset first")); return; }
      if (HOMES && !lookAsk.ask(p.name, t("Yes, change the house's look"))) return;
      _ctl(host, "screen:look");
      const r = await presetStatus.run(() => presetStore(flashPreset, host.onApplyPreset, p.values, () => true));
      if (r.stored) flashPreset(t("Applied ✓"));
      else barRefused(flashPreset, "look_apply", t("Not applied: {why}", { why: r.why }));
    });
    presetBar.appendChild(lookApply);

    // Save current and Delete change one look in the list as the server holds it now (host.presetCall), with this
    // screen's look as it is (host.lookValues): Mapping's.
    if (host.lookValues && host.presetCall) {
      const nameInput = document.createElement("input");
      nameInput.type = "text";
      nameInput.className = "lv-preset-name";
      nameInput.placeholder = t("Type a name to save as…");
      nameInput.maxLength = 60;
      presetBar.appendChild(nameInput);

      const lookSave = el("button", {
        class: "lv-act",
        title: t("Save the current Theme, Automorph, other Showcase settings and layout (Floor / Spacing / L-R) under this name — overwrites a saved look with the same name"),
      }, t("Save current"));
      // A name already saved is overwritten: two taps then.
      const lookSaveAsk = twoTap(lookSave, t("Save current"));
      lookSave.addEventListener("click", async () => {
        if (presetStatus.busy()) return;
        const name = nameInput.value.trim();
        if (!name) { flashPreset(t("Type a name first")); return; }
        let replace = false;
        if (presets.some((x) => x.name === name) || lookSaveAsk.armed(name)) {
          if (!lookSaveAsk.ask(name, t("Yes, replace it"))) return;
          replace = true;
        }
        const r = await presetVia(presetStatus,
          { type: "padspan_ha/preset_save", kind: "look", name, values: host.lookValues(), replace },
          (st) => (st.lights_showcase_presets || []).some((x) => x && x.name === name));
        if (r.code === "preset_exists") { lookSaveAsk.ask(name, t("Yes, replace it")); flashPreset(r.why, 9000); return; }
        if (!r.stored) { barRefused(flashPreset, "look_save", t("Not saved: {why}", { why: r.why })); return; }
        nameInput.value = "";
        flashPreset(t("Saved ✓"));
      });
      presetStatus.paint((on) => { lookSave.disabled = on; });
      presetBar.appendChild(lookSave);

      const delBtn = el("button", { class: "lv-act", title: t("Delete the selected preset") }, t("Delete"));
      const delAsk = twoTap(delBtn, t("Delete"));
      const delPaint = () => { delBtn.disabled = presetStatus.busy() || !presetSel.value; };
      delBtn.addEventListener("click", async () => {
        if (!presetSel.value || presetStatus.busy()) return;
        const name = presetSel.value;
        if (!delAsk.ask(name, t("Yes, delete it"))) return;
        const r = await presetVia(presetStatus,
          { type: "padspan_ha/preset_delete", kind: "look", name },
          (st) => Array.isArray(st.lights_showcase_presets) && !st.lights_showcase_presets.some((x) => x && x.name === name));
        if (r.stored) flashPreset(t("Deleted"));
        else barRefused(flashPreset, "look_delete", t("Not deleted: {why}", { why: r.why }));
      });
      presetSel.addEventListener("change", () => { delPaint(); delAsk.disarm(); });
      presetStatus.paint(delPaint);
      presetBar.appendChild(delBtn);
    }
    presetSel.addEventListener("change", () => { lookAsk.disarm(); if (!presetStatus.busy()) flashPreset("", 0); });
    presetBar.appendChild(presetStatus.node);

    presetBars.push({ key: "look", label: t("Look"), node: presetBar });
  }

  // Whole House Presets — its own box, like the Showcase Presets bar above,
  // but about the HOUSE rather than the map's look, so it shows whether or
  // not Showcase is on. Apply changes every light and fan at once, so it is
  // a two-click confirm (the same pattern as the flood Reset and untag).
  // PadSpan Pro's and the Vacation Mode & presets add-on's (hostAddon).
  if (host.onWholeHouseApply && hostAddon(host, "vacation")) {
    const whp = host.wholeHousePresets || [];
    const whBar = el("div", { class: "lv-presetbar" });
    whBar.appendChild(el("span", { class: "lv-lbl" }, t("Whole house")));
    const whSel = document.createElement("select");
    whSel.className = "lv-select";
    whSel.title = t("A saved state of every light and fan in the house — on/off, brightness, colour, effect, speed");
    // Vacation Mode (2026-09-21: "a permanent option, vacation") — a
    // fixed entry, always first, never deleted: it isn't a saved snapshot
    // like everything else in this list, it turns on the ongoing
    // average-day pattern from vacation_mode.py until disabled (from the
    // banner — see panel.js's _updateVacationBanner). Reserved value, never
    // a real preset name (60-char cap, plain text — can't collide).
    const VACATION_VALUE = "__vacation__";
    if (host.onVacationModeEnable) {
      whSel.appendChild(el("option", { value: VACATION_VALUE }, t("🌴 Vacation Mode")));
    }
    whSel.appendChild(el("option", { value: "" }, whp.length ? t("▾ Choose a whole house preset") : t("▾ No whole house presets yet")));
    for (const p of whp) whSel.appendChild(el("option", { value: p.name }, `${p.name} (${Object.keys(p.entities || {}).length})`));
    whBar.appendChild(whSel);
    const whStatus = barStatus(el, view, "house");
    const whFlash = whStatus.say;

    const whApply = el("button", { class: "lv-act primary", title: t("Put every light and fan back the way this preset remembers it — including turning OFF what was off") }, t("Apply"));
    // The "Yes, …" goes back to Apply after WH_ARM_MS untouched: the sidebar
    // keeps this card between polls (host.keepCard), and a confirm left armed
    // on a wall screen must not wait hours for one stray tap.
    const whApplyAsk = twoTap(whApply, t("Apply"));
    // Vacation Mode on, the one way (Apply with 🌴 picked, and the regrouped Atlas's Scenes → Turn on): two taps, the
    // bar's "Switching…" while it waits, and what the server answered, in the bar's own line.
    const vacationOn = async (ask) => {
      if (!ask.ask(VACATION_VALUE, t("Yes, turn on Vacation Mode"))) return;
      _ctl(host, "vacation");
      let ok = false, why = null;
      try { ok = await barWait(whFlash, () => host.onVacationModeEnable()); } catch (e) { why = errorText(e); }
      if (ok) whFlash(t("Vacation Mode on ✓"), 4000);
      else barRefused(whFlash, "vacation", t("Vacation Mode not turned on: {why}", { why: why || errorText(null) }));
    };
    whApply.addEventListener("click", async () => {
      if (whSel.value === VACATION_VALUE) { await vacationOn(whApplyAsk); return; }
      const p = whp.find((x) => x.name === whSel.value);
      if (!p) { whFlash(t("Pick a preset first")); return; }
      if (!whApplyAsk.ask(p.name, t("Yes, change the whole house"))) return;
      _ctl(host, "scene_apply");
      let r = null, why = null;
      try { r = await barWait(whFlash, () => host.onWholeHouseApply(p)); } catch (e) { why = errorText(e); }
      if (r) whFlash(wholeHouseText(r), (r.problems || []).length ? 8000 : 4000);
      else barRefused(whFlash, "apply", t("Not applied: {why}", { why: why || errorText(null) }));
    });
    // Another preset picked: the last press's line goes (not the one of a press still on its way).
    whSel.addEventListener("change", () => { whApplyAsk.disarm(); if (!whStatus.busy()) whFlash("", 0); });
    whBar.appendChild(whApply);
    if (host.onVacationOptions) {
      const whVacOpts = el("button", { class: "lv-act", title: t("Vacation Mode's options: after dark, end date, pause while someone is home, bedtime, longest on, most at once, evening lights, preview") }, t("Options"));
      const showOpts = () => { whVacOpts.style.display = whSel.value === VACATION_VALUE ? "" : "none"; };
      whVacOpts.addEventListener("click", () => _vacOptsToggle(host, true, mapCard));
      whSel.addEventListener("change", showOpts);
      showOpts();
      whBar.appendChild(whVacOpts);
    }

    // Set and Delete change one preset in the list as the server holds it now, through the host (host.presetCall:
    // padspan_ha/preset_save or preset_delete, its answer returned). Set remembers the lights and fans THIS map drew
    // (host.lightsByEid), as they are at the press (host.liveStates): one capture for both pages.
    if (host.presetCall) {
      const whName = document.createElement("input");
      whName.type = "text";
      whName.className = "lv-preset-name";
      whName.placeholder = t("Type a name to set…");
      whName.maxLength = 60;
      whBar.appendChild(whName);
      const whSet = el("button", {
        class: "lv-act",
        title: t("Remember how every light and fan is set right now, under this name — overwrites a preset with the same name"),
      }, t("Set"));
      const whSetAsk = twoTap(whSet, t("Set"));
      whSet.addEventListener("click", async () => {
        if (whStatus.busy()) return;
        const name = whName.value.trim();
        if (!name) { whFlash(t("Type a name first")); return; }
        const cap = captureWholeHouse(Object.values(host.lightsByEid || {}), host.liveStates ? host.liveStates() : {});
        if (!cap.count) {
          whSetAsk.disarm();
          sceneCount("preset_bar:set_empty");
          whFlash(t("Nothing saved: no light or fan could be read right now"), 9000);
          return;
        }
        // Replacing a saved preset asks, and says how many lights can't be read now (they would be left out).
        const ask = cap.skipped ? t("Yes, replace it ({n} unavailable)", { n: cap.skipped }) : t("Yes, replace it");
        let replace = false;
        if ((host.wholeHousePresets || []).some((x) => x.name === name) || whSetAsk.armed(name)) {
          if (!whSetAsk.ask(name, ask)) return;
          replace = true;
        }
        _ctl(host, "scene_save");
        // The card the save draws next types no name in again (the scene row's ✎ left it on the view).
        view.whPick = null;
        const r = await presetVia(whStatus,
          { type: "padspan_ha/preset_save", kind: "whole_house", name, entities: cap.entities, replace },
          (st) => (st.whole_house_presets || []).some((x) => x && x.name === name && Object.keys(x.entities || {}).length));
        // Another screen saved this name meanwhile: the server says so, and the next tap replaces it.
        if (r.code === "preset_exists") { whSetAsk.ask(name, ask); whFlash(r.why, 9000); return; }
        if (!r.stored) { barRefused(whFlash, "set", t("Not saved: {why}", { why: r.why })); return; }
        const kept = r.settings.whole_house_presets.find((x) => x && x.name === name);
        whName.value = "";
        // More lights and fans than a preset holds: the server kept the first ones, and the bar says so.
        const told = r.trimmed ? t("Set ✓ — saved the first {n} of {of} devices", { n: r.trimmed.kept, of: r.trimmed.of })
          : t("Set ✓ — {n} devices", { n: Object.keys(kept.entities).length });
        whFlash(told + (cap.skipped ? ", " + t("{n} unavailable", { n: cap.skipped }) : ""), r.trimmed ? 9000 : 4000);
      });
      whStatus.paint((on) => { whSet.disabled = on; });
      whBar.appendChild(whSet);

      const whDel = el("button", { class: "lv-act", title: t("Delete the selected whole house preset") }, t("Delete"));
      const whDelAsk = twoTap(whDel, t("Delete"));
      const whDelPaint = () => { whDel.disabled = whStatus.busy() || !whSel.value || whSel.value === VACATION_VALUE; };
      whDel.addEventListener("click", async () => {
        const name = whSel.value;
        if (!name || name === VACATION_VALUE || whStatus.busy()) return;
        if (!whDelAsk.ask(name, t("Yes, delete it"))) return;
        _ctl(host, "scene_delete");
        const r = await presetVia(whStatus,
          { type: "padspan_ha/preset_delete", kind: "whole_house", name },
          (st) => Array.isArray(st.whole_house_presets) && !st.whole_house_presets.some((x) => x && x.name === name));
        if (r.stored) whFlash(t("Deleted"));
        else barRefused(whFlash, "delete", t("Not deleted: {why}", { why: r.why }));
      });
      whSel.addEventListener("change", () => { whDelPaint(); whDelAsk.disarm(); });
      whStatus.paint(whDelPaint);
      whBar.appendChild(whDel);
    }
    whBar.appendChild(whStatus.node);
    presetBars.push({ key: "house", label: t("Whole house"), node: whBar, vacationOn: host.onVacationModeEnable ? vacationOn : null });
    // A preset's ✎ on the scene row: this bar, that preset chosen and its
    // name typed in, so Set keeps the house as it is now under it.
    // Kept on the view (view.whPick) for the card the open drawer builds next.
    const whPicked = (name, said) => {
      if (!whp.some((x) => x.name === name)) return false;
      whSel.value = name;
      whSel.dispatchEvent(new Event("change"));
      view.whPick = name;
      const nameIn = whBar.querySelector("input.lv-preset-name");
      if (nameIn) nameIn.value = name;
      if (said) whFlash(t("Set the lights as you want them, then Set to keep them under this name"), 9000);
      return true;
    };
    whSel.addEventListener("change", () => { if (whSel.value !== view.whPick) view.whPick = null; });
    if (view.whPick) whPicked(view.whPick, true);
    whFocus = (name) => {
      if (!whPicked(name, true)) return false;
      if (!DISPLAY && whBar.scrollIntoView) whBar.scrollIntoView({ block: "nearest" });
      return true;
    };
  }
  // Classic: each bar is its own full-width row. v2 with both present:
  // ONE row, side by side — Look on the left, Whole house on the right
  // (2026-09-22: "presets and whole house should share a row, one
  // to the left, one to the right"). An earlier cut of this switched
  // between them with a tab instead of showing both at once, trading a
  // row of vertical space for having to click to see the other bar —
  // wrong tradeoff when the actual goal was using LESS vertical space,
  // not hiding a whole bar.
  if (V2 && presetBars.length === 2) {
    const row = el("div", { class: "lv-presetrow" });
    for (const b of presetBars) row.appendChild(b.node);
    mount(row, "presets");
  } else {
    for (const b of presetBars) mount(b.node, "presets");
  }

  // ── Layers + navigation bar ─────────────────────────────────────────────
  // Separate from the view-shaping toolbar above: this row is about WHAT you
  // are looking at (which device classes, which storey), not how it is drawn.
  // Class chips dim the other classes rather than removing them. Floor chips
  // are the thumb-reach floor switcher — each carries an activity dot (how
  // many devices are on / sensors tripped up there) — and each floor keeps
  // its own camera (zoom + scroll), restored when you come back to it.
  let allLights = Object.values(host.lightsByEid || {});
  // A floor shown (the ☰ drawer's floor chips, the classic layer row, the regrouped arrangement's floor picker): each
  // floor keeps its own camera (zoom + scroll) for the visit, restored when it is shown again; `chips`: the buttons
  // marked with it (each button carrying its _floorIdx).
  const floorPick = (idx, chips = mapCard) => {
    // Per-floor camera: remember where this storey was left, restore the
    // next one's if it has been visited.
    view.cameras = view.cameras || {};
    view.cameras[view.focusIdx] = { zoom: view.zoom, sl: isoDiv.scrollLeft, st: isoDiv.scrollTop };
    view.focusIdx = idx;
    const cam = view.cameras[idx];
    if (cam) view.zoom = cam.zoom;
    resetFocusCtl(view.focusIdx);
    rebuildISO();
    if (cam) { isoDiv.scrollLeft = cam.sl; isoDiv.scrollTop = cam.st; }
    for (const b of chips.querySelectorAll("button")) if (b._floorIdx !== undefined) b.classList.toggle("on", b._floorIdx === idx);
  };
  // The Find active press (one, wherever it is): to the first device doing something, a tripped sensor first, then a
  // lit light; in Live Aboard the camera flies there.
  const findActive = () => {
    const pick = allLights.find(l => l.isMotion && l.state === "on") || allLights.find(l => l.state === "on");
    if (!pick) { if (host.toast) host.toast(t("Nothing is on")); return; }
    if (la3dDo(s => s.findDevice(pick.entity_id))) return;
    const g = isoDiv.querySelector(`.lhex[data-eid="${CSS.escape(String(pick.entity_id))}"]`);
    const svg = isoDiv.querySelector("svg");
    // A floor drawn alone: what is on may be on a floor that isn't drawn.
    if (!g && svg && view.focusIdx && host.toast) host.toast(t("It is on another floor: choose All to see it"));
    if (!g || !svg || !g.getBoundingClientRect) return;
    const gr = g.getBoundingClientRect(), sr = isoDiv.getBoundingClientRect();
    isoDiv.scrollLeft += (gr.left + gr.width / 2) - (sr.left + sr.width / 2);
    isoDiv.scrollTop += (gr.top + gr.height / 2) - (sr.top + sr.height / 2);
  };
  // The heatmap chip: offered for the kinds this house has a sensor of,
  // cycling Off → Temperature → Humidity → CO₂ → Off.
  const heatKindsOf = (h, all) => (h.onHeatmap ? [
    all.some(l => l.isTemp) && "temp",
    all.some(l => l.isHumidity) && "humidity",
    all.some(l => l.isAir && l.device_class === "carbon_dioxide") && "co2",
  ].filter(Boolean) : []);
  const heatKinds = heatKindsOf(host, allLights);
  // The device classes this house has, as chips (☰'s and the classic layer row's, the regrouped arrangement's Show only
  // one kind): each with its count and title; the lit one pressed again is All. [] where the host has no filter.
  const classChips = () => {
    if (!host.onClassFilter) return [];
    const present = new Set(allLights.map(l => lightClassOf(l)));
    const cur = host.classFilter || "all";
    return lightClasses().filter(([cls]) => cls === "all" || present.has(cls)).map(([cls, label]) => ({
      cls, label, on: cur === cls,
      n: cls === "all" ? allLights.length : allLights.filter(l => lightClassOf(l) === cls).length,
      // i18n context: homes
      title: cls === "all" ? t("Every device class") : t("Show {what} — the rest dim and stop taking taps", { what: LIGHT_CLASS_LOWER[cls]() }),
      // i18n context: -
      pick: () => { const to = cls === cur && cls !== "all" ? "all" : cls; _ctl(host, `kind:${to}`); host.onClassFilter(to); },
    }));
  };
  // Each floor, bottom first (the floor chips', the regrouped arrangement's floor picker): its place among the focus
  // positions (idx), its name (the one the slider names: floorIdAtLevel; matching x.level gave "L1 · 0 on" on a real
  // install, review round 13) and what is on and moving there.
  const floorList = () => sortedLevels.map((z) => {
    const fid = floorIdAtLevel(_frame, host.model, floors, z);
    const f = fid ? floors.find(x => String(x.id) === fid) : null;
    const agg = fid ? floorAggregate(allLights, host.model, floorIdsOnSlab(_frame, host.model, floors, z))
      : { lightsOn: 0, fansOn: 0, motionActive: 0 };
    return { z, idx: isoPos.findIndex(p => p === z), name: floorNameAtLevel(_frame, host.model, floors, z) || (f ? (f.name || `L${z}`) : `L${z}`),
             on: agg.lightsOn + agg.fansOn, motion: agg.motionActive };
  });
  // Built as one part (a kept card builds it again when what it shows
  // changed: the key is everything its el() calls made).
  const layerBar = () => {
    const notes = [], el = _noting(host.el, notes);
    const SEP = () => el("span", { class: "lv-sep" }, "");
    const bar = el("div", { class: "lv-layerbar" });
    if (heatKinds.length) {
      const cur = heatKinds.includes(host.heatmap) ? host.heatmap : null;
      const LBL = { temp: t("Temperature"), humidity: t("Humidity"), co2: t("CO₂") };
      bar.appendChild(el("button", {
        class: "lv-chipbtn" + (cur ? " on" : ""),
        title: t("Heatmap — temperature, humidity or CO₂ across each room, between the placed sensors (a room's own sensors at its centre where none is placed). Tap to cycle."),
        onclick: () => { _ctl(host, "heatmap"); host.onHeatmap(heatKinds[heatKinds.indexOf(cur) + 1] || null); },
      }, [cur ? "♨ " + LBL[cur] : t("♨ Heatmap")]));
      if (host.onClassFilter || sortedLevels.length > 1) bar.appendChild(SEP());
    }
    for (const c of classChips()) {
      bar.appendChild(el("button", { class: "lv-chipbtn" + (c.on ? " on" : ""), title: c.title, onclick: c.pick },
        [c.label, el("span", { class: "lv-chipn" }, String(c.n))]));
    }
    if (sortedLevels.length > 1) {
      if (host.onClassFilter) bar.appendChild(SEP());
      const switchTo = (idx) => {
        _ctl(host, idx ? "floor" : "floor_all");
        floorPick(idx, bar);
      };
      const mk = (label, idx, act) => {
        const b = el("button", {
          class: "lv-chipbtn floor" + (view.focusIdx === idx ? " on" : ""),
          title: idx === 0 ? t("Every floor") : t("Only this floor") + " · " + t("{n} on", { n: act.on }) + (act.motion ? " · " + t("{n} motion", { n: act.motion }) : ""),
          onclick: () => switchTo(idx),
        }, [label]);
        b._floorIdx = idx;
        if (act && (act.on || act.motion)) b.appendChild(el("span", { class: "lv-dot" + (act.motion ? " motion" : "") }, act.on ? String(act.on) : ""));
        return b;
      };
      bar.appendChild(mk("All", 0, null));
      for (const F of floorList()) bar.appendChild(mk(F.name, F.idx, { on: F.on, motion: F.motion }));
      // Find active — scroll the drawing to the first device that is doing
      // something (a tripped sensor first, then a lit light).
      bar.appendChild(el("button", { class: "lv-act", title: t("Scroll to the first tripped sensor or lit light"),
        onclick: () => { _ctl(host, "goto:find_active"); findActive(); } }, t("◎ Find active")));
    }
    return { node: bar, key: JSON.stringify(notes) };
  };
  let layer = null;
  if (host.onClassFilter || sortedLevels.length > 1 || heatKinds.length) {
    layer = layerBar();
    mount(layer.node, "layers");
  }

  // 2026-09-16 live finding: the sticky toolbar (host.stickyToolbar, above)
  // is a SIBLING of isoDiv, not a child of it — position:sticky pins it to
  // the top of whatever scrolls, which on this tab is the outer page, not
  // isoDiv's own internal pan/zoom scroll. So scrolling the PAGE (not
  // panning the map) can bring the map's markers up underneath the
  // toolbar's own opaque backdrop — which exists specifically so scrolled
  // content never shows through it (see its own CSS comment), so a marker
  // there isn't just unreachable, it is genuinely hidden, not merely
  // mis-hit. Live reproduction: 3 of 5 sampled markers near the top of the
  // stage resolved to the toolbar itself at their own drawn centre.
  // A spacer sized to the toolbar's REAL rendered height (ResizeObserver,
  // not a guessed constant — the row wraps to a different number of lines
  // depending on viewport width and which panels are open) reserves that
  // space instead, so the map's own content never starts high enough to
  // reach that band in the first place. Sidebar host (stickyToolbar unset)
  // gets no spacer — it never had the overlap to begin with.
  if (host.stickyToolbar) {
    const spacer = el("div", { style: "flex:0 0 auto" });
    mapCard.appendChild(spacer);
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => {
        spacer.style.height = ctrlRow.getBoundingClientRect().height + "px";
      });
      ro.observe(ctrlRow);
    } else {
      // No ResizeObserver (very old WebView) — a one-shot measurement
      // after layout settles beats no protection at all, even though it
      // won't track a later reflow (a window resize, say).
      setTimeout(() => { spacer.style.height = ctrlRow.getBoundingClientRect().height + "px"; }, 0);
    }
  }
  // The flat Map's lines of this screen's list (live_aboard_show.js flatMenu): the ⋯ list's in the rail layout, Layers'
  // and This screen's in the regrouped arrangement, one set of options for both.
  // Review 2026-11-11: its buttons go where the 3D look's go (live_aboard_show.js goShow), shown only where they
  // can; a line is offered only where it can do something (lights to tap, floors to fade), as the 3D list's are.
  const flatSlot = host.screen && host.screen.slot;
  const flatOpts = (M) => {
    const sc = () => (sceneRow && host.scenes ? scenesNow() : null), hp = host.house3d || {};
    const canGo = (where) => (where === "scene_new" || where === "audio_setup" || hp.admin === true) && M.canGoTo(where, hp.goTo, sc(), audioSetup());
    const tapLights = () => Object.keys((host.model && host.model.light_positions_m) || {}).some(eid => isTapLight(eid, (host.lightsByEid || {})[eid]));
    return { prefs: _laPrefs, slot: flatSlot,
      lines: () => ["light_taps", "other_floors", "edgecut", "puzzle", ...(host.roomControls ? ["room_controls"] : []), ...(host.roomLines || []), ...(scanLoad ? ["scan_furniture"] : []), ...(sc() ? ["scenes"] : [])],
      ready: () => {
        const s = sc(), out = {};
        if (s && !s.tiles.length) out.scenes = M.setupLine("scenes", s.admin, typeof s.add === "function", null, s.kiosk);
        if (!tapLights()) out.light_taps = M.setupLine("light_taps", hp.admin === true, typeof hp.goTo === "function", null, hp.kiosk === true);
        if (sortedLevels.length < 2) out.other_floors = M.setupLine("other_floors", hp.admin === true, false, t("This house has one floor: there is nothing to fade."));
        // Ripple's links while ticked (asked for only then), where none can be drawn: why, and the way to place the
        // switches, said under the line, which stays ticked to untick (a note): unticked, they are no longer asked.
        if (rippleOn() && host.ripple.why()) out.ripple_links = { ...M.setupLine("ripple_links", hp.admin === true, typeof hp.goTo === "function", host.ripple.why(), hp.kiosk === true), note: true };
        return out;
      },
      canGo,
      go: (where) => { if (canGo(where)) M.goShow(where, hp.goTo, sc(), audioSetup()); },
      count: (name) => {
        const tell = h3 && typeof h3.telemetry === "function" ? h3.telemetry : host.scenes && host.scenes.telemetry;
        try { if (typeof tell === "function") tell(name); } catch (_) { /* the report is never the error */ }
      },
      // A tap reads its line when it lands; the floors and the scene row are drawn again.
      changed: (key) => { if (key === "light_taps") { if (typeof host.onShowLine === "function") host.onShowLine(key); return; }
        // The Test emergency lighting button is the panel's (lights_panel.js _emergencyOverlay): drawn again there at once.
        if (key === "emergency_button") { if (typeof host.onShowLine === "function") host.onShowLine(key); return; }
        // Back to house defaults: the panel draws it again once this map has been drawn again.
        if (key === null && typeof host.onShowLine === "function") setTimeout(() => host.onShowLine("emergency_button"), 0);
        // Edgecut ticked: the hand's zoom is let go (the drawing below fits it; unticked, it goes back to the whole house).
        if ((key === "edgecut" || key === null) && edgecutOn()) view.zoomByHand = false;
        // Puzzle pieces ticked or unticked: the whole house at 100%, the pieces drawn (or the stack again) below.
        if (key === "puzzle" || key === null) { view.zoomByHand = false; view.zoom = 1; view.wallCut = false; }
        // Room controls ticked with nothing matched yet: the matching card opens for an administrator.
        if (key === "room_controls" && host.roomControls) host.roomControls.switched(roomControlsOn());
        // "Furniture from scans" ticked: its reader is fetched now, and the map drawn again when it arrives.
        if (key === "scan_furniture" && scanOn()) { _abRedraw.set(abSlot, () => rebuildISO()); _abLoad(); }
        // The robot's card comes or goes at once (and the visitors', the regrouped arrangement's line).
        if (key === "robot_vacuum" || key === "robot_button" || key === null) robotMount();
        if (HOMES && (key === "visitors" || key === null)) visitorsMount();
        if (sceneRow) sceneRow.update(scenesFlat()); rebuildISO(); } };
  };
  if (DISPLAY && !HOMES) {
    // The slim rail — the only thing allowed beside the house map. Each icon
    // opens its bar OVER the map; tapping the map (or the icon again) puts
    // it away. view.drawer / view.railHidden live on the persistent view
    // object, so the 5s re-render neither closes an open drawer nor brings
    // a hidden rail back.
    const rail = el("div", { class: "lv-rail" + (view.railHidden ? " hidden" : "") });
    const drawerBtns = [];
    // Escape puts an open drawer away too (dialog_keys.js), and the focus goes back to its rail button. Held again
    // for the drawer of a card the poll built anew (view._drawerKeys outlives the card), in the same place among the
    // cards open, without taking the focus.
    const holdDrawer = (take) => {
      const d = view.drawer && drawers[view.drawer];
      if (!d || !KEYS) return;
      const name = view.drawer, before = view._drawerKeys;
      view._drawerKeys = _holdKeys(d, { close: () => { if (view.drawer === name) setDrawer(name); }, open: () => view.drawer === name && d.isConnected,
        take, ...(take ? {} : { swap: before }) });
    };
    const dropDrawer = (restore) => { const r = view._drawerKeys; view._drawerKeys = null; if (r) r(restore); };
    const setDrawer = (name, byHand = false) => {
      view.drawer = view.drawer === name ? null : name;
      for (const k of Object.keys(drawers)) drawers[k].classList.toggle("open", k === view.drawer);
      for (const b of drawerBtns) b.classList.toggle("on", b._drawer === view.drawer);
      if (view.drawer) {
        dropDrawer(false);
        holdDrawer(byHand);
        // Which drawer is opened (the opt-in report, telemetry.py ATLAS_RAIL_EVENTS): a press on its rail button only.
        if (byHand && typeof host.count === "function") host.count(`atlas_rail:${view.drawer}`);
      } else dropDrawer(true);
    };
    openDrawer = (name) => { if (drawers[name] && view.drawer !== name) setDrawer(name); return !!drawers[name]; };
    // Each rail button says what it is under its icon, always (UI review 2026-12-24: names in a tip only never show on
    // a touch screen); its title and label stay as they were.
    const railFace = (b, icon, word) => {
      b.replaceChildren(el("span", { class: "lv-railicon", "aria-hidden": "true" }, icon), el("span", { class: "lv-railword" }, word));
      return b;
    };
    const railBtn = (icon, word, title, onclick) => railFace(el("button", { class: "lv-railbtn", type: "button", title, "aria-label": title, onclick }), icon, word);
    for (const [name, icon, word, title] of [["layers", "☰", t("Filter"), t("Floors and device types")],
                                              ["presets", "★", t("Presets"), t("Presets — looks and whole house")],
                                              ["view", "⚙", t("View"), t("Zoom and view options")]]) {
      if (!drawers[name]) continue;
      const b = railBtn(icon, word, title, () => setDrawer(name, true));
      b._drawer = name;
      if (view.drawer === name) b.classList.add("on");
      drawerBtns.push(b);
      rail.appendChild(b);
    }
    if (view.drawer) holdDrawer(false);
    for (const a of host.railActions || []) rail.appendChild(railBtn(a.icon, a.word || "", a.title, a.onclick));
    // The Map / 3D switch in the rail (the 3D house only): lit while 3D shows.
    if (h3) {
      // Greyed when 3D cannot show: a tap opens the view drawer, where the
      // switch says why in the page; tapped again, it tries once more.
      const b3 = railBtn("🏠", t("Live Aboard"), "", () => {
        if (!la3dWhyNot()) { _ctl(host, la3dOn() ? "flat" : "3d"); pick3d(!la3dOn()); }
        else if (drawers.view && view.drawer !== "view") setDrawer("view", true);
        else { _ctl(host, "3d"); la3dRetry(); }
      });
      b3.setAttribute("data-la3d-switch", "");
      rail.appendChild(b3);
      la3dPaints.push(() => {
        const on = la3dOn(), why = la3dWhyNot();
        b3.classList.toggle("on", on); b3.style.opacity = why ? "0.45" : "";
        if (why) b3.setAttribute("aria-disabled", "true"); else b3.removeAttribute("aria-disabled");
        const title = why || (on ? t("Back to the flat map") : la3dBasics() ? t("Live Aboard") : t("Live Aboard (experimental)"));
        b3.setAttribute("title", title); b3.setAttribute("aria-label", title);
        // Its word is where it takes you: the 3D house from the flat map, the flat map from 3D.
        const word = b3.querySelector(".lv-railword"), want = on ? t("Map") : t("Live Aboard");
        if (word && word.textContent !== want) word.textContent = want;
      });
      la3dCloseDrawer = () => { if (view.drawer) setDrawer(view.drawer); };
    }
    // ⋯ "Show on this screen" on the Atlas tab and its walls (host.screen):
    // the 3D look's own list (live_aboard_show.js flatMenu) with the lines the
    // flat Map honours, drawn after ‹ (order) so nothing in the rail moves.
    if (flatSlot) {
      const more = railFace(el("button", { class: "lv-railbtn lv-railmore la3d-flatmore", type: "button", title: t("Show on this screen: pick what the map shows"),
        "aria-label": t("Show on this screen: pick what the map shows"), "aria-haspopup": "true", "aria-expanded": "false",
        style: "order:99;position:relative" }), "⋯", t("Show"));
      rail.appendChild(more);
      la3dPaints.push(() => { more.style.display = la3dOn() ? "none" : ""; });   // one ⋯ per look: the 3D look has its own
      const wire = (M) => {
        const hp = host.house3d || {};
        return M.createShowMenu({ root: mapCard, button: more, guard: (fn) => fn,
          // The same feature tip as the 3D look's list (views/tips.js menuTip), the host's: none on a wall.
          tip: typeof hp.tip === "function" && hp.kiosk !== true ? hp.tip : null,
          onOpen: () => { if (view.drawer) setDrawer(view.drawer); mapCard.setAttribute("data-la3d-flatmenu", ""); },
          onClose: () => mapCard.removeAttribute("data-la3d-flatmenu"),
          ...M.flatMenu(flatOpts(M)) });
      };
      // ⋯'s dot from the saved pref as the card is built (review 2026-11-11: no mark() was ever called): wired at once
      // where the list is loaded, and where this screen has ticks of its own as soon as it loads; else at the first press.
      const wired = (M) => { flatMenu = wire(M); flatMenu.mark(); return flatMenu; };
      if (_showList) wired(_showList);
      else {
        more.addEventListener("click", () => { if (!flatMenu) _loadShowList().then(M => { if (M && !flatMenu) wired(M).open(); }); });
        if (_laPrefs.get(`show_${flatSlot}`)) _loadShowList().then(M => { if (M && !flatMenu) wired(M); });
      }
    }
    // ‹ hides the rail ("Hide"); › alone brings it back ("Controls", as the map-alone view's own button says).
    const railToggle = railBtn(view.railHidden ? "›" : "‹", view.railHidden ? t("Controls") : t("Hide"),
      view.railHidden ? t("Show the controls") : t("Hide the controls"), () => {
      if (!view.railHidden) _ctl(host, "screen:hide");
      view.railHidden = !view.railHidden;
      if (view.railHidden && view.drawer) setDrawer(view.drawer);
      rail.classList.toggle("hidden", !!view.railHidden);
      railFace(railToggle, view.railHidden ? "›" : "‹", view.railHidden ? t("Controls") : t("Hide"));
      railToggle.title = view.railHidden ? t("Show the controls") : t("Hide the controls");
      railToggle.setAttribute("aria-label", railToggle.title);
      placeOverlays();
    });
    rail.appendChild(railToggle);
    mapCard.appendChild(rail);
    isoDiv.addEventListener("pointerdown", () => { if (view.drawer) setDrawer(view.drawer); });
  }
  // "Showing: Motion only ✕" (UI review 2026-12-24): the type picked in ☰ is kept by this browser and its chip sits in
  // a closed drawer, so the map says so while it lasts; its ✕ is All again. Every layout, every screen.
  if (classWord) {
    // Where the last card's sign stood (view._signAt), so a card the poll builds anew keeps it while it is free.
    mapCard.appendChild(el("div", { class: "lv-filter-anchor" }, [el("div", { class: "lv-filter-sign", role: "status",
      ...(view._signAt ? { style: `left:${view._signAt[0]}px;top:${view._signAt[1]}px` } : {}) }, [
      el("span", {}, t("Showing: {what} only", { what: classWord })),
      el("button", { type: "button", class: "lv-filter-clear", title: t("Show all"), "aria-label": t("Show all"),
        onclick: (e) => { e.stopPropagation(); if (typeof host.count === "function") host.count("atlas_filter:clear"); host.onClassFilter("all"); } }, "✕"),
    ])]));
  }
  // Where the sign and the hidden rail's word go (placeOverlays): after this card is on the page, as Live Aboard's own
  // controls come (they are drawn a moment after it), and as the window changes.
  if (DISPLAY || classWord) {
    const later = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 0);
    // Asked again as the card's size changes (the window, the map alone): watched while this card is on the page, no
    // window listener (a card the poll drops leaves nothing behind).
    later(() => {
      placeOverlays();
      if (!mapCard.isConnected || typeof ResizeObserver !== "function") return;
      const ro = new ResizeObserver(() => { if (!mapCard.isConnected) { ro.disconnect(); return; } placeSoon(); });
      ro.observe(mapCard);
    });
    for (const ms of [800, 2500]) setTimeout(() => placeOverlays(), ms);
    la3dPaints.push(() => placeOverlays());
  }
  /** The overlays laid on the map by rule (_freePlace), never over a control of either view: first the hidden rail's
   *  word beside its › (shown only where it covers nothing), then the "Showing: … only" sign, the first free place
   *  along the top of what shows (the flat map or Live Aboard), then along its foot. */
  function placeSoon(){
    if (placeAsked) return;
    placeAsked = true;
    (typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 0))(() => { placeAsked = false; placeOverlays(); });
  }
  function placeOverlays(){
    if (!mapCard.isConnected || typeof getComputedStyle !== "function") return;
    const railEl = mapCard.querySelector(".lv-rail");
    if (railEl) {
      railEl.classList.remove("lv-word-free");
      const btn = railEl.classList.contains("hidden") ? railEl.querySelector(".lv-railbtn:last-child") : null;
      const word = btn && btn.querySelector(".lv-railword");
      if (word) {
        railEl.classList.add("lv-word-free");
        const b = btn.getBoundingClientRect(), r = word.getBoundingClientRect();
        const vw = window.innerWidth || 0, vh = window.innerHeight || 0;
        const at = _freePlace(mapCard, railEl, r.width, r.height, { left: 0, top: 0, right: vw, bottom: vh }, [[r.left, r.top]]);
        if (!at || !(b.width > 0)) railEl.classList.remove("lv-word-free");
      }
    }
    const sign = mapCard.querySelector(".lv-filter-sign");
    if (!sign) return;
    // What shows: Live Aboard's view (or what it says in its place) where it is on the page, else the flat map.
    const root = mapCard.getRootNode ? mapCard.getRootNode() : null;
    const anchor = sign.parentNode, la = h3 ? (mapCard.querySelector(".la3d") || (root && root.querySelector ? root.querySelector(".la3d") : null)) : null;
    const laBox = la ? la.getBoundingClientRect() : null;
    const shows = laBox && laBox.width > 0 && laBox.height > 0 ? laBox : isoDiv.getBoundingClientRect();
    const s = sign.getBoundingClientRect(), a = anchor.getBoundingClientRect();
    if (!(s.width > 0) || !(shows.width > 0)) return;
    const area = { left: Math.max(0, shows.left), top: Math.max(0, shows.top),
                   right: Math.min(window.innerWidth || shows.right, shows.right), bottom: Math.min(window.innerHeight || shows.bottom, shows.bottom) };
    // Where it is, while that is still free: it moves only when its own spot gets covered (the Motion line growing,
    // a control coming), never because a better spot opened up (it hopped between corners as the line changed width).
    const places = sign.style.left ? [[s.left, s.top]] : [], step = 12;
    for (const y of [area.top + 10, area.top + 10 + s.height + 8, area.top + 10 + 2 * (s.height + 8), area.bottom - s.height - 10])
      for (let x = area.left + 10; x + s.width <= area.right - 10; x += step) places.push([x, y]);
    // No place free of every control (a view covered by what it says in its place): at least clear of the rail.
    const at = _freePlace(mapCard, sign, s.width, s.height, area, places) || _freePlace(mapCard, sign, s.width, s.height, area, places, ".lv-railbtn,.lv-railword");
    if (!at) return;
    const z = Number(sign.currentCSSZoom) > 0 ? Number(sign.currentCSSZoom) : 1;
    const left = Math.round((at[0] - a.left) / z), top = Math.round((at[1] - a.top) / z);
    sign.style.left = `${left}px`; sign.style.top = `${top}px`;
    view._signAt = [left, top];
  }
  mapCard.appendChild(isoDiv);
  if (scr) mapCard.appendChild(scr.anchor);
  // ── The regrouped arrangement (views/atlas_homes.js) ───────────────────────────────────────────────────────────
  // The same parts as the rail layout's, in five homes: every press below is one the rail and classic layouts make
  // too (the lifted zoom, floor and Find active presses, the flat list's options, the bars' own nodes, Live Aboard's
  // own through its slot), every tick a line of this screen's list under its key. HOMES only.
  // i18n context: homes
  if (HOMES && _HOMES) {
    const HM = _HOMES, doors = host.homesDoors || {};
    if (!_showList) _loadShowList().then(() => { if (homes && mapCard.isConnected) homes.paint(homesHost()); });
    const tell = (name) => {
      const f = h3 && typeof h3.telemetry === "function" ? h3.telemetry : host.scenes && host.scenes.telemetry;
      try { if (typeof f === "function") f(name); } catch (_) { /* the report is never the error */ }
    };
    const count = (name) => { if (typeof host.count === "function") host.count(name); else tell(name); };
    // Live Aboard's own controls while it shows (live_aboard.js slot.homes), else null.
    const H3 = () => { const sl = la3dOn() ? la3dSlot() : null; return sl && typeof sl.homes === "function" ? sl.homes() : null; };
    const showOver = () => (_showList ? _showList.readShown(_laPrefs.get(_showList.prefKey(flatSlot))) : {});
    const saveOver = (o) => _laPrefs.set(`show_${flatSlot}`, JSON.stringify(o));
    // What the house draws on its own, line by line (the 3D view's own when it shows: live_aboard.js showHouseOf).
    const houseVals = () => {
      const h = H3();
      if (h) return h.house();
      return { people: abSet.atlas_3d_people === true, tags: abSet.atlas_3d_tags === true, radios: abSet.atlas_3d_tags === true,
               rain: abSet.atlas_3d_weather !== false, codes: !host.hideDeviceCodes, trails: _laPrefs.get("trails") === "1",
               roof: _laPrefs.get(`roof_${flatSlot}`) !== "off" };
    };
    // What the 3D view last said of this screen's lines (their "not set up" notes, plain words) and of the house's own
    // values, kept per screen in this browser while 3D shows: the flat map's Layers says the same of the lines only 3D
    // draws, also on a page that opened flat (review C-6). Written only when it changed.
    const SAID_KEY = `said3d_${flatSlot}`;
    const said3d = () => { try { const o = JSON.parse(_laPrefs.get(SAID_KEY) || "null"); return o && typeof o === "object" && o.ready && typeof o.ready === "object" ? o : null; } catch (_) { return null; } };
    const keep3d = (rows3, house) => {
      const ready = {};
      for (const g of rows3) for (const r of g.rows) if (r.setup && !r.setup.note && !r.setup.perm) ready[r.key] = { text: r.setup.text, go: r.setup.go || null, perm: null, button: r.setup.button || null };
      const next = JSON.stringify({ ready, house: { radios: !!house.radios, codes: !!house.codes, rain: !!house.rain, trails: !!house.trails } });
      if (_laPrefs.get(SAID_KEY) !== next) _laPrefs.set(SAID_KEY, next);
    };
    const FLAT_ONLY = ["ripple_links", "puzzle", "other_floors"];
    const actsIn = (key) => (FLAT_ONLY.includes(key) ? "flat"
      : key === "alarms" || key === "furniture" || key === "visitors" || (_showList && _showList.FLAT_KEYS.includes(key)) ? "both" : "3d");
    const flatList = (M) => M.flatMenu(flatOpts(M));
    const furnOn = () => (H3() ? !!_showList.resolveShown(showOver(), houseVals()).furniture : abFurn());
    const explodeHere = () => { const v = _laPrefs.get("explode"); return v === "1" || (v !== "0" && !WALL); };
    // Every line this screen offers, once each: the view showing's own rows (its "not set up" notes and links), then the
    // other view's, which say where they act ("In 3D", "On the flat map").
    // notes: drawn for the Layers panel (its 3D-only lines may ask for Live Aboard's own set-up notes); This screen never.
    const lineRows = (notes = false) => {
      const M = _showList;
      if (!M) return [];
      const h = H3(), view3 = !!h, out = new Map();
      const add = (r, from) => {
        if (out.has(r.key)) return;
        const a = actsIn(r.key);
        out.set(r.key, { ...r, from, acts: a === "both" || a === (view3 ? "3d" : "flat") ? null : a });
      };
      if (h) {
        const rows3 = h.rows();
        for (const g of rows3) for (const r of g.rows) add(r, "3d");
        keep3d(rows3, h.house());
      }
      for (const g of flatList(M).rows()) for (const r of g.rows) add(r, "flat");
      if (!h && h3) {
        // The lines only 3D draws, set from the flat map, say what 3D says of them (review C-6: ticked here, greyed with
        // "not set up" there): the 3D view's own word where this page has it (shown before, now flat), else the last it
        // gave on this screen (said3d), and the house's own values as the 3D view reads them.
        const sl = la3dSlot(), live = sl && typeof sl.homes === "function" ? sl.homes() : null, kept = said3d();
        const hv = live ? live.house() : kept && kept.house ? { ...houseVals(), ...kept.house } : houseVals();
        const on = M.resolveShown(showOver(), hv), ready = {}, waits = {};
        // Not drawn: the 3D view's own rule worked out from the data alone (live_aboard.js readyFor: the map and the 3D
        // file this map has read), so a screen that never showed 3D says the same (its file not in yet: the last word).
        const fromData = !live && sl && typeof sl.readyFor === "function" && !(abFile && !(_AB && _AB.fileData(abSlot)))
          ? sl.readyFor(la3dData(), _AB ? _AB.fileData(abSlot) : null, _AB ? _AB.scanOf(abSlot) : null, on.scan_furniture === true) : null;
        if (live) for (const g of live.rows()) for (const r of g.rows) { if (r.setup && !r.setup.perm) ready[r.key] = r.setup; if (r.waits) waits[r.key] = r.hint; }
        else if (fromData) Object.assign(ready, Object.fromEntries(Object.entries(fromData).filter(([, r]) => !r.perm)));
        else if (kept) Object.assign(ready, kept.ready);
        // Live Aboard's file not asked for yet on this page (a screen that never showed 3D): asked now, as the 3D button
        // would, where 3D can show at all (a screen that cannot is never made to say so here); once in, the card draws
        // again (mount3d) and these lines with it.
        if (notes && !live && !fromData && !_LA && !_laLoading && !_laNotesAsked && !_laCannotHere() && _laHasGl()) { _laNotesAsked = true; _laLoad(h3.slot, mount3d, h3.telemetry, true); }
        // People and tags off for the house: known here as in 3D (the house's settings), said the same way.
        for (const k of ["people", "tags"]) if (!hv[k]) ready[k] = M.setupLine(k, (host.house3d || {}).admin === true);
        for (const [k, r] of Object.entries(ready)) if (!r.note) on[k] = false;
        if (fromData && _LA && typeof _LA.waitsOf === "function") for (const k of Object.keys(on)) { const w = ready[k] ? null : _LA.waitsOf(k, on); if (w) waits[k] = w; }
        for (const g of M.rowsOf(on, ready)) for (const r of g.rows) {
          if ((actsIn(r.key) !== "3d" && r.key !== "furniture") || (r.key === "room_row" && WALL)) continue;
          add(waits[r.key] && !r.setup ? { ...r, hint: waits[r.key], waits: true } : r, "pref");
        }
      }
      // Furniture: one switch for the flat map and 3D (both keys written; each view reads its own).
      if (h3 && out.has("furniture")) out.set("furniture", { ...out.get("furniture"), on: furnOn(), acts: null, from: "furniture" });
      // The visitors' card, a line of this arrangement's (on unless unticked).
      if (host.visitorsCard) out.set("visitors", { key: "visitors", words: t("Visitors"), hint: t("Who is visiting now, and the room each is in, at the map's lower left"),
        on: flatShow("visitors") !== false, acts: null, from: "visitors", setup: null, link: null });
      // Explode: Live Aboard's floors pulled apart, kept by this browser (live_aboard.js explodeOn).
      if (h3 && sortedLevels.length > 1) out.set("explode", { key: "explode", words: t("⇕ Explode"), hint: t("Explode: pull the floors apart to see each one"),
        on: h && h.explode ? h.explode.on() : explodeHere(), acts: view3 ? null : "3d", from: "explode", setup: null, link: null });
      // People or tags off for the house: their switch is in Settings → Atlas (no Views ▾ in this arrangement). An
      // administrator off a wall: the tick does what the note's button does (showRow), Settings → Atlas (review D-6: a
      // tap opened the old Views ▾, hidden behind the panel, with the whole-house switches in it). Anyone else, and a
      // wall: the line only says where it is set, greyed (nothing to tap).
      for (const r of out.values()) if (r.setup && r.setup.perm) {
        const text = r.key === "people" ? t("People are off for the whole house: an administrator turns them on in Settings → Atlas.")
          : t("Beacons and tags are off for the whole house: an administrator turns them on in Settings → Atlas.");
        r.setup = doors.settings ? { ...r.setup, text, button: t("Whole-house settings ›") } : { ...r.setup, text, perm: null, go: null, button: null };
      }
      return [...out.values()];
    };
    const afterLine = (key) => {
      const M = _showList, h = H3();
      if (h && key !== null) h.applied();
      // What the flat map hangs on a line (the scene row, the robovac's card, the emergency button, Edgecut…).
      if (M && (key === null || M.FLAT_KEYS.includes(key))) flatOpts(M).changed(key); else rebuildISO();
      if (h && key === null) h.applied();
    };
    const toggleLine = (r) => {
      const M = _showList;
      if (!M) return;
      if (r.from === "furniture") {
        const want = !furnOn();
        saveOver(M.withTick(showOver(), "furniture", want, true));
        try { localStorage.setItem(abFurnKey, want ? "1" : "0"); } catch (_) { /* this card only */ }
        tell(`house3d_show:${want ? "show" : "hide"}:furniture`);
        afterLine("furniture");
        return;
      }
      if (r.from === "visitors") { saveOver(M.withTick(showOver(), "visitors", !r.on, true)); tell(`house3d_show:${r.on ? "hide" : "show"}:visitors`); afterLine("visitors"); return; }
      if (r.from === "explode") { count("ctl:line:explode"); const h = H3(); if (h && h.explode) h.explode.toggle(); else _laPrefs.set("explode", explodeHere() ? "0" : "1"); return; }
      if (r.from === "3d") { H3().toggle(r.key); afterLine(M.FLAT_KEYS.includes(r.key) ? r.key : null); return; }
      if (r.from === "flat") { flatList(M).toggle(r.key); return; }
      // A line only the 3D view draws, set from the flat map: this screen's list, as the 3D view reads it next.
      if (r.key === "trails") _laPrefs.set("trails", r.on ? "0" : "1");
      else saveOver(M.withTick(showOver(), r.key, !r.on, M.houseOn(houseVals(), r.key)));
      tell(`house3d_show:${r.on ? "hide" : "show"}:${r.key}`);
    };
    const setupLine = (r) => {
      if (r.setup && r.setup.perm) { if (doors.settings) doors.settings(); return; }
      const h = H3();
      if (r.from === "3d" && h) h.setup(r); else if (_showList) flatList(_showList).setup(r);
    };
    const goLine = (where, key) => { if (_showList) flatList(_showList).go(where, key); };
    const canGoLine = (where) => !!(_showList && flatList(_showList).canGo(where));
    const firstHeat = () => heatKinds[0] || null;
    // This screen's drawing lines as they are now (Layers' lines, the flat map's furniture switch, the heat map): what a
    // set writes, and what "My own" keeps (review C-2: a set wiped the screen's own ticks with no way back).
    const linesNow = () => {
      const over = showOver(), sub = {};
      for (const k of HM.SET_KEYS) if (typeof over[k] === "boolean") sub[k] = over[k];
      let furn = null;
      try { furn = localStorage.getItem(abFurnKey); } catch (_) { furn = null; }
      return { over: sub, furn: furn === "1" || furn === "0" ? furn : null, heat: heatKinds.includes(host.heatmap) ? host.heatmap : null };
    };
    // What Layers has picked on this screen, in ONE place, this browser's, per screen (as its ticks are):
    // padspan_la3d_own_lines_<slot> = {pick: "own" or a set's name, own: My own's lines while a set is picked}. The
    // picture itself is only ever the saved lines both layouts read and write (padspan_la3d_show_<slot>, the flat map's
    // padspan_lv_furniture_<slot>, the heat map's padspan_ha_lights_heatmap). "My own" changes only by an edit made while
    // it is picked: then it IS the lines now; picking a set keeps them here first, and nothing else writes them. A line
    // changed while a set is picked leaves the set picked, changed (its lines no longer read as it says).
    const OWN_KEY = `own_lines_${flatSlot}`;
    const okLines = (o) => (o && typeof o === "object" && o.over && typeof o.over === "object"
      ? { over: o.over, furn: o.furn === "1" || o.furn === "0" ? o.furn : null, heat: heatKinds.includes(o.heat) ? o.heat : null } : null);
    const plainLines = (o) => !Object.keys(o.over).length && o.furn === null && o.heat === null;
    const readsAs = (name) => {
      const over = showOver();
      return !!_showList && HM.setReads(name, over, { ..._showList.resolveShown(over, houseVals()), furniture: furnOn() },
        heatKinds.includes(host.heatmap) ? host.heatmap : null, firstHeat());
    };
    /** {pick, own, changed}: the one picked (a screen that never picked here: the set its lines read as, else My own),
     *  My own's lines (the lines now while it is picked), and whether the picked set's lines were changed since. */
    const choice = () => {
      let o = null;
      try { o = JSON.parse(_laPrefs.get(OWN_KEY) || "null"); } catch (_) { o = null; }
      const kept = o && typeof o === "object" ? o : {};
      const pick = kept.pick === HM.OWN || HM.SETS[kept.pick] ? kept.pick : (HM.SET_NAMES.find(readsAs) || HM.OWN);
      return { pick, own: pick === HM.OWN ? linesNow() : okLines(kept.own), changed: pick !== HM.OWN && !readsAs(pick) };
    };
    // Written at once (a set, My own): those three, every other line of this screen as it was; the map drawn again.
    const writeLines = (o) => {
      saveOver({ ...Object.fromEntries(Object.entries(showOver()).filter(([k]) => !HM.SET_KEYS.includes(k))), ...o.over });
      try { if (o.furn === null) localStorage.removeItem(abFurnKey); else localStorage.setItem(abFurnKey, o.furn); } catch (_) { /* this card only */ }
      if (scanOn()) { _abRedraw.set(abSlot, () => rebuildISO()); _abLoad(); }
      rebuildISO();
      const h = H3();
      if (h) h.applied();
      if (host.onHeatmap && heatKinds.length && (heatKinds.includes(host.heatmap) ? host.heatmap : null) !== o.heat) host.onHeatmap(o.heat);
    };
    const applySet = (name) => {
      const M = _showList;
      if (!M) return;
      const c = choice();
      // My own: exactly the lines kept for it back (while it is picked they are the lines now: nothing to write).
      if (name === HM.OWN) {
        if (c.pick !== HM.OWN && c.own) writeLines(c.own);
        _laPrefs.set(OWN_KEY, JSON.stringify({ pick: HM.OWN }));
        return;
      }
      const S = HM.SETS[name];
      if (!S) return;
      // A set: My own kept as it is (the lines now, if it was the one picked), the set as defined written.
      _laPrefs.set(OWN_KEY, JSON.stringify({ pick: name, own: c.own }));
      if (S.lines === null) { writeLines({ over: {}, furn: null, heat: null }); return; }
      const house = houseVals(), over = {};
      for (const k of HM.SET_KEYS) Object.assign(over, M.withTick({}, k, S.lines[k], M.houseOn(house, k)));
      writeLines({ over, furn: S.lines.furniture ? "1" : "0", heat: S.heat === "first" ? firstHeat() : null });
    };
    const stopClick = (fn) => (e) => { if (e && e.stopPropagation) e.stopPropagation(); fn(e); };
    const repaint = () => { if (homes) homes.paint(homesHost()); };
    const layers = () => {
      const M = _showList, heat = heatKinds.includes(host.heatmap) ? host.heatmap : null;
      const hp = host.house3d || {}, c = M ? choice() : null;
      return { rows: lineRows(true), row: _showList ? _showList.showRow : null, toggle: (r) => { toggleLine(r); repaint(); }, setup: setupLine, go: goLine, canGo: canGoLine,
        // The ⋯ list's feature tip (views/tips.js menuTip, the host's): none on a wall (the host hands none there).
        tip: typeof hp.tip === "function" && hp.kiosk !== true && !WALL ? (keys) => hp.tip(keys) : null,
        key: [heat, heatKinds, abSet.atlas_3d_people === true, abSet.atlas_3d_tags === true, host.classFilter || "all"],
        // The set picked (with "(changed)" once a line was changed since), or My own: marked while it is the one picked,
        // offered while a set is and it keeps lines of its own (pressed, they come back).
        setNow: c && c.pick !== HM.OWN ? c.pick : null, changed: !!(c && c.changed),
        own: c ? (c.pick === HM.OWN ? { now: true } : c.own && !plainLines(c.own) ? { now: false } : null) : null,
        applySet, kinds: classChips(),
        extra: {
          lights: WALL ? null : (sec) => sec.appendChild(el("button", { class: "lv-homes-door", type: "button", "data-homes-index": "",
            onclick: stopClick(() => { const rn = mapCard.getRootNode ? mapCard.getRootNode() : null, tc = rn && rn.querySelector ? rn.querySelector(".lv-tablecard") : null;
              if (homes) homes.close(); if (tc && tc.scrollIntoView) tc.scrollIntoView({ block: "start", behavior: "smooth" }); }) }, t("List of every light ›"))),
          sensors: heatKinds.length && host.onHeatmap ? (sec) => {
            const LBL = { temp: t("Temperature"), humidity: t("Humidity"), co2: t("CO₂") };
            sec.appendChild(el("div", { class: "lv-homes-state" }, [el("b", {}, t("Heat map"))]));
            const row = el("div", { class: "lv-homes-chips", "data-homes-heat": "" });
            for (const k of [null, ...heatKinds]) {
              row.appendChild(el("button", { class: "lv-homes-chip", type: "button", "aria-pressed": String(heat === k), "data-heat": k || "off",
                onclick: stopClick(() => { count("ctl:heatmap"); host.onHeatmap(k); }) }, k ? LBL[k] : t("Off")));
            }
            sec.appendChild(row);
          } : null,
          people: abPro ? (sec) => {
            for (const [key, words] of [["atlas_3d_people", t("Show people")], ["atlas_3d_tags", t("Show tags & scanners")]]) {
              const row = el("div", { class: "lv-homes-state", "data-house": key },
                [el("b", {}, words), el("span", {}, abSet[key] === true ? t("On for the whole house") : t("Off for the whole house"))]);
              if (doors.settings) row.appendChild(el("button", { class: "lv-homes-link", type: "button", onclick: stopClick(() => { if (homes) homes.close(); doors.settings(); }) }, t("Whole-house settings ›")));
              sec.appendChild(row);
            }
          } : null,
        },
        reset: () => {
          const h = H3();
          saveOver(Object.fromEntries(Object.entries(showOver()).filter(([k]) => !HM.SET_KEYS.includes(k))));
          try { localStorage.removeItem(abFurnKey); } catch (_) { /* this card only */ }
          if (_laPrefs.get("trails") === "1") { if (h) h.toggle("trails"); else _laPrefs.set("trails", "0"); }
          tell("house3d_show:reset");
          rebuildISO();
          if (h) h.applied();
          if (host.onHeatmap && heatKinds.includes(host.heatmap)) host.onHeatmap(null);
          if (host.onClassFilter && host.classFilter && host.classFilter !== "all") host.onClassFilter("all");
        } };
    };
    // Scenes: Vacation Mode at the top (a mode; its banner stays), the scenes, the whole-house presets (the bar itself).
    const vacOk = !!(host.onWholeHouseApply && hostAddon(host, "vacation") && host.onVacationModeEnable);
    const scenes = () => {
      const S = scenesNow();
      return {
        key: [!!host.vacationModeEnabled, S ? S.tiles.map(x => [x.name, x.state]) : null, (host.wholeHousePresets || []).length],
        vacation: vacOk ? (sec) => {
          const on = !!host.vacationModeEnabled, wh = presetBars.find(b => b.key === "house");
          sec.appendChild(el("div", { class: "lv-homes-state", "data-homes-vacation": on ? "on" : "off" }, [el("b", {}, t("Vacation Mode")), el("span", {}, on ? t("On") : t("Off"))]));
          const acts = el("div", { class: "lv-homes-acts" });
          // On: the Whole house bar's own way (its two taps, its "Switching…" and the server's answer in the bar below).
          if (!on && wh && wh.vacationOn) {
            const b = el("button", { class: "lv-homes-act", type: "button", "data-homes-vacation-on": "" }, t("Turn on")), ask = twoTap(b, t("Turn on"));
            b.addEventListener("click", stopClick(() => wh.vacationOn(ask)));
            acts.appendChild(b);
          }
          // Off: the banner's own question (Turn off or Keep it on), with this panel put away so it shows.
          else if (on && host.onVacationModeDisable) acts.appendChild(el("button", { class: "lv-homes-act", type: "button", "data-homes-vacation-off": "",
            onclick: stopClick(() => { if (homes) homes.close(); _vacAskOff(host, mapCard.querySelector(".lv-vacation")); }) }, t("Turn off")));
          if (host.onVacationOptions) acts.appendChild(el("button", { class: "lv-homes-act", type: "button",
            onclick: stopClick(() => { if (homes) homes.close(); _vacOptsToggle(host, true, mapCard); }) }, t("Options")));
          sec.appendChild(acts);
        } : null,
        tiles: S && S.tiles.length ? () => { const r = SCENES.createSceneRow({ doc: document, place: "atlas" }); r.update(S); return r.el; } : null,
        house: (presetBars.find(b => b.key === "house") || {}).node || null,
      };
    };
    // Full screen on the flat map (atlas_screen.js, the ⛶ this arrangement leaves out): in, today's ⛶; out of the
    // panel's full screen, ⛶ again, and out of the map alone over the panel (a kiosk, where full screen is refused), its
    // own way back. One press each way, from This screen (the rail stays over the map).
    const flatFullOn = () => mapCard.classList.contains("lv-alone");
    const flatFull = () => {
      const a = scr && scr.anchor;
      if (!a) return;
      const fs = typeof document !== "undefined" && !!(document.fullscreenElement || document.webkitFullscreenElement);
      const b = a.querySelector(flatFullOn() && !fs ? ".lv-alone-solo" : ".lv-alone-full");
      if (b) b.click();
    };
    // A line in This screen whose controls reach the whole house (its head says only this screen changes).
    const reach = (words) => el("div", { class: "lv-homes-reach", "data-homes-reach": "house" }, [el("b", {}, t("Whole house")), el("span", {}, words)]);
    const screen = () => {
      const h = H3();
      const lp = (presetBars.find(b => b.key === "look") || {}).node || null;
      const fullOn = h && h.fullOn ? h.fullOn() : flatFullOn();
      return { rows: lineRows(), row: _showList ? _showList.showRow : null, toggle: (r) => { toggleLine(r); repaint(); }, setup: setupLine, go: goLine, canGo: canGoLine,
        key: [h && h.lookItems ? h.lookItems().map(it => (it ? [it.text, it.on, it.head, it.note, it.seg ? it.seg.map(x => [x.text, x.on]) : null] : null)) : null,
              fullOn, !!h, WALL, layoutGroup.children.length, view.homesFolds || null],
        extra: {
          look: (h && h.lookItems) || h3 || lp ? (sec) => {
            // Live Aboard's own list (its Views ▾ → Look), drawn in place as every menu's rows are (menuRows), its long
            // groups folded under their heads (atlas_homes.js foldItems, as Go to ▾'s rooms: review C-4).
            if (h && h.lookItems) {
              const list = el("div", { class: "lv-homes-looks", role: "group" });
              const F = HM.foldsOf(view), shown = HM.foldItems(h.lookItems(), F.open, F.toggle);
              menuRows(list, shown.items, { cls: { row: "lv-homes-mrow", head: "lv-homes-mhead", note: "lv-homes-mnote", seg: "lv-homes-mseg", x: "lv-homes-mx", sw: "lv-homes-msw" },
                pick: (fn) => stopClick(() => { fn(); repaint(); }) });
              HM.markFolds(list, shown.folds);
              sec.appendChild(list);
            } else if (h3) sec.appendChild(el("div", { class: "lv-homes-note" }, t("The look Live Aboard wears on this screen is picked here while 3D shows.")));
            // The saved looks change the house's look on every screen: said where they stand (review C-5), and they ask first.
            if (lp) sec.append(reach(t("Saved looks change the house's look on every screen.")), lp);
          } : null,
          layout: (sec) => {
            if (layoutGroup.children.length) sec.appendChild(layoutGroup);
            // Save view and Reset view set the view every screen opens with (both ask first).
            if (!WALL) sec.append(reach(t("Save view and Reset view set the view every screen opens with.")), el("div", { class: "lv-homes-acts" }, [saveBtn, resetBtn, saveLbl]));
          },
        },
        actions: [
          { id: "full", words: fullOn ? t("Leave full screen") : t("Full screen"), act: () => { count("ctl:screen:full"); if (h) h.full(); else flatFull(); } },
          { id: "hide", words: t("Hide the controls"), act: () => { count("ctl:screen:hide"); if (homes) homes.hide(true); } },
          { id: "howto", words: t("How it works"), act: () => { count("ctl:screen:howto"); if (h) h.howto(); else _flatHowto(mapCard); } },
          ...(h && h.where ? [{ id: "where", words: t("Where your house is"), act: () => h.where() }] : []),
        ],
        doors: [doors.settings && { id: "settings", words: t("Whole-house settings ›"), act: doors.settings },
                doors.builder && { id: "builder", words: t("Edit the house ›"), act: doors.builder },
                doors.panel && { id: "panel", words: t("PadSpan ›"), act: doors.panel },
                doors.refresh && { id: "refresh", words: t("↻ Refresh"), act: doors.refresh },
                doors.ha && { id: "ha", words: doors.ha.label(), act: doors.ha.toggle, cls: "lv-homes-ha" }].filter(Boolean),
        reset: () => {
          const keys = Object.keys(HM.LINE_HOMES).filter(k => HM.LINE_HOMES[k][0] === "screen");
          saveOver(Object.fromEntries(Object.entries(showOver()).filter(([k]) => !keys.includes(k))));
          tell("house3d_show:reset");
          afterLine(null);
        } };
    };
    const homesHost = () => ({
      el, view, wall: WALL, count,
      phone: () => !WALL && typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(max-width:600px)").matches,
      announce: (host.railActions || [])[0] ? () => host.railActions[0].onclick() : null,
      floors: () => (sortedLevels.length > 1 ? {
        at: Array.isArray(isoPos[view.focusIdx]) ? -1 : view.focusIdx,
        // The floor chips' list (floorList), top first, each with its numbered badge in its plate's colour.
        items: floorList().map((F, i) => ({ idx: F.idx, n: i + 1, color: LAYER_PAL[i % LAYER_PAL.length], name: F.name, dot: { on: F.on, motion: F.motion },
          title: `${F.name} · ${t("{n} on", { n: F.on })}${F.motion ? " · " + t("{n} motion", { n: F.motion }) : ""}` })).reverse() } : null),
      // Each press below counted by what it changes (count("ctl:…"): lights_panel.js ATLAS_CONTROLS).
      pickFloor: (idx) => { count(idx ? "ctl:floor" : "ctl:floor_all"); if (la3dOn()) la3dFocus(idx); else floorPick(idx); },
      la3d: h3 ? { on: () => la3dOn(), why: () => la3dWhyNot(), pick: (on) => { count(on ? "ctl:3d" : "ctl:flat"); pick3d(on); },
                   retry: () => { count("ctl:3d"); la3dRetry(); } } : null,
      zoom: { out: () => { count("ctl:zoom_out"); zoomOut(); }, fit: () => { count("ctl:zoom_fit"); zoomFit(); }, in: () => { count("ctl:zoom_in"); zoomIn(); },
              pct: () => { const sl = la3dOn() ? la3dSlot() : null; return sl ? `${sl.zoomPct()}%` : zoomPct(); } },
      go: () => {
        const h = H3();
        if (h) return h.goItems(() => findActive());
        return [{ text: t("Whole house"), act: () => { count("ctl:goto:whole_house"); if (view.focusIdx) floorPick(0); zoomFit(); } },
                { text: t("◎ Find active"), act: () => { count("ctl:goto:find_active"); findActive(); } }];
      },
      walls: () => { const h = H3(); return h ? h.walls() : null; },
      camera: () => { const h = H3(); return h ? { tilted: () => { count("ctl:camera:tilted"); h.angle("iso"); }, top: () => { count("ctl:camera:top"); h.angle("top"); },
                                                  turn: () => { count("ctl:turn"); h.angle("turn"); } } : null; },
      layers, scenes, screen, menuRows,
      // The rows laid over the map's foot (a phone in full screen), px: the robovac's and the visitors' cards above them.
      rows: (b) => { const px = Math.max(0, Math.round(Number(b) || 0)); if ((view.homesRows || 0) === px) return; view.homesRows = px; cornersMount(); },
      // What the edge column covers of the stage, measured where it is placed: the flat map fitted again when it changed.
      free: (f) => {
        const next = { r: Math.max(0, Math.round(Number(f && f.r) || 0)), w: Math.round(Number(f && f.w) || 0), h: Math.round(Number(f && f.h) || 0) };
        const was = view.homesFree;
        if (was && was.r === next.r && Math.abs(was.w - next.w) < 2 && Math.abs(was.h - next.h) < 2) return;
        view.homesFree = next;
        if (isoDiv.isConnected) rebuildISO();
      },
      freePlace: (self, w, hh, area, places) => _freePlace(mapCard, self, w, hh, area, places),
    });
    // i18n context: -
    homes = HM.mountHomes(mapCard, homesHost());
    mapCard._psHomes = homes;                 // the card's own (a harness, the console): gone with the card
    // The scene row's ✎ on a preset tile: Scenes, that preset chosen (whFocus).
    openDrawer = (name) => (homes ? homes.open(name === "presets" ? "scenes" : name) : false);
    la3dPaints.push(() => { if (homes) homes.paint(homesHost()); });
    // A tap on the map puts the open panel away (as a drawer was); and on the 3D map, and when Live Aboard goes home by
    // itself (nobody there: review D-4), the path the rail's drawers close by (la3dCloseDrawer, Live Aboard's onTouch).
    isoDiv.addEventListener("pointerdown", () => { if (homes && homes.panel) homes.close(); });
    la3dCloseDrawer = () => { if (homes && homes.isOpen) homes.close(); };
    keepHomes = () => (homes ? homes.paint(homesHost()) : null);
  }
  cornersMount();
  // The scene row under the map (scene_row.js): Live Aboard draws its own.
  if (sceneRow) { mapCard.appendChild(sceneRow.el); sceneRow.update(scenesFlat(host)); }
  // The shapes as drawn: with Live Aboard's kinds once its file has been read,
  // and none of a device hidden from the map.
  const legendOf = (h, h3x) => {
    const abLegend = _AB && abFile && h3x ? _AB.fileData(abSlot) : null;
    const notes = [], hid = h.hiddenEidsMap || h.hiddenEids;
    const node = buildShapeLegend(_noting(el, notes), Object.values(abLegend
      ? _AB.drawnWith(h.lightsByEid, h.byRoom, _AB.kindShapes(abLegend, h.lightsByEid, h3x.settings.light_shapes)).lightsByEid
      : h.lightsByEid).filter(l => !(hid && hid.has(l.entity_id))));
    return { node, key: JSON.stringify(notes) };
  };
  const legend = legendOf(host, h3);
  if (legend.node) { legend.node.classList.add("lv-shapes"); mapCard.appendChild(legend.node); }   // a wall leaves it out (styles.css)
  // The page just opened on a saved floor whose plate is off screen: with the
  // others faded, only backdrop would show. Once (lights_panel.js _loadSettings),
  // the sidebar only: Mapping's map sits under its tools, a wall screen fits the
  // house and is looked at from across a room. Choosing a floor never scrolls. A
  // saved view can be a pair of floors (the slider): one on screen is enough.
  function chosenIntoView(idx) {
    if (!scr || !idx || host.wall) return;
    const plates = [].concat(isoPos[idx])
      .map(z => isoDiv.querySelector(`g[data-role="floorslab"][data-z="${z}"] [data-role="slabtop"]`)).filter(Boolean);
    const box = isoDiv.getBoundingClientRect();
    const top = Math.max(0, box.top), bottom = box.height ? Math.min(window.innerHeight, box.bottom) : window.innerHeight;
    const off = (p) => { const r = p.getBoundingClientRect(), mid = r.top + r.height / 2; return mid < top || mid > bottom; };
    if (plates.length && plates.every(off)) plates[0].scrollIntoView({ block: "center", inline: "nearest" });
  }
  rebuildISO();
  // Kept (host.keepCard, see _cardSig): what this card is built from, besides
  // the devices, and the next tick's way in. A card built from the same takes
  // the newest host into its closures, builds its layer bar again only when
  // what it shows changed (a bar holding the focused control stays on the
  // poll's update), and redraws the drawing in place; false: a new card.
  if (keep) {
    // The regrouped arrangement asked for: whether its file is in (a card built before it arrived is built again by the
    // first render after it, homesReady: never a page load waiting for the next poll to show its controls).
    const sigOf = (h, a, lg) => _cardSig(h, [view.floorGap, view.horizGap, view.focusIdx, view.drawer || null, !!view.railHidden,
      !!_AB, _vacOptsOpen, Date.now() < _vacAskUntil, alertKeyOf(a), lg, heatKindsOf(h, Object.values(h.lightsByEid || {})),
      ...(HOMES_ASKED ? [!!_HOMES] : [])]);
    const refresh = (next) => {
      // ⋯'s list open (review 2026-11-11: closing a drawer as it opened changed this card's signature, so the next poll
      // built a new card under it): this card stays as it is until the list closes, as the panel holds a screen still
      // while someone works in it.
      if (flatMenu && flatMenu.isOpen) return true;
      // The regrouped arrangement's panel or menu open: this card stays (someone works in it), drawn from the newest host.
      const holding = !!(homes && homes.isOpen);
      if (next.model !== hostIn.model || next.floors !== hostIn.floors || next.view !== view) return holding;
      // A wall whose shape changed (turned, resized): arranged again, in a new card.
      if (WALL && _fitWall(lightsHostForTier(next), view, next.floors || [])) return false;
      const h = lightsHostForTier(next), a = _cardAlerts(h), h3n = _cardH3(h), lg = legendOf(h, h3n);
      if (!holding && sigOf(h, a.alerts, lg.key) !== keep.sig) return false;
      hostIn = next; host = h; h3 = h3n;
      alerts = a.alerts; alertOpenings = a.openings;
      abSet = host.house3d && host.house3d.settings ? host.house3d.settings : {};
      allLights = Object.values(host.lightsByEid || {});
      if (layer && layer.node.parentNode) {
        const nb = layerBar();
        const act = next.keepFocused && layer.node.getRootNode ? layer.node.getRootNode().activeElement : null;
        if (nb.key !== layer.key && !(act && layer.node.contains(act))) { layer.node.parentNode.replaceChild(nb.node, layer.node); layer = nb; }
      }
      if (scr) scr.paint();
      if (sceneRow) sceneRow.update(scenesFlat(host));
      cornersMount();
      placeOverlays();
      if (keepHomes) keepHomes();
      // A new drawing (the zoom or the codes changed it whole) empties the
      // stage for a moment, and the browser takes the pan back to 0,0: put
      // it back where it was, as a new card does (view.scrollLeft below).
      const sl = view.scrollLeft, stp = view.scrollTop;
      rebuildISO();
      if (drawnWhole) {
        if (sl !== undefined) isoDiv.scrollLeft = sl;
        if (stp !== undefined) isoDiv.scrollTop = stp;
      }
      return true;
    };
    Object.assign(keep, { card: mapCard, refresh, sig: sigOf(host, alerts, legend.key), drop: () => { if (flatMenu) flatMenu.close(); if (homes) homes.dispose(); } });
  }
  // Restore the pan position a previous rebuild of this same card saved
  // (see the scroll listener above) — skipped on the very first-ever
  // mount, where there is nothing to restore yet and 0,0 is already
  // correct.
  //
  // mapCard is still DETACHED here — the caller appends the div this
  // function returns into the live document only after it gets it back —
  // and setting scrollLeft/scrollTop on a detached element (scrollWidth/
  // clientWidth both 0) doesn't just silently no-op, it actively CLAMPS
  // whatever was asked for down to 0 at the moment of assignment; the
  // value doesn't become "pending" and pick up correctly once attached.
  //
  // v0.38.60/61 deferred this via setTimeout, which reliably ran AFTER
  // the caller's own appendChild (JS between the two is one uninterrupted
  // script, so attachment always finishes first) — but setTimeout is a
  // MACROtask, and the browser gets a chance to paint a frame between the
  // end of the current script and the next macrotask running. That frame
  // paints at scrollLeft/scrollTop 0. At 100% zoom that's a small, easy
  // to miss jump; zoomed in — where the drawing is far wider than the
  // stage — it's a full jump to the top-left corner, reading as "flicker"
  // or "everything gets pushed to the sides" (the owner). queueMicrotask
  // instead: microtasks are guaranteed to drain BEFORE the next paint, no
  // exceptions, so there is no frame left for the wrong position to ever
  // be visible in — and unlike requestAnimationFrame, they still run in a
  // backgrounded tab (this Atlas panel is routinely a wall-kiosk tab that
  // isn't always the OS's focused window).
  if (view.scrollLeft !== undefined || view.scrollTop !== undefined) {
    queueMicrotask(() => {
      if (view.scrollLeft !== undefined) isoDiv.scrollLeft = view.scrollLeft;
      if (view.scrollTop !== undefined) isoDiv.scrollTop = view.scrollTop;
    });
  }
  // On the first card that has floors to draw; every later one leaves the page
  // where it is. A microtask, as above: the card has to be on screen to be measured.
  if (view.scrollToChosen && sortedLevels.length) {
    view.scrollToChosen = false;
    queueMicrotask(() => chosenIntoView(view.focusIdx));
  }
  return mapCard;
}

// ── The light index table (+ unassigned/loading notice) ──────────────────────
// Extra host fields used here:
//   callWS(msg) → Promise             for the Assign-room dropdown
//   toast(msg, isError)
//   onRowClick(l)                     sidebar: toggle — tab: select
//   onSelectForPlacement(l)           optional; the code column's own click —
//                                     always arms for map placement, bypassing
//                                     onRowClick's per-type rules (tab only)
//   onRowLongPress(l)                 optional; sidebar: effects popup (500ms hold)
//   onToggleHidden(eid)               persist + re-render
//   afterAssign()                     invalidate registry cache + re-render
// ── The poll's table, kept (host.keepTable: the sidebar's 5 s tick) ─────────
// The sidebar builds its page afresh every poll, and the index under the map
// is most of it: a row per device, and laying a new table out again is most
// of an update's time. So the sidebar hands in one object it keeps
// (host.keepTable) and the table card stays on screen: a row is built again
// only when what it is built from changed (its device, its state word), the
// header line only when its counts did, and anything else the table reads
// from the host (TABLE_HOST_KEYS: a filter, the sort, hidden lights, a
// setting, another map) builds the whole card again, as before. A kept row's
// handlers reach the newest host through keep.proxy, and the device it holds
// is the same as the newest one, field for field. host.keepFocused (the poll):
// a row or header holding the focused control is not replaced. The Mapping
// tab hands no keepTable: a new card every time, as ever.
export const TABLE_HOST_KEYS = ["afterAssign", "callWS", "classFilter", "doorCircleArmedEid", "doorCircleM",
  "doorInvertByEid", "doorLinkedIds", "doorLockByEid", "doorMaterialByEid", "doorOpenerByEid", "doorOpenerCandidates",
  "floodLatches", "focusRowEid", "hiddenEids", "keepFocused", "keepTable", "lightsLoading", "lockCandidates", "model",
  "onBuildFromRelays", "onConfigureDoor", "onFloodReset", "onLinkDoorLock", "onLinkDoorOpener", "onNotLeakSensor", "onPlaceRow",
  "onRevertUntouched", "onRowClick", "onRowLongPress", "onRowMore", "onSelectForPlacement", "onTableClassFilter",
  "onTableHealthFilter", "onTableSort", "onToggleDoorInvert", "onToggleDoorSteel", "onToggleHidden", "onTypeOverride",
  "onUnlinkDoor", "onUseTwin", "placeQueue", "selectedEids", "tableClassFilter", "tableHealthFilter", "tableSort", "toast", "typeOverrides",
  "zigbeeTwins"];
const _TABLE_SIG_SKIP = new Set(["keepFocused", "keepTable", "model"]);
// What the card is built from, besides the devices: a function as "fn" (only
// whether it is there shows), a Set as its sorted members; the map by identity.
function _tableSig(host){
  return JSON.stringify(TABLE_HOST_KEYS.filter(k => !_TABLE_SIG_SKIP.has(k)).map(k => {
    const v = host[k];
    return typeof v === "function" ? "fn" : v instanceof Set ? [...v].sort() : v === undefined ? null : v;
  }));
}
// Lays want as parent's children: the ones not wanted come out first, then
// each is put where it belongs. A kept node already in its place is never
// moved (a node taken out and put back is styled and laid out again).
export function layChildren(parent, want){
  const wanted = new Set(want);
  for (const n of [...parent.childNodes]) if (!wanted.has(n)) parent.removeChild(n);
  want.forEach((n, i) => { if (parent.childNodes[i] !== n) parent.insertBefore(n, parent.childNodes[i] || null); });
}

export function buildLightsTable(hostIn, lights){
  const keep = hostIn.keepTable || null;
  let host = hostIn;
  if (keep) {
    keep.host = hostIn;
    host = keep.proxy || (keep.proxy = new Proxy({}, { get: (_, k) => keep.host[k], has: (_, k) => k in keep.host }));
  }
  const { el } = host;
  const hidden = host.hiddenEids;
  // The last tick's card, when it is still on screen and built from the same.
  const sig = keep ? _tableSig(hostIn) : null;
  const reuse = !!(keep && keep.root && keep.root.isConnected && keep.sig === sig && keep.model === hostIn.model && !hostIn.focusRowEid);
  const active = reuse && hostIn.keepFocused ? ((keep.root.getRootNode && keep.root.getRootNode().activeElement) || null) : null;
  const holds = (n) => !!(active && n && (n === active || n.contains(active)));
  // The card wrapper lives HERE, not in the hosts — same objects AND same
  // layout in both views.
  const root = reuse ? keep.root : el("div", { class: "card lv-tablecard lv-index" });
  const top = [];   // the note and the header line, before the table

  const unassigned = lights.filter(l => !l.area_name && !hidden.has(l.entity_id));
  if (host.lightsLoading) {
    top.push(el("div", { class: "lv-note" }, t("Loading room assignments…")));
  } else if (unassigned.length) {
    top.push(el("div", { class: "lv-note" },
      t("{n} light(s) not assigned to a room — shown in index only.", { n: unassigned.length })));
  }

  const hiddenCount = lights.filter(l => hidden.has(l.entity_id)).length;
  // The filter pulldown and sort are LIST controls — independent of the
  // map's own layer chips (host.classFilter dims the map; this hides rows
  // in the table instead, the standard meaning of "filter" for a list) so
  // picking a class here never has the side effect of changing what the
  // map shows, which nothing asked for.
  // An inverted door's "left open" is its "off" held for hours: gatherLights
  // can't know the barrier's invert, so its health is read again here,
  // before the filter, the count and the sort (round 7).
  const _inv = host.doorInvertByEid || {};
  for (const l of lights) {
    if (l.isDoor && _inv[l.entity_id]) { const hh = healthOf(l, Date.now(), true); l.healthy = hh.healthy; l.healthReason = hh.reason; }
  }
  const tableFilter = host.tableClassFilter || "all";
  const healthFilter = !!host.tableHealthFilter;
  const byClass = tableFilter === "all" ? lights : lights.filter(l => lightClassOf(l) === tableFilter);
  const filtered = healthFilter ? byClass.filter(l => !l.healthy) : byClass;
  const unhealthyCount = lights.filter(l => !l.healthy).length;
  top.push(el("div", { class: "lv-tbl-head" }, [
    el("span", { class: "lv-tbl-title" }, t("Light Index")),
    el("span", { class: "lv-count" }, (tableFilter === "all" && !healthFilter) ? String(lights.length) : `${filtered.length} / ${lights.length}`),
    hiddenCount ? el("span", { class: "lv-hint" }, t("{n} hidden from map", { n: hiddenCount })) : null,
    host.zigbeeTwins && host.zigbeeTwins.hidden ? el("span", { class: "lv-hint", "data-zigbee-hidden": String(host.zigbeeTwins.hidden) }, host.zigbeeTwins.note) : null,
    ...(host.onTableHealthFilter ? [(() => {
      const btn = el("button", {
        class: "lv-act" + (healthFilter ? " primary" : ""),
        title: unhealthyCount
          ? t("{n} device(s) test unhealthy right now", { n: unhealthyCount })
          : t("Every device is healthy right now"),
        onclick: () => host.onTableHealthFilter(!healthFilter),
      }, healthFilter ? t("Showing unhealthy only ✕") : t("Show unhealthy only") + (unhealthyCount ? ` (${unhealthyCount})` : ""));
      return btn;
    })()] : []),
    ...(host.onTableClassFilter ? [(() => {
      const present = new Set(lights.map(l => lightClassOf(l)));
      // No auto right-margin: this card can be far wider than the viewport
      // (it matches the isometric map beside it), and a control shoved to
      // the far edge of a 1700px row is invisible without scrolling. It
      // sits right next to the title instead, so it is always on-screen.
      const sel = document.createElement("select");
      sel.className = "lv-select";
      sel.title = t("Filter the list by device type");
      for (const [cls, label] of lightClasses()) {
        if (cls !== "all" && !present.has(cls)) continue;
        const o = el("option", { value: cls }, cls === "all" ? t("All types") : label);
        if (cls === tableFilter) o.selected = true;
        sel.appendChild(o);
      }
      sel.addEventListener("change", () => host.onTableClassFilter(sel.value));
      return sel;
    })()] : []),
  ]));
  // The note and the header line come again when what they say does.
  const headSig = keep ? JSON.stringify([unassigned.length, hiddenCount, filtered.length, lights.length, unhealthyCount,
    [...new Set(lights.map(l => lightClassOf(l)))].sort()]) : null;
  if (!reuse) for (const n of top) root.appendChild(n);
  else if (keep.headSig !== headSig && !keep.top.some(holds)) {
    const anchor = keep.top.length ? keep.top[keep.top.length - 1].nextSibling : root.firstChild;
    for (const n of keep.top) root.removeChild(n);
    for (const n of top) root.insertBefore(n, anchor);
    keep.top = top; keep.headSig = headSig;
  }

  // 2026-09-22: "add this to the mapping atlas section under the
  // devices filter pull down. That's where I wanted it, leave it where it
  // is as well" — his original request named this SAME spot ("In the
  // filter, and at the bottom of the list") alongside Devices -> Door
  // Openers, which is where the wizard actually got built first. Rather
  // than a second implementation, this jumps straight into that one —
  // same "all avenues lead to the same tool" shape the on-map wall-opening
  // circle tool already uses. host-gated (builder only, paid, not
  // preview) so it's absent from the sidebar Atlas panel, which has no
  // Devices section of its own to land in.
  if (host.onBuildFromRelays && !reuse) {
    root.appendChild(el("div", { style: "padding:0 12px 10px;border-bottom:1px solid #1b3526" },
      el("button", { class: "lv-act", onclick: host.onBuildFromRelays },
        t("+ Build an opener, lock, or light from relays"))));
  }

  // Sortable headers, the standard three-state cycle: click an unsorted
  // column to sort it ascending, click again for descending, a third click
  // returns to the natural (room, then name) order. The cycling logic
  // lives here, once, so both hosts' onTableSort is a plain setter.
  const sortState = host.tableSort || null;
  const COLUMNS = [
    ["code", t("Code"), (l) => l.code || ""],
    ["name", "Light", (l) => (l.friendly_name || "").toLowerCase()],
    ["room", t("Room"), (l) => (l.area_name || "").toLowerCase()],
    ["health", "Health", (l) => (l.healthy ? 1 : 0)],
    ["brand", t("Brand"), (l) => (l.brand || "").toLowerCase()],
    // Sorted on exactly what the State column DISPLAYS — a temperature
    // reading numerically (so 105° sorts above 68°, not alphabetically),
    // everything else by its actual on/off. stateWordOf's sortValue IS that
    // displayed value (Phase 2a follow-up, 2026-09-19) — this used to be a
    // fourth independent hand-written copy of the same per-class chain as
    // openAggregateSheet and this table's own render chain below; one of
    // those three had already drifted (the flood latch was invisible to
    // this exact sort key until fixed by hand, separately, the same day).
    ["state", t("State"), (l) => { const sw = stateWordOf(l, host.floodLatches, host.doorInvertByEid); return sw ? sw.sortValue : (l.state === "on" ? 1 : 0); }],
  ];
  // cls: lv-narrow / lv-slim / lv-phone, a column that steps aside when the index is
  // narrower than 480px (lv-narrow) / 360px (lv-slim, lv-phone) (styles.css .lv-index).
  const th = (key, label, extraStyle, cls) => {
    if (!key || !host.onTableSort) return el("th", { class: cls || "", style: extraStyle || "" }, label);
    const active = sortState && sortState.column === key;
    const arrow = active ? (sortState.dir === "asc" ? " ▲" : " ▼") : "";
    return el("th", {
      class: cls || "",
      style: `cursor:pointer;user-select:none;${extraStyle || ""}`,
      title: t("Sort by {column}", { column: label }),
      onclick: () => {
        const next = !active ? { column: key, dir: "asc" }
          : sortState.dir === "asc" ? { column: key, dir: "desc" }
          : null;
        host.onTableSort(next);
      },
    }, label + arrow);
  };
  // An empty Type column (no override control: below Pro) steps aside with
  // Health and Brand; the Pro pulldown only on a phone, so it stays in the
  // desktop builder's 440px column.
  const typeNarrow = host.onTypeOverride ? "lv-phone" : "lv-narrow";
  const tbl = reuse ? null : el("table", { class: "table lv-table", style: "width:100%" });
  if (tbl) tbl.appendChild(el("thead", {}, el("tr", {}, [
    th("code", t("Code")),
    th("name", "Light"),
    th("room", t("Room")),
    th("health", "Health", "text-align:center", "lv-slim"),
    th("brand", t("Brand"), "", "lv-narrow"),
    th("state", t("State")),
    th(null, t("Type"), "text-align:center", typeNarrow),
    th(null, t("Map"), "width:60px;text-align:center"),
  ])));
  const tbody = reuse ? keep.tbody : el("tbody");
  const placements = (host.model && host.model.light_positions_m) || {};
  if (sortState) {
    const key = COLUMNS.find(([k]) => k === sortState.column)[2];
    const dir = sortState.dir === "asc" ? 1 : -1;
    lights = [...filtered].sort((a, b) => {
      const av = key(a), bv = key(b);
      return av < bv ? -dir : av > bv ? dir : 0;
    });
  } else {
    lights = filtered;
  }
  const selected = host.selectedEids || null;
  const queued = host.placeQueue || null;
  // Kept: each row with what it was built from (its device, field for field,
  // and its state word, which reads the clock).
  const rowsNow = keep ? new Map() : null, rowsOut = [];
  for (const l of lights) {
    let rowSig = null;
    if (keep) {
      rowSig = JSON.stringify([l, stateWordOf(l, host.floodLatches, host.doorInvertByEid) || null]);
      const old = reuse && !rowsNow.has(l.entity_id) ? keep.rows.get(l.entity_id) : null;
      if (old && (old.sig === rowSig || holds(old.row))) { rowsNow.set(l.entity_id, old); rowsOut.push(old.row); continue; }
    }
    const on = l.isLock ? l.state === "locked" : l.state === "on";
    const isHidden = hidden.has(l.entity_id);
    // A row filtered out by the layer chips dims like its marker does; a
    // selected row (builder multi-select) is lit so the map and the index
    // point at the same things.
    const dimmed = !classMatches(l, host.classFilter);
    const isSel = !!(selected && selected.has(l.entity_id));
    // Captured from the code cell's own swatch icon below, so the row's
    // long-press ring (see onRowLongPress wiring, further down) has an
    // existing SVG to draw into instead of needing one of its own.
    let codeSwatchSvg = null;
    const row = el("tr", { "data-eid": l.entity_id,
      class: isSel ? "lv-row-sel" : "",
      style: `cursor:pointer;opacity:${isHidden ? "0.45" : (dimmed ? "0.4" : "1")}` }, [
      // Code + the same outline the map draws, so a row and its marker are
      // recognisably the same object. W-series purple = WLED-class,
      // P-series blue = an ESPHome-style partition segment, F green = fan,
      // M blue = motion sensor, T orange = temperature, Q teal = air quality.
      // Its own click target, separate from the row's: the row click carries
      // a per-type action (motion opens its activity history, free tier
      // toggles), which for motion means there is otherwise NO way to
      // re-select an already-placed sensor for map placement at all — this
      // column exists specifically to arm a device for placement and must
      // not be redirected by those per-type rules.
      el("td", {
        // A door/window has no point on the map to select FOR — it is a
        // section of wall, configured in Rooms (see the Map column below),
        // so this column's "arm for placement" click is switched off for it
        // rather than arming a placement that can never mean anything.
        style: "white-space:nowrap" + (host.onSelectForPlacement && !l.isDoor ? ";cursor:pointer" : ""),
        title: host.onSelectForPlacement && !l.isDoor ? t("Select for map placement") : undefined,
        onclick: host.onSelectForPlacement && !l.isDoor ? (e) => { e.stopPropagation(); host.onSelectForPlacement(l); } : undefined,
      }, (() => {
        const swatch = classBorder(l, "#52b788");
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("width", "15"); svg.setAttribute("height", "15");
        svg.setAttribute("viewBox", "0 0 15 15");
        svg.setAttribute("style", "vertical-align:-2px;margin-right:5px");
        svg.innerHTML = shapeSvg(l.shape, 7.5, 7.5, 5.6, `fill="none" stroke="${swatch}" stroke-width="1.6"`);
        codeSwatchSvg = svg;
        return [svg, el("span", { style: `font-family:monospace;font-weight:700;color:${swatch};font-size:12px` }, l.code)];
      })()),
      el("td", { class: "lv-name" }, (() => {
        // A duplicate copy still placed or linked (withoutZigbeeDuplicates): which one PadSpan uses, and in the
        // builder the button that moves it there.
        const w = host.zigbeeTwins && host.zigbeeTwins.rows && host.zigbeeTwins.rows[l.entity_id];
        return w ? [l.friendly_name, el("div", { class: "lv-hint", "data-zigbee-twin": l.entity_id, style: "color:#fbbf24;white-space:normal" }, [
          w.text, w.twin && host.onUseTwin ? el("button", { class: "lv-act", style: "margin-left:6px",
            onclick: (e) => { e.stopPropagation(); host.onUseTwin(l, w.twin); } }, w.button) : null,
        ])] : l.friendly_name;
      })()),
      el("td", { class: "muted lv-room" }, l.area_name
        ? el("span", {}, l.area_name)
        : host.lightsLoading
        ? el("span", {}, "…")
        : (() => {
            const areas = host.model?.areas || [];
            if (!areas.length) return "—";
            const sel = document.createElement("select");
            sel.className = "lv-select";
            sel.appendChild(el("option", { value: "" }, t("Assign room…")));
            for (const a of [...areas].sort((x, y) => x.name.localeCompare(y.name))) {
              sel.appendChild(el("option", { value: a.id }, a.name));
            }
            sel.addEventListener("click", e => e.stopPropagation());
            sel.addEventListener("change", async () => {
              if (!sel.value) return;
              sel.disabled = true;
              try {
                await host.callWS({ type: "config/entity_registry/update", entity_id: l.entity_id, area_id: sel.value });
                host.toast(t("Assigned {name} to room", { name: l.friendly_name }));
                host.afterAssign();
              } catch (e) {
                host.toast(t("Couldn't put it in that room: {why}", { why: errorText(e) }), true);
                sel.disabled = false;
              }
            });
            return sel;
          })()
      ),
      el("td", { class: "lv-slim", style: "text-align:center" }, el("span", {
        title: l.healthy ? t("Healthy") : (l.healthReason || t("Unhealthy")),
        style: `display:inline-block;width:9px;height:9px;border-radius:50%;` +
               `background:${l.healthy ? "#52b788" : "#f87171"};` +
               (l.healthy ? "" : "box-shadow:0 0 4px #f87171bb"),
      })),
      el("td", { class: "muted lv-narrow", style: "font-size:11px" }, l.brand || "—"),
      el("td", {}, (() => {
        // stateWordOf (Phase 2a follow-up, 2026-09-19) — was four
        // independent hand-written chains across this file (this one, the
        // room/floor sheet's, and this table's own separate sort key);
        // two had already drifted into live bugs (a locked lock read "Off"
        // here once, the flood latch was invisible to the sort key).
        const sw = stateWordOf(l, host.floodLatches, host.doorInvertByEid);
        if (!sw) return el("span", { class: `lv-state ${on ? "on" : "off"}` }, on ? "ON" : "OFF");
        const stateSpan = el("span", { class: `lv-state ${sw.lit ? "on" : "off"}` }, sw.text);
        const notLeak = mayMarkNotLeak(l, host.floodLatches, host.onNotLeakSensor) ? notLeakButton(el, l.entity_id, host.onNotLeakSensor) : null;
        if (l.isFlood && sw.latched && host.onFloodReset) {
          const wrap = el("span", { style: "margin-left:6px;display:inline-block" });
          const makeResetBtn = () => {
            const b = el("button", { class: "btn tiny", style: "font-size:10px;padding:2px 8px" }, t("Reset"));
            b.addEventListener("click", (e) => {
              e.stopPropagation();
              wrap.innerHTML = "";
              const yes = el("button", { class: "btn tiny", style: "font-size:10px;padding:2px 8px;background:#7f1d1d;border-color:#dc2626;color:#fecaca" }, t("Yes, clear it"));
              const no = el("button", { class: "btn tiny", style: "font-size:10px;padding:2px 8px" }, t("No"));
              yes.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; host.onFloodReset(l.entity_id); });
              no.addEventListener("click", (e2) => { e2.stopPropagation(); wrap.innerHTML = ""; wrap.appendChild(makeResetBtn()); });
              wrap.appendChild(yes); wrap.appendChild(no);
            });
            return b;
          };
          wrap.appendChild(makeResetBtn());
          return el("span", {}, [stateSpan, wrap, notLeak]);
        }
        return notLeak ? el("span", {}, [stateSpan, notLeak]) : stateSpan;
      })()),
      // Its own column, next to State (2026-09-07: "we still need
      // another option next to state... a reassign to another device type
      // pulldown" — it used to be buried in the far-right actions column,
      // easy to miss among Place/Revert/Hide). Pro only (the Mapping tab
      // passes onTypeOverride only at pro; the sidebar and every lower tier
      // pass none): force the class when detection got it wrong. light.*
      // entities only — checked on the DOMAIN, not l.isFan/isMotion/isTemp:
      // a genuine fan./binary_sensor. entity's class really is its domain,
      // nothing to override, but a light.* already overridden to "fan"
      // (2026-09-07: "some light switches are fan switches") now
      // reads l.isFan===true too — gating on the derived flag would hide
      // the only way to revert it.
      el("td", { class: typeNarrow, style: "text-align:center" },
        (host.onTypeOverride && l.entity_id.startsWith("light.")) ? (() => {
          const sel = document.createElement("select");
          sel.className = "lv-select";
          sel.title = t("Override how PadSpan classes this light (Pro)");
          const cur = (host.typeOverrides || {})[l.entity_id] || "auto";
          for (const [kind, label] of lightTypeOverrides()) {
            const o = el("option", { value: kind }, label);
            if (kind === cur) o.selected = true;
            sel.appendChild(o);
          }
          sel.addEventListener("click", e => e.stopPropagation());
          sel.addEventListener("change", (e) => { e.stopPropagation(); sel.disabled = true; host.onTypeOverride(l.entity_id, sel.value); });
          return sel;
        })() : el("span", { class: "muted" }, "—")
      ),
      el("td", { class: "lv-map", style: "text-align:center" }, [
        // The visible way to the controls (sidebar): a "⋯" that opens the
        // card — the same card the hold opens, offered in plain sight.
        ...(host.onRowMore && isControllable(l) ? [el("button", {
          class: "lv-act", title: t("Controls"), style: "margin-right:6px",
          onclick: (e) => { e.stopPropagation(); host.onRowMore(l); },
        }, "⋯")] : []),
        // A door/window is never dragged to a point — it is a section of an
        // existing wall. This column shows its link status instead of a
        // Place button: the same information "placed" conveys for everything
        // else, in the terms that actually apply to a door (the owner,
        // 2026-09-08: the point-marker "placement" here "is not making any
        // sense"). Linking happens right here on the Lights map — click
        // Place, then click the map to drop a circle over the wall section,
        // drag it to fit (2026-09-09, from scratch: the earlier
        // wall-then-two-points picker "was never visible" and "impossible to
        // use"). Committing it is the SAME unsaved-changes bar every other
        // draft edit on this map already uses (2026-09-09: "the done
        // should be the commit normally used at the top, not it's own unique
        // thing") — this column only arms/cancels the gesture, it never
        // itself commits. Rooms → RF Barriers still works too — same
        // fabric, same fields, either surface.
        ...(l.isDoor ? (() => {
          if (host.doorLinkedIds && host.doorLinkedIds.has(l.entity_id)) {
            const isSteel = (host.doorMaterialByEid || {})[l.entity_id] === "metal";
            return [
              el("span", { class: "lv-hint", title: t("Shows open/closed on the map at the wall section it's linked to") }, t("🔗 Linked")),
              ...(host.onToggleDoorSteel ? [el("button", {
                class: "lv-act" + (isSteel ? " primary" : ""), style: "margin-left:6px",
                title: isSteel
                  ? t("Steel (12 dB) — click to change to a lighter material (6 dB)")
                  : t("Set this door/window itself to steel (12 dB), independent of the wall it's cut from"),
                onclick: (e) => { e.stopPropagation(); host.onToggleDoorSteel(l); },
              }, isSteel ? t("Steel ✓") : t("Steel"))] : []),
              // 2026-09-22: "you need an invert option for the door
              // sensors, since it shows the exact opposite of what's
              // actually going on" — same standing-toggle shape as Steel,
              // now reachable from the row he's actually using instead of
              // only from Rooms → RF Barriers.
              ...(host.onToggleDoorInvert ? [el("button", {
                class: "lv-act" + ((host.doorInvertByEid || {})[l.entity_id] ? " primary" : ""), style: "margin-left:6px",
                title: (host.doorInvertByEid || {})[l.entity_id]
                  ? t("Reading inverted — click to read it normally again")
                  : t("This sensor reports backwards (e.g. \"on\" actually means closed) — click to flip the reading"),
                onclick: (e) => { e.stopPropagation(); host.onToggleDoorInvert(l); },
              }, (host.doorInvertByEid || {})[l.entity_id] ? t("Inverted ✓") : t("Invert"))] : []),
              ...(host.onUnlinkDoor ? [el("button", {
                class: "lv-act", style: "margin-left:6px",
                title: t("Unlink from that wall section — the wall itself is left in place; Place then reappears here"),
                onclick: (e) => { e.stopPropagation(); host.onUnlinkDoor(l); },
              }, t("Unlink"))] : []),
              // The SAME wall opening's other two roles (2026-09-22:
              // "all of these sit on the opening... that wall opening") —
              // attached here rather than by dropping the circle tool a
              // second time, since the wall section already exists.
              ...(() => {
                const openerEid = (host.doorOpenerByEid || {})[l.entity_id];
                if (openerEid) {
                  const name = (host.doorOpenerCandidates || []).find(c => c.entity_id === openerEid)?.friendly_name || openerEid;
                  return [
                    el("span", { class: "lv-hint", style: "margin-left:8px", title: openerEid }, t("Opener: {name}", { name })),
                    ...(host.onLinkDoorOpener ? [el("button", {
                      class: "lv-act", style: "margin-left:4px",
                      title: t("Unlink the opener — the sensor link is untouched"),
                      onclick: (e) => { e.stopPropagation(); host.onLinkDoorOpener(l, null); },
                    }, "✕")] : []),
                  ];
                }
                if (!host.onLinkDoorOpener) return [];
                return [el("button", {
                  class: "lv-act", style: "margin-left:6px",
                  title: t("Link the opener (a cover, switch, button, or script marked in Devices → Door Openers) that moves this same opening"),
                  onclick: (e) => {
                    e.stopPropagation();
                    _pickEntityOverlay(t("Opener for {name}", { name: l.friendly_name || l.entity_id }), host.doorOpenerCandidates || [],
                      (eid) => host.onLinkDoorOpener(l, eid));
                  },
                }, t("+ Opener"))];
              })(),
              ...(() => {
                const lockEid = (host.doorLockByEid || {})[l.entity_id];
                if (lockEid) {
                  const name = (host.lockCandidates || []).find(c => c.entity_id === lockEid)?.friendly_name || lockEid;
                  return [
                    el("span", { class: "lv-hint", style: "margin-left:8px", title: lockEid }, t("Lock: {name}", { name })),
                    ...(host.onLinkDoorLock ? [el("button", {
                      class: "lv-act", style: "margin-left:4px",
                      title: t("Unlink the lock — the sensor link is untouched"),
                      onclick: (e) => { e.stopPropagation(); host.onLinkDoorLock(l, null); },
                    }, "✕")] : []),
                  ];
                }
                if (!host.onLinkDoorLock) return [];
                return [el("button", {
                  class: "lv-act", style: "margin-left:6px",
                  title: t("Link a lock to this same opening"),
                  onclick: (e) => {
                    e.stopPropagation();
                    _pickEntityOverlay(t("Lock for {name}", { name: l.friendly_name || l.entity_id }), host.lockCandidates || [],
                      (eid) => host.onLinkDoorLock(l, eid));
                  },
                }, t("+ Lock"))];
              })(),
            ];
          }
          if (!host.onConfigureDoor) return [el("span", { class: "lv-hint" }, t("Not linked"))];
          if (host.doorCircleArmedEid !== l.entity_id) {
            return [el("button", {
              class: "lv-act", style: "margin-right:6px",
              title: t("Click, then click the map to place a circle over the wall section"),
              onclick: (e) => { e.stopPropagation(); host.onConfigureDoor(l); },
            }, t("Place"))];
          }
          return [el("button", {
            class: "lv-act", style: "margin-right:6px",
            title: host.doorCircleM
              ? t("Discard the circle — Esc does this too")
              : t("Click the map to place a circle, then drag it to fit — Esc cancels"),
            onclick: (e) => { e.stopPropagation(); host.onConfigureDoor(null); },
          }, t("Cancel"))];
        })() : [
          ...(host.onPlaceRow && !placements[l.entity_id] ? [(() => {
            // The placement queue (builder): arm this light, then tap the map
            // where it is. Only offered while it has no position of its own.
            // 2026-09-15: "use the placement + symbol that is there
            // for other placements" — the SAME "+ " prefix this app already
            // uses for "+ Add room" / "+ Add a floor", not an invented bare
            // glyph. Queued reuses the SAME "◎ " prefix "◎ Queue all
            // unplaced" and "◎ N queued — tap the map" already use for
            // "armed, tap the map now" — one vocabulary, not two.
            const q = !!(queued && queued.has(l.entity_id));
            return el("button", {
              class: "lv-act" + (q ? " primary" : ""), style: "margin-right:6px",
              title: q ? t("Queued — tap the map to place it") : t("Place on the map — then tap where it is"),
              onclick: (e) => { e.stopPropagation(); host.onPlaceRow(l.entity_id); },
            }, q ? t("◎ Queued") : t("+ Place"));
          })()] : []),
          // A lock keeps its ordinary point marker above (it still has a
          // real physical spot, unlike a door/window sensor) — this is
          // ADDITIONAL: optionally link the SAME lock to the wall section
          // it's mounted in, so unlocked flashes red there too. The owner,
          // 2026-09-09: "use the same logic as the open door to build a
          // break in the wall that has the lock... use the basic
          // infrastructure for the open door build." Labelled "Link wall",
          // not "Place" — a lock row can show both buttons at once, and two
          // buttons both saying "Place" would be meaningless.
          ...(l.isLock && host.onConfigureDoor ? (() => {
            if (host.doorLinkedIds && host.doorLinkedIds.has(l.entity_id)) {
              const isSteel = (host.doorMaterialByEid || {})[l.entity_id] === "metal";
              return [
                el("span", { class: "lv-hint", title: t("Flashes red on the map, on the wall section it's linked to, whenever unlocked") }, t("🔗 Linked")),
                ...(host.onToggleDoorSteel ? [el("button", {
                  class: "lv-act" + (isSteel ? " primary" : ""), style: "margin-left:6px",
                  title: isSteel
                    ? t("Steel (12 dB) — click to change to a lighter material (6 dB)")
                    : t("Set this door/window itself to steel (12 dB), independent of the wall it's cut from"),
                  onclick: (e) => { e.stopPropagation(); host.onToggleDoorSteel(l); },
                }, isSteel ? t("Steel ✓") : t("Steel"))] : []),
                ...(host.onUnlinkDoor ? [el("button", {
                  class: "lv-act", style: "margin-left:6px",
                  title: t("Unlink from that wall section — the wall itself is left in place; Link wall then reappears here"),
                  onclick: (e) => { e.stopPropagation(); host.onUnlinkDoor(l); },
                }, t("Unlink"))] : []),
              ];
            }
            if (host.doorCircleArmedEid !== l.entity_id) {
              return [el("button", {
                class: "lv-act", style: "margin-right:6px",
                title: t("Click, then click the map to place a circle over the wall section it's mounted in"),
                onclick: (e) => { e.stopPropagation(); host.onConfigureDoor(l); },
              }, t("Link wall"))];
            }
            return [el("button", {
              class: "lv-act", style: "margin-right:6px",
              title: host.doorCircleM
                ? t("Discard the circle — Esc does this too")
                : t("Click the map to place a circle, then drag it to fit — Esc cancels"),
              onclick: (e) => { e.stopPropagation(); host.onConfigureDoor(null); },
            }, t("Cancel"))];
          })() : []),
        ]),
        // Undoes exactly what "touched" means above: a fixture with no size,
        // rotation, colour or forced class of its own has nothing to revert,
        // so the button only appears once there is something to step out of.
        ...(host.onRevertUntouched && lightIsTouched(l, host.typeOverrides, placements) ? [el("button", {
          class: "lv-act", style: "margin-right:6px",
          title: t("Clear this fixture's size, rotation, colour and class override — its position is kept"),
          onclick: (e) => { e.stopPropagation(); host.onRevertUntouched(l.entity_id); },
        }, t("Revert"))] : []),
        el("button", {
          class: "lv-act",
          onclick: (e) => {
            e.stopPropagation();
            host.onToggleHidden(l.entity_id);
          },
        }, isHidden ? t("Show") : t("Hide")),
      ]),
    ]);
    row.addEventListener("click", () => {
      if (row._lpFired) { row._lpFired = false; return; }
      host.onRowClick(l);
    });
    // Optional long-press (HOLD_MS) — the sidebar hangs the effects popup on
    // it so the plain tap stays the light switch; a host that passes no
    // handler (the Mapping tab) keeps plain clicks only. 2026-09-17 finding:
    // this was the one hold gesture in the app with no gold press-ring, no
    // touch-action of its own and no pointer capture — every marker hold
    // (wireUseSurface, the Atlas builder, the room-name long-press) already
    // has all three, so this looked scattered next to them: the same
    // "open effects" action gave a visual warning on the map and none at
    // all in the list. Reuses the code cell's own swatch icon as the ring's
    // canvas instead of adding a second SVG just for this.
    if (host.onRowLongPress) {
      row.style.touchAction = "none";
      let lpTimer = null, ringT = null, ring = null, capturedId = null;
      row.addEventListener("pointerdown", (ev) => {
        row._lpFired = false;
        // The row's own controls keep their clicks: with the pointer captured,
        // a mouse click lands on the row, which switches the light.
        if (ev.target?.closest?.("button,select,input,a,label")) return;
        try { row.setPointerCapture(ev.pointerId); capturedId = ev.pointerId; } catch (_) {}
        if (codeSwatchSvg) ringT = setTimeout(() => { ring = pressRing(codeSwatchSvg, 7.5, 7.5, 5.6); }, PRESS_RING_MS);
        lpTimer = setTimeout(() => {
          row._lpFired = true;
          if (ring) ring.classList.add("armed");
          host.onRowLongPress(l);
        }, HOLD_MS);
      });
      const lpCancel = () => {
        if (lpTimer) { clearTimeout(lpTimer); lpTimer = null; }
        if (ringT) { clearTimeout(ringT); ringT = null; }
        if (ring) { try { ring.remove(); } catch (_) {} ring = null; }
        if (capturedId !== null) { try { row.releasePointerCapture(capturedId); } catch (_) {} capturedId = null; }
      };
      row.addEventListener("pointerup", lpCancel);
      row.addEventListener("pointerleave", lpCancel);
      row.addEventListener("pointercancel", lpCancel);
      row.addEventListener("contextmenu", (e) => e.preventDefault());
    }
    if (keep && !rowsNow.has(l.entity_id)) rowsNow.set(l.entity_id, { sig: rowSig, row });
    if (reuse) rowsOut.push(row); else tbody.appendChild(row);
  }
  if (reuse) layChildren(tbody, rowsOut);
  else {
    tbl.appendChild(tbody);
    // A row still too wide for a narrow card (the builder's buttons) scrolls
    // here, inside the card, never the page (styles.css .lv-index).
    root.appendChild(el("div", { class: "lv-tblwrap" }, tbl));
  }
  if (keep) {
    Object.assign(keep, { root, sig, model: hostIn.model, tbody, rows: rowsNow });
    if (!reuse) Object.assign(keep, { top, headSig });
  }
  // Map → index: selecting a marker brings its row into view (the builder
  // sets focusRowEid for the render right after a map selection, only).
  if (host.focusRowEid) {
    const want = host.focusRowEid;
    // Two frames, not one: this table is built while its card is still
    // DETACHED (the host appends it after this returns, then the panel
    // swaps the whole view in), so the first frame is the swap itself and
    // only the second has real layout to measure against.
    const jump = () => {
      const r = [...tbody.querySelectorAll("tr")].find(t => t.getAttribute("data-eid") === want);
      if (!r || !r.scrollIntoView) return;
      // CENTRE, not "nearest" (2026-09-19: the hold "is missing the
      // right spot"). "nearest" parks the row flush against whichever edge
      // it came from — under the sticky toolbar/toast when it was above,
      // on the very bottom edge (behind a phone's browser chrome) when it
      // was below — and nothing marked WHICH row it was. inline:"nearest"
      // keeps a table wider than the screen from also jumping sideways.
      r.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
      r.classList.add("lv-row-flash");
      setTimeout(() => { try { r.classList.remove("lv-row-flash"); } catch (_) {} }, 2400);
    };
    requestAnimationFrame(() => requestAnimationFrame(jump));
  }
  return root;
}
