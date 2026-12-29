// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A room scan's history and its place (scan_history.py; research "House mapping hard cases", build 11 and decision D;
// the owner, 2026-12-21: "every lidar scan of the same place will have a different set of details, make sure they build
// on each other"). On each scan's row in Mapping → Library: one quiet line, when it came and from what, and the plans
// corrected from it. A scan of a place scanned before (a room, an open area, a floor) says so; opened, the place's card
// draws what its scans know together over this scan, lists each scan with what it added (one capture exported twice
// counted once; one that wouldn't line up left out, and why), says how this scan is lined up (moved and turned by how
// much), says the lofts they show together, lists the changes a later scan shows (a wall moved, furniture or stairs found
// elsewhere) for the owner to take or keep and those answered (to ask again), lets a scan be left out (or put back), and
// for each room offers Take the new outline (the outline its scans show together; a backup first; Undo; a turn past a
// placement's own error asked first) or Keep as drawn. Take sends back the room's token the card was shown with, and the
// server refuses ("changed") when it would now take something else; the card then shows the place again. A scan of the
// place whose plan was deleted is listed as history only: part of nothing (scan_history.in_force). Nothing in the house
// moves on its own. Nothing for a non-admin, in Sample or on a wall screen. Its words are the "lineup" group's.
// Since December 27, 2026 the place's scans are one model (scan_history.places_now): the card says how many captures (scanning
// sessions) its files come from, the details two scans or more saw and those one scan was unsure of (drawn lighter), a
// part standing outside every drawn room, and the place over the rooms it covers: "Re-placed over …" with Undo (done
// by itself once after the update, or at an upload that makes it cover more rooms, only where every scan of it stands
// where its upload put it for certain), or, for a place with a scan lined up by hand or one whose upload PadSpan can't
// tell, the suggestion and its press, every scan of the place that lines up moving together (and both, where a later scan makes a
// place re-placed before cover more); each sends back the token the card was shown (`shown`), as Take does. A place
// over several rooms offers each room its own part of the outline to Take (never a room its scans saw too little of).
// A scan's row opens the card for that too, a place of one scan included.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
const { t, tn } = await import(`./i18n.js${V}`);

const NS = "http://www.w3.org/2000/svg";
const st = (ctx) => ctx.state._scanHistory || (ctx.state._scanHistory = { scans: null, loading: false, open: null, pv: null, busy: false, msg: "", askTurn: null });
const allowed = (ctx) => ctx.state.dataMode === "live" && !ctx.state.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false);
const L = (ctx, m) => PM.shortLengthText(m, PM.feetOn(ctx));
const day = (at) => (at ? String(at).slice(0, 10) : "");
const FILES = () => ({ json: t("RoomPlan JSON"), usdz: t("USDZ"), dxf: t("DXF"), easy_floorplan: t("Easy Floorplan"), floorplanner: t("Floorplanner"),
  spatial_context: t("Spatial Context") });
const WHY = () => ({ backup_failed: t("The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."),
  failed: t("The outline couldn't be taken, so what was written was put back."), decided: t("This room was already answered: Undo it first."),
  no_outline: t("This scan has no outline of that room alone to take."), not_rescan: t("This scan isn't a new scan of a room scanned before."),
  not_placed: t("Measure or line up the scan first, so it can be compared with the older one."), no_record: t("That room scan isn't there any more."),
  nothing: t("There is nothing to undo for this room."),
  changed: t("What the card showed has changed since. Look at it again, then press again. Nothing was changed."),
  not_lined_up: t("This scan couldn't be lined up on the walls already known, so its outline isn't taken."),
  not_saved: t("The room scans' records couldn't be saved, so nothing was changed. Check Home Assistant's storage and try again."),
  old_page: t("This page is from before PadSpan was updated. Reload the page, then press again. Nothing was changed.") });
