"""The Dreame family through Home Assistant: the owner's MOVA P10 Pro Ultra (robot_dreame.py; robot_driver_plan §3.6,
§9.6, §13-§16; robot contracts §3, §18; WP5).

The robot is tests/robot_fakes.FakeDreame: Tasshack's dreame_vacuum v2.0.3 as its source shows it, corrected by what
the owner's robot showed on 2026-11-27, on an invented floor (tests/fixtures/vacuum/dreame_p10_house.json: its fit
onto the floor "main", its camera, the floor's rooms, the rule its zones that reached the right room were sent by, a
sequence of its states as Home Assistant recorded them). The house is
test_vacuum_run's (calibration, backups, the tag on the robot) with test_robot_ha's Home Assistant fakes; its fake
Valetudo logs every request, and none may be made. Time moves only when the run engine waits (or a test ticks).
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_dreame as rd
from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import robot_mark as RM
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha import ws_robot_setup as wrs
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN
from tests.robot_fakes import P10_HOUSE, P10_TO_M, FakeDreame, FakeHaVacuum, p10_rooms
from tests.test_robot_contract import _same_tree
from tests.test_robot_ha import CTX, _wsc, _ha
from tests.test_vacuum_run import _bumps, _ws

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
FIX = Path(__file__).resolve().parent / "fixtures" / "robot"
ROOMS = p10_rooms()
# Four receivers on "main" (metres, the fabric's frame: x right, y down the plan).
RX = {"rx_garage_side": (1.0, -8.0), "rx_laundry": (9.0, -8.0), "rx_bedroom": (1.5, 10.0), "rx_bath": (9.0, 10.0)}


def _riding(dre):
    """The tag riding the robot, where its map puts it on "main"."""
    x, y = vi._apply(P10_TO_M, dre.x, dre.y)
    return [{"source": s, "rssi_samples": [round(-45 - 25 * math.log10(max(0.3, math.hypot(x - a, y - b))), 1)] * 12}
            for s, (a, b) in RX.items()]


def _link(dre, **kw):
    """The P10's map lined up with "main" (RL's link, its rooms kept): its live camera, millimetres, the fit."""
    dx, dy = vi._apply(P10_TO_M, -137, 4)
    return {"enabled": True, "map_id": "m_p10", "floor_id": "main", "to_m": list(P10_TO_M), "read": "camera_attrs",
            "ref": dre.cam, "format": "attrs", "vacuum_entity": dre.eid,
            "dock": {"x_frac": 0.32, "y_frac": 0.83, "x_m": round(dx, 3), "y_m": round(dy, 3)}, **kw}


def _p10(monkeypatch, *, link=True, use="full", **kw):
    """The house with the owner's P10 picked (no Valetudo address), the floor's rooms in the fabric, and its live camera's
    picture as the fake draws it. pics: every picture asked for, in order."""
    h, vs, reg, rob = _ha(monkeypatch, use=use)
    h.async_create_task = lambda coro: coro.close()            # the vacuum store's saves (robot_mark), not looked at here
    dre = FakeDreame(h, reg, **kw)
    vs.data["robot"]["entity"] = dre.eid
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: ROOMS)
    if link:
        vs.data["link"] = _link(dre)
    pics: list = []

    async def _image(hass, eid):
        pics.append((eid, len(h.services.calls)))
        if eid == dre.cam:
            return dre.picture()
        raise RuntimeError("camera off")
    monkeypatch.setattr(vi, "camera_image", _image)
    monkeypatch.setattr(vi, "tag_samples", lambda hass, tag, window: _riding(dre))
    dre.pics = pics
    return h, vs, dre, rob


def _drv(h, vs):
    d = vr.driver_for(h, vs)
    assert type(d) is rd.DreameDriver
    return d


def _clock(monkeypatch, dre):
    """Run-engine time is the robot's: each wait of the engine is one tick of it."""
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: dre.t))
    for k in ("DWELL_S", "DWELL_MORE_S"):
        monkeypatch.setattr(vr, k, 0.0)

    async def _wait(self, s):
        if self._stop.is_set():
            return True
        dre.tick()
        await asyncio.sleep(0)
        return self._stop.is_set()
    monkeypatch.setattr(vr.RunEngine, "_wait", _wait)


async def _run(h, **msg):
    conn = await _ws(wsv.ws_vacuum_run_start, h, **msg)
    if conn.error is None:
        await h.data[DOMAIN][vr.DATA_RUN]._task
    return conn


def _go(h, **msg):
    return asyncio.run(_run(h, **msg))


def _calls(h, service=None):
    return [(c["domain"], c["service"], c["data"]) for c in h.services.calls if service in (None, c["service"])]


def _run_ok(h, **msg):
    """A run, with the owner's one OK for a kind PadSpan has not driven (asked first, then given)."""
    conn = _go(h, **msg)
    if conn.error and conn.error[0] == "untested":
        conn = _go(h, ok_untested=True, **msg)
    return conn


# ── the robot and its kind ──────────────────────────────────────────────────

