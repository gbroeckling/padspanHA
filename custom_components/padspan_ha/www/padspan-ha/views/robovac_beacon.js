// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The Beacon improvement program's block on the robovac card
// (robot_beacon.py; contracts §21.9.3). Its words are group robot.
//
// The owner, 2026-11-27: on a clean PadSpan starts, the robot pauses in place
// at a new spot for 90 s while PadSpan listens to the tag on it, then the same
// clean goes on; at most 30 % is added to a clean, never while it mops. Its
// readings go into calibration only by the card's calibration slider (the
// owner, 2026-12-11; robot_beacon._add_points), each clean's points with an
// Undo; and when the tag falls off, "Beacon fell off on last run" flashes at
// the top with "It's back on". Off for every house until an administrator
// turns it on here. "Bypass beacon improvement program" applies to the next
// clean only (or the one going), then clears itself.
//
//   beaconPart(kit, s, st)   the block, in this order: the switch and its line;
//                            why it turned itself off; while on, which cleans,
//                            "Also pause cleans started outside PadSpan",
//                            "Also read small rooms as it cleans (no stop)",
//                            sweeping only, what it still needs, Bypass; this
//                            clean so far or the last clean; the
//                            scoreboard "The robot's tag at rest" and its
//                            results map; Download the readings
//   headline, statusLine, troubleWords     the line module's own (robovac_beacon_line.js)
//   BEACON_WHY, BEACON_OFF, BEACON_QUIET, BEACON_REFUSED   the codes in words
//
// Drawn by the card only for an administrator and never on a wall (the card
// returns before it). Its calls, through the card's kit.call:
// robot_beacon_set, robot_beacon_results, robot_beacon_export,
// robot_beacon_undo (a clean's points out), robot_beacon_earlier (earlier cleans), and
// robot_vacuum_clean for Bypass, Turn back on and It's back on.
// The results are read when the block is first drawn, then again only when
// the status's beacon.rev changes, at most once a minute. The mop setting is
// kept by the server but not drawn in this beta (after the wet-pad check).

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
// The line module through the view's own ?v= stamp, as every view import (a static re-export can't carry it).
const L = await import(`./robovac_beacon_line.js${_shared}`)
  .catch(() => import(`./robovac_beacon_line.js${new URL(import.meta.url).search}`));
// Its tightening (robovac_tighten.js, group robot): drawn at the block's end. Optional: without it the block is as before.
const TG = await import(`./robovac_tighten.js${_shared}`)
  .catch(() => import(`./robovac_tighten.js${new URL(import.meta.url).search}`)).catch(() => null);
export const headline = (b) => L.headline(b);
export const statusLine = (kit, b, o) => L.statusLine(kit, b, o);
export const troubleWords = (x) => L.troubleWords(x);

/** "Home on an error" (robot_home.py; the owner, 2026-12-15) and its switch for cleans started outside PadSpan. */
export function homePart(kit, s){
  const on = !!(s.robot && s.robot.home_on_error_all), box = kit.mk("div", "margin-top:10px"), row = kit.mk("div", kit.C.row);
  box.appendChild(kit.mk("div", kit.C.muted, t("If the robovac stops with an error in a clean PadSpan started, PadSpan sends it home.")));
  const b = kit.button(t("Also for cleans started outside PadSpan"), kit.doing(() => kit.call("vacuum_robot_home_set", { on: !on })), on);
  b.setAttribute("role", "switch");
  b.setAttribute("aria-checked", on ? "true" : "false");
  b.setAttribute("data-robovac", "home-on-error");
  row.append(b, kit.mk("span", "font-size:12px;font-weight:600", on ? t("On") : t("Off")));
  box.appendChild(row);
  return box;
}

