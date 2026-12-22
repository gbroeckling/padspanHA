// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A room scan's history (scan_history.py; research "House mapping hard cases", build 11 and decision D: one record per
// scan). On each scan's row in Mapping → Library: one quiet line, when it came and from what, and the plans corrected
// from it. A new scan of a room or floor scanned before says so; opened, its card lays the older scan's walls over the
// new one, both in the house's frame (lined up on walls and doors, nothing in the house moved), says what changed, and
// for each room offers Take the new outline (a backup first; Undo) or Keep as drawn. Nothing for a non-admin, in Sample
// or on a wall screen. Its words are the "lineup" group's.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
const { t, tn } = await import(`./i18n.js${V}`);

const NS = "http://www.w3.org/2000/svg";
const st = (ctx) => ctx.state._scanHistory || (ctx.state._scanHistory = { scans: null, loading: false, open: null, pv: null, busy: false, msg: "" });
const allowed = (ctx) => ctx.state.dataMode === "live" && !ctx.state.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false);
const L = (ctx, m) => PM.shortLengthText(m, PM.feetOn(ctx));
const day = (at) => (at ? String(at).slice(0, 10) : "");
const FILES = () => ({ json: t("RoomPlan JSON"), usdz: t("USDZ"), dxf: t("DXF"), easy_floorplan: t("Easy Floorplan"), floorplanner: t("Floorplanner") });
const WHY = () => ({ backup_failed: t("The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."),
  failed: t("The outline couldn't be taken, so what was written was put back."), decided: t("This room was already answered: Undo it first."),
  no_outline: t("This scan has no outline of that room alone to take."), not_rescan: t("This scan isn't a new scan of a room scanned before."),
  not_placed: t("Measure or line up the scan first, so it can be compared with the older one."), no_record: t("That room scan isn't there any more."),
  nothing: t("There is nothing to undo for this room.") });
const refusedText = (r) => (r && WHY()[r.code]) || (r && r.message) || t("Nothing was changed.");