def test_the_owners_p10_is_a_dreame_robot_that_does_runs(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    drv = _drv(h, vs)
    assert (drv.kind, drv.tier, drv.tested, drv.can_run, drv.frames) == ("dreame", "runs", False, True, ("attrs", "valetudo"))
    c = drv.prof["companions"]
    assert (c["camera"], c["json_camera"], c["battery"], c["fast_mapping"], c["saved_cameras"]) == (
        dre.cam, dre.json_cam, dre.battery_id, dre.button, [])
    assert (drv.units_per_m({"format": "attrs"}), drv.units_per_m({"format": "valetudo"})) == (1000.0, 100.0)
    assert (drv.poll_s, drv.goto_timeout_s, drv.still_m, drv.refresh_s) == (3.0, 180.0, 0.1, 3)
    pick = next(r for r in rh.vacuum_entities(h) if r["entity_id"] == dre.eid)
    assert (pick["kind"], pick["tier"], pick["platform"]) == ("dreame", "runs", "dreame_vacuum")
    assert rob.log == [] and h.services.calls == []


# ── its status: its own word, never Home Assistant's "docked" (plan §13) ────

@pytest.mark.parametrize("raw, want", [
    ("cruising_point", "moving"), ("cruising_path", "moving"), ("idle", "idle"), ("standby", "idle"),
    ("sleeping", "idle"), ("returning", "returning"), ("paused", "paused"), ("remote_control", "manual_control"),
    ("error", "error"), ("zone_cleaning", "cleaning"), ("room_cleaning", "cleaning"), ("fast_mapping", "cleaning"),
    ("cleaning", "cleaning"), ("spot_cleaning", "cleaning"), ("shortcut", "cleaning"), ("water_check", "cleaning")])
def test_every_status_word_maps(monkeypatch, raw, want):
    h, vs, dre, rob = _p10(monkeypatch, on_power=False)      # off its dock's power: nothing counts as docked here
    dre.set(status=raw, ha="idle")
    assert asyncio.run(_drv(h, vs).state())["status"] == want


def test_home_assistants_docked_is_never_taken_and_an_unknown_word_is_counted_not_sent(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    # The owner's P10, 11:23: fast mapping across the house, Home Assistant saying docked all the while.
    dre.set(status="fast_mapping", ha="docked", x=-1824.0, y=9249.0)
    assert asyncio.run(drv.state())["status"] == "cleaning"
    for _ in range(2):
        dre.set(status="ota", ha="docked")                   # a word PadSpan has no meaning for
        st = asyncio.run(drv.state())
        assert st["status"] == "idle" and st["raw"] == "ota"   # Home Assistant's docked, not taken
    assert got.count("robot_drv:status_unknown") == 1 and "ota" not in " ".join(got)


EXPECT = {   # (Home Assistant's state, its status, its charging status) as the owner's P10 showed them -> PadSpan's
    ("docked", "sleeping", "charging"): "docked", ("docked", "standby", "not_charging"): "idle",
    ("idle", "standby", "not_charging"): "idle", ("idle", "returning", "return_to_charge"): "returning",
    ("returning", "returning", "return_to_charge"): "returning", ("returning", "returning", "charging"): "returning",
    ("returning", "charging", "charging"): "returning", ("docked", "charging", "charging"): "docked",
    ("cleaning", "zone_cleaning", "charging"): "cleaning", ("cleaning", "zone_cleaning", "not_charging"): "cleaning",
    ("paused", "paused", "not_charging"): "paused", ("paused", "zone_cleaning", "not_charging"): "cleaning",
    ("cleaning", "returning", "return_to_charge"): "returning", ("error", "zone_cleaning", "charging"): "cleaning",
    ("error", "idle", "not_charging"): "error", ("error", "standby", "not_charging"): "error",
    ("docked", "standby", "charging"): "docked",
    # A job held for a dry water tank: its status charging, Home Assistant paused (14:39).
    ("paused", "charging", "charging"): "paused",
    # The station washing the pads before a mop job, the robot still on its dock: busy, not docked (15:09).
    ("cleaning", "charging", "charging"): "cleaning",
    ("cleaning", "standby", "not_charging"): "idle"}


def test_the_owners_p10_through_an_afternoon_of_zone_cleans_and_a_mop_run(monkeypatch):
    """The owner's P10's states as Home Assistant recorded them (the fixture's timeline), state by state."""
    h, vs, dre, rob = _p10(monkeypatch)
    drv = _drv(h, vs)
    rows = P10_HOUSE["timeline"]
    assert len(rows) > 50
    for _t, ha, status, charging, _wash, error in rows:
        dre.set(ha=ha, status=status, charging_status=charging, error=error, paused=ha == "paused",
                job="zone" if ha in ("cleaning", "paused") else None)
        st = asyncio.run(drv.state())
        assert st["status"] == EXPECT[(ha, status, charging)], (_t, ha, status, charging)
        assert st["raw"] == status
        if st["status"] == "error":
            assert st["error"] == "Mop removed"
        else:
            assert st["error"] is None                       # "No error" is no error
    assert rob.log == [] and h.services.calls == []


def test_charged_full_on_its_dock_it_is_docked_by_its_own_docked_attribute_and_place(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, battery=100)
    drv = _drv(h, vs)
    dre.set(status="idle", ha="docked", charging_status="charging_completed")   # device.py:8211-8212
    assert asyncio.run(drv.state())["status"] == "docked"
    dre.set(x=1500.0, y=2000.0, frame_pos=(1500, 2000, 0))   # idle away from its dock: not docked, whatever it says
    assert asyncio.run(drv.state())["status"] == "idle"


def test_its_battery_from_its_sensor_else_its_own_attribute(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, battery=47)
    drv = _drv(h, vs)
    assert asyncio.run(drv.state())["battery"] == 47
    h.states.set(dre.battery_id, "unavailable")
    assert asyncio.run(drv.state())["battery"] == 47           # the vacuum's own `battery`


# ── the field rule: a charged robot on a powered dock (plan §13, contracts §18.1) ──

def test_a_run_needs_it_charging_on_its_dock_with_40_percent_and_nothing_is_sent(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, on_power=False, battery=33)        # the owner's P10 in the morning
    got = _bumps(monkeypatch)
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    assert _go(h).error[0] == "not_charging"
    dre.set(on_power=True, charging_status="charging", status="charging", ha="docked", battery=39)
    assert _go(h).error[0] == "battery_low_run"
    assert [x for x in got if x.startswith("robot_drv:start_")] == ["robot_drv:start_not_charging",
                                                                    "robot_drv:start_battery_low"]
    drv = _drv(h, vs)
    dre.set(battery=40)
    assert drv.start_refusal(asyncio.run(drv.state())) is None
    dre.set(battery=100, charging_status="charging_completed", status="idle")   # full: not charging, still on power
    assert drv.start_refusal(asyncio.run(drv.state())) is None
    assert h.services.calls == [] and vs.data["runs"] == [] and rob.log == []


@pytest.mark.parametrize("ha, status", [("paused", "paused"), ("cleaning", "zone_cleaning"), ("paused", "charging"),
                                        ("cleaning", "charging")])
def test_busy_at_start_is_robot_busy_and_never_stops_the_owners_job(monkeypatch, ha, status):
    h, vs, dre, rob = _p10(monkeypatch)
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    dre.set(ha=ha, status=status, paused=ha == "paused", job="zone")
    assert _go(h).error[0] == "robot_busy"
    assert h.services.calls == [] and vs.data["runs"] == []


def test_a_robot_that_stops_sending_frames_while_it_moves_is_not_answering(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    _clock(monkeypatch, dre)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    dre.set(status="cruising_point", ha="cleaning", job="goto", tour=[(500.0, 9000.0)])
    dre.freeze = True
    asyncio.run(drv.state())
    dre.t += 183.0                                           # 3 minutes of its time, no frame
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.state())
    assert e.value.code == "robot_silent" and got.count("robot_drv:robot_silent") == 1
    # On its dock no frame comes for hours, and nothing is wrong.
    dre.set(status="charging", ha="docked", job=None, tour=[])
    asyncio.run(drv.state())
    dre.t += 9000.0
    assert asyncio.run(drv.state())["status"] == "docked"


# ── where it is ─────────────────────────────────────────────────────────────

def test_its_place_and_heading(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    dre.set(status="standby", ha="idle", frame_pos=(1190, 698, 0))
    p = asyncio.run(drv.pose())
    assert (p["x"], p["y"], p["a"]) == (1190, 698, 90.0)       # heading 0 (+x) is Valetudo's 90
    assert p["seq"] == (dre.frame_id, dre.camera_attributes()["updated_at"].isoformat())
    dre.set(frame_pos=(1190, 698, 311), status="fast_mapping")
    assert asyncio.run(drv.pose())["a"] is None                # turning in place to scan: no heading
    dre.set(frame_pos=(1190, 698, 311), status="sleeping")
    assert asyncio.run(drv.pose())["a"] == (90 - 311) % 360
    # The "Map data" camera's link: centimetres, y down, and back to within 10 mm.
    vs.data["link"]["format"] = "valetudo"
    p = asyncio.run(drv.pose())
    assert (p["x"], p["y"]) == rd.to_cm(1190, 698) and all(abs(a - b) <= 10 for a, b in zip(rd.to_mm(*rd.to_cm(1190, 698)), (1190, 698)))
    dre.located = False
    dre.publish()
    assert asyncio.run(drv.pose()) is None and got.count("robot_drv:dreame_not_located") == 1


def test_the_fit_turns_round_to_the_millimetres_it_is_sent():
    inv = vi.invert(P10_TO_M)
    for x_mm, y_mm in ((0, 0), (-1824, 9249), (6471, -2948)):
        x_m, y_m = vi._apply(P10_TO_M, x_mm, y_mm)
        assert [round(v) for v in vi._apply(inv, x_m, y_m)] == [x_mm, y_mm]
    assert vi._apply(P10_TO_M, 0, 0) == pytest.approx((7.12, -6.27))      # its dock, on "main"


# ── room location runs ──────────────────────────────────────────────────────

@pytest.mark.parametrize("mode, end", [("cruise", "standby"), ("cruise", "idle"), ("cruise", "cruising_point"),
                                       ("emulated", "standby")])
def test_a_run_on_the_owners_floor_backs_up_goes_to_each_spot_in_millimetres_and_goes_home(monkeypatch, mode, end):
    h, vs, dre, rob = _p10(monkeypatch, mode=mode, cruise_end=end)
    _clock(monkeypatch, dre)
    order: list = []

    async def _backup(hass, note, keys, **kw):
        order.append(("backup", len(h.services.calls)))
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    got = _bumps(monkeypatch)
    first = _go(h, room="Kitchen")
    assert first.error[0] == "untested" and h.services.calls == [] and order == []     # the owner's one OK first
    conn = _go(h, room="Kitchen", ok_untested=True)
    assert conn.error is None, conn.error
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["via"] == "dreame" and run["backup_id"] == "bk_1"
    assert vs.data["robot"]["ok_kinds"] == ["dreame"] and order == [("backup", 0)]   # backed up before anything sent
    gotos = [c["data"] for c in h.services.calls if c["service"] == "vacuum_goto"]
    assert gotos and all(set(g) == {"entity_id", "x", "y"} and isinstance(g["x"], int) for g in gotos)
    for g in gotos:                                          # every spot in the Kitchen, sent in its millimetres
        x, y = vi._apply(P10_TO_M, g["x"], g["y"])
        assert vi.room_of(h, "main", x, y) == "Kitchen", g
    assert _calls(h)[-1] == ("vacuum", "return_to_base", {"entity_id": dre.eid})
    assert {c["service"] for c in h.services.calls} == {"vacuum_goto", "return_to_base"}   # no Wi-Fi asked, nothing else
    stops = run["stops"]
    assert stops and run["skipped"] == 0
    if end == "cruising_point":
        assert all(s["heading"] is None for s in stops)      # never settled: no heading kept
    else:
        assert all(isinstance(s["heading"], float) for s in stops)
    assert got.count("robot_drv:goto_sent") == len(gotos) and "robot_drv:untested_ok" in got
    assert rob.log == []


def test_a_robot_that_goes_by_its_camera_patrol_says_so_and_its_runs_count_its_spoken_message(monkeypatch):
    """The owner's P10, 2026-12-15: a room location run sends it to each spot in its camera patrol, and that patrol's
    spoken message ignores its volume at 0; it spoke. Its notes say so (the card warns before a run, and offers its
    switch while it is on), a run counts whether the message was still on, and PadSpan never changes the switch."""
    h, vs, dre, rob = _p10(monkeypatch)
    sw = "switch.p10_pro_ultra_streaming_voice_prompt"
    dre.reg.add(sw, "dreame_vacuum", "d4:f0:ea:5a:b1:c2_streaming_voice_prompt", "5f0c1d2e",
                translation_key="streaming_voice_prompt")
    h.states.set(sw, "on", {"friendly_name": "P10 Pro Ultra Streaming voice prompt"})
    drv = _drv(h, vs)
    assert drv.patrols() is True and drv.patrol_voice() is True
    assert drv.describe(vs.data["link"])["notes"][-1] == {"code": "patrol", "s": None}
    _clock(monkeypatch, dre)

    async def _backup(hass, note, keys, **kw):
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    got = _bumps(monkeypatch)
    assert _run_ok(h, room="Kitchen").error is None
    assert got.count("robot_run:patrol") == 1 and got.count("robot_run:patrol_voice_on") == 1
    assert not [c for c in h.services.calls if c["domain"] == "switch"] and h.states.get(sw).state == "on"
    h.states.set(sw, "off", {})
    assert _drv(h, vs).patrol_voice() is False
    h.states.remove(sw)
    assert _drv(h, vs).patrol_voice() is None
    # One that can't cruise reaches a spot by cleaning a small square there: no patrol, and nothing said.
    plain = dre.vacuum_attributes
    dre.vacuum_attributes = lambda: {**plain(), "capabilities": [c for c in plain()["capabilities"] if c != "cruising"]}
    dre.publish()
    assert _drv(h, vs).patrols() is False and all(n["code"] != "patrol" for n in _drv(h, vs).notes())


def test_a_stale_sample_is_never_an_arrival(monkeypatch):
    """Its place a frame behind (a new frame every third tick): each stop is where it really stood, at its spot."""
    h, vs, dre, rob = _p10(monkeypatch, frame_every=3)
    _clock(monkeypatch, dre)
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    assert _go(h, room="Kitchen").error is None
    run = vs.data["runs"][-1]
    gotos = [c["data"] for c in h.services.calls if c["service"] == "vacuum_goto"]
    assert run["state"] == "finished" and run["skipped"] == 0
    for s in run["stops"]:
        near = min(math.dist(vi._apply(P10_TO_M, g["x"], g["y"]), (s["x_m"], s["y_m"])) for g in gotos)
        assert near < 0.05, s


def test_the_owners_own_clean_mid_run_ends_it_and_sends_nothing_more(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    _clock(monkeypatch, dre)
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    real = dre._goto
    n = {"goto": 0}

    async def _goto(data):
        n["goto"] += 1
        await real(data)
        if n["goto"] == 2:                                   # someone starts a zone clean in the maker's app
            dre.set(status="zone_cleaning", ha="cleaning", job="zone",
                    tour=[(-1500.0, 3000.0), (-1500.0, 6000.0), (2500.0, 6000.0), (2500.0, 0.0)])
    h.services.handlers[("dreame_vacuum", "vacuum_goto")] = _goto
    assert _go(h, room="Kitchen").error is None
    assert vs.data["runs"][-1]["state"] == "taken_over"
    assert [c["service"] for c in h.services.calls] == ["vacuum_goto", "vacuum_goto"]   # no return_to_base


@pytest.mark.parametrize("key, translated, cause, want", [
    ("coordinate_outside_map", True, False, "unreachable"), ("already_at_coordinate", True, False, "there"),
    ("coordinate_outside_map", False, False, "unreachable"), ("already_at_coordinate", False, True, "there"),
    ("unavailable_while_draining", True, False, "refused")])
def test_what_a_refused_go_to_says(monkeypatch, key, translated, cause, want):
    h, vs, dre, rob = _p10(monkeypatch, mode="emulated")
    got = _bumps(monkeypatch)
    dre.translated, dre.key_on_cause = translated, cause
    drv = _drv(h, vs)
    if key == "coordinate_outside_map":
        x, y = 30000, 30000
    elif key == "already_at_coordinate":
        x, y = dre.frame_pos[0] + 40, dre.frame_pos[1]
    else:
        dre.draining, x, y = True, 1000, 3000
    if want == "refused":
        with pytest.raises(vr.RobotError) as e:
            asyncio.run(drv.goto(x, y))
        assert e.value.code == "refused" and got.count("robot_drv:goto_refused") == 1
    else:
        assert asyncio.run(drv.goto(x, y)) == want
    assert drv.seq_at_goto == (dre.frame_id, dre.camera_attributes()["updated_at"].isoformat())


def test_a_spot_off_its_map_is_skipped_and_a_low_battery_ends_the_run_with_nothing_more_sent(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    _clock(monkeypatch, dre)
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    real = dre._goto
    n = {"goto": 0}

    async def _goto(data):
        n["goto"] += 1
        if n["goto"] == 1:
            dre._refuse("coordinate_outside_map", x=data["x"], y=data["y"])
        if n["goto"] == 3:
            dre.battery = 15
        await real(data)
    h.services.handlers[("dreame_vacuum", "vacuum_goto")] = _goto
    assert _go(h, room="Entry").error is None
    run = vs.data["runs"][-1]
    assert run["state"] == "low_battery" and run["skipped"] >= 1
    assert [c["service"] for c in h.services.calls] == ["vacuum_goto"] * 3          # nothing after: not even home


def test_a_go_to_that_blocks_past_its_time_is_taken_as_sent_and_arrives_by_its_place(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    _clock(monkeypatch, dre)
    got = _bumps(monkeypatch)
    monkeypatch.setattr(rh, "SERVICE_TIMEOUT_S", 0.01)
    dre.goto_block_s = 1.0
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    assert _go(h, room="Laundry").error is None
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["skipped"] == 0 and run["stops"]
    assert got.count("robot_drv:goto_slow") == len([c for c in h.services.calls if c["service"] == "vacuum_goto"])


# ── links that cannot carry its runs ────────────────────────────────────────

def test_a_saved_map_or_another_robots_camera_is_refused_before_anything_is_read(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    h.services.calls.clear()
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    dre.reg.add(dre.saved_cam, "dreame_vacuum", "d4:f0:ea:5a:b1:c2_map_1", "5f0c1d2e")
    vs.data["link"]["ref"] = dre.saved_cam
    assert _go(h).error[0] == "map_saved_frame"
    vs.data["link"]["ref"] = "camera.someone_elses_map"
    assert _go(h).error[0] == "map_other_robot"
    assert h.services.calls == [] and dre.pics == []


# ── the frame check before anything lands on its map by the link (plan §16) ──

def test_a_map_made_again_in_the_same_frame_passes_and_its_floor_is_kept_as_the_links(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, dock=(-113.0, 15.0))   # map 5's charger: its map made again, same heading
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    lk = vs.data["link"]
    assert "footprint" not in lk
    assert asyncio.run(drv.frame_check(lk)) is None            # the floor's rooms say so, and its floor is kept
    assert isinstance(lk.get("footprint"), dict) and vs.store.async_save.await_count >= 1
    assert asyncio.run(drv.frame_check(lk)) is None            # then the floor it reached says so
    assert [x for x in got if x.startswith("robot_drv:frame")] == ["robot_drv:frame_ok", "robot_drv:frame_baseline",
                                                                   "robot_drv:frame_ok"]
    assert dre.pics and dre.pics[0][0] == dre.cam and h.services.calls == []


# FRAME_KEEP 0.85 of the floor on the floor kept: the owner's real reached floor keeps 0.92 at 5°, 0.82 at 10°; the
# fake's invented floor (its rooms filled whole) keeps more at 5° and less than 0.85 at 15°.
@pytest.mark.parametrize("turn, kept", [(0.0, True), (2.0, True), (5.0, True), (15.0, False), (90.0, False),
                                        (180.0, False)])
def test_a_map_made_again_turned_about_its_dock_is_refused(monkeypatch, turn, kept):
    h, vs, dre, rob = _p10(monkeypatch)
    drv = _drv(h, vs)
    lk = vs.data["link"]
    assert asyncio.run(drv.frame_check(lk)) is None            # linked as it was
    dre.turn_deg = turn                                        # a new map, its frame turned about the same dock
    dre.publish()
    assert asyncio.run(drv.frame_check(lk)) == (None if kept else "map_changed")


def test_without_its_floor_kept_a_turned_map_is_caught_by_the_floors_rooms(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, turn_deg=90.0)
    got = _bumps(monkeypatch)
    lk = vs.data["link"]
    assert asyncio.run(_drv(h, vs).frame_check(lk)) == "map_changed" and "footprint" not in lk
    assert "robot_drv:frame_moved" in got


def test_a_dock_moved_a_metre_no_map_yet_and_nothing_to_compare(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, dock=(-1137.0, 4.0))
    drv = _drv(h, vs)
    assert asyncio.run(drv.frame_check(vs.data["link"])) == "map_changed"
    h, vs, dre, rob = _p10(monkeypatch, mapped=False)
    assert asyncio.run(_drv(h, vs).frame_check(vs.data["link"])) == "map_not_ready"
    h, vs, dre, rob = _p10(monkeypatch)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: {})      # no rooms, no floor kept
    assert asyncio.run(_drv(h, vs).frame_check(vs.data["link"])) == "map_unknown"


def test_a_saved_map_is_checked_by_its_own_rooms(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    lk = vs.data["link"]
    lk["robot_rooms"] = vi.room_centres(vi.plain_attrs(h.states.get(dre.cam).attributes)[0])
    assert asyncio.run(drv.frame_check(lk)) is None and "robot_drv:map_rooms" in got
    lk["robot_rooms"] = {k: [x + 2000, y] for k, (x, y) in lk["robot_rooms"].items()}
    assert asyncio.run(drv.frame_check(lk)) == "map_changed"


def test_a_start_on_a_turned_map_is_refused_before_anything_is_sent(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, turn_deg=90.0)
    vs.data["robot"]["ok_kinds"] = ["dreame"]
    assert _go(h).error[0] == "map_changed"
    assert h.services.calls == [] and vs.data["runs"] == []


def test_its_runs_plan_only_on_the_rooms_it_reached(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    drv = _drv(h, vs)
    lk = vs.data["link"]
    assert asyncio.run(drv.frame_check(lk)) is None            # its floor kept
    plan = asyncio.run(drv.plan(lk, None, None))
    reached = {n for n, r in P10_HOUSE["rooms"].items() if r["reached"] in ("inside", "partly")}
    assert "Garage" not in plan["rooms"] and "Upper Deck" not in plan["rooms"]
    assert set(plan["rooms"]) <= reached and {"Kitchen", "Entry", "Living Room"} <= set(plan["rooms"])
    for s in plan["spots"]:
        assert isinstance(s["x"], int) and dre.check_point(s["x"], s["y"]), s
    status = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert status["map_check"] is None and set(status["rooms"]) == set(plan["rooms"])


# ── its map imported from its camera ────────────────────────────────────────

def test_a_robot_with_no_map_yet_is_said_plainly_on_import(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, mapped=False, link=False)
    conn = asyncio.run(_ws(wsv.ws_vacuum_import_preview, h, entity_id=dre.cam))
    assert conn.error == ("map_not_ready", "The robovac has no map yet: let it finish a mapping run, then read its camera again")
    rows = {r["feature"]: (r["state"], r["why"], r["link"]) for r in _drv(h, vs).describe(None)["rows"]}
    assert rows["map"] == rows["live"] == rows["runs"] == ("step", "map_not_ready", "/config/devices/device/5f0c1d2e")


def test_its_import_keeps_its_map_id_and_the_floor_it_reached_and_a_valetudo_import_keeps_none(monkeypatch):
    from tests.test_vacuum_import import FIXTURE, _Fabric, _Maps, _Model
    h, vs, dre, rob = _p10(monkeypatch, link=False)
    ms, mdl = _Maps(), _Model()
    h.data[DOMAIN].update({DATA_MAPS: ms, DATA_MODEL: mdl, DATA_FABRIC: _Fabric()})
    conn = asyncio.run(_ws(wsv.ws_vacuum_import_preview, h, entity_id=dre.cam))
    assert conn.error is None and "footprint" not in conn.result      # it stays on the server
    assert conn.result["robot_map_id"] == "2" and conn.result["robot_rooms"] is None   # unsaved: no rooms of its own
    assert isinstance(vs.preview["footprint"], dict)
    asyncio.run(_ws(wsv.ws_vacuum_import_commit, h, floor_id="main"))
    lk = vs.data["link"]
    assert lk["robot_map_id"] == "2" and isinstance(lk["footprint"], dict) and "robot_rooms" not in lk
    assert lk["read"] == "camera_attrs" and lk["ref"] == dre.cam
    # A Valetudo map file: its link keys exactly as before.
    h.data[DOMAIN][DATA_MAPS] = _Maps()
    vs.data["link"] = None
    asyncio.run(_ws(wsv.ws_vacuum_import_preview, h, json_text=FIXTURE.read_text(encoding="utf-8")))
    assert not {"robot_rooms", "robot_map_id", "footprint"} & set(vs.preview)
    # A saved Dreame map brings its rooms' centres.
    h2, vs2, dre2, _ = _p10(monkeypatch, link=False, saved=True)
    c = asyncio.run(_ws(wsv.ws_vacuum_import_preview, h2, entity_id=dre2.cam)).result
    assert c["robot_rooms"] and set(c["robot_rooms"]) == {str(k) for k in dre2.segments()} and c["robot_map_id"] == "1"


# ── PadSpan's rooms as zones, proven on the owner's P10 (plan §16) ──────────

def _zones(lk: dict, names: list[str]) -> list[list[int]]:
    """PadSpan's rooms as the zones a preset sends (robot_presets.room_zones, the one zone rule), room by room."""
    here = rp.floor_rooms(ROOMS, lk["floor_id"])
    return [r for n in names for r in rp.room_zones(here, n, lk["to_m"])]


def test_padspans_rooms_as_zones_land_in_the_ones_that_reached_the_right_room():
    """The one zone rule (robot_presets, WP11) against the boxes that reached the right room on the owner's P10
    (each room's box 150 mm in from its edges, plan §16): every rectangle's middle lies in that room's field box, and
    the room's largest rectangle covers most of it. WP11's rule keeps clear of the neighbouring rooms only, so its
    rectangles may run past the field box on an outer wall."""
    lk = {"to_m": list(P10_TO_M), "floor_id": "main"}
    for name, (bx0, by0, bx1, by1) in P10_HOUSE["zones_sent"].items():
        rects = _zones(lk, [name])
        assert 1 <= len(rects) <= rp.ZONE_RECTS, name
        for x0, y0, x1, y1 in rects:
            assert bx0 <= (x0 + x1) / 2 <= bx1 and by0 <= (y0 + y1) / 2 <= by1, name
        x0, y0, x1, y1 = rects[0]
        over = max(0, min(x1, bx1) - max(x0, bx0)) * max(0, min(y1, by1) - max(y0, by0))
        assert over >= 0.5 * (bx1 - bx0) * (by1 - by0), name
    assert _zones({**lk, "floor_id": "upper"}, []) == []
    with pytest.raises(vi.VacuumImportError):
        _zones({**lk, "to_m": [0, 0, 0, 0, 0, 0]}, ["PowderRoom"])


def test_a_zone_clean_checks_the_frame_then_sends_the_zones_as_the_one_who_asked(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    zones = _zones(vs.data["link"], ["PowderRoom", "Laundry"])
    assert drv.can_zones() and not drv.can_rooms()              # no saved map: zones only
    asyncio.run(drv.clean_zones(zones, context=CTX))
    assert dre.pics[0] == (dre.cam, 0)                          # its picture first, before anything was sent
    c = h.services.calls[-1]
    assert (c["domain"], c["service"], c["data"], c["context"]) == (
        "dreame_vacuum", "vacuum_clean_zone", {"zone": zones, "repeats": 1, "entity_id": dre.eid}, CTX)
    assert dre.status == "zone_cleaning" and dre.zones == zones
    assert asyncio.run(drv.state())["status"] == "cleaning" and "robot_drv:clean_zone_sent" in got
    # The robot does its own job: out, round the zone, home, and its unsaved map made again.
    dre.tick(20)
    assert (dre.status, dre.ha, dre.map_id) == ("charging", "docked", 3)


def test_a_zone_clean_on_a_turned_map_is_refused_and_nothing_is_sent(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    drv = _drv(h, vs)
    zones = _zones(vs.data["link"], ["Entry"])
    assert asyncio.run(drv.frame_check(vs.data["link"])) is None
    dre.turn_deg = 90.0
    dre.publish()
    with pytest.raises(vr.RunRefused) as e:
        asyncio.run(drv.clean_zones(zones))
    assert e.value.code == "map_changed" and h.services.calls == []
    dre.turn_deg = 0.0
    dre.publish()
    with pytest.raises(vr.RobotError):
        asyncio.run(drv.clean_zones([[1, 2, 1, 9]]))           # a zone with no width
    assert h.services.calls == []


def test_a_held_job_is_stopped_before_a_new_one_is_sent(monkeypatch):
    """The owner's P10 went on with a Kitchen zone held for a dry water tank when an Entry zone was sent (plan §17)."""
    h, vs, dre, rob = _p10(monkeypatch)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    dre.set(ha="paused", status="charging", paused=True, job="zone", error="water_tank_dry")
    asyncio.run(drv.clean_zones(_zones(vs.data["link"], ["Entry"])))
    assert [c["service"] for c in h.services.calls] == ["stop", "vacuum_clean_zone"]
    assert "robot_drv:held_job_stopped" in got
    h.services.calls.clear()
    dre.set(ha="paused", status="paused", paused=True, job="zone")
    asyncio.run(drv.start())
    assert [c["service"] for c in h.services.calls] == ["stop", "start"]


def test_home_assistant_refusing_a_clean_is_ha_refused(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)

    def offline(data):
        dre._refuse("device_unavailable")
    h.services.handlers[("dreame_vacuum", "vacuum_clean_zone")] = offline
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.clean_zones(_zones(vs.data["link"], ["Entry"])))
    assert e.value.code == "ha_refused" and "robot_drv:control_failed" in got


def test_its_own_rooms_on_a_saved_map(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    segs = asyncio.run(drv.segments())
    assert [s["id"] for s in segs] == [str(k) for k in sorted(dre.segments())] and drv.can_rooms()
    asyncio.run(drv.clean_rooms(["1", "3"], context=CTX))
    c = h.services.calls[-1]
    assert (c["service"], c["data"], c["context"]) == ("vacuum_clean_segment",
                                                       {"segments": [1, 3], "repeats": 1, "entity_id": dre.eid}, CTX)
    assert dre.status == "room_cleaning" and "robot_drv:clean_segment_sent" in got
    n = len(h.services.calls)
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.clean_rooms(["1", "99"]))
    assert e.value.code == "preset_stale" and len(h.services.calls) == n
    h2, vs2, dre2, _ = _p10(monkeypatch)                       # its map not saved: no rooms of its own
    drv2 = _drv(h2, vs2)
    assert asyncio.run(drv2.segments()) is None and not drv2.can_rooms()
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv2.clean_rooms(["1"]))
    assert e.value.code == "not_supported" and h2.services.calls == []


# ── setup without the maker's app (plan §15) ────────────────────────────────

def test_its_map_none_unsaved_or_saved_in_the_cards_setup(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, mapped=False, link=False)
    assert _drv(h, vs).describe(None)["setup"]["map"] == "none"
    h, vs, dre, rob = _p10(monkeypatch)
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert (s["map"], s["map_count"], s["mapping"], s["stopped_away"], s["can_map"], s["names"]) == (
        "unsaved", 0, None, False, None, [])
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    drv = _drv(h, vs)
    s = drv.describe(vs.data["link"])["setup"]
    assert (s["map"], s["map_count"], s["names"], s["names_from"]) == ("saved", 1, [], None)
    asyncio.run(drv.name_plan(vs.data["link"]))                # a read with the rooms works its rooms' match out
    s = drv.describe(vs.data["link"])["setup"]
    assert s["names"] and s["names_from"] == "boxes"


def test_a_working_map_it_has_not_saved_is_said_and_mapping_stays_the_step(monkeypatch):
    """The owner's P10, 2026-11-29: its map camera shows a working map (map_id 2, is_empty false) it cleans by, but
    has_saved_map false, map_count 0 and no rooms: its first mapping ran flat on an unpowered dock. A Dreame robot
    divides a map into rooms only once it is saved, so the map stays unsaved (Map this floor the step, the card's
    words say why) and has_rooms says naming has nothing to name yet."""
    h, vs, dre, rob = _p10(monkeypatch)
    got = _bumps(monkeypatch)
    cam = h.states.get(dre.cam).attributes
    assert cam["map_id"] == 2 and cam["is_empty"] is False
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert (s["map"], s["working"], s["has_rooms"], s["names"]) == ("unsaved", True, False, [])
    assert "robot_drv:map_working" in got and "robot_drv:map_unsaved" in got
    # Its camera with no whole map (is_empty true, or no map id): not a working one.
    for over in ({"is_empty": True}, {"map_id": None}):
        h.states.set(dre.cam, h.states.get(dre.cam).state, {**cam, **over})
        assert _drv(h, vs).describe(vs.data["link"])["setup"]["working"] is False, over
    # Saved: its rooms are there, and the working flag is the unsaved map's alone.
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert (s["map"], s["working"], s["has_rooms"]) == ("saved", False, True)
    # No map in the camera yet.
    h, vs, dre, rob = _p10(monkeypatch, mapped=False)
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert (s["map"], s["working"], s["has_rooms"]) == ("none", False, False)


def test_mapping_a_floor_from_its_dock_and_its_progress(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, battery=80)
    got = _bumps(monkeypatch)
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map"))
    assert conn.error is None, conn.error
    c = h.services.calls[-1]
    assert (c["domain"], c["service"], c["data"], c["context"]) == ("button", "press", {"entity_id": dre.button}, CTX)
    # Home Assistant says docked; its status says fast_mapping, and that is what PadSpan goes by (plan §13).
    assert h.states.get(dre.eid).state == "docked" and dre.status == "fast_mapping"
    drv = _drv(h, vs)
    dre.tick(2)
    assert asyncio.run(drv.state())["status"] == "cleaning"
    m = drv.describe(vs.data["link"])["setup"]["mapping"]
    assert m["area_m2"] == 4 and m["battery"] == 76 and m["at_dock"] is False
    # While it maps, the block the card reads is the UI lane's mapping fixture's, key for key (contracts §25.1), but
    # its line-up, which the status adds (ws_vacuum._robot_status, robot_lineup.status_of).
    want = json.loads((FIX / "status_dreame_mapping.json").read_text(encoding="utf-8"))["driver"]["setup"]
    want.pop("lineup")
    _same_tree(drv.describe(vs.data["link"])["setup"], want)
    assert conn.result["driver"]["setup"]["can_map"] == "robot_busy"
    dre.tick(40)                                               # round the house and home: its map saved
    s = drv.describe(vs.data["link"])["setup"]
    assert (dre.status, s["map"], s["mapping"]) == ("charging", "saved", None) and "robot_drv:mapping_started" in got


def test_map_this_floor_marks_its_run_for_the_beacon_program_and_a_refusal_takes_the_mark_back(monkeypatch):
    """The owner, 2026-11-30: "The map house should by default have the 90 pauses for beacon data". Map this floor
    marks its run as PadSpan's mapping run before the button is pressed (robot_beacon.note_mapping); refused, no
    mark is left for a later clean to take."""
    h, vs, dre, rob = _p10(monkeypatch, battery=80)
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map"))
    assert conn.error is None, conn.error
    mark = RM.mark(vs)
    assert isinstance(mark, dict) and mark["how"] == "mapping" and mark["preset"] is None
    h, vs, dre, rob = _p10(monkeypatch, on_power=False)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == "not_charging"
    assert RM.mark(vs) is None


def test_a_refused_map_this_floor_never_ends_a_mark_it_did_not_set(monkeypatch):
    """Review of 0.38.382's branch: a refused Map this floor (the robovac off its dock, the Beacon program off as on every
    house) ended the mark of PadSpan's clean going, so its error later was not sent home. A refusal ends only the mark
    its own press set."""
    h, vs, dre, rob = _p10(monkeypatch, on_power=False)
    RM.start(vs, "card")
    vs.data["robot"][RM.MARK]["seen"] = True                    # out on PadSpan's clean
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == "not_charging"
    assert RM.padspans(vs) and RM.mark(vs)["how"] == "card"


def test_a_held_mapping_run_reads_paused_so_its_own_start_carries_it_on(monkeypatch):
    """Tasshack's fast_mapping_paused (device.py:9320): its status word can stay fast_mapping, or read idle or standby,
    while Home Assistant says docked; its `paused` and `mapping` attributes say it is held (review, 2026-11-30)."""
    h, vs, dre, rob = _p10(monkeypatch, battery=80)
    asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map"))
    drv = _drv(h, vs)
    dre.tick(2)
    assert asyncio.run(drv.state())["status"] == "cleaning"
    for word in ("fast_mapping", "idle", "standby"):
        dre.set(status=word, ha="docked", paused=True)
        assert asyncio.run(drv.state())["status"] == "paused", word
    dre.set(status="fast_mapping", ha="docked", paused=False)
    assert asyncio.run(drv.state())["status"] == "cleaning"
    # Not a mapping run: a zone clean's words read as they always did (the fixture's timeline holds the rest).
    dre.set(job="zone", status="zone_cleaning", ha="paused", paused=True)
    assert asyncio.run(drv.state())["status"] == "cleaning"


def test_mapping_is_refused_off_power_under_40_percent_or_busy_and_nothing_is_pressed(monkeypatch):
    for kw, code in (({"on_power": False}, "not_charging"), ({"battery": 35}, "battery_low_run")):
        h, vs, dre, rob = _p10(monkeypatch, **kw)
        assert _drv(h, vs).describe(vs.data["link"])["setup"]["can_map"] == code
        assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == code
        assert h.services.calls == []
    h, vs, dre, rob = _p10(monkeypatch, button=False)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == "not_supported"


def test_a_mapping_run_that_ran_flat_away_from_its_dock_left_its_map_unsaved(monkeypatch):
    """The owner's P10, 11:41: fast mapping from 33 %, ended at 15 % away from any charger, map_count 0."""
    h, vs, dre, rob = _p10(monkeypatch, battery=40)
    got = _bumps(monkeypatch)
    dre.dies_mapping = True
    asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map"))
    dre.tick(16)
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert (s["map"], s["map_count"], s["stopped_away"], s["mapping"]) == ("unsaved", 0, True, None)
    assert dre.battery <= 15 and "robot_drv:map_unsaved" in got


def _names(h, vs):
    """Its rooms matched to PadSpan's, as the card reads them: a status read with the rooms."""
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    return {n["segment_id"]: n for n in r["driver"]["setup"]["names"]}, r["driver"]["setup"]["names_from"]


def _robot_names(h, dre):
    return {r["id"]: r["name"] for r in h.states.get(dre.eid).attributes["rooms"]["Map 1"]}


def test_its_rooms_named_from_padspans_floor_plan(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    assert drv.describe(vs.data["link"])["setup"]["names"] == []      # worked out on a read with the rooms
    names, src = _names(h, vs)
    assert src == "boxes" and "robot_drv:names_boxes" in got
    for k, s in dre.segments().items():                        # each robot room lands in the PadSpan room it was drawn from
        n = names[str(k)]
        assert (n["robot_name"], n["room"], n["case"], n["rooms"]) == (f"Room {k}", s["room"], "one", [s["room"]]), n
    # Kept for the reads between, while nothing it was made of changes.
    assert drv.describe(vs.data["link"])["setup"]["names"] == list(names.values())
    ask = [{"segment_id": k, "name": n["room"]} for k, n in names.items()][:3]
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=ask))
    assert conn.error is None
    sent = [c["data"] for c in h.services.calls if c["service"] == "vacuum_rename_segment"]
    assert sent == [{"segment_id": int(a["segment_id"]), "segment_name": a["name"], "entity_id": dre.eid} for a in ask]
    assert all(c["context"] is CTX for c in h.services.calls) and got.count("robot_drv:segment_renamed") == 3
    assert {r["name"] for r in asyncio.run(drv.segments())} >= {a["name"] for a in ask}
    # Renamed, its rooms are matched again (their names are part of what the match was made of).
    assert drv.describe(vs.data["link"])["setup"]["names"] == []
    n = len(h.services.calls)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=[*ask, {"segment_id": "99", "name": "X"}])
                       ).error[0] == "segment_gone"
    assert len(h.services.calls) == n                          # checked before anything was sent
    long = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=[{"segment_id": "1", "name": "A" * 30}]))
    renamed = [c for c in h.services.calls if c["service"] == "vacuum_rename_segment"]
    assert long.error is None and renamed[-1]["data"]["segment_name"] == "A" * rd.NAME_MAX
    # Named, its map is backed up on the robot, as the one who named them (the owner approved it, 2026-11-30).
    assert h.services.calls[-1]["service"] == "vacuum_backup_map" and h.services.calls[-1]["context"] is CTX
    h2, vs2, dre2, _ = _p10(monkeypatch)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h2, action="names", names=ask)).error[0] == "map_not_saved"
    assert _names(h2, vs2) == ({}, None) and h2.services.calls == []


def test_one_robot_room_over_two_of_padspans_is_split_along_padspans_wall_then_each_part_named(monkeypatch):
    """The robot made one room of the laundry and the pantry: split along PadSpan's wall between them (in its
    millimetres, through the link), read back on its map, and each part named after the room it lies in."""
    rest = [n for n in sorted(rp.floor_rooms(ROOMS, "main")) if n not in ("Laundry", "Pantry", "Upper Deck", "Garage")]
    layout = {1: ["Laundry", "Pantry"], **{k: [n] for k, n in enumerate(rest, 2)}}
    h, vs, dre, rob = _p10(monkeypatch, saved=True, layout=layout)
    vs.data["link"]["robot_rooms"] = vi.room_centres(vi.plain_attrs(h.states.get(dre.cam).attributes)[0])
    got = _bumps(monkeypatch)
    names, _ = _names(h, vs)
    assert (names["1"]["case"], names["1"]["rooms"], names["1"]["wall"]) == ("split", ["Laundry", "Pantry"], True)
    assert all(names[str(k)]["case"] == "one" for k in layout if k != 1)
    ask = [{"segment_id": k, "name": n["room"]} for k, n in names.items() if k != "1"]
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=ask, splits=["1"]))
    assert conn.error is None, conn.error
    split = [c for c in h.services.calls if c["service"] == "vacuum_split_segments"]
    assert len(split) == 1 and split[0]["data"]["segment"] == 1 and split[0]["context"] is CTX
    x1, y1, x2, y2 = split[0]["data"]["line"]
    assert all(isinstance(v, int) for v in split[0]["data"]["line"])
    (wx1, wy1), (wx2, wy2) = vi._apply(P10_TO_M, x1, y1), vi._apply(P10_TO_M, x2, y2)
    assert abs(wy1 + 6.5) < 0.01 and abs(wy2 + 6.5) < 0.01 and min(wx1, wx2) < 8.0 < 9.8 < max(wx1, wx2)
    # The new room is named after the PadSpan room it lies in, and so is the part the old id kept; the split comes
    # before any name.
    new = max(dre.layout)
    assert sorted([dre.layout[1], dre.layout[new]]) == [["Laundry"], ["Pantry"]]
    robot = _robot_names(h, dre)
    assert robot[1] == dre.layout[1][0] and robot[new] == dre.layout[new][0]
    assert {robot[int(a["segment_id"])] for a in ask} == {a["name"] for a in ask}
    i = [c["service"] for c in h.services.calls].index("vacuum_split_segments")
    assert "vacuum_rename_segment" not in [c["service"] for c in h.services.calls[:i]]
    assert got.count("robot_drv:segment_split") == 1 and got.count("robot_drv:segment_renamed") == len(ask) + 2
    # The link keeps its rooms' centres as they are now (the same frame): a start is not refused for the split.
    assert set(vs.data["link"]["robot_rooms"]) == {str(k) for k in dre.layout}


