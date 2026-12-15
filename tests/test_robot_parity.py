"""Every supported robot gets the same logic and features (the owner, 2026-12-01: "make sure my logic and feature set
transfers to all supported robovacs").

  1. Groups of rooms on a robot through Home Assistant that has Home Assistant's own room cleaning (CLEAN_AREA):
     cleaned as vacuum.clean_area with the rooms' area ids, asked once per kind, refused in plain words where Home
     Assistant is not set up for it (ws_robot_atlas._clean_areas, robot_presets.plan_areas).
  2. A robot running Valetudo at its address keeps the field rule for its room location runs.
  3. Its card gets the Home Assistant vacuum for its own settings and its map as map data (ws_vacuum._robot_status).
  4. The Atlas's percentage for every kind: a progress or cleaned-area sensor on its device, a Valetudo robot's clean
     statistics at most every 30 s.
  5. Valetudo over MQTT: the Beacon improvement program's row says to give its address.
  6. Roborock and Ecovacs: their own image entity is the card's map picture, never a map to import; a Roborock without
     one says Roborock Custom Map gives it one, and that integration's image is a map to import (never its place).
  7. kind_valetudo_rest once a day; Furnish's after-clean read for a Valetudo robot at its address.

The robots are tests/robot_fakes.py's shapes of Home Assistant's states, services and registries, and test_vacuum_run's
fake Valetudo.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import robot_progress as rpg
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_atlas as wra
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.robot_fakes import CARD_BUTTONS, FakeHaVacuum, VacuumEntityFeature as VF, ha_error, valetudo_mqtt_robot
from tests.test_robot_atlas import REST_ROOMS, ValetudoAtlas, _counted, _rest
from tests.test_robot_ha import CTX, _ha, _wsc
from tests.test_vacuum_run import PS, _house, _start_and_wait, _ws

ROBO = "vacuum.roborock_s7"
FIX = Path(__file__).parent / "fixtures" / "robot"
AREAS = [{"id": "kitchen", "name": "Kitchen"}, {"id": "hall", "name": "Hall"}, {"id": "garage", "name": "Garage"}]
KH = {"id": "p_1a2b3c", "name": "Kitchen + hall", "rooms": ["Kitchen", "Hall"]}


def _roborock(monkeypatch, *, features=CARD_BUTTONS | VF.STATE | VF.CLEAN_AREA, mapping=None, areas=AREAS,
              presets=(KH,), handler=None, battery=96, activity="docked"):
    """A Roborock through Home Assistant's core integration: CLEAN_AREA among its features (roborock/vacuum.py), its
    rooms tied to the house's areas in Home Assistant (the registry entry's area_mapping), PadSpan's rooms by the
    same names as Home Assistant's areas, and no link (a group through areas needs none)."""
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg, ROBO, name="Roborock S7", platform="roborock", device_id="rr1", manufacturer="Roborock",
                 features=features, battery=battery, activity=activity)
    reg.area_list = areas
    reg.mappings[ROBO] = {"kitchen": ["16"], "hall": ["17"]} if mapping is None else mapping
    calls: list = []
    h.services.handlers[("vacuum", "clean_area")] = handler or (lambda data: calls.append(data))
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: REST_ROOMS)
    vs.data["robot"]["entity"] = ROBO
    vs.data["robot"]["presets"] = [dict(p) for p in presets]
    return h, vs, reg, calls


def _clean(h, **msg):
    return asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, **{"action": "preset", "confirm": True, **msg}))


def _read(h):
    return asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h)).result


# ── 1. groups of rooms through Home Assistant's areas ───────────────────────

def test_the_feature_bit_and_service_are_home_assistants():
    # core vacuum/const.py VacuumEntityFeature.CLEAN_AREA = 16384, SERVICE_CLEAN_AREA "clean_area",
    # VacuumServiceArgument.CLEANING_AREA_ID "cleaning_area_id" (the fakes copy const.py).
    assert rh.CLEAN_AREA == int(VF.CLEAN_AREA) == 16384
    assert (rh.AREA_SERVICE, rh.AREA_ARG) == ("clean_area", "cleaning_area_id")


def test_a_robot_with_clean_area_offers_its_groups_without_a_link(monkeypatch):
    h, vs, reg, calls = _roborock(monkeypatch)
    drv = vr.driver_for(h, vs)
    # Roborock's driver (robot_zones.ZoneVacuumDriver, brief 2026-12-05 item 10) cleans zones only without CLEAN_AREA:
    # with it, Home Assistant's areas, exactly as the universal tier.
    assert isinstance(drv, rh.HaVacuumDriver) and drv.can_areas() and not drv.can_rooms() and not drv.can_zones()
    r = _read(h)
    # Its rooms (2026-12-03): PadSpan's that are Home Assistant's areas, the editor's choices below; then the group.
    assert r["presets"] == [{"id": "full"}, {"id": "room:a:Hall", "name": "Hall", "rooms": 1, "room": True},
                            {"id": "room:a:Kitchen", "name": "Kitchen", "rooms": 1, "room": True},
                            {"id": KH["id"], "name": KH["name"], "rooms": 2}]
    assert r["can"]["rooms"] is True
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert st["presets"]["can_areas"] is True and st["presets"]["can_zones"] is False
    # The choices: PadSpan's rooms that are Home Assistant's areas (Pantry is none), any floor.
    assert st["zone_rooms"] == ["Hall", "Kitchen"]
    assert calls == []



