// pan_zoom.js under a small event-path DOM (#90).
//
// dom_shim.mjs dispatches nothing, so this builds the one thing the bugs are
// about: an event goes to its target and up through parentNode, and a node a
// redraw took out of the page no longer reaches the viewport or window. Runs
// the SHIPPED attachPanZoom: a touch pan whose node is replaced mid-gesture,
// a beacon touched after it, a pinch, and the mouse/wheel/keyboard/
// double-click paths every caller (Pin & Listen, Roam, Rooms, Beacon Tune)
// shares.
//
// Run: node tests/js/pan_zoom_touch.mjs <views dir>
// Prints one JSON line: { <scenario>: {scale, tx, ty, ...} }.
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const winL = {};
globalThis.window = {
  addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); },
  removeEventListener(t, f) { winL[t] = (winL[t] || []).filter(x => x !== f); },
};
const ROOT = { parentNode: null, _root: true, l: {} };

class El {
  constructor(parent, attrs = {}) { this.parentNode = parent; this.attrs = attrs; this.l = {}; this.style = {};
    this.offsetLeft = 0; this.offsetTop = 0; this.tabIndex = -1; }
  addEventListener(t, f) { (this.l[t] = this.l[t] || []).push(f); }
  removeEventListener(t, f) { this.l[t] = (this.l[t] || []).filter(x => x !== f); }
  closest(sel) {
    for (let n = this; n && n instanceof El; n = n.parentNode) {
      if (sel.split(",").some(s => /^\[[\w-]+\]$/.test(s.trim()) && s.trim().slice(1, -1) in n.attrs)) return n;
    }
    return null;
  }
  getBoundingClientRect() { return { left: 0, top: 0, width: 400, height: 300 }; }
}

// target, then each ancestor, then window if the path reaches the page.
function fire(target, type, props = {}) {
  const ev = { type, target, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {}, ...props };
  let n = target;
  for (; n; n = n.parentNode) {
    for (const f of [...((n.l || {})[type] || [])]) f(ev);
    if (n._root) for (const f of [...(winL[type] || [])]) f(ev);
  }
  return ev;
}
const pt = (x, y) => ({ clientX: x, clientY: y });

const { attachPanZoom } = await import(pathToFileURL(join(process.argv[2], "pan_zoom.js")).href);

function setup(opts) {
  const viewport = new El(ROOT);
  const inner = new El(viewport);
  inner.offsetLeft = 8; inner.offsetTop = 8;  // the viewport's padding, as Beacon Tune's
  const svg = new El(inner);
  const beacon = new El(svg, { "data-bk-id": "bk1" });
  const lightPin = new El(svg, { "data-light-pin": "p1" });
  const pz = attachPanZoom(viewport, inner, opts);
  return { viewport, inner, svg, beacon, lightPin, pz, st: () => ({ ...pz.getState(), transform: inner.style.transform }) };
}

const out = {};

// A touch pan; mid-gesture the 1 s redraw replaces the SVG it started on.
{
  const T = setup({ exclude: "[data-bk-id]", dblclickReset: false });
  fire(T.svg, "touchstart", { touches: [pt(100, 100)] });
  fire(T.svg, "touchmove", { touches: [pt(150, 100)] });
  const mid = T.st();
  T.svg.parentNode = null;                       // innerHTML = ... : out of the page
  const svg2 = new El(T.inner);
  const beacon2 = new El(svg2, { "data-bk-id": "bk1" });
  fire(T.svg, "touchmove", { touches: [pt(200, 120)] });
  const afterRedraw = T.st();
  fire(T.svg, "touchend", { touches: [] });
  // Then a beacon is dragged: the map must not move under it.
  fire(beacon2, "touchstart", { touches: [pt(300, 200)] });
  const mv = fire(beacon2, "touchmove", { touches: [pt(10, 10)] });
  fire(beacon2, "touchend", { touches: [] });
  out.replacedNode = { mid, afterRedraw, afterBeacon: T.st(), beaconMovePrevented: mv.defaultPrevented,
    listenersLeft: (T.svg.l.touchmove || []).length + (T.svg.l.touchend || []).length };
}

