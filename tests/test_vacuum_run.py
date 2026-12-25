"""Room location runs with the robot vacuum (vacuum_run.py, ws_vacuum.py's robot and run commands).

2026-11-24, the owner: the robot as an optional room-location tool, its points
"Added, with undo". What matters most here: calibration is backed up before a
run moves the robot, a run's points are exactly the ones undo takes away (the
owner's own points never), nothing is added where the tag was heard too
little, and the robot is sent home whatever way the run ends.

The robot is a fake Valetudo: vacuum_run.robot_call stubbed by a small class
that answers the four REST paths the way Valetudo 2026.10.0 does (and, for
robot_call itself, a real aiohttp server on this machine).
"""

from __future__ import annotations

import asyncio
import base64
import math
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import CALIBRATION_STORE_KEY, DATA_CALIBRATION, DOMAIN

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
PS = 5                                     # cm per map pixel


# ── a small house, drawn as Valetudo draws it ───────────────────────────────

def _rect(x0, y0, x1, y1):
    out = []
    for y in range(y0, y1 + 1):
        out += [x0, y, x1 - x0 + 1]
    return out


def _house() -> dict:
    """Two 4 x 4 m rooms side by side with a door between them, a 1.2 x 1.0 m
    pantry and a closet too small for any spot, walls round all of them."""
    walls = []
    for x0, y0, x1, y1 in ((0, 0, 161, 0), (0, 81, 161, 81), (0, 0, 0, 102), (161, 0, 161, 81),
                           (80, 0, 80, 34), (80, 46, 80, 81),                 # the wall between, its door 35-45
                           (0, 91, 11, 91), (11, 81, 11, 91),                 # the closet
                           (19, 81, 19, 102), (44, 81, 44, 102), (19, 102, 44, 102)):   # the pantry
        walls += _rect(x0, y0, x1, y1)
    seg = lambda sid, name, r: {"type": "segment", "metaData": {"segmentId": sid, "name": name}, "compressedPixels": _rect(*r)}
    return {
        "__class": "ValetudoMap", "pixelSize": PS,
        "layers": [
            {"type": "wall", "compressedPixels": walls},
            {"type": "floor", "compressedPixels": _rect(80, 35, 80, 45)},     # the doorway
            seg("1", "Kitchen", (1, 1, 79, 80)),
            seg("2", "Hall", (81, 1, 160, 80)),
            seg("3", "Closet", (1, 82, 10, 90)),
            seg("4", "Pantry", (20, 82, 43, 101)),
        ],
        "entities": [
            {"type": "charger_location", "points": [150 * PS, 70 * PS]},     # the dock, in the Hall's corner
            {"type": "robot_position", "points": [150 * PS, 70 * PS], "metaData": {"angle": 0}},
        ],
    }


def _segment_px(vmap, name):
    for lay in vmap["layers"]:
        if lay["type"] == "segment" and lay["metaData"]["name"] == name:
            return set(vi._layer_pixels(lay))
    raise AssertionError(name)


def _wall_px(vmap):
    return {p for lay in vmap["layers"] if lay["type"] == "wall" for p in vi._layer_pixels(lay)}


# ── planning ────────────────────────────────────────────────────────────────

def test_spots_are_inside_their_rooms_and_clear_of_every_wall():
    vmap = _house()
    plan = vr.plan_spots(vmap)
    walls = _wall_px(vmap)
    assert plan["spots"] and plan["rooms"] == ["Kitchen", "Hall", "Closet", "Pantry"]
    for s in plan["spots"]:
        px = (int(s["x"] // PS), int(s["y"] // PS))
        assert px in _segment_px(vmap, s["room"]), s
        near = min(math.hypot(px[0] - w[0], px[1] - w[1]) for w in walls) * PS / 100
        assert near > vr.WALL_CLEAR_M, (s, near)


def test_a_big_room_gets_a_grid_a_small_one_a_spot_a_closet_none():
    plan = vr.plan_spots(_house())
    by = {}
    for s in plan["spots"]:
        by.setdefault(s["room"], []).append(s)
    assert len(by["Kitchen"]) >= 4 and len(by["Hall"]) >= 4          # 4 x 4 m: a 1.5 m grid
    assert len(by["Pantry"]) == 1                                      # room for one spot, not two 1 m apart
    assert "Closet" not in by and plan["small"] == ["Closet"]
    for room in ("Kitchen", "Hall"):
        pts = by[room]
        gaps = [math.hypot(a["x"] - b["x"], a["y"] - b["y"]) / 100 for i, a in enumerate(pts) for b in pts[i + 1:]]
        assert min(gaps) == pytest.approx(vr.RUN_SPACING_M, abs=0.06)


def test_spots_go_room_by_room_from_the_dock_each_room_once():
    plan = vr.plan_spots(_house())
    rooms = [s["room"] for s in plan["spots"]]
    assert rooms[0] == "Hall"                                          # the dock is in the Hall
    seen = [r for i, r in enumerate(rooms) if i == 0 or rooms[i - 1] != r]
    assert len(seen) == len(set(seen))                                 # never back to a room it left
    hall = [s for s in plan["spots"] if s["room"] == "Hall"]
    dock = (150 * PS, 70 * PS)
    first = math.hypot(hall[0]["x"] - dock[0], hall[0]["y"] - dock[1])
    assert first == min(math.hypot(s["x"] - dock[0], s["y"] - dock[1]) for s in hall)


def test_one_room_only():
    plan = vr.plan_spots(_house(), "Kitchen")
    assert plan["spots"] and {s["room"] for s in plan["spots"]} == {"Kitchen"}


# ── a fake Valetudo and a house to run in ───────────────────────────────────

class _Valetudo:
    """Answers robot_call as Valetudo does. Docked until its first go-to; after a go-to the robot is half way
    (moving) on the next read and there (idle) from the one after."""

    def __init__(self, vmap=None, *, unreachable=(), status_error_at=None, auth_needed=False, wifi=None,
                 status_after=None, battery=87, fail_reads=(), map_fails=False):
        self.vmap = vmap or _house()
        self.pos = (150.0 * PS, 70.0 * PS)
        self.target = None
        self.reads = 0
        self.log: list = []
        self.unreachable = set(unreachable)           # go-to targets it never reaches
        self.status_error_at = status_error_at        # the go-to number after which it reports an error
        self.auth_needed = auth_needed
        self.gotos = 0
        self.wifi = wifi                              # None: no WifiConfigurationCapability (an error, as a robot without it)
        self.status_after = status_after              # (go-to number, status): from then on it says that status
        self.battery = battery                        # a number, or a callable(rob)
        self.fail_reads = set(fail_reads)             # attribute reads (counted from 1) that do not answer
        self.attr_reads = 0
        self.map_fails = map_fails                    # its map never arrives whole

    async def call(self, hass, base, method, path, body=None, auth=None):
        if self.auth_needed and not auth:
            raise vr.RobotError("auth", "The robovac asked for its Valetudo user name and password (HTTP 401)")
        self.log.append((method, path, body))
        if path == vr.GOTO_PATH:
            self.gotos += 1
            self.target, self.reads = (body["coordinates"]["x"], body["coordinates"]["y"]), 0
            return None
        if path == vr.CONTROL_PATH:
            if body == {"action": "home"}:            # back on its dock (the next run starts from there)
                self.target = None
            return None
        if path == vr.TIMERS_PATH:
            return getattr(self, "timers", {})
        if path == vr.STATS_PATH:                     # CurrentStatisticsCapability: [ValetudoDataPoint]
            return list(getattr(self, "stats", []))
        if path == vr.WIFI_PATH:
            if self.wifi is None:
                raise vr.RobotError("refused", "The robovac answered HTTP 404")
            return self.wifi(self) if callable(self.wifi) else self.wifi
        if path == vr.ATTRS_PATH:
            self.attr_reads += 1
            if self.attr_reads in self.fail_reads:
                raise vr.RobotError("unreachable", "The robovac did not answer (TimeoutError)")
            err = self.status_error_at is not None and self.gotos >= self.status_error_at
            # On its dock until its first go-to (a run starts only from there: the field rule, 2026-12-01).
            status = "error" if err else "moving" if self.target and self.reads < 2 else "idle" if self.target else "docked"
            if self.status_after and self.gotos >= self.status_after[0]:
                status = self.status_after[1]
            bat = self.battery(self) if callable(self.battery) else self.battery
            return [{"__class": "StatusStateAttribute", "value": status, "flag": "none",
                     **({"error": {"message": "Wheel stuck"}} if err else {})},
                    {"__class": "BatteryStateAttribute", "level": bat, "flag": "discharging"}]
        if path == vr.MAP_PATH:
            if self.map_fails:
                raise vr.RobotError("refused", "The robovac's answer is not JSON")
            if self.target and self.target not in self.unreachable:
                self.reads += 1
                tx, ty = self.target
                self.pos = ((self.pos[0] + tx) / 2, (self.pos[1] + ty) / 2) if self.reads == 1 else (tx, ty)
            m = dict(self.vmap)
            m["entities"] = [e for e in self.vmap["entities"] if e["type"] != "robot_position"] + [
                {"type": "robot_position", "points": list(self.pos), "metaData": {"angle": 90}}]
            return m
        raise AssertionError(path)

    def sent(self, path):
        return [b for _, p, b in self.log if p == path]


class _Cal:
    def __init__(self, points=None):
        self.points = [dict(p) for p in (points or [])]
        self.added = []
        self.made = len(self.points)                  # ids never reused, as calibration_store's random ones
        self.hass = None

    async def async_backup_first(self, note):
        """calibration_store's own: its slot, through ws_backup._auto_backup (each test's), refused without one."""
        from custom_components.padspan_ha.calibration_store import CalibrationStore
        return await CalibrationStore.async_backup_first(self, note)

    def _undo_backups(self):
        return set()

    def list_points(self):
        return list(self.points)

    async def async_add_point(self, point, auto_cap=None):
        self.made += 1
        p = {**point, "id": f"cp_{self.made}"}
        self.points.append(p)
        self.added.append(p)
        return p

    async def async_delete_points(self, ids):
        before = len(self.points)
        self.points = [p for p in self.points if p["id"] not in ids]
        return before - len(self.points)

    async def async_set_weights(self, weights):
        n = 0
        for p in self.points:
            if p["id"] in weights:
                p["weight"] = max(1e-3 if p.get("robot_spot") else 0.1, min(10.0, float(weights[p["id"]])))   # calibration_store's
                n += 1
        return n


OWNER_POINT = {"id": "cp_owner", "label": "Kitchen table", "x_m": 1.0, "y_m": 1.0}


def _held(run):
    """The run's stops an earlier version held for the owner's answer (2026-11-27 to 2026-12-15: "Ask at the end")."""
    return sum(1 for s in run.get("stops") or [] if s.get("held"))
RX4 = {"rx_a": (0.5, 0.5), "rx_b": (7.5, 0.5), "rx_c": (0.5, 3.5), "rx_d": (7.5, 3.5)}   # the house's corners, metres


def _riding(rob, rx=RX4, offset=0.0):
    """The tag riding the robot: -45 - 25 log10(d) from each receiver where the robot stands, 12 samples each.
    (Until 2026-11-27 the default was two receivers reading the same at every stop: a lying tag, as the tag
    watch now sees it.)"""
    x, y = rob.pos[0] / 100, rob.pos[1] / 100
    return [{"source": s, "rssi_samples": [round(-45 - 25 * math.log10(max(0.3, math.hypot(x - a, y - b))) + offset, 1)] * 12}
            for s, (a, b) in rx.items()]


@pytest.fixture
def fast(monkeypatch):
    # A spot gets 8 s here, not 0.2 (2026-12-15: a busy GitHub machine was slower than that and three spots were
    # skipped); the one test of a spot never reached sets its own.
    for k, v in (("POLL_S", 0.0), ("DWELL_S", 0.0), ("DWELL_MORE_S", 0.0), ("GOTO_TIMEOUT_S", 8.0)):
        monkeypatch.setattr(vr, k, v)


def _house_with(monkeypatch, valetudo, *, readings=None, backup="bk_1", events=None, use="full"):
    cal = _Cal([OWNER_POINT])
    h = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal}})
    h.states = SimpleNamespace(get=lambda eid: None)

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    h.async_create_background_task = lambda coro, name: asyncio.get_running_loop().create_task(coro)
    vs = vi.VacuumStore.__new__(vi.VacuumStore)
    vs.hass = h
    vs.store = SimpleNamespace(async_save=AsyncMock())
    vs.auth_store = SimpleNamespace(async_save=AsyncMock())
    vs.data = vi._default_data()
    vs.auth = {"user": "", "password": ""}
    vs.live = vs.preview = vs._last_spot = vs._unsub = None
    vs.data["link"] = {"enabled": False, "map_id": "m1", "floor_id": "main", "read": "url",
                       "ref": "http://192.168.1.50/api/v2/robot/state/map", "format": "valetudo",
                       "to_m": [0.01, 0, 0, 0, 0.01, 0], "dock": {"x_m": 7.5, "y_m": 3.5}}   # the map's charger
    vs.data["walker"] = {"enabled": False, "tag": "AA:BB:CC:DD:EE:FF"}
    vs.data["robot"]["use"] = use
    h.data[DOMAIN][vi.DATA_VACUUM] = vs
    events = events if events is not None else []

    async def _backup(hass, note, keys, **kw):
        events.append(("backup", keys, kw.get("slot")))
        return backup
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)

    async def _call(*a, **kw):
        events.append(("robot", a[3]))
        return await valetudo.call(*a, **kw)
    monkeypatch.setattr(vr, "robot_call", _call)
    calls = {"n": 0}

    def _samples(hass, tag, window):
        calls["n"] += 1
        return _riding(valetudo) if readings is None else readings
    monkeypatch.setattr(vi, "tag_samples", _samples)
    return h, vs, cal, calls


class _Conn:
    def __init__(self):
        self.result = self.error = None

    def send_result(self, _id, r):
        self.result = r

    def send_error(self, _id, code, text):
        self.error = (code, text)


async def _ws(handler, h, **msg):
    conn = _Conn()
    await handler(h, conn, {"id": 1, **msg})
    return conn


async def _start_and_wait(h, room=None):
    conn = await _ws(wsv.ws_vacuum_run_start, h, **({"room": room} if room else {}))
    eng = h.data[DOMAIN][vr.DATA_RUN]
    if conn.error is None:
        await eng._task
    return conn, eng


# ── the run ─────────────────────────────────────────────────────────────────

def test_a_run_backs_up_first_adds_a_point_per_spot_and_goes_home(monkeypatch, fast):
    rob, events = _Valetudo(), []
    h, vs, cal, _ = _house_with(monkeypatch, rob, events=events)

    async def go():
        return await _start_and_wait(h)
    conn, eng = asyncio.run(go())
    assert conn.error is None, conn.error
    spots = vr.plan_spots(_house())["spots"]
    # The backup, of calibration, before the robot was sent anywhere.
    first_goto = next(i for i, e in enumerate(events) if e == ("robot", vr.GOTO_PATH))
    assert events.index(("backup", ["padspan_ha.calibration"], "robot_run")) < first_goto
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["added"] == len(spots) == len(cal.added) and run["skipped"] == 0
    assert run["backup_id"] == "bk_1" and run["points"] == [p["id"] for p in cal.added]
    for p, s in zip(cal.added, spots):
        assert p["label"].startswith(f"[robot] {run['id']} {s['room']} ")
        assert (p["x_m"], p["y_m"]) == (round(s["x"] / 100, 3), round(s["y"] / 100, 3))   # where the robot stood, in metres
        assert p["floor_id"] == "main" and p["device_id"] == "AA:BB:CC:DD:EE:FF" and len(p["scanner_readings"]) == 4
    assert rob.sent(vr.CONTROL_PATH)[-1] == {"action": "home"}
    # Every spot in order; then (2026-11-27) up to two drives back to spots it stood on, to confirm the last stops.
    gotos = [b["coordinates"] for b in rob.sent(vr.GOTO_PATH)]
    assert gotos[:len(spots)] == [{"x": s["x"], "y": s["y"]} for s in spots] and len(gotos) - len(spots) <= 2
    assert all(g in gotos[:len(spots)] for g in gotos[len(spots):])
    assert cal.points[0] == OWNER_POINT


def test_too_few_receivers_adds_nothing_after_one_longer_listen(monkeypatch, fast):
    rob = _Valetudo()
    one = [{"source": "scanner_a", "rssi_samples": [-60.0] * 9}]          # one receiver only
    h, vs, cal, calls = _house_with(monkeypatch, rob, readings=one)
    _, eng = asyncio.run(_start_and_wait(h, "Pantry"))
    run = vs.data["runs"][-1]
    assert cal.added == [] and run["added"] == 0 and run["skipped"] == 1 == run["spots"]
    assert calls["n"] == 2                                                # listened, then once more
    few = [{"source": "a", "rssi_samples": [-60.0] * 2}, {"source": "b", "rssi_samples": [-61.0] * 2}]
    assert vr.good_readings(few) == [] and vr.good_readings(one) == []
    assert rob.sent(vr.CONTROL_PATH)[-1] == {"action": "home"}


def test_a_spot_never_reached_is_skipped_and_the_run_goes_on(monkeypatch, fast):
    monkeypatch.setattr(vr, "GOTO_TIMEOUT_S", 1.0)
    spots = vr.plan_spots(_house(), "Kitchen")["spots"]
    rob = _Valetudo(unreachable={(spots[0]["x"], spots[0]["y"])})
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    assert run["skipped"] == 1 and run["added"] == len(spots) - 1 and run["state"] == "finished"


def test_stop_sends_the_robot_home_and_keeps_the_points_so_far(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)

    async def go():
        conn = await _ws(wsv.ws_vacuum_run_start, h)
        eng = h.data[DOMAIN][vr.DATA_RUN]
        while vs.data["runs"][-1]["added"] < 2:
            await asyncio.sleep(0)
        stop = await _ws(wsv.ws_vacuum_run_stop, h)
        await eng._task
        return conn, stop
    conn, stop = asyncio.run(go())
    run = vs.data["runs"][-1]
    assert stop.result["stopped"] is True and run["state"] == "stopped"
    assert run["added"] == len(cal.added) >= 2 and run["added"] < run["spots"]
    assert rob.sent(vr.CONTROL_PATH)[-1] == {"action": "home"}


def test_a_robot_error_ends_the_run_and_sends_it_home(monkeypatch, fast):
    rob = _Valetudo(status_error_at=2)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "failed" and run["error"] == "robot_error"
    assert run["added"] == 1 and _held(run) == 0 and not run.get("left_out")   # one stop, never confirmed: in all the same
    assert rob.sent(vr.CONTROL_PATH)[-1] == {"action": "home"}


def test_no_backup_no_run(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, backup=None)
    conn, _ = asyncio.run(_start_and_wait(h))
    assert conn.error[0] == "backup_failed" and rob.sent(vr.GOTO_PATH) == [] and vs.data["runs"] == []


@pytest.mark.parametrize("change,code", [
    (lambda vs: vs.data["walker"].update(tag=""), "no_tag"),
    (lambda vs: vs.data.update(link=None), "no_map"),
    (lambda vs: vs.data["link"].update(read="camera_png", ref="camera.robot"), "no_address"),
    (lambda vs: vs.data["link"].update(format="attrs"), "no_map"),
], ids=["no-tag", "no-map", "no-address", "not-valetudo"])
def test_what_a_run_needs(monkeypatch, fast, change, code):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    change(vs)
    conn, _ = asyncio.run(_start_and_wait(h))
    assert conn.error[0] == code and rob.log == [] and vs.data["runs"] == []


def test_one_run_at_a_time_and_no_buttons_while_it_goes(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)

    async def go():
        await _ws(wsv.ws_vacuum_run_start, h)
        again = await _ws(wsv.ws_vacuum_run_start, h)
        dock = await _ws(wsv.ws_vacuum_robot_control, h, action="home")
        undo = await _ws(wsv.ws_vacuum_run_undo, h, run_id=vs.data["runs"][-1]["id"])
        h.data[DOMAIN][vr.DATA_RUN].stop()
        await h.data[DOMAIN][vr.DATA_RUN]._task
        return again, dock, undo
    again, dock, undo = asyncio.run(go())
    assert again.error[0] == "busy" and dock.error[0] == "busy" and undo.error[0] == "busy"
    assert len(vs.data["runs"]) == 1


def test_two_starts_at_once_make_one_run(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)

    async def go():
        a, b = await asyncio.gather(_ws(wsv.ws_vacuum_run_start, h, room="Pantry"), _ws(wsv.ws_vacuum_run_start, h, room="Pantry"))
        await h.data[DOMAIN][vr.DATA_RUN]._task
        return a, b
    a, b = asyncio.run(go())
    assert sorted([a.error is None, b.error is None]) == [False, True]
    assert (a.error or b.error)[0] == "busy" and len(vs.data["runs"]) == 1


# ── undo ────────────────────────────────────────────────────────────────────

def test_undo_removes_exactly_that_runs_points(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    first = vs.data["runs"][-1]
    asyncio.run(_start_and_wait(h, "Hall"))
    second = vs.data["runs"][-1]
    # A point that carries the first run's id but no longer its label is not taken.
    relabelled = next(p for p in cal.points if p["id"] == first["points"][0])
    relabelled["label"] = "Kitchen corner, moved by hand"
    keep = {p["id"] for p in cal.points if p["id"] not in first["points"]} | {relabelled["id"]}

    conn = asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=first["id"]))
    assert conn.error is None and conn.result["removed"] == len(first["points"]) - 1
    assert {p["id"] for p in cal.points} == keep
    assert OWNER_POINT in cal.points and all(i in keep for i in second["points"])
    assert first["undone"] is True and second["undone"] is False
    again = asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=first["id"]))
    assert again.error[0] == "undone"
    gone = asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id="rr_nope"))
    assert gone.error[0] == "not_found"