// The place over the rooms it covers: its own words for a refusal (scan_history.replace_press, replace_undo).
const REPLACE_WHY = () => ({ nothing: t("This scan's place stands over the rooms it covers: there is nothing to re-place."),
  moved_since: t("A scan of this place was moved since it was re-placed, so Undo would put it somewhere else. Nothing was changed."),
  failed: t("The scan couldn't be re-placed, so what was written was put back."),
  undo_failed: t("The re-place couldn't be undone, so every scan of it was laid back where the re-place had put it. Nothing was changed.") });
const refusedText = (r, own = {}) => (r && (own[r.code] || WHY()[r.code])) || (r && r.message) || t("Nothing was changed.");
// RoomPlan's own names for a room's kind (its sections), as the card says where a part outside the drawn rooms is.
const LABELS = () => ({ livingRoom: t("living room"), bedroom: t("bedroom"), bathroom: t("bathroom"), kitchen: t("kitchen"), diningRoom: t("dining room") });
const labelWord = (l) => LABELS()[l] || String(l || "").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
/** Room names said as a list: "Living Room", "Living Room and Kitchen", "Hall, Living Room and Kitchen". */
const andList = (names) => (names.length < 2 ? String(names[0] || "") : t("{list} and {last}", { list: names.slice(0, -1).join(", "), last: names[names.length - 1] }));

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

async function act(ctx, kind, room, extra = {}) {
  const s = st(ctx);
  if (s.busy) return;
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  const type = kind === "drop" ? "padspan_ha/scan_place_drop" : kind === "change" ? "padspan_ha/scan_place_change"
    : kind === "replace" ? "padspan_ha/scan_place_replace" : kind === "replace_undo" ? "padspan_ha/scan_place_replace_undo" : `padspan_ha/scan_rescan_${kind}`;
  const own = kind === "replace" || kind === "replace_undo" ? REPLACE_WHY() : {};
  const r = await call(ctx, { type, map_id: s.open, ...(room ? { room } : {}), ...extra });
  s.busy = false;
  s.askTurn = null;
  if (r && r.needs === "accept_turn") {
    s.askTurn = room; s.askDeg = r.turn_deg;            // "Take it, turned" goes ahead only on this turn (scan_history.take)
    s.msg = t("Lining this scan up turns its plan by {deg}°. Check the drawing, then take it again to go ahead.", { deg: Math.round(Math.abs(r.turn_deg || 0)) });
    ctx.actions.renderRooms(); return;
  }
  if (r && r.ok === false && r.code === "changed") { s.msg = refusedText(r); await load(ctx); return; }   // shown again as it is now
  if (!r || r.ok === false) { s.msg = refusedText(r, own); ctx.actions.renderRooms(); return; }
  if (kind === "take") s.msg = t("{room} now has the outline its scans show together.", { room }) + " " + t("A backup from just before is in Manage → Data → Backup & Restore.");
  else if (kind === "replace") s.msg = t("Placed over {rooms}.", { rooms: andList(r.rooms || []) }) + " " + t("A backup from just before is in Manage → Data → Backup & Restore.");
  else if (kind === "replace_undo") s.msg = t("Put back where it stood before.");
  else if (kind === "undo") s.msg = r.left_as_is ? tn(r.left_as_is, "Put back as it was, but for 1 thing changed since, left as it is.", "Put back as it was, but for {n} things changed since, left as they are.") : t("Put back as it was.");
  else s.msg = "";
  if (kind === "take" || kind === "undo" || kind === "replace" || kind === "replace_undo") {
    if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
    if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
  }
  s.scans = null;
  await load(ctx);
}

/** This scan's picture with what the place's scans know together over it (green) and the changes a later scan shows
 *  (amber: where it was; red: where the later scan has it). */