// The same, never latched even when the end is lost entirely.
{
  const T = setup({ exclude: "[data-bk-id]", dblclickReset: false });
  fire(T.svg, "touchstart", { touches: [pt(100, 100)] });
  fire(T.svg, "touchmove", { touches: [pt(140, 100)] });
  T.svg.parentNode = null;                       // and no touchend at all
  const svg2 = new El(T.inner);
  const beacon2 = new El(svg2, { "data-bk-id": "bk1" });
  fire(beacon2, "touchstart", { touches: [pt(300, 200)] });
  fire(beacon2, "touchmove", { touches: [pt(10, 10)] });
  out.lostEnd = T.st();
}

// Pinch about (150, 100): the content under the fingers' centre stays put.
{
  const T = setup();
  fire(T.svg, "touchstart", { touches: [pt(100, 100), pt(200, 100)] });
  fire(T.svg, "touchmove", { touches: [pt(50, 100), pt(250, 100)] });
  const s = T.pz.getState();
  // content point that was under (150,100) at scale 1: (150-8, 100-8)
  out.pinch = { ...s, centreX: 8 + s.tx + s.scale * 142, centreY: 8 + s.ty + s.scale * 92 };
  fire(T.svg, "touchend", { touches: [pt(250, 100)] });
  fire(T.svg, "touchend", { touches: [] });
  out.pinchCleanup = (T.svg.l.touchmove || []).length;
}

// Shared paths, as before: mouse pan, wheel at the cursor, keys, double-click.
{
  const T = setup();
  fire(T.svg, "mousedown", { button: 0, ...pt(10, 10) });
  for (const f of winL.mousemove) f(pt(40, 30));
  for (const f of winL.mouseup) f({});
  out.mouse = T.st();
  fire(T.svg, "wheel", { deltaY: -1, ...pt(108, 58) });
  out.wheel = T.st();
  fire(T.viewport, "keydown", { key: "ArrowLeft" });
  fire(T.viewport, "keydown", { key: "+" });
  out.keys = T.st();
  fire(T.svg, "dblclick", {});
  out.dblclick = T.st();
  // a one-finger pan on an attached node moves once, not twice
  fire(T.svg, "touchstart", { touches: [pt(0, 0)] });
  fire(T.svg, "touchmove", { touches: [pt(25, 5)] });
  fire(T.svg, "touchend", { touches: [] });
  out.touchPan = T.st();
  // a drag handle never pans
  fire(T.lightPin, "mousedown", { button: 0, ...pt(0, 0) });
  for (const f of winL.mousemove) f(pt(90, 90));
  for (const f of winL.mouseup) f({});
  out.handle = T.st();
}
{
  const T = setup({ dblclickReset: false });
  fire(T.svg, "touchstart", { touches: [pt(0, 0)] });
  fire(T.svg, "touchmove", { touches: [pt(30, 0)] });
  fire(T.svg, "touchend", { touches: [] });
  fire(T.svg, "dblclick", {});
  out.noDblReset = T.st();
}

