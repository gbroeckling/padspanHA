// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Stairs a room scan shows (scan_stairs.py; research "House mapping hard cases", build 8). A RoomPlan scan names a
// staircase as one of its objects; each is kept on the scan's record, and on its row in Mapping → Library one line says
// so. Opened, the card draws each flight over the scan and says where it would go: Keep puts it in the 3D house as
// stairs (a backup first, on the floor it leaves going up; a flight whose foot is on a landing is said to start from
// it, that far up), Not stairs sets it aside, Undo takes either back. Keep waits
// for the scan to be lined up, for Live Aboard to be on, and for PadSpan Pro or Advanced map creation, and says which.
// Nothing for a scan with no stairs, for a non-admin, in Sample or on a wall screen. Its words are the "lineup" group's.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
const { t, tn } = await import(`./i18n.js${V}`);
// The scan's picture with shapes over it: the lofts card's own drawing (each shape's outline, state and number).
const LOFTS = await import(`./scan_lofts.js${V}`).catch(() => null);

const st = (ctx) => ctx.state._scanStairs || (ctx.state._scanStairs = { open: null, pv: null, busy: false, msg: "" });
const allowed = (ctx) => ctx.state.dataMode === "live" && !ctx.state.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false);
const stairsOf = (m) => (m && m.kind === "scan" && m.scan && Array.isArray(m.scan.stairs) ? m.scan.stairs.filter(x => x && Array.isArray(x.outline)) : []);
const height = (ctx, m) => (PM.feetOn(ctx) ? PM.feetText(m) : `${Number(m).toFixed(2)} m`);

// Why Keep can't happen yet, or didn't (scan_stairs.py _WHY and Refused), in the panel's language.
const WHY = () => ({ not_lined_up: t("Line the scan up with its plan first, so the stairs land where they are in the house."),
  no_floor: t("No floor of the house is where these stairs lead."),
  off: t("Live Aboard is off: turn it on in Settings, Features to keep stairs in the 3D house."),
  not_allowed: t("Keeping a scan's stairs in the 3D house needs PadSpan Pro or Advanced map creation."),
  already: t("These stairs are already in the 3D house."),
  backup_failed: t("The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."),
  failed: t("The stairs couldn't be kept, so what was written was put back."), decided: t("These stairs were already kept or set aside: Undo it first."),
  not_scan: t("That room scan isn't there any more."), no_stairs: t("Those stairs aren't in this scan."), nothing: t("There is nothing to undo for these stairs."),
  save_failed: t("The room scan's record couldn't be saved, so it still says what it said before. Check Home Assistant's storage and try again."),
  same_place: t("Another scan of this place shows these stairs too: answer them on that scan's card.") });
// A flight whose foot is on a landing (the upper flight of a dog-leg, stairs from a split level's landing): how far up.
const landing = (ctx, x) => (x && x.landing_m > 0 ? t("They start from a landing about {h} above {floor}.", { h: height(ctx, x.landing_m), floor: x.floor }) : "");
const refusedText = (r) => (r && WHY()[r.code]) || (r && r.message) || t("Nothing was changed.");