export function drawing(ctx, map, pv) {
  const W = Number(map && map.image && map.image.width) || 1000, H = Number(map && map.image && map.image.height) || 1000;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("style", "width:100%;max-height:280px;background:#0b1410;border-radius:6px;display:block;margin:6px 0");
  svg.setAttribute("data-rescan", "drawing");
  const url = ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(map) : null;
  if (url) {
    const im = document.createElementNS(NS, "image");
    for (const [k, v] of [["href", url], ["x", 0], ["y", 0], ["width", W], ["height", H], ["preserveAspectRatio", "none"], ["opacity", "0.5"]]) im.setAttribute(k, String(v));
    svg.appendChild(im);
  }
  const line = (a, b, style, mark) => {
    const ln = document.createElementNS(NS, "line");
    for (const [k, v] of [["x1", a[0] * W], ["y1", a[1] * H], ["x2", b[0] * W], ["y2", b[1] * H]]) ln.setAttribute(k, Number(v).toFixed(1));
    ln.setAttribute("style", style + ";vector-effect:non-scaling-stroke");
    ln.setAttribute("data-rescan-line", mark);
    svg.appendChild(ln);
  };
  for (const q of (pv.drawing && pv.drawing.walls) || []) line([q[0], q[1]], [q[2], q[3]], "stroke:#52b788;stroke-width:2;opacity:0.9", "known");
  for (const c of pv.changes || []) {
    line(c.a, c.b, "stroke:#fbbf24;stroke-width:4;stroke-dasharray:6 4", c.kind + ":was");
    if (c.to) line(c.to[0], c.to[1], "stroke:#ef4444;stroke-width:4", c.kind);
  }
  return svg;
}

// What a scan added or confirmed, by kind (scan_history.build_place), in the panel's language.
const KINDS = () => ({ walls: (n) => tn(n, "1 wall", "{n} walls"), tops: (n) => tn(n, "1 wall's top", "{n} walls' tops"),
  openings: (n) => tn(n, "1 door or window", "{n} doors and windows"), doors: (n) => tn(n, "1 door's height", "{n} doors' heights"),
  furniture: (n) => tn(n, "1 piece of furniture", "{n} pieces of furniture"), stairs: (n) => tn(n, "1 flight of stairs", "{n} flights of stairs"),
  floors: (n) => tn(n, "1 floor surface", "{n} floor surfaces"), labels: (n) => tn(n, "1 room label", "{n} room labels") });
const kindList = (o) => Object.entries(o || {}).filter(([k, n]) => KINDS()[k] && n > 0).map(([k, n]) => KINDS()[k](n)).join(", ");

function scanRow(ctx, pv, x) {
  const { el } = ctx.helpers, s = st(ctx);
  const box = el("div", { "data-place-scan": x.id, style: "margin:6px 0;padding:6px 8px;border:1px solid #1b3526;border-radius:6px;font-size:12px;color:#cbd5e1" });
  const head = [x.name || "", day(x.at), x.file ? (FILES()[x.file] || x.file) : "", x.app || ""].filter(Boolean).join(" · ");
  box.appendChild(el("div", { style: "font-weight:600;color:#e2e8f0" }, head + (x.id === pv.this ? " " + t("(this scan)") : "")));
  if (x.gone) {                                          // its plan deleted: history, part of nothing, nothing to press
    box.appendChild(MUTED(ctx, t("Its plan was deleted: listed here as history only. What it saw is no longer part of the place.")));
    return box;
  }
  const twin = (pv.scans || []).find(y => y.id === x.same_capture_as);
  if (x.dropped) box.appendChild(MUTED(ctx, t("Left out: what it saw is not in the place.")));
  else if (x.left_out === "apart") box.appendChild(MUTED(ctx, t("Left out: it shares no walls with the place's other scans, so what it saw is not in the place.")));
  else if (x.left_out) box.appendChild(MUTED(ctx, t("Left out: it couldn't be lined up on the walls already known, so what it saw is not in the place. Line it up by hand and it is tried again.")));
  else if (twin) box.appendChild(MUTED(ctx, t("The same capture as {name}, exported again: counted once.", { name: twin.name || "" })));
  else {
    const added = kindList(x.added), confirmed = kindList(x.confirmed);
    box.appendChild(MUTED(ctx, (added ? t("Added: {list}.", { list: added }) : t("Added nothing new.")) + (confirmed ? " " + t("Confirmed: {list}.", { list: confirmed }) : "")));
  }
  box.appendChild(row(ctx, [btn(ctx, x.dropped ? t("Put it back") : t("Leave it out"), () => act(ctx, "drop", null, { scan: x.id, drop: !x.dropped }),
    { disabled: s.busy, attrs: { "data-place": x.dropped ? "restore" : "drop" } })]));
  return box;
}

