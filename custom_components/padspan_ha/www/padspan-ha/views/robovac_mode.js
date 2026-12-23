// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The robot's vacuum or mop choice, at the top of both robot cards (robovac_card.js, robovac_atlas.js). The owner,
// 2026-12-08: the robot vacuumed the Bedroom Bath he had meant it to mop. "Mop extend: on" in the card's Mopping group
// read as mopping, while the setting that decides it, the robot's Cleaning mode, sat under Cleaning settings and said
// Sweeping. "Make the card modes far more clear, and move basic mop to the top of the card", Vacuum / Mop / Both chips
// by Go. Its words are group robot.
//
// Vacuum, then mop is a kind of its own (the owner, 2026-12-12: "are you sure that vacuum should mop first then vacuum?
// ... fix that in the code, makes no sense"): "mopping_after_sweeping" was taken for both at once, which then won, so a
// robot that can vacuum a room first and mop it after was never offered it.
//
//   modeOf(h, vacuum)   the robot's own select that says vacuum, mop or both (Tasshack dreame_vacuum's Cleaning mode,
//                       Ecovacs' work mode, Valetudo's operation mode over MQTT): on the vacuum's device, not a room's,
//                       with a vacuum option and a mop option. Null where its integration has none.
//   modeRow(mk, look, mode, pick)   the chips: Vacuum, Mop, Vacuum then mop, both at once, the robot's own setting picked (✓).
//   pickMode(h, mode, kind)          Home Assistant's select.select_option, only when a chip is pressed.
//
//   startRow(mk, look, drv, pick)    "New cleans start as" (the owner, 2026-12-14: "so the user can pick how it starts new
//                       runs. Vacuum, mop, both, last"): not the robovac's mode now but the standing choice for the cleans
//                       PadSpan starts (robot_ha.START_MODES), on the robovac's full card only. It calls nothing: the
//                       card saves the pick (vacuum_robot_start_mode_set).
//   notePick, withPick, pickUsed   a chip pressed is the next clean's mode, over the standing choice, once.
//   modeNote(mode, start, robot)     the line under the chips that says which of the two the next clean goes by.
//
// Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`)).catch(() => ({ t: _fill }));

export const KINDS = ["vacuum", "mop", "then", "both"];
const words = (s) => ` ${String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim()} `;
const VAC = /\b(sweep|sweeps|sweeping|vac|vacs|vacuum|vacuums|vacuuming)\b/, MOP = /\b(mop|mops|mopping)\b/;

/** An option's kind: "vacuum", "mop", "then" (vacuumed first, mopped after: "mopping_after_sweeping", "vacuum_then_mop"),
 *  "both" (at once: "sweeping_and_mopping") or null. A mode that mops first is none of them: wet dust. */
export function kindOf(option) {
  const w = words(option), v = VAC.test(w), m = MOP.test(w);
  if (!v || !m) return v ? "vacuum" : m ? "mop" : null;
  const one = w.split(/\b(?:after|then|before|followed)\b/);          // the words on each side of the one that says the order
  if (one.length !== 2) return "both";
  const first = /\bafter\b/.test(w) ? one[1] : one[0];
  return VAC.test(first) && !MOP.test(first) ? "then" : null;
}

/** The robot's own vacuum-or-mop select on the page's Home Assistant (hass.entities, hass.states): {eid, st, opts:
 *  {vacuum, mop, then?, both?}, now: its kind or null} or null. A setting named a mode wins over another that fits. */
export function modeOf(h, vacuum) {
  const ents = (h && h.entities) || {}, states = (h && h.states) || {};
  const dev = vacuum && ents[vacuum] ? ents[vacuum].device_id : null;
  if (!dev) return null;
  let best = null;
  for (const [eid, e] of Object.entries(ents)) {
    if (!eid.startsWith("select.") || !e || e.device_id !== dev || e.disabled_by || e.hidden_by || e.hidden === true) continue;
    const st = states[eid], w = words(`${e.translation_key || ""} ${eid.split(".")[1]}`);
    if (!st || st.state === "unavailable" || /\broom \d+\b/.test(w)) continue;
    const opts = {};
    for (const o of Array.isArray(st.attributes && st.attributes.options) ? st.attributes.options : []) {
      const k = kindOf(o);
      if (k && !opts[k]) opts[k] = String(o);
    }
    if (!opts.vacuum || !opts.mop) continue;
    const named = /\bmode\b/.test(w) ? 1 : 0;
    if (!best || named > best.named) best = { eid, st, opts, named, now: kindOf(st.state) };
  }
  if (!best) return null;
  delete best.named;
  return best;
}

/** Each chip's words: short, the robot's own option named in its title. Beside Vacuum, then mop, the pass that does both
 *  says so ("Vacuum + mop" alone reads as one after the other). */
export function kindText(kind, opts) {
  return kind === "vacuum" ? t("Vacuum") : kind === "mop" ? t("Mop") : kind === "then" ? t("Vacuum, then mop")
    : opts && opts.then ? t("Both at once") : t("Vacuum + mop");
}

/** The chips, or null without a mode. look: {box, caption, row, chip, chipOn} (the card's own styles); pick(kind, chip)
 *  on a press of one not picked; keep(kind) on a press of the one it is set to already (nothing to set, but that is
 *  what the next clean is meant to do). A chip says its kind; the one the robot is set to is filled, with a ✓. */