def test_a_runs_undo_takes_calibrations_backup_first_and_takes_nothing_out_without_one(monkeypatch, fast):
    """The owner's decision (2026-12-24): a run's Undo takes calibration's own backup first (its slot), before any
    point comes out; none could be made: refused in words, every point still in and the run still undoable."""
    h, vs, cal, events = _house_with(monkeypatch, _Valetudo())
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run, points = vs.data["runs"][-1], copy.deepcopy(cal.points)
    seen: list = []

    async def backup(hass, note, keys, **kw):
        seen.append((kw.get("slot"), keys, len(cal.points)))
        return None if len(seen) == 1 else "bk_2"
    monkeypatch.setattr(ws_backup, "_auto_backup", backup)
    refused = asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=run["id"]))
    assert refused.error == ("undo_no_backup", vu.UNDO_NO_BACKUP)
    assert cal.points == points and not run.get("undone")
    done = asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=run["id"]))
    assert done.error is None and done.result["removed"] == len(points) - 1 > 0 and cal.points == [OWNER_POINT]
    assert seen == [("calibration", [CALIBRATION_STORE_KEY], len(points))] * 2         # before anything came out


def test_the_bulk_delete_takes_only_the_ids_given():
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.data = {"points": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}
    cs.store = SimpleNamespace(async_save=AsyncMock())
    cs.rf_points_changed = lambda: None
    assert asyncio.run(cs.async_delete_points({"a", "c", "zz"})) == 2
    assert cs.data["points"] == [{"id": "b"}]
    assert asyncio.run(cs.async_delete_points(set())) == 0
    cs.store.async_save.assert_awaited_once()


def test_a_run_going_at_a_restart_is_over_and_still_undoable(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    vs.data["runs"] = [{"id": "rr_old", "state": "running", "ended": None, "points": [], "undone": False}]
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h))
    assert vs.data["runs"][0]["state"] == "interrupted" and conn.result["run"] is None
    assert conn.result["runs"][0]["id"] == "rr_old"
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id="rr_old")).error is None


# ── the card's state, the address and the login ─────────────────────────────

def test_status_reads_the_robot_from_valetudo_and_hides_the_login(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    vs.auth = {"user": "robotuser", "password": "s3cret"}
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True))
    r = conn.result
    assert r["state"]["status"] == "docked" and r["state"]["battery"] == 87 and r["state"]["charging"] is False
    # The link's address, reused; the choice made before the slider read as its level (full: heavy), the slider
    # itself not set; Wi-Fi while it cleans: off by default.
    assert r["robot"] == {"url": "http://192.168.1.50", "auth": True, "level": "heavy", "level_picked": False,
                          "applied": None, "wifi_moving": False, "wifi_moving_n": 0}
    assert r["rooms"] == ["Kitchen", "Hall", "Closet", "Pantry"]
    assert r["link"]["valetudo"] is True and r["tag"]["address"] == "AA:BB:CC:DD:EE:FF"
    assert "s3cret" not in repr(r) and "robotuser" not in repr(r)


def test_a_401_is_said_plainly(monkeypatch, fast):
    rob = _Valetudo(auth_needed=True)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h))
    assert conn.result["state"]["error"] == "auth" and "401" in conn.result["state"]["text"]
    start, _ = asyncio.run(_start_and_wait(h))
    assert start.error[0] == "auth" and vs.data["runs"] == []
    # With the login set, the same robot answers.
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, user="robotuser", password="s3cret"))
    assert vs.basic_auth() == ("robotuser", "s3cret")
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result["state"]["status"] == "docked"


def test_the_address_is_asked_once_when_the_link_has_none(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    vs.data["link"].update(read="camera_png", ref="camera.robot_map")
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result["robot"]["url"] == ""
    bad = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, url="ftp://robot"))
    assert bad.error[0] == "invalid" and vs.data["robot"]["url"] == ""
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, url="http://192.168.1.60/"))
    assert conn.result["robot"]["url"] == "http://192.168.1.60" and conn.result["state"]["status"] == "docked"


def test_start_pause_dock_go_to_valetudos_basic_control(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    for a in ("start", "pause", "home"):
        assert asyncio.run(_ws(wsv.ws_vacuum_robot_control, h, action=a)).error is None
    assert rob.sent(vr.CONTROL_PATH) == [{"action": "start"}, {"action": "pause"}, {"action": "home"}]
    vs.data["link"] = None
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_control, h, action="start")).error[0] == "no_address"


def test_the_tag_heard_now(monkeypatch):
    from collections import deque
    from custom_components.padspan_ha.bluetooth_live import DATA_KEY, _now
    from datetime import timedelta
    h = SimpleNamespace(data={DOMAIN: {}})
    now = _now()
    h.data[DOMAIN][DATA_KEY] = SimpleNamespace(_rssi_samples={"aa:bb:cc:dd:ee:ff": {
        "scanner_a": deque([(now - timedelta(seconds=3), -60.0)]),
        "scanner_b": deque([(now - timedelta(seconds=200), -70.0)]),
    }})
    heard = vr.tag_heard(h, "AA:BB:CC:DD:EE:FF")
    assert heard["receivers"] == 1 and heard["age_s"] in (3, 4)
    assert vr.tag_heard(h, "") == {"receivers": 0, "age_s": None}
    assert vr.tag_heard(h, "11:22:33:44:55:66") == {"receivers": 0, "age_s": None}


def test_a_tag_sending_the_same_packet_every_time_is_heard_from_its_receivers_records():
    """Home Assistant passes an unchanged advert to no callback: the sample buffer has the first one only, the
    receivers' own records (bluetooth_live._seen_by_source, brought up to date by the scanner reseed) the last."""
    from collections import deque
    from custom_components.padspan_ha.bluetooth_live import DATA_KEY, _now
    from datetime import timedelta
    h = SimpleNamespace(data={DOMAIN: {}})
    now = _now()
    adv = lambda s: SimpleNamespace(seen=now - timedelta(seconds=s))   # noqa: E731
    h.data[DOMAIN][DATA_KEY] = SimpleNamespace(
        _rssi_samples={"AA:BB:CC:DD:EE:FF": {"scanner_a": deque([(now - timedelta(seconds=1058), -60.0)])}},
        _seen_by_source={"AA:BB:CC:DD:EE:FF": {"scanner_a": adv(2), "scanner_b": adv(5), "scanner_c": adv(300),
                                               "_unknown": adv(0)}})
    assert vr.tag_heard(h, "aa:bb:cc:dd:ee:ff") == {"receivers": 2, "age_s": 2}


# ── robot_call against a real web server playing Valetudo ───────────────────

def test_robot_call_sends_the_login_and_reads_401_as_auth(monkeypatch):
    aiohttp = pytest.importorskip("aiohttp")
    from aiohttp import web
    import homeassistant.helpers.aiohttp_client as hac
    seen = []

    async def attrs(request):
        seen.append(request.headers.get("Authorization"))
        want = "Basic " + base64.b64encode(b"robotuser:s3cret").decode()
        if request.headers.get("Authorization") != want:
            return web.Response(status=401)
        return web.json_response([{"__class": "StatusStateAttribute", "value": "docked", "flag": "none"}])

    async def control(request):
        seen.append(await request.json())
        return web.Response(text="OK")

    async def go():
        app = web.Application()
        app.router.add_get(vr.ATTRS_PATH, attrs)
        app.router.add_put(vr.CONTROL_PATH, control)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        session = aiohttp.ClientSession()
        monkeypatch.setattr(hac, "async_get_clientsession", lambda hass: session)
        monkeypatch.setattr(vr, "async_check_address", AsyncMock())        # this machine is refused otherwise
        h = SimpleNamespace()

        async def _exec(fn, *a):
            return fn(*a)
        h.async_add_executor_job = _exec
        base = f"http://127.0.0.1:{port}"
        try:
            with pytest.raises(vr.RobotError) as e:
                await vr.robot_call(h, base, "GET", vr.ATTRS_PATH)
            ok = await vr.robot_call(h, base, "GET", vr.ATTRS_PATH, auth=("robotuser", "s3cret"))
            put = await vr.robot_call(h, base, "PUT", vr.CONTROL_PATH, {"action": "home"}, auth=("robotuser", "s3cret"))
        finally:
            await session.close()
            await runner.cleanup()
        return e.value, ok, put
    err, ok, put = asyncio.run(go())
    assert err.code == "auth" and "401" in str(err)
    assert vr.robot_state(ok)["status"] == "docked" and put is None
    assert seen[0] is None and seen[1].startswith("Basic ") and seen[2] == {"action": "home"}


# ── the rules, read from the code ───────────────────────────────────────────

def test_calibration_is_written_only_by_the_run_and_its_undo():
    # Since 2026-11-27 (repeat visits averaged) the run writes through vacuum_use's one path, async_add_stop,
    # called from _use, which only _async_run calls; its undo through async_take_out. Nothing else here writes.
    src = (CC / "vacuum_run.py").read_text(encoding="utf-8")
    assert ".async_add_point(" not in src and ".async_delete_points(" not in src
    adds = [m.start() for m in re.finditer(r"vu\.async_add_stop\(", src)]
    assert len(adds) == 1 and src.rfind("async def ", 0, adds[0]) == src.index("async def _commit")
    # _commit: from _use (a stop the watch let through) and from the owner's Yes (async_confirm); nowhere else.
    commits = [m.start() for m in re.finditer(r"self\._commit\(", src)]
    assert len(commits) == 2 and {src.rfind("async def ", 0, c) for c in commits} == {src.index("async def _use"),
                                                                                  src.index("async def async_confirm")}
    # _use: from the run, its end, and the drives back that confirm its last stops; nowhere else.
    uses = [m.start() for m in re.finditer(r"self\._use\(", src)]
    assert len(uses) == 3 and {src.rfind("async def ", 0, u) for u in uses} == {src.index("async def _async_run"),
                                                                               src.index("async def _confirm")}
    dels = [m.start() for m in re.finditer(r"vu\.async_take_out\(", src)]
    assert len(dels) == 1 and src.rfind("async def ", 0, dels[0]) == src.index("async def async_undo")
    for forbidden in ("async_delete_point(", "async_clear", "async_remap_from_metres", "async_prune", "async_move_points"):
        assert forbidden not in src
    # vacuum_use's writers (2026-11-27, each run owning its points): a stop in, the weights of a spot's visits,
    # a run out, a choice applied. Never another run's point but for its weight.
    use = (CC / "vacuum_use.py").read_text(encoding="utf-8")
    where = {r"\.async_add_point\(": {"async_add_stop"}, r"\.async_set_weights\(": {"_reweigh"},
             r"\.async_delete_points\(": {"async_take_out", "async_apply"}}
    for call, fns in where.items():
        found = {use[use.rfind("def ", 0, m.start()):].split("(")[0].split()[-1] for m in re.finditer(call, use)}
        assert found == fns, (call, found)
    assert "_remake" not in use and "_visits_point" not in use
    for forbidden in ("async_delete_point(", "async_clear", "async_remap_from_metres", "async_prune", "async_move_points"):
        assert forbidden not in use
    # The backup comes before the run is recorded or the robot is moved.
    start = src[src.index("async def async_start"):src.index("def stop(self)")]
    assert start.index("_auto_backup(") < start.index("runs.append(run)") < start.index("async_create_background_task")


def test_nothing_starts_a_run_by_itself():
    for name in ("__init__.py", "vacuum_import.py", "snapshot_builder.py", "presence_coordinator.py"):
        p = CC / name
        if p.is_file():
            assert "async_start(" not in p.read_text(encoding="utf-8").replace("vs.start(", "")
    ws = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    assert ws.count(".async_start(") == 1 and "async def ws_vacuum_run_start" in ws


def test_the_report_counts_runs_and_nothing_else():
    from custom_components.padspan_ha import telemetry as T
    for w in ("started", "finished", "stopped", "failed", "time_limit", "undone",
              "points_0", "points_1_5", "points_6_20", "points_21_plus", "wifi_read"):
        assert T.event_allowed(f"robot_run:{w}")
    assert not T.event_allowed("robot_run:Kitchen") and not T.event_allowed("robot_run:http://192.168.1.50")
    # Only the engine's own words: two fixed ones, how the run ended, and the points bucket.
    src = (CC / "vacuum_run.py").read_text(encoding="utf-8")
    # (and the samples bucket, and two f-strings over closed lists: the sampler's way, the slider's level;
    # 2026-11-27: a stop averaged with an earlier visit, a stop with the robot's heading)
    assert set(re.findall(r'self\._bump\(("[a-z_]+"|\w+)', src)) == {'"started"', '"undone"', '"wifi_read"', "why", "_points_bucket",
                                                                         "samples_bucket", "f", '"repeat_averaged"', '"heading_kept"',
                                                                         '"left_out"', '"confirm_drive"',
                                                                         '"few_samples"', '"tag_confirmed_yes"',
                                                                         '"tag_confirmed_no"', '"tag_unanswered"',
                                                                         '"patrol"', '"patrol_voice_on"'}
    for w in ("repeat_averaged", "heading_kept", "beacon_off", "left_out", "unchecked", "confirm_drive", "few_samples",
              "tag_confirmed_yes", "tag_confirmed_no", "tag_unanswered", "patrol", "patrol_voice_on"):
        assert T.event_allowed(f"robot_run:{w}")
    assert 'self._bump(f"sampled_{self._sampled}")' in src and "self._bump(f\"level_{run['level']}\")" in src


def test_the_login_is_kept_where_no_backup_reaches():
    from custom_components.padspan_ha import ws_common as C
    assert vi.AUTH_STORE_KEY not in C._DATA_KEY_MAP and vi.AUTH_STORE_KEY not in C._ALL_STORE_KEYS   # noqa: SLF001
    assert "password" not in repr(vi._default_data())
    reset = (CC / "ws_factory_reset.py").read_text(encoding="utf-8")
    assert '_St(hass, 1, AUTH_STORE_KEY).async_save({"user": "", "password": ""})' in reset


# ── robot points are PadSpan's, and only their run's Undo removes them (2026-11-24) ──

ROBOT = "[robot] rr_abc123 Kitchen (tag 0.1 m above the floor)"


def test_robot_points_are_automatic_not_the_owners():
    from custom_components.padspan_ha.calibration_store import is_beacon_auto_point, is_owner_point
    assert is_owner_point("Kitchen table") and is_owner_point("") and is_owner_point(None)
    assert not is_owner_point("[auto] Keys") and not is_owner_point(ROBOT)
    assert is_beacon_auto_point("[auto] Keys") and not is_beacon_auto_point(ROBOT)
    assert vr.LABEL_PREFIX == "[robot]"


def test_every_own_or_automatic_count_uses_the_one_helper():
    """No module tells PadSpan's points from the owner's by a prefix of its own:
    the label is read through calibration_store's helpers (presence_coordinator
    writes the [auto] label; it does not test for it)."""
    for p in sorted(CC.glob("*.py")):
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r'startswith\(\s*"\[(auto|robot)\]"', src):
            raise AssertionError(f"{p.name}: {src[m.start():m.start() + 40]}")
    for name, counted in (("plan_carry.py", 'out["points_hand"] += 1 if is_owner_point(p.get("label")) else 0'),
                          ("snapshot_builder.py", '_auto = sum(1 for p in _pts if not is_owner_point(p.get("label")))'),
                          ("telemetry.py", 'not is_owner_point(p.get("label")))')):
        assert counted in (CC / name).read_text(encoding="utf-8"), name


def _cal_store(points):
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.data = {"points": points}
    cs.store = SimpleNamespace(async_save=AsyncMock())
    cs.rf_points_changed = lambda: None
    return cs


def test_the_beacon_caps_and_prunes_never_take_a_robot_point():
    tag = "AA:BB:CC:DD:EE:FF"
    robot = [{"id": f"r{i}", "label": ROBOT, "device_id": tag, "collected_at": f"2026-11-01T00:00:{i:02d}",
              "scanner_readings": [{"source": "a"}], "quality": "undersampled"} for i in range(8)]
    auto = [{"id": f"a{i}", "label": "[auto] Robot tag", "device_id": tag, "collected_at": f"2026-11-02T00:00:{i:02d}",
             "scanner_readings": [{"source": "a"}, {"source": "b"}]} for i in range(5)]
    cs = _cal_store(robot + auto)
    assert asyncio.run(cs.async_prune_auto_points(max_per_beacon=3)) == 2              # the beacon's own two oldest
    assert [p["id"] for p in cs.data["points"]][:8] == [f"r{i}" for i in range(8)]
    assert asyncio.run(cs.async_prune_one_scanner_auto_points()) == 0                 # a one-receiver robot point stays
    assert sum(1 for p in cs.data["points"] if p["label"] == ROBOT) == 8


def test_beacon_tunes_hard_relocation_never_takes_a_robot_point():
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    src = (CC / "www" / "padspan-ha" / "views" / "calibration.js").read_text(encoding="utf-8")
    start = src.index("function _beaconTunePurgeIds(")
    fn = src[start:src.index("\n}\n", start) + 3]
    pts = [{"id": "robot", "label": ROBOT, "device_id": "AA:BB:CC:DD:EE:FF"},
           {"id": "auto", "label": "[auto] AA:BB:CC:DD:EE:FF", "device_id": "AA:BB:CC:DD:EE:FF"}]
    js = fn + ("\nconsole.log(JSON.stringify(_beaconTunePurgeIds(" + json.dumps(pts)
               + ', {deviceId: "AA:BB:CC:DD:EE:FF", key: "AA:BB:CC:DD:EE:FF", label: "[robot]"}, new Set())));')
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout.strip()) == ["auto"], out.stderr


# ── Wi-Fi at each spot (2026-11-24) ─────────────────────────────────────────

def _wifi_status(rob):
    """Valetudo's ValetudoWifiStatus, the signal weaker the further the robot is from x = 0."""
    return {"__class": "ValetudoWifiStatus", "state": "connected",
            "details": {"ssid": "HomeNet", "bssid": "AA:BB:CC:00:11:22", "signal": -40 - rob.pos[0] / 100,
                        "frequency": "5ghz", "ips": ["fe80::1", "192.168.1.50"], "upspeed": 72, "downspeed": 72}}


def test_each_spot_keeps_the_robots_wifi_for_other_integrations(monkeypatch, fast):
    rob = _Valetudo(wifi=_wifi_status)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    spots = vr.plan_spots(_house(), "Kitchen")["spots"]
    conn = asyncio.run(_ws(wsv.ws_robot_wifi_readings, h))
    r = conn.result
    assert r["version"] == 1 and r["robot_ip"] == "192.168.1.50" and run["wifi"] == len(spots)
    assert len(r["readings"]) == len(spots)
    first = r["readings"][0]
    assert set(first) == {"run_id", "ts", "ts_start", "ts_end", "x_m", "y_m", "floor_id", "room", "signal", "bssid", "frequency", "state",
                          "kind", "weight"}                                  # 2026-11-25, additive: a stop at 1.0
    assert (first["kind"], first["weight"]) == ("stop", vr.STOP_WEIGHT) == ("stop", 1.0)
    assert first["ts_start"] <= first["ts"] <= first["ts_end"]
    assert (first["run_id"], first["floor_id"], first["room"], first["frequency"], first["state"]) == (run["id"], "main", "Kitchen", "5ghz", "connected")
    assert (first["x_m"], first["y_m"]) == (round(spots[0]["x"] / 100, 3), round(spots[0]["y"] / 100, 3))
    assert first["signal"] == round(-40 - spots[0]["x"] / 100) and first["bssid"] == "aa:bb:cc:00:11:22"
    assert "HomeNet" not in repr(r)                                         # the SSID is not kept


def test_other_integrations_read_the_wifi_without_the_websocket(monkeypatch, fast):
    """robot_wifi_snapshot(hass): UniFi Utopia's Wi-Fi survey reads it in the same Home Assistant.
    The command's own answer, from the loaded store; None before the store is loaded; copies only."""
    assert vr.robot_wifi_snapshot(SimpleNamespace(data={})) is None                   # PadSpan not set up
    assert vr.robot_wifi_snapshot(SimpleNamespace(data={DOMAIN: {}})) is None         # the store not loaded yet
    rob = _Valetudo(wifi=_wifi_status)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    empty = vr.robot_wifi_snapshot(h)
    assert empty == {"version": 1, "robot_ip": None, "readings": []}                  # robot never run: nothing, no error
    asyncio.run(_start_and_wait(h, "Kitchen"))
    snap = vr.robot_wifi_snapshot(h)
    assert snap == asyncio.run(_ws(wsv.ws_robot_wifi_readings, h)).result               # one shape, one path
    assert snap["version"] == vr.WIFI_VERSION == 1 and snap["robot_ip"] == "192.168.1.50" and snap["readings"]
    snap["readings"][0]["signal"] = 0
    snap["readings"].clear()
    assert vs.data["wifi"]["readings"] and vs.data["wifi"]["readings"][0]["signal"] != 0  # the store is never touched
    doc = vr.robot_wifi_snapshot.__doc__
    assert "UniFi Utopia" in doc and "padspan_ha/robot_wifi_readings" in doc


