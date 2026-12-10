# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""robot_zones.py (brief 2026-12-05 item 10): what xiaomi_miio, Roborock (V1) and Shark robots already clean through
their integrations, from PadSpan's card. Service names and fields as core Home Assistant has them (xiaomi_miio and
roborock services.yaml, sharkiq/vacuum.py async_clean_room); Home Assistant's states, services and registries are
fakes, and the Valetudo fake's log stays empty."""
from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_zones as rz
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.robot_fakes import CARD_BUTTONS, FakeHaVacuum, VacuumEntityFeature as VF
from tests.test_robot_atlas import KH, REST_ROOMS, _counted
from tests.test_robot_ha import _ha
from tests.test_robot_parity import _clean, _read
from tests.test_vacuum_run import _ws

XIAOMI, CAM = "vacuum.roborock_s5", "camera.xiaomi_cloud_map_extractor"
# The robot's millimetres onto "main" (metres): its (25000, 25000) the Kitchen's corner, y down the plan as its map's.
TO_M = [0.001, 0.0, -25.0, 0.0, 0.001, -25.0]
DOCK = {"x": 25500, "y": 30500}                      # (0.5, 5.5) on "main"
CTX = SimpleNamespace(user_id="u1")


def _camera(h, *, dock=DOCK, empty=False):
    """Xiaomi Cloud Map Extractor's camera (no device, no unique id): calibration_points and the charger, its units mm."""
    cal = [{"vacuum": {"x": 25000, "y": 25000}, "map": {"x": 0, "y": 0}},
           {"vacuum": {"x": 30000, "y": 25000}, "map": {"x": 0 if empty else 100, "y": 0}},
           {"vacuum": {"x": 25000, "y": 30000}, "map": {"x": 0, "y": 0 if empty else 100}}]
    h.states.set(CAM, "idle", {"calibration_points": cal, **({"charger": dock} if dock else {})})


def _robot(monkeypatch, *, platform="xiaomi_miio", features=CARD_BUTTONS | VF.STATE | VF.STOP, link=True, **kw):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeHaVacuum(h, reg, XIAOMI, name="Roborock S5", platform=platform, device_id="x1", manufacturer="Xiaomi",
                       features=features, **kw)
    _camera(h)
    calls: list = []
    for svc in (("xiaomi_miio", "vacuum_clean_zone"), ("vacuum", "send_command"), ("vacuum", "stop"),
                ("sharkiq", "clean_room")):
        h.services.handlers[svc] = (lambda s: lambda data: calls.append((*s, data)))(svc)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: REST_ROOMS)
    vs.data["robot"]["entity"] = XIAOMI
    vs.data["robot"]["presets"] = [dict(KH)]
    if link:
        dx, dy = DOCK["x"] / 1000 - 25.0, DOCK["y"] / 1000 - 25.0
        vs.data["link"] = {"enabled": True, "map_id": "m_x", "floor_id": "main", "to_m": list(TO_M),
                           "read": "camera_attrs", "ref": CAM, "format": "attrs", "vacuum_entity": XIAOMI,
                           "dock": {"x_m": round(dx, 3), "y_m": round(dy, 3)}}
    return h, vs, reg, rob, vac, calls


def _drv(h, vs):
    return vr.driver_for(h, vs)


# ── which driver ────────────────────────────────────────────────────────────

def test_each_integration_gets_its_driver_and_every_other_the_universal_tier():
    assert rh.driver_class("xiaomi_miio") is rz.ZoneVacuumDriver and rh.driver_class("roborock") is rz.ZoneVacuumDriver
    assert rh.driver_class("sharkiq") is rz.SharkDriver and rh.driver_class("roomba") is rh.HaVacuumDriver
    assert issubclass(rz.ZoneVacuumDriver, rh.HaVacuumDriver) and issubclass(rz.SharkDriver, rh.HaVacuumDriver)


# ── xiaomi_miio and Roborock: zones ─────────────────────────────────────────

