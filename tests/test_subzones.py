# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Sub-zones (subzones.py, ws_subzones.py): named areas inside a room.

What must hold: off by default, and while off, or on with none added, no
entity is created, no file is read or written and the coordinator's objects
(the positions) are exactly what they were; membership enters only enter_m
inside the edge and leaves only leave_m outside it, each after dwell_s, so a
position jittering on the edge never flaps; away, another floor or no
position counts as out; the admin commands refuse while off; removing one
takes its two entities out of HA's registry; a sub-zone can be made from a
Live Aboard piece's footprint; backups carry the file only once it exists;
positioning never reads any of it.
"""

from __future__ import annotations

import asyncio
import copy
import math
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import subzones as SZ
from custom_components.padspan_ha import ws_subzones as WS
from custom_components.padspan_ha.const import (
    DATA_FABRIC, DATA_SETTINGS, DATA_SUBZONES, DOMAIN, SUBZONES_STORE_KEY,
)

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


def _run(coro):
    return asyncio.run(coro)


class _DiskStore:
    files: dict = {}
    loads = 0

    def __init__(self, hass, version, key):
        self.key = key

    async def async_load(self):
        _DiskStore.loads += 1
        return copy.deepcopy(_DiskStore.files.get(self.key))

    async def async_save(self, data):
        _DiskStore.files[self.key] = copy.deepcopy(data)


class _Conn:
    def __init__(self):
        self.result, self.error = None, None

    def send_result(self, _id, r):
        self.result = r

    def send_error(self, _id, code, text):
        self.error = (code, text)


class _Coord:
    def __init__(self, data):
        self.data = data
        self.last_update_success = True
        self.listeners = []

    def async_add_listener(self, fn):
        self.listeners.append(fn)
        return lambda: None


def _hass(monkeypatch, on=False, data=None):
    from homeassistant.helpers import storage
    _DiskStore.files, _DiskStore.loads = {}, 0
    monkeypatch.setattr(storage, "Store", _DiskStore, raising=False)
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"subzones_enabled": on})}})
    hass.async_create_task = lambda c: asyncio.ensure_future(c)
    coord = _Coord(data if data is not None else {})
    coord.hass = hass
    hass.data[DOMAIN]["presence_coordinator"] = coord
    return hass, coord


def _tag(x, y, floor="main", label="Alex", **kw):
    return {"kind": "private_ble", "user_label": label, "x_m": x, "y_m": y, "floor_id": floor, "age_s": 1.0, **kw}


BED = {"id": "sz_1", "name": "Bed", "floor_id": "main", "type": "poly",
       "points_m": [[0, 0], [2, 0], [2, 2], [0, 2]], "enter_m": 0.1, "leave_m": 0.3, "dwell_s": 5.0}


class _Entry:
    def __init__(self):
        self.unloads = []
        self.entry_id = "e1"

    def async_on_unload(self, fn):
        self.unloads.append(fn)


# ── Off by default; nothing created; positions untouched ─────────────────────

def test_off_by_default_everywhere():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    from custom_components.padspan_ha import websocket as ws
    assert DEFAULT_SETTINGS["subzones_enabled"] is False
    keys = {str(getattr(k, "schema", k)) for k in ws.ws_settings_set.ws_schema}
    assert "subzones_enabled" in keys
    assert '"subzones_enabled"' in (ROOT / "ws_settings.py").read_text(encoding="utf-8").split("for key in (", 1)[1]


@pytest.mark.parametrize("on", [False, True])
def test_no_entities_and_positions_unchanged_without_subzones(monkeypatch, on):
    """Off (the default), or on with none added: nothing is added, and the
    objects the coordinator hands everyone else are exactly as they were."""
    objs = {"irk:a": _tag(1, 1), "irk:b": _tag(5, 5, label="Jordan")}
    before = copy.deepcopy(objs)
    hass, coord = _hass(monkeypatch, on=on, data=objs)
    added = []
    _run(SZ.async_setup_entities(hass, _Entry(), added.extend, lambda c, z: z))
    for fn in coord.listeners:
        fn()
    assert added == []
    assert SZ.get_monitor(hass).current(hass, coord) == {}
    assert objs == before and coord.data is objs
    assert _DiskStore.files == {}                     # no file written
    if not on:
        assert _DiskStore.loads == 0 and DATA_SUBZONES not in hass.data[DOMAIN]   # not even read


def test_positioning_never_reads_subzones():
    """The live snapshot reaches them only for a radar's distance, the screen's copy, after the coordinator's
    positions are laid over it (radar_overlay)."""
    overlay = '        from .subzones import radar_overlay as _radar_overlay  # noqa: PLC0415\n'
    for f in ("presence_coordinator.py", "snapshot_builder.py", "calibration_store.py", "ws_calibration.py",
              "presence_rules.py", "fabric_store.py", "model_store.py"):
        src = (ROOT / f).read_text(encoding="utf-8")
        if f == "snapshot_builder.py":
            assert src.count(overlay) == 1 and src.index(overlay) > src.index("_MERGE_KEYS = (")
            src = src.replace(overlay, "")
        assert "subzone" not in src.lower(), f


def test_evaluate_does_not_touch_objects():
    objs = {"irk:a": _tag(1, 1)}
    before = copy.deepcopy(objs)
    SZ.SubzoneTracker().evaluate({"sz_1": BED}, objs, 0.0, 300.0)
    assert objs == before


# ── Geometry ──────────────────────────────────────────────────────────────────

def test_depth_poly_and_circle():
    assert SZ.depth_m(BED, 1, 1) == pytest.approx(1.0)
    assert SZ.depth_m(BED, 1, 0.2) == pytest.approx(0.2)
    assert SZ.depth_m(BED, 3, 1) == pytest.approx(-1.0)
    circ = {"type": "circle", "cx_m": 0, "cy_m": 0, "r_m": 1}
    assert SZ.depth_m(circ, 0.5, 0) == pytest.approx(0.5)
    assert SZ.depth_m(circ, 2, 0) == pytest.approx(-1.0)


def test_piece_footprint_turned():
    piece = {"x_m": 5, "y_m": 5, "rotation": 90, "recipe": {"width_m": 2, "depth_m": 1}}
    pts = SZ.piece_footprint(piece)
    xs, ys = sorted(p[0] for p in pts), sorted(p[1] for p in pts)
    assert xs[0] == pytest.approx(4.5) and xs[-1] == pytest.approx(5.5)   # turned: depth across x
    assert ys[0] == pytest.approx(4.0) and ys[-1] == pytest.approx(6.0)


def test_piece_footprint_of_a_sectional_sofa_is_its_l_or_u():
    """A sectional sofa (2026-11-30) makes a sub-zone of the L or U it is, as
    live_aboard_pieces.js outlineOf draws it; a straight one, or one with no
    room to be an L, its four corners."""
    def sofa(sectional, w=3.0, d=2.0, rotation=0):
        return {"x_m": 5, "y_m": 5, "rotation": rotation, "recipe": {
            "kind": "sofa", "params": {"sectional": sectional, "run_d_m": 0.9, "return_w_m": 0.9}, "width_m": w, "depth_m": d}}
    assert SZ.piece_footprint(sofa("l_left")) == [[3.5, 4.0], [6.5, 4.0], [6.5, 4.9], [4.4, 4.9], [4.4, 6.0], [3.5, 6.0]]
    assert SZ.piece_footprint(sofa("l_right")) == [[3.5, 4.0], [6.5, 4.0], [6.5, 6.0], [5.6, 6.0], [5.6, 4.9], [3.5, 4.9]]
    assert len(SZ.piece_footprint(sofa("u"))) == 8
    assert len(SZ.piece_footprint(sofa("straight"))) == 4 and len(SZ.piece_footprint(sofa("l_left", d=1.0))) == 4
    assert len(SZ.piece_footprint({"x_m": 0, "y_m": 0, "recipe": {"kind": "sofa", "width_m": 2, "depth_m": 0.9}})) == 4
    # Kept as a sub-zone: a polygon like any other.
    z = SZ.normalise_zone("sz_l", {"name": "Sofa", "floor_id": "main", "type": "poly", "points_m": SZ.piece_footprint(sofa("u"))})
    assert len(z["points_m"]) == 8
    assert SZ.depth_m(z, 5, 5.6) < 0 and SZ.depth_m(z, 5, 4.4) > 0      # the middle in front of the run is out, the run in


def test_normalise_rejects_and_drops():
    with pytest.raises(SZ.ZoneError):
        SZ.normalise_zone("sz_x", {"name": "", "floor_id": "main", "type": "poly", "points_m": BED["points_m"]})
    with pytest.raises(SZ.ZoneError):
        SZ.normalise_zone("sz_x", {"name": "Bed", "floor_id": "main", "type": "poly", "points_m": [[0, 0], [1, 1]]})
    with pytest.raises(SZ.ZoneError):
        SZ.normalise_zone("sz_x", {**BED, "dwell_s": -1})
    data = SZ._normalise_data({"zones": {"sz_1": BED, "sz_bad": {"name": "x"}}})
    assert list(data["zones"]) == ["sz_1"]


# ── Hysteresis and dwell ─────────────────────────────────────────────────────

def test_enter_needs_margin_and_dwell():
    t = SZ.SubzoneTracker()
    z = {"sz_1": BED}
    assert t.evaluate(z, {"k": _tag(1, 0.05)}, 0, 300) == {"sz_1": []}     # inside but not enter_m in
    for now in (10, 12, 14.9):
        assert t.evaluate(z, {"k": _tag(1, 1)}, now, 300) == {"sz_1": []}  # not dwelt yet
    assert t.evaluate(z, {"k": _tag(1, 1)}, 15, 300) == {"sz_1": ["Alex"]}


def test_edge_jitter_never_flaps():
    t = SZ.SubzoneTracker()
    z = {"sz_1": BED}
    t.evaluate(z, {"k": _tag(1, 1)}, 0, 300)
    t.evaluate(z, {"k": _tag(1, 1)}, 5, 300)
    seen = []
    for i in range(40):     # wobbling 0.25 m either side of the edge, every second
        x = 2.25 if i % 2 else 1.75
        seen.append(t.evaluate(z, {"k": _tag(x, 1)}, 6 + i, 300)["sz_1"])
    assert all(s == ["Alex"] for s in seen)


def test_leave_needs_margin_and_dwell():
    t = SZ.SubzoneTracker()
    z = {"sz_1": BED}
    t.evaluate(z, {"k": _tag(1, 1)}, 0, 300)
    t.evaluate(z, {"k": _tag(1, 1)}, 5, 300)
    assert t.evaluate(z, {"k": _tag(2.5, 1)}, 6, 300) == {"sz_1": ["Alex"]}
    assert t.evaluate(z, {"k": _tag(2.5, 1)}, 10.9, 300) == {"sz_1": ["Alex"]}
    assert t.evaluate(z, {"k": _tag(2.5, 1)}, 11, 300) == {"sz_1": []}


@pytest.mark.parametrize("obj", [
    _tag(1, 1, floor="upstairs"), _tag(1, 1, age_s=900.0), _tag(None, None), _tag(1, 1, outside=True), None,
])
def test_away_other_floor_or_no_position_leaves(obj):
    t = SZ.SubzoneTracker()
    z = {"sz_1": BED}
    t.evaluate(z, {"k": _tag(1, 1)}, 0, 300)
    t.evaluate(z, {"k": _tag(1, 1)}, 5, 300)
    objs = {"k": obj} if obj is not None else {}
    assert t.evaluate(z, objs, 6, 300) == {"sz_1": ["Alex"]}
    assert t.evaluate(z, objs, 11, 300) == {"sz_1": []}


def test_unlabelled_ignored():
    t = SZ.SubzoneTracker()
    z = {"sz_1": {**BED, "dwell_s": 0.0}}
    assert t.evaluate(z, {"k": _tag(1, 1, label="")}, 0, 300) == {"sz_1": []}
    assert t.evaluate(z, {"k": {**_tag(1, 1), "kind": "entity"}}, 0, 300) == {"sz_1": []}


# ── WebSocket ─────────────────────────────────────────────────────────────────

def test_writes_refused_while_off(monkeypatch):
    hass, _ = _hass(monkeypatch, on=False)
    for fn, msg in ((WS.ws_subzone_add, {"zone": BED}), (WS.ws_subzone_remove, {"zone_id": "sz_1"}),
                    (WS.ws_subzone_from_piece, {"piece_id": "fur_00000000"})):
        c = _Conn()
        _run(fn(hass, c, {"id": 1, **msg}))
        assert c.error and c.error[0] == WS.OFF_CODE
    c = _Conn()
    _run(WS.ws_subzones_list(hass, c, {"id": 1}))
    assert c.result == {"enabled": False, "zones": []}
    assert _DiskStore.files == {}


def test_add_list_update_remove(monkeypatch):
    from homeassistant.helpers import entity_registry as er
    hass, coord = _hass(monkeypatch, on=True, data={"k": _tag(1, 1)})
    hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: {
        "Bedroom": {"type": "poly", "floor_id": "main", "points_m": [[-1, -1], [4, -1], [4, 4], [-1, 4]]}})
    removed = []
    reg = SimpleNamespace(async_get_entity_id=lambda p, d, uid: f"{p}.{uid}", async_remove=removed.append)
    monkeypatch.setattr(er, "async_get", lambda h: reg, raising=False)
    c = _Conn()
    _run(WS.ws_subzone_add(hass, c, {"id": 1, "zone": {k: v for k, v in BED.items() if k != "id"}}))
    assert c.error is None
    zid = c.result["zone"]["id"]
    assert re.fullmatch(r"sz_[0-9a-f]{8}", zid) and c.result["zone"]["room"] == "Bedroom"
    assert list(_DiskStore.files[SUBZONES_STORE_KEY]["zones"]) == [zid]
    c = _Conn()
    _run(WS.ws_subzone_update(hass, c, {"id": 2, "zone_id": zid, "zone": {"name": "Couch", "dwell_s": 2}}))
    assert c.result["zone"]["name"] == "Couch" and c.result["zone"]["points_m"] == BED["points_m"]
    c = _Conn()
    _run(WS.ws_subzone_update(hass, c, {"id": 3, "zone_id": zid, "zone": {"type": "circle", "cx_m": 1, "cy_m": 1, "r_m": 1}}))
    assert c.result["zone"]["type"] == "circle" and "points_m" not in c.result["zone"]
    c = _Conn()
    _run(WS.ws_subzone_remove(hass, c, {"id": 4, "zone_id": zid}))
    assert c.result["zones"] == [] and _DiskStore.files[SUBZONES_STORE_KEY] == {"zones": {}}
    assert sorted(removed) == sorted(f"{p}.{WS.unique_id(zid, s)}" for p, s in WS.ENTITY_SUFFIXES)


def test_from_piece(monkeypatch):
    from custom_components.padspan_ha import house3d_store as H
    hass, _ = _hass(monkeypatch, on=True)
    piece = {"label": "Our bed", "floor_id": "main", "x_m": 1, "y_m": 1, "rotation": 0,
             "recipe": {"kind": "bed", "width_m": 1.6, "depth_m": 2.0}}

    async def _exists(h):
        return True

    async def _store(h):
        return SimpleNamespace(data={"pieces": {"fur_0000abcd": piece}})
    monkeypatch.setattr(H, "async_file_exists", _exists)
    monkeypatch.setattr(H, "async_get_store", _store)
    c = _Conn()
    _run(WS.ws_subzone_from_piece(hass, c, {"id": 1, "piece_id": "fur_0000abcd"}))
    z = c.result["zone"]
    assert z["name"] == "Our bed" and z["piece_id"] == "fur_0000abcd" and len(z["points_m"]) == 4
    assert SZ.depth_m(z, 1, 1) == pytest.approx(0.8)
    c = _Conn()
    _run(WS.ws_subzone_from_piece(hass, c, {"id": 2, "piece_id": "fur_ffffffff"}))
    assert c.error[0] == "not_found"


# ── Entities ──────────────────────────────────────────────────────────────────

def _binary_sensor_module():
    mod = types.ModuleType("homeassistant.components.binary_sensor")
    mod.BinarySensorEntity = type("BinarySensorEntity", (), {})
    mod.BinarySensorDeviceClass = SimpleNamespace(OCCUPANCY="occupancy")
    sys.modules.setdefault("homeassistant.components.binary_sensor", mod)
    from custom_components.padspan_ha import binary_sensor
    return binary_sensor


def test_entities_follow_subzones(monkeypatch):
    BS = _binary_sensor_module()
    monkeypatch.setattr(sys.modules["homeassistant.components.sensor"], "SensorStateClass",
                        SimpleNamespace(MEASUREMENT="measurement"), raising=False)
    from custom_components.padspan_ha import sensor as S
    hass, coord = _hass(monkeypatch, on=True, data={"k": _tag(1, 1)})
    _DiskStore.files[SUBZONES_STORE_KEY] = {"zones": {"sz_1": {**BED, "dwell_s": 0.0}}}
    occ, who = [], []
    _run(BS.async_setup_entry(hass, _Entry(), occ.extend))
    # The platform also adds binary_sensor.padspan_vacation_mode, once.
    vac = [e for e in occ if isinstance(e, BS.PadSpanVacationMode)]
    assert len(vac) == 1 and vac[0]._attr_unique_id == "e1_vacation_mode" and vac[0].is_on is False
    occ[:] = [e for e in occ if not isinstance(e, BS.PadSpanVacationMode)]
    _run(SZ.async_setup_entities(hass, _Entry(), who.extend, S.PadSpanSubzoneWhoSensor))
    assert len(occ) == 1 and len(who) == 1
    assert occ[0].unique_id == WS.unique_id("sz_1", "occupied") and who[0].unique_id == WS.unique_id("sz_1", "who")
    assert occ[0].is_on is True and who[0].native_value == "Alex" and occ[0].available
    assert occ[0].device_info["name"] == "PadSpan Bed"
    for fn in coord.listeners:
        fn()
    assert len(occ) == 1                                   # never twice
    hass.data[DOMAIN][DATA_SETTINGS].data["subzones_enabled"] = False
    assert occ[0].available is False


# ── Backups, structure ────────────────────────────────────────────────────────

def test_backups_only_once_written():
    from custom_components.padspan_ha import ws_common
    assert SUBZONES_STORE_KEY in ws_common._BACKUP_ONLY_ONCE_WRITTEN
    assert ws_common._DATA_KEY_MAP[SUBZONES_STORE_KEY] == DATA_SUBZONES
    assert SUBZONES_STORE_KEY in ws_common._ALL_STORE_KEYS


def test_commands_registered_and_admin():
    src = (ROOT / "websocket.py").read_text(encoding="utf-8")
    assert "from .ws_subzones import WS_COMMANDS" in src
    ws_src = (ROOT / "ws_subzones.py").read_text(encoding="utf-8")
    for name in ("ws_subzone_add", "ws_subzone_update", "ws_subzone_remove", "ws_subzone_from_piece"):
        head = ws_src.split(f"async def {name}(", 1)[0].rsplit("@websocket_api.websocket_command", 1)[1]
        assert "@websocket_api.require_admin" in head, name


def test_mapping_tool_hidden_unless_on():
    js = (ROOT / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    assert "const _szOn = () => ctx.state.settings?.subzones_enabled === true;" in js
    assert '...(_szOn() ? [el("button"' in js
    assert 'ctx.state.maps._mode==="subzones" && _szOn()' in js


# ── A sub-zone's presence sensor: Bluetooth says who, the sensor says when ──

SOFA = {**BED, "id": "sz_2", "name": "Sofa", "room": "Living", "sensor": "binary_sensor.fp2_sofa"}


def test_sensor_optional_and_must_be_a_binary_sensor():
    assert SZ.normalise_zone("sz_1", BED)["sensor"] is None
    assert SZ.normalise_zone("sz_2", SOFA)["sensor"] == "binary_sensor.fp2_sofa"
    for bad in ("light.sofa", "binary_sensor.Sofa", "binary_sensor.x; drop"):
        with pytest.raises(SZ.ZoneError):
            SZ.normalise_zone("sz_2", {**SOFA, "sensor": bad})


def test_sensor_on_adds_tags_in_its_room_only():
    objs = {"a": _tag(5, 5, room="Living"),                      # in the room, position not on the sofa yet
            "b": _tag(5, 5, label="Sam", room="Kitchen"),        # another room
            "c": _tag(5, 5, label="Jo", room="Living", floor="up"),   # another floor
            "d": _tag(5, 5, label="Old", room="Living", age_s=9999.0),  # away
            "e": {"kind": "ble", "room": "Living", "x_m": 5, "y_m": 5, "floor_id": "main"}}  # no label
    zones = {"sz_2": SZ.normalise_zone("sz_2", SOFA)}
    assert SZ.sensor_assist(zones, {"sz_2": []}, objs, {"sz_2": True}, 300.0) == {"sz_2": ["Alex"]}
    assert SZ.sensor_assist(zones, {"sz_2": []}, objs, {"sz_2": False}, 300.0) == {"sz_2": []}


def test_sensor_only_adds_never_removes_and_never_touches_positions():
    objs = {"a": _tag(1, 1, room="Living")}
    before = copy.deepcopy(objs)
    zones = {"sz_2": SZ.normalise_zone("sz_2", SOFA), "sz_1": SZ.normalise_zone("sz_1", BED)}
    out = SZ.sensor_assist(zones, {"sz_2": ["Alex"], "sz_1": ["Alex"]}, objs, {"sz_2": False, "sz_1": True}, 300.0)
    assert out == {"sz_2": ["Alex"], "sz_1": ["Alex"]}        # off keeps the positions' answer; no sensor: untouched
    assert objs == before


def test_monitor_reads_the_sensor_state(monkeypatch):
    hass, coord = _hass(monkeypatch, on=True, data={"a": _tag(5, 5, room="Living")})
    store = SZ.SubzoneStore(hass)
    store._data = {"zones": {"sz_2": SZ.normalise_zone("sz_2", SOFA)}}
    hass.data[DOMAIN][DATA_SUBZONES] = store
    state = {"binary_sensor.fp2_sofa": SimpleNamespace(state="off")}
    hass.states = SimpleNamespace(get=state.get)
    mon = SZ.SubzoneMonitor()
    assert mon.current(hass, coord) == {"sz_2": []}
    state["binary_sensor.fp2_sofa"] = SimpleNamespace(state="on")
    coord.data = dict(coord.data)          # a new update
    assert mon.current(hass, coord) == {"sz_2": ["Alex"]}


def test_own_sensors_refused(monkeypatch):
    """A sub-zone fed by PadSpan's own occupied sensor would hold itself on."""
    from homeassistant.helpers import entity_registry as er
    reg = SimpleNamespace(async_get=lambda eid: SimpleNamespace(platform=DOMAIN) if "padspan" in eid else None)
    monkeypatch.setattr(er, "async_get", lambda hass: reg, raising=False)
    assert WS._own_sensor(None, "binary_sensor.padspan_sofa_occupied") is True
    assert WS._own_sensor(None, "binary_sensor.fp2_sofa") is False
    js = (ROOT / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    assert 'ctx.hass.entities[eid].platform === "padspan_ha"' in js


# ── A radar's distance: Bluetooth says who, the radar says how far ───────────

import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)     # conftest's utcnow
DEN = {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [6, 0], [6, 4], [0, 4]]}
HALL = {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [10, 0], [10, 10], [0, 10]]}
RADAR = {"id": "rd_1", "floor_id": "main", "room": "Den", "x_m": 0.0, "y_m": 2.0, "facing_deg": None,
         "presence": "binary_sensor.ld2410_presence", "distance": "sensor.ld2410_detection_distance"}


