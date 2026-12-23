# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Calibration → Radio verifier (views/radio_verifier.js): every radio of a floor on its plan; the phone held right next
to one for VERIFY_S seconds; one evaluation of what was heard (verified, too close to call, louder, a wrong radio at the
dot with its case, deaf, heard by no receiver), the same one a saved check is read back with; double verified when the
phone's own beacon is also placed within DEAD_ON_M of it; a deaf radio can be disabled, a disabled one re-enabled. A
verified check is saved as a calibration point at the radio (with its receiver_check); every change is the owner's press
with an Undo."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.random_forest import RandomForestLocator

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _store() -> CalibrationStore:
    store = CalibrationStore.__new__(CalibrationStore)
    store.hass = MagicMock()
    store.hass.data = {}
    store.store = AsyncMock()
    store.data = {"points": [], "model": {}}
    store._rf = RandomForestLocator()
    store._model = None
    return store


def _point(**kw):
    p = {"map_id": "m", "x_m": 1.0, "y_m": 2.0, "floor_id": "upper", "room": "Closet",
         "scanner_readings": [{"source": "AA", "rssi_samples": [-40.0, -41.0, -42.0]}]}
    p.update(kw)
    return p


def test_the_check_is_kept_on_the_point_and_cleaned():
    s = _store()
    placed = {"x_m": 1.4, "y_m": 2.3, "floor_id": "upper", "room": "Closet", "by": "map", "extra": "dropped"}
    c = s._clean_point(_point(receiver_check={"source": "AA", "placed": placed, "junk": 1}))
    # The held receiver's own result rides on the check: its median (as the store's) and how many readings.
    assert c["receiver_check"] == {"source": "AA", "placed": {"x_m": 1.4, "y_m": 2.3, "floor_id": "upper", "room": "Closet", "by": "map"},
                                   "db": -41.0, "n": 3}
    # Not placed while it was held there: kept as None, so the verifier can say so.
    c = s._clean_point(_point(receiver_check={"source": "AA", "placed": {"x_m": float("nan"), "y_m": 1}}))
    assert c["receiver_check"]["placed"] is None
    # Any other point has none, and a check without a receiver is no check; the old name is not read.
    assert "receiver_check" not in s._clean_point(_point())
    assert "receiver_check" not in s._clean_point(_point(receiver_check={"placed": placed}))
    assert "receiver_check" not in s._clean_point(_point(radio_check={"source": "AA", "placed": placed}))


def test_the_tab_and_its_module_load_on_first_use():
    src = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert 'TABS.push(["radios", t("Radio verifier")]);' in src
    assert 'if (cs.tab === "radios") root.appendChild(_radiosTab(ctx, el, cs, calData));' in src
    assert "import(`./radio_verifier.js${" in src and 'from "./radio_verifier.js' not in src
    # _findBeaconAds hands back the object it matched: where the phone was placed is read from that one.
    assert "return { myAds, perRadio, targetAddr, obj: matched };" in src
    rv = (_WWW / "views" / "radio_verifier.js").read_text(encoding="utf-8")
    # Disabling is Overview's "Disabled" (radio_disabled_set), not a setting of its own; the masked set is status_dot's.
    assert "ctx.actions.radioDisabledSet(r.source, on)" in rv and "excluded_scanners" not in rv
    assert "maskedSources(ctx.state.settings)" in rv
    # A room's outline is room_spot's (one test of inside, one of a wall's distance), not one of its own.
    assert "insideRoom(x, y, P)" in rv and "clearance(x, y, P)" in rv
    # Every move goes through one command with a backup; the stored field is receiver_check.
    assert '"padspan_ha/fabric_scanners_place"' in rv and "fabric_scanner_position_set" not in rv
    assert "receiver_check: { source: r.source, placed: res.placed }" in rv and "radio_check" not in rv


def test_the_counts_are_a_closed_list_with_words_in_the_report():
    from custom_components.padspan_ha import telemetry as T
    rv = (_WWW / "views" / "radio_verifier.js").read_text(encoding="utf-8")
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    assert 'ctx.actions.telemetryEvent("radio_verify:" + k)' in rv and 'h.phase(ctx.state) !== "sample"' in rv
    labels = ib[ib.index('if (a === "radio_verify")'):]
    labels = labels[:labels.index("}[b] || b}`;")]
    for k in T.RADIO_VERIFY_ACTIONS:
        assert f"{k}: " in labels, k
    # Every word the card counts is on the list: the kinds, the wrong radio's cases, the actions.
    for k in ("verified", "too_close", "louder", "deaf", "unheard", "double", "wrong_radio_swapped", "wrong_radio_misplaced",
              "wrong_radio_unplaced", "nudged", "swapped", "moved_here", "placed_here", "moved", "check_removed", "undone",
              "disabled", "reenabled"):
        assert k in T.RADIO_VERIFY_ACTIONS, k
    for k in ("nudged", "swapped", "moved_here", "placed_here", "moved", "check_removed", "undone"):
        assert f'"{k}"' in rv, k


_FILES = ("radio_verifier.js", "status_dot.js", "room_spot.js", "i18n.js", "robovac_link.js", "iso_motion.js")