async function call(ctx, q) {
  try { return await ctx.actions.callWS(q); } catch (e) { return { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
}

/** Every scan's record, once a page, and again once a scan the page hasn't seen is listed (a new upload). */
async function fetchAll(ctx) {
  const s = st(ctx);
  if (s.loading) return;
  s.loading = true;
  const r = await call(ctx, { type: "padspan_ha/scan_history" });
  s.loading = false;
  s.scans = r && r.ok ? r.scans || {} : {};
  ctx.actions.renderRooms();
}

async function load(ctx) {
  const s = st(ctx);
  s.busy = true; ctx.actions.renderRooms();
  s.pv = (await call(ctx, { type: "padspan_ha/scan_rescan_preview", map_id: s.open })) || { ok: false };
  s.busy = false;
  ctx.actions.renderRooms();
}

async function act(ctx, kind, room) {
  const s = st(ctx);
  if (s.busy) return;
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  const r = await call(ctx, { type: `padspan_ha/scan_rescan_${kind}`, map_id: s.open, room });
  s.busy = false;
  if (!r || r.ok === false) { s.msg = refusedText(r); ctx.actions.renderRooms(); return; }
  if (kind === "take") s.msg = t("{room} now has the new scan's outline.", { room }) + " " + t("A backup from just before is in Manage → Data → Backup & Restore.");
  else if (kind === "undo") s.msg = r.left_as_is ? tn(r.left_as_is, "Put back as it was, but for 1 thing changed since, left as it is.", "Put back as it was, but for {n} things changed since, left as they are.") : t("Put back as it was.");
  else s.msg = "";
  if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
  s.scans = null;
  await load(ctx);
}

/** The new scan's picture with the older scan's walls over it (amber, dashed) and what changed (red: moved or gone;
 *  green: new), both lined up in the house's frame. */
export function drawing(ctx, map, pv) {
  const W = Number(map && map.image && map.image.width) || 1000, H = Number(map && map.image && map.image.height) || 1000;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("style", "width:100%;max-height:280px;background:#0b1410;border-radius:6px;display:block;margin:6px 0");
  svg.setAttribute("data-rescan", "drawing");
  const url = ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(map) : null;
  if (url) {
    const im = document.createElementNS(NS, "image");
    for (const [k, v] of [["href", url], ["x", 0], ["y", 0], ["width", W], ["height", H], ["preserveAspectRatio", "none"], ["opacity", "0.65"]]) im.setAttribute(k, String(v));
    svg.appendChild(im);
  }
  const line = (a, b, style, mark) => {
    const ln = document.createElementNS(NS, "line");
    for (const [k, v] of [["x1", a[0] * W], ["y1", a[1] * H], ["x2", b[0] * W], ["y2", b[1] * H]]) ln.setAttribute(k, Number(v).toFixed(1));
    ln.setAttribute("style", style + ";vector-effect:non-scaling-stroke");
    ln.setAttribute("data-rescan-line", mark);
    svg.appendChild(ln);
  };
  for (const q of (pv.drawing && pv.drawing.old) || []) line([q[0], q[1]], [q[2], q[3]], "stroke:#fbbf24;stroke-width:2;stroke-dasharray:6 4;opacity:0.9", "old");
  for (const c of (pv.drawing && pv.drawing.changes) || []) {
    const col = c.kind === "wall_new" || c.kind === "door_new" ? "#52b788" : "#ef4444";
    line(c.a, c.b, `stroke:${col};stroke-width:5;opacity:0.85`, c.kind);
  }
  return svg;
}

function changesText(ctx, pv) {
  const c = pv.counts || {}, ch = (pv.drawing && pv.drawing.changes) || [];
  const most = Math.max(0, ...ch.filter(x => x.kind === "wall_moved").map(x => Number(x.by_m) || 0));
  const parts = [];
  if (c.wall_moved) parts.push(tn(c.wall_moved, "1 wall moved ({d})", "{n} walls moved (up to {d})", { d: L(ctx, most) }));
  if (c.wall_new) parts.push(tn(c.wall_new, "1 wall only in the new scan", "{n} walls only in the new scan"));
  if (c.wall_gone) parts.push(tn(c.wall_gone, "1 wall only in the older scan", "{n} walls only in the older scan"));
  if (c.door_new) parts.push(tn(c.door_new, "1 new door or doorway", "{n} new doors or doorways"));
  if (c.door_gone) parts.push(tn(c.door_gone, "1 door or doorway gone", "{n} doors or doorways gone"));
  return parts.length ? t("What changed: {list}.", { list: parts.join(", ") }) : t("No wall or door changed by more than a scan's own error (5 cm).");
}

function roomBlock(ctx, r) {
  const { el } = ctx.helpers, s = st(ctx);
  const box = el("div", { "data-rescan-room": r.room, style: "margin:8px 0;padding:8px 10px;border:1px solid #1b3526;border-radius:6px" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#e2e8f0" }, r.room));
  if (r.can_take) {
    box.appendChild(P(ctx, t("Drawn {a} m², the new scan {b} m²; their outlines are up to {d} apart.", { a: r.area_drawn, b: r.area_new, d: L(ctx, r.gap_m) })));
  } else {
    box.appendChild(MUTED(ctx, r.why === "several" ? t("The new scan's outline here covers several rooms, so it can't be taken for one.")
      : t("The new scan has no outline of this room alone.")));
  }
  if (r.state === "taken" || r.state === "kept_drawn") {
    box.appendChild(P(ctx, r.state === "taken" ? t("Taken: the room has the new scan's outline.") : t("Kept as drawn."), "color:#52b788"));
    box.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "undo", r.room), { disabled: s.busy, attrs: { "data-rescan": "undo" } })]));
    return box;
  }
  box.appendChild(row(ctx, [
    btn(ctx, s.busy ? t("Working…") : t("Take the new outline"), () => { if (r.can_take && !s.busy) act(ctx, "take", r.room); },
      { primary: true, disabled: !r.can_take || s.busy, attrs: { "data-rescan": "take" } }),
    btn(ctx, t("Keep as drawn"), () => act(ctx, "keep", r.room), { disabled: s.busy, attrs: { "data-rescan": "keep" } })]));
  return box;
}

