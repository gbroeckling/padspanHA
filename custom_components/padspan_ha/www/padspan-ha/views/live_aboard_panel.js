// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard on the wall panel (the sidebar's screen), and the people in it.
//
//   home view    Views ▾ → Set as home keeps the camera and the floor showing
//                as this screen's home, in this browser (beside its saved
//                views). With none set, the home is every floor pulled apart
//                (All with Explode, the sidebar's own unless Explode was
//                turned off there: homeStartOf); with Explode off, the whole
//                house on the floor with the most rooms of its own
//                (homeFloorOf), never All, where an upper floor covers the
//                rooms under it. The sidebar opens on it, and opens on it
//                again as the map arrives only while nobody has touched it.
//   going back   the sidebar's view, untouched for a while
//                (settings.atlas_3d_home_idle_s: 60 s, or 30 s, 5 min, off),
//                flies back to its home by itself, closing its menus and the
//                small cards beside tags and people. A touch anywhere on the
//                page counts (a sheet, Home Assistant's own dialog), not
//                only on the view. Never while someone is followed, Edit or
//                Furnish is open, a card or sheet the Atlas opened is up (a
//                light's controls, a room's or floor's sheet, a door's card,
//                the activity calendar; full screen, inside the panel), or
//                full screen was asked for by hand: then it looks again a
//                little later. One timer in this browser, nothing asked of
//                Home Assistant, no frames at rest.
//   follow       a person's card has Follow: the camera keeps them in the
//                middle, gliding on the capped clock and only while they
//                move (to their floor too), until the view is touched (never
//                by going back home)
//   people chip  beside the Motion chip, how many people are in the building
//                (PadSpan's own count, people in building, on the live
//                snapshot the people read brings) and how many are drawn; each tap flies to
//                the next one drawn, changing floor as needed, and says who
//                it is. Only while Count different people over the day is on
//                (else "{n} home" alone, nothing read); a second line then
//                says how many came today, as the Overview's card. The count
//                (with its ›) opens a card: today's range and what each device
//                heard stands for, in the Overview's details' words, over a graph of the
//                chip's own count over the last 24 hours (the known people of
//                it, its highest, the owner's real counts), on the same
//                snapshot; ✕, Escape, a tap elsewhere or going home close it
//                (on a wall it stays through the wall's fade: openTimeline).
//                "{n} home" still goes to each one drawn in turn. The rain
//                line (a window open while it rains) sits in the chip row,
//                under the chips, so a taller chip never covers it
//   switches     Show people and Show tags & scanners in Views ▾ (View ▾ on a
//                narrow screen): the same settings as in Settings, saved;
//                an administrator changes them, anyone else sees them on or off
//
// The view (live_aboard.js) hands in what this needs of it (createPanel's v);
// nothing here imports three.js or reads the house itself.

// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
// The words a failed save is shown with (ui_error.js errorText, as every other toast).
const { errorText } = await import(`./ui_error.js${_shared}`)
  .catch(() => import(`./ui_error.js${new URL(import.meta.url).search}`));

/** The choices for going back to the home view (s; 0: never). */
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
export const IDLE_CHOICES = [0, 30, 60, 300];
export const IDLE_DEFAULT_S = 60;
const RECHECK_MS = 10000;                  // held off (a card open, Edit…): looked at again after this
const FOLLOW_TAU_MS = 600;                 // the camera's glide after someone followed (a time constant)
const FOLLOW_UP = 0.8;                     // it looks at them this far above their floor (m)
const FOLLOW_MS = { high: 40, low: 100 };  // drawn this often while it glides (the walking clock)
const NEAR = 0.02;                         // closer than this (m): there
const PREF_HOME = "home_";

/** settings.atlas_3d_home_idle_s, as ms (0: never); not a number: never. */
export function idleMsOf(v){
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() ? Number(v) : NaN;
  return Number.isFinite(n) && n > 0 ? Math.round(n * 1000) : 0;
}

const inPoly = (x, y, P) => {
  let c = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const a = P[i], b = P[j];
    if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
  }
  return c;
};
const middle = (P) => [P.reduce((a, p) => a + p[0], 0) / P.length, P.reduce((a, p) => a + p[1], 0) / P.length];

/**
 * The home view's floor when none was set: the indoor floor with the most
 * rooms of its own. A floor chosen shows its own rooms whole and hides the
 * floors above it; All (or the top floor, the same picture) covers every
 * room under an upper floor. A tie goes to the one that shows more rooms in
 * all (its own, and those below it that nothing between covers, judged at
 * each room's middle), then to the lower one. rooms: [{floor: {id, elev,
 * outdoor}, pts}] → {id, own, shows} or null (no indoor rooms).
 */
export function homeFloorOf(rooms){
  const list = (rooms || []).filter(r => r && r.floor && !r.floor.outdoor && Array.isArray(r.pts) && r.pts.length >= 3);
  const floors = new Map();
  for (const r of list) floors.set(r.floor.id, r.floor);
  let best = null;
  for (const f of floors.values()) {
    const own = list.filter(r => r.floor.id === f.id).length;
    let shows = 0;
    for (const r of list) {
      if (r.floor.elev > f.elev + 1e-3) continue;
      const [x, y] = middle(r.pts);
      if (!list.some(q => q.floor.elev > r.floor.elev + 1e-3 && q.floor.elev <= f.elev + 1e-3 && inPoly(x, y, q.pts))) shows++;
    }
    const c = { id: f.id, own, shows, elev: f.elev };
    if (!best || c.own > best.own || (c.own === best.own && (c.shows > best.shows || (c.shows === best.shows && c.elev < best.elev)))) best = c;
  }
  return best ? { id: best.id, own: best.own, shows: best.shows } : null;
}

/**
 * The home view's floor when none was set, as the view opens: with Explode on
 * (pulled apart, nothing covers the rooms under an upper floor) and more than
 * one indoor floor, every floor ({id: null, all: true}); else homeFloorOf.
 */