function changeBlock(ctx, c) {
  const { el } = ctx.helpers, s = st(ctx);
  const box = el("div", { "data-place-change": c.key, style: "margin:6px 0;padding:6px 8px;border:1px solid #f59e0b;border-radius:6px;font-size:12px;color:#e2e8f0" });
  const furniture = c.kind === "furniture_moved";
  box.appendChild(el("div", {}, c.kind === "wall_moved" ? t("A wall stands {d} from where the scans before had it.", { d: L(ctx, c.by_m) })
    : c.kind === "stairs_moved" ? t("The stairs are somewhere else in a later scan.") : t("A piece of furniture is somewhere else in a later scan.")));
  box.appendChild(MUTED(ctx, furniture ? t("Furniture moves: once you've seen it, the later scan's place is the one kept.")
    : t("Walls and stairs need you: take the later scan's, or keep what the place had.")));
  box.appendChild(row(ctx, [
    btn(ctx, furniture ? t("Seen: use where it is now") : t("Take the later scan's"), () => act(ctx, "change", null, { key: c.key, answer: "accept" }),
      { primary: true, disabled: s.busy, attrs: { "data-place": "accept" } }),
    btn(ctx, t("Keep what it had"), () => act(ctx, "change", null, { key: c.key, answer: "keep" }), { disabled: s.busy, attrs: { "data-place": "keep" } })]));
  return box;
}

/** A change answered before: what was said, and Ask again. */
function answeredBlock(ctx, c) {
  const { el } = ctx.helpers, s = st(ctx);
  const what = c.kind === "wall_moved" ? t("A wall {d} from where the scans before had it.", { d: L(ctx, c.by_m) })
    : c.kind === "stairs_moved" ? t("The stairs somewhere else in a later scan.") : t("A piece of furniture somewhere else in a later scan.");
  const box = el("div", { "data-place-answered": c.key, style: "margin:4px 0;padding:4px 8px;border:1px solid #1b3526;border-radius:6px;font-size:12px;color:#94a3b8" });
  box.appendChild(el("div", {}, what + " " + (c.answer === "accepted" ? t("Answered: the later scan's taken.") : t("Answered: kept what it had."))));
  box.appendChild(row(ctx, [btn(ctx, t("Ask again"), () => act(ctx, "change", null, { key: c.key, answer: "ask" }), { disabled: s.busy, attrs: { "data-place": "ask" } })]));
  return box;
}

/** The place over the rooms it covers (scan_history.replace_plan): re-placed, with Undo; suggested, with its press; or
 *  both, where a later scan makes a place re-placed before cover more (its Undo stays). A place standing on a scan the
 *  owner lined up by hand (fit.onto) is offered its other scans laid on that one instead. Each press sends back the
 *  token the card was shown. */