/** What the program still needs before it pauses (beacon.why; beacon_codes.json "why"). */
export const BEACON_WHY = {
  no_link: () => t("It needs the robovac's live position: Mapping → Layout → Import from a robovac."),
  no_tag: () => t("It needs the tag on the robovac named, below."),
  no_dock: () => t("The robovac's map shows no dock: import its map again while it sits on its dock."),
  no_pause_resume: () => t("PadSpan can't pause this robovac and have it carry on with the same clean, so it makes no pauses. It still records where the robovac cleaned and where it stood still."),
  not_heard: () => t("The tag on the robovac is not heard right now."),
};
/** Why the program turned itself off on this house (beacon.off_why). */
export const BEACON_OFF = {
  f1_failed: () => t("Turned off: after its first beacon reading the robovac did not carry on with the same clean. Turn it on to try once more."),
  resume_failed: () => t("Turned off: twice the robovac did not carry on after a beacon reading. Turn it on to try once more."),
};
/** Why a clean made no more pauses (outing.quiet, last.quiet). */
export const BEACON_QUIET = {
  outside: () => t("Started outside PadSpan, so no pauses."),
  mop: () => t("It mopped, so no pauses."),
  bypassed: () => t("Bypassed, so no pauses."),
  short: () => t("Too short for a reading within the 30 %."),
  tag_off: () => t("The tag seems to have come off the robovac, so no more readings were made. Put it back on top of the robovac."),
  not_heard: () => t("The tag on the robovac was not heard, so no more readings were made."),
  owner: () => t("Someone used the robovac during the clean, so no more readings were made."),
  error: () => t("The robovac reported a problem, so no more readings were made."),
  frame: () => t("The robovac's map has moved since it was lined up with the floor, so no readings were made."),
  resume_failed: () => t("The robovac did not carry on after a reading, so no more were made."),
  no_pause: () => t("The robovac did not pause when asked, so no readings were made."),
  off: () => t("The program was turned off during the clean."),
  no_pause_resume: () => BEACON_WHY.no_pause_resume(),
  learning: () => t("Its first clean on this floor: PadSpan learns where it cleans, and pauses start with the next clean."),
};
/** The program's own refusals (beacon_codes.json "beacon_refused"); any other code is the card's words. */
export const BEACON_REFUSED = {
  not_found: () => t("That clean is no longer in the list."),
  undone: () => t("That clean's points were taken out already."),
  undo_no_backup: () => t("The safety backup couldn't be made, so no calibration point was removed."),
  no_backup: () => t("Calibration could not be backed up, so nothing was added."),
};
/** A survey spot's dot on the results map, by its result (beacon_codes.json "results_cell"). */
export const DOT = { right: "#52b788", wrong_room: "#fbbf24", wrong_floor: "#f87171", unscored: "#64748b", none: "#64748b" };
export const RESULTS_EVERY_MS = 60000;
export const EXPORT_FILE = "padspan-beacon-readings.jsonl";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v) => (Math.round(Number(v) * 100) / 100).toString();
/** Seconds as "4 min 51 s", or "45 s" under a minute. */
export function duration(sec){
  const v = Math.max(0, Math.round(Number(sec) || 0));
  return v < 60 ? t("{s} s", { s: v }) : t("{m} min {s} s", { m: Math.floor(v / 60), s: v % 60 });
}
/** A dot's radius in floor metres: the bigger the error, the bigger the dot. */
export const dotRadius = (err) => (typeof err === "number" ? Math.min(0.45, Math.max(0.12, 0.12 + 0.08 * err)) : 0.12);

