// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Several robot vacuums in one house (robot_fleet.py; the owner, 2026-12-01, by form: up to five). What the robot
// screens share for it:
//
//   which robot   a request names its robot ("robot"), except robot 1's, which names none: a house with one robot
//                 sends exactly what it always did (withRobot)
//   last used     kept per browser (LAST_KEY): the round button on the Atlas opens the card on the robot that is
//                 cleaning, else on this one (chooseRobot); the Mapping block's import is for it too
//   tabs          a row of the robots' names, only with two robots or more (tabsRow): everything below is the
//                 picked robot's
//   Robots        under the card's Setup and results, an administrator's, never on a wall: Add another robot (one of
//                 Home Assistant's vacuums not yet one of them, or a Valetudo address) and Remove this robot (asked
//                 first, in the card's own box). One Robot vacuum add-on covers every robot: nothing here asks for more.
//
// Its words are group robot2. Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill }));

export const MAX_ROBOTS = 5;
export const FIRST = "1";
export const LAST_KEY = "padspan_robot_last";
// What a robot does while it counts as "cleaning" for the round button's choice.
const CLEANING = ["cleaning", "moving", "returning"];

/** The robot last used in this browser ("1" when none, or the browser keeps nothing). */
export function lastRobot(){
  try { const v = localStorage.getItem(LAST_KEY); return v && /^[1-5]$/.test(v) ? v : FIRST; } catch (_) { return FIRST; }
}

/** Keep a robot as the last used in this browser. */
export function rememberRobot(id){
  try { localStorage.setItem(LAST_KEY, String(id || FIRST)); } catch (_) { /* a browser that keeps nothing */ }
}

/** A request's data for a robot: robot 1's as it always was (no "robot"), another's with its id. */
export function withRobot(robot, data){
  const d = { ...(data || {}) };
  if (robot && String(robot) !== FIRST) d.robot = String(robot);
  return d;
}

/** The robot to open: one that is cleaning (the first), else the last used when it is one of them, else robot 1.
 *  robots: [{id, status}] (robot_vacuum_atlas's "robots", the status's "fleet"). */
export function chooseRobot(robots, last){
  const list = Array.isArray(robots) ? robots.filter(r => r && r.id) : [];
  const busy = list.find(r => CLEANING.includes(r.status));
  if (busy) return String(busy.id);
  if (list.some(r => String(r.id) === String(last))) return String(last);
  return FIRST;
}

/** Two robots or more in this list (only then do tabs show). */
export const several = (robots) => Array.isArray(robots) && robots.filter(r => r && r.id).length > 1;

/**
 * The row of robot tabs, or null with fewer than two robots. mk(tag, style, text) the host's maker; styles {btn,
 * primary, row}; current the robot shown; pick(id) the host's switch.
 */
export function tabsRow(mk, styles, robots, current, pick){
  if (!several(robots)) return null;
  const row = mk("div", `${styles.row};margin:4px 0 8px`);
  row.setAttribute("role", "tablist");
  row.setAttribute("aria-label", t("Robovacs"));
  row.setAttribute("data-robot-tabs", "");
  for (const r of robots) {
    if (!r || !r.id) continue;
    const on = String(r.id) === String(current);
    const b = mk("button", on ? styles.primary : styles.btn, String(r.name || t("Robovac {n}", { n: r.id })));
    b.type = "button";
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", on ? "true" : "false");
    b.setAttribute("data-robot-tab", String(r.id));
    b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (!on) pick(String(r.id)); });
    row.appendChild(b);
  }
  return row;
}

// Adding or removing refused (robot_fleet.FleetRefused, ws_robot_fleet.py), in words.
export const FLEET_REFUSED = {
  fleet_full: () => t("PadSpan takes up to {n} robovacs in a house.", { n: MAX_ROBOTS }),
  already_added: () => t("That robovac is already set up in PadSpan."),
  not_vacuum: () => t("Pick one of Home Assistant's vacuums."),
  invalid: () => t("Pick one of Home Assistant's vacuums, or give a Valetudo address starting with http:// or https://."),
  bad_login: () => t("Put the user and password in their own boxes, not in the address."),
  first_robot: () => t("The first robovac stays: unlink it on its own card instead."),
  unknown_robot: () => t("That robovac is no longer set up in PadSpan."),
};

