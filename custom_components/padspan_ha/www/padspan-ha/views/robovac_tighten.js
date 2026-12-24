// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// "Tighten PadSpan's guesses": the Beacon improvement program's tightening on
// the robovac card (robot_tighten.py, robot_beacon_tighten.py). Its words are
// group robot.
//
// The owner, 2026-11-29: the robot's readings feed corrections into
// positioning: the room's floor decided on its own, and corrections room by
// room from the robot's stops; off by default, with Undo; his calibration
// points stay untouched.
//
//   tightenPart(kit, s, st)   the block: its two switches and their lines;
//                             what the corrections did on readings they had
//                             not seen; each room (readings so far, corrected
//                             or waiting and why, the move, the effect); the
//                             version, Go back to the previous corrections,
//                             and Undo
//
// Drawn by robovac_beacon.js at the end of its block (an administrator's,
// never on a wall). Its calls, through the card's kit.call:
// robot_tighten_status (when first drawn, then again only when the beacon
// block's rev changes, at most once a minute), robot_tighten_set,
// robot_tighten_rollback and robot_tighten_undo; each answers the status.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));

export const STATUS_EVERY_MS = 60000;
/** Its own refusals; any other code is the card's words. */
export const TIGHTEN_REFUSED = {
  nothing_to_roll_back: () => t("There are no earlier corrections to go back to."),
};
const m1 = (v) => (Math.round(Math.abs(Number(v) || 0) * 10) / 10).toString();

/** One room's line: its readings, and whether its guesses are corrected and what that did. */
export function roomLine(r, lim){
  const L = lim || {};
  const head = t("{room}: readings {n} · spots {spots} · cleans {cleans}", { room: r.room, n: r.readings || 0, spots: r.spots || 0, cleans: r.outings || 0 });
  if (r.status === "waiting") return `${head}. ${t("Waiting: a correction needs {n} readings from {spots} spots over {cleans} cleans.", { n: L.readings, spots: L.spots, cleans: L.outings })}`;
  if (r.status === "disagree") return `${head}. ${t("Not corrected: the readings do not agree on one offset.")}`;
  if (r.status === "close") return `${head}. ${t("Not corrected: its guesses are already within {m} m.", { m: m1(L.close_m) })}`;
  if (r.status === "held_back") return `${head}. ${t("Held back: on new readings its correction made the guesses worse.")}`;
  let s = `${head}. ${r.capped ? t("Guesses here are moved {m} m (capped) toward where the robovac really was.", { m: m1(r.shift_m) })
    : t("Guesses here are moved {m} m toward where the robovac really was.", { m: m1(r.shift_m) })}`;
  const e = r.effect;
  if (e && e.gain_m > 0) s += " " + tn(e.n, "On {n} reading it had not seen: {m} m closer.", "On {n} readings it had not seen: {m} m closer.", { m: m1(e.gain_m) });
  else if (e && e.gain_m < 0) s += " " + tn(e.n, "On {n} reading it had not seen: {m} m further off.", "On {n} readings it had not seen: {m} m further off.", { m: m1(e.gain_m) });
  else if (e) s += " " + tn(e.n, "On {n} reading it had not seen: no closer.", "On {n} readings it had not seen: no closer.");
  else s += " " + t("Its effect shows after {k} new readings here ({n} so far).", { k: L.heldout, n: r.new || 0 });
  return s;
}

