# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Pan/zoom parity across Calibration's two phone-based map tabs, and the
real bug found while adding it to the second one.

2026-09-10: "do 2-10" (from a missing-features shortlist) — #7 was
"Pin & Listen already got pan/zoom (best-in-class gap #11); Roam, its
sibling tab, never did." While wiring Roam up to match, found live that
Pin & Listen's own map was INVISIBLE (~4px tall) — mapInner is
position:absolute, so its real content-driven height never propagates up to
mapWrap, which collapses to ~0px under overflow:hidden with no other in-flow
content. Fixed both by tying mapWrap's own box to the same aspect ratio the
SVG's own viewBox already uses.

Source-level pin, not a rendered-DOM test: pan_zoom.js's own header notes
this is "pointer/keyboard-event-driven DOM interaction with no real layout
geometry under the project's dom_shim.mjs" — the shim does no real CSS box
layout, so a getBoundingClientRect()-based assertion cannot be written here;
verified live instead (both tabs, screenshot + getBoundingClientRect() in a
real browser) before this file was added.
"""

from __future__ import annotations

from pathlib import Path

_CAL = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
        / "www" / "padspan-ha" / "views" / "calibration.js")


def _src() -> str:
    return _CAL.read_text(encoding="utf-8")


def _fn_block(name: str) -> str:
    src = _src()
    start = src.index(f"function {name}(")
    nxt = src.index("\nfunction ", start + 1)
    return src[start:nxt]


def test_pin_and_listen_calls_attach_pan_zoom():
    assert 'attachPanZoom(mapWrap, mapInner, { slot: "calibration-pin" })' in _fn_block("_pinAndListen")


def test_roam_now_calls_attach_pan_zoom_too():
    assert 'attachPanZoom(mapWrap, mapInner, { slot: "calibration-roam" })' in _fn_block("_roam")


def test_both_tabs_tie_the_wrapper_to_the_svgs_own_aspect_ratio():
    """The actual fix for the invisible-map bug: without this, mapWrap (a
    position:relative box with only an absolutely-positioned child) has no
    in-flow content and collapses to ~0px height under overflow:hidden."""
    for name in ("_pinAndListen", "_roam"):
        block = _fn_block(name)
        assert "mapWrap.style.aspectRatio = `100 / ${vbH}`;" in block, (
            f"{name} does not tie mapWrap's box to the SVG's own aspect ratio")


def test_roams_map_structure_matches_pin_and_listens():
    """Same wrap/inner shape attachPanZoom requires: viewport (position:
    relative) + inner (position:absolute, transform-origin 0 0)."""
    roam = _fn_block("_roam")
    assert 'const mapWrap = el("div", { style: "position:relative;' in roam
    inner = 'const mapInner = el("div", { style: "position:absolute;top:0;left:0;width:100%;height:100%;transform-origin:0 0" });'
    assert inner in roam and inner in _fn_block("_pinAndListen")


# ── The floor drawn from its traced rooms (the owner, 2026-12-22) ────────────
# Pin & Listen, Roam and Model drew their dots over a plan's picture (mapImageUrl in an <image>) and refused a plan
# without one; the Radio verifier copied that screen. A plan's picture is for setting up and lining up only, and covers
# only part of a floor: each draws its floor whole from the traced rooms in metres now, by floor.

import json
import shutil
import subprocess

import pytest

_NODE = shutil.which("node")


def _code(src: str) -> str:
    return "\n".join(l for l in src.splitlines() if not l.strip().startswith("//"))


def test_calibrations_screens_draw_the_floor_never_a_plan_picture():
    src = _src()
    code = _code(src)
    for banned in ("mapImageUrl", "<image", "image.filename", "image?.filename", "image.height", "image.width"):
        assert banned not in code, banned
    for text in ("Selected map has no image", "No map image available"):
        assert text not in src, text
    for name in ("_pinAndListen", "_roam"):
        block = _fn_block(name)
        assert "const floorId = _calFloorId(ctx, cs);" in block and "_floorPlan(ctx, floorId," in block, name
        assert "mapInner.innerHTML = FD.houseSvg(F.rooms, F.vb, (u) =>" in block, name
        assert "_floorPoints(ctx, pts, floorId)" in block and "p.map_id === cs.mapId" not in block, name
    model = _fn_block("_modelTab")
    assert "const html = FD.houseSvg(F.rooms, F.vb, (u) => {" in model and "coverage_by_map?.[mid]" not in model
    # A point is saved in metres, and where it also lands on its floor's measured plan (_planFrac).
    save = _fn_block("_buildSavePanel")
    assert "x_m:       cs.pinX," in save and "y_m:       cs.pinY," in save and "floor_id:  pinFloor," in save
    assert "...(onPlan ? { map_id: onPlan.id, x_frac: onPlan.x, y_frac: onPlan.y } : {})," in save
    # The floor is picked by floor (every floor with traced rooms or a plan), never by plan.
    setup = _fn_block("_setup")
    assert "opt.value = `__floor__${fid}`;" in setup and "cs._floorId = fid;" in setup


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_floor_helpers_place_points_by_metres(tmp_path):
    """_calFloorId, _floorPoints, _floorPlan, _drawingFrac, _planFrac and _floorConf, run with the real floor drawing
    (robovac_link.js) and placement maths (stack_transform.js)."""
    src = _src()
    helpers = (src[src.index("function _floorDrawn("):src.index("// The steps' names in the panel's language")]
               + src[src.index("let _innermostRooms = false;"):src.index("// ── Beacon collection helpers")]
               + src[src.index("function _pointInPoly("):])
    views = _CAL.parent
    head = (f"const FD = await import({json.dumps((views / 'robovac_link.js').as_uri())});\n"
            f"const PV = await import({json.dumps((views / 'plan_viewer.js').as_uri())});\n"
            f"const {{ metresToMapFrac, mapFracToMetres }} = await import({json.dumps((views / 'stack_transform.js').as_uri())});\n"
            "const t = (s) => s;\n")
    script = head + helpers + r"""