def test_xiaomi_cleans_zones_in_its_millimetres_once_its_dock_is_where_it_was(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)
    got = _counted(monkeypatch)
    drv = _drv(h, vs)
    assert drv.can_zones() and not drv.can_rooms() and not drv.can_areas() and drv.kind == "ha_vacuum"
    asyncio.run(drv.clean_zones([[25000.4, 29050, 29000, 25000], [29000, 25000, 33000, 29050]], context=CTX))
    assert calls == [("xiaomi_miio", "vacuum_clean_zone", {"zone": [[25000, 25000, 29000, 29050],
                                                                     [29000, 25000, 33000, 29050]],
                                                            "repeats": 1, "entity_id": XIAOMI})]
    assert h.services.calls[-1]["context"] is CTX and "robot_drv:clean_zone_sent" in got and rob.log == []


@pytest.mark.parametrize("dock, code", [({"x": 27000, "y": 30500}, "map_changed"), (None, "no_dock")])
def test_a_map_made_again_or_no_dock_shown_refuses_with_nothing_sent(monkeypatch, dock, code):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)
    _camera(h, dock=dock)
    with pytest.raises(vr.RunRefused) as got:
        asyncio.run(_drv(h, vs).clean_zones([[25000, 25000, 29000, 29050]]))
    assert got.value.code == code and calls == []
    _camera(h, empty=True)                            # a camera with no map drawn yet
    with pytest.raises(vr.RunRefused) as got:
        asyncio.run(_drv(h, vs).clean_zones([[25000, 25000, 29000, 29050]]))
    assert got.value.code == "map_not_ready" and calls == []


def test_zones_need_a_link_from_its_cameras_attributes_that_is_its_own(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, link=False)
    assert not _drv(h, vs).can_zones()
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)
    for change in ({"vacuum_entity": "vacuum.other", "ref": "camera.other"}, {"read": "camera_png"},
                   {"format": "valetudo"}, {"to_m": [0, 0, 0, 0, 0, 0]}):
        vs.data["link"] = {**vs.data["link"], **change}
        assert not _drv(h, vs).can_zones(), change
        _robot(monkeypatch)
    with pytest.raises(vr.RunRefused):
        asyncio.run(_drv(h, vs).clean_zones([[25000, 25000, 29000, 29050]]))
    assert calls == []


def test_a_bad_zone_sends_nothing(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)
    for rects in ([], [[1, 2, 3]], [[25000, 25000, 25000, 29000]], [[25000, 25000, 2_000_000, 29000]]):
        with pytest.raises(vr.RobotError):
            asyncio.run(_drv(h, vs).clean_zones(rects))
    assert calls == []


def test_a_held_job_is_stopped_first(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)
    vac.set("paused")
    asyncio.run(_drv(h, vs).clean_zones([[25000, 25000, 29000, 29050]]))
    assert [c[:2] for c in calls] == [("vacuum", "stop"), ("xiaomi_miio", "vacuum_clean_zone")]


def test_home_assistant_refusing_is_ha_refused(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)

    def broken(data):
        raise rh.HomeAssistantError("offline")
    h.services.handlers[("xiaomi_miio", "vacuum_clean_zone")] = broken
    with pytest.raises(vr.RobotError) as got:
        asyncio.run(_drv(h, vs).clean_zones([[25000, 25000, 29000, 29050]]))
    assert got.value.code == "ha_refused"


def test_a_roborock_sends_its_zones_through_send_command_only_where_it_cleans_no_areas(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, platform="roborock")
    drv = _drv(h, vs)
    asyncio.run(drv.clean_zones([[25000, 25000, 29000, 29050], [29000, 25000, 33000, 29050]]))
    assert calls == [("vacuum", "send_command", {"command": "app_zoned_clean",
                                                 "params": [[25000, 25000, 29000, 29050, 1],
                                                            [29000, 25000, 33000, 29050, 1]],
                                                 "entity_id": XIAOMI})]
    assert drv.max_zones == rz.ROBOROCK_ZONES
    # A Q7 or Q10: its send_command is another protocol's. One with CLEAN_AREA: Home Assistant's areas, as before.
    drv.prof["companions"]["roborock_b01"] = True
    assert not drv.can_zones()
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, platform="roborock",
                                         features=CARD_BUTTONS | VF.STATE | VF.STOP | VF.CLEAN_AREA)
    drv = _drv(h, vs)
    assert not drv.can_zones() and drv.can_areas()