export function homeStartOf(rooms, exploded){
  if (exploded) {
    const floors = new Set((rooms || []).filter(r => r && r.floor && !r.floor.outdoor && !r.floor.parent && Array.isArray(r.pts) && r.pts.length >= 3)
      .map(r => r.floor.id));
    if (floors.size > 1) return { id: null, all: true };
  }
  return homeFloorOf(rooms);
}

/** Is a card or sheet the Atlas opened up (they cover the page: fixed, inset
 *  0, on the page or, full screen, in the panel)? node: the view's element. */
export function hostCardOpen(node){
  const lists = [];
  try { if (typeof document !== "undefined" && document.body) lists.push(document.body.children); } catch (_) { /* no page */ }
  try { const rn = node && node.getRootNode ? node.getRootNode() : null; if (rn && rn.host && rn.children) lists.push(rn.children); } catch (_) { /* not in a panel */ }
  for (const l of lists) {
    for (const n of [...(l || [])]) {
      const s = n && n.style;
      if (s && s.position === "fixed" && /^0(px)?$/.test(String(s.inset || "").trim()) && s.display !== "none") return true;
    }
  }
  return false;
}

const CSS = `
.la3d-chiprow{position:absolute;left:50%;top:44px;z-index:2;transform:translateX(-50%);display:flex;flex-direction:column;align-items:center;gap:6px;
  max-width:calc(100% - 150px);pointer-events:none}
.la3d-chiprow>*{pointer-events:auto}
/* The chips' own line in the row: side by side as ever, the Motion chip giving way first; the row's gap, the finger's too. */
.la3d-chiprow .la3d-chipline{display:flex;align-items:center;gap:inherit;max-width:100%;min-width:0;pointer-events:none}
.la3d-chipline>*{pointer-events:auto}
.la3d.la3d-narrow .la3d-chiprow{top:auto;bottom:58px;max-width:calc(100% - 20px)}
.la3d-chiprow .la3d-mchip{position:static;left:auto;top:auto;bottom:auto;transform:none;max-width:none;min-width:0;flex:0 1 auto}
/* The rain line (the view's .la3d-wet, at a fixed spot of its own without this panel): its own line under the chips,
   however tall they are; over them on a narrow screen, where the row stands on the bar. Grown with the row on a wall,
   not twice. */
.la3d-chiprow .la3d-wet{position:static;left:auto;top:auto;transform:none;max-width:100%;min-width:0}
.la3d.la3d-narrow .la3d-chiprow .la3d-wet{order:-1}
:host([data-wall]) .la3d-chiprow .la3d-wet{zoom:1}
.la3d-pchip{display:flex;align-items:center;gap:2px;flex:none;padding:3px 4px 3px 12px;border-radius:999px;background:rgba(6,14,9,.86);
  border:1px solid rgba(120,190,155,.26);box-shadow:0 4px 14px rgba(0,0,0,.35);color:rgba(226,240,232,.75);
  font:600 13px/1.2 system-ui,"Segoe UI",Roboto,sans-serif;white-space:nowrap}
.la3d-pchip[hidden]{display:none}
.la3d-pchip button{all:unset;box-sizing:border-box;cursor:pointer;padding:4px 7px;border-radius:999px;font-weight:800;color:#7dd3fc}
.la3d-pchip button:hover,.la3d-pchip button:focus-visible{background:rgba(255,255,255,.1)}
.la3d-pchip .la3d-pstop{color:rgba(226,240,232,.75);font-weight:700}
.la3d.la3d-narrow .la3d-pchip{padding:2px 2px 2px 9px;font-size:12px}
.la3d-pchip.la3d-pchip-day{flex-wrap:wrap;row-gap:0;border-radius:14px}
.la3d-pchip .la3d-pday{flex-basis:100%;padding:0 7px 3px 0;font-weight:600;font-size:12px}
.la3d-pchip button.la3d-pocc{color:#5eead4}
.la3d-pchip button.la3d-pocc::after{content:"›";margin-left:5px;font-weight:700;opacity:.85}
.la3d.la3d-bare .la3d-pchip{opacity:0;visibility:hidden;pointer-events:none}
.la3d-card.la3d-pcard{width:min(580px,calc(100% - 32px))}
.la3d-pcard .la3d-pwhen{margin-top:4px;font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:.04em}
.la3d-pcard .la3d-prange{font-weight:800;font-size:22px;line-height:1.25;color:#5eead4}
.la3d-pcard .la3d-pdrift{font-size:12px;font-weight:700;color:#94a3b8}
.la3d-pcard .la3d-pnote{margin-top:2px;font-size:12px;color:#94a3b8}
.la3d-pcard .la3d-pgraph{margin-top:6px}
.la3d-pcard .la3d-pkey{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:6px;font-size:12px;color:#94a3b8}
.la3d-pcard .la3d-pkey i{display:inline-block;width:12px;height:12px;margin-right:6px;border-radius:3px;vertical-align:-1px}
.la3d-menu button:disabled{cursor:default;opacity:.6}
.la3d-tagcard .la3d-cbtns{display:flex;gap:6px;margin-top:7px}
.la3d-tagcard .la3d-cbtns button{all:unset;box-sizing:border-box;cursor:pointer;padding:5px 12px;border-radius:8px;font-weight:700;
  background:rgba(82,183,136,.2);border:1px solid rgba(82,183,136,.45);color:#e2e8f0}
.la3d-tagcard .la3d-cbtns button:hover,.la3d-tagcard .la3d-cbtns button:focus-visible{background:rgba(82,183,136,.32)}`;

