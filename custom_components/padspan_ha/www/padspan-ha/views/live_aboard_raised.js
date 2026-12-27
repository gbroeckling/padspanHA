// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house: what stands on a line above its spot on the floor
// (a motion sensor's marker and its code on their dashed line, a tag and its
// name on its stem) keeps clear of the words around it. "If you're going to
// have the motion sensor or anything else on a dotted line above the actual
// sensor, make the height adjust so it doesn't cover up other text." (the owner,
// 2026-11-02)
//
//   when     once the camera has stopped, or what shows has changed; never
//            while the camera moves: a marker stays where it was until then,
//            so nothing hops or shakes. A poll that changes nothing does
//            nothing
//   where    worked out on screen, for this view: the nearest height on its
//            line that clears every word. A height that clears by a little
//            is left alone, and one must clear by a margin to be moved to,
//            so a small turn of the camera doesn't send it back and forth
//   looking  straight down, a height moves nothing on screen: there it leans
//            along its line instead, the top moving aside over the ring
//   bounded  LIFT below; if nothing clears, the least overlap
//   drawing  only: the stored height and spot are never touched, nothing is
//            saved, and while editing everything stands at its real height
//   cost     nothing at rest: no timer, no frame. No frames at all unless
//            something moves, then a short ease on the view's capped clock.
//            With nothing raised and under two words, not even the timer
//   words    the rooms' names (each with the chip under it) and a chip outside
//            keep clear of each other, and of the view's own controls, first:
//            one that lies on another moves up or down on screen to the
//            nearest clear spot (placeWords), and is never hidden for it. A
//            name next to an outdoor chip ("Pantry" on "Entry outside",
//            2026-11-07)
//   names    then the names of what PadSpan tracks (a tag's, a phone's, a
//            person's soft marker's, a robovac's) by the flat maps' own rule
//            (marker_groups.js layoutMarks, in screen px: layoutNames): each
//            beside its dot, stepped to another side or further out with a
//            thin line back to it where names would meet, never on a room's
//            name, a reading's chip, a marker or the view's controls, its line
//            kept from running under another name; with no spot left, the one
//            it covers least (the flat maps' too). Dots truly on one spot one
//            chip ("Sam's phone +2") that a tap opens, nothing else grouped
//            (the owner, 2026-12-22). A name whose dot stood still HOLDS where
//            it stands while that is clear, whatever the dots round it do (a
//            phone read a metre off moves its own name, not its neighbours');
//            one that must move goes as little as it can. "3d home still not showing peoples
//            iphones, this needs to be tidied up so they all show when in the
//            house" (the owner, 2026-12-24): stacked up their lines, five
//            phones in one room lay on each other
//
// Imports no three.js: the view hands it in. The placer is the panel's one
// (marker_groups.js), every map's.
const _q = new URL(import.meta.url).search;
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const MG = await import(`./marker_groups.js${_shared}`).catch(() => import(`./marker_groups.js${_q}`));

/** restMs: the camera still this long before working it out. easeMs: how long
 *  a move takes, drawn this often (frameMs, by profile). pad: clear of a word
 *  by this many px; keep: moving to a new spot needs this many more (the
 *  hysteresis); nearer: and, already clear, to be this much nearer its real
 *  spot (m); gain: nothing clears, it moves only to cut the overlap by this
 *  many px². downM, upM, stepM: how far along the line (m), in what steps.
 *  leanPx: how far aside on screen (px), once a metre of height moves it
 *  less than steepPx on screen, and never further than leanM (m) from its
 *  spot, however far out the view is: what stands on a line here is a
 *  sensor's marker, and a marker drawn rooms away reads as the sensor
 *  being there (the owner, 2026-12-27: "moved some of my motion sensors to
 *  incorrect locations on the map"; from 0.38.372 it could go the whole
 *  leanPx, 5 m at a wall's whole-house zoom, a reach made for names, which
 *  have gone by the names' layout since). Nothing that near clears: it
 *  stays, on the spot it covers least. */
export const LIFT = { restMs: 220, easeMs: 240, frameMs: { high: 33, low: 66 }, pad: 3, keep: 6, gain: 40, nearer: 0.15,
                      downM: 1.6, upM: 0.6, stepM: 0.2, leanPx: [24, 40, 58, 76], leanM: 1.6, steepPx: 14 };

/** placeWords: a word moves in steps of this much of its own height, at most
 *  this many steps up or down. */
export const SPREAD = { step: 0.25, steps: 12 };

/** layoutNames, in px at a wall's scale 1 (times it on a wall, as the flat maps' BEACON_PX): r, the least a dot counts
 *  as for "on each other" (the flat Atlas's beacon dot); chip, a group's chip; pad, clear of anything by this much each
 *  way; keep, a name moves only to a spot clear by this much more; max, a name in a chip's words cut to this many
 *  letters. */
