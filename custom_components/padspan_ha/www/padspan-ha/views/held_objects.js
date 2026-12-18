// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * A big Bluetooth crowd (snapshot_builder.py HOLD_STRANGERS_OVER, issue #91):
 * the live update leaves out the strangers not heard for 15 minutes, and
 * objects.summary.held_old says how many (the counts include them). The
 * Objects and Overview lists ask for them (padspan_ha/objects_held) while
 * their age slider is past 15 minutes, list them after the update's own (each
 * key once, the update's first) and ask again a minute later while they still
 * want them. Any other update is used as it is.
 */
export const AROUND_NOW_S = 900;
const ASK_AGAIN_MS = 60000;

/** Whether this update leaves strangers out. */
export function holdsOld(objModel) {
  return !!(objModel && objModel.summary && objModel.summary.held_old > 0);
}

/** Whether the age slider (ctx.state.objAgeMax) wants the held strangers. */
export function wantsOld(ctx, objModel) {
  return holdsOld(objModel) && Number(ctx.state.objAgeMax) > AROUND_NOW_S;
}

/**
 * The objects model with the held strangers listed too, while the slider
 * wants them. Asks for them when there are none yet or the last answer is a
 * minute old, and calls `onLoad` (default: draw the view again) once the
 * answer is in. `objModel` itself otherwise.
 */
export function withHeld(ctx, objModel, onLoad) {
  if (!wantsOld(ctx, objModel)) return objModel;
  const h = ctx.state._heldObjects || (ctx.state._heldObjects = { list: null, at: 0, asking: false });
  if (!h.asking && Date.now() - h.at > ASK_AGAIN_MS) {
    h.asking = true;
    Promise.resolve()
      .then(() => ctx.actions.wsCall("padspan_ha/objects_held", {}))
      .then((res) => { h.list = Array.isArray(res && res.list) ? res.list : []; })
      .catch(() => {})                          // asked again a minute later
      .finally(() => { h.at = Date.now(); h.asking = false; (onLoad || ctx.actions.renderRooms)(); });
  }
  if (!h.list || !h.list.length) return objModel;
  const listed = new Set((objModel.list || []).map((o) => o && o.key));
  const grown = (Date.now() - h.at) / 1000;    // the answer's ages were as of then
  const more = [];
  for (const o of h.list) {
    if (o && !listed.has(o.key)) more.push(typeof o.age_s === "number" ? Object.assign({}, o, { age_s: o.age_s + grown }) : o);
  }
  return Object.assign({}, objModel, { list: (objModel.list || []).concat(more) });
}