const ok = (c, m) => { if (!c) { console.error('FAIL ' + m); process.exit(1); } };
const near = (a, b) => Math.abs(a - b) < 1e-6;
const geo = { Den: { floor_id: 'upper', points_m: [[0, 0], [4, 0], [4, 3], [0, 3]] }, Hall: { floor_id: 'upper', points_m: [[4, 0], [6, 0], [6, 3], [4, 3]] },
              Kitchen: { floor_id: 'main', points_m: [[0, 0], [5, 0], [5, 5], [0, 5]] } };
// Two plans of the upper floor, only p2 measured (10 m by 10 m from the origin); none on main.
const tfs = { p2: { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 10, rotation_rad: 0, shear_rad: 0 } };
const ctx = { state: { model: { room_geometry_m: geo, map_transforms: tfs },
  maps: { list: [{ id: 'p1', floor_id: 'upper' }, { id: 'p2', floor_id: 'upper' }] } } };
// The floor: Beacon and floor's pick, else its plan's.
ok(_calFloorId(ctx, { _floorId: 'main', mapId: 'p1' }) === 'main' && _calFloorId(ctx, { mapId: 'p1' }) === 'upper'
   && _calFloorId(ctx, { mapId: null }) === null, 'floor');
// Points on the floor at their metres (one with no floor: its plan's), robot points too; none without metres.
const pts = [{ id: 'a', floor_id: 'upper', x_m: 1, y_m: 1, map_id: '' }, { id: 'b', map_id: 'p1', x_m: 2, y_m: 2 },
             { id: 'c', floor_id: 'main', x_m: 1, y_m: 1 }, { id: 'd', floor_id: 'upper', map_id: 'p1' }];