def _run_node(tmp_path: Path, script: str) -> None:
    """The verifier with the small modules it imports (status_dot, room_spot, i18n, robovac_link: the floor drawing,
    iso_motion), as ES modules beside a script."""
    for f in _FILES:
        shutil.copy(_WWW / "views" / f, tmp_path / f)
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "run.js").write_text(script, encoding="utf-8")
    r = subprocess.run([_NODE, str(tmp_path / "run.js")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr + r.stdout


_HEAD = r"""
import { readFileSync } from 'node:fs';
const V = await import('./radio_verifier.js');
const ok = (c, m) => { if (!c) { console.error('FAIL ' + m); process.exit(1); } };
const S = (...xs) => ({ samples: xs });
"""


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_evaluation_rooms_and_cases(tmp_path):
    _run_node(tmp_path, _HEAD + r"""
const pos = { A: { x_m: 1, y_m: 1, z_m: 2.2, floor_id: 'upper' }, B: { x_m: 6, y_m: 1, z_m: 2.0, floor_id: 'upper' },
              C: { x_m: 1, y_m: 1, floor_id: 'main' } };
// The floor's radios, a disabled one too though the snapshot leaves it out.
const list = V.floorRadios(pos, [{ source: 'A', display_name: 'Closet M5', area_name: 'Spare Closet', last_heard_s: 3 }],
                           { B: { marked_at: 'x' } }, 'upper');
ok(list.length === 2 && list[0].name === 'B' && list[0].disabled && list[0].heard_s === null, 'list ' + JSON.stringify(list));
ok(list[1].name === 'Closet M5' && list[1].room === 'Spare Closet' && list[1].z_m === 2.2 && !list[1].disabled, 'radio');
ok(V.silent({ heard_s: null }) && V.silent({ heard_s: V.SILENT_S + 1 }) && !V.silent({ heard_s: 5 }), 'silent');
// means: the store's median, masked receivers left out.
const m = V.means({ A: S(-40, -42, -38, -41), B: S(-70), C: S(-60, -61, -62) }, new Set(['C']));
ok(m.A.db === -40.5 && m.A.n === 4 && m.B.n === 1 && !m.C, 'means ' + JSON.stringify(m));
// The evaluation.
const ev = (src, r, o) => V.evaluate(src, V.means(r), o);
const v1 = ev('A', { A: S(-40, -41, -42), B: S(-70, -70, -71) });
ok(v1.kind === 'verified' && v1.db === -41 && v1.other === 'B' && v1.margin === 29, 'verified ' + JSON.stringify(v1));
ok(ev('A', { A: S(-60, -60, -60) }).kind === 'verified' && ev('A', { A: S(-60, -60, -60) }).other === null, 'alone');
ok(ev('A', { A: S(-50, -50, -50), B: S(-52, -52, -52) }).kind === 'too_close', 'tie above');
ok(ev('A', { A: S(-52, -52, -52), B: S(-50, -50, -50) }).kind === 'too_close', 'tie below');
ok(ev('A', { A: S(-60, -60, -60), B: S(-55, -55, -55) }).kind === 'louder', 'louder');
// Fewer than MIN_SAMPLES readings of a receiver: not counted, as the store keeps none of it; heard once or twice is
// too few readings to tell, never deaf (deaf: not once, while others heard the phone).
const few = ev('A', { A: S(-30, -30), B: S(-60, -60, -60) });
ok(few.kind === 'few' && few.n === 2, 'too few is few ' + JSON.stringify(few));
ok(ev('A', { A: S(-70), B: S(-60, -60, -60) }).kind === 'few', 'once is few');
ok(ev('A', {}).kind === 'unheard' && ev('A', { A: S(-40), B: S(-50, -50) }).kind === 'unheard', 'unheard');
// A different receiver right here: far louder than the one tapped, at the level of a phone held beside a receiver.
const w = ev('A', { A: S(-62, -62, -62), B: S(-36, -36, -36) });
ok(w.kind === 'wrong_radio' && w.other === 'B', 'wrong ' + JSON.stringify(w));
ok(ev('A', { B: S(-36, -36, -36), C: S(-70, -70, -70) }).kind === 'wrong_radio', 'wrong, A silent');
ok(ev('A', { A: S(-72, -72, -72), B: S(-58, -58, -58) }).kind === 'louder', 'far but not near-field: louder');
ok(ev('A', { B: S(-65, -65, -65), C: S(-75, -75, -75) }).kind === 'deaf', 'A deaf, B 3 m off');
ok(ev('A', { A: S(-62, -62, -62), B: S(-36, -36, -36) }, { beside: new Set(['B']) }).kind === 'louder', 'B beside A');
ok(ev('A', { A: S(-75, -75, -75), B: S(-56, -56, -56) }, { near: -58 }).kind === 'wrong_radio', 'a weak phone');
// The level: from the phone's own checks, NEAR_FIELD_DB at most.
ok(V.nearLevel([], 'p') === V.NEAR_FIELD_DB, 'near default');
const chk = (db, dev) => ({ device_id: dev, receiver_check: { source: 'A', db, n: 5 } });
ok(V.nearLevel([chk(-48, 'p'), chk(-46, 'p'), chk(-30, 'q')], 'p') === -57, 'near weak phone');
ok(V.nearLevel([chk(-35, 'p')], 'p') === V.NEAR_FIELD_DB, 'near strong phone');
// Which wrong radio: B not on this floor's plan, swapped (this session, or A loudest at B's dot), else B's dot wrong.
ok(V.wrongCase('A', 'X', pos, 'upper', [], {}) === 'unplaced' && V.wrongCase('A', 'C', pos, 'upper', [], {}) === 'unplaced', 'unplaced');
ok(V.wrongCase('A', 'B', pos, 'upper', [], { B: { kind: 'wrong_radio', other: 'A' } }) === 'swapped', 'swapped, session');
const atB = (rd) => ({ x_m: 6.2, y_m: 1, floor_id: 'upper', scanner_readings: rd });
ok(V.wrongCase('A', 'B', pos, 'upper', [atB([{ source: 'A', mean_rssi: -40, sample_count: 5 }, { source: 'B', mean_rssi: -66, sample_count: 5 }])], {}) === 'swapped', 'swapped, point');
ok(V.wrongCase('A', 'B', pos, 'upper', [atB([{ source: 'A', mean_rssi: -70, sample_count: 5 }, { source: 'B', mean_rssi: -40, sample_count: 5 }])], {}) === 'misplaced', 'misplaced');
ok(V.wrongCase('A', 'B', pos, 'upper', [], {}) === 'misplaced', 'misplaced, nothing known');
// Checks read from the points through the same evaluation; the newest counts; a moved receiver is unverified again.
const rd = (a, b) => [{ source: 'A', mean_rssi: a, sample_count: 5 }, { source: 'B', mean_rssi: b, sample_count: 5 }];
const at = (o) => ({ id: 'p1', x_m: 1.2, y_m: 1, floor_id: 'upper', collected_at: '2026-12-21T10:00:00', scanner_readings: rd(-40, -70), ...o });
ok(V.radioChecks([at({})], pos).A && !V.radioChecks([at({})], pos).A.double, 'plain point verifies');
ok(!V.radioChecks([at({ x_m: 3 })], pos).A, 'too far');
ok(!V.radioChecks([at({ floor_id: 'main' })], pos).A, 'other floor');
ok(!V.radioChecks([at({ scanner_readings: rd(-70, -40) })], pos).A, 'another loudest');
ok(!V.radioChecks([at({ scanner_readings: rd(-41, -42) })], pos).A, 'too close is no check');
ok(!V.radioChecks([at({})], pos, new Set(['A'])).A, 'a masked receiver is no check');
const dead = { source: 'A', placed: { x_m: 1.6, y_m: 1.5, floor_id: 'upper', room: 'Spare Closet' }, db: -38, n: 15 };
ok(V.radioChecks([at({ receiver_check: dead })], pos).A.double, 'double');
// The held receiver's own result comes from the record, its reading gated out of the point or not.
ok(V.radioChecks([at({ receiver_check: dead, scanner_readings: rd(-90, -70).slice(1) })], pos).A, 'record');
ok(!V.radioChecks([at({ receiver_check: { ...dead, n: 2 } })], pos).A, 'record with too few');
ok(!V.radioChecks([at({ receiver_check: { ...dead, placed: { ...dead.placed, x_m: 4 } } })], pos).A.double, 'placed too far');
ok(V.radioChecks([at({ receiver_check: { ...dead, placed: { ...dead.placed, floor_id: 'main' } } })], pos).A.off_m === Infinity, 'placed below');
ok(V.radioChecks([at({ receiver_check: { ...dead, placed: null } })], pos).A.off_m === null, 'not placed');
const older = at({ receiver_check: dead, collected_at: '2026-12-20T10:00:00' }), newer = at({});
ok(!V.radioChecks([newer, older], pos).A.double && !V.radioChecks([older, newer], pos).A.double, 'newest counts');
ok(V.placedOff({ x_m: 0, y_m: 0, floor_id: 'f' }, { x_m: 3, y_m: 4, floor_id: 'f' }) === 5, 'off');
// Where the phone was placed: not found, found but not heard now (_stale) or not placed, placed.
ok(!V.placedNow(null).found && V.placedNow({ _stale: true, x_m: 1, y_m: 1, floor_id: 'f' }).placed === null, 'stale');
ok(V.placedNow({ _stale: true }).found && V.placedNow({ x_m: 1, y_m: 2, floor_id: 'f', room: 'R', placed_by: 'map' }).placed.room === 'R', 'placed');
// The room a check is filed under: well inside an outline, that room; on a wall or outside, its own room where that is
// drawn on this floor; else ask (null), the nearest rooms first.
const geo = { Closet: { floor_id: 'upper', points_m: [[0, 0], [2, 0], [2, 2], [0, 2]] },
              Hall: { floor_id: 'upper', points_m: [[2, 0], [5, 0], [5, 2], [2, 2]] },
              Garage: { floor_id: 'main', points_m: [[0, 0], [9, 0], [9, 9], [0, 9]] },
              Round: { floor_id: 'upper', type: 'circle', cx_m: 10, cy_m: 10, r_m: 1 } };
ok(V.roomAt(geo, 'upper', 1, 1, '') === 'Closet' && V.roomAt(geo, 'main', 1, 1, 'Closet') === 'Garage', 'room');
ok(V.roomAt(geo, 'upper', 10, 10, '') === 'Round', 'circle');
ok(V.roomAt(geo, 'upper', 1.95, 1, 'Hall') === 'Hall' && V.roomAt(geo, 'upper', 1.95, 1, 'Closet') === 'Closet', 'on a wall: its own');
ok(V.roomAt(geo, 'upper', 1.95, 1, 'Garage') === null && V.roomAt(geo, 'upper', 1.95, 1, '') === null, 'on a wall: ask');
ok(V.roomAt(geo, 'upper', 1, -0.2, 'Closet') === 'Closet' && V.roomAt(geo, 'upper', 7, 7, '') === null, 'outside');
const near = V.roomsNear(geo, 'upper', 1.95, 1);
ok(near[0] === 'Closet' && near[1] === 'Hall' && !near.includes('Garage'), 'rooms near ' + near);
// The checks at a moved receiver's old spot; they move with it only on its own floor.
const ck = (id, x, src, fl) => ({ id, x_m: x, y_m: 1, floor_id: fl || 'upper', receiver_check: { source: src } });
const pts = [ck('a', 1.1, 'A'), ck('b', 4, 'A'), ck('c', 1, 'B'), ck('d', 1, 'A', 'main')];
const oc = V.oldChecks(pts, [{ source: 'A', from: pos.A, to: { ...pos.A, x_m: 1.3 } }]);
ok(oc.points.map(p => p.id).join() === 'a' && oc.canMove, 'old checks ' + JSON.stringify(oc));
ok(!V.oldChecks(pts, [{ source: 'A', from: pos.A, to: { x_m: 1, y_m: 1, floor_id: 'main' } }]).canMove, 'other floor');
ok(V.oldChecks(pts, [{ source: 'B', from: pos.B, to: pos.A }]) === null, 'none');
// A nudge: NUDGE_M the way the arrow points on the floor as drawn, which is the fabric's own metres (x right, y down).
const nearly = (a, b) => Math.abs(a[0] - b[0]) < 1e-9 && Math.abs(a[1] - b[1]) < 1e-9;
ok(nearly(V.nudged(1, 1, 'right'), [1.1, 1]) && nearly(V.nudged(1, 1, 'left'), [0.9, 1])
   && nearly(V.nudged(1, 1, 'up'), [1, 0.9]) && nearly(V.nudged(1, 1, 'down'), [1, 1.1]), 'nudge');
ok(V.nudged(1, 1, 'sideways') === null, 'no arrow');
// The floors, by floor id, never by plan: each with traced rooms (one with no floor is the main one) or a placed
// receiver, in the model's order, then the rest; a floor with neither is left out.
const fl = V.verifierFloors({ floors: [{ id: 'upper', name: 'Upper' }, { id: 'main', name: 'Main' }, { id: 'attic', name: 'Attic' }],
  room_geometry_m: { Den: { points_m: [[0, 0], [1, 0], [1, 1]] }, Deck: { floor_id: '__outside__', points_m: [[0, 0], [1, 0], [1, 1]] } },
  scanner_positions_m: { X: { floor_id: 'upper', x_m: 1, y_m: 1 }, Y: { floor_id: 'attic' } } });
ok(fl.map(f => f.id).join() === 'upper,main,__outside__' && fl[0].name === 'Upper' && fl[2].name === 'Outside', 'floors ' + JSON.stringify(fl));
ok(V.verifierFloors({}).length === 0 && V.verifierFloors(null).length === 0, 'no floors');
// A press on the drawing, in metres: the drawing fitted into its box whole and centred.
const L = await import('./robovac_link.js');
ok(nearly(L.tapMetres({ left: 10, top: 20, width: 200, height: 100 }, [0, 0, 10, 10], 110, 70), [5, 5]), 'tap centre');
ok(nearly(L.tapMetres({ left: 0, top: 0, width: 100, height: 50 }, [2, 3, 4, 2], 100, 50), [6, 5]), 'tap corner');
ok(L.tapMetres({ left: 0, top: 0, width: 0, height: 0 }, [0, 0, 1, 1], 0, 0) === null, 'no box');
console.log('ok');
""")


# A fake panel for the card: a tiny el() (the tree's text and its buttons), a clock the loop's timers move on at once,
# the actions recorded.
_PANEL = r"""
let clock = 1.8e12;
Date.now = () => clock;
globalThis.setTimeout = (fn, ms) => { clock += ms || 0; Promise.resolve().then(fn); return 0; };
const el = (tag, attrs, kids) => ({ tag, attrs: attrs || {}, style: {}, kids: [].concat(kids ?? []), appendChild(k) { this.kids.push(k); },
  addEventListener() {}, querySelector() { return null; }, set innerHTML(v) { this.kids.push(v); } });
const text = (n) => typeof n === 'string' ? n : (n && n.kids ? n.kids.map(text).join(' ') : '');
const buttons = (n, out = []) => { if (n && n.tag === 'button') out.push(n); for (const k of (n && n.kids) || []) buttons(k, out); return out; };
const settle = async () => { for (let i = 0; i < 1500; i++) await new Promise(r => setImmediate(r)); };
const pos0 = { A: { x_m: 1, y_m: 1, z_m: 2.2, floor_id: 'upper' }, B: { x_m: 6, y_m: 1, z_m: 2.0, floor_id: 'upper' } };
function panel(o = {}) {
  const log = { ws: [], saved: [], deleted: [], events: [], toasts: [] };
  const cs = { deviceId: 'irk:x', tab: 'radios', _rv: { pick: o.pick || 'A', phase: 'idle', run: 0, heard: {} } };
  const ctx = { state: { view: 'calibration', settings: { disabled_radios: {} },
      model: { map_transforms: o.tfs || { m: {} }, scanner_positions_m: JSON.parse(JSON.stringify(o.pos || pos0)),
               room_geometry_m: o.geo || { Closet: { floor_id: 'upper', points_m: [[0, 0], [3, 0], [3, 3], [0, 3]] } },
               floors: o.floors || [{ id: 'upper', name: 'Upper' }] },
      // A plan of the floor (no picture needed: the verifier draws the rooms); a check keeps its place on it.
      maps: { list: o.maps || [{ id: 'm', name: 'Upper', floor_id: 'upper' }] },
      live: { snapshot: { ble: { radios: [{ source: 'A', display_name: 'Closet M5', last_heard_s: 2 },
                                          { source: 'B', display_name: 'Hall M5', last_heard_s: 2 }] } } },
      calibration: { points: o.points || [] } },
    actions: { renderRooms() {}, refreshSnapshotQuiet: async () => { if (o.onRefresh) o.onRefresh(ctx); },
      wsCall: async (type, data) => { log.ws.push([type, JSON.parse(JSON.stringify(data))]); return server(type, data); },
      calibrationSavePoint: async (p) => { log.saved.push(p); const point = { ...p, id: 'cp_' + log.saved.length }; ctx.state.calibration.points.push(point); return { ok: true, point }; },
      calibrationGet: async () => ctx.state.calibration,
      calibrationDeletePoint: async (id) => { log.deleted.push(id); ctx.state.calibration.points = ctx.state.calibration.points.filter(p => p.id !== id); },
      telemetryEvent: (n) => log.events.push(n), modelRefresh: async () => {}, radioDisabledSet: async () => {} },
    helpers: { esc: (s) => s, errorText: String }, toast: (msg) => log.toasts.push(msg) };
  // The server's one way to change points (CalibrationStore.async_change_points): the change, and its Undo kept there.
  const kept = {};
  const server = (type, data) => {
    const cal = ctx.state.calibration, changes = cal.changes || (cal.changes = []);
    const copy = (x) => JSON.parse(JSON.stringify(x));
    if (type === 'padspan_ha/calibration_remove_checks' || type === 'padspan_ha/calibration_move_points') {
      const id = 'pc_' + log.ws.length, ids = data.point_ids || Object.keys(data.moves);
      const gone = data.point_ids ? copy(cal.points.filter(p => ids.includes(p.id))) : [];
      // Nothing named is there any more: nothing changed, no Undo kept (async_change_points' change_id None).
      if (data.point_ids && !gone.length) return { ok: true, change_id: null, removed: 0, moved: 0 };
      const back = {};
      if (data.point_ids) cal.points = cal.points.filter(p => !ids.includes(p.id));
      else for (const p of cal.points) if (data.moves[p.id]) { back[p.id] = [p.x_m, p.y_m]; [p.x_m, p.y_m] = data.moves[p.id]; }
      kept[id] = { gone, back };
      changes.push({ id, by: 'radio_verifier', done: false, removed: gone.map(p => p.id), moved: Object.keys(back) });
      return { ok: true, change_id: id, removed: gone.length, moved: Object.keys(back).length };
    }
    if (type === 'padspan_ha/calibration_change_undo') {
      const k = kept[data.change_id], c = changes.find(x => x.id === data.change_id);
      cal.points.push(...k.gone);
      for (const p of cal.points) if (k.back[p.id]) [p.x_m, p.y_m] = k.back[p.id];
      c.done = true;
      return { ok: true, restored: k.gone.length, moved: Object.keys(k.back).length };
    }
    return { ok: true };
  };
  let polls = 0;
  // age: calibration.js _readingAgeS on a snapshot built just now (its reading's own age). o.snap: the snapshot itself.
  // calibration.js _planFrac: where a check also lands on its floor's measured plan (here: plan m, when there is one).
  const h = { phase: () => 'live', snap: () => (o.snap || {}), accept: () => true, age: (info) => (typeof info.age_s === 'number' ? info.age_s : 0),
    planFrac: (c, mapId, floorId) => (c.state.maps.list.some(m => m.floor_id === floorId && c.state.model.map_transforms[m.id]) ? { id: 'm', x: 0.5, y: 0.5 } : null),
    findAds: () => { polls++; if (o.onPoll) o.onPoll(polls, ctx, cs); return o.ads ? o.ads(polls) : { perRadio: {}, obj: null }; } };
  const draw = () => V.renderVerifier(ctx, el, cs, ctx.state.calibration, h);
  const press = async (label) => {
    const b = buttons(draw()).find(x => text(x).includes(label));
    ok(b, 'no button ' + label + ' in ' + text(draw()));
    await b.attrs.onclick();
    await settle();
  };
  return { ctx, cs, h, log, draw, press, all: () => text(draw()), polls: () => polls };
}
const fresh = (rssi) => ({ rssi, age_s: 0.5 });
"""


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_a_check_from_start_to_its_saved_point_and_undo(tmp_path):
    _run_node(tmp_path, _HEAD + _PANEL + r"""
// Verified: saved once at the receiver, its height, the room its dot is in, the check record; then removed and put back.
let P = panel({ ads: (n) => ({ perRadio: { A: fresh(-36 - (n % 3)), B: fresh(-70) }, obj: { x_m: 1.3, y_m: 1.2, floor_id: 'upper', room: 'Closet' } }) });
let all = P.all();
ok(all.includes('Start (15 s)') && all.includes('Nudge its position') && all.includes('Bigger move? Open receiver placement'), 'nudge before Start ' + all);
await P.press('Start (15 s)');
let res = P.cs._rv.result;
ok(res && res.kind === 'verified' && res.saved && P.log.saved.length === 1, 'verified ' + JSON.stringify(res && res.kind));
const pt = P.log.saved[0];
ok(pt.x_m === 1 && pt.y_m === 1 && pt.device_height_m === 2.2 && pt.room === 'Closet' && pt.floor_id === 'upper', 'where ' + JSON.stringify(pt));
ok(pt.receiver_check.source === 'A' && pt.receiver_check.placed.room === 'Closet' && pt.label === 'Radio check · Closet M5', 'record');
ok(pt.scanner_readings.find(r => r.source === 'A').rssi_samples.length >= 10, 'samples');
ok(P.log.events.includes('radio_verify:double'), 'counted ' + P.log.events);
all = P.all();
ok(all.includes('Double verified: your phone was placed in Closet') && all.includes('Remove this check'), 'shown ' + all);
// Removed through the server's one way (a backup first, the Undo kept there), never the plain single delete; the Undo
// puts the stored point back, its id too, and saves nothing again.
await P.press('Remove this check');
let [wt, wd] = P.log.ws.at(-1);
ok(wt === 'padspan_ha/calibration_remove_checks' && wd.point_ids.join() === 'cp_1' && wd.sources.join() === 'A', 'remove ' + JSON.stringify(P.log.ws));
ok(!P.log.deleted.length && P.all().includes('Check removed.') && P.log.events.includes('radio_verify:check_removed'), 'removed');
ok(!P.all().includes('Your last change here'), 'its Undo is on its card, not twice');
await P.press('Undo');
[wt, wd] = P.log.ws.at(-1);
ok(wt === 'padspan_ha/calibration_change_undo' && wd.change_id === P.ctx.state.calibration.changes[0].id, 'undo ' + JSON.stringify(wd));
ok(P.log.saved.length === 1 && P.ctx.state.calibration.points.map(p => p.id).join() === 'cp_1', 'restored, same id');
ok(P.all().includes('Remove this check'), 'removable again');
ok(P.all().includes("Saved at Closet M5's height, 2.20 m."), 'height said');
// Removed again, and the tab closed: the card opened afresh offers the Undo kept on the server.
await P.press('Remove this check');
P.cs._rv = { pick: null, phase: 'idle', run: 0, heard: {} };
all = P.all();
ok(all.includes('Your last change here removed 1 check.'), 'offered again ' + all);
await P.press('Undo');
ok(P.log.ws.at(-1)[0] === 'padspan_ha/calibration_change_undo' && P.ctx.state.calibration.points.map(p => p.id).join() === 'cp_1', 'undone again');
ok(!P.all().includes('Your last change here') && P.log.events.filter(e => e === 'radio_verify:undone').length === 2, 'gone once undone');
ok(V.lastChange([{ id: 'x', by: 'cleanup', done: false, removed: ['a'], moved: [] }]) === null
   && V.lastChange([{ id: 'x', by: 'radio_verifier', done: false, removed: [], moved: ['a'] }]).id === 'x'
   && V.lastChange([{ id: 'x', by: 'radio_verifier', done: false, removed: ['a'], moved: [] },
                    { id: 'y', by: 'radio_verifier', done: true, removed: [], moved: [] }]) === null, 'lastChange');
// A receiver whose height is the placement's default (2.4 m, never set by the owner): saved with no height of its own
// (the carry height), and said so.
for (const z of [2.4, undefined]) {
  const pos = JSON.parse(JSON.stringify(pos0));
  if (z === undefined) delete pos.A.z_m; else pos.A.z_m = z;
  P = panel({ pos, ads: (n) => ({ perRadio: { A: fresh(-36 - (n % 3)), B: fresh(-70) }, obj: null }) });
  await P.press('Start (15 s)');
  ok(P.log.saved.length === 1 && !('device_height_m' in P.log.saved[0]), 'no owner height ' + JSON.stringify(P.log.saved[0]));
  ok(P.all().includes("Saved at the usual carry height: Closet M5's own height was never set"), 'carry said ' + P.all());
}
ok(V.ownHeight(2.2) === 2.2 && V.ownHeight(2.4) === null && V.ownHeight(null) === null && V.ownHeight(0) === 0, 'ownHeight');

// No receiver heard the phone, and the phone is not in the live data: said so, nothing to disable, nothing saved.
P = panel();
await P.press('Start (15 s)');
all = P.all();
ok(P.cs._rv.result.kind === 'unheard' && all.includes('No receiver heard your phone') && all.includes('not found in the live data'), 'unheard ' + all);
ok(!all.includes('Disable this radio') && P.log.saved.length === 0 && P.log.events.includes('radio_verify:unheard'), 'no disable');

// Heard only twice in the 15 s: too few readings, check again; nothing to disable, nothing saved.
P = panel({ ads: (n) => ({ perRadio: { ...(n === 2 || n === 3 ? { A: fresh(-60 - n) } : {}), B: fresh(-70 - (n % 3)) }, obj: null }) });
await P.press('Start (15 s)');
all = P.all();
ok(P.cs._rv.result.kind === 'few' && all.includes('Closet M5 heard your phone only 2 times in 15 seconds') && all.includes('Check again'), 'few ' + all);
ok(!all.includes('Disable this radio') && P.log.saved.length === 0 && P.log.events.includes('radio_verify:few'), 'few: no disable');

// Heard before Start: not counted. A's one advertisement was heard 3 s before Start (it only ages), so A heard
// nothing since Start: deaf.
let t0 = null;
P = panel({ ads: () => { if (t0 === null) t0 = clock;
  return { perRadio: { A: { rssi: -35, age_s: (clock - t0) / 1000 + 3 }, B: fresh(-70) }, obj: { _stale: true, x_m: 1, y_m: 1, floor_id: 'upper' } }; } });
await P.press('Start (15 s)');
all = P.all();
ok(P.cs._rv.result.kind === 'deaf' && all.includes('Disable this radio'), 'before Start ' + all);
ok(P.cs._rv.result.found === true && P.cs._rv.result.placed === null, 'stale: found, not placed');

// Heard during a build that began before Start: not counted either. The answer's age counts from when its build
// finished; the build read the receivers up to its own time before that (_buildS, 8 s here), so an advertisement
// 0.5 s old in it was heard up to 8.5 s earlier. Of a poll a second for 15 s (16), all but the first count (its
// advertisement was heard 0.5 s before Start: 15), and with the build's 8 s only those from 8.5 s on (7).
const samplesOfA = async (snap) => {
  const Q = panel({ snap, ads: () => ({ perRadio: { A: fresh(-36), B: fresh(-70) }, obj: null }) });
  await Q.press('Start (15 s)');
  return Q.cs._rv.result.readings.A.samples.length;
};
const slowBuild = await samplesOfA({ _buildS: 8 }), quickBuild = await samplesOfA({ _buildS: 0 }), unsaid = await samplesOfA({});
ok(slowBuild === 7 && quickBuild === 15 && unsaid === 15, 'heard during a slow build ' + [slowBuild, quickBuild, unsaid]);

// Cancel & discard mid-check: nothing kept.
P = panel({ ads: () => ({ perRadio: { A: fresh(-36), B: fresh(-70) }, obj: null }),
            onPoll: (n, ctx, cs) => { if (n === 3) { cs._rv.run++; cs._rv.phase = 'idle'; cs._rv.result = null; } } });
await P.press('Start (15 s)');
ok(P.cs._rv.phase === 'idle' && !P.cs._rv.result && P.log.saved.length === 0 && P.polls() === 3, 'cancel');

// The tab left while the snapshot was fetched: the card is not stuck listening.
P = panel({ ads: () => ({ perRadio: { A: fresh(-36) }, obj: null }), onRefresh: (ctx) => { ctx.state.view = 'overview'; } });
await P.press('Start (15 s)');
ok(P.cs._rv.phase === 'idle' && !P.cs._rv.result && P.log.saved.length === 0, 'left');
P.ctx.state.view = 'calibration';
ok(P.all().includes('Start (15 s)'), 'startable again');

// While the check saves, the card shows no button to press again; it saves once.
P = panel({ ads: () => ({ perRadio: { A: fresh(-36), B: fresh(-70) }, obj: null }) });
let release;
const slow = P.ctx.actions.calibrationSavePoint;
P.ctx.actions.calibrationSavePoint = (p) => new Promise(r => { release = () => r(slow(p)); });
const b = buttons(P.draw()).find(x => text(x).includes('Start (15 s)'));
b.attrs.onclick();
await settle();
ok(P.cs._rv.saving && P.all().includes('Saving…') && !P.all().includes('Check again') && !P.all().includes('Start ('), 'saving');
release();
await settle();
ok(P.log.saved.length === 1 && !P.cs._rv.saving && P.all().includes('Remove this check'), 'saved once');
console.log('ok');
""")


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_a_wrong_radio_at_the_dot_and_its_fixes(tmp_path):
    _run_node(tmp_path, _HEAD + _PANEL + r"""
const loudB = () => ({ perRadio: { A: fresh(-62), B: fresh(-36) }, obj: null });
// Swapped: A is the loudest at B's dot (a point taken there). Swap both dots, then Undo move.
const atB = { id: 'q', x_m: 6.1, y_m: 1, floor_id: 'upper', collected_at: 'x',
              scanner_readings: [{ source: 'A', mean_rssi: -38, sample_count: 5 }, { source: 'B', mean_rssi: -66, sample_count: 5 }] };
let P = panel({ ads: loudB, points: [atB] });
await P.press('Start (15 s)');
let all = P.all();
ok(P.cs._rv.result.kind === 'wrong_radio' && P.cs._rv.result.case === 'swapped', 'case ' + JSON.stringify(P.cs._rv.result));
ok(all.includes('The radio here sounds like Hall M5, not Closet M5.') && all.includes('look swapped'), 'said ' + all);
ok(P.log.saved.length === 0 && P.log.events.includes('radio_verify:wrong_radio_swapped'), 'not saved, counted');
await P.press('Swap Closet M5 and Hall M5');
let [type, data] = P.log.ws[0];
ok(type === 'padspan_ha/fabric_scanners_place' && data.places.A.x_m === 6 && data.places.A.z_m === 2.0
   && data.places.B.x_m === 1 && data.places.B.z_m === 2.2, 'swap ' + JSON.stringify(data));
ok(P.ctx.state.model.scanner_positions_m.A.x_m === 6 && P.log.events.includes('radio_verify:swapped'), 'swapped');
await P.press('Undo move');
[type, data] = P.log.ws[1];
ok(data.places.A.x_m === 1 && data.places.B.x_m === 6 && data.remove.length === 0, 'undo ' + JSON.stringify(data));
ok(P.ctx.state.model.scanner_positions_m.B.x_m === 6 && P.log.events.includes('radio_verify:undone'), 'back');

// B's dot simply wrong: move B's dot here (A's place), A stays unverified.
P = panel({ ads: loudB });
await P.press('Start (15 s)');
ok(P.cs._rv.result.case === 'misplaced' && P.all().includes('check that dot first'), 'misplaced');
await P.press("Move Hall M5's dot here");
data = P.log.ws[0][1];
ok(Object.keys(data.places).join() === 'B' && data.places.B.x_m === 1 && data.places.B.z_m === 2.2, 'moved here ' + JSON.stringify(data));
ok(P.log.events.includes('radio_verify:moved_here') && P.log.events.includes('radio_verify:wrong_radio_misplaced'), 'counted');
// A's dot is still on that spot: said, with A taken off the plan (counted, Undo move puts it back) or moved.
all = P.all();
ok(all.includes('Closet M5 and Hall M5 now share this spot on the plan.') && all.includes("Move Closet M5's dot") && all.includes('Keep both here'), 'shared ' + all);
await P.press('Take Closet M5 off the plan');
data = P.log.ws[1][1];
ok(Object.keys(data.places).length === 0 && data.remove.join() === 'A' && !P.ctx.state.model.scanner_positions_m.A, 'taken off ' + JSON.stringify(data));
ok(P.log.events.includes('radio_verify:taken_off') && P.cs._rv.pick === 'B' && !P.cs._rv.shared, 'counted, B picked');
await P.press('Undo move');
data = P.log.ws[2][1];
ok(data.places.A.x_m === 1 && data.places.A.z_m === 2.2 && P.ctx.state.model.scanner_positions_m.A.x_m === 1, 'A back ' + JSON.stringify(data));
// A second press while a move is saving does nothing (_place guards busy).
P = panel({ ads: loudB });
await P.press('Start (15 s)');
let go, calls = 0;
P.ctx.actions.wsCall = () => { calls++; return new Promise(r => { go = () => r({ ok: true }); }); };
const mv = buttons(P.draw()).find(x => text(x).includes("Move Hall M5's dot here"));
mv.attrs.onclick();
mv.attrs.onclick();
await settle();
go();
await settle();
ok(calls === 1 && !P.cs._rv.busy, 'one write ' + calls);

// B on no plan at all: place it here; Undo takes it off the plan again.
P = panel({ ads: loudB, pos: { A: { x_m: 1, y_m: 1, z_m: 2.2, floor_id: 'upper' } } });
await P.press('Start (15 s)');
ok(P.cs._rv.result.case === 'unplaced' && P.all().includes("Hall M5 is not on this floor's plan."), 'unplaced');
await P.press('Place Hall M5 here');
ok(P.log.ws[0][1].places.B.x_m === 1 && P.ctx.state.model.scanner_positions_m.B, 'placed');
await P.press('Undo move');
ok(P.log.ws[1][1].remove.join() === 'B' && !P.ctx.state.model.scanner_positions_m.B, 'unplaced again');

// A nudge saved with a check at the old spot: the toast says it is still there; moved with it, that undone, removed,
// and Undo move puts back the check and the receiver.
const chk = { id: 'c1', x_m: 1, y_m: 1, floor_id: 'upper', collected_at: 'x', receiver_check: { source: 'A', db: -36, n: 15 },
              scanner_readings: [{ source: 'B', mean_rssi: -70, sample_count: 15 }] };
P = panel({ points: [chk] });
await P.press('Nudge its position');
P.cs._rv.nudge.x_m = 1.3;
await P.press('Save position');
ok(P.log.ws[0][1].places.A.x_m === 1.3 && P.log.ws[0][1].places.A.z_m === 2.2, 'nudge saved ' + JSON.stringify(P.log.ws[0]));
ok(P.log.toasts.at(-1).includes('1 check is still at the old spot'), 'toast ' + P.log.toasts);
ok(P.all().includes('1 check is at its old spot.') && P.log.events.includes('radio_verify:nudged'), 'offer');
await P.press('Move them with it');
ok(P.log.ws[1][0] === 'padspan_ha/calibration_move_points' && Math.abs(P.log.ws[1][1].moves.c1[0] - 1.3) < 1e-9
   && P.log.ws[1][1].sources.join() === 'A', 'moved ' + JSON.stringify(P.log.ws[1]));
ok(P.all().includes('Its checks moved with it.'), 'said moved');
await P.press('Undo');
ok(P.log.ws[2][0] === 'padspan_ha/calibration_change_undo' && P.log.ws[2][1].change_id === 'pc_2'
   && P.ctx.state.calibration.points[0].x_m === 1 && P.all().includes('1 check is at its old spot.'), 'checks back');
await P.press('Remove them');
ok(P.log.ws[3][0] === 'padspan_ha/calibration_remove_checks' && P.log.ws[3][1].point_ids.join() === 'c1'
   && P.log.ws[3][1].sources.join() === 'A' && !P.log.deleted.length && P.all().includes('Its checks at the old spot were removed.'), 'removed');
await P.press('Undo move');
ok(P.log.ws[4][0] === 'padspan_ha/calibration_change_undo' && P.log.saved.length === 0
   && P.ctx.state.calibration.points.map(p => p.id).join() === 'c1' && P.log.ws.at(-1)[1].places.A.x_m === 1, 'all undone');

// Review 2026-12-23 (C4): a Remove that found the check gone already (deleted on the Model tab meanwhile) changed
// nothing, and the server keeps no Undo for it: none is offered. Its Undo sent change_id null, refused, with a
// "could not change" toast.
const undoBtn = () => buttons(P.draw()).filter(b => text(b).trim() === 'Undo');
P = panel({ ads: (n) => ({ perRadio: { A: fresh(-36 - (n % 3)), B: fresh(-70) }, obj: { x_m: 1.3, y_m: 1.2, floor_id: 'upper', room: 'Closet' } }) });
await P.press('Start (15 s)');
P.ctx.state.calibration.points = [];
await P.press('Remove this check');
ok(P.all().includes('Check removed.') && !undoBtn().length, 'no Undo for nothing ' + P.all());
ok(!P.log.ws.some(([t]) => t === 'padspan_ha/calibration_change_undo') && !P.log.toasts.length, 'nothing sent ' + P.log.toasts);
P = panel({ points: [JSON.parse(JSON.stringify(chk))] });
await P.press('Nudge its position');
P.cs._rv.nudge.x_m = 1.3;
await P.press('Save position');
P.ctx.state.calibration.points = [];
await P.press('Remove them');
ok(P.all().includes('Its checks at the old spot were removed.') && !undoBtn().length && P.all().includes('Undo move'), 'moved box: no Undo for nothing');
await P.press('Undo move');
ok(!P.log.ws.some(([t]) => t === 'padspan_ha/calibration_change_undo') && !P.log.toasts.some(m => m.includes('Could not')), 'undo move sends none ' + P.log.toasts);

// A deaf receiver can be disabled, and re-enabled; both counted.
P = panel({ ads: () => ({ perRadio: { B: fresh(-66), C: fresh(-75) }, obj: null }) });
await P.press('Start (15 s)');
await P.press('Disable this radio');
ok(P.ctx.state.settings.disabled_radios.A && P.log.events.includes('radio_verify:disabled'), 'disabled');
await P.press('Re-enable this radio');
ok(!P.ctx.state.settings.disabled_radios.A && P.log.events.includes('radio_verify:reenabled'), 'reenabled');
console.log('ok');
""")


def test_the_verifier_never_shows_a_plan_picture():
    """The owner's rule (2026-12-22): a plan's picture is for setting up and lining up only. The verifier drew its dots
    over one (mapImageUrl in an <image>) and refused a floor without one; it draws the floor's traced rooms now."""
    rv = (_WWW / "views" / "radio_verifier.js").read_text(encoding="utf-8")
    code = "\n".join(l for l in rv.splitlines() if not l.strip().startswith("//"))
    for banned in ("<image", "mapImageUrl", "image.filename", "image?.filename", "image.height", "image.width"):
        assert banned not in code, banned
    assert "This floor needs a measurement first" not in rv
    # The one floor drawing (robovac_link.js, the robovac's card's too), and floors by floor id.
    assert "const { roomShapes, viewBox, houseSvg, tapMetres, fitToWindow, q } = await import(`./robovac_link.js${_q}`);" in rv
    assert "const floors = verifierFloors(ctx.state.model);" in rv and "m.image" not in code
    # It reads no plan at all: where a saved check also lands on its floor's measured plan is calibration.js's.
    assert "stack_transform" not in code and "map_transforms" not in code
    assert "const onPlan = h.planFrac ? h.planFrac(ctx, cs.mapId, floorId, r.x_m, r.y_m, room) : null;" in rv
    cal = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert "phase: tuneLivePhase, planFrac: _planFrac," in cal


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_floor_is_drawn_from_its_rooms_on_a_floor_with_no_picture(tmp_path):
    _run_node(tmp_path, _HEAD + _PANEL + r"""
const html = (P) => { const out = []; const walk = (n) => { if (typeof n === 'string') { if (n.startsWith('<svg')) out.push(n); return; }
  for (const k of (n && n.kids) || []) walk(k); }; walk(P.draw()); return out.join(''); };
// No plan at all, no placement: the floor is still drawn, from its rooms, each dot at its receiver's metres.
let P = panel({ maps: [], tfs: {} });
let svg = html(P);
ok(svg.includes('<polygon points="0,0 3,0 3,3 0,3"') && svg.includes('>Closet</text>'), 'rooms ' + svg);
ok(svg.includes('data-radio="A" cx="1" cy="1"') && svg.includes('data-radio="B" cx="6" cy="1"'), 'dots at metres ' + svg);
ok(!svg.includes('<image') && !P.all().includes('needs a measurement'), 'no picture');
// The viewBox holds every dot, the one off the rooms too.
const vb = svg.match(/viewBox="([^"]+)"/)[1].split(' ').map(Number);
ok(vb[0] < 0 && vb[0] + vb[2] > 6 && vb[1] < 0 && vb[1] + vb[3] > 3, 'box ' + vb);
// A check there is saved in metres, with no plan to put it on.
P = panel({ maps: [], tfs: {}, ads: (n) => ({ perRadio: { A: fresh(-36 - (n % 3)), B: fresh(-70) }, obj: null }) });
await P.press('Start (15 s)');
let pt = P.log.saved[0];
ok(pt && pt.x_m === 1 && pt.y_m === 1 && pt.floor_id === 'upper' && !('map_id' in pt) && !('x_frac' in pt), 'saved ' + JSON.stringify(pt));
// With a measured plan of the floor, the check also keeps its place on it, as before.
P = panel({ ads: (n) => ({ perRadio: { A: fresh(-36 - (n % 3)), B: fresh(-70) }, obj: null }) });
await P.press('Start (15 s)');
pt = P.log.saved[0];
ok(pt.map_id === 'm' && pt.x_frac === 0.5 && pt.x_m === 1, 'plan kept ' + JSON.stringify(pt));
// A nudge moves the dot along the drawing's own axes, in metres.
P = panel();
await P.press('Nudge its position');
await P.press('→');
await P.press('↓');
ok(Math.abs(P.cs._rv.nudge.x_m - 1.1) < 1e-9 && Math.abs(P.cs._rv.nudge.y_m - 1.1) < 1e-9, 'nudged ' + JSON.stringify(P.cs._rv.nudge));
ok(html(P).includes('cx="1.1" cy="1.1"'), 'drawn where nudged');
// Floors are picked by floor id: every floor with rooms or receivers, a floor with no plan too.
P = panel({ maps: [], tfs: {}, floors: [{ id: 'main', name: 'Main' }, { id: 'upper', name: 'Upper' }],
            pos: { ...pos0, C: { x_m: 2, y_m: 2, floor_id: 'main' } } });
const tabs = buttons(P.draw()).filter(b => b.attrs.class && b.attrs.class.startsWith('tab'));
ok(tabs.map(text).join() === 'Main,Upper', 'tabs ' + tabs.map(text));
await P.press('Main');
ok(P.cs._rv.floorId === 'main' && html(P).includes('data-radio="C" cx="2" cy="2"') && !html(P).includes('data-radio="A"'), 'main floor');
// No floor with rooms or receivers: said, nothing drawn.
P = panel({ maps: [], tfs: {}, pos: {}, geo: {} });
ok(P.all().includes('No floor has rooms drawn or receivers placed yet') && !html(P), 'nothing to check');
console.log('ok');
""")


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_rooms_traced_only_on_a_plan_are_drawn_and_a_check_is_filed_in_them(tmp_path):
    """The owner, 2026-12-23: the verifier drew only the map of the house's rooms, so a room traced on a plan of the
    floor and not yet put on that map was missing under its radios, and a check there asked which room it was in. It
    draws the floor's rooms as Calibration does (calibration.js _floorGeo: plan_viewer.js floorRooms), in metres through
    the plan's placement, never its picture."""
    pv = json.dumps((_WWW / "views" / "plan_viewer.js").as_uri())
    _run_node(tmp_path, _HEAD + f"const PV = await import({pv});\n" + _PANEL + r"""
const html = (P) => { const out = []; const walk = (n) => { if (typeof n === 'string') { if (n.startsWith('<svg')) out.push(n); return; }
  for (const k of (n && n.kids) || []) walk(k); }; walk(P.draw()); return out.join(''); };
// Plan m of the upper floor, 10 m by 10 m from the origin, with the Den traced on it (4..8 m across, 0..3 m down): not
// on the map of the house, where only the Closet is. Radio B (6, 1) is well inside the Den.
const tf = { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 10, rotation_rad: 0, shear_rad: 0 };
const maps = [{ id: 'm', name: 'Upper', floor_id: 'upper', room_bounds: { Den: { type: 'poly', points: [[0.4, 0], [0.8, 0], [0.8, 0.3], [0.4, 0.3]] } } }];
const P = panel({ maps, tfs: { m: tf }, pick: 'B', ads: (n) => ({ perRadio: { B: fresh(-36 - (n % 3)), A: fresh(-70) }, obj: null }) });
P.h.floorRooms = (c, floorId) => PV.floorRooms(c.state.model, c.state.maps.list, floorId);
const svg = html(P);
ok(svg.includes('>Closet</text>') && svg.includes('>Den</text>') && svg.includes('<polygon points="4,0 8,0 8,3 4,3"'), 'den drawn ' + svg);
ok(!svg.includes('<image'), 'no picture');
// A check at B is filed under the Den, as Pin & Listen files a tap there, and saved at once.
await P.press('Start (15 s)');
const pt = P.log.saved[0];
ok(pt && pt.room === 'Den' && pt.x_m === 6 && pt.y_m === 1 && pt.floor_id === 'upper', 'saved ' + JSON.stringify(pt) + ' ' + P.all());
console.log('ok');
""")
    cal = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert "phase: tuneLivePhase, planFrac: _planFrac,\n    floorRooms: _floorGeo," in cal
    assert "return PV.floorRooms(ctx.state.model, ctx.state.maps?.list, floorId);" in cal


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_shown_verdict_is_the_saved_points(tmp_path):
    """One rule for the verdict and the stored point: the live evaluation of a set of readings, and radioChecks on the
    point the store makes of them (CalibrationStore._clean_point: the median, the 3-sample gate, masked receivers left
    out, the held receiver's result on its record), agree."""
    s = _store()
    s.excluded_sources = lambda: frozenset({"M"})
    cases = {
        "verified": {"A": [-36, -37, -35, -36], "B": [-70, -71, -69]},
        "tie": {"A": [-50, -51, -50], "B": [-49, -49, -50]},
        "louder": {"A": [-62, -60, -61], "B": [-55, -56, -55]},
        "few": {"A": [-36, -36], "B": [-70, -70, -70]},
        "masked": {"A": [-60, -60, -60], "M": [-40, -40, -40]},
        "even": {"A": [-40, -42], "B": [-70, -70, -70]},
    }
    stored = {k: s._clean_point(_point(x_m=1.0, y_m=1.0, receiver_check={"source": "A", "placed": None},
                                       scanner_readings=[{"source": src, "rssi_samples": xs} for src, xs in r.items()]))
              for k, r in cases.items()}
    (tmp_path / "cases.json").write_text(json.dumps({"live": cases, "stored": stored}), encoding="utf-8")
    _run_node(tmp_path, _HEAD + r"""
const { live, stored } = JSON.parse(readFileSync(new URL('./cases.json', import.meta.url), 'utf8'));
const pos = { A: { x_m: 1, y_m: 1, floor_id: 'upper' }, B: { x_m: 5, y_m: 1, floor_id: 'upper' } };
const masked = new Set(['M']);
const kinds = [];
for (const k of Object.keys(live)) {
  const shown = V.evaluate('A', V.means(Object.fromEntries(Object.entries(live[k]).map(([s, xs]) => [s, { samples: xs }])), masked)).kind;
  const back = !!V.radioChecks([stored[k]], pos, masked).A;
  ok((shown === 'verified') === back, k + ': shown ' + shown + ', read back ' + back);
  kinds.push(shown);
}
ok(kinds.join() === 'verified,too_close,louder,few,verified,few', 'kinds ' + kinds);
console.log('ok');
""")