// ── people in building over the day (the card the people chip's count opens) ──
// The graph as the panel's small charts draw theirs (busy_times.js): the field's ground, quiet grid lines, muted
// labels; the chip's "in building" count in teal, the known people of it in blue (the two told apart with full colour
// vision and with each kind of colour blindness, on this ground; each also drawn its own way: a line, a filled area),
// its highest in the palette's amber, a real count in the text colour. Drawn at the graph's own width in px, so its
// words are 12 px on a phone as on a desktop (a fixed drawing scaled down to a phone's card made them 6 px).
const TL = { W: 544, H: 220, L: 36, R: 14, T: 16, B: 30, LABEL_PX: 76 };
const TL_COL = { ground: "#071008", grid: "#1b3526", base: "#2d4a38", text: "#94a3b8", ink: "#e2e8f0",
                 building: "#14a899", known: "#6d7ff0", peak: "#f59e0b", count: "#e2e8f0" };
const esc = (x) => String(x).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
// A time as the Overview's details write it: with its date when it was not today.
const hm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const whenOf = (ts) => (new Date(ts * 1000).toDateString() === new Date().toDateString() ? hm(ts)
  : new Date(ts * 1000).toLocaleDateString([], { month: "short", day: "numeric" }) + " " + hm(ts));
/** A round step for at most five grid lines over 0..top. */
const yStepOf = (top) => [1, 2, 5, 10, 20, 50, 100, 200, 500].find(s => top / s <= 5) || 1000;
/** Seconds between time labels: at most `most` over the span. */
const xStepOf = (span, most) => [0.25, 0.5, 1, 2, 3, 6, 12].map(h => h * 3600).find(s => span / s <= most) || 12 * 3600;

/**
 * The graph of people in building (visitor_log.py timeline: {step, start,
 * building[], known[], peak, peak_at, since, full_day, counts[{at, n}]}), as
 * an SVG's markup: the last 24 hours, or from its first bucket when younger
 * (since). Each bucket is its busiest minute, drawn flat across it; a bucket
 * with no count (PadSpan was not running) is a gap. nowS: unix seconds;
 * width: the graph's width in px (its drawing units are px).
 */
export function timelineSvg(tl, nowS, width = TL.W){
  const step = Number(tl.step) || 300, start = Number(tl.start) || nowS;
  const b = Array.isArray(tl.building) ? tl.building : [], k = Array.isArray(tl.known) ? tl.known : [];
  const x0 = tl.full_day ? nowS - 86400 : start, x1 = Math.max(nowS, x0 + step);
  const counts = (Array.isArray(tl.counts) ? tl.counts : []).filter(c => c && Number.isFinite(c.at) && Number.isFinite(c.n) && c.at >= x0 && c.at <= x1);
  const top0 = Math.max(1, Number.isFinite(tl.peak) ? tl.peak : 0, ...b.filter(Number.isFinite), ...counts.map(c => c.n));
  const ys = yStepOf(top0), top = Math.ceil(top0 / ys) * ys;
  const W = Math.max(200, Math.round(Number(width) || TL.W)), { H, L, R, T, B } = TL, C = TL_COL, pw = W - L - R, ph = H - T - B;
  const X = (ts) => L + Math.max(0, Math.min(1, (ts - x0) / (x1 - x0))) * pw, Y = (n) => T + ph - (n / top) * ph;
  const f1 = (n) => n.toFixed(1);
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" xmlns="http://www.w3.org/2000/svg" style="display:block;font-family:system-ui,sans-serif">`;
  s += `<rect width="${W}" height="${H}" rx="8" fill="${C.ground}"/>`;
  for (let n = 0; n <= top; n += ys) {
    s += `<line x1="${L}" y1="${f1(Y(n))}" x2="${W - R}" y2="${f1(Y(n))}" stroke="${n ? C.grid : C.base}" stroke-width="1"/>`;
    s += `<text x="${L - 7}" y="${f1(Y(n) + 4)}" text-anchor="end" fill="${C.text}" font-size="12">${n}</text>`;
  }
  // Time labels on the local clock's round hours (or half and quarter hours, a short log).
  const xs = xStepOf(x1 - x0, Math.max(2, Math.floor(pw / TL.LABEL_PX))), off = -new Date(x0 * 1000).getTimezoneOffset() * 60;
  for (let ts = Math.ceil((x0 + off) / xs) * xs - off; ts <= x1; ts += xs) {
    const x = X(ts), anchor = x < L + 20 ? "start" : x > W - R - 20 ? "end" : "middle";
    s += `<line x1="${f1(x)}" y1="${T + ph}" x2="${f1(x)}" y2="${T + ph + 4}" stroke="${C.base}" stroke-width="1"/>`;
    s += `<text x="${f1(x)}" y="${H - 9}" text-anchor="${anchor}" fill="${C.text}" font-size="12">${esc(hm(ts))}</text>`;
  }
  // Each run of buckets with a count: a flat step per bucket, filled down to 0, and its top line.
  const edges = (i) => [X(start + i * step), X(Math.min(start + (i + 1) * step, x1))];
  const shapes = (vals) => {
    let fill = "", line = "";
    for (let i = 0; i < b.length; i++) {
      if (!Number.isFinite(b[i]) || !Number.isFinite(vals[i])) continue;
      let j = i, run = "";
      for (; j < b.length && Number.isFinite(b[j]) && Number.isFinite(vals[j]); j++) {
        const [a, z] = edges(j), y = f1(Y(vals[j]));
        run += `${run ? "L" : "M"}${f1(a)} ${y}L${f1(z)} ${y}`;
      }
      const [a] = edges(i), [, z] = edges(j - 1);
      fill += `${run}L${f1(z)} ${f1(Y(0))}L${f1(a)} ${f1(Y(0))}Z`;
      line += run;
      i = j - 1;
    }
    return { fill, line };
  };
  const all = shapes(b), mine = shapes(k);
  if (all.fill) s += `<path d="${all.fill}" fill="${C.building}" fill-opacity="0.16"/>`;
  if (mine.fill) s += `<path d="${mine.fill}" fill="${C.known}" fill-opacity="0.42"/><path d="${mine.line}" fill="none" stroke="${C.known}" stroke-width="1.5"/>`;
  if (all.line) s += `<path d="${all.line}" fill="none" stroke="${C.building}" stroke-width="2.5" stroke-linejoin="round"/>`;
  // Each bucket's own words when a pointer rests on it.
  for (let i = 0; i < b.length; i++) {
    if (!Number.isFinite(b[i])) continue;
    const [a, z] = edges(i), at = start + i * step;
    s += `<rect x="${f1(a)}" y="${T}" width="${f1(Math.max(1, z - a))}" height="${ph}" fill="transparent"><title>${esc(t("{time}: {n} in building, {k} of them known", { time: hm(at), n: b[i], k: Number.isFinite(k[i]) ? k[i] : 0 }))}</title></rect>`;
  }
  // The highest count, under a real count taken then (its amber ring shows round the diamond); its words are the key's.
  if (Number.isFinite(tl.peak) && Number.isFinite(tl.peak_at) && tl.peak_at >= x0) {
    s += `<circle cx="${f1(X(tl.peak_at))}" cy="${f1(Y(tl.peak))}" r="9" fill="${C.peak}" stroke="${C.ground}" stroke-width="2"><title>${esc(t("Highest count: {n} at {time}", { n: tl.peak, time: whenOf(tl.peak_at) }))}</title></circle>`;
  }
  // The owner's real counts: a diamond with its number.
  for (const c of counts) {
    const x = X(c.at), y = Y(c.n);
    s += `<path d="M${f1(x)} ${f1(y - 6)}L${f1(x + 6)} ${f1(y)}L${f1(x)} ${f1(y + 6)}L${f1(x - 6)} ${f1(y)}Z" fill="${C.count}" stroke="${C.ground}" stroke-width="2"><title>${esc(t("Your count: {n} at {time}", { n: c.n, time: whenOf(c.at) }))}</title></path>`;
    // Its number beside it (above, it ran into the highest count's dot when taken near it), on the side with room.
    const left = x > L + pw * 0.8;
    s += `<text x="${f1(left ? x - 11 : x + 11)}" y="${f1(y + 4)}" text-anchor="${left ? "end" : "start"}" fill="${C.ink}" font-size="12" font-weight="700">${c.n}</text>`;
  }
  return s + "</svg>";
}

