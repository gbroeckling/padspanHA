// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// What a room scan's plan correction says to the owner, in the page's language (scan_correct.js, scan_lineup.js). The
// server (scan_correct.py WORDS) answers a refusal, a warning or the preview's own line with the sentence's fixed id
// (`why`) and the values it names (`args`: numbers, the owner's own names, a plan with no name as {word}), beside the
// English it says them in. Here each id is worded through t() (the same English as the server's, held by
// tests/test_scan_words.py), so its translation is in i18n/<lang>/lineup2.json. The English page shows the server's own
// English as it came; an answer without an id (an older server) or with one this page doesn't know (a newer server)
// shows the English it came with; a page with older code than the server shows that English too.

const V = new URL(import.meta.url).search;
const I18N = await import(`./i18n.js${V}`);
const { t } = I18N;

// A plan with no name, as a sentence names it where its name would be (scan_correct.NAMELESS). Each is asked for under
// a key of its own, "{nameless}" after the English (filled with nothing, so untranslated it reads as the English):
// i18n.js merges every group into one table by the English, and other screens ask for "a plan" too, so a word under
// the plain English would change theirs as well.
const BARE = { nameless: "" };
const NAMELESS = () => ({ this_plan: t("this plan{nameless}", BARE), that_map: t("That map{nameless}", BARE), a_plan: t("a plan{nameless}", BARE),
  the_plan: t("the plan{nameless}", BARE) });
const ONE_DECIMAL = new Set(["gap_m"]);       // said to a tenth, as the server's English has it

/** The values a sentence names, for the page: a number written the language's way, a plan with no name worded. */
function values(args) {
  const out = {}, lang = I18N.currentLanguage();
  for (const [k, v] of Object.entries(args && typeof args === "object" ? args : {})) {
    if (v && typeof v === "object") out[k] = NAMELESS()[v.word] || "";
    else if (typeof v === "number") out[k] = v.toLocaleString(lang, ONE_DECIMAL.has(k) ? { minimumFractionDigits: 1, maximumFractionDigits: 1 } : undefined);
    else out[k] = String(v == null ? "" : v);
  }
  return out;
}