def test_a_wifi_read_that_fails_never_stops_a_run(monkeypatch, fast):
    rob = _Valetudo(wifi=None)                                              # no Wi-Fi capability: 404
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["added"] == run["spots"] and run["wifi"] == 0
    assert vs.data["wifi"]["readings"] == []
    assert vr.wifi_of("nonsense") is None
    assert vr.wifi_of({"state": "not_connected"}) == {"state": "not_connected", "signal": None, "bssid": None, "frequency": None}


def test_wifi_history_is_capped(monkeypatch, fast):
    monkeypatch.setattr(vr, "WIFI_KEPT", 3)
    rob = _Valetudo(wifi=_wifi_status)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    assert len(vs.data["wifi"]["readings"]) == 3


def test_the_wifi_command_is_admin_only_and_the_report_has_no_wifi_names():
    src = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    head = src[src.index('"type": "padspan_ha/robot_wifi_readings"'):src.index("async def ws_robot_wifi_readings")]
    assert "@websocket_api.require_admin" in head
    tel = (CC / "telemetry.py").read_text(encoding="utf-8")
    assert "bssid" not in tel.lower().replace("never an ssid or bssid", "") and "robot_ip" not in tel
    assert "padspan_ha/robot_wifi_readings" in (CC / "vacuum_run.py").read_text(encoding="utf-8")


# ── Find mistakes (vacuum_findings.py) ─────────────────────────────────────

def _robot_points(rx, *, floor="main", n_side=4, step=1.5, noise=None, label="[robot] rr_t Kitchen (tag 0.1 m above the floor)"):
    """Robot spots on a grid, each with the receivers' RSSI from the true spots in rx
    ({source: (x, y, floor)}): -45 - 25 log10(d), plus a small fixed wobble."""
    import itertools
    pts = []
    wob = noise or [0.0, 1.2, -0.8, 0.5, -1.4, 0.9, -0.3, 1.5, -1.1]
    for k, (i, j) in enumerate(itertools.product(range(n_side), range(n_side))):
        x, y = 1.0 + i * step, 1.0 + j * step
        reads = []
        for src, (tx, ty, tf) in rx.items():
            d = math.sqrt((x - tx) ** 2 + (y - ty) ** 2 + 0.9 ** 2) if tf == floor else math.sqrt((x - tx) ** 2 + (y - ty) ** 2 + 3.0 ** 2)
            v = -45 - 25 * math.log10(d) + wob[k % len(wob)] - (12 if tf != floor else 0)
            reads.append({"source": src, "name": src.title(), "mean_rssi": round(v, 1)})
        pts.append({"id": f"p{k}", "label": label, "x_m": x, "y_m": y, "floor_id": floor, "scanner_readings": reads})
    return pts


ROOMS = {"Kitchen": {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [4, 0], [4, 7], [0, 7]]},
         "Hall": {"type": "poly", "floor_id": "main", "points_m": [[4, 0], [8, 0], [8, 7], [4, 7]]}}


def test_a_receiver_placed_right_is_not_flagged_and_one_moved_4_m_is_found():
    from custom_components.padspan_ha import vacuum_findings as vf
    true = {"right": (2.0, 2.0, "main"), "moved": (6.5, 5.0, "main")}
    pts = _robot_points(true, n_side=6, step=1.2)                                       # spots over both rooms
    placed = {"right": {"x_m": 2.0, "y_m": 2.0, "z_m": 1.0, "floor_id": "main"},
              "moved": {"x_m": 2.5, "y_m": 5.0, "z_m": 1.0, "floor_id": "main"}}        # 4 m from where it is
    out = vf.find_mistakes(pts + [{"id": "own", "label": "Kitchen table", "x_m": 9, "y_m": 9, "floor_id": "main",
                                   "scanner_readings": [{"source": "moved", "mean_rssi": -30}]}], placed, ROOMS)
    assert [f["source"] for f in out["findings"]] == ["moved"] and [f["source"] for f in out["fine"]] == ["right"]
    f = out["findings"][0]
    assert f["kind"] == "moved" and f["placed"]["room"] == "Kitchen" and f["found"]["room"] == "Hall"
    assert math.dist((f["found"]["x_m"], f["found"]["y_m"]), (6.5, 5.0)) < 1.0          # near its true spot
    assert f["found"]["distance_m"] > 2.5 and f["rms_after"] <= 0.65 * f["rms_before"] and f["spots"] == 36
    assert out["points"] == 36                                                          # only the robot's points


def test_too_few_spots_are_not_judged():
    from custom_components.padspan_ha import vacuum_findings as vf
    pts = _robot_points({"far": (2.0, 2.0, "main")}, n_side=2)                          # 4 spots
    out = vf.find_mistakes(pts, {"far": {"x_m": 7.0, "y_m": 6.0, "floor_id": "main"}}, ROOMS)
    assert out["findings"] == [] and out["thin"] == [{"source": "far", "name": "Far", "spots": 4, "why": "few"}]


def test_a_receiver_on_another_floor_that_hears_the_robot_strongly():
    from custom_components.padspan_ha import vacuum_findings as vf
    pts = _robot_points({"upstairs": (3.0, 3.0, "main"), "attic": (3.0, 3.0, "upper"), "kitchen": (2.0, 2.0, "main")})
    placed = {"upstairs": {"x_m": 3.0, "y_m": 3.0, "floor_id": "upper"},               # truly here, placed upstairs
              "attic": {"x_m": 3.0, "y_m": 3.0, "floor_id": "upper"},                  # truly upstairs: faint here
              "kitchen": {"x_m": 2.0, "y_m": 2.0, "z_m": 1.0, "floor_id": "main"}}     # the floor's own: the yardstick
    out = vf.find_mistakes(pts, placed, ROOMS)
    assert [f["source"] for f in out["findings"]] == ["upstairs"]
    f = out["findings"][0]
    assert f["kind"] == "other_floor" and f["found"]["floor_id"] == "main" and f["strong"] >= 3
    assert math.dist((f["found"]["x_m"], f["found"]["y_m"]), (3.0, 3.0)) < 1.0


def test_findings_move_nothing():
    src = (CC / "vacuum_findings.py").read_text(encoding="utf-8")
    for bad in ("async_", "hass", ".data[", "set_scanner", "await "):
        assert bad not in src, bad
    ws = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    # The read (2026-11-29: with What the robot found): only padspan_ha/vacuum_found_act, asked, changes anything.
    body = ws[ws.index("async def ws_vacuum_findings"):ws.index("_LATER_S = ")]
    assert "await hass.async_add_executor_job(vf.find_mistakes, pts, pos, rooms, inner)" in body
    assert "async_set" not in body and "save" not in body


# ── review fixes (2026-11-24) ───────────────────────────────────────────────

def test_a_large_map_sent_in_pieces_is_read_whole(monkeypatch):
    """content.read(n) gave only what had arrived: a map over Wi-Fi, in pieces, came out "not JSON"."""
    aiohttp = pytest.importorskip("aiohttp")
    from aiohttp import web
    import homeassistant.helpers.aiohttp_client as hac
    big = dict(_house())
    big["padding"] = ["x" * 1000] * 2500                         # ~2.5 MB, as a real map's layers can be
    body = json.dumps(big).encode()

    async def chunked(request):
        resp = web.StreamResponse()
        await resp.prepare(request)
        for i in range(0, len(body), 64 * 1024):
            await resp.write(body[i:i + 64 * 1024])
            await asyncio.sleep(0.002)
        await resp.write_eof()
        return resp

    async def go():
        app = web.Application()
        app.router.add_get(vr.MAP_PATH, chunked)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        session = aiohttp.ClientSession()
        monkeypatch.setattr(hac, "async_get_clientsession", lambda hass: session)
        monkeypatch.setattr(vr, "async_check_address", AsyncMock())
        monkeypatch.setattr(vi, "async_check_address", AsyncMock())
        h = SimpleNamespace()

        async def _exec(fn, *a):
            return fn(*a)
        h.async_add_executor_job = _exec
        base = f"http://127.0.0.1:{port}"
        try:
            a = await vr.robot_call(h, base, "GET", vr.MAP_PATH)
            b = await vi.fetch_url_json(h, base + vr.MAP_PATH)
        finally:
            await session.close()
            await runner.cleanup()
        return a, b
    a, b = asyncio.run(go())
    assert a == big and b == big


def test_a_reply_past_the_cap_is_refused_while_it_arrives():
    class _Content:
        async def iter_chunked(self, n):
            for _ in range(5):
                yield b"x" * 4
    resp = SimpleNamespace(content_length=None, content=_Content())
    with pytest.raises(vi.VacuumImportError, match="too large"):
        asyncio.run(vi.read_capped(resp, cap=10))
    assert asyncio.run(vi.read_capped(SimpleNamespace(content_length=None, content=_Content()), cap=100)) == b"x" * 20
    with pytest.raises(vi.VacuumImportError):
        asyncio.run(vi.read_capped(SimpleNamespace(content_length=10 ** 9, content=_Content())))
    for name in ("vacuum_import.py", "vacuum_run.py"):
        assert "await resp.content.read(" not in (CC / name).read_text(encoding="utf-8"), name


def test_a_map_that_cannot_be_read_never_hides_the_robots_state(monkeypatch, fast):
    rob = _Valetudo(map_fails=True)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert r["state"]["status"] == "docked" and r["state"]["battery"] == 87
    assert r["rooms_error"]["error"] == "refused" and "rooms" not in r


def test_every_run_with_points_stays_undoable_and_its_record_is_kept():
    runs = [{"id": f"r{i}", "state": "finished", "points": [f"p{i}"], "undone": i % 2 == 0} for i in range(30)]
    vr.trim_runs(runs, {f"p{i}" for i in range(30)})
    ids = [r["id"] for r in runs]
    assert all(f"r{i}" in ids for i in range(1, 30, 2))                    # every run with points not undone kept
    assert len(runs) == vr.RUNS_KEPT                                       # the undone ones went, oldest first
    # A run whose points the owner deleted by hand can go too.
    runs2 = [{"id": f"s{i}", "state": "finished", "points": [f"q{i}"], "undone": False} for i in range(25)]
    vr.trim_runs(runs2, {f"q{i}" for i in range(10, 25)})
    assert [r["id"] for r in runs2][0] == "s5" and len(runs2) == vr.RUNS_KEPT
    card = vr.runs_for_card([{"id": "a", "points": ["1"], "undone": False}, {"id": "b", "points": [], "undone": False},
                             {"id": "c", "points": ["2"], "undone": True}, {"id": "d", "points": [], "undone": False}])
    assert [r["id"] for r in card] == ["d", "a"]                           # the last, then each still undoable, newest first


def test_the_card_can_undo_an_older_run(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    first = vs.data["runs"][-1]["id"]
    asyncio.run(_start_and_wait(h, "Hall"))
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert [x["id"] for x in r["runs"]][1] == first and r["runs"][1]["points_kept"] > 0
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=first)).error is None


def test_unloading_padspan_ends_the_run_and_sends_the_robot_home(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)

    async def go():
        await _ws(wsv.ws_vacuum_run_start, h)
        eng = h.data[DOMAIN][vr.DATA_RUN]
        while vs.data["runs"][-1]["added"] < 1:
            await asyncio.sleep(0)
        # A reload's new store meanwhile: the engine going is the one handed out, never a second one.
        other = vi.VacuumStore.__new__(vi.VacuumStore)
        assert vr.engine(h, other) is eng
        await vr.async_shutdown_run(h)
        return eng
    eng = asyncio.run(go())
    run = vs.data["runs"][-1]
    assert run["state"] == "interrupted" and not eng.running and vr.DATA_RUN not in h.data[DOMAIN]
    assert rob.sent(vr.CONTROL_PATH)[-1] == {"action": "home"}
    init = (CC / "__init__.py").read_text(encoding="utf-8")
    unload = init[init.index("async def async_unload_entry"):]
    assert unload.index("await async_shutdown_run(hass)") < unload.index("async_stop_power_teams")
    reset = (CC / "ws_factory_reset.py").read_text(encoding="utf-8")
    assert reset.index("await async_shutdown_run(hass)") < reset.index('await st.async_save({"points": [], "model": {}})')
    restore = (CC / "ws_backup.py").read_text(encoding="utf-8")
    body = restore[restore.index("async def ws_store_backup_restore"):]
    assert body.index("await async_shutdown_run(hass)") < body.index('stores_data = backup.get("stores", {})')


@pytest.mark.parametrize("status", ["returning", "docked"])
def test_a_robot_going_home_on_its_own_ends_the_run_and_is_sent_nothing(monkeypatch, fast, status):
    rob = _Valetudo(status_after=(3, status))
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "robot_home" and rob.gotos == 3
    assert run["added"] == 2 and _held(run) == 0                           # two stops, neither confirmed: in all the same
    assert rob.sent(vr.CONTROL_PATH) == []                                 # nothing more sent


def test_a_low_battery_ends_the_run_or_never_starts_it(monkeypatch, fast):
    rob = _Valetudo(battery=lambda r: 87 if r.gotos < 2 else 15)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "low_battery" and rob.sent(vr.CONTROL_PATH) == []
    assert run["added"] == 1 and _held(run) == 0
    # Under the field rule's 40 % on its dock: refused as every kind is (2026-12-01, "Same rule everywhere").
    rob2 = _Valetudo(battery=12)
    h2, vs2, cal2, _ = _house_with(monkeypatch, rob2)
    conn, _ = asyncio.run(_start_and_wait(h2))
    assert conn.error[0] == "battery_low_run" and rob2.sent(vr.GOTO_PATH) == [] and vs2.data["runs"] == []


def test_a_read_lost_now_and_then_is_no_reason_to_end_a_run(monkeypatch, fast):
    rob = _Valetudo(fail_reads={2, 3})                                    # two in a row, after the start's own read
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Pantry"))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["added"] == 1 and _held(run) == 0   # its one stop made, and in
    rob3 = _Valetudo(fail_reads={2, 3, 4})                                # three in a row: it gives up
    h3, vs3, cal3, _ = _house_with(monkeypatch, rob3)
    asyncio.run(_start_and_wait(h3, "Pantry"))
    assert vs3.data["runs"][-1]["state"] == "failed" and vs3.data["runs"][-1]["error"] == "unreachable"


def test_a_login_aiohttp_cannot_send_is_refused_when_saved(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    bad = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, user="robot:user", password="x"))
    assert bad.error[0] == "bad_login" and vs.basic_auth() is None
    bad = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, url="http://robotuser:s3cret@robot.local"))
    assert bad.error[0] == "bad_login" and vs.data["robot"]["url"] == ""


def test_spots_all_on_one_side_judge_nothing():
    """Review: 8 spots in one room flagged correctly placed receivers elsewhere."""
    from custom_components.padspan_ha import vacuum_findings as vf
    rx = {"a": (6.5, 2.0, "main"), "b": (7.0, 6.0, "main")}
    pts = _robot_points(rx, n_side=3, step=1.4)                           # spots in the Kitchen only (x 1..3.8)
    placed = {k: {"x_m": v[0], "y_m": v[1], "floor_id": "main"} for k, v in rx.items()}
    out = vf.find_mistakes(pts, placed, ROOMS)
    assert out["findings"] == [] and {t["why"] for t in out["thin"]} == {"around"}


def test_an_empty_floor_id_is_unknown_not_another_floor():
    from custom_components.padspan_ha import vacuum_findings as vf
    pts = _robot_points({"x": (3.0, 3.0, "main")})
    out = vf.find_mistakes(pts, {"x": {"x_m": 3.0, "y_m": 3.0, "floor_id": ""}}, ROOMS)
    assert out["findings"] == [] and [f["source"] for f in out["fine"]] == ["x"]


def test_findings_are_kept_until_the_points_change(monkeypatch):
    from custom_components.padspan_ha import vacuum_findings as vf
    from custom_components.padspan_ha.const import DATA_MODEL
    pts = _robot_points({"x": (3.0, 3.0, "main")})
    calls = {"n": 0}
    real = vf.find_mistakes

    def counted(*a):
        calls["n"] += 1
        return real(*a)
    monkeypatch.setattr(vf, "find_mistakes", counted)
    cal = SimpleNamespace(list_points=lambda: list(pts))
    mdl = SimpleNamespace(scanner_positions_m=lambda: {"x": {"x_m": 3.0, "y_m": 3.0, "floor_id": "main"}}, rf_barriers_m=lambda: [])
    h = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal, DATA_MODEL: mdl, vi.DATA_VACUUM: SimpleNamespace(data={"runs": []})}})

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    a = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result
    b = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result
    assert a == b and calls["n"] == 1
    pts.append({**pts[0], "id": "new"})
    asyncio.run(_ws(wsv.ws_vacuum_findings, h))
    assert calls["n"] == 2


def test_a_big_house_is_searched_coarse_then_fine():
    import time as _t
    from custom_components.padspan_ha import vacuum_findings as vf
    rooms = {"All": {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [20, 0], [20, 15], [0, 15]]}}
    rx = {f"r{i}": (1.0 + (i % 5) * 4.0, 1.0 + (i // 5) * 3.0, "main") for i in range(25)}
    pts = _robot_points(rx, n_side=20, step=0.75)                        # 400 spots, 25 receivers
    placed = {k: {"x_m": v[0], "y_m": v[1], "floor_id": "main"} for k, v in rx.items()}
    # This process's CPU time, not the wall clock: a machine busy with the rest of the suite (-n auto) took
    # over 10 s of wall clock for a few seconds of work.
    t0 = _t.process_time()
    out = vf.find_mistakes(pts, placed, rooms)
    assert _t.process_time() - t0 < 10 and out["findings"] == []


def test_robot_points_are_never_held_out_test_spots():
    src = (CC / "heldout.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    loop = src[src.index("    for i, p in enumerate(pts):\n        # A room walk is training data only"):]
    loop = loop[:loop.index("spots.append(i)")]
    assert "if _is_robot(p):\n            continue" in loop


# ── phase 3 (2026-11-24): the owner's choice, and the research fixes ───────

def test_no_run_starts_before_the_owner_picks_how_points_are_used(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, use=None)
    conn, _ = asyncio.run(_start_and_wait(h))
    assert conn.error[0] == "no_use" and rob.log == [] and vs.data["runs"] == []
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium")).result
    assert r["robot"]["level"] == "medium" and r["use_change"] is None          # the first pick changes nothing earlier


def _beside_owner(items):
    """How many robot points or stops lie within vacuum_use.GAP_M of the owner's point: Light and Medium add none
    there (a covered spot)."""
    return sum(1 for p in items if math.dist((p["x_m"], p["y_m"]), (OWNER_POINT["x_m"], OWNER_POINT["y_m"])) <= vu.GAP_M)


def test_medium_adds_half_weight_points_only_where_no_point_is_near(monkeypatch, fast):
    # "Fill gaps, count them less" before the slider reads as Medium: half weight, and only in a gap.
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, use="fill")
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    added = list(cal.added)
    assert added and all(p["weight"] == 0.5 and p["device_height_m"] == 0.1 for p in added)
    assert _beside_owner(added) == 0 and _beside_owner(run["stops"]) > 0      # nothing beside the owner's point
    assert run["level"] == "medium" and run["kept"] == len(run["stops"]) - run["added"]


def test_light_adds_quarter_weight_points_only_in_thin_rooms(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, use=None)
    vs.data["robot"]["level"] = "light"
    cal.points += [{"id": f"own{i}", "label": "By the sink", "room": "Kitchen", "floor_id": "main", "x_m": 1, "y_m": 1}
                   for i in range(3)]
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    added = list(cal.added)
    assert added and "Kitchen" not in {p["room"] for p in added}            # the Kitchen has 3 points already
    assert all(p["weight"] == 0.25 for p in added) and _beside_owner(added) == 0
    kitchen = [s for s in run["stops"] if s["room"] == "Kitchen"]
    assert kitchen and all(s["point_id"] is None for s in kitchen)


def test_find_mistakes_and_wifi_only_adds_nothing_and_keeps_every_stop(monkeypatch, fast):
    rob = _Valetudo(wifi=_wifi_status)
    h, vs, cal, _ = _house_with(monkeypatch, rob, use="none")
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    assert cal.added == [] and run["added"] == 0 and run["kept"] == len(run["stops"]) > 0
    assert len(vs.data["wifi"]["readings"]) == len(run["stops"])
    from custom_components.padspan_ha import vacuum_use as vu
    pts = vu.stops_as_points(vs.data["runs"], set())
    assert len(pts) == len(run["stops"]) and all(p["label"].startswith(f"[robot] {run['id']} ") for p in pts)
    assert all(isinstance(r["mean_rssi"], float) for p in pts for r in p["scanner_readings"])


def test_a_changed_choice_says_what_it_would_do_and_applies_as_one_undoable_step(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, use="full")
    vs.data["robot"]["level_left"] = "heavy"
    asyncio.run(_start_and_wait(h, "Kitchen"))
    n = len(cal.added)
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off")).result
    assert r["use_change"] == {"add": 0, "remove": n, "reweight": 0, "old_runs": 0, "legacy": 0, "by_hand": 0}
    assert len([p for p in cal.points if p["label"].startswith("[robot]")]) == n   # nothing changed yet
    done = asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result
    assert done["done"] == {"added": 0, "removed": n} and not [p for p in cal.points if p["label"].startswith("[robot]")]
    assert OWNER_POINT in cal.points and done["robot"]["applied"]["from"] == "heavy"
    back = asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h, undo=True)).result
    assert back["robot"]["level"] == "heavy" and back["done"]["added"] == n
    assert len([p for p in cal.points if p["label"].startswith("[robot]")]) == n and OWNER_POINT in cal.points
    left = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium")).result
    assert left["use_change"] is not None
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h, leave=True)).result["use_change"] is None


