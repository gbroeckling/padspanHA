# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Calibration → Radio verifier (views/radio_verifier.js): every radio of a floor on its plan; the phone held right next
to one for VERIFY_S seconds; verified when that radio hears it loudest, double verified when the phone's own beacon is
also placed within DEAD_ON_M of it; a silent or deaf radio can be disabled, and a disabled one flashes red and can be
re-enabled. The check is saved as a calibration point at the radio (with its radio_check); nothing else is stored."""

from __future__ import annotations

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
    c = s._clean_point(_point(radio_check={"source": "AA", "placed": placed, "junk": 1}))
    assert c["radio_check"] == {"source": "AA", "placed": {"x_m": 1.4, "y_m": 2.3, "floor_id": "upper", "room": "Closet", "by": "map"}}
    # Not placed while it was held there: kept as None, so the verifier can say so.
    c = s._clean_point(_point(radio_check={"source": "AA", "placed": {"x_m": float("nan"), "y_m": 1}}))
    assert c["radio_check"] == {"source": "AA", "placed": None}
    # Any other point has none, and a check without a radio is no check.
    assert "radio_check" not in s._clean_point(_point())
    assert "radio_check" not in s._clean_point(_point(radio_check={"placed": placed}))


def test_the_tab_and_its_module_load_on_first_use():
    src = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert 'TABS.push(["radios", t("Radio verifier")]);' in src
    assert 'if (cs.tab === "radios") root.appendChild(_radiosTab(ctx, el, cs, calData));' in src
    assert "import(`./radio_verifier.js${" in src and 'from "./radio_verifier.js' not in src
    # Disabling is Overview's "Disabled" (radio_disabled_set), not a setting of its own.
    rv = (_WWW / "views" / "radio_verifier.js").read_text(encoding="utf-8")
    assert "ctx.actions.radioDisabledSet(r.source, on)" in rv and "excluded_scanners" not in rv


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_verifier_reads_its_radios_checks_and_verdicts(tmp_path):
    shutil.copy(_WWW / "views" / "radio_verifier.js", tmp_path / "radio_verifier.mjs")
    (tmp_path / "run.mjs").write_text(r"""
const V = await import('./radio_verifier.mjs');
const ok = (c, m) => { if (!c) { console.error('FAIL ' + m); process.exit(1); } };
const pos = { A: { x_m: 1, y_m: 1, z_m: 2.2, floor_id: 'upper' }, B: { x_m: 6, y_m: 1, floor_id: 'upper' },
              C: { x_m: 1, y_m: 1, floor_id: 'main' } };
// The floor's radios, a disabled one too though the snapshot leaves it out.
const list = V.floorRadios(pos, [{ source: 'A', display_name: 'Closet M5', area_name: 'Spare Closet', last_heard_s: 3 }],
                           { B: { marked_at: 'x' } }, 'upper');
ok(list.length === 2 && list[0].name === 'B' && list[0].disabled && list[0].heard_s === null, 'list ' + JSON.stringify(list));
ok(list[1].name === 'Closet M5' && list[1].room === 'Spare Closet' && list[1].z_m === 2.2 && !list[1].disabled, 'radio');
ok(V.silent({ heard_s: null }) && V.silent({ heard_s: V.SILENT_S + 1 }) && !V.silent({ heard_s: 5 }), 'silent');
// The verdict: loudest, another louder, or deaf.
ok(V.verdict('A', { A: { samples: [-40, -42] }, B: { samples: [-70] } }).kind === 'verified', 'verified');
const v = V.verdict('A', { A: { samples: [-40, -42] }, B: { samples: [-70] } });
ok(v.db === -41 && v.other === 'B' && v.margin === 29, 'margin ' + JSON.stringify(v));
ok(V.verdict('A', { A: { samples: [-60] } }).other === null, 'alone');
ok(V.verdict('A', { A: { samples: [-80] }, B: { samples: [-60] } }).kind === 'louder', 'louder');
ok(V.verdict('A', { B: { samples: [-60] } }).kind === 'deaf' && V.verdict('A', {}).kind === 'deaf', 'deaf');
// Checks read from the points: loudest at the radio's own place, on its floor; the newest counts.
const rd = (a, b) => [{ source: 'A', mean_rssi: a }, { source: 'B', mean_rssi: b }];
const at = (o) => ({ x_m: 1.2, y_m: 1, floor_id: 'upper', collected_at: '2026-12-21T10:00:00', scanner_readings: rd(-40, -70), ...o });
ok(V.radioChecks([at({})], pos).A && !V.radioChecks([at({})], pos).A.double, 'plain point verifies');
ok(!V.radioChecks([at({ x_m: 3 })], pos).A, 'too far');
ok(!V.radioChecks([at({ floor_id: 'main' })], pos).A, 'other floor');
ok(!V.radioChecks([at({ scanner_readings: rd(-70, -40) })], pos).A, 'another loudest');
const dead = { source: 'A', placed: { x_m: 1.6, y_m: 1.5, floor_id: 'upper', room: 'Spare Closet' } };
ok(V.radioChecks([at({ radio_check: dead })], pos).A.double, 'double');
ok(!V.radioChecks([at({ radio_check: { ...dead, placed: { ...dead.placed, x_m: 4 } } })], pos).A.double, 'placed too far');
ok(V.radioChecks([at({ radio_check: { ...dead, placed: { ...dead.placed, floor_id: 'main' } } })], pos).A.off_m === Infinity, 'placed below');
ok(V.radioChecks([at({ radio_check: { source: 'A', placed: null } })], pos).A.off_m === null, 'not placed');
const older = at({ radio_check: dead, collected_at: '2026-12-20T10:00:00' }), newer = at({});
ok(!V.radioChecks([newer, older], pos).A.double && !V.radioChecks([older, newer], pos).A.double, 'newest counts');
ok(V.placedOff({ x_m: 0, y_m: 0, floor_id: 'f' }, { x_m: 3, y_m: 4, floor_id: 'f' }) === 5, 'off');
// The room a check is filed under: the outline holding the dot on its floor, never the HA area of another floor.
const geo = { Closet: { floor_id: 'upper', points_m: [[0, 0], [2, 0], [2, 2], [0, 2]] },
              Garage: { floor_id: 'main', points_m: [[0, 0], [9, 0], [9, 9], [0, 9]] },
              Round: { floor_id: 'upper', type: 'circle', cx_m: 10, cy_m: 10, r_m: 1 } };