const WORDS = (a) => ({
  not_scan: t("This plan is not a room scan."),
  no_size: t("This room scan has no size."),
  outline_corner_gap: t("PadSpan couldn't close this scan's outline: two of its walls stop {gap_m} m short of the corner they would meet at, further than a doorway is wide ({passage_m} m at most), so where the room ends isn't known. Line it up by hand instead: lay it over the plan, or tap the same points on both.", a),
  outline_gap: t("PadSpan couldn't close this scan's outline: its walls leave a gap {gap_m} m wide, wider than a doorway ({passage_m} m at most), so where the room ends isn't known. Line it up by hand instead: lay it over the plan, or tap the same points on both.", a),
  outline_stray: t("PadSpan couldn't close this scan's outline: more of its walls stand outside the outline than a room has, so it may be one room of a floor's walls. Line it up by hand instead: lay it over the plan, or tap the same points on both."),
  outline_old_dxf: t("PadSpan couldn't close this scan's outline: it was added by an earlier version of PadSpan, which closed an outline only where the walls meet. This version also closes it across an open passage up to {passage_m} m wide, such as between a kitchen and a living room: import the file again and it may be read. Or line it up by hand instead: lay it over the plan, or tap the same points on both.", a),
  outline_no_room: t("PadSpan couldn't close this scan's outline: its walls don't run round a room. Line it up by hand instead: lay it over the plan, or tap the same points on both."),
  outline_unchecked: t("PadSpan couldn't check this scan's outline: it was added by an earlier version of PadSpan, which didn't check that the outline is the room its walls run round (it could take a piece of furniture for it), and didn't keep the walls to check it now. Import the file again and it will be checked. Or line it up by hand instead: lay it over the plan, or tap the same points on both."),
  size: t("Type each length of the room, such as 4.04 m or 13' 3\"."),
  no_plan: t("Pick a room on a plan of the scan's floor."),
  no_scale: t("That plan has no scale yet. Measure it first, then correct it from the scan."),
  room_not_traced: t("That room is not traced on the plan."),
  rooms_not_touching: t("{rooms}, picked for this scan, aren't traced side by side on {plan}, so they make no one outline to fit it to. Trace them touching (Mapping, Edit, Rooms), or line the scan up by hand.", a),
  stretch_room: t("Fitted to {name}, the room picked for this scan, it would stretch {plan}: a metre would take {lopsided}% more of its picture one way than the other. The plan's picture itself may be stretched: measure it across and down (Mapping, Edit, Measure), line the scan up by hand, or correct it anyway.", a),
  stretch_rooms: t("Fitted to {name}, the rooms picked for this scan, it would stretch {plan}: a metre would take {lopsided}% more of its picture one way than the other. The plan's picture itself may be stretched: measure it across and down (Mapping, Edit, Measure), line the scan up by hand, or correct it anyway.", a),
  poor_match_room: t("This scan and {name}, the room picked for it, share only {match}% of their area once fitted ({usual}% is usual), so the size it gives may be off: the room may be drawn roughly, and one that isn't a rectangle, such as an L, has to be drawn closely. Trace it again (Mapping, Edit, Rooms), line the scan up by hand, or correct it anyway.", a),
  poor_match_rooms: t("This scan and {name}, the rooms picked for it, share only {match}% of their area once fitted ({usual}% is usual), so the size it gives may be off: the room may be drawn roughly, and one that isn't a rectangle, such as an L, has to be drawn closely. Trace it again (Mapping, Edit, Rooms), line the scan up by hand, or correct it anyway.", a),
  not_this_room: t("Fitted to {name}, this scan would stretch {plan}: a metre would take {lopsided}% more of its picture one way than the other. So it may be another room: pick the room the scan is of. If it is this room, the plan's picture itself may be stretched: measure it across and down (Mapping, Edit, Measure), line the scan up by hand, or correct it anyway.", a),
  poor_match: t("This scan and {name} as traced share only {match}% of their area once fitted ({usual}% is usual for the same room), so the size it gives may be wrong. It may be another room, or the room is traced roughly; a room that isn't a rectangle, such as an L, has to be traced closely. Pick the room the scan is of, trace it again (Mapping, Edit, Rooms), line the scan up by hand, or correct it anyway.", a),
  hand_unreadable: t("The line-up sent isn't readable. Start it again."),
  hand_off_picture: t("A point is off the picture. Remove it and tap it again."),
  hand_pick_map: t("Pick the map to line the scan up with."),
  hand_too_many: t("Up to {n} pairs of points can be tied. Remove some.", a),
  hand_stretched: t("Stretched like this, the plan would be more than four times bigger or smaller than it is: that isn't the room. Start the line-up again."),
  hand_lined_too_big: t("Lined up like this, the plan would be more than four times bigger or smaller than it is: that isn't the room. Check the points, or start again."),
  map_not_usable: t("That map isn't on the scan's floor, or has no size yet. Pick another."),
  map_not_pressed: t("Line the scan up with the map you pressed it for."),
  measured_too: t("{name} is measured too, so its size can't change: tie points on it instead.", a),
  points_close: t("The points are too close together, on the scan or on the other map, to say how it lies. Tap them further apart."),
  points_close_scan: t("The points on the scan are too close together, or don't agree, to say the plan's size. Tap them further apart, at corners you can find on both."),
  tick_room: t("Tick at least one room to correct the plan from."),
  tick_plan: t("Tick at least one plan to correct from the scan."),
  rooms_too_different: t("The scan and {rooms} together are too different to be the same rooms. Pick the rooms the scan is of, or line it up by hand.", a),
  plan_rooms_not_touching: t("The rooms on {plan} make no one outline to fit the scan to. Trace them touching (Mapping, Edit, Rooms), or line the scan up by hand.", a),
  plan_rooms_too_different: t("The scan and the rooms on {plan} are too different to be the same rooms. Untick that plan, or line the scan up by hand.", a),
  not_ready: t("PadSpan hasn't finished loading. Try again in a moment."),
  not_loaded: t("PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log."),
  measured_map: t("{plan} can't be resized from a scan: it's a measured map (the robovac's own or another scan), or a plan with no picture. Line the scan up with it by hand instead.", a),
  picked_room_not_traced: t("{room}, the room picked for this scan, isn't traced on {plan}, so the plan can't be checked from it. Trace the room on the plan (Mapping, Edit, Rooms) and check again, or line the scan up by hand.", a),
  picked_rooms_not_traced: t("{rooms}, picked for this scan, isn't traced on {plan}, so the plan can't be checked from the rooms together. Trace it on the plan (Mapping, Edit, Rooms) and check again, or line the scan up by hand.", a),
  room_too_different: t("The scan and this room are too different to be the same room. Pick the room the scan is of."),
  no_room_on_floor: t("No plan of this floor has a room traced that this scan could be. Trace the room on the floor's plan (Mapping, Edit, Rooms), then check again."),
  already_lies: t("This scan already lies where that map has it, so there is nothing to change."),
  already_size: t("This plan already has the size this scan says, so there is nothing to correct."),
  backup_failed: t("The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again."),
  lineup_failed: t("The line-up couldn't be finished, so everything was put back as it was."),
  correction_failed: t("The correction couldn't be finished, so everything was put back as it was."),
  lineup_empty: t("Line the scan up first: drag it over the plan, or tie two points or more."),
  pick_room: t("Pick the room the scan is of."),
  which_way: t("This room could lie either way round on the traced one, and each way gives the plan another size. Pick which way it lies first."),
  pick_outline: t("Choose the room's outline first: the rectangle, as scanned, or as drawn."),
  nothing_to_undo: t("There is no correction from a scan to undo on this plan."),
  moved_since: t("This plan was moved or measured again since it was corrected, so it can't be undone here. Restore the backup made before the correction instead (Manage, Data, Backup & Restore)."),
  plan_gone: t("That plan isn't there any more."),
});

/** What the server said in `r` (an answer, or its warning), in the page's language; with nothing said, `fallback`
 *  (else "Nothing was changed."). */
export function said(r, fallback) {
  if (r && typeof r.why === "string" && I18N.currentLanguage() !== "en") {
    const w = WORDS(values(r.args));
    if (Object.prototype.hasOwnProperty.call(w, r.why)) return w[r.why];
  }
  if (r && typeof r.message === "string" && r.message) return r.message;
  return fallback === undefined ? t("Nothing was changed.") : fallback;
}