def test_two_robot_rooms_in_one_of_padspans_are_merged_or_numbered_as_the_owner_chooses(monkeypatch):
    rest = [n for n in sorted(rp.floor_rooms(ROOMS, "main")) if n not in ("Living Room", "Upper Deck", "Garage")]
    layout = {1: ["Living Room|a"], 2: ["Living Room|b"], **{k: [n] for k, n in enumerate(rest, 3)}}
    h, vs, dre, rob = _p10(monkeypatch, saved=True, layout=layout)
    got = _bumps(monkeypatch)
    names, _ = _names(h, vs)
    assert names["1"]["case"] == names["2"]["case"] == "several" and names["1"]["room"] == "Living Room"
    assert names["1"]["group"] == ["1", "2"] and names["1"]["merge"] is True    # the larger half first; they touch
    # Numbered: two names, nothing merged.
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=[{"segment_id": "1", "name": "Living Room"},
                                                                          {"segment_id": "2", "name": "Living Room 2"}]))
    assert conn.error is None and _robot_names(h, dre)[2] == "Living Room 2"
    assert not [c for c in h.services.calls if c["service"] == "vacuum_merge_segments"]
    # Merged: one room, named once it shows on its map.
    names, _ = _names(h, vs)
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", merges=[["1", "2"]]))
    assert conn.error is None, conn.error
    merge = [c for c in h.services.calls if c["service"] == "vacuum_merge_segments"]
    assert [c["data"]["segments"] for c in merge] == [[1, 2]] and 2 not in dre.layout
    assert _robot_names(h, dre)[1] == "Living Room" and got.count("robot_drv:segment_merged") == 1