export const NAMES = { r: 6, chip: 9, pad: 3, keep: 4, max: 24 };

/** Two boxes' shared area (px²), with one grown by pad all round: 0 when they
 *  stand at least pad apart. */
export function overlapArea(a, b, pad = 0){
  const w = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0) + pad;
  if (w <= 0) return 0;
  const h = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0) + pad;
  return h <= 0 ? 0 : w * h;
}
/** How much of `parts` lies on `others`: a word on an icon or a word counts,
 *  two icons on each other do not (no words are covered). */
export function costOf(parts, others, pad = 0){
  let sum = 0;
  for (const p of parts) for (const o of others) if (p.text || o.text) sum += overlapArea(p, o, pad);
  return sum;
}
/** Which spot: spots[{parts, d (how far from its real spot)}], nearest first
 *  (spots[0] is its real spot); cur: the index it stands at. To stay it only
 *  has to clear by pad; to move, by pad + keep. Nothing clears: the least
 *  overlap, and only for a real gain. */
export function chooseSpot(spots, cur, others, L = LIFT){
  const curCost = costOf(spots[cur].parts, others, L.pad);
  for (let i = 0; i < spots.length; i++) {
    if (curCost === 0 && spots[i].d > spots[cur].d - L.nearer) return cur;     // it is clear, and nothing is really nearer
    if (costOf(spots[i].parts, others, i === cur ? L.pad : L.pad + L.keep) === 0) return i;
  }
  let best = cur, bestCost = curCost;
  spots.forEach((s, i) => { const c = costOf(s.parts, others, L.pad); if (c < bestCost) { best = i; bestCost = c; } });
  return curCost - bestCost >= L.gain ? best : cur;
}
/** Words that lie on each other, apart, by the panel's one placer (marker_groups.js placeNames): units [{parts (their
 *  boxes, px, as drawn now), dy (px: how far it is moved down now), h (px: its height)}], over: what they keep clear of
 *  besides each other ([{x0, y0, x1, y1}]: the view's controls), bounds: the view's edges ([x0, y0, x1, y1]; none: no
 *  edge), past which a word is cut off. In order, each keeps clear of those before it where they went (the first moves
 *  only for a control or the edge): at its spot or a step of SPREAD.step of its height up or down, SPREAD.steps either
 *  way and as many more as take it wholly past a control that tall (a bar along the view's foot, from a spot anywhere
 *  under it; never far off past a tall column), nearest first, LIFT.pad clear; it stays where it
 *  stood while that is clear, moves only to a spot clear by LIFT.keep, and goes home the first time home is clear by
 *  that. Past the view's edge counts as covered (the placer's bounds): a word pushed off a control goes where the view
 *  shows it whole, never under the screen's edge while there is room (the owner's wall, 2026-12-25: an outdoor chip
 *  stepped down off the regrouped foot row, cut in half by the screen's foot). Returns each one's dy. */
export function placeWords(units, over = [], L = LIFT, bounds = null){
  const fixed = over.slice(), out = [];
  for (const U of units) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const p of U.parts) { x0 = Math.min(x0, p.x0); y0 = Math.min(y0, p.y0); x1 = Math.max(x1, p.x1); y1 = Math.max(y1, p.y1); }
    if (!(x1 > x0 && y1 > y0)) { out.push(0); continue; }
    const step = Math.max(1, U.h * SPREAD.step), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2 - U.dy, spots = [];
    const reach = SPREAD.steps + Math.ceil((y1 - y0 + 2 * L.pad + L.keep) / step);
    for (let i = 0; i <= reach; i++) for (const k of i ? [-i, i] : [0]) spots.push([cx, cy + k * step, i]);
    const N = { spots, hw: (x1 - x0 + L.pad) / 2, hh: (y1 - y0 + L.pad) / 2, prefer: spots.findIndex(s => Math.abs(s[1] - cy - U.dy) < 0.5) };
    // The edge only for a word the view can show whole, and that shows now (walking past one, it stands over the view).
    const edge = bounds && x0 >= bounds[0] && x1 <= bounds[2] && y1 - y0 < bounds[3] - bounds[1] && cy + U.dy - (y1 - y0) / 2 < bounds[3] && cy + U.dy + (y1 - y0) / 2 > bounds[1] ? bounds : null;
    // Back home once nothing covers it there (clear by 3 x keep, as the placer goes home): the edge never holds a word
    // away from a place on the view, however near the edge (a bar faded, its words go back; review B2).
    const home = spots[0];
    if (edge && U.dy && cx - N.hw >= edge[0] && cx + N.hw <= edge[2] && home[1] - N.hh >= edge[1] && home[1] + N.hh <= edge[3]
        && !MG.placeNames([{ spots: [home], hw: N.hw + 3 * L.keep, hh: N.hh + 3 * L.keep }], fixed, {})[0].under) {
      fixed.push({ x0: cx - N.hw, y0: home[1] - N.hh, x1: cx + N.hw, y1: home[1] + N.hh }); out.push(0); continue;
    }
    const at = MG.placeNames([N], fixed, { keep: L.keep, bounds: edge })[0].at, y = at ? at[1] : cy;
    fixed.push({ x0: cx - N.hw, y0: y - N.hh, x1: cx + N.hw, y1: y + N.hh });
    out.push(Math.round((y - cy) * 100) / 100);
  }
  return out;
}