ok(_floorPoints(ctx, pts, 'upper').map(p => p.id).join() === 'a,b', 'points');
// The drawing: the whole floor (both rooms), its box holding a spot off the rooms too; its rooms as room_bounds.
const F = _floorPlan(ctx, 'upper', [[7, 1]]);
ok(F.rooms.map(r => r.name).join() === 'Den,Hall' && F.vb[0] < 0 && F.vb[0] + F.vb[2] > 7 && near(F.vbH, F.vb[3] / F.vb[2] * 100), 'plan ' + F.vb);
ok(_detectRoom(5, 1, F.rb) === 'Hall' && _detectRoom(1, 1, F.rb) === 'Den' && _detectRoom(8, 1, F.rb) === '', 'rooms in metres');
const fr = _drawingFrac(F, F.vb[0] + F.vb[2] / 2, F.vb[1]);
ok(near(fr.x_frac, 0.5) && near(fr.y_frac, 0), 'drawing fraction');
// The plan a point is also kept on: a measured plan whose picture holds the spot (p1 has no scale), else none.
let f = _planFrac(ctx, 'p1', 'upper', 2, 3);
ok(f && f.id === 'p2' && near(f.x, 0.2) && near(f.y, 0.3), 'plan frac ' + JSON.stringify(f));
// Off every plan's picture: no plan, the point in metres alone; never pulled to the plan's edge (it was 1, 0 there).
ok(_planFrac(ctx, 'p2', 'upper', 50, -5) === null, 'off the plan: ' + JSON.stringify(_planFrac(ctx, 'p2', 'upper', 50, -5)));
ok(_planFrac(ctx, 'p1', 'main', 1, 1) === null, 'no measured plan: metres alone');
// Two measured plans side by side on one floor (A 0..10 m across, B 10..20 m), a third (C) over A's left half with the
// Pantry traced on it, and a LiDAR scan (S) over all of it: the owner's main floor has three plans, each part of it.
const sq = (ox, w) => ({ origin_x_m: ox, origin_y_m: 0, scale_x_m: w, scale_y_m: 10, rotation_rad: 0, shear_rad: 0 });
const two = { state: { model: { room_geometry_m: geo, map_transforms: { A: sq(0, 10), B: sq(10, 10), C: sq(0, 5), S: sq(-5, 40) } },
  maps: { list: [{ id: 'S', floor_id: 'main', kind: 'scan', room_bounds: { Pantry: {} } }, { id: 'A', floor_id: 'main' },
                 { id: 'B', floor_id: 'main' }, { id: 'C', floor_id: 'main', room_bounds: { Pantry: { type: 'poly', points: [] } } }] } } };
// A spot on plan B is kept on B, though A was picked (it was A's, at A's right edge).
f = _planFrac(two, 'A', 'main', 15, 5, 'Garage');
ok(f && f.id === 'B' && near(f.x, 0.5) && near(f.y, 0.5), 'on plan B: ' + JSON.stringify(f));
// On A and C: the picked plan, unless the point's room is traced on the other; never the scan.
ok(_planFrac(two, 'A', 'main', 2, 5, 'Den').id === 'A' && _planFrac(two, 'A', 'main', 2, 5, 'Pantry').id === 'C', 'room plan first');
ok(_planFrac(two, 'C', 'main', 7, 5, 'Pantry').id === 'A', 'the room plan only where it holds the spot');
// Beyond A and B, only the scan covers it: no plan; the point is saved in metres alone.
ok(_planFrac(two, 'A', 'main', 25, 5, 'Deck') === null && _planFrac(two, 'S', 'main', -2, 5) === null, 'no plan holds it');
// A floor whose rooms are traced on its plan only (none on the map of the house) is drawn from those traces, in metres
// through the plan's placement, the arithmetic "Put it on the map" writes; one with a plan with a scale and no room
// yet, from that plan's outline, to tap on. Where the house has rooms on a floor, only those.
const ctx3 = { state: { model: { room_geometry_m: {}, map_transforms: {
    up: { origin_x_m: 2, origin_y_m: 1, scale_x_m: 10, scale_y_m: 8 }, b: { origin_x_m: 0, origin_y_m: 0, scale_x_m: 6, scale_y_m: 4 } } },
  maps: { list: [{ id: 'up', floor_id: 'upper', room_bounds: { Den: { type: 'poly', points: [[0, 0], [0.5, 0], [0.5, 0.5]] },
                                                                Nook: { type: 'circle', cx: 0.5, cy: 0.5, r: 0.1 } } },
                 { id: 'b', floor_id: 'basement' }, { id: 'x', floor_id: 'basement', room_bounds: { Shed: { type: 'poly', points: [[0, 0], [1, 0], [1, 1]] } } }] } } };