def _st(state, unit=None, updated_s=1.0, changed_s=None, reported_s=None):
    """A Home Assistant state: updated / changed / reported that many seconds before NOW."""
    ago = lambda s: NOW - timedelta(seconds=s)  # noqa: E731
    st = SimpleNamespace(state=state, attributes={"unit_of_measurement": unit} if unit else {},
                         last_updated=ago(updated_s), last_changed=ago(changed_s if changed_s is not None else updated_s))
    if reported_s is not None:
        st.last_reported = ago(reported_s)
    return st


def _near(spot, x, y):
    return spot is not None and spot[0] == pytest.approx(x, abs=1e-3) and spot[1] == pytest.approx(y, abs=1e-3)


def _metres(reading):
    return None if reading is None else reading[0]


def test_ring_nearest_point_all_round():
    assert _near(SZ.ring_spot(DEN, 0, 2, 3, None, 4, 2), 3, 2)          # straight out
    assert _near(SZ.ring_spot(HALL, 5, 5, 2, None, 5, 9), 5, 7)         # the ring's point toward the estimate


def test_ring_clipped_to_the_room():
    # Toward (1, 3.9) the ring leaves the Den through its far wall: the nearest part still in it is where it crosses y = 4.
    assert _near(SZ.ring_spot(DEN, 0, 2, 3, None, 1, 3.9), 5 ** 0.5, 4)
    assert SZ.ring_spot(DEN, 0, 2, 10, None, 3, 2) is None              # none of the ring is in the room
    # A round room: radar at (2, 0) in a circle of 3 m; the estimate is outside, straight ahead.
    spot = SZ.ring_spot({"type": "circle", "cx_m": 0, "cy_m": 0, "r_m": 3}, 2, 0, 2, None, 5, 0)
    assert spot is not None and (spot[0] ** 2 + spot[1] ** 2) ** 0.5 == pytest.approx(3, abs=1e-3)
    assert abs(spot[1]) == pytest.approx(1.984, abs=1e-3)