/** The results map: the room outlines, the dock and each survey spot as a dot, an SVG made as a string. */
export function mapSvg(res){
  const outlines = (res && res.outlines) || [], cells = (res && res.cells) || [], dock = res && res.dock_xy;
  const xs = [], ys = [];
  for (const o of outlines) for (const p of o.points_m || []) { xs.push(p[0]); ys.push(p[1]); }
  for (const c of cells) { xs.push(c.x_m); ys.push(c.y_m); }
  if (Array.isArray(dock)) { xs.push(dock[0]); ys.push(dock[1]); }
  if (!xs.length) return "";
  const pad = 0.6, x0 = Math.min(...xs) - pad, y0 = Math.min(...ys) - pad;
  const w = Math.max(...xs) - x0 + pad, h = Math.max(...ys) - y0 + pad, fs = Math.max(0.22, Math.max(w, h) / 32);
  let out = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${num(x0)} ${num(y0)} ${num(w)} ${num(h)}" width="100%" `
    + `preserveAspectRatio="xMidYMid meet" style="display:block;max-height:60vh;background:#0a140e;border-radius:8px" `
    + `role="img" aria-label="${esc(t("The results map"))}">`;
  for (const o of outlines) {
    const pts = (o.points_m || []).map(p => `${num(p[0])},${num(p[1])}`).join(" ");
    if (!pts) continue;
    const cx = (o.points_m || []).reduce((a, p) => a + p[0], 0) / o.points_m.length;
    const cy = (o.points_m || []).reduce((a, p) => a + p[1], 0) / o.points_m.length;
    out += `<polygon class="beacon-room" points="${pts}" fill="rgba(82,183,136,.06)" stroke="rgba(120,190,155,.45)" stroke-width="${num(fs / 6)}"/>`
      + `<text x="${num(cx)}" y="${num(cy)}" text-anchor="middle" font-size="${num(fs)}" fill="#94a3b8" font-family="Inter,system-ui,sans-serif">${esc(o.room)}</text>`;
  }
  if (Array.isArray(dock)) {
    const d = fs * 0.9;
    out += `<rect class="beacon-dock" x="${num(dock[0] - d / 2)}" y="${num(dock[1] - d / 2)}" width="${num(d)}" height="${num(d)}" rx="${num(d / 5)}" fill="#5eead4"/>`;
  }
  for (const c of cells) {
    const r = DOT[c.result] ? c.result : "none";
    out += `<circle class="beacon-cell" data-result="${r}" cx="${num(c.x_m)}" cy="${num(c.y_m)}" r="${num(dotRadius(c.err_m))}" fill="${DOT[r]}"`
      + ` stroke="#0a140e" stroke-width="${num(fs / 10)}"/>`;
  }
  return out + "</svg>";
}

/** The slider's steps in words (vacuum_use.LEVELS). */
const LEVEL_NAME = { off: () => t("Off"), light: () => t("Light"), medium: () => t("Medium"), heavy: () => t("Heavy") };
// Why a reading of a clean did not become a point (robot_beacon.POINT_WHY), each with its count.
const POINT_WHY = {
  covered: (n) => tn(n, "{n} where a point already lies close", "{n} where a point already lies close"),
  survey: (n) => tn(n, "{n} at a test spot, kept for the scores", "{n} at test spots, kept for the scores"),
  fell_off: (n) => tn(n, "{n} from a clean marked tag fell off", "{n} from a clean marked tag fell off"),
  // The owner's own answer, No, to "is the tag still on?" (asked until 2026-12-15): his, so never offered to add.
  said_off: (n) => tn(n, "{n} from a clean you said had lost its tag", "{n} from a clean you said had lost its tag"),
  // Held back by an earlier version (until 2026-12-15) as not shown taken with the tag on: the tag counts as on now, and
  // the clean's row offers Add them.
  tag: (n) => tn(n, "{n} held back by an earlier version", "{n} held back by an earlier version"),
  level: (n) => tn(n, "{n} still (only Heavy adds stills)", "{n} stills (only Heavy adds stills)"),
  waiting: (n) => tn(n, "{n} waiting for a backup of calibration", "{n} waiting for a backup of calibration"),
  drift: (n) => tn(n, "{n} where the robovac moved while it was read", "{n} where the robovac moved while it was read"),
  rx3: (n) => tn(n, "{n} heard by too few receivers", "{n} heard by too few receivers"),
  checks: (n) => tn(n, "{n} failed another check", "{n} failed other checks"),
};
const when = (iso) => {
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + " "
    + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
};
// "Beacon fell off on last run" flashes; steady red where the device asks for less motion.
const TAG_OFF_CSS = "@keyframes padspanTagOff{0%,100%{background:#7f1d1d}50%{background:#c81e1e}}"
  + ".padspan-tag-off{animation:padspanTagOff 1.2s ease-in-out infinite}"
  + "@media (prefers-reduced-motion: reduce){.padspan-tag-off{animation:none;background:#991b1b}}";