const T = _floorPlan(ctx3, 'upper', []);
ok(T.rooms.map(r => r.name).join() === 'Den,Nook' && near(T.rooms[0].poly[1][0], 7) && near(T.rooms[0].poly[2][1], 5)
   && near(T.rooms[1].circle[0], 7) && near(T.rooms[1].circle[2], 0.9) && T.outline.length === 0, 'traced ' + JSON.stringify(T.rooms));
ok(_detectRoom(6, 2, T.rb) === 'Den' && _outlineSvg(T, 1) === '', 'traced rooms take the tap');
// x has no scale: its Shed is not drawn; b's outline is, 6 m by 4 m, inside the drawing's box.
const O = _floorPlan(ctx3, 'basement', []);
ok(O.rooms.length === 0 && O.outline.length === 1 && near(O.outline[0][2][0], 6) && near(O.outline[0][2][1], 4)
   && O.vb[0] < 0 && O.vb[0] + O.vb[2] > 6 && O.vb[1] + O.vb[3] > 4, 'outline ' + JSON.stringify(O));
ok(_outlineSvg(O, 1).includes('data-cal-outline="1" points="0,0 6,0 6,4 0,4"'), 'outline drawn ' + _outlineSvg(O, 1));
// A floor partly put on the map: the house's rooms first, and the rooms still traced on its plan only beside them, so
// a tap in one is in that room (it was saved with room "" there); a name on the map of the house, on any floor, is
// never drawn a second time from a plan.
const ctx4 = { state: { ...ctx3.state, model: { ...ctx3.state.model, room_geometry_m: { Hall: { floor_id: 'upper', points_m: [[0, 0], [3, 0], [3, 3]] },
                                                                                         Nook: { floor_id: 'main', points_m: [[0, 0], [1, 0], [1, 1]] } } } } };
const P4 = _floorPlan(ctx4, 'upper', []);
ok(P4.rooms.map(r => r.name).join() === 'Hall,Den' && near(P4.rooms[1].poly[1][0], 7), 'the house first, then the plan only ' + JSON.stringify(P4.rooms));
ok(_detectRoom(6, 2, P4.rb) === 'Den' && _detectRoom(2.5, 0.5, P4.rb) === 'Hall', 'a tap in a room on its plan only');
// A name traced on two plans: the first in room_precedence order (created, then id), as "Put it on the map" writes it;
// a circle with no radius is 0.12 of its plan, the server's own default.
const tfAt = (ox) => ({ origin_x_m: ox, origin_y_m: 0, scale_x_m: 10, scale_y_m: 10 });
const pair = (a, b) => ({ state: { model: { room_geometry_m: {}, map_transforms: { A: tfAt(0), B: tfAt(100) } },
  maps: { list: [{ id: 'A', floor_id: 'f', ...a, room_bounds: { Den: { type: 'circle', cx: 0.5, cy: 0.5 } } },
                 { id: 'B', floor_id: 'f', ...b, room_bounds: { Den: { type: 'circle', cx: 0.5, cy: 0.5, r: 0.2 } } }] } } });