def test_ring_kept_off_the_walls():
    """radar_spot keeps the dot RADAR_INSET_M inside where the ring allows, and on the wall only where it can't."""
    inset = SZ.RADAR_INSET_M
    # Toward the far wall: where the ring crosses y = 4 - inset.
    spot = SZ.radar_spot(DEN, 0, 2, 3, None, 1, 3.9)
    assert _near(spot, (9 - (2 - inset) ** 2) ** 0.5, 4 - inset) and SZ.depth_m(DEN, *spot) == pytest.approx(inset, abs=1e-3)
    # Straight out, well inside: untouched.
    assert _near(SZ.radar_spot(DEN, 0, 2, 3, None, 4, 2), 3, 2)
    # Round a reflex corner (an L-shaped room): every spot is at least inset from every wall.
    ell = {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]]}
    for px, py in ((5, 5), (3, 3), (6, 6), (1, 7)):
        spot = SZ.radar_spot(ell, 0.5, 0.5, 2.5, None, px, py)
        assert spot is not None and SZ.depth_m(ell, *spot) >= inset - 1e-3, (px, py, spot)
        assert ((spot[0] - 0.5) ** 2 + (spot[1] - 0.5) ** 2) ** 0.5 == pytest.approx(2.5, abs=1e-3)
    # A ring that only grazes the room near its wall: on the wall rather than nothing.
    assert SZ.radar_spot(DEN, 0, 2, 5.95, None, 6, 2) is not None


def test_ring_clipped_to_the_facing_arc():
    # Facing east (0°), it sees 60° either side: an estimate due north lands on the arc's end.
    assert _near(SZ.ring_spot(HALL, 5, 5, 2, 0.0, 5, 9), 6, 5 + 3 ** 0.5)
    assert _near(SZ.ring_spot(HALL, 5, 5, 2, 0.0, 9, 5.5), 5 + 2 * 0.9923, 5 + 2 * 0.1240)   # inside the arc: as is
    assert SZ.ring_spot(HALL, 5, 5, 2, 180.0, 9, 5) is not None                               # behind: the nearest end
    # On the radar's own spot there is no direction: the way it faces.
    assert _near(SZ.ring_spot(HALL, 5, 5, 2, 90.0, 5, 5), 5, 7)


def test_angles_and_cuts():
    assert SZ._angle_gap(0.1, 2 * 3.14159265 - 0.1) == pytest.approx(0.2, abs=1e-6)
    assert len(SZ._ring_cuts(DEN, 0, 2, 3)) == 2                       # the far wall, twice; the near one not at all


@pytest.mark.parametrize("unit,value,metres", [
    ("cm", "250", 2.5), ("m", "2.5", 2.5), ("mm", "2500", 2.5), ("CM", "250", 2.5), ("ft", "10", 3.048), ("in", "100", 2.54),
    (None, "250", None), ("%", "50", None), ("cm", "0", None), ("cm", "unavailable", None), ("m", "40", None),
])
def test_reading_in_the_sensor_s_own_unit(unit, value, metres):
    got = _metres(SZ.radar_reading_m(_st(value, unit), _st("on", changed_s=600), NOW))
    assert got == (pytest.approx(metres) if metres is not None else None)


def test_reading_needs_presence_and_freshness():
    on = _st("on", changed_s=300)                           # someone seen since 5 minutes ago
    assert SZ.radar_reading_m(_st("250", "cm", 10), on, NOW) == (pytest.approx(2.5), NOW - timedelta(seconds=10))
    assert SZ.radar_reading_m(_st("250", "cm", 10), _st("off"), NOW) is None
    assert SZ.radar_reading_m(_st("250", "cm", 10), None, NOW) is None
    # Read before this presence began and not since: the last visit's.
    assert SZ.radar_reading_m(_st("250", "cm", 900), on, NOW) is None
    # Sitting still: the radar sent it once, after they came in, and nothing since.
    assert _metres(SZ.radar_reading_m(_st("250", "cm", 200), on, NOW)) == pytest.approx(2.5)
    # Reported again recently (same value): fresh, but measured when it last changed.
    assert SZ.radar_reading_m(_st("250", "cm", 900, reported_s=5), on, NOW) == (pytest.approx(2.5), NOW - timedelta(seconds=900))


def test_radar_normalised():
    r = SZ.normalise_radar("rd_1", {**RADAR, "facing_deg": -90})
    assert r["facing_deg"] == 270.0 and r["room"] == "Den"
    assert SZ.normalise_radar("rd_1", {**RADAR, "facing_deg": ""})["facing_deg"] is None
    assert SZ.normalise_radar("rd_1", {"floor_id": "main", "x_m": 1, "y_m": 1})["distance"] is None
    for bad in ({**RADAR, "distance": "binary_sensor.x"}, {**RADAR, "presence": "sensor.x"}, {**RADAR, "x_m": None},
                {**RADAR, "floor_id": ""}, {**RADAR, "facing_deg": "north"}):
        with pytest.raises(SZ.ZoneError):
            SZ.normalise_radar("rd_1", bad)


def test_a_radar_on_a_wall_watches_the_room_it_faces():
    """Its spot on the wall between two rooms is in both; the way it faces says which one it watches."""
    rooms = {"Hall": {"type": "poly", "floor_id": "main", "points_m": [[-4, 0], [0, 0], [0, 4], [-4, 4]]}, "Den": DEN}
    on_wall = {**RADAR, "x_m": 0.0, "y_m": 2.0}
    assert SZ.radar_room(rooms, {**on_wall, "facing_deg": 0.0}) == "Den"
    assert SZ.radar_room(rooms, {**on_wall, "facing_deg": 180.0}) == "Hall"
    assert SZ.radar_room(rooms, {**on_wall, "facing_deg": None}) == "Hall"      # no facing: the first room its spot is in
    assert SZ.radar_room(rooms, {**on_wall, "x_m": 3.0, "facing_deg": None}) == "Den"


