// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A room scan corrects its floor's plan (scan_correct.py; owner, 2026-12-18: "That is the purpose of the lidar"). A LiDAR
// scan is in true metres; a plan's scale is often a guess. On a scan's row in Mapping → Library, and on the row of each
// plan of its floor, one line offers to check the plan against the scan. Opened, the card says how far off the plan is
// (each direction in %, and the room's size by the scan against by the plan), draws the scan over the traced room, asks
// which outline the room takes (a clean rectangle, as scanned with its step, or as drawn), lists what will move, and only
// "Correct the plan from this scan" changes anything: the plan takes the scale the room says and everything on it stays
// on its spot of the picture, after a backup the server takes first. Undo afterwards. Points the robovac recorded stay
// (they come from its own map, not from this picture), and the card says so.
// Questions are said, never decided for the owner (2026-12-20): a room that could lie either way round shows both ways,
// side by side, and the correction waits for his pick; a poor match or a stretch is a warning, corrected only "anyway".
// A scan laid afresh whose ways of lying on its room tie is asked the same way (scan_rooms.js laysBlock, drawn with the
// scan's own picture); where the other scans go, carried with the plan or left, is said (placingBlock).
// Each question, and quietly any correction, offers to line the scan up by hand (scan_lineup.js).
// Where other scanned rooms bear on the plan, the rooms together say its size (scan_rooms.js: each room's own say, its
// tick, the rooms' disagreement, and a scan's check of a correction already made). The room picked for a scan at its
// upload is the one the card opens on (the server's), its line said where the plan doesn't trace it or it is gone.
// Also here: the quiet "This plan's size looks wrong" note (sizeLooksWrong), on a plan whose two scales disagree with its
// picture's proportions, or whose size is exactly another floor's plan's while its picture is another shape, and only
// where its floor has a room scan (a house that never scanned sees nothing new); Hide ends it for that plan (its own
// record, size_note_hidden, as Later ends the scale nudge). It informs; it never stops anything. Each only for an
// administrator on the house's own data, never on a wall screen.
// The plan editor (maps.js) hands in what it reads of its plans (`opts`: tfs, their placements; traced(map), a room
// traced on it): this file reads neither itself (tests/test_photo_divorce.py).

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
// Its words in the panel's language (views/i18n.js; English is the key).
const { t, tn } = await import(`./i18n.js${V}`);
// Lining the scan up by hand, where the fit has a question or the owner doubts it (scan_lineup.js).
const LINEUP = await import(`./scan_lineup.js${V}`);
const SAID = await import(`./scan_words.js${V}`);       // the server's sentences, in the page's language
// The rooms a correction learns from, where there are several (scan_rooms.js).
const ROOMS = await import(`./scan_rooms.js${V}`);

export const ODD = 0.15;       // a metre this much more of the picture one way than the other: the plan's size looks wrong
export const SAME_M = 0.01;    // two plans' sizes this close are the same size...
export const SHAPE = 0.03;     // ...and two pictures whose proportions differ by more than this are different pictures
const SKIP = new Set(["scan", "sketch", "blank"]);   // true by making, or said not to scale by the owner
const st = (ctx) => ctx.state._scanCorrect || (ctx.state._scanCorrect = { open: null, row: null, pv: null, busy: false, msg: "", map_id: null, room: null, outline: null,
  turn: false, turnPicked: false, turns: {}, lay: null, hand: null, leaveOut: [], leavePlans: [], told: new Set(), noted: new Set() });
const allowed = (ctx) => ctx.state.dataMode === "live" && !ctx.state.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false);

// The usage report (telemetry.SCAN_CORRECT_JS, the same words; owner, 2026-12-20: "track there use and success"): what
// the card and the line-up show and what the owner does there, each once per check opened (`tell`); the size note once
// per plan a page. Words only: never a room, a plan or a size. A correction made and an Undo are the server's to count.
export const WARNINGS = Object.freeze(["poor_match", "stretch", "not_this_room"]);
export const REFUSALS = Object.freeze(["not_loaded", "not_ready", "not_scan", "not_the_room", "no_room", "no_plan", "no_scale", "measured", "no_fit", "size",
  "hand", "hand_size", "hand_empty", "no_map", "close", "no_rooms_used", "which_way", "already", "pick_outline", "backup_failed", "failed",
  "no_outline"]);
export const TELL = Object.freeze(["previewed", "way_asked", "way_as_is", "way_turned", ...WARNINGS.map(c => "warning_" + c),
  ...REFUSALS.map(c => "refused_" + c), "check_agrees", "check_differs", "note_shown", "note_hidden",
  "hand_opened", "hand_overlay", "hand_points", "hand_with_plan", "hand_with_robovac", "hand_with_scan", "check_point", "mirror", "room_unticked", "plan_unticked"]);