def test_a_room_through_home_assistants_areas_asks_once_and_cleans_that_area(monkeypatch):
    # A room button (2026-12-03) goes the group's way: the one OK for the kind, then that one area's id.
    got = _counted(monkeypatch)
    h, vs, reg, calls = _roborock(monkeypatch, presets=())
    assert _clean(h, preset_id="room:a:Kitchen").error[0] == "areas_untested" and calls == []
    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error is None
    assert calls == [{"cleaning_area_id": ["kitchen"], "entity_id": ROBO}]
    assert got.count("robot_atlas:started_room") == 1 and "robot_atlas:started_group" not in got
    # Pantry is no area of Home Assistant's: no button, and refused if pressed; nothing sent.
    assert "room:a:Pantry" not in [p["id"] for p in _read(h)["presets"]]
    assert _clean(h, preset_id="room:a:Pantry").error[0] == "room_gone" and len(calls) == 1
    # None of its rooms tied to Hall in Home Assistant (brief 2026-12-05 item 3): no Hall button, and refused if pressed
    # all the same; nothing sent.
    h, vs, reg, calls = _roborock(monkeypatch, presets=(), mapping={"kitchen": ["16"]})
    assert [p["id"] for p in _read(h)["presets"] if p.get("room")] == ["room:a:Kitchen"]
    assert _clean(h, preset_id="room:a:Hall", ok_areas=True).error[0] == "room_gone" and calls == []

def test_without_clean_area_only_full_house_as_before(monkeypatch):
    h, vs, reg, calls = _roborock(monkeypatch, features=CARD_BUTTONS | VF.STATE)
    assert not vr.driver_for(h, vs).can_areas()
    assert _read(h)["presets"] == [{"id": "full"}]
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert st["presets"]["can_areas"] is False and "zone_rooms" not in st
    assert _clean(h, preset_id=KH["id"]).error[0] == "no_map" and calls == []      # the zones' path, as before


