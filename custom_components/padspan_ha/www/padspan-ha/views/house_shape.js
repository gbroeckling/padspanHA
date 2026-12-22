// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The drawn house's shape in positioning (house_shape.py, 2026-12-21): the three Positioning Choices' rows for
// Settings → Tracking (settings.js puts them in its card), and a device's height class in its own window (panel.js
// _showObjectDetail). Each choice is used only where the house's own test finds it better; Calibration → Model says
// what it found.
//
//   choiceRows()                         [[settings key, label, help], ...] for the Positioning Choices card
//   heightRow(el, obj, settings, save)   the device window's "Height" row: a select of device_heights' classes,
//                                        save({device_heights}) with the whole map; null for a thing that has none
//   HEIGHT_CLASSES                       the classes, as device_heights.CLASSES
//   modelLines(radio)                    Calibration → Model's words for what the house's own test said of each
//                                        choice switched on (fabric_refresh.summary: "floor_loss", "heights", "stairs")
//
// Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: _fill }));

export const HEIGHT_CLASSES = ["carried", "floor", "table", "ceiling"];

/** The three choices, off by default (settings_store: positioning_floor_loss, positioning_heights, positioning_stairs). */
export function choiceRows() {
  return [
    ["positioning_floor_loss", t("Count a floor only where there is one"),
     t("Between floors, PadSpan takes the same 10 dB off a receiver's reading for every floor, even where there is no floor: an open stairwell, or the space over a room that rises into the floor above. With this on, a floor counts only where the line from the receiver to the device really goes through one (your stairs and your rooms' heights say where there is none), and how much a floor takes is learned from your calibration points. PadSpan uses it only where its own test on your calibration points finds it clearly better, and asks again when they change. Calibration → Model says what it found. Off by default.")],
    ["positioning_heights", t("Use room raises and how each device is kept"),
     t("PadSpan works out distances as if every device were carried 1 m above its floor, and a raised or sunk room as level with its floor. With this on, a room's raise counts for the devices and receivers in it, and each device's height comes from how it is kept: carried, on the floor (a robovac's tag, unless you choose), on a table or shelf, or on the ceiling. Set that in the device's own window. PadSpan uses it only where its own test on your calibration points finds it clearly better. Off by default.")],
    ["positioning_stairs", t("The stairs are the way between floors"),
     t("People change floors on the stairs. With this on, a device that was just at the stairs you drew in Live Aboard changes floor as before; one that was not changes floor once the readings have said the other floor for three times Room Change Delay (about three and a half after it moved). It never refuses: a stair it missed is made up for once the readings have held. A robovac's tag climbs no stairs, so it always waits. PadSpan uses it only where the robovac's own cleans show it puts the robovac on its right floor more often. Only the robovac is tested: whether it holds back a person's real floor change is not. Off by default.")],
  ];
}

// The set that decides (fabric_judge.deciding): the owner's spots where there are ten, else the robovac's.
const _deciding = (s) => (s && s.own && s.own.spots >= 10 ? s.own : s && s.robot && s.robot.spots >= 20 ? s.robot : null);

/** One sentence each for the choices switched on, "" with none. */
export function modelLines(r) {
  if (!r) return "";
  const out = [];
  const spots = (name, a) => {
    if (!a) return;
    if (a.why === "too_few" || !a.after) { out.push(t("{name}: too few calibration spots to test.", { name })); return; }
    const now = _deciding(a.after), was = _deciding(a.before);
    if (!now || !was) return;
    out.push(t("{name}, on {m} spots it had not seen: {a} in the right room, {b} without it.", { name, m: now.room_spots, a: now.rooms_right, b: was.rooms_right })
      + " " + (a.use ? t("That is clearly better, so PadSpan uses it.") : t("That is not clearly better, so PadSpan goes on without it.")));
  };
  spots(t("Counting a floor only where there is one"), r.floor_loss);
  if (r.floor_loss && r.floor_loss.learnt != null) {
    // from_fit false: too few readings through a floor to learn its value, so the prior is what is used.
    out.push(r.floor_loss.from_fit === false
      ? t("Too few of your calibration readings go through a floor to learn what one takes here, so PadSpan counts the usual {db} dB.", { db: r.floor_loss.learnt })
      : t("A floor takes about {db} dB here, by your calibration points.", { db: r.floor_loss.learnt }));
  }
  spots(t("Room raises and device heights"), r.heights);
  if (r.heights && r.heights.with_floor_loss) out.push(t("Room raises and device heights were tested together with counting a floor only where there is one, as the two would run."));
  const s = r.stairs;
  if (s) {
    if (s.why === "too_few") out.push(t("The stairs between floors: too few robovac cleans to test."));
    else out.push(t("The stairs between floors, on {n} of the robovac's polls in {c} cleans over {d} days: on its right floor {a} times with it, {b} without; it put {f} right and held back {h} that were right.",
                    { n: s.polls, c: s.cleans, d: s.days, a: s.after, b: s.before, f: s.fixed, h: s.held })
      + " " + (s.use ? t("That is clearly better, so PadSpan uses it.") : t("That is not clearly better, so PadSpan goes on without it.")));
    out.push(t("Only the robovac is tested: whether it holds back a person's real floor change is not."));
  }
  return out.join(" ");
}

/** A device's "Height" row, for its own window; null for one that is not a Bluetooth device PadSpan places. */
export function heightRow(el, obj, settings, save) {
  const key = obj && obj.key ? String(obj.key) : "";
  if (!key || !["ble", "private_ble", "ibeacon"].includes(obj.kind)) return null;
  const map = settings && settings.device_heights && typeof settings.device_heights === "object" ? settings.device_heights : {};
  const now = HEIGHT_CLASSES.includes(map[key]) ? map[key] : "";
  const words = { "": t("As PadSpan guesses (carried; a robovac's tag on the floor)"), carried: t("Carried"),
                  floor: t("On the floor"), table: t("On a table or shelf"), ceiling: t("On the ceiling") };
  const sel = el("select", { "data-height": key, style: "max-width:100%" },
    ["", ...HEIGHT_CLASSES].map((v) => { const o = el("option", { value: v }, words[v]); if (v === now) o.setAttribute("selected", ""); return o; }));
  sel.value = now;
  const said = el("div", { class: "muted", style: "font-size:11px;margin-top:4px" },
    settings && settings.positioning_heights === true
      ? t("Used while PadSpan's own test finds room raises and device heights better (Calibration → Model).")
      : t("Used only with Settings → Tracking → Positioning Choices → \"Use room raises and how each device is kept\" on."));
  sel.addEventListener("change", async () => {
    const next = { ...map };
    if (sel.value) next[key] = sel.value; else delete next[key];
    try { await save({ device_heights: next }); } catch (e) { sel.value = now; }
  });
  return el("div", { "data-part": "device-height" }, [
    el("div", { style: "font-weight:600;margin-bottom:4px" }, t("Height")), sel, said,
  ]);
}
