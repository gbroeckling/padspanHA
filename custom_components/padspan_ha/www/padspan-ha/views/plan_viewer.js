// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// THE PLAN VIEWER — the experimental 2D flat map.
//
// It draws no plan's picture: a picture is for setting up and lining up only
// (the owner, 2026-12-22). Its "Map" layer, which drew the uploaded plan images
// under the rooms in Overview, is gone. What is left of the plans here is how
// it frames a floor: by its plans' placements (stack_transform.mapXform), and
// floorRooms: a floor's rooms traced only on its plans, in metres, for the
// screens that draw a floor whole (Calibration, Settings → Scanner Map).
//
// It lives here rather than in overview.js for one reason. A file is the unit
// the photo guard can reason about, and while this sat inside the house view
// there was no way to certify that view photo-free — the check could not tell
// "the map of your house" from "a picture of your house". Now it can: the
// house view is metres, this is images, and the two cannot be confused.
//
// Everything else — the 3D stack, presence, scanners, barriers — reads the
// metric fabric and never a photograph. See tests/test_photo_divorce.py.

const { deviceName } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// One device's marker never hides another's, and one a step from another keeps its own spot (marker_groups.js
// layoutMarks, as on the Tilted map and the Atlas).
const MG = await import(`./marker_groups.js${new URL(import.meta.url).search}`);
// Its words in the panel's language (views/i18n.js; English is the key).
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`);
const { mapXform, fabricWorldRooms, worldGauge, metresToWorld, mapFracToMetres, metresToMapFrac } =
  await import(`./stack_transform.js${new URL(import.meta.url).search}`);
// Where a device stands: the one rule every map goes by (room_spot.js placeDevices, the Tilted map's too).
const { middleOf, placeDevices, atEdge } = await import(`./room_spot.js${new URL(import.meta.url).search}`);
// Zoom and pan: the panel's one helper (pan_zoom.js): wheel, drag, pinch, double-tap, keys, and the buttons below.
const { attachPanZoom } = await import(`./pan_zoom.js${new URL(import.meta.url).search}`);
// Reduce motion: the panel's one check (iso_motion.js).
const { prefersStill } = await import(`./iso_motion.js${new URL(import.meta.url).search}`);

// ── A floor's rooms in metres, with those traced only on its plans ───────────
// For drawing a floor whole (Calibration's floors, Settings → Scanner Map): the map of the house's rooms
// (model.room_geometry_m), and each room traced on one of the floor's plans with a scale whose name is nowhere on the
// map of the house yet, in metres through that plan's placement: what "Put it on the map" would write
// (fabric_truth._bounds_to_geo; of two plans with a name, the first in room_precedence order, created then id). Its
// traces only, never its picture; nothing is written.

/** The floor's plans with a scale: a placement that converts to metres (a LiDAR scan's too). */
export function measuredPlans(model, maps, floorId) {
  const tfs = (model && model.map_transforms) || {};
  return (maps || []).filter(m => m && tfs[m.id] && String(m.floor_id || "main") === floorId
    && metresToMapFrac(tfs[m.id], 0, 0));
}

const _byPrecedence = (a, b) => {
  const ka = [String(a.created || ""), String(a.id || "")], kb = [String(b.created || ""), String(b.id || "")];
  return ka[0] < kb[0] ? -1 : ka[0] > kb[0] ? 1 : ka[1] < kb[1] ? -1 : ka[1] > kb[1] ? 1 : 0;
};

/** One plan's traced room (a room_bounds entry) in metres through the plan's placement tf, as the server converts it
 *  (fabric_truth._bounds_to_geo: a polygon of 3 points or more; a circle's middle 0.5, 0.5 and radius 0.12 unless
 *  given, never under 0.1 m); null for anything else. */
function _tracedInMetres(b, tf) {
  const type = b.type || "poly";
  if (type === "poly") {
    const pts = (Array.isArray(b.points) ? b.points : []).map(p => (Array.isArray(p) ? mapFracToMetres(tf, Number(p[0]), Number(p[1])) : null));
    return pts.length >= 3 && pts.every(p => p && Number.isFinite(p[0]) && Number.isFinite(p[1])) ? { type: "poly", points_m: pts } : null;
  }
  if (type !== "circle") return null;
  const c = mapFracToMetres(tf, Number(b.cx ?? 0.5), Number(b.cy ?? 0.5));
  const r = Math.max(0.1, Number(b.r ?? 0.12) * (Number(tf.scale_x_m) + Number(tf.scale_y_m)) / 2);
  return c && [c[0], c[1], r].every(Number.isFinite) ? { type: "circle", cx_m: c[0], cy_m: c[1], r_m: r } : null;
}

/** room_geometry_m with floorId's rooms traced only on its plans with a scale added (see above), for roomShapes. */
export function floorRooms(model, maps, floorId) {
  const geo = (model && model.room_geometry_m) || {};
  const out = { ...geo }, tfs = (model && model.map_transforms) || {};
  for (const m of measuredPlans(model, maps, floorId).sort(_byPrecedence)) {
    for (const [name, b] of Object.entries(m.room_bounds || {})) {
      if (Object.prototype.hasOwnProperty.call(out, name) || !b || typeof b !== "object") continue;
      const g = _tracedInMetres(b, tfs[m.id]);
      if (g) out[name] = { floor_id: floorId, ...g };
    }
  }
  return out;
}

  // ---------- EXPERIMENTAL: 2D Flat Map (replaces 3D iso when enabled) ----------
  export function render2DMap(ctx, deps){
  // Only what this function does NOT already build for itself. It declares its
  // own _esc and _isScanner further down, and destructuring those here as well
  // put two `const _esc` in one scope — a SyntaxError, which means the module
  // never loads, which panel.js catches with console.warn and turns into an
  // empty view rather than a crash. Nothing louder than a warning is emitted.
  const { renderRoomGrid, radios, sid: _sid } = deps;
  // deps.hostZooms: a host that zooms the map itself (Live Tracker, purelive.js MapViewport) shows it. One zoom per
  // screen: then the map adds none of its own, and the host's ⌂ resets all of it. Two stacked zooms left the map's own
  // at 1.12 and shifted after the host's ⌂, and its Reset zoom sat in a row the host hides.
  const hostZooms = !!deps.hostZooms;
  const _ownZoom = () => (hostZooms ? 1 : (ctx.state._2dZoom || 1));
    const maps_list = (ctx.state.maps && ctx.state.maps.list) ? ctx.state.maps.list : [];
    if(!maps_list.length) return renderRoomGrid();

    // Two more that did not survive the extraction from overview.js, for the
    // same reason `_esc` did: they were locals of overview's render(), and
    // moving the function without them left bare references that parse fine
    // and throw the moment 2D mode renders. Same source as the original —
    // `liveSnap` is overview's own name for the live snapshot (it deliberately
    // differs from other views' `snap`), and helpBtn is a ctx helper.
    const liveSnap = ctx.state.live?.snapshot || null;
    const helpBtn = ctx.helpers.helpBtn;

    const _esc = s=>String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
    const roomColorFn = ctx.helpers.roomColor;
    const _isScanner = ctx.helpers.isScanner;
    const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);

    // Determine which maps to show
    const hiddenIds = new Set((ctx.state.settings && ctx.state.settings.hidden_map_ids) || []);
    const visible = maps_list.filter(m => !hiddenIds.has(m.id));
    if(!visible.length) return renderRoomGrid();

    const multiFloor = visible.length > 1;
    const focusIdx = ctx.state._2dFocusIdx || 0;
    const activeMap = visible[Math.min(focusIdx, visible.length - 1)];

    // ── Floor stitching: collect all maps on the same floor ──────────────
    const haFloors2d = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
    const activeFloorId = activeMap.stack?.floor_id || activeMap.floor_id || "";
    const floorMaps = visible.filter(m => {
      const fid = m.stack?.floor_id || m.floor_id || "";
      return fid === activeFloorId;
    });
    // Use all floor maps if there are multiple on this floor, else just activeMap
    const renderMaps = floorMaps.length > 1 ? floorMaps : [activeMap];

    // ── Build mapPt transform for each map (local 0-1 → world coords) ────
    const _OUTSIDE_FID_2D = "__outside__";
    const _mapPts = {};
    // Build transforms for ALL visible maps (not just renderMaps) so the
    // heatmap can include adjacent-floor calibration data for cross-floor bleed.
    for (const m of visible) {
      // Null for a map with no placement, or a house with no gauge. Left out
      // rather than drawn at a guessed size — every reader below already
      // skips a missing entry.
      const _xf = mapXform(ctx.state.model, m);
      if (_xf) _mapPts[m.id] = _xf.mapPt;
    }

    // ── Compute world bounding box of all floor maps ─────────────────────
    let wBB = { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity };
    for (const m of renderMaps) {
      const mpt = _mapPts[m.id];
      if (!mpt) continue;
      for (const [cx, cy] of [[0,0],[1,0],[1,1],[0,1]]) {
        const [wx, wy] = mpt(cx, cy);
        wBB.minX = Math.min(wBB.minX, wx);
        wBB.minY = Math.min(wBB.minY, wy);
        wBB.maxX = Math.max(wBB.maxX, wx);
        wBB.maxY = Math.max(wBB.maxY, wy);
      }
    }
    if (!isFinite(wBB.minX)) wBB = { minX: 0, minY: 0, maxX: 1, maxY: 0.75 };
    // Add 2% padding
    const wPad = Math.max(wBB.maxX - wBB.minX, wBB.maxY - wBB.minY) * 0.02;
    wBB.minX -= wPad; wBB.minY -= wPad; wBB.maxX += wPad; wBB.maxY += wPad;
    const wW = wBB.maxX - wBB.minX;
    const wH = wBB.maxY - wBB.minY;
    // Is this a stitched multi-map view?
    const isStitched = renderMaps.length > 1;
    // World → the box round the floor's plans, 0-1 across. Joined plans (stitched): one scale both ways, their viewBox
    // is 1 wide and wH / wW tall (vAspect below); down was divided by the height, so a floor joined from several plans
    // stood squashed into the drawing's top part. One plan is drawn in its own fractions instead (_toView below).
    const w2v = (wx, wy) => [(wx - wBB.minX) / wW, (wy - wBB.minY) / (isStitched ? wW : wH)];

    const imgW = isStitched ? 800 : (activeMap.image?.width || 800);
    const imgH = isStitched ? Math.round(800 * wH / wW) : (activeMap.image?.height || 600);

    // Filter state (persists within session). No plan picture layer: a plan's picture is for setting up only.
    if(ctx.state._2dFilters === undefined) ctx.state._2dFilters = { scanners: true, tagged: true, unknown: false, rooms: true, radioMap: false, distortion: false };
    const F = ctx.state._2dFilters;

    // Radio map state (must be declared before buildSVG closure captures them)
    let _radioMapScanner = ctx.state._2dRadioMapScanner || null;
    const _radioMapOn = !!(ctx.state.settings && ctx.state.settings.radio_map_enabled);
    const _distortionOn = !!(ctx.state.settings && ctx.state.settings.distortion_map_enabled);

    // Lazy-load calibration data for radio map / distortion map overlays
    let _calPoints = ctx.state._2dCalPoints || null;
    let _radioMapMod = ctx.state._2dRadioMapMod || null;
    if ((F.radioMap || F.distortion) && !_calPoints) {
      // Fetch calibration data once, then re-render
      (async () => {
        try {
          const calData = await ctx.actions.calibrationGet();
          ctx.state._2dCalPoints = calData.points || [];
          _calPoints = ctx.state._2dCalPoints;
          // Also compute available scanners for the scanner selector
          if (_radioMapMod) {
            ctx.state._2dCalScanners = (isStitched && _radioMapMod.getFloorScanners) ? _radioMapMod.getFloorScanners(_calPoints, renderMaps.map(m=>m.id)) : _radioMapMod.getMapScanners(_calPoints, activeMap.id);
          }
          // Trigger re-render of the SVG
          if (svgDiv) svgDiv.innerHTML = buildSVG();
          if (typeof _updateScannerBar === "function") _updateScannerBar();
        } catch (e) { console.warn("PadSpan: calibration fetch for radio map failed", e); }
      })();
    }
    // Lazy-load the radio_map module
    if ((_radioMapOn || _distortionOn) && !_radioMapMod) {
      (async () => {
        try {
          const mod = await import(`./radio_map.js${new URL(import.meta.url).search}`);
          ctx.state._2dRadioMapMod = mod;
          _radioMapMod = mod;
          // Recompute scanner list if cal data is already loaded
          if (_calPoints) {
            ctx.state._2dCalScanners = mod.getMapScanners(_calPoints, activeMap.id);
          }
          if (svgDiv) svgDiv.innerHTML = buildSVG();
        } catch (e) { console.warn("PadSpan: radio_map module load failed", e); }
      })();
    }

    // Zoom/pan state
    if(ctx.state._2dZoom === undefined) ctx.state._2dZoom = 1.0;
    if(ctx.state._2dPanX === undefined) ctx.state._2dPanX = 0;
    if(ctx.state._2dPanY === undefined) ctx.state._2dPanY = 0;

    // Objects on this map
    const objects = ((liveSnap && liveSnap.objects && liveSnap.objects.list) || []).filter(o => !_isScanner(o));
    const receivers = (activeMap.receivers || []);

    // Live radios for scanner status
    const liveRadios = (liveSnap && liveSnap.ble && liveSnap.ble.radios) || [];
    const liveRadioMap = {};
    for(const r of liveRadios) liveRadioMap[r.source] = r;

    // Stroke widths & marker sizes in normalized [0..1] space (matches Maps tab approach)
    const _sw = 0.003;           // room boundary stroke
    const _mkR = 0.015;          // scanner marker radius
    const _dotR = 0.008;         // object dot radius
    const _fsRoom = 0.022;       // room label font size
    const _fsScan = 0.014;       // scanner label font size

    // ── Point transform helper ───────────────────────────────────────────
    // In stitched mode, convert local map coords to view coords via world space.
    // In single-map mode, coords pass through unchanged (0-1 = view space).
    const _pt = (m, lx, ly) => {
      if (!isStitched) return [lx, ly];
      const mpt = _mapPts[m.id];
      if (!mpt) return [lx, ly];
      const [wx, wy] = mpt(lx, ly);
      return w2v(wx, wy);
    };
    const _f = v => v.toFixed(5);

    // ── Fabric-first rooms: once the committed fabric exists (and a measured
    // map anchors it to the world frame), the house view draws IT — the
    // per-photo room_bounds below stay only as the un-anchored fallback.
    const _fabricW2d = fabricWorldRooms(ctx.state.model);
    const _activeXf2d = mapXform(ctx.state.model, activeMap);
    const _activeInv2d = _activeXf2d ? _activeXf2d.invMapPt : (() => null);
    const _fabricRooms2d = _fabricW2d
      ? Object.entries(_fabricW2d).filter(([, fr]) => fr.floor_id === String(activeFloorId || "main"))
      : null;
    // World → the drawing: ONE transform for everything drawn in world units on this map, the rooms, the devices
    // (through _mToView) and Radio Map and Signal distortion (radio_map.js), so none can stand apart from another.
    // Joined plans: w2v; one plan: that plan's own fractions, its placement turned back (a plan with no placement:
    // its box). The overlays went by w2v alone, so on a one-plan floor they drifted off the rooms when w2v changed.
    const _toView = (wx, wy) => (isStitched ? null : _activeInv2d(wx, wy)) || w2v(wx, wy);
    const _fabricPt2d = _toView;

    // ── Metres on this map ──
    // Metres -> the drawing: through the world gauge into the world frame the rooms are drawn in (_fabricPt2d). Only
    // where the house has a gauge and this map a placement (else there are no metres to draw in).
    const _flFloor = String(activeFloorId || "main");
    const _gauge2d = worldGauge(ctx.state.model);
    const _k2d = _gauge2d ? metresToWorld(_gauge2d) : 0;
    const _metric = !!_k2d && (isStitched ? renderMaps.some(m => _mapPts[m.id]) : !!_activeXf2d);
    const _mToView = (x, y) => _fabricPt2d(x * _k2d, y * _k2d);
    const _geoM = (ctx.state.model && ctx.state.model.room_geometry_m) || {};
    /** This floor's rooms' middles in metres (room_spot.js middleOf), for placeDevices: the rooms drawn here, the
     *  house's own (room_geometry_m) and, with none on this floor, those traced on its plans (floorRooms). */
    const _roomMidsM = () => {
      const fabricHere = !!(_fabricRooms2d && _fabricRooms2d.length), out = {};
      for (const [room, g] of Object.entries(floorRooms(ctx.state.model, maps_list, _flFloor))) {
        if (!g || String(g.floor_id || "main") !== _flFloor || (fabricHere && !Object.prototype.hasOwnProperty.call(_geoM, room))) continue;
        if (g.type === "circle") { out[room] = { x: Number(g.cx_m) || 0, y: Number(g.cy_m) || 0, floor_id: _flFloor, pts: null }; continue; }
        const m = middleOf(g.points_m);
        if (m) out[room] = { x: m[0], y: m[1], floor_id: _flFloor, pts: g.points_m };
      }
      return out;
    };
    /** The floor a device's position is on: its own, else its room's. */
    const _floorOf = (o) => {
      if (o.floor_id) return String(o.floor_id);
      const g = o.room && Object.prototype.hasOwnProperty.call(_geoM, o.room) ? _geoM[o.room] : null;
      return g ? String(g.floor_id || "main") : undefined;
    };
    /** No metres: each drawn room's middle on the drawing (its plan's traced outline). */
    const _roomMidsView = () => {
      const out = {};
      for (const m of renderMaps) {
        for (const [room, b] of Object.entries(m.room_bounds || {})) {
          if (out[room] || !b || !Array.isArray(b.points) || b.points.length < 3) continue;   // first map wins
          const mid = middleOf(b.points);
          if (mid) out[room] = _pt(m, mid[0], mid[1]);
        }
      }
      return out;
    };

    // ── The named devices, at their size on the screen ──
    // One device's marker never hides another's (the owner, 2026-12-14: "One beacon should never hide another, put
    // both in the label"), and one a step from another keeps its own spot (2026-12-22: "In a large room with lots of
    // space for individual location spotting of beacons, you code grabs a bunch and puts them together"). Devices
    // whose NAMES would touch were one group with one label per member, and in a room's fan of devices every name
    // touched the next: one list of them all. Now the one rule every map goes by (marker_groups.js layoutMarks, as the
    // Atlas and the Tilted map): each device its own dot at its spot, a steady size on the screen at any zoom; its
    // name beside it, stepping to another side or further out with a thin line back where names would meet (and off
    // the rooms' names and the map's edges); only dots that would overlap by more than half on the screen a group, a
    // chip with how many (and who beside it) that a tap opens round itself, each member named with a dashed line to
    // its own spot. Drawn in screen pixels under one transform into the drawing's units, so a dot is round even on a
    // single plan stretched to its box. Where a device stands is the same as before: this is the drawing only.
    // Sizes on the screen, in pixels (what they were on a 1000-pixel-wide map): a dot, a followed one's glow, how far
    // a followed one's drawing reaches, a group's chip, a name.
    const FLAT_PX = { r: 8, glow: 16, ink: 12, chip: 12, font: 13 };
    // How far inside the drawing's edge one placed outside it stands (a share of its width), and its ring: the Tilted
    // map's blue "outside the building" ring and words.
    const _EDGE = 0.012;
    const _outRing = (x, y, r, w) => `<circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="#38bdf8" stroke-width="${w}" opacity="0.85">`
      + `<title>${_esc(t("Outside the building — shown at the edge, actual distance is further out"))}</title></circle>`;
    if(!(ctx.state._2dOpenGroups instanceof Set)) ctx.state._2dOpenGroups = new Set();
    // What this map drew last time (which were one group, where each name stood), from one drawing to the next.
    if(!ctx.state._2dMarkMemo || typeof ctx.state._2dMarkMemo !== "object") ctx.state._2dMarkMemo = {};
    /** Screen pixels per unit of the drawing, across and down, as it shows now (its zoom, a host's, a single plan
     *  stretched to its box); null while it is not on the screen. */
    const _pxNow = () => {
      const svg = svgDiv && svgDiv.querySelector("svg");
      const r = svg && typeof svg.getBoundingClientRect === "function" ? svg.getBoundingClientRect() : null;
      if (!r || !(r.width > 0) || !(r.height > 0)) return null;
      if (!isStitched) return { sx: r.width, sy: r.height / vAspect };
      const k = Math.min(r.width, r.height / vAspect);
      return { sx: k, sy: k };
    };
    /** Before it is on the screen: as it was last measured, at this zoom; else a 1000-pixel-wide map (guess: a size
     *  it was never seen at, which the map does not remember its devices at). */
    const _pxGuess = () => {
      const z = _ownZoom(), b = ctx.state._2dPxBase;
      if (b && b.sx > 0 && b.sy > 0) return { sx: b.sx * z, sy: b.sy * z };
      return { sx: 1000 * z, sy: 1000 * z * (isStitched ? 1 : Math.min(4, Math.max(0.08, imgH / imgW))), guess: true };
    };
    let _drawnAt = null;
    const _objectsSVG = (P) => {
      const f1 = (v) => v.toFixed(1), fpx = FLAT_PX.font;
      const lblOf = (m) => MG.shortName(m.name, 22) + (m.isAway ? " " + t("(Away)") : "");
      // A shut chip's names beside it (MG.chipLabel: two or three, else the first and how many more), as a name reads.
      const chipText = (members) => MG.chipLabel(members.map(m => MG.shortName(m.name || "?", 22)), members.length);
      const nameBox = (text) => ({ hw: text.length * fpx * 0.3 + 2, hh: fpx * 0.6, gap: 2 });
      const L = MG.layoutMarks(_flatNamed.map(m => ({
        key: m.key, x: m.x * P.sx, y: m.y * P.sy, r: FLAT_PX.r, ink: m.isFollowed ? FLAT_PX.ink : FLAT_PX.r, chip: FLAT_PX.chip,
        name: m.name ? nameBox(lblOf(m)) : null,
        away: m.isAway, label: m.name, mk: m,
      })), { open: ctx.state._2dOpenGroups, px: 1, memo: P.guess ? null : ctx.state._2dMarkMemo,
             // In screen pixels at every size (px 1): its memo goes by how wide it shows.
             size: P.sx,
             chipName: (ms) => { const text = chipText(ms.map(q => q.mk)); return { text, ...nameBox(text) }; },
             over: _flatRoomNames.map(([x, y, room]) => {
               const hw = room.length * _fsRoom * P.sx * 0.3, hh = _fsRoom * P.sy * 0.6;
               return [x * P.sx - hw, y * P.sy - hh, x * P.sx + hw, y * P.sy + hh];
             }),
             // Nor past the map's edges (the plan's box, in screen pixels).
             bounds: [0, 0, P.sx, vAspect * P.sy] });
      const nameOf = new Map(L.labels.filter(n => n.kind === "name").map(n => [n.key, n]));
      const chipNameOf = new Map(L.labels.filter(n => n.kind === "chip").map(n => [n.key, n]));
      const line = (q, col, extra) => `<line x1="${f1(q[0])}" y1="${f1(q[1])}" x2="${f1(q[2])}" y2="${f1(q[3])}" stroke="${col}" `+
        `stroke-width="1.2" stroke-opacity="0.7" stroke-linecap="round" pointer-events="none"${extra || ""}/>`;
      let g = "";
      for (const d of L.dots) {
        const m = d.m.mk, n = nameOf.get(d.key), x = f1(d.x), y = f1(d.y);
        const col = m.isFollowed ? "#fbbf24" : "#5eead4";
        g += `<g data-obj-key="${_esc(m.key)}" style="cursor:pointer"${m.isAway ? ' opacity="0.55"' : ""}>`;
        if (d.leg) g += line(d.leg, col, ' stroke-dasharray="3,2"');
        if (m.outside) g += _outRing(x, y, FLAT_PX.glow + 3, 2);
        if (m.isFollowed) {
          g += `<circle cx="${x}" cy="${y}" r="${FLAT_PX.glow}" fill="#fbbf24" fill-opacity="0.15"/>`;
          g += `<circle cx="${x}" cy="${y}" r="${FLAT_PX.r}" fill="#fbbf24" stroke="#071008" stroke-width="1.5"/>`;
        } else {
          g += `<circle cx="${x}" cy="${y}" r="${FLAT_PX.r}" fill="#5eead4" stroke="#071008" stroke-width="1.5" opacity="0.9"/>`;
        }
        if (n) {
          if (n.leader) g += line(n.leader, col, ` data-name-leader="${_esc(m.key)}"`);
          // The name's whole box takes a tap (MG.hitBox), not only its letters: a tap between them fell through to a
          // receiver under it.
          const nb = nameBox(lblOf(m));
          g += MG.hitBox(n.x, n.y, nb.hw, nb.hh);
          g += `<text x="${f1(n.x)}" y="${f1(n.y + fpx * 0.35)}" text-anchor="middle" fill="${col}" font-size="${fpx}" font-weight="600"`+
            `${m.isFollowed ? "" : ' opacity="0.85"'}>${_esc(lblOf(m))}</text>`;
        }
        g += `</g>`;
      }
      for (const c of L.chips) {
        const members = c.ms.map(q => q.mk);
        const clr = members.some(m => m.isFollowed) ? "#fbbf24" : "#5eead4";
        const names = members.map(m => (m.name || "?") + (m.isAway ? " " + t("(Away)") : "")).join(", ");
        const say = c.open ? t("Tap to put them back together")
          : t("{n} devices too close to show apart: {names}. Tap to show each one.", { n: c.n, names });
        const n = chipNameOf.get(c.key), away = members.every(m => m.isAway);
        g += `<g data-obj-key="${_esc(c.key)}" data-group="${c.n}" data-group-key="${_esc(c.key)}" role="button" tabindex="0" `+
          `aria-label="${_esc(say)}" style="cursor:pointer"><title>${_esc(say)}</title>`;
        if (n) {
          if (n.leader) g += line(n.leader, clr, ` data-name-leader="${_esc(c.key)}"`);
          const nb = nameBox(n.text);
          g += MG.hitBox(n.x, n.y, nb.hw, nb.hh);
          g += `<text data-group-name="${_esc(c.key)}" x="${f1(n.x)}" y="${f1(n.y + fpx * 0.35)}" text-anchor="middle" fill="${clr}" `+
            `font-size="${fpx}" font-weight="600"${away ? ' opacity="0.55"' : ""}>${_esc(n.text)}</text>`;
        }
        g += `<g transform="translate(${f1(c.x)} ${f1(c.y)})"${away ? ' opacity="0.55"' : ""}>`+
          `${MG.chipSVG(c.n, FLAT_PX.chip, clr, c.open, 12)}</g></g>`;
      }
      return g;
    };
    /** The devices' layer laid out again for the size the map shows at now (after it is on the screen, each zoom, a
     *  tap on a chip, a resize); left as it is when that has not changed. Not on the screen yet: once it has a size
     *  (marker_groups.js onResize, on svgDiv, which every new drawing goes into: shown, or its window or panel
     *  sized). */
    const _relayoutOnSize = () => _relayout();
    const _relayout = (force = false) => {
      const layer = svgDiv && svgDiv.querySelector('g[data-role="flat-objects"]');
      if (!layer) return;
      const P = _pxNow();
      if (!P) return;
      // The size it shows at for its own zoom 1; in a host that zooms it, that size is the host's to change.
      if (!hostZooms) ctx.state._2dPxBase = { sx: P.sx / _ownZoom(), sy: P.sy / _ownZoom() };
      if (!force && _drawnAt && Math.abs(_drawnAt.sx - P.sx) <= P.sx * 0.02 && Math.abs(_drawnAt.sy - P.sy) <= P.sy * 0.02) return;
      _drawnAt = P;
      layer.setAttribute("transform", `scale(${1 / P.sx} ${1 / P.sy})`);
      layer.innerHTML = _objectsSVG(P);
    };
    let _relayQueued = false;
    const _relayoutSoon = () => {
      if (_relayQueued || typeof requestAnimationFrame !== "function") return;
      _relayQueued = true;
      requestAnimationFrame(() => { _relayQueued = false; _relayout(); });
    };

    // Build SVG content — viewBox="0 0 1 {aspect}" with xMidYMid meet
    // for correct aspect ratio in stitched mode.
    const vAspect = isStitched ? (wH / wW) : 1;
    // What buildSVG found to draw for the devices' layer (_objectsSVG): the named devices, the rooms' names.
    let _flatNamed = [], _flatRoomNames = [];
    const buildSVG = () => {
      _flatRoomNames = [];
      let s = `<svg viewBox="0 0 1 ${_f(vAspect)}" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="${isStitched ? "xMidYMid meet" : "none"}" width="100%" height="100%" style="display:block">`;
      s += `<rect x="0" y="0" width="1" height="${_f(vAspect)}" fill="#0d1f12"/>`;

      // ── Radio Map heatmap layer ─────────────────────────────────────────
      if (F.radioMap && _radioMapMod && _calPoints && _calPoints.length && _radioMapMod.floorHeatmapSVG) {
        // Apply user gain/contrast before rendering
        if (_radioMapMod.setUserGainContrast) {
          _radioMapMod.setUserGainContrast(ctx.state._heatGain ?? ctx.state.settings?.heatmap_gain ?? 0, ctx.state._heatContrast ?? ctx.state.settings?.heatmap_contrast ?? 0);
        }
        // Prefer model-based heatmap (scanner positions + physics)
        let floorSvg = "";
        if (_radioMapMod.modelFloorHeatmapSVG) {
          if (_radioMapMod.setFabricWorld) _radioMapMod.setFabricWorld(_fabricW2d);
          floorSvg = _radioMapMod.modelFloorHeatmapSVG(renderMaps, _mapPts, _toView, wBB, ctx.state.settings, visible, liveSnap, ctx.state.model);
        }
        if (!floorSvg && _radioMapMod.floorHeatmapSVG) {
          floorSvg = _radioMapMod.floorHeatmapSVG(_calPoints, renderMaps, _mapPts, _toView, wBB, _radioMapScanner, visible, ctx.state.model);
        }
        if (floorSvg) s += floorSvg;
      }

      // ── Distortion Map layer (deformation grid with heatmap colors) ─────
      // Replaces the heatmap when active — same colors, grid geometry shows distortion
      if (F.distortion && !F.radioMap && _radioMapMod && _calPoints && _calPoints.length) {
        if (_radioMapMod.setUserGainContrast) {
          _radioMapMod.setUserGainContrast(ctx.state._heatGain ?? ctx.state.settings?.heatmap_gain ?? 0, ctx.state._heatContrast ?? ctx.state.settings?.heatmap_contrast ?? 0);
        }
        const dmSvg = _radioMapMod.floorDistortionSVG(_calPoints, renderMaps, _mapPts, _toView, wBB, visible, ctx.state.model);
        if (dmSvg) s += dmSvg;
      }

      // ── Room boundaries ─────────────────────────────────────────────────
      if (F.rooms) {
        if (_fabricRooms2d && _fabricRooms2d.length) {
          for (const [room, fr] of _fabricRooms2d) {
            const color = roomColorFn(room);
            const vpts = fr.pts.map(([wx, wy]) => _fabricPt2d(wx, wy));
            const pp = vpts.map(([vx, vy]) => `${_f(vx)},${_f(vy)}`).join(" ");
            s += `<polygon points="${pp}" fill="${color}" fill-opacity="0.12" stroke="${color}" stroke-width="${_sw}" stroke-opacity="0.7"/>`;
            const vcx = vpts.reduce((a, p) => a + p[0], 0) / vpts.length;
            const vcy = vpts.reduce((a, p) => a + p[1], 0) / vpts.length;
            s += `<text x="${_f(vcx)}" y="${_f(vcy)}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="${_fsRoom}" font-weight="600" opacity="0.8">${_esc(room)}</text>`;
            _flatRoomNames.push([vcx, vcy, String(room)]);
          }
        } else {
        for (const m of renderMaps) {
          for (const [room, b] of Object.entries(m.room_bounds || {})) {
            if (!b || b.type !== "poly" || !Array.isArray(b.points) || b.points.length < 3) continue;
            const color = roomColorFn(room);
            const pp = b.points.map(p => { const [vx, vy] = _pt(m, p[0], p[1]); return `${_f(vx)},${_f(vy)}`; }).join(" ");
            s += `<polygon points="${pp}" fill="${color}" fill-opacity="0.12" stroke="${color}" stroke-width="${_sw}" stroke-opacity="0.7"/>`;
            const cx = b.points.reduce((a, p) => a + p[0], 0) / b.points.length;
            const cy = b.points.reduce((a, p) => a + p[1], 0) / b.points.length;
            const [vcx, vcy] = _pt(m, cx, cy);
            s += `<text x="${_f(vcx)}" y="${_f(vcy)}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="${_fsRoom}" font-weight="600" opacity="0.8">${_esc(room)}</text>`;
            _flatRoomNames.push([vcx, vcy, String(room)]);
          }
        }
        }
      }

      // ── Scanners ────────────────────────────────────────────────────────
      if (F.scanners) {
        for (const m of renderMaps) {
          for (const r of (m.receivers || [])) {
            const [px, py] = _pt(m, r.x != null ? r.x : 0.5, r.y != null ? r.y : 0.5);
            const src = r.source || r.id || "";
            const liveR = liveRadioMap[src];
            const isOnline = !!liveR;
            const rxColor = isOnline ? "#52b788" : "#4a6052";
            // Matches the iso view's radio marker exactly — see overview.js.
            // ACTIVE means the radio TRANSMITS (sends SCAN_REQ); PASSIVE only
            // listens. Not `connectable`, not `scanning`. Only a confirmed
            // "active" is red: "auto" and null are not claims either way.
            const rxActive = isOnline && liveR.scan_mode === "active";
            const rxInner = rxActive ? "#f87171" : rxColor;
            const rxMode = (isOnline && liveR.scan_mode)
              ? ` · ${liveR.scan_mode === "active" ? "active, transmitting" : liveR.scan_mode === "passive" ? "passive, listening" : liveR.scan_mode}`
              : "";
            const rxFull = r.label || (liveR && liveR.name) || r.source || "radio";
            const rxShort = _esc((_sid(src) || rxFull.substring(0,3)).toUpperCase());
            const rxSrc2d = _esc(src);
            // Compact: small radio glyph + 2-3 char id; full name on hover (title).
            s += `<g data-scanner-src="${rxSrc2d}" style="cursor:pointer"><title>${_esc(rxFull)} ${isOnline?"● online":"○ offline"}${_esc(rxMode)}</title>`;
            s += `<circle cx="${_f(px)}" cy="${_f(py)}" r="${_mkR*1.8}" fill="none" stroke="${rxColor}" stroke-width="${_sw*0.5}" opacity="0.3"/>`;
            // The blink: CSS (styles.css lv-blink), as on the Tilted map; reduce motion, the red ring steady.
            s += rxActive
              ? `<circle${prefersStill() ? "" : ` class="lv-blink"`} cx="${_f(px)}" cy="${_f(py)}" r="${_mkR}" fill="none" stroke="${rxInner}" stroke-width="${_sw*0.9}"/>`
              : `<circle cx="${_f(px)}" cy="${_f(py)}" r="${_mkR}" fill="none" stroke="${rxColor}" stroke-width="${_sw*0.7}" opacity="0.6"/>`;
            s += `<circle cx="${_f(px)}" cy="${_f(py)}" r="${_mkR*0.5}" fill="${rxColor}" opacity="0.9"/>`;
            s += `<text x="${_f(px)}" y="${_f(py - _mkR*2.4)}" text-anchor="middle" fill="${rxColor}" font-size="${_fsScan*0.85}" font-weight="700">${rxShort}</text>`;
            s += `</g>`;
          }
        }
      }

      // ── Where each device stands ─────────────────────────────────────────
      // The one rule every map goes by (room_spot.js placeDevices, as the Tilted map, the Atlas and Live Aboard): the
      // server's position, in metres, where it has one on this floor; else its own spot inside its room (the first at
      // the room's middle, the next stepping out round it, clear of every device with a position and of each other).
      // Every device used to stand on a made-up spiral round the mean of its room's corners, never at its position,
      // and that mean can fall outside an L-shaped room. A house with no scale has no metres (no world gauge): there a
      // device known by its room stands at the room's middle, and marker_groups.js makes those one chip.
      const cands = [];
      for (const o of objects) {
        const isTagged = !!(o.user_label || o.identified);
        const isFollowed = !!(ctx.actions.followedHas && (ctx.actions.followedHas(o.address || "") || ctx.actions.followedHas(o.key || "")));
        if (!F.tagged && isTagged && !isFollowed) continue;
        if (!F.unknown && !isTagged && !isFollowed) continue;
        if (_quietMode && !isTagged && !isFollowed) continue;
        cands.push({ o, isTagged, isFollowed });
      }
      const placedAt = new Map();
      if (_metric) {
        const P = placeDevices(cands.map(c => c.o), _roomMidsM(), _floorOf);
        for (const [o, at] of P) if (at.floor_id === _flFloor) placedAt.set(o, { xy: _mToView(at.x, at.y), by: at.by });
      } else {
        const mids = _roomMidsView();
        for (const c of cands) if (c.o.room && mids[c.o.room]) placedAt.set(c.o, { xy: mids[c.o.room], by: "room" });
      }
      // The opt-in report, once a page load each: a device placed by its position, one placed by its room.
      if (ctx.state.dataMode === "live" && ctx.actions.telemetryOnce) {
        for (const by of new Set([...placedAt.values()].map(v => v.by))) ctx.actions.telemetryOnce("overview_ui:flat_place_" + by);
      }

      const _flatMarks = [];
      // One placed beyond the drawing (the server's position outside the plans) stands at its edge, ringed, as on the
      // Tilted map (room_spot.js atEdge): it was drawn at its true spot, off the map, so not at all.
      const edgeBox = [_EDGE, _EDGE, 1 - _EDGE, vAspect - _EDGE];
      for (const { o, isTagged, isFollowed } of cands) {
        const at = placedAt.get(o);
        if (!at) continue;
        const edge = atEdge(at.xy[0], at.xy[1], edgeBox), px = edge.x, py = edge.y;
        // Ringed "outside the building" only for the server's position: a room reaching past this floor's plan puts a
        // spot in it beyond the drawing too, and that one is in the house (at the edge, no ring).
        const outside = edge.outside && at.by === "position";
        // Placed first, drawn after (below).
        const name = deviceName(o, "");
        const isAway = !!(ctx.helpers.isAway && ctx.helpers.awayTimeoutS
          && ctx.helpers.isAway(o, ctx.helpers.awayTimeoutS(ctx.state.settings)));
        _flatMarks.push({ key: o.key || o.address || o.entity_id || "", o, x: px, y: py, name, isAway, isFollowed, isTagged, outside });
      }

      // Nameless dots first, never grouped: they cover no name.
      for (const m of _flatMarks) {
        if (m.isFollowed || m.isTagged) continue;
        s += `<g data-obj-key="${_esc(m.key)}" style="cursor:pointer">`;
        if (m.outside) s += _outRing(_f(m.x), _f(m.y), _f(_dotR * 1.6), _f(_sw * 0.6));
        s += `<circle cx="${_f(m.x)}" cy="${_f(m.y)}" r="${_dotR*0.7}" fill="#f59e0b" stroke="#071008" stroke-width="${_sw*0.3}" opacity="0.5"/>`;
        s += `</g>`;
      }
      // The named ones over them, laid out for the size the map shows at (_objectsSVG; _relayout again on the screen).
      _flatNamed = _flatMarks.filter(m => m.isFollowed || m.isTagged);
      const P = _pxGuess();
      _drawnAt = P;
      s += `<g data-role="flat-objects" transform="scale(${1 / P.sx} ${1 / P.sy})">${_objectsSVG(P)}</g>`;

      s += `</svg>`;
      return s;
    };

    // ── DOM construction ──
    const outer = document.createElement("div");
    outer.style.cssText = "margin-bottom:16px";

    // Experimental badge
    const badge2d = document.createElement("div");
    badge2d.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:8px";
    badge2d.innerHTML = `<span style="font-size:10px;padding:1px 6px;border-radius:4px;background:#422006;color:#fbbf24;border:1px solid #92400e;font-weight:700">EXPERIMENTAL</span><span style="font-size:12px;color:#94a3b8">${t("Flat map")}</span>`;
    outer.appendChild(badge2d);

    // Filter toggles
    const filterBar = document.createElement("div");
    filterBar.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px";

    let _updateScannerBar = null; // set later if radio map enabled
    const makeFilterBtn = (key, label, color) => {
      const btn = document.createElement("button");
      btn.className = "btn inline";
      const update = () => {
        btn.style.cssText = F[key]
          ? `font-size:11px;padding:2px 8px;background:${color}22;border-color:${color};color:${color};font-weight:600`
          : "font-size:11px;padding:2px 8px;color:#64748b;border-color:#334155";
        btn.textContent = (F[key] ? "\u25C9 " : "\u25CB ") + label;
      };
      update();
      btn.addEventListener("click", () => {
        F[key] = !F[key];
        update();
        svgDiv.innerHTML = buildSVG();
        // Update scanner selector visibility when Radio Map toggled
        if (key === "radioMap" && _updateScannerBar) _updateScannerBar();
      });
      return btn;
    };

    // View-mode toggle — this top-down overhead is the default; flip to 3D stack.
    const viewTo3d = document.createElement("button");
    viewTo3d.className = "btn inline";
    viewTo3d.style.cssText = "font-size:11px;padding:2px 8px;color:#94a3b8;border-color:#334155";
    viewTo3d.textContent = "◈ " + t("Tilted map");
    viewTo3d.title = t("Switch to the Tilted map, your floors stacked");
    viewTo3d.addEventListener("click", async () => {
      viewTo3d.disabled = true;
      try { await ctx.actions.settingsSet({ overview_2d_mode: false }); }
      catch(e){ viewTo3d.disabled = false; if(ctx.toast) ctx.toast(t("Failed to switch view"), true); }
    });
    filterBar.appendChild(viewTo3d);
    const sepView = document.createElement("span");
    sepView.style.cssText = "width:1px;height:16px;background:#334155;margin:0 2px";
    filterBar.appendChild(sepView);

    // Layer toggles: room lines
    filterBar.appendChild(makeFilterBtn("rooms", t("Rooms"), "#60a5fa"));
    // Separator
    const sep2d = document.createElement("span");
    sep2d.style.cssText = "width:1px;height:16px;background:#334155;margin:0 2px";
    filterBar.appendChild(sep2d);
    filterBar.appendChild(makeFilterBtn("scanners", t("Scanners"), "#52b788"));
    filterBar.appendChild(makeFilterBtn("tagged", t("Tagged"), "#5eead4"));
    filterBar.appendChild(makeFilterBtn("unknown", t("Unknown"), "#f59e0b"));

    // ── Radio Map & Distortion Map toggles (experimental, gated behind settings) ──
    if (_radioMapOn || _distortionOn) {
      const sep2d2 = document.createElement("span");
      sep2d2.style.cssText = "width:1px;height:16px;background:#334155;margin:0 2px";
      filterBar.appendChild(sep2d2);
      if (_radioMapOn) filterBar.appendChild(makeFilterBtn("radioMap", t("Radio Map"), "#e879f9"));
      if (_distortionOn) filterBar.appendChild(makeFilterBtn("distortion", t("Signal distortion"), "#fb923c"));
    }
    filterBar.appendChild(helpBtn("overview_2d_controls"));
    outer.appendChild(filterBar);

    // Scanner selector for per-scanner radio map (shown when radio map is active)
    const scannerBar = document.createElement("div");
    scannerBar.style.cssText = "display:none;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px";
    if (_radioMapOn) {
      _updateScannerBar = () => {
        if (!F.radioMap) { scannerBar.style.display = "none"; return; }
        scannerBar.style.display = "flex";
        scannerBar.innerHTML = "";
        const lbl = document.createElement("span");
        lbl.style.cssText = "font-size:11px;color:#94a3b8";
        lbl.textContent = t("Scanner:");
        scannerBar.appendChild(lbl);
        // "Combined" button
        const combBtn = document.createElement("button");
        combBtn.className = "btn inline";
        combBtn.style.cssText = !_radioMapScanner
          ? "font-size:10px;padding:2px 8px;background:#0a2a1a;border-color:#e879f9;color:#e879f9;font-weight:700"
          : "font-size:10px;padding:2px 8px;color:#64748b";
        combBtn.textContent = t("Combined");
        combBtn.addEventListener("click", () => {
          _radioMapScanner = null;
          ctx.state._2dRadioMapScanner = null;
          _updateScannerBar();
          svgDiv.innerHTML = buildSVG();
        });
        scannerBar.appendChild(combBtn);
        // Per-scanner buttons (from calibration data)
        const calScanners = ctx.state._2dCalScanners || [];
        for (const sc of calScanners) {
          const btn = document.createElement("button");
          btn.className = "btn inline";
          const isActive = _radioMapScanner === sc.source;
          btn.style.cssText = isActive
            ? "font-size:10px;padding:2px 8px;background:#0a2a1a;border-color:#e879f9;color:#e879f9;font-weight:700"
            : "font-size:10px;padding:2px 8px;color:#64748b";
          btn.textContent = (sc.name || sc.source).substring(0, 20);
          btn.addEventListener("click", () => {
            _radioMapScanner = sc.source;
            ctx.state._2dRadioMapScanner = sc.source;
            _updateScannerBar();
            svgDiv.innerHTML = buildSVG();
          });
          scannerBar.appendChild(btn);
        }
      };
      _updateScannerBar();
    }
    outer.appendChild(scannerBar);

    // ── Heatmap Gain & Contrast sliders ──────────────────────────────────
    const heatCtrlBar = document.createElement("div");
    heatCtrlBar.style.cssText = "display:none;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;padding:6px 10px;background:#0a1a12;border:1px solid #1a4228;border-radius:8px";
    if (_radioMapOn) {
      // Initialize from what the heatmap draws with now (a slider moved and not
      // saved yet: the Overview's poll draws this map again every 20 s), else
      // from settings or defaults.
      const _hGain = ctx.state._heatGain ?? ctx.state.settings?.heatmap_gain ?? 0;
      const _hContrast = ctx.state._heatContrast ?? ctx.state.settings?.heatmap_contrast ?? 0;

      const gainSlider = document.createElement("input");
      gainSlider.type = "range"; gainSlider.min = "-20"; gainSlider.max = "20"; gainSlider.step = "1";
      gainSlider.value = String(_hGain);
      gainSlider.style.cssText = "width:100px;accent-color:#e879f9";
      const gainLbl = document.createElement("span");
      gainLbl.style.cssText = "font-size:10px;color:#d8b4fe;min-width:55px";
      gainLbl.textContent = t("Gain: {v} dB", { v: (_hGain > 0 ? "+" : "") + _hGain });

      const contrastSlider = document.createElement("input");
      contrastSlider.type = "range"; contrastSlider.min = "-15"; contrastSlider.max = "15"; contrastSlider.step = "1";
      contrastSlider.value = String(_hContrast);
      contrastSlider.style.cssText = "width:100px;accent-color:#e879f9";
      const contrastLbl = document.createElement("span");
      contrastLbl.style.cssText = "font-size:10px;color:#d8b4fe;min-width:75px";
      contrastLbl.textContent = t("Contrast: {v}", { v: (_hContrast > 0 ? "+" : "") + _hContrast });

      const saveBtn = document.createElement("button");
      saveBtn.className = "btn inline";
      saveBtn.style.cssText = "font-size:10px;padding:2px 8px;color:#52b788;border-color:#2d6a4f";
      saveBtn.textContent = t("Save");
      saveBtn.addEventListener("click", async () => {
        try {
          await ctx.actions.settingsSet({
            heatmap_gain: parseInt(gainSlider.value, 10),
            heatmap_contrast: parseInt(contrastSlider.value, 10),
          });
          ctx.toast(t("Heatmap settings saved"));
        } catch(e) { ctx.toast(t("Failed to save"), true); }
      });

      const _updateHeat = () => {
        const g = parseInt(gainSlider.value, 10);
        const c = parseInt(contrastSlider.value, 10);
        gainLbl.textContent = t("Gain: {v} dB", { v: (g > 0 ? "+" : "") + g });
        contrastLbl.textContent = t("Contrast: {v}", { v: (c > 0 ? "+" : "") + c });
        // Apply gain/contrast to the heatmap module
        if (_radioMapMod && _radioMapMod.setHatchRange) {
          // Store in state for buildSVG to use
          ctx.state._heatGain = g;
          ctx.state._heatContrast = c;
          svgDiv.innerHTML = buildSVG();
        }
      };
      gainSlider.addEventListener("input", _updateHeat);
      contrastSlider.addEventListener("input", _updateHeat);

      heatCtrlBar.appendChild(document.createTextNode(""));
      heatCtrlBar.append(
        gainLbl, gainSlider,
        contrastLbl, contrastSlider,
        saveBtn,
      );

      // Show/hide with radio map toggle
      const origUpdateScanner = _updateScannerBar;
      if (origUpdateScanner) {
        const wrappedUpdate = () => {
          origUpdateScanner();
          heatCtrlBar.style.display = F.radioMap ? "flex" : "none";
        };
        _updateScannerBar = wrappedUpdate;
        wrappedUpdate();
      } else {
        heatCtrlBar.style.display = F.radioMap ? "flex" : "none";
      }
    }
    outer.appendChild(heatCtrlBar);

    // Floor / Map selector (only if multiple visible maps)
    if(multiFloor){
      const mapBar = document.createElement("div");
      mapBar.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px";

      // Group maps by floor for the selector
      const haFloors = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
      const floorGroups = new Map(); // floorLabel → [mapIndex, ...]
      for(let mi = 0; mi < visible.length; mi++){
        const m = visible[mi];
        const floorId = m.stack?.floor_id || m.floor_id || "";
        const haFlr = haFloors.find(f => String(f.id) === String(floorId));
        const flLbl = haFlr ? (haFlr.name || haFlr.id) : (m.name || m.id || t("Map {n}", { n: mi + 1 }));
        if(!floorGroups.has(flLbl)) floorGroups.set(flLbl, []);
        floorGroups.get(flLbl).push(mi);
      }

      // If we have distinct floors, show floor buttons; otherwise fall back to map buttons
      const useFloors = floorGroups.size > 1 || (floorGroups.size === 1 && [...floorGroups.values()][0].length > 1);
      const lbl = document.createElement("span");
      lbl.style.cssText = "font-size:12px;color:#94a3b8";
      lbl.textContent = useFloors ? t("Floor:") : t("Map:");
      mapBar.appendChild(lbl);

      if(useFloors){
        for(const [floorName, mapIndices] of floorGroups){
          const isActive = mapIndices.includes(focusIdx);
          const fbtn = document.createElement("button");
          fbtn.className = "btn inline";
          fbtn.style.cssText = isActive
            ? "font-size:11px;padding:2px 10px;background:#0a2a1a;border-color:#52b788;color:#52b788;font-weight:700"
            : "font-size:11px;padding:2px 10px;color:#94a3b8";
          fbtn.textContent = floorName;
          const firstIdx = mapIndices[0];
          fbtn.addEventListener("click", () => {
            ctx.state._2dFocusIdx = firstIdx;
            ctx.state._2dZoom = 1.0;
            ctx.state._2dPanX = 0;
            ctx.state._2dPanY = 0;
            ctx.actions.renderRooms();
          });
          mapBar.appendChild(fbtn);
          // If this floor has multiple maps and is active, show sub-buttons
          if(isActive && mapIndices.length > 1){
            for(const mi of mapIndices){
              const m = visible[mi];
              const sbtn = document.createElement("button");
              sbtn.className = "btn inline";
              sbtn.style.cssText = mi === focusIdx
                ? "font-size:10px;padding:1px 6px;background:#0a2a1a;border-color:#94a3b8;color:#e2e8f0;font-weight:600"
                : "font-size:10px;padding:1px 6px;color:#64748b";
              sbtn.textContent = m.name || m.id;
              const idx = mi;
              sbtn.addEventListener("click", () => {
                ctx.state._2dFocusIdx = idx;
                ctx.state._2dZoom = 1.0;
                ctx.state._2dPanX = 0;
                ctx.state._2dPanY = 0;
                ctx.actions.renderRooms();
              });
              mapBar.appendChild(sbtn);
            }
          }
        }
      } else {
        // Fallback: individual map buttons
        for(let mi = 0; mi < visible.length; mi++){
          const m = visible[mi];
          const mbtn = document.createElement("button");
          mbtn.className = "btn inline";
          mbtn.style.cssText = mi === focusIdx
            ? "font-size:11px;padding:2px 10px;background:#0a2a1a;border-color:#52b788;color:#52b788;font-weight:700"
            : "font-size:11px;padding:2px 10px;color:#94a3b8";
          mbtn.textContent = m.name || m.id || t("Map {n}", { n: mi + 1 });
          const idx = mi;
          mbtn.addEventListener("click", () => {
            ctx.state._2dFocusIdx = idx;
            ctx.state._2dZoom = 1.0;
            ctx.state._2dPanX = 0;
            ctx.state._2dPanY = 0;
            ctx.actions.renderRooms();
          });
          mapBar.appendChild(mbtn);
        }
      }
      outer.appendChild(mapBar);
    }

    // SVG container with zoom/pan
    const svgWrap = document.createElement("div");
    svgWrap.setAttribute("data-flat-map", "");
    svgWrap.style.cssText = "position:relative;overflow:hidden;border-radius:8px;background:#071008;cursor:grab;width:100%";
    // Compute aspect-ratio container height: fill width, maintain aspect ratio
    const aspectPct = isStitched
      ? (wH / wW * 100).toFixed(2)
      : (imgH / imgW * 100).toFixed(2);
    // Clamp only guards against a near-zero/degenerate ratio — buildSVG() stretches
    // to fill this box exactly, so a real elongated plan (long strip or tall
    // portrait) must keep its true proportions rather than being pulled toward square.
    svgWrap.style.paddingBottom = `${Math.min(400, Math.max(8, aspectPct))}%`;

    const svgDiv = document.createElement("div");
    svgDiv.style.cssText = `position:absolute;top:0;left:0;width:100%;height:100%;transform-origin:0 0`;
    svgDiv.innerHTML = buildSVG();
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => _relayout());
    MG.onResize(svgDiv, _relayoutOnSize);

    // Zoom and pan: pan_zoom.js, as Mapping and Calibration (wheel to the pointer, drag, pinch, double-tap or 0 to
    // reset, arrows and + / -), kept from one drawing to the next (the poll draws this map again). It followed one
    // pointer only, zoomed by wheel alone and held every touch (touch-action none), so a phone could neither pinch it
    // nor scroll the page past it. Here one finger scrolls the page until the map is zoomed in (pageScroll), then
    // moves the map; two fingers always pinch; − and + do it by tap.
    // In a host that zooms it (hostZooms), none: the host's zoom is the one.
    const pz = hostZooms ? { moved: () => false } : attachPanZoom(svgWrap, svgDiv, {
      // The Overview tab's, and Pure Live's classic side's: a slot each, so one never drops the other's listeners.
      slot: ctx.state.view === "purelive" ? "overview-flat-live" : "overview-flat", pageScroll: true, minScale: 0.5, maxScale: 8,
      initial: { scale: ctx.state._2dZoom, tx: ctx.state._2dPanX, ty: ctx.state._2dPanY },
      onChange: (st) => {
        ctx.state._2dZoom = st.scale; ctx.state._2dPanX = st.tx; ctx.state._2dPanY = st.ty;
        _relayoutSoon();
      },
      // The opt-in report, once a page load each: how the Flat map was zoomed (wheel, pinch, keys, button).
      onZoom: (way) => { if (ctx.actions.telemetryOnce) ctx.actions.telemetryOnce("overview_ui:flat_zoom_" + way); },
    });

    // The zoom buttons: −, Reset zoom, + (finger-sized on a touch screen: styles.css .flat-zoom), in a row of their own
    // right above the drawing, outside it. Laid over the drawing's top right they covered names and receivers there,
    // which one finger can't move out from under them before the map is zoomed in; at the end of the layer buttons'
    // row they were out of sight above a map that fills a phone's screen. None in a host that zooms the map itself.
    const zoomBar = document.createElement("div");
    zoomBar.className = "flat-zoom";
    zoomBar.style.cssText = "display:flex;justify-content:flex-end;gap:4px;align-items:center;margin-bottom:6px";
    const zoomBtn = (text, title, onclick) => {
      const b = document.createElement("button");
      b.className = "btn inline";
      b.style.cssText = "font-size:11px;padding:2px 8px;color:#94a3b8";
      b.textContent = text;
      if (title) { b.title = title; b.setAttribute("aria-label", title); }
      b.addEventListener("click", onclick);
      zoomBar.appendChild(b);
      return b;
    };
    if (!hostZooms) {
      zoomBtn("−", t("Zoom out"), () => pz.zoomBy(1 / 1.25));
      const resetBtn = zoomBtn(t("Reset zoom"), "", () => {
        pz.reset();
        if (ctx.actions.telemetryOnce) ctx.actions.telemetryOnce("overview_ui:flat_zoom_button");
      });
      resetBtn.setAttribute("data-flat-reset", "");
      zoomBtn("+", t("Zoom in"), () => pz.zoomBy(1.25));
    }

    // A group's chip: a tap, or Enter, opens it round itself, a tap on it again closes it.
    const _toggleGroup = (chip) => {
      const open = ctx.state._2dOpenGroups, k = chip.getAttribute("data-group-key");
      if (open.has(k)) open.delete(k); else open.add(k);
      _relayout(true);
    };
    svgDiv.addEventListener("keydown", (e) => {
      const chip = e.target && e.target.closest ? e.target.closest("[data-group-key]") : null;
      if (!chip || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      _toggleGroup(chip);
    });
    // A tap or a click: the thing drawn on top where it landed takes it, on a mouse and a finger alike
    // (marker_groups.js hitOf, the Tilted map's rule too). It asked "a receiver here?" before "a device here?", and a
    // finger that moved a little made the map hold the pointer, so its tap reached nothing. A press that moved the
    // map is no tap (pan_zoom.js moved).
    svgDiv.addEventListener("click", (e) => {
      if (pz.moved()) return;
      const hit = MG.hitOf(e.target);
      if (!hit) return;
      if (hit.kind === "group") { _toggleGroup(hit.el); return; }
      if (hit.kind === "receiver") {
        const radio = hit.key && liveRadios.find(r => r.source === hit.key);
        if (radio) ctx.actions.showScannerDetail(radio);
        return;
      }
      if (hit.kind === "device" && hit.key) {
        const objKey = hit.key;
        const obj = objects.find(o =>
          (o.key||"") === objKey || (o.address||"") === objKey || (o.entity_id||"") === objKey);
        if (obj) ctx.actions.showObjectDetail(obj);
      }
    });

    svgWrap.appendChild(svgDiv);
    if (!hostZooms) outer.appendChild(zoomBar);
    outer.appendChild(svgWrap);

    return outer;
  }
