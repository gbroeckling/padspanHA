// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * A big Bluetooth crowd (snapshot_builder.py HOLD_STRANGERS_OVER, issue #91):
 * the live update leaves out the strangers not heard for 15 minutes, and
 * objects.summary.held_old says how many (the counts include them). Every
 * screen that lists them asks for them (padspan_ha/objects_held) once each
 * time it is opened, never on the 5 s update: Objects and the Overview's All
 * objects while their age slider is past 15 minutes, the others always. Each
 * key is listed once, the update's own first; the answer's merges are laid
 * over the listed devices they changed, as the list had them before. A
 * stranger that leaves the update while the screen is open is kept until the
 * next opening asks again. Any other update is used as it is.
 */
export const AROUND_NOW_S = 900;
// A stranger this old in the update is kept when it leaves it (it is being held back).
const LEAVING_S = AROUND_NOW_S - 120;

/** Whether this update leaves strangers out. */
export function holdsOld(objModel) {
  return !!(objModel && objModel.summary && objModel.summary.held_old > 0);
}

/** Whether the age slider (ctx.state.objAgeMax) wants the held strangers. */
export function wantsOld(ctx, objModel) {
  return holdsOld(objModel) && Number(ctx.state.objAgeMax) > AROUND_NOW_S;
}

/** The count of everything the update stands for: its list and the strangers it leaves out. */
export function totalCount(objModel, listed) {
  return listed + ((objModel && objModel.summary && Number(objModel.summary.held_old)) || 0);
}

const _stranger = (o) => !!o && (o.kind === "ble" || o.kind === "ibeacon") && !o.identified && !o.user_label;

/**
 * The objects model with the held strangers listed too. `opts.always`: wanted
 * whatever the slider says (a screen that lists every device). `opts.opening`:
 * which opening this is (default: this visit to the view); the strangers are
 * asked for once in each. `onLoad` (default: draw the view again, if still on
 * it) once the answer is in. `objModel` itself when nothing is wanted.
 */
export function withHeld(ctx, objModel, onLoad, opts = {}) {
  if (!holdsOld(objModel) || !(opts.always || wantsOld(ctx, objModel))) return objModel;
  const h = ctx.state._heldObjects || (ctx.state._heldObjects = { list: null, merged: {}, at: 0, asking: false, opening: null, leaving: new Map() });
  const opening = opts.opening != null ? String(opts.opening) : "view:" + ctx.state.view + ":" + ctx.state._viewVisit;
  if (!h.asking && h.opening !== opening) {
    h.asking = true;
    h.opening = opening;
    const view = ctx.state.view;
    const done = onLoad || (() => { if (ctx.state.view === view) ctx.actions.renderRooms(); });
    Promise.resolve()
      .then(() => ctx.actions.wsCall("padspan_ha/objects_held", {}))
      .then((res) => {
        h.list = Array.isArray(res && res.list) ? res.list : [];
        h.merged = (res && res.merged && typeof res.merged === "object") ? res.merged : {};
        h.at = Date.now();
        h.leaving = new Map();        // the answer has them now
      })
      .catch(() => {})                                // asked again at the next opening
      .finally(() => { h.asking = false; done(); });
  }
  const now = Date.now();
  const own = objModel.list || [];
  const listed = new Set();
  for (const o of own) {
    if (!o) continue;
    listed.add(o.key);
    if (_stranger(o) && typeof o.age_s === "number" && o.age_s >= LEAVING_S) h.leaving.set(o.key, { o, at: now });
  }
  if (!h.list) return objModel;
  const grown = (o, at) => typeof o.age_s === "number" ? Object.assign({}, o, { age_s: o.age_s + (now - at) / 1000 }) : o;
  const shown = new Set(listed);
  const out = own.map((o) => (o && h.merged[o.key]) ? Object.assign({}, o, h.merged[o.key]) : o);
  for (const o of h.list) {
    if (o && !shown.has(o.key)) { shown.add(o.key); out.push(grown(o, h.at)); }
  }
  for (const [key, v] of h.leaving) {
    if (!shown.has(key)) { shown.add(key); out.push(grown(v.o, v.at)); }
  }
  return Object.assign({}, objModel, { list: out });
}
