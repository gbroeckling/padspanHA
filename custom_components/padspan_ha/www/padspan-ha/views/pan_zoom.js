// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Shared pan/zoom viewport helper (gap #11, best-in-class roadmap: "map
// interaction parity... everywhere"). Extracted from maps.js's Rooms tab,
// where this exact function already lived as `_attachPanZoom` with only
// one caller — verified first that it was already fully generic (wheel
// zoom-at-cursor, mouse/touch drag-pan, pinch-to-zoom, dblclick-reset via
// a CSS transform on `inner`, no assumptions beyond that DOM shape) before
// moving it here so Overview's iso map, Mapping's Edit stage, and
// Calibration's Pin & Listen can all share the ONE implementation instead
// of three more hand-copies.
//
// Pure Live's own pinch-zoom (purelive.js's MapViewport) is NOT
// consolidated into this — it is a Preact hook-based component reimplementing
// the identical math imperatively is what THIS function already was for
// maps.js's plain-DOM style; the two paradigms don't share a call surface.
//
// `inner` must be an absolutely-positioned div filling `viewport`
// (transform-origin 0 0); `viewport` should have position:relative +
// overflow:hidden. This is pointer/keyboard-event-driven DOM interaction
// with no real layout geometry under the project's dom_shim.mjs (it never
// parses innerHTML or lays out real boxes) — verified live, not unit
// tested, the same convention this codebase already applies to
// iso_motion.js's mergeObjectLayer and traceback.js's frame renderer.
// The event paths (touch, pinch, mouse, wheel, keys) are driven through a
// small event-path DOM in tests/js/pan_zoom_touch.mjs (#90).
//
// The Overview's Flat map (plan_viewer.js) uses it too, with what a map in a
// page that scrolls needs (opts below): its zoom kept from one drawing to the
// next (initial, onChange), how each zoom came (onZoom: wheel, pinch, keys,
// button), zoom buttons (zoomBy), its own range (minScale, maxScale), a press
// that moved the map told from a tap (moved), and pageScroll: one finger
// scrolls the PAGE until the map is zoomed in, then moves the map; two
// fingers always pinch. The other callers fill their screen and keep one
// finger on the map.

const MIN_SCALE = 0.3, MAX_SCALE = 5;
const KEY_PAN_PX = 48;
// A press that went further than this (px) moved the map: it is no tap.
const TAP_SLOP_PX = 6;
const KEY_ZOOM_FACTOR = 1.2;

/** One wheel notch's zoom (in up, out down) on this viewport. A sideways scroll (no deltaY) zooms neither way. */
export function wheelFactor(e){ const d = e ? Number(e.deltaY) || 0 : 0; return d < 0 ? 1.12 : d > 0 ? 0.89 : 1; }
/** The flat Atlas's wheel zoom (views/lights_map.js: ctrl or ⌘ + the wheel, a trackpad's pinch), which zooms its
 *  drawing its own way (the drawing's width and the stage's scroll, with its own pinch and double tap, which
 *  attachPanZoom's transform, drag and double-click would fight): stepped by how far the wheel turned, so a mouse's
 *  notch (100 px) is about 18 % and a trackpad's few pixels a little; a page or line turn counted in pixels. */
export function wheelZoom(e){
  const d = e ? (Number(e.deltaY) || 0) * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1) : 0;
  return Math.exp(-Math.max(-300, Math.min(300, d)) * 0.002);
}

// One live pan/zoom per `opts.slot`. A view that redraws builds a new
// viewport and attaches again; the attachment before it in the same slot
// gives up its window listeners then, so they do not pile up redraw after
// redraw. A caller that draws one viewport at a time names its slot.
const _slots = new Map();

