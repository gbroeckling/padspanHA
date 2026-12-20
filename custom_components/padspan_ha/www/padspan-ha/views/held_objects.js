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
 * past 15 minutes, the others always. They are listed after the update's own,
 * each key once, as the list before had them (the server's merges ran over
 * both, as before).
 *
 * Between two openings the screen follows what the server holds, by the
 * update's held_log (followLog), on every update the panel gets (follow, from
 * panel.js _getLiveSnapshot), whether a screen is drawn again or not: a
 * stranger leaving the update (the update marks it held_ts while it is about
 * to) is kept only when the log says it became held; one the log says left
 * the held ones goes; one the update lists again leaves the answer's (the
 * update's copy is the one shown); one the log says became held that the
 * screen has no copy of (it never came through the 2-minute band: a label
 * taken off an old device, a group formed again) has the screen ask again, at
 * most every 30 s; one the server let go by age goes (older than the update's
 * held_since_ts, or past held_shown of them, the oldest first). A screen that
 * missed some of the log (another run, or no update for 30 s: a page in the
 * background, a phone asleep, a restart) keeps what it has on screen, follows
 * the log on from there and asks again at its next drawing (as above, at most
 * every 30 s); that answer replaces the list, and what it kept from before
 * the gap goes unless the answer has it. Any other update is used as it is.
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

/**
 * A held log (the update's held_log: snapshot_builder._held_log) followed from
 * what `h` has seen (h.epoch, h.seq, from its answer's log): {joined: the keys
 * the log has as held, the last entry for a key deciding; joinedNew: those of
 * them logged since h.seq; left: the ones logged as gone since h.seq; missed},
 * and h.seq moves on. `missed` when it had missed some (another run, or
 * entries gone before it saw them): what it holds can't be trusted, and it is
 * followed on from the log's first entry. Without an answer yet (h.epoch
 * null) only `joined`.
 */
export function followLog(h, log) {
  const joined = new Set(), joinedNew = new Set(), left = new Set();
  const ev = (log && Array.isArray(log.events)) ? log.events : [];
  const from = Number(log && log.from) || 0, seq = Number(log && log.seq) || 0;
  const missed = h.epoch != null && !!log && (log.epoch !== h.epoch || h.seq < from - 1);
  if (missed) { h.epoch = log.epoch; h.seq = from - 1; }
  const fresh = h.epoch != null && log && log.epoch === h.epoch && seq >= h.seq;
  for (let n = 0; n < ev.length; n++) {
    const k = ev[n][0], isNew = fresh && from + n > h.seq;
    if (ev[n][1]) { joined.add(k); left.delete(k); if (isNew) joinedNew.add(k); }
    else { joined.delete(k); joinedNew.delete(k); if (isNew) left.add(k); }
  }
  if (fresh) h.seq = seq;
  return { joined, joinedNew, left, missed };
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
    list: null, listKeys: new Set(), at: 0, pending: null, served: [], failedAt: 0, askedAt: 0, reask: false,
    epoch: null, seq: 0, watch: new Map(), kept: new Map(), seen: null });
  const opening = opts.opening != null ? String(opts.opening) : "view:" + st.view + ":" + st._viewVisit;
  const view = st.view;
  const done = onLoad || (() => { if (st.view === view) ctx.actions.renderRooms(); });
  const now = Date.now();
  _follow(h, objModel, now);
  if (h.pending) {
    if (!h.served.includes(opening)) { h.served.push(opening); h.pending.then(done); }
  } else if (!h.served.includes(opening) || (h.list === null && h.failedAt && now - h.failedAt > RETRY_MS)
             || (h.reask && now - h.askedAt > RETRY_MS)) {
    if (!h.served.includes(opening)) h.served.push(opening);
    if (h.served.length > 32) h.served.splice(0, h.served.length - 32);
    h.askedAt = now;
    h.reask = false;
    // Kept from before a missed part of the log: this answer says whether they are still held.
    const doubt = [...h.kept].filter(([, v]) => v.doubt);
    const p = Promise.resolve()
      .then(() => ctx.actions.wsCall("padspan_ha/objects_held", {}))
      .then((res) => {
        const list = Array.isArray(res && res.list) ? res.list : [];
        if (!(res && res.log)) throw new Error("nothing held");   // not an answer (none held then): asked again
        h.list = list;
        h.listKeys = new Set(list.map((o) => o && o.key));
        h.at = Date.now() - 1000 * (Number(res.built_s_ago) || 0);      // its rows' ages are its build's
        h.failedAt = 0;
        h.epoch = res.log ? res.log.epoch : null;
        h.seq = res.log ? Number(res.log.seq) || 0 : 0;
        h.seen = null;                // the update in hand followed again from the answer's log
        for (const [k, v] of doubt) if (h.kept.get(k) === v && !h.listKeys.has(k)) h.kept.delete(k);
      })
      .catch(() => { h.list = null; h.listKeys = new Set(); h.failedAt = Date.now(); });   // none shown, not an earlier opening's
    h.pending = p;
    // The 30 s to the next ask run from when the answer came in: one slower than that
    // (a big list on a slow link) is behind the log, and its own redraw would ask again at once.
    p.then(() => { h.pending = null; h.askedAt = Date.now(); done(); });
  }
  if (!h.list) return objModel;
  const sm = objModel.summary;
  const since = Number(sm.held_since_ts) || 0;
  const room = Number.isFinite(Number(sm.held_shown)) ? Number(sm.held_shown) : Infinity;
  const grown = (o, at) => typeof o.age_s === "number" ? Object.assign({}, o, { age_s: o.age_s + (now - at) / 1000 }) : o;
  const own = objModel.list || [];
  const out = own.slice();
  const shown = new Set(own.map((o) => o && o.key));
  // The held ones, newest first (the answer's are), each key once.
  const kept = [...h.kept.values()].sort((a, b) => (Number(b.o.held_ts) || 0) - (Number(a.o.held_ts) || 0));
  let i = 0, j = 0, n = 0;
  while (n < room && (i < kept.length || j < h.list.length)) {
    const a = i < kept.length ? kept[i] : null, b = j < h.list.length ? h.list[j] : null;
    const takeA = a && (!b || (Number(a.o.held_ts) || 0) >= (Number(b.held_ts) || 0));
    const o = takeA ? a.o : b, at = takeA ? a.at : h.at;
    if (takeA) i++; else j++;
    if (!o || shown.has(o.key) || (Number(o.held_ts) || 0) < since) continue;
    shown.add(o.key);
    out.push(grown(o, at));
    n++;
  }
  return Object.assign({}, objModel, { list: out });
}

