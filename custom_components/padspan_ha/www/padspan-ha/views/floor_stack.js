// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Floor stacking (floor_stack.py; research "House mapping hard cases", build 10): does each floor sit over the one below?
// One line at the top of Mapping → Library, for a house of two indoor floors or more, says what the house's own evidence
// says (a scan of both storeys, the stairwell drawn on both floors, the outside walls). Where a floor sits off, its card
// says by how much and which way, what would move (the robovac's map, link and points with the floor: a floor moved
// whole changes no size), and offers Move <floor> (a backup first). After a move the check runs again and the line says
// where the floor sits now; its card lists the floor's moves, the newest one Undo away. A doubtful suggestion is said
// and asks for a second press. Nothing moves on its own. Move and Undo send back the token the check gave with what the
// card shows (the pair's `shown`, the move's `shown`), and the server refuses ("changed") when what it works out now is
// another, so a press never applies anything but what was on the card; the card then asks again. Nothing for a
// non-admin, in Sample or on a wall screen. Its words are the "lineup" group's.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
const { t, tn } = await import(`./i18n.js${V}`);

const st = (ctx) => ctx.state._floorStack || (ctx.state._floorStack = { pv: null, loading: false, open: null, move: null, busy: false, msg: "", warned: null, counted: false });
const allowed = (ctx) => ctx.state.dataMode === "live" && !ctx.state.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false);
const L = (ctx, m) => PM.shortLengthText(m, PM.feetOn(ctx));
const SOURCES = () => ({ scan: t("a scan of both storeys"), stairs: t("the stairwell drawn on both floors"), outline: t("the outside walls") });
const WHY = () => ({ backup_failed: t("The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."),
  failed: t("The move couldn't be finished, so everything was put back as it was."),
  nothing: t("This floor already sits over the one below as far as the house can tell, so there is nothing to move."),
  no_pair: t("There is no floor below this one to line it up with."),
  moved_since: t("A plan of this floor was moved again since, so the move can't be undone here. Restore the backup made before it instead (Manage, Data, Backup & Restore)."),
  undo_failed: t("The undo couldn't be finished. Restore the backup made before the move instead (Manage, Data, Backup & Restore)."),
  disagree: t("The house's evidence disagrees on where this floor sits. Check it before you move it."),
  weak: t("Only the outside walls say so, and few of them line up. Check it before you move it."),
  changed: t("What the card showed has changed since. Look at it again, then press again. Nothing was changed.") });
const refusedText = (r) => (r && r.code === "robovac_running"
  ? t("The robovac {name} is cleaning or on a room location run. Let it finish, or stop it on its card, then try again: nothing was changed.", { name: r.robovac || "" })
  : null) || (r && WHY()[r.code]) || (r && r.message) || t("Nothing was changed.");
/** A floor's moves in the check's answer, oldest first (one entry from before moves were listed is a list of one). */
const movesOf = (moved, floor) => { const v = moved && moved[floor]; return Array.isArray(v) ? v : v ? [v] : []; };
const dayOf = (at) => { const d = new Date(at || ""); return isNaN(d) ? String(at || "").slice(0, 10) : d.toLocaleDateString(); };

