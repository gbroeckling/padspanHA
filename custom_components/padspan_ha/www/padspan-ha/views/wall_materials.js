// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// What a signal wall is made of, for every view: each material word with the
// dB a new wall of it starts at and its class. materials.py WALLS is the same
// list for the server, with where each number comes from
// (tests/test_wall_materials.py holds them alike). A wall keeps its own dB once
// drawn; the word says what it is and how the 3D house draws it (glass is a
// window). The Map's wall tools offer these (maps.js), Live Aboard reads them
// (live_aboard_house.js barrierKind), the doors too (door_types.js).
//
// Imports nothing and draws nothing; node runs it as it is.

/** word: [dB a new wall of it starts at, its class]. */
export const WALLS = Object.freeze({
  stud: [3, "interior"],
  exterior: [8, "exterior"],
  exterior_efficient: [16, "exterior"],
  brick: [4, "masonry"],
  concrete: [8, "masonry"],
  glass: [3, "glass"],
  glass_low_e: [15, "glass"],
  metal: [12, "metal"],
  custom: [6, "other"],
  open: [0, ""],
});
/** The order the wall tools offer them: no wall, then light to heavy, the owner's own number last. */
export const PICK_ORDER = Object.freeze(["open", "stud", "glass", "brick", "exterior", "concrete", "metal",
                                         "glass_low_e", "exterior_efficient", "custom"]);
/** A line's colour on the flat map, by word. */
export const COLOURS = Object.freeze({
  metal: "#ef4444", concrete: "#f97316", brick: "#eab308", custom: "#a855f7", open: "#38bdf8",
  stud: "#94a3b8", exterior: "#84cc16", exterior_efficient: "#14b8a6", glass: "#7dd3fc", glass_low_e: "#0ea5e9",
});

const word = (m) => String(m || "").trim().toLowerCase();
/** The dB a new wall of this word starts at, or null for a word not in the list. */
export const wallDb = (m) => (Object.prototype.hasOwnProperty.call(WALLS, word(m)) ? WALLS[word(m)][0] : null);
/** A wall's class: "" for an open edge, "other" for a word not in the list. */
export const wallClass = (m) => (Object.prototype.hasOwnProperty.call(WALLS, word(m)) ? WALLS[word(m)][1] : "other");
/** Glass, clear or low-E: drawn as a window. */
export const isGlass = (m) => wallClass(m) === "glass";
