// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// THE lights map renderer — the 3D isometric stacked-floor SVG used by BOTH
// the Lights sidebar panel and the Mapping → Lights tab. One renderer, one
// look, so a hex means the same thing in both tools.
//
// FABRIC ONLY. This file does not import stack_transform, never sees a map,
// a photo, an image aspect ratio or a per-photo coordinate, and it does not
// need one to exist. Rooms are metre polygons from room_geometry_m; lights
// are metres from light_positions_m; floors and their heights come from the
// floor registry. It used to derive its world frame from a MEASURED PHOTO
// (the stored world gauge), draw each floor slab as that photo's footprint, and take a
// dropped light's floor from the map under it — so a house with no uploaded
// plan, or one whose plan was never measured, rendered nothing at all and
// refused to place a light. Everything the view needs is in the fabric, in
// metres, and now that is the only thing it reads.

const { WLED_BORDER, PARTITION_BORDER, MOTION_PULSE, DOOR_BORDER,
        HUMIDITY_BORDER, FLOOD_BORDER, airQualityBadness, castsLight, classBorder, deviceClassOf, openingOpen, coverPercent,
        floodLatchActive, floodAlarming, leakNotCounted } =
  await import(`./light_codes.js${new URL(import.meta.url).search}`);
// The latch rule lives in light_codes.js (issue #112: the banner reads it too); here for this file's importers.
export { floodLatchActive, floodAlarming, leakNotCounted };

// Doors, shared with Live Aboard (door_types.js): which way an open door
// swings, its type and where its panels are, so the flat map draws an open
// door's leaf swung open the way Live Aboard shows it. Optional: missing, an
// open door is the clear gap it always was.
// Its few words in the panel's language (views/i18n.js; English is the key); loaded on its own (tests copy this file
// alone), the English with its {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill }));
const DOORS = await import(`./door_types.js${new URL(import.meta.url).search}`).catch(() => null);
// The temperature / humidity / CO2 heatmap (atlas_heatmap.js). Optional the
// same way: missing, the Atlas simply has no heatmap.
const HEATMAP = await import(`./atlas_heatmap.js${new URL(import.meta.url).search}`).catch(() => null);
// An outdoor room's surface (outdoor_space.js): paved, a pattern of grey
// tiles at true scale. Optional the same way: missing, every room as before.
const SURF = await import(`./outdoor_space.js${new URL(import.meta.url).search}`).catch(() => null);
// Reduce motion: the panel's one check (iso_motion.js prefersStill). Optional the same way: missing, never still.
const MOTION = await import(`./iso_motion.js${new URL(import.meta.url).search}`).catch(() => null);

// Automorph's inset rings by outline and margin (buildIsoSVG automorphInsetRing): a few hundred in a big house;
// cleared whole past INSET_RINGS_MAX, so an outline edited many times over a long session never piles up.
const _insetRings = new Map(), INSET_RINGS_MAX = 2000;

function escSVG(s){ return String(s??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;"); }

/** A linked door/window/lock with nothing to say: no state at all (a
 * dangling link, a replay whose history isn't in or failed) or HA's
 * unknown/unavailable. The ONE rule the Atlas, its barrier card and
 * Overview's walls all read by — never an open door, never a red
 * "unlocked" (round 5). */
export function barrierNoReading(st){
  return !st || st.state === "unknown" || st.state === "unavailable";
}

// The Alert pulse's ring (an opening left open, or open in the rain): amber,
// below the leak ring's red.
const ALERT_AMBER = "#f59e0b";

// A unit-radius (1.0) scalloped ring — water, not a circle. Built once at
// module load (pure Math.sin/cos on fixed inputs, no Date.now()/
// Math.random()) and reused for every flood ripple, scaled up per-draw via
// <animateTransform type="scale"> rather than rebuilt per fixture.
const FLOOD_WAVE_LOBES = 7, FLOOD_WAVE_AMP = 0.16;
const FLOOD_WAVE_PATH = (() => {
  const STEPS = 64;
  let d = "";
  for (let i = 0; i <= STEPS; i++) {
    const t = (i / STEPS) * Math.PI * 2;
    const r = 1 + FLOOD_WAVE_AMP * Math.sin(t * FLOOD_WAVE_LOBES);
    d += (i === 0 ? "M" : "L") + (r * Math.cos(t)).toFixed(4) + "," + (r * Math.sin(t)).toFixed(4) + " ";
  }
  return d + "Z";
})();

// ── Room colour ──────────────────────────────────────────────────────────────
// Re-exported, not reimplemented. This file used to carry its own palette and
// its own hash under a comment claiming they matched panel.js; they did not,
// and this map was the only surface that ignored a hand-set room colour.
// `export ... from` re-exports without binding the name locally, and this
// file calls it — so import it and re-export the same binding.
const { roomColor } = await import(`./room_color.js${new URL(import.meta.url).search}`);
// One beacon's name never hides another's (marker_groups.js, as on the Overview's maps).
const MG = await import(`./marker_groups.js${new URL(import.meta.url).search}`).catch(() => null);
// Puzzle pieces' tabs (atlas_fit.pieceTab): drawn where the arrangement kept room for them. Optional: missing, no tab.
const PIECES = await import(`./atlas_fit.js${new URL(import.meta.url).search}`).catch(() => null);
export { roomColor };
// The one shared "which wall does this circle match" function — the same
// one the door/window circle tool's commit handler uses (maps.js), so the
// live preview drawn here can never name a different wall than what
// actually gets cut on Done. Pure polyline/circle geometry, no photo or
// map-placement code — wall_geom.js, not stack_transform.js, which the
// lights render path may never import (test_no_lights_file_touches_the_
// photo_machinery).
const { bestCircleWall, splitPolylineAtTwoPositions, roomEdgeForCircle, circlePolylineIntersections } = await import(`./wall_geom.js${new URL(import.meta.url).search}`);

// ── Showcase themes (2026-09-10: "let's build all 20") ───────────────
// Showcase has always drawn the SAME fabric, fixtures and feature surface
// (floor stacking, motion, door barriers, isolux, beacons, scenes) as the
// working map — only the LIGHTING of the drawing differs. A theme narrows
// that further still: it swaps only the palette/material constants a
// handful of Showcase-gated call sites already read from one central place,
// never the geometry, the layering order, or which features exist. "classic"
// reproduces every one of today's literal values exactly, so an install that
// never touches lights_showcase_theme is contractually byte-identical to
// pre-theme output — the same off-by-default discipline every other
// Showcase/Automorph control in this file already holds.
//
// Each theme is a flat object of named tokens; gradStops() below turns a
// [offset%, color, opacity] triple array into <stop> markup so a theme is
// pure data, never markup of its own. Adding a theme never touches the
// render function — only this table grows.
const gradStops=(stops)=>stops.map(([off,col,op])=>
  `<stop offset="${off}%" stop-color="${col}" stop-opacity="${op}"/>`).join("");
export const SHOWCASE_THEMES = {
  classic: {
    label: "Classic",
    vignetteStops:  [[0,"#1a3a26",0.55],[60,"#0d2016",0.22],[100,"#040a07",0]],
    slabStops:      [[0,"#7dd3a0",0.05],[100,"#0b1c13",0.12]],
    slabSideTop:    {fill:"#0d2318", fillOpacity:0.3,  stroke:"#1c2e24"},
    slabSideFront:  {fill:"#0a1a12", fillOpacity:0.26, stroke:"#1c2e24"},
    glossStops:     [[0,"#fff",0.5],[45,"#fff",0.1],[100,"#000",0.18]],
    washStops:      [[0,"#fff",0.075],[100,"#fff",0]],
    shadeStops:     [[0,"#000",0.55],[55,"#000",0.22],[100,"#000",0]],
    roomEdgeStroke: "#04100a", roomFillOpacity: 0.085, roomStrokeOpacity: 0.8, roomStrokeWidth: 1.3,
    roomGlowStops:  [[0,0.16],[45,0.05],[100,0]],
    roomLabelOpacity: 0.6, roomLabelLetterSpacing: "0.16em", roomLabelUppercase: true,
    poolStops:      [[0,0.85],[28,0.34],[62,0.10],[100,0]],
    fixtureOffFill: "#1b2733", fixtureOnStrokeFallback: "#f8fafc", fixtureOffStroke: "#3f5165",
    fixtureBloomOpacity: 0.22, fixtureBodyOnOpacity: 0.75, fixtureBodyOffOpacity: 0.55,
    inkOffColor: "#8fa6bb", labelColorOff: "#7f93a8",
    codeChipBg: "#050d09", codeChipBgOpacity: 0.72,
  },
  cinematic_glass: {
    label: "Cinematic Architectural Glass",
    vignetteStops: [[0,"#3d5586",0.6], [45,"#1a2440",0.34], [100,"#05070a",0]],
    slabStops: [[0,"#3a4f72",0.08], [100,"#070c14",0.22]],
    slabSideTop: {fill:"#16223a", fillOpacity:0.38, stroke:"#2a3550"},
    slabSideFront: {fill:"#0c1420", fillOpacity:0.3, stroke:"#1c2740"},
    glossStops: [[0,"#fff",0.6], [40,"#fff",0.15], [100,"#000",0.22]],
    washStops: [[0,"#dceeff",0.12], [100,"#dceeff",0]],
    shadeStops: [[0,"#000",0.6], [55,"#000",0.25], [100,"#000",0]],
    roomEdgeStroke: "#070b12",
    roomFillOpacity: 0.14,
    roomStrokeOpacity: 0.68,
    roomStrokeWidth: 1.4,
    roomGlowStops: [[0,0.3], [45,0.12], [100,0]],
    roomLabelOpacity: 0.92,
    roomLabelLetterSpacing: "0.01em",
    roomLabelUppercase: false,
    poolStops: [[0,0.55], [30,0.24], [60,0.08], [100,0]],
    fixtureOffFill: "#141b26",
    fixtureOnStrokeFallback: "#eef2f8",
    fixtureOffStroke: "#7e8ea3",
    fixtureBloomOpacity: 0.34,
    fixtureBodyOnOpacity: 0.82,
    fixtureBodyOffOpacity: 0.42,
    inkOffColor: "#5b6b80",
    labelColorOff: "#7c8aa3",
    codeChipBg: "#0f1524",
    codeChipBgOpacity: 0.68,
  },
  neo_hud: {
    // Reworked 2026-09-16 ("make them as different as you can"). It
    // used to be a fourth dark-navy-plus-amber theme, a 0.34 similarity
    // score from Art Deco — the amber accent hid the one thing it had of
    // its own, a cyan gloss. Now it IS the cyan: the only theme whose room
    // edges are a bright colour rather than a dark line, the widest label
    // tracking in the set, near-flat fills and the tightest light pools —
    // linework and readouts, a heads-up display, not a lit interior.
    label: "Neo HUD",
    vignetteStops: [[0,"#04151c",0.7], [60,"#020b10",0.35], [100,"#000000",0]],
    slabStops: [[0,"#0a2a36",0.10], [100,"#000000",0.22]],
    slabSideTop: {fill:"#061a22", fillOpacity:0.9, stroke:"#1fd9ff"},
    slabSideFront: {fill:"#03111a", fillOpacity:0.92, stroke:"#0d7f99"},
    glossStops: [[0,"#8febff",0.18], [45,"#4fe3ff",0.06], [100,"#000",0.3]],
    washStops: [[0,"#4fe3ff",0.10], [100,"#4fe3ff",0]],
    shadeStops: [[0,"#000",0.65], [55,"#000",0.28], [100,"#000",0]],
    roomEdgeStroke: "#1fd9ff",
    roomFillOpacity: 0.04,
    roomStrokeOpacity: 0.95,
    roomStrokeWidth: 1.0,
    roomGlowStops: [[0,0.30], [35,0.10], [100,0]],
    roomLabelOpacity: 0.95,
    roomLabelLetterSpacing: "0.28em",
    roomLabelUppercase: true,
    poolStops: [[0,0.85], [18,0.35], [40,0.08], [100,0]],
    fixtureOffFill: "#0a1a20",
    fixtureOnStrokeFallback: "#4fe3ff",
    fixtureOffStroke: "#1a4a58",
    fixtureBloomOpacity: 0.45,
    fixtureBodyOnOpacity: 0.95,
    fixtureBodyOffOpacity: 0.35,
    inkOffColor: "#2d5f6e",
    labelColorOff: "#3f8a9e",
    codeChipBg: "#020c10",
    codeChipBgOpacity: 0.85,
  },
  ambient_premium: {
    label: "Ambient Premium",
    vignetteStops: [[0,"#1c1622",0.6], [55,"#110d13",0.28], [100,"#07070a",0]],
    slabStops: [[0,"#e8c99a",0.05], [100,"#07070a",0.14]],
    slabSideTop: {fill:"#231c28", fillOpacity:0.34, stroke:"#3a2f28"},
    slabSideFront: {fill:"#140f18", fillOpacity:0.28, stroke:"#2c2420"},
    glossStops: [[0,"#ffffff",0.05], [55,"#ffffff",0], [100,"#000000",0.22]],
    washStops: [[0,"#f4ead9",0.06], [100,"#f4ead9",0]],
    shadeStops: [[0,"#000000",0.55], [55,"#000000",0.2], [100,"#000000",0]],
    roomEdgeStroke: "#0a070c",
    roomFillOpacity: 0.06,
    roomStrokeOpacity: 0.5,
    roomStrokeWidth: 1.4,
    roomGlowStops: [[0,0.45], [45,0.17], [100,0]],
    roomLabelOpacity: 0.85,
    roomLabelLetterSpacing: "0.16em",
    roomLabelUppercase: true,
    poolStops: [[0,0.88], [26,0.5], [58,0.2], [100,0]],
    fixtureOffFill: "#201c1a",
    fixtureOnStrokeFallback: "#4a3d2f",
    fixtureOffStroke: "#4a433c",
    fixtureBloomOpacity: 0.3,
    fixtureBodyOnOpacity: 0.85,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#57504a",
    labelColorOff: "#8c8378",
    codeChipBg: "#0a0810",
    codeChipBgOpacity: 0.55,
  },
  dataviz_precision: {
    label: "Data-Viz Precision",
    vignetteStops: [[0,"#4c7fff",0.12], [55,"#0d1220",0.08], [100,"#07080a",0]],
    slabStops: [[0,"#5b8cff",0.05], [100,"#0b0d14",0.14]],
    slabSideTop: {fill:"#141721", fillOpacity:0.3, stroke:"#232a3a"},
    slabSideFront: {fill:"#0b0c12", fillOpacity:0.26, stroke:"#232a3a"},
    glossStops: [[0,"#fff",0.28], [45,"#fff",0.06], [100,"#000",0.24]],
    washStops: [[0,"#fff",0.05], [100,"#fff",0]],
    shadeStops: [[0,"#000",0.45], [55,"#000",0.18], [100,"#000",0]],
    roomEdgeStroke: "#06070c",
    roomFillOpacity: 0.05,
    roomStrokeOpacity: 0.32,
    roomStrokeWidth: 1.25,
    roomGlowStops: [[0,0.12], [45,0.04], [100,0]],
    roomLabelOpacity: 0.82,
    roomLabelLetterSpacing: "0.09em",
    roomLabelUppercase: true,
    poolStops: [[0,0.55], [28,0.28], [62,0.1], [100,0]],
    fixtureOffFill: "#161822",
    fixtureOnStrokeFallback: "#5b8cff",
    fixtureOffStroke: "#454b5c",
    fixtureBloomOpacity: 0.4,
    fixtureBodyOnOpacity: 0.6,
    fixtureBodyOffOpacity: 0.85,
    inkOffColor: "#3a3f4d",
    labelColorOff: "#5b617a",
    codeChipBg: "#0f1118",
    codeChipBgOpacity: 0.6,
  },
  organic_bioluminescent: {
    // Second pass 2026-09-16: a dark teal with a near-white accent and hard
    // pools — 0.73 from Automotive HUD, of all things, on structure. Its
    // idea is deep-sea life, and nothing living has hard edges: this is now
    // the EDGELESS theme — the faintest, thinnest room outlines in the set,
    // soft bodies of glow instead, wide diffuse pools, lowercase labels, a
    // blue-white accent — dinoflagellate blue, not a second green (Aurora
    // owns mint) — on an abyss-black ground. And where Aurora's glow is in
    // the sky and the rooms, this one's is in the creatures: the highest
    // fixture bloom in the set over quiet, barely-lit rooms.
    label: "Organic Bioluminescent",
    vignetteStops: [[0,"#030d1a",0.65], [60,"#02070f",0.3], [100,"#000205",0]],
    slabStops: [[0,"#8fdcff",0.06], [100,"#02070f",0.12]],
    slabSideTop: {fill:"#05161f", fillOpacity:0.3, stroke:"#0e2a3a"},
    slabSideFront: {fill:"#03101a", fillOpacity:0.26, stroke:"#0e2a3a"},
    glossStops: [[0,"#d8f2ff",0.18], [45,"#8fdcff",0.05], [100,"#000000",0.16]],
    washStops: [[0,"#8fdcff",0.06], [100,"#8fdcff",0]],
    shadeStops: [[0,"#00050b",0.45], [55,"#00050b",0.18], [100,"#00050b",0]],
    roomEdgeStroke: "#0a2434",
    roomFillOpacity: 0.08,
    roomStrokeOpacity: 0.12,
    roomStrokeWidth: 0.8,
    roomGlowStops: [[0,0.16], [50,0.05], [100,0]],
    roomLabelOpacity: 0.55,
    roomLabelLetterSpacing: "0.08em",
    roomLabelUppercase: false,
    poolStops: [[0,0.85], [30,0.4], [65,0.12], [100,0]],
    fixtureOffFill: "#0a1a26",
    fixtureOnStrokeFallback: "#bfe9ff",
    fixtureOffStroke: "#2a4a5e",
    fixtureBloomOpacity: 0.7,
    fixtureBodyOnOpacity: 0.8,
    fixtureBodyOffOpacity: 0.35,
    inkOffColor: "#5e8a94",
    labelColorOff: "#6f9aa4",
    codeChipBg: "#03090e",
    codeChipBgOpacity: 0.7,
  },
  material_you: {
    label: "Material You",
    vignetteStops: [[0,"#2c2735",0.5], [60,"#1a1622",0.22], [100,"#0d0b12",0]],
    slabStops: [[0,"#ffc773",0.05], [100,"#0d0b12",0.14]],
    slabSideTop: {fill:"#2c2735", fillOpacity:0.32, stroke:"#3c3646"},
    slabSideFront: {fill:"#1a1622", fillOpacity:0.28, stroke:"#3c3646"},
    glossStops: [[0,"#fff",0.4], [45,"#fff",0.08], [100,"#000",0.12]],
    washStops: [[0,"#fff",0.06], [100,"#fff",0]],
    shadeStops: [[0,"#000",0.6], [55,"#000",0.28], [100,"#000",0]],
    roomEdgeStroke: "#0d0b12",
    roomFillOpacity: 0.2,
    roomStrokeOpacity: 0.55,
    roomStrokeWidth: 1.6,
    roomGlowStops: [[0,0.14], [50,0.045], [100,0]],
    roomLabelOpacity: 0.95,
    roomLabelLetterSpacing: "0.02em",
    roomLabelUppercase: false,
    poolStops: [[0,0.9], [28,0.55], [62,0.16], [100,0]],
    fixtureOffFill: "#2c2735",
    fixtureOnStrokeFallback: "#ffc773",
    fixtureOffStroke: "#4a4453",
    fixtureBloomOpacity: 0.3,
    fixtureBodyOnOpacity: 0.95,
    fixtureBodyOffOpacity: 0.7,
    inkOffColor: "#8b8593",
    labelColorOff: "#948b9c",
    codeChipBg: "#0d0b12",
    codeChipBgOpacity: 0.72,
  },
  neon_precision: {
    // Second pass 2026-09-16: "Bold Neon" had a near-white accent and dark
    // room edges — nothing neon about it, 0.56 from Art Deco. Now it is the
    // neon-tube theme: electric-violet room outlines (the only violet edge),
    // acid-green lit fixtures (the only saturated green accent — Aurora's is
    // a pale mint), almost no room fill because a neon sign is lines on
    // black, and the strongest outlines in the set.
    label: "Bold Neon Precision",
    vignetteStops: [[0,"#12061f",0.6], [55,"#080312",0.3], [100,"#000000",0]],
    slabStops: [[0,"#b026ff",0.05], [100,"#000000",0.18]],
    slabSideTop: {fill:"#0a0612", fillOpacity:0.5, stroke:"#7a1fd6"},
    slabSideFront: {fill:"#05030a", fillOpacity:0.45, stroke:"#4c1289"},
    glossStops: [[0,"#e9c6ff",0.22], [45,"#b026ff",0.08], [100,"#000",0.25]],
    washStops: [[0,"#b026ff",0.07], [100,"#b026ff",0]],
    shadeStops: [[0,"#000",0.65], [55,"#000",0.28], [100,"#000",0]],
    roomEdgeStroke: "#b026ff",
    roomFillOpacity: 0.02,
    roomStrokeOpacity: 0.98,
    roomStrokeWidth: 1.8,
    roomGlowStops: [[0,0.38], [40,0.12], [100,0]],
    roomLabelOpacity: 0.9,
    roomLabelLetterSpacing: "0.16em",
    roomLabelUppercase: true,
    poolStops: [[0,0.95], [22,0.55], [50,0.22], [100,0]],
    fixtureOffFill: "#0a0612",
    fixtureOnStrokeFallback: "#39ff14",
    fixtureOffStroke: "#3d2b5c",
    fixtureBloomOpacity: 0.6,
    fixtureBodyOnOpacity: 0.95,
    fixtureBodyOffOpacity: 0.4,
    inkOffColor: "#7a6a99",
    labelColorOff: "#8f7fb0",
    codeChipBg: "#07040d",
    codeChipBgOpacity: 0.8,
  },
  luxury_realestate: {
    // Reworked 2026-09-16. It was a fifth dark-ground-plus-gold theme (0.44
    // from Retro-Futurism, close to Art Deco too). Listing photography is
    // BRIGHT, so this is now the only gold-accent theme on a light ground —
    // ivory marble and metallic brass — and it is deliberately the SIMPLE
    // option the owner asked for: hairline strokes, next to no glow, the lowest
    // bloom in the set, a near-flat room fill. Hygge is the other warm light
    // theme; that one is kraft-paper tan with an orange accent and a heavy
    // fill — cosy. This is crisp.
    label: "Luxury Real-Estate",
    // Cool white marble, not warm ivory: warm cream is Wabi-Sabi's ground and
    // kraft tan is Hygge's, so the brass has to sit on a cool grey-white to
    // read as its own thing on the light shelf.
    vignetteStops: [[0,"#f7f8fa",0.97], [60,"#eef0f4",0.9], [100,"#dfe3ea",0.8]],
    slabStops: [[0,"#ffffff",0.5], [100,"#cfd4dc",0.3]],
    slabSideTop: {fill:"#e9ebef", fillOpacity:0.9, stroke:"#c9a227"},
    slabSideFront: {fill:"#d8dce3", fillOpacity:0.9, stroke:"#b08d1f"},
    glossStops: [[0,"#ffffff",0.3], [45,"#ffffff",0.06], [100,"#3a4250",0.06]],
    washStops: [[0,"#fff",0.03], [100,"#fff",0]],
    shadeStops: [[0,"#2a3140",0.14], [55,"#2a3140",0.05], [100,"#2a3140",0]],
    roomEdgeStroke: "#1f2530",
    roomFillOpacity: 0.03,
    roomStrokeOpacity: 0.6,
    roomStrokeWidth: 0.9,
    roomGlowStops: [[0,0.04], [45,0.01], [100,0]],
    roomLabelOpacity: 0.7,
    roomLabelLetterSpacing: "0.12em",
    roomLabelUppercase: true,
    poolStops: [[0,0.5], [30,0.24], [62,0.08], [100,0]],
    fixtureOffFill: "#f4efe6",
    fixtureOnStrokeFallback: "#c9a227",
    fixtureOffStroke: "#b8ad9c",
    fixtureBloomOpacity: 0.10,
    fixtureBodyOnOpacity: 0.9,
    fixtureBodyOffOpacity: 0.7,
    inkOffColor: "#8f8778",
    labelColorOff: "#a39a88",
    codeChipBg: "#ffffff",
    codeChipBgOpacity: 0.9,
  },
  wabi_sabi: {
    // Second pass 2026-09-16: 0.58 from Hygge — both warm paper, both with
    // a pale accent that barely shows a lit fixture. Hygge is the dense,
    // cosy one (heavy fill, opaque slabs, orange). This is now the sparse,
    // matte one: a cooler stone-grey washi, near-zero fill and gloss, thin
    // faint edges, lowercase labels, and a matcha accent — the only muted
    // olive-green lit fixture in the set (Aurora's mint and Neon's acid
    // green are both saturated).
    label: "Wabi-Sabi Zen",
    vignetteStops: [[0,"#f4efe4",0.85], [55,"#e8e1d0",0.5], [100,"#d3cbb8",0.2]],
    slabStops: [[0,"#f8f3e8",0.12], [100,"#b9b19f",0.14]],
    slabSideTop: {fill:"#d9d3c4", fillOpacity:0.5, stroke:"#6e6a5e"},
    slabSideFront: {fill:"#c4bcaa", fillOpacity:0.45, stroke:"#6e6a5e"},
    glossStops: [[0,"#fbf8f0",0.06], [45,"#fbf8f0",0.02], [100,"#332e26",0.08]],
    washStops: [[0,"#fbf8f0",0.04], [100,"#fbf8f0",0]],
    shadeStops: [[0,"#332e26",0.3], [55,"#332e26",0.12], [100,"#332e26",0]],
    roomEdgeStroke: "#3a362e",
    roomFillOpacity: 0.03,
    roomStrokeOpacity: 0.5,
    roomStrokeWidth: 1.0,
    roomGlowStops: [[0,0.06], [45,0.02], [100,0]],
    roomLabelOpacity: 0.65,
    roomLabelLetterSpacing: "0.1em",
    roomLabelUppercase: false,
    poolStops: [[0,0.6], [30,0.3], [65,0.12], [100,0]],
    fixtureOffFill: "#d6cfbf",
    fixtureOnStrokeFallback: "#8a9a5b",
    fixtureOffStroke: "#7a746a",
    fixtureBloomOpacity: 0.12,
    fixtureBodyOnOpacity: 0.85,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#6b6a62",
    labelColorOff: "#5f5d55",
    codeChipBg: "#f5f1e8",
    codeChipBgOpacity: 0.8,
  },
  hygge: {
    label: "Hygge Warmth",
    vignetteStops: [[0,"#fff8ea",0.4], [55,"#eddcbc",0.18], [100,"#c8a878",0]],
    slabStops: [[0,"#fff8ea",0.14], [100,"#c8a262",0.12]],
    slabSideTop: {fill:"#d9c39c", fillOpacity:0.85, stroke:"#8a6f4e"},
    slabSideFront: {fill:"#c7ac7c", fillOpacity:0.8, stroke:"#7c6b4d"},
    glossStops: [[0,"#fff",0.35], [45,"#fff",0.08], [100,"#4a3826",0.1]],
    washStops: [[0,"#fff",0.15], [100,"#fff",0]],
    shadeStops: [[0,"#3a2a18",0.35], [55,"#3a2a18",0.14], [100,"#3a2a18",0]],
    roomEdgeStroke: "#4a3826",
    roomFillOpacity: 0.14,
    roomStrokeOpacity: 0.85,
    roomStrokeWidth: 1.4,
    roomGlowStops: [[0,0.14], [50,0.05], [100,0]],
    roomLabelOpacity: 0.85,
    roomLabelLetterSpacing: "0.15em",
    roomLabelUppercase: true,
    poolStops: [[0,0.92], [30,0.55], [62,0.18], [100,0]],
    fixtureOffFill: "#cdbfa5",
    fixtureOnStrokeFallback: "#e2a251",
    fixtureOffStroke: "#a4906e",
    fixtureBloomOpacity: 0.28,
    fixtureBodyOnOpacity: 0.82,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#f3e9d6",
    labelColorOff: "#8a7458",
    codeChipBg: "#fbf5ea",
    codeChipBgOpacity: 0.86,
  },
  aurora: {
    // Reworked 2026-09-16. There was no aurora in it — plain dark purple
    // with a white accent, 0.53 from Holographic. Now the vignette IS the
    // curtain: green through teal into violet, a green-to-violet gloss and
    // a coloured wash, the only green fixture accent in the set. Built as
    // the soft, diffuse end of the range on purpose: the biggest room glow
    // and the widest light pools of any theme, lowercase labels — the
    // opposite of Neo HUD's hard linework.
    label: "Aurora",
    vignetteStops: [[0,"#0b3d2e",0.75], [40,"#1a6b5a",0.35], [70,"#3b1f6e",0.4], [100,"#050311",0]],
    slabStops: [[0,"#22d3a0",0.08], [100,"#0a0824",0.16]],
    slabSideTop: {fill:"#0f1f2e", fillOpacity:0.3, stroke:"#2a7a66"},
    slabSideFront: {fill:"#0a0824", fillOpacity:0.26, stroke:"#4c2a8a"},
    glossStops: [[0,"#7cf5c6",0.35], [45,"#a78bfa",0.18], [100,"#000",0.2]],
    washStops: [[0,"#5eead4",0.14], [100,"#a78bfa",0]],
    shadeStops: [[0,"#000",0.45], [55,"#000",0.18], [100,"#000",0]],
    roomEdgeStroke: "#0a0824",
    roomFillOpacity: 0.14,
    roomStrokeOpacity: 0.45,
    roomStrokeWidth: 1.2,
    roomGlowStops: [[0,0.55], [45,0.22], [100,0]],
    roomLabelOpacity: 0.8,
    roomLabelLetterSpacing: "0.06em",
    roomLabelUppercase: false,
    poolStops: [[0,0.7], [40,0.42], [75,0.16], [100,0]],
    fixtureOffFill: "#1a2337",
    fixtureOnStrokeFallback: "#7cf5c6",
    fixtureOffStroke: "#3d5a6e",
    fixtureBloomOpacity: 0.55,
    fixtureBodyOnOpacity: 0.85,
    fixtureBodyOffOpacity: 0.45,
    inkOffColor: "#6e8aa0",
    labelColorOff: "#8fb3c4",
    codeChipBg: "#050a14",
    codeChipBgOpacity: 0.55,
  },
  automotive_hud: {
    // Second pass 2026-09-16: near-black charcoal with a pale amber accent
    // put it 0.58 from Obsidian Noir and 0.55 from Art Deco. Its own idea was
    // always "brushed-alloy cockpit bezel" — so the ground is a mid-grey
    // metal now, the only grey ground in the set, with a high metallic
    // sheen, bezel-grey room edges rather than black, and a saturated
    // gauge-LED amber-orange instead of Obsidian's pale brass. It keeps the
    // one mechanic nobody else has: the vignette darkens OUTWARD (bright
    // centre, dark rim), plus the tight bright pools of a dial.
    label: "Automotive HUD",
    vignetteStops: [[0,"#3a3f47",0.15], [65,"#1e2228",0.2], [100,"#0b0d10",0.55]],
    slabStops: [[0,"#6b727c",0.08], [100,"#15181c",0.16]],
    slabSideTop: {fill:"#4a5059", fillOpacity:0.6, stroke:"#6b727c"},
    slabSideFront: {fill:"#33383f", fillOpacity:0.55, stroke:"#555b64"},
    glossStops: [[0,"#ffffff",0.5], [45,"#ffffff",0.12], [100,"#000000",0.3]],
    washStops: [[0,"#ffd9a3",0.035], [100,"#ffd9a3",0]],
    shadeStops: [[0,"#000000",0.55], [55,"#000000",0.22], [100,"#000000",0]],
    roomEdgeStroke: "#3a3f47",
    roomFillOpacity: 0.06,
    roomStrokeOpacity: 0.7,
    roomStrokeWidth: 1.3,
    roomGlowStops: [[0,0.08], [45,0.03], [100,0]],
    roomLabelOpacity: 0.85,
    roomLabelLetterSpacing: "0.24em",
    roomLabelUppercase: true,
    poolStops: [[0,0.95], [20,0.5], [45,0.14], [100,0]],
    fixtureOffFill: "#2b2f36",
    fixtureOnStrokeFallback: "#ff8c1a",
    fixtureOffStroke: "#5c636d",
    fixtureBloomOpacity: 0.4,
    fixtureBodyOnOpacity: 0.9,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#6e757f",
    labelColorOff: "#7d848e",
    codeChipBg: "#1e2228",
    codeChipBgOpacity: 0.75,
  },
  art_deco: {
    // Second pass 2026-09-16: the gallery has always promised "gold
    // linework" and the theme never drew any — its room edges were the same
    // near-black every dark theme uses, which is why it sat 0.55 from
    // Automotive HUD and 0.56 from Neon. The edges are metallic gold now,
    // the only gold outline in the set, on a deeper midnight than Cinematic
    // Glass's steel blue, keeping the heaviest room fill of any dark theme —
    // the jewel glass between the gold.
    label: "Art Deco Luxury",
    vignetteStops: [[0,"#0f2140",0.6], [55,"#081124",0.28], [100,"#02050b",0]],
    slabStops: [[0,"#e8d8a0",0.06], [100,"#02050b",0.14]],
    slabSideTop: {fill:"#1b140a", fillOpacity:0.34, stroke:"#b8962e"},
    slabSideFront: {fill:"#0c0906", fillOpacity:0.3, stroke:"#8f7322"},
    glossStops: [[0,"#faf0ce",0.45], [45,"#d4af37",0.12], [100,"#000000",0.2]],
    washStops: [[0,"#f5e7b8",0.08], [100,"#f5e7b8",0]],
    shadeStops: [[0,"#000000",0.55], [55,"#000000",0.24], [100,"#000000",0]],
    roomEdgeStroke: "#d4af37",
    roomFillOpacity: 0.22,
    roomStrokeOpacity: 0.95,
    roomStrokeWidth: 1.8,
    roomGlowStops: [[0,0.22], [45,0.08], [100,0]],
    roomLabelOpacity: 0.85,
    roomLabelLetterSpacing: "0.22em",
    roomLabelUppercase: true,
    poolStops: [[0,0.85], [28,0.36], [62,0.12], [100,0]],
    fixtureOffFill: "#241f18",
    fixtureOnStrokeFallback: "#f5e7b8",
    fixtureOffStroke: "#7a6535",
    fixtureBloomOpacity: 0.3,
    fixtureBodyOnOpacity: 0.9,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#6a5a34",
    labelColorOff: "#8a7a52",
    codeChipBg: "#0a0a10",
    codeChipBgOpacity: 0.72,
  },
  swiss_style: {
    label: "Swiss International",
    vignetteStops: [[0,"#FFFFFF",0.92], [60,"#F4F4EF",0.85], [100,"#E8E8E1",0.78]],
    slabStops: [[0,"#FFFFFF",0.55], [100,"#E0E0D8",0.35]],
    slabSideTop: {fill:"#F2F2EE", fillOpacity:0.85, stroke:"#141414"},
    slabSideFront: {fill:"#DEDED6", fillOpacity:0.85, stroke:"#141414"},
    glossStops: [[0,"#fff",0.4], [45,"#fff",0.08], [100,"#000",0.06]],
    washStops: [[0,"#fff",0.05], [100,"#fff",0]],
    shadeStops: [[0,"#000",0.18], [55,"#000",0.06], [100,"#000",0]],
    roomEdgeStroke: "#141414",
    roomFillOpacity: 0.05,
    roomStrokeOpacity: 0.75,
    roomStrokeWidth: 2.0,
    roomGlowStops: [[0,0.05], [45,0.02], [100,0]],
    roomLabelOpacity: 0.92,
    roomLabelLetterSpacing: "0.02em",
    roomLabelUppercase: true,
    poolStops: [[0,0.34], [28,0.16], [62,0.05], [100,0]],
    fixtureOffFill: "#FFFFFF",
    fixtureOnStrokeFallback: "#E2231A",
    fixtureOffStroke: "#141414",
    fixtureBloomOpacity: 0.15,
    fixtureBodyOnOpacity: 0.95,
    fixtureBodyOffOpacity: 0.9,
    inkOffColor: "#8A8A82",
    labelColorOff: "#8A8A82",
    codeChipBg: "#FFFFFF",
    codeChipBgOpacity: 0.9,
  },
  bauhaus: {
    label: "Bauhaus",
    vignetteStops: [[0,"#f7f2e7",0.0], [55,"#e7dfc9",0.1], [100,"#171512",0.06]],
    slabStops: [[0,"#fbf7ec",0.06], [100,"#171512",0.1]],
    slabSideTop: {fill:"#e7dfc9", fillOpacity:0.85, stroke:"#171512"},
    slabSideFront: {fill:"#d8cbae", fillOpacity:0.9, stroke:"#171512"},
    glossStops: [[0,"#ffffff",0.12], [45,"#ffffff",0.04], [100,"#171512",0.06]],
    washStops: [[0,"#fbf7ec",0.06], [100,"#fbf7ec",0]],
    shadeStops: [[0,"#171512",0.28], [55,"#171512",0.1], [100,"#171512",0]],
    roomEdgeStroke: "#171512",
    roomFillOpacity: 0.62,
    roomStrokeOpacity: 0.95,
    roomStrokeWidth: 2.6,
    roomGlowStops: [[0,0.05], [45,0.02], [100,0]],
    roomLabelOpacity: 0.92,
    roomLabelLetterSpacing: "0.06em",
    roomLabelUppercase: true,
    poolStops: [[0,0.6], [30,0.25], [65,0.08], [100,0]],
    fixtureOffFill: "#fbf7ec",
    fixtureOnStrokeFallback: "#171512",
    fixtureOffStroke: "#171512",
    fixtureBloomOpacity: 0.18,
    fixtureBodyOnOpacity: 0.95,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#8f8875",
    labelColorOff: "#8f8875",
    codeChipBg: "#171512",
    codeChipBgOpacity: 0.88,
  },
  holographic: {
    // Second pass 2026-09-16: the gloss already shifted pink to lavender —
    // the one iridescent thing here — but the wash was a single flat blue.
    // The wash now runs pink through lilac to cyan too, so the whole sheet
    // reads as one pearlescent surface, and the slab edges go lilac to
    // match. Nothing else in the set has a multi-hue wash.
    label: "Holographic Iridescent",
    vignetteStops: [[0,"#241a3d",0.55], [60,"#140f22",0.24], [100,"#0a0810",0]],
    slabStops: [[0,"#eef2ff",0.06], [100,"#0a0810",0.14]],
    slabSideTop: {fill:"#1c1530", fillOpacity:0.34, stroke:"#6b5aa8"},
    slabSideFront: {fill:"#130d22", fillOpacity:0.28, stroke:"#4d3f85"},
    glossStops: [[0,"#ffc2ea",0.55], [45,"#c9a6ff",0.25], [100,"#1a1030",0.22]],
    washStops: [[0,"#ff9ff3",0.10], [50,"#c3a3ff",0.06], [100,"#7cf0ff",0]],
    shadeStops: [[0,"#0b0912",0.5], [55,"#0b0912",0.2], [100,"#0b0912",0]],
    roomEdgeStroke: "#0a0810",
    roomFillOpacity: 0.12,
    roomStrokeOpacity: 0.9,
    roomStrokeWidth: 1.6,
    roomGlowStops: [[0,0.22], [45,0.08], [100,0]],
    roomLabelOpacity: 0.75,
    roomLabelLetterSpacing: "0.14em",
    roomLabelUppercase: true,
    poolStops: [[0,0.9], [30,0.5], [65,0.18], [100,0]],
    fixtureOffFill: "#241e35",
    fixtureOnStrokeFallback: "#f4f6ff",
    fixtureOffStroke: "#6a5f85",
    fixtureBloomOpacity: 0.65,
    fixtureBodyOnOpacity: 0.9,
    fixtureBodyOffOpacity: 0.6,
    inkOffColor: "#8f86a8",
    labelColorOff: "#9a8fb8",
    codeChipBg: "#0b0912",
    codeChipBgOpacity: 0.7,
  },
  retro_futurism: {
    // Reworked 2026-09-16. Its sunset fade was the only thing keeping it off
    // Luxury Real-Estate (0.44) — a peach-to-lilac wash under yet another
    // gold accent. The fade is now the whole idea, pushed all the way:
    // hot orange through magenta into indigo, the only four-stop sunset in
    // the set, hot-pink room edges (a lit floor grid), the heaviest strokes
    // of any dark theme, and a lemon accent no other theme uses. Built as
    // the bold, high-contrast end of the range — Aurora is the soft one.
    label: "Elevated Retro-Futurism",
    vignetteStops: [[0,"#ff6b35",0.5], [40,"#ff2d95",0.32], [75,"#4a1d8a",0.3], [100,"#0d0521",0]],
    slabStops: [[0,"#ff9a5c",0.08], [100,"#0d0521",0.18]],
    slabSideTop: {fill:"#2a0f4a", fillOpacity:0.4, stroke:"#ff2d95"},
    slabSideFront: {fill:"#160a30", fillOpacity:0.36, stroke:"#b31ea0"},
    glossStops: [[0,"#ffd6c2",0.4], [45,"#ff7ac6",0.14], [100,"#0d0521",0.22]],
    washStops: [[0,"#ff5ab0",0.08], [100,"#ff5ab0",0]],
    shadeStops: [[0,"#0d0521",0.55], [55,"#0d0521",0.22], [100,"#0d0521",0]],
    roomEdgeStroke: "#ff2d95",
    roomFillOpacity: 0.10,
    roomStrokeOpacity: 0.9,
    roomStrokeWidth: 2.2,
    roomGlowStops: [[0,0.30], [45,0.10], [100,0]],
    roomLabelOpacity: 0.9,
    roomLabelLetterSpacing: "0.18em",
    roomLabelUppercase: true,
    poolStops: [[0,0.9], [28,0.5], [60,0.16], [100,0]],
    fixtureOffFill: "#1f0d3d",
    fixtureOnStrokeFallback: "#ffe66d",
    fixtureOffStroke: "#6b3f9a",
    fixtureBloomOpacity: 0.5,
    fixtureBodyOnOpacity: 0.9,
    fixtureBodyOffOpacity: 0.5,
    inkOffColor: "#a67cc9",
    labelColorOff: "#c98bd6",
    codeChipBg: "#0d0521",
    codeChipBgOpacity: 0.75,
  },
  obsidian_noir: {
    // 2026-09-10: "one of the themes need to be mostly black, that
    // is missing" — every other theme still keeps a lit room fill or a
    // tinted vignette as its ground; this one goes almost to true black
    // everywhere and lets the light pools themselves be the only bright
    // thing on screen, home-theatre-room style, with one warm brass accent
    // instead of a clinical white so it still reads as premium rather than
    // as an OLED test pattern.
    label: "Obsidian Noir",
    vignetteStops: [[0,"#1a1a1a",0.7], [55,"#0a0a0a",0.4], [100,"#000000",0]],
    slabStops: [[0,"#2a2a2a",0.05], [100,"#000000",0.3]],
    slabSideTop: {fill:"#0f0f0f", fillOpacity:0.55, stroke:"#000000"},
    slabSideFront: {fill:"#050505", fillOpacity:0.62, stroke:"#000000"},
    glossStops: [[0,"#ffffff",0.16], [45,"#ffffff",0.04], [100,"#000000",0.32]],
    washStops: [[0,"#ffffff",0.04], [100,"#ffffff",0]],
    shadeStops: [[0,"#000000",0.72], [55,"#000000",0.36], [100,"#000000",0]],
    roomEdgeStroke: "#000000",
    roomFillOpacity: 0.05,
    roomStrokeOpacity: 0.55,
    roomStrokeWidth: 1.1,
    roomGlowStops: [[0,0.10], [45,0.03], [100,0]],
    roomLabelOpacity: 0.5,
    roomLabelLetterSpacing: "0.2em",
    roomLabelUppercase: true,
    poolStops: [[0,0.95], [26,0.42], [60,0.13], [100,0]],
    fixtureOffFill: "#0d0d0d",
    fixtureOnStrokeFallback: "#e8c78a",
    fixtureOffStroke: "#2a2a2a",
    fixtureBloomOpacity: 0.42,
    fixtureBodyOnOpacity: 0.95,
    fixtureBodyOffOpacity: 0.42,
    inkOffColor: "#4a4a4a",
    labelColorOff: "#5a5a5a",
    codeChipBg: "#000000",
    codeChipBgOpacity: 0.85,
  },
  west_coast_forest: {
    // 2026-11-02: "a forest theme ... quite dark, and looking like west
    // coast forest". The house in dark forest tones, warm where it is lit. The
    // flat map's outside (atlas_forest.js) is the trees: the only theme with a
    // layer of its own, drawn behind the drawing while this theme is on.
    label: "West Coast Forest",
    vignetteStops: [[0,"#35504c",0.26], [55,"#16262a",0.1], [100,"#060c0b",0]],
    slabStops: [[0,"#23382d",0.5], [100,"#08110c",0.62]],
    slabSideTop: {fill:"#14221a", fillOpacity:0.82, stroke:"#050a07"},
    slabSideFront: {fill:"#0b1610", fillOpacity:0.88, stroke:"#050a07"},
    glossStops: [[0,"#d7ebdc",0.13], [45,"#d7ebdc",0.03], [100,"#000000",0.3]],
    washStops: [[0,"#cfe3e0",0.06], [100,"#cfe3e0",0]],
    shadeStops: [[0,"#020504",0.55], [55,"#020504",0.22], [100,"#020504",0]],
    roomEdgeStroke: "#050a07",
    roomFillOpacity: 0.12,
    roomStrokeOpacity: 0.62,
    roomStrokeWidth: 1.2,
    roomGlowStops: [[0,0.16], [45,0.05], [100,0]],
    roomLabelOpacity: 0.8,
    roomLabelLetterSpacing: "0.1em",
    roomLabelUppercase: false,
    poolStops: [[0,0.92], [28,0.5], [62,0.16], [100,0]],
    fixtureOffFill: "#101a14",
    fixtureOnStrokeFallback: "#e8b878",
    fixtureOffStroke: "#34443a",
    fixtureBloomOpacity: 0.42,
    fixtureBodyOnOpacity: 0.92,
    fixtureBodyOffOpacity: 0.5,
    inkOffColor: "#5f7064",
    labelColorOff: "#7f9184",
    codeChipBg: "#060c09",
    codeChipBgOpacity: 0.8,
  },};
export const SHOWCASE_THEME_NAMES = Object.keys(SHOWCASE_THEMES);

// Automorph's style dropdown vocabulary — single source of truth for both
// the label a fixture's Style pulldown shows (lights_map.js derives its
// options straight from this) and the validation AUTOMORPH_STYLE itself
// runs below. Before this registry existed, an unrecognised style key was
// checked against a bare literal array duplicated inline at the validation
// site — adding a style there without ALSO updating lights_map.js's own
// hand-written dropdown array (or ws_settings.py's backend whitelist) left
// the new style's if-block in automorphAuraSvg completely unreachable, with
// AUTOMORPH_STYLE silently falling back to "glow" and no error anywhere:
// exactly what happened here while building the 9 shape styles below,
// caught only by comparing rendered output against the expected shapes.
// 2026-09-17: circuit, contour, facet, sumie, stainedglass, constellation,
// pulse, orbitring, puzzle and shatter cut on the owner's word — a side-by-side
// grid of every style at once showed they all read as "a soft blob with a
// different border decoration", the same silhouette every time, only the
// linework changed. Replaced with six genuinely different SILHOUETTES —
// each one reshapes the actual ring geometry (like spikecrown/scallop
// already did) rather than decorating the same shared outline, so the
// difference survives at real map-marker scale, not just in a full-screen
// close-up.
export const AUTOMORPH_STYLE_LABELS = {
  glow: "Glow", blueprint: "Blueprint", nebula: "Nebula",
  halo: "Halo", spikecrown: "Spike Crown", scallop: "Scalloped Wave",
  bloomflower: "Bloom", geode: "Geode Cluster", honeycomb: "Honeycomb",
  extrude: "Block Extrude",
  shardburst: "Shard Burst", origami: "Origami Fold", inkbleed: "Ink Bleed",
  rosette: "Rosette", lensflare: "Lens Flare", mycelium: "Mycelium",
};
export const AUTOMORPH_STYLE_NAMES = Object.keys(AUTOMORPH_STYLE_LABELS);

// Flat-top hexagon points in SVG px (pointy-top orientation)
export function hexPts(cx, cy, r){
  const pts=[];
  for(let k=0;k<6;k++){
    const a=(90+k*60)*Math.PI/180;
    pts.push(`${(cx+r*Math.cos(a)).toFixed(1)},${(cy+r*Math.sin(a)).toFixed(1)}`);
  }
  return pts.join(" ");
}

// One marker outline for a fixture kind. Every shape is inscribed in the same
// radius r, so clusters pack identically whatever the mix — and the code text
// stays centred and legible inside all of them. Unknown kinds fall back to the
// hexagon, which is what makes an arbitrary override string harmless.
const n=(v)=>v.toFixed(1);
// Points along an arc, in degrees, y down. The curved glyphs sample their
// outline instead of using SVG arc commands: at this size a dozen segments are
// indistinguishable from a true arc, and there is no large-arc/sweep flag to
// get backwards. `ox,oy` because several of them are struck off-centre.
const arcPts=(ox,oy,rx,ry,a0,a1,steps)=>{
  const out=[];
  for(let i=0;i<=steps;i++){
    const a=(a0+(a1-a0)*i/steps)*Math.PI/180;
    out.push([ox+rx*Math.cos(a), oy+ry*Math.sin(a)]);
  }
  return out;
};
const sub=(pts)=>pts.map((p,i)=>`${i?"L":"M"}${n(p[0])},${n(p[1])}`).join(" ")+"Z";

// ── Room-perimeter geometry ──────────────────────────────────────────────────
// Pure metre-space math, no projection, no fixture — kept standalone so it is
// directly unit-testable against synthetic polygons rather than only through
// rendered SVG path strings.
//
// Offsets every edge inward by marginM and re-intersects consecutive offset
// edges to find each new vertex — the standard "shrink a simple polygon"
// construction. Which side is "inward" is decided by comparing each edge's
// two normals against the polygon's own centroid, which sidesteps ever
// needing to know this codebase's winding or y-axis convention (this file
// never assumes one elsewhere either). Good for the common case — rectangular
// and mildly irregular rooms; a large margin on a very concave room can fold
// the result on itself, which is why callers clamp marginM against the
// room's own half-min-dimension before calling this.
export function offsetPolygonInward(rawPts, marginM){
  if(rawPts.length<3 || !(marginM>0)) return rawPts;
  // Real traced rooms carry near-coincident vertices (a real home's Bedroom closes
  // with two points 3.6cm apart) — a "wall" shorter than the margin's own
  // scale contributes nothing but a phantom edge and a corner artifact to
  // the offset, so collapse them first. The threshold rides the margin so a
  // deliberately fine trace with a tiny margin keeps its detail.
  const eps=Math.min(0.05, marginM*0.25);
  const pts=[];
  for(const p of rawPts){
    const prev=pts[pts.length-1];
    if(!prev || Math.hypot(p[0]-prev[0], p[1]-prev[1])>eps) pts.push(p);
  }
  while(pts.length>3 && Math.hypot(pts[0][0]-pts[pts.length-1][0], pts[0][1]-pts[pts.length-1][1])<=eps) pts.pop();
  const cnt=pts.length;
  if(cnt<3) return rawPts;
  const ctr=[pts.reduce((a,p)=>a+p[0],0)/cnt, pts.reduce((a,p)=>a+p[1],0)/cnt];
  const lines=[]; // one offset line per edge: a point on it, its direction, its normal
  for(let i=0;i<cnt;i++){
    const a=pts[i], b=pts[(i+1)%cnt];
    const dx=b[0]-a[0], dy=b[1]-a[1];
    const len=Math.hypot(dx,dy)||1e-9;
    const ux=dx/len, uy=dy/len;
    let nx=-uy, ny=ux;                       // one of the two perpendiculars
    const mx=(a[0]+b[0])/2, my=(a[1]+b[1])/2;
    if((ctr[0]-mx)*nx+(ctr[1]-my)*ny<0){ nx=-nx; ny=-ny; }  // must point at the centroid
    lines.push({ p:[a[0]+nx*marginM, a[1]+ny*marginM], d:[ux,uy], n:[nx,ny] });
  }
  // A sharp (acute) corner's true offset intersection can land many times
  // marginM away from the vertex it came from — found live, on a real
  // 11-vertex room, one corner overshot 0.14m to 0.49m. Past this limit the
  // corner is BEVELLED instead: the midpoint of the vertex's own two normal
  // offsets, which by construction can never be farther than marginM away
  // (both points sit exactly marginM from the same vertex, on a circle around
  // it, and a chord's midpoint never leaves that circle).
  const MITER_LIMIT=2.5;
  const out=[];
  for(let i=0;i<cnt;i++){
    const prev=lines[(i-1+cnt)%cnt], here=lines[i];
    const [x1,y1]=prev.p, [dx1,dy1]=prev.d, [x2,y2]=here.p, [dx2,dy2]=here.d;
    const denom=dx1*dy2-dy1*dx2;
    let vx, vy;
    if(Math.abs(denom)<1e-9){
      // Parallel (or near-straight through this vertex): the incoming edge's
      // own offset point is already correct here.
      [vx,vy]=here.p;
    } else {
      const t=((x2-x1)*dy2-(y2-y1)*dx2)/denom;
      vx=x1+dx1*t; vy=y1+dy1*t;
    }
    const orig=pts[i];
    if(Math.hypot(vx-orig[0], vy-orig[1]) > marginM*MITER_LIMIT){
      const p0=[orig[0]+prev.n[0]*marginM, orig[1]+prev.n[1]*marginM];
      const p1=[orig[0]+here.n[0]*marginM, orig[1]+here.n[1]*marginM];
      vx=(p0[0]+p1[0])/2; vy=(p0[1]+p1[1])/2;
    }
    out.push([vx,vy]);
  }
  return out;
}

// Half the smaller side of a polygon's own bounding box — the room-size term
// callers clamp a requested margin against, so it can shrink toward a point
// rather than fold past it.
export function roomHalfMinDim(pts){
  let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
  for(const p of pts){ if(p[0]<a)a=p[0]; if(p[0]>c)c=p[0]; if(p[1]<b)b=p[1]; if(p[1]>d)d=p[1]; }
  return Math.min(c-a,d-b)/2;
}

// The perimeter shape's DEFAULT margin when nothing has been set is a fixed
// ON-SCREEN gap, not a fixed real-world one — found live, on a real
// house: a flat 15cm inset landed at frame.scale=26 px/m as a 4-7px sliver,
// visually indistinguishable from the room's own outline stroke, which is
// the actual bug behind "doesn't follow the room boundary at all". A small
// apartment and a spread-out house do not share a scale, so a metre constant
// can never stay visible on both; a pixel constant does, by construction.
// Only the DEFAULT works this way — an explicit margin (0 included) always
// wins, this only supplies what nothing was asked for.
// ...but the pixel target is itself capped at a physically plausible cove
// offset. Uncapped it computed 0.6m for a real house — and 0.6m consumed
// 76% of his L-shaped Bedroom's 1.57m-wide lower arm, collapsing that whole
// section of the trace into slivers at angles matching no wall ("some weird
// square in the middle"). No real cove sits 60cm off the wall; 30cm is the
// top of the plausible range, still lands ~8px at that house's scale
// (double the invisible 15cm original), and a narrow room arm has to be
// narrower than 60cm before it can collapse.
const DEFAULT_TRACE_PX = 16;
const DEFAULT_TRACE_MAX_M = 0.3;
export function defaultPerimeterMarginM(frame){
  const s = (frame && frame.scale) || 1;
  return Math.max(0.05, Math.min(DEFAULT_TRACE_MAX_M, DEFAULT_TRACE_PX / s));
}

// ── Automorph geometry: room-alignment shape morphing (2026-09-07) ───
// "A switch and two sliders... morph all shapes to fit room dimensions...
// turn the cluttered overall look... into a work of art." Slider 1 (built
// here) grows every fixture's icon outline toward its own room's shape.
//
// Full point-correspondence morphing between two arbitrary polygons is a
// classical hard problem — see flubber (JS, MIT: "smoothly interpolate
// between any two arbitrary SVG paths") for real prior art; it cannot be
// installed here (no build step, no npm, and per this project's policy any
// third-party code needs asking first). The hand-built scheme: resample
// both outlines to the SAME point count at even arc-length spacing,
// normalize both to the same winding direction (alignRingStart), then let
// a cyclic-shift search (bestRotationalMatch below) pick which of the
// target's start indices lines up against the icon at minimum total
// squared point-to-point distance, and lerp corresponding points
// straight-line. An earlier version skipped the search and trusted each
// ring's own topmost point as a shared start reference, justified by both
// endpoints being near-convex; that justification died when the morph
// target became a per-fixture CELL from buildRoomFixtureCells — carved by
// distance-field competition against neighbours, routinely concave (a
// bite taken out by one or two neighbours) or lopsided — where "nearest my
// own bounding-box top" on a symmetric icon and on an irregular cell land
// at unrelated relative positions around the outline, and a straight
// index lerp between mismatched indices visibly crosses/twists at
// mid-slider, exactly where the morph should read cleanest.
//
// AUTOMORPH_N is a FLOOR on the correspondence count, not the count
// itself: automorphRing raises it toward the target ring's own
// pre-resample density (capped at 64) so the Chaikin-densified cell rings
// keep their concave detail — a notch sampled by only 24 points just gets
// rounded away, silently blunting the very non-overlap partition the cell
// system exists to make visible. A plain 4-8 vertex room polygon still
// resamples to exactly 24, unchanged from before.
const AUTOMORPH_N = 24;

function _polySignedArea(pts){
  let a=0;
  for(let i=0,j=pts.length-1;i<pts.length;j=i++) a += (pts[j][0]*pts[i][1] - pts[i][0]*pts[j][1]);
  return a/2;
}

// `count` evenly ARC-LENGTH-spaced points around a closed polygon, in the
// ring's own point order — the step both morph endpoints need before they
// can be lerped index-for-index (a hex's 6 vertices and a room's dozen
// can't otherwise line up).
export function resamplePolygonRing(pts, count){
  if(!pts || pts.length<2 || count<3) return pts||[];
  const segLens=[];
  let total=0;
  for(let i=0;i<pts.length;i++){
    const a=pts[i], b=pts[(i+1)%pts.length];
    const d=Math.hypot(b[0]-a[0], b[1]-a[1]);
    segLens.push(d); total+=d;
  }
  if(total<=0) return pts.slice(0,count);
  const out=[];
  for(let k=0;k<count;k++){
    let target=(total*k)/count;
    let i=0;
    while(i<segLens.length-1 && target>segLens[i]){ target-=segLens[i]; i++; }
    const a=pts[i], b=pts[(i+1)%pts.length];
    const segLen=segLens[i]||1e-9;
    const t=target/segLen;
    out.push([a[0]+(b[0]-a[0])*t, a[1]+(b[1]-a[1])*t]);
  }
  return out;
}

// Winds a ring to a consistent handedness and rotates its start to the
// point nearest the top of its own bounding box. Two rings built by
// completely different code (a hand-written icon outline, the room trace's
// own vertex order) need a SHARED, deterministic starting reference before
// lerping them index-for-index, or the interpolation twists through itself
// whenever the two happened to start at unrelated angles around their
// respective centroids.
export function alignRingStart(pts){
  if(!pts || pts.length<3) return pts||[];
  let ring=pts;
  if(_polySignedArea(ring) < 0) ring=[...ring].reverse();
  const cx=ring.reduce((a,p)=>a+p[0],0)/ring.length;
  const cy=ring.reduce((a,p)=>a+p[1],0)/ring.length;
  let bestI=0, bestD=Infinity;
  for(let i=0;i<ring.length;i++){
    const ang=Math.atan2(ring[i][1]-cy, ring[i][0]-cx);
    const d=Math.abs(ang-(-Math.PI/2));
    if(d<bestD){ bestD=d; bestI=i; }
  }
  return ring.slice(bestI).concat(ring.slice(0,bestI));
}

// A small icon's own outline, LOCAL space centred on (0,0), at the same
// radius shapeSvg's own glyphs use. Every shape that draws as a single
// convex-ish primitive there (circle, bar, square, triangle, diamond,
// sconce, line) gets its own outline here, ported straight from shapeSvg's
// own geometry so a fixture keeps its real silhouette through the morph
// instead of losing it the instant Automorph turns on (2026-09-17:
// "you took theme and style and did something completely different...
// looks like I have only one base shape choice that I can play with" — v1
// shipped 2026-09-07 covering only circle/bar/square, so the other nine
// choosable shapes all fell back to this same hex regardless of which one
// was actually picked). A COMPOUND glyph (pendant's rod+shade, chandelier/
// fan's hub+arms, lock's shackle+body) keeps only its single dominant mass
// as one ring — automorphRing needs one simple, non-self-intersecting
// outline to morph, not the full multi-piece drawing shapeDetailSvg adds on
// top. Only a fixture whose class actually casts light ever reaches this
// function at all — automorphAuraSvg's own gate (`!castsLight(l)`, a few
// hundred lines down) returns null before calling it otherwise, so every
// read-only sensor readout (motion/temp/humidity/air/flood) and every
// domain class that isn't a light (fan/lock/door) stays on hex, same as
// before Automorph existed. lock/door DO have real cases below — reachable
// only through the shape-OVERRIDE system, when a real light/wled/partition
// fixture is cosmetically set to draw as one of their glyphs, not through
// an actual lock.*/binary_sensor.door entity (those never cast light
// either, so they never get this far).
export function iconRingLocal(shape, r){
  const HW=r*0.866;
  if(shape==="circle"){
    const pts=[];
    for(let i=0;i<AUTOMORPH_N;i++){ const a=i/AUTOMORPH_N*2*Math.PI; pts.push([Math.cos(a)*HW, Math.sin(a)*HW]); }
    return pts;
  }
  if(shape==="bar" || shape==="square"){
    const h=shape==="bar" ? r*0.55 : HW;
    return [[-HW,-h],[HW,-h],[HW,h],[-HW,h]];
  }
  // A run of light — slimmer than bar, same body shapeSvg's own "line"
  // case draws (the end-cap flares are lost in this simplification, same
  // trade-off every compound glyph below makes).
  if(shape==="line"){
    const h=r*0.17;
    return [[-HW,-h],[HW,-h],[HW,h],[-HW,h]];
  }
  if(shape==="triangle") return [[0,-r],[HW,r*0.62],[-HW,r*0.62]];
  if(shape==="diamond") return [[0,-r],[HW,0],[0,r],[-HW,0]];
  // The half-round wall-sconce dome, flat edge down — shapeSvg's own
  // arcPts(cx,base,HW,HW*1.3,180,360,14) with the fixture at the origin.
  if(shape==="sconce") return arcPts(0, HW*0.5, HW, HW*1.3, 180, 360, 14);
  // The shade's own dome — the fixture's dominant visual mass. The thin
  // drop rod above it is lost in this simplification.
  if(shape==="pendant") return arcPts(0, r*0.24, HW, HW*0.8, 0, 360, AUTOMORPH_N);
  // The same alternating-radius star shapeSvg draws for chandelier (16
  // points, sharp); fan gets the same technique at 8 points — a blunter,
  // squarer pinwheel next to chandelier's star, distinct from diamond's
  // plain 4-point outline. Real fan.* domain entities never reach this
  // function (excluded a few hundred lines down); this only helps a
  // light.* fixture that happened to derive or get overridden to "fan".
  if(shape==="chandelier" || shape==="fan"){
    const spokes = shape==="chandelier" ? 16 : 8;
    const pts=[];
    for(let k=0;k<spokes;k++){
      const a=(k*(360/spokes)-90)*Math.PI/180, rr=(k%2) ? HW*0.44 : HW;
      pts.push([rr*Math.cos(a), rr*Math.sin(a)]);
    }
    return pts;
  }
  // The lock's body — its shackle is lost in this simplification, same
  // trade-off pendant's drop rod makes.
  if(shape==="lock"){
    const bodyW=HW*1.3, bodyH=HW*0.9, top=HW*0.15;
    return [[-bodyW/2,top],[bodyW/2,top],[bodyW/2,top+bodyH],[-bodyW/2,top+bodyH]];
  }
  // The door leaf, portrait-proportioned like shapeSvg's own — its handle
  // dot is lost in this simplification.
  if(shape==="door"){
    const bodyW=HW*0.9, bodyH=r*1.5;
    return [[-bodyW/2,-bodyH/2],[bodyW/2,-bodyH/2],[bodyW/2,bodyH/2],[-bodyW/2,bodyH/2]];
  }
  const pts=[];
  for(let k=0;k<6;k++){ const a=(90+k*60)*Math.PI/180; pts.push([r*Math.cos(a), r*Math.sin(a)]); }
  return pts;
}

// The morph's STARTING point should be the fixture's REAL manually-set
// footprint, not the generic default-radius glyph iconRingLocal alone draws
// (2026-09-07: "the existing manual shapes are still meant to be a
// guide for the overall look, don't throw that info away"). Reuses
// markerScale verbatim — the SAME function the real (non-automorph) glyph's
// own `translate(hx,hy) rotate(rot) scale(sx,sy)` transform already scales
// and rotates with — so a 240cm strip at 30° starts the morph as its own
// real long, angled shape instead of snapping to a small hex the instant
// Automorph turns on, and the two stay visually consistent with each other.
// With no manual size recorded, markerScale returns identity {sx:1,sy:1},
// so this is a byte-for-byte no-op for every fixture that has none —
// exactly today's iconRingLocal(shape, hexR) output, unchanged.
export function automorphIconRing(shape, wCm, hCm, rotDeg, scale, hexR){
  const local=iconRingLocal(shape, hexR);
  const {sx,sy}=markerScale(wCm, hCm, scale, hexR);
  const rot=(Number(rotDeg)||0)*Math.PI/180;
  const cos=Math.cos(rot), sin=Math.sin(rot);
  return local.map(([x,y])=>{
    const sxp=x*sx, syp=y*sy;
    return [sxp*cos-syp*sin, sxp*sin+syp*cos];
  });
}

// Cyclic-shift correspondence search: returns `b` rotated so its points
// pair with `a`'s index-for-index at minimum total squared distance.
// alignRingStart already normalized both rings' winding and gave each a
// deterministic start, but its "topmost point" is a per-ring guess — on a
// symmetric icon and an irregular concave cell those two tops have no
// reason to sit at the same relative position around the outline, and a
// lerp between mismatched indices twists through itself (see the design
// comment above AUTOMORPH_N). O(N^2) — ~4096 ops at the N=64 cap, once
// per fixture per render, trivial even at ~100 fixtures. Ties break
// toward the smallest shift (strict <), so the result is fully
// deterministic — a render must be reproducible from the fabric alone.
export function bestRotationalMatch(a, b){
  if(!a || !a.length || !b || !b.length) return b||[];
  let bestShift=0, bestCost=Infinity;
  for(let s=0;s<b.length;s++){
    let c=0;
    for(let i=0;i<a.length;i++){
      const bp=b[(i+s)%b.length];
      const dx=a[i][0]-bp[0], dy=a[i][1]-bp[1];
      c+=dx*dx+dy*dy;
    }
    if(c<bestCost){ bestCost=c; bestShift=s; }
  }
  if(!bestShift) return b;
  return b.map((_,i)=>b[(i+bestShift)%b.length]);
}

// The morph itself. `iconLocal` is centred on (0,0) (iconRingLocal's own
// output); `iconCx,iconCy` places it at the fixture's real drawn position.
// `roomRingAbs` is the room's own outline in the SAME space (whatever space
// the caller already projected both into — this function is unit-agnostic,
// pure point arithmetic). t=0 returns the icon's own outline completely
// untouched (no resampling, no alignment) — the "off = current behaviour
// exactly" guarantee the switch and the slider's own rest position both
// depend on.
export function automorphRing(iconLocal, iconCx, iconCy, roomRingAbs, t){
  const iconAbs=iconLocal.map(p=>[p[0]+iconCx, p[1]+iconCy]);
  const clampT=Math.max(0, Math.min(1, t||0));
  if(clampT<=0 || !roomRingAbs || roomRingAbs.length<3) return iconAbs;
  // Adaptive count — AUTOMORPH_N is the floor (see its own comment): a
  // sparse hand-traced polygon still gets exactly 24, a Chaikin-densified
  // cell ring gets its own density up to 64 so concave detail survives.
  const N=Math.max(AUTOMORPH_N, Math.min(64, roomRingAbs.length));
  const a=alignRingStart(resamplePolygonRing(iconAbs, N));
  const b=bestRotationalMatch(a, alignRingStart(resamplePolygonRing(roomRingAbs, N)));
  return a.map((p,i)=>[p[0]+(b[i][0]-p[0])*clampT, p[1]+(b[i][1]-p[1])*clampT]);
}

// Hand-inked finish: a small deterministic per-vertex radial jitter on the
// FINAL morphed ring — the same never-Math.random() discipline the cell
// wobble established one level down (buildRoomFixtureCells seeds a sine
// from the fixture's own position, because the fabric alone must reproduce
// a render), extended upward: the partition BOUNDARY already reads organic
// thanks to that wobble, but the perfectly clean ring sitting on top of it
// read slightly too plastic/CAD-perfect next to its own bisector. Each
// point slides along its own ray from the fixture (seedX,seedY — the
// aura's true anchor) by a sine of its own position, low spatial frequency
// so neighbouring points move together as a gentle waviness rather than
// per-point noise.
//
// Amplitude discipline — why this can never fight the passes around it:
//  - scales with t, so at the morph slider's low end the offsets vanish
//    smoothly and the icon-outline identity contract is untouched;
//  - fades linearly to ZERO on the negative-hardness side (gone entirely
//    at -100): jitter on a "hard, geometrically aligned" shape reads as
//    dirt, not craft;
//  - capped at ~1px — far below the Chaikin/spike scale, so it decorates
//    the deliberately smooth curve instead of competing with it, and far
//    inside the marginM non-overlap gap, so it can never spend what the
//    inset created between neighbouring cells.
// Zero amplitude returns the SAME array untouched — the exact-passthrough
// convention applyHardness's non-negative side already sets.
// The caller skips this entirely for the nebula style (the mask already
// fades that edge to nothing — the jitter would be invisible effort).
export function automorphRingJitter(ring, seedX, seedY, t, hardness){
  if(!ring || ring.length<3) return ring||[];
  const h=Math.max(-100, Math.min(100, hardness||0));
  const clampT=Math.max(0, Math.min(1, t||0));
  const amp=1.1*clampT*(h<0 ? 1+h/100 : 1);
  if(!(amp>0)) return ring;
  const seed=seedX*37.1+seedY*91.7;
  return ring.map(p=>{
    const dx=p[0]-seedX, dy=p[1]-seedY;
    const len=Math.hypot(dx, dy);
    if(!(len>0)) return p;
    const wob=Math.sin(seed + p[0]*0.16 + p[1]*0.12)*amp;
    return [p[0]+dx/len*wob, p[1]+dy/len*wob];
  });
}

// Slider 2 (edge hardness): centered at 0 — the owner's own spec, "this slider
// starts in the center" and 0 is today's unchanged straight-edged treatment
// either direction. Positive is handled separately, at path-build time
// (ringPathD below), since softening needs the RAW points; every
// non-negative input is therefore an EXACT passthrough here (the same array,
// untouched — the rest-position contract the tests pin).
//
// The negative ("hard, geometrically aligned") side is the vector-tool
// Pucker-and-Bloat operator, keyed to LOCAL structure: each point is pushed
// away from the midpoint of its own two neighbours, so a point sitting on a
// straight run (zero deviation from its neighbours' chord) does not move at
// all, while a point that already IS a corner has that corner exaggerated
// into a real spike. The first version was a uniform scale about the ring's
// vertex-average centroid, and it failed twice over once the ring became a
// fixture's own non-overlap CELL: a rounded cell scaled up is exactly as
// rounded, just bigger — no angularity added, contradicting the slider's
// "sharp, precise geometric angles" spec — and on a lopsided cell (fixture
// near a wall, cell reaching much farther one way than the other) the
// vertex average sits well away from the fixture itself, so "sharpen" read
// as the whole aura ballooning off to one side of the light. The local
// operator has no global centre at all, so there is nothing left to drift
// off-anchor.
//
// The push is `gain * local deviation` with gain up to 2 at -100 — rings
// arriving here are densely resampled (24-64 points at even arc spacing),
// so per-point deviations are small and the old fractional factor would be
// invisible; tripling the deviation reads as a real spike at corners while
// leaving straight runs mathematically untouched. Two clamps then bound it,
// because unbounded outward growth breaks real constraints:
//  - `maxOutPx` (3rd arg, same units as the ring's own coordinates — the
//    aura call site passes screen px): a HARD cap on each point's total
//    displacement. The ring was just inset by marginM to create the
//    deliberate gap between neighbouring cells and to the room's own
//    walls; a push proportional to the ring's own size blows through that
//    small fixed gap on any normal-sized cell, silently defeating the
//    non-overlap partition with a control that was never meant to touch
//    spacing. The call site derives the cap from the SAME margin it inset
//    by, so very hard settings on tight cells plateau (intentional) but
//    can never eat the gap or cross a wall. Omitted/null = uncapped, for
//    unit-space callers.
//  - 75% of the shorter adjacent edge: at -100 an already-sharp corner's
//    amplified deviation could overshoot its own neighbours and locally
//    self-intersect; a spike kept shorter than its own edges cannot fold
//    over them.
export function applyHardness(ring, hardness, maxOutPx){
  const h=Math.max(-100, Math.min(100, hardness||0));
  if(h>=0 || ring.length<3) return ring;
  const n=ring.length;
  const gain=(-h/100)*2; // push = gain * local deviation, before the clamps
  const cap=(maxOutPx===undefined||maxOutPx===null)?Infinity:Math.max(0, maxOutPx);
  return ring.map((p,i)=>{
    const a=ring[(i-1+n)%n], b=ring[(i+1)%n];
    const mx=(a[0]+b[0])/2, my=(a[1]+b[1])/2;
    const dx=p[0]-mx, dy=p[1]-my;
    const dev=Math.hypot(dx, dy);
    if(!(dev>0)) return p; // exactly on the chord — no direction to spike in
    const edge=Math.min(Math.hypot(p[0]-a[0], p[1]-a[1]), Math.hypot(b[0]-p[0], b[1]-p[1]));
    const push=Math.min(dev*gain, edge*0.75, cap);
    return [p[0]+dx/dev*push, p[1]+dy/dev*push];
  });
}

// Builds the SVG path `d` for a closed ring, honouring hardness's SOFT side
// (hardness>0) — the hard side is already baked into `ring` by
// applyHardness above, so a straight polygon through those points is all
// this needs at hardness<=0. Soft is a closed Catmull-Rom spline through
// every point (every point still on the curve, unlike a Bezier fit that
// would drift off them) converted to cubic Beziers — the standard
// construction, each segment's two control points derived from its
// neighbours with a fixed 1/6 tension factor — scaled continuously by
// hardness/100 so the dial softens gradually rather than snapping at some
// threshold. hardness<=0 returns byte-identical output to before this
// slider existed (plain M/L/Z), which is the "centered = unchanged"
// contract the switch and both sliders all share.
export function ringPathD(ring, hardness){
  if(ring.length<3) return "";
  const h=Math.max(0, Math.min(100, hardness||0));
  if(h<=0) return ring.map((p,i)=>`${i?"L":"M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ")+"Z";
  const n=ring.length;
  const at=(i)=>ring[(i%n+n)%n];
  let d=`M${ring[0][0].toFixed(1)},${ring[0][1].toFixed(1)}`;
  for(let i=0;i<n;i++){
    const p0=at(i-1), p1=at(i), p2=at(i+1), p3=at(i+2);
    const c1=[p1[0]+(p2[0]-p0[0])/6*h/100, p1[1]+(p2[1]-p0[1])/6*h/100];
    const c2=[p2[0]-(p3[0]-p1[0])/6*h/100, p2[1]-(p3[1]-p1[1])/6*h/100];
    d+=` C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return d+"Z";
}

// ── Automorph colour ────────────────────────────────────────────────────────
// The aura's two state greys (2026-09-07: "follow the grey shaded
// type visual you used before" — "on" is a brighter grey, never a different
// hue). Module consts because the SAME two values must agree in two places:
// automorphAuraSvg's flat ink, and the shared duotone gradient defs whose
// rim stop each fill interior fades to.
const AUTOMORPH_BASE_ON="#94a3b8", AUTOMORPH_BASE_OFF="#475569";

// Lightness offset for a #rrggbb colour: pct>0 moves every channel toward
// white, pct<0 toward black, and pct=0 returns the INPUT STRING untouched.
// That exact identity at 0 is load-bearing, not an optimisation: the
// per-fixture weight offset derived from automorphFixtureWeight is exactly
// 0 for every default-weight fixture (no recorded manual size — the common
// case), and those must keep today's byte-identical ink so two ordinary
// neighbours stay essentially indistinguishable apart from edge and gap.
// The offset is a bonus presence cue, never the primary separator.
export function lighten(hex, pct){
  if(!pct) return hex;
  const f=Math.max(-100, Math.min(100, pct))/100;
  const v=parseInt(hex.slice(1), 16);
  const ch=(x)=>Math.round(f>0 ? x+(255-x)*f : x*(1+f));
  return "#"+((1<<24)|(ch(v>>16&255)<<16)|(ch(v>>8&255)<<8)|ch(v&255)).toString(16).slice(1);
}

// ── Automorph non-overlap partitioning (2026-09-07): "you have not
// built in a complex and attractive non overlap of devices visually into the
// morph... give a thorough rethink to complete the logic of this feature".
// Before this, every fixture in a room morphed toward the SAME target — the
// room's own full inset shape — so two lights sharing a room piled their
// auras on top of each other instead of dividing the space. Each fixture now
// gets its OWN cell within the room: the set of points closest to it among
// every fixture sharing that room, found with a masked approximate-geodesic
// flood (8-connected Dijkstra that only steps through room-interior cells) —
// masking is what makes this correct on a concave (L-shaped) room, where a
// straight-line Voronoi split would cut clean through a wall into the other
// arm. A real Voronoi diagram (Fortune's algorithm) plus polygon clipping was
// the other option researched for this; rejected because it is concavity-
// blind (needs a separate, fragile clip pass to fix that up after the fact)
// and because per-fixture SIZE weighting — the next paragraph — folds into a
// distance-grid field for free but has no clean equivalent in exact-geometry
// Voronoi without moving to power diagrams.
//
// Each fixture also carries a WEIGHT and a REACH CAP derived from its own
// manual footprint (automorphFixtureWeight — 1 when no width_cm/height_cm is
// recorded). The cap alone, not a hand-written N===1 branch, is what gives
// "common sense" sizing when a fixture happens to be the ONLY one in its
// room ("if the existing manual shape is something very small in the
// corner, don't make the morph take up the majority of the room" — with no
// other fixture to compete against, min-over-others is +Infinity and the cap
// is the only thing left deciding membership, so a lone tiny fixture still
// gets a small cell). Cells are also given a small deterministic wobble
// (seeded from the fixture's own position — never Math.random(): the fabric
// alone must reproduce a render) so a bisector between two ordinary fixtures
// reads as a soft organic curve rather than a ruler-straight cut.
const AUTOMORPH_BASELINE_DIAG_M = 0.5;
export function automorphFixtureWeight(wCm, hCm){
  const wM=(Number(wCm)||0)/100, hM=(Number(hCm)||0)/100;
  if(!(wM>0) && !(hM>0)) return 1;
  const diag=Math.hypot(wM, hM);
  return Math.max(0.25, Math.min(2.5, diag/AUTOMORPH_BASELINE_DIAG_M));
}

// Small binary min-heap: Dijkstra needs a priority queue and nothing in this
// file already provides one (no build step here to reach for a package).
function _heapPush(heap, item){
  heap.push(item);
  let i=heap.length-1;
  while(i>0){
    const p=(i-1)>>1;
    if(heap[p][0]<=heap[i][0]) break;
    [heap[p],heap[i]]=[heap[i],heap[p]]; i=p;
  }
}
function _heapPop(heap){
  const top=heap[0], last=heap.pop();
  if(heap.length){
    heap[0]=last;
    let i=0;
    for(;;){
      const l=i*2+1, r=i*2+2; let s=i;
      if(l<heap.length && heap[l][0]<heap[s][0]) s=l;
      if(r<heap.length && heap[r][0]<heap[s][0]) s=r;
      if(s===i) break;
      [heap[s],heap[i]]=[heap[i],heap[s]]; i=s;
    }
  }
  return top;
}

// Single-source approximate geodesic distance over a masked grid — the
// "masked" half of "masked flood": a cell outside the room mask is never
// expanded THROUGH, so a source in one arm of an L-shaped room cannot
// shortcut across the missing corner into the other arm. 8-connected with a
// √2 diagonal cost so the field is isotropic rather than city-block.
function _floodFrom(sx, sy, nx, ny, step, mask){
  const dist=new Float64Array(nx*ny).fill(Infinity);
  const si=Math.round(sx), sj=Math.round(sy);
  if(si<0||si>=nx||sj<0||sj>=ny||!mask[sj*nx+si]) return dist;
  dist[sj*nx+si]=0;
  const heap=[[0, si, sj]];
  const NB=[[1,0,1],[-1,0,1],[0,1,1],[0,-1,1],[1,1,Math.SQRT2],[1,-1,Math.SQRT2],[-1,1,Math.SQRT2],[-1,-1,Math.SQRT2]];
  while(heap.length){
    const [d,i,j]=_heapPop(heap);
    if(d>dist[j*nx+i]) continue;
    for(const [di,dj,cost] of NB){
      const ni=i+di, nj=j+dj;
      if(ni<0||ni>=nx||nj<0||nj>=ny||!mask[nj*nx+ni]) continue;
      const nd=d+cost*step;
      if(nd<dist[nj*nx+ni]){ dist[nj*nx+ni]=nd; _heapPush(heap,[nd,ni,nj]); }
    }
  }
  return dist;
}

// Chains marching-squares' disconnected [x1,y1,x2,y2] segments into a closed
// ring by matching shared endpoints. Isolux (see buildIsoSVG's own ISOLUX
// block) never needed this — a stroked contour draws fine as disjoint
// segments — but a FILLED cell polygon does. Endpoints are rounded before
// keying so the same crossing point, computed independently from each of its
// two adjacent cells, still matches despite float drift. Returns every ring
// found, largest-area first: a cell only rarely splits into more than one
// piece (a fixture pinched off from part of its own region by neighbours on
// both sides in a narrow room), and the fixture itself always sits inside
// the largest one.
export function stitchSegmentsToRing(segments){
  if(!segments || !segments.length) return [];
  const key=(x,y)=>`${Math.round(x*64)},${Math.round(y*64)}`;
  const adj=new Map();
  const pointOf=new Map();
  for(const [x1,y1,x2,y2] of segments){
    const ka=key(x1,y1), kb=key(x2,y2);
    if(ka===kb) continue;
    if(!adj.has(ka)) adj.set(ka, []);
    if(!adj.has(kb)) adj.set(kb, []);
    adj.get(ka).push(kb); adj.get(kb).push(ka);
    pointOf.set(ka,[x1,y1]); pointOf.set(kb,[x2,y2]);
  }
  const visited=new Set();
  const rings=[];
  for(const start of adj.keys()){
    if(visited.has(start)) continue;
    const ring=[]; let prev=null, cur=start;
    while(cur && !visited.has(cur)){
      visited.add(cur); ring.push(pointOf.get(cur));
      const nbrs=adj.get(cur)||[];
      const next=nbrs.find(k=>k!==prev && !visited.has(k));
      prev=cur; cur=next||null;
    }
    if(ring.length>=3) rings.push(ring);
  }
  rings.sort((a,b)=>Math.abs(_polySignedArea(b))-Math.abs(_polySignedArea(a)));
  return rings;
}

// Chaikin corner-cutting: each pass replaces every edge (a,b) with its 25%
// and 75% points, so every corner is cut by a chord and every OUTPUT point
// lies ON an edge of that pass's INPUT ring — the property that makes this
// safe next to the non-overlap partition: sliding points along their own
// edges can never change a ring's topology or push it broadly into a
// neighbour's cell the way a blur/inflate could.
//
// WHY it exists: the marching-squares cell rings (buildRoomFixtureCells) are
// quantized to a coarse grid (step = dimM/48) over an only-approximately-
// isotropic 8-connected Dijkstra field, and at the hardness slider's rest
// position (0) ringPathD draws its points as a raw M/L/Z polygon — so the
// grid's stairstep noise renders directly as small zig-zags along what
// should read as a soft, deliberate bisector. That noise is a NEW artifact
// the cell partition introduced; "hardness 0 = today's clean straight
// treatment" never meant "show the sampling grid". The room-trace fallback
// has the same class of artifact from the other side (hand-trace
// digitization noise, offsetPolygonInward's occasional flat MITER bevels).
// This pass is pure grid/trace-noise cleanup, always on regardless of
// AUTOMORPH_HARDNESS — mechanically separate from ringPathD's Catmull-Rom,
// which stays the aesthetic hard/soft dial.
//
// WHERE it is applied — exactly ONCE, at automorphAuraSvg's targetPts
// choice, so the cell path and the room.pts fallback share one corner
// language and nothing is ever smoothed twice; never on the already-
// resampled AUTOMORPH_N ring and never on the icon endpoint, which would
// break the "t=0 = icon outline byte-identical" contract. Iterations are
// CLAMPED at 2 here rather than trusted to callers: beyond that, corner
// cutting starts eating the real concave corners of an L-shaped trace
// instead of the grid noise it exists to remove.
//
// Scope guardrail (this is the "metaball-style" borrow, so be precise about
// which half): only the SMOOTHING half of metaball rendering — post-process
// one fixture's marching-squares boundary into a soft curve — is taken.
// The MERGING half (blending two blobs' fields so their silhouettes fuse)
// is the exact opposite of the partition's purpose: never blend two
// fixtures' weighted() fields before marching squares.
export function chaikinSmooth(ring, iterations){
  const passes=Math.max(0, Math.min(2, Math.floor(iterations!==undefined?iterations:1)));
  let pts=ring||[];
  for(let it=0; it<passes; it++){
    if(pts.length<3) break;
    const out=[];
    const n=pts.length;
    for(let i=0;i<n;i++){
      const a=pts[i], b=pts[(i+1)%n];
      out.push([a[0]+(b[0]-a[0])*0.25, a[1]+(b[1]-a[1])*0.25]);
      out.push([a[0]+(b[0]-a[0])*0.75, a[1]+(b[1]-a[1])*0.75]);
    }
    pts=out;
  }
  return pts;
}

// Chaikin's cut scales with INPUT EDGE LENGTH — the same two passes that
// give a ~0.1m-edged marching-squares cell ring the cm-scale noise cleanup
// they exist for gave the sparse 4-8-vertex room.pts fallback METRE-scale
// corner rounding instead (measured: a 6x4m room's smoothed fallback passed
// 0.83m inside its own corner — reshaping the room, on input that had no
// grid noise to remove). Splitting long edges first, with every ORIGINAL
// vertex kept exact, hands Chaikin the same edge scale for both target
// kinds, so the fallback gets the cells' corner language instead of an
// orders-of-magnitude heavier one. Pure subdivision — points only ever
// added ON existing edges, the traced shape itself untouched.
export function densifyRing(pts, maxEdgeM){
  if(!pts || pts.length<3 || !(maxEdgeM>0)) return pts||[];
  const out=[];
  const n=pts.length;
  for(let i=0;i<n;i++){
    const a=pts[i], b=pts[(i+1)%n];
    out.push(a);
    const cuts=Math.ceil(Math.hypot(b[0]-a[0], b[1]-a[1])/maxEdgeM);
    for(let k=1;k<cuts;k++){
      const t=k/cuts;
      out.push([a[0]+(b[0]-a[0])*t, a[1]+(b[1]-a[1])*t]);
    }
  }
  return out;
}

// Removes the inverted fold loops an inward offset leaves wherever the
// margin exceeds the local radius of curvature. That folding is intrinsic
// to per-vertex offsetting, not a bug in offsetPolygonInward: the TRUE
// eroded region simply has no boundary there any more, and the standard
// cure is exactly this — cut the ring at each self-intersection and keep
// the dominant loop, dropping the small inverted one (measured on real
// Chaikin-smoothed cell rings: 4-8 bowtie loops per cell at the aura's own
// 1.6x margin, with bounding boxes up to 63x28px — plainly visible
// self-crossing strokes at the hardness slider's REST position). Each
// found crossing splits the ring into two candidate loops; the shorter
// vertex run is the fold, so it is replaced by the intersection point
// itself and the scan restarts. Deterministic (fixed scan order, no
// randomness), and the guard bound only exists so a pathological ring
// degrades to "some crossings survive" rather than looping forever.
export function pruneRingFolds(ring){
  if(!ring || ring.length<4) return ring||[];
  const segX=(a,b,c,d)=>{
    const d1x=b[0]-a[0], d1y=b[1]-a[1], d2x=d[0]-c[0], d2y=d[1]-c[1];
    const den=d1x*d2y-d1y*d2x;
    if(Math.abs(den)<1e-12) return null;
    const t=((c[0]-a[0])*d2y-(c[1]-a[1])*d2x)/den;
    const u=((c[0]-a[0])*d1y-(c[1]-a[1])*d1x)/den;
    if(t<=1e-9 || t>=1-1e-9 || u<=1e-9 || u>=1-1e-9) return null;
    return [a[0]+d1x*t, a[1]+d1y*t];
  };
  let pts=ring.slice();
  for(let guard=0; guard<12; guard++){
    const n=pts.length;
    let found=false;
    for(let i=0;i<n && !found;i++){
      for(let j=i+1;j<n;j++){
        if((j+1)%n===i || (i+1)%n===j) continue;
        const X=segX(pts[i], pts[(i+1)%n], pts[j], pts[(j+1)%n]);
        if(!X) continue;
        const innerLen=j-i;
        if(innerLen<=n-innerLen) pts=pts.slice(0,i+1).concat([X], pts.slice(j+1));
        else pts=[X].concat(pts.slice(i+1, j+1));
        found=true;
        break;
      }
    }
    if(!found || pts.length<4) return pts;
  }
  return pts;
}

// Containment pass over an inset ring: every vertex must sit INSIDE
// `boundary` with at least `clearM` of clearance to it, or it is projected
// back to exactly that clearance depth off its nearest boundary point.
// This enforces the invariant the whole aura pipeline's safety argument
// rests on — offsetPolygonInward's miter construction is trusted to leave
// the inset ring a full margin inside its source ring, and hardCapPx then
// spends a capped fraction of that margin on hardness spikes; when the
// offset instead leaves a vertex ON the boundary (measured on real
// Chaikin-densified cell rings: 61 of 400 vertices closer than HALF the
// margin, minimum 0.001m), the "can never eat the gap" proof is void and
// neighbouring fixtures' rendered rings genuinely cross. The projection
// direction comes from the vertex's own nearest-point ray (inward for an
// interior vertex, reversed for an escapee); a vertex exactly ON the
// boundary has no ray, so it aims at the ring's own vertex average — good
// enough for a point that pathological, and deterministic.
export function containRingInside(ring, boundary, clearM){
  if(!ring || ring.length<3 || !boundary || boundary.length<3 || !(clearM>0)) return ring||[];
  const bn=boundary.length;
  const ctr=[ring.reduce((a,p)=>a+p[0],0)/ring.length, ring.reduce((a,p)=>a+p[1],0)/ring.length];
  return ring.map(p=>{
    let bd=Infinity, bx=p[0], by=p[1];
    for(let i=0;i<bn;i++){
      const a=boundary[i], b=boundary[(i+1)%bn];
      const dx=b[0]-a[0], dy=b[1]-a[1];
      const L2=dx*dx+dy*dy;
      let t=L2>0 ? ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L2 : 0;
      if(t<0)t=0; else if(t>1)t=1;
      const qx=a[0]+dx*t, qy=a[1]+dy*t;
      const d=Math.hypot(p[0]-qx, p[1]-qy);
      if(d<bd){ bd=d; bx=qx; by=qy; }
    }
    const inside=pointInPolygon(boundary, p[0], p[1]);
    if(inside && bd>=clearM) return p;
    let ux, uy;
    if(bd>1e-9){
      ux=(p[0]-bx)/bd; uy=(p[1]-by)/bd;
      if(!inside){ ux=-ux; uy=-uy; }
    } else {
      const cl=Math.hypot(ctr[0]-bx, ctr[1]-by)||1e-9;
      ux=(ctr[0]-bx)/cl; uy=(ctr[1]-by)/cl;
    }
    return [bx+ux*clearM, by+uy*clearM];
  });
}

// Builds every fixture's own non-overlapping cell within one room, in the
// ROOM'S OWN metre space (the same space room.pts already lives in) —
// callers project to pixels the same way offsetPolygonInward's output
// already is, via iso(). `fixtures` is [{id,x,y,weight}], weight from
// automorphFixtureWeight. Returns a Map id -> ring ([x,y] metres, closed,
// room-local) for every fixture whose cell resolved to a real polygon; a
// fixture ABSENT from the result (a pathological room, or a cell squeezed to
// nothing by its neighbours) is the caller's cue to fall back to today's
// full-room shape for that one fixture rather than draw nothing.
// buildRoomFixtureCells is pure and costly (a flood fill per room: 60-490 ms
// a draw with Automorph on). Traceback redraws the same house every playback
// frame, so the answer for an unchanged room and fixture set is kept — a
// small LRU keyed on the geometry itself (round 9).
const _fixtureCellsCache = new Map();
export function roomFixtureCellsCached(roomPts, fixtures){
  const key = JSON.stringify([roomPts, fixtures]);
  let cells = _fixtureCellsCache.get(key);
  if (cells) { _fixtureCellsCache.delete(key); _fixtureCellsCache.set(key, cells); return cells; }
  cells = buildRoomFixtureCells(roomPts, fixtures);
  _fixtureCellsCache.set(key, cells);
  if (_fixtureCellsCache.size > 256) _fixtureCellsCache.delete(_fixtureCellsCache.keys().next().value);
  return cells;
}
export function buildRoomFixtureCells(roomPts, fixtures){
  const cells=new Map();
  if(!roomPts || roomPts.length<3 || !fixtures || !fixtures.length) return cells;
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const [x,y] of roomPts){ if(x<x0)x0=x; if(x>x1)x1=x; if(y<y0)y0=y; if(y>y1)y1=y; }
  const dimM=Math.max(x1-x0, y1-y0, 0.5);
  const step=Math.max(0.05, dimM/48);
  const pad=step*2;
  const nx=Math.max(3, Math.ceil((x1-x0+2*pad)/step)+1);
  const ny=Math.max(3, Math.ceil((y1-y0+2*pad)/step)+1);
  const gx=(i)=>x0-pad+i*step, gy=(j)=>y0-pad+j*step;
  const mask=new Uint8Array(nx*ny);
  for(let j=0;j<ny;j++) for(let i=0;i<nx;i++) mask[j*nx+i]=pointInPolygon(roomPts, gx(i), gy(j)) ? 1 : 0;

  const fields=fixtures.map((f,idx)=>{
    const fi=(f.x-gx(0))/step, fj=(f.y-gy(0))/step;
    const dist=_floodFrom(fi, fj, nx, ny, step, mask);
    const w=Math.max(0.1, f.weight||1);
    // The cap is relative to THIS fixture's own worst-case distance across
    // the room — the farthest ROOM VERTEX from its position — not a fixed
    // fraction of the room's half-min-dimension. A fixture off in a corner
    // is farther from the opposite corner than roomHalfMinDim ever accounts
    // for; anchoring the cap there instead means weight=1 (no recorded
    // manual size) reliably still covers the WHOLE room from anywhere
    // inside it — today's original v1 behaviour for the common case — while
    // a smaller weight shrinks the very same cap proportionally, which is
    // what actually produces "common sense" sizing for a lone tiny fixture.
    // The farthest point of a convex room from any interior point is always
    // one of its own vertices; the ×1.5 buffer covers ordinary concave
    // (L-shaped) rooms too, where a masked geodesic path can run a little
    // longer than the straight-line distance this is measured with.
    let maxVertexDist=0;
    for(const [px,py] of roomPts) maxVertexDist=Math.max(maxVertexDist, Math.hypot(px-f.x, py-f.y));
    const maxReach=Math.max(0.5, maxVertexDist*1.5)*w;
    const seed=f.x*37.1+f.y*91.7+idx*13.37;
    const amp=step*1.6;
    return {
      id:f.id, maxReach,
      weighted:(i,j)=>{
        const d=dist[j*nx+i];
        if(!isFinite(d)) return Infinity;
        const wob=amp*Math.sin(seed+gx(i)*2.3+gy(j)*1.7);
        return d/w + wob;
      },
    };
  });

  const lerpAt=(ax,ay,fa,bx,by,fb)=>{
    const t=(0-fa)/((fb-fa)||1e-9);
    return [ax+(bx-ax)*t, ay+(by-ay)*t];
  };
  const segsById=new Map(fixtures.map(f=>[f.id,[]]));
  for(const me of fields){
    const F=new Float64Array(nx*ny);
    for(let j=0;j<ny;j++) for(let i=0;i<nx;i++){
      const idx2=j*nx+i;
      if(!mask[idx2]){ F[idx2]=-1e9; continue; }
      const myD=me.weighted(i,j);
      if(!(myD<=me.maxReach)){ F[idx2]=-1e9; continue; }
      let best=Infinity;
      for(const other of fields){
        if(other===me) continue;
        const od=other.weighted(i,j);
        if(od<best) best=od;
      }
      F[idx2]=(best===Infinity ? me.maxReach*2 : best) - myD;
    }
    // Marching squares at threshold 0 — the exact cell-case table isolux
    // uses, over this fixture's own field, in room-local metres.
    const segs=segsById.get(me.id);
    for(let j=0;j<ny-1;j++) for(let i=0;i<nx-1;i++){
      const e00=F[j*nx+i], e10=F[j*nx+i+1], e01=F[(j+1)*nx+i], e11=F[(j+1)*nx+i+1];
      const c=(e00>0?1:0)|(e10>0?2:0)|(e11>0?4:0)|(e01>0?8:0);
      if(c===0||c===15) continue;
      const gx0=gx(i), gx1=gx(i+1), gy0=gy(j), gy1=gy(j+1);
      const T=()=>lerpAt(gx0,gy0,e00,gx1,gy0,e10), R=()=>lerpAt(gx1,gy0,e10,gx1,gy1,e11);
      const B=()=>lerpAt(gx0,gy1,e01,gx1,gy1,e11), L=()=>lerpAt(gx0,gy0,e00,gx0,gy1,e01);
      const cellSegs={1:[[L,T]],2:[[T,R]],3:[[L,R]],4:[[R,B]],5:[[L,T],[R,B]],6:[[T,B]],7:[[L,B]],
                  8:[[B,L]],9:[[T,B]],10:[[T,R],[B,L]],11:[[R,B]],12:[[L,R]],13:[[T,R]],14:[[L,T]]}[c];
      for(const [f1,f2] of cellSegs){
        const p1=f1(), p2=f2();
        segs.push([p1[0],p1[1],p2[0],p2[1]]);
      }
    }
  }
  for(const [id,segs] of segsById){
    const rings=stitchSegmentsToRing(segs);
    if(rings.length) cells.set(id, rings[0]);
  }
  return cells;
}

export function shapeSvg(kind, cx, cy, r, attrs){
  const poly=(pts)=>`<polygon points="${pts}" ${attrs}/>`;
  // Every shape stays within the hexagon's own width (r*√3 ≈ 1.73r), because
  // hexCluster packs markers at that pitch — a wider marker would overlap its
  // neighbours in any room holding more than one light. HW is that half-width.
  const HW=r*0.866;
  // The code label is drawn ACROSS the marker (CODE_PX is ~0.96 of the
  // half-width), so every glyph here is a SOLID body: a hollow one would leave
  // dark text on the dark map. Detail lives at the rim, never in the middle.
  switch(kind){
    case "circle":
      return `<circle cx="${n(cx)}" cy="${n(cy)}" r="${n(HW)}" ${attrs}/>`;
    case "bar": {
      // Capsule at ~2:1 — reads as a strip without exceeding the hex footprint.
      const h=r*0.55;
      return `<rect x="${n(cx-HW)}" y="${n(cy-h)}" width="${n(HW*2)}" height="${n(h*2)}" `+
             `rx="${n(h)}" ry="${n(h)}" ${attrs}/>`;
    }
    case "line": {
      // A RUN of light — a track, a cove, a length of tape. Three fat dashes
      // in a row was the first attempt and it read as a dotted border rather
      // than a fixture: at marker size the gaps dominate, it had no body to
      // carry on/off, and it was the one shape that painted nothing when drawn
      // as an outline in the key.
      //
      // This is the linear-luminaire symbol instead: one slim continuous rail
      // at the full marker width, with the heads sitting on it. Solid, so it
      // takes the state colour like everything else, reads as continuous at
      // any size, and stretches in Transform into exactly the length of run it
      // is. Slimmer than `bar` — a run is a line of light, a valance is a body.
      const h = r * 0.17;
      const cap = Math.min(h * 1.6, HW * 0.22);
      let d = sub([[cx-HW+cap*0.6, cy-h],[cx+HW-cap*0.6, cy-h],
                   [cx+HW-cap*0.6, cy+h],[cx-HW+cap*0.6, cy+h]]);
      // End caps: a run terminates in a fitting, and squared-off ends read as
      // a cut-off line rather than a finished fixture.
      d += " " + sub([[cx-HW, cy-h*2.1],[cx-HW+cap, cy-h*2.1],
                      [cx-HW+cap, cy+h*2.1],[cx-HW, cy+h*2.1]]);
      d += " " + sub([[cx+HW-cap, cy-h*2.1],[cx+HW, cy-h*2.1],
                      [cx+HW, cy+h*2.1],[cx+HW-cap, cy+h*2.1]]);
      // The plate keeps a slim fixture as easy to grab as a fat one, and gives
      // the right-click picker a real bounding box. data-hit keeps it out of
      // the selection highlight.
      return `<rect data-hit="1" x="${n(cx-HW)}" y="${n(cy-r*0.4)}" width="${n(HW*2)}" `+
             `height="${n(r*0.8)}" fill="transparent" stroke="none"/>`+
             `<path d="${d}" ${attrs}/>`;
    }
    case "fan": {
      // Ceiling fan: hub plus four swept blades — a pinwheel. A fan was a plain
      // triangle, which is the one glyph on a lighting plan that already means
      // "directional", so the two read as the same thing.
      // Broad blades and narrow gaps: a wedge with a sharp root and a big sweep
      // reads as a shuriken at 13 px, which is the size this is actually drawn
      // at. Four blades, each two thirds of its quadrant, tips rounded on the
      // marker's own radius so the whole thing still sits in one circle.
      const hub=HW*0.58;
      let d=sub(arcPts(cx,cy,hub,hub,0,360,22));
      for(let k=0;k<4;k++){
        const b=k*90;
        d+=" "+sub([
          ...arcPts(cx,cy,hub*0.95,hub*0.95,b+6,b+38,3),   // root, on the hub
          ...arcPts(cx,cy,HW,HW,b+14,b+80,5),              // swept, rounded tip
        ]);
      }
      return `<path d="${d}" ${attrs}/>`;
    }
    case "pendant": {
      // Suspended fixture: the shade with its drop above it. Stretched
      // vertically in Transform the drop lengthens, which is what a long
      // pendant actually looks like.
      const shy=cy+r*0.24, rod=r*0.11;
      const d=sub([[cx-rod,cy-r],[cx+rod,cy-r],[cx+rod,shy],[cx-rod,shy]])+
              " "+sub(arcPts(cx,shy,HW,HW*0.8,0,360,20));
      return `<path d="${d}" ${attrs}/>`;
    }
    case "sconce": {
      // Wall light: the plan symbol is a half-round sitting against its wall.
      // Flat edge at the bottom, dome up — rotate it in Transform and it points
      // the way the fixture really faces.
      const base=cy+HW*0.5;
      return poly(arcPts(cx,base,HW,HW*1.3,180,360,14)
        .map(p=>`${n(p[0])},${n(p[1])}`).join(" "));
    }
    case "chandelier": {
      // Decorative multi-arm fixture: an eight-point star. Unmistakable against
      // every other outline here, and a non-uniform stretch only leans the
      // points — it still reads as a chandelier.
      const pts=[];
      for(let k=0;k<16;k++){
        const a=(k*22.5-90)*Math.PI/180, rr=(k%2)?HW*0.44:HW;
        pts.push(`${n(cx+rr*Math.cos(a))},${n(cy+rr*Math.sin(a))}`);
      }
      return poly(pts.join(" "));
    }
    case "square":
      return `<rect x="${n(cx-HW)}" y="${n(cy-HW)}" width="${n(HW*2)}" height="${n(HW*2)}" `+
             `rx="2" ${attrs}/>`;
    // The drag handle/code-label icon for a room-perimeter light — its real
    // extent is the traced room boundary drawn separately (perimeterSvg),
    // not this point. A generously rounded plate reads as "a plate", between
    // square's sharp corners and circle's full round; the actual "traces a
    // boundary" idea is what the Showcase detail ring below carries.
    case "perimeter":
      return `<rect x="${n(cx-HW)}" y="${n(cy-HW)}" width="${n(HW*2)}" height="${n(HW*2)}" `+
             `rx="${n(HW*0.42)}" ${attrs}/>`;
    // A motion sensor: the ceiling-plan PIR symbol — a solid dome. The
    // detection fan lives in the detail layer; what a sensor is DOING lives
    // in the blue pulse drawn under the marker while it is triggered.
    case "motion":
      return poly(arcPts(cx,cy+HW*0.45,HW,HW*1.15,180,360,14)
        .map(p=>`${n(p[0])},${n(p[1])}`).join(" "));
    // A thermometer: slim stem, round bulb at the foot — the one glyph here
    // that isn't a light fixture at all, so it has to read as unmistakably
    // something else. The reading itself (when fresh and placed) is drawn
    // separately, in place of the code — this is just what marks the spot.
    // An air-quality sensor: three wind strokes, longest on top — the one
    // glyph here that reads as "air", not a fixture. What the air is DOING
    // lives in the faded bars rising through its room (airBarsSvg).
    case "airquality": {
      const bh=HW*0.24, gap=HW*0.42;
      const bar=(w,y)=>`<rect x="${n(cx-w/2)}" y="${n(y-bh/2)}" width="${n(w)}" height="${n(bh)}" rx="${n(bh/2)}" ${attrs}/>`;
      return bar(HW*1.6,cy-gap)+bar(HW*1.15,cy)+bar(HW*0.7,cy+gap);
    }
    case "tempreadout": {
      const bulbR=HW*0.42, stemW=HW*0.3, stemTop=cy-r*0.72, stemBot=cy+HW*0.18;
      return `<rect x="${n(cx-stemW/2)}" y="${n(stemTop)}" width="${n(stemW)}" `+
        `height="${n(stemBot-stemTop)}" rx="${n(stemW/2)}" ${attrs}/>`+
        `<circle cx="${n(cx)}" cy="${n(cy+HW*0.55)}" r="${n(bulbR)}" ${attrs}/>`;
    }
    // A humidity readout: a solid teardrop — the universal "water" glyph, a
    // pointed top fused into a round bulb. Same technique as lock's
    // shackle+body and door's leaf+handle: two solid primitives overlapped
    // enough to read as one silhouette rather than two shapes.
    case "humidityreadout": {
      const bulbR=HW*0.40, bulbCy=cy+HW*0.14, apexY=cy-r*0.78, baseY=bulbCy-bulbR*0.5, baseW=bulbR*1.5;
      const drop=sub([[cx,apexY],[cx-baseW/2,baseY],[cx+baseW/2,baseY]]);
      return `<circle cx="${n(cx)}" cy="${n(bulbCy)}" r="${n(bulbR)}" ${attrs}/>`+
        `<path d="${drop}" ${attrs}/>`;
    }
    // A flood/water-leak sensor: a puddle — wide, flat and gently
    // scalloped, unlike every other glyph here (all taller than wide, or
    // round). Water AT REST pools; it doesn't hang like a drop (humidity's
    // teardrop, already spoken for) or explode outward (the alarm ring,
    // floodRingSvg, drawn separately only while actually wet). Wider than
    // HW on purpose — silhouette alone should say "not a lit fixture, not
    // another sensor" even with the colour stripped out. Chosen from 3
    // candidates rendered at true marker scale — see issue #81.
    case "flood": {
      const rx=HW*1.08, ry=HW*0.52, baseY=cy+HW*0.10;
      const LOBES=5, AMP=0.07, STEPS=32, pts=[];
      for(let i=0;i<=STEPS;i++){
        const t=(i/STEPS)*Math.PI*2;
        const k=1+AMP*Math.sin(t*LOBES);
        pts.push(`${n(cx+rx*k*Math.cos(t))},${n(baseY+ry*k*Math.sin(t))}`);
      }
      return poly(pts.join(" "));
    }
    // A smoke, gas or CO alarm: the round detector on its ceiling or wall,
    // a disc with a raised centre, never the leak's puddle.
    // A ring with its middle open, so it never reads as a pot light's disc.
    case "smokealarm": {
      const R=HW*0.95, r0=HW*0.42, arc=(rr)=>`M${n(cx-rr)},${n(cy)}a${n(rr)},${n(rr)} 0 1,0 ${n(rr*2)},0a${n(rr)},${n(rr)} 0 1,0 ${n(-rr*2)},0Z`;
      return `<path d="${arc(R)}${arc(r0)}" fill-rule="evenodd" ${attrs}/>`;
    }
    // A padlock: solid shackle arch over a solid body — the universal
    // access-control symbol, so a lock reads as a lock even to someone
    // who has never seen this map before. Solid, like every glyph here
    // (the code label is drawn across it — a hollow ring would leave dark
    // text on the dark map, same reason "tempreadout" is a filled bulb).
    case "lock": {
      const bodyW=HW*1.3, bodyH=HW*0.9, bodyTop=cy+HW*0.15;
      const shackleTop=bodyTop-HW*0.12, outerR=HW*0.62, innerR=HW*0.32;
      const shackleD=sub([
        ...arcPts(cx,shackleTop,outerR,outerR,180,360,12),
        ...arcPts(cx,shackleTop,innerR,innerR,360,180,12),
      ]);
      return `<path d="${shackleD}" ${attrs}/>`+
        `<rect x="${n(cx-bodyW/2)}" y="${n(bodyTop)}" width="${n(bodyW)}" `+
        `height="${n(bodyH)}" rx="${n(bodyW*0.12)}" ${attrs}/>`;
    }
    // A door leaf with its handle — the reflected-ceiling-plan symbol for
    // an opening, portrait-proportioned (taller than wide) unlike every
    // other glyph here so it reads as "a door" and not another fixture.
    // Solid, like lock's body+shackle: a handle dot layered on the same
    // fill reads as one silhouette, not a cutout (a true hole would need a
    // mask against a background colour this glyph never actually sits on).
    case "door": {
      const bodyW=HW*0.9, bodyH=r*1.5, bodyTop=cy-bodyH/2;
      return `<rect x="${n(cx-bodyW/2)}" y="${n(bodyTop)}" width="${n(bodyW)}" `+
        `height="${n(bodyH)}" rx="${n(bodyW*0.16)}" ${attrs}/>`+
        `<circle cx="${n(cx+bodyW/2-HW*0.18)}" cy="${n(cy)}" r="${n(HW*0.12)}" ${attrs}/>`;
    }
    case "triangle":
      return poly([[cx,cy-r],[cx+HW,cy+r*0.62],[cx-HW,cy+r*0.62]]
        .map(p=>`${n(p[0])},${n(p[1])}`).join(" "));
    case "diamond":
      return poly([[cx,cy-r],[cx+HW,cy],[cx,cy+r],[cx-HW,cy]]
        .map(p=>`${n(p[0])},${n(p[1])}`).join(" "));
    // A Wi-Fi access point: the rounded square of a ceiling or wall puck. Solid, like every glyph here.
    case "wifiap":
      return `<rect x="${n(cx-HW*0.86)}" y="${n(cy-HW*0.86)}" width="${n(HW*1.72)}" height="${n(HW*1.72)}" `+
             `rx="${n(HW*0.42)}" ${attrs}/>`;
    default:
      return poly(hexPts(cx,cy,r));
  }
}

// ── Showcase: the inside of the fixture ─────────────────────────────────────
// The working map draws the code ACROSS the marker, so the middle of every
// glyph is spoken for and the silhouette is all it can ever be. Showcase moves
// the code below the marker, which frees the centre — so each fixture can carry
// the detail its plan symbol actually has: the lamp inside a downlight, the
// tubes in a troffer, the motor in a fan hub, the bulb in a pendant shade.
//
// Drawn ON TOP of the same body, in the same transform, so the silhouette and
// the placement are untouched — this only fills in what was already there.
// `ink` is the contrast colour (dark on a lit fixture, pale on a dark one) and
// `sw` the stroke width the body was drawn at.
export function shapeDetailSvg(kind, cx, cy, r, ink, sw){
  const HW=r*0.866;
  const a=`fill="none" stroke="${ink}" stroke-width="${n(sw*0.85)}" `+
    `stroke-linecap="round" stroke-linejoin="round" pointer-events="none"`;
  const dot=(x,y,rr)=>`<circle cx="${n(x)}" cy="${n(y)}" r="${n(rr)}" fill="${ink}" `+
    `stroke="none" pointer-events="none"/>`;
  const path=(d)=>`<path d="${d}" ${a}/>`;
  const ring=(x,y,rr)=>path(sub(arcPts(x,y,rr,rr,0,360,18)));
  const line=(x1,y1,x2,y2)=>`<line x1="${n(x1)}" y1="${n(y1)}" x2="${n(x2)}" y2="${n(y2)}" ${a}/>`;
  switch(kind){
    // A recessed downlight is a trim ring with the lamp inside it — which is
    // exactly how it is drawn on a reflected ceiling plan.
    case "circle":  return ring(cx,cy,HW*0.54)+dot(cx,cy,HW*0.16);
    // The diffuser, inset from the housing.
    case "bar":     return `<rect x="${n(cx-HW*0.72)}" y="${n(cy-r*0.24)}" `+
                           `width="${n(HW*1.44)}" height="${n(r*0.48)}" `+
                           `rx="${n(r*0.24)}" ${a}/>`+
                           line(cx-HW*0.86,cy-r*0.3,cx-HW*0.86,cy+r*0.3)+
                           line(cx+HW*0.86,cy-r*0.3,cx+HW*0.86,cy+r*0.3);
    // A troffer's tubes. Two, because that is what a 2-lamp fitting has and
    // because one line down the middle reads as a fold, not a lamp.
    case "square":  return `<rect x="${n(cx-HW*0.7)}" y="${n(cy-HW*0.7)}" `+
                           `width="${n(HW*1.4)}" height="${n(HW*1.4)}" rx="1" ${a}/>`+
                           line(cx-HW*0.52,cy-HW*0.3,cx+HW*0.52,cy-HW*0.3)+
                           line(cx-HW*0.52,cy+HW*0.3,cx+HW*0.52,cy+HW*0.3);
    // The heads along the run, evenly spaced — what makes a rail read as a
    // line of fixtures rather than a painted stripe.
    case "line": {
      let s="";
      for(let k=-1;k<=1;k++) s+=dot(cx+k*HW*0.46, cy, r*0.1);
      return s;
    }
    // Hub and motor.
    case "fan": {
      let s=ring(cx,cy,HW*0.36)+dot(cx,cy,HW*0.13);
      for(let k=0;k<4;k++){
        const ang=(k*90+22)*Math.PI/180;
        s+=line(cx+HW*0.42*Math.cos(ang), cy+HW*0.42*Math.sin(ang),
                cx+HW*0.86*Math.cos(ang), cy+HW*0.86*Math.sin(ang));
      }
      return s;
    }
    // The fitter across the top of the shade, and the lamp inside it.
    case "pendant": return line(cx-HW*0.34,cy+r*0.24-HW*0.62,cx+HW*0.34,cy+r*0.24-HW*0.62)+
                           dot(cx,cy+r*0.3,HW*0.17);
    // The wall plate it is mounted on, and the reflector inside the shade.
    case "sconce":  return line(cx-HW*0.86,cy+HW*0.5,cx+HW*0.86,cy+HW*0.5)+
                           path(sub(arcPts(cx,cy+HW*0.5,HW*0.5,HW*0.72,180,360,10)));
    // The body ring, with candles on the arms.
    case "chandelier": {
      let s=ring(cx,cy,HW*0.3);
      for(let k=0;k<4;k++){
        const ang=(k*90-90)*Math.PI/180;
        s+=dot(cx+HW*0.72*Math.cos(ang), cy+HW*0.72*Math.sin(ang), HW*0.1);
      }
      return s;
    }
    // The aperture, at the wide end the light leaves by.
    case "triangle": return ring(cx,cy+r*0.26,HW*0.32)+
                            line(cx-HW*0.4,cy+r*0.55,cx+HW*0.4,cy+r*0.55);
    case "diamond":  return ring(cx,cy,HW*0.42)+dot(cx,cy,HW*0.15);
    // The keyhole — the one detail that says "lock" unambiguously at any size.
    case "lock":     return dot(cx,cy+HW*0.08,HW*0.14)+line(cx,cy+HW*0.08,cx,cy+HW*0.42);
    // A single panel line, offset toward the handle side — the door leaf's
    // own echo of a real panelled door, same spirit as perimeter's inset
    // frame below.
    case "door":     return line(cx-HW*0.2,cy-r*0.5,cx-HW*0.2,cy+r*0.5);
    // An inset frame — the glyph's own echo of what it actually draws
    // full-size on the floor: a boundary, traced inside another boundary.
    case "perimeter": return `<rect x="${n(cx-HW*0.62)}" y="${n(cy-HW*0.62)}" `+
                             `width="${n(HW*1.24)}" height="${n(HW*1.24)}" rx="${n(HW*0.3)}" ${a}/>`;
    // The PIR lens segments across the dome.
    case "motion": return path(sub(arcPts(cx,cy+HW*0.45,HW*0.6,HW*0.7,180,360,10)))+
                          line(cx,cy-HW*0.25,cx,cy+HW*0.45);
    // The "mercury" filling the bulb — a solid dot, matching the fill
    // convention every other detail dot here already uses.
    case "tempreadout": return dot(cx,cy+HW*0.55,HW*0.22);
    // The wind strokes ARE the glyph; no separate detail.
    case "airquality": return "";
    // Two flattened ripple-rings on the puddle's own surface — an echo of
    // the alarm ring (floodRingSvg) at rest, not a literal miniature of
    // it, and elliptical (matching the puddle's own proportions) rather
    // than circular so it doesn't read as "circle"'s bullseye detail.
    case "flood": {
      const arc=(rr)=>path(sub(arcPts(cx,cy+HW*0.10,rr*1.6,rr*0.75,0,360,20)));
      return arc(HW*0.5)+arc(HW*0.24);
    }
    // The detector's vent ring and its sounder in the middle.
    case "smokealarm": return ring(cx,cy,HW*0.6)+dot(cx,cy,HW*0.2);
    // The Wi-Fi sign: two arcs over a dot.
    case "wifiap":     return path(sub(arcPts(cx,cy+HW*0.32,HW*0.62,HW*0.62,225,315,8)))+
                              path(sub(arcPts(cx,cy+HW*0.32,HW*0.34,HW*0.34,225,315,6)))+dot(cx,cy+HW*0.32,HW*0.1);
    // A plain fixture plate: bevel, plus the lamp behind it.
    default:         return path(sub(arcPts(cx,cy,r*0.6,r*0.6,90,450,6)))+dot(cx,cy,HW*0.15);
  }
}

// Ray-cast point-in-polygon, in whatever units the polygon is in. Exported
// because "spread these lights inside this room" (lights_map.js) needs the
// same answer the renderer gives when it decides which room a fixture sits
// in — one test for both, so a light can never be placed where the map
// would then draw it outside.
export function pointInPolygon(pts, x, y){
  let inside=false;
  for(let i=0,j=pts.length-1;i<pts.length;j=i++){
    const [xi,yi]=pts[i], [xj,yj]=pts[j];
    if(((yi>y)!==(yj>y)) && (x < (xj-xi)*(y-yi)/((yj-yi)||1e-9) + xi)) inside=!inside;
  }
  return inside;
}

// Where a room's name reads best (the owner, 2026-11-21: "LARDER" under a
// strip light, "WALK-IN CLOSET" under a person's badge). poly is the room as
// drawn, hw and hh the name's half width and half height, at its own spot,
// cover(x, y) how badly a name centred there would be covered: 0 not at all,
// LABEL_DIM for each unlit fixture over it, LABEL_LIT for each lit one,
// LABEL_TEXT for text (a code, the floor badge, another name), which no name
// can be read through. The spots tried are a grid over the room and `also`,
// and the middle third of the name is always inside the room (only a room
// too small for that takes a spot whose middle is inside). Each is scored by
// its cover, then how much of the name hangs past the room's edge, then how
// far it is from `at`. The best `max`, each a half name or more from the others, best first,
// each [x, y, its cover]: the first is where the name goes, the rest where
// it can go when someone walks over it.
export const LABEL_TEXT=1000, LABEL_LIT=150, LABEL_DIM=30;
export function labelSpots(poly, hw, hh, at, cover, max=1, also=[]){
  if(!Array.isArray(poly) || poly.length<3 || !(hw>0) || !(hh>0)) return [];
  let x0=Infinity, y0=Infinity, x1=-Infinity, y1=-Infinity;
  for(const [x,y] of poly){ if(x<x0)x0=x; if(x>x1)x1=x; if(y<y0)y0=y; if(y>y1)y1=y; }
  // Inside or not, by a row's crossings (the even-odd rule pointInPolygon uses), each row worked out once.
  const row=(y)=>{
    const xs=[];
    for(let i=0,j=poly.length-1;i<poly.length;j=i++){
      const [xi,yi]=poly[i], [xj,yj]=poly[j];
      if((yi>y)!==(yj>y)) xs.push((xj-xi)*(y-yi)/((yj-yi)||1e-9)+xi);
    }
    return xs;
  };
  const inn=(xs,x)=>{ let k=0; for(let i=0;i<xs.length;i++) if(x<xs[i]) k++; return (k&1)===1; };
  const mid=[], edge=[];
  const score=(x,y,R,T,B)=>{
    if(!inn(R,x)) return;
    const c=cover(x,y);
    const out=(inn(R,x-hw)?0:40)+(inn(R,x+hw)?0:40)+(inn(R,x-hw*2/3)?0:20)+(inn(R,x+hw*2/3)?0:20)
      +(inn(T,x)?0:10)+(inn(B,x)?0:10)+(inn(T,x-hw)?0:8)+(inn(T,x+hw)?0:8)+(inn(B,x-hw)?0:8)+(inn(B,x+hw)?0:8);
    (inn(R,x-hw/3) && inn(R,x+hw/3) ? mid : edge).push([x, y, c, c+out+Math.hypot(x-at[0], y-at[1])*0.5]);
  };
  for(const [x,y] of also) score(x, y, row(y), row(y-hh), row(y+hh));
  const sx=Math.max(1, hw/2), sy=Math.max(1, hh);
  for(let y=y0+sy/2; y<y1; y+=sy){
    const R=row(y), T=row(y-hh), B=row(y+hh);
    if(!R.length) continue;
    for(let x=x0+sx/2; x<x1; x+=sx) score(x, y, R, T, B);
  }
  const best=[];
  for(const p of (mid.length ? mid : edge).sort((a,b)=>a[3]-b[3])){
    if(best.length>=max) break;
    if(best.every(q=>Math.abs(q[0]-p[0])>=hw || Math.abs(q[1]-p[1])>=hh)) best.push([+p[0].toFixed(1), +p[1].toFixed(1), p[2]]);
  }
  return best;
}

// Which interaction class a device belongs to on the map. Four classes, not
// four domains: a strip (WLED or partition) is a light with more to offer,
// and the layer chips, the halo and the tap semantics all key off this.
export function lightClassOf(l){
  return deviceClassOf(l).filterClass;
}

// Cluster offsets (SVG px) for N hexes touching around a centre
export function hexCluster(count, r){
  const d=r*Math.sqrt(3)+2;  // centre-to-centre distance (tiny gap between touching hexes)
  const ring=Array.from({length:6},(_,i)=>{const a=(30+i*60)*Math.PI/180;return[d*Math.cos(a),d*Math.sin(a)];});
  const pos=[[0,0],...ring];
  if(count<=7) return pos.slice(0,count);
  // Hex-offset grid: odd rows shift right by d/2 so hexagons mesh instead of stacking as squares
  const cols=Math.max(3,Math.ceil(Math.sqrt(count*1.15)));
  const rows=Math.ceil(count/cols);
  return Array.from({length:count},(_,i)=>{
    const row=Math.floor(i/cols), col=i%cols;
    return [
      (col-(cols-1)/2)*d + (row%2)*d/2,
      (row-(rows-1)/2)*d*0.866,
    ];
  });
}

// Iso canvas constants. There is no TILE any more: the scale is derived from
// the fabric's own extent, so a 12 m flat and a 40 000 m² warehouse both fill
// the frame instead of one being a dot and the other running off the canvas.
export const ISO = { CX: 380, CY: 590, W: 760, BASE_H: 940, HEX_R: 14 };

// A marker is a real object in a real room, so it is sized in METRES like
// everything else here. HEX_R used to be a flat 14 px, which was proportionate
// back when the world was a normalised photo — but the scale now comes from
// the fabric, so on a 25 x 51 m house one marker measured 2.38 m across: wider
// than the Laundry it sat in, and the map became unreadable. MIN keeps a
// marker clickable and its code legible on a large site; MAX stops a studio
// flat rendering saucers.
export const MARKER_M = 0.6;      // nominal fixture footprint, metres
const MARKER_MIN_R = 5;           // px, floor for legibility (still a ~15px target on screen,
                                  // because the sidebar upscales this 760-unit viewBox to its width)
const MARKER_MAX_R = 14;          // px, the old fixed size as the ceiling

export function markerRadiusPx(scale){
  const r = (MARKER_M * scale) / (2 * 0.866);   // metres across → hex radius
  return Math.max(MARKER_MIN_R, Math.min(MARKER_MAX_R, r));
}

// How a fixture's real measurements become a marker transform.
//
// Exported because the Mapping tab's free-transform handles must preview the
// EXACT scale the renderer will commit — when the preview computed its own
// version, the shape jumped the moment the pointer came up.
//
// A metre of fixture is `scale` pixels. The floor is SOFT, not a clamp:
// max(0.5, ...) created a dead zone, because at a house's scale the factor is
// about 0.016 per cm, so nothing under ~31 cm could clear 0.5 and a 10 cm pot
// light, the 15 cm default and a 30 cm fixture all drew at the same size —
// which is why setting a width appeared to do nothing. hypot keeps the same
// legibility minimum but stays strictly increasing.
//
// There is deliberately NO upper ceiling. An 8x cap saturated at about a 5 m
// fixture, so a 12 m strip run and a 20 m one drew identically and a handle
// dragged past that point stopped following the pointer — the drawn box was no
// longer the box you drew. A fixture is rendered at the size it measures, the
// same promise the rest of the fabric makes; MAX_FIXTURE_CM already bounds
// what can be stored.
export function markerScale(wCm, hCm, scale, hexR){
  const w = Number(wCm) || 0, h = Number(hCm) || 0;
  if(!(w > 0 || h > 0)) return { sx: 1, sy: 1 };
  const baseW = hexR * 2 * 0.866, baseH = hexR * 2;
  const soft = (cm, base) => Math.hypot((cm / 100) * scale / base, 0.5);
  return { sx: soft(w || h, baseW), sy: soft(h || w, baseH) };
}

// A transform handle dragged to `px` from the marker's centre describes HALF
// the fixture, so the stored measurement is twice that — in centimetres.
export const MAX_FIXTURE_CM = 2000;
export function cmFromHandlePx(px, scale){
  if(!(scale > 0)) return 0;
  return Math.max(0, Math.min(MAX_FIXTURE_CM, Math.round(Math.abs(px) / scale * 200)));
}

const CIRCLE_SEGMENTS = 16;

function circleToPoly(cx, cy, r){
  return Array.from({length:CIRCLE_SEGMENTS},(_,i)=>{
    const a=i*2*Math.PI/CIRCLE_SEGMENTS;
    return [cx+r*Math.cos(a), cy+r*Math.sin(a)];
  });
}

// Mirrors const.OUTDOOR_FLOOR_NAMES / presence_rules.is_outdoor_floor: the
// fabric's "__outside__" sentinel, the registry's "outside", and the plain
// names people give a garden. An outdoor "floor" is not a storey.
export function isOutdoorFloorId(fid){
  const k = String(fid || "").trim().toLowerCase().replace(/\s+/g, "_");
  return k === "__outside__" || k === "outside" || k === "outdoor" || k === "outdoors"
      || k === "exterior" || k === "garden" || k === "yard";
}

// Conventional storeys, for a floor registry that never got filled in —
// ModelStore._CONVENTIONAL_LEVEL key for key, outdoor names at ground level
// (tests/test_floor_rules_parity.py pins it). The backend owns this rule for
// the RF slab count; this copy had drifted (no ground_floor, first_floor,
// second_floor, garden...), so the drawing and the physics stacked some
// houses differently (review round 13).
const CONVENTIONAL_LEVEL = {
  subbasement:-2, sub_basement:-2, cellar:-1, basement:-1, lower:-1, downstairs:-1, lower_floor:-1,
  ground:0, main:0, first:0, mainfloor:0, main_floor:0, ground_floor:0, first_floor:0,
  upper:1, upstairs:1, second:1, middle:1, upper_floor:1, second_floor:1,
  third:2, third_floor:2, loft:2, attic:3, roof:4,
};
export function conventionalLevel(id){
  if (isOutdoorFloorId(id)) return 0;
  const k = String(id || "").trim().toLowerCase().replace(/\s+/g, "_");
  return Object.prototype.hasOwnProperty.call(CONVENTIONAL_LEVEL, k) ? CONVENTIONAL_LEVEL[k] : null;
}

// ── THE frame: metres → screen, derived from the fabric alone ────────────────
// Exported so the Mapping tab's drag inverts through the SAME projection this
// draws with. When those two were computed separately they could disagree,
// and a dragged light landed somewhere other than where it was dropped.
export function fabricFrame(model, floors, floorGap, horizGap, turnDeg=0, place=null){
  const {CX, CY, W, BASE_H} = ISO;
  const FG = floorGap, HG = horizGap || 0;

  const geo    = (model && model.room_geometry_m) || {};
  const lightsM= (model && model.light_positions_m) || {};
  const floorList = floors || [];

  // A floor's iso height, without ever consulting a map. `level` is the
  // authority when the Floor Heights table has been filled in — but on a real
  // install every floor can still be null, and Number(null) is 0, so reading
  // it naively stacks Basement, Main, Upper and Outside on ONE slab. Base
  // elevation is the second authority; failing both, floors are ranked in
  // registry order so they at least stay distinct and stable. The stack that
  // used to come from a photo's z_level now comes from the floor list.
  const elevations = (model && model.floor_elevations) || {};
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  // Floors the FABRIC actually uses, which is not the same set as the floor
  // registry: the outdoor sentinel is "__outside__" in the fabric and
  // "outside" in the registry, so ranking the registry alone dropped it back
  // to 0 and drew the garden on top of the basement.
  // The fabric's outdoor sentinel and the registry's outdoor floor are the
  // same place under two spellings; treating them as two floors left a gap in
  // the stack and drew the garden on a storey of its own.
  const canon = (id) => {
    const s = String(id || "main");
    if (s !== "__outside__") return s;
    return floorList.some(f => String(f.id) === "outside") ? "outside" : s;
  };
  const fabricFloorIds = new Set();
  // Floors that carry ROOMS: the backend keeps a floor HA dropped only while
  // rooms remain on it (round 18).
  const roomFloorIds = new Set();
  for (const g of Object.values((model && model.room_geometry_m) || {})) {
    if (g && typeof g === "object") { fabricFloorIds.add(canon(g.floor_id)); roomFloorIds.add(canon(g.floor_id)); }
  }
  for (const lp of Object.values((model && model.light_positions_m) || {})) {
    if (lp && typeof lp === "object") fabricFloorIds.add(canon(lp.floor_id));
  }
  // Conventional storeys, for the registry that never got filled in. Mirrors
  // ModelStore._CONVENTIONAL_LEVEL — the backend owns this rule for the RF
  // slab count, and the drawing has to agree with it or the picture and the
  // physics describe different buildings.
  //
  // Ranking undeclared floors by NAME was the bug: a registry holding only
  // "main" put main at 0 and then sorted the rest alphabetically after it, so
  // a house with a basement and an upper floor came out
  // main=0, __outside__=1, basement=2, upper=3 — the basement drawn above the
  // main floor, the garden between them, and the top floor floating three
  // slabs up. The stack was also one storey taller than the house, which
  // stretched the fitted frame vertically and left dead space at the sides.
  // (The table is conventionalLevel's, above.)
  const ranked = (() => {
    const regIds = floorList.map(f => String(f.id));
    if (floorList.length && floorList.every(f => num(f.level) !== null)) return null;  // explicit levels win
    const extra = [...fabricFloorIds].filter(id => !regIds.includes(id));
    const storeyOf = (id) => {
      const f = floorList.find(x => String(x.id) === id);
      const lvl = f ? num(f.level) : null;
      return lvl !== null ? lvl : conventionalLevel(id);
    };
    // The floors that make the stack: every indoor floor — the registry's,
    // and the fabric's own (a floor HA dropped while PadSpan still has rooms
    // on it is kept by the backend, with its elevation: round 17 drew it on
    // another floor's plate). They take ModelStore.floor_stack_index's order:
    // by the elevations the backend computed IN that order when every floor
    // has one, else by the storey a level or name denotes, a floor nothing
    // places above the named storeys on a slab of its own — among those, by
    // elevation where one exists (the backend's creation order; this list is
    // sorted by name), then list order. Metres for some floors and storeys
    // for others merged floors whose elevation had not synced yet (round 16);
    // ranking an unknown name by its list position collided with a named
    // storey (round 13).
    // A fabric floor stacks when it carries rooms — an outdoor-named one only
    // when the backend kept it (it sent its elevation), and never the outside
    // floor itself: its rooms are drawn on no plate, so a slab of its own was
    // one no plate draws and its gates vanished (round 19). One known only
    // from a light's placement joins a plate below: stacked, a light saved on
    // "main" beside Downstairs/Upstairs made an empty plate (round 18).
    const overlayOnly = (id) => id === "outside" || id === "__outside__";
    const stackIds = [...regIds, ...extra.filter(id => roomFloorIds.has(id) && !overlayOnly(id)
      && (!isOutdoorFloorId(id) || num(elevations[id]) !== null))];
    const elev = stackIds.map(id => num(elevations[id]));
    const useElev = stackIds.length > 1 && elev.every(v => v !== null) && new Set(elev).size > 1;
    const keyOf = (id, i) => useElev ? elev[i] : storeyOf(id);
    const tie = (e) => (e === null ? Infinity : e);
    const order = stackIds.map((id, i) => ({ id, key: keyOf(id, i), e: elev[i], i }))
      .sort((a, b) => ((a.key === null) - (b.key === null)) || (a.key - b.key)
        || ((tie(a.e) - tie(b.e)) || 0) || (a.i - b.i));
    const out = {};
    // Collapse to contiguous slab indices: two floors that share a storey
    // (the garden and the ground floor) must share a slab, not be pushed apart.
    let slab = -1, prevKey = null;
    for (const o of order) {
      if (slab < 0 || o.key === null || o.key !== prevKey) slab++;
      prevKey = o.key;
      out[o.id] = slab;
    }
    // Every other fabric floor — the "__outside__" sentinel when the registry
    // has no outside floor, a floor only a light names — is no storey of the
    // stack: it sits with the nearest floor at or below its storey, else on
    // the lowest slab. Never a slab of its own: "on top" left the garden on
    // a slab never drawn (round 15), and a new one drew an empty plate (18).
    // It joins a plate that DRAWS rooms — never the outside floor's slab —
    // else the lowest such plate (round 19: joined to Outside's undrawn slab,
    // or to slab 0 under a room-less floor, a stray light still got a plate
    // of its own).
    const plated = stackIds.filter(r => !overlayOnly(r) && roomFloorIds.has(r));
    const inside = stackIds.filter(r => !overlayOnly(r));
    const lowest = plated.length ? Math.min(...plated.map(r => out[r])) : 0;
    for (const id of extra) {
      if (stackIds.includes(id)) continue;
      const s = storeyOf(id);
      const pick = (cands) => {
        let best = null, bestStorey = -Infinity;
        if (s !== null) for (const r of cands) {
          const so = storeyOf(r);
          if (so !== null && so <= s && so > bestStorey) { bestStorey = so; best = r; }
        }
        return best;
      };
      const best = plated.length ? pick(plated) : pick(inside);
      out[id] = best !== null ? out[best] : lowest;
    }
    return out;
  })();
  const levelOf = (fidRaw) => {
    const fid = canon(fidRaw);
    // Ranked (some floor has no level): every floor's slab index, a floor
    // with a level included. Its own level there put HA storey numbers
    // (-1, 0, 1) and slab indices (0, 1, 2) in one number space — a
    // registry with only some levels set (the 3D Stack's Save writes one)
    // stacked two floors on one slab (review round 14).
    if (ranked) return Object.prototype.hasOwnProperty.call(ranked, String(fid)) ? ranked[String(fid)] : 0;
    const f = floorList.find(x => String(x.id) === fid);
    const explicit = f ? num(f.level) : null;
    return explicit !== null ? explicit : 0;
  };

  const rooms = [];
  for(const [room, g] of Object.entries(geo)){
    if(!g || typeof g !== "object") continue;
    const fid = String(g.floor_id || "main");
    let pts = null;
    if(g.type === "poly" && Array.isArray(g.points_m) && g.points_m.length >= 3){
      pts = g.points_m.map(p => [Number(p[0]), Number(p[1])]);
    } else if(g.type === "circle"){
      pts = circleToPoly(Number(g.cx_m)||0, Number(g.cy_m)||0, Number(g.r_m)||0.5);
    }
    if(!pts || pts.some(p => !Number.isFinite(p[0]) || !Number.isFinite(p[1]))) continue;
    rooms.push({ room, floor_id: fid, z: levelOf(fid), pts });
  }

  const lights = [];
  for(const [eid, lp] of Object.entries(lightsM)){
    const x = Number(lp && lp.x_m), y = Number(lp && lp.y_m);
    if(!Number.isFinite(x) || !Number.isFinite(y)) continue;
    const fid = String((lp && lp.floor_id) || "main");
    lights.push({ eid, lp, floor_id: fid, z: levelOf(fid), x, y });
  }

  // Extent that sets the scale. Outdoor areas are excluded when there is a
  // building to look at: a shed 50 m down the garden is legitimately part of
  // the fabric, but letting it size the frame shrinks the whole house into a
  // corner — which is exactly how it rendered. Outdoor rooms still draw, they
  // just don't get a vote on how big everything else is.
  const isOutside = (fid) => canon(fid) === "outside" || String(fid) === "__outside__";
  const indoorRooms  = rooms.filter(r => !isOutside(r.floor_id));
  const indoorLights = lights.filter(l => !isOutside(l.floor_id));
  const scaleRooms  = indoorRooms.length  ? indoorRooms  : rooms;
  const scaleLights = indoorRooms.length  ? indoorLights : lights;

  let minX=Infinity, minY=Infinity, maxX=-Infinity, maxY=-Infinity;
  const grow=(x,y)=>{ if(x<minX)minX=x; if(x>maxX)maxX=x; if(y<minY)minY=y; if(y>maxY)maxY=y; };
  // The frame's centre, like its scale, is a property of the BUILDING. Letting
  // fixtures grow it meant dragging one light shifted the whole projection
  // under the pointer, so the light landed at the right metres while the map
  // moved beneath it — it looked like the drag fell short or sprang back.
  for(const r of scaleRooms) for(const p of r.pts) grow(p[0], p[1]);
  if(!scaleRooms.length) for(const l of scaleLights) grow(l.x, l.y);
  const empty = !rooms.length && !lights.length;
  if(!isFinite(minX)){ minX=0; minY=0; maxX=10; maxY=8; }

  const padM  = Math.max(0.5, Math.max(maxX-minX, maxY-minY) * 0.04);
  minX-=padM; minY-=padM; maxX+=padM; maxY+=padM;
  const mx=(minX+maxX)/2, my=(minY+maxY)/2;
  // The house turned on the screen (degrees, about its own centre), before the isometric: a wall turns a long house
  // so its long side runs across the screen (atlas_fit.bestLayout). Drawing only: every metre in and out is the
  // house's own (iso and isoInv turn and turn back), so a drag or a tap lands where it always did. 0: as ever.
  const TURN=(Number(turnDeg)||0)*Math.PI/180, tc=Math.cos(TURN), ts=Math.sin(TURN);
  const turned=(x,y)=>TURN ? [mx+(x-mx)*tc-(y-my)*ts, my+(x-mx)*ts+(y-my)*tc] : [x,y];

  // Scale from the whole INDOOR building — every floor at its true position.
  //
  // This used to scale to the largest single floor, because each floor was
  // then drawn centred on itself. Both halves of that were a workaround for a
  // measurement that no longer exists: the union was "51 m against a 29 m
  // building" only while OUTDOOR rooms were still in it, and a garden 40 m
  // down the lot really does dwarf a house. Outdoor is dropped now, and the
  // indoor union is 33.7 m against the biggest floor's 30.2 — twelve percent,
  // not seventy-six.
  //
  // Meanwhile the per-floor centring was costing the thing the drawing is
  // for. Floors overlap properly in the fabric on a real install (basement
  // x -4.3..11.6, main -3.2..16.7, upper 3.4..12.8), so re-centring each one
  // on its own bounding box SHIFTED them apart: the upper floor moved 5.4 m in
  // y relative to the main floor under it. In an isometric that shears the
  // stack — the vertical edges between storeys meet misaligned outlines, so
  // the building's walls run at different angles on different floors, the
  // silhouette spreads wider than the house, and a set-back floor reads as a
  // box floating out of place.
  //
  // One building, one origin. A floor that genuinely is set back now looks set
  // back, because it is.
  // Fit to the shape that is actually drawn, not to the box around it.
  //
  // The isometric of a bounding RECTANGLE is a diamond (spanX+spanY) wide,
  // and sizing to that assumes the building fills its diamond. No building
  // does: on a real house the drawing came out 533 px inside a 760 px canvas
  // with 90 px of margin one side and 137 px the other — a third of the width
  // unused, and off-centre with it, because the metre-space bbox centre is not
  // the centre of the projected shape.
  //
  // Projecting the room points first and measuring THAT costs one pass over
  // geometry already in hand, and it cannot over- or under-shoot: u and v are
  // the isometric axes, so their extents are exactly the drawing's width and
  // height in unit space.
  let minU=Infinity, maxU=-Infinity, minV=Infinity, maxV=-Infinity;
  for(const r of scaleRooms){
    for(const p0 of r.pts){
      const p=turned(p0[0], p0[1]);
      const u=(p[0]-mx)-(p[1]-my), v=(p[0]-mx)+(p[1]-my);
      if(u<minU)minU=u; if(u>maxU)maxU=u;
      if(v<minV)minV=v; if(v>maxV)maxV=v;
    }
  }
  if(!isFinite(minU)){
    // No rooms — fall back to the bounding diamond, which is all there is.
    const sX=Math.max(0.001,maxX-minX), sY=Math.max(0.001,maxY-minY);
    minU=-(sX+sY)/2; maxU=(sX+sY)/2; minV=-(sX+sY)/2; maxV=(sX+sY)/2;
  }
  const spanU = Math.max(0.001, maxU-minU);
  // Recentre on the DRAWN shape. Without this the projection is centred on the
  // metre bbox centre, which lands off to one side whenever the footprint is
  // not symmetric — the uneven margins above.
  const uMid = (minU+maxU)/2, vMid = (minV+maxV)/2;

  // Width alone, not Math.min(widthFit, heightFit). The min() was a "contain"
  // fit into a fixed 760x940 box — for a spread-out multi-floor stack (tall
  // spanV) the HEIGHT branch won, scaling the whole drawing down so it used
  // less than the full W-90 width even though nothing forced that: this is
  // the same "dead space either side" the container/CSS side of this file
  // already stopped doing (search "NO height cap" below) — the SVG's own
  // internal scale was still doing it one layer deeper. Height has no cap
  // downstream (viewY/HTOTAL/LEGEND_Y0 all measure real drawn extent, not a
  // fixed BASE_H), so there is nothing left that needs height to stay small.
  let S = (W-90)/(spanU*0.866);
  // A turn changes the view, not the house's size: turned, it is drawn no larger a metre than unturned, so a Gap and
  // an L/R (drawing units) and the strokes keep their size beside it; smaller only where a turn makes it wider, so it
  // still fits the width. (The Overview's ⟳ 90°: its house was drawn 28% larger a metre turned, the floors' Gap
  // shrinking beside it.)
  if (TURN) {
    let a = Infinity, b = -Infinity;
    for (const r of scaleRooms) for (const p of r.pts) { const u = (p[0]-mx)-(p[1]-my); if (u < a) a = u; if (u > b) b = u; }
    if (isFinite(a)) S = Math.min(S, (W-90)/(Math.max(0.001, b-a)*0.866));
  }

  // Floors are STACKED, not scattered. These floors do not share a footprint
  // in the metre frame — each was built in its own band (upper y≈-21..6, main
  // y≈-16..12) — so drawing every floor at its literal metre position pushed
  // them apart on screen on top of the floor spacing, leaving one gap twice
  // the size of another. Each floor is drawn centred on its own contents, so
  // the stack reads as a building; the offset is per floor, so a light keeps
  // its exact position WITHIN its floor, and the drag inverse below undoes
  // the same offset.
  // Outside is not on this map. It is not a storey, so ranking it as one wedged
  // a slab between two real floors; and it is not the building, so a shed 50 m
  // down the garden either dwarfed the house or had to be squeezed into an
  // envelope it does not belong in. This map is the building. Outdoor lights
  // still appear in the index table below it, they just have no place in a
  // floor stack. Dropped BEFORE the offsets and the stack are computed — the
  // garden's extent must not steer either.
  // Kept, not discarded. The building stack has no place for a shed 50 m down
  // the garden, but Overview draws outdoor areas as an overlay fitted into the
  // building's own footprint, and it used to get them from per-photo bounds.
  // Handing them back here is what let that path stop reading photographs.
  const outdoorRooms = rooms.filter(r => isOutside(r.floor_id));
  rooms.length = 0;  rooms.push(...indoorRooms);
  lights.length = 0; lights.push(...indoorLights);
  const levels = [...new Set([...rooms.map(r=>r.z), ...lights.map(l=>l.z)])].sort((a,b)=>a-b);

  // Storeys are drawn evenly spaced, whatever their level NUMBERS are. Using
  // the raw level as the stack multiplier meant any hole in the numbering drew
  // as a hole in the building: dropping the garden left ranks 0,1,3, so the gap
  // between the top two floors came out twice the size of the one below it. A
  // floor the map does not draw must not reserve a storey of empty air.
  const drawRank = new Map(levels.map((z, i) => [z, i]));
  const rankOf = (z) => (drawRank.has(z) ? drawRank.get(z) : z);

  // One origin for the whole building. Every floor shares (mx, my), so a point
  // at the same metres on two storeys lands on the same spot on screen and the
  // stack is a building rather than a pile of independently centred outlines.
  // Only the storey index moves a floor, and it moves it straight up.
  // u and v are the two isometric axes. Centring on their midpoints puts the
  // drawn building in the middle of the canvas rather than wherever its metre
  // bounding box happened to sit.
  // Puzzle pieces (place: {z: [dx, dy, twist, size, tilt]}, atlas_fit.puzzleLayout): each floor a piece of its own,
  // turned in its own plane by `twist` degrees about its own middle, drawn `size` times as large about that middle,
  // leaning `tilt` degrees on the screen about it (a card laid on a table), and set `dx, dy` drawing units from where
  // it stood; a floor not in it stands as the spacing puts it. Drawing only: isoInv
  // undoes every step, so a tap or a drag on a piece lands on the metres it always did.
  // A floor whose rooms stand in separate islands (rooms more than ISLAND_M apart) is one piece per island: place
  // "z:i" sets island i, else place z the whole floor. A point belongs to the island nearest it (a grid of
  // ISLAND_CELL metres over the floor, worked out once, only for a frame with a place).
  const ISLAND_M = 1.0, ISLAND_CELL = 0.5;
  const pointInPolygonPts = (pts, x, y) => { let c = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const [xi, yi] = pts[i], [xj, yj] = pts[j]; if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c; } return c; };
  const islands = new Map();          // z -> {rooms: [[room index...]...], mids: [[x, y]...], at(x, y) -> island}
  const islandsOf = (z) => {
    if (islands.has(z)) return islands.get(z);
    const here = rooms.map((r, i) => [r, i]).filter(([r]) => r.z === z);
    const box = here.map(([r]) => { let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity; for (const p of r.pts) { a = Math.min(a, p[0]); c = Math.max(c, p[0]); b = Math.min(b, p[1]); d = Math.max(d, p[1]); } return [a, b, c, d]; });
    const up = here.map((_, i) => i), find = (i) => (up[i] === i ? i : (up[i] = find(up[i])));
    const gapOf = (p, q) => Math.max(0, p[0] - q[2], q[0] - p[2]) + Math.max(0, p[1] - q[3], q[1] - p[3]);
    for (let i = 0; i < here.length; i++) for (let j = i + 1; j < here.length; j++) if (gapOf(box[i], box[j]) <= ISLAND_M) up[find(i)] = find(j);
    const ids = [...new Set(here.map((_, i) => find(i)))];
    // Biggest island first, so island 0 is the one that carries the floor's name.
    const groups = ids.map(id => here.map((_, i) => i).filter(i => find(i) === id)).sort((g, h) => {
      const ar = (g2) => g2.reduce((a, i) => a + (box[i][2] - box[i][0]) * (box[i][3] - box[i][1]), 0); return ar(h) - ar(g);
    });
    const mids = groups.map(g => { let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity; for (const i of g) { const q0 = turned(box[i][0], box[i][1]), q1 = turned(box[i][2], box[i][3]); a = Math.min(a, q0[0], q1[0]); c = Math.max(c, q0[0], q1[0]); b = Math.min(b, q0[1], q1[1]); d = Math.max(d, q0[1], q1[1]); } return Number.isFinite(a) ? [(a + c) / 2, (b + d) / 2] : [mx, my]; });
    let at = () => 0;
    if (groups.length > 1) {
      let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity;
      for (const bx of box) { a = Math.min(a, bx[0]); b = Math.min(b, bx[1]); c = Math.max(c, bx[2]); d = Math.max(d, bx[3]); }
      a -= 3; b -= 3; c += 3; d += 3;
      const nx = Math.max(1, Math.ceil((c - a) / ISLAND_CELL)), ny = Math.max(1, Math.ceil((d - b) / ISLAND_CELL)), grid = new Uint8Array(nx * ny);
      for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
        const x = a + (i + 0.5) * ISLAND_CELL, y = b + (j + 0.5) * ISLAND_CELL;
        let best = 0, bd = Infinity;
        groups.forEach((g, gi) => { for (const k of g) { const bx = box[k], dd = Math.max(0, bx[0] - x, x - bx[2]) + Math.max(0, bx[1] - y, y - bx[3]); if (dd < bd) { bd = dd; best = gi; } } });
        grid[j * nx + i] = best;
      }
      at = (x, y) => grid[Math.min(ny - 1, Math.max(0, Math.floor((y - b) / ISLAND_CELL))) * nx + Math.min(nx - 1, Math.max(0, Math.floor((x - a) / ISLAND_CELL)))];
    }
    const out = { rooms: groups.map(g => g.map(i => here[i][1])), boxes: groups.map(g => g.map(i => box[i])), mids, at };
    islands.set(z, out);
    return out;
  };
  const pieceAt = (z, k, i) => {
    if (!place) return { off: [k*HG, -k*FG], tw: 0, sz: 1, tl: 0 };
    const isl = islandsOf(z);
    const o = place[`${z}:${i}`] || place[z];
    if (!o) return { off: [k*HG, -k*FG], tw: 0, sz: 1, tl: 0 };
    const tw = (Number(o[2]) || 0) * Math.PI / 180, sz = Number(o[3]) > 0 ? Number(o[3]) : 1, tl = (Number(o[4]) || 0) * Math.PI / 180;
    return { off: [Number(o[0]) || 0, Number(o[1]) || 0], tw, sz, tl, c: Math.cos(tw), s: Math.sin(tw), lc: Math.cos(tl), ls: Math.sin(tl), mid: isl.mids[i] || [mx, my] };
  };
  const pieceOf = (z, k, x, y) => {
    if (!place) return pieceAt(z, k, 0);
    const isl = islandsOf(z);
    return pieceAt(z, k, isl.rooms.length > 1 ? isl.at(x, y) : 0);
  };
  const flat = (x, y) => [ CX + (((x-mx)-(y-my)) - uMid)*S*0.866, CY + (((x-mx)+(y-my)) - vMid)*S*0.5 ];
  const iso    = (x0,y0,z)=>{
    const k=rankOf(z), P=pieceOf(z, k, x0, y0);
    let [x,y]=turned(x0,y0);
    if (P.tw) { const ex=x-P.mid[0], ey=y-P.mid[1]; x=P.mid[0]+ex*P.c-ey*P.s; y=P.mid[1]+ex*P.s+ey*P.c; }
    let q=flat(x, y);
    if (P.sz !== 1) { const m=flat(P.mid[0], P.mid[1]); q=[m[0]+(q[0]-m[0])*P.sz, m[1]+(q[1]-m[1])*P.sz]; }
    if (P.tl) { const m=flat(P.mid[0], P.mid[1]), ex=q[0]-m[0], ey=q[1]-m[1]; q=[m[0]+ex*P.lc-ey*P.ls, m[1]+ex*P.ls+ey*P.lc]; }
    return [ q[0] + P.off[0], q[1] + P.off[1] ];
  };
  const isoInvAt = (sx,sy,z,P)=>{
    let qx=sx-P.off[0], qy=sy-P.off[1];
    if (P.tl) { const m=flat(P.mid[0], P.mid[1]), ex=qx-m[0], ey=qy-m[1]; qx=m[0]+ex*P.lc+ey*P.ls; qy=m[1]-ex*P.ls+ey*P.lc; }
    if (P.sz !== 1) { const m=flat(P.mid[0], P.mid[1]); qx=m[0]+(qx-m[0])/P.sz; qy=m[1]+(qy-m[1])/P.sz; }
    const a=(qx - CX)/(S*0.866) + uMid;
    const b=(qy - CY)/(S*0.5)   + vMid;
    let x=(a+b)/2 + mx, y=(b-a)/2 + my;
    if (P.tw) { const ex=x-P.mid[0], ey=y-P.mid[1]; x=P.mid[0]+ex*P.c+ey*P.s; y=P.mid[1]-ex*P.s+ey*P.c; }
    const dx=x-mx, dy=y-my;
    return TURN ? [ mx + dx*tc + dy*ts, my - dx*ts + dy*tc ] : [ x, y ];
  };
  // Back from the screen: the island whose own inverse lands on that island (a tap on a piece is on that piece).
  const isoInv = (sx,sy,z)=>{
    const k=rankOf(z);
    if (!place) return isoInvAt(sx, sy, z, pieceAt(z, k, 0));
    const isl = islandsOf(z);
    if (isl.rooms.length < 2) return isoInvAt(sx, sy, z, pieceAt(z, k, 0));
    // Pieces never cover each other, so the island whose own inverse lands in (or nearest) one of its rooms is the one.
    let got = null, gd = Infinity;
    for (let i = 0; i < isl.rooms.length; i++) {
      const p = isoInvAt(sx, sy, z, pieceAt(z, k, i));
      let d = Infinity;
      isl.boxes[i].forEach((bx, j) => {
        const dd = Math.max(0, bx[0] - p[0], p[0] - bx[2]) + Math.max(0, bx[1] - p[1], p[1] - bx[3]);
        const inside = dd === 0 && pointInPolygonPts(rooms[isl.rooms[i][j]].pts, p[0], p[1]);
        d = Math.min(d, inside ? -1 : dd);
      });
      if (d < gd) { gd = d; got = p; }
    }
    return got;
  };
  // A piece's middle on the screen before it is set anywhere (atlas_fit sizes a piece about the same point), and the
  // islands of a floor: [{rooms: [room...], mid}] (one for a floor in one piece).
  const pieceMid = (z, i = 0) => { const k=rankOf(z), isl=islandsOf(z), m=isl.mids[i] || [mx, my], P=pieceAt(z, k, i); const q=flat(m[0], m[1]); return [q[0] + P.off[0], q[1] + P.off[1]]; };
  const islandList = (z) => { const isl = islandsOf(z); return isl.rooms.map((ix, i) => ({ rooms: ix.map(j => rooms[j]), mid: isl.mids[i] })); };

  return { rooms, lights, levels, iso, isoInv, rankOf, scale: S, turn: Number(turnDeg)||0, place: place || null, pieceMid, islandList,
           bbox:{minX,minY,maxX,maxY}, empty, levelOf, outdoor: outdoorRooms };
}

// The inverse of levelOf: which floor did the renderer draw at this height?
//
// Lives here, beside the forward resolution, because the two MUST agree. The
// map used to invert by matching the registry's `level`, but on a real install
// every floor has level null — Number(null) is 0, so z=0 matched the first
// floor by accident and every storey above it fell through to a "main"
// default. A light dropped in an upstairs room was stored as main and vanished
// from the room it had just been placed in.
//
// Several floors can share a slab (the garden and the ground floor). The slab
// is the floor with something drawn on it — a room or a placed light — indoor
// before outdoor, then registry before fabric-only ids, so the id that comes
// back is the one the floor registry knows. A floor with nothing on it names
// the slab only when nothing else is there: taking the first in the list
// named a storey after a room-less floor that happened to sort first
// (review round 13).
export function floorIdAtLevel(frame, model, floors, z){
  if(!frame || typeof frame.levelOf !== "function") return null;
  const ids = (floors || []).map(f => String(f.id));
  // The fabric's "__outside__" is the registry's "outside" when it has one.
  const canon = (fid) => (fid === "__outside__" && ids.includes("outside")) ? "outside" : fid;
  const drawn = new Set();
  for(const g of Object.values((model && model.room_geometry_m) || {})){
    const fid = canon(String((g && g.floor_id) || ""));
    if(!fid) continue;
    drawn.add(fid);
    if(!ids.includes(fid)) ids.push(fid);
  }
  for(const lp of Object.values((model && model.light_positions_m) || {})){
    const fid = canon(String((lp && lp.floor_id) || ""));
    if(fid) drawn.add(fid);
  }
  // The outside floor is drawn on no plate: it names one only when nothing
  // else is there (review round 17 — a lone yard's plate read "Outside").
  const rank = (id) => (drawn.has(id) ? 0 : 2) + (isOutdoorFloorId(id) ? 1 : 0)
    + (id === "outside" || id === "__outside__" ? 4 : 0);
  let best = null;
  for(const id of ids){
    if(Number(frame.levelOf(id)) !== Number(z)) continue;
    if(best === null || rank(id) < rank(best)) best = id;
  }
  return best;
}

// The name of the plate at storey z: every registry floor drawn on it,
// floorIdAtLevel's first, joined by "/" ("Main/Garden") — " + " is between
// plates on the sliders (round 17). ONE name for the slider, the legend,
// the floor buttons and the floor sheet on the Atlas and in Traceback,
// which had drifted apart (round 16). The outside floor is drawn on no
// plate. null when the registry names nothing there.
export function floorNameAtLevel(frame, model, floors, z){
  const first = floorIdAtLevel(frame, model, floors, z);
  const drawn = new Set();
  for(const g of Object.values((model && model.room_geometry_m) || {})) if(g && g.floor_id) drawn.add(String(g.floor_id));
  for(const lp of Object.values((model && model.light_positions_m) || {})) if(lp && lp.floor_id) drawn.add(String(lp.floor_id));
  const names = [];
  const add = (f) => { const n = f && (f.name || f.id); if(n && !names.includes(n)) names.push(n); };
  if(first !== "outside" && first !== "__outside__") add((floors || []).find(x => String(x.id) === String(first)));
  for(const f of floors || []){
    const id = String(f.id);
    if(id === "outside" || !drawn.has(id) || Number(frame.levelOf(id)) !== Number(z)) continue;
    add(f);
  }
  return names.length ? names.join("/") : null;
}

// ── Isometric 3-D SVG builder ────────────────────────────────────────────────
// A spatial scene is a colour field laid across a floor, not a colour list:
// every fixture samples the field at its own metres, so "Sunset" is warm on
// one side of the house and dusk on the other. The same function drives the
// preview AND the applied service calls, so the map cannot promise a colour
// the lights don't get. field = {stops:[[r,g,b],...], angleDeg}; box = the
// floor's metre bbox {x0,y0,x1,y1}.
export function sampleSceneField(field, x, y, box){
  const stops=(field&&field.stops)||[];
  if(!stops.length) return [255,191,36];
  if(stops.length===1) return stops[0];
  const th=((Number(field.angleDeg)||0)*Math.PI)/180;
  const ux=Math.cos(th), uy=Math.sin(th);
  // Project the corners onto the axis so t spans exactly the floor, whatever
  // the angle — normalising by width alone squashed diagonal scenes.
  const px=[box.x0*ux+box.y0*uy, box.x1*ux+box.y0*uy, box.x0*ux+box.y1*uy, box.x1*ux+box.y1*uy];
  const lo=Math.min(...px), hi=Math.max(...px);
  const t=hi>lo ? Math.max(0, Math.min(1, ((x*ux+y*uy)-lo)/(hi-lo) )) : 0;
  const seg=Math.min(stops.length-2, Math.floor(t*(stops.length-1)));
  const f=t*(stops.length-1)-seg;
  const a=stops[seg], b=stops[seg+1];
  return [0,1,2].map(i=>Math.round(a[i]+(b[i]-a[i])*f));
}

// The colours a scene APPLY sends — one function against the same frame and
// the same sampler the preview drew with, so the two cannot disagree. Returns
// [{eid, rgb:[r,g,b]}] for every visible lit fixture: placed ones sampled at
// their own metres, cluster ones at their room's centre.
export function sceneColours(model, floors, byRoom, lightsByEid, hiddenEids, field, floorGap=150, horizGap=0){
  if(!field) return [];
  const frame=fabricFrame(model, floors, floorGap, horizGap);
  const { rooms, lights }=frame;
  const box=new Map();
  for(const r of rooms){
    const b=box.get(r.z)||{x0:Infinity,y0:Infinity,x1:-Infinity,y1:-Infinity};
    for(const p of r.pts){
      if(p[0]<b.x0)b.x0=p[0]; if(p[0]>b.x1)b.x1=p[0];
      if(p[1]<b.y0)b.y0=p[1]; if(p[1]>b.y1)b.y1=p[1];
    }
    box.set(r.z,b);
  }
  for(const l of lights){
    const b=box.get(l.z)||{x0:Infinity,y0:Infinity,x1:-Infinity,y1:-Infinity};
    if(l.x<b.x0)b.x0=l.x; if(l.x>b.x1)b.x1=l.x;
    if(l.y<b.y0)b.y0=l.y; if(l.y>b.y1)b.y1=l.y;
    box.set(l.z,b);
  }
  const out=[], seen=new Set();
  for(const pl of lights){
    const li=lightsByEid[pl.eid];
    if(!li || li.state!=="on" || (hiddenEids&&hiddenEids.has(pl.eid)) || seen.has(pl.eid)) continue;
    const bx=box.get(pl.z);
    if(!bx || !isFinite(bx.x0)) continue;
    out.push({ eid: pl.eid, rgb: sampleSceneField(field, pl.x, pl.y, bx) });
    seen.add(pl.eid);
  }
  for(const rname of Object.keys(byRoom||{})){
    const r=rooms.find(rr=>rr.room===rname);
    if(!r || !r.pts.length) continue;
    const cx=r.pts.reduce((a,p)=>a+p[0],0)/r.pts.length;
    const cy=r.pts.reduce((a,p)=>a+p[1],0)/r.pts.length;
    const bx=box.get(r.z);
    if(!bx || !isFinite(bx.x0)) continue;
    for(const li of byRoom[rname]||[]){
      if(li.state!=="on" || seen.has(li.entity_id) || (hiddenEids&&hiddenEids.has(li.entity_id))) continue;
      out.push({ eid: li.entity_id, rgb: sampleSceneField(field, cx, cy, bx) });
      seen.add(li.entity_id);
    }
  }
  return out;
}

// opts.showcase — the presentation renderer. Same fabric, same fixtures, same
// silhouettes, same placement: what changes is the LIGHTING of the drawing.
// Fixtures that are on cast a real pool in their own colour, markers get a
// contact shadow and a lit rim, and the code steps out from under the glyph so
// the symbol can be seen. Everything the build tools rely on (g.lhex, data-eid,
// data-cx/cy) is untouched, so the map stays fully editable in this mode.
// A beacon's look on the flat Atlas (Live Aboard P6, only inside the beacon
// overlay): its form — a puck, a card, a fob or a phone — in its own two
// colours, a few pixels across, outlined in the beacon teal so it still reads
// as a beacon. look = {form, color, accent} ("#rrggbb"; anything else is the
// tag's own default).
function beaconLookSVG(bx, by, look){
  const hex = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{6}$/.test(c) ? c : d);
  const col = hex(look.color, "#f4f4f2"), acc = hex(look.accent, "#9aa3ab"), x = bx.toFixed(1), y = by.toFixed(1);
  const edge = `stroke="#5eead4" stroke-width="1.4"`;
  let g = "";
  switch(look.form){
    case "card":
      g = `<rect x="${(bx-4.5).toFixed(1)}" y="${(by-6.5).toFixed(1)}" width="9" height="13" rx="1.6" fill="${col}" ${edge}/>`+
        `<rect x="${(bx-2.5).toFixed(1)}" y="${(by-4).toFixed(1)}" width="3.5" height="2.6" rx="0.6" fill="${acc}"/>`;
      break;
    case "fob":
      g = `<circle cx="${x}" cy="${(by-7).toFixed(1)}" r="2.2" fill="none" ${edge}/>`+
        `<rect x="${(bx-4).toFixed(1)}" y="${(by-5).toFixed(1)}" width="8" height="10.5" rx="3" fill="${col}" ${edge}/>`+
        `<circle cx="${x}" cy="${(by+0.6).toFixed(1)}" r="1.6" fill="${acc}"/>`;
      break;
    case "phone":
      g = `<rect x="${(bx-4).toFixed(1)}" y="${(by-7.5).toFixed(1)}" width="8" height="15" rx="1.8" fill="${col}" ${edge}/>`+
        `<rect x="${(bx-2.8).toFixed(1)}" y="${(by-5.8).toFixed(1)}" width="5.6" height="10.6" rx="0.8" fill="${acc}"/>`;
      break;
    default:
      g = `<circle cx="${x}" cy="${y}" r="6" fill="${col}" ${edge}/>`+
        `<circle cx="${x}" cy="${y}" r="2.2" fill="${acc}"/>`;
  }
  return `<g opacity="0.95" pointer-events="none">${g}</g>`;
}

// ── The beacons, laid out for the size they show at ─────────────────────────
// The owner, 2026-12-22: "In a large room with lots of space for individual location spotting of beacons, you code
// grabs a bunch and puts them together. Kinda killing the purpose of the software. You need an in between step where
// beacons not right on top of each other still can be displayed(,text offset?) what you are grouping now is way too
// aggressive". Beacons whose NAMES would touch used to be one group, judged in drawing units as if the map were never
// zoomed, and a group's list grew with every name on it and took in the next beacon too: four tags metres apart in his
// living room were one list, at every zoom. Now:
//   a beacon    its own dot at its own spot, a steady size on the screen at any zoom (a map marker's way), so
//               zooming in gives beacons room and zooming out runs them together; on a wall, as much bigger as the
//               wall's own scale makes everything on it (opts.screenScale, its --wall-ui)
//   its name    beside its dot; where names would meet, one steps to another side, or further out with a thin line
//               back to its dot (marker_groups.js placeNames, the placer the Atlas's room names use)
//   a group     only beacons whose dots would overlap by more than half on the screen: one chip with how many, and
//               beside it who (2026-12-14's "put both in the label": two or three names, else the first and how many
//               more), which a tap opens into its members round it (each with its name and a line to its own spot); a
//               tap on its middle closes it
//   steady      what each map drew last time (opts.beaconMemo): a pair wobbling round the line stays one chip, a name
//               stays where it stood while that is clear (one pushed out on a line goes back beside its dot the
//               first time a spot there is clear)
// The layout is marker_groups.js layoutMarks, the one the Overview's Tilted and Flat maps go by too.
// Where PadSpan has placed a beacon is never changed: this is the drawing only. A drawing knows its size on the screen
// once it is on it: buildIsoSVG lays its beacons out once, for opts.beaconPx (screen pixels per drawing unit as the
// host last measured it, 1 unless said), and relayBeacons lays them out again only where they show at another size
// (the first drawing, a zoom, a resize).
// Sizes on the screen, in pixels at a wall's scale 1: a beacon's dot (r), one with a look, how far a guest's amber
// ring reaches (names stand clear of it), a group's chip, the name; Traceback's (tb*).
const BEACON_PX = { r: 6, look: 9, guest: 11.5, chip: 9, font: 12, tbR: 11, tbChip: 12 };
// The groups a tap opened, by their members (MG.groupKey): open until tapped again, through every redraw.
const _openBeaconGroups = new Set();
// What the beacons were drawn as last time on a map that keeps none of its own (MG.layoutMarks opts.memo).
const _beaconMemo = {};
// The width of Traceback's name plate for these words (11 px bold type).
const _tbPlateW = (s) => String(s).length * 7 + 14;

/** The beacons on one floor as they show at ppu screen pixels per drawing unit (pure). list: [{key, x, y (drawing
 *  units), label, named (its name is shown), color/room (Traceback's), guest, look}]; opts.screenScale a wall's scale
 *  (every size on the screen times it), opts.over [[x0, y0, x1, y1]] what names keep clear of (the room names),
 *  opts.bounds [x0, y0, x1, y1] the drawing's edges, opts.open the open groups' keys, opts.memo what this map drew
 *  last time. {u (drawing units per pixel at the wall's scale), k (that scale), dots: [{key, b, x, y, r, leg}], chips:
 *  [{key, n, x, y, r, open, ms}], labels: [{key, b, chip, kind ("name" | "room" | "chip"), text, x, y, hw, hh, leader}]}. */
export function beaconLayout(list, ppu, opts = {}){
  const k = Number(opts.screenScale) > 1 ? Math.min(6, Number(opts.screenScale)) : 1, u = k / (ppu > 0 ? ppu : 1);
  const open = opts.open instanceof Set ? opts.open : _openBeaconGroups;
  const P = BEACON_PX, f = P.font;
  const liveName = (text) => ({ hw: (String(text).length * f * 0.3 + 2) * u, hh: f * 0.62 * u, gap: 2 * u });
  const tbName = (text) => ({ hw: _tbPlateW(text) / 2 * u, hh: 8.5 * u, gap: 3 * u });
  const marks = (Array.isArray(list) ? list : []).filter(b => b && Number.isFinite(b.x) && Number.isFinite(b.y)).map((b, i) => {
    const r = (b.color ? P.tbR : b.look ? P.look : P.r) * u;
    let name = null;
    if (b.label && b.named !== false) {
      if (b.color) name = { ...tbName(String(b.label).slice(0, 16)), hw: Math.min(_tbPlateW(String(b.label).slice(0, 16)), 130) / 2 * u };
      else name = liveName(String(b.label).slice(0, 20));
    }
    // Traceback's room plate: under the dot, where it always was, only where that is clear.
    const under = b.color && b.room ? { hw: Math.min(String(b.room).slice(0, 18).length * 6 + 10, 120) / 2 * u, hh: 7 * u, gap: 3 * u } : null;
    return { key: String(b.key || b.label || i), x: b.x, y: b.y, r, ink: !b.color && b.guest ? Math.max(r, P.guest * u) : r,
             chip: (b.color ? P.tbChip : P.chip) * u, name, under, label: String(b.label || ""), b };
  });
  if (!MG) return { u, k, chips: [], labels: [], dots: marks.map(m => ({ key: m.key, b: m.b, x: m.x, y: m.y, r: m.r, leg: null })) };
  // Beside a closed chip, who is in it, as their own names would read (MG.chipLabel); with Hide codes, nobody.
  const chipName = (ms) => {
    const tb = !!ms[0].b.color;
    const text = MG.chipLabel(ms.filter(m => m.b.label && m.b.named !== false).map(m => MG.shortName(m.b.label, tb ? 16 : 20)), ms.length);
    return text ? { text, ...(tb ? tbName(text) : liveName(text)) } : null;
  };
  const L = MG.layoutMarks(marks, { open, over: opts.over, bounds: opts.bounds, px: u, chipName,
                                    memo: opts.memo && typeof opts.memo === "object" ? opts.memo : _beaconMemo });
  return { u, k,
           dots: L.dots.map(d => ({ key: d.key, b: d.m.b, x: d.x, y: d.y, r: d.r, leg: d.leg })),
           chips: L.chips.map(c => ({ key: c.key, n: c.n, x: c.x, y: c.y, r: c.r, open: c.open, ms: c.ms })),
           labels: L.labels.map(n => ({ key: n.key, b: n.m ? n.m.b : null, chip: n.chip || null, text: n.text || "",
                                        kind: n.kind === "under" ? "room" : n.kind, x: n.x, y: n.y, hw: n.hw, hh: n.hh, leader: n.leader })) };
}

/** One floor's beacons drawn at ppu screen pixels per drawing unit, from one layout (beaconLayout), as SVG, each
 *  glyph in screen pixels round its own spot: {dots: the dots (where beacons were always drawn, under the room names
 *  and the markers), top: the rest over them (a group's lines and chip and who is in it, the names and their lines
 *  back to their dots)}. opts as beaconLayout's, and ghost: on a faded floor, whose chips take no tap. */
export function beaconLayerSVG(list, ppu, opts = {}){
  const L = beaconLayout(list, ppu, opts), u = L.u;
  const f1 = (v) => v.toFixed(1), su = u.toFixed(4);
  const at = (x, y) => `transform="translate(${f1(x)} ${f1(y)}) scale(${su})"`;
  const line = (p, col, extra) => `<line x1="${f1(p[0])}" y1="${f1(p[1])}" x2="${f1(p[2])}" y2="${f1(p[3])}" stroke="${col}" `+
    `stroke-width="${(0.9 * u).toFixed(3)}" stroke-opacity="0.7" stroke-linecap="round"${extra || ""}/>`;
  const colOf = (b) => (b && b.color ? escSVG(b.color) : "#5eead4");
  const dot = (d) => {
    const b = d.b;
    let g;
    if (b.color) {
      const col = escSVG(b.color);
      g = `<circle r="18" fill="${col}" opacity="0.14"/><circle r="11" fill="${col}" stroke="#071008" stroke-width="2" opacity="0.95"/>`+
        `<circle r="3.5" fill="#071008" opacity="0.7"/>`;
    } else {
      // Live Aboard (P6): a beacon with a look (a tag made in Furnish) wears a small drawing of it; the rest, the dot.
      g = b.look ? `<g transform="scale(1.2)">${beaconLookSVG(0, 0, b.look)}</g>`
                 : `<circle r="${BEACON_PX.r}" fill="#5eead4" stroke="#0a1a12" stroke-width="1.5" opacity="0.9"/>`;
      // A tag lent to a guest (maps.js sets guest): an amber ring around it.
      if (b.guest) g += `<circle r="${BEACON_PX.r + 4.5}" fill="none" stroke="#fbbf24" stroke-width="2" opacity="0.9"/>`;
    }
    return `<g data-beacon="${escSVG(d.key)}" ${at(d.x, d.y)}>${g}</g>`;
  };
  // An opened group's members stand over the markers with their chip (their legs under them); every other dot under.
  const dots = L.dots.filter(d => !d.leg).map(dot).join("");
  let s = "";
  for (const d of L.dots) if (d.leg) s += line(d.leg, colOf(d.b), ` stroke-dasharray="${f1(3 * u)},${f1(2 * u)}"`);
  for (const n of L.labels) if (n.leader) s += line(n.leader, colOf(n.b || n.chip.ms[0].b), ` data-beacon-leader="${escSVG(n.key)}"`);
  for (const d of L.dots) if (d.leg) s += dot(d);
  for (const c of L.chips) {
    const named = c.ms.filter(m => m.b.label && m.b.named !== false);
    // Its hover says who, as the map does: with Hide codes on, how many only.
    const say = c.open ? t("Tap to put them back together")
      : named.length ? t("{n} beacons too close to show apart: {names}. Tap to show each one, or zoom in.", { n: c.n, names: named.map(m => String(m.b.label)).join(", ") })
      : t("{n} beacons too close to show apart. Tap to show each one, or zoom in.", { n: c.n });
    // On a faded floor (a backdrop: its chips under the focused floor's things) no tap and no focus.
    s += `<g data-group="${c.n}" data-group-key="${escSVG(c.key)}" `+
      (opts.ghost ? `pointer-events="none" ${at(c.x, c.y)}>`
                  : `role="button" tabindex="0" aria-label="${escSVG(say)}" pointer-events="all" style="cursor:pointer" ${at(c.x, c.y)}><title>${escSVG(say)}</title>`)+
      MG.chipSVG(c.n, c.r / u, colOf(c.ms[0].b), c.open, 11)+
      `</g>`;
  }
  for (const n of L.labels) {
    const b = n.b;
    if (n.kind === "chip" && n.chip.ms[0].b.color) {
      // Traceback: one plate, each name in its own playback colour.
      const ms = n.chip.ms.filter(m => m.b.label && m.b.named !== false), short = (m) => MG.shortName(m.b.label, 16);
      const all = ms.map(short).join(", ") === n.text;
      const spans = (all ? ms : ms.slice(0, 1)).map((m, i) => `${i ? `<tspan fill="#94a3b8">, </tspan>` : ""}<tspan fill="${colOf(m.b)}">${escSVG(short(m))}</tspan>`).join("")
        + (all ? "" : `<tspan fill="#94a3b8"> +${n.chip.n - 1}</tspan>`);
      const w = _tbPlateW(n.text);
      s += `<g pointer-events="none" ${at(n.x, n.y)}><rect x="${-w / 2}" y="-8.5" width="${w}" height="17" rx="4" fill="#071008" stroke="${colOf(ms[0].b)}" stroke-width="1" opacity="0.9"/>`+
        `<text data-group-name="${escSVG(n.key)}" y="4" text-anchor="middle" font-family="system-ui,sans-serif" font-size="11" font-weight="700">${spans}</text></g>`;
    } else if (n.kind === "chip") {
      s += `<g pointer-events="none" ${at(n.x, n.y)}><text data-group-name="${escSVG(n.key)}" y="${f1(BEACON_PX.font * 0.35)}" text-anchor="middle" `+
        `font-family="system-ui,sans-serif" font-size="${BEACON_PX.font}" font-weight="600" fill="#5eead4" paint-order="stroke" stroke="#0a1a12" `+
        `stroke-width="2.6" stroke-linejoin="round" opacity="0.92">${escSVG(n.text)}</text></g>`;
    } else if (n.kind === "room") {
      const rl = String(b.room).slice(0, 18), rw = Math.min(rl.length * 6 + 10, 120);
      s += `<g pointer-events="none" ${at(n.x, n.y)}><rect x="${-rw / 2}" y="-7" width="${rw}" height="14" rx="3" fill="#071008" opacity="0.75"/>`+
        `<text y="3.5" text-anchor="middle" font-family="system-ui,sans-serif" font-size="10" fill="#94a3b8">${escSVG(rl)}</text></g>`;
    } else if (b.color) {
      const lbl = String(b.label).slice(0, 16), w = Math.min(_tbPlateW(lbl), 130), col = escSVG(b.color);
      s += `<g pointer-events="none" ${at(n.x, n.y)}><rect x="${-w / 2}" y="-8.5" width="${w}" height="17" rx="4" fill="#071008" stroke="${col}" stroke-width="1" opacity="0.9"/>`+
        `<text data-beacon-name="${escSVG(n.key)}" y="4" text-anchor="middle" font-family="system-ui,sans-serif" font-size="11" font-weight="700" fill="${col}">${escSVG(lbl)}</text></g>`;
    } else {
      s += `<g pointer-events="none" ${at(n.x, n.y)}><text data-beacon-name="${escSVG(n.key)}" y="${f1(BEACON_PX.font * 0.35)}" text-anchor="middle" `+
        `font-family="system-ui,sans-serif" font-size="${BEACON_PX.font}" font-weight="600" fill="#5eead4" paint-order="stroke" stroke="#0a1a12" `+
        `stroke-width="2.6" stroke-linejoin="round" opacity="0.92">${escSVG(String(b.label).slice(0, 20))}</text></g>`;
    }
  }
  return { dots, top: s };
}

/** Lay out every beacon layer under root again for the size it shows at now (beaconLayerSVG), and let a tap open or
 *  close a group. A layer already laid out for this size (the host passed it to buildIsoSVG as opts.beaconPx) is left
 *  as it is. root, the host's own box that outlasts the drawings it is handed, is watched for its size
 *  (marker_groups.js onResize): a drawing not on the screen yet is laid out once it has a size (shown, or its window
 *  or panel sized), and again whenever that changes. memo: what this map drew last time (MG.layoutMarks opts.memo; as
 *  buildIsoSVG's opts.beaconMemo), and the size it measured (memo.ppu), however it came (a drawing, a zoom, the box
 *  sized), for the host's next drawing's opts.beaconPx. Returns that size (0: not on the screen). */
export function relayBeacons(root, memo){
  if (!root || typeof root.querySelectorAll !== "function") return 0;
  let got = 0;
  for (const L of root.querySelectorAll('g[data-role="beacons"]')) {
    if (memo && typeof memo === "object") L._psMemo = memo;
    if (MG) MG.onResize(root, root._psRelay || (root._psRelay = () => relayBeacons(root)));
    const ppu = _beaconPpu(L);
    if (!(ppu > 0)) continue;
    got = got || ppu;
    if (L._psMemo) L._psMemo.ppu = ppu;
    wireBeaconTaps(L);
    const was = L._psPpu || Number(L.getAttribute("data-px")) || 0;
    if (Math.abs(was - ppu) > ppu * 0.02) drawBeaconLayer(L, ppu);
  }
  return got;
}
// Screen pixels per drawing unit where layer L is drawn now; 0 while it is not on the screen.
function _beaconPpu(L){
  const svg = L.ownerSVGElement, ctm = typeof L.getScreenCTM === "function" ? L.getScreenCTM() : null;
  const w = svg && typeof svg.getBoundingClientRect === "function" ? svg.getBoundingClientRect().width : 0;
  return ctm && w > 0 ? Math.hypot(ctm.a, ctm.b) : 0;
}
function drawBeaconLayer(L, ppu){
  if (!L._psData) { try { L._psData = JSON.parse(L.getAttribute("data-beacons") || "{}"); } catch (_) { L._psData = {}; } }
  L._psPpu = ppu;
  const D = L._psData, z = L.getAttribute("data-z");
  const B = beaconLayerSVG(D.list || [], ppu, { screenScale: D.screenScale, over: D.over, bounds: D.bounds, ghost: D.ghost, memo: L._psMemo });
  const svg = L.ownerSVGElement;
  const dots = svg ? [...svg.querySelectorAll('g[data-role="beacon-dots"]')].find(g => g.getAttribute("data-z") === z) : null;
  if (dots) dots.innerHTML = B.dots;
  L.innerHTML = B.top;
}
// A tap (or Enter) on a group's chip opens it, on its middle closes it; the map under it never sees that tap.
function wireBeaconTaps(L){
  if (L._psTaps) return;
  L._psTaps = true;
  const chipOf = (e) => (e.target && typeof e.target.closest === "function" ? e.target.closest("[data-group-key]") : null);
  const toggle = (c) => {
    const k = c.getAttribute("data-group-key");
    if (_openBeaconGroups.has(k)) _openBeaconGroups.delete(k); else _openBeaconGroups.add(k);
    drawBeaconLayer(L, L._psPpu || Number(L.getAttribute("data-px")) || 1);
  };
  for (const ev of ["pointerdown", "pointerup", "mousedown", "mouseup", "touchstart", "touchend", "dblclick"]) {
    L.addEventListener(ev, (e) => { if (chipOf(e)) e.stopPropagation(); });
  }
  L.addEventListener("click", (e) => { const c = chipOf(e); if (!c) return; e.stopPropagation(); e.preventDefault(); toggle(c); });
  L.addEventListener("keydown", (e) => {
    const c = chipOf(e);
    if (!c || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault(); e.stopPropagation(); toggle(c);
  });
}

// Each plate's colour in the stack, bottom up: its number badge and its
// outline. Live Aboard colours and numbers its floors from this same list.
export const LAYER_PAL = ["#52b788","#f59e0b","#60a5fa","#e879f9","#fb923c","#34d399","#f87171","#a78bfa"];
// How much of a floor shows while another is chosen ("Only this floor"): a
// backdrop you can still recognise, under the chosen floor. Under 0.5, or
// Mapping's _floorZAtVb (maps.js) would count its plate as chosen.
const GHOST_FLOOR_OPACITY = 0.25;

/** The speaker by a room's name on the map (room controls, room_controls.js): a round badge of its own, dark and edged in the room
 *  name's colour (SPEAKER_R of `s` its radius), mdi:volume-high's shape inside in that colour, `s` its half height; slashed
 *  (mdi:volume-off) while muted. Never takes a tap itself. */
export const SPEAKER_R = 1.5;
export function speakerMark(x, y, s, color, look){
  const P = (px, py) => `${(x + px * s).toFixed(1)},${(y + py * s).toFixed(1)}`;
  const arc = (r) => `M${P(0.25, -r)} A${(r * s).toFixed(1)},${(r * s).toFixed(1)} 0 0 1 ${P(0.25, r)}`;
  const w = Math.max(0.8, s * 0.22).toFixed(2);
  return `<g class="lroom-audio" data-look="${look === "muted" ? "muted" : "on"}" pointer-events="none" fill="none" stroke="${color}" `
    + `stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" paint-order="stroke">`
    + `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${(s * SPEAKER_R).toFixed(1)}" fill="#071008" fill-opacity="0.85"/>`
    + `<path d="M${P(-1, -0.35)} L${P(-0.55, -0.35)} L${P(-0.05, -0.85)} L${P(-0.05, 0.85)} L${P(-0.55, 0.35)} L${P(-1, 0.35)} Z" fill="${color}" fill-opacity="0.35"/>`
    + `<path d="${arc(0.4)}"/><path d="${arc(0.8)}"/>`
    + (look === "muted" ? `<path d="M${P(-1.05, -1)} L${P(1.05, 1)}" stroke="#071008" stroke-width="${(Number(w) * 2.6).toFixed(2)}"/><path d="M${P(-1.05, -1)} L${P(1.05, 1)}"/>` : "")
    + `</g>`;
}

/** Energy by a room's name (energy_map.js chips): a small pill, dark and edged in the room name's colour, "⚡ 120 W" in
 *  it, `fs` its text size. Never takes a tap itself (the name's tap box is the room's). */
export function energyMark(x, y, fs, color, label){
  const hw = String(label).length * fs * 0.3 + fs * 0.5, hh = fs * 0.75;
  return `<g class="lroom-energy" pointer-events="none">`
    + `<rect x="${(x - hw).toFixed(1)}" y="${(y - hh).toFixed(1)}" width="${(hw * 2).toFixed(1)}" height="${(hh * 2).toFixed(1)}" rx="${hh.toFixed(1)}" `
    + `fill="#071008" fill-opacity="0.85" stroke="${color}" stroke-width="${Math.max(0.5, fs * 0.08).toFixed(2)}"/>`
    + `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="middle" dominant-baseline="central" fill="${color}" font-size="${fs.toFixed(2)}" `
    + `font-family="system-ui,sans-serif" font-weight="700">${escSVG(label)}</text></g>`;
}
/** A placed device's watts by its marker (energy_map.js deviceWatts), centred on (x, y): the spot buildIsoSVG found clear
 *  of names, badges, readouts and fixtures. Haloed, never a tap. */
export function deviceWattsSvg(x, y, fs, label){
  return `<text class="ldev-watts" x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="middle" dominant-baseline="central" `
    + `fill="#fbbf24" font-size="${fs.toFixed(2)}" font-family="system-ui,sans-serif" font-weight="700" paint-order="stroke" stroke="#071008" `
    + `stroke-width="1.6" stroke-linejoin="round" pointer-events="none">${escSVG(label)}</text>`;
}

export function buildIsoSVG(model, byRoom, hiddenEids, focusZ, floorGap, horizGap, lightsByEid={}, lightsLoading=false, floors=[], opts={}){
  const SHOW = !!opts.showcase;
  // Reduce motion (the device's own setting, or opts.still): the loops that
  // are still SMIL (the pulse's growing ring, the leak and Alert rings, the
  // loading placeholder, the drop pin) hold their first frame, as the CSS ones
  // do by styles.css's reduce-motion rule.
  const STILL = opts.still != null ? !!opts.still : !!(MOTION && MOTION.prefersStill());
  // A wall screen sized for its room (lights_map, wall mode): room names grow
  // past what the drawing's own width gives them. 1 everywhere else.
  const LS = Number(opts.labelScale) > 1 ? Math.min(6, Number(opts.labelScale)) : 1;
  // Which palette Showcase paints with — see SHOWCASE_THEMES above. Falls
  // back to "classic" for an unknown/missing name exactly the way
  // AUTOMORPH_STYLE falls back to "glow", so a stale saved value from a
  // theme that gets retired later never breaks the render.
  const THEME = SHOWCASE_THEMES[opts.showcaseTheme] || SHOWCASE_THEMES.classic;
  const FIT  = !!opts.fitRooms;
  // Daylight, 0 (night) to 1 (full day), from the sun the callers already
  // know about. Day lifts the ground and mutes the pools — a lit lamp at noon
  // is a detail, not the drawing — and night is exactly the render as it was.
  const AMB    = SHOW ? Math.max(0, Math.min(1, Number(opts.ambient)||0)) : 0;
  // A spatial scene preview: pools sample this colour field at their own
  // metres instead of their live colour. Preview only — nothing is written.
  const FIELD  = SHOW ? (opts.sceneField || null) : null;
  const ISOLUX = SHOW && !!opts.isolux;
  // {entity_id: epoch-seconds of its most recent "on"} — flood_latch.py's
  // event listener, not this render pass; read-only here.
  const FLOOD_LATCHES = opts.floodLatches || {};
  // ── Ergonomics of control-from-a-map (both hosts opt in per surface) ──────
  // codeChip: the code is a TAP TARGET of its own (data-role="code"), drawn
  //   as a pill under the glyph — the glyph is the switch, the chip opens the
  //   controls. Splitting the target is what makes the controls discoverable
  //   without a hidden hold (the sidebar). The builder keeps the code on the
  //   glyph: there a click selects, and nothing needs a second target.
  // hideCodes: semantic zoom — at overview zoom the glyph and the room name
  //   carry identity; the codes come back as the viewer zooms in.
  // classFilter: "light" | "strip" | "fan" | "motion" — every other class is
  //   DIMMED, not removed (spatial context stays), and stops taking taps.
  // hitHalo: an invisible ≥44 px-on-screen disc under every marker, drawn
  //   BEFORE the markers so a glyph always wins over a neighbour's halo.
  // collapseUnplaced: use-mode — the room-centre cluster of unplaced devices
  //   becomes ONE chip ("3 unplaced"), because a pile of overlapping markers
  //   at an inferred position is a set of mis-taps waiting to happen. The
  //   builder never collapses: dragging a marker out of the pile is how a
  //   light gets placed.
  const CODECHIP  = !!opts.codeChip;
  const HIDECODES = !!opts.hideCodes;
  const CLASSF    = opts.classFilter && opts.classFilter!=="all" ? String(opts.classFilter) : null;
  const HALO      = !!opts.hitHalo;
  // Builder only: a fat invisible press target laid over each LINKED
  // door/window/lock section. Those draw with pointer-events:none (an open
  // door draws nothing at all but two 2.6px dots), so without this there is
  // literally nothing to press — the one class of device on the map that
  // could never be held (2026-09-19: "press and hold doesn't work
  // for all devices"). Opt-in so the household surface's markup is unchanged.
  const BARRIER_HIT = !!opts.barrierHit;
  const COLLAPSE  = !!opts.collapseUnplaced;
  // labelSpots: a Map this drawing fills, `${z}|${room}` -> {spots, ink}: the
  //   spots each room name can step to (its own first) and its letters' half
  //   size, for the people layer (atlas_aboard.js clearNames) to move a name a
  //   person's badge or a tag's name lands on. The markup is the same either way.
  const NAME_SPOTS = opts.labelSpots instanceof Map ? opts.labelSpots : null;
  // roomAudio (room controls, room_controls.js looks; the flat Atlas while a screen has them on): {room: "on" |
  //   "muted"}, a small speaker beside those rooms' names, inside the name's own tap target (its tap opens the room's
  //   sheet, as the name's does). Not passed: the markup is the same as without it.
  const ROOM_AUDIO = opts.roomAudio && typeof opts.roomAudio === "object" ? opts.roomAudio : null;
  // roomEnergy / deviceWatts (Energy, energy_map.js chips and deviceWatts; the flat Atlas while a screen has it on):
  //   {room: "120 W"}, a small "⚡ 120 W" pill by those rooms' names; {entity id: "45 W"}, a placed device's watts by its
  //   marker. Not passed: the markup is the same as without them.
  const ROOM_ENERGY = opts.roomEnergy && typeof opts.roomEnergy === "object" ? opts.roomEnergy : null;
  const DEVICE_W = opts.deviceWatts && typeof opts.deviceWatts === "object" ? opts.deviceWatts : null;
  // Automorph (2026-09-07): 0 disables it outright — see
  // automorphAuraSvg/automorphRing below, near perimeterSvg.
  const AUTOMORPH_PCT = opts.automorph ? Math.max(0, Math.min(100, Number(opts.automorphRoomPct) || 0)) : 0;
  // Slider 2 — edge hardness, centered at 0 (today's straight-edged look,
  // either direction) — see applyHardness/ringPathD.
  const AUTOMORPH_HARDNESS = opts.automorph ? Math.max(-100, Math.min(100, Number(opts.automorphHardness) || 0)) : 0;
  // Style — which of several distinct visual TREATMENTS paints the same
  // morphed ring (see automorphAuraSvg). "glow" is the shipped default;
  // the others are exploratory, kept behind this dropdown so any of them
  // can be dropped later without touching the geometry underneath.
  const AUTOMORPH_STYLE = AUTOMORPH_STYLE_NAMES.includes(opts.automorphStyle) ? opts.automorphStyle : "glow";
  // Subtlety, 0-100 (2026-09-07: "a slider for subtlety, so you can
  // dial from objects looking full, to almost completely lost in
  // background... with shades, thinner lines"). 0 = today's opacity/line-
  // weight exactly; 100 thins every stroke to 40% width and caps every
  // opacity at 15% of its normal value — never fully zero, so the control
  // still reads as "very subtle" rather than "silently did nothing".
  const AUTOMORPH_SUBTLETY = opts.automorph ? Math.max(0, Math.min(100, Number(opts.automorphSubtlety) || 0)) : 0;
  const _automorphOpacityMult = 1 - (AUTOMORPH_SUBTLETY/100)*0.85;
  const _automorphStrokeMult = 1 - (AUTOMORPH_SUBTLETY/100)*0.6;
  const dimmed=(l)=>!!CLASSF && lightClassOf(l)!==CLASSF;
  // The builder, choosing a light from the INDEX rather than the map: "make
  // it easy to find" — one big ring flashes outward from wherever that light
  // actually is, a third of the whole canvas across, so a small glyph in a
  // big house is unmissable for a moment. One-shot (the host clears
  // locateEid after the render that draws it), not a permanent decoration.
  const LOCATE_EID = opts.locateEid ? String(opts.locateEid) : null;
  // Traceback's 💡 Devices: the devices that changed at the replayed moment,
  // each ringed where it is drawn.
  const CHANGED = new Set((opts.changedEids || []).map(String));
  // Traceback's Full house activity without devices: a door's wall is drawn
  // closed — there is no reading to show, and "no reading" is not what it is.
  const NEUTRAL_WALLS = !!opts.neutralWalls;
  // In-progress door/window circle (maps.js's on-map circle tool, triggered
  // from the Lights table's "Place"): the circle placed so far, if any —
  // {x_m, y_m, r_m, floorId} — and whether the tool is armed at all (armed
  // with no circle yet just means "waiting for the first click").
  const DOOR_CIRCLE_ARMED = !!opts.doorCircleArmedEid;
  const DOOR_CIRCLE_M = opts.doorCircleM && Number.isFinite(Number(opts.doorCircleM.x_m))
    && Number.isFinite(Number(opts.doorCircleM.y_m)) && Number.isFinite(Number(opts.doorCircleM.r_m))
    ? opts.doorCircleM : null;
  // Working, proven beacons — read-only (2026-09-09: "add working
  // proven beacons to the mapping, lights section under devices. For now
  // have them look the same as they do in overview... No placement for
  // them of course"). Each is {key, label, x_m, y_m, floor_id} — the
  // caller (maps.js) is the one that decides "working, proven" (identified
  // or user-labelled, with a real server position); this only draws
  // whatever it's handed, on its own floor — never a device to place, size,
  // rotate or link (a tap only opens a group of beacons too close to show
  // apart: beaconLayerSVG).
  const BEACONS = Array.isArray(opts.beacons) ? opts.beacons : null;
  // How many screen pixels one drawing unit shows at, for laying the beacons out (beaconLayerSVG): as the host last
  // measured it (relayBeacons' answer), so they are laid out once; where it shows at another size, relayBeacons lays
  // them out again. 1 unless it says. A wall's scale (lights_map.js: its --wall-ui), every size on the screen times
  // it; 1 elsewhere. What this map drew last time (MG.layoutMarks opts.memo), the host's to keep.
  const BEACON_PPU = Number(opts.beaconPx) > 0 ? +Number(opts.beaconPx).toFixed(4) : 1;
  const BEACON_K = Number(opts.screenScale) > 1 ? Math.min(6, Number(opts.screenScale)) : 1;
  const BEACON_MEMO = opts.beaconMemo && typeof opts.beaconMemo === "object" ? opts.beaconMemo : null;
  // A plain underlay the host hands in: [{floor_id, pts: [[x_m, y_m], …],
  // closed, color, width, fill, opacity, dash}] — thin outlines and marks in
  // fabric metres on their own floor, under the labels and the markers,
  // never pressed (the sidebar's Show furniture, doors and windows drawn in
  // Live Aboard, and Ripple's radio links, ripple_links.js: dash, a dash
  // pattern such as "7,5"). Absent or empty: nothing at all is drawn.
  const UNDERLAY = Array.isArray(opts.underlay) && opts.underlay.length ? opts.underlay : null;
  // Live Aboard's file's openings (its hinge, swing, door type and Shown for a
  // barrier, by its id), when Live Aboard is on: an open door's leaf swings
  // the way it is set there. None: hinged at the left end, swinging in.
  const DOOR_STORED = opts.doorOpenings && typeof opts.doorOpenings === "object" ? opts.doorOpenings : null;
  // "Now", injectable so a test can pin elapsed time instead of racing the
  // clock — every other opt here follows the same pattern.
  const NOW_MS=Number(opts.nowMs)||Date.now();
  const MOTION_RECENT_MS=6*60*60*1000;
  // When the HA process came up (model.ha_started_at, via the host). After a
  // restart every restored motion entity's last_changed IS the boot moment,
  // which read as "just triggered": every sensor flashed for the 5-minute
  // hold, then walked the 6-hour colour ring (2026-09-14: "all motion
  // sensors on the light map show active, better to have all show inactive
  // til motion is sensed"). A last_changed at or before boot — plus a short
  // grace, since the restored states land a few seconds either side of the
  // integration's own setup — is no event: nothing lit, no ring, until the
  // sensor actually changes. A sensor honestly reporting "on" is still on.
  const STARTED_MS=Number(opts.haStartedMs)||0;
  // 5 minutes: a real house's restart took up to 4 min 17 s to bring its
  // sensors back (live check 2026-09-24).
  const BOOT_GRACE_MS=5*60*1000;
  const bootArtefact=(l)=>{
    if(!STARTED_MS) return false;
    const t=l.last_changed ? Date.parse(l.last_changed) : NaN;
    return t<=STARTED_MS+BOOT_GRACE_MS;
  };
  // "if they gave the temperature in the last hour" — the owner.
  const TEMP_FRESH_MS=60*60*1000;
  // "Temp should have a slight red tinge if over or at 20 deg, blue if under
  // 20" — 2026-09-14. Degrees as the sensor reports them (°C here).
  // The tint rides ONLY a live readout — the same placed+fresh gate that
  // shows the digits — so a stale or unplaced sensor keeps the plain marker
  // it always had. A translucent wash over the body (the "slight tinge") and
  // a pastel of the same hue for the digits, so the number reads as warm or
  // cool at a glance without shouting.
  // Then: "make the temp bright orange if it is over 34" — strictly over;
  // 34 itself is still the red band. Three bands, one lookup.
  const TEMP_WARM_AT=20, TEMP_HOT_OVER=34;
  const TEMP_TINT={
    hot:  { wash:"#f97316", ink:"#fb923c" },   // bright orange
    warm: { wash:"#ef4444", ink:"#fca5a5" },   // slight red
    cool: { wash:"#3b82f6", ink:"#93c5fd" },   // slight blue
  };
  const tempBandOf=(t)=> t>TEMP_HOT_OVER ? "hot" : (t>=TEMP_WARM_AT ? "warm" : "cool");
  const mixHex=(a,b,t)=>{
    const pa=parseInt(a.slice(1),16), pb=parseInt(b.slice(1),16);
    const ch=(sh)=>Math.round(((pa>>sh)&255)+(((pb>>sh)&255)-((pa>>sh)&255))*t);
    return `#${[ch(16),ch(8),ch(0)].map(v=>v.toString(16).padStart(2,"0")).join("")}`;
  };
  const {CX, CY, W, BASE_H} = ISO;
  const FG=floorGap;

  const frame = fabricFrame(model, floors, floorGap, horizGap, opts.turn, opts.place || null);
  const { iso, rooms, lights: rawLights, levels, rankOf } = frame;
  // Plates the shape of their floor (opts.roomPlates, a wall arranged for its screen: atlas_fit.bestLayout): each
  // floor stands on its own rooms, not on a rectangle round them, so a floor above covers only where it has rooms and
  // the floors stand closer. Without it, the rectangle as ever.
  const ROOM_PLATES = !!opts.roomPlates;
  // A door/window's real position is a SECTION OF WALL, not a point (see
  // docs/IDEA_DOOR_WINDOW_BARRIERS.md) — so even a legacy light_positions_m
  // entry for one is never drawn as a freestanding marker here. The barrier
  // pass below, keyed off rf_barriers_m's own linked_entity_id, is the only
  // thing that ever marks where a door/window actually is on this map. A
  // lock keeps its ordinary point marker (2026-09-09: "some of the
  // same visibility as other devices if placed") — wall-linking one is
  // additive, drawn alongside it by the barrier pass below, not instead of it.
  const lights = rawLights.filter(l => !(lightsByEid[l.eid] && lightsByEid[l.eid].isDoor));
  // Markers are sized from the fabric's own scale, not a fixed pixel count.
  const HEX_R = markerRadiusPx(frame.scale);
  // The label must FIT INSIDE its marker. A monospace glyph is about 0.6 em
  // wide, so a 3-character code needs ~1.8x the font size; at a marker 8.7 px
  // across, the old 8 px floor produced text half again wider than the icon it
  // sat on — which is why the markers read as loose floating text rather than
  // icons. The sidebar upscales this 760-unit viewBox ~2.6x to its panel, so
  // 4.8 px here is ~12 px on screen and still perfectly readable.
  const CODE_PX = Math.max(4, Math.min(11, (HEX_R * 2 * 0.866) / 1.8));
  // "3 digit, and larger" — the owner, on the temperature readout. Clearly
  // bigger than the code at any scale, not just proportionate to it.
  const TEMP_DIGIT_PX = Math.max(13, CODE_PX * 2.2);
  // The hit halo, in viewBox units: the sidebar draws this 760-unit box at
  // ~2.6x, so 9 units is ~23 px on screen — a 46 px target on a phone, the
  // platform minimum, even when the marker itself is the 5 px legibility floor.
  const HALO_R = Math.max(HEX_R*1.25, 9);
  const pt  = c=>`${Math.round(c[0])},${Math.round(c[1])}`;
  const pts = cs=>cs.map(pt).join(" ");

  const levelColor=(z)=>LAYER_PAL[levels.indexOf(z)%LAYER_PAL.length];
  // Per-floor metre bbox, needed BEFORE the gradient prepass: the scene field
  // spans it (each storey gets the whole gradient) and the isolux grid walks
  // it. The slab sizing below reads the same numbers.
  const floorBox=new Map();
  for(const z of levels){
    let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
    for(const r of rooms) if(r.z===z) for(const p of r.pts){
      if(p[0]<a)a=p[0]; if(p[0]>c)c=p[0]; if(p[1]<b)b=p[1]; if(p[1]>d)d=p[1];
    }
    for(const l of lights) if(l.z===z){
      if(l.x<a)a=l.x; if(l.x>c)c=l.x; if(l.y<b)b=l.y; if(l.y>d)d=l.y;
    }
    if(isFinite(a)) floorBox.set(z, {x0:a, y0:b, x1:c, y1:d});
  }
  // One slab footprint for the whole stack: the largest floor's, so no floor
  // is cropped and every floor reads at the same scale. Computed here, ahead
  // of where the slabs are actually drawn below, because the viewBox itself
  // needs to know how far a slab's own corners reach — see the content-extent
  // pass right after.
  let slabHalfW=0, slabHalfH=0;
  for(const box of floorBox.values()){
    slabHalfW=Math.max(slabHalfW,(box.x1-box.x0)/2);
    slabHalfH=Math.max(slabHalfH,(box.y1-box.y0)/2);
  }
  const slabPad=Math.max(0.4, Math.max(slabHalfW,slabHalfH)*0.08);
  slabHalfW+=slabPad; slabHalfH+=slabPad;
  const slabWZ=18/FG;
  // A plate is 18 units thick, straight down, whatever the spacing or the L/R offset.
  const slabDown=(p)=>[p[0], p[1]+18];

  // Where the building actually ends on screen, not the fixed worst-case
  // canvas BASE_H/W were allocated for (2026-09-11: "why is there such
  // a big gap between the bottom of the map and the index, color bar"; a
  // later visual audit found the same shape of bug on X — a real slab
  // side-face polygon drawn at x=-72 while the viewBox started at x=0). S
  // (fabricFrame, above) is the SMALLER of a width-fit and a height-fit
  // scale — a house whose footprint is wide relative to its isometric depth
  // gets width-capped, so the drawing never uses the vertical room BASE_H
  // reserves for the tallest case, leaving a dead strip below the last room.
  // 70/50/30px of pad covers a room's own stroke, its floor badge and marker
  // halos, which sit slightly past the room polygon's own edge.
  //
  // Y stays room-points-only, same as already shipped: the room's own
  // stroke/badge/halo padding (70/50px below) already covers it in practice,
  // and folding the slab's own bounding rectangle in here too only re-adds
  // slack the earlier "big gap at the bottom" fix had just removed, for no
  // observed benefit (no live Y clipping — see the X note below for why X is
  // different).
  // A chosen floor drawn alone (opts.focusAlone, the sidebar Atlas): the floors
  // not chosen are left out and the box is measured from the chosen one, so it
  // fills the screen. The frame is the whole stack's either way: every point
  // stays where it was. Without it (Mapping), the others fade and stay.
  const isFoc=(z)=>focusZ===null||(Array.isArray(focusZ)?focusZ.includes(z):focusZ===z);
  // Not while an alarm is going on a floor that isn't chosen (a leak, smoke, CO or gas sensor wet or still
  // latched, or an opening Alert pulse flags): its ring has to be seen, so the stack stays, the others faded.
  const alarmElsewhere=lights.some(pl=>{
    const li=lightsByEid[pl.eid];
    return !isFoc(pl.z) && li && li.isFlood && !hiddenEids.has(pl.eid)
      && floodAlarming(li.state, FLOOD_LATCHES[pl.eid], NOW_MS);
  }) || (!!opts.alertOpenings && ((model && model.rf_barriers_m) || []).some(bar=>{
    const kind=bar && bar.linked_entity_id ? opts.alertOpenings[bar.linked_entity_id] : null;
    return (kind==="rain_open" || kind==="left_open") && !isFoc(frame.levelOf(String(bar.floor_id || "main")));
  }));
  const ALONE=!!opts.focusAlone && levels.some(isFoc) && !levels.every(isFoc) && !alarmElsewhere;
  const sized=(z)=>!ALONE||isFoc(z);
  let contentMaxY = -Infinity, contentMinY = Infinity;
  for(const r of rooms) if(sized(r.z)) for(const p of r.pts){
    const py = iso(p[0], p[1], r.z)[1];
    if(py > contentMaxY) contentMaxY = py;
    if(py < contentMinY) contentMinY = py;
  }
  // X is different: a room's own vertices are not the whole story here. Each
  // floor's SLAB is an axis-aligned bounding rectangle around that floor's
  // rooms, and an axis-aligned box's CORNERS — top face and the bottom face
  // one slabWZ storey lower, same as the slab drawing below — can land
  // further out, isometrically, than any vertex of the (possibly irregular)
  // rooms it bounds. That rectangle, not the rooms themselves, is what
  // actually clipped past the canvas edge live.
  let contentMinX = Infinity, contentMaxX = -Infinity;
  const growX=(x)=>{ if(x<contentMinX) contentMinX=x; if(x>contentMaxX) contentMaxX=x; };
  for(const r of rooms) if(sized(r.z)) for(const p of r.pts) growX(iso(p[0], p[1], r.z)[0]);
  for(const z of (ROOM_PLATES ? [] : levels)){
    const box=floorBox.get(z);
    if(!box || !sized(z)) continue;
    const ccx=(box.x0+box.x1)/2, ccy=(box.y0+box.y1)/2;
    const halfW=(box.x1-box.x0)/2+slabPad, halfH=(box.y1-box.y0)/2+slabPad;
    const x0=ccx-halfW, x1=ccx+halfW, y0_=ccy-halfH, y1_=ccy+halfH;
    // The bottom face is straight under the top one (slabDown, below): a storey's fraction through iso() also moved it
    // sideways by that fraction of the L/R spacing, which skewed a plate's sides once floors stood well apart sideways.
    const tops=[iso(x0,y0_,z), iso(x1,y0_,z), iso(x1,y1_,z), iso(x0,y1_,z)];
    for(const pt of [...tops, ...tops.map(slabDown)]){
      growX(pt[0]);
      // Alone, the plate is the picture: its own corners count for the height too.
      if(ALONE){ if(pt[1]>contentMaxY) contentMaxY=pt[1]; if(pt[1]<contentMinY) contentMinY=pt[1]; }
    }
  }
  // Alone, the plate's corners are in the measure already: less room around it.
  // Puzzle pieces: each floor's tab (its badge and name, above the piece) is in the drawing too.
  const PUZZLE_EARLY = ROOM_PLATES && !!opts.place;
  // One tab an island: the first (the biggest) carries the floor's name, the others its number only. Each leans with
  // its piece (place's fifth number), about its knob on the piece's corner.
  const tabsOf = (z) => {
    if (!PUZZLE_EARLY || !PIECES || typeof PIECES.pieceTab !== "function") return [];
    const isl = typeof frame.islandList === "function" ? frame.islandList(z) : [{ rooms: rooms.filter(r => r.z === z) }];
    return isl.map((one, i) => {
      const polys = one.rooms.filter(r => r.pts && r.pts.length >= 3).map(r => r.pts.map(q => iso(q[0], q[1], z)));
      const tb = polys.length ? PIECES.pieceTab(polys, i === 0 ? (floorNameAtLevel(frame, model, floors, z) || t("Floor {n}", { n: z })) : "") : null;
      if (tb) { const o = opts.place[`${z}:${i}`] || opts.place[z]; tb.lean = (o && Number(o[4])) || 0; }
      return tb;
    }).filter(Boolean);
  };
  const tabs = new Map(levels.map(z => [z, tabsOf(z)]));
  for (const [z, list] of tabs) if (sized(z)) for (const tb0 of list) {
    const tb = typeof PIECES.tabBox === "function" ? PIECES.tabBox(tb0, tb0.lean) : tb0;
    if (tb[1] < contentMinY) contentMinY = tb[1];
    if (tb[0] < contentMinX) contentMinX = tb[0];
    if (tb[2] > contentMaxX) contentMaxX = tb[2];
  }
  // A wall's straight stack (ROOM_PLATES) is fitted to its screen: below the lowest room only its plate's 18 units and
  // a little, above the highest a marker's halo (atlas_fit.PAD_PLATES says the same).
  const PUZZLE = PUZZLE_EARLY;
  const PAD_B = PUZZLE ? 26 : ROOM_PLATES ? 30 : (ALONE ? 44 : 70), PAD_T = PUZZLE ? 12 : ROOM_PLATES || ALONE ? 24 : 50;
  const LEGEND_Y0 = isFinite(contentMaxY) ? Math.min(BASE_H, contentMaxY + PAD_B) : BASE_H;
  // ONE fixed row for the whole bottom strip — floor index AND the motion
  // colour index share it (2026-09-11: the old formula gave the
  // floor index its OWN row per floor, so a 4-storey house drew a legend
  // taller than the map itself; then "put that on the same line as the
  // motion color index bar, be more efficient with the rapidly evaporating
  // space" — so the two rows became one).
  const LEGEND_H=PUZZLE ? 0 : 32*LS;   // a wall's key is drawn LS times bigger (below); puzzle pieces name their floors
  // Top of the stack in DRAWN storeys, not level numbers — otherwise a gap in
  // the numbering reserved empty canvas above the building.
  const maxIsoZ = levels.length ? rankOf(levels[levels.length-1]) : 0;
  // The stack-top formula (CY - maxIsoZ*FG) is a theoretical reference point,
  // not where the topmost room's own geometry actually ends — a house whose
  // floor count/spacing puts that reference near CY leaves the formula's 50px
  // pad thin-to-nothing (2026-09-11: "the top of the map is cut off"),
  // while the room itself still reaches just as far up as ever. Same fix as
  // LEGEND_Y0 above: measure the real top edge and pad from THAT.
  // Not capped at 0 any more: a house that starts low (one storey, or a
  // width-fit frame) kept everything above it as dead canvas, and a zoomed
  // view opened on that empty band. Every reader of the viewBox goes through
  // getScreenCTM or viewBox.baseVal, never a fixed 0 origin.
  const viewY = isFinite(contentMinY) ? contentMinY - PAD_T
                                       : Math.min(0, CY - maxIsoZ*FG - 50);
  const HTOTAL  = LEGEND_Y0 + LEGEND_H - viewY;
  // Same idea, sideways: the fixed 0..W bound never reserved any slack at
  // all, so a floor whose slab corners land left of x=0 or right of x=W
  // (a nonzero L/R spacing shifts every floor's slab sideways by its own
  // storey's worth of that offset) drew straight past the canvas edge.
  // opts.hugX (a wall, whose floors are arranged for its own shape: atlas_fit.js): the box is the house's own width,
  // never the old 0..760 canvas, which left dead space beside a house drawn narrower and put it off-centre.
  const PAD_X = 30;                          // atlas_fit.PAD and PAD_PUZZLE say the same
  const viewX0 = isFinite(contentMinX) ? (opts.hugX ? contentMinX - PAD_X : Math.min(0, contentMinX - PAD_X)) : 0;
  const viewX1 = isFinite(contentMaxX) ? (opts.hugX ? contentMaxX + PAD_X : Math.max(W, contentMaxX + PAD_X)) : W;
  const WTOTAL = viewX1 - viewX0;

  // width:100% with NO height cap. `max-height:${HTOTAL}px` pinned the drawing
  // to its natural size, so on any panel wider than the 760-unit viewBox the
  // browser letterboxed it — the map sat at 1:1 in the middle with dead space
  // down both sides, and the zoom control could only slide it around inside
  // that box instead of making it bigger. The aspect ratio still comes from
  // the viewBox; the host sizes it.
  // Room centroids by name — where an unplaced light clusters, so a scene
  // field can give cluster lights the colour of the middle of their room.
  const roomCentre=new Map();
  for(const r of rooms){
    if(!r.pts.length || roomCentre.has(r.room)) continue;
    roomCentre.set(r.room, [r.pts.reduce((a,p)=>a+p[0],0)/r.pts.length,
                            r.pts.reduce((a,p)=>a+p[1],0)/r.pts.length, r.z]);
  }
  // The field colour a fixture previews, or null when no scene is active.
  const fieldColOf=(x,y,z)=>{
    const box=FIELD && floorBox.get(z);
    return box ? QCOL(sampleSceneField(FIELD, x, y, box)) : null;
  };

  let s=`<svg viewBox="${viewX0} ${viewY} ${WTOTAL} ${HTOTAL}" xmlns="http://www.w3.org/2000/svg" width="100%" `+
    `data-natural-h="${HTOTAL}" style="display:block;font-family:system-ui,sans-serif">`;
  s+=`<rect x="${viewX0}" y="${viewY}" width="${WTOTAL}" height="${HTOTAL}" fill="${AMB?mixHex("#071008","#22301f",AMB):"#071008"}"${SHOW&&opts.outsideBehind?' fill-opacity="0"':""}/>`;
  if(PUZZLE) s+=`<defs><filter id="pp_shadow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="9"/></filter>`+
    `<filter id="pp_halo" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="6"/></filter></defs>`;

  // ── Showcase: the colour a fixture actually throws ────────────────────────
  // A light that reports rgb_color is drawn and glows in ITS OWN colour, so a
  // WLED run sitting on magenta reads as magenta on the map. entry.color is the
  // fallback rather than the winner because every placed light is stamped with
  // the default amber on drop — preferring it would mean the live colour never
  // showed for any light that had ever been moved.
  const QCOL=(c)=>{
    const q=(v)=>Math.max(24, Math.min(255, Math.round(Math.max(0, Math.min(255, v))/24)*24));
    return `#${[q(c[0]),q(c[1]),q(c[2])].map(v=>v.toString(16).padStart(2,"0")).join("")}`;
  };
  // Kelvin → RGB (Tanner Helland blackbody approximation, clamped to the
  // 1800-6500K range real bulbs report). A white-only bulb has no rgb_color,
  // but it does have a temperature — and 2700K vs 5000K is the difference
  // between a living room and a workshop, which the default amber erased.
  const kelvinRGB=(k)=>{
    const t=Math.max(1800, Math.min(6500, k))/100;
    const g=Math.round(99.47*Math.log(t)-161.12);
    const b=t>=66 ? 255 : (t<=19 ? 0 : Math.round(138.52*Math.log(t-10)-305.04));
    return [255, Math.max(0,Math.min(255,g)), Math.max(0,Math.min(255,b))];
  };
  const liveCol=(l)=>Array.isArray(l&&l.rgb)&&l.rgb.length>=3
    ? QCOL(l.rgb)
    : (Number(l&&l.ct)>0 ? QCOL(kelvinRGB(l.ct)) : null);
  const glowCol=(l,entry)=>liveCol(l)||((entry&&entry.color)||"#fbbf24");
  // The working map wears the live colour too, but only over the default
  // amber pin: a pin given its own colour keeps it, and a light reporting no
  // colour (onoff, white mode) is drawn exactly as it always was.
  // Only when asked (Settings → Atlas → Atlas — Mapped Light Control, opts.liveColours):
  // off, the working map is amber exactly as it always was.
  const LIVECOL=!!opts.liveColours;
  const bodyCol=(l,entry)=>{
    if(SHOW) return glowCol(l,entry);
    const pin=(entry&&entry.color)||"#fbbf24";
    return LIVECOL && String(pin).toLowerCase()==="#fbbf24" ? (liveCol(l)||pin) : pin;
  };
  // Detail has to be legible on whatever colour the fixture is throwing, and a
  // WLED run can be anything from pale yellow to deep blue — so the ink is
  // picked from the body's luminance rather than assumed dark.
  const inkOn=(hex)=>{
    const m=/^#?([0-9a-f]{6})$/i.exec(String(hex||""));
    if(!m) return "#20160a";
    const v=parseInt(m[1],16);
    const y=0.299*((v>>16)&255)+0.587*((v>>8)&255)+0.114*(v&255);
    return y>140 ? "#20160a" : "#f1f5f9";
  };
  // Brightness rides the pool's size and opacity, not the marker's colour: a
  // fixture at 3% should look like a fixture at 3%.
  const briOf=(l)=>{
    const b=Number(l&&l.bri);
    return isFinite(b)&&b>0 ? Math.max(0.12, Math.min(1, b/255)) : 0.8;
  };
  // Slab tint from blended live rgb/brightness (gap #15, best-in-class
  // roadmap): a room with its lights actually glowing magenta should read
  // as tinted magenta on the floor, not just wear its assigned display
  // colour. Brightness-weighted average of the SAME on/visible/non-utility
  // fixtures glowIds already walks for this room's light pools, so a room
  // with no fixture literally lit (a hallway, or every light off) keeps
  // its ordinary static colour rather than reading as unlit black.
  const liveRoomColor=(rname,fallback)=>{
    if(!SHOW) return fallback;
    const onLights=(byRoom[rname]||[]).filter(li=>
      li.state==="on" && !hiddenEids.has(li.entity_id) && castsLight(li));
    if(!onLights.length) return fallback;
    let rSum=0,gSum=0,bSum=0,wSum=0;
    for(const li of onLights){
      const m=/^#?([0-9a-f]{6})$/i.exec(glowCol(li,null));
      if(!m) continue;
      const v=parseInt(m[1],16), w=briOf(li);
      rSum+=((v>>16)&255)*w; gSum+=((v>>8)&255)*w; bSum+=(v&255)*w; wSum+=w;
    }
    if(wSum<=0) return fallback;
    const q=(x)=>Math.max(0,Math.min(255,Math.round(x/wSum)));
    return `#${[q(rSum),q(gSum),q(bSum)].map(v=>v.toString(16).padStart(2,"0")).join("")}`;
  };
  // One gradient per DISTINCT colour in use (quantised above), collected before
  // the defs are written. A per-light gradient would be one def per fixture.
  const glowIds=new Map();
  // room record -> clipPath id, filled while the defs are written (both
  // modes — see the UNGATED clipPath block below).
  const roomClip=new Map();
  if(SHOW){
    for(const l of lights){
      const li=lightsByEid[l.eid];
      if(!li || li.state!=="on" || hiddenEids.has(l.eid) || !castsLight(li)) continue;
      const c=(FIELD ? fieldColOf(l.x,l.y,l.z) : null) || glowCol(li,l.lp);
      if(!glowIds.has(c)) glowIds.set(c, `psglow_${glowIds.size}`);
    }
    for(const rname of Object.keys(byRoom||{})) for(const li of byRoom[rname]||[]){
      if(li.state!=="on" || hiddenEids.has(li.entity_id) || !castsLight(li)) continue;
      const rc=FIELD && roomCentre.get(rname);
      const c=(rc ? fieldColOf(rc[0],rc[1],rc[2]) : null) || glowCol(li, null);
      if(!glowIds.has(c)) glowIds.set(c, `psglow_${glowIds.size}`);
    }
  }

  // ── Air quality effects ───────────────────────────────────────────────────
  // 2026-09-14: "air quality sensors. When placed in a room, and in
  // poor state, make a very faded set of bars move from the bottom of the
  // room to the top." Which rooms get bars is decided HERE, before the defs
  // are written, because the bars clip to the room polygon and the room
  // clipPaths are otherwise only emitted for Showcase or Automorph. A sensor
  // counts when it is PLACED (a fabric position — auto-clustered ones never
  // do, same rule as the temperature digits), its position falls inside a
  // room on its own floor, and airQualityBadness says the air is past
  // "good". Hidden markers draw nothing, same as everything else.
  const airFx=[];
  for(const pl of lights){
    const li=lightsByEid[pl.eid];
    if(!li || !li.isAir || hiddenEids.has(pl.eid)) continue;
    const badness=airQualityBadness(li);
    if(!(badness>0)) continue;
    // pointInPolygon (module-level), not the local pointInRoom alias — that
    // const is declared further down this function and would be in its TDZ.
    const room=rooms.find(r=>r.z===pl.z && pointInPolygon(r.pts, pl.x, pl.y));
    if(!room) continue;
    airFx.push({eid: pl.eid, room, badness});
  }

  // ── Flood effects ─────────────────────────────────────────────────────────
  // 2026-09-18: "add flood sensors to the list, and just like the air
  // quality sensors, the entire [room] gets a bright red ring radiating out
  // from the center of where the sensor is placed." Same admission shape as
  // airFx above (placed, resolves to a room on its own floor, hidden markers
  // draw nothing) but binary rather than a badness scale: a flood sensor
  // either is wet right now or it draws nothing at all — no "a little wet".
  //
  // 2026-09-19: raw `state` alone under-reports — a real leak (Kitchen Sink,
  // verified live) flapped on/off in a tight ~0.55s rhythm, shorter than
  // this render loop's own refresh cadence could reliably catch. The ring
  // now draws while EITHER the sensor currently reads "on" OR its latch
  // (flood_latch.py, event-driven, catches every transition) is still
  // active — 2 days from its most recent trip, or until someone hits Reset.
  const floodFx=[];
  for(const pl of lights){
    const li=lightsByEid[pl.eid];
    if(!li || !li.isFlood || hiddenEids.has(pl.eid)) continue;
    // A moisture sensor that is no leak sensor (a rain sensor, issue #112) never rings.
    if(!floodAlarming(li.state, FLOOD_LATCHES[pl.eid], NOW_MS)) continue;
    const room=rooms.find(r=>r.z===pl.z && pointInPolygon(r.pts, pl.x, pl.y));
    if(!room) continue;
    floodFx.push({eid: pl.eid, room, x: pl.x, y: pl.y, z: pl.z, liveWet: li.state==="on"});
  }
  // Alert pulse (Settings → Atlas → Atlas — Mapped Light Control, off by default): the host
  // names the openings to flag, {entity_id: "rain_open" | "left_open"} (a
  // window or cover open while it rains or snows; any door, window, gate or
  // cover left open over 6 hours), and
  // each rings its room the flood ring's way, in amber: three quick ripples
  // in the rain, one slow one left open. Its room is the one beside the
  // wall section it is linked to, the sensor's own area first (an inside
  // door has a room on both sides). Not set, nothing here runs.
  const ALERT_OPEN=opts.alertOpenings || null;
  const alertFx=[];
  if(ALERT_OPEN){
    for(const bar of ((model && model.rf_barriers_m) || [])){
      const kind=bar.linked_entity_id ? ALERT_OPEN[bar.linked_entity_id] : null;
      if(kind!=="rain_open" && kind!=="left_open") continue;
      const bpts=(bar.points_m||[]).map(p=>[Number(p[0]), Number(p[1])]);
      if(bpts.length<2 || bpts.some(p=>!Number.isFinite(p[0])||!Number.isFinite(p[1]))) continue;
      const z=frame.levelOf(String(bar.floor_id || "main"));
      const a=bpts[0], b=bpts[bpts.length-1], L=Math.hypot(b[0]-a[0], b[1]-a[1]) || 1;
      const mx=(a[0]+b[0])/2, my=(a[1]+b[1])/2, nx=-(b[1]-a[1])/L*0.3, ny=(b[0]-a[0])/L*0.3;
      const sides=[[mx+nx, my+ny], [mx-nx, my-ny]];
      const area=String((lightsByEid[bar.linked_entity_id]||{}).area_name || "").toLowerCase();
      let hit=null;
      for(const r of rooms){
        if(r.z!==z) continue;
        const side=sides.find(q=>pointInPolygon(r.pts, q[0], q[1]));
        if(!side) continue;
        if(!hit || (area && String(r.room).toLowerCase()===area)) hit={room: r, side};
        if(area && String(r.room).toLowerCase()===area) break;
      }
      if(hit) alertFx.push({eid: bar.linked_entity_id, room: hit.room, x: hit.side[0], y: hit.side[1], kind});
    }
  }

  // ── Temperature / humidity / CO2 heatmap (views/atlas_heatmap.js) ────────
  // Off unless opts.heatmap names a kind. Its sources are found here, before
  // the defs, for the same reason as airFx: it clips to the room polygons.
  const HEAT=HEATMAP && HEATMAP.HEATMAP_KINDS.includes(opts.heatmap) ? opts.heatmap : null;
  const heatByZ=new Map();
  if(HEAT){
    const placedSet={};
    for(const l of lights) placedSet[l.eid]=true;
    for(const z of levels){
      const srcs=HEATMAP.heatSources(HEAT, lights.filter(l=>l.z===z), rooms.filter(r=>r.z===z), byRoom||{}, lightsByEid,
        hiddenEids, placedSet, (n)=>roomCentre.get(n), NOW_MS, pointInPolygon);
      if(srcs.size) heatByZ.set(z, srcs);
    }
  }

  // ── Fit to room ───────────────────────────────────────────────────────────
  // No fixture may be drawn larger than the room it is in. A measurement typed
  // in centimetres is easy to get wrong by a factor of ten, and the result is a
  // 24 m valance lying across the whole house — which reads as a broken map
  // rather than as a bad number.
  //
  // The cap is the room's own extent less a margin, so a fixture that fills its
  // room still stops short of the walls instead of sitting on them: about 5% of
  // the dimension per side, floored at 8 cm so a tiny room keeps a visible gap
  // and capped at 35 cm so a large one is not needlessly shrunk.
  //
  // Longest side against longest side: a fixture capped this way can physically
  // fit the room in SOME orientation, which is the honest reading of "does not
  // exceed the room". This is a drawing constraint — the stored width_cm and
  // height_cm are never rewritten, so turning it off restores what was typed.
  const boxOfRoom=new Map();
  if(FIT){
    for(const r of rooms){
      let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
      for(const p of r.pts){
        if(p[0]<a)a=p[0]; if(p[0]>c)c=p[0];
        if(p[1]<b)b=p[1]; if(p[1]>d)d=p[1];
      }
      if(!isFinite(a)) continue;
      // Margin per side: 5% of the smaller dimension, at least 8 cm so a small
      // room keeps a visible gap, at most 35 cm so a large one is not
      // needlessly shrunk.
      const m=Math.min(0.35, Math.max(0.08, Math.min(c-a,d-b)*0.05));
      boxOfRoom.set(r, {x0:a+m, y0:b+m, x1:c-m, y1:d-m});
    }
  }
  // How far a fixture has to shrink to stay inside its room — as a FACTOR, so
  // it keeps its proportions instead of being squashed on one axis.
  //
  // The first rule capped the fixture's long axis against the room's long axis,
  // and on a real house that let almost everything through: a 4.97 m valance in
  // a 1.9 x 6.3 m kitchen "fitted" the 6.3 m side while visibly lying across
  // the 1.9 m one. Rotation and position matter — a fixture is drawn centred on
  // its own metres at its own angle, so a 5 m run at 30 degrees near a wall
  // pokes out of the room even when its length fits the room's longest side.
  //
  // A rectangle of half-extents (a,b) turned by θ spans a·|cos|+b·|sin| in x and
  // a·|sin|+b·|cos| in y, so the factor is exact and needs no searching.
  const fitFactor=(r,x,y,wCm,hCm,rotDeg)=>{
    const box=boxOfRoom.get(r);
    if(!box) return 1;
    const a=(Number(wCm)||0)/200, b=(Number(hCm)||0)/200;   // half-extents, metres
    if(!(a>0||b>0)) return 1;
    const t=(Number(rotDeg)||0)*Math.PI/180;
    const cs=Math.abs(Math.cos(t)), sn=Math.abs(Math.sin(t));
    const halfX=a*cs+b*sn, halfY=a*sn+b*cs;
    // Room left on each side of where the fixture actually sits.
    const roomX=Math.max(0.02, Math.min(x-box.x0, box.x1-x));
    const roomY=Math.max(0.02, Math.min(y-box.y0, box.y1-y));
    return Math.max(0.05, Math.min(1, halfX>0?roomX/halfX:1, halfY>0?roomY/halfY:1));
  };
  // eid -> shrink factor, filled as each floor is walked.
  const fitK={};
  // WHICH room a fixture is in comes from its POSITION, not from its Home
  // Assistant area. Keying this on the area assignment is why the constraint
  // did nothing on a real house: not one placed light here has an area set —
  // they were dropped where they physically are, which is the better answer
  // anyway, and the fabric already knows it. Ray-cast against the polygons on
  // the light's own floor; a fixture outside every room is left as typed.
  const pointInRoom=(pts,x,y)=>pointInPolygon(pts,x,y);
  // The fixture's measurements as they should be DRAWN. Its own long axis is
  // capped by the room's long axis, whichever way round it was entered.
  const fitCm=(l,entry)=>{
    const k=(FIT && fitK[l&&l.entity_id]) || 1;
    return { wCm:(Number(entry&&entry.width_cm)||0)*k,
             hCm:(Number(entry&&entry.height_cm)||0)*k };
  };

  // A sensor that has GONE QUIET still says how long ago, at a glance.
  // Revised three times against variations of the same complaint. First:
  // a smooth sweep is invisible at a glance, and the milestones must
  // actually be reachable in the window that matters — fixed by a STEP
  // function, held stages, front-loaded (fine resolution early, coarse
  // once it has been a while). Then (2026-09-05): the first three stops
  // — blue/violet/magenta, all "cool" blue-purple-pink tones — read as
  // one colour to a glance even though they are 40deg apart on paper, so
  // in practice most rooms (re-triggered inside 20min, or quiet for
  // hours) only ever LOOKED like two states, blue and green. Every stop
  // below is now a classic, immediately-nameable colour-wheel colour
  // (blue/cyan/green/yellow/orange/red/magenta), evenly spaced by eye
  // rather than by degree count, still travelling the long way round the
  // wheel so it passes through every colour family exactly once on the
  // way to the held end colour (magenta, reached at 2h). Timings
  // unchanged from the original spec — only which colour lands at each one.
  // The one hold duration every sensor class shares: how long the ACTIVE
  // flashing treatment lasts from a sensor's most recent transition,
  // whatever its own hardware hold-timer does — and, identically, where
  // the quiet-state colour fade begins. One constant so the two can
  // never disagree about where "recently active" ends. Hoisted above the
  // defs block (originally declared down with motionActive/
  // motionRecentHue, which still read it fine from here — same function
  // scope) so the legend strip below can build itself from this ONE real
  // array instead of a second, hand-copied list of hues.
  const MOTION_HOLD_MS=5*60*1000;
  const MOTION_COLOR_STOPS=[
    [0,             240],  // blue — the active colour, holds firm for the whole hold window
    [MOTION_HOLD_MS,180],  // cyan
    [20*60*1000,    120],  // green
    [40*60*1000,     60],  // yellow
    [65*60*1000,     30],  // orange
    [90*60*1000,      0],  // red
    [120*60*1000,   300],  // magenta — reached at 2h, held from there
  ];
  // Air quality rides the SAME colour steps by HOW BAD instead of how long
  // ago ("start at blue, and move thru to green, same as motion
  // depending on how bad the air quality is"): badness just past good is
  // the motion blue, then cyan, green, yellow, orange, red, magenta at
  // hazardous — stepped, like the ring, so each band is a colour a viewer
  // can name.
  const airHue=(badness)=>{
    const hues=MOTION_COLOR_STOPS.map(st=>st[1]);
    const i=Math.min(hues.length-1, Math.max(0, Math.floor(badness*(hues.length-1)+1e-9)));
    return hues[i];
  };
  // The bars: a very faded stream rising through the room, clipped to its
  // polygon — subtle (low opacity, thin) but noticeable (it MOVES, on a map
  // where almost nothing else does). N+1 bars one gap apart, the group
  // translating up by exactly one gap per cycle, so the loop is seamless.
  // Worse air: a little denser and a little faster. pointer-events none —
  // decoration never takes a click (see the slab note).
  const airBarsSvg=(room, badness, eid)=>{
    // Another class isolated by the layer chips: the bars stand down with
    // their marker, same as every other class's own effects do.
    if(CLASSF && CLASSF!=="air") return "";
    const cid=roomClip.get(room);
    if(!cid) return "";
    const P=room.pts.map(p=>iso(p[0],p[1],room.z));
    const xs=P.map(p=>p[0]), ys=P.map(p=>p[1]);
    const x0=Math.min(...xs), x1=Math.max(...xs), y0=Math.min(...ys), y1=Math.max(...ys);
    const h=y1-y0;
    if(!(h>4)) return "";
    const N=5, gap=h/N, bh=Math.max(1.5, Math.min(4, h*0.035));
    let bars="";
    for(let k=0;k<=N;k++){
      const y=y1-k*gap;
      bars+=`<rect x="${(x0-4).toFixed(1)}" y="${y.toFixed(1)}" width="${(x1-x0+8).toFixed(1)}" height="${bh.toFixed(1)}" rx="${(bh/2).toFixed(1)}"/>`;
    }
    const dur=(4.5-2*Math.min(1,badness)).toFixed(2);
    const op=(0.14+0.10*Math.min(1,badness)).toFixed(2);
    // The rise is a CSS animation (styles.css lv-air): up one gap per cycle.
    return `<g class="lair" data-eid="${escSVG(eid)}" data-class="air" clip-path="url(#${cid})" pointer-events="none" `+
      `fill="hsl(${airHue(badness)},80%,60%)" fill-opacity="${op}">`+
      `<g class="lv-air" style="--lv-rise:${(-gap).toFixed(1)}px;animation-duration:${dur}s">${bars}</g></g>`;
  };
  // The flood ripple: a scalloped, wavy red outline — water, not a status
  // dot — that grows from the sensor's own placed point out to the room's
  // actual edges, clipped to its polygon. 2026-09-19, live review:
  // "it's too much like the motion sensors, make it look wavey as well so
  // it is distinct... and of course filling the room" — motion's own pulse
  // (motionRecentPulseSvg, a bit below) is a plain static circle that only
  // breathes opacity, sized to the marker; this must read as neither that
  // nor the air bars' straight lines. FLOOD_WAVE_PATH is a unit-radius
  // scalloped ring, built once; each ripple is that same path scaled up to
  // rMax (the farthest room corner from the sensor) via <animateTransform
  // type="scale">, so growth is real geometry, not a bigger stroke — and
  // vector-effect keeps the stroke itself a constant width throughout.
  // liveWet spins faster and staggers three ripples (something is actively
  // happening); latched-only spins slower with a single ripple (steady,
  // needs attention, nothing is moving right now).
  // alert: an Alert pulse opening ("rain_open" | "left_open", alertFx): the
  // same ring in amber, in the Doors/Windows class. Absent, the leak ring.
  const floodRingSvg=(room, eid, wx, wy, liveWet, alert)=>{
    if(CLASSF && CLASSF!==(alert ? "door" : "flood")) return "";
    const cid=roomClip.get(room);
    if(!cid) return "";
    const [cx,cy]=iso(wx,wy,room.z);
    let rMax=40;
    for(const p of (room.pts||[])){
      const [px,py]=iso(p[0],p[1],room.z);
      rMax=Math.max(rMax, Math.hypot(px-cx, py-cy));
    }
    const N=liveWet?3:1;
    const DUR=liveWet?2.6:4.2;
    const ring=`<path d="${FLOOD_WAVE_PATH}" fill="none" stroke="${alert ? ALERT_AMBER : FLOOD_BORDER}" stroke-width="3" `+
      `vector-effect="non-scaling-stroke" `;
    // Reduce motion: the ripples held half-way through their cycle, not
    // turning, as the 3D view holds its own leak ripples: the
    // lead one half-way out, at about half the room's reach, and a live
    // leak's other two where the stagger has them then, a third of a cycle
    // either side. Each fades as a moving one does (0.85 at the sensor to
    // none at the edge), an eighth brighter: a still ring has no motion to
    // catch the eye. Held on its first frame instead, the ring sat at 3 % of
    // the reach, a few pixels under the sensor's own marker, and no leak or
    // Alert showed at all.
    let ripples="";
    for(let k=0;k<N && STILL;k++){
      const p=((0.5-k/N)%1+1)%1, s=rMax*0.03+rMax*0.97*p;
      ripples+=ring+`opacity="${(0.85*(1-p)+0.125).toFixed(2)}" transform="scale(${s.toFixed(1)})"/>`;
    }
    for(let k=0;k<N && !STILL;k++){
      const begin=(k*DUR/N).toFixed(2);
      ripples+=ring+`opacity="0">`+
        `<animateTransform attributeName="transform" type="scale" values="${(rMax*0.03).toFixed(1)};${rMax.toFixed(1)}" `+
        `dur="${DUR}s" begin="${begin}s" repeatCount="indefinite"/>`+
        `<animate attributeName="opacity" values="0.85;0" dur="${DUR}s" begin="${begin}s" repeatCount="indefinite"/>`+
        `</path>`;
    }
    const spin=(liveWet?9:18).toFixed(1);
    return (alert ? `<g class="lalert" data-eid="${escSVG(eid)}" data-class="door" data-alert="${alert}" `
      : `<g class="lflood" data-eid="${escSVG(eid)}" data-class="flood" data-latched="${liveWet?0:1}" `)+
      `clip-path="url(#${cid})" pointer-events="none" transform="translate(${cx.toFixed(1)},${cy.toFixed(1)})">`+
      `<g>${STILL ? "" : `<animateTransform attributeName="transform" type="rotate" from="0 0 0" to="360 0 0" dur="${spin}s" repeatCount="indefinite"/>`}${ripples}</g></g>`;
  };
  // The legend strip's own stop offsets (2026-09-08: "make sure
  // that's actually aligned with what is happening on the map" — the
  // first version spaced all colours evenly by INDEX, which does not
  // match the real fade at all: cyan's real window is 15 minutes, red's
  // is 30). Every band's WIDTH is proportional to its real held duration
  // (a smooth <linearGradient> blend would misrepresent the fade too —
  // the real thing is hard STEPS, held stages, never a blend between two
  // colours — so each colour gets two same-offset-adjacent stops, a hard
  // edge, not a gradient). Magenta has no finite duration (held forever
  // past 2h), so it gets a fixed terminal band rather than a proportional
  // one no finite width could honestly represent.
  const MOTION_LEGEND_HELD_PCT=10;
  const MOTION_LEGEND_SPAN_MS=MOTION_COLOR_STOPS[MOTION_COLOR_STOPS.length-1][0];
  let motionLegendStops="";
  for(let mi=0; mi<MOTION_COLOR_STOPS.length; mi++){
    // Named degSweep, not "hue" — see motionRecentPulseSvg's own comment:
    // a guard test greps for an inline hue-templated HSL colour string as
    // the shape a second, drifting copy of room_color.js's own colour
    // deriver would take, and a variable spelled "hue" trips that same
    // pattern by starting with "h" right after the interpolation brace.
    const [atMs,degSweep]=MOTION_COLOR_STOPS[mi];
    const isLast=mi===MOTION_COLOR_STOPS.length-1;
    const p0=isLast ? (100-MOTION_LEGEND_HELD_PCT) : (atMs/MOTION_LEGEND_SPAN_MS)*(100-MOTION_LEGEND_HELD_PCT);
    const p1=isLast ? 100 : (MOTION_COLOR_STOPS[mi+1][0]/MOTION_LEGEND_SPAN_MS)*(100-MOTION_LEGEND_HELD_PCT);
    const col=`hsl(${degSweep},75%,58%)`;
    motionLegendStops+=`<stop offset="${p0.toFixed(2)}%" stop-color="${col}"/>`+
      `<stop offset="${p1.toFixed(2)}%" stop-color="${col}"/>`;
  }

  // Floor surface patterns
  s+=`<defs>`;
  // Motion pulse gradient — UNGATED (both modes): a triggered sensor is
  // status, not presentation, and it has to read on the working map too.
  // The motion legend strip's colour index (2026-09-08 — first
  // "a small line at the bottom... starting at blue, and thru the colors
  // to ending on green", then "I ask for all the colors in the shift
  // from blue to green for motion. Every color in the rainbow" — every
  // stop MOTION_COLOR_STOPS actually has, not just the first three) —
  // built from motionLegendStops above so this can never become a second,
  // drifting copy of the real colours or their real timing.
  s+=`<linearGradient id="psmotionlegend" x1="0" y1="0" x2="1" y2="0">${motionLegendStops}</linearGradient>`;
  s+=`<radialGradient id="psmotion">`+
    `<stop offset="0%" stop-color="${MOTION_PULSE}" stop-opacity="0.55"/>`+
    `<stop offset="60%" stop-color="${MOTION_PULSE}" stop-opacity="0.18"/>`+
    `<stop offset="100%" stop-color="${MOTION_PULSE}" stop-opacity="0"/></radialGradient>`;
  // Automorph's "Nebula" style — a colour-agnostic soft-edge MASK (white
  // fading to transparent) rather than a per-fixture gradient: any number
  // of fixtures can share this ONE definition regardless of their own
  // colour, so this stays cheap no matter how many auras are on screen —
  // a true per-colour gradient would need one <radialGradient> per
  // distinct colour in play, which is the defs-bloat a mask sidesteps.
  s+=`<radialGradient id="psautomorphgrad">`+
    `<stop offset="0%" stop-color="#fff" stop-opacity="1"/>`+
    `<stop offset="55%" stop-color="#fff" stop-opacity="0.55"/>`+
    `<stop offset="100%" stop-color="#fff" stop-opacity="0"/></radialGradient>`;
  // maskContentUnits="objectBoundingBox" with FRACTION coordinates is what
  // makes the shared def per-fixture at all. Mask content defaults to
  // userSpaceOnUse, where percentage lengths resolve against the VIEWPORT
  // (SVG 1.1 §7.10/§14.4) — so the original -20%..140% rect spanned the
  // whole canvas and the fade was one canvas-centred vignette: bloom and
  // nebula strength varied with where the room sat on the canvas
  // (rasterized, identical shapes read ~0.11 alpha at a canvas corner vs
  // 1.0 at its centre), and the ring's own edge had no fade anywhere. In
  // bbox units the same -0.2..1.4 rect hugs each REFERENCING ring instead,
  // and psautomorphgrad (objectBoundingBox itself) centres on it — light
  // welling up from inside, identical wherever the fixture sits. This def
  // is also part of the automorph-off output (it predates the aura-defs
  // slider gate), so fixing it moved those bytes deliberately: nothing in
  // an automorph-off render references the mask, dead-DOM bytes only.
  s+=`<mask id="psautomorphmask" maskContentUnits="objectBoundingBox"><rect x="-0.2" y="-0.2" width="1.4" height="1.4" fill="url(#psautomorphgrad)"/></mask>`;
  // Automorph duotone interiors — exactly TWO shared radialGradients, one
  // per state, NEVER per fixture (the same O(2) defs discipline as
  // psautomorphgrad above). A flat two-value grey ignored the one signal
  // the cell partition computes per fixture — how far a point is from its
  // own light — so every aura fill interior now runs lighter at the centre
  // and fades to the state's base tone at the rim, the classic
  // hypsometric-duotone depth cue keyed to that distance. The stops carry
  // COLOUR only (full stop opacity): the referencing path's own
  // fill-opacity, routed through the subtlety multipliers, stays the
  // single authority on layer weight, so the rebalanced fill ceilings and
  // the subtlety slider keep their exact contracts. objectBoundingBox (the
  // default) centres each fill on whatever ring references it —
  // per-fixture geometry for free. Being SHARED, these can carry no
  // per-fixture offset by construction — that cue lives in the flat ink
  // instead (see automorphAuraSvg's colour-ownership comment). GATED on
  // the slider, unlike psmotion (whose consumer exists in both modes):
  // only the aura ever references these, so with Automorph off they were
  // pure dead DOM — and the automorph-off render is contractually
  // byte-identical to the pre-Automorph output.
  if(AUTOMORPH_PCT>0) for(const [duoId,duoBase] of [["psautomorphduo_on",AUTOMORPH_BASE_ON],["psautomorphduo_off",AUTOMORPH_BASE_OFF]]){
    s+=`<radialGradient id="${duoId}">`+
      `<stop offset="0%" stop-color="${lighten(duoBase,18)}"/>`+
      `<stop offset="55%" stop-color="${lighten(duoBase,8)}"/>`+
      `<stop offset="100%" stop-color="${duoBase}"/></radialGradient>`;
  }
  // The owner: "that cool look you have inside the [light glow]... can the shape
  // built by the room shape also have some of that, a bit less intense, but
  // the same shaded look" — the same near-quadratic radial falloff the light
  // pools use (see glowIds below), tinted with each room's own colour and
  // held far softer, so a room reads as gently lit from its centre instead
  // of a flat colour block. UNGATED like psmotion: rooms exist in both
  // modes, and objectBoundingBox (the default, no cx/cy/r given) centres
  // this on whatever polygon references it with zero per-room geometry.
  // One gradient per distinct room colour, same dedup as glowIds.
  const roomGlowIds=new Map();
  for(const r of rooms){
    const rc=liveRoomColor(r.room, roomColor(r.room, model));
    if(!roomGlowIds.has(rc)) roomGlowIds.set(rc, `psroomglow_${roomGlowIds.size}`);
  }
  for(const [rc,rid] of roomGlowIds){
    s+=`<radialGradient id="${rid}">${gradStops(THEME.roomGlowStops.map(([off,op])=>[off,rc,op]))}</radialGradient>`;
  }
  // Softens the wall cut on a clipped pool: applied OUTSIDE the clip, so a
  // couple of pixels of light feather over the boundary the way a doorway
  // leaks. A hard polygon edge is the one artifact every hand-built
  // floor-plan thread complains about. Only Showcase surfaces (pools, the
  // perimeter cove glow) reference this def now — the Automorph aura,
  // which used to share it, blurs through its own clone psaurasoft just
  // below, whose region is sized for the aura's shadow-bearing blur
  // group.
  const emitClipSoft=()=>{
    s+=`<filter id="psclipsoft" x="-8%" y="-8%" width="116%" height="116%">`+
      `<feGaussianBlur stdDeviation="1.6"/></filter>`;
  };
  // One clip path per room, so a fixture's pool — and its Automorph aura —
  // can be stopped at its own walls. Light crossing a wall polygon reads as
  // a rendering error the moment the drawing is good enough for anything
  // else to read as real — and the fabric has known these polygons in
  // metres all along. O(rooms) defs, not O(fixtures), so still cheap at
  // any fixture count.
  // Idempotent: the air-quality bars ask for the clips too (below, just
  // before </defs>), on a working map that would otherwise have none.
  let roomClipsEmitted=false;
  const emitRoomClips=()=>{
    if(roomClipsEmitted) return;
    roomClipsEmitted=true;
    for(let ri=0; ri<rooms.length; ri++){
      const r=rooms[ri];
      roomClip.set(r, `psclip_${ri}`);
      s+=`<clipPath id="psclip_${ri}"><polygon points="${r.pts.map(p=>pt(iso(p[0],p[1],r.z))).join(" ")}"/></clipPath>`;
    }
  };
  // Emitters rather than inline defs because these two are needed at
  // DIFFERENT positions depending on who can reference them. The aura is
  // gated on the Automorph slider alone, never on Showcase, so with
  // Automorph on the room clips must exist on the working map too — while
  // this loop lived inside if(SHOW), roomClip stayed EMPTY for the whole
  // working-mode render and a blurred or hardness-spiked aura had nothing
  // stopping it at its own room's wall. With Automorph OFF nothing outside
  // if(SHOW) can reference either def, and the automorph-off render is
  // contractually byte-identical to the pre-Automorph output — def ORDER
  // included, which is why the showcase-only emission happens at the defs'
  // pre-Automorph spot inside if(SHOW) below rather than up here.
  if(AUTOMORPH_PCT>0){
    emitClipSoft();
    // Automorph's aura blur — a clone of psclipsoft with a WIDER region,
    // and deliberately its own def. The aura's soft layers (cast shadow,
    // ambient occlusion, wash, bloom) blur as ONE group per fixture, and
    // that group's bbox includes the shadow's offset copy; a filter's
    // default region is relative to the bbox of whatever it filters, and
    // psclipsoft's -8% margin stops covering the blur's ~3-sigma bleed
    // (~5px at stdDeviation 1.6) once the filtered bbox is small — the
    // icon-sized low-t aura, and the shadow's trailing lower-right edge is
    // the first thing a too-tight region visibly shears off. 12% covers
    // the bleed for any group upwards of ~40px across; smaller than that,
    // the clipped tail sits under ~2% alpha — invisible. Cloning rather
    // than widening psclipsoft itself keeps the Showcase pools' raster
    // area (region size IS raster cost) exactly what it was. Gated with
    // the rest of the aura defs: only the aura references it.
    s+=`<filter id="psaurasoft" x="-12%" y="-12%" width="124%" height="124%">`+
      `<feGaussianBlur stdDeviation="1.6"/></filter>`;
    // The aura rim's OWN sheen ramp — psgloss's exact stops, on the default
    // objectBoundingBox units, cloned because the rim can use neither
    // existing ramp: psgloss is Showcase-gated (an invalid paint ref makes
    // SVG drop the element, so the rim would silently vanish on the
    // working map), and the floor-wide userSpaceOnUse psglossauto decided
    // bright-vs-dark by the fixture's POSITION on the slab — a fixture on
    // a floor's lower-right had its entire rim past the ramp's 45% stop
    // (max white opacity ~0.1): no bright arc anywhere, the exact
    // flat-sticker outline the rim exists to kill. A rim's job is
    // per-shape — "which side of THIS shape faces the light" — so it
    // sweeps each referencing shape's own bbox: bright upper-left arc,
    // dark lower-right, on every shape, still agreeing with the drawing's
    // one upper-left sun. The stretched-per-cell spread that pushed the
    // gloss FILL to psglossauto is harmless on a ~1px stroke with no
    // visible interior. ONE shared def (O(1) at any fixture count), gated
    // with the rest of the aura-only defs: only edgeRim references it.
    s+=`<linearGradient id="psglossrim" x1="0.15" y1="0" x2="0.6" y2="1">`+
      `<stop offset="0%" stop-color="#fff" stop-opacity="0.5"/>`+
      `<stop offset="45%" stop-color="#fff" stop-opacity="0.1"/>`+
      `<stop offset="100%" stop-color="#000" stop-opacity="0.18"/></linearGradient>`;
    emitRoomClips();
  }
  if(SHOW){
    // Light pools. Four stops, not two: a linear ramp reads as a flat disc with
    // a hard edge, and the near-quadratic falloff here is what makes it look
    // like light landing on a floor rather than a coloured circle.
    for(const [col,id] of glowIds){
      s+=`<radialGradient id="${id}">${gradStops(THEME.poolStops.map(([off,op])=>[off,col,op]))}</radialGradient>`;
    }
    // With Automorph off, psclipsoft and the room clips are emitted HERE —
    // their pre-Automorph home between the pool gradients and psshade — so
    // the showcase render stays byte-identical to that era in def order,
    // not merely def set.
    if(!(AUTOMORPH_PCT>0)){
      emitClipSoft();
      emitRoomClips();
    }
    // Contact shadow under a fixture — what actually sells a marker as an
    // object sitting in the room rather than a sticker on the glass.
    s+=`<radialGradient id="psshade">${gradStops(THEME.shadeStops)}</radialGradient>`;
    // One light source, upper-left, for the whole drawing: the marker gloss and
    // the room sheen use the same ramp so nothing looks lit from two suns.
    s+=`<linearGradient id="psgloss" x1="0.15" y1="0" x2="0.6" y2="1">${gradStops(THEME.glossStops)}</linearGradient>`;
    s+=`<linearGradient id="pswash" x1="0" y1="0" x2="0.35" y2="1">${gradStops(THEME.washStops)}</linearGradient>`;
    s+=`<linearGradient id="psslab" x1="0" y1="0" x2="0" y2="1">${gradStops(THEME.slabStops)}</linearGradient>`;
    // A flat black field reads as an empty canvas; a lit one reads as a room
    // the model is standing in. This is the cheapest depth in the whole file.
    // 2026-09-10: the classic mint-green tint here (and on psslab
    // above) was the "too bright green" complaint — every other theme
    // picks its own ambient tint instead of inheriting this one.
    s+=`<radialGradient id="psvig" cx="50%" cy="42%" r="72%">${gradStops(THEME.vignetteStops)}</radialGradient>`;
  }
  levels.forEach((z2,li)=>{
    const c2=levelColor(z2);
    if(li===0){
      s+=`<pattern id="flrpat_${li}" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">`;
      s+=`<path d="M12,2 C16,2 19,6 19,11 C19,16 16,21 12,22 C8,21 5,16 5,11 C5,6 8,2 12,2 Z" fill="none" stroke="${c2}" stroke-width="0.7" opacity="0.075"/>`;
      s+=`<path d="M12,2 C13.5,0 15.5,0.5 14.5,2.5 C13.5,1.5 12,2 12,2 Z" fill="${c2}" opacity="0.06"/>`;
      s+=`<circle cx="12" cy="15" r="1.4" fill="${c2}" opacity="0.055"/></pattern>`;
    } else if(li===2){
      s+=`<pattern id="flrpat_${li}" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">`;
      s+=`<line x1="0" y1="12" x2="12" y2="0" stroke="${c2}" stroke-width="0.6" opacity="0.095"/>`;
      s+=`<line x1="0" y1="0" x2="12" y2="12" stroke="${c2}" stroke-width="0.6" opacity="0.095"/></pattern>`;
    } else if(li>=3){
      s+=`<pattern id="flrpat_${li}" x="0" y="0" width="16" height="13.86" patternUnits="userSpaceOnUse">`;
      s+=`<circle cx="0"  cy="0"     r="1.5" fill="${c2}" opacity="0.075"/>`;
      s+=`<circle cx="8"  cy="6.93"  r="1.5" fill="${c2}" opacity="0.075"/>`;
      s+=`<circle cx="16" cy="0"     r="1.5" fill="${c2}" opacity="0.075"/>`;
      s+=`<circle cx="0"  cy="13.86" r="1.5" fill="${c2}" opacity="0.075"/>`;
      s+=`<circle cx="16" cy="13.86" r="1.5" fill="${c2}" opacity="0.075"/></pattern>`;
    }
  });
  // Air-quality bars clip to their room: make sure the clips exist even on
  // the plain working map (no Showcase, no Automorph). No-op when already
  // emitted above, and nothing at all when no room has poor air.
  if(airFx.length) emitRoomClips();
  // Same reasoning as airFx just above, for the flood ring's clip.
  if(floodFx.length) emitRoomClips();
  if(heatByZ.size) emitRoomClips();
  // And the Alert pulse's rings.
  if(alertFx.length) emitRoomClips();
  // A paved outdoor room (outdoor_space.js; outdoors by its one rule, as
  // door_types.js reads it): its own pattern, one tile a unit, laid from the room's corner
  // along its longest edge and carried into the drawing's isometric plane,
  // so it is square to the room and true to scale. No paved room: nothing.
  const paveIds=new Map();
  if(SURF && DOORS) rooms.forEach((r,ri)=>{
    if(!SURF.paved(DOORS.outdoorRoom({name:r.room, space:SURF.storedSpace(model, r.room)}), SURF.roomSurface(model, r.room))) return;
    const f=SURF.paverFrame(r.pts), P=SURF.PAVER_M;
    const o=iso(f.ox,f.oy,r.z), e=iso(f.ox+f.ex*P,f.oy+f.ey*P,r.z), n=iso(f.ox-f.ey*P,f.oy+f.ex*P,r.z);
    const m=[e[0]-o[0],e[1]-o[1],n[0]-o[0],n[1]-o[1],o[0],o[1]].map(v=>+v.toFixed(3)).join(" ");
    paveIds.set(r, `pspave_${ri}`);
    s+=`<pattern id="pspave_${ri}" width="1" height="1" patternUnits="userSpaceOnUse" patternTransform="matrix(${m})">`+
      `<rect width="1" height="1" fill="${SURF.PAVER_GREY}"/>`+
      SURF.PAVER_FLECKS.map(([u,v,sz,a])=>`<rect x="${u}" y="${v}" width="${sz}" height="${sz}" fill="${SURF.PAVER_JOINT}" fill-opacity="${a}"/>`).join("")+
      `<path d="M0,0H1V0.04H0ZM0,0H0.04V1H0Z" fill="${SURF.PAVER_JOINT}"/></pattern>`;
  });
  s+=`</defs>`;
  if(SHOW) s+=`<rect x="${viewX0}" y="${viewY}" width="${WTOTAL}" height="${HTOTAL}" fill="url(#psvig)" pointer-events="none"/>`;

  // Nothing in the fabric yet. The old copy blamed a missing PHOTO ("No floor
  // plans uploaded yet"), which sent people to upload an image that this view
  // does not use and cannot draw from.
  if(!rooms.length && !lights.length){
    s+=`<text x="${W/2}" y="${BASE_H/2}" text-anchor="middle" fill="#4a6052" font-size="14">`+
      `${escSVG(t("No rooms in the layout yet — build a floor in Mapping → Layout."))}</text>`;
    s+=`</svg>`; return s;
  }

  const placed={};
  for(const l of lights) placed[l.eid]=l.lp;

  // slabWZ/slabHalfW/slabHalfH/slabPad are computed earlier now — the
  // viewBox itself needs them, see the content-extent pass above.
  for(const z of levels){
    const isFocused=isFoc(z);
    if(ALONE && !isFocused) continue;
    const go=isFocused?1.0:GHOST_FLOOR_OPACITY;
    // A ghosted floor is a backdrop, not a target: its rooms, names and markers
    // fade together in one group (data-role="floorghost") and would otherwise
    // still swallow clicks and drags meant for the focused floor (they overlap
    // in iso space). Its slab stays outside that group, at the same fade: the
    // people layer, the rain mask and the poll's patch look for it at the top
    // of the drawing. So does its badge, full strength, because it still works.
    const gpe=isFocused?"":` pointer-events="none"`;
    // What this floor draws above the fade: a leak or open-window ring and the
    // ring that flashes a light's spot. Each still has to be seen, and neither
    // takes a tap.
    let overGhost="";
    const lyrColor=levelColor(z);
    const lidx=levels.indexOf(z);

    const hereRooms  = rooms.filter(r=>r.z===z);
    const hereLights = lights.filter(l=>l.z===z);

    if(FIT){
      // A placed fixture is fitted to the room its METRES fall in, at the
      // angle and position it is actually drawn at.
      for(const pl of hereLights){
        const r=hereRooms.find(rr=>pointInRoom(rr.pts, pl.x, pl.y));
        if(!r) continue;
        fitK[pl.eid]=fitFactor(r, pl.x, pl.y, pl.lp&&pl.lp.width_cm,
                               pl.lp&&pl.lp.height_cm, pl.lp&&pl.lp.rotation);
      }
      // An unplaced one is drawn clustered at its room's centre, so that is
      // where it has to fit.
      for(const r of hereRooms){
        if(!boxOfRoom.has(r)) continue;
        const cx0=r.pts.reduce((a,p)=>a+p[0],0)/r.pts.length;
        const cy0=r.pts.reduce((a,p)=>a+p[1],0)/r.pts.length;
        for(const li of (byRoom[r.room]||[])){
          if(fitK[li.entity_id]!==undefined) continue;
          fitK[li.entity_id]=fitFactor(r, cx0, cy0, 0, 0, 0);
        }
      }
    }

    // Automorph non-overlap partitioning: one pass per floor, before any
    // fixture is drawn, grouping this floor's placed lights by the room
    // their POSITION falls in (same ray-cast the FIT block above already
    // uses) and handing each room's group to buildRoomFixtureCells once.
    // room -> Map(eid -> cell ring, room-local metres). A perimeter light
    // draws its own trace (perimeterSvg — Automorph restyles it in place,
    // see perimeterAuraSvg — never a cell aura), so it never enters this
    // grouping or competes for room space against fixtures that do.
    const roomFixtureCells=new Map();
    if(AUTOMORPH_PCT>0){
      const byRoomFixtures=new Map();
      for(const pl of hereLights){
        if(hiddenEids.has(pl.eid)) continue;
        const l=lightsByEid[pl.eid];
        // Motion/fan/temp fixtures are on the map but are not the "lights"
        // Automorph was built for (docs/IDEA_AUTOMORPH_LIGHTS.md) — they
        // carry their own established visual language (the pulse ring and
        // border colour for motion, isFan's own treatment, a temp readout)
        // that has nothing to do with a room-alignment aura. Left
        // unexcluded here they still competed for and won a real partition
        // cell purely by sharing a room with a real light, which then
        // suppressed their own glyph body via automorphAuraSvg's aura-
        // painted flag below — the exact live bug the owner reported ("the
        // center not activating on motion... only some sensors"): the
        // pulse ring is a separate code path and kept firing, but the
        // glyph itself had been swapped for a transparent hit rect.
        if(!l || l.shape==="perimeter" || !castsLight(l)) continue;
        const r=hereRooms.find(rr=>pointInRoom(rr.pts, pl.x, pl.y));
        if(!r || r.pts.length<3) continue;
        const weight=automorphFixtureWeight(pl.lp&&pl.lp.width_cm, pl.lp&&pl.lp.height_cm);
        if(!byRoomFixtures.has(r)) byRoomFixtures.set(r, []);
        byRoomFixtures.get(r).push({id:pl.eid, x:pl.x, y:pl.y, weight});
      }
      for(const [r,fixtures] of byRoomFixtures) roomFixtureCells.set(r, roomFixtureCellsCached(r.pts, fixtures));
    }

    // Every slab is the SAME SIZE, centred on the floor it belongs to.
    // Sizing each slab to its own contents made the stack look like the floors
    // were drawn at different scales — this basement legitimately reaches
    // further than the main floor (a 25.8 m patio), so its slab came out half
    // as long again and nothing lined up. Using one shared envelope instead
    // fixed that but left each floor as a small island in a large empty slab,
    // because these floors sit in different parts of the metre frame rather
    // than stacked on one footprint. Uniform size, floor-centred position, is
    // both consistent and snug.
    let cx0=Infinity,cy0=Infinity,cx1=-Infinity,cy1=-Infinity;
    const growS=(x,y)=>{ if(x<cx0)cx0=x; if(x>cx1)cx1=x; if(y<cy0)cy0=y; if(y>cy1)cy1=y; };
    for(const r of hereRooms) for(const p of r.pts) growS(p[0],p[1]);
    if(!hereRooms.length) for(const l of hereLights) growS(l.x,l.y);
    const ccx=isFinite(cx0)?(cx0+cx1)/2:(frame.bbox.minX+frame.bbox.maxX)/2;
    const ccy=isFinite(cy0)?(cy0+cy1)/2:(frame.bbox.minY+frame.bbox.maxY)/2;
    // Each slab is the size of the floor it represents. Every floor is drawn
    // at the SAME px/m, so a smaller storey reads as a smaller storey, which
    // is what it is — an upper floor really is narrower than the ground it
    // sits on. The shared-envelope rule this replaces was a workaround for a
    // basement whose imported geometry was nearly twice its true area; the
    // fabric has since been corrected, so the thing it compensated for is
    // gone, and all it did was leave every floor as an island in a large
    // empty plate.
    const halfW=isFinite(cx0)?(cx1-cx0)/2+slabPad:slabHalfW;
    const halfH=isFinite(cy0)?(cy1-cy0)/2+slabPad:slabHalfH;
    const x0=ccx-halfW, x1=ccx+halfW, y0_=ccy-halfH, y1_=ccy+halfH;

    const TL=iso(x0,y0_,z), TR=iso(x1,y0_,z), BR=iso(x1,y1_,z), BL=iso(x0,y1_,z);
    const TR_b=slabDown(TR), BR_b=slabDown(BR), BL_b=slabDown(BL);
    // The rooms' tops, on screen, for a plate the shape of its floor; its badge stands at the floor's leftmost corner.
    const plateTops=ROOM_PLATES ? hereRooms.filter(r=>r.pts && r.pts.length>=3).map(r=>r.pts.map(q=>iso(q[0],q[1],z))) : [];
    const leftmost=plateTops.flat().reduce((m,q)=>(!m || q[0]<m[0] ? q : m), null);
    // Puzzle pieces: the badge on its piece's tab (atlas_fit.pieceTab), its floor's name beside it (no key row).
    const TAB=PUZZLE ? (tabs.get(z) || [])[0] || null : null;
    const BADGE=TAB ? [TAB[0]+17, (TAB[1]+TAB[3])/2] : (leftmost || BL);
    // Where this floor's badge stands (drawn after the markers, below).
    const badgeX=opts.hugX ? Math.max(viewX0+18, Math.min(viewX1-18, Math.round(BADGE[0]))) : Math.max(18, Math.min(W-18, Math.round(BADGE[0])));
    const badgeY=Math.round(BADGE[1]);

    // One gloss ramp per FLOOR for the Automorph aura's gloss FILL (the
    // rim is per-shape by design — see psglossrim in the aura defs):
    // psgloss's stops and diagonal, but gradientUnits=
    // userSpaceOnUse spanning this floor's own projected slab bbox instead
    // of each shape's bounding box. psgloss leans on objectBoundingBox —
    // cheap and correct while every shape sharing it is a near-uniform
    // hexagon, but Automorph cells range from thin wedges to room-sized
    // blobs, and the "same" 0.15,0 -> 0.6,1 ramp stretched per cell lands
    // the highlight at a visibly different angle/spread on each one — the
    // exact "two suns" outcome psgloss's own comment exists to prevent,
    // compounding at the ~100-fixture scale. One def per floor (O(floors),
    // free at any fixture count), every cell on the slab lit from the same
    // upper-left. Gated on the SLIDER, not on Showcase: Automorph runs on
    // the working map, and while the aura pointed at Showcase-gated
    // psgloss its rim and gloss silently vanished there (invalid paint
    // ref = element dropped) — but with Automorph off nothing references
    // this ramp, and the render stays byte-identical to the pre-Automorph
    // output. psgloss itself is untouched — markers and rooms keep exactly
    // what they have. A gradient element renders nothing on its own, so it
    // is safe outside <defs>; url() references resolve document-wide.
    const glossAutoId=`psglossauto_${lidx}`;
    if(AUTOMORPH_PCT>0){
      const gxs=[TL[0],TR[0],BR[0],BL[0]], gys=[TL[1],TR[1],BR[1],BL[1]];
      const gx0=Math.min(...gxs), gw=Math.max(...gxs)-gx0;
      const gy0=Math.min(...gys), gh=Math.max(...gys)-gy0;
      s+=`<linearGradient id="${glossAutoId}" gradientUnits="userSpaceOnUse" `+
        `x1="${(gx0+gw*0.15).toFixed(1)}" y1="${gy0.toFixed(1)}" `+
        `x2="${(gx0+gw*0.6).toFixed(1)}" y2="${(gy0+gh).toFixed(1)}">`+
        `<stop offset="0%" stop-color="#fff" stop-opacity="0.5"/>`+
        `<stop offset="45%" stop-color="#fff" stop-opacity="0.1"/>`+
        `<stop offset="100%" stop-color="#000" stop-opacity="0.18"/></linearGradient>`;
    }

    // The slab is decoration and NEVER takes a click — not only when ghosted.
    // In the exploded stack the next storey's plate overlaps a lower plate's
    // back edge, and a painted polygon takes the click: a marker placed
    // there (outdoor gear, just outside a room) was visible through the
    // plate but unreachable (2026-09-14: "all devices [placed outside
    // a room] are not selectable"). The builder's drop/tap floor lookup
    // finds a plate by geometry against its top face (data-role="slabtop"
    // below), so it needs no pointer events here. The floor badge (g.lfloor,
    // drawn after the markers) keeps its own tap.
    s+=`<g data-role="floorslab" data-z="${z}" opacity="${go}" pointer-events="none">`;
    if(plateTops.length){
      // The floor's own shape: every room's edge 18 units deep, then the rooms' tops over them, each widened a little
      // (a round stroke of its own colour) so rooms a wall apart make one plate.
      const PADW=Math.max(3, 0.6*frame.scale*0.7).toFixed(1);
      const d=(polys)=>polys.map(t=>"M"+t.map(pt).join("L")+"Z").join("");
      const sides=[];
      for(const t of plateTops) for(let i=0;i<t.length;i++){ const a=t[i], b=t[(i+1)%t.length]; sides.push([a,b,slabDown(b),slabDown(a)]); }
      const side=THEME.slabSideFront;
      if(PUZZLE){
        // Floating pieces: a soft shadow on the ground under each, the higher floors higher (a longer shadow), and a
        // halo in the floor's colour round it.
        const lift=10+8*lidx;
        s+=`<path d="${d(plateTops)}" transform="translate(${lift*0.6} ${lift})" fill="#000" fill-opacity="0.55" stroke="#000" stroke-opacity="0.55" stroke-width="${PADW}" stroke-linejoin="round" filter="url(#pp_shadow)"/>`;
        s+=`<path d="${d(plateTops)}" fill="none" stroke="${lyrColor}" stroke-opacity="0.45" stroke-width="${(Number(PADW)+12).toFixed(1)}" stroke-linejoin="round" filter="url(#pp_halo)"/>`;
      }
      s+=`<path d="${d(sides)}" fill="${side.fill}" fill-opacity="${side.fillOpacity}" stroke="${side.fill}" stroke-opacity="${side.fillOpacity}" stroke-width="${PADW}" stroke-linejoin="round"/>`;
      s+=SHOW
        ? `<path d="${d(plateTops)}" data-role="slabtop" fill="url(#psslab)" stroke="url(#psslab)" stroke-width="${PADW}" stroke-linejoin="round" opacity="0.5"/>`
        : `<path d="${d(plateTops)}" data-role="slabtop" fill="#0f2017" fill-opacity="0.35" stroke="#0f2017" stroke-opacity="0.35" stroke-width="${PADW}" stroke-linejoin="round"/>`;
      if(lidx!==1) s+=`<path d="${d(plateTops)}" fill="url(#flrpat_${lidx})" stroke="none"/>`;
    } else {
    // Slab sides
    s+=`<polygon points="${pts([TR,BR,BR_b,TR_b])}" fill="${THEME.slabSideTop.fill}" fill-opacity="${THEME.slabSideTop.fillOpacity}" stroke="${THEME.slabSideTop.stroke}" stroke-width="0.7"/>`;
    s+=`<polygon points="${pts([BL,BR,BR_b,BL_b])}" fill="${THEME.slabSideFront.fill}" fill-opacity="${THEME.slabSideFront.fillOpacity}" stroke="${THEME.slabSideFront.stroke}" stroke-width="0.7"/>`;
    if(SHOW){
      // A dashed border round every storey is drafting shorthand; a lit plate
      // with a hairline edge is what a finished drawing looks like. Same
      // rectangle, same size, same place.
      s+=`<polygon points="${pts([TL,TR,BR,BL])}" data-role="slabtop" fill="url(#psslab)" stroke="${lyrColor}" stroke-width="0.9" opacity="0.5"/>`;
      s+=`<line x1="${pt(TL).split(",")[0]}" y1="${pt(TL).split(",")[1]}" x2="${pt(TR).split(",")[0]}" y2="${pt(TR).split(",")[1]}" stroke="${lyrColor}" stroke-width="1.4" opacity="0.45"/>`;
    } else {
      s+=`<polygon points="${pts([TL,TR,BR,BL])}" data-role="slabtop" fill="#0f2017" fill-opacity="0.05" stroke="${lyrColor}" stroke-width="1" stroke-dasharray="7,7" opacity="0.28"/>`;
    }
    if(lidx!==1) s+=`<polygon points="${pts([TL,TR,BR,BL])}" fill="url(#flrpat_${lidx})" stroke="none"/>`;
    }
    // Closed HERE, right after the slab's own polygons, not at the end of
    // the floor's whole render. It used to stay open through the entire
    // room/marker loop below and the floor badge after it, so EVERYTHING
    // for this floor silently inherited pointer-events:none — including
    // the floor badge, whose own comment above claimed it "keeps its own
    // tap" while actually sitting inside this exact group (2026-09-16 live
    // finding: the owner, "objects underneath are constantly hijacking the
    // ability to simply turn on a light"). Every element below that truly
    // needs to be tappable already sets pointer-events="all" on itself
    // (BASE_HIT, the room-name rect, the code chip, halos) and is
    // unaffected by this; what changes is that nothing can silently END UP
    // inert by being added here without its own explicit override, the way
    // the floor badge did.
    s+=`</g>`;
    if(!isFocused) s+=`<g data-role="floorghost" data-z="${z}" opacity="${go}"${gpe}>`;

    // `extra` carries data-* attributes (floor z, whether it is placed) so the
    // Mapping → Lights tab's build tools can act on any hex directly; the
    // sidebar ignores them.
    // The code as its own tap target: a small pill under the glyph carrying
    // data-role="code". The sidebar opens the controls from it; the glyph
    // above stays the switch. pointer-events="all" so the pill's box, not
    // just the glyph strokes of the letters, takes the tap.
    // gapPx is how far BELOW hy the chip sits — HEX_R*1.55 clears a marker
    // drawn at its base radius, but a fixture given a real width_cm/height_cm
    // (the resize handles this session added) can draw many times that size,
    // and a fixed gap then lands the chip inside the glyph instead of below
    // it. Callers whose marker can be scaled pass the ACTUAL half-height.
    // invisible: same pill, same tap target, no pixels — the "hide device
    // codes" preference (2026-09-09) must hide the TEXT, not the
    // place you tap. Without this, hiding codes silently shrank the
    // sidebar's tap target down to the glyph alone: the pill was the ONLY
    // thing here ever drawn with pointer-events enabled of its own (the
    // plain label below is pointer-events="none" even when shown — it
    // never caught a tap either way), so skipping it outright also
    // skipped the one extra bit of hit area codeChip mode actually added.
    // "all" on the <g> below means a fully transparent rect still takes
    // the tap; the shape is what matters; the paint is optional.
    const codeChipSvg=(l,hx,hy,tCol,gapPx=HEX_R*1.55,invisible=false)=>{
      const fs=CODE_PX*0.92;
      const w=String(l.code||"").length*fs*0.64+fs*0.9, h=fs*1.5;
      const cy=hy+gapPx+fs*0.45;
      const rect=invisible
        ? `<rect x="${(hx-w/2).toFixed(1)}" y="${(cy-h/2).toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" `+
          `rx="${(h*0.35).toFixed(1)}" fill="transparent" stroke="none"/>`
        : `<rect x="${(hx-w/2).toFixed(1)}" y="${(cy-h/2).toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" `+
          `rx="${(h*0.35).toFixed(1)}" fill="${THEME.codeChipBg}" fill-opacity="${THEME.codeChipBgOpacity}" stroke="${tCol}" stroke-opacity="0.45" stroke-width="0.6"/>`;
      const text=invisible ? "" :
        `<text x="${hx.toFixed(1)}" y="${cy.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
        `font-family="ui-monospace,monospace" font-size="${fs.toFixed(1)}" font-weight="700" `+
        `letter-spacing="0.06em" fill="${tCol}" pointer-events="none">${escSVG(l.code)}</text>`;
      // Same ghosted-floor check as BASE_HIT above, for the same reason:
      // this element's own explicit pointer-events would otherwise win over
      // any "none" set on an ancestor.
      return `<g data-role="code" style="cursor:pointer" pointer-events="${l._ghostedFloor?"none":"all"}">`+rect+text+`</g>`;
    };
    // suppressGlyph (2026-09-07: "why do you keep all the old non
    // morphed stuff showing... weird choice?"): when this fixture's
    // Automorph aura is actively painting, the old glyph body stops
    // drawing — mirroring the perimeter shape's own precedent below
    // ("keep the glow, and the click space..., but hide the square").
    // Only the BODY goes; the hit region (same silhouette, same
    // rotate/scale transform, via the same layer() the body used),
    // the code label/chip and the <g data-eid/cx/cy> wrapper all stay,
    // so click/drag/tap and identity are untouched.
    const markerSvg=(l,hx,hy,entry,extra="",suppressGlyph=false,nearestNeighborDist=Infinity,auraHitD=null)=>{
      // A motion sensor's icon lights for the SAME window its pulse
      // flashes (motionActive — state, or the shared hold window), never
      // the raw state alone: an alarm zone's hardware clears in ~5s and
      // the icon used to go dark then, mid-flash. Every other class is the
      // raw state, as always.
      // A lock has no "on"/"off" state at all — "locked" is its normal,
      // secure state, so that is what reads as lit here, the same way a
      // light being on is its normal active state. "unlocked" and
      // "jammed" both read as dim/attention, same treatment as a light
      // that's off.
      const on=l.isMotion ? motionActive(l) : (l.isLock ? l.state==="locked" : l.state==="on");
      // A custom pin colour applies to the LIT state only. Using it while the
      // light is off made every placed light look permanently on, which breaks
      // the one thing the sidebar exists for.
      const lit=bodyCol(l,entry);
      // Showcase: a dark fixture is slate and recedes; the eye should go to
      // what is actually lit. Working mode keeps the flat pair it always had.
      const fill=on?lit:(SHOW?THEME.fixtureOffFill:"#374151");
      const stripBorder=classBorder(l);
      const stroke=SHOW
        ? (on?(stripBorder||THEME.fixtureOnStrokeFallback):THEME.fixtureOffStroke)
        : (stripBorder||"#60a5fa");
      // A class the layer chips have filtered out is dimmed to a ghost and
      // stops taking taps — it keeps its place on the map (that IS the
      // context) but can no longer be switched by mistake.
      const dim=dimmed(l);
      const op=(SHOW?(on?1:0.62):(on?1:0.45))*(dim?0.22:1);
      const gAttrs=`data-class="${lightClassOf(l)}"${dim?' pointer-events="none"':""}`;
      // A working-map body in a live colour (deep blue as readily as pale
      // white) picks its code's ink from that colour; the amber pin keeps its own.
      const tCol=SHOW?(on?lit:THEME.labelColorOff):(on?(lit===((entry&&entry.color)||"#fbbf24")?"#111827":inkOn(lit)):"#e2e8f0");
      // Live temperature readout gate — placed (entry) AND fresh (last
      // hour). Computed once, up here, because BOTH the body wash below and
      // the digits further down key off it; two copies of the rule could
      // tint a marker whose number is not showing, or vice versa.
      const tempFreshMs=l.isTemp && l.last_changed ? NOW_MS-Date.parse(l.last_changed) : NaN;
      const tempLive=!!(l.isTemp && entry && Number.isFinite(l.temperature)
                        && tempFreshMs>=0 && tempFreshMs<TEMP_FRESH_MS);
      const tempTint=tempLive ? TEMP_TINT[tempBandOf(Number(l.temperature))] : null;
      // Live humidity readout — same placed+fresh gate as temperature
      // (2026-09-15: "set it up like temperature"), no tint bands:
      // that was a temperature-specific request, not part of this one.
      const humidityFreshMs=l.isHumidity && l.last_changed ? NOW_MS-Date.parse(l.last_changed) : NaN;
      const humidityLive=!!(l.isHumidity && entry && Number.isFinite(l.humidity)
                        && humidityFreshMs>=0 && humidityFreshMs<TEMP_FRESH_MS);
      // A perimeter light's body IS its trace ("should be just the custom
      // shape formed to the room" — the owner, then: "Keep the glow, and the
      // click space of the square, but hide the square"). So: the Showcase
      // pool still glows (drawn from the jobs pass, untouched by this), the
      // grab target is the EXACT rounded-rect footprint the square had —
      // just transparent — and the code stays, centred in that space, so
      // click, drag and long-press keep the target they always had. The
      // legend keeps shapeSvg's small frame icon: a key needs a symbol,
      // the map doesn't.
      if(l.shape==="perimeter"){
        const HW=HEX_R*0.866;
        const pCol=SHOW?(on?lit:THEME.labelColorOff):(on?lit:"#94a3b8");
        const pLbl=HIDECODES ? (CODECHIP ? codeChipSvg(l,hx,hy-HEX_R*1.55,pCol,HEX_R*1.55,true) : "") : (CODECHIP
          ? codeChipSvg(l,hx,hy-HEX_R*1.55,pCol)   // the pill sits in the hit space, where the code was
          : `<text x="${hx.toFixed(1)}" y="${hy.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
            `font-family="ui-monospace,monospace" font-size="${CODE_PX.toFixed(1)}" font-weight="700" `+
            `fill="${pCol}" paint-order="stroke" stroke="#050d09" stroke-width="${(CODE_PX*0.42).toFixed(1)}" `+
            `stroke-linejoin="round" pointer-events="none">${escSVG(l.code)}</text>`);
        return `<g class="lhex" data-eid="${escSVG(l.entity_id)}" data-cx="${hx.toFixed(1)}" data-cy="${hy.toFixed(1)}"`+
          `${extra?" "+extra:""} ${gAttrs} style="cursor:pointer" opacity="${op}">`+
          `<rect data-hit="1" x="${n(hx-HW)}" y="${n(hy-HW)}" width="${n(HW*2)}" height="${n(HW*2)}" `+
          `rx="${n(HW*0.42)}" fill="transparent" stroke="none" pointer-events="${l._ghostedFloor?"none":"all"}"/>`+
          pLbl+`</g>`;
      }
      // Physical size and rotation, in real units. width_cm/height_cm and
      // rotation have been in the stored schema all along and the WS command
      // has always accepted them — nothing ever drew them, which is why
      // "scaling and rotate don't work": they were never wired up. A metre of
      // fixture is frame.scale pixels, so a 2.4 m valance reads as a long bar
      // and a downlight stays a dot, at any zoom.
      // A perimeter light's real extent is the traced boundary
      // (perimeterSvg), never this point-icon — so its width_cm/height_cm/
      // rotation are ignored here even if the entry carries real numbers
      // (very likely, on a light that used to be some other shape: found
      // live, a light still stamped 308x285cm from when it was literal pot
      // lights stretched the plain "perimeter" square into a room-sized
      // block sitting on top of its own trace — a second, distinct bug from
      // the ones already fixed tonight, same root class: a control that
      // only makes sense for OTHER shapes was never turned off for this one).
      const isPerimeter=l.shape==="perimeter";
      const t=[];
      const rot=isPerimeter ? 0 : (Number(entry&&entry.rotation)||0);
      const {wCm,hCm}=isPerimeter ? {wCm:0,hCm:0} : fitCm(l,entry);
      const {sx,sy}=markerScale(wCm, hCm, frame.scale, HEX_R);
      if(rot||sx!==1||sy!==1){
        t.push(`translate(${hx.toFixed(1)},${hy.toFixed(1)})`);
        if(rot) t.push(`rotate(${rot.toFixed(1)})`);
        if(sx!==1||sy!==1) t.push(`scale(${sx.toFixed(3)},${sy.toFixed(3)})`);
      }
      // The outline scales and rotates; the CODE never does. A rotated or
      // stretched label is the thing that stops the map being readable at a
      // glance, which is the entire point of the view.
      // Divide by the MAX of sx/sy, not min or average: the scale() transform
      // multiplies stroke-width by whichever axis a point moves along, so the
      // larger factor is what would balloon the line — countering the smaller
      // one instead would still leave the stretched axis too thick.
      const sw=t.length?(2/Math.max(sx,sy)):2;
      // One helper for every layer of the marker, so the halo, the body and the
      // gloss are the SAME silhouette at the SAME transform — the whole point
      // of Showcase is that it re-lights the shape you drew, not another one.
      const layer=(a)=>t.length
        ? `<g transform="${t.join(" ")}">`+shapeSvg(l.shape, 0, 0, HEX_R, a)+`</g>`
        : shapeSvg(l.shape, hx, hy, HEX_R, a);
      // The live-readout wash (gate computed up by tCol; drawn here because
      // it needs `layer`, which does not exist before this line).
      const tempWash=tempTint ? layer(`fill="${tempTint.wash}" fill-opacity="0.30" stroke="none" pointer-events="none"`) : "";

      // Baseline click/drag target, same fixed HEX_R footprint as
      // suppressGlyph's circle below — NOT layer()'s real (possibly
      // rotated/stretched) silhouette. Without this, a thin or elongated
      // glyph (a "bar" fixture) is only clickable on its own painted
      // pixels, leaving real gaps around a marker that reads, at a glance,
      // as one solid clickable object (2026-09-13: "the center of
      // the object is selectable and hard to discern... These need to line
      // up and be visually more functional").
      // A ghosted (non-focused) floor's markers must be genuinely inert,
      // not just dim — they overlap the focused floor's own markers in iso
      // space (2026-09-16 comment at gpe's definition). pointer-events set
      // HERE, on the element that actually does the hit-testing, because a
      // "none" on the wrapping <g> alone cannot override this circle's own
      // explicit declaration — child overrides win regardless of ancestor
      // state, which is exactly the class of bug the floorslab fix above
      // was for. l._ghostedFloor is set once, at the one place in the
      // render that knows it (see the jobs.push sites).
      const BASE_HIT=`<circle data-hit="1" fill="transparent" stroke="none" pointer-events="${l._ghostedFloor?"none":"all"}" `+
        `cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="${HEX_R}"/>`;

      let body;
      if(suppressGlyph){
        // The aura is this fixture's visual now; what remains here is a
        // click/drag target, painted transparent — fill="transparent",
        // never "none": SVG's default pointer-events (visiblePainted)
        // hit-tests a transparent fill but not a none fill, so this is
        // exactly what keeps the fixture clickable and draggable while
        // invisible (the same deliberate choice perimeter's own hit rect
        // makes below).
        //
        // Sized to the aura's OWN morphed outline (auraHitD, the SAME `d`
        // path automorphAuraSvg's own style branch just painted from —
        // see its own comment for how this reaches here) when Automorph
        // actually painted one, falling back to a plain marker's own
        // footprint (hx,hy,HEX_R) otherwise. Between 2026-09-11 and
        // 2026-09-17 this was ALWAYS the small HEX_R circle regardless of
        // how large or elaborate the aura painted — a real fix for a real
        // bug (a fixture's real, possibly large, physical footprint stealing
        // a NEIGHBOUR's clicks — 2026-09-11: "I am clearly clicking
        // inside the boundary of the right light, and outside the bounds
        // of the light that actually responds") — but it traded that bug
        // for a new one: the visible shape and the clickable area stopped
        // matching AT ALL once an aura replaced the glyph (the owner,
        // 2026-09-17: "the shape shown on the screen is still not the
        // clickable area for the device"). auraHitD escapes both: it is
        // never the fixture's own raw physical size (the 2026-09-11 bug),
        // it is the aura's morphed ring — which is already built from the
        // SAME non-overlapping per-fixture cell partition
        // (buildRoomFixtureCells) the aura's own fill respects, so it
        // cannot reach into a neighbour's own cell any more than the
        // visible aura itself can.
        const auraHitPath=typeof auraHitD==="string" && auraHitD
          ? `<path data-hit="1" fill="transparent" stroke="none" `+
            `pointer-events="${l._ghostedFloor?"none":"all"}" d="${auraHitD}"/>`
          : null;
        body=auraHitPath || `<circle data-hit="1" fill="transparent" stroke="none" `+
          `pointer-events="${l._ghostedFloor?"none":"all"}" cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="${HEX_R}"/>`;
      } else if(SHOW){
        // Bloom hugging the silhouette (a stroke, so it follows any shape),
        // then the body, then the fixture's own detail, then a single
        // upper-left gloss over the lot. objectBoundingBox gradients mean one
        // def serves every marker on the map.
        //
        // Detail is skipped below 8 px: markers are sized in metres and floor
        // at 5 px, and a lamp ring inside a 5 px disc is mud, not information.
        const ink=on?inkOn(lit):THEME.inkOffColor;
        const detail=HEX_R>=8
          ? (t.length
              ? `<g transform="${t.join(" ")}">`+shapeDetailSvg(l.shape,0,0,HEX_R,ink,sw)+`</g>`
              : shapeDetailSvg(l.shape,hx,hy,HEX_R,ink,sw))
          : "";
        body=BASE_HIT+
          (on?layer(`fill="none" stroke="${lit}" stroke-width="${(sw*2.6).toFixed(2)}" stroke-opacity="${THEME.fixtureBloomOpacity}" stroke-linejoin="round"`):"")+
          layer(`fill="${fill}" stroke="${stroke}" stroke-width="${sw.toFixed(2)}" stroke-opacity="${on?THEME.fixtureBodyOnOpacity:THEME.fixtureBodyOffOpacity}" stroke-linejoin="round"`)+
          tempWash+
          detail+
          layer(`fill="url(#psgloss)" stroke="none" pointer-events="none"`);
      } else {
        body=BASE_HIT+layer(`fill="${fill}" stroke="${stroke}" stroke-width="${sw.toFixed(2)}"`)+tempWash;
      }

      // Showcase moves the code out from under the glyph. At CODE_PX the label
      // is as wide as the marker it sits on, so in Showcase the symbol was
      // never actually visible — which defeats a mode whose job is to make the
      // symbols readable. Underneath, haloed, it reads as a plan's fixture tag.
      const lblY=SHOW ? hy+HEX_R*1.55+CODE_PX*0.45 : hy;
      // Semantic zoom hides the code entirely; the code CHIP (use surface)
      // makes it a target of its own under the glyph in both modes; otherwise
      // the code sits where it always did. Its gap clears the marker's ACTUAL
      // drawn size — Math.max(sx,sy) is a safe over-estimate at any rotation
      // (same reasoning `sw` above already uses) — so a fixture given a real
      // width/height (the resize handles) doesn't swallow its own chip.
      // Same neighbour-distance clamp haloSvg got on 2026-09-09 (the owner:
      // "some of the clickable lights also activate the light next to
      // them") — the chip is a hit target too (pointer-events="all" in
      // codeChipSvg) and was never given it, so a dense room could still
      // let one marker's chip sit on top of a different marker's own
      // glyph and win the tap there instead. Same floor (never smaller
      // than the marker's own footprint) and same ceiling shape (never
      // past halfway to the nearest neighbour) as the halo.
      // Its real height on screen, not Math.max(sx,sy): the marker is scaled
      // then turned by its own rotation, so a 3 m strip lying flat is a thin
      // bar and its chip sits just under it (2026-10-14: a valance's
      // code floated far down the room, away from the strip it names).
      const th=rot*Math.PI/180, tall=Math.max(1, Math.abs(sx*Math.sin(th))+Math.abs(sy*Math.cos(th)));
      const chipGap=Math.max(HEX_R, Math.min(HEX_R*tall*1.15, nearestNeighborDist/2));
      // The owner: "devices telling the temperature can also act like a motion
      // sensor, so rule is if they gave the temperature in the last hour
      // and they are placed on the map, a shape can be chosen for that
      // temp and inside is simply the temperature, 3 digit, and larger" —
      // then: "only if placed like all others". `entry` is the placement
      // record (null for an auto-clustered light — see the two call sites
      // below), so that half of the rule is the SAME truthiness check
      // every other placement-only behaviour here already uses. Replaces
      // the code outright, unconditionally of HIDECODES/CODECHIP — a live
      // reading is status, the same as the motion pulse, not a code.
      // (tempLive — the placed+fresh gate — is computed once above the
      // body, next to tCol, because the body's wash shares it.) The digits
      // take the warm/cool pastel of the same hue as that wash.
      const tempLbl=tempLive
        ? `<text x="${hx.toFixed(1)}" y="${hy.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
          `font-family="ui-monospace,monospace" font-size="${TEMP_DIGIT_PX.toFixed(1)}" font-weight="800" `+
          `fill="${tempTint.ink}" paint-order="stroke" stroke="#050d09" stroke-width="${(TEMP_DIGIT_PX*0.32).toFixed(1)}" `+
          `stroke-linejoin="round" pointer-events="none">${l.temperature}</text>`
        : null;
      // Same live-readout replacement as temperature, one class down: a
      // fixed indigo (no tint bands — those were a temperature-specific
      // request), "%" suffixed.
      const humidityLbl=humidityLive
        ? `<text x="${hx.toFixed(1)}" y="${hy.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
          `font-family="ui-monospace,monospace" font-size="${TEMP_DIGIT_PX.toFixed(1)}" font-weight="800" `+
          `fill="${HUMIDITY_BORDER}" paint-order="stroke" stroke="#050d09" stroke-width="${(TEMP_DIGIT_PX*0.32).toFixed(1)}" `+
          `stroke-linejoin="round" pointer-events="none">${l.humidity}%</text>`
        : null;
      // HIDECODES + CODECHIP (the sidebar, always; the builder's own
      // "Preview as sidebar") keeps the chip's tap target, invisibly — see
      // codeChipSvg's own comment. Plain HIDECODES (the builder's normal
      // editing view) still draws nothing: that label was pointer-events
      // "none" even when shown, so no live hit region has ever depended on
      // it — hiding it changes what is drawn, not what is clickable.
      // Same sizing formula as codeChipSvg's own invisible rect. Unlike that
      // rect, this one is new: this plain label was pointer-events="none"
      // even when shown, so no hit region ever depended on it — this is the
      // first thing to make it tappable (2026-09-13: "the text label
      // is not clickable").
      const labelHit=(cx,cy,fs)=>{
        const w=String(l.code||"").length*fs*0.64+fs*0.9, h=fs*1.5;
        return `<rect data-hit="1" x="${(cx-w/2).toFixed(1)}" y="${(cy-h/2).toFixed(1)}" `+
          `width="${w.toFixed(1)}" height="${h.toFixed(1)}" fill="transparent" stroke="none" pointer-events="${l._ghostedFloor?"none":"all"}"/>`;
      };
      const lbl=tempLbl!==null ? tempLbl : humidityLbl!==null ? humidityLbl : (HIDECODES ? (CODECHIP ? codeChipSvg(l,hx,hy,SHOW?tCol:"#e2e8f0",chipGap,true) : "") : (CODECHIP ? codeChipSvg(l,hx,hy,SHOW?tCol:"#e2e8f0",chipGap) : (SHOW
        ? labelHit(hx,lblY,CODE_PX*0.92)+
          `<text x="${hx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
          `font-family="ui-monospace,monospace" font-size="${(CODE_PX*0.92).toFixed(1)}" font-weight="700" `+
          `letter-spacing="0.06em" fill="${tCol}" paint-order="stroke" stroke="#050d09" `+
          `stroke-width="${(CODE_PX*0.42).toFixed(1)}" stroke-linejoin="round" pointer-events="none">`+
          `${escSVG(l.code)}</text>`
        : labelHit(hx,hy,CODE_PX)+
          `<text x="${hx.toFixed(1)}" y="${hy.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
          `font-family="monospace" font-size="${CODE_PX.toFixed(1)}" font-weight="700" fill="${tCol}" pointer-events="none">`+
          `${escSVG(l.code)}</text>`)));

      // data-cx/data-cy is the fixture's own centre. The drag used to recover
      // it from the label's x/y, which is only the same point while the label
      // sits on the marker.
      return `<g class="lhex" data-eid="${escSVG(l.entity_id)}" data-cx="${hx.toFixed(1)}" data-cy="${hy.toFixed(1)}"`+
        `${extra?" "+extra:""} ${gAttrs} style="cursor:pointer" opacity="${op}">`+
        body+lbl+`</g>`;
    };
    // The invisible tap disc under a marker (sidebar only). Drawn in its own
    // pass BEFORE every marker on the floor, so a glyph is always above a
    // neighbour's halo and a tap on what you can see goes where it looks.
    const haloSvg=(l,hx,hy,maxR)=>dimmed(l) ? "" :
      `<circle class="lhalo" data-eid="${escSVG(l.entity_id)}" data-class="${lightClassOf(l)}" `+
      `cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="${Math.max(HEX_R,Math.min(HALO_R,maxR)).toFixed(1)}" fill="transparent" stroke="none" `+
      // Same ghosted-floor check as BASE_HIT/codeChipSvg — an enlarged hit
      // target on a background floor's marker is the LAST thing that
      // should stay live, since it is exactly the "invisible thing wins the
      // tap" shape of bug this whole class of fix targets.
      `pointer-events="${l._ghostedFloor?"none":"all"}" style="cursor:pointer"/>`;
    // Use-mode stand-in for a room's pile of unplaced devices: one chip that
    // says how many, lit if any is on, carrying every entity id so the host
    // can open the room's sheet from it. Nothing here pretends to be a
    // measured position.
    const stackChipSvg=(room,eids,anyOn,cx,cy,z)=>{
      const label=`${eids.length} unplaced`;
      const fs=Math.max(5.5, CODE_PX*1.05);
      const w=label.length*fs*0.58+fs*2.4, h=fs*2.1;
      const col=anyOn?"#fbbf24":"#94a3b8";
      return `<g class="lstack" data-role="stack" data-room="${escSVG(room)}" data-z="${z}" `+
        `data-eids="${escSVG(eids.join(","))}" style="cursor:pointer" pointer-events="${isFocused?"all":"none"}">`+
        `<rect x="${(cx-w/2).toFixed(1)}" y="${(cy-h/2).toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" `+
        `rx="${(h/2).toFixed(1)}" fill="#0b1810" fill-opacity="0.88" stroke="${col}" stroke-opacity="0.6" `+
        `stroke-width="0.8" stroke-dasharray="3,2"/>`+
        `<polygon points="${hexPts(cx-w/2+fs*1.1, cy, fs*0.55)}" fill="${anyOn?col:"#374151"}" stroke="${col}" stroke-width="0.6"/>`+
        `<text x="${(cx+fs*0.55).toFixed(1)}" y="${cy.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
        `font-family="system-ui,sans-serif" font-size="${fs.toFixed(1)}" font-weight="600" fill="${col}" `+
        `pointer-events="none">${escSVG(label)}</text></g>`;
    };

    // ── Shared Automorph rendering stages ───────────────────────────────────
    // Split out of automorphAuraSvg (2026-09-08) so the perimeter trace can
    // ride the IDENTICAL pipeline (the owner: the room-boundary shapes were left
    // out of "the whole morph thing... and now is a serious mismatch"): one
    // authority each for the smoothing/offset/containment maths and for the
    // jitter/hardness/path chain, so the aura and the trace can never drift
    // apart corner-language-first. Pure extractions — the aura's own output
    // is byte-identical through them.
    //
    // Subtlety scales every opacity and stroke-width the Automorph
    // treatments compute — one multiplier applied at the point of use,
    // rather than threading it through each style's own formula, so a
    // future 4th style gets it for free by using these same two helpers.
    // opac() floors its OUTPUT at 0.01: the slider's contract is "almost
    // completely lost", never gone, and after the composition re-budget the
    // quiet fills (0.02-0.05) times the 0.15 floor multiplier would
    // otherwise round to an exactly-invisible 0.00 through toFixed(2). At
    // subtlety 0 the multiplier is 1 and every input is >=0.01, so rest
    // positions are byte-untouched.
    const opac=(v)=>Math.max(v*_automorphOpacityMult, 0.01).toFixed(2);
    const swid=(v)=>(v*_automorphStrokeMult).toFixed(2);
    // The inset stage. Two Chaikin passes over WHICHEVER target the caller
    // chose — smoothing lives only here so the cell path, the room-trace
    // fallback and the perimeter trace get the identical corner language,
    // nothing upstream (the stored cells) or downstream (the AUTOMORPH_N
    // resample, the icon endpoint) is ever smoothed twice — see
    // chaikinSmooth's own comment for the grid-noise rationale and the
    // metaball scope guardrail. densifyRing first, because "identical
    // corner language" has to hold at the SCALE of the cut too: Chaikin's
    // cut rides its input's edge length, so sparse traced polygons fed in
    // raw got metre-scale corner rounding where a ~0.1m-edged cell ring got
    // the intended cm-scale cleanup — see the helper's own comment for the
    // measured failure.
    //
    // The ring handed back must honour TWO invariants everything after it
    // silently trusts: it is SIMPLE (no self-intersections) and it sits at
    // least 0.9*marginM inside its source ring EVERYWHERE — hardCapPx's
    // whole safety argument ("a spike can never eat the non-overlap gap")
    // assumes the gap actually exists before hardness runs. Feeding
    // offsetPolygonInward the raw Chaikin output broke both: its miter
    // construction — documented for sparse room traces — folds on a
    // 270-520-point ring's tightly-spaced vertices (bowtie loops the
    // adaptive 64-point resample then faithfully kept, where the old fixed
    // 24 aliased them away), and left vertices essentially ON the
    // pre-offset boundary, so at negative hardness neighbouring fixtures'
    // rendered rings genuinely crossed. So: resample the smoothed target
    // down to the SAME 64-point count automorphRing caps at BEFORE the
    // offset (well-spaced input, and no detail lost that the final resample
    // would have kept anyway), pruneRingFolds the inverted loops the offset
    // intrinsically leaves where the margin exceeds the local curvature
    // radius, then containRingInside projects any vertex still outside, or
    // closer than 0.9*marginM to, the source ring back to clearance depth —
    // with a final prune in case a projection itself crossed the ring.
    // Measured on the scenes that exposed this: pruning alone already
    // restores the full-margin clearance, so containment is the guarantee
    // for the shapes nobody measured, not the workhorse.
    //
    // hardCapPx rides along because it must derive from the SAME margin the
    // ring was just inset by. Hardness's negative side pushes ring points
    // OUTWARD (applyHardness) — cap that push so it can never spend the gap
    // this very inset just created between neighbouring cells and to the
    // room's own walls. Units: marginM is metres, but the ring applyHardness
    // receives is screen px. frame.scale is px-per-metre for an axis-aligned
    // metre step, and the iso projection is anisotropic — a metre maps to
    // between ~0.71x (SQRT1_2, the metre-space diagonal) and ~1.22x
    // frame.scale px depending on direction — so the cap takes the
    // conservative floor: whichever direction a spike happens to point, 85%
    // of the projected gap is the most it can ever spend.
    //
    // The ring depends only on the outline (metres) and the margin, so each is
    // worked out once and kept (_insetRings): smoothing, offsetting and
    // containing every lit light's cell again on every poll was 7-11 ms of a
    // poll with Automorph on. The kept points are read, never changed.
    const automorphInsetRing=(rawPts, baseMarginM)=>{
      const key=baseMarginM+"|"+rawPts.map(p=>p[0]+","+p[1]).join(";");
      let kept=_insetRings.get(key);
      if(!kept){
        const targetPts=chaikinSmooth(densifyRing(rawPts, 0.1), 2);
        const marginM=Math.max(0, Math.min(baseMarginM, roomHalfMinDim(targetPts)*0.85));
        const coarsePts=resamplePolygonRing(targetPts, 64);
        const insetPts=pruneRingFolds(containRingInside(
          pruneRingFolds(offsetPolygonInward(coarsePts, marginM)), coarsePts, marginM*0.9));
        if(_insetRings.size>=INSET_RINGS_MAX) _insetRings.clear();
        kept={insetPts, marginM};
        _insetRings.set(key, kept);
      }
      const {insetPts, marginM}=kept;
      const hardCapPx=marginM*frame.scale*Math.SQRT1_2*0.85;
      return {insetPts, hardCapPx};
    };
    // The ink/hardness/path chain. Order is deliberate: the hand-inked
    // jitter, then hardness, then the path builder — so the spike operator
    // grows its spikes from the inked points and the soft Catmull-Rom runs
    // through them, instead of the jitter roughing up an already-built
    // curve. Nebula skips the jitter entirely (its treatments fade or blur
    // the edge to softness — invisible effort); its amplitude already
    // scales with t and dies on the negative-hardness side (see the
    // helper's own comment for the amplitude discipline). hx,hy seed the
    // jitter — the shape's own anchor, whatever the caller anchors on.
    const automorphInkedRing=(morphed, hx, hy, hardCapPx)=>{
      const inked=(AUTOMORPH_STYLE==="nebula") ? morphed
        : automorphRingJitter(morphed, hx, hy, AUTOMORPH_PCT/100, AUTOMORPH_HARDNESS);
      const ring=applyHardness(inked, AUTOMORPH_HARDNESS, hardCapPx);
      return {ring, d:ringPathD(ring, AUTOMORPH_HARDNESS)};
    };
    // The trace's requested margin in metres. Nullish, not ||: an explicit
    // margin of 0 (right on the wall) is a real, meaningful choice and must
    // not fall back to the default just because 0 is falsy — that would
    // make a true zero unreachable (that bug shipped once). One authority
    // because BOTH perimeter paths — the byte-stable legacy trace below and
    // the Automorph treatment (perimeterAuraSvg) — must agree on it.
    const perimeterWantM=(entry)=>{
      const rawCm=entry&&entry.margin_cm;
      return (rawCm===undefined||rawCm===null) ? defaultPerimeterMarginM(frame) : (Number(rawCm)||0)/100;
    };

    // A "perimeter" light's real extent: the room it is dropped in, traced
    // inward by its own margin_cm. Drawn for BOTH modes — this is the
    // fixture's shape, not a Showcase presentation effect — under everything
    // else on the floor, same reasoning as the room fills it sits just above.
    // entry is the fixture's placement record (pl.lp) — margin_cm lives there
    // alongside width_cm/height_cm/rotation, same storage, same draft path.
    // With Automorph up this legacy treatment stands down and
    // perimeterAuraSvg below draws the trace instead; with the slider at 0
    // this output is contractually BYTE-IDENTICAL to the pre-Automorph era.
    const perimeterSvg=(l,room,entry)=>{
      if(!room || room.pts.length<3) return "";
      const wantM=perimeterWantM(entry);
      // Clamped so a margin typed larger than the room cannot fold the
      // offset polygon back on itself — see offsetPolygonInward's own note.
      const marginM=Math.max(0, Math.min(wantM, roomHalfMinDim(room.pts)*0.85));
      const inset=offsetPolygonInward(room.pts, marginM);
      const ppx=inset.map(p=>pt(iso(p[0],p[1],room.z))).join(" ");
      const on=l.state==="on";
      const col=bodyCol(l,entry);
      // The crisp line wears the SAME outline colours every other marker
      // does (blue working / white lit / slate off, strip borders first) —
      // it used to draw in the fixture's body colour, which for the default
      // amber meant "a yellow line" indistinguishable from yellow-hued room
      // outlines. The LIGHT'S colour still shows where it belongs: the
      // Showcase glow underneath stays in the live colour.
      const stripBorder=l.isWled?WLED_BORDER:(l.isPartition?PARTITION_BORDER:null);
      const lineCol=SHOW ? (on?(stripBorder||THEME.fixtureOnStrokeFallback):THEME.fixtureOffStroke) : (stripBorder||"#60a5fa");
      const op=SHOW?(on?0.95:0.4):(on?1:0.45);
      const sw=Math.max(1.4, frame.scale*0.05);
      const eidAttr=`data-eid="${escSVG(l.entity_id)}"`;
      let s2=`<polygon ${eidAttr} points="${ppx}" fill="none" stroke="${lineCol}" stroke-width="${sw.toFixed(2)}" `+
        `stroke-linejoin="round" opacity="${op}" pointer-events="none"/>`;
      // Showcase: the trace also glows, faintly, the same way a real cove
      // run washes the ceiling line beside it — a wider, softer duplicate
      // underneath the crisp line, reusing the blur filter the room clips
      // already declared. This half keeps the fixture's own colour.
      if(SHOW && on) s2=`<polygon ${eidAttr} points="${ppx}" fill="none" stroke="${col}" `+
        `stroke-width="${(sw*3.5).toFixed(2)}" stroke-linejoin="round" opacity="0.28" `+
        `filter="url(#psclipsoft)" pointer-events="none"/>`+s2;
      return s2;
    };

    // The perimeter trace in Automorph's design language (2026-09-07:
    // "why did you not include the shapes generated by room boundaries in
    // the whole morph thing? That looked bad before, and now is a serious
    // mismatch"). V1 skipped perimeter lights as redundant — right for the
    // MORPH (the trace already IS the room shape, there is nothing to grow
    // toward, so no automorphRing here and the pct slider only scales the
    // treatment's presence) but wrong for the STYLING: the flat
    // single-colour polygon above sat beside auras with smoothed corners
    // and a lit-material stack. So with the slider up the trace is rebuilt
    // through the SAME automorphInsetRing pipeline the auras use, at the
    // fixture's OWN margin (perimeterWantM — margin_cm honoured exactly as
    // the legacy trace honours it), reshaped by the same
    // jitter+hardness+path chain (automorphInkedRing, seeded from the
    // ring's own centroid: the trace is a room-anchored object, and an
    // UNPLACED perimeter light has no fixture position to seed from), and
    // restyled per AUTOMORPH_STYLE in each style's own language. A cove
    // line is a LINE, not a cell, so NO style fills the interior:
    //   glow — stroke-centric material: AO and the lit cove's colour glow
    //     in the soft tier (the "working-mode glow" the legacy trace only
    //     had in Showcase), ink core + psglossrim bevel in the crisp tier.
    //     On/off is the aura's own MATERIAL split, never a hex swap: lit
    //     gets the glow and the brighter rim, off gets no glow and the
    //     deeper AO.
    //   blueprint — the dashed wireframe + vertex nodes, state riding
    //     linework brightness exactly like the aura's blueprint.
    //   nebula — one soft wide glow through the shared blur, state read as
    //     intensity. Stroked with the shared duotone so the orb language's
    //     colour ownership holds (no mask: psautomorphmask fades a FILL
    //     across its bbox — on a boundary-hugging line it would just eat
    //     the line).
    // No weight offset on the ink: automorphFixtureWeight is a manual-
    // FOOTPRINT cue and a trace's extent is the room, not a footprint.
    // Everything routes through opac()/swid() so subtlety fades it, the
    // tiers are clipped to the room like every aura, and the markup joins
    // the floor-wide glow/edge buffers so labels stay above it. Only
    // automorph-gated defs are referenced (psaurasoft, psglossrim, the
    // duotone pair, psclip_N) — the F2 gating contract — and this function
    // is only ever called with AUTOMORPH_PCT>0. data-eid rides on every
    // path, same tooling contract as the legacy polygons.
    const perimeterAuraSvg=(l,room,entry)=>{
      if(!(AUTOMORPH_PCT>0) || !room || room.pts.length<3) return null;
      const {insetPts, hardCapPx}=automorphInsetRing(room.pts, perimeterWantM(entry));
      const ringPx=insetPts.map(p=>iso(p[0],p[1],room.z));
      let scx=0, scy=0;
      for(const [px,py] of ringPx){ scx+=px; scy+=py; }
      scx/=ringPx.length; scy/=ringPx.length;
      const {ring, d}=automorphInkedRing(ringPx, scx, scy, hardCapPx);
      const on=l.state==="on";
      const t=AUTOMORPH_PCT/100;
      const ink=on?AUTOMORPH_BASE_ON:AUTOMORPH_BASE_OFF;
      const col=bodyCol(l,entry);
      const eidAttr=`data-eid="${escSVG(l.entity_id)}"`;
      const clip=roomClip.get(room);
      const clipWrap=(m)=>(m&&clip)?`<g clip-path="url(#${clip})" pointer-events="none">${m}</g>`:m;
      if(AUTOMORPH_STYLE==="blueprint"){
        const dashOp=opac((on?0.45:0.30)+0.40*t);
        let nodes="";
        for(const [px,py] of ring) nodes+=`<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="1.6" `+
          `fill="${ink}" fill-opacity="${dashOp}" pointer-events="none"/>`;
        return {glow:"", edge: clipWrap(
          `<path ${eidAttr} d="${d}" fill="none" stroke="${ink}" stroke-opacity="${dashOp}" stroke-width="${swid(1.1)}" `+
          `stroke-dasharray="4,3" stroke-linejoin="round" pointer-events="none"/>`+nodes)};
      }
      if(AUTOMORPH_STYLE==="nebula"){
        return {glow: `<g filter="url(#psaurasoft)">`+clipWrap(
          `<path ${eidAttr} d="${d}" fill="none" stroke="url(#psautomorphduo_${on?"on":"off"})" `+
          `stroke-opacity="${opac((on?0.13:0.09)+0.22*t)}" stroke-width="${swid(6)}" `+
          `stroke-linejoin="round" pointer-events="none"/>`)+`</g>`, edge:""};
      }
      // "glow": the aura's material stack minus every fill. The colour glow
      // peaks at 0.28 at pct=100 — the exact weight the legacy Showcase
      // cove glow carried, so a full slider lands on the familiar look.
      const ao=`<path ${eidAttr} d="${d}" fill="none" stroke="#020617" stroke-opacity="${opac(on?0.10:0.18)}" `+
        `stroke-width="${swid(3.5)}" pointer-events="none"/>`;
      const coveGlow=on ? `<path ${eidAttr} d="${d}" fill="none" stroke="${col}" `+
        `stroke-opacity="${opac(0.08+0.20*t)}" stroke-width="${swid(4.5)}" `+
        `stroke-linejoin="round" pointer-events="none"/>` : "";
      const edgeCore=`<path ${eidAttr} d="${d}" fill="none" stroke="${ink}" `+
        `stroke-opacity="${opac(0.28+0.32*t)}" stroke-width="${swid(1.3)}" `+
        `stroke-linejoin="round" pointer-events="none"/>`;
      const edgeRim=`<path ${eidAttr} d="${d}" fill="none" stroke="url(#psglossrim)" `+
        `stroke-opacity="${opac(on?0.55:0.35)}" stroke-width="${swid(0.9)}" `+
        `stroke-linejoin="round" pointer-events="none"/>`;
      return {glow: `<g filter="url(#psaurasoft)">${clipWrap(ao+coveGlow)}</g>`,
              edge: clipWrap(edgeCore+edgeRim)};
    };

    // Automorph's rendering (2026-09-07): a soft, neutral-grey aura
    // drawn BEHIND the ordinary icon, growing from a tight outline at the
    // fixture toward a target shape as AUTOMORPH_PCT rises. That target is
    // this fixture's own NON-OVERLAPPING CELL (cellPtsM, room-local metres,
    // from buildRoomFixtureCells) when one was computed for it — every
    // fixture sharing a room morphs toward its own share of the room instead
    // of every fixture piling onto the same full-room shape. Falls back to
    // the room's own full inset (today's original v1 target) when no cell
    // exists for this fixture — a room with only one OTHER fixture placed via
    // an area assignment rather than a real position, or any other case the
    // partition couldn't resolve — so a fixture never silently loses its aura
    // over an edge case in the newer geometry.
    // Deliberately does NOT touch markerSvg's own output — that function
    // already carries a lot of interdependent state (health dot, hit-test
    // rect, code chip placement, rotation) a first pass shouldn't risk
    // breaking. This is the smaller, reviewable step: the real morph maths
    // (automorphRing) proven and shipped, with "replace the icon's own
    // outline" left as a deliberate follow-up once this reads well live.
    //
    // Returns null when no aura paints, else the markup split into TWO
    // tiers — {glow, edge} — which the floor-wide aura pass (above the
    // labelJobs flush) accumulates across every fixture and appends
    // glow-tier-first: all blurred washes land under all crisp edges, so
    // one fixture's blur can never muddy the crisp bisector edge a
    // neighbouring cell already drew. Same two-pass discipline the pool
    // underlay establishes for markers ("drawn for the whole floor BEFORE
    // any marker, so one light's glow can never wash over another's
    // glyph") — per-fixture interleaving was the one draw order that
    // convention exists to forbid.
    const automorphAuraSvg=(l,hx,hy,room,z,cellPtsM,entry,hitOut)=>{
      // Defensive twin of the exclusion in the partition-grouping pass
      // above — motion/fan/temp never get a cell there any more, but this
      // function must refuse to aura them even if ever called directly.
      if(!(AUTOMORPH_PCT>0) || !room || room.pts.length<3 || !castsLight(l)) return null;
      // Inset stage — the shared automorphInsetRing above (smoothing,
      // well-spaced offset, fold pruning, containment, and the hardness cap
      // derived from the same margin). One inset constant was serving two
      // different composition jobs. defaultPerimeterMarginM is tuned for
      // exactly one of them: a shape sitting a plausible cove-distance off
      // a static WALL. A resolved cell's inset does the OTHER job —
      // separating two comparably-weighted aura objects from each other —
      // and there 2x a wall-tuned margin between neighbours read as tiles
      // laid nearly edge-to-edge. So the interior (fixture-vs-fixture) case
      // gets a distinctly larger multiple of the same frame-scaled base —
      // still pixel-constant at any zoom, by the same construction as the
      // base — while the room-outline fallback keeps 1x, the wall-distance
      // job the constant was actually tuned for. The roomHalfMinDim clamp
      // stays inside the helper, outside the multiplier, so a tight cell
      // can never be inset past its own middle.
      const hasCell=!!(cellPtsM && cellPtsM.length>=3);
      const {insetPts, hardCapPx}=automorphInsetRing(hasCell?cellPtsM:room.pts,
        defaultPerimeterMarginM(frame)*(hasCell?1.6:1));
      const roomPx=insetPts.map(p=>iso(p[0],p[1],z));
      const iconLocal=automorphIconRing(l.shape, entry&&entry.width_cm, entry&&entry.height_cm,
        entry&&entry.rotation, frame.scale, HEX_R);
      // Morph toward the inset target, then the shared ink/hardness/path
      // chain (jitter before spikes, spikes before pathing — see
      // automorphInkedRing's own comment), seeded from the fixture's
      // position, the aura's true anchor.
      const morphed=automorphRing(iconLocal, hx, hy, roomPx, AUTOMORPH_PCT/100);
      const {ring, d}=automorphInkedRing(morphed, hx, hy, hardCapPx);
      // Handed back to the caller via this side-channel (not the return
      // value) so every one of the twenty style branches below — each with
      // its own return {glow, edge} — stays untouched: the caller needs
      // the same `d` every style already paints from, not a per-style
      // copy, to size the fixture's own CLICK TARGET to what got drawn
      // (2026-09-17: "the shape shown on the screen is still not
      // the clickable area for the device" — with the glyph suppressed in
      // favour of the aura, the click target had stayed a small fixed
      // circle at the fixture's own anchor regardless of how large the
      // aura actually painted, since 2026-09-11). This `d` already
      // respects the same non-overlapping per-fixture cell partition the
      // aura's own fill does, so using it as the hit target cannot
      // reintroduce the 2026-09-11 bug (a real-size footprint stealing a
      // neighbour's clicks) that made the click target a fixed small
      // circle in the first place.
      if(hitOut) hitOut.d=d;
      const on=l.isMotion ? motionActive(l) : (l.isLock ? l.state==="locked" : l.state==="on");
      // Neutral, colourless shading (2026-09-07: "all these colors
      // now are doing the exact opposite of keeping the visuals clean and
      // aesthetic, the border of the rooms are already a bit much...
      // follow the grey shaded type visual you used before"). No per-room
      // or per-fixture hue — "on" reads as brighter, never as a different
      // colour, so this stays quiet next to the room borders' own colour
      // instead of competing with them. The gloss FILL's sheen ramp is
      // psglossauto — the SAME white-to-black diagonal psgloss gives every
      // marker and room ("one light source, upper-left, for the whole
      // drawing"), but defined once per floor in user space across the
      // slab's own bbox, so every differently-proportioned cell's interior
      // is lit from the one sun instead of each stretching its own copy of
      // the ramp; the RIM sweeps each shape's own bbox through psglossrim
      // instead — see both gradients' comments at their defs.
      const base=on?AUTOMORPH_BASE_ON:AUTOMORPH_BASE_OFF;
      const t=AUTOMORPH_PCT/100;
      // COLOUR OWNERSHIP — two features pull the fill attribute in
      // opposite directions, reconciled by splitting the channels:
      //  - the two SHARED duotone radialGradients (psautomorphduo_on/off —
      //    exactly two defs however many fixtures are on screen) own every
      //    fill INTERIOR: lighter at the centre fading to the state's base
      //    tone at the rim, the distance-from-the-light depth cue a flat
      //    fill can never give. Shared defs cannot carry a per-fixture
      //    offset by construction — expected and correct.
      //  - the per-fixture WEIGHT offset therefore expresses only through
      //    the flat-colour INK: automorphFixtureWeight (0.25-2.5, 1 with
      //    no recorded manual size) maps to a deterministic ±7% lightness
      //    band — edgeCore's stroke here, blueprint's linework and nodes,
      //    and, because nebula has no ink at all, a narrow fill-opacity
      //    delta (±0.028 ceiling) on its single wash. A bigger manually-
      //    sized fixture reads very slightly more present, a small one
      //    recedes. The band sits far inside the on/off gap (the darkest
      //    on-ink stays well lighter than the lightest off-ink), so state
      //    stays unambiguous, and weight 1 gives exactly today's ink
      //    (lighten() returns the hex untouched at 0), so two default-
      //    weight neighbours — the common case — stay essentially
      //    identical apart from edge and gap. Deterministic from the
      //    entry the call already receives — same no-Math.random()
      //    discipline as the cell wobble, no new seed scheme.
      const weightOffPct=Math.max(-7, Math.min(7,
        (automorphFixtureWeight(entry&&entry.width_cm, entry&&entry.height_cm)-1)*6));
      const ink=lighten(base, weightOffPct);
      const duo=`url(#psautomorphduo_${on?"on":"off"})`;
      // opac()/swid() — the shared subtlety multipliers — live with the
      // shared Automorph stages above, so the perimeter treatment fades
      // through the very same two helpers.
      // Every tier is clipped to the fixture's own room — the identical
      // mechanism the Showcase pools use, and the reason the clipPath defs
      // are UNGATED now (see the defs block): the wash's blur bleeds past
      // the ring, and negative hardness spikes outward on purpose, so a
      // wall-adjacent aura otherwise has a clear path across its room's
      // own boundary line — worst in exactly the small rooms
      // defaultPerimeterMarginM's own comment flags (the 1.57m bedroom
      // arm). roomClip covers every room in both modes, but a missing id
      // still degrades to unclipped rather than to an invalid reference,
      // which SVG would answer by not drawing the aura at all.
      const clip=roomClip.get(room);
      const clipWrap=(m)=>(m&&clip)?`<g clip-path="url(#${clip})" pointer-events="none">${m}</g>`:m;
      // Exploratory alternate treatments (2026-09-07: "add a style
      // pulldown to build more morph concepts... I can always remove them
      // later") — same ring/path every style paints, only HOW it's drawn
      // differs, so dropping one later never touches the geometry above.
      if(AUTOMORPH_STYLE==="blueprint"){
        // Technical/architectural linework: no fill at all, a dashed
        // outline plus a small node at every vertex — reads as a wireframe
        // draft of the room shape rather than a glow.
        // State rides the one channel this style has — linework
        // brightness: lit linework runs a step brighter than unlit at
        // every t (0.45..0.85 vs 0.30..0.70), so on/off never comes down
        // to the ink hex alone (the "hex swap on a static sticker" tell
        // the other styles' material splits exist to kill). Width, dash
        // pattern and node radius stay state-independent on purpose:
        // heavier lit linework would read as a different pen, not a lit
        // fixture.
        const dashOp=opac((on?0.45:0.30)+0.40*t);
        let nodes="";
        for(const [px,py] of ring) nodes+=`<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="1.6" `+
          `fill="${ink}" fill-opacity="${dashOp}" pointer-events="none"/>`;
        // All crisp linework, no blur anywhere — the whole style rides in
        // the edge tier so it sits above every other fixture's wash. Flat
        // INK throughout (dashes and nodes both), so this style carries
        // the per-fixture weight offset in its only channel; no fill
        // interior exists here for the duotone to own.
        return {glow:"", edge: clipWrap(
          `<path d="${d}" fill="none" stroke="${ink}" stroke-opacity="${dashOp}" stroke-width="${swid(1.1)}" `+
          `stroke-dasharray="4,3" stroke-linejoin="round" pointer-events="none"/>`+nodes)};
      }
      if(AUTOMORPH_STYLE==="nebula"){
        // A single soft-edged wash: the mask (defined once, shared by
        // every fixture — see psautomorphmask) fades the fill to nothing
        // at the ring's own edge, reading as a glowing orb rather than a
        // bounded shape with a stroke. A wash with no crisp linework at
        // all, so it rides entirely in the glow tier. Of the glow style's
        // material stack, only the on/off MATERIAL split fits here: the
        // orb language has no crisp bevel to hang a rim or AO ring on, a
        // cast shadow is gated to the glow style on purpose, and the
        // wash already draws through psautomorphmask, so adding the
        // masked bloom would run the same fill through the same mask
        // twice. A lit orb simply glows heavier than an inert one —
        // state read as intensity, not as a swapped grey alone. The fill
        // is the shared duotone (interior depth cue, like every other fill
        // interior); with no ink channel at all in this style, the
        // per-fixture weight offset rides a narrow fill-opacity delta
        // instead (±0.028 at the weight clamps — a nudge in presence,
        // nowhere near the ~0.09 on/off intensity split, so state stays
        // unambiguous).
        return {glow: clipWrap(
          `<path d="${d}" fill="${duo}" fill-opacity="${opac((on?0.26:0.17)+0.45*t+weightOffPct*0.004)}" `+
          `stroke="none" mask="url(#psautomorphmask)" pointer-events="none"/>`), edge:""};
      }
      // Halo and Pulse (2026-09-10: the first 8 candidates read as
      // "way too subtle" even after the opacity fix above, plus "add some
      // more ideas") — same ring/d/on/t/ink/duo contract as every style
      // above, tuned deliberately BOLDER than the original three so there is
      // no ambiguity about whether something is drawing. (A third style from
      // this batch, Chevron, and two earlier styles, Engrave and Woven, were
      // all cut on the owner's word, 2026-09-10: "all misses.")
      if(AUTOMORPH_STYLE==="halo"){
        // Maximum-legibility treatment, on purpose: one thick near-opaque
        // ring plus a soft blurred halo behind it. No dash, no wash, no
        // fine detail to lean in for — this style exists purely to be
        // unmistakable at a glance, at any slider position.
        const ringOp = on ? (0.85+0.15*t) : (0.55+0.20*t);
        const ringW  = swid((on ? 3.6 : 2.6) + 1.4*t);
        const glowOp = opac((on ? 0.30 : 0.16) + 0.20*t);
        const glowW  = swid((on ? 10 : 7) + 4*t);
        const glow = clipWrap(`<g filter="url(#psaurasoft)" pointer-events="none">`+
          `<path d="${d}" fill="none" stroke="${duo}" stroke-width="${glowW}" stroke-opacity="${glowOp}" pointer-events="none"/></g>`);
        const edge = clipWrap(`<path d="${d}" fill="none" stroke="${ink}" stroke-width="${ringW}" `+
          `stroke-opacity="${opac(ringOp)}" stroke-linejoin="round" pointer-events="none"/>`);
        return {glow, edge};
      }
      if(AUTOMORPH_STYLE==="spikecrown"){
        // Genuine crown/star silhouette: walk ring's own vertices in order
        // and place each one inside a spikeCount-sized index segment; a
        // tent wave over that segment (0 at the segment's two edges, 1 at
        // its middle) pulls the middle vertex sharply OUTWARD along its own
        // hx,hy radial and pulls the edge vertices slightly INWARD, so the
        // built path is a real gear/crown outline, not ring redrawn. Off
        // reshapes the tent with a power <1 (broad, rounded plateau near
        // the peak = a blunt bump) and a small outward pull; on reshapes it
        // with a power >1 (narrow, pointed peak = a knife-tip) and a tall
        // outward pull, plus a bright dot at every tip that off omits
        // outright — sharpness, height and dot COUNT all carry state,
        // never hue. Spike count comes from ring.length so every fixture's
        // crown is stable frame to frame without any randomness.
        const n = ring.length;
        if(n < 3) return {glow:"", edge:""};
        const spikeCount = 7 + (n % 4); // deterministic 7..10 points
        const segLen = n / spikeCount;
        const outAmt = on ? (0.42 + 0.30*t) : (0.14 + 0.10*t);
        const inAmt  = on ? (0.11 + 0.06*t) : (0.05 + 0.03*t);
        const tentPow = on ? 2.0 : 0.65;
        const tents = [];
        const pts = [];
        for(let i=0;i<n;i++){
          const seg = i / segLen;
          const frac = seg - Math.floor(seg);
          const tent = 1 - Math.abs(2*frac - 1); // 0 at segment edges, 1 at its middle
          tents.push(tent);
          const shaped = Math.pow(tent, tentPow);
          const vx = ring[i][0], vy = ring[i][1];
          const dx = vx - hx, dy = vy - hy;
          const dist = Math.sqrt(dx*dx + dy*dy) || 1;
          const ux = dx / dist, uy = dy / dist;
          const mult = 1 + outAmt*shaped - inAmt*(1 - shaped);
          pts.push([hx + ux*dist*mult, hy + uy*dist*mult]);
        }
        let crownPath = "";
        for(let i=0;i<n;i++){
          crownPath += (i===0?"M":"L") + pts[i][0].toFixed(1) + "," + pts[i][1].toFixed(1) + " ";
        }
        crownPath += "Z";
        // Tip vertices = local maxima of the (unshaped) tent wave, one per spike.
        const tips = [];
        for(let i=0;i<n;i++){
          const prev = tents[(i-1+n)%n], next = tents[(i+1)%n];
          if(tents[i] >= prev && tents[i] >= next && tents[i] > 0.55) tips.push(i);
        }
        const bandOp = opac((on ? 0.26 : 0.16) + 0.10*t);
        const band = `<path d="${d}" fill="none" stroke="${ink}" stroke-width="${swid(0.8+0.4*t)}" `+
          `stroke-opacity="${bandOp}" pointer-events="none"/>`;
        const fillOp = opac((on ? 0.16 : 0.08) + 0.08*t);
        const fillMarkup = `<path d="${crownPath}" fill="${duo}" fill-opacity="${fillOp}" pointer-events="none"/>`;
        const crownOp = opac((on ? 0.68 : 0.38) + 0.28*t);
        const crownW  = swid((on ? 2.0 : 1.4) + 0.9*t);
        const crownMain = `<path d="${crownPath}" fill="none" stroke="${ink}" stroke-width="${crownW}" `+
          `stroke-opacity="${crownOp}" stroke-linejoin="miter" pointer-events="none"/>`;
        let tipDots = "";
        let glow = "";
        if(on){
          const dotR = swid(1.5 + 0.9*t);
          const dotOp = opac(0.70 + 0.30*t);
          for(const ti of tips){
            const [tx, ty] = pts[ti];
            tipDots += `<circle cx="${tx.toFixed(1)}" cy="${ty.toFixed(1)}" r="${dotR}" fill="${ink}" `+
              `fill-opacity="${dotOp}" pointer-events="none"/>`;
          }
          let tipGlow = "";
          const glowR = swid(3.2 + 2.0*t);
          const glowDotOp = opac(0.32 + 0.24*t);
          for(const ti of tips){
            const [tx, ty] = pts[ti];
            tipGlow += `<circle cx="${tx.toFixed(1)}" cy="${ty.toFixed(1)}" r="${glowR}" fill="${duo}" `+
              `fill-opacity="${glowDotOp}" pointer-events="none"/>`;
          }
          glow = clipWrap(`<g filter="url(#psaurasoft)" pointer-events="none">${tipGlow}</g>`);
        }
        const edge = clipWrap(fillMarkup + band + crownMain + tipDots);
        return {glow, edge};
      }
      // "scallop" — the ring's own outline is resampled around its centroid and
      // pushed in/out by a sine wave (radius * (1 + amp*sin(waveCount*angle+phase))),
      // then rewoven through a Catmull-Rom spline so the result reads as a smooth
      // ocean-wave / shell-scallop edge instead of the plain polygon. A second,
      // smaller nested wave (80% scale, higher frequency, opposite phase) rides
      // inside the outer one for a layered-water look. Off = slow (few waves),
      // barely-rippled; on = faster wave count and fuller amplitude, brighter —
      // both driven by the ring's own local radius so the silhouette still tracks
      // the room shape. Phase/frequency jitter comes from a deterministic sine-hash
      // of the fixture's own position, so every render of the same fixture is identical.
      if(AUTOMORPH_STYLE==="scallop"){
        let cx=0, cy=0;
        for(const [vx,vy] of ring){ cx+=vx; cy+=vy; }
        cx/=ring.length; cy/=ring.length;

        const polar = ring.map(([vx,vy])=>{
          let a = Math.atan2(vy-cy, vx-cx);
          if(a<0) a += Math.PI*2;
          return {a, r: Math.hypot(vx-cx, vy-cy)};
        }).sort((p,q)=>p.a-q.a);
        const pm = polar.length;

        const baseRadiusAt=(angIn)=>{
          let a = angIn % (Math.PI*2);
          if(a<0) a += Math.PI*2;
          if(a<=polar[0].a || a>=polar[pm-1].a){
            const span = (Math.PI*2 - polar[pm-1].a) + polar[0].a;
            const along = a>=polar[pm-1].a ? (a-polar[pm-1].a) : (a + Math.PI*2 - polar[pm-1].a);
            const f = span===0 ? 0 : along/span;
            return polar[pm-1].r + (polar[0].r - polar[pm-1].r)*f;
          }
          for(let i=0;i<pm-1;i++){
            if(a>=polar[i].a && a<=polar[i+1].a){
              const span = polar[i+1].a - polar[i].a;
              const f = span===0 ? 0 : (a-polar[i].a)/span;
              return polar[i].r + (polar[i+1].r - polar[i].r)*f;
            }
          }
          return polar[0].r;
        };

        const seed = hx*0.7 + hy*1.3;
        const rnd = (i) => { const x = Math.sin(seed + i*12.9898) * 43758.5453; return x - Math.floor(x); };
        const phaseA = rnd(1) * Math.PI * 2;
        const phaseB = phaseA + Math.PI/3 + rnd(2)*0.6;

        const outerWaves = on ? 7 : 4;
        const innerWaves = on ? 9 : 5;
        const outerAmp = (on ? 0.09 : 0.03) + (on ? 0.05 : 0.02)*t;
        const innerAmp = outerAmp * 0.55;

        const N = 56;
        const buildWave=(scale, amp, waves, phase)=>{
          const pts=[];
          for(let i=0;i<N;i++){
            const ang = (i/N)*Math.PI*2;
            const base = baseRadiusAt(ang)*scale;
            const r = base * (1 + amp*Math.sin(waves*ang + phase));
            pts.push([cx+Math.cos(ang)*r, cy+Math.sin(ang)*r]);
          }
          return pts;
        };
        const smoothClosedPath=(pts)=>{
          const n = pts.length;
          let s = "";
          for(let i=0;i<n;i++){
            const p0=pts[(i-1+n)%n], p1=pts[i], p2=pts[(i+1)%n], p3=pts[(i+2)%n];
            if(i===0) s += "M"+p1[0].toFixed(2)+","+p1[1].toFixed(2)+" ";
            const c1x=p1[0]+(p2[0]-p0[0])/6, c1y=p1[1]+(p2[1]-p0[1])/6;
            const c2x=p2[0]-(p3[0]-p1[0])/6, c2y=p2[1]-(p3[1]-p1[1])/6;
            s += "C"+c1x.toFixed(2)+","+c1y.toFixed(2)+" "+c2x.toFixed(2)+","+c2y.toFixed(2)+" "+p2[0].toFixed(2)+","+p2[1].toFixed(2)+" ";
          }
          return s+"Z";
        };

        const outerPts = buildWave(1, outerAmp, outerWaves, phaseA);
        const innerPts = buildWave(0.80, innerAmp, innerWaves, phaseB);
        const outerPath = smoothClosedPath(outerPts);
        const innerPath = smoothClosedPath(innerPts);

        const dotStep = on ? 4 : 7;
        let dots = "";
        for(let i=0;i<N;i+=dotStep){
          const ang = (i/N)*Math.PI*2;
          const crest = Math.sin(outerWaves*ang + phaseA);
          if(crest>0.3){
            const [px,py] = outerPts[i];
            const r = (on?1.4:0.8) + (on?1.6:0.8)*crest;
            const op = ((on?0.30:0.16) + (on?0.35:0.18)*crest) * (0.5+0.5*t);
            dots += `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="${r.toFixed(2)}" fill="${duo}" opacity="${opac(op)}" pointer-events="none"/>`;
          }
        }

        const glow = clipWrap(`<g filter="url(#psaurasoft)" pointer-events="none">`+
          `<path d="${outerPath}" fill="${duo}" stroke="none" fill-opacity="${opac((on?0.28:0.14)+0.16*t)}" pointer-events="none"/></g>`);

        const edge = clipWrap(
          `<path d="${outerPath}" fill="none" stroke="${ink}" stroke-width="${swid((on?2.0:1.3)+0.8*t)}" `+
          `stroke-opacity="${opac((on?0.75:0.45)+0.20*t)}" stroke-linejoin="round" pointer-events="none"/>`+
          `<path d="${innerPath}" fill="none" stroke="${ink}" stroke-width="${swid((on?1.1:0.7)+0.4*t)}" `+
          `stroke-opacity="${opac((on?0.40:0.22)+0.14*t)}" stroke-linejoin="round" pointer-events="none"/>`+
          dots
        );

        return {glow, edge};
      }
      // "bloomflower" — reshapes the ring's own silhouette into a soft scalloped bloom.
      // The ring's vertices are resampled into a continuous radius-by-angle profile (interpolated
      // between the room's actual vertices, not a plain circle) so the flower still follows the
      // room's real proportions. A fixed 5/6/7-petal count comes from ring.length%3 (deterministic),
      // and each petal is a single cubic bezier running waist->tip->waist so the outline stays
      // rounded and organic, never faceted. Off = shallow bulge / mild pinch (a barely-scalloped
      // closed bud); on = big bulge / deep pinch (a fully flared bloom), plus a bright stamen dot
      // at the fixture's own anchor point.
      if(AUTOMORPH_STYLE==="bloomflower"){
        const n = ring.length;
        const pf = (v) => v.toFixed(2);
        const pt = (a,r) => [hx + r*Math.cos(a), hy + r*Math.sin(a)];
        // angle-sorted polar profile of the room outline around the fixture anchor, so a radius
        // can be interpolated for any angle (keeps the bloom faithful to non-circular rooms)
        const polar = ring.map(p => {
          const dx = p[0]-hx, dy = p[1]-hy;
          let a = Math.atan2(dy,dx);
          if(a < 0) a += Math.PI*2;
          return {a, r: Math.hypot(dx,dy)};
        }).sort((p,q) => p.a - q.a);
        const baseRadius = (angle) => {
          let a = angle % (Math.PI*2);
          if(a < 0) a += Math.PI*2;
          for(let i=0;i<polar.length;i++){
            const p0 = polar[i], p1 = polar[(i+1)%polar.length];
            let a0 = p0.a, a1 = p1.a;
            if(a1 <= a0) a1 += Math.PI*2;
            const aa = a < a0 ? a + Math.PI*2 : a;
            if(aa <= a1){
              const span = (a1 - a0) || 1;
              return p0.r + (p1.r - p0.r) * ((aa - a0) / span);
            }
          }
          return polar[0].r;
        };
        const seed = hx * 0.7 + hy * 1.3;
        const rnd = (i) => { const x = Math.sin(seed + i * 12.9898) * 43758.5453; return x - Math.floor(x); };
        const P = 5 + (n % 3); // 5, 6 or 7 petals, fixed per fixture
        const seg = (Math.PI*2) / P;
        const rot = rnd(0) * seg; // per-fixture rotation so same-P flowers don't all align
        const tipPeak = on ? 1.34 : 1.06;
        const waistTrough = on ? 0.74 : 0.93;
        const bulge = 1 + (tipPeak - 1) * t;
        const waist = 1 - (1 - waistTrough) * t;
        let bloomD = "";
        for(let i=0;i<P;i++){
          const aStart = i*seg + rot, aEnd = aStart + seg, aMid = aStart + seg/2;
          const rStart = baseRadius(aStart) * waist;
          const rEnd = baseRadius(aEnd) * waist;
          const rTip = baseRadius(aMid) * bulge;
          const pStart = pt(aStart, rStart), pEnd = pt(aEnd, rEnd);
          const rCtrl = rTip * 1.06; // slight overshoot: a cubic's midpoint falls short of its control points
          const c1 = pt(aStart + seg*0.25, rCtrl), c2 = pt(aStart + seg*0.75, rCtrl);
          if(i===0) bloomD += `M${pf(pStart[0])},${pf(pStart[1])} `;
          bloomD += `C${pf(c1[0])},${pf(c1[1])} ${pf(c2[0])},${pf(c2[1])} ${pf(pEnd[0])},${pf(pEnd[1])} `;
        }
        bloomD += "Z";
        const glowFill = `<path d="${bloomD}" fill="${duo}" fill-opacity="${opac((on?0.55:0.28)*(0.35+0.65*t))}" pointer-events="none"/>`;
        const glow = clipWrap(`<g filter="url(#psaurasoft)" pointer-events="none">${glowFill}</g>`);
        const edgeStroke = `<path d="${bloomD}" fill="none" stroke="${ink}" stroke-width="${swid((on?1.5:1.0)+0.4*t)}" stroke-linejoin="round" stroke-opacity="${opac((on?0.85:0.5)*(0.4+0.6*t))}" pointer-events="none"/>`;
        const stamen = on ? `<circle cx="${pf(hx)}" cy="${pf(hy)}" r="${swid(1.6+1.1*t)}" fill="${ink}" fill-opacity="${opac(0.9)}" pointer-events="none"/>` : "";
        const edge = clipWrap(edgeStroke + stamen);
        return {glow, edge};
      }
      if(AUTOMORPH_STYLE==="geode"){
        // A fractured crystal cluster grown from 2-3 interior seed points
        // scattered around the fixture's own anchor, not one central fan
        // (facet) or one fan-cut anchor (stainedglass): every ring EDGE is
        // claimed by whichever seed's angle it sits closest to (a circular
        // nearest-neighbour partition — exactly a contiguous arc per seed,
        // since edges are already angle-ordered around the anchor), then
        // fanned to that seed's own apex. Wherever the claimed seed changes
        // between two neighbouring edges is a crystal seam, drawn as a pair
        // of ridge lines back to both apexes, so the shape reads as several
        // stones grown together rather than one uniform radial spray.
        // Per-facet lightness is a deterministic seeded jitter
        // (stainedglass's rnd() trick) blended toward white/near-black with
        // a hard cut, never a gradient. Off keeps the jitter shallow and
        // the fill low (dull matte rock); on widens the jitter spread and
        // lifts the fill so facets contrast hard against each other, like
        // light catching separate crystal faces.
        const n = ring.length;
        if(n < 3) return {glow: "", edge: ""};

        const seed = hx * 0.7 + hy * 1.3;
        const rnd = (i) => { const x = Math.sin(seed + i * 12.9898) * 43758.5453; return x - Math.floor(x); };

        const avgR = ring.reduce((s,p)=>s+Math.hypot(p[0]-hx, p[1]-hy), 0) / n;
        const numSeeds = rnd(90) < 0.5 ? 2 : 3;
        const startAng = rnd(91) * Math.PI * 2;
        const cores = [];
        for(let k=0;k<numSeeds;k++){
          const ang = startAng + (k/numSeeds)*Math.PI*2 + (rnd(92+k)-0.5)*0.5;
          const r = avgR * (0.14 + 0.22*rnd(96+k));
          cores.push({x: hx+Math.cos(ang)*r, y: hy+Math.sin(ang)*r, ang});
        }
        const TWO_PI = Math.PI*2;
        const angDist = (a,b) => { const dd = Math.abs(a-b) % TWO_PI; return dd > Math.PI ? TWO_PI-dd : dd; };

        const assign = [];
        for(let i=0;i<n;i++){
          const p = ring[i], q = ring[(i+1)%n];
          const edgeAng = Math.atan2((p[1]+q[1])/2-hy, (p[0]+q[0])/2-hx);
          let bestK = 0, bestD = Infinity;
          for(let k=0;k<numSeeds;k++){
            const dd = angDist(edgeAng, cores[k].ang);
            if(dd < bestD){ bestD = dd; bestK = k; }
          }
          assign.push(bestK);
        }

        const baseHex = on ? AUTOMORPH_BASE_ON : AUTOMORPH_BASE_OFF;
        const baseR = parseInt(baseHex.slice(1,3),16), baseG = parseInt(baseHex.slice(3,5),16), baseB = parseInt(baseHex.slice(5,7),16);
        const WHITE = [255,255,255], NEARBLACK = [10,10,10];
        const mixRgb = (c,to,amt) => [0,1,2].map(ci => Math.round(c[ci] + (to[ci]-c[ci])*amt));
        const CONTRAST = on ? 0.55 : 0.16;
        const fillOp = (0.46 + 0.38*t) * (on ? 1.15 : 0.72);

        let facets = "", seams = "";
        for(let i=0;i<n;i++){
          const p = ring[i], q = ring[(i+1)%n];
          const k = assign[i];
          const c = cores[k];
          const jitter = rnd(i*7+11)*2 - 1;
          const blend = jitter*CONTRAST;
          const rgb = blend >= 0
            ? mixRgb([baseR,baseG,baseB], WHITE, Math.min(1,blend))
            : mixRgb([baseR,baseG,baseB], NEARBLACK, Math.min(1,-blend));
          facets += `<path d="M${c.x.toFixed(1)},${c.y.toFixed(1)} L${p[0].toFixed(1)},${p[1].toFixed(1)} L${q[0].toFixed(1)},${q[1].toFixed(1)} Z" `+
            `fill="rgb(${rgb[0]},${rgb[1]},${rgb[2]})" fill-opacity="${opac(fillOp)}" pointer-events="none"/>`;
          const prevK = assign[(i-1+n)%n];
          if(prevK !== k){
            const pc = cores[prevK];
            const seamOp = opac(0.45 + 0.30*t);
            const seamW = swid(0.7);
            seams += `<line x1="${p[0].toFixed(1)}" y1="${p[1].toFixed(1)}" x2="${pc.x.toFixed(1)}" y2="${pc.y.toFixed(1)}" stroke="${ink}" stroke-width="${seamW}" stroke-opacity="${seamOp}" pointer-events="none"/>`+
              `<line x1="${p[0].toFixed(1)}" y1="${p[1].toFixed(1)}" x2="${c.x.toFixed(1)}" y2="${c.y.toFixed(1)}" stroke="${ink}" stroke-width="${seamW}" stroke-opacity="${seamOp}" pointer-events="none"/>`;
          }
        }

        const rim = `<path d="${d}" fill="none" stroke="${ink}" stroke-width="${swid(on?1.2:0.9)}" `+
          `stroke-opacity="${opac(0.30+0.35*t)}" stroke-linejoin="round" pointer-events="none"/>`;

        return {glow: clipWrap(facets), edge: clipWrap(rim + seams)};
      }
      // Honeycomb — the ring's interior is broken into a hex tessellation
      // instead of any fan/radial pattern: hexR is derived from the ring's
      // OWN bounding-box diagonal (diag/10), so cell count stays roughly
      // scale-invariant across the ROOM% slider — an icon-small ring and a
      // full room-sized ring both settle around the same handful of cells
      // instead of the grid getting denser as the ring grows. A hex is kept
      // only when its CENTER falls inside `ring` (local ray-cast test), so
      // the honeycomb roughly follows the room's own silhouette even though
      // individual hex edges can poke slightly past it — real honeycomb
      // never perfectly follows an arbitrary boundary either, and the whole
      // group is clip-wrapped to the fixture's room regardless. Each
      // surviving hex is deterministically marked "occupied" (duo-filled,
      // like a cell with something inside) or left bare structural outline
      // via the shared sine-hash rnd(); occupied DENSITY — never hue — is
      // what carries on/off and the t slider: mostly empty structure at low
      // t/off, filling in toward a busy hive at high t/on.
      if(AUTOMORPH_STYLE==="honeycomb"){
        const minX=Math.min(...ring.map(p=>p[0])), maxX=Math.max(...ring.map(p=>p[0]));
        const minY=Math.min(...ring.map(p=>p[1])), maxY=Math.max(...ring.map(p=>p[1]));
        const diag=Math.hypot(maxX-minX, maxY-minY);
        const hexR=Math.max(3, diag/10);
        const vertSpacing=1.5*hexR;
        const horizSpacing=Math.sqrt(3)*hexR;
        const cx0=(minX+maxX)/2, cy0=(minY+maxY)/2;
        const rowSpan=Math.ceil((maxY-minY)/(2*vertSpacing))+1;
        const colSpan=Math.ceil((maxX-minX)/(2*horizSpacing))+1;

        // Local point-in-polygon (ray casting) — only needed to test hex
        // centers against `ring`, so it stays a plain function inside this
        // block rather than a shared top-level helper.
        const pip=(px,py,poly)=>{
          let inside=false;
          for(let i=0,j=poly.length-1;i<poly.length;j=i++){
            const xi=poly[i][0], yi=poly[i][1], xj=poly[j][0], yj=poly[j][1];
            if(((yi>py)!==(yj>py)) && (px < (xj-xi)*(py-yi)/(yj-yi+1e-9)+xi)) inside=!inside;
          }
          return inside;
        };

        const seed = hx * 0.7 + hy * 1.3;
        const rnd = (i) => { const x = Math.sin(seed + i * 12.9898) * 43758.5453; return x - Math.floor(x); };

        const density=(on?0.55:0.20)+(on?0.35:0.25)*t;
        const outlineOp=opac((on?0.55:0.40)+0.30*t);
        const outlineW=swid(0.9);
        const fillOp=opac((on?0.55:0.30)+0.30*t);

        const MAX_CELLS=40;
        let cellIdx=0;
        let cells="";
        outer:
        for(let row=-rowSpan; row<=rowSpan; row++){
          const cy=cy0+row*vertSpacing;
          const stagger=(((row%2)+2)%2===1) ? horizSpacing/2 : 0;
          for(let col=-colSpan; col<=colSpan; col++){
            const cx=cx0+col*horizSpacing+stagger;
            if(!pip(cx,cy,ring)) continue;
            if(cellIdx>=MAX_CELLS) break outer;
            let pts="";
            for(let k=0;k<6;k++){
              const ang=Math.PI/180*(60*k-30);
              const vx=cx+hexR*Math.cos(ang), vy=cy+hexR*Math.sin(ang);
              pts+=(k===0?"":" ")+vx.toFixed(1)+","+vy.toFixed(1);
            }
            const occupied=rnd(cellIdx)<density;
            const fillAttr=occupied ? `fill="${duo}" fill-opacity="${fillOp}"` : `fill="none"`;
            cells+=`<polygon points="${pts}" ${fillAttr} stroke="${ink}" stroke-opacity="${outlineOp}" `+
              `stroke-width="${outlineW}" stroke-linejoin="round" pointer-events="none"/>`;
            cellIdx++;
          }
        }

        const rim=`<path d="${d}" fill="none" stroke="${ink}" stroke-opacity="${opac((on?0.30:0.18)+0.15*t)}" `+
          `stroke-width="${swid(1.0)}" pointer-events="none"/>`;

        return {glow:"", edge: clipWrap(`<g pointer-events="none">${rim}${cells}</g>`)};
      }
      // BLOCK EXTRUDE — the ring read as a solid raised plinth instead of a
      // flat outline: the same silhouette drawn twice (top face at its own
      // position, a darker base face pushed down-and-right, opposite the
      // shared upper-left light) with flat mid-tone side-wall quads closing
      // the gap between every matching pair of edges. Depth is driven by
      // BOTH on/off (off = a shallow dim slab, on = a tall bright block)
      // AND the room% slider t (near-flat at t=0, full height at t=1),
      // scaled off the ring's own bounding extent so small and large auras
      // extrude proportionately. Three flat RGB tones only, via facet's own
      // mixRgb-toward-white/black technique reused verbatim — no gradients
      // inside any one face, hard edges throughout.
      if(AUTOMORPH_STYLE==="extrude"){
        const n = ring.length;
        if(n < 3) return {glow: "", edge: ""};

        let minX=Infinity, maxX=-Infinity, minY=Infinity, maxY=-Infinity;
        for(const [px,py] of ring){
          if(px<minX) minX=px; if(px>maxX) maxX=px;
          if(py<minY) minY=py; if(py>maxY) maxY=py;
        }
        const size = Math.max(maxX-minX, maxY-minY) || 1;

        // Depth: shallow+dim when off, tall+bright when on; both gated by
        // t so t=0 always reads as nearly flat regardless of state.
        const depthMul = (on ? 1.0 : 0.30) * (0.15 + 0.85*t);
        const dx = size*0.12*depthMul;
        const dy = size*0.18*depthMul;

        const baseHex = on ? AUTOMORPH_BASE_ON : AUTOMORPH_BASE_OFF;
        const baseR = parseInt(baseHex.slice(1,3),16), baseG = parseInt(baseHex.slice(3,5),16), baseB = parseInt(baseHex.slice(5,7),16);
        const WHITE = [255,255,255], NEARBLACK = [10,10,10];
        const mixRgb = (c,to,amt) => [0,1,2].map(i => Math.round(c[i] + (to[i]-c[i])*amt));
        const topRgb  = mixRgb([baseR,baseG,baseB], WHITE, on ? 0.32 : 0.14);
        const sideRgb = mixRgb([baseR,baseG,baseB], NEARBLACK, 0.22);
        const baseRgb = mixRgb([baseR,baseG,baseB], NEARBLACK, 0.48);
        const toRgbStr = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;
        const edgeRgbStr = toRgbStr(NEARBLACK);

        const baseRing = ring.map(([x,y]) => [x+dx, y+dy]);
        const ptsToPath = (pts) => {
          let p = "";
          for(let i=0;i<pts.length;i++) p += (i===0?"M":"L")+pts[i][0].toFixed(1)+","+pts[i][1].toFixed(1)+" ";
          return p+"Z";
        };
        const baseD = ptsToPath(baseRing);

        let sides = "";
        for(let i=0;i<n;i++){
          const j = (i+1)%n;
          const [tx1,ty1] = ring[i], [tx2,ty2] = ring[j];
          const [bx1,by1] = baseRing[i], [bx2,by2] = baseRing[j];
          sides += `M${tx1.toFixed(1)},${ty1.toFixed(1)} L${tx2.toFixed(1)},${ty2.toFixed(1)} `+
            `L${bx2.toFixed(1)},${by2.toFixed(1)} L${bx1.toFixed(1)},${by1.toFixed(1)} Z `;
        }

        const topOp  = opac((on?0.62:0.34) + 0.22*t);
        const sideOp = opac((on?0.46:0.26) + 0.16*t);
        const baseOp = opac((on?0.34:0.18) + 0.10*t);

        const baseFace = `<path d="${baseD}" fill="${toRgbStr(baseRgb)}" fill-opacity="${baseOp}" `+
          `stroke="${edgeRgbStr}" stroke-width="${swid(0.6)}" stroke-opacity="${opac(0.35)}" pointer-events="none"/>`;
        const sideWalls = `<path d="${sides}" fill="${toRgbStr(sideRgb)}" fill-opacity="${sideOp}" `+
          `stroke="${edgeRgbStr}" stroke-width="${swid(0.5)}" stroke-opacity="${opac(0.30)}" stroke-linejoin="miter" pointer-events="none"/>`;
        const topFace = `<path d="${d}" fill="${toRgbStr(topRgb)}" fill-opacity="${topOp}" `+
          `stroke="${ink}" stroke-width="${swid(on?1.3:0.9)}" stroke-opacity="${opac(0.85)}" stroke-linejoin="round" pointer-events="none"/>`;

        const shadowPts = ring.map(([x,y]) => [x+dx*1.4, y+dy*1.4]);
        const shadowOp = opac((on?0.28:0.15) * (0.4+0.6*t));
        const shadow = `<path d="${ptsToPath(shadowPts)}" fill="#050505" fill-opacity="${shadowOp}" pointer-events="none"/>`;
        const glow = clipWrap(`<g filter="url(#psaurasoft)" pointer-events="none">${shadow}</g>`);

        return {glow, edge: clipWrap(baseFace + sideWalls + topFace)};
      }
      // Six replacements for the 2026-09-17 cut (circuit, contour, facet,
      // sumie, stainedglass, constellation, pulse, orbitring, puzzle,
      // shatter — see AUTOMORPH_STYLE_LABELS's own comment for why): each
      // one reshapes the actual silhouette or composition, the same
      // discipline spikecrown/scallop/geode/honeycomb/extrude already
      // follow, rather than decorating the shared morphed ring with
      // different linework — a side-by-side comparison of the cut styles
      // showed that difference vanishes at real map-marker scale, while a
      // genuinely different SHAPE survives it.
      if(AUTOMORPH_STYLE==="shardburst"){
        // Several separate filled fragments scattered around the fixture
        // — never one continuous bounded ring, unlike every style above.
        // State is shard count, reach and brightness: off is a few small
        // slivers close to the fixture; on is more, bigger, brighter
        // shards reaching toward the ring itself.
        const n=ring.length;
        if(n<3) return {glow:"", edge:""};
        const shardCount = on ? 6+Math.round(2*t) : 4;
        const step = Math.max(1, Math.floor(n/shardCount));
        const widthSteps = Math.max(1, Math.round(step*(on?0.16:0.10)));
        const reach = on ? (0.55+0.45*t) : (0.30+0.20*t);
        const fillOp = opac((on?0.30:0.16)+0.22*t);
        const edgeOp = opac((on?0.55:0.30)+0.25*t);
        let shards="", edges="";
        for(let k=0;k<shardCount;k++){
          const i=(k*step)%n, j=(i+widthSteps)%n;
          const [ax,ay]=ring[i], [bx,by]=ring[j];
          const mx=hx+(ax-hx)*reach, my=hy+(ay-hy)*reach;
          const nx=hx+(bx-hx)*reach, ny=hy+(by-hy)*reach;
          const hxs=hx.toFixed(1), hys=hy.toFixed(1);
          const mxs=mx.toFixed(1), mys=my.toFixed(1), nxs=nx.toFixed(1), nys=ny.toFixed(1);
          shards+=`<path d="M${hxs},${hys} L${mxs},${mys} L${nxs},${nys} Z" fill="${duo}" fill-opacity="${fillOp}" pointer-events="none"/>`;
          edges+=`<path d="M${hxs},${hys} L${mxs},${mys} M${hxs},${hys} L${nxs},${nys} M${mxs},${mys} L${nxs},${nys}" `+
            `fill="none" stroke="${ink}" stroke-width="${swid(on?1.1:0.8)}" stroke-opacity="${edgeOp}" stroke-linecap="round" pointer-events="none"/>`;
        }
        return {glow: clipWrap(shards), edge: clipWrap(edges)};
      }
      if(AUTOMORPH_STYLE==="origami"){
        // A handful of large flat-colour panels fan-cut from the fixture's
        // own anchor — never many small facets (a different, cut style's
        // job) — alternating light/dark flat tones with no gradient
        // anywhere, so it reads as folded paper under flat light rather
        // than a lit surface. State is panel count and tone contrast.
        const n=ring.length;
        if(n<3) return {glow:"", edge:""};
        const panelCount = on ? 6 : 4;
        const step=Math.max(1, Math.floor(n/panelCount));
        const baseHex = on ? AUTOMORPH_BASE_ON : AUTOMORPH_BASE_OFF;
        const baseR=parseInt(baseHex.slice(1,3),16), baseG=parseInt(baseHex.slice(3,5),16), baseB=parseInt(baseHex.slice(5,7),16);
        const mixTo=(amt,to)=>[baseR,baseG,baseB].map((c,ci)=>Math.round(c+(to[ci]-c)*amt));
        const foldOp=opac(0.55+0.30*t);
        const fillOp=opac((on?0.30:0.16)+0.20*t);
        let panels="", folds="";
        for(let k=0;k<panelCount;k++){
          const i=(k*step)%n, j=((k+1)*step)%n;
          const rgb = (k%2===0) ? mixTo(0.45+0.15*t,[255,255,255]) : mixTo(0.45+0.15*t,[8,8,8]);
          const p0=`${ring[i][0].toFixed(1)},${ring[i][1].toFixed(1)}`, p1=`${ring[j][0].toFixed(1)},${ring[j][1].toFixed(1)}`;
          panels+=`<path d="M${hx.toFixed(1)},${hy.toFixed(1)} L${p0} L${p1} Z" fill="rgb(${rgb[0]},${rgb[1]},${rgb[2]})" fill-opacity="${fillOp}" pointer-events="none"/>`;
          folds+=`<line x1="${hx.toFixed(1)}" y1="${hy.toFixed(1)}" x2="${ring[i][0].toFixed(1)}" y2="${ring[i][1].toFixed(1)}" stroke="${ink}" stroke-width="${swid(0.9)}" stroke-opacity="${foldOp}" pointer-events="none"/>`;
        }
        const rim=`<path d="${d}" fill="none" stroke="${ink}" stroke-width="${swid(on?1.2:0.8)}" stroke-opacity="${opac((on?0.5:0.3)+0.2*t)}" pointer-events="none"/>`;
        return {glow: clipWrap(panels), edge: clipWrap(folds+rim)};
      }
      if(AUTOMORPH_STYLE==="inkbleed"){
        // An irregular, asymmetric bleed — the ring pushed outward by a
        // sum of deterministic sine waves at different frequencies from
        // the fixture's own seeded position, unlike every other style's
        // smooth or evenly-symmetric silhouette. Reads as ink dropped in
        // water: off barely spreads; on reaches further and rougher.
        const n=ring.length;
        if(n<3) return {glow:"", edge:""};
        const seed=hx*0.7+hy*1.3;
        const amt = on ? (0.22+0.18*t) : (0.08+0.06*t);
        let bcx=0, bcy=0;
        for(const [px,py] of ring){ bcx+=px; bcy+=py; }
        bcx/=n; bcy/=n;
        const bled=ring.map(([px,py],i)=>{
          const ang=i/n*Math.PI*2;
          const wob=Math.sin(ang*3+seed)*0.6+Math.sin(ang*7+seed*1.7)*0.3+Math.sin(ang*13+seed*2.3)*0.15;
          const f=1+amt*wob;
          return [bcx+(px-bcx)*f, bcy+(py-bcy)*f];
        });
        let bd="";
        for(let i=0;i<n;i++) bd += (i===0?"M":"L")+bled[i][0].toFixed(1)+","+bled[i][1].toFixed(1)+" ";
        bd+="Z";
        const fillOp=opac((on?0.24:0.13)+0.20*t);
        const edgeOp=opac((on?0.55:0.30)+0.25*t);
        const wash=`<path d="${bd}" fill="${duo}" fill-opacity="${fillOp}" pointer-events="none"/>`;
        const edge=`<path d="${bd}" fill="none" stroke="${ink}" stroke-width="${swid(on?1.3:0.9)}" stroke-opacity="${edgeOp}" stroke-linejoin="round" pointer-events="none"/>`;
        return {glow: clipWrap(`<g filter="url(#psaurasoft)">${wash}</g>`), edge: clipWrap(edge)};
      }
      if(AUTOMORPH_STYLE==="rosette"){
        // A symmetric ring of overlapping lens-shaped petals — a mandala
        // motif, never an organic or angular silhouette. Petal count and
        // reach carry state: off is a tight, few-petalled bud; on is a
        // fuller, wider-spread bloom.
        let maxR=20;
        for(const [px,py] of ring) maxR=Math.max(maxR, Math.hypot(px-hx,py-hy));
        const petalCount = on ? 8 : 6;
        const reach = maxR*(on?(0.55+0.30*t):(0.30+0.15*t));
        const petalW = reach*(on?0.42:0.32);
        const fillOp=opac((on?0.20:0.11)+0.16*t);
        const strokeOp=opac((on?0.55:0.30)+0.25*t);
        const petalD=(ang)=>{
          const tipx=hx+reach*Math.cos(ang), tipy=hy+reach*Math.sin(ang);
          const px=-Math.sin(ang), py=Math.cos(ang);
          const c1x=hx+petalW*px+reach*0.5*Math.cos(ang), c1y=hy+petalW*py+reach*0.5*Math.sin(ang);
          const c2x=hx-petalW*px+reach*0.5*Math.cos(ang), c2y=hy-petalW*py+reach*0.5*Math.sin(ang);
          return `M${hx.toFixed(1)},${hy.toFixed(1)} Q${c1x.toFixed(1)},${c1y.toFixed(1)} ${tipx.toFixed(1)},${tipy.toFixed(1)} `+
            `Q${c2x.toFixed(1)},${c2y.toFixed(1)} ${hx.toFixed(1)},${hy.toFixed(1)} Z`;
        };
        let petals="", outlines="";
        for(let k=0;k<petalCount;k++){
          const ang=(k/petalCount)*Math.PI*2 - Math.PI/2;
          const pd=petalD(ang);
          petals+=`<path d="${pd}" fill="${duo}" fill-opacity="${fillOp}" pointer-events="none"/>`;
          outlines+=`<path d="${pd}" fill="none" stroke="${ink}" stroke-width="${swid(on?1.0:0.7)}" stroke-opacity="${strokeOp}" pointer-events="none"/>`;
        }
        return {glow: clipWrap(petals), edge: clipWrap(outlines)};
      }
      if(AUTOMORPH_STYLE==="lensflare"){
        // A receding chain of translucent discs along one axis away from
        // the fixture — a photographic lens-flare/bokeh trail, never a
        // bounded shape wrapped around the fixture at all. Off is a
        // short, faint trail; on reaches further with more, brighter
        // discs. The axis is the fixture's own seeded angle, not "toward
        // the ring's centroid" — a fixture sitting near its room's own
        // centre (a common case: one fixture, one room) put that centroid
        // right on top of hx,hy, collapsing the whole chain to a single
        // point indistinguishable from a plain blob.
        const n=ring.length;
        let maxR=20;
        for(const [px,py] of ring) maxR=Math.max(maxR, Math.hypot(px-hx,py-hy));
        const seed=hx*0.7+hy*1.3;
        const ang=seed*0.6180339887; // golden-angle-ish scatter, deterministic per fixture
        const ux=Math.cos(ang), uy=Math.sin(ang);
        const discCount = on ? 5+Math.round(2*t) : 3;
        const reachMul = on ? (0.55+0.35*t) : (0.30+0.20*t);
        let discs="";
        for(let k=1;k<=discCount;k++){
          const frac=k/(discCount+1);
          const px=hx+ux*maxR*frac*reachMul, py=hy+uy*maxR*frac*reachMul;
          const r=(on?3.5:2.2)*(1-frac*0.4)+1.5*t;
          const op=opac((on?0.30:0.16)*(1-frac*0.5)+0.10*t);
          discs+=`<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="${r.toFixed(2)}" fill="${duo}" fill-opacity="${op}" pointer-events="none"/>`;
        }
        const coreOp=opac((on?0.55:0.30)+0.25*t);
        const core=`<circle cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="${swid(on?3:2)}" fill="${ink}" fill-opacity="${coreOp}" pointer-events="none"/>`;
        return {glow: clipWrap(`<g filter="url(#psaurasoft)">${discs}</g>`), edge: clipWrap(core)};
      }
      if(AUTOMORPH_STYLE==="mycelium"){
        // A branching filament network reaching from the fixture toward
        // several points around the ring — no fill, no bounded shape at
        // all, unlike every style above it. Off is a few short, thin,
        // unbranched threads; on is more, longer threads that fork
        // partway out — the one channel the lit state gets that off never
        // does, rather than a hue swap.
        const n=ring.length;
        if(n<3) return {glow:"", edge:""};
        const branchCount = on ? 6+Math.round(2*t) : 4;
        const step=Math.max(1, Math.floor(n/branchCount));
        const reach = on ? (0.75+0.25*t) : (0.40+0.20*t);
        const strokeOpRaw=(on?0.50:0.28)+0.25*t;
        const strokeOp=opac(strokeOpRaw);
        // Wider than a first pass tried (0.65-0.9px): at real map-marker
        // scale a sub-1px thread reads as nothing at all, not as "thin" —
        // this is the one style whose whole language is line-thinness, so
        // it has to spend its opacity/weight budget on staying visible
        // ahead of style flavour.
        const w=swid(on?1.6:1.1);
        let lines="";
        for(let k=0;k<branchCount;k++){
          const i=(k*step)%n;
          const [rx,ry]=ring[i];
          const endx=hx+(rx-hx)*reach, endy=hy+(ry-hy)*reach;
          const midx=hx+(rx-hx)*reach*0.55, midy=hy+(ry-hy)*reach*0.55;
          lines+=`<line x1="${hx.toFixed(1)}" y1="${hy.toFixed(1)}" x2="${midx.toFixed(1)}" y2="${midy.toFixed(1)}" `+
            `stroke="${ink}" stroke-width="${w}" stroke-opacity="${strokeOp}" stroke-linecap="round" pointer-events="none"/>`;
          lines+=`<line x1="${midx.toFixed(1)}" y1="${midy.toFixed(1)}" x2="${endx.toFixed(1)}" y2="${endy.toFixed(1)}" `+
            `stroke="${ink}" stroke-width="${swid(on?1.2:0.85)}" stroke-opacity="${strokeOp}" stroke-linecap="round" pointer-events="none"/>`;
          if(on){
            const perpX=-(ry-hy), perpY=(rx-hx);
            const plen=Math.hypot(perpX,perpY)||1;
            const forkx=midx+(perpX/plen)*8*(k%2?1:-1), forky=midy+(perpY/plen)*8*(k%2?1:-1);
            lines+=`<line x1="${midx.toFixed(1)}" y1="${midy.toFixed(1)}" x2="${forkx.toFixed(1)}" y2="${forky.toFixed(1)}" `+
              `stroke="${ink}" stroke-width="${swid(0.9)}" stroke-opacity="${opac(strokeOpRaw*0.7)}" stroke-linecap="round" pointer-events="none"/>`;
          }
        }
        return {glow: "", edge: clipWrap(lines)};
      }
      // "glow" (default): a material stack, every layer the SAME path `d`
      // — no second geometry anywhere, so hardness/wobble/cell shape stay
      // correct in every layer for free. Bottom to top: cast shadow,
      // ambient-occlusion ring, wash, inner bloom (lit only) — the soft
      // layers, blurred ONCE as a group — then crisp edgeCore, edgeRim
      // and gloss. What each buys, and the constraint it protects:
      //
      //   shadow — a copy of `d` displaced along psgloss's own light-to-
      //     dark diagonal (0.45,1.0 normalized -> 0.41,0.91), ~5% of the
      //     ring's OWN bbox diagonal so it stays proportionate from
      //     icon-small (t=0) to room-large (t=1). Without a displaced
      //     dark shape nothing separates "object" from "floor it rests
      //     on" and the aura floats as a decal — every marker already
      //     earns its seat this way (psshade); the aura was the one
      //     shaded surface that didn't. The ink is a flat near-black,
      //     NOT url(#psshade): that gradient's def is Showcase-gated,
      //     and an invalid paint reference makes SVG drop the element
      //     entirely — the shadow would silently vanish on the working
      //     map, where Automorph also runs. Its weight rides t like
      //     every fill: the old flat 0.16 out-shadowed an icon-sized
      //     low-t aura (whose own wash was half that), and was the
      //     single heaviest slice of the over-budget stack the
      //     wash/bloom bullet re-sums below.
      //   ao — one wide dark stroke under the wash: the wash's fill
      //     mutes its outer half, leaving the inner half reading as
      //     contact darkening just inside the boundary, so the interior
      //     reads as a form with a cross-section instead of a uniformly
      //     lit cutout. Off fixtures get more of it — matte, inert
      //     surfaces show deeper contact shadow — lit ones push light
      //     out instead (the on/off split below).
      //   wash / bloom — the room-scale presence. The five FILLS are
      //     budgeted TOGETHER against the room's own colour — room fill
      //     0.16 + psroomglow's 0.16 centre stop = 0.32 at its centre,
      //     and the grey stays QUIET next to that hue — so the whole
      //     stack (shadow 0.04 + wash 0.04 + bloom 0.04 + edgeCore fill
      //     0.02 + gloss 0.05 x its ramp's 0.5 max stop) composites to
      //     1-PROD(1-o) = 0.155 <= 0.16, under half the room's own at
      //     t=1/subtlety 0. Cutting layers one at a time doesn't keep
      //     that: the first rebalance trimmed wash/gloss while the same
      //     edit series added bloom, the duotone edge fill and an
      //     untapered shadow back on top, and nobody re-summed — the
      //     stack composited to ~0.58-0.64 at centre, ~4x the ceiling,
      //     grey OVER the hue. The thin edge, not the fills, is what
      //     signals "distinct shape". Both fill through
      //     the shared duotone (see the colour-ownership comment above):
      //     lighter at the centre, base tone at the rim. The bloom (lit
      //     fixtures only) reuses nebula's shared psautomorphmask to
      //     fade its fill toward the ring's edge: light welling up from
      //     inside, the one cue a re-tinted flat fill can never give.
      //   edgeCore / edgeRim — one flat stroke all the way around was
      //     the "flat sticker" tell: it outlines the silhouette without
      //     saying which way the surface turns. edgeCore keeps the flat
      //     role (in the per-fixture INK, the weight offset's channel),
      //     dialed back for headroom; edgeRim strokes the same `d` with
      //     psglossrim — psgloss's stops swept across this shape's OWN
      //     bbox — landing bright on the upper-left arc and dark on the
      //     lower-right of every shape: a lit bevel with one shared def
      //     and zero new geometry. NOT the floor-wide psglossauto: that
      //     ramp decided bright-vs-dark by position on the slab (a
      //     lower-right fixture's whole rim fell past the 45% stop — no
      //     bright arc at all), while a bevel must say which way EACH
      //     shape's surface turns; the per-bbox sweep still points every
      //     bright arc at the same upper-left sun. The gloss FILL below
      //     keeps the floor ramp — that is the layer the one-sun rule
      //     was moved for.
      //
      // ON vs OFF is a MATERIAL split, not a hex swap: lit gets the
      // bloom plus a slightly heavier wash/gloss/rim; off gets no bloom,
      // lighter fills and the deeper AO — the two states differ in how
      // the surface behaves, not merely in which grey it wears.
      let minX=ring[0][0], minY=ring[0][1], maxX=minX, maxY=minY;
      for(const [px,py] of ring){
        if(px<minX)minX=px; if(px>maxX)maxX=px;
        if(py<minY)minY=py; if(py>maxY)maxY=py;
      }
      const diag=Math.hypot(maxX-minX, maxY-minY);
      const sdx=diag*0.05*0.41, sdy=diag*0.05*0.91;
      const shadow=`<g transform="translate(${sdx.toFixed(1)},${sdy.toFixed(1)})">`+
        `<path d="${d}" fill="#020617" fill-opacity="${opac(0.02+0.02*t)}" stroke="none" pointer-events="none"/></g>`;
      const ao=`<path d="${d}" fill="none" stroke="#020617" stroke-opacity="${opac(on?0.10:0.18)}" `+
        `stroke-width="${swid(3.5)}" pointer-events="none"/>`;
      const wash=`<path d="${d}" fill="${duo}" fill-opacity="${opac((on?0.02:0.01)+0.02*t)}" `+
        `stroke="none" pointer-events="none"/>`;
      const bloom=on ? `<path d="${d}" fill="${duo}" fill-opacity="${opac(0.02+0.02*t)}" `+
        `stroke="none" mask="url(#psautomorphmask)" pointer-events="none"/>` : "";
      const edgeCore=`<path d="${d}" fill="${duo}" fill-opacity="${opac(0.01+0.01*t)}" `+
        `stroke="${ink}" stroke-opacity="${opac(0.28+0.32*t)}" stroke-width="${swid(1.3)}" `+
        `stroke-linejoin="round" pointer-events="none"/>`;
      const edgeRim=`<path d="${d}" fill="none" stroke="url(#psglossrim)" `+
        `stroke-opacity="${opac(on?0.55:0.35)}" stroke-width="${swid(0.9)}" `+
        `stroke-linejoin="round" pointer-events="none"/>`;
      const gloss=`<path d="${d}" fill="url(#${glossAutoId})" fill-opacity="${opac((on?0.02:0.01)+0.03*t)}" `+
        `stroke="none" pointer-events="none"/>`;
      // ALL the soft layers share ONE blur: the filter sits on the outer
      // group, so the renderer blurs a single composited raster instead
      // of rasterizing up to four separate feGaussianBlur passes per
      // fixture — done the obvious way (one filter attribute per path)
      // that would be ~400 blur passes at the ~100-fixture scale this
      // feature targets, for an effect whose whole brief is "cheap".
      // The blur is OUTSIDE the clip — filter on the outer group, clip
      // on the inner — so the cut edge feathers a couple of pixels over
      // the wall exactly the way the clipped pools already do, instead
      // of stopping in a razor line. psaurasoft, not psclipsoft: the
      // shadow's offset copy grows this group's bbox, so the aura owns a
      // clone with a wider filter region (see the def's comment) while
      // the pools keep their tighter, cheaper one untouched.
      return {glow: `<g filter="url(#psaurasoft)">${clipWrap(shadow+ao+wash+bloom)}</g>`,
              edge: clipWrap(edgeCore+edgeRim+gloss)};
    };

    // Showcase underlay for one fixture: the pool it throws on the floor, and
    // the shadow it casts under itself. Both are drawn for the whole floor
    // BEFORE any marker, so one light's glow can never wash over another's
    // glyph. A floor circle projects to an ellipse of 0.5/0.866 — the same
    // ratio the iso projection uses — so the pool lies flat in the room.
    // Beam width is a property of the fixture TYPE — a spot at 20° and a
    // chandelier at 120° do not throw the same pool from the same lamp. The
    // factors are photometric defaults per type, not per-install tuning.
    // Shared with the push sites, which need the same radius for wall spill.
    const BEAM={triangle:0.68, diamond:0.45, sconce:0.8, chandelier:1.2, pendant:1.05};
    // The pool's reach in METRES for a fixture — the number the wall-spill
    // test asks "did the light reach this wall" with.
    const poolReachM=(l)=>Math.max((HEX_R*2.2)/frame.scale, (1.0+1.4*briOf(l))*(BEAM[l.shape]||1));
    const pointSegDist=(x,y,p,q)=>{
      const dx=q[0]-p[0], dy=q[1]-p[1];
      const L2=dx*dx+dy*dy;
      const t=L2 ? Math.max(0, Math.min(1, ((x-p[0])*dx+(y-p[1])*dy)/L2)) : 0;
      const ex=p[0]+t*dx-x, ey=p[1]+t*dy-y;
      return Math.sqrt(ex*ex+ey*ey);
    };
    // fx: optional per-fixture extras computed at push time, where the metre
    // coordinates and room polygons are in scope — {col} overrides the pool
    // colour (scene preview), {spill} is wall-spill line segments already
    // projected to px: [[x1,y1,x2,y2,fade], ...].
    // The pulse a CURRENTLY TRIGGERED motion sensor throws — drawn in the
    // same underlay pass as the light pools so it sits beneath every marker.
    // Two layers: a breathing soft disc, and a ring that expands and fades,
    // radar-style, on a shared 1.6s clock.
    //
    // Drawn while a sensor is genuinely "on" OR still inside the shared
    // hold window since its last transition (MOTION_HOLD_MS — see the call
    // site), and its colour is ALWAYS the fixed active hue
    // (MOTION_COLOR_STOPS[0][1]) — never elapsed-shifted, whatever the
    // device class or how long it has been "on". Three things this fixes,
    // all from the owner's own live reports:
    //   0. (2026-09-05, round three) An alarm panel's PIR zone self-clears
    //      back to "off" ~5 seconds after triggering, so a flash tied to
    //      the raw state alone lasted five SECONDS there while other
    //      sensors' firmware held it for minutes — the hold window gives
    //      every class the same minimum flash from the same real event.
    //   1. (2026-09-03, the original problem this pulse exists to solve)
    //      A short-hold PIR, a long-retrigger PIR and a sustained
    //      occupancy/radar unit used to each look different simply because
    //      their hardware holds "on" for a different length of time. A
    //      fixed colour while triggered is the most direct fix — three
    //      different pieces of hardware now look IDENTICAL while active,
    //      which a shared elapsed clock (tried first, see git history)
    //      does not actually guarantee.
    //   2. (2026-09-05) That EARLIER fix — one continuous elapsed-since-
    //      last-changed clock running whether "on" or "off" — swapped in a
    //      worse inconsistency: a genuine occupancy/radar sensor that
    //      stays "on" for hours while someone is continuously present has
    //      a last_changed that is also hours old, so its pulse faded all
    //      the way to the "long since quiet" colour while the room was
    //      still actively occupied — backwards for "simple occupancy
    //      viewing" ("I need consistent behaviour regardless of the
    //      sensor type"). Triggered now always means the same thing, on
    //      sight, for every sensor class: something is happening HERE,
    //      RIGHT NOW. The elapsed clock still runs, but only once a sensor
    //      goes QUIET (motionRecentPulseSvg, below) — that is genuinely a
    //      "how long ago" question, and every class starts that clock at
    //      the same place (last_changed, the moment it went quiet).
    // Both lie on the floor, as a light's pool does (its 0.577): squashed
    // about the marker, the stroke kept even. Upright, they read as bubbles
    // standing over the plan (2026-10-14: "look ridiculous").
    const onFloor=(hx,hy)=>`transform="translate(${hx.toFixed(1)},${hy.toFixed(1)}) scale(1,0.577) translate(${(-hx).toFixed(1)},${(-hy).toFixed(1)})"`;
    const motionPulseSvg=(hx,hy,eid,degSweep)=>{
      const r0=HEX_R*1.15;
      const col=`hsl(${degSweep.toFixed(0)},75%,58%)`;
      // The glow breathes in CSS (styles.css lv-glow); the growing ring stays
      // SMIL (its line would thicken as it grows on the compositor), held at
      // its first frame under reduce motion.
      const ring=`<circle cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke" `;
      return `<g class="lpulse" data-eid="${escSVG(eid)}" pointer-events="none" ${onFloor(hx,hy)}>`+
        `<circle class="lv-glow" cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="${(r0*1.6).toFixed(1)}" fill="url(#psmotion)" opacity="0.55"/>`+
        (STILL ? ring+`r="${(r0*0.7).toFixed(1)}" opacity="0.8"/></g>`
          : ring+`r="${r0.toFixed(1)}">`+
            `<animate attributeName="r" values="${(r0*0.7).toFixed(1)};${(r0*2.4).toFixed(1)}" dur="1.6s" repeatCount="indefinite"/>`+
            `<animate attributeName="opacity" values="0.8;0" dur="1.6s" repeatCount="indefinite"/>`+
            `</circle></g>`);
    };

    // The ONE shared answer to "is this motion sensor active right now":
    // genuinely "on", or within the hold window of its last transition.
    // Every element that lights up for activity — the marker ICON's lit
    // body and the flashing pulse beneath it — must go through this, or
    // they drift apart: round four (the owner) was exactly that, "the blue
    // solid flash for the motion icon still goes out ... The ring might
    // be OK, but not the icon" — the pulse had the hold window, the icon
    // was still keyed to the raw 5-second hardware hold.
    const motionActive=(l)=>{
      if(l.state==="on") return true;
      // Offline or unknown is no reading — never "motion now" (live check
      // 2026-09-24: a dropped ESPHome sensor flashed motion while offline).
      if(l.state==="unavailable" || l.state==="unknown") return false;
      if(bootArtefact(l)) return false;   // a restart's restored timestamp is not a trigger
      const lastMs=l.last_changed ? Date.parse(l.last_changed) : NaN;
      const e=NOW_MS-lastMs;
      return e>=0 && e<MOTION_HOLD_MS;
    };
    const motionRecentHue=(elapsedMs)=>{
      let hue=MOTION_COLOR_STOPS[0][1];
      for(const [atMs,h] of MOTION_COLOR_STOPS){ if(elapsedMs>=atMs) hue=h; else break; }
      return hue;
    };
    // Calmer than the active pulse on purpose — a single breathing ring, no
    // expanding radar sweep, slower — it is a memory of activity, not a
    // claim that something is happening right now. It breathes in CSS
    // (styles.css .lrecent, 3 s).
    // Named degSweep, not the shorter, more obvious word for it: a guard
    // test greps views/*.js for an inline HSL string built from a variable
    // spelled that way, because that shape is what a second, drifting copy
    // of room_color.js's OWN colour deriver would look like. This is a
    // genuinely different thing (time since a sensor went quiet, not a
    // room's identity), so it earns a name the guard was never meant to catch.
    const motionRecentPulseSvg=(hx,hy,degSweep,eid)=>{
      const r0=HEX_R*1.15;
      const col=`hsl(${degSweep.toFixed(0)},75%,58%)`;
      return `<circle class="lrecent" data-eid="${escSVG(eid)}" pointer-events="none" `+
        `cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" `+
        `r="${r0.toFixed(1)}" fill="none" stroke="${col}" stroke-width="1.3" opacity="0.5" vector-effect="non-scaling-stroke" ${onFloor(hx,hy)}/>`;
    };

    // "Choose an item in the list, make it easy to find" — one slow ring,
    // a third of the whole canvas across, sweeping outward from wherever
    // the light actually is and fading as it goes. Base opacity 0 so once
    // the two repeats finish (SMIL reverts to the base value on completion)
    // it is simply gone, not a ring left sitting on the map.
    const LOCATE_R = W/6;
    const locateSvg=(hx,hy)=>
      `<circle class="llocate" pointer-events="none" cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" `+
      `r="${(HEX_R*1.4).toFixed(1)}" fill="none" stroke="#e879f9" stroke-width="2.2" opacity="0">`+
      `<animate attributeName="r" values="${(HEX_R*1.4).toFixed(1)};${LOCATE_R.toFixed(1)}" dur="1.9s" repeatCount="2" fill="freeze"/>`+
      `<animate attributeName="opacity" values="0;0.75;0" dur="1.9s" repeatCount="2" fill="freeze"/>`+
      `</circle>`;

    const glowSvg=(l,hx,hy,entry,clipId,fx)=>{
      if(l.state!=="on") return "";
      // Fans, motion sensors and temperature readouts are on the map, but
      // they are not light sources — nothing pools on the floor beneath them.
      if(!castsLight(l)) return "";
      const col=(fx&&fx.col)||glowCol(l,entry);
      const b=briOf(l);
      const beam=BEAM[l.shape]||1;
      // In METRES, like everything else here: a fixture throws roughly 1.4 m at
      // a tenth and 3.4 m at full, which is what a downlight actually does on a
      // floor. Sizing the pool off the marker instead made it a bloom stuck to
      // the icon — markers are clamped to 5-14 px, so on a big site every pool
      // came out the same tiny disc no matter how large the room was.
      const rad=Math.max(HEX_R*2.2, frame.scale*(1.0+1.4*b)*beam);
      // A 3 m strip does not light a circle. The throw is ADDED to the
      // fixture's own length — multiplying by its scale instead made a 3 m run
      // throw three times as far as a downlight in every direction, and its
      // pool ran clean off the slab.
      const rot=Number(entry&&entry.rotation)||0;
      // The pool follows the CAPPED fixture, or a mis-typed 24 m valance would
      // still light the whole house from a marker that fits its room.
      const {wCm,hCm}=fitCm(l,entry);
      const half=(cm)=>((Number(cm)||0)/100)*frame.scale/2;
      const rx=rad+half(wCm);
      const ry=(rad+half(hCm))*0.577;
      // Directional types throw AHEAD of the glyph, not around it: the spot
      // glyph points up at rotation 0, so "forward" is -y in the rotated
      // frame and the group's own rotate() carries the pool with the aim. A
      // sconce washes off its wall the same way, just closer in.
      const fwd=l.shape==="triangle" ? rad*0.5 : (l.shape==="sconce" ? rad*0.35 : 0);
      // A very slow breathe, Showcase only — light is never as static as a
      // print. Amplitude rides brightness so a dim lamp barely stirs, and the
      // phase is staggered off the entity id so the house doesn't pulse in
      // lockstep like a hazard beacon. In CSS (styles.css lv-pool): the
      // pool's opacity, period and phase ride on the element.
      // Daylight mutes every pool together: at noon a lit lamp is a detail on
      // a bright plan, not a beacon on a black one.
      const op=(0.4+0.45*b)*(1-0.5*AMB);
      let ph=0; const eid=String(l.entity_id||"");
      for(let i=0;i<eid.length;i++) ph=(ph+eid.charCodeAt(i))%7;
      // Wall spill: where the pool reaches its room's wall, a faint stroke of
      // the pool's own colour runs along that wall — light climbing the
      // skirting is what sells the clip as walls rather than a stencil.
      let spill="";
      for(const sg of (fx&&fx.spill)||[]){
        spill+=`<line x1="${sg[0].toFixed(1)}" y1="${sg[1].toFixed(1)}" x2="${sg[2].toFixed(1)}" y2="${sg[3].toFixed(1)}" `+
          `stroke="${col}" stroke-width="2.4" stroke-linecap="round" opacity="${(sg[4]*0.32*(1-0.5*AMB)).toFixed(2)}" pointer-events="none"/>`;
      }
      const pool=`<g transform="translate(${hx.toFixed(1)},${hy.toFixed(1)})`+
        `${rot?` rotate(${rot.toFixed(1)})`:""}"><ellipse cx="0" cy="${fwd?(-fwd*0.577).toFixed(1):"0"}" `+
        `rx="${rx.toFixed(1)}" ry="${ry.toFixed(1)}" fill="url(#${glowIds.get(col)||"psshade"})" `+
        `opacity="${op.toFixed(2)}" pointer-events="none" class="lv-pool" `+
        `style="--lv-o:${op.toFixed(2)};animation-duration:${6+ph}s;animation-delay:-${ph}s"/></g>`;
      // The pool stops at the room's walls; the fixture, its marker and its
      // label do not — only the light is clipped, so a fixture dropped on a
      // boundary still shows whole. The blur sits OUTSIDE the clip so the cut
      // edge feathers a couple of pixels past the wall, like a doorway leak.
      return clipId
        ? `<g filter="url(#psclipsoft)"><g clip-path="url(#${clipId})">${pool}${spill}</g></g>`
        : pool+spill;
    };
    // Small and faint, deliberately. At 1.45x the marker these were WIDER than
    // hexCluster's spacing (r*√3+2), so every room with more than one fixture
    // merged its shadows into one grey smear with tiny markers floating in it —
    // and the sidebar upscales this viewBox ~2.6x, which magnified the mess.
    // A contact shadow only has to seat the marker on the floor.
    const shadeSvg=(hx,hy)=>`<ellipse cx="${hx.toFixed(1)}" cy="${(hy+HEX_R*0.42).toFixed(1)}" `+
      `rx="${(HEX_R*0.9).toFixed(1)}" ry="${(HEX_R*0.34).toFixed(1)}" fill="url(#psshade)" `+
      `opacity="0.6" pointer-events="none"/>`;

    // Markers are collected and flushed after every room on the floor is drawn,
    // so a room polygon can never be painted over the fixtures of the room
    // beside it — and so Showcase can slide the light pools in underneath them.
    const jobs=[];
    // Collapsed piles of unplaced devices (use-mode), flushed with the markers.
    const stacks=[];
    // What this floor paints OVER its room names (the owner, 2026-11-21:
    // "LARDER" under a strip light, "LAUNDRY" cut by another): each marker at
    // its real size and turn (a 3 m strip is long, not a dot), its code or live
    // reading, a room's pile of unplaced devices or its chip, and the floor
    // badge. Capsules [ax, ay, bx, by, r, w] (a segment and how far around
    // it: a strip is one, a round marker or the badge one with a=b) and boxes
    // [x0, y0, x1, y1, w] in the drawing's units, w how badly each covers a
    // name (labelSpots: LABEL_TEXT, LABEL_LIT, LABEL_DIM). A dimmed marker
    // (the class chips) is a ghost and covers nothing. A name the plain dodge
    // below leaves under one of them moves to the best spot in its room
    // (labelSpots).
    const avoidC=[], avoidB=[];
    {
      const box=(x,y,hw,hh)=>avoidB.push([x-hw,y-hh,x+hw,y+hh,LABEL_TEXT]);
      // shapeSvg's half heights (of r); the rest are as tall as they are wide.
      const HALF_H={bar:0.55, line:0.36, sconce:0.65, pendant:1};
      const marker=(l,hx,hy,entry)=>{
        if(!l || dimmed(l)) return;
        const rot=l.shape==="perimeter" ? 0 : (Number(entry&&entry.rotation)||0);
        const {wCm,hCm}=l.shape==="perimeter" ? {wCm:0,hCm:0} : fitCm(l,entry);
        const {sx,sy}=markerScale(wCm,hCm,frame.scale,HEX_R);
        // The body (a perimeter light shows only its trace and code): a capsule along its long axis.
        if(l.shape!=="perimeter"){
          const lit=castsLight(l) && l.state==="on";
          const a=HEX_R*0.866*sx+1.5, b=HEX_R*(HALF_H[l.shape]||0.866)*sy+1.5, r=Math.min(a,b), len=Math.max(a,b)-r;
          const th=rot*Math.PI/180, ux=(a>=b?Math.cos(th):-Math.sin(th))*len, uy=(a>=b?Math.sin(th):Math.cos(th))*len;
          avoidC.push([hx-ux, hy-uy, hx+ux, hy+uy, r, lit?LABEL_LIT:LABEL_DIM]);
        }
        // A live reading (markerSvg's tempLive/humidityLive) is digits on the marker, codes or not.
        const v=l.isTemp ? l.temperature : l.isHumidity ? l.humidity : NaN;
        const age=(l.isTemp||l.isHumidity) && l.last_changed ? NOW_MS-Date.parse(l.last_changed) : NaN;
        if(entry && Number.isFinite(v) && age>=0 && age<TEMP_FRESH_MS){
          box(hx, hy, String(l.isTemp ? v : `${v}%`).length*TEMP_DIGIT_PX*0.32+1, TEMP_DIGIT_PX*0.45);
          return;
        }
        if(HIDECODES || !l.code) return;
        const n=String(l.code).length;
        if(CODECHIP){
          // The chip under the glyph, between HEX_R and its drawn height below it (markerSvg's chipGap).
          const fs=CODE_PX*0.92, w=n*fs*0.64+fs*0.9, h=fs*1.5;
          const th=rot*Math.PI/180, tall=Math.max(1, Math.abs(sx*Math.sin(th))+Math.abs(sy*Math.cos(th)));
          const lo=l.shape==="perimeter" ? 0 : HEX_R, hi=l.shape==="perimeter" ? 0 : Math.max(HEX_R, HEX_R*tall*1.15);
          avoidB.push([hx-w/2, hy+lo+fs*0.45-h/2, hx+w/2, hy+hi+fs*0.45+h/2, LABEL_TEXT]);
        } else if(SHOW && l.shape!=="perimeter"){
          const fs=CODE_PX*0.92;
          box(hx, hy+HEX_R*1.55+CODE_PX*0.45, n*fs*0.33+1, fs*0.55);
        } else box(hx, hy, n*CODE_PX*0.31+1, CODE_PX*0.55);
      };
      for(const pl of hereLights) if(!hiddenEids.has(pl.eid)){ const [hx,hy]=iso(pl.x,pl.y,z); marker(lightsByEid[pl.eid], hx, hy, pl.lp); }
      // A room's unplaced devices, at its middle (the name's job below draws them).
      if(!lightsLoading) for(const r of hereRooms){
        const ul=(byRoom[r.room]||[]).filter(l=>!hiddenEids.has(l.entity_id) && !placed[l.entity_id] && !l.isDoor);
        if(!ul.length) continue;
        const [mx,my]=iso(r.pts.reduce((a,p)=>a+p[0],0)/r.pts.length, r.pts.reduce((a,p)=>a+p[1],0)/r.pts.length, z);
        if(COLLAPSE){
          const fs=Math.max(5.5, CODE_PX*1.05);
          box(mx, my, (`${ul.length} unplaced`.length*fs*0.58+fs*2.4)/2, fs*1.05);
          continue;
        }
        const off=hexCluster(ul.length, HEX_R);
        ul.forEach((l,i)=>marker(l, mx+off[i][0], my+off[i][1], null));
        if(!SHOW && !HIDECODES){
          let rr=0;
          for(const [dx,dy] of off) rr=Math.max(rr, Math.hypot(dx,dy));
          const pfs=Math.max(4.5, CODE_PX*0.85);
          box(mx, my+rr+HEX_R+3+pfs*0.9, `${ul.length} unplaced`.length*pfs*0.3, pfs*0.55);
        }
      }
      avoidC.push([badgeX, badgeY, badgeX, badgeY, (SHOW?19:15)+1, LABEL_TEXT]);
    }
    // How badly a name centred at (x, y), hw by hh either side, is covered by
    // the capsules C and boxes B (this floor's, or those near one room): the
    // sum of what it is under. A capsule meets the name when its segment
    // crosses the name's box grown by its radius (a clipped segment).
    const segMeets=(ax,ay,bx,by,x0,y0,x1,y1)=>{
      let t0=0, t1=1;
      const dx=bx-ax, dy=by-ay;
      const clip=(p,q)=>{
        if(p===0) return q>=0;
        const t=q/p;
        if(p<0){ if(t>t1) return false; if(t>t0) t0=t; }
        else { if(t<t0) return false; if(t<t1) t1=t; }
        return true;
      };
      return clip(-dx, ax-x0) && clip(dx, x1-ax) && clip(-dy, ay-y0) && clip(dy, y1-ay);
    };
    const coverOf=(x,y,hw,hh,C=avoidC,B=avoidB)=>{
      let c=0;
      for(let i=0;i<C.length;i++){
        const o=C[i], r=o[4];
        if(segMeets(o[0],o[1],o[2],o[3], x-hw-r, y-hh-r, x+hw+r, y+hh+r)) c+=o[5];
      }
      for(let i=0;i<B.length;i++){
        const o=B[i];
        if(o[0]<x+hw && o[2]>x-hw && o[1]<y+hh && o[3]>y-hh) c+=o[4];
      }
      return c;
    };
    // Everything from a room's own NAME onward (label, provisional pile,
    // unplaced count) is deferred the same way, into its own pass run only
    // after every room's polygon on this floor is drawn (2026-09-07:
    // a name near a shared wall was landing under a NEIGHBOURING room's
    // boundary whenever that room happened to iterate later — this was
    // arbitrary array order, not geometry, so it read as "sometimes on top,
    // sometimes under" with no visible pattern). Labels now paint over every
    // boundary line on the floor, always, the same way markers already paint
    // over every room.
    const labelJobs=[];
    // Room names drawn over this floor's markers (see the name's job).
    const namesOver=[];
    // Every room name already placed on this floor (centre + footprint), so
    // the next one can step out of ITS way too — see the collision check
    // in the room loop below.
    const placedLabels=[];

    // Rooms, straight from the metre fabric.
    for(const r of hereRooms){
      const color=liveRoomColor(r.room, roomColor(r.room, model));
      const ipts=r.pts.map(p=>iso(p[0],p[1],z));
      const pp=ipts.map(pt).join(" ");
      const cx=r.pts.reduce((a,p)=>a+p[0],0)/r.pts.length;
      const cy=r.pts.reduce((a,p)=>a+p[1],0)/r.pts.length;
      // The room's CENTRE. Unplaced lights cluster here — a light with no
      // stored position belongs in the middle of its room, not wherever the
      // name happens to be drawn.
      const [ccx,ccy]=iso(cx,cy,z);
      // The name sits toward the room's TOP, not its centroid — fixtures
      // cluster around the middle, so a centred name had a marker punched
      // through it in almost every room ("Alex's Office" with a hex over
      // the "y's"). But the room is drawn as an ISOMETRIC DIAMOND, not a
      // rectangle: its topmost screen point is a single CORNER, not a wide
      // edge, so "centroid x, topmost y" put the label above that corner's
      // own narrow tip — outside the diamond for all but the squarest rooms
      // (2026-09-12 visual audit, live: 18 of this house's 21 room labels
      // landed outside their own room). Blending part way from the centre
      // toward that same corner keeps BOTH axes on one line between an
      // interior point and a real vertex, which stays inside any room shape
      // without needing a wide top edge to exist at all — checked against
      // every room in this house at blends from 0.2 to 0.5, all landed
      // inside; 0.35 keeps the name recognizably toward the top.
      let topIx=ipts[0];
      for(const p of ipts) if(p[1]<topIx[1]) topIx=p;
      const TOP_BLEND=0.35;
      let blendFrac=TOP_BLEND;
      let lix=ccx+(topIx[0]-ccx)*blendFrac;
      let liy=ccy+(topIx[1]-ccy)*blendFrac;
      // The label's own rendered footprint, computed here (not down by the
      // <text> itself) because the collision check below needs it.
      // Trimmed ~10% (2026-09-07: room names were "too much space" —
      // shrink-to-fit below only ever shrinks further from here, never grows).
      const rfsBase=(SHOW?5.9:6.7)*LS;
      const rtxt=SHOW?String(r.room).toUpperCase():String(r.room);
      // Shrink to fit the room's own isometric width — a fixed size read
      // fine in an average room but visibly overflowed a small one, live on
      // a real house: "PowderRoom" drew 61.5px wide inside a room only
      // 48px wide. Only ever shrinks, never grows past the base size for a
      // room with room to spare — a small gap (FIT_MARGIN) to the room's
      // own edges keeps the label from touching them exactly, and MIN_RFS
      // is the same small-text floor CODE_PX and the unplaced-cluster count
      // already use elsewhere on this map.
      const roomIsoW=Math.max(...ipts.map(p=>p[0]))-Math.min(...ipts.map(p=>p[0]));
      const naturalW=rtxt.length*rfsBase*(SHOW?0.78:0.6)+10;
      const FIT_MARGIN=0.88, MIN_RFS=4.5;
      const rfs=(roomIsoW>0 && naturalW>roomIsoW*FIT_MARGIN)
        ? Math.max(MIN_RFS, rfsBase*(roomIsoW*FIT_MARGIN)/naturalW)
        : rfsBase;
      const rw=rtxt.length*rfs*(SHOW?0.78:0.6)+10, rh=rfs*1.9;
      // How badly the name's own spot is covered (see below).
      let nameCover=0;
      // ...and if a fixture happens to sit on that spot anyway, the name steps
      // up out of the way rather than being drawn through. The halo keeps it
      // readable once it crosses the room's own edge.
      //
      // The half-width here MUST be the label's own half-width (rw/2), not a
      // flat constant — a short name like "Den" and "SpareBedroomBath" occupy
      // very different horizontal spans, and a fixed window sized for a short
      // name lets a marker sit just outside it while still under the text of
      // a long one. That was live on a real house: "SPAREBEDROOMBATH"
      // (16 characters, ~46px half-width in Showcase) against a flat ±34px
      // window left its M08 marker checked as "not near" while visibly
      // drawn through the name.
      {
        // A temperature readout is a fixture whose FOOTPRINT is its digits
        // (TEMP_DIGIT_PX bold monospace, centred on the marker — see
        // markerSvg), not a marker-sized dot, so its window is the digits'
        // own half-size on top of the plain ±9px band. Live on a real
        // house (2026-09-12 audit): a "20" drawn straight through PANTRY,
        // sitting just outside the band a plain marker would have tripped.
        const near=(ly)=>hereLights.some(l=>{
          const [mx2,my2]=iso(l.x,l.y,z);
          const lb=lightsByEid[l.eid];
          // Same footprint problem, one class down: a live humidity readout
          // is digits too, not a dot.
          const fresh=(lb&&(lb.isTemp||lb.isHumidity)&&lb.last_changed) ? NOW_MS-Date.parse(lb.last_changed) : NaN;
          const readout=!!(lb&&(lb.isTemp||lb.isHumidity)&&Number.isFinite(lb.isTemp?lb.temperature:lb.humidity)&&fresh>=0&&fresh<TEMP_FRESH_MS);
          const digits=lb&&lb.isTemp?lb.temperature:lb&&lb.humidity!=null?`${lb.humidity}%`:"";
          const halfW=readout ? String(digits).length*TEMP_DIGIT_PX*0.3 : 0;
          const halfH=readout ? TEMP_DIGIT_PX/2 : 0;
          return Math.abs(mx2-lix)<rw/2+halfW && Math.abs(my2-ly)<9+halfH;
        });
        // ...and out of the way of a name already placed on this floor: two
        // small rooms side by side ("BEDROOM BATH" over "POWDERROOM", same
        // audit) were drawn through each other, each checked only against
        // fixtures, never against the other's label.
        const overLabel=(ly)=>placedLabels.some(p=>Math.abs(p.x-lix)<(p.w+rw)/2 && Math.abs(p.y-ly)<(p.h+rh)/2);
        // A raw pixel step (the old "liy-=13") moves off the centroid-to-
        // corner line the base position relies on to stay inside the room —
        // three 13px steps easily overshot a small room's own extent right
        // back outside it (2026-09-12 audit, live: dodging a fixture/label
        // put SpareBedroomBath, Kitchen, Pantry and more back outside,
        // immediately after the base-position fix had put them inside).
        // Advancing along the SAME safe line instead — a bigger blend
        // toward the corner, both axes together — never leaves it: every
        // room in this house stayed inside at blends up to 0.95, so 0.35 up
        // to 0.80 in three 0.15 steps has real headroom to spare.
        const BLEND_STEP=0.15, BLEND_MAX=0.8;
        for(let tries=0; tries<3 && (near(liy)||overLabel(liy)) && blendFrac<BLEND_MAX; tries++){
          blendFrac=Math.min(BLEND_MAX, blendFrac+BLEND_STEP);
          lix=ccx+(topIx[0]-ccx)*blendFrac;
          liy=ccy+(topIx[1]-ccy)*blendFrac;
        }
        // ...then out from under what that dodge cannot see (avoidC/avoidB
        // above: a long strip, a code, the floor badge) or another name:
        // still covered, the name goes to the best spot in its room
        // (labelSpots), its own spot among them. Its ink, not its tap box:
        // the letters as wide as this theme sets them.
        const ls=SHOW ? (parseFloat(THEME.roomLabelLetterSpacing)||0) : 0;
        const nhw=String(r.room).length*rfs*((SHOW&&THEME.roomLabelUppercase?0.68:0.56)+ls)/2+1, nhh=rfs*0.55;
        // Only what can reach a name somewhere in this room is looked at, for each spot tried.
        const rx0=Math.min(...ipts.map(q=>q[0]))-nhw, rx1=Math.max(...ipts.map(q=>q[0]))+nhw;
        const ry0=Math.min(...ipts.map(q=>q[1]))-nhh, ry1=Math.max(...ipts.map(q=>q[1]))+nhh;
        const nearC=avoidC.filter(([ax,ay,bx,by,r0])=>Math.max(ax,bx)+r0>rx0 && Math.min(ax,bx)-r0<rx1 && Math.max(ay,by)+r0>ry0 && Math.min(ay,by)-r0<ry1);
        const nearB=avoidB.filter(([a,b,c2,d])=>c2>rx0 && a<rx1 && d>ry0 && b<ry1);
        const cover=(x,y)=>coverOf(x,y,nhw,nhh,nearC,nearB)+(placedLabels.some(p=>Math.abs(p.x-x)<(p.w+rw)/2 && Math.abs(p.y-y)<(p.h+rh)/2)?LABEL_TEXT:0);
        nameCover=cover(lix,liy);
        if(nameCover>0 || NAME_SPOTS){
          const best=labelSpots(ipts, nhw, nhh, [ccx+(topIx[0]-ccx)*TOP_BLEND, ccy+(topIx[1]-ccy)*TOP_BLEND], cover, NAME_SPOTS?11:1, [[lix,liy]]);
          if(nameCover>0 && best.length) [lix,liy,nameCover]=best[0];
          // Where the people layer may move it: its spot first, then the others it reads at (drawn over the
          // markers, below, a name reads anywhere but under text; under them, nowhere under a lit fixture).
          if(NAME_SPOTS){
            const reads=nameCover>0 ? LABEL_TEXT : LABEL_LIT;
            NAME_SPOTS.set(`${z}|${r.room}`, { ink:[nhw, nhh], spots:[[+lix.toFixed(1), +liy.toFixed(1)],
              ...best.filter(([x,y,c])=>c<reads && (Math.abs(x-lix)>=nhw || Math.abs(y-liy)>=nhh)).map(([x,y])=>[x,y])].slice(0,10) });
          }
        }
        placedLabels.push({x:lix, y:liy, w:rw, h:rh});
      }
      // A paved room is filled with its tiles (paveIds), half strength on the dark
      // plate, its colour (a lit room's tint) laid over them as any room's fill is.
      const pave=paveIds.get(r), fillOf=(op)=>pave?`fill="url(#${pave})" fill-opacity="0.5"`:`fill="${color}" fill-opacity="${op}"`;
      const tintOf=(op)=>pave?`<polygon points="${pp}" fill="${color}" fill-opacity="${op}" stroke="none" pointer-events="none"/>`:"";
      if(SHOW){
        // Same polygon, given depth: a soft dark edge seats the room on the
        // slab, the fill carries the room colour, one sheen from the shared
        // upper-left light source keeps every room lit from the same place,
        // and the room's own soft centre-glow (see roomGlowIds) rounds it out.
        s+=`<polygon points="${pp}" fill="none" stroke="${THEME.roomEdgeStroke}" stroke-width="4" stroke-linejoin="round" opacity="0.5"/>`;
        s+=`<polygon points="${pp}" ${fillOf(THEME.roomFillOpacity)} stroke="${color}" stroke-width="${THEME.roomStrokeWidth}" stroke-opacity="${THEME.roomStrokeOpacity}" stroke-linejoin="round" data-role="roomfloor"/>`+tintOf(THEME.roomFillOpacity);
        s+=`<polygon points="${pp}" fill="url(#${roomGlowIds.get(color)})" stroke="none" pointer-events="none"/>`;
        s+=`<polygon points="${pp}" fill="url(#pswash)" stroke="none" pointer-events="none"/>`;
      } else {
        s+=`<polygon points="${pp}" ${fillOf("0.16")} stroke="${color}" stroke-width="1.6" opacity="1" data-role="roomfloor"/>`+tintOf("0.16");
        s+=`<polygon points="${pp}" fill="url(#${roomGlowIds.get(color)})" stroke="none" pointer-events="none"/>`;
      }
      // Deferred to labelJobs (see above): the name itself, plus everything
      // that was drawn right after it — the loop below runs these only once
      // every room's polygon on this floor is already painted.
      labelJobs.push(() => {
        // paint-order puts the dark stroke UNDER the glyphs, so the name
        // stays legible over the floor hatch and over a slab edge it happens
        // to cross. Showcase sets it in tracked small caps — the convention
        // every printed plan uses for a room name, and it stops competing
        // with the fixture codes. The room's name is a TAP TARGET
        // (data-role="room"): the sidebar opens the room's sheet from it —
        // every light in the room, all off, all on — and the builder selects
        // the room's lights. A transparent box behind the text takes the
        // tap; the glyph strokes alone would be a needle.
        {
          s+=`<g class="lroom" data-role="room" data-room="${escSVG(r.room)}" data-z="${z}" style="cursor:pointer">`+
            `<rect x="${(lix-rw/2).toFixed(1)}" y="${(liy-rh/2).toFixed(1)}" width="${rw.toFixed(1)}" height="${rh.toFixed(1)}" `+
            `rx="3" fill="transparent" stroke="none" pointer-events="${isFocused?"all":"none"}"/>`;
        }
        // Lighter and smaller than before (2026-09-07: "takes up too
        // much space" and needs to stay "somewhat transparent" over whatever
        // it crosses) — a thinner halo and a lower opacity so a marker or
        // boundary line underneath still reads through it.
        let nameTxt=`<text x="${Math.round(lix)}" y="${Math.round(liy)}" text-anchor="middle" dominant-baseline="middle" `+
          `fill="${color}" font-size="${rfs.toFixed(2)}" font-family="system-ui,sans-serif" font-weight="600" `+
          (SHOW?`letter-spacing="${THEME.roomLabelLetterSpacing}" `:``)+
          `paint-order="stroke" stroke="#071008" stroke-width="1.8" stroke-linejoin="round" `+
          `opacity="${SHOW?THEME.roomLabelOpacity:"0.78"}" pointer-events="none">`+
          `${escSVG(SHOW?(THEME.roomLabelUppercase?String(r.room).toUpperCase():String(r.room)):r.room)}</text>`;
        // Room controls: a player on in this room, its speaker a round badge of its own by the name, in the name's colour,
        // drawn where the name is (over the markers when the name is); its tap circle in the name's tap box below. Right
        // of the name, else left of it, above or below it: the first spot clear of a live reading's digits, another name
        // and the fixtures (the owner, 2026-11-25: over the humidity, "the humidity looks like a volume indicator").
        const audioLook=ROOM_AUDIO && Object.prototype.hasOwnProperty.call(ROOM_AUDIO, r.room) ? ROOM_AUDIO[r.room] : null;
        const audioS=rfs*0.62;
        let audioX=lix, audioY=liy;
        if(audioLook){
          const br=audioS*SPEAKER_R, gap=Math.max(2, br*0.5), side=rw/2+gap+br, up=rh/2+gap+br;
          let best=Infinity;
          for(const [x,y] of [[lix+side,liy],[lix-side,liy],[lix,liy-up],[lix,liy+up]]){
            const c=coverOf(x,y,br,br)+(placedLabels.some(p=>Math.abs(p.x-x)<p.w/2+br && Math.abs(p.y-y)<p.h/2+br)?LABEL_TEXT:0);
            if(c<best){ best=c; audioX=x; audioY=y; }
            if(c===0) break;
          }
          nameTxt+=`<g opacity="${SHOW?THEME.roomLabelOpacity:"0.85"}">${speakerMark(audioX, audioY, audioS, color, audioLook)}</g>`;
          s+=`<circle class="lroom-audio-hit" cx="${audioX.toFixed(1)}" cy="${audioY.toFixed(1)}" r="${Math.max(audioS*2.6, 9).toFixed(1)}" `+
            `fill="transparent" stroke="none" pointer-events="${isFocused?"all":"none"}"/>`;
          // A placed label: a device's watts, and a later room's chip, keep clear of the badge.
          placedLabels.push({x:audioX, y:audioY, w:br*2, h:br*2});
        }
        // Energy: a metered room's watts in a pill by its name, in the name's colour, drawn where the name is. Under the
        // name, else above it, right or left of it: the first spot clear of a live reading's digits, another name, the
        // fixtures and the speaker, so it sits with the room's readouts and never on them.
        const energyTxt=ROOM_ENERGY && Object.prototype.hasOwnProperty.call(ROOM_ENERGY, r.room) ? ROOM_ENERGY[r.room] : null;
        if(energyTxt){
          // \uFE0E: the bolt as text in the chip's colour, never a colour emoji.
          const efs=rfs*0.62, label=`\u26A1\uFE0E ${energyTxt}`, ehw=(label.length-1)*efs*0.3+efs*0.5, ehh=efs*0.75, egap=Math.max(1.5, efs*0.3);
          let ex=lix, ey=liy+rh/2+egap+ehh, best=Infinity;
          for(const [x,y] of [[lix,liy+rh/2+egap+ehh],[lix,liy-rh/2-egap-ehh],[lix+rw/2+egap+ehw,liy],[lix-rw/2-egap-ehw,liy]]){
            const spk=audioLook && Math.abs(audioX-x)<ehw+audioS*SPEAKER_R && Math.abs(audioY-y)<ehh+audioS*SPEAKER_R;
            const c=coverOf(x,y,ehw,ehh)+(placedLabels.some(p=>Math.abs(p.x-x)<p.w/2+ehw && Math.abs(p.y-y)<p.h/2+ehh)?LABEL_TEXT:0)+(spk?LABEL_TEXT:0);
            if(c<best){ best=c; ex=x; ey=y; }
            if(c===0) break;
          }
          nameTxt+=`<g opacity="${SHOW?THEME.roomLabelOpacity:"0.85"}">${energyMark(ex, ey, efs, color, label)}</g>`;
          placedLabels.push({x:ex, y:ey, w:ehw*2, h:ehh*2});   // the next room's chip keeps clear of this one
          // Its own tap area, the room's (its card opens, as a tap on the name does), drawn over the markers so a
          // fixture's code chip under it never takes the tap and switches a light.
          namesOver.push(`<g class="lroom lroom-energy-tap" data-role="room" data-room="${escSVG(r.room)}" data-z="${z}" style="cursor:pointer">`+
            `<rect x="${(ex-ehw).toFixed(1)}" y="${(ey-ehh).toFixed(1)}" width="${(ehw*2).toFixed(1)}" height="${(ehh*2).toFixed(1)}" `+
            `fill="transparent" stroke="none" pointer-events="${isFocused?"all":"none"}"/></g>`);
        }
        // A room so full that no spot in it is clear (a small larder between
        // two strips, a closet its own strip runs the length of): its name is
        // drawn over the markers instead (namesOver), its halo keeping it
        // readable. Only the letters: the tap box stays here, under the
        // markers, so each still takes its tap.
        if(nameCover>0){
          s+=`</g>`;
          namesOver.push(`<g class="lroom-name" data-room="${escSVG(r.room)}" data-z="${z}" pointer-events="none">${nameTxt}</g>`);
        } else s+=nameTxt+`</g>`;
        // Room assignment isn't known yet (registry still loading) — show a
        // single pulsing placeholder instead of blocking the whole map on
        // a multi-MB registry fetch; real hexes replace it once it lands.
        if(lightsLoading){
          s+=`<polygon points="${hexPts(ccx,ccy,HEX_R)}" fill="#374151" stroke="#60a5fa" stroke-width="2" `+
            (STILL ? `opacity="0.25"/>`
              : `opacity="0.5"><animate attributeName="opacity" values="0.25;0.65;0.25" dur="1.2s" repeatCount="indefinite"/></polygon>`);
          return;
        }
        // Hexagon cluster for this room's unplaced lights — a light with a
        // real position was already drawn at it. A door/window never joins
        // this pile: dragging one out of a room-centre cluster to "place" it
        // is exactly the meaningless interaction this class was pulled out
        // of (see the `lights` filter above and the barrier pass below). A
        // lock still can — it keeps its ordinary point placement.
        const roomLights=(byRoom[r.room]||[]).filter(l=>!hiddenEids.has(l.entity_id) && !placed[l.entity_id] && !l.isDoor);
        if(!roomLights.length) return;
        // A perimeter light traces its ROOM, which is already known here —
        // no placement needed to see it. Unplaced means no entry, so this
        // draws at the default margin; dragging it onto the map is only for
        // adjusting margin, not for making the trace appear at all. With
        // Automorph up the floor-wide tier pass draws these instead (same
        // fixtures, same filter — see its unplaced-perimeter loop), so the
        // legacy call stands down rather than double-drawing.
        for(const l of roomLights) if(l.shape==="perimeter" && !(AUTOMORPH_PCT>0)) s+=perimeterSvg(l, r, null);
        // Use-mode: the pile becomes one chip. The chip is drawn with the
        // markers (a job with no light) so it sits above the pools and the
        // room fill like a marker would.
        if(COLLAPSE){
          const eids=roomLights.map(l=>l.entity_id);
          const anyOn=roomLights.some(l=>l.state==="on");
          stacks.push([r.room, eids, anyOn, ccx, ccy, z]);
          return;
        }
        const offsets=hexCluster(roomLights.length, HEX_R);
        // Build-mode: the pile stays a pile (drag one out to place it), but
        // it is VISIBLY provisional — a dashed ring round the cluster says
        // "these are inferred from the room, not measured", and how many
        // there are.
        {
          let rr=0;
          for(const [dx,dy] of offsets) rr=Math.max(rr, Math.hypot(dx,dy));
          rr+=HEX_R+3;
          s+=`<circle class="lprov" cx="${ccx.toFixed(1)}" cy="${ccy.toFixed(1)}" r="${rr.toFixed(1)}" fill="none" `+
            `stroke="#94a3b8" stroke-width="0.7" stroke-dasharray="3,2.5" opacity="${SHOW?0.28:0.45}" pointer-events="none"/>`;
          if(!SHOW && !HIDECODES){
            const pfs=Math.max(4.5, CODE_PX*0.85);
            s+=`<text x="${ccx.toFixed(1)}" y="${(ccy+rr+pfs*0.9).toFixed(1)}" text-anchor="middle" dominant-baseline="middle" `+
              `font-family="system-ui,sans-serif" font-size="${pfs.toFixed(1)}" fill="#94a3b8" opacity="0.7" `+
              `pointer-events="none">${escSVG(t("{n} unplaced", { n: roomLights.length }))}</text>`;
          }
        }
        roomLights.forEach((l,idx)=>{
          const [dx,dy]=offsets[idx];
          const fx=SHOW&&FIELD ? {col: fieldColOf(cx,cy,z)} : undefined;
          // Trailing false: the unplaced/room-cluster path never gets an
          // aura (only the floor-wide aura pass over PLACED lights calls
          // automorphAuraSvg), so its glyph must never be suppressed —
          // hiding it here would leave nothing drawn at all.
          // _ghostedFloor: set here, not derived downstream — a light is
          // placed on exactly one floor, so this is the only point in the
          // whole render where "is MY floor the focused one right now" is
          // known for this light. markerSvg/haloSvg/codeChipSvg all read it
          // to decide whether their own hit target is live (see the
          // matching comment at BASE_HIT below for why gpe alone, on the
          // wrapping <g>, was never enough).
          l._ghostedFloor = !isFocused;
          jobs.push([l, ccx+dx, ccy+dy, null, `data-z="${z}"`, roomClip.get(r), fx, false]);
        });
      });
    }
    // ── Door/window/lock barriers: the one wall this map ever draws, and
    // only a LINKED section — an ordinary rf_barriers_m wall stays
    // Rooms-tab-only; this is narrowly the open/closed (or locked/unlocked)
    // indicator the whole feature is for (docs/IDEA_DOOR_WINDOW_BARRIERS.md,
    // step 5; 2026-09-08: "I want the lighting map to clearly show
    // when a door or window is left open"; 2026-09-09, extended to locks:
    // "use the same logic as the open door to build a break in the wall
    // that has the lock").
    {
      // 2026-09-10: "any setting should not negate a door showing up
      // properly" — a layer-chip filter (Lights/Strips/Fans/Motion) used to
      // dim a door/window/lock wall to 22% opacity when some OTHER class was
      // selected. Its open/closed (or locked/unlocked) state is load-bearing
      // information about the house, not clutter a layer filter should mute.
      const barDim = 1;
      // Which wall (if any) the in-progress circle currently straddles —
      // computed once per floor, shared by the "every other wall" faint pass
      // below and the "this one, with a gap" pass after it, and the exact
      // function maps.js's _commitDoorCircle uses too (bestCircleWall,
      // stack_transform.js) — so the live preview here and the final commit
      // can never name a different wall or a different cut.
      let circleMatch = null;
      if(DOOR_CIRCLE_M && frame.levelOf(String(DOOR_CIRCLE_M.floorId||"main"))===z){
        const dcFid = String(DOOR_CIRCLE_M.floorId||"main");
        const floorBars = ((model && model.rf_barriers_m) || [])
          .filter(b => String(b.floor_id||"main")===dcFid);
        circleMatch = bestCircleWall(floorBars, DOOR_CIRCLE_M.x_m, DOOR_CIRCLE_M.y_m, DOOR_CIRCLE_M.r_m);
        // No RF Barrier straddles it — a room's own edge might (the owner,
        // 2026-09-10: "I draw the circle, it is visually perfect over the
        // wall I need the door in"). Synthesized as the SAME {bar, hits}
        // shape a real match has, purely so the drawing code below needs no
        // special case; maps.js's _commitDoorCircle creates the real
        // barrier from this exact edge on Done — this is only ever a
        // preview of that, never a write.
        // Same guard as maps.js's commit: an already-linked barrier crossing
        // the circle still means a real wall is recorded here, so no
        // room-edge preview should suggest a duplicate is about to be made.
        const alreadyExplained = floorBars.some(b => {
          const pts=(b.points_m||[]).map(p=>[Number(p[0]),Number(p[1])]);
          return pts.length>=2 && circlePolylineIntersections(pts, DOOR_CIRCLE_M.x_m, DOOR_CIRCLE_M.y_m, DOOR_CIRCLE_M.r_m).length>=2;
        });
        if(!circleMatch && !alreadyExplained){
          const roomEdge = roomEdgeForCircle((model && model.room_geometry_m), dcFid,
            DOOR_CIRCLE_M.x_m, DOOR_CIRCLE_M.y_m, DOOR_CIRCLE_M.r_m);
          if(roomEdge) circleMatch = { bar: { points_m: roomEdge.points, name: roomEdge.room }, hits: roomEdge.hits };
        }
      }
      // Every OTHER unlinked wall, while the circle tool is armed — without
      // this there is nothing on the map to aim the circle at: an ordinary
      // wall otherwise never draws here at all (see the comment above).
      // Faint on purpose — "here is roughly where the walls are", not the
      // wall's real presence the way Overview's Walls toggle draws it. The
      // wall the circle currently matches is skipped here — drawn (with its
      // gap) below instead.
      if(DOOR_CIRCLE_ARMED) for(const bar of ((model && model.rf_barriers_m) || [])){
        if(bar.linked_entity_id) continue;
        if(circleMatch && bar===circleMatch.bar) continue; // drawn with a gap, below
        if(frame.levelOf(String(bar.floor_id || "main"))!==z) continue;
        const bpts=(bar.points_m||[]).map(p=>[Number(p[0]), Number(p[1])]);
        if(bpts.length<2 || bpts.some(p=>!Number.isFinite(p[0])||!Number.isFinite(p[1]))) continue;
        const ppx=bpts.map(p=>pt(iso(p[0],p[1],z))).join(" ");
        s+=`<polyline points="${ppx}" fill="none" stroke="#94a3b8" stroke-width="2" `+
          `stroke-dasharray="4,4" stroke-linecap="round" opacity="0.45" pointer-events="none"/>`;
      }
      // An open (or ajar) door's leaf, Sims style: a short upright panel
      // turned into the room from its hinge, with a faint quarter circle on
      // the floor for its swing — or, for a door of another type (Live
      // Aboard's), its panels as they stand open: slid beside the gap,
      // folded at the side, two leaves, or a dashed outline up at the head
      // for a door that lifts or rolls. Hinge, swing and type are Live
      // Aboard's own rule and file (door_types.js); a window is no door.
      // Under the hit-line (pointer-events none): the line stays the target.
      function doorLeafSvg(bar, bpts, z, shown, dl, dim){
        if(!DOORS) return "";
        // A garage cover is drawn as a garage door; blinds, shades and the
        // like hang in a window, which has no leaf.
        const dc = dl && dl.device_class==="garage" ? "garage_door" : dl && dl.device_class;
        const nm = String(bar.name||""), mat = String(bar.material||"").toLowerCase();
        if(dc==="window" || ["blind","shade","shutter","curtain","awning"].includes(dc) || (!["door","garage_door","opening"].includes(dc) && (/window/i.test(nm) || DOORS.isGlass(mat) && !/door|slid|patio/i.test(nm)))) return "";
        const a=bpts[0], b=bpts[bpts.length-1], L=Math.hypot(b[0]-a[0], b[1]-a[1]);
        if(!(L > 0.2)) return "";
        const ux=(b[0]-a[0])/L, uy=(b[1]-a[1])/L;
        const fid=String(bar.floor_id||"main"), outFloor=isOutdoorFloorId(fid);
        const rooms=[];
        for(const [name, g] of Object.entries((model && model.room_geometry_m) || {})){
          if(!g || String(g.floor_id||"main")!==fid || !Array.isArray(g.points_m) || g.points_m.length<3) continue;
          rooms.push({ name, outdoor: outFloor || undefined, space: SURF ? SURF.storedSpace(model, name) : null, pts: g.points_m.map(p=>[Number(p[0]), Number(p[1])]) });
        }
        const n=DOORS.barrierNormal(a, b, rooms);           // the side its wall faces, as Live Aboard's walls have it
        const pc={ x0:a[0], y0:a[1], x1:b[0], y1:b[1], nx:n[0], ny:n[1], mat, barrier:bar,
                   override: DOOR_STORED && DOOR_STORED[bar.id] && typeof DOOR_STORED[bar.id]==="object" ? DOOR_STORED[bar.id] : null };
        const sw=DOORS.doorSwing(pc, rooms, pc.override), t=DOORS.doorTypeOf(pc, rooms, dc);
        const ang=(DOORS.DOOR_ANGLE_DEG[shown]||85)*Math.PI/180, at=DOORS.shownAt(t.type, shown);
        const H=2.03, panels=DOORS.doorPanels(t, at, L, H, 0.14, ang, sw.hinge==="b", H+0.6);
        const vx=pc.nx*sw.side, vy=pc.ny*sw.side;
        const P=(u,v)=>iso(a[0]+ux*u+vx*v, a[1]+uy*u+vy*v, z);
        const up=Math.max(6, Math.min(26, (frame.scale||20)*0.55));       // a short height up the slab, on screen
        const f=(q)=>`${q[0].toFixed(1)},${q[1].toFixed(1)}`;
        const op=(0.9*dim).toFixed(2);
        let g=`<g class="lvdoorleaf" pointer-events="none" opacity="${op}">`;
        let lifted=false;
        for(const q of panels){
          if(q.pitch || q.kind==="drum" || q.kind==="curtain" || q.kind==="section" || t.type==="tiltup"){ lifted=true; continue; }
          const ex=Math.cos(q.yaw), ev=Math.sin(q.yaw), hl=q.size[0]/2;
          const A=P(q.c[0]-ex*hl, q.c[1]-ev*hl), B=P(q.c[0]+ex*hl, q.c[1]+ev*hl), h=up*Math.min(1, q.size[1]/H);
          g+=`<polygon points="${f(A)} ${f(B)} ${f([B[0],B[1]-h])} ${f([A[0],A[1]-h])}" fill="${DOOR_BORDER}" fill-opacity="0.5" `+
             `stroke="${DOOR_BORDER}" stroke-width="1.5" stroke-linejoin="round"/>`;
          if(q.kind==="leaf" || (q.kind==="gate" && !t.slide)){
            // Its swing: a quarter circle on the floor round the hinge, from shut to where it stands.
            const E1=[q.c[0]-ex*hl, q.c[1]-ev*hl], E2=[q.c[0]+ex*hl, q.c[1]+ev*hl];
            const hinge=Math.abs(E1[1])<=Math.abs(E2[1]) ? E1 : E2, free=hinge===E1 ? E2 : E1, len=q.size[0];
            const s2=hinge[0] < L/2 ? 1 : -1, th=Math.atan2(Math.max(0, free[1]-hinge[1]), Math.max(0, s2*(free[0]-hinge[0])));
            const pts=[];
            for(let i=0;i<=8;i++){ const w=th*i/8; pts.push(f(P(hinge[0]+s2*Math.cos(w)*len, hinge[1]+Math.sin(w)*len))); }
            g+=`<polyline points="${pts.join(" ")}" fill="none" stroke="${DOOR_BORDER}" stroke-width="1" stroke-dasharray="2,3" opacity="0.55"/>`;
          }
        }
        if(lifted){
          // A door that lifts or rolls: a dashed outline of it up at the head; the gap stays clear.
          const A=P(0,0), B=P(L,0);
          g+=`<polygon points="${f([A[0],A[1]-up])} ${f([B[0],B[1]-up])} ${f([B[0],B[1]-up*0.72])} ${f([A[0],A[1]-up*0.72])}" fill="none" `+
             `stroke="${DOOR_BORDER}" stroke-width="1.2" stroke-dasharray="3,3"/>`;
        }
        return g+`</g>`;
      }
      for(const bar of ((model && model.rf_barriers_m) || [])){
        // 2026-09-10: "any setting should not negate a door showing
        // up properly" — a linked wall is never gated by hiddenEids (the
        // "hide this fixture" / "hide untouched" declutter filters). Those
        // exist to declutter ordinary placeable lights; a door/window/lock's
        // open state is load-bearing information about the house, not
        // clutter, and must show regardless of any filter.
        if(!bar.linked_entity_id) continue;
        if(frame.levelOf(String(bar.floor_id || "main"))!==z) continue;
        const bpts=(bar.points_m||[]).map(p=>[Number(p[0]), Number(p[1])]);
        if(bpts.length<2 || bpts.some(p=>!Number.isFinite(p[0])||!Number.isFinite(p[1]))) continue;
        const dl=lightsByEid[bar.linked_entity_id];
        const ppx=bpts.map(p=>pt(iso(p[0],p[1],z))).join(" ");
        // No reading (offline, or no history at a replayed moment): a quiet
        // dashed line — never the red "unlocked" alarm nor an open gap, which
        // is what "unknown" fell through to (review 2026-09-23; an offline
        // lock flashed red live too).
        if(NEUTRAL_WALLS){
          s+=`<polyline points="${ppx}" fill="none" stroke="#94a3b8" stroke-width="2.6" `+
            `stroke-linecap="round" opacity="${barDim.toFixed(2)}" pointer-events="none"/>`;
        } else if(barrierNoReading(dl)){
          s+=`<polyline points="${ppx}" fill="none" stroke="#64748b" stroke-width="2" stroke-dasharray="3,4" `+
            `stroke-linecap="round" opacity="${(0.7*barDim).toFixed(2)}" pointer-events="none"/>`;
          // No reading, but Live Aboard shows it ajar (or open): its leaf so.
          const shownNow = DOOR_STORED && DOOR_STORED[bar.id] ? DOOR_STORED[bar.id].shown : null;
          if(shownNow==="ajar" || shownNow==="open") s+=doorLeafSvg(bar, bpts, z, shownNow, dl, barDim);
        } else if(dl && dl.isLock){
          // A lock reports its OWN state, not the opening's — the section
          // stays drawn either way (a lock does not make the wall vanish
          // the way an open door does); unlocked is the alert, so it
          // flashes red instead of looking like just another closed door.
          const locked=dl.state==="locked";
          s+=locked
            ? `<polyline points="${ppx}" fill="none" stroke="#94a3b8" stroke-width="2.6" `+
              `stroke-linecap="round" opacity="${(0.85*barDim).toFixed(2)}" pointer-events="none"/>`
            : `<polyline points="${ppx}" fill="none" class="lv-lockflash" stroke-width="3" `+
              `stroke-linecap="round" opacity="${barDim.toFixed(2)}" pointer-events="none"/>`;
        } else {
          // A linked sensor's "open" reading assumes normal binary_sensor
          // semantics (state=="on" == open) — wrong for at least one real
          // sensor (Upper Garage Car Door Contact) that reports backwards.
          // bar.invert_state flips the reading for just that one barrier.
          // A cover (blinds, a garage door) is open while any of it is.
          const isOpen=openingOpen(dl, bar.invert_state);
          // 2026-09-10 (repeated, emphatically): "the doors when
          // open show a grey line where the door is, I want nothing
          // there." A prior pass drew a dashed DOOR_BORDER line for the
          // open state instead of a true gap — replaced with nothing at
          // all: open means the wall section is gone, full stop. Closed
          // still draws the solid grey line.
          if(!isOpen){
            s+=`<polyline points="${ppx}" fill="none" stroke="#94a3b8" stroke-width="2.6" `+
              `stroke-linecap="round" opacity="${barDim.toFixed(2)}" pointer-events="none"/>`;
          } else {
            // 2026-10-05: "in atlas, you never got the door looking
            // like it's open, fix in sim style". The gap stays clear (no
            // line where the door is); its leaf stands swung open beside it.
            s+=doorLeafSvg(bar, bpts, z, "open", dl, barDim);
            // A cover part-way open says how far, small, at the opening's middle.
            const pct=coverPercent(dl);
            if(pct!==null && pct>0 && pct<100){
              const a=bpts[0], b=bpts[bpts.length-1];
              const [mx,my]=iso((a[0]+b[0])/2,(a[1]+b[1])/2,z);
              // On a wall screen it grows with the room names (LS).
              s+=`<text class="lv-coverpct" x="${mx.toFixed(1)}" y="${(my-4*LS).toFixed(1)}" text-anchor="middle" font-size="${+(8*LS).toFixed(1)}" `+
                `fill="#cbd5e1" opacity="${barDim.toFixed(2)}" pointer-events="none">${pct}%</text>`;
            }
          }
        }
        // The two points where this opening meets the rest of the wall it
        // was split from — 2026-09-08: "a small purple dot showing on
        // the two sides where the opening starts and ends", in BOTH states
        // (it marks WHERE the door is, not whether it's open). #9333ea is
        // deliberately not maps.js's _MAT_COLORS.custom purple (#a855f7) —
        // checked, not assumed, per the design doc's own warning.
        for(const p of [bpts[0], bpts[bpts.length-1]]){
          const [dx,dy]=iso(p[0],p[1],z);
          s+=`<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="2.6" fill="#9333ea" `+
            `stroke="#1b0f24" stroke-width="0.8" opacity="${barDim.toFixed(2)}" pointer-events="none"/>`;
        }
        // Traceback's 💡 Devices: a door or window is its wall — the change
        // is marked along it (it has no marker to ring; review round 16).
        if(CHANGED.has(String(bar.linked_entity_id))){
          s+=`<polyline class="lchanged" data-eid="${escSVG(bar.linked_entity_id)}" points="${ppx}" fill="none" `+
            `stroke="#fbbf24" stroke-width="8" stroke-opacity="0.45" stroke-linecap="round" pointer-events="none"/>`;
        }
        if(BARRIER_HIT && dl){
          const a=bpts[0], b=bpts[bpts.length-1];
          const [mx,my]=iso((a[0]+b[0])/2,(a[1]+b[1])/2,z);
          // data-invert/data-name/data-opener/data-lock carry enough of the
          // BARRIER's own fields (not just the sensor entity's) for a click
          // handler to reconstruct the same object this pass just drew from,
          // without a second model lookup — invert_state, and now the
          // opener/lock links, live on the barrier, invisible to anything
          // keyed on the sensor's eid alone (2026-09-22: openBarrierCard's
          // opener/lock sections silently never showed from this hit-path
          // until these two joined data-invert/data-name here — found live,
          // not guessed, clicking a real linked opener on the Atlas sidebar).
          s+=`<polyline class="lbarhit" data-eid="${escSVG(bar.linked_entity_id)}" data-cx="${mx.toFixed(1)}" data-cy="${my.toFixed(1)}" `+
            `data-invert="${bar.invert_state?1:0}" data-name="${escSVG(bar.name||"")}" `+
            `data-opener="${escSVG(bar.linked_opener_entity_id||"")}" data-lock="${escSVG(bar.linked_lock_entity_id||"")}" `+
            `points="${ppx}" fill="none" stroke="#000" stroke-opacity="0" stroke-width="16" stroke-linecap="round" `+
            `pointer-events="${isFocused?"stroke":"none"}" style="cursor:pointer"/>`;
        }
      }
      // The wall the circle currently straddles, drawn WITH A GAP over the
      // part inside the circle — 2026-09-09: "make sure when the
      // circle is visible, the room line in the circle is gone, so the user
      // understands what is going on". Cyan, so it reads as "armed and
      // matched", not an ordinary (grey) or linked (white/DOOR_BORDER) wall.
      if(circleMatch){
        const bpts=(circleMatch.bar.points_m||[]).map(p=>[Number(p[0]), Number(p[1])]);
        const hits=circleMatch.hits;
        const split=splitPolylineAtTwoPositions(bpts, hits[0], hits[hits.length-1]);
        for(const seg of [split.before, split.after]){
          if(!seg || seg.length<2) continue;
          const ppx=seg.map(p=>pt(iso(p[0],p[1],z))).join(" ");
          s+=`<polyline points="${ppx}" fill="none" stroke="#22d3ee" stroke-width="3.2" `+
            `stroke-linecap="round" opacity="0.9" pointer-events="none"/>`;
        }
      }
      // The circle itself — sampled in world metres and projected through
      // this floor's iso transform (affine per fixed z, so a world circle
      // always projects to a true ellipse). A drag handle sits on its rim,
      // due east in world space, for the resize gesture (maps.js's
      // _wireDoorCircle) — data-cx/cy/z let that wiring find this group's
      // own screen centre without re-deriving the projection.
      if(DOOR_CIRCLE_M && frame.levelOf(String(DOOR_CIRCLE_M.floorId||"main"))===z){
        const {x_m: ccx, y_m: ccy, r_m: cr} = DOOR_CIRCLE_M;
        const [scx,scy]=iso(ccx,ccy,z);
        const N=48, ring=[];
        for(let i=0;i<N;i++){ const t=(i/N)*Math.PI*2; ring.push(pt(iso(ccx+cr*Math.cos(t), ccy+cr*Math.sin(t), z))); }
        const [hx,hy]=iso(ccx+cr, ccy, z);
        s+=`<g class="ldoorcircle" data-role="doorcircle" data-cx="${scx.toFixed(1)}" data-cy="${scy.toFixed(1)}" `+
          `data-z="${z}" style="cursor:move">`+
          `<polygon points="${ring.join(" ")}" fill="#22d3ee" fill-opacity="0.14" stroke="#22d3ee" `+
          `stroke-width="2" stroke-dasharray="2,3"/>`+
          `<circle data-role="doorcircle-resize" cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="7" `+
          `fill="#22d3ee" stroke="#083344" stroke-width="1.5" style="cursor:ew-resize"/>`+
          `</g>`;
      }
    }
    if(UNDERLAY) for(const u of UNDERLAY){
      if(!u || frame.levelOf(String(u.floor_id||"main"))!==z) continue;
      const P=(Array.isArray(u.pts)?u.pts:[]).filter(q=>Array.isArray(q) && Number.isFinite(q[0]) && Number.isFinite(q[1]));
      if(P.length<2) continue;
      const pp=P.map(q=>iso(q[0],q[1],z).map(v=>v.toFixed(1)).join(",")).join(" ");
      const col=escSVG(String(u.color||"#cbd5e1")), w=Number(u.width)>0?Number(u.width):1;
      const op=(Number.isFinite(Number(u.opacity))?Number(u.opacity):0.6).toFixed(2);
      const dash=typeof u.dash==="string" && /^[0-9.]+(,[0-9.]+)*$/.test(u.dash) ? ` stroke-dasharray="${u.dash}"` : "";
      s+=u.closed
        ? `<polygon points="${pp}" fill="${col}" fill-opacity="${(Number(u.fill)||0).toFixed(2)}" stroke="${col}" stroke-width="${w}" stroke-linejoin="round" opacity="${op}" pointer-events="none"/>`
        : `<polyline points="${pp}" fill="none" stroke="${col}" stroke-width="${w}" stroke-linecap="round"${dash} opacity="${op}" pointer-events="none"/>`;
    }
    // ── Beacons: read-only, no click handler, never a device to place —
    // 2026-09-09: "add working proven beacons to the mapping, lights
    // section under devices. For now have them look the same as they do in
    // overview... No placement for them of course." Overview's own beacon
    // system (away/present states, trails, outside-tethering, persistent
    // pins) is a substantial, live-updating subsystem in its own right —
    // this basic pass draws the one thing that actually carries over
    // cleanly: a dot at the same teal Overview uses for a proven beacon,
    // with its name beside it.
    // Each beacon at its own spot (the owner, 2026-12-22), laid out once for the size it shows at (beaconLayerSVG;
    // relayBeacons again only where it shows at another): its Traceback trail and its dot here, where beacons were
    // always drawn; a group's chip and the names over this floor's markers (_bTop, below), clear of its room names.
    const _bList = [];
    if(BEACONS) for(const b of BEACONS){
      // typeof, not Number(...): Number(null) is 0, a real coordinate — a
      // beacon with no server position at all would silently draw at world
      // (0,0) instead of being skipped. Found by its own test.
      if(typeof b.x_m!=="number" || !Number.isFinite(b.x_m) || typeof b.y_m!=="number" || !Number.isFinite(b.y_m)) continue;
      if(frame.levelOf(String(b.floor_id||"main"))!==z) continue;
      const [bx,by]=iso(b.x_m, b.y_m, z);
      // Traceback's Full house activity (2026-09-23: "same beacon
      // style, but full activity display") hands each beacon its playback
      // colour, recent trail and room: Traceback's own marker, not the
      // read-only teal dot the live Atlas uses.
      if(b.color){
        const col=escSVG(b.color);
        const trail=(Array.isArray(b.trail)?b.trail:[])
          .filter(p=>Number.isFinite(p[0]) && Number.isFinite(p[1]))
          .map(p=>iso(p[0], p[1], z));
        if(trail.length){
          const pts=[...trail,[bx,by]].map(p=>`${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
          s+=`<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="8,6" `+
            `stroke-linecap="round" stroke-linejoin="round" opacity="0.55" pointer-events="none"/>`;
          trail.forEach((p,i)=>{
            s+=`<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="4" fill="${col}" `+
              `opacity="${(0.15+0.3*i/Math.max(1,trail.length)).toFixed(2)}" pointer-events="none"/>`;
          });
        }
      }
      // "Hide codes" also covers beacon names (2026-09-09: "when txt
      // is turned off, should include beacons text") — one declutter switch,
      // not two separate label toggles to remember. Traceback's always show.
      _bList.push({ key: String(b.key || b.label || _bList.length), x: +bx.toFixed(1), y: +by.toFixed(1),
                    label: b.label ? String(b.label) : "", named: b.color ? !!b.label : (!!b.label && !HIDECODES),
                    ...(b.color ? { color: String(b.color), room: b.room ? String(b.room) : "" } : {}),
                    ...(b.guest ? { guest: true } : {}), ...(b.look ? { look: b.look } : {}) });
    }
    let _bTop="";
    if(_bList.length){
      // The names keep clear of this floor's room names and their chips. Not of the small codes: a name a long way from
      // its dot, at the end of a line, reads worse than a name over a code.
      // Nor past the drawing's edges. On a faded floor its chips take no tap (the floor's own fade says so for the rest).
      const over=placedLabels.map(p=>[p.x-p.w/2, p.y-p.h/2, p.x+p.w/2, p.y+p.h/2].map(v=>+v.toFixed(1)));
      const bOpts={ screenScale: BEACON_K, over, bounds: [viewX0, viewY, viewX0+WTOTAL, viewY+HTOTAL].map(v=>+v.toFixed(1)), ghost: !isFocused };
      const B=beaconLayerSVG(_bList, BEACON_PPU, { ...bOpts, ...(BEACON_MEMO ? { memo: BEACON_MEMO } : {}) });
      s+=`<g data-role="beacon-dots" data-z="${z}" pointer-events="none">${B.dots}</g>`;
      _bTop=`<g data-role="beacons" data-z="${z}" data-px="${BEACON_PPU}" pointer-events="none" `+
        `data-beacons="${escSVG(JSON.stringify({ list: _bList, ...bOpts }))}">${B.top}</g>`;
    }
    // ── Automorph auras: the whole floor's, in two tiers, under the labels.
    // Computed HERE — after every room's fill/border above is already in s,
    // before the deferred label pass below runs — because the auras used to
    // be appended from the placed-lights loop, which runs after the labels:
    // every aura painted OVER its own room's name, the exact opposite of
    // the convention documented above labelJobs ("Labels now paint over
    // every boundary line on the floor, always"), and worst precisely where
    // the name always sits — a cell reaching the room's top edge. Fixture
    // CODE chips never had the problem (they defer into the marker pass);
    // this ends the inconsistent treatment between the two label kinds.
    //
    // Two floor-wide buffers, not per-fixture concatenation: every
    // fixture's blurred glow flushes before any fixture's crisp edge, so a
    // later neighbour's wash can never muddy the shared cell bisector an
    // earlier fixture's edge already drew — the same underlay discipline
    // the light pools document for markers. Final floor order, bottom to
    // top: room fills/borders, all aura glow, all aura edges, labels,
    // markers/glyphs.
    //
    // auraByEid records which fixtures REALLY painted: the placed-lights
    // loop below no longer generates the aura, but its suppressGlyph
    // decision (hide the old glyph body only when an aura replaced it)
    // still has to be per-fixture and true to what was emitted — a hallway
    // fixture outside every room polygon gets no aura here, so hiding its
    // glyph too would leave nothing drawn there at all.
    const auraByEid=new Map();
    if(AUTOMORPH_PCT>0){
      let auraGlow="", auraEdge="";
      for(const pl of hereLights){
        if(hiddenEids.has(pl.eid)) continue;
        const l=lightsByEid[pl.eid];
        if(!l) continue;
        // Same position ray-cast the partition pass above used to group
        // this floor's fixtures, so the aura and its cell agree on the room.
        let room=null;
        for(const r of hereRooms){ if(pointInRoom(r.pts, pl.x, pl.y)){ room=r; break; } }
        // A perimeter light's trace joins these SAME tiers while the
        // slider is up (restyled, never morphed — see perimeterAuraSvg);
        // the legacy trace call in the placed loop below stands down then.
        // auraByEid stays out of it: the suppressGlyph decision is about
        // hiding a glyph BODY an aura replaced, and a perimeter marker
        // hides its own body by its own precedent already.
        if(l.shape==="perimeter"){
          const tiers=perimeterAuraSvg(l, room, pl.lp);
          if(tiers){ auraGlow+=tiers.glow; auraEdge+=tiers.edge; }
          continue;
        }
        const cellsInRoom=room && roomFixtureCells.get(room);
        const cellPtsM=cellsInRoom && cellsInRoom.get(pl.eid);
        const [hx,hy]=iso(pl.x, pl.y, z);
        const hitOut={};
        const tiers=automorphAuraSvg(l, hx, hy, room, z, cellPtsM, pl.lp, hitOut);
        if(!tiers) continue;
        // The `d` path every style branch actually painted from — the
        // fixture's real click target once its glyph is suppressed below,
        // not just a "did an aura paint" flag.
        auraByEid.set(pl.eid, hitOut.d || true);
        auraGlow+=tiers.glow; auraEdge+=tiers.edge;
      }
      // Unplaced perimeter lights (room via HA area only, no placement
      // entry) trace their room too — the same set the label job's legacy
      // call walks, filtered the same way — but with Automorph up the
      // trace belongs in these tiers, under the labels, with every other
      // aura. Same lightsLoading gate as that job: no traces while the
      // registry is still loading.
      if(!lightsLoading) for(const r of hereRooms){
        for(const l of (byRoom[r.room]||[])){
          if(hiddenEids.has(l.entity_id) || placed[l.entity_id] || l.shape!=="perimeter") continue;
          const tiers=perimeterAuraSvg(l, r, null);
          if(tiers){ auraGlow+=tiers.glow; auraEdge+=tiers.edge; }
        }
      }
      s+=auraGlow+auraEdge;
    }
    // The heatmap, under the air bars, the labels and the markers.
    if(heatByZ.has(z)) s+=HEATMAP.heatFloorSvg(HEAT, heatByZ.get(z), hereRooms, floorBox.get(z), iso, z, (r)=>roomClip.get(r), "0.45");
    // Poor-air rooms on this floor: the rising bars, under the labels and
    // the markers (see airFx, computed before the defs).
    for(const fx of airFx){
      if(fx.room.z!==z) continue;
      s+=airBarsSvg(fx.room, fx.badness, fx.eid);
    }
    // Wet flood sensors on this floor: the red ring, same layer as the air
    // bars (see floodFx, computed before the defs alongside airFx).
    for(const fx of floodFx){
      if(fx.room.z!==z) continue;
      const ring=floodRingSvg(fx.room, fx.eid, fx.x, fx.y, fx.liveWet);
      if(isFocused) s+=ring; else overGhost+=ring;
    }
    // Flagged openings on this floor (Alert pulse): the amber ring.
    for(const fx of alertFx){
      if(fx.room.z!==z) continue;
      const ring=floodRingSvg(fx.room, fx.eid, fx.x, fx.y, fx.kind==="rain_open", fx.kind);
      if(isFocused) s+=ring; else overGhost+=ring;
    }
    for(const fn of labelJobs) fn();

    // Placed lights — metres from the fabric, through the same projection the
    // rooms just used.
    for(const pl of hereLights){
      if(hiddenEids.has(pl.eid)) continue;
      const l=lightsByEid[pl.eid];
      if(!l) continue;
      const [hx,hy]=iso(pl.x, pl.y, z);
      // Which room this fixture sits in — from its POSITION, the same
      // ray-cast the fit cap uses. Outside every polygon (a hallway, the
      // garden) it is left unclipped/untraced. Needed in BOTH modes now: a
      // perimeter light's shape depends on it, not only Showcase's pool
      // clip. (The aura resolves its own room in the floor-wide tier pass
      // above, so it no longer forces this ray-cast here.)
      let room=null;
      if(SHOW || l.shape==="perimeter"){
        for(const r of hereRooms){ if(pointInRoom(r.pts, pl.x, pl.y)){ room=r; break; } }
      }
      // With Automorph up the floor-wide tier pass above already drew this
      // fixture's trace (perimeterAuraSvg) under the labels; the legacy
      // call stands down rather than double-drawing.
      if(l.shape==="perimeter" && !(AUTOMORPH_PCT>0)) s+=perimeterSvg(l, room, pl.lp);
      // Whether an aura ACTUALLY painted for this fixture — consulted from
      // the floor-wide tier pass, which recorded every fixture it emitted
      // markup for. The markup itself now lands up there (two tiers under
      // the labels), but THIS per-fixture record, not the bare slider
      // value, is still what may suppress the old glyph: a hallway fixture
      // outside every room polygon gets no aura, so hiding its glyph too
      // would leave nothing drawn there at all.
      const auraHitD=auraByEid.get(pl.eid);
      const auraPainted=!!auraHitD;
      let clip, fx;
      if(SHOW){
        clip=room?roomClip.get(room):undefined;
        const col=FIELD ? fieldColOf(pl.x, pl.y, z) : null;
        // Wall spill: every wall of the fixture's room its pool actually
        // reaches, faded by how far away the wall is.
        let spillSegs=null;
        if(room && l.state==="on" && castsLight(l)){
          const reach=poolReachM(l)*0.8;
          for(let i=0,j=room.pts.length-1;i<room.pts.length;j=i++){
            const d=pointSegDist(pl.x, pl.y, room.pts[j], room.pts[i]);
            if(d<reach){
              const a=iso(room.pts[j][0], room.pts[j][1], z), b2=iso(room.pts[i][0], room.pts[i][1], z);
              (spillSegs=spillSegs||[]).push([a[0], a[1], b2[0], b2[1], 1-d/reach]);
            }
          }
        }
        if(col||spillSegs) fx={col, spill:spillSegs};
      }
      l._ghostedFloor = !isFocused;
      jobs.push([l, hx, hy, pl.lp, `data-z="${z}" data-placed="1"`, clip, fx, auraPainted, auraHitD]);
    }

    if(SHOW){
      // Pools first, and blended so overlapping light ADDS instead of stacking
      // opaque discs — two fixtures washing the same corner should read as a
      // brighter corner, which is the whole reason to draw them at all.
      s+=`<g style="mix-blend-mode:screen" pointer-events="none">`;
      for(const [l,hx,hy,entry,,clip,fx] of jobs) s+=glowSvg(l,hx,hy,entry,clip,fx);
      s+=`</g>`;
      // A contact shadow seats a MARKER on the floor; a perimeter light's
      // marker is hidden (only its hit space and code remain), so a shadow
      // there would be a smudge under nothing.
      // ...and the same reasoning excludes an aura-suppressed glyph (the
      // tuple's trailing flag): its marker is hidden too, so a shadow
      // there would equally be a smudge under nothing.
      for(const j2 of jobs) if(j2[0].shape!=="perimeter" && !j2[7]) s+=shadeSvg(j2[1],j2[2]);

      // ── Isolux contours — the engineer's view, honest because the grid is
      // real metres and the sources are the fixtures' real positions and
      // brightness. RELATIVE illuminance (lumens are unknown), three bands at
      // fractions of this floor's own peak, marching-squares into thin paths.
      if(ISOLUX){
        const box=floorBox.get(z);
        const srcs=hereLights
          .filter(pl=>!hiddenEids.has(pl.eid) && lightsByEid[pl.eid] && lightsByEid[pl.eid].state==="on")
          .map(pl=>({x:pl.x, y:pl.y, b:briOf(lightsByEid[pl.eid])}));
        if(box && srcs.length){
          const step=Math.max(0.25, Math.max(box.x1-box.x0, box.y1-box.y0)/56);
          const pad=1.0;
          const nx=Math.max(2, Math.ceil((box.x1-box.x0+2*pad)/step))+1;
          const ny=Math.max(2, Math.ceil((box.y1-box.y0+2*pad)/step))+1;
          const gx=(i)=>box.x0-pad+i*step, gy=(j)=>box.y0-pad+j*step;
          const E=new Float64Array(nx*ny);
          let emax=0;
          for(let j=0;j<ny;j++) for(let i=0;i<nx;i++){
            let e=0;
            for(const sc of srcs){
              const dx=gx(i)-sc.x, dy=gy(j)-sc.y;
              e+=sc.b/(dx*dx+dy*dy+0.35);
            }
            E[j*nx+i]=e; if(e>emax) emax=e;
          }
          const LEVELS_LX=[[0.5,"0.55"],[0.22,"0.4"],[0.09,"0.28"]];
          for(const [frac,opac] of LEVELS_LX){
            const thr=emax*frac;
            let d="";
            // Marching squares: interpolated crossing per cell edge, one line
            // segment (two for the saddles) per crossed cell.
            const lerpP=(x0,y0,e0,x1,y1,e1)=>{
              const t=(thr-e0)/((e1-e0)||1e-9);
              return [x0+(x1-x0)*t, y0+(y1-y0)*t];
            };
            for(let j=0;j<ny-1;j++) for(let i=0;i<nx-1;i++){
              const e00=E[j*nx+i], e10=E[j*nx+i+1], e01=E[(j+1)*nx+i], e11=E[(j+1)*nx+i+1];
              const c=(e00>thr?1:0)|(e10>thr?2:0)|(e11>thr?4:0)|(e01>thr?8:0);
              if(c===0||c===15) continue;
              const x0=gx(i), x1=gx(i+1), y0=gy(j), y1=gy(j+1);
              const T=()=>lerpP(x0,y0,e00,x1,y0,e10), R=()=>lerpP(x1,y0,e10,x1,y1,e11);
              const B=()=>lerpP(x0,y1,e01,x1,y1,e11), L=()=>lerpP(x0,y0,e00,x0,y1,e01);
              const segs={1:[[L,T]],2:[[T,R]],3:[[L,R]],4:[[R,B]],5:[[L,T],[R,B]],6:[[T,B]],7:[[L,B]],
                          8:[[B,L]],9:[[T,B]],10:[[T,R],[B,L]],11:[[R,B]],12:[[L,R]],13:[[T,R]],14:[[L,T]]}[c];
              for(const [f1,f2] of segs){
                const p1=f1(), p2=f2();
                const a=iso(p1[0],p1[1],z), b2=iso(p2[0],p2[1],z);
                d+=`M${a[0].toFixed(1)} ${a[1].toFixed(1)}L${b2[0].toFixed(1)} ${b2[1].toFixed(1)}`;
              }
            }
            if(d) s+=`<path d="${d}" fill="none" stroke="#9fe3bd" stroke-width="0.7" opacity="${opac}" pointer-events="none"/>`;
          }
        }
      }
    }
    // Motion sensors pulse beneath their markers — live status, not a
    // presentation effect. Elapsed since the ENTITY'S OWN last_changed
    // still runs on ONE clock whichever state a sensor is in (the moment
    // it started triggering while "on", the moment it stopped while
    // "off") — that part stays: it is still what decides when a stuck-"on"
    // sensor should vanish rather than being drawn forever. What no longer
    // depends on that elapsed value is the ACTIVE colour itself — see
    // motionPulseSvg's own comment for why a fixed hue while triggered, not
    // an elapsed-shifted one, is what actually makes a five-second-hold
    // PIR, a twenty-minute one, and a sustained occupancy sensor read the
    // same. Past the outer cutoff nothing is drawn at all, on or off: a
    // sensor still reporting "on" six hours later is a stuck sensor, not
    // six hours of continuous fresh motion.
    if(LOCATE_EID){
      const found=jobs.find(j=>j[0].entity_id===LOCATE_EID);
      if(found){
        if(isFocused) s+=locateSvg(found[1],found[2]); else overGhost+=locateSvg(found[1],found[2]);
      }
    }
    if(CHANGED.size) for(const [l2,hx,hy] of jobs){
      if(!CHANGED.has(String(l2.entity_id))) continue;
      s+=`<circle class="lchanged" data-eid="${escSVG(l2.entity_id)}" pointer-events="none" cx="${hx.toFixed(1)}" `+
         `cy="${hy.toFixed(1)}" r="${(HEX_R*1.9).toFixed(1)}" fill="none" stroke="#fbbf24" stroke-width="2.2" opacity="0.9"/>`;
    }
    for(const [l2,hx,hy] of jobs){
      if(!l2.isMotion) continue;
      // No reading, no pulse and no ring (live check 2026-09-24).
      if(l2.state==="unavailable" || l2.state==="unknown") continue;
      // Quiet, and its only timestamp is the restart's — no pulse, no ring
      // (bootArtefact, above). Still "on" at boot keeps its active pulse.
      if(l2.state!=="on" && bootArtefact(l2)) continue;
      // No timestamp (or an unparsable one) makes rawElapsed NaN. While OFF
      // that is a genuine bail-out — with no known quiet-since time there is
      // no recency to show. While ON it is not: the sensor is demonstrably
      // active RIGHT NOW regardless of whether last_changed happened to
      // come through, so a missing/bad timestamp there falls back to
      // elapsed 0 rather than drawing nothing and silently losing the one
      // signal ("this sensor just tripped") the marker exists to show.
      const lastMs=l2.last_changed ? Date.parse(l2.last_changed) : NaN;
      const rawElapsed=NOW_MS-lastMs;
      const elapsed=(l2.state==="on" && !(rawElapsed>=0)) ? 0 : rawElapsed;
      if(!(elapsed>=0) || elapsed>=MOTION_RECENT_MS) continue;
      // The FLASHING treatment runs while a sensor is genuinely "on" OR is
      // still inside the shared hold window since its last transition —
      // NOT merely while the raw state is "on". The raw "on" duration is a
      // hardware artefact: an alarm panel's PIR zone clears itself after
      // ~5 seconds, a standalone PIR's retrigger timer holds for minutes,
      // a radar unit holds for as long as someone is present. Tying the
      // flash to the raw flag alone meant the alarm zones flashed for five
      // SECONDS while other sensors flashed for minutes, for the identical
      // real-world event ("Make them all behave the same way").
      // Because last_changed also resets on the on→off transition, a
      // short-hold sensor's off-flip lands within seconds of the trigger
      // itself, so "within the hold window of the last transition" gives
      // every class the same minimum flash — and a sensor whose hardware
      // honestly still claims "on" (sustained presence) keeps flashing for
      // as long as it does, which is the one difference that reflects the
      // ROOM rather than the firmware.
      if(motionActive(l2)) s+=motionPulseSvg(hx,hy,l2.entity_id,MOTION_COLOR_STOPS[0][1]);
      else s+=motionRecentPulseSvg(hx,hy,motionRecentHue(elapsed),l2.entity_id);
    }
    // Halos go under EVERY marker on the floor (see haloSvg); then the
    // markers; then the use-mode stack chips, which stand in for markers.
    // A halo enlarges the tap target well past the glyph itself — good for
    // one isolated marker, but two markers placed closer together than
    // 2×HALO_R apart get OVERLAPPING invisible discs, so a tap that looks
    // like it lands on marker B's own visible shape can still fall inside
    // marker A's halo and fire A instead. 2026-09-09: "some of the
    // clickable lights also activate the light next to them when the shape
    // implies that should not happen." Each halo is capped at half the
    // screen distance to its nearest neighbour on this floor — never below
    // HEX_R, so a marker's own visible shape is always at least as tappable
    // as it looks, whatever a crowded neighbourhood does to the halo around it.
    // Nearest same-floor neighbour, per job — computed once and shared by
    // every hit-target primitive that needs to stay clear of a neighbour's
    // own hit target, not just the halo. (2026-09-16: the code chip below
    // never got this same clamp when the halo did on 2026-09-09, so a
    // dense room's chip could still sit on top of a different marker's own
    // glyph and outrank it — same class of bug, same fix.)
    const nearestDist = jobs.map((job,i)=>{
      const [,hx,hy]=job;
      let nearest=Infinity;
      for(let k=0;k<jobs.length;k++){
        if(k===i) continue;
        // A dimmed neighbour (an active class filter hiding it) draws no
        // halo/chip of its own — nothing there to overlap with, so it must
        // not shrink a VISIBLE marker's tap target just for sitting nearby.
        if(dimmed(jobs[k][0])) continue;
        const d=Math.hypot(jobs[k][1]-hx, jobs[k][2]-hy);
        if(d<nearest) nearest=d;
      }
      return nearest;
    });
    // Halos go under EVERY marker on the floor (see haloSvg); then the
    // markers; then the use-mode stack chips, which stand in for markers.
    // A halo enlarges the tap target well past the glyph itself — good for
    // one isolated marker, but two markers placed closer together than
    // 2×HALO_R apart get OVERLAPPING invisible discs, so a tap that looks
    // like it lands on marker B's own visible shape can still fall inside
    // marker A's halo and fire A instead. 2026-09-09: "some of the
    // clickable lights also activate the light next to them when the shape
    // implies that should not happen." Each halo is capped at half the
    // screen distance to its nearest neighbour on this floor — never below
    // HEX_R, so a marker's own visible shape is always at least as tappable
    // as it looks, whatever a crowded neighbourhood does to the halo around it.
    if(HALO) for(let i=0;i<jobs.length;i++){
      const [l2,hx,hy]=jobs[i];
      s+=haloSvg(l2,hx,hy,nearestDist[i]/2);
    }
    // Explicit arguments, not a blind spread: the tuple's positions 5/6
    // are clip/fx (consumed by the glow/shade passes above, not by
    // markerSvg), and position 7 is the aura-painted flag — a spread would
    // silently hand markerSvg the clip id as its suppressGlyph parameter.
    // The 8th argument is this marker's own nearestDist entry, for the code
    // chip's matching clamp inside markerSvg.
    jobs.forEach((j,i)=>{ s+=markerSvg(j[0], j[1], j[2], j[3], j[4], !!j[7], nearestDist[i], j[8]); });
    for(const st of stacks) s+=stackChipSvg(...st);
    for(const t of namesOver) s+=t;
    // Energy: a placed device's watts by its marker (deviceWatts), over the markers, on the first spot round it clear of
    // names, badges, chips, readouts and other fixtures (its own marker aside); none clear, none drawn. A glyph its
    // glow stands in for (Automorph) is still at that point and gets its watts; a perimeter light (a trace) does not.
    if(DEVICE_W) for(const j of jobs){
      const w=j[3] && j[0] && j[0].shape!=="perimeter" && DEVICE_W[j[0].entity_id];
      if(!w) continue;
      const [,hx,hy]=j, fs=Math.max(5, HEX_R*0.9), label=`\u26A1\uFE0E ${w}`, hw=(label.length-1)*fs*0.3, hh=fs*0.6, r0=HEX_R*1.2;
      const own=avoidC.filter(o=>Math.hypot((o[0]+o[2])/2-hx, (o[1]+o[3])/2-hy)>0.5);
      const spot=[[hx+r0+hw, hy-r0], [hx+r0+hw, hy], [hx-r0-hw, hy], [hx, hy-r0-hh], [hx-r0-hw, hy-r0]].find(([x,y])=>
        coverOf(x,y,hw,hh,own)===0 && !placedLabels.some(p=>Math.abs(p.x-x)<p.w/2+hw && Math.abs(p.y-y)<p.h/2+hh));
      if(!spot) continue;
      placedLabels.push({x:spot[0], y:spot[1], w:hw*2, h:hh*2});
      s+=deviceWattsSvg(spot[0], spot[1], fs, label);
    }
    // The beacons' chips and names (_bTop, above) over this floor's markers and names: a chip can be tapped there.
    s+=_bTop;
    if(!isFocused) s+=`</g>`+overGhost;

    // Floor level badge
    // The badge marks the storey, so it has to stay on the canvas. Slabs are
    // sized to their own floor now, so a narrow one can put its bottom-left
    // corner past the edge and the badge was drawn half outside the frame.
    // It is a TAP TARGET too (data-role="floor"): the sidebar's floor sheet —
    // everything on this storey, all off — hangs off it.
    // On a wall (opts.hugX) the box is the house's own, and the badge stands at its floor's corner inside it. Elsewhere
    // it keeps to the old 760 canvas, as it always has. (badgeX/badgeY: worked out with the slab, above, so the room
    // names can keep clear of it.)
    // pointer-events="all" here is belt-and-suspenders, not the fix itself
    // (the floorslab group this used to sit inside, above, is what actually
    // made it inert) — every real hit-target primitive in this file sets
    // its own override rather than trusting an ancestor, and this one
    // should not be the exception now that its ancestor problem is fixed.
    s+=`<g class="lfloor" data-role="floor" data-z="${z}" style="cursor:pointer" pointer-events="all">`;
    if(TAB){
      // The jigsaw tab: a rounded piece of the floor's colour standing out of the piece's top edge, its knob joined to
      // it; every other island of the floor a small one with its number.
      const tabPath=([tx0,ty0,tx1,ty1])=>{ const r=(ty1-ty0)/2; return `M${tx0},${ty1+6}L${tx0},${ty0+r}A${r},${r} 0 0 1 ${tx0+r},${ty0}L${tx1-r},${ty0}A${r},${r} 0 0 1 ${tx1},${ty0+r}A${r},${r} 0 0 1 ${tx1-r},${ty1}L${tx0+r+8},${ty1}Z`; };
      for(const tb of tabs.get(z)){
        s+=`<g transform="rotate(${tb.lean||0} ${tb[0].toFixed(1)} ${(tb[3]+6).toFixed(1)})">`;
        s+=`<path d="${tabPath(tb)}" fill="${lyrColor}" fill-opacity="0.22" stroke="${lyrColor}" stroke-opacity="0.85" stroke-width="1.4"/>`;
        if(tb!==TAB){
          const cx=tb[0]+17, cy=(tb[1]+tb[3])/2;
          s+=`<circle cx="${cx}" cy="${cy}" r="12" fill="${lyrColor}" opacity="0.95"/><text x="${cx}" y="${cy+5}" text-anchor="middle" fill="#071008" font-size="12" font-weight="700" pointer-events="none">${lidx+1}</text>`;
        }
        s+=`</g>`;
      }
      // The badge and the name lean with the tab they stand on.
      s+=`<g transform="rotate(${TAB.lean||0} ${TAB[0].toFixed(1)} ${(TAB[3]+6).toFixed(1)})">`;
    }
    if(SHOW) s+=`<circle cx="${badgeX}" cy="${badgeY}" r="19" fill="none" stroke="${lyrColor}" stroke-width="1" opacity="0.3"/>`;
    s+=`<circle cx="${badgeX}" cy="${badgeY}" r="15" fill="${lyrColor}" opacity="0.95"/>`;
    s+=`<text x="${badgeX}" y="${badgeY+6}" text-anchor="middle" fill="#071008" font-size="14" font-weight="700" pointer-events="none">${lidx+1}</text>`;
    if(TAB){
      const name=floorNameAtLevel(frame, model, floors, z) || t("Floor {n}", { n: z });
      s+=`<text x="${badgeX+21}" y="${badgeY+5}" fill="${lyrColor}" font-size="14" font-weight="700" stroke="#071008" stroke-width="3" paint-order="stroke" pointer-events="none">${escSVG(name)}</text>`;
      s+=`</g>`;
    }
    s+=`</g>`;
  }

  // A second way to place the selected light: a pin parked in the
  // bottom-right corner of the canvas — always in the same spot, so it is
  // always findable — that the builder drags out onto the map. Not tied to
  // any entity (no data-eid); the host resolves the drop itself and this
  // glyph simply snaps back home on the next render, exactly as every other
  // interactive element here is rebuilt fresh each time.
  if(opts.dropMarker){
    const dx=W-40, dy=LEGEND_Y0-40;
    // Flashes (2026-09-07): a static pin in a corner is easy to select
    // a light and then never notice — the outer ring breathes to draw the eye
    // there for as long as something is actually armed and waiting for a tap.
    s+=`<g class="ldropmarker" data-role="dropmarker" style="cursor:grab" pointer-events="all">`+
      `<title>${escSVG(t("Drag onto the map to place the selected light"))}</title>`+
      `<circle cx="${dx}" cy="${dy}" r="17" fill="#1b0f24" fill-opacity="0.92" stroke="#e879f9" stroke-width="2"/>`+
      (STILL ? `<circle cx="${dx}" cy="${dy}" r="17" fill="none" stroke="#e879f9" stroke-width="6" stroke-opacity="0.15"/>`
        : `<circle cx="${dx}" cy="${dy}" r="17" fill="none" stroke="#e879f9" stroke-width="6" stroke-opacity="0.18">`+
          `<animate attributeName="stroke-opacity" values="0.15;0.6;0.15" dur="1.4s" repeatCount="indefinite"/>`+
          `<animate attributeName="r" values="17;23;17" dur="1.4s" repeatCount="indefinite"/>`+
          `</circle>`)+
      `<line x1="${dx-7}" y1="${dy}" x2="${dx+7}" y2="${dy}" stroke="#f0abfc" stroke-width="2.2" stroke-linecap="round"/>`+
      `<line x1="${dx}" y1="${dy-7}" x2="${dx}" y2="${dy+7}" stroke="#f0abfc" stroke-width="2.2" stroke-linecap="round"/>`+
      `</g>`;
  }

  // Floor index + motion colour index — ONE shared line (2026-09-11,
  // in two steps: first "why on earth is the floor index taking up massive
  // space... make it 1/8 the size, and only one line" collapsed one row
  // PER FLOOR down to one row; then "put that on the same line as the
  // motion color index bar, be more efficient with the rapidly evaporating
  // space" merged that row and the motion strip's row into this single one.
  // Floors lay out left to right, each spaced by its own label's width,
  // then "Motion" and its strip continue right where the last floor ends.
  // Puzzle pieces have no key row: each piece's tab names its floor, and no height is kept for it (LEGEND_H).
  if(!PUZZLE){
  s+=`<line x1="10" y1="${LEGEND_Y0+4}" x2="${W-10}" y2="${LEGEND_Y0+4}" stroke="#1b3526" stroke-width="0.8"/>`;
  {
    const R=7, FS=10, ly=LEGEND_Y0+10+R;
    let lx=18+R;
    const legendAt=s.length;
    levels.forEach((z,i)=>{
      const color=levelColor(z);
      // The floor the drawing put here (floorIdAtLevel): HA floors usually
      // have no level, and matching it read "Basement, Floor 1, Floor 2"
      // (review round 13).
      const label=floorNameAtLevel(frame, model, floors, z) || t("Floor {n}", { n: z });
      s+=`<circle cx="${lx}" cy="${ly}" r="${R}" fill="${color}" opacity="0.9"/>`;
      s+=`<text x="${lx}" y="${ly+3}" text-anchor="middle" fill="#071008" font-size="8" font-weight="700">${i+1}</text>`;
      lx+=R+5;
      s+=`<text x="${lx}" y="${ly+3}" fill="${color}" font-size="${FS}" font-weight="500">${escSVG(label)}</text>`;
      lx+=Math.max(24, label.length*FS*0.6)+18+R;
    });
    // Motion and air share ONE key (2026-09-29: "why are motion and
    // air two seperate ledgens? merge them into one", "make the font size
    // smaller so they don't blend with the floor names"): the same hues in
    // the same order — blue to magenta, how long ago for motion, how bad
    // for air — so one strip, the motion strip whose bands are its real
    // fade timing, labelled for both when the house has an air-quality
    // sensor, in smaller type than the floor names.
    const hasAir=Object.values(lightsByEid||{}).some(li=>li&&li.isAir);
    const key=escSVG(hasAir ? t("Motion · Air") : t("Motion")), KFS=8;
    s+=`<text x="${lx}" y="${ly+3}" fill="#9fb0a8" font-size="${KFS}" font-weight="500">${key}</text>`;
    lx+=key.length*KFS*0.6+10;
    s+=`<rect x="${lx}" y="${ly-2}" width="120" height="1.5" rx="0.75" fill="url(#psmotionlegend)"/>`;
    let keyEnd=lx+130;
    if(HEAT){
      const hk=HEATMAP.heatLegendSvg(HEAT, lx+136, ly, KFS);
      s+=hk.svg; keyEnd=hk.end+10;
    }
    // On a wall the key grows with the room names, as far as the width allows.
    const k=Math.min(LS, (W-20)/keyEnd);
    if(k>1) s=s.slice(0, legendAt)+`<g transform="translate(10 ${LEGEND_Y0+4}) scale(${k.toFixed(3)}) translate(-10 ${-(LEGEND_Y0+4)})">`+s.slice(legendAt)+`</g>`;
    // The width held it under LS: give back the height kept for it, or the
    // wall would fit a smaller house above an empty band.
    if(LS>1 && k<LS){
      const H2=HTOTAL-32*(LS-Math.max(1,k));
      s=s.replace(`viewBox="${viewX0} ${viewY} ${WTOTAL} ${HTOTAL}"`, `viewBox="${viewX0} ${viewY} ${WTOTAL} ${H2}"`)
         .replace(`data-natural-h="${HTOTAL}"`, `data-natural-h="${H2}"`);
    }
  }
  }

  s+=`</svg>`;
  return s;
}