function replaceBlock(ctx, pv) {
  const rp = pv.replace, s = st(ctx);
  const offer = !!rp && ["suggest", "auto"].includes(rp.state);
  if (!rp || !(rp.undo || offer)) return null;
  const { el } = ctx.helpers;
  const box = el("div", { "data-place-replace": offer ? rp.state : "replaced", style: "margin:6px 0;padding:6px 8px;border:1px solid #1a4228;border-radius:6px" });
  if (rp.undo) {
    const done = offer ? el("div", { "data-place-replace": "replaced", style: "margin-bottom:6px" }) : box;
    const live = (rp.ledger || []).filter(e => !e.undone), last = live[live.length - 1] || {};
    done.appendChild(P(ctx, last.onto ? (last.onto_by === "owner" ? t("Lined up on the scan you placed by hand.") : t("Laid on the scan this place stands on."))
      : t("Re-placed over {rooms}.", { rooms: andList(last.rooms_after || rp.placed_on || []) }), "color:#52b788"));
    done.appendChild(MUTED(ctx, last.onto ? t("This place's other scans that line up on it were laid on it, after a backup; one that doesn't stayed where it is. Receivers, calibration points and room outlines stayed where they are.")
      : t("Every scan of this place that lines up moved together, after a backup; one that doesn't stayed where it is. Receivers, calibration points and room outlines stayed where they are.")));
    done.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "replace_undo", null, { shown: rp.undo.shown || "" }),
      { disabled: s.busy, attrs: { "data-place": "replace-undo" } })]));
    if (!offer) return box;
    box.appendChild(done);
  }
  const rooms = (rp.fit && rp.fit.rooms) || [], n = rooms.length;
  if (rp.fit && rp.fit.onto) {
    box.appendChild(P(ctx, rp.fit.onto_by === "owner" ? t("This place stands on the scan you lined up by hand. Lay its other scans on it?")
      : t("Lay this place's other scans on the scan it stands on?")));
    if (Math.abs(rp.fit.turn_deg || 0) >= 4) box.appendChild(MUTED(ctx, t("A scan of it turns {deg}° to line up.", { deg: Math.round(Math.abs(rp.fit.turn_deg)) })));
    box.appendChild(MUTED(ctx, t("Each scan that lines up on it is laid on it; one that doesn't stays where it is until you line it up. A backup is taken first, and Undo puts it back. Receivers, calibration points and room outlines stay where they are.")));
  } else {
    box.appendChild(P(ctx, n === 2 ? t("This scan covers {rooms}. Place it over both?", { rooms: andList(rooms) })
      : tn(n, "This scan covers {rooms}. Place it there?", "This scan covers {rooms}. Place it over all {n}?", { rooms: andList(rooms) })));
    box.appendChild(MUTED(ctx, t("Every scan of this place that lines up moves together; one that doesn't stays where it is until you line it up. A backup is taken first, and Undo puts it back. Receivers, calibration points and room outlines stay where they are.")));
  }
  box.appendChild(row(ctx, [btn(ctx, s.busy ? t("Working…") : t("Place it"), () => act(ctx, "replace", null, { shown: rp.shown || "" }),
    { primary: true, disabled: s.busy, attrs: { "data-place": "replace" } })]));
  return box;
}

/** What the place's scans say together: its captures and files, the details two scans or more saw, those one scan was
 *  unsure of, pieces seen through an opening beyond the scanned room, and a part outside every drawn room. */
function togetherBlock(ctx, pv) {
  const c = pv.counts || {}, out = pv.outside || {}, box = ctx.helpers.el("div", { "data-place": "together", style: "margin:4px 0" });
  if (c.files > c.captures) box.appendChild(MUTED(ctx, t("{files} scan files from {captures} captures (scanning sessions): each capture counted once.", { files: c.files, captures: c.captures })));
  box.appendChild(MUTED(ctx, c.seen_by_2 ? tn(c.seen_by_2, "1 detail seen by two scans or more: placed where they agree.", "{n} details seen by two scans or more: placed where they agree.")
    : t("Each detail seen by one capture so far.")));
  if (c.unsure) box.appendChild(MUTED(ctx, tn(c.unsure, "1 detail seen by one scan only, which was unsure of it: drawn lighter.", "{n} details seen by one scan only, which was unsure of them: drawn lighter.")));
  if (c.beyond) box.appendChild(MUTED(ctx, tn(c.beyond, "1 piece of furniture seen through an opening, beyond the scanned room: drawn lighter.",
    "{n} pieces of furniture seen through an opening, beyond the scanned room: drawn lighter.")));
  // A place of one capture whose walls don't lie on the plan where it stands (scan_history.build_place's off_plan).
  if (pv.off_plan) box.appendChild(P(ctx, t("This scan's walls don't lie on the plan's rooms where it stands, so it is drawn lighter and nothing moves by itself. Line it up, and it counts again."), "color:#fbbf24"));
  const n = (out.walls || 0) + (out.openings || 0) + (out.objects || 0);
  if (n) {
    const labels = (out.labels || []).map(labelWord);
    box.appendChild(P(ctx, (labels.length ? t("Part of this place, where the scan says {labels}, is outside the rooms drawn on the plan.", { labels: andList(labels) })
      : t("Part of this place is outside the rooms drawn on the plan.")) + " " + t("Its walls and furniture there are drawn lighter. Draw that room, or check where the scan stands."), "color:#fbbf24"));
  }
  return box;
}