async function call(ctx, q) {
  try { return await ctx.actions.callWS(q); } catch (e) { return { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
}

async function load(ctx) {
  const s = st(ctx);
  s.busy = true; ctx.actions.renderRooms();
  s.pv = (await call(ctx, { type: "padspan_ha/scan_stairs_preview", map_id: s.open })) || { ok: false };
  s.busy = false;
  ctx.actions.renderRooms();
}

/** Keep, Not stairs or Undo for flight `n`: sent, said, the card again. */
async function act(ctx, kind, n) {
  const s = st(ctx);
  if (s.busy) return;
  s.busy = true; s.msg = ""; ctx.actions.renderRooms();
  const r = await call(ctx, { type: `padspan_ha/scan_stairs_${kind}`, map_id: s.open, stairs: n });
  s.busy = false;
  if (!r || r.ok === false) { s.msg = refusedText(r); ctx.actions.renderRooms(); return; }
  if (kind === "keep") {
    s.msg = (r.to_floor ? t("Kept: stairs on {floor}, up to {to}.", { floor: r.floor, to: r.to_floor }) : t("Kept: stairs on {floor}.", { floor: r.floor }))
      + (r.landing_m ? " " + landing(ctx, r) : "") + " " + t("Check which end is the bottom in Live Aboard's Furnish, and turn them if not.")
      + " " + t("A backup from just before is in Manage → Data → Backup & Restore.");
  } else if (kind === "undo") {
    s.msg = r.left_as_is ? t("The stairs were changed since, so they were left as they are.") : t("Put back as it was.");
  } else s.msg = "";
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
  await load(ctx);
}

function flightBlock(ctx, f, info) {
  const { el } = ctx.helpers, s = st(ctx);
  const box = el("div", { "data-stairs-row": String(f.n), style: "margin:8px 0;padding:8px 10px;border:1px solid #1b3526;border-radius:6px" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#e2e8f0" }, t("Stairs {n}", { n: f.n })));
  box.appendChild(P(ctx, t("They rise about {h}. Check it with a tape.", { h: height(ctx, f.rise_m) })));
  const state = (info && info.state) || f.state || "open";
  if (state === "kept") {
    box.appendChild(P(ctx, info && info.floor ? t("Kept: stairs on {floor}.", { floor: info.floor }) : t("Kept."), "color:#52b788"));
    box.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "undo", f.n), { disabled: s.busy, attrs: { "data-stairs": "undo" } })]));
    return box;
  }
  if (state === "not_stairs") {
    box.appendChild(MUTED(ctx, t("Set aside: not stairs.")));
    box.appendChild(row(ctx, [btn(ctx, t("Undo"), () => act(ctx, "undo", f.n), { disabled: s.busy, attrs: { "data-stairs": "undo" } })]));
    return box;
  }
  if (info && info.same) {                               // one flight a place: another scan of it offers these (scan_stairs.preview)
    box.appendChild(MUTED(ctx, t("The same stairs as in {name}: Keep or set them aside on that scan's row.", { name: info.same.name || t("another scan") })));
    return box;
  }
  const why = info && info.why;
  if (info && info.floor) {
    box.appendChild(P(ctx, info.to_floor ? t("Keep puts them on {floor}, leading up to {to}.", { floor: info.floor, to: info.to_floor })
      : t("Keep puts them on {floor}.", { floor: info.floor })));
    if (info.landing_m) box.appendChild(P(ctx, landing(ctx, info)));
  }
  if (why) box.appendChild(P(ctx, WHY()[why] || why, "color:#f59e0b"));
  if (info && info.already) box.appendChild(MUTED(ctx, WHY().already));
  const ready = !!info && !why && !info.already && !s.busy;
  box.appendChild(row(ctx, [
    btn(ctx, s.busy ? t("Working…") : t("Keep"), () => { if (ready) act(ctx, "keep", f.n); }, { primary: true, disabled: !ready, attrs: { "data-stairs": "keep" } }),
    btn(ctx, t("Not stairs"), () => act(ctx, "not", f.n), { disabled: s.busy, attrs: { "data-stairs": "not" } })]));
  return box;
}

function card(ctx, map) {
  const { el } = ctx.helpers, s = st(ctx), pv = s.pv, flights = stairsOf(map);
  const box = el("div", { "data-stairs": "card", style: "margin:6px 0;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("Stairs in this scan")));
  const close = btn(ctx, t("Close"), () => { Object.assign(s, { open: null, pv: null, msg: "" }); ctx.actions.renderRooms(); }, { attrs: { "data-stairs": "close" } });
  if (!pv) { box.appendChild(MUTED(ctx, t("Reading the scan…"))); return box; }
  if (pv.ok === false) { box.appendChild(P(ctx, refusedText(pv), "color:#f59e0b")); box.appendChild(row(ctx, [close])); return box; }
  // Drawn as the lofts are: amber asked, green kept, grey set aside.
  if (LOFTS && LOFTS.drawing) box.appendChild(LOFTS.drawing(ctx, map, flights.map(f => ({ n: f.n, outline: f.outline, edges: [], state: f.state === "not_stairs" ? "not_a_loft" : f.state }))));
  box.appendChild(MUTED(ctx, t("A scan says where stairs stand, not which end is the bottom: check that once they are kept.")));
  const info = new Map((pv.stairs || []).map(x => [x.n, x]));
  for (const f of flights) box.appendChild(flightBlock(ctx, f, info.get(f.n)));
  box.appendChild(MUTED(ctx, t("Nothing changes until you press Keep. A backup is taken first, and Undo takes back what Keep wrote.")));
  if (s.msg) box.appendChild(P(ctx, s.msg, "color:#fbbf24"));
  box.appendChild(row(ctx, [close]));
  return box;
}

/** The scan's line on its Library row, for a scan with stairs; opened, the card under it. null where there is none. */
export function line(ctx, map) {
  if (!allowed(ctx)) return null;
  const flights = stairsOf(map);
  if (!flights.length) return null;
  const { el } = ctx.helpers, s = st(ctx), here = s.open === map.id;
  const asked = flights.filter(f => (f.state || "open") === "open").length;
  const wrap = el("div", { "data-stairs": "line", style: "margin-top:4px" });
  wrap.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:#94a3b8" }, [
    el("span", {}, asked ? tn(flights.length, "This scan shows stairs.", "This scan shows {n} flights of stairs.") : t("Stairs in this scan: each one answered.")),
    btn(ctx, here ? t("Close") : t("Review the stairs"), () => {
      if (here) { Object.assign(s, { open: null, pv: null, msg: "" }); ctx.actions.renderRooms(); }
      else { Object.assign(s, { open: map.id, pv: null, msg: "" }); load(ctx); }
    }, { attrs: { "data-stairs": "open" } })]));
  if (here) wrap.appendChild(card(ctx, map));
  return wrap;
}