def test_each_run_measures_its_effect_on_the_owners_own_test_spots(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    scores = iter([{"knn": {"rooms_right_pc": 80, "median_error_m": 1.4, "spots": 12}},
                   {"knn": {"rooms_right_pc": 86, "median_error_m": 1.1, "spots": 12}}])
    h.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(async_heldout=AsyncMock(side_effect=lambda age: next(scores)))
    asyncio.run(_start_and_wait(h, "Kitchen"))
    acc = vs.data["runs"][-1]["accuracy"]
    assert acc["before"]["knn"]["rooms_right_pc"] == 80 and acc["after"]["knn"]["rooms_right_pc"] == 86


def test_the_sampler_counts_every_packet_where_home_assistant_can(monkeypatch):
    import sys
    from custom_components.padspan_ha.vacuum_sampler import StopSampler, samples_bucket
    got = {}

    def reg(hass, cb, address):
        got["cb"], got["address"] = cb, address
        return lambda: got.update(gone=True)
    import homeassistant.components as hac
    fake = SimpleNamespace(async_register_advertisement_callback=reg)
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", fake)
    monkeypatch.setattr(hac, "bluetooth", fake, raising=False)
    s = StopSampler(SimpleNamespace(), "aa:bb:cc:dd:ee:ff")
    s.start()
    assert s.mode == "every" and got["address"] == "AA:BB:CC:DD:EE:FF"
    for _ in range(25):                                                   # identical packets: each one counted
        got["cb"](SimpleNamespace(source="scanner_a", rssi=-61))
    s.stop()
    assert got.get("gone") and len(s.samples["scanner_a"]) == 25
    merged = s.merged([{"source": "scanner_a", "rssi_samples": [-60.0] * 3}, {"source": "scanner_b", "rssi_samples": [-70.0] * 4}])
    assert {r["source"]: len(r["rssi_samples"]) for r in merged} == {"scanner_a": 25, "scanner_b": 4}
    assert [samples_bucket(n) for n in (1, 5, 20, 40)] == ["rx_samples_0_2", "rx_samples_3_9", "rx_samples_10_29", "rx_samples_30_plus"]


def test_the_sampler_polls_the_scanners_on_older_home_assistant(monkeypatch):
    import sys
    from custom_components.padspan_ha.vacuum_sampler import StopSampler
    import homeassistant.components as hac
    fake_bt = SimpleNamespace()                                           # no every-packet callback
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", fake_bt)
    monkeypatch.setattr(hac, "bluetooth", fake_bt, raising=False)
    tick = {"t": 100.0}
    sc = SimpleNamespace(source="scanner_a",
                         discovered_devices_and_advertisement_data={"AA:BB:CC:DD:EE:FF": (object(), SimpleNamespace(rssi=-58))},
                         discovered_device_timestamps={})
    manager = SimpleNamespace(async_current_scanners=lambda: [sc])
    monkeypatch.setitem(sys.modules, "habluetooth", SimpleNamespace(get_manager=lambda: manager))
    s = StopSampler(SimpleNamespace(), "AA:BB:CC:DD:EE:FF")
    s.start()
    assert s.mode == "poll"
    for t in (100.0, 100.0, 101.2, 101.2, 102.3):                         # a time seen again is the same packet
        sc.discovered_device_timestamps["AA:BB:CC:DD:EE:FF"] = t
        s.poll()
    assert s.samples == {"scanner_a": [-58.0, -58.0, -58.0]}
    del tick


def test_a_robot_that_moved_during_the_stop_keeps_no_point(monkeypatch, fast):
    def wifi(rob):
        rob.drift = True                     # read during the stop: after it, the robot is 20 cm off
        return _wifi_status(rob)
    rob = _Valetudo(wifi=wifi)
    real = rob.call

    async def nudged(hass, base, method, path, body=None, auth=None):
        if path == vr.MAP_PATH and getattr(rob, "drift", False) and rob.target:
            rob.target, rob.drift = (rob.target[0] + 20.0, rob.target[1]), False
        return await real(hass, base, method, path, body, auth)
    rob.call = nudged
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Pantry"))
    run = vs.data["runs"][-1]
    assert run["added"] == 0 and run["skipped"] == 1 and cal.added == []


@pytest.mark.parametrize("status", ["cleaning", "manual_control", "paused"])
def test_someone_else_taking_the_robot_ends_the_run_sending_nothing(monkeypatch, fast, status):
    rob = _Valetudo(status_after=(2, status))
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "taken_over" and rob.sent(vr.CONTROL_PATH) == [] and rob.gotos == 2


def test_a_spot_it_cannot_reach_is_skipped_on_a_transient_error(monkeypatch, fast):
    rob = _Valetudo()
    real = rob.call

    async def first_unreachable(hass, base, method, path, body=None, auth=None):
        out = await real(hass, base, method, path, body, auth)
        if path == vr.ATTRS_PATH and rob.gotos == 1:
            return [{"__class": "StatusStateAttribute", "value": "error", "flag": "none",
                     "error": {"severity": {"kind": "transient", "level": "warning"}, "subsystem": "navigation",
                               "message": "Cannot reach target"}},
                    {"__class": "BatteryStateAttribute", "level": 80, "flag": "discharging"}]
        return out
    rob.call = first_unreachable
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["skipped"] == 1 and run["added"] == run["spots"] - 1


def test_a_permanent_error_still_ends_the_run(monkeypatch, fast):
    rob = _Valetudo(status_error_at=2)
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h))
    assert vs.data["runs"][-1]["state"] == "failed"


def test_a_robot_settled_near_its_target_in_the_room_is_at_its_stop(monkeypatch, fast):
    rob = _Valetudo()
    real = rob.call

    async def short(hass, base, method, path, body=None, auth=None):
        if path == vr.GOTO_PATH:
            body = {"action": "goto", "coordinates": {"x": body["coordinates"]["x"] - 50, "y": body["coordinates"]["y"]}}
            out = await real(hass, base, method, path, body, auth)
            rob.wanted = True
            return out
        return await real(hass, base, method, path, body, auth)
    rob.call = short                                                          # it always stops 50 cm short
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    h.data[DOMAIN]["fabric"] = SimpleNamespace(rooms_flat=lambda: {
        "Pantry": {"type": "poly", "floor_id": "main", "points_m": [[1.0, 4.1], [2.2, 4.1], [2.2, 5.1], [1.0, 5.1]]}})
    from custom_components.padspan_ha.const import DATA_FABRIC
    h.data[DOMAIN][DATA_FABRIC] = h.data[DOMAIN].pop("fabric")
    monkeypatch.setattr(vr, "GOTO_TIMEOUT_S", 5.0)
    asyncio.run(_start_and_wait(h, "Pantry"))
    run = vs.data["runs"][-1]
    assert run["added"] == 1 and run["skipped"] == 0                         # the stop made, short of its target


def test_a_map_made_again_since_the_import_is_refused(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    vs.data["link"]["dock"] = {"x_m": 7.0, "y_m": 3.5}                     # 0.5 m from where the map has it
    conn, _ = asyncio.run(_start_and_wait(h))
    assert conn.error[0] == "map_changed" and "import it again" in conn.error[1] and rob.sent(vr.GOTO_PATH) == []
    assert "lose its map" in conn.error[1]                                  # why: a wiped map (2026-11-27)
    # The card says so before Start is pressed: the status that reads the rooms reads the dock too.
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result["map_check"] == "map_changed"
    vs.data["link"]["dock"] = {"x_m": 7.5, "y_m": 3.5}
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result["map_check"] is None
    rob2 = _Valetudo()
    rob2.vmap = {**_house(), "entities": [e for e in _house()["entities"] if e["type"] != "charger_location"]}
    h2, vs2, cal2, _ = _house_with(monkeypatch, rob2)
    assert asyncio.run(_start_and_wait(h2))[0].error[0] == "no_dock"
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_status, h2, rooms=True)).result["map_check"] == "no_dock"


def test_spots_keep_clear_of_no_go_areas_virtual_walls_and_obstacles():
    vmap = _house()
    # A no-go area over the Hall's left half, a virtual wall across the Kitchen, an obstacle in it.
    vmap["entities"] = vmap["entities"] + [
        {"type": "no_go_area", "points": [81 * PS, 1 * PS, 120 * PS, 1 * PS, 120 * PS, 80 * PS, 81 * PS, 80 * PS]},
        {"type": "virtual_wall", "points": [1 * PS, 40 * PS, 79 * PS, 40 * PS]},
        {"type": "obstacle", "points": [20 * PS, 20 * PS]},
    ]
    plan = vr.plan_spots(vmap)
    assert plan["spots"]
    for s in plan["spots"]:
        x, y = s["x"] / 100, s["y"] / 100
        assert not (s["room"] == "Hall" and 81 * PS / 100 <= x <= 120 * PS / 100)
        assert abs(y - 40 * PS / 100) > vr.WALL_CLEAR_M or not (0 < x < 4)
        assert math.hypot(x - 1.0, y - 1.0) > vr.WALL_CLEAR_M


def test_a_valetudo_timer_firing_soon_is_said_never_a_refusal(monkeypatch, fast):
    from datetime import datetime, timezone
    now = datetime(2026, 11, 24, 18, 0, tzinfo=timezone.utc)                 # a Tuesday: dow 2
    timers = {"t1": {"enabled": True, "dow": [2], "hour": 19, "minute": 30}, "t2": {"enabled": False, "dow": [2], "hour": 18, "minute": 10},
              "t3": {"enabled": True, "dow": [3], "hour": 1, "minute": 0}}
    assert vr.timer_soon(timers, now) == "2026-11-24T19:30:00+00:00"
    assert vr.timer_soon({"t": {"enabled": True, "dow": [2], "hour": 21, "minute": 0}}, now) is None
    rob = _Valetudo()
    rob.timers = {"t": {"enabled": True, "dow": list(range(7)), "hour": (datetime.now(timezone.utc).hour + 1) % 24, "minute": 0}}
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Pantry"))
    assert vs.data["runs"][-1]["timer_soon"] and vs.data["runs"][-1]["state"] == "finished"


def test_robot_points_carry_their_tag_height_into_the_path_loss_fit():
    from unittest.mock import MagicMock
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    store = CalibrationStore.__new__(CalibrationStore)
    store.hass = MagicMock()
    store.hass.data = {}
    model = MagicMock()
    model.scanner_positions_m.return_value = {"sc1": {"x_m": 0.0, "y_m": 0.0}}
    model.scanner_absolute_z_m.return_value = {"sc1": 2.4}
    model.floor_base_elevations_m.return_value = {"main": 0.0}
    store._model = model
    rows = [(3.0, -62.0), (6.0, -70.0), (9.0, -75.0)]

    def pts(h, w=1.0):
        return [{"id": f"p{i}", "x_m": d, "y_m": 0.0, "floor_id": "main", "weight": w,
                 **({"device_height_m": h} if h is not None else {}),
                 "scanner_readings": [{"source": "sc1", "mean_rssi": r}]} for i, (d, r) in enumerate(rows)]
    store.data = {"points": pts(None)}
    carried = store.fit_path_loss("sc1")
    store.data = {"points": pts(0.1)}
    on_floor = store.fit_path_loss("sc1")
    assert carried != on_floor                                              # 2.3 m up, not 1.4: another slant
    store.data = {"points": pts(0.1, w=0.5)}
    assert store.fit_path_loss("sc1") == on_floor                           # one weight for all: the same fit


def test_only_robot_points_weigh_in_the_path_loss_fit_the_owners_weights_never_did():
    """The owner's own points carry k-NN weights (1.5 to 5 on a real house) that never fed the path-loss fit; the
    robot's choice (vacuum_use.py) must not start feeding them: a weight changes the fit only on a [robot] point."""
    from unittest.mock import MagicMock
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    store = CalibrationStore.__new__(CalibrationStore)
    store.hass = MagicMock()
    store.hass.data = {}
    model = MagicMock()
    model.scanner_positions_m.return_value = {"sc1": {"x_m": 0.0, "y_m": 0.0}}
    model.scanner_absolute_z_m.return_value = {"sc1": 2.4}
    model.floor_base_elevations_m.return_value = {"main": 0.0}
    store._model = model
    rows = [(3.0, -62.0, 1.0), (6.0, -70.0, 5.0), (9.0, -79.0, 1.0), (12.0, -80.0, 2.5)]

    def pts(label, heavy):
        return [{"id": f"p{i}", "x_m": d, "y_m": 0.0, "floor_id": "main", "label": label, "weight": w if heavy else 1.0,
                 "scanner_readings": [{"source": "sc1", "mean_rssi": r}]} for i, (d, r, w) in enumerate(rows)]
    store.data = {"points": pts("Kitchen", True)}
    owner_heavy = store.fit_path_loss("sc1")
    store.data = {"points": pts("Kitchen", False)}
    owner_plain = store.fit_path_loss("sc1")
    assert owner_heavy == owner_plain                                       # the owner's weights: no effect, as before
    store.data = {"points": pts("[robot] rr_1 Kitchen (tag 0.1 m above the floor)", True)}
    robot_heavy = store.fit_path_loss("sc1")
    store.data = {"points": pts("[robot] rr_1 Kitchen (tag 0.1 m above the floor)", False)}
    assert robot_heavy != store.fit_path_loss("sc1")                         # a robot point's weight does


def test_the_choice_and_the_fixes_are_counted_in_closed_words():
    from custom_components.padspan_ha import telemetry as T
    for w in ("taken_over", "rx_samples_0_2", "rx_samples_30_plus", "sampled_every", "sampled_poll",
              "level_off", "level_light", "level_medium", "level_heavy"):
        assert T.event_allowed(f"robot_run:{w}")
    for w in ("off", "light", "medium", "heavy"):
        assert T.event_allowed(f"robot_level:{w}")
    assert not T.event_allowed("robot_level:Kitchen") and not T.event_allowed("robot_level:0.5")


# ── Wi-Fi while it cleans (vacuum_moving.py, 2026-11-25) ───────────────────
# The owner: "the roaming/working robovac can also give wifi data, selectable, and a far lower weight than
# standing still vac". Off by default; read only while Valetudo says cleaning, moving or returning; never a
# command; a reading only with a position read close to its Wi-Fi; kept apart from the stops.

from custom_components.padspan_ha import vacuum_moving as vm  # noqa: E402


def _cleaning(monkeypatch, status="cleaning", wifi=_wifi_status, on=True, bumps=None):
    rob = _Valetudo(wifi=wifi, status_after=(0, status))
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    saves: list = []
    vs.store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda fn, delay: saves.append((fn(), delay)))
    vs.data["link"]["enabled"] = True
    vs.data["robot"]["wifi_moving"] = on
    monkeypatch.setattr(vm, "SAMPLE_EVERY_S", 0.0)
    if bumps is not None:
        from custom_components.padspan_ha import telemetry as T
        monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: bumps.append(ev) or True)
    return rob, h, vs, saves


async def _round(vs, t_pos, xy, to_m=None):
    """One round after a tick, given the link its xy was worked out through (the store's own as it is, unless said)."""
    mw = vm.moving_for(vs)
    mw.after_tick(t_pos, xy, to_m or (vs.data.get("link") or {}).get("to_m"))
    if mw._task is not None:
        await mw._task
    return mw


def test_moving_wifi_is_off_by_default_and_reads_nothing(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch, on=False)
    assert vi._default_data()["robot"].get("wifi_moving") is None          # nothing chosen for the owner
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert rob.log == [] and not vs.data["wifi"].get("moving")
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert st["robot"]["wifi_moving"] is False and st["robot"]["wifi_moving_n"] == 0


def test_the_switch_is_stored_per_house_by_the_admin_only_command(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch, on=False)
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, wifi_moving=True))
    assert conn.error is None and vs.data["robot"]["wifi_moving"] is True and conn.result["robot"]["wifi_moving"] is True
    vs.store.async_save.assert_awaited()
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, wifi_moving=False))
    assert vs.data["robot"]["wifi_moving"] is False
    src = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    head = src[src.index('"type": "padspan_ha/vacuum_robot_set"'):src.index("async def ws_vacuum_robot_set")]
    assert 'vol.Optional("wifi_moving"): bool' in head and "@websocket_api.require_admin" in head


def test_while_it_cleans_wifi_and_position_are_read_together_and_kept_as_moving(monkeypatch):
    rob, h, vs, saves = _cleaning(monkeypatch)
    t = time.time()
    asyncio.run(_round(vs, t, (1.0, 2.0)))
    # The tick's own position for the first (no map read), then Wi-Fi and the map back to back for the second.
    assert [p for _, p, _ in rob.log] == [vr.ATTRS_PATH, vr.WIFI_PATH, vr.WIFI_PATH, vr.MAP_PATH]
    mv = vs.data["wifi"]["moving"]
    assert len(mv) == 2 and all(r["kind"] == "moving" and r["weight"] == vr.MOVING_WEIGHT == 0.1 for r in mv)
    assert set(mv[0]) == {"kind", "weight", "ts", "x_m", "y_m", "floor_id", "room", "signal", "bssid", "frequency", "state"}
    assert (mv[0]["x_m"], mv[0]["y_m"], mv[0]["floor_id"]) == (1.0, 2.0, "main")
    assert (mv[1]["x_m"], mv[1]["y_m"]) == (7.5, 3.5)                       # where the map put it: the dock's corner
    assert mv[0]["signal"] == round(-40 - rob.pos[0] / 100) and mv[0]["bssid"] == "aa:bb:cc:00:11:22"
    assert mv[0]["frequency"] == "5ghz" and mv[0]["state"] == "connected" and t - 1 <= mv[0]["ts"] <= time.time() + 1
    assert "HomeNet" not in repr(vs.data["wifi"])                            # the SSID is not kept
    assert vs.data["wifi"]["robot_ip"] == "192.168.1.50"
    assert saves and all(d == vi.SAVE_DELAY_S == 60 for _, d in saves)        # one delayed write, not one per reading
    vs.store.async_save.assert_not_awaited()


@pytest.mark.parametrize("status", ["moving", "returning"])
def test_moving_and_returning_are_read_too(monkeypatch, status):
    rob, h, vs, _ = _cleaning(monkeypatch, status=status)
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert len(vs.data["wifi"]["moving"]) == 2


@pytest.mark.parametrize("status", ["docked", "idle", "paused", "manual_control", "error"])
def test_docked_or_idle_only_its_status_is_asked_and_not_again_for_a_minute(monkeypatch, status):
    rob, h, vs, _ = _cleaning(monkeypatch, status=status)
    mw = asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert [p for _, p, _ in rob.log] == [vr.ATTRS_PATH] and not vs.data["wifi"].get("moving")
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert len(rob.log) == 1                                                 # the next ticks ask nothing
    mw._idle_until = 0.0
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert len(rob.log) == 2 and vm.IDLE_CHECK_S == 60.0


def test_moving_wifi_never_sends_the_robot_a_command(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch)
    for _ in range(3):
        asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert rob.log and {m for m, _, _ in rob.log} == {"GET"} and {b for _, _, b in rob.log} == {None}
    assert {p for _, p, _ in rob.log} <= {vr.ATTRS_PATH, vr.WIFI_PATH, vr.MAP_PATH}
    src = (CC / "vacuum_moving.py").read_text(encoding="utf-8")
    assert '"PUT"' not in src and "GOTO_PATH" not in src and "CONTROL_PATH" not in src
    assert src.count("vr.robot_call(") == 1                                  # the one checked path to the robot


def test_a_position_not_fresh_beside_its_wifi_is_skipped(monkeypatch):
    bumps: list = []
    rob, h, vs, _ = _cleaning(monkeypatch, bumps=bumps)
    asyncio.run(_round(vs, time.time() - vm.FRESH_S - 2, (1.0, 2.0)))       # the tick's position 5 s old
    mv = vs.data["wifi"]["moving"]
    assert len(mv) == 1 and (mv[0]["x_m"], mv[0]["y_m"]) == (7.5, 3.5)         # only the one read with its own map
    assert "robot_wifi:moving_skipped" in bumps and vm.FRESH_S == 3.0

    # The tick's position 4 s before the Wi-Fi was read: skipped; half a second: kept.
    clock = {"t": 1000.0}
    monkeypatch.setattr(vm.time, "time", lambda: clock["t"])
    mw = vm.moving_for(vs)
    asyncio.run(mw._sample(1000.0 - 4.0, (1.0, 2.0)))
    asyncio.run(mw._sample(1000.0 - 0.5, (2.0, 2.0)))
    assert [r["x_m"] for r in vs.data["wifi"]["moving"]] == [7.5, 2.0]


def test_a_reading_whose_link_changed_while_it_was_read_is_skipped(monkeypatch):
    """A floor moved (floor_stack.py) while a reading was on its way: its place was worked out through the link the
    floor left, and no move or Undo would carry it, so it is skipped; through the link as it is, kept."""
    bumps: list = []
    rob, h, vs, _ = _cleaning(monkeypatch, bumps=bumps)
    mw = vm.moving_for(vs)
    old = list(vs.data["link"]["to_m"])
    vs.data["link"] = {**vs.data["link"], "to_m": [v + (0.4 if i == 2 else 0.0) for i, v in enumerate(old)]}
    asyncio.run(mw._sample(time.time(), (1.0, 2.0), old))
    assert not vs.data["wifi"].get("moving") and "robot_wifi:moving_skipped" in bumps
    asyncio.run(mw._sample(time.time(), (1.4, 2.0), list(vs.data["link"]["to_m"])))
    assert [r["x_m"] for r in vs.data["wifi"]["moving"]] == [1.4]


