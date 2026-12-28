// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
const { deviceName, pickName } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// A big crowd's strangers not heard for 15 minutes, asked for when this screen opens (views/held_objects.js).
const HELD = await import(`./held_objects.js${new URL(import.meta.url).search}`);
const { estimateDistanceM, formatDistanceM } = await import(`./path_loss.js${new URL(import.meta.url).search}`);
const { buildCalibrationMatrix, errorColor } = await import(`./calibration_matrix.js${new URL(import.meta.url).search}`);
const { attachPanZoom } = await import(`./pan_zoom.js${new URL(import.meta.url).search}`);
// Its words in the panel's language (views/i18n.js; English is the key).
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`);
// The one floor drawing (robovac_link.js houseSvg: the Radio verifier's and the robovac card's too), in metres.
const FD = await import(`./robovac_link.js${new URL(import.meta.url).search}`);
// A floor's plans with a scale, and its rooms traced only on them, in metres (Settings → Scanner Map draws with it too).
const PV = await import(`./plan_viewer.js${new URL(import.meta.url).search}`);
// Reduce motion (decision D2, the device's own setting): the panel's one check (iso_motion.js). Each endless SMIL
// loop below is left out under it and its ring holds its first frame, as the maps' SMIL that stays does.
const { prefersStill } = await import(`./iso_motion.js${new URL(import.meta.url).search}`);
const _loop = (tag) => (prefersStill() ? "" : tag);

// A tall floor fits the window instead of filling the card. Only the box's size
// changes: its shape stays the drawing's, and a tap is found on the drawing's
// on-screen box, so where a point is, or lands, does not depend on this.
// Never under 360 px wide (or the card's width), so a tap stays precise on a
// short window, such as a phone on its side, or with a very long plan: the page
// scrolls instead.
// border: the box's own border in px (its content is what has the plan's shape).
/** A receiver's one name, to show. Saved names (a reading's, a placed receiver's
 *  label) stay as they were saved; they are read back and matched on. */
function _rxShown(ctx, source, saved) {
  const r = (ctx.state.live?.snapshot?.ble?.radios || []).find(x => x.source === source);
  return (r && r.display_name) || saved || source || "";
}
/** The same with its room, as a live reading's name has it. */
function _rxLine(ctx, source, saved) {
  const r = (ctx.state.live?.snapshot?.ble?.radios || []).find(x => x.source === source);
  if (!r || !r.display_name) return saved || source;
  const area = r.area_name || r.area || "";
  return area && area !== r.display_name ? `${r.display_name} \u00b7 ${area}` : r.display_name;
}

// The floor drawing's own rule (robovac_link.js fitToWindow): a tall floor fits the window.
const _fitPlanToWindow = FD.fitToWindow;

// PadSpan HA — BLE Fingerprint Calibration
// Phone-based signal collection for precise indoor location modelling.
//
// Sub-tabs:
//   Results     — accuracy now, room by room, the next best thing to do
//                 (views/calibration_results.js); Calibration opens on it
//   Tune        — position scanner/receiver markers on 3D iso map
//   Beacon Tune — mark beacon positions, auto-collect 60s RSSI fingerprints
//   Setup       — pick your beacon device, collection settings
//   Pin & Listen — tap map to place pin, collect RSSI for N seconds
//   Roam        — guided coverage-maximising walk with live heatmap
//   Model       — quality stats, path-loss fits, LOO accuracy, export

const GRID_N    = 10;    // 10×10 coverage grid
const SIGMA_C   = 1.8;   // Gaussian sigma in cell units
const POLL_MS   = 1000;  // RSSI poll interval during collection (1s = ~60 samples in 60s)

// Shared stack transform (P2-5); query inherited from our own module URL so
// the ?b= cache-buster propagates (see docs/06_UI_CACHE_BUSTING.md).
// Metres -> a fraction of THIS photo, for drawing only. Returns null when the
// object has no real-world position or the point falls outside the image.
// `k` was `1 / anchor.m_per_world` — the X figure of a per-axis pair —
// applied to BOTH components below. On a trimmed anchor (kx 20, ky 40)
// that drew an object 10.00 m down the house at world 0.5000 instead of
// 0.2500: 10.000 m out in y, on the overlay whose job is to show the
// owner where their calibration points are. There is one gauge now and
// `metresToWorld` is the one place it is inverted, so the pair this bug
// needed to pick the wrong half of does not exist.
function _metresToFracFactory(model) {
  const gauge = worldGauge(model);
  return (obj, m) => {
    if (!gauge || !obj || typeof obj.x_m !== "number" || typeof obj.y_m !== "number") return null;
    const k = metresToWorld(gauge);
    const xf = mapXform(model, m);
    if (!xf) return null;
    const f = xf.invMapPt(obj.x_m * k, obj.y_m * k);
    if (!f) return null;
    const [fx, fy] = f;
    if (!(fx >= -0.05 && fx <= 1.05 && fy >= -0.05 && fy <= 1.05)) return null;
    return [fx, fy];
  };
}

const { mapXform, worldGauge, metresToWorld, mapFracToMetres,
        metresToMapFrac } =
  await import(`./stack_transform.js${new URL(import.meta.url).search}`);
const { tuneSavePlanInit, tuneDiffMapDraft, tuneMissingFabricPins, tuneConflictingSources,
        tuneReconcileDraft, tuneSyncTuneDrafts, tuneSnapBaseline,
        tuneTryAcquire, tuneRelease, tuneLivePhase, tuneWriteBlock, tuneRadioSig,
        tuneBeaconBaseline, tuneBeaconWrites, tuneBeaconHeldText, tuneBeaconFromFabric,
        tuneBeaconInBounds } =
  await import(`./tune_save_plan.js${new URL(import.meta.url).search}`);
tuneSavePlanInit({ mapFracToMetres, metresToMapFrac });
// calTips: the two calibration tips (carry the phone as usual, re-do the rooms
// next to a moved receiver), shown in Pin & Listen, Roam, Walk a room and Results.
const { renderResults, calTips } = await import(`./calibration_results.js${new URL(import.meta.url).search}`);
// Basic's links (views/focus.js): which lead out to an expert screen.
const FOCUS = await import(`./focus.js${new URL(import.meta.url).search}`);
// What the house's own test said of the drawn house's shape in positioning (views/house_shape.js), only while its
// choices are on. Optional: without it the Model tab says the rest.
const SHAPE = await import(`./house_shape.js${new URL(import.meta.url).search}`).catch(() => null);
// Which points were taken when other receivers were in use (the points list marks them; display only).
const { agedPoints } = await import(`./aged_points.js${new URL(import.meta.url).search}`);
const PL = await import(`./placed.js${new URL(import.meta.url).search}`);
// The Cleanup card (cleanup_card.js; group robot): the same card is on the robot's card. Optional: without it, none here.
const CU = await import(`./cleanup_card.js${new URL(import.meta.url).search}`).catch(() => null);
// Each plan's points checked against each other, Health → Map Calibration Quality's table (health.js planQualityTable):
// Model shows it under each floor for that floor's plans. Optional: without it, the floors' drawings and the Summary.
const HEALTH = await import(`./health.js${new URL(import.meta.url).search}`).catch(() => null);

// The line to show when the snapshot holds no radios or devices (#88).
// "Switch to Live mode" only when the server really said Sample; Live (or a
// mode not known yet) with nothing from the server is still waiting; an
// empty snapshot the server built means Home Assistant has none to report.
function _noLiveDataText(ctx, sampleText, liveText) {
  const phase = tuneLivePhase(ctx.state);
  if (phase === "sample") return sampleText;
  if (phase === "waiting") return t("Waiting for live data from Home Assistant…");
  return liveText;
}

// Every capture loop in this file records from the snapshot on screen, and in
// Sample mode that is the demo house (#88): Guided Calibration recorded
// living_room_hub / bedroom_hub and Save Point stored them as real readings.
// A capture reads a snapshot only when the server built it in Live mode
// (tuneLivePhase "live"); otherwise it records nothing.
function _recordableSnap(ctx) {
  return tuneLivePhase(ctx.state) === "live" ? ctx.state.live.snapshot : null;
}

// ── Exports ──────────────────────────────────────────────────────────────────
export function render(ctx) {
  const { el, radioShortId, scannerStatus } = ctx.helpers;
  _innermostRooms = ctx.state.settings?.positioning_innermost_room === true;
  const _sid = (source) => radioShortId ? radioShortId(source || "") : "";
  const root = el("section", { id: "calibration" });
  root.className = ctx.state.view === "calibration" ? "" : "hidden";

  // Per-session UI state
  // Calibration opens on Results (interface review item 13); a tab picked
  // in this session is kept, as before.
  if (!ctx.state._calib) ctx.state._calib = {
    tab:        "results",
    deviceId:   null,
    deviceLabel: null,
    mapId:      null,
    duration:   15,
    pinX:       null,
    pinY:       null,
    pinRoom:    null,
    pinLabel:   "",
    collecting: false,
    stopFlag:   false,
    readings:   null,   // {source → {name,samples[]}} after collection
    savedThisSession: 0,
  };
  const cs = ctx.state._calib;
  // The poll's redraw hook (see _tuneTab): only the views drawn once from the
  // live snapshot set it — the Tune tab (wizard step 1) and Setup (step 2).
  ctx.state._calibLiveChanged = null;

  // Load calibration DB once
  if (!ctx.state.calibration) {
    ctx.actions.calibrationGet()
      .then(d => { ctx.state.calibration = d; ctx.actions.renderRooms(); })
      .catch(() => { ctx.state.calibration = { points: [], model: {} }; });
  }
  const calData = ctx.state.calibration || { points: [], model: {} };

  // Guided Calibration Wizard — short-circuits before the ordinary tab bar,
  // same pattern as the Mapping Setup Wizard (maps.js). See _calibWizard
  // below for why: Calibration is scattered across Tune/Setup/Roam/Model
  // exactly like Mapping used to be scattered across Upload/Edit, and it is
  // the step people are most likely to half-do — the manual needs whole
  // paragraphs to explain what an LOO accuracy score even means.
  if (ctx.state._calibWizard) {
    root.appendChild(_calibWizard(ctx, el, cs, calData));
    return root;
  }

  // Tabs
  const TABS = [["results",t("Results")],["tune",t("Tune")],["beacon",t("Beacon Tune")],["setup",t("Beacon and floor")],["pin",t("Pin & Listen")],["roam",t("Roam")],["model",t("Model")],["matrix",t("Accuracy by spot")]];
  // Walk a room (calibration_room_walk, on by default): its tab exists only while on.
  const _walkOn = ctx.state.settings?.calibration_room_walk === true;
  if (_walkOn) TABS.push(["walk", t("Walk a room")]);
  else if (cs.tab === "walk") cs.tab = "tune";
  TABS.push(["radios", t("Radio verifier")]);
  // A tab asked for from elsewhere (?view=calibration&tab=…, the Overview's
  // accuracy tip, Mapping's "Go to Calibration"), whether or not Calibration
  // was opened before; an id that is no tab here is ignored.
  const _req = ctx.state.view === "calibration" ? ctx.state._calibTabRequest : null;
  if (_req) {
    ctx.state._calibTabRequest = null;
    if (TABS.some(([id]) => id === _req)) cs.tab = _req;
  }

  // Header. Results has Guided calibration as its main button, so the
  // header's is left out there (one button, not two).
  root.appendChild(el("div", { style: "margin-bottom:10px" }, [
    el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap" }, [
      el("div", { style: "font-weight:700;font-size:16px;color:#52b788" }, t("BLE Location Calibration")),
      ctx.helpers.helpBtn("calibration_overview"),
      cs.tab === "results" ? null : (() => {
        const b = el("button", { class: "btn inline", style: "font-size:11px;margin-left:auto", "data-calib-guided": "header" }, t("🧭 Guided calibration"));
        b.addEventListener("click", () => { ctx.state._calibWizard = { step: 1 }; ctx.actions.renderRooms(); });
        return b;
      })(),
    ]),
    el("div", { style: "font-size:12px;color:#78909c;margin-top:2px" },
      t("Build a fingerprint database so PadSpan™ can pinpoint every beacon in 3D space.")),
  ]));

  // Tab bar
  const tabBar = el("div", { class: "tabs tabs-rows", style: "margin-bottom:14px;flex-wrap:wrap;gap:4px" });
  for (const [id, label] of TABS) {
    tabBar.appendChild(el("button", {
      class: "tab" + (cs.tab === id ? " active" : ""),
      onclick: () => { cs.tab = id; ctx.actions.renderRooms(); },
    }, label));
  }
  root.appendChild(tabBar);
  const autoCard = _autoPointsCard(ctx, el, cs, calData);
  if (autoCard) root.appendChild(autoCard);

  // Opt-in report: each opening of Results (reset when another tab or
  // view is shown), never a poll's redraw.
  const _onResults = cs.tab === "results" && ctx.state.view === "calibration";
  if (_onResults && !cs._resultsCounted && tuneLivePhase(ctx.state) !== "sample" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("cal_results_opened");
  cs._resultsCounted = _onResults;

  if (cs.tab === "results") root.appendChild(renderResults(ctx, el, cs, calData, {
    sample: tuneLivePhase(ctx.state) === "sample",
    weakestRoom: _weakestRoom,
    heldoutLine: _heldoutLine,
    telemetry: (n) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(n); },
    openWizard: () => { ctx.state._calibWizard = { step: 1, from: "results" }; ctx.actions.renderRooms(); },
    goTab: (id) => { cs.tab = id; ctx.actions.renderRooms(); },
  }));
  if (cs.tab === "setup") root.appendChild(_setup(ctx, el, cs, calData));
  if (cs.tab === "pin")   root.appendChild(_pinAndListen(ctx, el, cs, calData));
  if (cs.tab === "roam")  root.appendChild(_roam(ctx, el, cs, calData));
  if (cs.tab === "model") root.appendChild(_modelTab(ctx, el, cs, calData));
  if (cs.tab === "matrix") root.appendChild(_matrixTab(ctx, el, cs, calData));
  if (cs.tab === "tune")  root.appendChild(_tuneTab(ctx, el, cs, calData));
  if (cs.tab === "beacon") root.appendChild(_beaconTuneTab(ctx, el, cs, calData));
  if (cs.tab === "walk" && _walkOn) root.appendChild(_walkTab(ctx, el, cs, calData));
  if (cs.tab === "radios") root.appendChild(_radiosTab(ctx, el, cs, calData));

  return root;
}

// ── Radio verifier (views/radio_verifier.js, loaded on first use) ────────────
let _RV = null;
function _radiosTab(ctx, el, cs, calData) {
  if (!_RV) {
    import(`./radio_verifier.js${new URL(import.meta.url).search}`)
      .then(m => { _RV = m; ctx.actions.renderRooms(); })
      .catch(e => ctx.toast(t("Could not load the Radio verifier: {why}", { why: ctx.helpers.errorText(e) }), true));
    return el("div", { class: "muted" }, t("Loading…"));
  }
  return _RV.renderVerifier(ctx, el, cs, calData, {
    findAds: _findBeaconAds, accept: _acceptCalSample, age: _readingAgeS, snap: _recordableSnap, phase: tuneLivePhase, planFrac: _planFrac,
    floorRooms: _floorGeo,
  });
}

// ── Walk a room (views/calibration_walk.js, loaded on first use) ─────────────
let _WALK = null;
function _walkTab(ctx, el, cs, calData) {
  if (!_WALK) {
    import(`./calibration_walk.js${new URL(import.meta.url).search}`)
      .then(m => { _WALK = m; ctx.actions.renderRooms(); })
      .catch(e => ctx.toast(t("Could not load Walk a room: {why}", { why: ctx.helpers.errorText(e) }), true));
    return el("div", { class: "muted" }, t("Loading…"));
  }
  return _WALK.renderWalk(ctx, el, cs, calData, {
    findAds: _findBeaconAds, accept: _acceptCalSample, snap: _recordableSnap, phase: tuneLivePhase, heldoutLine: _heldoutLine,
    tips: calTips,
  });
}

// ── Guided Calibration Wizard ────────────────────────────────────────────────
// A thin shell around the real tabs (_tuneTab, _setup, _roam, _modelTab) —
// forces cs.tab to the right sub-view per step and reuses their rendering
// verbatim, the same "compose, don't reimplement" approach the Mapping
// Setup Wizard already established. What a wizard adds here is sequencing
// and validation, not new UI: half of calibration is a physical task (walk
// the house with a phone), so Roam's own live coverage heatmap and "next
// target" crosshair already ARE the guided part — this shell just makes
// sure nobody reaches it without a device chosen first.
//
// ctx.state._calibWizard = { step } while open; falsy means closed.
// A calibration point is a spot on the floor in metres. Pin & Listen and Roam
// place it on the floor drawn from its traced rooms (model room_geometry_m),
// never on a plan's picture. Rooms traced on a floor's plans but not yet on
// the map of the house are drawn from those traces, and a floor with a
// plan that has a scale but no room yet from that plan's outline: wherever
// 0.38.370 let a point go (a plan with a scale), one still goes. A floor with
// neither has nowhere to place one, so that is checked BEFORE anyone stands
// still for a capture (an install's first day, 2026-10-24: seven refused saves
// and three exits from the guide, from a floor that could not take a point).
// No model loaded yet: not blocked.
function _floorDrawn(ctx, floorId) {
  // Not until model_get has answered (the stable review, 2026-10-29): the
  // panel's model before then can hold no rooms yet.
  if (!ctx.state._modelLoaded) return true;
  if (!floorId || !ctx.state.model) return true;
  return FD.roomShapes(ctx.state.model.room_geometry_m, floorId).length > 0 || _measuredPlans(ctx, floorId).length > 0;
}

// What Calibration says of a floor with no room on the map of the house (null:
// it has some, or no model yet). Its rooms traced on a plan: "Put it on the
// map", the Setup Wizard's Finish step on that plan, which copies them there;
// traced on a plan with no scale: "Measure", the wizard's scale step on it.
// A plan with a scale and no room: draw them (the wizard's rooms step). Neither:
// no point can go on it (calib_floor_no_rooms), and the button opens the
// wizard's scale step on its plan (then its rooms), its plan step on a floor
// with none. The wizard works in every mode, where Mapping's Edit tab is not in
// Basic (maps.js sends it back to Library), as the accuracy tip "Measure" does
// (panel.js _accuracyTipsCard).
function _noRoomsCard(ctx, el, cs) {
  const floorId = _calFloorId(ctx, cs);
  if (!floorId || !ctx.state._modelLoaded || !ctx.state.model
      || FD.roomShapes(ctx.state.model.room_geometry_m, floorId).length) return null;
  const onFloor = (ctx.state.maps?.list || []).filter(m => m && String(m.floor_id || "main") === floorId);
  const measured = _measuredPlans(ctx, floorId), can = measured.length > 0;
  const hasRooms = (m) => Object.keys(m.room_bounds || {}).length > 0;
  const traced = measured.find(hasRooms) || onFloor.find(hasRooms) || null;
  const plan = traced || onFloor.find(m => m.id === cs.mapId) || measured[0] || onFloor[0] || null;
  if (!can && cs._noRoomsSeen !== floorId && ctx.actions.telemetryEvent) {
    cs._noRoomsSeen = floorId;
    ctx.actions.telemetryEvent("calib_floor_no_rooms");
  }
  // Points go on the traces only where their plan has a scale (_floorRooms); one with none is measured first (the
  // wizard's scale step, then its rooms and Finish), as Finish can't put rooms with no metres on the map.
  const asTraced = !!traced && measured.includes(traced);
  const colour = (traced ? asTraced : can) ? "#60a5fa" : "#f59e0b";
  const [title, text, go, step] = traced
    ? [t("This floor's rooms are traced on the plan but not on the map of your house yet"),
       asTraced ? t("Until then, points go on the rooms as traced on the plan. Put them on the map of your house, which the Overview, the Atlas and positioning draw from, in Mapping's set-up (its Finish step).")
           : t("A calibration point is a spot in one of the floor's rooms, in metres, and the plan they are traced on has no scale yet. Measure it in Mapping's set-up, then put its rooms on the map of your house (its Finish step)."),
       asTraced ? t("Put it on the map →") : t("Measure →"), asTraced ? 5 : 2]
    : [t("This floor has no rooms drawn yet"),
       can ? t("Points go where you tap on the outline of the floor's plan, without a room. Draw the floor's rooms in Mapping so each point knows its room.")
           : t("A calibration point is a spot in one of this floor's rooms, in metres. Draw the floor's rooms in Mapping, then come back here."),
       t("Draw this floor's rooms →"), can ? 3 : 2];
  return el("div", { class: "card", style: `border-color:${colour}`, "data-cal-floor-note": traced ? "traced" : can ? "outline" : "none" }, [
    el("div", { style: `font-weight:700;font-size:14px;color:${colour};margin-bottom:6px` }, title),
    el("div", { style: "font-size:13px;line-height:1.6;color:#b0c4b1" }, text),
    el("button", {
      class: "btn", style: "margin-top:10px",
      onclick: () => {
        ctx.state.activeMapId = plan ? plan.id : null;
        ctx.state.view = "maps";
        ctx.state._mapsWizard = plan ? { step, mapId: plan.id } : { step: 1, mapId: null };
        if (ctx.actions.renderNav) ctx.actions.renderNav();
        ctx.actions.renderRooms();
      },
    }, go),
  ]);
}

// ── A floor, drawn (the owner, 2026-12-22) ───────────────────────────────────
// Pin & Listen, Roam and Model draw a floor whole from its traced rooms in
// metres, never a plan's picture: a picture is for setting up and lining up
// only, and covers only part of a floor. Calibration's floor is a floor id,
// Beacon and floor's pick; a point's place is its metres.

/** The floor Calibration is on: the floor picked in Beacon and floor, else its plan's floor; null: none picked. */
function _calFloorId(ctx, cs) {
  if (cs._floorId) return cs._floorId;
  const m = (ctx.state.maps?.list || []).find(x => x && x.id === cs.mapId);
  return m ? String(m.floor_id || "main") : null;
}

/** The points placed on floorId, at their metres (one saved before its floor was kept: its plan's floor). */
function _floorPoints(ctx, pts, floorId) {
  const planFloor = new Map((ctx.state.maps?.list || []).filter(Boolean).map(m => [m.id, String(m.floor_id || "main")]));
  return (pts || []).filter(p => p && Number.isFinite(p.x_m) && Number.isFinite(p.y_m)
    && (p.floor_id ? p.floor_id === floorId : planFloor.get(p.map_id) === floorId));
}

/** The floor's plans with a scale: a placement that converts to metres (a LiDAR scan's too). */
function _measuredPlans(ctx, floorId) {
  return PV.measuredPlans(ctx.state.model, ctx.state.maps?.list, floorId);
}

/** The floor's rooms (FD.roomShapes): the map of the house's, and those traced only on its plans with a scale, in
 *  metres as "Put it on the map" would write them (plan_viewer.js floorRooms): on a floor partly put on the map, a
 *  tap in a room still on its plan only is in that room. */
function _floorRooms(ctx, floorId) {
  return FD.roomShapes(_floorGeo(ctx, floorId), floorId);
}

/** Those rooms as room_geometry_m has them (plan_viewer.js floorRooms): the Radio verifier draws and files by them. */
function _floorGeo(ctx, floorId) {
  return PV.floorRooms(ctx.state.model, ctx.state.maps?.list, floorId);
}

/** A floor's drawing: its rooms (_floorRooms), the drawing's box in metres vb holding every spot of `extra`, vbH (its
 *  height when 100 wide, as _fitPlanToWindow takes it), and its rooms as _detectRoom and _roomCentroid read a plan's
 *  room_bounds (rb), here in metres. With no room at all, `outline`: each plan with a scale's outline in metres, which
 *  the box holds, to tap on (_outlineSvg). */
function _floorPlan(ctx, floorId, extra) {
  const rooms = _floorRooms(ctx, floorId);
  const tfs = ctx.state.model?.map_transforms || {};
  const outline = rooms.length ? [] : _measuredPlans(ctx, floorId).map(m => [[0, 0], [1, 0], [1, 1], [0, 1]].map(([u, v]) => mapFracToMetres(tfs[m.id], u, v)));
  const vb = FD.viewBox(rooms, null, null, [...(extra || []), ...outline.flat()]);
  const bounds = {};
  for (const r of rooms) bounds[r.name] = r.circle ? { type: "circle", cx: r.circle[0], cy: r.circle[1], r: r.circle[2] } : { type: "poly", points: r.poly };
  return { rooms, vb, vbH: (vb[3] / vb[2]) * 100, rb: { room_bounds: bounds }, outline };
}

/** A floor drawing's plan outlines (F.outline), dashed, under what is drawn over them (u: houseSvg's). */
const _outlineSvg = (F, u) => F.outline.map(o => `<polygon data-cal-outline="1" points="${o.map(p => `${FD.q(p[0])},${FD.q(p[1])}`).join(" ")}" fill="rgba(96,165,250,0.06)" stroke="#60a5fa" stroke-width="${FD.q(0.3 * u)}" stroke-dasharray="${FD.q(1.5 * u)} ${FD.q(1 * u)}"/>`).join("");

/** A spot in metres as a fraction of the floor's drawing (F: _floorPlan's), as the coverage grid takes it. */
const _drawingFrac = (F, x, y) => ({ x_frac: (x - F.vb[0]) / F.vb[2], y_frac: (y - F.vb[1]) / F.vb[3] });

/** The plan a point at (x, y) m on floorId is also kept on (map_id, x_frac, y_frac: what the plan editor draws, a
 *  plan's Clear deletes, carry-along moves, a plan's coverage and its scale check count), and where on it: only a plan
 *  whose picture holds the spot. Of the floor's measured plans (never a LiDAR scan's, kind "scan"): first one with the
 *  point's room traced on it, then the plan picked in Beacon and floor, then any; the first of those the spot is on
 *  (0..1 both ways). {id, x, y}, or null: no plan holds it, and the point is saved in metres alone (map_id none), as
 *  the robovac's and pinned beacons' points are. Never pulled to a plan's edge. Pin & Listen, Roam and the Radio
 *  verifier save with it. */
function _planFrac(ctx, mapId, floorId, x, y, room) {
  const tfs = ctx.state.model?.map_transforms || {};
  const plans = _measuredPlans(ctx, floorId).filter(m => m.kind !== "scan");
  const hasRoom = (m) => !!room && !!m.room_bounds && Object.prototype.hasOwnProperty.call(m.room_bounds, room);
  for (const plan of [...plans.filter(hasRoom), ...plans.filter(m => m.id === mapId), ...plans]) {
    const f = metresToMapFrac(tfs[plan.id], x, y);
    if (f && f[0] >= 0 && f[0] <= 1 && f[1] >= 0 && f[1] <= 1) return { id: plan.id, x: f[0], y: f[1] };
  }
  return null;
}

/** The house's held-out room scoreboard (loo_accuracy.room_confusion) for the rooms drawn on this floor (F). */
function _floorConf(roomConf, F) {
  if (!roomConf) return null;
  const on = (r) => Object.prototype.hasOwnProperty.call(F.rb.room_bounds, r);
  return { ...roomConf, rooms: Object.fromEntries(Object.entries(roomConf.rooms || {}).filter(([r]) => on(r))),
           confusion_pairs: (roomConf.confusion_pairs || []).filter(p => on(p.true_room)) };
}

// The steps' names in the panel's language: a function, read when drawn.
const CALIB_WIZARD_STEPS = () => [
  { n: 1, id: "tune",  label: t("Check receiver positions") },
  { n: 2, id: "setup", label: t("Choose your device") },
  { n: 3, id: "roam",  label: t("Walk your home") },
  { n: 4, id: "model", label: t("Compute your model") },
  { n: 5, id: "finish", label: t("Finish") },
];
const CALIB_TAB_BY_STEP = { 1: "tune", 2: "setup", 3: "roam", 4: "model" };

function _calibWizardFooter(ctx, el, w, opts) {
  opts = opts || {};
  const bar = el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-top:14px;gap:10px;flex-wrap:wrap" });
  const left = el("div", {});
  if (w.step > 1) {
    const b = el("button", { class: "btn inline" }, t("← Back"));
    b.addEventListener("click", () => { w.step -= 1; ctx.actions.renderRooms(); });
    left.appendChild(b);
  }
  bar.appendChild(left);
  const right = el("div", { style: "display:flex;gap:8px" });
  if (opts.skip) {
    const sk = el("button", { class: "btn inline", style: "color:#94a3b8" }, opts.skipLabel || t("Skip for now"));
    sk.addEventListener("click", () => { w.step += 1; ctx.actions.renderRooms(); });
    right.appendChild(sk);
  }
  if (opts.next !== false) {
    const nx = el("button", { class: "btn primary" }, opts.nextLabel || t("Next →"));
    nx.addEventListener("click", () => { w.step += 1; ctx.actions.renderRooms(); });
    right.appendChild(nx);
  }
  bar.appendChild(right);
  return bar;
}

function _calibWizardTune(ctx, el, cs, calData, w) {
  const wrap = el("div", {});
  wrap.appendChild(el("div", { class: "muted", style: "margin-bottom:10px;line-height:1.5" },
    t("Optional, but worth a look before you start walking: drag any receiver marker that isn't quite where the real device is mounted. This step is about receiver positions, not signal samples — nothing here is collected or timed.")));
  wrap.appendChild(_tuneTab(ctx, el, cs, calData));
  wrap.appendChild(_calibWizardFooter(ctx, el, w, { skip: true, skipLabel: t("Skip — positions look fine") }));
  return wrap;
}

function _calibWizardSetup(ctx, el, cs, calData, w) {
  const wrap = el("div", {});
  const fid = _calFloorId(ctx, cs);
  const ready = !!(cs.deviceId && fid && _floorDrawn(ctx, fid));
  wrap.appendChild(el("div", { class: "muted", style: "margin-bottom:10px;line-height:1.5" },
    t("Pick the phone or tag you'll carry while you walk, and which floor you're calibrating. Both are needed before the next step — Roam has nothing to show without them.")));
  wrap.appendChild(_setup(ctx, el, cs, calData));
  wrap.appendChild(_calibWizardFooter(ctx, el, w, { next: ready, nextLabel: t("Next →") }));
  if (!ready) {
    wrap.appendChild(el("div", { class: "muted", style: "font-size:11px;margin-top:6px;text-align:right" },
      cs.deviceId && fid ? t("Draw this floor's rooms (above) to continue.") : t("Choose a device and a floor above to continue.")));
  }
  return wrap;
}

function _calibWizardRoam(ctx, el, cs, calData, w) {
  const wrap = el("div", {});
  const pts = _floorPoints(ctx, calData.points, _calFloorId(ctx, cs));
  wrap.appendChild(el("div", { class: "muted", style: "margin-bottom:10px;line-height:1.5" },
    t("Walk to the blue crosshair, stand still, and press collect — the map tells you where to go next, and fills in as you cover the floor.") + " " +
    t("There's no fixed number of points; more is always better, but the coverage bar below is a fair guide. Prefer tapping the map yourself instead of being guided? Click ✕ Exit guide above, then the Pin & Listen tab — it does the same collection without the guidance.")));
  wrap.appendChild(_roam(ctx, el, cs, calData));
  wrap.appendChild(_calibWizardFooter(ctx, el, w, {
    skip: pts.length === 0, skipLabel: t("Skip — I'll collect points later"),
  }));
  return wrap;
}

function _calibWizardModel(ctx, el, cs, calData, w) {
  const wrap = el("div", {});
  wrap.appendChild(el("div", { class: "muted", style: "margin-bottom:10px;line-height:1.5" },
    t("Click Compute Model to fit the path-loss curves and run cross-validation against the points you just collected. The Est. Accuracy figure is how far off the model's guess was, on average, when tested against points it wasn't shown.")));
  wrap.appendChild(_modelTab(ctx, el, cs, calData));
  wrap.appendChild(_calibWizardFooter(ctx, el, w, { nextLabel: t("Finish →") }));
  return wrap;
}

function _calibWizardFinish(ctx, el, cs, calData) {
  const wrap = el("div", { class: "card" });
  const pts = calData.points || [];
  const mapPts = _floorPoints(ctx, pts, _calFloorId(ctx, cs));
  const model = calData.model || {};
  const loo = model.loo_accuracy;
  const accM = loo && typeof loo.mean_error_m === "number" ? loo.mean_error_m.toFixed(1) : null;

  wrap.appendChild(el("div", { style: "font-weight:700;font-size:16px;margin-bottom:8px" }, t("Calibration is underway")));
  wrap.appendChild(el("div", { class: "muted", style: "margin-bottom:14px;line-height:1.6" },
    tn(mapPts.length, "1 point on this floor, {total} total across the house.", "{n} points on this floor, {total} total across the house.", { total: pts.length }) + " " +
    (accM ? t("Estimated accuracy: ~{m}m.", { m: accM }) : t("Compute a model once you have a handful of points to see an accuracy estimate.")) + " " +
    t("Calibration isn't a one-time thing — walk more of the house, or redo a room that reads oddly, any time from the ordinary Calibration tabs.")));
  const row = el("div", { style: "display:flex;gap:10px;flex-wrap:wrap" });
  const qaBtn = el("button", { class: "btn primary" }, t("See detailed quality report →"));
  qaBtn.addEventListener("click", () => {
    ctx.state._calibWizard = null;
    ctx.state.view = "qa";
    ctx.actions.renderRooms();
  });
  // QA is a More tools screen for installers: not a step out of Basic
  // (views/focus.js expertLinks). The tabs here are the same in every mode.
  if (FOCUS.expertLinks(ctx.state)) row.appendChild(qaBtn);
  const anotherBtn = el("button", { class: "btn inline" }, t("+ Calibrate another floor"));
  anotherBtn.addEventListener("click", () => {
    cs.mapId = null;
    cs._floorId = null;
    ctx.state._calibWizard = { step: 2, from: ctx.state._calibWizard && ctx.state._calibWizard.from };
    ctx.actions.renderRooms();
  });
  row.appendChild(anotherBtn);
  const doneBtn = el("button", { class: "btn inline" }, t("Done"));
  doneBtn.addEventListener("click", () => {
    cs.tab = (ctx.state._calibWizard && ctx.state._calibWizard.from) || "model";
    ctx.state._calibWizard = null;
    ctx.actions.renderRooms();
  });
  row.appendChild(doneBtn);
  wrap.appendChild(row);
  return wrap;
}

function _calibWizard(ctx, el, cs, calData) {
  const w = ctx.state._calibWizard;

  // Every step past Setup needs a device and a floor — Roam and Model both
  // read from cs.deviceId and the floor the same way the ordinary tabs do.
  const _fid = _calFloorId(ctx, cs);
  const ready = !!(cs.deviceId && _fid && _floorDrawn(ctx, _fid));
  if (w.step === 2 && ready) w.step = 3;   // chosen — move on without a click
  if (w.step > 2 && !ready) w.step = 2;    // lost/never had it — go back

  // cs.tab is what the ORDINARY (non-wizard) tab bar reads to pick a
  // sub-view — keep it pointed at whichever one this step is showing, so
  // exiting the wizard (or a stray render before it's closed) lands on the
  // matching tab instead of wherever cs.tab was last left. Finish (step 5)
  // has no tab of its own, so it's deliberately excluded from this map and
  // cs.tab is left wherever it already was — Model, most likely.
  if (CALIB_TAB_BY_STEP[w.step]) cs.tab = CALIB_TAB_BY_STEP[w.step];

  // Opt-in usage report: which step was REACHED, once per distinct visit —
  // same dedup-against-last-counted-step guard the Mapping Setup Wizard uses.
  if (w._telemetryStep !== w.step) {
    w._telemetryStep = w.step;
    if (ctx.actions.telemetryEvent) {
      if (w.step === 1) ctx.actions.telemetryEvent("wizard_calib_step_tune");
      else if (w.step === 2) ctx.actions.telemetryEvent("wizard_calib_step_setup");
      else if (w.step === 3) ctx.actions.telemetryEvent("wizard_calib_step_roam");
      else if (w.step === 4) ctx.actions.telemetryEvent("wizard_calib_step_model");
      else if (w.step === 5) ctx.actions.telemetryEvent("wizard_calib_step_finish");
    }
  }

  const root = el("div", {});

  const head = el("div", { class: "card", style: "margin-bottom:12px" });
  const hrow = el("div", { style: "display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px" });
  hrow.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px" }, [
    el("div", { style: "font-weight:700;font-size:16px" }, t("Guided calibration")),
    ctx.helpers.helpBtn("calibration_guided"),
  ]));
  // Label/title spell out what this does, not just its name: the wizard
  // fully replaces the ordinary tab bar while open (see render() above), so
  // this is the ONLY way back to Pin & Listen or any other non-wizard tab —
  // a real user got stuck here (GitHub #69) with no idea "Exit guide" was
  // the door out.
  const closeBtn = el("button", {
    class: "btn inline", style: "font-size:12px",
    title: t("Close the wizard and return to the full Calibration tabs (Tune, Beacon Tune, Pin & Listen, Roam, Model)"),
  }, t("✕ Exit guide → full tabs"));
  closeBtn.addEventListener("click", () => {
    if (w.step < 5 && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("wizard_calib_exited_early");
    if (w.from) cs.tab = w.from;   // opened from Results: back there
    ctx.state._calibWizard = null;
    ctx.actions.renderRooms();
  });
  hrow.appendChild(closeBtn);
  head.appendChild(hrow);

  const dots = el("div", { style: "display:flex;gap:6px;margin-top:12px" });
  const stepList = el("div", { style: "display:flex;flex-wrap:wrap;gap:4px;margin-top:8px" });
  for (const s of CALIB_WIZARD_STEPS()) {
    const isCurrent = s.n === w.step;
    const reachable = s.n <= 2 || ready;
    dots.appendChild(el("div", { style: `flex:1;height:4px;border-radius:2px;background:${s.n < w.step ? "#52b788" : isCurrent ? "#5eead4" : "#1b3526"}` }));
    const chip = el("button", {
      class: "btn inline" + (isCurrent ? " primary" : ""),
      style: `font-size:11px;padding:3px 10px;` + (reachable ? "" : "opacity:.4;cursor:not-allowed"),
    }, `${s.n}. ${s.label}`);
    chip.disabled = !reachable;
    if (reachable) chip.addEventListener("click", () => { w.step = s.n; ctx.actions.renderRooms(); });
    stepList.appendChild(chip);
  }
  head.appendChild(dots);
  head.appendChild(stepList);
  root.appendChild(head);

  const body = el("div", {});
  if (w.step === 1) body.appendChild(_calibWizardTune(ctx, el, cs, calData, w));
  else if (w.step === 2) body.appendChild(_calibWizardSetup(ctx, el, cs, calData, w));
  else if (w.step === 3) body.appendChild(_calibWizardRoam(ctx, el, cs, calData, w));
  else if (w.step === 4) body.appendChild(_calibWizardModel(ctx, el, cs, calData, w));
  else body.appendChild(_calibWizardFinish(ctx, el, cs, calData));
  root.appendChild(body);

  return root;
}

// ── Searchable single-select (touch-friendly replacement for long native <select>) ─
// Visual/UX precedent: views/follow.js:_buildSelector (text input, clear affordance,
// popup results, robust focus/blur/tap handling). Scoped to calibration so follow.js
// stays untouched. Caller keeps its own eligibility, ordering, stable ids, labels,
// and state updates; this helper only renders, filters, and picks.
//
// Keyboard + screen-reader support restores what the native <select> gave for
// free: ArrowUp/ArrowDown move through results, Enter picks, Escape closes,
// and the input/list/rows carry combobox/listbox/option roles.
let _calibSelSeq = 0;
function _calibSearchSelect(opts) {
  const items = opts.items || [];
  const currentId = opts.currentId || "";
  const currentUpper = String(currentId || "").toUpperCase();
  const placeholder = opts.placeholder || t("Search…");
  const emptyText = opts.emptyText || t("No matches");
  const noItemsText = opts.noItemsText || t("No options available");
  const onPick = opts.onPick;
  const onClear = opts.onClear;
  const showClear = opts.showClear !== false && !!currentId;

  const currentItem = items.find((it) =>
    it.group === "raw" ? it.id === currentUpper : it.id === currentId
  );

  const selSeq = (++_calibSelSeq);
  const listId = "calib-beacon-list-" + selSeq;

  const wrap = document.createElement("div");
  wrap.style.cssText = "position:relative;margin-bottom:10px";

  const input = document.createElement("input");
  input.type = "text";
  input.placeholder = currentItem ? currentItem.label : placeholder;
  input.className = "select";
  input.style.cssText = "width:100%;box-sizing:border-box;cursor:text";
  input.value = "";
  input.setAttribute("autocomplete", "off");
  input.setAttribute("spellcheck", "false");
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-controls", listId);
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-label", t("Beacon device"));

  const clearBtn = document.createElement("button");
  clearBtn.textContent = "×";
  clearBtn.title = t("Clear selection");
  clearBtn.type = "button";
  clearBtn.setAttribute("aria-label", t("Clear selection"));
  clearBtn.style.cssText = "position:absolute;right:8px;top:50%;transform:translateY(-50%);background:none;border:none;color:#94a3b8;font-size:18px;cursor:pointer;padding:2px 6px;display:" + (showClear ? "block" : "none");
  if (showClear && onClear) {
    clearBtn.addEventListener("click", (ev) => { ev.stopPropagation(); onClear(); });
  }

  const list = document.createElement("div");
  list.style.cssText = "position:absolute;left:0;right:0;top:100%;max-height:280px;overflow-y:auto;background:#1b3526;border:1px solid #2d4a38;border-radius:0 0 8px 8px;z-index:100;display:none";
  list.id = listId;
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", t("Matching devices"));

  // Selectable rows currently rendered (headers/empty notes excluded), in order.
  let visibleRows = [];
  let visibleIds = [];
  let visibleIsCur = [];
  let highlighted = -1;

  const _setExpanded = (open) => {
    input.setAttribute("aria-expanded", open ? "true" : "false");
  };

  const _paintHighlight = () => {
    visibleRows.forEach((row, idx) => {
      if (idx === highlighted) {
        row.style.background = "#1b3526";
      } else if (visibleIsCur[idx]) {
        row.style.background = "#1a3a2a";
      } else {
        row.style.background = "";
      }
    });
    if (highlighted >= 0 && visibleRows[highlighted]) {
      input.setAttribute("aria-activedescendant", visibleRows[highlighted].id);
      const hi = visibleRows[highlighted];
      if (hi && hi.scrollIntoView) {
        try { hi.scrollIntoView({ block: "nearest" }); } catch (_e) { /* layout not available */ }
      }
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  };

  const _close = () => {
    list.style.display = "none";
    highlighted = -1;
    input.removeAttribute("aria-activedescendant");
    _setExpanded(false);
  };

  const _pick = (id) => {
    _close();
    input.value = "";
    if (onPick) onPick(id);
  };

  const _row = (text, isHeader) => {
    const d = document.createElement("div");
    if (isHeader) {
      d.style.cssText = "padding:6px 12px;font-size:11px;color:#64748b;background:#071008;position:sticky;top:0";
      d.setAttribute("role", "presentation");
    } else {
      d.style.cssText = "padding:8px 12px;font-size:13px;color:#e2e8f0;cursor:pointer;border-bottom:1px solid #1b3526";
    }
    d.textContent = text;
    return d;
  };

  const _renderList = (query) => {
    list.innerHTML = "";
    visibleRows = [];
    visibleIds = [];
    visibleIsCur = [];
    highlighted = -1;
    input.removeAttribute("aria-activedescendant");
    const q = (query || "").toLowerCase().trim();
    const filtered = q ? items.filter((i) => i.search.includes(q)) : items;
    if (!filtered.length) {
      const note = _row(q ? emptyText : noItemsText, true);
      // A presentational row is silent to screen readers; announce it.
      note.setAttribute("role", "status");
      note.setAttribute("aria-live", "polite");
      list.appendChild(note);
      return;
    }
    // Preserve the native optgroup cue when unfiltered and both groups exist.
    const hasTracked = filtered.some((i) => i.group !== "raw");
    const hasRaw = filtered.some((i) => i.group === "raw");
    const grouped = !q && hasTracked && hasRaw;
    const _addRow = (item) => {
      const row = _row(item.label, false);
      const isCur = item.group === "raw" ? item.id === currentUpper : item.id === currentId;
      const idx = visibleRows.length;
      row.setAttribute("data-row", "1");
      row.setAttribute("role", "option");
      row.id = listId + "-opt-" + idx;
      row.setAttribute("aria-selected", isCur ? "true" : "false");
      row.addEventListener("mouseenter", () => { highlighted = idx; _paintHighlight(); });
      row.addEventListener("mouseleave", () => { _paintHighlight(); });
      row.addEventListener("mousedown", (ev) => { ev.preventDefault(); _pick(item.id); });
      if (isCur) row.style.cssText += ";background:#1a3a2a;color:#52b788;font-weight:600";
      list.appendChild(row);
      visibleRows.push(row);
      visibleIds.push(item.id);
      visibleIsCur.push(isCur);
    };
    if (grouped) {
      const tracked = filtered.filter((i) => i.group !== "raw").slice(0, 50);
      const raw = filtered.filter((i) => i.group === "raw").slice(0, 50);
      for (const it of tracked) _addRow(it);
      if (raw.length) {
        list.appendChild(_row(t("── Raw BLE advertisements ──"), true));
        for (const it of raw) _addRow(it);
      }
    } else {
      for (const item of filtered.slice(0, 50)) _addRow(item);
    }
    // Typing is intent: highlight the top match so Enter picks it. A bare
    // focus (empty query) highlights nothing, so Enter can never silently
    // pick the strongest device the way an implicit row-0 fallback would.
    if (q && visibleRows.length) { highlighted = 0; _paintHighlight(); }
  };

  const _open = () => {
    _renderList(input.value);
    list.style.display = "block";
    _setExpanded(true);
  };

  input.addEventListener("focus", () => { _open(); });
  input.addEventListener("input", () => { _open(); });
  input.addEventListener("blur", () => { setTimeout(() => { _close(); }, 150); });
  input.addEventListener("keydown", (ev) => {
    const key = ev.key || "";
    const open = list.style.display !== "none";
    if (!open) {
      // Native select opens on arrows; match that so keyboard users can start here.
      if (key === "ArrowDown" || key === "ArrowUp") {
        ev.preventDefault();
        _open();
      }
      return;
    }
    if (key === "ArrowDown") {
      ev.preventDefault();
      if (!visibleRows.length) return;
      highlighted = Math.min(highlighted + 1, visibleRows.length - 1);
      _paintHighlight();
    } else if (key === "ArrowUp") {
      ev.preventDefault();
      if (!visibleRows.length) return;
      highlighted = highlighted <= 0 ? 0 : highlighted - 1;
      _paintHighlight();
    } else if (key === "Home") {
      ev.preventDefault();
      if (!visibleRows.length) return;
      highlighted = 0;
      _paintHighlight();
    } else if (key === "End") {
      ev.preventDefault();
      if (!visibleRows.length) return;
      highlighted = visibleRows.length - 1;
      _paintHighlight();
    } else if (key === "Enter") {
      ev.preventDefault();
      // Only a highlighted row picks — never an implicit first row.
      const id = highlighted >= 0 ? visibleIds[highlighted] : undefined;
      if (id !== undefined) _pick(id);
    } else if (key === "Escape") {
      ev.preventDefault();
      _close();
      input.blur();
    }
  });

  wrap.appendChild(input);
  wrap.appendChild(clearBtn);
  wrap.appendChild(list);
  return wrap;
}

// ── Setup tab ─────────────────────────────────────────────────────────────────
// A device's id in the Setup list: private_ble → canonical_id (irk:...),
// ibeacon → key, else → address/entity_id.
function _setupStableId(o) {
  return o.kind === "private_ble" ? (o.canonical_id || o.address || "")
       : o.kind === "ibeacon"     ? (o.key || o.address || "")
       : (o.address || o.entity_id || "");
}

// The devices the Setup tab offers from a snapshot: tracked BLE objects, then
// raw advertisements from addresses those do not cover, strongest first.
function _setupDevices(ctx, snap) {
  // Device selector — merge objects.list + raw advertisements so the user can pick ANY BLE device
  const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
  const _setupIsScanner = ctx.helpers.isScanner;
  const bleObjs = ((HELD.withHeld(ctx, snap?.objects, undefined, { always: true }) || {}).list || [])
    .filter(o => {
      if (o.kind !== "ble" && o.kind !== "entity" && o.kind !== "private_ble" && o.kind !== "ibeacon") return false;
      if (_setupIsScanner(o)) return false;
      if (_quietMode && !o.user_label && !o.identified && !ctx.actions.followedHas(o.address || o.key || "")) return false;
      return true;
    })
    .sort((a, b) => (b.rssi || -100) - (a.rssi || -100));

  // Build unique-address map from raw advertisements (one entry per MAC)
  const _setupScannerAddrs = ctx.helpers.scannerAddrs();
  const adAddrMap = {};
  for (const ad of (snap?.ble?.advertisements || [])) {
    const addr = (ad.address || "").toUpperCase();
    if (!addr) continue;
    if (_setupScannerAddrs.has(addr)) continue;
    if (!adAddrMap[addr]) {
      adAddrMap[addr] = { address: addr, name: ad.name || addr, rssi: ad.rssi };
    } else if ((ad.rssi || -200) > (adAddrMap[addr].rssi || -200)) {
      adAddrMap[addr].rssi = ad.rssi;
    }
  }
  // Only show addresses not already covered by bleObjs (include all_addresses for rotating-MAC devices)
  const knownAddrs = new Set();
  for (const o of bleObjs) {
    if (o.address) knownAddrs.add(o.address.toUpperCase());
    for (const a of (o.all_addresses || [])) { if (a) knownAddrs.add(String(a).toUpperCase()); }
  }
  const adOnlyDevices = Object.values(adAddrMap).filter(d => !knownAddrs.has(d.address));
  adOnlyDevices.sort((a, b) => (b.rssi || -200) - (a.rssi || -200));
  return { bleObjs, adOnlyDevices, _quietMode };
}

// What the Setup tab's lists were drawn from (#88): the radios (tuneRadioSig)
// and whether any device was offered (the list, or "isn't reporting any BLE
// devices yet"). Not which devices: in a real house addresses come and go on
// most polls, and each redraw drops keyboard focus and a text selection.
function _setupSig(state, bleObjs, adOnlyDevices) {
  return tuneRadioSig(state) + "|" + (bleObjs.length + adOnlyDevices.length > 0);
}

function _setup(ctx, el, cs, calData) {
  const { radioShortId, scannerStatus } = ctx.helpers;
  const _sid = (source) => radioShortId ? radioShortId(source || "") : "";
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;

  // How-it-works explainer
  wrap.appendChild(el("div", { class: "card", style: "border-color:#52b788" }, [
    el("div", { style: "font-weight:700;font-size:14px;margin-bottom:8px;color:#52b788" },
      t("Phone-Based Calibration (Beacon and floor)")),
    el("div", { style: "font-size:13px;line-height:1.7;color:#b0c4b1" }, [
      el("div", {}, t("This tab configures phone-based calibration (Pin & Listen / Roam).")),
      el("div", { style: "margin-top:4px" }, t("1. Your phone broadcasts BLE. The house receivers hear it.")),
      el("div", { style: "margin-top:4px" }, t("2. You stand at a known spot on the map and tap it.")),
      el("div", { style: "margin-top:4px" }, t("3. PadSpan records the RSSI fingerprint — which receivers saw you and how strongly.")),
      el("div", { style: "margin-top:4px" }, t("4. Repeat at 10–20 locations spread across each floor.")),
      el("div", { style: "margin-top:4px" }, t("All calibration methods (Tune, Beacon Tune, Pin & Listen, Roam) feed the same model.")),
    ]),
  ]));

  const { bleObjs, adOnlyDevices, _quietMode } = _setupDevices(ctx, snap);
  const allDevices = bleObjs.length + adOnlyDevices.length;

  const deviceCard = el("div", { class: "card" });
  deviceCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:8px" }, t("Beacon Device")));
  deviceCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("Select the phone or tag that will act as your calibration beacon. It must be visible to your receivers (Bluetooth on, HA companion app running).")));

  if (allDevices) {
    const deviceItems = [];
    // Tracked objects — use stable identifiers for rotating-MAC devices
    for (const o of bleObjs) {
      const stableId = _setupStableId(o);
      const label = pickName(o, stableId) + (o.rssi ? ` (${o.rssi} dBm)` : "") + (o.kind === "private_ble" ? " [Private BLE]" : o.kind === "ibeacon" ? " [iBeacon]" : "");
      deviceItems.push({ id: stableId, label, search: `${label} ${stableId}`.toLowerCase(), group: "tracked" });
    }
    // Raw advertisement devices not already in objects.list (hidden in quiet mode)
    if (adOnlyDevices.length && !_quietMode) {
      for (const d of adOnlyDevices) {
        const label = (d.name !== d.address ? d.name + "  " : "") + d.address + (d.rssi ? ` (${d.rssi} dBm)` : "");
        deviceItems.push({ id: d.address, label, search: `${label} ${d.address}`.toLowerCase(), group: "raw" });
      }
    }
    const pickDevice = (value) => {
      cs.deviceId = value;
      const obj = bleObjs.find(o => _setupStableId(o) === value);
      cs.deviceLabel = obj ? (obj.user_label || obj.name || value) : value;
      ctx.actions.renderRooms();
    };
    deviceCard.appendChild(_calibSearchSelect({
      items: deviceItems,
      currentId: cs.deviceId || "",
      placeholder: cs.deviceId ? "" : t("Search devices…"),
      emptyText: t("No matches"),
      noItemsText: t("No devices available"),
      onPick: pickDevice,
      onClear: () => pickDevice(""),
    }));
  } else {
    deviceCard.appendChild(el("div", { style: "font-size:12px;color:#f59e0b;margin-bottom:10px" },
      _noLiveDataText(ctx,
        t("No BLE devices visible in snapshot. Switch to Live mode and ensure Bluetooth is active on your phone."),
        t("Home Assistant isn't reporting any BLE devices yet. Make sure Bluetooth is active on your phone and your receivers are online."))));
  }

  // Manual MAC entry
  const manualRow = el("div", { style: "display:flex;gap:8px;align-items:center;margin-bottom:6px" });
  const macInput = document.createElement("input");
  macInput.type = "text";
  macInput.placeholder = t("Or enter MAC / entity_id manually…");
  macInput.style.cssText = "flex:1;font-family:monospace;font-size:12px;";
  macInput.value = cs.deviceId || "";
  const applyBtn = el("button", { class: "btn inline" }, t("Use"));
  applyBtn.addEventListener("click", () => {
    if (macInput.value.trim()) {
      cs.deviceId = macInput.value.trim();
      cs.deviceLabel = cs.deviceId;
      ctx.actions.renderRooms();
    }
  });
  manualRow.appendChild(macInput);
  manualRow.appendChild(applyBtn);
  deviceCard.appendChild(manualRow);

  // Drawn once from this snapshot, like the Tune tab (see there): wizard
  // step 2 kept saying "isn't reporting any Bluetooth scanners / BLE devices
  // yet", Next hidden, after both had arrived (#88). The poll asks this and
  // redraws when the radios change or the device list fills or empties —
  // never while a typed MAC waits for "Use".
  const _setupSigDrawn = _setupSig(ctx.state, bleObjs, adOnlyDevices);
  ctx.state._calibLiveChanged = () => {
    if (macInput.value !== (cs.deviceId || "")) return false;
    const d = _setupDevices(ctx, ctx.state.live && ctx.state.live.snapshot);
    return _setupSig(ctx.state, d.bleObjs, d.adOnlyDevices) !== _setupSigDrawn;
  };

  // Resolve selected device's advertisements (used by both status box and radio status)
  const _beaconResult = (cs.deviceId && snap) ? _findBeaconAds(snap, cs.deviceId) : { myAds: [], perRadio: {}, targetAddr: "" };

  // Show selected device live data using advertisements for real per-radio RSSI
  if (cs.deviceId && snap) {
    const { perRadio, targetAddr } = _beaconResult;
    const radioCount = Object.keys(perRadio).length;
    const _did = cs.deviceId;
    const obj = (snap?.objects?.list || []).find(o =>
      (o.address || "").toUpperCase() === (targetAddr || _did).toUpperCase() ||
      (o.entity_id || "") === _did ||
      (o.canonical_id || "") === _did ||
      (o.key || "") === _did
    );
    if (radioCount > 0) {
      const box = el("div", { style: "background:#0a150e;border:1px solid #1b3526;border-radius:8px;padding:10px;margin-top:6px" });
      box.appendChild(el("div", { style: "font-weight:600;font-size:13px;color:#52b788;margin-bottom:6px" },
        tn(radioCount, "✓ {name} — seen by 1 radio", "✓ {name} — seen by {n} radios", { name: obj ? pickName(obj, cs.deviceId) : cs.deviceId })));
      if (obj?.room) box.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;margin-bottom:6px" }, t("Room: {room}", { room: obj.room })));
      box.appendChild(el("div", { style: "font-size:11px;color:#78909c;margin-bottom:4px" }, t("Per-radio RSSI:")));
      const sorted = Object.entries(perRadio).sort((a, b) => (b[1].rssi || -200) - (a[1].rssi || -200));
      const _setupTxPower = obj?.tx_power ?? null;
      for (const [src, info] of sorted) {
        box.appendChild(_rssiRow(el, _rxLine(ctx, src, info.name), info.rssi, null, info.age_s, _setupTxPower, _plOpts(ctx, src)));
      }
      deviceCard.appendChild(box);
    } else {
      // Check if this is a Bermuda/entity tracker with its own RSSI attribute
      const tag = (snap?.tags || []).find(t => t.entity_id === cs.deviceId);
      const entityRssi = tag?.rssi || obj?.rssi;
      const entityScanner = tag?.scanner || tag?.nearest_receiver || tag?.receiver;
      if (entityRssi || entityScanner) {
        const box = el("div", { style: "background:#0a150e;border:1px solid #3d2d0a;border-radius:8px;padding:10px;margin-top:6px" });
        box.appendChild(el("div", { style: "font-weight:600;font-size:13px;color:#fbbf24;margin-bottom:6px" },
          t("⚠ {name} — entity data only (no direct BLE advertisements)", { name: obj ? pickName(obj, cs.deviceId) : cs.deviceId })));
        if (obj?.room) box.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;margin-bottom:6px" }, t("Room: {room}", { room: obj.room })));
        if (entityRssi) box.appendChild(el("div", { style: "font-size:12px;color:#94a3b8" }, t("RSSI: {dbm} dBm (from entity attributes)", { dbm: entityRssi })));
        if (entityScanner) box.appendChild(el("div", { style: "font-size:12px;color:#94a3b8" }, t("Nearest receiver: {name}", { name: entityScanner })));
        box.appendChild(el("div", { style: "font-size:11px;color:#78909c;margin-top:8px;line-height:1.5" },
          t("This device uses private BLE (rotating MAC). To get per-radio RSSI, set up the Private BLE Device integration in HA (Settings → Devices & Services → Add → Private BLE Device), or enable iBeacon transmitter in the HA Companion App.")));
        deviceCard.appendChild(box);
      } else {
        const warnBox = el("div", { style: "font-size:12px;color:#f59e0b;margin-top:6px;padding:10px;background:#0a150e;border-radius:6px;line-height:1.6" });
        warnBox.appendChild(el("div", { style: "font-weight:600;margin-bottom:4px" }, t("⚠ \"{id}\" not seen in any radio advertisement.", { id: cs.deviceId })));
        warnBox.appendChild(el("div", {}, t("If this is a phone or watch (rotating MAC), you need one of:")));
        warnBox.appendChild(el("div", { style: "padding-left:12px;margin-top:4px" }, t("• Private BLE Device integration (Settings → Devices & Services → Add Integration)")));
        warnBox.appendChild(el("div", { style: "padding-left:12px" }, t("• HA Companion App with iBeacon transmitter enabled")));
        warnBox.appendChild(el("div", { style: "margin-top:4px" }, t("For other devices: make sure Bluetooth is on and the device is near a receiver.")));
        deviceCard.appendChild(warnBox);
      }
    }
  }
  wrap.appendChild(deviceCard);

  // Floor selector, by floor (never by plan: a plan covers only part of a floor): every floor with traced rooms or a
  // plan. cs._floorId is the floor; cs.mapId the floor's plan a saved point also keeps its place on (_planFrac).
  const maps = ctx.state.maps?.list || [];
  const mapCard = el("div", { class: "card" });
  mapCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:8px" }, t("Floor")));
  mapCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("Select which floor you're calibrating.")));
  // floor_id → its plans, and the floors with traced rooms
  const _fl = ctx.state.model?.floors || [];
  const _floorMaps = new Map();
  for (const m of maps) {
    const fid = String(m.floor_id || "main");
    if (!_floorMaps.has(fid)) _floorMaps.set(fid, []);
    _floorMaps.get(fid).push(m);
  }
  const _drawn = new Set(Object.values(ctx.state.model?.room_geometry_m || {}).filter(Boolean).map(g => String(g.floor_id || "main")));
  const _ids = [..._fl.map(f => String(f.id)), ...[..._drawn, ..._floorMaps.keys()].sort()]
    .filter((id, i, a) => a.indexOf(id) === i && (_drawn.has(id) || _floorMaps.has(id)));
  const _cur = _calFloorId(ctx, cs);
  if (_ids.length) {
    const mapSel = document.createElement("select");
    mapSel.style.width = "100%";
    const mp0 = document.createElement("option");
    mp0.value = "";
    mp0.textContent = _cur ? "" : t("— choose a floor —");
    mapSel.appendChild(mp0);
    for (const fid of _ids) {
      const f = _fl.find(x => String(x.id) === fid);
      const fMaps = _floorMaps.get(fid) || [];
      const opt = document.createElement("option");
      opt.value = `__floor__${fid}`;
      const name = f ? (f.name || fid) : fid === "__outside__" ? t("Outside") : fid;
      opt.textContent = fMaps.length ? `${name} (${tn(fMaps.length, "1 map", "{n} maps")})` : name;
      if (_cur === fid) opt.selected = true;
      mapSel.appendChild(opt);
    }

    mapSel.addEventListener("change", () => {
      const v = mapSel.value;
      if (v.startsWith("__floor__")) {
        const fid = v.replace("__floor__", "");
        const candidates = _floorMaps.get(fid) || [];
        const best = candidates.slice().sort((a, b) => {
          const ra = (a.receivers || []).length + Object.keys(a.room_bounds || {}).length;
          const rb = (b.receivers || []).length + Object.keys(b.room_bounds || {}).length;
          return rb - ra;
        })[0];
        cs.mapId = best ? best.id : "";
        cs._floorId = fid;
      } else {
        cs.mapId = "";
        cs._floorId = null;
      }
      ctx.actions.renderRooms();
    });
    mapCard.appendChild(mapSel);
  } else {
    mapCard.appendChild(el("div", { style: "font-size:12px;color:#f59e0b" },
      t("No maps uploaded yet. Upload a floor plan in Mapping first.")));
  }
  wrap.appendChild(mapCard);
  // Right under the floor it is about, not below the fold.
  const _fid = _calFloorId(ctx, cs);
  const _note = _fid ? _noRoomsCard(ctx, el, cs) : null;
  if (_note) wrap.appendChild(_note);

  // Duration setting
  const durCard = el("div", { class: "card" });
  durCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:8px" }, t("Collection Duration")));
  durCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("How long to sample RSSI at each calibration point. Sampled every 1s — 30s gives ~30 samples, 60s gives ~60. 60s recommended for best accuracy.")));
  const durRow = el("div", { style: "display:flex;gap:10px;flex-wrap:wrap" });
  for (const d of [15, 30, 60, 90]) {
    const btn = el("button", {
      class: "btn inline" + (cs.duration === d ? " on" : ""),
      style: "min-width:60px",
      onclick: () => { cs.duration = d; ctx.actions.renderRooms(); },
    }, `${d}s`);
    durRow.appendChild(btn);
  }
  durCard.appendChild(durRow);
  wrap.appendChild(durCard);

  // Radio status — show all radios and how many BLE devices each sees
  if (snap) {
    const radios = snap?.ble?.radios || [];
    const radioCard = el("div", { class: "card" });
    radioCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, t("Radio Status")));
    if (radios.length) {
      const ads = snap?.ble?.advertisements || [];
      for (const r of radios) {
        const seen = ads.filter(a => a.source === r.source).length;
        const beaconHere = cs.deviceId ? !!_beaconResult.perRadio[r.source] : false;
        // The receiver's one name (as everywhere else), its room underneath
        const sid = _sid(r.source || "");
        const displayName = (sid ? sid+" " : "") + (r.display_name || r.area_name || r.area || r.name || r.source || "?");
        const subLabel = r.display_name ? (r.area_name || r.area || "") : ((r.area_name || r.area) && r.name && r.name !== r.source ? r.name : "");
        const nameEl = el("div", { style: "flex:1;min-width:80px" }, [
          el("span", { style: "font-size:12px;font-weight:600" }, displayName),
          ...(subLabel ? [el("span", { style: "font-size:10px;color:#78909c;display:block;font-family:monospace" }, subLabel)] : []),
        ]);
        const row = el("div", { style: "display:flex;gap:8px;align-items:center;padding:4px 0;border-bottom:1px solid #0d1f12;flex-wrap:wrap" }, [
          nameEl,
          (()=>{ const ss = scannerStatus ? scannerStatus(r, ads) : {label:r.scanning?t("scanning"):t("idle"),cls:r.scanning?"badge":"badge warn",title:""}; const b = el("span",{class:ss.cls,style:"font-size:10px",title:ss.title},ss.label); if(ss.style) b.style.cssText+="font-size:10px;"+ss.style; return b; })(),
          el("span", { class: "muted", style: "font-size:11px;white-space:nowrap" }, tn(seen, "1 device", "{n} devices")),
          beaconHere ? el("span", { style: "font-size:10px;color:#52b788;white-space:nowrap" }, t("✓ beacon")) : null,
        ].filter(Boolean));
        radioCard.appendChild(row);
      }
    } else {
      radioCard.appendChild(el("div", { class: "muted", style: "font-size:12px" },
        _noLiveDataText(ctx,
          t("No radios in snapshot. Switch to Live mode."),
          t("Home Assistant isn't reporting any Bluetooth receivers yet."))));
    }
    // Total advertisement count
    const totalAds = (snap?.ble?.advertisements || []).length;
    radioCard.appendChild(el("div", { class: "muted", style: "font-size:11px;margin-top:6px" },
      tn(totalAds, "1 BLE advertisement in snapshot", "{n} total BLE advertisements in snapshot")));
    wrap.appendChild(radioCard);
  }

  // Readiness check
  const scaled = _floorDrawn(ctx, _fid);
  const ready = cs.deviceId && _fid && scaled;
  const readyCard = el("div", { class: "card", style: `border-color:${ready ? "#52b788" : "#f59e0b"}` }, [
    el("div", { style: `font-weight:700;font-size:14px;margin-bottom:6px;color:${ready ? "#52b788" : "#f59e0b"}` },
      ready ? t("✓ Ready to calibrate") : t("⚠ Setup incomplete")),
    el("div", { style: "font-size:12px;color:#94a3b8" }, [
      el("span", { style: `color:${cs.deviceId ? "#52b788" : "#f59e0b"}` },
        (cs.deviceId ? "✓" : "✗") + " " + t("Beacon device selected")),
      el("br"),
      el("span", { style: `color:${_fid ? "#52b788" : "#f59e0b"}` },
        (_fid ? "\u2713" : "\u2717") + " " + t("Floor selected")),
      ...(_fid ? [el("br"), el("span", { style: `color:${scaled ? "#52b788" : "#f59e0b"}` },
        (scaled ? "\u2713" : "\u2717") + " " + t("Floor drawn: its rooms, or a plan with a scale"))] : []),
    ]),
    ...(ready ? [
      el("button", {
        class: "btn",
        style: "margin-top:10px;width:100%",
        onclick: () => { cs.tab = "pin"; ctx.actions.renderRooms(); },
      }, t("Start Calibrating →")),
    ] : []),
  ]);
  wrap.appendChild(readyCard);

  // Progress summary
  const pts = calData.points || [];
  if (pts.length) {
    // The plans the points are kept on; one kept in metres alone (no plan) is on none.
    const mapIds = [...new Set(pts.map(p => p.map_id).filter(Boolean))];
    wrap.appendChild(el("div", { class: "card" }, [
      el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, t("Calibration Progress")),
      el("div", { style: "font-size:13px;color:#94a3b8" },
        tn(pts.length, "1 point collected", "{n} points collected") + (mapIds.length ? " " + tn(mapIds.length, "across 1 map.", "across {n} maps.") : ".")),
      el("button", {
        class: "btn inline",
        style: "margin-top:8px",
        onclick: () => { cs.tab = "model"; ctx.actions.renderRooms(); },
      }, t("View Model →")),
    ]));
  }

  return wrap;
}

// ── Pin & Listen tab ──────────────────────────────────────────────────────────
function _pinAndListen(ctx, el, cs, calData) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const floorId = _calFloorId(ctx, cs);

  if (!cs.deviceId || !floorId) {
    wrap.appendChild(el("div", { class: "card", style: "border-color:#f59e0b" }, [
      el("div", { style: "font-size:13px;color:#f59e0b;font-weight:700" }, t("Setup required")),
      el("div", { class: "muted", style: "font-size:12px;margin-top:4px" },
        t("Go back to the Beacon and floor tab and pick your beacon device and floor.")),
      el("button", {
        class: "btn", style: "margin-top:10px",
        onclick: () => { cs.tab = "setup"; ctx.actions.renderRooms(); },
      }, t("Go to Beacon and floor")),
    ]));
    return wrap;
  }

  // What the floor lacks, said; nowhere to place a point: nothing more.
  const note = _noRoomsCard(ctx, el, cs);
  if (note) wrap.appendChild(note);
  if (!_floorDrawn(ctx, floorId)) return wrap;

  // The pin is a spot in metres on its floor (cs.pinFloor; cs.pinX, cs.pinY). One left on another floor with nothing
  // collected at it goes; one being collected, or collected and not saved yet (here or in Roam), stays and is not
  // drawn here: the panel below says it can't be saved on this floor, with Discard (_buildSavePanel).
  const pinHere = !cs.pinFloor || cs.pinFloor === floorId;
  if (cs.pinX !== null && !pinHere && !cs.collecting && !cs.readings) { cs.pinX = null; cs.pinY = null; }

  // Instructions (collapsed after first point)
  const pts = calData.points || [];
  const mapPts = _floorPoints(ctx, pts, floorId);
  if (!mapPts.length) {
    wrap.appendChild(el("div", { style: "font-size:12px;color:#78909c;padding:8px 4px;line-height:1.6" },
      t("Tap anywhere on the map to place a calibration pin, then press Start Collecting. Stand still at that exact spot for the full duration.")));
  }

  // ── Interactive map: the floor drawn whole from its traced rooms ─────────
  // mapWrap is the pan/zoom viewport (gap #11, best-in-class roadmap);
  // mapInner is the transformed layer the SVG actually lives in. A tap is
  // found on the SVG's getBoundingClientRect(), which already reflects its
  // current on-screen (post-transform) box (FD.tapMetres).
  const mapWrap = el("div", { style: "position:relative;border-radius:10px;overflow:hidden;border:2px solid #1b3526;background:#0a140e;touch-action:none;cursor:grab" });
  const mapInner = el("div", { style: "position:absolute;top:0;left:0;width:100%;height:100%;transform-origin:0 0" });
  mapWrap.appendChild(mapInner);
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;

  const pin = cs.pinX !== null && pinHere ? [cs.pinX, cs.pinY] : null;
  const F = _floorPlan(ctx, floorId, [...mapPts.map(p => [p.x_m, p.y_m]), ...(pin ? [pin] : [])]);
  const vbH = F.vbH;
  // mapInner is position:absolute, so its real (content-driven) height never
  // propagates up to mapWrap — a position:relative box with no other in-flow
  // content collapses to ~0px, clipping the whole map invisible under
  // overflow:hidden. Tying mapWrap's own box to the SAME aspect ratio the
  // drawing's own viewBox uses gives it real height with no measurement.
  mapWrap.style.aspectRatio = `100 / ${vbH}`;
  _fitPlanToWindow(mapWrap, vbH, 2);

  // The floor's calibration points as dots at their metres, and the current pin.
  const esc = ctx.helpers.esc, n = FD.q;
  mapInner.innerHTML = FD.houseSvg(F.rooms, F.vb, (u) => _outlineSvg(F, u) + mapPts.map(p => {
    const sc = (p.scanner_readings || []).length;
    return `<circle data-cal-point="1" cx="${n(p.x_m)}" cy="${n(p.y_m)}" r="${n(0.8 * u)}" fill="#52b788" stroke="white" stroke-width="${n(0.25 * u)}" opacity="0.85">`
      + `<title>${esc(p.room || p.label || "")} (${esc(tn(sc, "1 receiver", "{n} receivers"))})</title></circle>`;
  }).join("") + (pin ? `<g data-cal-pin="1">`
      + `<circle cx="${n(pin[0])}" cy="${n(pin[1])}" r="${n(6 * u)}" fill="none" stroke="#f59e0b" stroke-width="${n(1.2 * u)}" stroke-dasharray="${n(1.8 * u)} ${n(1.2 * u)}" opacity="0.8"/>`
      + `<circle cx="${n(pin[0])}" cy="${n(pin[1])}" r="${n(2.4 * u)}" fill="#f59e0b" stroke="white" stroke-width="${n(0.9 * u)}"/>`
      + `<line x1="${n(pin[0])}" y1="${n(pin[1] - 6 * u)}" x2="${n(pin[0])}" y2="${n(pin[1] - 9.6 * u)}" stroke="#f59e0b" stroke-width="${n(0.9 * u)}"/></g>` : ""), 1.8);
  attachPanZoom(mapWrap, mapInner, { slot: "calibration-pin" });

  // Tap handler — must attach after setting innerHTML
  const svgEl = mapInner.querySelector("svg");
  if (svgEl && !cs.collecting) {
    svgEl.style.cursor = "crosshair";
    const onTap = (ev) => {
      // touchend: use changedTouches (the lifted finger); click: use clientX/Y directly
      const touch = (ev.changedTouches && ev.changedTouches[0]) || null;
      const m = FD.tapMetres(svgEl.getBoundingClientRect(), F.vb, touch ? touch.clientX : ev.clientX, touch ? touch.clientY : ev.clientY);
      if (!m) return;
      cs.pinX = m[0];
      cs.pinY = m[1];
      cs.pinFloor = floorId;
      cs.readings = null;
      // Auto-detect room: the floor's traced rooms, in metres
      cs.pinRoom = _detectRoom(m[0], m[1], F.rb) || "";
      ctx.actions.renderRooms();
    };
    svgEl.addEventListener("click", onTap);
    svgEl.addEventListener("touchend", (ev) => { ev.preventDefault(); onTap(ev); });
  }
  wrap.appendChild(mapWrap);

  // Map legend
  wrap.appendChild(el("div", { style: "font-size:11px;color:#78909c;text-align:center" },
    tn(mapPts.length, "1 point on this map · tap to place pin", "{n} points on this map · tap to place pin")));

  // ── Pin info panel ────────────────────────────────────────────────────────
  if (cs.pinX !== null) {
    const pinPanel = el("div", { class: "card" });

    if (cs.collecting) {
      // Active collection UI — injected as a real DOM node we can update
      const collUI = _buildCollectionUI(ctx, el, cs);
      pinPanel.appendChild(collUI);
    } else if (cs.readings) {
      // Collection done — show summary + save/discard
      pinPanel.appendChild(_buildSavePanel(ctx, el, cs, calData, floorId));
    } else {
      // Ready to collect
      pinPanel.appendChild(el("div", { style: "margin-bottom:10px" }, [
        el("div", { style: "font-weight:700;font-size:14px;margin-bottom:4px" },
          t("Pin at: {room}", { room: cs.pinRoom || t("Unknown room") })),
        el("div", { style: "font-size:12px;color:#94a3b8" },
          t("Position: {x} m × {y} m", { x: cs.pinX.toFixed(2), y: cs.pinY.toFixed(2) })),
      ]));

      // Optional label
      const lblRow = el("div", { style: "margin-bottom:10px" });
      const lblInput = document.createElement("input");
      lblInput.type = "text";
      lblInput.placeholder = t("Label (optional, e.g. \"Kitchen center\")");
      lblInput.style.width = "100%";
      lblInput.style.boxSizing = "border-box";
      lblInput.value = cs.pinLabel || "";
      lblInput.addEventListener("input", () => { cs.pinLabel = lblInput.value; });
      lblRow.appendChild(lblInput);
      pinPanel.appendChild(lblRow);

      // Live beacon signal status
      const { perRadio: pinPerRadio } = _findBeaconAds(snap, cs.deviceId);
      const pinRadioCount = Object.keys(pinPerRadio).length;
      // Resolve TX power from selected object (iBeacon tx_power field) for distance estimate
      const _pinObj = (snap?.objects?.list || []).find(o =>
        (o.key || "") === cs.deviceId || (o.address || "").toUpperCase() === (cs.deviceId || "").toUpperCase() ||
        (o.entity_id || "") === cs.deviceId || (o.canonical_id || "") === cs.deviceId);
      const _pinTxPower = _pinObj?.tx_power ?? null;
      const signalBox = el("div", { style: `padding:8px 10px;border-radius:8px;margin-bottom:10px;background:#071008;border:1px solid ${pinRadioCount > 0 ? "#1b3526" : "#7d5c2b"}` });
      if (pinRadioCount > 0) {
        signalBox.appendChild(el("div", { style: "font-size:12px;color:#52b788;font-weight:600;margin-bottom:4px" },
          tn(pinRadioCount, "✓ Beacon visible on 1 radio", "✓ Beacon visible on {n} radios")));
        const sorted = Object.entries(pinPerRadio).sort((a, b) => (b[1].rssi || -200) - (a[1].rssi || -200));
        for (const [src, info] of sorted) {
          signalBox.appendChild(_rssiRow(el, _rxLine(ctx, src, info.name), info.rssi, null, info.age_s, _pinTxPower, _plOpts(ctx, src)));
        }
      } else {
        signalBox.appendChild(el("div", { style: "font-size:12px;color:#f59e0b;font-weight:600" },
          t("⚠ Beacon not currently detected by any radio")));
        signalBox.appendChild(el("div", { class: "muted", style: "font-size:11px;margin-top:3px" },
          t("Collection will start but may capture no data. Verify beacon is broadcasting.")));
      }
      pinPanel.appendChild(signalBox);
      pinPanel.appendChild(calTips(el));

      // Start button
      const startBtn = el("button", {
        class: "btn",
        style: "width:100%;font-size:15px;padding:12px",
      }, t("▶  Start Collecting ({s}s)", { s: cs.duration }));
      startBtn.addEventListener("click", () => _startCollection(ctx, cs, snap));
      pinPanel.appendChild(startBtn);
    }

    wrap.appendChild(pinPanel);
  }

  return wrap;
}

// ── Collection UI ─────────────────────────────────────────────────────────────
function _buildCollectionUI(ctx, el, cs) {
  const wrap = el("div", { id: "collect-ui" });
  wrap.appendChild(el("div", { style: "font-weight:700;font-size:15px;text-align:center;margin-bottom:10px" },
    t("Collecting — hold still!")));

  // Countdown — updated by collection loop via direct DOM ref stored on cs
  const timerDiv = el("div", {
    id: "collect-timer",
    style: "font-size:48px;font-weight:900;text-align:center;color:#52b788;font-family:monospace;margin-bottom:4px",
  }, "…");
  cs._timerEl = timerDiv;   // store ref so loop can update without document.getElementById
  wrap.appendChild(timerDiv);

  // Poll counter — proves the loop is running
  const samplesNow = _totalSamples(cs);
  const pollDiv = el("div", {
    style: "font-size:11px;text-align:center;color:#78909c;margin-bottom:12px;font-family:monospace",
  }, t("Poll #{n}", { n: cs._pollCount || 0 }) + "  ·  " + tn(samplesNow, "1 sample collected", "{n} samples collected"));
  cs._pollCountEl = pollDiv;
  wrap.appendChild(pollDiv);

  wrap.appendChild(el("div", { style: "font-size:12px;color:#78909c;text-align:center;margin-bottom:8px" },
    t("Per-radio RSSI (updating live):")));

  // Scanner RSSI container — updated by collection loop
  const scanDiv = el("div", { id: "collect-scanners", style: "display:flex;flex-direction:column;gap:6px" });
  cs._scanEl = scanDiv;     // store ref so loop can update without document.getElementById
  // Populate immediately from any readings already accumulated
  const { el: elHelper } = ctx.helpers;
  for (const [src, rd] of Object.entries(cs.readings || {})) {
    const mean = rd.samples.length ? rd.samples.reduce((a, b) => a + b, 0) / rd.samples.length : -100;
    scanDiv.appendChild(_rssiRow(elHelper, _rxLine(ctx, src, rd.name), Math.round(mean), rd.samples.length, null, cs._txPower, _plOpts(ctx, src)));
  }
  wrap.appendChild(scanDiv);

  // Stop button
  const stopBtn = el("button", {
    class: "btn inline",
    style: "margin-top:14px;width:100%",
  }, t("Stop & Discard"));
  stopBtn.addEventListener("click", () => {
    cs.stopFlag = true;
    cs.collecting = false;
    cs.readings = null;
    ctx.actions.renderRooms();
  });
  wrap.appendChild(stopBtn);

  return wrap;
}

// ── Start collection loop ─────────────────────────────────────────────────────
function _startCollection(ctx, cs, _snap, _mapData) {
  // Nothing to record from (see _recordableSnap): say why, instead of
  // collecting for the full duration and reporting "not visible".
  const _phase = tuneLivePhase(ctx.state);
  if (_phase !== "live") {
    ctx.toast(_phase === "sample"
      ? t("Sample mode shows demo radios — switch to Live mode to collect calibration points.")
      : t("Waiting for live data from Home Assistant — try again in a moment."), true);
    return;
  }
  cs.collecting  = true;
  cs.stopFlag    = false;
  cs.readings    = {};
  cs._lastSample = {};   // per-radio {rssi, age_s} from previous tick (stale-ad dedup)
  cs._pollCount  = 0;
  // Resolve TX power for distance estimates during/after collection
  const _csObj = (_snap?.objects?.list || []).find(o =>
    (o.key || "") === cs.deviceId || (o.address || "").toUpperCase() === (cs.deviceId || "").toUpperCase() ||
    (o.entity_id || "") === cs.deviceId || (o.canonical_id || "") === cs.deviceId);
  cs._txPower = _csObj?.tx_power ?? null;
  ctx.actions.renderRooms();

  const endTime = Date.now() + cs.duration * 1000;
  // This run's token: Stop & Discard (or a new Start) during the slow
  // snapshot fetch used to let this loop carry on into cleared readings
  // (a TypeError in the field) or run alongside the next capture.
  const run = cs._run = (cs._run || 0) + 1;
  const readings = cs.readings;
  const gone = () => cs.stopFlag || cs._run !== run || cs.readings !== readings;

  const loop = async () => {
    if (gone()) return;

    // Poll snapshot: a fresh build, Low-power refresh or not (#118)
    try { await ctx.actions.refreshSnapshot({ fresh: true }); } catch (_) { /**/ }
    if (gone()) return;
    cs._pollCount = (cs._pollCount || 0) + 1;
    const snap = _recordableSnap(ctx);

    // ── Collect per-radio RSSI from BLE advertisements (primary source) ──────
    // snap.objects.list[].sources is a list of {source, rssi, age_s} objects.
    // The real per-radio RSSI also lives in snap.ble.advertisements, one entry per {device,radio}.
    const { perRadio } = _findBeaconAds(snap, cs.deviceId);
    for (const [src, info] of Object.entries(perRadio)) {
      if (!_acceptCalSample(cs._lastSample, src, info, snap)) continue;
      if (!cs.readings[src]) {
        cs.readings[src] = { name: info.name || src, samples: [] };
      } else if (info.name && info.name !== src) {
        cs.readings[src].name = info.name; // update to area name if now available
      }
      cs.readings[src].samples.push(info.rssi);
    }

    const remaining = Math.max(0, Math.ceil((endTime - Date.now()) / 1000));
    const total = _totalSamples(cs);
    const { el } = ctx.helpers;

    // Update DOM directly via refs stored on cs (works in shadow DOM)
    if (cs._timerEl) cs._timerEl.textContent = remaining + "s";
    if (cs._pollCountEl) cs._pollCountEl.textContent =
      t("Poll #{n}", { n: cs._pollCount }) + "  ·  " + tn(total, "1 sample collected", "{n} samples collected");
    if (cs._scanEl) {
      cs._scanEl.innerHTML = "";
      const sorted = Object.entries(cs.readings).sort((a, b) => {
        const ma = a[1].samples.length ? a[1].samples.reduce((x,y)=>x+y,0)/a[1].samples.length : -200;
        const mb = b[1].samples.length ? b[1].samples.reduce((x,y)=>x+y,0)/b[1].samples.length : -200;
        return mb - ma;
      });
      if (sorted.length) {
        for (const [src, rd] of sorted) {
          const mean = rd.samples.reduce((a, b) => a + b, 0) / rd.samples.length;
          cs._scanEl.appendChild(_rssiRow(el, _rxLine(ctx, src, rd.name), Math.round(mean), rd.samples.length, null, cs._txPower, _plOpts(ctx, src)));
        }
      } else {
        cs._scanEl.appendChild(el("div", { style: "font-size:12px;color:#f59e0b;text-align:center;padding:8px" },
          t("Beacon not detected yet. Make sure Bluetooth is on and device is near a receiver.")));
      }
    }

    if (Date.now() >= endTime || cs.stopFlag) {
      cs.collecting = false;
      cs.readings = (!cs.stopFlag && Object.keys(cs.readings).length > 0) ? cs.readings : null;
      ctx.actions.renderRooms();
      return;
    }

    const nextIn = Math.min(POLL_MS, endTime - Date.now());
    if (nextIn > 0) setTimeout(loop, nextIn);
  };

  loop();
}

// ── Save panel (after collection) ─────────────────────────────────────────────
// The point at the pin, a spot in metres on the floor it was collected on (cs.pinFloor: Pin & Listen's tap, Roam's
// target), with the plan that holds it (_planFrac). floorId: the floor shown now; a floor changed while it was
// collecting (Beacon and floor, mid-capture) is never where it is saved: it waits for its own floor, or a Discard.
function _buildSavePanel(ctx, el, cs, calData, floorId) {
  const wrap = el("div");
  const pinFloor = cs.pinFloor || floorId;
  const elsewhere = pinFloor !== floorId;
  const readingsEntries = Object.entries(cs.readings || {});
  const totalSamples = readingsEntries.reduce((s, [, r]) => s + r.samples.length, 0);

  wrap.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:8px;color:#52b788" },
    t("✓ Collection complete")));
  wrap.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;margin-bottom:10px" },
    tn(readingsEntries.length, "1 receiver", "{n} receivers") + " · " + t("{n} total samples", { n: totalSamples }) + " · " + (cs.pinRoom || t("unknown room"))));

  // Per-scanner summary
  if (readingsEntries.length) {
    for (const [src, rd] of readingsEntries) {
      const mean = rd.samples.length ? rd.samples.reduce((a, b) => a + b, 0) / rd.samples.length : -100;
      wrap.appendChild(_rssiRow(el, _rxLine(ctx, src, rd.name), Math.round(mean), rd.samples.length, null, cs._txPower, _plOpts(ctx, src)));
    }
  } else {
    wrap.appendChild(el("div", { style: "font-size:12px;color:#f59e0b;margin-bottom:8px" },
      t("No receiver data captured. The device was not visible during collection.")));
  }

  // Buttons
  const btnRow = el("div", { style: "display:flex;gap:8px;margin-top:12px" });

  if (readingsEntries.length > 0 && elsewhere) {
    const fl = (ctx.state.model?.floors || []).find(f => String(f.id) === pinFloor);
    wrap.appendChild(el("div", { "data-cal-elsewhere": pinFloor, style: "font-size:12px;color:#f59e0b;margin-top:10px;line-height:1.5" },
      t("The floor was changed while this point was collected, so it can't be saved on this one. Go back to {floor} in Beacon and floor to save it, or discard it.",
        { floor: fl ? (fl.name || pinFloor) : pinFloor })));
  } else if (readingsEntries.length > 0) {
    const saveBtn = el("button", { class: "btn save-pulse", style: "flex:1" }, t("\ud83d\udcbe Save Point"));
    saveBtn.addEventListener("click", async () => {
      saveBtn.disabled = true;
      saveBtn.textContent = t("Saving…");
      try {
        // Build point payload
        const scannerReadings = readingsEntries.map(([source, rd]) => ({
          source,
          name: rd.name || source,
          rssi_samples: rd.samples,
        }));
        const onPlan = _planFrac(ctx, cs.mapId, pinFloor, cs.pinX, cs.pinY, cs.pinRoom);
        await ctx.actions.calibrationSavePoint({
          ...(onPlan ? { map_id: onPlan.id, x_frac: onPlan.x, y_frac: onPlan.y } : {}),
          x_m:       cs.pinX,
          y_m:       cs.pinY,
          floor_id:  pinFloor,
          room:      cs.pinRoom || "",
          label:     cs.pinLabel || "",
          device_id: cs.deviceId || "",
          duration_s: cs.duration,
          scanner_readings: scannerReadings,
        });
        // Refresh local DB
        const fresh = await ctx.actions.calibrationGet();
        ctx.state.calibration = fresh;
        cs.readings   = null;
        cs.pinX       = null;
        cs.pinY       = null;
        cs.pinRoom    = null;
        cs.pinLabel   = "";
        cs.savedThisSession++;
        ctx.toast(t("Point saved ({n} this session).", { n: cs.savedThisSession }));
        ctx.actions.renderRooms();
      } catch (e) {
        saveBtn.disabled = false;
        saveBtn.textContent = t("Save Point");
        // HA websocket errors are objects; String() gives "[object Object]"
        // and hides the one thing the user needs — e.g. that this map has no
        // metre scale yet and the point was refused for having no position.
        ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true);
      }
    });
    btnRow.appendChild(saveBtn);
  }

  const discardBtn = el("button", { class: "btn inline", style: "flex:1" }, t("Discard"));
  discardBtn.addEventListener("click", () => {
    cs.readings = null;
    cs.pinX     = null;
    cs.pinY     = null;
    cs.pinLabel = "";
    ctx.actions.renderRooms();
  });
  btnRow.appendChild(discardBtn);
  wrap.appendChild(btnRow);

  return wrap;
}

// ── Roam tab ──────────────────────────────────────────────────────────────────
function _roam(ctx, el, cs, calData) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const floorId = _calFloorId(ctx, cs);

  if (!cs.deviceId || !floorId) {
    wrap.appendChild(el("div", { class: "card", style: "border-color:#f59e0b" }, [
      el("div", { style: "color:#f59e0b;font-weight:700" }, t("Setup required")),
      el("button", {
        class: "btn", style: "margin-top:10px",
        onclick: () => { cs.tab = "setup"; ctx.actions.renderRooms(); },
      }, t("Go to Beacon and floor")),
    ]));
    return wrap;
  }

  // What the floor lacks, said; nowhere to place a point: nothing more.
  const note = _noRoomsCard(ctx, el, cs);
  if (note) wrap.appendChild(note);
  if (!_floorDrawn(ctx, floorId)) return wrap;

  // The floor drawn whole from its traced rooms, its points at their metres; the coverage grid spans the drawing.
  const pts = calData.points || [];
  const mapPts = _floorPoints(ctx, pts, floorId);
  const F = _floorPlan(ctx, floorId, mapPts.map(p => [p.x_m, p.y_m]));

  // Compute coverage grid (JS side)
  const grid = _computeCoverage(mapPts.map(p => _drawingFrac(F, p.x_m, p.y_m)), GRID_N);
  const covered = grid.filter(v => v >= 0.5).length;
  const pct = Math.round(covered / (GRID_N * GRID_N) * 100);
  const target = _nextTarget(grid, GRID_N);

  // Coverage progress bar
  const progCard = el("div", { class: "card" });
  progCard.appendChild(el("div", { style: "display:flex;align-items:center;gap:10px;margin-bottom:8px" }, [
    el("div", { style: "font-weight:700;font-size:14px" }, t("Coverage")),
    el("span", { class: "badge", style: "margin-left:auto" }, tn(mapPts.length, "1 point", "{n} points")),
    el("span", { class: pct >= 70 ? "badge" : "badge warn" }, `${pct}%`),
  ]));
  const barOuter = el("div", { style: "height:10px;background:#1b3526;border-radius:5px;overflow:hidden" });
  const barInner = el("div", { style: `height:100%;width:${pct}%;background:${pct >= 70 ? "#52b788" : pct >= 40 ? "#f59e0b" : "#dc2626"};transition:width 0.5s` });
  barOuter.appendChild(barInner);
  progCard.appendChild(barOuter);
  progCard.appendChild(el("div", { class: "muted", style: "font-size:11px;margin-top:6px" },
    pct >= 80
      ? t("✓ Excellent coverage — model should be highly accurate.")
      : pct >= 50
      ? t("Good progress. Keep adding points to improve accuracy.")
      : t("Keep going — more points needed for a reliable model.")));
  wrap.appendChild(progCard);

  // Directed collect-more guidance (gap #12, best-in-class roadmap): the
  // crosshair below only knows about geometric coverage gaps — it has no
  // idea the model is actually WRONG in a room it already has points in.
  // room_confusion (the house's LOO, its rooms on this floor) does, so surface
  // it as a priority card ahead of the purely-geometric next target.
  const roomConf = _floorConf(calData.model?.loo_accuracy?.room_confusion, F);
  const weakRoom = roomConf ? _weakestRoom(roomConf) : null;
  if (weakRoom) {
    const wCard = el("div", { class: "card", style: "border-color:#f59e0b" });
    wCard.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#f59e0b;margin-bottom:4px" },
      t("Priority: {room}", { room: weakRoom.name })));
    wCard.appendChild(el("div", { style: "font-size:12px;margin-bottom:4px" },
      (weakRoom.confusedWith ? t("Only {pct}% of held-out points in {room} are recognized correctly — most often mistaken for {other}.", { pct: Math.round(weakRoom.accuracy * 100), room: weakRoom.name, other: weakRoom.confusedWith })
        : t("Only {pct}% of held-out points in {room} are recognized correctly.", { pct: Math.round(weakRoom.accuracy * 100), room: weakRoom.name }))));
    wCard.appendChild(el("div", { class: "muted", style: "font-size:12px" },
      tn(weakRoom.suggested, "Collect 1 more point in {room} to sharpen the model.", "Collect {n} more points in {room} to sharpen the model.", { room: weakRoom.name })));
    wrap.appendChild(wCard);
  }

  // Coverage heatmap map: the grid's cells over the floor's drawing, in metres
  const vbH = F.vbH, n = FD.q;
  const cellW = F.vb[2] / GRID_N;
  const cellH = F.vb[3] / GRID_N;
  // The next target, in metres
  const tm = [F.vb[0] + target.x_frac * F.vb[2], F.vb[1] + target.y_frac * F.vb[3]];

  // mapWrap is the pan/zoom viewport (gap #11, best-in-class roadmap — Pin
  // & Listen already got this; Roam is this map's own direct sibling, same
  // floor drawing, same file, same helper already imported at the top),
  // mapInner the transformed layer, matching _pinAndListen's exact shape.
  const mapWrap = el("div", { style: "position:relative;border-radius:10px;overflow:hidden;border:2px solid #1b3526;background:#0a140e;touch-action:none;cursor:grab" });
  const mapInner = el("div", { style: "position:absolute;top:0;left:0;width:100%;height:100%;transform-origin:0 0" });
  mapWrap.appendChild(mapInner);
  // See the matching comment in _pinAndListen: mapInner's real height never
  // propagates up through position:absolute, so mapWrap needs its own
  // aspect-ratio tie or it collapses to ~0px under overflow:hidden.
  mapWrap.style.aspectRatio = `100 / ${vbH}`;
  _fitPlanToWindow(mapWrap, vbH, 2);
  mapInner.innerHTML = FD.houseSvg(F.rooms, F.vb, (u) => {
    // Coverage grid cells
    let gridSvg = "";
    for (let cy = 0; cy < GRID_N; cy++) {
      for (let cx = 0; cx < GRID_N; cx++) {
        const v = grid[cy * GRID_N + cx];
        const opacity = Math.max(0, 0.6 * (1 - v)).toFixed(2);
        const color = v >= 0.5 ? "#52b788" : v >= 0.2 ? "#f59e0b" : "#dc2626";
        gridSvg += `<rect x="${n(F.vb[0] + cx * cellW)}" y="${n(F.vb[1] + cy * cellH)}" width="${n(cellW)}" height="${n(cellH)}" fill="${color}" opacity="${opacity}" rx="${n(0.5 * u)}"/>`;
      }
    }
    // Existing calibration dots
    const dotsSvg = mapPts.map(p =>
      `<circle data-cal-point="1" cx="${n(p.x_m)}" cy="${n(p.y_m)}" r="${n(0.8 * u)}" fill="#52b788" stroke="white" stroke-width="${n(0.25 * u)}" opacity="0.9"/>`
    ).join("");
    // Next target crosshair
    const [tx, ty] = tm, L = (x1, y1, x2, y2) => `<line x1="${n(x1)}" y1="${n(y1)}" x2="${n(x2)}" y2="${n(y2)}" stroke="#60a5fa" stroke-width="${n(1.5 * u)}"/>`;
    const targetSvg = `<g data-cal-target="1"><circle cx="${n(tx)}" cy="${n(ty)}" r="${n(7 * u)}" fill="none" stroke="#60a5fa" stroke-width="${n(2 * u)}" stroke-dasharray="${n(3 * u)} ${n(2 * u)}"/>`
      + `<circle cx="${n(tx)}" cy="${n(ty)}" r="${n(2.5 * u)}" fill="#60a5fa"/>`
      + L(tx, ty - 7 * u, tx, ty - 13 * u) + L(tx, ty + 7 * u, tx, ty + 13 * u) + L(tx - 7 * u, ty, tx - 13 * u, ty) + L(tx + 7 * u, ty, tx + 13 * u, ty) + `</g>`;
    return _outlineSvg(F, u) + gridSvg + dotsSvg + (pct < 100 ? targetSvg : "");
  }, 1.8);
  attachPanZoom(mapWrap, mapInner, { slot: "calibration-roam" });
  wrap.appendChild(mapWrap);

  // Legend
  wrap.appendChild(el("div", { style: "display:flex;gap:14px;font-size:11px;color:#78909c;padding:0 4px" }, [
    el("span", {}, [el("span", { style: "color:#52b788" }, "■ "), t("Covered")]),
    el("span", {}, [el("span", { style: "color:#f59e0b" }, "■ "), t("Partial")]),
    el("span", {}, [el("span", { style: "color:#dc2626" }, "■ "), t("Uncovered")]),
    el("span", {}, [el("span", { style: "color:#60a5fa" }, "⊕ "), t("Target")]),
  ]));

  // Next target card
  if (pct < 100) {
    const tgtRoom = _detectRoom(tm[0], tm[1], F.rb);
    const tgtCard = el("div", { class: "card", style: "border-color:#60a5fa" });
    tgtCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#60a5fa;margin-bottom:6px" },
      t("Next Target")));
    tgtCard.appendChild(el("div", { style: "font-size:13px;margin-bottom:4px" },
      tgtRoom ? t("Go to: {room}", { room: tgtRoom }) : t("Position: {x} m × {y} m", { x: tm[0].toFixed(1), y: tm[1].toFixed(1) })));
    tgtCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:12px" },
      t("Walk to the blue crosshair location on the map. Stand still, then press the button below.")));
    tgtCard.appendChild(calTips(el));

    if (cs.collecting) {
      tgtCard.appendChild(_buildCollectionUI(ctx, el, cs));
    } else if (cs.readings) {
      tgtCard.appendChild(_buildSavePanel(ctx, el, cs, calData, floorId));
    } else {
      const collectBtn = el("button", {
        class: "btn",
        style: "width:100%;font-size:15px;padding:12px",
      }, t("▶  I'm Here — Collect ({s}s)", { s: cs.duration }));
      collectBtn.addEventListener("click", () => {
        // Auto-set pin to target location (metres on this floor)
        cs.pinX     = tm[0];
        cs.pinY     = tm[1];
        cs.pinFloor = floorId;
        cs.pinRoom  = tgtRoom || "";
        cs.pinLabel = tgtRoom ? `Roam: ${tgtRoom}` : "Roam point";
        const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
        _startCollection(ctx, cs, snap);
      });
      tgtCard.appendChild(collectBtn);
    }
    wrap.appendChild(tgtCard);
  } else {
    wrap.appendChild(el("div", { class: "card", style: "border-color:#52b788;text-align:center" }, [
      el("div", { style: "font-size:28px;margin-bottom:8px" }, "🎉"),
      el("div", { style: "font-weight:700;font-size:15px;color:#52b788;margin-bottom:6px" }, t("Full Coverage!")),
      el("div", { class: "muted", style: "font-size:12px" },
        t("Every zone has calibration data. Check the Model tab to see accuracy estimates.")),
      el("button", {
        class: "btn", style: "margin-top:12px",
        onclick: () => { cs.tab = "model"; ctx.actions.renderRooms(); },
      }, t("View Model →")),
    ]));
  }

  return wrap;
}

// ── Model tab ─────────────────────────────────────────────────────────────────
// The radio model positions use (fabric_refresh.py): what it was worked out from, and PadSpan's own test of it.
function _radioModelLine(r) {
  if (!r || r.why === "too_few" || !["visits", "visits_robot"].includes(r.kind)) return "";
  const at = (x) => (x && x[r.by]) || {};
  const now = at(r.scores), was = at(r.before);
  return tn(r.visits || 0, "Worked out from {n} stay: each beacon at each spot counts once, with its own strength.", "Worked out from {n} stays: each beacon at each spot counts once, with its own strength.")
    + (now.room_spots && r.why === "better" ? " " + t("PadSpan's own test chose it: {a} of {m} test spots in the right room, {b} before.", { a: now.rooms_right, m: now.room_spots, b: was.rooms_right }) : "")
    + " " + t("It is worked out again by itself after calibration, a receiver or a wall changes.");
}

// What the house's own test said of picking a floor by more than its loudest receivers (floor_choice.py, only while
// "Let calibration help pick the floor" is on).
function _floorChoiceLine(r) {
  const f = r && r.floors;
  if (!f) return "";
  if (f.why === "too_few") return " " + t("Picking the floor: there are too few calibration spots on two floors to test more than the loudest receivers.");
  return " " + t("Picking the floor, on {m} spots it had not seen: the loudest receivers were right on {a}, with calibration and distances as well on {b}.", { m: f.spots, a: f.today, b: f.house })
    + " " + (f.use ? t("That is clearly better, so PadSpan uses them.") : t("That is not clearly better, so PadSpan goes by the loudest receivers."));
}

// What the house's own test said of correcting each kind of wall (materials.py, only while "Learn what each kind of wall
// costs" is on): on spots kept out of the learning, rooms right as drawn and corrected, and the corrections in use.
const _WALL_CLASS_WORDS = () => ({ interior: t("inside walls"), exterior: t("outside walls"), glass: t("glass"),
                                   masonry: t("brick and concrete"), metal: t("metal"), other: t("walls with your own number") });
function _wallFixLine(r) {
  const m = r && r.materials;
  if (!m) return "";
  if (m.why === "no_walls") return " " + t("Walls: too few readings cross a wall of any kind to learn what it costs.");
  if (m.why === "too_few") return " " + t("Walls: there are too few calibration spots to test a correction.");
  if (!Object.keys(m.corr || {}).length) return " " + t("Walls: your readings ask no correction of any kind of wall, so the walls stay as drawn.");
  const set = (m.before && m.before.own && m.before.own.room_spots) ? "own" : "robot";
  const b = (m.before || {})[set] || {}, a = (m.after || {})[set] || {};
  const words = _WALL_CLASS_WORDS();
  const corr = Object.entries(m.corr || {}).map(([c, d]) => `${words[c] || c} ${d > 0 ? "+" : ""}${Math.round(d * 2) / 2} dB`).join(", ");
  return " " + t("Walls, on {m} spots kept out of the learning: {b} in the right room as drawn, {a} corrected ({corr}).", { m: b.room_spots || 0, b: b.rooms_right || 0, a: a.rooms_right || 0, corr })
    + " " + (m.use ? t("That is clearly better, so PadSpan uses the corrections.") : t("That is not clearly better, so the walls stay as drawn."));
}

// Held-out accuracy (heldout.py), BESIDE the estimate above, never instead:
// each method tested on calibration spots it had not seen (every point within
// 1.5 m held out with the spot). qa.js says the same in one line.
function _heldoutLine(el, ho) {
  if (!ho || !ho.knn) return null;
  const part = (name, m) => {
    if (!m || m.rooms_right_pc == null) return null;
    const med = m.median_error_m != null ? t(", median {m} m", { m: m.median_error_m }) : "";
    const lost = (m.spots || 0) - (m.placed ?? m.spots ?? 0);      // misses in "did better here" (heldout.better_method)
    return t("{method}: {pct}% rooms right", { method: name, pct: m.rooms_right_pc }) + med
      + (lost > 0 ? t(", {n} of {m} spots not placed at all", { n: lost, m: m.spots }) : "");
  };
  const parts = [part(t("fingerprints"), ho.knn), part(t("spatial"), ho.spatial)].filter(Boolean);
  if (!parts.length) return null;
  const better = ho.better === "knn" ? " " + t("Fingerprints did better here.") : ho.better === "spatial" ? " " + t("Spatial did better here.") : "";
  return el("div", { class: "muted", style: "font-size:12px;margin-top:10px;line-height:1.5" },
    t("Tested on spots it hasn't seen: {results}.", { results: parts.join("; ") }) + better);
}

// ── Automatic points of beacons that are no longer pinned ───────────────────────
// A pinned beacon's automatic points are PadSpan's own readings of the spot it was pinned at. Unpinning one now takes
// them with it (ws_fabric_beacon_remove); the ones left by beacons unpinned before that are offered here, the owner's
// press, after a backup. calibration_get's unpinned_auto: {beacons, points}.
function _unpinnedAutoCard(ctx, el, calData) {
  const u = calData && calData.unpinned_auto;
  if (!u || !u.points) return null;
  const card = el("div", { class: "card", "data-unpinned-auto": "card" });
  card.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, t("Points left by beacons that are no longer pinned")));
  card.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px;line-height:1.5" },
    tn(u.points, "{n} automatic point is from a beacon that is no longer pinned.", "{n} automatic points are from {b} beacons that are no longer pinned.", { b: u.beacons })
    + " " + t("PadSpan took them by itself at the spot each beacon was pinned at. PadSpan still uses them, though nothing says those beacons are there now. The points you collected yourself are not touched.")));
  card.appendChild(_removeUnpinnedButton(ctx, el, u));
  return card;
}

/** Remove them: the leftovers above, asked first and after a backup (the Model tab's card and _autoPointsCard). */
function _removeUnpinnedButton(ctx, el, u) {
  const btn = el("button", { class: "btn", "data-unpinned-auto": "remove" }, t("Remove them"));
  btn.addEventListener("click", async () => {
    if (!confirm(tn(u.points, "Remove {n} automatic point? Calibration is backed up first.", "Remove {n} automatic points? Calibration is backed up first."))) return;
    btn.disabled = true;
    try {
      const r = await ctx.actions.callWS({ type: "padspan_ha/calibration_unpinned_auto_remove" });
      ctx.state.calibration = await ctx.actions.calibrationGet();
      ctx.toast(tn(r.removed || 0, "Removed {n} automatic point. A backup was made first.", "Removed {n} automatic points. A backup was made first."));
    } catch (e) {
      ctx.toast(t("Nothing was removed: {why}", { why: ctx.helpers.errorText(e) }), true);
    }
    ctx.actions.renderRooms();
  });
  return btn;
}

// ── The points PadSpan takes by itself, told once ───────────────────────────────
// PadSpan is moving away from them (the owner, 2026-12-12: "ease your way out of this, and fix it in the future"; a new
// house never starts, settings_store.auto_points_stamp). A house that has some is told once, above whichever tab is
// open, what they are. Nothing changes unless an administrator presses: Stop new ones (Auto-Cal off) or Leave it on;
// either answer is kept (beacon_auto_told) and the card never comes back. calibration_get's auto_points: {beacons, points}.
function _autoPointsCard(ctx, el, cs, calData) {
  const a = calData && calData.auto_points, s = ctx.state.settings;
  if (!a || !a.points || !s || s.beacon_auto_told === true || tuneLivePhase(ctx.state) === "sample") return null;
  if (!(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin)) return null;
  const on = autoCalSwitch(s).on;
  if (ctx.actions.telemetryOnce) ctx.actions.telemetryOnce("auto_points_card:shown");
  const line = (text) => el("div", { style: "font-size:13px;line-height:1.5;margin-bottom:8px" }, text);
  const card = el("div", { class: "card", "data-auto-points": "card", style: "margin-bottom:14px" }, [
    el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, t("Points PadSpan took by itself")),
    line(tn(a.points, "{n} of your {total} calibration points was taken by PadSpan, not by you.", "{n} of your {total} calibration points were taken by PadSpan, not by you.", { total: (calData.points || []).length })
      + " " + t("While a beacon is pinned on the map, PadSpan adds a point from it about every ten minutes, at the spot where it is pinned. It doesn't check that the beacon is there.")),
    line(t("PadSpan is moving away from these points: a calibration point should be a spot where somebody stood with a beacon. A new installation no longer takes them.")),
    line(on ? t("Nothing changes here unless you choose it. The points you have stay, and positions go on as they are.")
      : t("Auto-Cal is off here, so PadSpan takes no new ones. The points you have stay, and positions go on as they are.")),
  ]);
  const answer = (words, attr, payload, toast, cls) => {
    const b = el("button", { class: cls, "data-auto-points": attr }, words);
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await ctx.actions.settingsSet({ ...payload, beacon_auto_told: true });
        if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(attr === "stop" ? "auto_points_card:stop" : "auto_points_card:keep");
        if (toast) ctx.toast(toast);
      } catch (e) {
        b.disabled = false;
        ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true);
      }
    });
    return b;
  };
  const row = el("div", { style: "display:flex;flex-wrap:wrap;gap:8px;align-items:center" });
  if (on) {
    row.appendChild(answer(t("Stop new ones"), "stop", { beacon_auto_calibrate: false }, t("PadSpan takes no more points by itself. The ones you have stay."), "btn"));
    row.appendChild(answer(t("Leave it on"), "keep", {}, null, "btn inline"));
  } else row.appendChild(answer(t("OK"), "keep", {}, null, "btn"));
  card.appendChild(row);
  // The ones whose beacon is no longer pinned can go: the Model tab's own card and button, offered here too.
  const u = cs.tab === "model" ? null : calData.unpinned_auto;
  if (u && u.points) {
    card.appendChild(el("div", { style: "font-size:13px;line-height:1.5;margin:12px 0 8px" },
      tn(u.points, "{n} of them is from a beacon that is no longer pinned.", "{n} of them are from beacons that are no longer pinned.")));
    card.appendChild(_removeUnpinnedButton(ctx, el, u));
  }
  return card;
}

/** Unpin a beacon; its automatic points go with it, after a backup (the server's), and the toast says how many. */
async function _unpinBeacon(ctx, key) {
  const r = await ctx.actions.callWS({ type: "padspan_ha/fabric_beacon_remove", key });
  if (r && r.auto_removed) {
    ctx.toast(tn(r.auto_removed, "Unpinned. Its {n} automatic calibration point went with it; a backup was made first.",
      "Unpinned. Its {n} automatic calibration points went with it; a backup was made first."));
    if (ctx.state.calibration) ctx.state.calibration = await ctx.actions.calibrationGet();
  }
  return r;
}

function _modelTab(ctx, el, cs, calData) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const pts  = calData.points || [];
  const model = calData.model || {};
  const maps  = ctx.state.maps?.list || [];

  // Compute button
  const computeCard = el("div", { class: "card" });
  computeCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, t("Model Computation")));
  computeCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("Fit path-loss curves and run cross-validation after adding new calibration points.")));
  const computeWrap = el("div", { style: "display:flex;gap:8px;align-items:center" });
  const makeComputeBtn = () => {
    const b = el("button", { class: "btn" }, t("Compute Model"));
    b.addEventListener("click", async () => {
      computeWrap.innerHTML = "";
      computeWrap.appendChild(el("span", { class: "muted", style: "font-size:12px" }, t("Computing…")));
      try {
        const result = await ctx.actions.calibrationComputeModel();
        ctx.state.calibration = await ctx.actions.calibrationGet();
        ctx.toast(t("Model computed."));
        ctx.actions.renderRooms();
      } catch (e) {
        ctx.toast(t("Compute failed: {why}", { why: ctx.helpers.errorText(e) }), true);
        computeWrap.innerHTML = "";
        computeWrap.appendChild(makeComputeBtn());
      }
    });
    return b;
  };
  computeWrap.appendChild(makeComputeBtn());
  computeCard.appendChild(computeWrap);

  if (model.last_computed) {
    computeCard.appendChild(el("div", {
      class: "muted",
      style: "font-size:11px;margin-top:8px",
    }, t("Last computed: {when}", { when: model.last_computed })));
  }
  wrap.appendChild(computeCard);
  const leftCard = tuneLivePhase(ctx.state) === "sample" ? null : _unpinnedAutoCard(ctx, el, calData);
  if (leftCard) wrap.appendChild(leftCard);

  // Actions (Export / Import / Clear All). Built before the empty-state
  // return too: with no points is exactly when Import is needed.
  const _actionsCard = () => {
    const actCard = el("div", { class: "card" });
    actCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:10px" }, t("Actions")));

    // Export JSON
    const expBtn = el("button", { class: "btn inline" }, t("Export JSON"));
    expBtn.addEventListener("click", () => {
      const blob = new Blob([JSON.stringify(calData, null, 2)], { type: "application/json" });
      const url  = URL.createObjectURL(blob);
      const a    = document.createElement("a");
      a.href = url; a.download = "padspan_calibration.json";
      document.body.appendChild(a); a.click();
      document.body.removeChild(a); URL.revokeObjectURL(url);
    });
    actCard.appendChild(expBtn);

    // Import — the counterpart Export JSON never had (2026-09-10:
    // "do 2-10" -> #10). Mirrors Maps' own "Backup All Maps (JSON)" /
    // "Restore from Backup" round-trip (maps.js's Export tab), but there is
    // no batch calibration-restore endpoint — calibration_save_point saves
    // ONE point and always mints it a fresh id (calibration_store.py's
    // async_add_point), so a point-by-point loop is correct here, not a
    // shortcut, and duplicate detection has to happen on the client since the
    // backend never sees the old id to compare against. The model itself is
    // deliberately NOT restored from the file — it is a derived artifact of
    // the points (calibration_compute_model), not raw data; recomputing it
    // from the restored points is the right move, not re-injecting a stale
    // serialized one.
    const impWrap = el("div", { style: "margin-top:14px;border-top:1px solid #1b3526;padding-top:12px" });
    impWrap.appendChild(el("div", { style: "font-weight:600;font-size:13px;margin-bottom:4px" }, t("Import")));
    impWrap.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:8px" },
      t("Choose a padspan_calibration.json file exported above. Points that already exist (same map, position and collection time) are skipped.")));

    const impInput = document.createElement("input");
    impInput.type = "file"; impInput.accept = ".json,application/json"; impInput.style.display = "none";
    const impPreview = el("div", { style: "font-size:12px;color:#94a3b8;min-height:18px;margin-top:6px" });
    const impStatus = el("div", { class: "muted", style: "font-size:12px;min-height:18px;margin-top:4px" });
    const impBtn = el("button", { class: "btn inline", style: "display:none" }, t("Import Points"));
    let _importData = null;

    const _dedupeKey = (p) => `${p.map_id}|${Number(p.x_frac).toFixed(4)}|${Number(p.y_frac).toFixed(4)}|${p.collected_at || ""}`;

    impInput.addEventListener("change", async () => {
      const file = impInput.files?.[0]; if (!file) return;
      impPreview.textContent = t("Reading…"); impBtn.style.display = "none"; _importData = null;
      try {
        const parsed = JSON.parse(await file.text());
        if (!Array.isArray(parsed.points)) {
          impPreview.textContent = t("❌ Not a valid PadSpan calibration export."); return;
        }
        const existingKeys = new Set(pts.map(_dedupeKey));
        const toImport = parsed.points.filter(p => !existingKeys.has(_dedupeKey(p)));
        const skipCount = parsed.points.length - toImport.length;
        const filePts = parsed.points.length;
        impPreview.textContent = tn(filePts, "1 point in file:", "{n} points in file:") + " " + (skipCount ? t("{n} to import, {skip} already present (skipped).", { n: toImport.length, skip: skipCount }) : t("{n} to import.", { n: toImport.length }));
        if (toImport.length) { _importData = toImport; impBtn.style.display = ""; }
      } catch (e) { impPreview.textContent = t("❌ Parse error: {why}", { why: String(e) }); }
    });

    impBtn.addEventListener("click", async () => {
      if (!_importData?.length) return;
      const importN = _importData.length;
      if (!confirm(tn(importN, "Import 1 calibration point?", "Import {n} calibration points?"))) return;
      impBtn.disabled = true; let ok = 0, fail = 0;
      for (let i = 0; i < _importData.length; i++) {
        const p = _importData[i];
        impStatus.textContent = t("Importing {i}/{n}…", { i: i + 1, n: _importData.length });
        try {
          await ctx.actions.calibrationSavePoint(p);
          ok++;
        } catch (e) { fail++; console.error("Calibration import failed for point", i, e); }
      }
      impStatus.textContent = (fail ? tn(ok, "Imported 1 point ({bad} failed) ✓ — recompute the model to include them.", "Imported {n} points ({bad} failed) ✓ — recompute the model to include them.", { bad: fail })
        : tn(ok, "Imported 1 point ✓ — recompute the model to include them.", "Imported {n} points ✓ — recompute the model to include them."));
      impBtn.disabled = false; _importData = null; impBtn.style.display = "none";
      ctx.state.calibration = await ctx.actions.calibrationGet();
      ctx.actions.renderRooms();
    });

    const impChooseBtn = el("button", { class: "btn inline", onclick: () => impInput.click() }, t("Choose File…"));
    impWrap.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, [impChooseBtn, impBtn]));
    impWrap.appendChild(impInput);
    impWrap.appendChild(impPreview);
    impWrap.appendChild(impStatus);
    actCard.appendChild(impWrap);

    // Clear all
    const clearWrap = el("div", { style: "margin-top:10px;display:flex;gap:8px;align-items:center" });
    const makeClearBtn = () => {
      const b = el("button", { class: "btn inline", style: "border-color:#dc2626;color:#fca5a5" },
        t("Clear All ({n})", { n: pts.length }));
      b.addEventListener("click", () => {
        clearWrap.innerHTML = "";
        const yes = el("button", { class: "btn", style: "background:#7f1d1d;border-color:#dc2626" },
          t("Yes, delete all {n} points", { n: pts.length }));
        const no  = el("button", { class: "btn inline" }, t("Cancel"));
        yes.addEventListener("click", async () => {
          clearWrap.innerHTML = "";
          try {
            await ctx.actions.calibrationClear();
            ctx.state.calibration = { points: [], model: {} };
            ctx.toast(t("All calibration data cleared."));
            ctx.actions.renderRooms();
          } catch (e) {
            ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e) }), true);
            clearWrap.appendChild(makeClearBtn());
          }
        });
        no.addEventListener("click", () => { clearWrap.innerHTML = ""; clearWrap.appendChild(makeClearBtn()); });
        clearWrap.appendChild(yes); clearWrap.appendChild(no);
      });
      return b;
    };
    clearWrap.appendChild(makeClearBtn());
    if (pts.length) actCard.appendChild(clearWrap);
    return actCard;
  };

  if (!pts.length) {
    wrap.appendChild(el("div", { class: "card" }, [
      el("div", { class: "muted" }, t("No calibration points yet. Use Tune, Beacon Tune, Pin & Listen, or Roam to collect data.")),
    ]));
    wrap.appendChild(_actionsCard());
    return wrap;
  }

  // Summary stats
  const floors = ctx.state.model?.floors || [];
  const floorIds = [...new Set(pts.map(p => p.floor_id).filter(Boolean))];
  const scanners = new Set();
  pts.forEach(p => p.scanner_readings?.forEach(r => scanners.add(r.source)));

  const summCard = el("div", { class: "card" });
  summCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:12px" }, t("Summary")));
  const statGrid = el("div", { style: "display:grid;grid-template-columns:1fr 1fr;gap:10px" });
  const stat = (label, value, color) => el("div", { style: "background:#0a150e;border:1px solid #1b3526;border-radius:8px;padding:10px;text-align:center" }, [
    el("div", { style: `font-size:22px;font-weight:900;color:${color || "#52b788"}` }, String(value)),
    el("div", { style: "font-size:11px;color:#78909c;margin-top:2px" }, label),
  ]);
  statGrid.appendChild(stat(t("Calibration Points"), pts.length));
  statGrid.appendChild(stat(t("Receivers Seen"), scanners.size));
  statGrid.appendChild(stat(t("Floors Calibrated"), floorIds.length || 1));

  const loo = model.loo_accuracy;
  // A model saved before v0.32.0 has no metres: no figure until the next Compute.
  if (loo && typeof loo.mean_error_m === "number") {
    const accM = loo.mean_error_m;
    statGrid.appendChild(stat(t("Est. Accuracy"), `~${accM}m`, accM < 2 ? "#52b788" : "#f59e0b"));
  } else {
    statGrid.appendChild(stat(t("Accuracy"), pts.length >= 4 ? t("Compute →") : t("Need ≥4 pts"), "#78909c"));
  }
  summCard.appendChild(statGrid);
  const heldLine = _heldoutLine(el, calData.heldout);
  if (heldLine) summCard.appendChild(heldLine);
  wrap.appendChild(summCard);

  // Per-room accuracy scoreboard + confusion pairs (gap #12, best-in-class
  // roadmap). Built from loo_accuracy's held-out room-vote pairs, grouped
  // by TRUE room — an aggregate mean-error-in-metres number hides which
  // specific room the model actually struggles with, or which two rooms
  // it swaps for each other.
  const roomConf = loo?.room_confusion;
  if (roomConf && Object.keys(roomConf.rooms).length) {
    wrap.appendChild(_roomAccuracyCard(ctx, el, roomConf));
  }

  // Per-floor coverage: each floor drawn whole from its traced rooms, every
  // point on it at its metres (by floor, never by plan: a plan covers only
  // part of a floor), and the house's room confusion between its rooms.
  const floorName = (fid) => {
    const f = floors.find(fl => fl.id === fid);
    return f ? f.name : fid || t("Default Floor");
  };
  const effectiveFloors = floorIds.length ? floorIds : [""];
  for (const fid of effectiveFloors) {
    const floorPts = pts.filter(p => (p.floor_id || "") === fid);
    const placed = _floorPoints(ctx, floorPts, fid || "main");
    if (!floorPts.length) continue;

    const floorCard = el("div", { class: "card" });
    const floorPtCount = floorPts.length;

    // Floor header with total points
    floorCard.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:10px" }, [
      el("div", { style: "font-weight:700;font-size:14px" }, floorName(fid)),
      el("span", { class: "badge", style: "margin-left:auto" }, t("{n} pts", { n: floorPtCount })),
    ]));

    const F = _floorPlan(ctx, fid || "main", placed.map(p => [p.x_m, p.y_m]));
    const grid = _computeCoverage(placed.map(p => _drawingFrac(F, p.x_m, p.y_m)), GRID_N);
    const covered = grid.filter(v => v >= 0.5).length;
    const pct = Math.round(covered / (GRID_N * GRID_N) * 100);

    // Stats row
    floorCard.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:6px" }, [
      el("span", { class: pct >= 70 ? "badge" : "badge warn", style: "font-size:10px" }, t("{pct}% coverage", { pct })),
    ]));
    // The floor's points with no place in metres are in its count, never in the drawing: said, not hidden.
    const unplaced = floorPts.filter(p => !(Number.isFinite(p.x_m) && Number.isFinite(p.y_m))).length;
    if (unplaced) {
      floorCard.appendChild(el("div", { class: "muted", "data-cal-unplaced": String(unplaced), style: "font-size:11px;margin-bottom:6px" },
        tn(unplaced, "1 of this floor's points has no place in metres", "{n} of this floor's points have no place in metres")));
    }

    if (F.rooms.length || placed.length) {
      const vbH = F.vbH, n = FD.q;
      const cellW = F.vb[2] / GRID_N;
      const cellH = F.vb[3] / GRID_N;
      let confSvg = "";
      const html = FD.houseSvg(F.rooms, F.vb, (u) => {
        let gSvg = "";
        for (let cy = 0; cy < GRID_N; cy++) {
          for (let cx = 0; cx < GRID_N; cx++) {
            const v = grid[cy * GRID_N + cx];
            const op = Math.max(0, 0.55 * (1 - v)).toFixed(2);
            const col = v >= 0.5 ? "#52b788" : v >= 0.2 ? "#f59e0b" : "#dc2626";
            gSvg += `<rect x="${n(F.vb[0] + cx * cellW)}" y="${n(F.vb[1] + cy * cellH)}" width="${n(cellW)}" height="${n(cellH)}" fill="${col}" opacity="${op}" rx="${n(0.5 * u)}"/>`;
          }
        }
        const dotsSvg = placed.map(p =>
          `<circle data-cal-point="1" cx="${n(p.x_m)}" cy="${n(p.y_m)}" r="${n(0.8 * u)}" fill="#52b788" stroke="white" stroke-width="${n(0.25 * u)}" opacity="0.9"/>`
        ).join("");
        confSvg = _confusionLinksSvg(loo?.room_confusion, F.rb, u);
        return _outlineSvg(F, u) + gSvg + confSvg + dotsSvg;
      }, 1.8);

      const miniDiv = el("div", { style: `border-radius:6px;overflow:hidden;border:1px solid #1b3526;background:#0a140e;margin-bottom:6px;aspect-ratio:100 / ${vbH}` });
      _fitPlanToWindow(miniDiv, vbH, 1);
      miniDiv.innerHTML = html;
      floorCard.appendChild(miniDiv);
      if (confSvg) {
        floorCard.appendChild(el("div", { style: "font-size:10px;color:#78909c;margin-bottom:6px" },
          [el("span", { style: "color:#dc2626" }, "┄ "), t("Room confusion (thicker = more often mixed up)")]));
      }
    }
    // Each plan with points on this floor: its points checked against each other, in metres (calibration_get's
    // plan_quality, the rows Health shows).
    const planRows = (calData.plan_quality || []).filter(r => floorPts.some(p => p.map_id === r.map_id));
    if (planRows.length && HEALTH) floorCard.appendChild(HEALTH.planQualityTable(el, planRows));

    wrap.appendChild(floorCard);
  }

  // Per-scanner path-loss stats
  if (model.path_loss && Object.keys(model.path_loss).length) {
    const plCard = el("div", { class: "card" });
    plCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:10px" }, t("Signal vs distance")));
    plCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
      t("RSSI = RSSI_1m − 10 · n · log₁₀(d). n > 3 = heavy attenuation (walls/floors). R² > 0.7 = reliable fit.")));
    const radioLine = (_radioModelLine(calData.radio) + _floorChoiceLine(calData.radio) + _wallFixLine(calData.radio)
                       + (SHAPE ? " " + SHAPE.modelLines(calData.radio) : "")).trim();
    if (radioLine) plCard.appendChild(el("div", { style: "font-size:12px;margin-bottom:10px" }, radioLine));
    const tbody = el("tbody");
    for (const [src, fit] of Object.entries(model.path_loss)) {
      const rSqColor = fit.r_squared >= 0.7 ? "#52b788" : fit.r_squared >= 0.4 ? "#f59e0b" : "#dc2626";
      tbody.appendChild(el("tr", {}, [
        el("td", { style: "font-size:11px;max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" },
          _rxShown(ctx, src, fit.scanner_name)),
        el("td", { style: "font-family:monospace;font-size:11px" }, fit.n.toFixed(2)),
        el("td", { style: "font-family:monospace;font-size:11px" }, typeof fit.rssi_1m === "number" ? fit.rssi_1m + " dBm" : "—"),   // none for a non-admin with Enhanced security on
        el("td", { style: `font-family:monospace;font-size:11px;color:${rSqColor}` }, fit.r_squared.toFixed(2)),
        el("td", { class: "muted", style: "font-size:11px" }, fit.point_count),
      ]));
    }
    plCard.appendChild(el("table", { class: "table" }, [
      el("thead", {}, el("tr", {}, [
        el("th", {}, t("Receiver")), el("th", {}, "n"), el("th", {}, "RSSI@1m"), el("th", {}, "R²"), el("th", {}, t("Pts")),
      ])),
      tbody,
    ]));
    wrap.appendChild(plCard);
  }

  // Per-scanner general stats
  if (model.scanner_stats && Object.keys(model.scanner_stats).length) {
    const ssCard = el("div", { class: "card" });
    ssCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:10px" }, t("Receiver Coverage")));
    const tbody = el("tbody");
    for (const [src, st] of Object.entries(model.scanner_stats)) {
      tbody.appendChild(el("tr", {}, [
        el("td", { style: "font-size:11px;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" },
          st.name || src),
        el("td", { style: "font-family:monospace;font-size:11px" }, st.mean_rssi != null ? st.mean_rssi + " dBm" : "—"),
        el("td", { style: "font-family:monospace;font-size:11px" }, st.std_rssi != null ? "±" + st.std_rssi : "—"),
        el("td", { class: "muted", style: "font-size:11px" }, st.point_count),
      ]));
    }
    ssCard.appendChild(el("table", { class: "table" }, [
      el("thead", {}, el("tr", {}, [
        el("th", {}, t("Receiver")), el("th", {}, t("Mean RSSI")), el("th", {}, t("Std")), el("th", {}, t("Pts")),
      ])),
      tbody,
    ]));
    wrap.appendChild(ssCard);
  }

  // Calibration points list
  const ptsCard = el("div", { class: "card" });
  ptsCard.appendChild(el("div", { class: "row", style: "margin-bottom:10px" }, [
    el("div", { style: "font-weight:700;font-size:14px" }, t("Calibration Points")),
    el("span", { class: "badge", style: "margin-left:8px" }, pts.length),
  ]));
  // Points from before the house's receivers changed: said and marked, nothing more (aged_points.js).
  const age = ctx.state.dataMode === "live" ? agedPoints(pts, [...(ctx.state.live?.snapshot?.ble?.radios || []),
    // One placed on the map is the house's own, offline just now or not.
    ...(ctx.state.live?.snapshot?.ble?.radios || []).length ? Object.keys(ctx.state.model?.scanner_positions_m || {}).map(source => ({ source })) : []]) : null;
  if (age && age.total && ctx.actions.telemetryOnce) {
    ctx.actions.telemetryOnce(!age.aged ? "aged_points:none" : age.aged * 2 < age.total ? "aged_points:some" : "aged_points:half_up");
  }
  const ageLines = !age ? [] : [
    age.aged ? t("{n} of {total} points were taken when other receivers were in use.", { n: age.aged, total: age.total })
      + (age.auto ? " " + t("The points PadSpan takes by itself at pinned beacons are not counted.") : "") : "",
    age.undated ? tn(age.undated, "{n} point holds no date, so PadSpan can't tell which receivers were in use then.",
      "{n} points hold no date, so PadSpan can't tell which receivers were in use then.") : "",
  ].filter(Boolean);
  if (ageLines.length) {
    ptsCard.appendChild(el("div", { class: "muted", "data-aged-points": "line", style: "font-size:12px;margin-bottom:10px;line-height:1.5" }, ageLines.join(" ")));
  }
  const ptsList = el("div", { style: "display:flex;flex-direction:column;gap:4px;max-height:320px;overflow-y:auto" });
  for (const pt of [...pts].reverse()) {
    // The plan it is kept on; one kept in metres alone (no plan): its floor.
    const mapName = maps.find(m => m.id === pt.map_id)?.name || pt.map_id || (pt.floor_id ? floorName(pt.floor_id) : "—");
    const sc = pt.scanner_readings?.length || 0;
    const mark = age && age.marks.get(pt.id);
    const rowWrap = el("div", {
      style: "display:flex;align-items:center;gap:8px;padding:6px 8px;background:#0a150e;border:1px solid #1b3526;border-radius:8px"
    });
    rowWrap.appendChild(el("div", { style: "flex:1;min-width:0" }, [
      el("div", { style: "font-size:12px;font-weight:600" }, pt.label || pt.room || t("Unlabeled")),
      el("div", { style: "font-size:11px;color:#78909c" },
        `${mapName} · ${tn(sc, "1 receiver", "{n} receivers")} · ${pt.collected_at?.slice(0, 10) || ""}`),
      mark && mark.aged ? el("div", { "data-aged-points": "mark", style: "font-size:11px;color:#fbbf24",
        title: t("Receivers that heard this point: {heard}. Still in the house: {still}. Today's receivers that never heard it: {never}.", mark) },
        t("taken with other receivers")) : null,
    ].filter(Boolean)));
    const delWrap = el("div");
    const makeDelBtn = () => {
      const b = el("button", { class: "btn tiny" }, t("Delete"));
      b.addEventListener("click", () => {
        delWrap.innerHTML = "";
        const yes = el("button", { class: "btn tiny", style: "background:#7f1d1d;border-color:#dc2626" }, t("Yes"));
        const no  = el("button", { class: "btn tiny" }, t("No"));
        yes.addEventListener("click", async () => {
          delWrap.innerHTML = "";
          try {
            await ctx.actions.calibrationDeletePoint(pt.id);
            ctx.state.calibration = await ctx.actions.calibrationGet();
            ctx.actions.renderRooms();
          } catch (e) {
            ctx.toast(t("Delete failed: {why}", { why: ctx.helpers.errorText(e) }), true);
            delWrap.appendChild(makeDelBtn());
          }
        });
        no.addEventListener("click", () => { delWrap.innerHTML = ""; delWrap.appendChild(makeDelBtn()); });
        delWrap.appendChild(yes); delWrap.appendChild(no);
      });
      return b;
    };
    delWrap.appendChild(makeDelBtn());
    rowWrap.appendChild(delWrap);
    ptsList.appendChild(rowWrap);
  }
  ptsCard.appendChild(ptsList);
  wrap.appendChild(ptsCard);
  // The Cleanup card (the owner, 2026-12-11: "Put that card in both locations"): suspected bad points and receivers,
  // each change careful and undoable; an administrator's. One card kept across redraws, so an open list stays open.
  if (CU && ctx.hass && ctx.hass.user && ctx.hass.user.is_admin) {
    if (!ctx.state._cleanupCard) {
      ctx.state._cleanupCard = CU.createCleanupCard({ callWS: (m) => ctx.actions.callWS(m), toast: (m, bad) => ctx.toast(m, bad),
        ask: async (q) => (typeof confirm === "function" ? confirm(q) : false), errorText: (e) => ctx.helpers.errorText(e) });
    }
    const card = ctx.state._cleanupCard;
    wrap.appendChild(card.node);
    if (ctx.state._cleanupAsked) {      // the Overview's location line sent here (location_health.js): the card opens
      ctx.state._cleanupAsked = false;
      setTimeout(() => {
        if (card.node.scrollIntoView) card.node.scrollIntoView({ behavior: "smooth", block: "start" });
        card.open().catch((e) => ctx.toast(ctx.helpers.errorText(e), true));
      }, 0);
    }
  }

  wrap.appendChild(_actionsCard());

  return wrap;
}

// ── Per-room accuracy scoreboard (gap #12, best-in-class roadmap) ─────────────
// room_confusion groups the SAME held-out predictions loo_accuracy already
// makes by their TRUE room, so "the model is ~1.8m off on average" becomes
// "the model is right 60% of the time in the Office, and confuses it with
// the Hallway 3 times" — actionable instead of a single blended number.
function _roomAccuracyCard(ctx, el, roomConf) {
  const card = el("div", { class: "card" });
  card.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:4px" }, t("Per-Room Accuracy")));
  card.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("Leave-one-out room prediction, grouped by the room each point was actually collected in.")));

  const rooms = Object.entries(roomConf.rooms).sort((a, b) => a[1].accuracy - b[1].accuracy);
  const rows = el("div", { style: "display:flex;flex-direction:column;gap:6px;margin-bottom:12px" });
  for (const [name, r] of rooms) {
    const pct = Math.round(r.accuracy * 100);
    const color = pct >= 80 ? "#52b788" : pct >= 50 ? "#f59e0b" : "#dc2626";
    rows.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px" }, [
      el("div", { style: "font-size:12px;width:110px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" }, name),
      el("div", { style: "flex:1;height:8px;background:#1b3526;border-radius:4px;overflow:hidden" }, [
        el("div", { style: `width:${pct}%;height:100%;background:${color}` }),
      ]),
      el("div", { style: `font-family:monospace;font-size:11px;color:${color};width:36px;text-align:right;flex-shrink:0` }, `${pct}%`),
      el("div", { class: "muted", style: "font-size:10px;width:52px;text-align:right;flex-shrink:0" }, `${r.correct}/${r.point_count}`),
    ]));
  }
  card.appendChild(rows);

  if (roomConf.confusion_pairs.length) {
    card.appendChild(el("div", { style: "font-weight:600;font-size:12px;color:#94a3b8;margin-bottom:6px" }, t("Confused With")));
    const confList = el("div", { style: "display:flex;flex-direction:column;gap:4px" });
    for (const p of roomConf.confusion_pairs.slice(0, 8)) {
      confList.appendChild(el("div", { style: "font-size:11px;color:#cbd5e1;display:flex;align-items:center;gap:6px" }, [
        el("span", {}, p.true_room),
        el("span", { style: "color:#f59e0b" }, "→"),
        el("span", {}, p.pred_room),
        el("span", { class: "badge warn", style: "margin-left:auto;font-size:10px" }, `×${p.count}`),
      ]));
    }
    card.appendChild(confList);
  }

  return card;
}

// Tinted room-to-room confusion links, drawn on a floor's drawing (metres;
// u: a hundredth of it, houseSvg's) — one <line> per confusion pair whose
// rooms both have a traced polygon/circle on THIS floor (rb: _floorPlan's),
// weighted (opacity + width) by how often that pair was confused so the worst
// pairs read as the boldest lines. Silently draws nothing for a pair with no
// centroid on this floor (multi-floor homes name rooms per floor).
function _confusionLinksSvg(roomConf, rb, u) {
  if (!roomConf || !roomConf.confusion_pairs.length) return "";
  const maxCount = Math.max(...roomConf.confusion_pairs.map(p => p.count));
  const n = FD.q;
  let svg = "";
  for (const p of roomConf.confusion_pairs) {
    const c1 = _roomCentroid(p.true_room, rb);
    const c2 = _roomCentroid(p.pred_room, rb);
    if (!c1 || !c2) continue;
    const w = (1 + 3 * (p.count / maxCount)) * u;
    const op = (0.35 + 0.5 * (p.count / maxCount)).toFixed(2);
    svg += `<line x1="${n(c1[0])}" y1="${n(c1[1])}" x2="${n(c2[0])}" y2="${n(c2[1])}" stroke="#dc2626" stroke-width="${n(w)}" opacity="${op}" stroke-dasharray="${n(2 * u)} ${n(1.5 * u)}"/>`;
  }
  return svg;
}

// ── Calibration Error Matrix (gap #3, best-in-class roadmap) ──────────────────
// Point × scanner grid: geometric (fabric) distance vs. what that scanner's
// own path-loss fit derives from the point's measured RSSI. See
// calibration_matrix.js's header for why this — not scanner-to-scanner — is
// the real "TX×RX" data this codebase has.
function _matrixTab(ctx, el, cs, calData) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const model = calData.model || {};
  const pts = calData.points || [];

  // Anchored beacons (gap #6, best-in-class roadmap) slot into this SAME
  // matrix as extra, continuously-refreshed rows — the ground truth is the
  // beacon's DECLARED pin position (anchor_true_x_m/y_m), never its own
  // live solved x_m/y_m, which would make the row compare the solve
  // against itself. "anchor:" + key is a marker buildCalibrationMatrix
  // passes through unmodified as pointId, so the render loop below can
  // tell an anchor row from a one-off calibration walk point without the
  // pure matrix module needing to know "anchor" is a concept at all.
  const liveObjs = ctx.state.live?.snapshot?.objects?.list || [];
  const anchors = liveObjs.filter(o => o._pinned && o.anchor_true_x_m != null);
  const anchorPoints = anchors.map(o => ({
    id: "anchor:" + (o.key || o.address || o.entity_id || ""),
    x_m: o.anchor_true_x_m, y_m: o.anchor_true_y_m, floor_id: o.anchor_true_floor_id,
    room: o.room, label: (o.user_label || o.name || o.key || "anchor"),
    // A held reading is no measurement (positioning_held_readings sends each reading's age): heard this poll only.
    scanner_readings: Object.entries(o._source_rssi || {}).filter(([source]) => !(o._source_rssi_age_s || {})[source])
      .map(([source, mean_rssi]) => ({ source, mean_rssi })),
  }));

  const infoCard = el("div", { class: "card" });
  infoCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px" }, [t("Accuracy by spot") + " ", ctx.helpers.helpBtn("calibration_matrix")]));
  infoCard.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:10px" },
    t("Each cell compares a point's known distance to a receiver (from the room and receiver layout) against the distance that receiver's path-loss fit derives from the point's own measured RSSI. Blue = the fit reports the point farther than it really is · green = accurate · red = closer than it really is. Grey = that receiver never heard this point. 📍 rows are anchored beacons — pinned to a known position, refreshed live every poll instead of a one-off walk.")));

  if (anchors.length) {
    const driftColor = { ok: "#52b788", warn: "#f59e0b", bad: "#f87171", unknown: "#4a6052" };
    const driftCard = el("div", { class: "card" });
    driftCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:8px" }, t("📍 Anchored Beacon Drift")));
    const tbody = el("tbody");
    for (const o of anchors) {
      const sev = o.anchor_drift_severity || "unknown";
      tbody.appendChild(el("tr", {}, [
        el("td", { style: "font-size:11px" }, deviceName(o, o.key)),
        el("td", { class: "muted", style: "font-size:11px" }, o.room || "—"),
        el("td", { style: "font-family:monospace;font-size:11px" }, o.anchor_drift_m != null ? `${o.anchor_drift_m}m` : "—"),
        el("td", { style: `font-size:11px;font-weight:700;color:${driftColor[sev]}` },
          ({ ok: t("OK"), warn: t("WARN"), bad: t("BAD"), unknown: t("UNKNOWN") })[sev] || sev.toUpperCase()),
      ]));
    }
    driftCard.appendChild(el("table", { class: "table" }, [
      el("thead", {}, el("tr", {}, [el("th", {}, t("Beacon")), el("th", {}, t("Room")), el("th", {}, t("Drift")), el("th", {}, t("Status"))])),
      tbody,
    ]));
    wrap.appendChild(driftCard);
  }
  const recomputeWrap = el("div");
  const makeRecomputeBtn = () => {
    const b = el("button", { class: "btn" }, t("Relearn (recompute model)"));
    b.addEventListener("click", async () => {
      recomputeWrap.innerHTML = "";
      recomputeWrap.appendChild(el("span", { class: "muted", style: "font-size:12px" }, t("Recomputing…")));
      try {
        await ctx.actions.calibrationComputeModel();
        ctx.state.calibration = await ctx.actions.calibrationGet();
        ctx.toast(t("Model recomputed."));
        ctx.actions.renderRooms();
      } catch (e) {
        ctx.toast(t("Recompute failed: {why}", { why: ctx.helpers.errorText(e) }), true);
        recomputeWrap.innerHTML = "";
        recomputeWrap.appendChild(makeRecomputeBtn());
      }
    });
    return b;
  };
  recomputeWrap.appendChild(makeRecomputeBtn());
  infoCard.appendChild(recomputeWrap);
  wrap.appendChild(infoCard);

  const pathLoss = model.path_loss || {};
  if (!Object.keys(pathLoss).length) {
    wrap.appendChild(el("div", { class: "card" }, [
      el("div", { class: "muted" }, t("No path-loss fits yet — collect calibration points and Compute Model on the Model tab first.")),
    ]));
    return wrap;
  }

  const matrix = buildCalibrationMatrix({
    points: pts.concat(anchorPoints),
    pathLoss,
    scannerPositions: ctx.state.model?.scanner_positions_m || {},
    floorElevations: ctx.state.model?.floor_elevations || {},
    settings: ctx.state.settings || {},
  });

  if (!matrix.rows.length || !matrix.scanners.length) {
    wrap.appendChild(el("div", { class: "card" }, [
      el("div", { class: "muted" }, t("No metre-space calibration points (or anchored beacons) against a positioned, metre-fitted receiver yet.")),
    ]));
    return wrap;
  }

  const gridCard = el("div", { class: "card" });
  gridCard.appendChild(el("div", { style: "font-weight:700;font-size:14px;margin-bottom:10px" }, t("Point × Receiver error (metres)")));
  const tableWrap = el("div", { style: "overflow-x:auto" });
  const thead = el("thead", {}, el("tr", {}, [
    el("th", {}, t("Point")),
    ...matrix.scanners.map(src => el("th",
      { style: "font-size:10px;max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" },
      _rxShown(ctx, src, pathLoss[src].scanner_name))),
  ]));
  const tbody = el("tbody");
  for (const row of matrix.rows) {
    const cellEls = matrix.scanners.map(src => {
      const c = row.cells[src];
      if (!c) return el("td", { style: "background:#0a150e;text-align:center;color:#4a6052;font-size:10px" }, "—");
      const color = errorColor(c.error_m);
      const sign = c.error_m > 0 ? "+" : "";
      return el("td", {
        style: `background:${color};text-align:center;font-size:10px;font-weight:600;color:#071008;cursor:default`,
        title: t("Expected {exp}m · Measured {meas}m · Error {err}m · RSSI {rssi}dBm", { exp: c.expected_m, meas: c.measured_m, err: `${sign}${c.error_m}`, rssi: c.rssi }),
      }, `${sign}${c.error_m}`);
    });
    const isAnchor = row.pointId.startsWith("anchor:");
    tbody.appendChild(el("tr", {}, [
      el("td", { style: "font-size:11px;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" },
        (isAnchor ? "📍 " : "") + (row.label || row.room || t("Unlabeled"))),
      ...cellEls,
    ]));
  }
  tableWrap.appendChild(el("table", { class: "table" }, [thead, tbody]));
  gridCard.appendChild(tableWrap);
  wrap.appendChild(gridCard);

  return wrap;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

// ── Find all BLE advertisements for the given device ID ───────────────────────
// Returns { myAds, perRadio, targetAddr, obj } where perRadio is {source→{name,rssi,age_s}} and obj the snapshot's
// object it matched (null: none; the Radio verifier reads where that object was placed).
// Handles MAC addresses, entity_id values, canonical_id (private_ble), and iBeacon keys.
function _findBeaconAds(snap, deviceId) {
  if (!snap || !deviceId) return { myAds: [], perRadio: {}, targetAddr: "", obj: null };
  const rawId = String(deviceId).trim();
  const upperId = rawId.toUpperCase();
  const objects = snap?.objects?.list || [];

  // Resolve device — collect ALL addresses (handles rotating-MAC private_ble devices)
  let targetAddr = "", matched = null;
  const targetAddrs = new Set();

  // Helper: extract all addresses from an object
  const _collectAddrs = (obj) => {
    if (obj.address) targetAddrs.add(obj.address.toUpperCase());
    for (const a of (obj.all_addresses || [])) { if (a) targetAddrs.add(String(a).toUpperCase()); }
  };

  if (upperId.match(/^[0-9A-F:]{17}$/)) {
    // Direct MAC address
    targetAddr = upperId;
    targetAddrs.add(upperId);
    const obj = objects.find(o =>
      (o.address || "").toUpperCase() === upperId ||
      (o.all_addresses || []).some(a => String(a).toUpperCase() === upperId)
    );
    if (obj) { matched = obj; _collectAddrs(obj); }
  } else {
    // Try multiple resolution strategies:
    // 1) entity_id match
    let obj = objects.find(o =>
      (o.entity_id || "") === rawId || (o.entity_id || "").toUpperCase() === upperId
    );
    // 2) canonical_id match (private_ble phones)
    if (!obj) obj = objects.find(o => (o.canonical_id || "") === rawId);
    // 3) key match (ibeacon:uuid:major:minor)
    if (!obj) obj = objects.find(o => (o.key || "") === rawId);
    // 4) address match (iBeacon address field = uuid key)
    if (!obj) obj = objects.find(o => (o.address || "") === rawId);

    if (obj) {
      matched = obj;
      targetAddr = (obj.address || "").toUpperCase();
      _collectAddrs(obj);
    }

    // 5) If entity_id selected but no BLE address found, try matching via linked_entities.
    //    Bermuda tracker entities don't have a BLE MAC themselves, but may reference
    //    the same HA device as a BLE object that does have advertisements.
    if (!targetAddrs.size && rawId.includes(".")) {
      for (const o of objects) {
        if ((o.linked_entities || []).includes(rawId)) {
          matched = o;
          _collectAddrs(o);
          if (!targetAddr && o.address) targetAddr = o.address.toUpperCase();
          break;
        }
      }
    }
  }

  // Build source → display name from snap.ble.radios
  // Include both device name and area for full context
  const radioNameMap = {};
  for (const r of (snap?.ble?.radios || [])) {
    if (!r.source) continue;
    const devName = r.name || r.source;
    const area = r.area_name || r.area || "";
    radioNameMap[r.source] = area && area !== devName ? `${devName} · ${area}` : devName;
  }

  // For private_ble devices, also collect the canonical_id so we can match via _xref
  let targetCanonical = "";
  if (targetAddrs.size > 0) {
    const cObj = objects.find(o => o.kind === "private_ble" && (
      (o.canonical_id || "") === rawId ||
      targetAddrs.has((o.address || "").toUpperCase()) ||
      (o.all_addresses || []).some(a => targetAddrs.has(String(a).toUpperCase()))
    ));
    if (cObj && cObj.canonical_id) targetCanonical = cObj.canonical_id;
  }

  // Filter raw advertisements by ANY known address for this device.
  // For private_ble (rotating MAC), also match via _xref.canonical_id on the ad
  // to catch addresses that rotated AFTER the object was built.
  const myAds = (snap?.ble?.advertisements || []).filter(ad => {
    const adAddr = (ad.address || "").toUpperCase();
    if (targetAddrs.size > 0 && targetAddrs.has(adAddr)) return true;
    if (targetCanonical && ad._xref && ad._xref.canonical_id === targetCanonical) return true;
    if (!targetAddrs.size && !targetCanonical && adAddr === upperId) return true;
    return false;
  });

  // Build per-radio map — keep the FRESHEST reading per radio (lowest age_s),
  // falling back to strongest only when ages are equal/unknown. A stale cached
  // ad can be stronger than the live one and would otherwise mask it.
  const perRadio = {};
  for (const ad of myAds) {
    const src = String(ad.source || "");
    if (!src) continue;
    const cur = perRadio[src];
    const adAge = (typeof ad.age_s === "number") ? ad.age_s : Infinity;
    const curAge = cur && (typeof cur.age_s === "number") ? cur.age_s : Infinity;
    if (!cur || adAge < curAge || (adAge === curAge && (ad.rssi || -200) > (cur.rssi || -200))) {
      perRadio[src] = {
        name: radioNameMap[src] || src,
        rssi: ad.rssi,
        age_s: ad.age_s,
      };
    }
  }
  return { myAds, perRadio, targetAddr, obj: matched };
}

// ── Calibration sample quality gate (P0-11.1) ────────────────────────────────
// Collection loops poll the snapshot once per second, but a scanner that last
// heard the beacon minutes ago keeps serving the same cached advertisement —
// without a gate it contributes 15-60 identical stale samples per point.
const _CAL_MAX_AGE_S = 10;

// How old a reading of `snap` is now, in seconds: its age when the snapshot was
// built (age_s; none known counts as 0) plus the time since that build finished,
// on this screen's clock (_builtAtMs, panel.js _getLiveSnapshot). A snapshot can
// be shared for up to a minute with Low-power refresh on (#118), so age_s alone
// let a reading from before the phone reached its spot pass as fresh. The
// build's own seconds are not counted (a slow build on a small machine would
// leave a capture nothing): only a check that a reading was heard after some
// moment adds them (_buildS, views/radio_verifier.js). null when the snapshot's
// own age is unknown.
function _readingAgeS(info, snap) {
  const built = snap && snap._builtAtMs;
  if (typeof built !== "number" || !isFinite(built)) return null;
  const at = (typeof info.age_s === "number" && isFinite(info.age_s)) ? info.age_s : 0;
  return at + Math.max(0, (performance.now() - built) / 1000);
}

// Decide whether info ({rssi, age_s}), a reading of `snap`, is a NEW usable
// sample for radio `src`. lastMap tracks the previously accepted/seen
// {rssi, age_s} per radio, age_s as _readingAgeS counts it.
// Rejects: non-numeric rssi; a reading whose age is unknown or older than
// _CAL_MAX_AGE_S; and repeats of the same cached ad (rssi identical while its
// age only grows between polls).
function _acceptCalSample(lastMap, src, info, snap) {
  if (typeof info.rssi !== "number") return false;
  const age = _readingAgeS(info, snap);
  if (age == null || age > _CAL_MAX_AGE_S) return false;
  const prev = lastMap[src];
  lastMap[src] = { rssi: info.rssi, age_s: age };
  if (prev && prev.rssi === info.rssi && age >= prev.age_s) {
    // Same rssi and age did not reset since last tick → same cached ad.
    return false;
  }
  return true;
}

function _totalSamples(cs) {
  return Object.values(cs.readings || {}).reduce((t, r) => t + r.samples.length, 0);
}

/** Path-loss inputs for one scanner: its calibration fit + the site settings. */
function _plOpts(ctx, src){
  const fits = (ctx && ctx.state && ctx.state.model && ctx.state.model.path_loss) || {};
  return { fit: fits[src] || null, settings: (ctx && ctx.state && ctx.state.settings) || null };
}

function _rssiRow(el, name, rssi, samples, age_s, txPower, opts) {
  const pct = Math.max(0, Math.min(100, ((rssi ?? -100) + 100) / 60 * 100));
  const color = pct >= 66 ? "#52b788" : pct >= 33 ? "#f59e0b" : "#dc2626";
  // Distance comes from the shared path-loss model, so this screen and the
  // positioning engine agree. It used to hard-code n = 2.5 and rssi_1m = -59
  // while the engine used the configured values and, where calibration had
  // produced one, this scanner's own fitted pair — so tuning either moved
  // only half the system.
  const o = opts || {};
  const distStr = formatDistanceM(estimateDistanceM(rssi, o.fit, txPower, o.settings));
  // Age label
  let ageStr = null;
  if (age_s != null && isFinite(age_s)) {
    ageStr = age_s < 60 ? t("{n}s ago", { n: Math.round(age_s) }) : t("{n}m ago", { n: Math.floor(age_s / 60) });
  }
  return el("div", {
    style: "display:flex;align-items:center;gap:8px;padding:4px 0"
  }, [
    el("div", { style: "font-size:11px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#94a3b8" }, name || "?"),
    ageStr
      ? el("div", { style: "font-size:10px;color:#78909c;width:40px;text-align:right;flex-shrink:0" }, ageStr)
      : null,
    el("div", { style: "width:80px;height:6px;background:#1b3526;border-radius:3px;overflow:hidden;flex-shrink:0" }, [
      el("div", { style: `width:${pct.toFixed(0)}%;height:100%;background:${color}` }),
    ]),
    el("div", { style: "font-family:monospace;font-size:11px;color:#e2e8f0;width:48px;text-align:right;flex-shrink:0" },
      rssi != null ? rssi + " dBm" : "—"),
    distStr
      ? el("div", { style: "font-size:10px;color:#78909c;width:38px;text-align:right;flex-shrink:0" }, distStr)
      : null,
    samples != null
      ? el("div", { style: "font-size:10px;color:#78909c;width:28px;text-align:right;flex-shrink:0" }, "×" + samples)
      : null,
  ].filter(Boolean));
}

// Roam's coverage heatmap: how well `pts` (calibration points on one map)
// blankets a gridN×gridN grid over that map. Each point spreads a Gaussian
// "reach" (sigma = SIGMA_C grid cells) onto every cell — near cells get most
// of its contribution, far cells get almost none — and a cell's value is the
// SUM of every point's contribution, clamped to 1. This is deliberately not
// nearest-point-distance: two points close together should read as MORE
// covered than either alone (their Gaussians add), which is what "walk a
// few extra steps near a wall for better signal" actually looks like on the
// ground, not a Voronoi diagram of exact nearest-neighbour cells.
function _computeCoverage(pts, gridN) {
  const grid = new Array(gridN * gridN).fill(0);
  for (const pt of pts) {
    const px = pt.x_frac * gridN;
    const py = pt.y_frac * gridN;
    for (let cy = 0; cy < gridN; cy++) {
      for (let cx = 0; cx < gridN; cx++) {
        const dist = Math.sqrt((cx + 0.5 - px) ** 2 + (cy + 0.5 - py) ** 2);
        const contrib = Math.exp(-(dist ** 2) / (2 * SIGMA_C ** 2));
        const idx = cy * gridN + cx;
        grid[idx] = Math.min(1, grid[idx] + contrib);
      }
    }
  }
  return grid;
}

// Picks the single worst-covered cell in _computeCoverage's grid as the next
// place to walk to — Roam's blue crosshair. Ties break toward the FIRST cell
// scanned (top-left, row-major), which is fine: a genuine tie means either
// choice is an equally good next step. The small edgePen on border cells is
// not a coverage discount — it nudges the target inward on a tie so the
// suggested spot tends to land somewhere reachable near the middle of a
// room rather than pinned against a wall or the map's own edge, where a
// grid cell can score as "uncovered" simply for being outside every
// existing point's Gaussian reach, not because a person could usefully
// stand there.
function _nextTarget(grid, gridN) {
  let min = 2, bx = 0.5, by = 0.5;
  for (let cy = 0; cy < gridN; cy++) {
    for (let cx = 0; cx < gridN; cx++) {
      const v = grid[cy * gridN + cx];
      const edgePen = (cx === 0 || cx === gridN - 1 || cy === 0 || cy === gridN - 1) ? 0.05 : 0;
      if (v + edgePen < min) {
        min = v + edgePen;
        bx = (cx + 0.5) / gridN;
        by = (cy + 0.5) / gridN;
      }
    }
  }
  return { x_frac: bx, y_frac: by };
}

// Picks the room LOO trusts least, from room_confusion (gap #12). Rooms
// with only 1 held-out point are skipped — one wrong guess out of one is
// noise, not a pattern worth sending someone to go collect more of.
// `suggested` scales with how far off accuracy is: a room that's only
// right half the time needs more extra points than one at 75%.
function _weakestRoom(roomConf) {
  const candidates = Object.entries(roomConf.rooms || {})
    .filter(([, r]) => r.point_count >= 2 && r.accuracy < 0.8);
  if (!candidates.length) return null;
  candidates.sort((a, b) => a[1].accuracy - b[1].accuracy);
  const [name, r] = candidates[0];
  const topConfusion = (roomConf.confusion_pairs || []).find(p => p.true_room === name);
  const suggested = Math.max(2, Math.min(6, Math.round((1 - r.accuracy) * 5) + 1));
  return { name, accuracy: r.accuracy, confusedWith: topConfusion?.pred_room || null, suggested };
}

// ── Tune tab — 3D iso map with draggable receiver markers ──────────────────
function _tuneTab(ctx, el, cs, calData) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:10px" });
  const maps_list = (ctx.state.maps && ctx.state.maps.list) ? ctx.state.maps.list : [];

  if (!maps_list.length) {
    wrap.appendChild(el("div", { class: "card" }, [
      el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px;color:#52b788" }, t("No Maps Uploaded")),
      el("div", { style: "font-size:12px;color:#94a3b8" },
        t("Upload floor plan images in Mapping first, then return here to fine-tune receiver positions.")),
    ]));
    return wrap;
  }

  // Explainer card
  wrap.appendChild(el("div", { class: "card", style: "border-color:#52b788" }, [
    el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px;color:#52b788" }, t("Receiver Position Tuning")),
    el("div", { style: "font-size:12px;color:#94a3b8;line-height:1.5" },
      t("Drag BLE receiver markers to match their real-world positions. This tilted map stacks the floors with the Overview's saved Gap and L/R. Saves go to the room and receiver layout.")),
  ]));

  // ── Constants & state ─────────────────────────────────────────────────────
  const TILE = 220, CX = 380, CY = 590, W = 760, BASE_H = 940;
  const LAYER_PAL = ["#52b788","#f59e0b","#60a5fa","#e879f9","#fb923c","#34d399","#f87171","#a78bfa"];
  const _esc = s => String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
  // roomColor may not exist in standalone calibration panel — provide fallback
  const roomColorFn = ctx.helpers.roomColor || (name => {
    let h = 0; const s = String(name || "");
    for (let i = 0; i < s.length; i++) { h = Math.imul(h ^ s.charCodeAt(i), 16777619); }
    return `hsl(${(h >>> 0) % 360} 70% 55%)`;
  });

  // Live radios from snapshot — used to filter stale receivers
  const _snap = (ctx.state.live && ctx.state.live.snapshot) || null;
  const _liveRadios = _snap?.ble?.radios || [];

  if (!ctx.state._calibTune) ctx.state._calibTune = {
    fg: ctx.state.settings?.overview_iso_floor_gap ?? 150,
    hg: ctx.state.settings?.overview_iso_horiz_gap ?? 0,
    focusIdx: 0,
    draftReceivers: {},   // mapId → [{id,label,x,y,room}]
    dirtyMaps: {},        // mapId → true
    selectedRx: null,     // {mapId, rxId}
    pendingPlace: null,   // {source, name, area_name} — awaiting dblclick on map
    _mapsStamp: null,     // tracks when maps data last changed
  };
  const ts = ctx.state._calibTune;

  // The radio list and map below are drawn once, from this snapshot, and
  // the poll does not rebuild this view (a rebuild every 5 s would fight
  // drags and placements). Guided Calibration opened while HA's Bluetooth
  // was still coming up kept saying "no scanners" after the radios arrived
  // (#88). panel.js's poll asks this after each live snapshot and rebuilds
  // (through its drag / confirm / focus guards) only when the radio set
  // changed — never while a radio waits to be placed or a save is writing.
  // What was drawn is recorded here, at render, so a rebuild a guard held
  // back is asked for again on the next poll.
  const _radioSigDrawn = tuneRadioSig(ctx.state);
  ctx.state._calibLiveChanged = () =>
    !ts.pendingPlace && !ts._tuneBusy && tuneRadioSig(ctx.state) !== _radioSigDrawn;

  // Single authoritative draft-sync, shared by initial render and
  // Reset (see tuneSyncTuneDrafts): seeds empty drafts, reseeds CLEAN
  // maps on metadata change, and reconciles clean drafts from the fabric
  // whenever maps OR model data changed — a model arriving after the
  // initial map-seeded render is the normal first-paint order. Dirty
  // drafts (unsaved edits, failed writes) are never touched here.
  tuneSyncTuneDrafts(ts, maps_list,
    (ctx.state.model || {}).scanner_positions_m || {},
    (ctx.state.model || {}).map_transforms || {});
  const hasDirty = Object.values(ts.dirtyMaps || {}).some(Boolean);
  let _fg = ts.fg, _hg = ts.hg;

  // ── Transforms ────────────────────────────────────────────────────────────
  const iso = (wx, wy, wz) => [CX + (wx - wy) * TILE * 0.866 + wz * _hg, CY + (wx + wy) * TILE * 0.5 - wz * _fg];
  const pt  = c => `${Math.round(c[0])},${Math.round(c[1])}`;
  const pts = cs => cs.map(pt).join(" ");

  // Inverse iso: screen → world at known z-level
  const invIso = (sx, sy, z) => {
    const ax = sx - CX - z * _hg;
    const ay = sy - CY + z * _fg;
    const A = TILE * 0.866, B = TILE * 0.5;
    const wx = (ax / A + ay / B) / 2;
    const wy = (ay / B - ax / A) / 2;
    return [wx, wy];
  };

  // Filter & sort maps
  const hiddenIds = ctx.state.maps._hiddenMapIds || new Set();
  const sorted = [...maps_list].filter(m => !hiddenIds.has(m.id)).sort((a, b) => (a.stack?.z_level || 0) - (b.stack?.z_level || 0));
  const byLevel = new Map();
  for (const m of sorted) { const z = m.stack?.z_level ?? 0; if (!byLevel.has(z)) byLevel.set(z, []); byLevel.get(z).push(m); }
  const sortedIsoLevels = [...byLevel.keys()].sort((a, b) => a - b);
  const levelColor = z => LAYER_PAL[sortedIsoLevels.indexOf(z) % LAYER_PAL.length];

  // Floor focus slider positions
  const _isoPos = [null];
  for (let i = 0; i < sortedIsoLevels.length; i++) {
    _isoPos.push(sortedIsoLevels[i]);
    if (i < sortedIsoLevels.length - 1) _isoPos.push([sortedIsoLevels[i], sortedIsoLevels[i + 1]]);
  }
  ts.focusIdx = Math.max(0, Math.min(ts.focusIdx, _isoPos.length - 1));
  const _getFocusZ = idx => _isoPos[Math.max(0, Math.min(idx, _isoPos.length - 1))];
  const _getFocusLbl = idx => {
    const pos = _getFocusZ(idx);
    if (pos === null) return t("All floors");
    const fl = ctx.state.model?.floors || [];
    const zArr = Array.isArray(pos) ? pos : [pos];
    return zArr.map(z => { const f = fl.find(x => x.level === z); return f ? (f.name || `L${z}`) : `L${z}`; }).join(" + ");
  };

  // Per-map forward+inverse transforms (shared stack_transform.js module)
  const mapXforms = {};
  for (const m of sorted) {
    const stk = m.stack || {};
    const xf = mapXform(ctx.state.model, m);
    if (!xf) continue;     // unplaced, or no world frame: draw nothing
    mapXforms[m.id] = { z: stk.z_level || 0, mapPt: xf.mapPt, invMapPt: xf.invMapPt };
  }

  // ── Build SVG ───────────────────────────────────────────────────────────────
  const LEGEND_H = sortedIsoLevels.length * 30 + 24;
  const buildTuneSVG = (focusZ) => {
    const slabWZ = 18 / _fg;
    const maxIsoZ = sortedIsoLevels.length ? sortedIsoLevels[sortedIsoLevels.length - 1] : 0;
    const viewY = Math.min(0, CY - maxIsoZ * _fg - 50);
    const HTOTAL = BASE_H + LEGEND_H - viewY;
    let s = `<svg viewBox="0 ${viewY} ${W} ${HTOTAL}" xmlns="http://www.w3.org/2000/svg" width="100%" style="max-height:${HTOTAL}px;display:block;font-family:system-ui,sans-serif">`;
    s += `<rect x="0" y="${viewY}" width="${W}" height="${HTOTAL}" fill="#071008"/>`;

    // Floor patterns
    s += `<defs>`;
    sortedIsoLevels.forEach((z2, li) => {
      const c2 = levelColor(z2);
      if (li === 0) {
        s += `<pattern id="tpat_${li}" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">`;
        s += `<path d="M12,2 C16,2 19,6 19,11 C19,16 16,21 12,22 C8,21 5,16 5,11 C5,6 8,2 12,2 Z" fill="none" stroke="${c2}" stroke-width="0.7" opacity="0.14"/>`;
        s += `<path d="M12,2 C13.5,0 15.5,0.5 14.5,2.5 C13.5,1.5 12,2 12,2 Z" fill="${c2}" opacity="0.11"/>`;
        s += `<circle cx="12" cy="15" r="1.4" fill="${c2}" opacity="0.1"/>`;
        s += `</pattern>`;
      } else if (li === 2) {
        s += `<pattern id="tpat_${li}" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">`;
        s += `<line x1="0" y1="12" x2="12" y2="0" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
        s += `<line x1="0" y1="0" x2="12" y2="12" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
        s += `</pattern>`;
      } else if (li >= 3) {
        s += `<pattern id="tpat_${li}" x="0" y="0" width="16" height="13.86" patternUnits="userSpaceOnUse">`;
        s += `<circle cx="0" cy="0" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="8" cy="6.93" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="16" cy="0" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="0" cy="13.86" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="16" cy="13.86" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `</pattern>`;
      }
    });
    s += `</defs>`;

    if (!sorted.length) {
      s += `<text x="${W / 2}" y="${BASE_H / 2}" text-anchor="middle" fill="#4a6052" font-size="13">${_esc(t("All layers hidden"))}</text>`;
      s += `</svg>`; return s;
    }

    // ── Pass 1: Floor slabs + room polygons (bottom to top) ──
    for (const [z, group] of [...byLevel.entries()].sort((a, b) => a[0] - b[0])) {
      const isFocused = focusZ === null || (Array.isArray(focusZ) ? focusZ.includes(z) : focusZ === z);
      const go = isFocused ? 1.0 : 0.1;
      const lyrColor = levelColor(z);
      const lidx = sortedIsoLevels.indexOf(z);

      // Bounding box for all maps at this level
      let x0 = Infinity, y0_ = Infinity, x1 = -Infinity, y1_ = -Infinity;
      for (const m of group) {
        const xf = mapXforms[m.id]; if (!xf) continue;
        for (const [cx, cy] of [[0, 0], [1, 0], [1, 1], [0, 1]]) {
          const [wx, wy] = xf.mapPt(cx, cy);
          x0 = Math.min(x0, wx); y0_ = Math.min(y0_, wy); x1 = Math.max(x1, wx); y1_ = Math.max(y1_, wy);
        }
      }
      if (!isFinite(x0)) { x0 = 0; y0_ = 0; x1 = 1; y1_ = 0.75; }

      const TL = iso(x0, y0_, z), TR = iso(x1, y0_, z), BR = iso(x1, y1_, z), BL = iso(x0, y1_, z);
      const TR_b = iso(x1, y0_, z - slabWZ), BR_b = iso(x1, y1_, z - slabWZ), BL_b = iso(x0, y1_, z - slabWZ);

      s += `<g opacity="${go}">`;
      s += `<polygon points="${pts([TR, BR, BR_b, TR_b])}" fill="#0d2318" fill-opacity="0.35" stroke="#253e2e" stroke-width="0.8"/>`;
      s += `<polygon points="${pts([BL, BR, BR_b, BL_b])}" fill="#0a1a12" fill-opacity="0.3" stroke="#253e2e" stroke-width="0.8"/>`;
      s += `<polygon points="${pts([TL, TR, BR, BL])}" fill="#0f2017" fill-opacity="0.06" stroke="${lyrColor}" stroke-width="1.5" stroke-dasharray="10,5" opacity="0.5"/>`;
      if (lidx !== 1) { s += `<polygon points="${pts([TL, TR, BR, BL])}" fill="url(#tpat_${lidx})" stroke="none"/>`; }

      // Room polygons + labels
      for (const m of group) {
        const xf = mapXforms[m.id]; if (!xf) continue;
        for (const [room, b] of Object.entries(m.room_bounds || {})) {
          if (!b || b.type !== "poly" || !Array.isArray(b.points) || b.points.length < 3) continue;
          const color = roomColorFn(room);
          const pp = b.points.map(p => { const [wx, wy] = xf.mapPt(p[0], p[1]); return pt(iso(wx, wy, z)); }).join(" ");
          s += `<polygon points="${pp}" fill="${color}" fill-opacity="0.2" stroke="${color}" stroke-width="1.5" opacity="0.9" pointer-events="none"/>`;
          const cx2 = b.points.reduce((a, p) => a + p[0], 0) / b.points.length;
          const cy2 = b.points.reduce((a, p) => a + p[1], 0) / b.points.length;
          const [lwx, lwy] = xf.mapPt(cx2, cy2);
          const [lix, liy] = iso(lwx, lwy, z);
          s += `<text x="${Math.round(lix)}" y="${Math.round(liy) + lidx * 2}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="7" pointer-events="none">${_esc(room)}</text>`;
        }
      }

      // Layer index dot
      s += `<circle cx="${Math.round(BL[0])}" cy="${Math.round(BL[1])}" r="15" fill="${lyrColor}" opacity="0.95"/>`;
      s += `<text x="${Math.round(BL[0])}" y="${Math.round(BL[1]) + 6}" text-anchor="middle" fill="#071008" font-size="14" font-weight="700">${lidx + 1}</text>`;
      s += `</g>`;
    }

    // ── Pass 2: Receiver markers ON TOP of all slabs (always interactive) ──
    for (const [z, group] of [...byLevel.entries()].sort((a, b) => a[0] - b[0])) {
      const isFocused = focusZ === null || (Array.isArray(focusZ) ? focusZ.includes(z) : focusZ === z);
      const go = isFocused ? 1.0 : 0.1;
      s += `<g opacity="${go}">`;
      for (const m of group) {
        const xf = mapXforms[m.id]; if (!xf) continue;
        const draft = ts.draftReceivers[m.id] || [];
        for (const r of draft) {
          const [wx, wy] = xf.mapPt(r.x || 0, r.y || 0);
          const [px, py] = iso(wx, wy, z);
          const isSel = ts.selectedRx && ts.selectedRx.mapId === m.id && ts.selectedRx.rxId === r.id;
          const rx = Math.round(px), ry = Math.round(py);
          const _full = _rxShown(ctx, r.source, r.label || r.id) || "R";
          const lbl = _full.length > 20 ? _full.substring(0, 19) + "…" : _full;
          const tip = `${_rxShown(ctx, r.source, r.label || r.id) || t("Receiver")}${r.room ? " | " + t("Room: {room}", { room: r.room }) : ""} | x: ${(r.x * 100).toFixed(1)}% y: ${(r.y * 100).toFixed(1)}%`;

          s += `<g data-rx-id="${_esc(r.id)}" data-map-id="${_esc(m.id)}" data-z="${z}" data-tip="${_esc(tip)}" style="cursor:grab">`;
          // Transparent hit area for easier clicking/dragging
          s += `<circle cx="${rx}" cy="${ry}" r="22" fill="transparent" stroke="none"/>`;
          // Selection highlight
          if (isSel) s += `<circle cx="${rx}" cy="${ry}" r="22" fill="none" stroke="#fbbf24" stroke-width="2" stroke-dasharray="4,3" opacity="0.9"/>`;
          // Outer pulse ring
          s += `<circle cx="${rx}" cy="${ry}" r="16" fill="none" stroke="#52b788" stroke-width="1.2" opacity="0.35"/>`;
          // Middle ring
          s += `<circle cx="${rx}" cy="${ry}" r="10" fill="none" stroke="#52b788" stroke-width="1.8" opacity="0.7"/>`;
          // Center dot
          s += `<circle cx="${rx}" cy="${ry}" r="5" fill="#52b788" opacity="0.95"/>`;
          // Label below
          const lblW = Math.min(lbl.length * 6 + 8, 132);
          s += `<rect x="${rx - lblW / 2}" y="${ry + 18}" width="${lblW}" height="13" rx="3" fill="#071008" opacity="0.8"/>`;
          s += `<text x="${rx}" y="${ry + 28}" text-anchor="middle" fill="#52b788" font-size="9" font-weight="600">${_esc(lbl)}</text>`;
          s += `</g>`;
        }
      }
      s += `</g>`;
    }

    // Legend
    s += `<line x1="10" y1="${BASE_H + 4}" x2="${W - 10}" y2="${BASE_H + 4}" stroke="#1b3526" stroke-width="0.8"/>`;
    sortedIsoLevels.forEach((z, i) => {
      const ly = BASE_H + 10 + i * 30;
      const color = levelColor(z);
      const groupLabel = byLevel.get(z).map(m => m.name || m.id).join(" + ");
      s += `<circle cx="18" cy="${ly + 11}" r="11" fill="${color}" opacity="0.9"/>`;
      s += `<text x="18" y="${ly + 15}" text-anchor="middle" fill="#071008" font-size="12" font-weight="700">${i + 1}</text>`;
      s += `<text x="36" y="${ly + 15}" fill="${color}" font-size="18" font-weight="500">${_esc(groupLabel)}</text>`;
    });

    s += `</svg>`;
    return s;
  };

  // ── DOM: SVG container ──────────────────────────────────────────────────────
  const isoWrap = document.createElement("div");
  isoWrap.style.cssText = "position:relative;margin-top:6px";

  const isoDiv = document.createElement("div");
  isoDiv.style.cssText = "overflow:auto;border-radius:8px;background:#071008;padding:8px;touch-action:none";
  isoDiv.innerHTML = buildTuneSVG(_getFocusZ(ts.focusIdx));

  // Hover tooltip
  const tipEl = document.createElement("div");
  tipEl.style.cssText = "position:absolute;top:8px;left:8px;background:rgba(7,16,8,0.92);" +
    "border:1px solid #2d6a4f;border-radius:8px;padding:6px 10px;font-size:11px;color:#a7f3d0;" +
    "pointer-events:none;white-space:pre-line;max-width:min(260px,calc(100vw - 40px));z-index:5;display:none;" +
    "font-family:ui-monospace,SFMono-Regular,Consolas,monospace;line-height:1.5";
  isoWrap.appendChild(isoDiv);
  isoWrap.appendChild(tipEl);

  isoDiv.addEventListener("mouseover", e => {
    const g = e.target.closest("[data-tip]");
    if (g) {
      tipEl.textContent = "";
      g.getAttribute("data-tip").split("|").forEach((line, i) => {
        if (i > 0) tipEl.appendChild(document.createElement("br"));
        tipEl.appendChild(document.createTextNode(line));
      });
      tipEl.style.display = "block";
    }
  });
  isoDiv.addEventListener("mouseout", e => {
    const g = e.target.closest("[data-tip]");
    if (!g || !isoDiv.contains(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest("[data-tip]")))
      tipEl.style.display = "none";
  });

  // ── Drag interaction ────────────────────────────────────────────────────────
  // Document-level listeners (always fire regardless of pointer location).
  // ts._dragging prevents the 5s poll from destroying the DOM mid-drag.
  // No setPointerCapture — document listeners are universally reliable.
  let _didDrag = false;

  isoDiv.addEventListener("pointerdown", e => {
    const g = e.target.closest("[data-rx-id]");
    if (!g) return;
    e.preventDefault();
    e.stopPropagation();
    const mapId = g.getAttribute("data-map-id");
    const rxId  = g.getAttribute("data-rx-id");
    const z     = Number(g.getAttribute("data-z") || 0);
    ts.selectedRx = { mapId, rxId };
    _didDrag = false;
    isoDiv.style.cursor = "grabbing";
    _refreshInfo();

    const draft = ts.draftReceivers[mapId];
    if (!draft) { ctx.toast(t("Cannot drag: map data not loaded. Try Reset."), true); isoDiv.style.cursor = ""; return; }
    // Match by id first, then fallback to source or label (handles legacy receivers)
    let rxObj = draft.find(r => r.id === rxId);
    if (!rxObj) rxObj = draft.find(r => (r.source || "") === rxId || (r.label || "") === rxId);
    if (!rxObj) { ctx.toast(t("Cannot drag: receiver data out of sync. Try Reset."), true); isoDiv.style.cursor = ""; return; }
    const xf = mapXforms[mapId];
    if (!xf) { console.warn("[PadSpan] drag: no xform for map", mapId); isoDiv.style.cursor = ""; return; }
    const [origWx, origWy] = xf.mapPt(rxObj.x, rxObj.y);
    const [origPx, origPy] = iso(origWx, origWy, z);

    ts._dragging = true;

    const onMove = (ev) => {
      ev.preventDefault();
      _didDrag = true;
      const svgNode = isoDiv.querySelector("svg");
      if (!svgNode) return;
      const ctm = svgNode.getScreenCTM();
      if (!ctm) return;
      const inv = ctm.inverse();
      const sx = ev.clientX * inv.a + ev.clientY * inv.c + inv.e;
      const sy = ev.clientX * inv.b + ev.clientY * inv.d + inv.f;
      const [wx, wy] = invIso(sx, sy, z);
      const [nx, ny] = xf.invMapPt(wx, wy);
      // No 0-1 clamp — allow cross-map dragging on the same floor
      rxObj.x = nx;
      rxObj.y = ny;
      ts.dirtyMaps[mapId] = true;
      ts._tuneRev = (ts._tuneRev || 0) + 1;
      const [newWx, newWy] = xf.mapPt(nx, ny);
      const [newPx, newPy] = iso(newWx, newWy, z);
      g.setAttribute("transform", `translate(${newPx - origPx},${newPy - origPy})`);
    };

    const onUp = (ev) => {
      document.removeEventListener("pointermove", onMove, true);
      document.removeEventListener("pointerup", onUp, true);
      document.removeEventListener("pointercancel", onUp, true);
      ts._dragging = false;
      isoDiv.style.cursor = "";
      if (_didDrag) {
        const mapObj = maps_list.find(m => m.id === mapId);
        if (mapObj) rxObj.room = _detectRoom(rxObj.x, rxObj.y, mapObj) || rxObj.room || "";
      }
      _refreshSVG();
      _refreshInfo();
      _refreshDirtyLabel();
    };

    document.addEventListener("pointermove", onMove, true);
    document.addEventListener("pointerup", onUp, true);
    document.addEventListener("pointercancel", onUp, true);
  });

  // Click to select (without drag)
  isoDiv.addEventListener("click", e => {
    // After a drag, skip the click so we don't rebuild SVG again
    if (_didDrag) { _didDrag = false; return; }
    const g = e.target.closest("[data-rx-id]");
    if (g) {
      ts.selectedRx = { mapId: g.getAttribute("data-map-id"), rxId: g.getAttribute("data-rx-id") };
      _refreshSVG();
      _refreshInfo();
    }
  });

  // Helper: commit placement of a pending radio onto a specific map at (nx, ny)
  function _placeRadioOnMap(m, nx, ny) {
    const rd = ts.pendingPlace;
    const newRx = {
      id: "rx_" + Date.now().toString(16),
      label: rd.name || rd.source || "",
      x: nx,
      y: ny,
      room: _detectRoom(nx, ny, m) || rd.area_name || "",
      source: rd.source || "",
    };
    if (!ts.draftReceivers[m.id]) ts.draftReceivers[m.id] = [];
    ts.draftReceivers[m.id].push(newRx);
    ts.dirtyMaps[m.id] = true;
    ts._tuneRev = (ts._tuneRev || 0) + 1;
    ts.selectedRx = { mapId: m.id, rxId: newRx.id };
    ts.pendingPlace = null;
    ts._confirming = false;
    _refreshSVG();
    _refreshInfo();
    _refreshDirtyLabel();
    _refreshRadiosList();
    _refreshPlaceBanner();
  }

  // Double-click to place a pending (unplaced) radio at the clicked location
  isoDiv.addEventListener("dblclick", e => {
    if (!ts.pendingPlace) return;
    const svgNode = isoDiv.querySelector("svg");
    if (!svgNode) return;

    const ctm = svgNode.getScreenCTM();
    if (!ctm) return;
    const inv = ctm.inverse();
    const sx = e.clientX * inv.a + e.clientY * inv.c + inv.e;
    const sy = e.clientX * inv.b + e.clientY * inv.d + inv.f;

    // Collect all candidate maps that contain the click point
    const candidates = [];
    for (let i = sortedIsoLevels.length - 1; i >= 0; i--) {
      const z = sortedIsoLevels[i];
      const [wx, wy] = invIso(sx, sy, z);
      const group = byLevel.get(z) || [];
      for (const m of group) {
        const xf = mapXforms[m.id];
        if (!xf) continue;
        const [nx, ny] = xf.invMapPt(wx, wy);
        if (nx >= 0 && nx <= 1 && ny >= 0 && ny <= 1) {
          candidates.push({ m, nx, ny, z });
        }
      }
    }

    if (candidates.length === 0) return;

    // Single match — place immediately
    if (candidates.length === 1) {
      _placeRadioOnMap(candidates[0].m, candidates[0].nx, candidates[0].ny);
      return;
    }

    // Multiple overlapping maps — show disambiguation popup
    ts._confirming = true;
    const popup = document.createElement("div");
    popup.style.cssText = "position:absolute;z-index:10;background:#0d1f14;border:2px solid #52b788;border-radius:10px;padding:10px 14px;min-width:180px;box-shadow:0 4px 20px rgba(0,0,0,0.5)";
    // Position near the click
    const rect = isoDiv.getBoundingClientRect();
    popup.style.left = Math.min(e.clientX - rect.left + 8, rect.width - 200) + "px";
    popup.style.top = Math.min(e.clientY - rect.top + 8, rect.height - 100) + "px";

    const title = document.createElement("div");
    title.style.cssText = "font-size:12px;font-weight:700;color:#52b788;margin-bottom:8px";
    title.textContent = t("Place on which map?");
    popup.appendChild(title);

    // Group candidates by floor for floor-level shortcuts
    const fl = ctx.state.model?.floors || [];
    const candByFloor = new Map(); // z → [candidate, ...]
    for (const c of candidates) {
      if (!candByFloor.has(c.z)) candByFloor.set(c.z, []);
      candByFloor.get(c.z).push(c);
    }

    // Floor shortcuts at top (only if multiple floors or floor has multiple maps)
    const floorZs = [...candByFloor.keys()].sort((a, b) => a - b);
    if (floorZs.length > 1 || (floorZs.length === 1 && candByFloor.get(floorZs[0]).length > 1)) {
      for (const z of floorZs) {
        const floorObj = fl.find(f => f.level === z);
        const floorName = floorObj ? (floorObj.name || t("Floor {n}", { n: z })) : t("Floor {n}", { n: z });
        const floorCands = candByFloor.get(z);
        const btn = document.createElement("button");
        btn.className = "btn inline";
        btn.style.cssText = "display:block;width:100%;text-align:left;padding:6px 10px;margin-bottom:4px;font-size:12px;color:#fbbf24;border-color:#92400e;cursor:pointer;font-weight:600";
        btn.textContent = `${floorName}`;
        btn.addEventListener("click", () => {
          if (isoWrap.contains(popup)) isoWrap.removeChild(popup);
          // Pick the map on this floor with the most receivers (most activity)
          const best = floorCands.slice().sort((a, b) => {
            const ra = (ts.draftReceivers[a.m.id] || []).length + Object.keys(a.m.room_bounds || {}).length;
            const rb = (ts.draftReceivers[b.m.id] || []).length + Object.keys(b.m.room_bounds || {}).length;
            return rb - ra;
          })[0];
          _placeRadioOnMap(best.m, best.nx, best.ny);
        });
        popup.appendChild(btn);
      }
      // Separator
      const sep = document.createElement("div");
      sep.style.cssText = "border-top:1px solid #2d6a4f;margin:6px 0;opacity:0.5";
      popup.appendChild(sep);
      const subTitle = document.createElement("div");
      subTitle.style.cssText = "font-size:10px;color:#94a3b8;margin-bottom:4px";
      subTitle.textContent = t("Or pick a specific map:");
      popup.appendChild(subTitle);
    }

    for (const c of candidates) {
      const floorObj = fl.find(f => f.level === c.z);
      const floorName = floorObj ? (floorObj.name || `L${c.z}`) : `L${c.z}`;
      const btn = document.createElement("button");
      btn.className = "btn inline";
      btn.style.cssText = "display:block;width:100%;text-align:left;padding:6px 10px;margin-bottom:4px;font-size:12px;color:#a7f3d0;border-color:#2d6a4f;cursor:pointer";
      btn.textContent = `${c.m.name || c.m.id} (${floorName})`;
      btn.addEventListener("click", () => {
        if (isoWrap.contains(popup)) isoWrap.removeChild(popup);
        _placeRadioOnMap(c.m, c.nx, c.ny);
      });
      popup.appendChild(btn);
    }

    const cancelBtn = document.createElement("button");
    cancelBtn.className = "btn inline";
    cancelBtn.style.cssText = "display:block;width:100%;text-align:center;padding:4px 10px;font-size:11px;color:#94a3b8;border-color:#94a3b840;margin-top:4px;cursor:pointer";
    cancelBtn.textContent = t("Cancel");
    cancelBtn.addEventListener("click", () => {
      ts._confirming = false;
      if (isoWrap.contains(popup)) isoWrap.removeChild(popup);
    });
    popup.appendChild(cancelBtn);

    isoWrap.appendChild(popup);
  });

  // ── Helper: rebuild SVG without losing scroll ─────────────────────────────
  function _refreshSVG() {
    if (ts._dragging) return; // Don't rebuild SVG mid-drag
    const scrollTop = isoDiv.scrollTop, scrollLeft = isoDiv.scrollLeft;
    isoDiv.innerHTML = buildTuneSVG(_getFocusZ(ts.focusIdx));
    isoDiv.scrollTop = scrollTop;
    isoDiv.scrollLeft = scrollLeft;
  }

  // ── Controls row ──────────────────────────────────────────────────────────
  const ctrlRow = document.createElement("div");
  ctrlRow.style.cssText = "display:flex;align-items:center;gap:10px;flex-wrap:wrap";

  // Floor focus
  const focusLbl = document.createElement("span");
  focusLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:80px;display:inline-block";
  focusLbl.textContent = _getFocusLbl(ts.focusIdx);
  const focusSlider = document.createElement("input");
  focusSlider.type = "range"; focusSlider.min = "0"; focusSlider.max = String(_isoPos.length - 1);
  focusSlider.style.cssText = "width:130px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  focusSlider.value = String(ts.focusIdx);
  focusSlider.addEventListener("input", () => {
    ts.focusIdx = parseInt(focusSlider.value, 10);
    focusLbl.textContent = _getFocusLbl(ts.focusIdx);
    _refreshSVG();
  });

  const floorLbl = document.createElement("span");
  floorLbl.style.cssText = "font-size:12px;color:#94a3b8";
  floorLbl.textContent = t("Floor:");
  ctrlRow.appendChild(floorLbl);
  ctrlRow.appendChild(focusSlider);
  ctrlRow.appendChild(focusLbl);

  // Spacing slider
  const gapLbl = document.createElement("span");
  gapLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
  gapLbl.textContent = String(ts.fg);
  const gapSlider = document.createElement("input");
  gapSlider.type = "range"; gapSlider.min = "60"; gapSlider.max = "420"; gapSlider.step = "10";
  gapSlider.style.cssText = "width:110px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  gapSlider.value = String(ts.fg);
  gapSlider.addEventListener("input", () => {
    ts.fg = parseInt(gapSlider.value, 10);
    _fg = ts.fg;
    gapLbl.textContent = String(ts.fg);
    _refreshSVG();
  });
  const spacingLbl = document.createElement("span");
  spacingLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:8px";
  spacingLbl.textContent = t("Spacing:");
  ctrlRow.appendChild(spacingLbl);
  ctrlRow.appendChild(gapSlider);
  ctrlRow.appendChild(gapLbl);

  // L/R slider
  const hgLbl = document.createElement("span");
  hgLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
  hgLbl.textContent = String(ts.hg);
  const hgSlider = document.createElement("input");
  hgSlider.type = "range"; hgSlider.min = "-520"; hgSlider.max = "520"; hgSlider.step = "10";
  hgSlider.style.cssText = "width:110px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  hgSlider.value = String(ts.hg);
  hgSlider.addEventListener("input", () => {
    ts.hg = parseInt(hgSlider.value, 10);
    _hg = ts.hg;
    hgLbl.textContent = String(ts.hg);
    _refreshSVG();
  });
  const lrLbl = document.createElement("span");
  lrLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:8px";
  lrLbl.textContent = "L/R:";
  ctrlRow.appendChild(lrLbl);
  ctrlRow.appendChild(hgSlider);
  ctrlRow.appendChild(hgLbl);

  // Save button
  const statusLbl = document.createElement("span");
  statusLbl.style.cssText = "font-size:11px;color:#94a3b8;min-width:90px";
  const saveBtn = document.createElement("button");
  saveBtn.className = "btn inline" + (hasDirty ? " save-pulse" : "");
  saveBtn.style.cssText = "padding:2px 10px;font-size:12px";
  saveBtn.textContent = hasDirty ? t("💾 Save") : t("Save");
  saveBtn.title = t("Save updated receiver positions to all modified maps");
  saveBtn.addEventListener("click", async () => {
    // Only live data from the server may be written (#88): Sample mode's
    // demo radios must never become scanners in the real model.
    const _blocked = tuneWriteBlock(ctx.state);
    if (_blocked) { ctx.toast(_blocked, true); return; }
    // Mutual exclusion across same-session fabric writers (this save,
    // Height saves, removals): acquire BEFORE the first request, release
    // unconditionally. A busy session toasts and changes nothing — there
    // is deliberately no queue.
    if (!tuneTryAcquire(ts)) {
      ctx.toast(t("A save is in progress — try again in a moment"), true);
      return;
    }
    saveBtn.disabled = true;
    statusLbl.textContent = t("Saving...");
    // Draft edits landing while this save is in flight bump ts._tuneRev;
    // the save below never clears what it did not itself write.
    const _revAtStart = ts._tuneRev || 0;
    try {
      // Edit intent is difference-from-baseline per source. Convertible
      // pins missing from the fabric join even from clean maps — a
      // placed-but-never-saved pin must not read "No changes". Untouched
      // rows never post, however stale.
      const _model = ctx.state.model || {};
      const _fabBase = JSON.parse(JSON.stringify(
        _model.scanner_positions_m || {}));
      const _tfs = _model.map_transforms || {};
      for (const { mapId } of tuneMissingFabricPins(maps_list,
          ts.draftReceivers, _fabBase, _tfs)) {
        ts.dirtyMaps[mapId] = true;
      }
      const dirtyIds = Object.keys(ts.dirtyMaps).filter(id => ts.dirtyMaps[id]);
      if (!dirtyIds.length) {
        statusLbl.textContent = t("No changes");
        setTimeout(() => { statusLbl.textContent = ""; }, 2000);
        return;
      }
      let _ok = 0;
      const _failedMaps = {};
      const _failedSources = {};
      // Transaction candidates: map/source/exact snapshot fractions,
      // with metadata (label/room) kept OUT of the WS payload.
      const _cands = [];
      for (const mapId of dirtyIds) {
        const origMap = maps_list.find(m => m.id === mapId);
        if (!origMap) { _failedMaps[mapId] = true; continue; }
        const _base = ((ts.editBaseline || {})[mapId]) || {};
        const _plan = tuneDiffMapDraft(
          origMap, ts.draftReceivers[mapId] || [], _fabBase, _tfs,
          _base, true);
        if (!_plan || _plan.refused) { _failedMaps[mapId] = true; continue; }
        for (const _badSrc of (_plan.invalid || [])) {
          _failedMaps[mapId] = true;
          (_failedSources[mapId] = _failedSources[mapId] || {})[_badSrc] = true;
        }
        const _rows = ts.draftReceivers[mapId] || [];
        for (const w of _plan.writes) {
          const _row = _rows.find(r => (r && r.source) === w.source);
          _cands.push({ mapId, source: w.source,
            x: _row ? _row.x : null, y: _row ? _row.y : null,
            label: _row ? (_row.label || "") : "",
            room: _row ? (_row.room || "") : "",
            payload: { type: "padspan_ha/fabric_scanner_position_set",
              source: w.source, x_m: w.x_m, y_m: w.y_m,
              floor_id: w.floor_id,
              ...(w.z_m !== undefined ? { z_m: w.z_m } : {}) } });
        }
      }
      // Conflicts across ALL candidates (missing pins included) refuse
      // every owner; then group the survivors by source — one payload per
      // source no matter how many maps carry it. A failed request keeps
      // ALL of its owners pending; _ok counts unique requests.
      const _payloads = _cands.map(c => c.payload);
      for (const _bad of tuneConflictingSources(_payloads)) {
        for (const c of _cands) {
          if (c.source === _bad) {
            _failedMaps[c.mapId] = true;
            (_failedSources[c.mapId] = _failedSources[c.mapId] || {})[_bad] = true;
          }
        }
      }
      const _txns = [];
      for (const c of _cands) {
        // Planning-failed maps (refused/invalid/missing) and conflicted
        // sources never reach the wire; every one of their owners stays
        // pending via the dirty flags below.
        if (_failedMaps[c.mapId]) continue;
        if ((_failedSources[c.mapId] || {})[c.source]) continue;
        const _hit = _txns.find(t => t.source === c.source);
        if (_hit) { _hit.owners.push({ mapId: c.mapId, x: c.x, y: c.y }); continue; }
        _txns.push({ source: c.source, payload: c.payload,
          owners: [{ mapId: c.mapId, x: c.x, y: c.y }] });
      }
      for (const t of _txns) {
        if (_revAtStart !== (ts._tuneRev || 0)) break;
        try {
          const _res = await ctx.actions.callWS(t.payload);
          // A transport-level resolve carrying ok:false is still a
          // failure — never clear dirty on it.
          if (_res && _res.ok === false) {
            for (const o of t.owners) {
              _failedMaps[o.mapId] = true;
              (_failedSources[o.mapId] = _failedSources[o.mapId] || {})[t.source] = true;
            }
            continue;
          }
          _ok++;
          // The baseline advances ONLY to the SUBMITTED snapshot — never
          // to the mutable current draft, which may already hold newer
          // edits. The ack is published locally so a swallowed refresh
          // failure cannot revert it; rejected/conflicting/unsubmitted
          // rows never advance.
          ts.editBaseline = ts.editBaseline || {};
          try {
            const _lm = ctx.state.model || (ctx.state.model = {});
            const _lspm = _lm.scanner_positions_m ||
              (_lm.scanner_positions_m = {});
            _lspm[t.source] = { x_m: t.payload.x_m, y_m: t.payload.y_m,
              z_m: (t.payload.z_m !== undefined ? t.payload.z_m :
                (((_lspm[t.source] || {}).z_m !== undefined) ?
                  _lspm[t.source].z_m : 2.4)),
              floor_id: t.payload.floor_id };
          } catch (_e) { /* publication is best-effort */ }
          for (const o of t.owners) {
            ts.editBaseline[o.mapId] = ts.editBaseline[o.mapId] || {};
            ts.editBaseline[o.mapId][t.source] = { x: o.x, y: o.y };
          }
        } catch (e) {
          for (const o of t.owners) {
            _failedMaps[o.mapId] = true;
            (_failedSources[o.mapId] = _failedSources[o.mapId] || {})[t.source] = true;
          }
        }
      }
      const _failCount = Object.keys(_failedMaps).filter(id => _failedMaps[id]).length;
      if (_revAtStart !== (ts._tuneRev || 0)) {
        // Concurrent edit landed mid-save: report, keep every dirty flag
        // the save did not itself clear, and let the newer state win —
        // a retry sends the newer edit (its baseline still differs).
        statusLbl.textContent = t("Saved {ok} — map changed during save, review", { ok: _ok });
        ctx.toast(t("Saved {ok}; edits changed during save — review before re-saving", { ok: _ok }), true);
        saveBtn.disabled = false;
      } else if (_failCount) {
        ts.dirtyMaps = _failedMaps;
        statusLbl.textContent = tn(_failCount, "Saved {ok}, failed 1 map", "Saved {ok}, failed {n} maps", { ok: _ok });
        ctx.toast(tn(_failCount, "Saved {ok} receiver(s), 1 map failed — kept unsaved", "Saved {ok} receiver(s), {n} maps failed — kept unsaved", { ok: _ok }), true);
        saveBtn.disabled = false;
      } else {
        ts.dirtyMaps = {};
        ts.selectedRx = null;
        ctx.toast(t("Receiver positions saved"));
      }
      // mapsRefresh alone does not refresh the model the height input reads
      // (scanner_positions_m) — refresh both so new entries expose Save Z.
      await ctx.actions.mapsRefresh();
      if (ctx.actions.modelRefresh) await ctx.actions.modelRefresh();
      // Reconcile CLEAN drafts from authoritative fabric (inverse
      // transform): saved moves stop reverting on Reset/fresh session and
      // Tune-added pins stop vanishing. Failed/dirty maps are untouched,
      // and reconciled rows advance their baselines so the reconcile
      // itself never reads as a new edit.
      try {
        const _fabNow = (ctx.state.model && ctx.state.model.scanner_positions_m) || {};
        const _tfsNow = (ctx.state.model && ctx.state.model.map_transforms) || {};
        if (_revAtStart === (ts._tuneRev || 0)) {
          for (const m of maps_list) {
            if ((ts.dirtyMaps || {})[m.id]) continue;
            const _next = tuneReconcileDraft(
              m, ts.draftReceivers[m.id] || [], _fabNow, _tfsNow, false);
            if (_next) {
              ts.draftReceivers[m.id] = _next;
              ts.editBaseline[m.id] = tuneSnapBaseline(_next);
            }
          }
        }
      } catch (e) { /* reconcile is best-effort; the save already landed */ }
    } catch (e) {
      ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true);
      statusLbl.textContent = t("Error saving");
      saveBtn.disabled = false;
    } finally {
      tuneRelease(ts);
      saveBtn.disabled = false;
    }
  });

  // Reset button
  const resetBtn = document.createElement("button");
  resetBtn.className = "btn inline";
  resetBtn.style.cssText = "padding:2px 10px;font-size:12px";
  resetBtn.textContent = t("Reset");
  resetBtn.title = t("Discard unsaved changes and reload receiver positions");
  resetBtn.addEventListener("click", () => {
    // Guard first: a Reset landing mid-save must not tear down the
    // drafts the in-flight save is reading. Busy returns unchanged.
    if (!tuneTryAcquire(ts)) {
      ctx.toast(t("A save is in progress — try again in a moment"), true);
      return;
    }
    try {
      ts._tuneRev = (ts._tuneRev || 0) + 1;
      // Clear dirty flags, drafts AND baselines BEFORE re-syncing, so the
      // shared routine takes its fresh path against the current
      // acknowledged model (which carries every ack the save published,
      // even when a refresh was swallowed). No new stamp mechanism: empty
      // drafts already select the fresh path.
      ts.dirtyMaps = {};
      ts.draftReceivers = {};
      ts.editBaseline = {};
      tuneSyncTuneDrafts(ts, maps_list,
        (ctx.state.model || {}).scanner_positions_m || {},
        (ctx.state.model || {}).map_transforms || {});
      ts.selectedRx = null;
      ts.pendingPlace = null;
    } finally {
      tuneRelease(ts);
    }
    ts.fg = ctx.state.settings?.overview_iso_floor_gap ?? 150;
    ts.hg = ctx.state.settings?.overview_iso_horiz_gap ?? 0;
    ts.focusIdx = 0;
    _fg = ts.fg; _hg = ts.hg;
    gapSlider.value = String(ts.fg); gapLbl.textContent = String(ts.fg);
    hgSlider.value = String(ts.hg); hgLbl.textContent = String(ts.hg);
    focusSlider.value = "0"; focusLbl.textContent = t("All floors");
    statusLbl.textContent = t("Reset ✓");
    setTimeout(() => { statusLbl.textContent = ""; }, 2000);
    _refreshSVG();
    _refreshInfo();
    _refreshDirtyLabel();
    _refreshRadiosList();
    _refreshPlaceBanner();
  });

  ctrlRow.appendChild(saveBtn);
  ctrlRow.appendChild(resetBtn);
  ctrlRow.appendChild(statusLbl);

  // Dirty indicator
  const dirtyLbl = document.createElement("span");
  dirtyLbl.style.cssText = "font-size:11px;color:#f59e0b;font-weight:600;margin-left:auto";
  function _refreshDirtyLabel() {
    const n = Object.keys(ts.dirtyMaps).filter(id => ts.dirtyMaps[id]).length;
    dirtyLbl.textContent = n ? tn(n, "1 map unsaved", "{n} maps unsaved") : "";
    if (n) { saveBtn.classList.add("save-pulse"); saveBtn.textContent = t("💾 Save"); }
    else { saveBtn.classList.remove("save-pulse"); saveBtn.textContent = t("Save"); }
  }
  _refreshDirtyLabel();
  ctrlRow.appendChild(dirtyLbl);

  // ── Selected receiver info panel ──────────────────────────────────────────
  const infoCard = document.createElement("div");
  infoCard.style.cssText = "background:#0d1f14;border:1px solid #1b3526;border-radius:8px;padding:10px 14px;font-size:12px;color:#a7f3d0;min-height:24px";
  function _refreshInfo() {
    if (!ts.selectedRx) {
      infoCard.textContent = t("Click a receiver marker to select it, then drag to reposition.");
      return;
    }
    const draft = ts.draftReceivers[ts.selectedRx.mapId] || [];
    const rx = draft.find(r => r.id === ts.selectedRx.rxId);
    if (!rx) { infoCard.textContent = t("Receiver not found."); return; }
    const mapObj = maps_list.find(m => m.id === ts.selectedRx.mapId);
    infoCard.innerHTML = "";
    // Show floor + metres from fabric when available
    const _floorName = (() => {
      const fid = mapObj?.floor_id || "main";
      const fObj = (ctx.state.model?.floors || []).find(f => f.id === fid);
      return fObj ? fObj.name : fid;
    })();
    const _fabPos = (ctx.state.model?.scanner_positions_m || {})[rx.source];
    const _posStr = _fabPos ? `${_fabPos.x_m?.toFixed(1)}m, ${_fabPos.y_m?.toFixed(1)}m` : `${(rx.x * 100).toFixed(1)}%, ${(rx.y * 100).toFixed(1)}%`;
    const lines = [
      `<b style="color:#52b788">${_esc(_rxShown(ctx, rx.source, rx.label || rx.id))}</b>`,
      _esc(t("Floor: {floor}", { floor: _floorName })),
      _esc(t("Room: {room}", { room: rx.room || "\u2014" })),
      _esc(t("Position: {pos}", { pos: _posStr })),
    ];
    const infoLine = document.createElement("div");
    infoLine.innerHTML = lines.join(" &nbsp;·&nbsp; ");
    infoCard.appendChild(infoLine);
    // Height (z) input — only once the scanner exists in the fabric
    if (_fabPos) {
      const zRow = document.createElement("div");
      zRow.style.cssText = "display:flex;gap:6px;align-items:center;margin-top:6px";
      const zLbl = document.createElement("span");
      zLbl.style.cssText = "font-size:11px;color:#94a3b8";
      zLbl.textContent = t("Height above floor (m):");
      const zInp = document.createElement("input");
      zInp.type = "number"; zInp.min = "0"; zInp.max = "100"; zInp.step = "0.1";
      zInp.value = String(_fabPos.z_m != null ? _fabPos.z_m : 2.4);
      zInp.style.cssText = "width:64px;background:#0a150e;border:1px solid #1b3526;color:#e2e8f0;padding:2px 6px;border-radius:4px;font-size:12px";
      const zBtn = document.createElement("button");
      zBtn.className = "btn inline";
      zBtn.style.cssText = "font-size:10px;padding:2px 10px";
      zBtn.textContent = t("Save height");
      zBtn.title = t("Mounting height above this receiver's own floor. Used for 3D distance; survives map syncs.");
      zBtn.addEventListener("click", async () => {
        const v = parseFloat(zInp.value);
        if (!Number.isFinite(v) || v < 0 || v > 100) {
          ctx.toast(t("Height must be 0–100 m"), true);
          return;
        }
        // The lock is owned by this ENTIRE callback: acquired before the
        // request, held through the acknowledged local update AND the
        // awaited refresh, released unconditionally. A concurrent
        // position save or removal is refused while held, and vice versa.
        if (!tuneTryAcquire(ts)) {
          ctx.toast(t("A save is in progress — try again in a moment"), true);
          return;
        }
        try {
          const _hres = await ctx.actions.callWS({
            type: "padspan_ha/fabric_scanner_z_set",
            source: rx.source, z_m: v,
          });
          if (_hres && _hres.ok === false) {
            ctx.toast(t("Save failed: height not stored"), true);
            return;
          }
          // Publish the ACKNOWLEDGED height locally before refreshing:
          // modelRefresh swallows fetch errors, so a failed refresh must
          // not lose the ack. Backend rounds to 2dp within 0–100.
          try {
            const _mdl = ctx.state.model || (ctx.state.model = {});
            const _spm = _mdl.scanner_positions_m ||
              (_mdl.scanner_positions_m = {});
            const _hprev = _spm[rx.source];
            _spm[rx.source] = {
              ...(_hprev && typeof _hprev === "object" ? _hprev : {}),
              z_m: Math.round(Math.max(0, Math.min(100, v)) * 100) / 100,
            };
          } catch (_e) { /* publication is best-effort */ }
          ctx.toast(t("{name}: height set to {m} m", { name: ((ctx.state.live?.snapshot?.ble?.radios || []).find(x => x.source === rx.source)?.display_name) || rx.label || rx.source, m: v }));
          ts._tuneRev = (ts._tuneRev || 0) + 1;
          if (ctx.actions.modelRefresh) await ctx.actions.modelRefresh();
        } catch (e) {
          ctx.toast(t("Save failed: height not stored"), true);
        } finally {
          tuneRelease(ts);
        }
      });
      zRow.appendChild(zLbl); zRow.appendChild(zInp); zRow.appendChild(zBtn);
      infoCard.appendChild(zRow);
    }
    // "Remove from this map" button — removes from current map only
    const _selMapId = ts.selectedRx.mapId;
    const _selRxId = ts.selectedRx.rxId;
    const removeBtn = document.createElement("button");
    removeBtn.className = "btn inline";
    removeBtn.style.cssText = "font-size:10px;padding:2px 10px;color:#f87171;border-color:#f8717140;margin-top:6px";
    removeBtn.textContent = t("Remove from floor");
    removeBtn.title = t("Remove this receiver from {floor}", { floor: _floorName });
    removeBtn.addEventListener("click", async () => {
      // The lock is acquired BEFORE any mutation: a busy session returns
      // with everything unchanged. The request is pessimistic — the draft
      // row is removed only after the backend acknowledges.
      if (!tuneTryAcquire(ts)) {
        ctx.toast(t("A save is in progress — try again in a moment"), true);
        return;
      }
      try {
        const d = ts.draftReceivers[_selMapId] || [];
        const _removed = d.find(r => r.id === _selRxId);
        const _rmSrc = (_removed && (_removed.source || _removed.id)) || "";
        if (!_rmSrc) return;
        const origMap = maps_list.find(m => m.id === _selMapId);
        if (!origMap) {
          ctx.toast(t("Remove failed: map not found"), true);
          return;
        }
        // Drop it from the backend FIRST. NOTE (pre-existing backend
        // limitation, out of scope here): fabric_scanner_remove deletes
        // the model's scanner metadata only — the fabric spatial entry
        // persists server-side. This callback therefore claims no more
        // than the metadata removal plus the local draft cleanup below.
        let _rres = null;
        try {
          _rres = await ctx.actions.callWS({
            type: "padspan_ha/fabric_scanner_remove", source: _rmSrc });
        } catch (e) {
          _rres = { ok: false };
        }
        if (_rres && _rres.ok === false) {
          ctx.toast(t("Remove failed: receiver not removed"), true);
          return;
        }
        // After ack: targeted cleanup ONLY. Unrelated edits — including
        // other rows on this SAME map — keep their coords, baselines and
        // dirty flags exactly as they were.
        ts.draftReceivers[_selMapId] = d.filter(r => r.id !== _selRxId);
        if (ts.editBaseline && ts.editBaseline[_selMapId]) {
          delete ts.editBaseline[_selMapId][_rmSrc];
        }
        ts._tuneRev = (ts._tuneRev || 0) + 1;
        ts.selectedRx = null;
        // Publish the removal locally, then refresh: a swallowed refresh
        // failure must not resurrect the row in the local model.
        try {
          const _mdl = ctx.state.model || (ctx.state.model = {});
          if (_mdl.scanners && typeof _mdl.scanners === "object") {
            delete _mdl.scanners[_rmSrc];
          }
        } catch (_e) { /* publication is best-effort */ }
        ctx.toast(t("Receiver removed"));
        await ctx.actions.mapsRefresh();
        if (ctx.actions.modelRefresh) await ctx.actions.modelRefresh();
      } catch (e) {
        ctx.toast(t("Remove failed: {why}", { why: ctx.helpers.errorText(e) }), true);
      } finally {
        tuneRelease(ts);
      }
    });
    infoCard.appendChild(removeBtn);
  }
  _refreshInfo();

  // ── Placement banner — shows when an unplaced radio is awaiting dblclick ─
  const placeBanner = document.createElement("div");
  placeBanner.style.cssText = "display:none;background:#1a2e0e;border:2px solid #52b788;border-radius:8px;padding:8px 14px;font-size:12px;color:#a7f3d0;text-align:center";
  function _refreshPlaceBanner() {
    if (ts.pendingPlace) {
      const nm = ts.pendingPlace.shown || ts.pendingPlace.name || ts.pendingPlace.source || t("radio");
      placeBanner.innerHTML = `<b style="color:#52b788">${_esc(t("Double-click"))}</b> ${_esc(t("on the tilted map to place {name}")).replace("{name}", `<b style="color:#fbbf24">${_esc(nm)}</b>`)} &nbsp; <span role="button" tabindex="0" style="color:#94a3b8;cursor:pointer;text-decoration:underline" id="_cancelPlace">${_esc(t("Cancel"))}</span>`;
      placeBanner.style.display = "block";
      const cancelEl = placeBanner.querySelector("#_cancelPlace");
      if (cancelEl) cancelEl.addEventListener("keydown", ctx.helpers.asButton.onkeydown);
      if (cancelEl) cancelEl.addEventListener("click", () => {
        ts.pendingPlace = null;
        _refreshPlaceBanner();
        _refreshRadiosList();
      });
    } else {
      placeBanner.style.display = "none";
    }
  }
  _refreshPlaceBanner();

  // ── Live radios list (placed + unplaced) ────────────────────────────────
  const radiosCard = document.createElement("div");
  radiosCard.className = "card";
  function _refreshRadiosList() {
    radiosCard.innerHTML = "";

    // Header
    const hdr = document.createElement("div");
    hdr.style.cssText = "font-weight:700;font-size:13px;margin-bottom:8px;color:#52b788";
    hdr.textContent = t("Live Radios ({n})", { n: _liveRadios.length });
    radiosCard.appendChild(hdr);

    if (!_liveRadios.length) {
      const msg = document.createElement("div");
      msg.style.cssText = "font-size:12px;color:#94a3b8";
      msg.textContent = _noLiveDataText(ctx,
        t("No live receivers detected. Switch to Live mode and ensure Bluetooth receivers are active."),
        t("Home Assistant isn't reporting any Bluetooth receivers yet. Make sure your Bluetooth proxies are online — they can take a minute to reconnect after a restart."));
      radiosCard.appendChild(msg);
      return;
    }

    const hint = document.createElement("div");
    hint.style.cssText = "font-size:11px;color:#94a3b8;margin-bottom:8px";
    hint.textContent = t("Click an unplaced radio, then double-click on the tilted map to place it. Click a placed radio on the map to select it.");
    radiosCard.appendChild(hint);

    // Build lookup: which map(s) each radio is placed on
    // Use source as the primary key; fall back to label only for legacy receivers
    const radioPlacement = {}; // source|label → [{mapId, mapName, rxId}]
    for (const [mapId, recs] of Object.entries(ts.draftReceivers)) {
      const mapObj = maps_list.find(m => m.id === mapId);
      const mapName = mapObj?.name || mapId;
      for (const r of recs) {
        const key = r.source || r.label || "";
        if (!key) continue;
        if (!radioPlacement[key]) radioPlacement[key] = [];
        if (!radioPlacement[key].some(p => p.mapId === mapId && p.rxId === r.id)) {
          radioPlacement[key].push({ mapId, mapName, rxId: r.id });
        }
      }
    }

    for (const rd of _liveRadios) {
      const src = rd.source || "";
      const nm = rd.name || "";
      const placements = radioPlacement[src] || radioPlacement[nm] || [];
      const isPlaced = placements.length > 0;

      const row = document.createElement("div");
      row.style.cssText = "display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:6px;cursor:pointer;transition:background 0.15s";
      row.addEventListener("mouseenter", () => { row.style.background = "#0d2818"; });
      row.addEventListener("mouseleave", () => { row.style.background = ""; });

      // Status icon
      const icon = document.createElement("div");
      if (isPlaced) {
        icon.style.cssText = "width:14px;height:14px;border-radius:50%;background:#52b788;flex-shrink:0;display:flex;align-items:center;justify-content:center";
        const check = document.createElement("span");
        check.style.cssText = "font-size:10px;color:#071008;font-weight:700";
        check.textContent = "\u2713";
        icon.appendChild(check);
      } else {
        icon.style.cssText = "width:14px;height:14px;border-radius:50%;border:2px solid #94a3b8;background:transparent;flex-shrink:0";
      }
      row.appendChild(icon);

      // Name + area
      const lbl = document.createElement("span");
      lbl.style.cssText = `flex:1;font-size:12px;color:${isPlaced ? "#d1d5db" : "#e2e8f0;font-weight:600"}`;
      const area = rd.area_name ? ` (${rd.area_name})` : "";
      lbl.textContent = `${rd.display_name || nm || src || t("Unknown")}${area}`;
      row.appendChild(lbl);

      if (isPlaced) {
        // Show which map it's on
        const mapTag = document.createElement("span");
        mapTag.style.cssText = "font-size:10px;color:#52b788;background:#52b78818;padding:1px 6px;border-radius:4px;white-space:nowrap";
        mapTag.textContent = placements.map(p => p.mapName).join(", ");
        row.appendChild(mapTag);
        // Click to select in 3D view
        row.addEventListener("click", () => {
          const p = placements[0];
          ts.selectedRx = { mapId: p.mapId, rxId: p.rxId };
          _refreshSVG();
          _refreshInfo();
        });
      } else {
        // Highlight if this radio is the pending placement target
        const isPending = ts.pendingPlace && (ts.pendingPlace.source === src || ts.pendingPlace.name === nm);
        if (isPending) {
          row.style.background = "#1a2e0e";
          row.style.border = "1px solid #52b788";
        }

        const placeTag = document.createElement("span");
        placeTag.style.cssText = `font-size:10px;padding:1px 6px;border-radius:4px;white-space:nowrap;${isPending ? "color:#fbbf24;background:#fbbf2418;font-weight:600" : "color:#94a3b8;background:#94a3b818"}`;
        placeTag.textContent = isPending ? t("Double-click map…") : t("Not placed");
        row.appendChild(placeTag);

        // Click row to enter pending-placement mode (select this radio, then dblclick map)
        row.addEventListener("click", () => {
          // A demo radio can be looked at, never placed (#88).
          const _blocked = tuneWriteBlock(ctx.state);
          if (_blocked) { ctx.toast(_blocked, true); return; }
          ts.pendingPlace = { source: src, name: nm, shown: rd.display_name || "", area_name: rd.area_name || "" };
          _refreshRadiosList();
          _refreshPlaceBanner();
        });
      }

      // ── Action buttons wrap ──
      const actWrap = document.createElement("span");
      actWrap.style.cssText = "display:inline-flex;gap:4px;align-items:center;margin-left:4px;flex-shrink:0";

      // Delete button — removes placement + all data, radio re-appears as unplaced
      const makeDeleteBtn = () => {
        const db = document.createElement("button");
        db.className = "btn inline";
        db.style.cssText = "font-size:10px;padding:2px 8px;color:#f87171;border-color:#f8717140";
        db.textContent = t("Delete");
        db.title = t("Remove this radio from all maps and clear all its stored data");
        db.addEventListener("click", (ev) => {
          ev.stopPropagation();
          // Block 5s poll from destroying the confirmation dialog
          ts._confirming = true;
          actWrap.innerHTML = "";
          const prompt = document.createElement("span");
          prompt.style.cssText = "font-size:10px;color:#fca5a5";
          prompt.textContent = t("Delete all data? ");
          const yesBtn = document.createElement("button");
          yesBtn.className = "btn inline";
          yesBtn.style.cssText = "font-size:10px;padding:2px 8px;background:#7f1d1d;border-color:#dc2626;color:#fca5a5";
          yesBtn.textContent = t("Yes");
          const noBtn = document.createElement("button");
          noBtn.className = "btn inline";
          noBtn.style.cssText = "font-size:10px;padding:2px 8px;color:#94a3b8;border-color:#94a3b840";
          noBtn.textContent = t("No");
          yesBtn.addEventListener("click", async (ev2) => {
            ev2.stopPropagation();
            ts._confirming = false;
            actWrap.innerHTML = "";
            const spin = document.createElement("span");
            spin.style.cssText = "font-size:10px;color:#94a3b8";
            spin.textContent = t("Deleting…");
            actWrap.appendChild(spin);
            try {
              // 1. Remove from local drafts (match by source — the stable key)
              let removedMaps = [];
              for (const [mapId, recs] of Object.entries(ts.draftReceivers)) {
                const before = recs.length;
                ts.draftReceivers[mapId] = recs.filter(r =>
                  !src || (r.source || "") !== src
                );
                if (ts.draftReceivers[mapId].length < before) {
                  ts.dirtyMaps[mapId] = true;
                  removedMaps.push(mapId);
                }
              }
              // 2. Nothing to save here: radio_reset (step 4) removes this
              //    receiver's pins from every map on the server.
              // 3. Update state BEFORE any re-render so rebuilt UI is correct
              ts.dirtyMaps = {};
              ts._mapsStamp = null;
              ts.selectedRx = null;
              ts.pendingPlace = null;
              // 4. Call radioResetQuiet — WS only, no re-render
              const res = await ctx.actions.radioResetQuiet(src);
              ts._tuneRev = (ts._tuneRev || 0) + 1;
              const sm = res?.summary || {};
              const parts = [];
              if (removedMaps.length) parts.push(t("{n} map(s)", { n: removedMaps.length }));
              if (sm.calibration?.readings_removed) parts.push(t("{n} cal reading(s)", { n: sm.calibration.readings_removed }));
              if (sm.adaptive?.room_pairs_removed) parts.push(t("{n} fingerprint(s)", { n: sm.adaptive.room_pairs_removed }));
              ctx.toast(parts.length ? t("Radio deleted — removed {what}", { what: parts.join(", ") }) : t("Radio deleted"));
              // 5. Refresh maps data + re-render once (rebuilds entire Tune tab cleanly)
              await ctx.actions.mapsRefresh();
            } catch (e) {
              ts._confirming = false;
              ctx.toast(t("Delete failed: {why}", { why: ctx.helpers.errorText(e) }), true);
              _refreshRadiosList();
            }
          });
          noBtn.addEventListener("click", (ev2) => {
            ev2.stopPropagation();
            ts._confirming = false;
            _refreshRadiosList();
          });
          actWrap.appendChild(prompt);
          actWrap.appendChild(yesBtn);
          actWrap.appendChild(noBtn);
        });
        return db;
      };
      // Delete resets this source in the real model — nothing to offer for
      // a demo radio (#88).
      if (!tuneWriteBlock(ctx.state)) actWrap.appendChild(makeDeleteBtn());
      row.appendChild(actWrap);

      radiosCard.appendChild(row);
    }
  }
  _refreshRadiosList();

  // ── Assemble ──────────────────────────────────────────────────────────────
  wrap.appendChild(ctrlRow);
  wrap.appendChild(isoWrap);
  wrap.appendChild(placeBanner);
  wrap.appendChild(infoCard);
  wrap.appendChild(radiosCard);

  return wrap;
}

// i18n part: beacon   (Beacon Tune's words: i18n/<lang>/beacon.json, scripts/i18n_coverage.py)

/** Beacon Tune's Auto-Cal switch, from the settings the server sent: {on, label, note, press}. `on` and the label are
 *  the server's _auto_points (settings_store.auto_points_state, the rule the poll obeys): "on" reads ON; "off" reads
 *  OFF; "waiting" (the switch on but the house's choice not made, so PadSpan takes none) reads OFF with a line that
 *  says so, and one press turns it on as a choice. A press sends the opposite of what the switch reads, so a house
 *  whose choice is made presses exactly as before. An answer from before _auto_points is read by the switch alone. */
export function autoCalSwitch(settings) {
  const s = settings || {};
  const state = typeof s._auto_points === "string" ? s._auto_points : (s.beacon_auto_calibrate === true ? "on" : "off");
  const on = state === "on";
  return { on, label: on ? t("ON") : t("OFF"), press: { beacon_auto_calibrate: !on },
    note: state === "waiting" ? t("Waiting for your choice: PadSpan takes no points by itself until you turn Auto-Cal on.") : "" };
}

function _showPosHelp(ctx) {
  const body = document.createElement("div");
  body.style.cssText = "font-size:13px;line-height:1.7;color:#d1d5db;max-width:520px";
  const E = (k) => String(k).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  body.innerHTML = `
    <p style="margin:0 0 12px"><b style="color:#5eead4">${E(t("Position Percentages (x%, y%)"))}</b></p>
    <p style="margin:0 0 10px">${E(t("The two percentages represent this beacon's location on the floor plan image as a fraction of the image's width and height:"))}</p>
    <ul style="margin:0 0 12px;padding-left:20px">
      <li><b style="color:#a7f3d0">x %</b> &mdash; ${E(t("how far across the image from the left edge. 0% is the left edge, 100% is the right edge."))}</li>
      <li><b style="color:#a7f3d0">y %</b> &mdash; ${E(t("how far down the image from the top edge. 0% is the top edge, 100% is the bottom edge."))}</li>
    </ul>
    <p style="margin:0 0 10px">${E(t("For example, x 50.0%, y 25.0% means the beacon is centered horizontally and one-quarter of the way down from the top of the map image."))}</p>
    <p style="margin:0 0 12px;border-top:1px solid #1b3526;padding-top:10px">
      <b style="color:#f59e0b">${E(t("Why this matters:"))}</b>
    </p>
    <ul style="margin:0 0 12px;padding-left:20px">
      <li><b>${E(t("Calibration reference"))}</b> &mdash; ${E(t("PadSpan records which Bluetooth scanners can see this beacon at this position, and how strong the signal is. Over time, this builds a radio fingerprint database that maps signal strengths to physical locations."))}</li>
      <li><b>${E(t("Matching to calibration points"))}</b> &mdash; ${E(t("When PadSpan sees a device with similar signal readings to a known calibration point, it estimates the device's position using k-Nearest Neighbors (k-NN). More pinned beacons at accurate positions = better positioning accuracy."))}</li>
      <li><b>${E(t("Sub-room tracking"))}</b> &mdash; ${E(t("Unlike room-level presence which only knows \"Kitchen\" or \"Living Room\", these positions enable within-room tracking on the map — showing exactly where in the room a device is, not just which room."))}</li>
    </ul>
    <p style="margin:0 0 12px;border-top:1px solid #1b3526;padding-top:10px">
      <b style="color:#60a5fa">${E(t("How to set accurate positions:"))}</b>
    </p>
    <ol style="margin:0 0 12px;padding-left:20px">
      <li>${E(t("Drag the beacon diamond on the tilted map to where the physical device actually is in your home."))}</li>
      <li>${E(t("Use room boundaries as visual guides — the detected room updates in real time as you drag."))}</li>
      <li>${E(t("Multiple beacons spread across different rooms and positions give PadSpan more reference points, dramatically improving positioning accuracy."))}</li>
      <li>${E(t("After placing, PadSpan automatically collects calibration data every 10 minutes by recording RSSI readings at the pinned position."))}</li>
    </ol>
    <p style="margin:0 0 12px;border-top:1px solid #1b3526;padding-top:10px">
      <b style="color:#a78bfa">${E(t("RSSI (Received Signal Strength Indicator)"))}</b>
    </p>
    <p style="margin:0 0 10px">${E(t("RSSI is measured in dBm (decibel-milliwatts) and is always a negative number. It tells you how strong the Bluetooth signal is when it reaches a scanner."))}</p>
    <ul style="margin:0 0 10px;padding-left:20px">
      <li><b style="color:#52b788">&minus;50 dBm</b> &mdash; ${E(t("strong signal, device is close to the scanner. This is good."))}</li>
      <li><b style="color:#f59e0b">&minus;75 dBm</b> &mdash; ${E(t("moderate signal, typical for a device one or two rooms away."))}</li>
      <li><b style="color:#f87171">&minus;95 dBm</b> &mdash; ${E(t("weak signal, device is far away or obstructed by walls/floors."))}</li>
    </ul>
    <p style="margin:0 0 10px"><b>${E(t("Lower numbers (closer to zero) = stronger signal = better."))}</b>
      ${E(t("Think of it as a score where −40 is excellent and −100 is barely detectable."))}</p>
    <p style="margin:0 0 10px">${E(t("PadSpan uses RSSI from multiple scanners simultaneously to triangulate a device's position. The pattern of strong vs. weak signals across your scanners creates a unique radio fingerprint for each location in your home. This is why calibration data from accurately placed beacons is so valuable — it teaches the system what those fingerprints look like at known positions."))}</p>
    <p style="margin:0;color:#94a3b8;font-size:11px">${E(t("Tip: Place at least 2–3 beacons per room for best results. Beacons near walls or corners are especially useful for triangulation."))}</p>
  `;
  if (ctx?.actions?.openModal) {
    ctx.actions.openModal(t("Position Percentages"), body, t("Beacon Tune · Place Beacons"));
  }
}

// Settings → Positioning Choices → "A room drawn inside another wins" (positioning_innermost_room), read at each render:
// where outlines overlap, a point's room is the smallest one holding it, as the server names a device's room
// (model_store.room_from_geometry); off, the first one stored.
let _innermostRooms = false;

function _detectRoom(x, y, mapData) {
  const bounds = mapData?.room_bounds || {};
  let best = "", bestA = Infinity;
  for (const [room, b] of Object.entries(bounds)) {
    let inside = false, a = 0;
    if (b.type === "poly" && _pointInPoly(x, y, b.points)) {
      inside = true;
      a = Math.abs(b.points.reduce((s, p, i) => { const q = b.points[(i + 1) % b.points.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0)) / 2;
    } else if (b.type === "circle") {
      const dx = x - b.cx, dy = y - b.cy;
      inside = Math.sqrt(dx * dx + dy * dy) <= b.r;
      a = Math.PI * b.r * b.r;
    }
    if (!inside) continue;
    if (!_innermostRooms) return room;
    if (a < bestA) { best = room; bestA = a; }
  }
  return best;
}

function _roomCentroid(roomName, mapData) {
  const b = (mapData?.room_bounds || {})[roomName];
  if (!b) return null;
  if (b.type === "poly" && Array.isArray(b.points) && b.points.length >= 3) {
    const cx = b.points.reduce((a, p) => a + p[0], 0) / b.points.length;
    const cy = b.points.reduce((a, p) => a + p[1], 0) / b.points.length;
    return [cx, cy];
  }
  if (b.type === "circle") return [b.cx, b.cy];
  return null;
}

// ── Beacon collection helpers (active 60s RSSI capture) ──────────────────────

function _resolveBeaconAddr(bkKey, snap) {
  if (!bkKey || !snap) return "";
  // Try objects.list lookup by key
  const obj = (snap?.objects?.list || []).find(o => o.key === bkKey);
  if (obj) return obj.address || obj.entity_id || "";
  // Fallback: strip common prefixes
  return bkKey.replace(/^(ble:|entity:|ibeacon:)/, "");
}

// Ids a Beacon Tune hard relocation deletes: this beacon's own earlier
// Beacon Tune points (source "beacon_tune") and its automatic "[auto]"
// points, both taken where the beacon sat. Points collected by carrying the
// same device (Pin & Listen, Roam, Walk a room) are never touched. Points
// saved before Beacon Tune marked its points carry no source and are kept.
// Two beacons can share a name, so a name alone never takes an [auto] point
// (those always carry their beacon's key) or a point whose device is another
// placed beacon (ids.others: their keys and addresses).
function _beaconTunePurgeIds(points, ids, protectedIds) {
  const want = new Set([ids.deviceId, ids.key].filter(Boolean).map(v => String(v).toUpperCase()));
  const lbls = new Set([ids.label, ids.key].filter(Boolean).map(v => String(v).toUpperCase()));
  const others = new Set((ids.others || []).filter(Boolean).map(v => String(v).toUpperCase()));
  const out = [];
  for (const pt of points || []) {
    if (!pt || !pt.id || (protectedIds && protectedIds.has(pt.id))) continue;
    const lbl = String(pt.label || "");
    const auto = lbl.startsWith("[auto]");
    if (pt.source !== "beacon_tune" && !auto) continue;
    const dev = String(pt.device_id || "").toUpperCase();
    if (dev && want.has(dev)) { out.push(pt.id); continue; }
    if (auto || (dev && others.has(dev))) continue;
    if (lbls.has(lbl.toUpperCase())) out.push(pt.id);
  }
  return out;
}

// ── Beacon Tune tab — 3D iso map with draggable beacon markers ───────────────
function _beaconTuneTab(ctx, el, cs, calData) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:10px" });
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
  const maps_list = (ctx.state.maps && ctx.state.maps.list) ? ctx.state.maps.list : [];
  const _metresToFrac = _metresToFracFactory(ctx.state.model);

  if (!maps_list.length) {
    wrap.appendChild(el("div", { class: "card" }, [
      el("div", { style: "font-weight:700;font-size:14px;margin-bottom:6px;color:#52b788" }, t("No Maps Uploaded")),
      el("div", { style: "font-size:12px;color:#94a3b8" },
        t("Upload floor plan images in Mapping first, then return here to mark beacon reference positions.")),
    ]));
    return wrap;
  }

  // ── Experimental badge + explainer ────────────────────────────────────
  wrap.appendChild(el("div", { class: "card", style: "border-color:#f59e0b" }, [
    el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:6px" }, [
      el("span", { style: "background:#f59e0b;color:#000;font-weight:700;font-size:11px;padding:2px 8px;border-radius:4px" }, t("EXPERIMENTAL")),
      el("span", { style: "font-weight:700;font-size:14px;color:#f59e0b" }, t("Beacon Tune")),
      ctx.helpers.helpBtn("calibration_beacon"),
    ]),
    el("div", { style: "font-size:12px;color:#94a3b8;line-height:1.5" },
      t("Mark where beacons (AirTags, Tiles, key fobs) are right now on the tilted map. Drag a beacon to reposition it — a 60-second capture of what the receivers hear starts automatically. After the timer finishes, calibration data is saved. A beacon you place from the list is pinned there as a fixed beacon, unless PadSpan knows it moves (a phone with its IRK, a Find My tag it has followed across an address change, anything you follow): that one goes back to live tracking after the capture, as does a labelled device shown at its room's centre. Moving a beacon that is already pinned moves its pin. Follow a tag that moves before placing it. Green circles show scanner positions for reference.")),
  ]));

  // ── Constants & state ─────────────────────────────────────────────────────
  const TILE = 220, CX = 380, CY = 590, W = 760, BASE_H = 940;
  const LAYER_PAL = ["#52b788","#f59e0b","#60a5fa","#e879f9","#fb923c","#34d399","#f87171","#a78bfa"];
  const _esc = s => String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
  const roomColorFn = ctx.helpers.roomColor || (name => {
    let h = 0; const s = String(name || "");
    for (let i = 0; i < s.length; i++) { h = Math.imul(h ^ s.charCodeAt(i), 16777619); }
    return `hsl(${(h >>> 0) % 360} 70% 55%)`;
  });

  if (!ctx.state._calibBeacon) ctx.state._calibBeacon = {
    fg: ctx.state.settings?.overview_iso_floor_gap ?? 150,
    hg: ctx.state.settings?.overview_iso_horiz_gap ?? 0,
    focusIdx: 0,
    draftBeacons: {},    // mapId → [{id, label, key, kind, x, y}]
    dirtyMaps: {},       // mapId → true
    selectedBk: null,    // {mapId, bkId}
    pendingPlace: null,  // {key, label, kind} — awaiting dblclick on map
    _relocating: null,   // {bkId, mapId} — beacon being relocated (old entry to remove on place)
    _mapsStamp: null,
    // ── Per-beacon live timers (independent 60s RSSI capture) ──
    _liveTimers: {},       // bkId → { endTime, mapId, bk:{...}, readings:{}, timer, pollTimer, warning }
    _liveBeaconKeys: new Set(),  // beacon keys that completed calibration → show live position
    _calibRounds: {},      // bkKey → number of completed calibration rounds (weight increases)
    // ── Calibration Guide (guided calibration) ──
    _guideActive: false,
    _guideBkKey: null,     // selected beacon key for guide
    _guideTarget: null,    // {mapId, x, y, room} — suggested position
    _guideSkipped: [],     // [{mapId, x, y}] — positions user skipped
    _guideCapturing: false, // true while 60s capture is running
    _guideSaved: false,    // brief "Saved!" flash before advancing to next location
    _guideReport: "",      // capture report text shown after save
    _guideTimerId: null,
    _guidePollId: null,
    _guideReadings: {},    // {source: {name, samples:[]}}
    _guideEndTime: 0,
    _guideResolvedAddr: null,
    _guideAllAddrs: null,
    _guideCanonical: null,
  };
  const bs = ctx.state._calibBeacon;
  // mapId → {key: {x, y}}: each beacon's fractions when last synced
  // (tuneBeaconBaseline). The save writes only what differs from it (#89).
  if (!bs.editBaseline) bs.editBaseline = {};

  const _isFollowed = (obj) => ctx.actions.followedHas(obj.address || obj.entity_id || "");
  function _autoPinTracked() {
    const pinnedKeys = new Set();
    const pinnedLabels = new Set();
    const pinnedAddrs = new Set();  // track MACs to dedup cross-protocol
    for (const bks of Object.values(bs.draftBeacons)) {
      for (const bk of bks) {
        if (bk.key) pinnedKeys.add(bk.key.toUpperCase());
        if (bk.label) pinnedLabels.add(bk.label.toUpperCase());
      }
    }
    // Collect addresses from snapshot objects that are already pinned by key
    for (const obj of (snap?.objects?.list || [])) {
      if (pinnedKeys.has((obj.key||"").toUpperCase())) {
        for (const a of (obj.all_addresses || [])) if (a) pinnedAddrs.add(String(a).toUpperCase());
        if (obj.address) pinnedAddrs.add(String(obj.address).toUpperCase());
      }
    }
    // Sort: prefer iBeacon > private_ble > ble > entity (avoids pinning
    // the entity duplicate when the BLE version is already tracked)
    const kindPri = { ibeacon: 0, private_ble: 1, ble: 2, entity: 3 };
    const sortedObjs = [...(snap?.objects?.list || [])].sort((a, b) =>
      (kindPri[a.kind] ?? 9) - (kindPri[b.kind] ?? 9)
    );
    for (const obj of sortedObjs) {
      if (!(obj.user_label || obj.identified || _isFollowed(obj))) continue;
      if (!obj.room || pinnedKeys.has((obj.key||"").toUpperCase())) continue;
      // Skip if another object with the same label is already pinned
      const lbl = (obj.user_label || obj.name || "").toUpperCase();
      if (lbl && pinnedLabels.has(lbl)) continue;
      // Skip if this object shares any MAC address with an already-pinned object
      const objAddrs = (obj.all_addresses || []).map(a => String(a).toUpperCase());
      if (obj.address) objAddrs.push(String(obj.address).toUpperCase());
      if (objAddrs.some(a => pinnedAddrs.has(a))) continue;
      for (const m of maps_list) {
        const c = _roomCentroid(obj.room, m);
        if (!c) continue;
        if (!bs.draftBeacons[m.id]) bs.draftBeacons[m.id] = [];
        const bkLabel = obj.user_label || obj.name || obj.key;
        bs.draftBeacons[m.id].push({
          id: "bk_" + Math.random().toString(16).slice(2, 10),
          label: bkLabel, key: obj.key, kind: obj.kind || "ble",
          x: c[0], y: c[1], _tracked: true,
        });
        // Shown at its room's centre, not placed by anyone: never written
        // as a fixed beacon (_tracked), dragged or not - a drag is a
        // calibration capture where it is, as before #89.
        (bs.editBaseline[m.id] = bs.editBaseline[m.id] || {})[obj.key] = { x: c[0], y: c[1] };
        pinnedKeys.add((obj.key||"").toUpperCase());
        if (lbl) pinnedLabels.add(lbl);
        for (const a of objAddrs) pinnedAddrs.add(a);
        bs.dirtyMaps[m.id] = true;
        break;
      }
    }
  }

  // Build stamp and sync draft beacons from maps data
  const mapsStamp = maps_list.map(m => `${m.id}:${m.updated||""}:${(m.beacons||[]).length}`).join("|");
  const hasDirty = Object.values(bs.dirtyMaps).some(Boolean);
  if (!Object.keys(bs.draftBeacons).length || (mapsStamp !== bs._mapsStamp && !hasDirty)) {
    for (const m of maps_list) {
      bs.draftBeacons[m.id] = (m.beacons || []).map(bk => ({
        id: bk.id || ("bk_" + Math.random().toString(16).slice(2, 10)),
        label: bk.label || "", key: bk.key || "",
        kind: bk.kind || "", x: Number(bk.x || 0), y: Number(bk.y || 0),
      }));
    }
    for (const id of Object.keys(bs.draftBeacons)) {
      if (!maps_list.find(m => m.id === id)) delete bs.draftBeacons[id];
    }
    bs.editBaseline = {};
    for (const m of maps_list) bs.editBaseline[m.id] = tuneBeaconBaseline(bs.draftBeacons[m.id]);
    bs._mapsStamp = mapsStamp;
    bs._fabStamp = null;
    _autoPinTracked();
    // Dedup: ensure each beacon key, label, AND address appears at most once.
    // Cross-protocol dedup: use snapshot all_addresses to detect same device.
    const _seenKeys = new Set();
    const _seenLabels = new Set();
    const _seenAddrs = new Set();
    // Build key→addresses lookup from snapshot
    const _keyAddrs = {};
    for (const obj of (snap?.objects?.list || [])) {
      const addrs = [];
      for (const a of (obj.all_addresses || [])) if (a) addrs.push(String(a).toUpperCase());
      if (obj.address) addrs.push(String(obj.address).toUpperCase());
      if (addrs.length) _keyAddrs[(obj.key||"").toUpperCase()] = addrs;
    }
    let _dedupRemoved = false;
    for (const mapId of Object.keys(bs.draftBeacons)) {
      const before = bs.draftBeacons[mapId].length;
      bs.draftBeacons[mapId] = bs.draftBeacons[mapId].filter(bk => {
        if (!bk.key) return true;
        const k = bk.key.toUpperCase();
        const l = (bk.label || "").toUpperCase();
        if (_seenKeys.has(k)) return false;
        if (l && _seenLabels.has(l)) return false;
        // Check if this beacon shares any MAC with an already-seen beacon
        const addrs = _keyAddrs[k] || [];
        if (addrs.some(a => _seenAddrs.has(a))) return false;
        _seenKeys.add(k);
        if (l) _seenLabels.add(l);
        for (const a of addrs) _seenAddrs.add(a);
        return true;
      });
      if (bs.draftBeacons[mapId].length !== before) {
        bs.dirtyMaps[mapId] = true;
        _dedupRemoved = true;
      }
    }
    // Duplicates are dropped from this tab's draft only: nothing is saved, so
    // the maps keep them. The dirty flags are cleared as they always were here.
    if (_dedupRemoved) {
      for (const mid of Object.keys(bs.dirtyMaps)) {
        if (bs.dirtyMaps[mid] && maps_list.find(m => m.id === mid)) bs.dirtyMaps[mid] = false;
      }
    }
  }
  // The fabric's pins over the maps' own rows (#89), whenever either changes.
  function _syncFabricPins() {
    const fabStamp = JSON.stringify(ctx.state.model?.beacon_positions_m || {}) + "|" +
      JSON.stringify(ctx.state.model?.map_transforms || {});
    if (fabStamp === bs._fabStamp) return;
    tuneBeaconFromFabric(maps_list, bs.draftBeacons, bs.editBaseline,
      ctx.state.model?.beacon_positions_m, ctx.state.model?.map_transforms);
    bs._fabStamp = fabStamp;
  }
  _syncFabricPins();

  // Auto-enable live tracking for beacons that have snapshot position data
  // (metres from k-NN, or room from the presence coordinator). This makes
  // beacons float to their RSSI-derived position by default instead of being
  // stuck at pinned coordinates until a calibration round completes.
  if (snap) {
    const snapObjs = snap?.objects?.list || [];
    for (const bks of Object.values(bs.draftBeacons)) {
      for (const bk of bks) {
        if (!bk.key || bs._liveBeaconKeys.has(bk.key)) continue;
        // Skip beacons that have an active timer (calibration in progress)
        if (bs._liveTimers[bk.id] && bs._liveTimers[bk.id].endTime > Date.now()) continue;
        const obj = snapObjs.find(o => o.key === bk.key);
        if (obj && (typeof obj.x_m === "number" || obj.room)) {
          bs._liveBeaconKeys.add(bk.key);
        }
      }
    }
  }

  let _fg = bs.fg, _hg = bs.hg;

  // ── Transforms ────────────────────────────────────────────────────────────
  const iso = (wx, wy, wz) => [CX + (wx - wy) * TILE * 0.866 + wz * _hg, CY + (wx + wy) * TILE * 0.5 - wz * _fg];
  const pt  = c => `${Math.round(c[0])},${Math.round(c[1])}`;
  const pts = cs2 => cs2.map(pt).join(" ");

  const invIso = (sx, sy, z) => {
    const ax = sx - CX - z * _hg;
    const ay = sy - CY + z * _fg;
    const A = TILE * 0.866, B = TILE * 0.5;
    const wx = (ax / A + ay / B) / 2;
    const wy = (ay / B - ax / A) / 2;
    return [wx, wy];
  };

  // Filter & sort maps
  const hiddenIds = ctx.state.maps._hiddenMapIds || new Set();
  const sorted = [...maps_list].filter(m => !hiddenIds.has(m.id)).sort((a, b) => (a.stack?.z_level || 0) - (b.stack?.z_level || 0));
  const byLevel = new Map();
  for (const m of sorted) { const z = m.stack?.z_level ?? 0; if (!byLevel.has(z)) byLevel.set(z, []); byLevel.get(z).push(m); }
  const sortedIsoLevels = [...byLevel.keys()].sort((a, b) => a - b);
  const levelColor = z => LAYER_PAL[sortedIsoLevels.indexOf(z) % LAYER_PAL.length];

  // Floor focus slider positions
  const _isoPos = [null];
  for (let i = 0; i < sortedIsoLevels.length; i++) {
    _isoPos.push(sortedIsoLevels[i]);
    if (i < sortedIsoLevels.length - 1) _isoPos.push([sortedIsoLevels[i], sortedIsoLevels[i + 1]]);
  }
  bs.focusIdx = Math.max(0, Math.min(bs.focusIdx, _isoPos.length - 1));
  const _getFocusZ = idx => _isoPos[Math.max(0, Math.min(idx, _isoPos.length - 1))];
  const _getFocusLbl = idx => {
    const pos = _getFocusZ(idx);
    if (pos === null) return t("All floors");
    const fl = ctx.state.model?.floors || [];
    const zArr = Array.isArray(pos) ? pos : [pos];
    return zArr.map(z => { const f = fl.find(x => x.level === z); return f ? (f.name || `L${z}`) : `L${z}`; }).join(" + ");
  };

  // Per-map forward+inverse transforms (shared stack_transform.js module)
  const mapXforms = {};
  for (const m of sorted) {
    const stk = m.stack || {};
    const xf = mapXform(ctx.state.model, m);
    if (!xf) continue;     // unplaced, or no world frame: draw nothing
    mapXforms[m.id] = { z: stk.z_level || 0, mapPt: xf.mapPt, invMapPt: xf.invMapPt };
  }

  // ── Build SVG ───────────────────────────────────────────────────────────────
  const LEGEND_H = sortedIsoLevels.length * 30 + 24;
  const buildBeaconSVG = (focusZ) => {
    const slabWZ = 18 / _fg;
    const maxIsoZ = sortedIsoLevels.length ? sortedIsoLevels[sortedIsoLevels.length - 1] : 0;
    const viewY = Math.min(0, CY - maxIsoZ * _fg - 50);
    const HTOTAL = BASE_H + LEGEND_H - viewY;
    let s = `<svg viewBox="0 ${viewY} ${W} ${HTOTAL}" xmlns="http://www.w3.org/2000/svg" width="100%" style="max-height:${HTOTAL}px;display:block;font-family:system-ui,sans-serif">`;
    s += `<rect x="0" y="${viewY}" width="${W}" height="${HTOTAL}" fill="#071008"/>`;

    // Floor patterns
    s += `<defs>`;
    sortedIsoLevels.forEach((z2, li) => {
      const c2 = levelColor(z2);
      if (li === 0) {
        s += `<pattern id="bpat_${li}" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">`;
        s += `<path d="M12,2 C16,2 19,6 19,11 C19,16 16,21 12,22 C8,21 5,16 5,11 C5,6 8,2 12,2 Z" fill="none" stroke="${c2}" stroke-width="0.7" opacity="0.14"/>`;
        s += `<path d="M12,2 C13.5,0 15.5,0.5 14.5,2.5 C13.5,1.5 12,2 12,2 Z" fill="${c2}" opacity="0.11"/>`;
        s += `<circle cx="12" cy="15" r="1.4" fill="${c2}" opacity="0.1"/>`;
        s += `</pattern>`;
      } else if (li === 2) {
        s += `<pattern id="bpat_${li}" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">`;
        s += `<line x1="0" y1="12" x2="12" y2="0" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
        s += `<line x1="0" y1="0" x2="12" y2="12" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
        s += `</pattern>`;
      } else if (li >= 3) {
        s += `<pattern id="bpat_${li}" x="0" y="0" width="16" height="13.86" patternUnits="userSpaceOnUse">`;
        s += `<circle cx="0" cy="0" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="8" cy="6.93" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="16" cy="0" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="0" cy="13.86" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `<circle cx="16" cy="13.86" r="1.5" fill="${c2}" opacity="0.14"/>`;
        s += `</pattern>`;
      }
    });
    s += `</defs>`;

    if (!sorted.length) {
      s += `<text x="${W / 2}" y="${BASE_H / 2}" text-anchor="middle" fill="#4a6052" font-size="13">${_esc(t("All layers hidden"))}</text>`;
      s += `</svg>`; return s;
    }

    // Floor slabs + room polygons + receivers (reference) + beacons (draggable)
    for (const [z, group] of [...byLevel.entries()].sort((a, b) => a[0] - b[0])) {
      const isFocused = focusZ === null || (Array.isArray(focusZ) ? focusZ.includes(z) : focusZ === z);
      const go = isFocused ? 1.0 : 0.1;
      const lyrColor = levelColor(z);
      const lidx = sortedIsoLevels.indexOf(z);

      // Bounding box for all maps at this level
      let x0 = Infinity, y0_ = Infinity, x1 = -Infinity, y1_ = -Infinity;
      for (const m of group) {
        const xf = mapXforms[m.id]; if (!xf) continue;
        for (const [cx2, cy2] of [[0, 0], [1, 0], [1, 1], [0, 1]]) {
          const [wx, wy] = xf.mapPt(cx2, cy2);
          x0 = Math.min(x0, wx); y0_ = Math.min(y0_, wy); x1 = Math.max(x1, wx); y1_ = Math.max(y1_, wy);
        }
      }
      if (!isFinite(x0)) { x0 = 0; y0_ = 0; x1 = 1; y1_ = 0.75; }

      const TL = iso(x0, y0_, z), TR = iso(x1, y0_, z), BR = iso(x1, y1_, z), BL = iso(x0, y1_, z);
      const TR_b = iso(x1, y0_, z - slabWZ), BR_b = iso(x1, y1_, z - slabWZ), BL_b = iso(x0, y1_, z - slabWZ);

      s += `<g opacity="${go}">`;
      // 3D slab sides
      s += `<polygon points="${pts([TR, BR, BR_b, TR_b])}" fill="#0d2318" fill-opacity="0.35" stroke="#253e2e" stroke-width="0.8"/>`;
      s += `<polygon points="${pts([BL, BR, BR_b, BL_b])}" fill="#0a1a12" fill-opacity="0.3" stroke="#253e2e" stroke-width="0.8"/>`;
      // Top face
      s += `<polygon points="${pts([TL, TR, BR, BL])}" fill="#0f2017" fill-opacity="0.06" stroke="${lyrColor}" stroke-width="1.5" stroke-dasharray="10,5" opacity="0.5"/>`;
      if (lidx !== 1) { s += `<polygon points="${pts([TL, TR, BR, BL])}" fill="url(#bpat_${lidx})" stroke="none"/>`; }

      // Room polygons + labels
      for (const m of group) {
        const xf = mapXforms[m.id]; if (!xf) continue;
        for (const [room, b] of Object.entries(m.room_bounds || {})) {
          if (!b || b.type !== "poly" || !Array.isArray(b.points) || b.points.length < 3) continue;
          const color = roomColorFn(room);
          const pp = b.points.map(p => { const [wx, wy] = xf.mapPt(p[0], p[1]); return pt(iso(wx, wy, z)); }).join(" ");
          s += `<polygon points="${pp}" fill="${color}" fill-opacity="0.2" stroke="${color}" stroke-width="1.5" opacity="0.9" pointer-events="none"/>`;
          const rcx = b.points.reduce((a, p) => a + p[0], 0) / b.points.length;
          const rcy = b.points.reduce((a, p) => a + p[1], 0) / b.points.length;
          const [lwx, lwy] = xf.mapPt(rcx, rcy);
          const [lix, liy] = iso(lwx, lwy, z);
          s += `<text x="${Math.round(lix)}" y="${Math.round(liy) + lidx * 2}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="7" pointer-events="none">${_esc(room)}</text>`;
        }

        // Receiver markers (non-draggable green reference) — show all, dim offline
        const _liveRadios = snap?.ble?.radios || [];
        for (const r of (m.receivers || [])) {
          const _lr = _liveRadios.find(rd => rd.name === (r.label || "") || rd.source === (r.id || "") || rd.source === (r.source || "") || rd.name === (r.id || ""));
          const _isLive = !!_lr;
          const [wx, wy] = xf.mapPt(r.x || 0, r.y || 0);
          const [px, py] = iso(wx, wy, z);
          const rx = Math.round(px), ry = Math.round(py);
          const _full = _rxShown(ctx, r.source, r.label || r.id) || "R";
          const lbl = _full.length > 20 ? _full.substring(0, 19) + "…" : _full;
          const tip = `${t("Receiver: {name}", { name: _rxShown(ctx, r.source, r.label || r.id) || t("Receiver") })}${r.room ? " | " + t("Room: {room}", { room: r.room }) : ""}${!_isLive ? " " + t("(offline)") : ""}`;
          const _rxCol = _isLive ? "#52b788" : "#4a6052";
          s += `<g data-tip="${_esc(tip)}" style="cursor:default;opacity:${_isLive ? 0.6 : 0.3}">`;
          s += `<circle cx="${rx}" cy="${ry}" r="10" fill="none" stroke="${_rxCol}" stroke-width="1.2" opacity="0.5"/>`;
          s += `<circle cx="${rx}" cy="${ry}" r="5" fill="${_rxCol}" opacity="0.6"/>`;
          const lblW = Math.min(lbl.length * 5 + 6, 112);
          s += `<rect x="${rx - lblW / 2}" y="${ry + 12}" width="${lblW}" height="11" rx="3" fill="#071008" opacity="0.7"/>`;
          s += `<text x="${rx}" y="${ry + 21}" text-anchor="middle" fill="${_rxCol}" font-size="7" opacity="0.7">${_esc(lbl)}</text>`;
          s += `</g>`;
        }

        // Beacon markers (draggable teal diamonds, or live-tracking green diamonds)
        const draft = bs.draftBeacons[m.id] || [];
        const _snap = (ctx.state.live && ctx.state.live.snapshot) || null;
        for (const bk of draft) {
          const isLive = bs._liveBeaconKeys.has(bk.key);
          const isTimerActive = bs._liveTimers[bk.id] && bs._liveTimers[bk.id].endTime > Date.now();

          // Always render at draft (pinned) position — the user placed it here.
          // Server k-NN estimates may be stale or on a different map; showing them
          // would make the beacon appear to jump away and become undraggable.
          let useX = bk.x || 0, useY = bk.y || 0;
          let liveObj = null;
          if (isLive && !isTimerActive) {
            liveObj = (_snap?.objects?.list || []).find(o => o.key === bk.key);
          }

          const [wx, wy] = xf.mapPt(useX, useY);
          const [px, py] = iso(wx, wy, z);
          const isSel = bs.selectedBk && bs.selectedBk.mapId === m.id && bs.selectedBk.bkId === bk.id;
          const bx = Math.round(px), by = Math.round(py);
          const lbl = (liveObj ? deviceName(liveObj, "B") : (bk.label || bk.key || "B")).substring(0, 8);
          const detectedRoom = isLive && liveObj?.room ? liveObj.room : _detectRoom(useX, useY, m);
          const fillColor = isLive && !isTimerActive ? "#52b788" : "#5eead4";
          const confidence = liveObj?.knn_confidence;
          const tipParts = [liveObj ? deviceName(liveObj, t("Beacon")) : (bk.label || bk.key || t("Beacon"))];
          if (detectedRoom) tipParts.push(t("Room: {room}", { room: detectedRoom }));
          tipParts.push(t("Pinned: x {x}% y {y}%", { x: (useX * 100).toFixed(1), y: (useY * 100).toFixed(1) }));
          // Show server estimate in tooltip if available
          // The server answers in metres. Turning that into a spot on this
          // photo is drawing, and it happens here, at the last moment.
          let serverX = null, serverY = null;
          const _srv = _metresToFrac(liveObj, m);
          if (_srv) {
            serverX = _srv[0]; serverY = _srv[1];
            tipParts.push(t("Server: {x}, {y} m", { x: liveObj.x_m.toFixed(2), y: liveObj.y_m.toFixed(2) }));
          }
          if (isLive && confidence != null) tipParts.push(t("Confidence: {pct}%", { pct: (confidence * 100).toFixed(0) }));
          if (isLive) tipParts.push(t("LIVE"));
          const tip = tipParts.join(" | ");

          s += `<g data-bk-id="${_esc(bk.id)}" data-map-id="${_esc(m.id)}" data-z="${z}" data-tip="${_esc(tip)}" style="cursor:grab">`;
          // Transparent hit area for easier clicking/dragging
          s += `<circle cx="${bx}" cy="${by}" r="22" fill="transparent" stroke="none"/>`;
          // Selection highlight
          if (isSel) s += `<circle cx="${bx}" cy="${by}" r="22" fill="none" stroke="#fbbf24" stroke-width="2" stroke-dasharray="4,3" opacity="0.9"/>`;
          // Pulse ring
          s += `<circle cx="${bx}" cy="${by}" r="16" fill="${fillColor}" opacity="0.2"/>`;
          // Diamond (rotated square)
          s += `<rect x="${bx - 8}" y="${by - 8}" width="16" height="16" rx="2" transform="rotate(45 ${bx} ${by})" fill="${fillColor}" stroke="#071008" stroke-width="1.5" opacity="0.95"/>`;
          // Center dot
          s += `<circle cx="${bx}" cy="${by}" r="3" fill="#071008" opacity="0.7"/>`;
          // Label + LIVE badge
          if (isLive && !isTimerActive) {
            const liveLbl = lbl + " " + t("LIVE");
            const lblW = Math.min(liveLbl.length * 7 + 8, 90);
            s += `<rect x="${bx - lblW / 2}" y="${by + 18}" width="${lblW}" height="13" rx="3" fill="#071008" opacity="0.8"/>`;
            s += `<text x="${bx}" y="${by + 28}" text-anchor="middle" fill="#52b788" font-size="9" font-weight="600">${_esc(liveLbl)}</text>`;
          } else {
            const lblW = Math.min(lbl.length * 7 + 8, 70);
            s += `<rect x="${bx - lblW / 2}" y="${by + 18}" width="${lblW}" height="13" rx="3" fill="#071008" opacity="0.8"/>`;
            s += `<text x="${bx}" y="${by + 28}" text-anchor="middle" fill="#5eead4" font-size="9" font-weight="600">${_esc(lbl)}</text>`;
          }
          // Live timer overlay (amber dashed ring + countdown)
          const timerEntry = bs._liveTimers[bk.id];
          if (timerEntry && timerEntry.endTime > Date.now()) {
            const rem = Math.max(0, Math.ceil((timerEntry.endTime - Date.now()) / 1000));
            s += `<circle cx="${bx}" cy="${by}" r="28" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="8,4" opacity="0.9">`;
            s += _loop(`<animateTransform attributeName="transform" type="rotate" from="0 ${bx} ${by}" to="360 ${bx} ${by}" dur="3s" repeatCount="indefinite"/>`);
            s += `</circle>`;
            s += `<text x="${bx}" y="${by + 42}" text-anchor="middle" fill="#f59e0b" font-size="10" font-weight="700">${rem}s</text>`;
          }
          s += `</g>`;

          // Ghost marker: show server's k-NN estimated position (if on this map and differs from pinned)
          if (isLive && !isTimerActive && liveObj && serverX != null && serverY != null) {
            {
              const dist = Math.hypot(serverX - useX, serverY - useY);
              if (dist > 0.03) {  // only show if > 3% away
                const [gwx, gwy] = xf.mapPt(serverX, serverY);
                const [gpx, gpy] = iso(gwx, gwy, z);
                const gx = Math.round(gpx), gy = Math.round(gpy);
                // Dashed line from pinned to server estimate
                s += `<line x1="${bx}" y1="${by}" x2="${gx}" y2="${gy}" stroke="#f59e0b" stroke-width="1" stroke-dasharray="4,3" opacity="0.5"/>`;
                // Small ghost diamond at server position
                s += `<rect x="${gx - 5}" y="${gy - 5}" width="10" height="10" rx="1" transform="rotate(45 ${gx} ${gy})" fill="none" stroke="#f59e0b" stroke-width="1" stroke-dasharray="3,2" opacity="0.5"/>`;
                s += `<text x="${gx}" y="${gy + 16}" text-anchor="middle" fill="#f59e0b" font-size="7" opacity="0.6">${_esc(t("server"))}</text>`;
              }
            }
          }
        }
      }

      // Layer index dot
      s += `<circle cx="${Math.round(BL[0])}" cy="${Math.round(BL[1])}" r="15" fill="${lyrColor}" opacity="0.95"/>`;
      s += `<text x="${Math.round(BL[0])}" y="${Math.round(BL[1]) + 6}" text-anchor="middle" fill="#071008" font-size="14" font-weight="700">${lidx + 1}</text>`;
      s += `</g>`;
    }

    // Legend
    s += `<line x1="10" y1="${BASE_H + 4}" x2="${W - 10}" y2="${BASE_H + 4}" stroke="#1b3526" stroke-width="0.8"/>`;
    sortedIsoLevels.forEach((z, i) => {
      const ly = BASE_H + 10 + i * 30;
      const color = levelColor(z);
      const groupLabel = byLevel.get(z).map(m => m.name || m.id).join(" + ");
      s += `<circle cx="18" cy="${ly + 11}" r="11" fill="${color}" opacity="0.9"/>`;
      s += `<text x="18" y="${ly + 15}" text-anchor="middle" fill="#071008" font-size="12" font-weight="700">${i + 1}</text>`;
      s += `<text x="36" y="${ly + 15}" fill="${color}" font-size="18" font-weight="500">${_esc(groupLabel)}</text>`;
    });

    s += `</svg>`;
    return s;
  };

  // ── Beacon picker row ─────────────────────────────────────────────────
  const allPinnedKeys = new Set();
  for (const bks of Object.values(bs.draftBeacons)) {
    for (const bk of bks) if (bk.key) allPinnedKeys.add(bk.key);
  }
  const availObjs = (snap?.objects?.list || [])
    .filter(o => (o.user_label || o.identified || _isFollowed(o)) && !allPinnedKeys.has(o.key)
      && (o.kind === "ble" || o.kind === "private_ble" || o.kind === "ibeacon" || (o.kind === "entity" && o.address)))
    .sort((a, b) => (a.user_label || a.name || "").localeCompare(b.user_label || b.name || ""));

  const pickerRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" });

  // Floor selector for beacon placement
  const bkMapSel = document.createElement("select");
  bkMapSel.style.cssText = "min-width:120px;";
  {
    const _fl = ctx.state.model?.floors || [];
    const _floorMaps = new Map();
    for (const m of sorted) {
      const fid = m.floor_id || "main";
      if (!_floorMaps.has(fid)) _floorMaps.set(fid, []);
      _floorMaps.get(fid).push(m);
    }
    // Floor entries only
    for (const f of _fl) {
      const fMaps = _floorMaps.get(f.id) || [];
      if (!fMaps.length) continue;
      const opt = document.createElement("option");
      opt.value = `__floor__${f.id}`;
      opt.textContent = f.name || f.id;
      bkMapSel.appendChild(opt);
    }
    // Floors in maps but not in model
    for (const [fid, fMaps] of _floorMaps) {
      if (_fl.some(f => f.id === fid)) continue;
      const opt = document.createElement("option");
      opt.value = `__floor__${fid}`;
      opt.textContent = fid;
      bkMapSel.appendChild(opt);
    }
  }

  const bkSel = document.createElement("select");
  bkSel.style.cssText = "flex:1;min-width:160px;";
  const ph = document.createElement("option");
  ph.value = "";
  ph.textContent = availObjs.length ? t("— select beacon to add —") : t("— no available beacons —");
  bkSel.appendChild(ph);
  for (const o of availObjs) {
    const opt = document.createElement("option");
    opt.value = o.key;
    const kindBadge = o.kind === "ibeacon" ? " [iBeacon]" : o.kind === "private_ble" ? " [Private BLE]" : " [BLE]";
    opt.textContent = pickName(o, o.key) + (o.rssi ? ` (${o.rssi} dBm)` : "") + kindBadge;
    bkSel.appendChild(opt);
  }

  const addBtn = el("button", { class: "btn inline" }, t("Add to map"));
  addBtn.addEventListener("click", () => {
    const selKey = bkSel.value;
    if (!selKey) return;
    const obj = (snap?.objects?.list || []).find(o => o.key === selKey);
    if (!obj) return;
    let targetMapId = bkMapSel.value;
    // Resolve floor selection to best map on that floor
    if (targetMapId.startsWith("__floor__")) {
      const fid = targetMapId.replace("__floor__", "");
      const candidates = sorted.filter(m => (m.floor_id || "main") === fid);
      const best = candidates.slice().sort((a, b) => {
        const ra = (a.receivers || []).length + Object.keys(a.room_bounds || {}).length;
        const rb = (b.receivers || []).length + Object.keys(b.room_bounds || {}).length;
        return rb - ra;
      })[0];
      targetMapId = best ? best.id : "";
      if (!targetMapId) return;
    }
    const newBk = {
      id: "bk_" + Math.random().toString(16).slice(2, 10),
      label: obj.user_label || obj.name || selKey,
      key: selKey,
      kind: obj.kind || "ble",
      x: 0.5,
      y: 0.5,
    };
    if (!bs.draftBeacons[targetMapId]) bs.draftBeacons[targetMapId] = [];
    bs.draftBeacons[targetMapId].push(newBk);
    bs.dirtyMaps[targetMapId] = true;
    bs.selectedBk = { mapId: targetMapId, bkId: newBk.id };
    _refreshSVG();
    _refreshInfo();
    _refreshDirtyLabel();
    _refreshBeaconList();
  });

  pickerRow.appendChild(el("span", { style: "font-weight:600;font-size:13px" }, t("Beacon:")));
  pickerRow.appendChild(bkSel);
  pickerRow.appendChild(el("span", { style: "font-size:12px;color:#94a3b8" }, "on"));
  pickerRow.appendChild(bkMapSel);
  pickerRow.appendChild(addBtn);

  // Timer display area — shows per-beacon countdown inline
  const timerArea = document.createElement("div");
  timerArea.style.cssText = "width:100%;display:flex;gap:10px;flex-wrap:wrap;min-height:0";
  function _refreshTimerRow() {
    timerArea.innerHTML = "";
    const ids = Object.keys(bs._liveTimers);
    if (!ids.length) return;
    for (const bkId of ids) {
      const tm = bs._liveTimers[bkId];
      const rem = Math.max(0, Math.ceil((tm.endTime - Date.now()) / 1000));
      const row = document.createElement("div");
      row.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap";
      const span = document.createElement("span");
      if (rem > 0) {
        const sc = Object.keys(tm.readings).length;
        const sm = Object.values(tm.readings).reduce((tot, r) => tot + r.samples.length, 0);
        const rd = (bs._calibRounds[tm.bk.key] || 0) + 1;
        span.style.cssText = "font-size:12px;color:#f59e0b;font-weight:600;white-space:nowrap";
        span.textContent = t("{name} — live in {s}s", { name: tm.bk.label || tm.bk.key, s: rem });
        if (sm > 0) span.textContent += " " + t("({rx} receivers, {n} samples)", { rx: sc, n: sm });
        if (rd > 1) span.textContent += " " + t("[round {n}]", { n: rd });
      } else {
        span.style.cssText = "font-size:12px;color:#52b788;font-weight:600;white-space:nowrap";
        span.textContent = t("✓ {name} live", { name: tm.bk.label || tm.bk.key });
      }
      row.appendChild(span);
      // Inline warning
      if (tm.warning && rem > 0) {
        const warn = document.createElement("span");
        warn.style.cssText = "font-size:11px;color:#f87171;white-space:nowrap";
        warn.textContent = tm.warning;
        row.appendChild(warn);
      }
      // Delete button — removes beacon from draft + stops timer
      const delBtn = document.createElement("button");
      delBtn.className = "btn inline";
      delBtn.style.cssText = "padding:1px 6px;font-size:10px;color:#f87171;border-color:#f87171;margin-left:4px";
      delBtn.textContent = t("✖ Delete");
      delBtn.title = t("Remove this beacon from all maps");
      delBtn.addEventListener("click", async () => {
        // Stop timer
        if (tm.timer) clearTimeout(tm.timer);
        if (tm.pollTimer) clearTimeout(tm.pollTimer);
        delete bs._liveTimers[bkId];
        bs._liveBeaconKeys.delete(tm.bk.key);
        // Remove beacon from all maps' draftBeacons
        for (const mid of Object.keys(bs.draftBeacons)) {
          const before = bs.draftBeacons[mid].length;
          bs.draftBeacons[mid] = bs.draftBeacons[mid].filter(b => b.id !== bkId);
          if (bs.draftBeacons[mid].length !== before) bs.dirtyMaps[mid] = true;
        }
        // Un-pin from the fabric first — a batch save never deletes.
        try {
          if (tm.bk.key) await _unpinBeacon(ctx, tm.bk.key);
          // No longer an existing pin: placed again, it is judged as new (a phone is held back).
          if (tm.bk.key && ctx.state.model && ctx.state.model.beacon_positions_m) delete ctx.state.model.beacon_positions_m[tm.bk.key];
        } catch(_) {}
        // The fabric_beacon_remove above is the only write; the dirty flags
        // are cleared as they always were here.
        for (const mid of Object.keys(bs.dirtyMaps)) {
          if (bs.dirtyMaps[mid] && maps_list.find(m => m.id === mid)) bs.dirtyMaps[mid] = false;
        }
        _refreshTimerRow();
        _refreshSVG();
        ctx.toast(t("Beacon removed"));
      });
      row.appendChild(delBtn);
      timerArea.appendChild(row);
    }
  }
  _refreshTimerRow();
  pickerRow.appendChild(timerArea);
  wrap.appendChild(pickerRow);

  // ── Controls row ──────────────────────────────────────────────────────────
  const ctrlRow = document.createElement("div");
  ctrlRow.style.cssText = "display:flex;align-items:center;gap:10px;flex-wrap:wrap";

  // Floor focus
  const focusLbl = document.createElement("span");
  focusLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:80px;display:inline-block";
  focusLbl.textContent = _getFocusLbl(bs.focusIdx);
  const focusSlider = document.createElement("input");
  focusSlider.type = "range"; focusSlider.min = "0"; focusSlider.max = String(_isoPos.length - 1);
  focusSlider.style.cssText = "width:130px;accent-color:#5eead4;vertical-align:middle;cursor:pointer";
  focusSlider.value = String(bs.focusIdx);
  focusSlider.addEventListener("input", () => {
    bs.focusIdx = parseInt(focusSlider.value, 10);
    focusLbl.textContent = _getFocusLbl(bs.focusIdx);
    _refreshSVG();
  });

  const floorLbl = document.createElement("span");
  floorLbl.style.cssText = "font-size:12px;color:#94a3b8";
  floorLbl.textContent = t("Floor:");
  ctrlRow.appendChild(floorLbl);
  ctrlRow.appendChild(focusSlider);
  ctrlRow.appendChild(focusLbl);

  // Spacing slider
  const gapLbl = document.createElement("span");
  gapLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
  gapLbl.textContent = String(bs.fg);
  const gapSlider = document.createElement("input");
  gapSlider.type = "range"; gapSlider.min = "60"; gapSlider.max = "420"; gapSlider.step = "10";
  gapSlider.style.cssText = "width:110px;accent-color:#5eead4;vertical-align:middle;cursor:pointer";
  gapSlider.value = String(bs.fg);
  gapSlider.addEventListener("input", () => {
    bs.fg = parseInt(gapSlider.value, 10);
    _fg = bs.fg;
    gapLbl.textContent = String(bs.fg);
    _refreshSVG();
  });
  const spacingLbl = document.createElement("span");
  spacingLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:8px";
  spacingLbl.textContent = t("Spacing:");
  ctrlRow.appendChild(spacingLbl);
  ctrlRow.appendChild(gapSlider);
  ctrlRow.appendChild(gapLbl);

  // L/R slider
  const hgLbl = document.createElement("span");
  hgLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
  hgLbl.textContent = String(bs.hg);
  const hgSlider = document.createElement("input");
  hgSlider.type = "range"; hgSlider.min = "-520"; hgSlider.max = "520"; hgSlider.step = "10";
  hgSlider.style.cssText = "width:110px;accent-color:#5eead4;vertical-align:middle;cursor:pointer";
  hgSlider.value = String(bs.hg);
  hgSlider.addEventListener("input", () => {
    bs.hg = parseInt(hgSlider.value, 10);
    _hg = bs.hg;
    hgLbl.textContent = String(bs.hg);
    _refreshSVG();
  });
  const lrLbl = document.createElement("span");
  lrLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:8px";
  lrLbl.textContent = "L/R:";
  ctrlRow.appendChild(lrLbl);
  ctrlRow.appendChild(hgSlider);
  ctrlRow.appendChild(hgLbl);

  // Write the beacons placed, dragged or relocated on these maps to the
  // fabric, in metres (issue #89: this wrote nothing, and the toast said
  // "saved"). Only what differs from the baseline goes (tuneBeaconWrites);
  // a map whose placement cannot be read is refused whole and stays unsaved.
  // A map's dirty flag clears only when all of its writes landed.
  async function _saveBeacons(mapIds) {
    if (bs._saving) return { busy: true, ok: 0, failed: [], refused: [], held: [] };
    bs._saving = true;
    let ok = 0;
    const failed = [];
    const refused = [];
    const held = [];
    try {
      const tfs = (ctx.state.model && ctx.state.model.map_transforms) || {};
      // A beacon with a fabric pin is moved whatever it is; one without is
      // pinned only when its row is ticked "Pin here" and it is not known to
      // move (tuneBeaconHeld); every other one is held back, and that is said.
      const guard = { pinned: (ctx.state.model && ctx.state.model.beacon_positions_m) || {},
        objs: new Map((snap?.objects?.list || []).map(o => [o.key, o])),
        followedHas: ctx.actions.followedHas };
      for (const mapId of mapIds) {
        const m = maps_list.find(mm => mm.id === mapId);
        if (!m) { failed.push(mapId); continue; }
        const plan = tuneBeaconWrites(m, bs.draftBeacons[mapId] || [], tfs, bs.editBaseline[mapId], guard);
        held.push(...plan.held);
        // Held where it stands: judged again only when moved again, never written
        // later from this spot once the reason (a follow, the live object) is gone.
        for (const h of plan.held) (bs.editBaseline[mapId] = bs.editBaseline[mapId] || {})[h.key] = { x: h.x, y: h.y };
        if (plan.refused) { failed.push(mapId); refused.push(mapId); continue; }
        if (plan.invalid.length) { failed.push(mapId); continue; }
        let mapOk = true;
        for (const w of plan.writes) {
          try {
            const r = await ctx.actions.callWS({ type: "padspan_ha/fabric_beacon_position_set",
              key: w.key, x_m: w.x_m, y_m: w.y_m, floor_id: w.floor_id, kind: w.kind, label: w.label });
            if (r && r.ok === false) { mapOk = false; continue; }
            ok++;
            (bs.editBaseline[mapId] = bs.editBaseline[mapId] || {})[w.key] = { x: w.x, y: w.y };
            try {
              const lm = ctx.state.model || (ctx.state.model = {});
              const bpm = lm.beacon_positions_m || (lm.beacon_positions_m = {});
              bpm[w.key] = Object.assign({}, bpm[w.key] || {}, { x_m: w.x_m, y_m: w.y_m,
                floor_id: w.floor_id, room: (r && r.room) || "" });
            } catch (_e) { /* publication is best-effort */ }
          } catch (e) {
            mapOk = false;
            console.warn("[PadSpan] fabric_beacon_position_set failed", w.key, e);
          }
        }
        if (mapOk) bs.dirtyMaps[mapId] = false;
        else failed.push(mapId);
      }
    } finally {
      bs._saving = false;
    }
    // The opt-in report's view of it (telemetry.EVENTS): nothing when off.
    if (ctx.actions.telemetryEvent) {
      for (let i = 0; i < ok; i++) ctx.actions.telemetryEvent("beacon_tune_saved");
      for (const _r of refused) ctx.actions.telemetryEvent("beacon_tune_save_refused");
      if (failed.length > refused.length) ctx.actions.telemetryEvent("beacon_tune_save_failed");
    }
    return { busy: false, ok, failed, refused, held };
  }

  // Save button
  const statusLbl = document.createElement("span");
  statusLbl.style.cssText = "font-size:11px;color:#94a3b8;min-width:90px";
  const _bsDirty = Object.values(bs.dirtyMaps).some(Boolean);
  const saveBtn = document.createElement("button");
  saveBtn.className = "btn inline" + (_bsDirty ? " save-pulse" : "");
  saveBtn.style.cssText = "padding:2px 10px;font-size:12px";
  saveBtn.textContent = _bsDirty ? t("💾 Save") : t("Save");
  saveBtn.title = t("Save beacon reference positions");
  saveBtn.addEventListener("click", async () => {
    const dirtyIds = Object.keys(bs.dirtyMaps).filter(id => bs.dirtyMaps[id]);
    if (!dirtyIds.length) { statusLbl.textContent = t("No changes"); setTimeout(() => { statusLbl.textContent = ""; }, 2000); return; }
    saveBtn.disabled = true;
    statusLbl.textContent = t("Saving...");
    try {
      const res = await _saveBeacons(dirtyIds);
      if (res.busy) {
        statusLbl.textContent = t("Already saving");
        saveBtn.disabled = false;
        return;
      }
      const failN = res.failed.length;
      if (failN) {
        statusLbl.textContent = tn(failN, "Saved {ok}, failed 1 map", "Saved {ok}, failed {n} maps", { ok: res.ok });
        ctx.toast(tn(failN, "Saved {ok} beacon(s); 1 map could not be saved — kept unsaved", "Saved {ok} beacon(s); {n} maps could not be saved — kept unsaved", { ok: res.ok }) +
          (res.refused.length ? ". " + t("A map that isn't placed in metres yet must be placed in Mapping first.") : "") +
          (res.held.length ? `. ${tuneBeaconHeldText(res.held, false)}` : ""), true);
        _refreshDirtyLabel();
        saveBtn.disabled = false;
        return;
      }
      bs.selectedBk = null;
      await ctx.actions.mapsRefresh();
      if (ctx.actions.modelRefresh) await ctx.actions.modelRefresh();
      const heldText = tuneBeaconHeldText(res.held, false);
      ctx.toast(res.ok ? t("Saved {n} beacon position(s)", { n: res.ok }) + (heldText ? `. ${heldText}` : "")
        : (heldText || t("No beacon positions changed")));
      saveBtn.disabled = false;
      statusLbl.textContent = "";
    } catch (e) {
      ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true);
      statusLbl.textContent = t("Error saving");
      saveBtn.disabled = false;
    }
  });

  // Reset button
  const resetBtn = document.createElement("button");
  resetBtn.className = "btn inline";
  resetBtn.style.cssText = "padding:2px 10px;font-size:12px";
  resetBtn.textContent = t("Reset");
  resetBtn.title = t("Discard changes and reload beacon reference positions");
  resetBtn.addEventListener("click", () => {
    // Stop all live timers
    for (const bkId of Object.keys(bs._liveTimers)) {
      const t = bs._liveTimers[bkId];
      if (t.timer) clearTimeout(t.timer);
      if (t.pollTimer) clearTimeout(t.pollTimer);
    }
    bs._liveTimers = {};
    bs._liveBeaconKeys = new Set();
    bs._calibRounds = {};
    bs.draftBeacons = {};
    for (const m of maps_list) {
      bs.draftBeacons[m.id] = (m.beacons || []).map(bk => ({
        id: bk.id || "", label: bk.label || "", key: bk.key || "",
        kind: bk.kind || "", x: Number(bk.x || 0), y: Number(bk.y || 0),
      }));
    }
    bs.editBaseline = {};
    for (const m of maps_list) bs.editBaseline[m.id] = tuneBeaconBaseline(bs.draftBeacons[m.id]);
    bs.dirtyMaps = {};
    bs._fabStamp = null;
    _autoPinTracked();
    // Dedup: ensure each beacon key, label, AND address appears at most once
    const _seenKeysR = new Set();
    const _seenLabelsR = new Set();
    const _seenAddrsR = new Set();
    const _kaR = {};
    for (const obj of (snap?.objects?.list || [])) {
      const addrs = [];
      for (const a of (obj.all_addresses || [])) if (a) addrs.push(String(a).toUpperCase());
      if (obj.address) addrs.push(String(obj.address).toUpperCase());
      if (addrs.length) _kaR[(obj.key||"").toUpperCase()] = addrs;
    }
    for (const mid of Object.keys(bs.draftBeacons)) {
      bs.draftBeacons[mid] = bs.draftBeacons[mid].filter(bk => {
        if (!bk.key) return true;
        const k = bk.key.toUpperCase();
        const l = (bk.label || "").toUpperCase();
        if (_seenKeysR.has(k)) return false;
        if (l && _seenLabelsR.has(l)) return false;
        const addrs = _kaR[k] || [];
        if (addrs.some(a => _seenAddrsR.has(a))) return false;
        _seenKeysR.add(k);
        if (l) _seenLabelsR.add(l);
        for (const a of addrs) _seenAddrsR.add(a);
        return true;
      });
    }
    _syncFabricPins();
    bs.selectedBk = null;
    bs.fg = ctx.state.settings?.overview_iso_floor_gap ?? 150;
    bs.hg = ctx.state.settings?.overview_iso_horiz_gap ?? 0;
    bs.focusIdx = 0;
    _fg = bs.fg; _hg = bs.hg;
    gapSlider.value = String(bs.fg); gapLbl.textContent = String(bs.fg);
    hgSlider.value = String(bs.hg); hgLbl.textContent = String(bs.hg);
    focusSlider.value = "0"; focusLbl.textContent = t("All floors");
    statusLbl.textContent = t("Reset ✓");
    setTimeout(() => { statusLbl.textContent = ""; }, 2000);
    _refreshSVG();
    _refreshInfo();
    _refreshDirtyLabel();
    _refreshBeaconList();
  });

  ctrlRow.appendChild(saveBtn);
  ctrlRow.appendChild(resetBtn);

  // Auto-calibrate toggle: only the points PadSpan takes by itself. Off in a new house (settings_store.auto_points_stamp).
  // Shown as the server decides it (autoCalSwitch): never ON while PadSpan takes none.
  const sw = autoCalSwitch(ctx.state.settings);
  const autoCal = sw.on;
  const toggleLbl = document.createElement("span");
  toggleLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:4px";
  toggleLbl.textContent = t("Auto-Cal:");
  const toggleBtn = document.createElement("button");
  toggleBtn.className = "btn inline";
  toggleBtn.style.cssText = `font-size:11px;padding:2px 10px;${autoCal ? "background:#5eead4;color:#071008;border-color:#5eead4;" : ""}`;
  toggleBtn.textContent = sw.label;
  toggleBtn.addEventListener("click", () => {
    ctx.actions.settingsSet(sw.press);
  });
  ctrlRow.appendChild(toggleLbl);
  ctrlRow.appendChild(toggleBtn);
  if (sw.note) {
    const waitLbl = document.createElement("span");
    waitLbl.setAttribute("data-auto-cal", "waiting");
    waitLbl.style.cssText = "font-size:11px;color:#fbbf24;margin-left:4px";
    waitLbl.textContent = sw.note;
    ctrlRow.appendChild(waitLbl);
  }

  ctrlRow.appendChild(statusLbl);

  // Dirty indicator
  const dirtyLbl = document.createElement("span");
  dirtyLbl.style.cssText = "font-size:11px;color:#f59e0b;font-weight:600;margin-left:auto";
  function _refreshDirtyLabel() {
    const n = Object.keys(bs.dirtyMaps).filter(id => bs.dirtyMaps[id]).length;
    dirtyLbl.textContent = n ? tn(n, "1 map unsaved", "{n} maps unsaved") : "";
    if (n) { saveBtn.classList.add("save-pulse"); saveBtn.textContent = t("💾 Save"); }
    else { saveBtn.classList.remove("save-pulse"); saveBtn.textContent = t("Save"); }
  }
  _refreshDirtyLabel();
  ctrlRow.appendChild(dirtyLbl);

  // ── DOM: SVG container ──────────────────────────────────────────────────────
  const isoWrap = document.createElement("div");
  isoWrap.style.cssText = "position:relative;margin-top:6px";

  // isoDiv is the pan/zoom viewport (issue #90, the helper Pin & Listen and
  // Roam use); isoInner the layer it moves, holding the SVG. Beacons keep
  // their own drag ([data-bk-id] is excluded) and double-click still places
  // one, so the helper's double-click reset is off — 0 or ⟲ resets instead.
  // Placement reads the SVG's getScreenCTM(), which includes the zoom.
  const isoDiv = document.createElement("div");
  isoDiv.style.cssText = "position:relative;overflow:hidden;border-radius:8px;background:#071008;padding:8px;touch-action:none;cursor:grab";
  const isoInner = document.createElement("div");
  isoInner.style.cssText = "transform-origin:0 0";
  isoDiv.appendChild(isoInner);
  isoInner.innerHTML = buildBeaconSVG(_getFocusZ(bs.focusIdx));
  const _bkPanZoom = attachPanZoom(isoDiv, isoInner, { exclude: "[data-bk-id]", dblclickReset: false, slot: "calibration-beacon" });
  const _bkViewReset = document.createElement("button");
  _bkViewReset.className = "btn inline";
  _bkViewReset.style.cssText = "position:absolute;top:8px;right:8px;z-index:4;padding:2px 8px;font-size:12px";
  _bkViewReset.textContent = "⟲";
  _bkViewReset.title = t("Reset zoom (or press 0). Scroll to zoom, drag the map to pan.");
  _bkViewReset.addEventListener("click", () => _bkPanZoom.reset());

  // Hover tooltip
  const tipEl = document.createElement("div");
  tipEl.style.cssText = "position:absolute;top:8px;left:8px;background:rgba(7,16,8,0.92);" +
    "border:1px solid #2d6a4f;border-radius:8px;padding:6px 10px;font-size:11px;color:#a7f3d0;" +
    "pointer-events:none;white-space:pre-line;max-width:min(260px,calc(100vw - 40px));z-index:5;display:none;" +
    "font-family:ui-monospace,SFMono-Regular,Consolas,monospace;line-height:1.5";
  isoWrap.appendChild(isoDiv);
  isoWrap.appendChild(tipEl);
  isoWrap.appendChild(_bkViewReset);

  isoDiv.addEventListener("mouseover", e => {
    const g = e.target.closest("[data-tip]");
    if (g) {
      tipEl.textContent = "";
      g.getAttribute("data-tip").split("|").forEach((line, i) => {
        if (i > 0) tipEl.appendChild(document.createElement("br"));
        tipEl.appendChild(document.createTextNode(line));
      });
      tipEl.style.display = "block";
    }
  });
  isoDiv.addEventListener("mouseout", e => {
    const g = e.target.closest("[data-tip]");
    if (!g || !isoDiv.contains(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest("[data-tip]")))
      tipEl.style.display = "none";
  });

  // ── Drag interaction ────────────────────────────────────────────────────────
  // Document-level listeners (always fire). bs._dragging prevents DOM destruction.
  let _didDrag = false;
  // A double-click on a beacon never reached the map's dblclick: each click
  // redraws the map, so the second lands on a new node and the browser's
  // dblclick has no target left on the page - a dead zone the size of the
  // hit circle while placing. Two taps on a beacon within 500 ms and 12 px
  // are a double-click here. Placing, it means what it means anywhere on the
  // map (place at that spot, the banner's instruction); otherwise the first
  // tap has already selected the beacon and the second changes nothing.
  let _lastBkTap = null, _bkTapPlacedAt = 0;

  isoDiv.addEventListener("pointerdown", e => {
    const g = e.target.closest("[data-bk-id]");
    if (!g) return;
    e.preventDefault();
    e.stopPropagation();
    const tap = _lastBkTap;
    _lastBkTap = null;
    if (bs.pendingPlace && tap && Date.now() - tap.t < 500 && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 12) {
      _bkTapPlacedAt = Date.now();
      _placeAtPoint(e);
      return;
    }
    const mapId = g.getAttribute("data-map-id");
    const bkId  = g.getAttribute("data-bk-id");
    const z     = Number(g.getAttribute("data-z") || 0);
    bs.selectedBk = { mapId, bkId };
    _didDrag = false;
    isoDiv.style.cursor = "grabbing";
    _refreshInfo();

    const draft = bs.draftBeacons[mapId];
    if (!draft) { console.warn("[PadSpan] bk drag: no draft for map", mapId); isoDiv.style.cursor = ""; return; }
    let bkObj = draft.find(b => b.id === bkId);
    if (!bkObj) bkObj = draft.find(b => (b.key || "") === bkId || (b.label || "") === bkId);
    if (!bkObj) { console.warn("[PadSpan] bk drag: no beacon", bkId, "in draft", draft.map(b => b.id)); isoDiv.style.cursor = ""; return; }
    const xf = mapXforms[mapId];
    if (!xf) { console.warn("[PadSpan] bk drag: no xform for map", mapId); isoDiv.style.cursor = ""; return; }
    const [origWx, origWy] = xf.mapPt(bkObj.x, bkObj.y);
    const [origPx, origPy] = iso(origWx, origWy, z);
    const origX = bkObj.x, origY = bkObj.y, origDirty = bs.dirtyMaps[mapId];

    bs._dragging = true;

    const onMove = (ev) => {
      ev.preventDefault();
      // A finger's jitter during a tap isn't a drag: it would eat the
      // double-tap and nudge the pin.
      if (!_didDrag && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 4) return;
      _didDrag = true;
      const svgNode = isoDiv.querySelector("svg");
      if (!svgNode) return;
      const ctm = svgNode.getScreenCTM();
      if (!ctm) return;
      const inv = ctm.inverse();
      const sx = ev.clientX * inv.a + ev.clientY * inv.c + inv.e;
      const sy = ev.clientX * inv.b + ev.clientY * inv.d + inv.f;
      const [wx, wy] = invIso(sx, sy, z);
      const [nx, ny] = xf.invMapPt(wx, wy);
      bkObj.x = nx;
      bkObj.y = ny;
      bs.dirtyMaps[mapId] = true;
      const [newWx, newWy] = xf.mapPt(nx, ny);
      const [newPx, newPy] = iso(newWx, newWy, z);
      g.setAttribute("transform", `translate(${newPx - origPx},${newPy - origPy})`);
    };

    const onUp = (ev) => {
      document.removeEventListener("pointermove", onMove, true);
      document.removeEventListener("pointerup", onUp, true);
      document.removeEventListener("pointercancel", onUp, true);
      bs._dragging = false;
      isoDiv.style.cursor = "";
      if (!_didDrag && ev.type === "pointerup") _lastBkTap = { t: Date.now(), x: ev.clientX, y: ev.clientY };
      // Dropped off its map: put back, never saved there (#90 saved one
      // ~86 m outside the house).
      const offMap = _didDrag && !tuneBeaconInBounds(bkObj.x, bkObj.y);
      if (offMap) {
        bkObj.x = origX; bkObj.y = origY; bs.dirtyMaps[mapId] = origDirty;
        ctx.toast(t("{name} was dropped outside the map - put back where it was", { name: bkObj.label || bkObj.key || t("Beacon") }), true);
      }
      if (_didDrag && !offMap) {
        const mapObj = maps_list.find(m => m.id === mapId);
        if (mapObj) bkObj.room = _detectRoom(bkObj.x, bkObj.y, mapObj) || bkObj.room || "";
        // Auto-save position and start live timer
        _autoSaveAndStartTimer(bkObj, mapId);
      }
      _refreshSVG();
      _refreshInfo();
      _refreshDirtyLabel();
    };

    document.addEventListener("pointermove", onMove, true);
    document.addEventListener("pointerup", onUp, true);
    document.addEventListener("pointercancel", onUp, true);
  });

  // Click to select (without drag)
  isoDiv.addEventListener("click", e => {
    if (_didDrag) { _didDrag = false; return; }
    const g = e.target.closest("[data-bk-id]");
    if (g) {
      bs.selectedBk = { mapId: g.getAttribute("data-map-id"), bkId: g.getAttribute("data-bk-id") };
      _refreshSVG();
      _refreshInfo();
    }
  });

  // Helper: commit placement of a pending beacon onto a specific map at (nx, ny)
  function _placeBeaconOnMap(m, nx, ny) {
    const pd = bs.pendingPlace;
    // If relocating, update the existing marker's position (preserves all calibration data)
    if (bs._relocating) {
      const { bkId: oldId, mapId: oldMapId } = bs._relocating;
      // Stop any active timer so a fresh capture starts
      if (bs._liveTimers[oldId]) {
        const t = bs._liveTimers[oldId];
        if (t.timer) clearTimeout(t.timer);
        if (t.pollTimer) clearTimeout(t.pollTimer);
        delete bs._liveTimers[oldId];
      }
      bs._liveBeaconKeys.delete(pd.key);
      // Find the existing draft entry and update its position
      const oldDraft = (bs.draftBeacons[oldMapId] || []).find(b => b.id === oldId);
      if (oldDraft) {
        // If placing on a different map, move the entry across maps
        if (oldMapId !== m.id) {
          bs.draftBeacons[oldMapId] = (bs.draftBeacons[oldMapId] || []).filter(b => b.id !== oldId);
          bs.dirtyMaps[oldMapId] = true;
          oldDraft.x = nx;
          oldDraft.y = ny;
          if (!bs.draftBeacons[m.id]) bs.draftBeacons[m.id] = [];
          bs.draftBeacons[m.id].push(oldDraft);
        } else {
          oldDraft.x = nx;
          oldDraft.y = ny;
        }
        bs.dirtyMaps[m.id] = true;
        bs.selectedBk = { mapId: m.id, bkId: oldId };
        bs.pendingPlace = null;
        bs._confirming = false;
        bs._relocating = null;
        _autoSaveAndStartTimer(oldDraft, m.id);
        _refreshSVG();
        _refreshInfo();
        _refreshDirtyLabel();
        _refreshBeaconList();
        _refreshAvailable();
        _refreshPlaceBanner();
        return;
      }
      bs._relocating = null;
    }
    const newBk = {
      id: "bk_" + Date.now().toString(16),
      label: pd.label || pd.key || "",
      key: pd.key || "",
      kind: pd.kind || "ble",
      x: nx,
      y: ny,
    };
    if (!bs.draftBeacons[m.id]) bs.draftBeacons[m.id] = [];
    bs.draftBeacons[m.id].push(newBk);
    bs.dirtyMaps[m.id] = true;
    bs.selectedBk = { mapId: m.id, bkId: newBk.id };
    bs.pendingPlace = null;
    bs._confirming = false;
    // Auto-save position and start live timer
    _autoSaveAndStartTimer(newBk, m.id);
    _refreshSVG();
    _refreshInfo();
    _refreshDirtyLabel();
    _refreshBeaconList();
    _refreshAvailable();
    _refreshPlaceBanner();
  }

  // Double-click to place a pending beacon, at the point clicked (clientX/Y).
  function _placeAtPoint(e) {
    if (!bs.pendingPlace) return;
    const svgNode = isoDiv.querySelector("svg");
    if (!svgNode) return;
    const ctm = svgNode.getScreenCTM();
    if (!ctm) return;
    const inv2 = ctm.inverse();
    const sx = e.clientX * inv2.a + e.clientY * inv2.c + inv2.e;
    const sy = e.clientX * inv2.b + e.clientY * inv2.d + inv2.f;

    const candidates = [];
    for (let i = sortedIsoLevels.length - 1; i >= 0; i--) {
      const z = sortedIsoLevels[i];
      const [wx, wy] = invIso(sx, sy, z);
      const group = byLevel.get(z) || [];
      for (const m2 of group) {
        const xf2 = mapXforms[m2.id];
        if (!xf2) continue;
        const [nx2, ny2] = xf2.invMapPt(wx, wy);
        if (nx2 >= 0 && nx2 <= 1 && ny2 >= 0 && ny2 <= 1) {
          candidates.push({ m: m2, nx: nx2, ny: ny2, z });
        }
      }
    }
    if (candidates.length === 0) return;
    if (candidates.length === 1) {
      _placeBeaconOnMap(candidates[0].m, candidates[0].nx, candidates[0].ny);
      return;
    }
    // Disambiguation popup for overlapping maps
    bs._confirming = true;
    const popup = document.createElement("div");
    popup.style.cssText = "position:absolute;z-index:10;background:#0d1f14;border:2px solid #f59e0b;border-radius:10px;padding:10px 14px;min-width:180px;box-shadow:0 4px 20px rgba(0,0,0,0.5)";
    const rect = isoDiv.getBoundingClientRect();
    popup.style.left = Math.min(e.clientX - rect.left + 8, rect.width - 200) + "px";
    popup.style.top = Math.min(e.clientY - rect.top + 8, rect.height - 100) + "px";
    const title2 = document.createElement("div");
    title2.style.cssText = "font-size:12px;font-weight:700;color:#f59e0b;margin-bottom:8px";
    title2.textContent = t("Which map is it on right now?");
    popup.appendChild(title2);

    // Group candidates by floor for floor-level shortcuts
    const fl2 = ctx.state.model?.floors || [];
    const candByFloor2 = new Map();
    for (const c of candidates) {
      if (!candByFloor2.has(c.z)) candByFloor2.set(c.z, []);
      candByFloor2.get(c.z).push(c);
    }
    const floorZs2 = [...candByFloor2.keys()].sort((a, b) => a - b);
    if (floorZs2.length > 1 || (floorZs2.length === 1 && candByFloor2.get(floorZs2[0]).length > 1)) {
      for (const z of floorZs2) {
        const floorObj = fl2.find(f => f.level === z);
        const floorName = floorObj ? (floorObj.name || t("Floor {n}", { n: z })) : t("Floor {n}", { n: z });
        const floorCands = candByFloor2.get(z);
        const btn = document.createElement("button");
        btn.className = "btn inline";
        btn.style.cssText = "display:block;width:100%;text-align:left;padding:6px 10px;margin-bottom:4px;font-size:12px;color:#fbbf24;border-color:#92400e;cursor:pointer;font-weight:600";
        btn.textContent = `${floorName}`;
        btn.addEventListener("click", () => {
          if (isoWrap.contains(popup)) isoWrap.removeChild(popup);
          const best = floorCands.slice().sort((a, b) => {
            const ra = (bs.draftBeacons[a.m.id] || []).length + Object.keys(a.m.room_bounds || {}).length;
            const rb = (bs.draftBeacons[b.m.id] || []).length + Object.keys(b.m.room_bounds || {}).length;
            return rb - ra;
          })[0];
          _placeBeaconOnMap(best.m, best.nx, best.ny);
        });
        popup.appendChild(btn);
      }
      const sep2 = document.createElement("div");
      sep2.style.cssText = "border-top:1px solid #2d6a4f;margin:6px 0;opacity:0.5";
      popup.appendChild(sep2);
      const subTitle2 = document.createElement("div");
      subTitle2.style.cssText = "font-size:10px;color:#94a3b8;margin-bottom:4px";
      subTitle2.textContent = t("Or pick a specific map:");
      popup.appendChild(subTitle2);
    }

    for (const c of candidates) {
      const floorObj = fl2.find(f => f.level === c.z);
      const floorName = floorObj ? (floorObj.name || `L${c.z}`) : `L${c.z}`;
      const btn = document.createElement("button");
      btn.className = "btn inline";
      btn.style.cssText = "display:block;width:100%;text-align:left;padding:6px 10px;margin-bottom:4px;font-size:12px;color:#a7f3d0;border-color:#2d6a4f;cursor:pointer";
      btn.textContent = `${c.m.name || c.m.id} (${floorName})`;
      btn.addEventListener("click", () => {
        if (isoWrap.contains(popup)) isoWrap.removeChild(popup);
        _placeBeaconOnMap(c.m, c.nx, c.ny);
      });
      popup.appendChild(btn);
    }
    const cancelBtn2 = document.createElement("button");
    cancelBtn2.className = "btn inline";
    cancelBtn2.style.cssText = "display:block;width:100%;text-align:center;padding:4px 10px;font-size:11px;color:#94a3b8;border-color:#94a3b840;margin-top:4px;cursor:pointer";
    cancelBtn2.textContent = t("Cancel");
    cancelBtn2.addEventListener("click", () => {
      bs._confirming = false;
      if (isoWrap.contains(popup)) isoWrap.removeChild(popup);
    });
    popup.appendChild(cancelBtn2);
    isoWrap.appendChild(popup);
  }
  isoDiv.addEventListener("dblclick", e => {
    if (Date.now() - _bkTapPlacedAt < 600) return;  // placed by the beacon's own double-click
    _placeAtPoint(e);
  });

  // ── Auto-save beacon position to map + start live timer ──────────────────
  async function _autoSaveAndStartTimer(bkObj, mapId) {
    const origMap = maps_list.find(m => m.id === mapId);
    if (!origMap) return;
    try {
      // Saved for real now (#89): a placed beacon reaches the fabric, so the
      // engine treats it as fixed. A failed save stays unsaved and says so.
      let res = await _saveBeacons([mapId]);
      // Another save was running (a second drag straight after the first):
      // wait for it rather than drop this one without a word.
      for (let i = 0; res.busy && i < 40; i++) {
        await new Promise(r => setTimeout(r, 250));
        res = await _saveBeacons([mapId]);
      }
      // This one known to move, and not pinned: say so, not nothing.
      const mine = res.busy ? [] : res.held.filter(h => h.key === bkObj.key);
      if (res.busy) ctx.toast(t("Beacon position not saved yet - press Save"), true);
      else if (mine.length) ctx.toast(tuneBeaconHeldText(mine));
      else if (res.refused.length) ctx.toast(t("Beacon position not saved: this map isn't placed in metres yet. Place it in Mapping first."), true);
      else if (res.failed.length) ctx.toast(t("Beacon position not saved — press Save to retry"), true);
      _refreshDirtyLabel();
    } catch (e) {
      console.warn("[PadSpan] auto-save failed:", e);
    }
    // Somebody just put this beacon here: its one reading is taken whatever Auto-Cal says (that is only PadSpan's own).
    _startLiveTimer(bkObj, mapId);
  }

  // ── Per-beacon live timer: 60s independent RSSI capture ────────────────
  function _startLiveTimer(bk, mapId) {
    const bkId = bk.id;
    // If timer already running for this beacon, clear and restart
    if (bs._liveTimers[bkId]) {
      const old = bs._liveTimers[bkId];
      if (old.timer) clearTimeout(old.timer);
      if (old.pollTimer) clearTimeout(old.pollTimer);
      delete bs._liveTimers[bkId];
    }
    // Remove from live tracking — back to calibrating
    bs._liveBeaconKeys.delete(bk.key);
    // Resolve the beacon address + all known addresses ONCE at timer start.
    // This avoids re-resolution failures if the object temporarily drops out of a
    // refreshed snapshot (dedup, cache timing, iBeacon MAC rotation, etc.).
    const _initSnap = (ctx.state.live && ctx.state.live.snapshot) || null;
    const _initAddr = _resolveBeaconAddr(bk.key, _initSnap);
    const _initObj = (_initSnap?.objects?.list || []).find(o => o.key === bk.key);
    const _allKnownAddrs = new Set();
    if (_initAddr) _allKnownAddrs.add(_initAddr.toUpperCase());
    if (_initObj) {
      if (_initObj.address) _allKnownAddrs.add(_initObj.address.toUpperCase());
      for (const a of (_initObj.all_addresses || [])) { if (a) _allKnownAddrs.add(String(a).toUpperCase()); }
    }
    const _initCanonical = _initObj?.canonical_id || "";

    const entry = {
      endTime: Date.now() + 60000,
      startTime: Date.now(),
      mapId,
      bk: { ...bk },
      readings: {},
      warning: "",  // inline warning text (updated on each poll)
      _resolvedAddr: _initAddr,        // stable address for the entire capture
      _allAddrs: _allKnownAddrs,       // all known MACs (handles rotation)
      _canonical: _initCanonical,      // for private_ble matching
    };
    bs._liveTimers[bkId] = entry;
    _refreshTimerRow();
    _refreshSVG();

    // 1s poll loop — accumulate RSSI samples
    const poll = async () => {
      if (!bs._liveTimers[bkId]) return;
      try { await ctx.actions.refreshSnapshotQuiet({ fresh: true }); } catch (_) { /**/ }
      const snap2 = _recordableSnap(ctx);

      // Try to update known addresses from refreshed snapshot (picks up rotated MACs)
      const freshObj = snap2 ? (snap2.objects?.list || []).find(o => o.key === entry.bk.key) : null;
      if (freshObj) {
        if (freshObj.address) entry._allAddrs.add(freshObj.address.toUpperCase());
        for (const a of (freshObj.all_addresses || [])) { if (a) entry._allAddrs.add(String(a).toUpperCase()); }
      }

      // Use the stable resolved address, falling back to fresh resolution
      const addr = entry._resolvedAddr || _resolveBeaconAddr(entry.bk.key, snap2);
      if (addr) {
        const { perRadio } = _findBeaconAds(snap2, addr);
        // Also directly scan advertisements for any of our known addresses
        // (handles cases where _findBeaconAds resolution path fails)
        if (entry._allAddrs.size > 0) {
          for (const ad of (snap2?.ble?.advertisements || [])) {
            const adAddr = (ad.address || "").toUpperCase();
            const src = String(ad.source || "");
            if (!src || typeof ad.rssi !== "number") continue;
            if (entry._allAddrs.has(adAddr) || (entry._canonical && ad._xref && ad._xref.canonical_id === entry._canonical)) {
              // Prefer freshest ad per radio (lowest age_s), not strongest
              const cur = perRadio[src];
              const adAge = (typeof ad.age_s === "number") ? ad.age_s : Infinity;
              const curAge = cur && (typeof cur.age_s === "number") ? cur.age_s : Infinity;
              if (!cur || adAge < curAge || (adAge === curAge && ad.rssi > (cur.rssi || -200))) {
                perRadio[src] = { name: cur?.name || src, rssi: ad.rssi, age_s: ad.age_s };
              }
            }
          }
        }
        const _last = entry._lastSample || (entry._lastSample = {});
        for (const [src, info] of Object.entries(perRadio)) {
          if (!_acceptCalSample(_last, src, info, snap2)) continue;
          if (!entry.readings[src]) {
            entry.readings[src] = { name: info.name || src, samples: [] };
          } else if (info.name && info.name !== src) {
            entry.readings[src].name = info.name;
          }
          entry.readings[src].samples.push(info.rssi);
        }
      }
      // Check for warning conditions
      const elapsed = Date.now() - entry.startTime;
      const scannerCount = Object.keys(entry.readings).length;
      if (scannerCount === 0 && elapsed > 10000) {
        entry.warning = t("⚠ No signal — beacon invisible to all receivers");
      } else if (scannerCount === 1 && elapsed > 15000) {
        entry.warning = t("⚠ Single receiver — only 1 receiver detecting this beacon");
      } else if (scannerCount > 0) {
        const allWeak = Object.values(entry.readings).every(r => {
          if (!r.samples.length) return true;
          const mean = r.samples.reduce((a, b) => a + b, 0) / r.samples.length;
          return mean < -90;
        });
        if (allWeak && elapsed > 5000) {
          entry.warning = t("⚠ Weak signal — all receivers below -90 dBm");
        } else {
          // Check for wild variance on any scanner
          let highVar = "";
          for (const [src, rd] of Object.entries(entry.readings)) {
            if (rd.samples.length < 5) continue;
            const mean = rd.samples.reduce((a, b) => a + b, 0) / rd.samples.length;
            const variance = rd.samples.reduce((a, v) => a + (v - mean) ** 2, 0) / rd.samples.length;
            if (Math.sqrt(variance) > 15) { highVar = _rxLine(ctx, src, rd.name); break; }
          }
          entry.warning = highVar ? t("⚠ High variance on {name}", { name: highVar }) : "";
        }
      } else {
        entry.warning = "";
      }

      _refreshTimerRow();
      _refreshSVG();
      // Continue polling if time remains
      if (Date.now() < entry.endTime && bs._liveTimers[bkId]) {
        const nextIn = Math.min(POLL_MS, entry.endTime - Date.now());
        entry.pollTimer = setTimeout(poll, nextIn);
      }
    };
    entry.pollTimer = setTimeout(poll, POLL_MS);

    // 60s timer → save calibration point and clean up
    entry.timer = setTimeout(async () => {
      if (!bs._liveTimers[bkId]) return;
      if (entry.pollTimer) clearTimeout(entry.pollTimer);
      // Save calibration point — weight increases with each round
      const readingCount = Object.keys(entry.readings).length;
      if (readingCount === 0) {
        ctx.toast(t("No signal: {name} — no receivers detected this beacon during 60s capture", { name: entry.bk.label || entry.bk.key }), "warning");
      }
      if (readingCount > 0) {
        const bkKey = entry.bk.key;
        bs._calibRounds[bkKey] = (bs._calibRounds[bkKey] || 0) + 1;
        const round = bs._calibRounds[bkKey];
        const weight = Math.min(5.0, 1.0 + (round - 1) * 0.5);
        const mapObj = maps_list.find(m => m.id === entry.mapId);
        const room = mapObj ? _detectRoom(entry.bk.x, entry.bk.y, mapObj) : "";
        const snap3 = (ctx.state.live && ctx.state.live.snapshot) || null;
        const deviceId = _resolveBeaconAddr(entry.bk.key, snap3);

        // ── Hard relocation (faulty data correction) ─────────────────────────
        // After 3 consecutive POSITION CHANGES within 6 minutes, offer to
        // purge old data.  Only moves where the beacon actually changed
        // position count — repeated calibrations at the same spot are normal
        // accuracy-building and must NOT trigger purge.
        if (!bs._relocHistory) bs._relocHistory = {};
        if (!bs._relocHistory[bkKey]) bs._relocHistory[bkKey] = [];
        const _lastReloc = bs._relocHistory[bkKey][bs._relocHistory[bkKey].length - 1];
        const _MOVE_THRESHOLD = 0.02; // minimum position change to count as a move
        const _moved = !_lastReloc ||
          Math.abs(entry.bk.x - _lastReloc.x) > _MOVE_THRESHOLD ||
          Math.abs(entry.bk.y - _lastReloc.y) > _MOVE_THRESHOLD ||
          entry.mapId !== _lastReloc.mapId;
        if (_moved) {
          bs._relocHistory[bkKey].push({
            x: entry.bk.x, y: entry.bk.y, mapId: entry.mapId, ts: Date.now(),
          });
        }

        const hist = bs._relocHistory[bkKey];
        const RELOC_ROUNDS = 3;
        let doRelocation = false;
        if (hist.length >= RELOC_ROUNDS) {
          const recent = hist.slice(-RELOC_ROUNDS);
          const timespanMs = recent[recent.length - 1].ts - recent[0].ts;
          doRelocation = timespanMs < 360000;  // 6 minutes
        }

        if (!bs._relocSavedIds) bs._relocSavedIds = {};
        if (!bs._relocSavedIds[bkKey]) bs._relocSavedIds[bkKey] = [];

        if (doRelocation) {
          const confirmPurge = confirm(
            t("This is the 3rd consecutive calibration for \"{name}\" within a few minutes.", { name: entry.bk.label || bkKey }) + "\n\n" +
            t("OK deletes this beacon's earlier Beacon Tune points (and its automatic [auto] points) and keeps the new readings. Points you collected by carrying it (Pin & Listen, Roam, Walk a room) and Calibration Guide points are kept, except Guide points saved by 0.38.209 to 0.38.217, which count as Beacon Tune points. If it keeps showing at the old spot, delete the kept points by hand on the Model tab.") + "\n\n" +
            t("Choose OK to replace them (hard relocation).") + "\n" +
            t("Choose Cancel to keep them and just add this as another data point.")
          );
          if (!confirmPurge) doRelocation = false;
        }

        // Runs only after the new point has saved: a failed save must not
        // leave the beacon with its old data gone and nothing in its place.
        const _purgeOldPoints = async (protectedIds) => {
          try {
            const calData = await ctx.actions.calibrationGet();
            const others = [];
            for (const bks of Object.values(bs.draftBeacons || {})) {
              for (const b of bks || []) {
                if (b && b.key && b.key !== bkKey) others.push(b.key, _resolveBeaconAddr(b.key, snap3));
              }
            }
            const ids = _beaconTunePurgeIds(calData?.points || [],
              { deviceId, label: entry.bk.label, key: bkKey, others }, protectedIds);
            let purged = 0;
            for (const id of ids) {
              try {
                await ctx.actions.calibrationDeletePoint(id);
                purged++;
              } catch (_) { /**/ }
            }
            if (purged > 0) {
              console.log(`[PadSpan] Hard relocation: purged ${purged} old point(s) for ${bkKey}`);
            }
          } catch (e) {
            console.warn("[PadSpan] relocation purge failed:", e);
          }
        };

        // Transform readings object → scanner_readings array for backend
        const scannerReadings = Object.entries(entry.readings).map(([source, rd]) => ({
          source,
          name: rd.name || source,
          rssi_samples: rd.samples || [],
        }));
        const point = {
          map_id: entry.mapId,
          x_frac: entry.bk.x,
          y_frac: entry.bk.y,
          room: room,
          device_id: deviceId,
          label: entry.bk.label || entry.bk.key || "",
          source: "beacon_tune",
          scanner_readings: scannerReadings,
          weight: doRelocation ? 5.0 : weight,
        };
        const _tActiveRadios = scannerReadings.filter(r => (r.rssi_samples || []).length > 0);
        const _tTotalSamples = scannerReadings.reduce((s, r) => s + (r.rssi_samples || []).length, 0);
        try {
          const saved = await ctx.actions.calibrationSavePoint(point);
          if (saved?.point?.id) {
            bs._relocSavedIds[bkKey].push(saved.point.id);
          } else if (saved?.id) {
            bs._relocSavedIds[bkKey].push(saved.id);
          }
          if (doRelocation) await _purgeOldPoints(new Set(bs._relocSavedIds[bkKey]));
          const _bkName = entry.bk.label || entry.bk.key;
          const _scanInfo = t("{rx} receiver(s), {n} samples", { rx: _tActiveRadios.length, n: _tTotalSamples });
          const _roomInfo = ", " + (room ? t("room: {room}", { room }) : t("room: (undetected)"));
          const _warns = [];
          if (_tActiveRadios.length === 1) _warns.push(t("1 receiver only"));
          if (_tTotalSamples < 10) _warns.push(t("low samples"));
          if (!room) _warns.push(t("no room detected"));
          const _warnStr = _warns.length ? " | " + _warns.join(", ") : "";
          if (doRelocation) {
            ctx.toast(t("HARD RELOCATION: {name} — earlier Beacon Tune points replaced.", { name: _bkName }) + ` ${_scanInfo}${_roomInfo}${_warnStr}`);
          } else {
            const weightLabel = round > 1 ? " " + t("(round {n}, {w}x)", { n: round, w: weight.toFixed(1) }) : "";
            ctx.toast(t("Saved: {name}", { name: _bkName }) + `${weightLabel} — ${_scanInfo}${_roomInfo}${_warnStr}`);
          }
        } catch (e) {
          const _errMsg = (e && e.message) || String(e);
          const _kept = doRelocation ? " " + t("(old data kept)") : "";
          doRelocation = false;
          ctx.toast(t("SAVE FAILED: {name} — {why}", { name: entry.bk.label || entry.bk.key, why: _errMsg }) + _kept, "error");
          console.error("[PadSpan] live timer save failed:", e);
        }
        if (doRelocation) {
          try {
            ctx.state.calibration = await ctx.actions.calibrationGet();
          } catch (_) { /**/ }
          try { await ctx.actions.objectEvict(bkKey); } catch (_) { /**/ }
          if (deviceId && deviceId !== bkKey) {
            try { await ctx.actions.objectEvict(deviceId); } catch (_) { /**/ }
          }
          bs._lastRelocation = {
            key: bkKey,
            label: entry.bk.label || bkKey,
            time: Date.now(),
          };
          _refreshInfo();
          bs._calibRounds[bkKey] = 0;
          bs._relocHistory[bkKey] = [];
          bs._relocSavedIds[bkKey] = [];
        }
      }
      // Mark beacon as live — switches to estimated position rendering
      bs._liveBeaconKeys.add(entry.bk.key);
      // Show green "live" briefly, then remove timer entry
      entry.endTime = 0;
      _refreshTimerRow();
      _refreshSVG();
      setTimeout(() => {
        delete bs._liveTimers[bkId];
        _refreshTimerRow();
        _refreshSVG();
      }, 2500);
    }, 60000);
  }

  // ── Helper: rebuild SVG without losing scroll ─────────────────────────────
  function _refreshSVG() {
    if (bs._dragging) return; // Don't rebuild SVG mid-drag
    const scrollTop = isoDiv.scrollTop, scrollLeft = isoDiv.scrollLeft;
    isoInner.innerHTML = buildBeaconSVG(_getFocusZ(bs.focusIdx));
    isoDiv.scrollTop = scrollTop;
    isoDiv.scrollLeft = scrollLeft;
  }

  // ── Placement banner ──────────────────────────────────────────────────────
  const placeBanner = document.createElement("div");
  placeBanner.style.cssText = "display:none;background:#1a200e;border:2px solid #f59e0b;border-radius:8px;padding:8px 14px;font-size:12px;color:#fef3c7;text-align:center";
  function _refreshPlaceBanner() {
    if (bs.pendingPlace) {
      const nm = bs.pendingPlace.label || bs.pendingPlace.key || t("beacon");
      const say = bs._relocating ? t("on the tilted map to relocate {name}") : t("on the tilted map to mark the current location of {name}");
      placeBanner.innerHTML = `<b style="color:#f59e0b">${_esc(t("Double-click"))}</b> ${_esc(say).replace("{name}", `<b style="color:#5eead4">${_esc(nm)}</b>`)} &nbsp; <span role="button" tabindex="0" style="color:#94a3b8;cursor:pointer;text-decoration:underline" id="_cancelBkPlace">${_esc(t("Cancel"))}</span>`;
      placeBanner.style.display = "block";
      const cancelEl = placeBanner.querySelector("#_cancelBkPlace");
      if (cancelEl) cancelEl.addEventListener("keydown", ctx.helpers.asButton.onkeydown);
      if (cancelEl) cancelEl.addEventListener("click", () => {
        bs.pendingPlace = null;
        bs._relocating = null;
        _refreshPlaceBanner();
        _refreshAvailable();
      });
    } else {
      placeBanner.style.display = "none";
    }
  }
  _refreshPlaceBanner();

  // ── Move beacon between maps ───────────────────────────────────────────
  function _moveBeaconToMap(bk, fromMapId, toMapId) {
    // Remove from source map
    bs.draftBeacons[fromMapId] = (bs.draftBeacons[fromMapId] || []).filter(b => b.id !== bk.id);
    bs.dirtyMaps[fromMapId] = true;
    // Find room centroid on target map, else center
    const toMap = maps_list.find(m => m.id === toMapId);
    const srcObj = (snap?.objects?.list || []).find(o => o.key === bk.key);
    const roomName = srcObj?.room || "";
    const centroid = roomName && toMap ? _roomCentroid(roomName, toMap) : null;
    const nx = centroid ? centroid[0] : 0.5;
    const ny = centroid ? centroid[1] : 0.5;
    // Add to target map
    const moved = { ...bk, x: nx, y: ny };
    if (!bs.draftBeacons[toMapId]) bs.draftBeacons[toMapId] = [];
    bs.draftBeacons[toMapId].push(moved);
    bs.dirtyMaps[toMapId] = true;
    bs.selectedBk = { mapId: toMapId, bkId: moved.id };
    _refreshSVG();
    _refreshInfo();
    _refreshDirtyLabel();
    _refreshBeaconList();
    _refreshAvailable();
  }

  // ── Selected beacon info panel ──────────────────────────────────────────
  const infoCard = document.createElement("div");
  infoCard.style.cssText = "background:#0d1f14;border:1px solid #1b3526;border-radius:8px;padding:10px 14px;font-size:12px;color:#a7f3d0;min-height:24px";
  function _refreshInfo() {
    if (!bs.selectedBk) {
      infoCard.textContent = t("Click a teal diamond to select it, then drag to mark its current location.");
      return;
    }
    const draft = bs.draftBeacons[bs.selectedBk.mapId] || [];
    const bk = draft.find(b => b.id === bs.selectedBk.bkId);
    if (!bk) { infoCard.textContent = t("Beacon not found."); return; }
    const mapObj = maps_list.find(m => m.id === bs.selectedBk.mapId);
    const detectedRoom = mapObj ? _detectRoom(bk.x, bk.y, mapObj) : "";
    const obj = (snap?.objects?.list || []).find(o => o.key === bk.key);
    const lastRssi = obj?.rssi != null ? `${obj.rssi} dBm` : "\u2014";
    infoCard.innerHTML = "";
    const infoLine = document.createElement("div");
    infoLine.style.cssText = "display:flex;align-items:center;gap:0;flex-wrap:wrap";
    const _bkFloor = (() => { const fid = mapObj?.floor_id || "main"; const f = (ctx.state.model?.floors||[]).find(f2=>f2.id===fid); return f ? f.name : fid; })();
    const _bkFab = (ctx.state.model?.beacon_positions_m || {})[bk.key];
    const _bkPos = _bkFab ? `${_bkFab.x_m?.toFixed(1)}m, ${_bkFab.y_m?.toFixed(1)}m` : `${(bk.x*100).toFixed(1)}%, ${(bk.y*100).toFixed(1)}%`;
    const _bkRoom = _bkFab?.room || detectedRoom;
    const lines = [
      `<b style="color:#5eead4">${_esc(bk.label || bk.key)}</b>`,
      _esc(t("Floor: {floor}", { floor: _bkFloor })),
      _esc(t("Room: {room}", { room: _bkRoom || "\u2014" })),
      _esc(t("Position: {pos}", { pos: _bkPos })),
      `RSSI: ${_esc(lastRssi)}`,
      _esc(t("Kind: {kind}", { kind: bk.kind || "ble" })),
    ];
    infoLine.innerHTML = `<span>${lines.join(" &nbsp;\u00b7&nbsp; ")}</span>`;
    const posHelp = document.createElement("button");
    posHelp.style.cssText = "background:none;border:1px solid #4a6052;color:#94a3b8;cursor:pointer;font-size:11px;font-weight:700;width:18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;margin-left:6px;padding:0;flex-shrink:0;line-height:1";
    posHelp.textContent = "?";
    posHelp.title = t("What do these percentages mean?");
    posHelp.addEventListener("click", (ev) => {
      ev.stopPropagation();
      _showPosHelp(ctx);
    });
    infoLine.appendChild(posHelp);
    infoCard.appendChild(infoLine);
    // Server estimate row (helps user see if calibration is converging)
    const isLive = bs._liveBeaconKeys.has(bk.key);
    if (isLive && obj) {
      const srvParts = [];
      if (typeof obj.x_frac === "number" && typeof obj.y_frac === "number") {
        srvParts.push(`x ${(obj.x_frac * 100).toFixed(1)}%, y ${(obj.y_frac * 100).toFixed(1)}%`);

        if (PL.placedLine(obj).text) srvParts.push(PL.placedLine(obj).text);
        if (obj.room) srvParts.push(`room: ${obj.room}`);
      }
      if (srvParts.length) {
        const srvLine = document.createElement("div");
        srvLine.style.cssText = "font-size:11px;color:#f59e0b;margin-top:4px";
        srvLine.textContent = t("Server estimate: {what}", { what: srvParts.join(" · ") });
        infoCard.appendChild(srvLine);
      }
    }
    // Move-to-map control
    const otherMaps = maps_list.filter(m => m.id !== bs.selectedBk.mapId);
    if (otherMaps.length) {
      const moveRow = document.createElement("div");
      moveRow.style.cssText = "margin-top:8px;display:flex;align-items:center;gap:8px";
      const moveLbl = document.createElement("span");
      moveLbl.style.cssText = "font-size:11px;color:#94a3b8";
      moveLbl.textContent = t("Move to:");
      moveRow.appendChild(moveLbl);
      const moveSel = document.createElement("select");
      moveSel.style.cssText = "font-size:11px;padding:2px 6px;border-radius:4px;background:#071008;color:#a7f3d0;border:1px solid #2d6a4f";
      const defOpt = document.createElement("option");
      defOpt.value = ""; defOpt.textContent = t("— select map —");
      moveSel.appendChild(defOpt);
      for (const m of otherMaps) {
        const fl = ctx.state.model?.floors || [];
        const floorObj = fl.find(f => f.level === (m.stack?.z_level ?? 0));
        const floorName = floorObj ? (floorObj.name || `L${m.stack?.z_level ?? 0}`) : "";
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = `${m.name || m.id}${floorName ? ` (${floorName})` : ""}`;
        moveSel.appendChild(opt);
      }
      moveSel.addEventListener("change", () => {
        if (!moveSel.value) return;
        _moveBeaconToMap(bk, bs.selectedBk.mapId, moveSel.value);
      });
      moveRow.appendChild(moveSel);
      infoCard.appendChild(moveRow);
    }
    // Hard relocation warning banner
    if (bs._lastRelocation && bs._lastRelocation.key === bk.key) {
      const elapsed = Date.now() - bs._lastRelocation.time;
      if (elapsed < 300000) {  // show for 5 minutes
        const relocBanner = document.createElement("div");
        relocBanner.style.cssText = "margin-top:8px;background:#3b1219;border:2px solid #f87171;border-radius:8px;padding:8px 12px;font-size:12px;color:#fecaca";
        const ago = elapsed < 60000 ? t("just now") : t("{n}m ago", { n: Math.floor(elapsed / 60000) });
        relocBanner.innerHTML = `<b style="color:#f87171">${_esc(t("HARD RELOCATION"))}</b> &mdash; ${_esc(t("The earlier Beacon Tune points for {name} were deleted ({ago}); points collected by carrying it were kept. The new position is locked at 5.0× weight. If the beacon still appears in the wrong location, wait 10–15 seconds for the server to recalculate.", { ago })).replace("{name}", `<b style="color:#5eead4">${_esc(bs._lastRelocation.label)}</b>`)}`;
        infoCard.appendChild(relocBanner);
      }
    }
    // Delete button — remove this beacon from the map
    const delRow = document.createElement("div");
    delRow.style.cssText = "margin-top:8px;display:flex;align-items:center;gap:8px";
    const delBtn = document.createElement("button");
    delBtn.className = "btn";
    delBtn.style.cssText = "font-size:11px;padding:3px 10px;background:#3b1219;border-color:#f87171;color:#f87171";
    delBtn.textContent = t("Delete");
    delBtn.title = t("Remove this beacon from the map");
    delBtn.addEventListener("click", async () => {
      const mapId = bs.selectedBk.mapId;
      const bkId = bs.selectedBk.bkId;
      // Stop any running timer for this beacon
      if (bs._liveTimers[bkId]) {
        const old = bs._liveTimers[bkId];
        if (old.timer) clearTimeout(old.timer);
        if (old.pollTimer) clearTimeout(old.pollTimer);
        delete bs._liveTimers[bkId];
      }
      const removedBk = (bs.draftBeacons[mapId] || []).find(b => b.id === bkId);
      if (removedBk) bs._liveBeaconKeys.delete(removedBk.key);
      // Remove from draft
      bs.draftBeacons[mapId] = (bs.draftBeacons[mapId] || []).filter(b => b.id !== bkId);
      bs.selectedBk = null;
      // Auto-save to backend
      const origMap = maps_list.find(m => m.id === mapId);
      if (origMap) {
        try {
          // Un-pin from the fabric first — a batch save never deletes.
          if (removedBk && removedBk.key) {
            await _unpinBeacon(ctx, removedBk.key);
            // No longer an existing pin: placed again, it is judged as new.
            if (ctx.state.model && ctx.state.model.beacon_positions_m) delete ctx.state.model.beacon_positions_m[removedBk.key];
          }
          bs.dirtyMaps[mapId] = false;
        } catch (e) { console.warn("[PadSpan] delete beacon save failed:", e); }
      }
      _refreshSVG();
      _refreshInfo();
      _refreshDirtyLabel();
      _refreshBeaconList();
      _refreshAvailable();
      _refreshTimerRow();
    });
    delRow.appendChild(delBtn);
    const delHint = document.createElement("span");
    delHint.style.cssText = "font-size:11px;color:#94a3b8";
    delHint.textContent = t("Remove this beacon placement from the map");
    delRow.appendChild(delHint);
    infoCard.appendChild(delRow);
  }
  _refreshInfo();

  // ── Available beacons (tracked objects from snapshot) ──────────────────
  // Only show objects with actual BLE radio presence (not entity-only trackers or Bermuda sensors).
  // An object is "BLE-capable" if it has kind ble/private_ble/ibeacon, or is an entity with an address.
  if (!bs._hiddenObjKeys) bs._hiddenObjKeys = new Set();
  // Dedup object list: same physical device may appear as ibeacon + private_ble + entity.
  // Keep highest-priority kind (ibeacon > private_ble > ble > entity).
  const _kindPri2 = { ibeacon: 0, private_ble: 1, ble: 2, entity: 3 };
  const _calIsScanner = ctx.helpers.isScanner;
  const _rawTracked = (snap?.objects?.list || [])
    .filter(o => !_calIsScanner(o))
    .filter(o => o.user_label || o.identified || _isFollowed(o))
    .sort((a, b) => (_kindPri2[a.kind] ?? 9) - (_kindPri2[b.kind] ?? 9));
  const _dedupAddrs2 = new Set();
  const _dedupKeys2 = new Set();
  const _dedupLabels2 = new Set();
  const _allTracked = _rawTracked.filter(o => {
    const k = (o.key||"").toUpperCase();
    if (_dedupKeys2.has(k)) return false;
    // Check addresses
    const addrs = [];
    for (const a of (o.all_addresses || [])) if (a) addrs.push(String(a).toUpperCase());
    if (o.address) addrs.push(String(o.address).toUpperCase());
    if (o.canonical_id) addrs.push(String(o.canonical_id).toUpperCase());
    if (addrs.some(a => _dedupAddrs2.has(a))) return false;
    // Same user_label = same physical device (prevents entity + iBeacon dupes)
    const ul = (o.user_label || "").toUpperCase();
    if (ul && _dedupLabels2.has(ul)) return false;
    _dedupKeys2.add(k);
    for (const a of addrs) _dedupAddrs2.add(a);
    if (ul) _dedupLabels2.add(ul);
    return true;
  });
  const _hasBlePresence = (o) => {
    // Must have BLE advertisements to be useful for calibration
    if (o.kind === "ble" || o.kind === "private_ble" || o.kind === "ibeacon") return true;
    // Entity with a resolved BLE address
    if (o.kind === "entity" && o.address) return true;
    return false;
  };
  const _trackedObjects = _allTracked.filter(o => _hasBlePresence(o) && !bs._hiddenObjKeys.has(o.key));
  const _hiddenCount = _allTracked.filter(o => bs._hiddenObjKeys.has(o.key)).length;
  const _entityOnlyCount = _allTracked.filter(o => !_hasBlePresence(o)).length;
  const availCard = document.createElement("div");
  availCard.className = "card";
  function _refreshAvailable() {
    availCard.innerHTML = "";
    // Recompute with latest hidden set
    const visibleObjs = _allTracked.filter(o => _hasBlePresence(o) && !bs._hiddenObjKeys.has(o.key));
    const hiddenN = _allTracked.filter(o => bs._hiddenObjKeys.has(o.key)).length;
    const entityOnlyN = _allTracked.filter(o => !_hasBlePresence(o)).length;
    const filteredN = hiddenN + entityOnlyN;

    // Header row
    const hdrRow = document.createElement("div");
    hdrRow.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:4px";
    const hdr0 = document.createElement("div");
    hdr0.style.cssText = "font-weight:700;font-size:13px;flex:1;color:#f59e0b";
    hdr0.textContent = t("BLE Objects for Calibration ({n})", { n: visibleObjs.length });
    hdrRow.appendChild(hdr0);
    if (filteredN > 0) {
      const filterNote = document.createElement("span");
      filterNote.style.cssText = "font-size:10px;color:#64748b";
      const parts = [];
      if (entityOnlyN) parts.push(t("{n} entity-only", { n: entityOnlyN }));
      if (hiddenN) parts.push(t("{n} hidden", { n: hiddenN }));
      filterNote.textContent = t("{what} filtered", { what: parts.join(", ") });
      hdrRow.appendChild(filterNote);
    }
    if (hiddenN > 0) {
      const showAllBtn = document.createElement("button");
      showAllBtn.className = "btn inline";
      showAllBtn.style.cssText = "font-size:10px;padding:1px 6px";
      showAllBtn.textContent = t("Show hidden");
      showAllBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        bs._hiddenObjKeys.clear();
        _refreshAvailable();
      });
      hdrRow.appendChild(showAllBtn);
    }
    availCard.appendChild(hdrRow);

    if (!visibleObjs.length) {
      const msg = document.createElement("div");
      msg.style.cssText = "font-size:12px;color:#94a3b8";
      msg.textContent = t("No BLE objects available. Name them in Devices → By Room or follow them on Follow.");
      availCard.appendChild(msg);
      return;
    }

    const hint0 = document.createElement("div");
    hint0.style.cssText = "font-size:11px;color:#94a3b8;margin-bottom:8px";
    hint0.textContent = t("Click to select for placement, then double-click on the tilted map. Hide irrelevant objects with ×.");
    availCard.appendChild(hint0);

    // Build lookup: which objects are already pinned
    const pinnedKeys = new Set();
    for (const recs of Object.values(bs.draftBeacons)) {
      for (const bk of recs) { if (bk.key) pinnedKeys.add(bk.key); }
    }

    for (const obj of visibleObjs) {
      const isPinned = pinnedKeys.has(obj.key);
      const isPending = bs.pendingPlace && bs.pendingPlace.key === obj.key;
      const row = document.createElement("div");
      row.style.cssText = `display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:6px;cursor:pointer;transition:background 0.15s;${isPending ? "background:#1a200e;border:1px solid #f59e0b;" : ""}`;
      row.addEventListener("mouseenter", () => { if (!isPending) row.style.background = "#0d2818"; });
      row.addEventListener("mouseleave", () => { if (!isPending) row.style.background = ""; });

      // Icon
      const icon = document.createElement("div");
      if (isPinned) {
        icon.style.cssText = "width:10px;height:10px;background:#5eead4;transform:rotate(45deg);border-radius:2px;flex-shrink:0";
      } else {
        icon.style.cssText = "width:10px;height:10px;border:2px solid #94a3b8;transform:rotate(45deg);border-radius:2px;flex-shrink:0;background:transparent";
      }
      row.appendChild(icon);

      // Name + kind
      const nameCol = document.createElement("div");
      nameCol.style.cssText = "flex:1;min-width:0;display:flex;flex-direction:column;gap:1px";
      const nameEl = document.createElement("span");
      nameEl.style.cssText = `font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:${isPinned ? "#d1d5db" : "#e2e8f0"};${isPinned ? "" : "font-weight:600"}`;
      nameEl.textContent = pickName(obj, obj.key);
      nameCol.appendChild(nameEl);
      // Detail line: kind + RSSI + room
      const detailParts = [];
      const kindLabel = obj.kind === "ibeacon" ? "iBeacon" : obj.kind === "private_ble" ? "Private BLE" : obj.kind === "entity" ? "Entity+BLE" : "BLE";
      detailParts.push(kindLabel);
      const nSrc = (obj.sources || []).length;
      if (obj.rssi != null) detailParts.push(`${obj.rssi} dBm`);
      if (obj.room) detailParts.push(obj.room);
      if (obj.sources?.length) detailParts.push(tn(nSrc, "1 radio", "{n} radios"));
      if (obj.age_s != null) detailParts.push(t("{n}s ago", { n: Math.round(obj.age_s) }));
      const detailEl = document.createElement("span");
      detailEl.style.cssText = "font-size:10px;color:#64748b;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
      detailEl.textContent = detailParts.join(" \u00b7 ");
      nameCol.appendChild(detailEl);
      row.appendChild(nameCol);

      // Status badge
      if (isPinned) {
        const tag = document.createElement("span");
        tag.style.cssText = "font-size:10px;color:#5eead4;background:#5eead418;padding:1px 6px;border-radius:4px;white-space:nowrap";
        tag.textContent = t("Placed");
        row.appendChild(tag);
        // Relocate button — re-place at a new position via double-click
        const relocBtn = document.createElement("button");
        relocBtn.className = "btn inline";
        relocBtn.style.cssText = "font-size:10px;padding:1px 6px;color:#f59e0b;border-color:#92400e;flex-shrink:0";
        relocBtn.textContent = t("Relocate");
        relocBtn.title = t("Move this beacon to a new spot and re-calibrate");
        relocBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          // Find the draft beacon entry for this object
          let foundBk = null, foundMapId = null;
          for (const [mid, bks] of Object.entries(bs.draftBeacons)) {
            const bk = bks.find(b => b.key === obj.key);
            if (bk) { foundBk = bk; foundMapId = mid; break; }
          }
          if (!foundBk) return;
          // Set relocating state so _placeBeaconOnMap removes the old entry
          bs._relocating = { bkId: foundBk.id, mapId: foundMapId };
          // Enter pending-place mode (same as clicking an unplaced beacon)
          bs.pendingPlace = { key: obj.key, label: obj.user_label || obj.name || "", kind: obj.kind || "ble" };
          _refreshAvailable();
          _refreshPlaceBanner();
        });
        row.appendChild(relocBtn);
      } else {
        const tag = document.createElement("span");
        tag.style.cssText = `font-size:10px;padding:1px 6px;border-radius:4px;white-space:nowrap;${isPending ? "color:#fbbf24;background:#fbbf2418;font-weight:600" : "color:#94a3b8;background:#94a3b818"}`;
        tag.textContent = isPending ? t("Double-click map…") : t("Not placed");
        row.appendChild(tag);
      }

      // Detail button — opens the object detail modal (rename, delete, etc.)
      const detailBtn = document.createElement("button");
      detailBtn.className = "btn inline";
      detailBtn.style.cssText = "font-size:10px;padding:1px 6px;color:#94a3b8;border-color:#94a3b840;flex-shrink:0";
      detailBtn.textContent = t("Details");
      detailBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        ctx.actions.showObjectDetail(obj);
      });
      row.appendChild(detailBtn);

      // Hide button (only for non-pinned)
      if (!isPinned) {
        const hideBtn = document.createElement("button");
        hideBtn.style.cssText = "background:none;border:none;color:#64748b;cursor:pointer;font-size:14px;padding:0 4px;line-height:1;flex-shrink:0";
        hideBtn.textContent = "\u00d7";
        hideBtn.title = t("Hide from this list");
        hideBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          bs._hiddenObjKeys.add(obj.key);
          _refreshAvailable();
        });
        row.appendChild(hideBtn);
      }

      if (isPinned) {
        // Pinned: click row to open details
        row.addEventListener("click", () => {
          ctx.actions.showObjectDetail(obj);
        });
      } else {
        // Not pinned: click row to enter placement mode
        row.addEventListener("click", () => {
          bs.pendingPlace = { key: obj.key, label: obj.user_label || obj.name || "", kind: obj.kind || "ble" };
          _refreshAvailable();
          _refreshPlaceBanner();
        });
      }

      availCard.appendChild(row);
    }
  }
  _refreshAvailable();

  // ── Pinned beacons list ───────────────────────────────────────────────
  const beaconListCard = document.createElement("div");
  beaconListCard.className = "card";
  function _refreshBeaconList() {
    beaconListCard.innerHTML = "";
    // Gather all beacons across all maps
    let totalCount = 0;
    const allEntries = [];
    for (const m of sorted) {
      const bks = bs.draftBeacons[m.id] || [];
      for (const bk of bks) {
        allEntries.push({ bk, map: m });
        totalCount++;
      }
    }
    if (!totalCount) {
      beaconListCard.style.display = "none";
      return;
    }
    beaconListCard.style.display = "";
    const hdr = document.createElement("div");
    hdr.style.cssText = "font-weight:700;font-size:13px;margin-bottom:8px";
    hdr.textContent = t("Placed Beacons ({n})", { n: totalCount });
    beaconListCard.appendChild(hdr);

    const snap2 = (ctx.state.live && ctx.state.live.snapshot) || null;
    for (const { bk, map } of allEntries) {
      const isSel = bs.selectedBk && bs.selectedBk.mapId === map.id && bs.selectedBk.bkId === bk.id;
      const obj = (snap2?.objects?.list || []).find(o => o.key === bk.key);
      const detectedRoom = map ? _detectRoom(bk.x, bk.y, map) : "";
      const isLive = bs._liveBeaconKeys.has(bk.key);
      const timerEntry = bs._liveTimers[bk.id];
      const isTimerActive = timerEntry && timerEntry.endTime > Date.now();
      const calRounds = bs._calibRounds[bk.key] || 0;

      // Per-radio RSSI data
      const addr = obj?.address || obj?.canonical_id || bk.key || "";
      const beaconAds = addr ? _findBeaconAds(snap2, addr) : { myAds: [], perRadio: {}, targetAddr: "" };
      const radioEntries = Object.entries(beaconAds.perRadio).sort((a, b) => (b[1].rssi || -200) - (a[1].rssi || -200));

      const row = document.createElement("div");
      row.style.cssText = `display:flex;gap:10px;padding:8px 10px;border-radius:8px;cursor:pointer;border:1px solid ${isSel ? "#5eead4" : "transparent"};${isSel ? "background:#0d2818;" : ""}`;
      row.addEventListener("mouseenter", () => { if (!isSel) row.style.background = "#0a1a12"; });
      row.addEventListener("mouseleave", () => { if (!isSel) row.style.background = ""; });

      // Left column: icon + name + actions (compact)
      const leftCol = document.createElement("div");
      leftCol.style.cssText = "flex:0 0 auto;min-width:100px;max-width:160px;display:flex;flex-direction:column;gap:4px";

      // Name row with diamond icon
      const nameRow = document.createElement("div");
      nameRow.style.cssText = "display:flex;align-items:center;gap:6px";
      const icon = document.createElement("div");
      const fillC = isLive && !isTimerActive ? "#52b788" : "#5eead4";
      icon.style.cssText = `width:10px;height:10px;background:${fillC};transform:rotate(45deg);border-radius:2px;flex-shrink:0`;
      nameRow.appendChild(icon);
      const nameEl = document.createElement("span");
      nameEl.style.cssText = "font-size:12px;font-weight:600;color:#e2e8f0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
      nameEl.textContent = obj ? pickName(obj, bk.key) : (bk.label || bk.key);
      nameEl.title = obj ? pickName(obj, bk.key) : (bk.label || bk.key);
      nameRow.appendChild(nameEl);
      leftCol.appendChild(nameRow);

      // Map name (small)
      const mapLbl = document.createElement("div");
      mapLbl.style.cssText = "font-size:10px;color:#94a3b8;padding-left:16px";
      mapLbl.textContent = map.name || map.id;
      leftCol.appendChild(mapLbl);

      // Pinned only when ticked (tune_save_plan.js tuneBeaconWrites): placing or
      // dragging a beacon never pins it. A beacon already pinned says so.
      const pinnedNow = !!(((ctx.state.model && ctx.state.model.beacon_positions_m) || {})[bk.key]);
      if (pinnedNow) {
        const pinNote = document.createElement("div");
        pinNote.style.cssText = "font-size:10px;color:#5eead4;padding-left:16px";
        pinNote.textContent = t("Pinned: it never moves");
        leftCol.appendChild(pinNote);
      } else if (bk.key && !bk._tracked) {
        const pinLab = document.createElement("label");
        pinLab.style.cssText = "display:flex;align-items:center;gap:4px;font-size:10px;color:#cbd5e1;padding-left:16px;cursor:pointer";
        pinLab.title = t("A pinned beacon keeps this room. Pin only a beacon that never moves.");
        const pinCb = document.createElement("input");
        pinCb.type = "checkbox";
        pinCb.checked = bk._pin === true;
        pinCb.setAttribute("data-beacon-pin", bk.key);
        pinLab.addEventListener("click", (e) => e.stopPropagation());
        pinCb.addEventListener("change", () => {
          bk._pin = pinCb.checked;
          bs.dirtyMaps[map.id] = true;
          _refreshDirtyLabel();
        });
        pinLab.appendChild(pinCb);
        pinLab.appendChild(document.createTextNode(t("Pin here: it never moves")));
        leftCol.appendChild(pinLab);
      }

      // Actions row
      const actRow = document.createElement("div");
      actRow.style.cssText = "display:flex;gap:4px;padding-left:16px;flex-wrap:wrap";
      const rmBtn = document.createElement("button");
      rmBtn.className = "btn inline";
      rmBtn.style.cssText = "font-size:10px;padding:1px 6px;color:#f87171;border-color:#7f1d1d";
      rmBtn.textContent = t("Remove");
      rmBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        bs.draftBeacons[map.id] = (bs.draftBeacons[map.id] || []).filter(b => b.id !== bk.id);
        bs.dirtyMaps[map.id] = true;
        if (bs.selectedBk?.bkId === bk.id) bs.selectedBk = null;
        // Auto-save removal so coordinator state gets cleaned immediately
        try {
          const origMap = maps_list.find(m => m.id === map.id);
          if (origMap) {
            // Un-pin from the fabric first — a batch save never deletes.
            if (bk.key) await _unpinBeacon(ctx, bk.key);
            // No longer an existing pin: placed again, it is judged as new.
            if (bk.key && ctx.state.model && ctx.state.model.beacon_positions_m) delete ctx.state.model.beacon_positions_m[bk.key];
            bs.dirtyMaps[map.id] = false;
          }
        } catch(_) {}
        _refreshSVG();
        _refreshInfo();
        _refreshDirtyLabel();
        _refreshBeaconList();
        _refreshAvailable();
      });
      actRow.appendChild(rmBtn);
      // Compact move dropdown
      const otherMaps2 = maps_list.filter(m => m.id !== map.id);
      if (otherMaps2.length) {
        const moveSel2 = document.createElement("select");
        moveSel2.style.cssText = "font-size:10px;padding:1px 4px;border-radius:4px;background:#071008;color:#60a5fa;border:1px solid #2d4a6f;cursor:pointer;max-width:70px";
        const def2 = document.createElement("option");
        def2.value = ""; def2.textContent = t("Move…");
        moveSel2.appendChild(def2);
        for (const m2 of otherMaps2) {
          const o2 = document.createElement("option");
          o2.value = m2.id;
          o2.textContent = m2.name || m2.id;
          moveSel2.appendChild(o2);
        }
        moveSel2.addEventListener("click", (ev) => ev.stopPropagation());
        moveSel2.addEventListener("change", (ev) => {
          ev.stopPropagation();
          if (!moveSel2.value) return;
          _moveBeaconToMap(bk, map.id, moveSel2.value);
        });
        actRow.appendChild(moveSel2);
      }
      // Purge all calibration data for this beacon
      const purgeBtn = document.createElement("button");
      purgeBtn.className = "btn inline";
      purgeBtn.style.cssText = "font-size:10px;padding:1px 6px;color:#f87171;border-color:#7f1d1d";
      purgeBtn.textContent = t("Purge Data");
      purgeBtn.title = t("Delete all calibration data points for this beacon");
      purgeBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const bkLabel = obj?.user_label || obj?.name || bk.label || bk.key;
        if (!confirm(t("Delete ALL calibration data for \"{name}\"?", { name: bkLabel }) + "\n\n" + t("This removes every data point collected for this beacon across all maps. The beacon marker stays on the map — only the RSSI training data is erased.") + "\n\n" + t("This cannot be undone."))) return;
        purgeBtn.disabled = true;
        purgeBtn.textContent = t("Purging...");
        try {
          const calData = await ctx.actions.calibrationGet();
          const allPts = calData?.points || [];
          const deviceId = (obj?.address || obj?.canonical_id || bk.key || "").toUpperCase();
          const myLabel = (bk.label || "").toUpperCase();
          const myKey = (bk.key || "").toUpperCase();
          let purged = 0;
          for (const pt of allPts) {
            const ptDev = (pt.device_id || "").toUpperCase();
            const ptLbl = (pt.label || "").toUpperCase();
            const isMatch =
              (ptDev && deviceId && ptDev === deviceId) ||
              (ptDev && myKey && ptDev === myKey) ||
              (ptLbl && myLabel && ptLbl === myLabel) ||
              (ptLbl && myKey && ptLbl === myKey);
            if (!isMatch) continue;
            try {
              await ctx.actions.calibrationDeletePoint(pt.id);
              purged++;
            } catch (_) { /**/ }
          }
          ctx.toast(tn(purged, "Purged 1 calibration point for {name}", "Purged {n} calibration points for {name}", { name: bkLabel }));
          // Refresh calibration data
          try { ctx.state.calibration = await ctx.actions.calibrationGet(); } catch(_) {}
          purgeBtn.textContent = t("{n} purged", { n: purged });
          purgeBtn.style.color = "#52b788";
          bs._calibRounds[bk.key] = 0;
        } catch (e) {
          purgeBtn.textContent = t("Error");
          purgeBtn.disabled = false;
          ctx.toast(t("Purge failed: {why}", { why: ctx.helpers.errorText(e) }), true);
        }
      });
      actRow.appendChild(purgeBtn);
      leftCol.appendChild(actRow);
      row.appendChild(leftCol);

      // Right column: detailed info (takes most space)
      const rightCol = document.createElement("div");
      rightCol.style.cssText = "flex:1;min-width:0;display:flex;flex-direction:column;gap:3px";

      // Status badges row
      const badgeRow = document.createElement("div");
      badgeRow.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;align-items:center";
      // Kind badge
      const kindBadge = document.createElement("span");
      const kindLabel = bk.kind === "ibeacon" ? "iBeacon" : bk.kind === "private_ble" ? "Private BLE" : "BLE";
      const kindColor = bk.kind === "ibeacon" ? "#c4b5fd" : bk.kind === "private_ble" ? "#7dd3fc" : "#5eead4";
      kindBadge.style.cssText = `font-size:10px;padding:1px 6px;border-radius:3px;background:${kindColor}18;color:${kindColor};border:1px solid ${kindColor}40`;
      kindBadge.textContent = kindLabel;
      badgeRow.appendChild(kindBadge);
      // Room badge
      const roomName = obj?.room || detectedRoom || "";
      if (roomName) {
        const roomBadge = document.createElement("span");
        const rc = roomColorFn(roomName);
        roomBadge.style.cssText = `font-size:10px;padding:1px 6px;border-radius:3px;background:${ctx.helpers.roomColorAlpha(rc, "18")};color:${rc};border:1px solid ${ctx.helpers.roomColorAlpha(rc, "40")}`;
        roomBadge.textContent = roomName;
        badgeRow.appendChild(roomBadge);
      }
      // Live / Timer badge
      if (isTimerActive) {
        const rem = Math.max(0, Math.ceil((timerEntry.endTime - Date.now()) / 1000));
        const tmBadge = document.createElement("span");
        tmBadge.style.cssText = "font-size:10px;padding:1px 6px;border-radius:3px;background:#f59e0b18;color:#f59e0b;border:1px solid #f59e0b40;font-weight:600";
        tmBadge.textContent = t("Calibrating {s}s", { s: rem });
        badgeRow.appendChild(tmBadge);
      } else if (isLive) {
        const liveBadge = document.createElement("span");
        liveBadge.style.cssText = "font-size:10px;padding:1px 6px;border-radius:3px;background:#52b78818;color:#52b788;border:1px solid #52b78840;font-weight:600";
        liveBadge.textContent = t("LIVE");
        badgeRow.appendChild(liveBadge);
      }
      // Cal rounds badge
      if (calRounds > 0) {
        const calBadge = document.createElement("span");
        calBadge.style.cssText = "font-size:10px;padding:1px 6px;border-radius:3px;background:#60a5fa18;color:#60a5fa;border:1px solid #60a5fa40";
        calBadge.textContent = tn(calRounds, "1 cal round", "{n} cal rounds");
        badgeRow.appendChild(calBadge);
      }
      rightCol.appendChild(badgeRow);

      // Detail metrics row
      const metricsRow = document.createElement("div");
      metricsRow.style.cssText = "display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:#94a3b8";
      const addMetric = (label, value, color) => {
        const m = document.createElement("span");
        m.style.cssText = "white-space:nowrap";
        m.innerHTML = `<span style="color:#64748b">${label}</span> <span style="color:${color || "#d1d5db"}">${_esc(String(value))}</span>`;
        metricsRow.appendChild(m);
      };
      // Position metric with help button
      const posMetric = document.createElement("span");
      posMetric.style.cssText = "white-space:nowrap;display:inline-flex;align-items:center;gap:3px";
      posMetric.innerHTML = `<span style="color:#64748b">${_esc(t("Pos:"))}</span> <span style="color:#d1d5db">${_esc(`${(bk.x*100).toFixed(1)}%, ${(bk.y*100).toFixed(1)}%`)}</span>`;
      const posHelp2 = document.createElement("button");
      posHelp2.style.cssText = "background:none;border:1px solid #4a6052;color:#94a3b8;cursor:pointer;font-size:10px;font-weight:700;width:14px;height:14px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;padding:0;flex-shrink:0;line-height:1";
      posHelp2.textContent = "?";
      posHelp2.title = t("What do these percentages mean?");
      posHelp2.addEventListener("click", (ev) => { ev.stopPropagation(); _showPosHelp(ctx); });
      posMetric.appendChild(posHelp2);
      metricsRow.appendChild(posMetric);
      if (obj?.rssi != null) addMetric(t("RSSI:"), `${obj.rssi} dBm`, obj.rssi > -70 ? "#52b788" : obj.rssi > -85 ? "#f59e0b" : "#f87171");
      if (obj?.age_s != null) addMetric(t("Seen:"), t("{n}s ago", { n: Math.round(obj.age_s) }), obj.age_s < 30 ? "#52b788" : obj.age_s < 120 ? "#f59e0b" : "#f87171");
      if (obj && PL.placedLine(obj).text) addMetric(t("Spot:"), PL.placedWord(obj).text, PL.placedWord(obj).colour);
      if (obj?.sources?.length) addMetric(t("Radios:"), String(obj.sources.length));
      rightCol.appendChild(metricsRow);

      // Per-radio RSSI breakdown (compact)
      if (radioEntries.length) {
        const radioRow = document.createElement("div");
        radioRow.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;font-size:10px";
        for (const [src, info] of radioEntries.slice(0, 6)) {
          const chip = document.createElement("span");
          const rssiColor = (info.rssi || -200) > -70 ? "#52b788" : (info.rssi || -200) > -85 ? "#f59e0b" : "#f87171";
          const shortName = (_rxShown(ctx, src, info.name) || "?").substring(0, 10);
          chip.style.cssText = `padding:1px 6px;border-radius:3px;background:#0a1a12;border:1px solid #1b3526;color:#d1d5db;white-space:nowrap`;
          chip.innerHTML = `${_esc(shortName)} <span style="color:${rssiColor};font-weight:600">${_esc(String(info.rssi ?? "?"))}</span>`;
          if (info.age_s != null) chip.innerHTML += ` <span style="color:#64748b">${Math.round(info.age_s)}s</span>`;
          radioRow.appendChild(chip);
        }
        if (radioEntries.length > 6) {
          const more = document.createElement("span");
          more.style.cssText = "color:#64748b;font-size:10px;padding:1px 4px";
          more.textContent = t("+{n} more", { n: radioEntries.length - 6 });
          radioRow.appendChild(more);
        }
        rightCol.appendChild(radioRow);
      } else {
        const noRadio = document.createElement("div");
        noRadio.style.cssText = "font-size:10px;color:#64748b;font-style:italic";
        noRadio.textContent = t("No radio data available");
        rightCol.appendChild(noRadio);
      }

      row.appendChild(rightCol);

      row.addEventListener("click", () => {
        bs.selectedBk = { mapId: map.id, bkId: bk.id };
        _refreshSVG();
        _refreshInfo();
        _refreshBeaconList();
      });
      beaconListCard.appendChild(row);
    }
  }
  _refreshBeaconList();

  // ── Calibration Guide — guided calibration at optimal positions ──────────
  const guideCard = document.createElement("div");
  guideCard.className = "card";
  guideCard.style.cssText = "border-color:#3b82f6;background:rgba(59,130,246,.06)";

  // Compute best next calibration position for a given beacon
  // Prefers spots that: (1) lack calibration data, (2) overlap multiple radios,
  // (3) are inside room polygons, (4) haven't been skipped
  function _computeBestTarget(bkKey) {
    // Use fresh calibration data (ctx.state.calibration) instead of the
    // stale closure `calData` — otherwise the just-saved point is missing
    // and the algorithm picks the same spot again.
    const _fresh = ctx.state.calibration || calData || { points: [] };
    const calPts = (_fresh.points || []).filter(p => !bkKey || p.device_id === bkKey || p.label === bkKey);
    const allPts = _fresh.points || [];
    const GRID = 12;
    let bestScore = -1, bestTarget = null;

    for (const m of sorted) {
      const rooms = m.room_bounds || {};
      if (!Object.keys(rooms).length) continue;
      const rxList = m.receivers || [];
      const mapPts = allPts.filter(p => p.map_id === m.id);
      const bkPts = calPts.filter(p => p.map_id === m.id);

      for (let gy = 0; gy < GRID; gy++) {
        for (let gx = 0; gx < GRID; gx++) {
          const x = (gx + 0.5) / GRID;
          const y = (gy + 0.5) / GRID;

          // Must be inside a room polygon
          let inRoom = "";
          for (const [room, b] of Object.entries(rooms)) {
            if (b.type === "poly" && _pointInPoly(x, y, b.points || [])) { inRoom = room; break; }
          }
          if (!inRoom) continue;

          // Skip if user already skipped this spot
          const isSkipped = bs._guideSkipped.some(s =>
            s.mapId === m.id && Math.abs(s.x - x) < 1 / GRID && Math.abs(s.y - y) < 1 / GRID
          );
          if (isSkipped) continue;

          // Score: distance from nearest existing cal point (farther = better)
          let minDistAll = 1.0;
          for (const p of mapPts) {
            const d = Math.hypot(p.x_frac - x, p.y_frac - y);
            if (d < minDistAll) minDistAll = d;
          }
          // Skip positions that already have a calibration point very close
          // (within half a grid cell). This prevents the guide from suggesting
          // the same spot repeatedly when radio overlap score is high.
          if (minDistAll < 0.5 / GRID) continue;

          // Extra bonus for distance from this beacon's own points
          let minDistBk = 1.0;
          for (const p of bkPts) {
            const d = Math.hypot(p.x_frac - x, p.y_frac - y);
            if (d < minDistBk) minDistBk = d;
          }

          // Radio overlap: count receivers within range (~0.35 map units)
          let radioCount = 0;
          for (const r of rxList) {
            const d = Math.hypot((r.x || 0) - x, (r.y || 0) - y);
            if (d < 0.4) radioCount++;
          }
          // Bonus for 2+ radios, but distance from existing points is dominant
          const radioScore = radioCount >= 2 ? 1.0 + radioCount * 0.3 : radioCount * 0.2;

          const score = minDistAll * 3.0 + minDistBk * 2.0 + radioScore;
          if (score > bestScore) {
            bestScore = score;
            bestTarget = { mapId: m.id, x, y, room: inRoom, radioCount, score };
          }
        }
      }
    }
    return bestTarget;
  }

  function _refreshGuideCard() {
    guideCard.innerHTML = "";
    if (!bs._guideActive) {
      // Collapsed: show activation button
      const row = document.createElement("div");
      row.style.cssText = "display:flex;align-items:center;gap:8px";
      const icon = document.createElement("span");
      icon.style.cssText = "font-size:14px";
      icon.textContent = "\uD83C\uDFAF";
      row.appendChild(icon);
      const lbl = document.createElement("span");
      lbl.style.cssText = "font-weight:700;font-size:13px;color:#3b82f6";
      lbl.textContent = t("Calibration Guide");
      row.appendChild(lbl);
      const desc = document.createElement("span");
      desc.style.cssText = "font-size:11px;color:#94a3b8;flex:1";
      desc.textContent = t("Guided beacon placement for maximum accuracy.");
      row.appendChild(desc);
      const startBtn = document.createElement("button");
      startBtn.className = "btn inline";
      startBtn.style.cssText = "color:#3b82f6;border-color:#3b82f6;font-weight:700;font-size:12px;padding:3px 12px";
      startBtn.textContent = t("Start Guide");
      startBtn.addEventListener("click", () => {
        bs._guideActive = true;
        bs._guideSkipped = [];
        _refreshGuideCard();
      });
      row.appendChild(startBtn);
      guideCard.appendChild(row);
      return;
    }

    // Active guide UI — compact single header row with beacon selector inline
    const hdr = document.createElement("div");
    hdr.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:6px";
    const icon = document.createElement("span");
    icon.style.cssText = "font-size:14px";
    icon.textContent = "\uD83C\uDFAF";
    hdr.appendChild(icon);
    const title = document.createElement("span");
    title.style.cssText = "font-weight:700;font-size:13px;color:#3b82f6;white-space:nowrap";
    title.textContent = t("Guide");
    hdr.appendChild(title);
    // Beacon selector inline in header
    const guideSel = document.createElement("select");
    guideSel.style.cssText = "max-width:25%;min-width:100px;background:#071008;color:#e2e8f0;border:1px solid #1e40af;border-radius:4px;padding:2px 6px;font-size:11px";
    // All tracked beacons on any map
    const allBks = [];
    for (const [mapId, bks] of Object.entries(bs.draftBeacons)) {
      for (const bk of bks) allBks.push({ ...bk, mapId });
    }
    const ph2 = document.createElement("option");
    ph2.value = ""; ph2.textContent = allBks.length ? t("— select beacon —") : t("— no beacons placed —");
    guideSel.appendChild(ph2);
    const seenKeys = new Set();
    for (const bk of allBks) {
      if (seenKeys.has(bk.key)) continue;
      seenKeys.add(bk.key);
      const opt = document.createElement("option");
      opt.value = bk.key;
      opt.textContent = bk.label || bk.key;
      if (bs._guideBkKey === bk.key) opt.selected = true;
      guideSel.appendChild(opt);
    }
    guideSel.addEventListener("change", () => {
      bs._guideBkKey = guideSel.value || null;
      bs._guideSkipped = [];
      bs._guideTarget = bs._guideBkKey ? _computeBestTarget(bs._guideBkKey) : null;
      _refreshGuideCard();
      _refreshSVG();
    });
    hdr.appendChild(guideSel);
    const closeBtn = document.createElement("button");
    closeBtn.className = "btn inline";
    closeBtn.style.cssText = "margin-left:auto;font-size:10px;color:#94a3b8;padding:2px 8px";
    closeBtn.textContent = t("Close");
    closeBtn.addEventListener("click", () => {
      bs._guideActive = false;
      bs._guideTarget = null;
      bs._guideCapturing = false;
      bs._guideSaved = false;
      if (bs._guideTimerId) { clearTimeout(bs._guideTimerId); bs._guideTimerId = null; }
      if (bs._guidePollId) { clearTimeout(bs._guidePollId); bs._guidePollId = null; }
      _refreshGuideCard();
      _refreshSVG();
    });
    hdr.appendChild(closeBtn);
    guideCard.appendChild(hdr);

    if (!bs._guideBkKey) {
      const hint = document.createElement("div");
      hint.style.cssText = "font-size:11px;color:#64748b";
      hint.textContent = t("Select a beacon to start guided calibration.");
      guideCard.appendChild(hint);
      return;
    }

    // Compute target if not set
    if (!bs._guideTarget && !bs._guideCapturing) {
      bs._guideTarget = _computeBestTarget(bs._guideBkKey);
    }

    if (bs._guideCapturing) {
      // Show capture in progress
      const rem = Math.max(0, Math.ceil((bs._guideEndTime - Date.now()) / 1000));
      const prog = document.createElement("div");
      prog.style.cssText = "text-align:center;padding:4px;font-size:12px;color:#3b82f6;font-weight:700";
      const scannerCount = Object.keys(bs._guideReadings).length;
      prog.textContent = t("Capturing... {s}s", { s: rem }) + " • " + tn(scannerCount, "1 receiver", "{n} receivers");
      guideCard.appendChild(prog);
      const stopBtn = document.createElement("button");
      stopBtn.className = "btn inline";
      stopBtn.style.cssText = "display:block;margin:4px auto 0;color:#f87171;border-color:#f87171;font-size:11px;padding:2px 10px";
      stopBtn.textContent = t("Cancel Capture");
      stopBtn.addEventListener("click", () => {
        if (bs._guideTimerId) { clearTimeout(bs._guideTimerId); bs._guideTimerId = null; }
        if (bs._guidePollId) { clearTimeout(bs._guidePollId); bs._guidePollId = null; }
        bs._guideCapturing = false;
        bs._guideTarget = _computeBestTarget(bs._guideBkKey);
        _refreshGuideCard();
        _refreshSVG();
      });
      guideCard.appendChild(stopBtn);
      return;
    }

    // Capture report before showing next location
    if (bs._guideSaved) {
      const saved = document.createElement("div");
      saved.style.cssText = "padding:4px 8px;font-size:11px;line-height:1.5";
      if (bs._guideSaved === "no_signal") {
        saved.innerHTML = `<span style="color:#f59e0b;font-weight:700">&#9888; No Signal</span>`;
      } else if (bs._guideSaved === "error") {
        saved.innerHTML = `<span style="color:#f87171;font-weight:700">&#10007; Save Failed</span>`;
      } else {
        saved.innerHTML = `<span style="color:#52b788;font-weight:700">&#10003; Saved</span>`;
      }
      if (bs._guideReport) {
        const lines = bs._guideReport.split("\n");
        saved.innerHTML += ` <span style="color:#e2e8f0">${_esc(lines[0])}</span>`;
        for (let i = 1; i < lines.length; i++) {
          const isError = lines[i].includes(t("SAVE FAILED"));
          saved.innerHTML += `<br><span style="color:${isError ? "#f87171" : "#f59e0b"};font-size:10px">${_esc(lines[i])}</span>`;
        }
      }
      if (bs._guideSaved === true) {
        saved.innerHTML += `<br><span style="color:#94a3b8;font-size:10px">Next location\u2026</span>`;
      }
      guideCard.appendChild(saved);
      return;
    }

    if (!bs._guideTarget) {
      const done = document.createElement("div");
      done.style.cssText = "text-align:center;padding:4px;font-size:12px;color:#52b788";
      done.innerHTML = `<b>${_esc(t("All areas covered!"))}</b> ${_esc(t("Reset skipped spots or close."))}`;
      guideCard.appendChild(done);
      const resetBtn = document.createElement("button");
      resetBtn.className = "btn inline";
      resetBtn.style.cssText = "display:block;margin:4px auto 0;color:#3b82f6;border-color:#3b82f6;font-size:11px;padding:2px 10px";
      resetBtn.textContent = t("Reset Skipped");
      resetBtn.addEventListener("click", () => {
        bs._guideSkipped = [];
        bs._guideTarget = _computeBestTarget(bs._guideBkKey);
        _refreshGuideCard();
        _refreshSVG();
      });
      guideCard.appendChild(resetBtn);
      return;
    }

    // Show suggested position
    const tgt = bs._guideTarget;
    const tgtMap = sorted.find(m => m.id === tgt.mapId);
    const fl = ctx.state.model?.floors || [];
    const flObj = fl.find(f => f.level === (tgtMap?.stack?.z_level ?? 0));
    const flName = flObj ? (flObj.name || t("Floor {n}", { n: tgtMap?.stack?.z_level ?? 0 })) : "";

    const suggest = document.createElement("div");
    suggest.style.cssText = "background:rgba(59,130,246,.1);border-radius:6px;padding:6px 10px;margin-bottom:6px;font-size:11px;line-height:1.5";
    suggest.innerHTML = `<span style="font-weight:700;color:#3b82f6">${_esc(t("Next:"))}</span> `
      + `<b style="color:#5eead4">${_esc(tgt.room)}</b>`
      + (flName ? ` \u2022 ${_esc(flName)}` : "")
      + ` \u2022 ${tgtMap ? _esc(tgtMap.name || tgtMap.id) : "?"}`
      + ` <span style="color:#94a3b8">(${_esc(tn(tgt.radioCount, "1 receiver", "{n} receivers"))}, ${_esc(t("{n} skipped", { n: bs._guideSkipped.length }))})</span>`
      + `<br><span style="color:#60a5fa">${_esc(t("Place beacon at the blue spiral on the map, then Start."))}</span>`;
    guideCard.appendChild(suggest);

    const btnRow = document.createElement("div");
    btnRow.style.cssText = "display:flex;gap:6px;justify-content:center";
    const goBtn = document.createElement("button");
    goBtn.className = "btn";
    goBtn.style.cssText = "background:#1e3a5f;border-color:#3b82f6;color:#93c5fd;font-weight:700;padding:4px 14px;font-size:12px";
    goBtn.textContent = t("Start (60s)");
    goBtn.addEventListener("click", () => _startGuideCapture());
    btnRow.appendChild(goBtn);
    const skipBtn = document.createElement("button");
    skipBtn.className = "btn inline";
    skipBtn.style.cssText = "color:#94a3b8;font-size:11px;padding:4px 10px";
    skipBtn.textContent = t("Skip →");
    skipBtn.title = t("Skip this location and suggest the next best spot");
    skipBtn.addEventListener("click", () => {
      bs._guideSkipped.push({ mapId: tgt.mapId, x: tgt.x, y: tgt.y });
      bs._guideTarget = _computeBestTarget(bs._guideBkKey);
      _refreshGuideCard();
      _refreshSVG();
    });
    btnRow.appendChild(skipBtn);
    guideCard.appendChild(btnRow);
  }

  // Start 60s RSSI capture at guide target position
  async function _startGuideCapture() {
    const tgt = bs._guideTarget;
    if (!tgt) return;
    const bkKey = bs._guideBkKey;
    // Find beacon object in snapshot
    const bkObj = (snap?.objects?.list || []).find(o => o.key === bkKey);
    if (!bkObj) { console.warn("Guide: beacon not found in snapshot"); return; }

    // Resolve stable address
    let addr = bkObj.address || bkObj.entity_id || bkKey;
    const allAddrs = new Set();
    if (bkObj.address) allAddrs.add(bkObj.address.toUpperCase());
    for (const a of (bkObj.all_addresses || [])) if (a) allAddrs.add(String(a).toUpperCase());
    const canonical = bkObj.canonical_id || null;

    bs._guideCapturing = true;
    bs._guideReadings = {};
    bs._guideLastSample = {};  // per-radio {rssi, age_s} from previous tick (stale-ad dedup)
    bs._guideEndTime = Date.now() + 60000;
    bs._guideResolvedAddr = addr;
    bs._guideAllAddrs = allAddrs;
    bs._guideCanonical = canonical;

    _refreshGuideCard();
    _refreshSVG();

    // Poll loop — collect RSSI each second
    async function _guidePoll() {
      if (!bs._guideCapturing) return;
      try {
        await ctx.actions.refreshSnapshotQuiet({ fresh: true });
        const snap2 = _recordableSnap(ctx);
        const ads = snap2?.ble?.advertisements || [];
        // Pick the freshest matching ad per radio (lowest age_s), then gate
        // through the age filter + stale-ad dedup before recording a sample.
        const perRadio = {};
        for (const ad of ads) {
          const adAddr = String(ad.address || "").toUpperCase();
          const src = String(ad.source || "");
          if (!src) continue;
          // Match by address, all_addresses, canonical_id, or key
          let match = false;
          if (allAddrs.has(adAddr)) match = true;
          if (!match && canonical && ad.canonical_id === canonical) match = true;
          if (!match && ad.key === bkKey) match = true;
          if (!match) continue;
          const cur = perRadio[src];
          const adAge = (typeof ad.age_s === "number") ? ad.age_s : Infinity;
          const curAge = cur && (typeof cur.age_s === "number") ? cur.age_s : Infinity;
          if (!cur || adAge < curAge || (adAge === curAge && (ad.rssi || -200) > (cur.rssi || -200))) {
            perRadio[src] = { rssi: ad.rssi, age_s: ad.age_s };
          }
        }
        for (const [src, info] of Object.entries(perRadio)) {
          if (!_acceptCalSample(bs._guideLastSample, src, info, snap2)) continue;
          if (!bs._guideReadings[src]) {
            const radioName = (snap2?.ble?.radios || []).find(r => r.source === src)?.name || src;
            bs._guideReadings[src] = { name: radioName, samples: [] };
          }
          bs._guideReadings[src].samples.push(info.rssi);
        }
      } catch (e) { /* ignore poll errors */ }
      _refreshGuideCard();
      _refreshSVG();
      if (bs._guideCapturing) bs._guidePollId = setTimeout(_guidePoll, 1000);
    }
    bs._guidePollId = setTimeout(_guidePoll, 500);

    // 60s timer — save calibration point
    bs._guideTimerId = setTimeout(async () => {
      bs._guideCapturing = false;
      if (bs._guidePollId) { clearTimeout(bs._guidePollId); bs._guidePollId = null; }
      bs._guideTimerId = null;

      // Transform readings → scanner_readings array
      const scannerReadings = Object.entries(bs._guideReadings).map(([source, rd]) => ({
        source, name: rd.name || source, rssi_samples: rd.samples || [],
      }));

      // Build capture report
      const _totalSamples = scannerReadings.reduce((s, r) => s + (r.rssi_samples || []).length, 0);
      const _activeRadios = scannerReadings.filter(r => (r.rssi_samples || []).length > 0);

      if (!_activeRadios.length) {
        bs._guideSaved = "no_signal";
        bs._guideReport = t("No receivers detected this beacon during 60s capture. Move closer to a receiver or check that the beacon is broadcasting.");
        bs._guideReadings = {};
        ctx.actions.renderRooms();
        setTimeout(() => {
          bs._guideSaved = false;
          bs._guideReport = "";
          bs._guideTarget = _computeBestTarget(bs._guideBkKey);
          ctx.actions.renderRooms();
        }, 3000);
        return;
      }

      // Detect room from position
      const tgtMap = maps_list.find(m => m.id === tgt.mapId);
      const room = tgtMap ? _detectRoom(tgt.x, tgt.y, tgtMap) : "";

      const deviceId = bkObj.address || bkObj.entity_id || bkKey;
      const bkLabel = bkObj.user_label || bkObj.name || bkKey;
      const rounds = (bs._calibRounds[bkKey] || 0) + 1;
      bs._calibRounds[bkKey] = rounds;
      const weight = Math.min(5.0, 1.0 + (rounds - 1) * 0.5);

      // Build report lines
      const _reportLines = [];
      _reportLines.push(t("{rx} receiver(s), {n} RSSI samples", { rx: _activeRadios.length, n: _totalSamples }));
      if (room) _reportLines.push(t("Room: {room}", { room }));
      else _reportLines.push(t("Room: (not detected — position outside room boundaries)"));
      _reportLines.push(t("Weight: {w}x (round {n})", { w: weight.toFixed(1), n: rounds }));
      const _warnings = [];
      if (_activeRadios.length === 1) _warnings.push(t("Only 1 receiver heard — accuracy will be limited"));
      if (_totalSamples < 10) _warnings.push(t("Very few samples collected — signal may be weak"));
      const _emptyRadios = scannerReadings.length - _activeRadios.length;
      if (_emptyRadios > 0) _warnings.push(t("{n} receiver(s) had no usable samples", { n: _emptyRadios }));

      let _saveOk = false;
      let _saveError = "";
      try {
        await ctx.actions.calibrationSavePoint({
          map_id: tgt.mapId,
          x_frac: tgt.x,
          y_frac: tgt.y,
          room: room,
          device_id: deviceId,
          label: bkLabel,
          scanner_readings: scannerReadings,
          weight: weight,
        });
        _saveOk = true;
      } catch (e) {
        _saveError = (e && e.message) || String(e);
        _warnings.push(`${t("SAVE FAILED")}: ${_saveError}`);
      }

      // Store report for display
      bs._guideSaved = _saveOk ? true : "error";
      bs._guideReport = _reportLines.join(" · ") + (_warnings.length ? "\n" + _warnings.map(w => "⚠ " + w).join("\n") : "");
      bs._guideReadings = {};
      // Refresh calibration data so _computeBestTarget sees the new point
      if (_saveOk) {
        try { ctx.state.calibration = await ctx.actions.calibrationGet(); } catch (_) {}
      }
      // Force full re-render so live DOM (not stale closure) updates
      ctx.actions.renderRooms();
      setTimeout(() => {
        bs._guideSaved = false;
        bs._guideReport = "";
        if (_saveOk) bs._guideTarget = _computeBestTarget(bs._guideBkKey);
        ctx.actions.renderRooms();
      }, _saveOk ? 3000 : 5000);
    }, 60000);
  }

  _refreshGuideCard();

  // ── 1 m Reference Calibration (P0-7c) — per-scanner RSSI offsets ──────────
  // Hold a known tag 1 m from each positioned receiver in turn, sample ~15 s,
  // write offset = ref_power - median via padspan_ha/scanner_offset_set.
  const refCard = document.createElement("div");
  refCard.className = "card";
  refCard.style.cssText = "border-color:#f59e0b;background:rgba(245,158,11,.05)";
  if (!bs._refCal) bs._refCal = {
    active: false, bkKey: null, idx: 0, receivers: [], results: {},
    sampling: false, samples: [], lastSample: {}, endTime: 0,
    pollId: null, timerId: null, done: false, status: "",
  };
  const rc = bs._refCal;

  function _refReceivers() {
    const radios = snap?.ble?.radios || [];
    const seen = new Set(); const out = [];
    for (const m of maps_list) for (const r of (m.receivers || [])) {
      const src = r.source || "";
      if (!src || seen.has(src)) continue;
      seen.add(src);
      out.push({ source: src, name: _rxShown(ctx, src, (radios.find(x => x.source === src)?.name) || r.label) });
    }
    return out;
  }

  function _refStopSampling() {
    if (rc.pollId) { clearTimeout(rc.pollId); rc.pollId = null; }
    if (rc.timerId) { clearTimeout(rc.timerId); rc.timerId = null; }
    rc.sampling = false;
  }

  async function _refFinish() {
    rc.done = true;
    const refPower = ctx.state.settings?.ref_power != null ? Number(ctx.state.settings.ref_power) : -59;
    const lines = [];
    for (const r of rc.receivers) {
      const med = rc.results[r.source];
      if (med == null) { lines.push(t("{name}: skipped (no usable samples)", { name: r.name })); continue; }
      const off = Math.round((refPower - med) * 10) / 10;
      try {
        await ctx.actions.scannerOffsetSet(r.source, off);
        lines.push(t("{name}: median {med} dBm → offset {off} dB saved", { name: r.name, med, off: `${off > 0 ? "+" : ""}${off}` }));
      } catch (e) {
        lines.push(`${r.name}: ${t("SAVE FAILED")} (${(e && e.message) || e})`);
      }
    }
    rc.status = lines.join("\n") || t("No receivers.");
    _refreshRefCard();
  }

  function _refAdvance(median) {
    rc.results[rc.receivers[rc.idx].source] = median; // null = skipped / no signal
    rc.idx++;
    if (rc.idx >= rc.receivers.length) { _refFinish(); return; }
    _refreshRefCard();
  }

  function _refStartSample() {
    const bkObj = (snap?.objects?.list || []).find(o => o.key === rc.bkKey);
    if (!bkObj) return;
    const allAddrs = new Set();
    if (bkObj.address) allAddrs.add(bkObj.address.toUpperCase());
    for (const a of (bkObj.all_addresses || [])) if (a) allAddrs.add(String(a).toUpperCase());
    const canonical = bkObj.canonical_id || null;
    const src = rc.receivers[rc.idx].source;
    rc.sampling = true; rc.samples = []; rc.lastSample = {}; rc.endTime = Date.now() + 15000;
    async function _poll() {
      if (!rc.sampling) return;
      try {
        await ctx.actions.refreshSnapshotQuiet({ fresh: true });
        const snap2 = _recordableSnap(ctx);
        const ads = snap2?.ble?.advertisements || [];
        // Freshest matching ad from THIS receiver (lowest age_s), then gate
        // through the age filter + stale-ad dedup (same as guide capture).
        let best = null;
        for (const ad of ads) {
          if (String(ad.source || "") !== src) continue;
          const adAddr = String(ad.address || "").toUpperCase();
          if (!(allAddrs.has(adAddr) || (canonical && ad.canonical_id === canonical) || ad.key === rc.bkKey)) continue;
          const adAge = (typeof ad.age_s === "number") ? ad.age_s : Infinity;
          const bestAge = best && (typeof best.age_s === "number") ? best.age_s : Infinity;
          if (!best || adAge < bestAge || (adAge === bestAge && (ad.rssi || -200) > (best.rssi || -200))) {
            best = { rssi: ad.rssi, age_s: ad.age_s };
          }
        }
        if (best && _acceptCalSample(rc.lastSample, src, best, snap2)) rc.samples.push(best.rssi);
      } catch (e) { /* ignore poll errors */ }
      _refreshRefCard();
      if (rc.sampling) rc.pollId = setTimeout(_poll, 1000);
    }
    rc.pollId = setTimeout(_poll, 500);
    rc.timerId = setTimeout(() => {
      _refStopSampling();
      let median = null;
      if (rc.samples.length) {
        const s2 = [...rc.samples].sort((a, b) => a - b);
        median = s2[Math.floor(s2.length / 2)];
      }
      _refAdvance(median);
    }, 15000);
    _refreshRefCard();
  }

  function _refreshRefCard() {
    refCard.innerHTML = "";
    const mkBtn = (txt, css, fn) => {
      const b = document.createElement("button");
      b.className = "btn inline"; b.style.cssText = css; b.textContent = txt;
      b.addEventListener("click", fn); return b;
    };
    if (!rc.active) {
      const row = document.createElement("div");
      row.style.cssText = "display:flex;align-items:center;gap:8px";
      row.innerHTML = `<span style="font-size:14px">📏</span>`
        + `<span style="font-weight:700;font-size:13px;color:#f59e0b">${_esc(t("1 m Reference"))}</span>`
        + `<span style="font-size:11px;color:#94a3b8;flex:1">${_esc(t("Hold a known tag 1 m from each receiver to auto-set per-receiver RSSI offsets."))}</span>`;
      row.appendChild(mkBtn(t("Start"), "color:#f59e0b;border-color:#f59e0b;font-weight:700;font-size:12px;padding:3px 12px", () => {
        Object.assign(rc, { active: true, idx: 0, receivers: _refReceivers(), results: {}, sampling: false, samples: [], done: false, status: "" });
        _refreshRefCard();
      }));
      refCard.appendChild(row);
      return;
    }
    const hdr = document.createElement("div");
    hdr.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:6px";
    hdr.innerHTML = `<span style="font-size:14px">📏</span><span style="font-weight:700;font-size:13px;color:#f59e0b;white-space:nowrap">1 m Reference</span>`;
    // Tag selector — same tracked-beacon picker as the guide
    const sel = document.createElement("select");
    sel.style.cssText = "max-width:25%;min-width:100px;background:#071008;color:#e2e8f0;border:1px solid #92600a;border-radius:4px;padding:2px 6px;font-size:11px";
    sel.disabled = rc.sampling || rc.idx > 0 || rc.done;
    const allBks2 = [];
    const seenK2 = new Set();
    for (const bks of Object.values(bs.draftBeacons)) for (const bk of bks) {
      if (seenK2.has(bk.key)) continue; seenK2.add(bk.key); allBks2.push(bk);
    }
    const ph3 = document.createElement("option");
    ph3.value = ""; ph3.textContent = allBks2.length ? t("— select tag —") : t("— no tags placed —");
    sel.appendChild(ph3);
    for (const bk of allBks2) {
      const opt = document.createElement("option");
      opt.value = bk.key; opt.textContent = bk.label || bk.key;
      if (rc.bkKey === bk.key) opt.selected = true;
      sel.appendChild(opt);
    }
    sel.addEventListener("change", () => { rc.bkKey = sel.value || null; _refreshRefCard(); });
    hdr.appendChild(sel);
    hdr.appendChild(mkBtn(t("Close"), "margin-left:auto;font-size:10px;color:#94a3b8;padding:2px 8px", () => {
      _refStopSampling();
      Object.assign(rc, { active: false, idx: 0, results: {}, done: false, status: "" });
      _refreshRefCard();
    }));
    refCard.appendChild(hdr);
    const body = document.createElement("div");
    body.style.cssText = "font-size:11px;line-height:1.5";
    if (rc.done) {
      body.innerHTML = `<span style="color:#52b788;font-weight:700">&#10003; ${_esc(t("Done"))}</span><br>`
        + rc.status.split("\n").map(l => `<span style="color:${l.includes(t("SAVE FAILED")) ? "#f87171" : "#e2e8f0"}">${_esc(l)}</span>`).join("<br>");
    } else if (!rc.bkKey) {
      body.innerHTML = `<span style="color:#64748b">${_esc(t("Select a known tag to begin."))}</span>`;
    } else if (!rc.receivers.length) {
      body.innerHTML = `<span style="color:#f59e0b">${_esc(t("No positioned receivers found — place receivers in the Tune tab first."))}</span>`;
    } else {
      const r = rc.receivers[rc.idx];
      body.innerHTML = `<span style="color:#94a3b8">${_esc(t("Step {i}/{n}:", { i: rc.idx + 1, n: rc.receivers.length }))}</span> `
        + _esc(t("hold the tag 1 m from {name}")).replace("{name}", `<b style="color:#5eead4">${_esc(r.name)}</b>`);
      if (rc.sampling) {
        const rem = Math.max(0, Math.ceil((rc.endTime - Date.now()) / 1000)), nSamples = rc.samples.length;
        body.innerHTML += `<br><span style="color:#f59e0b;font-weight:700">${_esc(t("Sampling… {s}s", { s: rem }) + " • " + tn(nSamples, "1 sample", "{n} samples"))}</span>`;
      }
      const bRow = document.createElement("div");
      bRow.style.cssText = "display:flex;gap:6px;margin-top:6px";
      if (rc.sampling) {
        bRow.appendChild(mkBtn(t("Cancel Sample"), "color:#f87171;border-color:#f87171;font-size:11px;padding:2px 10px", () => {
          _refStopSampling(); _refreshRefCard();
        }));
      } else {
        bRow.appendChild(mkBtn(t("Sample (15 s)"), "background:#3a2a0a;border-color:#f59e0b;color:#fbbf24;font-weight:700;font-size:12px;padding:3px 12px", () => _refStartSample()));
        bRow.appendChild(mkBtn(t("Skip →"), "color:#94a3b8;font-size:11px;padding:3px 10px", () => _refAdvance(null)));
      }
      body.appendChild(bRow);
    }
    refCard.appendChild(body);
  }
  _refreshRefCard();

  // ── Add blue spiral to SVG when guide target is active ───────────────────
  const _origBuildBeaconSVG = buildBeaconSVG;
  const buildBeaconSVGWrapped = (focusZ) => {
    let s = _origBuildBeaconSVG(focusZ);
    // Inject blue spiral before closing </svg>
    if (bs._guideActive && bs._guideTarget && !bs._guideCapturing) {
      const tgt = bs._guideTarget;
      const xf = mapXforms[tgt.mapId];
      if (xf) {
        const [wx, wy] = xf.mapPt(tgt.x, tgt.y);
        const [px, py] = iso(wx, wy, xf.z);
        const tx = Math.round(px), ty = Math.round(py);
        // Blue pulsing spiral
        s = s.replace("</svg>",
          `<g class="guide-target" style="cursor:pointer" data-action="guide-start">`
          + (prefersStill() ? `<circle cx="${tx}" cy="${ty}" r="24" fill="rgba(59,130,246,.12)"/>`
            : `<circle cx="${tx}" cy="${ty}" r="30" fill="rgba(59,130,246,.12)"><animate attributeName="r" values="24;34;24" dur="2s" repeatCount="indefinite"/></circle>`)
          + `<circle cx="${tx}" cy="${ty}" r="18" fill="none" stroke="#3b82f6" stroke-width="2.5" stroke-dasharray="6,4" opacity="0.9">${_loop(`<animateTransform attributeName="transform" type="rotate" from="0 ${tx} ${ty}" to="360 ${tx} ${ty}" dur="2.5s" repeatCount="indefinite"/>`)}</circle>`
          + `<circle cx="${tx}" cy="${ty}" r="10" fill="none" stroke="#60a5fa" stroke-width="1.5" stroke-dasharray="3,3" opacity="0.7">${_loop(`<animateTransform attributeName="transform" type="rotate" from="360 ${tx} ${ty}" to="0 ${tx} ${ty}" dur="1.8s" repeatCount="indefinite"/>`)}</circle>`
          + `<circle cx="${tx}" cy="${ty}" r="4" fill="#3b82f6" opacity="0.9"/>`
          + `<text x="${tx}" y="${ty + 42}" text-anchor="middle" fill="#3b82f6" font-size="9" font-weight="700">${_esc(t("PLACE HERE"))}</text>`
          + `</g></svg>`
        );
      }
    }
    // Amber ring during capture
    if (bs._guideActive && bs._guideCapturing && bs._guideTarget) {
      const tgt = bs._guideTarget;
      const xf = mapXforms[tgt.mapId];
      if (xf) {
        const [wx, wy] = xf.mapPt(tgt.x, tgt.y);
        const [px, py] = iso(wx, wy, xf.z);
        const tx = Math.round(px), ty = Math.round(py);
        const rem = Math.max(0, Math.ceil((bs._guideEndTime - Date.now()) / 1000));
        const scanners = Object.keys(bs._guideReadings).length;
        s = s.replace("</svg>",
          `<circle cx="${tx}" cy="${ty}" r="28" fill="none" stroke="#3b82f6" stroke-width="2.5" stroke-dasharray="8,4" opacity="0.9">`
          + _loop(`<animateTransform attributeName="transform" type="rotate" from="0 ${tx} ${ty}" to="360 ${tx} ${ty}" dur="3s" repeatCount="indefinite"/>`)
          + `</circle>`
          + `<circle cx="${tx}" cy="${ty}" r="5" fill="#3b82f6" opacity="0.9"/>`
          + `<text x="${tx}" y="${ty + 42}" text-anchor="middle" fill="#3b82f6" font-size="10" font-weight="700">${_esc(`${rem}s • ${tn(scanners, "1 receiver", "{n} receivers")}`)}</text>`
          + `</svg>`
        );
      }
    }
    return s;
  };

  // Patch _refreshSVG to use wrapped builder
  function _refreshSVGPatched() {
    if (bs._dragging) return; // Don't rebuild SVG mid-drag (matches original)
    const scrollTop = isoDiv.scrollTop, scrollLeft = isoDiv.scrollLeft;
    isoInner.innerHTML = buildBeaconSVGWrapped(_getFocusZ(bs.focusIdx));
    isoDiv.scrollTop = scrollTop;
    isoDiv.scrollLeft = scrollLeft;
    // Click handler for guide spiral
    const guideG = isoDiv.querySelector("[data-action='guide-start']");
    if (guideG) {
      guideG.addEventListener("click", (e) => {
        e.stopPropagation();
        _startGuideCapture();
      });
    }
  }
  // Reassign the binding so every _refreshSVG() call site (function declarations
  // are mutable bindings) uses the wrapped builder — otherwise the guide's
  // "PLACE HERE" spiral and countdown ring vanish on the next refresh (P1-11).
  _refreshSVG = _refreshSVGPatched;

  // ── Assemble ──────────────────────────────────────────────────────────────
  wrap.appendChild(ctrlRow);
  wrap.appendChild(isoWrap);
  wrap.appendChild(placeBanner);
  wrap.appendChild(guideCard);
  wrap.appendChild(refCard);
  wrap.appendChild(infoCard);
  wrap.appendChild(availCard);
  wrap.appendChild(beaconListCard);

  // After assembly, patch SVG refresh to include guide overlay
  isoInner.innerHTML = buildBeaconSVGWrapped(_getFocusZ(bs.focusIdx));

  return wrap;
}


// Standard even-odd ray-casting point-in-polygon test: cast a ray from
// (px,py) toward +x and count how many polygon edges it crosses — odd means
// inside, even means outside. `points` is an ordinary (unclosed) [x,y]
// polygon in the same 0-1 fractional space every room_bounds entry uses, so
// this one function serves every "is this map position inside room X"
// question in the file (auto-detecting a room under a dropped pin, or a
// Guide/coverage-grid cell candidate).
function _pointInPoly(px, py, points) {
  let inside = false;
  const n = points.length;
  for (let i = 0, j = n - 1; i < n; j = i++) {
    const xi = points[i][0], yi = points[i][1];
    const xj = points[j][0], yj = points[j][1];
    if ((yi > py) !== (yj > py) && px < ((xj - xi) * (py - yi)) / (yj - yi) + xi) {
      inside = !inside;
    }
  }
  return inside;
}
