// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html

// Calibration → Radio verifier (calibration.js loads this file on first use). Every receiver of a floor where PadSpan
// has it, on the floor drawn whole from its traced rooms in metres (model room_geometry_m and those traced only on its
// plans, _floorGeo; robovac_link.js houseSvg: the one floor drawing), never a plan's picture: a picture is for setting
// up and lining up only, and covers only part of a floor (the owner, 2026-12-22). Floors are picked by floor id, every
// floor with traced rooms or a placed receiver.
// Tap one, hold the phone picked in Beacon and floor right beside it and press Start: for VERIFY_S
// seconds each receiver's readings of the phone heard since Start are kept (the capture helpers Pin & Listen uses).
// One evaluation (evaluate) says what they show, and radioChecks reads a saved check back through the same one:
//   verified     the receiver tapped heard the phone loudest (double verified: PadSpan also placed the phone within
//                DEAD_ON_M of it); saved as a calibration point at its place, at its height where the owner set
//                one, else the usual carry height (ownHeight)
//   too_close    another receiver within TIE_DB of it: too close to call
//   louder       another receiver louder
//   wrong_radio  another receiver far louder, at the level of a phone held beside it: the radio at this dot is that
//                one. Which case it is comes from what PadSpan has (wrongCase): the two dots swapped, the other's dot
//                elsewhere, or the other not on this floor's plan; each with its fix offered
//   few          this one heard the phone only once or twice (fewer than MIN_SAMPLES): too few readings, check again.
//                Never a reason to disable it.
//   deaf         other receivers heard the phone, this one not once (it can be disabled)
//   unheard      no receiver heard the phone at all: Bluetooth off, another phone picked, live data gone. Never a
//                reason to disable anything.
// The saved point's reading of the receiver held at is contact, not distance: the consumers listed at
// calibration_store's contact import skip it (receiver_contact.contact), and its check record (receiver_check) keeps
// it for this view.
// Every change here is the owner's press, with an Undo: a receiver disabled (Overview's "Disabled"), its dot nudged or
// moved (fabric_scanners_place, after a backup of the fabric), two dots swapped, a check removed, the checks at a moved
// receiver's old spot moved with it or removed. A check removed or moved goes through the server's one way to change
// points (calibration_remove_checks, calibration_move_points: a backup of calibration first), and its Undo is kept
// there (calibration_change_undo): each check back as it was stored, offered again after the tab was closed.
const _q = new URL(import.meta.url).search;
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${_q}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
// The floor drawing (rooms, their names), in metres: the robovac's card draws a floor with it too.
const { roomShapes, viewBox, houseSvg, tapMetres, fitToWindow, q } = await import(`./robovac_link.js${_q}`);
const { maskedSources } = await import(`./status_dot.js${_q}`);
const { insideRoom, clearance } = await import(`./room_spot.js${_q}`);
// prefers-reduced-motion: the panel's one check (it imports nothing itself).
const { prefersStill } = await import(`./iso_motion.js${_q}`);

export const VERIFY_S = 15;      // long enough for the phone's own placement to settle while it is held still
export const SILENT_S = 600;     // Health's "not heard from in over 10 minutes"
export const NEAR_M = 0.5;       // a point this near a receiver's place, on its floor, is a check of that receiver
export const DEAD_ON_M = 1.0;    // the phone placed this near the receiver, on its floor: double verified
export const NUDGE_M = 0.1;      // one press of a nudge arrow; a bigger move is Mapping's receiver placement
export const MIN_SAMPLES = 3;    // calibration_store.MIN_SCANNER_SAMPLES: a receiver with fewer readings is not kept
export const TIE_DB = 3;         // two receivers this close: too close to call
export const WRONG_DB = 10;      // another receiver this far above the one tapped, at the level of a phone held beside it
export const NEAR_FIELD_DB = -50; // that level, at most, before the phone has checks of its own (nearLevel)
export const EDGE_M = 0.3;       // a dot this near a room's side (a receiver on a wall) is filed under its own room
export const DEFAULT_Z_M = 2.4;  // the height a receiver's placement writes when the owner gives none (Mapping's field)
const POLL_MS = 1000;
const TAP_U = 6;                 // a tap this near a dot picks it, in hundredths of the drawing (houseSvg's u)
const MOVE_PX = 10;              // a finger moved this far between touchstart and touchend scrolled

const _has = (o, k) => !!o && Object.prototype.hasOwnProperty.call(o, k);
const _num = (x) => typeof x === "number" && isFinite(x);
// The store's median (calibration_store._median): its mean_rssi.
const _median = (s) => { const a = [...s].sort((x, y) => x - y), m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };

/** (x, y) moved NUDGE_M the way an arrow points on the floor as drawn (dir: "left" | "right" | "up" | "down"). The
 *  drawing is in the fabric's own metres, x right and y down, so an arrow moves along an axis. Null for no arrow. */
export function nudged(x, y, dir) {
  const d = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] }[dir];
  return d ? [x + d[0] * NUDGE_M, y + d[1] * NUDGE_M] : null;
}

/** The floors to check, by floor id (never by plan: a plan covers only part of a floor): each floor with traced rooms
 *  (room_geometry_m; one without a floor is the main one, as roomShapes takes it) or a placed receiver, in the model's
 *  floor order, the rest after. [{id, name}] */
export function verifierFloors(model) {
  const m = model || {}, ids = new Set();
  for (const g of Object.values(m.room_geometry_m || {})) if (g && typeof g === "object") ids.add(String(g.floor_id || "main"));
  for (const p of Object.values(m.scanner_positions_m || {})) if (p && p.floor_id && _num(p.x_m) && _num(p.y_m)) ids.add(String(p.floor_id));
  const named = (m.floors || []).filter(f => f && ids.has(String(f.id))).map(f => ({ id: String(f.id), name: f.name || String(f.id) }));
  const rest = [...ids].filter(id => !named.some(f => f.id === id)).sort()
    .map(id => ({ id, name: id === "__outside__" ? t("Outside") : id }));
  return [...named, ...rest];
}

/** The radios PadSpan has placed on floorId: [{source, x_m, y_m, z_m, name, room, heard_s, disabled}], by name.
 *  radios: the live snapshot's (name, room, last heard); a disabled radio may be missing from it. */
