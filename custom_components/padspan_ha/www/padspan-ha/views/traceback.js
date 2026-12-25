// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * Traceback — NVR-style playback of object movement history on the 3D iso map.
 * Extracted from overview.js into its own dedicated tab.
 */

// Shared stack transform (P2-5); query inherited from our own module URL so
// the ?b= cache-buster propagates (see docs/06_UI_CACHE_BUSTING.md).
const { deviceName } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// A big crowd's strangers not heard for 15 minutes, asked for when this screen opens (views/held_objects.js).
const HELD = await import(`./held_objects.js${new URL(import.meta.url).search}`);
// Its words in the panel's language (views/i18n.js; English is the key).
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`);
const { mapXform, fabricWorldRooms, worldGauge, metresToWorld } =
  await import(`./stack_transform.js${new URL(import.meta.url).search}`);
// Keyed morph for the current-frame object markers — see its own header for
// why: without it, every marker teleports to its new spot each frame instead
// of gliding, the same problem overview.js's iso map had.
const { mergeObjectLayer, endlessAnimations, prefersStill } =
  await import(`./iso_motion.js${new URL(import.meta.url).search}`);
// Insights and Busy Times read the same TracebackStore history this tab plays
// back, so they live here as modes instead of as tabs of their own (the owner,
// 2026-09-23). Each keeps its own module and cache; this tab only mounts it.
const insightsView =
  await import(`./insights.js${new URL(import.meta.url).search}`);
const busyTimesView =
  await import(`./busy_times.js${new URL(import.meta.url).search}`);
// Full house activity — the Pro option that plays the whole house back on the
// Atlas map (see house_activity.js's header).
const houseActivity =
  await import(`./house_activity.js${new URL(import.meta.url).search}`);
const { addonAllowed, addonUsedSeen } =
  await import(`./editions.js${new URL(import.meta.url).search}`);

/** Open Traceback on one object over one window (a guest stay's report):
 *  preset = {key, start_ms, end_ms, name?}; render() uses it up once. */
export function openTracebackFor(ctx, preset) {
  ctx.state._tracebackPreset = preset;
  ctx.state.view = "traceback";
  ctx.actions.renderRooms();
}

/** Playback stopped: no tick runs again, the animation frame it asked for is cancelled. */
function _endPlayback(tb) {
  tb.playing = false;
  tb._playGen = (tb._playGen || 0) + 1;
  if (tb._animTimer) { cancelAnimationFrame(tb._animTimer); tb._animTimer = null; }
}

/** A rolling window ("last 15 min": no fixed end) moves with the clock. A read of it older than a tenth of its
 *  length, and at least a minute, no longer reaches now: the next poll or redraw reads it again. */
function _rollingStale(readAt, lengthS) {
  return Date.now() / 1000 - readAt > Math.max(60, lengthS / 10);
}

/** The receiver that hears an object best: the loudest of those heard within a minute of its freshest reading, as the
 *  server picks it (traceback_store.best_source). The snapshot lists receivers by name: the first is only the first in
 *  the alphabet. Plain names (no readings): the first. */
export function bestSource(sources) {
  const rows = (sources || []).filter(s => s && typeof s === "object" && s.source);
  if (!rows.length) return (sources || []).find(s => typeof s === "string" && s) || "";
  const ages = rows.map(s => s.age_s).filter(a => typeof a === "number");
  const cutoff = ages.length ? Math.min(...ages) + 60 : null;
  const heard = rows.filter(s => typeof s.rssi === "number" && (cutoff == null || typeof s.age_s !== "number" || s.age_s <= cutoff));
  return (heard.length ? heard.reduce((a, b) => (b.rssi > a.rssi ? b : a)) : rows[0]).source;
}

/** A live object's room guessed from its receivers where it has none: the room of the loudest receiver that has one
 *  (bestSource among them), else its own source's. Before the loudest-receiver rule every source was tried until one had
 *  a room; asking only the loudest left a device whose loudest receiver has no room with none. */
export function roomOfSources(sources, source, areaOf) {
  const name = s => (typeof s === "string" ? s : (s && s.source) || "");
  const best = bestSource((sources || []).filter(s => areaOf[name(s)]));
  return areaOf[best] || (source && areaOf[source]) || null;
}

/** Another view was drawn (panel.js _viewDrawn), however Traceback was left: its playback stops and it no longer
 *  holds the screen against the poll. What the visit read is the visit's own: the Distance Traveled card's read
 *  (up to 4000 frames) is let go, and the poll stops asking (_tracebackPolled). */
export function leave(state) {
  if (!state) return;
  state._distRead = null;
  delete state._tracebackPolled;
  const tb = state._traceback;
  if (!tb) return;
  tb.active = false;
  _endPlayback(tb);
}

export function render(ctx) {
  const { el, esc: _esc } = ctx.helpers;
  const roomColorFn = ctx.helpers.roomColor;
  const liveSnap = ctx.state.live?.snapshot || null;
  const radios = (liveSnap?.ble?.radios) || [];

  const outer = document.createElement("div");
  outer.style.cssText = "padding:0";

  // ── 3D Iso map setup (mirrors overview) ────────────────────────────────
  const maps_list = (ctx.state.maps?.list) || [];
  if (!maps_list.length) {
    // No floor plan to replay on - but Insights and Busy Times need none.
    // They live only here, so returning early left a rooms-only house (or
    // one whose photos were deleted) with no way to reach either.
    const msg = document.createElement("div");
    msg.className = "card";
    msg.style.cssText = "text-align:center;padding:20px;color:#94a3b8";
    msg.textContent = t("No floor plans yet, so there's no map to replay movement on. Add one in Maps. Insights and Busy Times work without one.");
    outer.appendChild(msg);
    // A render before the maps list arrives lands here too: the deep link
    // (?view=insights|busytimes) is used up only once the maps have loaded,
    // or the real render opened plain playback.
    const initial = ctx.state._tracebackInitialMode;
    if (ctx.state._mapsLoaded) delete ctx.state._tracebackInitialMode;
    if (initial === "insights" || initial === "busytimes") ctx.state._tbNoMapMode = initial;
    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:6px;margin:10px 0";
    const pane = document.createElement("div");
    const show = (mode) => {
      ctx.state._tbNoMapMode = mode;
      for (const b of row.children) b.style.fontWeight = b.dataset.mode === mode ? "700" : "400";
      pane.innerHTML = "";
      pane.appendChild(mode === "busytimes" ? busyTimesView.render(ctx) : insightsView.render(ctx));
    };
    for (const [label, mode] of [[t("Insights"), "insights"], [t("Busy Times"), "busytimes"]]) {
      const b = document.createElement("button");
      b.className = "btn inline";
      b.dataset.mode = mode;
      b.textContent = label;
      b.addEventListener("click", () => show(mode));
      row.appendChild(b);
    }
    outer.appendChild(row);
    outer.appendChild(pane);
    show(ctx.state._tbNoMapMode || "insights");
    return outer;
  }

  const TILE = 220, CX = 380, CY = 590, W = 760, BASE_H = 940;
  const LAYER_PAL = ["#52b788","#f59e0b","#60a5fa","#e879f9","#fb923c","#34d399","#f87171","#a78bfa"];

  if(ctx.state._overviewFloorGap===undefined) ctx.state._overviewFloorGap = ctx.state.settings?.overview_iso_floor_gap ?? 150;
  if(ctx.state._overviewHorizGap===undefined) ctx.state._overviewHorizGap = ctx.state.settings?.overview_iso_horiz_gap ?? 0;
  let _ovFG = ctx.state._overviewFloorGap, _ovHG = ctx.state._overviewHorizGap;

  const iso = (wx, wy, wz) => [CX + (wx - wy) * TILE * 0.866 + wz * _ovHG, CY + (wx + wy) * TILE * 0.5 - wz * _ovFG];
  const pt  = c => `${Math.round(c[0])},${Math.round(c[1])}`;
  const pts = cs => cs.map(pt).join(" ");

  // Filter hidden maps
  const hiddenIds = ctx.state.maps._hiddenMapIds || new Set();
  const sorted = [...maps_list].filter(m => !hiddenIds.has(m.id)).sort((a, b) => (a.stack?.z_level || 0) - (b.stack?.z_level || 0));

  // Group maps by z_level
  const byLevel = new Map();
  for (const m of sorted) {
    const z = m.stack?.z_level ?? 0;
    if (!byLevel.has(z)) byLevel.set(z, []);
    byLevel.get(z).push(m);
  }
  const sortedIsoLevels = [...byLevel.keys()].sort((a, b) => a - b);
  const levelColor = (z) => LAYER_PAL[sortedIsoLevels.indexOf(z) % LAYER_PAL.length];
  const LEGEND_H = 30;  // single-row compact legend (matches overview)

  // Build per-map coordinate transforms (matches overview.js mapTransforms)
  const mapTransforms = {};
  for (const m of sorted) {
    const stk = m.stack || {};
    const _xf = mapXform(ctx.state.model, m);
    if (!_xf) continue;    // unplaced, or no world frame: draw nothing
    mapTransforms[m.id] = { z: stk.z_level || 0, mapPt: _xf.mapPt };
  }

  // Build room centroid iso positions (rebuilt when sliders change)
  // Fabric-first: committed metre fabric (via measured anchor) wins; the
  // per-photo room_bounds below only fill rooms the fabric doesn't have.
  const _tbFabricW = fabricWorldRooms(ctx.state.model);
  const _tbFloorZ = {};
  for (const m of sorted) {
    const fid = String(m.stack?.floor_id || m.floor_id || "main");
    if (_tbFloorZ[fid] === undefined) _tbFloorZ[fid] = m.stack?.z_level || 0;
  }
  const roomIsoPos = {};
  const _roomLower = {}; // lowercase → original case for case-insensitive lookup
  function _rebuildRoomPositions() {
    for (const k of Object.keys(roomIsoPos)) delete roomIsoPos[k];
    for (const k of Object.keys(_roomLower)) delete _roomLower[k];
    if (_tbFabricW) {
      for (const [room, fr] of Object.entries(_tbFabricW)) {
        const z = _tbFloorZ[fr.floor_id];
        if (z === undefined) continue;
        const cx = fr.pts.reduce((a, p) => a + p[0], 0) / fr.pts.length;
        const cy = fr.pts.reduce((a, p) => a + p[1], 0) / fr.pts.length;
        roomIsoPos[room] = iso(cx, cy, z);
        _roomLower[room.toLowerCase()] = room;
      }
    }
    for (const m of sorted) {
      const tf = mapTransforms[m.id];
      if (!tf) continue;
      for (const [room, b] of Object.entries(m.room_bounds || {})) {
        if (!b) continue;
        if (roomIsoPos[room]) continue; // first map wins
        let cx, cy;
        if (b.type === "poly" && Array.isArray(b.points) && b.points.length >= 3) {
          cx = b.points.reduce((a, p) => a + p[0], 0) / b.points.length;
          cy = b.points.reduce((a, p) => a + p[1], 0) / b.points.length;
        } else if (b.type === "circle" && b.cx != null && b.cy != null) {
          cx = b.cx; cy = b.cy;
        } else {
          continue;
        }
        const [wx, wy] = tf.mapPt(cx, cy);
        roomIsoPos[room] = iso(wx, wy, tf.z);
        _roomLower[room.toLowerCase()] = room;
      }
    }
  }
  _rebuildRoomPositions();

  const _gauge = worldGauge(ctx.state.model);
  // A floor's slab height, so a metre position lands on the right storey.
  const _floorZByFloor = {};
  for (const m of maps_list) {
    const fl = String(m.floor_id || "main");
    if (_floorZByFloor[fl] === undefined) _floorZByFloor[fl] = (m.stack?.z_level || 0);
  }
  const _floorZ = (fl) => (fl && _floorZByFloor[String(fl)] !== undefined)
    ? _floorZByFloor[String(fl)] : 0;

  /**
   * Get ISO screen position for a traceback object entry.
   * Priority: 1) k-NN map position (x,y,m fields), 2) room centroid (case-insensitive)
   */
  function _getObjPos(o) {
    // Recorded position, in metres. History is replayed in the world frame
    // via the metre anchor — no map id to resolve, so re-placing a photo
    // cannot move where something was an hour ago.
    // `k` was `1 / _anchor.m_per_world` — the X figure of a per-axis pair
    // — applied to BOTH components. On a trimmed anchor (kx 20, ky 40)
    // that replayed an object 10.00 m down the house 10.000 m out in y,
    // an hour of history drawn on the wrong side of the building. One
    // gauge, inverted in one place, and there is no wrong half to pick.
    if (o.x_m != null && o.y_m != null && _gauge) {
      const k = metresToWorld(_gauge);
      const z = _floorZ(o.f) ?? 0;
      return iso(o.x_m * k, o.y_m * k, z);
    }
    // Room centroid — exact match first, then case-insensitive
    if (o.r) {
      if (roomIsoPos[o.r]) return roomIsoPos[o.r];
      const canonical = _roomLower[(o.r || "").toLowerCase()];
      if (canonical && roomIsoPos[canonical]) return roomIsoPos[canonical];
    }
    return null;
  }

  // A marker for something in `room`, wanted at (x, y), must not cover the
  // room's own name, which is drawn at the room's middle (roomIsoPos): the
  // tag's "Garage" chip sat right on the room's "Garage". `up` and `down` are
  // how far the marker's plates reach above and below its centre, halfW half
  // its width. Returns the y to draw it at: where the two would overlap, one
  // marker's height up (down, for a marker whose centre is under the name) so
  // it stands just clear of the name; a room's markers keep their places
  // relative to each other on each side. Otherwise y as it was.
  function _clearOfRoomName(room, x, y, up, down, halfW) {
    const name = roomIsoPos[room] ? room : _roomLower[String(room || "").toLowerCase()];
    const at = name && roomIsoPos[name];
    if (!at) return y;
    const NAME_HALF_H = 8, nameHalfW = name.length * 2.7 + 2;   // 9-unit bold text and a little air
    if (Math.abs(x - at[0]) >= halfW + nameHalfW) return y;
    if (y + down <= at[1] - NAME_HALF_H || y - up >= at[1] + NAME_HALF_H) return y;
    return y > at[1] ? y + up + NAME_HALF_H : y - down - NAME_HALF_H;
  }

  // Slider positions for floor focus
  const _isoPos = [null];
  for (let i = 0; i < sortedIsoLevels.length; i++) {
    _isoPos.push(sortedIsoLevels[i]);
    if (i < sortedIsoLevels.length - 1) _isoPos.push([sortedIsoLevels[i], sortedIsoLevels[i + 1]]);
  }
  if(ctx.state._overviewIsoFocusIdx === undefined)
    ctx.state._overviewIsoFocusIdx = Math.max(0, Math.min(ctx.state.settings?.overview_iso_focus ?? 0, _isoPos.length-1));
  let focusZ = _isoPos[Math.max(0, Math.min(ctx.state._overviewIsoFocusIdx, _isoPos.length - 1))];

  function _getFocusLbl(idx) {
    const fz = _isoPos[Math.max(0, Math.min(idx, _isoPos.length-1))];
    if (fz === null) return t("All floors");
    if (Array.isArray(fz)) return t("Floors {a}–{b}", { a: sortedIsoLevels.indexOf(fz[0])+1, b: sortedIsoLevels.indexOf(fz[1])+1 });
    return t("Floor {n}", { n: sortedIsoLevels.indexOf(fz)+1 });
  }

  // ── Traceback state ────────────────────────────────────────────────────
  if (!ctx.state._traceback) ctx.state._traceback = {
    mode: "playback",     // "playback" | "discovery" | "insights" | "busytimes"
    playing: false,
    playDurationS: 300,   // how long full playback takes (1 min to 1 hr slider)
    frameIdx: 0,
    frames: [],
    range: null,
    objKeys: [],
    filterKey: null,
    filterName: t("All objects"),
    rangePreset: 300,
    startTs: null,
    endTs: null,
    _animTimer: null,
    // Discovery mode state
    discoFromMin: 60,     // search from X minutes ago
    discoToMin: 0,        // search to Y minutes ago (0 = now)
    discoResults: [],     // filtered objects
    discoSelected: null,  // selected object key for highlighting
  };
  if (!ctx.state._traceback.mode) ctx.state._traceback.mode = "playback";
  if (ctx.state._tracebackInitialMode) {   // ?view=insights|busytimes deep link
    ctx.state._traceback.mode = ctx.state._tracebackInitialMode;
    delete ctx.state._tracebackInitialMode;
  }
  const tb = ctx.state._traceback;
  if (!tb.house) tb.house = { on: false, timeline: null, events: [], eids: [], window: null, loading: false, error: null };
  // Opened on one object over one window (a guest stay's report):
  // ctx.state._tracebackPreset = {key, start_ms, end_ms, name?}, used up here,
  // once, by the real render (not the no-floor-plan one above). key is the
  // snapshot object's key (o.key || o.address || o.entity_id), the one the
  // frames carry. Playback of that object over that window, house view off.
  // With no key (?view=traceback&from=&to=, Yesterday at home's link): every
  // object over that window.
  const _preset = ctx.state._tracebackPreset;
  let _fromPreset = false;
  if (_preset) {
    delete ctx.state._tracebackPreset;
    const s0 = Number(_preset.start_ms), s1 = Number(_preset.end_ms);
    if (Number.isFinite(s0) && Number.isFinite(s1)) {
      _fromPreset = true;
      tb.mode = "playback";
      tb.playing = false;
      tb.frameIdx = 0;
      tb.house.on = false;
      tb.filterKey = _preset.key ? String(_preset.key) : null;
      tb.filterName = _preset.key ? String(_preset.name || _preset.key) : t("All objects");
      tb.startTs = Math.min(s0, s1) / 1000;
      tb.endTs = Math.max(s0, s1) / 1000;
      tb.rangePreset = Math.round(tb.endTs - tb.startTs);
    }
  }
  // What a load reads the history for: the time window (a fixed one, or the last so many seconds) and the object
  // filter. A load keeps it while it runs (tb._loadingKey) and once it worked (tb._loadedKey), so a redraw can tell
  // whether the frames it has, or is about to have, are the ones asked for. Full house activity reads nothing here
  // (its history is a read of its own), so switching it is not a new key.
  const _loadKey = () => JSON.stringify([tb.startTs, tb.endTs, tb.rangePreset, tb.filterKey || null]);
  // A rolling window's frames, read too long ago to reach now (_rollingStale). A fixed window never goes stale. Timed
  // from the last read tried (tb._triedAt), not the last that worked: one that keeps failing is tried again on the
  // same rule, not on every poll.
  const _tbStale = () => !tb.endTs && tb._triedAt != null && _rollingStale(tb._triedAt, tb.rangePreset);
  // The house's history held (`held`, tb.house.window) is for this rolling window before the clock moved it on to
  // `win`: the same length, a later end.
  const _rolledOn = (held, win) => !tb.endTs && !!held && !!win && win[1] > held[1]
    && Math.abs((win[1] - win[0]) - (held[1] - held[0])) < 1;
  // PadSpan Pro or the Full house activity add-on — without either the switch is not offered at all.
  const _houseOK = addonAllowed(ctx.state.settings, "timetravel");
  const _houseActive = () => _houseOK && tb.house.on && tb.mode === "playback";
  // Full house activity has two modes (2026-09-24: "split it in two,
  // devices, and no devices"): the Atlas map with the tracked beacons — or,
  // with 💡 Devices on, every device the Atlas shows played back through its
  // state over the chosen period.
  const _houseDevices = () => _houseActive() && !!tb.house.devices;
  // The changes a frame SHOWS (houseActivity.atlasShownEids): not an
  // unplaced reading, a hidden device or an unlinked door (review round 16).
  const _devEvents = () => houseActivity.shownHouseEvents(tb.house);
  // "Not known yet" (null) is not "known and empty" ("") — round 17.
  const _framesKeyOf = (hs) => `${hs.version}|${hs.shownKey == null ? "?" : "=" + hs.shownKey}`;

  // ── Clear stale timer from previous render ──────────────────────────
  // If we're re-rendering while a timer is running, kill it so it doesn't
  // write to detached DOM nodes.  We'll restart below if tb.playing is true.
  if (tb._animTimer) { cancelAnimationFrame(tb._animTimer); tb._animTimer = null; }
  // The endless CSS animations a pause held on this map (_holdStill), to play again on Play.
  const _heldAnims = new Set();

  function _fmtTime(ts) {
    if (!ts) return "--";
    return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  function _fmtDate(ts) {
    if (!ts) return "--";
    const d = new Date(ts * 1000);
    return d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function _fmtDuration(sec) {
    if (sec < 60) return `${Math.round(sec)}s`;
    if (sec < 3600) return `${Math.round(sec / 60)}m`;
    if (sec < 86400) return `${(sec / 3600).toFixed(1)}h`;
    return `${(sec / 86400).toFixed(1)}d`;
  }

  // ── Data loading ───────────────────────────────────────────────────────
  // A load collects into locals and publishes the raw frames and their
  // window together, once, after its last await — so history landing
  // mid-load can never be merged into a half-loaded list, nor a merged list
  // be mistaken for the raw one (re-review round 3). tb.frames is only ever
  // written by _applyHouseFrames. A newer load supersedes an older one. The
  // playhead keeps its moment in the new frames (_applyHouseFrames), but for
  // a new window, which starts at its first frame (fromStart). A load that
  // fails (a blip on the link) keeps the frames there are: it emptied the
  // timeline.
  // The load in flight, whichever view started it: 💡 Devices waits for it
  // before switching — tapped during a new view's own first load, the whole
  // house's history was fetched for the old window too (review round 19); a
  // redraw waits for it too. fromStart: a new window asked for (a range button,
  // Go, Load) starts at its first frame; every other load keeps the moment.
  function _loadTracebackData(fromStart) {
    const p = _loadTracebackDataNow(fromStart);
    tb._loadPromise = p;
    tb._loadingKey = _loadKey();
    const done = () => { if (tb._loadPromise === p) tb._loadPromise = null; };
    p.then(done, done);
    return p;
  }
  async function _loadTracebackDataNow(fromStart) {
    const seq = (tb._loadSeq = (tb._loadSeq || 0) + 1);
    const key = _loadKey();
    let frames = [], matched = 0, range = null, autoExpanded = false, objKeys = tb.objKeys || [];
    const now = Date.now() / 1000;
    tb._triedAt = now;
    const startTs = tb.startTs || (now - tb.rangePreset);
    const endTs = tb.endTs || now;
    let loadedRange = [startTs, endTs];
    try {
      const res = await ctx.actions.wsCall("padspan_ha/traceback_get", {
        start_ts: startTs,
        end_ts: endTs,
        obj_key: tb.filterKey || undefined,
        max_frames: 4000,
      });
      frames = res.frames || [];
      matched = Number(res.matched) || frames.length;
      range = res.range || { start: 0, end: 0, count: 0 };

      // If filtering by object and no frames found, auto-expand to full data range
      if (tb.filterKey && !frames.length && range && range.start > 0) {
        const fullRes = await ctx.actions.wsCall("padspan_ha/traceback_get", {
          start_ts: range.start,
          end_ts: range.end || now,
          obj_key: tb.filterKey,
          max_frames: 4000,
        });
        frames = fullRes.frames || [];
        matched = Number(fullRes.matched) || frames.length;
        if (frames.length) {
          autoExpanded = true;
          loadedRange = [range.start, range.end || now];
        }
      }

      const objRes = await ctx.actions.wsCall("padspan_ha/traceback_objects", {});
      objKeys = objRes.objects || [];
      range = objRes.range || range;
    } catch (e) {
      console.error("Traceback load error:", e);
      return;
    }
    if (seq !== tb._loadSeq) return;          // a newer load owns the timeline
    tb._loadedKey = key;
    tb.range = range || { start: 0, end: 0, count: 0 };
    tb.objKeys = objKeys;
    tb._autoExpanded = autoExpanded;
    tb._loadedRange = loadedRange;
    // How much the backend thinned the window (1 = every recorded frame) —
    // the beacon carry's bound scales with it (house_activity.mergeHouseFrames).
    tb._rawThinFactor = frames.length ? Math.max(1, matched / frames.length) : 1;
    tb.rawFrames = frames;
    tb._staticKeys = null;
    tb._colorMap = null;
    tb._scannerSet = null;
    if (fromStart) tb.frameIdx = 0;
    _applyHouseFrames();
  }

  // THE one place tb.frames is derived (re-review 2026-09-23: three call
  // sites each half-did it). With Full house activity on and this window's
  // history in, every house event is a frame of its own
  // (houseActivity.mergeHouseFrames); otherwise the beacon frames alone.
  // Decided on the switch, not the visible mode, so history that lands while
  // Insights is open is merged all the same. The playhead keeps its moment —
  // except at the very start, which stays the start (an empty-house stretch
  // before the first beacon frame must not already be "played"), and at the
  // very end, which stays the end (a rolling window's live edge: its moment
  // left the window as the clock moved it on, and fell to the first frame).
  // A running playback is restarted on the new list, whose length it paces by.
  // A rolling window read again with 💡 Devices on keeps the frames built with
  // the devices until the house's history for the moved window lands: built
  // from the beacons alone meanwhile, the device rings dropped out.
  function _applyHouseFrames() {
    const raw = tb.rawFrames || tb.frames || [];
    const hs = tb.house;
    // Which devices the map shows, BEFORE the frames are built from them —
    // rebuilt later inside a render, playback ran twice and the scrubber
    // kept the old count (review round 17).
    if (_houseOK && hs.on && hs.devices) houseActivity.refreshHouseDevices(ctx, hs, _onHouseRegistry);
    const win = tb._loadedRange;
    const devices = _houseOK && hs.on && hs.devices;
    const ready = devices && hs.timeline && win && hs.window
      && hs.window[0] === win[0] && hs.window[1] === win[1];
    if (devices && !ready && !hs.error && typeof tb._framesFrom === "string" && _rolledOn(hs.window, win)) return;
    const from = ready ? _framesKeyOf(hs) : -1;
    if (tb._framesFrom === from && tb._framesRaw === raw) return;
    const next = ready ? houseActivity.mergeHouseFrames(raw, _devEvents(), tb._rawThinFactor || 1) : raw;
    tb._framesFrom = from;
    tb._framesRaw = raw;
    const wasPlaying = tb.playing;
    if (wasPlaying) _stopPlayback();
    const atEnd = tb.frameIdx > 0 && tb.frameIdx === tb.frames.length - 1;
    const atTs = tb.frameIdx > 0 && tb.frames[tb.frameIdx] ? tb.frames[tb.frameIdx].ts : null;
    tb.frames = next;
    let i = atEnd ? next.length - 1 : 0;
    if (atTs != null && !atEnd) while (i + 1 < next.length && next[i + 1].ts <= atTs) i++;
    tb.frameIdx = Math.min(i, Math.max(0, next.length - 1));
    tb._staticKeys = null; tb._colorMap = null;
    if (wasPlaying && next.length) _startPlayback();
  }

  // The entity registry landed (or the devices the map shows changed): the
  // frames, their controls, the list and the map follow — outside any render
  // or playback tick.
  let _reapplyQueued = false;
  function _onHouseRegistry() {
    _reapplyQueued = false;
    if (mapDiv.isConnected === false || !_houseDevices()) return;
    const before = tb._framesFrom;
    _applyHouseFrames();
    if (tb._framesFrom === before) return;
    _buildControls();
    _renderHouseEvents(true);
    _renderFrame();
  }

  // ── The legend under the map (both map modes) ──────────────────────────
  // A numbered dot and a name for each storey. The name is the floor's own
  // (the floor list's), "Main/Garden" when two floors share a storey; only a
  // storey whose plans belong to no named floor falls back to the plans' own
  // names. It used to be every plan's name joined with "+", which on a house
  // with several plans a floor was a row of file names running off the right
  // edge. The row stays inside the drawing: names that do not fit are each cut
  // to the same length (the full name is then the label's tooltip).
  function _legendSVG() {
    const floorName = {};
    for (const f of (ctx.state.model?.floors || [])) {
      if (f && f.id != null && f.name) floorName[String(f.id)] = String(f.name);
    }
    const labels = sortedIsoLevels.map(z => {
      const group = byLevel.get(z);
      const names = [];
      for (const m of group) {
        const n = floorName[String(m.stack?.floor_id || m.floor_id || "main")];
        if (n && !names.includes(n)) names.push(n);
      }
      return names.length ? names.join("/") : group.map(m => m.name || m.id).join("+");
    });
    // 22 for the dot and its gap, about 6 a letter, 10 for the "·" between two.
    const width = (max) => labels.reduce((a, l) => a + 22 + Math.min(l.length, max) * 6, 0) + 10 * (labels.length - 1);
    let max = Math.max(1, ...labels.map(l => l.length));
    while (max > 2 && 12 + width(max) > W - 12) max--;
    const ly = BASE_H + 10;
    let lx = 12;
    let s = "";
    sortedIsoLevels.forEach((z, i) => {
      const color = levelColor(z);
      const full = labels[i];
      const cut = full.length > max;
      const groupLabel = cut ? full.slice(0, max - 1).trimEnd() + "\u2026" : full;
      s += `<circle cx="${lx+7}" cy="${ly+7}" r="7" fill="${color}" opacity="0.9"/>`;
      s += `<text x="${lx+7}" y="${ly+10}" text-anchor="middle" fill="#071008" font-size="9" font-weight="700">${i+1}</text>`;
      s += `<text x="${lx+18}" y="${ly+10}" fill="${color}" font-size="11" font-weight="500">${cut ? `<title>${_esc(full)}</title>` : ""}${_esc(groupLabel)}</text>`;
      lx += 22 + groupLabel.length * 6;
      if (i < sortedIsoLevels.length - 1) {
        s += `<text x="${lx}" y="${ly+10}" fill="#4a6052" font-size="10">\u00B7</text>`;
        lx += 10;
      }
    });
    return s;
  }

  // One storey in iso screen units: its slab's corners (TL, TR, BR, BL) and,
  // in drawing order, its rooms ({room, poly, label}: fabric-first, the
  // photos' own room bounds only where the fabric has none) and receivers
  // ({receiver: [x, y]}). The playback drawing and Share a replay
  // (share_replay.js) both draw from it.
  function _levelGeometry(z, group) {
    let x0 = Infinity, y0_ = Infinity, x1 = -Infinity, y1_ = -Infinity;
    for (const m of group) {
      const bbPt = (mapTransforms[m.id] || {}).mapPt; if (!bbPt) continue;
      for (const [cx, cy] of [[0, 0], [1, 0], [1, 1], [0, 1]]) { const [wx, wy] = bbPt(cx, cy); x0 = Math.min(x0, wx); y0_ = Math.min(y0_, wy); x1 = Math.max(x1, wx); y1_ = Math.max(y1_, wy); }
    }
    if (!isFinite(x0)) { x0 = 0; y0_ = 0; x1 = 1; y1_ = 0.75; }
    const corners = [iso(x0, y0_, z), iso(x1, y0_, z), iso(x1, y1_, z), iso(x0, y1_, z)];
    const items = [];
    const mid = (ps) => [ps.reduce((a, p) => a + p[0], 0) / ps.length, ps.reduce((a, p) => a + p[1], 0) / ps.length];
    const fids = new Set(group.map(m => String(m.stack?.floor_id || m.floor_id || "main")));
    const fabHere = _tbFabricW ? Object.entries(_tbFabricW).filter(([, fr]) => fids.has(fr.floor_id)) : [];
    for (const [room, fr] of fabHere) {
      const [cx2, cy2] = mid(fr.pts);
      items.push({ room, poly: fr.pts.map(p => iso(p[0], p[1], z)), label: iso(cx2, cy2, z) });
    }
    for (const m of group) {
      const mapPt = (mapTransforms[m.id] || {}).mapPt; if (!mapPt) continue;
      if (!fabHere.length) {
        for (const [room, b] of Object.entries(m.room_bounds || {})) {
          if (!b || b.type !== "poly" || !Array.isArray(b.points) || b.points.length < 3) continue;
          const [cx2, cy2] = mid(b.points);
          const [lwx, lwy] = mapPt(cx2, cy2);
          items.push({ room, poly: b.points.map(p => { const [wx, wy] = mapPt(p[0], p[1]); return iso(wx, wy, z); }), label: iso(lwx, lwy, z) });
        }
      }
      for (const r of (m.receivers || [])) {
        const [wx, wy] = mapPt(r.x || 0, r.y || 0);
        items.push({ receiver: iso(wx, wy, z) });
      }
    }
    return { corners, items };
  }

  // What Share a replay draws its clip from: every storey (numbered, never
  // named), its rooms by their real names (share_replay.js decides what the
  // clip shows), where a recorded entry stands, and the receivers' keys to
  // leave out. No plan image: nothing here is a picture.
  function _shareScene() {
    const scanners = new Set();
    for (const r of ((ctx.state.live?.snapshot?.ble?.radios) || [])) {
      if (r.source) scanners.add(String(r.source).toUpperCase());
      if (r.name) scanners.add(String(r.name).toUpperCase());
    }
    const floors = [...byLevel.entries()].sort((a, b) => a[0] - b[0]).map(([z, group]) => {
      const geo = _levelGeometry(z, group);
      return {
        n: sortedIsoLevels.indexOf(z) + 1, color: levelColor(z), corners: geo.corners,
        rooms: geo.items.filter(it => it.room).map(it => ({ ...it, color: roomColorFn(it.room) })),
      };
    });
    return { floors, posOf: _getObjPos, scanners };
  }

  // ── SVG builder ────────────────────────────────────────────────────────
  function _buildTracebackSVG(frameIdx) {
    const maxIsoZ = sortedIsoLevels.length ? sortedIsoLevels[sortedIsoLevels.length - 1] : 0;
    const minIsoZ = sortedIsoLevels.length ? sortedIsoLevels[0] : 0;
    const viewY = Math.min(0, CY - maxIsoZ * _ovFG - 50);
    // Basement/sub-ground floors (negative z_level) push content DOWN in
    // screen-Y per iso()'s formula — extend the bottom edge too, or they clip.
    const viewBottom = Math.max(BASE_H + LEGEND_H, CY - minIsoZ * _ovFG + 50);
    const HTOTAL = viewBottom - viewY;
    let s = `<svg viewBox="0 ${viewY} ${W} ${HTOTAL}" xmlns="http://www.w3.org/2000/svg" width="100%" style="max-height:${HTOTAL}px;display:block;font-family:system-ui,sans-serif">`;
    s += `<rect x="0" y="${viewY}" width="${W}" height="${HTOTAL}" fill="#071008"/>`;

    // Defs — floor surface patterns (matches overview)
    s += `<defs>`;
    sortedIsoLevels.forEach((z2, li) => {
      const c2 = levelColor(z2);
      if(li === 0){
        s += `<pattern id="tbpat_${li}" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">`;
        s += `<path d="M12,2 C16,2 19,6 19,11 C19,16 16,21 12,22 C8,21 5,16 5,11 C5,6 8,2 12,2 Z" fill="none" stroke="${c2}" stroke-width="0.7" opacity="0.14"/>`;
        s += `<path d="M12,2 C13.5,0 15.5,0.5 14.5,2.5 C13.5,1.5 12,2 12,2 Z" fill="${c2}" opacity="0.11"/>`;
        s += `<circle cx="12" cy="15" r="1.4" fill="${c2}" opacity="0.1"/>`;
        s += `</pattern>`;
      } else if(li === 1){
        s += `<pattern id="tbpat_${li}" x="0" y="0" width="20" height="20" patternUnits="userSpaceOnUse">`;
        s += `<rect x="2" y="2" width="7" height="16" rx="1" fill="none" stroke="${c2}" stroke-width="0.5" opacity="0.13"/>`;
        s += `<rect x="11" y="2" width="7" height="16" rx="1" fill="none" stroke="${c2}" stroke-width="0.5" opacity="0.13"/>`;
        s += `</pattern>`;
      } else if(li === 2){
        s += `<pattern id="tbpat_${li}" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">`;
        s += `<line x1="0" y1="12" x2="12" y2="0" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
        s += `</pattern>`;
      } else {
        s += `<pattern id="tbpat_${li}" x="0" y="0" width="16" height="16" patternUnits="userSpaceOnUse">`;
        s += `<circle cx="8" cy="8" r="2" fill="none" stroke="${c2}" stroke-width="0.5" opacity="0.15"/>`;
        s += `</pattern>`;
      }
    });
    s += `</defs>`;

    // Floor slabs + room polygons + receivers (dim)
    for (const [z, group] of [...byLevel.entries()].sort((a, b) => a[0] - b[0])) {
      const isFocused = focusZ === null || (Array.isArray(focusZ) ? focusZ.includes(z) : focusZ === z);
      const go = isFocused ? 0.7 : 0.08;
      const lyrColor = levelColor(z);
      const lidx = sortedIsoLevels.indexOf(z);

      const geo = _levelGeometry(z, group);
      const [TL, TR, BR, BL] = geo.corners;
      s += `<g opacity="${go}">`;
      s += `<polygon points="${pts([TL, TR, BR, BL])}" fill="url(#tbpat_${lidx})" stroke="${lyrColor}" stroke-width="1.2" stroke-dasharray="10,5" opacity="0.5"/>`;

      // Room polygons — fabric-first, per-photo bounds as fallback — and receivers
      for (const it of geo.items) {
        if (it.receiver) {
          s += `<circle cx="${Math.round(it.receiver[0])}" cy="${Math.round(it.receiver[1])}" r="4" fill="#52b788" opacity="0.3"/>`;
          continue;
        }
        const color = roomColorFn(it.room);
        s += `<polygon points="${pts(it.poly)}" fill="${color}" fill-opacity="0.18" stroke="${color}" stroke-width="1.2" opacity="0.85"/>`;
        s += `<text x="${Math.round(it.label[0])}" y="${Math.round(it.label[1])}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="9" font-weight="600" opacity="0.85">${_esc(it.room)}</text>`;
      }
      // Layer index
      s += `<circle cx="${Math.round(BL[0])}" cy="${Math.round(BL[1])}" r="12" fill="${lyrColor}" opacity="0.7"/>`;
      s += `<text x="${Math.round(BL[0])}" y="${Math.round(BL[1]) + 5}" text-anchor="middle" fill="#071008" font-size="11" font-weight="700">${lidx + 1}</text>`;
      s += `</g>`;
    }

    // ── End of static base — cache this part for fast re-renders ──
    // When frameIdx < 0, return just the static SVG (no object overlay)
    if (frameIdx < 0) { s += `</svg>`; return s; }

    s += `<!-- TB_OVERLAY_START -->`;

    // Overlay: playback objects at this frame
    if (tb.frames.length && frameIdx >= 0 && frameIdx < tb.frames.length) {
      const frame = tb.frames[frameIdx];
      // Cache scanner set — doesn't change during playback
      if (!tb._scannerSet) {
        tb._scannerSet = new Set(((ctx.state.live?.snapshot?.ble?.radios) || []).map(r => String(r.source || "").toUpperCase()).filter(Boolean));
        for (const r of ((ctx.state.live?.snapshot?.ble?.radios) || [])) {
          if (r.name) tb._scannerSet.add(String(r.name).toUpperCase());
        }
      }
      const _scannerSrcSet = tb._scannerSet;
      // Build set of objects that never change rooms (static — useless in movement playback).
      if (!tb._staticKeys) {
        const _roomByKey = {};
        for (const f of tb.frames) {
          for (const o of (f.o || [])) {
            if (!o.k || !o.r) continue;
            if (!_roomByKey[o.k]) _roomByKey[o.k] = new Set();
            _roomByKey[o.k].add(o.r);
          }
        }
        tb._staticKeys = new Set();
        for (const [k, rooms] of Object.entries(_roomByKey)) {
          if (rooms.size <= 1) tb._staticKeys.add(k);
        }
      }
      // Count how many objects actually move between rooms
      const _movingCount = (frame.o || []).filter(o => {
        const ku = String(o.k || "").toUpperCase();
        if (_scannerSrcSet.has(ku)) return false;
        return !tb._staticKeys.has(o.k);
      }).length;
      // Only hide static objects if there are enough moving ones to make it useful
      // (otherwise show everything so playback isn't empty)
      const _hideStatic = _movingCount >= 2;
      const objs = (frame.o || []).filter(o => {
        const ku = String(o.k || "").toUpperCase();
        if (_scannerSrcSet.has(ku)) return false;
        if (tb.filterKey && o.k === tb.filterKey) return true;
        if (_hideStatic && tb._staticKeys.has(o.k)) return false;
        return true;
      });
      const _roomCount = {};
      const TB_COLORS = ["#fbbf24", "#60a5fa", "#f87171", "#34d399", "#c4b5fd", "#fb923c", "#5eead4", "#f472b6", "#a3e635", "#818cf8"];
      // Cache color map on tb so it's computed once per data load, not per frame
      if (!tb._colorMap) {
        tb._colorMap = {};
        let _ci = 0;
        for (const f of tb.frames) {
          for (const o of (f.o || [])) {
            if (!tb._colorMap[o.k]) { tb._colorMap[o.k] = TB_COLORS[_ci % TB_COLORS.length]; _ci++; }
          }
        }
      }
      const _colorMap = tb._colorMap;
      // Friendly label helper — strips entity:, ble:, sensor., device_tracker. prefixes
      const _friendlyLabel = (o) => {
        const raw = o.n || o.k || "?";
        return raw.replace(/^entity:/, "").replace(/^ble:/, "").replace(/^sensor\./, "").replace(/^device_tracker\./, "").replace(/_/g, " ").substring(0, 16);
      };

      // ── Trail: connected lines + fading dots showing recent path ──
      const trailLen = Math.min(12, frameIdx);
      const trailStart = Math.max(0, frameIdx - trailLen);
      // Build per-object trail paths: { key: [ {x,y,room,ti} ... ] }
      const _trails = {};
      for (let ti = trailStart; ti <= frameIdx; ti++) {
        const tf = tb.frames[ti];
        for (const to of (tf.o || [])) {
          if (_scannerSrcSet.has(String(to.k || "").toUpperCase())) continue;
          if (_hideStatic && tb._staticKeys && tb._staticKeys.has(to.k) && to.k !== tb.filterKey) continue;
          const _tpos = _getObjPos(to);
          if (!_tpos) continue;
          if (!_trails[to.k]) _trails[to.k] = [];
          _trails[to.k].push({ x: _tpos[0], y: _tpos[1], room: to.r, ti });
        }
      }
      // Draw trail lines with animated arrows showing movement direction
      for (const [key, trail] of Object.entries(_trails)) {
        const col = _colorMap[key] || "#fbbf24";
        if (trail.length >= 2) {
          for (let j = 1; j < trail.length; j++) {
            if (trail[j].room !== trail[j - 1].room) {
              const fade = 0.15 + 0.4 * ((trail[j].ti - trailStart) / Math.max(1, trailLen));
              const x1 = trail[j-1].x, y1 = trail[j-1].y;
              const x2 = trail[j].x, y2 = trail[j].y;
              const dx = x2 - x1, dy = y2 - y1;
              const len = Math.sqrt(dx * dx + dy * dy);
              if (len < 5) continue;
              const ux = dx / len, uy = dy / len;

              // Glowing trail line (faint background)
              s += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${col}" stroke-width="4" opacity="${(fade * 0.2).toFixed(2)}" stroke-linecap="round"/>`;
              // Main trail line with animated dash (marching ants effect)
              s += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${col}" stroke-width="2" stroke-dasharray="8,6" opacity="${fade.toFixed(2)}" stroke-linecap="round">`;
              s += `<animate attributeName="stroke-dashoffset" values="0;-28" dur="0.8s" repeatCount="indefinite"/>`;
              s += `</line>`;

              // Animated arrow that travels along the path
              const arrowSize = 6;
              // Arrow polygon centered at origin, pointing right
              const ap = `0,0 ${-arrowSize},${ arrowSize * 0.6} ${-arrowSize},${-arrowSize * 0.6}`;
              const angleDeg = Math.atan2(dy, dx) * 180 / Math.PI;
              s += `<g opacity="${Math.min(0.9, fade + 0.2).toFixed(2)}">`;
              // Arrow travels from start to end repeatedly
              s += `<polygon points="${ap}" fill="${col}">`;
              s += `<animateMotion dur="1.2s" repeatCount="indefinite" path="M${x1.toFixed(1)},${y1.toFixed(1)} L${x2.toFixed(1)},${y2.toFixed(1)}" rotate="auto"/>`;
              s += `</polygon>`;
              s += `</g>`;

              // Static arrowhead at destination (always visible)
              const tipX = x2 - ux * 3, tipY = y2 - uy * 3;
              const bx = tipX - ux * 10, by = tipY - uy * 10;
              s += `<polygon points="${tipX.toFixed(1)},${tipY.toFixed(1)} ${(bx - uy*6).toFixed(1)},${(by + ux*6).toFixed(1)} ${(bx + uy*6).toFixed(1)},${(by - ux*6).toFixed(1)}" fill="${col}" opacity="${fade.toFixed(2)}"/>`;
            }
          }
        }
        // Trail dots at previous positions (not current frame)
        for (let j = 0; j < trail.length - 1; j++) {
          const fade = 0.15 + 0.3 * ((trail[j].ti - trailStart) / Math.max(1, trailLen));
          s += `<circle cx="${Math.round(trail[j].x)}" cy="${Math.round(trail[j].y)}" r="5" fill="${col}" opacity="${fade.toFixed(2)}" stroke="#071008" stroke-width="0.8"/>`;
          // Pulse ring on trail dots
          s += `<circle cx="${Math.round(trail[j].x)}" cy="${Math.round(trail[j].y)}" r="5" fill="none" stroke="${col}" stroke-width="1" opacity="${(fade * 0.4).toFixed(2)}">`;
          s += `<animate attributeName="r" values="5;12;5" dur="2s" repeatCount="indefinite"/>`;
          s += `<animate attributeName="opacity" values="${(fade*0.4).toFixed(2)};0;${(fade*0.4).toFixed(2)}" dur="2s" repeatCount="indefinite"/>`;
          s += `</circle>`;
        }
      }

      // ── Current frame objects: BIG prominent markers ──
      for (const o of objs) {
        const pos = _getObjPos(o);
        if (!pos) continue;
        const idx = (_roomCount[o.r] || 0);
        _roomCount[o.r] = idx + 1;
        const angle = idx * 2.0;
        const radius = 8 + idx * 8;
        const offX = Math.cos(angle) * Math.min(radius, 45);
        const offY = Math.sin(angle) * Math.min(radius, 30);
        const px = Math.round(pos[0] + offX);
        // 34 up to the top of the name plate, 30 down to the foot of the room chip, 130 wide at most.
        const py = Math.round(_clearOfRoomName(o.r, px, pos[1] + offY, 34, 30, 65));
        const col = _colorMap[o.k] || "#fbbf24";
        const lbl = _friendlyLabel(o);
        const tip = `${lbl} | ${t("Room: {room}", { room: o.r })}${o.rssi ? " | RSSI: " + o.rssi + " dBm" : ""}`;

        // One <g> per object, keyed + anchored, so mergeObjectLayer can
        // glide it to its next-frame position instead of the whole overlay
        // teleporting on every frame swap.
        // A key is an attribute value here: a quote in it must not end the attribute.
        s += `<g data-obj-key="${_esc(o.k || "").replaceAll('"', "&quot;")}" data-ann="${px} ${py}">`;
        // Outer glow ring (pulsing)
        s += `<circle cx="${px}" cy="${py}" r="26" fill="none" stroke="${col}" stroke-width="2" opacity="0.35">`;
        s += `<animate attributeName="r" values="22;28;22" dur="1.8s" repeatCount="indefinite"/>`;
        s += `<animate attributeName="opacity" values="0.35;0.15;0.35" dur="1.8s" repeatCount="indefinite"/>`;
        s += `</circle>`;
        // Solid glow halo
        s += `<circle cx="${px}" cy="${py}" r="20" fill="${col}" opacity="0.12"/>`;
        // Main marker — big solid circle
        s += `<circle cx="${px}" cy="${py}" r="14" fill="${col}" stroke="#071008" stroke-width="2" opacity="0.95"/>`;
        // Inner dot
        s += `<circle cx="${px}" cy="${py}" r="4" fill="#071008" opacity="0.7"/>`;
        // Label background — bigger, more readable
        const lblW = Math.min(lbl.length * 7 + 14, 130);
        s += `<rect x="${px - lblW / 2}" y="${py - 34}" width="${lblW}" height="18" rx="4" fill="#071008" stroke="${col}" stroke-width="1" opacity="0.9"/>`;
        s += `<text x="${px}" y="${py - 21}" text-anchor="middle" fill="${col}" font-size="12" font-weight="700">${_esc(lbl)}</text>`;
        // Room label below
        const roomLbl = o.r.substring(0, 18);
        const roomW = Math.min(roomLbl.length * 6 + 10, 120);
        s += `<rect x="${px - roomW / 2}" y="${py + 16}" width="${roomW}" height="14" rx="3" fill="#071008" opacity="0.75"/>`;
        s += `<text x="${px}" y="${py + 27}" text-anchor="middle" fill="#94a3b8" font-size="10" font-weight="500">${_esc(roomLbl)}</text>`;
        s += `</g>`;
      }
    }

    // ── Timestamp + progress bar overlay ──
    if (tb.frames.length && frameIdx >= 0 && frameIdx < tb.frames.length) {
      const ts = tb.frames[frameIdx].ts;
      const timeStr = _fmtDate(ts);
      // Large time badge top-right
      s += `<rect x="${W - 230}" y="${viewY + 4}" width="226" height="28" rx="6" fill="#071008" stroke="#fbbf24" stroke-width="1" opacity="0.9"/>`;
      s += `<text x="${W - 117}" y="${viewY + 23}" text-anchor="middle" fill="#fbbf24" font-size="16" font-weight="700" font-family="monospace">${_esc(timeStr)}</text>`;
      // Frame counter top-left
      const frameTxt = `${frameIdx + 1} / ${tb.frames.length}`;
      s += `<rect x="4" y="${viewY + 4}" width="100" height="22" rx="4" fill="#071008" opacity="0.8"/>`;
      s += `<text x="54" y="${viewY + 19}" text-anchor="middle" fill="#94a3b8" font-size="11" font-weight="600" font-family="monospace">${frameTxt}</text>`;
      // Progress bar at bottom of map area
      const barY = BASE_H - 6;
      const barW = W - 20;
      const progress = tb.frames.length > 1 ? frameIdx / (tb.frames.length - 1) : 0;
      s += `<rect x="10" y="${barY}" width="${barW}" height="4" rx="2" fill="#1b3526" opacity="0.8"/>`;
      s += `<rect x="10" y="${barY}" width="${Math.round(barW * progress)}" height="4" rx="2" fill="#fbbf24" opacity="0.9"/>`;
      // Playhead indicator
      const phX = 10 + Math.round(barW * progress);
      s += `<circle cx="${phX}" cy="${barY + 2}" r="6" fill="#fbbf24" stroke="#071008" stroke-width="1.5"/>`;
    }

    // Legend — compact single row (matches overview)
    s += `<line x1="10" y1="${BASE_H + 4}" x2="${W - 10}" y2="${BASE_H + 4}" stroke="#1b3526" stroke-width="0.8"/>`;
    s += _legendSVG();

    s += `</svg>`;
    return s;
  }

  // ── Discovery SVG builder ──────────────────────────────────────────────
  // Renders the same iso map but plots discovered objects instead of playback frames.
  // Each object gets a data-disco attribute for click handling.
  function _buildDiscoverySVG(results) {
    const maxIsoZ = sortedIsoLevels.length ? sortedIsoLevels[sortedIsoLevels.length - 1] : 0;
    const minIsoZ = sortedIsoLevels.length ? sortedIsoLevels[0] : 0;
    const viewY = Math.min(0, CY - maxIsoZ * _ovFG - 50);
    // Basement/sub-ground floors (negative z_level) push content DOWN in
    // screen-Y per iso()'s formula — extend the bottom edge too, or they clip.
    const viewBottom = Math.max(BASE_H + LEGEND_H, CY - minIsoZ * _ovFG + 50);
    const HTOTAL = viewBottom - viewY;
    let s = `<svg viewBox="0 ${viewY} ${W} ${HTOTAL}" xmlns="http://www.w3.org/2000/svg" width="100%" style="max-height:${HTOTAL}px;display:block;font-family:system-ui,sans-serif">`;
    s += `<rect x="0" y="${viewY}" width="${W}" height="${HTOTAL}" fill="#071008"/>`;

    // Defs — reuse same patterns
    s += `<defs>`;
    sortedIsoLevels.forEach((z2, li) => {
      const c2 = levelColor(z2);
      if(li === 0){
        s += `<pattern id="dpat_${li}" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">`;
        s += `<path d="M12,2 C16,2 19,6 19,11 C19,16 16,21 12,22 C8,21 5,16 5,11 C5,6 8,2 12,2 Z" fill="none" stroke="${c2}" stroke-width="0.7" opacity="0.14"/>`;
        s += `<circle cx="12" cy="15" r="1.4" fill="${c2}" opacity="0.1"/>`;
        s += `</pattern>`;
      } else if(li === 1){
        s += `<pattern id="dpat_${li}" x="0" y="0" width="20" height="20" patternUnits="userSpaceOnUse">`;
        s += `<rect x="2" y="2" width="7" height="16" rx="1" fill="none" stroke="${c2}" stroke-width="0.5" opacity="0.13"/>`;
        s += `<rect x="11" y="2" width="7" height="16" rx="1" fill="none" stroke="${c2}" stroke-width="0.5" opacity="0.13"/>`;
        s += `</pattern>`;
      } else if(li === 2){
        s += `<pattern id="dpat_${li}" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">`;
        s += `<line x1="0" y1="12" x2="12" y2="0" stroke="${c2}" stroke-width="0.6" opacity="0.18"/>`;
        s += `</pattern>`;
      } else {
        s += `<pattern id="dpat_${li}" x="0" y="0" width="16" height="16" patternUnits="userSpaceOnUse">`;
        s += `<circle cx="8" cy="8" r="2" fill="none" stroke="${c2}" stroke-width="0.5" opacity="0.15"/>`;
        s += `</pattern>`;
      }
    });
    s += `</defs>`;

    // Floor slabs + room polygons (same as playback)
    for (const [z, group] of [...byLevel.entries()].sort((a, b) => a[0] - b[0])) {
      const isFocused = focusZ === null || (Array.isArray(focusZ) ? focusZ.includes(z) : focusZ === z);
      const go = isFocused ? 0.7 : 0.08;
      const lyrColor = levelColor(z);
      const lidx = sortedIsoLevels.indexOf(z);

      let x0 = Infinity, y0_ = Infinity, x1 = -Infinity, y1_ = -Infinity;
      for (const m of group) {
        const bbPt = (mapTransforms[m.id] || {}).mapPt; if (!bbPt) continue;
        for (const [cx2, cy2] of [[0, 0], [1, 0], [1, 1], [0, 1]]) { const [wx, wy] = bbPt(cx2, cy2); x0 = Math.min(x0, wx); y0_ = Math.min(y0_, wy); x1 = Math.max(x1, wx); y1_ = Math.max(y1_, wy); }
      }
      if (!isFinite(x0)) { x0 = 0; y0_ = 0; x1 = 1; y1_ = 0.75; }
      const TL = iso(x0, y0_, z), TR = iso(x1, y0_, z), BR = iso(x1, y1_, z), BL = iso(x0, y1_, z);
      s += `<g opacity="${go}">`;
      s += `<polygon points="${pts([TL, TR, BR, BL])}" fill="url(#dpat_${lidx})" stroke="${lyrColor}" stroke-width="1.2" stroke-dasharray="10,5" opacity="0.5"/>`;

      // Room polygons — fabric-first, per-photo bounds as fallback
      const _dGroupFids = new Set(group.map(m => String(m.stack?.floor_id || m.floor_id || "main")));
      const _dFabHere = _tbFabricW
        ? Object.entries(_tbFabricW).filter(([, fr]) => _dGroupFids.has(fr.floor_id)) : [];
      const _emitDRoom = (room, pp, lix, liy) => {
        const color = roomColorFn(room);
        s += `<polygon points="${pp}" fill="${color}" fill-opacity="0.18" stroke="${color}" stroke-width="1.2" opacity="0.85"/>`;
        s += `<text x="${Math.round(lix)}" y="${Math.round(liy)}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="9" font-weight="600" opacity="0.85">${_esc(room)}</text>`;
      };
      if (_dFabHere.length) {
        for (const [room, fr] of _dFabHere) {
          const pp = fr.pts.map(p => pt(iso(p[0], p[1], z))).join(" ");
          const ccx = fr.pts.reduce((a, p) => a + p[0], 0) / fr.pts.length;
          const ccy = fr.pts.reduce((a, p) => a + p[1], 0) / fr.pts.length;
          const [lix, liy] = iso(ccx, ccy, z);
          _emitDRoom(room, pp, lix, liy);
        }
      } else {
      for (const m of group) {
        const mapPt = (mapTransforms[m.id] || {}).mapPt; if (!mapPt) continue;
        for (const [room, b] of Object.entries(m.room_bounds || {})) {
          if (!b || b.type !== "poly" || !Array.isArray(b.points) || b.points.length < 3) continue;
          const pp = b.points.map(p => { const [wx, wy] = mapPt(p[0], p[1]); return pt(iso(wx, wy, z)); }).join(" ");
          const ccx = b.points.reduce((a, p) => a + p[0], 0) / b.points.length;
          const ccy = b.points.reduce((a, p) => a + p[1], 0) / b.points.length;
          const [lwx, lwy] = mapPt(ccx, ccy);
          const [lix, liy] = iso(lwx, lwy, z);
          _emitDRoom(room, pp, lix, liy);
        }
      }
      }
      s += `<circle cx="${Math.round(BL[0])}" cy="${Math.round(BL[1])}" r="12" fill="${lyrColor}" opacity="0.7"/>`;
      s += `<text x="${Math.round(BL[0])}" y="${Math.round(BL[1]) + 5}" text-anchor="middle" fill="#071008" font-size="11" font-weight="700">${lidx + 1}</text>`;
      s += `</g>`;
    }

    // Overlay: discovered objects at their room positions
    // Objects with a valid room go to that room's iso position.
    // Objects without a room (common for new/unidentified BLE) go to an
    // "unplaced" floating cluster so they're still visible on the map.
    const DISCO_COLORS = ["#e879f9", "#60a5fa", "#f87171", "#34d399", "#fbbf24", "#fb923c", "#5eead4", "#f472b6", "#a3e635", "#818cf8"];
    const _roomCount = {};
    let unplacedCount = 0;

    // Try to resolve room from source scanner's area if obj.room is missing
    const _radioAreaMap = {};
    for (const r of ((liveSnap?.ble?.radios) || [])) {
      if (r.source && r.area_name) _radioAreaMap[r.source] = r.area_name;
      if (r.name && r.area_name) _radioAreaMap[r.name] = r.area_name;
    }

    const _resolveRoom = (obj) => {
      // 1. Direct room field
      if (obj.room && obj.room !== "unknown" && obj.room !== "not_home") return obj.room;
      // 2. The room of the loudest receiver that has one (roomOfSources)
      return roomOfSources(obj.sources, obj.source, _radioAreaMap);
    };

    // Unplaced cluster position — above the top-left of the map
    const unplacedBaseX = 80;
    const unplacedBaseY = viewY + 50;

    for (let di = 0; di < results.length; di++) {
      const obj = results[di];
      const room = _resolveRoom(obj);
      let px, py;

      const _rPos = room ? (_getObjPos({r: room}) || null) : null;
      if (_rPos) {
        const pos = _rPos;
        const idx = (_roomCount[room] || 0);
        _roomCount[room] = idx + 1;
        const angle = idx * 2.4;
        const radius = 6 + idx * 5;
        px = Math.round(pos[0] + Math.cos(angle) * Math.min(radius, 35));
        // 26 up to the top of the name plate, 18 down to the foot of the halo, 100 wide at most.
        py = Math.round(_clearOfRoomName(room, px, pos[1] + Math.sin(angle) * Math.min(radius, 22), 26, 18, 50));
      } else {
        // Unplaced: arrange in a grid cluster
        const col2 = unplacedCount % 6;
        const row2 = Math.floor(unplacedCount / 6);
        px = unplacedBaseX + col2 * 80;
        py = unplacedBaseY + row2 * 40;
        unplacedCount++;
      }

      const col = DISCO_COLORS[di % DISCO_COLORS.length];
      const isSelected = tb.discoSelected === (obj.key || obj.address);
      const lbl = deviceName(obj, "?").substring(0, 14);
      const kindBadge = obj.kind === "ibeacon" ? "iB" : obj.kind === "private_ble" ? "pBLE" : obj.kind === "entity" ? "ent" : "BLE";

      // Glow ring for selected
      if (isSelected) {
        s += `<circle cx="${px}" cy="${py}" r="22" fill="none" stroke="${col}" stroke-width="2" opacity="0.6">`;
        s += `<animate attributeName="r" values="18;24;18" dur="1.5s" repeatCount="indefinite"/>`;
        s += `</circle>`;
      }
      s += `<g data-disco="${di}" style="cursor:pointer">`;
      s += `<circle cx="${px}" cy="${py}" r="18" fill="${col}" opacity="0.12" pointer-events="all"/>`;
      s += `<circle cx="${px}" cy="${py}" r="10" fill="${col}" stroke="#071008" stroke-width="1.5" opacity="0.95" pointer-events="all"/>`;
      s += `<text x="${px}" y="${py + 3}" text-anchor="middle" fill="#071008" font-size="6" font-weight="700" pointer-events="none">${kindBadge}</text>`;
      const lblW = Math.min(lbl.length * 5.5 + 10, 100);
      s += `<rect x="${px - lblW / 2}" y="${py - 26}" width="${lblW}" height="14" rx="3" fill="#071008" opacity="0.85" pointer-events="all"/>`;
      s += `<text x="${px}" y="${py - 16}" text-anchor="middle" fill="${col}" font-size="9" font-weight="700" pointer-events="none">${_esc(lbl)}</text>`;
      s += `</g>`;
    }

    // Unplaced label
    if (unplacedCount > 0) {
      s += `<text x="${unplacedBaseX}" y="${unplacedBaseY - 14}" fill="#94a3b8" font-size="10" font-weight="600">${_esc(t("Unplaced ({n})", { n: unplacedCount }))}</text>`;
    }

    // Count badge
    const placedCount = results.length - unplacedCount;
    if (results.length) {
      const badgeTxt = placedCount === results.length
        ? tn(results.length, "{n} new object discovered", "{n} new objects discovered")
        : t("{n} discovered ({placed} placed, {unplaced} unplaced)", { n: results.length, placed: placedCount, unplaced: unplacedCount });
      // Size from the actual text (multi-digit counts can run past a fixed width).
      const badgeW = Math.min(badgeTxt.length * 6.5 + 24, 400);
      s += `<rect x="6" y="${viewY + 4}" width="${badgeW}" height="22" rx="4" fill="#071008" opacity="0.85"/>`;
      s += `<text x="${badgeW / 2 + 6}" y="${viewY + 19}" text-anchor="middle" fill="#e879f9" font-size="11" font-weight="700">${badgeTxt}</text>`;
    }

    // Legend
    s += `<line x1="10" y1="${BASE_H + 4}" x2="${W - 10}" y2="${BASE_H + 4}" stroke="#1b3526" stroke-width="0.8"/>`;
    s += _legendSVG();
    s += `</svg>`;
    return s;
  }

  // ── Discovery search ────────────────────────────────────────────────────
  function _runDiscoverySearch() {
    const nowTs = Date.now() / 1000;
    const fromMin = Math.max(tb.discoFromMin, tb.discoToMin);
    const toMin = Math.min(tb.discoFromMin, tb.discoToMin);
    const startTs = nowTs - (fromMin * 60);
    const endTs = nowTs - (toMin * 60);

    // Searched again once a big crowd's older strangers are in.
    const allObjs = (HELD.withHeld(ctx, liveSnap?.objects, () => {
      if (ctx.state.view !== "traceback" || tb.mode !== "discovery" || !mapDiv.isConnected) return;
      _runDiscoverySearch();
      _buildDiscoControls();
      _renderDiscoMap();
    }, { always: true }) || {}).list || [];
    const results = allObjs.filter(o => {
      if (!o.first_seen) return false;
      const fs = new Date(o.first_seen).getTime() / 1000;
      return fs >= startTs && fs <= endTs;
    });
    // Sort newest first
    results.sort((a, b) => {
      const fa = new Date(a.first_seen).getTime();
      const fb = new Date(b.first_seen).getTime();
      return fb - fa;
    });
    tb.discoResults = results;
    tb.discoSelected = null;
  }

  // ── Map display div ────────────────────────────────────────────────────
  const mapDiv = document.createElement("div");
  mapDiv.style.cssText = "overflow:auto;border-radius:8px;background:#071008;padding:8px;margin-bottom:10px";

  // ── Playback helpers ───────────────────────────────────────────────────
  // ── Static base SVG (built once — maps, rooms, receivers) ──────────────
  let _staticBase = null;
  let _overlayDiv = null;
  function _ensureStaticBase() {
    if (_staticBase) return;
    _staticBase = _buildStaticSVG();
  }

  function _buildStaticSVG() {
    const maxIsoZ = sortedIsoLevels.length ? sortedIsoLevels[sortedIsoLevels.length - 1] : 0;
    const viewY = Math.min(0, CY - maxIsoZ * _ovFG - 50);
    const HTOTAL = BASE_H + LEGEND_H - viewY;
    // Build just the static layers (defs + floor slabs + rooms + receivers)
    const full = _buildTracebackSVG(-1); // -1 = no frame overlay
    return { svg: full, viewY, HTOTAL };
  }

  // ── Full house activity: the Atlas map, drawn from history ──────────────
  function _houseFrameColor(key) {
    if (!tb._colorMap) {
      const TB_COLORS = ["#fbbf24", "#60a5fa", "#f87171", "#34d399", "#c4b5fd", "#fb923c", "#5eead4", "#f472b6", "#a3e635", "#818cf8"];
      tb._colorMap = {};
      let ci = 0;
      for (const f of tb.frames) for (const o of (f.o || [])) {
        if (!tb._colorMap[o.k]) { tb._colorMap[o.k] = TB_COLORS[ci % TB_COLORS.length]; ci++; }
      }
    }
    return tb._colorMap[key] || "#fbbf24";
  }

  // A fetch started by an earlier mount of this tab still repaints THIS one.
  let _chainedPending = null;
  function _houseLoaded() {
    // A detached earlier mount must not touch the shared timeline: its
    // _applyHouseFrames would start playback in its own, invisible closure.
    if (mapDiv.isConnected === false) return;
    _applyHouseFrames();                       // merged even while Insights is open
    if (!_houseActive()) return;
    _buildControls();
    _renderHouseEvents(true);
    _renderFrame();
  }

  let _regTimer = null;
  function _startHouseLoad() {
    const hs = tb.house, win = tb._loadedRange;
    // The same rolling window moved on: the last read draws until this one lands (_applyHouseFrames).
    houseActivity.loadHouseHistory(ctx, hs, win[0], win[1], { keep: _rolledOn(hs.window, win) });
    _chainedPending = hs.pending;
    hs.pending.then(_houseLoaded);
  }
  const _retryHtml = `<button class="btn tiny" data-house-retry>${_esc(t("Retry"))}</button>`;
  function _wireRetry() {
    const retry = mapDiv.querySelector && mapDiv.querySelector("[data-house-retry]");
    if (retry) retry.addEventListener("click", () => { tb.house.window = null; tb.house.error = null; _renderHouseFrame(); });
  }

  function _renderHouseFrame() {
    const hs = tb.house;
    const devices = !!hs.devices;
    const win = tb._loadedRange;
    const stale = win && (!hs.window || hs.window[0] !== win[0] || hs.window[1] !== win[1]);
    if (hs.loading && hs.pending && _chainedPending !== hs.pending) {
      _chainedPending = hs.pending;
      hs.pending.then(_houseLoaded);
    }
    // The house's history is only for the devices (no-devices mode draws the
    // Atlas and the beacons). The entity list comes from the live house
    // (filled by renderHouseFrame); start the fetch BEFORE the status is
    // written, so it says "Loading".
    if (devices && !hs.eids.length) houseActivity.refreshHouseDevices(ctx, hs, _onHouseRegistry);
    if (devices && stale && !hs.loading && hs.eids.length) _startHouseLoad();
    const errLine = devices && hs.error ? `${_esc(t("House history unavailable: {why}", { why: hs.error.substring(0, 80) }))} ${_retryHtml}` : null;

    if (!tb.frames.length) {
      mapDiv.innerHTML = `<div style="text-align:center;padding:40px;color:#64748b;font-size:14px">${
        !devices ? _esc(t("No beacon activity in this time range. Try a longer range — or turn on 💡 Devices to play the house back."))
        : hs.loading ? _esc(t("Loading house history…")) : errLine || _esc(t("No beacon or house activity in this time range. Try a longer range."))}</div>`;
      _wireRetry();
      _renderHouseEvents();
      return;
    }
    const scanners = new Set(((ctx.state.live?.snapshot?.ble?.radios) || [])
      .flatMap(r => [r.source, r.name]).filter(Boolean).map(v => String(v).toUpperCase()));
    const frame = tb.frames[tb.frameIdx];
    const ts = frame.ts;
    // What changed at this very moment (a frame of its own —
    // mergeHouseFrames): ringed on the map and named here.
    const events = devices ? _devEvents() : [];
    const changed = events.filter(e => Math.abs(e.t - ts * 1000) < 1);
    const svg = houseActivity.renderHouseFrame(ctx, hs, tb.frames, tb.frameIdx, {
      keep: (o) => !scanners.has(String(o.k || "").toUpperCase()),
      colorOf: _houseFrameColor,
      labelOf: (o) => String(o.n || o.k || "?").replace(/^(entity:|ble:|sensor\.|device_tracker\.)/, "").replace(/_/g, " ").substring(0, 16),
    }, _onHouseRegistry, { changedEids: changed.map(e => e.eid), devices });
    // The devices the map shows changed since the frames were built (the
    // registry landed, a device hidden on the Atlas): re-applied after this
    // render, never inside it.
    if (devices && typeof tb._framesFrom === "string" && tb._framesFrom !== _framesKeyOf(hs) && !_reapplyQueued) {
      _reapplyQueued = true;
      setTimeout(_onHouseRegistry, 0);
    }
    let done = 0;
    for (const e of events) { if (e.t <= ts * 1000) done++; else break; }
    const changedTxt = changed.length
      ? " · " + changed.slice(0, 3).map(e => `${_esc(e.name)} → ${_esc(e.to)}`).join(", ")
        + (changed.length > 3 ? " " + _esc(t("+{n} more", { n: changed.length - 3 })) : "")
      : "";
    const status = !devices ? _esc(t("Beacons on your Atlas map"))
      : hs.loading ? _esc(t("Loading house history…"))
      : errLine || (_esc(t("{done} of {n} device changes so far", { done, n: events.length })) + changedTxt
        + (houseActivity.inVacation(hs.vacationPeriods, ts * 1000) ? " · " + _esc(t("🌴 Vacation Mode on")) : "")
        + (frame.house && !(frame.o || []).length ? " · " + _esc(t("no tracked beacon home")) : ""));
    mapDiv.innerHTML =
      `<div style="display:flex;gap:10px;align-items:center;margin-bottom:6px;font-size:12px;flex-wrap:wrap">` +
      `<span style="font-family:monospace;font-weight:700;color:#fbbf24;font-size:15px">${_esc(_fmtDate(ts))}</span>` +
      `<span style="color:#94a3b8">${status}</span>` +
      `<span style="margin-left:auto;color:#64748b;font-family:monospace">${tb.frameIdx + 1} / ${tb.frames.length}</span></div>` + svg;
    houseActivity.relayBeacons?.(mapDiv, hs.beaconMemo);
    _wireRetry();
    // The entity registry (rooms for every light) may still be arriving:
    // look again once shortly — one timer per mount, never a chain per render.
    if (hs.regLoading && !tb.playing && !_regTimer) {
      _regTimer = setTimeout(() => { _regTimer = null; if (_houseActive() && mapDiv.isConnected !== false) _renderHouseFrame(); }, 1500);
    }
    _renderHouseEvents();
    if (!tb.playing || prefersStill()) _holdStill();
  }

  // Side list of the house's changes; tap one to jump there. Built once per
  // history load around the playhead, then only re-shaded as playback moves
  // (review 2026-09-23: rebuilding it every frame stole clicks and scroll).
  const houseEventsCard = document.createElement("div");
  houseEventsCard.className = "card";
  houseEventsCard.style.cssText = "margin-bottom:10px;max-height:260px;overflow:auto;font-size:12px";
  const EVENTS_SHOWN = 400;
  let _evBuilt = null, _evRows = [], _evFrom = 0;
  function _renderHouseEvents(force) {
    const hs = tb.house;
    const events = _devEvents();
    const nowMs = tb.frames[tb.frameIdx] ? tb.frames[tb.frameIdx].ts * 1000 : Infinity;
    let at = 0;
    while (at < events.length && events[at].t <= nowMs) at++;
    const key = `${_framesKeyOf(hs)}|${hs.loading}|${events.length}|${hs.error || ""}`;
    // A window clamped to either end of the list stays put while the playhead
    // is inside it (re-review: rebuilt every frame near the start and end).
    const inRange = (at >= _evFrom + 50 || _evFrom === 0)
      && (at <= _evFrom + EVENTS_SHOWN - 50 || _evFrom + EVENTS_SHOWN >= events.length);
    if (!force && _evBuilt === key && (inRange || events.length <= EVENTS_SHOWN)) {
      for (const r of _evRows) {
        const op = r.t <= nowMs ? "1" : "0.4";
        if (r.el.style.opacity !== op) r.el.style.opacity = op;
      }
      return;
    }
    _evBuilt = key;
    _evRows = [];
    houseEventsCard.innerHTML = "";
    const head = document.createElement("div");
    head.style.cssText = "font-weight:700;font-size:13px;margin-bottom:6px;color:#fbbf24";
    head.textContent = t("🏠 House activity");
    houseEventsCard.appendChild(head);
    if (!events.length) {
      const m = document.createElement("div");
      m.className = "muted";
      m.textContent = hs.loading ? t("Loading…") : hs.error ? t("House history unavailable — see Retry above the map.")
        : t("Nothing on the Atlas changed in this window.");
      houseEventsCard.appendChild(m);
      return;
    }
    _evFrom = Math.max(0, Math.min(at - EVENTS_SHOWN / 2, events.length - EVENTS_SHOWN));
    const shown = events.slice(_evFrom, _evFrom + EVENTS_SHOWN);
    if (shown.length < events.length) {
      const note = document.createElement("div");
      note.className = "muted";
      note.style.cssText = "font-size:11px;margin-bottom:4px";
      note.textContent = t("Showing {shown} of {n} changes, around the playhead — scrub to see others.", { shown: shown.length, n: events.length });
      houseEventsCard.appendChild(note);
    }
    for (const e of shown) {
      const row = document.createElement("div");
      row.style.cssText = `display:flex;gap:8px;padding:2px 4px;cursor:pointer;border-radius:4px;opacity:${e.t <= nowMs ? 1 : 0.4}`;
      const d = new Date(e.t);
      const when = d.toLocaleDateString([], { month: "short", day: "numeric" }) + " "
        + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      row.innerHTML = `<span style="font-family:monospace;color:#94a3b8">${_esc(when)}</span>` +
        `<span style="flex:1">${e.vacation ? `<span title="${_esc(t("Switched by Vacation Mode"))}">🌴 </span>` : ""}${_esc(e.name)}</span>` +
        `<span style="color:#fbbf24">${_esc(e.from)} → ${_esc(e.to)}</span>`;
      row.addEventListener("click", () => {
        _stopPlayback();
        // The event has a frame of its own (mergeHouseFrames): land ON it.
        let i = 0;
        while (i < tb.frames.length - 1 && tb.frames[i].ts * 1000 < e.t) i++;
        tb.frameIdx = i;
        _renderFrame();
        _updateScrubber();
      });
      houseEventsCard.appendChild(row);
      _evRows.push({ t: e.t, el: row });
    }
  }

  function _renderFrame() {
    if (_houseActive()) { _renderHouseFrame(); return; }
    if (!tb.frames.length) {
      mapDiv.innerHTML = `<div style="text-align:center;padding:40px;color:#64748b;font-size:14px">${_esc(t("No traceback frames loaded. Select a time range and press Play."))}</div>`;
      return;
    }
    if (!_staticBase || !_overlayDiv) {
      // First render: build static base SVG (no overlay), then inject overlay via <g>
      mapDiv.innerHTML = _buildTracebackSVG(-1);
      _staticBase = true;
      const svgEl = mapDiv.querySelector("svg");
      if (svgEl) {
        _overlayDiv = document.createElementNS("http://www.w3.org/2000/svg", "g");
        _overlayDiv.setAttribute("id", "tb-overlay");
        svgEl.appendChild(_overlayDiv);
      }
      // Immediately populate the overlay with current frame content
      if (_overlayDiv) {
        const dynSvg = _buildDynamicOverlay(tb.frameIdx);
        if (dynSvg) {
          const tmp = document.createElement("div");
          tmp.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg">${dynSvg}</svg>`;
          const tmpSvg = tmp.querySelector("svg");
          if (tmpSvg) {
            while (tmpSvg.firstChild) _overlayDiv.appendChild(tmpSvg.firstChild);
          }
        }
      }
    } else {
      // Fast path: rebuild the dynamic overlay (trails + objects). Trail
      // shapes carry no data-obj-key, so mergeObjectLayer just swaps them
      // fresh every frame like the old code did; the keyed object markers
      // glide to their next-frame position instead of teleporting — see
      // iso_motion.js's header for why this can't be a straight innerHTML
      // rebuild, and why it's verified live rather than unit tested.
      if (_overlayDiv) {
        const dynSvg = _buildDynamicOverlay(tb.frameIdx);
        mergeObjectLayer(_overlayDiv, dynSvg);
      }
    }
    if (!tb.playing || prefersStill()) _holdStill();
  }

  // Reset static base when focus/params change
  function _resetStaticBase() {
    _staticBase = null;
    _overlayDiv = null;
  }

  // Build ONLY the dynamic overlay (trails + current-frame objects) as SVG fragment
  function _buildDynamicOverlay(frameIdx) {
    if (!tb.frames.length || frameIdx < 0 || frameIdx >= tb.frames.length) return "";
    // Reuse the full builder but extract just the overlay portion
    // by building the full SVG and stripping the static prefix.
    // This is still faster than innerHTML on the full SVG because
    // we only insert into the existing DOM tree, not reparse it all.
    const full = _buildTracebackSVG(frameIdx);
    // The overlay starts after the static marker comment (or after the last </g> of floor slabs)
    // For simplicity, just return the trail + object portion.
    // We know the static part ends with the floor legend, and the dynamic part follows.
    // Since full rebuild is fast (string ops), the perf gain comes from NOT reparsing
    // the entire SVG DOM — we only update the <g id="tb-overlay"> contents.
    const marker = "<!-- TB_OVERLAY_START -->";
    const idx = full.indexOf(marker);
    if (idx < 0) return "";
    const end = full.lastIndexOf("</svg>");
    if (end < 0) return "";
    return full.substring(idx + marker.length, end);
  }

  function _updateScrubber() {
    const scrubber = ctrlCard.querySelector('#tb-scrubber');
    if (scrubber) scrubber.value = String(tb.frameIdx);
    _updateTimeLbl();
  }

  function _updateTimeLbl() {
    const timeLbl = ctrlCard.querySelector("#tb-time-lbl");
    if (timeLbl && tb.frames[tb.frameIdx]) {
      timeLbl.textContent = _fmtDate(tb.frames[tb.frameIdx].ts);
    }
    const progLbl = ctrlCard.querySelector("#tb-progress-lbl");
    if (progLbl) progLbl.textContent = `${tb.frameIdx + 1} / ${tb.frames.length}`;
  }

  function _startPlayback() {
    if (tb._animTimer) cancelAnimationFrame(tb._animTimer);
    tb.playing = true;
    _holdStill();
    // One playback at a time: a tick of an earlier one ends itself.
    const gen = (tb._playGen = (tb._playGen || 0) + 1);
    tb._playStartTs = performance.now();
    tb._playStartFrame = tb.frameIdx;
    const totalFrames = tb.frames.length;
    // No 16 ms floor: a long list advances several frames per animation tick
    // rather than running over the chosen duration.
    const msPerFrame = Math.max(1, (tb.playDurationS * 1000) / totalFrames);

    function _tick(now) {
      if (!tb.playing || tb._playGen !== gen) return;
      const elapsed = now - tb._playStartTs;
      const targetFrame = tb._playStartFrame + Math.floor(elapsed / msPerFrame);
      if (targetFrame >= totalFrames - 1) {
        tb.frameIdx = totalFrames - 1;
        _renderFrame();
        _updateScrubber();
        _stopPlayback();
        _buildControls();
        return;
      }
      if (targetFrame > tb.frameIdx) {
        tb.frameIdx = targetFrame;
        _renderFrame();
        _updateScrubber();
      }
      tb._animTimer = requestAnimationFrame(_tick);
    }
    tb._animTimer = requestAnimationFrame(_tick);
  }

  function _stopPlayback() {
    _endPlayback(tb);
    _holdStill();
  }

  // Paused, Traceback holds still (graphics review 2026-12-05, D3, the owner's pick). Its trails marched and its
  // rings pulsed with playback paused or not yet started: 31-44 % of the main thread busy, against 1-2 % held. Now a
  // playback that is not playing stops every endless animation on its map, Traceback's own and Full house
  // activity's Atlas frame alike (both are drawn into mapDiv), and Play starts them again; while playing, the look
  // is as it was. The SVGs' own animations (SMIL) stop with their clock (pauseAnimations: each shows the frame it
  // was at). Endless CSS animations inside (iso_motion.js endlessAnimations) are paused one by one, and only those
  // are played again: a glide (a transition) still lands, and a one-shot animation is left as it is. Discovery is not playback
  // and keeps its pulse. Called on Play and Pause, and after each frame drawn while not playing (a scrub, a jump,
  // Full house activity's new frame), since a newly drawn map starts out moving. (_heldAnims: declared at the top.)
  // Reduced motion (the screen's OS asks for it, D2 "follow the OS everywhere"): the loops hold still while playing
  // too, and on Discovery's map; playback itself still steps through its frames. Other screens: as above.
  function _holdStill() {
    const still = prefersStill() || (tb.mode === "playback" && !tb.playing);
    for (const svg of mapDiv.querySelectorAll("svg")) {
      if (typeof svg.pauseAnimations !== "function") continue;
      if (still) svg.pauseAnimations(); else svg.unpauseAnimations();
    }
    if (!still) {
      for (const a of _heldAnims) { try { a.play(); } catch (_) { /* its element is gone */ } }
      _heldAnims.clear();
      return;
    }
    for (const a of _heldAnims) if (!a.effect || !a.effect.target || !a.effect.target.isConnected) _heldAnims.delete(a);   // drawn over since
    for (const a of endlessAnimations(mapDiv)) { a.pause(); _heldAnims.add(a); }
  }

  // ── Export ────────────────────────────────────────────────────────────
  // Traceback carries the richest per-frame data of the three diagnostic
  // history views (x_m/y_m, room, rssi, confidence, scanner) yet was the
  // only one with no export at all — Forensics and Insights both already
  // have one. Same escaper/download helper as insights.js's own export
  // (matching, not shared, per this codebase's existing convention there);
  // exports exactly the currently-loaded playback window (tb.frames), one
  // CSV row per (frame, object) pair since a frame holds every object seen
  // in that ~10s tick, not one object each.
  function _csvEsc(v) {
    v = String(v == null ? "" : v);
    if (/^[=+\-@\t\r]/.test(v)) v = "'" + v;
    return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  }

  function _downloadBlob(content, type, filename) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  function _tracebackFilename(ext) {
    return `padspan-traceback-${new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19)}.${ext}`;
  }

  function _exportTracebackCsv() {
    const lines = ["timestamp,key,name,room,floor,x_m,y_m,confidence,rssi,scanner,kind"];
    for (const frame of (tb.rawFrames || tb.frames)) {
      const ts = new Date(frame.ts * 1000).toISOString();
      for (const o of frame.o || []) {
        lines.push([
          ts, o.k, o.n || "", o.r, o.f || "",
          o.x_m ?? "", o.y_m ?? "", o.c ?? "", o.rssi ?? "", o.src || "", o.t || "",
        ].map(_csvEsc).join(","));
      }
    }
    _downloadBlob(lines.join("\n"), "text/csv", _tracebackFilename("csv"));
  }

  function _exportTracebackJson() {
    _downloadBlob(JSON.stringify(tb.rawFrames || tb.frames, null, 2), "application/json", _tracebackFilename("json"));
  }

  // ── Controls card ──────────────────────────────────────────────────────
  const ctrlCard = document.createElement("div");
  ctrlCard.className = "card";
  ctrlCard.style.cssText = "border-color:#92400e;background:#0f0a00";

  function _buildControls() {
    ctrlCard.innerHTML = "";

    // Header
    const hdr = document.createElement("div");
    hdr.style.cssText = "display:flex;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap";
    const title = document.createElement("span");
    title.style.cssText = "font-weight:700;font-size:15px;color:#fbbf24";
    title.textContent = t("Traceback Playback");
    hdr.appendChild(title);
    hdr.appendChild(ctx.helpers.helpBtn("traceback_overview"));
    ctrlCard.appendChild(hdr);

    // Range preset buttons
    const rangeRow = document.createElement("div");
    rangeRow.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:10px";
    const rangeLbl = document.createElement("span");
    rangeLbl.style.cssText = "font-size:12px;color:#94a3b8";
    rangeLbl.textContent = t("Time range:");
    rangeRow.appendChild(rangeLbl);

    const presets = [
      { label: t("5 min"), s: 300 }, { label: t("15 min"), s: 900 }, { label: t("30 min"), s: 1800 },
      { label: t("1 hr"), s: 3600 }, { label: t("4 hr"), s: 14400 }, { label: t("12 hr"), s: 43200 },
      { label: t("1 day"), s: 86400 }, { label: t("3 days"), s: 259200 }, { label: t("7 days"), s: 604800 },
    ];
    for (const p of presets) {
      const btn = document.createElement("button");
      btn.className = "btn inline";
      const isActive = tb.rangePreset === p.s;
      btn.style.cssText = isActive
        ? "font-size:11px;padding:2px 8px;background:#92400e;color:#fbbf24;border-color:#fbbf24;font-weight:700"
        : "font-size:11px;padding:2px 8px;color:#94a3b8";
      btn.textContent = p.label;
      btn.addEventListener("click", async () => {
        _stopPlayback();
        tb.rangePreset = p.s;
        tb.startTs = null;
        tb.endTs = null;
        await _loadTracebackData(true);
        _buildControls();
        _renderFrame();
      });
      rangeRow.appendChild(btn);
    }
    // Custom minutes input
    const _customInput = document.createElement("input");
    _customInput.type = "number"; _customInput.min = "1"; _customInput.max = "99999"; _customInput.step = "1";
    _customInput.placeholder = t("min");
    _customInput.style.cssText = "width:55px;padding:2px 6px;border:1px solid #2d4a38;border-radius:4px;background:#1b3526;color:#e2e8f0;font-size:10px";
    const _customBtn = document.createElement("button");
    _customBtn.className = "btn inline";
    _customBtn.style.cssText = "font-size:10px;padding:2px 8px;color:#94a3b8";
    _customBtn.textContent = t("Go");
    _customBtn.addEventListener("click", async () => {
      const v = parseInt(_customInput.value);
      if (v && v > 0) {
        _stopPlayback();
        tb.rangePreset = v * 60;
        tb.startTs = null; tb.endTs = null;
        await _loadTracebackData(true);
        _buildControls(); _renderFrame();
      }
    });
    rangeRow.appendChild(_customInput);
    rangeRow.appendChild(_customBtn);
    ctrlCard.appendChild(rangeRow);

    // Specific date/time pickers
    const dtRow = document.createElement("div");
    dtRow.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:10px";
    const dtLbl = document.createElement("span");
    dtLbl.style.cssText = "font-size:12px;color:#94a3b8";
    dtLbl.textContent = t("Custom range:");
    dtRow.appendChild(dtLbl);

    const _toLocalISO = (ts) => {
      const d = new Date(ts * 1000);
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    };
    const _dtStyle = "background:#071008;color:#e2e8f0;border:1px solid #2d6a4f;border-radius:4px;padding:3px 6px;font-size:11px";

    const startInput = document.createElement("input");
    startInput.type = "datetime-local";
    startInput.style.cssText = _dtStyle;
    const now = Date.now() / 1000;
    startInput.value = _toLocalISO(tb.startTs || (now - tb.rangePreset));
    dtRow.appendChild(startInput);

    const toSpan = document.createElement("span");
    toSpan.style.cssText = "font-size:12px;color:#64748b";
    toSpan.textContent = t("to");
    dtRow.appendChild(toSpan);

    const endInput = document.createElement("input");
    endInput.type = "datetime-local";
    endInput.style.cssText = _dtStyle;
    endInput.value = _toLocalISO(tb.endTs || now);
    dtRow.appendChild(endInput);

    const dtGoBtn = document.createElement("button");
    dtGoBtn.className = "btn inline";
    dtGoBtn.style.cssText = "font-size:11px;padding:3px 12px;color:#fbbf24;border-color:#92400e;font-weight:600";
    dtGoBtn.textContent = t("Load");
    dtGoBtn.addEventListener("click", async () => {
      const sVal = startInput.value, eVal = endInput.value;
      if (!sVal || !eVal) return;
      _stopPlayback();
      tb.startTs = new Date(sVal).getTime() / 1000;
      tb.endTs = new Date(eVal).getTime() / 1000;
      // Typed the wrong way round: swapped, as Forensics does, instead of
      // a negative range that always read "No data in range".
      if (tb.startTs > tb.endTs) [tb.startTs, tb.endTs] = [tb.endTs, tb.startTs];
      tb.rangePreset = Math.round(tb.endTs - tb.startTs);
      await _loadTracebackData(true);
      _resetStaticBase();
      _buildControls();
      _renderFrame();
    });
    dtRow.appendChild(dtGoBtn);
    ctrlCard.appendChild(dtRow);

    // Object filter
    const filterRow = document.createElement("div");
    filterRow.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px";
    const filterLbl = document.createElement("span");
    filterLbl.style.cssText = "font-size:12px;color:#94a3b8";
    filterLbl.textContent = t("Object:");
    filterRow.appendChild(filterLbl);

    const filterSelect = document.createElement("select");
    filterSelect.style.cssText = "background:#071008;color:#e2e8f0;border:1px solid #2d6a4f;border-radius:4px;padding:3px 8px;font-size:12px;max-width:280px";
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = t("All objects");
    if (!tb.filterKey) allOpt.selected = true;
    filterSelect.appendChild(allOpt);

    const _tbScannerSet = new Set(((ctx.state.live?.snapshot?.ble?.radios) || []).map(r => String(r.source || "").toUpperCase()).filter(Boolean));
    const byKind = {};
    for (const obj of tb.objKeys) {
      // Hide scanners — they're infrastructure, not trackable devices
      if (_tbScannerSet.has(String(obj.key || "").toUpperCase())) continue;
      const kind = obj.kind || "other";
      if (!byKind[kind]) byKind[kind] = [];
      byKind[kind].push(obj);
    }
    const _cleanName = (n) => (n || "").replace(/^entity:/, "").replace(/^ble:/, "").replace(/^sensor\./, "").replace(/^device_tracker\./, "").replace(/_/g, " ");
    for (const [kind, items] of Object.entries(byKind).sort()) {
      const grp = document.createElement("optgroup");
      grp.label = kind === "ble" ? t("BLE Devices") : kind === "entity" ? t("HA Entities") : kind === "ibeacon" ? "iBeacons" : kind === "private_ble" ? t("Private BLE") : kind;
      for (const item of items.sort((a, b) => (a.name || "").localeCompare(b.name || ""))) {
        const opt = document.createElement("option");
        opt.value = item.key;
        opt.textContent = _cleanName(item.name || item.key);
        if (tb.filterKey === item.key) opt.selected = true;
        grp.appendChild(opt);
      }
      filterSelect.appendChild(grp);
    }
    filterSelect.addEventListener("change", async () => {
      _stopPlayback();
      tb.filterKey = filterSelect.value || null;
      tb.filterName = filterSelect.options[filterSelect.selectedIndex]?.textContent || t("All objects");
      await _loadTracebackData();
      _buildControls();
      _renderFrame();
    });
    filterRow.appendChild(filterSelect);

    const infoLbl = document.createElement("span");
    infoLbl.style.cssText = "font-size:11px;color:#64748b;margin-left:auto";
    if (tb.frames.length) {
      const rangeNote = tb._autoExpanded ? t("auto-expanded to full range") : t("{duration} window", { duration: _fmtDuration(tb.rangePreset) });
      infoLbl.textContent = t("{n} frames | {range}", { n: tb.frames.length, range: rangeNote });
    } else {
      infoLbl.textContent = tb.filterKey ? t("No data for this object") : t("No data in range");
    }
    filterRow.appendChild(infoLbl);
    if (tb.frames.length) {
      const exportCsvBtn = document.createElement("button");
      exportCsvBtn.className = "btn tiny";
      exportCsvBtn.textContent = t("Export CSV");
      exportCsvBtn.addEventListener("click", _exportTracebackCsv);
      filterRow.appendChild(exportCsvBtn);
      const exportJsonBtn = document.createElement("button");
      exportJsonBtn.className = "btn tiny";
      exportJsonBtn.textContent = t("Export JSON");
      exportJsonBtn.addEventListener("click", _exportTracebackJson);
      filterRow.appendChild(exportJsonBtn);
      // Share a replay: this window as a short clip with no names in it,
      // made and saved in this browser (share_replay.js). The recorded
      // frames, not Full house activity's merged ones: the clip plays on
      // the floor stack, never the Atlas.
      const shareBtn = document.createElement("button");
      shareBtn.className = "btn tiny";
      shareBtn.dataset.shareReplay = "1";
      shareBtn.textContent = t("Share a replay");
      shareBtn.title = t("A short clip of this stretch, names hidden, saved to your computer");
      shareBtn.addEventListener("click", async () => {
        _stopPlayback();
        _buildControls();
        const share = await import(`./share_replay.js${new URL(import.meta.url).search}`);
        share.openShareReplay(ctx, { frames: tb.rawFrames || tb.frames, scene: _shareScene() });
      });
      filterRow.appendChild(shareBtn);
    }
    ctrlCard.appendChild(filterRow);

    if (!tb.frames.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "text-align:center;padding:20px;color:#64748b;font-size:13px";
      if (tb.filterKey) {
        empty.textContent = t("No traceback data found for \"{name}\". This object may not have been seen recently or may not be identified/followed. Only identified and followed objects are recorded.", { name: tb.filterName });
      } else {
        empty.textContent = t("No traceback data in this time range. Only identified and followed objects are recorded (~10s intervals). Try a longer time range or check back after some time.");
      }
      ctrlCard.appendChild(empty);
      return;
    }

    // Transport controls
    const transport = document.createElement("div");
    transport.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap";

    // Rewind
    const rewBtn = document.createElement("button");
    rewBtn.className = "btn inline";
    rewBtn.style.cssText = "font-size:14px;padding:2px 8px;color:#fbbf24";
    rewBtn.innerHTML = "&#9198;";
    rewBtn.title = t("Jump to start");
    rewBtn.addEventListener("click", () => { tb.frameIdx = 0; _renderFrame(); _updateScrubber(); });
    transport.appendChild(rewBtn);

    // Step back
    const stepBackBtn = document.createElement("button");
    stepBackBtn.className = "btn inline";
    stepBackBtn.style.cssText = "font-size:14px;padding:2px 8px;color:#fbbf24";
    stepBackBtn.innerHTML = "&#124;&#9664;";
    stepBackBtn.title = t("Previous frame");
    stepBackBtn.addEventListener("click", () => {
      if (tb.frameIdx > 0) { tb.frameIdx--; _renderFrame(); _updateScrubber(); }
    });
    transport.appendChild(stepBackBtn);

    // Play/Pause
    const playBtn = document.createElement("button");
    playBtn.className = "btn inline";
    playBtn.style.cssText = tb.playing
      ? "font-size:16px;padding:3px 12px;background:#92400e;color:#fbbf24;border-color:#fbbf24;font-weight:700"
      : "font-size:16px;padding:3px 12px;color:#fbbf24;border-color:#92400e";
    playBtn.innerHTML = tb.playing ? "&#9646;&#9646;" : "&#9654;";
    playBtn.title = tb.playing ? t("Pause") : t("Play");
    playBtn.addEventListener("click", () => {
      if (tb.playing) { _stopPlayback(); } else { _startPlayback(); }
      _buildControls();
    });
    transport.appendChild(playBtn);

    // Step forward
    const stepFwdBtn = document.createElement("button");
    stepFwdBtn.className = "btn inline";
    stepFwdBtn.style.cssText = "font-size:14px;padding:2px 8px;color:#fbbf24";
    stepFwdBtn.innerHTML = "&#9654;&#124;";
    stepFwdBtn.title = t("Next frame");
    stepFwdBtn.addEventListener("click", () => {
      if (tb.frameIdx < tb.frames.length - 1) { tb.frameIdx++; _renderFrame(); _updateScrubber(); }
    });
    transport.appendChild(stepFwdBtn);

    // Jump to end
    const endBtn = document.createElement("button");
    endBtn.className = "btn inline";
    endBtn.style.cssText = "font-size:14px;padding:2px 8px;color:#fbbf24";
    endBtn.innerHTML = "&#9197;";
    endBtn.title = t("Jump to end");
    endBtn.addEventListener("click", () => { tb.frameIdx = tb.frames.length - 1; _renderFrame(); _updateScrubber(); });
    transport.appendChild(endBtn);

    // Run time slider (1 min to 60 min)
    const rtWrap = document.createElement("span");
    rtWrap.style.cssText = "display:flex;align-items:center;gap:6px;margin-left:8px";
    const rtLbl = document.createElement("span");
    rtLbl.style.cssText = "font-size:11px;color:#94a3b8;white-space:nowrap";
    rtLbl.textContent = t("Run time:");
    rtWrap.appendChild(rtLbl);

    const rtSlider = document.createElement("input");
    rtSlider.type = "range";
    rtSlider.min = "60";
    rtSlider.max = "3600";
    rtSlider.step = "30";
    rtSlider.value = String(tb.playDurationS);
    rtSlider.style.cssText = "width:100px;accent-color:#fbbf24;cursor:pointer;height:20px";
    rtSlider.title = t("How long the full playback takes");

    const rtValLbl = document.createElement("span");
    rtValLbl.style.cssText = "font-size:11px;color:#fbbf24;font-weight:600;min-width:36px;font-family:monospace";
    rtValLbl.textContent = _fmtDuration(tb.playDurationS);

    rtSlider.addEventListener("input", () => {
      tb.playDurationS = parseInt(rtSlider.value, 10);
      rtValLbl.textContent = _fmtDuration(tb.playDurationS);
      if (tb.playing) { _stopPlayback(); _startPlayback(); }
    });
    rtWrap.appendChild(rtSlider);
    rtWrap.appendChild(rtValLbl);
    transport.appendChild(rtWrap);

    // Current time display
    const timeLbl = document.createElement("span");
    timeLbl.id = "tb-time-lbl";
    timeLbl.style.cssText = "font-size:12px;color:#fbbf24;font-weight:600;margin-left:auto;font-family:monospace";
    const curTs = tb.frames[tb.frameIdx]?.ts;
    timeLbl.textContent = curTs ? _fmtDate(curTs) : "--";
    transport.appendChild(timeLbl);

    ctrlCard.appendChild(transport);

    // Timeline scrubber
    const scrubberWrap = document.createElement("div");
    scrubberWrap.style.cssText = "position:relative;margin-bottom:6px";

    const scrubber = document.createElement("input");
    scrubber.id = "tb-scrubber";
    scrubber.type = "range";
    scrubber.min = "0";
    scrubber.max = String(Math.max(0, tb.frames.length - 1));
    scrubber.value = String(tb.frameIdx);
    scrubber.style.cssText = "width:100%;accent-color:#fbbf24;cursor:pointer;height:24px";
    scrubber.addEventListener("input", () => {
      tb.frameIdx = parseInt(scrubber.value, 10);
      _renderFrame();
      _updateTimeLbl();
    });
    scrubberWrap.appendChild(scrubber);

    // Time markers
    const markerRow = document.createElement("div");
    markerRow.style.cssText = "display:flex;justify-content:space-between;font-size:10px;color:#64748b;padding:0 2px";
    const startStr = tb.frames.length ? _fmtDate(tb.frames[0].ts) : "--";
    const endStr = tb.frames.length ? _fmtDate(tb.frames[tb.frames.length - 1].ts) : "--";
    markerRow.appendChild(document.createTextNode(startStr));
    const progLbl = document.createElement("span");
    progLbl.id = "tb-progress-lbl";
    progLbl.style.cssText = "color:#94a3b8";
    progLbl.textContent = `${tb.frameIdx + 1} / ${tb.frames.length}`;
    markerRow.appendChild(progLbl);
    markerRow.appendChild(document.createTextNode(endStr));
    scrubberWrap.appendChild(markerRow);

    ctrlCard.appendChild(scrubberWrap);
  }

  // ── Iso controls (Floor / Spacing / L/R / Save / Reset) ────────────────
  const isoCtrlRow = document.createElement("div");
  isoCtrlRow.style.cssText = "display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px";

  // Floor focus slider
  const floorLbl = document.createElement("span");
  floorLbl.style.cssText = "font-size:12px;color:#94a3b8";
  floorLbl.textContent = t("Floor:");
  // A label, its slider and its value are one unit that does not break: when
  // the row wraps (a phone) the whole unit moves to the next line, never the
  // slider alone. A plain inline span, so an unwrapped row is laid out as it
  // always was.
  const _ctrlUnit = () => {
    const g = document.createElement("span");
    g.style.cssText = "white-space:nowrap";
    isoCtrlRow.appendChild(g);
    return g;
  };
  const floorUnit = _ctrlUnit();
  floorUnit.appendChild(floorLbl);

  const focusLbl = document.createElement("span");
  focusLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:80px;display:inline-block";
  focusLbl.textContent = _getFocusLbl(ctx.state._overviewIsoFocusIdx);

  const focusSlider = document.createElement("input");
  focusSlider.type = "range"; focusSlider.min = "0"; focusSlider.max = String(_isoPos.length-1);
  focusSlider.style.cssText = "width:130px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  focusSlider.value = String(ctx.state._overviewIsoFocusIdx);
  focusSlider.addEventListener("input", ()=>{
    if (_houseActive()) {
      tb.house.focusIdx = parseInt(focusSlider.value, 10);
      _syncFocusSlider();
      _renderFrame();
      return;
    }
    ctx.state._overviewIsoFocusIdx = parseInt(focusSlider.value, 10);
    focusZ = _isoPos[Math.max(0, Math.min(ctx.state._overviewIsoFocusIdx, _isoPos.length-1))];
    focusLbl.textContent = _getFocusLbl(ctx.state._overviewIsoFocusIdx);
    _rebuildRoomPositions();
    _resetStaticBase();
    _renderFrame();
  });
  floorUnit.appendChild(focusSlider);
  floorUnit.appendChild(focusLbl);
  // In house mode the slider walks the Atlas's floors (fabric floors, the
  // list the Atlas drawing uses), not the photo z_levels of the 3D stack.
  function _syncFocusSlider() {
    if (_houseActive()) {
      const { positions, labelOf } = houseActivity.atlasFocusPositions(ctx.state.model, ctx.state._overviewFloorGap, ctx.state._overviewHorizGap);
      if (tb.house.focusIdx == null) tb.house.focusIdx = ctx.state.settings?.traceback_house_focus ?? 0;
      tb.house.focusIdx = Math.max(0, Math.min(tb.house.focusIdx, positions.length - 1));
      focusSlider.max = String(positions.length - 1);
      focusSlider.value = String(tb.house.focusIdx);
      focusLbl.textContent = labelOf(tb.house.focusIdx);
    } else {
      focusSlider.max = String(_isoPos.length - 1);
      focusSlider.value = String(ctx.state._overviewIsoFocusIdx);
      focusLbl.textContent = _getFocusLbl(ctx.state._overviewIsoFocusIdx);
    }
  }

  // Spacing slider
  const ovSpacingLbl = document.createElement("span");
  ovSpacingLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:8px";
  ovSpacingLbl.textContent = t("Spacing:");
  const gapUnit = _ctrlUnit();
  gapUnit.appendChild(ovSpacingLbl);

  const ovGapLbl = document.createElement("span");
  ovGapLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
  ovGapLbl.textContent = String(ctx.state._overviewFloorGap);
  const ovGapSlider = document.createElement("input");
  ovGapSlider.type="range"; ovGapSlider.min="60"; ovGapSlider.max="420"; ovGapSlider.step="10";
  ovGapSlider.style.cssText = "width:110px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  ovGapSlider.value = String(ctx.state._overviewFloorGap);
  ovGapSlider.addEventListener("input",()=>{
    ctx.state._overviewFloorGap = parseInt(ovGapSlider.value, 10);
    _ovFG = ctx.state._overviewFloorGap;
    ovGapLbl.textContent = String(ctx.state._overviewFloorGap);
    _rebuildRoomPositions();
    _resetStaticBase();
    _renderFrame();
  });
  gapUnit.appendChild(ovGapSlider);
  gapUnit.appendChild(ovGapLbl);

  // L/R horizontal offset slider
  const ovLRLbl = document.createElement("span");
  ovLRLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:8px";
  ovLRLbl.textContent = "L/R:";
  const lrUnit = _ctrlUnit();
  lrUnit.appendChild(ovLRLbl);

  const ovHorizLbl = document.createElement("span");
  ovHorizLbl.style.cssText = "font-size:12px;color:#94a3b8;min-width:36px;display:inline-block;text-align:right";
  ovHorizLbl.textContent = String(ctx.state._overviewHorizGap);
  const ovHorizSlider = document.createElement("input");
  ovHorizSlider.type="range"; ovHorizSlider.min="-520"; ovHorizSlider.max="520"; ovHorizSlider.step="10";
  ovHorizSlider.style.cssText = "width:110px;accent-color:#52b788;vertical-align:middle;cursor:pointer";
  ovHorizSlider.value = String(ctx.state._overviewHorizGap);
  ovHorizSlider.addEventListener("input",()=>{
    ctx.state._overviewHorizGap = parseInt(ovHorizSlider.value, 10);
    _ovHG = ctx.state._overviewHorizGap;
    ovHorizLbl.textContent = String(ctx.state._overviewHorizGap);
    _rebuildRoomPositions();
    _resetStaticBase();
    _renderFrame();
  });
  lrUnit.appendChild(ovHorizSlider);
  lrUnit.appendChild(ovHorizLbl);

  // Save button
  const ovSaveLbl = document.createElement("span");
  ovSaveLbl.style.cssText = "font-size:11px;color:#94a3b8;min-width:50px";
  const ovSaveBtn = document.createElement("button");
  ovSaveBtn.className = "btn inline";
  ovSaveBtn.style.cssText = "padding:2px 10px;font-size:12px";
  ovSaveBtn.title = t("Save these slider positions so both Overview and Traceback use the same layout");
  ovSaveBtn.textContent = t("Save");
  ovSaveBtn.addEventListener("click", async ()=>{
    ovSaveBtn.disabled = true;
    try{
      // House mode walks the Atlas's floors — a different list from the 3D
      // stack's photo floors — so it keeps its floor under its own key;
      // overview_iso_focus stays the 3D stack's (round 4).
      const house = _houseActive();
      const houseFocus = tb.house.focusIdx;
      await ctx.actions.settingsSet(house ? {
        overview_iso_floor_gap: ctx.state._overviewFloorGap,
        overview_iso_horiz_gap: ctx.state._overviewHorizGap,
        traceback_house_focus:  houseFocus,
      } : {
        overview_iso_floor_gap: ctx.state._overviewFloorGap,
        overview_iso_horiz_gap: ctx.state._overviewHorizGap,
        overview_iso_focus:     ctx.state._overviewIsoFocusIdx,
      });
      ovSaveLbl.textContent = t("Saved \u2713");
      setTimeout(()=>{ ovSaveLbl.textContent = ""; }, 2000);
    }catch(e){ ovSaveLbl.textContent = t("Error"); }
    ovSaveBtn.disabled = false;
  });

  // Reset button
  const ovResetBtn = document.createElement("button");
  ovResetBtn.className = "btn inline";
  ovResetBtn.style.cssText = "padding:2px 10px;font-size:12px;margin-left:6px";   // a gap from Save
  ovResetBtn.title = t("Reset sliders to default values");
  ovResetBtn.textContent = t("Reset");
  ovResetBtn.addEventListener("click", async ()=>{
    ctx.state._overviewFloorGap = 150; _ovFG = 150;
    ctx.state._overviewHorizGap = 0;   _ovHG = 0;
    ctx.state._overviewIsoFocusIdx = 0;
    tb.house.focusIdx = 0;
    focusZ = _isoPos[0];
    ovGapSlider.value   = "150"; ovGapLbl.textContent   = "150";
    ovHorizSlider.value = "0";   ovHorizLbl.textContent = "0";
    focusSlider.value   = "0";   focusLbl.textContent   = t("All floors");
    _rebuildRoomPositions();
    _renderFrame();
    ovResetBtn.disabled = true;
    try{
      await ctx.actions.settingsSet({ overview_iso_floor_gap:150, overview_iso_horiz_gap:0, overview_iso_focus:0, traceback_house_focus:0 });
      ovSaveLbl.textContent = t("Reset \u2713");
      setTimeout(()=>{ ovSaveLbl.textContent = ""; }, 2000);
    }catch(e){ ovSaveLbl.textContent = t("Error"); }
    ovResetBtn.disabled = false;
  });
  // Save and Reset stay side by side, 6px apart, and 8px clear of the L/R
  // value before them (the step between the other units of this row).
  const saveUnit = _ctrlUnit();
  saveUnit.style.marginLeft = "8px";
  saveUnit.appendChild(ovSaveBtn);
  saveUnit.appendChild(ovResetBtn);
  isoCtrlRow.appendChild(ovSaveLbl);

  // ── Discovery controls card ───────────────────────────────────────────
  const discoCard = document.createElement("div");
  discoCard.className = "card";
  discoCard.style.cssText = "border-color:#7c3aed;background:#0f000f";

  function _renderDiscoMap() {
    mapDiv.innerHTML = _buildDiscoverySVG(tb.discoResults);
    if (prefersStill()) _holdStill();
    // Attach click handlers via event delegation
    mapDiv.addEventListener("click", _discoMapClick);
  }

  function _discoMapClick(e) {
    let node = e.target;
    while (node && node !== mapDiv) {
      if (node.tagName === "g" || node.tagName === "G") {
        const idx = node.getAttribute("data-disco");
        if (idx !== null) {
          const obj = tb.discoResults[parseInt(idx, 10)];
          if (obj) {
            tb.discoSelected = obj.key || obj.address;
            ctx.actions.showObjectDetail(obj);
            _renderDiscoMap();
          }
          return;
        }
      }
      node = node.parentNode;
    }
  }

  function _buildDiscoControls() {
    discoCard.innerHTML = "";

    // Header
    const hdr = document.createElement("div");
    hdr.style.cssText = "display:flex;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap";
    const title = document.createElement("span");
    title.style.cssText = "font-weight:700;font-size:15px;color:#e879f9";
    title.textContent = t("New Objects Heard");
    hdr.appendChild(title);
    const desc = document.createElement("span");
    desc.style.cssText = "font-size:11px;color:#94a3b8";
    desc.textContent = t("Find objects first discovered in a time window");
    hdr.appendChild(desc);
    discoCard.appendChild(hdr);

    // Time range inputs
    const rangeRow = document.createElement("div");
    rangeRow.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px";

    const fromLbl = document.createElement("span");
    fromLbl.style.cssText = "font-size:12px;color:#94a3b8";
    fromLbl.textContent = t("From");
    rangeRow.appendChild(fromLbl);

    const fromInput = document.createElement("input");
    fromInput.type = "number";
    fromInput.min = "0";
    fromInput.max = "10080"; // 7 days in minutes
    fromInput.value = String(tb.discoFromMin);
    fromInput.style.cssText = "width:70px;background:#071008;color:#e2e8f0;border:1px solid #7c3aed;border-radius:4px;padding:4px 6px;font-size:13px;text-align:center";
    fromInput.addEventListener("change", () => { tb.discoFromMin = Math.max(0, parseInt(fromInput.value, 10) || 0); });
    rangeRow.appendChild(fromInput);

    const fromUnit = document.createElement("span");
    fromUnit.style.cssText = "font-size:12px;color:#94a3b8";
    fromUnit.textContent = t("min ago");
    rangeRow.appendChild(fromUnit);

    const toLbl = document.createElement("span");
    toLbl.style.cssText = "font-size:12px;color:#94a3b8;margin-left:6px";
    toLbl.textContent = t("to");
    rangeRow.appendChild(toLbl);

    const toInput = document.createElement("input");
    toInput.type = "number";
    toInput.min = "0";
    toInput.max = "10080";
    toInput.value = String(tb.discoToMin);
    toInput.style.cssText = "width:70px;background:#071008;color:#e2e8f0;border:1px solid #7c3aed;border-radius:4px;padding:4px 6px;font-size:13px;text-align:center";
    toInput.addEventListener("change", () => { tb.discoToMin = Math.max(0, parseInt(toInput.value, 10) || 0); });
    rangeRow.appendChild(toInput);

    const toUnit = document.createElement("span");
    toUnit.style.cssText = "font-size:12px;color:#94a3b8";
    toUnit.textContent = t("min ago");
    rangeRow.appendChild(toUnit);

    // Search button
    const searchBtn = document.createElement("button");
    searchBtn.className = "btn inline";
    searchBtn.style.cssText = "margin-left:8px;padding:4px 16px;font-size:12px;font-weight:600;background:#2d1854;border-color:#7c3aed;color:#e879f9";
    searchBtn.textContent = t("Search");
    searchBtn.addEventListener("click", () => {
      tb.discoFromMin = Math.max(0, parseInt(fromInput.value, 10) || 0);
      tb.discoToMin = Math.max(0, parseInt(toInput.value, 10) || 0);
      _runDiscoverySearch();
      _buildDiscoControls();
      _renderDiscoMap();
    });
    rangeRow.appendChild(searchBtn);

    discoCard.appendChild(rangeRow);

    // Quick presets
    const presetRow = document.createElement("div");
    presetRow.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:12px";
    const presetLbl = document.createElement("span");
    presetLbl.style.cssText = "font-size:11px;color:#64748b";
    presetLbl.textContent = t("Quick:");
    presetRow.appendChild(presetLbl);

    const presets = [
      { label: t("Last 5 min"), from: 5, to: 0 },
      { label: t("Last 15 min"), from: 15, to: 0 },
      { label: t("Last 30 min"), from: 30, to: 0 },
      { label: t("Last 1 hr"), from: 60, to: 0 },
      { label: t("Last 4 hr"), from: 240, to: 0 },
      { label: t("30-60 min ago"), from: 60, to: 30 },
      { label: t("1-2 hr ago"), from: 120, to: 60 },
      { label: t("2-4 hr ago"), from: 240, to: 120 },
    ];
    for (const p of presets) {
      const btn = document.createElement("button");
      btn.className = "btn inline";
      const isActive = tb.discoFromMin === p.from && tb.discoToMin === p.to;
      btn.style.cssText = isActive
        ? "font-size:10px;padding:2px 8px;background:#7c3aed;color:#fff;border-color:#e879f9;font-weight:700"
        : "font-size:10px;padding:2px 8px;color:#94a3b8";
      btn.textContent = p.label;
      btn.addEventListener("click", () => {
        tb.discoFromMin = p.from;
        tb.discoToMin = p.to;
        fromInput.value = String(p.from);
        toInput.value = String(p.to);
        _runDiscoverySearch();
        _buildDiscoControls();
        _renderDiscoMap();
      });
      presetRow.appendChild(btn);
    }
    discoCard.appendChild(presetRow);

    // Results
    if (!tb.discoResults.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "text-align:center;padding:16px;color:#64748b;font-size:13px";
      empty.textContent = t("No new objects discovered in this time window. Try a wider range or check that objects are within scanner range.");
      discoCard.appendChild(empty);
      return;
    }

    // Results summary
    const summRow = document.createElement("div");
    summRow.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap";
    const summLbl = document.createElement("span");
    summLbl.style.cssText = "font-size:13px;font-weight:600;color:#e879f9";
    summLbl.textContent = tn(tb.discoResults.length, "{n} object found", "{n} objects found");
    summRow.appendChild(summLbl);
    // Kind breakdown
    const kindCounts = {};
    for (const o of tb.discoResults) { kindCounts[o.kind || "ble"] = (kindCounts[o.kind || "ble"] || 0) + 1; }
    const kindStr = Object.entries(kindCounts).map(([k, v]) => `${v} ${k}`).join(", ");
    const kindLbl = document.createElement("span");
    kindLbl.style.cssText = "font-size:11px;color:#94a3b8";
    kindLbl.textContent = "(" + kindStr + ")";
    summRow.appendChild(kindLbl);
    discoCard.appendChild(summRow);

    // Results table
    const table = document.createElement("div");
    table.style.cssText = "max-height:300px;overflow-y:auto;border:1px solid #2d1854;border-radius:6px";

    const tbl = document.createElement("table");
    tbl.className = "table";
    tbl.style.cssText = "width:100%;font-size:12px";
    const thead = document.createElement("thead");
    thead.innerHTML = `<tr><th style="width:50px">${_esc(t("Kind"))}</th><th>${_esc(t("Name / Address"))}</th><th>${_esc(t("Room"))}</th><th>${_esc(t("First Seen"))}</th><th>RSSI</th><th>${_esc(t("Source"))}</th></tr>`;
    tbl.appendChild(thead);

    const tbody = document.createElement("tbody");
    const DISCO_COLORS = ["#e879f9", "#60a5fa", "#f87171", "#34d399", "#fbbf24", "#fb923c", "#5eead4", "#f472b6", "#a3e635", "#818cf8"];
    for (let i = 0; i < tb.discoResults.length; i++) {
      const obj = tb.discoResults[i];
      const col = DISCO_COLORS[i % DISCO_COLORS.length];
      const isSelected = tb.discoSelected === (obj.key || obj.address);
      const tr = document.createElement("tr");
      tr.style.cssText = "cursor:pointer;" + (isSelected ? "background:#1a0a2e;" : "") + "border-bottom:1px solid #1a0a2e";
      tr.addEventListener("click", () => {
        tb.discoSelected = obj.key || obj.address;
        ctx.actions.showObjectDetail(obj);
        _renderDiscoMap();
        // Re-highlight in table
        for (const row of tbody.children) {
          row.style.background = "";
        }
        tr.style.background = "#1a0a2e";
      });
      // Hover
      tr.addEventListener("mouseenter", () => { if (!isSelected) tr.style.background = "#0f051f"; });
      tr.addEventListener("mouseleave", () => { if (tb.discoSelected !== (obj.key || obj.address)) tr.style.background = ""; });

      // Kind
      const kindTd = document.createElement("td");
      const kindBadge = document.createElement("span");
      kindBadge.style.cssText = "font-size:10px;padding:1px 5px;border-radius:3px;font-weight:600;" +
        "background:" + col + "22;color:" + col + ";border:1px solid " + col + "44";
      kindBadge.textContent = obj.kind === "ibeacon" ? "iBeacon" : obj.kind === "private_ble" ? "pBLE" : obj.kind === "entity" ? t("Entity") : "BLE";
      kindTd.appendChild(kindBadge);
      tr.appendChild(kindTd);

      // Name/Address
      const nameTd = document.createElement("td");
      nameTd.style.cssText = "max-width:200px;overflow:hidden;text-overflow:ellipsis";
      const nameMain = document.createElement("div");
      nameMain.style.cssText = "font-weight:600;color:" + col;
      nameMain.textContent = deviceName(obj, "?");
      nameTd.appendChild(nameMain);
      if (obj.address && obj.address !== deviceName(obj, "?")) {
        const addrSub = document.createElement("div");
        addrSub.style.cssText = "font-size:10px;color:#64748b;font-family:monospace";
        addrSub.textContent = obj.address;
        nameTd.appendChild(addrSub);
      }
      if (obj.company_name) {
        const compSub = document.createElement("div");
        compSub.style.cssText = "font-size:10px;color:#94a3b8";
        compSub.textContent = obj.company_name;
        nameTd.appendChild(compSub);
      }
      tr.appendChild(nameTd);

      // Room
      const roomTd = document.createElement("td");
      roomTd.style.cssText = "color:" + (obj.room ? roomColorFn(obj.room) : "#64748b");
      roomTd.textContent = obj.room || "—";
      tr.appendChild(roomTd);

      // First Seen
      const fsTd = document.createElement("td");
      fsTd.style.cssText = "font-size:11px;white-space:nowrap";
      if (obj.first_seen) {
        const fsDate = new Date(obj.first_seen);
        const agoMs = Date.now() - fsDate.getTime();
        const agoMin = Math.round(agoMs / 60000);
        fsTd.textContent = agoMin < 1 ? t("just now") : agoMin < 60 ? t("{n}m ago", { n: agoMin }) : t("{n}h ago", { n: (agoMin / 60).toFixed(1) });
        fsTd.title = fsDate.toLocaleString();
      } else {
        fsTd.textContent = "—";
      }
      tr.appendChild(fsTd);

      // RSSI
      const rssiTd = document.createElement("td");
      rssiTd.style.cssText = "font-family:monospace;font-size:11px";
      rssiTd.textContent = obj.rssi != null ? `${obj.rssi}` : "—";
      tr.appendChild(rssiTd);

      // Source scanner
      const srcTd = document.createElement("td");
      srcTd.style.cssText = "font-size:11px;max-width:120px;overflow:hidden;text-overflow:ellipsis";
      const sources = obj.sources || [];
      if (sources.length) {
        const srcName = bestSource(sources);
        // Try to find friendly name from radios
        const radio = radios.find(r => r.source === srcName);
        srcTd.textContent = radio?.name || srcName || "—";
        if (sources.length > 1) srcTd.textContent += ` +${sources.length - 1}`;
      } else {
        srcTd.textContent = obj.source || "—";
      }
      tr.appendChild(srcTd);

      tbody.appendChild(tr);
    }
    tbl.appendChild(tbody);
    table.appendChild(tbl);
    discoCard.appendChild(table);

    // Tip
    const tip = document.createElement("div");
    tip.style.cssText = "font-size:10px;color:#64748b;margin-top:8px";
    tip.textContent = t("Click any row or map pin to view full object details (manufacturer data, services, signal sources, etc.)");
    discoCard.appendChild(tip);
  }

  // ── Mode toggle ─────────────────────────────────────────────────────────
  const modeRow = document.createElement("div");
  // Wraps between buttons, never inside one: on a phone the labels broke onto
  // two and three lines each ("Full / house / activity"), every button a
  // different height. The buttons inherit the nowrap.
  modeRow.style.cssText = "display:flex;align-items:center;gap:4px;margin-bottom:8px;flex-wrap:wrap;white-space:nowrap";

  const MODE_COLOR = { playback: "#fbbf24", discovery: "#e879f9", insights: "#ffd54f", busytimes: "#f57c00" };
  const _isMapMode = (mode) => mode === "playback" || mode === "discovery";

  // Insights / Busy Times render their own module into this pane; the map,
  // its controls and the Distance card belong to the two map modes only.
  const analyticsPane = document.createElement("div");
  let _distCardRef = null;
  let _mountedAnalytics = null;
  function _applyModeVisibility(mode) {
    const onMap = _isMapMode(mode);
    isoCtrlRow.style.display = onMap ? "" : "none";
    mapDiv.style.display = onMap ? "" : "none";
    ctrlCard.style.display = mode === "playback" ? "" : "none";
    discoCard.style.display = mode === "discovery" ? "" : "none";
    analyticsPane.style.display = onMap ? "none" : "";
    if (_distCardRef) _distCardRef.style.display = onMap ? "" : "none";
    houseBtn.style.display = mode === "playback" ? "" : "none";
    devicesBtn.style.display = _houseActive() ? "" : "none";
    houseEventsCard.style.display = _houseDevices() ? "" : "none";
    _syncFocusSlider();
    // Mount an analytics module only when its mode is newly chosen — a second
    // tap on the active mode keeps what is on screen.
    if (_mountedAnalytics === mode) return;
    _mountedAnalytics = onMap ? null : mode;
    analyticsPane.innerHTML = "";
    if (mode === "insights") analyticsPane.appendChild(insightsView.render(ctx));
    else if (mode === "busytimes") analyticsPane.appendChild(busyTimesView.render(ctx));
  }

  const _makeModeBtn = (label, mode) => {
    const btn = document.createElement("button");
    btn.className = "btn inline";
    const color = MODE_COLOR[mode];
    const isActive = tb.mode === mode;
    btn.style.cssText = isActive
      ? `font-size:12px;padding:4px 14px;font-weight:700;background:${color}22;color:${color};border-color:${color}`
      : "font-size:12px;padding:4px 14px;color:#94a3b8;border-color:#1b3526";
    btn.textContent = label;
    btn.addEventListener("click", () => {
      tb.mode = mode;
      _stopPlayback();
      _applyModeVisibility(mode);
      // Update mode button styles
      for (const c of modeRow.children) {
        const m = c.getAttribute("data-mode");
        if (!m) continue;          // the Full house activity switch styles itself
        if (m === mode) {
          const mCol = MODE_COLOR[m];
          c.style.cssText = `font-size:12px;padding:4px 14px;font-weight:700;background:${mCol}22;color:${mCol};border-color:${mCol}`;
        } else {
          c.style.cssText = "font-size:12px;padding:4px 14px;color:#94a3b8;border-color:#1b3526";
        }
      }
      // Re-render map for current mode. The map div was last drawn by
      // another mode, so the 3D stack's cached base is gone.
      _resetStaticBase();
      if (mode === "playback") {
        // Traceback may have opened in another mode and never loaded.
        if (!ctrlCard.children.length) _loadTracebackData().then(() => { _buildControls(); _renderFrame(); });
        else { _applyHouseFrames(); _buildControls(); _renderHouseEvents(true); _renderFrame(); }
      } else if (mode === "discovery") {
        _runDiscoverySearch();
        _buildDiscoControls();
        _renderDiscoMap();
      }
    });
    btn.setAttribute("data-mode", mode);
    return btn;
  };

  modeRow.appendChild(_makeModeBtn(t("Playback"), "playback"));
  modeRow.appendChild(_makeModeBtn(t("New Objects"), "discovery"));
  modeRow.appendChild(_makeModeBtn(t("Insights"), "insights"));
  modeRow.appendChild(_makeModeBtn(t("Busy Times"), "busytimes"));

  // Full house activity (PadSpan Pro or the add-on of the same name) — an option of Playback, off until picked.
  const houseBtn = document.createElement("button");
  houseBtn.className = "btn inline";
  const _paintHouseBtn = () => {
    houseBtn.textContent = tb.house.on ? t("🏠 Full house activity: on") : t("🏠 Full house activity");
    houseBtn.style.cssText = "margin-left:auto;font-size:12px;padding:4px 14px;" + (tb.house.on
      ? "font-weight:700;background:#fbbf2422;color:#fbbf24;border-color:#fbbf24"
      : "color:#94a3b8;border-color:#1b3526");
  };
  houseBtn.addEventListener("click", () => {
    tb.house.on = !tb.house.on;
    // Full house activity used (the usage report's add-ons.used, once per page load).
    if (tb.house.on) addonUsedSeen((n) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(n); }, "timetravel");
    _paintHouseBtn();
    _applyHouseFrames();    // back to beacon-only frames when it goes off
    _applyModeVisibility(tb.mode);
    _resetStaticBase();     // the 3D stack's cached base is gone from mapDiv either way
    _buildControls();
    _renderHouseEvents(true);
    _renderFrame();
  });
  _paintHouseBtn();
  if (_houseOK) modeRow.appendChild(houseBtn);

  // 💡 Devices — shown only with Full house activity on: the playback then
  // follows every device the Atlas shows through its state over the chosen
  // period, with every tracked object, and rings what changed.
  // This view's own: kept on the shared state it outlived the view, and a
  // reload that never answered blocked the button for good (round 18).
  let _devicesPending = false;
  const devicesBtn = document.createElement("button");
  devicesBtn.className = "btn inline";
  devicesBtn.title = t("Play every device the Atlas shows back through its state over the chosen period — lights, doors, locks, motion, temperature, humidity and air — with every tracked object; what changed is ringed on the map");
  const _paintDevicesBtn = () => {
    devicesBtn.textContent = tb.house.devices ? t("💡 Devices: on") : t("💡 Devices");
    devicesBtn.style.cssText = "font-size:12px;padding:4px 14px;" + (tb.house.devices
      ? "font-weight:700;background:#fbbf2422;color:#fbbf24;border-color:#fbbf24"
      : "color:#94a3b8;border-color:#1b3526");
  };
  devicesBtn.addEventListener("click", async () => {
    // One at a time: a second tap during the reload read devices as still
    // off and fetched the old window's history (review round 17).
    if (_devicesPending) return;
    const on = !tb.house.devices;
    // Stopped, and switched only once the new window is in: a playback tick
    // during the reload fetched the whole house's history for the old,
    // one-object window (review round 16).
    _stopPlayback();
    if (on && tb._loadPromise) {
      _devicesPending = true;
      try { await tb._loadPromise; } finally { _devicesPending = false; }
      if (mapDiv.isConnected === false) return;
    }
    // All the house's activity is every tracked object's too: a chosen one
    // would keep the beacons to that one.
    if (on && tb.filterKey) {
      tb.filterKey = null;
      tb.filterName = t("All objects");
      _devicesPending = true;
      try { await _loadTracebackData(); } finally { _devicesPending = false; }
      // Left while it reloaded: the view on screen now keeps what its button
      // says (round 17: it played devices under an "off" button).
      if (mapDiv.isConnected === false) return;
    }
    tb.house.devices = on;
    _paintDevicesBtn();
    _applyHouseFrames();
    _applyModeVisibility(tb.mode);
    _buildControls();
    _renderHouseEvents(true);
    _renderFrame();
  });
  _paintDevicesBtn();
  if (_houseOK) modeRow.appendChild(devicesBtn);

  // ── Assemble ───────────────────────────────────────────────────────────
  outer.appendChild(modeRow);
  outer.appendChild(isoCtrlRow);
  outer.appendChild(mapDiv);
  outer.appendChild(houseEventsCard);

  // Every mode's card is appended; only the active mode's is visible
  outer.appendChild(ctrlCard);
  outer.appendChild(discoCard);
  outer.appendChild(analyticsPane);

  // The view drawn again while it is on screen (tb.active: not left since; anything but a poll draws it again, the
  // window getting the focus back, a phone app returning, the language landing, a tap): it draws the frames of the
  // window asked for where the playhead is, without reading them again. A read of that window still under way (a
  // new visit's first, a range button's) is waited for: drawn at once, the screen showed the last visit's frames
  // and the fresh ones went to the page it replaced. A new visit, a preset, another window or filter, a rolling
  // window read too long ago (_tbStale), or no load that worked yet: read again.
  const _onScreen = tb.active === true;
  const _key = _loadKey();
  const _redraw = _onScreen && !_fromPreset
    && (tb._loadPromise ? tb._loadingKey === _key : tb._loadedKey === _key && !_tbStale());

  // Mark traceback as active to suppress poll re-renders (panel.js checks this)
  tb.active = true;

  // Auto-load data on tab open
  const _wasPlaying = tb.playing;
  if (tb.mode === "playback") {
    (_redraw ? Promise.resolve(tb._loadPromise).then(_applyHouseFrames) : _loadTracebackData()).then(() => {
      _buildControls();
      _renderFrame();
      // Restart playback if it was interrupted by a re-render
      if (_wasPlaying && tb.frames.length) {
        _startPlayback();
        _buildControls();
      }
    }).catch(err => {
      console.error("Traceback load failed:", err);
      mapDiv.innerHTML = `<div style="text-align:center;padding:40px;color:#f87171;font-size:14px">${_esc(t("Failed to load traceback data: {why}", { why: String(err).substring(0, 100) }))}</div>`;
    });
  } else if (tb.mode === "discovery") {
    _runDiscoverySearch();
    _buildDiscoControls();
    _renderDiscoMap();
  }

  // The poll (panel.js), which never draws Traceback: a rolling window whose read went stale is read again in place,
  // keeping the playhead's moment, so the live edge moves on a screen left open. Not in a hidden tab, not while a
  // read is under way, and not while one of its controls is typed in (a time half typed, a list open) or held down
  // (the scrubber dragged): a browser leaves the focus on a button or slider it tapped, so the focus alone would
  // stop the refresh for good after one tap on a wall screen. It costs a read every tenth of the window, at most one
  // a minute.
  ctx.state._tracebackPolled = () => {
    if (mapDiv.isConnected === false || !tb.active || tb.mode !== "playback" || document.visibilityState === "hidden"
        || tb._loadPromise || !_tbStale()) return;
    const root = ctrlCard.getRootNode ? ctrlCard.getRootNode() : null;
    const focused = root && root.activeElement;
    if (focused && ctrlCard.contains(focused)
        && (focused.matches("select, textarea, input:not([type=range])") || focused.matches(":active"))) return;
    _loadTracebackData().then(() => {
      if (mapDiv.isConnected === false) return;
      _buildControls();
      _renderFrame();
    }).catch(err => console.error("Traceback refresh failed:", err));
  };

  // ── Distance Traveled panel (self-contained, auto-loads data) ────────────
  {
    const distCard = el("div",{class:"card",style:"margin-top:12px"});
    distCard.appendChild(el("div",{style:"display:flex;align-items:center;gap:8px;margin-bottom:4px"},[
      el("div",{style:"font-weight:700;font-size:14px;color:#5eead4"},t("\ud83d\udeb6 Distance Traveled")),
    ]));
    distCard.appendChild(el("div",{class:"muted",style:"font-size:11px;margin-bottom:10px"},
      t("Select a time window and click Load to see how far each object has moved.")));

    // Time window selector + load button
    const windowRow = el("div",{style:"display:flex;gap:6px;margin-bottom:4px;flex-wrap:wrap;align-items:center"});
    const windows = [
      {label:t("15 min"), mins:15}, {label:t("1 hour"), mins:60}, {label:t("4 hours"), mins:240},
      {label:t("24 hours"), mins:1440}, {label:t("7 days"), mins:10080},
    ];
    if (!ctx.state._distWindow) ctx.state._distWindow = 240;
    const _distBtns = [];
    const _activeStyle = "font-size:10px;padding:2px 8px;background:#134e4a;color:#5eead4;border-color:#5eead4;font-weight:700";
    const _inactiveStyle = "font-size:10px;padding:2px 8px;color:#94a3b8";
    const _updateDistBtnStyles = () => {
      for (const {btn: b, mins: m} of _distBtns) {
        b.style.cssText = ctx.state._distWindow === m ? _activeStyle : _inactiveStyle;
      }
    };
    for (const w of windows) {
      const btn = el("button",{class:"btn inline"});
      btn.style.cssText = ctx.state._distWindow === w.mins ? _activeStyle : _inactiveStyle;
      btn.textContent = w.label;
      btn.addEventListener("click", () => { ctx.state._distWindow = w.mins; _updateDistBtnStyles(); _updateDistWindowLbl(); _loadDist(); });
      _distBtns.push({btn, mins: w.mins});
      windowRow.appendChild(btn);
    }
    // Custom minutes input
    const customInput = document.createElement("input");
    customInput.type = "number"; customInput.min = "1"; customInput.max = "99999"; customInput.step = "1";
    customInput.placeholder = t("min");
    customInput.style.cssText = "width:60px;padding:2px 6px;border:1px solid #2d4a38;border-radius:4px;background:#1b3526;color:#e2e8f0;font-size:10px";
    customInput.value = ctx.state._distWindow && !windows.some(w => w.mins === ctx.state._distWindow) ? ctx.state._distWindow : "";
    const customBtn = el("button",{class:"btn inline",style:"font-size:10px;padding:2px 8px"});
    customBtn.textContent = t("Go");
    customBtn.addEventListener("click", () => {
      const v = parseInt(customInput.value);
      if (v && v > 0) { ctx.state._distWindow = v; _updateDistBtnStyles(); _updateDistWindowLbl(); _loadDist(); }
    });
    windowRow.appendChild(customInput);
    windowRow.appendChild(customBtn);
    distCard.appendChild(windowRow);

    // Active window label
    const _distWindowLbl = el("div",{style:"font-size:11px;color:#5eead4;margin-bottom:10px;font-weight:600"});
    const _updateDistWindowLbl = () => {
      const mins = ctx.state._distWindow;
      const preset = windows.find(w => w.mins === mins);
      _distWindowLbl.textContent = preset ? t("Showing: {window}", { window: preset.label }) : t("Showing: {window}", { window: mins < 60 ? mins + " min" : t("{n} hours", { n: mins/60 }) });
    };
    _updateDistWindowLbl();
    distCard.appendChild(_distWindowLbl);

    // Results container
    const distResults = el("div",{});
    distCard.appendChild(distResults);

    // Object filter
    if (!ctx.state._distFilter) ctx.state._distFilter = "";

    // Helper functions
    const centroids = ctx.state.model?.room_geometry_m || {};
    const _centroid = (room) => {
      const g = centroids[room];
      if (!g) return null;
      if (g.type === "poly" && g.points_m?.length >= 3) {
        return [g.points_m.reduce((s,p)=>s+p[0],0)/g.points_m.length, g.points_m.reduce((s,p)=>s+p[1],0)/g.points_m.length];
      }
      if (g.type === "circle") return [g.cx_m, g.cy_m];
      return null;
    };
    const transforms = ctx.state.model?.map_transforms || {};
    // The six-field placement model — see stack_transform.js mapFracToMetres,
    // which this is a local copy of. shear_rad leans the y axis off
    // perpendicular; dropping it measured every distance on a sheared map
    // through a placement the renderer never drew.
    const _toMetres = (x, y, mid) => {
      const t = transforms[mid]; if (!t) return null;
      const sx = t.scale_x_m ?? 1, sy = t.scale_y_m ?? 1, rot = t.rotation_rad||0, sig = t.shear_rad||0;
      let dx = x*sx, dy = y*sy;
      if (Math.abs(rot)>1e-9||Math.abs(sig)>1e-9){const c=Math.cos(rot),s=Math.sin(rot),cq=Math.cos(rot+sig),sq=Math.sin(rot+sig);return[(t.origin_x_m||0)+dx*c-dy*sq,(t.origin_y_m||0)+dx*s+dy*cq];}
      return [(t.origin_x_m||0)+dx,(t.origin_y_m||0)+dy];
    };

    // reuse: the view drawn again while on screen (_onScreen) shows this visit's read of the same window, as the
    // playback does (it read up to 4000 frames again on every redraw), and waits for it while it is under way. A
    // read of the last visit is never shown (leave lets it go), nor one too old to reach now (_rollingStale), nor
    // one that failed.
    async function _loadDist(reuse) {
      distResults.innerHTML = "";
      distResults.appendChild(el("div",{style:"text-align:center;color:#94a3b8;padding:12px"},t("Loading\u2026")));
      try {
        const now = Date.now() / 1000;
        const mins = ctx.state._distWindow || 240;
        const kept = ctx.state._distRead;
        let read = reuse && kept && kept.mins === mins && !_rollingStale(kept.at, mins * 60) ? kept.read : null;
        if (!read) {
          read = Promise.resolve(ctx.actions.wsCall("padspan_ha/traceback_get", {
            start_ts: now - mins * 60, end_ts: now, max_frames: 4000,
          }));
          const mine = ctx.state._distRead = { mins, at: now, read };
          read.catch(() => { if (ctx.state._distRead === mine) ctx.state._distRead = null; });
        }
        const res = await read;
        const frames = res.frames || [];
        distResults.innerHTML = "";

        if (frames.length < 2) {
          distResults.appendChild(el("div",{style:"color:#64748b;font-size:12px;padding:8px"}, t("No traceback data in the last {window}.", { window: mins < 60 ? mins+" min" : t("{n} hr", { n: mins/60 }) })));
          return;
        }

        // Compute distances with velocity-based stillness detection.
        //
        // k-NN position noise (~0.2-1m per poll) causes stationary objects to
        // accumulate phantom distance.  The old approach (flat 0.5m threshold)
        // missed accumulated micro-jitter.  New approach:
        //
        //   1. Track a rolling window of recent step sizes (last 5 frames)
        //   2. If the median step is < 0.8m AND room hasn't changed → device
        //      is "still" → ignore ALL steps in this window (noise floor)
        //   3. Same-room cap lowered to 2m (was 3m) to reject boundary bounce
        //   4. Time-gap scaling: large gaps require proportionally larger steps
        //   5. Steps > 30m are teleport errors (was 50m)
        //
        // This means a TV jittering ±0.3m every poll accumulates 0m, while a
        // person walking 1.5m per poll accumulates correctly.

        const _stationarySet = new Set((ctx.state.settings?.distance_stationary_devices || []).map(s => String(s).toUpperCase()));
        const STILL_WINDOW = 5;    // frames to assess stillness
        const STILL_MEDIAN = 0.8;  // m — median step below this = stationary
        const objDist = {};
        let prevTs = 0;
        for (const frame of frames) {
          const ts = frame.ts || 0;
          const dt = prevTs ? (ts - prevTs) : 10;
          prevTs = ts;
          for (const o of (frame.o || [])) {
            if (!o.k) continue;
            const _isRef = _stationarySet.has(String(o.k).toUpperCase());
            if (!objDist[o.k]) objDist[o.k] = {dist_m:0, transitions:0, lastPos:null, lastRoom:null, lastTs:0, label:o.n||o.k, steps:0, jitter_steps:0, max_step:0, isRef: _isRef, _recentSteps: []};
            let pos = null;
            // Recorded positions are metres (x_m/y_m). It read x/y/m, which
            // no frame carries, so every step fell back to room centres.
            if (o.x_m != null && o.y_m != null) pos = [o.x_m, o.y_m];
            else if (o.x!=null && o.y!=null && o.m) pos = _toMetres(o.x, o.y, o.m);
            if (!pos && o.r) pos = _centroid(o.r);
            const od = objDist[o.k];
            if (pos && od.lastPos) {
              const dx=pos[0]-od.lastPos[0], dy=pos[1]-od.lastPos[1];
              const step=Math.sqrt(dx*dx+dy*dy);
              od.steps++;

              const sameRoom = o.r && o.r === od.lastRoom;

              // Push to rolling window
              od._recentSteps.push(step);
              if (od._recentSteps.length > STILL_WINDOW) od._recentSteps.shift();

              // Stillness detection: if median of recent steps is below threshold
              // AND room hasn't changed, device is stationary → skip step
              const _sorted = [...od._recentSteps].sort((a,b) => a-b);
              const _median = _sorted[Math.floor(_sorted.length / 2)] || 0;
              const isStill = sameRoom && _sorted.length >= 3 && _median < STILL_MEDIAN;

              if (isStill) {
                od.jitter_steps++;
              } else {
                // Time-gap scaling: require larger step for larger gaps
                const minStep = dt > 60 ? Math.min(2.0, 0.5 + (dt - 60) * 0.01) : 0.5;
                // Same-room cap: max credible step in one room
                const maxStep = sameRoom ? 2.0 : 30.0;
                if (step >= minStep && step <= maxStep) {
                  od.dist_m += step;
                  od.max_step = Math.max(od.max_step, step);
                } else {
                  od.jitter_steps++;
                }
              }
            }
            if (o.r && od.lastRoom && o.r !== od.lastRoom) od.transitions++;
            od.lastPos = pos;
            od.lastRoom = o.r || od.lastRoom;
            od.lastTs = ts;
            if (o.n) od.label = o.n;
          }
        }

        const sorted = Object.entries(objDist).sort((a,b) => b[1].dist_m - a[1].dist_m);
        if (!sorted.length) {
          distResults.appendChild(el("div",{style:"color:#64748b;font-size:12px;padding:8px"}, t("No tracked objects found.")));
          return;
        }

        // Object filter dropdown
        const filterRow = el("div",{style:"display:flex;align-items:center;gap:8px;margin-bottom:8px"});
        const filterSel = document.createElement("select");
        filterSel.style.cssText = "padding:3px 6px;border:1px solid #2d4a38;border-radius:4px;background:#1b3526;color:#e2e8f0;font-size:11px";
        const allOpt = document.createElement("option");
        allOpt.value = ""; allOpt.textContent = t("All objects ({n})", { n: sorted.length });
        filterSel.appendChild(allOpt);
        for (const [key, od] of sorted) {
          const opt = document.createElement("option");
          opt.value = key; opt.textContent = od.label || key;
          if (ctx.state._distFilter === key) opt.selected = true;
          filterSel.appendChild(opt);
        }
        filterSel.addEventListener("change", () => { ctx.state._distFilter = filterSel.value; _renderTable(); });
        filterRow.appendChild(el("span",{style:"font-size:10px;color:#64748b;flex:none;white-space:nowrap"},t("Filter:")));
        filterRow.appendChild(filterSel);
        distResults.appendChild(filterRow);

        // Table container
        const tblDiv = el("div",{});
        distResults.appendChild(tblDiv);

        function _renderTable() {
          tblDiv.innerHTML = "";
          const filter = ctx.state._distFilter;
          const shown = filter ? sorted.filter(([k]) => k === filter) : sorted;
          const tbl = el("div",{style:"display:grid;grid-template-columns:1fr auto auto auto auto;gap:3px 10px;font-size:11px;align-items:center"});
          for (const h of [t("Object"),t("Distance"),t("Room Changes"),t("Reliability"),""]) {
            tbl.appendChild(el("div",{style:"font-weight:600;color:#64748b;font-size:10px;text-transform:uppercase"},h));
          }
          const hrs = Math.max(0.01, mins / 60);
          for (const [key, od] of shown.slice(0, 50)) {
            const dist = od.dist_m;
            const distStr = dist >= 1000 ? `${(dist/1000).toFixed(2)} km` : `${dist.toFixed(1)} m`;
            const distColor = dist > 500 ? "#52b788" : dist > 100 ? "#5eead4" : dist > 10 ? "#94a3b8" : "#64748b";
            // Reliability: what % of steps passed the jitter filter
            const totalSteps = od.steps || 1;
            const goodSteps = totalSteps - (od.jitter_steps || 0);
            const reliability = Math.round((goodSteps / totalSteps) * 100);
            const relColor = reliability > 80 ? "#52b788" : reliability > 50 ? "#f59e0b" : "#f87171";
            const nameDiv = el("div",{style:"overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#e2e8f0"});
            nameDiv.textContent = od.label || key;
            if (od.isRef) {
              const refBadge = el("span",{style:"font-size:8px;padding:0 4px;margin-left:4px;border-radius:3px;background:#f59e0b22;color:#f59e0b;border:1px solid #f59e0b44;vertical-align:middle"}, "REF");
              nameDiv.appendChild(refBadge);
              // For reference devices, distance = phantom jitter (quality metric)
              if (dist > 5) {
                const warnBadge = el("span",{style:"font-size:8px;padding:0 4px;margin-left:3px;border-radius:3px;background:#f8717122;color:#f87171;border:1px solid #f8717144;vertical-align:middle"}, t("{dist} jitter", { dist: distStr }));
                warnBadge.title = t("This stationary device shows phantom distance — indicates BLE positioning noise in your setup");
                nameDiv.appendChild(warnBadge);
              }
            }
            tbl.appendChild(nameDiv);
            tbl.appendChild(el("div",{style:`color:${distColor};font-weight:600;text-align:right;font-family:monospace`}, distStr));
            tbl.appendChild(el("div",{style:"text-align:right;color:#94a3b8"}, String(od.transitions)));
            tbl.appendChild(el("div",{style:`text-align:right;color:${relColor};font-weight:600`}, `${reliability}%`));
            // Action buttons
            const actDiv = el("div",{style:"display:flex;gap:3px;justify-content:flex-end"});
            // Investigate button
            const invBtn = el("button",{class:"btn tiny",style:"font-size:10px;padding:1px 4px"}, "\ud83d\udd0d");
            invBtn.title = t("Investigate: {steps} steps, {jitter} filtered as jitter, max step {max}m", { steps: totalSteps, jitter: od.jitter_steps||0, max: od.max_step?.toFixed(1)||0 });
            invBtn.addEventListener("click", () => {
              const msg = [
                `\ud83d\udd0d ${od.label || key}`,
                t("Total steps: {n}", { n: totalSteps }),
                t("Good steps: {n} ({pct}%)", { n: goodSteps, pct: reliability }),
                t("Jitter filtered: {n}", { n: od.jitter_steps||0 }),
                t("Max single step: {m} m", { m: od.max_step?.toFixed(1)||0 }),
                t("Room changes: {n}", { n: od.transitions }),
                t("Distance: {dist}", { dist: distStr }),
                reliability < 50 ? t("\u26a0 Low reliability — mostly jitter. Consider marking as stationary.") : "",
              ].filter(Boolean).join("\n");
              alert(msg);
            });
            actDiv.appendChild(invBtn);
            // Mark as stationary reference — still tracked, but flagged for accuracy monitoring
            const isStationary = _stationarySet.has(String(key).toUpperCase());
            const statBtn = el("button",{class:"btn tiny",style:`font-size:10px;padding:1px 4px;${isStationary ? "color:#52b788;border-color:#52b788" : "color:#f59e0b;border-color:#92400e"}`}, isStationary ? t("\u2713 Ref") : t("\ud83d\udccc Ref"));
            statBtn.title = isStationary ? t("This device is a stationary reference — click to remove") : t("Mark as stationary reference (known-fixed device for accuracy monitoring)");
            statBtn.addEventListener("click", async () => {
              try {
                const existing = (ctx.state.settings?.distance_stationary_devices || []).map(s => String(s));
                let updated;
                if (isStationary) {
                  updated = existing.filter(s => s.toUpperCase() !== String(key).toUpperCase());
                  ctx.toast(t("{name} removed as reference", { name: od.label || key }));
                } else {
                  if (!confirm(t("Mark \"{name}\" as a stationary reference?\n\nStationary references are devices you KNOW don't move (TVs, fixed beacons). Their phantom distance reveals BLE positioning jitter — high distance on a stationary device means your scanner setup needs attention.\n\nThe device stays visible with a reference badge.", { name: od.label || key }))) return;
                  updated = [...new Set([...existing, key])];
                  ctx.toast(t("{name} marked as stationary reference", { name: od.label || key }));
                }
                await ctx.actions.settingsSet({ distance_stationary_devices: updated });
                _loadDist();
              } catch(e) { ctx.toast(t("Failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
            });
            actDiv.appendChild(statBtn);
            tbl.appendChild(actDiv);
          }
          tblDiv.appendChild(tbl);
          // Summary
          const totalDist = shown.reduce((s,[,od]) => s + od.dist_m, 0);
          const totalStr = totalDist >= 1000 ? `${(totalDist/1000).toFixed(2)} km` : `${totalDist.toFixed(0)} m`;
          const avgReliability = shown.length ? Math.round(shown.reduce((s,[,od]) => s + ((od.steps - (od.jitter_steps||0)) / Math.max(1,od.steps)) * 100, 0) / shown.length) : 0;
          tblDiv.appendChild(el("div",{style:"margin-top:8px;font-size:10px;color:#64748b"},
            t("{objects} \u00b7 {total} total \u00b7 {pct}% avg reliability \u00b7 {frames} frames", { objects: tn(shown.length, "{n} object", "{n} objects"), total: totalStr, pct: avgReliability, frames: frames.length })));
          // Show stationary reference summary
          const refDevices = shown.filter(([,od]) => od.isRef);
          if (refDevices.length) {
            const refJitter = refDevices.reduce((s,[,od]) => s + od.dist_m, 0);
            const refStr = refJitter >= 1000 ? `${(refJitter/1000).toFixed(2)} km` : `${refJitter.toFixed(1)} m`;
            const jitterQuality = refJitter < 10 ? t("Excellent") : refJitter < 50 ? t("Good") : refJitter < 200 ? t("Fair") : t("Poor");
            const jitterColor = refJitter < 10 ? "#52b788" : refJitter < 50 ? "#5eead4" : refJitter < 200 ? "#f59e0b" : "#f87171";
            tblDiv.appendChild(el("div",{style:`margin-top:6px;padding:6px 8px;background:${jitterColor}11;border:1px solid ${jitterColor}33;border-radius:6px;font-size:10px`}, [
              el("span",{style:`color:${jitterColor};font-weight:700`}, t("BLE Accuracy: {quality}", { quality: jitterQuality })),
              el("span",{style:"color:#94a3b8;margin-left:6px"}, tn(refDevices.length, "{n} stationary ref show {dist} phantom distance (lower = better scanner positioning)", "{n} stationary refs show {dist} phantom distance (lower = better scanner positioning)", { dist: refStr })),
            ]));
          }
        }
        _renderTable();
      } catch(err) {
        distResults.innerHTML = "";
        distResults.appendChild(el("div",{style:"color:#f87171;font-size:12px"}, t("Failed to load: {why}", { why: err.message || err })));
      }
    }

    // Auto-load after a short delay (ensures DOM is mounted)
    setTimeout(() => _loadDist(_onScreen), 200);

    outer.appendChild(distCard);
    _distCardRef = distCard;
  }

  _applyModeVisibility(tb.mode);
  _paintHouseBtn();
  houseBtn.style.display = tb.mode === "playback" ? "" : "none";
  devicesBtn.style.display = _houseActive() ? "" : "none";
  return outer;
}
