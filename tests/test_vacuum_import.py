"""Robot-vacuum map import (vacuum_import.py, ws_vacuum.py).

The Valetudo fixture (tests/fixtures/vacuum/valetudo_two_rooms.json) is
written by hand in Valetudo's documented ValetudoMap shape — two rooms, a
floor, walls, a dock and the robot — not a real user's map.

What matters most here: nothing reaches calibration on its own (the walker
fills a review pile; only an accepted point calls async_add_point), an import
never overwrites a room or a map, and with nothing turned on nothing changes.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import struct
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import (
    DATA_CALIBRATION, DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN,
)
from custom_components.padspan_ha.maps_store import _encode_rgba_to_png
from tests import robot_fakes as rf

ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "custom_components" / "padspan_ha"
FIXTURE = Path(__file__).parent / "fixtures" / "vacuum" / "valetudo_two_rooms.json"


def _run(coro):
    return asyncio.run(coro)


def _vmap() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _blank_png(w: int, h: int) -> bytes:
    return _encode_rgba_to_png(bytes((b"\x00" + b"\xff" * (w * 4)) * h), w, h)


def _with_ztxt(png: bytes, payload: dict) -> bytes:
    data = b"ValetudoMap\x00\x00" + zlib.compress(json.dumps(payload).encode())
    chunk = struct.pack(">I", len(data)) + b"zTXt" + data + struct.pack(">I", zlib.crc32(b"zTXt" + data) & 0xFFFFFFFF)
    iend = png.rindex(b"IEND") - 4
    return png[:iend] + chunk + png[iend:]


def _bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)


# ── parsing ─────────────────────────────────────────────────────────────────

def test_valetudo_rooms_come_out_in_metres_with_their_names():
    c = vi.parse_valetudo(_vmap())
    names = [r["name"] for r in c["rooms"]]
    assert names == ["Kitchen", "Room 18"]            # an unnamed segment keeps its id
    kitchen = c["rooms"][0]
    assert len(kitchen["points_m"]) == 4               # a rectangle stays four corners
    x0, y0, x1, y1 = _bbox(kitchen["points_m"])
    assert (round(x1 - x0, 3), round(y1 - y0, 3)) == (2.0, 3.0)   # 40 x 60 px of 5 cm
    hall = c["rooms"][1]
    assert _bbox(hall["points_m"])[0] == x1            # the hall starts where the kitchen ends
    assert c["warnings"] == []


def test_valetudo_picture_and_scale_agree():
    c = vi.parse_valetudo(_vmap())
    assert c["png"][:8] == b"\x89PNG\r\n\x1a\n"
    assert vi.png_size(c["png"]) == (c["width"], c["height"])
    assert c["scale_x_m"] == pytest.approx(c["width"] * c["m_per_px"])
    # The dock (2510, 2790 cm) sits 0.1 m right of and 2.9 m below the
    # kitchen's top-left corner (2500, 2500 cm).
    k = c["rooms"][0]["points_m"]
    assert c["dock"]["x_m"] - _bbox(k)[0] == pytest.approx(0.1, abs=1e-3)
    assert c["dock"]["y_m"] - _bbox(k)[1] == pytest.approx(2.9, abs=1e-3)
    assert c["robot"] is not None


def test_valetudo_map_in_a_camera_png_ztxt_chunk_reads_the_same():
    png = _with_ztxt(_blank_png(4, 4), _vmap())
    assert vi.extract_valetudo_json(png) == _vmap()
    assert vi.extract_valetudo_json(_blank_png(4, 4)) is None


def test_not_a_valetudo_map_is_refused_not_guessed():
    for bad in ({}, {"layers": "x"}, {"__class": "Other", "layers": []}, {"layers": [], "pixelSize": 5}):
        with pytest.raises(vi.VacuumImportError):
            vi.parse_valetudo(bad)


def _xcme_attrs():
    # Roborock-style XCME attributes: millimetres, Y up; 20 picture px per metre.
    return {
        "calibration_points": [
            {"vacuum": {"x": 25500, "y": 25500}, "map": {"x": 100, "y": 400}},
            {"vacuum": {"x": 26500, "y": 25500}, "map": {"x": 120, "y": 400}},
            {"vacuum": {"x": 25500, "y": 26500}, "map": {"x": 100, "y": 380}},
        ],
        "rooms": {"16": {"x0": 25500, "y0": 25500, "x1": 29500, "y1": 28500}},
        "vacuum_position": {"x": 26500, "y": 26500, "a": 90},
        "charger": {"x": 25600, "y": 25600},
    }


def test_calibration_points_camera_gives_metres_and_rectangle_rooms():
    c = vi.parse_calibrated_camera(_xcme_attrs(), _blank_png(300, 500))
    assert c["m_per_px"] == pytest.approx(0.05)
    assert c["scale_x_m"] == pytest.approx(15.0)
    room = c["rooms"][0]
    assert room["name"] == "Room 16"
    x0, y0, x1, y1 = _bbox(room["points_m"])
    assert (round(x1 - x0, 3), round(y1 - y0, 3)) == (4.0, 3.0)
    # Y up in the vacuum, Y down in the picture: the robot 1 m "up" is 1 m higher on the page.
    assert c["robot"]["y_m"] == pytest.approx(400 * 0.05 - 1.0)
    assert vi.robot_spot("attrs", _xcme_attrs()) == {"x": 26500.0, "y": 26500.0, "a": 90.0}


def test_empty_calibration_points_are_refused():
    attrs = {"calibration_points": [{"vacuum": {"x": 0, "y": 0}, "map": {"x": 0, "y": 0}}] * 3}
    with pytest.raises(vi.VacuumImportError):
        vi.parse_calibrated_camera(attrs, _blank_png(10, 10))
    with pytest.raises(vi.VacuumImportError):
        vi.parse_calibrated_camera({}, _blank_png(10, 10))


def test_robot_address_becomes_the_map_url_http_only():
    assert vi.valetudo_map_url("http://robot.local/") == "http://robot.local/api/v2/robot/state/map"
    assert vi.valetudo_map_url("http://robot.local/api/v2/robot/state/map") == "http://robot.local/api/v2/robot/state/map"
    with pytest.raises(vi.VacuumImportError):
        vi.valetudo_map_url("file:///etc/passwd")


# ── a small house ───────────────────────────────────────────────────────────

class _Model:
    def __init__(self, transforms=None):
        self.data = {"map_transforms": dict(transforms or {})}

    async def async_set_map_transform(self, map_id, t):
        self.data["map_transforms"][map_id] = dict(t)

    async def async_ensure_world_gauge(self, maps):
        return None

    def map_transform(self, map_id):
        return self.data["map_transforms"].get(map_id)



class _Maps:
    def __init__(self, maps=None):
        self.data = {"maps": list(maps or [])}
        self.added = []

    async def async_add_map(self, name, filename, mime, w, h, b64, floor_id, **kw):
        assert base64.b64decode(b64)[:8] == b"\x89PNG\r\n\x1a\n"
        info = {"id": f"new{len(self.added)}", "name": name, "floor_id": floor_id}
        self.added.append(info)
        self.data["maps"].append(info)
        return info


class _Fabric:
    def __init__(self, rooms=None):
        self.rooms = dict(rooms or {})
        self.calls = []

    async def async_correct_room(self, floor_id, room, geometry, committed_by="correction", **kw):
        self.calls.append((room, committed_by))
        if committed_by == "external_import" and room in self.rooms:
            return {"ok": False, "error": "exists"}
        self.rooms[room] = geometry
        return {"ok": True}


class _Conn:
    def __init__(self):
        self.result = None
        self.error = None

    def send_result(self, _id, r):
        self.result = r

    def send_error(self, _id, code, text):
        self.error = (code, text)


def _hass(**extra):
    h = SimpleNamespace()
    h.data = {DOMAIN: dict(extra)}
    h.states = SimpleNamespace(get=lambda eid: None)

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    return h


def _vstore(h):
    vs = vi.VacuumStore.__new__(vi.VacuumStore)
    vs.hass = h
    vs.store = SimpleNamespace(async_save=AsyncMock(), async_load=AsyncMock(return_value=None))
    vs.data = vi._default_data()
    vs.live = None
    vs.preview = None
    vs._last_spot = None
    vs._unsub = None
    h.data[DOMAIN][vi.DATA_VACUUM] = vs
    return vs


def _call(handler, h, **msg):
    conn = _Conn()
    _run(handler(h, conn, {"id": 1, **msg}))
    return conn


# ── commit: through the existing writers, never overwriting ─────────────────

def test_commit_adds_a_new_map_and_new_rooms_and_never_overwrites_a_room():
    existing_room = {"type": "poly", "points_m": [[0, 0], [1, 0], [1, 1]]}
    old_map = {"id": "old", "floor_id": "upstairs"}          # another floor: "main" is empty
    old_t = {"origin_x_m": 3.0, "origin_y_m": 4.0, "scale_x_m": 10.0, "scale_y_m": 8.0}
    ms, mdl, fab = _Maps([old_map]), _Model({"old": old_t}), _Fabric({"Kitchen": existing_room})
    cal = SimpleNamespace(async_add_point=AsyncMock())
    h = _hass(**{DATA_MAPS: ms, DATA_MODEL: mdl, DATA_FABRIC: fab, DATA_CALIBRATION: cal})
    vs = _vstore(h)

    conn = _call(wsv.ws_vacuum_import_preview, h, json_text=FIXTURE.read_text(encoding="utf-8"))
    assert conn.error is None and conn.result["rooms"] and conn.result["png_base64"]
    assert ms.added == [] and fab.calls == []               # a preview writes nothing

    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main")
    assert conn.error is None
    assert [m["id"] for m in ms.added] == ["new0"]          # a NEW map, the old one kept
    assert mdl.data["map_transforms"]["old"] == old_t       # the old placement untouched
    assert mdl.data["map_transforms"]["new0"]["scale_x_m"] > 0
    assert conn.result["rooms_skipped"] == ["Kitchen"]      # refused: already there
    assert conn.result["rooms_added"] == ["Room 18"]
    assert fab.rooms["Kitchen"] is existing_room
    assert all(by == "external_import" for _, by in fab.calls)
    cal.async_add_point.assert_not_called()                 # an import is not calibration
    assert vs.data["link"] is None                          # a pasted file has nothing to link to


def test_commit_from_a_camera_records_a_link_that_is_off():
    ms, mdl, fab = _Maps(), _Model(), _Fabric()
    h = _hass(**{DATA_MAPS: ms, DATA_MODEL: mdl, DATA_FABRIC: fab})
    vs = _vstore(h)
    png = _with_ztxt(_blank_png(4, 4), _vmap())
    orig = vi.camera_image
    vi.camera_image = AsyncMock(return_value=png)
    try:
        conn = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map_data")
    finally:
        vi.camera_image = orig
    assert conn.error is None and conn.result["source"] == "valetudo"
    _call(wsv.ws_vacuum_import_commit, h, floor_id="main")
    lk = vs.data["link"]
    assert lk["enabled"] is False and lk["read"] == "camera_png" and lk["map_id"] == "new0"
    assert vs.link_on() is False and vi.live_position(h) is None


def test_commit_without_a_preview_writes_nothing():
    ms = _Maps()
    h = _hass(**{DATA_MAPS: ms, DATA_MODEL: _Model(), DATA_FABRIC: _Fabric()})
    _vstore(h)
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main")
    assert conn.error[0] == "no_preview" and ms.added == []


# ── live position and the walker → review pile only ─────────────────────────

def _linked(h, *, walker=True):
    mdl = _Model({"m1": {"origin_x_m": 1.0, "origin_y_m": 2.0, "scale_x_m": 10.0, "scale_y_m": 10.0}})
    h.data[DOMAIN][DATA_MODEL] = mdl
    vs = _vstore(h)
    vs.data["link"] = {"enabled": True, "map_id": "m1", "floor_id": "main", "read": "camera_attrs",
                       "ref": "camera.robot", "format": "attrs", "to_m": [0.001, 0, 1.0, 0, 0.001, 2.0]}
    vs.data["walker"] = {"enabled": walker, "tag": "AA:BB:CC:DD:EE:FF"}
    return vs


def _ble(h, now):
    from collections import deque
    from custom_components.padspan_ha.bluetooth_live import DATA_KEY
    samples = {"aa:bb:cc:dd:ee:ff": {
        "scanner_a": deque([(now, -60.0)] * 5),
        "scanner_b": deque([(now, -70.0)] * 5),
    }}
    h.data[DOMAIN][DATA_KEY] = SimpleNamespace(_rssi_samples=samples)


def test_live_position_is_the_vacuums_own_coordinates_in_metres():
    h = _hass()
    vs = _linked(h, walker=False)
    vs.async_read_payload = AsyncMock(return_value={"vacuum_position": {"x": 5000, "y": 2500, "a": 0}})
    _run(vs.async_tick())
    live = vi.live_position(h)
    assert (live["x_m"], live["y_m"]) == (6.0, 4.5)          # 5 m, 2.5 m from the frame at (1, 2)
    assert live["floor_id"] == "main" and vs.pending_list() == []


def test_walker_fills_the_review_pile_and_never_calibration():
    from custom_components.padspan_ha.bluetooth_live import _now
    cal = SimpleNamespace(async_add_point=AsyncMock(return_value={"id": "cp_1"}))
    h = _hass(**{DATA_CALIBRATION: cal})
    vs = _linked(h)
    _ble(h, _now())
    vs.async_read_payload = AsyncMock(return_value={"vacuum_position": {"x": 5000, "y": 2500}})
    for _ in range(4):                                        # standing still on one spot
        _run(vs.async_tick())
    pend = vs.pending_list()
    assert len(pend) == 1                                      # one spot, one candidate
    assert pend[0]["x_m"] == 6.0 and len(pend[0]["scanner_readings"]) == 2
    cal.async_add_point.assert_not_called()                    # NOTHING reaches calibration by itself

    conn = _call(wsv.ws_vacuum_cal_pending_list, h)
    assert [p["id"] for p in conn.result["pending"]] == [pend[0]["id"]]
    conn = _call(wsv.ws_vacuum_cal_pending_accept, h, point_id=pend[0]["id"])
    assert conn.error is None
    cal.async_add_point.assert_awaited_once()
    sent = cal.async_add_point.await_args.args[0]
    assert (sent["x_m"], sent["y_m"], sent["floor_id"]) == (6.0, 4.5, "main")
    assert vs.pending_list() == []


def test_a_moving_robot_or_a_rejected_point_adds_nothing():
    from custom_components.padspan_ha.bluetooth_live import _now
    cal = SimpleNamespace(async_add_point=AsyncMock())
    h = _hass(**{DATA_CALIBRATION: cal})
    vs = _linked(h)
    _ble(h, _now())
    spots = iter([{"vacuum_position": {"x": 1000 * i, "y": 1000}} for i in range(5)])
    vs.async_read_payload = AsyncMock(side_effect=lambda lk: next(spots))
    for _ in range(5):
        _run(vs.async_tick())
    assert vs.pending_list() == []                             # never still: no candidate

    vs.data["pending"] = [{"id": "vp_x", "x_m": 1, "y_m": 1, "floor_id": "main"}]
    conn = _call(wsv.ws_vacuum_cal_pending_reject, h, point_id="vp_x")
    assert conn.result["rejected"] == 1 and vs.pending_list() == []
    cal.async_add_point.assert_not_called()


def test_walker_needs_its_own_switch_and_a_tag():
    from custom_components.padspan_ha.bluetooth_live import _now
    h = _hass()
    vs = _linked(h, walker=False)
    _ble(h, _now())
    vs.async_read_payload = AsyncMock(return_value={"vacuum_position": {"x": 5000, "y": 2500}})
    for _ in range(3):
        _run(vs.async_tick())
    assert vs.pending_list() == []


# ── off by default: nothing changes until the user turns it on ──────────────

def test_defaults_are_off_and_read_nothing():
    h = _hass()
    vs = _vstore(h)
    assert vs.data == {"link": None, "walker": {"enabled": False, "tag": ""}, "pending": [],
                       "robot": {"url": ""}, "runs": [], "wifi": {"readings": [], "robot_ip": ""}, "furnish": {},
                       "fleet": []}       # robot 1's list of the robots added after it (robot_fleet.py): none
    assert vs.link_on() is False
    vs.start()                                                 # no link on: no timer at all
    assert vs._unsub is None
    vs.async_read_payload = AsyncMock()
    _run(vs.async_tick())
    vs.async_read_payload.assert_not_called()
    assert vi.live_position(h) is None
    assert vi.live_position(_hass()) is None                  # no store loaded at all


def test_a_link_that_is_turned_off_stops_the_live_position():
    h = _hass()
    vs = _linked(h, walker=False)
    vs.async_read_payload = AsyncMock(return_value={"vacuum_position": {"x": 5000, "y": 2500}})
    _run(vs.async_tick())
    assert vi.live_position(h)
    vs.data["link"]["enabled"] = False
    assert vi.live_position(h) is None


def test_link_cannot_be_turned_on_without_an_import():
    h = _hass()
    _vstore(h)
    conn = _call(wsv.ws_vacuum_link_set, h, enabled=True)
    assert conn.error[0] == "no_link"


def test_snapshot_only_carries_the_vacuum_when_linked():
    src = (CC / "snapshot_builder.py").read_text(encoding="utf-8")
    block = src[src.index("from .vacuum_import import live_position"):]
    block = block[:block.index("connection.send_result")]
    assert 'if _vac:\n            snap["vacuum"] = _vac' in block
    assert src.count('snap["vacuum"]') == 1


def test_every_vacuum_command_is_admin_only():
    src = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    cmds = re.findall(r'"type": "padspan_ha/([a-z_]+)"', src)
    assert len(cmds) == len(wsv.HANDLERS) == 20                            # 2026-12-14: vacuum_robot_start_mode_set
    for chunk in src.split("@websocket_api.websocket_command(")[1:]:
        head = chunk[:chunk.index("async def")]
        assert "@websocket_api.require_admin" in head


def test_calibration_is_only_ever_written_by_the_accept_handler():
    for name in ("vacuum_import.py", "ws_vacuum.py"):
        src = (CC / name).read_text(encoding="utf-8")
        calls = [m.start() for m in re.finditer(r"\.async_add_point\(", src)]
        if name == "vacuum_import.py":
            assert calls == []
        else:
            assert len(calls) == 1
            assert src.rfind("async def ", 0, calls[0]) == src.index("async def ws_vacuum_cal_pending_accept")
        for forbidden in ("async_delete_point", "async_clear", "async_remap_from_metres", "async_prune"):
            assert forbidden not in src


# ── the panel ───────────────────────────────────────────────────────────────

_WWW = CC / "www" / "padspan-ha"


def test_marker_in_the_3d_house_only_with_a_linked_vacuum():
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    res = subprocess.run([node, str(Path(__file__).parent / "js" / "vacuum_marker.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, res.stderr[-2000:]
    out = json.loads(lines[-1])
    assert out["cases"] and all(out["cases"].values()), out["failures"]


def test_import_block_sits_beside_the_sh3d_import_and_is_closed_by_default():
    maps = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    sh3d = maps.index('"📐 Import floorplan (.sh3d)"')
    hook = maps.index("VACUUM.vacuumImportBlock(ctx, floorId")
    assert 0 < hook - sh3d < 3000
    assert ".catch(err => { console.warn(\"PadSpan: vacuum_import failed to load\"" in maps
    js = (_WWW / "views" / "vacuum_import.js").read_text(encoding="utf-8")
    assert "open: false" in js and "if (!st.open) return wrap;" in js
    # Nothing is read from the backend until the block is opened.
    head = js[js.index("export function vacuumImportBlock"):js.index("if (!st.open) return wrap;")]
    assert "wsCall" not in head.replace("refresh(ctx)", "")
    # The panel never writes calibration itself: only the accept command does.
    assert "calibration_save_point" not in js and "padspan_ha/vacuum_cal_pending_accept" in js


# ── review fixes: bounded runs, off the event loop, an empty floor, the gate ──

def test_runs_that_expand_past_the_cap_are_refused_before_allocating():
    with pytest.raises(vi.VacuumImportError, match="too large"):
        vi._decompress([0, 0, 10 ** 12])                       # one absurd run
    runs = []
    for y in range(60):
        runs += [0, y, 100_000]                                 # each run fine, 6 M together
    with pytest.raises(vi.VacuumImportError, match="too large"):
        vi._decompress(runs)
    vmap = {"__class": "ValetudoMap", "pixelSize": 5, "layers": [
        {"type": "floor", "compressedPixels": [0, y, 100_000]} for y in range(60)]}
    with pytest.raises(vi.VacuumImportError, match="too large"):
        vi.parse_valetudo(vmap)                                 # the cap is for all layers together
    assert vi._decompress([2, 3, 2]) == [(2, 3), (3, 3)]       # a real run is unchanged


def test_map_parsing_runs_off_the_event_loop():
    src = (CC / "vacuum_import.py").read_text(encoding="utf-8")
    read = src[src.index("async def async_read_payload"):src.index("async def async_tick")]
    assert "await self.hass.async_add_executor_job(extract_valetudo_json, png)" in read
    fetch = src[src.index("async def fetch_url_json"):src.index("def valetudo_map_url")]
    assert "await hass.async_add_executor_job(_json_answer, raw)" in fetch
    assert "json.loads" not in fetch[:fetch.index("def _json_answer")]
    ws = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    assert "json.loads(" not in ws.replace("async_add_executor_job(json.loads, text)", "")
    for fn in ("parse_valetudo", "extract_valetudo_json", "parse_calibrated_camera"):
        assert f"{fn}(" not in ws.replace(f"async_add_executor_job(vi.{fn},", "")


def _preview(h):
    conn = _call(wsv.ws_vacuum_import_preview, h, json_text=FIXTURE.read_text(encoding="utf-8"))
    assert conn.error is None


class _FabricData(_Fabric):
    def __init__(self, floors):
        super().__init__()
        self.data = {"floors": floors}


@pytest.mark.parametrize("ms,fab", [
    (_Maps([{"id": "old", "floor_id": "main"}]), _Fabric()),
    (_Maps([{"id": "old"}]), _Fabric()),                                    # no floor_id: the default floor
    (_Maps(), _FabricData({"main": {"rooms": {"Hall": {"type": "poly"}}}})),
], ids=["a-map-there", "a-legacy-map", "a-room-there"])
def test_rooms_and_the_link_only_on_an_empty_floor(ms, fab):
    h = _hass(**{DATA_MAPS: ms, DATA_MODEL: _Model(), DATA_FABRIC: fab})
    vs = _vstore(h)
    _preview(h)
    vs.preview["read"] = {"read": "url", "ref": "http://robot", "format": "valetudo"}
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main")
    assert conn.error[0] == "floor_not_empty" and "picture only" in conn.error[1]
    assert ms.added == [] and fab.calls == [] and vs.data["link"] is None   # nothing written
    # The picture alone still comes in, to line up by hand — with no rooms and no link.
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", include_rooms=False)
    assert conn.error is None and [m["id"] for m in ms.added] == ["new0"]
    assert fab.calls == [] and conn.result["linkable"] is False and vs.data["link"] is None


def test_an_empty_floor_gets_its_rooms_and_link():
    ms, fab = _Maps([{"id": "old", "floor_id": "upstairs"}]), _FabricData({"upstairs": {"rooms": {"Bed": {}}}})
    h = _hass(**{DATA_MAPS: ms, DATA_MODEL: _Model(), DATA_FABRIC: fab})
    vs = _vstore(h)
    _preview(h)
    vs.preview["read"] = {"read": "url", "ref": "http://robot", "format": "valetudo"}
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main")
    assert conn.error is None and conn.result["rooms_added"] and conn.result["linkable"] is True
    assert vs.data["link"]["floor_id"] == "main" and vs.data["link"]["enabled"] is False


def test_the_import_row_is_off_by_default_and_admin_only():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["vacuum_import_enabled"] is False
    maps = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    assert ("const vacuumOn = ctx.state.settings?.vacuum_import_enabled === true"
            " || !!ctx.state.live?.snapshot?.vacuum;\n"
            "    if (VACUUM && vacuumOn && ctx.hass?.user?.is_admin === true) {\n"
            "      const _vacOk = _vacuumAllowed(ctx.state.settings);\n") in maps
    assert "      card.appendChild(VACUUM.vacuumImportBlock(ctx, floorId, _vacOk ? null : { needs: _vacuumNeeds() }));" in maps
    assert maps.count("VACUUM.vacuumImportBlock(") == 1
    settings = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    assert 'key: "vacuum_import_enabled"' in settings
    # Nothing new in the usage report.
    assert "vacuum_import_enabled" not in (CC / "telemetry.py").read_text(encoding="utf-8")


def test_a_link_already_on_keeps_reading_whatever_the_setting():
    # The setting only hides the import row: the store, its timer and the
    # live snapshot never look at it.
    for name in ("vacuum_import.py", "ws_vacuum.py", "snapshot_builder.py", "__init__.py"):
        assert "vacuum_import_enabled" not in (CC / name).read_text(encoding="utf-8")


# ── a camera's attributes as Home Assistant holds them: objects, not dicts ──
# In Home Assistant a state's attributes are the integration's own objects (Dreame's and XCME's Point,
# RoborockCustomMap's Room); only its JSON makes dicts of them. Read through dict(st.attributes), the robot,
# its dock and XCME's and RoborockCustomMap's rooms were lost. The fakes copy each integration's classes
# (tests/robot_fakes.py); the dict-fed tests above stay as they were.

def _p10_state():
    return rf.FakeState("camera.robot", "idle", rf.dreame_map_attrs())


def test_a_dreame_cameras_robot_was_lost_through_dict_and_is_read_through_plain_attrs():
    st = _p10_state()
    assert vi.robot_spot("attrs", dict(st.attributes)) is None        # the bug: _xy() reads dicts only
    d, objs = vi.plain_attrs(st.attributes)
    assert objs is True
    assert vi.robot_spot("attrs", d) == {"x": 1190, "y": 698, "a": 87}
    assert d["updated_at"] == datetime.fromtimestamp(1796040000.0).isoformat()   # a datetime: ISO, as HA's JSON
    assert d["rooms"]["1"]["name"] == "Living Room"                    # keys as Home Assistant's JSON writes them


def test_importing_a_dreame_camera_brings_its_robot_and_dock_in_metres():
    st, png = _p10_state(), _blank_png(800, 800)
    before = vi.parse_calibrated_camera(dict(st.attributes), png)
    assert before["robot"] is None and before["dock"] is None
    c = vi.parse_calibrated_camera(vi.plain_attrs(st.attributes)[0], png)
    assert c["m_per_px"] == pytest.approx(0.0125)                     # the P10: 12.5 mm a pixel, Y up
    # (1190, 698) mm → picture (426 + 0.08·1190, 697 − 0.08·698) px; the dock (−120, 40) the same way.
    assert (c["robot"]["x_m"], c["robot"]["y_m"]) == pytest.approx((521.2 * 0.0125, 641.16 * 0.0125), abs=1e-3)
    assert (c["dock"]["x_m"], c["dock"]["y_m"]) == pytest.approx((416.4 * 0.0125, 693.8 * 0.0125), abs=1e-3)
    assert [r["name"] for r in c["rooms"]] == ["Living Room", "Kitchen"]
    # The import preview reads the camera the same way.
    h = _hass()
    h.states = SimpleNamespace(get=lambda eid: st if eid == "camera.robot" else None)
    vs = _vstore(h)
    orig = vi.camera_image
    vi.camera_image = AsyncMock(return_value=png)
    try:
        conn = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot")
    finally:
        vi.camera_image = orig
    assert conn.error is None and conn.result["source"] == "calibration_points"
    assert conn.result["robot"] == c["robot"] and conn.result["dock"] == c["dock"]
    assert vs.preview["read"] == {"read": "camera_attrs", "ref": "camera.robot", "format": "attrs"}


def test_the_live_tick_reads_a_dreame_camera_and_counts_the_bug_and_the_fix_once_a_day(monkeypatch):
    from custom_components.padspan_ha import telemetry as T
    bumps: list = []
    monkeypatch.setattr(T, "bump", lambda hass, event, n=1: bumps.append(event) or True)
    monkeypatch.setattr(vi, "_counted_on", {})
    h = _hass()
    st = _p10_state()
    h.states = SimpleNamespace(get=lambda eid: st if eid == "camera.robot" else None)
    vs = _linked(h, walker=False)                     # read camera_attrs from camera.robot, no AsyncMock
    _run(vs.async_tick())
    live = vi.live_position(h)
    assert (live["x_m"], live["y_m"], live["angle"]) == (2.19, 2.698, 87.0)   # 1.19 m, 0.698 m from (1, 2)
    _run(vs.async_tick())
    assert [b for b in bumps if b.startswith("robot_drv:")] == ["robot_drv:attrs_objects", "robot_drv:attrs_pose_ok"]


def test_a_camera_with_plain_attributes_counts_no_objects(monkeypatch):
    from custom_components.padspan_ha import telemetry as T
    bumps: list = []
    monkeypatch.setattr(T, "bump", lambda hass, event, n=1: bumps.append(event) or True)
    monkeypatch.setattr(vi, "_counted_on", {})
    h = _hass()
    # Dicts already, as from a camera that worked before, beside Home Assistant's own camera attributes (an object on
    # every camera: supported_features) and a datetime: nothing PadSpan reads needed making plain.
    st = rf.FakeState("camera.robot", "idle", {**_xcme_attrs(), "updated_at": datetime(2026, 11, 27, 9, 40)},
                      supported_features=rf.CameraEntityFeature.ON_OFF)
    assert isinstance(st.attributes["supported_features"], rf.CameraEntityFeature)
    h.states = SimpleNamespace(get=lambda eid: st if eid == "camera.robot" else None)
    vs = _linked(h, walker=False)
    _run(vs.async_tick())
    assert vi.live_position(h) and [b for b in bumps if b.startswith("robot_drv:")] == ["robot_drv:attrs_pose_ok"]
    # Unavailable, Home Assistant leaves the integration's attributes out: no spot, nothing counted.
    bumps.clear()
    monkeypatch.setattr(vi, "_counted_on", {})
    h.states = SimpleNamespace(get=lambda eid: rf.FakeState(eid, "unavailable", rf.dreame_map_attrs()))
    assert vi.robot_spot("attrs", _run(vs.async_read_payload(vs.data["link"]))) is None
    assert [b for b in bumps if b.startswith("robot_drv:")] == []


def test_only_what_padspan_reads_says_a_camera_needed_making_plain():
    attrs = rf.FakeState("camera.robot", "idle", {**_xcme_attrs(), "updated_at": datetime(2026, 11, 27)}).attributes
    d, objs = vi.plain_attrs(attrs)
    assert objs is False and d["supported_features"] == 0 and d["updated_at"] == "2026-11-27T00:00:00"
    for key, obj in (("vacuum_position", rf.DreamePoint(1, 2, 3)), ("charger_position", rf.DreamePoint(4, 5)),
                     ("charger", rf.XcmePoint(6, 7)), ("rooms", {16: rf.XcmeRoom(16, 0, 0, 1, 1)}),
                     ("calibration_points", tuple(attrs["calibration_points"]))):
        assert vi.plain_attrs({**attrs, key: obj})[1] is True, key


def _xcme_objects():
    # XCME's camera attributes as its camera.py:233-271 leaves them: Points, and Rooms keyed by number.
    return {
        "calibration_points": _xcme_attrs()["calibration_points"],
        "rooms": {16: rf.XcmeRoom(16, 25500, 25500, 29500, 28500),
                  17: rf.XcmeRoom(17, 29500, 25500, 32500, 28500, name="Kitchen", pos_x=31000, pos_y=27000)},
        "vacuum_position": rf.XcmePoint(26500, 26500, 90),
        "charger": rf.XcmePoint(25600, 25600),
    }


def test_xcme_rooms_robot_and_dock_come_in_from_its_objects():
    st, png = rf.FakeState("camera.xiaomi_map", "idle", _xcme_objects()), _blank_png(300, 500)
    before = vi.parse_calibrated_camera(dict(st.attributes), png)
    assert before["rooms"] == [] and before["robot"] is None and before["dock"] is None
    c = vi.parse_calibrated_camera(vi.plain_attrs(st.attributes)[0], png)
    assert [r["name"] for r in c["rooms"]] == ["Room 16", "Kitchen"]   # an unnamed room keeps its number
    kitchen = _bbox(c["rooms"][1]["points_m"])
    assert (round(kitchen[2] - kitchen[0], 3), round(kitchen[3] - kitchen[1], 3)) == (3.0, 3.0)
    # The same candidate as the dict-fed one for what both hold.
    want = vi.parse_calibrated_camera(_xcme_attrs(), png)
    assert c["rooms"][0] == want["rooms"][0] and c["robot"] == want["robot"] and c["dock"] == want["dock"]


def test_roborock_custom_map_rooms_named_unknown_get_their_number():
    # The parse rule. RoborockCustomMap's map is an image.* entity (rcm/image.py:114-141), read by the preview below.
    attrs = {"calibration_points": _xcme_attrs()["calibration_points"],
             "rooms": {16: rf.ParserRoom(25500, 25500, 29500, 28500, number=16, name="Unknown"),
                       17: rf.ParserRoom(29500, 25500, 32500, 28500, number=17, name="Unknown")},
             "zones": []}
    st = rf.FakeState("image.roborock_map", "2026-11-27T09:40:00+00:00", attrs)
    assert vi.parse_calibrated_camera(dict(st.attributes), _blank_png(300, 500))["rooms"] == []
    c = vi.parse_calibrated_camera(vi.plain_attrs(st.attributes)[0], _blank_png(300, 500))
    assert [r["name"] for r in c["rooms"]] == ["Room 16", "Room 17"]  # two no longer collide as "Unknown"


# ── Roborock Custom Map's map: an image.* entity, read through Home Assistant's image component ──
# Its attributes (rcm/image.py:421-482): calibration_points (vacuum_map_parser_base MapData.calibration: three
# vacuum↔picture pairs, millimetres), rooms ({number: Room}, named from the robot's room list or "Unknown") and zones.
# No vacuum_position and no charger: a map picture only, never the robot's place.

def _rcm_state(eid: str = "image.roborock_s7_downstairs_custom"):
    return rf.FakeState(eid, "2026-12-06T09:40:00+00:00", {
        "calibration_points": _xcme_attrs()["calibration_points"],
        "rooms": {16: rf.ParserRoom(25500, 25500, 29500, 28500, number=16, name="Kitchen"),
                  17: rf.ParserRoom(29500, 25500, 32500, 28500, number=17, name="Unknown")},
        "zones": []})


def _ha_module(monkeypatch, name: str, **attrs):
    """A Home Assistant component module as the import finds it, holding only what is given (a name it lacks is an
    ImportError, as on an older Home Assistant)."""
    import sys
    from types import ModuleType
    mod = ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    monkeypatch.setitem(sys.modules, name, mod)
    return mod


def test_an_image_entity_is_read_through_the_image_component_and_a_camera_as_before(monkeypatch):
    png = _blank_png(300, 500)
    got = []

    async def image_get(hass, entity_id, timeout=10):
        got.append(("image", entity_id, timeout))
        return SimpleNamespace(content_type="image/png", content=png)

    async def camera_get(hass, entity_id, timeout=10):
        got.append(("camera", entity_id, timeout))
        return SimpleNamespace(content_type="image/png", content=b"camera")

    _ha_module(monkeypatch, "homeassistant.components.image", async_get_image=image_get)
    _ha_module(monkeypatch, "homeassistant.components.camera", async_get_image=camera_get)
    h = _hass()
    assert _run(vi.camera_image(h, "image.roborock_s7_downstairs_custom")) == png
    assert _run(vi.camera_image(h, "camera.robot_map")) == b"camera"
    assert got == [("image", "image.roborock_s7_downstairs_custom", 15), ("camera", "camera.robot_map", 15)]


def test_an_image_entity_on_a_home_assistant_without_the_image_helper_is_read_from_the_entity(monkeypatch):
    # Before Home Assistant 2025.10 the image component has no async_get_image: the entity's own async_image, as
    # that helper calls it. PadSpan runs from 2024.8 (hacs.json).
    _ha_module(monkeypatch, "homeassistant.components.image")
    png = _blank_png(4, 4)
    ent = SimpleNamespace(async_image=AsyncMock(return_value=png))
    h = _hass()
    h.data["image"] = SimpleNamespace(get_entity=lambda eid: ent if eid == "image.rr_custom" else None)
    assert _run(vi.camera_image(h, "image.rr_custom")) == png
    with pytest.raises(vi.VacuumImportError):
        _run(vi.camera_image(h, "image.gone"))
    ent.async_image = AsyncMock(return_value=None)
    with pytest.raises(vi.VacuumImportError):
        _run(vi.camera_image(h, "image.rr_custom"))


def test_importing_roborock_custom_maps_image_gives_its_rooms_and_a_link_read_from_its_attributes(monkeypatch):
    png, st = _blank_png(300, 500), _rcm_state()

    async def image_get(hass, entity_id, timeout=10):
        assert entity_id == st.entity_id
        return SimpleNamespace(content_type="image/png", content=png)

    _ha_module(monkeypatch, "homeassistant.components.image", async_get_image=image_get)
    h = _hass()
    h.states = SimpleNamespace(get=lambda eid: st if eid == st.entity_id else None)
    vs = _vstore(h)
    conn = _call(wsv.ws_vacuum_import_preview, h, entity_id=st.entity_id)
    assert conn.error is None and conn.result["source"] == "calibration_points"
    assert conn.result["m_per_px"] == pytest.approx(0.05)                 # millimetres, as XCME's Roborock
    assert [r["name"] for r in conn.result["rooms"]] == ["Kitchen", "Room 17"]
    assert conn.result["robot"] is None and conn.result["dock"] is None   # a picture only: no place, no dock
    assert vs.preview["read"] == {"read": "camera_attrs", "ref": st.entity_id, "format": "attrs"}
    assert vs.preview["robot_rooms"] == {"16": [27500.0, 27000.0], "17": [31000.0, 27000.0]}
    # The link reads it again the same way (vacuum_run.frame_moved, Furnish).
    cand, attrs = _run(vi.read_link_map(h, vs.preview["read"]))
    assert [r["name"] for r in cand["rooms"]] == ["Kitchen", "Room 17"] and "calibration_points" in attrs
    # Any other domain is still refused before anything is read.
    conn = _call(wsv.ws_vacuum_import_preview, h, entity_id="sensor.roborock_map")
    assert conn.error[0] == "invalid"


class _Mode(IntEnum):
    CRUISE = 3


@dataclass
class _Spot:
    x: int
    y: int


class _Broken:
    def as_dict(self):
        raise ValueError("no")


class _Touchy(rf.DreamePoint):
    def __eq__(self, other):
        raise AssertionError("plain compared an object")


def test_plain_is_what_home_assistants_json_carries_and_never_raises():
    assert vi.plain(datetime(2026, 11, 27, 9, 40)) == "2026-11-27T09:40:00"
    out = vi.plain({3, 1})
    assert isinstance(out, list) and sorted(out) == [1, 3]
    assert vi.plain((1, 2)) == [1, 2]
    assert vi.plain(float("nan")) is None and vi.plain(float("inf")) is None and vi.plain(0.5) == 0.5
    assert vi.plain(_Mode.CRUISE) == 3 and type(vi.plain(_Mode.CRUISE)) is int
    assert vi.plain(_Broken()) is None                               # as_dict raised
    assert vi.plain(object()) is None and vi.plain(b"\x00") is None  # unknown: None, never str(v)
    assert vi.plain(_Spot(1, 2)) == {"x": 1, "y": 2} and vi.plain(_Spot) is None
    # A dataclass as orjson writes it, field by field (None kept), not through its own as_dict.
    assert vi.plain(rf.ParserRoom(1, 2, 3, 4, number=5)) == {"x0": 1, "y0": 2, "x1": 3, "y1": 4, "number": 5,
                                                             "name": None, "pos_x": None, "pos_y": None}
    deep = "leaf"
    for _ in range(14):
        deep = {"k": deep}
    out = vi.plain(deep)
    for _ in range(12):
        out = out["k"]
    assert out == {"k": None}                                         # past depth 12: None
    ok = 5
    for _ in range(12):
        ok = {"k": ok}
    assert vi.plain(ok) == ok
    plain = _xcme_attrs()
    assert vi.plain(plain) == plain and vi.plain_attrs(plain) == (plain, False)
    assert vi.plain_attrs(None) == ({}, False) and vi.plain_attrs("x") == ({}, False)
    # Never compared or hashed: Dreame's own Point raises when compared with a dict.
    with pytest.raises(AttributeError):
        rf.DreamePoint(1, 2) == {"x": 1, "y": 2}                      # noqa: B015
    assert vi.plain({"vacuum_position": _Touchy(1, 2, 3), "path": [_Touchy(4, 5)]}) == {
        "vacuum_position": {"x": 1, "y": 2, "a": 3}, "path": [{"x": 4, "y": 5}]}


def test_the_report_counts_robot_drivers_in_closed_words():
    from custom_components.padspan_ha import telemetry as T
    assert T.event_allowed("robot_drv:attrs_objects") and T.event_allowed("robot_drv:attrs_pose_ok")
    assert not T.event_allowed("robot_drv:camera.p10_map") and not T.event_allowed("robot_drv:")


# A robot_drv word counted with a literal: robot_count / robot_count_daily, or a driver's count / count_daily.
_ROBOT_COUNT_SITE = re.compile(r'\b(?:robot_count(?:_daily)?\([^,()]*,|(?:self|drv)\.count(?:_daily)?\()\s*"([a-z0-9_]+)"')


def test_every_robot_driver_word_has_a_literal_call_site_and_nothing_else_is_counted():
    from custom_components.padspan_ha import telemetry as T
    found: set = set()
    for path in sorted(CC.glob("*.py")):
        found |= set(_ROBOT_COUNT_SITE.findall(path.read_text(encoding="utf-8")))
    assert found == set(T.ROBOT_DRIVER_WORDS)
    assert len(set(T.ROBOT_DRIVER_WORDS)) == len(T.ROBOT_DRIVER_WORDS)
    src = (CC / "vacuum_import.py").read_text(encoding="utf-8")
    read = src[src.index("async def async_read_payload"):src.index("async def async_tick")]
    tick = src[src.index("async def async_tick"):src.index("# The walker")]
    assert 'robot_count_daily(self.hass, "attrs_objects")' in read
    assert 'robot_count_daily(self.hass, "attrs_pose_ok")' in tick


def test_a_daily_word_waits_for_the_report_to_be_on(monkeypatch):
    """The real-HA check: the day was marked before the bump, so with the report off at the day's first tick (or
    switched on later that day) the word never counted that day. It is marked only once it counted."""
    from custom_components.padspan_ha import telemetry
    monkeypatch.setattr(vi, "_counted_on", {})
    on = {"v": False}
    got = []

    def _bump(h, name, *a, **k):
        if on["v"]:
            got.append(name)
        return on["v"]
    monkeypatch.setattr(telemetry, "bump", _bump)
    vi.robot_count_daily(None, "attrs_pose_ok")          # report off: nothing counted, the day not taken
    on["v"] = True
    vi.robot_count_daily(None, "attrs_pose_ok")          # switched on later that day: counts now
    vi.robot_count_daily(None, "attrs_pose_ok")          # and only once
    assert got == ["robot_drv:attrs_pose_ok"]


# ── the tag on the robot (2026-11-29, the owner's P10 set up through the panel) ──

@pytest.mark.parametrize(("typed", "kept"), [
    ("aa:00:00:00:00:51", "AA:00:00:00:00:51"),
    ("  AA-00-00-00-00-51 ", "AA:00:00:00:00:51"),
    ("ble:AA:00:00:00:00:52", "AA:00:00:00:00:52"),                       # PadSpan's own name for a device
    ("ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:10001:12345:AA:00:00:00:00:51", "AA:00:00:00:00:51"),
    ("", ""), ("   ", ""),                                                  # no tag
])
def test_the_tag_is_kept_as_the_address_its_readings_are_kept_under(typed, kept):
    assert wsv.tag_address(typed) == kept


@pytest.mark.parametrize("typed", ["ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:10001:12345", "Robovac", "AA", "AA:00:00:00:00"])
def test_a_tag_with_no_address_in_it_is_refused_and_nothing_is_kept(typed):
    """It was kept, cut to 40 characters, and never heard: the card said only "not heard"."""
    h = _hass()
    vs = _vstore(h)
    vs.data["walker"] = {"enabled": False, "tag": "AA:00:00:00:00:51"}
    conn = _call(wsv.ws_vacuum_link_set, h, walker_tag=typed)
    assert conn.error and conn.error[0] == "bad_tag" and conn.result is None
    assert vs.data["walker"]["tag"] == "AA:00:00:00:00:51"
    vs.store.async_save.assert_not_called()


def test_a_tag_kept_before_with_no_address_still_lets_the_walker_be_turned_off():
    """Mapping's checkbox sends the tag box with the toggle: a cut iBeacon name kept before 2026-11-29 stays and the
    walker goes off; turning it on, or typing something new without an address, is refused as before."""
    cut = "IBEACON:FDA50693-A4E2-4FB1-AFCF-C6EB0764"
    h = _hass()
    vs = _vstore(h)
    vs.data["walker"] = {"enabled": True, "tag": cut}
    conn = _call(wsv.ws_vacuum_link_set, h, walker_enabled=False, walker_tag=cut.lower())
    assert conn.error is None and vs.data["walker"] == {"enabled": False, "tag": cut}
    assert _call(wsv.ws_vacuum_link_set, h, walker_enabled=True, walker_tag=cut).error[0] == "bad_tag"
    assert _call(wsv.ws_vacuum_link_set, h, walker_enabled=False, walker_tag="Robovac").error[0] == "bad_tag"
    assert vs.data["walker"] == {"enabled": False, "tag": cut}


@pytest.mark.parametrize(("kept", "now"), [
    ("BLE:AA:00:00:00:00:52", "AA:00:00:00:00:52"),                      # typed as PadSpan's own name before
    ("aa-00-00-00-00-51", "AA:00:00:00:00:51"),
    ("IBEACON:FDA50693-A4E2-4FB1-AFCF-C6EB0764", "IBEACON:FDA50693-A4E2-4FB1-AFCF-C6EB0764"),   # no address: as it was
    ("", ""),
])
def test_a_tag_kept_as_typed_is_read_back_as_its_address(kept, now):
    h = _hass()
    vs = _vstore(h)
    vs.auth_store = SimpleNamespace(async_load=AsyncMock(return_value=None))
    vs.store.async_load = AsyncMock(return_value={"walker": {"enabled": True, "tag": kept}})
    _run(vs.async_load())
    assert vs.data["walker"] == {"enabled": True, "tag": now}


def test_padspans_own_device_name_for_the_tag_is_kept_as_its_address():
    h = _hass()
    vs = _vstore(h)
    conn = _call(wsv.ws_vacuum_link_set, h, walker_tag="ibeacon:fda50693-a4e2-4fb1-afcf-c6eb07647825:10001:12345:AA:00:00:00:00:51")
    assert conn.error is None and vs.data["walker"]["tag"] == "AA:00:00:00:00:51"
    # The card has words for the refusal (robovac_card.js REFUSED, group aboard2).
    card = (CC / "www" / "padspan-ha" / "views" / "robovac_card.js").read_text(encoding="utf-8")
    assert "  bad_tag: () => t(\"That is not the tag's Bluetooth address." in card