const den = (c) => _floorRooms(c, 'f').find(r => r.name === 'Den').circle;
ok(near(den(pair({ created: '2026-02-01' }, { created: '2026-01-01' }))[0], 105) && near(den(pair({ created: '2026-02-01' }, { created: '2026-01-01' }))[2], 2), 'the older plan');
ok(near(den(pair({}, {}))[0], 5) && near(den(pair({}, {}))[2], 1.2), 'no dates: by id; no radius: 0.12');
ok(_floorRooms(pair({}, {}), 'f').length === 1, 'one Den');
// The house's room scoreboard, for this floor's rooms.
const rc = { rooms: { Den: { accuracy: 0.5, point_count: 3 }, Kitchen: { accuracy: 0.1, point_count: 4 } },
             confusion_pairs: [{ true_room: 'Den', pred_room: 'Hall', count: 2 }, { true_room: 'Kitchen', pred_room: 'Den', count: 1 }] };
const fc = _floorConf(rc, F);
ok(Object.keys(fc.rooms).join() === 'Den' && fc.confusion_pairs.length === 1 && _floorConf(null, F) === null, 'floor conf');
console.log('ok');
"""
    (tmp_path / "run.mjs").write_text(script, encoding="utf-8")
    r = subprocess.run([_NODE, str(tmp_path / "run.mjs")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr + r.stdout


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_a_point_is_saved_on_the_floor_it_was_collected_on(tmp_path):
    """Roam saved with the floor shown, not the capture's: a floor changed in Beacon and floor while a point was being
    collected put its metres on the other floor. Rendered for real: refused there, with Discard; saved on its own
    floor, with the plan that holds it; and the next target says where it is in metres, not in % of a drawing."""
    views = _CAL.parent
    shim = (Path(__file__).parent / "js" / "dom_shim.mjs").as_uri()
    script = f"""import {{ install, flush }} from {json.dumps(shim)};
install(globalThis);
const CAL = await import({json.dumps(_CAL.as_uri())});
""" + r"""
const made = [];
const create = document.createElement;
document.createElement = (t) => { const n = create(t); made.push(n); return n; };
const el = (tag, attrs = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') n.className = v; else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else if (v != null) n.setAttribute(k, String(v));
  }
  for (const c of [].concat(kids)) if (c != null && c !== false) n.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c)));
  return n;
};
const any = () => new Proxy(() => document.createElement('span'), { get: (_t, k) => (k === Symbol.toPrimitive || k === 'toString' ? () => '' : k === 'then' ? undefined : any()) });
const loose = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });
const ok = (c, m) => { if (!c) { console.error('FAIL ' + m); process.exit(1); } };
const saved = [];
const state = { view: 'calibration', dataMode: 'live', _modelLoaded: true, settings: { data_mode: 'live' },
  model: { floors: [{ id: 'main', name: 'Main' }, { id: 'upper', name: 'Upper' }],
           room_geometry_m: { Kitchen: { floor_id: 'main', points_m: [[0, 0], [10, 0], [10, 8], [0, 8]] },
                              Den: { floor_id: 'upper', points_m: [[0, 0], [6, 0], [6, 5], [0, 5]] } },
           map_transforms: { E: { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 8 } } },
  maps: { list: [{ id: 'E', floor_id: 'main' }] }, calibration: { points: [], model: {} },
  live: { snapshot: { data_mode: 'live', ble: { radios: [], advertisements: [] }, objects: { list: [] } } },
  _calib: { tab: 'roam', deviceId: 'dev', mapId: 'E', _floorId: 'upper', duration: 15, pinX: 3, pinY: 4, pinFloor: 'main',
            pinRoom: 'Kitchen', pinLabel: 'Roam: Kitchen', collecting: false, stopFlag: false,
            readings: { 'AA:01': { name: 'r1', samples: [-60, -61, -62] } }, savedThisSession: 0 } };
const ctx = loose({ state, hass: { states: {}, user: { is_admin: true } },
  helpers: loose({ el, esc: (s) => String(s), helpBtn: () => el('button', {}, '?'), radioShortId: (s) => s, errorText: String, scannerStatus: () => 'ok' }),
  actions: loose({ renderRooms() {}, calibrationGet: async () => state.calibration, telemetryEvent() {},
                   calibrationSavePoint: async (p) => { saved.push(p); return { ok: true }; } }), toast() {} });