/** How this scan lies on what the place knew: moved and turned by how much, and whether Take asks first. */
function linedUp(ctx, pv) {
  const lu = pv.lined_up || {};
  if (lu.left_out || !lu.ok || !(lu.moved_m >= 0.01)) return null;
  const box = ctx.helpers.el("div", { "data-rescan": "lined", style: "margin:4px 0" });
  box.appendChild(P(ctx, t("Lined up on the walls already known: moved {d} and turned {deg}°.", { d: L(ctx, lu.shift_m || 0), deg: Math.round(Math.abs(lu.turn_deg || 0) * 10) / 10 })));
  if (lu.ask) box.appendChild(P(ctx, t("That turns its plan more than a placement is ever off: Take asks before it turns it. Check the drawing first.")
    + " " + (lu.flip ? (lu.door ? t("A door confirms which way round it goes.") : t("Nothing confirms which way round it goes: a door would.")) : ""), "color:#fbbf24"));
  return box;
}

function roomBlock(ctx, r) {
  const { el } = ctx.helpers, s = st(ctx);
  const box = el("div", { "data-rescan-room": r.room, style: "margin:8px 0;padding:8px 10px;border:1px solid #1b3526;border-radius:6px" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#e2e8f0" }, r.room));
  if (r.can_take) {
    box.appendChild(P(ctx, t("Drawn {a} m², the scans together {b} m²; their outlines are up to {d} apart.", { a: r.area_drawn, b: r.area_new, d: L(ctx, r.gap_m) })));
  } else {
    box.appendChild(MUTED(ctx, r.why === "part" ? t("The scans saw too little of this room to offer its outline.")
      : r.why === "not_lined_up" ? t("This scan couldn't be lined up on the walls already known, so its outline isn't taken.")
      : t("The new scan has no outline of this room alone.")));
  }
  if (r.state === "taken" || r.state === "kept_drawn") {
    box.appendChild(P(ctx, r.state === "taken" ? t("Taken: the room has the outline its scans show together.") : t("Kept as drawn."), "color:#52b788"));
    box.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "undo", r.room), { disabled: s.busy, attrs: { "data-rescan": "undo" } })]));
    return box;
  }
  const asked = s.askTurn === r.room;
  box.appendChild(row(ctx, [
    btn(ctx, s.busy ? t("Working…") : asked ? t("Take it, turned") : t("Take the new outline"),
      () => { if (r.can_take && !s.busy) act(ctx, "take", r.room, { shown: r.shown || "", ...(asked ? { accept_turn: true, turn_deg: s.askDeg } : {}) }); },
      { primary: true, disabled: !r.can_take || s.busy, attrs: { "data-rescan": asked ? "take-turned" : "take" } }),
    btn(ctx, t("Keep as drawn"), () => act(ctx, "keep", r.room), { disabled: s.busy, attrs: { "data-rescan": "keep" } })]));
  return box;
}

