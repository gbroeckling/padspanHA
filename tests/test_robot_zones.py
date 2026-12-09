# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""robot_zones.py (brief 2026-12-05 item 10): what xiaomi_miio, Roborock (V1) and Shark robots already clean through
their integrations, from PadSpan's card. Service names and fields as core Home Assistant has them (xiaomi_miio and
roborock services.yaml, sharkiq/vacuum.py async_clean_room); Home Assistant's states, services and registries are
fakes, and the Valetudo fake's log stays empty."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_zones as rz
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.robot_fakes import CARD_BUTTONS, FakeHaVacuum, VacuumEntityFeature as VF
from tests.test_robot_atlas import KH, REST_ROOMS, _counted
from tests.test_robot_ha import _ha
from tests.test_robot_parity import _clean, _read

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
