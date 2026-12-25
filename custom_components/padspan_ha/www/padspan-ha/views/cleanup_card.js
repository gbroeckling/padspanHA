// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The Cleanup card (cleanup.py, ws_cleanup.py; the owner, 2026-12-11: "If one calibration the existed before comes up
// very bad 4 times add it to a list called cleanup, and add a button that allows a review of suspected bad points in
// old fabric", "This needs to be done on a seperate card and very carefully. Put safeguards in place", "Put that card
// in both locations"): the same card on the robot's card (robovac_card.js) and in Calibration (calibration.js), for an
// administrator. Its words are group robot2.
//
//   createCleanupCard(host)   {node, open()}: host {callWS(msg), toast(text, bad), ask(question, yes),
//                             errorText(e) (the host's words for a refusal)}
//
// Closed until "Review suspected bad points" is pressed (the list is worked out then, off Home Assistant's loop, and
// kept until something changes). First the receivers the background check names (radio first: a receiver spoiling
// old points is the receiver's fault, not theirs), then the points, a beacon's stay at one spot as one. Every change:
// one at a time, a confirm that says exactly what changes and what it does to live positions over the whole house and
// to the robot's own readings near it (worse said so), a second question for a point the owner placed by hand, a
// backup first (the server's), and an Undo below. A receiver here is a question, never a fact about where it is: only
// the person who hung it knows, so It's placed right comes first, and moving it asks whether it really is there.
// "What the robot found" names the same receivers in the same words (receiverWords) and opens this card.
// Below them, the LiDAR walks from the PadSpan iPhone app (lidar_walk.py; the owner, 2026-12-23: "shown and removable on
// the Cleanup card"): each walk one row, removed whole like a point, through the same preview, backup and Undo, and
// with no add-on, as its points are the owner's walk, not the robot's evidence.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));

const S = {
  card: "background:#0a150e;border:1px solid #1b3526;border-radius:10px;padding:10px 12px;margin-top:10px",
  h: "font-size:14px;font-weight:700;margin-bottom:4px",
  sub: "font-size:13px;font-weight:700;margin-top:10px",
  muted: "font-size:12px;color:#90a4ae",
  warn: "font-size:12px;color:#fbbf24",
  bad: "font-size:12px;color:#f87171;font-weight:600",
  row: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:6px",
  item: "border-top:1px solid #1b3526;padding:8px 0",
  btn: "background:#13251a;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:6px;padding:4px 10px;font-size:12px;cursor:pointer",
  primary: "background:#2d6a4f;color:#fff;border:1px solid #52b788;border-radius:6px;padding:4px 10px;font-size:12px;cursor:pointer",
  danger: "background:#7f1d1d;color:#fff;border:1px solid #dc2626;border-radius:6px;padding:4px 10px;font-size:12px;cursor:pointer",
  confirm: "background:#0d1f14;border:1px solid #2d5a3d;border-radius:8px;padding:8px;margin-top:6px",
};
const day = (v) => {
  const d = typeof v === "number" ? new Date(v * 1000) : new Date(v);
  return isNaN(d) ? "" : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
};
/** A pinned beacon's point without PadSpan's own mark: the row says whose it is. */
const plain = (label) => String(label || "").replace(/^\[auto\]\s*/, "");
const num = (v) => (typeof v === "number" && isFinite(v) ? Math.round(v * 100) / 100 : 0);
const SENDER = { owner: () => t("placed by you"), auto: () => t("a pinned beacon's"), robot: () => t("the robovac's"),
  lidar: () => t("from a LiDAR walk") };