def test_a_radar_s_room_is_named_as_live_positions_name_rooms():
    """positioning_innermost_room: a radar in a room drawn inside another (a den in a great room) watches the inner one,
    the room the people it sees are named in; off, the first stored, as it always was. ws_subzones passes the switch."""
    rooms = {"Great room": HALL, "Den": DEN}
    inside = {**RADAR, "x_m": 3.0, "y_m": 2.0, "facing_deg": None}
    assert SZ.radar_room(rooms, inside) == "Great room"
    assert SZ.radar_room(rooms, inside, True) == "Den"
    src = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "ws_subzones.py").read_text(encoding="utf-8")
    assert "radar_room(fab.rooms_flat() if fab else {}, r, innermost_on(hass))" in src


def _row(x, y, label="Alex", room="Den", **kw):
    return {"key": f"irk:{label}:{x}:{y}", "kind": "private_ble", "user_label": label, "room": room, "floor_id": "main",
            "x_m": x, "y_m": y, "age_s": 1.0, **kw}


def _person(eid, name, trackers=()):
    return SimpleNamespace(entity_id=eid, state="home", attributes={"friendly_name": name, "device_trackers": list(trackers)})


PEOPLE = [_person("person.alex", "Alex"), _person("person.sam", "Sam"),
          _person("person.jo", "Jo", ["device_tracker.jo_watch"])]
STATES = {"device_tracker.jo_watch": SimpleNamespace(state="home", attributes={"friendly_name": "Jo's watch"})}


def _people_hass(states=None, carries=None):
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"atlas_3d_carries": carries or {}})}})
    st = {**STATES, **(states or {})}
    hass.states = SimpleNamespace(get=st.get, async_all=lambda domain: PEOPLE if domain == "person" else [])
    return hass


def test_bodies_not_tags():
    """Who is in a radar's field, by who is with each device (presence_rules.body_of): one person's phone and watch are
    one body; a phone nobody linked (by what it says it is) is someone unknown; an Apple TV may be someone (counted,
    never moved); keys, a pinned beacon, one away and a tag nobody carries are nobody. Room names play no part: the Hall's row in the field is in view."""
    rows = [_row(4, 2), _row(4, 2.2, label="Jo's watch"), _row(1, 1, label="Jo"), _row(2, 2, label="Keys", kind="ble"),
            _row(3, 3, label="Sam", _pinned=True), _row(2, 3, label="Sam", away=True), _row(-2, 3, label="Sam", room="Hall"),
            {"key": "ble:x", "kind": "ble", "room": "Den", "floor_id": "main", "x_m": 1, "y_m": 1},
            _row(3, 1, label="Kid", kind="ble", manufacturer_data=ANDROID), _row(5, 3, label="Upstairs", floor_id="up"),
            _row(3, 2, label="Apple TV", kind="ble", manufacturer_data={"76": "0x10 0x05 0x01 0x18 0x44 0x00 0x00"})]
    got = SZ.bodies_in_view(_people_hass(), {"rd_1": RADAR}, {"Den": DEN}, rows, [])["rd_1"]
    assert got == {"person.alex": [0], "person.jo": [1, 2], "person.sam": [6], f"worn:{rows[8]['key']}": [8],
                   f"maybe:{rows[10]['key']}": [10]}
    # Picked for them in People & devices: the keys are the owner's now.
    picked = SZ.bodies_in_view(_people_hass(carries={"person.alex": [rows[3]["key"]]}), {"rd_1": RADAR}, {"Den": DEN},
                               [rows[0], rows[3]], [])["rd_1"]
    assert picked == {"person.alex": [0, 1]}


ANDROID = {"6": "0x01 0x08 0x00"}       # Microsoft CDP: "Android device", what the phone itself says it is


def _spots(rows, people, reading=3.0, refused=None, robots=(), radars=None, rooms=None):
    read = None if reading is None else (reading, NOW)
    radars = radars or {"rd_1": RADAR}
    seen = {**people, **{f"robovac:{n}": [] for n, (f, x, y) in enumerate(robots) if SZ.in_field(RADAR, f, x, y)}}
    return SZ.radar_spots(radars, rooms or {"Den": DEN}, rows, {rid: seen for rid in radars}, {rid: read for rid in radars},
                          refused or {})


def test_one_person_placed_two_skipped():
    rows = [_row(4, 1.5, age_s=3.0), _row(4, 2.5, label="Alex's watch", age_s=1.0), _row(1, 1, label="Sam")]
    spots, status = _spots(rows, {"person.alex": [0, 1]})
    # One spot per person: the phone and the watch both go to the ring point nearest the middle of their two spots.
    assert status == {"rd_1": "placed"} and sorted(spots) == [0, 1] and spots[0] == spots[1] and _near(spots[0], 3, 2)
    spots, _status = _spots([_row(4, 2)], {"person.alex": [0]})
    assert _near(spots[0], 3, 2)
    # Two people: the radar can't say whose distance it has.
    spots, status = _spots(rows, {"person.alex": [0, 1], "person.sam": [2]})
    assert status == {"rd_1": "crowd"} and spots == {}
    # Nobody in view, no reading, or no spot of their own: nothing placed.
    for rows_, people, reading in (([], {}, 3.0), ([_row(4, 2)], {"person.alex": [0]}, None),
                                   ([_row(None, None)], {"person.alex": [0]}, 3.0)):
        assert _spots(rows_, people, reading) == ({}, {"rd_1": "waiting"})


def test_an_old_tag_does_not_pull_the_spot():
    """A watch last heard 4 minutes ago (still in the room, not away) is moved with the phone, but only the phone's
    spot, heard just now, says where on the ring."""
    rows = [_row(5.5, 0.5, age_s=1.0), _row(0.5, 3.5, label="Alex's watch", age_s=240.0)]
    alone, _status = _spots(rows[:1], {"person.alex": [0]})
    spots, status = _spots(rows, {"person.alex": [0, 1]})
    assert status == {"rd_1": "placed"} and spots[0] == spots[1] == alone[0]
    # None heard lately: the freshest alone, where the fade ends (no jump as the last one crosses 75 s).
    old = [_row(4, 1.5, age_s=300.0), _row(4, 2.5, label="Alex's watch", age_s=400.0)]
    spots, _status = _spots(old, {"person.alex": [0, 1]})
    alone, _status = _spots(old[:1], {"person.alex": [0]})
    assert spots[0] == spots[1] == alone[0]
    before, _status = _spots([_row(4, 1.5, age_s=74.9), old[1]], {"person.alex": [0, 1]})
    assert math.dist(before[0], alone[0]) < 0.01
    # Two equally old: the same one, whichever row comes first.
    tie = [_row(4, 1.5, age_s=300.0), _row(4, 2.5, label="Alex's watch", age_s=300.0)]
    a1, _s = _spots(tie, {"person.alex": [0, 1]})
    a2, _s = _spots(tie[::-1], {"person.alex": [0, 1]})
    assert a1[0] == a2[0]


def test_a_phone_and_a_watch_never_take_turns():
    """Their adverts arrive in turn, so which tag is freshest swaps every poll; the spot shown never jumps between them."""
    import random
    rnd = random.Random(7)
    seen = set()
    for _poll in range(20):
        rows = [_row(4, 1.5, age_s=rnd.uniform(0, 2)), _row(4.4, 3.2, label="Alex's watch", age_s=rnd.uniform(0, 2))]
        spots, status = _spots(rows, {"person.alex": [0, 1]})
        assert status == {"rd_1": "placed"} and sorted(spots) == [0, 1] and spots[0] == spots[1]
        seen.add(spots[0])
    assert len(seen) == 1, seen


def test_one_person_whose_devices_name_two_rooms_is_not_moved():
    """Alex's phone in the Den, the watch in the Hall, both in view: Bluetooth itself is not sure which room they are in,
    and the dot is drawn only inside the room they are shown in, so nothing moves."""
    hall = {"type": "poly", "floor_id": "main", "points_m": [[-6, 0], [0, 0], [0, 4], [-6, 4]]}
    rows = [_row(4, 2), _row(-2, 2, label="Alex's watch", room="Hall")]
    spots, status = SZ.radar_spots({"rd_1": RADAR}, {"Den": DEN, "Hall": hall}, rows, {"rd_1": {"person.alex": [0, 1]}},
                                   {"rd_1": (3.0, NOW)}, {})
    assert (spots, status) == ({}, {"rd_1": "waiting"})


def test_the_same_value_sent_again_is_still_the_one_measured_before_someone_left(monkeypatch):
    """Sam's last distance changed at T-40 as he walked out; Bluetooth had him gone at T-30; at T-2 the radar (a
    reconnect, Zigbee2MQTT's full-state message) sent the same value again. It is still Sam's: not put on Alex."""
    t_sam, t_left, t_again = (NOW - timedelta(seconds=s) for s in (40, 30, 2))
    presence = SimpleNamespace(state="on", attributes={}, last_changed=NOW - timedelta(minutes=10),
                               last_updated=NOW - timedelta(minutes=10))
    dist = SimpleNamespace(state="120", attributes={"unit_of_measurement": "cm"}, last_changed=t_sam, last_updated=t_sam,
                           last_reported=t_again)
    reading = SZ.radar_reading_m(dist, presence, NOW)
    assert reading == (pytest.approx(1.2), t_sam)
    assert SZ.radar_spots({"rd_1": RADAR}, {"Den": DEN}, [_row(4, 2)], {"rd_1": {"person.alex": [0]}}, {"rd_1": reading},
                          {"rd_1": t_left}) == ({}, {"rd_1": "waiting"})
    # End to end: Sam and Alex in the Den, Sam leaves, the value comes again unchanged.
    hass = _radar_hass(monkeypatch, True, {"rd_1": RADAR}, {"binary_sensor.ld2410_presence": presence,
                                                            "sensor.ld2410_detection_distance": dist})
    SZ.radar_overlay(hass, [_row(4, 2), _row(1, 1, label="Sam")])
    rows = [_row(4, 2)]
    SZ.radar_overlay(hass, rows)
    assert "radar_spot" not in rows[0] and SZ.get_monitor(hass).radar_status == {"rd_1": "waiting"}


# ── The refusals over time (radar_refused): the review's table ───────────────

T0 = NOW - timedelta(minutes=10)            # the radar's presence came on


def _poll(mon, t, who, reading_at, blocked=False, on=T0):
    """One snapshot at NOW+t seconds: who is in the radar's field (the robovac too, blocked), a reading measured at
    NOW+reading_at; the radar's word."""
    now = NOW + timedelta(seconds=t)
    bodies = {"rd_1": {**{f"person.{n}": [i] for i, n in enumerate(who)}, **({"robovac:0": []} if blocked else {})}}
    rows = [_row(4, 2, label=n) for n in who]
    refused = mon.radar_refused({"rd_1": RADAR}, bodies, now, {"rd_1": on})
    reading = (3.0, NOW + timedelta(seconds=reading_at))
    return SZ.radar_spots({"rd_1": RADAR}, {"Den": DEN}, rows, bodies, {"rd_1": reading}, refused)[1]["rd_1"]