def test_a_tick_whose_link_changed_before_its_round_is_given_the_ticks_own_link(monkeypatch):
    """Final check C1 (2026-12-22): the store's tick works the robovac's place out through its link, then saves (its
    walker's point) before the round starts; a floor moved meanwhile. The round is handed the tick's own link, never the
    one read after: the tick's place is skipped, the next read through the link as it is kept."""
    bumps: list = []
    rob, h, vs, _ = _cleaning(monkeypatch, bumps=bumps)
    old = list(vs.data["link"]["to_m"])
    vs.data["link"] = {**vs.data["link"], "to_m": [v + (0.4 if i == 2 else 0.0) for i, v in enumerate(old)]}
    asyncio.run(_round(vs, time.time(), (1.0, 2.0), old))
    assert [(r["x_m"], r["y_m"]) for r in vs.data["wifi"]["moving"]] == [(7.9, 3.5)] and "robot_wifi:moving_skipped" in bumps


def test_a_camera_link_reads_the_map_for_every_reading(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch)
    vs.data["link"]["read"] = "camera_png"
    calls = []
    monkeypatch.setattr(vs, "async_read_payload", AsyncMock(return_value=rob.vmap), raising=False)
    monkeypatch.setattr(vm.MovingWifi, "after_tick", lambda self, t, xy, to_m: calls.append((t, xy, to_m)))
    asyncio.run(vs.async_tick())
    assert calls and calls[0][0] is None                                     # a camera's picture: no time to pair with
    vs.data["link"]["read"] = "url"
    asyncio.run(vs.async_tick())
    assert isinstance(calls[1][0], float) and abs(calls[1][0] - time.time()) < 5 and calls[1][1] == pytest.approx((7.5, 3.5))
    assert calls[1][2] == vs.data["link"]["to_m"], "the link the tick worked its place out through"


def test_no_reading_during_a_room_location_run(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch)
    h.data[DOMAIN][vr.DATA_RUN] = SimpleNamespace(running=True, _starting=False)
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert rob.log == []
    h.data[DOMAIN][vr.DATA_RUN] = SimpleNamespace(running=False, _starting=True)
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert rob.log == [] and not vs.data["wifi"].get("moving")
    h.data[DOMAIN][vr.DATA_RUN] = SimpleNamespace(running=False, _starting=False)
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert len(vs.data["wifi"]["moving"]) == 2


def test_a_run_starting_between_two_readings_ends_the_round(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch)
    real = rob.call

    async def call(hass, base, method, path, body=None, auth=None):
        out = await real(hass, base, method, path, body, auth)
        if path == vr.WIFI_PATH:                                             # a run started after the first reading
            h.data[DOMAIN][vr.DATA_RUN] = SimpleNamespace(running=True, _starting=False)
        return out
    rob.call = call
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert [p for _, p, _ in rob.log] == [vr.ATTRS_PATH, vr.WIFI_PATH] and len(vs.data["wifi"]["moving"]) == 1


@pytest.mark.parametrize("change", ["link_off", "no_address", "not_valetudo"])
def test_nothing_is_read_without_a_linked_valetudo_robot(monkeypatch, change):
    rob, h, vs, _ = _cleaning(monkeypatch)
    if change == "link_off":
        vs.data["link"]["enabled"] = False
    elif change == "no_address":
        vs.data["link"]["read"], vs.data["link"]["ref"] = "camera_png", "camera.robot_map"
        vs.data["robot"]["url"] = ""
    else:
        vs.data["link"]["format"] = "attrs"
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert rob.log == []


def test_moving_readings_are_capped_apart_from_the_stops(monkeypatch):
    monkeypatch.setattr(vr, "MOVING_KEPT", 3)
    rob, h, vs, _ = _cleaning(monkeypatch)
    vs.data["wifi"]["readings"] = [{"run_id": "rr_1", "ts": 1.0, "x_m": 0.0, "y_m": 0.0, "floor_id": "main", "signal": -60},
                                   {"run_id": "rr_1", "ts": 2.0, "x_m": 1.0, "y_m": 0.0, "floor_id": "main", "signal": -61}]
    for i in range(4):
        asyncio.run(_round(vs, time.time(), (float(i), 2.0)))
    assert len(vs.data["wifi"]["moving"]) == 3 and len(vs.data["wifi"]["readings"]) == 2   # the stops never pushed out
    assert [r["x_m"] for r in vs.data["wifi"]["moving"]] == [7.5, 3.0, 7.5]                # the oldest dropped first
    assert vr.WIFI_KEPT == 2000


def test_the_real_cap_is_5000():
    assert vr.MOVING_KEPT == 5000 and vr.STOP_WEIGHT == 1.0 and vr.MOVING_WEIGHT == 0.1


def test_the_snapshot_stays_version_1_with_kind_and_weight_added(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch)
    vs.data["wifi"]["readings"] = [{"run_id": "rr_1", "ts": time.time() - 100, "x_m": 0.0, "y_m": 0.0, "floor_id": "main",
                                    "room": "Hall", "signal": -60, "bssid": None, "frequency": "2.4ghz", "state": "connected"}]
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    snap = vr.robot_wifi_snapshot(h)
    assert snap == asyncio.run(_ws(wsv.ws_robot_wifi_readings, h)).result
    assert snap["version"] == 1 and [r["kind"] for r in snap["readings"]] == ["stop", "moving", "moving"]
    assert [r["weight"] for r in snap["readings"]] == [1.0, 0.1, 0.1]
    assert [r["ts"] for r in snap["readings"]] == sorted(r["ts"] for r in snap["readings"])          # oldest first
    assert "kind" not in vs.data["wifi"]["readings"][0]                       # the stored stop itself untouched
    snap["readings"][1]["signal"] = 0
    assert vs.data["wifi"]["moving"][0]["signal"] != 0                         # copies
    doc = (CC / "vacuum_run.py").read_text(encoding="utf-8")                  # its docstring follows the __future__ import
    assert '"kind": "stop", "weight": 1.0' in doc and "MOVING_WEIGHT (0.1)" in doc and "A reading without kind" in doc


def test_failures_are_quiet_counts_only(monkeypatch):
    bumps: list = []
    from custom_components.padspan_ha import quiet_errors as Q
    rob, h, vs, _ = _cleaning(monkeypatch, wifi=None, bumps=bumps)            # no Wi-Fi capability: 404
    before = Q.COUNTS["vacuum_moving:read"]
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert not vs.data["wifi"].get("moving") and Q.COUNTS["vacuum_moving:read"] == before + 2
    assert bumps.count("robot_wifi:moving_failed") == 2
    rob2, h2, vs2, _ = _cleaning(monkeypatch, bumps=bumps)
    rob2.fail_reads = {1}                                                     # its status unanswered
    s0 = Q.COUNTS["vacuum_moving:status"]
    asyncio.run(_round(vs2, time.time(), (1.0, 2.0)))
    assert Q.COUNTS["vacuum_moving:status"] == s0 + 1 and not vs2.data["wifi"].get("moving")


def test_the_report_counts_moving_wifi_in_closed_words(monkeypatch):
    from custom_components.padspan_ha import telemetry as T
    for w in ("moving_on", "moving_read_1", "moving_read_100", "moving_read_1000", "moving_skipped", "moving_failed"):
        assert T.event_allowed(f"robot_wifi:{w}")
    assert not T.event_allowed("robot_wifi:moving_read_7") and not T.event_allowed("robot_wifi:192.168.1.50")
    bumps: list = []
    rob, h, vs, _ = _cleaning(monkeypatch, bumps=bumps)
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    asyncio.run(_round(vs, time.time(), (1.0, 2.0)))
    assert bumps.count("robot_wifi:moving_on") == 1                          # once a day
    assert bumps.count("robot_wifi:moving_read_1") == 1 and "robot_wifi:moving_read_100" not in bumps
    src = (CC / "vacuum_moving.py").read_text(encoding="utf-8")
    assert set(re.findall(r'self\._bump\(("[a-z_]+"|f"[^"]+")', src)) == {'"moving_on"', '"moving_failed"', '"moving_skipped"',
                                                                          'f"moving_read_{n}"'}
    assert "if n in READ_BUCKETS:" in src


def test_stopping_the_link_ends_a_round_going(monkeypatch):
    rob, h, vs, _ = _cleaning(monkeypatch)
    monkeypatch.setattr(vm, "SAMPLE_EVERY_S", 30.0)

    async def go():
        mw = vm.moving_for(vs)
        mw.after_tick(time.time(), (1.0, 2.0), vs.data["link"]["to_m"])
        while not vs.data["wifi"].get("moving"):
            await asyncio.sleep(0)
        task = mw._task
        vs.stop()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return task
    task = asyncio.run(go())
    assert task.cancelled() and len(vs.data["wifi"]["moving"]) == 1


# ── the robot ideas (2026-11-27): a tag fallen off, repeat visits, the heading ──
# From the research brief on ESPresense companion's robot survey (the same MOVA P10): its beacon came off
# mid-run and "every node's RSSI then stayed within ~1 dB while the robot moved up to 15 m"; the same spot
# measured morning and evening differed by 7-10 dB a receiver; heading moved inferred distance up to 2.9x.
# Then two adversarial reviews: every scenario they reproduced is a test here.

import copy  # noqa: E402
import itertools  # noqa: E402

from custom_components.padspan_ha import vacuum_use as vu  # noqa: E402


def _tag_on(rob, offset=0.0, fell_after=None, rx=RX4, jitter=None, lie_at=None, lying_rx=None):
    """The tag's readings where the robot stands (_riding). From go-to fell_after + 1 on (confirmation drives
    count as go-tos too), the tag lies where it fell (lie_at, else where the robot stood then), heard only by
    lying_rx when given, and its readings no longer change with the robot. jitter: {go-to: {receiver: dB}}."""
    lying = {}

    def samples(hass, tag, window):
        x, y = rob.pos[0] / 100, rob.pos[1] / 100
        hear = rx
        if fell_after is not None and rob.gotos > fell_after:
            x, y = lying.setdefault("at", lie_at or (x, y))
            hear = {k: v for k, v in rx.items() if lying_rx is None or k in lying_rx}
        j = (jitter or {}).get(rob.gotos, {})
        return [{"source": s, "rssi_samples": [round(-45 - 25 * math.log10(max(0.3, math.hypot(x - a, y - b))) + offset
                                                     + j.get(s, 0.0), 1)] * 12}
                for s, (a, b) in hear.items()]
    return samples


def _bumps(monkeypatch):
    from custom_components.padspan_ha import telemetry as T
    got: list = []
    monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: got.append(ev) or True)
    return got


def _stop(x, y, rssi, room="Kitchen", map_id="m1", floor="main"):
    return vu.stop_record(x, y, floor, room, "2026-11-27T10:00:00+00:00", "2026-11-27T10:00:20+00:00",
                          [{"source": s, "rssi_samples": [v] * 10} for s, v in rssi.items()], map_id=map_id)


def _xy(spots):
    return [(round(s["x"] / 100, 3), round(s["y"] / 100, 3)) for s in spots]


def _robot_pts(cal):
    return [p for p in cal.points if str(p.get("label") or "").startswith("[robot]")]


def _spot_sums(cal, runs):
    """Each spot group's live visits: (sum of weights, the run weight each stands for)."""
    live = {r["id"] for r in runs if not r.get("undone")}
    out: dict = {}
    for p in _robot_pts(cal):
        if p.get("robot_spot") and vu.owner_of(p) in live:
            w, base = out.get(p["robot_spot"], (0.0, set()))
            out[p["robot_spot"]] = (w + p["weight"], base | {p["robot_weight"]})
    return out


def _sums_hold(cal, runs):
    for g, (w, base) in _spot_sums(cal, runs).items():
        assert len(base) == 1 and w == pytest.approx(next(iter(base)), abs=1e-9), (g, w, base)


# ── how two stops compare, and the watch ──

BASE = {"a": -60.0, "b": -70.0, "c": -75.0, "d": -82.0}


def _moved(k):
    """Readings 6 dB apart a step: the tag riding the robot."""
    return {"a": -60.0 - 6 * k, "b": -70.0 + 6 * k, "c": -75.0 - 3 * k, "d": -82.0 + 3 * k}


def test_two_stops_compare_three_ways():
    cmp = lambda a, b: vu.compare(_stop(1, 1, a), _stop(4, 1, b))[0]       # noqa: E731
    near = {k: v + 1.5 for k, v in BASE.items()}
    assert cmp(BASE, near) == vu.UNCHANGED
    assert cmp(BASE, {**near, "c": -77.5}) == vu.UNSURE                     # one of four off: it cannot tell
    assert cmp(BASE, {**near, "c": -77.0}) == vu.UNSURE                     # exactly 2.0 dB is not "within" (fourth review)
    assert vu.compare(_stop(1, 1, BASE), _stop(4, 1, {**BASE, "c": -77.0}))[2] == 1
    assert cmp(BASE, {**near, "c": -77.5, "d": -85.0}) == vu.MOVED          # two of four: moved
    five = {**BASE, "e": -78.0}
    assert cmp(five, {**five, "c": -79.0}) == vu.UNCHANGED                  # one in five may be shadowed
    assert cmp(five, {**five, "c": -79.0, "d": -85.0}) == vu.UNSURE
    assert cmp(five, {**five, "a": -66.0, "c": -79.0, "d": -85.0}) == vu.MOVED
    two = {"a": -60.0, "b": -70.0}
    assert cmp(two, two) == vu.UNCHANGED                                    # two receivers: both stayed, suspect
    assert cmp(two, {"a": -64.0, "b": -66.0}) == vu.MOVED                   # both moved
    assert cmp(two, {"a": -64.0, "b": -70.5}) == vu.UNSURE
    assert cmp(two, {"a": -60.0}) is None                                   # one receiver in common: no comparison
    assert cmp({**two, "c": -70.0, "d": -71.0}, {**two, "x": -70.0, "y": -71.0}) is None   # two of six: not comparable
    # A short stop: receivers it heard too few times to compare on are no sign of another place (2026-12-14).
    short = _stop(4, 1, two)
    short["readings"] += [{"source": s, "rssi_samples": [-70.0] * 3, "median": -70.0, "se": 1.0, "n": 3} for s in "cd"]
    assert vu.compare(_stop(1, 1, {**two, "c": -70.0, "d": -71.0}), short)[0] == vu.UNCHANGED
    assert vu.compare(_stop(1, 1, BASE), _stop(4, 1, near))[1] == 4


def test_the_watch_lets_a_stop_in_only_once_two_later_chains_moved_from_it():
    w = vu.TagWatch()
    a, b, c, d = (_stop(1.5 * k, 1.0, _moved(k)) for k in range(4))
    assert w.add(a) == ([], [], False) and w.add(b) == ([], [], False)
    assert w.add(c) == ([a], [], False) and w.add(d) == ([b], [], False)
    assert w.rest() == [c, d] and w.pending == []                           # never confirmed: in at the end, the tag counting as on


def test_cannot_tell_neither_links_nor_confirms():
    """Second review: "cannot tell" counted as "moved", so stops only two receivers heard went in."""
    w = vu.TagWatch()
    a = _stop(0.0, 1.0, BASE)
    w.add(a)
    for k in range(1, 4):                                                   # each shares one receiver with a: no comparison
        good, out, off = w.add(_stop(1.5 * k, 1.0, {f"x{k}": -60.0, f"y{k}": -70.0, "a": -60.0 - 6 * k}))
        assert a not in good
    assert a in w.rest()                                                    # never shown either way: in at the end, as on


def test_one_shadowed_receiver_never_confirms_and_one_chain_confirms_once():
    """Second review: a lying stop with one receiver 2.5 dB off differed from the two lying stops after it, and
    those two (one chain) let it in."""
    lie = {"a": -66.0, "b": -64.0, "c": -71.0, "d": -69.0}
    w = vu.TagWatch()
    s6 = _stop(6.0, 0.5, {**lie, "b": -66.5})                               # one receiver shadowed
    s7, s8 = _stop(6.0, 2.0, lie), _stop(7.5, 2.0, lie)
    w.add(s6)
    assert w.add(s7)[0] == [] and w.add(s8)[0] == []                        # "unsure": no confirmation
    # Even two receivers off: s7 and s8 are one chain, so they confirm s6 once.
    w = vu.TagWatch()
    s6 = _stop(6.0, 0.5, {**lie, "b": -66.5, "d": -71.5})
    w.add(s6)
    w.add(_stop(6.0, 1.0, lie))
    good, out, off = w.add(_stop(6.0, 1.5, lie))
    assert s6 not in good and not off and s6 in w.rest()                    # unconfirmed: in at the end, as on


def test_a_chain_waits_for_the_end_and_only_a_fall_leaves_it_out():
    """2026-12-15, the tag counts as on: a chain of unchanged readings is no proof the tag lies still, so its stops wait
    for the run's end and go in then, as a clean's readings do (until then they were left out). Only a fall leaves stops
    out: the chain that shows one, and every stop after the last one known to be taken with the tag on."""
    five = {**BASE, "e": -78.0}
    w = vu.TagWatch()
    a, b = _stop(1.0, 1.0, five), _stop(3.5, 1.0, {**five, "c": -79.0})    # 2.5 m apart, one in five off: a chain
    w.add(a)
    w.add(b)
    c, d = _stop(1.0, 4.0, {**_moved(3), "e": -66.0}), _stop(3.5, 4.0, {**_moved(5), "e": -90.0})
    assert w.add(c) == ([], [], False)
    assert w.add(d) == ([], [], False) and w.waiting() == [c, d]            # two chains moved from them: still waiting
    assert w.rest() == [a, b, c, d]                                         # no fall shown: in at the end
    w = vu.TagWatch()
    first = _stop(1.0, 1.0, BASE)
    w.add(first)
    w.add(_stop(2.5, 1.0, BASE))
    good, out, off = w.add(_stop(3.1, 1.0, BASE))                           # 2 m: the tag came off
    assert off and good == [] and len(out) == 3 and out[0] is first and w.pending == []
    # A fall after stops known to be taken with the tag on: they still go in, as a clean keeps them (robot_beacon._known).
    w = vu.TagWatch()
    on = [_stop(1.5 * k, 3.0, _moved(k)) for k in range(4)]
    let_in = []
    for st in on:
        let_in += w.add(st)[0]
    assert let_in == on[:2]
    lying = [_stop(1.5 * k, 1.0, BASE) for k in range(4, 7)]
    w.add(lying[0])
    w.add(lying[1])
    good, out, off = w.add(lying[2])
    assert off and on[2] not in good and lying[0] in out and w.rest() == []


def test_the_same_readings_close_together_are_no_chain():
    """2026-12-14: a tag riding the robot reads alike at two spots close together; a still beside a pause chained it
    and left it out for good. Only far apart is "unchanged" a sign of a tag lying still."""
    w = vu.TagWatch()
    a, b = _stop(1.0, 1.0, BASE), _stop(2.5, 1.0, BASE)                     # 1.5 m apart
    w.add(a)
    w.add(b)
    c, d = _stop(1.0, 4.0, _moved(3)), _stop(2.5, 4.0, _moved(5))
    assert w.add(c) == ([], [], False)
    assert w.add(d) == ([a, b], [], False)                                  # two later stops moved from both: in


def test_a_receiver_drifting_never_lets_a_lying_tag_in():
    on = _stop(0.0, 1.0, _moved(4))
    lying = {"a": -60.0, "b": -70.0, "c": -75.0}
    let_in, off = [], False
    w = vu.TagWatch()
    for s in (on, _stop(1.5, 1.0, lying), _stop(3.0, 1.0, {**lying, "b": -72.1}), _stop(3.0, 3.2, {**lying, "b": -71.0})):
        good, out, off = w.add(s)
        let_in += good
    # Not even the stop before the fall: its two confirmers both read the lying tag, only "unsure" about each
    # other (third review), so they are not two pieces of evidence. Left out, never a lying one in.
    assert off and let_in == [] and on in out
    w = vu.TagWatch()
    let_in, left = [], []
    for k in range(6):
        good, out, off = w.add(_stop(1.5 * k, 1.0, {**lying, "a": -60.0 - 1.1 * k}))
        let_in += good
        left += out
        if off:
            break
    # A slow drift no longer ends the run (stops 3 m apart differ 2.2 dB: not unchanged directly), and stops 1.5 m
    # apart are no chain (2026-12-14): nothing confirms one as it goes, and nothing shows a fall, so at the end every one
    # goes in, the tag counting as on (2026-12-15), as a clean's readings do.
    assert let_in == [] and left == [] and len(w.rest()) == 6


def test_confirmation_spots_are_far_heard_well_and_not_one_chain():
    waiting = [_stop(3.5, 3.5, _moved(0))]
    near = (_stop(3.5, 2.0, _moved(1)), {"x": 1})
    loud = (_stop(0.5, 0.5, {**_moved(2), "e": -80.0}), {"x": 2})
    same = (_stop(0.5, 3.0, {**_moved(2), "e": -80.0}), {"x": 3})          # reads as loud does: one chain with it
    other = (_stop(6.0, 0.5, _moved(5)), {"x": 4})
    assert vu.confirm_spots(waiting, [near, loud, same, other]) == [loud, other]
    assert vu.confirm_spots([], [near, loud, same, other]) == []           # nothing waiting: nowhere to go


# ── runs: a tag that moves with the robot, and one that does not ──

