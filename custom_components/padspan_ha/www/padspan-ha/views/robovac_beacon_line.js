// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The Beacon improvement program's reading, in one line and its button
// (robot_beacon.py; contracts §21.9.2). Its words are group robot.
//
// The owner, 2026-11-27: the robot pauses in place during a clean PadSpan
// started, PadSpan listens to the tag on it for 90 s, then the same clean goes
// on. While a reading is going the robot's status says "Pausing for a beacon
// reading (2 of 3)" before "Paused", with its time left and Skip, which anyone
// at the screen may press. A reading the robot did not resume from says so,
// with Resume.
//
//   headline(b)              the headline while b.reading, else null
//   statusLine(kit, b, o)    the robovac card's line under its state: the time
//                            left and Skip this reading, or the stuck words and
//                            Resume; no button on a wall (o.wall)
//   atlasBeacon(b)           the Atlas's robot card: {headline, line, first,
//                            last, tagOff}, each button {key, text, primary,
//                            act, ok}; tagOff: the fell-off alarm, flashed
//   troubleWords(x)          it stopped on an error in a clean, and what PadSpan did
//                            (robot_home.py, robot.trouble): the card and the Atlas
//   derivedWords(d)          the §17 derived state "beacon_reading" in words
//
// b is the "beacon" block of vacuum_robot_status (§21.7.1) or of
// robot_vacuum_atlas (§21.7.2). Skip and Resume both send
// robot_vacuum_clean {action: "beacon_skip"}, Bypass and Turn back on
// beacon_bypass / beacon_unbypass: closed actions of the Atlas's open command,
// so the safe direction is never an administrator's alone. Imports nothing but
// i18n, and names no command itself: the card sends through kit.call, the
// Atlas through its host's act.
//
// For the integrator (contracts §21.9.4), the four hooks in views/robovac_atlas.js:
//
//   // A, after the i18n import:
//   // The Beacon improvement program's line and buttons (robovac_beacon_line.js, group robot). Optional.
//   const BEACON = await import(`./robovac_beacon_line.js${new URL(import.meta.url).search}`).catch(() => null);
//
//   // B, in draw(), replacing the `const said = …` line:
//       const bk = BEACON ? BEACON.atlasBeacon(answer.beacon) : null;
//       const said = (bk && bk.headline) || <the expression the line has now, unchanged>;
//
//   // C, straight after `el.appendChild(line);`:
//       if (bk && bk.line) el.appendChild(mk("div", C.run, bk.line));
//
//   // D, in the branch with no run: before `if (can.start) {`, and after the last `if (can.home) button(…)` (Dock):
//         for (const b of bk ? bk.first : []) button(b.text, !!b.primary, () => doAct(b.act, b.ok), b.key);
//         // ...
//         for (const b of bk ? bk.last : []) button(b.text, !!b.primary, () => doAct(b.act, b.ok), b.key);
//
// And for the §17 renderer of "derived" (contracts §21.8): beacon_reading takes
// its words from derivedWords(d), and its one button is Skip this reading
// ({action: "beacon_skip"}); a paused state with one of the two stuck details
// gets Resume, also {action: "beacon_skip"}.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill }));

/** The closed actions of robot_vacuum_clean the program adds (contracts §21.7.7). */
export const BEACON_ACTS = { skip: "beacon_skip", bypass: "beacon_bypass", unbypass: "beacon_unbypass", tag_back: "beacon_tag_back" };

/** A reading that did not end in a resume (beacon.stuck.why; beacon_codes.json "stuck"), in words. */
export const BEACON_STUCK = {
  no_resume: () => t("The beacon reading ended but the robovac did not resume: tap Resume."),
  restart: () => t("Paused for a beacon reading before Home Assistant restarted: resume it?"),
};
const stuckWords = (k) => (BEACON_STUCK[k && k.why] || BEACON_STUCK.no_resume)();
const left = (s, room) => (room ? t("{s} s left · {room}", { s, room }) : t("{s} s left", { s }));
const skipped = () => t("Skipped: the robovac carries on cleaning");
const resuming = () => t("Resuming the robovac");

/** "Pausing for a beacon reading (2 of 3)" while a reading is going, else null. */
export function headline(b){
  const r = b && b.reading;
  return r ? t("Pausing for a beacon reading ({n} of {of})", { n: r.n, of: r.of }) : null;
}

/** The robovac card's line under the robot's state: the reading's time left and Skip this reading, or the stuck
 *  words and Resume. Null with neither. On a wall the line alone. */