def test_someone_leaving_refuses_older_readings_then_lapses():
    """Sam leaves (Bluetooth sees it at -30; the radar's value, -40, may be his), Alex sits still, the value never
    changes (ESPHome), or is sent again unchanged (Zigbee2MQTT: same measured time): refused, then, the radar having
    watched Alex alone for RADAR_LAPSE_S, placed."""
    mon = SZ.SubzoneMonitor()
    assert _poll(mon, -60, ["alex", "sam"], -60) == "crowd"
    assert _poll(mon, -30, ["alex"], -40) == "waiting"
    assert _poll(mon, -30, ["alex"], -45) == "waiting"          # measured any time before: refused too
    assert _poll(mon, 0, ["alex"], -40) == "waiting"
    assert _poll(mon, 30, ["alex"], -40) == "placed"            # 60 s on, presence on all along, still only Alex
    # A new value after Sam left is fine at once.
    mon = SZ.SubzoneMonitor()
    _poll(mon, -60, ["alex", "sam"], -60)
    assert _poll(mon, -30, ["alex"], -29) == "placed"           # measured after he left: not refused


def test_the_lapse_needs_presence_kept_on_and_the_same_people():
    mon = SZ.SubzoneMonitor()
    _poll(mon, -60, ["alex", "sam"], -60)
    _poll(mon, -30, ["alex"], -40)
    assert _poll(mon, 30, ["alex"], -40, on=NOW) == "waiting"   # presence went off and on since: its own rule decides
    mon = SZ.SubzoneMonitor()
    _poll(mon, -60, ["alex", "sam", "jo"], -60)
    _poll(mon, -30, ["alex", "jo"], -40)                        # Sam left: crowd still
    assert _poll(mon, -20, ["alex"], -40) == "waiting"          # then Jo
    assert _poll(mon, 20, ["alex"], -40) == "waiting"           # 40 s after Jo left
    assert _poll(mon, 40, ["alex"], -40) == "placed"


def test_a_bluetooth_gap_is_not_a_departure():
    """Alone in the Den, one poll with nobody and back: the room was left empty, nobody stayed to be misplaced. A still
    radar's old value is placed throughout. Someone else's gap: they are back, and nothing is refused."""
    mon = SZ.SubzoneMonitor()
    assert _poll(mon, -20, ["alex"], -300) == "placed"
    assert _poll(mon, -10, [], -300) == "waiting"
    assert _poll(mon, 0, ["alex"], -300) == "placed"
    assert _poll(mon, 10, ["alex"], -300) == "placed"
    mon = SZ.SubzoneMonitor()
    _poll(mon, -20, ["alex", "sam"], -300)
    _poll(mon, -10, ["alex"], -300)                             # Sam's gap
    assert _poll(mon, 0, ["alex", "sam"], -300) == "crowd"
    assert _poll(mon, 5, ["alex"], -300) == "waiting"           # and gone for real now


def test_the_robovac_is_a_body_like_anyone():
    """Alex sits; the robovac passes through the radar's field. While it is in view the radar can't say whose distance it
    has; once it has left, a value measured before it left may be its, as with anyone who leaves, until the lapse or a
    new value."""
    mon = SZ.SubzoneMonitor()
    assert _poll(mon, -30, ["alex"], -300) == "placed"
    assert _poll(mon, -20, ["alex"], -300, blocked=True) == "robovac"
    assert _poll(mon, -10, ["alex"], -15) == "waiting"          # measured while it was there
    assert _poll(mon, 0, ["alex"], -5) == "placed"              # measured after it left
    mon = SZ.SubzoneMonitor()
    _poll(mon, -30, ["alex"], -300)
    _poll(mon, -20, ["alex"], -15, blocked=True)
    assert _poll(mon, -10, ["alex"], -15) == "waiting"
    assert _poll(mon, 40, ["alex"], -15) == "waiting"           # 50 s after it left
    assert _poll(mon, 50, ["alex"], -15) == "placed"            # lapsed: 60 s on, presence kept on, Alex alone
    # Alone in view, it is no one to place: and it leaving an empty field still refuses its last value for whoever comes.
    mon = SZ.SubzoneMonitor()
    assert _poll(mon, -30, [], -25, blocked=True) == "robovac"
    assert _poll(mon, -20, [], -25) == "waiting"
    assert _poll(mon, -10, ["alex"], -25) == "waiting"
    assert _poll(mon, 0, ["alex"], -5) == "placed"


def test_not_watched_for_a_while_the_first_look_back_sees_who_left():
    """No screen open while Sam left: the first snapshot back still knows Sam was there, so it refuses the radar's older
    value (it may be Sam's) until the lapse. After a restart (a fresh monitor) nothing is known, and it is placed."""
    mon = SZ.SubzoneMonitor()
    _poll(mon, -600, ["alex", "sam"], -700)
    assert _poll(mon, 0, ["alex"], -5) == "waiting"             # Sam left 5 s ago, unwatched
    assert _poll(mon, 30, ["alex"], -5) == "waiting"
    assert _poll(mon, 60, ["alex"], -5) == "placed"             # 60 s on, presence on all along
    assert _poll(SZ.SubzoneMonitor(), 0, ["alex"], -5) == "placed"
    assert mon.radar_refused({}, {}, NOW) == {} and mon.radar_people == {}


def test_a_bluetooth_gap_of_the_one_who_stayed_keeps_the_refusal(monkeypatch):
    """Alex and Sam, Sam leaves, then Alex's phone gaps for one snapshot (no room): the radar still sees someone, so the
    Den was not left empty. Sam's 40 s old value is never put on Alex."""
    presence = SimpleNamespace(state="on", attributes={}, last_changed=NOW - timedelta(minutes=10),
                               last_updated=NOW - timedelta(minutes=10))
    dist = SimpleNamespace(state="120", attributes={"unit_of_measurement": "cm"}, last_changed=NOW - timedelta(seconds=40),
                           last_updated=NOW - timedelta(seconds=40), last_reported=NOW - timedelta(seconds=1))
    hass = _radar_hass(monkeypatch, True, {"rd_1": RADAR}, {"binary_sensor.ld2410_presence": presence,
                                                            "sensor.ld2410_detection_distance": dist})
    mon = SZ.get_monitor(hass)
    seen = []
    for rows in ([_row(4, 2), _row(1, 1, label="Sam")], [_row(4, 2)], [_row(4, 2, room=None)], [_row(4, 2)]):
        SZ.radar_overlay(hass, rows)
        seen.append((mon.radar_status["rd_1"], "radar_spot" in rows[0]))
    assert seen == [("crowd", False), ("waiting", False), ("waiting", False), ("waiting", False)]
    # The same gap while the radar's presence drops (off at -22, on again at -12): the refusal is kept through the empty
    # room, and lapses only once presence has been on, and the Den has held Alex alone, for 60 s.
    m2 = SZ.SubzoneMonitor()
    _poll(m2, -60, ["alex", "sam"], -60)
    assert _poll(m2, -30, ["alex"], -40) == "waiting"
    assert _poll(m2, -20, [], -40, on=None) == "waiting"
    back = NOW - timedelta(seconds=12)
    assert _poll(m2, -10, ["alex"], -40, on=back) == "waiting"
    assert _poll(m2, 40, ["alex"], -40, on=back) == "waiting"
    assert _poll(m2, 50, ["alex"], -40, on=back) == "placed"


def _timeline(monkeypatch, steps, dist):
    """Drive radar_overlay through a timeline with real state objects and the clock moved: steps are (t, rows,
    (presence state, changed at)); dist a callable t -> the distance state at t. Returns, per step, (status, placed)."""
    import homeassistant.util.dt as dtu
    states = {}
    hass = _radar_hass(monkeypatch, True, {"rd_1": RADAR}, {})
    hass.states = SimpleNamespace(get=lambda e: states.get(e, STATES.get(e)),
                                  async_all=lambda d: PEOPLE if d == "person" else [])
    mon = SZ.get_monitor(hass)
    out = []
    for t, rows, (pstate, pchanged) in steps:
        monkeypatch.setattr(dtu, "utcnow", lambda t=t: NOW + timedelta(seconds=t))
        at = NOW + timedelta(seconds=pchanged)
        states.update({"binary_sensor.ld2410_presence": SimpleNamespace(state=pstate, attributes={}, last_changed=at,
                                                                       last_updated=at),
                       "sensor.ld2410_detection_distance": dist(t)})
        rows = [dict(r) for r in rows]                  # each run its own copy: the overlay replaces rows it places
        SZ.radar_overlay(hass, rows)
        out.append((mon.radar_status.get("rd_1"), "radar_spot" in rows[0]))
    return out


def _value(measured, reported=None):
    at = NOW + timedelta(seconds=measured)
    return SimpleNamespace(state="250", attributes={"unit_of_measurement": "cm"}, last_changed=at, last_updated=at,
                           last_reported=NOW + timedelta(seconds=reported if reported is not None else measured))


def test_sam_s_value_never_lands_on_alex_through_a_gap_and_a_presence_drop(monkeypatch):
    """Sam leaves; then Alex's phone gaps while the radar's presence drops for a moment; the radar publishes on change
    only and keeps Sam's value (measured at -5). Alex is never shown at it."""
    steps = [(-30, [_row(4, 2), _row(1, 1, label="Sam")], ("on", -600)), (0, [_row(4, 2)], ("on", -600)),
             (10, [_row(4, 2, room=None)], ("off", 8)), (20, [_row(4, 2)], ("on", 15)), (40, [_row(4, 2)], ("on", 15)),
             (60, [_row(4, 2)], ("on", 15)), (120, [_row(4, 2)], ("on", 15))]
    seen = _timeline(monkeypatch, steps, lambda t: _value(-5))
    assert not any(placed for _status, placed in seen), seen