def test_a_preset_of_padspans_rooms_cleans_as_zones_from_the_atlas(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch)
    a = _read(h)
    assert any(p.get("id") == KH["id"] for p in a["presets"]) and a["can"]["rooms"] is True
    assert _clean(h, preset_id=KH["id"]).error is None
    ((dom, svc, data),) = calls
    assert (dom, svc, data["repeats"]) == ("xiaomi_miio", "vacuum_clean_zone", 1) and len(data["zone"]) == 2
    kitchen = data["zone"][0]
    assert 25000 <= kitchen[0] < kitchen[2] <= 29000 and 25000 <= kitchen[1] < kitchen[3] <= 29050


# ── Shark: its own rooms by name ────────────────────────────────────────────

def test_a_shark_cleans_its_own_rooms_by_their_names(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, platform="sharkiq", link=False,
                                         attributes={"rooms": ["Kitchen", "Living Room", "TV room", "Kitchen", 7]})
    got = _counted(monkeypatch)
    drv = _drv(h, vs)
    # "TV room" is never offered: Home Assistant title-cases it to "Tv Room", which is none of its rooms, and drops it.
    assert drv.can_rooms() and asyncio.run(drv.segments()) == [{"id": "Kitchen", "name": "Kitchen"},
                                                               {"id": "Living Room", "name": "Living Room"}]
    asyncio.run(drv.clean_rooms(["Living Room", "Kitchen"], context=CTX))
    assert calls == [("sharkiq", "clean_room", {"rooms": ["Living Room", "Kitchen"], "entity_id": XIAOMI})]
    assert "robot_drv:clean_segment_sent" in got
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.clean_rooms(["Garage"]))
    assert e.value.code == "preset_stale" and len(calls) == 1
    vac.set("docked", rooms=None)
    assert not _drv(h, vs).can_rooms() and asyncio.run(_drv(h, vs).segments()) is None


def test_a_sharks_rooms_are_the_atlas_cards_room_buttons(monkeypatch):
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, platform="sharkiq", link=False,
                                         attributes={"rooms": ["Kitchen", "Hall"]})
    vs.data["robot"]["presets"] = []
    a = _read(h)
    rooms = [p for p in a["presets"] if p.get("room")]
    assert sorted(p["name"] for p in rooms) == ["Hall", "Kitchen"]
    kitchen = next(p for p in rooms if p["name"] == "Kitchen")
    assert _clean(h, preset_id=kitchen["id"]).error is None
    assert calls == [("sharkiq", "clean_room", {"rooms": ["Kitchen"], "entity_id": XIAOMI})]


# ── xiaomi_miio and Roborock: room location runs ────────────────────────────

class _Driven:
    """The robot on a run, as Home Assistant and the map extractor show it: a go-to (xiaomi_miio.vacuum_goto, or
    send_command app_goto_target) sets its target; each tick of the engine moves it up to STEP_MM there, its camera
    then showing where it is. On its way Home Assistant says cleaning (STATE_CODE_TO_STATE: "Going to target") and its
    own word going to target (the vacuum's status attribute, or a Roborock's status sensor); there, idle."""

    STEP_MM = 1500

    def __init__(self, h, reg, vac, platform, *, sensor=False, refuse=False):
        self.h, self.vac, self.platform, self.t = h, vac, platform, 0.0
        self.x, self.y, self.target, self.sent = DOCK["x"], DOCK["y"], None, []
        self.sensor = "sensor.roborock_s5_status" if sensor else None
        if self.sensor:
            reg.add(self.sensor, "roborock", "status_x1", "x1", translation_key="status")
            h.states.set(self.sensor, "charging")
        h.services.handlers[("xiaomi_miio", "vacuum_goto")] = lambda d: self.go(d["x_coord"], d["y_coord"], refuse)
        h.services.handlers[("vacuum", "send_command")] = lambda d: self.go(*d["params"], refuse)
        self.show()

    def go(self, x, y, refuse):
        self.sent.append((x, y))
        if refuse:
            raise rh.HomeAssistantError("unreachable")
        self.target = (x, y)
        self.word("Going to target", "going_to_target")
        self.vac.set("cleaning")

    def word(self, miio, roborock):
        if self.sensor:
            self.h.states.set(self.sensor, roborock)
        else:
            self.vac.attributes["status"] = miio

    def show(self):
        h = self.h
        st = h.states.get(CAM)
        h.states.set(CAM, "idle", {**st.attributes, "vacuum_position": {"x": self.x, "y": self.y, "a": 90}})

    def tick(self):
        self.t += 5.0
        if self.target:
            dx, dy = self.target[0] - self.x, self.target[1] - self.y
            d = (dx * dx + dy * dy) ** 0.5
            if d <= self.STEP_MM:
                self.x, self.y, self.target = self.target[0], self.target[1], None
                self.word("Idle", "idle")
                self.vac.set("idle")
            else:
                self.x, self.y = round(self.x + dx / d * self.STEP_MM), round(self.y + dy / d * self.STEP_MM)
        self.show()