// pageScroll (the Overview's Flat map, a map in a page that scrolls): one finger on the map not zoomed in is the
// page's (no preventDefault, touch-action pan-x pan-y, the map stays); two fingers pinch; zoomed in, one finger moves
// the map and every touch is the map's (touch-action none). The zoom kept from the drawing before (initial), each
// change told (onChange), each zoom's way told (onZoom), the buttons' zoomBy, and a press that moved the map told
// from a tap (moved).
{
  const changes = [], ways = [];
  const T = setup({ pageScroll: true, minScale: 0.5, maxScale: 8, onChange: (st) => changes.push(st), onZoom: (w) => ways.push(w) });
  const startTouch = T.viewport.style.touchAction;
  const st0 = fire(T.svg, "touchstart", { touches: [pt(100, 100)] });
  const mv0 = fire(T.svg, "touchmove", { touches: [pt(100, 160)] });
  fire(T.svg, "touchend", { touches: [] });
  const oneFinger = { ...T.st(), prevented: mv0.defaultPrevented || st0.defaultPrevented, moved: T.pz.moved() };
  fire(T.svg, "touchstart", { touches: [pt(100, 100), pt(200, 100)] });
  const pmv = fire(T.svg, "touchmove", { touches: [pt(50, 100), pt(250, 100)] });
  fire(T.svg, "touchend", { touches: [pt(250, 100)] });
  fire(T.svg, "touchend", { touches: [] });
  const pinch = { ...T.st(), prevented: pmv.defaultPrevented, touchAction: T.viewport.style.touchAction, moved: T.pz.moved() };
  fire(T.svg, "touchstart", { touches: [pt(100, 100)] });
  const mv1 = fire(T.svg, "touchmove", { touches: [pt(130, 110)] });
  fire(T.svg, "touchend", { touches: [] });
  const zoomedDrag = { ...T.st(), prevented: mv1.defaultPrevented, moved: T.pz.moved() };
  fire(T.svg, "touchstart", { touches: [pt(100, 100)] });
  fire(T.svg, "touchend", { touches: [] });
  const tapMoved = T.pz.moved();
  T.pz.zoomBy(1.25);
  const button = T.st();
  T.pz.reset();
  out.pageScroll = { startTouch, oneFinger, pinch, zoomedDrag, tapMoved, button, afterReset: { ...T.st(), touchAction: T.viewport.style.touchAction },
    ways, changes: changes.length };
  // A new drawing starts at the zoom the one before had (initial), its touch-action set at once.
  const K = setup({ pageScroll: true, initial: { scale: 2, tx: -40, ty: -10 } });
  out.kept = { ...K.st(), touchAction: K.viewport.style.touchAction };
  // The other callers: no touch-action written, no transform at attach.
  const O = setup();
  out.othersUntouched = { touchAction: O.viewport.style.touchAction || "", transform: O.inner.style.transform || "" };
}

// One zoom range for every way of zooming (the caller's minScale / maxScale): a pinch past 5x on a map allowed 8x, a
// slight pinch at + 's 8x stays at 8x, and a caller with no range keeps the module's 5x for a pinch too.
{
  const pinchBy = (T, d0, d1) => {
    fire(T.svg, "touchstart", { touches: [pt(200 - d0 / 2, 100), pt(200 + d0 / 2, 100)] });
    fire(T.svg, "touchmove", { touches: [pt(200 - d1 / 2, 100), pt(200 + d1 / 2, 100)] });
    fire(T.svg, "touchend", { touches: [] });
    return T.pz.getState().scale;
  };
  const A = setup({ pageScroll: true, minScale: 0.5, maxScale: 8 });
  const sevenX = pinchBy(A, 50, 350);
  const B = setup({ pageScroll: true, minScale: 0.5, maxScale: 8 });
  B.pz.zoomBy(10);
  const atPlus = B.pz.getState().scale;
  const afterSlight = pinchBy(B, 100, 106);
  const C = setup();
  const plain = pinchBy(C, 50, 350);
  // pageScroll: the page already scrolling under the first finger (moves no longer cancelable): a second finger does
  // not zoom the map as well.
  const D = setup({ pageScroll: true });
  fire(D.svg, "touchstart", { touches: [pt(100, 100)] });
  fire(D.svg, "touchmove", { touches: [pt(100, 120)], cancelable: false });
  fire(D.svg, "touchstart", { touches: [pt(100, 120), pt(200, 120)] });
  const mv = fire(D.svg, "touchmove", { touches: [pt(50, 120), pt(250, 120)], cancelable: false });
  fire(D.svg, "touchend", { touches: [] });
  out.oneRange = { sevenX, atPlus, afterSlight, plain, scrolling: { scale: D.pz.getState().scale, prevented: mv.defaultPrevented } };
}

console.log(JSON.stringify(out));
