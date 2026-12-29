// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Lofts a room scan shows (scan_lofts.py; the owner's ask, 2026-12-21: "identifying the two lofts in that space ...
// build that intelligence"). A scan whose heights show a raised level (a railing, a raised floor, walls standing on it,
// walls lower under it than beside it) keeps what was found on its record; on its row in Mapping → Library one line
// says so, and opened, the card draws each loft over the scan with its open edges (solid where a railing was seen) and
// says its height, to check with a tape. Keep puts it in the house (the server's: a backup first, its room on the floor
// at its height, its open edges as Open (Loft) signal walls, the room below's full height); Not a loft sets it aside;
// Undo takes either back. Keep waits for the scan to be lined up with its plan, and for a floor at the loft's height,
// and says so plainly. Nothing for a scan with no loft, for a non-admin, in Sample or on a wall screen.
// Its words are the "lineup" group's (scripts/i18n_coverage.py), with the scan's other cards.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
const { t, tn } = await import(`./i18n.js${V}`);

const NS = "http://www.w3.org/2000/svg";
const st = (ctx) => ctx.state._scanLofts || (ctx.state._scanLofts = { open: null, pv: null, busy: false, msg: "", names: {} });
const allowed = (ctx) => ctx.state.dataMode === "live" && !ctx.state.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false);
// A loft kept before its picture was cut, turned or extended has no places on it any more (maps_store._scan_stale): shown
// for its Undo, not drawn.
const loftsOf = (m) => (m && m.kind === "scan" && m.scan && Array.isArray(m.scan.lofts)
  ? m.scan.lofts.filter(l => l && (Array.isArray(l.outline) || l.state === "kept")) : []);
const height = (ctx, m) => (PM.feetOn(ctx) ? PM.feetText(m) : `${Number(m).toFixed(2)} m`);

// The scan's own names for its rooms (roomplan_import._label_words), in the panel's language.
const LABELS = () => ({ "Living room": t("Living room"), "Kitchen": t("Kitchen"), "Bedroom": t("Bedroom"), "Bathroom": t("Bathroom"),
  "Dining room": t("Dining room") });
// What the finder saw (loft_finder.EVIDENCE).
const EVIDENCE = () => ({ raised_floor: t("its floor"), railing: t("a railing"), raised_wall: t("walls standing on it"), raised_door: t("a door up there"),
  furniture: t("furniture on it"), stairs: t("stairs up to it"), wall_heights: t("walls lower under it than beside it") });
// Why Keep didn't happen (scan_lofts.py Refused), in the panel's language; the server's sentence for anything else.
const REFUSED = () => ({ not_lined_up: t("Line the scan up with its plan first, so the loft lands where it is in the house."),
  no_floor: t("No floor of the house is at this loft's height."), name_taken: t("There is already a room with that name. Pick another."),
  backup_failed: t("The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."),
  failed: t("The loft couldn't be kept, so what was written was put back."), decided: t("This loft was already kept or set aside: Undo it first."),
  not_scan: t("That room scan isn't there any more."), no_loft: t("That loft isn't in this scan."), nothing: t("There is nothing to undo for this loft."),
  name_empty: t("Give the loft's room a name."),
  same_place: t("Another scan of this place shows this loft too: answer it on that scan's card.") });
const refusedText = (r) => (r && REFUSED()[r.code]) || (r && r.message) || t("Nothing was changed.");
/** The name offered for a loft's room, in the panel's language (the server makes it unlike every room's). */
const baseName = (lf) => (lf.over ? t("{room} loft", { room: LABELS()[lf.over] || lf.over }) : t("Loft"));