export function attachPanZoom(viewport, inner, opts = {}) {
  let signal;
  if (opts.slot) {
    const before = _slots.get(opts.slot);
    if (before) before.abort();
    const mine = new AbortController();
    _slots.set(opts.slot, mine);
    signal = mine.signal;
  }
  const minScale = opts.minScale || MIN_SCALE, maxScale = opts.maxScale || MAX_SCALE;
  const init = opts.initial || {};
  const s = { scale: Number(init.scale) || 1, tx: Number(init.tx) || 0, ty: Number(init.ty) || 0, dragging: false,
              startX: 0, startY: 0, startTx: 0, startTy: 0, pinchDist: 0, pinchScale: 1, moved: false };
  const zoomed = () => s.scale > 1.001;
  const apply = () => {
    inner.style.transform = `translate(${s.tx}px, ${s.ty}px) scale(${s.scale})`;
    // pageScroll: the browser scrolls the page under one finger while the map is not zoomed in; zoomed in, every
    // touch is the map's. Pinch zoom is never the browser's here (pan-x pan-y leaves it to the map).
    if (opts.pageScroll) viewport.style.touchAction = zoomed() ? "none" : "pan-x pan-y";
    if (opts.onChange) opts.onChange({ scale: s.scale, tx: s.tx, ty: s.ty });
  };
  const told = (way) => { if (opts.onZoom) opts.onZoom(way); };
  const zoomAt = (cx, cy, factor) => {
    const newScale = Math.min(maxScale, Math.max(minScale, s.scale * factor));
    const ratio = newScale / s.scale;
    // The zoom-at-cursor fixed-point math assumes cursor coordinates
    // relative to the inner element's own (untransformed) layout origin —
    // inner is flex-centred inside the viewport, so subtract its layout
    // offset. Without this, every zoom step drifts the content toward a
    // corner and it quickly flies off screen.
    const ox = inner.offsetLeft || 0, oy = inner.offsetTop || 0;
    const px = cx - ox, py = cy - oy;
    s.tx = px - ratio * (px - s.tx);
    s.ty = py - ratio * (py - s.ty);
    s.scale = newScale;
    apply();
  };
  const reset = () => { s.scale = 1; s.tx = 0; s.ty = 0; apply(); };
  // About the viewport's own middle: a key or a button has no pointer to zoom at.
  const zoomMid = (factor) => { const r = viewport.getBoundingClientRect(); zoomAt(r.width / 2, r.height / 2, factor); };
  // A drag handle inside the viewport (a light pin, a room vertex) handles
  // its own drag; the viewport's pan must not also fire for that same
  // mousedown, or the handle and the whole canvas would both move at once.
  // `opts.exclude` adds a caller's own handles (Beacon Tune's beacons,
  // [data-bk-id] — issue #90).
  const _excludeSel = "button,input,select,a,[data-light-pin],[data-room-handle]" +
    (opts.exclude ? "," + opts.exclude : "");
  const isExcluded = (t) => t.closest && t.closest(_excludeSel);

  viewport.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = viewport.getBoundingClientRect();
    zoomAt(e.clientX - r.left, e.clientY - r.top, wheelFactor(e));
    told("wheel");
  }, { passive: false });

  viewport.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || isExcluded(e.target)) return;
    s.dragging = true; s.moved = false; s.startX = e.clientX; s.startY = e.clientY; s.startTx = s.tx; s.startTy = s.ty;
    viewport.style.cursor = "grabbing";
  });
  window.addEventListener("mousemove", (e) => {
    if (!s.dragging) return;
    s.tx = s.startTx + (e.clientX - s.startX);
    s.ty = s.startTy + (e.clientY - s.startY);
    if (Math.hypot(e.clientX - s.startX, e.clientY - s.startY) > TAP_SLOP_PX) s.moved = true;
    apply();
  }, { signal });
  window.addEventListener("mouseup", () => { s.dragging = false; viewport.style.cursor = "grab"; }, { signal });

  // A touch's move and end go to the element it started on, even after a
  // redraw has taken that element out of the page (Beacon Tune redraws its
  // map every second while Auto-Cal runs), and from there they no longer
  // reach the viewport: the pan never ended, and the next beacon drag panned
  // the map under the finger (#90). So the gesture listens on each touch's
  // own element, and every touchstart sets the gesture up afresh.
  const touchEls = new Set();
  const onTouchMove = (e) => {
    // pageScroll, one finger left after a pinch on a map not zoomed in: the page's.
    if (opts.pageScroll && !s.dragging && !(s.pinchDist > 0)) return;
    // pageScroll: the browser is already scrolling the page under the first finger (the move can't be cancelled any
    // more): a second finger leaves the map alone, rather than the page scrolling and the map zooming at once.
    if (opts.pageScroll && e.cancelable === false) return;
    // The node the touch started on may have been redrawn away, so the move
    // no longer reaches the viewport's own preventDefault.
    if (e.cancelable !== false) e.preventDefault();
    if (e.touches.length === 1 && s.dragging) {
      s.tx = s.startTx + (e.touches[0].clientX - s.startX);
      s.ty = s.startTy + (e.touches[0].clientY - s.startY);
      if (Math.hypot(e.touches[0].clientX - s.startX, e.touches[0].clientY - s.startY) > TAP_SLOP_PX) s.moved = true;
      apply();
    } else if (e.touches.length === 2 && s.pinchDist > 0) {
      const dx = e.touches[0].clientX - e.touches[1].clientX, dy = e.touches[0].clientY - e.touches[1].clientY;
      const dist = Math.sqrt(dx * dx + dy * dy);
      // The one zoom range (zoomAt's minScale / maxScale), as the wheel, the keys and the buttons: it clamped to the
      // module's own 0.3-5 here, so a pinch on a map allowed 8x never passed 5x and pulled + 's 8x back to 5x.
      const want = s.pinchScale * (dist / s.pinchDist);
      const r = viewport.getBoundingClientRect();
      const cx = (e.touches[0].clientX + e.touches[1].clientX) / 2 - r.left;
      const cy = (e.touches[0].clientY + e.touches[1].clientY) / 2 - r.top;
      // zoomAt, so the pinch's centre stays under the fingers: it takes
      // off inner's layout offset, which this skipped (drift of (scale-1)
      // times the viewport's padding).
      zoomAt(cx, cy, want / s.scale);
      s.moved = true;
      told("pinch");
    }
  };
  const onTouchEnd = (e) => {
    s.dragging = false; s.pinchDist = 0;
    if (e.touches && e.touches.length) return;
    for (const t of touchEls) {
      t.removeEventListener("touchmove", onTouchMove);
      t.removeEventListener("touchend", onTouchEnd);
      t.removeEventListener("touchcancel", onTouchEnd);
    }
    touchEls.clear();
  };
  viewport.addEventListener("touchstart", (e) => {
    s.dragging = false; s.pinchDist = 0;
    if (e.touches.length === 1) {
      s.moved = false;
      if (isExcluded(e.target)) return;
      // pageScroll: one finger on a map not zoomed in scrolls the page (touch-action, apply above).
      if (opts.pageScroll && !zoomed()) return;
      s.dragging = true; s.startX = e.touches[0].clientX; s.startY = e.touches[0].clientY; s.startTx = s.tx; s.startTy = s.ty;
    } else if (e.touches.length === 2) {
      const dx = e.touches[0].clientX - e.touches[1].clientX, dy = e.touches[0].clientY - e.touches[1].clientY;
      s.pinchDist = Math.sqrt(dx * dx + dy * dy); s.pinchScale = s.scale;
    } else return;
    const t = e.target;
    if (t && !touchEls.has(t)) {
      touchEls.add(t);
      t.addEventListener("touchmove", onTouchMove, { passive: false });
      t.addEventListener("touchend", onTouchEnd);
      t.addEventListener("touchcancel", onTouchEnd);
    }
  }, { passive: false });
  viewport.addEventListener("touchmove", (e) => {
    if ((!opts.pageScroll || s.dragging || s.pinchDist > 0) && e.cancelable !== false) e.preventDefault();
  }, { passive: false });

  // `opts.dblclickReset === false`: the caller uses double-click itself
  // (Beacon Tune places a beacon with it); 0 and the returned reset() still work.
  if (opts.dblclickReset !== false) {
    viewport.addEventListener("dblclick", (e) => { if (!isExcluded(e.target)) reset(); });
  }

  // Keyboard nav (gap #11): arrows pan, +/- zoom (about the viewport's own
  // centre, since there is no cursor position to zoom at from a keypress),
  // 0 resets. Only fires while the viewport itself has focus — a global
  // keydown listener would hijack arrow keys from every text input and
  // select on the page. `opts.keyboard === false` opts a caller out
  // entirely (e.g. a view that already uses arrow keys for something else
  // at this same DOM level).
  if (opts.keyboard !== false) {
    viewport.tabIndex = viewport.tabIndex >= 0 ? viewport.tabIndex : 0;
    viewport.style.outline = viewport.style.outline || "none";
    viewport.addEventListener("keydown", (e) => {
      const key = e.key;
      let handled = true;
      if (key === "ArrowUp") { s.ty += KEY_PAN_PX; apply(); }
      else if (key === "ArrowDown") { s.ty -= KEY_PAN_PX; apply(); }
      else if (key === "ArrowLeft") { s.tx += KEY_PAN_PX; apply(); }
      else if (key === "ArrowRight") { s.tx -= KEY_PAN_PX; apply(); }
      else if (key === "+" || key === "=") { zoomMid(KEY_ZOOM_FACTOR); told("keys"); }
      else if (key === "-" || key === "_") { zoomMid(1 / KEY_ZOOM_FACTOR); told("keys"); }
      else if (key === "0") {
        reset();
      } else {
        handled = false;
      }
      if (handled) e.preventDefault();
    });
  }

  // A zoom kept from the drawing before, and pageScroll's touch-action, from the start.
  if (opts.initial || opts.pageScroll) apply();
  // zoomBy: a zoom button (− and +), about the middle. moved(): the last press panned or pinched the map, so its
  // click is no tap on what lies under it.
  return { reset, getState: () => ({ scale: s.scale, tx: s.tx, ty: s.ty }),
           zoomBy: (factor) => { zoomMid(factor); told("button"); }, moved: () => s.moved };
}