ok(V.roomAt(geo, 'upper', 1, 1) === 'Closet' && V.roomAt(geo, 'main', 1, 1) === 'Garage', 'room');
ok(V.roomAt(geo, 'upper', 10.5, 10) === 'Round' && V.roomAt(geo, 'upper', 5, 5) === '', 'room circle / none');
// A nudge: NUDGE_M the way the arrow points on the plan as drawn, a turned plan too.
const toF0 = (tf, x, y) => [x / 10, y / 10], toM0 = (tf, fx, fy) => [fx * 10, fy * 10];
const near = (a, b) => Math.abs(a[0] - b[0]) < 1e-9 && Math.abs(a[1] - b[1]) < 1e-9;
ok(near(V.nudged({}, 1, 1, 'right', toF0, toM0), [1.1, 1]) && near(V.nudged({}, 1, 1, 'up', toF0, toM0), [1, 0.9]), 'nudge');
// a plan turned a quarter: the picture's right is the house's +y
const toF90 = (tf, x, y) => [y / 10, -x / 10], toM90 = (tf, fx, fy) => [-fy * 10, fx * 10];
ok(near(V.nudged({}, 1, 1, 'right', toF90, toM90), [1, 1.1]) && near(V.nudged({}, 1, 1, 'down', toF90, toM90), [0.9, 1]), 'nudge turned');
ok(V.nudged({}, 1, 1, 'up', () => null, toM0) === null, 'no placement');
// Every state of the card draws (a tiny el(): the text of the tree).
const el = (tag, attrs, kids) => ({ tag, attrs: attrs || {}, style: {}, kids: [].concat(kids ?? []), appendChild(k) { this.kids.push(k); },
  addEventListener() {}, querySelector() { return null; }, set innerHTML(v) { this.kids.push(v); } });
const text = (n) => typeof n === 'string' ? n : (n && n.kids ? n.kids.map(text).join(' ') : '');
const ctx = { state: { view: 'calibration', settings: { disabled_radios: { B: {} } },
    model: { map_transforms: { m: {} }, scanner_positions_m: pos, room_geometry_m: geo, floors: [{ id: 'upper', name: 'Upper' }] },
    maps: { list: [{ id: 'm', name: 'Upper', floor_id: 'upper', image: { filename: 'p.png', width: 800, height: 600 } }] },
    live: { snapshot: { ble: { radios: [{ source: 'A', display_name: 'Closet M5', last_heard_s: 2 }] } } } },
  actions: { renderRooms() {} }, helpers: { esc: (s) => s, mapImageUrl: () => 'u', errorText: String }, toast() {} };
ok(text(V.renderVerifier(ctx, el, {}, { points: [] }, {})).includes('Setup required'), 'needs the phone');
const cs = { deviceId: 'irk:x', tab: 'radios' };
let all = text(V.renderVerifier(ctx, el, cs, { points: [] }, {}));
ok(all.includes('0 of 2 radios on this floor verified') && all.includes('Disabled') && all.includes('Unverified'), 'list ' + all);
cs._rv.pick = 'A';
all = text(V.renderVerifier(ctx, el, cs, { points: [] }, {}));
ok(all.includes('15 seconds') && all.includes('where the radio really is') && !all.includes('Nudge'), 'idle ' + all);
cs._rv.result = { kind: 'verified', source: 'A', db: -41, other: 'B', other_db: -70, margin: 29, saved: true,
                  placed: { x_m: 1.5, y_m: 1, floor_id: 'upper', room: 'Closet' }, off_m: 0.5 };
all = text(V.renderVerifier(ctx, el, cs, { points: [] }, {}));
ok(all.includes('Double verified: your phone was placed in Closet, 0.5 m') && all.includes('Nudge its position'), 'verified ' + all);
cs._rv.nudge = { source: 'A', x_m: 1.3, y_m: 1 };
all = text(V.renderVerifier(ctx, el, cs, { points: [] }, {}));
ok(all.includes('Moved 0.3 m') && all.includes('Save position') && all.includes('Open receiver placement'), 'nudge ' + all);
cs._rv = { pick: 'B', phase: 'idle', run: 0 };
all = text(V.renderVerifier(ctx, el, cs, { points: [] }, {}));
ok(all.includes('B is disabled') && all.includes('Re-enable this radio') && !all.includes('Start ('), 'disabled ' + all);
console.log('ok');
""", encoding="utf-8")
    r = subprocess.run([_NODE, str(tmp_path / "run.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr + r.stdout