def test_a_presence_blip_through_the_real_reading(monkeypatch):
    """Alex alone and still; the radar's presence drops for a moment. A radar that sends its value again (a
    full-state message) keeps placing Alex. One that publishes on change only has nothing measured since its presence
    came back, so a still person is not placed until they move (the release note's known limit)."""
    steps = [(0, [_row(4, 2)], ("on", -600)), (10, [_row(4, 2)], ("off", 8)), (20, [_row(4, 2)], ("on", 15)),
             (90, [_row(4, 2)], ("on", 15)), (600, [_row(4, 2)], ("on", 15))]
    resent = _timeline(monkeypatch, steps, lambda t: _value(-300, reported=t - 1))
    assert [p for _s, p in resent] == [True, False, True, True, True]
    kept = _timeline(monkeypatch, steps, lambda t: _value(-300))
    assert [p for _s, p in kept] == [True, False, False, False, False]
    moved = _timeline(monkeypatch, steps, lambda t: _value(-300 if t < 90 else 85))
    assert [p for _s, p in moved][-2:] == [True, True]


def test_an_unwatched_blip_still_refuses_then_lapses():
    """Nobody watching while Sam left and the radar's presence blipped (on again at -30): the first look back sees Sam
    gone and refuses; it lapses once presence has been on, and the Den held Alex alone, for 60 s."""
    mon = SZ.SubzoneMonitor()
    _poll(mon, -900, ["alex", "sam"], -900)
    blip = NOW - timedelta(seconds=30)
    assert _poll(mon, 0, ["alex"], -40, on=blip) == "waiting"
    assert _poll(mon, 30, ["alex"], -40, on=blip) == "waiting"
    assert _poll(mon, 60, ["alex"], -40, on=blip) == "placed"


def test_the_robovac_gone_by_the_next_look():
    """Seen in view at -600, gone at the next look (0): what the radar measured before that may be its."""
    mon = SZ.SubzoneMonitor()
    _poll(mon, -610, ["alex"], -900)
    _poll(mon, -600, ["alex"], -900, blocked=True)
    assert _poll(mon, 0, ["alex"], -300) == "waiting"
    assert _poll(mon, 60, ["alex"], -300) == "placed"           # lapsed
    assert _poll(mon, 70, ["alex"], -300) == "placed"


def test_after_a_presence_blip_the_refusal_still_lapses():
    """Sam leaves; the radar's presence drops and comes back once; Alex sits still and the value never changes. Once
    presence has been on for the last 60 s the refusal lapses, as it would have without the blip."""
    mon = SZ.SubzoneMonitor()
    _poll(mon, -60, ["alex", "sam"], -60)
    assert _poll(mon, -30, ["alex"], -40) == "waiting"
    blip = NOW - timedelta(seconds=10)
    assert _poll(mon, 0, ["alex"], -40, on=blip) == "waiting"
    assert _poll(mon, 40, ["alex"], -40, on=blip) == "waiting"    # on for 50 s only
    assert _poll(mon, 50, ["alex"], -40, on=blip) == "placed"
    for t in range(60, 601, 60):
        assert _poll(mon, t, ["alex"], -40, on=blip) == "placed"


def test_two_passes_of_the_robovac_refuse_from_the_last_one():
    """Two passes within the lapse: back in view, it is a body again; the value is trusted from its last leaving on."""
    mon = SZ.SubzoneMonitor()
    _poll(mon, -60, ["alex"], -300)
    _poll(mon, -50, ["alex"], -300, blocked=True)
    _poll(mon, -40, ["alex"], -300)
    assert _poll(mon, -30, ["alex"], -300, blocked=True) == "robovac"
    _poll(mon, -20, ["alex"], -300)
    refused = mon.radar_refused({"rd_1": RADAR}, {"rd_1": {"person.alex": [0]}}, NOW - timedelta(seconds=10), {"rd_1": T0})
    assert refused == {"rd_1": NOW - timedelta(seconds=20)}
    assert _poll(mon, 0, ["alex"], -19) == "placed"


def test_a_tag_s_say_fades_around_a_minute():
    """A watch whose age hovers around 60 s moves the spot a little at a time, never in one jump."""
    prev = None
    for age in range(40, 81, 2):
        rows = [_row(5.5, 0.5, age_s=1.0), _row(0.5, 3.5, label="Alex's watch", age_s=float(age))]
        spots, _status = _spots(rows, {"person.alex": [0, 1]})
        if prev is not None:
            assert math.dist(prev, spots[0]) < 0.2, (age, prev, spots[0])
        prev = spots[0]


def test_someone_who_sits_down_before_bluetooth_names_the_room_is_placed(monkeypatch):
    """Walk in, sit at T+6 (the radar's last distance: it sends none while they sit still), Bluetooth moves them into
    the room at T+20: placed at once, and still placed at T+300."""
    t0 = NOW - timedelta(seconds=300)
    states = {"binary_sensor.ld2410_presence": SimpleNamespace(state="on", attributes={}, last_changed=t0, last_updated=t0),
              "sensor.ld2410_detection_distance": SimpleNamespace(state="300", attributes={"unit_of_measurement": "cm"},
                                                                  last_changed=t0 + timedelta(seconds=6),
                                                                  last_updated=t0 + timedelta(seconds=6))}
    hass = _radar_hass(monkeypatch, True, {"rd_1": RADAR}, states)
    rows = [_row(4, 2.5, room="Hall")]                  # Bluetooth still has them in the hall
    SZ.radar_overlay(hass, rows)
    assert "radar_spot" not in rows[0] and SZ.get_monitor(hass).radar_status == {"rd_1": "waiting"}
    for _poll in range(3):                              # T+20 on: in the Den, sitting still
        rows = [_row(4, 2.5)]
        SZ.radar_overlay(hass, rows)
        assert rows[0].get("radar_spot") is True and SZ.get_monitor(hass).radar_status == {"rd_1": "placed"}


def test_after_a_restart_the_one_person_is_placed(monkeypatch):
    """Home Assistant started again: its states are new, the monitor knows nobody yet. The one person sitting in the
    Den is placed on the first snapshot."""
    hass = _radar_hass(monkeypatch, True, {"rd_1": RADAR}, {
        "binary_sensor.ld2410_presence": _st("on", changed_s=40), "sensor.ld2410_detection_distance": _st("300", "cm", 40)})
    assert "subzone_monitor" not in hass.data[DOMAIN]
    rows = [_row(4, 2.5)]
    SZ.radar_overlay(hass, rows)
    assert rows[0].get("radar_spot") is True


def test_the_robovac_in_the_field_stops_the_radar():
    """In its field, whatever room it cleans: the radar sees it as it sees a person. Out of it (another floor, behind a
    radar that faces away, past its reach): it is not in the way."""
    rows, alex = [_row(4, 2)], {"person.alex": [0]}
    assert _spots(rows, alex, robots=[("main", 3.0, 1.0)]) == ({}, {"rd_1": "robovac"})
    assert _spots(rows, alex, robots=[("main", 9.0, 1.0)])[1] == {"rd_1": "robovac"}            # the next room, in view
    assert _spots(rows, alex, robots=[("up", 3.0, 1.0), ("main", 0.0, 2.0 + SZ.RADAR_MAX_M + 1)])[1] == {"rd_1": "placed"}
    facing = {"rd_1": {**RADAR, "facing_deg": 0.0}}
    behind = {"robovac:0": []} if SZ.in_field(facing["rd_1"], "main", -2.0, 2.0) else {}
    assert SZ.radar_spots(facing, {"Den": DEN}, rows, {"rd_1": {**alex, **behind}}, {"rd_1": (3.0, NOW)}, {})[1] == \
        {"rd_1": "placed"}


@pytest.mark.parametrize("status,at,dock,counted", [
    ("docked", (1.5, 2.0), (1.5, 2.0), False),          # on its dock: its live spot comes every tick, it moves nothing
    ("idle", (1.5, 2.0), None, False),
    ("cleaning", (1.5, 2.0), (1.5, 2.0), True),
    ("returning", (3.0, 2.0), (1.5, 2.0), True),
    ("Cleaning", (3.0, 2.0), None, True),
    (None, (1.5, 2.1), (1.5, 2.0), False),               # status unknown, on its dock
    (None, (3.0, 2.0), (1.5, 2.0), True),                # status unknown, off its dock
    (None, (1.5, 2.0), None, True),                      # nothing known: counted, the radar may see it
])
def test_robovac_spots_only_while_it_is_out(monkeypatch, status, at, dock, counted):
    from custom_components.padspan_ha import robot_fleet as RF, vacuum_import as VI
    vs = SimpleNamespace(data={"link": {"dock": {"x_m": dock[0], "y_m": dock[1]}} if dock else {}})
    monkeypatch.setattr(RF, "loaded", lambda hass: [vs, object()])
    monkeypatch.setattr(RF, "status_now", lambda hass, v: status)
    monkeypatch.setattr(VI, "live_position", lambda hass, v: {"x_m": at[0], "y_m": at[1], "floor_id": "main"} if v is vs else None)
    assert SZ.robovac_spots(None) == ([("main", at[0], at[1])] if counted else [])


def test_two_radars_in_one_room_the_nearer_ring_wins():
    far = {**RADAR, "id": "rd_2", "x_m": 6.0, "y_m": 2.0}
    seen = {"person.alex": [0]}
    spots, status = SZ.radar_spots({"rd_1": RADAR, "rd_2": far}, {"Den": DEN}, [_row(1, 2)], {"rd_1": seen, "rd_2": seen},
                                   {"rd_1": (1.2, NOW), "rd_2": (1.0, NOW)}, {})
    assert status == {"rd_1": "placed", "rd_2": "nearer"} and _near(spots[0], 1.2, 2)


def _radar_hass(monkeypatch, on=True, radars=None, states=None):
    hass, coord = _hass(monkeypatch, on=on)
    store = SZ.SubzoneStore(hass)
    store._data = {"zones": {}, **({"radars": radars} if radars is not None else {})}
    hass.data[DOMAIN][DATA_SUBZONES] = store
    hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: {"Den": DEN})
    hass.data[DOMAIN][DATA_SETTINGS].data["atlas_3d_carries"] = {}
    st = {**STATES, **(states or {})}
    hass.states = SimpleNamespace(get=st.get, async_all=lambda domain: PEOPLE if domain == "person" else [])
    return hass


LIVE = {"binary_sensor.ld2410_presence": _st("on", changed_s=300), "sensor.ld2410_detection_distance": _st("300", "cm", 5)}


@pytest.mark.parametrize("on,radars", [
    (False, {"rd_1": RADAR}),                                    # sub-zones off
    (True, None),                                                # none placed
    (True, {"rd_1": {**RADAR, "distance": None}}),               # placed, its distance not linked
    (True, {"rd_1": {**RADAR, "presence": None}}),               # placed, its presence not linked
])
def test_unlinked_leaves_every_row_as_it_was(monkeypatch, on, radars):
    hass = _radar_hass(monkeypatch, on, radars, LIVE)
    rows = [_row(4, 2)]
    before, first = copy.deepcopy(rows), rows[0]
    SZ.radar_overlay(hass, rows)
    assert rows == before and rows[0] is first
    assert "subzone_monitor" not in hass.data[DOMAIN], "nothing kept for a house without a radar"