def test_a_split_or_merge_is_checked_before_anything_is_sent_and_one_that_never_shows_stops_the_rest(monkeypatch):
    layout = {1: ["Laundry", "Pantry"], 2: ["Living Room|a"], 3: ["Living Room|b"], 4: ["Kitchen"]}
    h, vs, dre, rob = _p10(monkeypatch, saved=True, layout=layout)
    got = _bumps(monkeypatch)
    names, _ = _names(h, vs)
    for msg, code in (({"splits": ["4"]}, "rooms_changed"),                       # one room, nothing to split
                      ({"merges": [["2", "4"]]}, "rooms_changed"),                 # not one PadSpan room
                      ({"merges": [["2"]]}, "rooms_changed"),                      # a merge is two rooms or more
                      ({"splits": ["9"]}, "segment_gone")):
        conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", **msg))
        assert conn.error is not None and conn.error[0] == code, (msg, conn.error)
    dre.set(status="sweeping", ha="cleaning", charging_status="not_charging", job="clean")
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", splits=["1"])).error[0] == "robot_busy"
    assert h.services.calls == []
    dre.set(status="charging", ha="docked", charging_status="charging", job=None)
    # A clean that starts while the split is read back: the merge and the names are not sent to it.
    split = h.services.handlers[("dreame_vacuum", "vacuum_split_segments")]

    def _split_then_clean(data):
        out = split(data)
        dre.set(status="sweeping", ha="cleaning", charging_status="not_charging", job="clean")
        return out
    h.services.handlers[("dreame_vacuum", "vacuum_split_segments")] = _split_then_clean
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", splits=["1"], merges=[["2", "3"]],
                            names=[{"segment_id": "4", "name": "Kitchen"}]))
    assert conn.error is not None and conn.error[0] == "robot_busy", conn.error
    assert [c["service"] for c in h.services.calls] == ["vacuum_split_segments"]
    h, vs, dre, rob = _p10(monkeypatch, saved=True, layout=layout)
    got = _bumps(monkeypatch)
    names, _ = _names(h, vs)
    # The robot takes the split and shows nothing (a line it would not cut along): said, nothing more sent.
    monkeypatch.setattr(rd, "EDIT_WAIT_S", 0.0)
    h.services.handlers[("dreame_vacuum", "vacuum_split_segments")] = lambda data: None
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", splits=["1"], merges=[["2", "3"]],
                            names=[{"segment_id": "4", "name": "Kitchen"}]))
    assert conn.error[0] == "map_edit_unseen" and "robot_drv:map_edit_unseen" in got
    assert [c["service"] for c in h.services.calls] == ["vacuum_split_segments"]
    h2, vs2, dre2, _ = _p10(monkeypatch)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h2, action="names", splits=["1"])).error[0] == "map_not_saved"
    assert h2.services.calls == []