const draw = () => { made.length = 0; const r = CAL.render(ctx); return { r, text: r.textContent, save: made.find(n => n.localName === 'button' && n.textContent.includes('Save Point')) }; };
// Collected on Main; Upper picked meanwhile: no Save, the way back said, Discard kept.
let d = draw();
ok(!d.save && d.text.includes("The floor was changed while this point was collected") && d.text.includes('Go back to Main') && d.text.includes('Discard'), d.text.slice(-600));
// Pin & Listen opened on Upper with it: the capture stays (it was thrown away there), refused with Discard, and its
// pin, a spot on Main, is not drawn on Upper's drawing.
state._calib.tab = 'pin';
d = draw();
const drawn = () => made.map(n => n.innerHTML || '').join('');
ok(!d.save && d.text.includes("The floor was changed while this point was collected") && d.text.includes('Go back to Main')
   && d.text.includes('Discard') && state._calib.readings && state._calib.readings['AA:01'] && state._calib.pinX === 3,
   'pin & listen ' + d.text.slice(-600) + JSON.stringify(state._calib));
ok(drawn().includes('>Den</text>') && !drawn().includes('data-cal-pin'), 'pin drawn on the other floor');
// Discard there: the capture and its pin go.
made.find(n => n.localName === 'button' && n.textContent === 'Discard').click();
ok(state._calib.readings === null && state._calib.pinX === null, 'discard ' + JSON.stringify(state._calib));
// A pin left on Main with nothing collected at it goes when Upper's Pin & Listen opens, as before.
Object.assign(state._calib, { pinX: 2, pinY: 2, pinFloor: 'main', readings: null });
d = draw();
ok(state._calib.pinX === null && !drawn().includes('data-cal-pin'), 'an idle pin elsewhere ' + JSON.stringify(state._calib));
// Its own floor: a pin collected on Upper is drawn and saved there.
Object.assign(state._calib, { pinX: 3, pinY: 4, pinFloor: 'upper', pinRoom: 'Den', readings: { 'AA:01': { name: 'r1', samples: [-60] } } });
d = draw();
ok(d.save && drawn().includes('data-cal-pin'), 'pin on its floor ' + d.text.slice(-300));
// Back in Roam with the Main capture: back on Main it is saved there, at its metres, on the plan that holds it.
Object.assign(state._calib, { tab: 'roam', pinX: 3, pinY: 4, pinFloor: 'main', pinRoom: 'Kitchen', readings: { 'AA:01': { name: 'r1', samples: [-60, -61, -62] } } });
state._calib._floorId = 'main';
d = draw();
ok(d.save, 'no save on its own floor ' + d.text.slice(-400));
d.save.click();
for (let i = 0; i < 50 && !saved.length; i++) await new Promise((r) => globalThis._realSetTimeout(r, 5));
const p = saved[0];
ok(p && p.floor_id === 'main' && p.x_m === 3 && p.y_m === 4 && p.map_id === 'E' && Math.abs(p.x_frac - 0.3) < 1e-9 && Math.abs(p.y_frac - 0.5) < 1e-9, JSON.stringify(p));
// The next target in metres (Upper's Den is all uncovered: a target with no room says where, in metres).
state._calib = { ...state._calib, _floorId: 'upper', readings: null, pinX: null, pinY: null, pinRoom: null };
state.model.room_geometry_m = { Kitchen: state.model.room_geometry_m.Kitchen };
state.model.room_geometry_m.Den = { floor_id: 'upper', points_m: [[0, 0], [1, 0], [1, 1], [0, 1]] };
d = draw();
ok(/Position: -?\d+\.\d m × -?\d+\.\d m/.test(d.text) || d.text.includes('Go to: Den'), d.text.slice(-500));
ok(!d.text.includes('%  ×') && !/Position: \d+% ×/.test(d.text), 'no % position');
console.log('ok');
"""
    (tmp_path / "run.mjs").write_text(script, encoding="utf-8")
    r = subprocess.run([_NODE, str(tmp_path / "run.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr[-3000:] + r.stdout[-2000:]