async function call(ctx, q) {
  try { return await ctx.actions.callWS(q); } catch (e) { return { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
}

function tel(ctx, w) { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("floor_stack:" + w); }

async function check(ctx) {
  const s = st(ctx);
  if (s.loading) return;
  s.loading = true;
  s.pv = (await call(ctx, { type: "padspan_ha/floor_stack_check" })) || { ok: false };
  s.loading = false;
  if (!s.counted && s.pv.ok && (s.pv.pairs || []).length) {      // what the line said, once a page
    s.counted = true;
    const v = s.pv.pairs.map(p => p.verdict);
    tel(ctx, v.includes("offset") ? "seen_offset" : v.includes("lined_up") ? "seen_lined_up" : v.includes("unsure") ? "seen_unsure" : "seen_none");
  }
  ctx.actions.renderRooms();
}

/** Which way, on the plans: x runs right, y runs down the page. */
export function wayWords(ctx, shift) {
  const [dx, dy] = (shift || [0, 0]).map(Number), parts = [];
  if (Math.abs(dx) >= 0.01) parts.push(dx > 0 ? t("{d} to the right", { d: L(ctx, dx) }) : t("{d} to the left", { d: L(ctx, dx) }));
  if (Math.abs(dy) >= 0.01) parts.push(dy > 0 ? t("{d} down", { d: L(ctx, dy) }) : t("{d} up", { d: L(ctx, dy) }));
  return parts.length === 2 ? t("{a} and {b}", { a: parts[0], b: parts[1] }) : parts.join("");
}

/** Review: the check asked again first, so the card shows what the house says now, then what the move would move. */
async function openMove(ctx, floor, msg = "") {
  const s = st(ctx);
  s.open = floor; s.move = null; s.msg = msg; s.warned = null; s.pv = null;
  await check(ctx);
  s.move = (await call(ctx, { type: "padspan_ha/floor_stack_preview", floor_id: floor })) || { ok: false };
  ctx.actions.renderRooms();
}

async function act(ctx, kind, floor, shown, accept = false) {
  const s = st(ctx);
  if (s.busy) return;
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  const r = await call(ctx, { type: `padspan_ha/floor_stack_${kind}`, floor_id: floor, shown: shown || "", ...(accept ? { accept_warning: true } : {}) });
  s.busy = false;
  if (r && r.ok === false && r.needs === "accept_warning") { s.warned = r.code; ctx.actions.renderRooms(); return; }
  if (r && r.ok === false && r.code === "changed") { await openMove(ctx, floor, refusedText(r)); return; }   // shown again as it is now
  if (!r || r.ok === false) { s.msg = refusedText(r); ctx.actions.renderRooms(); return; }
  const mv = (r && r.moved) || {}, robovac = mv.robovac_maps || mv.robovac_points || mv.robovacs;
  s.msg = kind === "move" ? t("Moved: the floor now sits over {lower}.", { lower: r.lower || "" })
      + " " + t("Moved with it: {plans} plans, {rooms} rooms, {receivers} receivers and {points} calibration points.",
        { plans: mv.plans || 0, rooms: mv.rooms || 0, receivers: mv.receivers || 0, points: Math.max(0, (mv.points || 0) - (mv.robovac_points || 0)) })
      + (robovac ? " " + t("The robovac's map, its link and the points it recorded moved too.") : "")
      + " " + t("A backup from just before is in Manage → Data → Backup & Restore.")
    : r.left_as_is ? tn(r.left_as_is, "Put back as it was, but for 1 thing changed since, left as it is.", "Put back as it was, but for {n} things changed since, left as they are.")
        + (r.left_robovac ? " " + t("Among them: some of the robovac {name}'s records.", { name: r.left_robovac }) : "") : t("Put back as it was.");
  s.warned = null; s.move = null; s.open = null;          // done: the line says where the floor sits now, its Undo one press away
  if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
  s.pv = null;
  await check(ctx);
}

function pairWords(ctx, p) {
  const src = SOURCES()[p.source] || "";
  if (p.verdict === "offset" && p.suggest) {
    const turn = Math.abs(Number(p.suggest.turn_deg) || 0) >= 0.05 ? " " + t("and turned {a}°", { a: Math.abs(p.suggest.turn_deg).toFixed(1) }) : "";
    return t("{upper} sits off {lower} by up to {d}, going by {source}. Moved {way}{turn}, it would line up.",
      { upper: p.upper_name, lower: p.lower_name, d: L(ctx, p.suggest.moves_m), source: src, way: wayWords(ctx, p.suggest.shift_m) || t("a little"), turn });
  }
  if (p.verdict === "lined_up") return t("{upper} sits over {lower}, going by {source}.", { upper: p.upper_name, lower: p.lower_name, source: src });
  if (p.verdict === "unsure") return t("{upper} over {lower}: not enough lines up to tell.", { upper: p.upper_name, lower: p.lower_name });
  return t("{upper} over {lower}: nothing to tell by.", { upper: p.upper_name, lower: p.lower_name });
}

function moveCard(ctx, p, moves) {
  const { el } = ctx.helpers, s = st(ctx), m = s.move, moved = moves.length > 0;
  const box = el("div", { "data-stack": "card", style: "margin:6px 0;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("Move {floor} over {lower}", { floor: p.upper_name, lower: p.lower_name })));
  for (const [k, v] of Object.entries(p.sources || {})) {
    box.appendChild(MUTED(ctx, (SOURCES()[k] || k) + ": " + (v.verdict === "offset" ? t("off by up to {d}", { d: L(ctx, v.moves_m) })
      : v.verdict === "lined_up" ? t("lines up") : t("not enough to tell"))));
  }
  if ((p.disagree || []).length) box.appendChild(P(ctx, WHY().disagree, "color:#f59e0b"));
  if (!m) box.appendChild(MUTED(ctx, t("Working out what would move…")));
  else if (m.ok === false) box.appendChild(P(ctx, refusedText(m), "color:#f59e0b"));
  else {
    box.appendChild(P(ctx, t("It moves the floor as a whole: {plans} plans, {rooms} rooms, {receivers} receivers, {points} calibration points, and the lights, sensors, signal walls and 3D furniture on it.",
      { plans: m.plans, rooms: m.rooms, receivers: m.receivers, points: m.points })));
    if (m.robovac_points || m.robovac_maps || m.robovacs) box.appendChild(MUTED(ctx, m.robovac_points
      ? tn(m.robovac_points, "The robovac's map, its link and the 1 point it recorded move with it: a floor moved whole changes no size, so the robovac still lines up with it.",
        "The robovac's map, its link and the {n} points it recorded move with it: a floor moved whole changes no size, so the robovac still lines up with it.")
      : t("The robovac's map and its link move with it: a floor moved whole changes no size, so the robovac still lines up with it.")));
    if (m.warning) box.appendChild(P(ctx, WHY()[m.warning.code] || m.warning.message, "color:#f59e0b"));
  }
  for (const e of moves) {                                // the floor's moves, oldest first: Undo puts back the newest
    box.appendChild(MUTED(ctx, e.moves_m != null
      ? t("Moved on {day} over {lower}, by up to {d}.", { day: dayOf(e.at), lower: e.lower_name || p.lower_name, d: L(ctx, Number(e.moves_m)) })
      : t("Moved on {day} over {lower}.", { day: dayOf(e.at), lower: e.lower_name || p.lower_name })));
  }
  const ready = !!m && m.ok !== false && !s.busy;
  const warned = !!s.warned;
  box.appendChild(row(ctx, [
    btn(ctx, s.busy ? t("Working…") : warned ? t("Move it anyway") : t("Move {floor}", { floor: p.upper_name }), () => { if (ready) act(ctx, "move", p.upper, p.shown, warned); },
      { primary: true, disabled: !ready, attrs: { "data-stack": "move" } }),
    ...(moved ? [btn(ctx, t("Undo the last move"), () => act(ctx, "undo", p.upper, moves[moves.length - 1].shown), { disabled: s.busy, attrs: { "data-stack": "undo" } })] : []),
    btn(ctx, t("Close"), () => { Object.assign(s, { open: null, move: null, msg: "", warned: null }); ctx.actions.renderRooms(); }, { attrs: { "data-stack": "close" } })]));
  box.appendChild(MUTED(ctx, t("Nothing moves until you press. A backup is taken first, and Undo puts everything back.")));
  return box;
}

/** The Library's line: one sentence a pair of floors, the card under the one opened. null with fewer than two floors. */
export function line(ctx) {
  if (!allowed(ctx)) return null;
  const s = st(ctx);
  // Asked again whenever the panel has fetched the house again (the model, or the plan list: a line-up, a scan added or
  // deleted, a floor's level changed, a room redrawn, a floor moved), never on a poll, and never by reading what a plan
  // holds: only that a fresh copy came. Each press is held to what the card showed anyway (the token, above).
  const model = ctx.state.model || null, plans = (ctx.state.maps && ctx.state.maps.list) || null;
  if ((s.seenModel !== model || s.seenPlans !== plans) && !s.loading) { s.seenModel = model; s.seenPlans = plans; s.pv = null; }
  if (!s.pv) { check(ctx); return null; }
  const pairs = (s.pv.ok && s.pv.pairs) || [];
  if (!pairs.length) return null;
  const { el } = ctx.helpers, moved = s.pv.moved || {};
  const wrap = el("div", { "data-stack": "line", style: "margin:4px 0 8px;padding:6px 10px;border:1px solid #1b3526;border-radius:8px;font-size:12px;color:#94a3b8" });
  wrap.appendChild(el("div", { style: "font-weight:700;color:#cbd5e1" }, t("Floors stacked")));
  for (const p of pairs) {
    const r = el("div", { "data-stack-pair": p.upper, style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:2px" });
    r.appendChild(el("span", { style: p.verdict === "offset" ? "color:#fbbf24" : "" }, pairWords(ctx, p)));
    if (p.verdict === "unsure" || p.verdict === "no_evidence") {
      r.appendChild(el("span", { style: "color:#64748b" }, t("Draw the stairwell as a room on both floors, or scan both storeys in one go, and it can tell.")));
    }
    const here = s.open === p.upper, moves = movesOf(moved, p.upper);
    if (p.verdict === "offset" || moves.length) {
      r.appendChild(btn(ctx, here ? t("Close") : p.verdict === "offset" ? t("Review") : t("Undo…"), () => {
        if (here) { Object.assign(s, { open: null, move: null, msg: "", warned: null }); ctx.actions.renderRooms(); } else openMove(ctx, p.upper);
      }, { attrs: { "data-stack": "open" } }));
    }
    wrap.appendChild(r);
    if (here) wrap.appendChild(moveCard(ctx, p, moves));
  }
  if (s.msg) wrap.appendChild(P(ctx, s.msg, "color:#fbbf24"));
  return wrap;
}