def test_the_setup_command_is_an_administrators_behind_the_add_on_and_not_during_a_run(monkeypatch):
    src = (CC / "ws_robot_setup.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_robot_setup"):]
    assert "@websocket_api.require_admin" in src and body.index("_refused(") < body.index("_store(")
    monkeypatch.setattr(vi, "licensed", lambda hass: False)
    h, vs, dre, rob = _p10(monkeypatch)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == "addon_required"
    monkeypatch.setattr(vi, "licensed", lambda hass: True)
    eng = vr.engine(h, vs)
    eng._task = SimpleNamespace(done=lambda: False)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error == ("busy", "Stop the run first")
    eng._task = None
    vs.data["robot"]["entity"] = "vacuum.roomba"               # any other vacuum: no setup steps
    FakeHaVacuum(h, dre.reg)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == "not_supported"
    assert h.services.calls == []
    from custom_components.padspan_ha import websocket as W
    assert "ws_robot_setup import WS_COMMANDS" in (CC / "websocket.py").read_text(encoding="utf-8") and W


# ── its card (contracts §5.2, §6.2) ─────────────────────────────────────────

def test_its_status_is_the_one_the_card_reads(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch)
    r = json.loads(json.dumps(asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result))
    want = json.loads((FIX / "status_dreame.json").read_text(encoding="utf-8"))
    drv_got = {k: v for k, v in r["driver"].items() if k != "setup"}
    # refresh_s and the cloud note's seconds: 3 as measured on the owner's P10 (plan §14), the fixture's 10 assumed.
    assert drv_got["refresh_s"] == 3 and drv_got["notes"] == [{"code": "cloud", "s": 3}, {"code": "schedules", "s": None},
                                                              {"code": "patrol", "s": None}]   # it cruises to a spot
    for k in ("kind", "tier", "tested", "ok", "can_run", "buttons", "rows", "suggest_url"):
        assert drv_got[k] == want["driver"][k], k
    assert drv_got["entity_id"] == dre.eid and drv_got["camera"] == dre.cam
    assert drv_got["device_url"] == "/config/devices/device/5f0c1d2e"
    _same_tree(drv_got, want["driver"])
    _same_tree(r["state"], want["state"])
    assert r["state"]["status"] == "docked" and r["state"]["raw"] == "charging" and r["state"]["battery"] == 96
    assert set(r["driver"]["setup"]) == {"map", "map_count", "mapping", "stopped_away", "can_map", "names",
                                         "names_from", "working", "has_rooms", "linked_map", "backup", "recovery",
                                         "anchored", "map_differs", "lineup"}
    # The card's Set up reads this block (contracts §25.1): its key tree is the UI lane's fixture's.
    _same_tree(r["driver"]["setup"], json.loads((FIX / "status_dreame_setup.json").read_text(encoding="utf-8"))["driver"]["setup"])
    assert rob.log == [] and h.services.calls == []