def test_a_tag_that_does_not_move_with_the_robot_ends_the_run_and_nothing_is_kept(monkeypatch, fast):
    """ESPresense's BeaconMovesWithRobot: a run whose readings do not change with position is ended, and
    nothing from it reaches calibration, Find mistakes or the run's record."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=0))
    bumps = _bumps(monkeypatch)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "beacon_off" and run["left_out"] >= 2 and run["spot"] < run["spots"]
    assert cal.added == [] and run["added"] == 0 and run["points"] == [] and run["stops"] == []
    assert cal.points == [OWNER_POINT] and vu.stops_as_points(vs.data["runs"], set()) == []
    assert rob.sent(vr.CONTROL_PATH)[-1] == {"action": "home"}
    assert bumps.count("robot_run:beacon_off") == 1 and "robot_run:finished" not in bumps
    card = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result["runs"][0]
    assert card["state"] == "beacon_off" and card["left_out"] == run["left_out"] and card["points_kept"] == 0


def test_a_tag_that_moves_with_the_robot_is_confirmed_to_the_last_stop(monkeypatch, fast):
    """At a normal end the robot drives back to spots it stood on to settle the last stops; those readings only
    settle, never go in: the points are exactly the planned spots, once each."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    bumps = _bumps(monkeypatch)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    spots = vr.plan_spots(_house())["spots"]
    assert run["state"] == "finished" and run["added"] == run["spots"] == len(cal.added) and not run.get("left_out")
    assert sorted((p["x_m"], p["y_m"]) for p in cal.added) == sorted(_xy(spots))
    assert sorted((s["x_m"], s["y_m"]) for s in run["stops"]) == sorted(_xy(spots))
    drives = bumps.count("robot_run:confirm_drive")
    assert 1 <= drives <= vu.CONFIRM and len(rob.sent(vr.GOTO_PATH)) == len(spots) + drives


def test_a_tag_that_falls_off_mid_run_keeps_only_what_came_before(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=4))
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    spots = vr.plan_spots(_house())["spots"]
    assert run["state"] == "beacon_off" and run["added"] == len(cal.added) == len(run["stops"]) <= 4
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(spots[:4]))
    assert run["added"] + run["left_out"] == run["spot"] - run["skipped"]
    assert vu.stops_as_points(vs.data["runs"], {p["id"] for p in cal.points}) == []


def test_one_receiver_shadowed_while_the_tag_lies_lets_none_of_it_in(monkeypatch, fast):
    """First review: the tag falls before go-to 6 and one receiver reads 2.2 dB low at go-to 8."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=5, jitter={8: {"rx_b": -2.2}}))
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "beacon_off"
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(vr.plan_spots(_house())["spots"][:5]))


def test_a_shadow_beside_the_fallen_tag_lets_none_of_it_in(monkeypatch, fast):
    """Second review: the tag lies between spots 5 and 6; at go-to 6 the robot is parked beside it and one of
    the four receivers reads 2.5 dB off."""
    spots = vr.plan_spots(_house())["spots"]
    mid = ((spots[4]["x"] + spots[5]["x"]) / 200, (spots[4]["y"] + spots[5]["y"]) / 200)
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=5, lie_at=mid, jitter={6: {"rx_c": -2.5}}))
    asyncio.run(_start_and_wait(h))
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(spots[:5]))


@pytest.mark.parametrize("rx", [{k: RX4[k] for k in ("rx_a", "rx_b", "rx_d")}, RX4], ids=["3-receivers", "4-receivers"])
def test_a_shadow_on_the_first_lying_stop_lets_none_of_it_in(monkeypatch, fast, rx):
    """Second review: the first stop heard from the fallen tag, one receiver 2.0 dB off, its next comparisons
    failing on noise: it went in before any chain formed."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=4, rx=rx, jitter={5: {"rx_b": -2.0}, 6: {"rx_a": 2.0}}))
    asyncio.run(_start_and_wait(h))
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(vr.plan_spots(_house())["spots"][:4]))


def test_a_tag_only_two_receivers_hear_once_fallen_shows_no_fall_so_it_counts(monkeypatch, fast):
    """Second review: the tag falls under furniture where only two receivers hear it. Two receivers can never show a
    fall (a link that ends a run needs FROZEN_MIN_RX), so since 2026-12-15, the tag counting as on, every stop goes in
    at the run's end, as a clean's readings would: the owner's rule, and its cost."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=3, lie_at=(7.0, 3.0), lying_rx=("rx_b", "rx_d")))
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and not run.get("left_out") and _held(run) == 0
    assert run["added"] == len(cal.added) == run["spot"] - run["skipped"]


def test_a_two_receiver_house_with_the_tag_on_the_floor_shows_no_fall_so_it_counts(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=0, rx={k: RX4[k] for k in ("rx_a", "rx_d")}))
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and not run.get("left_out") and run["added"] == len(run["stops"]) == run["spot"] - run["skipped"]
    assert len(rob.sent(vr.GOTO_PATH)) == run["spots"]                      # every stop in a chain: no drive back for nothing


def test_a_tag_lost_before_the_last_stops_is_found_by_the_drive_back(monkeypatch, fast):
    """Both reviews: the tag falls before the last two stops of a Kitchen run, 1.5 m apart, one receiver 2.1 dB off
    at the last; neither goes in, and the drive back to an earlier spot finds the tag lying."""
    spots = vr.plan_spots(_house(), "Kitchen")["spots"]
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=len(spots) - 2, jitter={len(spots): {"rx_b": -2.1}}))
    bumps = _bumps(monkeypatch)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(spots[:-2]))
    assert run["left_out"] >= 2 and run["state"] == "beacon_off" and bumps.count("robot_run:confirm_drive") >= 1
    card = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result["runs"][0]
    assert card["state"] == "beacon_off" and card["left_out"] == run["left_out"]


def test_a_one_spot_run_adds_its_stop(monkeypatch, fast):
    """A Pantry-only run (one spot): nothing to confirm it by and nowhere 2 m away to drive back to. Held for the owner's
    answer until 2026-12-15; since then the tag counts as on, and it goes in, asking nothing."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Pantry"))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["added"] == len(cal.added) == 1 and _held(run) == 0
    assert not run.get("unchecked") and not run.get("left_out") and "held_at" not in run


def test_a_tag_too_few_receivers_hear_to_compare_still_counts(monkeypatch, fast):
    """Every comparison shares one receiver: nothing can be told either way. Left out ("could not be checked") or held
    until 2026-12-15; since then the tag counts as on, and every stop goes in."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    calls = {"n": 0}

    def one_shared(hass, tag, window):
        calls["n"] += 1
        return [{"source": "rx_a", "rssi_samples": [-60.0] * 12}, {"source": f"rx_{calls['n']}", "rssi_samples": [-70.0] * 12}]
    monkeypatch.setattr(vi, "tag_samples", one_shared)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    # Never comparable, never shown either way: every stop in.
    assert len(cal.added) == run["added"] == run["spot"] - run["skipped"] > 0 and _held(run) == 0 and not run.get("left_out")
    # Heard fewer than 8 times by every receiver: nothing to compare at all, and in all the same.
    rob2 = _Valetudo()
    h2, vs2, cal2, _ = _house_with(monkeypatch, rob2)
    monkeypatch.setattr(vi, "tag_samples", lambda hass, tag, window: [{"source": s, "rssi_samples": r["rssi_samples"][:5]}
                                                                     for s, r in ((r["source"], r) for r in _riding(rob2))])
    asyncio.run(_start_and_wait(h2, "Kitchen"))
    run2 = vs2.data["runs"][-1]
    assert len(cal2.added) == run2["added"] == run2["spot"] - run2["skipped"] > 0 and _held(run2) == 0
    assert not run2.get("unchecked") and not run2.get("left_out")


def test_stop_keeps_every_stop_made(monkeypatch, fast):
    """Until 2026-12-15 the stops not yet confirmed were held for the owner's answer; the tag counts as on now."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    bumps = _bumps(monkeypatch)

    async def go():
        await _ws(wsv.ws_vacuum_run_start, h)
        eng = h.data[DOMAIN][vr.DATA_RUN]
        while vs.data["runs"][-1]["added"] < 2:
            await asyncio.sleep(0)
        await _ws(wsv.ws_vacuum_run_stop, h)
        await eng._task
    asyncio.run(go())
    run = vs.data["runs"][-1]
    made = bumps.count("robot_run:heading_kept")
    assert run["state"] == "stopped" and _held(run) == 0 and "robot_run:confirm_drive" not in bumps
    assert run["added"] == len(cal.added) == len(run["stops"]) == made and not run.get("left_out")


@pytest.mark.parametrize("status", ["cleaning", "paused"])
def test_a_takeover_keeps_every_stop_made(monkeypatch, fast, status):
    rob = _Valetudo(status_after=(5, status))
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    bumps = _bumps(monkeypatch)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "taken_over" and _held(run) == 0 and "robot_run:confirm_drive" not in bumps
    assert run["added"] == len(cal.added) == bumps.count("robot_run:heading_kept") and not run.get("left_out")


def test_a_crash_mid_run_leaves_no_undecided_stop_in_the_record(monkeypatch, fast):
    """Second review: stops were saved before the watch decided on them; after a power cut, Apply put them in."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=6))
    saved: list = []

    async def save(data):
        saved.append(copy.deepcopy(data))
    vs.store.async_save = save
    asyncio.run(_start_and_wait(h))
    mid = [d for d in saved if d["runs"] and d["runs"][-1]["state"] == "running" and d["runs"][-1]["spot"] >= 8]
    assert mid
    for d in mid:                                                           # every save a crash could leave behind
        stops = d["runs"][-1]["stops"]
        assert all(s["point_id"] for s in stops) and len(stops) == d["runs"][-1]["added"]
        assert set((s["x_m"], s["y_m"]) for s in stops) <= set(_xy(vr.plan_spots(_house())["spots"][:6]))
    # Home Assistant restarts from that save: the run is over, and a choice applied adds nothing new.
    vs.data = copy.deepcopy(mid[-1])
    h.data[DOMAIN].pop(vr.DATA_RUN, None)
    cal.points = [p for p in cal.points if p["id"] in {s["point_id"] for s in vs.data["runs"][-1]["stops"]} or p == OWNER_POINT]
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert st["runs"][0]["state"] == "interrupted"
    assert asyncio.run(vu.async_plan_change(vs.data["runs"], cal.points, {}, "heavy"))["add"] == 0


def test_the_robots_heading_is_kept_with_each_stop_as_data(monkeypatch, fast):
    rob = _Valetudo()                                    # its position carries metaData.angle 90
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    bumps = _bumps(monkeypatch)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    run = vs.data["runs"][-1]
    assert run["stops"] and all(s["heading"] == 90.0 and s["map_id"] == "m1" for s in run["stops"])
    assert bumps.count("robot_run:heading_kept") == len(run["stops"]) + run.get("left_out", 0)
    assert all("heading" not in p for p in cal.added)                       # the stop's record only, not calibration
    assert vu.stop_record(1, 1, "main", "Kitchen", "", "", [])["heading"] is None
    assert vu.stop_record(1, 1, "main", "Kitchen", "", "", [], heading=float("nan"))["heading"] is None
    assert vi.robot_spot("valetudo", {"entities": [{"type": "robot_position", "points": [10, 20]}]})["a"] is None


# ── repeat visits: each run owns its points, the spot's weight split ──

def _runs_at_the_same_spots(monkeypatch, n=2, backups=None):
    """n Kitchen runs, each "another day" 6 dB weaker. backups: filled with calibration before each run."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    for k in range(n):
        if backups is not None:
            backups.append(copy.deepcopy(cal.points))
        monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, offset=-6.0 * k))
        asyncio.run(_start_and_wait(h, "Kitchen"))
    return h, vs, cal, rob


def test_a_repeat_visit_is_its_own_runs_point_and_the_spot_weighs_one(monkeypatch, fast):
    bumps = _bumps(monkeypatch)
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch)
    first, second = vs.data["runs"]
    n = len(first["stops"])
    assert n > 1 and len(_robot_pts(cal)) == 2 * n and second["added"] == n
    assert bumps.count("robot_run:repeat_averaged") == n
    for r in (first, second):                                               # each point names its one owner
        mine = [p for p in _robot_pts(cal) if vu.owner_of(p) == r["id"]]
        assert {p["id"] for p in mine} == set(r["points"]) and len(mine) == n
        assert all(len(rd["rssi_samples"]) == 12 for p in mine for rd in p["scanner_readings"])
    groups = _spot_sums(cal, vs.data["runs"])
    assert len(groups) == n and all(w == pytest.approx(1.0) for w, _b in groups.values())
    assert all(p["weight"] == pytest.approx(0.5) for p in _robot_pts(cal))
    status = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert [r["averaged"] for r in status["runs"]] == [n, n]


def test_undoing_either_run_leaves_the_other_runs_points_untouched(monkeypatch, fast):
    for undo in (0, 1):
        h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch)
        runs = vs.data["runs"]
        keep = copy.deepcopy([p for p in _robot_pts(cal) if vu.owner_of(p) == runs[1 - undo]["id"]])
        conn = asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=runs[undo]["id"]))
        assert conn.error is None and conn.result["removed"] == len(keep)
        left = _robot_pts(cal)
        assert [{k: v for k, v in p.items() if k != "weight"} for p in left] == [{k: v for k, v in p.items() if k != "weight"} for p in keep]
        assert all(p["weight"] == pytest.approx(1.0) for p in left)       # alone at their spots again
        _sums_hold(cal, runs)
        assert OWNER_POINT in cal.points


def test_three_runs_and_every_runs_backup_restored_leave_undo_exact(monkeypatch, fast):
    """Second review: with merged points, three runs and a calibration-only restore left a run's visit that no
    Undo could reach, or took another run's with it. Each run owns its points now: for each run's "Before…"
    backup restored, every Undo order leaves nothing but the owner's point, the weights adding up at every step."""
    backups: list = []
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=3, backups=backups)
    runs0 = copy.deepcopy(vs.data["runs"])
    for k, before in enumerate(backups):
        for order in itertools.permutations(range(3)):
            vs.data["runs"] = copy.deepcopy(runs0)
            cal.points = copy.deepcopy(before)                              # "Before the robot's room location run <k+1>"
            runs = vs.data["runs"]
            assert all(vu.owner_of(p) in {r["id"] for r in runs[:k]} for p in _robot_pts(cal))
            for i in order:
                assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=runs[i]["id"])).error is None
                _sums_hold(cal, runs)
                assert not [p for p in _robot_pts(cal) if vu.owner_of(p) == runs[i]["id"]]
            assert cal.points == [OWNER_POINT], (k, order)


def test_a_run_is_never_trimmed_while_a_point_carries_its_label(monkeypatch, fast):
    backups: list = []
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=2, backups=backups)
    runs = vs.data["runs"]
    cal.points = copy.deepcopy(backups[1])                                  # run 1's points only, as before run 2
    for s in runs[0]["stops"]:
        s["point_id"] = "cp_gone"                                           # and a record that no longer lists them
    runs[0]["points"] = ["cp_gone"]
    kept = list(runs) + [{"id": f"rr_old{i}", "state": "finished", "points": [], "undone": False} for i in range(vr.RUNS_KEPT)]
    vr.trim_runs(kept, {p["id"] for p in cal.points}, [p.get("label") for p in cal.points])
    assert runs[0] in kept and runs[1] not in kept
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=runs[0]["id"])).result["removed"] == len(runs[0]["stops"])
    assert cal.points == [OWNER_POINT]


def test_a_choice_applied_after_a_restore_takes_the_restored_points_too(monkeypatch, fast):
    """Second review: Apply looked only at the ids the records list, so points a restore brought back stayed."""
    backups: list = []
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=2, backups=backups)
    n = len(vs.data["runs"][0]["stops"])
    cal.points = copy.deepcopy(backups[1])                                  # "Before the robot's room location run <2>"
    vs.data["robot"]["level_left"] = "heavy"
    out = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off")).result["use_change"]
    assert out["remove"] == n
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"] == {"added": 0, "removed": n}
    assert _robot_pts(cal) == [] and cal.points == [OWNER_POINT]
    # Run 2's points went with the restore (calibration as it was before run 2): nothing labelled as run 2's
    # is at its spots, so they count as taken out by the owner and never come back (third review, P1).
    fill = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium")).result["use_change"]
    done = asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"]
    k = _beside_owner(vs.data["runs"][0]["stops"])                         # Medium adds none beside the owner's point
    assert fill["add"] == done["added"] == n - k and fill["by_hand"] == n and done["removed"] == 0
    assert {vu.owner_of(p) for p in _robot_pts(cal)} == {vs.data["runs"][0]["id"]}
    assert all(p["robot_weight"] == 0.5 and p["weight"] == pytest.approx(0.5) for p in _robot_pts(cal))
    _sums_hold(cal, vs.data["runs"])


def test_restoring_the_backup_before_a_choice_was_applied_leaves_undo_exact(monkeypatch, fast):
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=2)
    before = copy.deepcopy(cal.points)
    vs.data["robot"]["level_left"] = "heavy"
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    cal.points = before                                                     # "Before the robot's points were used another way"
    for r in vs.data["runs"]:
        assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=r["id"])).error is None
        _sums_hold(cal, vs.data["runs"])
    assert cal.points == [OWNER_POINT]


def test_a_choice_applied_after_restoring_the_backup_before_the_last_one_takes_the_restored_points(monkeypatch, fast):
    """The restored points carry ids no record lists any more (Apply put the runs' points back under new ones):
    the next Apply still takes them out, by their labels, and puts each run's stops back by the choice."""
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=2)
    n = len(_robot_pts(cal))
    before = copy.deepcopy(cal.points)
    vs.data["robot"]["level_left"] = "heavy"
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    cal.points = before                                                     # "Before the robot's points were used another way"
    listed = {s["point_id"] for r in vs.data["runs"] for s in r["stops"]}
    assert not listed & {p["id"] for p in cal.points}
    out = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off")).result["use_change"]
    assert out["remove"] == n
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"] == {"added": 0, "removed": n}
    assert cal.points == [OWNER_POINT]


def test_a_start_while_a_choice_is_applied_waits_and_trims_nothing_apply_puts_back(monkeypatch, fast):
    """Second review: a start during Apply trimmed a run Apply had not put back yet; its points then named no run."""
    monkeypatch.setattr(vr, "RUNS_KEPT", 2)
    h, vs, cal, rob = _runs_at_the_same_spots(monkeypatch, n=2)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob))
    add = cal.async_add_point
    pressed: dict = {}

    async def add_then_start(point, auto_cap=None):
        saved = await add(point, auto_cap)
        if "start" not in pressed:
            pressed["start"] = asyncio.ensure_future(_ws(wsv.ws_vacuum_run_start, h, room="Kitchen"))
            for _ in range(20):
                await asyncio.sleep(0)
        return saved
    cal.async_add_point = add_then_start

    async def go():
        done = await _ws(wsv.ws_vacuum_robot_use_apply, h)
        start = await pressed["start"]
        await h.data[DOMAIN][vr.DATA_RUN]._task
        return done, start
    done, start = asyncio.run(go())
    runs = vs.data["runs"]
    assert done.error is None and start.error is None and len(runs) == 3
    assert {vu.owner_of(p) for p in _robot_pts(cal)} <= {r["id"] for r in runs}
    cal.async_add_point = add
    for r in list(runs):
        assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=r["id"])).error is None
    assert cal.points == [OWNER_POINT]


def test_an_undo_while_a_run_adds_a_repeat_visit_leaves_none_of_the_undone_run(monkeypatch, fast):
    """Undo of an earlier run pressed while the next run adds a visit to one of its spots."""
    h, vs, cal, rob = _runs_at_the_same_spots(monkeypatch, n=1)
    first = vs.data["runs"][-1]
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, offset=-6.0))
    add = cal.async_add_point
    pressed: dict = {}

    async def add_slowly(point, auto_cap=None):
        if point.get("robot_spot") and "undo" not in pressed and not str(point["label"]).startswith(f"[robot] {first['id']} "):
            pressed["undo"] = asyncio.ensure_future(_ws(wsv.ws_vacuum_run_undo, h, run_id=first["id"]))
            for _ in range(20):
                await asyncio.sleep(0)
        return await add(point, auto_cap)
    cal.async_add_point = add_slowly

    async def go():
        await _ws(wsv.ws_vacuum_run_start, h, room="Kitchen")
        await h.data[DOMAIN][vr.DATA_RUN]._task
        return await pressed["undo"]
    undo = asyncio.run(go())
    second = vs.data["runs"][-1]
    assert undo.error is None and first["undone"] and second["state"] == "finished"
    assert {vu.owner_of(p) for p in _robot_pts(cal)} == {second["id"]}
    assert all(p["weight"] == pytest.approx(1.0) for p in _robot_pts(cal))
    _sums_hold(cal, vs.data["runs"])


def test_an_undo_pressed_while_a_choice_is_applied_takes_out_what_it_put_back(monkeypatch, fast):
    """First review: Apply ran outside the engine's lock; an Undo during it took nothing and left the run's
    points back in calibration."""
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=1)
    run = vs.data["runs"][-1]
    n = len(_robot_pts(cal))
    add = cal.async_add_point
    pressed: dict = {}

    async def add_then_undo(point, auto_cap=None):
        saved = await add(point, auto_cap)
        if "undo" not in pressed:
            pressed["undo"] = asyncio.ensure_future(_ws(wsv.ws_vacuum_run_undo, h, run_id=run["id"]))
            for _ in range(20):
                await asyncio.sleep(0)
        return saved
    cal.async_add_point = add_then_undo

    async def go():
        done = await _ws(wsv.ws_vacuum_robot_use_apply, h)
        return done, await pressed["undo"]
    done, undo = asyncio.run(go())
    assert done.error is None and done.result["done"] == {"added": n, "removed": n}
    assert undo.error is None and undo.result["removed"] == n and run["undone"]
    assert cal.points == [OWNER_POINT]