def test_the_first_group_asks_once_then_cleans_the_areas(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, reg, calls = _roborock(monkeypatch)
    conn = _clean(h, preset_id=KH["id"])
    assert conn.error[0] == "areas_untested" and calls == [] and "ok_area_kinds" not in vs.data["robot"]
    conn = _clean(h, preset_id=KH["id"], ok_areas=True)
    assert conn.error is None and conn.result["ok"] is True
    assert calls == [{"cleaning_area_id": ["kitchen", "hall"], "entity_id": ROBO}]
    svc = [c for c in h.services.calls if c["service"] == "clean_area"][-1]
    assert svc["domain"] == "vacuum" and svc["context"] is CTX and svc["blocking"] is True
    # Kept by its kind and integration (review 2026-12-01): an OK on a Roborock never covers an Ecovacs.
    assert vs.data["robot"]["ok_area_kinds"] == ["ha_vacuum:roborock"]
    assert "robot_drv:area_sent" in got and "robot_drv:area_sent_roborock" in got
    # Remembered for that kind: the next press asks nothing.
    assert _clean(h, preset_id=KH["id"]).error is None and len(calls) == 2
    assert got.count("robot_drv:area_ok") == 1 and got.count("robot_drv:area_sent") == 2
    assert got.count("robot_atlas:started_group") == 2
    # Full house is as it was: vacuum.start.
    assert _clean(h, preset_id="full").error is None
    assert h.services.calls[-1]["service"] == "start" and len(calls) == 2


def test_the_field_rule_comes_before_the_question(monkeypatch):
    h, vs, reg, calls = _roborock(monkeypatch, battery=30)
    assert _clean(h, preset_id=KH["id"]).error[0] == "battery_low_run" and calls == []
    h2, vs2, reg2, calls2 = _roborock(monkeypatch, activity="idle")
    assert _clean(h2, preset_id=KH["id"], ok_areas=True).error[0] == "not_charging" and calls2 == []


@pytest.mark.parametrize("mapping, areas, preset, code, word", [
    ({}, AREAS, KH, "areas_not_mapped", "robot_drv:area_not_mapped"),                       # none tied yet
    ({"kitchen": ["16"]}, AREAS, KH, "areas_not_mapped", "robot_drv:area_not_mapped"),      # Hall not tied
    ({"kitchen": ["16"], "hall": ["17"]}, AREAS[:1], KH, "area_unknown", "robot_drv:area_unknown"),   # no Hall area
    ({"kitchen": ["16"], "hall": ["17"]}, AREAS, {**KH, "rooms": ["Kitchen", "Gone"]}, "preset_stale", None),
])
def test_what_home_assistant_lacks_is_said_before_anything_is_sent(monkeypatch, mapping, areas, preset, code, word):
    got = _counted(monkeypatch)
    h, vs, reg, calls = _roborock(monkeypatch, mapping=mapping, areas=areas, presets=(preset,))
    conn = _clean(h, preset_id=preset["id"], ok_areas=True)
    assert conn.error[0] == code and calls == [] and "ok_area_kinds" not in vs.data["robot"]
    assert code in wra.ATLAS_CODES and (word is None or word in got)
    if code == "areas_not_mapped":
        # Advice that can work (brief 2026-12-05 item 3): Home Assistant ties each of its rooms to one area, so the
        # way is to tie them where it can, or leave the room out; never "match each of its rooms to an area".
        assert "has none of the robovac's rooms tied to it in Home Assistant" in conn.error[1]
        assert "or leave that room out" in conn.error[1] and "settings" not in conn.error[1]


def test_no_mapping_set_up_at_all_is_not_mapped(monkeypatch):
    h, vs, reg, calls = _roborock(monkeypatch)
    reg.mappings[ROBO] = None
    assert _clean(h, preset_id=KH["id"], ok_areas=True).error[0] == "areas_not_mapped" and calls == []


@pytest.mark.parametrize("key, code, word", [
    ("area_mapping_not_configured", "areas_not_mapped", "robot_drv:area_not_mapped"),
    ("areas_not_mapped", "areas_not_mapped", "robot_drv:area_not_mapped"),
    ("service_not_found", "areas_no_service", "robot_drv:area_no_service"),
    ("something_else", "ha_refused", "robot_drv:area_refused"),
])
def test_home_assistants_own_refusal_in_plain_words(monkeypatch, key, code, word):
    from homeassistant.exceptions import HomeAssistantError
    got = _counted(monkeypatch)

    def refuse(data):
        raise ha_error(HomeAssistantError)("refused", "vacuum", key)
    h, vs, reg, calls = _roborock(monkeypatch, handler=refuse)
    reg.mappings[ROBO] = False    # its mapping not known beforehand: Home Assistant's own word is what is said
    conn = _clean(h, preset_id=KH["id"], ok_areas=True)
    assert conn.error[0] == code and code in wra.ATLAS_CODES and word in got


def test_plan_areas_is_pure_and_keeps_the_presets_order():
    plan = rp.plan_areas({"rooms": ["Hall", "kitchen"]}, {"Hall": {}, "kitchen": {}}, AREAS, False)
    assert plan == {"how": "areas", "ids": ["hall", "kitchen"]}       # names compared as presence_rules.place_name
    with pytest.raises(vr.RunRefused) as e:
        rp.plan_areas({"segments": [{"id": "1"}]}, {}, AREAS, {})
    assert e.value.code == "not_supported"
    assert rp.area_rooms({"Kitchen": {}, "Pantry": {}, "garage": {}}, AREAS) == ["garage", "Kitchen"]
    assert rp.area_rooms({"Kitchen": {}}, None) == []


def test_a_robot_that_cleans_its_own_rooms_or_zones_never_uses_areas(monkeypatch):
    from tests.test_robot_atlas import ZoneDriver
    h, vs, reg, calls = _roborock(monkeypatch)
    drv = ZoneDriver(h, vs, ROBO, rh.profile(h, ROBO))
    assert drv.features & rh.CLEAN_AREA and not drv.can_areas()


# ── 2. the field rule for a Valetudo robot at its address ───────────────────

@pytest.mark.parametrize("status, battery, code", [
    ("idle", 87, "not_charging"),            # stopped away from its dock
    ("docked", 30, "battery_low_run"),       # on its dock, under 40 %
    ("cleaning", 87, "robot_busy"),
])
def test_a_valetudo_robots_runs_keep_the_field_rule(monkeypatch, status, battery, code):
    got = _counted(monkeypatch)
    h, vs, rob = _rest(monkeypatch, status=status, battery=battery)
    for k, v in (("POLL_S", 0.0), ("DWELL_S", 0.0), ("DWELL_MORE_S", 0.0)):
        monkeypatch.setattr(vr, k, v)
    conn, _eng = asyncio.run(_start_and_wait(h))
    assert conn.error[0] == code and rob.sent(vr.GOTO_PATH) == [] and vs.data["runs"] == []
    if code == "not_charging":
        assert "robot_drv:start_not_charging" in got
    if code == "battery_low_run":
        assert "robot_drv:start_battery_low" in got
    # Only the field rule's words, no run word per go-to.
    assert not [e for e in got if e.startswith("robot_drv:") and "start_" not in e and "kind_" not in e]


def test_docked_is_on_power_whatever_its_charging_flag_says(monkeypatch):
    # Valetudo says "charged" on a full battery: still on its dock, still on power.
    drv = vr.ValetudoRestDriver(SimpleNamespace(data={}), None, "http://192.168.1.50")
    assert drv.start_refusal({"status": "docked", "battery": 100, "charging": False}) is None
    assert drv.start_refusal({"status": "idle", "battery": 100, "charging": True}) == "not_charging"


# ── 3. its card: its own Home Assistant vacuum and its map as map data ──────

def _status(h):
    return asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result


def test_the_address_branch_gains_own_entity_and_map_data_but_never_a_driver(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    r = _status(h)
    assert "driver" not in r and r["own_entity"] is None
    md = r["map_data"]
    assert (md["left"], md["top"], md["grid"], md["y_down"]) == (0, 0, PS, True)
    assert set(md["layers"]) == {"255", "1", "2", "3", "4"}
    assert md["layers"]["1"] == _house()["layers"][2]["compressedPixels"]          # Valetudo's runs as sent
    assert md["dock"] == [150 * PS, 70 * PS] and md["robot"] == [150 * PS, 70 * PS]
    assert (md["w"], md["h"]) == (162, 103)                                       # from its runs (no size given)
    vs.data["robot"]["entity"] = "vacuum.valetudo_robot"
    assert _status(h)["own_entity"] == "vacuum.valetudo_robot"
    vs.data["robot"].pop("entity")
    vs.data["link"]["vacuum_entity"] = "vacuum.from_link"
    assert _status(h)["own_entity"] == "vacuum.from_link"
    # Only on a read with the rooms: the card's 5-second reads carry none.
    assert "map_data" not in asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result


def test_map_data_names_carpets_size_and_a_map_without_rooms():
    vmap = _house()
    vmap["size"] = {"x": 1000, "y": 600}
    vmap["layers"][2]["dimensions"] = {"x": {"min": 1, "max": 79, "mid": 40}, "y": {"min": 1, "max": 80, "mid": 40}}
    vmap["entities"].append({"type": "carpet", "points": [100, 100, 140, 100, 140, 120, 100, 120]})
    md = vr.map_data_of(vmap)
    assert (md["w"], md["h"]) == (200, 120)
    assert md["names"] == [{"x": 202, "y": 202, "name": "Kitchen"}]             # its middle pixel's centre, cm
    # The carpet's 40 x 20 cm: 8 x 4 pixels at 5 cm, as runs.
    assert md["layers"]["512"] == [x for j in range(20, 24) for x in (20, j, 8)]
    bare = {**_house(), "layers": [lay for lay in _house()["layers"] if lay["type"] != "segment"]}
    assert set(vr.map_data_of(bare)["layers"]) == {"255", "0"}
    assert vr.map_data_of({"layers": [], "pixelSize": 5}) is None and vr.map_data_of(None) is None


def test_map_data_is_small_enough_for_a_card_read():
    # The fake house: 16 x 8 m. Its map data as JSON: a few kilobytes (a 100 m² flat of Valetudo's: tens of kB).
    size = len(json.dumps(vr.map_data_of(_house())))
    assert size < 20000


# ── 4. the Atlas's percentage for every kind ────────────────────────────────

def test_progress_and_area_sensors_are_found_by_key_never_by_words():
    ents = [{"entity_id": "sensor.s7_reinigungsfortschritt", "platform": "roborock", "unique_id": "clean_percent_duid1",
             "device_id": "d", "translation_key": "clean_percent"},
            {"entity_id": "sensor.s7_gesamt", "platform": "roborock", "unique_id": "total_cleaning_area_duid1",
             "device_id": "d", "translation_key": "total_cleaning_area"},
            {"entity_id": "sensor.s7_flache", "platform": "roborock", "unique_id": "cleaning_area_duid1",
             "device_id": "d", "translation_key": "cleaning_area"}]
    c = rh._companions(ents)
    assert (c["progress"], c["area"]) == ("sensor.s7_reinigungsfortschritt", "sensor.s7_flache")
    eco = [{"entity_id": "sensor.deebot_total", "platform": "ecovacs", "unique_id": "did1_total_stats_area",
            "device_id": "d"},
           {"entity_id": "sensor.deebot_area", "platform": "ecovacs", "unique_id": "did1_stats_area", "device_id": "d"}]
    assert rh._companions(eco)["area"] == "sensor.deebot_area"
    vmq = [{"entity_id": "sensor.robot_area", "platform": "mqtt", "device_id": "d",
            "unique_id": "ValetudoRobot_sensor_CurrentStatisticsCapability_area"},
           {"entity_id": "sensor.robot_total", "platform": "mqtt", "device_id": "d",
            "unique_id": "ValetudoRobot_sensor_TotalStatisticsCapability_area"},
           {"entity_id": "sensor.robot_progress_area", "platform": "mqtt", "device_id": "d", "unique_id": "x_y",
            "disabled_by": "integration", "translation_key": "clean_percent"}]
    c = rh._companions(vmq)
    assert c["area"] == "sensor.robot_area" and c["progress"] is None              # a disabled one is never read


def test_sensor_units():
    st = lambda v, u: SimpleNamespace(state=v, attributes={"unit_of_measurement": u})  # noqa: E731
    assert rh.sensor_m2(st("12.5", "m²")) == 12.5
    assert rh.sensor_m2(st("125000", "cm²")) == 12.5
    assert rh.sensor_m2(st("100", "ft²")) == pytest.approx(9.290304)
    assert rh.sensor_m2(st("unavailable", "m²")) is None and rh.sensor_m2(st("3", "acre")) is None
    assert rh.sensor_m2(st("-1", "m²")) is None and rh.sensor_m2(None) is None


def test_job_progress_falls_back_to_its_devices_sensors(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeHaVacuum(h, reg, ROBO, name="Roborock S7", platform="roborock", device_id="rr1", activity="cleaning")
    reg.add("sensor.s7_progress", "roborock", "clean_percent_rr1", "rr1", translation_key="clean_percent")
    reg.add("sensor.s7_area", "roborock", "cleaning_area_rr1", "rr1", translation_key="cleaning_area")
    h.states.set("sensor.s7_progress", "42", {"unit_of_measurement": "%"})
    h.states.set("sensor.s7_area", "7.5", {"unit_of_measurement": "m²"})
    vs.data["robot"]["entity"] = ROBO
    job = vr.driver_for(h, vs).job_progress()
    assert job == {"status": "cleaning", "pct": 42.0, "area_m2": 7.5, "from": {"pct": "sensor", "area": "sensor"}}
    assert rpg.progress(h, vs, vr.driver_for(h, vs)) == {"pct": 42, "source": "robot", "name": None}
    assert "robot_drv:progress_from_sensor" in got and "robot_drv:progress_robot" in got
    # The vacuum's own attribute first (Tasshack's Dreame), as before.
    vac.set("cleaning", cleaning_progress=10, cleaned_area=3)
    assert vr.driver_for(h, vs).job_progress()["from"] == {"pct": "attr", "area": "attr"}
    vac.set("docked")
    assert vr.driver_for(h, vs).job_progress() is None


def test_a_valetudo_robots_statistics_are_read_at_most_every_30_s(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, rob = _rest(monkeypatch, status="cleaning", flag="discharging")
    rob.stats = [{"__class": "ValetudoDataPoint", "type": "area", "value": 120000},
                 {"__class": "ValetudoDataPoint", "type": "time", "value": 600}]
    now = [1000.0]
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(rpg, "time", SimpleNamespace(monotonic=lambda: now[0]))
    rpg.note_start(vs, "full")                       # a Full house PadSpan started
    drv = vr.driver_for(h, vs)
    for _ in range(3):
        h.data[DOMAIN].pop(wra.DATA_ATLAS, None)
        r = asyncio.run(wra.atlas_read(h))
    stats = [p for m, p, b in rob.log if p == vr.STATS_PATH]
    assert len(stats) == 1
    assert drv.job_progress() == {"status": "cleaning", "pct": None, "area_m2": 12.0,
                                  "from": {"pct": None, "area": "stats"}}
    # The linked floor's rooms: 4 x 4.05 m twice and 1.2 x 1 m: 33.6 m²; 12 of them cleaned.
    assert r["progress"] == {"pct": 36, "source": "estimate", "name": None}
    assert "robot_drv:area_from_stats" in got
    now[0] += vr.STATS_EVERY_S
    h.data[DOMAIN].pop(wra.DATA_ATLAS, None)
    asyncio.run(wra.atlas_read(h))
    assert len([p for m, p, b in rob.log if p == vr.STATS_PATH]) == 2
    # Docked: nothing more is asked, and no percentage.
    rob.status = "docked"
    now[0] += 100
    h.data[DOMAIN].pop(wra.DATA_ATLAS, None)
    r = asyncio.run(wra.atlas_read(h))
    assert "progress" not in r and len([p for m, p, b in rob.log if p == vr.STATS_PATH]) == 2


# ── 5. Valetudo over MQTT: the Beacon improvement program's row ─────────────

def test_valetudo_over_mqtt_says_its_address_for_beacon_readings_and_naming_its_rooms(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    valetudo_mqtt_robot(h, reg)
    rows = {r["feature"]: r for r in rh.driver_for_entity(h, vs, "vacuum.valetudo_robot").rows(None)}
    assert rows["beacon"] == {"feature": "beacon", "state": "step", "why": "give_address", "link": None, "note": None}
    # Over MQTT it can't split, join or rename its rooms: one row says its address can (brief 2026-12-05 item 2).
    assert rows["names"] == {"feature": "names", "state": "step", "why": "give_address", "link": None, "note": None}
    FakeHaVacuum(h, reg)
    assert not {"beacon", "names"} & {r["feature"] for r in rh.driver_for_entity(h, vs, "vacuum.roomba").rows(None)}


# ── 6. Roborock / Ecovacs: their own image entity is the card's picture only ───────

def _roborock_maps(h, reg, device="rr1", prefix="s7"):
    """Core Roborock's map image entities for a V1 robot (roborock/image.py RoborockMap: unique id
    "<duid>_map_<map name>", its state when its picture last changed)."""
    for name, at in (("Erdgeschoss", "2026-12-01T10:00:00+00:00"), ("Keller", "2026-12-01T11:00:00+00:00")):
        eid = f"image.{prefix}_{name.lower()}"
        reg.add(eid, "roborock", f"{device}_map_{name}", device)
        h.states.set(eid, at, {"entity_picture": f"/api/image_proxy/{eid}?token=x"})


def test_an_image_entity_is_the_cards_picture_never_a_map_to_import(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg, ROBO, name="Roborock S7", platform="roborock", device_id="rr1")
    _roborock_maps(h, reg)
    drv = rh.driver_for_entity(h, vs, ROBO)
    d = drv.describe(None)
    assert d["camera"] == "image.s7_keller"                 # the one updated last
    rows = {r["feature"]: r for r in d["rows"]}
    assert drv.prof["companions"]["camera"] is None         # what the import and the rows read: no map camera
    # Its map to import comes with Roborock Custom Map, from HACS: the card's hint and link, as the contract's fixture
    # has them; its place never comes, with it or without.
    want = next(r for r in json.loads((FIX / "status_roborock_no_rcm.json").read_text(encoding="utf-8"))["driver"]["rows"]
                if r["feature"] == "map")
    assert rows["map"] == want == {"feature": "map", "state": "step", "why": "needs_custom_map", "link": rh.CUSTOM_MAP_LINK,
                                   "note": None}
    assert rows["live"] == {"feature": "live", "state": "no", "why": "no_position_in_ha", "link": None, "note": None}
    # A Q7 or Q10 (Roborock's B01 robots: its map image's unique id "map_<duid>"), which Roborock Custom Map doesn't
    # read (rcm/__init__.py:44-45), and an Ecovacs: no map PadSpan can read, said as before.
    FakeHaVacuum(h, reg, "vacuum.roborock_q7", name="Roborock Q7", platform="roborock", device_id="q71")
    reg.add("image.roborock_q7_map", "roborock", "map_q71", "q71", translation_key="map")
    FakeHaVacuum(h, reg, "vacuum.deebot", name="Deebot", platform="ecovacs", device_id="eco1")
    reg.add("image.deebot_map", "ecovacs", "eco1_map", "eco1")
    for eid in ("vacuum.roborock_q7", "vacuum.deebot"):
        r = {x["feature"]: x for x in rh.driver_for_entity(h, vs, eid).rows(None)}
        assert r["map"] == {"feature": "map", "state": "no", "why": "no_map_in_ha", "link": None, "note": None}, eid
    # A map camera, where it has one, stays the picture.
    reg.add("camera.s7_map", "roborock", "rr1_camera_map", "rr1")
    assert rh.driver_for_entity(h, vs, ROBO).describe(None)["camera"] == "camera.s7_map"


def test_roborock_custom_maps_image_is_its_map_to_import_and_never_its_place(monkeypatch):
    # Roborock Custom Map (HACS) adds an image per map on the robot's own device (rcm/image.py:114-141, unique id
    # "<duid>_custom_map_<map name>", const.py map_unique_id), with calibration_points and rooms (rcm/image.py:478-482).
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg, ROBO, name="Roborock S7", platform="roborock", device_id="rr1")
    _roborock_maps(h, reg)
    for name, at in (("Erdgeschoss", "2026-12-01T10:30:00+00:00"), ("Keller", "2026-12-01T09:00:00+00:00")):
        eid = f"image.s7_{name.lower()}_custom"
        reg.add(eid, "roborock_custom_map", f"rr1_custom_map_{name}", "rr1")
        h.states.set(eid, at, {"entity_picture": f"/api/image_proxy/{eid}?token=x", "calibration_points": []})
    drv = rh.driver_for_entity(h, vs, ROBO)
    d = drv.describe(None)
    # Its one updated last, though Roborock's own Keller image changed later: that one is never a map to import.
    assert drv.prof["companions"]["camera"] == d["camera"] == "image.s7_erdgeschoss_custom"
    rows = {r["feature"]: r for r in d["rows"]}
    assert rows["map"] == {"feature": "map", "state": "step", "why": "import_map", "link": rh.IMPORT_LINK, "note": None}
    assert rows["live"] == {"feature": "live", "state": "no", "why": "no_position_in_ha", "link": None, "note": None}
    # Imported (its link read from its attributes), its map is there; its place still never is, the link on or off.
    vs.data["link"] = {"enabled": True, "map_id": "m1", "floor_id": "main", "read": "camera_attrs",
                       "ref": "image.s7_erdgeschoss_custom", "format": "attrs", "to_m": [0.001, 0, 0, 0, 0.001, 0]}
    rows = {r["feature"]: r for r in rh.driver_for_entity(h, vs, ROBO).rows(vs.data["link"])}
    assert rows["map"]["state"] == "yes" and rows["live"]["why"] == "no_position_in_ha"
    # Turned off in Home Assistant, it is not offered: the hint again.
    reg.entries["image.s7_erdgeschoss_custom"]["disabled_by"] = "user"
    reg.entries["image.s7_keller_custom"]["disabled_by"] = "user"
    vs.data["link"] = None
    assert {r["feature"]: r for r in rh.driver_for_entity(h, vs, ROBO).rows(None)}["map"]["why"] == "needs_custom_map"
    # On but with no picture, unavailable (left behind when Roborock Custom Map is removed in HACS, its state restored)
    # or unknown, it is no map to import and never the card's picture: the hint, and Roborock's own picture updated last.
    for eid, state, attrs in (("image.s7_erdgeschoss_custom", "unavailable", {"restored": True}),
                              ("image.s7_keller_custom", "unknown", {})):
        reg.entries[eid]["disabled_by"] = None
        h.states.set(eid, state, attrs)
    drv = rh.driver_for_entity(h, vs, ROBO)
    d = drv.describe(None)
    assert drv.prof["companions"]["camera"] is None and d["camera"] == "image.s7_keller"
    assert {r["feature"]: r for r in d["rows"]}["map"]["why"] == "needs_custom_map"
    # A map camera on its device stays its map, exactly as before.
    reg.entries["image.s7_erdgeschoss_custom"]["disabled_by"] = None
    reg.add("camera.s7_map", "roborock", "rr1_camera_map", "rr1")
    drv = rh.driver_for_entity(h, vs, ROBO)
    assert drv.prof["companions"]["camera"] == drv.describe(None)["camera"] == "camera.s7_map"
    assert {r["feature"]: r for r in drv.rows(None)}["live"]["why"] == "import_map"
    assert rob.log == [] and h.services.calls == []


# ── 7. small ────────────────────────────────────────────────────────────────

def test_kind_valetudo_rest_once_a_day(monkeypatch):
    got = _counted(monkeypatch)
    monkeypatch.setattr(vi, "_counted_on", {})
    h, vs, rob = _rest(monkeypatch)
    _status(h)
    _status(h)
    assert got.count("robot_drv:kind_valetudo_rest") == 1


def test_furnish_reads_after_a_valetudo_robots_clean_by_its_status(monkeypatch):
    from custom_components.padspan_ha import robot_furnish as RF
    h, vs, rob = _rest(monkeypatch, status="cleaning")
    made: list = []
    h.async_create_task = lambda c: (made.append(c), c.close())
    monkeypatch.setattr(RF, "allowed", lambda hass, vs=None: True)
    lk = vs.data["link"]
    assert not lk.get("vacuum_entity")
    asyncio.run(vs._furnish_after_clean(lk))
    rob.status = "docked"
    asyncio.run(vs._furnish_after_clean(lk))
    asyncio.run(vs._furnish_after_clean(lk))
    assert len(made) == 1
    # Where Furnish cannot show it, the robot is not asked.
    monkeypatch.setattr(RF, "allowed", lambda hass, vs=None: False)
    n = len(rob.log)
    asyncio.run(vs._furnish_after_clean(lk))
    assert len(rob.log) == n


# ── the review's fixes (2026-12-01) ─────────────────────────────────────────

def test_a_failed_statistics_read_never_hides_the_atlas_card(monkeypatch):
    """A robot running Valetudo whose clean statistics can't be read (no CurrentStatisticsCapability, a Wi-Fi blip)
    keeps its Atlas card, Pause and Dock included, and the next read waits STATS_EVERY_S as after a good one."""
    h, vs, rob = _rest(monkeypatch, status="cleaning", flag="discharging")
    now = [1000.0]
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(rpg, "time", SimpleNamespace(monotonic=lambda: now[0]))

    async def refuse(hass, base, method, path, **kw):
        if path == vr.STATS_PATH:
            raise vr.RobotError("refused", "The robovac answered HTTP 404")
        return await real(hass, base, method, path, **kw)
    real = vr.robot_call
    monkeypatch.setattr(vr, "robot_call", refuse)
    for _ in range(3):
        h.data[DOMAIN].pop(wra.DATA_ATLAS, None)
        r = asyncio.run(wra.atlas_read(h))
        assert r["shown"] is True, r
    drv = vr.driver_for(h, vs)
    assert drv.job_progress() == {"status": "cleaning", "pct": None, "area_m2": None, "from": {"pct": None, "area": None}}
    assert vs._valetudo_job["at"] == 1000.0            # asked once, then held for STATS_EVERY_S


def test_a_percentage_older_than_two_reads_says_nothing(monkeypatch):
    """Only the Atlas's read refreshes a Valetudo robot's job: with no screen reading it, its last status goes stale
    and Live Aboard's badge goes with it, never a percentage on a docked robot."""
    h, vs, rob = _rest(monkeypatch, status="cleaning", flag="discharging")
    now = [1000.0]
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: now[0]))
    drv = vr.driver_for(h, vs)
    asyncio.run(drv.job_refresh({"status": "cleaning"}))
    assert drv.job_progress()["status"] == "cleaning"
    now[0] += 2 * vr.STATS_EVERY_S + 1
    assert drv.job_progress() is None


def test_the_card_asks_for_a_valetudo_robots_map_again_without_the_rooms(monkeypatch):
    """map: one map read for the card's drawing (Robot, Both), nothing planned from it; without it, none."""
    h, vs, rob = _rest(monkeypatch, status="docked", flag="charging")
    before = len(rob.log)
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, map=True)).result
    paths = [p for m, p, b in rob.log[before:]]
    assert isinstance(st.get("map_data"), dict) and st["map_data"]["y_down"] is True and "rooms" not in st
    assert paths.count(vr.MAP_PATH) == 1
    before = len(rob.log)
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert "map_data" not in st and vr.MAP_PATH not in [p for m, p, b in rob.log[before:]]