export function statusLine(kit, b, o){
  const r = b && b.reading, k = !r && b && b.stuck;
  if (!r && !k) return null;
  const wall = !!(o && o.wall);
  const box = kit.mk("div", "margin:2px 0 4px");
  box.setAttribute("data-robovac", r ? "beacon-reading" : "beacon-stuck");
  box.appendChild(kit.mk("div", r ? "font-size:13px;font-weight:600;color:#5eead4" : kit.C.warn, r ? left(r.left_s, r.room) : stuckWords(k)));
  if (!wall) {
    const row = kit.mk("div", kit.C.row);
    const b1 = kit.button(r ? t("Skip this reading") : t("Resume"),
      kit.doing(() => kit.call("robot_vacuum_clean", { action: BEACON_ACTS.skip }), r ? skipped() : resuming()), true);
    b1.setAttribute("data-robovac", r ? "beacon-skip" : "beacon-resume");
    row.appendChild(b1);
    box.appendChild(row);
  }
  return box;
}

/** The Atlas's robot card (anyone at the screen): null, or {headline, line, first: [btn], last: [btn]}, each btn
 *  {key, text, primary, act: {action}, ok}. first goes before Start, last after Dock. A stuck reading keeps its
 *  words and Resume with the program off (its second resume failure turns it off). */
export function atlasBeacon(b){
  if (!b || (!b.on && !b.stuck && !b.tag_off)) return null;
  // The fell-off alarm (the owner, 2026-12-11: "a flashing beacon fell off on last run"): before anything else, and
  // "It's back on" anyone at the screen may press once the tag is on the robot again. tagOff: the host flashes it.
  if (b.tag_off) {
    return { headline: t("Beacon fell off on last run"), tagOff: true, last: [],
      line: t("Put the tag back on the robovac, then press It's back on."),
      first: [{ key: "beacon-tag-back", text: t("It's back on"), primary: true, act: { action: BEACON_ACTS.tag_back },
        ok: t("Beacon pauses can go on") }] };
  }
  if (b.reading) {
    return { headline: t("Beacon reading"), line: left(b.reading.left_s, b.reading.room), last: [],
      first: [{ key: "beacon-skip", text: t("Skip"), primary: true, act: { action: BEACON_ACTS.skip }, ok: skipped() }] };
  }
  if (b.stuck) {
    return { headline: null, line: stuckWords(b.stuck), last: [],
      first: [{ key: "beacon-resume", text: t("Resume"), primary: true, act: { action: BEACON_ACTS.skip }, ok: resuming() }] };
  }
  const bp = b.bypass || {};
  if (bp.on) {
    return { headline: null, first: [],
      line: bp.next ? t("Beacon readings bypassed for the next clean") : t("Beacon readings bypassed for this clean"),
      last: [{ key: "beacon-unbypass", text: t("Turn back on"), primary: false, act: { action: BEACON_ACTS.unbypass }, ok: t("Beacon readings are on again") }] };
  }
  if (!b.can_bypass) return null;
  return { headline: null, line: null, first: [],
    last: [{ key: "beacon-bypass", text: t("Bypass beacon improvement program"), primary: false, act: { action: BEACON_ACTS.bypass },
      ok: b.outing ? t("Bypassed: this clean makes no more beacon readings") : t("Bypassed: the next clean makes no beacon readings") }] };
}

/** What PadSpan did about an error in a clean (trouble.what). */
export const TROUBLE = {
  sent: () => t("PadSpan is sending it home."),
  going: () => t("PadSpan is sending it home."),
  home: () => t("PadSpan sent it home, and it is back on its dock."),
  again: () => t("PadSpan sent it home, but it stopped again on the way. It needs a hand where it stands."),
  stands: () => t("Home Assistant restarted meanwhile, so PadSpan has sent it nothing. It needs a hand where it stands."),
  no_move: () => t("PadSpan sent it home, but it isn't moving. It needs a hand where it stands."),
  cannot: () => t("PadSpan can't send this robovac home. It needs a hand where it stands."),
  failed: () => t("PadSpan could not reach it to send it home. It needs a hand where it stands."),
};

/** "Stopped with an error in Kitchen at 5:56 pm (Brush). PadSpan is sending it home.", the date too when it isn't
 *  today's, or "" with nothing to say. */
export function troubleWords(x){
  if (!x || !TROUBLE[x.what]) return "";
  const d = new Date(x.at), today = d.toDateString() === new Date().toDateString();
  const time = isNaN(d) ? "" : d.toLocaleString([], { hour: "numeric", minute: "2-digit", ...(today ? {} : { month: "short", day: "numeric" }) });
  const at = x.room ? t("Stopped with an error in {room} at {time}", { room: x.room, time }) : t("Stopped with an error at {time}", { time });
  return `${at}${x.error ? ` (${x.error})` : ""}. ${TROUBLE[x.what]()}`;
}

/** {headline, detail} for the §17 derived state "beacon_reading" (its detail_args {n, of, s, room}); else null. */
export function derivedWords(d){
  if (!d || d.state !== "beacon_reading") return null;
  const a = d.detail_args || {};
  return { headline: t("Pausing for a beacon reading ({n} of {of})", { n: a.n, of: a.of }), detail: left(a.s, a.room) };
}
