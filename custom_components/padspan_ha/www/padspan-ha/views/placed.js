// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// How a device's spot was found, in words. Until 2026-12-14 every screen said "Calibrated 94%" whatever had placed it:
// the number is mostly the receivers' own solve's, filed under the calibration match's name, and it read 94 to 100 %
// for a parked car drawn on the wrong floor. Now the percentage shows only where the spot comes from the owner's
// calibration points (it is how well they match); a spot worked out from the receivers alone says that, with no number;
// and where the two put the device on different floors, that comes first. So does a room the signal map measured with
// rooms right above or below it that it never did, while that floor's receivers hear the device as well (2026-12-22): a
// phone in one of those reads as one in this room, and the map named this room as if it were sure. Its room stays; the
// line names the rooms it may be in as well.
//
//   o.placed_by    "points" | "receivers" | "map"  (presence_coordinator._placed): what placed it
//   o.floor_split  true: its floor is unsure: the calibration points say another one than the receivers, or o.floor_or
//   o.floor_or     [{floor_id, room}]: the rooms right above and below its room that the signal map never measured,
//                  where that floor's receivers hear it as well as its own floor's (held: shown after 45 s of it, gone
//                  a minute after it ends; presence_coordinator._floor_unsure_hold)
//   o.radar_spot   true: a radar's distance set the spot shown, in the room Bluetooth chose (subzones.radar_overlay)
//
// Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`)).catch(() => ({ t: _fill }));

const GOOD = "#52b788", FAIR = "#f59e0b", POOR = "#f87171", PLAIN = "#9fb3a6", NONE = "#64748b";
const pctOf = (o) => Math.round((Number(o && o.knn_confidence) || 0) * 100);
const colourOf = (pct) => (pct >= 60 ? GOOD : pct >= 30 ? FAIR : POOR);

function unsureLine(o) {
  const alt = (Array.isArray(o.floor_or) ? o.floor_or : []).map((a) => a && a.room).filter(Boolean);
  if (!alt.length) return t("Floor unsure: your calibration points say another floor");
  // The rooms the map never measured, with no room of its own to name beside them: only where else it may be.
  if (!o.room) return alt.length === 1 ? t("Floor unsure: maybe {other}", { other: alt[0] })
    : t("Floor unsure: maybe {other} or {third}", { other: alt[0], third: alt[1] });
  return alt.length === 1 ? t("Floor unsure: {room} or {other}", { room: o.room, other: alt[0] })
    : t("Floor unsure: {room}, {other} or {third}", { room: o.room, other: alt[0], third: alt[1] });
}

/** One line for a card, a row or a tooltip: {text, colour}; text "" for a device with no spot. */
export function placedLine(o) {
  if (!o || typeof o.x_m !== "number" || typeof o.y_m !== "number") return { text: "", colour: NONE };
  if (o.floor_split === true) return { text: unsureLine(o), colour: FAIR };
  if (o.radar_spot === true) return { text: t("Spot set by a radar's distance"), colour: GOOD };
  if (o.placed_by === "points") return { text: t("Matches your calibration points: {pct}%", { pct: pctOf(o) }), colour: colourOf(pctOf(o)) };
  if (o.placed_by === "map") return { text: t("Followed on your home's signal map"), colour: GOOD };
  return { text: o.placed_by === "receivers" ? t("Placed from what the receivers hear") : "", colour: PLAIN };
}

/** The word under a device on a map: {text, colour, poor}. poor: its spot is worth a warning ring. */
export function placedWord(o) {
  if (!o || typeof o.x_m !== "number" || typeof o.y_m !== "number") return { text: t("Room only"), colour: NONE, poor: true };
  if (o.floor_split === true) return { text: t("Floor unsure"), colour: FAIR, poor: true };
  if (o.radar_spot === true) return { text: t("By radar"), colour: GOOD, poor: false };
  if (o.placed_by === "points") return { text: `${pctOf(o)}%`, colour: colourOf(pctOf(o)), poor: pctOf(o) < 30 };
  return { text: o.placed_by === "map" ? t("By the map") : t("By signal"), colour: PLAIN, poor: false };
}