def test_a_map_of_an_odd_shape_never_fails_the_status(monkeypatch):
    h, vs, rob = _rest(monkeypatch, status="docked", flag="charging")
    monkeypatch.setattr(vr, "map_data_of", lambda vmap: (_ for _ in ()).throw(AttributeError("x")))
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert st["map_data"] is None and "state" in st and not (st["state"] or {}).get("error")


def test_an_area_mapping_of_any_shape_is_read_without_an_exception():
    class E:
        def __init__(self, options):
            self.options = options

    class Ents:
        def __init__(self, e):
            self.e = e

        def async_get(self, eid):
            return self.e

    def got(options):
        return rh.Registry(ents=Ents(E(options))).area_mapping(ROBO)
    assert got({"vacuum": {"area_mapping": {"kitchen": ["16"], "hall": ("17",)}}}) == {"kitchen": ["16"], "hall": ["17"]}
    assert got({}) is None and got({"vacuum": {}}) is None and got(None) is None
    assert got({"vacuum": "odd"}) is None
    assert got({"vacuum": {"area_mapping": ["kitchen"]}}) is False     # a shape not known: Home Assistant decides
    assert rh.Registry(ents=Ents(None)).area_mapping(ROBO) is False


def test_an_area_named_exactly_as_the_room_wins():
    rooms = {"Kids room": {}}
    areas = [{"id": "a_exact", "name": "Kids room"}, {"id": "b_folded", "name": "Kids-Room"}]
    for order in (areas, list(reversed(areas))):
        plan = rp.plan_areas({"id": "p", "rooms": ["Kids room"]}, rooms, order, False)
        assert plan["ids"] == ["a_exact"]