/** The names of what is tracked as the 3D view shows them, by the rule every map's names go by (marker_groups.js
 *  layoutMarks), in screen px: items [{key, x, y (its dot's middle), r (its dot's radius), ink (how far round that its
 *  drawing reaches, up to where its name always stood: names stand clear of it), w, h (its name's pill), text}]; opts
 *  {over: what names keep clear of ([{x0, y0, x1, y1}]: the rooms' names and chips, the codes, the markers, the view's
 *  controls), bounds: [x0, y0, x1, y1] (the view), memo (layoutMarks': what it drew last time), size (the view's
 *  width, for the memo), open (a Set of the groups a tap opened), k (a wall's scale), widthOf(text) (a pill's width for
 *  these words, px)}. Each dot counts at least NAMES.r across for "on each other"; a pill keeps NAMES.pad clear of
 *  anything. Returns layoutMarks' {dots, chips, labels}. */
export function layoutNames(items, opts = {}){
  const k = opts.k > 0 ? opts.k : 1, pad = NAMES.pad;
  const marks = (items || []).map(it => {
    const r = Math.max(NAMES.r * k, it.r || 0);
    return { key: it.key, x: it.x, y: it.y, r, ink: Math.max(r, it.ink || 0), chip: Math.max(NAMES.chip * k, 1.5 * r),
             name: { hw: it.w / 2 + pad, hh: it.h / 2 + pad, gap: 1 }, label: String(it.text || ""), it };
  });
  // gap 1: a dot keeps a px round it (layoutMarks' px), its own name's spots just clear of that.
  // A closed chip's words: two or three names, else the first and how many more (marker_groups.js chipLabel); the
  // first and how many more too where all of them would be wider than half the view (a phone).
  const B = Array.isArray(opts.bounds) ? opts.bounds : null, wide = B ? (B[2] - B[0]) / 2 : Infinity;
  const widthOf = (text, h) => (typeof opts.widthOf === "function" ? opts.widthOf(text) : text.length * h * 0.55);
  const chipName = (ms) => {
    const names = ms.map(m => MG.shortName(m.it.text, NAMES.max)), h = ms[0].it.h;
    let text = MG.chipLabel(names, ms.length);
    if (!text) return null;
    if (widthOf(text, h) > wide && ms.length > 1) text = `${names.find(Boolean)} +${ms.length - 1}`;
    return { text, hw: widthOf(text, h) / 2 + pad, hh: h / 2 + pad, gap: 1 };
  };
  const memo = opts.memo && typeof opts.memo === "object" ? opts.memo : {}, fresh = !(memo.spots instanceof Map && memo.spots.size);
  const go = () => MG.layoutMarks(marks, { open: opts.open, over: opts.over, bounds: opts.bounds, px: 1, chipName, memo, size: opts.size,
                                           keep: NAMES.keep * k, slack: pad, lines: true, still: true });
  // The first layout of a view twice: placed in turn, each first name was held against where the later ones would
  // first stand, not where they went; laid out again from there, nothing hops at the next reading.
  if (fresh) go();
  return go();
}
/** The heights along a line, nearest first: 0, then each step within reach
 *  either way (from, to: the metres it may go, up is positive). */
export function heightSteps(from, to, step){
  const out = [0];
  for (let i = 1; i * step <= Math.max(-from, to) + 1e-6; i++) {
    if (-i * step >= from - 1e-6) out.push(-i * step);
    if (i * step <= to + 1e-6) out.push(i * step);
  }
  return out;
}
/** Where a sprite's own marks lie on screen: {x0, y0, x1, y1, text} (px) for
 *  camera c, a view W x H px; tw and th: how much of the sprite its marks fill. */
function spriteBox(_v, sp, c, W, H, tw, th){
  _v.setFromMatrixPosition(sp.matrixWorld);
  const k = 2 * Math.tan((c.fov || 40) / 2 * Math.PI / 180) / Math.max(1, H);
  const per = sp.material.sizeAttenuation === false ? k : k * c.position.distanceTo(_v);
  const w = sp.scale.x / per, h = sp.scale.y / per;
  _v.project(c);
  const cx = (_v.x * 0.5 + 0.5) * W - (sp.center.x - 0.5) * w, cy = (-_v.y * 0.5 + 0.5) * H + (sp.center.y - 0.5) * h;
  return { x0: cx - w * tw / 2, x1: cx + w * tw / 2, y0: cy - h * th / 2, y1: cy + h * th / 2, text: true };
}