def test_find_mistakes_after_its_first_run_and_another_saved_map_only_noted(monkeypatch):
    h, vs, dre, rob = _p10(monkeypatch, saved=True)
    got = _bumps(monkeypatch)
    drv = _drv(h, vs)
    rows = lambda: {r["feature"]: (r["state"], r["why"], r["note"]) for r in drv.describe(vs.data["link"])["rows"]}
    assert rows()["find"] == ("step", "first_run", None) and rows()["map"] == ("yes", None, None)
    vs.data["runs"] = [{"id": "rr_1", "via": "dreame", "stops": [{"x_m": 1}]}]
    vs.data["link"]["robot_map_id"] = "7"                     # imported from another of its saved maps
    r = rows()
    assert r["find"] == ("yes", None, None) and r["map"] == ("yes", None, "map_other")
    rows()
    assert got.count("robot_drv:dreame_map_other") == 1       # once a day; a start is not refused for it


# ── what it may never do ────────────────────────────────────────────────────

def test_it_reaches_no_robot_writes_no_calibration_and_every_command_is_the_robots():
    src = (CC / "robot_dreame.py").read_text(encoding="utf-8")
    for word in ("robot_call(", "aiohttp", "async_add_point", "async_delete_points", "async_set_weights",
                 "vacuum_use", "fetch_url_json"):
        assert word not in src, word
    assert src.count("services.async_call(") == 1                 # _press, its own button only
    assert 'if button not in self.prof["companions"]["entities"]:' in src
    assert src.count("self._service(") == 2                       # goto and _command: always the robot picked


def test_the_dreame_words_are_counts_only():
    for w in ("kind_dreame", "goto_refused", "goto_slow", "dreame_not_located", "dreame_map_other", "status_unknown",
              "map_rooms", "frame_ok", "frame_moved", "frame_baseline", "held_job_stopped", "clean_zone_sent",
              "clean_segment_sent", "mapping_started", "map_saved", "map_unsaved", "segment_renamed",
              "segment_split", "segment_merged", "map_edit_unseen", "names_map_data", "names_boxes"):
        assert w in T.ROBOT_DRIVER_WORDS and T.event_allowed(f"robot_drv:{w}"), w
    assert not T.event_allowed("robot_drv:zone_cleaning") and not T.event_allowed("robot_drv:Kitchen")


# ── one saved map per floor, kept (the owner, 2026-11-30: "Build it all, one beta") ──

# The owner's link on 2026-11-30, and its robot's dock before and after "Map this floor" made it save Map 1.
OWNER_TO_M = [-0.0009999816119076624, -6.064309239574092e-06, 7.083452851056956, -6.064309239574092e-06,
              0.0009999816119076624, -6.2855298446777805]