/**
 * v = {
 *   root, guard(fn), slotKey, prefGet(k), prefSet(k, value)
 *   host()            the newest card's data (settings3d, admin, saveSetting)
 *   sidebar()         is this the sidebar's screen, showing (mapOnly)?
 *   busy()            why it may not go back now ("edit" | "furnish" |
 *                     "full" | "card"), or null
 *   cam()             {theta, phi, radius, target: [x, y, z]}
 *   floorNow()        the floor showing at the top (its id), null for All
 *   onFloor(id)       is that floor (null: All) the one chosen now?
 *   setFloor(id)      choose it (null: All); the camera stays
 *   homeFloor()       homeStartOf the house ({id: null, all: true}: every
 *                     floor), or null
 *   wholeGoal()       the whole house on the floor showing, as the view opens on it
 *   go(goal, smooth)  the camera there ({theta, phi, radius, target}), flown or at once
 *   flying()          is the camera flying?
 *   closeAll(bars)    menus and the small cards closed (bars: the map alone too)
 *   tracked()         the people layer (whereOf, people), or null
 *   toPerson(key)     fly to someone, their floor at the top; false: not drawn
 *   showCard(key)     open their card beside them
 *   onTop(where)      does their floor show at the top?
 *   target(), setTarget([x, y, z])   the camera's middle
 *   quality(), toast(text), render()
 *   still()           reduced motion (the OS asks for it): the camera is with them at once, no glide
 *   building()        people in building on the last live snapshot (its building: total_estimate,
 *                     visitors_24h, timeline), or null
 * }
 */