def _run_house(monkeypatch, **kw):
    """The Xiaomi house for a run: its tag named, its camera showing where it is, engine time the robot's."""
    sensor, refuse = kw.pop("sensor", False), kw.pop("refuse", False)
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, **kw)
    car = _Driven(h, reg, vac, kw.get("platform", "xiaomi_miio"), sensor=sensor, refuse=refuse)
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: car.t))
    for k in ("DWELL_S", "DWELL_MORE_S"):
        monkeypatch.setattr(vr, k, 0.0)

    async def _wait(self, s):
        if self._stop.is_set():
            return True
        car.tick()
        await asyncio.sleep(0)
        return self._stop.is_set()
    monkeypatch.setattr(vr.RunEngine, "_wait", _wait)
    rx = {"rx_a": (0.0, -3.0), "rx_b": (8.0, -3.0), "rx_c": (0.0, 8.0), "rx_d": (8.0, 8.0)}

    def _riding(hass, tag, window):                          # the tag riding the robot, heard by each receiver
        x, y = vi._apply(TO_M, car.x, car.y)
        return [{"source": s, "rssi_samples": [round(-45 - 25 * math.log10(max(0.3, math.hypot(x - a, y - b))), 1)] * 12}
                for s, (a, b) in rx.items()]
    monkeypatch.setattr(vi, "tag_samples", _riding)

    async def _backup(hass, note, keys, **kw):
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    return h, vs, reg, rob, vac, car


async def _start(h, **msg):
    conn = await _ws(wsv.ws_vacuum_run_start, h, **msg)
    if conn.error is None:
        await h.data[DOMAIN][vr.DATA_RUN]._task
    return conn


@pytest.mark.parametrize("platform, sensor", [("xiaomi_miio", False), ("roborock", True)])
def test_a_run_sends_it_to_each_spot_in_its_millimetres_and_reads_it_there_from_its_camera(monkeypatch, platform,
                                                                                           sensor):
    h, vs, reg, rob, vac, car = _run_house(monkeypatch, platform=platform, sensor=sensor)
    got = _counted(monkeypatch)
    drv = _drv(h, vs)
    assert drv.can_run and not drv.tested and drv.units_per_m(vs.data["link"]) == 1000.0
    first = asyncio.run(_start(h, room="Kitchen"))
    assert first.error[0] == "untested" and car.sent == []                       # the owner's one OK first
    conn = asyncio.run(_start(h, room="Kitchen", ok_untested=True))
    assert conn.error is None, conn.error
    run = vs.data["runs"][-1]
    assert run["state"] == "finished" and run["skipped"] == 0 and run["via"] == "ha_vacuum"
    assert car.sent and all(isinstance(v, int) for xy in car.sent for v in xy)
    for x, y in car.sent:                                   # every spot in the Kitchen, sent in its millimetres
        assert vi.room_of(h, "main", *vi._apply(TO_M, x, y)) == "Kitchen", (x, y)
    stops = run["stops"]
    assert stops and all(s["heading"] is None for s in stops)
    for s in stops:                                         # where it stood, by its camera: a spot it was sent to
        assert min(math.dist(vi._apply(TO_M, x, y), (s["x_m"], s["y_m"])) for x, y in car.sent) < 0.01, s
    sent = [c["service"] for c in h.services.calls]
    want = "vacuum_goto" if platform == "xiaomi_miio" else "send_command"
    assert set(sent) == {want, "return_to_base"} and sent[-1] == "return_to_base"
    if platform == "roborock":
        assert all(c["data"]["command"] == "app_goto_target" for c in h.services.calls if c["service"] == want)
    assert got.count("robot_drv:goto_sent") == len(car.sent) and "robot_drv:untested_ok" in got and rob.log == []