def test_a_new_maps_frame_is_lined_up_from_its_dock_on_the_owners_numbers():
    """Its dock went from (-139, -18) heading 0 to (-3, 473) heading 271: turn = 0 - 271 = 89 deg (checked against a
    careful fit: 8 room centres within 0.29 m median, 0.42 m at most; the other sign was 19.5 m off)."""
    lk = {"enabled": True, "map_id": "m_p10", "floor_id": "main", "to_m": list(OWNER_TO_M), "read": "camera_attrs",
          "ref": "camera.p10_pro_ultra_map", "format": "attrs", "vacuum_entity": "vacuum.p10_pro_ultra",
          "kept_rooms": True, "dock": {"x_m": 7.22, "y_m": -6.30}, "dock_pose": {"x": -139, "y": -18, "a": 0},
          "robot_map_id": "10", "footprint": {"cells": []}, "robot_rooms": {"1": [0, 0]}, "fit": {"score": 0.9},
          "room_match": [{"segment_id": "1", "room": "Kitchen"}], "backup": {"at": "2026-11-30 17:55"}}
    new = rd.anchor_link(lk, {"x": -3, "y": 473, "a": 271}, "11", "2026-11-30T18:00:00+00:00")
    assert new is not None
    old_dock = vi._apply(OWNER_TO_M, -139, -18)
    assert math.dist(vi._apply(new["to_m"], -3, 473), old_dock) < 0.001
    # A rotation of about 89 deg relative to the old to_m: L_old^-1 L_new.
    a, b, _c, d, e, _f = OWNER_TO_M
    det = a * e - b * d
    na, _nb, _, nd, _ne, _ = new["to_m"]
    r00, r10 = (e * na - b * nd) / det, (-d * na + a * nd) / det
    assert abs(math.degrees(math.atan2(r10, r00)) - 89.0) < 0.01 and abs(math.hypot(r00, r10) - 1.0) < 1e-9
    assert new["anchored"] == {"at": "2026-11-30T18:00:00+00:00", "turn_deg": 89.0, "from_robot_map_id": "10"}
    assert new["before_anchor"] == {k: lk[k] for k in rd.BEFORE_ANCHOR}
    assert (new["dock_pose"], new["footprint"], new["robot_rooms"], new["robot_map_id"]) == (
        {"x": -3.0, "y": 473.0, "a": 271.0}, None, None, "11")
    for k in ("enabled", "map_id", "floor_id", "read", "ref", "format", "vacuum_entity", "kept_rooms", "dock"):
        assert new[k] == lk[k], k
    assert not {"fit", "room_match", "backup"} & set(new)
    # The same dock (within 0.3 m and 5 deg), or a pose with no heading: nothing to line up.
    assert rd.anchor_link(lk, {"x": -139 + 200, "y": -18, "a": 4}, "11", "t") is None
    assert rd.anchor_link(lk, {"x": -3, "y": 473, "a": None}, "11", "t") is None
    assert rd.anchor_link({**lk, "dock_pose": None}, {"x": -3, "y": 473, "a": 271}, "11", "t") is None
    assert rd.anchor_link(lk, {"x": -139, "y": -18, "a": 20}, "11", "t")["anchored"]["turn_deg"] == -20.0


def test_its_dock_pose_is_kept_at_import_and_backfilled_on_a_link_without_one(monkeypatch):
    from tests.test_vacuum_import import _Fabric, _Maps, _Model
    h, vs, dre, rob = _p10(monkeypatch, link=False, dock_a=271)
    h.data[DOMAIN].update({DATA_MAPS: _Maps(), DATA_MODEL: _Model(), DATA_FABRIC: _Fabric()})
    assert "dock_pose" not in asyncio.run(_ws(wsv.ws_vacuum_import_preview, h, entity_id=dre.cam)).result
    assert vs.preview["dock_pose"] == {"x": -137.0, "y": 4.0, "a": 271.0}            # it stays on the server
    asyncio.run(_ws(wsv.ws_vacuum_import_commit, h, floor_id="main"))
    assert vs.data["link"]["dock_pose"] == {"x": -137.0, "y": 4.0, "a": 271.0}
    # A link kept on a floor's rooms (RL) takes it with the rest of the robot's fingerprint.
    kept = wsv._kept_link({"read": {"read": "camera_attrs", "ref": dre.cam, "format": "attrs"}, "to_m": [1, 0, 0, 0, 1, 0],
                           "dock_pose": {"x": 1.0, "y": 2.0, "a": 90.0}},
                          {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0}, "m2", "main", None, dre.eid)
    assert kept["dock_pose"] == {"x": 1.0, "y": 2.0, "a": 90.0}
    # A link made before PadSpan kept its dock's pose takes it at the next check that finds the same frame.
    h, vs, dre, rob = _p10(monkeypatch, dock_a=12)
    got = _bumps(monkeypatch)
    lk = vs.data["link"]
    assert "dock_pose" not in lk and asyncio.run(_drv(h, vs).frame_check(lk)) is None
    assert lk["dock_pose"] == {"x": -137.0, "y": 4.0, "a": 12.0} and got.count("robot_drv:dock_pose_kept") == 1
    asyncio.run(_drv(h, vs).frame_check(lk))
    assert got.count("robot_drv:dock_pose_kept") == 1                  # kept once
    # Kept, its heading is checked before anything lands on its map: turned past 5 deg about the same dock, another frame.
    dre.set(dock_a=40.0)
    assert asyncio.run(_drv(h, vs).frame_check(lk)) == "map_changed" and "robot_drv:map_changed" in got
    dre.set(dock_a=15.0)
    assert asyncio.run(_drv(h, vs).frame_check(lk)) is None
    # A frame that moved keeps nothing.
    h, vs, dre, rob = _p10(monkeypatch, turn_deg=90.0)
    assert asyncio.run(_drv(h, vs).frame_check(vs.data["link"])) == "map_changed" and "dock_pose" not in vs.data["link"]


def _ticking(monkeypatch, h, vs):
    """The vacuum store's tick over the fake robot, its walker, Wi-Fi and Beacon program parts quiet."""
    import custom_components.padspan_ha.robot_beacon as rb
    import custom_components.padspan_ha.vacuum_moving as vm

    async def nothing(*a, **kw):
        return None
    monkeypatch.setattr(vi.VacuumStore, "async_walk", nothing)
    monkeypatch.setattr(vm, "moving_for", lambda v: SimpleNamespace(after_tick=lambda *a: None))
    monkeypatch.setattr(rb, "beacon_for", lambda v: SimpleNamespace(async_after_tick=nothing, start=lambda: None))
    h.data[DOMAIN][vi.DATA_VACUUM] = vs
    return lambda: asyncio.run(vs.async_tick())


def _turned(deg: float = 90.0) -> dict:
    """Its map made again in a frame turned deg about (0, 0), as the fake draws it, its dock and heading with it."""
    t = math.radians(deg)
    return {"turn_deg": deg, "dock": (math.cos(t) * -137 - math.sin(t) * 4, math.sin(t) * -137 + math.cos(t) * 4),
            "dock_a": deg}


def test_padspans_own_mapping_run_is_lined_up_from_its_dock_once_and_takes_the_map_it_saved(monkeypatch):
    """Map this floor marks its run; while it maps in a new frame, the tick lines the link up from the dock, once, so
    its place stays in the house's frame. Back on its dock, the link takes the map it saved."""
    h, vs, dre, rob = _p10(monkeypatch, battery=80)
    got = _bumps(monkeypatch)
    tick = _ticking(monkeypatch, h, vs)
    lk0 = vs.data["link"]
    lk0["dock_pose"] = {"x": -137.0, "y": 4.0, "a": 0.0}
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error is None
    assert isinstance(vs._mapping_run, dict)
    dre.tick(2)
    tick()
    tick()
    assert vs.data["link"] is lk0                                     # its dock as before: nothing to line up
    # A dock read once (the first seconds of a fast mapping run can show a passing one): not lined up on it.
    dre.set(dock=(4000.0, 4000.0), dock_a=45.0)
    tick()
    assert vs.data["link"] is lk0
    dre.set(**_turned())
    tick()
    assert vs.data["link"] is lk0
    tick()                                                            # the same dock on two ticks running
    lk = vs.data["link"]
    assert lk is not lk0 and lk["anchored"]["turn_deg"] == -90.0 and lk["before_anchor"]["to_m"] == list(P10_TO_M)
    assert got.count("robot_drv:map_anchored") == 1 and vs.store.async_save.await_count >= 1
    # Every point of its new frame lands where the old frame had it.
    t = math.radians(90)
    for x, y in ((-137, 4), (2500, -3000), (6000, 1000)):
        nx, ny = math.cos(t) * x - math.sin(t) * y, math.sin(t) * x + math.cos(t) * y
        assert math.dist(vi._apply(lk["to_m"], nx, ny), vi._apply(P10_TO_M, x, y)) < 0.01
    px, py = dre.frame_pos[:2]
    assert math.dist((vs.live["x_m"], vs.live["y_m"]), vi._apply(lk["to_m"], px, py)) < 0.01
    # Its map still growing: the floor's rooms say the same frame, and no footprint is kept yet.
    assert asyncio.run(_drv(h, vs).frame_check(lk)) is None and lk["footprint"] is None
    # Once a run: another move of its dock while it maps lines nothing up again.
    dre.set(dock=(0.0, 0.0), dock_a=200.0)
    tick()
    tick()
    assert vs.data["link"] is lk and got.count("robot_drv:map_anchored") == 1
    dre.set(**_turned())
    dre.tick(60)                                                       # round the floor and home: its map saved
    assert dre.saved and dre.status == "charging"
    monkeypatch.setattr(vi, "MAPPING_DOCKED_S", 0.0)
    tick()
    assert vs.data["link"]["robot_map_id"] == "1" and vs._mapping_run is None
    assert asyncio.run(_drv(h, vs).frame_check(lk)) is None and isinstance(lk["footprint"], dict)


