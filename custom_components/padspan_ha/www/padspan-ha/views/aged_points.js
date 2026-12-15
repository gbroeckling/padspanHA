// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Calibration points taken when other receivers were in use (the owner, 2026-12-14): Calibration's list marks them and
// one line counts them. It only says so: nothing here changes, weights, sorts or removes a point.
//
// Which receivers were in use when is worked out from the points themselves: from a week before the first point that
// heard a receiver until a week after the last one, or until now for one still in the house. One that no point ever
// heard says nothing either way: it may be new, or only out of reach. A pinned beacon's own points ([auto], PadSpan's) are such evidence, but are not judged: PadSpan
// keeps replacing them.

const DAY_MS = 86400000;
export const AROUND_DAYS = 7;
export const DIFFERENT_SHARE = 0.25;
export const DIFFERENT_MIN = 2;
export const OWN_GONE_SHARE = 0.5;

const _auto = (p) => String((p && p.label) || "").startsWith("[auto]");
const _heard = (p) => [...new Set(((p && p.scanner_readings) || []).map(r => r && r.source).filter(Boolean).map(String))];
const _day = (p) => { const ms = Date.parse((p && p.collected_at) || ""); return Number.isFinite(ms) ? Math.floor(ms / DAY_MS) : null; };

/**
 * A point is aged when at least 2 receivers, and at least a quarter of all those in use around its day (a week either way)
 * or now, were in use only then or only now, or when at least half of the receivers it heard itself are gone.
 *
 * points: calibration's points; radios: the snapshot's receivers (the house's now, those switched off in PadSpan too).
 * Returns null when it can't be told (no points, or no receivers reporting), else
 *   marks    Map of point id -> {aged, undated, heard, still, never}: how many receivers heard it, how many of those are
 *            still in the house, and how many of today's it never heard (undated: it holds no time, so it is not judged)
 *   aged, undated, total, auto    counts; total leaves out the automatic points (auto)
 */
export function agedPoints(points, radios) {
  const pts = (Array.isArray(points) ? points : []).filter(p => p && typeof p === "object");
  const now = new Set((Array.isArray(radios) ? radios : []).map(r => r && r.source).filter(Boolean).map(String));
  if (!pts.length || !now.size) return null;
  const span = new Map();                   // receiver -> [the first day any point heard it, the last]
  for (const p of pts) {
    const d = _day(p);
    if (d === null) continue;
    for (const s of _heard(p)) {
      const e = span.get(s);
      if (!e) span.set(s, [d, d]);
      else { if (d < e[0]) e[0] = d; if (d > e[1]) e[1] = d; }
    }
  }
  const others = new Map();                 // day -> whether other receivers were in use around it
  const otherThen = (day) => {
    if (others.has(day)) return others.get(day);
    let inUse = 0, different = 0;
    for (const [s, e] of span) {
      const here = now.has(s), then = e[0] <= day + AROUND_DAYS && (here || e[1] >= day - AROUND_DAYS);
      if (then || here) inUse++;
      if (then !== here) different++;
    }
    const yes = different >= DIFFERENT_MIN && different >= inUse * DIFFERENT_SHARE;
    others.set(day, yes);
    return yes;
  };
  const marks = new Map();
  let aged = 0, undated = 0, total = 0, auto = 0;
  for (const p of pts) {
    if (_auto(p)) { auto++; continue; }
    total++;
    const heard = _heard(p), still = heard.filter(s => now.has(s)).length, day = _day(p);
    const m = { aged: false, undated: day === null, heard: heard.length, still, never: now.size - still };
    if (m.undated) undated++;
    else m.aged = otherThen(day) || (heard.length > 0 && heard.length - still >= heard.length * OWN_GONE_SHARE);
    if (m.aged) aged++;
    marks.set(p.id, m);
  }
  return { marks, aged, undated, total, auto };
}