export function modeRow(mk, look, mode, pick, keep) {
  if (!mode) return null;
  const box = mk("div", look.box || null);
  box.setAttribute("data-robot-mode", mode.eid);
  box.appendChild(mk("div", look.caption, t("Cleaning mode")));
  const row = mk("div", look.row);
  row.setAttribute("role", "radiogroup");
  row.setAttribute("aria-label", t("Cleaning mode"));
  for (const kind of KINDS) {
    if (!mode.opts[kind]) continue;
    const on = mode.now === kind, b = mk("button", on ? look.chipOn : look.chip, (on ? "✓ " : "") + kindText(kind, mode.opts));
    b.type = "button";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", on ? "true" : "false");
    b.setAttribute("data-mode", kind);
    b.title = String(mode.opts[kind]);
    b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (!on) pick(kind, b); else if (keep) keep(kind); });
    row.appendChild(b);
  }
  box.appendChild(row);
  return box;
}

/** The robot set to `kind` (its own select, through Home Assistant). Resolves once Home Assistant has taken it. */
export function pickMode(h, mode, kind) {
  if (!h || typeof h.callService !== "function" || !mode || !mode.opts[kind]) return Promise.reject(new Error("no mode"));
  return h.callService("select", "select_option", { entity_id: mode.eid, option: mode.opts[kind] });
}

// A chip pressed with a standing choice saved (startRow): whoever pressed Mop and then Go means this clean to mop. The
// start says which (mode_picked), the server sets it, and the one after goes by the standing choice again. Kept in this
// page only, a while: a chip pressed on a wall yesterday decides nothing today.
export const PICK_MS = 10 * 60 * 1000;
const picks = new Map();
export function notePick(robot, kind) { picks.set(String(robot || "1"), { kind, at: Date.now() }); }
export function picked(robot) { const p = picks.get(String(robot || "1")); return p && KINDS.includes(p.kind) && Date.now() - p.at < PICK_MS ? p.kind : null; }
export function pickUsed(robot) { picks.delete(String(robot || "1")); }
/** A start's request (robot_vacuum_clean, vacuum_robot_control), with mode_picked where a chip was pressed for it. */
export function withPick(robot, data, start) { return start && start !== "last" && picked(robot) ? { ...data, mode_picked: picked(robot) } : data; }

/** Under the chips, with a standing choice (start) saved: what the next clean PadSpan starts does. "" without one, or
 *  where the robovac is in that mode already. */
export function modeNote(mode, start, robot) {
  if (!mode || !start || start === "last") return "";
  const same = (kind) => kind === start || (start === "both" && kind === "then" && !mode.opts.both), p = picked(robot);
  if (same(p || mode.now)) return "";
  const name = (STARTS.find(([m]) => m === start) || [])[1];
  if (!name) return "";
  return p ? t("For the next clean only. After it, new cleans start as: {mode}", { mode: name() })
    : t("The next clean PadSpan starts: {mode} (New cleans start as, on the robovac's card)", { mode: name() });
}

// "New cleans start as": each choice's name, then one line of what it does.
const STARTS = [
  ["vacuum", () => t("Vacuum"), () => t("Every clean PadSpan starts vacuums only, whatever mode the robovac was left in.")],
  ["mop", () => t("Mop"), () => t("Every clean PadSpan starts mops only, whatever mode the robovac was left in.")],
  ["both", () => t("Vacuum + mop"), () => t("Every clean PadSpan starts vacuums and mops, whatever mode the robovac was left in.")],
  ["last", () => t("Last used"), () => t("PadSpan leaves the robovac's own mode as it is.")],
];

/** The standing choice for the cleans PadSpan starts, one row of joined buttons: those the robovac offers (the status's
 *  driver.start_modes) and Last used; null where it offers none. look: {box, caption, row, seg, segOn, line}; pick(mode)
 *  on a press of another. A choice saved that it can't be set to now stays marked, with Last used beside it: its cleans
 *  are not started then, and say so (robot_ha.set_start_mode, mode_not_set). */
export function startRow(mk, look, drv, pick) {
  const can = drv && Array.isArray(drv.start_modes) ? drv.start_modes : [];
  const now = drv && STARTS.some(([mode]) => mode === drv.start_mode) ? drv.start_mode : "last";
  const list = STARTS.filter(([mode]) => mode === "last" || mode === now || can.includes(mode));
  if (list.length < 2) return null;
  const box = mk("div", look.box);
  box.setAttribute("data-robovac", "start-mode");
  box.appendChild(mk("div", look.caption, t("New cleans start as")));
  const row = mk("div", look.row);
  row.setAttribute("role", "radiogroup");
  row.setAttribute("aria-label", t("New cleans start as"));
  list.forEach(([mode, name], i) => {
    const on = mode === now;
    const b = mk("button", `${on ? look.segOn : look.seg}${i ? "" : ";border-left:0"}`, (on ? "✓ " : "") + name());
    b.type = "button";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", on ? "true" : "false");
    b.setAttribute("data-start-mode", mode);
    b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (!on) pick(mode); });
    row.appendChild(b);
  });
  box.appendChild(row);
  box.appendChild(mk("div", look.line, list.find(([mode]) => mode === now)[2]()
    + (now === "last" ? "" : " " + t("PadSpan doesn't change cleans started in the robovac's own app."))));
  return box;
}
