// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * A big Bluetooth crowd (snapshot_builder.py HOLD_STRANGERS_OVER, issue #91):
 * the live update leaves out the strangers not heard for 15 minutes;
 * objects.summary.held_old says how many rows, and the counts are the ones
 * the list before gave. Every screen that lists them asks for them
 * (padspan_ha/objects_held) once each time it is opened, never on the 5 s
 * update: Objects and the Overview's All objects while their age slider is
 * past 15 minutes, the others always. They are listed as the list before had
 * them: each key once, the update's own first, the answer's merges laid over
 * the listed devices they changed (a newer value in the update wins), the
 * listed devices a held row took left out.
 *
 * Between two openings the screen follows what the server holds: a stranger
 * leaving the update for the held ones (the update marks it held_ts while it
 * is about to) is kept; one the server has let go goes (older than the
 * update's held_since_ts, or past held_shown, the oldest first). A failed
 * answer shows none, and is asked for again 30 s later or at the next opening.
 * Any other update is used as it is.
 */
export const AROUND_NOW_S = 900;
const RETRY_MS = 30000;

/** Whether this update leaves strangers out. */
export function holdsOld(objModel) {
  return !!(objModel && objModel.summary && objModel.summary.held_old > 0);
}

/** Whether the age slider (ctx.state.objAgeMax) wants the held strangers. */
export function wantsOld(ctx, objModel) {
  return holdsOld(objModel) && Number(ctx.state.objAgeMax) > AROUND_NOW_S;
}

/** The count the list before gave, with `listed` of the update's own devices
 *  counted: what the update's list leaves out is in its summary.total. */
export function totalCount(objModel, listed) {
  if (!holdsOld(objModel)) return listed;
  return listed + Math.max(0, (Number(objModel.summary.total) || 0) - ((objModel.list || []).length));
}

const _same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** A listed device with the answer's merge laid over it: a field the update
 *  hasn't changed since the answer takes the merge's value; one it has keeps
 *  the update's, with what the merge added to a list or a map. */
export function overlay(o, m) {
  if (!m || !m.now) return o;
  const out = Object.assign({}, o);
  for (const f of Object.keys(m.now)) {
    const was = m.was ? m.was[f] : undefined, now = m.now[f], live = o[f];
    if (_same(live, was)) out[f] = now;
    else if (Array.isArray(live) && Array.isArray(now)) {
      const add = now.filter((x) => !(Array.isArray(was) && was.some((y) => _same(x, y))) && !live.some((y) => _same(x, y)));
      out[f] = f === "all_addresses" ? live.concat(add).sort() : live.concat(add);
    } else if (live && now && typeof live === "object" && typeof now === "object") {
      out[f] = Object.assign({}, now, live);
    }
  }
  return out;
}

/**
 * The objects model with the held strangers listed too. `opts.always`: wanted
 * whatever the slider says (a screen that lists every device). `opts.opening`:
 * which opening this is (default: this visit to the view); the strangers are
 * asked for once in each. `onLoad` (default: draw the view again, if still on
 * it) once the answer is in, also for an opening that found one on its way.
 * `objModel` itself when nothing is wanted.
 */
export function withHeld(ctx, objModel, onLoad, opts = {}) {
  if (!holdsOld(objModel) || !(opts.always || wantsOld(ctx, objModel))) return objModel;
  const st = ctx.state;
  const h = st._heldObjects || (st._heldObjects = {
    list: null, merged: {}, absorbed: new Set(), at: 0, pending: null, served: [], failedAt: 0, leaving: new Map() });
  const opening = opts.opening != null ? String(opts.opening) : "view:" + st.view + ":" + st._viewVisit;
  const view = st.view;
  const done = onLoad || (() => { if (st.view === view) ctx.actions.renderRooms(); });
  const now = Date.now();
  if (h.pending) {
    if (!h.served.includes(opening)) { h.served.push(opening); h.pending.then(done); }
  } else if (!h.served.includes(opening) || (h.list === null && h.failedAt && now - h.failedAt > RETRY_MS)) {
    if (!h.served.includes(opening)) h.served.push(opening);
    if (h.served.length > 32) h.served.splice(0, h.served.length - 32);
    const p = Promise.resolve()
      .then(() => ctx.actions.wsCall("padspan_ha/objects_held", {}))
      .then((res) => {
        h.list = Array.isArray(res && res.list) ? res.list : [];
        h.merged = (res && res.merged && typeof res.merged === "object") ? res.merged : {};
        h.absorbed = new Set(Array.isArray(res && res.absorbed) ? res.absorbed : []);
        h.at = Date.now();
        h.failedAt = 0;
        h.leaving = new Map();        // the answer has them now
      })
      .catch(() => { h.list = null; h.failedAt = Date.now(); });   // none shown, not an earlier opening's
    h.pending = p;
    p.then(() => { h.pending = null; done(); });
  }
  const own = objModel.list || [];
  const listed = new Set();
  for (const o of own) {
    if (!o) continue;
    listed.add(o.key);
    if (o.held_ts != null) h.leaving.set(o.key, { o, at: now });     // about to be held: kept when it leaves
    else h.leaving.delete(o.key);
  }
  if (!h.list) return objModel;
  const sm = objModel.summary;
  const since = Number(sm.held_since_ts) || 0;
  const room = Number.isFinite(Number(sm.held_shown)) ? Number(sm.held_shown) : Infinity;
  const grown = (o, at) => typeof o.age_s === "number" ? Object.assign({}, o, { age_s: o.age_s + (now - at) / 1000 }) : o;
  const out = [];
  for (const o of own) {
    if (!o || h.absorbed.has(o.key)) continue;                         // a held row took it, as the list before had it
    out.push(h.merged[o.key] ? overlay(o, h.merged[o.key]) : o);
  }
  // The held rows, newest first (the answer's are), each key once, none the
  // server has let go: older than held_since_ts, or past held_shown of them.
  const leaving = [...h.leaving.entries()]
    .filter(([k, v]) => !listed.has(k) && (Number(v.o.held_ts) || 0) >= since)
    .sort((a, b) => (Number(b[1].o.held_ts) || 0) - (Number(a[1].o.held_ts) || 0));
  for (const [k, v] of h.leaving) if ((Number(v.o.held_ts) || 0) < since) h.leaving.delete(k);
  for (const [k] of leaving.slice(room)) h.leaving.delete(k);          // never more than the server holds
  const shown = new Set(listed);
  let i = 0, j = 0, n = 0;
  while (n < room && (i < leaving.length || j < h.list.length)) {
    const a = i < leaving.length ? leaving[i][1] : null, b = j < h.list.length ? h.list[j] : null;
    const takeA = a && (!b || (Number(a.o.held_ts) || 0) >= (Number(b.held_ts) || 0));
    const o = takeA ? a.o : b, at = takeA ? a.at : h.at;
    if (takeA) i++; else j++;
    if (!o || shown.has(o.key)) continue;
    if ((Number(o.held_ts) || 0) < since) { if (!takeA) break; continue; }     // the answer's are newest first
    shown.add(o.key);
    out.push(grown(o, at));
    n++;
  }
  // The answer's tail the server has let go of: not kept.
  while (h.list.length && (Number(h.list[h.list.length - 1].held_ts) || 0) < since) h.list.pop();
  return Object.assign({}, objModel, { list: out });
}