function card(ctx, map) {
  const { el } = ctx.helpers, s = st(ctx), pv = s.pv;
  const box = el("div", { "data-rescan": "card", style: "margin:6px 0;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("This place's scans, built on one another")));
  const close = btn(ctx, t("Close"), () => { Object.assign(s, { open: null, pv: null, msg: "", askTurn: null }); ctx.actions.renderRooms(); }, { attrs: { "data-rescan": "close" } });
  if (!pv) { box.appendChild(MUTED(ctx, t("Comparing the two scans…"))); return box; }
  const rb = pv.ok !== false ? replaceBlock(ctx, pv) : null;
  if (pv.ok === false || !pv.rescan) {                 // a place of one scan: only its place over the rooms it covers
    if (rb) { box.appendChild(rb); box.appendChild(togetherBlock(ctx, pv)); }
    else box.appendChild(P(ctx, pv.ok === false ? refusedText(pv) : t("This scan isn't a new scan of a room scanned before."), "color:#f59e0b"));
    if (s.msg) box.appendChild(P(ctx, s.msg, "color:#fbbf24"));
    box.appendChild(row(ctx, [close])); return box;
  }
  if (rb) box.appendChild(rb);
  box.appendChild(drawing(ctx, map, pv));
  box.appendChild(MUTED(ctx, t("Green: the walls the scans know together. Amber: where a wall or a piece was; red: where a later scan has it.")));
  const k = pv.known || {};
  const known = [["walls", "walls"], ["openings", "openings"], ["objects", "furniture"], ["floors", "floors"], ["sections", "labels"]]
    .filter(([a]) => k[a] && k[a].n).map(([a, b]) => KINDS()[b](k[a].n)).join(", ");
  if (known) box.appendChild(P(ctx, t("Known together: {list}.", { list: known }) + (pv.tops ? " " + tn(pv.tops, "1 wall's top slopes or steps.", "{n} walls' tops slope or step.") : "")));
  box.appendChild(togetherBlock(ctx, pv));
  const lu = linedUp(ctx, pv);
  if (lu) box.appendChild(lu);
  if (pv.lofts && pv.lofts.n) box.appendChild(P(ctx, tn(pv.lofts.n, "Together the scans show a loft: Review the lofts on the latest scan's row.", "Together the scans show {n} lofts: Review the lofts on the latest scan's row."), "color:#52b788"));
  for (const x of pv.scans || []) box.appendChild(scanRow(ctx, pv, x));
  if ((pv.changes || []).length) {
    box.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#fbbf24;margin-top:8px" }, tn(pv.changes.length, "1 change to look at", "{n} changes to look at")));
    for (const c of pv.changes) box.appendChild(changeBlock(ctx, c));
  }
  if ((pv.answered || []).length) {
    box.appendChild(el("div", { style: "font-weight:700;font-size:12px;color:#94a3b8;margin-top:8px" }, tn(pv.answered.length, "1 change answered", "{n} changes answered")));
    for (const c of pv.answered) box.appendChild(answeredBlock(ctx, c));
  }
  for (const r of pv.rooms || []) box.appendChild(roomBlock(ctx, r));
  if ((pv.rooms || []).some(r => r.can_take)) {
    box.appendChild(MUTED(ctx, t("Take gives a room the outline of all its scans together, the older ones too: where a room really got smaller, Leave out the older scan first.")
      + " " + t("A wall or a piece of furniture taken away, with nothing new beside it, isn't listed as a change.")));
  }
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
  const rp = h.replace && ["replaced", "suggest", "auto"].includes(h.replace.state) ? h.replace : null;
  if ((h.rescan_of && (h.place_scans == null || h.place_scans > 1)) || rp) {   // its place has another scan on the house, or a re-place to say
    const o = h.rescan_of;
    const words = h.rescan_of && (h.place_scans == null || h.place_scans > 1)
      ? (o.at ? t("A new scan of {name} ({day}).", { name: o.name || "", day: day(o.at) }) : t("A new scan of {name}.", { name: o.name || "" })) : "";
    const said = !rp ? "" : rp.state === "replaced" ? t("Re-placed over {rooms}.", { rooms: andList(rp.rooms || []) }) : t("It covers {rooms}: see the place.", { rooms: andList(rp.rooms || []) });
    wrap.appendChild(el("div", { "data-rescan-replace": rp ? rp.state : "", style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:#94a3b8" }, [
      el("span", {}, [words, said].filter(Boolean).join(" ")),
      btn(ctx, here ? t("Close") : t("See the place"), () => {
        if (here) { Object.assign(s, { open: null, pv: null, msg: "", askTurn: null }); ctx.actions.renderRooms(); }
        else { Object.assign(s, { open: map.id, pv: null, msg: "", askTurn: null }); load(ctx); }
      }, { attrs: { "data-rescan": "open" } })]));
    if (here) wrap.appendChild(card(ctx, map));
  }
  return wrap.childNodes.length ? wrap : null;
}