export function createPanel(v){
  const doc = v.root.ownerDocument || document;
  const css = doc.createElement("style");
  css.textContent = CSS;
  v.root.appendChild(css);
  const now = () => (typeof performance !== "undefined" ? performance.now() : Date.now());

  // ── the people chip, in a row with the Motion chip ─────────────────────────
  const row = doc.createElement("div");
  row.className = "la3d-chiprow";
  const line = doc.createElement("div");
  line.className = "la3d-chipline";
  const chip = doc.createElement("div");
  chip.className = "la3d-pchip";
  chip.hidden = true;
  chip.setAttribute("data-la3d-people", "");
  line.appendChild(chip);
  const motion = v.root.querySelector ? v.root.querySelector("[data-la3d-motion]") : null;
  if (motion) line.appendChild(motion);
  row.appendChild(line);
  // The rain line under the chips, in the row's own layout (CSS above), not at a fixed spot a taller chip covers.
  const wet = v.root.querySelector ? v.root.querySelector(".la3d-wet") : null;
  if (wet) row.appendChild(wet);
  v.root.appendChild(row);
  const stop = (e) => { if (e && e.stopPropagation) e.stopPropagation(); };
  for (const ev of ["pointerup", "wheel", "dblclick"]) chip.addEventListener(ev, stop);

  let lastTouch = now(), atHome = false, timer = null, quiet = 0, returns = 0;
  // Nobody has touched this showing of the view yet: the map arriving may
  // still open it on its home (open()); after a touch (a floor chosen, a tap)
  // it never takes the screen back by itself until the next showing.
  let untouched = true;
  let follow = null, gliding = false, lastStep = null, visited = null, chipKey = "";
  let hostEl = null, unhook = null;
  let pcard = null, pcardKey = "", pcardOff = null;     // the card of people in building over the day, while open

  const host = () => v.host() || {};
  const s3 = () => (host().settings3d && typeof host().settings3d === "object" ? host().settings3d : null);
  const idleMs = () => { const s = s3(); return s ? idleMsOf(s.atlas_3d_home_idle_s ?? null) : 0; };
  const own = (fn) => { quiet++; try { return fn(); } finally { quiet--; } };

  // ── the home view ─────────────────────────────────────────────────────────
  function readHome(){
    try {
      const h = JSON.parse(v.prefGet(PREF_HOME + v.slotKey) || "null");
      return h && Array.isArray(h.target) && h.target.length === 3 && [h.theta, h.phi, h.radius, ...h.target].every(Number.isFinite)
        && (h.floor === null || typeof h.floor === "string") ? h : null;
    } catch (_) { return null; }
  }
  function setHome(){
    const c = v.cam();
    v.prefSet(PREF_HOME + v.slotKey, JSON.stringify({ theta: c.theta, phi: c.phi, radius: c.radius, target: c.target, floor: v.floorNow() }));
    atHome = true;
    disarm();
    v.toast(t("This is now this screen's home view"));
  }
  /** What home is with none set, in words. */
  // i18n context: homes
  const homeWords = () => { const f = v.homeFloor(); return f && f.all ? t("every floor, pulled apart") : t("the whole house on the floor with the most rooms"); };
  // i18n context: -
  function forgetHome(){
    v.prefSet(PREF_HOME + v.slotKey, "null");
    atHome = false;
    arm();
    v.toast(t("Home view forgotten: {what}", { what: homeWords() }));
  }
  /** Where home is now: {floor, goal (null: the whole house once that floor
   *  shows), all (every floor)}. */
  function homeOf(){
    const h = readHome();
    if (h) return { floor: h.floor, goal: { theta: h.theta, phi: h.phi, radius: h.radius, target: h.target }, set: true, all: h.floor === null };
    const f = v.homeFloor();
    return { floor: f ? f.id : null, goal: null, set: false, all: !!(f && f.all) };
  }
  /** Back home: menus and cards closed, no one followed, its floor, its camera.
   *  bars: true the map alone ends too (Home view, by hand); "aside" the
   *  screen's own resting state (going back by itself: nobody is there,
   *  2026-11-19): the bars aside on the sidebar, shown on a wall; false the
   *  view opening leaves them as it has them (aside, on the sidebar). Walls,
   *  the Look and Explode stay as they were left. */
  function goHome(smooth, bars = true){
    closeTimeline();
    own(() => {
      v.closeAll(bars);
      stopFollow(false);
      const h = homeOf();
      if (!v.onFloor(h.floor)) v.setFloor(h.floor);
      v.go(h.goal || v.wholeGoal(), smooth);
    });
    atHome = true;
    lastTouch = now();
    disarm();
    paintChip();
    return true;
  }

  // ── going back by itself ──────────────────────────────────────────────────
  function disarm(){ if (timer !== null) { clearTimeout(timer); timer = null; } }
  function arm(ms){
    const idle = idleMs();
    if (timer !== null || !idle || atHome || !v.sidebar()) return;
    timer = setTimeout(v.guard(fire), Math.max(50, ms ?? idle - (now() - lastTouch)));
  }
  function fire(){
    timer = null;
    const idle = idleMs();
    if (!idle || atHome || !v.sidebar()) return;
    const left = idle - (now() - lastTouch);
    if (left > 50) { arm(left); return; }
    // Someone followed is someone being watched: only a touch lets them go.
    if (v.busy() || follow) { arm(Math.min(idle, RECHECK_MS)); return; }
    returns++;
    goHome(true, "aside");
  }
  /** Someone touched the screen (or changed its floor): it is not home, and the wait starts again. */
  function touched(inView){
    lastTouch = now();
    atHome = false;
    untouched = false;
    if (inView) stopFollow(true);
    disarm();
    arm();
  }
  /** A touch somewhere else on the page (a sheet the Atlas opened on it,
   *  Home Assistant's own dialog): someone is here; the wait starts again. */
  function activity(){
    lastTouch = now();
    if (timer !== null) { disarm(); arm(); }
  }
  const onView = v.guard(() => touched(true));
  const onPanel = v.guard(() => touched(false));
  const onPage = v.guard(() => activity());
  const EVENTS = ["pointerdown", "wheel", "keydown"];
  for (const ev of EVENTS) v.root.addEventListener(ev, onView, true);
  let pageHooked = false;
  const hookPage = (on) => {
    if (on === pageHooked || typeof document === "undefined" || !document.addEventListener) return;
    for (const ev of EVENTS) { if (on) document.addEventListener(ev, onPage, true); else document.removeEventListener(ev, onPage, true); }
    pageHooked = on;
  };

  // ── follow ─────────────────────────────────────────────────────────────────
  function stopFollow(paint = true){
    if (!follow) return;
    follow = null; gliding = false; lastStep = null;
    if (paint) paintChip();
  }
  function startFollow(key){
    const L = v.tracked(), who = L ? L.people().find(p => p.key === key) : null;
    if (!who) return false;
    own(() => v.toPerson(key));
    follow = { key, name: who.name };
    gliding = true; lastStep = null;
    atHome = false;
    v.closeAll(false);
    closeTimeline();
    paintChip();
    v.render();
    return true;
  }
  const goalOf = (w) => [w.x, w.y + FOLLOW_UP, w.z];
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  /** On the view's live clock (t: ms): the camera glides to whoever is followed. */
  function tick(t){
    if (!follow || v.flying()) { lastStep = null; return; }
    const L = v.tracked(), w = L ? L.whereOf(follow.key) : null;
    if (!w) { stopFollow(); return; }
    if (!v.onTop(w)) { own(() => v.setFloor(w.floor)); }
    const goal = goalOf(w), cur = v.target(), d = dist(goal, cur);
    if (d < NEAR) { if (d > 0) v.setTarget(goal); gliding = false; lastStep = null; return; }
    const dt = lastStep === null ? 1000 / 30 : Math.min(250, Math.max(0, t - lastStep));
    lastStep = t;
    const k = v.still && v.still() ? 1 : 1 - Math.exp(-dt / FOLLOW_TAU_MS), next = cur.map((c, i) => c + (goal[i] - c) * k);
    gliding = dist(goal, next) >= NEAR;
    v.setTarget(gliding ? next : goal);
  }
  /** How often to draw while the camera glides after someone (ms), or 0. */
  function rate(){
    if (!follow) return 0;
    const L = v.tracked(), w = L ? L.whereOf(follow.key) : null;
    if (!w) return 1;                                     // gone: the next frame lets go
    return dist(goalOf(w), v.target()) >= NEAR || (w.walking && w.shown) ? FOLLOW_MS[v.quality() === "high" ? "high" : "low"] : 0;
  }

  // ── the people chip: "7 in building · 3 home", each tap the next one ──────
  /** Are people shown here (Show people), so the chip can show? */
  const peopleOn = () => { const s = s3(); return !!v.tracked() && (!s || s.atlas_3d_people === true); };
  /** PadSpan's own count of the building (occupancy_estimate's total), and how many came today while that is
   *  counted (visitors_24h: at least a floor from one moment, up to the day's count), from the last live snapshot
   *  (v.building()), or null: none (counting off, Mapping's view), and the chip says "{n} home". */
  const occ = () => (typeof v.building === "function" ? v.building() : null);
  const building = () => { const o = occ(); return o && Number.isFinite(o.total_estimate) ? o.total_estimate : null; };
  const today = () => { const o = occ(), d = o && o.visitors_24h; return d && Number.isFinite(d.at_least) && Number.isFinite(d.up_to) ? d : null; };
  function paintChip(){
    const on = peopleOn(), list = on ? v.tracked().people() : [], n = on ? building() : null, d = on && n !== null ? today() : null;
    const key = JSON.stringify([follow ? follow.name : null, list.map(p => p.key), n, d ? [d.at_least, d.up_to] : null]);
    if (key === chipKey) return;
    chipKey = key;
    while (chip.firstChild) chip.removeChild(chip.firstChild);
    chip.classList.remove("la3d-pchip-day");
    if (!follow && !list.length && !n) { chip.hidden = true; return; }
    chip.hidden = false;
    const lbl = doc.createElement("span");
    lbl.style.marginRight = "2px";
    if (follow) {
      lbl.textContent = t("Following {name}", { name: follow.name });
      const b = doc.createElement("button");
      b.type = "button"; b.className = "la3d-pstop"; b.textContent = t("Stop");
      b.title = t("Stop following {name}", { name: follow.name });
      b.addEventListener("click", v.guard((e) => { stop(e); stopFollow(); }));
      chip.append(lbl, b);
      return;
    }
    lbl.textContent = t("People:");
    chip.append(lbl);
    if (n !== null) {
      // The building's own count: everyone PadSpan counts, known or not, and a tap opens its day (openTimeline);
      // the button after it, those drawn here.
      chip.append(occButton(t("{n} in building", { n }), "la3d-pocc", n));
      if (list.length) chip.append(doc.createTextNode(" ·"));
    }
    if (list.length) {
      const b = doc.createElement("button");
      b.type = "button";
      b.textContent = t("{n} home", { n: list.length });
      b.title = t("Go to each person in turn");
      b.setAttribute("data-la3d-home", "");
      b.setAttribute("aria-label", tn(list.length, "{n} person home: go to each in turn", "{n} people home: go to each in turn"));
      b.addEventListener("click", v.guard((e) => { stop(e); nextPerson(); }));
      chip.append(b);
    }
    if (d) {
      // How many came today, as the Overview's card says it (visitor_log.py).
      // Text, as the Overview's card's line: the count is the way in (a button here took a finger's 44 px on a touch
      // screen and a wall, and the chip grew over the rain line and the wall's framing).
      const day = doc.createElement("span");
      day.className = "la3d-pday";
      day.textContent = t("Today: at least {low}, up to {high}", { low: d.at_least, high: d.up_to });
      day.title = t("How many came today: at least and up to, at the low and the high end of what each phone or watch heard stands for");
      chip.classList.add("la3d-pchip-day");
      chip.append(day);
    }
  }
  /** The chip's count, the one way in to the card of people in building over the day (its › says so). */
  function occButton(text, cls, n){
    const b = doc.createElement("button");
    b.type = "button"; b.className = cls; b.textContent = text;
    b.title = t("People in building over the last 24 hours");
    b.setAttribute("aria-label", t("{n} in building: open the last 24 hours", { n }));
    b.setAttribute("aria-haspopup", "dialog");
    b.setAttribute("aria-expanded", pcard ? "true" : "false");
    b.setAttribute("data-la3d-occ", "");
    b.addEventListener("click", v.guard((e) => { stop(e); if (pcard) closeTimeline(); else openTimeline(); }));
    return b;
  }

  // ── the card of people in building over the day ───────────────────────────
  const expanded = (on) => { for (const b of chip.querySelectorAll("[data-la3d-occ]")) b.setAttribute("aria-expanded", on ? "true" : "false"); };
  /** The card away, and what listens for it to close. */
  function closeTimeline(){
    if (pcardOff) { const f = pcardOff; pcardOff = null; f(); }
    if (!pcard) return;
    try { pcard.remove(); } catch (_) { /* gone with the view */ }
    pcard = null; pcardKey = "";
    expanded(false);
  }
  /** The card, in the middle of the view as How it works is (the view's .la3d-card: its look, a wall's size),
   *  with what the last live snapshot carries; it follows each new one while open (peopleChanged). */
  function openTimeline(){
    closeTimeline();
    if (!occ()) return;
    const card = doc.createElement("div");
    card.className = "la3d-card la3d-pcard";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-label", t("People in building"));
    card.setAttribute("data-la3d-timeline", "");
    for (const ev of ["pointerdown", "pointerup", "click", "wheel", "dblclick"]) card.addEventListener(ev, stop);
    v.root.appendChild(card);
    pcard = card;
    paintTimeline();
    if (pcard !== card) return;
    expanded(true);
    // Closed as every panel here: a tap anywhere else (not the chip's count, which closes it itself), Escape, and going
    // home. On a wall not at its idle fade (wall_mode.js takes data-wall-active off the page 30 s after the last touch
    // it sees, and a touch on the card is not one it sees): a graph takes longer to read. It stays until the view goes
    // back home by itself (Back to home view: 60 s by default after the last touch, the card's own included, as
    // goHome closes it); with that off (never back home), at the fade, as How it works.
    const win = typeof window !== "undefined" && window.addEventListener ? window : null;
    const away = v.guard((e) => {
      const path = e && e.composedPath ? e.composedPath() : [];
      if (!path.includes(card) && !path.some(n => n && n.hasAttribute && n.hasAttribute("data-la3d-occ"))) closeTimeline();
    });
    const onKey = v.guard((e) => { if (e && e.key === "Escape") closeTimeline(); });
    const h = hostEl || (() => { try { const rn = v.root.getRootNode ? v.root.getRootNode() : null; return rn && rn.host ? rn.host : null; } catch (_) { return null; } })();
    const mo = h && h.hasAttribute && h.hasAttribute("data-wall-active") && typeof MutationObserver !== "undefined"
      ? new MutationObserver(v.guard(() => { if (!h.hasAttribute("data-wall-active") && !(idleMs() && v.sidebar())) closeTimeline(); })) : null;
    if (win) { win.addEventListener("pointerdown", away, true); win.addEventListener("keydown", onKey); }
    if (mo) mo.observe(h, { attributes: true, attributeFilter: ["data-wall-active"] });
    pcardOff = () => { if (win) { win.removeEventListener("pointerdown", away, true); win.removeEventListener("keydown", onKey); } if (mo) mo.disconnect(); };
  }
  /** The card's words and graph from the last live snapshot; closed when that no longer carries the building
   *  (counting switched off, Show people off). */
  function paintTimeline(){
    if (!pcard) return;
    const o = peopleOn() ? occ() : null;
    if (!o) { closeTimeline(); return; }
    const d = o.visitors_24h && Number.isFinite(o.visitors_24h.at_least) && Number.isFinite(o.visitors_24h.up_to) ? o.visitors_24h : null;
    const tl = o.timeline && typeof o.timeline === "object" && Array.isArray(o.timeline.building) ? o.timeline : null;
    const nowS = Date.now() / 1000;
    // The graph's width in px: the card's, less its padding (18 px a side), at most the card's widest.
    const gw = Math.max(200, Math.min(TL.W, (pcard.clientWidth || TL.W + 36) - 36));
    const key = JSON.stringify([d, tl, Math.floor(nowS / 60), gw]);
    if (key === pcardKey) return;
    pcardKey = key;
    while (pcard.firstChild) pcard.removeChild(pcard.firstChild);
    const el = (tag, text, cls) => { const n = doc.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
    const head = el("div", null, "la3d-chead"), x = el("button", "✕", "la3d-cardx");
    x.type = "button"; x.title = t("Close"); x.setAttribute("aria-label", t("Close"));
    x.addEventListener("click", v.guard((e) => { stop(e); closeTimeline(); }));
    head.append(el("b", t("People in building")), x);
    pcard.appendChild(head);
    // Above the graph, today's range and what each device heard stands for, in the Overview's details' words (overview.js).
    if (d) {
      pcard.appendChild(el("div", d.full_day || !Number.isFinite(d.since) ? t("Different people, last 24 h")
        : t("Different people since {time}", { time: whenOf(d.since) }), "la3d-pwhen"));
      pcard.appendChild(el("div", t("at least {low}, up to {high}", { low: d.at_least, high: d.up_to }), "la3d-prange"));
      pcard.appendChild(el("div", d.scale_by === "count" && Number.isFinite(d.scale_at)
        ? t("Each phone or watch heard beyond the house's own stands for {n} people, by your count of {count} at {time}.", { n: d.scale, count: d.scale_count, time: whenOf(d.scale_at) })
        : d.scale_by === "kept" && Number.isFinite(d.scale_at)
          ? t("Each phone or watch heard beyond the house's own stands for {n} people, by your count at a busy moment on {time}.", { n: d.scale, time: whenOf(d.scale_at) })
          : d.scale_by === "kept"
          ? t("Each phone or watch heard beyond the house's own stands for {n} people, by your last count at a busy moment.", { n: d.scale })
          : t("Each phone or watch heard beyond the house's own stands for about {n} people, until you record how many are here at a busy moment.", { n: d.scale }), "la3d-pdrift"));
    }
    // The range's lower end against the graph's highest: two measures, said as two (visitor_log.py summary, timeline).
    if (d && tl && Number.isFinite(tl.peak) && tl.peak > d.at_least) {
      pcard.appendChild(el("div", t("At least is the most that held for a quarter of an hour, so it can be below the graph's highest minute."), "la3d-pnote"));
    }
    if (!tl) { pcard.appendChild(el("div", t("The timeline starts with the next minute's count."), "la3d-pdrift")); return; }
    pcard.appendChild(el("div", tl.full_day ? t("In the building, last 24 h") : t("In the building since {time}", { time: whenOf(tl.since) }), "la3d-pwhen"));
    const graph = el("div", null, "la3d-pgraph");
    graph.innerHTML = timelineSvg(tl, nowS, gw);
    pcard.appendChild(graph);
    const keyRow = el("div", null, "la3d-pkey");
    const item = (col, words, round) => {
      const sp = el("span"), sw = el("i");
      sw.style.background = col; if (round) sw.style.borderRadius = round;
      sp.append(sw, doc.createTextNode(words));
      keyRow.appendChild(sp);
    };
    item(TL_COL.building, t("In building: the chip's count"));
    item(TL_COL.known, t("Known people"));
    if (Number.isFinite(tl.peak) && Number.isFinite(tl.peak_at)) item(TL_COL.peak, t("Highest count: {n} at {time}", { n: tl.peak, time: whenOf(tl.peak_at) }), "50%");
    if ((tl.counts || []).length) item(TL_COL.count, t("Your count"), "2px");
    pcard.appendChild(keyRow);
  }

  /** The next person after the one last gone to (by name), their floor at the top. */
  function nextPerson(){
    const L = v.tracked(), list = L ? L.people() : [];
    if (!list.length) return null;
    const i = list.findIndex(p => p.key === visited), next = list[(i + 1) % list.length];
    visited = next.key;
    if (own(() => v.toPerson(next.key))) v.showCard(next.key);
    atHome = false;
    disarm(); arm();
    return next.key;
  }

  // ── the menu: home, and the two switches ─────────────────────────────────
  function menuItems(){
    // i18n context: homes
    const set = !!readHome(), out = [null,
      { text: t("Home view"), title: set ? t("Go to this screen's home view") : homeWords().replace(/^./, (c) => c.toUpperCase()), act: () => goHome(true),
        del: set ? () => forgetHome() : undefined },
      { text: t("Set as home"), title: t("Keep this view and floor as this screen's home"), act: () => setHome() }];
    // i18n context: -
    const s = s3();
    if (!s) return out;
    const h = host(), may = h.admin === true && typeof h.saveSetting === "function";
    out.push(null);
    for (const [key, words] of [["atlas_3d_people", t("Show people")], ["atlas_3d_tags", t("Show tags & scanners")]]) {
      const on = s[key] === true;
      out.push({ text: `${words}: ${on ? t("On") : t("Off")}`, on, disabled: !may,
                 title: may ? (key === "atlas_3d_people" ? (on ? t("Turn show people off (Settings \u2192 Atlas shows it; this is its switch while Live Aboard is on)") : t("Turn show people on (Settings \u2192 Atlas shows it; this is its switch while Live Aboard is on)")) : (on ? t("Turn show tags & scanners off (Settings \u2192 Atlas shows it; this is its switch while Live Aboard is on)") : t("Turn show tags & scanners on (Settings \u2192 Atlas shows it; this is its switch while Live Aboard is on)"))) : t("Only an administrator can change this"),
                 act: () => { if (may) Promise.resolve().then(() => h.saveSetting(key, !on)).catch(e => v.toast(t("Could not save: {why}", { why: errorText(e) }))); } });
    }
    return out;
  }

  return {
    /** The newest card is in: listen where the panel is, and wait to go back. */
    attach(){
      const he = (() => { try { const rn = v.root.getRootNode ? v.root.getRootNode() : null; return rn && rn.host ? rn.host : null; } catch (_) { return null; } })();
      if (he !== hostEl) {
        if (unhook) unhook();
        unhook = null; hostEl = he;
        if (he && he.addEventListener) {
          for (const ev of ["pointerdown", "wheel", "keydown"]) he.addEventListener(ev, onPanel, true);
          unhook = () => { for (const ev of ["pointerdown", "wheel", "keydown"]) he.removeEventListener(ev, onPanel, true); };
        }
      }
      if (!v.sidebar() || !idleMs()) { disarm(); hookPage(false); }
      else { hookPage(true); arm(); }
      paintChip();
    },
    /** The view left (Map picked, switched off): nothing waits, and its next showing is untouched. */
    detach(){ disarm(); hookPage(false); stopFollow(); closeTimeline(); untouched = true; },
    /** The sidebar's first view (and again while nobody has touched it, as
     *  the map arrives): its home, at once. False: open as ever (not the
     *  sidebar, touched since it showed, or no house to choose a floor from yet). */
    open(){
      if (!v.sidebar() || !s3() || !untouched) return false;
      const h = homeOf();
      return h.set || h.floor || h.all ? goHome(false, false) : false;
    },
    /** The floor showing changed: by hand (the floor chips, a key, a menu) it counts as a touch. */
    floorChanged(){ if (!quiet) touched(false); },
    /** The people drawn changed (each live snapshot): the chip, and the day's card while it is open. */
    peopleChanged(){ paintChip(); paintTimeline(); },
    touched: () => touched(true),
    menuItems, tick, rate, nextPerson,
    /** A person's card, with Follow (or Stop following); and, while the house has Tell a person on (the host's tell,
     *  views/tell.js), Tell… and what waits for them. */
    cardOf(key, card){
      const on = !!(follow && follow.key === key), tell = host().tell || null;
      return { ...card, buttons: [{ text: on ? t("Stop following") : t("Follow"), title: on ? t("Let the camera go") : t("Keep the camera on them as they move"),
                                    act: () => { if (on) stopFollow(); else startFollow(key); } },
                                  ...(tell ? [{ text: t("Tell…"), title: t("Send them a message where they are"), act: () => tell.open(key) }] : [])],
               ...(tell ? { opened: (el) => tell.card(key, el) } : {}) };
    },
    follow: (key) => startFollow(key),
    stopFollow: () => stopFollow(),
    goHome: () => goHome(true, "aside"),    // the director's return: by itself too
    /** Something else moved the camera (the director): no touch is counted,
     *  it is not home, and the wait to go back runs as ever. */
    moveQuietly(fn){ const r = own(fn); atHome = false; disarm(); arm(); return r; },
    /** When the screen was last touched (performance.now ms). */
    touchedAt: () => lastTouch,
    following: () => !!follow,
    setHome,
    state(){
      return { home: readHome(), atHome, armed: timer !== null, idleMs: idleMs(), returns, follow: follow ? { ...follow } : null, gliding,
               chip: { shown: !chip.hidden, text: chip.hidden ? "" : chip.textContent }, visited,
               timeline: pcard ? { text: pcard.textContent, graph: (pcard.querySelector(".la3d-pgraph") || {}).innerHTML || "" } : null };
    },
    dispose(){
      disarm();
      closeTimeline();
      hookPage(false);
      if (unhook) unhook();
      unhook = null; follow = null;
      for (const ev of ["pointerdown", "wheel", "keydown"]) v.root.removeEventListener(ev, onView, true);
      try { if (motion && motion.parentNode === line) v.root.appendChild(motion); if (wet && wet.parentNode === row) v.root.appendChild(wet); row.remove(); css.remove(); } catch (_) { /* gone with the view */ }
    },
  };
}