const KIND = {
  misplaced: (r) => r.found
    ? t("Worth a look: its signal fits better {m} m from where the map has it. That is a guess from signal strength, not where it is.", { m: num(r.found.distance_m ?? Math.hypot((r.found.x_m || 0) - ((r.placed || {}).x_m || 0), (r.found.y_m || 0) - ((r.placed || {}).y_m || 0))) })
    : t("Worth a look: its signal doesn't fit where the map has it."),
  changed: (r) => (r.since && r.since.after && r.since.before)
    ? t("Seems moved, swapped or re-powered between {after} and {before}: the points taken before then no longer match it.", { after: day(r.since.after), before: day(r.since.before) })
    : t("Seems moved, swapped or re-powered since the points near it were taken."),
};
const TESTS = { fits: () => t("where its signal fits"), pauses: () => t("the robovac's pauses"), changed: () => t("a change since calibration") };

/** What the check says of a receiver ({kind, placed, found, since}), on every card that names it. */
export const receiverWords = (r) => (KIND[r.kind] || (() => String(r.kind || "")))(r);

/** Two dots and the line between: where a receiver is placed and where its signal fits (numbers only). */
function showMap(r){
  const p = r.placed || {}, f = r.found || {};
  if (typeof p.x_m !== "number" || typeof f.x_m !== "number") return null;
  const xs = [p.x_m, f.x_m], ys = [p.y_m, f.y_m], pad = 1.5;
  const x0 = Math.min(...xs) - pad, y0 = Math.min(...ys) - pad, w = Math.max(...xs) - x0 + pad, h = Math.max(...ys) - y0 + pad;
  const s = Math.max(w, h), r0 = s / 30;
  const svg = `<svg viewBox="${num(x0)} ${num(y0)} ${num(s)} ${num(s)}" width="180" height="180" role="img" aria-hidden="true">`
    + `<rect x="${num(x0)}" y="${num(y0)}" width="${num(s)}" height="${num(s)}" fill="#08110c"/>`
    + `<line x1="${num(p.x_m)}" y1="${num(p.y_m)}" x2="${num(f.x_m)}" y2="${num(f.y_m)}" stroke="#90a4ae" stroke-width="${num(r0 / 2)}" stroke-dasharray="${num(r0)}"/>`
    + `<circle cx="${num(p.x_m)}" cy="${num(p.y_m)}" r="${num(r0 * 1.6)}" fill="#f87171"/>`
    + `<circle cx="${num(f.x_m)}" cy="${num(f.y_m)}" r="${num(r0 * 1.6)}" fill="#52b788"/></svg>`;
  const box = document.createElement("div");
  box.style.cssText = "display:flex;gap:10px;align-items:center;margin-top:6px";
  const pic = document.createElement("div");
  pic.innerHTML = svg;
  const key = document.createElement("div");
  key.style.cssText = S.muted;
  key.textContent = t("Red: where the map has it. Green: where its signal fits better, a guess.");
  box.append(pic, key);
  return box;
}