export function floorRadios(positions, radios, disabled, floorId) {
  const live = new Map((radios || []).map(r => [r.source, r]));
  return Object.entries(positions || {})
    .filter(([, p]) => p && p.floor_id === floorId && _num(p.x_m) && _num(p.y_m))
    .map(([source, p]) => {
      const r = live.get(source) || {};
      return {
        source, x_m: p.x_m, y_m: p.y_m, z_m: _num(p.z_m) ? p.z_m : null,
        name: r.display_name || r.name || source, room: r.area_name || "",
        heard_s: _num(r.last_heard_s) ? r.last_heard_s : null, disabled: _has(disabled, source),
      };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

// How far inside a room's outline (x, y) is: its distance to the nearest side, negative outside; null: no outline.
function _edge(g, x, y) {
  if (g.type === "circle") return _num(g.r_m) ? g.r_m - Math.hypot(x - g.cx_m, y - g.cy_m) : null;
  const P = Array.isArray(g.points_m) ? g.points_m : [];
  if (P.length < 3) return null;
  const c = clearance(x, y, P);
  return insideRoom(x, y, P) ? c : -c;
}
const _edges = (geometry, floorId, x, y) => Object.entries(geometry || {})
  .filter(([, g]) => g && g.floor_id === floorId).map(([room, g]) => [room, _edge(g, x, y)]).filter(([, e]) => e != null);

/** The room a check at (x, y) on floorId is filed under (the model's room_geometry_m), or null: ask the owner. Well
 *  inside an outline, that room. Near its side (a receiver on a wall: within EDGE_M) or outside every outline, the
 *  receiver's own room (own) where that has an outline on this floor; else null. Its Home Assistant area alone can
 *  name a room of another floor. */
export function roomAt(geometry, floorId, x, y, own) {
  const rooms = _edges(geometry, floorId, x, y);
  const inside = rooms.filter(([, e]) => e >= 0).sort((a, b) => b[1] - a[1])[0];
  if (inside && inside[1] > EDGE_M) return inside[0];
  if (own && rooms.some(([room]) => room === own)) return own;
  return null;
}

/** The rooms of floorId nearest (x, y), the one it is in first: what the owner picks from when roomAt asks. */
export function roomsNear(geometry, floorId, x, y, k = 4) {
  return _edges(geometry, floorId, x, y).sort((a, b) => b[1] - a[1]).slice(0, k).map(([room]) => room);
}

/** The floor's traced rooms in metres, as roomShapes and roomAt take them: the map of the house's, and those traced only
 *  on the floor's plans (h.floorRooms: calibration.js's, plan_viewer.js floorRooms), so a room not yet put on the map
 *  of the house is drawn and a check in it filed under it. Their traces only, never a plan's picture. */
const _floorGeo = (ctx, h, floorId) => (h.floorRooms ? h.floorRooms(ctx, floorId) : ctx.state.model?.room_geometry_m);

/** Not heard from for SILENT_S, or not at all. */
export function silent(r) {
  return r.heard_s == null || r.heard_s > SILENT_S;
}

/** A receiver's height as the owner set it, or null: none, or the DEFAULT_Z_M every placement writes when none is
 *  given. A check is saved at this height; with none, without one of its own (the usual carry height, as every
 *  distance law takes a point without one). */
export function ownHeight(z) {
  return _num(z) && Math.abs(z - DEFAULT_Z_M) > 1e-6 ? z : null;
}

/** How far the phone's placement was from where the check was taken: metres, Infinity on another floor, null with
 *  none. */
export function placedOff(point, placed) {
  if (!placed || !_num(placed.x_m) || !_num(placed.y_m)) return null;
  if (placed.floor_id !== point.floor_id) return Infinity;
  return Math.hypot(placed.x_m - point.x_m, placed.y_m - point.y_m);
}

/** Live readings as the store keeps them (calibration_store._clean_point): {source: {db: their median, n: how many}},
 *  masked receivers (excluded, lost or disabled: status_dot.maskedSources) left out. readings: {source: {samples}}. */
export function means(readings, masked) {
  const out = {};
  for (const [s, r] of Object.entries(readings || {})) {
    const xs = (r && Array.isArray(r.samples) ? r.samples : []).filter(_num);
    if (xs.length && !(masked && masked.has(s))) out[s] = { db: _median(xs), n: xs.length };
  }
  return out;
}

/** A saved point's readings the same way; the receiver it was held at from its check record (receiver_check), which
 *  keeps that reading even where the store's gate left it out of the point. */
export function pointMeans(p, masked) {
  const out = {};
  for (const r of (p && p.scanner_readings) || []) {
    if (!r || !_num(r.mean_rssi) || (masked && masked.has(r.source))) continue;
    out[r.source] = { db: r.mean_rssi, n: _num(r.sample_count) ? r.sample_count : MIN_SAMPLES };
  }
  const rc = p && p.receiver_check;
  if (rc && rc.source) {
    if (_num(rc.db) && !(masked && masked.has(rc.source))) out[rc.source] = { db: rc.db, n: rc.n || 0 };
    else delete out[rc.source];
  }
  return out;
}

/** THE evaluation of a check of `source`, a live one and a saved point's alike (the kinds: this file's head). m: means() or pointMeans(); opts:
 *  {near: the level another receiver must reach to be right here (nearLevel), beside: receivers whose dots are next to
 *  this one's, never a wrong radio}. A receiver counts with MIN_SAMPLES readings or more, as the store keeps them.
 *  {kind, db, n, other, other_db, margin}: other is the loudest other receiver, margin db - other_db. */
export function evaluate(source, m, opts = {}) {
  const ok = Object.entries(m || {}).filter(([, x]) => x && _num(x.db) && x.n >= MIN_SAMPLES).sort((a, b) => b[1].db - a[1].db);
  const n = (m && m[source] && m[source].n) || 0;
  if (!ok.length) return { kind: "unheard", n };
  const mine = ok.find(([s]) => s === source), other = ok.find(([s]) => s !== source) || null;
  const out = { db: mine ? mine[1].db : null, n, other: other ? other[0] : null, other_db: other ? other[1].db : null,
                margin: mine && other ? mine[1].db - other[1].db : null };
  if (out.margin != null && Math.abs(out.margin) < TIE_DB) return { ...out, kind: "too_close" };
  if (mine && ok[0][0] === source) return { ...out, kind: "verified" };
  // Another is loudest. Far louder, at the level of a phone held beside a receiver, and no dot of its own beside this
  // one: the radio at this dot is that receiver.
  const top = ok[0], next = ok[1];
  const far = mine ? -out.margin >= WRONG_DB : !next || top[1].db - next[1].db >= WRONG_DB;
  if (far && top[1].db >= (_num(opts.near) ? opts.near : NEAR_FIELD_DB) && !(opts.beside && opts.beside.has(top[0]))) {
    return { ...out, kind: "wrong_radio" };
  }
  // Heard only once or twice: too few readings to say it is deaf. Deaf: not once, while others heard the phone.
  return { ...out, kind: mine ? "louder" : n > 0 ? "few" : "deaf" };
}

/** The level another receiver must reach to be "right here" (evaluate): what this phone's own checks heard of their
 *  receivers held beside it, less WRONG_DB, and NEAR_FIELD_DB at most. */
export function nearLevel(points, deviceId) {
  const dbs = (points || []).map(p => p && p.device_id === deviceId && p.receiver_check)
    .filter(rc => rc && _num(rc.db) && (rc.n || 0) >= MIN_SAMPLES).map(rc => rc.db);
  return dbs.length ? Math.min(NEAR_FIELD_DB, _median(dbs) - WRONG_DB) : NEAR_FIELD_DB;
}

/** Which wrong radio it is, when the phone held at a's dot was heard loudest by b (evaluate's "wrong_radio"), from what
 *  PadSpan already has. "unplaced": b has no dot on this floor's plan. "swapped": at b's own dot, a is the one heard
 *  there (this session's check of b's dot said a, or a point there has a loudest or at the level of a phone held
 *  beside it). Else "misplaced": b sits here and its dot is elsewhere. session: {source: this session's result}. */
export function wrongCase(a, b, positions, floorId, points, session, masked, near) {
  const pb = (positions || {})[b];
  if (!pb || pb.floor_id !== floorId || !_num(pb.x_m) || !_num(pb.y_m)) return "unplaced";
  const s = session && session[b];
  if (s && s.kind === "wrong_radio" && s.other === a) return "swapped";
  const lev = _num(near) ? near : NEAR_FIELD_DB;
  for (const p of points || []) {
    if (!p || p.floor_id !== floorId || !_num(p.x_m) || !_num(p.y_m) || Math.hypot(p.x_m - pb.x_m, p.y_m - pb.y_m) > NEAR_M) continue;
    const m = pointMeans(p, masked);
    const top = Object.entries(m).filter(([, x]) => x.n >= MIN_SAMPLES).sort((x, y) => y[1].db - x[1].db)[0];
    if ((top && top[0] === a) || (m[a] && m[a].n >= MIN_SAMPLES && m[a].db >= lev)) return "swapped";
  }
  return "misplaced";
}

/** Each receiver's newest check: {source: {at, id, double, placed, off_m}}. A point checks a receiver when evaluate
 *  says "verified" of it (the receiver the verifier held it at, else the point's loudest) and it lies within NEAR_M of
 *  that receiver on its floor: a receiver moved on the plan since is unverified again (its check was of the old place).
 *  Double: the verifier's own check, with the phone's beacon placed within DEAD_ON_M of the receiver on its floor. */
export function radioChecks(points, positions, masked) {
  const out = {};
  for (const p of points || []) {
    if (!p || !_num(p.x_m) || !_num(p.y_m)) continue;
    const m = pointMeans(p, masked);
    const rc = p.receiver_check && p.receiver_check.source ? p.receiver_check : null;
    const src = rc ? rc.source : (Object.entries(m).filter(([, x]) => x.n >= MIN_SAMPLES).sort((a, b) => b[1].db - a[1].db)[0] || [])[0];
    const at = src && (positions || {})[src];
    if (!at || at.floor_id !== p.floor_id || Math.hypot(at.x_m - p.x_m, at.y_m - p.y_m) > NEAR_M) continue;
    if (evaluate(src, m).kind !== "verified") continue;
    const was = out[src], when = String(p.collected_at || "");
    if (was && was.at > when) continue;
    const off = rc ? placedOff(p, rc.placed) : null;
    out[src] = { at: when, id: p.id, placed: rc ? rc.placed : null, off_m: off, double: off != null && off <= DEAD_ON_M };
  }
  return out;
}

/** Where the phone's own beacon is placed now, from the snapshot's object _findBeaconAds matched: {found, placed:
 *  {x_m, y_m, floor_id, room, by} or null}. found false: no such object (another phone picked, or not seen at all);
 *  an object not heard now (_stale) or not placed is found and not placed. */
export function placedNow(obj) {
  if (!obj) return { found: false, placed: null };
  if (obj._stale || !_num(obj.x_m) || !_num(obj.y_m) || !obj.floor_id) return { found: true, placed: null };
  return { found: true, placed: { x_m: obj.x_m, y_m: obj.y_m, floor_id: obj.floor_id, room: obj.room || "", by: obj.placed_by || "" } };
}

/** A receiver's place as the place command takes it. */
function _entry(p) {
  return { x_m: p.x_m, y_m: p.y_m, floor_id: p.floor_id, ...(_num(p.z_m) ? { z_m: p.z_m } : {}) };
}

/** The newest change the verifier made to its checks (calibration_get's changes), when it is not undone yet. */
export function lastChange(changes) {
  const mine = (changes || []).filter(c => c && c.by === "radio_verifier");
  const c = mine[mine.length - 1];
  return c && !c.done && ((c.removed || []).length || (c.moved || []).length) ? c : null;
}

/** The verifier's checks still at a moved receiver's old spot: {items, points, canMove} or null. items: [{source,
 *  from, to}] (to null: off the plan). They can move with it only on its own floor. */
export function oldChecks(points, items) {
  const pts = (points || []).filter(p => p && _num(p.x_m) && _num(p.y_m) && p.receiver_check && items.some(i =>
    i.from && i.source === p.receiver_check.source && p.floor_id === i.from.floor_id
    && Math.hypot(p.x_m - i.from.x_m, p.y_m - i.from.y_m) <= NEAR_M));
  if (!pts.length) return null;
  const canMove = pts.every(p => { const i = items.find(x => x.source === p.receiver_check.source); return i.to && i.to.floor_id === i.from.floor_id; });
  return { items, points: pts, canMove, did: null };
}

const RED = "#dc2626", AMBER = "#f59e0b", GREEN = "#52b788", CYAN = "#22d3ee";
// Disabled radios flash red, unless the device asks for less motion.
const _flash = () => (prefersStill() ? "" : `<animate attributeName="opacity" values="1;0.15;1" dur="1s" repeatCount="indefinite"/>`);

/** The status word and colour of a radio on the plan and in the list. */
function _status(r, done) {
  if (r.disabled) return [t("Disabled"), RED];
  if (done[r.source]?.double) return [t("Double verified"), CYAN];
  if (done[r.source]) return [t("Verified"), GREEN];
  if (silent(r)) return [r.heard_s == null ? t("Never heard from") : t("Not heard from for {min} min", { min: Math.round(r.heard_s / 60) }), AMBER];
  return [t("Unverified"), "#e2e8f0"];
}

const _db = (v) => String(Math.round(v));
const _cm = (m) => Math.round(m * 100);
// The opt-in report's counts (telemetry.RADIO_VERIFY_EVENTS): a word, never a receiver; none from the demo house.
const _count = (ctx, h, k) => { if (ctx.actions.telemetryEvent && h.phase(ctx.state) !== "sample") ctx.actions.telemetryEvent("radio_verify:" + k); };

export function renderVerifier(ctx, el, cs, calData, h) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const v = cs._rv || (cs._rv = { pick: null, phase: "idle", result: null, floorId: null, run: 0, heard: {} });

  if (!cs.deviceId) {
    wrap.appendChild(el("div", { class: "card", style: `border-color:${AMBER}` }, [
      el("div", { style: `font-size:13px;color:${AMBER};font-weight:700` }, t("Setup required")),
      el("div", { class: "muted", style: "font-size:12px;margin-top:4px" },
        t("Pick the phone or tag you will carry, and the floor, in the Beacon and floor tab first.")),
      el("button", { class: "btn", style: "margin-top:10px", onclick: () => { cs.tab = "setup"; ctx.actions.renderRooms(); } },
        t("Go to Beacon and floor")),
    ]));
    return wrap;
  }
  // The floor, by floor id: the one picked in Beacon and floor where it has something to check, else the first.
  const floors = verifierFloors(ctx.state.model);
  if (!floors.length) {
    wrap.appendChild(el("div", { class: "card", style: `border-color:${AMBER}` }, t("No floor has rooms drawn or receivers placed yet: draw them in Mapping.")));
    return wrap;
  }
  if (!floors.some(f => f.id === v.floorId)) {
    const own = cs._floorId || ((ctx.state.maps?.list || []).find(m => m.id === cs.mapId) || {}).floor_id;
    v.floorId = floors.some(f => f.id === own) ? own : floors[0].id;
  }
  const floorId = v.floorId;
  const positions = ctx.state.model?.scanner_positions_m || {};
  const masked = maskedSources(ctx.state.settings);
  // Back from Mapping's receiver placement opened here: a receiver it moved can be undone here, and its checks at
  // the old spot moved or removed.
  if (v.placing) {
    const now = positions[v.placing.source], from = v.placing.from;
    if (now && _num(now.x_m) && (now.floor_id !== from.floor_id || Math.hypot(now.x_m - from.x_m, now.y_m - from.y_m) > 0.01)) {
      const item = { source: v.placing.source, from, to: _entry(now) };
      v.placing = null;
      v.undo = { places: { [item.source]: from }, sources: [item.source] };
      v.moved = oldChecks(calData.points, [item]);
      _count(ctx, h, "moved");
    }
  }
  const list = floorRadios(positions, ctx.state.live?.snapshot?.ble?.radios, ctx.state.settings?.disabled_radios, floorId);
  const done = radioChecks(calData.points, positions, masked);
  const pick = list.find(r => r.source === v.pick) || null;
  const choose = (source) => {
    if (v.phase === "listening" || v.saving || v.busy) return;
    if (v.nudge && v.nudge.source !== source) v.nudge = null;     // an unsaved nudge of another radio is let go
    v.pick = source;
    v.result = null;
    v.scroll = true;
    ctx.actions.renderRooms();
  };

  const card = el("div", { class: "card" });
  wrap.appendChild(card);
  card.appendChild(el("div", { class: "h2" }, [t("Radio verifier") + " ", ctx.helpers.helpBtn ? ctx.helpers.helpBtn("calibration_radios") : ""]));
  card.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;line-height:1.5;margin-bottom:8px" },
    t("Tap a radio on the plan or in the list. Hold the phone as close to it as you can, press Start and keep the phone still there for {s} seconds.", { s: VERIFY_S })));
  // The last change to the checks made here, its Undo kept on the server: offered again once the card showing it is gone.
  const kept = lastChange(calData.changes);
  if (kept && !(v.moved && v.moved.change === kept.id) && !(v.result && v.result.change === kept.id)) {
    const row = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px;font-size:12px;color:#94a3b8" });
    row.appendChild(el("span", {}, kept.removed.length
      ? tn(kept.removed.length, "Your last change here removed {n} check.", "Your last change here removed {n} checks.")
      : tn(kept.moved.length, "Your last change here moved {n} check.", "Your last change here moved {n} checks.")));
    row.appendChild(el("button", { class: "btn inline", onclick: () => _undoKept(ctx, v, h, kept.id) }, t("Undo")));
    card.appendChild(row);
  }
  if (floors.length > 1) {
    const row = el("div", { style: "display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px" });
    for (const f of floors) {
      row.appendChild(el("button", {
        class: "tab" + (f.id === floorId ? " active" : ""),
        onclick: () => { if (v.phase === "listening" || v.saving || v.busy) return; v.floorId = f.id; v.pick = null; v.result = null; v.nudge = null; ctx.actions.renderRooms(); },
      }, f.name));
    }
    card.appendChild(row);
  }

  // The floor drawn whole from its traced rooms, in metres, with a dot for each radio where PadSpan has it (a radio
  // being nudged where the nudge has it, beside a ring where it was). Every dot is inside the drawing: its box holds
  // them all.
  const rooms = roomShapes(_floorGeo(ctx, h, floorId), floorId);
  const dots = list.map(r => {
    const at = v.nudge && v.nudge.source === r.source ? v.nudge : r;
    return { r, x: at.x_m, y: at.y_m, was: at !== r ? [r.x_m, r.y_m] : null };
  });
  const vb = viewBox(rooms, null, null, dots.flatMap(d => (d.was ? [[d.x, d.y], d.was] : [[d.x, d.y]])));
  const esc = ctx.helpers.esc;
  let U = 1;
  const html = houseSvg(rooms, vb, (u) => {
    U = u;
    return dots.map(({ r, x, y, was }) => {
      const [word, colour] = _status(r, done);
      const ghost = was ? `<circle cx="${q(was[0])}" cy="${q(was[1])}" r="${q(1.6 * u)}" fill="none" stroke="#94a3b8" stroke-width="${q(0.35 * u)}" stroke-dasharray="${q(0.6 * u)} ${q(0.6 * u)}"/>` : "";
      const ring = ghost + (r.source === v.pick ? `<circle cx="${q(x)}" cy="${q(y)}" r="${q(2.9 * u)}" fill="none" stroke="#38bdf8" stroke-width="${q(0.7 * u)}"/>` : "");
      return `${ring}<circle data-radio="${esc(r.source)}" cx="${q(x)}" cy="${q(y)}" r="${q(1.6 * u)}" fill="${colour}" stroke="#0b1410" stroke-width="${q(0.45 * u)}"><title>${esc(r.name)} · ${esc(word)}</title>${r.disabled ? _flash() : ""}</circle>`;
    }).join("");
  }, 1.8);
  const plan = el("div", { "data-rv": "floor", style: `position:relative;border-radius:10px;overflow:hidden;border:2px solid #1b3526;background:#0a140e;aspect-ratio:${q(vb[2])} / ${q(vb[3])};cursor:pointer` });
  plan.innerHTML = html;
  // A tall floor fits the window, as Calibration's other floors do.
  fitToWindow(plan, (vb[3] / vb[2]) * 100, 2);
  const svgEl = plan.querySelector("svg");
  if (svgEl) {
    // A tap picks the nearest dot within TAP_U, by metres on the drawing.
    const onTap = (ev) => {
      const touch = (ev.changedTouches && ev.changedTouches[0]) || ev;
      const m = tapMetres(svgEl.getBoundingClientRect(), vb, touch.clientX, touch.clientY);
      if (!m) return;
      let best = null, bd = TAP_U * U;
      for (const d of dots) {
        const dd = Math.hypot(d.x - m[0], d.y - m[1]);
        if (dd <= bd) { best = d; bd = dd; }
      }
      if (best) choose(best.r.source);
    };
    // A finger that scrolled the page past the plan picks nothing where it lifts.
    let t0 = null;
    svgEl.addEventListener("click", onTap);
    svgEl.addEventListener("touchstart", (ev) => { const p = ev.touches && ev.touches[0]; t0 = p ? [p.clientX, p.clientY] : null; }, { passive: true });
    svgEl.addEventListener("touchend", (ev) => {
      const p = ev.changedTouches && ev.changedTouches[0];
      if (!p || !t0 || Math.hypot(p.clientX - t0[0], p.clientY - t0[1]) > MOVE_PX) return;
      ev.preventDefault();
      onTap(ev);
    });
  }
  card.appendChild(plan);
  card.appendChild(el("div", { style: "font-size:11px;color:#78909c;text-align:center;margin-top:6px" },
    list.length ? tn(list.length, "{done} of 1 radio on this floor verified", "{done} of {n} radios on this floor verified",
      { done: list.filter(r => done[r.source]).length }) : t("No radio is placed on this floor.")));

  // On a phone: what to press, right under the plan; scrolled into view when a radio is picked.
  if (pick) {
    const pc = _pickCard(ctx, el, cs, v, pick, floorId, done, h, calData, masked);
    wrap.appendChild(pc);
    if (v.scroll) {
      v.scroll = false;
      setTimeout(() => { if (typeof pc.scrollIntoView === "function") pc.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, 0);
    }
  }

  // The list: every radio of the floor.
  const rows = el("div", { class: "card", style: "display:flex;flex-direction:column;gap:4px" });
  for (const r of list) {
    const [word, colour] = _status(r, done);
    const state = el("span", { style: `color:${colour};white-space:nowrap;display:flex;align-items:center;gap:6px` });
    const dot = el("span", {});
    dot.innerHTML = `<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="4" fill="${colour}">${r.disabled ? _flash() : ""}</circle></svg>`;
    state.appendChild(dot);
    state.appendChild(el("span", {}, word));
    rows.appendChild(el("button", {
      class: "btn inline",
      style: `display:flex;justify-content:space-between;gap:8px;text-align:left;${r.source === v.pick ? "border-color:#38bdf8" : r.disabled ? `border-color:${RED}` : ""}`,
      onclick: () => choose(r.source),
    }, [
      el("span", {}, r.room && r.room !== r.name ? `${r.name} · ${r.room}` : r.name),
      state,
    ]));
  }
  if (list.length) wrap.appendChild(rows);
  return wrap;
}

function _pickCard(ctx, el, cs, v, r, floorId, done, h, calData, masked) {
  const card = el("div", { class: "card" });
  const [word, colour] = _status(r, done);
  card.appendChild(el("div", { style: "display:flex;justify-content:space-between;gap:8px;font-weight:700;font-size:14px" }, [
    el("span", {}, r.room && r.room !== r.name ? `${r.name} · ${r.room}` : r.name),
    el("span", { style: `color:${colour}` }, word),
  ]));
  const line = (text, colour2) => el("div", { style: `font-size:12px;line-height:1.5;margin-top:6px;color:${colour2 || "#94a3b8"}` }, text);
  // Two kinds, each fixed where a button is made: btn inline, and btn.main a full-width main action.
  const btn = (text, onclick) => el("button", { class: "btn inline", style: "flex:1", onclick }, text);
  btn.main = (text, onclick) => el("button", { class: "btn", style: "flex:1", onclick }, text);
  const buttons = el("div", { style: "display:flex;gap:8px;margin-top:10px;flex-wrap:wrap" });

  if (v.phase === "listening") {
    v._countEl = line(t("Keep the phone still: {s} s left", { s: VERIFY_S }), "#e2e8f0");
    v._loudEl = line("");
    card.appendChild(v._countEl);
    card.appendChild(v._loudEl);
    buttons.appendChild(btn(t("Cancel & discard"), () => { v.run++; v.phase = "idle"; v.result = null; ctx.actions.renderRooms(); }));
    card.appendChild(buttons);
    return card;
  }
  if (v.saving || v.busy) {
    card.appendChild(line(t("Saving…"), "#e2e8f0"));
    return card;
  }
  if (r.disabled) {
    card.style.borderColor = RED;
    card.appendChild(line(t("{name} is disabled: nothing is placed with it.", { name: r.name }), RED));
    buttons.appendChild(btn.main(t("Re-enable this radio"), () => _setDisabled(ctx, h, r, false)));
    card.appendChild(buttons);
    return card;
  }
  const res = v.result && v.result.source === r.source ? v.result : null;
  // Its place as the fabric has it (its height too): where another receiver goes that the phone found right here.
  const own = (ctx.state.model?.scanner_positions_m || {})[r.source];
  const here = own && _num(own.x_m) ? _entry(own) : { x_m: r.x_m, y_m: r.y_m, floor_id: floorId, ...(r.z_m != null ? { z_m: r.z_m } : {}) };
  if (res) _resultLines(ctx, el, cs, v, h, r, floorId, res, here, line, btn, card, buttons, masked);
  else if (silent(r)) card.appendChild(line(word, AMBER));
  else {
    if (done[r.source]?.placed) card.appendChild(_placedLine(ctx, line, done[r.source].placed, done[r.source].off_m));
    card.appendChild(line(t("Hold your phone as close to {name} as you can, press Start, and keep it still there for {s} seconds.", { name: r.name, s: VERIFY_S })));
    card.appendChild(line(t("First check that its dot on the plan is where the radio really is: the check is saved at the dot.")));
  }
  // Another receiver's dot moved onto this one's (Move its dot here): said, and this one taken off the plan or moved.
  if (v.shared && v.shared.source === r.source) _sharedBox(ctx, el, v, h, r, floorId, line, btn, card, buttons);
  // The checks still at the old spot of a receiver moved here, and the Undo of the last move.
  if (v.moved && (v.moved.on === r.source || v.moved.items.some(i => i.source === r.source))) card.appendChild(_movedBox(ctx, el, v, h, line, btn));
  if (v.nudge && v.nudge.source === r.source) {
    card.appendChild(_nudgeBox(ctx, el, v, h, r, floorId, line, btn, calData));
    return card;
  }
  buttons.appendChild(btn.main(res ? t("Check again") : t("Start ({s} s)", { s: VERIFY_S }), () => _listen(ctx, cs, v, r, floorId, h, calData)));
  if ((res && res.kind === "deaf") || (!res && silent(r))) buttons.appendChild(btn(t("Disable this radio"), () => _setDisabled(ctx, h, r, true)));
  if (v.undo && v.undo.sources.includes(r.source)) buttons.appendChild(btn(t("Undo move"), () => _undoPlace(ctx, v, h, calData)));
  // Its dot can be nudged where it looks off, or moved further in Mapping: before a check, and after one.
  buttons.appendChild(btn(t("Nudge its position"), () => {
    const p = (ctx.state.model?.scanner_positions_m || {})[r.source];
    v.nudge = { source: r.source, x_m: r.x_m, y_m: r.y_m, from: p ? _entry(p) : here };
    ctx.actions.renderRooms();
  }));
  buttons.appendChild(btn(t("Bigger move? Open receiver placement"), () => _openPlacement(ctx, v, r, floorId)));
  card.appendChild(buttons);
  return card;
}

// What a check showed, and what can be done about it.
function _resultLines(ctx, el, cs, v, h, r, floorId, res, here, line, btn, card, buttons, masked) {
  const other = res.other ? _name(ctx, res.other) : "";
  const vals = { name: r.name, other, db: res.db != null ? _db(res.db) : "", other_db: res.other_db != null ? _db(res.other_db) : "" };
  if (res.kind === "verified") {
    card.appendChild(line(res.other
      ? t("{name} heard your phone loudest: {db} dB, {margin} dB above {other}.", { ...vals, margin: _db(res.margin) })
      : t("{name} heard your phone loudest: {db} dB. No other radio heard it.", vals), GREEN));
    card.appendChild(_placedLine(ctx, line, res.placed, res.off_m, res.found));
    if (res.ask && !res.saved) {
      // On a wall, or outside every outline, and its own room not drawn on this floor: the owner says which room.
      card.appendChild(line(t("Which room is {name} in? The check is filed under it.", vals), AMBER));
      const rooms = el("div", { style: "display:flex;gap:6px;margin-top:6px;flex-wrap:wrap" });
      for (const room of res.ask) rooms.appendChild(btn(room, async () => { await _save(ctx, cs, v, r, floorId, h, room); ctx.actions.renderRooms(); }));
      card.appendChild(rooms);
    } else if (res.saved && !res.removed) {
      card.appendChild(line(t("Saved as a calibration point at this radio.")));
      card.appendChild(line(ownHeight(r.z_m) != null
        ? t("Saved at {name}'s height, {z} m.", { ...vals, z: r.z_m.toFixed(2) })
        : t("Saved at the usual carry height: {name}'s own height was never set (receiver placement sets it).", vals)));
      buttons.appendChild(btn(t("Remove this check"), () => _removeCheck(ctx, v, h, res)));
    } else if (res.removed) {
      card.appendChild(line(t("Check removed.")));
      // An Undo only for a change the server kept: none when the check was gone already (change_id null).
      if (res.change) buttons.appendChild(btn(t("Undo"), () => _restoreCheck(ctx, v, h, res)));
    }
  } else if (res.kind === "too_close") {
    card.appendChild(line(t("Too close to call: {name} {db} dB, {other} {other_db} dB. Hold the phone right against {name} and check again.", vals), AMBER));
  } else if (res.kind === "louder") {
    card.appendChild(line(t("{other} heard your phone louder ({other_db} dB) than {name} ({db} dB).", vals), AMBER));
    card.appendChild(line(t("Is the phone right next to {name}, and is its dot on the plan where the radio really is?", vals)));
  } else if (res.kind === "wrong_radio") {
    card.appendChild(line(t("The radio here sounds like {other}, not {name}.", vals), RED));
    const positions = ctx.state.model?.scanner_positions_m || {};
    const pb = positions[res.other];
    if (res.case === "swapped" && pb) {
      card.appendChild(line(t("{name} is heard loudest at {other}'s dot: the two dots look swapped.", vals)));
      buttons.appendChild(btn.main(t("Swap {name} and {other}", vals), () =>
        _place(ctx, v, h, { [r.source]: _entry(pb), [res.other]: here }, "swapped", r.source)));
    } else if (res.case === "misplaced") {
      card.appendChild(line(t("{other}'s dot is elsewhere on the plan. If {name} is at that dot, the two are swapped: check that dot first.", vals)));
      card.appendChild(line(t("Moving {other}'s dot here leaves {name}'s dot on the same spot: you can then take {name} off the plan or move its dot.", vals)));
      buttons.appendChild(btn.main(t("Move {other}'s dot here", vals), async () => {
        if (await _place(ctx, v, h, { [res.other]: here }, "moved_here", r.source)) {
          v.shared = { source: r.source, other: res.other };
          ctx.actions.renderRooms();
        }
      }));
    } else {
      card.appendChild(line(t("{other} is not on this floor's plan.", vals)));
      buttons.appendChild(btn.main(t("Place {other} here", vals), () => _place(ctx, v, h, { [res.other]: here }, "placed_here", r.source)));
    }
  } else if (res.kind === "few") {
    card.appendChild(line(tn(res.n, "{name} heard your phone only once in {s} seconds: too few readings to tell. Check again.",
      "{name} heard your phone only {n} times in {s} seconds: too few readings to tell. Check again.", { ...vals, s: VERIFY_S }), AMBER));
  } else if (res.kind === "deaf") {
    card.appendChild(line(t("{name} did not hear your phone at all.", vals), AMBER));
  } else {
    card.appendChild(line(t("No receiver heard your phone. Is Bluetooth on, and is it the phone picked in Beacon and floor?"), AMBER));
    if (res.found === false) card.appendChild(_placedLine(ctx, line, null, null, false));
  }
}

// The nudge: arrows that move the dot NUDGE_M at a time the way they point on the plan, Save (_place, after a backup),
// and Mapping's placement for a bigger move.
function _nudgeBox(ctx, el, v, h, r, floorId, line, btn, calData) {
  const box = el("div", { style: "margin-top:10px" });
  const moved = Math.hypot(v.nudge.x_m - r.x_m, v.nudge.y_m - r.y_m);
  box.appendChild(line(t("Moved {m} m from where it was. Each arrow moves it {cm} cm on the plan.", { m: moved.toFixed(1), cm: _cm(NUDGE_M) })));
  const pad = el("div", { style: "display:grid;grid-template-columns:repeat(3,44px);gap:6px;justify-content:center;margin:10px 0" });
  const arrow = (dir, glyph, label) => el("button", {
    class: "btn inline", style: "height:44px;font-size:18px", "aria-label": label,
    onclick: () => {
      const n = nudged(v.nudge.x_m, v.nudge.y_m, dir);
      if (n) { v.nudge.x_m = n[0]; v.nudge.y_m = n[1]; }
      ctx.actions.renderRooms();
    },
  }, glyph);
  const gap = () => el("span", {});
  for (const k of [gap(), arrow("up", "↑", t("Move up")), gap(),
                   arrow("left", "←", t("Move left")), gap(), arrow("right", "→", t("Move right")),
                   gap(), arrow("down", "↓", t("Move down")), gap()]) pad.appendChild(k);
  box.appendChild(pad);
  const row = el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" });
  row.appendChild(btn.main(t("Save position"), () => {
    const nu = v.nudge;
    v.nudge = null;
    _place(ctx, v, h, { [r.source]: { ...nu.from, x_m: nu.x_m, y_m: nu.y_m, floor_id: floorId } }, "nudged", r.source,
      moved > NEAR_M ? t("Position saved. It moved more than {cm} cm, so check it again at its new spot.", { cm: _cm(NEAR_M) }) : null);
  }));
  row.appendChild(btn(t("Cancel"), () => { v.nudge = null; ctx.actions.renderRooms(); }));
  box.appendChild(row);
  box.appendChild(el("button", { class: "btn inline", style: "margin-top:8px;width:100%", onclick: () => _openPlacement(ctx, v, r, floorId) },
    t("Bigger move? Open receiver placement")));
  return box;
}

// A bigger move: Mapping's own placement, opened on this receiver (views/receivers.js openPlacement). What it moves is
// picked up when the owner is back here (renderVerifier: v.placing).
async function _openPlacement(ctx, v, r, floorId) {
  try {
    const RX = await import(`./receivers.js${_q}`);
    const row = RX.receiverRows(ctx.state).find(x => x.source === r.source) || { name: r.name, floorId, placed: null };
    const p = (ctx.state.model?.scanner_positions_m || {})[r.source];
    v.nudge = null;
    v.placing = p ? { source: r.source, from: _entry(p) } : null;
    RX.openPlacement(ctx, row);
  } catch (e) {
    ctx.toast(t("Could not open receiver placement: {why}", { why: ctx.helpers.errorText(e) }), true);
  }
}

// Receivers put at new places in one write after a backup (ws fabric_scanners_place), by the owner's press: a nudge,
// a swap, a dot moved or a receiver placed where the phone found it. Their places before are kept for Undo move, and
// the verifier's checks at their old spots are offered to move with them or go; the toast says which.
async function _place(ctx, v, h, places, kind, pick, saidMoved, remove = []) {
  if (v.busy) return false;
  const spm = ctx.state.model?.scanner_positions_m || {};
  const before = {};
  for (const s of [...Object.keys(places), ...remove]) before[s] = spm[s] && _num(spm[s].x_m) ? _entry(spm[s]) : null;
  v.busy = true;
  ctx.actions.renderRooms();
  let ok = false;
  try {
    await ctx.actions.wsCall("padspan_ha/fabric_scanners_place",
      { places, ...(remove.length ? { remove } : {}), note: "Before the Radio verifier moved receivers" });
    _setLocal(ctx, places, remove);
    if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
    _count(ctx, h, kind);
    // Shown on the card it was pressed on, and on each receiver moved.
    v.undo = { places: before, sources: [...new Set([pick, ...Object.keys(places), ...remove])] };
    v.result = null;
    v.pick = pick;
    const cal = ctx.state.calibration || {};
    v.moved = oldChecks(cal.points, [...Object.keys(places).map(s => ({ source: s, from: before[s], to: places[s] })),
                                     ...remove.map(s => ({ source: s, from: before[s], to: null }))]);
    if (v.moved) v.moved.on = pick;
    ctx.toast(v.moved
      ? tn(v.moved.points.length, "Position saved. {n} check is still at the old spot: move or remove it below.",
        "Position saved. {n} checks are still at the old spot: move or remove them below.")
      : saidMoved || t("Position saved."));
    ok = true;
  } catch (e) {
    ctx.toast(t("Could not save the position: {why}", { why: ctx.helpers.errorText(e) }), true);
  } finally {
    v.busy = false;
    ctx.actions.renderRooms();
  }
  return ok;
}

// Two dots on one spot after "Move B's dot here": said on A's card while they still share it, with A taken off the plan
// (its own Undo move puts it back) or moved in receiver placement, or both kept there, each by the owner's press.
function _sharedBox(ctx, el, v, h, r, floorId, line, btn, card, buttons) {
  const spm = ctx.state.model?.scanner_positions_m || {};
  const a = spm[r.source], b = spm[v.shared.other];
  if (!a || !b || !_num(a.x_m) || !_num(b.x_m) || a.floor_id !== b.floor_id || Math.hypot(a.x_m - b.x_m, a.y_m - b.y_m) > 0.01) {
    v.shared = null;
    return;
  }
  const vals = { name: r.name, other: _name(ctx, v.shared.other) };
  card.appendChild(line(t("{name} and {other} now share this spot on the plan. Where is {name} really?", vals), AMBER));
  const other = v.shared.other;
  buttons.appendChild(btn(t("Take {name} off the plan", vals), async () => {
    if (await _place(ctx, v, h, {}, "taken_off", other, t("{name} is off the plan now. Undo move puts it back.", vals), [r.source])) {
      v.shared = null;
      ctx.actions.renderRooms();
    }
  }));
  buttons.appendChild(btn(t("Move {name}'s dot", vals), () => { v.shared = null; _openPlacement(ctx, v, r, floorId); }));
  buttons.appendChild(btn(t("Keep both here"), () => { v.shared = null; ctx.actions.renderRooms(); }));
}

// Undo move: the receivers back where they were (one that had no place off the plan again), and its checks moved
// with it moved back, or removed ones put back, first.
async function _undoPlace(ctx, v, h, calData) {
  const u = v.undo;
  if (!u || v.busy) return;
  v.busy = true;
  ctx.actions.renderRooms();
  try {
    if (v.moved && v.moved.did) await _undoChecks(ctx, v);
    const places = Object.fromEntries(Object.entries(u.places).filter(([, p]) => p));
    const remove = Object.keys(u.places).filter(s => !u.places[s]);
    await ctx.actions.wsCall("padspan_ha/fabric_scanners_place", { places, remove, note: "Before the Radio verifier put receivers back" });
    _setLocal(ctx, places, remove);
    if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
    _count(ctx, h, "undone");
    v.undo = null;
    v.moved = null;
    v.result = null;
  } catch (e) {
    ctx.toast(t("Could not save the position: {why}", { why: ctx.helpers.errorText(e) }), true);
  } finally {
    v.busy = false;
    ctx.actions.renderRooms();
  }
}

function _setLocal(ctx, places, remove) {
  if (!ctx.state.model) return;
  const spm = (ctx.state.model.scanner_positions_m = { ...(ctx.state.model.scanner_positions_m || {}) });
  for (const [s, p] of Object.entries(places)) spm[s] = { ...(spm[s] || {}), ...p };
  for (const s of remove) delete spm[s];
}

// The checks at a moved receiver's old spot: moved with it (calibration_move_points), removed, or kept there.
function _movedBox(ctx, el, v, h, line, btn) {
  const m = v.moved, box = el("div", { style: "margin-top:8px" });
  const row = el("div", { style: "display:flex;gap:8px;margin-top:6px;flex-wrap:wrap" });
  const go = (fn) => async () => {
    if (v.busy) return;
    v.busy = true;
    ctx.actions.renderRooms();
    try { await fn(); } catch (e) {
      ctx.toast(t("Could not change the checks: {why}", { why: ctx.helpers.errorText(e) }), true);
    }
    v.busy = false;
    ctx.actions.renderRooms();
  };
  if (m.did) {
    box.appendChild(line(m.did === "moved" ? t("Its checks moved with it.") : t("Its checks at the old spot were removed.")));
    // An Undo only for a change the server kept: none when the checks were gone already (change_id null).
    if (m.change) row.appendChild(btn(t("Undo"), go(() => _undoChecks(ctx, v).then(() => _count(ctx, h, "undone")))));
    box.appendChild(row);
    return box;
  }
  box.appendChild(line(tn(m.points.length, "{n} check is at its old spot.", "{n} checks are at its old spot."), AMBER));
  if (m.canMove) row.appendChild(btn(t("Move them with it"), go(async () => {
    const moves = {};
    for (const p of m.points) {
      const i = m.items.find(x => x.source === p.receiver_check.source);
      moves[p.id] = [p.x_m + i.to.x_m - i.from.x_m, p.y_m + i.to.y_m - i.from.y_m];
    }
    const out = await ctx.actions.wsCall("padspan_ha/calibration_move_points", { moves, sources: m.items.map(i => i.source) });
    m.change = out && out.change_id;
    m.did = "moved";
    ctx.state.calibration = await ctx.actions.calibrationGet();
  })));
  row.appendChild(btn(t("Remove them"), go(async () => {
    const out = await ctx.actions.wsCall("padspan_ha/calibration_remove_checks",
      { point_ids: m.points.map(p => p.id), sources: m.items.map(i => i.source) });
    m.change = out && out.change_id;
    m.did = "removed";
    _count(ctx, h, "check_removed");
    ctx.state.calibration = await ctx.actions.calibrationGet();
  })));
  row.appendChild(btn(t("Keep them there"), () => { v.moved = null; ctx.actions.renderRooms(); }));
  box.appendChild(row);
  return box;
}

// The checks' change taken back on the server (calibration_change_undo): moved back, or each put back as it was stored.
async function _undoChecks(ctx, v) {
  const m = v.moved;
  if (m.change) await ctx.actions.wsCall("padspan_ha/calibration_change_undo", { change_id: m.change });
  ctx.state.calibration = await ctx.actions.calibrationGet();
  v.moved = oldChecks(ctx.state.calibration.points, m.items);
  if (v.moved) v.moved.on = m.on;
}

// The last change kept on the server, undone from the line above the plan.
async function _undoKept(ctx, v, h, id) {
  if (v.busy) return;
  v.busy = true;
  try {
    await ctx.actions.wsCall("padspan_ha/calibration_change_undo", { change_id: id });
    _count(ctx, h, "undone");
    ctx.state.calibration = await ctx.actions.calibrationGet();
  } catch (e) {
    ctx.toast(t("Could not change the checks: {why}", { why: ctx.helpers.errorText(e) }), true);
  }
  v.busy = false;
  ctx.actions.renderRooms();
}

async function _removeCheck(ctx, v, h, res) {
  if (v.busy || !res.point) return;
  v.busy = true;
  try {
    const out = await ctx.actions.wsCall("padspan_ha/calibration_remove_checks", { point_ids: [res.point.id], sources: [res.source] });
    res.change = out && out.change_id;
    res.removed = true;
    _count(ctx, h, "check_removed");
    ctx.state.calibration = await ctx.actions.calibrationGet();
  } catch (e) {
    ctx.toast(t("Could not change the checks: {why}", { why: ctx.helpers.errorText(e) }), true);
  }
  v.busy = false;
  ctx.actions.renderRooms();
}

async function _restoreCheck(ctx, v, h, res) {
  if (v.busy || !res.point) return;
  v.busy = true;
  try {
    // Back as it was stored, its id too.
    await ctx.actions.wsCall("padspan_ha/calibration_change_undo", { change_id: res.change });
    res.change = null;
    res.removed = false;
    _count(ctx, h, "undone");
    ctx.state.calibration = await ctx.actions.calibrationGet();
  } catch (e) {
    ctx.toast(t("Could not change the checks: {why}", { why: ctx.helpers.errorText(e) }), true);
  }
  v.busy = false;
  ctx.actions.renderRooms();
}

// Where the phone's own beacon was placed at the end of a check, beside the radio. found false: the phone was not in
// the live data at all.
function _placedLine(ctx, line, placed, off, found) {
  if (off == null) {
    return line(found === false ? t("Your phone was not found in the live data. Is it the phone picked in Beacon and floor?")
      : t("Your phone was not placed while it was held there."), AMBER);
  }
  const floor = (ctx.state.model?.floors || []).find(f => f.id === placed.floor_id)?.name || placed.floor_id || "";
  if (off === Infinity) return line(t("Your phone was placed on {floor}: another floor.", { floor }), AMBER);
  const where = { room: placed.room || floor, m: off.toFixed(1) };
  return off <= DEAD_ON_M
    ? line(t("Double verified: your phone was placed in {room}, {m} m from this radio.", where), CYAN)
    : line(t("Your phone was placed in {room}, {m} m from this radio.", where), AMBER);
}

function _name(ctx, source) {
  const r = (ctx.state.live?.snapshot?.ble?.radios || []).find(x => x.source === source);
  return (r && (r.display_name || r.name)) || source;
}

async function _setDisabled(ctx, h, r, on) {
  try {
    await ctx.actions.radioDisabledSet(r.source, on);
    // As radio_disabled_set wrote it, until the settings are next read.
    const s = ctx.state.settings || (ctx.state.settings = {});
    const d = { ...(s.disabled_radios || {}) };
    if (on) d[r.source] = { marked_at: new Date().toISOString() };
    else delete d[r.source];
    s.disabled_radios = d;
    _count(ctx, h, on ? "disabled" : "reenabled");
  } catch (e) {
    ctx.toast(t("Could not change the radio: {why}", { why: ctx.helpers.errorText(e) }), true);
  }
  ctx.actions.renderRooms();
}

function _listen(ctx, cs, v, r, floorId, h, calData) {
  if (v.saving || v.busy || v.phase === "listening") return;
  if (h.phase(ctx.state) !== "live") {
    ctx.toast(t("Waiting for live data from Home Assistant — try again in a moment."), true);
    return;
  }
  const run = ++v.run, start = Date.now(), end = start + VERIFY_S * 1000;
  const readings = {}, last = {};
  let placed = null, found = false;   // the phone's own placement, its newest during the check; found in the live data
  v.phase = "listening";
  v.result = null;
  v.nudge = null;
  ctx.actions.renderRooms();
  const gone = () => v.run !== run || ctx.state.view !== "calibration" || cs.tab !== "radios";
  const stop = () => { if (v.run === run) { v.phase = "idle"; v.run++; } };
  // Only the snapshot is fetched each second: the card's two lines are written in place, not the whole view redrawn.
  const refresh = ctx.actions.refreshSnapshotQuiet || ctx.actions.refreshSnapshot;
  const loop = async () => {
    if (gone()) return stop();
    // A fresh build, Low-power refresh or not (#118): readings from where the phone is now.
    try { await refresh({ fresh: true }); } catch (_) { /* the next poll tries again */ }
    if (gone()) return stop();
    const now = Date.now(), snap = h.snap(ctx);
    const { perRadio, obj } = h.findAds(snap, cs.deviceId);
    for (const [src, info] of Object.entries(perRadio || {})) {
      // Heard since Start only: an advertisement up to 10 s old (_acceptCalSample's limit) was heard before the phone
      // was held here. Its age counts from when it was heard, the snapshot's own age with it (calibration.js _readingAgeS),
      // and the build's own time too (_buildS, panel.js): the build read the receivers up to that much earlier.
      const age = h.age(info, snap);
      const own = snap && typeof snap._buildS === "number" && isFinite(snap._buildS) ? snap._buildS : 0;
      if (age != null && now - (age + own) * 1000 < start) continue;
      if (h.accept(last, src, info, snap)) (readings[src] || (readings[src] = { samples: [] })).samples.push(info.rssi);
    }
    const pn = placedNow(obj);
    found = found || pn.found;
    placed = pn.placed || placed;
    const left = Math.max(0, Math.ceil((end - now) / 1000));
    if (v._countEl) v._countEl.textContent = t("Keep the phone still: {s} s left", { s: left });
    if (v._loudEl) {
      const best = Object.entries(means(readings)).sort((a, b) => b[1].db - a[1].db)[0];
      v._loudEl.textContent = best ? t("Loudest so far: {name} ({db} dB)", { name: _name(ctx, best[0]), db: _db(best[1].db) }) : "";
    }
    if (now < end) {
      setTimeout(loop, Math.min(POLL_MS, end - now));
      return;
    }
    v.phase = "idle";
    await _finish(ctx, cs, v, r, floorId, h, calData, readings, placed, found);
    if (v.run === run) ctx.actions.renderRooms();
  };
  return loop();
}

// The check's verdict (evaluate: the one a saved check is read back with), counted, and a verified one saved.
async function _finish(ctx, cs, v, r, floorId, h, calData, readings, placed, found) {
  const masked = maskedSources(ctx.state.settings);
  const positions = ctx.state.model?.scanner_positions_m || {};
  const near = nearLevel(calData.points, cs.deviceId);
  const beside = new Set(Object.entries(positions).filter(([s, p]) => s !== r.source && p && p.floor_id === floorId
    && _num(p.x_m) && Math.hypot(p.x_m - r.x_m, p.y_m - r.y_m) <= DEAD_ON_M).map(([s]) => s));
  const res = { ...evaluate(r.source, means(readings, masked), { near, beside }), source: r.source, placed, found, readings,
                off_m: placedOff({ x_m: r.x_m, y_m: r.y_m, floor_id: floorId }, placed) };
  if (res.kind === "wrong_radio") res.case = wrongCase(r.source, res.other, positions, floorId, calData.points, v.heard, masked, near);
  (v.heard || (v.heard = {}))[r.source] = { kind: res.kind, other: res.other };
  v.result = res;
  _count(ctx, h, res.kind === "verified" && res.off_m != null && res.off_m <= DEAD_ON_M ? "double"
    : res.kind === "wrong_radio" ? "wrong_radio_" + res.case : res.kind);
  if (res.kind !== "verified") return;
  const geo = _floorGeo(ctx, h, floorId);
  const room = roomAt(geo, floorId, r.x_m, r.y_m, r.room);
  if (room == null) res.ask = roomsNear(geo, floorId, r.x_m, r.y_m);
  if (room != null || !res.ask.length) await _save(ctx, cs, v, r, floorId, h, room || "");
}

// The check as a calibration point at the radio's own place and height, with its check record. Once: a second press
// while it saves does nothing.
async function _save(ctx, cs, v, r, floorId, h, room) {
  const res = v.result;
  if (v.saving || !res || res.saved || res.source !== r.source) return;
  v.saving = true;
  // The plan whose picture holds it, and where on it (calibration.js _planFrac); none: saved in metres alone.
  const onPlan = h.planFrac ? h.planFrac(ctx, cs.mapId, floorId, r.x_m, r.y_m, room) : null;
  try {
    const out = await ctx.actions.calibrationSavePoint({
      ...(onPlan ? { map_id: onPlan.id, x_frac: onPlan.x, y_frac: onPlan.y } : {}), x_m: r.x_m, y_m: r.y_m,
      floor_id: floorId, room, label: `Radio check · ${r.name}`, device_id: cs.deviceId || "",
      duration_s: VERIFY_S,
      // The receiver's height only where the owner set it; else none, so every distance law takes the carry height.
      ...(ownHeight(r.z_m) != null ? { device_height_m: r.z_m } : {}),
      receiver_check: { source: r.source, placed: res.placed },
      scanner_readings: Object.entries(res.readings || {}).map(([source, x]) => ({ source, name: _name(ctx, source), rssi_samples: x.samples })),
    });
    res.saved = true;
    res.point = (out && out.point) || null;
    ctx.state.calibration = await ctx.actions.calibrationGet();
  } catch (e) {
    ctx.toast(t("Could not save the check: {why}", { why: ctx.helpers.errorText(e) }), true);
  } finally {
    v.saving = false;
  }
}