def test_a_choice_counts_points(monkeypatch, fast):
    """One point a stop, each run's own: the preview and the result agree."""
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch)
    n = len(_robot_pts(cal))
    vs.data["robot"]["level_left"] = "heavy"
    fill = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium")).result["use_change"]
    k = _beside_owner(_robot_pts(cal))                                      # Medium adds none beside the owner's point
    assert k > 0 and fill == {"add": 0, "remove": k, "reweight": n - k, "old_runs": 0, "legacy": 0, "by_hand": 0}
    out = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off")).result["use_change"]
    assert out == {"add": 0, "remove": n, "reweight": 0, "old_runs": 0, "legacy": 0, "by_hand": 0}
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"] == {"added": 0, "removed": n}
    back = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="heavy")).result["use_change"]
    assert back == {"add": n, "remove": 0, "reweight": 0, "old_runs": 0, "legacy": 0, "by_hand": 0}
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"] == {"added": n, "removed": 0}
    assert len(_robot_pts(cal)) == n
    _sums_hold(cal, vs.data["runs"])


def test_a_repeat_visit_is_the_same_spot_room_floor_and_map():
    run1 = {"id": "rr_one", "tag": "T", "points": ["cp_1"], "stops": [], "undone": False}
    s1 = {**_stop(2.0, 2.0, {"a": -60.0, "b": -70.0}), "point_id": "cp_1", "weight": 1.0, "spot": "m1#aaaa"}
    run1["stops"].append(s1)
    p1 = {**vu.stop_point("rr_one", s1, 1.0, "T", 0.1, 20), "id": "cp_1", "robot_spot": "m1#aaaa", "robot_weight": 1.0}
    cal = _Cal([OWNER_POINT, p1])
    run2 = {"id": "rr_two", "tag": "T", "points": [], "stops": [], "undone": False}
    runs = [run1, run2]
    for stop, joined in ((_stop(2.6, 2.0, {"a": -66.0}), False),                 # 0.6 m away
                         (_stop(2.3, 2.0, {"a": -66.0}, room="Hall"), False),    # another room
                         (_stop(2.3, 2.0, {"a": -66.0}, floor="upper"), False),  # another floor
                         (_stop(2.3, 2.0, {"a": -66.0}, map_id="m2"), False),    # a map imported again
                         (_stop(2.3, 2.0, {"a": -66.0}, map_id=""), False),      # a stop from before map ids
                         (_stop(2.4, 2.0, {"a": -66.0}), True)):                 # 0.4 m: the same spot
        run2["stops"].append(stop)
        assert asyncio.run(vu.async_add_stop(cal, runs, run2, stop, 1.0, 0.1, 20)) is joined, stop
    assert next(p for p in cal.points if p["id"] == "cp_1")["weight"] == pytest.approx(0.5)
    assert [p for p in cal.points if p["id"] == run2["points"][-1]][0]["weight"] == pytest.approx(0.5)
    assert next(p for p in cal.points if p["id"] == run2["points"][4]).get("robot_spot") is None   # no map id: no spot
    assert all(p["label"].startswith("[robot] rr_two ") for p in cal.points if p["id"] in run2["points"])
    # A point relabelled by hand is the owner's now: never a visit to share a spot with.
    cal2 = _Cal([{**p1, "label": "By the fridge"}])
    run3 = {"id": "rr_three", "tag": "T", "points": [], "stops": [], "undone": False}
    s3 = _stop(2.0, 2.0, {"a": -66.0})
    run3["stops"].append(s3)
    assert asyncio.run(vu.async_add_stop(cal2, [run1, run3], run3, s3, 1.0, 0.1, 20)) is False
    assert cal2.points[0]["label"] == "By the fridge" and cal2.points[0]["weight"] == 1.0


def test_calibration_keeps_a_spots_group_and_sets_weights_in_one_save():
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    cs = _cal_store([])
    cs._model = None
    cs.excluded_sources = lambda: set()
    p = cs._clean_point({"x_m": 1.0, "y_m": 2.0, "weight": 0.5, "robot_spot": "m1#ab", "robot_weight": 1.0, "label": "[robot] rr_1 K"})
    assert p["robot_spot"] == "m1#ab" and p["robot_weight"] == 1.0 and p["weight"] == 0.5
    assert "robot_spot" not in cs._clean_point({"x_m": 1.0, "y_m": 2.0})
    cs.data["points"] = [p, {"id": "x", "weight": 1.0}]
    assert asyncio.run(cs.async_set_weights({p["id"]: 0.25, "nope": 3.0})) == 1
    assert cs.data["points"][0]["weight"] == 0.25 and cs.data["points"][1]["weight"] == 1.0
    cs.store.async_save.assert_awaited_once()
    assert CalibrationStore.async_set_weights.__doc__


# ── third review (2026-11-27): labels are the truth (P1); confirmers clearly apart (P2); a spot's weight ──

def test_undo_then_restoring_the_backup_from_before_it_makes_the_run_undoable_again(monkeypatch, fast):
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=2)
    runs = vs.data["runs"]
    n = len(runs[1]["stops"])
    before = copy.deepcopy(cal.points)                                      # a later run's "Before…" backup: both runs in it
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=runs[1]["id"])).result["removed"] == n
    assert runs[1]["undone"]
    cal.points = copy.deepcopy(before)                                      # restored: run 2's points are back
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    rows = {r["id"]: r for r in st["runs"]}
    assert not runs[1]["undone"] and rows[runs[1]["id"]]["points_kept"] == n and rows[runs[0]["id"]]["points_kept"] == n
    kept = list(runs) + [{"id": f"rr_old{i}", "state": "finished", "points": [], "undone": True} for i in range(vr.RUNS_KEPT)]
    vr.trim_runs(kept, {p["id"] for p in cal.points}, [p.get("label") for p in cal.points])
    assert runs[0] in kept and runs[1] in kept
    _sums_hold(cal, runs)
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=runs[1]["id"])).result["removed"] == n
    _sums_hold(cal, runs)
    assert {vu.owner_of(p) for p in _robot_pts(cal)} == {runs[0]["id"]}
    # And restored once more, a choice applied takes both runs' points: none left behind for good.
    cal.points = copy.deepcopy(before)
    vs.data["robot"]["level_left"] = "heavy"
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off"))
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"]["removed"] == 2 * n
    assert cal.points == [OWNER_POINT]


def test_find_mistakes_only_then_restoring_its_backup_lists_every_run_with_its_undo(monkeypatch, fast):
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=2)
    runs = vs.data["runs"]
    n = len(runs[0]["stops"])
    before = copy.deepcopy(cal.points)
    vs.data["robot"]["level_left"] = "heavy"
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    assert _robot_pts(cal) == []
    cal.points = before                                                     # "Before the robot's points were used another way"
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert sorted((r["id"], r["points_kept"]) for r in st["runs"]) == sorted((r["id"], n) for r in runs)
    assert asyncio.run(vu.async_plan_change(runs, cal.points, {}, "off"))["remove"] == 2 * n  # "none" applied again would take them
    assert vu.stops_as_points(runs, {p["id"] for p in cal.points}, cal.points) == []   # read from calibration, not twice
    for r in runs:
        assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=r["id"])).result["removed"] == n
    assert cal.points == [OWNER_POINT]


def test_a_point_deleted_by_hand_never_comes_back(monkeypatch, fast):
    """Third review: Apply re-added a stop whose point the owner had deleted by hand."""
    h, vs, cal, _ = _runs_at_the_same_spots(monkeypatch, n=1)
    run = vs.data["runs"][0]
    gone = _robot_pts(cal)[2]
    cal.points = [p for p in cal.points if p["id"] != gone["id"]]           # Calibration → delete this point
    spot = (gone["x_m"], gone["y_m"])
    vs.data["robot"]["level_left"] = "heavy"
    fill = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="medium")).result["use_change"]
    assert fill["by_hand"] == 1 and fill["add"] == 0
    k = _beside_owner([s for s in run["stops"] if (s["x_m"], s["y_m"]) != spot])
    for msg, beside in (({}, k), ({"undo": True}, 0)):                      # Medium applied (none beside the owner's
        asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h, **msg))           # point), then that undone (Heavy back)
        assert spot not in {(p["x_m"], p["y_m"]) for p in _robot_pts(cal)}
        assert len(_robot_pts(cal)) == len(run["stops"]) - 1 - beside
    assert sum(1 for s in run["stops"] if s.get("owner_removed")) == 1
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="heavy"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    assert spot not in {(p["x_m"], p["y_m"]) for p in _robot_pts(cal)}


def test_a_run_from_a_released_version_is_never_added_fresh(monkeypatch, fast):
    """Third review: runs recorded by released versions (no tag watch) went into calibration through Apply."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, use="none")
    frozen = [{"source": s, "rssi_samples": [v] * 12} for s, v in (("rx_a", -60.0), ("rx_b", -70.0), ("rx_c", -72.0))]
    old = {"id": "rr_v306", "state": "finished", "points": [], "undone": False, "use": "none", "tag": "T", "stops": [
        {"x_m": x, "y_m": 0.52, "floor_id": "main", "room": "Kitchen", "ts_start": "", "ts_end": "", "point_id": None,
         "weight": None, "readings": copy.deepcopy(frozen)} for x in (0.52, 2.02, 3.52)]}       # the v0.38.306 shape
    labelled_pt = {**vu.stop_point("rr_v307", {"x_m": 1.0, "y_m": 1.0, "readings": frozen}, 1.0, "T", 0.1, 20), "id": "cp_old"}
    old2 = {"id": "rr_v307", "state": "finished", "points": ["cp_old"], "undone": False, "use": "full", "tag": "T", "stops": [
        {"x_m": 1.0, "y_m": 1.0, "floor_id": "main", "room": "Kitchen", "ts_start": "", "ts_end": "", "point_id": "cp_old",
         "weight": 1.0, "readings": copy.deepcopy(frozen)}]}
    vs.data["runs"] = [old, old2]
    cal.points.append(labelled_pt)
    vs.data["robot"]["level_left"] = "off"
    plan = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="heavy")).result
    assert plan["use_change"] is None and asyncio.run(vu.async_plan_change(vs.data["runs"], cal.points, {}, "heavy"))["legacy"] == 2
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h)).result["done"] == {"added": 0, "removed": 0}
    assert cal.points == [OWNER_POINT, labelled_pt]                         # nothing fresh, and its point as it was
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    assert labelled_pt in cal.points                                        # left as it is
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id="rr_v307")).result["removed"] == 1   # its Undo still takes it
    assert cal.points == [OWNER_POINT]


def test_two_shadows_then_a_wobble_let_nothing_lying_in(monkeypatch, fast):
    """Third review: the robot's body shadows two receivers 3 dB beside the fallen tag, then someone walks past a
    third (+2.1 dB): the two later lying stops were only "unsure" about each other and let the first in."""
    spots = vr.plan_spots(_house())["spots"]
    mid = ((spots[4]["x"] + spots[5]["x"]) / 200, (spots[4]["y"] + spots[5]["y"]) / 200)
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=5, lie_at=mid,
                                                   jitter={6: {"rx_a": -3.0, "rx_c": -3.0}, 7: {"rx_b": 2.1}}))
    asyncio.run(_start_and_wait(h))
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(spots[:5]))


def test_two_shadows_beside_the_tag_and_a_wobble_later_let_nothing_lying_in(monkeypatch, fast):
    """Third review: the tag falls 0.375 m after spot 2; at go-to 3 two receivers read 2.5 dB low, at go-to 5 one
    reads 2.1 dB high."""
    spots = vr.plan_spots(_house())["spots"]
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=2, lie_at=(5.645, 3.52),
                                                   jitter={3: {"rx_a": -2.5, "rx_b": -2.5}, 5: {"rx_c": 2.1}}))
    asyncio.run(_start_and_wait(h))
    assert set((p["x_m"], p["y_m"]) for p in cal.added) <= set(_xy(spots[:2]))


@pytest.mark.parametrize("far", [{"rx_e": (12.0, 2.0)}, {"rx_e": (-4.0, 2.0)}, {"rx_e": (12.0, 2.0), "rx_f": (-4.0, 2.0)}],
                         ids=["east", "west", "both"])
def test_five_or_more_receivers_never_end_a_ride_as_a_fall(monkeypatch, fast, far):
    """Third review: a fifth receiver in the next room made one in five allowed off, two links each with one
    receiver off chained a tag still on the robot, and the run ended "beacon_off"."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, rx={**RX4, **far}))
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["added"] > 0