def test_overlay_moves_only_the_screen_s_copy(monkeypatch):
    hass = _radar_hass(monkeypatch, True, {"rd_1": RADAR}, LIVE)
    rows = [_row(4, 2.5), _row(1, 1, label="Keys", kind="ble")]
    first = copy.deepcopy(rows[0])
    shared = rows[0]
    SZ.radar_overlay(hass, rows)
    assert shared == first, "the row it was handed is not changed"
    got = rows[0]
    assert got["radar_spot"] is True and (got["x_m"] ** 2 + (got["y_m"] - 2) ** 2) ** 0.5 == pytest.approx(3.0, abs=1e-3)
    assert got["room"] == "Den" and got["floor_id"] == "main"
    assert {k: v for k, v in got.items() if k not in ("x_m", "y_m", "radar_spot")} == \
        {k: v for k, v in first.items() if k not in ("x_m", "y_m")}
    assert "radar_spot" not in rows[1], "the keys are nobody"
    # A stale reading: nothing moves.
    hass.states = SimpleNamespace(get={**STATES, **LIVE, "sensor.ld2410_detection_distance": _st("300", "cm", 900)}.get,
                                  async_all=lambda domain: PEOPLE if domain == "person" else [])
    rows = [_row(4, 2.5)]
    SZ.radar_overlay(hass, rows)
    assert rows == [first]
    # Sam was in the Den with Alex and has just left: the reading (5 s old) may be Sam's.
    hass.states = SimpleNamespace(get={**STATES, **LIVE}.get, async_all=lambda domain: PEOPLE if domain == "person" else [])
    SZ.radar_overlay(hass, [_row(4, 2.5), _row(1, 1, label="Sam")])
    rows = [_row(4, 2.5)]
    SZ.radar_overlay(hass, rows)
    assert rows == [first] and SZ.get_monitor(hass).radar_status == {"rd_1": "waiting"}


# ── The radar's field, not its room's name (the week review, Dec 22) ─────────

# An open plan: the living room and the kitchen are one space, two named rooms.
LIVING = {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [6, 0], [6, 4], [0, 4]]}
KITCHEN = {"type": "poly", "floor_id": "main", "points_m": [[6, 0], [12, 0], [12, 4], [6, 4]]}
OPEN_PLAN = {"Living": LIVING, "Kitchen": KITCHEN}
# In the living room, facing the kitchen side (east).
FACING_KITCHEN = {**RADAR, "room": "Living", "x_m": 4.0, "y_m": 2.0, "facing_deg": 0.0}


def _overlay(monkeypatch, radar, rows, rooms=OPEN_PLAN, states=LIVE):
    hass = _radar_hass(monkeypatch, True, {"rd_1": radar}, states)
    hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: rooms)
    rows = [dict(r) for r in rows]
    SZ.radar_overlay(hass, rows)
    return rows, SZ.get_monitor(hass).radar_status["rd_1"]


def test_open_plan_who_it_sees_not_whose_room_it_is_in(monkeypatch):
    """Alex in the living room's far corner, behind the radar; Sam in the kitchen 3 m in front of it: the radar's 3 m is
    Sam's. It used to count people by its room's name, so Alex, the one person "in the living room", was drawn at Sam's
    distance. Now Sam, the one body in its field, is placed (in the kitchen, where Bluetooth shows him) and Alex never
    moves."""
    alex, sam = _row(0.5, 3.5, room="Living"), _row(7.0, 2.2, label="Sam", room="Kitchen")
    rows, status = _overlay(monkeypatch, FACING_KITCHEN, [alex, sam])
    assert status == "placed" and "radar_spot" not in rows[0] and rows[0] == alex
    assert rows[1]["radar_spot"] is True and math.dist((rows[1]["x_m"], rows[1]["y_m"]), (4.0, 2.0)) == pytest.approx(3.0, abs=1e-3)
    assert SZ.depth_m(KITCHEN, rows[1]["x_m"], rows[1]["y_m"]) >= 0 and rows[1]["room"] == "Kitchen"
    # Alex in its field too, in the other named room: two bodies, nothing moves.
    rows, status = _overlay(monkeypatch, FACING_KITCHEN, [_row(5.0, 2.0, room="Living"), sam])
    assert status == "crowd" and not any("radar_spot" in r for r in rows)
    # Sam in the kitchen but out of its field (the radar faces the other way): Alex alone is seen and placed.
    rows, status = _overlay(monkeypatch, {**FACING_KITCHEN, "facing_deg": 180.0}, [_row(1.0, 2.0, room="Living"), sam])
    assert status == "placed" and rows[0]["radar_spot"] is True and "radar_spot" not in rows[1]


@pytest.mark.parametrize("seed", list(range(8)))
def test_the_field_alone_decides_who_may_be_the_one(monkeypatch, seed):
    """Generated houses: two people anywhere on the floor, named rooms drawn anywhere, a radar facing any way. Someone is
    placed only when exactly one of them is in the field (in_field: its floor, its reach, its arc); room names change
    nothing; who is placed is the one in the field."""
    import random
    rnd = random.Random(seed)
    for _case in range(25):
        cut = rnd.uniform(2.0, 10.0)                    # where the two named rooms meet: names only, no wall
        rooms = {"West": {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [cut, 0], [cut, 8], [0, 8]]},
                 "East": {"type": "poly", "floor_id": "main", "points_m": [[cut, 0], [12, 0], [12, 8], [cut, 8]]}}
        radar = {**RADAR, "room": rnd.choice(["West", "East", ""]), "x_m": rnd.uniform(0.5, 11.5), "y_m": rnd.uniform(0.5, 7.5),
                 "facing_deg": rnd.choice([None, rnd.uniform(0, 360)])}
        rows = []
        for label in ("Alex", "Sam"):
            x, y = rnd.uniform(0.2, 11.8), rnd.uniform(0.2, 7.8)
            rows.append(_row(round(x, 2), round(y, 2), label=label, room="West" if x < cut else "East"))
        seen = [r["user_label"] for r in rows if SZ.in_field(radar, "main", r["x_m"], r["y_m"])]
        dist = math.dist((rows[0]["x_m"], rows[0]["y_m"]), (radar["x_m"], radar["y_m"])) if seen == ["Alex"] else 2.0
        states = {**LIVE, "sensor.ld2410_detection_distance": _st(str(round(max(dist, 0.3) * 100)), "cm", 5)}
        out, status = _overlay(monkeypatch, radar, rows, rooms, states)
        placed = [r["user_label"] for r in out if r.get("radar_spot")]
        assert status in ({"crowd"} if len(seen) == 2 else {"waiting"} if not seen else {"placed", "waiting"}), (radar, rows, seen)
        assert set(placed) <= set(seen) and (len(seen) == 1 or not placed), (radar, rows, seen, placed)


def test_one_with_no_spot_may_be_anywhere_in_its_room():
    """Bluetooth names Sam's room but gives no spot: he is in view when any of that room is in the field (fail safe),
    out of it when none is; naming no drawn room, anywhere on the floor."""
    sam = _row(None, None, label="Sam", room="Kitchen")
    for facing, seen in ((0.0, True), (180.0, False), (None, True)):
        got = SZ.bodies_in_view(_people_hass(), {"rd_1": {**FACING_KITCHEN, "facing_deg": facing}}, OPEN_PLAN, [sam], [])
        assert bool(got["rd_1"]) is seen, facing
    far = {**FACING_KITCHEN, "x_m": 4.0 - SZ.RADAR_MAX_M - 9.0, "facing_deg": None}      # out of reach of the kitchen
    assert SZ.bodies_in_view(_people_hass(), {"rd_1": far}, OPEN_PLAN, [sam], [])["rd_1"] == {}
    nowhere = _row(None, None, label="Sam", room="Attic")
    assert SZ.bodies_in_view(_people_hass(), {"rd_1": far}, OPEN_PLAN, [nowhere], [])["rd_1"] == {"person.sam": [0]}
    assert SZ._room_in_field(FACING_KITCHEN, LIVING) and SZ._room_in_field(FACING_KITCHEN, {**LIVING, "floor_id": "up"}) is False
    assert SZ._room_in_field({**FACING_KITCHEN, "x_m": 30.0, "facing_deg": 180.0},
                             {"type": "circle", "floor_id": "main", "cx_m": 18.0, "cy_m": 2.0, "r_m": 1.0})


def test_a_phone_nobody_linked_is_someone(monkeypatch):
    """A child's phone, labelled in PadSpan and linked to no person, beside Alex: the radar can't say whose distance it
    has. It used to count as no one, the opposite of what Parked outside's suggester decided for the same phone. A key
    tag nobody linked is still no one."""
    alex = _row(4, 2.5)
    rows, status = _overlay(monkeypatch, RADAR, [alex, _row(2, 1, label="Kid", kind="ble", manufacturer_data=ANDROID)],
                            {"Den": DEN})
    assert status == "crowd" and not any("radar_spot" in r for r in rows)
    rows, status = _overlay(monkeypatch, RADAR, [alex, _row(2, 1, label="Keys", kind="ble")], {"Den": DEN})
    assert status == "placed" and rows[0]["radar_spot"] is True


def test_one_who_may_be_carried_holds_the_radar_back(monkeypatch):
    """The owner's choice, Dec 28: Alex (linked) beside a phone tracked by its key that no Companion app ties to a model
    (the week review's case B): the reading may be the phone's, so nobody is moved. The same beside an Apple TV (the cost
    he accepted) and beside a tag lent in Guests. Alone, Alex is placed; alone, none of the three is ever moved."""
    from custom_components.padspan_ha import guest_tags as GT
    alex = _row(4, 2.5)
    key_phone = _row(2, 1, label="Phone", key="irk:0011", room="Den")
    tv = _row(2, 1, label="TV", kind="ble", manufacturer_data={"76": "0x10 0x05 0x01 0x18 0x44 0x00 0x00"})
    lent = _row(2, 1, label="Lent", kind="ble", key="ble:lent")
    monkeypatch.setattr(GT, "tag_keys", lambda hass, objs: {"ble:lent"} & set(objs))
    rows, status = _overlay(monkeypatch, RADAR, [alex], {"Den": DEN})
    assert status == "placed" and rows[0]["radar_spot"] is True
    for other in (key_phone, tv, lent):
        rows, status = _overlay(monkeypatch, RADAR, [alex, other], {"Den": DEN})
        assert status == "crowd" and not any("radar_spot" in r for r in rows), other["user_label"]
        rows, status = _overlay(monkeypatch, RADAR, [other], {"Den": DEN})
        assert status == "waiting" and "radar_spot" not in rows[0], other["user_label"]