def test_no_line_up_for_someone_elses_mapping_run_a_clean_or_a_refused_press(monkeypatch):
    # Someone else's mapping run (its app, or the button in Home Assistant): no mark, never lined up.
    h, vs, dre, rob = _p10(monkeypatch, battery=80)
    got = _bumps(monkeypatch)
    tick = _ticking(monkeypatch, h, vs)
    vs.data["link"]["dock_pose"] = {"x": -137.0, "y": 4.0, "a": 0.0}
    asyncio.run(h.services.async_call("button", "press", {"entity_id": dre.button}, blocking=True))
    dre.tick(2)
    dre.set(**_turned())
    tick()
    tick()
    assert "anchored" not in vs.data["link"] and "robot_drv:map_anchored" not in got
    # A clean with a mark left (Map this floor pressed, then a clean started in its app): not a mapping run.
    h, vs, dre, rob = _p10(monkeypatch, battery=80)
    got = _bumps(monkeypatch)
    tick = _ticking(monkeypatch, h, vs)
    vs.data["link"]["dock_pose"] = {"x": -137.0, "y": 4.0, "a": 0.0}
    vs._mapping_run = {"at": time.time()}
    asyncio.run(h.services.async_call("vacuum", "start", {"entity_id": dre.eid}, blocking=True))
    dre.tick(2)
    dre.set(**_turned())
    tick()
    tick()
    assert "anchored" not in vs.data["link"] and "robot_drv:map_anchored" not in got
    # Refused: no mark at all; and a stale mark (over three hours) goes.
    h, vs, dre, rob = _p10(monkeypatch, on_power=False)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="map")).error[0] == "not_charging"
    assert getattr(vs, "_mapping_run", None) is None
    tick = _ticking(monkeypatch, h, vs)
    vs._mapping_run = {"at": time.time() - vi.MAPPING_MARK_S - 1}
    tick()
    assert vs._mapping_run is None


def _saved_p10(monkeypatch, **kw):
    """The owner's P10 with its saved map (id 1, "Map 1") lined up and its own camera showing two copies of it."""
    h, vs, dre, rob = _p10(monkeypatch, saved=True, saved_camera=True, **kw)
    vs.data["link"]["robot_map_id"] = "1"
    return h, vs, dre, rob


def test_the_copies_it_holds_go_by_their_restore_index_never_their_place_in_its_list():
    attrs = {"recovery_map_list": [{"date": "2026-11-30 17:55", "map_type": "Edited Map", "object_name": "x/101"},
                                   {"date": "2026-11-30 17:44", "map_type": "Original Map", "object_name": "x/100"}],
             "recovery_map_picture": {
                 "11/30/26 17:55:34: Map2 (Edited Map)": "/api/camera_recovery_map_proxy/camera.p10_map_1?t=a&index=2&v=9",
                 "11/30/26 17:44:32: Map1 (Original Map)": "/api/camera_recovery_map_proxy/camera.p10_map_1?t=a&index=1&v=9"}}
    assert rd.recovery_copies(attrs) == [{"index": 2, "date": "2026-11-30 17:55", "type": "Edited Map"},
                                         {"index": 1, "date": "2026-11-30 17:44", "type": "Original Map"}]
    # The address's index wins over the key's number; nothing without a picture list.
    attrs["recovery_map_picture"] = {"11/30/26 17:55:34: Map2 (Edited Map)": "/x?index=4"}
    assert rd.recovery_copies(attrs)[0]["index"] == 4
    assert rd.recovery_copies({"recovery_map_list": attrs["recovery_map_list"]}) == [] == rd.recovery_copies(None)


def test_its_saved_map_lined_up_backed_up_and_its_copies_in_the_cards_setup(monkeypatch):
    h, vs, dre, rob = _saved_p10(monkeypatch)
    got = _bumps(monkeypatch)
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert (s["linked_map"], s["backup"], s["anchored"], s["map_differs"]) == ({"id": "1", "name": "Map 1"}, None, None,
                                                                                False)
    assert s["recovery"] == [{"index": 2, "date": "2026-11-30 17:55", "type": "Edited Map"},
                             {"index": 1, "date": "2026-11-30 17:44", "type": "Original Map"}]
    # Backed up now, as an administrator pressed it: the saved map's id, then the newest copy kept in the link.
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="backup"))
    assert conn.error is None, conn.error
    (c,) = [c for c in h.services.calls if c["service"] == "vacuum_backup_map"]
    assert (c["domain"], c["data"], c["context"]) == ("dreame_vacuum", {"map_id": 1, "entity_id": dre.eid}, CTX)
    assert vs.data["link"]["backup"] == {"at": "2026-12-01 09:00", "map_id": "1", "index": 3, "type": "Edited Map"}
    assert conn.result["driver"]["setup"]["backup"]["index"] == 3 and "robot_drv:map_backed_up" in got
    # Another saved map shown now: said, its copies not offered as the linked map's, and no backup of it.
    vs.data["link"]["robot_map_id"] = "7"
    s = _drv(h, vs).describe(vs.data["link"])["setup"]
    assert s["map_differs"] is True and s["linked_map"] == {"id": "7", "name": None} and s["recovery"] == []
    n = len(h.services.calls)
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="backup")).error[0] == "invalid"
    assert len(h.services.calls) == n
    # The same id, its map check saying its map moved: map_differs too (ws_vacuum adds it on a read with the rooms).
    vs.data["link"]["robot_map_id"] = "1"
    vs.data["link"]["robot_rooms"] = {k: [x + 2000, y] for k, (x, y) in
                                      vi.room_centres(vi.plain_attrs(h.states.get(dre.cam).attributes)[0]).items()}
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert r["map_check"] == "map_changed" and r["driver"]["setup"]["map_differs"] is True
    assert asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result["driver"]["setup"]["map_differs"] is False


def test_named_rooms_are_backed_up_and_a_backup_that_fails_leaves_the_names(monkeypatch):
    h, vs, dre, rob = _saved_p10(monkeypatch)
    got = _bumps(monkeypatch)
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=[{"segment_id": "1", "name": "Kitchen"}]))
    assert conn.error is None and [c["service"] for c in h.services.calls] == ["vacuum_rename_segment", "vacuum_backup_map"]
    assert vs.data["link"]["backup"]["index"] == 3

    def refuse(data):
        raise h.services.error("the cloud did not answer")
    h.services.handlers[("dreame_vacuum", "vacuum_backup_map")] = refuse
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", names=[{"segment_id": "1", "name": "Pantry"}]))
    assert conn.error is None and _robot_names(h, dre)[1] == "Pantry" and "robot_drv:backup_failed" in got
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="backup")).error[0] == "ha_refused"


def test_a_backups_new_copy_is_waited_for_and_never_an_older_one_recorded(monkeypatch):
    """The owner's P10, 2026-11-30: its backup at 21:32 showed in its camera about 20 s after the call, and the copy
    listed first then (his 18:07 edit) was recorded as the backup. The new copy is waited for; not shown in time, the
    record waits, and the status reports the copy once it shows."""
    h, vs, dre, rob = _saved_p10(monkeypatch)
    monkeypatch.setattr(rd, "BACKUP_POLL_S", 0.0)
    shown = {"n": 0}
    real = rd.recovery_copies
    old = [{"index": 2, "date": "2026-11-30 18:07", "type": "Edited Map"}, {"index": 1, "date": "2026-11-30 17:44", "type": "Original Map"}]
    new = [{"index": 3, "date": "2026-11-30 21:32", "type": "Backup Map"}] + old

    def copies(attrs):                       # the camera shows the new copy only on its third read after the call
        shown["n"] += 1
        return old if shown["n"] <= 3 else new
    monkeypatch.setattr(rd, "recovery_copies", copies)
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="backup"))
    assert conn.error is None, conn.error
    assert vs.data["link"]["backup"] == {"at": "2026-11-30 21:32", "map_id": vs.data["link"]["backup"]["map_id"], "index": 3,
                                         "type": "Backup Map"}
    # Never shown in time: kept as pending, and the status reports the copy once it shows.
    monkeypatch.setattr(rd, "BACKUP_WAIT_S", 0.0)
    monkeypatch.setattr(rd, "recovery_copies", lambda attrs: old)
    asyncio.run(_wsc(wrs.ws_robot_setup, h, action="backup"))
    rec = vs.data["link"]["backup"]
    assert rec["pending"] is True and rec["index"] is None
    assert rd.backup_now(rec, new)["index"] == 3 and rd.backup_now(rec, old) == rec
    # An older record (the owner's house tonight: the 18:07 edit) is reported as the newer backup copy.
    assert rd.backup_now({"at": "2026-11-30 18:07", "map_id": "10", "index": 2, "type": "Edited Map"}, new)["at"] == "2026-11-30 21:32"
    monkeypatch.setattr(rd, "recovery_copies", real)


def test_its_map_is_restored_from_a_copy_on_an_administrators_press_only_docked(monkeypatch):
    h, vs, dre, rob = _saved_p10(monkeypatch)
    got = _bumps(monkeypatch)
    for msg in ({}, {"index": 9}):                                     # no copy picked, a copy it no longer has
        assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="restore", **msg)).error[0] == "invalid"
    dre.set(status="sweeping", ha="cleaning", charging_status="not_charging", job="clean")
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="restore", index=2)).error[0] == "robot_busy"
    assert h.services.calls == []
    dre.set(status="charging", ha="docked", charging_status="charging", job=None)
    conn = asyncio.run(_wsc(wrs.ws_robot_setup, h, action="restore", index=2))
    assert conn.error is None, conn.error
    (c,) = h.services.calls
    assert (c["service"], c["data"], c["context"]) == ("vacuum_restore_map",
                                                       {"map_id": 1, "recovery_map_index": 2, "entity_id": dre.eid}, CTX)
    assert dre.restored == [2] and "robot_drv:map_restored" in got
    # No saved map lined up: nothing to restore.
    vs.data["link"].pop("robot_map_id")
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="restore", index=2)).error[0] == "invalid"

    def refuse(data):
        raise h.services.error("no")
    h.services.handlers[("dreame_vacuum", "vacuum_restore_map")] = refuse
    vs.data["link"]["robot_map_id"] = "1"
    assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action="restore", index=1)).error[0] == "ha_refused"
    assert "robot_drv:restore_failed" in got


def test_the_map_system_words_are_counts_only():
    for w in ("dock_pose_kept", "map_anchored", "map_backed_up", "backup_failed", "map_restored", "restore_failed"):
        assert w in T.ROBOT_DRIVER_WORDS and T.event_allowed(f"robot_drv:{w}"), w