/** The block, or null before the program has any status. */
export function tightenPart(kit, s, st){
  const b = s && s.beacon;
  if (!b) return null;
  const { mk, button, doing, call, C } = kit;
  const mem = st.tightenMem || (st.tightenMem = { status: null, rev: null, at: 0, busy: false, failed: false });
  const now = Date.now();
  if (!mem.busy && (mem.rev === null || (b.rev !== mem.rev && now - mem.at >= STATUS_EVERY_MS))) {
    mem.busy = true; mem.at = now; mem.rev = b.rev;
    doing(async () => {
      try { mem.status = await call("robot_tighten_status", {}); mem.failed = false; }
      catch (e) { mem.failed = true; throw e; }
      finally { mem.busy = false; }
      return null;
    })();
  }
  // Its actions keep the status they answer, then the card is drawn again.
  const act = (type, data) => async () => {
    try { mem.status = await call(type, data || {}); }
    catch (e) { if (e && TIGHTEN_REFUSED[e.code]) throw new Error(TIGHTEN_REFUSED[e.code]()); throw e; }
    return null;
  };
  const box = mk("div", "margin-top:14px");
  box.setAttribute("data-robovac", "tighten");
  const line = (text, style) => box.appendChild(mk("div", style || "font-size:12px", text));
  box.appendChild(mk("div", "font-size:13px;font-weight:700", t("Tighten PadSpan's guesses")));
  if (!mem.status) { line(mem.failed ? t("Could not read the corrections.") : t("Reading the corrections…"), C.muted); return box; }
  const ts = mem.status, lim = ts.limits || {};
  line(t("Uses the robovac's readings to correct where PadSpan places things. Your calibration points are never changed, and Undo puts everything back."), C.muted);
  if (!ts.can && !ts.tighten) line(t("Correcting guesses room by room needs the Robot vacuum add-on."), C.warn);
  // A switch as the program's: a button, so a redraw never steals focus.
  const toggle = (label, value, key, send) => {
    const row = mk("div", C.row), bt = button(label, doing(send), value);
    bt.setAttribute("role", "switch");
    bt.setAttribute("aria-checked", value ? "true" : "false");
    bt.setAttribute("data-robovac", key);
    row.append(bt, mk("span", "font-size:12px;font-weight:600", value ? t("On") : t("Off")));
    return row;
  };
  box.appendChild(toggle(t("Decide the room's floor on its own"), !!ts.room_floor, "tighten-floor",
    act("robot_tighten_set", { room_floor: !ts.room_floor })));
  line(t("Next to an open stairwell, the floor above can hear a room below louder than its own floor does. With this on, the room, and the floor shown, change floor only on a clear lead. It changes every device, not only the robovac's tag. Also in Settings → Tracking → Positioning Choices."), C.muted);
  box.appendChild(toggle(t("Correct guesses room by room"), !!ts.tighten, "tighten-on",
    act("robot_tighten_set", { tighten: !ts.tighten })));
  line(t("Where the robovac's readings agree that PadSpan's guesses in a room sit off to one side, later guesses there are moved back by that much, at most {m} m. It moves every device PadSpan places in that room, not only the robovac's tag.", { m: m1(lim.max_shift_m) }), C.muted);

  // What the corrections did on readings they had not seen; said only from enough of them.
  const all = ts.all;
  if (all && all.gain_m > 0) line(t("On {n} readings they had not seen, PadSpan's guesses got {m} m closer (typical error {a} m, corrected {b} m).", { n: all.n, m: m1(all.gain_m), a: m1(all.without_m), b: m1(all.with_m) }), "font-size:12px;margin-top:6px");
  else if (all && all.gain_m < 0) line(t("On {n} readings they had not seen, PadSpan's guesses got {m} m further off (typical error {a} m, corrected {b} m).", { n: all.n, m: m1(all.gain_m), a: m1(all.without_m), b: m1(all.with_m) }), `${C.warn};margin-top:6px`);
  else if (all) line(t("On {n} readings they had not seen, the corrections made no difference.", { n: all.n }), "font-size:12px;margin-top:6px");
  else if ((ts.rooms || []).some(r => r.status === "applied" || r.status === "held_back")) line(t("Not enough new readings yet to say what the corrections do: {n} of {k}.", { n: ts.new || 0, k: lim.heldout }), `${C.muted};margin-top:6px`);
  if (ts.tighten && !ts.live && (ts.rooms || []).length) line(t("No room has a correction to use yet, so nothing is moved."), C.muted);

  // Each room.
  if (!(ts.rooms || []).length) line(t("No readings to correct from yet: they come with the robovac's cleans."), C.muted);
  for (const r of ts.rooms || []) {
    const el = line(roomLine(r, lim), `${C.muted};padding-left:10px`);
    el.setAttribute("data-room-status", r.status);
  }

  // The version, Go back, Undo.
  if (ts.active) line(t("Corrections version {v}", { v: ts.active }), C.muted);
  const row = mk("div", `${C.row};margin-top:8px`);
  if (ts.can_rollback) {
    const rb = button(t("Go back to the previous corrections"), doing(act("robot_tighten_rollback"), t("The previous corrections are back in use")));
    rb.setAttribute("data-robovac", "tighten-rollback");
    row.appendChild(rb);
  }
  if (ts.tighten || ts.room_floor || (ts.batches || []).length) {
    const un = button(t("Undo"), doing(act("robot_tighten_undo"), t("Both are off and the corrections are put away")));
    un.setAttribute("data-robovac", "tighten-undo");
    row.appendChild(un);
  }
  if (row.firstChild) {
    box.appendChild(row);
    line(t("Undo turns both off and puts the corrections away (kept, not deleted). New ones are worked out from the next cleans, and used only once you turn them on again."), C.muted);
  }
  return box;
}
