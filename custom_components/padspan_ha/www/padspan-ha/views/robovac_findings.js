// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Find mistakes: the robot vacuum's card for findings only (the owner,
// 2026-11-24: "the robovac card could also have a mistake finder. Since it can
// go anywhere, have it find where radios are placed incorrectly", "maybe
// opening a separate card for finding only"). Opened by the robovac card's
// Find mistakes; the same sheet.
//
// What it shows comes from padspan_ha/vacuum_findings (vacuum_findings.py):
// the room location runs' points already stored, no extra driving, its
// receivers being the Cleanup card's own list (cleanup.one_check). Each finding
// says which receiver and why its place is worth a look, in the Cleanup card's
// words, with a link to Mapping's placement of that receiver. Nothing here
// moves anything.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
const { SHEET: C } = await import(`./robovac_card.js${_shared}`)
  .catch(() => import(`./robovac_card.js${new URL(import.meta.url).search}`));
// The receivers' words are the Cleanup card's (one check, every card: cleanup.one_check): a question, never where it is.
const CU = await import(`./cleanup_card.js${_shared}`)
  .catch(() => import(`./cleanup_card.js${new URL(import.meta.url).search}`)).catch(() => null);

let _open = null;

/** Close the findings card, if one is open. */
export function closeFindings(){
  if (!_open) return;
  const o = _open;
  _open = null;
  if (typeof window !== "undefined" && window.removeEventListener) window.removeEventListener("keydown", o.esc);
  try { o.overlay.remove(); } catch (_) { /* gone with the page */ }
}

/** The address that opens Mapping's placement of one receiver (panel.js ?receiver=). */
export function placementLink(source){
  return `/padspan-ha?view=maps&tab=edit&receiver=${encodeURIComponent(String(source || ""))}`;
}

/** Open the findings card. api: the host's use api ({hass}); robot: the robot's id (none: robot 1). */
export function openFindings(api, robot){
  closeFindings();
  const hass = api && api.hass;
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const overlay = mk("div", C.overlay), sheet = mk("div", C.sheet);
  sheet.className = "ps-robovac-findings";
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("aria-label", t("Find mistakes"));
  overlay.appendChild(sheet);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) closeFindings(); });
  for (const ev of ["pointerdown", "pointerup", "wheel"]) sheet.addEventListener(ev, (e) => e.stopPropagation());
  const o = { overlay, sheet, esc: (e) => { if (e.key === "Escape") closeFindings(); } };
  _open = o;
  if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("keydown", o.esc);

  function draw(body){
    while (sheet.firstChild) sheet.removeChild(sheet.firstChild);
    const head = mk("div", C.head), x = mk("button", C.close, "✕");
    x.type = "button"; x.title = t("Close");
    x.addEventListener("click", (e) => { e.stopPropagation(); closeFindings(); });
    head.append(mk("div", C.title, t("Find mistakes")), x);
    sheet.appendChild(head);
    sheet.appendChild(mk("div", C.muted, t("Receivers whose place on the map is worth a look: two of PadSpan's three checks agree, or one is very strong. Nothing is moved here.")));
    for (const n of body) sheet.appendChild(n);
  }
  const room = (r) => (r && r.room) || t("no room");

  function render(r){
    const out = [];
    if (!r.points) {
      out.push(mk("div", `${C.muted};margin-top:10px`, t("No room location run has added points yet. Start one on the robovac's card first.")));
      return draw(out);
    }
    out.push(mk("div", `${C.muted};margin-top:4px`, tn(r.points, "From {n} robovac spot.", "From {n} robovac spots.")));
    for (const f of r.findings || []) {
      const box = mk("div", "margin-top:12px;padding:10px;border:1px solid rgba(251,191,36,.35);border-radius:10px");
      box.appendChild(mk("div", "font-weight:700;font-size:14px", f.name || f.source));
      if (f.kind === "other_floor") {
        box.appendChild(mk("div", C.warn, t("Placed on floor {placed}, yet it hears the robovac on floor {here} about as strongly as the receivers placed there ({strong} spots, up to {dbm} dBm). It may be on the wrong floor.",
          { placed: f.placed.floor_id, here: f.found.floor_id, strong: f.strong, dbm: f.strongest_dbm })));
        if (f.found.room) box.appendChild(mk("div", "font-size:12px", t("On that floor the readings put it in {room}.", { room: f.found.room })));
      } else {
        box.appendChild(mk("div", "font-size:12px", t("On the map it is in {placed}.", { placed: room(f.placed) })));
        if (CU) box.appendChild(mk("div", "font-size:12px", CU.receiverWords({ ...f, kind: "misplaced" })));
        box.appendChild(mk("div", C.muted, t("From {n} spots: the readings are {before} dB off where the map has it, {after} dB off there.",
          { n: f.spots, before: f.rms_before, after: f.rms_after })));
      }
      // Not on a wall (?kiosk=1): nothing there may lead away.
      if (!(api && api.kiosk)) {
        const a = mk("a", "display:inline-block;margin-top:6px;font-size:12px;color:#5eead4", t("Open its placement"));
        a.href = placementLink(f.source);
        box.appendChild(a);
      }
      out.push(box);
    }
    if (!(r.findings || []).length) {
      out.push(mk("div", "margin-top:10px;font-size:13px", (r.fine || []).length
        ? tn(r.fine.length, "No receiver looks misplaced: {n} checked.", "No receiver looks misplaced: {n} checked.")
        : t("No receiver was heard at enough spots to check yet.")));
    }
    const few = (r.thin || []).filter(x => x.why !== "around"), side = (r.thin || []).filter(x => x.why === "around");
    if (few.length) {
      out.push(mk("div", `${C.muted};margin-top:10px`, t("Not enough readings to judge: {names}", { names: few.map(x => `${x.name} (${x.spots})`).join(", ") })));
    }
    if (side.length) {
      out.push(mk("div", `${C.muted};margin-top:6px`, t("Not enough readings around it to judge: {names}", { names: side.map(x => x.name).join(", ") })));
    }
    draw(out);
  }

  draw([mk("div", `${C.muted};margin-top:10px`, t("Looking…"))]);
  document.body.appendChild(overlay);
  if (hass && hass.callWS) {
    // A robot other than robot 1 named (robot_fleet.py); robot 1's request as it always was.
    Promise.resolve(hass.callWS({ type: "padspan_ha/vacuum_findings", ...(robot && String(robot) !== "1" ? { robot: String(robot) } : {}) }))
      .then((r) => { if (_open === o) render(r || {}); })
      .catch((e) => { if (_open === o) draw([mk("div", C.warn, t("Could not read the findings: {why}", { why: String((e && e.message) || e) }))]); });
  }
  return o;
}