async function call(ctx, q) {
  try { return await ctx.actions.callWS(q); } catch (e) { return { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
}

async function load(ctx) {
  const s = st(ctx);
  s.busy = true; ctx.actions.renderRooms();
  const bases = Object.fromEntries(loftsOf(s.map).filter(l => (l.state || "open") === "open").map(l => [String(l.n), baseName(l)]));
  const r = await call(ctx, { type: "padspan_ha/scan_lofts_preview", map_id: s.open, bases });
  s.busy = false; s.pv = r || { ok: false };
  ctx.actions.renderRooms();
}

async function refreshHouse(ctx) {
  if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
}

/** Keep, Not a loft or Undo for loft `n`: sent, said, the house read again, the card again. */
async function act(ctx, kind, n) {
  const s = st(ctx);
  if (s.busy) return;
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  const q = { type: `padspan_ha/scan_lofts_${kind}`, map_id: s.open, loft: n };
  const shown = ((s.pv && s.pv.lofts) || []).find(x => x.n === n);
  if (kind === "keep" && shown && !shown.existing) q.name = s.names[n] !== undefined ? s.names[n] : shown.room;   // the name shown, always
  const r = await call(ctx, q);
  s.busy = false;
  if (!r || r.ok === false) { s.msg = refusedText(r); ctx.actions.renderRooms(); return; }
  if (kind === "keep") {
    s.msg = (r.made ? t("Kept: the room {room} on {floor}.", { room: r.room, floor: r.floor }) : t("Kept: {room} on {floor}, already drawn there.", { room: r.room, floor: r.floor }))
      + " " + tn(r.edges, "1 open edge added.", "{n} open edges added.")
      + (r.rises && r.rises.length ? " " + tn(r.rises.length, "{rooms} now rises to {h}.", "{rooms} now rise to {h}.", { rooms: r.rises.join(", "), h: height(ctx, r.rises_m) }) : "")
      + " " + t("A backup from just before is in Manage → Data → Backup & Restore.");
  } else if (kind === "undo") {
    s.msg = r.left_as_is ? tn(r.left_as_is, "Put back as it was, but for 1 thing changed since, left as it is.", "Put back as it was, but for {n} things changed since, left as they are.")
      : t("Put back as it was.");
  } else s.msg = "";
  delete s.names[n];
  await refreshHouse(ctx);
  await load(ctx);
}

/** The scan's picture with each loft drawn over it: amber while asked, green kept, grey set aside; its open edges
 *  solid where a railing was seen, dashed where none was; its number in it. */
export function drawing(ctx, map, lofts) {
  const W = Number(map && map.image && map.image.width) || 1000, H = Number(map && map.image && map.image.height) || 1000;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("style", "width:100%;max-height:260px;background:#0b1410;border-radius:6px;display:block;margin:6px 0");
  svg.setAttribute("data-lofts", "drawing");
  const url = ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(map) : null;
  if (url) {
    const im = document.createElementNS(NS, "image");
    for (const [k, v] of [["href", url], ["x", 0], ["y", 0], ["width", W], ["height", H], ["preserveAspectRatio", "none"], ["opacity", "0.6"]]) im.setAttribute(k, String(v));
    svg.appendChild(im);
  }
  const xy = (p) => [(Number(p[0]) * W).toFixed(1), (Number(p[1]) * H).toFixed(1)];
  for (const lf of lofts.filter(l => Array.isArray(l.outline) && l.outline.length >= 3)) {
    const col = lf.state === "kept" ? "#52b788" : lf.state === "not_a_loft" ? "#64748b" : "#fbbf24";
    const poly = document.createElementNS(NS, "polygon");
    poly.setAttribute("points", lf.outline.map(p => xy(p).join(",")).join(" "));
    poly.setAttribute("style", `fill:${col};fill-opacity:0.22;stroke:${col};stroke-width:1.5;vector-effect:non-scaling-stroke`);
    poly.setAttribute("data-loft", String(lf.n));
    svg.appendChild(poly);
    for (const e of lf.edges || []) {
      const ln = document.createElementNS(NS, "line"), [x1, y1] = xy(e.a), [x2, y2] = xy(e.b);
      for (const [k, v] of [["x1", x1], ["y1", y1], ["x2", x2], ["y2", y2]]) ln.setAttribute(k, v);
      ln.setAttribute("style", `stroke:${col};stroke-width:4;vector-effect:non-scaling-stroke${e.railing_seen ? "" : ";stroke-dasharray:8 6"}`);
      ln.setAttribute("data-edge", e.railing_seen ? "railing" : "open");
      svg.appendChild(ln);
    }
    const c = lf.outline.reduce((a, p) => [a[0] + p[0] / lf.outline.length, a[1] + p[1] / lf.outline.length], [0, 0]);
    const tx = document.createElementNS(NS, "text"), [cx, cy] = xy(c);
    for (const [k, v] of [["x", cx], ["y", cy], ["text-anchor", "middle"], ["dominant-baseline", "middle"], ["fill", "#e2e8f0"],
      ["font-size", String(Math.round(Math.min(W, H) / 12))], ["font-weight", "700"]]) tx.setAttribute(k, v);
    tx.textContent = String(lf.n);
    svg.appendChild(tx);
  }
  return svg;
}

/** One loft's block: what it is, what was seen, and Keep / Not a loft, or what was done and its Undo. */
function loftBlock(ctx, lf, info, pv) {
  const { el } = ctx.helpers, s = st(ctx);
  const box = el("div", { "data-loft-row": String(lf.n), style: "margin:8px 0;padding:8px 10px;border:1px solid #1b3526;border-radius:6px" });
  const over = lf.over ? (LABELS()[lf.over] || lf.over) : null;
  box.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#e2e8f0" },
    over ? t("Loft {n}, over the {room}", { n: lf.n, room: over }) : t("Loft {n}", { n: lf.n })));
  box.appendChild(P(ctx, t("Its floor is about {h} above the floor below. Check it with a tape.", { h: height(ctx, lf.floor_m) })));
  const ev = EVIDENCE(), seen = (lf.evidence || []).map(w => ev[w]).filter(Boolean);
  if (seen.length) box.appendChild(MUTED(ctx, t("Seen: {what}.", { what: seen.join(", ") })));
  box.appendChild(MUTED(ctx, lf.confidence === "high" ? t("Its own floor was scanned: the outline is that floor.")
    : t("Its outline is the room cut along its railings: check it.")));
  const edges = (lf.edges || []).length, railed = (lf.edges || []).filter(e => e.railing_seen).length;
  if (edges) box.appendChild(MUTED(ctx, t("Open edges: {n}. A railing was seen along {r} of them.", { n: edges, r: railed })));
  const state = (info && info.state) || lf.state || "open";
  if (state === "kept") {
    const k = (info && info.kept) || {};
    box.appendChild(P(ctx, t("Kept: {room} on {floor}.", { room: k.room || "", floor: k.floor || "" }), "color:#52b788"));
    box.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "undo", lf.n), { disabled: s.busy, attrs: { "data-lofts": "undo" } })]));
    return box;
  }
  if (state === "not_a_loft") {
    box.appendChild(MUTED(ctx, t("Set aside: not a loft.")));
    box.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "undo", lf.n), { disabled: s.busy, attrs: { "data-lofts": "undo" } })]));
    return box;
  }
  if (info && info.same) {                               // one loft a place: another scan of it offers this one (scan_lofts.preview)
    box.appendChild(MUTED(ctx, t("The same loft as in {name}: Keep it or set it aside on that scan's row.", { name: info.same.name || t("another scan") })));
    return box;
  }
  const why = info && info.why;
  if (why === "no_floor") {
    const a = info.above;
    box.appendChild(P(ctx, (a ? t("No floor of the house is at this height: {floor} is {h} above this scan's floor.", { floor: a.floor, h: height(ctx, a.height_m) }) + " "
      : t("No floor of the house is at this height.") + " ")
      + t("If the loft is a level of its own, add it as a floor in Home Assistant and give it this height as its Base elevation in Floor Heights (Mapping → Line up floors); then Keep puts it there."),
    "color:#f59e0b"));
    box.appendChild(el("a", { href: "/config/areas/dashboard", target: "_top", style: "font-size:12px;color:#52b788", "data-lofts": "ha-floors" },
      t("Home Assistant's areas and floors")));
  } else if (!why && info) {
    if (info.existing) box.appendChild(P(ctx, t("Keep marks it on {floor}, where it is already drawn: {room}.", { floor: info.floor, room: info.room })));
    else {
      box.appendChild(P(ctx, t("Keep puts it on {floor} as a room named:", { floor: info.floor })));
      const inp = el("input", { type: "text", value: s.names[lf.n] ?? info.room ?? "", maxlength: "60", "data-lofts": "name",
        style: "font-size:12px;padding:4px 6px;min-width:180px" });
      inp.value = s.names[lf.n] ?? info.room ?? "";
      inp.addEventListener("input", () => {
        const was = !!String(s.names[lf.n] ?? info.room ?? "").trim();
        s.names[lf.n] = inp.value;
        if (was !== !!inp.value.trim()) ctx.actions.renderRooms();      // Keep waits for a name
      });
      box.appendChild(inp);
    }
    if (edges) box.appendChild(MUTED(ctx, t("Its open edges become Open (Loft) signal walls, with a railing where one was seen.")));
    const rs = pv && pv.rises;
    if (rs && rs.rooms && rs.rooms.length) {
      box.appendChild(MUTED(ctx, tn(rs.rooms.length, "The room below gets its full height, {h} (Rises to): {rooms}.", "The rooms below get their full height, {h} (Rises to): {rooms}.",
        { rooms: rs.rooms.join(", "), h: height(ctx, rs.to_m) })));
    }
  }
  const named = !info || info.existing || !!String(s.names[lf.n] ?? info.room ?? "").trim();
  const ready = !why && !!info && !s.busy && named;
  box.appendChild(row(ctx, [
    btn(ctx, s.busy ? t("Working…") : t("Keep"), () => { if (ready) act(ctx, "keep", lf.n); }, { primary: true, disabled: !ready, attrs: { "data-lofts": "keep" } }),
    btn(ctx, t("Not a loft"), () => act(ctx, "not", lf.n), { disabled: s.busy, attrs: { "data-lofts": "not" } })]));
  return box;
}