const send = (ctx, w) => { if (TELL.includes(w) && ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("scan_correct:" + w); };
const tell = (ctx, w) => { const s = st(ctx); if (!s.told.has(w)) { s.told.add(w); send(ctx, w); } };
const L = (ctx, m) => PM.lengthText(m, PM.feetOn(ctx));
// A scan with a room outline; or with none but its walls (2026-12-21: the check says what is wrong, and the line-up by
// hand needs no outline).
const outlined = (m) => !!(m.scan && Array.isArray(m.scan.rooms) && m.scan.rooms.length);
const isScan = (m) => !!(m && m.kind === "scan" && m.scan && (outlined(m) || (Array.isArray(m.scan.corners) && m.scan.corners.length >= 3)));
/** The room scans on a floor, those with a room outline first, the newest first. */
export const scansOn = (maps, floorId) => (maps || []).filter(m => isScan(m) && String(m.floor_id || "main") === String(floorId || "main"))
  .sort((a, b) => (outlined(b) - outlined(a)) || String(b.created || "").localeCompare(String(a.created || "")));

// ── The plan's size looks wrong (pure) ────────────────────────────────────────
const scaleOf = (tfs, m) => { const tf = (tfs || {})[m.id]; const sx = Number(tf && tf.scale_x_m), sy = Number(tf && tf.scale_y_m);
  return sx > 0 && sy > 0 ? [sx, sy] : null; };
const sizeOf = (m) => { const w = Number(m && m.image && m.image.width), h = Number(m && m.image && m.image.height); return w > 0 && h > 0 ? [w, h] : null; };
/** How much more of the picture a metre takes across than down (1: square pixels), or null. */
const pixels = (m, tfs) => { const s = scaleOf(tfs, m), px = sizeOf(m); return s && px ? (px[0] / s[0]) / (px[1] / s[1]) : null; };

/** Why this plan's size looks wrong, or null when it doesn't: {why: "pixels", off, across} (a metre is `off` more of the
 *  picture across than down, or down than across) or {why: "same", other, off} (exactly the size of `other`, a plan of
 *  another floor, though its picture is another shape: said on the one of the two further from square pixels). */
export function sizeLooksWrong(map, maps, tfs) {
  if (!map || SKIP.has(map.kind)) return null;
  const r = pixels(map, tfs);
  if (!r) return null;
  const off = Math.max(r, 1 / r) - 1;
  if (off >= ODD) return { why: "pixels", off, across: r > 1 };
  const s = scaleOf(tfs, map), px = sizeOf(map);
  for (const o of maps || []) {
    if (!o || o.id === map.id || SKIP.has(o.kind) || String(o.floor_id || "main") === String(map.floor_id || "main")) continue;
    const so = scaleOf(tfs, o), po = sizeOf(o), ro = pixels(o, tfs);
    if (!so || !po || !ro || Math.abs(so[0] - s[0]) > SAME_M || Math.abs(so[1] - s[1]) > SAME_M) continue;
    const shape = Math.abs((px[0] / px[1]) / (po[0] / po[1]) - 1);
    if (shape > SHAPE && Math.abs(Math.log(r)) > Math.abs(Math.log(ro))) return { why: "same", other: String(o.name || o.id), off };
  }
  return null;
}

/** The note on a plan's Library row, or null: only where the plan's floor has a room scan, and not once hidden. `opts`:
 *  tfs and traced (the file's head), onMeasure (Edit → Measure on it), onScan (the room scan's walk-through). Where a
 *  room is traced on the plan, its own button opens the check instead. */
export function sizeNote(ctx, map, maps, opts) {
  if (!allowed(ctx) || !map || map.size_note_hidden) return null;
  const scans = scansOn(maps, map.floor_id);
  if (!scans.length) return null;
  const w = sizeLooksWrong(map, maps, opts.tfs || {});
  if (!w) return null;
  const { el } = ctx.helpers, pct = Math.round(w.off * 100), scan = opts.traced(map) ? scans[0] : null, s = st(ctx);
  if (!s.noted.has(map.id)) { s.noted.add(map.id); send(ctx, "note_shown"); }
  const said = w.why === "same"
    ? t("This plan's size looks wrong: it is exactly the size of {other}, a plan of another floor, though its picture is another shape.", { other: w.other })
    : w.across ? t("This plan's size looks wrong: a metre takes {pct}% more of its picture across than down.", { pct })
      : t("This plan's size looks wrong: a metre takes {pct}% more of its picture down than across.", { pct });
  return el("div", { "data-scanfix": "size-note", style: "margin-top:4px;font-size:12px;color:#fbbf24;line-height:1.5" }, [
    el("div", {}, said + " " + t("A room scanned with a LiDAR iPhone or iPad can say its true size; or measure it again.")),
    row(ctx, [
      scan ? btn(ctx, t("Check it against the scan"), () => open(ctx, scan.id, map.id), { attrs: { "data-scanfix": "note-check" } })
        : btn(ctx, t("Scan a room"), () => opts.onScan && opts.onScan(), { attrs: { "data-scanfix": "note-scan" } }),
      btn(ctx, t("Measure"), () => opts.onMeasure && opts.onMeasure(), { attrs: { "data-scanfix": "note-measure" } }),
      btn(ctx, t("Hide"), () => hideNote(ctx, map), { attrs: { "data-scanfix": "note-hide" } })], "margin:4px 0")]);
}

/** Hide: the note ends for this plan, for good (padspan_ha/scan_correct_hide_note writes it on the plan's record). */
function hideNote(ctx, map) {
  send(ctx, "note_hidden");
  map.size_note_hidden = true;
  ctx.actions.renderRooms();
  Promise.resolve(ctx.actions.callWS({ type: "padspan_ha/scan_correct_hide_note", map_id: map.id })).catch(() => {});
}

// ── The check ─────────────────────────────────────────────────────────────────
const FRESH = { pv: null, msg: "", map_id: null, room: null, outline: null, turn: false, turnPicked: false, turns: {}, lay: null, hand: null, leaveOut: [], leavePlans: [] };
function open(ctx, scanId, rowId) {
  const s = st(ctx);
  Object.assign(s, { open: scanId, row: rowId, ...FRESH, told: new Set() });
  load(ctx);
}

async function load(ctx) {
  const s = st(ctx);
  s.busy = true; ctx.actions.renderRooms();
  const q = { type: "padspan_ha/scan_correct_preview", scan_id: s.open };
  if (s.map_id && s.room) Object.assign(q, { map_id: s.map_id, room: s.room });
  if (s.outline) q.outline = s.outline;
  if (s.turnPicked) q.turn = !!s.turn;
  if (s.turns && Object.keys(s.turns).length) q.turns = { ...s.turns };   // a whole floor: each plan's own way round
  if (s.lay != null) q.lay = s.lay;                                      // how the scan lies, where ways tie
  if (s.leaveOut && s.leaveOut.length) q.leave_out = s.leaveOut.slice();
  if (s.leavePlans && s.leavePlans.length) q.leave_plans = s.leavePlans.slice();
  let r;
  try { r = await ctx.actions.callWS(q); } catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false; s.pv = r || { ok: false };
  if (r && r.ok !== false && r.map_id) { s.map_id = r.map_id; s.room = r.room; s.outline = (r.outline && r.outline.chosen) || null; }
  ctx.actions.renderRooms();
}

async function refreshHouse(ctx) {
  if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
}

/** After a correction (the check's own, or a line-up's): what it did, said; the house read again; the check again. */
async function corrected(ctx, r) {
  const s = st(ctx);
  if (r.placed && r.placed.room) {                  // the scan placed alone on its room (scan_correct._placed_alone)
    s.msg = ROOMS.placedOnWords(r.placed.room) + " " + t("A backup from just before is in Manage → Data → Backup & Restore.");
  } else if (r.placed) {
    s.msg = t("The scan now lies where {map} has it: turned {deg}°, moved {d}.", { map: r.placed.with, deg: r.placed.turned_deg, d: L(ctx, r.placed.moved_m) }) + " "
      + t("A backup from just before is in Manage → Data → Backup & Restore.");
  } else {
    const n = Object.values(r.moved || {}).reduce((a, b) => a + (Number(b) || 0), 0), size = (r.plan_m && r.plan_m.new) || [];
    // A whole floor's correction: each plan's new size (r.plans), else the one plan's.
    const each = Array.isArray(r.plans) && r.plans.length > 1
      ? r.plans.map(q => t("Corrected: {plan} is now {w} by {h}.", { plan: q.plan, w: L(ctx, ((q.plan_m || {}).new || [])[0]), h: L(ctx, ((q.plan_m || {}).new || [])[1]) })).join(" ") : "";
    s.msg = (each || t("Corrected: the plan is now {w} by {h}.", { w: L(ctx, size[0]), h: L(ctx, size[1]) })) + " "
      + tn(n, "1 thing on it moved with it.", "{n} things on it moved with it.") + " "
      + t("A backup from just before is in Manage → Data → Backup & Restore.");
  }
  // The line-up and the old preview go before the house is read again (which redraws): nothing offers it again meanwhile.
  Object.assign(s, { pv: null, outline: null, turn: false, turnPicked: false, turns: {}, lay: null, hand: null, leaveOut: [], leavePlans: [] });
  await refreshHouse(ctx);
  await load(ctx);
}

async function apply(ctx) {
  const s = st(ctx), pv = s.pv || {};
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  const q = { type: "padspan_ha/scan_correct_apply", scan_id: s.open, map_id: s.map_id, room: s.room };
  if (s.outline) q.outline = s.outline;               // none to choose where the scan is only placed (placeAlone)
  if (s.turnPicked) q.turn = !!s.turn;
  if (s.turns && Object.keys(s.turns).length) q.turns = { ...s.turns };
  if (s.lay != null) q.lay = s.lay;
  if (pv.warning) q.accept_warning = true;            // pressed as "Correct it anyway", the warning beside it
  if (s.leaveOut && s.leaveOut.length) q.leave_out = s.leaveOut.slice();
  if (s.leavePlans && s.leavePlans.length) q.leave_plans = s.leavePlans.slice();
  let r;
  try { r = await ctx.actions.callWS(q); }
  catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false;
  if (!r || r.ok === false) { tell(ctx, "refused_" + (r && r.code)); s.msg = SAID.said(r); ctx.actions.renderRooms(); return; }
  await corrected(ctx, r);
}

async function undo(ctx, mapId) {
  const s = st(ctx);
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  let r;
  try { r = await ctx.actions.callWS({ type: "padspan_ha/scan_correct_undo", map_id: mapId }); }
  catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false;
  if (!r || r.ok === false) { s.msg = SAID.said(r); ctx.actions.renderRooms(); return; }
  s.msg = r.left_as_is ? tn(r.left_as_is, "Put back as it was, but for 1 thing changed since, left as it is.", "Put back as it was, but for {n} things changed since, left as they are.")
    : t("Put back as it was.");
  Object.assign(s, { pv: null, outline: null, turn: false, turnPicked: false, turns: {}, lay: null, hand: null, leaveOut: [], leavePlans: [] });
  await refreshHouse(ctx);
  await load(ctx);
}

/** The plan's size and its stretch, said apart (owner, 2026-12-20): "Overall the plan is 23% too big." and, where across
 *  and down differ by more than the server's limit (plan_ai.SCALE_AXES_AGREE, its `fit.size.stretched`), "Drawn 17%
 *  too tall for its width", a stretch from one room said not yet confirmed, one several rooms agree on confirmed by
 *  them (scan_rooms.js). `fit.size`: scan_correct.size_said. */
export function sizeWords(fit) {
  const f = (fit && fit.factor) || [1, 1], sz = (fit && fit.size) || { overall: Math.sqrt(f[0] * f[1]), stretch: f[0] / f[1], stretched: false, rooms: 1 };
  const pct = Math.round(Math.abs(1 / sz.overall - 1) * 100);
  const out = [pct < 1 ? t("Overall the plan's size is right, within 1%.") : sz.overall < 1 ? t("Overall the plan is {pct}% too big.", { pct })
    : t("Overall the plan is {pct}% too small.", { pct })];
  const sure = ROOMS.confirmed(sz);
  if (sz.stretched) {
    const tall = sz.stretch > 1, by = Math.round(Math.abs((tall ? sz.stretch : 1 / sz.stretch) - 1) * 100), one = !(sz.rooms > 1);
    out.push(tall ? (one ? t("Drawn {pct}% too tall for its width: from one room, not yet confirmed.", { pct: by }) : sure || t("Drawn {pct}% too tall for its width.", { pct: by }))
      : (one ? t("Drawn {pct}% too wide for its height: from one room, not yet confirmed.", { pct: by }) : sure || t("Drawn {pct}% too wide for its height.", { pct: by })));
  } else if (sure) out.push(sure);
  return out;
}

/** How far off the plan is: its size, and its stretch where it has one. */
function offBlock(ctx, fit) {
  const { el } = ctx.helpers;
  return el("div", { "data-scanfix": "off", style: "margin:6px 0;font-size:13px;color:#e2e8f0;line-height:1.6" }, sizeWords(fit).map(w => el("div", {}, w)));
}

const KIND_WORDS = () => ({
  rooms: (n) => tn(n, "1 room outline", "{n} room outlines"),
  receivers: (n) => tn(n, "1 receiver", "{n} receivers"),
  points: (n) => tn(n, "1 calibration point (its place; its readings stay)", "{n} calibration points (their places; their readings stay)"),
  devices: (n) => tn(n, "1 light or sensor", "{n} lights and sensors"),
  walls: (n) => tn(n, "1 signal wall", "{n} signal walls"),
  beacons: (n) => tn(n, "1 fixed beacon", "{n} fixed beacons"),
  zones: (n) => tn(n, "1 sub-zone", "{n} sub-zones"),
  furniture: (n) => tn(n, "1 piece of furniture", "{n} pieces of furniture"),
  openings: (n) => tn(n, "1 door or window", "{n} doors and windows"),
});

/** What moves with the plan, counted by kind, and the robovac's points that stay: the blocks to add. */
function movesBlocks(ctx, pv) {
  const { el } = ctx.helpers, out = [];
  const words = KIND_WORDS(), ch = pv.changes || {}, kinds = Object.keys(words).filter(k => Number(ch[k]) > 0);
  if (kinds.length) {
    out.push(el("div", { style: "font-size:13px;font-weight:600;color:#e2e8f0;margin-top:8px" },
      t("What moves with it, each to its same spot on the picture (up to {d}):", { d: L(ctx, pv.shift_m || 0) })));
    out.push(el("ul", { "data-scanfix": "moves", style: "margin:4px 0 4px 18px;padding:0;font-size:13px;color:#cbd5e1" },
      kinds.map(k => el("li", {}, words[k](Number(ch[k]))))));
  }
  const kept = Number(pv.kept && pv.kept.robovac_points) || 0;
  if (kept) out.push(MUTED(ctx, tn(kept, "1 point the robovac recorded stays where its own map put it: it was measured by the robovac, not on this picture.",
    "{n} points the robovac recorded stay where its own map put them: they were measured by the robovac, not on this picture.")));
  return out;
}

/** A whole floor's scan (the server's `floor`): how its plans are corrected, and each plan with its tick, its rooms, its
 *  size now and as corrected, and how much of its rooms the scan covers once corrected. Unticked, a plan is left as it
 *  is (asked again without it); the last one ticked can't be unticked. Corrected together, a plan turned or leaning on
 *  the floor takes one scale (`turned`), said on its row (review 2026-12-21 C4: "by the same amount" was not true of it). */
function floorBlock(ctx, s, pv, maps) {
  const { el } = ctx.helpers, f = pv.floor, plans = Array.isArray(f && f.plans) ? f.plans : [];
  if (!plans.length) return null;
  const box = el("div", { "data-scanfix": "floor", style: "margin:8px 0" });
  box.appendChild(P(ctx, f.mode === "each" ? t("Each plan is corrected by its own rooms in the scan.")
    : f.why === "mixed" ? ROOMS.mixedWords()
      : t("The scan has one outline round rooms on several plans, so it can't tell them apart: the plans are corrected together, as one floor.")));
  const ticked = plans.filter(q => q.used).length;
  const list = el("ul", { style: "margin:4px 0 4px 0;padding:0;list-style:none;font-size:13px;color:#cbd5e1" });
  for (const q of plans) {
    const tick = el("input", { type: "checkbox", "data-scanfix": "plan-use", "aria-label": q.plan });
    tick.checked = !!q.used;
    if (s.busy || (q.used && ticked < 2)) tick.disabled = true;
    tick.addEventListener("change", () => {
      const out = new Set(s.leavePlans || []);
      if (tick.checked) out.delete(q.map_id); else { out.add(q.map_id); tell(ctx, "plan_unticked"); }
      Object.assign(s, { leavePlans: [...out] });
      load(ctx);
    });
    const said = !q.used ? t("Left as it is.") : q.new && q.now
      ? t("Now {a} by {b}; corrected {c} by {d}. The scan covers {pct}% of its rooms.", { a: L(ctx, q.now[0]), b: L(ctx, q.now[1]), c: L(ctx, q.new[0]), d: L(ctx, q.new[1]),
        pct: Math.round((Number(q.match) || 0) * 100) }) : "";
    const one = q.used && q.turned ? " " + t("It lies turned on the floor, so it takes the floor's size with one scale both ways, not its stretch.") : "";
    list.appendChild(el("li", { "data-scanfix": "plan-row", style: "display:flex;gap:6px;align-items:flex-start;margin:3px 0" }, [
      tick, el("span", {}, [el("b", {}, q.plan), ` (${(q.rooms || []).join(", ")}) `, said + one])]));
    // Each plan corrected by its own rooms is asked its own way round where they could lie either way (review
    // 2026-12-22 B3): its two ways drawn on its own picture, its answer its own, never another plan's.
    if (q.used && Array.isArray(q.ways) && q.ways.length === 2) {
      const turns = s.turns || {}, his = Object.prototype.hasOwnProperty.call(turns, q.map_id);
      // Its way as the scan lays it is picked (the server's turn_placed), shown and his to change (recheck 2026-12-29 A-1).
      list.appendChild(el("li", { "data-scanfix": "plan-ways", style: "margin:3px 0 6px 22px" }, [waysBlock(ctx, s, q.ways, (maps || []).find(m => m.id === q.map_id),
        { picked: his || q.turn_placed === true, turn: q.turn_placed ? !!q.turn : !!turns[q.map_id], locked: q.turn_placed === true,
          set: (v) => { s.turns = { ...turns, [q.map_id]: v }; load(ctx); } },
        q.turn_placed ? ROOMS.followsScanWords(q.plan)
          : t("{plan}: its rooms are nearly square, so the scan could lie either way round on them, and each way gives this plan another size. Which way does it lie here? Compare the green outline with the rooms.", { plan: q.plan }),
        "-" + q.map_id)]));
    }
  }
  box.appendChild(list);
  return box;
}

/** The room's outline to choose: the scan's rectangle, the scan as it is (with its step), or the outline as traced.
 *  `prefix`: its radios' data-scanfix ("outline-"). */
function outlineBlock(ctx, pv, chosen, busy, onPick, prefix = "outline-") {
  const { el } = ctx.helpers, fit = pv.fit || {}, rm = fit.room_m || {}, ol = pv.outline || {}, options = Array.isArray(ol.options) ? ol.options : [];
  const box = el("div", {}, [el("div", { style: "font-size:13px;font-weight:600;color:#e2e8f0;margin-top:8px" }, t("The room's outline"))]);
  const sr = fit.scan_rect || rm.scan || [0, 0];
  const OPT = {
    rectangle: [t("A clean rectangle"), ol.kind === "stepped" ? t("{a} by {b}: the scan's walls, without the step.", { a: L(ctx, sr[0]), b: L(ctx, sr[1]) })
      : t("{a} by {b}, as scanned.", { a: L(ctx, sr[0]), b: L(ctx, sr[1]) })],
    scanned: [t("As scanned"), ol.kind === "stepped" ? t("With its step: {step} out, along {along}.", { step: L(ctx, ol.step_m), along: L(ctx, ol.along_m) })
      : t("The scan's own outline.")],
    drawn: [t("As you drew it"), t("Your outline keeps its shape, at the new size.")],
  };
  for (const k of ["rectangle", "scanned", "drawn"]) {
    if (!options.includes(k)) continue;
    const r = el("input", { type: "radio", name: "scanfix-" + prefix, "data-scanfix": prefix + k });
    r.checked = chosen === k;
    if (busy) r.disabled = true;
    r.addEventListener("change", () => { if (r.checked) onPick(k); });
    box.appendChild(el("label", { style: "display:flex;gap:8px;align-items:flex-start;margin:6px 0;font-size:13px;color:#e2e8f0" },
      [r, el("span", {}, [el("div", { style: "font-weight:600" }, OPT[k][0]), el("div", { style: "font-size:12px;color:#94a3b8" }, OPT[k][1])])]));
  }
  return box;
}

/** The scan over the traced room, on the plan's picture at its present size (the server's overlay, fractions); with
 *  `scan` and the overlay's `picture` (its picture's top left, top right and bottom left corners there), the scan's own
 *  picture laid faintly where it would lie, its walls and doors to compare with the plan's. */
function drawing(ctx, plan, ov, chosen, height = 220, scan = null) {
  const W = Number(plan && plan.image && plan.image.width) || 1000, H = Number(plan && plan.image && plan.image.height) || 1000;
  const c = ov.crop || [0, 0, 1, 1], NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", [c[0] * W, c[1] * H, Math.max(1, (c[2] - c[0]) * W), Math.max(1, (c[3] - c[1]) * H)].map(v => v.toFixed(1)).join(" "));
  svg.setAttribute("style", `width:100%;max-height:${height}px;background:#0b1410;border-radius:6px;display:block;margin:6px 0`);
  svg.setAttribute("data-scanfix", "drawing");
  const url = ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(plan) : null;
  if (url) {
    const im = document.createElementNS(NS, "image");
    for (const [k, v] of [["href", url], ["x", 0], ["y", 0], ["width", W], ["height", H], ["preserveAspectRatio", "none"], ["opacity", "0.55"]]) im.setAttribute(k, String(v));
    svg.appendChild(im);
  }
  const own = scan && Array.isArray(ov.picture) && ov.picture.length === 3 && ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(scan) : null;
  if (own) {
    const [a, b, c] = ov.picture.map(q => [Number(q[0]) * W, Number(q[1]) * H]);
    const im = document.createElementNS(NS, "image");
    for (const [k, v] of [["href", own], ["x", 0], ["y", 0], ["width", 1], ["height", 1], ["preserveAspectRatio", "none"], ["opacity", "0.5"],
      ["transform", `matrix(${[b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1], a[0], a[1]].map(v => v.toFixed(2)).join(" ")})`], ["data-scanfix", "scan-picture"]]) im.setAttribute(k, String(v));
    svg.appendChild(im);
  }
  const poly = (pts, style) => {
    if (!Array.isArray(pts) || pts.length < 3) return;
    const p = document.createElementNS(NS, "polygon");
    p.setAttribute("points", pts.map(q => `${(Number(q[0]) * W).toFixed(1)},${(Number(q[1]) * H).toFixed(1)}`).join(" "));
    p.setAttribute("style", style + ";vector-effect:non-scaling-stroke");
    svg.appendChild(p);
  };
  poly(ov.drawn, "fill:none;stroke:#fbbf24;stroke-width:2;stroke-dasharray:6 4");
  poly(chosen === "rectangle" ? ov.rectangle : ov.scanned, "fill:rgba(82,183,136,0.18);stroke:#52b788;stroke-width:2");
  return svg;
}

/** A room that could lie either way round (`ways`, the server's): both said and drawn side by side on `plan`'s picture,
 *  neither picked for the owner; the correction waits until he picks one. `pick`: {picked, turn, set(turn)}, his answer
 *  and where it goes; `intro`, the question; `key`, the radios' own (one plan of a whole floor's, each asked apart). */
function waysBlock(ctx, s, ways, plan, pick, intro, key = "") {
  const { el } = ctx.helpers;
  const box = el("div", { "data-scanfix": "ways" + key, style: "margin:8px 0" }, [P(ctx, intro, "color:#fbbf24")]);
  const side = el("div", { style: "display:flex;gap:10px;flex-wrap:wrap" });
  ways.forEach((w, i) => {
    const r = el("input", { type: "radio", name: "scanfix-way" + key, "data-scanfix": "way" + key + "-" + i });
    r.checked = pick.picked && pick.turn === !!w.turn;
    if (s.busy || pick.locked) r.disabled = true;               // locked: drawn, not his to pick here (a floor's plan, C-f)
    r.addEventListener("change", () => { if (r.checked && !s.busy && !pick.locked) { tell(ctx, w.turn ? "way_turned" : "way_as_is"); pick.set(!!w.turn); } });
    const words = el("div", { "data-scanfix": "way-says", style: "font-size:12px;color:#cbd5e1;line-height:1.5" });
    for (const line of offBlock(ctx, w).children || []) words.appendChild(el("div", {}, line.textContent || ""));
    side.appendChild(el("label", { style: "flex:1;min-width:200px;padding:6px 8px;border:1px solid #1a4228;border-radius:6px;cursor:pointer" }, [
      el("div", { style: "display:flex;gap:6px;align-items:center;font-size:13px;font-weight:600;color:#e2e8f0" }, [r, el("span", {}, w.turn ? t("Turned a quarter") : t("As laid"))]),
      drawing(ctx, plan, w.overlay || {}, s.outline || "scanned", 150), words]));
  });
  box.appendChild(side);
  return box;
}

const parts = (ctx) => ({ off: (fit) => offBlock(ctx, fit), drawing: (plan, ov, chosen) => drawing(ctx, plan, ov, chosen),
  outline: (pv, chosen, busy, onPick, prefix) => outlineBlock(ctx, pv, chosen, busy, onPick, prefix), moves: (pv) => movesBlocks(ctx, pv), L: (m) => L(ctx, m),
  tell: (w) => tell(ctx, w) });

function card(ctx, scan, maps, opts) {
  const { el } = ctx.helpers, s = st(ctx), pv = s.pv;
  const box = el("div", { "data-scanfix": "card", style: "margin:6px 0;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("Correct the plan from this scan")));
  const close = btn(ctx, t("Close"), () => { Object.assign(s, { open: null, row: null, ...FRESH }); ctx.actions.renderRooms(); }, { attrs: { "data-scanfix": "close" } });
  if (!pv) { box.appendChild(MUTED(ctx, t("Reading the scan…"))); return box; }
  const rooms = Array.isArray(pv.rooms) ? pv.rooms : [];
  const pick = () => {
    const sel = el("select", { "data-scanfix": "room", style: "font-size:12px;max-width:100%" });
    if (!pv.map_id) sel.appendChild(el("option", { value: "" }, t("Pick the room…")));
    for (const c of rooms) {
      const o = el("option", { value: JSON.stringify([c.map_id, c.room]) }, t("{room}, on {plan}", { room: c.room, plan: c.plan }));
      if (c.map_id === pv.map_id && c.room === pv.room) o.selected = true;
      sel.appendChild(o);
    }
    sel.addEventListener("change", () => { try { const [m, r] = JSON.parse(sel.value); Object.assign(s, { map_id: m, room: r, outline: null, turn: false, turnPicked: false, lay: null, hand: null, leaveOut: [] }); load(ctx); } catch (_e) { /* the empty choice */ } });
    return sel;
  };
  const tail = () => {
    if (pv.undo && pv.undo.map_id) {
      const u = pv.undo;
      box.appendChild(row(ctx, [
        el("span", { style: "font-size:12px;color:#94a3b8" }, u.lined_up_with ? t("This scan was lined up with {map}.", { map: u.lined_up_with })
          : u.placed_on ? ROOMS.placedOnUndo(u.placed_on) : t("This scan corrected {plan}.", { plan: u.plan || "" })),
        ...(ROOMS.placedWords(u.placed) ? [el("span", { "data-scanfix": "undo-placed", style: "font-size:12px;color:#94a3b8" }, ROOMS.placedWords(u.placed))] : []),
        ...(u.hand && u.hand.changed ? [el("span", { "data-scanfix": "hand-changed", style: "font-size:12px;color:#f59e0b" }, LINEUP.changedWords())] : []),
        btn(ctx, t("Undo"), () => { if (!s.busy) undo(ctx, u.map_id); }, { disabled: s.busy, attrs: { "data-scanfix": "undo" } }),
        ...(u.hand && !s.hand ? [btn(ctx, t("Open its line-up again"), () => { if (!s.busy) LINEUP.open(ctx, s, pv, u.hand); }, { attrs: { "data-scanfix": "hand-reopen" } })] : [])]));
    }
    if (s.msg) box.appendChild(P(ctx, s.msg, "color:#fbbf24"));
  };
  // By hand: the line-up in place of the check, through the same preview, backup and Undo.
  if (s.hand) {
    if (pv.map_id && pv.room) box.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("The scan is of:")),
      el("span", { style: "font-size:13px;color:#e2e8f0;font-weight:600" }, t("{room}, on {plan}", { room: pv.room, plan: pv.plan }))]));
    box.appendChild(LINEUP.section(ctx, s, scan, maps, opts || {}, parts(ctx), (r) => corrected(ctx, r)));
    tail();
    return box;
  }
  // Refused: the server's words, the room picker (when it says which rooms the scan could be), and the line-up.
  if (pv.ok === false) {
    tell(ctx, "refused_" + pv.code);
    box.appendChild(P(ctx, SAID.said(pv), "color:#f59e0b"));
    box.appendChild(row(ctx, rooms.length && pv.map_id ? [pick(), close] : [close]));
    const o = LINEUP.opener(ctx, s, pv, false); if (o) box.appendChild(o);
    tail();                       // the last correction's Undo and its message stay, refused or not
    return box;
  }
  if (!pv.map_id) {
    if (!rooms.length) tell(ctx, "refused_no_room");             // no room on the floor's plans it could be: as refused
    { const k = ROOMS.pickLine(ctx, pv); if (k) box.appendChild(k); }
    box.appendChild(P(ctx, SAID.said(pv, t("Which room is this scan of? Its name doesn't say, so pick the room traced on the floor's plan."))));
    box.appendChild(row(ctx, rooms.length ? [pick(), close] : [close]));
    const o = LINEUP.opener(ctx, s, pv, false); if (o) box.appendChild(o);
    tail();
    return box;
  }
  const fit = pv.fit || {}, rm = fit.room_m || {}, plan = (maps || []).find(m => m.id === pv.map_id);
  box.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("The scan is of:")), rooms.length > 1 ? pick()
    : el("span", { style: "font-size:13px;color:#e2e8f0;font-weight:600" }, t("{room}, on {plan}", { room: pv.room, plan: pv.plan }))]));
  { const k = ROOMS.pickLine(ctx, pv); if (k) box.appendChild(k); }
  const ways = Array.isArray(pv.ways) && pv.ways.length === 2 && !pv.already;
  const planWays = !pv.already && !!pv.floor && (pv.floor.plans || []).some(q => q.used && Array.isArray(q.ways));   // each plan asked its own
  const placeAlone = ROOMS.placeAlone(ctx, s, pv, () => apply(ctx));   // the plan right already, the scan still to place
  const lays = !pv.which_way && (!pv.already || !!placeAlone) && Array.isArray(pv.lays) && pv.lays.length > 1;   // how the scan lies, a tie: his to pick
  const question = !!pv.warning || ways || planWays || lays;
  tell(ctx, "previewed");
  if (pv.warning) tell(ctx, "warning_" + pv.warning.code);
  if (ways || planWays || lays) tell(ctx, "way_asked");
  if (pv.check) tell(ctx, pv.check.agrees ? "check_agrees" : "check_differs");
  // A poor match or a stretch: said, with its reason; the owner may still correct it (a backup and Undo).
  if (pv.warning) box.appendChild(P(ctx, SAID.said(pv.warning, ""), "color:#f59e0b"));
  { const c = ROOMS.checkLine(ctx, pv); if (c) box.appendChild(c); }
  if (ways) {
    box.appendChild(waysBlock(ctx, s, pv.ways, (maps || []).find(m => m.id === (pv.ways_map_id || pv.map_id)),   // the plan asked about
      // Where the scan already lies on the room, that way is picked (the server's turn_placed); his other pick turns it.
      { picked: s.turnPicked || pv.turn_placed === true, turn: s.turnPicked ? !!s.turn : !!pv.turn, set: (v) => { s.turn = v; s.turnPicked = true; s.lay = null; load(ctx); } },
      pv.floor ? t("These rooms together are nearly square, so the scan could lie either way round on them, and each way gives the plans another size. Which way does it lie? Compare the green outline with the rooms.")
        : t("This room is nearly square, so the scan could lie either way round on it, and each way gives the plan another size. Which way does it lie? Compare the green outline with the room.")));
    if (pv.turn_placed && !s.turnPicked) box.appendChild(ROOMS.placedWayHint(ctx));
  } else box.appendChild(offBlock(ctx, fit));
  { const b = ROOMS.block(ctx, s, pv, () => load(ctx), (w) => tell(ctx, w)); if (b) box.appendChild(b); }
  if (lays) {
    // The way the placed scan lies is picked (the server's lay_placed), shown with the others, his to change.
    box.appendChild(ROOMS.laysBlock(ctx, s, pv, (ov) => drawing(ctx, plan, ov, s.outline || "scanned", 150, scan),
      { lay: s.lay != null ? s.lay : pv.lay_placed ? pv.lay : null, set: (v) => { s.lay = v; load(ctx); } }));
  }
  // Another scan's own check opens on its own row (a plan's row shows its floor's first scan's card only: line()).
  { const b = ROOMS.unplacedBlock(ctx, pv, (id) => { if (!s.busy) open(ctx, id, id); }); if (b) box.appendChild(b); }
  { const b = ROOMS.placingBlock(ctx, pv, (id) => { if (!s.busy) open(ctx, id, id); }); if (b) box.appendChild(b); }
  { const b = floorBlock(ctx, s, pv, maps); if (b) box.appendChild(b); }
  if (rm.scan && rm.plan) {
    box.appendChild(P(ctx, t("The room by the scan: {a} by {b}. As the plan has it now: {c} by {d}.",
      { a: L(ctx, rm.scan[0]), b: L(ctx, rm.scan[1]), c: L(ctx, rm.plan[0]), d: L(ctx, rm.plan[1]) })));
  }
  if (fit.how === "one") {
    box.appendChild(MUTED(ctx, fit.why_one === "leaning" ? t("The plan is leaning, so one scale is used both ways.")
      : fit.why_one === "shaped" ? t("The room isn't a rectangle, so its walls can't give each direction its own scale: one scale is used both ways, from its area.")
        : t("The room's walls don't run along the picture's edges, so one room can't tell the two directions apart: one scale is used both ways.")));
  } else if (fit.how === "square") {
    box.appendChild(MUTED(ctx, t("Corrected, a metre is the same share of the picture both ways, as on a drawing to scale: the scan and the drawing agree.")));
  }
  const ol = pv.outline || {}, options = Array.isArray(ol.options) ? ol.options : [];
  if (pv.overlay && !ways) {
    box.appendChild(drawing(ctx, plan, pv.overlay, s.outline || "scanned"));
    box.appendChild(MUTED(ctx, t("Dashed: the room as traced. Green: the room as the scan measures it, at the plan's present size.")));
  }
  { const o = LINEUP.opener(ctx, s, pv, !question); if (o) box.appendChild(o); }
  if (pv.already) {
    box.appendChild(P(ctx, t("This plan already has the size this scan says."), "color:#52b788"));
    if (placeAlone) box.appendChild(placeAlone);
  } else {
    if (options.length > 1) box.appendChild(outlineBlock(ctx, pv, s.outline, s.busy, (k) => { s.outline = k; load(ctx); }));
    for (const b of movesBlocks(ctx, pv)) box.appendChild(b);
    const way = !pv.which_way && !pv.which_lay, ready = !!s.outline && way && !s.busy;
    box.appendChild(row(ctx, [
      btn(ctx, s.busy ? t("Working…") : pv.warning ? t("Correct it anyway") : t("Correct the plan from this scan"), () => { if (ready) apply(ctx); },
        { primary: true, disabled: !ready, attrs: { "data-scanfix": "apply" } }),
      close]));
    if (pv.which_way) box.appendChild(MUTED(ctx, t("Pick which way the room lies first.")));
    else if (pv.which_lay) box.appendChild(ROOMS.layHint(ctx));
    else if (!s.outline) box.appendChild(MUTED(ctx, t("Choose the room's outline first.")));
    box.appendChild(MUTED(ctx, t("Nothing changes until you press it. A backup is taken first, and Undo puts everything back.")));
  }
  if (pv.already) box.appendChild(row(ctx, [close]));
  tail();
  return box;
}

/** A plan's line on its Library row: on a room scan, and on each plan of its floor with a room traced (`opts.traced`);
 *  opened, the card under it. null where nothing is offered. */
export function line(ctx, map, maps, opts) {
  if (!allowed(ctx) || !map) return null;
  const scan = isScan(map) ? map : SKIP.has(map.kind) || !opts.traced(map) ? null : scansOn(maps, map.floor_id)[0];
  if (!scan) return null;
  const { el } = ctx.helpers, s = st(ctx), here = s.open === scan.id && s.row === map.id;
  const wrap = el("div", { "data-scanfix": "line", style: "margin-top:4px" });
  wrap.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:#94a3b8" }, [
    el("span", {}, scan === map ? t("This scan can check the size of its floor's plan.") : t("A room scan of this floor can check this plan's size.")),
    btn(ctx, here ? t("Close") : t("Check the plan's size"), () => {
      if (here) { Object.assign(s, { open: null, row: null, ...FRESH }); ctx.actions.renderRooms(); } else open(ctx, scan.id, map.id);
    }, { attrs: { "data-scanfix": "open" } })]));
  if (here) wrap.appendChild(card(ctx, scan, maps, opts));
  return wrap;
}