/** Where world point p is in a view W x H px seen by camera c: [x, y] px, or null behind it (_v: a scratch Vector3). */
export function screenOf(_v, p, c, W, H){
  _v.copy(p).project(c);
  return _v.z > -1 && _v.z < 1 ? [(_v.x * 0.5 + 0.5) * W, (-_v.y * 0.5 + 0.5) * H] : null;
}
/** How many metres a px is at world point p, for camera c and a view H px high. */
export function perPx(p, c, H){
  if (c.isOrthographicCamera) return (c.top - c.bottom) / (c.zoom || 1) / Math.max(1, H);
  return 2 * Math.tan((c.fov || 40) / 2 * Math.PI / 180) * c.position.distanceTo(p) / Math.max(1, H);
}
/** The tracked things' names as they stand in a view (layoutNames' items, and ax, ay: where each name hangs from on
 *  the screen), from the tracked layer's names().items: those whose dot is in the view (one past its edge keeps its
 *  name over it, off the view with it). */
export function namesOnScreen(_v, items, c, W, H){
  const out = [];
  for (const it of items || []) {
    const d = screenOf(_v, it.at, c, W, H), a = d && screenOf(_v, it.top, c, W, H);
    if (!a || d[0] < 0 || d[0] > W || d[1] < 0 || d[1] > H) continue;
    const r = (it.rad || 0) / perPx(it.at, c, H);
    out.push({ key: it.key, x: d[0], y: d[1], r, ink: Math.max(r, Math.hypot(a[0] - d[0], a[1] - d[1])), w: it.w, h: it.h, text: it.text, ax: a[0], ay: a[1] });
  }
  return out;
}

/**
 * ctx = {THREE, camera(), size() ([W, H] px), any() (is anything raised at
 *        all), raised() ([{id, shown, hold (it stays this time: it is on the
 *        move), home (world: where its anchor stands, unmoved), lift (Vector3,
 *        as drawn now), minY, maxY (world, its line's reach), parts
 *        ([{ox, oy, w, h, text}], px from the anchor), hides(v, c, withCode),
 *        code (a code hangs from it), set(x, y, z)}]), texts() (every word
 *        showing: [{sprite, tw, th, owner, id}]), ready() (it is on screen),
 *        busy() (a flight, a check, a frame owed), movedAt() (the camera's
 *        last move), off() (real heights: editing), quality(), draw() (a frame,
 *        please), settled() (a move ended: what hides what, again), words()
 *        (optional: the names and chips to keep apart, in order: [{id, h, dy,
 *        parts ([{sprite, tw, th}]), set(dy)}]), covers() (optional: the
 *        view's controls over it, [{x0, y0, x1, y1}] px in the view), names()
 *        (optional: the tracked things' names, {k (a wall's scale), items:
 *        [{key, at (world: its dot's middle), top (world: where its name
 *        hangs from), rad (m: its dot's radius), w, h (px: its pill), text}],
 *        widthOf(text), lay(layout | null, at (Map key -> its top on the
 *        screen, [x, y]), toggle(groupKey)): true when anything moved}),
 *        count(word) (optional: an opt-in count, live_aboard_house.js
 *        NAME_WORDS)}
 */