/**
 * The card's "Robots" part, under Setup and results (an administrator's; the card never draws it on a wall).
 * kit   the card's pieces {mk, button, C, raw (a request naming no robot), toast, ask}
 * s     the robot's status (its "fleet", with two robots or more)
 * robot the robot shown
 * open(id) the card on that robot (after an add, its new robot; after a remove, robot 1)
 * st    the card's state (st.adding: the add part open; st.choices: Home Assistant's vacuums to add)
 */
export function fleetPart(kit, s, robot, open, st){
  const { mk, button, C } = kit;
  const fleet = s && Array.isArray(s.fleet) ? s.fleet : [];
  const count = Math.max(1, fleet.length);
  const box = mk("div");
  box.setAttribute("data-robovac", "robots");
  box.appendChild(mk("div", C.h, t("Robovacs")));
  const said = (e) => (FLEET_REFUSED[e && e.code] ? FLEET_REFUSED[e.code]() : String((e && e.message) || e || ""));
  const row = mk("div", C.row);
  if (count < MAX_ROBOTS) {
    row.appendChild(button(st.adding ? t("Close") : t("Add another robovac"), async () => {
      st.adding = !st.adding;
      if (st.adding && !st.choices) {
        try { st.choices = ((await kit.raw("robot_fleet", { choices: true })) || {}).choices || []; }
        catch (e) { st.choices = []; kit.toast(said(e), true); }
      }
      kit.redraw();
    }));
  }
  const me = fleet.find(r => String(r.id) === String(robot));
  if (String(robot) !== FIRST) {
    row.appendChild(button(t("Remove this robovac"), async () => {
      const name = (me && me.name) || t("Robovac {n}", { n: robot });
      const q = t("Remove {name} from PadSpan? Its link, presets, runs and settings in PadSpan are deleted; points it added to calibration stay. The robovac itself is not changed.", { name });
      if ((await kit.ask(q, t("Remove"))) !== true) return;
      try { await kit.raw("robot_fleet_remove", { robot: String(robot) }); kit.toast(t("Removed: {name}", { name })); open(FIRST); }
      catch (e) { kit.toast(said(e), true); }
    }));
  }
  box.appendChild(row);
  box.appendChild(mk("div", C.muted, count >= MAX_ROBOTS ? t("This house has the most robovacs PadSpan takes ({n}).", { n: MAX_ROBOTS })
    : t("Up to {n} robovacs, each with its own card, presets and settings. One Robot vacuum add-on covers them all.", { n: MAX_ROBOTS })));
  if (!st.adding || count >= MAX_ROBOTS) return box;
  const add = async (data) => {
    try {
      const r = await kit.raw("robot_fleet_add", data);
      const got = (r && r.robot) || {};
      st.adding = false; st.choices = null;
      kit.toast(t("Added: {name}", { name: got.name || "" }));
      if (got.id) open(String(got.id));
    } catch (e) { kit.toast(said(e), true); }
  };
  const list = st.choices || [];
  if (list.length) {
    box.appendChild(mk("div", "font-size:12px;font-weight:600;margin-top:6px", t("In Home Assistant")));
    const pick = mk("div", C.row);
    for (const c of list) {
      const b = button(String(c.name || c.entity_id), () => add({ entity_id: c.entity_id }));
      b.setAttribute("data-robot-add", String(c.entity_id));
      pick.appendChild(b);
    }
    box.appendChild(pick);
  } else if (st.choices) {
    box.appendChild(mk("div", C.muted, t("Home Assistant has no other vacuum.")));
  }
  box.appendChild(mk("div", "font-size:12px;font-weight:600;margin-top:6px", t("A robovac running Valetudo: its address")));
  const arow = mk("div", C.row), url = mk("input", C.input);
  url.type = "text"; url.placeholder = "http://192.168.1.51";
  url.addEventListener("keydown", (e) => e.stopPropagation());
  arow.append(url, button(t("Add"), () => add({ url: url.value.trim() }), true));
  box.appendChild(arow);
  return box;
}