def _monte_carlo(runs=200, sigma=0.75, shadow_db=2.5, shadowed=2, seed=20261127):
    """A fallen tag in a 15-stop serpentine, 1.5 m steps, four corner receivers: each receiver's median off by
    Gaussian noise, two receivers shadowed at the first stop heard from the fallen tag, the drives back at the
    end. (runs whose readings showed the fall and still let a stop heard from the fallen tag in, falls never shown:
    their stops all go in, the tag counting as on, 2026-12-15)."""
    import random
    rng = random.Random(seed)
    rx = {"a": (0.5, 0.5), "b": (8.5, 0.5), "c": (0.5, 5.5), "d": (8.5, 5.5)}
    cols, rows = [1.0, 2.5, 4.0, 5.5, 7.0], [1.0, 2.5, 4.0]
    path = [(x, y) for j, y in enumerate(rows) for x in (cols if j % 2 == 0 else cols[::-1])]

    def stop(x, y, src, shadow, i):
        vals = {k: -45 - 25 * math.log10(max(0.3, math.hypot(src[0] - a, src[1] - b))) + rng.gauss(0, sigma)
                + shadow.get(k, 0.0) for k, (a, b) in rx.items()}
        s = _stop(x, y, vals)
        s["i"] = i
        return s
    leaks = missed = 0
    for _ in range(runs):
        f = rng.randrange(2, len(path))
        t = rng.random()
        (x0, y0), (x1, y1) = path[f - 1], path[f]
        lie = (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
        sh = {k: -shadow_db for k in rng.sample(sorted(rx), shadowed)}
        w, let_in, visited, off = vu.TagWatch(), [], [], False
        for i, (x, y) in enumerate(path):
            s = stop(x, y, (x, y) if i < f else lie, sh if i == f else {}, i)
            visited.append((s, {}))
            good, out, off = w.add(s)
            let_in += good
            if off:
                break
        if not off:
            for prev, _at in vu.confirm_spots(w.waiting(), visited):
                good, out, off = w.probe(stop(prev["x_m"], prev["y_m"], lie, {}, -1))
                let_in += good
                if off:
                    break
        let_in += w.rest()
        leaks += off and any(s["i"] >= f for s in let_in)
        missed += not off
    return leaks, missed


def test_a_seeded_monte_carlo_of_clean_medians_lets_no_lying_tag_in_after_a_fall_it_shows():
    """Third review: readings with little spread each (every packet counted: a standard error near the whole-dB
    floor) but medians off by 0.75 dB of noise, a 2.5 dB shadow: about 2 in 100 falls let a lying stop in with
    confirmers merely "moved" from each other; with them clearly apart, none in 200 (nor at 1.0 dB, nor with a 4 dB
    shadow). Since 2026-12-15 the tag counts as on: a fall the readings never show lets its stops in at the run's end, as
    a clean's (here about 1 in 15 at 0.75 dB, 1 in 8 at 1.0 dB)."""
    for kw, most in (({}, 20), ({"sigma": 1.0}, 35), ({"shadow_db": 4.0}, 20), ({"shadowed": 1}, 25)):
        leaks, missed = _monte_carlo(**kw)
        assert leaks == 0 and missed <= most, (kw, leaks, missed)


SIM_RX = {
    3: {"a": (0.5, 0.5), "b": (8.5, 0.5), "c": (0.5, 5.5)},
    4: {"a": (0.5, 0.5), "b": (8.5, 0.5), "c": (0.5, 5.5), "d": (8.5, 5.5)},
    5: {"a": (0.5, 0.5), "b": (8.5, 0.5), "c": (0.5, 5.5), "d": (8.5, 5.5), "e": (4.5, 3.0)},
    8: {"a": (0.5, 0.5), "b": (8.5, 0.5), "c": (0.5, 5.5), "d": (8.5, 5.5), "e": (4.5, 0.5), "f": (4.5, 5.5),
        "g": (0.5, 3.0), "h": (8.5, 3.0)},
}


def tagwatch_sim(runs, nrx, seed, fall=True, sigma=(3.0, 7.0), adverts=(6, 30)):
    """Runs of a 15-stop serpentine (1.5 m steps) in a 9 x 6 m house, as the run engine drives the tag watch (stops,
    then the drives back, then the end). Every advert is heard with its receiver's own noise (sigma drawn from 3 to 7
    dB per receiver and run), 6 to 30 adverts a receiver at each stop (sigma, adverts), in whole dB. With fall, the tag falls between
    two stops and lies there, 1 or 2 receivers shadowed 2.5 to 4 dB at the first stop heard from it. Returns (runs
    that showed the fall and still let a stop heard from the fallen tag in, stops kept from before the fall, stops before
    the fall, runs that ended "come off"). A fall never shown lets its stops in at the run's end: the tag counts as on
    (2026-12-15)."""
    import random
    rng = random.Random(seed)
    rx = SIM_RX[nrx]
    cols, rows = [1.0, 2.5, 4.0, 5.5, 7.0], [1.0, 2.5, 4.0]
    path = [(x, y) for j, y in enumerate(rows) for x in (cols if j % 2 == 0 else cols[::-1])]
    leaks = kept = before = offs = 0
    for _ in range(runs):
        sig = {k: rng.uniform(*sigma) for k in rx}
        f, lie, sh = len(path) + 1, None, {}
        if fall:
            f = rng.randrange(2, len(path))
            t = rng.random()
            (x0, y0), (x1, y1) = path[f - 1], path[f]
            lie = (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
            sh = {k: -rng.uniform(2.5, 4.0) for k in rng.sample(sorted(rx), rng.choice((1, 2)))}

        def stop(x, y, src, shadow, i):
            reads = []
            for k, (a, b) in rx.items():
                true = -45 - 25 * math.log10(max(0.3, math.hypot(src[0] - a, src[1] - b))) + shadow.get(k, 0.0)
                reads.append({"source": k, "rssi_samples": [float(round(true + rng.gauss(0, sig[k])))
                                                            for _ in range(rng.randint(*adverts))]})
            s = vu.stop_record(x, y, "main", "Kitchen", "", "", reads, map_id="m1")
            s["i"] = i
            return s
        w, let_in, visited, off = vu.TagWatch(), [], [], False
        for i, (x, y) in enumerate(path):
            s = stop(x, y, (x, y) if i < f else lie, sh if i == f else {}, i)
            visited.append((s, {}))
            good, out, off = w.add(s)
            let_in += good
            if off:
                break
        if not off:
            for prev, _at in vu.confirm_spots(w.waiting(), visited):
                good, out, off = w.probe(stop(prev["x_m"], prev["y_m"], lie if fall else (prev["x_m"], prev["y_m"]), {}, -1))
                let_in += good
                if off:
                    break
        let_in += w.rest()
        leaks += off and any(s["i"] >= f for s in let_in)
        kept += sum(1 for s in let_in if s["i"] < f)
        before += min(f, len(path))
        offs += off
    return leaks, kept, before, offs


def test_a_seeded_monte_carlo_of_noisy_adverts_keeps_every_stop_of_a_tag_riding_along():
    """The coordinator, 2026-11-27: per-advert noise of 3 to 7 dB over 6 to 30 adverts, a 2.5 to 4 dB shadow on one or
    two receivers at the first stop heard from the fallen tag, 3, 4, 5 and 8 receivers: no stop heard from it goes in
    after a fall the readings show. Since 2026-12-15 the tag counts as on: with this much noise a fall is seldom shown,
    and then every stop goes in at the run's end, as a clean's; a tag riding the whole way keeps every stop.
    (The full sweep, 500 runs a setting and the riding runs: scripts/robot_tagwatch_sweep.py.)"""
    for nrx in (3, 4, 5, 8):
        leaks, kept, before, _offs = tagwatch_sim(90, nrx, seed=nrx)
        assert leaks == 0 and kept == before, (nrx, leaks, kept, before)
        # And a tag riding the whole way keeps every stop and seldom ends its run "come off" (2 m alone, with this noise:
        # two runs in three).
        _l, kept, before, offs = tagwatch_sim(40, nrx, seed=100 + nrx, fall=False)
        assert offs <= 2 and kept == before, (nrx, offs, kept, before)
    # Every packet counted (60 to 200 adverts a receiver), three receivers: exactly 2.0 dB, common in whole-dB medians,
    # counted "within" ended about 8 riding runs in 100 "come off" (fourth review); counted off, about 1 in 200.
    _l, _k, _b, offs = tagwatch_sim(60, 3, seed=103, fall=False, adverts=(60, 200))
    assert offs <= 2, offs


def test_the_tagwatch_sweep():
    """The full sweep, run by scripts/robot_tagwatch_sweep.py (TAGWATCH_SWEEP=<runs a setting>); skipped otherwise."""
    import os
    runs = int(os.environ.get("TAGWATCH_SWEEP") or 0)
    if not runs:
        pytest.skip("the full sweep: scripts/robot_tagwatch_sweep.py")
    print()
    print("receivers | falls shown, a lying stop in | kept before the fall | ended 'come off' | riding: kept | ended 'come off'")
    for nrx in (3, 4, 5, 8):
        leaks, kept, before, offs = tagwatch_sim(runs, nrx, seed=nrx)
        _l, rkept, rbefore, roffs = tagwatch_sim(max(1, runs * 2 // 5), nrx, seed=100 + nrx, fall=False)
        print(f"{nrx:9} | {leaks:4}/{runs} | {kept / before:6.0%} | {offs:4}/{runs} | {rkept / rbefore:6.0%} | "
              f"{roffs:3}/{max(1, runs * 2 // 5)}")
        assert leaks == 0
    print("every packet counted: 60 to 200 adverts")
    for nrx in (3, 4, 5, 8):
        leaks, kept, before, offs = tagwatch_sim(runs, nrx, seed=400 + nrx, adverts=(60, 200))
        _l, rkept, rbefore, roffs = tagwatch_sim(max(1, runs * 2 // 5), nrx, seed=500 + nrx, fall=False, adverts=(60, 200))
        print(f"{nrx:9} | {leaks:4}/{runs} | {kept / before:6.0%} | {offs:4}/{runs} | {rkept / rbefore:6.0%} | "
              f"{roffs:3}/{max(1, runs * 2 // 5)}")
        assert leaks == 0
    print("the noisiest: sigma 6 to 7 dB an advert, 6 to 12 adverts")
    for nrx in (3, 4, 5, 8):
        leaks, kept, before, offs = tagwatch_sim(runs, nrx, seed=200 + nrx, sigma=(6.0, 7.0), adverts=(6, 12))
        _l, rkept, rbefore, roffs = tagwatch_sim(max(1, runs * 2 // 5), nrx, seed=300 + nrx, fall=False, sigma=(6.0, 7.0),
                                                 adverts=(6, 12))
        print(f"{nrx:9} | {leaks:4}/{runs} | {kept / before:6.0%} | {offs:4}/{runs} | {rkept / rbefore:6.0%} | "
              f"{roffs:3}/{max(1, runs * 2 // 5)}")
        assert leaks == 0


def test_each_receiver_keeps_its_median_and_standard_error_and_few_samples_sit_out():
    s = vu.stop_record(1, 1, "main", "Kitchen", "", "", [
        {"source": "a", "rssi_samples": [-60.0, -62.0, -58.0, -61.0, -59.0, -60.0, -63.0, -57.0, -60.0, -60.0]},
        {"source": "b", "rssi_samples": [-70.0] * 5}], map_id="m1")
    a, b = s["readings"]
    assert a["median"] == -60.0 and a["n"] == 10 and 0.5 < a["se"] < 1.0 and b["n"] == 5
    assert b["se"] == pytest.approx(1.253 * vu.SIGMA_MIN / math.sqrt(5), abs=1e-3)   # whole-dB floor, not 0
    assert vu.few_samples(s) == 1 and set(vu._stats(s)) == {"a"}
    # The same 3 dB: moved between two clean stops, within between two noisy ones.
    clean = lambda v: [{"source": k, "rssi_samples": [x] * 30} for k, x in v.items()]          # noqa: E731
    noisy = lambda v: [{"source": k, "rssi_samples": [x + d for d in (-8, 8, -6, 6, -4, 4, 0, 0)]} for k, x in v.items()]   # noqa: E731
    lo, hi = {"a": -60.0, "b": -70.0, "c": -75.0}, {"a": -63.0, "b": -73.0, "c": -78.0}
    st = lambda r: vu.stop_record(1, 1, "main", "K", "", "", r, map_id="m1")                  # noqa: E731
    assert vu.compare(st(clean(lo)), st(clean(hi)))[0] == vu.MOVED
    # Too noisy to have shown the change: no sign either way, never "unchanged" (2026-12-14, the owner's tag called
    # fallen off on readings like these).
    assert vu.compare(st(noisy(lo)), st(noisy(hi)))[0] == vu.UNSURE
    # 11 dB on every receiver (past twice the noisy pair's combined error, short of three times): moved and clearly
    # apart between clean stops; neither between noisy ones.
    far = {k: v - 11.0 for k, v in lo.items()}
    assert vu.compare(st(clean(lo)), st(clean(far)))[0] == vu.MOVED and vu.apart(st(clean(lo)), st(clean(far)))
    assert vu.compare(st(noisy(lo)), st(noisy(far)))[0] != vu.MOVED and not vu.apart(st(noisy(lo)), st(noisy(far)))


def test_a_receiver_with_few_samples_is_counted(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)

    def thin(hass, tag, window):
        out = _riding(rob)
        out[0]["rssi_samples"] = out[0]["rssi_samples"][:5]                 # one receiver heard five times
        return out
    monkeypatch.setattr(vi, "tag_samples", thin)
    bumps = _bumps(monkeypatch)
    asyncio.run(_start_and_wait(h, "Kitchen"))
    assert bumps.count("robot_run:few_samples") >= len(vr.plan_spots(_house(), "Kitchen")["spots"])


def test_a_spot_many_runs_stood_on_still_weighs_one_runs_weight():
    """Third review: calibration's 0.1 floor made a spot of eleven full visits weigh 1.1, six fill visits 0.6."""
    cal = _Cal([OWNER_POINT])
    runs = []
    for k, (x, w) in enumerate([(2.0, 1.0)] * 11 + [(3.5, 0.5)] * 6):
        r = {"id": f"rr_{k:02d}", "tag": "T", "points": [], "stops": [], "undone": False}
        runs.append(r)
        s = _stop(x, 2.0, {"a": -60.0, "b": -70.0})
        r["stops"].append(s)
        asyncio.run(vu.async_add_stop(cal, runs, r, s, w, 0.1, 20))
        _sums_hold(cal, runs)
    sums = sorted(round(w, 9) for w, _b in _spot_sums(cal, runs).values())
    assert sums == [0.5, 1.0] and min(p["weight"] for p in _robot_pts(cal)) == pytest.approx(0.5 / 6)
    asyncio.run(vu.async_take_out(cal, runs, runs[0], backup=AsyncMock()))
    runs[0]["undone"] = True
    _sums_hold(cal, runs)
    assert sorted(round(w, 9) for w, _b in _spot_sums(cal, runs).values()) == [0.5, 1.0]
    # Calibration keeps such a share; every other point keeps its floor of 0.1.
    cs = _cal_store([])
    cs._model = None
    cs.excluded_sources = lambda: set()
    small = cs._clean_point({"x_m": 1.0, "y_m": 1.0, "weight": 0.05, "robot_spot": "m1#ab", "robot_weight": 0.5})
    plain = cs._clean_point({"x_m": 1.0, "y_m": 1.0, "weight": 0.05})
    assert small["weight"] == 0.05 and plain["weight"] == 0.1
    cs.data["points"] = [small, plain]
    asyncio.run(cs.async_set_weights({small["id"]: 0.0005, plain["id"]: 0.05}))
    assert small["weight"] == 1e-3 and plain["weight"] == 0.1


def test_trim_keeps_a_run_marked_undone_while_its_label_is_in_calibration():
    """Third review: trim dropped undone runs first, whatever labels were in calibration."""
    back = {"id": "rr_back", "state": "finished", "points": [], "undone": True}
    gone = {"id": "rr_gone", "state": "finished", "points": [], "undone": True}
    runs = [back, gone] + [{"id": f"rr_{i}", "state": "finished", "points": [], "undone": False} for i in range(vr.RUNS_KEPT)]
    vr.trim_runs(runs, set(), ["[robot] rr_back Kitchen (tag 0.1 m above the floor)", "Kitchen table"])
    assert back in runs and gone not in runs and len(runs) == vr.RUNS_KEPT


def test_a_chain_whose_ends_moved_from_each_other_is_no_fall():
    """Third review: a chain was taken for a lying tag though its two ends compared "moved"."""
    base = {"a": -60.0, "b": -70.0, "c": -75.0, "d": -82.0}
    w = vu.TagWatch()
    stops = [_stop(1.5 * k, 1.0, {s: v + 1.5 * k for s, v in base.items()}) for k in range(3)]   # 1.5 dB a step
    offs = [w.add(s)[2] for s in stops]
    assert vu.compare(stops[0], stops[2])[0] == vu.MOVED and offs == [False, False, False]
    assert w.add(_stop(4.5, 1.0, {s: v + 4.5 for s, v in base.items()}))[2] is False


# ── held stops of runs from before 2026-12-16 ("Ask at the end", the owner, 2026-11-27, until "the beacon counts as
#    on", 2026-12-15): nothing is held any more; the card offers to add the ones an earlier version held ──

def _as_held(cal, run, n):
    """The run's last n stops as an earlier version left them: held for the owner's answer to "Is the tag still on the
    robot?", out of calibration."""
    held = run["stops"][-n:]
    gone = {s["point_id"] for s in held if s.get("point_id")}
    cal.points = [p for p in cal.points if p["id"] not in gone]
    for s in held:
        s.update(held=True, point_id=None, weight=None, spot=None)
    run["points"] = [x for x in run.get("points") or [] if x not in gone]
    run["added"] -= len(gone)
    run["held_at"] = vr._now_iso()


def _held_run(monkeypatch, use="full", n=2):
    """A finished all-rooms run whose last n stops an earlier version held."""
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob, use=use)
    asyncio.run(_start_and_wait(h))
    run = vs.data["runs"][-1]
    assert _held(run) == 0                                                  # nothing is held any more
    _as_held(cal, run, n)
    spots = vr.plan_spots(_house())["spots"]
    return h, vs, cal, run, spots


def test_add_them_commits_the_stops_an_earlier_version_held(monkeypatch, fast):
    h, vs, cal, run, spots = _held_run(monkeypatch)
    held = [s for s in run["stops"] if s.get("held")]
    assert run["state"] == "finished" and len(held) == 2
    before = len(cal.added)
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert st["runs"][0]["held"] == len(held)
    bumps = _bumps(monkeypatch)
    conn = asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True))
    assert conn.error is None and conn.result == {"ok": True, "held": len(held), "added": len(held)}
    new = cal.added[before:]
    assert {(p["x_m"], p["y_m"]) for p in new} == {(s["x_m"], s["y_m"]) for s in held}
    assert all(p["label"].startswith(f"[robot] {run['id']} ") for p in new)
    assert _held(run) == 0 and run["answered"] == "yes" and bumps.count("robot_run:tag_confirmed_yes") == len(held)
    again = asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True))
    assert again.error[0] == "nothing_held"
    # A stop added so is an ordinary point of its run: its Undo takes it out with the rest.
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=run["id"])).error is None
    assert cal.points == [OWNER_POINT]


def test_add_them_backs_calibration_up_first_and_adds_nothing_without_it(monkeypatch, fast):
    """Review: the run card's Add them took no backup of its own (the run's own one, in a slot of three, may be gone by
    then). One first, as a clean row's Add them takes; none made, nothing added and the stops wait still."""
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    n, points = _held(run), copy.deepcopy(cal.points)
    seen: list = []

    async def backup(hass, note, keys, **kw):
        seen.append((kw.get("slot"), len(cal.points)))
        return None if len(seen) == 1 else "bk_2"
    monkeypatch.setattr(ws_backup, "_auto_backup", backup)
    refused = asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True))
    assert refused.error[0] == "no_backup" and cal.points == points and _held(run) == n
    done = asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True))
    assert done.error is None and done.result["added"] == n
    assert seen == [("robot_run_held", len(points)), ("robot_run_held", len(points))]       # before anything went in
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=run["id"])).error is None and cal.points == [OWNER_POINT]


def test_no_commits_nothing_and_leaves_them_out_for_good(monkeypatch, fast):
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    n, left, points = _held(run), run.get("left_out", 0), copy.deepcopy(cal.points)
    bumps = _bumps(monkeypatch)
    conn = asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=False))
    assert conn.error is None and conn.result == {"ok": True, "held": n, "added": 0}
    assert cal.points == points and _held(run) == 0 and run["left_out"] == left + n and run["answered"] == "no"
    assert bumps.count("robot_run:tag_confirmed_no") == n


def test_unanswered_never_commits_and_is_left_out_after_seven_days(monkeypatch, fast):
    from datetime import datetime, timedelta, timezone
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    n, points = _held(run), copy.deepcopy(cal.points)
    bumps = _bumps(monkeypatch)
    run["held_at"] = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat()
    asyncio.run(_ws(wsv.ws_vacuum_robot_status, h))
    assert _held(run) == n and cal.points == points                         # six days: still waiting, still out
    vs.data["robot"]["level_left"] = "medium"
    plan = asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="heavy")).result["use_change"]
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    robot_at = lambda pts: sorted((p["x_m"], p["y_m"]) for p in pts if str(p.get("label") or "").startswith("[robot]"))   # noqa: E731
    assert _held(run) == n and robot_at(cal.points) == robot_at(points)    # Apply never commits a held stop
    assert plan is None or plan["add"] == 0
    assert vu.stops_as_points(vs.data["runs"], {p["id"] for p in cal.points}, cal.points) == []   # nor Find mistakes reads it
    run["held_at"] = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    left = run.get("left_out", 0)
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert _held(run) == 0 and run["left_out"] == left + n and run["answered"] == "expired"
    assert bumps.count("robot_run:tag_unanswered") == n and st["runs"][0]["held"] == 0
    assert asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True)).error[0] == "nothing_held"


def test_a_restart_keeps_them_to_add(monkeypatch, fast):
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    n = _held(run)
    vs.data = copy.deepcopy(vs.data)                                        # what the store holds after a restart
    h.data[DOMAIN].pop(vr.DATA_RUN, None)
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    row = next(r for r in st["runs"] if r["id"] == run["id"])
    assert row["held"] == n and row["state"] == "finished"
    assert asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True)).result["added"] == n


def test_only_an_administrator_answers_and_yes_needs_the_add_on(monkeypatch, fast):
    src = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    head = src[src.index('"type": "padspan_ha/vacuum_run_confirm"'):src.index("async def ws_vacuum_run_confirm")]
    assert "@websocket_api.require_admin" in head
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    monkeypatch.setattr(vi, "licensed", lambda hass: False)
    assert asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True)).error[0] == vi.ADDON_CODE
    assert _held(run) > 0
    assert asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=False)).error is None   # No always works


def test_undo_drops_the_held_stops_so_no_answer_reaches_a_run_undone(monkeypatch, fast):
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    assert _held(run) > 0
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=run["id"])).error is None
    assert _held(run) == 0 and cal.points == [OWNER_POINT]
    assert asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True)).error[0] == "nothing_held"


# ── fourth review (2026-11-27) ──

def test_yes_goes_by_the_choice_applied_since_the_run(monkeypatch, fast):
    """A run made on "Count them like your own" with stops held; "Find mistakes only" applied to earlier runs; then Yes:
    nothing goes into calibration, the stops stay in the run's record. And the other way round."""
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    n = _held(run)
    vs.data["robot"]["level_left"] = "heavy"
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h, level="off"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h))
    assert run["level"] == "off" and _robot_pts(cal) == [] and _held(run) == n
    done = asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True)).result
    assert done["added"] == 0 and _robot_pts(cal) == [] and cal.points == [OWNER_POINT]
    assert _held(run) == 0 and len(run["stops"]) >= n and run["kept"] >= n          # kept in the record
    # Made under "none", then "Count them like your own" applied: Yes adds them.
    h2, vs2, cal2, run2, _spots = _held_run(monkeypatch, use="none")
    n2 = _held(run2)
    assert n2 > 0 and _robot_pts(cal2) == []
    vs2.data["robot"]["level_left"] = "off"
    asyncio.run(_ws(wsv.ws_vacuum_robot_level_set, h2, level="heavy"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_use_apply, h2))
    assert run2["level"] == "heavy"
    added = len(_robot_pts(cal2))
    assert asyncio.run(_ws(wsv.ws_vacuum_run_confirm, h2, run_id=run2["id"], on=True)).result["added"] == n2
    assert len(_robot_pts(cal2)) == added + n2


def test_a_run_whose_stops_are_all_held_is_never_trimmed_before_its_answer(monkeypatch, fast):
    """Fourth review: a held-only run (a one-spot Pantry run) was trimmed by a later start; its question vanished."""
    monkeypatch.setattr(vr, "RUNS_KEPT", 3)
    rob = _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    asyncio.run(_start_and_wait(h, "Pantry"))
    pantry = vs.data["runs"][-1]
    _as_held(cal, pantry, 1)                                                # as an earlier version left it
    assert _held(pantry) == 1 and not _robot_pts(cal)
    for _ in range(3):
        asyncio.run(_start_and_wait(h, "Kitchen"))                         # three runs that own points
    asyncio.run(_start_and_wait(h, "Kitchen"))                             # and one more start: a trim
    assert pantry in vs.data["runs"]
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert next(r for r in st["runs"] if r["id"] == pantry["id"])["held"] == 1


def test_a_yes_racing_a_start_never_leaves_a_point_no_run_lists(monkeypatch, fast):
    """Fourth review: Yes waited on a start's lock, the start trimmed the run, and Yes committed under a run gone."""
    monkeypatch.setattr(vr, "RUNS_KEPT", 1)
    h, vs, cal, run, _spots = _held_run(monkeypatch)
    real = ws_backup._auto_backup
    pressed: dict = {}

    async def slow_backup(hass, note, keys, **kw):
        if "yes" not in pressed:
            pressed["yes"] = asyncio.ensure_future(_ws(wsv.ws_vacuum_run_confirm, h, run_id=run["id"], on=True))
            for _ in range(20):
                await asyncio.sleep(0)
        return await real(hass, note, keys, **kw)
    monkeypatch.setattr(ws_backup, "_auto_backup", slow_backup)

    async def go():
        await _ws(wsv.ws_vacuum_run_start, h, room="Pantry")
        yes = await pressed["yes"]
        await h.data[DOMAIN][vr.DATA_RUN]._task
        return yes
    yes = asyncio.run(go())
    listed = {r["id"] for r in vs.data["runs"]}
    assert {vu.owner_of(p) for p in _robot_pts(cal)} <= listed              # no point of a run gone
    assert yes.error is None or yes.error[0] in ("busy", "not_found")
    assert run in vs.data["runs"] or yes.error is not None



# ── the tag proven from the readings themselves (2026-12-14) ─────────────────

def test_a_tag_never_climbs_back_on_so_a_later_proof_proves_every_stop_before_it():
    """The owner: his tag "has never fallen off". A stop confirmed later shows the tag rode the robot then, so it rode
    for every stop before it too, the ones no two later stops happened to confirm among them."""
    w = vu.TagWatch()
    first = _stop(0.0, 1.0, _moved(0))
    w.add(first)
    lone = {"a": -60.0, "b": -70.0, "x": -80.0}                              # shares too little with what follows
    lonely = _stop(1.5, 6.0, lone)
    w.add(lonely)
    good = []
    for k in range(1, 4):
        good += w.probe(_stop(3.0 * k, 1.0, _moved(k)))[0]
    # first: two later readings moved from it, apart; lonely, never comparable with any: proven once the reading
    # after it was confirmed too.
    assert good == [first, lonely]
    assert w.rest() == []
    assert {id(s) for s in w.riding()} >= {id(first), id(lonely)}


def test_vouch_proves_every_stop_so_far_and_a_chain_still_waits():
    w = vu.TagWatch()
    a = _stop(0.0, 1.0, BASE)
    assert w.add(a)[0] == []
    w.vouch()
    assert w.on_until() == w.serial() == 1
    assert w._decide() == [a] and w.rest() == []                           # in as soon as it is vouched for
    five = {**BASE, "e": -78.0}
    w = vu.TagWatch()
    c1, c2 = _stop(1.0, 1.0, five), _stop(3.5, 1.0, {**five, "c": -79.0})  # a chain: never vouched for
    w.add(c1)
    w.add(c2)
    w.vouch()
    assert w._decide() == [] and w.riding() == []                           # it waits for a fall or the end
    assert w.rest() == [c1, c2]                                             # no fall: in at the end


def test_the_dock_check_needs_a_drop_no_day_at_the_dock_explains():
    """The owner's tag, on the robot every time, read up to 8 dB off its nightly dock reading after a clean."""
    night = _stop(0.0, 0.0, {"a": -72.0, "b": -81.0, "c": -90.0, "d": -90.0})
    day = _stop(0.0, 0.0, {"a": -67.5, "b": -74.0, "c": -82.0, "d": -89.0})   # 4.5, 7 and 8 dB: still on
    gone = _stop(0.0, 0.0, {"a": -88.0, "b": -95.0, "c": -91.0, "d": -90.0})  # 16 and 14 dB: lying elsewhere
    assert vu.apart(night, day) and not vu.dropped(night, day)
    assert vu.dropped(night, gone)


def test_the_live_check_proves_the_tag_riding_once_windows_are_clearly_apart_twice():
    lw = vu.LiveWatch()
    for k in range(3):
        lw.step({**_stop(3.0 * k, 1.0, _moved(k)), "serial": 10 * k})
    # W1 differs clearly from W0 before it and W2 after it: the tag rode through W1, so up to its serial, not W2's
    # (the tag may have fallen between W1 and W2).
    assert lw.rode and lw.rode_upto == 10
    lw = vu.LiveWatch()
    for k in range(4):                                                       # moved, but never clearly apart
        lw.step(_stop(3.0 * k, 1.0, {"a": -60.0 - 2.5 * k, "b": -70.0 + 2.5 * k, "c": -75.0, "d": -82.0}))
    assert not lw.rode