export function createRaisedLayer(ctx){
  const { THREE } = ctx;
  const _v = new THREE.Vector3(), _r = new THREE.Vector3(), _u = new THREE.Vector3();
  let timer = null, lastSig = null, moving = [], runs = 0, moves = 0, lastMs = 0, disabled = false;
  // The names' layout (layoutNames): what it drew last time (layoutMarks' memo), the groups a tap opened, how it went.
  const memo = {}, open = new Set();
  let named = { n: 0, chips: 0, crowded: 0, ms: 0, runs: 0 };
  // An opt-in count (ctx.count: the house module's NAME_WORDS, once per page load each).
  const count = (word) => { if (ctx.count) ctx.count(word); };

  function boxesOf(I, x, y, z, c, W, H){
    _v.set(I.home.x + x, I.home.y + y, I.home.z + z).project(c);
    if (!(_v.z > -1 && _v.z < 1)) return null;
    const px = (_v.x * 0.5 + 0.5) * W, py = (-_v.y * 0.5 + 0.5) * H;
    return { px, py, parts: I.parts.map(p => ({ x0: px + p.ox - p.w / 2, x1: px + p.ox + p.w / 2, y0: py + p.oy - p.h / 2, y1: py + p.oy + p.h / 2, text: !!p.text })) };
  }
  /** Everywhere this one may stand in this view: {x, y, z, d, parts}, its real
   *  spot first, nearest next, and where it stands now. */
  function spotsOf(I, c, W, H){
    const out = [], add = (x, y, z, always = false) => {
      const b = boxesOf(I, x, y, z, c, W, H);
      if (!b && !always) return;
      if (!always && (b.px < 0 || b.px > W || b.py < 0 || b.py > H)) return;   // on the screen, or not at all
      out.push({ x, y, z, d: Math.hypot(x, y, z), parts: b ? b.parts : [] });
    };
    const from = Math.min(0, Math.max(I.minY - I.home.y, -LIFT.downM)), to = Math.max(0, Math.min(I.maxY - I.home.y, LIFT.upM));
    for (const y of heightSteps(from, to, LIFT.stepM)) add(0, y, 0, y === 0);
    // Looking down from high enough that a height moves nothing: aside, along the line.
    const a = boxesOf(I, 0, 0, 0, c, W, H), up = boxesOf(I, 0, 1, 0, c, W, H);
    if (a && up && Math.hypot(up.px - a.px, up.py - a.py) < LIFT.steepPx) {
      _r.setFromMatrixColumn(c.matrixWorld, 0).setY(0); _u.setFromMatrixColumn(c.matrixWorld, 1).setY(0);
      if (_r.lengthSq() > 1e-6 && _u.lengthSq() > 1e-6) {
        _r.normalize(); _u.normalize();
        const rx = _r.x, rz = _r.z, ux = _u.x, uz = _u.z;
        const side = boxesOf(I, rx, 0, rz, c, W, H), m = side ? Math.max(1, Math.hypot(side.px - a.px, side.py - a.py)) : 1;
        for (const g of new Set(LIFT.leanPx.map(px => Math.min(px / m, LIFT.leanM)))) {
          for (const [dx, dz] of [[ux, uz], [-ux, -uz], [rx, rz], [-rx, -rz]]) add(dx * g, 0, dz * g);
        }
      }
    }
    out.sort((p, q) => p.d - q.d);
    if (!out.some(s => s.x === I.lift.x && s.y === I.lift.y && s.z === I.lift.z)) {
      add(I.lift.x, I.lift.y, I.lift.z, true);
      out.sort((p, q) => p.d - q.d);
    }
    return out;
  }
  /** Every word that isn't a raised thing's own (those are its parts). */
  function wordsOf(items, c, W, H){
    const mine = new Set(items.filter(I => I.shown).map(I => I.id));
    return ctx.texts().filter(t => !(t.owner && mine.has(t.owner)))
      .map(t => ({ ...spriteBox(_v, t.sprite, c, W, H, t.tw, t.th), id: t.id }));
  }
  /** Where each one should stand now, as it stands in this view: to[id] = [x, y, z]. */
  function settle(items, words, c, W, H){
    const shown = items.filter(I => I.shown).sort((a, b) => (a.id < b.id ? -1 : 1)), to = new Map(), placed = new Map();
    const at = (I) => to.get(I.id) || [I.lift.x, I.lift.y, I.lift.z];
    for (const I of shown) { const b = boxesOf(I, I.lift.x, I.lift.y, I.lift.z, c, W, H); placed.set(I.id, b ? b.parts : []); }
    for (let pass = 0; pass < 2; pass++) {
      for (const I of shown) {
        if (I.hold) continue;
        let spots = spotsOf(I, c, W, H);
        const others = words.slice();
        for (const [id, parts] of placed) if (id !== I.id) others.push(...parts);
        const was = at(I);
        for (let tries = 0; tries < 8 && spots.length; tries++) {
          const cur = Math.max(0, spots.findIndex(s => s.x === was[0] && s.y === was[1] && s.z === was[2]));
          const S = spots[chooseSpot(spots, cur, others)];
          // One ray, only for a spot it is moved to: it must not end up behind what hides it.
          if (S.d > 0 && I.hides(_v.set(I.home.x + S.x, I.home.y + S.y, I.home.z + S.z), c, !!I.code)) { spots = spots.filter(s => s !== S); continue; }
          to.set(I.id, [S.x, S.y, S.z]);
          placed.set(I.id, S.parts);
          break;
        }
      }
    }
    return to;
  }
  /** The ease to where it goes next; nothing drawn when nothing moves. */
  function go(I, x, y, z){
    if (I.lift.x === x && I.lift.y === y && I.lift.z === z) return false;
    moving = moving.filter(m => m.id !== I.id);
    moving.push({ id: I.id, set: I.set, from: [I.lift.x, I.lift.y, I.lift.z], to: [x, y, z], t0: performance.now() });
    moves++;
    return true;
  }
  /** The view's controls over it (ctx.covers): [{x0, y0, x1, y1}] px. */
  const coversNow = () => (ctx.covers ? ctx.covers() || [] : [])
    .filter(o => o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite) && o.x1 > o.x0 && o.y1 > o.y0);
  /** The names and chips, apart (placeWords) and off the controls, before the
   *  names of what is tracked and anything on a line look for their spots:
   *  those see them where they go. They ease there. */
  function spread(c, W, H, off, covers){
    if (!ctx.words) return false;
    const units = ctx.words();
    const dys = off ? units.map(() => 0)
      : placeWords(units.map(U => ({ h: U.h, dy: U.dy, parts: U.parts.map(p => spriteBox(_v, p.sprite, c, W, H, p.tw, p.th)) })), covers, LIFT, [0, 0, W, H]);
    let changed = false;
    units.forEach((U, i) => {
      const from = U.dy, to = dys[i];
      if (Math.abs(from - to) < 0.5) return;                   // the same spot, worked out again to a hair: no ease
      U.set(to);                                             // where it goes, for the look below
      moving = moving.filter(m => m.id !== "word " + U.id);
      moving.push({ id: "word " + U.id, set: (x, y) => { void x; U.set(y); }, from: [0, from, 0], to: [0, to, 0], t0: performance.now(), word: true, back: () => U.set(from) });
      moves++;
      changed = true;
    });
    return changed;
  }
  const onScreen = (p, c, W, H) => screenOf(_v, p, c, W, H);
  /** What stands on a line, as drawn now: its marker and code, and its line down to its spot in short boxes. */
  function lineBoxes(items, c, W, H){
    const out = [];
    for (const I of items) {
      if (!I.shown) continue;
      const b = boxesOf(I, I.lift.x, I.lift.y, I.lift.z, c, W, H);
      // A marker's round face, not the square round it (its corners are empty): what a name keeps clear of.
      if (b) out.push(...b.parts.map(q => (q.text ? q : { ...q, x0: q.x0 + (q.x1 - q.x0) * 0.12, x1: q.x1 - (q.x1 - q.x0) * 0.12,
                                                           y0: q.y0 + (q.y1 - q.y0) * 0.12, y1: q.y1 - (q.y1 - q.y0) * 0.12 })));
      const foot = I.foot ? onScreen(I.foot, c, W, H) : null;
      if (!b || !foot) continue;
      const n = Math.max(1, Math.ceil(Math.hypot(foot[0] - b.px, foot[1] - b.py) / 10));
      for (let i = 0; i < n; i++) {
        const x0 = b.px + (foot[0] - b.px) * i / n, y0 = b.py + (foot[1] - b.py) * i / n;
        const x1 = b.px + (foot[0] - b.px) * (i + 1) / n, y1 = b.py + (foot[1] - b.py) * (i + 1) / n;
        // dot: a thin line, as a dot is: a name standing still keeps its place when a marker's line comes under it.
        out.push({ x0: Math.min(x0, x1) - 1.5, y0: Math.min(y0, y1) - 1.5, x1: Math.max(x0, x1) + 1.5, y1: Math.max(y0, y1) + 1.5, text: false, dot: true });
      }
    }
    return out;
  }
  /** The names of what is tracked, by every map's rule (layoutNames), clear of the rooms' names and chips where they
   *  go (spread, first), the other words, what stands on a line and the controls. Set at once, as the flat maps draw
   *  them; true when any moved. */
  function name(items, c, W, H, off, covers){
    const N = ctx.names ? ctx.names() : null;
    if (!N) return false;
    if (off) return !!N.lay(null);                          // editing: each name over its own dot
    const t0 = performance.now(), list = namesOnScreen(_v, N.items, c, W, H), at = new Map(list.map(it => [it.key, [it.ax, it.ay]]));
    const over = [...covers, ...ctx.texts().filter(t => !t.name).map(t => spriteBox(_v, t.sprite, c, W, H, t.tw, t.th)), ...lineBoxes(items, c, W, H)];
    const L = layoutNames(list, { over, bounds: [0, 0, W, H], memo, size: W, open, k: N.k, widthOf: N.widthOf });
    // Names it could not keep apart, as drawn (each pill NAMES.pad inside its box): one on another, on a word or a
    // control, or cut off by the view's edge. Where no spot is clear, a name takes the one covered least, as the flat
    // maps do; this says how often.
    const pad = NAMES.pad;
    const boxes = L.labels.map(l => ({ x0: l.x - l.hw + pad, y0: l.y - l.hh + pad, x1: l.x + l.hw - pad, y1: l.y + l.hh - pad }));
    let crowded = 0;
    boxes.forEach((b, i) => {
      if (b.x0 < 0 || b.y0 < 0 || b.x1 > W || b.y1 > H || boxes.some((o, j) => j !== i && overlapArea(b, o) > 0) || over.some(o => overlapArea(b, o) > 0)) crowded++;
    });
    named = { n: list.length, chips: L.chips.length, crowded, ms: Math.round((performance.now() - t0) * 100) / 100, runs: named.runs + 1,
              // What it was given, as it was given (the harness records a house's own readings to lay them out again).
              input: { W, H, k: N.k, items: list, over } };
    if (list.length > 1) count("laid");
    if (L.chips.length) count("grouped");
    if (crowded) count("crowded");
    return !!N.lay(L, at, toggle);
  }
  /** A tap on a group's chip: it opens round itself, or closes; laid out again at once. */
  function toggle(key){
    if (open.has(key)) open.delete(key); else { open.add(key); count("opened"); }
    lastSig = null;
    run();
  }
  function signature(items, c, W, H, off){
    const s = [c.matrixWorld.elements.map(v => v.toFixed(3)).join(), W, H, off ? 1 : 0];
    for (const I of items) s.push(I.id, I.shown ? 1 : 0, I.hold ? 1 : 0, Math.round(I.home.x * 2), Math.round(I.home.y * 2), Math.round(I.home.z * 2), I.parts.map(p => Math.round(p.w)).join("/"));
    let n = 0, sum = 0, wide = 0;
    for (const t of ctx.texts()) { n++; sum += t.sprite.id; wide += Math.round(t.tw * 100); }
    s.push(n, sum, wide);
    // The names: each one's dot on the screen to 2 px, and its words; the controls to 2 px.
    const N = ctx.names ? ctx.names() : null;
    if (N) for (const it of N.items) { const d = onScreen(it.at, c, W, H); s.push(it.key, it.text, d ? `${Math.round(d[0] / 2)},${Math.round(d[1] / 2)}` : "-"); }
    for (const o of coversNow()) s.push([o.x0, o.y0, o.x1, o.y1].map(v => Math.round(v / 2)).join(","));
    return s.join("|");
  }
  function run(){
    const c = ctx.camera(), [W, H] = ctx.size();
    if (!c || !W || !H) return;
    c.updateMatrixWorld();
    const items = ctx.raised(), off = disabled || ctx.off(), sig = signature(items, c, W, H, off);
    if (sig === lastSig) return;
    lastSig = sig;
    const t0 = performance.now(), covers = coversNow();
    let changed = spread(c, W, H, off, covers);
    changed = name(items, c, W, H, off, covers) || changed;
    if (off) { for (const I of items) changed = go(I, 0, 0, 0) || changed; }
    else {
      const to = settle(items, wordsOf(items, c, W, H), c, W, H);
      for (const I of items) { const p = to.get(I.id); if (p) changed = go(I, p[0], p[1], p[2]) || changed; }
    }
    for (const m of moving) if (m.back) { m.back(); m.back = null; }      // the words ease from where they were
    runs++;
    lastMs = performance.now() - t0;
    if (changed) ctx.draw();
  }
  function check(){
    timer = null;
    if (!ctx.ready() || !ctx.any()) return;                       // the next poll asks again
    const still = performance.now() - ctx.movedAt();
    if (still < LIFT.restMs || ctx.busy()) { timer = setTimeout(check, Math.max(60, LIFT.restMs - still)); return; }
    run();
  }
  return {
    /** The camera moved, or what shows may have changed: looked at once it rests. */
    touch(){ if (timer === null && ctx.any()) timer = setTimeout(check, LIFT.restMs); },
    /** The frame's clock (t: performance.now()): the moves, a step on. */
    tick(t){
      if (!moving.length) return;
      moving = moving.filter((m) => {
        const q = Math.min(1, Math.max(0, (t - m.t0) / LIFT.easeMs)), e = 1 - Math.pow(1 - q, 3);
        if (q >= 1) m.set(m.to[0], m.to[1], m.to[2]);          // exactly: the next look compares with it
        else m.set(m.from[0] + (m.to[0] - m.from[0]) * e, m.from[1] + (m.to[1] - m.from[1]) * e, m.from[2] + (m.to[2] - m.from[2]) * e);
        return q < 1;
      });
      if (!moving.length) ctx.settled();
    },
    /** How often to draw while something moves (ms), or 0. */
    rate(){ return moving.length ? LIFT.frameMs[ctx.quality() === "high" ? "high" : "low"] : 0; },
    /** What it stood on was built afresh: nothing is owed to the old one. */
    forget(){ moving = []; lastSig = null; },
    /** The words each raised thing lies on now: {pairs: [{a, b, area}], count,
     *  area, items, words, crowd (the rooms' names and chips on each other),
     *  names: {pairs, count, area, pills, out (cut off by the view's edge)}
     *  (the tracked things' names and chips on each other, on a word, a
     *  marker or its line, or a control)} (the harness counts them; the view
     *  never asks). */
    overlaps(){
      const c = ctx.camera(), [W, H] = ctx.size(), pairs = [];
      if (!c || !W || !H) return { pairs, count: 0, area: 0, items: 0, words: 0, crowd: [], names: { pairs: [], count: 0, area: 0, pills: 0, out: [] } };
      c.updateMatrixWorld();
      const items = ctx.raised().filter(I => I.shown), words = wordsOf(items, c, W, H);
      const placed = items.map(I => { const b = boxesOf(I, I.lift.x, I.lift.y, I.lift.z, c, W, H); return { id: I.id, parts: b ? b.parts : [] }; });
      placed.forEach((A, i) => {
        for (const p of A.parts) {
          for (const w of words) { const area = Math.round(overlapArea(p, w)); if (area > 0) pairs.push({ a: A.id, b: w.id, area }); }
          placed.forEach((B, j) => { if (j > i) for (const o of B.parts) if (p.text || o.text) { const area = Math.round(overlapArea(p, o)); if (area > 0) pairs.push({ a: A.id, b: B.id, area }); } });
        }
      });
      // The rooms' names and chips on each other (placeWords).
      const units = ctx.words ? ctx.words().map(U => ({ id: U.id, parts: U.parts.map(p => spriteBox(_v, p.sprite, c, W, H, p.tw, p.th)) })) : [], crowd = [];
      units.forEach((A, i) => units.forEach((B, j) => {
        if (j <= i) return;
        const area = Math.round(A.parts.reduce((s, p) => s + B.parts.reduce((t, o) => t + overlapArea(p, o), 0), 0));
        if (area > 0) crowd.push({ a: A.id, b: B.id, area });
      }));
      // The tracked things' names (layoutNames): on each other, on anything else that shows, past the view's edge.
      const texts = ctx.texts(), box = (t) => ({ ...spriteBox(_v, t.sprite, c, W, H, t.tw, t.th), id: t.id });
      // (A group's chip and an opened group's dots are markers where they stand, as a tag's dot is: names keep off them.
      // A motion marker counts; its thin line, as a dot, does not: a name standing still may keep its place over it.)
      const pills = texts.filter(t => t.name && !t.dot).map(box);
      const others = [...texts.filter(t => !t.name || t.dot).map(box), ...coversNow().map((o, i) => ({ ...o, id: o.id || `control ${i}` })),
                      ...lineBoxes(items, c, W, H).filter(o => !o.dot).map(o => ({ ...o, id: "marker" }))];
      const np = [];
      pills.forEach((A, i) => {
        pills.forEach((B, j) => { if (j > i) { const area = Math.round(overlapArea(A, B)); if (area > 0) np.push({ a: A.id, b: B.id, area }); } });
        for (const O of others) { const area = Math.round(overlapArea(A, O)); if (area > 0) np.push({ a: A.id, b: O.id, area }); }
      });
      const out = pills.filter(b => b.x0 < -0.5 || b.y0 < -0.5 || b.x1 > W + 0.5 || b.y1 > H + 0.5).map(b => b.id);
      return { pairs, count: pairs.length, area: pairs.reduce((s, q) => s + q.area, 0), items: items.length, words: words.length, crowd,
               names: { pairs: np, count: np.length, area: np.reduce((s, q) => s + q.area, 0), pills: pills.length, out,
                        boxes: pills.map(b => ({ id: b.id, box: [b.x0, b.y0, b.x1, b.y1].map(v => Math.round(v * 10) / 10) })) } };
    },
    /** A group's chip tapped (its key): opened round itself, or closed. */
    toggle(key){ if (key) toggle(key); },
    /** The harness's "before": every one at its real height (on: true), at once. */
    disable(on){
      disabled = !!on; lastSig = null; moving = [];
      if (disabled) {
        for (const I of ctx.raised()) I.set(0, 0, 0);
        if (ctx.words) for (const U of ctx.words()) U.set(0);
        const N = ctx.names ? ctx.names() : null;
        if (N) N.lay(null);
      }
      ctx.settled();
      ctx.draw();
      if (!disabled) run();
    },
    state(){
      return { armed: timer !== null, runs, moves, lastMs, easing: moving.length, disabled,
               items: ctx.raised().map(I => ({ id: I.id, shown: I.shown, lift: [I.lift.x, I.lift.y, I.lift.z].map(v => Math.round(v * 1000) / 1000) })),
               words: ctx.words ? ctx.words().map(U => ({ id: U.id, dy: Math.round(U.dy * 10) / 10 })) : [],
               names: { ...named, open: [...open] } };
    },
    dispose(){ if (timer !== null) clearTimeout(timer); timer = null; moving = []; lastSig = null; },
  };
}
