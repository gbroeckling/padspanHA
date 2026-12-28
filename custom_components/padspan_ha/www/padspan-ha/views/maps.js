// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html

// Shared stack transform (P2-5); query inherited from our own module URL so
// the ?b= cache-buster propagates (see docs/06_UI_CACHE_BUSTING.md).
const { deviceName } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// Escape, Tab and the focus for the builder's guide and the Point Align
// window (dialog_keys.js). Optional: missing, they close as they did.
const KEYS = await import(`./dialog_keys.js${new URL(import.meta.url).search}`).catch(() => null);
const { buyUrl: _licBuyUrl, proPrice: _licPrice, withAbout: _licAbout, LICENCE_PATH: _LIC_PATH, tierAtLeast: _tierAtLeast,
        surfacesForEdition: _surfacesForEdition, addonAllowed: _addonAllowed, addonPrice: _addonPrice, addonGate: _addonGate, vacuumAllowed: _vacuumAllowed,
        placementTier: _placementTier, freeBasics: _freeBasics, addonOfferSeen: _addonOfferSeen,
        atlasLayoutOf: _atlasLayoutOf, atlasLayoutSave: _atlasLayoutSave } =
  await import(`./editions.js${new URL(import.meta.url).search}`);
// Shared pan/zoom viewport (gap #11, best-in-class roadmap) — extracted
// from this file's own former _attachPanZoom, see pan_zoom.js's header.
const { attachPanZoom } =
  await import(`./pan_zoom.js${new URL(import.meta.url).search}`);
const { makeStackXform, mapXform, imageAr, fabricWorldRooms, mapFracToMetres,
        metresToMapFrac, placementFromColumns, placementStageAffine, worldGauge,
        nearestPointOnPolyline, splitPolylineAtTwoPositions,
        circlePolylineIntersections, bestCircleWall, roomEdgeForCircle,
        closedOutline, stretchAt, roomStretches, openGaps, wallsAlong, cutWallAlong, runsAlongOutline } =
  await import(`./stack_transform.js${new URL(import.meta.url).search}`);
// THE fabric frame — the Lights tab inverts drags through the exact function
// the renderer draws with, so the two cannot disagree.
const { fabricFrame, markerScale, markerRadiusPx, cmFromHandlePx, MAX_FIXTURE_CM,
        floorIdAtLevel, floorNameAtLevel, sceneColours, defaultPerimeterMarginM, shapeSvg, pointInPolygon } =
  await import(`./iso_lights.js${new URL(import.meta.url).search}`);
// THE shared Lights view (data pipeline, map card, index table) — used
// verbatim by the Lights sidebar panel, so the two tools always show the
// identical map; this tab layers the build tools on top of it.
const { ensureLightsRegistry, gatherLights, buildLightsMapCard, buildLightsTable, lightIsTouched,
        sunAmbient, spreadInRoom, createUndoStack, toggleEntity,
        wireUseSurface, openControlCard, controlApiFor, openBarrierCard, openRoomSheet, openFloorSheet, openActivityCalendar, setManyStates, doorInvertOf,
        isOutdoorFloorId, wireHoverHud, pressRing, HOLD_MS, PRESS_RING_MS,
        applyWholeHouse, layoutTierFor, ensureExactDevices, isExactEntity,
        vacationOptionsOf, vacationEndsText, la3dCannotHere, la3dPlansList, la3dCarryOpenings, peopleShownOn,
        withoutZigbeeDuplicates, releaseCard } =
  await import(`./lights_map.js${new URL(import.meta.url).search}`);
// The same Zigbee device in ZHA and Zigbee2MQTT (zigbee_twins.js): the sensor and lock
// pickers here leave the duplicate copy out. Optional: missing, every copy is offered.
const TW = await import(`./zigbee_twins.js${new URL(import.meta.url).search}`).catch(() => null);
const _noTwins = (ids, ctx, keep) => (TW ? TW.dropDuplicates(ids, ctx.state.settings, keep) : { ids, hidden: 0, via: "" });
// Fixture-shape vocabulary + derivation (the tab owns the manual override UI).
const { LIGHT_SHAPES, deriveLightShape, isControllable, deviceClassOf, hasControlCard, hasFixedGlyph, isDoorSensor } =
  await import(`./light_codes.js${new URL(import.meta.url).search}`);
// "Is this map-setup step done?" — shared with the Overview onboarding
// checklist (panel.js) so the two can never disagree about what's finished.
const { hasScale: _wizHasScale, hasRooms: _wizHasRooms, hasReceivers: _wizHasReceivers,
        undrawnAreaNames: _wizUndrawnAreas, planHasScale: _planHasScale, hasCalibration: _wizHasCal, placedReceivers: _placedReceivers,
        setupSteps: _setupSteps, nextStep: _nextSetupStep, stepDone: _stepDone, STEP_ABOUT: _STEP_ABOUT,
        planRoomed: _planRoomed, setupDone: _setupDone, firstOpenStep: _firstOpenStep, starterBoxes: _starterBoxes, planRooms: _planRooms } =
  await import(`./setup_status.js${new URL(import.meta.url).search}`);
// "Put my receivers in their rooms" (setup.js receiversBlock, the one block and command), where receivers are placed:
// Edit's Radios tool, so the Setup Wizard's receivers step too (review 2026-11-13, break 3).
const SETUP = await import(`./setup.js${new URL(import.meta.url).search}`).catch(() => null);
// What-if scanner placement (gap #9, best-in-class roadmap) — pure scoring,
// see its own header for why this isn't a duplicate of anything else here.
const { whatIfDelta } =
  await import(`./whatif_placement.js${new URL(import.meta.url).search}`);
// "Import from a robot vacuum" beside the .sh3d import (vacuum_import.js).
// Optional: a block that fails to load must not blank the Mapping tab.
// The Setup Wizard's "Put it on the map" (wizard_build.js) and the Tune
// planner it writes scanners with, given this module's own conversions.
// If either can't load, the Finish step just doesn't offer it.
const { planHouse, putOnMap } = await import(`./wizard_build.js${new URL(import.meta.url).search}`)
  .catch(() => ({ planHouse: null, putOnMap: null }));
const TSP = await import(`./tune_save_plan.js${new URL(import.meta.url).search}`).catch(() => null);
// Basic's focused views (views/focus.js): a link opens one tool or one card.
const FOCUS = await import(`./focus.js${new URL(import.meta.url).search}`);
if (TSP) TSP.tuneSavePlanInit({ mapFracToMetres, metresToMapFrac });
// "No floor plan? Ways to get one" on Mapping → Upload, and the phone's walk-through of a room scan (rough_plan.js).
const ROUGH = await import(`./rough_plan.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: rough_plan failed to load", err); return null; });
// Drawing rooms in Edit and Layout: corners land on other rooms' corners, edges, a grid; Straighten edges (room_snap.js).
const SNAP = await import(`./room_snap.js${new URL(import.meta.url).search}`);
// What a signal wall is made of (wall_materials.js, materials.py's twin): each word's dB and its line's colour.
const WM = await import(`./wall_materials.js${new URL(import.meta.url).search}`);
// Carry-along (plan_carry.js): a moved plan's line on its Library row, and the list of what could move with it.
const CARRY = await import(`./plan_carry.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: plan_carry failed to load", err); return null; });
// A room scan corrects its floor's plan, and the "size looks wrong" note (scan_correct.js): lines on the Library's rows.
const SCANFIX = await import(`./scan_correct.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: scan_correct failed to load", err); return null; });
// Lofts a room scan shows (scan_lofts.js): a line on the scan's Library row, the card under it.
const LOFTS = await import(`./scan_lofts.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: scan_lofts failed to load", err); return null; });
// Stairs a room scan shows (scan_stairs.js) and its history with a new scan's comparison (scan_history.js): lines on the
// scan's Library row; whether the floors sit over one another (floor_stack.js): a line at the top of the Library.
const STAIRS = await import(`./scan_stairs.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: scan_stairs failed to load", err); return null; });
const RESCAN = await import(`./scan_history.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: scan_history failed to load", err); return null; });
const STACK = await import(`./floor_stack.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: floor_stack failed to load", err); return null; });
const VACUUM = await import(`./vacuum_import.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: vacuum_import failed to load", err); return null; });
// The 90-day trial card, shared by every paid wall (trial_offer.js).
// Optional: a card that fails to load must not blank the Mapping tab.
// Let Claude draw your rooms (experimental): one line in the wizard's scale and rooms steps, where the rule offers it.
const AIW = await import(`./ai_wizard_offer.js${new URL(import.meta.url).search}`).catch(() => null);
// "Set this plan's scale now" after an upload, and the quiet "No scale yet" line (scale_nudge.js).
// Feet and inches where a plan is measured or checked (Settings → "Show lengths in feet and inches"): plan_measure.js's one copy.
const PM = await import(`./plan_measure.js${new URL(import.meta.url).search}`);
const NUDGE = await import(`./scale_nudge.js${new URL(import.meta.url).search}`).catch(() => null);
const { trialOfferFromCtx } = await import(`./trial_offer.js${new URL(import.meta.url).search}`)
  .catch(err => { console.warn("PadSpan: trial_offer failed to load", err); return { trialOfferFromCtx: () => null }; });
// The panel's words in its language (views/i18n.js; English is the key). So far
// the Setup Wizard's own frame: its steps, their words, Back / Skip / Next, Finish.
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`);

// "Not a leak sensor" on a leak alarm (issue #112; an administrator's, lights_map.js
// mayMarkNotLeak): one choice sent, the server makes it on its own lists, and the alarm goes at once.
function markNotLeakSensor(ctx, eid){
  return ctx.actions.settingsSet({ leak_sensor_choice: { entity_id: eid, choice: "not_leak" } })
    .then(() => ctx.actions.renderRooms())
    .catch((e) => ctx.toast(t("Could not save: {why}", { why: ctx.helpers.errorText(e) }), true));
}
// Feature tips (views/tips.js): a tip's quiet line on the Atlas builder, where the Atlas is adjusted. Optional.
const TIPS = await import(`./tips.js${new URL(import.meta.url).search}`).catch(() => null);
// Room connections (views/room_connections.js): which rooms you can walk between, a card on Layout. Optional: without it, none.
const RC = await import(`./room_connections.js${new URL(import.meta.url).search}`).catch(() => null);

// ── Maps View ────────────────────────────────────────────────────────────────
//
// This file implements the Maps view — the spatial foundation of PadSpan.
// Users upload floor plan images, place BLE scanner markers, draw room
// boundaries, align multiple floors into a unified 3D stack, and export
// the result.
//
// TABS:
//   Library   — browse uploaded maps by floor, compare them, delete with migration
//   Upload    — client-side image resize → PNG, crop tool, send base64 to backend
//   Edit      — place receivers (BLE scanners) + draw room boundary polygons
//   3D Stack  — floor assignment table, alignment overlay editor (drag/scale/
//               rotate), Point Align solver, tie-in system, 3D isometric preview
//   Lights    — hex-grid light control overlay on floor plans
//   Export    — download PNG/SVG/JSON backups, 3D building render
//   Help      — how-it-works reference
//
// KEY DESIGN DECISIONS:
//   • All coordinates are normalized 0–1 so they survive image resizing.
//   • Every map owns its placement, in metres (origin, size, rotation,
//     shear). There is no master map: an align moves the target map only.
//   • Tie-ins are stored alignment snapshots that act as constraints; the
//     conflict resolver averages or warns when new alignment diverges.
//   • Point Align uses a 6-DOF affine least-squares solver to compute
//     transform from matched point pairs (see _solvePtAlign).
//   • _ptAlign.active gates the 5s poll re-render to prevent the side-by-side
//     panels from being destroyed mid-interaction.

/** Mapping left for another view (panel.js _viewDrawn): its Atlas card ("builder") is off the page, and the
 *  Atlas module lets go of it (lights_map.js releaseCard). */
export function leave() {
  releaseCard("builder");
}

// ── Main Render Entry Point ──────────────────────────────────────────────────
// Dispatches to the active tab. Called every 5s by the poll cycle and on
// user-initiated state changes.
export function render(ctx){
  const { el, esc, pill, helpBtn } = ctx.helpers;
  const isBasic = ctx.state.complexity === "basic";
  const root = el("section",{id:"maps"});
  root.className = ctx.state.view==="maps" ? "" : "hidden";

  const maps = (ctx.state.maps && ctx.state.maps.list) ? ctx.state.maps.list : [];
  // The Rooms page's "Edit outline" (rooms.js sets _openRoom): open the plan
  // the room is traced on, when one is; else the one it picked by floor.
  const _openRoom = ctx.state.maps && ctx.state.maps._openRoom;
  if (_openRoom) {
    const tracedOn = maps.find(m => m.room_bounds && m.room_bounds[_openRoom]);
    if (tracedOn) ctx.state.activeMapId = tracedOn.id;
  }
  // A link to one receiver (?receiver=, panel.js): the plan it is placed on.
  const _openRx = ctx.state.maps && ctx.state.maps._openRadios && ctx.state.maps._openRadios.source;
  if (_openRx) {
    const placedOn = maps.find(m => (m.receivers || []).some(r => r && (r.source === _openRx || r.id === _openRx)));
    if (placedOn) ctx.state.activeMapId = placedOn.id;
  }
  const activeId = ctx.state.activeMapId || (maps[0] && maps[0].id) || null;
  const active = maps.find(m=>m.id===activeId) || null;

  // Basic, from a link (views/focus.js): just the part it is about, the
  // editor with one tool or the Floor Heights card, under a "← Back" bar.
  // No Mapping header or tab bar, so nothing leads into the rest of it.
  const focus = FOCUS.focusFor(ctx.state, "maps");
  if (focus) {
    root.appendChild(FOCUS.focusBar(ctx, focus));
    root.appendChild(_focused(ctx, focus, active, maps));
    return root;
  }

  // The phone's walk-through of a room scan (rough_plan.js): the whole of Mapping while it runs, as the wizard below is.
  if (ROUGH && ROUGH.walking(ctx)) {
    // Before the server has said whether this is the house or the demo, it is not yet known who may add a plan:
    // the link's walk-through waits, it is not thrown away (review 2026-11-16: the first draw comes before settings).
    if (ctx.state._dataModeKnown === false) { root.appendChild(el("div",{class:"card muted","data-rough":"walk-wait"}, t("One moment…"))); return root; }
    if (ctx.state.dataMode === "live" && ctx.hass?.user?.is_admin !== false && !ctx.state.kioskMode) {
      root.appendChild(ROUGH.walk(ctx, { toBase64: async (f) => _arrayBufferToBase64(await f.arrayBuffer()), floors: _houseFloors(ctx), rooms: _drawnRooms(ctx),
        onMade: (m) => _roughMade(ctx, m), onClose: () => ctx.actions.renderRooms(),
        onOtherWays: () => { if (ctx.actions.setMapsTab) ctx.actions.setMapsTab("upload"); } }));
      return root;
    }
    // Only an administrator, on the house's own data, can add a plan: said, with a way out (the person holding the
    // phone may well not be one; review 2026-11-16: the link showed plain Mapping and nothing else). Nothing picks up
    // where a scan left off here (rough_plan.js resumeNote): the walk-through isn't drawn.
    ctx.state._roughPlan.resume = false;
    if (!ctx.state.kioskMode) {
      const why = ctx.state.dataMode !== "live"
        ? t("This is the demo house. Switch to your own house (Data: Live, at the top) and open the link again.")
        : t("Adding a floor plan needs an administrator of this Home Assistant. Ask one to sign in on this phone, or to give the scan file to PadSpan themselves: Mapping → Upload → No floor plan? → Scan the floor.");
      const no = el("div",{class:"card","data-rough":"walk-no",style:"max-width:560px;margin:0 auto"},[
        el("div",{class:"h2",style:"font-size:20px"},t("Scan a floor with an iPhone or iPad")),
        el("div",{style:"font-size:16px;line-height:1.6;color:#cbd5e1;margin:8px 0"}, why)]);
      const ok = el("button",{class:"btn inline","data-rough":"walk-close",style:"font-size:16px;padding:12px 18px;min-height:48px"},t("Close"));
      ok.addEventListener("click", ()=>{ ctx.state._roughPlan.walk = null; ROUGH.forgetNote(); ctx.actions.renderRooms(); });
      no.appendChild(ok);
      root.appendChild(no);
      return root;
    }
    ctx.state._roughPlan.walk = null;            // a wall screen never shows it
  }

  // Setup Wizard — a guided walkthrough that takes over the whole Mapping
  // surface while active (see _wizard below). Short-circuits before the
  // normal tab bar so a household setting up a floor is never shown two
  // navigation systems at once.
  if (ctx.state._mapsWizard) {
    root.appendChild(_wizard(ctx, maps, isBasic));
    return root;
  }

  const tab = ctx.state.mapsTab || "library";
  const setTab = (t)=>ctx.actions.setMapsTab(t);

  // Basic mode: only Library + Upload tabs. The Lights tab is always there
  // otherwise: below the bright tier it shows the free lighting map (rooms,
  // floors, one marker per light — the same drawing the sidebar shows) with
  // the build tools withheld, so a keyless install still has a lights map to
  // look at and a place that says what a key adds. This used to hide the tab
  // without a key, which left PadSpan Bright's free program with no map at all.
  const tabDefs = isBasic
    ? [["library",t("Library")],["upload",t("Upload")]]
    : [["library",t("Library")],["upload",t("Upload")],["edit",t("Edit")],["stack",t("Line up floors")],["rooms",t("Layout")],["lights",t("Atlas builder")],["export",t("Export")],["help",t("Help")]];

  // Live Aboard's Furnish (P2), after Atlas: only while Live Aboard shows (the
  // switch on, at Pro or Bright Pro). Otherwise there is no such tab, the way
  // Basic leaves tabs out, and nothing of it is loaded.
  const furnishTab = !isBasic && ctx.state.settings?.atlas_3d_enabled === true && _tierAtLeast(ctx.state.settings?.tier, "pro");
  if (furnishTab) tabDefs.splice(tabDefs.findIndex(([id]) => id === "lights") + 1, 0, ["furnish", t("Furnish")]);
  else if (tab === "furnish") ctx.state.mapsTab = "lights";

  // If current tab is not in basic tab list, reset to library (a link's
  // part of another tab is the focus above)
  if(isBasic && tab !== "library" && tab !== "upload"){
    ctx.state.mapsTab = "library";
  }
  // Only an administrator can upload (the backend refuses anyone else).
  const isAdmin = ctx.hass?.user?.is_admin !== false;
  if(!isAdmin){
    tabDefs.splice(tabDefs.findIndex(([id]) => id === "upload"), 1);
    if(ctx.state.mapsTab === "upload") ctx.state.mapsTab = "library";
  }
  const activeTab = ctx.state.mapsTab || "library";
  // "Edit outline" is for the Edit tab only: anywhere else it is dropped.
  if (activeTab !== "edit" && ctx.state.maps) ctx.state.maps._openRoom = null;
  // The Room connections card is kept while Layout is open; leaving it, the next visit reads them anew.
  if (activeTab !== "rooms" && ctx.state.maps) ctx.state.maps._roomConn = null;
  // The first-scale screen _openMeasure asked for belongs to Edit on that plan: leaving either ends it.
  // It lives through ONE render elsewhere before it is first shown (review 2026-11-11: _openForEdit's mapsSetActive
  // renders at once, still on the Library, before setMapsTab("edit")); once shown, leaving ends it.
  { const fs = ctx.state._firstScale;
    if (fs && activeTab === "edit" && active && active.id === fs.mapId) fs.shown = true;
    else if (fs && (fs.shown || fs.waited)) ctx.state._firstScale = null;
    else if (fs) fs.waited = true; }

  const tabs = el("div",{class:"tabs"}, tabDefs.map(([id,label])=>_tabBtn(id,label,activeTab,setTab)));
  _tabsMore(tabs);
  const _setupShown = !!(_surfacesForEdition(["setup"], ctx.state.settings).length && ctx.actions.showView);
  // The Library's empty state (_library): its Start Setup Wizard is Setup's first step.
  const _noPlansYet = activeTab === "library" && !maps.length && ctx.state.dataMode === "live";

  // The text takes what is left and wraps by word; Refresh keeps its width
  // (on a phone it squeezed to one letter per line).
  const header = el("div",{class:"card"},[
    el("div",{style:"display:flex;align-items:center;gap:10px;justify-content:space-between"},[
      el("div",{style:"flex:1 1 auto;min-width:0"},[
        el("div",{class:"card-head"},[
          el("div",{style:"font-weight:700;font-size:16px"},t("Mapping")),
          helpBtn("maps"),
        ]),
        el("div",{class:"muted"}, isBasic
          ? t("Upload a photo of your floor plan to visualise where your Bluetooth receivers are placed.")
          : t("Upload floorplans (any image type, or a PDF), auto-size to PNG, then place BLE receivers. Export maps + receiver layout.")),
      ]),
      el("div",{style:"display:flex;gap:8px;align-items:center;flex:none"},[
        el("button",{class:"btn inline", style:"white-space:nowrap", onclick:()=>ctx.actions.mapsRefresh()}, t("Refresh")),
        // The guided Setup (views/setup.js), where this build shows it; not
        // over the Library's "No floor plans yet", whose button opens it.
        ...(_setupShown && !_noPlansYet
          ? [el("button",{class:"btn inline", style:"white-space:nowrap", "data-setup-link":"maps",
              title:t("Plan, scale, rooms, floors, receivers, your phone or watch and calibration, one step at a time"),
              onclick:()=>ctx.actions.showView("setup")}, t("Setup"))] : []),
      ])
    ]),
    tabs,
  ]);
  if(!isAdmin) header.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-top:8px"},t("Only an administrator can add or change floor plans.")));

  const body = el("div",{},[
    activeTab==="library" ? _library(ctx, maps, activeId, helpBtn, isBasic) :
    activeTab==="upload" ? _upload(ctx, helpBtn, isBasic) :
    activeTab==="edit" ? _editOrFirstScale(ctx, active, maps) :
    activeTab==="stack" ? _stack(ctx, maps, helpBtn) :
    activeTab==="rooms" ? _roomsTab(ctx, maps) :
    activeTab==="lights" ? _lightsTab(ctx, maps, active) :
    activeTab==="furnish" ? _lightsTab(ctx, maps, active) :
    activeTab==="export" ? _export(ctx, active, maps) :
    _help(ctx),
  ]);

  root.appendChild(header);
  root.appendChild(body);
  return root;
}

// A focused part (views/focus.js), in Basic: Edit with the one tool the link
// is about (rooms: that room's outline; receivers: that receiver's place and
// height), or 3D Stack's Floor Heights card on its own.
function _focused(ctx, f, active, maps){
  const { el } = ctx.helpers;
  if (f.tab === "edit") return _edit(ctx, active, maps, { tools: [f.part], focused: true });
  if (f.part === "floor_heights") return el("div",{class:"card","data-focus-part":"floor_heights"},[_floorHeights(ctx)]);
  return el("div",{class:"card muted","data-focus-missing":f.part},t("This isn't available on this install."));
}

// ── Tab Button Helper ─────────────────────────────────────────────────────────
function _tabBtn(id,label,active,setTab){
  const b = document.createElement("button");
  b.className = "tab" + (active===id ? " active" : "");
  b.textContent = label;
  b.addEventListener("click", ()=>setTab(id));
  return b;
}

// Where the tab strip is one row that scrolls sideways (the 2025 skin on a
// narrow screen), a tab cut off at the edge ("Atl") gave no sign of more. The
// strip is marked more-start / more-end while tabs lie past that edge, and
// the skin fades the edge (styles-2025.css). No mark where every tab fits.
function _tabsMore(tabs){
  const mark = () => {
    const past = tabs.scrollWidth - tabs.clientWidth;
    tabs.classList.toggle("more-start", past > 1 && tabs.scrollLeft > 1);
    tabs.classList.toggle("more-end", past > 1 && tabs.scrollLeft < past - 1);
  };
  tabs.addEventListener("scroll", mark, { passive: true });
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(mark).observe(tabs);
}

// Sentinel floor_id for outdoor/exterior maps — treated specially in the
// 3D stack (fitted inside the indoor bounding box rather than its own slab).
const OUTSIDE_FLOOR_ID = "__outside__";
const WALLS_GUIDE_URL = "https://github.com/gbroeckling/padspanHA/blob/main/docs/WALLS_GUIDE.md";
function _isOutsideMap(m) { return (m.floor_id || "") === OUTSIDE_FLOOR_ID; }

// An HA floor may be called Outside too: two headings or buttons mustn't read
// the same. Pass only the floors that get one on this screen.
function _outsideLabel(floors) {
  return floors.some(f => String(f.name || "").trim().toLowerCase() === "outside") ? t("Outside (Exp.)") : t("Outside");
}

// Resolve a floor_id to a human-readable name from the HA floor registry.
function _floorName(ctx, floor_id){
  const floors = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
  const id = String(floor_id || "").trim();
  if(!id) return "—";
  if(id === OUTSIDE_FLOOR_ID) return t("Outside (Exp.)");
  const f = floors.find(x=>String(x.id)===id);
  return f ? (f.name || f.id) : id;
}

// ── Compare All Maps ─────────────────────────────────────────────────────────
// Cross-map room-boundary comparison.  For every pair of visible maps that
// share the same room name, transforms the room centroid from each map into
// world coordinates (via the map's stack transform) and computes the Euclidean
// distance.  The worst-case error across all room pairs is the headline metric.
//
// Hidden maps (via the 3D Stack visibility toggle) are excluded so the user can
// remove a suspect map and re-run to see if the error drops.
function _compareAllMaps(ctx, maps, resultDiv) {
  const { el } = ctx.helpers;
  resultDiv.innerHTML = "";

  const hiddenIds = (ctx.state.maps && ctx.state.maps._hiddenMapIds) || new Set();
  const visMaps = maps.filter(m => !hiddenIds.has(m.id));
  if (visMaps.length < 2) {
    resultDiv.appendChild(el("div",{style:"padding:10px;font-size:12px;color:#f59e0b"},
      "Need at least 2 visible maps to compare. Toggle visibility in the Line up floors tab."));
    return;
  }

  // Compute world-coordinate centroid for each room on each map, through each
  // map's placement. Null for a map with no placement — a picture nobody has
  // measured or placed has no world position to compare with anyone else's.
  const _worldCentroid = (map, cx, cy) => {
    const xf = mapXform(ctx.state.model, map);
    return xf ? xf.mapPt(cx, cy) : null;
  };

  // Build {roomName: [{map, wx, wy}]} for all visible maps. A plan with no
  // placement is skipped and named under the result: destructuring its null
  // centroid threw, and Compare Maps showed nothing at all.
  const roomEntries = {};
  const notPlaced = [];
  for (const m of visMaps) {
    if (!mapXform(ctx.state.model, m)) {
      if (Object.keys(m.room_bounds || {}).length) notPlaced.push(m.name || m.id);
      continue;
    }
    for (const [rname, b] of Object.entries(m.room_bounds || {})) {
      let cx = 0.5, cy = 0.5;
      if (b.type === "circle") {
        cx = b.cx || 0.5; cy = b.cy || 0.5;
      } else if (b.type === "poly" && b.points && b.points.length >= 3) {
        cx = b.points.reduce((s, p) => s + p[0], 0) / b.points.length;
        cy = b.points.reduce((s, p) => s + p[1], 0) / b.points.length;
      }
      const w = _worldCentroid(m, cx, cy);
      if (!w) continue;
      const [wx, wy] = w;
      if (!roomEntries[rname]) roomEntries[rname] = [];
      roomEntries[rname].push({ map: m, wx, wy, cx, cy });
    }
  }

  // For each room that appears on 2+ maps, compute pairwise error
  const pairs = [];
  let worstErr = 0, worstRoom = "", worstMaps = "";
  for (const [rname, entries] of Object.entries(roomEntries)) {
    if (entries.length < 2) continue;
    for (let i = 0; i < entries.length; i++) {
      for (let j = i + 1; j < entries.length; j++) {
        const a = entries[i], b = entries[j];
        const dx = a.wx - b.wx, dy = a.wy - b.wy;
        const dist = Math.sqrt(dx * dx + dy * dy);
        const pct = Math.round(dist * 1000) / 10; // % of one world unit: the rating
        pairs.push({ room: rname, mapA: a.map.name || a.map.id, mapB: b.map.name || b.map.id, dist, pct });
        if (dist > worstErr) {
          worstErr = dist;
          worstRoom = rname;
          worstMaps = (a.map.name || a.map.id) + " vs " + (b.map.name || b.map.id);
        }
      }
    }
  }

  const notPlacedNote = () => notPlaced.length
    ? el("div",{"data-compare-not-placed":"",style:"padding:4px 10px;font-size:11px;color:#f59e0b"},
        "Not placed yet, so not compared: " + notPlaced.join(", ") + ".")
    : null;

  if (!pairs.length) {
    resultDiv.appendChild(el("div",{style:"padding:10px;font-size:12px;color:#94a3b8"},
      "No shared rooms found between visible maps. Room names must match exactly."));
    const n = notPlacedNote();
    if (n) resultDiv.appendChild(n);
    return;
  }

  // Sort worst-first
  pairs.sort((a, b) => b.dist - a.dist);
  const avgErr = pairs.reduce((s, p) => s + p.dist, 0) / pairs.length;
  const worstPct = Math.round(worstErr * 1000) / 10;

  // Rating
  const _rating = (pct) => pct < 2 ? ["Excellent", "#52b788"] : pct < 5 ? ["Good", "#7dd3fc"] : pct < 10 ? ["Fair", "#f59e0b"] : ["Poor", "#f87171"];
  const [overallLabel, overallColor] = _rating(worstPct);
  // The distances are in world units (metres over the house's gauge), so they
  // read "%" of nothing anyone could see: shown in metres. The rating is as it
  // was, a share of one world unit, and its limits are shown in metres too.
  // (Every pair went through mapXform, which needs the gauge.)
  const mPerUnit = (worldGauge(ctx.state.model) || {}).m_per_unit || 0;
  const _m = (worldDist) => (worldDist * mPerUnit).toFixed(2) + " m";

  // Build result card
  const card = el("div",{style:"margin-top:10px;padding:12px;border-radius:8px;background:#071210;border:1px solid " + overallColor + "44"});

  // Headline
  const headline = el("div",{style:"display:flex;align-items:center;gap:10px;flex-wrap:wrap"});
  headline.appendChild(el("span",{style:"font-size:14px;font-weight:700;color:" + overallColor}, overallLabel));
  headline.appendChild(el("span",{style:"font-size:12px;color:#94a3b8"},
    "Worst error: " + _m(worstErr) + " (" + worstRoom + ")"));
  headline.appendChild(el("span",{style:"font-size:11px;color:#64748b"},
    "Avg: " + _m(avgErr) + " across " + pairs.length + " room pair(s)"));
  card.appendChild(headline);
  card.appendChild(el("div",{"data-compare-limits":"",style:"font-size:11px;color:#64748b;margin-top:2px"},
    "For this house: Excellent under " + _m(0.02) + ", Good under " + _m(0.05) + ", Fair under " + _m(0.10) + "."));

  // Detail table
  const table = el("div",{style:"margin-top:8px;font-size:11px;font-family:monospace"});
  for (const p of pairs.slice(0, 20)) {
    const [lbl, col] = _rating(p.pct);
    const row = el("div",{style:"display:flex;flex-wrap:wrap;gap:0 8px;padding:2px 0;border-bottom:1px solid #1a2a1a"});
    row.appendChild(el("span",{style:"width:100px;color:" + col + ";font-weight:600"}, _m(p.dist)));
    row.appendChild(el("span",{style:"flex:1 1 120px;color:#e2e8f0"}, p.room));
    row.appendChild(el("span",{style:"color:#64748b"}, p.mapA + " vs " + p.mapB));
    table.appendChild(row);
  }
  if (pairs.length > 20) {
    table.appendChild(el("div",{style:"color:#64748b;padding:4px 0"}, "...and " + (pairs.length - 20) + " more"));
  }
  card.appendChild(table);
  { const n = notPlacedNote(); if (n) card.appendChild(n); }

  // Tip
  if (worstPct > 5) {
    const tip = el("div",{style:"margin-top:8px;font-size:11px;color:#f59e0b"});
    tip.textContent = "Tip: Hide the worst map in Line up floors → Floor Assignment, then re-run Compare to isolate it. " +
      "Worst offender: \"" + worstRoom + "\" between " + worstMaps + ".";
    card.appendChild(tip);
  }

  // Close button
  const closeBtn = el("button",{class:"btn inline",style:"margin-top:8px;font-size:11px",onclick:()=>{resultDiv.innerHTML="";}}, "Close");
  card.appendChild(closeBtn);

  resultDiv.appendChild(card);
}

// ── Library Tab ──────────────────────────────────────────────────────────────
// Lists all uploaded maps, grouped by floor, with thumbnails and action
// buttons. Each row shows receiver count, dimensions, floor, whether a
// coverage gap was detected, and its placed size (or "not placed"). Includes
// the undo-migration banner.
// Basic has only Library and Upload in its tab bar, and render() puts any
// other tab straight back to Library. So in Basic, Open did nothing at all,
// with no sign why (Jay, 2026-10-04, placing a BLE proxy he had missed). In
// Basic it opens the plan in the Setup Wizard at its scale step: Basic's own
// way through a plan (scale, rooms, scanners), each step with only its tool.
// Advanced and Development open Edit.
function _openForEdit(ctx, mapId, wiz = {}){
  ctx.actions.mapsSetActive(mapId);
  if (ctx.state.complexity === "basic") {
    ctx.state._mapsWizard = { step: 2, mapId, ...wiz };
    ctx.actions.renderRooms();
    return;
  }
  ctx.actions.setMapsTab("edit");
}

// The one rule for a plan's first scale (owner, 2026-11-13, D1): a plan with
// no scale gets the one-length screen (scale_nudge.js); one that has a scale
// is measured again in Edit → Measure. `offered` also keeps it to an
// administrator on the house's own data, never a wall screen.
const _firstScale = (ctx, map) => !!(NUDGE && map && NUDGE.offered(ctx, map));

// "Measure this plan", every door to it: the Library's and Setup's "No scale
// yet: Measure", the Plans tool's floors with no scale, 3D Stack's reference
// with none, Basic's upload. `door`: where it came from (counted at Save).
// A first scale: Basic's wizard step 2, Advanced Edit, each showing the
// one-length screen on that plan. A plan that has a scale: the plan opened as
// Open does, on the Measure tool (Basic's wizard step 2 is Measure already;
// Advanced, Edit's one-shot _openMode, or the tool itself when that plan's
// draft is already open).
function _openMeasure(ctx, mapId, door = "reminder"){
  const ms = ctx.state.maps || (ctx.state.maps = {});
  if (_firstScale(ctx, (ms.list || []).find(m => m.id === mapId))) {
    if (ctx.state.complexity !== "basic") ctx.state._firstScale = { mapId, door };
    _openForEdit(ctx, mapId, { door });
    return;
  }
  if (ctx.state.complexity !== "basic") {
    if (ms._draftMapId === mapId) { ms._mode = "measure"; ms._measurePts = []; ms._drawing = null; ms._selectedRxId = null; }
    else { ms._openMode = "measure"; ms._measurePts = []; ms._measurements = []; }
  }
  _openForEdit(ctx, mapId);
}

// A plan's "updated" stamp (the server's ISO time, in UTC) as this browser's
// own date and time; anything that is not a time is shown as it came.
function _whenUpdated(stamp){
  const d = stamp ? new Date(stamp) : null;
  if (!d || Number.isNaN(d.getTime())) return String(stamp || "");
  return d.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function _library(ctx, maps, activeId, helpBtn, isBasic){
  // Which plans were moved with things still where they stood: read when a placement changes, never on a poll.
  if (CARRY) CARRY.ensure(ctx, JSON.stringify((ctx.state.model && ctx.state.model.map_transforms) || {}));
  const { el } = ctx.helpers;
  helpBtn = helpBtn || (()=>null);
  const _compareResultDiv = el("div",{});
  const wrap = el("div",{class:"card"},[
    el("div",{class:"card-head"},[
      el("div",{style:"display:flex;align-items:center;gap:10px;flex-wrap:wrap"},[
        el("div",{class:"muted"}, isBasic ? "Your floor plans" : "Maps Library"),
        el("div",{class:"muted"},`${maps.length} map${maps.length === 1 ? "" : "s"}`),
        ...(!isBasic && maps.length >= 2 ? [el("button",{class:"btn inline",style:"font-size:11px;padding:2px 10px;background:#0a1a2a;border-color:#1e4976;color:#7dd3fc",
          onclick:()=>{ _compareAllMaps(ctx, maps, _compareResultDiv); }
        }, "Compare Maps")] : []),
        ...(maps.length ? [el("button",{class:"btn inline",style:"font-size:11px;padding:2px 10px",
          onclick:()=>{ ctx.state.activeMapId = null; ctx.state._mapsWizard = { step: 1, mapId: null }; ctx.actions.renderRooms(); }
        }, "+ Add a floor")] : []),
      ]),
      helpBtn("maps_library"),
    ]),
    _compareResultDiv,
  ]);

  // Sample mode: the sample house's measured floor plans (sample_house.js),
  // read-only (panel.js refuses every save); the small demo house's drawing
  // when that house could not load.
  if(ctx.state.dataMode !== "live"){
    // "sample" before any settings answer is only the default (#88).
    if(!ctx.state._dataModeKnown){
      wrap.appendChild(el("div",{class:"muted",style:"margin-top:8px;font-size:12px"}, "Connecting to Home Assistant…"));
      return wrap;
    }
    if(!maps.some(m => /^estate_/.test(String(m.id || "")))) return _sampleDemo(ctx);
    wrap.appendChild(el("div",{class:"muted","data-maps-note":"sample",style:"margin-top:8px;font-size:12px"},
      "Sample mode: these are the sample house's floor plans, shown read-only. Switch to Live mode to see and edit yours."));
  }

  if(!maps.length){
    const empty = el("div",{style:"margin-top:14px;padding:18px;border-radius:10px;background:#0a1a12;border:1px solid #1a4228;text-align:center"});
    // No drawing at all: a first map from Home Assistant's own floors and areas (rough_plan.js starterOffer), on a press.
    { const o = ROUGH && ROUGH.starterOffer ? ROUGH.starterOffer(ctx, { onMade: (made) => { if (made[0]) ctx.state.activeMapId = made[0].id; } }) : null;
      if (o) empty.appendChild(o); }
    empty.appendChild(el("div",{style:"font-weight:700;font-size:15px;margin-bottom:6px"}, "No floor plans yet"));
    empty.appendChild(el("div",{class:"muted", style:"margin-bottom:14px;font-size:13px"},
      "The setup wizard walks you through uploading a floor plan, setting its scale, drawing rooms, and placing receivers, one step at a time. " +
      "No floor plan? Its first step has other ways to get one: a phone's room scan, your own sketch or a blank floor."));
    const startBtn = el("button",{class:"btn primary", style:"font-size:13px;padding:8px 18px"}, "Start Setup Wizard");
    startBtn.setAttribute("data-maps-start", "setup");
    startBtn.addEventListener("click", ()=>{
      // Through the guided Setup's first step (views/setup.js openStep): the
      // same wizard at step 1, with the bar back to Setup over it. A build
      // without Setup (Bright) opens the wizard as before.
      if (ctx.actions.openSetupStep && _surfacesForEdition(["setup"], ctx.state.settings).length) {
        ctx.actions.openSetupStep("plan");
        return;
      }
      ctx.state._mapsWizard = { step: 1, mapId: null };
      ctx.actions.renderRooms();
    });
    empty.appendChild(startBtn);
    empty.appendChild(el("div",{style:"margin-top:10px"},[
      el("span",{class:"muted", style:"font-size:12px"}, "Prefer to do it by hand? "),
      (()=>{ const a = el("span",{...ctx.helpers.asButton, style:"font-size:12px;color:#5eead4;cursor:pointer;text-decoration:underline"}, "Go to the Upload tab");
        a.addEventListener("click", ()=>ctx.actions.setMapsTab("upload")); return a; })(),
    ]));
    wrap.appendChild(empty);
    return wrap;
  }

  const libSnap = (ctx.state.live && ctx.state.live.snapshot) || null;
  { const f = STACK && STACK.line(ctx); if (f) wrap.appendChild(f); }

  // Undo migration banner — shown after a migrate+delete, lets user revert if things look bad
  const _mig = ctx.state._lastMapMigration;
  if(_mig && (Date.now() - _mig.timestamp < 600000)){ // show for 10 minutes
    const tgtMap = maps.find(m => m.id === _mig.targetMapId);
    if(tgtMap){
      const undoBanner = el("div",{style:"margin-top:8px;padding:10px 14px;border-radius:8px;background:#2a1a0a;border:1px solid #d97706;display:flex;align-items:center;gap:10px;flex-wrap:wrap"},[
        el("div",{style:"flex:1;min-width:200px"},[
          el("div",{style:"font-weight:600;color:#fbbf24;font-size:13px"}, `Data migrated from "${_mig.srcMapName}" to "${_mig.targetMapName}"`),
          el("div",{class:"muted",style:"font-size:11px"}, "Review the target map. If things look wrong, revert the migrated data."),
        ]),
        el("button",{class:"btn inline", style:"color:#52b788;border-color:#52b788", onclick:()=>_openForEdit(ctx, _mig.targetMapId)}, "Review map"),
        el("button",{class:"btn danger", style:"font-size:12px", onclick:async ()=>{
          if(!confirm("Remove all migrated receivers, beacons, and room outlines from the target map?")) return;
          // Remove migrated items from target map — computed from a FRESH
          // fetch, never this render's copy: the same stale-tab guard the
          // orphan delete carries, for the same reason.
          await ctx.actions.mapsRefreshQuiet();
          const m = (ctx.state.maps?.list || []).find(x => x.id === _mig.targetMapId);
          if(!m){ ctx.toast("Target map not found", true); return; }
          const mig = _mig.migrated || {};
          const movedRooms = new Set(mig.rooms || []);
          // By key: removing by label also took the target's own pin of the
          // same name ("Kitchen" on both maps), which the migration had
          // skipped by key. A label only for a moved pin with no key, or
          // from a backend that sent no keys.
          const _strip = (items, keyOf, labelOf, labels, keys) => {
            labels = labels || [];
            if(!Array.isArray(keys)){ const ls = new Set(labels); return items.filter(x => !ls.has(labelOf(x))); }
            const ks = new Set(keys.filter(Boolean));
            const keyless = new Set(labels.filter((_, i) => !keys[i]));
            return items.filter(x => { const k = keyOf(x); return k ? !ks.has(k) : !keyless.has(labelOf(x)); });
          };
          const newRx = _strip(m.receivers||[], r => r.source || r.id || "", r => r.label || r.source || r.id || "", mig.receivers, mig.receiver_keys);
          const newBk = _strip(m.beacons||[], b => b.key || "", b => b.label || b.key || "", mig.beacons, mig.beacon_keys);
          const newBounds = {};
          for(const [k,v] of Object.entries(m.room_bounds||{})){
            if(!movedRooms.has(k)) newBounds[k] = v;
          }
          // Save the strip FIRST, then un-extend. The stripped lists used to
          // be computed and never sent — the button reverted the canvas and
          // nothing else, leaving every migrated item on the map to be
          // clamped flat against the restored border. Order matters for the
          // same reason: migrated items live in the extension margin, and
          // reverting the canvas while they exist squashes them onto the
          // edge before the strip could remove them.
          try {
            await ctx.actions.mapsUpdateQuiet({
              map_id: _mig.targetMapId,
              receivers: newRx, beacons: newBk, room_bounds: newBounds,
            });
          } catch(e){ ctx.toast("Revert failed: "+ctx.helpers.errorText(e), true); return; }
          // Revert canvas extension if it was applied
          if(_mig.canvasExtended){
            try {
              await ctx.actions.callWS({ type:"padspan_ha/maps_revert_extend", map_id: _mig.targetMapId });
            } catch(e){ /* best effort */ }
          }
          delete ctx.state._lastMapMigration;
          await ctx.actions.mapsRefresh();
          ctx.toast("Migrated data reverted");
        }}, "Revert migration"),
        el("button",{class:"btn inline", style:"font-size:11px", onclick:async ()=>{
          delete ctx.state._lastMapMigration;
          await ctx.actions.mapsRefresh();
        }}, "Dismiss"),
      ]);
      wrap.appendChild(undoBanner);
    }
  }

  // Group maps by floor
  const _floors = ctx.state.model?.floors || [];
  const _floorMap = new Map();
  for (const m of maps) { const fid = m.floor_id || "main"; if (!_floorMap.has(fid)) _floorMap.set(fid, []); _floorMap.get(fid).push(m); }
  const _floorOrder = _floors.map(f => f.id);
  const _sortedFloors = [..._floorMap.keys()].sort((a, b) => { const ia = _floorOrder.indexOf(a), ib = _floorOrder.indexOf(b); return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib); });

  // THE MASTER IS GONE, and with it the banner that used to stand here.
  //
  // It was a boolean on one map's stack meaning "world units are this
  // picture", and it decided three unrelated things: which map anchored every
  // other map's metre origin, which map won a room-name collision, and which
  // map an align was refused against. None of those questions exists any
  // more. A map's placement is its own record in metres; a room-name
  // collision is settled by `room_precedence`, which is creation order and
  // cannot be nulled by a stack write; and an align is a placement like any
  // other, so there is nothing to refuse.
  //
  // #67 was that flag being revoked by an unrelated save, leaving a store
  // with no master, no way to set one from the UI, and rooms silently
  // changing shape. Set Master, Unset Master, the Change Master wizard and
  // `_alignMasterRefusal` are all deleted rather than guarded.
  const list = el("div",{style:"margin-top:10px;display:flex;flex-direction:column;gap:8px"});

  for (const fid of _sortedFloors) {
    const floorMaps = _floorMap.get(fid) || [];
    floorMaps.sort((a, b) => String(a.created || "").localeCompare(String(b.created || "")));
    const floorObj = _floors.find(f => f.id === fid);
    const floorName = fid === OUTSIDE_FLOOR_ID ? _outsideLabel(_floors.filter(f => _floorMap.has(f.id))) : floorObj ? (floorObj.name || fid) : fid;
    list.appendChild(el("div",{style:"font-weight:700;font-size:13px;color:#52b788;margin-top:8px;margin-bottom:2px;text-transform:uppercase;letter-spacing:.5px"},
      `${floorName} (${floorMaps.length})`));

  for(const m of floorMaps){
    const row = el("div",{class:"maprow" + (m.id===activeId ? " active" : "")});

    // Thumbnail with room bounds + recommendation overlay
    const reco = _recommendPlacement(m.receivers||[], m.room_bounds||{}, libSnap);
    const thumb = _libraryThumb(m, ctx, reco);

    // Name row: outside badge inline
    const nameRow = el("div",{style:"display:flex;align-items:center;gap:6px"},[
      el("div",{style:"font-weight:700"}, m.name || m.id),
      ...(_isOutsideMap(m) ? [el("span",{style:"padding:1px 7px;border-radius:10px;background:#1a2a0a;border:1px solid #6b8e23;font-size:10px;color:#9acd32;font-weight:600"},"Outside (Exp.)")] : []),
    ]);

    const _pl = (ctx.state.model?.map_transforms || {})[m.id];
    const _placed = !!(_pl && Number(_pl.scale_x_m) > 0 && Number(_pl.scale_y_m) > 0);
    const left = el("div",{style:"flex:1;min-width:0"},[
      nameRow,
      el("div",{class:"muted", style:"font-size:12px"}, `${m.image?.width||0}×${m.image?.height||0} • floor: ${(_floorName(ctx,m.floor_id))} • receivers: ${(m.receivers||[]).length}`),
      el("div",{class:"muted", style:"font-size:12px"}, `updated: ${_whenUpdated(m.updated)}` + (reco ? " • gap detected" : "")
        + (_placed ? (PM.feetOn(ctx) ? ` • ${PM.feetText(_pl.scale_x_m)} × ${PM.feetText(_pl.scale_y_m)}` : ` • ${Number(_pl.scale_x_m).toFixed(1)}×${Number(_pl.scale_y_m).toFixed(1)} m`) : " • not placed")),
    ]);
    { const n = NUDGE && NUDGE.reminderLine(ctx, m, () => _openMeasure(ctx, m.id, "reminder")); if (n) left.appendChild(n); }
    { const c = CARRY && CARRY.line(ctx, m); if (c) left.appendChild(c); }
    if (SCANFIX) {
      // What the plan editor reads of its plans, handed in (scan_correct.js reads no placement or traced room itself).
      // `place`: the placement maths, for the line-up by hand (scan_lineup.js).
      const o = { tfs: ctx.state.model?.map_transforms || {}, place: { toMetres: mapFracToMetres, toFrac: metresToMapFrac },
        onMeasure: () => _openMeasure(ctx, m.id), onScan: () => ROUGH && ROUGH.startWalk(ctx),
        traced: (p) => Object.values(p.room_bounds || {}).some(b => b && (b.type || "poly") === "poly" && Array.isArray(b.points) && b.points.length >= 3) };
      const n = SCANFIX.sizeNote(ctx, m, maps, o); if (n) left.appendChild(n);
      const c = SCANFIX.line(ctx, m, maps, o); if (c) left.appendChild(c);
    }
    { const f = LOFTS && LOFTS.line(ctx, m); if (f) left.appendChild(f); }
    { const f = STAIRS && STAIRS.line(ctx, m); if (f) left.appendChild(f); }
    { const f = RESCAN && RESCAN.line(ctx, m); if (f) left.appendChild(f); }
    { const n = _starterNote(ctx, m, false); if (n) left.appendChild(n); }

    const actions = el("div",{style:"display:flex;gap:8px;align-items:center;flex-shrink:0;flex-wrap:wrap"});
    actions.appendChild(el("button",{class:"btn inline", onclick:()=>_openForEdit(ctx, m.id)}, "Open"));
    actions.appendChild(el("button",{class:"btn inline danger", onclick:()=>{ _deleteMapModal(ctx, m, maps); }}, "Delete"));

    row.appendChild(thumb);
    row.appendChild(left);
    row.appendChild(actions);
    list.appendChild(row);
  }
  } // end floor loop
  wrap.appendChild(list);
  return wrap;
}

// ── Delete Map Modal ─────────────────────────────────────────────────────────
// Live Aboard (P6): the looks of the beacons, from the 3D file's devices (a
// tag's form and colours), read once per page when Show beacons first needs
// them (a failed read: none, until the page loads again); the map draws
// again when they arrive. {key: {form, color, accent}}, or null until read.
function _beaconLooks(ctx, mapState) {
  if (mapState._beaconLooks !== undefined) return mapState._beaconLooks;
  mapState._beaconLooks = null;
  Promise.resolve(ctx.actions.wsCall("padspan_ha/house3d_get")).then((r) => {
    const out = {};
    const dv = r && r.data && r.data.devices && typeof r.data.devices === "object" ? r.data.devices : {};
    for (const [k, v] of Object.entries(dv)) {
      const rc = v && v.recipe;
      if (!rc || rc.kind !== "tag") continue;
      const cols = Array.isArray(rc.colors) ? rc.colors : [];
      out[k] = { form: String((rc.params && rc.params.form) || "puck"), color: cols[0] || null, accent: cols[1] || null };
    }
    mapState._beaconLooks = out;
    if (Object.keys(out).length) ctx.actions.renderRooms();
  }).catch(() => { mapState._beaconLooks = {}; });
  return null;
}

// ── Heights for Live Aboard (views/atlas_heights.js) ────────────────────────
// 2026-10-05: "needs to be a tool to add the third dimension for the
// sims view, height mostly. Same dataset". A device's height is z_m on its
// placement record, set here in the inspector's Height row and the Heights
// list, through this tab's own placement draft (its Undo, Save placements
// and Discard). Only while Live Aboard is on at Pro (the Furnish tab's
// gate): off, the module is never fetched and this tab is as it was.
const _heightsOn = (ctx) => ctx.state.settings?.atlas_3d_enabled === true && _tierAtLeast(ctx.state.settings?.tier, "pro");
let _AH = null, _ahLoading = null;
function _heightsTool(ctx) {
  if (_AH) return _AH;
  if (!_ahLoading) {
    _ahLoading = import(`./atlas_heights.js${new URL(import.meta.url).search}`)
      .then((m) => { _AH = m; ctx.actions.renderRooms(); })
      .catch((err) => { console.warn("PadSpan: atlas_heights failed to load", err); });
  }
  return null;
}
// The 3D file's light kinds ("What is this?") and any height still kept
// there, for the defaults: read once, and again after Live Aboard saves.
function _heightsFile(ctx, mapState) {
  if (mapState._heightsFile !== undefined) return mapState._heightsFile || { lights: {}, devices: {} };
  mapState._heightsFile = null;
  Promise.resolve(ctx.actions.wsCall("padspan_ha/house3d_get")).then((r) => {
    const d = (r && r.data) || {};
    mapState._heightsFile = { lights: d.lights || {}, devices: d.devices || {} };
    ctx.actions.renderRooms();
  }).catch(() => { mapState._heightsFile = { lights: {}, devices: {} }; });
  return { lights: {}, devices: {} };
}
// A draft entry carries a copy of its record, height and all; only the
// Height row's own (marked _z) stands for the height. Anything else draws,
// and saves, with the height the record has now: a device moved here never
// takes back a height set meanwhile (in Live Aboard, say).
export function _draftOverRecords(committed, draft) {
  const out = { ...committed };
  for (const [eid, e] of Object.entries(draft || {})) {
    const { _z, _zOnly, ...rest } = e;
    if (!_z) {
      const z = (committed[eid] || {}).z_m;
      if (z === undefined) delete rest.z_m; else rest.z_m = z;
    }
    out[eid] = rest;
  }
  return out;
}
// A placement as the draft holds it, its height (and draft-only marks) aside.
const _placeKey = (e) => JSON.stringify(Object.keys(e || {}).filter((k) => !["z_m", "_z", "_zOnly", "source"].includes(k))
  .sort().map((k) => [k, e[k]]));
// A height alone: the entry the Height row made from a saved record
// (_zOnly: that record's placement) while nothing else of it has changed.
// Save placements sends it with fabric_light_height_set, the height only:
// x, y and looks stay as saved, even if another screen moved it meanwhile.
const _heightOnly = (e) => !!e && !!e._zOnly && e._zOnly === _placeKey(e);
// Live Aboard's Edit → Heights just saved these devices' heights on their
// records: those are the newest, so the Height row's unsaved height for the
// same device (older) goes, from the draft and from its Undo and Redo steps
// alike. An entry that held only that height goes whole; one that also
// moved keeps the move and draws, and saves, with the record's height. Save
// placements never puts an older height back over one saved since.
function _dropRowHeights(mapState, eids) {
  const fix = (snap, gone) => {
    for (const eid of eids) {
      const e = snap[eid];
      if (!e || !e._z) continue;
      if (_heightOnly(e)) { gone(snap, eid); continue; }
      const { _z, _zOnly, z_m, ...rest } = e;
      snap[eid] = rest;
    }
  };
  fix(mapState._lightsDraftM || {}, (d, eid) => { delete d[eid]; });
  if (mapState._lightsUndo) mapState._lightsUndo.forEach((step) => fix(step, (s, eid) => { s[eid] = null; }));
}
// Live Aboard's Edit → Heights just wrote these devices' heights to its file
// (they have no placement record: one dropped here and not yet saved, say):
// the newest each has. The Height row's unsaved height for one (older) goes,
// as for a record's (_dropRowHeights), and the map takes the answer's word on
// which heights in the file are out of date (light_heights_gone: one just
// written there no longer is), with no read of its own; both views then draw
// the file's.
export function _laFileHeights(ctx, mapState, eids, r) {
  if (!Array.isArray(eids) || !eids.length) return;
  _dropRowHeights(mapState, eids);
  if (r && Array.isArray(r.light_heights_gone) && ctx.state.model) ctx.state.model.light_heights_gone = r.light_heights_gone;
  ctx.actions.renderRooms();
}
// Live Aboard's "Move it" (Edit → Heights): a placed device's spot on its own floor, on its placement record (the Atlas's
// own command and gate). The rest of the record goes as it is and its height never (left out, the stored one stays: a
// move never sends back an old copy of a height); then the map is read again, so both views have it. A place dragged
// on the flat map and not yet saved is let go: this one is newer.
export function _laMovePut(ctx, mapState) {
  return (eid, x_m, y_m) => {
    const pos = ctx.state.model && ctx.state.model.light_positions_m, rec = pos && pos[eid];
    if (!rec) return Promise.reject(new Error("it has no place on the map yet"));
    const { z_m, ...lp } = rec;
    return ctx.actions.wsCall("padspan_ha/fabric_light_position_set", { entity_id: eid, ...lp, x_m, y_m })
      .then((r) => {
        if (mapState && mapState._lightsDraftM) delete mapState._lightsDraftM[eid];
        return Promise.resolve(ctx.actions.modelRefresh()).then(() => r);
      });
  };
}
// Live Aboard's heights, on the placement records (the Atlas's own command
// and gate), then the map read again so both views have them.
export function _laHeightsPut(ctx, mapState) {
  return (heights) => ctx.actions.wsCall("padspan_ha/fabric_light_height_set", { heights })
    .then((r) => {
      _dropRowHeights(mapState, Object.keys(heights || {}));
      Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
      return r;
    });
}
// The hover box's "2.40 m up": the Heights list's own row (rowsOf, through
// heightNow: the Height row's unsaved height, the record's, then the 3D
// file's), shown as the list shows it; nothing while it uses a default.
export function _hoverHeight(mapState, eid) {
  const r = ((mapState && mapState._heightRows) || []).find((x) => x.eid === eid);
  return r && r.z !== null ? Math.min(r.z, r.top) : null;
}
// Heights into the placement draft: one step, one Undo. zOf(row) is each
// one's new height (null: its default); one already there is left alone.
function _setHeights(ctx, mapState, rows, eids, zOf) {
  const draft = mapState._lightsDraftM || (mapState._lightsDraftM = {});
  const committed = (ctx.state.model || {}).light_positions_m || {};
  const byEid = new Map(rows.map((r) => [r.eid, r]));
  const next = new Map();
  for (const e of eids) {
    const r = byEid.get(e);
    if (!r || !(draft[e] || committed[e])) continue;
    const z = zOf(r);
    if (z !== r.z) next.set(e, z);
  }
  if (!next.size) return;
  _pushUndo(mapState, [...next.keys()]);
  for (const [e, z] of next) {
    draft[e] = draft[e] ? { ...draft[e], z_m: z, _z: true } : { ...committed[e], z_m: z, _z: true, _zOnly: _placeKey(committed[e]) };
  }
  ctx.actions.renderRooms();
}

// When a map has data (receivers, beacons, room outlines), offers the option
// to migrate that data to another same-floor map before deleting. Migration
// transforms coordinates from source → world → target coordinate space using
// each map's stack transform, and optionally extends the target canvas if
// migrated items would fall outside [0,1].
function _deleteMapModal(ctx, srcMap, allMaps){
  const { el } = ctx.helpers;
  // A delete the server refuses (no calibration backup could be made, 2026-12-24) changes nothing: the dialog stays
  // open and says why. True once deleted.
  const deleted = async () => {
    try { await ctx.actions.mapsDelete(srcMap.id); return true; }
    catch(e){ ctx.toast(ctx.helpers.errorText(e), true); return false; }
  };
  // One press at a time (review, 2026-12-24: a double-clicked Delete made two calibration backups): while a press's
  // call runs, every button here that deletes is off, as a robovac card's button is while its call runs
  // (robovac_card.js button); back on when the server refused and the dialog stays open.
  const presses = [];
  const press = (attrs, label, run) => {
    const b = el("button", {...attrs, onclick: async () => {
      if(presses.some(x => x.disabled)) return;
      presses.forEach(x => { x.disabled = true; });
      try { await run(); } finally { presses.forEach(x => { x.disabled = false; }); }
    }}, label);
    presses.push(b);
    return b;
  };

  const srcRx = srcMap.receivers || [];
  const srcBk = srcMap.beacons || [];
  const srcRooms = Object.keys(srcMap.room_bounds || {});
  const srcZ = (srcMap.stack || {}).z_level || 0;
  const hasData = srcRx.length || srcBk.length || srcRooms.length;

  // Find same-z_level maps (excluding the one being deleted)
  const sameFloorMaps = allMaps.filter(m => m.id !== srcMap.id && ((m.stack || {}).z_level || 0) === srcZ);

  // No data → simple delete
  if(!hasData){
    const body = el("div",{style:"display:flex;flex-direction:column;gap:12px"},[
      el("div",{}, `This map has no receivers, beacons, or room outlines.`),
      el("div",{style:"display:flex;gap:8px;justify-content:flex-end"},[
        el("button",{class:"btn inline", onclick:()=>ctx.actions.closeModal()}, "Cancel"),
        press({class:"btn danger"}, "Delete", async ()=>{
          if(!(await deleted())) return;
          ctx.actions.closeModal();
          ctx.toast(`Deleted "${srcMap.name||srcMap.id}"`);
        }),
      ]),
    ]);
    ctx.actions.openModal(`Delete "${srcMap.name||srcMap.id}"?`, body);
    return;
  }

  // Build data summary
  const dataBadges = [];
  if(srcRx.length) dataBadges.push(`${srcRx.length} receiver(s)`);
  if(srcBk.length) dataBadges.push(`${srcBk.length} beacon(s)`);
  if(srcRooms.length) dataBadges.push(`${srcRooms.length} room outline(s)`);

  const summary = el("div",{style:"margin-bottom:10px"},[
    el("div",{style:"font-weight:600;margin-bottom:6px;color:#f59e0b"}, "This map has data that will be lost:"),
    el("div",{style:"display:flex;flex-wrap:wrap;gap:6px"},
      dataBadges.map(b => el("span",{class:"badge warn"}, b))
    ),
  ]);

  // No same-floor targets → can only delete outright
  if(!sameFloorMaps.length){
    const body = el("div",{style:"display:flex;flex-direction:column;gap:12px"},[
      summary,
      el("div",{class:"muted"}, "No other maps on this floor to migrate data to."),
      el("div",{style:"display:flex;gap:8px;justify-content:flex-end"},[
        el("button",{class:"btn inline", onclick:()=>ctx.actions.closeModal()}, "Cancel"),
        press({class:"btn danger"}, "Delete anyway", async ()=>{
          if(!(await deleted())) return;
          ctx.actions.closeModal();
          ctx.toast(`Deleted "${srcMap.name||srcMap.id}" and all its data`);
        }),
      ]),
    ]);
    ctx.actions.openModal(`Delete "${srcMap.name||srcMap.id}"?`, body);
    return;
  }

  // Has same-floor targets → show migration option
  const targetSel = document.createElement("select");
  targetSel.style.cssText = "padding:6px 10px;border-radius:6px;border:1px solid #334;background:#0a1a10;color:#e2e8f0;width:100%";
  for(const tm of sameFloorMaps){
    const opt = document.createElement("option");
    opt.value = tm.id;
    opt.textContent = `${tm.name || tm.id} (${(tm.receivers||[]).length} receivers, ${Object.keys(tm.room_bounds||{}).length} rooms)`;
    targetSel.appendChild(opt);
  }

  // Canvas extension checkbox (shown when needed)
  const extendCheckbox = document.createElement("input");
  extendCheckbox.type = "checkbox";
  extendCheckbox.checked = false;
  extendCheckbox.disabled = true;
  extendCheckbox.id = "_mig_extend_cb";
  const extendLabel = el("label",{for:"_mig_extend_cb", style:"display:none;font-size:12px;color:#7dd3fc;cursor:pointer;align-items:center;gap:6px"},[
    extendCheckbox,
    el("span",{}, "Extend target map canvas to fit migrated data"),
  ]);
  const extendNote = el("div",{class:"muted", style:"display:none;font-size:11px;margin-top:2px"});

  // Preview what will migrate vs skip
  const previewDiv = el("div",{style:"margin-top:8px"});
  const updatePreview = () => {
    const tgtId = targetSel.value;
    const tgt = sameFloorMaps.find(m => m.id === tgtId);
    if(!tgt){ previewDiv.innerHTML = ""; return; }

    const tgtRxSources = new Set((tgt.receivers||[]).map(r=>r.source||r.id||"").filter(Boolean));
    const tgtBkKeys = new Set((tgt.beacons||[]).map(b=>b.key||"").filter(Boolean));
    const tgtRoomNames = new Set(Object.keys(tgt.room_bounds||{}));

    const willMove = [];
    const willSkip = [];

    for(const rx of srcRx){
      const k = rx.source || rx.id || "";
      const lbl = rx.label || k;
      if(k && tgtRxSources.has(k)) willSkip.push(`Receiver: ${lbl} (already on target)`);
      else willMove.push(`Receiver: ${lbl}`);
    }
    for(const bk of srcBk){
      const k = bk.key || "";
      const lbl = bk.label || k;
      if(k && tgtBkKeys.has(k)) willSkip.push(`Beacon: ${lbl} (already on target)`);
      else willMove.push(`Beacon: ${lbl}`);
    }
    for(const rm of srcRooms){
      if(tgtRoomNames.has(rm)) willSkip.push(`Room: ${rm} (already drawn on target)`);
      else willMove.push(`Room: ${rm}`);
    }

    // Check if any migrated coords would fall outside [0,1] on target
    // Transform source map coords → world coords → target map coords to check
    // if migrated items would fall outside the target's [0,1] canvas.
    // This mirrors the backend's coordinate transform pipeline.
    // Source map fraction → target map fraction, THROUGH METRES. It went
    // through world space on two `stack` dicts; a fraction of one picture is
    // a place in the house and a place in the house is a fraction of another
    // picture, so the shared frame is metres and there is nothing in the
    // middle. Mirrors ws_maps.py's `_xform`, which is what actually performs
    // the migration this is previewing. Identity when either map has no
    // placement: two pictures with no metres between them have no spatial
    // relationship, and the backend refuses the same way.
    const _mdlX = ctx.state.model;
    const _cross = (px, py, fromId, toId) => {
      const m = mapFracToMetres((_mdlX?.map_transforms || {})[fromId], px, py);
      const f = m && metresToMapFrac((_mdlX?.map_transforms || {})[toId], m[0], m[1]);
      return f || [px, py];
    };

    let hasOutOfBounds = false;
    const allPts = [];
    for(const rx of srcRx){
      const k = rx.source || rx.id || "";
      if(k && tgtRxSources.has(k)) continue;
      allPts.push(_cross(rx.x||0.5, rx.y||0.5, srcMap.id, tgt.id));
    }
    for(const bk of srcBk){
      const k = bk.key || "";
      if(k && tgtBkKeys.has(k)) continue;
      allPts.push(_cross(bk.x||0.5, bk.y||0.5, srcMap.id, tgt.id));
    }
    for(const rm of srcRooms){
      if(tgtRoomNames.has(rm)) continue;
      const b = (srcMap.room_bounds||{})[rm];
      if(b && b.type === "poly" && b.points){
        for(const p of b.points){
          allPts.push(_cross(p[0], p[1], srcMap.id, tgt.id));
        }
      } else if(b && b.type === "circle"){
        allPts.push(_cross(b.cx||0.5, b.cy||0.5, srcMap.id, tgt.id));
      }
    }
    if(allPts.length){
      const xs = allPts.map(p=>p[0]), ys = allPts.map(p=>p[1]);
      hasOutOfBounds = Math.min(...xs) < -0.01 || Math.max(...xs) > 1.01 || Math.min(...ys) < -0.01 || Math.max(...ys) > 1.01;
    }

    previewDiv.innerHTML = "";
    if(willMove.length){
      previewDiv.appendChild(el("div",{style:"font-size:12px;color:#52b788;margin-bottom:4px;font-weight:600"}, `Will migrate (${willMove.length}):`));
      previewDiv.appendChild(el("div",{style:"font-size:11px;color:#a7f3d0;max-height:120px;overflow-y:auto;padding-left:8px"},
        willMove.map(m => el("div",{}, m))
      ));
    }
    if(willSkip.length){
      previewDiv.appendChild(el("div",{style:"font-size:12px;color:#f59e0b;margin-top:6px;margin-bottom:4px;font-weight:600"}, `Will skip (${willSkip.length}):`));
      previewDiv.appendChild(el("div",{style:"font-size:11px;color:#fbbf24;max-height:80px;overflow-y:auto;padding-left:8px"},
        willSkip.map(m => el("div",{}, m))
      ));
    }
    if(!willMove.length && !willSkip.length){
      previewDiv.appendChild(el("div",{class:"muted"}, "Nothing to migrate."));
    }

    // Canvas extension notice
    if(hasOutOfBounds && willMove.length){
      extendCheckbox.checked = true;
      extendCheckbox.disabled = false;
      extendLabel.style.display = "flex";
      extendNote.textContent = "Some data falls outside the target map. The canvas will be extended to fit.";
      extendNote.style.display = "";
    } else {
      extendCheckbox.checked = false;
      extendCheckbox.disabled = true;
      extendLabel.style.display = "none";
      extendNote.style.display = "none";
    }
  };
  targetSel.addEventListener("change", updatePreview);
  // Initial preview
  setTimeout(updatePreview, 0);

  const statusDiv = el("div",{style:"min-height:20px"});

  const body = el("div",{style:"display:flex;flex-direction:column;gap:12px"},[
    summary,
    el("div",{},[
      el("div",{style:"font-weight:600;margin-bottom:6px"}, "Migrate data to:"),
      targetSel,
    ]),
    previewDiv,
    extendLabel,
    extendNote,
    statusDiv,
    el("div",{style:"display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap"},[
      el("button",{class:"btn inline", onclick:()=>ctx.actions.closeModal()}, "Cancel"),
      press({class:"btn danger"}, "Delete without migrating", async ()=>{
        if(!(await deleted())) return;
        ctx.actions.closeModal();
        ctx.toast(`Deleted "${srcMap.name||srcMap.id}" — data was NOT migrated`);
      }),
      press({class:"btn", style:"background:#1a3a2a;border-color:#52b788;color:#52b788"}, "Migrate & Delete", async ()=>{
        const tgtId = targetSel.value;
        statusDiv.textContent = "Migrating...";
        try {
          const result = await ctx.actions.mapsDeleteMigrate(srcMap.id, tgtId, extendCheckbox.checked);
          const mig = (result && result.migrated) || {};
          const skip = (result && result.skipped) || {};
          const parts = [];
          if((mig.receivers||[]).length) parts.push(`${mig.receivers.length} receivers`);
          if((mig.beacons||[]).length) parts.push(`${mig.beacons.length} beacons`);
          if((mig.rooms||[]).length) parts.push(`${mig.rooms.length} rooms`);
          if(mig.calibration_points) parts.push(`${mig.calibration_points} cal points`);
          const skipParts = [];
          if((skip.receivers||[]).length) skipParts.push(`${skip.receivers.length} receivers`);
          if((skip.beacons||[]).length) skipParts.push(`${skip.beacons.length} beacons`);
          if((skip.rooms||[]).length) skipParts.push(`${skip.rooms.length} rooms`);

          // Store migration info for undo button
          const tgtMap = sameFloorMaps.find(m => m.id === tgtId);
          ctx.state._lastMapMigration = {
            targetMapId: tgtId,
            targetMapName: tgtMap ? (tgtMap.name||tgtMap.id) : tgtId,
            srcMapName: srcMap.name || srcMap.id,
            migrated: mig,
            canvasExtended: !!(result && result.canvas_extended),
            timestamp: Date.now(),
          };

          ctx.actions.closeModal();
          let msg = `Deleted "${srcMap.name||srcMap.id}"`;
          if(parts.length) msg += ` — migrated ${parts.join(", ")}`;
          if(result && result.canvas_extended) msg += " (canvas extended)";
          if(skipParts.length) msg += ` (skipped: ${skipParts.join(", ")})`;
          ctx.toast(msg);
        } catch(e) {
          statusDiv.textContent = ctx.helpers.errorText(e);
          statusDiv.style.color = "#f87171";
        }
      }),
    ]),
  ]);
  ctx.actions.openModal(`Delete "${srcMap.name||srcMap.id}"?`, body, "This map has data — migrate it to another map first?");
}

// ── Upload Tab ───────────────────────────────────────────────────────────────
// Accepts any image type (PNG/JPG/WebP/GIF/SVG) or a PDF page (views/pdf_plan.js), resizes client-side to a max
// dimension, converts to PNG via canvas, and sends base64 to the backend.
// Includes a drag-to-crop tool and floor selector (from HA Area Registry).
// The selected file is stored on ctx.state so it survives poll-triggered
// DOM rebuilds (the file input element gets destroyed on re-render).
/** The floors of the house, Outside left out: [[id, name]] (a scan and a blank floor are of a floor of the house). */
const _houseFloors = (ctx) => ((ctx.state.model && ctx.state.model.floors) || []).filter(f => f.id !== OUTSIDE_FLOOR_ID).map(f => [f.id, f.name || f.id]);
// The rooms drawn on a floor, by their keys in room_geometry_m (the room scan's "Which room is it?", rough_plan.js): the
// server's own list for placing a scan (roomplan_import.floor_rooms_m: no floor_id is "main", an outline of 3 corners).
const _drawnRooms = (ctx) => (fid) => Object.entries(ctx.state.model?.room_geometry_m || {})
  .filter(([, g]) => g && String(g.floor_id || "main") === String(fid) && Array.isArray(g.points_m) && g.points_m.length >= 3)
  .map(([n]) => n).sort((a, b) => a.localeCompare(b));

/** The starter house's rough-start note on its plan (rough_plan.js starterNote), with its two ways on: the boxes
 *  reshaped where this mode reshapes rooms (Mapping → Layout on this floor; Basic has no Layout: the Setup Wizard's
 *  rooms step on this plan, drawn over the box), or a real plan of this floor uploaded. `drawHere`: in the plan editor. */
function _starterNote(ctx, map, drawHere){
  if (!ROUGH || !ROUGH.starterNote || ctx.state.dataMode !== "live" || ctx.state.kioskMode || ctx.hass?.user?.is_admin === false) return null;
  const basic = ctx.state.complexity === "basic";
  return ROUGH.starterNote(ctx, map, {
    drawHere,
    reshape: drawHere && basic ? null : () => {
      if (basic) { ctx.state.activeMapId = map.id; ctx.state._mapsWizard = { step: 3, mapId: map.id }; ctx.actions.renderRooms(); return; }
      ctx.state.maps._roomsFloorId = map.floor_id || "main"; ctx.state.maps._roomsDraftFloorId = null;
      ctx.state._mapsWizard = null; ctx.actions.setMapsTab("rooms");
    },
    upload: ctx.state._mapsWizard ? null : () => { ctx.state._mapsUploadFloorId = map.floor_id || "main"; ctx.actions.setMapsTab("upload"); },
  });
}

/** A scan or a blank floor was saved (rough_plan.js): it has its scale, so on to its rooms, by the door the mode has. */
async function _roughMade(ctx, map){
  if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
  ctx.state.activeMapId = map.id;
  if (ctx.state._mapsWizard || ctx.state.complexity === "basic") {
    ctx.state._mapsWizard = { ...(ctx.state._mapsWizard || {}), step: 3, mapId: map.id };
  } else {
    ctx.state.mapsTab = "edit";
  }
  ctx.actions.renderRooms();
}

function _upload(ctx, helpBtn, isBasic){
  helpBtn = helpBtn || (()=>null);
  const { el } = ctx.helpers;
  const card = el("div",{class:"card"});
  card.appendChild(el("div",{class:"card-head"},[
    el("div",{class:"h2"}, isBasic ? t("Upload a floor plan") : t("Upload floor plan")),
    helpBtn("maps_upload"),
  ]));

  // First-upload tip: shown only when no maps exist yet
  if(!(ctx.state.maps?.list||[]).length){
    card.appendChild(el("div",{style:"margin:10px 0 4px;padding:10px 12px;border-radius:8px;background:#0a1a0a;border:1px solid #52b788;font-size:12px;color:#a7f3d0;line-height:1.6"},
      t("💡 First map tip — Upload your most precise, to-scale floor plan first. ") +
      // Basic has no 3D Stack (review 2026-11-11, C5): what the first plan is for, in Basic's terms.
      (isBasic ? t("PadSpan lines your other floors up with it, so accuracy starts here.")
        : t("It makes the best Reference when you line up your other floors in Mapping → Line up floors, so accuracy starts here."))
    ));
  }
  card.appendChild(el("div",{class:"muted",style:"margin-bottom:10px"}, isBasic
    ? t("Take a photo of your house plan (or use any image). Give it a name and click Upload.")
    : t("Upload floorplan image (PNG/JPG/WebP/GIF/SVG) or PDF. We'll auto-resize and store as optimized PNG for mapping.")));

  const floors = (ctx.state.model && ctx.state.model.floors) ? ctx.state.model.floors : [];
  const floorSel = document.createElement("select");
  floorSel.className = "select";
  for(const f of floors){
    const opt = document.createElement("option");
    opt.value = f.id;
    opt.textContent = f.name || f.id;
    floorSel.appendChild(opt);
  }
  // Always offer "Outside" option
  const _outsideOpt = document.createElement("option");
  _outsideOpt.value = OUTSIDE_FLOOR_ID; _outsideOpt.textContent = t("Outside (Experimental)");
  floorSel.appendChild(_outsideOpt);
  // Restore floor choice across rebuilds the same way the picked file survives
  // them (see comment above _upload) — a rebuild mid-upload (e.g. WS reconnect)
  // used to silently reset this <select> to floors[0], uploading to the wrong floor.
  if(ctx.state._mapsUploadFloorId && Array.from(floorSel.options).some(o=>o.value===ctx.state._mapsUploadFloorId)){
    floorSel.value = ctx.state._mapsUploadFloorId;
  } else if(!floorSel.value && floors[0]){
    floorSel.value = floors[0].id;
  }
  // The scan offer below follows the floor, redrawn alone: the name, crop and size typed in the form stay as they are.
  let scanOffer = null;
  floorSel.addEventListener("change", ()=>{
    ctx.state._mapsUploadFloorId = floorSel.value;
    if (scanOffer) scanOffer();
  });

  // Every picture is taken for a proper, to-scale plan unless the person says otherwise: this tick (their own sketch),
  // or one of the other ways to a plan below (rough_plan.js). Live only: the demo house's plans are what they are.
  const _roughOn = !!ROUGH && ctx.state.dataMode === "live";
  // The ways to a plan open straight under their own button, above the form two of them lead to.
  if (_roughOn) {
    // On an iPhone or iPad with LiDAR (rough_plan.js phoneFirst, asked here so the list has the answer when opened): an
    // indoor floor with no plan offers its scan here, before the list (which starts with it when open).
    const slot = card.appendChild(el("div"));
    scanOffer = () => {
      const offer = ROUGH.phoneFirst(ctx) && !ROUGH.isOpen(ctx) && !isOutdoorFloorId(floorSel.value)
        && !(ctx.state.maps?.list || []).some(m => String(m.floor_id || "main") === String(floorSel.value))
        ? ROUGH.phoneOffer(ctx, { floorId: () => floorSel.value }) : null;
      slot.replaceChildren(...(offer ? [offer] : []));
    };
    scanOffer();
    card.appendChild(ROUGH.link(ctx));
    if (ROUGH.isOpen(ctx)) card.appendChild(ROUGH.render(ctx, {
      floors: _houseFloors(ctx), rooms: _drawnRooms(ctx), floorId: () => ctx.state._mapsUploadFloorId || "", toBase64: async (f) => _arrayBufferToBase64(await f.arrayBuffer()),
      onMade: (m) => _roughMade(ctx, m), onSketch: () => { ctx.state._mapsUploadSketch = true; ctx.actions.renderRooms(); },
      vacuumOn: ctx.state.settings?.vacuum_import_enabled === true,
      // The Robot vacuum add-on (editions.js vacuumAllowed): without it, what its way says it needs (counted where
      // it is said: the usage report's add-on funnel, place vacuum_import).
      vacuumNeeds: _vacuumAllowed(ctx.state.settings) ? "" : _vacuumNeeds(),
      onVacuumOffer: () => _addonOfferSeen((n) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(n); }, "vacuum_import", "vacuum"),
    }));
  }
  const sketch = el("input",{type:"checkbox", "data-upload":"sketch"});
  sketch.checked = !!ctx.state._mapsUploadSketch;
  sketch.addEventListener("change", ()=>{ ctx.state._mapsUploadSketch = sketch.checked; });

  const name = el("input",{type:"text", placeholder:t("Map name (e.g., Main Floor)")});
  const maxw = el("input",{type:"text", placeholder:t("Max size (e.g., 1600). Default 1600")});
  const file = document.createElement("input");
  file.type = "file";
  // A PDF plan too (views/pdf_plan.js): one page is drawn as a picture first.
  file.accept = "image/*,application/pdf,.pdf";
  // A PDF with several pages: which one is the plan.
  const pdfPage = el("div",{style:"display:none;margin-top:8px;font-size:12px"});

  const status = el("div",{class:"mono", style:"margin-top:10px"}, "\u2014");

  // ── Crop / trim tool ───────────────────────────────────────────────────────
  // Shown after a file is selected; drag on the preview to select a crop region.
  let cropRect = null; // {fx0,fy0,fx1,fy1} in 0-1 image-fraction, or null = full
  let _imgNatW = 0, _imgNatH = 0, _isDragging = false;
  let _dx0=0, _dy0=0, _dx1=0, _dy1=0;

  const previewOuter = el("div",{style:"display:none;margin-top:14px"});
  const previewWrap  = el("div",{style:"position:relative;display:inline-block;max-width:100%;border:1px solid #253e2e;border-radius:6px;overflow:hidden"});
  const previewImg   = document.createElement("img");
  previewImg.style.cssText = "display:block;max-width:100%;max-height:260px";
  const cropCanvas   = document.createElement("canvas");
  cropCanvas.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;cursor:crosshair";
  const cropInfo     = el("div",{class:"muted",style:"font-size:11px;margin-top:5px"}, "");
  const cropClearBtn = el("button",{class:"btn tiny",style:"margin-top:6px"}, t("Reset Crop"));

  function _ccFrac(clientX, clientY){
    const r = cropCanvas.getBoundingClientRect();
    return [Math.max(0,Math.min(1,(clientX-r.left)/r.width)), Math.max(0,Math.min(1,(clientY-r.top)/r.height))];
  }
  function _drawCropOverlay(){
    const cw=cropCanvas.width, ch=cropCanvas.height;
    if(!cw||!ch) return;
    const g2=cropCanvas.getContext("2d");
    g2.clearRect(0,0,cw,ch);
    if(cropRect){
      const {fx0,fy0,fx1,fy1}=cropRect;
      const px0=fx0*cw, py0=fy0*ch, pw=(fx1-fx0)*cw, ph=(fy1-fy0)*ch;
      g2.fillStyle="rgba(0,0,0,0.5)"; g2.fillRect(0,0,cw,ch);
      g2.clearRect(px0,py0,pw,ph);
      g2.strokeStyle="#52b788"; g2.lineWidth=Math.max(1,cw/400); g2.strokeRect(px0,py0,pw,ph);
      const hs=Math.max(4,cw/100);
      g2.fillStyle="#52b788";
      for(const [hx,hy] of [[px0,py0],[px0+pw,py0],[px0,py0+ph],[px0+pw,py0+ph]])
        g2.fillRect(hx-hs/2,hy-hs/2,hs,hs);
      cropInfo.textContent=t("Crop: {w}×{h} px  (original: {ow}×{oh}) — drag to adjust", { w: Math.round(_imgNatW*(fx1-fx0)), h: Math.round(_imgNatH*(fy1-fy0)), ow: _imgNatW, oh: _imgNatH });
    } else {
      cropInfo.textContent=t("Full image: {w}×{h} px — drag to select a crop region", { w: _imgNatW, h: _imgNatH });
    }
  }
  function _updateCropFromDrag(){
    const fx0=Math.min(_dx0,_dx1), fy0=Math.min(_dy0,_dy1);
    const fx1=Math.max(_dx0,_dx1), fy1=Math.max(_dy0,_dy1);
    cropRect=(fx1-fx0>0.015&&fy1-fy0>0.015)?{fx0,fy0,fx1,fy1}:null;
    _drawCropOverlay();
  }
  cropCanvas.addEventListener("mousedown",  e=>{ _isDragging=true;  [_dx0,_dy0]=_ccFrac(e.clientX,e.clientY); _dx1=_dx0;_dy1=_dy0; e.preventDefault(); });
  cropCanvas.addEventListener("mousemove",  e=>{ if(!_isDragging)return; [_dx1,_dy1]=_ccFrac(e.clientX,e.clientY); _updateCropFromDrag(); });
  cropCanvas.addEventListener("mouseup",    ()=>{ _isDragging=false; });
  cropCanvas.addEventListener("mouseleave", ()=>{ _isDragging=false; });
  cropCanvas.addEventListener("touchstart", e=>{ const t=e.touches[0]; _isDragging=true; [_dx0,_dy0]=_ccFrac(t.clientX,t.clientY); _dx1=_dx0;_dy1=_dy0; e.preventDefault(); },{passive:false});
  cropCanvas.addEventListener("touchmove",  e=>{ if(!_isDragging)return; const t=e.touches[0]; [_dx1,_dy1]=_ccFrac(t.clientX,t.clientY); _updateCropFromDrag(); e.preventDefault(); },{passive:false});
  cropCanvas.addEventListener("touchend",   ()=>{ _isDragging=false; });
  cropClearBtn.addEventListener("click",    ()=>{ cropRect=null; _drawCropOverlay(); });

  // Capture selected file on ctx.state so it survives poll-triggered DOM rebuilds.
  // The file input DOM element gets destroyed on re-render, losing the selected file.
  // Also set _mapsUploadFile flag to block re-renders while file is selected.
  // The report: a picture picked, and what came of Upload (2026-11-15: houses opened this step and ended with no plan,
  // and nothing said whether an upload was tried). Words only (telemetry.PLAN_UPLOAD_WORDS); never on the demo house.
  const _upTel = (w)=>{ if(ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("plan_upload:" + w); };
  // A picked PDF: page n drawn as a PNG, which then goes on as a picture would.
  // Each pick or page change takes a number; only the latest one's result is
  // used, so a slow page finishing after a newer pick never replaces it.
  // While it reads, _mapsPdfReading holds Upload back. The page picker is
  // drawn from ctx.state._mapsUploadPdf, so it is there again after a redraw.
  const _pdfWords = {
    password: t("This PDF is password-protected. Save it without a password, or as a picture, and pick it again."),
    unreadable: t("This file could not be read as a PDF."),
    empty: t("This PDF has no pages."),
    render: t("This PDF page could not be drawn. Try another page, or save the plan as a picture."),
  };
  const _drawPdfPicker = ()=>{
    const st = ctx.state._mapsUploadPdf;
    pdfPage.textContent = "";
    if(!st || !(st.pages > 1)){ pdfPage.style.display = "none"; return; }
    const sel = document.createElement("select");
    sel.className = "select";
    sel.style.cssText = "width:auto;margin-left:6px";
    for(let i = 1; i <= st.pages; i++){ const o = document.createElement("option"); o.value = String(i); o.textContent = t("Page {n}", { n: i }); sel.appendChild(o); }
    sel.value = String(st.page);
    sel.disabled = !!ctx.state._mapsPdfReading;
    sel.addEventListener("change", ()=>{ _fromPdf(st.src, parseInt(sel.value, 10) || 1, false); });
    pdfPage.appendChild(el("span",{class:"muted"}, t("This PDF has {n} pages. The plan is on:", { n: st.pages })));
    pdfPage.appendChild(sel);
    pdfPage.style.display = "";
  };
  const _fromPdf = async (pdf, pageNo, firstRead)=>{
    const seq = ctx.state._mapsPdfSeq = (ctx.state._mapsPdfSeq || 0) + 1;
    ctx.state._mapsPdfReading = true;
    ctx.state._mapsUploadFile = pdf;            // holds the card (no redraw under the read)
    _drawPdfPicker();
    status.textContent = t("Reading the PDF\u2026");
    status.style.color = "";
    try{
      const PDF = await import(`./pdf_plan.js${new URL(import.meta.url).search}`);
      const r = await PDF.pdfPageToPng(pdf, pageNo);
      if(seq !== ctx.state._mapsPdfSeq) return;     // a newer pick or page took over
      ctx.state._mapsPdfReading = false;
      ctx.state._mapsUploadPdf = { src: pdf, pages: r.pages, page: r.page };
      if(firstRead) _upTel("pdf");
      _drawPdfPicker();
      status.textContent = "\u2014";
      _showPicked(r.file);
    }catch(e){
      if(seq !== ctx.state._mapsPdfSeq) return;
      ctx.state._mapsPdfReading = false;
      ctx.state._mapsUploadFile = null;
      ctx.state._mapsUploadPdf = null;
      _drawPdfPicker();
      if(firstRead) _upTel("bad_pdf");
      status.textContent = _pdfWords[e && e.code] || ctx.helpers.errorText(e);
      status.style.color = "#f87171";
    }
  };
  _drawPdfPicker();
  file.addEventListener("change", async ()=>{
    if(!file.files||!file.files[0]) return;
    _upTel("picked");
    const picked = file.files[0];
    if(!name.value) name.value=picked.name.replace(/\.[^.]+$/,"");
    ctx.state._mapsUploadPdf = null;
    const isPdf = /\.pdf$/i.test(picked.name || "") || picked.type === "application/pdf";
    if(isPdf){ await _fromPdf(picked, 1, true); return; }
    ctx.state._mapsPdfSeq = (ctx.state._mapsPdfSeq || 0) + 1;   // a picture picked while a PDF reads wins
    ctx.state._mapsPdfReading = false;
    _drawPdfPicker();
    _showPicked(picked);
  });
  function _showPicked(picked){
    ctx.state._mapsUploadFile = picked;
    const objUrl=URL.createObjectURL(ctx.state._mapsUploadFile);
    previewImg.onload=()=>{
      URL.revokeObjectURL(objUrl);
      _imgNatW=previewImg.naturalWidth; _imgNatH=previewImg.naturalHeight;
      const cs=Math.min(1,1600/Math.max(_imgNatW,_imgNatH));
      cropCanvas.width=Math.round(_imgNatW*cs); cropCanvas.height=Math.round(_imgNatH*cs);
      cropRect=null; _drawCropOverlay();
      previewOuter.style.display="";
    };
    previewImg.onerror=()=>{
      URL.revokeObjectURL(objUrl);
      ctx.state._mapsUploadFile = null;
      _upTel("bad_picture");
      status.textContent = t("Could not load image. Supported formats: PNG, JPG, GIF, BMP, WebP, SVG, PDF.");
      status.style.color = "#f87171";
    };
    previewImg.src=objUrl;
  }

  previewWrap.appendChild(previewImg);
  previewWrap.appendChild(cropCanvas);
  previewOuter.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:6px"},
    t("Preview \u2014 drag to select a crop/trim region (optional):")));
  previewOuter.appendChild(previewWrap);
  previewOuter.appendChild(cropClearBtn);
  previewOuter.appendChild(cropInfo);

  const btn = el("button",{class:"btn inline", onclick: async ()=>{
    // Use file from ctx.state (survives re-renders), with file input as fallback
    if(ctx.state._mapsPdfReading){ status.textContent = t("Still reading the PDF\u2026 Upload once its preview shows."); return; }
    const f = ctx.state._mapsUploadFile || (file.files && file.files[0]);
    if(!f){ _upTel("no_file"); status.textContent = t("Pick an image file first. Supported: PNG, JPG, GIF, BMP, WebP, SVG, PDF."); return; }
    // The floor the user actually chose, not whatever this <select> happens to
    // be showing right now. render() re-runs on a 5s poll regardless of what
    // the user is doing — spend that long in the native file-browse dialog and
    // a poll tick rebuilds this dropdown from scratch mid-browse. Its OWN
    // restore-on-rebuild logic above already guards the display; this button
    // used to trust the DOM value anyway, so a rebuild that landed on
    // floors[0] before the real one restored silently uploaded to the wrong
    // floor with no warning (GitHub #62, rjbutler: silently landed on
    // "basement"). ctx.state._mapsUploadFloorId is the same sticky value the
    // display already restores from — trust it here too, falling back to the
    // DOM only when it no longer names a real floor (deleted/renamed since).
    const _validFloorIds = new Set(Array.from(floorSel.options).map(o => o.value));
    let floor_id = (ctx.state._mapsUploadFloorId && _validFloorIds.has(ctx.state._mapsUploadFloorId))
      ? ctx.state._mapsUploadFloorId
      : (floorSel.value||"").trim();
    if(!floor_id){ status.textContent = t("Choose a floor before uploading."); return; }
    if(floor_id === OUTSIDE_FLOOR_ID){
      const existingMaps = ctx.state.maps?.list || [];
      if(existingMaps.some(m => m.floor_id === OUTSIDE_FLOOR_ID)){
        status.textContent = t("Only one Outside map is allowed. Delete the existing one first.");
        return;
      }
    }
    status.textContent = t("Reading\u2026");
    status.style.color = "";
    try{
      const max = parseInt((maxw.value||"").trim() || "1600", 10);
      const res = await _preparePng(f, isFinite(max) ? max : 1600, cropRect);
      status.textContent = t("Uploading… ({w}×{h})", { w: res.width, h: res.height });
      // The plan's scale, asked for straight after (scale_nudge.js): in Advanced "Set this plan's
      // scale now" waits on the plan in Edit; in Basic the Setup Wizard's own scale step opens; an
      // upload in the wizard goes on to that step anyway. Never for an Outside plan.
      const _askScale = !ctx.state._mapsWizard && floor_id !== OUTSIDE_FLOOR_ID;
      const uploadRes = await ctx.actions.mapsUpload({
        name: (name.value||f.name||"Map"),
        filename: f.name,
        mime: f.type || "image/*",
        width: res.width,
        height: res.height,
        png_base64: res.pngBase64,
        floor_id,
        ...(_askScale && !isBasic ? { scale_nudge: true } : {}),
        ...(ctx.state._mapsUploadSketch && floor_id !== OUTSIDE_FLOOR_ID ? { kind: "sketch" } : {}),
      });
      status.textContent = t("Uploaded \u2714");
      _upTel("ok");
      if (ctx.state._mapsUploadSketch) _upTel("sketch");
      ctx.state._mapsUploadSketch = false;
      ctx.state._mapsUploadFile = null;
      ctx.state._mapsUploadPdf = null;
      ctx.state._mapsUploadFloorId = null;
      const _newMap = uploadRes?.map?.id ? (ctx.state.maps?.list || []).find(m => m.id === uploadRes.map.id) || uploadRes.map : null;
      if(_askScale && isBasic && _newMap && NUDGE && NUDGE.offered(ctx, _newMap)){ _openMeasure(ctx, _newMap.id, "upload"); return; }
      if(ctx.state._mapsWizard) ctx.state._mapsWizard.door = "upload";   // the wizard goes on to its scale step: a first scale after an upload
      // Open the newly uploaded map in the edit tab
      if(uploadRes?.map?.id) ctx.state.activeMapId = uploadRes.map.id;
      ctx.state.mapsTab = "edit";
      ctx.actions.renderRooms();
    }catch(e){
      _upTel(e?.code === "upload_too_large" ? "too_large" : e?.code === "invalid_image" ? "bad_picture" : "failed");
      status.textContent = t("Upload failed: {why}", { why: ctx.helpers.errorText ? ctx.helpers.errorText(e) : (e?.message || e?.code || String(e)) });
    }
  }}, t("Upload & Convert"));

  card.appendChild(el("div",{style:"display:flex;gap:10px;flex-wrap:wrap;align-items:end;margin-top:10px"},[
    el("div",{},[ el("div",{class:"muted",style:"font-size:12px;margin-bottom:4px"},t("Floor (from HA)")), floorSel ]),
    el("div",{class:"muted",style:"font-size:12px;align-self:flex-end;padding-bottom:4px"}, t("Manage floors in HA Settings \u2192 Areas, labels & zones")),
  ]));

  card.appendChild(name);
  card.appendChild(maxw);
  card.appendChild(file);
  card.appendChild(pdfPage);
  if (_roughOn) card.appendChild(el("label",{style:"display:flex;gap:8px;align-items:center;font-size:12px;color:#94a3b8;margin:8px 0"},
    [sketch, el("span",{}, t("This is my own sketch, not to scale (PadSpan then takes a length each way)"))]));
  card.appendChild(previewOuter);
  card.appendChild(btn);
  card.appendChild(status);

  // Restore preview if a file was already selected from a previous render cycle
  if(ctx.state._mapsUploadFile && !previewImg.src){
    const f = ctx.state._mapsUploadFile;
    if(!name.value) name.value = f.name.replace(/\.[^.]+$/,"");
    const objUrl = URL.createObjectURL(f);
    previewImg.onload = ()=>{
      URL.revokeObjectURL(objUrl);
      _imgNatW=previewImg.naturalWidth; _imgNatH=previewImg.naturalHeight;
      const cs=Math.min(1,1600/Math.max(_imgNatW,_imgNatH));
      cropCanvas.width=Math.round(_imgNatW*cs); cropCanvas.height=Math.round(_imgNatH*cs);
      cropRect=null; _drawCropOverlay();
      previewOuter.style.display="";
    };
    previewImg.src = objUrl;
    status.textContent = t("File selected: {name} ({kb} KB)", { name: f.name, kb: Math.round(f.size/1024) });
  }

  card.appendChild(el("div",{class:"muted", style:"margin-top:12px;font-size:12px"},
    t("Best practice: upload one map per floor. Floors let you keep room placement clean and avoid mixing levels.")
  ));

  return card;
}


// ── Image Processing Helpers ─────────────────────────────────────────────────

// Reads a File object, optionally crops it, constrains to maxDim, and returns
// {width, height, pngBase64}. All image processing happens client-side via
// an offscreen <canvas> — no server round-trip for resize/convert.
async function _preparePng(file, maxDim, crop=null){
  const buf = await file.arrayBuffer();
  const blob = new Blob([buf], {type: file.type || "image/*"});
  const url = URL.createObjectURL(blob);
  try{
    const img = await _loadImage(url);
    let w = img.naturalWidth || img.width;
    let h = img.naturalHeight || img.height;

    // Apply crop/trim if set (fx0,fy0,fx1,fy1 are 0-1 fractions of the image)
    let srcX=0, srcY=0, srcW=w, srcH=h;
    if(crop && crop.fx1>crop.fx0 && crop.fy1>crop.fy0){
      srcX = Math.round(w*crop.fx0);
      srcY = Math.round(h*crop.fy0);
      srcW = Math.max(1, Math.round(w*(crop.fx1-crop.fx0)));
      srcH = Math.max(1, Math.round(h*(crop.fy1-crop.fy0)));
    }

    // constrain to maxDim
    const scale = Math.min(1, maxDim / Math.max(srcW,srcH));
    const tw = Math.max(1, Math.round(srcW*scale));
    const th = Math.max(1, Math.round(srcH*scale));

    const canvas = document.createElement("canvas");
    canvas.width = tw; canvas.height = th;
    const g = canvas.getContext("2d");
    g.imageSmoothingEnabled = true;
    g.drawImage(img, srcX, srcY, srcW, srcH, 0, 0, tw, th);

    const pngBlob = await new Promise((resolve)=>canvas.toBlob(resolve, "image/png", 0.92));
    const ab = await pngBlob.arrayBuffer();
    const b64 = _arrayBufferToBase64(ab);
    return { width: tw, height: th, pngBase64: b64 };
  }finally{
    URL.revokeObjectURL(url);
  }
}

// Convert ArrayBuffer to base64 string. Processes in 32KB chunks to avoid
// exceeding the max argument count for String.fromCharCode.apply().
function _arrayBufferToBase64(buffer){
  let binary = "";
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  for(let i=0;i<bytes.length;i+=chunkSize){
    const chunk = bytes.subarray(i, i+chunkSize);
    binary += String.fromCharCode.apply(null, chunk);
  }
  return btoa(binary);
}

// Promise wrapper around the DOM Image element's load/error events — the
// awaitable primitive _preparePngFromUrl needs to decode an already-uploaded
// map image before it can redraw it onto a canvas (crop/trim/resize).
function _loadImage(url){
  return new Promise((resolve,reject)=>{
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = ()=>resolve(img);
    img.onerror = (e)=>reject(new Error("Image decode failed"));
    img.src = url;
  });
}

// A backup's picture that is not a PNG (JPEG, WebP...), redrawn as one at
// the map's stored size so the store accepts it and every fraction still fits.
async function _backupImageToPng(b64, mime, width, height){
  const bin = atob(b64), bytes = new Uint8Array(bin.length);
  for(let i=0;i<bin.length;i++) bytes[i] = bin.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], {type: mime || "image/jpeg"}));
  try{
    const img = await _loadImage(url);
    const canvas = document.createElement("canvas");
    canvas.width = width || img.naturalWidth; canvas.height = height || img.naturalHeight;
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(r=>canvas.toBlob(r,"image/png"));
    if(!blob) throw new Error("PNG encode failed");
    return _arrayBufferToBase64(await blob.arrayBuffer());
  }finally{ URL.revokeObjectURL(url); }
}

// Like _preparePng but loads from a URL (for trim/bake operations on
// already-uploaded map images, through their signed links).
async function _preparePngFromUrl(imgUrl, maxDim, crop=null){
  const img = await _loadImage(imgUrl);
  let w = img.naturalWidth || img.width;
  let h = img.naturalHeight || img.height;

  let srcX=0, srcY=0, srcW=w, srcH=h;
  if(crop && crop.fx1>crop.fx0 && crop.fy1>crop.fy0){
    srcX = Math.round(w*crop.fx0);
    srcY = Math.round(h*crop.fy0);
    srcW = Math.max(1, Math.round(w*(crop.fx1-crop.fx0)));
    srcH = Math.max(1, Math.round(h*(crop.fy1-crop.fy0)));
  }

  const scale = Math.min(1, maxDim/Math.max(srcW,srcH));
  const tw = Math.max(1, Math.round(srcW*scale));
  const th = Math.max(1, Math.round(srcH*scale));

  const canvas = document.createElement("canvas");
  canvas.width=tw; canvas.height=th;
  const g=canvas.getContext("2d");
  g.imageSmoothingEnabled=true;
  g.drawImage(img, srcX, srcY, srcW, srcH, 0, 0, tw, th);

  const pngBlob = await new Promise(r=>canvas.toBlob(r,"image/png",0.92));
  const ab = await pngBlob.arrayBuffer();
  const b64 = _arrayBufferToBase64(ab);
  return {width:tw, height:th, pngBase64:b64};
}

// ── Setup Wizard ─────────────────────────────────────────────────────────────
// A guided walkthrough of the four steps that build a working floor plan:
// Upload, Scale, Rooms, Scanners. Every step re-uses the SAME tools the
// ordinary tabs use (_upload, and _edit in its Measure/Rooms/Receivers
// modes) — this is a thin shell around them, not a second copy of the
// upload/drawing logic, so a bug fixed in the ordinary Edit tab is fixed
// here too, automatically.
//
// ctx.state._mapsWizard = { step, mapId, _lastForcedStep } while open;
// falsy means closed and the ordinary tab bar renders instead (see the
// short-circuit at the top of render()).
//
// This is a different pattern from the Overview onboarding checklist, which
// only ever deep-links to a bare tab and leaves the household to find the
// right tool inside it themselves:
//   - one task per screen, the current step highlighted among all of them
//   - the actual tool for that step is embedded right here, not linked away
//   - Back always works; every step but Upload can be skipped and returned
//     to later — Upload can't, because there's nothing to edit without a map
//   - "is this step done" is read from setup_status.js, the SAME functions
//     the onboarding checklist uses — a second, driftable copy of "is this
//     finished" is exactly the bug class this session already fixed once
//     for LIGHT_SHAPES and the in-app help system
// `setup`: the guided Setup's step it is; its chip shows Setup's own number
// and name (setup_status.setupSteps: one order, one vocabulary, review
// 2026-11-13). `n` is the wizard's own step, kept for its state and counters.
const WIZARD_STEPS = [
  { n: 1, id: "upload",   setup: "plan" },
  { n: 2, id: "scale",    setup: "scale" },
  { n: 3, id: "rooms",    setup: "rooms" },
  { n: 4, id: "scanners", setup: "receivers" },
  { n: 5, id: "finish",   get label() { return t("Finish"); } },
  // Owner's D5 (2026-11-13): floor heights after the rooms, for a house of two indoor floors or more only. Its `n` is
  // new (6) so every saved step and counter keeps its meaning; where it goes is _wizardOrder's.
  { n: 6, id: "floors",   setup: "floors" },
];
// The wizard's steps in this house's order (Setup's, setup_status.setupSteps), Finish last.
function _wizardOrder(ctx){
  const has = new Set(_setupSteps(ctx.state).map(x => x.id));
  const by = Object.fromEntries(WIZARD_STEPS.map(s => [s.setup || s.id, s]));
  return [..._setupSteps(ctx.state).map(x => by[x.id]).filter(Boolean), by.finish].filter(s => !s.setup || has.has(s.setup));
}
// One step on (or back) in that order.
/** The plan's draft outlines and receivers, written: Save Layout's one writer, the Setup Wizard's too. */
async function _saveLayout(ctx, map){
  const ms = ctx.state.maps;
  await ctx.actions.mapsUpdateQuiet({ map_id: map.id, calibration: map.calibration||{}, notes: map.notes||"", floor_id: ms._draftFloorId,
    room_bounds: ms._draftRoomBounds, receivers: ms._draftReceivers });
  await ctx.actions.mapsRefreshQuiet();
  return (ms.list||[]).find(m => m.id === map.id) || null;
}
const _layoutKey = (rooms, rx) => JSON.stringify([rooms||{}, (rx||[]).map(r=>[r.x,r.y,r.source,r.room])]);
/** In the Setup Wizard nothing drawn waits for Save Layout (2026-11-15: a room drawn there, then Next and Finish, was
 *  never saved, and the house ended with a plan and no rooms). A finished outline, and any step left, saves what the
 *  draft holds; one write at a time, each taking the draft as it is then. Nothing on the demo house or outside the wizard. */
let _wizKeeping = Promise.resolve();
function _wizKeep(ctx){
  const ms = ctx.state.maps, map = ms && (ms.list||[]).find(m => m.id === ms._draftMapId);
  if(!ctx.state._mapsWizard || !map || ctx.state.dataMode !== "live" || ctx.state.kioskMode) return;
  if(_layoutKey(map.room_bounds, map.receivers) === _layoutKey(ms._draftRoomBounds, ms._draftReceivers)) return;
  _wizKeeping = _wizKeeping.then(async ()=>{
    try{
      await _saveLayout(ctx, map);
      if(ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("wizard_draw:kept");
      ctx.toast(t("Saved \u2714"));
    }catch(err){ ctx.toast(t("Not saved: {why}. Press Save Layout under the plan.", { why: ctx.helpers.errorText(err) }), true); }
    ctx.actions.renderRooms();
  });
}

function _wizardMove(ctx, w, by){
  _wizKeep(ctx);
  const o = _wizardOrder(ctx), i = o.findIndex(s => s.n === w.step);
  const t = o[Math.max(0, Math.min(o.length - 1, (i < 0 ? 0 : i) + by))];
  w.step = t.n;
  ctx.actions.renderRooms();
}
function _wizardChipLabel(ctx, s){
  const st = s.setup && _setupSteps(ctx.state).find(x => x.id === s.setup);
  return st ? `${st.n}. ${st.label}` : s.label;
}

// Only re-force the underlying Edit tool's mode when the wizard STEP
// changes, not on every render — otherwise switching to Rooms mode by hand
// while still on the Scale step (to peek ahead) would get stomped back to
// Measure on the very next redraw.
function _wizardForceEditMode(ctx, w, mode){
  if (w._lastForcedStep !== w.step) {
    ctx.state.maps._mode = mode;
    w._lastForcedStep = w.step;
  }
}

// In Basic a wizard step's editor has only that step's tool (no Signal walls
// or Sub-zones beside it); Advanced and Development keep every tool there.
function _wizardTools(ctx, mode){
  return ctx.state.complexity === "basic" ? { tools: [mode], openTool: mode } : { openTool: mode };
}

// The Back / Skip / Next bar every wizard step ends with. `opts.skip` gates
// whether a Skip button appears at all (a step already satisfied, e.g. scale
// already set, shows Skip so re-doing it is optional, not mandatory); `onNext`
// lets a step run its own validation/side-effect before advancing instead of
// the default plain `w.step += 1`.
function _wizardFooter(ctx, w, opts){
  opts = opts || {};
  const { el } = ctx.helpers;
  const bar = el("div",{style:"display:flex;justify-content:space-between;align-items:center;margin-top:14px;gap:10px;flex-wrap:wrap"});
  const left = el("div",{});
  if (w.step > 1) {
    const b = el("button",{class:"btn inline"}, t("← Back"));
    b.addEventListener("click", ()=>_wizardMove(ctx, w, -1));
    left.appendChild(b);
  }
  bar.appendChild(left);
  const right = el("div",{style:"display:flex;gap:8px"});
  if (opts.skip) {
    const sk = el("button",{class:"btn inline", style:"color:#94a3b8"}, opts.skipLabel || t("Skip for now"));
    sk.addEventListener("click", ()=>_wizardMove(ctx, w, 1));
    right.appendChild(sk);
  }
  // opts.next === false: no Next yet, the step's own Save is the main action (Skip still moves on).
  if (opts.next !== false) {
    const nx = el("button",{class:"btn primary"}, opts.nextLabel || t("Next →"));
    nx.addEventListener("click", ()=>{
      if (opts.onNext) opts.onNext();
      else _wizardMove(ctx, w, 1);
    });
    right.appendChild(nx);
  }
  bar.appendChild(right);
  return bar;
}

// The five wizard screens below (Upload, Scale, Rooms, Scanners, Finish) are
// thin wrappers: each states the task in plain language, shows the relevant
// completion state, then embeds the SAME underlying tool the ordinary tabs
// use (_upload or _edit in a forced mode) so nothing here duplicates drawing
// or upload logic. Each step's `skip` gate is deliberately worded around
// what makes THAT step "good enough to move on" rather than one shared rule:
// Scale and Rooms gate on "not fully done yet"; Scanners gates on "literally
// none placed" — an install with just one or two scanners has already made a
// real choice there, so Skip only offers itself when nothing has been done.
function _wizardUpload(ctx, isBasic){
  const { el, helpBtn } = ctx.helpers;
  const wrap = el("div",{});
  wrap.appendChild(el("div",{class:"muted", style:"margin-bottom:10px;line-height:1.5"},
    t("First: a photo or scan of this floor, or one of the other ways to a plan below if you have none. It doesn't need to be perfect — you'll set the real-world scale and trace rooms next.")));
  wrap.appendChild(_upload(ctx, helpBtn, isBasic));
  return wrap;
}

function _wizardScale(ctx, map, maps, w){
  const { el } = ctx.helpers;
  _wizardForceEditMode(ctx, w, "measure");
  const wrap = el("div",{});
  const done = _wizHasScale(ctx.state);
  // This plan's first scale: the one-length screen (D1). One with a scale: Edit → Measure, to measure it again.
  const first = _firstScale(ctx, map);
  wrap.appendChild(el("div",{class:"muted", style:"margin-bottom:10px;line-height:1.5"}, first
    ? t("Measure one distance you know, a doorway or a wall, so the map is to scale. Rooms, receivers and the AI tools that read your plans need it.")
    // Review 2026-11-11: say what is true (an Outside plan or Sample mode gets no one-length screen, scale or not).
    : _planHasScale(ctx.state, map && map.id)
      ? t("This plan has a scale. To measure it again, mark two lengths at different angles below; the two together check that the plan picture isn't stretched.")
      : t("This plan has no scale yet. To set it, mark two lengths at different angles below; the two together check that the plan picture isn't stretched.")));
  if (done && !first) wrap.appendChild(el("div",{style:"margin-bottom:10px;padding:8px 12px;background:#0a1f14;border:1px solid #1a4228;border-radius:6px;color:#a7f3d0;font-size:13px"},
    "✓ " + t("Scale is set for this house.")));
  if (AIW && AIW.stepSeen && !done) AIW.stepSeen(ctx, "scale");          // the rooms helper's pull trigger: met again, unfinished
  const aiw = AIW && AIW.offerLine(ctx, "maps_wizard");
  if (aiw) wrap.appendChild(aiw);
  wrap.appendChild(first
    ? NUDGE.render(ctx, map, { door: w.door || (ctx.state._setupReturn ? "setup" : "wizard"), later: false, onSaved: () => _goStep(ctx, map.id, "rooms", w, false) })
    : _edit(ctx, map, maps, _wizardTools(ctx, "measure")));
  // Before any scale, saving it is the step's main action, and Save goes on to the rooms (review 2026-11-11, C10): no Next.
  wrap.appendChild(_wizardFooter(ctx, w, { skip: !done, skipLabel: t("Skip — set this later"), nextLabel: t("Next: draw the rooms →"), next: done }));
  return wrap;
}

function _wizardRooms(ctx, map, maps, w){
  const { el } = ctx.helpers;
  _wizardForceEditMode(ctx, w, "rooms");
  const wrap = el("div",{});
  const areaNames = ((ctx.state.model && ctx.state.model.areas) || []).map(a=>a.name).filter(Boolean);
  const undrawn = _wizUndrawnAreas(ctx.state);
  const drawnCount = areaNames.length - undrawn.length;
  wrap.appendChild(el("div",{class:"muted", style:"margin-bottom:10px;line-height:1.5"},
    t("Trace the outline of each room from your Home Assistant areas onto the floor plan. Press a room's name below, click each corner of it on the plan, and double-click the last corner to close it. Each room is saved as you finish it.")));
  // Just come from the scale (or a plan with a scale and no rooms yet): say so, and what this step is.
  if (map && _planHasScale(ctx.state, map.id) && !Object.keys(map.room_bounds || {}).length)
    wrap.appendChild(el("div",{"data-next-line":"scale-set", style:_NEXT_BOX}, "✓ " + t("This plan's scale is set. This step: draw its rooms.")));
  if (AIW && AIW.stepSeen && !drawnCount) AIW.stepSeen(ctx, "rooms");     // the rooms helper's pull trigger: met again, unfinished
  const aiw = AIW && AIW.offerLine(ctx, "maps_wizard");
  if (aiw) wrap.appendChild(aiw);
  if (areaNames.length) {
    const check = el("div",{style:"margin-bottom:10px;padding:10px 12px;background:#0a1a12;border:1px solid #1a4228;border-radius:8px"});
    check.appendChild(el("div",{style:"font-weight:700;font-size:13px;color:#52b788;margin-bottom:6px"},
      tn(areaNames.length, "{drawn} of {n} room drawn", "{drawn} of {n} rooms drawn", { drawn: drawnCount })));
    if (undrawn.length) {
      const list = el("div",{style:"display:flex;flex-wrap:wrap;gap:6px"});
      // Each name starts that room (2026-11-15: the room list and Start drawing are under the plan, off the screen).
      const ms = ctx.state.maps, here = map && ms._draftMapId === map.id ? Object.keys(ms._draftRoomBounds || {}) : [];
      const now = ms._drawing && ms._drawing.room;
      for (const name of undrawn.filter(n => !here.includes(n))) {
        const b = el("button",{class:"btn inline" + (now === name ? " primary" : ""), "data-wiz-room":name, style:"font-size:11px;padding:2px 10px;border-radius:10px"}, name);
        b.addEventListener("click", ()=>{
          if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("wizard_draw:name");
          ms._mode = "rooms"; ms._selectedRoom = name; ms._drawing = { room: name, points: [] };
          ctx.actions.renderRooms();
        });
        list.appendChild(b);
      }
      if (now) check.appendChild(el("div",{"data-wiz-room-now":"1", style:"font-size:12px;color:#a7f3d0;margin-bottom:6px"},
        t("Drawing {room}: click each corner on the plan, then double-click the last one to close it.", { room: now })));
      check.appendChild(list);
    } else {
      check.appendChild(el("div",{style:"font-size:12px;color:#a7f3d0"}, t("Every room from Home Assistant has a boundary here.")));
    }
    wrap.appendChild(check);
  }
  wrap.appendChild(_edit(ctx, map, maps, _wizardTools(ctx, "rooms")));
  wrap.appendChild(_wizardFooter(ctx, w, { skip: drawnCount < areaNames.length, skipLabel: t("Skip — finish rooms later"),
    nextLabel: _nextSetupStep(ctx.state, "rooms") === "floors" ? t("Next: floor heights →") : t("Next: place the receivers →") }));
  return wrap;
}

// Floors and their heights (D5: after the rooms, two indoor floors or more): Setup's own screen, 3D Stack's Floor
// Heights card (the one Setup's step opens), here as a wizard step.
function _wizardFloors(ctx, w){
  const { el } = ctx.helpers;
  const wrap = el("div",{"data-wizard-step":"floors"});
  wrap.appendChild(el("div",{class:"muted", style:"margin-bottom:10px;line-height:1.5"}, _STEP_ABOUT.floors + " " +
    t("Until you set them, PadSpan uses an ordinary storey height.")));
  wrap.appendChild(el("div",{class:"card"},[_floorHeights(ctx, w)]));
  wrap.appendChild(_wizardFooter(ctx, w, { skip: _stepDone(ctx.state, "floors") !== true, skipLabel: t("Skip — set heights later"), nextLabel: t("Next: place the receivers →") }));
  return wrap;
}

function _wizardScanners(ctx, map, maps, w){
  const { el } = ctx.helpers;
  _wizardForceEditMode(ctx, w, "receivers");
  const wrap = el("div",{});
  // The one rule (setup_status.placedReceivers): pins on this floor's plans, and receivers on the map of the house on
  // this floor ("Put my receivers in their rooms" puts them there; the plan's own pins never counted them).
  const fid = (map && map.floor_id) || "main";
  const count = map ? _placedReceivers(ctx.state, fid).size : 0;
  const onHouse = map ? count - _placedReceivers({ maps: { list: (ctx.state.maps?.list || []).filter(m => (m.floor_id || "main") === fid) } }, fid).size : 0;
  wrap.appendChild(el("div",{class:"muted", style:"margin-bottom:10px;line-height:1.5"},
    t("Place a marker for every Bluetooth receiver on this floor, where it's actually mounted: press Add beside it in Live BLE Receivers, then drag it into position.") + " " +
    t("Or let PadSpan put each one in its room first (below, beside the receiver tools).")));
  wrap.appendChild(el("div",{"data-wizard-count":"receivers", style:"margin-bottom:10px;padding:8px 12px;background:#0a1a12;border:1px solid #1a4228;border-radius:6px;color:#a7f3d0;font-size:13px"},
    count ? tn(count, "{n} receiver placed on this floor.", "{n} receivers placed on this floor.") + (onHouse > 0
      ? " " + tn(onHouse, "{n} is on the map of your house, not pinned on this plan: drag it to where it is mounted in Calibration's first step, \"Check receiver positions\".",
        "{n} are on the map of your house, not pinned on this plan: drag them to where they are mounted in Calibration's first step, \"Check receiver positions\".") : "")
    : t("No receivers placed on this floor yet.")));
  wrap.appendChild(_edit(ctx, map, maps, _wizardTools(ctx, "receivers")));
  wrap.appendChild(_wizardFooter(ctx, w, { skip: count === 0, skipLabel: t("Skip — place receivers later"), nextLabel: t("Finish →") }));
  return wrap;
}

// What Finish says comes next: the one step list's first step not done (setup_status.firstOpenStep), with its button.
// Each a whole sentence, so a translation can order it as its language does.
const _FINISH_NEXT = {
  get scale() { return [t("Next: set the scale, so the map is to scale."), t("Set the scale →")]; },
  get rooms() { return [t("Next: draw the rooms."), t("Draw the rooms →")]; },
  get floors() { return [t("Next: say how tall each floor is, so PadSpan can tell the floors apart."), t("Floor heights →")]; },
  get receivers() { return [t("Next: place the receivers, each where it is mounted."), t("Place the receivers →")]; },
  get phone() { return [t("Next: let PadSpan know the phone or watch you carry."), t("Track your phone or watch →")]; },
  get calibration() { return [t("Next: calibrate, so PadSpan learns what those receivers actually hear from each room — a few minutes walking around with your phone gets you most of the way."), t("Go to Calibration →")]; },
};
function _wizardFinish(ctx, map, w){
  const { el } = ctx.helpers, st = ctx.state;
  const wrap = el("div",{class:"card"});
  // Review 2026-11-11 (item 13): rooms by the one rule (traced on this plan, or the house's rooms on its floor: the rooms
  // helper's), receivers by setup_status.placedReceivers, and "next" from the one step list.
  const fid = (map && map.floor_id) || "main";
  const rooms = map ? new Set([...Object.keys(map.room_bounds || {}),
    ...(map.floor_id ? Object.entries(_planRooms(st)).filter(([, g]) => g && g.floor_id === map.floor_id).map(([n]) => n) : [])]).size : 0;
  const scanners = map ? _placedReceivers(st, fid).size : 0;
  const skipped = (st.settings && st.settings.setup_progress && st.settings.setup_progress.skipped) || [];
  const next = _firstOpenStep(st, Array.isArray(skipped) ? skipped : []), say = _FINISH_NEXT[next];
  wrap.appendChild(el("div",{style:"font-weight:700;font-size:16px;margin-bottom:8px"},
    map && map.name ? t("{name} is set up", { name: map.name }) : t("This floor is set up")));
  wrap.appendChild(el("div",{class:"muted", style:"margin-bottom:14px;line-height:1.6", "data-wizard-finish":"summary"},
    tn(rooms, "{n} room drawn", "{n} rooms drawn") + ", " + tn(scanners, "{n} receiver placed.", "{n} receivers placed.") + " " +
    (say ? say[0] : t("Every set-up step is done."))));
  // What's traced here but not yet on the house the Overview draws: one
  // explicit click puts it there (wizard_build.js), missing pieces only.
  // The plan is read HERE, in the editor; the module only sees the fabric.
  // Never while the demo house is on screen (#88): its radios would become
  // phantom scanners in the real fabric, so only what Home Assistant hears.
  const offered = !!(map && planHouse && putOnMap && TSP);
  const liveSources = new Set(((ctx.state.live?.snapshot?.ble?.radios) || []).map(r => r && r.source).filter(Boolean));
  const traced = offered ? {
    mapId: map.id,
    floorId: map.floor_id || "main",
    rooms: Object.keys(map.room_bounds || {}),
    scanners: (map.receivers || []).map(r => r && r.source).filter(src => src && liveSources.has(src)),
    readable: TSP.tunePlacementReadable(((ctx.state.model || {}).map_transforms || {})[map.id]),
    boxes: _starterBoxes(ctx.state),     // the starter house's boxes still as made: a room traced here replaces its box
  } : null;
  // The Tune planner, as Calibration → Tune saves: every plan that pins
  // these scanners is planned, and one pinned at different spots or floors
  // on two plans is refused on both (tuneConflictingSources), never written
  // from whichever came last. The rows are their own baseline, so only pins
  // missing from the fabric are planned.
  const planPins = (sources) => {
    const mdl = ctx.state.model || {};
    const all = [], invalid = [];
    let refused = false;
    for (const m of (ctx.state.maps?.list || [])) {
      const rows = (m.receivers || []).filter(r => r && sources.includes(r.source));
      if (!rows.length) continue;
      const base = Object.fromEntries(rows.map(r => [r.source, { x: r.x, y: r.y }]));
      const p = TSP.tuneDiffMapDraft(m, rows, mdl.scanner_positions_m || {}, mdl.map_transforms || {}, base, true);
      if (!p || p.refused) { if (m.id === map.id) refused = true; continue; }
      all.push(...p.writes.map(w => ({ ...w, _map: m.id })));
      if (m.id === map.id) invalid.push(...(p.invalid || []));   // another plan's bad row isn't this one's
    }
    const bad = new Set(TSP.tuneConflictingSources(all));
    const writes = all.filter(w => w._map === map.id && !bad.has(w.source)).map(({ _map, ...w }) => w);
    return { writes, invalid: [...new Set([...invalid, ...bad])], refused };
  };
  const plan = traced ? planHouse(traced, ctx.state.model) : null;
  const writeBlock = TSP ? TSP.tuneWriteBlock(ctx.state) : null;
  if (plan && (plan.rooms.length || plan.scanners.length)) {
    const box = el("div",{style:"padding:10px 12px;border:1px solid #2d6a4f;border-radius:8px;margin-bottom:14px","data-wizard-build":"1"});
    if (writeBlock) {
      box.appendChild(el("div",{style:"font-size:13px"}, writeBlock));
    } else if (!plan.readable) {
      box.appendChild(el("div",{style:"font-size:13px"},
        t("Set this floor's scale first (step 2): PadSpan needs to know how big it is before it can put these rooms and receivers on the map of your house.")));
    } else {
      const parts = [plan.rooms.length ? tn(plan.rooms.length, "{n} room", "{n} rooms") : "", plan.scanners.length ? tn(plan.scanners.length, "{n} receiver", "{n} receivers") : ""].filter(Boolean);
      const what = parts.length > 1 ? t("{a} and {b}", { a: parts[0], b: parts[1] }) : parts[0];
      box.appendChild(el("div",{style:"font-size:13px;margin-bottom:8px;line-height:1.5"},
        tn(plan.rooms.length + plan.scanners.length,
          "{what} is on this floor plan but not yet on the map of your house that the Overview, the Atlas and positioning draw from. Nothing already on it changes.",
          "{what} are on this floor plan but not yet on the map of your house that the Overview, the Atlas and positioning draw from. Nothing already on it changes.", { what })
        + ((k) => k ? " " + tn(k, "Except 1 rough box from your Home Assistant rooms: the room traced here takes its place.", "Except {n} rough boxes from your Home Assistant rooms: the rooms traced here take their place.") : "")(plan.rooms.filter(r => traced.boxes[r]).length)));
      // Re-reading the model redraws this step mid-write: the flag keeps the
      // new button in progress, so a second click can't start a second build.
      const building = !!ctx.state._wizardBuilding;
      const putBtn = el("button",{class:"btn primary"}, building ? t("Putting it on the map…") : t("Put it on the map"));
      putBtn.disabled = building;
      // One press for every "Put it on the map" (wizard_build.putOnMap): Tune's Save check at the click, as before.
      putBtn.addEventListener("click", () => putOnMap(ctx, traced, { planPins, refresh: () => ctx.actions.modelRefresh(),
        writeBlock: () => TSP.tuneWriteBlock(ctx.state), t,
        roomWords: (k) => tn(k, "1 room", "{n} rooms"), rxWords: (k) => tn(k, "1 receiver", "{n} receivers"),
        // Basic has neither Layout nor Tune (review 2026-11-11, C5): its own words.
        where: ctx.state.complexity === "basic" ? t("the Rooms page and Calibration's first step show them") : t("Mapping → Layout and Calibration → Tune show them"),
        started: () => { putBtn.disabled = true; putBtn.textContent = t("Putting it on the map…"); } }));
      box.appendChild(putBtn);
    }
    wrap.appendChild(box);
  }
  const row = el("div",{style:"display:flex;gap:10px;flex-wrap:wrap"});
  // The next step's own way there (_goStep: Calibration's first step, Check receiver positions, not Beacon Tune; a
  // wizard step in the wizard).
  if (say) {
    const calBtn = el("button",{class:"btn primary", "data-next": next}, say[1]);
    calBtn.addEventListener("click", ()=>_goStep(ctx, map && map.id, next, next === "calibration" ? null : w, false));
    row.appendChild(calBtn);
  }
  const anotherBtn = el("button",{class:"btn inline"}, t("+ Set up another floor"));
  anotherBtn.addEventListener("click", ()=>{
    ctx.state.activeMapId = null;
    ctx.state._mapsWizard = { step: 1, mapId: null };
    ctx.actions.renderRooms();
  });
  row.appendChild(anotherBtn);
  const doneBtn = el("button",{class:"btn inline"}, t("Done"));
  doneBtn.addEventListener("click", ()=>{
    ctx.state._mapsWizard = null;
    ctx.state.mapsTab = "library";
    ctx.actions.renderRooms();
  });
  row.appendChild(doneBtn);
  wrap.appendChild(row);
  return wrap;
}

// Top-level wizard shell: progress dots + step chips, then dispatches to
// whichever _wizardXxx screen matches ctx.state._mapsWizard.step. A step
// chip past the current one is only clickable once a map exists (`reachable`)
// — there is nothing to jump ahead TO before Upload has produced one.
function _wizard(ctx, maps, isBasic){
  const { el } = ctx.helpers;
  const w = ctx.state._mapsWizard;

  // A map exists (just uploaded, or picked when the wizard was launched)
  // but the wizard hasn't adopted it yet — happens the render right after
  // _upload's own success handler sets activeMapId. Adopt it here rather
  // than making someone click Next to acknowledge what already happened.
  if (!w.mapId && ctx.state.activeMapId && maps.some(m => m.id === ctx.state.activeMapId)) {
    w.mapId = ctx.state.activeMapId;
  }
  const map = maps.find(m => m.id === w.mapId) || null;
  if (w.step === 1 && map) w.step = 2;
  // Every step past Upload needs a map to draw on.
  if (w.step > 1 && !map) w.step = 1;
  // Floor heights only where this house has the step (a floor removed meanwhile): on to the receivers.
  if (w.step === 6 && !_wizardOrder(ctx).some(s => s.n === 6)) w.step = 4;

  // Opt-in usage report: which step was REACHED, once per distinct visit —
  // guarded the same way _wizardForceEditMode guards its own re-force, so a
  // re-render while sitting on one step (typing, dragging) never re-counts.
  if (w._telemetryStep !== w.step) {
    w._telemetryStep = w.step;
    if (ctx.actions.telemetryEvent) {
      if (w.step === 1) ctx.actions.telemetryEvent("wizard_maps_step_upload");
      else if (w.step === 2) ctx.actions.telemetryEvent("wizard_maps_step_scale");
      else if (w.step === 3) ctx.actions.telemetryEvent("wizard_maps_step_rooms");
      else if (w.step === 4) ctx.actions.telemetryEvent("wizard_maps_step_scanners");
      else if (w.step === 5) ctx.actions.telemetryEvent("wizard_maps_step_finish");
      else if (w.step === 6) ctx.actions.telemetryEvent("wizard_maps_step_floors");
    }
  }

  const root = el("div",{});

  const head = el("div",{class:"card", style:"margin-bottom:12px"});
  const hrow = el("div",{style:"display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px"});
  hrow.appendChild(el("div",{style:"display:flex;align-items:center;gap:8px"},[
    el("div",{style:"font-weight:700;font-size:16px"},
      !map ? t("Set up a floor plan") : map.name ? t("Setting up: {name}", { name: map.name }) : t("Setting up: this floor plan")),
    ctx.helpers.helpBtn ? ctx.helpers.helpBtn("maps_wizard") : null,
  ]));
  const closeBtn = el("button",{class:"btn inline", style:"font-size:12px"}, t("Exit setup"));
  closeBtn.addEventListener("click", ()=>{
    // Reaching Finish already counts as the step-5 funnel entry above —
    // this is only for someone who left before getting there.
    if (w.step !== 5 && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("wizard_maps_exited_early");
    _wizKeep(ctx);
    ctx.state._mapsWizard = null;
    ctx.state.mapsTab = map ? "edit" : "library";
    ctx.actions.renderRooms();
  });
  hrow.appendChild(closeBtn);
  head.appendChild(hrow);

  const dots = el("div",{style:"display:flex;gap:6px;margin-top:12px"});
  const stepList = el("div",{style:"display:flex;flex-wrap:wrap;gap:4px;margin-top:8px"});
  const _order = _wizardOrder(ctx);
  for (const s of _order){
    const isCurrent = s.n === w.step;
    const reachable = s.n === 1 || !!map;
    // Done marks from the one rule Setup and Getting started read (setup_status.stepDone; review 2026-11-11, C8): the
    // dots and chips said only how far along the wizard's own pages someone was.
    const done = !!s.setup && _stepDone(ctx.state, s.setup) === true;
    dots.appendChild(el("div",{style:`flex:1;height:4px;border-radius:2px;background:${done ? "#52b788" : isCurrent ? "#5eead4" : "#1b3526"}`}));
    const chip = el("button",{
      class: "btn inline" + (isCurrent ? " primary" : ""), "data-wizard-chip": s.setup || s.id, "data-done": done ? "1" : "0",
      style: `font-size:11px;padding:3px 10px;` + (reachable ? "" : "opacity:.4;cursor:not-allowed"),
    }, (done ? "✓ " : "") + _wizardChipLabel(ctx, s));
    chip.disabled = !reachable;
    if (reachable) chip.addEventListener("click", ()=>{ _wizKeep(ctx); w.step = s.n; ctx.actions.renderRooms(); });
    stepList.appendChild(chip);
  }
  head.appendChild(dots);
  head.appendChild(stepList);
  root.appendChild(head);

  // Back to Setup (views/setup.js) keeps the draft through this, on every step (2026-11-16: it was set by the rooms
  // step alone, so a receiver placed after opening the wizard at its receivers step was lost on Back to Setup).
  ctx.state.maps._keepDraft = () => _wizKeep(ctx);
  const body = el("div",{});
  if (w.step === 1) body.appendChild(_wizardUpload(ctx, isBasic));
  else if (w.step === 2) body.appendChild(_wizardScale(ctx, map, maps, w));
  else if (w.step === 3) body.appendChild(_wizardRooms(ctx, map, maps, w));
  else if (w.step === 4) body.appendChild(_wizardScanners(ctx, map, maps, w));
  else if (w.step === 6) body.appendChild(_wizardFloors(ctx, w));
  else body.appendChild(_wizardFinish(ctx, map, w));
  root.appendChild(body);

  return root;
}

// Edit → Radios: the selected radio's mounting height. The same value,
// command and payload as Calibration → Tune's "Save Z" (one height, two
// places): read from the model's scanner_positions_m[source].z_m, written
// with padspan_ha/fabric_scanner_z_set {source, z_m}. Only the height is
// sent — never a position. Shares Tune's fabric-writer lock when Tune has
// been opened, so a height never lands in the middle of a Tune save.
function _rxHeightRow(ctx, sel, rerender){
  const { el } = ctx.helpers;
  const src = (sel && sel.source) || "";
  const fab = src ? ((ctx.state.model && ctx.state.model.scanner_positions_m) || {})[src] : null;
  if(!fab){
    return el("div",{class:"muted", style:"font-size:11px;margin-top:8px", "data-rx-height":"none"},
      t("Height: set once this radio has a position (Save Layout, then Calibration → Tune → Save)."));
  }
  const zInp = el("input",{type:"number", min:"0", max:"100", step:"0.1",
    style:"width:72px;background:#071008;border:1px solid #2d4a38;color:#e2e8f0;padding:6px 8px;border-radius:8px;font-size:12px"});
  zInp.value = String(fab.z_m != null ? fab.z_m : 2.4);
  zInp.setAttribute("aria-label", t("Height above floor (m)"));
  const zBtn = el("button",{class:"btn inline", style:"margin-top:0",
    title:t("Mounting height above this radio's own floor. Used for 3D distance; survives map syncs. Same value as Calibration → Tune.")}, t("Save height"));
  zBtn.addEventListener("click", async ()=>{
    const v = parseFloat(zInp.value);
    if(!Number.isFinite(v) || v < 0 || v > 100){
      ctx.toast(t("Height must be 0–100 m"), true);
      return;
    }
    const ts = (TSP && ctx.state._calibTune) || null;
    if(ts && !TSP.tuneTryAcquire(ts)){
      ctx.toast(t("A save is in progress — try again in a moment"), true);
      return;
    }
    zBtn.disabled = true;
    try{
      const res = await ctx.actions.callWS({
        type: "padspan_ha/fabric_scanner_z_set",
        source: src, z_m: v,
      });
      if(res && res.ok === false){
        ctx.toast(t("Save failed: height not stored"), true);
        return;
      }
      // Publish the acknowledged height before refreshing (modelRefresh
      // swallows fetch errors), rounded as the backend stores it.
      try{
        const mdl = ctx.state.model || (ctx.state.model = {});
        const spm = mdl.scanner_positions_m || (mdl.scanner_positions_m = {});
        const prev = spm[src];
        spm[src] = { ...(prev && typeof prev === "object" ? prev : {}),
          z_m: Math.round(Math.max(0, Math.min(100, v)) * 100) / 100 };
      }catch(_e){ /* best-effort */ }
      ctx.toast(t("{name}: height set to {m} m", { name: sel.label || src, m: v }));
      if(ts) ts._tuneRev = (ts._tuneRev || 0) + 1;
      if(ctx.actions.modelRefresh) await ctx.actions.modelRefresh();
    }catch(e){
      ctx.toast(t("Save failed: height not stored"), true);
    }finally{
      if(ts) TSP.tuneRelease(ts);
      zBtn.disabled = false;
    }
    if(rerender) rerender();
  });
  return el("div",{style:"display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:8px", "data-rx-height":src},[
    el("span",{class:"muted", style:"font-size:12px"}, t("Height above floor (m)")),
    zInp,
    zBtn,
  ]);
}

// ── Edit Tab ─────────────────────────────────────────────────────────────────
// Full map editor with two modes:
//   Receivers mode — double-click to place BLE scanner markers, drag to
//                    reposition, assign room from HA Area Registry, auto-detect
//                    live BLE radios for one-click placement.
//   Rooms mode    — click to draw polygon room boundaries, auto-circle fallback
//                    for rooms with assigned receivers but no polygon yet.
//
// Draft state is kept on ctx.state.maps._draft* so edits survive tab switches
// within the same session. Changes are only persisted on explicit "Save Layout".
// Also includes Trim Image and Rotate Image sub-panels.
//
// opts.tools: the only tools offered (Basic's wizard steps and focused views:
// one of receivers, rooms, measure); the Signal walls tool's Enclose goes
// with them. opts.openTool: the tool a plan opens on (a wizard step's), not
// Radios. opts.focused (Basic, a link's part, views/focus.js): no map or
// floor switch, Trim, Rotate, Suggest Placement or "All rooms / receivers"
// either, so the one task is all there is.
// Mapping → Edit on a plan, or in its place the one-length screen: while the
// upload's nudge waits on the plan (door "upload"), or when _openMeasure asked
// for that plan's first scale (ctx.state._firstScale). Later ends it here.
function _editOrFirstScale(ctx, map, maps){
  const fs = ctx.state._firstScale;
  const asked = !!(fs && map && fs.mapId === map.id && _firstScale(ctx, map));
  if (NUDGE && map && (asked || NUDGE.pending(ctx, map))) {
    return NUDGE.render(ctx, map, { door: asked ? fs.door : "upload", onLater: () => { ctx.state._firstScale = null; },
      onSaved: () => { ctx.state._firstScale = null; _goStep(ctx, map.id, "rooms", null, false); } });
  }
  return _edit(ctx, map, maps, { next: true });
}

// ── The product's order, step to step (review 2026-11-13, break 2) ──────────
// Save leads on: a first scale saved takes the person to drawing that plan's
// rooms; a screen where they may want to keep working (drawing more rooms,
// placing more receivers) shows "Next: …" with one button instead. In the
// Setup Wizard its own steps; outside it, Basic goes to the wizard's step and
// Advanced to Edit with that step's tool. `counted`: a Next button pressed
// (setup_next:<step>); a Save that goes on by itself is not.
const _STEP_TOOL = { rooms: "rooms", receivers: "receivers" };
const _WIZ_STEP = { scale: 2, rooms: 3, receivers: 4, floors: 6 };
function _goStep(ctx, mapId, step, w, counted = true){
  const st = ctx.state, ms = st.maps || (st.maps = {});
  if (counted && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("setup_next:" + step);
  if (step === "phone") {            // Setup's own phone step: the phone wizard (or the Overview's Track Your Phone card)
    st._mapsWizard = null;
    if (ctx.actions.openSetupStep) ctx.actions.openSetupStep("phone");
    return;
  }
  if (step === "calibration") {
    st._mapsWizard = null;
    if (ctx.actions.openSetupStep && _surfacesForEdition(["setup"], st.settings).length) { ctx.actions.openSetupStep("calibration"); return; }
    st.view = "calibration";
    st._calibWizard = { step: 1 };      // as Setup's step opens it (setup.js openStep): Check receiver positions
    if (ctx.actions.renderNav) ctx.actions.renderNav();
    ctx.actions.renderRooms();
    return;
  }
  if (w) { w.step = _WIZ_STEP[step]; ctx.actions.renderRooms(); return; }
  if (step === "floors") {            // Setup's own floors screen (Basic: that card alone; Advanced: 3D Stack)
    if (ctx.actions.openSetupStep && _surfacesForEdition(["setup"], st.settings).length) { ctx.actions.openSetupStep("floors"); return; }
    ctx.actions.setMapsTab("stack");
    ctx.actions.renderRooms();
    return;
  }
  if (st.complexity === "basic") {
    ctx.actions.mapsSetActive(mapId);
    st._mapsWizard = { step: _WIZ_STEP[step], mapId };
    ctx.actions.renderRooms();
    return;
  }
  // Advanced: Edit on that plan with the step's tool (at once on the open draft, else one-shot as _openMeasure does).
  if (ms._draftMapId === mapId) { ms._mode = _STEP_TOOL[step]; ms._drawing = null; ms._selectedRxId = null; }
  else ms._openMode = _STEP_TOOL[step];
  ctx.actions.mapsSetActive(mapId);
  ctx.actions.setMapsTab("edit");
  ctx.actions.renderRooms();
}

// What the plan open in Edit needs next, as one line: no scale, the quiet
// "No scale yet: Measure"; a scale and no rooms, the scale set and the rooms
// next (with the rooms helper's line where its rule offers it); rooms and no
// receivers, the receivers; receivers, calibration until it is done. Read
// from what is saved, so Save Layout paints it again (Edit's onSaved).
const _NEXT_BOX = "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:#a7f3d0;line-height:1.5;margin:6px 0;padding:6px 10px;background:#0a1f14;border:1px solid #1a4228;border-radius:8px";
// After Save Floor Heights (review 2026-11-11, C6): the "Next: …" line the other steps have, read from what is saved
// so the save paints it, on Setup's floors screen (Basic: the card alone; Advanced: 3D Stack) and the wizard's step.
// Next is the first step after the floors not done; in the wizard its own footer's Next is the button.
function _floorsNext(ctx, w){
  const { el } = ctx.helpers, st = ctx.state;
  if (st.kioskMode || st.dataMode !== "live" || _stepDone(st, "floors") !== true) return null;
  const steps = _setupSteps(st).map(s => s.id), i = steps.indexOf("floors");
  const next = i < 0 ? null : steps.slice(i + 1).find(id => _stepDone(st, id) !== true);
  if (!next || _stepDone(st, next) === null) return null;   // not known yet (calibration's points not read): say nothing
  const say = next === "receivers" ? [t("Floor heights are set. Next: place the receivers, each where it is mounted."), t("Place the receivers →")]
    : next === "phone" ? [t("Floor heights are set. Next: let PadSpan know the phone or watch you carry."), t("Track your phone or watch →")]
    : [t("Floor heights are set. Next: calibrate, a few minutes walking round the house with your phone."), t("Calibrate →")];
  // Setup's own step (it leaves Basic's focused card, with the bar back to Setup), as _goStep opens floors and calibration.
  const go = () => (ctx.actions.openSetupStep && _surfacesForEdition(["setup"], st.settings).length)
    ? ctx.actions.openSetupStep(next) : _goStep(ctx, st.activeMapId, next, null);
  return el("div",{"data-next-line":next, style:_NEXT_BOX},[
    el("span",{style:"flex:1 1 220px"}, "✓ " + say[0]),
    ...(w ? [] : [el("button",{class:"btn inline primary", style:"font-size:12px", "data-next":next, onclick:go}, say[1])])]);
}

function _nextLine(ctx, map){
  const { el } = ctx.helpers, st = ctx.state;
  // Review 2026-11-11: no "Next:" on an outdoor plan, nor anywhere on a house whose every set-up step is done; a plan
  // has rooms by the one rule (setup_status.planRoomed: traced on it, or the house's rooms on its floor).
  if (!map || st.kioskMode || st.dataMode !== "live" || isOutdoorFloorId(map.floor_id)) return null;
  if (!_planHasScale(st, map.id)) return NUDGE ? NUDGE.reminderLine(ctx, map, () => _openMeasure(ctx, map.id, "reminder")) : null;
  if (_setupDone(st)) return null;
  const go = (label, step) => el("button",{class:"btn inline primary", style:"font-size:12px", "data-next":step, onclick:()=>_goStep(ctx, map.id, step, null)}, label);
  if (!_planRoomed(st, map)) {
    const aiw = AIW && AIW.offerLine(ctx, "maps_wizard");
    return el("div",{"data-next-line":"rooms"},[
      el("div",{style:_NEXT_BOX},[el("span",{style:"flex:1 1 220px"}, "✓ " + t("This plan's scale is set. Next: draw its rooms. Pick a room under the plan and click around its outline.")),
        go(t("Draw the rooms →"), "rooms")]),
      ...(aiw ? [aiw] : [])]);
  }
  if (_nextSetupStep(st, "rooms") === "floors" && _stepDone(st, "floors") !== true) return el("div",{"data-next-line":"floors", style:_NEXT_BOX},[
    el("span",{style:"flex:1 1 220px"}, "✓ " + t("This plan has rooms. Next: say how tall each floor is, so PadSpan can tell the floors apart.")), go(t("Floor heights →"), "floors")]);
  if (!_placedReceivers(st, map.floor_id || "main").size) return el("div",{"data-next-line":"receivers", style:_NEXT_BOX},[
    el("span",{style:"flex:1 1 220px"}, "✓ " + t("This plan has rooms. Next: place the receivers, each where it is mounted.")), go(t("Place the receivers →"), "receivers")]);
  if (_stepDone(st, "phone") === false) return el("div",{"data-next-line":"phone", style:_NEXT_BOX},[
    el("span",{style:"flex:1 1 220px"}, "✓ " + t("This plan has receivers. Next: let PadSpan know the phone or watch you carry.")), go(t("Track your phone or watch →"), "phone")]);
  if (st.calibration && _wizHasCal(st)) return null;
  return el("div",{"data-next-line":"calibration", style:_NEXT_BOX},[
    el("span",{style:"flex:1 1 220px"}, "✓ " + t("This plan has receivers. Next: calibrate, a few minutes walking round the house with your phone.")), go(t("Calibrate →"), "calibration")]);
}

function _edit(ctx, map, allMaps, opts){
  const { el, roomColor, helpBtn } = ctx.helpers;
  const card = el("div",{class:"card"});
  const _tools = (opts && Array.isArray(opts.tools) && opts.tools.length) ? opts.tools : null;
  const _toolOk = (m) => !_tools || _tools.includes(m);
  const _focused = !!(opts && opts.focused);
  if(_focused) card.setAttribute("data-focus-part", _tools ? _tools.join(" ") : "edit");

  if(!map){
    ctx.state.maps._openMode = null;   // the plan asked for is gone: its one-shot tool is not kept for the next one opened
    card.appendChild(el("div",{class:"muted"},t("No map selected. Go to Library or Upload tab.")));
    return card;
  }

  const floors = (ctx.state.model && ctx.state.model.floors) ? ctx.state.model.floors : [];
  const floorById = (id)=>floors.find(f=>f.id===id) || null;

  // --- Draft state (per-map) ---
  // Reset drafts when switching to a different map — or when the map's
  // PICTURE changed under this one. Drafts are fractions of an image; a
  // trim, rotate or replace (from the toolbar here, another tab, another
  // user) renormalizes the server's fractions into the new image space,
  // and a draft seeded from the old picture then re-imposes old-space
  // coordinates on Save, silently undoing the server's renormalization.
  // The image sha is the picture's identity, so the draft lives exactly
  // as long as the picture it was traced against.
  const _draftImgSha = (map.image && map.image.sha256) || null;
  if(!ctx.state.maps._draftReceivers || ctx.state.maps._draftMapId !== map.id
     || ctx.state.maps._draftImageSha !== _draftImgSha){
    ctx.state.maps._draftReceivers = (map.receivers||[]).map(r=>({
      id: r.id||"",
      label: r.label||"",
      x: Number(r.x||0),
      y: Number(r.y||0),
      room: r.room || "",
      source: r.source || ""
    }));
    // Backfill: older receivers may lack a `source` field (MAC address).
    // Match by label against live BLE radios and persist the backfill so
    // future stale-receiver checks can work reliably.
    const _snap = (ctx.state.live && ctx.state.live.snapshot) || null;
    const _radios = (_snap && _snap.ble && Array.isArray(_snap.ble.radios)) ? _snap.ble.radios : [];
    if(_radios.length){
      let _backfilled = false;
      for(const dr of ctx.state.maps._draftReceivers){
        if(dr.source) continue;
        const match = _radios.find(r => (r.name && dr.label && r.name.toLowerCase() === dr.label.toLowerCase()) || r.source === dr.id);
        if(match){ dr.source = match.source; _backfilled = true; }
      }
      // Source backfill is a label fix on the map draft only — it never
      // touched real-world coordinates and no longer pretends to.
    }
    ctx.state.maps._draftRoomBounds = JSON.parse(JSON.stringify(map.room_bounds||{}));
    ctx.state.maps._draftFloorId = map.floor_id || (floors[0] && floors[0].id) || "main";
    ctx.state.maps._draftMapId = map.id;
    ctx.state.maps._draftImageSha = _draftImgSha;
    ctx.state.maps._selectedRxId = null;
    // receivers | rooms | barriers | measure. _openMode: a one-shot tool to
    // open in, set by the Rooms page's "Edit outline" (rooms.js), so loading
    // the plan does not put it back on Radios.
    // With nothing asked for, the tool the plan needs next: Rooms while it has none (setup_status.planRoomed: its own or
    // the house's on its floor), else Radios (review 2026-11-13); a house whose set-up is done opens on Radios as ever.
    ctx.state.maps._mode = (opts && opts.openTool) || ctx.state.maps._openMode
      || (_planRoomed(ctx.state, map) || _setupDone(ctx.state) ? "receivers" : "rooms");
    ctx.state.maps._openMode = null;
    // _openRoom: the room the Rooms page's "Edit outline" opened it on.
    ctx.state.maps._selectedRoom = ctx.state.maps._openRoom || "";
    ctx.state.maps._openRoom = null;
    ctx.state.maps._drawing = null; // {room, points:[]} or barrier drawing
    ctx.state.maps._selectedBarrierId = null;
    ctx.state.maps._barrierMaterial = "metal";
    ctx.state.maps._recommendPoly = null;
  } else if (ctx.state.maps._openRoom) {
    // Already open on this plan: the Rooms tool and the room, drafts kept.
    ctx.state.maps._mode = ctx.state.maps._openMode || "rooms";
    ctx.state.maps._selectedRoom = ctx.state.maps._openRoom;
    ctx.state.maps._drawing = null;
    ctx.state.maps._openMode = null;
    ctx.state.maps._openRoom = null;
  }
  // The Receivers page's Place / Move (views/receivers.js): a one-shot that
  // opens Radios with that receiver selected (none: just Radios).
  if(ctx.state.maps._openRadios){
    const _src = ctx.state.maps._openRadios.source;
    const _want = ctx.state.maps._openRadios.rxId
      || (_src ? (ctx.state.maps._draftReceivers.find(r=>r.source===_src||r.id===_src) || {}).id : null);
    ctx.state.maps._openRadios = null;
    ctx.state.maps._mode = "receivers";
    if(_want && ctx.state.maps._draftReceivers.some(r=>r.id===_want)) ctx.state.maps._selectedRxId = _want;
  }
  // Only the tools offered: anything else open goes to the first of them.
  if(_tools && !_tools.includes(ctx.state.maps._mode)){
    ctx.state.maps._mode = _tools[0];
    ctx.state.maps._drawing = null;
  }

  // Cache-buster: map.updated changes on every trim/replace so the browser fetches fresh content
  const url = map.image && map.image.filename
    ? ctx.helpers.mapImageUrl(map)
    : null;

  // Rooms eligible for this map's floor
  const _modelAreas = ctx.state.model?.areas || [];
  const areaNames = _modelAreas.map(a => a.name);
  const tagMapNames = Object.keys(ctx.state.roomTagMap || {});
  // Also pull room names from live snapshot rooms (fallback when model_get hasn't loaded)
  const _snapRooms = [];
  if(ctx.state.live?.snapshot?.room_tag_map_live) _snapRooms.push(...Object.keys(ctx.state.live.snapshot.room_tag_map_live));
  if(ctx.state.live?.snapshot?.room_tag_map) _snapRooms.push(...Object.keys(ctx.state.live.snapshot.room_tag_map));
  const allRooms = [...new Set([...areaNames, ...tagMapNames, ..._snapRooms])].sort();
  const mapFloorId = ctx.state.maps._draftFloorId || "main";
  // Build area→floor lookup from HA area registry (authoritative source)
  const _areaFloor = {};
  for(const a of _modelAreas) if(a.floor_id) _areaFloor[a.name] = a.floor_id;
  const eligibleRooms = allRooms.filter(r=>{
    // Check area registry first (HA's authoritative floor assignment)
    const areaFid = _areaFloor[r];
    if(areaFid) return areaFid === mapFloorId;
    // Fall back to room_meta (PadSpan's own metadata)
    const meta = ctx.state.model?.room_meta?.[r];
    if(meta?.floor_id) return meta.floor_id === mapFloorId;
    // No floor info → show on all floors (don't hide rooms)
    return true;
  });

  // Map selector — switch between maps directly from the Edit tab
  const mapSel = document.createElement("select");
  mapSel.className = "select";
  for(const m of (allMaps || [])){
    const o = document.createElement("option");
    o.value = m.id;
    o.textContent = m.name || m.id;
    if(m.id === map.id) o.selected = true;
    mapSel.appendChild(o);
  }
  mapSel.onchange = ()=>{ ctx.actions.mapsSetActive(mapSel.value); };

  const titleBtns = el("div",{style:"display:flex;gap:8px;align-items:center;flex-wrap:wrap;justify-content:flex-end"}, _focused ? [] : [
    el("div",{class:"muted", style:"font-size:12px"},t("Map:")),
    mapSel,
    el("div",{class:"muted", style:"font-size:12px"},t("Floor:")),
    _floorSelect(floors, mapFloorId, async (fid)=>{
      ctx.state.maps._draftFloorId = fid;
      if(ctx.state.maps._selectedRoom && !eligibleRooms.includes(ctx.state.maps._selectedRoom)){
        ctx.state.maps._selectedRoom = "";
        ctx.state.maps._drawing = null;
      }
      ctx.actions.renderRooms();
    }),
  ]);
  const title = el("div",{style:"display:flex;justify-content:space-between;align-items:center;gap:10px"},[
    el("div",{},[
      el("div",{style:"font-weight:700"}, t("Edit: {name}", { name: map.name || map.id })),
      el("div",{class:"muted", style:"font-size:12px"}, !_focused ? t("Draw the rooms, then place the receivers. Save when done.")
        : _toolOk("rooms") ? t("Draw the room's outline on the plan, then Save Layout.")
        : t("Drag the receiver to where it is mounted and set its height, then Save Layout.")),
    ]),
    titleBtns,
  ]);

  // --- Stage ---
  const stage = document.createElement("div");
  stage.className = "mapstage";

  const img = new Image();
  img.className = "mapimg";
  if(url && !map.image?.missing) img.src = url;
  // No picture (restored without one): the stage keeps the map's own shape,
  // so its rooms and pins are drawn where they belong.
  else if(map.image?.missing && map.image.width > 0 && map.image.height > 0) stage.style.aspectRatio = `${map.image.width} / ${map.image.height}`;

  const overlay = document.createElement("div");
  overlay.className = "mapoverlay";

  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class","mapvector");
  svg.setAttribute("viewBox","0 0 1 1");
  svg.setAttribute("preserveAspectRatio","none");

  overlay.appendChild(svg);
  stage.appendChild(img);
  stage.appendChild(overlay);

  // ── Walls are in the fabric, in metres. The photo is where you DRAW one ──
  // A wall drawn here is converted through this map's metre transform and
  // stored in the fabric with an id, exactly like a calibration pin or a
  // scanner placed on a plan; the walls shown here are the fabric's, projected
  // back onto the picture. There is no per-photo list of walls any more (the
  // one there was, positioning never read). No transform, no walls: measure
  // the map first.
  const _wallTx = () => (ctx.state.model?.map_transforms || {})[map.id] || null;
  const _wallFloor = () => String(ctx.state.maps._draftFloorId || map.floor_id || "main");
  // Drawing rooms (room_snap.js) in the plan's own metres: across and down the picture, by its scale. No scale, no
  // metres: a corner still lands on another room's (in screen pixels), with no grid, and nothing is straightened.
  const _planK = () => {
    const t = _wallTx(), sx = Math.abs(Number(t && t.scale_x_m)), sy = Math.abs(Number(t && t.scale_y_m));
    return sx > 1e-3 && sy > 1e-3 ? [sx, sy] : null;
  };
  // A corner of `room` clicked at x, y (fractions): on another room's corner, else its edge, else the grid.
  const _roomSnap = (x, y, room) => {
    const rect = overlay.getBoundingClientRect(), k = _planK();
    const w = Math.max(1, rect.width), [kx, ky] = k || [w, Math.max(1, rect.height)];
    const outlines = Object.entries(ctx.state.maps._draftRoomBounds || {})
      .filter(([r, b]) => r !== room && b && b.type === "poly" && Array.isArray(b.points))
      .map(([, b]) => b.points.map(p => [p[0] * kx, p[1] * ky]));
    const s = SNAP.snapPoint([x * kx, y * ky], { ...SNAP.snapTargets(outlines), tol: SNAP.SNAP_PX * kx / w, grid: k ? SNAP.GRID_M : 0 });
    return [clamp01(s.p[0] / kx), clamp01(s.p[1] / ky)];
  };
  const _MAT_ATTEN = Object.fromEntries(Object.entries(WM.WALLS).map(([m, v]) => [m, v[0]]));
  const _MAT_COLORS = WM.COLOURS;
  const _matWord = (mat) => ({ metal: t("Metal"), concrete: t("Concrete"), brick: t("Brick"), custom: t("Custom"), open: t("Open (Loft)"),
    stud: t("Interior stud wall"), exterior: t("Outside wall"), exterior_efficient: t("Outside wall, energy-efficient or stucco on mesh"),
    glass: t("Clear glass"), glass_low_e: t("Low-E glass") })[mat] || mat;
  const _matLower = (mat) => ({ metal: t("metal"), concrete: t("concrete"), brick: t("brick"), custom: t("custom"), open: t("open"),
    stud: t("interior stud wall"), exterior: t("outside wall"), exterior_efficient: t("outside wall, energy-efficient or stucco on mesh"),
    glass: t("clear glass"), glass_low_e: t("low-E glass") })[mat] || mat;
  // Custom is the one material with a number the user sets (0–30 dB, 6 until
  // they do): an old plaster-and-lath wall, a thick stone one, a glass block.
  const _customDb = () => {
    const v = Number(ctx.state.maps._barrierCustomDb);
    return Number.isFinite(v) && ctx.state.maps._barrierCustomDb !== "" ? Math.max(0, Math.min(30, v)) : 6;
  };
  const _attenFor = (mat) => mat === "custom" ? _customDb() : (_MAT_ATTEN[mat] ?? 6);
  const _fabricWallsHere = () => {
    const tf = _wallTx(); if (!tf) return [];
    const fid = _wallFloor();
    const out = [];
    for (const b of (ctx.state.model?.rf_barriers_m || [])) {
      if (String(b.floor_id || "main") !== fid) continue;
      const pts = (b.points_m || []).map(p => metresToMapFrac(tf, Number(p[0]), Number(p[1]))).filter(Boolean);
      if (pts.length < 2) continue;
      out.push({ id: b.id, name: b.name || "", material: b.material || "custom",
                 attenuation_dbm: b.attenuation_dbm ?? 6, points: pts,
                 linked_entity_id: b.linked_entity_id || null,
                 invert_state: !!b.invert_state, rail: b.rail });
    }
    return out;
  };
  const _placeWall = async (name, material, atten, fracPts) => {
    const tf = _wallTx();
    if (!tf) { ctx.toast(t("Measure this map first (Measure tool) — walls are stored in metres."), true); return null; }
    const points_m = fracPts.map(p => mapFracToMetres(tf, clamp01(p[0]), clamp01(p[1])))
      .map(q => [Math.round(q[0] * 1000) / 1000, Math.round(q[1] * 1000) / 1000]);
    try {
      // An Open (Loft) edge drawn from now on starts with no railing in Live
      // Aboard (rail "none"; the Railing button on its row changes it).
      const r = await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set", barrier: {
        name, material, attenuation_dbm: atten, floor_id: _wallFloor(), points_m, ...(material === "open" ? { rail: "none" } : {}) } });
      await ctx.actions.modelRefresh();
      return r && r.barrier ? r.barrier.id : null;
    } catch (e) { ctx.toast(t("Could not place wall: {why}", { why: ctx.helpers.errorText(e) }), true); return null; }
  };
  const _removeWall = async (id) => {
    try {
      await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_remove", barrier_id: id });
      await ctx.actions.modelRefresh();
    } catch (e) { ctx.toast(t("Could not remove wall: {why}", { why: ctx.helpers.errorText(e) }), true); }
  };

  // ── Open edges: a room edge with no wall on it (a loft, an open plan) ──────
  // Signal already passes where no wall is drawn: the solver and the coverage
  // map add up the walls a ray crosses and nothing else. Marking the edge
  // Open (0 dB) records that on the map, and the 3D house leaves out the
  // wall it would otherwise derive there (live_aboard_house.js openAt). A tap
  // opens only the stretch the edge shares with the room next door, and an
  // edge with no neighbour whole (2026-11-02), in the same metres the 3D
  // house reads, so nothing is re-traced by hand; what an open wall already
  // runs along is written once (openGaps). `rail: "none"`: a new open edge has
  // no railing until one is chosen (the per-edge rail key; the store keeps it).
  // A signal wall already on the stretch is replaced only on a confirm naming
  // what changes (positioning does), and only that stretch of it goes: its
  // first surviving piece keeps its id, as a door cut does. All one save, all
  // or nothing (fabric_open_edges_apply).
  const _openEdgeGeom = () => {
    const fid = _wallFloor(), rb = ctx.state.maps._draftRoomBounds || {};
    return Object.fromEntries(Object.entries(ctx.state.model?.room_geometry_m || {})
      .filter(([r, g]) => g && g.type === "poly" && String(g.floor_id || "main") === fid && rb[r]));
  };
  const _barriersHere = () => (ctx.state.model?.rf_barriers_m || []).filter(x => String(x.floor_id || "main") === _wallFloor());
  const _openBarriersHere = () => _barriersHere().filter(x => String(x.material || "").trim().toLowerCase() === "open");
  const _openEdgeRecord = (room, [a, b]) => ({ name: `Open edge — ${room}`, material: "open", attenuation_dbm: 0, rail: "none",
    floor_id: _wallFloor(), points_m: [[a[0], a[1]], [b[0], b[1]]] });
  // The tool's one write. null when refused: the refusal is on screen, and stays.
  const _openEdgesApply = async (action, set_barriers, remove_barrier_ids = []) => {
    try {
      const r = await ctx.actions.callWS({ type: "padspan_ha/fabric_open_edges_apply", action, set_barriers, remove_barrier_ids });
      await ctx.actions.modelRefresh();
      return r && r.ok ? r : null;
    } catch (e) { ctx.toast(t("Could not change the open edges: {why}", { why: ctx.helpers.errorText(e) }), true); return null; }
  };
  // One write at a time: a double tap writes once, and no second confirm opens.
  const _oneOpenEdgeWrite = async (work) => {
    if (ctx.state.maps._openEdgeBusy) return;
    ctx.state.maps._openEdgeBusy = true;
    try { await work(); } finally { ctx.state.maps._openEdgeBusy = false; }
  };
  const _metres = (m) => `${m.toFixed(2)} m`;
  // What replacing the walls along a stretch writes, and what the confirm says of it.
  const _replaceWalls = (walls, [p, q], room, neighbour) => {
    const set = [], remove = [], lines = [];
    for (const { bar, along_m } of walls) {
      const { kept, kept_m } = cutWallAlong(bar.points_m, p, q);
      kept.forEach((points_m, i) => {
        const piece = { ...bar, name: bar.name || "Wall", points_m };
        if (i) { delete piece.id; piece.name = `${piece.name} (${i + 1})`; }
        set.push(piece);
      });
      if (!kept.length) remove.push(bar.id);
      const kind = `${_matLower(bar.material || "custom")}, ${bar.attenuation_dbm ?? 6} dB`;
      lines.push(t("\"{wall}\" ({kind}) runs along {len} of it. That part of the wall goes.", { wall: bar.name || t("Wall"), kind, len: _metres(along_m) })
        + " " + (kept.length ? t("The wall continues past it: the other {len} stay as they are.", { len: _metres(kept_m) }) : t("Nothing of the wall is left.")));
    }
    const len = _metres(Math.hypot(q[0] - p[0], q[1] - p[1]));
    return { set, remove, text: tn(walls.length, "Replace a signal wall with an open edge?", "Replace {n} signal walls with an open edge?") + "\n\n"
      + (neighbour ? t("This edge of {room}, shared with {other}, is {len} long.", { room, other: neighbour, len })
        : t("This edge of {room} is {len} long.", { room, len })) + "\n"
      + lines.join("\n")
      + "\n\n" + tn(walls.length, "Signal changes: positioning and the coverage map stop counting that wall here, so where people and devices show near it can shift.",
        "Signal changes: positioning and the coverage map stop counting those walls here, so where people and devices show near it can shift.")
      + "\n" + t("Remove open edges won't bring a wall back; it would have to be drawn again.") };
  };
  const _openEdgeTap = (fx, fy) => _oneOpenEdgeWrite(async () => {
    const tf = _wallTx();
    if (!tf) { ctx.toast(t("Measure this map first (Measure tool) — walls are stored in metres."), true); return; }
    const [mx, my] = mapFracToMetres(tf, fx, fy);
    const hit = stretchAt(_openEdgeGeom(), ctx.state.model?.room_geometry_m, _wallFloor(), mx, my);
    const snap = hit && metresToMapFrac(tf, hit.x, hit.y);
    if (!hit || !snap || Math.hypot(snap[0] - fx, snap[1] - fy) > 0.03) {
      ctx.toast(t("Tap closer to a room's edge (a room needs Save Layout before its edges can be marked)."), true); return;
    }
    const [sp, sq] = hit.points;
    const gaps = openGaps(sp, sq, _openBarriersHere().map(x => x.points_m));
    if (!gaps.length) { ctx.toast(t("That edge of {room} is already open.", { room: hit.room })); return; }
    // Part of the stretch open already: the part not open that the tap is nearest.
    const off = ([u, v]) => { const L = Math.hypot(v[0] - u[0], v[1] - u[1]) || 1, t = Math.max(0, Math.min(1, ((hit.x - u[0]) * (v[0] - u[0]) + (hit.y - u[1]) * (v[1] - u[1])) / (L * L)));
      return Math.hypot(u[0] + (v[0] - u[0]) * t - hit.x, u[1] + (v[1] - u[1]) * t - hit.y); };
    const part = gaps.reduce((b, g) => (off(g) < off(b) ? g : b));
    let walls = wallsAlong(part[0], part[1], _barriersHere());
    // Cut from the wall as the server has it now: another tab may have moved its corners.
    if (walls.length) { await ctx.actions.modelRefresh(); walls = wallsAlong(part[0], part[1], _barriersHere()); }
    const open = _openEdgeRecord(hit.room, part);
    let r;
    if (walls.length) {
      const plan = _replaceWalls(walls, part, hit.room, hit.with);
      if (!confirm(plan.text)) { ctx.state.maps._selectedBarrierId = walls[0].bar.id; return; }
      r = await _openEdgesApply("replaced", [...plan.set, open], plan.remove);
    } else {
      r = await _openEdgesApply("tap", [open]);
    }
    if (!r) return;
    const made = (r.barriers || []).filter(b => b.material === "open");
    if (made.length) ctx.state.maps._selectedBarrierId = made[made.length - 1].id;
    ctx.toast(walls.length ? t("Open edge — {room}. Signal changes here: the wall's loss no longer counts.", { room: hit.room }) : t("Open edge — {room}", { room: hit.room }));
  });
  const _openAllEdges = (room) => _oneOpenEdgeWrite(async () => {
    const stretches = roomStretches(ctx.state.model?.room_geometry_m, _wallFloor(), room);
    if (!stretches) { ctx.toast(t("Save Layout first: that room has no saved outline yet."), true); return; }
    const todo = [];
    let had = 0, walled = 0;
    const opens = _openBarriersHere().map(x => x.points_m), bars = _barriersHere();
    for (const s of stretches) {
      const gaps = openGaps(s.points[0], s.points[1], opens);
      if (!gaps.length) had++;
      for (const g of gaps) { if (wallsAlong(g[0], g[1], bars).length) walled++; else todo.push(g); }
    }
    const left = walled ? tn(walled, "1 with a signal wall on it left as it is: tap it to replace the wall", "{n} with a signal wall on them left as they are: tap one to replace the wall") : "";
    const tail = (had ? " " + tn(had, "(1 already open)", "({n} already open)") : "") + (left ? "; " + left : "");
    if (!todo.length) {
      ctx.toast(t("{room}: no edges to mark", { room }) + tail, !!walled);
      return;
    }
    if (!confirm(tn(todo.length, "Mark 1 edge of {room} open?", "Mark {n} edges of {room} open?", { room }) + "\n\n" + t("The 3D house leaves its walls out there. Signal doesn't change: nothing counted a wall there.")
      + `${left ? `\n\n${left[0].toUpperCase()}${left.slice(1)}.` : ""}\n\n` + t("Remove open edges takes them back."))) return;
    const r = await _openEdgesApply("all", todo.map(g => _openEdgeRecord(room, g)));
    if (!r) return;
    ctx.toast(tn(todo.length, "{room}: 1 edge marked open", "{room}: {n} edges marked open", { room }) + tail, !!walled);
  });
  // The open edges the tool wrote along a room: named for it, or running along
  // its outline (a shared edge, tapped from the other side). Hand-drawn Open
  // walls aren't the tool's and stay.
  const _openEdgesOf = (room) => {
    const closed = closedOutline(((ctx.state.model?.room_geometry_m || {})[room] || {}).points_m);
    return _openBarriersHere().filter(x => x.name === `Open edge — ${room}`
      || (String(x.name || "").startsWith("Open edge — ") && runsAlongOutline(x.points_m, closed)));
  };
  const _removeOpenEdges = (room) => _oneOpenEdgeWrite(async () => {
    const mine = _openEdgesOf(room);
    if (!mine.length) { ctx.toast(t("{room} has no open edges to remove.", { room })); return; }
    if (!confirm(tn(mine.length, "Remove 1 open edge of {room}?", "Remove {n} open edges of {room}?", { room }) + "\n\n" + t("The 3D house draws its walls there again. Signal doesn't change: an open edge counts for nothing. A signal wall one replaced doesn't come back; it would have to be drawn again."))) return;
    const ids = mine.map(x => x.id);
    if (!(await _openEdgesApply("removed", [], ids))) return;
    if (ids.includes(ctx.state.maps._selectedBarrierId)) ctx.state.maps._selectedBarrierId = null;
    ctx.toast(tn(mine.length, "{room}: 1 open edge removed", "{room}: {n} open edges removed", { room }));
  });

  // ── Sub-zones (subzones.py): named areas inside a room, in metres ──────────
  // Only with settings.subzones_enabled (off: no button, nothing drawn). Drawn
  // here like a wall, through this map's metre transform, and kept in their
  // own store, never in the rooms'. Its own draft (_szDrawing), so the Rooms
  // and Walls tools never see a half-drawn sub-zone.
  const _szOn = () => ctx.state.settings?.subzones_enabled === true;
  const _szHere = () => (ctx.state.maps._subzones || []).filter(z => String(z.floor_id) === _wallFloor());
  const _szSet = (r) => { ctx.state.maps._subzones = (r && r.zones) || []; ctx.state.maps._radars = (r && r.radars) || []; renderAll(); renderTools(); };
  const _szLoad = async () => {
    try { _szSet(await ctx.actions.callWS({ type: "padspan_ha/subzones_list" })); }
    catch (e) { _szSet(null); }
  };
  const _szAdd = async (name, fracPts) => {
    const tf = _wallTx();
    if (!tf) { ctx.toast(t("Measure this map first (Measure tool) — sub-zones are stored in metres."), true); return; }
    const points_m = fracPts.map(p => mapFracToMetres(tf, clamp01(p[0]), clamp01(p[1])))
      .map(q => [Math.round(q[0] * 1000) / 1000, Math.round(q[1] * 1000) / 1000]);
    try {
      _szSet(await ctx.actions.callWS({ type: "padspan_ha/subzone_add",
        zone: { name, floor_id: _wallFloor(), type: "poly", points_m } }));
      ctx.toast(t("Sub-zone \"{name}\" added", { name }));
    } catch (e) { ctx.toast(t("Could not add sub-zone: {why}", { why: ctx.helpers.errorText(e) }), true); }
  };
  // A sub-zone's own presence sensor (subzones.py sensor_assist): picked here,
  // "" for none. Only presence and occupancy binary sensors are offered (an
  // mmWave zone, not a motion sensor that goes off while someone sits still).
  const _szSetSensor = async (id, sensor) => {
    try { _szSet(await ctx.actions.callWS({ type: "padspan_ha/subzone_update", zone_id: id, zone: { sensor } })); }
    catch (e) { ctx.toast(t("Could not save the sensor: {why}", { why: ctx.helpers.errorText(e) }), true); }
  };
  const _szPick = (keep) => Object.entries((ctx.hass && ctx.hass.states) || {})
    .filter(([eid, st]) => keep(eid, (st && st.attributes) || {}))
    // Never PadSpan's own (a sub-zone's occupied sensor would hold itself on).
    .filter(([eid]) => !(ctx.hass.entities && ctx.hass.entities[eid] && ctx.hass.entities[eid].platform === "padspan_ha"))
    .map(([eid, st]) => [eid, (st.attributes && st.attributes.friendly_name) || eid])
    .sort((a, b) => a[1].localeCompare(b[1]));
  const _szSensors = () => _szPick((eid, a) => eid.startsWith("binary_sensor.") && ["presence", "occupancy"].includes(a.device_class));
  // A pick list: "" first (none), then the choices; one stored but not offered now is kept, by its id.
  const _szSelect = (none, opts, value, title, onPick) => {
    const sel = document.createElement("select");
    sel.className = "select";
    sel.style.cssText = "width:100%;font-size:12px";
    sel.title = title;
    const all = [["", none], ...opts];
    if (value && !opts.some(([eid]) => eid === value)) all.push([value, value]);
    for (const [eid, label] of all) { const o = document.createElement("option"); o.value = eid; o.textContent = label; sel.appendChild(o); }
    sel.value = value || "";
    sel.addEventListener("change", () => onPick(sel.value));
    return sel;
  };
  // A radar that measures distance (subzones.py radar_overlay): a spot on this
  // floor (a click while placing), its presence and distance sensors, and the
  // way it faces (a click where it points) or all round. In the sub-zones'
  // store, drawn only in this tool. Its distance sensor is any sensor in
  // metres, cm, mm, inches or feet (subzones._UNIT_M).
  const _RD_UNITS = ["m", "cm", "mm", "in", "ft"];
  const _RD_WEATHER = /(^|[^a-z0-9])(snow|rain|precip)/i;
  const _RD_OWN = /ld24\d\d|(detection|moving|still|target)[ _]?(\d[ _])?distance/i;
  // A presence radar's distance: its own names, or "radar" with a distance (by class or name) and no weather word; never
  // a weather radar's.
  const _RD_IS_OWN = (text, cls) => !/buienradar|precip/i.test(text) && (_RD_OWN.test(text) || (/radar/i.test(text) && !_RD_WEATHER.test(text) && (cls === "distance" || /distance/i.test(text))));
  const _rdHere = () => (ctx.state.maps._radars || []).filter(r => String(r.floor_id) === _wallFloor());
  // A distance in a length unit, never rain or snow (precipitation, a snow depth, rainfall: a word that starts so, while
  // "training" or "drain" stay); a radar's own first (an ESPHome ld2410's moving, still or detection distance, an
  // LD2450's target 1/2/3 distance, anything named radar),
  // then any other device_class distance (a house can have dozens from Bermuda), the rest after.
  const _rdDistances = () => {
    const words = (eid, a) => `${eid} ${a.friendly_name || ""}`;
    const ok = (eid, a) => eid.startsWith("sensor.") && _RD_UNITS.includes(String(a.unit_of_measurement || "").toLowerCase())
      && (!a.device_class || a.device_class === "distance") && (!_RD_WEATHER.test(words(eid, a)) || _RD_IS_OWN(words(eid, a), a.device_class));
    const st = (eid) => ((ctx.hass && ctx.hass.states && ctx.hass.states[eid]) || {}).attributes || {};
    const rank = (eid) => _RD_IS_OWN(words(eid, st(eid)), st(eid).device_class) ? 0 : st(eid).device_class === "distance" ? 1 : 2;
    return _szPick(ok).sort((a, b) => rank(a[0]) - rank(b[0]));
  };
  const _rdCall = async (msg) => {
    try { _szSet(await ctx.actions.callWS(msg)); }
    catch (e) { ctx.toast(t("Could not save the radar: {why}", { why: ctx.helpers.errorText(e) }), true); }
  };
  const _rdSave = (id, radar) => _rdCall({ type: "padspan_ha/radar_update", radar_id: id, radar });
  // Where its presence or distance sensor already stands on the Atlas (light_positions_m), on this floor.
  const _rdAtlasSpot = (r) => {
    const pos = (ctx.state.model && ctx.state.model.light_positions_m) || {};
    for (const eid of [r.presence, r.distance]) {
      const p = eid && pos[eid];
      if (p && String(p.floor_id) === String(r.floor_id) && Number.isFinite(Number(p.x_m)) && Number.isFinite(Number(p.y_m))
          && Math.hypot(Number(p.x_m) - Number(r.x_m), Number(p.y_m) - Number(r.y_m)) > 0.05) return { eid, x_m: Number(p.x_m), y_m: Number(p.y_m) };
    }
    return null;
  };
  const _rdClick = (fx, fy) => {
    const what = radarClick(ctx.state.maps, _rdHere());
    if (!what.aim && !what.add) return;
    const tf = _wallTx();
    if (!tf) { ctx.toast(t("Measure this map first (Measure tool) — sub-zones are stored in metres."), true); return; }
    const q = mapFracToMetres(tf, clamp01(fx), clamp01(fy));
    const x_m = Math.round(q[0] * 1000) / 1000, y_m = Math.round(q[1] * 1000) / 1000;
    const aim = what.aim;
    if (aim) {
      const deg = Math.atan2(y_m - Number(aim.y_m), x_m - Number(aim.x_m)) * 180 / Math.PI;
      _rdSave(aim.id, { facing_deg: Math.round(((deg % 360) + 360) % 360 * 10) / 10 });
    } else {
      _rdCall({ type: "padspan_ha/radar_add", radar: { floor_id: _wallFloor(), x_m, y_m } });
    }
  };
  const _szRemove = async (id) => {
    try { _szSet(await ctx.actions.callWS({ type: "padspan_ha/subzone_remove", zone_id: id })); }
    catch (e) { ctx.toast(t("Could not remove sub-zone: {why}", { why: ctx.helpers.errorText(e) }), true); }
  };

  // ── Door/window barrier project, step 3: mark a door/window on a wall ──────
  // Authoring a door means carving a short section out of an EXISTING wall's
  // own polyline (docs/IDEA_DOOR_WINDOW_BARRIERS.md) — the two clicks this
  // collects (see the stage click handler below) snap onto that wall via
  // nearestPointOnPolyline and get cut with splitPolylineAtTwoPositions
  // (stack_transform.js); this function turns the resulting pieces into real
  // barrier entries. Whichever real remaining piece exists first (before,
  // then after) keeps the ORIGINAL barrier's own id — anything already
  // pointing at this wall (a room boundary edge, say) should keep resolving
  // to something real rather than have its id vanish out from under it. The
  // door itself only inherits that id when nothing survives (the section
  // spans the whole original wall) — otherwise it is a genuinely new barrier.
  const _commitDoorMark = async (barId, entityId, material) => {
    const pts2 = ctx.state.maps._doorMarkPts;
    if (!pts2 || pts2.length !== 2) return;
    const bar = _fabricWallsHere().find(b => b.id === barId);
    if (!bar) { ctx.toast(t("That wall no longer exists."), true); return; }
    const split = splitPolylineAtTwoPositions(bar.points, pts2[0], pts2[1]);
    if (!split.middle) { ctx.toast(t("Pick two different points on the wall."), true); return; }
    const tf = _wallTx();
    if (!tf) return;
    const toMetres = (fracPts) => fracPts.map(p => mapFracToMetres(tf, clamp01(p[0]), clamp01(p[1])))
      .map(q => [Math.round(q[0] * 1000) / 1000, Math.round(q[1] * 1000) / 1000]);
    const fid = _wallFloor();
    // A custom door in a custom wall keeps the wall's own number.
    const atten = (material === "custom" && bar.material === "custom")
      ? (bar.attenuation_dbm ?? 6) : (_MAT_ATTEN[material] ?? bar.attenuation_dbm ?? 6);
    const setBarrier = (barrier) => ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set", barrier });
    try {
      let doorId = null;
      if (split.before) {
        await setBarrier({ id: barId, name: bar.name, material: bar.material, rail: bar.rail,
          attenuation_dbm: bar.attenuation_dbm, floor_id: fid, points_m: toMetres(split.before) });
        const r = await setBarrier({ name: `Door — ${bar.name || "Wall"}`, material, attenuation_dbm: atten,
          floor_id: fid, points_m: toMetres(split.middle), linked_entity_id: entityId });
        doorId = r && r.barrier ? r.barrier.id : null;
        if (split.after) {
          await setBarrier({ name: `${bar.name || "Wall"} (2)`, material: bar.material, rail: bar.rail,
            attenuation_dbm: bar.attenuation_dbm, floor_id: fid, points_m: toMetres(split.after) });
        }
      } else if (split.after) {
        await setBarrier({ id: barId, name: bar.name, material: bar.material, rail: bar.rail,
          attenuation_dbm: bar.attenuation_dbm, floor_id: fid, points_m: toMetres(split.after) });
        const r = await setBarrier({ name: `Door — ${bar.name || "Wall"}`, material, attenuation_dbm: atten,
          floor_id: fid, points_m: toMetres(split.middle), linked_entity_id: entityId });
        doorId = r && r.barrier ? r.barrier.id : null;
      } else {
        await setBarrier({ id: barId, name: `Door — ${bar.name || "Wall"}`, material, attenuation_dbm: atten,
          floor_id: fid, points_m: toMetres(split.middle), linked_entity_id: entityId });
        doorId = barId;
      }
      await ctx.actions.modelRefresh();
      ctx.state.maps._doorMarkBarrierId = null;
      ctx.state.maps._doorMarkPts = null;
      if (doorId) ctx.state.maps._selectedBarrierId = doorId;
      ctx.toast(t("Door/window marked on \"{wall}\".", { wall: bar.name || t("wall") }));
    } catch (e) {
      ctx.toast(t("Could not mark the door: {why}", { why: ctx.helpers.errorText(e) }), true);
    }
    renderAll(); renderTools();
  };
  const _cancelDoorMark = () => {
    ctx.state.maps._doorMarkBarrierId = null;
    ctx.state.maps._doorMarkPts = null;
    renderAll(); renderTools();
  };

  // --- Right panel (tools) ---
  const right = el("div",{class:"card", style:"margin-top:10px"},[]);
  const _modeHelp = {"receivers":t("Double-click map to place receiver; drag to reposition"),"rooms":t("Click map to add points; double-click to finish"),"barriers":t("Click to draw wall segments; double-click to finish"),"measure":t("Click two points you know the real distance between"),"subzones":t("Click points around the bed, couch or desk; double-click to finish")};
  // The line beside the tools: in Sub-zones, while a radar is being placed or aimed, what the next click does.
  const _modeHint = () => ctx.state.maps._mode === "subzones" && ctx.state.maps._rdAim ? t("Click the map where the radar points")
    : ctx.state.maps._mode === "subzones" && ctx.state.maps._rdPlacing ? t("Click the map where the radar is")
    : (_modeHelp[ctx.state.maps._mode] || "");
  // Built each time renderTools draws, so the lit tool and the hint follow the
  // tool in use. A tool's own tint goes while it is lit: as an inline style it
  // would hide .primary.
  const modeRow = () => el("div",{style:"display:flex;gap:8px;flex-wrap:wrap;align-items:center"},[
    // In build order (review 2026-11-13): measure the plan, draw its rooms, place its receivers, then signal walls.
    _toolOk("measure") ? el("button",{class:"btn inline"+(ctx.state.maps._mode==="measure"?" primary":""), "data-edit-tool":"measure", style:ctx.state.maps._mode==="measure"?"":"background:#0a1a2a;border-color:#1e4976;color:#7dd3fc", onclick:()=>{ ctx.state.maps._mode="measure"; ctx.state.maps._selectedRxId=null; ctx.state.maps._drawing=null; ctx.state.maps._measurePts=[]; renderAll(); renderTools(); }}, t("\ud83d\udccf Measure")) : null,
    _toolOk("rooms") ? el("button",{class:"btn inline"+(ctx.state.maps._mode==="rooms"?" primary":""), "data-edit-tool":"rooms", onclick:()=>{ ctx.state.maps._mode="rooms"; ctx.state.maps._selectedRxId=null; renderAll(); renderTools(); }}, t("Rooms")) : null,
    _toolOk("receivers") ? el("button",{class:"btn inline"+(ctx.state.maps._mode==="receivers"?" primary":""), "data-edit-tool":"receivers", onclick:()=>{ ctx.state.maps._mode="receivers"; ctx.state.maps._drawing=null; renderAll(); renderTools(); }}, t("Receivers")) : null,
    _toolOk("barriers") ? el("button",{class:"btn inline"+(ctx.state.maps._mode==="barriers"?" primary":""), "data-edit-tool":"barriers", style:ctx.state.maps._mode==="barriers"?"":"background:#1a0a0a;border-color:#7f1d1d;color:#fca5a5", onclick:()=>{ ctx.state.maps._mode="barriers"; ctx.state.maps._selectedRxId=null; ctx.state.maps._drawing=null; ctx.state.maps._openEdgeTap=false; renderAll(); renderTools(); }}, t("Signal walls")) : null,
    ...(_szOn() ? [el("button",{class:"btn inline"+(ctx.state.maps._mode==="subzones"?" primary":""), "data-edit-tool":"subzones", onclick:()=>{ ctx.state.maps._mode="subzones"; ctx.state.maps._selectedRxId=null; ctx.state.maps._drawing=null; ctx.state.maps._szDrawing=null; ctx.state.maps._rdPlacing=false; ctx.state.maps._rdAim=null; _szLoad(); }}, t("Sub-zones"))] : []).filter(() => _toolOk("subzones")),
    el("span",{class:"muted", style:"font-size:12px"}, _modeHint()),
    helpBtn("maps_edit"),
  ]);

  // Detect unsaved changes by comparing draft to saved
  const _hasDraftChanges = () => {
    const sRx = JSON.stringify((map.receivers||[]).map(r=>[r.x,r.y,r.source,r.room]));
    const dRx = JSON.stringify((ctx.state.maps._draftReceivers||[]).map(r=>[r.x,r.y,r.source,r.room]));
    if (sRx !== dRx) return true;
    if (JSON.stringify(map.room_bounds||{}) !== JSON.stringify(ctx.state.maps._draftRoomBounds||{})) return true;
    return false;
  };
  const _dirty = _hasDraftChanges();

  const _saveBtn = el("button",{class:"btn inline" + (_dirty ? " save-pulse" : ""), onclick:async (e)=>{
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = t("Saving\u2026"); btn.classList.remove("save-pulse");
      try{
        // Verify save: the maps are fetched again, and room_bounds checked as persisted
        const _saved = await _saveLayout(ctx, map);
        const _rbCount = _saved ? Object.keys(_saved.room_bounds||{}).length : 0;
        const _draftCount = Object.keys(ctx.state.maps._draftRoomBounds||{}).length;
        console.log("[PadSpan] Save verify: draft rooms=%d, persisted rooms=%d, map_id=%s", _draftCount, _rbCount, map.id);
        if(_draftCount > 0 && _rbCount === 0){
          console.error("[PadSpan] room_bounds LOST after save! Draft:", JSON.stringify(ctx.state.maps._draftRoomBounds));
          ctx.toast(t("Warning: rooms may not have saved — check logs"), true);
        } else {
          ctx.toast(t("Layout saved \u2714"));
        }
        if(_saved) _paintNext(_saved);
      }catch(err){ ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(err) }), true); }
      btn.disabled = false; btn.textContent = t("\ud83d\udcbe Save Layout"); btn.classList.remove("save-pulse");
  }});
  _saveBtn.textContent = _dirty ? t("\ud83d\udcbe Save Layout") : t("Save Layout");

  const saveRow = el("div",{style:"display:flex;gap:10px;flex-wrap:wrap;margin-top:10px"},[
    _saveBtn,
    el("button",{class:"btn inline", onclick:()=>{
      // reset drafts from last saved map
      ctx.state.maps._draftReceivers = (map.receivers||[]).map(r=>({id:r.id||"", label:r.label||"", x:Number(r.x||0), y:Number(r.y||0), room:r.room||"", source:r.source||""}));
      ctx.state.maps._draftRoomBounds = JSON.parse(JSON.stringify(map.room_bounds||{}));
      ctx.state.maps._drawing = null;
      ctx.state.maps._selectedRxId = null;
      ctx.state.maps._selectedRoom = "";
      renderAll(); renderTools();
    }}, t("Revert")),
  ]);

  const info = el("div",{class:"muted", style:"margin-top:10px;font-size:12px"},
    t("Coordinates are stored normalized (0–1), so they stay correct if you re-upload a resized map with the same aspect ratio.")
  );

  const list = el("div",{class:"mono", style:"margin-top:10px;white-space:pre-wrap"});

  const refreshList = ()=>{
    list.textContent = _layoutText(ctx.state.maps._draftReceivers, ctx.state.maps._draftRoomBounds);
  };

  // A name on the stage: over the SVG, not in it (_stageLabelStyle).
  const _stageLabel = (x, y, text, color)=>{
    overlay.appendChild(el("div",{class:"maplabel", style:_stageLabelStyle(x, y, color)}, text));
  };

  // --- Rendering helpers ---
  const renderAll = ()=>{
    // SVG rooms
    while(svg.firstChild) svg.removeChild(svg.firstChild);
    overlay.querySelectorAll(".maplabel").forEach(n=>n.remove());

    // Draw saved polys first, then fallback circles (if receiver assigned but no poly yet)
    const rb = ctx.state.maps._draftRoomBounds || {};
    const roomToRx = _roomToReceivers(ctx.state.maps._draftReceivers);

    // Polygons
    for(const [room, b] of Object.entries(rb)){
      if(!b || b.type!=="poly" || !Array.isArray(b.points)) continue;
      const poly = document.createElementNS("http://www.w3.org/2000/svg","polygon");
      poly.setAttribute("points", b.points.map(p=>`${clamp01(p[0])},${clamp01(p[1])}`).join(" "));
      const c = roomColor(room);
      poly.setAttribute("fill", c);
      poly.setAttribute("fill-opacity","0.12");
      poly.setAttribute("stroke", c);
      poly.setAttribute("stroke-width","0.004");
      svg.appendChild(poly);

      const centroid = _centroid(b.points);
      _stageLabel(centroid[0], centroid[1], room, c);
    }

    // A plan the starter house made (rough_plan.js): the house's rooms on its floor, dashed, where nothing is traced
    // here for them yet, so a box can be drawn over (and receivers placed in it). Drawn only; never saved from here.
    if(ROUGH && ROUGH.isStarter(map)){
      const tf = ((ctx.state.model && ctx.state.model.map_transforms) || {})[map.id];
      const fid = String(map.floor_id || "main");
      for(const [room, g] of Object.entries((ctx.state.model && ctx.state.model.room_geometry_m) || {})){
        if(!tf || rb[room] || !g || g.type !== "poly" || String(g.floor_id || "main") !== fid || !Array.isArray(g.points_m)) continue;
        const pts = g.points_m.map(p => metresToMapFrac(tf, Number(p[0]), Number(p[1]))).filter(Boolean);
        if(pts.length < 3) continue;
        const c = roomColor(room);
        const poly = document.createElementNS("http://www.w3.org/2000/svg","polygon");
        poly.setAttribute("points", pts.map(p=>`${clamp01(p[0])},${clamp01(p[1])}`).join(" "));
        poly.setAttribute("fill", c); poly.setAttribute("fill-opacity","0.06");
        poly.setAttribute("stroke", c); poly.setAttribute("stroke-width","0.003"); poly.setAttribute("stroke-dasharray","0.01 0.008");
        poly.setAttribute("data-starter-box", room);
        svg.appendChild(poly);
        const cen = _centroid(pts);
        _stageLabel(cen[0], cen[1], room, c);
      }
    }

    // Fallback circles
    for(const [room, rxs] of Object.entries(roomToRx)){
      if(rb[room] && rb[room].type==="poly") continue;
      const c = roomColor(room);
      const circ = _autoRoomCircle(rxs);
      if(!circ) continue;
      const cc = document.createElementNS("http://www.w3.org/2000/svg","circle");
      cc.setAttribute("cx", circ.cx);
      cc.setAttribute("cy", circ.cy);
      cc.setAttribute("r", circ.r);
      cc.setAttribute("fill","none");
      cc.setAttribute("stroke", c);
      cc.setAttribute("stroke-width","0.004");
      cc.setAttribute("stroke-dasharray","0.02 0.02");
      svg.appendChild(cc);
    }

    // Walls — the fabric's, projected onto this photo; dashed by material
    const barriers = _fabricWallsHere();
    const _matColors = _MAT_COLORS;
    const _oeLabelled = new Set();
    for(let bi = 0; bi < barriers.length; bi++){
      const bar = barriers[bi];
      if(!bar.points || bar.points.length < 2) continue;
      const bc = _matColors[bar.material] || "#ef4444";
      const bLine = document.createElementNS("http://www.w3.org/2000/svg","polyline");
      bLine.setAttribute("points", bar.points.map(p=>`${clamp01(p[0])},${clamp01(p[1])}`).join(" "));
      bLine.setAttribute("fill","none");
      bLine.setAttribute("stroke", bc);
      const _isOpen = bar.material === "open";
      bLine.setAttribute("stroke-width", ctx.state.maps._selectedBarrierId === bar.id ? "0.010" : (_isOpen ? "0.003" : "0.006"));
      bLine.setAttribute("stroke-dasharray", _isOpen ? "0.004 0.008" : "0.006 0.018");
      bLine.setAttribute("stroke-linecap","round");
      if (_isOpen) bLine.setAttribute("opacity", "0.6");
      if(ctx.state.maps._mode === "barriers"){
        bLine.style.cursor = "pointer";
        bLine.addEventListener("click", (ev)=>{ ev.stopPropagation(); ctx.state.maps._selectedBarrierId = bar.id; renderAll(); renderTools(); });
      }
      svg.appendChild(bLine);
      // Label at midpoint, in the tool that works on walls: on a phone these
      // names would otherwise hide a third of the plan in every other tool. A
      // room's open edges share one, unless one is selected.
      const _oeName = bar.material === "open" && String(bar.name).startsWith("Open edge — ") ? bar.name : null;
      if(ctx.state.maps._mode === "barriers" && bar.points.length >= 2 && !(_oeName && _oeLabelled.has(_oeName) && ctx.state.maps._selectedBarrierId !== bar.id)){
        if(_oeName) _oeLabelled.add(_oeName);
        const loI = Math.floor((bar.points.length - 1) / 2);
        const hiI = Math.ceil((bar.points.length - 1) / 2);
        const midX = (bar.points[loI][0] + bar.points[hiI][0]) / 2;
        const midY = (bar.points[loI][1] + bar.points[hiI][1]) / 2;
        _stageLabel(clamp01(midX), clamp01(midY - 0.02), bar.material === "open" ? t("Open (Loft)") : _matLower(bar.material||"metal") + " (" + (bar.attenuation_dbm||12) + "dB)", bc);
      }
    }

    // Door/window marking: the two points picked so far, snapped onto the
    // wall being marked. Purple, same colour the Lights map's own barrier
    // endpoint dots will use once a door is live (docs/
    // IDEA_DOOR_WINDOW_BARRIERS.md's step 5) — one visual language for
    // "here is where a door is" end to end.
    if(ctx.state.maps._doorMarkBarrierId && ctx.state.maps._doorMarkPts){
      for(const p of ctx.state.maps._doorMarkPts){
        const dot = document.createElementNS("http://www.w3.org/2000/svg","circle");
        dot.setAttribute("cx", clamp01(p.x)); dot.setAttribute("cy", clamp01(p.y));
        dot.setAttribute("r", "0.008"); dot.setAttribute("fill", "#a855f7");
        dot.setAttribute("stroke", "white"); dot.setAttribute("stroke-width", "0.0015");
        dot.style.pointerEvents = "none";
        svg.appendChild(dot);
      }
    }

    // Recommendation polygon overlay
    const recoPoly = ctx.state.maps._recommendPoly;
    if(recoPoly && Array.isArray(recoPoly.polygon) && recoPoly.polygon.length >= 3){
      const rpoly = document.createElementNS("http://www.w3.org/2000/svg","polygon");
      rpoly.setAttribute("points", recoPoly.polygon.map(p=>`${clamp01(p[0])},${clamp01(p[1])}`).join(" "));
      rpoly.setAttribute("fill","rgba(251,191,36,0.18)");
      rpoly.setAttribute("stroke","#fbbf24");
      rpoly.setAttribute("stroke-width","0.005");
      rpoly.setAttribute("stroke-dasharray","0.018 0.010");
      svg.appendChild(rpoly);
      const rcx = recoPoly.polygon.reduce((s,p)=>s+p[0],0)/recoPoly.polygon.length;
      const rcy = recoPoly.polygon.reduce((s,p)=>s+p[1],0)/recoPoly.polygon.length;
      _stageLabel(clamp01(rcx), clamp01(rcy), t("Recommended zone"), "#fbbf24");
    }

    // Draft drawing polyline
    if(ctx.state.maps._drawing && Array.isArray(ctx.state.maps._drawing.points) && ctx.state.maps._drawing.points.length){
      const pts = ctx.state.maps._drawing.points;
      const ln = document.createElementNS("http://www.w3.org/2000/svg","polyline");
      ln.setAttribute("points", pts.map(p=>`${clamp01(p[0])},${clamp01(p[1])}`).join(" "));
      const _isBarrierDraw = ctx.state.maps._mode === "barriers";
      const c = _isBarrierDraw ? (_matColors[ctx.state.maps._barrierMaterial]||"#ef4444") : roomColor(ctx.state.maps._drawing.room || "Room");
      ln.setAttribute("fill","none");
      ln.setAttribute("stroke", c);
      ln.setAttribute("stroke-width", _isBarrierDraw ? "0.008" : "0.006");
      if(_isBarrierDraw) ln.setAttribute("stroke-dasharray","0.006 0.018");
      svg.appendChild(ln);
    }

    // Sub-zones on this floor, and the one being drawn (only in their tool)
    if(ctx.state.maps._mode==="subzones" && _szOn()){
      const tf = _wallTx();
      for(const z of (tf ? _szHere() : [])){
        const ring = z.type === "circle"
          ? Array.from({length: 32}, (_, i) => [Number(z.cx_m) + Number(z.r_m) * Math.cos(i * Math.PI / 16), Number(z.cy_m) + Number(z.r_m) * Math.sin(i * Math.PI / 16)])
          : (z.points_m || []);
        const pts = ring.map(p => metresToMapFrac(tf, Number(p[0]), Number(p[1]))).filter(Boolean);
        if(pts.length < 3) continue;
        const pg = document.createElementNS("http://www.w3.org/2000/svg","polygon");
        pg.setAttribute("points", pts.map(p=>`${p[0]},${p[1]}`).join(" "));
        pg.setAttribute("fill", (z.people || []).length ? "rgba(94,234,212,0.28)" : "rgba(94,234,212,0.10)");
        pg.setAttribute("stroke","#5eead4");
        pg.setAttribute("stroke-width","0.004");
        pg.setAttribute("stroke-dasharray","0.010 0.006");
        pg.style.pointerEvents = "none";
        svg.appendChild(pg);
        _stageLabel(clamp01(pts.reduce((a,p)=>a+p[0],0)/pts.length), clamp01(pts.reduce((a,p)=>a+p[1],0)/pts.length), z.name, "#5eead4");
      }
      // Radars: a dot, and the arc it sees (60° either side of its facing) or a ring all round, 1 m out.
      for(const r of (tf ? _rdHere() : [])){
        const cx = Number(r.x_m), cy = Number(r.y_m), f = r.facing_deg == null ? null : Number(r.facing_deg) * Math.PI / 180;
        const ring = f == null ? Array.from({length: 32}, (_, i) => [cx + Math.cos(i * Math.PI / 16), cy + Math.sin(i * Math.PI / 16)])
          : [[cx, cy], ...Array.from({length: 13}, (_, i) => [cx + Math.cos(f - Math.PI / 3 + i * Math.PI / 18), cy + Math.sin(f - Math.PI / 3 + i * Math.PI / 18)])];
        const pts = ring.map(p => metresToMapFrac(tf, p[0], p[1])).filter(Boolean), at = metresToMapFrac(tf, cx, cy);
        if(!at || pts.length < 3) continue;
        const pg = document.createElementNS("http://www.w3.org/2000/svg","polygon");
        pg.setAttribute("points", pts.map(p=>`${p[0]},${p[1]}`).join(" "));
        pg.setAttribute("fill", r.status === "placed" ? "rgba(251,191,36,0.22)" : "rgba(251,191,36,0.08)");
        pg.setAttribute("stroke","#fbbf24");
        pg.setAttribute("stroke-width","0.003");
        pg.setAttribute("stroke-dasharray","0.006 0.006");
        pg.style.pointerEvents = "none";
        svg.appendChild(pg);
        const dot = document.createElementNS("http://www.w3.org/2000/svg","circle");
        dot.setAttribute("cx", at[0]); dot.setAttribute("cy", at[1]); dot.setAttribute("r", "0.006");
        dot.setAttribute("fill", "#fbbf24");
        dot.style.pointerEvents = "none";
        svg.appendChild(dot);
        _stageLabel(clamp01(at[0]), clamp01(at[1] + 0.035), t("Radar"), "#fbbf24");      // below its dot, not on it
      }
      const dpts = ctx.state.maps._szDrawing || [];
      if(dpts.length){
        const ln = document.createElementNS("http://www.w3.org/2000/svg","polyline");
        ln.setAttribute("points", dpts.map(p=>`${clamp01(p[0])},${clamp01(p[1])}`).join(" "));
        ln.setAttribute("fill","none");
        ln.setAttribute("stroke","#5eead4");
        ln.setAttribute("stroke-width","0.005");
        ln.style.pointerEvents = "none";
        svg.appendChild(ln);
      }
    }

    // Markers
    overlay.querySelectorAll(".marker").forEach(n=>n.remove());
    const _sid = ctx.helpers.radioShortId || (src => (src||"").slice(0,3).toUpperCase());
    for(const r of ctx.state.maps._draftReceivers){
      const mk = document.createElement("div");
      mk.className = "marker" + (ctx.state.maps._selectedRxId===r.id ? " selected" : "");
      mk.style.left = `${Math.round((r.x||0)*10000)/100}%`;
      mk.style.top  = `${Math.round((r.y||0)*10000)/100}%`;
      const sid = r.source ? _sid(r.source) : "";
      mk.title = (r.label || r.id || t("receiver")) + (sid ? ` [${sid}]` : "") + (r.room ? ` • ${r.room}` : "");
      mk.textContent = sid || (r.label || r.id || "R").slice(0,2).toUpperCase();
      // Desktop selection: click a marker to load its label + room editor.
      // Mobile selection: the same edit panel via _makeDraggable's onTap —
      // touch browsers suppress click after a preventDefault'd touchstart,
      // so without onTap a tap only starts a drag and never opens the editor.
      const _selectRx = ()=>{
        if(ctx.state.maps._mode==="measure") return; // let tap pass through to stage
        if(ctx.state.maps._mode!=="receivers") return;
        ctx.state.maps._selectedRxId = r.id;
        renderAll(); renderTools();
      };
      mk.addEventListener("click", (ev)=>{
        if(ctx.state.maps._mode==="measure") return; // let click pass through to stage
        ev.stopPropagation();
        _selectRx();
      });
      _makeDraggable(mk, r, overlay, ()=>{ renderAll(); refreshList(); }, ()=>ctx.state.maps._mode==="receivers", (v)=>{ if(ctx.state.maps) ctx.state.maps._editDragging=v; }, _selectRx);
      overlay.appendChild(mk);
    }

    // Measure mode: draw saved measurement lines + current points
    if (ctx.state.maps._mode === "measure") {
      // Previously saved measurements (dimmed)
      const savedMeas = ctx.state.maps._measurements || [];
      const measColors = ["#f59e0b", "#e879f9"];
      for (let mi = 0; mi < savedMeas.length; mi++) {
        const sm = savedMeas[mi]; const col = measColors[mi % measColors.length];
        const sLine = document.createElementNS("http://www.w3.org/2000/svg", "line");
        sLine.setAttribute("x1", sm.p1[0]); sLine.setAttribute("y1", sm.p1[1]);
        sLine.setAttribute("x2", sm.p2[0]); sLine.setAttribute("y2", sm.p2[1]);
        sLine.setAttribute("stroke", col); sLine.setAttribute("stroke-width", "0.003");
        sLine.setAttribute("stroke-dasharray", "0.008 0.004"); sLine.setAttribute("opacity", "0.6");
        sLine.style.pointerEvents = "none";
        svg.appendChild(sLine);
        for (const pt of [sm.p1, sm.p2]) {
          const d = document.createElementNS("http://www.w3.org/2000/svg", "circle");
          d.setAttribute("cx", pt[0]); d.setAttribute("cy", pt[1]);
          d.setAttribute("r", "0.006"); d.setAttribute("fill", col); d.setAttribute("opacity", "0.6");
          d.style.pointerEvents = "none";
          svg.appendChild(d);
        }
        // Label
        const mx = (sm.p1[0] + sm.p2[0]) / 2, my = (sm.p1[1] + sm.p2[1]) / 2;
        _stageLabel(clamp01(mx), clamp01(my - 0.015), `${PM.feetOn(ctx) ? PM.feetText(sm.distance_m) : `${sm.distance_m}m`} @ ${sm.angle_deg}\u00b0`, col);
      }
      // Current points being placed (pointer-events:none so clicks pass through)
      const mPts = ctx.state.maps._measurePts || [];
      for (const pt of mPts) {
        const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        dot.setAttribute("cx", pt[0]); dot.setAttribute("cy", pt[1]);
        dot.setAttribute("r", "0.008"); dot.setAttribute("fill", "#60a5fa");
        dot.setAttribute("stroke", "white"); dot.setAttribute("stroke-width", "0.002");
        dot.style.pointerEvents = "none";
        svg.appendChild(dot);
      }
      if (mPts.length === 2) {
        const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
        line.setAttribute("x1", mPts[0][0]); line.setAttribute("y1", mPts[0][1]);
        line.setAttribute("x2", mPts[1][0]); line.setAttribute("y2", mPts[1][1]);
        line.setAttribute("stroke", "#60a5fa"); line.setAttribute("stroke-width", "0.003");
        line.setAttribute("stroke-dasharray", "0.01 0.005");
        line.style.pointerEvents = "none";
        svg.appendChild(line);
      }
    }
  };

  const renderTools = ()=>{
    // Setup's bar names the step of the tool now chosen (item 9): drawn again in place, Mapping left as it is.
    if (ctx.actions.setupBar) ctx.actions.setupBar();
    // A tool button pressed from the keyboard keeps the focus over the redraw.
    const _toolFocused = right.querySelector("[data-edit-tool]:focus")?.getAttribute("data-edit-tool");
    right.innerHTML = "";
    right.appendChild(modeRow());
    if(_toolFocused) right.querySelector(`[data-edit-tool="${_toolFocused}"]`)?.focus({preventScroll:true});
    stage.title = _modeHint();

    // ── Suggest Placement button ──────────────────────────────────────────────
    if(!_focused && ctx.state.maps._mode!=="measure"){
      const polyRooms = Object.values(ctx.state.maps._draftRoomBounds||{})
        .filter(b=>b?.type==="poly" && Array.isArray(b.points) && b.points.length>=3);
      const hasData = polyRooms.length >= 1;
      const isActive = !!(ctx.state.maps._recommendPoly);
      const recoBtn = document.createElement("button");
      recoBtn.className = "btn inline" + (isActive ? " primary" : "");
      recoBtn.style.marginTop = "8px";
      recoBtn.disabled = !hasData;
      if(!hasData) recoBtn.style.opacity = "0.4";
      recoBtn.title = hasData
        ? t("Analyse coverage gaps and highlight the best area to place a new receiver")
        : t("Draw room boundaries first to enable coverage gap analysis");
      recoBtn.textContent = isActive ? t("Clear Suggestion") : t("Suggest Placement");
      recoBtn.addEventListener("click", ()=>{
        if(isActive){
          ctx.state.maps._recommendPoly = null;
          renderAll(); renderTools();
          return;
        }
        const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
        const result = _recommendPlacement(ctx.state.maps._draftReceivers, ctx.state.maps._draftRoomBounds, snap);
        if(!result){
          ctx.toast(t("All areas appear well-covered — no obvious placement gaps found."), false);
          return;
        }
        ctx.state.maps._recommendPoly = result;
        renderAll(); renderTools();
        const rNames = result.rooms.slice(0,3).join(", ");
        ctx.toast(t("Coverage gap found near: {rooms}", { rooms: rNames + (result.rooms.length>3 ? " " + t("+more") : "") }), false);
      });
      right.appendChild(recoBtn);
    }

    if(ctx.state.maps._mode==="receivers"){
      // "Put my receivers in their rooms": Setup's one block and command, here where receivers are placed.
      const _rb = !_focused && SETUP && SETUP.receiversBlock ? SETUP.receiversBlock(ctx) : null;
      if(_rb) right.appendChild(_rb);
      right.appendChild(el("div",{class:"muted", style:"margin-top:10px;font-size:12px"}, t("Receiver tools")));
      right.appendChild(el("div",{style:"display:flex;gap:10px;flex-wrap:wrap;margin-top:8px"},[
        el("button",{class:"btn inline", onclick:()=>{
          const id = `rx_${Date.now().toString(16)}`;
          ctx.state.maps._draftReceivers.push({id, label:`Receiver ${ctx.state.maps._draftReceivers.length+1}`, x:0.5, y:0.5, room:""});
          ctx.state.maps._selectedRxId = id;
          renderAll(); refreshList(); renderTools();
        }}, t("Add Receiver")),
        el("button",{class:"btn inline", onclick:()=>{
          if(!ctx.state.maps._draftReceivers.length) return;
          const last = ctx.state.maps._draftReceivers.pop();
          if(last && ctx.state.maps._selectedRxId===last.id) ctx.state.maps._selectedRxId=null;
          renderAll(); refreshList(); renderTools();
        }}, t("Undo")),
      ]));

      const sel = ctx.state.maps._draftReceivers.find(x=>x.id===ctx.state.maps._selectedRxId) || null;
      if(sel){
        const lbl = el("input",{type:"text", value: sel.label||"", placeholder:t("Receiver label")});
        lbl.setAttribute("aria-label", t("Receiver label"));
        lbl.addEventListener("input", ()=>{ sel.label = lbl.value; renderAll(); refreshList(); });

        // Same room choices as Add receiver: eligibleRooms (HA areas for this
        // floor + tag-map + snapshot rooms), prefilled from the selected
        // receiver's current draft room. Change flows to Save Layout via the
        // existing draft → mapsUpdateQuiet payload (full receivers list).
        const roomLbl = el("label",{class:"muted", style:"font-size:12px;margin-top:6px", for:"_rx_room_sel"}, t("Room"));
        const roomSel = document.createElement("select");
        roomSel.className = "select";
        roomSel.id = "_rx_room_sel";
        const opt0 = document.createElement("option"); opt0.value=""; opt0.textContent=t("(no room)"); roomSel.appendChild(opt0);
        for(const r of eligibleRooms){
          const o = document.createElement("option");
          o.value = r; o.textContent = r;
          roomSel.appendChild(o);
        }
        roomSel.value = sel.room || "";
        roomSel.addEventListener("change", ()=>{
          sel.room = roomSel.value || "";
          renderAll(); refreshList();
        });

        right.appendChild(el("div",{style:"margin-top:10px"},[
          el("div",{class:"muted", style:"font-size:12px"},t("Selected receiver")),
          el("div",{style:"display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:6px"},[
            el("div",{class:"pill"}, sel.id),
            el("div",{class:"muted", style:"font-size:12px"}, `x=${(sel.x||0).toFixed(3)} y=${(sel.y||0).toFixed(3)}`),
          ]),
          lbl,
          roomLbl,
          roomSel,
          _rxHeightRow(ctx, sel, renderTools),
          el("button",{class:"btn inline", style:"margin-top:8px", onclick:()=>{
            ctx.state.maps._draftReceivers = ctx.state.maps._draftReceivers.filter(x=>x.id!==sel.id);
            ctx.state.maps._selectedRxId = null;
            renderAll(); refreshList(); renderTools();
          }}, t("Delete receiver")),
        ]));
      } else {
        right.appendChild(el("div",{class:"muted", style:"margin-top:10px;font-size:12px"}, t("Tip: tap or click a radio marker to edit its room assignment, or use Edit next to a placed radio below.")));
      }

      // Live BLE Radios panel — shows actual HA BLE scanners for placement
      const snap2 = (ctx.state.live && ctx.state.live.snapshot) || null;
      const liveRadios = (snap2 && snap2.ble && Array.isArray(snap2.ble.radios)) ? snap2.ble.radios : [];
      const _sid = ctx.helpers.radioShortId || (src => src.slice(0,3).toUpperCase());
      right.appendChild(el("div",{style:"display:flex;align-items:center;gap:8px;margin-top:14px"},[
        el("div",{class:"muted", style:"font-size:12px;font-weight:600"}, t("Live BLE Receivers")),
        !_focused && ctx.actions.openReceivers && (!ctx.actions.canOpen || ctx.actions.canOpen("receivers")) ? el("button",{class:"btn inline", "data-all-receivers":"maps", style:"font-size:10px;padding:2px 8px;margin:0", onclick:()=>ctx.actions.openReceivers()}, t("All receivers")) : null,
      ].filter(Boolean)));
      // #88: in Sample mode these are the demo house's radios. Placed on a
      // real plan they'd become phantom scanners at the next Tune → Save.
      const _rxBlock = TSP ? TSP.tuneWriteBlock(ctx.state) : null;
      if(_rxBlock){
        right.appendChild(el("div",{class:"muted", style:"font-size:11px;margin-top:2px"}, _rxBlock));
      } else if(liveRadios.length){
        right.appendChild(el("div",{class:"muted", style:"font-size:11px;margin-top:2px;margin-bottom:6px"}, t("Click Add to place on map, then drag to position.")));
        const radList = el("div",{style:"display:flex;flex-direction:column;gap:5px"});
        for(const radio of liveRadios){
          const placedRx = ctx.state.maps._draftReceivers.find(r => (r.source && r.source === radio.source) || (r.label && radio.name && r.label.toLowerCase() === radio.name.toLowerCase()) || r.id === radio.source) || null;
          const alreadyPlaced = !!placedRx;
          const sid = _sid(radio.source || "");
          const borderColor = radio.disabled ? "#5b3b7a" : radio.lost ? "#7d5c2b" : "#1b3526";
          const bg = radio.disabled ? "rgba(148,100,220,.06)" : radio.lost ? "rgba(245,158,11,.06)" : "#0a150e";
          const row = el("div",{style:`display:flex;align-items:center;gap:6px;padding:4px 6px;border:1px solid ${borderColor};border-radius:6px;background:${bg};opacity:${(radio.lost||radio.disabled)?0.75:1}`});
          // ID pill
          row.appendChild(el("span",{style:"font-family:monospace;font-weight:700;font-size:10px;color:#94a3b8;white-space:nowrap"}, sid));
          // Name + room
          const info = el("div",{style:"flex:1;min-width:0"});
          info.appendChild(el("div",{style:"font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"}, radio.display_name || radio.name || radio.source || t("Unknown")));
          const _netParts = [radio.area_name || t("no room")];
          if(radio.ip) _netParts.push(radio.ip);
          if(radio.ssid) _netParts.push(radio.ssid);
          else if(radio.connection_type) _netParts.push(radio.connection_type);
          info.appendChild(el("div",{class:"muted",style:"font-size:10px"}, _netParts.join(" · ")));
          row.appendChild(info);
          if(radio.disabled){
            row.appendChild(el("span",{style:"font-size:10px;color:#c084fc;white-space:nowrap"}, t("⊘ Disabled")));
          } else if(radio.lost){
            row.appendChild(el("span",{style:"font-size:10px;color:#f59e0b;white-space:nowrap"}, t("⚠ Lost")));
          } else if(alreadyPlaced){
            // Existing room editing: selecting a placed radio loads the same
            // label + room editor above (identical eligibleRooms choices as Add
            // receiver, same draft, same Save Layout persistence). Identity,
            // coordinates and all other properties preserved — only room/label
            // edits change until Save. No backend/schema change.
            row.appendChild(el("span",{style:"font-size:10px;color:#52b788;white-space:nowrap"}, t("✓ placed")));
            row.appendChild(el("button",{class:"btn inline", style:"font-size:10px;padding:2px 8px;white-space:nowrap", onclick:()=>{
              ctx.state.maps._selectedRxId = placedRx.id; renderAll(); renderTools();
            }}, t("Edit")));
          } else {
            row.appendChild(el("button",{class:"btn inline", style:"font-size:10px;padding:2px 8px;white-space:nowrap", onclick:()=>{
              const id = `rx_${Date.now().toString(16)}`;
              ctx.state.maps._draftReceivers.push({
                id, label: radio.name || radio.source || id,
                x: 0.5, y: 0.5,
                room: radio.area_name || "",
                source: radio.source || "",
              });
              ctx.state.maps._selectedRxId = id;
              renderAll(); refreshList(); renderTools();
            }}, t("Add")));
          }
          radList.appendChild(row);
        }
        right.appendChild(radList);
      } else {
        right.appendChild(el("div",{class:"muted", style:"margin-top:4px;font-size:11px"},
          snap2 ? t("No live BLE receivers detected. Enable Bluetooth proxy in HA.") : t("Switch to Live mode to see your BLE receivers.")));
      }
    } else if(ctx.state.maps._mode==="subzones" && _szOn()){
      right.appendChild(el("div",{class:"muted", style:"margin-top:10px;font-size:12px"},
        t("Sub-zones: a named area inside a room. Each one gets binary_sensor.padspan_<name>_occupied and sensor.padspan_<name>_who.")));
      const szName = el("input",{type:"text", value: ctx.state.maps._szName || "", placeholder:t("Name for the next one (e.g. Bed)")});
      szName.addEventListener("input", ()=>{ ctx.state.maps._szName = szName.value; });
      right.appendChild(el("div",{style:"margin-top:6px"}, [szName]));
      if((ctx.state.maps._szDrawing || []).length){
        right.appendChild(el("button",{class:"btn tiny", style:"margin-top:6px", onclick:()=>{ ctx.state.maps._szDrawing=null; renderAll(); renderTools(); }}, t("Cancel drawing")));
      }
      const szList = _szHere();
      if(!szList.length) right.appendChild(el("div",{class:"muted", style:"margin-top:6px;font-size:11px"}, t("No sub-zones on this floor yet.")));
      const szSensors = szList.length ? _szSensors() : [];
      for(const z of szList){
        right.appendChild(el("div",{style:"display:flex;gap:8px;align-items:center;margin-top:6px;font-size:12px"},[
          el("div",{style:"flex:1"}, `${z.name}${z.room ? " · " + z.room : ""} — ${(z.people || []).length ? z.people.join(", ") : t("nobody")}`),
          el("button",{class:"btn tiny", onclick:()=>{ if(confirm(t("Delete sub-zone \"{name}\" and its two sensors?", { name: z.name }))) _szRemove(z.id); }}, t("Delete")),
        ]));
        // Its presence sensor: "Bluetooth says who, the sensor says when".
        const sel = _szSelect(t("No presence sensor"), szSensors, z.sensor,
          t("While this sensor is on, a tagged person in {room} counts as in {name} even before their position gets there.", { room: z.room || t("its room"), name: z.name }),
          (v) => _szSetSensor(z.id, v));
        sel.disabled = !z.room;
        right.appendChild(el("div",{style:"margin:2px 0 0 0"}, [sel]));
        if (!z.room) right.appendChild(el("div",{class:"muted", style:"font-size:11px"}, t("Draw it inside a room to give it a presence sensor.")));
      }
      // Radars that measure distance: "Bluetooth says who, the radar says how far".
      right.appendChild(el("div",{class:"muted", style:"margin-top:12px;font-size:12px"},
        t("Radars that measure distance (an LD2410, for one): Bluetooth says who, the radar says how far. While the radar sees someone and exactly one person (by the phone or tag they carry) is in its view, that person is shown at the distance it measures. Its view goes through walls into the rooms next to it, about 60° either side of the way it faces. Their room never changes. Nothing changes until you link a radar's two sensors.")));
      right.appendChild(el("button",{class:"btn tiny"+(ctx.state.maps._rdPlacing ? " primary" : ""), style:"margin-top:6px",
        onclick:()=>{ ctx.state.maps._rdPlacing = !ctx.state.maps._rdPlacing; ctx.state.maps._rdAim = null; renderTools(); }},
        ctx.state.maps._rdPlacing ? t("Click the map where the radar is (click here to cancel)") : t("Place a radar")));
      const rdList = _rdHere();
      const rdPresence = rdList.length ? _szSensors() : [], rdDistances = rdList.length ? _rdDistances() : [];
      for(const r of rdList){
        const room = r.room || t("no room");
        // Who it may place is who is in its view (subzones.in_field), whatever room they are in: its room is only shown.
        const state = !(r.presence && r.distance) ? t("Link both sensors to use it.")
          : r.status === "placed" ? t("Now: showing the one person it sees at its distance.")
          : r.status === "crowd" ? t("Now: not used, two or more people are in its view.")
          : r.status === "robovac" ? t("Now: not used, the robovac is in its view.")
          : r.status === "nearer" ? t("Now: not used, another radar is nearer to where they are.")
          : t("Now: waiting, it sees no one, its reading is old, or nobody is in its view.");
        right.appendChild(el("div",{style:"display:flex;gap:8px;align-items:center;margin-top:6px;font-size:12px"},[
          el("div",{style:"flex:1"}, `${t("Radar")} · ${room}`),
          el("button",{class:"btn tiny", onclick:()=>{ if(confirm(t("Remove this radar from the plan?"))) _rdCall({ type: "padspan_ha/radar_remove", radar_id: r.id }); }}, t("Delete")),
        ]));
        right.appendChild(el("div",{style:"margin:2px 0 0 0"}, [_szSelect(t("No presence sensor"), rdPresence, r.presence,
          t("Its presence (an LD2410's target sensor): the distance is used only while this is on."), (v) => _rdSave(r.id, { presence: v }))]));
        right.appendChild(el("div",{style:"margin:2px 0 0 0"}, [_szSelect(t("No distance sensor"), rdDistances, r.distance,
          t("Its moving, still or detection distance, in the unit the sensor gives (m, cm, mm, in or ft)."), (v) => _rdSave(r.id, { distance: v }))]));
        const atlas = _rdAtlasSpot(r);
        right.appendChild(el("div",{style:"display:flex;gap:6px;flex-wrap:wrap;margin-top:2px"},[
          el("button",{class:"btn tiny"+(ctx.state.maps._rdAim === r.id ? " primary" : ""), title:t("Then click the map where it points. A radar sees about 60° either side of that."),
            onclick:()=>{ ctx.state.maps._rdAim = ctx.state.maps._rdAim === r.id ? null : r.id; ctx.state.maps._rdPlacing = false; renderTools(); }},
            ctx.state.maps._rdAim === r.id ? t("Click where it points") : r.facing_deg == null ? t("Set the way it faces") : t("Change the way it faces")),
          r.facing_deg == null ? null : el("button",{class:"btn tiny", title:t("Use the whole ring around it, inside the room."), onclick:()=>_rdSave(r.id, { facing_deg: null })}, t("All round")),
          atlas ? el("button",{class:"btn tiny", title:t("Its sensor is already placed on the Atlas: put the radar there."), onclick:()=>_rdSave(r.id, { x_m: atlas.x_m, y_m: atlas.y_m })}, t("Use its spot on the Atlas")) : null,
        ].filter(Boolean)));
        right.appendChild(el("div",{class:"muted", style:"font-size:11px"}, state));
      }
    } else if(ctx.state.maps._mode==="barriers"){
      right.appendChild(el("div",{class:"muted", style:"margin-top:10px;font-size:12px"}, t("Signal wall tools")));

      // Material selector
      const matSel = document.createElement("select");
      matSel.className = "select";
      for(const mat of WM.PICK_ORDER){
        const atten = _MAT_ATTEN[mat], label = mat === "open" ? t("Open (Loft) — no wall") : null;
        const o = document.createElement("option");
        o.value = mat; o.textContent = label || `${_matWord(mat)} (${atten} dB)`;
        matSel.appendChild(o);
      }
      matSel.value = ctx.state.maps._barrierMaterial || "metal";
      matSel.addEventListener("change", ()=>{ ctx.state.maps._barrierMaterial = matSel.value; renderTools(); });
      right.appendChild(el("div",{style:"margin-top:8px"},[
        el("div",{class:"muted",style:"font-size:12px;margin-bottom:4px"}, t("Material")),
        matSel,
      ]));
      if (matSel.value === "custom") {
        const dbIn = el("input",{type:"number", class:"input", min:"0", max:"30", step:"1",
          value:String(_customDb()), style:"width:70px;box-sizing:content-box"});
        dbIn.addEventListener("change", ()=>{ ctx.state.maps._barrierCustomDb = dbIn.value; dbIn.value = String(_customDb()); });
        right.appendChild(el("div",{style:"margin-top:6px;display:flex;align-items:center;gap:6px;font-size:12px"},
          [el("span",{class:"muted"},t("Loss through it")), dbIn, el("span",{class:"muted"},"dB")]));
      }
      right.appendChild(el("div",{class:"muted", style:"margin-top:6px;font-size:11px;line-height:1.4"}, [
        t("These are starting points, not measurements of your house. Brick, Concrete, Metal and Custom are PadSpan's own numbers; the others are worked out from published figures, some of them vendors' tables, and the manual says how. With Learn what each kind of wall costs on (Settings → Tracking → Positioning Choices), PadSpan corrects each kind from your own readings where that places devices better. "),
        el("a",{href:WALLS_GUIDE_URL, target:"_blank", rel:"noopener"}, t("Which material?")),
      ]));

      // Drawing controls
      const bDrawing = ctx.state.maps._drawing;
      const bPts = bDrawing ? bDrawing.points.length : 0;
      const bUndoPt = el("button",{class:"btn inline", onclick:()=>{
        if(!ctx.state.maps._drawing || !ctx.state.maps._drawing.points.length) return;
        ctx.state.maps._drawing.points.pop();
        renderAll(); renderTools();
      }}, t("Undo point"));
      const bFinish = el("button",{class:"btn inline", onclick: async ()=>{
        const d = ctx.state.maps._drawing;
        if(!d || d.points.length < 2){ ctx.toast(t("Need at least 2 points for a barrier."), true); return; }
        const mat = ctx.state.maps._barrierMaterial || "metal";
        const pts = d.points.slice();
        ctx.state.maps._drawing = null;
        const id = await _placeWall(`Wall ${_fabricWallsHere().length + 1}`, mat, _attenFor(mat), pts);
        if (id) ctx.state.maps._selectedBarrierId = id;
        renderAll(); renderTools();
      }}, t("Finish ({n} pts)", { n: bPts }));
      const bCancel = el("button",{class:"btn inline", onclick:()=>{
        ctx.state.maps._drawing = null;
        renderAll(); renderTools();
      }}, t("Cancel"));
      right.appendChild(el("div",{style:"display:flex;gap:10px;flex-wrap:wrap;margin-top:8px"},[
        bUndoPt, bFinish, bCancel,
      ]));
      right.appendChild(el("div",{class:"muted",style:"font-size:11px;margin-top:6px"}, bDrawing
        ? tn(bPts, "Drawing: 1 point placed. Click on map to add, double-click or Finish to complete.", "Drawing: {n} points placed. Click on map to add, double-click or Finish to complete.")
        : (_wallTx()
            ? t("Click on the map to start drawing a wall. It is stored in metres in the room and receiver layout the moment you finish.")
            : t("Measure this map first (Measure tool): walls are stored in metres, and this map has no scale yet."))));

      // Open edges: rooms not divided by a wall (a loft, one big open space).
      const oeRooms = Object.keys(_openEdgeGeom());
      const oeArmed = !!ctx.state.maps._openEdgeTap;
      const oeTapBtn = el("button",{class:"btn inline"+(oeArmed?" primary":""), "data-open-edge":"tap",
        title:t("Tap a room's edge on the map: an Open (0 dB) wall goes along the stretch it shares with the room next door, or the whole edge if nothing shares it"),
        onclick:()=>{ ctx.state.maps._openEdgeTap = !oeArmed; ctx.state.maps._drawing = null; renderAll(); renderTools(); }}, t("Open edge: tap a room edge"));
      const oeSel = document.createElement("select");
      oeSel.className = "select"; oeSel.setAttribute("data-open-edge", "room");
      for (const r of oeRooms) { const o = document.createElement("option"); o.value = r; o.textContent = r; oeSel.appendChild(o); }
      if (oeRooms.includes(ctx.state.maps._openEdgeRoom)) oeSel.value = ctx.state.maps._openEdgeRoom;
      oeSel.addEventListener("change", ()=>{ ctx.state.maps._openEdgeRoom = oeSel.value; });
      const oeAllBtn = el("button",{class:"btn inline", "data-open-edge":"all",
        title:t("Every edge of this room gets an Open (0 dB) wall: a loft, or one big open space. It asks first."),
        onclick: async ()=>{
          const room = oeSel.value;
          if(!room){ ctx.toast(t("Choose a room first."), true); return; }
          await _openAllEdges(room); renderAll(); renderTools();
        }}, t("Open all edges"));
      const oeRemoveBtn = el("button",{class:"btn inline", "data-open-edge":"remove",
        title:t("Takes back the open edges this tool marked along this room. It asks first."),
        onclick: async ()=>{
          const room = oeSel.value;
          if(!room){ ctx.toast(t("Choose a room first."), true); return; }
          await _removeOpenEdges(room); renderAll(); renderTools();
        }}, t("Remove open edges"));
      right.appendChild(el("div",{style:"margin-top:12px;padding-top:8px;border-top:1px solid #1b3526"},[
        el("div",{class:"muted",style:"font-size:12px;font-weight:600;margin-bottom:4px"}, t("Open edges")),
        el("div",{style:"display:flex;gap:8px;flex-wrap:wrap;align-items:center"}, oeRooms.length ? [oeTapBtn, oeSel, oeAllBtn, oeRemoveBtn] : [oeTapBtn]),
        el("div",{class:"muted",style:"font-size:11px;margin-top:6px;line-height:1.4"}, oeArmed
          ? t("Tap a room edge on the map. Only the stretch it shares with the room next door opens; an edge with no neighbour opens whole. An edge two rooms share is marked once.")
          : (oeRooms.length
            ? t("Rooms not divided by a wall (a loft, one big open space): signal already passes where no wall is drawn. Marking the edge open records that on the map, and the 3D house leaves the wall out there.")
            : t("Save Layout first: a room's edges can be marked once its outline is saved."))),
      ]));

      // Door/window marking (docs/IDEA_DOOR_WINDOW_BARRIERS.md, step 3):
      // active only while ctx.state.maps._doorMarkBarrierId is set (a
      // per-barrier "Add door/window" button below arms it). Two clicks on
      // the wall pick the section; once both are down, this becomes the
      // confirmation panel — pick the linked sensor and the door's own
      // material, then commit the split.
      if(ctx.state.maps._doorMarkBarrierId){
        const dmBar = _fabricWallsHere().find(b => b.id === ctx.state.maps._doorMarkBarrierId);
        const dmPts = ctx.state.maps._doorMarkPts || [];
        const panel = el("div",{style:"margin-top:12px;padding:10px;border:1px solid #7c3aed;border-radius:8px;background:#1a1030"});
        panel.appendChild(el("div",{style:"font-size:12px;font-weight:600;color:#c4b5fd"},
          t("Marking a door/window on \"{wall}\"", { wall: (dmBar && dmBar.name) || t("wall") })));
        if(!dmBar){
          panel.appendChild(el("div",{class:"muted",style:"font-size:11px;margin-top:6px"}, t("That wall no longer exists.")));
          panel.appendChild(el("button",{class:"btn inline",style:"margin-top:8px",onclick:_cancelDoorMark},t("Close")));
        } else if(dmPts.length < 2){
          panel.appendChild(el("div",{class:"muted",style:"font-size:11px;margin-top:6px"},
            (dmPts.length===0 ? t("Click two points on this wall — the opening's own start and end. {n}/2 picked.", { n: dmPts.length }) : t("Click one more point on this wall — the opening's own start and end. {n}/2 picked.", { n: dmPts.length }))));
          panel.appendChild(el("button",{class:"btn inline",style:"margin-top:8px",onclick:_cancelDoorMark},t("Cancel")));
        } else {
          // Entity picker: light_codes.isDoorSensor itself — the admission
          // gate Mapping → Lights uses — so the two surfaces can never
          // disagree about which entities qualify (round 7: a garage_door /
          // opening sensor was offered there, not here).
          const states = (ctx.hass && ctx.hass.states) || {};
          const candidates = Object.keys(states)
            .filter(eid => isDoorSensor({ entity_id: eid, device_class: states[eid].attributes?.device_class }))
            .sort((a,b) => (states[a].attributes?.friendly_name||a).localeCompare(states[b].attributes?.friendly_name||b));
          // A Zigbee device's duplicate copy is left out, unless it is the one picked (zigbee_twins.js).
          const twinsOut = _noTwins(candidates, ctx, [ctx.state.maps._doorMarkEntity]);
          candidates.splice(0, candidates.length, ...twinsOut.ids);
          const entSel = document.createElement("select");
          entSel.className = "select";
          if(!candidates.length){
            const o = document.createElement("option"); o.value=""; o.textContent=t("No door/window sensors found");
            entSel.appendChild(o); entSel.disabled = true;
          } else {
            const placeholder = document.createElement("option");
            placeholder.value=""; placeholder.textContent=t("Choose a door/window sensor…");
            entSel.appendChild(placeholder);
            for(const eid of candidates){
              const o = document.createElement("option");
              o.value = eid; o.textContent = states[eid].attributes?.friendly_name || eid;
              entSel.appendChild(o);
            }
          }
          entSel.value = ctx.state.maps._doorMarkEntity || "";
          entSel.addEventListener("change", ()=>{ ctx.state.maps._doorMarkEntity = entSel.value; renderTools(); });
          panel.appendChild(el("div",{style:"margin-top:8px"},[
            el("div",{class:"muted",style:"font-size:12px;margin-bottom:4px"}, t("Linked sensor")),
            entSel,
            TW && TW.hiddenNoteEl(twinsOut.hidden, twinsOut.via),
          ]));

          const dmMatSel = document.createElement("select");
          dmMatSel.className = "select";
          for(const mat of ["metal", ...WM.PICK_ORDER.filter(m => m !== "metal" && m !== "open"), "open"]){
            const atten = _MAT_ATTEN[mat];
            const o = document.createElement("option");
            o.value = mat; o.textContent = mat === "open" ? t("Open (0 dB)") : `${_matWord(mat)} (${atten} dB)`;
            dmMatSel.appendChild(o);
          }
          // Defaults to the PARENT wall's own material — a door cut into a
          // metal wall is presumably steel too, matching the physical
          // reality the owner described ("a steel door... registers... as a
          // radio blocking wall"); still freely overridable per door.
          dmMatSel.value = ctx.state.maps._doorMarkMaterial || (dmBar && dmBar.material) || "metal";
          dmMatSel.addEventListener("change", ()=>{ ctx.state.maps._doorMarkMaterial = dmMatSel.value; });
          panel.appendChild(el("div",{style:"margin-top:8px"},[
            el("div",{class:"muted",style:"font-size:12px;margin-bottom:4px"}, t("Door/window material")),
            dmMatSel,
          ]));

          const createBtn = el("button",{class:"btn inline primary", style:"margin-top:10px",
            onclick: async ()=>{
              const entityId = ctx.state.maps._doorMarkEntity;
              if(!entityId){ ctx.toast(t("Choose a door/window sensor first."), true); return; }
              await _commitDoorMark(dmBar.id, entityId, dmMatSel.value);
              ctx.state.maps._doorMarkEntity = null;
              ctx.state.maps._doorMarkMaterial = null;
            }}, t("Create door/window"));
          const redoBtn = el("button",{class:"btn inline", style:"margin-top:10px;margin-left:8px",
            onclick: ()=>{ ctx.state.maps._doorMarkPts = []; renderAll(); renderTools(); }}, t("Pick again"));
          const cancelBtn = el("button",{class:"btn inline", style:"margin-top:10px;margin-left:8px",
            onclick:_cancelDoorMark}, t("Cancel"));
          panel.appendChild(el("div",{},[createBtn, redoBtn, cancelBtn]));
        }
        right.appendChild(panel);
      }

      // The fabric's walls on this floor
      const bList = _fabricWallsHere();
      if(bList.length){
        const layersDiv = el("div",{style:"margin-top:14px"});
        layersDiv.appendChild(el("div",{class:"muted",style:"font-size:12px;font-weight:600;margin-bottom:6px"},t("Walls on this floor ({n})", { n: bList.length })));
        const _matColors2 = _MAT_COLORS;
        for(let bi = 0; bi < bList.length; bi++){
          const bar = bList[bi];
          const bc = _matColors2[bar.material] || "#ef4444";
          const isSel = ctx.state.maps._selectedBarrierId === bar.id;
          const delBtn = el("button",{class:"btn tiny"},t("Delete"));
          delBtn.addEventListener("click", async (ev)=>{
            ev.stopPropagation();
            if(!confirm(t("Delete wall \"{wall}\"?", { wall: bar.name || t("wall") }))) return;
            await _removeWall(bar.id);
            if(ctx.state.maps._selectedBarrierId === bar.id) ctx.state.maps._selectedBarrierId = null;
            renderAll(); renderTools();
          });
          const row = el("div",{style:`display:flex;align-items:center;gap:6px;padding:5px 8px;border:1px solid ${isSel?"#52b788":"#1b3526"};border-radius:6px;background:${isSel?"#0f1f16":"#0a150e"};margin-bottom:4px;cursor:pointer`});
          row.addEventListener("click", ()=>{ ctx.state.maps._selectedBarrierId = bar.id; renderAll(); renderTools(); });
          row.appendChild(el("span",{style:`width:10px;height:3px;background:${bc};flex-shrink:0;border-radius:1px`}));
          // A door/window's own linked sensor, shown by its friendly name
          // when HA has it, else the raw entity_id rather than nothing —
          // "Verify before asserting": never silently swallow a linked
          // entity that just hasn't loaded yet.
          const linkedName = bar.linked_entity_id
            ? ((ctx.hass && ctx.hass.states[bar.linked_entity_id]?.attributes?.friendly_name) || bar.linked_entity_id)
            : null;
          row.appendChild(el("div",{style:"flex:1"},[
            el("div",{style:"font-size:12px;font-weight:600"}, bar.name || t("Barrier {n}", { n: bi+1 })),
            el("div",{class:"muted",style:"font-size:10px"}, bar.material === "open" ? t("Open (Loft) · {n} pts", { n: (bar.points||[]).length }) : t("{material} · {db}dB · {n} pts", { material: _matLower(bar.material), db: bar.attenuation_dbm, n: (bar.points||[]).length })),
            linkedName ? el("div",{style:"font-size:10px;color:#c4b5fd;margin-top:2px"}, `🚪 ${linkedName}`) : null,
          ]));
          // An Open (Loft) edge's railing in Live Aboard (2026-11-02): the
          // barrier's own choice (rail "glass" or "none"). One drawn before
          // this choice has no rail word and is railed only where it looks
          // down into a hall that rises past it (live_aboard_house.js
          // applyBarriers), as before.
          if(bar.material === "open" && _heightsOn(ctx)){
            const rawRail = ((ctx.state.model?.rf_barriers_m || []).find(b => b.id === bar.id) || {}).rail;
            const railNow = rawRail === "glass" ? "glass" : rawRail === "none" ? "none" : null;
            const railBtn = el("button",{class:"btn tiny" + (railNow === "glass" ? " primary" : "")},
              railNow === "glass" ? t("Railing") : railNow === "none" ? t("No railing") : t("Railing: as before"));
            railBtn.title = railNow ? t("In Live Aboard: a glass railing on this edge, or none. Click to change.")
              : t("In Live Aboard this edge is railed only where it looks down into a hall that rises past it (as before this choice). Click for a railing; click again for none.");
            railBtn.addEventListener("click", async (ev)=>{
              ev.stopPropagation();
              const raw = (ctx.state.model?.rf_barriers_m || []).find(b => b.id === bar.id);
              if(!raw){ ctx.toast(t("That edge no longer exists."), true); return; }
              try {
                await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
                  barrier: { ...raw, rail: railNow === "glass" ? "none" : "glass" } });
                await ctx.actions.modelRefresh();
                renderAll(); renderTools();
              } catch (e) { ctx.toast(t("Could not update: {why}", { why: ctx.helpers.errorText(e) }), true); }
            });
            row.appendChild(railBtn);
          }
          if(!bar.linked_entity_id){
            const doorBtn = el("button",{class:"btn tiny"},t("Door"));
            doorBtn.title = t("Mark a door/window on this wall");
            doorBtn.addEventListener("click", (ev)=>{
              ev.stopPropagation();
              ctx.state.maps._selectedBarrierId = bar.id;
              ctx.state.maps._doorMarkBarrierId = bar.id;
              ctx.state.maps._doorMarkPts = [];
              ctx.state.maps._doorMarkEntity = null;
              ctx.state.maps._doorMarkMaterial = null;
              renderAll(); renderTools();
            });
            row.appendChild(doorBtn);
          }
          // Some contact sensors report backwards ("on" means closed) — at
          // least one real one does (Upper Garage Car Door Contact). Locks
          // read "locked"/"unlocked", not "on"/"off", so this toggle only
          // makes sense for a linked door/window contact sensor.
          if(bar.linked_entity_id && !bar.linked_entity_id.startsWith("lock.")){
            const invertBtn = el("button",{class:"btn tiny" + (bar.invert_state ? " primary" : "")},
              bar.invert_state ? t("Inverted") : t("Invert"));
            invertBtn.title = t("This sensor reports backwards (\"on\" means closed, not open) — flip the reading");
            invertBtn.addEventListener("click", async (ev)=>{
              ev.stopPropagation();
              const raw = (ctx.state.model?.rf_barriers_m || []).find(b => b.id === bar.id);
              if(!raw){ ctx.toast(t("That wall no longer exists."), true); return; }
              try {
                await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
                  barrier: { ...raw, invert_state: !raw.invert_state } });
                await ctx.actions.modelRefresh();
                renderAll(); renderTools();
              } catch (e) { ctx.toast(t("Could not update: {why}", { why: ctx.helpers.errorText(e) }), true); }
            });
            row.appendChild(invertBtn);
          }
          row.appendChild(delBtn);
          layersDiv.appendChild(row);
        }
        const clearAllBtn = el("button",{class:"btn inline",style:"margin-top:6px",onclick: async ()=>{
          if(!confirm(tn(bList.length, "Delete the 1 wall on this floor from the layout?", "Delete all {n} walls on this floor from the layout?"))) return;
          for (const bar of bList) await _removeWall(bar.id);
          ctx.state.maps._selectedBarrierId = null;
          renderAll(); renderTools();
        }}, t("Delete all walls on this floor"));
        layersDiv.appendChild(clearAllBtn);
        right.appendChild(layersDiv);
      }

    } else if(ctx.state.maps._mode!=="measure"){
      right.appendChild(el("div",{class:"muted", style:"margin-top:10px;font-size:12px"}, t("Room boundary tools")));

      // Build lookup: rooms already placed on OTHER maps (for warning in dropdown)
      const _allMaps = (ctx.state.maps && ctx.state.maps.list) ? ctx.state.maps.list : [];
      const _roomPlacedOn = {}; // room name → map name
      for(const om of _allMaps){
        if(om.id === map.id) continue;
        for(const rn of Object.keys(om.room_bounds || {})){
          _roomPlacedOn[rn] = om.name || om.id;
        }
      }

      const roomSel = document.createElement("select");
      roomSel.className = "select";
      const opt = document.createElement("option"); opt.value=""; opt.textContent=t("Choose room…"); roomSel.appendChild(opt);
      for(const r of eligibleRooms){
        const o = document.createElement("option");
        o.value = r;
        o.textContent = _roomPlacedOn[r] ? t("{room}  ⚠ on \"{map}\"", { room: r, map: _roomPlacedOn[r] }) : r;
        if(_roomPlacedOn[r]) o.style.color = "#fbbf24";
        roomSel.appendChild(o);
      }
      roomSel.value = ctx.state.maps._selectedRoom || "";
      roomSel.addEventListener("change", ()=>{
        ctx.state.maps._selectedRoom = roomSel.value || "";
        ctx.state.maps._drawing = null;
        renderAll(); renderTools();
      });

      const startBtn = el("button",{class:"btn inline", onclick:()=>{
        if(!ctx.state.maps._selectedRoom){ ctx.toast(t("Choose a room first."), true); return; }
        ctx.state.maps._drawing = { room: ctx.state.maps._selectedRoom, points: [] };
        renderAll(); renderTools();
      }}, t("Start drawing"));

      const undoPt = el("button",{class:"btn inline", onclick:()=>{
        if(!ctx.state.maps._drawing || !ctx.state.maps._drawing.points.length) return;
        ctx.state.maps._drawing.points.pop();
        renderAll(); renderTools();
      }}, t("Undo point"));

      const finishBtn = el("button",{class:"btn inline", onclick:()=>{
        const d = ctx.state.maps._drawing;
        if(!d || !Array.isArray(d.points) || d.points.length < 3){ ctx.toast(t("Need at least 3 points."), true); return; }
        ctx.state.maps._draftRoomBounds[d.room] = { type:"poly", points: d.points.map(p=>[clamp01(p[0]), clamp01(p[1])]) };
        ctx.state.maps._drawing = null;
        renderAll(); refreshList(); renderTools();
        _wizKeep(ctx);
      }}, t("Finish outline"));   // not "Finish": the wizard's own chip is (review 2026-11-11, item 13)

      const clearBtn = el("button",{class:"btn inline", onclick:()=>{
        const r = ctx.state.maps._selectedRoom;
        if(!r) return;
        delete ctx.state.maps._draftRoomBounds[r];
        ctx.state.maps._drawing = null;
        renderAll(); refreshList(); renderTools();
      }}, t("Clear boundary"));

      right.appendChild(el("div",{style:"display:flex;gap:8px;align-items:center;flex-wrap:wrap"},[
        roomSel,
        !_focused && (!ctx.actions.canOpen || ctx.actions.canOpen("rooms")) ? el("button",{class:"btn inline", style:"font-size:11px;padding:2px 10px", "data-all-rooms":"edit", title:t("Every room's settings on one page (unsaved outlines stay here until you Save)"), onclick:()=>ctx.actions.openRooms()}, t("All rooms")) : null,
      ]));
      // No room to choose (review 2026-11-11): said, with the one press that helps: a Home Assistant area made here,
      // on this plan's floor, as the room helper's "Also add to Home Assistant" makes one (padspan_ha/area_add).
      if(!eligibleRooms.length && ctx.state.dataMode === "live" && !ctx.state.kioskMode){
        const nameIn = el("input",{class:"input", type:"text", maxlength:"60", placeholder:t("Room name, e.g. Kitchen"), "data-area-add":"name", style:"flex:1 1 160px;min-width:0"});
        const addBtn = el("button",{class:"btn inline primary", "data-area-add":"go", onclick: async ()=>{
          const name = String(nameIn.value || "").trim();
          if(!name){ ctx.toast(t("Type the room's name first."), true); return; }
          addBtn.disabled = true;
          let r = null;
          try { r = await ctx.actions.callWS({ type:"padspan_ha/area_add", name, floor_id: ctx.state.maps._draftFloorId || map.floor_id || null }); } catch(e){ r = null; }
          if(!r || r.result === "failed"){ addBtn.disabled = false; ctx.toast(t("Home Assistant couldn't add that room. Add it on Home Assistant's Areas page."), true); return; }
          ctx.state.maps._selectedRoom = name;
          if(ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(()=>{});
          renderAll(); renderTools();
        }}, t("Add to Home Assistant"));
        right.appendChild(el("div",{"data-area-add":"box", style:"margin-top:6px;padding:8px 10px;border-radius:8px;background:#0a1f14;border:1px solid #1a4228;font-size:12px;color:#cbd5e1;line-height:1.5"},[
          el("div",{}, t("There is no room to choose for this floor yet: rooms are Home Assistant's areas. Name one and it is added to Home Assistant, on this plan's floor.")),
          el("div",{style:"display:flex;gap:8px;margin-top:6px;flex-wrap:wrap"},[nameIn, addBtn]),
        ]));
      }

      // Warning if selected room is already drawn on another map
      const _selRoom = ctx.state.maps._selectedRoom;
      if(_selRoom && _roomPlacedOn[_selRoom]){
        right.appendChild(el("div",{style:"margin-top:6px;padding:6px 10px;border-radius:6px;background:#2a1a0a;border:1px solid #d97706;font-size:11px;color:#fbbf24"},
          t("This room already has a boundary on \"{map}\". Drawing it here will create a duplicate.", { map: _roomPlacedOn[_selRoom] })));
      }

      // "Enclose" button — auto-generate RF barriers along all edges of this room's polygon
      const encloseBtn = el("button",{class:"btn inline", style:"color:#f59e0b;border-color:#92400e",
        title:t("Add weak signal walls (3 dB) along every edge of this room's boundary polygon — models thin interior walls"),
        onclick: async ()=>{
        const r2 = ctx.state.maps._selectedRoom;
        if(!r2){ ctx.toast(t("Choose a room first."), true); return; }
        const poly = ctx.state.maps._draftRoomBounds && ctx.state.maps._draftRoomBounds[r2];
        if(!poly || poly.type !== "poly" || !poly.points || poly.points.length < 3){
          ctx.toast(t("Draw the room boundary first, then enclose."), true); return;
        }
        const pts = poly.points;
        let added = 0;
        if(!_wallTx()){ ctx.toast(t("Measure this map first (Measure tool) — walls are stored in metres."), true); return; }
        for(let i = 0; i < pts.length; i++){
          const a = pts[i], b = pts[(i + 1) % pts.length];
          await _placeWall(`${r2} wall ${i + 1}`, "custom", 3, [[a[0], a[1]], [b[0], b[1]]]);
          added++;
        }
        ctx.toast(tn(added, "Added 1 wall segment around {room} at 3 dB", "Added {n} wall segments around {room} at 3 dB", { room: r2 }));
        renderAll(); renderTools();
      }}, t("Enclose (3dB walls)"));

      // Straighten edges (room_snap.js): every outline on this plan, in its own metres; a corner rooms share moves for all.
      const straightBtn = el("button",{class:"btn inline", "data-room-straighten":"edit",
        title:t("Make every edge that is less than 5 cm off level or upright straight"), onclick:()=>{
        const k = _planK();
        if(!k){ ctx.toast(t("Set this plan's scale first: straightening works in metres."), true); return; }
        const rb = ctx.state.maps._draftRoomBounds || {};
        const polys = Object.fromEntries(Object.entries(rb).filter(([, b]) => b && b.type === "poly" && Array.isArray(b.points) && b.points.length >= 3)
          .map(([room, b]) => [room, b.points.map(p => [p[0] * k[0], p[1] * k[1]])]));
        const res = SNAP.straightenRooms(polys);
        if(!res.fixed){ ctx.toast(t("Nothing to straighten: no edge is less than 5 cm off.")); return; }
        // Only corners that moved are written back; the rest keep their fractions exactly.
        for(const [room, pts] of Object.entries(res.rooms)){
          const was = polys[room];
          if(pts.some((p, i) => p[0] !== was[i][0] || p[1] !== was[i][1]))
            rb[room] = { ...rb[room], points: pts.map((p, i) => p[0] === was[i][0] && p[1] === was[i][1] ? rb[room].points[i] : [clamp01(p[0] / k[0]), clamp01(p[1] / k[1])]) };
        }
        renderAll(); refreshList(); renderTools();
        _wizKeep(ctx);
        ctx.toast(tn(res.fixed, "Straightened 1 edge.", "Straightened {n} edges.") + (ctx.state._mapsWizard ? "" : " " + t("Save Layout keeps it; Revert takes it back.")));
      }}, t("Straighten edges"));

      right.appendChild(el("div",{style:"display:flex;gap:10px;flex-wrap:wrap;margin-top:8px"},[
        startBtn, undoPt, finishBtn, clearBtn, straightBtn, _toolOk("barriers") ? encloseBtn : null,
      ]));
      right.appendChild(el("div",{"data-room-snap":"hint", style:"margin-top:6px;font-size:12px;color:#94a3b8"},
        t("A corner you click near another room's corner or edge lands on it. Hold Alt to place it exactly where you click.")));
      // Rooms on this plan drawn over each other (the report's own check), in metres: needs the plan's scale.
      {
        const tf = _wallTx();
        const roomsM = tf ? Object.fromEntries(Object.entries(ctx.state.maps._draftRoomBounds || {})
          .filter(([, b]) => b && b.type === "poly" && Array.isArray(b.points) && b.points.length >= 3)
          .map(([room, b]) => [room, b.points.map(p => mapFracToMetres(tf, p[0], p[1]).map(v => Math.round(v * 1000) / 1000))])) : {};
        right.appendChild(_overlapNote(ctx, roomsM, t("Redraw one of them so the two only meet at the wall.")));
      }
      // A scanned plan: corners land on the scanned wall ends, and (the lesser option) a scanned room's own outline
      // can be taken for the room chosen. A drawn room comes first; this only saves the clicks.
      if(ROUGH && ROUGH.hasScanRooms(map)){
        const picking = !!ctx.state.maps._scanPick && !!ctx.state.maps._selectedRoom && !ctx.state.maps._drawing;
        if(!picking) ctx.state.maps._scanPick = false;
        right.appendChild(el("div",{"data-scan-rooms":"line", style:"display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:12px;color:#94a3b8"},[
          el("span",{}, picking ? t("Click inside the scanned room that is {room}.", { room: ctx.state.maps._selectedRoom }) : t("Corners you click near a scanned wall end land on it.")),
          ctx.state.maps._selectedRoom && !ctx.state.maps._drawing ? el("button",{class:"btn inline", "data-scan-rooms":"use", style:"font-size:11px;padding:2px 10px", onclick:()=>{
            ctx.state.maps._scanPick = !picking; renderTools();
          }}, picking ? t("Cancel") : t("Use a scanned outline instead")) : null,
        ]));
        // A plan from another app's file (rough_plan.js "file"): the outline the file names after the room chosen (an
        // Easy Floorplan room linked to that Home Assistant area, or a room named as it), taken in one press.
        const room = ctx.state.maps._selectedRoom;
        const named = room && !ctx.state.maps._drawing && ROUGH.scanRoomNamed ? ROUGH.scanRoomNamed(map, room) : null;
        if(named){
          right.appendChild(el("div",{"data-scan-rooms":"named", style:"margin-top:6px"},[
            el("button",{class:"btn inline", "data-scan-rooms":"use-named", style:"font-size:11px;padding:2px 10px", onclick:()=>{
              ctx.state.maps._scanPick = false;
              ctx.state.maps._draftRoomBounds[room] = { type:"poly", points: named.map(p=>[clamp01(p[0]), clamp01(p[1])]) };
              ROUGH.fileRoomNamed(ctx);
              renderAll(); refreshList(); renderTools();
              _wizKeep(ctx);
            }}, t("Use the outline the file gives {room}", { room })),
          ]));
        }
        // A room scan's own label for one of its rooms ("Kitchen") naming the room chosen: that outline offered (2026-12-21).
        const labelled = !named && room && !ctx.state.maps._drawing && ROUGH.scanRoomLabelled ? ROUGH.scanRoomLabelled(map, room) : null;
        if(labelled){
          right.appendChild(el("div",{"data-scan-rooms":"labelled", style:"margin-top:6px"},[
            el("button",{class:"btn inline", "data-scan-rooms":"use-labelled", style:"font-size:11px;padding:2px 10px", onclick:()=>{
              ctx.state.maps._scanPick = false;
              ctx.state.maps._draftRoomBounds[room] = { type:"poly", points: labelled.points.map(p=>[clamp01(p[0]), clamp01(p[1])]) };
              ROUGH.labelUsed(ctx);
              renderAll(); refreshList(); renderTools();
              _wizKeep(ctx);
            }}, t("Use the outline the scan calls {label} for {room}", { label: labelled.label, room })),
          ]));
        }
      }
      // What the plan's file had that was left out, said where the rooms are drawn (rough_plan.js skippedLine).
      { const left = ROUGH && ROUGH.skippedLine ? ROUGH.skippedLine(map) : "";
        if(left) right.appendChild(el("div",{"data-scan-rooms":"skipped", style:"margin-top:6px;font-size:12px;color:#94a3b8"}, left)); }

      const r = ctx.state.maps._selectedRoom;
      if(r){
        const hasPoly = ctx.state.maps._draftRoomBounds && ctx.state.maps._draftRoomBounds[r] && ctx.state.maps._draftRoomBounds[r].type==="poly";
        const hint = hasPoly ? t("Boundary saved. You can re-draw to replace it.") : t("No boundary yet. If a receiver is assigned to this room, you will see a dashed auto-circle until you draw a polygon.");
        right.appendChild(el("div",{class:"muted", style:"margin-top:10px;font-size:12px"}, hint));
        // Tags list for the selected room (LIVE detected + configured-missing)
        const snap = ctx.state.live && ctx.state.live.snapshot;
        const liveTags = (snap && Array.isArray(snap.tags)) ? snap.tags.filter(t => t && t.room === r && !t.missing) : [];
        const missing = (snap && snap.room_tag_map_missing && snap.room_tag_map_missing[r]) ? snap.room_tag_map_missing[r] : [];

        const tagBox = el("div", { style: "margin-top:10px" });
        tagBox.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:4px" }, t("Tags in this room (live):")));

        if (liveTags.length) {
          const list = el("div", { class: "list" });
          for (const t of liveTags) {
            const item = el("div", { class: "item" });
            const tw = el("div", { style: "display:flex;flex-direction:column;gap:2px;flex:1" });
            tw.appendChild(el("span", {}, String(t.name || t.entity_id)));
            tw.appendChild(el("span", { class: "muted" }, `${t.entity_id} • ${t.state}`));
            item.appendChild(tw);
            list.appendChild(item);
          }
          tagBox.appendChild(list);
        } else {
          tagBox.appendChild(el("div", { class: "muted", style: "font-size:12px" }, t("No live tags detected for this room.")));
        }

        if (missing && missing.length) {
          tagBox.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-top:6px" }, t("Configured (missing): {n}", { n: missing.length })));
        }

        right.appendChild(tagBox);

      }

      // --- Polygon Layers ---
      const polyEntries = Object.entries(ctx.state.maps._draftRoomBounds || {}).filter(([,b]) => b && b.type === "poly");
      if(polyEntries.length){
        const layersDiv = el("div",{style:"margin-top:14px"});
        layersDiv.appendChild(el("div",{class:"muted",style:"font-size:12px;font-weight:600;margin-bottom:6px"},t("Polygon layers ({n})", { n: polyEntries.length })));
        for(const [room, b] of polyEntries){
          const isOrphan = !allRooms.includes(room), nPts = (b.points||[]).length;
          const c = roomColor(room);
          const delBtn = el("button",{class:"btn tiny"},t("Delete"));
          delBtn.addEventListener("click", ()=>{
            delete ctx.state.maps._draftRoomBounds[room];
            renderAll(); refreshList(); renderTools();
          });
          const row = el("div",{style:"display:flex;align-items:center;gap:6px;padding:5px 8px;border:1px solid #1b3526;border-radius:6px;background:#0a150e;margin-bottom:4px"},[
            el("span",{style:`width:10px;height:10px;border-radius:50%;background:${c};flex-shrink:0`}),
            el("div",{style:"flex:1"},[
              el("div",{style:`font-size:12px;font-weight:600${isOrphan?";color:#f59e0b":""}`},room+(isOrphan?" " + t("⚠ orphan"):"")),
              el("div",{class:"muted",style:"font-size:10px"},tn(nPts, "1 point", "{n} points") + (isOrphan ? " · " + t("not in room registry") : "")),
            ]),
            delBtn,
          ]);
          layersDiv.appendChild(row);
        }
        right.appendChild(layersDiv);
      }
    }

    // ── Measure tool panel (two-measurement aspect ratio validation) ─────
    if (ctx.state.maps._mode === "measure") {
      const mPanel = el("div",{style:"margin-top:10px;padding:10px;border:1px solid #1e4976;border-radius:8px;background:#0a1a2a"});
      const mPts = ctx.state.maps._measurePts || [];
      const imgW = map.image?.width || 800;
      const imgH = map.image?.height || 600;
      const cal = map.calibration || {};
      if (!ctx.state.maps._measurements) ctx.state.maps._measurements = [];
      const meas = ctx.state.maps._measurements;
      // Feet and inches with the switch on: the number typed is feet, every length said in feet; stored in metres.
      const _ft = PM.feetOn(ctx), _len1 = (v) => (_ft ? PM.feetText(v) : `${v.toFixed(1)}m`);

      mPanel.appendChild(el("div",{style:"font-weight:700;font-size:13px;color:#7dd3fc;margin-bottom:6px"},
        t("\ud83d\udccf Reference Distance Calibration")));
      mPanel.appendChild(el("div",{class:"muted",style:"font-size:11px;margin-bottom:8px;line-height:1.5"},
        t("Two measurements at different angles are required to verify the map's aspect ratio. Click two points, enter the real distance, then repeat at a different angle.")));

      // Current measurement progress
      const needed = 2 - meas.length;
      if (needed > 0) {
        mPanel.appendChild(el("div",{style:"font-size:11px;color:#f59e0b;margin-bottom:6px;font-weight:600"},
          t("Measurement {n} of 2", { n: meas.length + 1 })));
      }

      if (mPts.length === 0) {
        mPanel.appendChild(el("div",{style:"color:#94a3b8;font-size:12px"}, t("Click the first point on the map\u2026")));
      } else if (mPts.length === 1) {
        mPanel.appendChild(el("div",{style:"color:#7dd3fc;font-size:12px"}, t("Point 1 set. Now click the second point…")));
      } else if (mPts.length >= 2) {
        const dx_px = (mPts[1][0] - mPts[0][0]) * imgW;
        const dy_px = (mPts[1][1] - mPts[0][1]) * imgH;
        const dist_px = Math.sqrt(dx_px * dx_px + dy_px * dy_px);
        const angle_deg = Math.round(Math.atan2(Math.abs(dy_px), Math.abs(dx_px)) * 180 / Math.PI);

        mPanel.appendChild(el("div",{style:"color:#52b788;font-size:12px;margin-bottom:4px"},
          t("Two points selected — {px}px at {deg}°", { px: dist_px.toFixed(1), deg: angle_deg })));

        const inputRow = el("div",{style:"display:flex;align-items:center;gap:8px;flex-wrap:wrap"});
        const distInput = document.createElement("input");
        // Feet (review 2026-11-11): a text field read by the server's length reader with the feet switch, as the
        // one-length screen reads it (88' 10", 13.5, 4.2 m); off, the number field exactly as it was.
        if (_ft) { distInput.type = "text"; distInput.setAttribute("data-measure-length", ""); }
        else { distInput.type = "number"; distInput.min = "0.1"; distInput.max = "500"; distInput.step = "0.1"; }
        distInput.placeholder = _ft ? t("13' 9\", 13.5 or 4.2 m") : t("metres");
        distInput.style.cssText = "width:100px;padding:4px 8px;border:1px solid #2d4a38;border-radius:4px;background:#1b3526;color:#e2e8f0;font-size:12px";
        inputRow.appendChild(el("span",{style:"font-size:11px;color:#94a3b8"},t("Real distance:")));
        inputRow.appendChild(distInput);
        if (!_ft) inputRow.appendChild(el("span",{style:"font-size:11px;color:#94a3b8"},"m"));

        const addBtn = el("button",{class:"btn inline",style:"font-size:11px;padding:4px 12px;color:#7dd3fc;border-color:#1e4976"},
          meas.length === 0 ? t("Add 1st Measurement") : t("Add 2nd Measurement"));
        addBtn.addEventListener("click", async () => {
          let realDist;
          if (_ft) {
            // What the server reads it as (padspan_ha/maps_scale_measure's preview: no write), said, nonsense refused.
            let pv = null;
            try { pv = await ctx.actions.callWS({ type: "padspan_ha/maps_scale_measure", map_id: map.id, measures: [{ text: String(distInput.value || "").slice(0, 40) }] }); } catch (_) { pv = null; }
            const m0 = pv && Array.isArray(pv.metres) ? pv.metres[0] : null;
            if (!pv || pv.invalid || !(m0 >= 0.05 && m0 <= 1000)) { ctx.toast((pv && pv.invalid) || t("Type a length such as 13' 9\", 13.5 or 4.2 m."), true); return; }
            realDist = Math.round(m0 * 10000) / 10000;
            const unit = { feet: t("feet"), metres: t("metres"), millimetres: t("millimetres"), centimetres: t("centimetres") }[(pv.assumed || [])[0]];
            ctx.state.maps._measRead = unit ? t("{typed} read as {len} ({m} m), a bare number in {unit}.", { typed: distInput.value, len: PM.feetText(realDist), m: realDist.toFixed(2), unit })
              : t("{typed} read as {len} ({m} m).", { typed: distInput.value, len: PM.feetText(realDist), m: realDist.toFixed(2) });
          } else realDist = parseFloat(distInput.value);
          if (!realDist || realDist <= 0) { ctx.toast(t("Enter a valid distance")); return; }
          const ppm = dist_px / realDist;
          meas.push({
            p1: [mPts[0][0], mPts[0][1]], p2: [mPts[1][0], mPts[1][1]],
            dist_px, distance_m: realDist, px_per_meter: ppm, angle_deg,
          });
          ctx.state.maps._measurePts = [];
          renderAll(); renderTools();
        });
        inputRow.appendChild(addBtn);
        mPanel.appendChild(inputRow);
      }

      // Show collected measurements
      if (meas.length > 0) {
        const measDiv = el("div",{style:"margin-top:8px;border-top:1px solid #1e3a4a;padding-top:8px"});
        for (let i = 0; i < meas.length; i++) {
          const m2 = meas[i];
          measDiv.appendChild(el("div",{style:"font-size:11px;color:#7dd3fc;margin-bottom:2px"},
            t("#{i}: {len} → {ppm} px/m at {deg}°", { i: i+1, len: _ft ? PM.feetText(m2.distance_m) : `${m2.distance_m}m`, ppm: m2.px_per_meter.toFixed(1), deg: m2.angle_deg })));
        }
        if (_ft && ctx.state.maps._measRead) measDiv.appendChild(el("div",{"data-measure-read":"", style:"font-size:11px;color:#a7f3d0;margin-bottom:2px"}, ctx.state.maps._measRead));
        mPanel.appendChild(measDiv);
      }

      // When 2 measurements collected — show analysis + apply
      if (meas.length >= 2) {
        const ppm1 = meas[0].px_per_meter;
        const ppm2 = meas[1].px_per_meter;
        const avgPpm = (ppm1 + ppm2) / 2;
        const diff = Math.abs(ppm1 - ppm2);
        const diffPct = (diff / avgPpm * 100);
        const angleDiff = Math.abs(meas[0].angle_deg - meas[1].angle_deg);

        const analysisDiv = el("div",{style:"margin-top:8px;padding:8px;border-radius:6px"});

        if (angleDiff < 15) {
          analysisDiv.style.background = "rgba(245,158,11,.08)";
          analysisDiv.style.border = "1px solid #f59e0b33";
          analysisDiv.appendChild(el("div",{style:"font-size:11px;color:#fbbf24;font-weight:600"},
            t("⚠ Measurements are at similar angles ({a}° vs {b}°). For best results, measure at different orientations (e.g., one horizontal, one more vertical).", { a: meas[0].angle_deg, b: meas[1].angle_deg })));
        }

        if (diffPct <= 10) {
          analysisDiv.style.background = analysisDiv.style.background || "rgba(82,183,136,.08)";
          analysisDiv.style.border = analysisDiv.style.border || "1px solid #52b78833";
          analysisDiv.appendChild(el("div",{style:"font-size:12px;color:#52b788;font-weight:700;margin-bottom:4px"},
            t("✅ Aspect ratio OK — {pct}% difference", { pct: diffPct.toFixed(1) })));
          analysisDiv.appendChild(el("div",{style:"font-size:11px;color:#94a3b8"},
            t("Scale: {ppm} px/m (avg of {a} and {b}). Map width = {w}, height = {h}", { ppm: avgPpm.toFixed(1), a: ppm1.toFixed(1), b: ppm2.toFixed(1), w: _len1(imgW/avgPpm), h: _len1(imgH/avgPpm) })));
        } else {
          analysisDiv.style.background = "rgba(248,113,113,.08)";
          analysisDiv.style.border = "1px solid #f8717133";
          analysisDiv.appendChild(el("div",{style:"font-size:12px;color:#f87171;font-weight:700;margin-bottom:4px"},
            t("⚠ Map appears stretched — {pct}% scale difference", { pct: diffPct.toFixed(1) })));
          analysisDiv.appendChild(el("div",{style:"font-size:11px;color:#94a3b8"},
            t("Measurement 1: {a} px/m at {da}°. Measurement 2: {b} px/m at {db}°. Average: {ppm} px/m", { a: ppm1.toFixed(1), da: meas[0].angle_deg, b: ppm2.toFixed(1), db: meas[1].angle_deg, ppm: avgPpm.toFixed(1) })));
          analysisDiv.appendChild(el("div",{style:"font-size:10px;color:#fca5a5;margin-top:4px"},
            t("The floor plan image may have non-uniform scaling. Consider re-exporting the image with correct proportions.")));
        }
        mPanel.appendChild(analysisDiv);

        // Pre-compute dimensions for the button label (same formula as inside the click handler)
        const _preview_x_m = Math.round((imgW / avgPpm) * 10000) / 10000;
        const _preview_y_m = Math.round((imgH / avgPpm) * 10000) / 10000;

        // Save button — prominent green to make it clear this is the save action
        const applyBtn = el("button",{class:"btn save-pulse",style:"margin-top:12px;width:100%;padding:12px;font-size:15px;background:#1a3a0a;border:2px solid #52b788;color:#a7f3d0;font-weight:800;border-radius:8px;cursor:pointer"},
          t("💾  Save Scale: {ppm} px/m → {w} × {h}", { ppm: avgPpm.toFixed(1), w: _len1(_preview_x_m), h: _len1(_preview_y_m) }));
        applyBtn.addEventListener("click", async () => {
          applyBtn.disabled = true; applyBtn.textContent = t("Saving\u2026");
          const ppm = Math.round(avgPpm * 100) / 100;
          const fl = map.floor_id || "main";

          // Compute transform directly and save to fabric (authority)
          const scale_x_m = Math.round((imgW / ppm) * 10000) / 10000;
          const scale_y_m = Math.round((imgH / ppm) * 10000) / 10000;
          // NO origin and NO rotation, deliberately, for the same reason as
          // shear below. This measures how BIG the map is; it does not measure
          // where the map is or which way it faces. The three of them used to
          // be derived from the stack here — `(0,0)` if the map carried the
          // master flag, `x_offset * scale_x_m` otherwise, rotation off the
          // alignment — which was this panel reading the OTHER copy of the
          // placement and writing it back into this one. The stack is derived
          // from this record now, so there is no other copy to read, and the
          // writer's rule already keeps the stored pose for a payload that does
          // not state one.
          const transform = {
            scale_x_m, scale_y_m,
            // NO shear_rad, deliberately. A placement field is changed only by
            // a payload that STATES it, and a scale re-measure does not
            // measure the lean — so this says nothing about it and the store
            // keeps the one on disk.
            //
            // `shear_rad: Number(_savedTx.shear_rad) || 0` was worse than
            // saying nothing twice over. `|| 0` turns "this panel has no
            // cached record for that map" into an explicit "square", which is
            // the straightening the backend rule exists to stop, said out
            // loud so the backend obeys it. And when the panel DOES hold a
            // record it may be stale — a Point Align writes σ that this tab
            // does not see until its next refresh — so restating it puts the
            // old lean back on a map that has since been realigned.
            floor_id: fl,
            reference_measurements: meas.map(m2 => ({
              p1: [m2.p1[0], m2.p1[1]], p2: [m2.p2[0], m2.p2[1]],
              distance_m: m2.distance_m, px_per_meter: Math.round(m2.px_per_meter * 100) / 100,
              angle_deg: m2.angle_deg, date: new Date().toISOString().slice(0, 10),
            })),
          };
          try {
            // Save transform directly to fabric — fabric is the sole authority
            const _txResult = await ctx.actions.callWS({ type: "padspan_ha/fabric_map_transform_set", map_id: map.id, transform });
            ctx.toast(t("Scale saved: {w} × {h} ({ppm} px/m)", { w: _len1(scale_x_m), h: _len1(scale_y_m), ppm }));
            ctx.state.maps._measurePts = [];
            ctx.state.maps._measurements = [];
            await ctx.actions.mapsRefresh();
            // "Current layout scale" reads the model's placement: read it again, as the one-length screen's save does
            // (review 2026-11-11, item 12: it kept the old size until a reload).
            if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
          } catch(e) {
            ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }));
            applyBtn.disabled = false; applyBtn.textContent = t("Apply Scale");
          }
        });
        mPanel.appendChild(applyBtn);
      }

      // Current scale from fabric transform
      const _fabTx = (ctx.state.model?.map_transforms || {})[map.id];
      if (_fabTx && _fabTx.scale_x_m) {
        mPanel.appendChild(el("div",{style:"font-size:11px;color:#52b788;margin-top:8px"},
          t("Current layout scale: {w} × {h}", { w: _len1(_fabTx.scale_x_m), h: _len1(_fabTx.scale_y_m) })));
        mPanel.appendChild(el("div",{style:"font-size:10px;color:#64748b;margin-top:2px"},
          t("World origin: ({x}, {y})m — locked; display edits never move it", { x: (_fabTx.origin_x_m||0).toFixed(2), y: (_fabTx.origin_y_m||0).toFixed(2) })));
        // No "Re-anchor origin" button: it sent only the map id, which the
        // backend treats as a no-op (there is no stack placement left to anchor
        // to), and still toasted "Re-anchored". Placement edits go through the
        // align editor, which sends the new pose.
      } else if (cal.px_per_meter) {
        mPanel.appendChild(el("div",{style:"font-size:11px;color:#f59e0b;margin-top:8px"},
          t("Legacy map scale: {ppm} px/m (not in the layout yet)", { ppm: cal.px_per_meter.toFixed(1) })));
      }
      const resetBtn = el("button",{class:"btn inline",style:"font-size:10px;padding:2px 8px;margin-top:6px;color:#94a3b8"}, t("Start Over"));
      resetBtn.addEventListener("click", () => { ctx.state.maps._measurePts = []; ctx.state.maps._measurements = []; renderAll(); renderTools(); });
      mPanel.appendChild(resetBtn);

      right.appendChild(mPanel);
      // Auto-scroll to make measure panel visible
      setTimeout(() => mPanel.scrollIntoView({ behavior: "smooth", block: "nearest" }), 50);
    }

    right.appendChild(saveRow);
  };

  // --- Interactions on the stage ---
  stage.addEventListener("dblclick", (ev)=>{
    if(ctx.state.maps._mode==="receivers"){
      const rect = overlay.getBoundingClientRect();
      const x = (ev.clientX - rect.left) / rect.width;
      const y = (ev.clientY - rect.top) / rect.height;
      const id = `rx_${Date.now().toString(16)}`;
      ctx.state.maps._draftReceivers.push({id, label:`Receiver ${ctx.state.maps._draftReceivers.length+1}`, x: clamp01(x), y: clamp01(y), room:""});
      ctx.state.maps._selectedRxId = id;
      renderAll(); refreshList(); renderTools();
      return;
    }
    // rooms mode: dblclick finishes if currently drawing
    if(ctx.state.maps._mode==="rooms" && ctx.state.maps._drawing){
      const d = ctx.state.maps._drawing;
      // The double-click's own two clicks each put a corner down on the same spot: one corner, not two.
      const same = (a, b) => Math.abs(a[0] - b[0]) < 0.004 && Math.abs(a[1] - b[1]) < 0.004;
      while(d.points.length > 1 && same(d.points[d.points.length - 1], d.points[d.points.length - 2])) d.points.pop();
      if(d.points.length >= 3){
        ctx.state.maps._draftRoomBounds[d.room] = { type:"poly", points: d.points.map(p=>[clamp01(p[0]), clamp01(p[1])]) };
      }
      ctx.state.maps._drawing = null;
      renderAll(); refreshList(); renderTools();
      _wizKeep(ctx);
    }
    // sub-zones mode: dblclick finishes the sub-zone — into its own store, in metres
    if(ctx.state.maps._mode==="subzones" && (ctx.state.maps._szDrawing || []).length){
      const pts = ctx.state.maps._szDrawing.slice();
      ctx.state.maps._szDrawing = null;
      if(pts.length >= 3){
        const name = String(ctx.state.maps._szName || "").trim() || `Sub-zone ${_szHere().length + 1}`;
        ctx.state.maps._szName = "";
        _szAdd(name, pts);
      }
      renderAll(); renderTools();
      return;
    }
    // barriers mode: dblclick finishes the wall — into the fabric, in metres
    if(ctx.state.maps._mode==="barriers" && ctx.state.maps._drawing){
      const d = ctx.state.maps._drawing;
      const pts = d.points.slice();
      ctx.state.maps._drawing = null;
      if(pts.length >= 2){
        const mat = ctx.state.maps._barrierMaterial || "metal";
        _placeWall(`Wall ${_fabricWallsHere().length + 1}`, mat, _attenFor(mat), pts)
          .then(id => { if (id) ctx.state.maps._selectedBarrierId = id; renderAll(); renderTools(); });
      }
      renderAll(); renderTools();
    }
  });

  stage.addEventListener("click", (ev)=>{
    // Door/window marking: two clicks, each snapped onto the wall being
    // marked (never onto raw cursor position — a door's endpoints must lie
    // exactly on the line it is carved from).
    if(ctx.state.maps._doorMarkBarrierId){
      const bar = _fabricWallsHere().find(b => b.id === ctx.state.maps._doorMarkBarrierId);
      if(!bar){ ctx.state.maps._doorMarkBarrierId = null; ctx.state.maps._doorMarkPts = null; return; }
      const rect = overlay.getBoundingClientRect();
      const x = clamp01((ev.clientX - rect.left) / rect.width);
      const y = clamp01((ev.clientY - rect.top) / rect.height);
      const snapped = nearestPointOnPolyline(bar.points, x, y);
      if(!snapped) return;
      if(!ctx.state.maps._doorMarkPts) ctx.state.maps._doorMarkPts = [];
      if(ctx.state.maps._doorMarkPts.length < 2) ctx.state.maps._doorMarkPts.push(snapped);
      renderAll(); renderTools();
      return;
    }
    // Open edge: the tap snaps to the nearest saved room edge and marks it open.
    if(ctx.state.maps._mode==="barriers" && ctx.state.maps._openEdgeTap){
      const rect = overlay.getBoundingClientRect();
      _openEdgeTap(clamp01((ev.clientX - rect.left) / rect.width), clamp01((ev.clientY - rect.top) / rect.height))
        .then(()=>{ renderAll(); renderTools(); });
      return;
    }
    // Measure mode: collect 2 points (minimal DOM update, no full re-render)
    if(ctx.state.maps._mode==="measure"){
      const rect = overlay.getBoundingClientRect();
      const x = (ev.clientX - rect.left) / rect.width;
      const y = (ev.clientY - rect.top) / rect.height;
      if (!ctx.state.maps._measurePts) ctx.state.maps._measurePts = [];
      if (ctx.state.maps._measurePts.length < 2) {
        ctx.state.maps._measurePts.push([x, y]);
        // Add dot directly to SVG without full re-render
        const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        dot.setAttribute("cx", x); dot.setAttribute("cy", y);
        dot.setAttribute("r", "0.008"); dot.setAttribute("fill", "#60a5fa");
        dot.setAttribute("stroke", "white"); dot.setAttribute("stroke-width", "0.002");
        dot.style.pointerEvents = "none";
        svg.appendChild(dot);
        if (ctx.state.maps._measurePts.length === 2) {
          const p = ctx.state.maps._measurePts;
          const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
          line.setAttribute("x1", p[0][0]); line.setAttribute("y1", p[0][1]);
          line.setAttribute("x2", p[1][0]); line.setAttribute("y2", p[1][1]);
          line.setAttribute("stroke", "#60a5fa"); line.setAttribute("stroke-width", "0.003");
          line.setAttribute("stroke-dasharray", "0.01 0.005");
          line.style.pointerEvents = "none";
          svg.appendChild(line);
          // Only rebuild tools panel when both points placed (to show distance input)
          renderTools();
        }
      }
      return;
    }
    if(ctx.state.maps._mode==="subzones"){
      if(!_szOn()) return;
      const rect = overlay.getBoundingClientRect();
      if(ctx.state.maps._rdPlacing || ctx.state.maps._rdAim){
        _rdClick((ev.clientX - rect.left) / rect.width, (ev.clientY - rect.top) / rect.height);
        renderAll(); renderTools();
        return;
      }
      (ctx.state.maps._szDrawing ||= []).push([clamp01((ev.clientX - rect.left) / rect.width), clamp01((ev.clientY - rect.top) / rect.height)]);
      renderAll(); renderTools();
      return;
    }
    if(ctx.state.maps._mode!=="rooms" && ctx.state.maps._mode!=="barriers") return;
    // ignore marker clicks (they stopPropagation already, but defensive)
    if(ev.target && ev.target.classList && ev.target.classList.contains("marker")) return;
    if(ctx.state.maps._scanPick && !(ROUGH && ROUGH.hasScanRooms(map))) ctx.state.maps._scanPick = false;   // another plan was opened
    if(ctx.state.maps._mode==="rooms" && ctx.state.maps._scanPick && !ctx.state.maps._drawing && ctx.state.maps._selectedRoom){
      // "Use a scanned outline": the scanned room clicked in becomes the chosen room's outline, to keep or redraw.
      const rect = overlay.getBoundingClientRect();
      const pts = ROUGH && ROUGH.scanRoomAt(map, (ev.clientX - rect.left) / rect.width, (ev.clientY - rect.top) / rect.height);
      if(!pts){ ctx.toast(t("Click inside one of the scanned rooms."), true); return; }
      ctx.state.maps._scanPick = false;
      ctx.state.maps._draftRoomBounds[ctx.state.maps._selectedRoom] = { type:"poly", points: pts.map(p=>[clamp01(p[0]), clamp01(p[1])]) };
      ROUGH.scanCounted(ctx, "scan_room_used");
      renderAll(); refreshList(); renderTools();
      _wizKeep(ctx);
      return;
    }
    if(ctx.state.maps._mode==="rooms"){
      if(!ctx.state.maps._drawing){
        if(!ctx.state.maps._selectedRoom){
          // Said, not silent (2026-11-15): a click on the plan before a room is chosen did nothing at all.
          if(ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("wizard_draw:no_room");
          ctx.toast(ctx.state._mapsWizard ? t("Choose a room first: press its name above the plan.") : t("Choose a room first, in the list under the plan."), true);
          return;
        }
        ctx.state.maps._drawing = { room: ctx.state.maps._selectedRoom, points: [] };
      }
    } else if(ctx.state.maps._mode==="barriers"){
      if(!ctx.state.maps._drawing){
        ctx.state.maps._drawing = { barrier: true, points: [] };
      }
    }
    const rect = overlay.getBoundingClientRect();
    const x = (ev.clientX - rect.left) / rect.width;
    const y = (ev.clientY - rect.top) / rect.height;
    // On a scanned plan a room's corner clicked close to a scanned wall end lands on it (rough_plan.scanCorner); else
    // on another room's corner, edge or the grid (_roomSnap). Alt held: exactly where clicked.
    const snapping = ctx.state.maps._mode==="rooms" && !ev.altKey;
    const onScan = snapping && ROUGH ? ROUGH.scanCorner(map, x, y) : null;
    if(onScan) ROUGH.scanCounted(ctx, "scan_snap");
    ctx.state.maps._drawing.points.push(onScan || (snapping ? _roomSnap(x, y, ctx.state.maps._drawing.room) : [clamp01(x), clamp01(y)]));
    renderAll(); renderTools();
  });

  // Initial render
  renderAll();
  refreshList();
  renderTools();

  // ── Trim Image Panel ────────────────────────────────────────────────────
  // Lets user crop the uploaded image in-place. Drag on the preview to select
  // a region; Apply Trim re-renders the cropped area as a new PNG and replaces
  // the map image on the backend. Receiver/room coordinates are remapped by
  // the backend's crop transform to stay aligned with the trimmed image.
  const trimPanel = el("div",{style:"display:none;margin-top:10px"});
  const trimStatus = el("div",{class:"mono",style:"font-size:12px;margin-top:6px"}, "\u2014");

  let _trimCrop = null;
  let _trimImgW = 0, _trimImgH = 0, _trimDrag = false;
  let _tdx0=0,_tdy0=0,_tdx1=0,_tdy1=0;

  const trimWrap   = el("div",{style:"position:relative;display:inline-block;max-width:100%;border:1px solid #253e2e;border-radius:6px;overflow:hidden"});
  const trimImg    = document.createElement("img");
  trimImg.style.cssText = "display:block;max-width:100%;max-height:320px";
  const trimCanvas = document.createElement("canvas");
  trimCanvas.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;cursor:crosshair";
  const trimInfo   = el("div",{class:"muted",style:"font-size:11px;margin-top:5px"}, "");
  const trimClearBtn = el("button",{class:"btn tiny",style:"margin-top:6px"}, t("Reset Selection"));

  function _tcFrac(cx,cy){ const r=trimCanvas.getBoundingClientRect(); return [Math.max(0,Math.min(1,(cx-r.left)/r.width)),Math.max(0,Math.min(1,(cy-r.top)/r.height))]; }
  function _drawTrimOverlay(){
    const cw=trimCanvas.width, ch=trimCanvas.height;
    if(!cw||!ch) return;
    const g2=trimCanvas.getContext("2d");
    g2.clearRect(0,0,cw,ch);
    if(_trimCrop){
      const {fx0,fy0,fx1,fy1}=_trimCrop;
      const px0=fx0*cw, py0=fy0*ch, pw=(fx1-fx0)*cw, ph=(fy1-fy0)*ch;
      g2.fillStyle="rgba(0,0,0,0.52)"; g2.fillRect(0,0,cw,ch);
      g2.clearRect(px0,py0,pw,ph);
      g2.strokeStyle="#52b788"; g2.lineWidth=Math.max(1,cw/400); g2.strokeRect(px0,py0,pw,ph);
      const hs=Math.max(4,cw/100); g2.fillStyle="#52b788";
      for(const [hx,hy] of [[px0,py0],[px0+pw,py0],[px0,py0+ph],[px0+pw,py0+ph]])
        g2.fillRect(hx-hs/2,hy-hs/2,hs,hs);
      trimInfo.textContent=t("Keep: {w}×{h} px  (original: {ow}×{oh}) — drag to adjust", { w: Math.round(_trimImgW*(fx1-fx0)), h: Math.round(_trimImgH*(fy1-fy0)), ow: _trimImgW, oh: _trimImgH });
    } else {
      trimInfo.textContent=t("Full image: {w}×{h} px — drag to select region to keep", { w: _trimImgW, h: _trimImgH });
    }
  }
  function _updateTrimCrop(){
    const fx0=Math.min(_tdx0,_tdx1), fy0=Math.min(_tdy0,_tdy1);
    const fx1=Math.max(_tdx0,_tdx1), fy1=Math.max(_tdy0,_tdy1);
    _trimCrop=(fx1-fx0>0.015&&fy1-fy0>0.015)?{fx0,fy0,fx1,fy1}:null;
    _drawTrimOverlay();
  }
  trimCanvas.addEventListener("mousedown",  e=>{ _trimDrag=true;  [_tdx0,_tdy0]=_tcFrac(e.clientX,e.clientY); _tdx1=_tdx0;_tdy1=_tdy0; e.preventDefault(); });
  trimCanvas.addEventListener("mousemove",  e=>{ if(!_trimDrag)return; [_tdx1,_tdy1]=_tcFrac(e.clientX,e.clientY); _updateTrimCrop(); });
  trimCanvas.addEventListener("mouseup",    ()=>{ _trimDrag=false; });
  trimCanvas.addEventListener("mouseleave", ()=>{ _trimDrag=false; });
  trimCanvas.addEventListener("touchstart", e=>{ const t=e.touches[0]; _trimDrag=true; [_tdx0,_tdy0]=_tcFrac(t.clientX,t.clientY); _tdx1=_tdx0;_tdy1=_tdy0; e.preventDefault(); },{passive:false});
  trimCanvas.addEventListener("touchmove",  e=>{ if(!_trimDrag)return; const t=e.touches[0]; [_tdx1,_tdy1]=_tcFrac(t.clientX,t.clientY); _updateTrimCrop(); e.preventDefault(); },{passive:false});
  trimCanvas.addEventListener("touchend",   ()=>{ _trimDrag=false; });
  trimClearBtn.addEventListener("click", ()=>{ _trimCrop=null; _drawTrimOverlay(); });

  // Use trimImg itself to size the canvas — avoids a second image load and the
  // CORS-cache split that happened when a separate tmpImg loaded the same URL.
  trimImg.crossOrigin = "anonymous";
  trimImg.onload = ()=>{
    _trimImgW = trimImg.naturalWidth; _trimImgH = trimImg.naturalHeight;
    const cs = Math.min(1, 1600/Math.max(_trimImgW,_trimImgH));
    trimCanvas.width  = Math.round(_trimImgW*cs);
    trimCanvas.height = Math.round(_trimImgH*cs);
    _trimCrop = null; _drawTrimOverlay();
  };
  // If already cached and decoded, fire onload manually
  if(trimImg.complete && trimImg.naturalWidth) trimImg.onload();
  trimImg.src = url || "";
  trimWrap.appendChild(trimImg);
  trimWrap.appendChild(trimCanvas);

  const trimApplyBtn = el("button",{class:"btn inline", onclick: async ()=>{
    if(!_trimCrop){ trimStatus.textContent=t("Drag on the image to select the region to keep first."); return; }
    trimStatus.textContent=t("Processing\u2026");
    try{
      const res = await _preparePngFromUrl(url, 1600, _trimCrop);
      trimStatus.textContent=t("Uploading… ({w}×{h})", { w: res.width, h: res.height });
      await ctx.actions.mapsReplaceImage({
        map_id: map.id,
        width: res.width,
        height: res.height,
        png_base64: res.pngBase64,
        crop: _trimCrop,
      });
      // Reset draft state so edit reloads from fresh map data
      ctx.state.maps._draftMapId = null;
      trimStatus.textContent=t("Trim applied \u2714");
      trimPanel.style.display="none";
      ctx.actions.renderRooms();
    }catch(e){
      trimStatus.textContent=t("Failed: {why}", { why: ctx.helpers.errorText ? ctx.helpers.errorText(e) : (e?.message || e?.code || String(e)) });
    }
  }}, t("Apply Trim"));

  const trimCancelBtn = el("button",{class:"btn inline", onclick:()=>{ trimPanel.style.display="none"; }}, t("Cancel"));

  trimPanel.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:6px"},t("Drag to select the region to keep, then click Apply Trim:")));
  trimPanel.appendChild(trimWrap);
  trimPanel.appendChild(trimClearBtn);
  trimPanel.appendChild(trimInfo);
  trimPanel.appendChild(el("div",{style:"display:flex;gap:8px;flex-wrap:wrap;margin-top:8px"},[trimApplyBtn, trimCancelBtn]));
  trimPanel.appendChild(trimStatus);

  // "Trim" toggle button in the title bar
  const trimToggleBtn = el("button",{class:"btn inline", onclick:()=>{
    trimPanel.style.display = trimPanel.style.display==="none" ? "" : "none";
    trimStatus.textContent="\u2014";
  }}, t("Trim Image"));

  // Insert Trim button into the existing title row buttons (direct reference — no fragile querySelector)
  if (!_focused && ctx.hass?.user?.is_admin !== false) titleBtns.insertBefore(trimToggleBtn, titleBtns.firstChild);

  // ── Rotate Image Panel ─────────────────────────────────────────────────
  // Bakes rotation directly into the image file (not a CSS transform) so all
  // downstream code sees a pre-rotated image. Disabled once the map has
  // tie-ins — rotating a map somebody has recorded constraints against would
  // invalidate them.
  // Receiver and room-boundary coordinates are remapped through the same
  // rotation matrix so they stay aligned with the rotated image.
  const _stk = map.stack || {};
  const _hasStackTieIns = Array.isArray(_stk.tie_ins) && _stk.tie_ins.length > 0;
  const _canRotate = !_hasStackTieIns;

  const rotatePanel = el("div",{style:"display:none;margin-top:10px"});
  if(!_focused && _canRotate && url && ctx.hass?.user?.is_admin !== false){
    let _rotAngle = 0;
    const rotStatus = el("div",{class:"mono",style:"font-size:12px;margin-top:6px"}, "0°");

    const rotWrap = el("div",{style:"position:relative;display:inline-block;max-width:100%;border:1px solid #253e2e;border-radius:6px;overflow:visible;background:#0a150e;padding:20px"});
    const rotImg = document.createElement("img");
    rotImg.src = url;
    rotImg.style.cssText = "display:block;max-width:100%;max-height:320px;transition:transform 0.3s ease";
    rotWrap.appendChild(rotImg);

    const _updatePreview = () => {
      rotImg.style.transform = `rotate(${_rotAngle}deg)`;
      rotStatus.textContent = `${_rotAngle}°`;
    };

    const rotBtns = el("div",{style:"display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;align-items:center"});
    for(const [label, delta] of [["-90°",-90],["-15°",-15],["-5°",-5],["+5°",5],["+15°",15],["+90°",90]]){
      const b = el("button",{class:"btn tiny"}, label);
      b.addEventListener("click", ()=>{ _rotAngle = ((_rotAngle + delta) % 360 + 360) % 360; _updatePreview(); });
      rotBtns.appendChild(b);
    }
    const resetBtn = el("button",{class:"btn tiny"}, "0°");
    resetBtn.addEventListener("click", ()=>{ _rotAngle = 0; _updatePreview(); });
    rotBtns.appendChild(resetBtn);

    const applyStatus = el("div",{class:"mono",style:"font-size:12px;margin-top:6px"});
    const applyBtn = el("button",{class:"btn inline",style:"margin-top:8px"}, t("Apply Rotation"));
    applyBtn.addEventListener("click", async ()=>{
      if(_rotAngle === 0){ applyStatus.textContent = t("No rotation to apply."); return; }
      applyBtn.disabled = true;
      applyStatus.textContent = t("Rotating image…");
      try {
        const img = await _loadImage(url);
        const sw = img.naturalWidth || img.width;
        const sh = img.naturalHeight || img.height;
        const rad = _rotAngle * Math.PI / 180;
        const absCos = Math.abs(Math.cos(rad));
        const absSin = Math.abs(Math.sin(rad));
        const nw = Math.round(sw * absCos + sh * absSin);
        const nh = Math.round(sw * absSin + sh * absCos);
        const canvas = document.createElement("canvas");
        canvas.width = nw; canvas.height = nh;
        const g = canvas.getContext("2d");
        g.imageSmoothingEnabled = true;
        g.translate(nw/2, nh/2);
        g.rotate(rad);
        g.drawImage(img, -sw/2, -sh/2);
        const blob = await new Promise(r => canvas.toBlob(r, "image/png", 0.92));
        const ab = await blob.arrayBuffer();
        const b64 = _arrayBufferToBase64(ab);

        applyStatus.textContent = t("Uploading rotated image…");

        // The server turns the room outlines and pins with the image (the
        // pixel_op below): there is nothing to remap or save here.
        const _repRes = await ctx.actions.mapsReplaceImage({
          map_id: map.id, png_base64: b64, width: nw, height: nh,
          pixel_op: { deg: _rotAngle, sx: 1, sy: 1 },
        });
        if(_repRes && _repRes.scale_invalidated){
          ctx.toast(t("Map scale could not survive this rotation — re-measure the map (Measure tool)."), true);
        }
        applyStatus.style.color = "#4ade80";
        applyStatus.textContent = t("Rotated {deg}° and saved. Reloading edit…", { deg: _rotAngle });
        _rotAngle = 0;
        // Short delay so the user sees the success message, then refresh
        await new Promise(r => setTimeout(r, 1200));
        await ctx.actions.mapsRefresh();
      } catch(e){
        applyStatus.style.color = "#f87171";
        applyStatus.textContent = t("Failed: {why}", { why: ctx.helpers.errorText ? ctx.helpers.errorText(e) : (e.message || e) });
      }
      applyBtn.disabled = false;
    });

    const rotCancelBtn = el("button",{class:"btn inline", onclick:()=>{ rotatePanel.style.display="none"; _rotAngle=0; _updatePreview(); }}, t("Cancel"));

    rotatePanel.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:6px"},t("Preview rotation, then click Apply to bake it into the image:")));
    if((map.receivers||[]).length || Object.keys(map.room_bounds||{}).length){
      rotatePanel.appendChild(el("div",{style:"font-size:11px;color:#fbbf24;margin-bottom:6px"},t("Receivers and room boundaries will be remapped to match the rotated image.")));
    }
    rotatePanel.appendChild(rotWrap);
    rotatePanel.appendChild(rotBtns);
    rotatePanel.appendChild(rotStatus);
    rotatePanel.appendChild(el("div",{style:"display:flex;gap:8px;flex-wrap:wrap;margin-top:8px"},[applyBtn, rotCancelBtn]));
    rotatePanel.appendChild(applyStatus);

    const rotateToggleBtn = el("button",{class:"btn inline", onclick:()=>{
      rotatePanel.style.display = rotatePanel.style.display==="none" ? "" : "none";
    }}, t("Rotate Image"));
    titleBtns.insertBefore(rotateToggleBtn, titleBtns.firstChild);
  }

  card.appendChild(title);
  // What this plan needs next (Mapping → Edit outside the wizard): painted again after Save Layout.
  const _nextBox = opts && opts.next ? el("div",{"data-next":"box"}) : null;
  const _paintNext = (m)=>{ if(_nextBox){ const n = _nextLine(ctx, m); _nextBox.replaceChildren(...(n ? [n] : [])); } };
  _paintNext(map);
  if(_nextBox) card.appendChild(_nextBox);
  { const n = _focused ? null : _starterNote(ctx, map, true); if (n) card.appendChild(n); }
  // A map restored from a backup that had no picture (maps_store
  // allow_no_image): its rooms, pins and calibration are all here, only the
  // picture is not. The new one is drawn at the stored size, so every
  // fraction on the map keeps pointing at the same spot.
  if(map.image?.missing){
    const picStatus = el("div",{class:"muted",style:"font-size:12px"});
    const picInput = document.createElement("input");
    picInput.type = "file"; picInput.accept = "image/*"; picInput.style.display = "none";
    picInput.addEventListener("change", async ()=>{
      const f = picInput.files?.[0]; if(!f) return;
      const W = map.image.width || 800, H = map.image.height || 600;
      const objUrl = URL.createObjectURL(f);
      try{
        const im = await _loadImage(objUrl);
        const nw = im.naturalWidth || im.width, nh = im.naturalHeight || im.height;
        if(Math.abs((nw/nh) - (W/H)) > 0.02*(W/H)
           && !confirm(t("This picture's shape ({nw}×{nh}) is not the map's ({w}×{h}). Rooms and pins are placed on the map's shape, so it will be stretched to fit. Use it anyway?", { nw, nh, w: W, h: H }))) return;
        const cv = document.createElement("canvas"); cv.width = W; cv.height = H;
        cv.getContext("2d").drawImage(im, 0, 0, W, H);
        const blob = await new Promise(r=>cv.toBlob(r,"image/png"));
        picStatus.textContent = t("Uploading picture…");
        await ctx.actions.mapsReplaceImage({ map_id: map.id, png_base64: _arrayBufferToBase64(await blob.arrayBuffer()), width: W, height: H });
        ctx.toast(t("Picture uploaded"));
      }catch(e){ picStatus.textContent = t("Upload failed: {why}", { why: ctx.helpers.errorText ? ctx.helpers.errorText(e) : (e.message || e) }); }
      finally{ URL.revokeObjectURL(objUrl); }
    });
    card.appendChild(el("div",{style:"display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:8px 0;padding:8px 10px;border:1px solid #d97706;border-radius:8px"},[
      el("div",{style:"font-size:13px"},t("No picture: this map was restored from a backup that did not have one. Its rooms, pins and calibration are kept. Re-upload the same floor plan picture to see it again.")),
      el("button",{class:"btn inline", onclick:()=>picInput.click()},t("Re-upload picture…")),
      picStatus, picInput,
    ]));
  }
  if(!_focused){ card.appendChild(rotatePanel); card.appendChild(trimPanel); }
  card.appendChild(stage);
  card.appendChild(info);
  card.appendChild(right);
  // The layout as text is for the full editor, not a view with one tool.
  if(!_tools) card.appendChild(list);

  return card;
}

// ── Edit Tab Helpers ─────────────────────────────────────────────────────────

function _slug(s){
  return String(s||"").trim().toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/-+/g,"-").replace(/^-|-$/g,"") || "floor";
}

// A plain <select> of every HA floor plus a synthetic "Outside" option —
// shared by every place a map/room needs a floor assigned, so the "Outside"
// sentinel (OUTSIDE_FLOOR_ID) only ever gets added to the list in one place.
function _floorSelect(floors, value, onChange){
  const sel = document.createElement("select");
  sel.className = "select";
  for(const f of floors){
    const o = document.createElement("option");
    o.value = f.id; o.textContent = f.name || f.id;
    sel.appendChild(o);
  }
  // Always offer "Outside" as a floor option
  const oOut = document.createElement("option");
  oOut.value = OUTSIDE_FLOOR_ID; oOut.textContent = t("Outside (Experimental)");
  sel.appendChild(oOut);
  sel.value = value || (floors[0] && floors[0].id) || "main";
  sel.addEventListener("change", ()=>onChange(sel.value));
  return sel;
}

// Group receivers by their assigned room name → {room: [receivers]}.
// Used to generate auto-circle fallbacks for rooms without drawn polygons.
function _roomToReceivers(receivers){
  const out = {};
  for(const r of (receivers||[])){
    const room = (r.room||"").trim();
    if(!room) continue;
    out[room] = out[room] || [];
    out[room].push(r);
  }
  return out;
}

// Auto-circle fallback: if a room has assigned receivers but no drawn polygon,
// show a dashed circle centered on the average receiver position.
function _autoRoomCircle(rxs){
  if(!rxs || !rxs.length) return null;
  let cx=0, cy=0;
  for(const r of rxs){ cx += (r.x||0); cy += (r.y||0); }
  cx /= rxs.length; cy /= rxs.length;
  return {cx: clamp01(cx), cy: clamp01(cy), r: 0.12};
}

// Plain arithmetic-mean centroid of a room polygon's vertices, clamped into
// [0,1] map-fraction space — good enough for placing a UI label inside a
// room, not a true polygon centroid (which would weight by area and could
// land outside a concave room); nothing here needs that precision.
function _centroid(points){
  if(!points || !points.length) return [0.5,0.5];
  let x=0,y=0;
  for(const p of points){ x+=p[0]; y+=p[1]; }
  return [clamp01(x/points.length), clamp01(y/points.length)];
}

// Library thumbnail: composites the map image + room bounds SVG + optional
// coverage-gap recommendation polygon into a fixed-width preview.
function _libraryThumb(m, ctx, reco){
  const iw = m.image?.width  || 800;
  const ih = m.image?.height || 600;
  const ar = ih / iw;
  const TW = 96;
  const TH = Math.max(48, Math.min(150, Math.round(TW * ar)));

  const wrap = document.createElement("div");
  wrap.style.cssText = `position:relative;width:${TW}px;height:${TH}px;flex-shrink:0;`
    + `border-radius:6px;overflow:hidden;border:1px solid #1b3526;background:#071008`;

  if(m.image?.filename){
    const img = document.createElement("img");
    img.src = ctx.helpers.mapImageUrl(m);
    img.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;object-fit:fill";
    wrap.appendChild(img);
  }

  // SVG overlay: the FABRIC's rooms and scanners on this map's floor,
  // projected onto the picture through its metre transform — so the
  // thumbnail shows the building as it is, not as it was traced. A map with
  // no transform falls back to what was traced on it (the only thing it
  // has), and the recommendation polygon is drawn in either case.
  const roomColor = ctx.helpers.roomColor;
  const tf = (ctx.state.model?.map_transforms || {})[m.id] || null;
  const fid = String(m.floor_id || (m.stack && m.stack.floor_id) || "main");
  let s = `<svg viewBox="0 0 1 1" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg" style="position:absolute;top:0;left:0;width:100%;height:100%">`;
  if (tf) {
    for (const [room, g] of Object.entries(ctx.state.model?.room_geometry_m || {})) {
      if (!g || String(g.floor_id || "main") !== fid || g.type !== "poly" || !Array.isArray(g.points_m)) continue;
      const pts = g.points_m.map(p => metresToMapFrac(tf, Number(p[0]), Number(p[1]))).filter(Boolean);
      if (pts.length < 3) continue;
      const c = roomColor ? roomColor(room) : "#52b788";
      s += `<polygon points="${pts.map(p=>`${p[0]},${p[1]}`).join(" ")}" fill="${ctx.helpers.roomColorAlpha(c, "22")}" stroke="${c}" stroke-width="0.005"/>`;
    }
    for (const p of Object.values(ctx.state.model?.scanner_positions_m || {})) {
      if (!p || String(p.floor_id || "main") !== fid || typeof p.x_m !== "number") continue;
      const q = metresToMapFrac(tf, p.x_m, p.y_m);
      if (q) s += `<circle cx="${q[0]}" cy="${q[1]}" r="0.022" fill="#52b788" opacity="0.9"/>`;
    }
  } else {
    for(const [room, b] of Object.entries(m.room_bounds || {})){
      if(!b || b.type!=="poly" || !b.points?.length) continue;
      const pts = b.points.map(p=>`${p[0]},${p[1]}`).join(" ");
      const c = roomColor ? roomColor(room) : "#52b788";
      s += `<polygon points="${pts}" fill="${ctx.helpers.roomColorAlpha(c, "22")}" stroke="${c}" stroke-width="0.005"/>`;
    }
    for(const rx of (m.receivers||[])){
      s += `<circle cx="${rx.x||0}" cy="${rx.y||0}" r="0.022" fill="#52b788" opacity="0.9"/>`;
    }
  }
  if(reco && Array.isArray(reco.polygon) && reco.polygon.length >= 3){
    const pts = reco.polygon.map(p=>`${p[0]},${p[1]}`).join(" ");
    s += `<polygon points="${pts}" fill="rgba(251,191,36,0.25)" stroke="#fbbf24" stroke-width="0.007" stroke-dasharray="0.018 0.01"/>`;
    const rcx = reco.polygon.reduce((t,p)=>t+p[0],0)/reco.polygon.length;
    const rcy = reco.polygon.reduce((t,p)=>t+p[1],0)/reco.polygon.length;
    // Dot at centroid of recommended zone
    s += `<circle cx="${rcx}" cy="${rcy}" r="0.025" fill="#fbbf24" opacity="0.85"/>`;
    s += `<line x1="${rcx}" y1="${rcy-0.04}" x2="${rcx}" y2="${rcy-0.01}" stroke="#fbbf24" stroke-width="0.012" stroke-linecap="round" opacity="0.85"/>`;
  }
  s += `</svg>`;

  const svgDiv = document.createElement("div");
  svgDiv.innerHTML = s;
  wrap.appendChild(svgDiv.firstChild);

  return wrap;
}

// Plain-text dump of a map's receivers + room bounds — the "Copy layout as
// text" export in the Edit tab, meant for pasting into a support request or
// a personal note, not for re-import (there is no parser for this format).
function _layoutText(receivers, roomBounds){
  const lines = [];
  lines.push(t("Receivers:"));
  for(const r of (receivers||[])){
    lines.push(`- ${r.id}  ${String(r.label||"").padEnd(16)}  room=${r.room||"-"}  x=${(r.x||0).toFixed(3)} y=${(r.y||0).toFixed(3)}`);
  }
  lines.push("");
  lines.push(t("Room bounds:"));
  for(const [room,b] of Object.entries(roomBounds||{})){
    if(!b) continue;
    if(b.type==="poly" && Array.isArray(b.points)){
      lines.push(`- ${room}: poly (${b.points.length} pts)`);
    } else if(b.type==="circle"){
      lines.push(`- ${room}: circle`);
    } else {
      lines.push(`- ${room}: (unknown)`);
    }
  }
  return lines.join("\n");
}


// Makes a receiver marker node draggable within its container. Updates the
// receiver's (x,y) coordinates in normalized 0–1 space as the user drags.
// onDragState callback sets ctx.state.maps._editDragging to suppress re-renders.
// onTap callback selects the receiver on a tap (no drag) — the mobile
// equivalent of the desktop marker click, which touch browsers suppress after
// a preventDefault'd touchstart. Movement beyond _TAP_PX cancels the tap so a
// real drag never selects mid-gesture; movement below it is never applied, so
// a tap never moves the receiver. The drag/commit path itself is
// untouched by this change (see companion PR #74 for the touch-drag fix).
function _makeDraggable(node, receiver, container, onMoved=null, isEnabled=null, onDragState=null, onTap=null){
  let dragging = false;
  let rect = null;
  let _tapX = 0, _tapY = 0, _tapMoved = false;
  const _TAP_PX = 10;
  // The window listeners of the gesture in progress. They are added on the
  // press and removed on the release: markers are rebuilt on every redraw, so
  // listeners left on window for each one would pile up redraw after redraw.
  let _gesture = null;

  const onDown = (ev)=>{
    if(isEnabled && !isEnabled()) return;
    if(_gesture) _gesture.abort();
    _gesture = new AbortController();
    _watchWindow(_gesture.signal);
    dragging = true;
    _tapMoved = false;
    if(ev && ev.touches && ev.touches[0]){ _tapX = ev.touches[0].clientX; _tapY = ev.touches[0].clientY; }
    else if(ev){ _tapX = ev.clientX || 0; _tapY = ev.clientY || 0; }
    if(onDragState) onDragState(true);
    rect = container.getBoundingClientRect();
    ev.preventDefault();
  };
  const onMove = (ev)=>{
    if(!dragging || !rect) return;
    const clientX = ev.touches ? ev.touches[0].clientX : ev.clientX;
    const clientY = ev.touches ? ev.touches[0].clientY : ev.clientY;
    if(Math.abs(clientX - _tapX) > _TAP_PX || Math.abs(clientY - _tapY) > _TAP_PX) _tapMoved = true;
    // Arm the move only once this is genuinely a drag. Below the threshold
    // nothing is applied, so a tap (or a fingertip's jitter under it) can
    // never nudge the receiver — the same rule the Lights map's hex drag
    // uses. Without this a jittery tap both selected AND moved the receiver
    // by up to _TAP_PX, silently, and Save Layout persisted the nudge.
    if(!_tapMoved) return;
    const x = (clientX - rect.left)/rect.width;
    const y = (clientY - rect.top)/rect.height;
    receiver.x = clamp01(x);
    receiver.y = clamp01(y);
    node.style.left = `${Math.round(receiver.x*10000)/100}%`;
    node.style.top  = `${Math.round(receiver.y*10000)/100}%`;
    // NOTE: no onMoved() here - the Edit tab's onMoved rebuilds every marker
    // (renderAll), which deletes the active touch target mid-gesture. The
    // browser then retargets the rest of the touch stream to the detached
    // node, so on mobile only the first touchmove step applied and the marker
    // crept a short distance and stopped (desktop mouse re-hit-tests each
    // event, which is why only touch was affected). The commit render runs
    // once on release in onUp below.
  };
  // Single commit point: refresh the marker list + summary once the gesture
  // ends, so the dragged node stays connected for the whole touch stream.
  const onUp = ()=>{
    if(!dragging) return;
    dragging = false;
    if(_gesture){ _gesture.abort(); _gesture = null; }
    if(onDragState) onDragState(false);
    rect = null;
    // A tap (no drag movement) fires onTap instead of onMoved — the mobile
    // selection path. Drags fall through to onMoved exactly as before.
    const wasTap = !_tapMoved;
    _tapMoved = false;
    if(wasTap && onTap){ onTap(); return; }
    if(onMoved) onMoved();
  };

  const _watchWindow = (signal)=>{
    window.addEventListener("mousemove", onMove, { signal });
    window.addEventListener("mouseup", onUp, { signal });
    window.addEventListener("touchmove", onMove, { passive:false, signal });
    window.addEventListener("touchend", onUp, { signal });
    // An OS-cancelled gesture (call, alert, browser takeover) must release the
    // drag the same way a lift does - otherwise dragging/_editDragging stay
    // stuck true and the poll re-render guard freezes the panel until reload.
    window.addEventListener("touchcancel", onUp, { signal });
  };

  node.addEventListener("mousedown", onDown);
  node.addEventListener("touchstart", onDown, {passive:false});
}

// Format receiver list as a numbered text summary (for debug display).
function _receiversText(receivers){
  if(!receivers || !receivers.length) return "No receivers placed yet.";
  return receivers.map((r,i)=>`${i+1}. ${r.label||r.id} @ (${(r.x||0).toFixed(3)}, ${(r.y||0).toFixed(3)})`).join("\n");
}

// Clamp a value to [0, 1] — all map coordinates are stored normalized.
function clamp01(x){
  if(!isFinite(x)) return 0;
  return Math.max(0, Math.min(1, x));
}

// ─── Scanner Placement Recommender ───────────────────────────────────────────
// Analyses coverage gaps by scoring each room based on: distance from nearest
// receiver (primary driver), live traffic volume, and signal strength. Rooms
// scoring above a threshold are merged into a convex-hull "recommended zone"
// polygon, which is displayed as a yellow overlay on the map.

// Andrew's monotone chain convex hull — O(n log n).
function _convexHull(pts){
  if(pts.length < 3) return pts.slice();
  const s = pts.slice().sort((a,b)=> a[0]!==b[0] ? a[0]-b[0] : a[1]-b[1]);
  const cross = (O,A,B)=>(A[0]-O[0])*(B[1]-O[1])-(A[1]-O[1])*(B[0]-O[0]);
  const lo = [], hi = [];
  for(const p of s){
    while(lo.length>=2 && cross(lo[lo.length-2],lo[lo.length-1],p)<=0) lo.pop();
    lo.push(p);
  }
  for(let i=s.length-1;i>=0;i--){
    const p=s[i];
    while(hi.length>=2 && cross(hi[hi.length-2],hi[hi.length-1],p)<=0) hi.pop();
    hi.push(p);
  }
  lo.pop(); hi.pop();
  return lo.concat(hi);
}

// Inflate a convex hull outward from its centroid by `dist` (in 0–1 space).
// Gives the recommendation zone some padding for placement flexibility.
function _inflatePolygon(pts, dist){
  if(!pts.length) return pts;
  const cx = pts.reduce((s,p)=>s+p[0],0)/pts.length;
  const cy = pts.reduce((s,p)=>s+p[1],0)/pts.length;
  return pts.map(([x,y])=>{
    const dx=x-cx, dy=y-cy;
    const d=Math.sqrt(dx*dx+dy*dy)||1e-6;
    return [
      Math.max(0.01, Math.min(0.99, x + dx/d * dist)),
      Math.max(0.01, Math.min(0.99, y + dy/d * dist)),
    ];
  });
}

// Returns { polygon, rooms, topScore } or null if no meaningful gap found.
function _recommendPlacement(receivers, roomBounds, snap){
  const objects = snap?.objects ? Object.values(snap.objects) : [];

  // Only rooms with drawn polygons on this map
  const rooms = Object.entries(roomBounds)
    .filter(([,b])=> b && b.type==="poly" && Array.isArray(b.points) && b.points.length >= 3)
    .map(([room, b])=>({ room, points: b.points, centroid: _centroid(b.points) }));
  if(!rooms.length) return null;

  // Traffic and best RSSI per room from the live snapshot
  const trafficByRoom = {}, rssiByRoom = {};
  for(const obj of objects){
    const r = obj.room || ""; if(!r) continue;
    trafficByRoom[r] = (trafficByRoom[r]||0) + 1;
    const v = obj.rssi != null ? Number(obj.rssi) : null;
    if(v != null && (rssiByRoom[r] == null || v > rssiByRoom[r])) rssiByRoom[r] = v;
  }

  // Score each room: far from receivers = high need; traffic + weak signal add weight
  const scored = rooms.map(({room, points, centroid})=>{
    let minDist = receivers.length ? 2.0 : 1.0;
    for(const rx of receivers){
      const d = Math.hypot((rx.x||0)-centroid[0], (rx.y||0)-centroid[1]);
      if(d < minDist) minDist = d;
    }
    let score = Math.min(1.0, minDist * 2.0);      // geometric gap (primary driver)
    if((trafficByRoom[room]||0) > 0) score += 0.35; // live traffic bonus
    const rssi = rssiByRoom[room] ?? -100;
    if(rssi < -80) score += 0.15;                   // weak signal
    if(rssi < -88) score += 0.15;                   // very weak signal
    return {room, points, centroid, score, minDist};
  });

  scored.sort((a,b)=>b.score-a.score);
  const maxScore = scored[0]?.score ?? 0;
  if(maxScore < 0.3) return null; // everything looks well-covered

  // Include rooms scoring ≥55% of max — builds a generous candidate zone
  const threshold = maxScore * 0.55;
  const candidates = scored.filter(r=>r.score >= threshold);

  // Convex hull of all candidate room vertices, then inflate for placement flexibility
  const allPts = [];
  for(const c of candidates) allPts.push(...c.points);
  if(allPts.length < 3) return null;
  const hull = _convexHull(allPts);
  if(hull.length < 3) return null;
  const polygon = _inflatePolygon(hull, 0.13); // expand ~13% of map width outward

  return { polygon, rooms: candidates.map(c=>c.room), topScore: maxScore };
}

// ── Alignment Conflict & Tie-in Helpers ──────────────────────────────────────
//
// A tie-in is a saved alignment constraint: "when I last checked this map
// against that one, it sat HERE". It stores a PLACEMENT, in metres, and it is
// compared against a candidate placement in metres.
//
// It used to store four stack fields — x_offset, y_offset, scale, rotation —
// and compare them by a weighted blend of "% offset", "% scale difference" and
// "degrees of rotation", each of which is a different unit and none of which
// is a distance. That blend could not see a mirror or a lean at all (neither
// is in any of the four), and the offset term was a fraction of the master
// picture, so "20%" meant different distances on different houses. Every
// tie-in was migrated to metres by `migrations._tie_ins_to_metres`.
//
// The disagreement is now the one this codebase defines everywhere else: the
// greatest distance, over the map's four picture corners, between where two
// placements put it. Same question, same units, one answer.

// The tolerances, in metres, mirroring fabric_truth.PLACEMENT_AGREE_TOL_M.
// A tie-in is a hand-recorded constraint, so the bar for "you have moved this
// map since you tied it" is deliberately looser than the bar for a fault.
const TIE_NOTICE_M = 0.30;   // worth mentioning
const TIE_MINOR_M  = 1.00;   // small enough to average silently
const TIE_MAJOR_M  = 3.00;   // an outright conflict

// How far apart two placements put the same map, in metres — the JS mirror of
// fabric_truth.placement_disagreement_m. Every degree of freedom is in it
// because every one of them moves a corner.
function _placementGapM(a, b) {
  if (!a || !b) return null;
  let worst = 0;
  for (const [fx, fy] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
    const p = mapFracToMetres(a, fx, fy), q = mapFracToMetres(b, fx, fy);
    if (!p || !q) return null;
    worst = Math.max(worst, Math.hypot(p[0] - q[0], p[1] - q[1]));
  }
  return Number.isFinite(worst) ? worst : null;
}

// Conflicts between a candidate placement and this map's stored tie-ins.
function _checkAlignConflicts(place, tgtMap, allMaps) {
  const tieIns = (tgtMap?.stack?.tie_ins) || [];
  if (!tieIns.length) return [];
  const conflicts = [];
  for (const ti of tieIns) {
    const refMap = allMaps.find(m => m.id === ti.ref_map_id);
    const refName = refMap ? (refMap.name || refMap.id) : (ti.ref_map_id || "Unknown");
    const gap = _placementGapM(place, ti);
    if (gap === null || gap < TIE_NOTICE_M) continue;
    conflicts.push({ ti, refName, gapM: Math.round(gap * 100) / 100 });
  }
  return conflicts;
}

// The average of a candidate placement and every tie-in, for the minor case.
// Averaged as PLACEMENTS — the origin and the two metre axes — not as the old
// four fields, so a mirrored or leaning tie-in averages the way it is drawn
// rather than being silently straightened.
function _averageAlignWithTieIns(place, tieIns) {
  const all = [place, ...tieIns];
  const acc = [[0, 0], [0, 0], [0, 0]];   // origin, x axis, y axis
  for (const p of all) {
    const o = mapFracToMetres(p, 0, 0);
    const x = mapFracToMetres(p, 1, 0);
    const y = mapFracToMetres(p, 0, 1);
    if (!o || !x || !y) return null;
    acc[0][0] += o[0]; acc[0][1] += o[1];
    acc[1][0] += x[0] - o[0]; acc[1][1] += x[1] - o[1];
    acc[2][0] += y[0] - o[0]; acc[2][1] += y[1] - o[1];
  }
  const n = all.length;
  return placementFromColumns(
    [acc[0][0] / n, acc[0][1] / n],
    [acc[1][0] / n, acc[1][1] / n],
    [acc[2][0] / n, acc[2][1] / n]);
}

// A stack payload for a write that is not about placement.
//
// The stack holds no placement at all now — z_level, ceiling_height_m,
// ref_map_id and tie_ins — so this is a plain merge. It kept its name and its
// call sites because the RULE it enforced still holds and is now enforced by
// the store: a field a payload does not STATE is unchanged.
function _stackPatch(stk, fields) {
  return Object.assign({}, stk || {}, fields);
}

// ── Emergency Tie-in Recovery ─────────────────────────────────────────────────
// Scans all maps for inconsistent tie-ins and produces a recovery plan.
// Uses consensus clustering: each tie-in "votes" for a position, and outliers
// (those that agree with fewer than half the max-agreement cluster) are removed.
// The saved primary alignment is treated as an implicit vote.
// Returns array of { map, keptTieIns, removedTieIns, reason }.
function _emergencyRecoverTieIns(allMaps, model) {
  const plans = [];
  const txs = (model && model.map_transforms) || {};

  for(const m of allMaps){
    const tieIns = (m.stack?.tie_ins) || [];
    if(!tieIns.length) continue;

    // The map's own saved placement is an implicit vote — it is where the
    // owner last committed the map to, and it is now the same kind of object
    // as a tie-in rather than a different set of fields.
    const primary = txs[m.id];
    const pv = (primary && Number(primary.scale_x_m) > 0) ? primary : null;

    if(tieIns.length === 1){
      if(!pv) continue;
      const gap = _placementGapM(tieIns[0], pv);
      if(gap !== null && gap > TIE_MAJOR_M){
        plans.push({ map: m, keptTieIns: [], removedTieIns: tieIns,
          reason: t("sole tie-in puts this map {m} m from where it is saved", { m: gap.toFixed(1) }) });
      }
      continue;
    }

    // 2+ tie-ins: consensus clustering on the one distance, in metres.
    const allVotes = [...tieIns, ...(pv ? [pv] : [])];
    const agreeCount = allVotes.map((v, i) => {
      let n = 0;
      for(let j = 0; j < allVotes.length; j++){
        if(i === j) continue;
        const g = _placementGapM(v, allVotes[j]);
        if(g !== null && g <= TIE_MAJOR_M) n++;
      }
      return n;
    });
    const maxAgree = Math.max(...agreeCount);
    const keepMin  = Math.max(1, Math.ceil(maxAgree / 2));
    const removedTieIns = tieIns.filter((_, i) => agreeCount[i] < keepMin);
    const keptTieIns    = tieIns.filter((_, i) => agreeCount[i] >= keepMin);
    if(removedTieIns.length > 0){
      plans.push({ map: m, keptTieIns, removedTieIns,
        reason: tn(removedTieIns.length, "1 outlier outside consensus cluster", "{n} outliers outside consensus cluster") });
    }
  }
  return plans;
}

// ── Export Tab ───────────────────────────────────────────────────────────────
// Five export sections:
//   1. Floor Plan Image — raw PNG download
//   2. Room Drawing SVG — scalable room boundaries + receiver dots
//   3. Combined PNG — floor plan + room overlay composited via canvas
//   4. Full 3D Building — isometric SVG/PNG of all floors
//   5. Map Data Backup — full JSON backup/restore including base64 images
function _export(ctx, active, maps_list){
  const { el } = ctx.helpers;

  if(!maps_list || !maps_list.length){
    const card = el("div",{class:"card"});
    card.appendChild(el("div",{class:"muted",style:"margin-top:10px"},"No maps uploaded yet. Go to Upload tab."));
    return card;
  }

  // Map selector state
  if(!ctx.state.maps._exportMapId || !maps_list.find(m=>m.id===ctx.state.maps._exportMapId))
    ctx.state.maps._exportMapId = maps_list[0].id;
  const exportMap = maps_list.find(m=>m.id===ctx.state.maps._exportMapId) || maps_list[0];

  const card = el("div",{class:"card"});
  card.appendChild(el("div",{class:"card-head",style:"margin-bottom:10px"},[
    el("div",{style:"font-weight:700;font-size:15px"},"Export"),
    ctx.helpers.helpBtn ? ctx.helpers.helpBtn("maps_export") : null,
  ]));

  // Map selector
  const mapSel = document.createElement("select");
  mapSel.className = "select";
  for(const m of maps_list){
    const o = document.createElement("option");
    o.value = m.id; o.textContent = m.name || m.id;
    if(m.id === exportMap.id) o.selected = true;
    mapSel.appendChild(o);
  }
  mapSel.addEventListener("change", () => { ctx.state.maps._exportMapId = mapSel.value; ctx.actions.renderRooms(); });
  card.appendChild(el("div",{style:"display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px"},[
    el("div",{class:"muted",style:"font-size:12px"},"Map:"), mapSel,
  ]));

  // ── 1: Floor Plan Image ───────────────────────────────────────────────────
  const sec1 = el("div",{class:"card",style:"margin-top:0"});
  sec1.appendChild(el("div",{style:"font-weight:600;margin-bottom:4px"},"1 · Floor Plan Image"));
  sec1.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:8px"},"Download the raw floor plan PNG as uploaded."));
  const pngUrl = ctx.helpers.mapImageUrl(exportMap);
  const dlPng = el("a",{class:"btn inline", href:pngUrl||"#", download:(exportMap.name||exportMap.id||"map")+".png"}, "Download PNG");
  if(!pngUrl) dlPng.setAttribute("disabled","disabled");
  const openPng = el("a",{class:"btn inline", href:pngUrl||"#", target:"_blank"}, "Open in new tab");
  if(!pngUrl) openPng.setAttribute("disabled","disabled");
  sec1.appendChild(el("div",{style:"display:flex;gap:8px;flex-wrap:wrap"},[dlPng, openPng]));
  card.appendChild(sec1);

  // ── 2: Room Drawing SVG ───────────────────────────────────────────────────
  const sec2 = el("div",{class:"card",style:"margin-top:10px"});
  sec2.appendChild(el("div",{style:"font-weight:600;margin-bottom:4px"},"2 · Room Drawing (SVG)"));
  sec2.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:8px"},"Scalable SVG of room boundaries and radio positions."));
  const dlSvgBtn = el("button",{class:"btn inline", onclick:()=>{
    const svgStr = _buildRoomBoundsSVG(exportMap, ctx, false);
    _downloadBlob(new Blob([svgStr], {type:"image/svg+xml"}), (exportMap.name||exportMap.id||"map")+"_rooms.svg");
  }}, "Download SVG");
  sec2.appendChild(dlSvgBtn);
  card.appendChild(sec2);

  // ── 3: Combined PNG ───────────────────────────────────────────────────────
  const sec3 = el("div",{class:"card",style:"margin-top:10px"});
  sec3.appendChild(el("div",{style:"font-weight:600;margin-bottom:4px"},"3 · Combined (Floor Plan + Rooms)"));
  sec3.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:8px"},"Floor plan image with room overlay rendered to PNG in your browser."));
  const combStatus = el("div",{class:"muted",style:"font-size:12px;min-height:16px"});
  const combBtn = el("button",{class:"btn inline", onclick:async()=>{
    combBtn.disabled = true; combStatus.textContent = "Rendering…";
    try{
      const blob = await _combinedMapPng(exportMap, ctx);
      _downloadBlob(blob, (exportMap.name||exportMap.id||"map")+"_combined.png");
      combStatus.textContent = "Downloaded ✓";
    }catch(e){ combStatus.textContent = "Render failed: "+String(e); }
    combBtn.disabled = false;
  }}, "Render & Download PNG");
  sec3.appendChild(el("div",{style:"display:flex;gap:10px;align-items:center;flex-wrap:wrap"},[combBtn, combStatus]));
  card.appendChild(sec3);

  // ── 4: Full 3D Building ───────────────────────────────────────────────────
  const sec4 = el("div",{class:"card",style:"margin-top:10px"});
  sec4.appendChild(el("div",{style:"font-weight:600;margin-bottom:4px"},"4 · Tilted Map of the Whole Building"));
  sec4.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:8px"},"Every floor stacked, as on the tilted map. Download as scalable SVG or browser-rendered PNG."));
  const haFloors2 = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
  const lvlOpts2 = haFloors2.length > 0
    ? haFloors2.slice().sort((a,b)=>(a.level??999)-(b.level??999)).map((f,i)=>({value:f.level??i,label:f.name||f.id}))
    : _levelNames().map((n,i)=>({value:i,label:n}));
  const isoSvgStr = _stackIsoSVG(maps_list, ctx, lvlOpts2, null, ctx.state.maps._stackFloorGap || 200, ctx.state.maps._stackHorizGap || 0);
  const isoStatus = el("div",{class:"muted",style:"font-size:12px;min-height:16px"});
  const dlIsoSvg = el("button",{class:"btn inline", onclick:()=>{
    _downloadBlob(new Blob([isoSvgStr], {type:"image/svg+xml"}), "building_3d.svg");
  }}, "Download SVG");
  const dlIsoPng = el("button",{class:"btn inline", onclick:async()=>{
    dlIsoPng.disabled = true; isoStatus.textContent = "Rendering PNG…";
    try{
      const _vb = isoSvgStr.match(/viewBox="0 0 (\d+) (\d+)"/);
      const _iw = _vb ? parseInt(_vb[1],10) : 780;
      const _ih = _vb ? parseInt(_vb[2],10) : 520;
      const blob = await _svgStringToPng(isoSvgStr, _iw, _ih);
      _downloadBlob(blob, "building_3d.png");
      isoStatus.textContent = "Downloaded ✓";
    }catch(e){ isoStatus.textContent = "Render failed: "+String(e); }
    dlIsoPng.disabled = false;
  }}, "Render PNG");
  sec4.appendChild(el("div",{style:"display:flex;gap:8px;flex-wrap:wrap;align-items:center"},[dlIsoSvg, dlIsoPng, isoStatus]));
  card.appendChild(sec4);

  // ── 5: Map Data Backup (JSON) ─────────────────────────────────────────────
  const secJ = el("div",{class:"card",style:"margin-top:10px"});
  secJ.appendChild(el("div",{style:"font-weight:600;margin-bottom:4px"},"5 · Map Data Backup (JSON)"));
  secJ.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:8px"},
    "Export a full backup of ALL maps including floor plan images, how they are lined up and their real-world placement in metres. Use Restore to recover mapping data after reinstall."));

  // ── Backup button
  const backupStatus = el("div",{class:"muted",style:"font-size:12px;min-height:18px"});
  const backupBtn = el("button",{class:"btn inline", onclick:async()=>{
    backupBtn.disabled = true; backupStatus.textContent = "Building backup…";
    try{
      const allMaps = ctx.state.maps.list || [];
      const backupMaps = [];
      // A signed link can be stale (a restart, 24 h): on a failed fetch the
      // links are asked for afresh once, and the map tried again with its new
      // one. Maps that still come without a picture are named at the end.
      let freshUrls = null;
      const noImage = [];
      const fetchImage = async (url)=>{
        if(!url) return null;
        try{ const r = await fetch(url); return r.ok ? await r.blob() : null; }catch(e2){ return null; }
      };
      for(let i=0;i<allMaps.length;i++){
        const m = allMaps[i];
        backupStatus.textContent = `Fetching ${i+1}/${allMaps.length}: ${m.name||m.id}…`;
        const entry = JSON.parse(JSON.stringify(m));
        // The map's PLACEMENT, in metres. A backup carried the picture,
        // the stack and the calibration and left this behind, so a
        // restore brought back maps that sat nowhere: `map_transforms`
        // lives in the Model store and is keyed by map id, and a restored
        // map gets a NEW id, so the old record could never have found it
        // again even when the Model store was restored beside it.
        //
        // Metres are gauge-free, so this is the copy that survives a
        // restore into a house with a different world gauge — the stack
        // beside it is in world units and does not. Written down now,
        // while a second copy still exists to write down.
        const _tx = (ctx.state.model?.map_transforms || {})[m.id];
        if (_tx) entry.map_transform = JSON.parse(JSON.stringify(_tx));
        if(m.image?.filename){
          let blob = await fetchImage(ctx.helpers.mapImageUrl(m));
          if(!blob){
            if(!freshUrls){
              try{ freshUrls = (await ctx.actions.callWS({ type: "padspan_ha/maps_image_urls" }))?.image_urls || {}; }
              catch(e2){ freshUrls = {}; }
            }
            blob = await fetchImage(freshUrls[m.id]);
          }
          if(blob){
            try{
              entry.png_base64 = await new Promise((res,rej)=>{
                const fr = new FileReader();
                fr.onload = ()=>res(fr.result.split(",")[1]);
                fr.onerror = rej; fr.readAsDataURL(blob);
              });
            }catch(e2){ blob = null; }
          }
          if(!blob) noImage.push(m.name || m.id);
        }
        backupMaps.push(entry);
      }
      const dateStr = new Date().toISOString().slice(0,10).replace(/-/g,"");
      const backup = { padspan_backup:"v1", exported_at:new Date().toISOString(), count:backupMaps.length, maps:backupMaps };
      _downloadBlob(new Blob([JSON.stringify(backup,null,2)],{type:"application/json"}), `maps_backup_${dateStr}.json`);
      backupStatus.textContent = `Backup downloaded (${backupMaps.length} map${backupMaps.length!==1?"s":""}) ✓`;
      if(noImage.length){
        const msg = `Exported without a picture (it could not be fetched): ${noImage.join(", ")}`;
        backupStatus.textContent += ". " + msg;
        ctx.toast(msg, true);
      }
    }catch(e){ backupStatus.textContent = "Backup failed: "+String(e); }
    backupBtn.disabled = false;
  }}, "Backup All Maps (JSON)");
  secJ.appendChild(el("div",{style:"display:flex;gap:10px;align-items:center;flex-wrap:wrap"},[backupBtn, backupStatus]));

  // ── Restore from backup
  secJ.appendChild(el("div",{style:"margin-top:14px;border-top:1px solid #1b3526;padding-top:12px;font-weight:600;font-size:13px"},"Restore from Backup"));
  secJ.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-bottom:8px"},
    "Choose a maps_backup_*.json file. Maps whose names already exist will be skipped to prevent duplicates."));

  const restoreInput = document.createElement("input");
  restoreInput.type = "file"; restoreInput.accept = ".json,application/json"; restoreInput.style.display = "none";
  const restorePreview = el("div",{style:"font-size:12px;color:#94a3b8;min-height:18px;margin-top:6px"});
  const restoreStatus = el("div",{class:"muted",style:"font-size:12px;min-height:18px;margin-top:4px"});
  const restoreBtn = el("button",{class:"btn inline",style:"display:none"},"Restore Maps");
  let _restoreData = null;

  restoreInput.addEventListener("change", async()=>{
    const file = restoreInput.files?.[0]; if(!file) return;
    restorePreview.textContent = "Reading…"; restoreBtn.style.display = "none"; _restoreData = null;
    try{
      const parsed = JSON.parse(await file.text());
      if(!parsed.padspan_backup || !Array.isArray(parsed.maps)){
        restorePreview.textContent = "❌ Not a valid PadSpan backup file."; return;
      }
      const existingNames = new Set((ctx.state.maps.list||[]).map(m=>m.name));
      const toRestore = parsed.maps.filter(m=>!existingNames.has(m.name));
      const skipCount = parsed.maps.length - toRestore.length;
      restorePreview.textContent = `${parsed.maps.length} maps in backup: ${toRestore.length} to restore${skipCount ? `, ${skipCount} already exist (skipped)` : ""}.`;
      if(toRestore.length){ _restoreData = toRestore; restoreBtn.style.display = ""; }
    }catch(e){ restorePreview.textContent = "❌ Parse error: "+String(e); }
  });

  restoreBtn.addEventListener("click", async()=>{
    if(!_restoreData?.length) return;
    if(!confirm(`Restore ${_restoreData.length} map(s) into your system?`)) return;
    restoreBtn.disabled = true; let ok=0, fail=0; const noPic = [];
    for(let i=0;i<_restoreData.length;i++){
      const bm = _restoreData[i];
      restoreStatus.textContent = `Restoring ${i+1}/${_restoreData.length}: ${bm.name}…`;
      try{
        // The store takes PNG only. A JPEG or WebP picture is redrawn as a
        // PNG here; a picture that is missing or will not decode is left out
        // and the map comes back without one (allow_no_image), with all its
        // data, rather than not at all.
        let b64 = bm.png_base64 || "", why = b64 ? "" : "the backup has no picture for it";
        if(b64 && !b64.startsWith("iVBORw0KGgo")){
          try{ b64 = await _backupImageToPng(b64, bm.image?.mime, bm.image?.width, bm.image?.height); }
          catch(e2){ b64 = ""; why = "its picture in the backup could not be read"; }
        }
        const up = await ctx.actions.mapsUpload({
          name: bm.name||"Restored Map",
          filename: bm.image?.filename||"map.png",
          mime: bm.image?.mime||"image/png",
          width: bm.image?.width||800,
          height: bm.image?.height||600,
          png_base64: b64,
          floor_id: bm.floor_id||"",
          allow_no_image: !b64,
        });
        if(!b64) noPic.push(`${bm.name||"Restored Map"} (${why})`);
        // The upload says which map it created. This used to find it by name
        // — first match wins — so a backup holding two maps of the same name,
        // or two unnamed ones (both of which become "Restored Map"), wrote the
        // second map's stack, calibration and notes onto the first and left
        // the second at a default stack. Same id the Upload tab reads.
        const newId = up?.map?.id;
        if(newId){
          await ctx.actions.mapsUpdateQuiet({
            map_id: newId, calibration: bm.calibration||{},
            notes: bm.notes||"", stack: bm.stack||{},
            // The backup carries the full map dict; the restore used to push
            // only the four fields above, silently dropping the hand-traced
            // room outlines, receiver pins and beacon pins it had faithfully
            // saved. A restore that loses the trace is a restore that makes
            // the user re-draw their house.
            receivers: bm.receivers||[],
            beacons: bm.beacons||[],
            room_bounds: bm.room_bounds||{},
          });
          // ...and where the map SITS, under its new id. Restoring the
          // stack without this leaves the map drawn in the 3D assembly
          // and placed nowhere in metres: every room, scanner and pin on
          // it has no size, and Repair Positioning has nothing to repair
          // it against. A backup written before this release has no
          // `map_transform`, and those restore exactly as they did.
          if(bm.map_transform){
            await ctx.actions.callWS({
              type: "padspan_ha/fabric_map_transform_set",
              map_id: newId, transform: bm.map_transform,
            });
          }
        }
        ok++;
      }catch(e){ fail++; console.error("Restore failed for",bm.name,e); }
    }
    restoreStatus.textContent = `Restored ${ok} map${ok!==1?"s":""}${fail?` (${fail} failed)`:""} ✓`;
    if(noPic.length){
      restoreStatus.textContent += `. Restored without a picture: ${noPic.join(", ")}. Open each in Edit to re-upload its picture.`;
    }
    restoreBtn.disabled = false; _restoreData = null; restoreBtn.style.display = "none";
    await ctx.actions.mapsRefresh();
  });

  const chooseBtn = el("button",{class:"btn inline", onclick:()=>restoreInput.click()}, "Choose Backup File…");
  secJ.appendChild(el("div",{style:"display:flex;gap:8px;align-items:center;flex-wrap:wrap"},[chooseBtn, restoreBtn]));
  secJ.appendChild(restoreInput);
  secJ.appendChild(restorePreview);
  secJ.appendChild(restoreStatus);
  card.appendChild(secJ);

  return card;
}

const BRIGHT_PRO_MANUAL = [
  {
    "heading": "Getting started: your licence and turning on the Atlas panel",
    "intro": "Bright Pro adds the tools for placing and styling fixtures on your map. Enter the licence key in Settings → Features. The separate Atlas panel is on by default and does not require a Pro key.",
    "subsections": [
      {
        "heading": "What your licence unlocks",
        "body": "PadSpan Bright already shows every light on your map. Tap one to switch it, or tap and hold for brightness and colour. Without a Bright Pro key, unplaced lights stay grouped in the middle of their rooms and the placement and styling tools are switched off.\n\nA Bright Pro key lets you place each fixture where it really hangs, rotate it, set its shape and size, and use the Showcase, Light spread, Scene and Ripple map tools. Correcting a light that PadSpan has mistaken for the wrong type is a separate PadSpan Pro feature. Your sidebar does not depend on either key: a Bright build always shows Mapping, Rooms, Health and Settings.",
        "steps": [],
        "notes": []
      },
      {
        "heading": "Enter your licence key",
        "body": "",
        "steps": [
          "Open Settings, click the Features tab. The PadSpan licence card is the first thing you'll see.",
          "Click Enter licence key. (It reads Replace licence key if a key is already loaded.)",
          "Type your key into the box that pops up — it's formatted PSPAN-XXXX-XXXX-XXXX-XXXX — and confirm.",
          "Look for the message confirming your licence was activated. The card updates to show you're licensed."
        ],
        "notes": [
          "Don't have a key yet? The same card has a Buy PadSpan Pro button that takes you straight to the purchase page."
        ]
      },
      {
        "heading": "The everyday Atlas panel",
        "body": "",
        "steps": [
          "The Atlas is its own entry in your sidebar, on by default — that's the one to use day to day, not the PadSpan Mapping tab.",
          "To turn it off or back on: Settings → Atlas (Advanced mode), the Atlas card. Tick or untick Show the Atlas in the Home Assistant sidebar, click Save, and restart Home Assistant."
        ],
        "notes": [
          "It stays the way you leave it after updates."
        ]
      }
    ]
  },
  {
    "heading": "The Atlas panel: everyday control",
    "intro": "This is the panel you open day to day — a 3D map of your house, floor by floor, with every light, strip, fan, motion sensor and temperature sensor sitting where it really is. Use it to switch things on and off, dim, and see what's happening in each room. (The map is drawn and edited in a different tool; admins can jump there from this panel.)",
    "subsections": [
      {
        "heading": "Switch a light",
        "body": "",
        "steps": [
          "Tap any light on the map to turn it on or off.",
          "Tap its code, or press and hold it, to open its controls. What's on offer depends on the light — brightness for a plain dimmer, brightness plus colour and effects for a strip, speed for a fan.",
          "Hold a dimmable light and slide up or down without letting go, to dim it. A percentage shows next to your finger while you drag; let go to set it.",
          "Tap a room's name to control everything in it at once. You get All lights on and All lights off buttons, plus Fans on and Fans off buttons for any fans in the room — fans are never swept up in \"all lights.\""
        ],
        "notes": [
          "If a switch doesn't take, the light flicks back and a message tells you it failed."
        ]
      },
      {
        "heading": "Choose what to show and which floor",
        "body": "The buttons above the map are split into two groups: what to show, and, in a multi-floor home, which floor to show it on.",
        "steps": [
          "Tap a kind (All, Lights, Strips, Fans, Motion, Temps, Humidity, Air, Locks, Doors/Windows and Emergency) to bring just that kind of device to the front. Everything else dims and stops responding to taps until you tap the same button again, or tap All. Only buttons for devices your house actually has appear.",
          "On a home with more than one floor, tap a floor's name to jump straight to it, or All to see every floor again. Each floor button carries a small number showing how much is on up there.",
          "Tap Find active to jump straight to whatever's on or tripped right now."
        ],
        "notes": []
      },
      {
        "heading": "The light index",
        "body": "Below the map is a table listing every light in the house, whether or not it's placed on the map.",
        "steps": [
          "Pick a type from the dropdown above the table (All types, or any kind your house has, from Lights to Emergency) to show only that kind.",
          "Click a column heading — Code, Light, Room or State — to sort by it. Click the same heading again to reverse the order, and a third click puts the list back in its normal order."
        ],
        "notes": [
          "State sorts off before on — click again to bring what's on to the top. For a temperature sensor it sorts by the reading itself, and for an air-quality sensor by how bad the air is, not just on or off."
        ]
      },
      {
        "heading": "Motion, temperature and air quality aren't switches",
        "body": "Motion, temperature and air-quality tiles are indicators, not switches — they show you what's happening rather than let you change it. Tap a motion tile and it opens a 7-day activity history instead — how many hours it's tripped, day by day. Tap a temperature tile and the panel tells you it's read-only; there's nothing to switch.",
        "steps": [],
        "notes": [
          "Some sensors report both motion and presence for the same spot — common on radar/mmWave hardware. When PadSpan can match them to the same physical sensor, it shows one tile instead of two."
        ]
      },
      {
        "heading": "For admins",
        "body": "If you're signed in as an admin, an Edit map button appears at the top of the panel. It takes you to the builder where the map itself is drawn and lights are placed — a separate tool from the everyday control described here.",
        "steps": [],
        "notes": []
      }
    ]
  },
  {
    "heading": "Building your map: floorplan, scale, walls and rooms",
    "intro": "This is the one-time setup that has to happen before you can place a single light: upload a photo of your floor plan, tell PadSpan the real-world scale, then trace your rooms and, if you like, your interior walls. Do it once per floor, and revisit only when the floor plan itself changes.",
    "subsections": [
      {
        "heading": "Upload a floor plan",
        "body": "",
        "steps": [
          "Open the Upload tab.",
          "Pick the floor this plan belongs to from the Floor dropdown — it lists whatever's set up in Home Assistant's Areas, labels & zones. Choose \"Outside (Experimental)\" for a yard or deck; only one outside plan is allowed at a time.",
          "Choose an image file. PNG, JPG, GIF, BMP, WebP and SVG all work — whatever you pick is converted to PNG automatically.",
          "Type a name in the Map name field, or leave it blank — it fills in from the file name.",
          "Drag on the preview if you want to crop it first; click Reset Crop to start over.",
          "Click Upload & Convert."
        ],
        "notes": [
          "One plan per floor is easiest: mixing two levels into the same picture makes rooms harder to keep straight. A floor can have more than one plan (a wing drawn on its own); only Outside is limited to one.",
          "In Advanced mode you're then taken into the Edit tab to set the scale and draw rooms. In Basic mode, Open on the plan in the Library starts the Setup Wizard on it; Setup at the top of Mapping guides the whole job."
        ]
      },
      {
        "heading": "Find your plans in the Library",
        "body": "Every plan you upload shows up in the Library tab, grouped by floor. Each one shows a thumbnail, its pixel size, and whether it's been scaled yet — \"not placed\" means the real-world size still isn't set. Tap Open to carry on with it (in Advanced mode it opens in the Edit tab; in Basic mode it starts the Setup Wizard at Set the scale), or Delete to remove it.",
        "steps": [],
        "notes": []
      },
      {
        "heading": "Set the scale",
        "body": "Rooms can be drawn on the picture alone, but walls need real-world metres. Set the scale first so distances on the map match distances in your home.",
        "steps": [
          "In the Edit tab, click 📏 Measure.",
          "Click two points on the map that you know the real distance between — opposite ends of a wall, a doorway, anything you can check with a tape measure.",
          "Type that distance in metres and click Add 1st Measurement.",
          "Click two more points at a different angle from the first pair, and click Add 2nd Measurement. Measuring twice at different angles checks that the photo itself isn't stretched.",
          "Check the result. A green result means the two measurements agree; a stretched-image warning means the photo may need re-exporting at the correct proportions.",
          "Click the green Save Scale button to lock in the map's real-world size."
        ],
        "notes": [
          "Click Start Over at any point to clear your measurements and begin again."
        ]
      },
      {
        "heading": "Draw your rooms",
        "body": "",
        "steps": [
          "In the Edit tab, click Rooms.",
          "Choose the room from the dropdown — these come from your Home Assistant areas.",
          "Click Start drawing, then click around the room's outline on the photo, one point per corner.",
          "Click Undo point if you misclick.",
          "Double-click, or click Finish outline, once you've placed at least three points, to close the shape.",
          "Click Save Layout when you're done: until then the rooms are only a draft."
        ],
        "notes": [
          "Clear boundary removes the shape for whichever room is selected in the dropdown, so you can redraw it.",
          "If a room already has a boundary on another plan, the dropdown warns you — drawing it again here creates a duplicate.",
          "Revert throws away anything you haven't saved yet."
        ]
      },
      {
        "heading": "Add interior walls (optional)",
        "body": "Marking your real interior walls keeps the map an accurate record of your home. This needs the scale set first — without it, there's nowhere to store a wall's real position.",
        "steps": [
          "In the Edit tab, click Signal walls.",
          "Pick the material that matches the real wall: Open (Loft), Brick, Concrete, Metal, or Custom. Open marks a spot with no real wall — a loft railing or open doorway you still want on the map. An open edge, or no wall drawn at all, already lets signal through for positioning and coverage; what marking it adds is the record on the map, and the 3D house leaves out the wall it would otherwise draw there. In Live Aboard the Railing button on the edge's row gives it a railing, or none; an edge drawn from now on starts with none. One from before keeps what it shows: a railing over a hall that rises past it (a mezzanine or gallery, with the floor kept at its normal height in Floor Heights and the hall given its full height on the Rooms page (Ceiling height) or with Rises to on Mapping → Layout), an open gap anywhere else.",
          "Click along the wall on the photo, one point per corner or bend.",
          "Click Undo point to remove the last point.",
          "Double-click, or click Finish, once you have at least two points."
        ],
        "notes": [
          "Cancel discards a wall you're still drawing.",
          "A wall saves the moment you finish it — there's no separate Save Layout step for walls.",
          "Open edges, under the drawing buttons: Open edge: tap a room edge snaps to the nearest saved room edge and marks just that edge open, exactly along it; Open all edges does a whole room, for a loft or one big open space. An edge two rooms share is marked once.",
          "Click a wall on the map, or in the \"Walls on this floor\" list, to select it. Delete removes just that one; Delete all walls on this floor clears every wall on the current floor."
        ]
      }
    ]
  },
  {
    "heading": "Placing your lights",
    "intro": "Open Mapping → Atlas builder, then place each light, fan, motion sensor and temperature sensor where it is installed. Resize and rotate the fixtures that need it. The index below the map helps you find and queue them, or undo a change.",
    "subsections": [
      {
        "heading": "Place a light",
        "body": "Open Mapping → Atlas builder. Every light starts out clustered at the centre of its room, waiting to be placed. There are two ways to move it to its real spot: drag it there directly, or queue it and tap the map.",
        "steps": [
          "To place one by dragging: click its marker on the map and drag it to where the fixture really sits, then let go.",
          "To place one by tapping: click + Place next to its row in the light index below the map — or click \"Queue all unplaced\" to queue every unplaced light in the house at once.",
          "Click the map exactly where that light is. It's placed, and the next light waiting in the queue is named in the bar above the map, ready for its own tap.",
          "Press Esc, or click the queue button again, to clear whatever is still queued."
        ],
        "notes": [
          "A placed light stays unsaved — shown in the amber bar above the map — until you click Save placements."
        ]
      },
      {
        "heading": "Place a whole room at once",
        "body": "When several lights in the same room are still unplaced, you don't have to drag them one at a time.",
        "steps": [
          "Choose the room from the Spread dropdown above the map — it shows how many lights in that room are still unplaced.",
          "Click \"Spread in room\" to lay them out on an even grid inside the room, inset from its walls. Drag any of them afterwards to fine-tune.",
          "Or click \"Accept room centres\" to drop every unplaced light with a known room straight onto that room's centre as a rough placeholder. Each one is marked APPROXIMATE until you drag it to where it really is."
        ],
        "notes": [
          "Spread in room needs the room's outline drawn on the map — if it isn't, you'll be told there's no shape to spread inside."
        ]
      },
      {
        "heading": "Resize and rotate a fixture",
        "body": "A light's marker can be sized and turned to match the real fixture — a valance light stretched along a run of ceiling, a spot turned to face the right way.",
        "steps": [
          "Select the light, then click Transform to turn it on.",
          "Drag the light itself to move it.",
          "Drag its square handles to resize it, or the round handle above it to rotate it.",
          "Use the arrow keys to nudge the selection by 1 cm — hold Shift for 10 cm.",
          "Click Transform again to turn it off when you're done. With it left on, a stray drag near a fixture resizes it instead of moving it."
        ],
        "notes": []
      },
      {
        "heading": "Select one light, or several — and find it again",
        "body": "",
        "steps": [
          "Click a light's marker to select it. A pink outline marks it, and the tools underneath the map light up for it.",
          "Shift-click other markers to add them to the selection — or click \"Select several\" first if you're on a touchscreen, so every tap adds to the selection without holding Shift.",
          "Click a room's name on the map to select every light in that room in one go.",
          "Don't know where a light is? Click its row in the index below instead — a pink ring flashes outward from its real spot on the map so you can spot it.",
          "Or drag the pink marker parked in the map's bottom-right corner onto the map, and drop it where the fixture really is — a second way to place the light you've just selected, without hunting for its own marker first.",
          "Press Esc to clear the whole selection and empty the placement queue together. Deselect, under the map, closes the tools for just the light you're inspecting — it won't clear a multi-selection; press Esc for that."
        ],
        "notes": []
      },
      {
        "heading": "Undo, redo, and the light index",
        "body": "",
        "steps": [
          "Click Undo (or press Ctrl+Z) to step back through your unsaved edits one at a time; click Redo (Ctrl+Y) to step forward again.",
          "Use the filter dropdown above the light index to show only one kind of device at a time: lights, strips, fans, motion, temperature, humidity or air-quality sensors, locks, doors and windows, or emergency lights.",
          "Click a column heading — Code, Light, Room or State — to sort the index by it. Click again to reverse the order; a third click returns to the underlying order, sorted by room and then by name.",
          "Click \"Hide untouched\" to show only the fixtures you've actually resized, rotated, recoloured or given a shape — useful once most of the house is placed and you just want to see what's left to style. Moving a light on its own doesn't count as touching it.",
          "Click Hide on a light's row to drop it off the map entirely — it stays listed in the index. Click Show on a hidden row to bring it back."
        ],
        "notes": [
          "Undo and Redo only step through unsaved edits. Once you've saved, use Auto position on a saved light's own panel to send it back to being auto-clustered in its room."
        ]
      }
    ]
  },
  {
    "heading": "Working the map: view modes, fixture shapes and what the colours mean",
    "intro": "The buttons above the map change only what you see. They do not change saved placements, sizes or rotations. A marker's outline colour identifies the type of device.",
    "subsections": [
      {
        "heading": "The view buttons: Showcase, Light spread, Scene and Ripple",
        "body": "Showcase draws fixtures in their current colours and adds light pools and shadows. It does not move a fixture or stop you from editing it.\n\nFit room appears when Showcase is on. It keeps a fixture's drawing inside its room with a small gap at the walls. Your saved size and rotation do not change.\n\nLight spread adds contour bands showing the estimated spread from each fixture's position and brightness.\n\nScene previews four colour layouts: Sunset, Dusk, Ember and Ocean. Tap Scene to move through them, then tap once more to turn the preview off. The rotate button turns the layout 45° at a time. Your lights do not change until you press Apply; Apply changes only the fixtures that are already on.\n\nRipple waits for you to tap the map, then runs a brightness pulse outward from that point. Only lights that are already on take part.",
        "steps": [],
        "notes": [
          "Showcase, Fit room and Light spread are remembered the next time you open the map. Scene and Ripple are not — they reset when you leave, so a preview never repaints the map on its own."
        ]
      },
      {
        "heading": "Giving a light its own shape",
        "body": "PadSpan guesses a fixture's shape from its name and type, but you can override any light's glyph by hand.",
        "steps": [
          "Tap a light on the map, or its row in the list below, to select it — a control strip opens under the map.",
          "Find Shape in that strip.",
          "Pick the glyph that matches the real fixture: Fixture (default), Pot / downlight, Strip / valance, Run / track, Fluorescent / tube, Ceiling fan, Pendant / drop, Wall sconce, Chandelier / decorative, Spot / directional, or Indicator LED.",
          "For cove or valance lighting that traces a whole room, choose Room perimeter / cove instead — it swaps the width, length and rotation fields for a single Margin field: how far the traced line sits in from the room's walls.",
          "Leave it on Auto (derived) to go back to PadSpan's own guess."
        ],
        "notes": [
          "Motion sensor, Temperature readout and Air quality sensor are also in the shape list, but your motion, temperature and air-quality entities already draw that way on their own — you won't need to set them."
        ]
      },
      {
        "heading": "Class chips and floor tabs",
        "body": "",
        "steps": [
          "Above the map, tap a class chip (All, Lights, Strips, Fans, Motion, Temps, Humidity, Air, Locks, Doors/Windows and Emergency; only the kinds your house has) to isolate that class. Its count shows how many of that class are on the map; everything else dims and stops responding to taps.",
          "Tap the same chip again, or tap All, to bring everything back.",
          "On a house with more than one storey, floor tabs sit next to the chips: All, then one tab per floor. Each floor's tab carries a dot showing how many of its devices are on, and switches to a motion dot when something up there is tripped.",
          "Tap a floor's tab to work on just that storey — its own zoom and scroll position come back the way you left them.",
          "Tap Find active to jump straight to the first tripped sensor, or otherwise the first light that's on."
        ],
        "notes": []
      },
      {
        "heading": "What the marker colours mean",
        "body": "Marker outlines use the same colours on the map and in the light list. Purple is a WLED or other effect-capable strip. Blue is an ESPHome partition — one physical strip split into several zones, each with its own colour. Green is a fan; tap its code, or press and hold, to open its controls. Depending on the fan, those controls can include speed, presets, oscillation and direction.\n\nMotion sensors are also outlined in blue, with a pulsing ring underneath that shows how long it has been since the sensor last changed state — whether it is currently tripped or has gone quiet: blue for the first five minutes, violet at five minutes, magenta at 20, red at 40, orange at 65, yellow at 90, and green from two hours until the ring disappears at six hours. A sensor that stays tripped for a long time sweeps through the same stages a quiet one does — it is one clock either way, so two sensors with different hardware hold-times still read the same way at the same elapsed time. Past six hours the ring disappears even if the sensor is still reporting tripped.\n\nTemperature sensors are outlined in orange. A placed sensor shows its reading as large digits while that reading is less than an hour old. If the reading is older, or the sensor has not been placed, the marker shows its code instead.",
        "steps": [],
        "notes": [
          "Motion, temperature and air-quality sensors are read-only on the map — there's nothing to tap to switch them. A placed air-quality sensor whose room's air is past good draws a faint stream of bars rising through that room, coloured on the motion scale by how bad it is — blue just past good, through green, to magenta at hazardous."
        ]
      }
    ]
  },
  {
    "heading": "Line up floors, Exporting Your Map, and Health",
    "intro": "Use Line up floors to align floors, Export to save or share your maps, and Health to check the installation.",
    "subsections": [
      {
        "heading": "Stacking Multiple Floors",
        "body": "If your home has more than one floor, PadSpan needs to know how those floor plans sit on top of each other — which one is upstairs, which is down. That's what the Line up floors tab is for. Line your floor plans up here so a light on the second floor shows above the right room on the first floor, instead of floating over the wrong spot. If you only have a single floor plan, there's nothing to stack — skip this tab.",
        "steps": [],
        "notes": [
          "Further down the same tab, a tilted preview shows your whole building stacked together, so you can check the alignment looks right."
        ]
      },
      {
        "heading": "Align Two Floor Plans",
        "body": "",
        "steps": [
          "Open the Line up floors tab and, under Alignment Overlay, pick a Reference floor plan (the one that stays put) and a Target floor plan (the one you'll move).",
          "Drag the Target plan — shown see-through, sitting on top of the Reference — until landmarks like stairwells or exterior walls line up between the two.",
          "If the Target is the wrong size or turned the wrong way, use the Scale and Rotate buttons to fix it, then keep dragging until everything lines up.",
          "Click Save Alignment to lock it in."
        ],
        "notes": []
      },
      {
        "heading": "Exporting Your Map",
        "body": "The Export tab lets you take copies of your work out of PadSpan. Pick a floor plan from the dropdown, then choose what you need: a plain image of the floor plan, a line drawing of your rooms and receivers, a combined picture with the floor plan and rooms together, or the tilted map of the whole building — any of these are good for sharing or printing. For safekeeping, use Backup All Maps to save everything at once — every floor plan, how it is lined up with the others, and its real-world measurements — in one file you can restore from later if you reinstall or need to start over.",
        "steps": [],
        "notes": []
      },
      {
        "heading": "Checking Health",
        "body": "Health shows the UI version and build, data mode, refresh time, discovered rooms, receivers and objects, receiver reliability, positioning checks and the Problems found list. Check it when the map is missing data or a receiver or room is behaving unexpectedly.",
        "steps": [],
        "notes": []
      }
    ]
  }
];

// PadSpan Bright Pro's manual — the whole in-app "Help" tab now, drafted
// then fact-checked section by section against this file, lights_map.js,
// iso_lights.js, light_codes.js, settings.js and editions.js, so nothing
// here names a button, tab or behaviour that isn't real. Every edition
// sees it — it is the only manual PadSpan HA has ever shipped for the
// lighting half of the product, Bright or not.
function _renderManualSection(el, sec){
  const card = el("div", {class:"card", style:"margin-bottom:14px"});
  card.appendChild(el("div", {style:"font-weight:700;font-size:15px;color:#52b788"}, sec.heading));
  if (sec.intro) card.appendChild(el("div", {class:"muted", style:"margin-top:6px;margin-bottom:10px;line-height:1.55"}, sec.intro));
  for (const sub of sec.subsections){
    const subWrap = el("div", {style:"margin-top:12px"});
    subWrap.appendChild(el("div", {style:"font-weight:600;font-size:13px;margin-bottom:4px"}, sub.heading));
    if (sub.body){
      for (const para of sub.body.split("\n\n")){
        subWrap.appendChild(el("div", {class:"muted", style:"margin-bottom:6px;line-height:1.55"}, para));
      }
    }
    if (sub.steps && sub.steps.length){
      const ol = document.createElement("ol");
      ol.style.cssText = "margin:4px 0 8px 20px;padding:0;line-height:1.6;color:#e2e8f0;font-size:13px";
      for (const s of sub.steps){ const li = document.createElement("li"); li.textContent = s; li.style.marginBottom = "3px"; ol.appendChild(li); }
      subWrap.appendChild(ol);
    }
    for (const n of (sub.notes || [])){
      subWrap.appendChild(el("div", {class:"muted",
        style:"font-size:12px;margin-top:4px;padding-left:8px;border-left:2px solid rgba(120,190,155,.3);line-height:1.5"}, n));
    }
    card.appendChild(subWrap);
  }
  return card;
}

// The Help tab: renders BRIGHT_PRO_MANUAL's static sections, then appends
// two conditional ones (type-override, presence/BLE) whose gating rules
// don't fit that shared data structure and so live here as one-off checks
// instead of extra fields every other section would have to ignore.
function _help(ctx){
  const { el } = ctx.helpers;
  const edition = String(ctx.state.settings?.edition || "full").toLowerCase();
  const tier = String(ctx.state.settings?.tier || "").toLowerCase();
  const wrap = el("div", {});
  wrap.appendChild(el("div", {class:"muted", style:"margin-bottom:12px;font-size:12px"},
    "The PadSpan Bright Pro manual — everything the lighting product does, roughly in the order you’ll use it."));
  for (const sec of BRIGHT_PRO_MANUAL) wrap.appendChild(_renderManualSection(el, sec));

  // Type override is gated to tier === "pro" specifically, not the ordinary
  // bright-or-pro lighting gate — a Bright Pro key never unlocks it. So this
  // section is Pro-only too, shown to whichever edition happens to be
  // running a pro key (a full PadSpan Pro install, ordinarily — but also a
  // Bright install if someone's typed a pro key into it, which the tier
  // ladder allows).
  if (tier === "pro"){
    wrap.appendChild(_renderManualSection(el, {
      heading: "Correct a light type (Pro)",
      intro: "If PadSpan mistakes a plain light for a WLED strip or ESPHome partition, PadSpan Pro lets you choose the right type.",
      subsections: [
        {
          heading: "Set an override",
          body: "",
          steps: [
            "In the light index below the map, find the light's row.",
            "Use the dropdown before Show/Hide to set it to WLED, Partition, or Plain — or leave it on Auto to go back to PadSpan's own guess.",
          ],
          notes: [
            "Not available for fans — there's nothing to override on a fan.",
            "This is a Pro-only tool. A PadSpan Bright Pro key unlocks everything else on this page but not this override.",
          ],
        },
      ],
    }));
  }

  // Presence/BLE mapping has no place in Bright: that build has no presence
  // entities to place a receiver for. Full-edition installs still see it,
  // same content as before this manual existed.
  if (edition !== "bright"){
    const card = el("div",{class:"card"});
    card.appendChild(el("div",{style:"font-weight:700"},"Presence & BLE mapping"));
    card.appendChild(el("div",{class:"muted", style:"margin-top:8px;line-height:1.5"},[
      "• Floor plans are kept in Home Assistant under /config/padspan_ha/maps/, where only people signed in to Home Assistant can see them.",
      el("br"),
      "• Walls are kept in real metres, so a plan needs its scale (Edit → 📏 Measure) before you draw them. Rotating or trimming a plan moves its receivers and rooms with it.",
      el("br"),
      "• After Mapping comes Calibration: walking the house with a phone or beacon so PadSpan learns what each receiver hears from each room.",
    ]));
    wrap.appendChild(card);
  }
  return wrap;
}

// ─── Sample Mode Demo Floor Plan ────────────────────────────────────────────
// When in sample/demo mode, the Library tab shows a hardcoded "Smith Residence"
// SVG floor plan with fake rooms, scanners, and objects. This gives new users
// a fully-functional preview of the system without needing any real hardware.

function _sampleDemo(ctx){
  const { el } = ctx.helpers;
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
  const fp = (snap && snap.floor_plan) || null;

  const card = el("div",{class:"card"});
  card.appendChild(el("div",{style:"display:flex;align-items:center;gap:10px;margin-bottom:4px"},[
    el("div",{style:"font-weight:700;font-size:16px"}, "Demo Floor Plan — Smith Residence"),
    el("span",{class:"badge"}, "Sample"),
  ]));
  card.appendChild(el("div",{class:"muted",style:"margin-bottom:12px"},
    "This shows a fully-configured system. Switch to Live mode and upload your own floor plan to get started."));

  const svgWrap = el("div",{style:"overflow:auto;border-radius:8px;background:#071008;padding:8px"});
  svgWrap.innerHTML = _buildDemoSVG(fp);
  card.appendChild(svgWrap);

  // Legend
  const legend = el("div",{style:"display:flex;gap:16px;flex-wrap:wrap;margin-top:12px;font-size:12px;color:#94a3b8"});
  [
    ["#52b788", "BLE Receiver"],
    ["#52b788", "HA Entity (phone/tracker)", "circle"],
    ["#5eead4", "Tagged BLE object", "square"],
    ["#f59e0b", "Unidentified BLE", "triangle"],
  ].forEach(([color, label, shape]) => {
    const icon = document.createElement("div");
    icon.style.cssText = `width:12px;height:12px;flex-shrink:0;background:${color};border-radius:${shape==="square"?"2px":shape==="triangle"?"0":"50%"};clip-path:${shape==="triangle"?"polygon(50% 0%,100% 100%,0% 100%)":"none"}`;
    legend.appendChild(el("div",{style:"display:flex;align-items:center;gap:6px"},[icon, el("span",{},label)]));
  });
  card.appendChild(legend);
  return card;
}

// Builds the hand-drawn "Smith Residence" demo floor plan as a raw SVG
// string, room shapes/furniture/labels hardcoded in absolute pixel space
// (not the normalized 0-1 fractions real maps use — this SVG's own viewBox
// IS its coordinate space, so there's no image to be a fraction OF). `fp`
// lets a live snapshot's own sample data override the fallback arrays below
// when one exists, so the demo can eventually be data-driven without this
// function changing shape.
function _buildDemoSVG(fp){
  const rooms = (fp && fp.rooms) || [
    { id:"living_room",    name:"Living Room",    x:10,  y:10,  w:370, h:200, color:"#52b788" },
    { id:"kitchen",        name:"Kitchen",        x:390, y:10,  w:400, h:200, color:"#4caf50" },
    { id:"hallway",        name:"Hallway",        x:10,  y:220, w:780, h:40,  color:"#388e3c" },
    { id:"office",         name:"Office",         x:10,  y:270, w:230, h:160, color:"#43a047" },
    { id:"master_bedroom", name:"Master Bedroom", x:250, y:270, w:540, h:160, color:"#66bb6a" },
  ];
  const radios = (fp && fp.radios) || [
    { name:"Living Room Hub", x:185, y:95  },
    { name:"Bedroom Hub",     x:520, y:345 },
    { name:"Kitchen Hub",     x:590, y:95  },
  ];
  const objects = (fp && fp.objects) || [
    { name:"Alice's Phone",  x:140, y:155, type:"entity",       color:"#52b788" },
    { name:"Bob's Phone",    x:360, y:380, type:"entity",       color:"#52b788" },
    { name:"Car Keys",       x:280, y:75,  type:"tagged_ble",   color:"#5eead4" },
    { name:"Wallet",         x:90,  y:175, type:"tagged_ble",   color:"#5eead4" },
    { name:"Backpack",       x:555, y:155, type:"tagged_ble",   color:"#5eead4" },
    { name:"?? Unknown",     x:400, y:370, type:"unidentified", color:"#f59e0b" },
    { name:"?? Unknown",     x:210, y:45,  type:"unidentified", color:"#f59e0b" },
  ];

  let s = `<svg viewBox="0 0 810 460" xmlns="http://www.w3.org/2000/svg" width="100%" style="max-height:520px;display:block;font-family:system-ui,sans-serif">`;

  // Background
  s += `<rect width="810" height="460" fill="#071008"/>`;

  // Room fills
  for(const r of rooms){
    s += `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" fill="${r.color}12" stroke="${r.color}" stroke-width="2"/>`;
  }

  // Furniture — Living Room
  s += `<rect x="25" y="148" width="140" height="48" fill="#1a3525" stroke="#2a5038" stroke-width="1" rx="4"/>`; // sofa
  s += `<rect x="25" y="148" width="140" height="13" fill="#1d3d2a" stroke="#2a5038" stroke-width="0.5" rx="2"/>`; // sofa back
  s += `<rect x="60" y="118" width="85" height="32" fill="#111e17" stroke="#1c3225" stroke-width="1" rx="2"/>`; // coffee table
  s += `<rect x="335" y="18" width="32" height="85" fill="#1a3525" stroke="#2a5038" stroke-width="1" rx="2"/>`; // bookshelf

  // Furniture — Kitchen
  s += `<rect x="395" y="14" width="392" height="38" fill="#1a3525" stroke="#2a5038" stroke-width="1"/>`; // counter top
  s += `<rect x="395" y="14" width="38" height="192" fill="#1a3525" stroke="#2a5038" stroke-width="1"/>`; // counter left
  s += `<rect x="488" y="78" width="135" height="70" fill="#1a3525" stroke="#2a5038" stroke-width="1" rx="3"/>`; // island
  s += `<circle cx="555" cy="113" r="22" fill="none" stroke="#2a5038" stroke-width="1.5" stroke-dasharray="3,2"/>`; // cooktop

  // Furniture — Master Bedroom
  s += `<rect x="428" y="293" width="205" height="125" fill="#1a3525" stroke="#2a5038" stroke-width="1" rx="5"/>`; // bed
  s += `<rect x="432" y="297" width="88" height="42" fill="#1c3a28" stroke="#2a5038" stroke-width="0.5" rx="3"/>`; // pillow L
  s += `<rect x="548" y="297" width="81" height="42" fill="#1c3a28" stroke="#2a5038" stroke-width="0.5" rx="3"/>`; // pillow R
  s += `<rect x="397" y="293" width="26" height="26" fill="#111e17" stroke="#1c3225" stroke-width="1" rx="2"/>`; // nightstand L
  s += `<rect x="638" y="293" width="26" height="26" fill="#111e17" stroke="#1c3225" stroke-width="1" rx="2"/>`; // nightstand R
  s += `<rect x="258" y="278" width="78" height="48" fill="#1a3525" stroke="#2a5038" stroke-width="1" rx="2"/>`; // dresser

  // Furniture — Office
  s += `<rect x="14" y="278" width="210" height="32" fill="#1a3525" stroke="#2a5038" stroke-width="1"/>`; // desk top
  s += `<rect x="14" y="278" width="32" height="90" fill="#1a3525" stroke="#2a5038" stroke-width="1"/>`; // desk side
  s += `<rect x="80" y="318" width="36" height="36" fill="#111e17" stroke="#1c3225" stroke-width="1" rx="18"/>`; // chair seat
  s += `<rect x="88" y="350" width="20" height="12" fill="#1a3525" stroke="#2a5038" stroke-width="1" rx="2"/>`; // chair base

  // Room labels
  for(const r of rooms){
    const cx = r.x + r.w/2;
    const cy = r.y + (r.id === "hallway" ? 28 : 24);
    s += `<text x="${cx}" y="${cy}" text-anchor="middle" fill="${r.color}" font-size="${r.id==="hallway"?"11":"13"}" font-weight="600" opacity="0.85">${_escSVG(r.name)}</text>`;
  }

  // Doors (gap + arc swing)
  const doors = [
    {x:110,y:220,w:30,top:false}, // Living Room → Hallway
    {x:470,y:210,w:30,top:false}, // Kitchen → Hallway (side)
    {x:75, y:270,w:30,top:true},  // Office → Hallway
    {x:415,y:270,w:30,top:true},  // Bedroom → Hallway
  ];
  for(const d of doors){
    s += `<rect x="${d.x}" y="${d.y-3}" width="${d.w}" height="7" fill="#071008"/>`; // gap
    const sweep = d.top ? 0 : 1;
    s += `<path d="M${d.x},${d.y} a${d.w},${d.w} 0 0,${sweep} ${d.w},0" fill="none" stroke="#52b78855" stroke-width="1.5" stroke-dasharray="4,2"/>`;
    s += `<line x1="${d.x}" y1="${d.y}" x2="${d.x}" y2="${d.top?d.y-d.w:d.y+d.w}" stroke="#52b78888" stroke-width="1.5" stroke-dasharray="2,2"/>`;
  }

  // Windows on exterior walls
  const wins = [
    {x1:10,y1:45,x2:10,y2:85,v:true},
    {x1:10,y1:115,x2:10,y2:155,v:true},
    {x1:450,y1:10,x2:560,y2:10,v:false},
    {x1:640,y1:10,x2:750,y2:10,v:false},
    {x1:790,y1:60,x2:790,y2:140,v:true},
    {x1:300,y1:430,x2:410,y2:430,v:false},
    {x1:500,y1:430,x2:630,y2:430,v:false},
    {x1:40, y1:430,x2:120,y2:430,v:false},
  ];
  for(const w of wins){
    s += `<line x1="${w.x1}" y1="${w.y1}" x2="${w.x2}" y2="${w.y2}" stroke="#4caf50" stroke-width="4" stroke-linecap="round"/>`;
    const mx=(w.x1+w.x2)/2, my=(w.y1+w.y2)/2;
    if(w.v) s += `<line x1="${mx-3}" y1="${my}" x2="${mx+3}" y2="${my}" stroke="#4caf5088" stroke-width="1.5"/>`;
    else    s += `<line x1="${mx}" y1="${my-3}" x2="${mx}" y2="${my+3}" stroke="#4caf5088" stroke-width="1.5"/>`;
  }

  // Exterior outline (thick walls)
  s += `<rect x="10" y="10" width="780" height="420" fill="none" stroke="#52b788" stroke-width="3" rx="2"/>`;

  // BLE scanner markers (concentric rings)
  for(const r of radios){
    const {x,y,name} = r;
    s += `<circle cx="${x}" cy="${y}" r="50" fill="none" stroke="#52b788" stroke-width="0.5" opacity="0.1"/>`;
    s += `<circle cx="${x}" cy="${y}" r="32" fill="none" stroke="#52b788" stroke-width="0.8" opacity="0.2"/>`;
    s += `<circle cx="${x}" cy="${y}" r="18" fill="none" stroke="#52b788" stroke-width="1.2" opacity="0.45"/>`;
    s += `<circle cx="${x}" cy="${y}" r="8"  fill="#52b788" opacity="0.95"/>`;
    s += `<circle cx="${x}" cy="${y}" r="3.5" fill="#071008"/>`;
    s += `<text x="${x}" y="${y+28}" text-anchor="middle" fill="#52b788" font-size="9" opacity="0.8">${_escSVG(name)}</text>`;
  }

  // Objects
  for(const o of objects){
    const {x,y,color,name,type} = o;
    if(type === "entity"){
      s += `<circle cx="${x}" cy="${y}" r="9" fill="${color}" opacity="0.95"/>`;
      s += `<circle cx="${x}" cy="${y}" r="4" fill="#071008" opacity="0.6"/>`;
    } else if(type === "tagged_ble"){
      s += `<rect x="${x-8}" y="${y-8}" width="16" height="16" fill="${color}" opacity="0.95" rx="3"/>`;
      s += `<rect x="${x-3}" y="${y-3}" width="6" height="6" fill="#071008" opacity="0.5" rx="1"/>`;
    } else {
      s += `<polygon points="${x},${y-10} ${x+9},${y+5} ${x-9},${y+5}" fill="${color}" opacity="0.85"/>`;
    }
    s += `<text x="${x}" y="${y-13}" text-anchor="middle" fill="${color}" font-size="9" font-weight="500">${_escSVG(name)}</text>`;
  }

  // Title in top-right corner
  s += `<rect x="620" y="375" width="175" height="46" fill="#0a150e" stroke="#1b3526" stroke-width="1" rx="4"/>`;
  s += `<text x="632" y="391" fill="#52b788" font-size="10" font-weight="700">Smith Residence (Demo)</text>`;
  s += `<text x="632" y="404" fill="#94a3b8" font-size="8">3 scanners · 5 objects · 5 rooms</text>`;
  s += `<text x="632" y="415" fill="#52b78870" font-size="8">PadSpan™ HA Sample Mode</text>`;

  s += `</svg>`;
  return s;
}

// i18n part: stack   (the 3D Stack and Layout tabs' words: i18n/<lang>/stack.json, scripts/i18n_coverage.py)
// ─── 3D Stack Tab ─────────────────────────────────────────────────────────────
// The spatial backbone of PadSpan's multi-floor system. Three main sections:
//
// 1. FLOOR ASSIGNMENT TABLE — assign each map to an HA floor, set z_level
//    (stacking order), ceiling height, and visibility toggle.
//
// 2. ALIGNMENT OVERLAY EDITOR — two layers stacked: the reference map (fixed)
//    and the target map (semi-transparent, draggable). User drags/scales/rotates
//    the target to align structural features. CSS transform with
//    transform-origin:50% 50% means translate moves the centre point, then
//    rotate+scale happen around that translated centre. View Zoom scales the
//    entire stage (not the maps) so both maps fit on screen.
//
// 3. 3D ISOMETRIC PREVIEW — SVG render of all floors stacked in isometric
//    perspective. Floor spacing, L/R offset, and focus floor are adjustable
//    via sliders. Outside maps are fitted inside the indoor bounding box.
//
// Also includes: Point Align (side-by-side affine solver), tie-ins with
// conflict resolution on Save, and emergency tie-in recovery.

// The level names offered when Home Assistant has no floors, in the panel's language (a function: read when drawn).
const _levelNames = () => [t("Basement"), t("Ground"), t("Level 1"), t("Level 2"), t("Level 3")];

// Floor elevation belongs to the floor, not to a map: two maps on one floor
// must not each carry their own copy of its height.  One batch save, because
// the derived base of every floor above depends on the ones below it.
function _floorHeights(ctx, w = null){
  const { el } = ctx.helpers;
  // Basic has no Layout tab and no Signal walls (review 2026-11-11, C5): the Rooms page, and where the railing is.
  const basic = ctx.state.complexity === "basic";
  const floors = (ctx.state.model?.floors || []).slice()
    .sort((a,b) => (a.level ?? 999) - (b.level ?? 999) || (a.name||"").localeCompare(b.name||""));
  const derived = ctx.state.model?.floor_elevations || {};

  const wrap = el("div",{style:"margin-top:16px"},[
    el("div",{class:"muted",style:"font-size:13px;font-weight:600"},t("Floor Heights")),
    el("div",{class:"muted",style:"font-size:12px;margin-top:2px"},
      t("Floor-to-floor is finished floor to the next finished floor — ceiling plus slab. It sets the vertical gap 3D positioning uses between floors.") + " " +
      t("Base elevation is derived by stacking those heights, so leave it blank unless stacking is wrong: a split level or a mezzanine.") + " " +
      (basic ? t("For a room taller than its floor (a double-height living room, a hall under a mezzanine or a gallery), keep the floor's normal height here and give that room its full height (floor to roof) on the Rooms page (Ceiling height). Live Aboard draws only that room's walls up to it; a gallery or mezzanine above it can have a railing (set in Advanced mode), and a mezzanine gets its real base elevation here and sits under the room's roof.")
        : t("For a room taller than its floor (a double-height living room, a hall under a mezzanine or a gallery), keep the floor's normal height here and give that room its full height (floor to roof) on the Rooms page (Ceiling height), or on the Layout tab: select it, then Rises to (the same value).") + " " +
      t("Live Aboard draws only that room's walls up to it; a gallery or mezzanine above it gets a railing where you set one (Railing, on its open edge in Signal walls), and a mezzanine gets its real base elevation here and sits under the room's roof."))),
  ]);
  const nx = _floorsNext(ctx, w);
  if (nx) wrap.appendChild(nx);
  if(!floors.length){
    wrap.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-top:8px"},t("No floors defined in Home Assistant yet.")));
    return wrap;
  }

  const _num = (val, min, max, placeholder, title) => el("input",{
    type:"number", min:String(min), max:String(max), step:"0.1", placeholder, title,
    value: val != null ? String(val) : "",
    style:"width:82px;background:#0a150e;border:1px solid #1b3526;color:#e2e8f0;padding:4px 6px;border-radius:4px",
  });

  const rows = floors.map(f => ({
    id: f.id,
    f2f:  _num(f.floor_to_floor_m,  1.5, 100, "2.8", t("Finished floor to the next finished floor. Blank = 2.8 m default.")),
    base: _num(f.base_elevation_m, -50, 500, t("derived"), t("Absolute height of this floor's walking surface. Blank = stack the floors below.")),
  }));

  const table = el("table",{style:"width:100%;border-collapse:collapse;font-size:13px;margin-top:8px"});
  const th = "text-align:left;padding:6px 8px;color:#94a3b8;font-weight:500";
  table.appendChild(el("thead",{},el("tr",{style:"border-bottom:1px solid #1b3526"},[
    el("th",{style:th},t("Floor")),
    el("th",{style:th},t("Floor↕ (m)")),
    el("th",{style:th},t("Base elevation (m)")),
    el("th",{style:th},t("In use (m)")),
  ])));
  table.appendChild(el("tbody",{}, rows.map((r,i) => el("tr",{style:"border-bottom:1px solid #0f2017"},[
    el("td",{style:"padding:6px 8px;font-weight:500"}, floors[i].name || floors[i].id),
    el("td",{style:"padding:6px 8px"}, r.f2f),
    el("td",{style:"padding:6px 8px"}, r.base),
    el("td",{style:"padding:6px 8px;color:#94a3b8"}, derived[r.id] != null ? String(derived[r.id]) : "—"),
  ]))));
  wrap.appendChild(el("div",{class:"table-scroll",style:"overflow-x:auto"}, table));

  const _val = (inp) => { const v = parseFloat(inp.value); return isFinite(v) ? v : null; };
  wrap.appendChild(el("div",{style:"margin-top:8px"}, el("button",{class:"btn inline", onclick: async ()=>{
    try{
      await ctx.actions.callWS({ type:"padspan_ha/fabric_floor_elevations_set", floors: rows.map(r => ({
        id: r.id, floor_to_floor_m: _val(r.f2f), base_elevation_m: _val(r.base),
      }))});
      ctx.toast(t("Floor heights saved"));
      await ctx.actions.modelRefresh();
    }catch(e){ ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
  }},t("Save Floor Heights"))));
  return wrap;
}

// A click in the Sub-zones tool while placing a radar or setting its facing
// (subzones.py radar_overlay): {aim: the radar whose facing it sets}, {add:
// true} for a new radar there, or {} (nothing). Either way both modes end, so
// a facing asked for a radar that has gone since (deleted, another floor) is
// dropped, never turned into a new radar.
export function radarClick(mapState, here){
  const aimId = mapState._rdAim, placing = mapState._rdPlacing;
  mapState._rdAim = null;
  mapState._rdPlacing = false;
  if (aimId) { const aim = (here || []).find(r => r.id === aimId); return aim ? { aim } : {}; }
  return placing ? { add: true } : {};
}

// Receivers on the maps that no live BLE scanner matches. Pure: reads only.
export function _staleReceivers(maps, isLive){
  const out = [];
  for(const m of (maps||[])){
    for(const r of (m.receivers||[])){
      if(!isLive(r)) out.push({ name: r.label || r.source || r.id || "?", source: r.source || "", map: m.name || m.id || "" });
    }
  }
  return out;
}

// The list behind the 3D Stack "N stale" button. Says what it is and how to
// take one off a floor plan today; it has no button of its own and writes
// nothing.
export function _staleReceiversBox(el, list){
  return el("div",{class:"stale-rx-box",style:"margin-top:8px;padding:8px 10px;border:1px solid #92400e;border-radius:6px;font-size:12px"},[
    el("div",{style:"color:#ffd54f;margin-bottom:4px"},
      tn(list.length, "1 receiver on your maps that Home Assistant doesn't hear right now", "{n} receivers on your maps that Home Assistant doesn't hear right now")),
    el("div",{class:"muted",style:"margin-bottom:6px"},
      t("A receiver that is offline, unplugged or renamed in Home Assistant shows here too. Nothing has been removed.")),
    el("ul",{style:"margin:0 0 6px 18px;padding:0"},
      list.map(s => el("li",{}, `${s.name}${s.source && !s.name.includes(s.source) ? ` (${s.source})` : ""} — ${s.map}`))),
    el("div",{class:"muted"},
      t("To take one off a floor plan: open that map in Library, go to Edit, click the receiver, press Delete receiver, then Save Layout.") + " " +
      t("That removes it from that floor plan only. Its saved position in the house model stays, so it can show up again if that map is re-measured or its image is replaced.")),
  ]);
}

// ── 3D Stack Tab (large — this single function renders the whole tab) ──────
// Aligns every uploaded map into one shared metre-space building: floor
// assignment/heights, a drag/scale/rotate overlay editor (reference map
// underneath, semi-transparent target on top), the Point Align 6-DOF
// least-squares solver for matched point pairs, the tie-in constraint system
// (saved alignment snapshots that later aligns are checked and optionally
// averaged against), and the 3D isometric preview of the resulting stack.
// One map's PLACEMENT (map_transforms[id]) is the single source of truth
// this whole editor moves — see the WHAT THIS EDITOR EDITS comment just
// below for why that replaced the older `maps[].stack` design. Kept as one
// function rather than split up because nearly everything here closes over
// the same handful of local helpers (_placeOf, _seedPlace, _keepCentre,
// alignState) and HA's render-on-every-poll model means splitting it would
// mean threading all of that through parameters instead of closures, for no
// behavioural difference — see this file's header for how the tabs relate.
function _stack(ctx, maps, helpBtn){
  const { el, esc } = ctx.helpers;
  helpBtn = helpBtn || (()=>null);

  // Init alignment state — outside maps are excluded from alignment because
  // they use a different coordinate model (fitted to indoor bounding box).
  const _alignableMaps = maps.filter(m => !_isOutsideMap(m));

  // WHAT THIS EDITOR EDITS: a map's PLACEMENT, in metres. It used to edit
  // `maps[].stack` — a complete second description of where the map sits, in
  // world units, which the metre record could not see and which every image
  // operation had to remember to update in step. The gestures are unchanged;
  // what they move is the one record, and Save is the one call that commits
  // it. Nothing on screen is a coordinate any more: the stage IS the
  // reference picture, so a drag is measured in the reference's own metres.
  const _txOf = (id) => (ctx.state.model?.map_transforms || {})[id] || null;
  const _placeOf = (id) => {
    const t = _txOf(id);
    if (!t || !(Number(t.scale_x_m) > 0) || !(Number(t.scale_y_m) > 0)) return null;
    return { origin_x_m: Number(t.origin_x_m || 0), origin_y_m: Number(t.origin_y_m || 0),
             scale_x_m: Number(t.scale_x_m), scale_y_m: Number(t.scale_y_m),
             rotation_rad: Number(t.rotation_rad || 0), shear_rad: Number(t.shear_rad || 0) };
  };
  // Where a NEVER-PLACED map starts, and what Reset goes back to: on top of
  // the reference, at the reference's width, undistorted in its own pixels.
  // This is the only place the editor builds a placement out of nothing, and
  // it needs one — a map with no record cannot be drawn at all, so without a
  // starting position there would be nothing on screen to drag. Null when the
  // REFERENCE has no placement either: two pictures and no metres between
  // them is not something to guess a size from.
  const _seedPlace = (tgt, refId) => {
    const r = _placeOf(refId);
    if (!r) return null;
    return { origin_x_m: r.origin_x_m, origin_y_m: r.origin_y_m,
             scale_x_m: r.scale_x_m, scale_y_m: r.scale_x_m * imageAr(tgt),
             rotation_rad: r.rotation_rad, shear_rad: 0 };
  };
  // Every gesture below turns the map about its own centre, so the picture
  // does not slide out from under the cursor while it is being resized.
  const _keepCentre = (before, after) => {
    const c0 = mapFracToMetres(before, 0.5, 0.5);
    const c1 = mapFracToMetres(after, 0.5, 0.5);
    if (!c0 || !c1) return after;
    after.origin_x_m += c0[0] - c1[0];
    after.origin_y_m += c0[1] - c1[1];
    return after;
  };
  if(!ctx.state.maps._stackAlign){
    const firstTgt = _alignableMaps[1] || _alignableMaps[0] || null;
    ctx.state.maps._stackAlign = {
      refId:    _alignableMaps[0] ? _alignableMaps[0].id : null,
      targetId: firstTgt ? firstTgt.id : null,
      place:    firstTgt ? _placeOf(firstTgt.id) : null,
    };
  }
  const alignState = ctx.state.maps._stackAlign;

  // Guard: ensure saved refId/targetId still valid after map deletions
  if(alignState.refId && !maps.find(m=>m.id===alignState.refId))
    alignState.refId = maps[0]?.id || null;
  if(alignState.targetId && !maps.find(m=>m.id===alignState.targetId)){
    const newTgt = maps[1] || maps[0] || null;
    alignState.targetId = newTgt?.id || null;
    alignState.place    = newTgt ? _placeOf(newTgt.id) : null;
  }

  // Level options: use HA floor registry if available, fall back to hardcoded names
  const haFloors = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
  const levelOptions = haFloors.length > 0
    ? haFloors
        .slice()
        .sort((a,b)=> (a.level ?? 999) - (b.level ?? 999) || (a.name||"").localeCompare(b.name||""))
        .map((f, i) => ({ value: f.level ?? i, label: f.name || f.id }))
    : _levelNames().map((name, i) => ({ value: i, label: name }));

  // View zoom scales the entire overlay stage (not individual maps) so both
  // reference and target are visible even when the target is offset far off.
  // Target opacity controls how transparent the draggable overlay is.
  if(ctx.state.maps._stackViewScale  === undefined) ctx.state.maps._stackViewScale  = 1.0;
  if(ctx.state.maps._stackTgtOpacity === undefined) ctx.state.maps._stackTgtOpacity = 0.55;
  if(ctx.state.maps._stackOutsideMode === undefined) ctx.state.maps._stackOutsideMode = false;

  const card = el("div",{class:"card"});
  card.appendChild(el("div",{class:"card-head"},[
    el("div",{style:"font-weight:700"},t("Line up floors")),
    helpBtn("maps_stack"),
  ]));

  card.appendChild(_floorHeights(ctx));

  if(!maps.length){
    card.appendChild(el("div",{class:"muted",style:"margin-top:10px"},t("No maps uploaded yet. Go to Upload tab first.")));
    return card;
  }

  // ── Section 1: Floor Assignment & Ceiling Height Table ───────────────────
  card.appendChild(el("div",{class:"muted",style:"margin-top:16px;font-size:13px;font-weight:600"},t("Floor Assignment & Ceiling Heights")));
  card.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-top:2px"},t("Assign each map to an HA floor (auto-sets its floor level) and set ceiling height.")));

  if(!ctx.state.maps._hiddenMapIds){
    // Prefer HA settings store (persists across restarts); fall back to localStorage
    const savedIds = ctx.state.settings?.hidden_map_ids;
    if(Array.isArray(savedIds)){
      ctx.state.maps._hiddenMapIds = new Set(savedIds);
    } else {
      try{
        const stored = JSON.parse(localStorage.getItem("padspan_hiddenMapIds")||"[]");
        ctx.state.maps._hiddenMapIds = new Set(Array.isArray(stored)?stored:[]);
      }catch(e){ ctx.state.maps._hiddenMapIds = new Set(); }
    }
  }
  const hiddenIds = ctx.state.maps._hiddenMapIds;

  const tableWrap = el("div",{class:"table-scroll",style:"overflow-x:auto;margin-top:8px"});
  const table = document.createElement("table");
  table.style.cssText = "width:100%;border-collapse:collapse;font-size:13px";
  const thead = document.createElement("thead");
  thead.innerHTML = `<tr style="border-bottom:1px solid #1b3526">
    <th style="text-align:left;padding:6px 8px;color:#94a3b8;font-weight:500">${esc(t("Map"))}</th>
    <th style="text-align:left;padding:6px 8px;color:#94a3b8;font-weight:500">${esc(t("HA Floor"))}</th>
    <th style="text-align:left;padding:6px 8px;color:#94a3b8;font-weight:500">${esc(t("Floor level"))}</th>
    <th style="text-align:left;padding:6px 8px;color:#94a3b8;font-weight:500">${esc(t("Ceiling (m)"))}</th>
    <th style="text-align:center;padding:6px 8px;color:#94a3b8;font-weight:500">${esc(t("Show"))}</th>
    <th style="padding:6px 8px"></th>
  </tr>`;
  table.appendChild(thead);
  const tbody = document.createElement("tbody");

  for(const m of maps){
    const stk = m.stack || {z_level:0,ceiling_height_m:2.4};
    const tr = document.createElement("tr");
    tr.style.cssText = "border-bottom:1px solid #0f2017";

    const tdName = document.createElement("td");
    tdName.style.cssText = "padding:6px 8px;font-weight:500";
    tdName.textContent = m.name || m.id;
    tr.appendChild(tdName);

    // HA Floor dropdown
    const tdFloor = document.createElement("td");
    tdFloor.style.cssText = "padding:6px 8px";
    const floorSel2 = document.createElement("select");
    floorSel2.className = "select";
    floorSel2.style.minWidth = "120px";
    const flOpt0 = document.createElement("option"); flOpt0.value = ""; flOpt0.textContent = t("— None —");
    floorSel2.appendChild(flOpt0);
    haFloors.forEach(f => {
      const o = document.createElement("option");
      o.value = f.id; o.textContent = f.name || f.id;
      if(f.id === (m.floor_id||"")) o.selected = true;
      floorSel2.appendChild(o);
    });
    // Always offer "Outside" option
    const _oOpt2 = document.createElement("option");
    _oOpt2.value = OUTSIDE_FLOOR_ID; _oOpt2.textContent = t("Outside (Experimental)");
    if(m.floor_id === OUTSIDE_FLOOR_ID) _oOpt2.selected = true;
    floorSel2.appendChild(_oOpt2);
    tdFloor.appendChild(floorSel2);
    tr.appendChild(tdFloor);

    // Stack level: ↓ number ↑
    const tdLevel = document.createElement("td");
    tdLevel.style.cssText = "padding:6px 8px;white-space:nowrap";
    const zLevelInput = document.createElement("input");
    zLevelInput.type = "number"; zLevelInput.min = "0"; zLevelInput.max = "20"; zLevelInput.step = "1";
    zLevelInput.value = String(stk.z_level ?? 0);
    zLevelInput.style.cssText = "width:52px;background:#0a150e;border:1px solid #1b3526;color:#e2e8f0;padding:4px 6px;border-radius:4px;text-align:center";
    const zDn = document.createElement("button"); zDn.className = "btn inline"; zDn.textContent = "↓"; zDn.style.padding = "2px 6px";
    zDn.addEventListener("click", () => { zLevelInput.value = String(Math.max(0, parseInt(zLevelInput.value||"0",10)-1)); });
    const zUp = document.createElement("button"); zUp.className = "btn inline"; zUp.textContent = "↑"; zUp.style.padding = "2px 6px";
    zUp.addEventListener("click", () => { zLevelInput.value = String(Math.min(20, parseInt(zLevelInput.value||"0",10)+1)); });
    // When HA floor changes, auto-sync z_level from floor.level attribute
    floorSel2.addEventListener("change", () => {
      const fl = haFloors.find(f => f.id === floorSel2.value);
      if(fl && fl.level != null) zLevelInput.value = String(fl.level);
    });
    tdLevel.appendChild(zDn);
    tdLevel.appendChild(zLevelInput);
    tdLevel.appendChild(zUp);
    tr.appendChild(tdLevel);

    // Ceiling input
    const tdCeil = document.createElement("td");
    tdCeil.style.cssText = "padding:6px 8px";
    const ceilInput = document.createElement("input");
    ceilInput.type = "number"; ceilInput.min = "1.5"; ceilInput.max = "100"; ceilInput.step = "0.1";
    ceilInput.value = String(stk.ceiling_height_m || 2.4);
    ceilInput.style.cssText = "width:70px;background:#0a150e;border:1px solid #1b3526;color:#e2e8f0;padding:4px 6px;border-radius:4px";
    tdCeil.appendChild(ceilInput);
    tr.appendChild(tdCeil);

    const tdShow = document.createElement("td");
    tdShow.style.cssText = "padding:6px 8px;text-align:center";
    const showCb = document.createElement("input");
    showCb.type = "checkbox";
    showCb.checked = !hiddenIds.has(m.id);
    showCb.style.cssText = "width:16px;height:16px;accent-color:#52b788;cursor:pointer";
    showCb.addEventListener("change", () => {
      if(!showCb.checked) hiddenIds.add(m.id); else hiddenIds.delete(m.id);
      try{ localStorage.setItem("padspan_hiddenMapIds", JSON.stringify([...hiddenIds])); }catch(e){}
      // Persist to HA settings store (survives restarts); fire-and-forget
      ctx.actions.settingsSet({ hidden_map_ids: [...hiddenIds] }).catch(()=>{});
    });
    tdShow.appendChild(showCb);
    tr.appendChild(tdShow);

    const tdSave = document.createElement("td");
    tdSave.style.cssText = "padding:6px 8px";
    tdSave.appendChild(el("button",{class:"btn inline", onclick: async ()=>{
      const newStk = _stackPatch(m.stack, {
        z_level: parseInt(zLevelInput.value, 10) || 0,
        ceiling_height_m: parseFloat(ceilInput.value) || 2.4,
      });
      await ctx.actions.mapsUpdateQuiet({ map_id: m.id, floor_id: floorSel2.value || m.floor_id||"", stack: newStk });
      // Stack Level is this MAP's place in the picture stack and nothing
      // more. It used to be written onto the floor as the floor's storey,
      // which outranks the HA registry — so on floors whose registry level is
      // null, one Save on the basement map's row (level 0) put Main on the
      // basement slab. A floor's storey comes from Home Assistant; a picture
      // never sets it. Its heights are owned by the Floor Heights table above.
      ctx.actions.mapsRefresh();
    }},t("Save")));
    tr.appendChild(tdSave);
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  tableWrap.appendChild(table);
  card.appendChild(tableWrap);

  // ── Section 2: Alignment Overlay Editor ──────────────────────────────────
  const alignHdrRow = el("div",{style:"margin-top:24px;display:flex;align-items:center;justify-content:space-between"});
  alignHdrRow.appendChild(el("div",{class:"muted",style:"font-size:13px;font-weight:600"},t("Alignment Overlay")));
  card.appendChild(alignHdrRow);
  card.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-top:4px"},t("Drag the target floor plan (semi-transparent) over the reference to align them spatially. Use Scale +/− to resize.")));

  const selRow = el("div",{style:"display:flex;gap:16px;flex-wrap:wrap;align-items:flex-end;margin-top:10px"});
  const refSel = document.createElement("select"); refSel.className = "select";
  const tgtSel = document.createElement("select"); tgtSel.className = "select";
  // Reference first = the maps that are actually PLACED, oldest first. It
  // sorted masters to the top; there is no master, and "has a placement" is
  // the property that actually matters — you cannot align onto a picture that
  // is nowhere.
  const _placedIds = new Set(Object.keys(ctx.state.model?.map_transforms || {})
    .filter(id => { const t = ctx.state.model.map_transforms[id];
                    return t && Number(t.scale_x_m) > 0 && Number(t.scale_y_m) > 0; }));
  const mapsForRef = [..._alignableMaps].sort(
    (a,b) => (_placedIds.has(b.id)?1:0) - (_placedIds.has(a.id)?1:0));
  for(const m of mapsForRef){
    const oR = document.createElement("option"); oR.value = m.id;
    oR.textContent = (_placedIds.has(m.id) ? "" : "⚠ ") + (m.name||m.id);
    if(m.id === alignState.refId) oR.selected = true;
    refSel.appendChild(oR);
  }
  // Target: show all except Outside maps, flag unplaced ones with ⚠
  for(const m of _alignableMaps){
    const oT = document.createElement("option"); oT.value = m.id;
    oT.textContent = (_placedIds.has(m.id) ? "" : "⚠ ") + (m.name||m.id);
    if(m.id === alignState.targetId) oT.selected = true;
    tgtSel.appendChild(oT);
  }
  selRow.appendChild(el("div",{},[el("div",{class:"muted",style:"font-size:11px;margin-bottom:3px"},t("Reference (fixed)")), refSel]));
  selRow.appendChild(el("div",{},[el("div",{class:"muted",style:"font-size:11px;margin-bottom:3px"},t("Target (draggable)")), tgtSel]));
  card.appendChild(selRow);
  // The align refusal that used to stand here is gone with the master flag.
  // An align is a placement like every other placement now, so there is no
  // map an align may not be applied to (#67). What CAN refuse is the commit,
  // and it refuses for a reason the owner can act on: it would strand the
  // calibration pins off the map.
  const readoutDiv = el("div",{style:"margin-top:8px;font-size:12px;font-family:monospace;color:#94a3b8"});
  const updateReadout = ()=>{
    const p = alignState.place;
    if(!p){ readoutDiv.textContent = t("Not placed — pick a placed Reference, then press Reset to start this map on top of it."); return; }
    const lean = Math.abs(p.shear_rad) > 1e-4 ? "  " + t("Lean: {deg}°", { deg: (p.shear_rad*180/Math.PI).toFixed(1) }) : "";
    readoutDiv.textContent =
      t("Origin: {x}, {y} m  Size: {w} × {h} m  Rot: {deg}°", { x: p.origin_x_m.toFixed(2), y: p.origin_y_m.toFixed(2), w: p.scale_x_m.toFixed(2), h: p.scale_y_m.toFixed(2), deg: (p.rotation_rad*180/Math.PI).toFixed(1) }) + lean;
  };
  updateReadout();
  card.appendChild(readoutDiv);

  // stageOuter: scrollable canvas with 60px padding so the dragged target
  // remains visible when it overflows the reference map's bounding box.
  // stageWrap: the actual sized container. Its CSS transform:scale() is the
  // "View Zoom" — scaling the whole stage, not individual map layers.
  const stageOuter = el("div",{style:"margin-top:10px;overflow:auto;max-width:100%;border-radius:8px;background:#071008;padding:60px"});
  const stageWrap = el("div",{style:`position:relative;overflow:visible;border-radius:6px;background:#071008;width:100%;min-width:220px;transform:scale(${ctx.state.maps._stackViewScale||1.0});transform-origin:50% 50%`});
  stageOuter.appendChild(stageWrap);
  card.appendChild(stageOuter);

  let tgtLayerRef = null;
  let pinsLayerRef = null;
  let rebuildPins = () => {};  // forward ref — real impl assigned after buildStage
  let stageAr = 1.0;
  let applyCurrentTransform = ()=>{ updateReadout(); };
  // AbortController to clean up window listeners when buildStage() is called again
  let _dragAbort = null;

  const buildStage = ()=>{
    // Remove previous window listeners before attaching new ones
    if(_dragAbort){ _dragAbort.abort(); }
    _dragAbort = new AbortController();
    const { signal } = _dragAbort;

    stageWrap.innerHTML = "";
    const refId = refSel.value;
    const tgtId = tgtSel.value;

    // When the target changes, load ITS placement. A map with none opens
    // unplaced and the readout says so — it used to open at scale 1.0 in the
    // corner of the stage, which looks exactly like a placement and is not
    // one, and the pre-distortion correction below it existed because the
    // stage was neither picture's frame. The stage IS the reference now.
    if(tgtId !== alignState.targetId){
      alignState.place = _placeOf(tgtId);
    }
    alignState.refId    = refId;
    alignState.targetId = tgtId;

    const refMap = maps.find(m=>m.id===refId) || null;
    const tgtMap = maps.find(m=>m.id===tgtId) || null;
    if(!refMap){ applyCurrentTransform = ()=>{ updateReadout(); }; return; }

    const iw = refMap.image?.width  || 800;
    const ih = refMap.image?.height || 600;
    const ar = ih / iw;
    stageAr = ar;

    stageWrap.style.paddingBottom = `${ar * 100}%`;
    stageWrap.style.height = "0";

    // THE STAGE IS THE REFERENCE PICTURE. Sized to its shape, drawn
    // untransformed, so a stage fraction and a reference fraction are the
    // same number and the bridge to the target is metres.
    //
    // The reference layer used to carry its OWN stack transform on top of
    // that — a hand-inlined second copy of the renderer, one of two in this
    // function — which meant the stage was neither picture: the reference sat
    // rotated and offset inside a box shaped like it, and every drag was
    // measured in a frame nothing else in the codebase used. Deleting the
    // second copy is what lets a drag be metres.
    const refLayer = document.createElement("div");
    refLayer.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none";
    const refUrl = ctx.helpers.mapImageUrl(refMap);
    if(refUrl){
      const ri = document.createElement("img");
      ri.src = refUrl;
      ri.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;object-fit:fill;display:block";
      refLayer.appendChild(ri);
    }
    const refSvgDiv = document.createElement("div");
    refSvgDiv.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%";
    refSvgDiv.innerHTML = _stackMapSVGStr(refMap, ctx, false, !refUrl);
    refLayer.appendChild(refSvgDiv);
    stageWrap.appendChild(refLayer);

    const refPlace = _placeOf(refId);

    if(tgtMap && tgtMap.id !== refMap.id){
      const tgtLayer = document.createElement("div");
      tgtLayer.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;cursor:grab;transform-origin:50% 50%";

      // Target layer: image (if any) + SVG room bounds on top
      const tgtUrl = ctx.helpers.mapImageUrl(tgtMap);
      if(tgtUrl){
        const ti = document.createElement("img");
        ti.src = tgtUrl;
        ti.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;object-fit:fill;display:block";
        tgtLayer.appendChild(ti);
      }
      const tgtSvgDiv = document.createElement("div");
      tgtSvgDiv.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%";
      tgtSvgDiv.innerHTML = _stackMapSVGStr(tgtMap, ctx, true, !tgtUrl);
      tgtLayer.appendChild(tgtSvgDiv);

      tgtLayer.style.opacity = String(ctx.state.maps._stackTgtOpacity || 0.55);
      tgtLayerRef = tgtLayer;

      // ONE draw path, not two. It had a matrix branch and a decomposed
      // branch, chosen by whether Point Align had run — the same two-branch
      // shape as the renderer it copied, and the reason four controls had to
      // null `_m` on one click so the picture would stop being drawn from a
      // matrix they had not updated. A placement is a placement; where it
      // lands on the reference's picture is `placementStageAffine`, and CSS
      // matrix() draws every affine there is.
      applyCurrentTransform = ()=>{
        const af = alignState.place && refPlace
          ? placementStageAffine(alignState.place, refPlace) : null;
        if (af) {
          // Stage x is a fraction of the stage WIDTH and stage y a fraction
          // of its HEIGHT, while CSS matrix() works in pixels — hence the
          // `ar` on the two cross terms.
          const ma = af.m[0], mb = af.m[2] * ar, mc = af.m[1] / ar, md = af.m[3];
          tgtLayer.style.display = "";
          tgtLayer.style.transform =
            `translate(${af.ox*100}%,${af.oy*100}%) matrix(${ma},${mb},${mc},${md},0,0)`;
        } else {
          // Unplaced, or a reference that is itself nowhere. Nothing is drawn
          // rather than something drawn at a guessed size.
          tgtLayer.style.display = "none";
        }
        updateReadout();
      };
      applyCurrentTransform();

      // A drag moves the map's ORIGIN, in metres, by the same distance the
      // cursor moved across the reference's own picture. The gesture is
      // identical; the units are the house's.
      let dragging = false, dragStartX = 0, dragStartY = 0;
      let startOX = 0, startOY = 0;
      const stageRect = ()=>stageWrap.getBoundingClientRect();
      const _setDrag = (v)=>{ dragging=v; if(ctx.state.maps) ctx.state.maps._stackDragging=v; };
      const _dragTo = (cx, cy)=>{
        const p = alignState.place; if(!p || !refPlace) return;
        const r = stageRect(); if(!r.width) return;
        const a = mapFracToMetres(refPlace, 0.5, 0.5);
        const b = mapFracToMetres(refPlace,
          0.5 + (cx - dragStartX)/r.width, 0.5 + (cy - dragStartY)/r.height);
        if(!a || !b) return;
        p.origin_x_m = startOX + (b[0] - a[0]);
        p.origin_y_m = startOY + (b[1] - a[1]);
        applyCurrentTransform();
      };
      const _dragFrom = (cx, cy)=>{
        _setDrag(true); dragStartX=cx; dragStartY=cy;
        startOX = alignState.place?.origin_x_m ?? 0;
        startOY = alignState.place?.origin_y_m ?? 0;
      };

      tgtLayer.addEventListener("mousedown",(ev)=>{
        _dragFrom(ev.clientX, ev.clientY);
        tgtLayer.style.cursor="grabbing"; ev.preventDefault();
      });
      tgtLayer.addEventListener("touchstart",(ev)=>{
        if(!ev.touches[0]) return;
        _dragFrom(ev.touches[0].clientX, ev.touches[0].clientY);
        ev.preventDefault();
      },{passive:false});
      window.addEventListener("mousemove",(ev)=>{
        if(!dragging) return;
        _dragTo(ev.clientX, ev.clientY);
      }, { signal });
      window.addEventListener("touchmove",(ev)=>{
        if(!dragging||!ev.touches[0]) return;
        _dragTo(ev.touches[0].clientX, ev.touches[0].clientY);
      },{ passive:false, signal });
      window.addEventListener("mouseup",()=>{ _setDrag(false); tgtLayer.style.cursor="grab"; }, { signal });
      window.addEventListener("touchend",()=>{ _setDrag(false); }, { signal });

      stageWrap.appendChild(tgtLayer);
    } else {
      applyCurrentTransform = ()=>{ updateReadout(); };
      applyCurrentTransform();
    }

    // Persistent pins overlay — always on top, never captures pointer events
    const pinsDiv = document.createElement("div");
    pinsDiv.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none";
    pinsLayerRef = pinsDiv;
    rebuildPins();
    stageWrap.appendChild(pinsDiv);
  };

  // Real rebuildPins — updates only the pins SVG layer without rebuilding the whole stage
  rebuildPins = () => {
    if(!pinsLayerRef) return;
    if(!ctx.state.maps._persistentPins){ pinsLayerRef.innerHTML = ""; return; }
    const refId = refSel.value;
    const refMap = maps.find(m=>m.id===refId) || null;
    if(!refMap){ pinsLayerRef.innerHTML = ""; return; }
    const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
    const awayObjs = snap?.objects
      ? Object.values(snap.objects).filter(o =>
          o.user_label && o.room && o.room !== "unknown" && o.room !== "not_home" &&
          typeof o.age_s === "number" && o.age_s > 30)
      : [];
    pinsLayerRef.innerHTML = _persistent2dPinsSVGStr(refMap.room_bounds||{}, awayObjs);
  };

  refSel.addEventListener("change", buildStage);
  tgtSel.addEventListener("change", buildStage);
  buildStage();

  // A Reference plan with no scale yet has nothing to line a plan up to (Reset and Point Align
  // refuse it): said in plain words under the buttons, with Measure for that plan.
  const noScaleRef = el("div",{"data-stack":"ref-no-scale", style:"display:none;font-size:12px;color:#fde68a;margin-top:8px;line-height:1.5"});
  const paintNoScaleRef = () => {
    const ref = maps.find(m=>m.id===refSel.value) || null;
    noScaleRef.innerHTML = "";
    noScaleRef.style.display = ref && !_placeOf(ref.id) ? "" : "none";
    if (!ref || _placeOf(ref.id)) return;
    noScaleRef.appendChild(el("span",{}, t("{plan} has no scale yet, so nothing can be lined up to it.", { plan: ref.name || t("The Reference plan") }) + " "));
    noScaleRef.appendChild(el("button",{class:"btn inline", "data-stack-go":"measure", onclick:()=>_openMeasure(ctx, ref.id, "stack")}, t("\ud83d\udccf Measure it")));
  };
  refSel.addEventListener("change", paintNoScaleRef);
  paintNoScaleRef();

  const ctrlRow = el("div",{style:"display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px"});

  // THE FOUR CONTROLS THAT USED TO NULL `_m`.
  //
  // Scale +/-, X +/- and Rotate each set `alignState._m = null` on click,
  // because the map was being drawn from a solved matrix those controls had
  // no way to update, and a decomposed edit beside a live matrix draws the
  // matrix. That was three copies of one placement — the matrix, the fields,
  // and the metre record — and it is why one click on any of these silently
  // discarded a Point Align. There is one placement now, and every control
  // edits it.
  //
  // Each turns the map about its OWN CENTRE, so the picture stays under the
  // cursor while it is resized. `_keepCentre` is the whole of that.
  const _editPlace = (fn) => {
    const p = alignState.place;
    if(!p){ ctx.toast(t("This map is not placed yet — press Reset to start it on the reference."), true); return; }
    const next = fn({ ...p });
    if(next) alignState.place = _keepCentre(p, next);
    applyCurrentTransform();
  };
  const _scaleBy = (fx, fy) => _editPlace(p => {
    const nx = p.scale_x_m * fx, ny = p.scale_y_m * fy;
    // A map with no width is not a placement, and neither is one the size of
    // the county. The bar is the same one `placement_is_readable` applies.
    if(!(nx > 0.05 && ny > 0.05 && nx < 5000 && ny < 5000)) return null;
    p.scale_x_m = nx; p.scale_y_m = ny; return p;
  });

  if(ctx.state.maps._stackArLocked === undefined) ctx.state.maps._stackArLocked = true;

  const xMinusBtn = el("button",{class:"btn inline",title:t("Stretch left/right only (horizontal squeeze/stretch)")},"X −");
  const xPlusBtn  = el("button",{class:"btn inline",title:t("Stretch left/right only (horizontal squeeze/stretch)")},"X +");
  const _setXBtnState = (locked)=>{
    xMinusBtn.disabled = locked; xMinusBtn.style.opacity = locked ? "0.3" : "";
    xPlusBtn.disabled  = locked; xPlusBtn.style.opacity  = locked ? "0.3" : "";
  };
  _setXBtnState(ctx.state.maps._stackArLocked);
  xMinusBtn.onclick = ()=>_scaleBy(1/1.05, 1);
  xPlusBtn.onclick  = ()=>_scaleBy(1.05, 1);

  const lockArBtn = el("button",{
    class:"btn inline",
    title:t("Lock aspect ratio: Scale +/− resizes both axes equally. Unlock to enable X-only stretch."),
  }, ctx.state.maps._stackArLocked ? t("Lock AR ✓") : t("Lock AR"));
  lockArBtn.style.cssText = ctx.state.maps._stackArLocked
    ? "background:#52b788;color:#071008;font-weight:700"
    : "color:#94a3b8";
  lockArBtn.onclick = ()=>{
    ctx.state.maps._stackArLocked = !ctx.state.maps._stackArLocked;
    const lk = ctx.state.maps._stackArLocked;
    lockArBtn.style.background = lk ? "#52b788" : "";
    lockArBtn.style.color      = lk ? "#071008" : "#94a3b8";
    lockArBtn.style.fontWeight = lk ? "700"     : "";
    lockArBtn.textContent      = lk ? t("Lock AR ✓") : t("Lock AR");
    _setXBtnState(lk);
  };

  const _scaleStep = ()=> ctx.state.maps._stackOutsideMode ? 1.25 : 1.05;
  ctrlRow.appendChild(el("span",{class:"muted",style:"font-size:11px;white-space:nowrap"},t("Scale:")));
  ctrlRow.appendChild(el("button",{class:"btn inline",
    onclick:()=>{ const f=_scaleStep(); _scaleBy(f, f); }},t("Scale +")));
  ctrlRow.appendChild(el("button",{class:"btn inline",
    onclick:()=>{ const f=1/_scaleStep(); _scaleBy(f, f); }},t("Scale −")));
  ctrlRow.appendChild(lockArBtn);
  ctrlRow.appendChild(xPlusBtn);
  ctrlRow.appendChild(xMinusBtn);

  // Outside map toggle — bigger steps for very large or outdoor spaces. The
  // hard 0.1x-5x limits it used to lift were limits on a stack `scale`, which
  // was a multiple of the master picture; a placement is in metres and its
  // limit is the one above, which no house reaches.
  const outsideBtn = el("button",{
    class:"btn inline",
    style: ctx.state.maps._stackOutsideMode
      ? "background:#52b788;color:#071008;font-weight:700"
      : "color:#94a3b8",
    title: t("Outside map mode: coarser steps (25% per click) for large outdoor spaces"),
    onclick: ()=>{
      ctx.state.maps._stackOutsideMode = !ctx.state.maps._stackOutsideMode;
      outsideBtn.style.background = ctx.state.maps._stackOutsideMode ? "#52b788" : "";
      outsideBtn.style.color      = ctx.state.maps._stackOutsideMode ? "#071008" : "#94a3b8";
      outsideBtn.style.fontWeight = ctx.state.maps._stackOutsideMode ? "700"     : "";
      outsideBtn.textContent      = ctx.state.maps._stackOutsideMode ? t("Outside ✓") : t("Outside map");
    }
  }, ctx.state.maps._stackOutsideMode ? t("Outside ✓") : t("Outside map"));
  ctrlRow.appendChild(outsideBtn);

  // Rotate controls
  const _turn = (deg)=>_editPlace(p => { p.rotation_rad += deg * Math.PI / 180; return p; });
  ctrlRow.appendChild(el("span",{class:"muted",style:"font-size:11px;white-space:nowrap;margin-left:8px"},t("Rotate:")));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>_turn(-15)},"−15°"));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>_turn(15)},"﹢15°"));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>_editPlace(p => { p.rotation_rad = 0; return p; })},"0°"));

  // View zoom controls (scales stage content so both maps are visible — zooming out reveals overflowed target maps)
  ctrlRow.appendChild(el("span",{class:"muted",style:"font-size:11px;white-space:nowrap;margin-left:8px"},t("View:")));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>{
    ctx.state.maps._stackViewScale = Math.max(0.2, Math.round(((ctx.state.maps._stackViewScale||1.0)-0.1)*100)/100);
    stageWrap.style.transform = `scale(${ctx.state.maps._stackViewScale})`;
  }},t("Zoom −")));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>{
    ctx.state.maps._stackViewScale = 1.0;
    stageWrap.style.transform = "scale(1)";
  }},"100%"));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>{
    ctx.state.maps._stackViewScale = Math.min(2.0, Math.round(((ctx.state.maps._stackViewScale||1.0)+0.1)*100)/100);
    stageWrap.style.transform = `scale(${ctx.state.maps._stackViewScale})`;
  }},t("Zoom +")));

  // Opacity controls (how transparent the draggable target layer is)
  ctrlRow.appendChild(el("span",{class:"muted",style:"font-size:11px;white-space:nowrap;margin-left:8px"},t("Opacity:")));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>{
    ctx.state.maps._stackTgtOpacity = Math.max(0.05, Math.round(((ctx.state.maps._stackTgtOpacity||0.55)-0.1)*100)/100);
    if(tgtLayerRef) tgtLayerRef.style.opacity = String(ctx.state.maps._stackTgtOpacity);
  }},"▼"));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>{
    ctx.state.maps._stackTgtOpacity = 0.55;
    if(tgtLayerRef) tgtLayerRef.style.opacity = "0.55";
  }},"50%"));
  ctrlRow.appendChild(el("button",{class:"btn inline", onclick:()=>{
    ctx.state.maps._stackTgtOpacity = Math.min(0.95, Math.round(((ctx.state.maps._stackTgtOpacity||0.55)+0.1)*100)/100);
    if(tgtLayerRef) tgtLayerRef.style.opacity = String(ctx.state.maps._stackTgtOpacity);
  }},"▲"));

  // Reset — back to the seed placement: on the reference, at its width, this
  // picture's own shape. It is also how an unplaced map gets a first
  // position, so it is the one control that works with no placement loaded.
  ctrlRow.appendChild(el("button",{class:"btn inline",style:"margin-left:8px", onclick:()=>{
    const tgtMap = maps.find(m=>m.id===(alignState.targetId||tgtSel.value));
    const seed = tgtMap && _seedPlace(tgtMap, alignState.refId||refSel.value);
    if(!seed){ ctx.toast(t("The Reference plan has no scale yet: measure it first (Measure it, below)."), true); return; }
    alignState.place = seed;
    applyCurrentTransform();
  }},t("Reset")));

  // ── Point Align ────────────────────────────────────────────────────────────
  // Opens a MODAL OVERLAY (position:fixed) for side-by-side point matching.
  // Completely decoupled from the maps view render cycle — no re-render guard
  // needed. The modal manages its own DOM and state; on Compute or Cancel it
  // simply removes itself and writes results to alignState.

  // ── Gaussian Elimination Helper ────────────────────────────────────────────
  // Solves the normal equations AᵀA·x = Aᵀb via partial-pivot Gaussian elim.
  // Returns solution array of length K, or null if singular.
  const _gaussSolve = (ATA, ATb) => {
    const K = ATA.length;
    const M = ATA.map((r, i) => [...r, ATb[i]]);
    for (let col = 0; col < K; col++) {
      let maxR = col;
      for (let r = col + 1; r < K; r++)
        if (Math.abs(M[r][col]) > Math.abs(M[maxR][col])) maxR = r;
      [M[col], M[maxR]] = [M[maxR], M[col]];
      if (Math.abs(M[col][col]) < 1e-12) return null;
      for (let r = col + 1; r < K; r++) {
        const f = M[r][col] / M[col][col];
        for (let c2 = col; c2 <= K; c2++) M[r][c2] -= f * M[col][c2];
      }
    }
    const x = Array(K).fill(0);
    for (let r = K - 1; r >= 0; r--) {
      x[r] = M[r][K];
      for (let c2 = r + 1; c2 < K; c2++) x[r] -= M[r][c2] * x[c2];
      x[r] /= M[r][r];
    }
    return x;
  };

  // ── Affine Transform Solver (_solvePtAlign) ───────────────────────────────
  //
  // Fits 6-DOF affine matrix [m11,m12,m21,m22,dx,dy] directly in normalised
  // [0,1]² space.  Returns the RAW matrix alongside decomposed CSS params.
  //
  // MODEL (centred at 0.5):
  //   ref_x - 0.5 = m11·(tgt_x-0.5) + m12·(tgt_y-0.5) + dx
  //   ref_y - 0.5 = m21·(tgt_x-0.5) + m22·(tgt_y-0.5) + dy
  //
  // The raw matrix [m11,m12,m21,m22] is used for the CSS matrix() transform
  // (guaranteed correct — no decomposition needed).  Decomposed params
  // (scale, rotation, scaleX_adj) are also returned for display/manual controls.
  const _solvePtAlign = (refPts, tgtPts, ar) => {
    ar = ar || 1;
    const n = Math.min(refPts.length, tgtPts.length);
    if (n < 3) return null;
    const cx = 0.5, cy = 0.5;
    const K = 6;
    const ATA = Array.from({ length: K }, () => Array(K).fill(0));
    const ATb = Array(K).fill(0);
    for (let i = 0; i < n; i++) {
      const u = tgtPts[i].x - cx, v = tgtPts[i].y - cy;
      const bx = refPts[i].x - cx, by = refPts[i].y - cy;
      const r1 = [u, v, 0, 0, 1, 0];
      const r2 = [0, 0, u, v, 0, 1];
      for (let j = 0; j < K; j++) {
        for (let k = 0; k < K; k++) ATA[j][k] += r1[j] * r1[k] + r2[j] * r2[k];
        ATb[j] += r1[j] * bx + r2[j] * by;
      }
    }
    const x = _gaussSolve(ATA, ATb);
    if (!x) return null;
    const m11 = x[0], m12 = x[1], m21 = x[2], m22 = x[3], dx = x[4], dy = x[5];
    // AR-aware decomposition: CSS rotate works in pixel space, so the matrix
    // [[m11,m12],[m21,m22]] maps to CSS [[cos·sx, -sin·sy·ar],[sin·sx/ar, cos·sy]].
    // Recover θ, sx, sy from these relationships:
    const rotation = Math.atan2(m21 * ar, m11) * 180 / Math.PI;
    const sx = Math.sqrt(m11 * m11 + m21 * m21 * ar * ar);
    const sy = Math.sqrt(m12 * m12 / (ar * ar) + m22 * m22);
    const scale = sy;
    const scaleX_adj = sx > 0 && sy > 0 ? sx / sy : 1.0;
    // RMS residual using the raw matrix (always exact — no decomposition error)
    let res = 0;
    for (let i = 0; i < n; i++) {
      const u = tgtPts[i].x - cx, v = tgtPts[i].y - cy;
      const predX = m11 * u + m12 * v + cx + dx;
      const predY = m21 * u + m22 * v + cy + dy;
      res += (predX - refPts[i].x) ** 2 + (predY - refPts[i].y) ** 2;
    }
    return { x_offset: dx, y_offset: dy, scale, rotation, scaleX_adj,
      residual: Math.sqrt(res / n), _m: [m11, m12, m21, m22] };
  };

  // ── Rigid Similarity Solver (_solvePtAlignRigid) ────────────────────────
  //
  // 4-DOF: translation + rotation + uniform scale.  The design matrix models
  // the CSS transform directly so that a = s·cos(θ) and b = s·sin(θ) produce
  // the correct CSS behaviour even on non-square images.
  //
  // TWO aspect ratios, and they are NOT interchangeable.  Both pictures are
  // drawn into one stage with object-fit:fill and the stage is sized to the
  // REFERENCE map's ratio `ar`, so the target arrives pre-stretched by ar/arT.
  // "Rigid" has to mean uniform in the TARGET's own pixels — that is what
  // leaves its picture undistorted — so the target's v terms carry `arT` and
  // only the reference's own y term carries `ar`.
  //
  // INVARIANT: a placed map's world footprint has its OWN image's aspect.
  // Passing one ratio in for both breaks it — the reconstruction below then
  // yields m11 === m22, which pins the placed footprint's aspect to `ar`
  // whatever the target's picture is, so every metre read back through the
  // placement is wrong by arT/ar.  On a 1600x853 map point-aligned against a
  // 930x850 one that is a 42% axis disagreement and a floor 33% short on its
  // long axis (issue #62, rjbutler).  arT === ar reduces to the one-ratio
  // form exactly, so an align between same-shaped pictures is unchanged.
  //
  // CSS rigid model in normalised coords (ar = reference height/width,
  // arT = target height/width):
  //   ref_x - 0.5 = a·u - b·arT·v + dx            where u = tgt_x−0.5
  //   ref_y - 0.5 = b/ar·u + a·(arT/ar)·v + dy            v = tgt_y−0.5
  //
  // 4 unknowns: [a, b, dx, dy].
  const _solvePtAlignRigid = (refPts, tgtPts, ar, arT) => {
    ar = ar || 1;
    // arT gets NO default.  Falling back to `ar` here would hand any caller
    // that forgets the argument the one-ratio model back — the defect itself,
    // and silently, because the solve then succeeds and writes a placement of
    // the wrong shape.  A caller that does not know the target's own aspect
    // has nothing to solve, so it is refused the way everything else in this
    // solver is refused.  (It is also the only divisor of `arR` below.)
    if (!(arT > 0)) return null;
    const n = Math.min(refPts.length, tgtPts.length);
    if (n < 2) return null;
    const cx = 0.5, cy = 0.5;
    const arR = arT / ar;  // exactly 1 when the two pictures share a shape
    const K = 4;
    const ATA = Array.from({ length: K }, () => Array(K).fill(0));
    const ATb = Array(K).fill(0);
    for (let i = 0; i < n; i++) {
      const u = tgtPts[i].x - cx, v = tgtPts[i].y - cy;
      const bx = refPts[i].x - cx, by = refPts[i].y - cy;
      // Design rows that exactly match the CSS rigid transform model:
      const r1 = [u, -arT * v, 1, 0];      // x equation
      const r2 = [arR * v, u / ar,  0, 1]; // y equation
      for (let j = 0; j < K; j++) {
        for (let k = 0; k < K; k++) ATA[j][k] += r1[j] * r1[k] + r2[j] * r2[k];
        ATb[j] += r1[j] * bx + r2[j] * by;
      }
    }
    const x = _gaussSolve(ATA, ATb);
    if (!x) return null;
    const a = x[0], b = x[1], dx = x[2], dy = x[3];
    // The AR-aware decomposition of the matrix below — decomposeFracMatrix's,
    // so the fields written beside `_m` keep describing ONE footprint and the
    // preview's scale(sc·stretch, sc) draws what Apply then stores.
    const scale = Math.sqrt(a * a + b * b) * arR;
    const scaleX_adj = 1 / arR;
    const rotation = Math.atan2(b, a) * 180 / Math.PI;
    // Compute raw matrix coefficients for CSS matrix() transform
    const m11 = a, m12 = -b * arT, m21 = b / ar, m22 = a * arR;
    // RMS residual using raw matrix (exact)
    let res = 0;
    for (let i = 0; i < n; i++) {
      const u2 = tgtPts[i].x - cx, v2 = tgtPts[i].y - cy;
      const predX = m11 * u2 + m12 * v2 + cx + dx;
      const predY = m21 * u2 + m22 * v2 + cy + dy;
      res += (predX - refPts[i].x) ** 2 + (predY - refPts[i].y) ** 2;
    }
    return { x_offset: dx, y_offset: dy, scale, rotation, scaleX_adj,
      residual: Math.sqrt(res / n), _m: [m11, m12, m21, m22] };
  };

  // ── Point Align Modal ─────────────────────────────────────────────────────
  // Opens a full-screen fixed overlay for side-by-side point matching.
  // Completely self-contained — owns its own DOM, state, and lifecycle.
  // No re-render guard needed; the modal sits on top of everything and
  // removes itself on Compute or Cancel. The maps view never knows it existed.
  const _openPointAlignModal = () => {
    const refMap = maps.find(m => m.id === refSel.value);
    const tgtMap = maps.find(m => m.id === tgtSel.value);
    if (!refMap) { ctx.toast(t("Select a reference map first"), true); return; }
    if (!tgtMap || tgtMap.id === refMap.id) { ctx.toast(t("Select a different target map"), true); return; }
    // The align needs the reference to BE somewhere: the solve maps target
    // fractions onto reference fractions, and turning that into a placement
    // needs the reference's own metres. Refused here, before any points are
    // placed, rather than after the Compute the Apply would then reject.
    if (!_placeOf(refMap.id)) {
      ctx.toast(t("The Reference plan has no scale yet: measure it first, or line it up to a measured plan."), true);
      return;
    }

    // ── Local state (lives only while modal is open) ──
    const refPts = [];
    const tgtPts = [];
    let phase = "ref";
    let bake = false;
    let fullTransform = false; // OFF = rigid (no skew); ON = full affine (can lean)

    // ── Modal root (position:fixed covers the viewport) ──
    const overlay = document.createElement("div");
    overlay.style.cssText = "position:fixed;top:0;left:0;right:0;bottom:0;z-index:99999;" +
      "background:#0a0f0a;display:flex;flex-direction:column;color:#e2e8f0;" +
      "font-family:var(--ha-font-family,Roboto,sans-serif);font-size:13px";

    // Helper: get map image URL with cache-buster
    const _mapUrl = (map) => ctx.helpers.mapImageUrl(map);

    // Helper: close modal (and give the focus back: dialog_keys.js)
    let _release = null;
    const _close = () => { try { overlay.remove(); } catch (_e) {} if (_release) { const r = _release; _release = null; r(); } };

    // ── Toolbar (top bar) ──
    const toolbar = document.createElement("div");
    toolbar.style.cssText = "padding:10px 16px;background:#071210;border-bottom:1px solid #1e4976;" +
      "display:flex;align-items:center;gap:10px;flex-wrap:wrap;flex-shrink:0";

    // Reference aspect ratio — used for BOTH panels so coordinates share the same space.
    const _refIW = refMap.image?.width || 800;
    const _refIH = refMap.image?.height || 600;
    const _refAR = _refIW / _refIH;  // width/height ratio (e.g. 1.33 for 800x600)

    // ── Map panels container ──
    const panelsRow = document.createElement("div");
    panelsRow.style.cssText = "flex:1;display:flex;gap:8px;padding:8px;overflow:hidden;min-height:0;align-items:start";

    // ── Rebuild UI (called after every point click, undo, clear) ──
    const _rebuild = () => {
      // -- Toolbar --
      toolbar.innerHTML = "";
      const pairs = Math.min(refPts.length, tgtPts.length);
      const placing = phase === "ref" ? t("Reference") : t("Target");
      const nextPt = phase === "ref" ? refPts.length + 1 : tgtPts.length + 1;
      const phaseColor = phase === "ref" ? "#52b788" : "#f59e0b";

      const title = document.createElement("span");
      title.style.cssText = "font-weight:700;font-size:14px;color:#7dd3fc";
      title.textContent = t("Point Align");
      toolbar.appendChild(title);

      const status = document.createElement("span");
      status.style.cssText = "font-size:12px;font-weight:600;color:" + phaseColor;
      status.textContent = t("Place point {n} on {plan}", { n: nextPt, plan: placing });
      toolbar.appendChild(status);

      const badge = document.createElement("span");
      badge.style.cssText = "font-size:10px;padding:2px 8px;border-radius:4px;background:#1a2e1a;color:#52b788";
      badge.textContent = pairs + " pair" + (pairs !== 1 ? "s" : "");
      toolbar.appendChild(badge);

      // Spacer
      const spacer = document.createElement("div");
      spacer.style.cssText = "flex:1";
      toolbar.appendChild(spacer);

      // Undo button
      const undoBtn = document.createElement("button");
      undoBtn.className = "btn inline";
      undoBtn.style.cssText = "font-size:11px;padding:3px 10px;color:#e2e8f0;background:#162016;border:1px solid #2d5a2d;border-radius:4px;cursor:pointer";
      undoBtn.textContent = t("Undo");
      undoBtn.onclick = () => {
        if (phase === "ref" && refPts.length > 0) refPts.pop();
        else if (phase === "tgt" && tgtPts.length > 0) tgtPts.pop();
        else if (refPts.length >= tgtPts.length && refPts.length > 0) refPts.pop();
        else if (tgtPts.length > 0) tgtPts.pop();
        _rebuild();
      };
      toolbar.appendChild(undoBtn);

      // Clear button
      const clearBtn = document.createElement("button");
      clearBtn.className = "btn inline";
      clearBtn.style.cssText = "font-size:11px;padding:3px 10px;color:#e2e8f0;background:#162016;border:1px solid #2d5a2d;border-radius:4px;cursor:pointer";
      clearBtn.textContent = t("Clear");
      clearBtn.onclick = () => { refPts.length = 0; tgtPts.length = 0; phase = "ref"; _rebuild(); };
      toolbar.appendChild(clearBtn);

      // Bake checkbox
      const bakeLabel = document.createElement("label");
      bakeLabel.style.cssText = "display:inline-flex;align-items:center;gap:4px;font-size:11px;color:#94a3b8;cursor:pointer;user-select:none";
      const bakeCb = document.createElement("input");
      bakeCb.type = "checkbox";
      bakeCb.checked = bake;
      bakeCb.style.cssText = "width:14px;height:14px;accent-color:#52b788;cursor:pointer";
      bakeCb.onchange = () => { bake = bakeCb.checked; };
      // Baking writes a new picture: an administrator's to do.
      if (ctx.hass?.user?.is_admin === false) {
        bake = false; bakeCb.checked = false; bakeCb.disabled = true;
        bakeLabel.title = t("Only an administrator can add or change floor plans.");
      }
      bakeLabel.appendChild(bakeCb);
      bakeLabel.appendChild(document.createTextNode(t("Bake")));
      toolbar.appendChild(bakeLabel);

      // Full transform checkbox — OFF (default) = rigid (translate + rotate + scale only),
      // ON = full 6-DOF affine (allows non-uniform stretch / skew / "leaning" output)
      const ftLabel = document.createElement("label");
      ftLabel.style.cssText = "display:inline-flex;align-items:center;gap:4px;font-size:11px;color:#94a3b8;cursor:pointer;user-select:none";
      const ftCb = document.createElement("input");
      ftCb.type = "checkbox";
      ftCb.checked = fullTransform;
      ftCb.style.cssText = "width:14px;height:14px;accent-color:#f59e0b;cursor:pointer";
      ftCb.onchange = () => { fullTransform = ftCb.checked; };
      ftLabel.appendChild(ftCb);
      ftLabel.appendChild(document.createTextNode(t("Full transform")));
      toolbar.appendChild(ftLabel);

      // Compute button
      const canCompute = pairs >= 3;
      const computeBtn = document.createElement("button");
      computeBtn.style.cssText = "font-size:12px;padding:4px 16px;font-weight:600;border-radius:4px;cursor:pointer;border:1px solid " +
        (canCompute ? "#52b788;background:#1b4a2e;color:#e2e8f0" : "#333;background:#1a1a1a;color:#555");
      computeBtn.disabled = !canCompute;
      computeBtn.textContent = canCompute ? t("Compute ({n} pairs)", { n: pairs }) : t("Need 3+ pairs");
      computeBtn.onclick = () => {
        try {
          computeBtn.disabled = true;
          computeBtn.textContent = t("Computing...");
          const arHW = _refIH / _refIW;  // height/width for isotropic space
          const arTgt = (tgtMap.image?.height || 600) / (tgtMap.image?.width || 800);
          const result = fullTransform
            ? _solvePtAlign(refPts, tgtPts, arHW)              // 6-DOF affine (allows skew)
            : _solvePtAlignRigid(refPts, tgtPts, arHW, arTgt); // 4-DOF rigid (no skew)
          if (!result) {
            ctx.toast(t("Could not compute — points may be collinear"), true);
            computeBtn.disabled = false;
            computeBtn.textContent = t("Compute ({n} pairs)", { n: pairs });
            return;
          }
          // Sanitize
          const _sane = (v, def, lo, hi) => { const nn = Number(v); return (isFinite(nn) && nn >= lo && nn <= hi) ? nn : def; };
          const rScale    = _sane(Math.round(result.scale * 10000) / 10000, 1.0, 0.01, 100);
          const rRotation = _sane(Math.round(result.rotation * 100) / 100, 0, -360, 360);
          const rStretch  = _sane(Math.round((result.scaleX_adj || 1.0) * 10000) / 10000, 1.0, 0.01, 100);
          const rDx       = _sane(Math.round(result.x_offset * 10000) / 10000, 0, -10, 10);
          const rDy       = _sane(Math.round(result.y_offset * 10000) / 10000, 0, -10, 10);
          const resPct    = _sane(Math.round((result.residual || 0) * 1000) / 10, 0, 0, 999);

          // Raw matrix from solver (guaranteed correct — no decomposition involved)
          const rawM = result._m || [1, 0, 0, 1]; // [m11, m12, m21, m22]
          console.log("[PtAlign] AR(H/W)=" + arHW.toFixed(4) + " refImage=" + _refIW + "x" + _refIH);
          console.log("[PtAlign] Decomposed: dx=" + rDx + " dy=" + rDy + " scale=" + rScale +
            " rot=" + rRotation + " stretch=" + rStretch + " residual=" + resPct + "%");
          console.log("[PtAlign] Raw matrix: [" + rawM.map(v => v.toFixed(6)).join(", ") + "]");
          for (let _d = 0; _d < Math.min(refPts.length, tgtPts.length); _d++) {
            console.log("[PtAlign] Pair " + (_d+1) + ": ref=(" +
              refPts[_d].x.toFixed(4) + "," + refPts[_d].y.toFixed(4) + ") tgt=(" +
              tgtPts[_d].x.toFixed(4) + "," + tgtPts[_d].y.toFixed(4) + ")");
          }

          // Per-point residuals using the RAW matrix (exact, no decomposition)
          // `dist` is in fractions of the reference picture's width and height,
          // which read as "%" of nothing anyone could see: each point's error
          // is shown in the reference's metres (`m`; it is placed, or the
          // modal would not have opened). The colours still go by `pct`.
          const refPl = _placeOf(refMap.id);
          const _atM = (fx, fy) => mapFracToMetres(refPl, fx, fy) || [0, 0];
          const perPoint = [];
          const n = Math.min(refPts.length, tgtPts.length);
          for (let i = 0; i < n; i++) {
            const u = tgtPts[i].x - 0.5, v = tgtPts[i].y - 0.5;
            const predX = rawM[0] * u + rawM[1] * v + 0.5 + rDx;
            const predY = rawM[2] * u + rawM[3] * v + 0.5 + rDy;
            const dx2 = predX - refPts[i].x;
            const dy2 = predY - refPts[i].y;
            const dist = Math.sqrt(dx2 * dx2 + dy2 * dy2);
            const pm = _atM(predX, predY), rm = _atM(refPts[i].x, refPts[i].y);
            perPoint.push({ idx: i + 1, dist, pct: Math.round(dist * 1000) / 10,
              m: Math.hypot(pm[0] - rm[0], pm[1] - rm[1]),
              predX, predY, refX: refPts[i].x, refY: refPts[i].y });
            console.log("[PtAlign] Pt " + (i+1) + ": pred=(" +
              predX.toFixed(4) + "," + predY.toFixed(4) + ") ref=(" +
              refPts[i].x.toFixed(4) + "," + refPts[i].y.toFixed(4) + ") err=" + dist.toFixed(6));
          }

          // Self-test: create synthetic points with a known transform, solve, verify
          const _selfTest = () => {
            // Generated through BOTH ratios, because a generator that uses the
            // reference's for the target's v terms can only ever confirm the
            // one case where the two agree — which is the case issue #62 was
            // not. testS is the scale in the TARGET's own pixels, so the
            // decomposed scale the solver hands back is testS·arT/ar.
            const testAr = arHW, testArT = arTgt, testR = testArT / testAr;
            const testTheta = 12 * Math.PI / 180, testS = 1.08, testDx = 0.03, testDy = -0.02;
            const expScale = testS * testR, expStretch = 1 / testR;
            const testM11 = testS * Math.cos(testTheta);
            const testM12 = -testS * Math.sin(testTheta) * testArT;
            const testM21 = testS * Math.sin(testTheta) / testAr;
            const testM22 = testS * Math.cos(testTheta) * testR;
            const srcPts = [{x:0.2,y:0.3},{x:0.8,y:0.3},{x:0.5,y:0.8},{x:0.3,y:0.6},{x:0.7,y:0.7}];
            const genRef = srcPts.map(p => {
              const u = p.x-0.5, v = p.y-0.5;
              return {x: testM11*u + testM12*v + testDx + 0.5, y: testM21*u + testM22*v + testDy + 0.5};
            });
            const r1 = fullTransform
              ? _solvePtAlign(genRef, srcPts, testAr)
              : _solvePtAlignRigid(genRef, srcPts, testAr, testArT);
            if (r1) {
              const scaleErr = Math.abs(r1.scale - expScale);
              const stretchErr = Math.abs((r1.scaleX_adj || 1) - expStretch);
              const rotErr = Math.abs(r1.rotation - 12);
              const dxErr = Math.abs(r1.x_offset - testDx);
              const dyErr = Math.abs(r1.y_offset - testDy);
              const ok = scaleErr < 0.001 && stretchErr < 0.001 && rotErr < 0.1 && dxErr < 0.001 && dyErr < 0.001;
              console.log("[PtAlign SELF-TEST] " + (ok ? "PASS" : "FAIL") +
                " scale:" + r1.scale.toFixed(4) + "(exp " + expScale.toFixed(4) + ")" +
                " stretch:" + (r1.scaleX_adj || 1).toFixed(4) + "(exp " + expStretch.toFixed(4) + ")" +
                " rot:" + r1.rotation.toFixed(2) +
                "(exp 12) dx:" + r1.x_offset.toFixed(4) + "(exp 0.03) dy:" + r1.y_offset.toFixed(4) + "(exp -0.02)" +
                " residual:" + r1.residual.toFixed(8));
              if (r1._m) console.log("[PtAlign SELF-TEST] rawM: [" + r1._m.map(v=>v.toFixed(6)).join(", ") +
                "] expected: [" + [testM11,testM12,testM21,testM22].map(v=>v.toFixed(6)).join(", ") + "]");
            } else {
              console.log("[PtAlign SELF-TEST] FAIL — solver returned null");
            }
          };
          try { _selfTest(); } catch(e) { console.error("[PtAlign SELF-TEST] Error:", e); }

          // ── Show preview instead of immediately applying ──
          _showPreview(rDx, rDy, rScale, rRotation, rStretch, resPct, pairs, perPoint, rawM, arHW);
        } catch (err) {
          console.error("[PtAlign] Compute error:", err);
          ctx.toast(t("Compute error: {why}", { why: ctx.helpers.errorText(err) }), true);
          computeBtn.disabled = false;
          computeBtn.textContent = t("Compute ({n} pairs)", { n: pairs });
        }
      };
      toolbar.appendChild(computeBtn);

      // Cancel button
      const cancelBtn = document.createElement("button");
      cancelBtn.style.cssText = "font-size:11px;padding:3px 10px;color:#f87171;background:#1a0808;border:1px solid #7f1d1d;border-radius:4px;cursor:pointer";
      cancelBtn.textContent = t("Cancel");
      cancelBtn.onclick = _close;
      toolbar.appendChild(cancelBtn);

      // -- Panels --
      panelsRow.innerHTML = "";

      const _buildPanel = (map, label, color, pts, which) => {
        const panel = document.createElement("div");
        panel.style.cssText = "flex:1;display:flex;flex-direction:column;border:2px solid " + color +
          ";border-radius:8px;overflow:hidden;min-width:200px;background:#071008";

        // Header
        const hdr = document.createElement("div");
        hdr.style.cssText = "padding:6px 10px;background:" + color + "15;display:flex;align-items:center;gap:8px;flex-shrink:0";
        const lbl = document.createElement("span");
        lbl.style.cssText = "font-weight:700;font-size:12px;color:" + color;
        lbl.textContent = label;
        hdr.appendChild(lbl);
        const nm = document.createElement("span");
        nm.style.cssText = "font-size:11px;color:#94a3b8";
        nm.textContent = map.name || map.id;
        hdr.appendChild(nm);
        if (phase === which) {
          const arrow = document.createElement("span");
          arrow.style.cssText = "font-size:10px;color:" + color + ";font-weight:700;border:1px solid " + color + ";padding:1px 6px;border-radius:4px";
          arrow.textContent = t("Click here");
          hdr.appendChild(arrow);
        }
        panel.appendChild(hdr);

        // Map stage — BOTH panels use the REFERENCE map's aspect ratio so
        // click coordinates share the same coordinate space for the solver.
        // Images are stretched with object-fit:fill to match.
        // IMPORTANT: width/height are both auto so aspect-ratio controls sizing
        // while max-width/max-height constrain without distortion. If we used
        // width:100% with max-height, the AR would break when max-height clips,
        // producing wrong click coordinates for edge/corner points.
        const stage = document.createElement("div");
        stage.style.cssText = "position:relative;width:auto;height:auto;max-width:100%;" +
          "max-height:calc(100vh - 120px);aspect-ratio:" + _refAR + ";background:#071008";

        // Image — stretched to fill the shared-AR container
        const url = _mapUrl(map);
        if (url) {
          const img = document.createElement("img");
          img.src = url;
          img.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;object-fit:fill;display:block;pointer-events:none";
          stage.appendChild(img);
        }

        // Point markers — simple numbered circles using absolutely positioned divs
        for (let i = 0; i < pts.length; i++) {
          const p = pts[i];
          const marker = document.createElement("div");
          marker.style.cssText = "position:absolute;width:20px;height:20px;border-radius:50%;" +
            "background:" + color + "44;border:2px solid " + color + ";display:flex;align-items:center;" +
            "justify-content:center;font-size:10px;font-weight:700;color:" + color + ";pointer-events:none;" +
            "transform:translate(-50%,-50%);left:" + (p.x * 100) + "%;top:" + (p.y * 100) + "%";
          marker.textContent = String(i + 1);
          stage.appendChild(marker);
        }

        // Click catcher — covers the stage exactly
        // Only accepts clicks when this panel matches the current phase.
        // Prevents pair mismatch when user accidentally double-clicks one side.
        const catcher = document.createElement("div");
        catcher.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;z-index:5;" +
          (phase === which ? "cursor:crosshair" : "cursor:not-allowed;opacity:0.3");
        catcher.addEventListener("click", (ev) => {
          if (phase !== which) {
            ctx.toast(phase === "ref" ? t("Click the Reference map (left = ref, right = target)") : t("Click the Target map (left = ref, right = target)"), true);
            return;
          }
          const rect = catcher.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          const px = (ev.clientX - rect.left) / rect.width;
          const py = (ev.clientY - rect.top) / rect.height;
          if (px < 0 || px > 1 || py < 0 || py > 1) return;
          if (which === "ref") {
            if (refPts.length >= 8) { ctx.toast(t("Max 8 points")); return; }
            refPts.push({ x: px, y: py });
            phase = "tgt";
          } else {
            if (tgtPts.length >= 8) { ctx.toast(t("Max 8 points")); return; }
            tgtPts.push({ x: px, y: py });
            phase = "ref";
          }
          _rebuild();
        });
        stage.appendChild(catcher);

        panel.appendChild(stage);
        return panel;
      };

      panelsRow.appendChild(_buildPanel(refMap, t("Reference"), "#52b788", refPts, "ref"));
      panelsRow.appendChild(_buildPanel(tgtMap, t("Target"), "#f59e0b", tgtPts, "tgt"));

      // Help text at the bottom of toolbar
      const help = document.createElement("div");
      help.style.cssText = "width:100%;font-size:10px;color:#64748b;margin-top:4px";
      help.textContent = t("Click the same real-world point on both maps. Auto-alternates. 3+ pairs required to Compute.");
      toolbar.appendChild(help);
    };

    // ── Shared CSS transform generator ────────────────────────────────────
    // SINGLE source of truth: both preview and Apply/buildStage use this
    // exact string to position the target.  No matrix(), no _m — just the
    // decomposed translate → rotate → scale(sx, sy) that CSS handles natively.
    const _buildTransformCSS = (dx, dy, rot, sc, stretch) => {
      const sx = sc * (stretch || 1);
      return "translate(" + (dx * 100) + "%," + (dy * 100) + "%) rotate(" + rot + "deg) scale(" + sx + "," + sc + ")";
    };

    // Compute where a target-local normalised point ends up after the
    // decomposed CSS transform, in the stage's normalised [0,1]² coords.
    // This lets us place diagnostic dots that MUST visually coincide with
    // the CSS-transformed image pixels — if they don't, the CSS is wrong.
    const _transformPt = (tx, ty, dx, dy, rot, sc, stretch, arHW_) => {
      const sx = sc * (stretch || 1), sy = sc;
      const r = rot * Math.PI / 180;
      const u = tx - 0.5, v = ty - 0.5;
      // CSS pixel-space: rotate(scale(u,v)) then translate, around center.
      // In normalised coords the AR enters via pixel ↔ normalised conversion.
      const su = sx * u, sv = sy * v;
      const rx = Math.cos(r) * su - Math.sin(r) * sv * arHW_;
      const ry = Math.sin(r) * su / arHW_ + Math.cos(r) * sv;
      return [rx + 0.5 + dx, ry + 0.5 + dy];
    };

    // ── Preview screen — shows the computed alignment before applying ──────
    const _showPreview = (rDx, rDy, rScale, rRotation, rStretch, resPct, pairs, perPoint, rawM, arHW) => {
      // Replace the point-picking UI with a preview of the result
      toolbar.innerHTML = "";
      panelsRow.innerHTML = "";

      // Build the CSS string — SAME formula used by Apply and buildStage
      const cssTransform = _buildTransformCSS(rDx, rDy, rRotation, rScale, rStretch);
      console.log("[PtAlign Preview] CSS: " + cssTransform);

      // -- Toolbar: result summary + Apply/Discard buttons --
      const title = document.createElement("span");
      title.style.cssText = "font-weight:700;font-size:14px;color:#7dd3fc";
      title.textContent = t("Preview");
      toolbar.appendChild(title);

      // The residual in the reference's metres: the RMS of the per-point
      // errors the chips below show, as `resPct` is the RMS of the fractions.
      // The rating still goes by `resPct`, unchanged. It is a share of the
      // reference picture's width AND depth, so in metres a limit depends on
      // the direction: from the placement's least stretch to its greatest
      // (the plan's depth and width, unless it leans). `ptLimits` says so.
      const resM = perPoint.length ? Math.sqrt(perPoint.reduce((s, p) => s + p.m * p.m, 0) / perPoint.length) : 0;
      const resText = resM.toFixed(2) + " m";
      const [stretchLo, stretchHi] = (() => {
        const pl = _placeOf(refMap.id);
        const c = mapFracToMetres(pl, 0, 0), ex = mapFracToMetres(pl, 1, 0), ey = mapFracToMetres(pl, 0, 1);
        if (!c || !ex || !ey) return [0, 0];
        // The singular values of the fraction-to-metre map (its two columns).
        const ux = ex[0] - c[0], uy = ex[1] - c[1], vx = ey[0] - c[0], vy = ey[1] - c[1];
        const a = ux * ux + uy * uy, b = vx * vx + vy * vy, ab = ux * vx + uy * vy;
        const r = Math.sqrt((a - b) * (a - b) + 4 * ab * ab);
        return [Math.sqrt(Math.max(0, (a + b - r) / 2)), Math.sqrt((a + b + r) / 2)];
      })();
      const _limM = (f) => {
        const lo = (f * stretchLo).toFixed(2), hi = (f * stretchHi).toFixed(2);
        return (lo === hi ? lo : lo + "\u2013" + hi) + " m";
      };
      const ptLimits = _limM(0.05).includes("\u2013")
        ? t("For this plan: Excellent under {good}, Fair under {fair} (the limits are a share of its width and depth, so they depend on the direction).", { good: _limM(0.02), fair: _limM(0.05) })
        : t("For this plan: Excellent under {good}, Fair under {fair}.", { good: _limM(0.02), fair: _limM(0.05) });

      const stats = document.createElement("span");
      stats.style.cssText = "font-size:11px;color:#94a3b8";
      stats.textContent = t("{n} pairs | residual {res} | scale {scale} | rot {deg}°", { n: pairs, res: resText, scale: rScale.toFixed(3), deg: rRotation.toFixed(1) }) +
        (Math.abs(rStretch - 1.0) > 0.005 ? " | " + t("stretch {pct}%", { pct: Math.round(rStretch * 100) }) : "");
      toolbar.appendChild(stats);

      // Residual quality badge
      const qBadge = document.createElement("span");
      const qColor = resPct < 2 ? "#52b788" : resPct < 5 ? "#f59e0b" : "#f87171";
      const qLabel = resPct < 2 ? t("Excellent") : resPct < 5 ? t("Fair") : t("Poor");
      qBadge.style.cssText = "font-size:10px;padding:2px 8px;border-radius:4px;background:" + qColor + "22;color:" + qColor + ";border:1px solid " + qColor + "44";
      qBadge.textContent = qLabel;
      qBadge.title = ptLimits;
      toolbar.appendChild(qBadge);

      const spacer = document.createElement("div");
      spacer.style.cssText = "flex:1";
      toolbar.appendChild(spacer);

      // Back button — go back to point placement
      const backBtn = document.createElement("button");
      backBtn.style.cssText = "font-size:11px;padding:3px 12px;color:#e2e8f0;background:#162016;border:1px solid #2d5a2d;border-radius:4px;cursor:pointer";
      backBtn.textContent = t("Back");
      backBtn.onclick = () => _rebuild();
      toolbar.appendChild(backBtn);

      // Apply button — stores ONLY decomposed values (same ones used for CSS above)
      const applyBtn = document.createElement("button");
      applyBtn.style.cssText = "font-size:12px;padding:4px 16px;font-weight:600;border-radius:4px;cursor:pointer;" +
        "border:1px solid #52b788;background:#1b4a2e;color:#e2e8f0";
      applyBtn.textContent = bake ? t("Bake & Apply") : t("Apply");
      applyBtn.onclick = () => {
        if (bake && tgtMap.image && tgtMap.image.filename) {
          // A BAKE puts the whole align into the PIXELS, so what is left for
          // the placement is a translation. The backend composes the baked op
          // into the record itself (`pixel_op` below → async_recompute_
          // transform_for_map), so nothing is written here: the record it
          // computes is the answer and a second one written from the panel
          // would be the second copy this release deletes.
          _close();
          buildStage();
          const bakeImg = new Image();
          bakeImg.crossOrigin = "anonymous";
          bakeImg.onload = () => {
            try {
              const ow = bakeImg.naturalWidth, oh = bakeImg.naturalHeight;
              const rad = rRotation * Math.PI / 180;
              const cosA = Math.abs(Math.cos(rad)), sinA = Math.abs(Math.sin(rad));
              // bsx != bsy whenever the two pictures are different shapes: an
              // align across shapes IS an anisotropic pixel stretch, and the
              // baked PNG has to carry it or the image comes out the wrong
              // shape (issue #62).  A ROTATED bake used to drop the map's
              // metric transform here — a general affine, which the
              // five-field record could not hold — and the toast below asked
              // for a re-measure.  The record carries σ now, so model_store
              // composes it instead and the map stays measured; the toast is
              // still wired for the ops that genuinely cannot be composed.
              const bsx = rScale * rStretch, bsy = rScale;
              const nw = Math.ceil(ow * bsx * cosA + oh * bsy * sinA);
              const nh = Math.ceil(ow * bsx * sinA + oh * bsy * cosA);
              const canvas = document.createElement("canvas");
              canvas.width = nw; canvas.height = nh;
              const cc = canvas.getContext("2d");
              cc.translate(nw / 2, nh / 2); cc.rotate(rad); cc.scale(bsx, bsy);
              cc.drawImage(bakeImg, -ow / 2, -oh / 2);
              const b64 = canvas.toDataURL("image/png").split(",")[1];
              ctx.actions.mapsReplaceImage({
                map_id: tgtMap.id, png_base64: b64, width: nw, height: nh,
                pixel_op: { deg: rRotation, sx: bsx, sy: bsy },
              })
                .then((res) => {
                  if(res && res.scale_invalidated){
                    ctx.toast(t("Baked, but the map scale could not survive rotation + stretch — re-measure the map."), true);
                  } else {
                    ctx.toast(t("Baked ({n} pairs, residual {res})", { n: pairs, res: resText }));
                  }
                })
                .catch(e => ctx.toast(t("Bake upload failed: {why}", { why: ctx.helpers.errorText(e) }), true));
            } catch (de) { ctx.toast(t("Bake draw failed: {why}", { why: String(de) }), true); }
          };
          bakeImg.onerror = () => ctx.toast(t("Bake failed — image load error"), true);
          bakeImg.src = _mapUrl(tgtMap);
        } else {
          // ── Compose the solve with the reference's PLACEMENT ──
          //
          // The solver maps target fraction → reference fraction. Where a
          // reference fraction IS, in metres, is the reference's record. So
          // the target's placement is that composition, read off its two
          // metre columns — one decomposition, the one `placementFromColumns`
          // performs, mirroring the backend's.
          //
          // It composed two WORLD AFFINES and wrote back stack fields plus a
          // matrix plus a decomposition: three descriptions of one placement,
          // written together and updated apart. `worldAffine`,
          // `composeAffine`, `invertAffine`, `decomposeFracMatrix` and
          // `stackFieldsFromAffine` existed only to keep those three in step
          // and are all deleted.
          const refP = _placeOf(refMap.id);
          if (!refP) { ctx.toast(t("The reference map has no placement — measure it first."), true); return; }
          const toRefFrac = (u, v) => [
            rawM[0]*(u-0.5) + rawM[1]*(v-0.5) + 0.5 + rDx,
            rawM[2]*(u-0.5) + rawM[3]*(v-0.5) + 0.5 + rDy,
          ];
          const atM = (u, v) => { const f = toRefFrac(u, v); return mapFracToMetres(refP, f[0], f[1]); };
          const o = atM(0, 0), ex = atM(1, 0), ey = atM(0, 1);
          const solved = (o && ex && ey) ? placementFromColumns(
            o, [ex[0]-o[0], ex[1]-o[1]], [ey[0]-o[0], ey[1]-o[1]]) : null;
          if (!solved) { ctx.toast(t("That align is singular — the points are collinear."), true); return; }
          alignState.place = solved;
          if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("point_align_applied");
          _close();
          buildStage();
          ctx.toast(t("Aligned ({n} pairs, residual {res})", { n: pairs, res: resText }));
        }
      };
      toolbar.appendChild(applyBtn);

      // Discard button
      const discardBtn = document.createElement("button");
      discardBtn.style.cssText = "font-size:11px;padding:3px 10px;color:#f87171;background:#1a0808;border:1px solid #7f1d1d;border-radius:4px;cursor:pointer";
      discardBtn.textContent = t("Discard");
      discardBtn.onclick = _close;
      toolbar.appendChild(discardBtn);

      // -- Preview panel: both maps overlaid with the computed transform --
      const previewPanel = document.createElement("div");
      previewPanel.style.cssText = "flex:1;align-self:stretch;display:flex;flex-direction:column;align-items:center;" +
        "padding:16px;overflow:auto;min-height:0";

      const previewStage = document.createElement("div");
      previewStage.style.cssText = "position:relative;width:100%;max-width:500px;aspect-ratio:" + _refAR +
        ";background:#071008;border:2px solid #1e4976;border-radius:8px;overflow:visible";

      // Reference map layer (bottom) — shown FLAT
      const refUrl = _mapUrl(refMap);
      if (refUrl) {
        const ri = document.createElement("img");
        ri.src = refUrl;
        ri.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;object-fit:fill;display:block;pointer-events:none;opacity:0.6";
        previewStage.appendChild(ri);
      }
      const refLabel = document.createElement("div");
      refLabel.style.cssText = "position:absolute;top:4px;left:6px;font-size:10px;color:#52b788;font-weight:700;z-index:3;background:#071008aa;padding:1px 6px;border-radius:3px";
      refLabel.textContent = t("Ref: {name}", { name: refMap.name || refMap.id });
      previewStage.appendChild(refLabel);

      // Target map layer — uses THE SAME decomposed CSS as Apply/buildStage
      const tgtUrl = _mapUrl(tgtMap);
      if (tgtUrl) {
        const tgtLayer = document.createElement("div");
        tgtLayer.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;" +
          "transform-origin:50% 50%;opacity:0.55;pointer-events:none";
        tgtLayer.style.transform = cssTransform;
        const ti = document.createElement("img");
        ti.src = tgtUrl;
        ti.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;object-fit:fill;display:block";
        tgtLayer.appendChild(ti);
        previewStage.appendChild(tgtLayer);
      }
      const tgtLabel = document.createElement("div");
      tgtLabel.style.cssText = "position:absolute;top:4px;right:6px;font-size:10px;color:#f59e0b;font-weight:700;z-index:3;background:#071008aa;padding:1px 6px;border-radius:3px";
      tgtLabel.textContent = t("Tgt: {name}", { name: tgtMap.name || tgtMap.id });
      previewStage.appendChild(tgtLabel);

      // Diagnostic markers on the FLAT reference layer (no transform on this div)
      const markerLayer = document.createElement("div");
      markerLayer.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;z-index:5";
      for (const pp of (perPoint || [])) {
        // Reference point (green circle) — where the point should be
        const refDot = document.createElement("div");
        refDot.style.cssText = "position:absolute;width:14px;height:14px;border-radius:50%;border:2px solid #52b788;" +
          "background:#52b78844;transform:translate(-50%,-50%);font-size:8px;color:#52b788;text-align:center;line-height:10px;" +
          "left:" + (pp.refX * 100) + "%;top:" + (pp.refY * 100) + "%";
        refDot.textContent = String(pp.idx);
        refDot.title = "Ref " + pp.idx + " (" + pp.refX.toFixed(3) + "," + pp.refY.toFixed(3) + ")";
        markerLayer.appendChild(refDot);

        // Predicted position via DECOMPOSED transform (yellow) — should overlap green
        const [predXd, predYd] = _transformPt(
          tgtPts[pp.idx - 1].x, tgtPts[pp.idx - 1].y,
          rDx, rDy, rRotation, rScale, rStretch, arHW);
        const predDot = document.createElement("div");
        predDot.style.cssText = "position:absolute;width:14px;height:14px;border-radius:50%;border:2px solid #f59e0b;" +
          "background:#f59e0b44;transform:translate(-50%,-50%);font-size:8px;color:#f59e0b;text-align:center;line-height:10px;" +
          "left:" + (predXd * 100) + "%;top:" + (predYd * 100) + "%";
        predDot.textContent = String(pp.idx);
        predDot.title = "Decomposed pred " + pp.idx + " (" + predXd.toFixed(3) + "," + predYd.toFixed(3) + ")";
        markerLayer.appendChild(predDot);
      }

      // Target corner markers — four cyan dots showing exactly where the CSS places
      // the target's corners.  These MUST visually coincide with the transformed
      // target image's corners; if they don't, we have a CSS rendering mismatch.
      for (const [cx, cy, label] of [[0,0,"TL"],[1,0,"TR"],[1,1,"BR"],[0,1,"BL"]]) {
        const [wx, wy] = _transformPt(cx, cy, rDx, rDy, rRotation, rScale, rStretch, arHW);
        const cd = document.createElement("div");
        cd.style.cssText = "position:absolute;width:10px;height:10px;border-radius:50%;background:#0ff;border:1px solid #088;" +
          "transform:translate(-50%,-50%);z-index:6;opacity:0.8;left:" + (wx * 100) + "%;top:" + (wy * 100) + "%";
        cd.title = "Tgt " + label + " (" + wx.toFixed(3) + "," + wy.toFixed(3) + ")";
        markerLayer.appendChild(cd);
      }
      previewStage.appendChild(markerLayer);

      previewPanel.appendChild(previewStage);

      // ── Canvas verification — draws the transform using Canvas 2D API ──
      // This COMPLETELY bypasses CSS transforms.  If the canvas looks right
      // but the CSS overlay doesn't, the bug is in CSS.  If the canvas is
      // ALSO wrong, the solver math has a bug.
      const canvasTitle = document.createElement("div");
      canvasTitle.style.cssText = "margin-top:12px;font-size:11px;color:#64748b;text-align:center";
      canvasTitle.textContent = t("Canvas verification (no CSS transforms):");
      previewPanel.appendChild(canvasTitle);

      const cvs = document.createElement("canvas");
      const cvsW = 600, cvsH = Math.round(600 * arHW);
      cvs.width = cvsW; cvs.height = cvsH;
      cvs.style.cssText = "border:1px solid #1e4976;border-radius:4px;max-width:100%";
      previewPanel.appendChild(cvs);

      // Load both images and draw
      const refImg = new Image(); refImg.crossOrigin = "anonymous";
      const tgtImg = new Image(); tgtImg.crossOrigin = "anonymous";
      let refLoaded = false, tgtLoaded = false;
      const _drawCanvas = () => {
        if (!refLoaded || !tgtLoaded) return;
        const cc = cvs.getContext("2d");
        // Reference image: fill canvas
        cc.globalAlpha = 0.6;
        cc.drawImage(refImg, 0, 0, cvsW, cvsH);
        // Target image: apply transform using Canvas 2D API
        cc.globalAlpha = 0.5;
        cc.save();
        const cxP = cvsW / 2, cyP = cvsH / 2;
        // translate(dx, dy) — in pixel space
        cc.translate(rDx * cvsW, rDy * cvsH);
        // Now rotate + scale around center
        cc.translate(cxP, cyP);
        cc.rotate(rRotation * Math.PI / 180);
        cc.scale(rScale * rStretch, rScale);
        cc.translate(-cxP, -cyP);
        cc.drawImage(tgtImg, 0, 0, cvsW, cvsH);
        cc.restore();
        // Draw ref points (green circles)
        cc.globalAlpha = 1.0;
        for (let i = 0; i < (perPoint || []).length; i++) {
          const pp = perPoint[i];
          cc.beginPath();
          cc.arc(pp.refX * cvsW, pp.refY * cvsH, 6, 0, 2 * Math.PI);
          cc.strokeStyle = "#52b788"; cc.lineWidth = 2; cc.stroke();
          cc.fillStyle = "#52b78866"; cc.fill();
        }
        // Draw predicted tgt positions (yellow circles) — via decomposed math
        for (let i = 0; i < (perPoint || []).length; i++) {
          const pp = perPoint[i];
          const [predXd, predYd] = _transformPt(
            tgtPts[pp.idx - 1].x, tgtPts[pp.idx - 1].y,
            rDx, rDy, rRotation, rScale, rStretch, arHW);
          cc.beginPath();
          cc.arc(predXd * cvsW, predYd * cvsH, 4, 0, 2 * Math.PI);
          cc.strokeStyle = "#f59e0b"; cc.lineWidth = 2; cc.stroke();
          cc.fillStyle = "#f59e0b66"; cc.fill();
        }
        console.log("[PtAlign Canvas] drawn. cvsW=" + cvsW + " cvsH=" + cvsH +
          " arHW=" + arHW.toFixed(4) + " dx=" + rDx + " dy=" + rDy +
          " rot=" + rRotation + " scale=" + rScale + " stretch=" + rStretch);
      };
      refImg.onload = () => { refLoaded = true; _drawCanvas(); };
      tgtImg.onload = () => { tgtLoaded = true; _drawCanvas(); };
      if (_mapUrl(refMap)) refImg.src = _mapUrl(refMap);
      if (_mapUrl(tgtMap)) tgtImg.src = _mapUrl(tgtMap);

      // Zoom controls
      let pvMaxW = 500;
      const zoomRow = document.createElement("div");
      zoomRow.style.cssText = "margin-top:6px;display:flex;gap:6px;justify-content:center;align-items:center";
      const _pvZoomBtn = (label, fn) => {
        const b = document.createElement("button");
        b.style.cssText = "font-size:11px;padding:2px 10px;color:#e2e8f0;background:#162016;border:1px solid #2d5a2d;border-radius:4px;cursor:pointer";
        b.textContent = label;
        b.onclick = fn;
        return b;
      };
      zoomRow.appendChild(_pvZoomBtn(t("Zoom \u2212"), () => {
        pvMaxW = Math.max(300, pvMaxW - 200);
        previewStage.style.maxWidth = pvMaxW + "px";
      }));
      zoomRow.appendChild(_pvZoomBtn(t("Fit"), () => {
        pvMaxW = 500;
        previewStage.style.maxWidth = "500px";
      }));
      zoomRow.appendChild(_pvZoomBtn(t("Zoom +"), () => {
        pvMaxW = Math.min(3000, pvMaxW + 300);
        previewStage.style.maxWidth = pvMaxW + "px";
      }));
      previewPanel.appendChild(zoomRow);

      // Parameter readout below preview
      const readout = document.createElement("div");
      readout.style.cssText = "margin-top:8px;font-size:11px;color:#64748b;text-align:center;font-family:monospace";
      readout.textContent = "X:" + rDx.toFixed(4) + "  Y:" + rDy.toFixed(4) +
        "  Scale:" + rScale.toFixed(4) + "  Rot:" + rRotation.toFixed(1) + "\u00b0" +
        (Math.abs(rStretch - 1.0) > 0.005 ? "  Stretch:" + rStretch.toFixed(4) : "") +
        "  | CSS: " + cssTransform;
      previewPanel.appendChild(readout);

      // Per-point residual breakdown
      if (perPoint && perPoint.length) {
        const ppDiv = document.createElement("div");
        ppDiv.style.cssText = "margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;justify-content:center";
        for (const pp of perPoint) {
          const ppColor = pp.pct < 1 ? "#52b788" : pp.pct < 3 ? "#f59e0b" : "#f87171";
          const chip = document.createElement("span");
          chip.style.cssText = "font-size:10px;padding:2px 6px;border-radius:3px;font-family:monospace;" +
            "background:" + ppColor + "18;color:" + ppColor + ";border:1px solid " + ppColor + "44";
          chip.textContent = t("Pt {n}: {m} m", { n: pp.idx, m: pp.m.toFixed(2) });
          chip.title = t("Point pair {n} — {m} m between the point and where the fit puts it (lower = better fit)", { n: pp.idx, m: pp.m.toFixed(2) });
          ppDiv.appendChild(chip);
        }
        previewPanel.appendChild(ppDiv);
        const lim = document.createElement("div");
        lim.style.cssText = "margin-top:4px;font-size:10px;color:#64748b;text-align:center";
        lim.textContent = ptLimits;
        previewPanel.appendChild(lim);
        const worstPt = perPoint.reduce((a, b) => b.pct > a.pct ? b : a, perPoint[0]);
        if (worstPt.pct > 3) {
          const tip = document.createElement("div");
          tip.style.cssText = "margin-top:4px;font-size:10px;color:#f59e0b;text-align:center";
          tip.textContent = t("Point {n} has high error ({m} m). Consider going Back and re-placing it.", { n: worstPt.idx, m: worstPt.m.toFixed(2) });
          previewPanel.appendChild(tip);
        }
      }

      for (const c of previewPanel.children) c.style.flexShrink = "0";
      panelsRow.appendChild(previewPanel);
    };

    // What to click, said once under the toolbar: between two floors, only what runs through both is the same point.
    const guide = document.createElement("div");
    guide.setAttribute("data-point-align", "guide");
    guide.style.cssText = "padding:6px 16px;background:#071210;border-bottom:1px solid #12301f;font-size:12px;color:#94a3b8;line-height:1.5;flex-shrink:0";
    guide.textContent = (refMap.floor_id || "") !== (tgtMap.floor_id || "")
      ? t("These plans are of different floors. Click what runs through both: the corners of the stairwell, an elevator or chimney, a plumbing wall, the outside corners of the house. Three or more, spread well apart, fit best; furniture and inside doors don't line up between floors.")
      : t("Click the same real spot on each plan: wall corners and door frames. Three or more, spread well apart, fit best.");

    // Assemble modal and render
    overlay.appendChild(toolbar);
    overlay.appendChild(guide);
    overlay.appendChild(panelsRow);
    _rebuild();

    // Escape key closes modal
    const _onKey = (e) => { if (e.key === "Escape") { _close(); document.removeEventListener("keydown", _onKey); } };
    document.addEventListener("keydown", _onKey);

    // Attach to the nearest shadow root (HA custom panel) or body as fallback
    const root = card.getRootNode();
    if (root && root !== document) {
      root.appendChild(overlay);
    } else {
      document.body.appendChild(overlay);
    }
    // It takes the focus and Tab stays inside it while it is open; Escape is its own, above.
    if (KEYS) _release = KEYS.holdKeys(overlay, { modal: true });
  };

  // Point Align button — opens the modal overlay
  const ptAlignBtn = el("button",{class:"btn inline",style:"background:#0a1a2a;border-color:#1e4976;color:#7dd3fc;font-size:11px;padding:3px 12px", onclick: _openPointAlignModal}, t("Point Align"));
  alignHdrRow.appendChild(ptAlignBtn);
  // Suggest a fit: where this plan would sit over the Reference plan's floor, worked out from the rooms traced on it
  // (padspan_ha/maps_fit_suggest). Only SHOWN here, like a Point Align: it is saved by Save, or not at all.
  const fitBtn = el("button",{class:"btn inline","data-stack":"fit",style:"font-size:11px;padding:3px 12px",title:t("Works out where this plan sits over the Reference plan's floor from the rooms drawn on both. Check it, then Save."), onclick: async ()=>{
    const refId = alignState.refId||refSel.value, tgtId = alignState.targetId||tgtSel.value, cur = alignState.place || _placeOf(tgtId);
    const tele = (w) => { if (ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("fit_suggest:" + w); };
    if(!refId || !tgtId || refId === tgtId || !cur){ ctx.toast(t("Choose a Reference plan and a different, measured plan to line up first."), true); return; }
    fitBtn.disabled = true;
    let r = null;
    try { r = await ctx.actions.callWS({ type:"padspan_ha/maps_fit_suggest", map_id: tgtId, ref_map_id: refId }); } catch (_e) { r = null; }
    fitBtn.disabled = false;
    if(!r || !r.fit){
      tele("none");
      ctx.toast(t("No fit to suggest: it needs two or more rooms drawn on this plan and three or more on the Reference plan's floor, and one clear best place. Use Point Align instead."), true);
      return;
    }
    tele("shown");
    alignState.place = { ...cur, origin_x_m: r.fit.origin_x_m, origin_y_m: r.fit.origin_y_m, rotation_rad: r.fit.rotation_rad };
    buildStage();
    ctx.toast(t("Suggested fit shown: check the walls against the Reference plan, then Save, or Reset to go back."));
  }}, t("Suggest a fit"));
  alignHdrRow.appendChild(fitBtn);

  // Conflict warning div (created early so save/tie-in closures can reference it)
  const warnDiv = el("div",{style:"display:none;margin-top:12px;padding:12px;border-radius:8px;background:#1a0d00;border:1px solid #d97706;font-size:12px"});

  // Tie-in list div
  const tieInListDiv = el("div",{style:"margin-top:6px"});

  // THE COMMIT. One call, and it can refuse.
  //
  // An align used to be a "cosmetic" stack write that the metre record could
  // not see; it is a placement, so it goes through `fabric_map_reanchor` —
  // the one writer that preflights the calibration pins and writes NOTHING
  // if the new placement would strand most of them off the map. That guard
  // was written for a deliberate re-anchor and it is correct here for the
  // same reason: this is a Save button, not a mouseup. The drag moves
  // nothing on disk, so a writer that can decline never meets a live gesture,
  // and the decline arrives as a sentence the owner can act on instead of a
  // map that silently snaps back.
  //
  // `ref_map_id` is still recorded. It is provenance — what this map was
  // aligned against — and nothing reads it for geometry.
  const performSave = async (override) => {
    const tId = alignState.targetId || tgtSel.value;
    const tM  = (ctx.state.maps.list||[]).find(m=>m.id===tId) || maps.find(m=>m.id===tId);
    if(!tM) throw new Error(t("No target map selected"));
    const place = override || alignState.place;
    if(!place) throw new Error(t("This map is not placed yet — press Reset to start it on the reference."));
    try {
      await ctx.actions.callWS({
        type: "padspan_ha/fabric_map_reanchor", map_id: tM.id,
        origin_x_m: place.origin_x_m, origin_y_m: place.origin_y_m,
        scale_x_m: place.scale_x_m, scale_y_m: place.scale_y_m,
        rotation_rad: place.rotation_rad, shear_rad: place.shear_rad,
      });
      if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("map_placement_committed");
    } catch(e) {
      if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("map_placement_refused");
      throw e;
    }
    const rId = alignState.refId || refSel.value;
    if(rId && rId !== tM.id && (tM.stack||{}).ref_map_id !== rId){
      await ctx.actions.mapsUpdateQuiet({ map_id: tM.id, stack: _stackPatch(tM.stack, { ref_map_id: rId }) });
    }
    alignState.place = { ...place };
    await ctx.actions.modelRefresh();
    warnDiv.style.display = "none";
  };

  // Render tie-in chips below ctrlRow
  const renderTieIns = () => {
    tieInListDiv.innerHTML = "";
    const tId2 = alignState.targetId || tgtSel.value;
    const tM2  = (ctx.state.maps.list||[]).find(m=>m.id===tId2) || maps.find(m=>m.id===tId2);
    const tieIns2 = (tM2?.stack?.tie_ins)||[];
    if(!tieIns2.length) return;
    const allM2 = ctx.state.maps.list||maps;
    const row2 = el("div",{style:"display:flex;gap:6px;flex-wrap:wrap;align-items:center"});
    row2.appendChild(el("span",{style:"font-size:11px;color:#64748b;white-space:nowrap"},t("Tie-ins:")));
    for(const ti of tieIns2){
      const rM3 = allM2.find(m=>m.id===ti.ref_map_id);
      const rN  = rM3 ? (rM3.name||rM3.id) : (ti.ref_map_id||"?");
      const chip = el("span",{style:"display:inline-flex;align-items:center;gap:4px;padding:2px 8px;background:#0a2a1a;border:1px solid #2d6a4f;border-radius:12px;font-size:11px;color:#52b788"});
      chip.appendChild(document.createTextNode(t("Tied: {name}", { name: rN })));
      const delX = el("button",{style:"background:none;border:none;color:#64748b;cursor:pointer;font-size:11px;padding:0 0 0 4px;line-height:1",
        onclick: async(ev3)=>{
          ev3.stopPropagation();
          const tId3 = alignState.targetId || tgtSel.value;
          const tM3  = (ctx.state.maps.list||[]).find(m=>m.id===tId3) || maps.find(m=>m.id===tId3);
          if(!tM3) return;
          const newTIs = ((tM3?.stack?.tie_ins)||[]).filter(t=>t.ref_map_id !== ti.ref_map_id);
          const newStk3 = _stackPatch(tM3.stack, { tie_ins: newTIs });
          try {
            await ctx.actions.mapsUpdateQuiet({ map_id: tM3.id, stack: newStk3 });
            ctx.toast(t("Tie-in removed"));
            renderTieIns();
          } catch(e3){ ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e3) }), true); }
        }},"×");
      chip.appendChild(delX);
      row2.appendChild(chip);
    }
    tieInListDiv.appendChild(row2);
  };

  // Save alignment — checks stored tie-ins and lists downstream dependents.
  //
  // The three thresholds are METRES now, not a weighted blend of "% offset",
  // "% scale" and "degrees". They were three different units summed into one
  // percentage, and none of them could see a mirror or a lean — so a map the
  // tie-in put on the other side of the house scored zero and saved silently.
  const saveAlignBtn = el("button",{class:"btn inline", onclick: async (ev)=>{
    const btn = ev.currentTarget;
    const tId = alignState.targetId || tgtSel.value;
    const tM  = (ctx.state.maps.list||[]).find(m=>m.id===tId) || maps.find(m=>m.id===tId);
    if(!tM){ ctx.toast(t("No target map selected."), true); return; }
    if(!alignState.place){ ctx.toast(t("This map is not placed yet — press Reset to start it on the reference."), true); return; }
    const allM = ctx.state.maps.list||maps;
    const escN = s => String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");

    const conflicts = _checkAlignConflicts(alignState.place, tM, allM);
    // Downstream: other maps that have a tie-in pointing TO this map
    const downstream = allM.filter(m =>
      m.id !== tM.id && (m.stack?.tie_ins||[]).some(ti => ti.ref_map_id === tM.id)
    );
    const downstreamNames = downstream.map(m => m.name||m.id);
    const _run = async (place, label) => {
      btn.disabled = true; btn.textContent = t("Saving…");
      try {
        await performSave(place);
        ctx.toast(t("Alignment saved ✔") + label + (downstreamNames.length
          ? "\n" + t("↳ Downstream maps may need re-checking: {maps}", { maps: downstreamNames.join(", ") }) : ""));
      }
      catch(e){ ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
      finally { try{ btn.disabled=false; btn.textContent=t("Save Alignment"); }catch(_){} }
    };

    if(!conflicts.length){ await _run(null, ""); return; }
    // Everything within a metre of every tie-in: average silently.
    if(conflicts.every(c=>c.gapM < TIE_MINOR_M)){
      const avg = _averageAlignWithTieIns(alignState.place, (tM?.stack?.tie_ins)||[]);
      await _run(avg, " " + t("(minor variance averaged with tie-ins)"));
      return;
    }
    const hasModerate = conflicts.some(c=>c.gapM < TIE_MAJOR_M);
    let html = `<div style="font-weight:600;color:#f59e0b;margin-bottom:8px">${escN(t("⚠ Alignment Conflicts Detected"))}</div>`;
    html += `<div style="color:#cbd5e1;margin-bottom:8px;font-size:11px">${escN(t("This position differs from stored tie-in relationships for {map}:", { map: tM.name||tM.id }))}</div>`;
    html += `<ul style="margin:0 0 10px 14px;padding:0;color:#94a3b8;font-size:11px">`;
    for(const c of conflicts){
      const sev = c.gapM >= TIE_MAJOR_M ? "color:#f87171" : "color:#fbbf24";
      html += `<li style="margin-bottom:3px">${escN(t("Tied to \"{map}\":", { map: c.refName }))} `
        + `<span style="${sev}">${escN(t("{m} m from where that tie-in puts this map", { m: c.gapM.toFixed(2) }))}</span></li>`;
    }
    html += `</ul>`;
    if(downstreamNames.length){
      html += `<div style="margin-bottom:10px;padding:7px 10px;border-radius:6px;background:#0a1a2a;border:1px solid #2563eb;font-size:11px;color:#93c5fd">`;
      html += `<strong>${escN(t("↓ Downstream maps tied to \"{map}\":", { map: tM.name||tM.id }))}</strong> `;
      html += downstreamNames.map(n=>`<strong>${escN(n)}</strong>`).join(", ");
      html += `<div style="color:#64748b;margin-top:3px">${escN(t("Moving this map will invalidate their tie-in constraints. Re-check and update them after saving."))}</div>`;
      html += `</div>`;
    }
    html += `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">`;
    if(hasModerate) html += `<button id="_wAvgBtn" class="btn inline" style="background:#0a2a1a;border-color:#52b788">${escN(t("Average & Save"))}</button>`;
    html += `<button id="_wOvrBtn" class="btn inline" style="background:#7f1d1d;border-color:#dc2626">${escN(t("Override & Save"))}</button>`;
    html += `<button id="_wCxlBtn" class="btn inline">${escN(t("Cancel"))}</button>`;
    html += `</div>`;
    warnDiv.innerHTML = html;
    warnDiv.style.display = "block";
    warnDiv.querySelector("#_wOvrBtn").onclick = async()=>{
      warnDiv.style.display="none";
      await _run(null, " " + t("(override)"));
    };
    const avgBtn = warnDiv.querySelector("#_wAvgBtn");
    if(avgBtn) avgBtn.onclick = async()=>{
      warnDiv.style.display="none";
      const avg = _averageAlignWithTieIns(alignState.place, (tM?.stack?.tie_ins)||[]);
      await _run(avg, " " + t("(averaged with tie-ins)"));
    };
    warnDiv.querySelector("#_wCxlBtn").onclick = ()=>{ warnDiv.style.display="none"; };
  }},t("Save Alignment"));
  ctrlRow.appendChild(saveAlignBtn);

  // ── Add Tie-in Button ──
  // A tie-in records the PLACEMENT this map had when it was checked against a
  // particular reference, plus a date. Several of them from different
  // references make a constraint network, and a later Save that disagrees
  // with them is either averaged (within a metre) or warned about.
  const addTieInBtn = el("button",{class:"btn inline",style:"margin-left:4px;background:#0a2a1a;border-color:#2d6a4f",
    onclick: async()=>{
      const tId = alignState.targetId || tgtSel.value;
      const tM  = (ctx.state.maps.list||[]).find(m=>m.id===tId) || maps.find(m=>m.id===tId);
      if(!tM){ ctx.toast(t("No target map selected."), true); return; }
      if(!alignState.place){ ctx.toast(t("This map is not placed yet — nothing to tie."), true); return; }
      const rId = alignState.refId || refSel.value;
      const existing = (tM?.stack?.tie_ins)||[];
      // Replace any existing tie-in for the same ref
      const filtered = existing.filter(ti=>ti.ref_map_id !== rId);
      const newTieIns = [...filtered, {
        ref_map_id: rId,
        date: new Date().toISOString().slice(0,10),
        ...alignState.place,
      }];
      const newStk = _stackPatch(tM.stack, { tie_ins: newTieIns });
      try {
        await ctx.actions.mapsUpdateQuiet({ map_id: tM.id, stack: newStk });
        ctx.toast(t("Tie-in added ✔"));
        renderTieIns();
      } catch(e){ ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
    }},t("+ Tie-in"));
  ctrlRow.appendChild(addTieInBtn);

  card.appendChild(ctrlRow);
  card.appendChild(noScaleRef);
  card.appendChild(warnDiv);
  card.appendChild(tieInListDiv);
  renderTieIns();

  // ── Emergency Tie-in Recovery ──────────────────────────────────────────────
  const recovDetailPanel = el("div",{style:"display:none;margin-top:8px;padding:12px;border-radius:8px;background:#140800;border:1px solid #7f1d1d;font-size:12px"});
  const recovBtn = el("button",{class:"btn inline",
    style:"margin-top:10px;background:#1a0800;border-color:#7f1d1d;color:#fca5a5",
    onclick: ()=>{
      const allM = ctx.state.maps.list||maps;
      const plans = _emergencyRecoverTieIns(allM, ctx.state.model);
      if(!plans.length){
        recovDetailPanel.style.display = "none";
        ctx.toast(t("No inconsistent tie-ins found — network looks healthy ✔"));
        return;
      }
      const escR = s => String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
      const totalRemoved = plans.reduce((s,p)=>s+p.removedTieIns.length, 0);
      let html = `<div style="font-weight:600;color:#f87171;margin-bottom:8px">${escR(t("🚑 Emergency Tie-in Recovery"))}</div>`;
      html += `<div style="color:#cbd5e1;margin-bottom:10px;font-size:11px">${escR(tn(totalRemoved, "Found 1 inconsistent tie-in.", "Found {n} inconsistent tie-ins.") + " " + tn(plans.length, "Maps affected: 1.", "Maps affected: {n}.") + " " + t("Only the most consistent cluster will be kept."))}</div>`;
      html += `<div style="margin-bottom:10px">`;
      for(const p of plans){
        const mapName = escR(p.map.name||p.map.id);
        html += `<div style="padding:7px 0;border-bottom:1px solid #2a1000">`;
        html += `<div style="color:#e2e8f0;font-weight:600">${mapName}</div>`;
        html += `<div style="color:#94a3b8;font-size:11px;margin-top:2px">${escR(p.reason)}</div>`;
        if(p.removedTieIns.length){
          const rmN = p.removedTieIns.map(ti=>{ const rm=allM.find(x=>x.id===ti.ref_map_id); return `"${escR(rm?rm.name||rm.id:ti.ref_map_id||"?")}"`;});
          html += `<div style="color:#f87171;font-size:11px;margin-top:2px">${escR(t("✕ Remove:"))} ${rmN.join(", ")}</div>`;
        }
        if(p.keptTieIns.length){
          const kpN = p.keptTieIns.map(ti=>{ const km=allM.find(x=>x.id===ti.ref_map_id); return `"${escR(km?km.name||km.id:ti.ref_map_id||"?")}"`;});
          html += `<div style="color:#52b788;font-size:11px;margin-top:2px">${escR(t("✔ Keep:"))} ${kpN.join(", ")}</div>`;
        } else {
          html += `<div style="color:#f59e0b;font-size:11px;margin-top:2px">${escR(t("All tie-ins removed (all conflict with saved position)"))}</div>`;
        }
        html += `</div>`;
      }
      html += `</div>`;
      html += `<div style="display:flex;gap:8px;align-items:center">`;
      html += `<button id="_rConfBtn" class="btn inline" style="background:#7f1d1d;border-color:#dc2626">${escR(t("Confirm Recovery"))}</button>`;
      html += `<button id="_rCxlBtn" class="btn inline">${escR(t("Cancel"))}</button>`;
      html += `</div>`;
      recovDetailPanel.innerHTML = html;
      recovDetailPanel.style.display = "block";
      recovDetailPanel.querySelector("#_rCxlBtn").onclick = ()=>{ recovDetailPanel.style.display="none"; };
      recovDetailPanel.querySelector("#_rConfBtn").onclick = async ()=>{
        const confBtn = recovDetailPanel.querySelector("#_rConfBtn");
        confBtn.disabled=true; confBtn.textContent=t("Recovering…");
        try{
          for(const p of plans){
            const freshMap = (ctx.state.maps.list||maps).find(m=>m.id===p.map.id)||p.map;
            await ctx.actions.mapsUpdateQuiet({ map_id: freshMap.id, stack: _stackPatch(freshMap.stack, { tie_ins: p.keptTieIns }) });
          }
          recovDetailPanel.style.display="none";
          renderTieIns();
          ctx.toast(tn(totalRemoved, "Recovery complete ✔ — removed 1 outlier tie-in", "Recovery complete ✔ — removed {n} outlier tie-ins"));
        } catch(e){
          ctx.toast(t("Recovery failed: {why}", { why: ctx.helpers.errorText(e) }), true);
          try{ confBtn.disabled=false; confBtn.textContent=t("Confirm Recovery"); }catch(_){}
        }
      };
    }}, t("🚑 Emergency Recovery"));
  card.appendChild(recovBtn);
  card.appendChild(recovDetailPanel);

  // ── Section 3: 3D Isometric Preview ───────────────────────────────────────
  card.appendChild(el("div",{class:"muted",style:"margin-top:24px;font-size:13px;font-weight:600"},t("Tilted map preview")));
  card.appendChild(el("div",{class:"muted",style:"font-size:12px;margin-top:2px"},t("Shows all uploaded floor plans stacked by their assigned level. Use the slider to focus on one floor.")));

  // Floor focus slider
  if(ctx.state.maps._stackIsoFocus  === undefined) ctx.state.maps._stackIsoFocus  = ctx.state.settings?.maps_iso_focus  ?? null;
  if(ctx.state.maps._stackFloorGap  === undefined) ctx.state.maps._stackFloorGap  = ctx.state.settings?.maps_iso_floor_gap ?? 200;
  if(ctx.state.maps._stackHorizGap  === undefined) ctx.state.maps._stackHorizGap  = ctx.state.settings?.maps_iso_horiz_gap ?? 0;
  const sortedIsoLevels = [...new Set(maps.map(m=>m.stack?.z_level||0))].sort((a,b)=>a-b);
  const focusLbl = el("span",{style:"font-size:12px;color:#94a3b8;min-width:80px;display:inline-block"}, t("All floors"));
  const focusSlider = document.createElement("input");
  focusSlider.type = "range"; focusSlider.min = "0"; focusSlider.max = String(sortedIsoLevels.length);
  focusSlider.style.cssText = "width:130px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  focusSlider.value = ctx.state.maps._stackIsoFocus === null ? "0"
    : String(sortedIsoLevels.indexOf(ctx.state.maps._stackIsoFocus) + 1);

  // Layer spacing slider
  const gapLbl = el("span",{style:"font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right"},
    String(ctx.state.maps._stackFloorGap));
  const gapSlider = document.createElement("input");
  gapSlider.type = "range"; gapSlider.min = "60"; gapSlider.max = "340"; gapSlider.step = "10";
  gapSlider.style.cssText = "width:130px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  gapSlider.value = String(ctx.state.maps._stackFloorGap);

  // L/R horizontal offset slider
  const horizLbl = el("span",{style:"font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right"},
    String(ctx.state.maps._stackHorizGap));
  const horizSlider = document.createElement("input");
  horizSlider.type = "range"; horizSlider.min = "-120"; horizSlider.max = "120"; horizSlider.step = "10";
  horizSlider.style.cssText = "width:100px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  horizSlider.value = String(ctx.state.maps._stackHorizGap);

  const isoWrap = el("div",{style:"margin-top:8px;overflow:auto;border-radius:8px;background:#071008;padding:8px"});
  const rebuildIso = () => {
    isoWrap.innerHTML = _stackIsoSVG(maps, ctx, levelOptions, ctx.state.maps._stackIsoFocus, ctx.state.maps._stackFloorGap, ctx.state.maps._stackHorizGap);
  };
  horizSlider.addEventListener("input", () => {
    ctx.state.maps._stackHorizGap = parseInt(horizSlider.value, 10);
    horizLbl.textContent = String(ctx.state.maps._stackHorizGap);
    rebuildIso();
  });
  focusSlider.addEventListener("input", () => {
    const idx = parseInt(focusSlider.value, 10);
    if(idx === 0){ ctx.state.maps._stackIsoFocus = null; focusLbl.textContent = t("All floors"); }
    else {
      const z = sortedIsoLevels[idx-1];
      ctx.state.maps._stackIsoFocus = z;
      focusLbl.textContent = _stackLevelName(ctx, maps.filter(m=>(m.stack?.z_level||0)===z), levelOptions, z);
    }
    rebuildIso();
  });
  gapSlider.addEventListener("input", () => {
    ctx.state.maps._stackFloorGap = parseInt(gapSlider.value, 10);
    gapLbl.textContent = String(ctx.state.maps._stackFloorGap);
    rebuildIso();
  });

  // Persistent last-seen pins: show red target crosshairs for away objects
  if(ctx.state.maps._persistentPins === undefined) ctx.state.maps._persistentPins = false;
  const persistentBtn = el("button",{
    class: "btn inline",
    style: ctx.state.maps._persistentPins
      ? "background:#7f1d1d;border-color:#ef4444;color:#fca5a5;font-weight:700"
      : "color:#94a3b8",
    title: t("Show last-seen position of away objects as red target pins on the tilted map"),
    onclick: ()=>{
      ctx.state.maps._persistentPins = !ctx.state.maps._persistentPins;
      persistentBtn.style.cssText = ctx.state.maps._persistentPins
        ? "background:#7f1d1d;border-color:#ef4444;color:#fca5a5;font-weight:700"
        : "color:#94a3b8";
      rebuildIso();
      rebuildPins();
    }
  }, ctx.state.maps._persistentPins ? t("⊕ Persistent ON") : t("⊕ Persistent"));

  if(ctx.state.maps._stackShowRoomList === undefined) ctx.state.maps._stackShowRoomList = false;

  const roomListToggle = el("button",{class:"btn inline", style:"margin-left:auto", onclick:()=>{
    ctx.state.maps._stackShowRoomList = !ctx.state.maps._stackShowRoomList;
    roomListToggle.textContent = ctx.state.maps._stackShowRoomList ? t("☰ Hide Room List") : t("☰ Room List");
    roomListPanel.style.display = ctx.state.maps._stackShowRoomList ? "block" : "none";
  }}, ctx.state.maps._stackShowRoomList ? t("☰ Hide Room List") : t("☰ Room List"));

  const isoSaveLbl = el("span",{class:"muted",style:"font-size:11px;min-width:50px"}, "");
  const isoSaveBtn = el("button",{class:"btn inline",style:"padding:2px 10px;font-size:12px",
    title:t("Save these slider positions so the view reopens with the same layout"),
    onclick: async ()=>{
      isoSaveBtn.disabled = true;
      try{
        await ctx.actions.settingsSet({
          maps_iso_floor_gap: ctx.state.maps._stackFloorGap,
          maps_iso_horiz_gap: ctx.state.maps._stackHorizGap,
          maps_iso_focus:     ctx.state.maps._stackIsoFocus,
        });
        isoSaveLbl.textContent = t("Saved ✓");
        setTimeout(()=>{ isoSaveLbl.textContent = ""; }, 2000);
      }catch(e){ isoSaveLbl.textContent = t("Error"); }
      isoSaveBtn.disabled = false;
    }
  }, t("Save"));
  const isoResetBtn = el("button",{class:"btn inline",style:"padding:2px 10px;font-size:12px",
    title:t("Reset sliders to default values and clear the saved layout"),
    onclick: async ()=>{
      ctx.state.maps._stackFloorGap = 200;
      ctx.state.maps._stackHorizGap = 0;
      ctx.state.maps._stackIsoFocus = null;
      gapSlider.value   = "200"; gapLbl.textContent   = "200";
      horizSlider.value = "0";   horizLbl.textContent = "0";
      focusSlider.value = "0";   focusLbl.textContent = t("All floors");
      rebuildIso();
      isoResetBtn.disabled = true;
      try{
        await ctx.actions.settingsSet({ maps_iso_floor_gap:200, maps_iso_horiz_gap:0, maps_iso_focus:null });
        isoSaveLbl.textContent = t("Reset ✓");
        setTimeout(()=>{ isoSaveLbl.textContent = ""; }, 2000);
      }catch(e){ isoSaveLbl.textContent = t("Error"); }
      isoResetBtn.disabled = false;
    }
  }, t("Reset"));
  // ── Stale Receivers (read-only) ──
  // A receiver is "stale" if its source MAC / label doesn't match any currently
  // active BLE scanner in HA. This can happen when scanners are removed,
  // renamed, or simply offline. The button only lists them: nothing here
  // removes or writes anything.
  const snap_rx = (ctx.state.live?.snapshot?.ble?.radios) || [];
  const liveSourceSet = new Set(snap_rx.map(r => r.source).filter(Boolean));
  // name→source and source→name lookups for backfill matching
  const nameToSource = new Map();
  const liveNameLower = new Map(); // lowercase name → source
  for(const radio of snap_rx){
    if(radio.name && radio.source) nameToSource.set(radio.name, radio.source);
    if(radio.name && radio.source) liveNameLower.set(radio.name.toLowerCase(), radio.source);
    // Also map source→source so label matching works when label IS the source address
    if(radio.source) liveNameLower.set(radio.source.toLowerCase(), radio.source);
  }

  // Backfill, in memory only: if a receiver has no source but its label
  // matches a live radio name, fill in source for the rest of this session.
  // Nothing is saved.
  for(const m of maps){
    for(const r of (m.receivers||[])){
      if(r.source) continue; // already has source
      // Try exact name match first, then case-insensitive
      const matched = nameToSource.get(r.label) || liveNameLower.get((r.label||"").toLowerCase());
      if(matched) r.source = matched;
    }
  }

  // Now count stale — a receiver matches if source is in live set OR label matches a live radio
  const _rxIsLive = (r) => {
    if(r.source && liveSourceSet.has(r.source)) return true;
    if(r.label && nameToSource.has(r.label)) return true;
    if(r.label && liveNameLower.has((r.label||"").toLowerCase())) return true;
    return false;
  };
  const staleList = _staleReceivers(maps, _rxIsLive);
  const staleCount = staleList.length;
  const cleanLbl = el("span",{class:"muted",style:"font-size:11px;min-width:50px"}, "");
  const staleBox = staleCount > 0 ? _staleReceiversBox(el, staleList) : null;
  if(staleBox && !ctx.state.maps._staleListOpen) staleBox.style.display = "none";
  const cleanBtn = el("button",{class:"btn inline",style:"padding:2px 10px;font-size:12px" + (staleCount > 0 ? ";color:#ffd54f;border-color:#92400e" : ";opacity:0.5"),
    title: staleCount > 0 ? tn(staleCount, "1 receiver Home Assistant doesn't hear right now — click to see which", "{n} receivers Home Assistant doesn't hear right now — click to see which") : t("Home Assistant hears every receiver on your maps"),
    onclick: ()=>{
      if(!staleCount){ cleanLbl.textContent = t("All clean"); setTimeout(()=>{ cleanLbl.textContent = ""; }, 2000); return; }
      ctx.state.maps._staleListOpen = !ctx.state.maps._staleListOpen;
      staleBox.style.display = ctx.state.maps._staleListOpen ? "" : "none";
      // Opt-in report: the honest list (0.38.170) opened. Never which receivers.
      if (ctx.state.maps._staleListOpen && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("stale_receivers_listed");
    }
  }, staleCount > 0 ? t("{n} stale", { n: staleCount }) : t("No stale"));

  card.appendChild(el("div",{style:"display:flex;align-items:center;gap:10px;margin-top:8px;flex-wrap:wrap"},[
    el("span",{class:"muted",style:"font-size:12px"},t("Floor:")),
    focusSlider,
    focusLbl,
    el("span",{class:"muted",style:"font-size:12px;margin-left:12px"},t("Spacing:")),
    gapSlider,
    gapLbl,
    el("span",{class:"muted",style:"font-size:12px;margin-left:12px"},t("L/R:")),
    horizSlider,
    horizLbl,
    isoSaveBtn,
    isoResetBtn,
    persistentBtn,
    cleanBtn,
    isoSaveLbl,
    cleanLbl,
    roomListToggle,
  ]));
  if(staleBox) card.appendChild(staleBox);

  rebuildIso();
  card.appendChild(isoWrap);

  // Room list panel (all unique rooms across visible maps)
  const roomListPanel = el("div",{style:`display:${ctx.state.maps._stackShowRoomList ? "block" : "none"};margin-top:10px`});
  const visMaps2 = maps.filter(m=>!hiddenIds.has(m.id));
  const roomRows = [];
  for(const m of visMaps2){
    const floorLbl = _floorName(ctx, m.stack?.floor_id || m.floor_id || "");
    for(const room of Object.keys(m.room_bounds||{})){
      if(!roomRows.find(r=>r.room===room))
        roomRows.push({ room, map: m.name||m.id, floor: floorLbl });
    }
  }
  roomRows.sort((a,b)=>a.room.localeCompare(b.room));
  if(roomRows.length){
    const tbl = document.createElement("table");
    tbl.style.cssText = "width:100%;border-collapse:collapse;font-size:13px";
    tbl.innerHTML = `<thead><tr style="border-bottom:1px solid #1b3526">
      <th style="padding:5px 8px;color:#94a3b8;font-weight:500;text-align:left;width:24px"></th>
      <th style="padding:5px 8px;color:#94a3b8;font-weight:500;text-align:left">${esc(t("Room"))}</th>
      <th style="padding:5px 8px;color:#94a3b8;font-weight:500;text-align:left">${esc(t("Floor"))}</th>
      <th style="padding:5px 8px;color:#94a3b8;font-weight:500;text-align:left">${esc(t("Map"))}</th>
    </tr></thead>`;
    const tbody2 = document.createElement("tbody");
    const roomColorFn = ctx.helpers.roomColor;
    for(const rr of roomRows){
      const color = roomColorFn(rr.room);
      const tr2 = document.createElement("tr");
      tr2.style.cssText = "border-bottom:1px solid #0f2017";
      tr2.innerHTML = `<td style="padding:5px 8px"><span style="display:inline-block;width:14px;height:14px;border-radius:50%;background:${color};vertical-align:middle"></span></td>
        <td style="padding:5px 8px;font-weight:600;color:#e2e8f0">${esc(rr.room)}</td>
        <td style="padding:5px 8px;color:#94a3b8">${esc(rr.floor)||"—"}</td>
        <td style="padding:5px 8px;color:#94a3b8">${esc(rr.map)}</td>`;
      tbody2.appendChild(tr2);
    }
    tbl.appendChild(tbody2);
    roomListPanel.appendChild(tbl);
  } else {
    roomListPanel.appendChild(el("div",{class:"muted",style:"font-size:12px;padding:8px"},t("No rooms drawn yet. Go to Mapping → Edit to draw room boundaries.")));
  }
  card.appendChild(roomListPanel);

  return card;
}

// Where a name sits on a map stage. A stage's SVG stretches its 0-1 viewBox to
// the plan's shape, so text inside it comes out stretched and grows with the
// plan; a name is a fixed-size box over the SVG instead (.maplabel), at the
// same fractions. The box shifts by as much of itself as the point is across
// the stage (none at 0, half in the middle, all of it at 1), so the whole name
// stays on the stage.
function _stageLabelStyle(x, y, color){
  const pct = (v) => Math.round(Math.min(1, Math.max(0, Number(v) || 0)) * 10000) / 100;
  return `left:${pct(x)}%;top:${pct(y)}%;transform:translate(-${pct(x)}%,-${pct(y)}%);border-color:${color}`;
}

// Render a single map's room bounds + receivers as an SVG string, its names
// after it (_stageLabelStyle); the caller's box is the stage's size.
// Used in the Alignment Overlay (both ref and tgt layers) and in Point Align
// panels. viewBox="0 0 1 1" with preserveAspectRatio="none" matches the
// normalized coordinate system used by room bounds and receivers.
function _stackMapSVGStr(map, ctx, isTarget, showBg=true){
  const roomColor = ctx.helpers.roomColor;
  const rb = map.room_bounds || {};
  const hasRooms = Object.keys(rb).length > 0;
  const borderCol = isTarget ? "#52b78888" : "#1b3526";

  let labels = "";
  const label = (x, y, text, color) => { labels += `<div class="maplabel" style="${_stageLabelStyle(x, y, color)}">${_escSVG(text)}</div>`; };
  let s = `<svg viewBox="0 0 1 1" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:100%;display:block">`;
  if(showBg){
    s += `<rect x="0.005" y="0.005" width="0.99" height="0.99" fill="${isTarget?"#071008aa":"#071008"}" stroke="${borderCol}" stroke-width="0.012"/>`;
  } else if(isTarget){
    // Show a subtle border only so the target boundary is visible over the image
    s += `<rect x="0.005" y="0.005" width="0.99" height="0.99" fill="none" stroke="${borderCol}" stroke-width="0.012" opacity="0.5"/>`;
  }

  if(hasRooms){
    for(const [room, b] of Object.entries(rb)){
      if(!b) continue;
      const color = roomColor(room);
      const alpha = isTarget ? "99" : "33";
      if(b.type==="poly" && Array.isArray(b.points) && b.points.length >= 3){
        const pts = b.points.map(p=>`${p[0]},${p[1]}`).join(" ");
        s += `<polygon points="${pts}" fill="${ctx.helpers.roomColorAlpha(color, alpha)}" stroke="${color}" stroke-width="0.006"/>`;
        const cx = b.points.reduce((a,p)=>a+p[0],0)/b.points.length;
        const cy = b.points.reduce((a,p)=>a+p[1],0)/b.points.length;
        label(cx, cy, room, color);
      } else if(b.type==="circle"){
        const cx=b.cx||0.5, cy=b.cy||0.5, r=b.r||0.12;
        s += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${ctx.helpers.roomColorAlpha(color, alpha)}" stroke="${color}" stroke-width="0.006"/>`;
        label(cx, cy, room, color);
      }
    }
    for(const r of (map.receivers||[])){
      s += `<circle cx="${r.x||0}" cy="${r.y||0}" r="0.022" fill="#52b788" opacity="0.9"/>`;
    }
  } else {
    label(0.5, 0.48, map.name||map.id, "#94a3b8");
    label(0.5, 0.53, t("no room bounds yet"), "#4a6052");
  }

  // Bottom right; the target's above the reference's, which sits in the same corner.
  label(0.98, isTarget ? 0.94 : 0.98, map.name||map.id, isTarget?"#52b788":"#94a3b8");
  s += `</svg>`;
  return s + labels;
}

// Persistent-pins SVG overlay for the 2D alignment view: shows red target
// crosshairs at room centroids for objects that are "away" (stale age > 30s).
// Uses viewBox="0 0 1 1" / preserveAspectRatio="none" to match the room_bounds
// coordinate system (same as _stackMapSVGStr).
function _persistent2dPinsSVGStr(roomBounds, awayObjs){
  if(!awayObjs.length) return "";
  const rb = roomBounds || {};
  let labels = "";
  let s = `<svg viewBox="0 0 1 1" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg" style="position:absolute;top:0;left:0;width:100%;height:100%">`;
  for(const obj of awayObjs){
    const b = rb[obj.room];
    if(!b) continue;
    let cx = 0.5, cy = 0.5;
    if(b.type === "poly" && Array.isArray(b.points) && b.points.length >= 3){
      cx = b.points.reduce((a,p)=>a+p[0],0)/b.points.length;
      cy = b.points.reduce((a,p)=>a+p[1],0)/b.points.length;
    } else if(b.type === "circle"){
      cx = b.cx ?? 0.5; cy = b.cy ?? 0.5;
    }
    const R  = 0.040;  // outer ring
    const rM = 0.022;  // middle ring
    const rD = 0.009;  // centre dot
    const arm = rM + 0.026;  // crosshair arm end distance from centre
    const gap = rM + 0.005;  // crosshair arm start distance from centre
    s += `<g opacity="0.9">`;
    s += `<circle cx="${cx}" cy="${cy}" r="${R}" fill="none" stroke="#ef4444" stroke-width="0.007"/>`;
    s += `<circle cx="${cx}" cy="${cy}" r="${rM}" fill="none" stroke="#ef4444" stroke-width="0.009"/>`;
    s += `<circle cx="${cx}" cy="${cy}" r="${rD}" fill="#ef4444"/>`;
    s += `<line x1="${cx-arm}" y1="${cy}" x2="${cx-gap}" y2="${cy}" stroke="#ef4444" stroke-width="0.007"/>`;
    s += `<line x1="${cx+gap}" y1="${cy}" x2="${cx+arm}" y2="${cy}" stroke="#ef4444" stroke-width="0.007"/>`;
    s += `<line x1="${cx}" y1="${cy-arm}" x2="${cx}" y2="${cy-gap}" stroke="#ef4444" stroke-width="0.007"/>`;
    s += `<line x1="${cx}" y1="${cy+gap}" x2="${cx}" y2="${cy+arm}" stroke="#ef4444" stroke-width="0.007"/>`;
    labels += `<div class="maplabel" style="${_stageLabelStyle(cx, Math.min(1, cy+R+0.030), "#fca5a5")}">${_escSVG(obj.user_label)}</div>`;
    s += `</g>`;
  }
  s += `</svg>`;
  return s + labels;
}

// ── 3D Isometric SVG Renderer ─────────────────────────────────────────────────
// Generates a complete isometric building visualization as an SVG string.
// Each z_level becomes a "slab" (3D tile) rendered with an isometric
// projection: iso(wx,wy,wz) = (CX + (wx-wy)*TILE*0.866 + wz*horizGap,
//                               CY + (wx+wy)*TILE*0.5 - wz*FLOOR_GAP).
// The 0.866 factor (≈cos(30°)) and 0.5 (sin(30°)) give the standard
// isometric 30° viewing angle. FLOOR_GAP controls vertical separation
// between levels, horizGap shifts higher floors left/right.
//
// Each map's room bounds are projected through its stack transform
// (translate + rotate + scale) to world coordinates, then through the
// isometric projection to SVG pixel coordinates.
//
// Outside maps are special: they're fitted inside the indoor bounding box
// rather than getting their own slab, so they overlay naturally.
function _stackIsoSVG(maps, ctx, levelOptions, focusLevel=null, floorGap=200, horizGap=0){
  const TILE=260, FLOOR_GAP=floorGap, CX=390, CY=740, W=780, BASE_H=1060;
  const LAYER_PAL = ["#52b788","#f59e0b","#60a5fa","#e879f9","#fb923c","#34d399","#f87171","#a78bfa"];
  const roomColor = ctx.helpers.roomColor;

  // Persistent last-seen pins: collect away objects (labeled + have room + stale)
  const showPins = !!(ctx.state.maps && ctx.state.maps._persistentPins);
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
  const awayObjs = showPins && snap?.objects
    ? Object.values(snap.objects).filter(o =>
        o.user_label && o.room && o.room !== "unknown" && o.room !== "not_home" &&
        typeof o.age_s === "number" && o.age_s > 30)
    : [];

  // Isometric projection: world (wx,wy,wz) → SVG pixel (x,y)
  const iso = (wx, wy, wz)=>[
    CX + (wx-wy)*TILE*0.866 + wz*horizGap,
    CY + (wx+wy)*TILE*0.5 - wz*FLOOR_GAP,
  ];
  const pt = (c)=>`${Math.round(c[0])},${Math.round(c[1])}`;
  const ptsStr = (corners)=>corners.map(pt).join(" ");

  // Filter hidden maps
  const hiddenIds = (ctx.state.maps && ctx.state.maps._hiddenMapIds) || new Set();
  const visMaps = maps.filter(m=>!hiddenIds.has(m.id));

  // Group by z_level
  const sorted = [...visMaps].sort((a,b)=>(a.stack?.z_level||0)-(b.stack?.z_level||0));
  const byLevel = new Map();
  for(const m of sorted){
    const z = m.stack?.z_level ?? 0;
    if(!byLevel.has(z)) byLevel.set(z,[]);
    byLevel.get(z).push(m);
  }
  const sortedLevels = [...byLevel.keys()].sort((a,b)=>a-b);

  // ── Outside map handling ──
  // Outside maps don't get their own slab in the 3D stack. Instead they're
  // rendered as an overlay fitted inside the indoor bounding box of their
  // z_level. This means their 0–1 coordinates map to the physical extent
  // of the indoor floors, so outdoor room bounds (garden, driveway) appear
  // in the right relative position.
  const _indoorBBByLevel = new Map();
  for(const m of visMaps){
    if(_isOutsideMap(m)) continue;
    const z = m.stack?.z_level ?? 0;
    const _xfBB = mapXform(ctx.state.model, m);
    if(!_xfBB) continue;    // unplaced: no footprint to take a bounding box of
    const bbPt = _xfBB.mapPt;
    if(!_indoorBBByLevel.has(z)) _indoorBBByLevel.set(z,{minX:Infinity,minY:Infinity,maxX:-Infinity,maxY:-Infinity});
    const bb=_indoorBBByLevel.get(z);
    for(const [cx,cy] of [[0,0],[1,0],[1,1],[0,1]]){const[wx,wy]=bbPt(cx,cy);bb.minX=Math.min(bb.minX,wx);bb.minY=Math.min(bb.minY,wy);bb.maxX=Math.max(bb.maxX,wx);bb.maxY=Math.max(bb.maxY,wy);}
  }
  // Also compute a global indoor bounding box (union of all levels) as fallback
  let _globalIndoorBB = {minX:Infinity,minY:Infinity,maxX:-Infinity,maxY:-Infinity};
  for(const bb of _indoorBBByLevel.values()){
    _globalIndoorBB.minX=Math.min(_globalIndoorBB.minX,bb.minX);_globalIndoorBB.minY=Math.min(_globalIndoorBB.minY,bb.minY);
    _globalIndoorBB.maxX=Math.max(_globalIndoorBB.maxX,bb.maxX);_globalIndoorBB.maxY=Math.max(_globalIndoorBB.maxY,bb.maxY);
  }
  if(!isFinite(_globalIndoorBB.minX)){_globalIndoorBB={minX:0,minY:0,maxX:1,maxY:0.75};}

  const levelColor = (z) => {
    const grp = byLevel.get(z) || [];
    if(grp.some(m => _isOutsideMap(m))) return "#6b8e23";
    return LAYER_PAL[sortedLevels.indexOf(z) % LAYER_PAL.length];
  };
  const LEGEND_H = sortedLevels.length * 30 + 24;
  const HTOTAL = BASE_H + LEGEND_H;

  let s = `<svg viewBox="0 0 ${W} ${HTOTAL}" xmlns="http://www.w3.org/2000/svg" width="100%" style="max-height:${HTOTAL}px;display:block;font-family:system-ui,sans-serif">`;
  s += `<rect width="${W}" height="${HTOTAL}" fill="#071008"/>`;
  s += `<text x="12" y="20" fill="#52b788" font-size="11" font-weight="600">${_escSVG(t("Tilted map"))}</text>`;

  if(!maps.length){
    s += `<text x="${W/2}" y="${BASE_H/2}" text-anchor="middle" fill="#4a6052" font-size="14">${_escSVG(t("No floor plans uploaded yet."))}</text>`;
    s += `</svg>`; return s;
  }
  if(!visMaps.length){
    s += `<text x="${W/2}" y="${BASE_H/2}" text-anchor="middle" fill="#4a6052" font-size="13">${_escSVG(t("All layers hidden."))}</text>`;
    s += `</svg>`; return s;
  }

  // slabWZ is chosen so slabWZ*FLOOR_GAP cancels to a constant ~10px on-screen
  // slab thickness, independent of the user's Floor Gap/Spacing slider value (60-340).
  const slabWZ = 10/FLOOR_GAP;

  for(const [z, group] of [...byLevel.entries()].sort((a,b)=>a[0]-b[0])){
    const isFocused = focusLevel === null || focusLevel === z;
    const groupOpacity = isFocused ? 1.0 : 0.12;
    const lyrColor = levelColor(z);

    // Merged bounding box — only from indoor maps; outside maps rendered as overlay inside
    const indoorGroup = group.filter(m => !_isOutsideMap(m));
    const outsideGroup = group.filter(m => _isOutsideMap(m));
    let minX=Infinity, minY=Infinity, maxX=-Infinity, maxY=-Infinity;
    for(const m of indoorGroup){
      const _xfG = mapXform(ctx.state.model, m);
      if(!_xfG) continue;
      const bbPt = _xfG.mapPt;
      for(const [cx,cy] of [[0,0],[1,0],[1,1],[0,1]]){
        const [wx,wy]=bbPt(cx,cy);
        minX=Math.min(minX,wx); minY=Math.min(minY,wy);
        maxX=Math.max(maxX,wx); maxY=Math.max(maxY,wy);
      }
    }
    // If level has only outside maps, use global indoor bounding box as the slab
    if(!isFinite(minX)){
      const fb = _indoorBBByLevel.get(z) || _globalIndoorBB;
      minX=fb.minX; minY=fb.minY; maxX=fb.maxX; maxY=fb.maxY;
    }
    if(!isFinite(minX)){ minX=0; minY=0; maxX=1; maxY=0.75; }

    const TL=iso(minX,minY,z), TR=iso(maxX,minY,z), BR=iso(maxX,maxY,z), BL=iso(minX,maxY,z);
    const TR_b=iso(maxX,minY,z-slabWZ), BR_b=iso(maxX,maxY,z-slabWZ), BL_b=iso(minX,maxY,z-slabWZ);

    s += `<g opacity="${groupOpacity}">`;
    // Slab side faces
    s += `<polygon points="${ptsStr([TR,BR,BR_b,TR_b])}" fill="#0d2318" fill-opacity="0.35" stroke="#253e2e" stroke-width="0.8"/>`;
    s += `<polygon points="${ptsStr([BL,BR,BR_b,BL_b])}" fill="#0a1a12" fill-opacity="0.3" stroke="#253e2e" stroke-width="0.8"/>`;
    // Slab top face — see-through with colored outline
    s += `<polygon points="${ptsStr([TL,TR,BR,BL])}" fill="#0f2017" fill-opacity="0.06" stroke="${lyrColor}" stroke-width="1.5" stroke-dasharray="10,5" opacity="0.5"/>`;

    // Room bounds + receivers for all maps in this group
    const lidx = sortedLevels.indexOf(z);
    for(const m of group){
      const stk = m.stack||{};
      const _isOut2 = _isOutsideMap(m);

      // Outside maps: auto-fit their 0-1 coordinate space into the indoor bounding box
      // so their room bounds/receivers appear inside the indoor slab footprint.
      let mapPt;
      if(_isOut2){
        mapPt = (px,py) => {
          return [minX + px * (maxX - minX), minY + py * (maxY - minY)];
        };
      } else {
        const _xfM = mapXform(ctx.state.model, m);
        if(!_xfM) continue;   // unplaced: nothing on this picture has a place
        mapPt = _xfM.mapPt;
      }

      for(const [room, b] of Object.entries(m.room_bounds||{})){
        if(!b || b.type!=="poly" || !Array.isArray(b.points) || b.points.length<3) continue;
        const color = roomColor(room);
        const polyPts = b.points.map(p=>{ const [wx,wy]=mapPt(p[0],p[1]); return pt(iso(wx,wy,z)); }).join(" ");
        s += `<polygon points="${polyPts}" fill="${color}" fill-opacity="0.2" stroke="${color}" stroke-width="1.5" opacity="0.9"/>`;
        const cx = b.points.reduce((a,p)=>a+p[0],0)/b.points.length;
        const cy = b.points.reduce((a,p)=>a+p[1],0)/b.points.length;
        const [lwx,lwy] = mapPt(cx,cy);
        const [lix,liy] = iso(lwx,lwy,z);
        s += `<text x="${Math.round(lix)}" y="${Math.round(liy)+lidx*2}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="8" font-weight="600" opacity="0.9">${_escSVG(room)}</text>`;
      }
      for(const r of (m.receivers||[])){
        const [wx,wy]=mapPt(r.x||0, r.y||0);
        const [px,py]=iso(wx,wy,z);
        s += `<circle cx="${Math.round(px)}" cy="${Math.round(py)}" r="13" fill="none" stroke="#52b788" stroke-width="1.2" opacity="0.3"/>`;
        s += `<circle cx="${Math.round(px)}" cy="${Math.round(py)}" r="7"  fill="none" stroke="#52b788" stroke-width="1.5" opacity="0.6"/>`;
        s += `<circle cx="${Math.round(px)}" cy="${Math.round(py)}" r="4"  fill="#52b788" opacity="0.9"/>`;
      }
      // Persistent last-seen pins: red target crosshairs for away objects whose room is on this map
      if(awayObjs.length){
        const rb = m.room_bounds || {};
        for(const obj of awayObjs){
          const b = rb[obj.room];
          if(!b) continue;
          let ncx = 0.5, ncy = 0.5;
          if(b.type === "poly" && Array.isArray(b.points) && b.points.length >= 3){
            ncx = b.points.reduce((a,p)=>a+p[0],0)/b.points.length;
            ncy = b.points.reduce((a,p)=>a+p[1],0)/b.points.length;
          } else if(b.type === "circle"){
            ncx = b.cx ?? 0.5; ncy = b.cy ?? 0.5;
          }
          const [wx,wy] = mapPt(ncx, ncy);
          const [px,py] = iso(wx, wy, z);
          const r = Math.round;
          s += `<g opacity="0.92">`;
          s += `<circle cx="${r(px)}" cy="${r(py)}" r="20" fill="none" stroke="#ef4444" stroke-width="1.5"/>`;
          s += `<circle cx="${r(px)}" cy="${r(py)}" r="11" fill="none" stroke="#ef4444" stroke-width="2"/>`;
          s += `<circle cx="${r(px)}" cy="${r(py)}" r="4" fill="#ef4444"/>`;
          s += `<line x1="${r(px)-25}" y1="${r(py)}" x2="${r(px)-13}" y2="${r(py)}" stroke="#ef4444" stroke-width="1.5"/>`;
          s += `<line x1="${r(px)+13}" y1="${r(py)}" x2="${r(px)+25}" y2="${r(py)}" stroke="#ef4444" stroke-width="1.5"/>`;
          s += `<line x1="${r(px)}" y1="${r(py)-25}" x2="${r(px)}" y2="${r(py)-13}" stroke="#ef4444" stroke-width="1.5"/>`;
          s += `<line x1="${r(px)}" y1="${r(py)+13}" x2="${r(px)}" y2="${r(py)+25}" stroke="#ef4444" stroke-width="1.5"/>`;
          s += `<text x="${r(px)}" y="${r(py)+36}" text-anchor="middle" fill="#fca5a5" font-size="9" font-weight="600">${_escSVG(obj.user_label)}</text>`;
          s += `</g>`;
        }
      }
    }

    // Colored index dot at bottom-left corner of slab top face
    s += `<circle cx="${Math.round(BL[0])}" cy="${Math.round(BL[1])}" r="15" fill="${lyrColor}" opacity="0.95"/>`;
    s += `<text x="${Math.round(BL[0])}" y="${Math.round(BL[1])+6}" text-anchor="middle" fill="#071008" font-size="14" font-weight="700">${lidx+1}</text>`;
    s += `</g>`;
  }

  // Legend at bottom
  const LEGEND_ROW = 30;
  s += `<line x1="10" y1="${BASE_H+4}" x2="${W-10}" y2="${BASE_H+4}" stroke="#1b3526" stroke-width="0.8"/>`;
  sortedLevels.forEach((z, i)=>{
    const ly = BASE_H + 10 + i * LEGEND_ROW;
    const color = levelColor(z);
    const groupLabel = byLevel.get(z).map(m=>(m.name||m.id)).join(" + ");
    const ceil0 = byLevel.get(z)[0].stack?.ceiling_height_m || 2.4;
    s += `<circle cx="18" cy="${ly+11}" r="11" fill="${color}" opacity="0.9"/>`;
    s += `<text x="18" y="${ly+15}" text-anchor="middle" fill="#071008" font-size="12" font-weight="700">${i+1}</text>`;
    const rightLabel = `${_stackLevelName(ctx, byLevel.get(z), levelOptions, z)} · ${ceil0}m`;
    // SVG text doesn't wrap: a long plan name stops short of the floor name (about 0.6 em a letter).
    const maxChars = Math.max(8, Math.floor((W - 10 - rightLabel.length*15*0.6 - 12 - 36) / (18*0.6)));
    const shownLabel = groupLabel.length > maxChars ? groupLabel.slice(0, maxChars-1).trimEnd() + "…" : groupLabel;
    s += `<text x="36" y="${ly+15}" fill="${color}" font-size="18" font-weight="500"><title>${_escSVG(groupLabel)}</title>${_escSVG(shownLabel)}</text>`;
    s += `<text x="${W-10}" y="${ly+15}" text-anchor="end" fill="#94a3b8" font-size="15">${_escSVG(rightLabel)}</text>`;
  });

  // Outside overlay label
  if(visMaps.some(m => _isOutsideMap(m))){
    s += `<text x="${W-10}" y="20" text-anchor="end" fill="#6b8e23" font-size="11" font-weight="500">${_escSVG(t("Outside layer fitted to indoor footprint"))}</text>`;
  }

  s += `</svg>`;
  return s;
}

// What the plans at one stack level are called: each plan's own floor. The
// level number can't say: with no levels set in HA the options are numbered in
// name order, while plans keep the stack order the user gave them.
function _stackLevelName(ctx, levelMaps, levelOptions, z){
  const floors = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
  const names = levelMaps.map(m => {
    if(_isOutsideMap(m)) return t("Outside");
    const f = floors.find(x=>String(x.id)===String(m.floor_id));
    return f ? (f.name || f.id) : null;
  }).filter(Boolean);
  if(names.length) return [...new Set(names)].join(" + ");
  const opt = (levelOptions||[]).find(o=>o.value===z);
  return opt ? opt.label : `L${z}`;
}

// i18n part: -
// Escape a string for safe inclusion in SVG text content.
function _escSVG(s){
  return String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

// ─── Export Helpers ───────────────────────────────────────────────────────────

// Trigger a browser download of a Blob with the given filename.
function _downloadBlob(blob, filename){
  const u = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = u; a.download = filename; a.click();
  setTimeout(()=>URL.revokeObjectURL(u), 3000);
}

// Build a standalone SVG of room boundaries + receiver dots in pixel coordinates.
// Used for SVG export and as an overlay layer in the combined PNG render.
function _buildRoomBoundsSVG(map, ctx, transparent=false){
  const iw = map.image?.width || 800;
  const ih = map.image?.height || 600;
  const roomColor = ctx.helpers.roomColor;
  const rb = map.room_bounds || {};
  let s = `<svg viewBox="0 0 ${iw} ${ih}" xmlns="http://www.w3.org/2000/svg" width="${iw}" height="${ih}">`;
  if(!transparent) s += `<rect width="${iw}" height="${ih}" fill="#071008"/>`;
  for(const [room, b] of Object.entries(rb)){
    if(!b || b.type!=="poly" || !Array.isArray(b.points) || b.points.length<3) continue;
    const color = roomColor(room);
    const pts = b.points.map(p=>`${p[0]*iw},${p[1]*ih}`).join(" ");
    s += `<polygon points="${pts}" fill="${ctx.helpers.roomColorAlpha(color, "44")}" stroke="${color}" stroke-width="2"/>`;
    const cx = b.points.reduce((a,p)=>a+p[0],0)/b.points.length*iw;
    const cy = b.points.reduce((a,p)=>a+p[1],0)/b.points.length*ih;
    const fs = Math.max(12, Math.round(iw*0.024));
    s += `<text x="${cx}" y="${cy}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="${fs}" font-family="system-ui,sans-serif">${_escSVG(room)}</text>`;
  }
  for(const r of (map.receivers||[])){
    const rx=(r.x||0)*iw, ry=(r.y||0)*ih;
    const rr = Math.max(6, Math.round(iw*0.012));
    s += `<circle cx="${rx}" cy="${ry}" r="${rr}" fill="#52b788" opacity="0.9"/>`;
    if(r.label){
      const fs = Math.max(9, Math.round(iw*0.014));
      s += `<text x="${rx}" y="${ry-rr-3}" text-anchor="middle" fill="#52b788" font-size="${fs}" font-family="system-ui,sans-serif">${_escSVG(r.label)}</text>`;
    }
  }
  s += `</svg>`;
  return s;
}

// Render a combined PNG: floor plan image + room bounds overlay composited
// via an offscreen <canvas>. The SVG overlay is drawn at 80% opacity.
async function _combinedMapPng(map, ctx){
  const iw = map.image?.width || 800;
  const ih = map.image?.height || 600;
  const canvas = document.createElement("canvas");
  canvas.width = iw; canvas.height = ih;
  const g = canvas.getContext("2d");
  const pngUrl = ctx.helpers.mapImageUrl(map);
  if(pngUrl){
    try{ const img = await _loadImage(pngUrl); g.drawImage(img,0,0,iw,ih); }
    catch(e){ g.fillStyle="#071008"; g.fillRect(0,0,iw,ih); }
  } else {
    g.fillStyle="#071008"; g.fillRect(0,0,iw,ih);
  }
  await _drawSvgOnCanvas(g, _buildRoomBoundsSVG(map, ctx, true), iw, ih, 0.8);
  return new Promise(resolve=>canvas.toBlob(resolve,"image/png",0.92));
}

// Render an SVG string to a PNG Blob via an offscreen canvas.
async function _svgStringToPng(svgStr, w, h){
  const canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  const g = canvas.getContext("2d");
  g.fillStyle="#071008"; g.fillRect(0,0,w,h);
  await _drawSvgOnCanvas(g, svgStr, w, h, 1.0);
  return new Promise(resolve=>canvas.toBlob(resolve,"image/png",0.95));
}

// Draw an SVG string onto an existing canvas context at the given alpha.
// Creates a temporary Blob URL, loads it as an Image, then drawImage().
async function _drawSvgOnCanvas(g, svgStr, w, h, alpha=1.0){
  const blob = new Blob([svgStr],{type:"image/svg+xml;charset=utf-8"});
  const url = URL.createObjectURL(blob);
  try{
    const img = await _loadImage(url);
    const prev = g.globalAlpha;
    g.globalAlpha = alpha;
    g.drawImage(img,0,0,w,h);
    g.globalAlpha = prev;
  }finally{
    URL.revokeObjectURL(url);
  }
}

// ── Lights Tab ───────────────────────────────────────────────────────────────
// One unified view: room shape (pure vector polygons from room_bounds — never
// the raw floor-plan photo, which only ever appears in Maps > Edit/Upload)
// with every light shown on it. PadSpan Pro licence holders can drag a light
// directly on this same view to its exact spot and pick a shape/color/
// rotation — there is no separate "enter edit mode" step. Non-Pro sees the
// identical layout read-only; clicking a light toggles it. A light can also
// be hidden from the map entirely (shared with the Lights sidebar's
// Hide/Show, via the `lights_hidden` setting) without affecting its
// existence — it just won't clutter the room view.
// Lights are discovered from HA's entity registry and grouped by area_name.

// Placement is a paid lighting feature: PadSpan Bright Pro or PadSpan Pro
// (tier >= "bright" — licence.py's ladder, read off the settings payload).
function _isPro(ctx) {
  // The backend decides — it owns expiry, the grace window and the tier, and
  // the key itself is never sent to the frontend. This is a display gate
  // only; every paid action is enforced server-side regardless of what it says.
  const t = String(ctx.state.settings?.tier || "").toLowerCase();
  return t === "bright" || t === "pro";
}
// What the robot vacuum's features need, said once (the Robot vacuum add-on, once it is on sale).
function _vacuumNeeds() {
  return t("Your robovac's map, the robovac on the map, room location runs and the mistake finder need PadSpan Pro or the Robot vacuum add-on ({price}). Enter a key in Settings → Features → PadSpan licence.",
    { price: _addonPrice("vacuum") });
}
// Placement on its own rung (editions.js placementTier): the lighting tier's,
// as _isPro, unless it has moved down the ladder. Then the builder's drag,
// select, place and save are everyone's, and what a device looks like
// (shape, size, rotation, colour) and the other build tools stay _isPro's.
function _canPlace(ctx) {
  return _tierAtLeast(ctx.state.settings?.tier, _placementTier(ctx.state.settings));
}
// Alarm & security (the owner, 2026-11-25): a door's card on the map, and
// linking an opener or a lock to it. Bright or Pro as before (_isPro), or the
// add-on (editions.js addonAllowed). Every other tool here stays _isPro's.
function _alarmOk(ctx) {
  return _isPro(ctx) || _addonAllowed(ctx.state.settings, "alarm");
}
// A linked door / window / lock's own card (lights_map.js openBarrierCard):
// what a tap on its wall section opens, in the build tools and without them.
function _openDoorCard(ctx, model, eid) {
  const bar = ((model && model.rf_barriers_m) || []).find(b => b.linked_entity_id === eid);
  if (bar) openBarrierCard(ctx.hass, bar, { toast: (m, e) => ctx.toast(m, e), rerender: () => ctx.actions.renderRooms(),
    doorLockMap: ctx.state._lightsRegStore?.reg?.doorLockMap || {} });
}





// ─── Real-world metric room geometry + light placement (Lights tab) ───────
// Everything below renders from the app's UNIFIED real-world model
// (ModelStore.floors / room_geometry_m / map_transforms) — the same
// deduplicated, calibrated metric fabric the BLE positioning engine itself
// uses — never a single map's own room_bounds (a per-photo hand-traced
// derivative of that photo that duplicates whenever a floor has more than
// one uploaded map).





// Bounding box (metres) across a floor's real room_geometry_m shapes.
function _roomGeomBBoxM(roomGeoms) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const [, g] of roomGeoms) {
    if (g.type === "poly" && Array.isArray(g.points_m)) {
      for (const p of g.points_m) {
        const x = p[0], y = p[1];
        if (x < minX) minX = x; if (x > maxX) maxX = x;
        if (y < minY) minY = y; if (y > maxY) maxY = y;
      }
    } else if (g.type === "circle") {
      const cx = g.cx_m || 0, cy = g.cy_m || 0, r = g.r_m || 0.1;
      if (cx - r < minX) minX = cx - r; if (cx + r > maxX) maxX = cx + r;
      if (cy - r < minY) minY = cy - r; if (cy + r > maxY) maxY = cy + r;
    }
  }
  if (!isFinite(minX)) return { minX: 0, minY: 0, width: 6, height: 4.5 };
  const padX = Math.max(0.3, (maxX - minX) * 0.06), padY = Math.max(0.3, (maxY - minY) * 0.06);
  return {
    minX: minX - padX, minY: minY - padY,
    width: Math.max(0.5, (maxX - minX) + padX * 2),
    height: Math.max(0.5, (maxY - minY) + padY * 2),
  };
}



// The unified room + lights canvas for one real FLOOR (not one uploaded
// map). Room shapes come from model.room_geometry_m — the deduplicated,
// calibrated metric fabric — merged across every map on this floor. Always
// shows every (non-hidden) light — at its saved position if placed, auto-
// clustered around its room's centre otherwise. Pro adds: an "Add to Room"
// picker for unplaced lights, drag-to-move (against the currently active
// map), a shape/color/rotation inspector on the selected pin, and Save.
// Pan/zoom (wheel, drag, pinch, dblclick-reset, arrow/+/-/0 keys) is
// attachPanZoom, shared from pan_zoom.js (gap #11, best-in-class roadmap)
// — this file's own former _attachPanZoom, extracted so Overview's iso map
// and Calibration's Pin & Listen can use the identical implementation
// instead of two more hand-copies. `inner` must be an absolutely-
// positioned div filling `viewport` (transform-origin 0 0); `viewport`
// should have position:relative + overflow:hidden.


// ─── Lights tab — the builder for the Lights sidebar's map ────────────────
// The sidebar DISPLAYS the house-lights representation; this tab BUILDS it,
// on the identical shared view (views/lights_map.js): same maps, same rooms,
// same hexes, same codes, same controls, same index table. Every light
// already appears on the map — auto-clustered at its room's centre until
// placed — so the tools act directly on the hexes: click one to select it,
// drag it to where the light physically is, recolor it, or release it back
// to the auto cluster. Saving publishes the arrangement; the sidebar then
// shows exactly this map.
//
// Placement storage is unchanged (per-map `lights` entries in photo-fraction
// space via maps_update): a drag inverts the iso projection at the hex's own
// floor z back to world coords, then into the owning map's fraction space.
// The owning map is picked automatically — a placed hex moves on its own
// map; an auto hex lands on its floor's primary (best-calibrated) map. The
// user never sees or picks a photo here.

// Draft: mapId → scratch copy of that map's lights[]. Presence of a key IS
// the dirty marker; Save writes every drafted map, Discard drops them all.
// Which floor a given iso level IS — from the floor registry, not from
// whichever photo happens to sit at that height.
function _floorIdForZ(ctx, z, frame) {
  const floors = ctx.state.model?.floors || [];
  // Ask the RENDERER which floor it drew at this height. Matching on the
  // registry's `level` was wrong on any real install: every floor there has
  // level null, Number(null) is 0, so z=0 matched the first floor by accident
  // and every storey above it fell through to the "main" default. A light
  // dropped on the Upper floor was saved as main and vanished from the room
  // it was placed in. fabricFrame already resolves this (explicit level, then
  // base elevation, then registry order) and stacks the map with it, so the
  // inverse has to come from the same function or the two disagree.
  const drawn = floorIdAtLevel(frame, ctx.state.model, floors, z);
  if (drawn) return drawn;
  const f = floors.find(x => Number(x.level) === Number(z));
  if (f) return String(f.id);
  // No registry match: fall back to a floor the fabric already places here.
  const geo = ctx.state.model?.room_geometry_m || {};
  for (const g of Object.values(geo)) {
    const fid = String(g?.floor_id || "");
    if (!fid) continue;
    const ff = floors.find(x => String(x.id) === fid);
    if (ff && Number(ff.level) === Number(z)) return fid;
  }
  return "main";
}

// Which floor's plate a point (viewBox units) is over — plain geometry
// against each slab's top face (data-role="slabtop"), topmost-drawn plate
// first, ghosted (unfocused, opacity-dimmed) plates skipped. Geometry, not
// elementsFromPoint: the slab groups are pointer-events="none" on purpose (a
// plate must never swallow a click meant for a marker under it — the owner,
// 2026-09-14: "all devices [placed outside a room] are not selectable"), and
// a hit-test cannot see what takes no pointer events. null = no plate here.
function _floorZAtVb(svg, x, y) {
  const slabs = [...svg.querySelectorAll('g[data-role="floorslab"]')].reverse();
  for (const g of slabs) {
    const op = g.getAttribute("opacity");
    if (op !== null && Number(op) < 0.5) continue;
    const top = g.querySelector('polygon[data-role="slabtop"]');
    if (!top) continue;
    const pts = (top.getAttribute("points") || "").trim().split(/\s+/)
      .map(p => p.split(",").map(Number)).filter(p => p.length === 2 && p.every(Number.isFinite));
    if (pts.length >= 3 && pointInPolygon(pts, x, y)) {
      const z = Number(g.getAttribute("data-z"));
      if (Number.isFinite(z)) return z;
    }
  }
  return null;
}

// A floor is chosen, so the others are drawn faded (iso_lights.js).
function _aFloorIsFaded(svg) {
  return !!svg.querySelector('g[data-role="floorghost"]');
}

// A light belongs to a ROOM, and a room belongs to a floor. That is the floor
// the light keeps — dragging it around the map never re-assigns the storey.
//
// Taking the floor from whichever slab the pointer happened to be over made
// lights jump between storeys at random and, worse, stranded them: once a
// fixture had been written onto a floor its room is not on, it no longer drew
// with that room and there was nothing left to grab to bring it back.
//
// Order: the room's own floor from the fabric, then whatever the light was
// already stored with, and only then the drawn height.
//
// An outdoor room or a prior outdoor placement anchors NOTHING — outdoors is
// not a storey and the stack never draws it (see lightFloorId, lights_map.js),
// so either would only ever send the light straight back off the map.
function _floorIdForLight(ctx, eid, z, frame, lightsByEid) {
  const room = ((lightsByEid || {})[eid] || {}).area_name;
  if (room) {
    const geo = (ctx.state.model?.room_geometry_m || {})[room];
    const fid = geo && geo.floor_id;
    if (fid && !isOutdoorFloorId(fid)) return String(fid);
  }
  const prevFid = ((ctx.state.model?.light_positions_m || {})[eid] || {}).floor_id;
  if (prevFid && !isOutdoorFloorId(prevFid)) return String(prevFid);
  return _floorIdForZ(ctx, z, frame);
}

// ── Undo / redo over the DRAFT ──────────────────────────────────────────────
// Every edit (drag, nudge, handle, inspector field, spread, queue drop) first
// records what the draft held for the lights it is about to touch. Undo
// puts that back — a `null` means "no draft entry", i.e. back to what is
// committed. Save clears the history: what is committed is not undoable
// from here (Auto position is the way back for a committed placement).
function _undoStack(mapState) {
  return mapState._lightsUndo || (mapState._lightsUndo = createUndoStack());
}
function _draftSnapshot(mapState, eids) {
  const d = mapState._lightsDraftM || {};
  const snap = {};
  for (const eid of eids) snap[eid] = d[eid] ? { ...d[eid] } : null;
  return snap;
}
function _pushUndo(mapState, eids) { _undoStack(mapState).push(_draftSnapshot(mapState, eids)); }
function _applySnapshot(mapState, snap) {
  const d = mapState._lightsDraftM || (mapState._lightsDraftM = {});
  for (const [eid, entry] of Object.entries(snap)) {
    if (entry) d[eid] = { ...entry }; else delete d[eid];
  }
}
function _lightsUndo(ctx, mapState) {
  const st = _undoStack(mapState);
  const top = st.peekUndo();
  if (!top) return;
  // What redo will need is the CURRENT draft of the same lights.
  const prev = st.undo(_draftSnapshot(mapState, Object.keys(top)));
  _applySnapshot(mapState, prev);
  ctx.actions.renderRooms();
}
function _lightsRedo(ctx, mapState) {
  const st = _undoStack(mapState);
  const top = st.peekRedo();
  if (!top) return;
  const next = st.redo(_draftSnapshot(mapState, Object.keys(top)));
  _applySnapshot(mapState, next);
  ctx.actions.renderRooms();
}

// The level (iso z) a floor id is drawn at — the renderer's own mapping
// (frame.levelOf), so a queued drop lands on the storey its room is on.
// Inverting floorIdAtLevel missed every floor that shares a slab (the garden
// beside the ground floor) and fell back to Number(level): null is 0, the
// lowest slab — an outdoor barrier was hit-tested on the basement's (review
// round 13).
function _levelForFloorId(frame, model, floors, fid) {
  const z = Number(frame.levelOf(fid));
  return Number.isFinite(z) ? z : (frame.levels[0] || 0);
}

// A draft entry for a light dropped at metres (x_m, y_m) on floor fid —
// keeps whatever look it already had (colour, size, rotation, margin).
function _draftAt(ctx, o, eid, x_m, y_m, fid, source) {
  const draft = o.mapState._lightsDraftM || (o.mapState._lightsDraftM = {});
  const prev = draft[eid] || ((ctx.state.model || {}).light_positions_m || {})[eid] || {};
  draft[eid] = {
    x_m: Math.round(x_m * 1000) / 1000, y_m: Math.round(y_m * 1000) / 1000, floor_id: fid,
    color: prev.color || "#fbbf24",
    rotation: prev.rotation || 0, width_cm: prev.width_cm || 0, height_cm: prev.height_cm || 0,
    margin_cm: prev.margin_cm,
    label: prev.label || (o.lightsByEid[eid] ? o.lightsByEid[eid].friendly_name : eid),
    // Provenance, draft-only (see the Save handler): "manual" is a hand
    // placement or a drag/nudge of one; "auto" is an accepted room-centre
    // guess, shown as APPROXIMATE in the inspector until someone moves it.
    source: source || "manual",
    // A height the Height row set, not yet saved, moves with it.
    ...(prev._z ? { z_m: prev.z_m, _z: true } : null),
  };
}

// ── Door/window linking, directly on the Lights map ─────────────────────────
// 2026-09-09, from scratch after the first attempt ("pick a wall,
// then its two ends") turned out "impossible to use" and — worse — "was
// never visible": "when in the device, open/close sensor, allow the
// placement of a circle, that circle will start at 1 meter in real world
// size. The tool will allow you to increase the size of the circle, and
// then also move the circle. When clicking done, the two places the line
// intersects with the room line, those will be the edges of the opening.
// The part in the circle will be the opening." One click places the circle;
// dragging its body moves it, dragging its rim handle resizes it; Done cuts
// the wall it's over. The geometry (which wall, where it cuts) is
// circlePolylineIntersections/bestCircleWall (wall_geom.js, re-exported by
// stack_transform.js for this import line) — the SAME
// functions the live on-map preview uses (iso_lights.js), so preview and
// commit can never name a different wall or a different cut.

// Which floor a first click (before any circle exists) lands on — there is
// no single "current floor" the way Overview's slider has, since this map
// draws every storey stacked in one SVG. Try every floor's own wall set and
// keep whichever lands nearest the click — but the comparison has to happen
// in SCREEN space, not each floor's own inverse-projected world space.
//
// Found live (2026-09-09/10) — the "save fails though the circle is
// placed correctly" report: the ORIGINAL version here reprojected the SAME
// screen click through every candidate floor's OWN isoInv, then compared the
// resulting WORLD-space distances to that floor's own walls across floors.
// That compares numbers from different, non-aligned coordinate systems: each
// floor is stacked at its own screen offset (the Spacing/L-R sliders), so
// the reprojected point is a DIFFERENT world location per floor, and a wall
// on a floor nowhere near where the user actually clicked can still "win"
// purely because that floor's own stack offset happens to land its
// reprojection close to it — not because the click was anywhere near it on
// screen. A circle dragged squarely onto a Main-floor wall recorded world
// coordinates ~15m away, on the far side of the house, because a different
// floor's wall's screen-projected position happened to be nearer in THAT
// floor's own reprojected-world sense. Fixed: project every candidate wall
// INTO screen space instead, and compare against the click point directly —
// screen pixels are the one coordinate system every floor shares.
//
// Falls back to the lowest drawn storey when there are no walls to compare
// against yet (a bare click still has to land somewhere).
export function _doorCircleFloorForClick(ctx, o, frame, v) {
  const model = o.model || ctx.state.model;
  const floors = model?.floors || [];
  let best = null;
  for (const bar of (model?.rf_barriers_m || [])) {
    if (bar.linked_entity_id) continue;
    const pts = (bar.points_m || []).map(p => [Number(p[0]), Number(p[1])]);
    if (pts.length < 2) continue;
    const fid = String(bar.floor_id || "main");
    const z = _levelForFloorId(frame, model, floors, fid);
    // A wall on a floor the drawing has no slab for (no rooms, no lights) is
    // not on screen: it must not win the click (review round 14).
    if (!frame.levels.includes(z)) continue;
    const screenPts = pts.map(([px, py]) => frame.iso(px, py, z));
    const hit = nearestPointOnPolyline(screenPts, v.x, v.y);
    if (hit && (!best || hit.distSq < best.distSq)) best = { fid, z, distSq: hit.distSq };
  }
  if (best) {
    const [cx, cy] = frame.isoInv(v.x, v.y, best.z);
    return { fid: best.fid, cx, cy };
  }
  const fid = _floorIdForZ(ctx, frame.levels[0] || 0, frame);
  const z = _levelForFloorId(frame, model, floors, fid);
  const [cx, cy] = frame.isoInv(v.x, v.y, z);
  return { fid, cx, cy };
}

// A world-space radius, clamped to something a door or window could
// plausibly be — guards against a runaway drag collapsing it to nothing or
// stretching it across the whole building.
const DOOR_CIRCLE_MIN_R = 0.2;
const DOOR_CIRCLE_MAX_R = 6;

export function _cancelDoorCircle(mapState) {
  mapState._doorCircleEid = null;
  mapState._doorCircleM = null;
}

// Turns the in-progress door/window/lock circle (drawn on the Lights map,
// see iso_lights.js's own DOOR_CIRCLE_M preview) into a real, saved
// rf_barriers_m record linked to an entity. In order: find the wall the
// circle actually crosses (an existing RF Barrier, or — failing that —
// synthesize one from whichever room polygon edge the circle sits over, so
// a wall with no RF Barrier drawn on it can still host a door); refuse with
// a precise, actionable toast if nothing crosses at all; split that wall's
// polyline into before/opening/after at the two crossing points; and save
// the opening's own barrier (steel by default when the parent wall isn't,
// per the owner's 2026-09-10 ask, still overridable) linked to the entity.
export async function _commitDoorCircle(ctx, mapState) {
  const eid = mapState._doorCircleEid;
  const circle = mapState._doorCircleM;
  if (!eid || !circle) { _cancelDoorCircle(mapState); ctx.actions.renderRooms(); return; }
  const fid = circle.floorId;
  const allBarriers = ctx.state.model?.rf_barriers_m || [];
  const barriers = allBarriers.filter(b => String(b.floor_id || "main") === String(fid));
  const unlinked = barriers.filter(b => !b.linked_entity_id);
  let match = bestCircleWall(barriers, circle.x_m, circle.y_m, circle.r_m);

  // Only synthesize a barrier from a room edge when NOTHING already
  // explains this wall — bestCircleWall deliberately excludes an
  // ALREADY-LINKED barrier above, but an already-linked one crossing the
  // circle still means a real wall is recorded right here; a circle on an
  // existing door must find nothing to cut, not invent a duplicate,
  // overlapping wall on top of it (test_commit_never_matches_an_already_
  // linked_wall).
  const alreadyExplained = !match && barriers.some(b => {
    const pts = (b.points_m || []).map(p => [Number(p[0]), Number(p[1])]);
    return pts.length >= 2 && circlePolylineIntersections(pts, circle.x_m, circle.y_m, circle.r_m).length >= 2;
  });

  if (!match && !alreadyExplained) {
    const roomEdge = roomEdgeForCircle(ctx.state.model?.room_geometry_m, fid, circle.x_m, circle.y_m, circle.r_m);
    if (roomEdge) {
      try {
        const r = await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set", barrier: {
          name: `Wall (${roomEdge.room})`, material: "custom", attenuation_dbm: 6,
          floor_id: fid, points_m: roomEdge.points } });
        await ctx.actions.modelRefresh();
        if (r && r.barrier) {
          const refreshed = (ctx.state.model?.rf_barriers_m || [])
            .filter(b => String(b.floor_id || "main") === String(fid));
          match = bestCircleWall(refreshed, circle.x_m, circle.y_m, circle.r_m);
        }
      } catch (e) {
        ctx.toast("Could not create a wall from the room edge: " + ctx.helpers.errorText(e), true);
        return;
      }
    }
  }

  if (!match) {
    // Neither an existing RF Barrier nor any room's own polygon edge
    // crosses the circle — genuinely nothing here to link to yet. Naming
    // the actual nearest wall and how far short the circle falls turns the
    // next report into an exact repro instead of another guess.
    let nearestName = null, nearestGapM = null;
    for (const b of unlinked) {
      const pts = (b.points_m || []).map(p => [Number(p[0]), Number(p[1])]);
      if (pts.length < 2) continue;
      const hit = nearestPointOnPolyline(pts, circle.x_m, circle.y_m);
      if (!hit) continue;
      const gap = Math.sqrt(hit.distSq) - circle.r_m;
      if (nearestGapM === null || gap < nearestGapM) { nearestGapM = gap; nearestName = b.name || "wall"; }
    }
    const detail = nearestName
      ? ` Nearest wall ("${nearestName}") is ${nearestGapM > 0 ? nearestGapM.toFixed(2) + "m past the circle's own edge" : "already inside the circle, but not crossing its boundary twice"} — floor "${fid}", circle r=${circle.r_m.toFixed(2)}m at (${circle.x_m.toFixed(2)}, ${circle.y_m.toFixed(2)}).`
      : "";
    ctx.toast("Move or resize the circle so it crosses a wall — either a signal wall or a room's own edge." + detail, true);
    return;
  }
  const bar = match.bar;
  const points = (bar.points_m || []).map(p => [Number(p[0]), Number(p[1])]);
  const hits = match.hits;
  const split = splitPolylineAtTwoPositions(points, hits[0], hits[hits.length - 1]);
  if (!split.middle) {
    ctx.toast("Move the circle so it crosses more of the wall.", true);
    return;
  }
  // Millimetre precision, matching the Rooms-tab picker's own rounding.
  const round3 = (pts) => pts && pts.map(p => [Math.round(p[0] * 1000) / 1000, Math.round(p[1] * 1000) / 1000]);
  split.before = round3(split.before); split.middle = round3(split.middle); split.after = round3(split.after);
  // Defaults to the PARENT wall's own material — a door cut into a metal
  // wall is presumably steel too, matching the Rooms-tab picker's own
  // default; still editable afterward from either surface. The owner,
  // 2026-09-10: ask once, here, whether the door/window itself should
  // actually be steel (12 dB — same value the Rooms-tab material table
  // uses for "metal") rather than silently inherit the wall's material —
  // real exterior doors are frequently steel even when the wall around
  // them isn't, and this is the one place that knows a door is being cut
  // at all. Only the door/window section changes; the rest of the wall
  // keeps whatever material it already had.
  let material = bar.material || "custom";
  let atten = bar.attenuation_dbm ?? 6;
  if (material !== "metal" && confirm(
    `Set this door/window to steel (12 dB) instead of "${material}" (${atten} dB), inherited ` +
    `from the wall it's cut from? Only the door/window itself changes — the rest of the wall ` +
    `keeps its own material.`)) {
    material = "metal";
    atten = 12;
  }
  const setBarrier = (barrier) => ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set", barrier });
  try {
    if (split.before) {
      await setBarrier({ id: bar.id, name: bar.name, material: bar.material, rail: bar.rail,
        attenuation_dbm: bar.attenuation_dbm, floor_id: fid, points_m: split.before });
      await setBarrier({ name: `Door — ${bar.name || "Wall"}`, material, attenuation_dbm: atten,
        floor_id: fid, points_m: split.middle, linked_entity_id: eid });
      if (split.after) {
        await setBarrier({ name: `${bar.name || "Wall"} (2)`, material: bar.material, rail: bar.rail,
          attenuation_dbm: bar.attenuation_dbm, floor_id: fid, points_m: split.after });
      }
    } else if (split.after) {
      await setBarrier({ id: bar.id, name: bar.name, material: bar.material, rail: bar.rail,
        attenuation_dbm: bar.attenuation_dbm, floor_id: fid, points_m: split.after });
      await setBarrier({ name: `Door — ${bar.name || "Wall"}`, material, attenuation_dbm: atten,
        floor_id: fid, points_m: split.middle, linked_entity_id: eid });
    } else {
      await setBarrier({ id: bar.id, name: `Door — ${bar.name || "Wall"}`, material, attenuation_dbm: atten,
        floor_id: fid, points_m: split.middle, linked_entity_id: eid });
    }
    await ctx.actions.modelRefresh();
    ctx.toast(`Linked — "${bar.name || "wall"}" now shows open/closed on the map.`);
  } catch (e) {
    ctx.toast("Could not link the door: " + ctx.helpers.errorText(e), true);
  }
  _cancelDoorCircle(mapState);
  ctx.actions.renderRooms();
}

// Wire the build tools onto the shared iso SVG: click any hex to select it,
// drag any hex to place/move it. Runs after every SVG rebuild.
export function _wireLightsBuild(ctx, isoDiv, o) {
  const svg = isoDiv.querySelector("svg");
  if (!svg) return;
  const toVB = (ev) => {
    const p = svg.createSVGPoint();
    p.x = ev.clientX; p.y = ev.clientY;
    const m = svg.getScreenCTM();
    return m ? p.matrixTransform(m.inverse()) : { x: 0, y: 0 };
  };
  const mapState = o.mapState;
  const selSet = mapState._selSet || (mapState._selSet = new Set());
  // The drag inverts through THE SAME frame the renderer just drew with —
  // same function, same fabric, same live slider values — so a dropped light
  // lands where it was dropped by construction. This used to be a re-derived
  // copy of the projection, which could disagree with the drawing.
  // The model the SVG was DRAWN with, which includes unsaved drafts. Building
  // this from ctx.state.model instead meant that as soon as one light had an
  // unsaved position the two frames could differ in extent, and therefore in
  // scale — the next drag then inverted through a slightly different
  // projection and the light landed short of the pointer.
  const frameModel = o.model || ctx.state.model;
  const frame = fabricFrame(frameModel, frameModel?.floors || ctx.state.model?.floors || [],
                            o.view.floorGap, o.view.horizGap);

  _wireLightsPicker(ctx, isoDiv, svg, o, toVB);
  _wireDoorCircle(ctx, isoDiv, svg, o, toVB, frame, mapState);
  const stackAt = _wireHoverHud(ctx, isoDiv, svg, o);

  // The drop-marker pin: a second way to place the selected light, dragged
  // from its parked corner onto the map. Reuses exactly the projection
  // (toVB → frame.isoInv, inside o.onDropPlace) every other placement path
  // here already goes through.
  const dropG = isoDiv.querySelector('g[data-role="dropmarker"]');
  if (dropG && o.onDropPlace) {
    dropG.style.touchAction = "none";
    dropG.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 && ev.pointerType === "mouse") return;
      ev.preventDefault(); ev.stopPropagation();
      const start = toVB(ev);
      let moved = false;
      // Screen pixels, not viewBox units — same rule as the marker drag
      // below: a viewBox delta scales with fit/zoom, a fingertip does not.
      const downCX = ev.clientX, downCY = ev.clientY;
      const ARM_PX = ev.pointerType === "mouse" ? 4 : 10;
      try { dropG.setPointerCapture(ev.pointerId); } catch (_) {}
      const mm = (e) => {
        const v = toVB(e);
        const dx = v.x - start.x, dy = v.y - start.y;
        if (!moved && Math.hypot((e.clientX || 0) - downCX, (e.clientY || 0) - downCY) > ARM_PX) moved = true;
        if (moved) dropG.setAttribute("transform", `translate(${dx},${dy})`);
      };
      const up = (e) => {
        dropG.removeEventListener("pointermove", mm);
        dropG.removeEventListener("pointerup", up);
        dropG.removeEventListener("pointercancel", up);
        try { dropG.releasePointerCapture(ev.pointerId); } catch (_) {}
        // The pin is redrawn fresh at its home corner on the next render
        // regardless — no transform to clean up beyond this one frame.
        if (!moved || e.type === "pointercancel") return;
        const v = toVB(e);
        // Dropped outside the drawing entirely (e.g. over the toolbar):
        // treat it the same as a cancelled drag, not a placement at the edge.
        const box = svg.viewBox && svg.viewBox.baseVal;
        if (box && (v.x < box.x || v.x > box.x + box.width || v.y < box.y || v.y > box.y + box.height)) return;
        // Which floor's plate the pin landed on — only ever consulted by
        // onDropPlace for a light with nothing to anchor a storey from (no
        // room / outdoor room, never placed), so a first placement lands on
        // the storey it was dropped on instead of always the lowest one. By
        // geometry (_floorZAtVb) — the plate covers the WHOLE floor, empty
        // ground just outside a room included.
        const dropZ = _floorZAtVb(svg, v.x, v.y);
        // A floor chosen: off its plate, the pin goes home and nothing moves
        // (as the queue's tap, below). No render follows, so it has to go now.
        if (dropZ === null && _aFloorIsFaded(svg)) { dropG.removeAttribute("transform"); return; }
        // A floor chosen, and the pin's light keeps another: refused as the
        // queue's tap is. Nothing placed, and the queue isn't touched.
        const pinEid = o.mapState._selLight && o.mapState._selLight.eid;
        const pinLight = pinEid && o.lightsByEid[pinEid];
        if (pinLight && _aFloorIsFaded(svg)) {
          const floors = ctx.state.model?.floors || [];
          const ownZ = _levelForFloorId(frame, ctx.state.model, floors, _floorIdForLight(ctx, pinEid, dropZ, frame, o.lightsByEid));
          if (ownZ !== dropZ) {
            ctx.toast(`${pinLight.code} belongs on ${floorNameAtLevel(frame, ctx.state.model, floors, ownZ) || "another floor"}. Choose that floor first.`);
            dropG.removeAttribute("transform");
            return;
          }
        }
        o.onDropPlace(v.x, v.y, dropZ);
      };
      dropG.addEventListener("pointermove", mm);
      dropG.addEventListener("pointerup", up);
      dropG.addEventListener("pointercancel", up);
    });
  }

  // Selection highlight — the one selected light (inspector) AND every light
  // in the multi-selection (shift-click, or a room name), so the map and the
  // lit index rows point at the same things.
  const selEid = o.mapState._selLight ? o.mapState._selLight.eid : null;
  const highlight = (eid, strong) => {
    const g = isoDiv.querySelector(`g.lhex[data-eid="${CSS.escape(eid)}"]`);
    // Not just polygons: a marker is a polygon, circle, rect or path depending
    // on the fixture shape, and selecting anything but a hexagon/triangle/
    // diamond would otherwise show no highlight at all. data-hit elements are
    // the invisible click plates, which are never the thing to outline.
    const mark = g && [...g.querySelectorAll("polygon,circle,rect,path,line")]
      .find(n => !n.hasAttribute("data-hit"));
    if (mark) { mark.setAttribute("stroke", "#e879f9"); mark.setAttribute("stroke-width", strong ? "3.5" : "2.2"); }
    return g;
  };
  for (const eid of selSet) if (eid !== selEid) highlight(eid, false);
  if (selEid) {
    const g = highlight(selEid, true);
    if (g && o.mapState._lightsTransform) {
      _wireTransformHandles(ctx, svg, g, selEid, frame, o, toVB);
    }
  }

  // Room name → select every light in the room (the multi-selection). A
  // plain click only selects; jumping the table down to the row is gated on
  // a long press (2026-09-11: selecting on the map "just pops to the
  // part of the list with the device... kills most of the functionality of
  // the lights map edit" — every select-on-map used to scroll the table
  // unconditionally, which fights exactly the repeated map-only selection a
  // multi-light edit needs). 500ms matches the row's own long-press-for-
  // controls elsewhere in this table.
  for (const rg of isoDiv.querySelectorAll("g.lroom[data-room]")) {
    let lpTimer = null, ringT = null, ring = null, longPressed = false;
    const rrect = rg.querySelector("rect");
    // 2026-09-16 finding: this was the one gesture on the tab with no
    // touch-action of its own and no pointer capture — every other hold
    // here (marker drag, resize handles, door circle) sets both. Without
    // them, a real finger's natural micro-drift during the hold can read
    // to the BROWSER as the start of a scroll (.lv-stage is overflow:auto)
    // and get silently taken over for panning instead of completing the
    // press — relying on pointerleave alone to notice was never reliable.
    rg.style.touchAction = "none";
    let downX = 0, downY = 0, capturedId = null;
    rg.addEventListener("pointerdown", (ev) => {
      try { rg.setPointerCapture(ev.pointerId); capturedId = ev.pointerId; } catch (_) {}
      downX = ev.clientX; downY = ev.clientY;
      longPressed = false;
      // The same ring a marker's own long press already shows (wireUseSurface
      // / pressRing) — appears at PRESS_RING_MS, fills to HOLD_MS, gold once
      // armed. 2026-09-15: "add the little animation where is it not
      // used now" — pure visual, the longPressed timing below is untouched.
      if (rrect) {
        const rx = parseFloat(rrect.getAttribute("x")), ry = parseFloat(rrect.getAttribute("y"));
        const rw2 = parseFloat(rrect.getAttribute("width")), rh2 = parseFloat(rrect.getAttribute("height"));
        ringT = setTimeout(() => { ring = pressRing(svg, rx + rw2 / 2, ry + rh2 / 2, Math.max(14, rh2 * 0.9)); }, PRESS_RING_MS);
      }
      lpTimer = setTimeout(() => { longPressed = true; if (ring) ring.classList.add("armed"); }, HOLD_MS);
    });
    const cancelTimer = () => {
      if (lpTimer) { clearTimeout(lpTimer); lpTimer = null; }
      if (ringT) { clearTimeout(ringT); ringT = null; }
      if (ring) { try { ring.remove(); } catch (_) {} ring = null; }
      if (capturedId !== null) { try { rg.releasePointerCapture(capturedId); } catch (_) {} capturedId = null; }
    };
    // Real screen pixels off the raw event, matching wireUseSurface's own
    // SLOP_PX=8 (lights_map.js) — not a zoom-dependent viewBox delta, which
    // is a separate, larger inconsistency this session's fixes do not
    // attempt to resolve everywhere (see the redesign notes).
    rg.addEventListener("pointermove", (ev) => {
      // Only while still WAITING to arm — once armed (longPressed=true),
      // movement must not un-arm it, matching every other hold in this
      // file: a hold that's already completed doesn't get cancelled by the
      // hand settling before lifting.
      if (longPressed) return;
      // Touch-aware, like the marker/door-section holds (found in the
      // Phase 2a press-and-hold audit, 2026-09-19: this was the one hold
      // surface still on a flat 8px for every pointer type — a finger's
      // natural tremor during a still 500ms hold routinely exceeds that,
      // so a room-name hold could still silently fail to arm on touch).
      if (Math.hypot(ev.clientX - downX, ev.clientY - downY) > (ev.pointerType === "mouse" ? 8 : 10)) cancelTimer();
    });
    rg.addEventListener("pointerup", cancelTimer);
    rg.addEventListener("pointerleave", cancelTimer);
    rg.addEventListener("pointercancel", cancelTimer);
    rg.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const room = rg.getAttribute("data-room");
      const eids = Object.values(o.lightsByEid).filter(l => l.area_name === room).map(l => l.entity_id);
      if (!eids.length) return;
      selSet.clear();
      for (const e of eids) selSet.add(e);
      o.mapState._selLight = { eid: eids[0], mapId: null };
      if (longPressed) o.mapState._focusRow = eids[0];
      ctx.actions.renderRooms();
    });
  }

  // A linked door / window / lock is a section of WALL, not a marker — the
  // renderer draws it pointer-events:none, so it never had anything to press.
  // The builder asks for an invisible hit path over each one (barrierHit).
  // A still HOLD on it jumps the index to that device's row, the same
  // gesture every marker already has. A plain TAP (2026-09-22: "the
  // ability to click on the line... bring up a card") opens the same
  // open/closed card the Atlas sidebar offers — safe on a bare tap, since
  // the card itself never changes anything; only a button pressed INSIDE
  // it does, same two-step shape as every other holdable marker's controls.
  for (const hb of isoDiv.querySelectorAll("polyline.lbarhit[data-eid]")) {
    const heid = hb.getAttribute("data-eid");
    hb.style.touchAction = "none";
    let lpTimer = null, ringT = null, ring = null, armed = false, downX = 0, downY = 0, capId = null;
    const clear = () => {
      if (lpTimer) { clearTimeout(lpTimer); lpTimer = null; }
      if (ringT) { clearTimeout(ringT); ringT = null; }
      if (ring) { try { ring.remove(); } catch (_) {} ring = null; }
      if (capId !== null) { try { hb.releasePointerCapture(capId); } catch (_) {} capId = null; }
    };
    hb.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 && ev.pointerType === "mouse") return;
      // A second pointerdown while one is already in progress (two fingers
      // on the same barrier, or a rapid re-press) must not overwrite this
      // gesture's state out from under it — found in the Phase 2a press-
      // and-hold audit, 2026-09-19: without this, the FIRST pointer's
      // eventual pointerup called clear() on state that by then belonged
      // to the SECOND, still-in-progress gesture, silently un-arming it
      // and releasing its capture.
      if (capId !== null) return;
      ev.preventDefault(); ev.stopPropagation();
      // Ownership is tracked independently of whether the real capture call
      // below succeeds — it used to be set as a side effect INSIDE that same
      // try, so a browser that refused capture (or a test harness that
      // doesn't implement the API at all) left capId permanently null and
      // silently defeated every ev.pointerId===capId guard above.
      capId = ev.pointerId;
      try { hb.setPointerCapture(ev.pointerId); } catch (_) {}
      downX = ev.clientX; downY = ev.clientY; armed = false;
      const cx = parseFloat(hb.getAttribute("data-cx")), cy = parseFloat(hb.getAttribute("data-cy"));
      ringT = setTimeout(() => { ring = pressRing(svg, cx, cy, 12); }, PRESS_RING_MS);
      lpTimer = setTimeout(() => { armed = true; if (ring) ring.classList.add("armed"); }, HOLD_MS);
    });
    hb.addEventListener("pointermove", (ev) => {
      if (ev.pointerId !== capId || armed) return;
      if (Math.hypot(ev.clientX - downX, ev.clientY - downY) > (ev.pointerType === "mouse" ? 4 : 10)) clear();
    });
    hb.addEventListener("pointerup", (ev) => {
      if (ev.pointerId !== capId) return;
      const wasArmed = armed; armed = false; clear();
      if (!wasArmed) {
        _openDoorCard(ctx, o.model, heid);
        return;
      }
      o.mapState._focusRow = heid;
      ctx.actions.renderRooms();
    });
    hb.addEventListener("pointercancel", (ev) => { if (ev.pointerId !== capId) return; armed = false; clear(); });
    hb.addEventListener("click", (ev) => ev.stopPropagation());
  }

  // Door/window circle tool: armed by the Lights row's "Place" button
  // (host.onConfigureDoor). The first click after arming drops a 1m-radius
  // circle right there; once it exists, this handler steps aside — dragging
  // the circle (its body to move, its rim handle to resize — see
  // _wireDoorCircle below) is how it's adjusted from then on, and the
  // unsaved-opening bar at the top of the tab (Save/Discard, same as every
  // other draft edit here) finishes the gesture, not another click on the
  // map or a button in the row.
  svg.addEventListener("click", (ev) => {
    if (!mapState._doorCircleEid || mapState._doorCircleM) return;
    if (ev.target && ev.target.closest && ev.target.closest("g.lhex, g.lroom, g.lfloor, .lpick")) return;
    const v = toVB(ev);
    const picked = _doorCircleFloorForClick(ctx, o, frame, v);
    mapState._doorCircleM = { x_m: picked.cx, y_m: picked.cy, r_m: 1, floorId: picked.fid };
    // The nearest wall can be on a floor that isn't chosen: the circle fades with
    // that floor and takes no taps, so it's chosen first.
    const pickedZ = _levelForFloorId(frame, ctx.state.model, ctx.state.model?.floors || [], picked.fid);
    ctx.toast([...svg.querySelectorAll('g[data-role="floorghost"]')].some(g => Number(g.getAttribute("data-z")) === pickedZ)
      ? `The nearest wall is on ${floorNameAtLevel(frame, ctx.state.model, ctx.state.model?.floors || [], pickedZ) || "another floor"}. Choose that floor to drag the circle, then Save opening above.`
      : "Drag the circle to position it, drag its edge to resize, then Save opening above.");
    ctx.actions.renderRooms();
  });

  // The placement queue: while lights are queued, a tap on the GROUND (not
  // on a marker) drops the next one there, in metres, on the floor its room
  // is on — or on the storey in focus when it has no room.
  svg.addEventListener("click", (ev) => {
    const q = o.mapState._placeQueue || [];
    if (!q.length) return;
    if (mapState._doorCircleEid) return;
    if (ev.target && ev.target.closest && ev.target.closest("g.lhex, g.lroom, g.lfloor, .lpick")) return;
    const eid = q[0];
    const l = o.lightsByEid[eid];
    if (!l) { q.shift(); ctx.actions.renderRooms(); return; }
    const floors = ctx.state.model?.floors || [];
    // The room's floor, then a floor it was stored on before, then the
    // lowest drawn storey — same order _floorIdForLight uses for a drag.
    // An outdoor room / prior outdoor placement anchors nothing — see
    // lightFloorId (lights_map.js); this is the gear the slab hit is FOR.
    const geo = (ctx.state.model?.room_geometry_m || {})[l.area_name];
    let fid = geo && geo.floor_id && !isOutdoorFloorId(geo.floor_id) ? String(geo.floor_id) : null;
    if (!fid) { const prev = ((ctx.state.model || {}).light_positions_m || {})[eid]; fid = prev && prev.floor_id && !isOutdoorFloorId(prev.floor_id) ? String(prev.floor_id) : null; }
    const v = toVB(ev);
    const hitZ = _floorZAtVb(svg, v.x, v.y);
    // A floor chosen: a faded floor ignores taps (its names and markers take
    // none, so the tap lands here), and only a chosen plate takes the light.
    if (hitZ === null && _aFloorIsFaded(svg)) return;
    if (!fid) {
      // Nothing to anchor a storey from (no room / outdoor room, never
      // placed) — the plate actually tapped, by geometry (_floorZAtVb: the
      // plate covers the whole floor, empty ground included), matching this
      // handler's own comment above. Used to always fall through to the
      // lowest floor regardless of where the tap landed.
      fid = _floorIdForZ(ctx, Number.isFinite(hitZ) ? hitZ : (frame.levels[0] || 0), frame);
    }
    const z = _levelForFloorId(frame, ctx.state.model, floors, fid);
    // A floor chosen, and this light keeps another: the point tapped on this
    // plate would land off the plan on its own floor. It stays in the queue.
    if (z !== hitZ && _aFloorIsFaded(svg)) {
      ctx.toast(`${l.code} belongs on ${floorNameAtLevel(frame, ctx.state.model, floors, z) || "another floor"}. Choose that floor first.`);
      return;
    }
    const [x_m, y_m] = frame.isoInv(v.x, v.y, z);
    _pushUndo(o.mapState, [eid]);
    _draftAt(ctx, o, eid, x_m, y_m, fid, "manual");
    q.shift();
    o.mapState._selLight = { eid, mapId: null };
    o.mapState._focusRow = eid;
    ctx.toast(q.length ? `Placed ${l.code} · ${q.length} to go — tap the map for ${o.lightsByEid[q[0]] ? o.lightsByEid[q[0]].code : "the next"}` : `Placed ${l.code} — queue done`);
    ctx.actions.renderRooms();
  });

  // Keyboard: arrows nudge the selection in metres (1 cm; 10 cm with Shift);
  // Escape clears the selection AND the placement queue; Ctrl+Z / Ctrl+Y
  // undo and redo. The stage takes focus on a click so the keys reach it.
  isoDiv.setAttribute("tabindex", "0");
  isoDiv.style.outline = "none";
  if (mapState._stageHovering === undefined) mapState._stageHovering = false;
  if (!isoDiv._keysWired) {
    isoDiv._keysWired = true;
    isoDiv.addEventListener("pointerdown", () => { try { isoDiv.focus({ preventScroll: true }); } catch (_) {} });
    // Tracked on mapState, not isoDiv — isoDiv itself is recreated by every
    // full ctx.actions.renderRooms() (selecting a light is exactly such a
    // render), so a flag living on the DOM node would reset to "not
    // hovering" on the very next render even while the pointer never
    // actually left the stage, making "click a light, then immediately
    // press an arrow key" — the ordinary case — silently do nothing (found
    // in review). mapState survives across renders, so once a real
    // pointerenter has fired it stays true through any number of rebuilds
    // until an actual pointerleave. Not isoDiv.matches(":hover") either —
    // a real hover pseudo-class needs a CSS engine the node test harness's
    // dom_shim doesn't have, and pointerenter/leave is exactly what :hover
    // resolves to anyway for a mouse/trackpad (the only input that sends
    // real arrow-key events at all — a touch device with no physical
    // keyboard never fires this handler in the first place).
    isoDiv.addEventListener("pointerenter", (ev) => { if (ev.pointerType !== "touch") mapState._stageHovering = true; });
    isoDiv.addEventListener("pointerleave", () => { mapState._stageHovering = false; });
    isoDiv.addEventListener("keydown", (ev) => {
      const ms = o.mapState;
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") { ev.preventDefault(); if (ev.shiftKey) _lightsRedo(ctx, ms); else _lightsUndo(ctx, ms); return; }
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "y") { ev.preventDefault(); _lightsRedo(ctx, ms); return; }
      if (ev.key === "Escape") { (ms._selSet || new Set()).clear(); ms._selLight = null; ms._placeQueue = []; _cancelDoorCircle(ms); ctx.actions.renderRooms(); return; }
      const step = ev.shiftKey ? 0.10 : 0.01;
      const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[ev.key];
      if (!d) return;
      // The stage keeps DOM focus for as long as nothing else takes it —
      // clicking non-interactive page content (reading something, say)
      // doesn't move focus away, so a selection made minutes earlier could
      // still silently absorb an arrow key pressed for an unrelated reason
      // (scrolling by habit, navigating elsewhere) and nudge it a step.
      // Requiring the pointer to actually be over the stage right now — the
      // same gate map/canvas tools everywhere use for keyboard shortcuts —
      // closes that off without a timer or any other state to get stale.
      // Found live, 2026-09-09: "some of the motion sensors on the lights
      // tab are beginning to wander from their locations."
      if (!ms._stageHovering) return;
      ev.preventDefault();
      const targets = ms._selSet && ms._selSet.size ? [...ms._selSet] : (ms._selLight ? [ms._selLight.eid] : []);
      const placed = targets.filter(eid => (ms._lightsDraftM || {})[eid] || ((ctx.state.model || {}).light_positions_m || {})[eid]);
      if (!placed.length) return;
      _pushUndo(ms, placed);
      for (const eid of placed) {
        const cur = (ms._lightsDraftM || {})[eid] || ((ctx.state.model || {}).light_positions_m || {})[eid];
        // A deliberate nudge is the same kind of hand-adjustment a drag is —
        // it graduates an approximate position to manual, same as dragging it.
        _draftAt(ctx, o, eid, Number(cur.x_m) + d[0], Number(cur.y_m) + d[1], cur.floor_id, "manual");
      }
      ctx.actions.renderRooms();
    });
  }

  for (const g of isoDiv.querySelectorAll("g.lhex[data-eid]")) {
    const eid = g.getAttribute("data-eid");
    const z = parseFloat(g.getAttribute("data-z") || "0");

    // Pointer events, not mouse events: one code path covers mouse, touch and
    // pen (the builder was unusable on a tablet), and pointer capture
    // guarantees the release fires even if the finger/cursor leaves the SVG —
    // which is what previously left _editDragging stuck true and froze every
    // panel render until reload.
    // Without this the browser claims the gesture for panning/scrolling and
    // the pointermove stream stops after a few pixels — touch drag would look
    // supported and silently do nothing.
    g.style.touchAction = "none";
    g.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 && ev.pointerType === "mouse") return;
      ev.preventDefault(); ev.stopPropagation();
      const start = toVB(ev);
      // Grab offset: dragging must move the hex by the pointer's DELTA, not
      // teleport its centre to the pointer — otherwise grabbing a hex near its
      // edge snaps the light sideways by that offset on drop.
      // Anchor on the fixture's own centre, which the renderer stamps on the
      // group and which is never scaled or rotated. The group's bounding box
      // is NOT that centre: it includes the code label's box below the marker,
      // so it sat about 6 px low and every drag landed high by that much —
      // consistently, which on a short move reads as the light snapping back.
      // Reading it off the label's own x/y worked only while the label sits ON
      // the marker; in Showcase it moves below, and the offset would be back.
      // parseFloat, not Number: Number(null) is 0, which is a real coordinate,
      // so a marker without the attribute would silently anchor at the origin.
      let originCx = parseFloat(g.getAttribute("data-cx"));
      let originCy = parseFloat(g.getAttribute("data-cy"));
      if (!Number.isFinite(originCx) || !Number.isFinite(originCy)) {
        try {
          const bb = g.getBBox();
          originCx = bb.x + bb.width / 2;
          originCy = bb.y + bb.height / 2;
        } catch (_) { originCx = start.x; originCy = start.y; }
      }
      let moved = false;
      // Slop is measured in REAL SCREEN PIXELS off the raw event, never in
      // viewBox units (2026-09-19: "press and hold doesn't work for
      // all devices"). toVB() deltas scale with how the drawing is fitted
      // and zoomed: on a big house shown on a small screen one screen pixel
      // is several viewBox units, so the old "3 units cancels the hold / 8
      // units arms the drag" tripped on sub-pixel jitter — a hold could
      // never complete, and a plain tap could register as a drag and nudge
      // the fixture. A fingertip also rolls far more than a mouse while
      // held still, so touch/pen get a finger-sized tolerance.
      const downCX = ev.clientX, downCY = ev.clientY;
      const HOLD_SLOP_PX = ev.pointerType === "mouse" ? 4 : 10;
      const DRAG_ARM_PX = ev.pointerType === "mouse" ? 8 : 12;
      // The table-jump is gated on a long press, not a plain select (the owner,
      // 2026-09-11: selecting on the map "just pops to the part of the list
      // with the device... kills most of the functionality of the lights
      // map edit" — every click used to scroll the table out from under
      // whatever you were doing on the map). Cancelled the instant this
      // turns into a drag, same threshold (500ms) the row's own long-press
      // uses elsewhere in this table.
      let longPressed = false;
      let longPressCancelled = false;
      // The same ring wireUseSurface's own marker hold already shows —
      // appears at PRESS_RING_MS, fills to HOLD_MS, gold once armed. The owner,
      // 2026-09-15: "add the little animation where is it not used now" —
      // purely visual, layered onto the SAME lpTimer/longPressed this
      // already ran on, not a second timer with its own timing to drift.
      let ring = null;
      const ringT = setTimeout(() => { ring = pressRing(svg, originCx, originCy, 12); }, PRESS_RING_MS);
      const lpTimer = setTimeout(() => { longPressed = true; if (ring) ring.classList.add("armed"); }, HOLD_MS);
      const cancelRing = () => { clearTimeout(ringT); if (ring) { try { ring.remove(); } catch (_) {} ring = null; } };
      try { g.setPointerCapture(ev.pointerId); } catch (_) {}
      // Group drag: when the grabbed light is part of the multi-selection,
      // every selected PLACED light moves with it by the same delta — each
      // from its own centre, so the arrangement is kept.
      const group = (selSet.has(eid) && selSet.size > 1)
        ? [...selSet].filter(e2 => e2 !== eid).map(e2 => {
            const g2 = isoDiv.querySelector(`g.lhex[data-eid="${CSS.escape(e2)}"][data-placed="1"]`);
            return g2 ? { eid: e2, g: g2, cx: parseFloat(g2.getAttribute("data-cx")), cy: parseFloat(g2.getAttribute("data-cy")),
                          z: parseFloat(g2.getAttribute("data-z") || "0") } : null;
          }).filter(Boolean)
        : [];
      const mm = (e) => {
        const v = toVB(e);
        const dx = v.x - start.x, dy = v.y - start.y;
        // The long press is cancelled by ANY real movement (3px — plain click
        // jitter, not the 8px drag-arm threshold below), not just a completed
        // drag. Found live (2026-09-11): a slow, deliberate drag that
        // hadn't yet crossed 8px when 500ms elapsed still had longPressed
        // flip true underneath it — so releasing a hair under the drag
        // threshold, which happens naturally on a careful/slow drag, jumped
        // to the table instead of just doing nothing. Cancelling on the
        // first sign of movement, whether or not it ever becomes a drag,
        // means only a genuinely STILL press can ever set longPressed.
        const screenD = Math.hypot((e.clientX || 0) - downCX, (e.clientY || 0) - downCY);
        if (!longPressCancelled && !longPressed && screenD > HOLD_SLOP_PX) {
          longPressCancelled = true;
          clearTimeout(lpTimer);
          cancelRing();
        }
        // Arm the drag (and the render freeze) only once this is genuinely a
        // drag. 8px, not 3: every hex is draggable now, so a twitch while
        // select-clicking an auto-clustered light would pin it. 3px is inside
        // normal click jitter (and inside a fingertip's), 8px is not.
        if (!moved && screenD > DRAG_ARM_PX) {
          moved = true;
          o.mapState._editDragging = true;   // suppress poll re-renders mid-drag
        }
        if (moved) {
          g.setAttribute("transform", `translate(${dx},${dy})`);
          for (const m of group) m.g.setAttribute("transform", `translate(${dx},${dy})`);
          // The Transform overlay (box/handles/stand-in — see
          // _wireTransformHandles) is a SEPARATE layer, anchored on this
          // light's position at the moment it was drawn, not re-read on
          // every frame — so a plain move-drag (not one of its own resize/
          // rotate handles) used to leave it standing still while the light
          // slid out from under it, with nothing visible moving until the
          // drop (2026-09-11: "the object doesn't move until you let
          // go of it, so there is not real visual indicator of where you
          // moved it to"). Sliding the WHOLE overlay by the same delta
          // keeps it glued to the light for the length of the drag.
          if (o.mapState._lightsTransform && o.mapState._selLight?.eid === eid) {
            const lxform = isoDiv.querySelector("g.lxform");
            if (lxform) lxform.setAttribute("transform", `translate(${dx},${dy})`);
          }
        }
      };
      const up = (e) => {
        g.removeEventListener("pointermove", mm);
        g.removeEventListener("pointerup", up);
        g.removeEventListener("pointercancel", up);
        clearTimeout(lpTimer);
        cancelRing();
        try { g.releasePointerCapture(ev.pointerId); } catch (_) {}
        o.mapState._editDragging = false;
        if (!moved || e.type === "pointercancel") {
          g.removeAttribute("transform");
          for (const m of group) m.g.removeAttribute("transform");
          // A cancelled gesture (the OS yanking the touch away) does
          // nothing at all — never a toggle, never a select — matching
          // every sibling drag handler on this tab (2026-09-16/17 finding).
          if (e.type === "pointercancel") return;
          // Alt+click and shift-click are deliberate, modifier-gated power
          // moves — already "harder to reach" by construction, so they keep
          // selecting/cycling regardless of hold time. The browser always
          // hands the click to the marker on TOP, so alt+click is the way
          // to reach one underneath it — the next marker down the stack at
          // the pointer, cycling round on repeated Alt+clicks (the owner,
          // 2026-09-12: "make it so the device underneath can also be
          // selected somehow"). The hover HUD names the stack
          // (_wireHoverHud) so you can see what you're cycling through.
          const hasModifier = e.altKey || ev.altKey || ev.shiftKey || o.mapState._multiSelect;
          // 2026-09-17: "if I click anywhere on a shape created to
          // represent a device, most cases a light, the primary should
          // always be to turn on that light/device. Secondary features
          // should be more difficult to activate." A plain quick tap with
          // no modifier and no genuine hold now toggles the device — the
          // SAME primary gesture the sidebar and Preview-as-sidebar mode
          // already use (wireUseSurface) — instead of selecting it for the
          // builder's own tools. Selecting for edit/transform moves to the
          // harder-to-reach gesture: a real 500ms+ still hold, exactly the
          // ring/HOLD_MS this handler already tracked for the table-jump.
          if (!hasModifier && !longPressed) {
            if (o.toggle) o.toggle(eid);
            return;
          }
          let selEid = eid;
          if ((e.altKey || ev.altKey) && stackAt) {
            const stack = stackAt(e.clientX, e.clientY);
            if (stack.length > 1) {
              const i = stack.indexOf(o.mapState._selLight ? o.mapState._selLight.eid : null);
              selEid = stack[i < 0 ? 1 : (i + 1) % stack.length];
            }
          }
          if (ev.shiftKey || o.mapState._multiSelect) {
            if (selSet.has(selEid)) selSet.delete(selEid); else selSet.add(selEid);
            if (o.mapState._selLight && selSet.size && !selSet.has(o.mapState._selLight.eid)) selSet.add(o.mapState._selLight.eid);
          } else {
            selSet.clear();
          }
          o.mapState._selLight = { eid: selEid, mapId: null };
          if (longPressed) o.mapState._focusRow = selEid;
          ctx.actions.renderRooms();
          return;
        }
        const v = toVB(e);
        // Straight to metres. The fabric IS the coordinate system, so there is
        // no scale to look up, no map to own the light, and nothing to refuse
        // when no photo has been measured.
        const [x_mRaw, y_mRaw] = frame.isoInv(originCx + (v.x - start.x),
                                              originCy + (v.y - start.y), z);
        const floorId = _floorIdForLight(ctx, eid, z, frame, o.lightsByEid);
        _pushUndo(o.mapState, [eid, ...group.map(m => m.eid)]);
        // The draft entry keeps whatever look the light had (draft first, then
        // committed): moving a light must never throw away its sizing.
        // Size stays 0 = "the default marker" unless it was set; margin is
        // left unset so the scale-aware default keeps applying; a hand drop
        // is "manual" provenance whatever it was before.
        _draftAt(ctx, o, eid, x_mRaw, y_mRaw, floorId, "manual");
        for (const m of group) {
          const [mx, my] = frame.isoInv(m.cx + (v.x - start.x), m.cy + (v.y - start.y), m.z);
          _draftAt(ctx, o, m.eid, mx, my, _floorIdForLight(ctx, m.eid, m.z, frame, o.lightsByEid), "manual");
        }
        // A completed drag is map work in progress, not a "show me in the
        // list" request — it never jumps the table (see the pointerdown
        // comment above), even though the drag itself outlasted the
        // long-press timer.
        o.mapState._selLight = { eid, mapId: null };
        ctx.actions.renderRooms();
      };
      g.addEventListener("pointermove", mm);
      g.addEventListener("pointerup", up);
      g.addEventListener("pointercancel", up);
    });
  }
}

// Door/window circle tool: drag the circle's body to move it, drag its rim
// handle to resize it. Both live-preview with a plain SVG transform on the
// group — a screen-space translate for a move, a scale about the circle's
// own screen centre for a resize (the iso projection is affine per floor, so
// scaling the already-drawn ellipse by k on screen is exactly what scaling
// the world-space radius by k would have drawn) — the same technique the
// free-transform handles below use for a light's own size. mapState is only
// written on release, which is what the next render (the Save-opening bar,
// the live wall-gap preview) reads.
function _wireDoorCircle(ctx, isoDiv, svg, o, toVB, frame, mapState) {
  const g = isoDiv.querySelector('g[data-role="doorcircle"]');
  if (!g || !mapState._doorCircleM) return;
  const circle = mapState._doorCircleM;
  const cx = parseFloat(g.getAttribute("data-cx"));
  const cy = parseFloat(g.getAttribute("data-cy"));
  const z = parseFloat(g.getAttribute("data-z") || "0");
  if (!Number.isFinite(cx) || !Number.isFinite(cy)) return;

  g.style.touchAction = "none";
  g.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 && ev.pointerType === "mouse") return;
    ev.preventDefault(); ev.stopPropagation();
    const start = toVB(ev);
    try { g.setPointerCapture(ev.pointerId); } catch (_) {}
    mapState._editDragging = true;
    const mm = (e) => {
      const v = toVB(e);
      g.setAttribute("transform", `translate(${(v.x - start.x).toFixed(1)},${(v.y - start.y).toFixed(1)})`);
    };
    const up = (e) => {
      g.removeEventListener("pointermove", mm);
      g.removeEventListener("pointerup", up);
      g.removeEventListener("pointercancel", up);
      try { g.releasePointerCapture(ev.pointerId); } catch (_) {}
      mapState._editDragging = false;
      if (e.type !== "pointercancel") {
        const v = toVB(e);
        const [x_m, y_m] = frame.isoInv(cx + (v.x - start.x), cy + (v.y - start.y), z);
        mapState._doorCircleM = { ...circle, x_m, y_m };
      }
      ctx.actions.renderRooms();
    };
    g.addEventListener("pointermove", mm);
    g.addEventListener("pointerup", up);
    g.addEventListener("pointercancel", up);
  });

  const handle = g.querySelector('[data-role="doorcircle-resize"]');
  if (!handle) return;
  handle.style.touchAction = "none";
  handle.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 && ev.pointerType === "mouse") return;
    ev.preventDefault(); ev.stopPropagation();
    const hx0 = parseFloat(handle.getAttribute("cx"));
    const hy0 = parseFloat(handle.getAttribute("cy"));
    const startDist = Math.hypot(hx0 - cx, hy0 - cy) || 1;
    try { handle.setPointerCapture(ev.pointerId); } catch (_) {}
    mapState._editDragging = true;
    let k = 1;
    const mm = (e) => {
      const v = toVB(e);
      k = Math.max(0.05, Math.hypot(v.x - cx, v.y - cy) / startDist);
      g.setAttribute("transform",
        `translate(${cx.toFixed(1)},${cy.toFixed(1)}) scale(${k.toFixed(4)}) translate(${(-cx).toFixed(1)},${(-cy).toFixed(1)})`);
    };
    const up = (e) => {
      handle.removeEventListener("pointermove", mm);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      try { handle.releasePointerCapture(ev.pointerId); } catch (_) {}
      mapState._editDragging = false;
      if (e.type !== "pointercancel") {
        const r_m = Math.max(DOOR_CIRCLE_MIN_R, Math.min(DOOR_CIRCLE_MAX_R, circle.r_m * k));
        mapState._doorCircleM = { ...circle, r_m };
      }
      ctx.actions.renderRooms();
    };
    handle.addEventListener("pointermove", mm);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  });
}

// ── Free transform: resize and rotate a light on the map itself ────────────
// Typing centimetres into a box is a poor way to describe a light you can see.
// The handles work in SCREEN space, which is also the space markerSvg applies
// width/height/rotation in, so what is dragged is exactly what is stored:
// dragging a handle to N pixels from the centre sets that half-axis to N/scale
// metres. Written into the same draft the drag uses, so one Save commits both.
// ── Right-click: reach what is underneath ──────────────────────────────────
// A fixture drawn at its real size covers its neighbours — a 4 m valance sits
// on top of the downlights beside it, and left-click always hits the topmost
// thing, so the small ones became unreachable exactly once the map started
// telling the truth about size. Right-click lists everything under the
// pointer, SMALLEST FIRST, because the small one is the one you could not get
// to any other way.
// The hover HUD, pinned to the upper-left of the stage's visible area: what
// a click on the map would land on, and what's stacked underneath it
// (2026-09-12: "add a mouse over in the upper left so I can clearly
// see the device a click would have me work on... make it so the device
// underneath can also be selected somehow, and showing in the mouseover
// text"). A true hit-test, not a bounding-box guess like the right-click
// picker's — elementsFromPoint returns exactly what the browser would give
// the click, topmost first, so "Click" is never wrong about which marker
// wins. Returns stackAt for the Alt+click cycle in the marker handler.
// The HUD itself is shared (wireHoverHud, lights_map.js — the sidebar shows
// it too); this is the BUILDER's meaning of its parts: "Under" selects that
// marker for the inspector, and the hint names the builder-only Alt+click
// cycle and right-click picker.
function _wireHoverHud(ctx, isoDiv, svg, o) {
  return wireHoverHud(isoDiv, {
    lightsByEid: o.lightsByEid,
    isDragging: () => !!o.mapState._editDragging,
    onPickUnder: (eid) => {
      (o.mapState._selSet || new Set()).clear();
      o.mapState._selLight = { eid, mapId: null };
      ctx.actions.renderRooms();
    },
    underTitle: "Select this one instead — it's under the marker on top",
    stackHint: "Alt+click cycles through the stack · right-click lists everything here",
    roomLine: (room, n) => `${room} — selects its ${n} device${n === 1 ? "" : "s"}`,
    // Its height for Live Aboard, once it has one (Live Aboard on at Pro).
    heightOf: _heightsOn(ctx) ? (eid) => _hoverHeight(o.mapState, eid) : null,
  });
}

function _wireLightsPicker(ctx, isoDiv, svg, o, toVB) {
  const { el } = ctx.helpers;
  let release = null;
  const close = () => {
    const old = isoDiv.querySelector(".lpick");
    if (old) old.remove();
    if (release) { const r = release; release = null; r(); }
  };
  isoDiv.addEventListener("pointerdown", (ev) => { if (ev.button !== 2) close(); }, true);

  svg.addEventListener("contextmenu", (ev) => {
    ev.preventDefault();
    close();
    const v = toVB(ev);
    const hits = [];
    for (const g of svg.querySelectorAll("g.lhex[data-eid]")) {
      let bb;
      try { bb = g.getBBox(); } catch (_) { continue; }
      // A little slack so a 1-2 px marker is still catchable.
      const pad = 3;
      if (v.x < bb.x - pad || v.x > bb.x + bb.width + pad) continue;
      if (v.y < bb.y - pad || v.y > bb.y + bb.height + pad) continue;
      hits.push({ eid: g.getAttribute("data-eid"), area: bb.width * bb.height });
    }
    if (!hits.length) return;
    hits.sort((a, b) => a.area - b.area);

    const menu = el("div", { class: "lpick", style:
      "position:fixed;z-index:9999;background:#0a150e;border:1px solid #2d6a4f;"
      + "border-radius:10px;padding:5px;box-shadow:0 10px 30px rgba(0,0,0,0.7);"
      + "max-height:260px;overflow:auto;min-width:196px" });
    menu.appendChild(el("div", { style:
      "font-size:10px;color:#64748b;padding:3px 8px 6px;text-transform:uppercase;"
      + "letter-spacing:0.07em;border-bottom:1px solid #16281d;margin-bottom:3px" },
      hits.length + " here · smallest first"));
    for (const h of hits) {
      const l = o.lightsByEid[h.eid];
      const name = l ? (l.friendly_name || h.eid) : h.eid;
      const code = l && l.code ? l.code + "  " : "";
      const row = el("button", { class: "btn tiny", style:
        "display:block;width:100%;text-align:left;margin:1px 0;font-size:11px",
        onclick: () => {
          close();
          o.mapState._selLight = { eid: h.eid, mapId: null };
          ctx.actions.renderRooms();
        },
      }, code + String(name).slice(0, 34));
      menu.appendChild(row);
    }
    menu.style.left = Math.min(ev.clientX, window.innerWidth - 220) + "px";
    menu.style.top = Math.min(ev.clientY, window.innerHeight - 280) + "px";
    isoDiv.appendChild(menu);
    // Escape closes it as a press elsewhere does; the focus goes back (dialog_keys.js).
    if (KEYS) release = KEYS.holdKeys(menu, { close });
  });
}

// Draws and wires the rotate-handle + resize-box overlay for whichever
// fixture is selected in the Lights builder's Transform mode — a dashed
// box at the fixture's own drawn size plus a line-and-knob above it for
// rotation, both anchored on the fixture's true centre (see the cx/cy
// fallback chain just below for why that's less obvious than it sounds).
export function _wireTransformHandles(ctx, svg, g, eid, frame, o, toVB) {
  const NS = "http://www.w3.org/2000/svg";
  // data-cx/data-cy — the fixture's exact drawn centre, set on the marker
  // group itself and never scaled, rotated, or removed by any display
  // option — is the reliable anchor, the SAME attribute the plain-drag
  // path (above, in the caller) already anchors on. The code label used to
  // be tried first here, on the theory that it's centred and unscaled too
  // — true, but it stops existing at all once "Hide device codes" is on
  // (2026-09-08), which silently broke every Transform handle's
  // position the moment that toggle shipped. Kept as a fallback, in case a
  // future marker kind is ever missing data-cx/cy; the group's bounding
  // box is the last resort — it grows with the scaled outline and the
  // label's own box, so handles drifted off-centre exactly when the
  // fixture was largest.
  let cx = Number(g.getAttribute("data-cx"));
  let cy = Number(g.getAttribute("data-cy"));
  if (!Number.isFinite(cx) || !Number.isFinite(cy)) {
    const lblEl = g.querySelector("text");
    if (lblEl) { cx = Number(lblEl.getAttribute("x")); cy = Number(lblEl.getAttribute("y")); }
  }
  if (!Number.isFinite(cx) || !Number.isFinite(cy)) {
    try { const bb = g.getBBox(); cx = bb.x + bb.width / 2; cy = bb.y + bb.height / 2; }
    catch (_) { return; }
  }

  const cur = () => (o.mapState._lightsDraftM || {})[eid]
    || ((ctx.state.model || {}).light_positions_m || {})[eid] || {};
  const entry = cur();
  // What the fixture measures now, in drawn pixels — a metre is frame.scale px.
  const halfW = Math.max(14, ((Number(entry.width_cm) || 0) / 100) * frame.scale / 2);
  const halfH = Math.max(14, ((Number(entry.height_cm) || 0) / 100) * frame.scale / 2);
  const ROT_UP = halfH + 34;

  const layer = document.createElementNS(NS, "g");
  layer.setAttribute("class", "lxform");
  // A soft glow lifts the handles off whatever they sit on, so they read as
  // controls rather than as more of the drawing.
  const defs = document.createElementNS(NS, "defs");
  defs.innerHTML = '<filter id="lxfglow" x="-60%" y="-60%" width="220%" height="220%">'
    + '<feDropShadow dx="0" dy="0" stdDeviation="2.4" flood-color="#e879f9" flood-opacity="0.55"/>'
    + '</filter>';
  layer.appendChild(defs);
  layer.setAttribute("pointer-events", "all");
  svg.appendChild(layer);

  const line = document.createElementNS(NS, "line");
  line.setAttribute("x1", cx); line.setAttribute("y1", cy);
  line.setAttribute("x2", cx); line.setAttribute("y2", cy - ROT_UP);
  line.setAttribute("stroke", "#e879f9"); line.setAttribute("stroke-width", "1.5");
  line.setAttribute("stroke-dasharray", "4,3"); line.setAttribute("opacity", "0.8");
  layer.appendChild(line);

  const box = document.createElementNS(NS, "rect");
  box.setAttribute("x", cx - halfW); box.setAttribute("y", cy - halfH);
  box.setAttribute("width", halfW * 2); box.setAttribute("height", halfH * 2);
  box.setAttribute("fill", "none"); box.setAttribute("stroke", "#e879f9");
  box.setAttribute("stroke-width", "1.1"); box.setAttribute("stroke-dasharray", "6,5");
  box.setAttribute("opacity", "0.55"); box.setAttribute("pointer-events", "none");
  layer.appendChild(box);

  // A bright, always-visible stand-in for the fixture itself (the owner,
  // 2026-09-11: transform tool has "no visual on the object when it is
  // being transformed... should show the object moving/transforming as it
  // is being done"). The dashed box above already rotates/resizes live,
  // but the fixture's OWN glyph (`inner`, below) can be entirely invisible
  // right now for reasons this tool has nothing to do with — Automorph
  // replaces a lit fixture's glyph with a room-fitted aura elsewhere on the
  // map, and a perimeter-shaped fixture's body is its own trace — so
  // rotating/resizing `inner` was frequently animating something nobody
  // could see. This is the tool's OWN copy of the fixture's silhouette,
  // always painted, so the object itself visibly turns and stretches under
  // your hand regardless of what the underlying marker is doing.
  const glyphL = o.lightsByEid[eid];
  const standIn = document.createElementNS(NS, "g");
  standIn.setAttribute("pointer-events", "none");
  standIn.innerHTML = shapeSvg(glyphL ? glyphL.shape : "circle", 0, 0, markerRadiusPx(frame.scale),
    'fill="#f0abfc" fill-opacity="0.55" stroke="#e879f9" stroke-width="1.5"');
  // Start at the fixture's CURRENT rotation/size, not identity — otherwise
  // the stand-in snaps from plain-and-unrotated to correct on the first
  // pointermove instead of matching what's already there.
  {
    const { sx: sx0, sy: sy0 } = markerScale(Number(entry.width_cm) || 0, Number(entry.height_cm) || 0,
                                              frame.scale, markerRadiusPx(frame.scale));
    standIn.setAttribute("transform",
      `translate(${cx.toFixed(1)},${cy.toFixed(1)}) rotate(${Number(entry.rotation) || 0}) `
      + `scale(${sx0.toFixed(3)},${sy0.toFixed(3)})`);
  }
  layer.appendChild(standIn);

  // kind: "w" widens, "h" lengthens, "wh" does both, "rot" turns.
  const mkHandle = (hx, hy, kind, cursor, title) => {
    const h = kind === "rot"
      ? document.createElementNS(NS, "circle")
      : document.createElementNS(NS, "rect");
    if (kind === "rot") {
      h.setAttribute("cx", hx); h.setAttribute("cy", hy); h.setAttribute("r", 8);
    } else {
      h.setAttribute("x", hx - 6.5); h.setAttribute("y", hy - 6.5);
      h.setAttribute("width", 13); h.setAttribute("height", 13); h.setAttribute("rx", 4);
    }
    h.setAttribute("fill", "#f0abfc");
    h.setAttribute("stroke", "#0a0512");
    h.setAttribute("stroke-width", "1.6");
    h.setAttribute("filter", "url(#lxfglow)");
    h.style.cursor = cursor;
    h.style.touchAction = "none";
    const t = document.createElementNS(NS, "title");
    t.textContent = title;
    h.appendChild(t);

    h.addEventListener("pointerdown", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      try { h.setPointerCapture(ev.pointerId); } catch (_) {}
      o.mapState._editDragging = true;
      const inner = g.querySelector("g[transform]") || g;
      const base = cur();
      let next = {
        rotation: Number(base.rotation) || 0,
        width_cm: Number(base.width_cm) || 0,
        height_cm: Number(base.height_cm) || 0,
      };

      const mm = (e) => {
        const v = toVB(e);
        if (kind === "rot") {
          const deg = Math.atan2(v.y - cy, v.x - cx) * 180 / Math.PI + 90;
          next.rotation = Math.max(-180, Math.min(180, Math.round(deg)));
        } else {
          if (kind.includes("w")) next.width_cm = cmFromHandlePx(v.x - cx, frame.scale);
          if (kind.includes("h")) next.height_cm = cmFromHandlePx(v.y - cy, frame.scale);
        }
        // Live preview on the marker itself — the map is the feedback, so the
        // shape follows the handle rather than waiting for the pointer up.
        // The renderer's own function, so the preview cannot disagree with
        // what lands on pointer-up.
        const { sx, sy } = markerScale(next.width_cm, next.height_cm,
                                       frame.scale, markerRadiusPx(frame.scale));
        const liveTransform = `translate(${cx.toFixed(1)},${cy.toFixed(1)}) rotate(${next.rotation}) `
          + `scale(${sx.toFixed(3)},${sy.toFixed(3)})`;
        inner.setAttribute("transform", liveTransform);
        // The tool's own always-visible stand-in (see where `standIn` is
        // built, above) turns and stretches in lockstep with `inner` — same
        // transform, so it never disagrees with what actually lands.
        standIn.setAttribute("transform", liveTransform);
        // Also update the dashed box itself (2026-09-11: "I can not
        // see the object rotating on my screen... I have no idea where the
        // rotation lands"). `inner` is that fixture's OWN glyph, and it can
        // be entirely invisible right now for reasons that have nothing to
        // do with this tool — Automorph replaces a lit fixture's glyph with
        // a room-fitted aura elsewhere on the map, and a perimeter-shaped
        // fixture's "body" is its own trace, not a point icon — so rotating
        // `inner` was frequently rotating nothing anyone could see. The box
        // is always drawn, always visible, and never suppressed, so it is
        // the one part of this tool that can promise feedback regardless of
        // the fixture underneath it.
        const boxHalfW = Math.max(14, ((Number(next.width_cm) || 0) / 100) * frame.scale / 2);
        const boxHalfH = Math.max(14, ((Number(next.height_cm) || 0) / 100) * frame.scale / 2);
        box.setAttribute("x", cx - boxHalfW); box.setAttribute("y", cy - boxHalfH);
        box.setAttribute("width", boxHalfW * 2); box.setAttribute("height", boxHalfH * 2);
        box.setAttribute("transform", `rotate(${next.rotation} ${cx} ${cy})`);
      };
      const up = (e) => {
        h.removeEventListener("pointermove", mm);
        h.removeEventListener("pointerup", up);
        h.removeEventListener("pointercancel", up);
        try { h.releasePointerCapture(ev.pointerId); } catch (_) {}
        o.mapState._editDragging = false;
        // The only one of this tab's five drag handlers that committed
        // unconditionally, with no way to even tell a real release from an
        // interrupted one — 2026-09-16 finding. A pointercancel (the OS
        // yanking the touch away mid-resize — a notification, switching
        // apps) must discard the in-progress transform, same as every
        // sibling drag handler already does, not silently keep whatever
        // partial rotate/resize the last pointermove happened to compute.
        if (e && e.type === "pointercancel") { ctx.actions.renderRooms(); return; }
        _pushUndo(o.mapState, [eid]);
        const draft = o.mapState._lightsDraftM || (o.mapState._lightsDraftM = {});
        const prev = draft[eid] || { ...(((ctx.state.model || {}).light_positions_m || {})[eid] || {}) };
        // Sizing a light that has never been placed PLACES it, at the spot it
        // is already drawn — the middle of its room, where it has been sitting
        // in the auto-cluster. fabric_light_position_set requires x_m/y_m, so
        // without this a resize built a draft that could only fail on save;
        // refusing the handles instead just moved the dead end earlier. The
        // light is visibly somewhere, so that is where it goes.
        if (prev.x_m == null || prev.y_m == null) {
          const z = parseFloat(g.getAttribute("data-z") || "0");
          const [px_m, py_m] = frame.isoInv(cx, cy, z);
          prev.x_m = Math.round(px_m * 1000) / 1000;
          prev.y_m = Math.round(py_m * 1000) / 1000;
          prev.floor_id = prev.floor_id
            || _floorIdForLight(ctx, eid, z, frame, o.lightsByEid);
          if (!prev.color) prev.color = "#fbbf24";
        }
        draft[eid] = { ...prev, ...next };
        ctx.actions.renderRooms();
      };
      h.addEventListener("pointermove", mm);
      h.addEventListener("pointerup", up);
      h.addEventListener("pointercancel", up);
    });
    layer.appendChild(h);
  };

  mkHandle(cx, cy - ROT_UP, "rot", "grab", "Rotate");
  mkHandle(cx + halfW, cy, "w", "ew-resize", "Width");
  mkHandle(cx, cy + halfH, "h", "ns-resize", "Length");
  mkHandle(cx + halfW, cy + halfH, "wh", "nwse-resize", "Width + length");
}

// ── Lights Builder guided tour ────────────────────────────────────────────
// The Lights builder is one dense page — placement, shapes, WLED, Showcase,
// undo/redo — unlike Mapping's scattered tabs, so this isn't a wizard that
// takes over the screen. It's a small floating card that points at the REAL
// controls in sequence, in place, on the page the household will actually
// use — the "hands-on" pattern research on setup wizards favours over a
// separate flow to walk away from and never see the real thing in.
//
// ctx.state._lightsTour = { step } while open; falsy means closed. Auto-
// opens once per browser (localStorage padspan_ha_lights_tour_seen), the
// same mechanism the sidebar's own one-time coach mark already uses for a
// different surface (padspan_ha_lights_coach_seen, lights_panel.js).
function _lightsTourSteps(paid, place = paid){
  // Which key it names: Bright Pro is no longer sold (the owner, 2026-12-05), so Pro alone.
  const key = "a PadSpan Pro key";
  // Placement on the free rung (_canPlace) with the looks still paid: what a key adds is the looks alone.
  const looksKey = "PadSpan Pro";
  const placeFree = place && !paid;
  const steps = [
    { title: "Welcome to the Atlas builder",
      body: placeFree
        ? t("Every light starts out clustered at the centre of its room. Here you put each one where it really hangs. Its shape, size, colour and effects need {key}.", { key: looksKey })
        : "Every light starts out clustered at the centre of its room. This is where you tell PadSpan exactly where each one really hangs, and its shape, size, colour and effects too. That editing needs " + key + ".",
      find: null },
    place
      ? { title: "Place a light",
          body: "Drag any light on the map to its real spot. Or click + Place next to its row in the list below the map, then tap the map where it is.",
          find: (wrap) => wrap.querySelector(".lv-stage") }
      : { title: "Your lights on the map",
          body: "Without a key, each light stays at the centre of its room and you can still switch it from the map. Dragging it to its real spot (or + Place in the list) needs " + key + ".",
          find: (wrap) => wrap.querySelector(".lv-stage") },
    ...(paid ? [{ title: "Give it a shape",
      body: "Click a light in the list below the map (or hold one still on the map itself) to select it. A panel opens underneath with Shape, size and rotation. Pick the glyph that matches the real fixture, or leave it on Auto for PadSpan's own guess.",
      find: (wrap) => _lightsTourFindTable(wrap) }] : []),
    { title: "Fans, motion, temperature — and WLED",
      body: "The chips above the map pick one kind of device at a time and dim the rest: All, Lights, Strips, Fans, Motion, Temps, Humidity, Air, Locks, Doors/Windows, Emergency and Wi-Fi (access points, with UniFi Utopia). Only the kinds your house has appear, each with its count. "
        + (paid ? "A strip with effects (WLED or similar) gets its own colour and effect controls: hold it, on the map or in the sidebar, to open them."
          : "A strip with effects (WLED or similar) gets its own colour and effect controls with a key."),
      find: (wrap) => wrap.querySelector(".lv-layerbar") },
  ];
  if (paid) {
    steps.push({ title: "See how it'll really look",
      body: "Turn on Showcase to see the room the way it'll really look — real fixture colours, light pools on the floor, shadows. It's a picture, not a mode: everything stays exactly where you put it and stays fully editable.",
      find: (wrap) => _lightsTourFindButton(wrap, "Showcase") });
  } else if (placeFree) {
    steps.push({ title: "What a key adds",
      body: t("Placing each light where it really hangs is free. Fixture shapes with their sizes and angles, WLED's Advanced controls and Fit room need {key} or the Advanced smart lighting add-on, and Showcase {key} or the Looks pack add-on. A key goes in Settings → Features → PadSpan licence once you have one.", { key: looksKey }),
      find: null });
  } else {
    steps.push({ title: "What a key adds",
      body: "Without a key, each light stays at the centre of its room, and you can still switch it from the map. Placing it where it really hangs needs PadSpan Pro. Fixture shapes with their sizes and angles, WLED's Advanced controls and Fit room need it or the Advanced smart lighting add-on, and Showcase it or the Looks pack add-on. " + _LIC_PATH + " is where a key goes once you have one.",
      find: null });
  }
  steps.push({ title: "You're set",
    body: "Undo (Ctrl+Z) and Redo (Ctrl+Y) cover every edit before you save. Click Save placements when you're happy — the separate Atlas entry in your sidebar is what your household uses day to day, and it shows exactly what you just built here.",
    find: null });
  return steps;
}

// Both finders match by rendered TEXT/tag, not a class name or data
// attribute — buildLightsMapCard/buildLightsTable (lights_map.js) own that
// markup and don't expose stable hooks for it, and adding one just for a
// tour would be new surface to keep in sync. A missed highlight (target
// null) is harmless — the step still shows its text, just without a
// "Show me" button — so a fuzzy-but-safe match beats a brittle exact one.
function _lightsTourFindButton(wrap, text){
  return Array.from(wrap.querySelectorAll("button")).find(b => b.textContent.includes(text)) || null;
}
function _lightsTourFindTable(wrap){
  return wrap.querySelector("table") || Array.from(wrap.querySelectorAll("div")).find(d => /light index|unplaced/i.test(d.textContent || "")) || null;
}

// Imperative, not part of the declarative render tree — a highlight is a
// transient pulse, not app state, the same reasoning the drag-brightness
// readout in lights_map.js already applies to floating UI.
function _lightsTourPulse(target){
  if (!target) return;
  try {
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    const prevOutline = target.style.outline, prevShadow = target.style.boxShadow, prevRadius = target.style.borderRadius;
    target.style.transition = "outline-color .3s, box-shadow .3s";
    target.style.outline = "3px solid #5eead4";
    target.style.outlineOffset = "3px";
    target.style.boxShadow = "0 0 0 6px rgba(94,234,212,.18)";
    if (!prevRadius) target.style.borderRadius = "6px";
    setTimeout(() => {
      target.style.outline = prevOutline;
      target.style.boxShadow = prevShadow;
      target.style.borderRadius = prevRadius;
    }, 2200);
  } catch(e) { /* best-effort — a missed highlight is not worth surfacing */ }
}

// The floating "Guide N of M" card that walks a first-time visitor through
// the Lights builder — a fixed-position overlay (not part of the normal
// document flow) so it stays put while the tab underneath re-renders on
// every step change. `s.find` lets a step locate and pulse-highlight a real
// on-screen control (_lightsTourPulse) instead of just describing it in
// words. Dismissal is remembered in localStorage, per-browser, so the tour
// doesn't reappear on every visit once seen — see ctx.state._lightsTour's
// own null check above for how a null tour object means "not running".
function _lightsTourCard(ctx, wrap, paid, place = paid){
  const { el } = ctx.helpers;
  const tour = ctx.state._lightsTour;
  if (!tour) return null;
  const steps = _lightsTourSteps(paid, place);
  if (tour.step < 1) tour.step = 1;
  if (tour.step > steps.length) tour.step = steps.length;
  const s = steps[tour.step - 1];

  // Where the focus was when it opened: it goes back there (or to what
  // replaced it) when the guide closes (dialog_keys.js).
  if (KEYS && !tour.from) tour.from = KEYS.remember(KEYS.deepActive()) || {};
  const close = () => {
    const from = tour.from;
    ctx.state._lightsTour = null;
    try { localStorage.setItem("padspan_ha_lights_tour_seen", "1"); } catch(e) {}
    ctx.actions.renderRooms();
    if (KEYS) setTimeout(() => { if (!KEYS.deepActive()) KEYS.refocus(from); }, 0);
  };
  const dismiss = () => {
    if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("lights_tour_dismissed_early");
    close();
  };

  // On a phone it sits above the bottom bar (styles.css .ps-tour-card): over it, it took every tap meant for Mapping,
  // Calibration and More (2026-12-18, 390 px wide).
  const card = el("div", { class: "ps-tour-card", style:
    "position:fixed;right:18px;bottom:18px;width:320px;max-width:calc(100vw - 36px);z-index:400;"
    + "background:#0a1a12;border:1px solid #2d6a4f;border-radius:12px;padding:14px 16px;"
    + "box-shadow:0 8px 28px rgba(0,0,0,.5)" });

  const head = el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-bottom:6px" }, [
    el("span", { style: "font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:#5eead4;font-weight:700" },
      `Guide · ${tour.step} of ${steps.length}`),
    (() => { const x = el("button", { class: "btn inline", style: "font-size:11px;padding:1px 8px" }, "✕");
      x.addEventListener("click", dismiss);
      return x; })(),
  ]);
  card.appendChild(head);
  card.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, s.title));
  card.appendChild(el("div", { class: "muted", style: "font-size:13px;line-height:1.55;margin-bottom:10px" }, s.body));

  const target = s.find ? s.find(wrap) : null;
  if (target) {
    const showBtn = el("button", { class: "btn inline", style: "font-size:11px" }, "Show me →");
    showBtn.addEventListener("click", () => _lightsTourPulse(target));
    card.appendChild(el("div", { style: "margin-bottom:10px" }, [showBtn]));
  }

  const nav = el("div", { style: "display:flex;justify-content:space-between;gap:8px" });
  const left = el("div", {});
  if (tour.step > 1) {
    const b = el("button", { class: "btn inline", style: "font-size:11px" }, "← Back");
    b.addEventListener("click", () => { tour.step -= 1; ctx.actions.renderRooms(); });
    left.appendChild(b);
  }
  nav.appendChild(left);
  const right = el("div", { style: "display:flex;gap:8px" });
  if (tour.step < steps.length) {
    const nx = el("button", { class: "btn primary", style: "font-size:11px" }, "Next →");
    nx.addEventListener("click", () => { tour.step += 1; ctx.actions.renderRooms(); });
    right.appendChild(nx);
  } else {
    const done = el("button", { class: "btn primary", style: "font-size:11px" }, "Done");
    done.addEventListener("click", () => {
      if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("lights_tour_completed");
      close();
    });
    right.appendChild(done);
  }
  nav.appendChild(right);
  card.appendChild(nav);

  // Escape does what ✕ does once the card is on the page. It takes the focus
  // when it opens, and after that only when nothing has it (Next/Back drew it
  // again), so work on the builder beside it keeps the keyboard.
  if (KEYS) setTimeout(() => {
    if (!card.isConnected || ctx.state._lightsTour !== tour) return;
    const first = !tour.held;
    tour.held = true;
    KEYS.holdKeys(card, { close: dismiss, take: first || !KEYS.deepActive(), opener: null });
  }, 0);

  return card;
}

// ── Atlas builder tab, id "lights" (large — the whole builder lives in this function) ───
// The paid build tools layered on top of the free lights map every sidebar
// panel already shows (buildLightsMapCard/buildLightsTable from
// lights_map.js — the SAME functions, so the map here and the sidebar's map
// can never visually disagree). Below `bright` tier this renders that free
// view alone with the build tools withheld (paid=false short-circuits the
// draft state below to empty so nothing paid-only can leak through even if
// a key lapses mid-session). Owns: the drag/select/inspector loop over a
// DRAFT position map (mapState._lightsDraftM — nothing here writes the real
// light_positions_m until Save), the undo/redo stack over that draft (see
// the "Undo / redo over the DRAFT" section below), Transform mode's
// rotate/resize handles, the door/window/lock circle tool, Automorph's
// style/slider controls, and the onboarding tour. `active` (the currently
// selected map) is read for its floor/scale context; the fixture data
// itself is entity-registry-wide, not per-map.
function _lightsTab(ctx, maps, active) {
  const { el } = ctx.helpers;
  // Mapping → Furnish (P2) is this tab's card with its 3D house in the Furnish tool.
  const furnish = ctx.state.mapsTab === "furnish";
  const mapState = ctx.state.maps;
  const wrap = el("div", {});
  if (!mapState._lightsDraftM) mapState._lightsDraftM = {};
  // A feature tip, where the Atlas is adjusted (views/tips.js adjustLine): one a day at most; not in Furnish.
  if (TIPS && !furnish) {
    try { const tipLine = TIPS.adjustLine(TIPS.hostFromCtx(ctx), "atlas_builder"); if (tipLine) wrap.appendChild(tipLine); }
    catch (e) { /* a tip is never the error */ }
  }

  // Identical map = identical inputs: the same hidden-maps filter the
  // sidebar applies (init from the same persisted setting if the 3D Stack
  // tab hasn't already done so this session).
  if (!mapState._hiddenMapIds) {
    const savedIds = ctx.state.settings?.hidden_map_ids;
    if (Array.isArray(savedIds)) {
      mapState._hiddenMapIds = new Set(savedIds);
    } else {
      try {
        const stored = JSON.parse(localStorage.getItem("padspan_hiddenMapIds") || "[]");
        mapState._hiddenMapIds = new Set(Array.isArray(stored) ? stored : []);
      } catch(e) { mapState._hiddenMapIds = new Set(); }
    }
  }

  // Shared registry pipeline — the same implementation and staleness rule as
  // the sidebar, so the two views can never disagree on room assignment.
  // Guarded on the model so area NAMES exist before the areaMap is cached.
  if (!ctx.state._lightsRegStore) ctx.state._lightsRegStore = {};
  const areas = ctx.state.model?.areas || [];
  const floors = ctx.state.model?.floors || [];
  const reg = ctx.state._modelLoaded
    ? ensureLightsRegistry(ctx.state._lightsRegStore, ctx.hass, areas, () => ctx.actions.renderRooms())
    : { areaMap: {}, platformMap: {}, loading: true };
  // Which WLED lights PadSpan runs (exact look): the toggles route them.
  ensureExactDevices(ctx.hass, () => ctx.actions.renderRooms());
  const shapeOverrides = (ctx.state.settings?.light_shapes && typeof ctx.state.settings.light_shapes === "object")
    ? ctx.state.settings.light_shapes : {};
  const tier = ctx.state.settings?.tier;
  // Below `bright` this tab is the free lighting map: the shared card draws
  // the free view by itself (lights_map.js), and the build tools — transform,
  // drag, the inspector, unsaved-work bar — are not offered. A hex toggles
  // the light, as it does in the sidebar. Nothing stored is touched: enter a
  // key and every placement is back.
  const paid = _isPro(ctx);
  // Placement's own rung (_canPlace): with it and without the lighting tier,
  // the drag, select, place and save are offered and the looks are not.
  const place = _canPlace(ctx);
  // The light design tools without placement (the Advanced smart lighting add-on): a light chosen in the list opens
  // the inspector with its Shape; its size, angle and spot are its placement's.
  const design = paid || _addonAllowed(ctx.state.settings, "lighting");
  // A placed light's size and angle (Transform, and Width, Length, Rotate and Margin in the inspector) come with its
  // shape (the owner, 2026-11-26: "Yes, with the shapes"): the lighting tier's, or Advanced smart lighting's.
  const sizeOk = place && design;
  if (!place) { mapState._lightsDraftM = {}; mapState._lightsTransform = false; if (!design) mapState._selLight = null; }
  else if (!sizeOk) mapState._lightsTransform = false;
  // Alarm & security: the door card and linking openers and locks (_alarmOk).
  const alarm = _alarmOk(ctx);
  // The type override is PRO specifically — not the bright-or-pro gate
  // _isPro answers. (_isPro's name predates the tier ladder; it means paid.)
  const proTier = String(tier || "").toLowerCase() === "pro";
  // ... and Advanced smart lighting's, one of the light design tools (the owner, 2026-11-25).
  const typeOk = proTier || _addonAllowed(ctx.state.settings, "lighting");
  const typeOverrides = (ctx.state.settings?.light_type_overrides && typeof ctx.state.settings.light_type_overrides === "object")
    ? ctx.state.settings.light_type_overrides : {};
  const linkedNow = new Set((ctx.state.model?.rf_barriers_m || []).map(b => b.linked_entity_id).filter(Boolean));
  const placedNow = { ...((ctx.state.model || {}).light_positions_m || {}), ...(mapState._lightsDraftM || {}) };
  const gathered = gatherLights(ctx.hass?.states || {}, reg.areaMap, shapeOverrides, { tier, addons: ctx.state.settings?.addons_licensed }, reg.platformMap, typeOverrides, reg.pairMap, reg.manufacturerMap,
    undefined, false, ctx.state._motionReconnects, linkedNow, ctx.state._sensorReports);
  // The same Zigbee device twice: its duplicate copy is left out unless it is placed or linked (lights_map.js).
  const { lights, twins: zigbeeTwins } = withoutZigbeeDuplicates(gathered, ctx.state.settings, (eid) => !!placedNow[eid] || linkedNow.has(eid));

  // Preview-as-panel: the exact sidebar interaction model, in place, on the
  // same camera — so "what will the household see" is one toggle away
  // without leaving the builder. A VIEW mode of this tab, never persisted.
  const preview = place && !!mapState._lightsPreview;
  // 2026-09-21: "add in a close option for the atlas help at the
  // top, takes up crazy amounts of space" — the sidebar already has this
  // (its coach mark, padspan_ha_lights_coach_seen), the builder's own
  // header hint never got one. Same one-time-per-browser dismissal; "Guide
  // me" still opens the full tour on demand, so closing this loses nothing.
  let hintClosed = true;
  try { hintClosed = localStorage.getItem("padspan_ha_lights_hint_closed") === "1"; } catch(e) {}
  const head = el("div", { class: "card lv-mapcard", style: "margin-bottom:12px" }, [
    el("div", { class: "card-head", style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap" }, [
      el("div", { class: "lv-hero-title", style: "font-size:16px" }, "Atlas builder"),   // the tab's own name (D7)
      // The mode, unmistakably: this tab EDITS the map the sidebar shows. A
      // map that both operates and moves devices is a mode error waiting to
      // happen, so the badge (and the drafting grid on the stage) say which
      // one you are in at every moment.
      ...(place ? [el("span", { class: "lv-editing", style: preview ? "color:#8ee5b4;border-color:rgba(82,183,136,.55);background:rgba(82,183,136,.1)" : "" },
        preview ? "Preview · as the sidebar" : "Editing")] : []),
      ...(hintClosed ? [] : [
        el("span", { class: "lv-hint" }, place
          ? (preview
            ? "Exactly what the Atlas sidebar does with this map: tap switches, code or hold opens controls, room names open the room."
            : "Builds the Atlas sidebar's map — what you arrange here is exactly what the sidebar shows. Tap a hex to switch it, same as everywhere else; hold it still to select it for editing, and drag it to where it really is. Shift-click or click a room name to select several. Can't find one on the map? Pick it in the list below — a ring flashes its spot, and the pink marker in the corner drags it into place.")
          : "Every light in the house, one marker each, in its room. Click a marker to switch it."),
        (() => {
          const x = el("button", { class: "btn inline", title: "Close this — \"Guide me\" opens the full tour any time", style: "font-size:11px;padding:2px 7px" }, "✕");
          x.addEventListener("click", () => {
            try { localStorage.setItem("padspan_ha_lights_hint_closed", "1"); } catch(e) {}
            ctx.actions.renderRooms();
          });
          return x;
        })(),
      ]),
      (() => {
        const b = el("button", { class: "btn inline", style: "font-size:11px;margin-left:auto" }, "🎓 Guide me");
        b.addEventListener("click", () => {
          ctx.state._lightsTour = { step: 1 };
          if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("lights_tour_opened");
          ctx.actions.renderRooms();
        });
        return b;
      })(),
      // Pro: the Live Aboard setup wizard (views/aboard_wizard.js); while one
      // of its steps sent you here, the way back to it.
      _tierAtLeast(ctx.state.settings?.tier, "pro") ? (() => {
        const away = ctx.state._laWizard && ctx.state._laWizard.away;
        if (away) {
          const back = el("button", { class: "btn inline", style: "font-size:11px;background:#1b4332;border-color:#52b788;color:#d8f3dc;font-weight:700",
            title: "Back to the step you came from; it checks again what's done" }, "← Back to the setup wizard");
          back.addEventListener("click", () => {
            import(`./aboard_wizard.js${new URL(import.meta.url).search}`)
              .then(m => m.openLiveAboardWizard(ctx, away))
              .catch(e => ctx.toast("Could not open the wizard: " + ctx.helpers.errorText(e), true));
          });
          return back;
        }
        const b = el("button", { class: "btn inline", style: "font-size:11px",
          title: "Build the 3D house step by step: floors, heights, doors and windows, strips, furniture and the extras" }, "🏠 Set up Live Aboard");
        b.addEventListener("click", () => {
          import(`./aboard_wizard.js${new URL(import.meta.url).search}`)
            .then(m => m.openLiveAboardWizard(ctx))
            .catch(e => ctx.toast("Could not open the wizard: " + ctx.helpers.errorText(e), true));
        });
        return b;
      })() : null,
    ].filter(Boolean)),
  ]);
  wrap.appendChild(head);
  // First visit to the builder, ever: open the tour once on its own. Same
  // mechanism as the sidebar's coach mark (padspan_ha_lights_coach_seen),
  // a different key because it's a different surface.
  if (!ctx.state._lightsTour && !ctx.state._lightsTourAutoChecked) {
    ctx.state._lightsTourAutoChecked = true;
    let seen = true;
    try { seen = localStorage.getItem("padspan_ha_lights_tour_seen") === "1"; } catch(e) {}
    if (!seen) {
      ctx.state._lightsTour = { step: 1 };
      // Seen once it has opened by itself, not only once it is closed: left open and walked away from, it came back on
      // every visit. "Guide me" opens it again.
      try { localStorage.setItem("padspan_ha_lights_tour_seen", "1"); } catch(e) {}
      if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("lights_tour_opened");
    }
  }
  if (!paid) {
    // The Looks pack and Advanced smart lighting named below (the usage report's add-on funnel, once per page load).
    const _tel = (n) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(n); };
    const _lit = _addonAllowed(ctx.state.settings, "lighting");
    if (!_lit) _addonOfferSeen(_tel, "light_design", "lighting");
    if (!_lit && !_addonAllowed(ctx.state.settings, "looks")) _addonOfferSeen(_tel, "showcase", "looks");
  }
  if (place && !paid) {
    // Placement is everyone's here; what a key still adds is the looks and the other build tools. The light design
    // tools are Advanced smart lighting's too, Showcase the Looks pack's (lights_map.js lightsHostForTier).
    const _lit = _addonAllowed(ctx.state.settings, "lighting");
    wrap.appendChild(el("div", { class: "card lv-tablecard", style: "padding:10px 12px;border:1px solid rgba(251,191,36,.45);box-shadow:0 0 18px rgba(251,191,36,.07);font-size:12px;margin-bottom:12px" }, [
      el("span", { class: "muted" },
        t("Placing each light where it really hangs is free.") + " "
        + (_lit ? "" : t("Fixture shapes with their size and angle, WLED's Advanced controls, Automorph, Fit room, Light spread, Scene and Ripple need PadSpan Pro or the Advanced smart lighting add-on ({price}).",
          { price: _addonPrice("lighting") }) + " ")
        + (_lit || _addonAllowed(ctx.state.settings, "looks") ? ""
          : t("Showcase needs PadSpan Pro or the Looks pack add-on ({price}).", { price: _addonPrice("looks") }) + " ")
        + t("A key goes in Settings → Features → PadSpan licence once you have one.") + " "),
      el("a", { href: _licBuyUrl(ctx.state.settings), target: "_blank", rel: "noopener", style: "color:#fbbf24;font-weight:700" },
        "Get PadSpan Pro — " + _licAbout(_licPrice())),
      trialOfferFromCtx(ctx, "maps", { buy: false }),
    ]));
  }
  if (!place) {
    wrap.appendChild(el("div", { class: "card lv-tablecard", style: "padding:10px 12px;border:1px solid rgba(251,191,36,.45);box-shadow:0 0 18px rgba(251,191,36,.07);font-size:12px;margin-bottom:12px" }, [
      el("span", { style: "font-weight:700;color:#fbbf24" }, "Free lighting map. "),
      el("span", { class: "muted" },
        "Placing each light where it really is, with its size and angle, needs PadSpan Pro. "
        // The light design tools are Advanced smart lighting's too, Showcase the Looks pack's (lights_map.js lightsHostForTier).
        + (_addonAllowed(ctx.state.settings, "lighting") ? ""
          : "Fixture shapes, WLED's Advanced controls, Automorph, Fit room, Light spread, Scene and Ripple need PadSpan Pro or the Advanced smart lighting add-on ("
            + _addonPrice("lighting") + "). ")
        + (_addonAllowed(ctx.state.settings, "looks") || _addonAllowed(ctx.state.settings, "lighting") ? ""
          : "Showcase needs PadSpan Pro or the Looks pack add-on (" + _addonPrice("looks") + "). ")
        + "Already have a key? Enter it in " + _LIC_PATH + ". "),
      el("a", { href: _licBuyUrl(ctx.state.settings), target: "_blank", rel: "noopener", style: "color:#fbbf24;font-weight:700" },
        "Get PadSpan Pro \u2014 " + _licAbout(_licPrice())),
      // Want to see it on your own house first? The trial, right here. The
      // banner keeps its own Buy link above, so the card's is off. Counted
      // as "placement" when a save was just refused for want of a key (see
      // the Save placements handler), "maps" otherwise.
      trialOfferFromCtx(ctx, mapState._lightsRefused ? "placement" : "maps", { buy: false }),
    ]));
  }

  if (!lights.length) {
    head.appendChild(el("div", { class: "muted", style: "padding:8px" },
      "No light entities found in Home Assistant."));
    return wrap;
  }

  const lightsByEid = {};
  for (const l of lights) lightsByEid[l.entity_id] = l;

  // Hidden lights — the same backend set the sidebar persists.
  const hiddenEids = new Set(Array.isArray(ctx.state.settings?.lights_hidden) ? ctx.state.settings.lights_hidden : []);
  // A door counts as "touched" once it is actually linked to a wall — see
  // lightIsTouched's own comment. Built once here from the live fabric so
  // both the untouched COUNT and the "Hide untouched" set below agree.
  const linkedDoorEids = new Set((ctx.state.model?.rf_barriers_m || [])
    .map(b => b.linked_entity_id).filter(Boolean));

  const byRoom = {};
  for (const l of lights) {
    if (l.area_name && !hiddenEids.has(l.entity_id)) (byRoom[l.area_name] = byRoom[l.area_name] || []).push(l);
  }

  // Drop a selection that no longer resolves (light removed from HA)
  if (mapState._selLight && !lightsByEid[mapState._selLight.eid]) mapState._selLight = null;

  // "Hide untouched" — the placements a light's own work is recorded in, draft
  // first so a fixture you are sizing right now does not vanish mid-edit.
  const placements = { ...((ctx.state.model || {}).light_positions_m || {}),
                       ...(mapState._lightsDraftM || {}) };
  const hideUntouched = mapState._lightsHideUntouched === undefined
    ? !!ctx.state.settings?.lights_hide_untouched
    : !!mapState._lightsHideUntouched;
  const untouchedCount = lights.filter(l => !lightIsTouched(l, shapeOverrides, placements, linkedDoorEids)).length;
  // "Hide device codes" (2026-09-08) — same draft-then-persist shape
  // as hideUntouched above.
  const hideDeviceCodes = mapState._lightsHideDeviceCodes === undefined
    ? !!ctx.state.settings?.lights_hide_device_codes
    : !!mapState._lightsHideDeviceCodes;
  // "Show beacons" (2026-09-09) — same draft-then-persist shape as
  // hideDeviceCodes above, but off by default: a read-only overlay someone
  // opts into, not a surprise addition to an already-busy map.
  const showBeacons = mapState._lightsShowBeacons === undefined
    ? !!ctx.state.settings?.lights_show_beacons
    : !!mapState._lightsShowBeacons;

  // The shared toggle (lights_map.js) — locks included; this preview path
  // used to be its own copy with no lock branch, so a lock's Turn On/Off
  // button called `lock.turn_on`, not a real HA service, and always failed.
  const toggle = (eid) => toggleEntity(ctx.hass, eid, {
    render: () => ctx.actions.renderRooms(),
    toast: (m, e) => ctx.toast(m, e),
  });
  // The sidebar's exact api, for Preview-as-sidebar (shared use surface).
  const controlsFor = hasControlCard;
  const previewApi = {
    hass: ctx.hass, lightsByEid, lights, controlsFor,
    // A wall (?kiosk=1): cards opened from the map (the robot's) leave nothing to navigate away to.
    kiosk: !!ctx.state.kioskMode,
    // Whether this screen shows people (Show people, and its ⋯ People line): the room sheet names no one otherwise.
    peopleShown: peopleShownOn("builder", ctx.state.settings, ctx.state.settings?.tier),
    toggle, toast: (m, e) => ctx.toast(m, e), rerender: () => ctx.actions.renderRooms(),
    openControls: (eid) => openControlCard(ctx.hass, eid, { toast: (m, e) => ctx.toast(m, e), rerender: () => ctx.actions.renderRooms(),
      kiosk: !!ctx.state.kioskMode,   // a wall: no Details, nothing on it leaves the page
      ...controlApiFor(ctx.state._lightsRegStore?.reg, eid, { tier: ctx.state.settings?.tier, addons: ctx.state.settings?.addons_licensed,
                                                               isAdmin: !!ctx.hass?.user?.is_admin }) }),
    openActivity: (eid) => openActivityCalendar(ctx.hass, eid),
    setMany: (eids, on) => setManyStates(ctx.hass, eids, on, { toast: (m, e) => ctx.toast(m, e), rerender: () => ctx.actions.renderRooms() }),
    doorLockMap: ctx.state._lightsRegStore?.reg?.doorLockMap || {},
    doorInvertByEid: doorInvertOf(ctx.state.model),
    floodLatches: (ctx.state.settings && ctx.state.settings.flood_latches) || {},
    onFloodReset: (eid) => {
      ctx.actions.wsCall("padspan_ha/flood_reset", { entity_id: eid })
        .then(() => ctx.actions.renderRooms())
        .catch((e) => ctx.toast("Could not reset: " + ctx.helpers.errorText(e), true));
    },
    onNotLeakSensor: ctx.hass?.user?.is_admin ? (eid) => markNotLeakSensor(ctx, eid) : null,
  };
  // The room sheet stays live: each render hands it this render's api and lights.
  previewApi.openRoom = (room, onlyEids) => { mapState._roomSheet = openRoomSheet(previewApi, lights, room, onlyEids); };
  previewApi.openFloor = (z) => openFloorSheet(previewApi, lights, ctx.state.model, z);
  if (mapState._roomSheet && !mapState._roomSheet.update(previewApi, lights)) mapState._roomSheet = null;

  // View settings live in mapState so slider positions survive re-renders;
  // seeded from (and saved to) the SAME settings keys the sidebar uses. Opened
  // before the settings came in, it's seeded again when they do, or the saved
  // floor would be lost until the page is opened again.
  const settingsIn = Object.keys(ctx.state.settings || {}).length > 0;
  if (!mapState._lightsView || (mapState._lightsViewEarly && settingsIn)) mapState._lightsView = {
    floorGap: ctx.state.settings?.overview_iso_floor_gap ?? 150,
    horizGap: ctx.state.settings?.overview_iso_horiz_gap ?? 0,
    focusIdx: ctx.state.settings?.overview_iso_focus ?? 0,
    // Persisted too (2026-09-22: "stabilize the zoom in, so when
    // that is locked well, it can stay that way for months") — the
    // sidebar Atlas panel is set up once and left running unattended; an
    // in-memory-only zoom reset to 1.0 on every reboot/reload.
    zoom: ctx.state.settings?.overview_iso_zoom ?? 1.0,
  };
  mapState._lightsViewEarly = !settingsIn;
  const view = mapState._lightsView;

  // ── Transform mode ──────────────────────────────────────────────────────
  // Off by default: with handles live, a stray drag near a fixture resizes it
  // instead of moving it, and moving is the common action.
  const xfBtn = !sizeOk ? null : el("button", {
    // lv-tgl-big (2026-09-21: "the transform button... should be
    // bigger") — a resize/rotate on the wrong fixture is a real mistake,
    // not just a missed tap, so this one gets extra size on top of the
    // shared lv-tgl toggle styling every other toggle here still uses.
    class: "lv-tgl lv-tgl-big tone-violet" + (mapState._lightsTransform ? " on" : ""),
    onclick: () => {
      mapState._lightsTransform = !mapState._lightsTransform;
      ctx.actions.renderRooms();
    },
  }, mapState._lightsTransform ? "⬒ Transform: ON" : "⬒ Transform");
  // A door/window is never dragged to a point (docs/IDEA_DOOR_WINDOW_BARRIERS.md
  // — it's a section of wall, linked in Rooms), so it takes no part in any of
  // the point-placement bookkeeping below: not the placed/unplaced checklist,
  // not the bulk queue, not Spread or Accept-room-centres. Counting them here
  // was exactly what made "75 placed · 80 unplaced" mean nothing (the owner,
  // 2026-09-08) — 80 included every door/window sensor in the house, each one
  // permanently "unplaced" because point-placement was never its own concept.
  // A lock is NOT excluded here — unlike a door/window it keeps its normal
  // point placement (2026-09-09: "some of the same visibility as
  // other devices if placed"); wall-linking a lock is a SEPARATE, additive
  // capability (see the Map column below), not a replacement for it.
  const placeableLights = lights.filter(l => !l.isDoor);
  // The Plans tool's fixture symbol with no placed light: Mapping → Atlas builder on its
  // floor, its room's lights chosen, for the person to place it. Nothing is written.
  const openAtlasRoom = (floorId, room) => {
    const mine = room ? placeableLights.filter(l => l.area_name === room) : [];
    mapState._atlasFloorAsk = floorId;
    mapState._selSet = new Set(mine.map(l => l.entity_id));
    mapState._focusRow = mine.length ? mine[0].entity_id : null;
    ctx.toast(room ? `Mapping → Atlas builder, ${room}: choose a light, then drop its pin where the plan draws it.` : "Mapping → Atlas builder: choose a light, then drop its pin where the plan draws it.");
    ctx.actions.setMapsTab("lights");
  };
  // Live Aboard's ⋯ list: its links and "Set it up" open that Settings card
  // (scrolled to) or Mapping tab. Not in Basic (expert screens).
  const la3dGoTo = !FOCUS.expertLinks(ctx.state) ? null : (t) => {
    if (t.view === "settings") {
      ctx.state._settingsPart = t.part || null;
      FOCUS.openFocus(ctx, { view: "settings", tab: t.tab, part: t.part || "", title: "" });
      return;
    }
    // Already here (Mapping → Atlas builder): Showcase and the devices are in the bar and on the flat map.
    if (t.tab === "lights" && ctx.state.mapsTab === "lights") {
      ctx.toast(t.where === "showcase" ? "Showcase and its theme are in the bar above the map (✦ Showcase)."
        : "Devices are placed on the flat map: switch Map / 3D to Map.");
      return;
    }
    if (ctx.actions.setMapsTab) ctx.actions.setMapsTab(t.tab); else { ctx.state.mapsTab = t.tab; ctx.actions.renderRooms(); }
  };
  // The Plans tool's next actions where it stops (live_aboard_plans.js): Measure a plan with no scale yet,
  // the rooms helper where its rule offers it ("pull", ai_wizard_offer.js), Settings → AI. None on a wall
  // screen: nothing there navigates away, the tool says where to do it instead.
  const plansGo = ctx.state.kioskMode ? null : {
    measure: (mapId) => _openMeasure(ctx, mapId, "plans"),
    helperOffered: () => !!(AIW && AIW.offered(ctx, "plans_tool")),
    helperWords: () => (AIW && AIW.lineWords ? AIW.lineWords(ctx, "plans_tool") : null),     // Carry on or Try it, as Setup says it
    helper: () => { if (AIW) AIW.openWizard(ctx, "plans_tool"); },
    settings: () => { ctx.state._settingsPart = "ai_task"; FOCUS.openFocus(ctx, FOCUS.part("aiTask")); },
  };
  // Asked once a page, with the experimental switch on, so the answer is there when the tool stops.
  if (plansGo && AIW && ctx.state.settings?.ai_plans_enabled === true) AIW.infoFor(ctx, "plans_tool");
  // The builder's checklist: how much of the house is actually placed.
  const nPlaced = placeableLights.filter(l => placements[l.entity_id]).length;
  const nApprox = placeableLights.filter(l => placements[l.entity_id] && placements[l.entity_id].source === "auto").length;
  const nNoRoom = lights.filter(l => !l.area_name).length;
  const nUnplaced = placeableLights.length - nPlaced;
  const selSet = mapState._selSet || (mapState._selSet = new Set());
  const queue = mapState._placeQueue || (mapState._placeQueue = []);
  const undoSt = _undoStack(mapState);
  // Grouped for scanning, not for function: mode toggles, then history, then
  // view, each split by the same lv-sep divider the placement bar already
  // uses — nothing here changes what any control does or when it shows.
  if (place && !preview) wrap.appendChild(el("div", { class: "card lv-tablecard", style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px 12px;margin-bottom:12px" }, [
    xfBtn,
    el("button", {
      class: "lv-tgl tone-blue" + (mapState._multiSelect ? " on" : ""),
      title: "Touch-friendly multi-select: every tap adds to the selection (Shift-click does the same with a mouse)",
      onclick: () => { mapState._multiSelect = !mapState._multiSelect; ctx.actions.renderRooms(); },
    }, mapState._multiSelect ? "⧉ Select several: ON" : "⧉ Select several"),
    el("span", { class: "lv-sep" }, ""),
    el("button", { class: "lv-act", title: "Undo the last unsaved edit (Ctrl+Z)", disabled: undoSt.canUndo ? null : "disabled",
      onclick: () => _lightsUndo(ctx, mapState) }, "↶ Undo"),
    el("button", { class: "lv-act", title: "Redo (Ctrl+Y)", disabled: undoSt.canRedo ? null : "disabled",
      onclick: () => _lightsRedo(ctx, mapState) }, "↷ Redo"),
    el("span", { class: "lv-sep" }, ""),
    el("button", {
      class: "lv-tgl tone-green",
      title: "See this map exactly as the Atlas sidebar shows it, without leaving the builder",
      onclick: () => { mapState._lightsPreview = true; ctx.actions.renderRooms(); },
    }, "▶ Preview as sidebar"),
    el("span", { class: "lv-check", style: "margin-left:auto" }, [
      el("b", {}, String(nPlaced)), "placed",
      ...(nApprox ? ["·", el("b", {}, String(nApprox)), "approximate"] : []),
      "·", el("b", {}, String(nUnplaced)), "unplaced",
      ...(nNoRoom ? ["·", el("b", {}, String(nNoRoom)), "no room"] : []),
    ]),
    el("span", { class: "lv-hint", style: "flex-basis:100%" },
      mapState._lightsTransform
        ? "Drag a light to move it. Drag its handles to resize; the round handle above rotates. Arrow keys nudge 1 cm (Shift: 10 cm)."
        : "Drag any light to move it. Turn on Transform for resize and rotate handles. Arrow keys nudge the selection 1 cm (Shift: 10 cm)."),
  ]));
  if (place && preview) wrap.appendChild(el("div", { class: "card lv-tablecard", style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px 12px;margin-bottom:12px" }, [
    el("button", { class: "lv-tgl tone-violet on", onclick: () => { mapState._lightsPreview = false; ctx.actions.renderRooms(); } }, "✎ Back to editing"),
    el("span", { class: "lv-hint" }, "Nothing you do here changes the map — this is the sidebar's behaviour on the builder's camera."),
  ]));

  // ── Placement bar: the queue, spread-in-room, accept room centres ──────
  // Bulk placement without dragging a pile apart. Queue lights from their
  // index rows (or all of them), then tap the map once per light. Or spread
  // a room's unplaced lights evenly inside its polygon in one go.
  if (place && !preview && nUnplaced) {
    const roomsWithUnplaced = [...new Set(placeableLights.filter(l => l.area_name && !placements[l.entity_id]).map(l => l.area_name))].sort();
    const roomSel = document.createElement("select");
    roomSel.className = "lv-select";
    for (const r of roomsWithUnplaced) {
      const n = placeableLights.filter(l => l.area_name === r && !placements[l.entity_id]).length;
      roomSel.appendChild(el("option", { value: r }, `${r} · ${n}`));
    }
    if (mapState._spreadRoom && roomsWithUnplaced.includes(mapState._spreadRoom)) roomSel.value = mapState._spreadRoom;
    roomSel.addEventListener("change", () => { mapState._spreadRoom = roomSel.value; });
    const floors0 = ctx.state.model?.floors || [];
    const frame0 = fabricFrame(ctx.state.model, floors0, view.floorGap, view.horizGap);
    const spread = (room) => {
      const geo = (ctx.state.model?.room_geometry_m || {})[room];
      if (!geo || geo.type !== "poly" || !Array.isArray(geo.points_m)) { ctx.toast("That room has no polygon to spread in", true); return; }
      const eids = placeableLights.filter(l => l.area_name === room && !placements[l.entity_id]).map(l => l.entity_id);
      if (!eids.length) return;
      const pts = spreadInRoom(geo.points_m, eids.length, 0.5);
      const fid = String(geo.floor_id || _floorIdForZ(ctx, frame0.levels[0] || 0, frame0));
      _pushUndo(mapState, eids);
      eids.forEach((eid, i) => _draftAt(ctx, { mapState, lightsByEid }, eid, pts[i][0], pts[i][1], fid, "manual"));
      selSet.clear(); for (const e of eids) selSet.add(e);
      mapState._selLight = { eid: eids[0], mapId: null };
      ctx.toast(`Spread ${eids.length} in ${room} — drag any to fine-tune, then Save`);
      ctx.actions.renderRooms();
    };
    wrap.appendChild(el("div", { class: "card lv-tablecard", style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px 12px;margin-bottom:12px" }, [
      el("span", { class: "lv-lbl" }, "Place"),
      el("button", {
        class: "lv-act" + (queue.length ? " primary" : ""),
        title: queue.length ? "Tap the map once per queued light, in index order. Esc clears." : "Queue every unplaced light, then tap the map once per light",
        onclick: () => {
          if (queue.length) { mapState._placeQueue = []; }
          else mapState._placeQueue = placeableLights.filter(l => !placements[l.entity_id]).map(l => l.entity_id);
          ctx.actions.renderRooms();
        },
      }, queue.length ? `◎ ${queue.length} queued — tap the map · clear` : "◎ Queue all unplaced"),
      ...(queue.length ? [el("span", { class: "lv-hint" }, `Next: ${lightsByEid[queue[0]] ? lightsByEid[queue[0]].code + " " + lightsByEid[queue[0]].friendly_name : queue[0]}`)] : []),
      el("span", { class: "lv-sep" }, ""),
      el("span", { class: "lv-lbl" }, "Spread"),
      roomSel,
      el("button", { class: "lv-act", title: "Place this room's unplaced lights on an even grid inside the room, inset from its walls",
        onclick: () => spread(roomSel.value) }, "⊞ Spread in room"),
      el("span", { class: "lv-sep" }, ""),
      el("button", { class: "lv-act", title: "Give every unplaced light with a room its room's centre as an APPROXIMATE position (drawn with a dashed halo until moved)",
        onclick: () => {
          const eids = placeableLights.filter(l => l.area_name && !placements[l.entity_id]).map(l => l.entity_id);
          if (!eids.length) return;
          _pushUndo(mapState, eids);
          let n = 0;
          for (const eid of eids) {
            const geo = (ctx.state.model?.room_geometry_m || {})[lightsByEid[eid].area_name];
            if (!geo) continue;
            const pts = geo.type === "poly" ? geo.points_m : null;
            const cx = pts ? pts.reduce((a, p) => a + p[0], 0) / pts.length : Number(geo.cx_m) || 0;
            const cy = pts ? pts.reduce((a, p) => a + p[1], 0) / pts.length : Number(geo.cy_m) || 0;
            const fid = String(geo.floor_id || _floorIdForZ(ctx, frame0.levels[0] || 0, frame0));
            _draftAt(ctx, { mapState, lightsByEid }, eid, cx, cy, fid, "auto");
            n++;
          }
          ctx.toast(`${n} approximate positions — Save to keep them`);
          ctx.actions.renderRooms();
        } }, "≈ Accept room centres"),
    ]));
  }

  // Unsaved-work bar
  const dirtyEids = Object.keys(mapState._lightsDraftM || {});
  if (dirtyEids.length) {
    const bar = el("div", { class: "card lv-tablecard", style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:10px 12px;border:1px solid rgba(251,191,36,.5);box-shadow:0 0 18px rgba(251,191,36,.08);margin-bottom:12px" }, [
      el("span", { style: "font-size:12px;color:#fbbf24;font-weight:600" },
        `${dirtyEids.length} unsaved light placement${dirtyEids.length !== 1 ? "s" : ""}`),
      // lv-btn-big (2026-09-21: "the save button should be bigger")
      // — this is the one button that actually commits placed fixtures;
      // losing unsaved placements to a missed tap is real lost work.
      el("button", { class: "btn inline primary lv-btn-big", onclick: async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true; btn.textContent = "Saving…";
        // Drop each map from the draft as it lands. If a later one fails, the
        // ones already written stay written and are no longer offered as
        // unsaved — reporting "failed" for work that IS saved would push the
        // user to retry and re-send it.
        let saved = 0;
        try {
          // A height alone (the Height row's, nothing else changed) goes
          // with the height command, all in one write after the placements:
          // never the whole record, which would put back a place copied when
          // the height was set (another screen may have moved it since).
          const heightsOnly = {};
          for (const eid of dirtyEids) {
            const d = mapState._lightsDraftM[eid];
            if (_heightOnly(d)) heightsOnly[eid] = d.z_m === undefined ? null : d.z_m;
          }
          for (const eid of dirtyEids.filter((e) => !(e in heightsOnly))) {
            // "source" (provenance: manual/auto) is a draft-only, pre-save
            // signal — the backend schema has no field for it and a stray
            // extra key fails the whole call. It exists to draw the
            // APPROXIMATE badge and the dashed halo before Save; it does not
            // need to survive one (an accepted room centre still IS just a
            // placement — the next drag makes it a real one).
            // A height (z_m) goes only when the Height row set it (_z, draft-only
            // too): left out, the record keeps the one it has (a move never
            // wipes a height, nor sends back an old copy of one).
            const { source, _z, _zOnly, ...lp } = mapState._lightsDraftM[eid];
            if (!_z) delete lp.z_m;
            await ctx.actions.wsCall("padspan_ha/fabric_light_position_set", { entity_id: eid, ...lp });
            delete mapState._lightsDraftM[eid];
            saved++;
          }
          if (Object.keys(heightsOnly).length) {
            await ctx.actions.wsCall("padspan_ha/fabric_light_height_set", { heights: heightsOnly });
            for (const eid of Object.keys(heightsOnly)) delete mapState._lightsDraftM[eid];
            saved += Object.keys(heightsOnly).length;
          }
          await ctx.actions.modelRefresh();
          _undoStack(mapState).clear();   // what is committed is not undoable from here
          ctx.toast("Light placements saved ✔");
        } catch(err) {
          // Refused for want of a key (ws_fabric _PRO_REQUIRED_MSG): the tier
          // this tab drew with is stale — a key that lapsed or was removed while it was
          // open. Re-read it, so the free view (and the trial offer, as the
          // "placement" surface) replaces tools that can no longer save.
          if (err && err.code === "pro_required") {
            mapState._lightsRefused = true;
            try {
              const r = await ctx.actions.wsCall("padspan_ha/settings_get");
              if (r && r.settings) ctx.state.settings = r.settings;
            } catch(e) { /* the toast below still says why */ }
          }
          await ctx.actions.mapsRefreshQuiet();
          ctx.toast(saved
            ? `Saved ${saved} of ${dirtyEids.length} — the rest failed: ${err.message || err}`
            : "Save failed: " + (err.message || err), true);
        }
        ctx.actions.renderRooms();
      } }, "💾 Save placements"),
      el("button", { class: "btn inline", onclick: () => {
        mapState._lightsDraftM = {};
        mapState._selLight = null;
        _undoStack(mapState).clear();
        ctx.actions.renderRooms();
      } }, "Discard"),
    ]);
    wrap.appendChild(bar);
  }

  // Unsaved door/window opening — the SAME unsaved-changes bar every other
  // draft edit on this map already uses, not a one-off "Done" button buried
  // in the row (2026-09-09: "the done should be the commit normally
  // used at the top, not it's own unique thing"). The row only arms the
  // circle tool and can Cancel it; committing always happens here.
  if (mapState._doorCircleEid && mapState._doorCircleM) {
    const doorL = lightsByEid[mapState._doorCircleEid];
    const doorBar = el("div", { class: "card lv-tablecard", style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:10px 12px;border:1px solid rgba(251,191,36,.5);box-shadow:0 0 18px rgba(251,191,36,.08);margin-bottom:12px" }, [
      el("span", { style: "font-size:12px;color:#fbbf24;font-weight:600" },
        `Unsaved door/window opening — ${doorL ? `${doorL.code} ${doorL.friendly_name}` : mapState._doorCircleEid}`),
      el("button", { class: "btn inline primary", onclick: async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true; btn.textContent = "Saving…";
        await _commitDoorCircle(ctx, mapState);
        ctx.actions.renderRooms();
      } }, "💾 Save opening"),
      el("button", { class: "btn inline", onclick: () => {
        _cancelDoorCircle(mapState);
        ctx.actions.renderRooms();
      } }, "Discard"),
    ]);
    wrap.appendChild(doorBar);
  }

  // ── THE shared map card — identical to the Lights sidebar ───────────────
  // Unsaved drags overlay the fabric's light positions; maps are untouched.
  const modelForRender = Object.keys(mapState._lightsDraftM || {}).length
    ? { ...ctx.state.model,
        light_positions_m: _draftOverRecords(ctx.state.model?.light_positions_m || {}, mapState._lightsDraftM) }
    : ctx.state.model;
  // Hoisted out of the host object literal (rather than read back off
  // `host.onDropPlace` inside it, which does not exist yet mid-construction)
  // because _wireLightsBuild — wired below via onHexesBuilt — needs this
  // SAME function to actually drive the pin's drag.
  const onDropPlace = (place && !preview && mapState._selLight) ? (vbX, vbY, dropFloorZ) => {
    const sel = mapState._selLight;
    const l = lightsByEid[sel.eid];
    if (!l) return;
    // The floor comes from the light's own room (or its prior placement) —
    // a light that already has either KEEPS it, so this can never strand an
    // established fixture on a different storey than the one it already
    // belongs to. An OUTDOOR room or prior outdoor placement counts as
    // neither (lightFloorId, lights_map.js — outdoors is not a storey and
    // the stack never draws it): that is exactly the gear this exists for.
    // A light with nothing to anchor a storey from (never placed, no room,
    // or only an outdoor one) lands on whichever floor's slab the pin was
    // actually dropped on — so it can be put just outside the room it
    // belongs beside — and only past that on the lowest drawn storey (the
    // old, only, fallback), if the drop missed every floor's slab.
    const floors2 = ctx.state.model?.floors || [];
    const frame2 = fabricFrame(ctx.state.model, floors2, view.floorGap, view.horizGap);
    const geo = (ctx.state.model?.room_geometry_m || {})[l.area_name];
    let fid = geo && geo.floor_id && !isOutdoorFloorId(geo.floor_id) ? String(geo.floor_id) : null;
    if (!fid) { const prev = ((ctx.state.model || {}).light_positions_m || {})[sel.eid]; fid = prev && prev.floor_id && !isOutdoorFloorId(prev.floor_id) ? String(prev.floor_id) : null; }
    if (!fid) fid = _floorIdForZ(ctx, Number.isFinite(dropFloorZ) ? dropFloorZ : (frame2.levels[0] || 0), frame2);
    const z = _levelForFloorId(frame2, ctx.state.model, floors2, fid);
    const [x_m, y_m] = frame2.isoInv(vbX, vbY, z);
    _pushUndo(mapState, [sel.eid]);
    _draftAt(ctx, { mapState, lightsByEid }, sel.eid, x_m, y_m, fid, "manual");
    mapState._focusRow = sel.eid;
    ctx.toast(`Placed ${l.code} · ${l.friendly_name}`);
    ctx.actions.renderRooms();
  } : null;

  // Shared by onRowClick (paid, non-motion) and onSelectForPlacement (the
  // code column, all device types): arm this light on the map.
  const selectLightForPlacement = (l) => {
    mapState._selLight = { eid: l.entity_id, mapId: null };
    // Choosing FROM THE LIST is exactly when you don't yet know where a
    // light is on the map — the locate ring is a one-shot: it fires on
    // this render and is cleared right after (see buildLightsTable's
    // call site below), so it does not replay on every later edit while
    // the same light stays selected.
    mapState._locateEid = l.entity_id;
    ctx.actions.renderRooms();
  };

  // Working, proven beacons — read-only, no placement (2026-09-09:
  // "add working proven beacons to the mapping, lights section under
  // devices. For now have them look the same as they do in overview...
  // No placement for them of course"). "Working, proven" mirrors the exact
  // test Overview's own map already applies to a beacon (o.user_label ||
  // o.identified) — a name someone gave it, or the positioning engine's own
  // confidence, not raw unidentified BLE noise. Only ones the server has an
  // actual position for draw at all; there is no room-centroid guess here
  // the way Overview falls back to — a basic v1 draws only what it truly
  // knows, nothing invented.
  const beacons = (ctx.state.live?.snapshot?.objects?.list || [])
    .filter(o => (o.kind === "ble" || o.kind === "private_ble" || o.kind === "ibeacon")
      && !o._stale && !o._ghost
      && (o.user_label || o.identified)
      // typeof, not Number(o.x_m): Number(null) is 0, a real coordinate —
      // this would otherwise admit every position-less object at world (0,0).
      && typeof o.x_m === "number" && Number.isFinite(o.x_m)
      && typeof o.y_m === "number" && Number.isFinite(o.y_m))
    .map(o => ({
      key: o.key || o.address || o.entity_id || "",
      label: deviceName(o, ""),
      x_m: o.x_m, y_m: o.y_m,
      floor_id: o.floor_id || null,
      // A tag lent to a guest (o.guest, only while Guest tags are on): the
      // guest's name on its label and an amber ring (iso_lights.js).
      ...(o.guest && o.guest.name ? { label: `${o.guest.name} · Guest`, guest: true } : {}),
    }));
  // Live Aboard (P6): a beacon with a look (a tag made in Furnish → People &
  // devices) wears a small drawing of it — only while Show beacons is on and
  // Live Aboard is on at Pro. Off, nothing is read and the beacons are as
  // they always were.
  const beaconLooks = showBeacons && ctx.state.settings?.atlas_3d_enabled === true && _tierAtLeast(tier, "pro")
    ? _beaconLooks(ctx, mapState) : null;
  if (beaconLooks) for (const b of beacons) if (beaconLooks[b.key]) b.look = beaconLooks[b.key];

  // A press-and-hold jump must never land on a row the index's own filter
  // is hiding — "take me to this device" outranks a list filter set earlier.
  if (mapState._focusRow) {
    const fl = lightsByEid[mapState._focusRow];
    const cf = mapState._tableClassFilter || "all";
    if (fl && cf !== "all" && deviceClassOf(fl).filterClass !== cf) mapState._tableClassFilter = "all";
    if (fl && mapState._tableHealthFilter && fl.healthy) mapState._tableHealthFilter = false;
  }

  const host = {
    el,
    floors,
    model: modelForRender,
    tier,
    // The add-ons this install may use (lights_map.js hostAddon): Pro has them all.
    addons: ctx.state.settings?.addons_licensed || [],
    addonsOnSale: ctx.state.settings?.addons_on_sale || [],
    // Placement and the 3D house's rungs (editions.js), read by lightsHostForTier.
    freeBasics: _freeBasics(ctx.state.settings),
    byRoom,
    hiddenEids,
    lightsByEid,
    lightsLoading: reg.loading,
    beacons,
    view,
    // Builder-only — the sidebar (lights_panel.js) never sets Automorph or
    // the Gap/Floor/L-R spacing sliders in the first place, so it has
    // nothing here that needs its own help card. 2026-09-09: "all
    // sliders need a ? to bring up a card that completely describes their
    // function" — this control row (Showcase/Automorph/Floor/Gap/L-R/Zoom)
    // had none at all, unlike Overview's matching row.
    helpBtn: ctx.helpers.helpBtn,
    // Sticky control row — builder only, and not while Preview is showing
    // the sidebar's own (non-sticky) behaviour on the builder's camera.
    // 2026-09-09: "the scroll hides the controls, needs fixing for
    // mapping area, but works better this way in lights and overview."
    stickyToolbar: !preview,
    // Layout v2 (2026-09-21) — reversible trial: packed toolbar
    // groups, the map fitted to the screen instead of scaled to the
    // stage's width, a table-beside-map column on a wide monitor. This
    // screen is the WORKBENCH (host.displayMode unset) — tools belong
    // beside the map here, unlike the sidebar's edge-to-edge display.
    // Gated to Pro specifically (2026-09-23) — the same proTier
    // split typeOverrides already uses above, not the bright-or-pro
    // `paid` gate everything else on this screen uses. The setting
    // itself still defaults true for everyone (settings_store.py), so a
    // Bright/free install simply never sees the column layout regardless
    // of what's stored; the toggle to turn it off/on only appears at all
    // when host.onLayoutV2 is non-null, so it's absent below Pro too.
    layoutV2: proTier && !!ctx.state.settings?.atlas_layout_v2,
    onLayoutV2: proTier ? async (on) => {
      try { await ctx.actions.settingsSet({ atlas_layout_v2: on }); }
      catch (e) { ctx.toast("Could not change the Atlas layout: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // The Atlas's layout for the house's screens, in place of the toggle above: one choice with three values, Classic,
    // Icon rail and Regrouped, the same as Settings → Atlas → Atlas layout and saved by the same rule (editions.js
    // atlasLayoutOf, atlasLayoutSave: review D-7). This builder follows the rail layout's switch as ever (layoutV2).
    atlasLayout: proTier ? _atlasLayoutOf(ctx.state.settings) : null,
    onAtlasLayout: proTier ? async (want) => {
      try { await ctx.actions.settingsSet(_atlasLayoutSave(want)); }
      catch (e) { ctx.toast("Could not change the Atlas layout: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // settingsSet re-renders the whole maps view, which detaches the shared
    // card's "Saved ✓" label before it can be read — so confirm with a toast,
    // which outlives the re-render. A failure must not look like a success.
    saveView: async () => {
      try {
        await ctx.actions.settingsSet({
          overview_iso_floor_gap: view.floorGap,
          overview_iso_horiz_gap: view.horizGap,
          overview_iso_focus:     view.focusIdx,
          overview_iso_zoom:      view.zoom,
        });
        ctx.toast("Map view saved ✔");
      } catch (e) {
        ctx.toast("Could not save the map view: " + ctx.helpers.errorText(e), true);
        throw e;
      }
    },
    callWS: (msg) => ctx.hass.callWS(msg),
    toast: (m, isErr) => ctx.toast(m, isErr),
    // Layer chips (which class is in front) — a view choice of this tab.
    classFilter: mapState._lightsClass || "all",
    onClassFilter: (cls) => { mapState._lightsClass = cls; ctx.actions.renderRooms(); },
    // The heatmap layer chip (atlas_heatmap.js) — a view choice of this tab, off by default.
    // PadSpan Pro's or the Climate map add-on's, and only once it's turned on in Settings.
    heatmap: _heatPro(ctx) ? (mapState._lightsHeatmap || null) : null,
    onHeatmap: !_heatPro(ctx) ? null
      : (kind) => { mapState._lightsHeatmap = kind || null; ctx.actions.renderRooms(); },
    // The multi-selection and the placement queue light up their index rows.
    selectedEids: place ? new Set([...selSet, ...(mapState._selLight ? [mapState._selLight.eid] : [])]) : null,
    placeQueue: place && !preview ? new Set(queue) : null,
    onPlaceRow: place && !preview ? (eid) => {
      const i = queue.indexOf(eid);
      if (i >= 0) queue.splice(i, 1); else queue.push(eid);
      ctx.actions.renderRooms();
    } : null,
    // A door/window's "placed" is a link, not a point — the table's own Map
    // column reads this instead of onPlaceRow/placements for l.isDoor rows.
    doorLinkedIds: new Set((ctx.state.model?.rf_barriers_m || [])
      .filter(b => b.linked_entity_id).map(b => b.linked_entity_id)),
    // Which linked door/lock is currently steel, for the row's own Steel
    // toggle below — keyed the same way doorLinkedIds is.
    doorMaterialByEid: Object.fromEntries((ctx.state.model?.rf_barriers_m || [])
      .filter(b => b.linked_entity_id).map(b => [b.linked_entity_id, b.material])),
    // Same, for the row's own Invert toggle.
    doorInvertByEid: doorInvertOf(ctx.state.model),
    // The opener/lock ALSO tied to this same wall opening (the owner,
    // 2026-09-22: "three things need a logical link... all of these sit on
    // the opening" — the barrier IS that opening, so these two new fields
    // live on it directly, right beside linked_entity_id, no separate
    // registry). Keyed the same way doorMaterialByEid is; a barrier with
    // nothing in either field just isn't in these maps.
    doorOpenerByEid: Object.fromEntries((ctx.state.model?.rf_barriers_m || [])
      .filter(b => b.linked_entity_id && b.linked_opener_entity_id)
      .map(b => [b.linked_entity_id, b.linked_opener_entity_id])),
    doorLockByEid: Object.fromEntries((ctx.state.model?.rf_barriers_m || [])
      .filter(b => b.linked_entity_id && b.linked_lock_entity_id)
      .map(b => [b.linked_entity_id, b.linked_lock_entity_id])),
    // Candidates for the row's own "+ Opener"/"+ Lock" picker — openers are
    // a curated allowlist (Devices → Door Openers: no device_class can
    // tell a garage-door relay from any other switch), locks are just every
    // lock.* entity in the house, no allowlist needed (lock.* already means
    // exactly one thing).
    doorOpenerCandidates: _noTwins(((ctx.state.settings && ctx.state.settings.door_opener_ids) || [])
      .filter(eid => ctx.hass?.states?.[eid]), ctx).ids
      .map(eid => ({ entity_id: eid, friendly_name: ctx.hass.states[eid].attributes?.friendly_name || eid })),
    lockCandidates: _noTwins(Object.keys(ctx.hass?.states || {})
      .filter(eid => eid.startsWith("lock.")), ctx).ids
      .map(eid => ({ entity_id: eid, friendly_name: ctx.hass.states[eid].attributes?.friendly_name || eid })),
    // The same Zigbee device twice (lights_map.js withoutZigbeeDuplicates): how many copies the index leaves out,
    // and the line on a copy still placed or linked, whose button moves it to the one PadSpan uses.
    zigbeeTwins,
    onUseTwin: paid && !preview && TW ? async (l, twin) => {
      try {
        const r = await TW.useTwin(ctx.actions.wsCall, l.entity_id, twin);
        if (r && r.settings) ctx.state.settings = r.settings;
        if (mapState._lightsDraftM) delete mapState._lightsDraftM[l.entity_id];
        await ctx.actions.modelRefresh();
        ctx.toast(TW ? TW.usedNow(ctx.hass?.states?.[twin]?.attributes?.friendly_name || twin) : twin);
      } catch (e) { ctx.toast(TW ? TW.useFailed(ctx.helpers.errorText(e)) : ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // Linking an opener or a lock to a linked door: Alarm & security's (_alarmOk).
    onLinkDoorOpener: alarm && !preview ? async (l, openerEid) => {
      const bar = (ctx.state.model?.rf_barriers_m || []).find(b => b.linked_entity_id === l.entity_id);
      if (!bar) { ctx.toast("That link no longer exists.", true); return; }
      try {
        await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
          barrier: { ...bar, linked_opener_entity_id: openerEid || null } });
        await ctx.actions.modelRefresh();
        ctx.toast(openerEid ? "Opener linked." : "Opener unlinked.");
      } catch (e) { ctx.toast("Could not link the opener: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    onLinkDoorLock: alarm && !preview ? async (l, lockEid) => {
      const bar = (ctx.state.model?.rf_barriers_m || []).find(b => b.linked_entity_id === l.entity_id);
      if (!bar) { ctx.toast("That link no longer exists.", true); return; }
      try {
        await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
          barrier: { ...bar, linked_lock_entity_id: lockEid || null } });
        await ctx.actions.modelRefresh();
        ctx.toast(lockEid ? "Lock linked." : "Lock unlinked.");
      } catch (e) { ctx.toast("Could not link the lock: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // 2026-09-22, after the relay wizard shipped to Devices -> Door
    // Openers only: "add this to the mapping atlas section under the
    // devices filter pull down. That's where I wanted it, leave it where
    // it is as well" — his original ask ("In the filter, and at the
    // bottom of the list") named TWO spots and only the list got built.
    // This is the other one: the table's own class-filter pulldown
    // (buildLightsTable's "Filter the list by device type" <select>, the
    // thing actually meant by "devices filter pull down" — there's no
    // literal HTML <select> anywhere else on this screen). Not a second
    // implementation of the wizard — jumps to the one that already exists,
    // same "all avenues lead to the same tool" shape as the on-map circle
    // tool above. Builder only, the openers' and locks' gate (Alarm &
    // security, _alarmOk); the wizard itself keeps its relay light for
    // Bright and Pro (devices.js).
    onBuildFromRelays: alarm && !preview ? () => {
      ctx.state.view = "devices";
      ctx.state._devicesTab = "openers";
      ctx.state._relayWizardOpen = true;
      ctx.actions.renderRooms();
    } : null,
    // Arms the on-map circle tool (see _wireLightsBuild's click handler,
    // _wireDoorCircle's drag handlers, and _commitDoorCircle) — builder
    // only, same gate as onPlaceRow. 2026-09-09: linking has to work
    // FROM Lights, triggered by placing the door/window sensor, not by a
    // trip to Rooms — "no-one can see the thing you seem to think is
    // there". Passing null cancels (the row's own Cancel button, and
    // Escape, both do this).
    doorCircleArmedEid: mapState._doorCircleEid || null,
    doorCircleM: mapState._doorCircleM || null,
    onConfigureDoor: paid && !preview ? (l) => {
      mapState._doorCircleEid = l ? l.entity_id : null;
      mapState._doorCircleM = null;
      mapState._placeQueue = []; // mutually exclusive with normal placement
      if (l) ctx.toast(`Click the map to place a circle over the opening for ${l.friendly_name || l.entity_id}.`);
      ctx.actions.renderRooms();
    } : null,
    // The other half of "linked" (2026-09-11: "make the linked option
    // under map clickable, and have the option to unlink, and then place
    // again" — a mis-drawn link, like a door repaired onto the wrong wall
    // section, had no way back to the Place button at all). Clears the
    // link only — the wall segment itself is left in place, same as the
    // Rooms tab's own Invert button leaves the rest of the barrier alone,
    // so a wrongly-placed one still needs a manual delete from Rooms → RF
    // Barriers if its geometry, not just its link, is wrong. Once cleared,
    // doorLinkedIds no longer contains this entity and the row's own "Place"
    // button (above) reappears on its own — no separate re-place wiring.
    onUnlinkDoor: paid && !preview ? async (l) => {
      const bar = (ctx.state.model?.rf_barriers_m || []).find(b => b.linked_entity_id === l.entity_id);
      if (!bar) { ctx.toast("That link no longer exists.", true); return; }
      try {
        await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
          barrier: { ...bar, linked_entity_id: null } });
        await ctx.actions.modelRefresh();
        ctx.toast(`Unlinked — "${l.friendly_name || l.entity_id}" can be placed again.`);
      } catch (e) { ctx.toast("Could not unlink: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // "Just add the ability to make the door/window steel or not" (the owner,
    // 2026-09-11) — the confirm() dialog in _commitDoorCircle only ever asks
    // ONCE, at creation, and only when the parent wall wasn't already metal;
    // there was no way to change it afterward. Same steel/12dB choice as
    // that dialog, but a standing toggle: metal (steel) or custom (6dB),
    // same fetch-raw-record-first pattern as Invert/Unlink above.
    onToggleDoorSteel: paid && !preview ? async (l) => {
      const bar = (ctx.state.model?.rf_barriers_m || []).find(b => b.linked_entity_id === l.entity_id);
      if (!bar) { ctx.toast("That link no longer exists.", true); return; }
      const toSteel = bar.material !== "metal";
      try {
        await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
          barrier: { ...bar, material: toSteel ? "metal" : "custom", attenuation_dbm: toSteel ? 12 : 6 } });
        await ctx.actions.modelRefresh();
        ctx.toast(toSteel ? "Set to steel (12 dB)." : "No longer steel (6 dB).");
      } catch (e) { ctx.toast("Could not update: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // 2026-09-22: "you need an invert option for the door sensors,
    // since it shows the exact opposite of what's actually going on" — the
    // Rooms → RF Barriers editor has had an Invert toggle for a while
    // (bar.invert_state, since the Upper Garage Car Door Contact's own
    // reversed wiring), but reaching it meant leaving the Atlas row and
    // re-finding the same wall over there. Same standing-toggle shape as
    // Steel, right beside it, on the surface the owner's actually using.
    onToggleDoorInvert: paid && !preview ? async (l) => {
      const bar = (ctx.state.model?.rf_barriers_m || []).find(b => b.linked_entity_id === l.entity_id);
      if (!bar) { ctx.toast("That link no longer exists.", true); return; }
      const inverted = !bar.invert_state;
      try {
        await ctx.actions.callWS({ type: "padspan_ha/fabric_rf_barrier_set",
          barrier: { ...bar, invert_state: inverted } });
        await ctx.actions.modelRefresh();
        ctx.toast(inverted ? "Reading inverted." : "Reading no longer inverted.");
      } catch (e) { ctx.toast("Could not update: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // Map → index: the row of the light just selected on the map scrolls
    // into view, once.
    focusRowEid: mapState._focusRow || null,
    // The locate ring (builder only — the sidebar has no index-driven
    // selection to lose track of, and Preview shows the sidebar's own
    // surface, not the builder's tools). Consumed after this one render.
    locateEid: (place && !preview) ? (mapState._locateEid || null) : null,
    // The drop-marker pin: a second way to place the CURRENTLY SELECTED
    // light, parked in the map's corner. Only offered when there is a
    // selection to place — dragging it onto the map otherwise has nothing
    // to do. (Defined above, hoisted so _wireLightsBuild can drive it too.)
    onDropPlace,
    takeAtlasFloor: () => { const f = mapState._atlasFloorAsk; mapState._atlasFloorAsk = null; return f || null; },
    // Preview-as-sidebar asks the renderer for the use-surface ergonomics
    // (the sidebar's exact options) and wires the sidebar's exact gestures.
    codeChip: preview, hitHalo: preview, collapseUnplaced: preview,
    // paid alone, NOT paid && !preview any more (2026-09-22): the hit-path
    // used to be builder-editing-only dead weight (a hold there jumped the
    // index row, nothing in Preview or the sidebar ever listened), so
    // Preview correctly left it off. Now that a plain click opens the same
    // card the real sidebar offers (wireUseSurface), excluding Preview
    // would make it the one thing "Preview as sidebar" doesn't actually
    // preview. `!preview` originally guarded free tier in EDITING mode
    // only (_wireLightsBuild never runs there anyway) — paid alone already
    // covers that. Alarm & security's now (_alarmOk): without the build tools
    // a tap on it opens the card all the same (the free branch below).
    barrierHit: alarm,
    // Build-tool interaction: hexes select and drag instead of toggling.
    // Free tier: a hex switches the light, exactly as the sidebar does.
    // Preview: the shared use surface — tap switches, chip/hold opens the
    // control card, room names open the room sheet.
    onHexesBuilt: preview
      ? (isoDiv) => requestAnimationFrame(() => wireUseSurface(isoDiv, previewApi))
      : place
      ? (isoDiv) => _wireLightsBuild(ctx, isoDiv, { mapState, view, lightsByEid, model: modelForRender, onDropPlace, toggle })
      : (isoDiv) => requestAnimationFrame(() => {
          isoDiv.querySelectorAll(".lhex").forEach(g => {
            g.style.cursor = "pointer";
            g.addEventListener("click", e => { e.stopPropagation(); toggle(g.dataset.eid); });
          });
          // Alarm & security without the build tools: a door's wall section opens its card.
          isoDiv.querySelectorAll("polyline.lbarhit[data-eid]").forEach(hb => {
            hb.addEventListener("click", e => { e.stopPropagation(); _openDoorCard(ctx, modelForRender, hb.getAttribute("data-eid")); });
          });
        }),
    transform: !!mapState._lightsTransform,
    hiddenEidsMap: hideUntouched
      ? new Set([...hiddenEids, ...lights.filter(l => !lightIsTouched(l, shapeOverrides, placements, linkedDoorEids))
                                        .map(l => l.entity_id)])
      : hiddenEids,
    hideUntouched,
    untouchedCount,
    onHideUntouched: async (v) => {
      mapState._lightsHideUntouched = v;
      try { await ctx.actions.settingsSet({ lights_hide_untouched: v }); }
      catch (e) { ctx.toast("Could not save the filter: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    hideDeviceCodes,
    onHideDeviceCodes: async (v) => {
      mapState._lightsHideDeviceCodes = v;
      try { await ctx.actions.settingsSet({ lights_hide_device_codes: v }); }
      catch (e) { ctx.toast("Could not save the setting: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    showBeacons,
    onShowBeacons: async (v) => {
      mapState._lightsShowBeacons = v;
      try { await ctx.actions.settingsSet({ lights_show_beacons: v }); }
      catch (e) { ctx.toast("Could not save the setting: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Showcase is a rendering mode, not an edit mode: it is remembered like the
    // view sliders so the map comes back the way it was left.
    showcase: mapState._lightsShowcase === undefined
      ? !!ctx.state.settings?.lights_showcase
      : !!mapState._lightsShowcase,
    liveColours: ctx.state.settings?.atlas_live_colours === true,
    fitRooms: mapState._lightsFitRooms === undefined
      ? !!ctx.state.settings?.lights_fit_rooms
      : !!mapState._lightsFitRooms,
    onFitRooms: async (v) => {
      mapState._lightsFitRooms = v;
      try { await ctx.actions.settingsSet({ lights_fit_rooms: v }); }
      catch (e) { ctx.toast("Could not save the room fit: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    onShowcase: async (v) => {
      mapState._lightsShowcase = v;
      try { await ctx.actions.settingsSet({ lights_showcase: v }); }
      catch (e) { ctx.toast("Could not save Showcase: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Which of Showcase's palettes paints the same fixtures/rooms/floor
    // stack — see SHOWCASE_THEMES in iso_lights.js. Same remembered-setting
    // pattern as automorphStyle below.
    showcaseTheme: mapState._lightsShowcaseTheme === undefined
      ? (ctx.state.settings?.lights_showcase_theme || "classic")
      : mapState._lightsShowcaseTheme,
    onShowcaseTheme: async (v) => {
      mapState._lightsShowcaseTheme = v;
      try { await ctx.actions.settingsSet({ lights_showcase_theme: v }); }
      catch (e) { ctx.toast("Could not save the Showcase theme: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Day lifts the ground and mutes the pools; from the sun HA tracks.
    ambient: sunAmbient(ctx.hass),
    // Alert pulse (lights_map.js safetyAlerts), as on the sidebar: only when it is on.
    ...(ctx.state.settings && ctx.state.settings.atlas_alert_pulse === true ? { alertPulse: true } : {}),
    // Outdoor weather, the same overlay the Atlas sidebar draws (its own
    // slot, so the two surfaces never share an element). Like the sidebar,
    // nothing until the settings have answered.
    weather: ctx.state.settings && ctx.state.settings.atlas_weather_enabled !== undefined ? {
      slot: "builder", settings: ctx.state.settings,
      states: ctx.hass?.states || {}, entities: ctx.hass?.entities,
      telemetry: (name) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(name); },
    } : null,
    // The scene row under the map and in Live Aboard (views/scene_row.js), as
    // on the sidebar Atlas: the same tiles, taps and rules (lights_map.js),
    // through this page's own calls; + New scene and ✎ open Home Assistant's
    // scene editor, an administrator's. Hidden by this screen's ⋯ list.
    scenes: {
      slot: "builder", states: ctx.hass?.states || {}, entities: ctx.hass?.entities || null,
      admin: !!ctx.hass?.user?.is_admin, kiosk: !!ctx.state.kioskMode,
      callService: (d, svc, data) => ctx.hass.callService(d, svc, data),
      setMany: (eids, on) => setManyStates(ctx.hass, eids, on, { toast: (m, e) => ctx.toast(m, e), rerender: () => ctx.actions.renderRooms() }),
      toast: (m, e) => ctx.toast(m, e),
      rerender: () => ctx.actions.renderRooms(),
      telemetry: (name) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(name); },
    },
    // The 3D house: the same Map / 3D switch the Atlas sidebar draws (its own
    // slot and its own remembered choice), only while the setting is on and
    // the tier is Pro.
    house3d: ctx.state.settings && ctx.state.settings.atlas_3d_enabled !== undefined ? {
      slot: "builder", settings: ctx.state.settings, sample: ctx.state.dataMode !== "live",
      states: ctx.hass?.states || {}, config: ctx.hass?.config || null,
      // Mapping → Furnish (P2): the Furnish tool open, and what its flows and
      // "This is a device…" need: the connection, a toast, the entity registry.
      furnish, entities: ctx.hass?.entities || null, toast: (t, bad) => ctx.toast(t, bad),
      // The robot's card's Build furniture from its map or Floors from the robot (panel.js _robotBuildLink): its
      // stamp {at, what}, done once each by Furnish.
      robotBuild: furnish ? ctx.state._robotBuild || null : null,
      // A piece linked to a device follows it through a rename (P5): the registry already read.
      regIds: ctx.state._lightsRegStore?.reg?.regIds || null,
      // Show people (P6): this page does not poll the live snapshot (the
      // panel's poll skips Mapping), so with live data the view reads it
      // through here as the sidebar does: only while Show people is on and
      // the view redraws, never more often than Overview polls. Sample data
      // stays the page's own.
      people: ctx.state.dataMode === "live"
        ? { read: () => ctx.actions.wsCall("padspan_ha/live_snapshot").then((r) => (r && r.snapshot) || null),
            everyMs: 1000 * (Number(ctx.state.settings.presence_poll_interval_s) || 5) }
        : { snapshot: () => ctx.state.live?.snapshot || null },
      // Trails: Traceback's own history, with live data only (sample data has none).
      trails: ctx.state.dataMode !== "live" ? null
        : { read: (msg) => { const { type, ...rest } = msg || {}; return ctx.actions.wsCall(type, rest); } },
      callWS: (msg) => { const { type, ...rest } = msg || {}; return ctx.actions.wsCall(type, rest); },
      openAtlasRoom,
      plansGo,
      // The 3D compass's Save: fabric_bearing_deg alone, straight to the wire
      // like the Settings box (settingsSet would re-render everything).
      saveNorth: async (b) => {
        const r = await ctx.actions.wsCall("padspan_ha/settings_set", { fabric_bearing_deg: b });
        if (r && r.settings) ctx.state.settings = r.settings;
        return true;
      },
      // Taps and holds in 3D: the sidebar's exact api (Preview as sidebar's).
      useApi: () => previewApi,
      // Show people / Show tags & scanners from inside Live Aboard (an
      // administrator's, as in Settings), saved alone like the compass.
      admin: !!ctx.hass?.user?.is_admin,
      saveSetting: async (key, v) => {
        const r = await ctx.actions.wsCall("padspan_ha/settings_set", { [key]: v });
        if (r && r.settings) ctx.state.settings = r.settings;
        ctx.actions.renderRooms();
        return true;
      },
      // The ⋯ list's links and "Set it up" (live_aboard_show.js GO_TO): la3dGoTo below.
      goTo: la3dGoTo,
      // The 3D file (doors and windows drawn in 3D, heights): read when the
      // 3D view shows, never on the poll.
      load: () => ctx.actions.wsCall("padspan_ha/house3d_get"),
      // A tool the setup wizard (aboard_wizard.js) asked for: Live Aboard
      // takes it once on its way in and opens Edit there.
      openTool: { take: () => { const t = ctx.state.maps && ctx.state.maps._laOpenTool; if (ctx.state.maps) ctx.state.maps._laOpenTool = null; return t || null; } },
      // The 3D editor's Save, on the same gate as placing a light here
      // (paid, not Preview): without it the 3D view offers no Edit. Pro's,
      // as house3d_edit is, where the 3D house shows below Pro (house3dTier).
      edit: paid && !preview && _tierAtLeast(tier, "pro") ? (changes) => ctx.actions.wsCall("padspan_ha/house3d_edit", changes)
        .then((r) => { mapState._heightsFile = undefined; _laFileHeights(ctx, mapState, changes && changes.heights_set, r); return r; }) : null,
      // Its heights, on the placement records (_laHeightsPut).
      heights: paid && !preview ? _laHeightsPut(ctx, mapState) : null,
      // Its "Move it": a device's spot on its floor, on its placement record (_laMovePut), on the same gate.
      moves: paid && !preview ? _laMovePut(ctx, mapState) : null,
      // Open (Loft) edges' railing words, {barrier id: word}, each put on its
      // stored record by the server (live_aboard.js stampEdgeRails: the railings
      // from before become choices after a Save), on the same gate as Save.
      barrierRail: paid && !preview ? (rails) => ctx.actions.wsCall("padspan_ha/fabric_rf_barrier_rails_stamp", { rails })
        .then(async (r) => { await ctx.actions.modelRefresh(); return r; }) : null,
      // The placement records as saved: a height lives on its record; a
      // device dropped here and not yet saved has none (its height is the 3D
      // file's), and this tab's unsaved Height-row values are not saved ones.
      records: () => ctx.state.model?.light_positions_m || {},
      telemetry: (name) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(name); },
    } : null,
    isolux: mapState._lightsIsolux === undefined
      ? !!ctx.state.settings?.lights_isolux
      : !!mapState._lightsIsolux,
    onIsolux: async (v) => {
      mapState._lightsIsolux = v;
      try { await ctx.actions.settingsSet({ lights_isolux: v }); }
      catch (e) { ctx.toast("Could not save Light spread: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Automorph (2026-09-07): same remembered-rendering-mode pattern
    // as Showcase/Isolux above, not an edit mode — a rendering-only overlay.
    automorph: mapState._lightsAutomorph === undefined
      ? !!ctx.state.settings?.lights_automorph_enabled
      : !!mapState._lightsAutomorph,
    onAutomorph: async (v) => {
      mapState._lightsAutomorph = v;
      try { await ctx.actions.settingsSet({ lights_automorph_enabled: v }); }
      catch (e) { ctx.toast("Could not save Automorph: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    automorphRoomPct: mapState._lightsAutomorphPct === undefined
      ? Number(ctx.state.settings?.lights_automorph_room_pct) || 0
      : mapState._lightsAutomorphPct,
    onAutomorphRoomPct: async (v) => {
      mapState._lightsAutomorphPct = v;
      try { await ctx.actions.settingsSet({ lights_automorph_room_pct: v }); }
      catch (e) { ctx.toast("Could not save the Automorph amount: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Slider 2 — centered at 0, same rest-position contract as room_pct's
    // own 0: today's straight-edged aura, unchanged either direction.
    automorphHardness: mapState._lightsAutomorphHardness === undefined
      ? Number(ctx.state.settings?.lights_automorph_hardness) || 0
      : mapState._lightsAutomorphHardness,
    onAutomorphHardness: async (v) => {
      mapState._lightsAutomorphHardness = v;
      try { await ctx.actions.settingsSet({ lights_automorph_hardness: v }); }
      catch (e) { ctx.toast("Could not save the Automorph hardness: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Which of several distinct visual treatments paints the same morphed
    // ring — see automorphAuraSvg in iso_lights.js.
    automorphStyle: mapState._lightsAutomorphStyle === undefined
      ? (ctx.state.settings?.lights_automorph_style || "glow")
      : mapState._lightsAutomorphStyle,
    onAutomorphStyle: async (v) => {
      mapState._lightsAutomorphStyle = v;
      try { await ctx.actions.settingsSet({ lights_automorph_style: v }); }
      catch (e) { ctx.toast("Could not save the Automorph style: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // 0 = today's opacity/line-weight, 100 = thinned + faded near-invisible.
    automorphSubtlety: mapState._lightsAutomorphSubtlety === undefined
      ? Number(ctx.state.settings?.lights_automorph_subtlety) || 0
      : mapState._lightsAutomorphSubtlety,
    onAutomorphSubtlety: async (v) => {
      mapState._lightsAutomorphSubtlety = v;
      try { await ctx.actions.settingsSet({ lights_automorph_subtlety: v }); }
      catch (e) { ctx.toast("Could not save the Automorph subtlety: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Presets — a saved snapshot of the whole Showcase "look" bundle. The owner,
    // 2026-09-10: "we now have thousands of combinations in the mapping,
    // lights setup, we need to build a preset system." Each preset's
    // `values` uses the real setting keys directly (the same keys every
    // individual handler above already settingsSet's), so applying one is a
    // single settingsSet call; the mapState overrides are set alongside it
    // only so the UI reflects the change immediately, same reason every
    // individual onXxx handler above sets its own override.
    showcasePresets: Array.isArray(ctx.state.settings?.lights_showcase_presets)
      ? ctx.state.settings.lights_showcase_presets : [],
    // Whole House Presets — Set remembers real device state (on/off,
    // brightness, colour, fan speed) for every light and fan; Apply is one
    // scene.apply call, done from THIS frontend under the calling user's own
    // HA permissions, not a new server-side service-calling command. The bar
    // captures Set from the lights this map drew (lightsByEid) as they are at
    // the press (liveStates), changes one preset or look in the list as the
    // server holds it (presetCall only sends preset_save / preset_delete:
    // the answer returned, a refusal thrown) and says what it answered. An
    // answer carrying the settings is this page's from then on, and only that
    // draws the tab again (presetsStored): after a refusal the bar, the typed
    // name and its "Yes, replace it" stay as they are.
    wholeHousePresets: Array.isArray(ctx.state.settings?.whole_house_presets)
      ? ctx.state.settings.whole_house_presets : [],
    liveStates: ctx.liveStates || (() => ctx.hass?.states || {}),
    presetCall: (msg) => { const { type, ...rest } = msg; return ctx.actions.wsCall(type, rest); },
    presetsStored: (s) => { ctx.state.settings = s; ctx.actions.renderRooms(); },
    onWholeHouseApply: async (preset) => (ctx.hass ? applyWholeHouse(ctx.hass, preset) : null),
    // Vacation Mode (2026-09-21) — the "permanent option" in the
    // Whole House Presets list. Admin-only server-side (vacation_mode_
    // enabled requires admin — see ws_settings.py); a non-admin picking
    // this just gets the same error toast settingsSet already surfaces.
    // The banner itself (Disable + intensity slider) is built into the
    // shared card below, pinned dead-center of the screen, and shows only
    // on this tab and the sidebar Atlas panel — not panel.js's global
    // chrome ("I wanted the banner to show in the two atlas
    // screens").
    // A refusal is thrown to the bar, which says it.
    onVacationModeEnable: async () => {
      await ctx.actions.settingsSet({ vacation_mode_enabled: true });
      ctx.actions.renderRooms();
      return true;
    },
    vacationModeEnabled: !!ctx.state.settings?.vacation_mode_enabled,
    vacationModeResumed: !!ctx.state.settings?.vacation_mode_pattern_for,
    vacationOptions: vacationOptionsOf(ctx.state.settings),
    onVacationLights: async () => {
      try { return (await ctx.actions.callWS({ type: "padspan_ha/vacation_lights" }))?.lights || []; }
      catch (e) { return null; }
    },
    onVacationPreview: async () => {
      try { return await ctx.actions.callWS({ type: "padspan_ha/vacation_preview" }); }
      catch (e) { ctx.toast("Could not make the Vacation Mode preview: " + ctx.helpers.errorText(e), true); return null; }
    },
    vacationModeEnds: vacationEndsText(ctx.state.settings),
    onVacationOptions: async (patch) => {
      try { await ctx.actions.settingsSet(patch); return true; }
      catch (e) { ctx.toast("Could not save the Vacation Mode option: " + ctx.helpers.errorText(e), true); return false; }
    },
    vacationModeIntensity: Number.isFinite(Number(ctx.state.settings?.vacation_mode_intensity))
      ? Number(ctx.state.settings.vacation_mode_intensity) : 100,
    onVacationModeDisable: async () => {
      try { await ctx.actions.settingsSet({ vacation_mode_enabled: false }); }
      catch (e) { ctx.toast("Could not disable Vacation Mode: " + ctx.helpers.errorText(e), true); return false; }
      ctx.actions.renderRooms();
      return true;
    },
    onVacationModeIntensity: async (pct) => {
      try { await ctx.actions.settingsSet({ vacation_mode_intensity: pct }); }
      catch (e) { ctx.toast("Could not change the intensity: " + ctx.helpers.errorText(e), true); }
    },
    onApplyPreset: async (values) => {
      mapState._lightsShowcase = values.lights_showcase;
      mapState._lightsShowcaseTheme = values.lights_showcase_theme;
      mapState._lightsFitRooms = values.lights_fit_rooms;
      mapState._lightsIsolux = values.lights_isolux;
      mapState._lightsShowBeacons = values.lights_show_beacons;
      mapState._lightsHideDeviceCodes = values.lights_hide_device_codes;
      mapState._lightsHideUntouched = values.lights_hide_untouched;
      mapState._lightsAutomorph = values.lights_automorph_enabled;
      mapState._lightsAutomorphPct = values.lights_automorph_room_pct;
      mapState._lightsAutomorphHardness = values.lights_automorph_hardness;
      mapState._lightsAutomorphStyle = values.lights_automorph_style;
      mapState._lightsAutomorphSubtlety = values.lights_automorph_subtlety;
      // Layout & view (2026-09-12: "include more elements into this
      // feature") — the same three keys Save view writes. Optional: a look
      // saved before these existed carries none, and must not move the
      // camera. `view` is mapState._lightsView, which survives the re-render
      // below, so the sliders come back showing the preset's numbers.
      if (values.overview_iso_floor_gap !== undefined) view.floorGap = values.overview_iso_floor_gap;
      if (values.overview_iso_horiz_gap !== undefined) view.horizGap = values.overview_iso_horiz_gap;
      if (values.overview_iso_focus !== undefined) view.focusIdx = values.overview_iso_focus ?? 0;
      if (values.overview_iso_zoom !== undefined) view.zoom = values.overview_iso_zoom;
      // The bar says what the server answered: its answer returned, a refusal thrown.
      try { return await ctx.actions.settingsSet(values); }
      finally { ctx.actions.renderRooms(); }
    },
    // The look as this screen has it, for the bar's Save current (preset_save).
    lookValues: () => {
      // Read the SAME mapState override every sibling handler above treats
      // as the true current value (falling back to ctx.state.settings only
      // when no override is set yet) — never ctx.state.settings alone. That
      // only updates after its own settingsSet round-trip resolves, so
      // reading it directly could capture a stale pre-change value if Save
      // is clicked right after changing a control, before that trip lands
      // (found in review).
      return {
        lights_showcase: !!(mapState._lightsShowcase === undefined ? ctx.state.settings?.lights_showcase : mapState._lightsShowcase),
        lights_showcase_theme: (mapState._lightsShowcaseTheme === undefined ? ctx.state.settings?.lights_showcase_theme : mapState._lightsShowcaseTheme) || "classic",
        lights_fit_rooms: !!(mapState._lightsFitRooms === undefined ? ctx.state.settings?.lights_fit_rooms : mapState._lightsFitRooms),
        lights_isolux: !!(mapState._lightsIsolux === undefined ? ctx.state.settings?.lights_isolux : mapState._lightsIsolux),
        lights_show_beacons: !!(mapState._lightsShowBeacons === undefined ? ctx.state.settings?.lights_show_beacons : mapState._lightsShowBeacons),
        lights_hide_device_codes: !!(mapState._lightsHideDeviceCodes === undefined ? ctx.state.settings?.lights_hide_device_codes : mapState._lightsHideDeviceCodes),
        lights_hide_untouched: !!(mapState._lightsHideUntouched === undefined ? ctx.state.settings?.lights_hide_untouched : mapState._lightsHideUntouched),
        lights_automorph_enabled: !!(mapState._lightsAutomorph === undefined ? ctx.state.settings?.lights_automorph_enabled : mapState._lightsAutomorph),
        lights_automorph_room_pct: Number(mapState._lightsAutomorphPct === undefined ? ctx.state.settings?.lights_automorph_room_pct : mapState._lightsAutomorphPct) || 0,
        lights_automorph_hardness: Number(mapState._lightsAutomorphHardness === undefined ? ctx.state.settings?.lights_automorph_hardness : mapState._lightsAutomorphHardness) || 0,
        lights_automorph_style: (mapState._lightsAutomorphStyle === undefined ? ctx.state.settings?.lights_automorph_style : mapState._lightsAutomorphStyle) || "glow",
        lights_automorph_subtlety: Number(mapState._lightsAutomorphSubtlety === undefined ? ctx.state.settings?.lights_automorph_subtlety : mapState._lightsAutomorphSubtlety) || 0,
        // Layout & view — read from `view` (the live slider state), the same
        // source Save view reads, not ctx.state.settings, for the same
        // stale-round-trip reason as the overrides above.
        overview_iso_floor_gap: view.floorGap,
        overview_iso_horiz_gap: view.horizGap,
        overview_iso_focus:     view.focusIdx,
        overview_iso_zoom:      view.zoom,
      };
    },
    // Scene preview state is a view mode, deliberately NOT a setting: a
    // preview left armed in storage would repaint the map on every open.
    sceneName: mapState._lightsScene || null,
    sceneAngle: mapState._lightsSceneAngle || 0,
    onScene: (name) => { mapState._lightsScene = name; ctx.actions.renderRooms(); },
    onSceneAngle: (deg) => { mapState._lightsSceneAngle = deg; ctx.actions.renderRooms(); },
    onSceneApply: async (field) => {
      if (!ctx.hass || !field) return;
      const cols = sceneColours(ctx.state.model, floors, byRoom, lightsByEid, hiddenEids, field);
      // A light PadSpan runs keeps its remembered look: a scene colour would
      // only be put back by "put the look back" a moment later.
      let ok = 0, fail = 0, kept = 0;
      for (const c of cols) {
        if (isExactEntity(c.eid)) { kept++; continue; }
        try {
          await ctx.hass.callService("light", "turn_on",
            { entity_id: c.eid, rgb_color: c.rgb, transition: 1 });
          ok++;
        } catch (err) { fail++; }
      }
      ctx.toast((fail ? `Scene sent to ${ok} lights, ${fail} failed` : `Scene sent to ${ok} lights`)
        + (kept ? ` · ${kept} exact-look lights kept their look` : ""));
      setTimeout(() => ctx.actions.renderRooms(), 1400);
    },
    rippleArmed: !!mapState._rippleArmed,
    onRipple: (v) => { mapState._rippleArmed = v; ctx.actions.renderRooms(); },
    onRippleFire: (delays) => {
      mapState._rippleArmed = false;
      if (!ctx.hass) return;
      // A brightness pulse, on lights already on, capped so a hall of
      // fixtures cannot flood the bus. +25% out, back down 700ms later.
      let n = 0;
      for (const d of delays) {
        if (ctx.hass.states[d.eid]?.state !== "on") continue;
        if (++n > 60) break;
        setTimeout(() => {
          ctx.hass.callService("light", "turn_on",
            { entity_id: d.eid, brightness_step_pct: 25, transition: 0.2 }).catch(() => {});
          setTimeout(() => {
            ctx.hass.callService("light", "turn_on",
              { entity_id: d.eid, brightness_step_pct: -25, transition: 0.6 }).catch(() => {});
          }, 700);
        }, d.delayMs);
      }
      ctx.toast(n ? `Ripple — ${n} lights` : "Ripple: no lights are on");
      ctx.actions.renderRooms();
    },
    // A table row selects the light on the map (toggle lives in the inspector).
    // A light has no owning map to look up any more — it has a position in
    // metres, or it has none and clusters in its room.
    onRowClick: (l) => {
      // Same rule the map's own marker click already applies (wirePress in
      // lights_map.js): motion has nothing to toggle, so a tap opens its
      // activity history instead of the read-only refusal — a free-tier row
      // click went straight to toggle() and never got that treatment.
      if (l.isMotion) { openActivityCalendar(ctx.hass, l.entity_id); return; }
      if (!place && !design) { toggle(l.entity_id); return; }
      selectLightForPlacement(l);
    },
    // The code column's own click (buildLightsTable's onSelectForPlacement):
    // unlike onRowClick above, this ever bypasses the motion→activity-history
    // redirect. An already-placed motion sensor has no "Place" queue button
    // (that only appears with no position yet) and its row click always goes
    // to the activity calendar, so before this existed there was no way at
    // all to re-select one for map placement (2026-09-07).
    onSelectForPlacement: (l) => {
      if (!place && !design) { toggle(l.entity_id); return; }
      selectLightForPlacement(l);
    },
    onToggleHidden: async (eid) => {
      // Await the round-trip: settingsSet updates ctx.state.settings from the
      // response, and re-rendering before it lands would rebuild every row
      // against the pre-click set — the click would look ignored, and a
      // second toggle inside that window would overwrite the first.
      const next = new Set(hiddenEids);
      if (next.has(eid)) next.delete(eid); else next.add(eid);
      try { await ctx.actions.settingsSet({ lights_hidden: [...next] }); }
      catch (e) { ctx.toast("Could not save hidden lights: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    },
    // Pro or Advanced smart lighting (typeOk): force a light's class when
    // detection got it wrong. Absent otherwise, so the shared table renders
    // no control there at all.
    onTypeOverride: typeOk ? async (eid, kind) => {
      const next = { ...typeOverrides };
      if (!kind || kind === "auto") delete next[eid]; else next[eid] = kind;
      try { await ctx.actions.settingsSet({ light_type_overrides: next }); }
      catch (e) { ctx.toast("Could not save the type override: " + ctx.helpers.errorText(e), true); }
      ctx.actions.renderRooms();
    } : null,
    // "Revert to untouched" (2026-09-06) — clears exactly what
    // lightIsTouched checks for size/rotation/colour, staged into the SAME
    // draft-then-Save flow every other placement edit already goes
    // through, so it is reviewable and undoable via the existing unsaved-
    // changes bar rather than a silent, separate write. Position is kept —
    // "touched" was never about where a fixture is, only how it looks.
    onRevertUntouched: async (eid) => {
      const draft = mapState._lightsDraftM || (mapState._lightsDraftM = {});
      const cur = draft[eid] || ((ctx.state.model || {}).light_positions_m || {})[eid];
      if (cur && Number.isFinite(Number(cur.x_m)) && Number.isFinite(Number(cur.y_m))) {
        draft[eid] = {
          x_m: cur.x_m, y_m: cur.y_m, floor_id: cur.floor_id,
          color: "#fbbf24", rotation: 0, width_cm: 0, height_cm: 0,
          margin_cm: cur.margin_cm,
          label: cur.label || (lightsByEid[eid] ? lightsByEid[eid].friendly_name : eid),
          source: "manual",
        };
      }
      if (typeOk && typeOverrides[eid]) {
        const next = { ...typeOverrides };
        delete next[eid];
        try { await ctx.actions.settingsSet({ light_type_overrides: next }); }
        catch (e) { ctx.toast("Could not clear the type override: " + ctx.helpers.errorText(e), true); }
      }
      ctx.actions.renderRooms();
    },
    typeOverrides,
    afterAssign: () => {
      const st = ctx.state._lightsRegStore;
      if (st.reg) st.reg.ts = 0;   // background refresh, keep serving current copy
      ctx.actions.renderRooms();
    },
    // The index's own filter + sort — same as the sidebar's, independent
    // of the map's layer chips.
    tableClassFilter: mapState._tableClassFilter || "all",
    onTableClassFilter: (cls) => { mapState._tableClassFilter = cls; ctx.actions.renderRooms(); },
    tableSort: mapState._tableSort || null,
    onTableSort: (next) => { mapState._tableSort = next; ctx.actions.renderRooms(); },
    tableHealthFilter: !!mapState._tableHealthFilter,
    onTableHealthFilter: (on) => { mapState._tableHealthFilter = on; ctx.actions.renderRooms(); },
    floodLatches: (ctx.state.settings && ctx.state.settings.flood_latches) || {},
    onFloodReset: (eid) => {
      ctx.actions.wsCall("padspan_ha/flood_reset", { entity_id: eid })
        .then(() => ctx.actions.renderRooms())
        .catch((e) => ctx.toast("Could not reset: " + ctx.helpers.errorText(e), true));
    },
    onNotLeakSensor: ctx.hass?.user?.is_admin ? (eid) => markNotLeakSensor(ctx, eid) : null,
  };
  const mapCardEl = buildLightsMapCard(host);
  // Mapping → Furnish (P2): the same card, its 3D house in the Furnish tool;
  // the light-placement tools are this tab's, not Furnish's.
  if (furnish) {
    // Add data via plans (experimental): the vetting map lives in the 3D editor, so with no 3D on
    // this device (no WebGL, too slow) its list opens here. Same gates as the Plans tool (lights_map.js).
    const S = ctx.state.settings || {};
    const plansList = S.ai_plans_enabled === true && ctx.state.dataMode === "live" && ctx.hass?.user?.is_admin !== false
      && String(S.atlas_3d_ai_task_entity || "").startsWith("ai_task.") && !!la3dCannotHere();
    const plansBox = plansList ? (mapState._plansListBox || (mapState._plansListBox = el("div", {}))) : null;
    const plansBtn = plansList ? el("button", { class: "btn inline", style: "margin-left:6px", title: "This device shows no 3D view, so the AI's finds from your plans open as a list", onclick: async () => {
      if (mapState._plansList) { mapState._plansList.dispose(); mapState._plansList = null; return; }
      try {
        mapState._plansList = await la3dPlansList(plansBox, { floors: ctx.state.model?.floors || [], toast: (t, bad) => ctx.toast(t, bad), openAtlasRoom, go: plansGo,
          callWS: (msg) => { const { type, ...rest } = msg || {}; return ctx.actions.wsCall(type, rest); } });
      } catch (e) { ctx.toast(ctx.helpers.errorText(e), true); }
    } }, "Add data via plans (experimental)") : null;
    return el("div", {}, [
      el("div", { class: "card", style: "padding:10px 12px;margin-bottom:12px;font-size:13px;line-height:1.5" }, [
        "Furnish Live Aboard: Build adds a piece; drag it into place. Floor ▲ / ▼ moves it to another floor, and Height in room raises it onto a table, a shelf or a wall. Nothing is kept until Save. ",
        ctx.helpers.helpBtn ? ctx.helpers.helpBtn("aboard_3d") : null, plansBtn]),
      plansBox, mapCardEl]);
  }
  // The drafting grid on the stage says "editing" without a word.
  if (place && !preview) { const stage = mapCardEl.querySelector(".lv-stage"); if (stage) stage.classList.add("editing"); }
  // Layout v2 (2026-09-21, "get it done"): on a wide enough monitor
  // the map, the inspector and the device table sit in COLUMNS instead of
  // stacking — the actual "stack more in a row so less scrolling is
  // needed" ask, not just the toolbar/fold work already shipped. Measured
  // against the WRAPPER's own width (ResizeObserver), same reasoning as
  // the map's own fit-to-screen sizing: the HA sidebar and this panel's
  // own width, not the monitor's resolution, decide what fits.
  const cols = host.layoutV2 ? el("div", { class: "lv-atlascols" }) : wrap;
  if (host.layoutV2) {
    wrap.appendChild(cols);
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver((entries) => {
        const w = entries[0].contentRect.width;
        // layoutTierFor is destructured from lights_map.js at the top of
        // this module — there is no namespace object bound here (the test
        // files and lights_panel.js use one; this file never did). From
        // the day layout v2 shipped (2026-09-21) this called it through
        // that nonexistent namespace, so the observer threw on every
        // resize and the column layout never engaged. Caught live in the
        // 2026-09-23 head-to-toe 2D map review as an uncaught
        // ReferenceError on Atlas; tests/test_maps_no_unbound_namespace.py
        // guards the whole class now.
        const tier = layoutTierFor(w);
        cols.classList.toggle("lv-cols-2", tier === "wide");
        cols.classList.toggle("lv-cols-3", tier === "ultra");
      }).observe(cols);
    }
  }
  cols.appendChild(mapCardEl);

  // Heights for Live Aboard (views/atlas_heights.js): the inspector's Height
  // row and the Heights list, only while Live Aboard is on at Pro.
  const HT = paid && !preview && _heightsOn(ctx) ? _heightsTool(ctx) : null;
  const heightRows = mapState._heightRows = HT ? HT.rowsOf({ model: ctx.state.model, draft: mapState._lightsDraftM, lightsByEid, floors,
                                      file: _heightsFile(ctx, mapState), shapes: shapeOverrides }) : null;

  // ── Selected-light inspector — the build tools for one light ────────────
  const sel = (place || design) && !preview ? mapState._selLight : null;
  if (sel && lightsByEid[sel.eid]) {
    const l = lightsByEid[sel.eid];
    // The light's placement, from the fabric: the unsaved draft first, then
    // what is committed. This was left as `sel.mapId ? [].find(...) : null`
    // when light positions stopped living on maps — always null, so the whole
    // block behind it (colour, width, length, rotation, Auto position) never
    // rendered for ANY light and only the Shape chooser survived.
    // Without placement (Advanced smart lighting alone) no entry: the Shape chooser only.
    const entry = !place ? null : (mapState._lightsDraftM || {})[sel.eid]
      || ((ctx.state.model || {}).light_positions_m || {})[sel.eid]
      || null;
    // lv-atlascol-inspector: layout v2's ultrawide 3rd column (map | table |
    // inspector) targets this specifically — insp shares .lv-tablecard with
    // the device table itself, so class alone can't tell them apart.
    const insp = el("div", { class: "card lv-tablecard lv-atlascol-inspector", style: "display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:10px 12px;margin-bottom:12px" });
    insp.appendChild(el("div", { class: "lv-tbl-title", style: "min-width:140px" },
      `${l.code} · ${l.friendly_name}`));
    if (l.isWled) insp.appendChild(el("span", { class: "lv-chip violet" }, "WLED"));
    if (l.isPartition) insp.appendChild(el("span", { class: "lv-chip blue" }, "PARTITION"));
    // Provenance: an accepted room-centre guess is APPROXIMATE until moved.
    if (entry && entry.source === "auto") insp.appendChild(el("span", { class: "lv-chip", style: "color:#fde68a;border:1px solid rgba(251,191,36,.45);background:rgba(251,191,36,.1)", title: "Placed at its room's centre by Accept room centres — drag it to where it really is" }, "APPROXIMATE"));
    // Several selected: this light's look can be copied to all of them.
    if (paid && selSet.size > 1 && entry) insp.appendChild(el("button", {
      class: "lv-act", title: "Copy this light's colour, size, rotation and margin to every selected light",
      onclick: () => {
        const others = [...selSet].filter(e => e !== sel.eid);
        _pushUndo(mapState, others);
        const draft = mapState._lightsDraftM || (mapState._lightsDraftM = {});
        let n = 0;
        for (const e of others) {
          const cur = draft[e] || ((ctx.state.model?.light_positions_m || {})[e] ? { ...(ctx.state.model.light_positions_m[e]) } : null);
          if (!cur) continue;   // an unplaced light has no entry to carry a look
          cur.color = entry.color; cur.width_cm = entry.width_cm; cur.height_cm = entry.height_cm;
          cur.rotation = entry.rotation; cur.margin_cm = entry.margin_cm;
          draft[e] = cur; n++;
        }
        ctx.toast(n ? `Look applied to ${n}` : "No placed lights in the selection to apply it to");
        ctx.actions.renderRooms();
      },
    }, `⎘ Apply look to ${selSet.size - 1} selected`));

    // A lock's "on" is "locked" — its state is never the string "on" (found
    // in the Phase 2a registry audit, 2026-09-19: this button always read a
    // locked lock as "Off" and offered "Turn On").
    const on = l.isLock ? l.state === "locked" : l.state === "on";
    // A read-only class (motion, door/window, temperature, humidity, air
    // quality, flood) has nothing to switch — the button only ever produced
    // the read-only toast.
    if (isControllable(l)) insp.appendChild(el("button", {
      class: `lv-onoff ${on ? "on" : "off"}`,
      onclick: () => toggle(l.entity_id),
    }, l.isLock ? (on ? "Unlock" : "Lock") : (on ? "Turn Off" : "Turn On")));

    // Fixture shape — derived from the entity by default; this is the override.
    // Stored per entity_id (not per pin) so it works for every light, whether
    // it has been placed or is still auto-clustered in its room. Hidden for
    // a fixed-glyph class (motion/flood/temp/humidity/air/lock — DEVICE_
    // CLASSES.fixedGlyph): those have "no size/rotation/colour of its own to
    // edit" by design, and the control offered one anyway with no effect —
    // ws_settings.py silently dropped the save for any non-light.* key until
    // fixed the same day (Phase 2a registry audit, 2026-09-19). The light design
    // tools' gate (`design`: Bright, Pro or the Advanced smart lighting add-on),
    // not `paid`: the fixture shapes are the add-on's, and this is the one place
    // light_shapes is saved (review, 2026-11-25).
    if (design && !hasFixedGlyph(l)) {
      const current = shapeOverrides[l.entity_id] || "auto";
      const derived = LIGHT_SHAPES.find(([k]) => k === deriveLightShape(l));
      const shapeLbl = el("label", { class: "lv-field" }, "Shape");
      const shapeSel = document.createElement("select");
      shapeSel.className = "lv-select";
      for (const [kind, label] of LIGHT_SHAPES) {
        const o = document.createElement("option");
        o.value = kind;
        o.textContent = kind === "auto" && derived ? `Auto — ${derived[1]}` : label;
        if (kind === current) o.selected = true;
        shapeSel.appendChild(o);
      }
      shapeSel.addEventListener("change", async () => {
        const next = { ...shapeOverrides };
        if (shapeSel.value === "auto") delete next[l.entity_id];
        else next[l.entity_id] = shapeSel.value;
        shapeSel.disabled = true;
        try { await ctx.actions.settingsSet({ light_shapes: next }); }
        catch (e) { ctx.toast("Could not save shape: " + ctx.helpers.errorText(e), true); }
        ctx.actions.renderRooms();
      });
      shapeLbl.appendChild(shapeSel);
      insp.appendChild(shapeLbl);
    }

    if (entry) {
      const colorLbl = el("label", { class: "lv-field" }, "Hex colour");
      const colorInput = document.createElement("input");
      colorInput.type = "color";
      colorInput.value = entry.color || "#fbbf24";
      colorInput.className = "lv-swatch";
      colorInput.addEventListener("change", () => {
        _pushUndo(mapState, [sel.eid]);
        const draft = mapState._lightsDraftM || (mapState._lightsDraftM = {});
        const cur = draft[sel.eid] || { ...((ctx.state.model?.light_positions_m || {})[sel.eid] || {}) };
        cur.color = colorInput.value;
        draft[sel.eid] = cur;
        ctx.actions.renderRooms();
      });
      colorLbl.appendChild(colorInput);
      if (paid) insp.appendChild(colorLbl);

      // ── Physical size + rotation ─────────────────────────────────────────
      // Real-world centimetres and degrees, stored in the fabric alongside the
      // position. These fields existed in the schema and the save command from
      // the start; there was simply no way to set them and nothing drew them.
      const editEntry = (mutate) => {
        _pushUndo(mapState, [sel.eid]);
        const draft = mapState._lightsDraftM || (mapState._lightsDraftM = {});
        const cur = draft[sel.eid] || { ...((ctx.state.model?.light_positions_m || {})[sel.eid] || {}) };
        mutate(cur);
        draft[sel.eid] = cur;
        ctx.actions.renderRooms();
      };
      const numBox = (labelText, key, min, max, step, suffix, dflt = 0) => {
        const lbl = el("label", { class: "lv-field" }, labelText);
        const inp = document.createElement("input");
        inp.type = "number";
        inp.min = String(min); inp.max = String(max); inp.step = String(step);
        // dflt is what an UNSET field shows — must match the renderer's own
        // fallback (perimeterSvg defaults margin_cm to 15) or the box would
        // show 0 while the map draws 15, and a save would then silently
        // change what a light without an opinion had been drawing as.
        inp.value = String(entry[key] === undefined || entry[key] === null ? dflt : Number(entry[key]) || 0);
        inp.className = "lv-num";
        inp.addEventListener("change", () => {
          const v = Math.max(min, Math.min(max, parseFloat(inp.value) || 0));
          inp.value = String(v);
          editEntry(c => { c[key] = v; });
        });
        lbl.appendChild(inp);
        if (suffix) lbl.appendChild(el("span", { style: "font-size:11px;color:rgba(226,240,232,.4)" }, suffix));
        return lbl;
      };
      if (!sizeOk) {
        // Its size, rotation and margin are the lighting tier's (_isPro) or Advanced smart lighting's: with placement
        // alone, none.
      } else if (l.shape === "perimeter") {
        // A perimeter light has no width/length/rotation of its own — its
        // extent IS the room it sits in. Margin is its only shape control:
        // how far the traced line sits inside the room's own walls.
        // The shown default has to match what an UNSET margin actually
        // renders as (defaultPerimeterMarginM, iso_lights.js) — scale-aware,
        // not a flat number, since a fixed cm value is invisible on a big
        // house and oversized on a small room. Its own fabricFrame call
        // (not the build tab's) because this inspector has no other reason
        // to compute one; a mismatched gap/spacing slider only skews the
        // PLACEHOLDER shown before anyone types a real value, never what
        // actually gets saved.
        const _dfltMarginCm = Math.round(defaultPerimeterMarginM(fabricFrame(ctx.state.model, floors, 150, 0)) * 100);
        insp.appendChild(numBox("Margin", "margin_cm", 0, 500, 1, "cm", _dfltMarginCm));
        insp.appendChild(el("span", { class: "lv-hint" },
          "inset from the room's walls · 0 = right on the wall line"));
      } else {
        insp.appendChild(numBox("Width", "width_cm", 0, 2000, 1, "cm"));
        insp.appendChild(numBox("Length", "height_cm", 0, 2000, 1, "cm"));
        insp.appendChild(numBox("Rotate", "rotation", -180, 180, 5, "°"));
        insp.appendChild(el("span", { class: "lv-hint" },
          "0 = default marker size"));
      }
      // How high it is, for Live Aboard: on this same record.
      const hRow = heightRows && heightRows.find((r) => r.eid === sel.eid);
      if (hRow) insp.appendChild(HT.heightRow(el, hRow, (z) => _setHeights(ctx, mapState, heightRows, [sel.eid], () => z)));

      // A height lives only beside its placement (fabric_store), so Auto
      // position takes a saved one with it: said on the button and after.
      const zGone = ((ctx.state.model?.light_positions_m || {})[sel.eid] || {}).z_m;
      const zWords = typeof zGone === "number" ? `its height for Live Aboard (${zGone.toFixed(2)} m)` : null;
      insp.appendChild(el("button", {
        class: "lv-act",
        title: zWords ? `Back to automatic placement in its room; ${zWords} is cleared too` : null,
        onclick: async () => {
          // Un-place it: back to automatic clustering in its room.
          delete (mapState._lightsDraftM || {})[sel.eid];
          try {
            await ctx.actions.wsCall("padspan_ha/fabric_light_remove", { entity_id: sel.eid });
            await ctx.actions.modelRefresh();
            if (zWords) ctx.toast(`Back to auto position; ${zWords} was cleared too`);
          } catch (err) { ctx.toast("Failed: " + ctx.helpers.errorText(err), true); }
          mapState._selLight = { eid: sel.eid, mapId: null };
          ctx.actions.renderRooms();
        },
      }, "↺ Auto position"));
    } else if (!place) {
      insp.appendChild(el("span", { class: "lv-hint" },
        "Clustered in its room. Placing it where it really is, with its size and angle, needs PadSpan Pro."));
    } else {
      // An outdoor room (shed, garden) is not on the floor stack, so there is
      // no clustered hex to drag — the pin is the way on, same as no room.
      const _roomFid = ((ctx.state.model?.room_geometry_m || {})[l.area_name] || {}).floor_id;
      const _indoorRoom = !!(l.area_name && _roomFid && !isOutdoorFloorId(_roomFid));
      insp.appendChild(el("span", { class: "lv-hint" },
        _indoorRoom
          ? "Auto-clustered in its room — drag its hex to place it at its exact spot."
          : (l.area_name && _roomFid
              ? `Its room (${l.area_name}) is outdoors, which the floor stack doesn't draw — drag the pulsing pin (bottom-right of the map) onto the floor it sits beside, just outside the room.`
              : "Not on the map — drag the pulsing pin (bottom-right of the map) onto a floor to place it directly, or assign it a room in the index below.")));
    }
    insp.appendChild(el("button", { class: "lv-act", onclick: () => {
      mapState._selLight = null; ctx.actions.renderRooms();
    } }, "Deselect"));
    cols.appendChild(insp);
  }

  // Every placed device's height, for Live Aboard, over the light index.
  if (heightRows) {
    const hs = mapState._heightsUi || (mapState._heightsUi = { open: false, floor: "all", onlyDefault: false, sort: "name", dir: 1, sel: [] });
    cols.appendChild(HT.heightsCard(el, hs, heightRows, {
      change: () => ctx.actions.renderRooms(),
      set: (eids, zOf) => _setHeights(ctx, mapState, heightRows, eids, zOf),
      pick: (eid) => { mapState._selLight = { eid, mapId: null }; ctx.actions.renderRooms(); },
      mapSel: [...selSet],
    }));
  }

  // ── The shared light index table (brings its own card) ──────────────────
  const tableEl = buildLightsTable(host, lights);
  tableEl.classList.add("lv-atlascol-table");
  cols.appendChild(tableEl);
  mapState._focusRow = null;   // the scroll-into-view is a one-shot
  mapState._locateEid = null;  // the locate ring is a one-shot too

  const tourCard = _lightsTourCard(ctx, wrap, paid, place);
  if (tourCard) wrap.appendChild(tourCard);

  return wrap;
}

// Rooms drawn over each other, by name (2026-11-18): the
// report counted them and nobody was told which. Edit and Layout ask the server's one check (padspan_ha/rooms_overlap,
// setup_checks.overlapping_pairs) about the outlines on screen, drafts included ({room: [[x, y], ...]}, metres, one
// floor); asked again only when they change, the lines filled in when it answers. Empty while there is nothing to say.
function _overlapNote(ctx, roomsM, hint) {
  const { el } = ctx.helpers;
  const box = el("div", { "data-room-overlap": "" });
  if (Object.keys(roomsM).length < 2) return box;
  const ms = ctx.state.maps, key = JSON.stringify(roomsM);
  const fill = (b, pairs) => {
    if (!pairs.length) return;
    b.setAttribute("style", "margin-top:8px;padding:6px 10px;border-radius:6px;background:#2a1a0a;border:1px solid #d97706;font-size:12px;color:#fbbf24;line-height:1.5");
    for (const [a, c] of pairs) b.appendChild(el("div", {}, t("{a} and {b} overlap, so the walls between them can't be drawn.", { a, b: c })));
    b.appendChild(el("div", { style: "color:#94a3b8" }, hint));
  };
  let ask = ms._overlapAsk;
  if (!ask || ask.key !== key) {
    const mine = ask = ms._overlapAsk = { key, pairs: null, boxes: [] };
    Promise.resolve().then(() => ctx.actions.wsCall("padspan_ha/rooms_overlap", { rooms: roomsM }))
      .then((r) => (Array.isArray(r && r.pairs) ? r.pairs : []), () => [])
      .then((pairs) => { mine.pairs = pairs; for (const b of mine.boxes.splice(0)) fill(b, pairs); });
  }
  if (ask.pairs) fill(box, ask.pairs); else ask.boxes.push(box);
  return box;
}

// i18n part: stack
// ─── Rooms tab — the fabric room-shape editor ─────────────────────────────
// Edits the FabricStore's per-floor room geometry DIRECTLY, in metres. The
// uploaded photo is never involved: a floor is built from its maps exactly
// once ("Build floor from maps"), and from then on every fix is a drag in
// real space saved via padspan_ha/fabric_correct_room. Deliberately NOT
// Pro-gated — room shapes are the positioning ground truth, and correcting
// them is data integrity, not a styling feature.

// A room's corners with one added halfway along edge i (from corner i to the
// next), and with corner i taken away (a room keeps three at least). Both edit
// the open draft only: Save keeps them, Discard takes them back, as a dragged
// corner (2026-11-10: rooms from plans are cleaned up here too).
export function _roomCornerAdd(points, i) {
  const n = points.length, a = points[i], b = points[(i + 1) % n];
  const mid = [Math.round((a[0] + b[0]) / 2 * 1000) / 1000, Math.round((a[1] + b[1]) / 2 * 1000) / 1000];
  return [...points.slice(0, i + 1), mid, ...points.slice(i + 1)];
}
export function _roomCornerDrop(points, i) {
  return points.length > 3 ? points.filter((_, k) => k !== i) : points;
}
// Both on a draft room g, which also keeps which saved corner each corner is (g._was: null for one added since;
// false once the outline was replaced), so Save can tell which wall a Live Aboard door was on (_carryOpenings).
const _wasOf = (g) => (g._was === false ? false : Array.isArray(g._was) ? g._was : g.points_m.map((_, k) => k));
export function _roomCornerAddIn(g, i) {
  const w = _wasOf(g);
  g.points_m = _roomCornerAdd(g.points_m, i);
  g._was = w && [...w.slice(0, i + 1), null, ...w.slice(i + 1)];
}
export function _roomCornerDropIn(g, i) {
  if (g.points_m.length <= 3) return;
  const w = _wasOf(g);
  g.points_m = _roomCornerDrop(g.points_m, i);
  g._was = w && w.filter((_, k) => k !== i);
}
// Which selected rooms can merge into one: two or more outlined rooms, none
// with unsaved changes (the merge is saved at once, from the stored shapes).
export function _roomsMergeable(sel, draft, changed) {
  const rooms = [...sel];
  if (rooms.length < 2) return { ok: false, why: t("Select two or more rooms (Shift-click) to merge them.") };
  if (rooms.some(r => !draft[r] || draft[r].type === "circle")) return { ok: false, why: t("Only outlined rooms merge; a circle can't.") };
  if (rooms.some(r => changed(r))) return { ok: false, why: t("Save or discard your changes to these rooms first.") };
  return { ok: true, why: "" };
}
// A merge saved: into the open draft only, as Delete does, so the other unsaved
// edits stay. The rooms deleted leave it; the kept one takes the merged outline.
export function _roomsAfterMerge(draft, orig, keep, others, res) {
  const gone = Array.isArray(res && res.removed) ? res.removed : others;
  for (const m of [draft, orig]) {
    if (!m) continue;
    for (const r of gone) delete m[r];
    if (res && Array.isArray(res.points_m) && m[keep]) { m[keep] = { ...m[keep], type: "poly", points_m: JSON.parse(JSON.stringify(res.points_m)) }; delete m[keep]._was; }
  }
}
// Save corrections: the doors, windows and doorways drawn in Live Aboard on the walls of the rooms it just wrote go
// with them (2026-11-19), while Live Aboard is on at Pro (its file is not even read otherwise). No new field in the
// 3D file (the owner's): the 3D rules work out which wall each is on from the outlines before and after
// (lights_map.js la3dCarryOpenings, the one way Mapping reaches them). Read from the file at Save, written in the same
// Save by house3d_edit (Edit's own save and checks), never removed: one that can't follow, or a write refused, stays
// where it is and is counted. {text: the words for Save's message ("" when none moved or stayed), bad: a read or write failed}.
const _OPENING_WORDS = { door: (n) => tn(n, "1 door", "{n} doors"), window: (n) => tn(n, "1 window", "{n} windows"), doorway: (n) => tn(n, "1 doorway", "{n} doorways") };
function _openingWords(list) {
  const n = {};
  for (const o of list) n[o.kind] = (n[o.kind] || 0) + 1;
  const parts = Object.keys(_OPENING_WORDS).filter(k => n[k]).map(k => _OPENING_WORDS[k](n[k]));
  return parts.length > 1 ? t("{list} and {last}", { list: parts.slice(0, -1).join(", "), last: parts[parts.length - 1] }) : parts[0] || "";
}
export async function _carryOpenings(ctx, floorId, before, after) {
  const said = (err) => String((err && err.message) || err).replace(/\.$/, "");
  let res;
  try {
    res = await la3dCarryOpenings(await ctx.actions.wsCall("padspan_ha/house3d_get"), floorId, before, after);
  } catch (err) {
    return { text: t("Live Aboard's doors and windows on these rooms weren't checked ({why}), so they stay where they were.", { why: said(err) }), bad: true };
  }
  let moved = Object.keys(res.moved).map(id => ({ id, kind: res.moved[id].kind }));
  const left = res.left.slice();
  if (moved.length) {
    try {
      if (!res.writable) throw new Error(t("Live Aboard's file was saved by a newer PadSpan"));
      await ctx.actions.wsCall("padspan_ha/house3d_edit", { openings: res.moved });
      // Every screen showing the 3D file reads it again (as Settings' Remove all furniture does).
      try { window.dispatchEvent(new Event("padspan-ha-house3d-changed")); } catch (_) { /* none open */ }
    } catch (err) {
      left.push(...moved.map(o => ({ ...o, why: said(err) })));
      moved = [];
    }
  }
  const WHY = { shared: (one) => one ? t("a room that didn't move the same way shares its wall") : t("a room that didn't move the same way shares their walls"),
                wall: (one) => one ? t("its wall is gone or too short now") : t("their walls are gone or too short now") };
  const out = moved.length ? [tn(moved.length, "{what} in Live Aboard moved with its room.", "{what} in Live Aboard moved with their rooms.", { what: _openingWords(moved) })] : [];
  // A refused write first; then those to check in Edit, so "Check them" follows them.
  for (const why of [...new Set(left.map(o => o.why))].sort((a, b) => !!WHY[a] - !!WHY[b])) {
    const these = left.filter(o => o.why === why), one = these.length === 1;
    out.push(tn(these.length, "{what} in Live Aboard was left where it was: {why}.", "{what} in Live Aboard were left where they were: {why}.", { what: _openingWords(these), why: WHY[why] ? WHY[why](one) : why }));
  }
  const fix = left.filter(o => WHY[o.why]).length;
  if (fix) out.push(tn(fix, "Check it in Live Aboard's Edit.", "Check them in Live Aboard's Edit."));
  return { text: out.join(" "), bad: left.some(o => !WHY[o.why]) };
}

// Connected-component count over room bounding boxes (gap ≤ gapM = same
// cluster). Mirrors the backend's _cluster_count so the readout here and the
// Health tab's coherence check always agree.
function _roomClusterCount(geoms, gapM = 1.0) {
  const boxes = [];
  for (const [, g] of geoms) {
    if (g.type === "poly" && Array.isArray(g.points_m) && g.points_m.length >= 3) {
      const xs = g.points_m.map(p => p[0]), ys = g.points_m.map(p => p[1]);
      boxes.push([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
    } else if (g.type === "circle") {
      const r = g.r_m || 0.1;
      boxes.push([(g.cx_m||0)-r, (g.cy_m||0)-r, (g.cx_m||0)+r, (g.cy_m||0)+r]);
    }
  }
  const n = boxes.length;
  if (!n) return 0;
  const parent = Array.from({length: n}, (_, i) => i);
  const find = (i) => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const h = gapM / 2;
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
    const a = boxes[i], b = boxes[j];
    if (a[0]-h <= b[2]+h && b[0]-h <= a[2]+h && a[1]-h <= b[3]+h && b[1]-h <= a[3]+h) parent[find(i)] = find(j);
  }
  return new Set(Array.from({length: n}, (_, i) => find(i))).size;
}

// Centroid of a room_geometry_m entry in world metres — vertex average for a
// polygon (fine for the Rooms tab's own label placement; not area-weighted),
// the stored centre directly for a circle.
function _geomCentroid(g) {
  if (g.type === "poly") {
    const n = g.points_m.length;
    return [g.points_m.reduce((s,p)=>s+p[0],0)/n, g.points_m.reduce((s,p)=>s+p[1],0)/n];
  }
  return [g.cx_m || 0, g.cy_m || 0];
}
// How far (x, y) is from a room_geometry_m entry's outline, in metres.
function _geomOutlineDist(g, x, y) {
  if (g && g.type === "circle") return Math.abs(Math.hypot(x - (g.cx_m || 0), y - (g.cy_m || 0)) - (g.r_m || 0));
  const P = (g && g.points_m) || [];
  let best = Infinity;
  for (let i = 0; i < P.length; i++) {
    const a = P[i], b = P[(i + 1) % P.length], dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
    const t = L2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L2)) : 0;
    best = Math.min(best, Math.hypot(x - a[0] - dx * t, y - a[1] - dy * t));
  }
  return best;
}
/** The walls a rigid room move carries (2026-10-23): every barrier of the
 *  floor drawn on a moved room's outline (an Open (Loft) edge, a door), all
 *  its corners within 0.15 m of it, but not one that also runs along a room
 *  left in place (a wall the two share stays). [{ i, pts }]: its index in
 *  the draft and its corners before the move. */
function _barriersOnRooms(barDraft, moved, others) {
  const on = (G, p, tol) => G.some(g => _geomOutlineDist(g, p[0], p[1]) <= tol);
  return barDraft.map((b, i) => ({ b, i })).filter(({ b }) => (b.points_m || []).length >= 2
      && b.points_m.every(p => on(moved, p, 0.15)) && !b.points_m.every(p => on(others, p, 0.4)))
    .map(({ b, i }) => ({ i, pts: b.points_m.map(p => [p[0], p[1]]) }));
}

// BLE-vs-motion/occupancy fusion badge for one occupancy_estimate room entry
// (gap #14, best-in-class roadmap). `r.agreement` is computed server-side
// (ws_occupancy.py) from evidence already gathered for the Occupancy tab;
// this only decides how to draw it. "sensor_only" never appears without
// SOME sensor being on/recently-motion, so it is real disagreement worth a
// distinct colour, not a null state.
function _occupancyBadge(r) {
  const count = (r.people || []).length + (r.phones || 0);
  const sensors = [r.occupancy ? t("occupancy sensor") : null, r.motion ? t("motion") : null].filter(Boolean).join(" + ") || t("none");
  const who = (r.people || []).join(", ") || (r.phones ? tn(r.phones, "1 unclaimed phone", "{n} unclaimed phones") : t("nobody"));
  if (r.agreement === "agree") {
    return { icon: "✓", color: "#52b788", count,
      title: t("BLE and sensors agree — {who}; sensors: {sensors}", { who, sensors }) };
  }
  if (r.agreement === "sensor_only") {
    return { icon: "📡", color: "#60a5fa", count: 0,
      title: t("Sensor says occupied ({sensors}) but BLE placed nobody here", { sensors }) };
  }
  return { icon: "📶", color: "#f59e0b", count,
    title: t("BLE places {who} here, but no occupancy/motion sensor confirms it", { who }) };
}

// Vertex-wise blend of the layouts the user trusts. Rooms present in several
// sets are averaged point-by-point (valid because every candidate descends
// from the SAME photo tracings, so vertex order corresponds); a room whose
// structure differs (edited vertex count, poly vs circle) falls back to the
// first — highest-priority — set that has it.
function _blendLayouts(sets) {
  const avg = (vals) => Math.round(vals.reduce((s, v) => s + v, 0) / vals.length * 1000) / 1000;
  const names = new Set();
  sets.forEach(s => Object.keys(s).forEach(n => names.add(n)));
  const out = {};
  for (const name of names) {
    const present = sets.map(s => s[name]).filter(Boolean);
    const first = present[0];
    if (present.length === 1) { out[name] = JSON.parse(JSON.stringify(first)); continue; }
    if (first.type === "circle" && present.every(g => g.type === "circle")) {
      out[name] = { type: "circle",
        cx_m: avg(present.map(g => g.cx_m)), cy_m: avg(present.map(g => g.cy_m)),
        r_m: avg(present.map(g => g.r_m)) };
    } else if (first.type === "poly" && present.every(g => g.type === "poly"
        && Array.isArray(g.points_m) && g.points_m.length === first.points_m.length)) {
      out[name] = { type: "poly", points_m: first.points_m.map((_, i) =>
        [avg(present.map(g => g.points_m[i][0])), avg(present.map(g => g.points_m[i][1]))]) };
    } else {
      out[name] = JSON.parse(JSON.stringify(first));
    }
  }
  return out;
}

// A map's frac->metre placement as an SVG matrix(a b c d e f), READ OFF
// mapFracToMetres — the function every pin converts through — rather than
// re-derived from the fields. The picture and the pins cannot then disagree
// about where the map is, and this file grows no fourth copy of
//
//   metres = origin + R(rho) . [[Sx, -Sy*sin(sigma)], [0, Sy*cos(sigma)]] . frac
//
// x/y/width/height + rotate() is FOUR degrees of freedom and the record has
// six: a sheared or mirrored placement drew square, in the one panel whose
// job is to show two placements disagreeing.
function _mapAffineM(t) {
  const o = mapFracToMetres(t, 0, 0);
  const ex = mapFracToMetres(t, 1, 0);
  const ey = mapFracToMetres(t, 0, 1);
  if (!o || !ex || !ey) return null;
  return [ex[0] - o[0], ex[1] - o[1], ey[0] - o[0], ey[1] - o[1], o[0], o[1]];
}

// A map's full-image footprint in metres — the visual aid for comparing where
// the system puts a photo vs where the stack alignment puts it.
function _mapFootprintM(t) {
  if (!t || t.scale_x_m == null) return null;
  return [[0, 0], [1, 0], [1, 1], [0, 1]].map(([fx, fy]) => {
    const [xm, ym] = mapFracToMetres(t, fx, fy);
    return [Math.round(xm * 1000) / 1000, Math.round(ym * 1000) / 1000];
  });
}

// Fetch the floor's truth candidates (fabric vs stack vs system calibration)
// with a short cache so the tab doesn't hammer the WS on every re-render.
function _fetchRoomsTruth(ctx, floorId) {
  const mapState = ctx.state.maps;
  const c = mapState._roomsTruthCache;
  if (c && c.floorId === floorId && (Date.now() - c.ts) < 15000) return;
  if (mapState._roomsTruthLoading === floorId) return;
  mapState._roomsTruthLoading = floorId;
  ctx.actions.wsCall("padspan_ha/fabric_truth_candidates", { floor_id: floorId })
    .then(res => { mapState._roomsTruthCache = { floorId, ts: Date.now(), data: res }; })
    .catch(err => { mapState._roomsTruthCache = { floorId, ts: Date.now(), data: null, error: String(err.message || err) }; })
    .finally(() => { mapState._roomsTruthLoading = null; ctx.actions.renderRooms(); });
}

// `_alignRepair` and the two repairs it routed to are deleted.
//
// It decided which of "Rebuild Stack" and "Fix alignment" to offer for a map
// whose two stored placements disagreed. A map has one placement, so it
// cannot disagree with itself: every one of the states that routing existed
// for — a trim, a proportional crop, a deliberate resize, a turn — is
// unrepresentable, and the two ws commands behind the buttons are gone.
// `geometry_fault` still exists and still reaches this table, but it now
// reports only the faults a single record can have: unreadable, unplaced, or
// no world frame at all. None of those has a repair the panel can perform;
// each has a sentence telling the owner what to do, in the Health tab.

function _roomsTab(ctx, maps) {
  const { el, roomColor } = ctx.helpers;
  const card = el("div", { class: "card" });
  const mapState = ctx.state.maps;
  const allGeo = ctx.state.model?.room_geometry_m || {};
  const fabricFloors = ctx.state.model?.fabric_floors || {};

  card.appendChild(el("div", { class: "card-head", style: "margin-bottom:4px" }, [
    el("div", { style: "display:flex;align-items:center;gap:8px" }, [
      el("div", { style: "font-weight:700;font-size:15px" }, t("Room and receiver layout, in metres")),
      ctx.helpers.helpBtn ? ctx.helpers.helpBtn("maps_layout") : null,
    ]),
    (!ctx.actions.canOpen || ctx.actions.canOpen("rooms")) ? el("button", {class:"btn inline", style:"font-size:11px;padding:2px 10px", "data-all-rooms":"rooms", title:t("Every room's settings on one page"), onclick:()=>ctx.actions.openRooms()}, t("All rooms")) : null,
  ]));
  card.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("The real-world model the positioning engine uses — edited directly, in metres, with no floor plan involved. Green pins are your receivers: drag one to say where it actually is.") + " " +
    t("Compare the saved layout against the other forms of truth (your hand-tuned alignment in Line up floors, or each photo's own calibration), refine, and only then commit the best layout.") + " " +
    t("Click a room to select it (Shift-click for a group), drag to move, drag a corner to reshape.")));

  // ── Floor selector: every HA floor + any floor that has geometry or maps ─
  const haFloors = ctx.state.model?.floors || [];
  const floorIds = [];
  const seenF = new Set();
  const outsideLabel = _outsideLabel(haFloors);
  const addF = (id, label) => { if (id && !seenF.has(id)) { seenF.add(id); floorIds.push([id, label || (id === OUTSIDE_FLOOR_ID ? outsideLabel : id)]); } };
  for (const f of haFloors) addF(String(f.id), f.name || f.id);
  for (const g of Object.values(allGeo)) addF(String(g.floor_id || "main"));
  for (const m of maps) addF(String(m.floor_id || "main"));
  if (!floorIds.length) addF("main", t("Main"));
  if (!mapState._roomsFloorId || !seenF.has(mapState._roomsFloorId)) mapState._roomsFloorId = floorIds[0][0];
  const floorId = mapState._roomsFloorId;
  const floorLabel = floorIds.find(([id]) => id === floorId)[1];

  const bar = el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px" });
  bar.appendChild(el("span", { class: "muted", style: "font-size:12px" }, t("Floor:")));
  for (const [fid, label] of floorIds) {
    bar.appendChild(el("button", {
      class: "btn inline" + (fid === floorId ? " primary" : ""),
      onclick: () => { mapState._roomsFloorId = fid; mapState._roomsDraftFloorId = null; mapState._roomsCarryNote = null; mapState._roomsPointsUndo = null; ctx.actions.renderRooms(); },
    }, label));
  }
  card.appendChild(bar);

  // ── Add a room that exists only in the fabric ───────────────────────────
  // No HA area, no floor plan, no photo. Type a name and it is real; drag
  // its shape to where it is. This is what "the fabric is the truth" means
  // in practice.
  {
    const addRow = el("div", { style: "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px" });
    const nameIn = el("input", {
      type: "text", placeholder: t("New room name"),
      style: "width:150px;box-sizing:content-box;background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 8px;font-size:12px",
    });
    addRow.appendChild(nameIn);
    addRow.appendChild(el("button", {
      class: "btn inline",
      onclick: async (e) => {
        const name = (nameIn.value || "").trim();
        if (!name) { ctx.toast(t("Enter a room name")); return; }
        if (allGeo[name]) { ctx.toast(t("\"{name}\" already exists", { name }), true); return; }
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          await ctx.actions.wsCall("padspan_ha/fabric_room_add", { room: name, floor_id: floorId });
          // Give it a real 3m x 3m shape beside the rooms already on this
          // floor, so it is immediately draggable instead of invisible.
          let cx = 0, cy = 0, n = 0;
          for (const g of Object.values(fabricDraft)) {
            const c = _geomCentroid(g);
            if (c) { cx += c[0]; cy += c[1]; n++; }
          }
          if (n) { cx /= n; cy /= n; } else { cx = 0; cy = 0; }
          await ctx.actions.wsCall("padspan_ha/fabric_correct_room", {
            floor_id: floorId, room: name,
            geometry: { type: "poly", points_m: [
              [cx - 1.5, cy - 1.5], [cx + 1.5, cy - 1.5],
              [cx + 1.5, cy + 1.5], [cx - 1.5, cy + 1.5]] },
          });
          nameIn.value = "";
          ctx.toast(t("✔ \"{name}\" added — drag it into place", { name }));
          mapState._roomsTruthCache = null;
          await ctx.actions.modelRefresh();
          // Into the open draft, not a fresh copy of the model: re-copying
          // threw away every unsaved corner, scanner and wall drag.
          const _added = (ctx.state.model?.room_geometry_m || {})[name];
          if (_added && mapState._roomsDraft && mapState._roomsOrig) {
            mapState._roomsDraft[name] = JSON.parse(JSON.stringify(_added));
            mapState._roomsOrig[name] = JSON.parse(JSON.stringify(_added));
          } else {
            mapState._roomsDraftFloorId = null;
          }
          ctx.actions.renderRooms();
        } catch (err) {
          ctx.toast(t("Add failed: {why}", { why: ctx.helpers.errorText(err) }), true);
          btn.disabled = false;
        }
      },
    }, t("+ Add room")));
    addRow.appendChild(el("span", { class: "muted", style: "font-size:11px" },
      t("Exists in the layout only — no Home Assistant area or floor plan required.")));
    card.appendChild(addRow);
  }

  // ── Import a floorplan file (gap #7, best-in-class roadmap; tiers 1-2 of
  // 3: Sweet Home 3D, and RoomPlan JSON behind its setting; image
  // room-detection is the future tier) ───────────────────────────────
  // Parses to a CANDIDATE layout for THIS floor — nothing is written until
  // the user reviews and commits it via the same mechanism "Map
  // placements"/"Blended" already use below (the truth selector further
  // down). Not added to the blend sources: a design file is a different
  // kind of source than an empirical measurement, not another opinion to
  // average against the fabric.
  {
    const importRow = el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px" });
    // Apple RoomPlan JSON (roomplan_import.py) only while its setting is on;
    // off, the picker and its button are exactly the .sh3d ones. Advanced map
    // creation's once that add-on is on sale (editions.js addonGate); until
    // then everyone's, as it always was.
    const roomplanOn = ctx.state.settings?.roomplan_import_enabled === true && _addonGate(ctx.state.settings, "maps");
    const fileInput = document.createElement("input");
    fileInput.type = "file"; fileInput.accept = roomplanOn ? ".sh3d,.json,.usdz" : ".sh3d"; fileInput.style.display = "none";
    const importStatus = el("span", { class: "muted", style: "font-size:11px" }, "");
    const importBtn = el("button", { class: "btn inline" },
      roomplanOn ? t("📐 Import floorplan (.sh3d, RoomPlan .usdz or .json)") : t("📐 Import floorplan (.sh3d)"));
    importBtn.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files && fileInput.files[0];
      fileInput.value = "";
      if (!file) return;
      importStatus.textContent = t("Reading…");
      try {
        const b64 = await new Promise((res, rej) => {
          const fr = new FileReader();
          fr.onload = () => res(String(fr.result).split(",")[1] || "");
          fr.onerror = rej; fr.readAsDataURL(file);
        });
        importStatus.textContent = t("Parsing…");
        const parsed = roomplanOn && /\.(json|usdz)$/i.test(file.name || "")
          ? await ctx.actions.wsCall("padspan_ha/floorplan_import_roomplan", { roomplan_base64: b64 })
          : await ctx.actions.wsCall("padspan_ha/floorplan_import_sh3d", { sh3d_base64: b64 });
        if (!parsed.rooms.length) {
          ctx.toast(t("No usable rooms found in that file") + (parsed.warnings.length ? ": " + parsed.warnings[0] : ""), true);
          importStatus.textContent = "";
          return;
        }
        mapState._roomsImportedRaw = parsed;
        mapState._roomsImportedLevelId = parsed.levels.length ? parsed.levels[0].id : null;
        mapState._roomsTruth = "imported";
        importStatus.textContent = "";
        ctx.toast(tn(parsed.rooms.length, "Imported 1 room", "Imported {n} rooms") + (parsed.warnings.length ? " — " + tn(parsed.warnings.length, "1 note below", "{n} notes below") : ""));
        ctx.actions.renderRooms();
      } catch (err) {
        importStatus.textContent = "";
        ctx.toast(t("Import failed: {why}", { why: ctx.helpers.errorText(err) }), true);
      }
    });
    importRow.appendChild(importBtn);
    importRow.appendChild(fileInput);
    importRow.appendChild(importStatus);
    importRow.appendChild(el("span", { class: "muted", style: "font-size:11px" },
      t("Rooms come in as a candidate for this floor — review and edit below before committing.")));
    card.appendChild(importRow);
    // The robot-vacuum import only while its setting is on, and only for an
    // admin (every vacuum_* command is admin-only). A robot already linked
    // and showing live keeps its controls, so it can still be turned off.
    // The Robot vacuum add-on's once that is on sale (editions.js vacuumAllowed):
    // without it, what brings it back, and what never needs it (vacuum_import.js
    // locked): the link off, the waiting points rejected, a run stopped or undone.
    const vacuumOn = ctx.state.settings?.vacuum_import_enabled === true || !!ctx.state.live?.snapshot?.vacuum;
    if (VACUUM && vacuumOn && ctx.hass?.user?.is_admin === true) {
      const _vacOk = _vacuumAllowed(ctx.state.settings);
      if (!_vacOk) _addonOfferSeen((n) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(n); }, "vacuum_import", "vacuum");
      card.appendChild(VACUUM.vacuumImportBlock(ctx, floorId, _vacOk ? null : { needs: _vacuumNeeds() }));
    }

    const importedRaw = mapState._roomsImportedRaw;
    if (importedRaw && importedRaw.levels.length > 1) {
      const lvlRow = el("div", { style: "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:4px" });
      lvlRow.appendChild(el("span", { class: "muted", style: "font-size:11px" }, t("File level for this floor:")));
      for (const lvl of importedRaw.levels) {
        lvlRow.appendChild(el("button", {
          class: "btn inline" + (mapState._roomsImportedLevelId === lvl.id ? " primary" : ""),
          style: "font-size:11px",
          onclick: () => { mapState._roomsImportedLevelId = lvl.id; ctx.actions.renderRooms(); },
        }, lvl.name));
      }
      card.appendChild(lvlRow);
    }
    if (importedRaw && importedRaw.warnings.length) {
      card.appendChild(el("div", { class: "muted", style: "font-size:11px;margin-bottom:4px" },
        t("Import notes: {notes}", { notes: importedRaw.warnings.join(" · ") })));
    }
  }

  // ── What-if scanner placement (gap #9, best-in-class roadmap) — toggle
  // and score readout live here (top controls); the draggable ghost pin
  // itself is added further down, alongside the real scanner pins, where
  // bbox/pinLayer/runDrag/scanDraft/allBarriers are already in scope. A
  // plain object (not appended yet) lets that later code populate this
  // fixed DOM position without needing bbox etc. available this early.
  const whatIfScore = el("div", { style: "margin:4px 0 10px" });
  {
    const whatIfBtn = el("button", {
      class: "btn inline" + (mapState._whatIfGhost ? " primary" : ""),
    }, mapState._whatIfGhost ? t("🔮 What-if scanner: ON") : t("🔮 What-if scanner"));
    whatIfBtn.addEventListener("click", () => {
      if (mapState._whatIfGhost) {
        mapState._whatIfGhost = null;
      } else {
        // No bbox yet at this point in render — a room centroid (or the
        // origin, with none) is a reasonable starting drop point; the
        // user drags it from there.
        const anyRoom = Object.values(fabricDraft)[0];
        const c = anyRoom && _geomCentroid(anyRoom);
        mapState._whatIfGhost = { x_m: c ? c[0] : 0, y_m: c ? c[1] : 0 };
      }
      ctx.actions.renderRooms();
    });
    card.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px" }, [
      whatIfBtn,
      el("span", { class: "muted", style: "font-size:11px" },
        t("Drag a hypothetical scanner to see how much it would help tell adjacent rooms apart — nothing is placed until you Add it for real.")),
    ]));
    card.appendChild(whatIfScore);
  }

  // ── BLE + motion fusion badges (gap #14, best-in-class roadmap) — a toggle
  // rather than always-on: occupancy_estimate does real work (HA state scans,
  // phone clustering) that costs nothing to the room-editing flow above when
  // nobody has asked to see it. Lazy-fetched once per toggle-on, same pattern
  // objects.js uses for lost_and_found_get — not re-fetched on every drag-
  // triggered re-render of this tab.
  {
    const occBtn = el("button", {
      class: "btn inline" + (mapState._roomsShowOccupancy ? " primary" : ""),
    }, mapState._roomsShowOccupancy ? t("👤 Occupancy: ON") : t("👤 Show occupancy"));
    occBtn.addEventListener("click", () => {
      mapState._roomsShowOccupancy = !mapState._roomsShowOccupancy;
      if (mapState._roomsShowOccupancy) ctx.state._occupancyEstimate = undefined;
      ctx.actions.renderRooms();
    });
    card.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px" }, [
      occBtn,
      el("span", { class: "muted", style: "font-size:11px" },
        t("Per-room person/phone count and whether BLE and Home Assistant's own occupancy/motion sensors agree there is someone there.")),
    ]));
    if (mapState._roomsShowOccupancy && ctx.state._occupancyEstimate === undefined && !ctx.state._occupancyEstimateLoading) {
      ctx.state._occupancyEstimateLoading = true;
      ctx.actions.wsCall("padspan_ha/occupancy_estimate", {})
        .then(res => { ctx.state._occupancyEstimate = res || null; })
        .catch(() => { ctx.state._occupancyEstimate = null; })
        .finally(() => { ctx.state._occupancyEstimateLoading = false; ctx.actions.renderRooms(); });
    }
  }

  // ── Draft: a scratch copy of this floor's geometry, reset on floor switch ─
  if (mapState._roomsDraftFloorId !== floorId) {
    const draft = {};
    for (const [room, g] of Object.entries(allGeo)) {
      if (String(g.floor_id || "main") === String(floorId)) draft[room] = JSON.parse(JSON.stringify(g));
    }
    mapState._roomsDraft = draft;
    mapState._roomsOrig = JSON.parse(JSON.stringify(draft));
    mapState._roomsDraftFloorId = floorId;
    mapState._roomsSel = [];
    mapState._roomsTruth = "fabric";
    mapState._roomsCandDraft = null;
    mapState._roomsBlendAveraged = false;
    mapState._roomsAlignPreview = null;
    mapState._roomsScannerDraft = null;
    mapState._roomsBeaconDraft = null;
    mapState._roomsBarrierDraft = null;
    // An imported floorplan was brought in for the floor it was imported
    // on — a different floor's rooms are not this file's rooms just
    // because the level-picker still points at some id from it.
    mapState._roomsImportedRaw = null;
    mapState._roomsImportedLevelId = null;
    // A what-if scanner's x_m/y_m were dragged into place on THIS floor's
    // coordinate space — meaningless (and likely outside every room) on
    // whatever floor comes next.
    mapState._whatIfGhost = null;
  }

  // ── Scanners: the other half of the fabric, edited in metres right here ──
  // A photo is one way to say where a scanner is. This is the other, and the
  // only one that needs no photo at all.
  const allScanners = ctx.state.model?.scanner_positions_m || {};
  const floorScanners = {};
  for (const [src, p] of Object.entries(allScanners)) {
    if (String(p.floor_id || "main") !== String(floorId)) continue;
    if (!isFinite(p.x_m) || !isFinite(p.y_m)) continue;
    floorScanners[src] = p;
  }
  if (!mapState._roomsScannerDraft) {
    mapState._roomsScannerDraft = JSON.parse(JSON.stringify(floorScanners));
  }
  const scanDraft = mapState._roomsScannerDraft;
  const _scanMoved = (src) => {
    const a = scanDraft[src], b = floorScanners[src];
    return a && b && (Math.abs(a.x_m - b.x_m) > 0.001 || Math.abs(a.y_m - b.y_m) > 0.001);
  };
  const movedScanners = Object.keys(scanDraft).filter(_scanMoved);

  const allBeacons = ctx.state.model?.beacon_positions_m || {};
  const floorBeacons = {};
  for (const [k, p] of Object.entries(allBeacons)) {
    if (String(p.floor_id || "main") !== String(floorId)) continue;
    if (!isFinite(p.x_m) || !isFinite(p.y_m)) continue;
    floorBeacons[k] = p;
  }
  if (!mapState._roomsBeaconDraft) mapState._roomsBeaconDraft = JSON.parse(JSON.stringify(floorBeacons));
  const bkDraft = mapState._roomsBeaconDraft;
  const _bkMoved = (k) => {
    const a = bkDraft[k], b = floorBeacons[k];
    return a && b && (Math.abs(a.x_m - b.x_m) > 0.001 || Math.abs(a.y_m - b.y_m) > 0.001);
  };
  const movedBeacons = Object.keys(bkDraft).filter(_bkMoved);

  const allBarriers = (ctx.state.model?.rf_barriers_m || []).filter(
    b => String(b.floor_id || "main") === String(floorId) && (b.points_m || []).length >= 2);
  if (!mapState._roomsBarrierDraft) mapState._roomsBarrierDraft = JSON.parse(JSON.stringify(allBarriers));
  const barDraft = mapState._roomsBarrierDraft;
  // Matched by id, not list position: a wall added or removed elsewhere
  // while the draft is open must not make every later wall look moved.
  const _barById = new Map(allBarriers.map(b => [b.id, b]));
  const _barMoved = (i) => {
    const cur = barDraft[i] && _barById.get(barDraft[i].id);
    return !!cur && JSON.stringify(barDraft[i].points_m) !== JSON.stringify(cur.points_m);
  };
  const movedBarriers = barDraft.map((_, i) => i).filter(_barMoved);
  const fabricDraft = mapState._roomsDraft || {};
  const orig = mapState._roomsOrig || {};
  const sel = new Set(mapState._roomsSel || []);

  // ── Forms of truth: saved fabric vs stack alignment vs per-map calibration ─
  const floorMapsAll = maps.filter(m => String(m.floor_id || "main") === String(floorId));
  if (floorMapsAll.length) _fetchRoomsTruth(ctx, floorId);
  const truthCache = (mapState._roomsTruthCache && mapState._roomsTruthCache.floorId === floorId)
    ? mapState._roomsTruthCache.data : null;
  // TWO CANDIDATES DERIVED FROM THIS HOUSE'S OWN MEASUREMENTS, NOT THREE.
  // The third was "Stack alignment" — the rooms as the hand-tuned stack
  // composition drew them — and it was a real second opinion while the
  // alignment was stored separately from the metre record. It is derived
  // from that record now, so the two agreed to exactly 0.0 m over every
  // map measured. Offering an owner a choice between two numbers that
  // cannot differ is not a comparison.
  //
  // "imported" (gap #7, best-in-class roadmap) is not a third opinion
  // about the SAME measurements — it is an independent, externally-authored
  // design file (Sweet Home 3D today) the owner explicitly chose to bring
  // in, so it does not fall under that argument; see the import section
  // above for why it also stays out of the blend sources below.
  const candidates = {
    transforms: truthCache
      ? { label: t("Map placements"), rooms: truthCache.transforms.rooms, stats: truthCache.transforms.stats }
      : null,
  };
  {
    const raw = mapState._roomsImportedRaw;
    if (raw) {
      const wantLevel = mapState._roomsImportedLevelId;
      const roomsForLevel = raw.rooms.filter(r =>
        !wantLevel || r.level_id === wantLevel || (r.level_id == null && raw.levels.length <= 1));
      if (roomsForLevel.length) {
        const importedRooms = {};
        const usedNames = new Set();
        roomsForLevel.forEach((r, i) => {
          const base = (r.name || `Room ${i + 1}`).trim() || `Room ${i + 1}`;
          let name = base, n = 2;
          while (usedNames.has(name)) name = `${base} (${n++})`;
          usedNames.add(name);
          importedRooms[name] = { type: "poly", points_m: r.points_m };
        });
        candidates.imported = {
          label: raw.source === "roomplan" ? t("Imported (RoomPlan)") : t("Imported (SH3D)"), rooms: importedRooms,
          stats: { rooms: Object.keys(importedRooms).length, clusters: _roomClusterCount(Object.entries(importedRooms)) },
        };
      }
    }
  }
  // Blended layout: vertex-average of whichever sources the user trusts.
  if (!mapState._roomsBlendSources && truthCache) {
    mapState._roomsBlendSources = { fabric: true, transforms: false };
  }
  const blendSources = mapState._roomsBlendSources || { fabric: true, transforms: false };
  // Each trusted source keeps its own line style so the same room's copies
  // are tellable apart when stacked: fabric solid, placements dotted.
  const _blendLabeledSets = () => {
    const sets = [];
    if (blendSources.fabric && Object.keys(fabricDraft).length) sets.push({ key: "fabric", label: t("Saved layout"), rooms: fabricDraft, dashKind: null });
    if (blendSources.transforms && candidates.transforms) sets.push({ key: "transforms", label: t("Placements"), rooms: candidates.transforms.rooms, dashKind: "dot" });
    return sets;
  };
  const blendKey = JSON.stringify(blendSources);
  if (_blendLabeledSets().length) {
    const blended = _blendLayouts(_blendLabeledSets().map(s => s.rooms));
    candidates.blended = {
      label: t("Blended"), rooms: blended,
      stats: { rooms: Object.keys(blended).length, clusters: _roomClusterCount(Object.entries(blended)) },
    };
  }

  let truth = mapState._roomsTruth || "fabric";
  if (truth !== "fabric" && !candidates[truth]) { truth = "fabric"; mapState._roomsTruth = "fabric"; }
  const previewing = truth !== "fabric";
  // Blended starts as a STACKED comparison of the selected layouts; the
  // average only materializes when the user asks for it.
  const blendStacked = truth === "blended" && !mapState._roomsBlendAveraged;

  // A candidate view is just as editable as the fabric view — its edits live
  // in a per-view draft and reach the fabric only via an explicit commit.
  let draft = fabricDraft;
  let draftOrig = orig;
  if (previewing && !blendStacked) {
    const cd = mapState._roomsCandDraft;
    const cdBlendKey = truth === "blended" ? blendKey : "";
    if (!cd || cd.floorId !== floorId || cd.truth !== truth || cd.blendKey !== cdBlendKey) {
      mapState._roomsCandDraft = {
        floorId, truth, blendKey: cdBlendKey,
        rooms: JSON.parse(JSON.stringify(candidates[truth].rooms)),
        orig: JSON.parse(JSON.stringify(candidates[truth].rooms)),
      };
    }
    draft = mapState._roomsCandDraft.rooms;
    draftOrig = mapState._roomsCandDraft.orig;
  }
  let geoms = Object.entries(draft);
  if (blendStacked) {
    // Union of names for labels/readout; shapes render per-layer below.
    const union = {};
    for (const s of _blendLabeledSets()) {
      for (const [r, g] of Object.entries(s.rooms)) if (!union[r]) union[r] = g;
    }
    geoms = Object.entries(union);
  }
  const floorInfo = fabricFloors[floorId] || { committed: false, rooms: Object.keys(fabricDraft).length };
  const committed = !!floorInfo.committed;

  const _geomPayload = (g) => g.type === "circle"
    ? { type: "circle", cx_m: g.cx_m, cy_m: g.cy_m, r_m: g.r_m }
    : { type: "poly", points_m: g.points_m };
  const _changed = (room) => JSON.stringify(_geomPayload(draft[room])) !== JSON.stringify(draftOrig[room] ? _geomPayload(draftOrig[room]) : null);
  const changedRooms = Object.keys(draft).filter(_changed);

  // ── Truth selector — compare layouts before committing anything ────────
  // Shows whenever there is a fabric-derived candidate (needs a map on this
  // floor) OR an imported one (needs no map at all — a design file stands
  // on its own).
  if (floorMapsAll.length || candidates.imported) {
    const selRow = el("div", { style: "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px" });
    selRow.appendChild(el("span", { class: "muted", style: "font-size:12px" }, t("Layout:")));
    const statLbl = (stats) => stats
      ? " · " + tn(stats.rooms, "1 room", "{n} rooms") + ` · ${stats.clusters > 1 ? "⚠" + stats.clusters : "✓" + (stats.clusters || 0)}`
      : "";
    const fabricStats = { rooms: Object.keys(fabricDraft).length, clusters: _roomClusterCount(Object.entries(fabricDraft)) };
    const options = [["fabric", t("Saved layout"), fabricStats]];
    if (candidates.transforms) options.push(["transforms", t("Map placements"), candidates.transforms.stats]);
    if (candidates.blended) options.push(["blended", t("Blended"), candidates.blended.stats]);
    if (candidates.imported) options.push(["imported", candidates.imported.label, candidates.imported.stats]);
    for (const [key, label, stats] of options) {
      selRow.appendChild(el("button", {
        class: "btn inline" + (truth === key ? " primary" : ""),
        style: "font-size:11px",
        onclick: () => {
          mapState._roomsTruth = key;
          mapState._roomsSel = [];
          if (key === "blended") mapState._roomsBlendAveraged = false;
          ctx.actions.renderRooms();
        },
      }, label + statLbl(stats)));
    }
    if (truth === "blended") {
      // Which layouts feed the average — the user decides what's credible.
      const srcRow = el("div", { style: "display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:11px;color:#94a3b8;margin-left:8px" });
      srcRow.appendChild(el("span", {}, t("averaging:")));
      const srcs = [["fabric", t("Saved layout"), Object.keys(fabricDraft).length > 0],
                    ["transforms", t("Placements"), !!candidates.transforms]];
      for (const [key, label, avail] of srcs) {
        const lbl = el("label", { style: `display:flex;gap:4px;align-items:center;cursor:pointer;${avail ? "" : "opacity:0.4"}` });
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = !!blendSources[key] && avail;
        cb.disabled = !avail;
        cb.addEventListener("change", () => {
          blendSources[key] = cb.checked;
          if (!Object.values(blendSources).some(Boolean)) blendSources.fabric = true;
          ctx.actions.renderRooms();
        });
        lbl.appendChild(cb);
        lbl.appendChild(el("span", {}, label));
        srcRow.appendChild(lbl);
      }
      selRow.appendChild(srcRow);
    }
    if (truthCache && truthCache.no_world_frame_reason) {
      selRow.appendChild(el("span", { class: "muted", style: "font-size:10px;color:#f87171" },
        t("no world frame — {why}", { why: truthCache.no_world_frame_reason })));
    }
    if (!truthCache && mapState._roomsTruthLoading) {
      selRow.appendChild(el("span", { class: "muted", style: "font-size:10px" }, t("loading candidates…")));
    }
    card.appendChild(selRow);

    // ── Reconcile: rooms whose source map's placement has moved ──────────
    // Only rooms the backend can PROVE are pure, unedited derivations of a
    // map ever appear here — anything hand-corrected carries no provenance
    // stamp and is out of this button's reach by construction. Explicit
    // action, named rooms, reported outcome; never a side effect.
    const _recon = (truthCache && truthCache.reconcilable) || [];
    if (_recon.length) {
      const rRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0 8px;padding:8px 10px;background:rgba(245,158,11,.06);border:1px solid #f59e0b33;border-radius:8px" });
      rRow.appendChild(el("span", { style: "font-size:11px;color:#f59e0b" },
        tn(_recon.length, "⚠ 1 room built from a map whose placement has since changed: {rooms}", "⚠ {n} rooms built from a map whose placement has since changed: {rooms}", { rooms: _recon.map(r => r.room).join(", ") })));
      rRow.appendChild(el("button", {
        class: "btn inline",
        style: "font-size:11px",
        onclick: async (e) => {
          const btn = e.currentTarget;
          btn.disabled = true; btn.textContent = t("Updating…");
          try {
            const res = await ctx.actions.wsCall("padspan_ha/fabric_rooms_reconcile", { floor_id: floorId });
            const failed = (res.failed || []).length, fixedN = (res.fixed || []).length;
            ctx.toast(failed
              ? t("Updated {ok}, failed {bad}: {rooms}", { ok: (res.fixed || []).length, bad: failed, rooms: res.failed.map(f => f.room).join(", ") })
              : tn(fixedN, "✔ 1 room updated from its map", "✔ {n} rooms updated from their map"), !!failed);
          } catch (err) {
            ctx.toast(t("Update failed: {why}", { why: ctx.helpers.errorText(err) }), true);
          }
          mapState._roomsDraftFloorId = null;
          mapState._roomsTruthCache = null;
          await ctx.actions.modelRefresh();
        },
      }, t("↻ Update from map")));
      rRow.appendChild(el("span", { class: "muted", style: "font-size:10px" },
        t("Rooms you've hand-corrected are never touched by this.")));
      card.appendChild(rRow);
    }

    // ── Group divergence: the trace and the fabric disagree by one factor ─
    // No button, deliberately — the machine cannot know which record is the
    // stale one. The human can, in seconds, by comparing both layouts over
    // the photo; the row exists to make them look.
    const _dvg = (truthCache && truthCache.divergence) || [];
    if (_dvg.length) {
      const dRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0 8px;padding:8px 10px;background:rgba(245,158,11,.06);border:1px solid #f59e0b33;border-radius:8px" });
      for (const d of _dvg) {
        dRow.appendChild(el("span", { style: "font-size:11px;color:#f59e0b" },
          t("⚠ “{map}”: its trace and the saved rooms differ by one shared factor (×{x} across, ×{y} down) — one of the two predates a map change.", { map: d.map_name, x: d.ratio_x, y: d.ratio_y })));
      }
      dRow.appendChild(el("span", { class: "muted", style: "font-size:10px" },
        t("Compare “Saved layout” and “Map placements” over the photo; commit whichever matches the picture. Health → Auto Diagnostics has the full note.")));
      card.appendChild(dRow);
    }
  }

  // ── Alignment visual aid: the actual PHOTO ghosted at each placement ────
  // A bare rectangle reads as a random box; the map image rendered inside
  // it is what makes "where does this photo sit" judgeable by eye.
  const alignRow = (truthCache && truthCache.placements || [])
    .find(a => a.map_id === mapState._roomsAlignPreview);
  const _alignMap = alignRow ? maps.find(m => m.id === alignRow.map_id) : null;
  const _alignImgUrl = _alignMap && _alignMap.image && _alignMap.image.filename
    ? ctx.helpers.mapImageUrl(_alignMap) : null;
  // ONE ghost, because there is one placement. It drew two — "system" and
  // "stack" — so an owner could see the disagreement and pick a side.
  const alignRects = alignRow ? [
    alignRow.system ? { t: alignRow.system, pts: _mapFootprintM(alignRow.system), color: "#f59e0b", label: alignRow.name, imgUrl: _alignImgUrl } : null,
  ].filter(r => r && r.pts) : [];

  // ── Status / readout row ────────────────────────────────────────────────
  // bbox includes any alignment-preview footprints so a wildly misplaced
  // system placement is visible on canvas instead of clipped away.
  const bbox = _roomGeomBBoxM([
    ...geoms,
    ...alignRects.map((r, i) => ["__align" + i, { type: "poly", points_m: r.pts }]),
    ...Object.entries(scanDraft).map(([src, p]) => ["__rx" + src, {
      type: "circle", cx_m: p.x_m, cy_m: p.y_m, r_m: 0.6,
    }]),
    ...Object.entries(bkDraft).map(([k, p]) => ["__bk" + k, {
      type: "circle", cx_m: p.x_m, cy_m: p.y_m, r_m: 0.6,
    }]),
    ...barDraft.map((b, i) => ["__bar" + i, { type: "poly", points_m: b.points_m }]),
  ]);
  const clusters = _roomClusterCount(geoms), rxCount = Object.keys(scanDraft).length;
  const readout = el("div", { style: "display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px;font-size:12px" });
  if (previewing) {
    readout.appendChild(el("span", {
      class: "pill", style: "background:#1e2a4a;color:#93b4f8;font-weight:700",
    }, blendStacked
      ? t("◫ Stacked comparison ({layouts}) — solid/dashed/dotted per layout", { layouts: _blendLabeledSets().map(s => s.label).join(" + ") })
      : t("👁 {layout} — editable; nothing saved until you commit", { layout: candidates[truth].label })));
  }
  readout.appendChild(el("span", {
    class: "pill",
    style: committed ? "background:#14331f;color:#52b788;font-weight:700" : "background:#332714;color:#f59e0b;font-weight:700",
  }, committed ? t("🔒 Committed") : t("Not committed")));
  readout.appendChild(el("span", { class: "mono", style: "color:#94a3b8" },
    tn(geoms.length, "1 room", "{n} rooms") + " · " + tn(rxCount, "1 receiver", "{n} receivers") + " · " + t("footprint {w}m × {h}m", { w: (bbox.width).toFixed(1), h: (bbox.height).toFixed(1) })));
  const movedCount = movedScanners.length + movedBeacons.length + movedBarriers.length;
  if (movedCount) {
    readout.appendChild(el("span", { class: "mono", style: "color:#fbbf24" },
      t("{n} moved", { n: movedCount })));
  }
  if (geoms.length) {
    readout.appendChild(el("span", {
      class: "mono",
      style: clusters > 1 ? "color:#f87171;font-weight:700" : "color:#52b788",
    }, clusters > 1 ? t("⚠ {n} disconnected clusters", { n: clusters }) : t("✓ 1 connected cluster")));
  }
  if (sel.size) readout.appendChild(el("span", { class: "mono", style: "color:#e879f9" }, t("{n} selected", { n: sel.size })));
  if (changedRooms.length) readout.appendChild(el("span", { class: "mono", style: "color:#fbbf24" }, t("{n} unsaved", { n: changedRooms.length })));
  card.appendChild(readout);
  // Rooms of this floor drawn over each other, as they stand in the draft on screen (the report's own check).
  if (!blendStacked) {
    card.appendChild(_overlapNote(ctx, Object.fromEntries(geoms.filter(([, g]) => g && g.type === "poly" && Array.isArray(g.points_m) && g.points_m.length >= 3)
      .map(([rn, g]) => [rn, g.points_m])), t("Drag a corner so the two only meet at the wall.")));
  }

  // ── Canvas ──────────────────────────────────────────────────────────────
  // Rooms OR scanners is enough to draw: a floor with radios and no floor
  // plan is a legitimate starting point, not an empty state.
  if (geoms.length || Object.keys(scanDraft).length || Object.keys(bkDraft).length || barDraft.length) {
    const stage = el("div", {
      class: "mapstage",
      style: "margin-top:0;height:calc(100vh - 260px);min-height:480px;display:flex;align-items:center;justify-content:center;position:relative;cursor:grab;touch-action:none",
    });
    const inner = el("div", {
      style: "position:relative;transform-origin:0 0",
    });
    stage.appendChild(inner);
    // Same measured contain-fit as the Lights canvas (see _fitInner there).
    const _fitRoomsInner = () => {
      const r = stage.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) return;
      const R = bbox.width / bbox.height;
      let w = r.width, h = w / R;
      if (h > r.height) { h = r.height; w = h * R; }
      inner.style.width = `${Math.round(w)}px`;
      inner.style.height = `${Math.round(h)}px`;
    };
    // Reference held on the node — see _fitInner in the Lights canvas.
    try { stage._fitRO = new ResizeObserver(_fitRoomsInner); stage._fitRO.observe(stage); } catch (_) {}
    requestAnimationFrame(_fitRoomsInner);
    const resetBtn = el("button", {
      class: "btn inline",
      style: "position:absolute;right:8px;top:8px;z-index:5;font-size:11px;padding:3px 8px;opacity:0.85",
      onclick: () => panZoom.reset(),
    }, t("Reset View"));
    stage.appendChild(resetBtn);
    const panZoom = attachPanZoom(stage, inner, { slot: "maps-rooms" });

    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "mapvector");
    svg.setAttribute("viewBox", `${bbox.minX} ${bbox.minY} ${bbox.width} ${bbox.height}`);
    svg.setAttribute("preserveAspectRatio", "none");
    inner.appendChild(svg);
    // Unlike the Lights canvas, the interactive targets here are the SVG
    // room shapes UNDER this overlay — the layer must not swallow their
    // clicks. Handles/labels re-enable pointer-events per element.
    const pinLayer = el("div", { class: "mapoverlay", style: "pointer-events:none" });
    inner.appendChild(pinLayer);

    const strokeW = Math.max(bbox.width, bbox.height) * 0.004;
    const shapeEls = {};   // room -> svg element (for imperative updates mid-drag)
    const handleEls = [];  // [{room, idx|"c"|"r", elDiv}]
    const barSetters = []; // barrier index -> redraw its line (a room move carries its walls)

    // Pointer px → metre delta, valid under any pan-zoom scale because the
    // layer rect already includes the CSS transform.
    const pxToM = (dxPx, dyPx) => {
      const r = pinLayer.getBoundingClientRect();
      // A collapsed rect means the layer isn't really laid out — treat the
      // movement as zero rather than scaling pixels into hundreds of metres.
      if (r.width < 2 || r.height < 2) return [0, 0];
      return [dxPx * bbox.width / r.width, dyPx * bbox.height / r.height];
    };
    const pt = (ev) => [ev.clientX ?? ev.touches?.[0]?.clientX ?? 0, ev.clientY ?? ev.touches?.[0]?.clientY ?? 0];

    // Shared drag runner: snapshots state, feeds metre deltas to onMove (and
    // the move event: Alt held places a corner freely), and suppresses the
    // poll re-render for the whole gesture (same _editDragging contract the
    // Lights canvas uses).
    const runDrag = (ev, onMove, onClick) => {
      ev.preventDefault(); ev.stopPropagation();
      if (!pinLayer.isConnected) return;   // stale tree — a re-render just swapped the DOM
      const [sx, sy] = pt(ev);
      let moved = false;
      mapState._editDragging = true;
      const mm = (e) => {
        // If a re-render detaches this canvas mid-drag, its rect collapses to
        // 0 and the px→metre conversion would explode a 60px drag into
        // hundreds of metres — dead closures must never touch the draft.
        if (!pinLayer.isConnected) return;
        const [cx, cy] = pt(e);
        if (Math.abs(cx - sx) + Math.abs(cy - sy) > 3) moved = true;
        if (moved) { const [dxm, dym] = pxToM(cx - sx, cy - sy); onMove(dxm, dym, e); }
      };
      const up = (e) => {
        window.removeEventListener("mousemove", mm); window.removeEventListener("touchmove", mm);
        window.removeEventListener("mouseup", up); window.removeEventListener("touchend", up);
        mapState._editDragging = false;
        if (!moved && onClick) onClick(e);
        ctx.actions.renderRooms();
      };
      window.addEventListener("mousemove", mm); window.addEventListener("touchmove", mm);
      window.addEventListener("mouseup", up); window.addEventListener("touchend", up);
    };

    const applyShape = (room) => {
      const g = draft[room], elS = shapeEls[room];
      if (!elS) return;
      if (g.type === "poly") elS.setAttribute("points", g.points_m.map(p => `${p[0]},${p[1]}`).join(" "));
      else { elS.setAttribute("cx", g.cx_m); elS.setAttribute("cy", g.cy_m); elS.setAttribute("r", g.r_m); }
      for (const h of handleEls) {
        if (h.room !== room) continue;
        const [hx, hy] = h.idx === "c" ? _geomCentroid(g)
          : h.idx === "r" ? [g.cx_m + g.r_m, g.cy_m]
          : g.points_m[h.idx];
        h.elDiv.style.left = `${((hx - bbox.minX) / bbox.width * 100).toFixed(3)}%`;
        h.elDiv.style.top = `${((hy - bbox.minY) / bbox.height * 100).toFixed(3)}%`;
      }
    };

    // Room shapes — normally one editable layer; in the stacked blend
    // comparison, one read-only layer per trusted source (fabric solid,
    // stack dashed, system dotted) so the same room's copies overlay.
    const renderLayers = blendStacked
      ? _blendLabeledSets().map(s => ({ entries: Object.entries(s.rooms), dashKind: s.dashKind, interactive: false }))
      : [{ entries: geoms, dashKind: previewing ? "preview" : null, interactive: true }];
    for (const layer of renderLayers)
    for (const [room, g] of layer.entries) {
      const color = roomColor(room);
      const isSel = layer.interactive && sel.has(room);
      let elS;
      if (g.type === "poly" && Array.isArray(g.points_m) && g.points_m.length >= 3) {
        elS = document.createElementNS("http://www.w3.org/2000/svg", "polygon");
        elS.setAttribute("points", g.points_m.map(p => `${p[0]},${p[1]}`).join(" "));
      } else if (g.type === "circle") {
        elS = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        elS.setAttribute("cx", g.cx_m ?? 0); elS.setAttribute("cy", g.cy_m ?? 0); elS.setAttribute("r", g.r_m ?? 0.6);
      } else continue;
      elS.setAttribute("fill", color);
      elS.setAttribute("fill-opacity", blendStacked ? "0.08" : isSel ? "0.38" : "0.18");
      elS.setAttribute("stroke", isSel ? "#e879f9" : color);
      elS.setAttribute("stroke-width", String(strokeW * (isSel ? 1.8 : 1)));
      if (layer.dashKind === "preview") elS.setAttribute("stroke-dasharray", `${strokeW * 2.5},${strokeW * 1.5}`);
      else if (layer.dashKind === "long") elS.setAttribute("stroke-dasharray", `${strokeW * 4},${strokeW * 2}`);
      else if (layer.dashKind === "dot") elS.setAttribute("stroke-dasharray", `${strokeW},${strokeW * 1.5}`);
      elS.style.pointerEvents = layer.interactive ? "auto" : "none";
      elS.style.cursor = isSel ? "move" : "pointer";
      if (isSel) elS.setAttribute("data-room-handle", "1");
      if (layer.interactive) shapeEls[room] = elS;

      if (layer.interactive) elS.addEventListener("mousedown", (ev) => {
        if (ev.button !== 0) return;
        if (!sel.has(room)) {
          // Not selected: a plain click selects (Shift adds); no drag from here.
          ev.stopPropagation(); ev.preventDefault();
          runDrag(ev, () => {}, (e) => {
            mapState._roomsSel = e.shiftKey ? [...new Set([...sel, room])] : [room];
          });
          return;
        }
        // Selected: drag moves the whole selection rigidly; a plain click
        // (no move) with Shift removes from the group, without Shift keeps
        // selection as-is when grouped or deselects when solo.
        const snap = {};
        for (const rn of sel) snap[rn] = JSON.parse(JSON.stringify(draft[rn]));
        // The walls drawn on its outline go with it (saved with the rest).
        const carried = _barriersOnRooms(barDraft, Object.values(snap),
          Object.keys(draft).filter(rn => !sel.has(rn)).map(rn => draft[rn]));
        runDrag(ev, (dxm, dym) => {
          for (const rn of sel) {
            const s = snap[rn], d = draft[rn];
            if (s.type === "poly") d.points_m = s.points_m.map(p => [Math.round((p[0]+dxm)*1000)/1000, Math.round((p[1]+dym)*1000)/1000]);
            else { d.cx_m = Math.round((s.cx_m+dxm)*1000)/1000; d.cy_m = Math.round((s.cy_m+dym)*1000)/1000; }
            applyShape(rn);
          }
          for (const c of carried) {
            barDraft[c.i].points_m = c.pts.map(p => [Math.round((p[0]+dxm)*1000)/1000, Math.round((p[1]+dym)*1000)/1000]);
            if (barSetters[c.i]) barSetters[c.i]();
          }
        }, (e) => {
          if (e.shiftKey) mapState._roomsSel = [...sel].filter(rn => rn !== room);
          else if (sel.size === 1) mapState._roomsSel = [];
        });
      });
      svg.appendChild(elS);
    }

    // Alignment footprints — amber = system placement, cyan = stack placement,
    // each with the actual photo ghosted at that pose (under the room shapes
    // so the fabric stays readable). "Fix alignment" snaps amber onto cyan.
    for (const rect of alignRects) {
      if (rect.imgUrl && rect.t && rect.t.scale_x_m != null) {
        const img = document.createElementNS("http://www.w3.org/2000/svg", "image");
        img.setAttribute("href", rect.imgUrl);
        img.setAttributeNS("http://www.w3.org/1999/xlink", "href", rect.imgUrl);
        // The unit square, placed by the map's own affine. x/y/width/height +
        // rotate() could not lean the y axis, so a sheared ghost was drawn
        // square while its dashed footprint (same matrix) was not.
        img.setAttribute("x", "0");
        img.setAttribute("y", "0");
        img.setAttribute("width", "1");
        img.setAttribute("height", "1");
        img.setAttribute("preserveAspectRatio", "none");
        img.setAttribute("opacity", "0.35");
        img.setAttribute("transform", `matrix(${_mapAffineM(rect.t).join(" ")})`);
        img.style.pointerEvents = "none";
        svg.insertBefore(img, svg.firstChild);
      }
      const poly = document.createElementNS("http://www.w3.org/2000/svg", "polygon");
      poly.setAttribute("points", rect.pts.map(p => `${p[0]},${p[1]}`).join(" "));
      poly.setAttribute("fill", "none");
      poly.setAttribute("stroke", rect.color);
      poly.setAttribute("stroke-width", String(strokeW * 1.6));
      poly.setAttribute("stroke-dasharray", `${strokeW * 4},${strokeW * 2}`);
      poly.style.pointerEvents = "none";
      svg.appendChild(poly);
      const [lx, ly] = rect.pts[0];
      pinLayer.appendChild(el("div", {
        style: `position:absolute;left:${((lx - bbox.minX) / bbox.width * 100).toFixed(2)}%;top:${((ly - bbox.minY) / bbox.height * 100).toFixed(2)}%;` +
          `transform:translate(2px,2px);color:${rect.color};font-size:10px;font-weight:700;` +
          `pointer-events:none;white-space:nowrap;font-family:system-ui,sans-serif;z-index:3;` +
          `text-shadow:0 1px 2px rgba(0,0,0,.8)`,
      }, rect.label));
    }

    // Room labels
    const occByRoom = {};
    if (mapState._roomsShowOccupancy) {
      for (const r of (ctx.state._occupancyEstimate?.rooms || [])) occByRoom[r.room] = r;
    }
    for (const [room, g] of geoms) {
      const [cx, cy] = _geomCentroid(g);
      pinLayer.appendChild(el("div", {
        style: `position:absolute;left:${((cx - bbox.minX) / bbox.width * 100).toFixed(2)}%;top:${((cy - bbox.minY) / bbox.height * 100).toFixed(2)}%;` +
          `transform:translate(-50%,-50%);color:${roomColor(room)};font-size:11px;opacity:0.75;` +
          `pointer-events:none;white-space:nowrap;font-family:system-ui,sans-serif;z-index:1`,
      }, room));
      // BLE + motion fusion badge (gap #14, best-in-class roadmap): a room
      // with no evidence at all (occByRoom has no entry for it) draws
      // nothing — a blank room is not "disagreement", it is simply unwatched.
      const occ = occByRoom[room];
      if (occ) {
        const badge = _occupancyBadge(occ);
        pinLayer.appendChild(el("div", {
          title: badge.title,
          style: `position:absolute;left:${((cx - bbox.minX) / bbox.width * 100).toFixed(2)}%;top:${((cy - bbox.minY) / bbox.height * 100).toFixed(2)}%;` +
            `transform:translate(-50%,10px);background:${badge.color}22;border:1px solid ${badge.color};color:${badge.color};` +
            `font-size:10px;font-weight:700;padding:1px 6px;border-radius:9px;pointer-events:none;white-space:nowrap;` +
            `font-family:system-ui,sans-serif;z-index:2`,
        }, `${badge.icon} ${badge.count}`));
      }
    }

    // ── Scanner pins — draggable, in metres, no photo involved ───────────
    // The fabric is rooms AND the radios standing in them. Dragging here
    // writes real-world coordinates straight to the fabric; the floor plan
    // photo is not consulted and does not need to exist.
    for (const [src, p] of Object.entries(scanDraft)) {
      const label = (ctx.state.model?.scanners?.[src]?.name) || src;
      const moved = _scanMoved(src);
      const pin = el("div", {
        title: `${label}
${p.x_m.toFixed(2)}, ${p.y_m.toFixed(2)} m — drag to place`,
        style: `position:absolute;left:${((p.x_m - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
          `top:${((p.y_m - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
          `transform:translate(-50%,-50%);width:16px;height:16px;border-radius:50%;` +
          `background:${moved ? "#fbbf24" : "#52b788"};border:2px solid #0a150e;` +
          `box-shadow:0 0 0 1px ${moved ? "#fbbf24" : "#52b788"};` +
          `pointer-events:auto;cursor:grab;z-index:4;touch-action:none`,
      });
      const cap = el("div", {
        style: `position:absolute;left:${((p.x_m - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
          `top:${((p.y_m - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
          `transform:translate(-50%,10px);color:#cbd5e1;font-size:10px;pointer-events:none;` +
          `white-space:nowrap;font-family:system-ui,sans-serif;z-index:4;` +
          `text-shadow:0 1px 2px rgba(0,0,0,.8)`,
      }, label);
      const startX = p.x_m, startY = p.y_m;
      const onDown = (ev) => runDrag(ev, (dxm, dym) => {
        const e = scanDraft[src];
        e.x_m = Math.round((startX + dxm) * 1000) / 1000;
        e.y_m = Math.round((startY + dym) * 1000) / 1000;
        const lx = ((e.x_m - bbox.minX) / bbox.width * 100).toFixed(3);
        const ly = ((e.y_m - bbox.minY) / bbox.height * 100).toFixed(3);
        pin.style.left = `${lx}%`; pin.style.top = `${ly}%`;
        cap.style.left = `${lx}%`; cap.style.top = `${ly}%`;
      });
      pin.addEventListener("mousedown", onDown);
      pin.addEventListener("touchstart", onDown, { passive: false });
      pinLayer.appendChild(pin);
      pinLayer.appendChild(cap);
    }

    // ── What-if scanner: the draggable ghost + its live score ────────────
    // Scored against the SAME modelled-coverage physics radio_map.js's
    // heatmap already uses (whatif_placement.js reuses its exports rather
    // than re-deriving path-loss + wall-crossing a second time). Same-floor
    // only — dz treated as 0 for every scanner including the ghost; a
    // systematic height offset applied equally to every candidate would
    // not meaningfully change a RELATIVE room-separation comparison.
    if (mapState._whatIfGhost) {
      const ghost = mapState._whatIfGhost;
      const realScanners = Object.entries(scanDraft).map(([source, p]) =>
        ({ x_m: p.x_m, y_m: p.y_m, dz: 0, source, floorDist: 0 }));
      const wiBarriers = allBarriers.map(b => ({
        points: (b.points_m || []).map(p => [Number(p[0]), Number(p[1])]),
        attenuation_dbm: b.attenuation_dbm ?? 6,
      }));
      const wiRooms = {};
      for (const [name, g] of Object.entries(fabricDraft)) {
        if (g.type === "poly" && Array.isArray(g.points_m)) wiRooms[name] = { pts: g.points_m };
      }
      const adjacency = ctx.state.model?.room_adjacency || {};

      const paintScore = () => {
        const ghostScanner = { x_m: ghost.x_m, y_m: ghost.y_m, dz: 0, source: "__whatif_ghost__", floorDist: 0 };
        const res = whatIfDelta(wiRooms, adjacency, realScanners, ghostScanner, wiBarriers);
        const sign = res.delta > 0 ? "+" : "";
        const color = res.delta > 0.05 ? "#52b788" : (res.delta < -0.05 ? "#f87171" : "#94a3b8");
        whatIfScore.innerHTML = "";
        whatIfScore.appendChild(el("div", {
          style: "font-size:12px;padding:8px;background:#0a150e;border:1px solid #2d5a3d;border-radius:8px",
        }, [
          el("span", { style: "color:#94a3b8" }, t("Room-discrimination score: ")),
          el("span", {}, `${res.baseline} dB → ${res.withGhost} dB `),
          el("span", { style: `color:${color};font-weight:700` }, `(${sign}${res.delta} dB)`),
          !res.pairs.length ? el("div", { class: "muted", style: "font-size:11px;margin-top:2px" },
            t("No adjacent-room pairs on this floor to score.")) : null,
        ].filter(Boolean)));
      };
      paintScore();

      const gx = ((ghost.x_m - bbox.minX) / bbox.width * 100).toFixed(3);
      const gy = ((ghost.y_m - bbox.minY) / bbox.height * 100).toFixed(3);
      const ghostPin = el("div", {
        title: t("What-if scanner") + "\n" + t("{x}, {y} m — drag to test a position", { x: ghost.x_m.toFixed(2), y: ghost.y_m.toFixed(2) }),
        style: `position:absolute;left:${gx}%;top:${gy}%;transform:translate(-50%,-50%);` +
          `width:18px;height:18px;border-radius:50%;background:transparent;` +
          `border:2px dashed #c084fc;box-shadow:0 0 8px #c084fc99;` +
          `pointer-events:auto;cursor:grab;z-index:5;touch-action:none`,
      });
      const startGX = ghost.x_m, startGY = ghost.y_m;
      const onGhostDown = (ev) => runDrag(ev, (dxm, dym) => {
        ghost.x_m = Math.round((startGX + dxm) * 1000) / 1000;
        ghost.y_m = Math.round((startGY + dym) * 1000) / 1000;
        const lx = ((ghost.x_m - bbox.minX) / bbox.width * 100).toFixed(3);
        const ly = ((ghost.y_m - bbox.minY) / bbox.height * 100).toFixed(3);
        ghostPin.style.left = `${lx}%`; ghostPin.style.top = `${ly}%`;
        paintScore();
      });
      ghostPin.addEventListener("mousedown", onGhostDown);
      ghostPin.addEventListener("touchstart", onGhostDown, { passive: false });
      pinLayer.appendChild(ghostPin);
    }

    // ── Barriers — draggable walls, in metres ────────────────────────────
    for (let bi = 0; bi < barDraft.length; bi++) {
      const bar = barDraft[bi];
      const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      const setPts = () => line.setAttribute("points", bar.points_m.map(q => `${q[0]},${q[1]}`).join(" "));
      setPts();
      barSetters[bi] = setPts;
      line.setAttribute("fill", "none");
      line.setAttribute("stroke", _barMoved(bi) ? "#fbbf24" : "#94a3b8");
      line.setAttribute("stroke-width", String(strokeW * 2.2));
      line.setAttribute("stroke-linecap", "round");
      line.style.pointerEvents = "none";
      svg.appendChild(line);
      // one handle per vertex
      for (let vi = 0; vi < bar.points_m.length; vi++) {
        const startPt = [bar.points_m[vi][0], bar.points_m[vi][1]];
        const h = el("div", {
          title: t("{wall} — drag to reshape", { wall: bar.name || t("Barrier") }),
          style: `position:absolute;left:${((startPt[0] - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
            `top:${((startPt[1] - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
            `transform:translate(-50%,-50%);width:12px;height:12px;border-radius:2px;` +
            `background:#94a3b8;border:2px solid #0a150e;pointer-events:auto;cursor:grab;` +
            `z-index:4;touch-action:none`,
        });
        const onDown = (ev) => runDrag(ev, (dxm, dym) => {
          bar.points_m[vi] = [Math.round((startPt[0] + dxm) * 1000) / 1000,
                              Math.round((startPt[1] + dym) * 1000) / 1000];
          setPts();
          h.style.left = `${((bar.points_m[vi][0] - bbox.minX) / bbox.width * 100).toFixed(3)}%`;
          h.style.top = `${((bar.points_m[vi][1] - bbox.minY) / bbox.height * 100).toFixed(3)}%`;
        });
        h.addEventListener("mousedown", onDown);
        h.addEventListener("touchstart", onDown, { passive: false });
        pinLayer.appendChild(h);
      }
      // Delete handle at the wall's first vertex.
      const p0 = bar.points_m[0];
      const del = el("div", {
        title: t("Delete \"{wall}\"", { wall: bar.name || t("barrier") }),
        style: `position:absolute;left:${((p0[0] - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
          `top:${((p0[1] - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
          `transform:translate(-50%,-18px);color:#f87171;font-size:11px;font-weight:700;` +
          `pointer-events:auto;cursor:pointer;z-index:5;font-family:system-ui,sans-serif;` +
          `text-shadow:0 1px 2px rgba(0,0,0,.9)`,
        onclick: async (ev) => {
          ev.stopPropagation();
          if (!confirm(t("Delete wall \"{wall}\"?", { wall: bar.name || t("barrier") }))) return;
          try {
            await ctx.actions.wsCall("padspan_ha/fabric_rf_barrier_remove", { barrier_id: bar.id });
            mapState._roomsBarrierDraft = null;
            await ctx.actions.modelRefresh();
          } catch (err) { ctx.toast(t("Delete failed: {why}", { why: ctx.helpers.errorText(err) }), true); }
        },
      }, "✕");
      pinLayer.appendChild(del);
    }

    // ── Beacon pins — draggable, in metres ───────────────────────────────
    for (const [key, p] of Object.entries(bkDraft)) {
      const label = p.label || p.kind || key;
      const moved = _bkMoved(key);
      const pin = el("div", {
        title: `${label}
${p.x_m.toFixed(2)}, ${p.y_m.toFixed(2)} m — drag to pin`,
        style: `position:absolute;left:${((p.x_m - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
          `top:${((p.y_m - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
          `transform:translate(-50%,-50%) rotate(45deg);width:13px;height:13px;` +
          `background:${moved ? "#fbbf24" : "#e879f9"};border:2px solid #0a150e;` +
          `pointer-events:auto;cursor:grab;z-index:4;touch-action:none`,
      });
      const cap = el("div", {
        style: `position:absolute;left:${((p.x_m - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
          `top:${((p.y_m - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
          `transform:translate(-50%,10px);color:#e879f9;font-size:10px;pointer-events:none;` +
          `white-space:nowrap;font-family:system-ui,sans-serif;z-index:4;` +
          `text-shadow:0 1px 2px rgba(0,0,0,.8)`,
      }, label);
      const sx0 = p.x_m, sy0 = p.y_m;
      const onDown = (ev) => runDrag(ev, (dxm, dym) => {
        const e = bkDraft[key];
        e.x_m = Math.round((sx0 + dxm) * 1000) / 1000;
        e.y_m = Math.round((sy0 + dym) * 1000) / 1000;
        const lx = ((e.x_m - bbox.minX) / bbox.width * 100).toFixed(3);
        const ly = ((e.y_m - bbox.minY) / bbox.height * 100).toFixed(3);
        pin.style.left = `${lx}%`; pin.style.top = `${ly}%`;
        cap.style.left = `${lx}%`; cap.style.top = `${ly}%`;
      });
      pin.addEventListener("mousedown", onDown);
      pin.addEventListener("touchstart", onDown, { passive: false });
      pinLayer.appendChild(pin);
      pinLayer.appendChild(cap);
    }

    // Vertex / circle handles — only in single-selection (precision mode)
    if (sel.size === 1) {
      const room = [...sel][0];
      const g = draft[room];
      const mkHandle = (idx, mx, my, title) => {
        const h = document.createElement("div");
        h.title = title;
        h.setAttribute("data-room-handle", "1");
        h.style.cssText = `position:absolute;left:${((mx - bbox.minX) / bbox.width * 100).toFixed(3)}%;` +
          `top:${((my - bbox.minY) / bbox.height * 100).toFixed(3)}%;width:12px;height:12px;` +
          `transform:translate(-50%,-50%);border-radius:50%;background:#e879f9;border:2px solid #fff;` +
          `box-shadow:0 1px 3px rgba(0,0,0,.7);cursor:grab;z-index:4;pointer-events:auto`;
        h.addEventListener("mousedown", (ev) => {
          if (ev.button !== 0) return;
          const snap = JSON.parse(JSON.stringify(g));
          // A corner lands on another room's corner, else its edge, else the grid (room_snap.js); Alt: where dropped.
          const near = SNAP.snapTargets(Object.entries(draft).filter(([rn, o]) => rn !== room && o && o.type === "poly").map(([, o]) => o.points_m));
          runDrag(ev, (dxm, dym, e) => {
            if (idx === "c") { g.cx_m = Math.round((snap.cx_m+dxm)*1000)/1000; g.cy_m = Math.round((snap.cy_m+dym)*1000)/1000; }
            else if (idx === "r") { g.r_m = Math.max(0.1, Math.round((snap.r_m + dxm)*1000)/1000); }
            else {
              let q = [snap.points_m[idx][0] + dxm, snap.points_m[idx][1] + dym];
              if (!(e && e.altKey)) q = SNAP.snapPoint(q, { ...near, tol: SNAP.SNAP_PX * bbox.width / Math.max(1, pinLayer.getBoundingClientRect().width), grid: SNAP.GRID_M }).p;
              g.points_m[idx] = [Math.round(q[0]*1000)/1000, Math.round(q[1]*1000)/1000];
            }
            applyShape(room);
          });
        });
        pinLayer.appendChild(h);
        handleEls.push({ room, idx, elDiv: h });
      };
      if (g && g.type === "poly") {
        g.points_m.forEach((p, i) => mkHandle(i, p[0], p[1], t("{room} corner {n}", { room, n: i + 1 }) + (g.points_m.length > 3 ? " " + t("(double-click to remove it)") : "")));
        // Double-click a corner: it goes (a room keeps three). A "+" halfway along each side: a corner added there, to drag.
        handleEls.filter(h => h.room === room && typeof h.idx === "number").forEach(({ idx, elDiv }) => elDiv.addEventListener("dblclick", (ev) => {
          ev.stopPropagation();
          if (g.points_m.length <= 3) { ctx.toast(t("A room keeps three corners at least")); return; }
          _roomCornerDropIn(g, idx);
          ctx.actions.renderRooms();
        }));
        g.points_m.forEach((a, i) => {
          const b = g.points_m[(i + 1) % g.points_m.length], mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
          const add = document.createElement("div");
          add.title = t("{room}: add a corner here", { room });
          add.textContent = "+";
          add.setAttribute("data-room-corner-add", String(i));
          add.style.cssText = `position:absolute;left:${((mx - bbox.minX) / bbox.width * 100).toFixed(3)}%;top:${((my - bbox.minY) / bbox.height * 100).toFixed(3)}%;` +
            `width:12px;height:12px;line-height:11px;text-align:center;font:700 11px system-ui,sans-serif;color:#e879f9;transform:translate(-50%,-50%);` +
            `border-radius:3px;background:#0a150e;border:1px dashed #e879f9;cursor:copy;z-index:4;pointer-events:auto`;
          add.addEventListener("mousedown", (ev) => {
            if (ev.button !== 0) return;
            ev.stopPropagation();
            _roomCornerAddIn(g, i);
            ctx.actions.renderRooms();
          });
          pinLayer.appendChild(add);
        });
      }
      else if (g && g.type === "circle") { mkHandle("c", g.cx_m, g.cy_m, t("{room} centre", { room })); mkHandle("r", g.cx_m + g.r_m, g.cy_m, t("{room} radius", { room })); }
    }

    card.appendChild(stage);

    // Straighten edges (room_snap.js): every outline on this floor, in metres, square to the floor's own walls (a
    // floor placed a degree or two turned is straightened to itself, not bent level); a corner rooms share moves for all.
    if (!blendStacked) {
      card.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px;font-size:11px;color:#94a3b8" }, [
        el("button", { class: "btn inline", "data-room-straighten": "layout", title: t("Make every edge that is less than 5 cm out of square with this floor's walls straight"), onclick: () => {
          const polys = Object.fromEntries(Object.entries(draft).filter(([, o]) => o && o.type === "poly" && Array.isArray(o.points_m) && o.points_m.length >= 3)
            .map(([rn, o]) => [rn, o.points_m]));
          const res = SNAP.straightenRooms(polys, { angle: SNAP.floorDirection(Object.values(polys)) });
          if (!res.fixed) { ctx.toast(t("Nothing to straighten: no edge is less than 5 cm off.")); return; }
          for (const [rn, pts] of Object.entries(res.rooms)) {
            const was = polys[rn], same = (p, i) => p[0] === was[i][0] && p[1] === was[i][1];
            if (!pts.every(same)) draft[rn].points_m = pts.map((p, i) => same(p, i) ? was[i] : [Math.round(p[0] * 1000) / 1000, Math.round(p[1] * 1000) / 1000]);
          }
          ctx.toast(tn(res.fixed, "Straightened 1 edge.", "Straightened {n} edges.") + " " + (previewing ? t("Commit this layout keeps it.") : t("Save corrections keeps it; Discard changes takes it back.")));
          ctx.actions.renderRooms();
        } }, t("Straighten edges")),
        el("span", {}, t("A corner you drag near another room's corner or edge lands on it. Hold Alt to place it freely.")),
      ]));
    }

    // ── Group tools: scale / rotate the selection about its centroid ──────
    // A mis-scaled cluster (the fallback-transform disease) needs a group
    // scale to fix — per-vertex dragging can't realistically resize 5 rooms.
    if (sel.size) {
      const tools = el("div", { style: "display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:8px 10px;background:#0a150e;border-radius:6px;margin-top:8px;font-size:12px" });
      tools.appendChild(el("span", { style: "color:#94a3b8" }, t("Group of {n}:", { n: sel.size })));
      const selCentroid = () => {
        let sx = 0, sy = 0, n = 0;
        for (const rn of sel) { const [cx, cy] = _geomCentroid(draft[rn]); sx += cx; sy += cy; n++; }
        return [sx / n, sy / n];
      };
      const applyXform = (fn, fr) => {
        const [ccx, ccy] = selCentroid();
        for (const rn of sel) {
          const g = draft[rn];
          if (g.type === "poly") g.points_m = g.points_m.map(p => { const [x, y] = fn(p[0]-ccx, p[1]-ccy); return [Math.round((ccx+x)*1000)/1000, Math.round((ccy+y)*1000)/1000]; });
          else { const [x, y] = fn(g.cx_m-ccx, g.cy_m-ccy); g.cx_m = Math.round((ccx+x)*1000)/1000; g.cy_m = Math.round((ccy+y)*1000)/1000; if (fr) g.r_m = Math.max(0.1, Math.round(fr(g.r_m)*1000)/1000); }
        }
        ctx.actions.renderRooms();
      };
      const scaleIn = el("input", { type: "number", value: "1.0", step: "0.05", min: "0.05", max: "20",
        style: "width:64px;background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 6px" });
      tools.appendChild(el("label", { style: "display:flex;gap:6px;align-items:center;color:#94a3b8" }, [t("Scale ×"), scaleIn]));
      tools.appendChild(el("button", { class: "btn inline", onclick: () => {
        const k = parseFloat(scaleIn.value);
        if (!isFinite(k) || k <= 0) { ctx.toast(t("Enter a valid scale factor")); return; }
        applyXform((x, y) => [x * k, y * k], (r) => r * k);
      } }, t("Apply")));
      const rotIn = el("input", { type: "number", value: "0", step: "1", min: "-359", max: "359",
        style: "width:64px;background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 6px" });
      tools.appendChild(el("label", { style: "display:flex;gap:6px;align-items:center;color:#94a3b8" }, [t("Rotate °"), rotIn]));
      tools.appendChild(el("button", { class: "btn inline", onclick: () => {
        const deg = parseFloat(rotIn.value);
        if (!isFinite(deg)) { ctx.toast(t("Enter a valid angle")); return; }
        const th = deg * Math.PI / 180, c = Math.cos(th), s = Math.sin(th);
        applyXform((x, y) => [x * c - y * s, x * s + y * c]);
      } }, t("Apply")));
      tools.appendChild(el("button", { class: "btn inline", onclick: () => { mapState._roomsSel = []; ctx.actions.renderRooms(); } }, t("Deselect")));
      // Merge into one (2026-11-10): one clean outline round the selected rooms, worked out on the server by the
      // same function Rooms from plans merges with (padspan_ha/fabric_rooms_merge); the room picked keeps its
      // name, the others are deleted as Delete deletes them. Asked first, a safety backup taken; saved at once.
      if (sel.size >= 2 && !previewing) {
        const m = _roomsMergeable(sel, draft, _changed);
        const keepSel = el("select", { "data-rooms-merge-keep": "", title: t("The room that keeps its name"),
          style: "background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 6px" },
          [...sel].map(r => el("option", { value: r }, r)));
        tools.appendChild(el("label", { style: "display:flex;gap:6px;align-items:center;color:#94a3b8" }, [t("Merge into"), keepSel]));
        const mb = el("button", { class: "btn inline", "data-rooms-merge": "", title: m.ok ? t("One outline round them all; the others are deleted") : m.why, onclick: async (e) => {
          if (!m.ok) { ctx.toast(m.why, true); return; }
          const keep = keepSel.value, others = [...sel].filter(r => r !== keep);
          if (!confirm(tn(others.length, "Merge {rooms} into \"{keep}\"? \"{keep}\" gets one outline round them all; the other room is deleted with its adjacency and receiver assignments. A safety backup is taken first.",
            "Merge {rooms} into \"{keep}\"? \"{keep}\" gets one outline round them all; the others are deleted with their adjacency and receiver assignments. A safety backup is taken first.", { rooms: others.map(r => `"${r}"`).join(", "), keep }))) return;
          const btn = e.currentTarget; btn.disabled = true;
          try {
            const res = await ctx.actions.wsCall("padspan_ha/fabric_rooms_merge", { floor_id: floorId, keep, rooms: others }) || {};
            if (res.ok === false && res.message) ctx.toast(res.message, true);
            else ctx.toast(t("✔ Merged into \"{room}\"", { room: keep }));
            mapState._roomsSel = [keep];
            _roomsAfterMerge(mapState._roomsDraft, mapState._roomsOrig, keep, others, res);
            mapState._roomsTruthCache = null;
            await ctx.actions.modelRefresh();
            ctx.actions.renderRooms();
          } catch (err) { ctx.toast(t("Merge failed: {why}", { why: ctx.helpers.errorText(err) }), true); btn.disabled = false; }
        } }, t("Merge into one"));
        if (!m.ok) mb.style.opacity = ".5";
        tools.appendChild(mb);
      }
      if (sel.size === 1 && !previewing) {
        const only = [...sel][0];
        // The room's own height (Live Aboard): from its floor to the top of
        // its space, for a room taller than its floor (a double-height living
        // room, a hall under a mezzanine). Blank: the floor's (Floor Heights).
        // Saved on its own, at once, like Delete: drawing only, never positioning.
        const flRec = (ctx.state.model?.floors || []).find(f => String(f.id) === String(floorId));
        const flH = Number(flRec?.floor_to_floor_m) || 2.8;
        const curH = ctx.state.model?.room_meta?.[only]?.height_m;
        const hIn = el("input", { type: "number", min: "1.5", max: "30", step: "0.1", value: curH != null ? String(curH) : "",
          placeholder: t("floor's, {m}", { m: flH }), title: t("For a room taller than its floor (a double-height living room, a hall under a mezzanine): floor to roof for this room only. A height at or below the floor's is drawn as the floor's. Blank = the floor's height (Floor Heights)."),
          style: "width:84px;background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 6px" });
        tools.appendChild(el("label", { style: "display:flex;gap:6px;align-items:center;color:#94a3b8" }, [t("Rises to (m)"), hIn]));
        tools.appendChild(el("button", { class: "btn inline", onclick: async () => {
          const raw = String(hIn.value || "").trim(), v = raw === "" ? null : parseFloat(raw);
          if (v !== null && !(isFinite(v) && v >= 1.5 && v <= 30)) { ctx.toast(t("Enter a height in metres (1.5 to 30), or leave it blank for the floor's"), true); return; }
          try {
            await ctx.actions.wsCall("padspan_ha/room_height_set", { room: only, height_m: v });
            ctx.toast(v === null ? t("\"{room}\" is as high as its floor", { room: only })
              : v <= flH ? t("\"{room}\" is set to {m} m, no taller than its floor ({floor} m), so it is drawn at the floor's height. Rises to is for a room taller than its floor.", { room: only, m: v, floor: flH })
              : t("\"{room}\" rises to {m} m", { room: only, m: v }));
            await ctx.actions.modelRefresh();
            ctx.actions.renderRooms();
          } catch (err) { ctx.toast(t("Height not saved: {why}", { why: ctx.helpers.errorText(err) }), true); }
        } }, t("Set height")));
        // A split level (Live Aboard, 0.38.190): this room's floor higher than
        // its floor's, for a house whose upstairs is not one level (or lower:
        // a step-down living room). Most houses
        // never need it, so it stays behind a quiet link until it is used.
        const curR = ctx.state.model?.room_meta?.[only]?.floor_raise_m;
        const rIn = el("input", { type: "number", min: "-1.5", max: "3", step: "0.05", value: curR != null ? String(curR) : "", placeholder: "0",
          title: t("For a split level: how far this room's floor sits above the rest of its floor (an office up a longer flight than the bedrooms beside it), or below it with a minus (a step-down living room). Live Aboard draws the room that much higher or lower, and stairs reaching it climb that much further. Blank or 0: level with its floor."),
          style: "width:72px;background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 6px" });
        const rSet = el("button", { class: "btn inline", onclick: async () => {
          const raw = String(rIn.value || "").trim(), v = raw === "" ? null : parseFloat(raw);
          if (v !== null && !(isFinite(v) && v >= -1.5 && v <= 3)) { ctx.toast(t("Enter how far up in metres (up to 3, or down to -1.5), or leave it blank"), true); return; }
          const off = v !== null && Math.abs(v) >= 0.05;
          try {
            await ctx.actions.wsCall("padspan_ha/room_height_set", { room: only, floor_raise_m: off ? v : null });
            ctx.toast(off ? (v > 0 ? t("\"{room}\" sits {m} m above the rest of its floor", { room: only, m: Math.abs(v) }) : t("\"{room}\" sits {m} m below the rest of its floor", { room: only, m: Math.abs(v) })) : t("\"{room}\" is level with its floor", { room: only }));
            await ctx.actions.modelRefresh();
            ctx.actions.renderRooms();
          } catch (err) { ctx.toast(t("Not saved: {why}", { why: ctx.helpers.errorText(err) }), true); }
        } }, t("Set"));
        const rRow = el("label", { style: `display:${curR ? "flex" : "none"};gap:6px;align-items:center;color:#94a3b8` }, [t("Floor up (+) or down (−), m"), rIn, rSet]);
        const rLink = el("button", { class: "btn inline", title: t("Only for a split-level house: this room's floor higher or lower than the rest of its floor"),
          style: `display:${curR ? "none" : ""};background:none;border:none;color:#64748b;font-size:11px;padding:2px 4px;text-decoration:underline`,
          onclick: () => { rRow.style.display = "flex"; rLink.style.display = "none"; } }, t("Split level…"));
        tools.appendChild(rLink);
        tools.appendChild(rRow);
        tools.appendChild(el("button", {
          class: "btn inline", style: "color:#f87171;border-color:#f8717140",
          onclick: async () => {
            if (!confirm(t("Delete room \"{room}\" from the layout? Its shape, adjacency and receiver assignments go with it.", { room: only }))) return;
            try {
              await ctx.actions.wsCall("padspan_ha/fabric_room_remove", { room: only });
              ctx.toast(t("Deleted \"{room}\"", { room: only }));
              mapState._roomsSel = [];
              // Out of the open draft only; the other unsaved edits stay.
              if (mapState._roomsDraft) delete mapState._roomsDraft[only];
              if (mapState._roomsOrig) delete mapState._roomsOrig[only];
              mapState._roomsTruthCache = null;
              await ctx.actions.modelRefresh();
              ctx.actions.renderRooms();
            } catch (err) { ctx.toast(t("Delete failed: {why}", { why: ctx.helpers.errorText(err) }), true); }
          },
        }, t("Delete \"{wall}\"", { wall: only })));
      }
      card.appendChild(tools);
    }

    if (!previewing) {
      // ── Save / discard ──────────────────────────────────────────────────
      const saveRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px" });
      const saveBtn = el("button", {
        class: "btn inline primary",
        onclick: async (e) => {
          if (!changedRooms.length && !movedCount) { ctx.toast(t("No changes to save")); return; }
          const btn = e.currentTarget;
          btn.disabled = true; btn.textContent = t("Saving…");
          mapState._roomsCarryNote = null;
          mapState._roomsPointsUndo = null;
          let ok = 0, fail = 0, followed = 0;
          const saved = {};
          if (changedRooms.length) {
            // What stands in a changed room goes with it (plan_carry.rooms_adjust, the owner's room rule): on x
            // and y each keeps its distance to its nearest walls, so none ends up outside its room. Said before the press;
            // what was dragged by hand in this draft stays where it was put.
            const rooms = Object.fromEntries(changedRooms.map(r => [r, _geomPayload(draft[r])]));
            const keep = { receivers: movedScanners, beacons: movedBeacons, walls: movedBarriers.map(i => barDraft[i].id).filter(Boolean) };
            let seen = null;
            try { seen = await ctx.actions.wsCall("padspan_ha/rooms_adjust", { floor_id: floorId, rooms, keep, dry_run: true }); }
            catch (err) { console.warn("rooms_adjust preview failed", err); }
            // No answer, no save: what would move is said before every save that moves it (review of 0.38.382, C1).
            if (!seen || seen.ok === false) { ctx.toast(t("Not saved: {why}", { why: (seen && seen.message) || t("What would move with the rooms couldn't be worked out. Try again.") }), true); ctx.actions.renderRooms(); return; }
            const n = seen && seen.moves ? Object.values(seen.moves).reduce((a, b) => a + (Number(b) || 0), 0) : 0;
            const pts = (seen && seen.moves && Number(seen.moves.points)) || 0;
            if (n && !confirm(tn(n, "1 thing stands in the rooms you changed. It moves with its room, keeping its distance to its nearest walls, so it stays inside.",
              "{n} things stand in the rooms you changed. Each moves with its room, keeping its distance to its nearest walls, so none ends up outside.")
              + (pts ? " " + tn(pts, "This includes 1 calibration point. A backup of calibration is taken first, and the move can be undone.",
                "This includes {n} calibration points. A backup of calibration is taken first, and the move can be undone.") : "")
              + " " + t("Save and move them?"))) { ctx.actions.renderRooms(); return; }
            try {
              const res = await ctx.actions.wsCall("padspan_ha/rooms_adjust", { floor_id: floorId, rooms, keep });
              for (const room of (res && res.ok && res.rooms) || []) { ok++; saved[room] = draft[room]; }
              fail += changedRooms.length - Object.keys(saved).length;
              followed = res && res.moved ? Object.values(res.moved).reduce((a, b) => a + (Number(b) || 0), 0) : 0;
              // The calibration points that went with their room: their Undo is offered under Save (the store keeps it).
              if (res && res.points_change) mapState._roomsPointsUndo = { id: res.points_change, n: Number(res.moved && res.moved.points) || 0 };
              if (res && res.ok === false && res.message) console.warn("rooms_adjust refused", res.code, res.message);
            } catch (err) { fail += changedRooms.length; console.warn("rooms_adjust failed", err); }
          }
          // Live Aboard's doors and windows on the walls of the rooms just saved go with them (on at Pro: _heightsOn).
          const carried = Object.keys(saved).length && _heightsOn(ctx)
            ? await _carryOpenings(ctx, floorId, draftOrig, { ...draftOrig, ...saved }) : { text: "", bad: false };
          // Everything below goes straight to the fabric in metres — no
          // map_id, no transform, nothing that depends on a photo existing.
          for (const src of movedScanners) {
            const p = scanDraft[src];
            try {
              await ctx.actions.wsCall("padspan_ha/fabric_scanner_position_set", {
                source: src, x_m: p.x_m, y_m: p.y_m,
                z_m: isFinite(p.z_m) ? p.z_m : 2.4, floor_id: floorId,
              });
              ok++;
            } catch (err) { fail++; console.warn("fabric_scanner_position_set failed", src, err); }
          }
          for (const key of movedBeacons) {
            const p = bkDraft[key];
            try {
              await ctx.actions.wsCall("padspan_ha/fabric_beacon_position_set", {
                key, x_m: p.x_m, y_m: p.y_m, floor_id: floorId,
                kind: p.kind || "", label: p.label || "",
              });
              ok++;
            } catch (err) { fail++; console.warn("fabric_beacon_position_set failed", key, err); }
          }
          for (const i of movedBarriers) {
            const b = barDraft[i];
            try {
              // The stored wall with its new corners. The set replaces the
              // record by id, so a payload of name/material/points alone
              // erased its door, opener and lock links and Invert.
              await ctx.actions.wsCall("padspan_ha/fabric_rf_barrier_set", {
                barrier: { ..._barById.get(b.id), floor_id: floorId, points_m: b.points_m },
              });
              ok++;
            } catch (err) { fail++; console.warn("fabric_rf_barrier_set failed", b.name, err); }
          }
          ctx.toast((fail ? t("Saved {ok}, failed {bad}", { ok, bad: fail }) : tn(ok, "✔ 1 layout correction saved", "✔ {n} layout corrections saved"))
            + (followed ? `. ${tn(followed, "1 thing moved with its room", "{n} things moved with their rooms")}` : "")
            + (carried.text ? `. ${carried.text}` : ""), !!fail || carried.bad);
          mapState._roomsCarryNote = carried.text || null;   // stays under Save until the next Save or another floor
          mapState._roomsDraftFloorId = null;   // re-copy from refreshed model
          mapState._roomsTruthCache = null;
          mapState._roomsScannerDraft = null;
          mapState._roomsBeaconDraft = null;
          mapState._roomsBarrierDraft = null;
          await ctx.actions.modelRefresh();
        },
      }, t("💾 Save corrections") + ((changedRooms.length + movedCount) ? ` (${changedRooms.length + movedCount})` : ""));
      saveRow.appendChild(saveBtn);
      if (changedRooms.length || movedCount) {
        saveRow.appendChild(el("button", { class: "btn inline", onclick: () => {
          mapState._roomsDraftFloorId = null;
          mapState._roomsScannerDraft = null;
          mapState._roomsBeaconDraft = null;
          mapState._roomsBarrierDraft = null;
          ctx.actions.renderRooms();
        } }, t("Discard changes")));
      }
      card.appendChild(saveRow);
      if (mapState._roomsCarryNote) card.appendChild(el("div", { class: "muted", "data-layout-openings": "", style: "font-size:11px;margin-top:6px" }, mapState._roomsCarryNote));
      const pu = mapState._roomsPointsUndo;
      if (pu) card.appendChild(el("button", { class: "btn inline", "data-layout-points-undo": "", style: "margin-top:6px", onclick: async (e) => {
        e.currentTarget.disabled = true;
        try {
          await ctx.actions.wsCall("padspan_ha/calibration_change_undo", { change_id: pu.id });
          ctx.toast(t("The calibration points are back where they were."));
        } catch (err) { ctx.toast(t("Not undone: {why}", { why: ctx.helpers.errorText(err) }), true); }
        mapState._roomsPointsUndo = null;
        await ctx.actions.modelRefresh();
        ctx.actions.renderRooms();
      } }, tn(pu.n, "Put the 1 calibration point back", "Put the {n} calibration points back")));
    } else if (blendStacked) {
      // ── Stacked comparison: look first, average when ready ──────────────
      const sets = _blendLabeledSets();
      const pRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px" });
      pRow.appendChild(el("button", {
        class: "btn inline primary",
        onclick: () => { mapState._roomsBlendAveraged = true; mapState._roomsCandDraft = null; ctx.actions.renderRooms(); },
      }, tn(sets.length, "⌀ Average this layout", "⌀ Average these {n} layouts")));
      pRow.appendChild(el("span", { class: "muted", style: "font-size:11px" },
        t("Each checked layout is stacked on the canvas — same room, one line style per layout. Averaging makes an editable draft; nothing is saved until you commit it.")));
      card.appendChild(pRow);
    } else {
      // ── Candidate actions: refine here, then commit the layout ──────────
      const cand = candidates[truth];
      const pRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px" });
      if (truth === "blended") {
        pRow.appendChild(el("button", {
          class: "btn inline",
          onclick: () => { mapState._roomsBlendAveraged = false; mapState._roomsCandDraft = null; ctx.actions.renderRooms(); },
        }, t("◫ Back to stacked view")));
      }
      pRow.appendChild(el("button", {
        class: "btn inline primary",
        onclick: async (e) => {
          const rooms = Object.keys(draft);
          const fabricCount = Object.keys(fabricDraft).length;
          const edited = changedRooms.length ? " " + tn(changedRooms.length, "(incl. your 1 edit)", "(incl. your {n} edits)") : "";
          if (!confirm(t("Commit this {layout} layout{edited} to the saved layout for \"{floor}\"?", { layout: cand.label, edited, floor: floorLabel }) + " "
            + tn(rooms.length, "1 room will be written;", "{n} rooms will be written;") + " "
            + (fabricCount > rooms.length ? tn(fabricCount - rooms.length, "1 layout-only room stays untouched.", "{n} layout-only rooms stay untouched.") : t("existing shapes with the same names are replaced.")))) return;
          const btn = e.currentTarget;
          btn.disabled = true; btn.textContent = t("Committing…");
          let ok = 0, fail = 0;
          for (const room of rooms) {
            try {
              // Provenance: only a pure Map-placements room the user did NOT
              // touch may claim "this is exactly what that map's placement
              // implies". A hand-tweaked room, or anything from a blended
              // layout, commits with no claim — the backend then clears any
              // stale stamp, which is what keeps the reconcile off it.
              const pure = truth === "transforms" && !changedRooms.includes(room) && draft[room].source_map_id;
              await ctx.actions.wsCall("padspan_ha/fabric_correct_room", {
                floor_id: floorId, room, geometry: _geomPayload(draft[room]),
                ...(pure ? { source_map_id: draft[room].source_map_id } : {}),
              });
              ok++;
            } catch (err) { fail++; console.warn("fabric_correct_room failed", room, err); }
          }
          ctx.toast(fail ? t("Committed {ok}, failed {bad}", { ok, bad: fail }) : t("✔ {layout} committed to the layout ({n} rooms)", { layout: cand.label, n: ok }), !!fail);
          mapState._roomsDraftFloorId = null;
          mapState._roomsCandDraft = null;
          mapState._roomsTruthCache = null;
          mapState._roomsTruth = "fabric";
          await ctx.actions.modelRefresh();
        },
      }, t("💾 Commit this layout") + (changedRooms.length ? " " + t("({n} edited)", { n: changedRooms.length }) : "")));
      if (changedRooms.length) {
        pRow.appendChild(el("button", {
          class: "btn inline",
          onclick: () => { mapState._roomsCandDraft = null; ctx.actions.renderRooms(); },
        }, t("Reset to computed layout")));
      }
      pRow.appendChild(el("button", {
        class: "btn inline",
        onclick: () => {
          // Merge this (possibly edited) layout into the fabric editor draft
          // — fabric-only rooms stay visible alongside for final tweaks.
          const merged = JSON.parse(JSON.stringify(mapState._roomsDraft || {}));
          // _was false: its corners aren't the saved ones, so no door is moved by them (a door on a changed wall stays, and Save says so).
          for (const [room, g] of Object.entries(draft)) {
            merged[room] = { type: g.type, floor_id: floorId,
              ...(g.type === "circle" ? { cx_m: g.cx_m, cy_m: g.cy_m, r_m: g.r_m } : { points_m: JSON.parse(JSON.stringify(g.points_m)), _was: false }) };
          }
          mapState._roomsDraft = merged;
          mapState._roomsTruth = "fabric";
          mapState._roomsSel = [];
          ctx.toast(t("{layout} loaded into the layout editor — refine, then Save corrections", { layout: cand.label }));
          ctx.actions.renderRooms();
        },
      }, t("✏ Load into the layout editor")));
      pRow.appendChild(el("span", { class: "muted", style: "font-size:11px" },
        t("Drag/reshape rooms right here — nothing reaches the saved layout until you commit.")));
      card.appendChild(pRow);
    }
  } else {
    card.appendChild(el("div", { class: "muted", style: "padding:8px;margin:8px 0" },
      floorMapsAll.length
        ? t("No room shapes saved for this floor yet. Switch Layout above to Map placements, then Commit this layout or Load into the layout editor.")
        : t("Nothing on this floor yet. Receivers appear here as soon as Home Assistant sees them — drag one to place it in metres. Room shapes are optional; trace them on a photo in the Edit tab if you want them.")));
  }

  // ── Finalize controls ───────────────────────────────────────────────────
  const admin = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:12px;padding-top:10px;border-top:1px solid #1b3526" });
  const refreshAfter = async () => {
    mapState._roomsDraftFloorId = null;
    mapState._roomsTruthCache = null;
    await ctx.actions.modelRefresh();
  };

  if (!committed) {
    if (Object.keys(draft).length) {
      admin.appendChild(el("button", {
        class: "btn inline",
        style: "border-color:#52b788;color:#52b788",
        onclick: async () => {
          if (!confirm(t("Finalize \"{floor}\"? The floor's room shapes become locked ground truth: bulk rebuilds from maps are refused (individual corrections stay possible).", { floor: floorLabel }))) return;
          try {
            await ctx.actions.wsCall("padspan_ha/fabric_floor_finalize", { floor_id: floorId, committed: true });
            ctx.toast(t("🔒 Floor \"{floor}\" finalized", { floor: floorLabel }));
            await refreshAfter();
          } catch (err) { ctx.toast(t("Finalize failed: {why}", { why: ctx.helpers.errorText(err) }), true); }
        },
      }, t("🔒 Finalize floor")));
    }
  } else {
    admin.appendChild(el("span", { class: "muted", style: "font-size:12px" },
      t("Committed {date} — shapes are locked ground truth. Corrections above still work.", { date: floorInfo.committed_at ? new Date(floorInfo.committed_at).toLocaleDateString() : "" })));
    admin.appendChild(el("button", {
      class: "btn inline",
      style: "font-size:11px",
      onclick: async () => {
        if (!confirm(t("Unlock \"{floor}\"? This re-allows bulk rebuilds from maps. Only needed if you intend to rebuild the whole floor.", { floor: floorLabel }))) return;
        try {
          await ctx.actions.wsCall("padspan_ha/fabric_floor_finalize", { floor_id: floorId, committed: false });
          ctx.toast(t("Floor \"{floor}\" unlocked", { floor: floorLabel }));
          await refreshAfter();
        } catch (err) { ctx.toast(t("Unlock failed: {why}", { why: ctx.helpers.errorText(err) }), true); }
      },
    }, t("Unlock…")));
  }
  card.appendChild(admin);

  // ── Map placements ─────────────────────────────────────────────────────
  // Where each map on this floor sits, in metres. It was "system calibration
  // vs stack alignment", two columns and up to three repair buttons per row,
  // plus a red warning telling the owner that pressing one of them could move
  // their rooms. All of that existed because a map's placement was stored
  // twice: the table showed the two copies, and the buttons overwrote one
  // with the other. There is one copy, so there is one column, no repair to
  // choose and nothing to warn about.
  const placeRows = (truthCache && truthCache.placements || []).filter(a => a.system);
  if (placeRows.length) {
    const aCard = el("div", { style: "margin-top:10px;padding:10px;background:#0a150e;border-radius:6px" });
    aCard.appendChild(el("div", { style: "font-weight:700;font-size:12px;color:#94a3b8;text-transform:uppercase;letter-spacing:.5px;margin-bottom:6px" },
      t("Map placements")));
    const tbl = el("div", { style: "display:grid;grid-template-columns:1fr auto auto auto;gap:3px 12px;font-size:11px;align-items:center" });
    for (const h of [t("Map"), t("Placed at"), "", ""]) {
      tbl.appendChild(el("div", { style: "font-weight:600;color:#64748b;font-size:10px;text-transform:uppercase" }, h));
    }
    const fmt = (t) => t && t.scale_x_m != null
      ? `${Number(t.scale_x_m).toFixed(1)}×${Number(t.scale_y_m).toFixed(1)}m @ (${Number(t.origin_x_m).toFixed(1)}, ${Number(t.origin_y_m).toFixed(1)})`
      : "—";
    for (const a of placeRows) {
      const showing = mapState._roomsAlignPreview === a.map_id;
      const fault = a.geometry_fault;
      tbl.appendChild(el("div", { style: "color:#e2e8f0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" },
        a.name + (a.system && a.system.measured ? " 📏" : "")));
      tbl.appendChild(el("div", { class: "mono", style: `color:${fault ? "#f87171" : "#52b788"}` }, fmt(a.system)));
      tbl.appendChild(el("button", {
        class: "btn inline" + (showing ? " primary" : ""),
        style: "font-size:10px;padding:2px 8px",
        title: t("Draw this map's placement on the canvas"),
        onclick: () => {
          mapState._roomsAlignPreview = showing ? null : a.map_id;
          ctx.actions.renderRooms();
        },
      }, showing ? t("👁 Hide") : t("👁 Show")));
      // The three faults a single record can still have. None of them has a
      // repair the panel can perform on the owner's behalf — each is either
      // "measure this map" or "this record is damaged" — so the row says what
      // is wrong and the Health tab says what to do about it.
      tbl.appendChild(fault
        ? el("div", { style: "color:#f87171;font-size:10px" },
            (fault.terms || []).includes("unreadable") ? t("⚠ unreadable record")
            : (fault.terms || []).includes("unplaced") ? t("not placed")
            : "⚠ " + (fault.terms || []).join(", "))
        : el("div", { style: "color:#52b788;font-size:10px" }, "✓"));
    }
    aCard.appendChild(tbl);
    card.appendChild(aCard);
  }

  // ── Room connections (room_connections.js): which rooms you can walk between, and the owner's corrections. One card
  // kept across redraws, so a change shows at once without reading them again.
  if (RC) {
    if (!mapState._roomConn) {
      mapState._roomConn = RC.createRoomConnectionsCard({ callWS: (m) => ctx.actions.callWS(m), toast: (m, bad) => ctx.toast(m, bad),
        errorText: (e) => ctx.helpers.errorText(e), floors: () => ctx.state.model?.floors || [],
        isAdmin: () => ctx.hass?.user?.is_admin !== false });
      mapState._roomConn.open();
    }
    card.appendChild(mapState._roomConn.node);
  }

  return card;
}

// The Atlas heatmap chip: PadSpan Pro or the Climate map add-on, and turned on in Settings → UI Structure → Atlas.
function _heatPro(ctx){
  const s = (ctx && ctx.state && ctx.state.settings) || {};
  return _addonAllowed(s, "climate") && s.atlas_heatmap_enabled === true;
}