function card(ctx, map) {
  const { el } = ctx.helpers, s = st(ctx), pv = s.pv, lofts = loftsOf(map);
  const box = el("div", { "data-lofts": "card", style: "margin:6px 0;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("Lofts in this scan")));
  const close = btn(ctx, t("Close"), () => { Object.assign(s, { open: null, pv: null, msg: "", names: {} }); ctx.actions.renderRooms(); }, { attrs: { "data-lofts": "close" } });
  if (!pv) { box.appendChild(MUTED(ctx, t("Reading the scan…"))); return box; }
  if (pv.ok === false) { box.appendChild(P(ctx, refusedText(pv), "color:#f59e0b")); box.appendChild(row(ctx, [close])); return box; }
  box.appendChild(drawing(ctx, map, lofts));
  box.appendChild(MUTED(ctx, t("Solid edges: a railing was seen there. Dashed: open, no railing seen.")));
  if (!pv.lined_up) {
    box.appendChild(P(ctx, t("Line the scan up with its plan first, so each loft lands where it is in the house: Check the plan's size on this row, then line it up by hand. Keep is ready once it is."), "color:#f59e0b"));
  }
  const info = new Map((pv.lofts || []).map(x => [x.n, x]));
  for (const lf of lofts) box.appendChild(loftBlock(ctx, lf, info.get(lf.n), pv));
  box.appendChild(MUTED(ctx, t("Nothing changes until you press Keep. A backup is taken first, and Undo takes back what Keep wrote.")));
  if (s.msg) box.appendChild(P(ctx, s.msg, "color:#fbbf24"));
  box.appendChild(row(ctx, [close]));
  return box;
}

/** The scan's line on its Library row, for a scan with lofts; opened, the card under it. null where there is none. */
export function line(ctx, map) {
  if (!allowed(ctx)) return null;
  const lofts = loftsOf(map);
  if (!lofts.length) return null;
  const { el } = ctx.helpers, s = st(ctx), here = s.open === map.id;
  const asked = lofts.filter(l => (l.state || "open") === "open").length;
  const wrap = el("div", { "data-lofts": "line", style: "margin-top:4px" });
  wrap.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:#94a3b8" }, [
    el("span", {}, asked ? tn(lofts.length, "This scan shows a loft.", "This scan shows {n} lofts.") : t("Lofts in this scan: each one answered.")),
    btn(ctx, here ? t("Close") : t("Review the lofts"), () => {
      if (here) { Object.assign(s, { open: null, pv: null, msg: "", names: {} }); ctx.actions.renderRooms(); }
      else { Object.assign(s, { open: map.id, map, pv: null, msg: "", names: {} }); load(ctx); }
    }, { attrs: { "data-lofts": "open" } })]));
  if (here) { s.map = map; wrap.appendChild(card(ctx, map)); }
  return wrap;
}