def test_on_its_way_it_is_moving_not_someones_clean(monkeypatch):
    h, vs, reg, rob, vac, car = _run_house(monkeypatch)
    vac.set("cleaning", status="Going to target")
    assert asyncio.run(_drv(h, vs).state())["status"] == "moving"
    vac.set("cleaning", status="Cleaning")                  # the owner's own clean: a run ends taken over
    assert asyncio.run(_drv(h, vs).state())["status"] == "cleaning"
    h, vs, reg, rob, vac, car = _run_house(monkeypatch, platform="roborock", sensor=True)
    vac.set("cleaning")
    h.states.set(car.sensor, "going_to_target")
    st = asyncio.run(_drv(h, vs).state())
    assert st["status"] == "moving" and st["raw"] == "going_to_target"
    h.states.set(car.sensor, "segment_cleaning")
    assert asyncio.run(_drv(h, vs).state())["status"] == "cleaning"


def test_it_starts_only_charging_on_its_dock_and_never_without_its_place(monkeypatch):
    h, vs, reg, rob, vac, car = _run_house(monkeypatch)
    vs.data["robot"]["ok_kinds"] = ["ha_vacuum"]
    vac.set("idle")                                          # off its dock: not charging, nothing sent
    assert asyncio.run(_start(h, room="Kitchen")).error[0] == "not_charging" and car.sent == []
    vac.set("docked")
    assert asyncio.run(_drv(h, vs).pose()) == {"x": DOCK["x"], "y": DOCK["y"], "a": None, "seq": None}
    h.states.set(CAM, "idle", {k: v for k, v in h.states.get(CAM).attributes.items() if k != "vacuum_position"})
    assert asyncio.run(_drv(h, vs).pose()) is None


def test_a_refused_goto_is_refused_and_a_shark_or_a_q7_is_never_sent_to_a_spot(monkeypatch):
    h, vs, reg, rob, vac, car = _run_house(monkeypatch, refuse=True)
    got = _counted(monkeypatch)
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(_drv(h, vs).goto(25500.4, 26000))
    assert e.value.code == "refused" and car.sent == [(25500, 26000)] and "robot_drv:goto_refused" in got
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, platform="roborock")
    drv = _drv(h, vs)
    drv.prof["companions"]["roborock_b01"] = True
    assert not drv.can_run and drv.notes() == []
    with pytest.raises(vr.RobotError):
        asyncio.run(drv.goto(1, 2))
    h, vs, reg, rob, vac, calls = _robot(monkeypatch, platform="sharkiq", link=False)
    assert not _drv(h, vs).can_run and calls == []


def test_what_works_says_runs_on_its_map_cameras_link_and_the_extractor_without_one(monkeypatch):
    h, vs, reg, rob, vac, car = _run_house(monkeypatch)
    rows = {r["feature"]: r for r in _drv(h, vs).rows(vs.data["link"])}
    assert rows["runs"]["state"] == "yes" and (rows["find"]["state"], rows["find"]["why"]) == ("step", "first_run")
    assert [n["code"] for n in _drv(h, vs).notes()] == ["cloud", "schedules"]
    vs.data["link"] = {**vs.data["link"], "ref": "image.s5_custom"}         # a picture only: no place, no runs
    drv = _drv(h, vs)
    rows = {r["feature"]: r for r in drv.rows(vs.data["link"])}
    assert all((rows[f]["why"], rows[f]["link"]) == ("needs_extractor", rh.EXTRACTOR_LINK) for f in ("runs", "find"))
    assert not drv.can_run and drv.notes() == []
    vs.data["link"] = None
    drv = _drv(h, vs)
    rows = {r["feature"]: r for r in drv.rows(None)}
    assert rows["runs"]["why"] == "needs_extractor" and not drv.can_run
    assert asyncio.run(_start(h, room="Kitchen")).error[0] == "no_runs" and car.sent == []