def test_a_room_renamed_or_none_never_leaves_the_radar_waiting(monkeypatch):
    """Its stored room is only shown: a room renamed in Home Assistant (area_rename carries the new name into the store
    too) or a radar placed outside every room still places the one person in its field."""
    for room in ("Den before it was renamed", ""):
        rows, status = _overlay(monkeypatch, {**RADAR, "room": room}, [_row(4, 2.5)], {"Den": DEN})
        assert status == "placed" and rows[0]["radar_spot"] is True, room


def test_radar_in_the_store_and_the_file(monkeypatch):
    hass, _ = _hass(monkeypatch, on=True)
    store = SZ.SubzoneStore(hass)
    r = _run(store.async_put(None, {"floor_id": "main", "x_m": 1, "y_m": 1}, "radars"))
    assert re.fullmatch(r"rd_[0-9a-f]{8}", r["id"]) and store.radars() == {r["id"]: r}
    assert _DiskStore.files[SUBZONES_STORE_KEY] == {"zones": {}, "radars": {r["id"]: r}}
    assert SZ._normalise_data(_DiskStore.files[SUBZONES_STORE_KEY])["radars"] == {r["id"]: r}
    assert _run(store.async_remove(r["id"], "radars")) is True
    assert _DiskStore.files[SUBZONES_STORE_KEY] == {"zones": {}}, "no radar: the file as it always was"
    assert SZ._normalise_data({"zones": {}, "radars": {"rd_x": {"floor_id": ""}}}) == {"zones": {}}


def test_radar_commands(monkeypatch):
    from homeassistant.helpers import entity_registry as er
    reg = SimpleNamespace(async_get=lambda eid: SimpleNamespace(platform=DOMAIN) if "padspan" in eid else None)
    monkeypatch.setattr(er, "async_get", lambda hass: reg, raising=False)
    hass, _ = _hass(monkeypatch, on=True)
    hall = {"type": "poly", "floor_id": "main", "points_m": [[-4, 0], [0, 0], [0, 4], [-4, 4]]}
    hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: {"Hall": hall, "Den": DEN})
    c = _Conn()
    _run(WS.ws_radar_add(hass, c, {"id": 1, "radar": {"floor_id": "main", "x_m": 0, "y_m": 2}}))
    rid = c.result["radar"]["id"]
    assert c.result["radar"]["room"] == "Hall" and c.result["radars"][0]["status"] == "waiting"   # on the wall
    c = _Conn()
    _run(WS.ws_radar_update(hass, c, {"id": 2, "radar_id": rid, "radar": {
        "presence": "binary_sensor.ld2410_presence", "distance": "sensor.ld2410_detection_distance", "facing_deg": 0}}))
    assert c.result["radar"]["facing_deg"] == 0.0 and c.result["radar"]["room"] == "Den", "it faces into the Den"
    c = _Conn()
    _run(WS.ws_radar_update(hass, c, {"id": 3, "radar_id": rid, "radar": {"x_m": 50}}))
    assert c.result["radar"]["room"] == "", "moved out of every room"
    c = _Conn()
    _run(WS.ws_radar_update(hass, c, {"id": 4, "radar_id": rid, "radar": {"distance": "sensor.padspan_kitchen_distance"}}))
    assert c.error[0] == "invalid"
    c = _Conn()
    _run(WS.ws_radar_remove(hass, c, {"id": 5, "radar_id": rid}))
    assert "radars" not in c.result and _DiskStore.files[SUBZONES_STORE_KEY] == {"zones": {}}
    c = _Conn()
    _run(WS.ws_radar_update(hass, c, {"id": 6, "radar_id": rid, "radar": {}}))
    assert c.error[0] == "not_found"


def test_radar_commands_refused_while_off_and_admin_only(monkeypatch):
    hass, _ = _hass(monkeypatch, on=False)
    for fn, msg in ((WS.ws_radar_add, {"radar": {"floor_id": "main", "x_m": 1, "y_m": 1}}),
                    (WS.ws_radar_remove, {"radar_id": "rd_1"})):
        c = _Conn()
        _run(fn(hass, c, {"id": 1, **msg}))
        assert c.error and c.error[0] == WS.OFF_CODE
    assert _DiskStore.files == {}
    ws_src = (ROOT / "ws_subzones.py").read_text(encoding="utf-8")
    for name in ("ws_radar_add", "ws_radar_update", "ws_radar_remove"):
        head = ws_src.split(f"async def {name}(", 1)[0].rsplit("@websocket_api.websocket_command", 1)[1]
        assert "@websocket_api.require_admin" in head, name
        assert getattr(WS, name) in WS.WS_COMMANDS


def test_radar_link_in_the_sub_zones_tool():
    js = (ROOT / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    for needle in ('type: "padspan_ha/radar_add"', 'type: "padspan_ha/radar_update"', 'type: "padspan_ha/radar_remove"',
                   "ctx.state.model.light_positions_m", "ctx.state.maps._radars = (r && r.radars) || [];",
                   "const what = radarClick(ctx.state.maps, _rdHere());\n    if (!what.aim && !what.add) return;",
                   '(!a.device_class || a.device_class === "distance") && (!_RD_WEATHER.test(words(eid, a)) || _RD_IS_OWN(words(eid, a), a.device_class))',
                   'const _modeHint = () => ctx.state.maps._mode === "subzones" && ctx.state.maps._rdAim',
                   'el("span",{class:"muted", style:"font-size:12px"}, _modeHint())', "stage.title = _modeHint();",
                   'const state = !(r.presence && r.distance) ? t("Link both sensors to use it.")',
                   '_stageLabel(clamp01(at[0]), clamp01(at[1] + 0.035), t("Radar")'):
        assert needle in js, needle
    assert js.index("const _RD_UNITS") > js.index("const _szOn = () =>")
    assert '["m", "cm", "mm", "in", "ft"]' in js and set(SZ._UNIT_M) == {"m", "cm", "mm", "in", "ft"}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_facing_click_for_a_radar_that_has_gone_adds_nothing():
    """maps.js radarClick: a stale _rdAim (its radar deleted, or on another floor) is dropped, never a new radar."""
    from tests.test_maps_stale_receivers import _func
    src = (ROOT / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    js = _func(src, "radarClick").replace("export ", "") + r"""
const here = [{ id: "rd_a" }];
const out = [];
for (const st of [{ _rdAim: "rd_gone", _rdPlacing: false }, { _rdAim: "rd_gone", _rdPlacing: true }, { _rdAim: "rd_a" },
                  { _rdPlacing: true }, {}]) {
  const what = radarClick(st, here);
  out.push({ what: what.aim ? "aim:" + what.aim.id : what.add ? "add" : "none", aim: st._rdAim, placing: st._rdPlacing });
}
console.log(JSON.stringify(out));
"""
    res = json.loads(subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, encoding="utf-8",
                                    timeout=60, check=True).stdout.strip().splitlines()[-1])
    assert [r["what"] for r in res] == ["none", "none", "aim:rd_a", "add", "none"]
    assert all(r["aim"] is None and r["placing"] is False for r in res)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_distance_picker_ranks_a_radar_first_and_keeps_out_only_weather():
    src = (ROOT / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in src.splitlines()
             if ln.strip().startswith(("const _RD_WEATHER = ", "const _RD_OWN = ", "const _RD_IS_OWN = "))]
    assert len(lines) == 3
    assert "rank = (eid) => _RD_IS_OWN(words(eid, st(eid)), st(eid).device_class) ? 0 : st(eid).device_class === \"distance\" ? 1 : 2" in src
    assert "(!_RD_WEATHER.test(words(eid, a)) || _RD_IS_OWN(words(eid, a), a.device_class))" in src
    # (name, device_class)
    names = [("sensor.rain_gauge", None), ("Snow depth", "distance"), ("sensor.precipitation_today", None),
             ("sensor.rainfall_today", None), ("Snowfall", None), ("sensor.rain24h", None),
             ("sensor.training_room_distance", "distance"), ("sensor.drain_level", None), ("Lorraine's phone distance", "distance"),
             ("sensor.ld2410_detection_distance", "distance"), ("Desk radar", "distance"), ("sensor.ld2410_moving_distance", None),
             ("Still distance", None), ("Target 1 distance", None), ("sensor.ld2450_target_2_distance", None),
             ("sensor.bermuda_alex_phone_distance", "distance"), ("Buienradar rain radar", None),
             ("sensor.buienradar_precipitation_distance", "distance"), ("Rain radar", None), ("Radar snow cover", None),
             ("Hallway radar distance", None), ("Rain radar distance", "distance"), ("sensor.snow_radar_range", "distance"),
             ("sensor.ld2410_rainbow_room_detection_distance", "distance")]
    js = "\n".join(lines) + "\nconsole.log(JSON.stringify(" + json.dumps(names) + \
        ".map(([n, c]) => [_RD_WEATHER.test(n), _RD_IS_OWN(n, c)])));"
    out = json.loads(subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, encoding="utf-8",
                                    timeout=60, check=True).stdout.strip().splitlines()[-1])
    weather = [n for (n, _c), (w, _o) in zip(names, out) if w]
    own = [n for (n, _c), (_w, o) in zip(names, out) if o]
    kept_out = [n for (n, _c), (w, o) in zip(names, out) if w and not o]
    assert weather == ["sensor.rain_gauge", "Snow depth", "sensor.precipitation_today", "sensor.rainfall_today", "Snowfall",
                       "sensor.rain24h", "Buienradar rain radar", "sensor.buienradar_precipitation_distance", "Rain radar",
                       "Radar snow cover", "Rain radar distance", "sensor.snow_radar_range",
                       "sensor.ld2410_rainbow_room_detection_distance"]
    assert own == ["sensor.ld2410_detection_distance", "Desk radar", "sensor.ld2410_moving_distance", "Still distance",
                   "Target 1 distance", "sensor.ld2450_target_2_distance", "Hallway radar distance",
                   "sensor.ld2410_rainbow_room_detection_distance"]
    # A weather radar is never let back in, whatever its class; an LD2410 in the rainbow room is.
    assert kept_out == weather[:-1]


def test_the_radar_words_say_people_not_tags():
    js = (ROOT / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    a = js.index("// Radars that measure distance:")
    b = js.index("right.appendChild(el(\"div\",{class:\"muted\", style:\"font-size:11px\"}, state));", a)
    assert "tagged" not in js[a:b]