export function createCleanupCard(host){
  const st = { open: false, busy: false, data: null, failed: false, pending: null };
  const node = document.createElement("div");
  node.style.cssText = S.card;
  node.setAttribute("data-cleanup", "card");
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const button = (text, style, fn, key) => {
    const b = mk("button", style, text);
    b.type = "button";
    if (key) b.setAttribute("data-cleanup", key);
    b.addEventListener("click", async (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      if (st.busy) return;
      st.busy = true;
      try { await fn(); } catch (err) { host.toast(host.errorText ? host.errorText(err) : t("That did not work. Try again."), true); }
      finally { st.busy = false; draw(); }
    });
    return b;
  };
  const call = (type, data) => host.callWS({ type: `padspan_ha/${type}`, ...(data || {}) });

  async function load(force){
    try { st.data = await call("cleanup_get", force ? { force: true } : {}); st.failed = false; }
    catch (e) { st.failed = true; throw e; }
  }

  async function confirmPoint(p, action){
    const pv = await call("cleanup_preview", { point: p.id, action });
    st.pending = { kind: "point", id: p.id, action, pv };
  }

  /** What live positions would do with the change, by PadSpan's own test over the whole house (fabric_judge.py). */
  const liveLine = (lv) => lv && lv.n
    ? t("Live positions: {b} of {n} test spots in the right room now, {a} with this change.", { n: lv.n, b: lv.before, a: lv.after }) : "";

  function radioConfirm(box, r){
    const pv = st.pending.pv;
    const c = mk("div", S.confirm);
    c.setAttribute("data-cleanup", "confirm");
    c.appendChild(mk("div", "font-size:12px;font-weight:600", t("Does {name} really hang there? Move it only if you know it does: signals alone can be wrong. The map is backed up first, and you can undo it below.", { name: r.name || r.source })));
    if (liveLine(pv.live)) c.appendChild(mk("div", S.muted, liveLine(pv.live)));
    if (pv.worse) c.appendChild(mk("div", S.bad, t("This change makes PadSpan's positions worse. You can still apply it.")));
    const row = mk("div", S.row);
    row.append(button(t("Move it"), S.primary, async () => {
      await call("cleanup_radio_act", { source: r.source, action: "move" });
      st.pending = null;
      host.toast(t("Done. Undo is below."));
      await load(false);
    }, "apply"), button(t("Cancel"), S.btn, async () => { st.pending = null; }, "cancel"));
    c.appendChild(row);
    box.appendChild(c);
  }

  function pointConfirm(box, p){
    const pend = st.pending, pv = pend.pv;
    const c = mk("div", S.confirm);
    c.setAttribute("data-cleanup", "confirm");
    const what = pend.action === "delete" ? tn(pv.n || 1, "This point is deleted from calibration.", "These {n} points are deleted from calibration.")
      : pend.action === "less" ? t("Its weight goes from {a} to {b}: it counts less in positioning.", { a: num((pv.point || {}).weight ?? 1), b: num(pv.weight_to) })
      : t("It moves to where the robovac's readings say it belongs ({m} m).", { m: num(Math.hypot((pv.to || {}).x_m - pv.point.x_m, (pv.to || {}).y_m - pv.point.y_m)) });
    c.appendChild(mk("div", "font-size:12px;font-weight:600", what));
    if (liveLine(pv.live)) c.appendChild(mk("div", S.muted, liveLine(pv.live)));
    c.appendChild(mk("div", S.muted, pv.checked
      ? t("Fingerprints: of the robovac's {n} readings near it, {b} are matched within 1.5 m now, and {a} with this change.", { n: pv.checked, b: pv.before.right, a: pv.after.right })
      : t("No robovac readings near it to check this change against.")));
    if (pv.worse) c.appendChild(mk("div", S.bad, t("This change makes PadSpan's positions worse. You can still apply it.")));
    if (pv.owner) c.appendChild(mk("div", S.warn, t("You placed this point by hand.")));
    c.appendChild(mk("div", S.muted, t("Calibration is backed up first, and you can undo it below.")));
    const row = mk("div", S.row);
    row.append(button(t("Apply"), pend.action === "delete" ? S.danger : S.primary, async () => {
      if (pv.owner && !(await host.ask(t("Change a point you placed by hand? It is backed up first and can be undone."), t("Change it")))) return;
      await call("cleanup_act", { point: p.id, action: pend.action });
      st.pending = null;
      host.toast(t("Done. Undo is below."));
      await load(false);
    }, "apply"), button(t("Cancel"), S.btn, async () => { st.pending = null; }, "cancel"));
    c.appendChild(row);
    box.appendChild(c);
  }

  function radioItem(r){
    const box = mk("div", S.item);
    box.setAttribute("data-cleanup", "radio-" + r.source);
    box.appendChild(mk("div", "font-size:13px;font-weight:600", r.name || r.source));
    box.appendChild(mk("div", "font-size:12px", receiverWords(r)));
    box.appendChild(mk("div", S.muted, t("Found by: {tests}.", { tests: (r.agree || []).map(k => (TESTS[k] || (() => k))()).join(", ") })
      + ((r.agree || []).length === 1 ? " " + t("One check alone, and a very strong one.") : "")
      + (r.explains ? " " + tn(r.explains, "It explains {n} strike against your points.", "It explains {n} strikes against your points.") : "")));
    if (st.pending && st.pending.kind === "map" && st.pending.id === r.source) {
      const m = showMap(r);
      if (m) box.appendChild(m);
    }
    const row = mk("div", S.row);
    row.appendChild(button(t("It's placed right"), S.primary, async () => {
      await call("cleanup_radio_act", { source: r.source, action: "right" });
      await load(false);
    }, "radio-right"));
    if (r.found && typeof r.found.x_m === "number") row.appendChild(button(t("Show me"), S.btn, async () => {
      st.pending = st.pending && st.pending.kind === "map" && st.pending.id === r.source ? null : { kind: "map", id: r.source };
    }, "radio-show"));
    if (r.since && r.since.before) row.appendChild(button(t("Ignore its readings from before {date}", { date: day(r.since.before) }), S.btn, async () => {
      if (!(await host.ask(t("Set {name}'s readings in points taken before {date} aside? Nothing is deleted: they are kept, and Undo below puts them back.", { name: r.name || r.source, date: day(r.since.before) }), t("Set aside")))) return;
      await call("cleanup_radio_act", { source: r.source, action: "aside" });
      host.toast(t("Done. Undo is below."));
      await load(false);
    }, "radio-aside"));
    if (r.found && typeof r.found.x_m === "number") row.appendChild(button(t("It really is there: move it"), S.btn, async () => {
      st.pending = { kind: "radio", id: r.source, pv: await call("cleanup_preview", { source: r.source, action: "move" }) };
    }, "radio-move"));
    box.appendChild(row);
    if (st.pending && st.pending.kind === "radio" && st.pending.id === r.source) radioConfirm(box, r);
    return box;
  }

  function pointItem(p){
    const box = mk("div", S.item);
    box.setAttribute("data-cleanup", "point-" + p.id);
    box.appendChild(mk("div", "font-size:13px;font-weight:600", plain(p.label) || t("Unnamed point")));
    box.appendChild(mk("div", S.muted, [p.room, day(p.collected_at), (SENDER[p.sender] || (() => ""))(),
      (p.ids || []).length > 1 ? tn(p.ids.length, "{n} point from this spot", "{n} points from this spot") : ""].filter(Boolean).join(" · ")));
    box.appendChild(mk("div", "font-size:12px", p.other_floor
      ? tn(p.strikes, "The robovac's readings on another floor matched it better than the points where it stood, {n} time.", "The robovac's readings on another floor matched it better than the points where they stood, {n} times.")
      : tn(p.strikes, "The robovac's readings {m} m away matched it better than the points where it stood, {n} time.", "The robovac's readings {m} m away matched it better than the points where they stood, {n} times.", { m: num(p.away_m) })));
    const row = mk("div", S.row);
    row.append(
      button(t("Keep it"), S.btn, async () => { await call("cleanup_act", { point: p.id, action: "keep" }); await load(false); }, "keep"),
      button(t("Count it less"), S.btn, () => confirmPoint(p, "less"), "less"));
    if (p.to) row.appendChild(button(t("Move it"), S.btn, () => confirmPoint(p, "move"), "move"));
    row.appendChild(button(t("Delete it"), S.btn, () => confirmPoint(p, "delete"), "delete"));
    box.appendChild(row);
    if (st.pending && st.pending.kind === "point" && st.pending.id === p.id) pointConfirm(box, p);
    return box;
  }

  /** A LiDAR walk: its rooms, its day and how many points it left; Remove it goes through the point's preview and confirm. */
  function walkItem(w){
    const box = mk("div", S.item);
    box.setAttribute("data-cleanup", "walk-" + w.id);
    box.appendChild(mk("div", "font-size:13px;font-weight:600", (w.rooms || []).join(", ") || t("Outside the drawn rooms")));
    box.appendChild(mk("div", S.muted, [day(w.collected_at), tn(w.n || 0, "{n} point", "{n} points")].filter(Boolean).join(" · ")));
    const row = mk("div", S.row);
    row.appendChild(button(t("Remove it"), S.btn, () => confirmPoint(w, "delete"), "walk-delete"));
    box.appendChild(row);
    if (st.pending && st.pending.kind === "point" && st.pending.id === w.id) pointConfirm(box, w);
    return box;
  }

  function draw(){
    while (node.firstChild) node.removeChild(node.firstChild);
    node.appendChild(mk("div", S.h, t("Cleanup")));
    if (!st.open) {
      node.appendChild(mk("div", S.muted, t("Points in your older calibration that the robovac's readings keep contradicting, and receivers whose place on the map is worth a look. Nothing changes unless you choose it.")));
      node.appendChild(button(t("Review suspected bad points"), S.primary, async () => { st.open = true; await load(false); }, "open"));
      return;
    }
    const d = st.data;
    if (!d) { node.appendChild(mk("div", S.muted, st.failed ? t("The list could not be worked out. Try again.") : t("Working out the list…"))); return; }
    const radios = d.radios || [], points = d.points || [];
    if (!radios.length && !points.length) node.appendChild(mk("div", S.muted, t("Nothing suspected: no point has been contradicted by the robovac's readings 4 times, and no receiver's place is in doubt.")));
    if (radios.length) {
      node.appendChild(mk("div", S.sub, t("Receivers")));
      node.appendChild(mk("div", S.muted, t("Checked first: a receiver that moved makes good points near it look wrong. One is listed only when two of three checks agree, or one is very strong. You know where it hangs; PadSpan doesn't.")));
      radios.forEach(r => node.appendChild(radioItem(r)));
    }
    if (points.length) {
      node.appendChild(mk("div", S.sub, t("Suspected bad points")));
      points.forEach(p => node.appendChild(pointItem(p)));
    }
    const walks = d.walks || [];
    if (walks.length) {
      node.appendChild(mk("div", S.sub, t("LiDAR walks")));
      node.appendChild(mk("div", S.muted, t("Points from the PadSpan app's walks, each where the phone was. Remove a walk if it went wrong.")));
      walks.forEach(w => node.appendChild(walkItem(w)));
    }
    const undo = (d.undo || []).filter(u => !u.done);
    if (undo.length) {
      node.appendChild(mk("div", S.sub, t("Your changes")));
      for (const u of undo) {
        const row = mk("div", S.row);
        row.setAttribute("data-cleanup", "undo-" + u.id);
        const what = u.walk ? (u.label ? t("LiDAR walk: {rooms}", { rooms: u.label }) : t("LiDAR walk")) : (plain(u.label) || u.source || "");
        row.append(mk("span", "font-size:12px", `${day(u.at)} · ${what} · ${({ less: t("counted less"), move: t("moved"), delete: t("deleted"), aside: t("older readings set aside"), keep: t("kept as it is"), right: t("said to be placed right") }[u.action] || u.action)}`),
          button(t("Undo"), S.btn, async () => { await call("cleanup_undo", { undo: u.id }); host.toast(t("Put back.")); await load(false); }, "undo"));
        node.appendChild(row);
      }
    }
    node.appendChild(mk("div", S.muted, t("Each change is backed up first and can be undone here. Points are listed after the robovac's readings contradict them 4 times.")));
    const row = mk("div", S.row);
    row.append(button(t("Check again"), S.btn, () => load(true), "again"), button(t("Close"), S.btn, async () => { st.open = false; st.pending = null; }, "close"));
    node.appendChild(row);
  }

  draw();
  return { node, open: async () => { st.open = true; await load(false); draw(); } };
}