/**
 * The update's held log followed (_follow), on every update the panel gets
 * (panel.js _getLiveSnapshot) once a screen has asked for the held strangers:
 * a screen drawn again only on a click finds them as the server holds them.
 */
export function follow(state, objModel) {
  const h = state && state._heldObjects;
  if (h && holdsOld(objModel)) _follow(h, objModel, Date.now());
}

/** Once for each update: its leavers kept when its log says they became held,
 *  what the log says left taken out, what the server let go by age or count
 *  let go of (with or without an answer); a missed part of the log: what is
 *  here stays, asked again (the kept ones until that answer says). */
function _follow(h, objModel, now) {
  const sm = objModel.summary || {};
  if (h.seen === sm) return;
  h.seen = sm;
  const own = objModel.list || [];
  const listed = new Set(own.map((o) => o && o.key));
  const log = followLog(h, sm.held_log);
  if (log.missed) {
    h.reask = true;
    for (const v of h.kept.values()) v.doubt = true;
  }
  for (const [k, v] of h.watch) {
    if (listed.has(k)) continue;
    h.watch.delete(k);
    if (log.joined.has(k)) h.kept.set(k, v);       // the server says it is held now
  }
  for (const o of own) {
    if (!o) continue;
    if (o.held_ts != null) h.watch.set(o.key, { o, at: now });    // about to be held: watched
    else h.watch.delete(o.key);
  }
  // Listed again, or logged as gone: out of the kept ones and the answer's.
  const out = new Set(log.left);
  for (const k of listed) {
    h.kept.delete(k);
    if (h.listKeys.has(k)) out.add(k);
  }
  for (const k of log.left) h.kept.delete(k);
  if (h.list && out.size) {
    h.list = h.list.filter((o) => !out.has(o.key));
    for (const k of out) h.listKeys.delete(k);
  }
  // Held now, and no copy of it here: asked again (at most every 30 s).
  if (h.list) for (const k of log.joinedNew) if (!h.kept.has(k) && !h.listKeys.has(k) && !listed.has(k)) { h.reask = true; break; }
  // What the server let go by age: older than held_since_ts; never more kept than it holds.
  const since = Number(sm.held_since_ts) || 0;
  for (const [k, v] of h.kept) if ((Number(v.o.held_ts) || 0) < since) h.kept.delete(k);
  if (h.list) while (h.list.length && (Number(h.list[h.list.length - 1].held_ts) || 0) < since) h.listKeys.delete(h.list.pop().key);
  const room = Number.isFinite(Number(sm.held_shown)) ? Number(sm.held_shown) : Infinity;
  if (h.kept.size > room) {
    const oldest = [...h.kept.entries()].sort((a, b) => (Number(a[1].o.held_ts) || 0) - (Number(b[1].o.held_ts) || 0));
    for (const [k] of oldest.slice(0, h.kept.size - room)) h.kept.delete(k);
  }
}