def test_an_unknown_map_image_is_never_the_newest(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg, ROBO, name="Roborock S7", platform="roborock", device_id="rr1")
    for eid, uid, at in (("image.s7_up", "rr1_map_Up", "2026-12-01T10:00:00+00:00"), ("image.s7_old", "rr1_map_Old", "unknown"),
                         ("image.s7_gone", "rr1_map_Gone", "unavailable")):
        reg.add(eid, "roborock", uid, "rr1")
        h.states.set(eid, at, {"entity_picture": f"/api/image_proxy/{eid}?token=x"})
    assert rh.driver_for_entity(h, vs, ROBO).describe(None)["camera"] == "image.s7_up"



@pytest.mark.parametrize("platform", ["matter", "electrolux"])
def test_a_group_through_matter_or_electrolux_is_counted_as_that_integration(monkeypatch, platform):
    """Brief 2026-12-05 item 12: a group cleaned through Matter or Electrolux was counted as "other"."""
    got = _counted(monkeypatch)
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg, ROBO, name="Robot", platform=platform, device_id="m1",
                 features=CARD_BUTTONS | VF.STATE | VF.CLEAN_AREA)
    h.services.handlers[("vacuum", "clean_area")] = lambda data: None
    vs.data["robot"]["entity"] = ROBO
    asyncio.run(vr.driver_for(h, vs).clean_areas(["kitchen"]))
    assert f"robot_drv:area_sent_{platform}" in got and "robot_drv:area_sent_other" not in got