/** Readings that improve nothing, said at the top of the card (2026-12-14: a house's program read for days with the
 *  slider never picked, and nothing said so): with the program on and the slider never picked; or its last cleans, two
 *  or more in a row, added no point for a reason other than "already covered" or "a test spot". "" otherwise. Off
 *  picked on purpose is left alone. */
export function pointsAlert(b){
  if (!b || !b.on || b.tag_off) return "";
  const pts = b.points || {};
  if (!pts.level) return t("The robovac's beacon readings improve nothing yet: pick Light, Medium or Heavy at Calibration from the robovac.");
  if (pts.level === "off") return "";
  let n = 0;
  for (const c of pts.cleans || []) {
    const why = Object.entries(c.why || {}).some(([w, k]) => k > 0 && !["added", "covered", "survey"].includes(w));
    if (c.undone || c.n > 0 || !c.readings || !why) break;
    n += 1;
  }
  return n > 1 ? t("The last {n} cleans added no calibration points. Beacon improvement program, below, says why for each.", { n }) : "";
}

/** The program's block on the robovac card, or null with no beacon block. */
export function beaconPart(kit, s, st){
  const b = s && s.beacon;
  if (!b) return null;
  const { mk, button, doing, call, C } = kit;
  const on = !!b.on;
  const box = mk("div");
  box.setAttribute("data-robovac", "beacon");
  const line = (text, style) => box.appendChild(mk("div", style || "font-size:12px", text));
  // A switch as "Collect Wi-Fi while it cleans" is: a button, so a redraw never steals focus.
  const toggle = (label, value, key, send) => {
    const row = mk("div", C.row), bt = button(label, doing(send), value);
    bt.setAttribute("role", "switch");
    bt.setAttribute("aria-checked", value ? "true" : "false");
    bt.setAttribute("data-robovac", key);
    row.append(bt, mk("span", "font-size:12px;font-weight:600", value ? t("On") : t("Off")));
    return row;
  };
  // The program's own refusals in its words; the rest go to the card's (kit.doing). gone: the answer instead of a
  // not_found refusal, where nothing found is no failure.
  const ask = async (type, data, gone) => {
    try { return await call(type, data); }
    catch (e) {
      if (gone !== undefined && e && e.code === "not_found") return gone;
      if (e && BEACON_REFUSED[e.code]) throw new Error(BEACON_REFUSED[e.code]());
      throw e;
    }
  };

  // 1. The heading with its switch (On / Off beside the name), and its line. 2. Why it turned itself off.
  const head = mk("div", `${C.h};display:flex;justify-content:space-between;align-items:center;gap:10px`);
  const sw = button(on ? t("On") : t("Off"), doing(() => call("robot_beacon_set", { on: !on })), on);
  sw.setAttribute("role", "switch");
  sw.setAttribute("aria-checked", on ? "true" : "false");
  sw.setAttribute("aria-label", t("Beacon improvement program"));
  sw.setAttribute("data-robovac", "beacon-on");
  head.append(mk("span", null, t("Beacon improvement program")), sw);
  box.appendChild(head);
  // The fell-off alarm (robot_beacon._raise_tag_off): until a clean proves the tag back on, or "It's back on".
  const off = b.tag_off;
  if (off) {
    const css = mk("style");
    css.textContent = TAG_OFF_CSS;
    const al = mk("div", "border-radius:8px;padding:8px 10px;margin:6px 0;color:#fff");
    al.className = "padspan-tag-off";
    al.setAttribute("role", "alert");
    al.setAttribute("data-robovac", "beacon-tag-off");
    al.append(css, mk("div", "font-size:14px;font-weight:800", t("Beacon fell off on last run")),
      mk("div", "font-size:12px", (off.room ? t("Last seen moving near the {room}.", { room: off.room }) + " " : "")
        + t("Its readings from that clean were left out, and no beacon pauses are made until the tag is back on.")));
    const back = button(t("It's back on"), doing(() => call("robot_vacuum_clean", { action: "beacon_tag_back" }),
      t("Beacon pauses can go on")), true);
    back.setAttribute("data-robovac", "beacon-tag-back");
    al.appendChild(back);
    box.appendChild(al);
  }
  line(t("Pauses the robovac at a new spot on each clean to check where PadSpan places its tag. Adds at most 30 % to a clean."), C.muted);
  // What its readings do to calibration: the card's slider (robovac_card.js), the same one the room runs go by.
  const pts = b.points || {};
  line(pts.level && pts.level !== "off"
    ? t("Readings proven on the robovac add new calibration points by Calibration from the robovac ({level}): only where it says one is needed, never at a survey spot.", { level: (LEVEL_NAME[pts.level] || (() => pts.level))() })
    : t("Nothing goes into calibration: Calibration from the robovac, below, is Off or not chosen yet."), C.muted);
  if (b.off_why && BEACON_OFF[b.off_why]) line(BEACON_OFF[b.off_why](), C.warn);

  // 3. While on: which cleans, the outside switch, sweeping only, what it still needs, and Bypass.
  if (on) {
    line(t("Only cleans PadSpan starts get pauses: Full house and the presets on an Atlas screen, and Start on this card. A clean started in the robovac's own app, or by its schedules, runs as it is."), C.muted);
    box.appendChild(toggle(t("Also pause cleans started outside PadSpan"), !!b.outside, "beacon-outside",
      () => call("robot_beacon_set", { outside: !b.outside })));
    line(t("Someone who started a clean in the robovac's own app may not expect it to stop for a minute and a half."), C.muted);
    // A small room's whole visit as one reading, no stop (robot_beacon.ROOM_READ_M2, the 6 m² below; the owner, 2026-12-22).
    box.appendChild(toggle(t("Also read small rooms as it cleans (no stop)"), !!b.small_rooms, "beacon-small-rooms",
      () => call("robot_beacon_set", { small_rooms: !b.small_rooms })));
    line(t("A room of 6 m² or less, like a pantry: the robovac's whole time inside is one reading, also while it mops. While this is on, such rooms have no survey spots."), C.muted);
    line(t("Sweeping only: a clean that mops makes no pauses."), C.muted);
    if (b.why) line(BEACON_WHY[b.why] ? BEACON_WHY[b.why]() : String(b.why), C.warn);
    const bp = b.bypass || {};
    if (bp.on) {
      const row = mk("div", C.row), un = button(t("Turn back on"), doing(() => call("robot_vacuum_clean", { action: "beacon_unbypass" }),
        t("Beacon readings are on again")));
      un.setAttribute("data-robovac", "beacon-unbypass");
      row.append(mk("span", "font-size:12px;font-weight:600", bp.next ? t("Beacon readings bypassed for the next clean")
        : t("Beacon readings bypassed for this clean")), un);
      box.appendChild(row);
    } else if (!b.why) {
      const row = mk("div", C.row), by = button(t("Bypass beacon improvement program"), doing(() => call("robot_vacuum_clean", { action: "beacon_bypass" }),
        b.outing ? t("Bypassed: this clean makes no more beacon readings") : t("Bypassed: the next clean makes no beacon readings")));
      by.setAttribute("data-robovac", "beacon-bypass");
      row.appendChild(by);
      box.appendChild(row);
      line(t("The next clean makes no beacon readings; after it the program carries on by itself."), C.muted);
    }
  }
  // Everything below is what the program recorded: also shown once it is off, while there is any (rev > 0).
  if (!on && !(b.rev > 0)) return box;

  // 4. This clean so far, else the last clean.
  const o = b.outing, last = b.last, q = (o || last || {}).quiet;
  if (o) {
    line(tn(o.pauses || 0, "This clean so far: {n} beacon reading, +{time} ({pct} %)", "This clean so far: {n} beacon readings, +{time} ({pct} %)",
      { time: duration(o.added_s), pct: o.pct ?? 0 }), "font-size:12px;margin-top:8px");
  } else if (last) {
    line(last.pauses ? tn(last.pauses, "Last clean: {n} beacon reading, +{time} ({pct} % of the clean)",
      "Last clean: {n} beacon readings, +{time} ({pct} % of the clean)", { time: duration(last.added_s), pct: last.pct ?? 0 })
      : t("Last clean: no beacon readings"), "font-size:12px;margin-top:8px");
  }
  if ((o || last) && q && BEACON_QUIET[q]) line(BEACON_QUIET[q](), C.muted);

  // Earlier cleans judged again (robot_beacon.async_earlier): a look without an outing, the points of one with it (4b's Add
  // them, 4c's Add its points).
  const look = async (data, gone) => {
    try { const r = await ask("robot_beacon_earlier", data, gone); st.beaconEarlier = r === gone ? null : (r && r.cleans) || []; return r; }
    catch (e) { st.beaconEarlier = null; throw e; }          // the list may be out of date: looked up anew
  };

  // 4b. The last cleans with readings: how many became calibration points, why the others did not (2026-12-14: a clean
  // of 57 readings that added none showed nothing), and Undo for exactly that clean's points.
  // Past the newest five, the ones with points in calibration, folded away: each one's Undo stays in reach.
  const rows = pts.cleans || [], older = rows.length > 5 ? mk("details", "font-size:12px;margin:4px 0") : null;
  if (older) older.appendChild(mk("summary", "cursor:pointer", tn(rows.length - 5, "{n} more clean with calibration points", "{n} more cleans with calibration points")));
  for (const [i, c] of rows.entries()) {
    const into = i < 5 ? box : older;
    const row = mk("div", C.row);
    row.setAttribute("data-robovac", "beacon-points-" + c.outing);
    row.appendChild(mk("span", "font-size:12px", c.undone
      ? tn(c.n || 0, "{when}: {n} point added, taken out again", "{when}: {n} points added, taken out again", { when: when(c.ended || c.at) })
      : c.readings
        ? tn(c.readings, "{when}: {n} reading, {added} became calibration points", "{when}: {n} readings, {added} became calibration points",
          { when: when(c.ended || c.at), added: c.n || 0 })
        : tn(c.n || 0, "{when}: {n} calibration point added ({level})", "{when}: {n} calibration points added ({level})",
          { when: when(c.ended || c.at), level: (LEVEL_NAME[c.level] || (() => c.level || ""))() })));
    if (!c.undone && c.n > 0) {
      const u = button(t("Undo"), doing(async () => {
        if (!(await kit.ask(t("Take this clean's calibration points out again? Nothing else in calibration changes."), t("Undo")))) return null;
        return ask("robot_beacon_undo", { outing: c.outing });
      }, (r) => (r ? tn(r.removed || 0, "{n} point taken out", "{n} points taken out") : null)));
      u.setAttribute("data-robovac", "beacon-points-undo");
      row.appendChild(u);
    }
    // Readings an earlier version held back (why "tag"): one press adds what today's rules add of that clean
    // (robot_beacon.async_earlier, its backup and its Undo), as a run's held stops are added on the run card. Not once
    // a press found nothing to add (nothing_more): no button that can never work.
    if (!c.undone && (c.why || {}).tag > 0 && !c.nothing_more) {
      const add = button(t("Add them"), doing(() => look({ outing: c.outing }, { added: 0 }),
        (r) => (!r ? null : r.added ? tn(r.added, "{n} calibration point added", "{n} calibration points added")
          : t("Nothing more from that clean can be added now."))));
      add.setAttribute("data-robovac", "beacon-points-add");
      row.appendChild(add);
    }
    into.appendChild(row);
    const whyNot = Object.entries(c.why || {}).filter(([w, n]) => w !== "added" && n > 0 && POINT_WHY[w]);
    if (!c.undone && whyNot.length) {
      into.appendChild(mk("div", C.muted, t("Not added: {list}", { list: whyNot.map(([w, n]) => POINT_WHY[w](n)).join(", ") })));
    }
  }
  if (older) box.appendChild(older);
  // 4c. Cleans from before today's rules (robot_beacon.async_earlier; 2026-12-15: a clean wrongly told its tag fell off
  // had added nothing from 57 readings; since then the tag counts as on). A look lists the ones with points to give; each
  // is added on its own press.
  const left = st.beaconEarlier;
  if (left && left.length) {
    line(t("Earlier cleans with more calibration points to give. Nothing is added until you press."), "font-size:12px;margin-top:8px");
    for (const c of left) {
      const row = mk("div", C.row);
      row.setAttribute("data-robovac", "beacon-earlier-" + c.outing);
      const add = button(t("Add its points"), doing(async () => {
        if (!(await kit.ask(t("Add this clean's readings to calibration, after a backup? Your own points don't change, and the clean gets its own Undo."), t("Add its points")))) return null;
        return look({ outing: c.outing });
      }, (r) => (r ? tn(r.added || 0, "{n} calibration point added", "{n} calibration points added") : null)));
      add.setAttribute("data-robovac", "beacon-earlier-add");
      row.append(mk("span", "font-size:12px", tn(c.n, "{when}: {n} calibration point to add", "{when}: {n} calibration points to add", { when: when(c.ended) })
        + (c.fell_off ? " · " + t("PadSpan said its tag fell off") : "")), add);
      box.appendChild(row);
    }
  } else if (pts.again && !left) {
    const lk = button(t("Look for points in earlier cleans"), doing(() => look({}), (r) => (r && !(r.cleans || []).length ? t("No earlier clean has more points to give") : null)));
    lk.setAttribute("data-robovac", "beacon-earlier-look");
    box.appendChild(mk("div", C.row)).appendChild(lk);
    line(t("PadSpan used to leave out readings it was not sure of. This goes through earlier cleans again; nothing is added until you pick a clean."), C.muted);
  }

  // 5. The scoreboard, read first when drawn, then only when rev changes, at most once a minute. Its read goes through
  // kit.doing, so a refusal is said in the card's words and the card is drawn again with the answer.
  const mem = st.beaconMem || (st.beaconMem = { results: null, rev: null, at: 0, map: false, busy: false, failed: false });
  const now = Date.now();
  if (!mem.busy && (mem.rev === null || (b.rev !== mem.rev && now - mem.at >= RESULTS_EVERY_MS))) {
    mem.busy = true; mem.at = now; mem.rev = b.rev;
    doing(async () => {
      try { mem.results = await call("robot_beacon_results", {}); mem.failed = false; }
      catch (e) { mem.failed = true; throw e; }
      finally { mem.busy = false; }
      return null;
    })();
  }
  box.appendChild(mk("div", "font-size:13px;font-weight:700;margin-top:12px", t("The robovac's tag at rest")));
  const res = mem.results;
  if (!res && !mem.failed) line(t("Reading the results…"), C.muted);
  if (res) {
    const sv = res.survey || {}, fl = res.floor || {}, rm = res.room || {}, er = res.error_m || {};
    // None planned yet (before its first clean): "0 of 0" read as broken, and the next line says when they come.
    if (sv.total) line(t("Survey spots visited: {v} of {n}", { v: sv.visited || 0, n: sv.total }));
    if (!fl.n) line(t("No survey spot scored yet: the first ones come with the next cleans."), C.muted);
    else {
      line(t("Right floor: {r} of {n} spots ({lo}–{hi} %)", { r: fl.right, n: fl.n, lo: fl.lo, hi: fl.hi }));
      line(t("Right room: {r} of {n} spots ({lo}–{hi} %)", { r: rm.right || 0, n: rm.n || 0, lo: rm.lo ?? 0, hi: rm.hi ?? 100 }));
      if (typeof er.p50 === "number") line(t("Typical error {p50} m; 3 in 4 within {p75} m", { p50: num(er.p50), p75: num(er.p75 ?? er.p50) }));
    }
    for (const r of res.rooms || []) {
      line(`${t("{room}: right room {r} of {n}", { room: r.room, r: r.right, n: r.n })} (${r.lo}–${r.hi} %)`, `${C.muted};padding-left:10px`);
    }
    if ((res.few || []).length) line(t("Too few spots yet: {rooms}", { rooms: res.few.join(", ") }), C.muted);
  }
  line(t("These scores are for the tag riding on the robovac, about 10 cm off the floor and standing still, not for a phone someone carries."), C.muted);
  const rsRooms = (s.room_score && s.room_score.rooms) || [];
  const rsN = rsRooms.reduce((a, r) => a + (r.n || 0), 0);
  if (rsN > 0) line(t("While it cleans: {pc} % right room", { pc: Math.round(rsRooms.reduce((a, r) => a + (r.pc || 0) * (r.n || 0), 0) / rsN) }), C.muted);

  // 7. The results map, shown on request: drawn in place, so nothing is read for it.
  if (res && (res.cells || []).length) {
    const mapBox = mk("div", "margin:6px 0");
    mapBox.setAttribute("data-robovac", "beacon-map");
    const fill = () => {
      while (mapBox.firstChild) mapBox.removeChild(mapBox.firstChild);
      mapBox.innerHTML = "";
      if (!mem.map) return;
      const svg = mk("div");
      svg.innerHTML = mapSvg(res);
      mapBox.appendChild(svg);
      const legend = mk("div", `${C.row};font-size:12px`);
      for (const [key, word] of [["right", t("right room")], ["wrong_room", t("wrong room, right floor")], ["wrong_floor", t("wrong floor")],
        ["none", t("not visited yet")]]) {
        const it = mk("span", "display:inline-flex;align-items:center;gap:5px");
        it.append(mk("span", `display:inline-block;width:10px;height:10px;border-radius:50%;background:${DOT[key]}`), mk("span", null, word));
        legend.appendChild(it);
      }
      mapBox.appendChild(legend);
      mapBox.appendChild(mk("div", C.muted, t("The bigger the dot, the bigger the error.")));
    };
    const label = () => (mem.map ? t("Hide the results map") : t("Show the results map"));
    const mb = button(label(), async () => { mem.map = !mem.map; mb.textContent = label(); fill(); });
    mb.setAttribute("data-robovac", "beacon-map-toggle");
    box.appendChild(mk("div", C.row)).appendChild(mb);
    fill();
    box.appendChild(mapBox);
  }

  // 8. Download the readings: every month, page by page until each one's end, as one file made here.
  const dl = button(t("Download the readings"), doing(async () => {
    const lines = [];
    let page = await call("robot_beacon_export", {});
    if (page && page.manifest) lines.push(JSON.stringify({ kind: "manifest", ...page.manifest }));
    for (const month of (page && page.months) || []) {
      if (!page || page.month !== month) page = await call("robot_beacon_export", { month, offset: 0 });
      for (;;) {
        const got = (page && page.lines) || [];
        lines.push(...got);
        if (!page || page.eof || !got.length) break;
        page = await call("robot_beacon_export", { month, offset: (page.offset || 0) + got.length });
      }
      page = null;
    }
    const url = URL.createObjectURL(new Blob([lines.length ? lines.join("\n") + "\n" : ""], { type: "application/x-ndjson" }));
    const a = document.createElement("a");
    a.href = url; a.download = EXPORT_FILE; a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return null;
  }));
  dl.setAttribute("data-robovac", "beacon-download");
  box.appendChild(mk("div", `${C.row};margin-top:10px`)).appendChild(dl);
  line(t("The readings stay on this Home Assistant: nothing is sent anywhere."), C.muted);
  // 9. Tighten PadSpan's guesses with these readings (robovac_tighten.js).
  if (TG) { const tp = TG.tightenPart(kit, s, st); if (tp) box.appendChild(tp); }
  return box;
}