function card(ctx, map) {
  const { el } = ctx.helpers, s = st(ctx), pv = s.pv;
  const box = el("div", { "data-rescan": "card", style: "margin:6px 0;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("What changed since the last scan")));
  const close = btn(ctx, t("Close"), () => { Object.assign(s, { open: null, pv: null, msg: "" }); ctx.actions.renderRooms(); }, { attrs: { "data-rescan": "close" } });
  if (!pv) { box.appendChild(MUTED(ctx, t("Comparing the two scans…"))); return box; }
  if (pv.ok === false || !pv.rescan) { box.appendChild(P(ctx, pv.ok === false ? refusedText(pv) : t("This scan isn't a new scan of a room scanned before."), "color:#f59e0b")); box.appendChild(row(ctx, [close])); return box; }
  box.appendChild(drawing(ctx, map, pv));
  box.appendChild(MUTED(ctx, t("Dashed amber: the older scan's walls. Red: moved or gone. Green: new.")));
  const lu = pv.lined_up || {};
  if (pv.comparable === false) {
    box.appendChild(P(ctx, t("The older scan kept no walls to compare with (it was added before PadSpan kept them): only each room's drawn outline is compared."), "color:#f59e0b"));
  } else box.appendChild(P(ctx, lu.ok
    ? t("Lined up on the older scan's walls and doors: the new scan moves {d} and turns {a}° to sit on them. The house itself doesn't move.", { d: L(ctx, lu.moved_m), a: Math.abs(Number(lu.turn_deg) || 0).toFixed(1) })
    : t("The new scan couldn't be lined up on the older one's walls, so it is compared where it was placed. Check it lies on its room first."), lu.ok ? "" : "color:#f59e0b"));
  if (pv.comparable !== false) box.appendChild(P(ctx, changesText(ctx, pv)));
  for (const r of pv.rooms || []) box.appendChild(roomBlock(ctx, r));
  box.appendChild(MUTED(ctx, t("Nothing changes until you press. Receivers, calibration points and furniture stay where they are; a backup is taken first, and Undo takes it back.")));
  if (s.msg) box.appendChild(P(ctx, s.msg, "color:#fbbf24"));
  box.appendChild(row(ctx, [close]));
  return box;
}

/** The scan's lines on its Library row: its history, and for a new scan of a room scanned before, the comparison. */
export function line(ctx, map) {
  if (!allowed(ctx) || !map || map.kind !== "scan") return null;
  const s = st(ctx);
  if (!s.scans || !(map.id in s.scans)) {
    if (!s.loading && (!s.scans || !s.seen || !s.seen.has(map.id))) { (s.seen = s.seen || new Set()).add(map.id); fetchAll(ctx); }
    return null;
  }
  const { el } = ctx.helpers;
  const h = s.scans[map.id], here = s.open === map.id;
  const wrap = el("div", { "data-rescan": "line", style: "margin-top:4px" });
  const said = [];
  if (h.at) said.push(t("Added {day}", { day: day(h.at) }) + (h.file ? " · " + (FILES()[h.file] || h.file) : "") + (h.app ? " · " + h.app : ""));
  const made = (h.corrected || []).filter(c => c.state !== "not_last");
  if (made.length) said.push(t("corrected {plans}", { plans: made.map(c => `${c.plan} (${day(c.at)})`).join(", ") }));
  if (said.length) wrap.appendChild(el("div", { "data-rescan": "history", style: "font-size:11px;color:#64748b" }, said.join(" · ")));
  if (h.rescan_of) {
    const o = h.rescan_of;
    wrap.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:#94a3b8" }, [
      el("span", {}, o.at ? t("A new scan of {name} ({day}).", { name: o.name || "", day: day(o.at) }) : t("A new scan of {name}.", { name: o.name || "" })),
      btn(ctx, here ? t("Close") : t("See what changed"), () => {
        if (here) { Object.assign(s, { open: null, pv: null, msg: "" }); ctx.actions.renderRooms(); }
        else { Object.assign(s, { open: map.id, pv: null, msg: "" }); load(ctx); }
      }, { attrs: { "data-rescan": "open" } })]));
    if (here) wrap.appendChild(card(ctx, map));
  }
  return wrap.childNodes.length ? wrap : null;
}
