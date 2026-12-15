"""Robot vacuums through Home Assistant: the universal tier, the picker and Valetudo over MQTT (robot_ha.py;
robot_driver_plan §3.3, §3.6-§3.8, §9.5, §10 WP4; robot contracts §3, §4.4-§4.5, §5, §6.2).

Every robot here is a fake that copies its integration's shapes (tests/robot_fakes.py): Home Assistant's states,
services and registries, a Roomba as the card tier's example, and a robot running Valetudo as its MQTT discovery puts
it in Home Assistant. The house is test_vacuum_run's, with its link taken away (no address), and its fake Valetudo
logging every robot request: none may be made for a robot through Home Assistant.
"""

from __future__ import annotations

import asyncio
import json
import math
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.padspan_ha import addon_report as A
from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import subzones
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.robot_fakes import (FakeHaVacuum, FakeRegistry, FakeServices, FakeStates, VacuumEntityFeature as VF,
                               ha_error, valetudo_mqtt_robot)
from tests.test_vacuum_run import _Conn, _Valetudo, _bumps, _house, _house_with, _ws

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
FIX = Path(__file__).resolve().parent / "fixtures" / "robot"
HaError = ha_error(HomeAssistantError)
CTX = SimpleNamespace(user_id="the-owners-user")      # Home Assistant's context: who pressed the button


class _ConnCtx(_Conn):
    """A websocket connection that has Home Assistant's context(msg) (ActiveConnection.context)."""

    def context(self, msg):
        return CTX


async def _wsc(handler, h, **msg):
    conn = _ConnCtx()
    await handler(h, conn, {"id": 1, **msg})
    return conn


def _ha(monkeypatch, *, use="full", tag="AA:BB:CC:DD:EE:FF"):
    """test_vacuum_run's house with no link and no address: Home Assistant's states, services and registries are
    fakes; rob is the fake Valetudo, whose log must stay empty."""
    rob = _Valetudo()
    h, vs, _cal, _ = _house_with(monkeypatch, rob, use=use)
    vs.data["link"] = None
    vs.data["walker"]["tag"] = tag
    h.states, h.services = FakeStates(), FakeServices(HomeAssistantError)
    reg = FakeRegistry()
    monkeypatch.setattr(rh, "registry", lambda hass: reg)
    monkeypatch.setattr(vi, "_counted_on", {})          # the once-a-day words start the day afresh
    return h, vs, reg, rob


def _pick(h, vs, eid="vacuum.roomba"):
    vs.data["robot"]["entity"] = eid
    return vr.driver_for(h, vs)


def _fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


# ── choosing the driver ─────────────────────────────────────────────────────

def test_no_robot_picked_or_an_address_set_never_reads_the_registries(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    assert type(vr.driver_for(h, vs)) is vr.ValetudoRestDriver and reg.reads == 0
    for eid in ("", "switch.kitchen", "camera.roomba_map"):
        vs.data["robot"]["entity"] = eid
        assert type(vr.driver_for(h, vs)) is vr.ValetudoRestDriver
    # A robot's address always wins (plan §0.3), whatever is picked beside it.
    vs.data["robot"].update(entity="vacuum.roomba", url="http://192.168.1.50")
    drv = vr.driver_for(h, vs)
    assert type(drv) is vr.ValetudoRestDriver and drv.base == "http://192.168.1.50" and reg.reads == 0
    # Its status is a Valetudo robot's, with none of the new keys, and still reads no registry.
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert not {"driver", "robots"} & set(r) and "raw" not in r["state"] and reg.reads == 0
    assert set(r["robot"]) == {"url", "auth", "level", "level_picked", "applied", "wifi_moving", "wifi_moving_n"}
    # With the address gone, the robot picked in Home Assistant.
    vs.data["robot"]["url"] = ""
    drv = vr.driver_for(h, vs)
    assert type(drv) is rh.HaVacuumDriver and drv.entity_id == "vacuum.roomba" and reg.reads > 0


def test_every_integration_has_the_universal_tier_and_valetudo_over_mqtt_is_recognised(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    FakeHaVacuum(h, reg, "vacuum.mova_p10", name="MOVA P10 Pro Ultra", platform="dreame_vacuum", device_id="5f0c1d2e",
                 manufacturer="Dreame")
    FakeHaVacuum(h, reg, "vacuum.diy", name="DIY robot", platform="mqtt", device_id="d1", manufacturer="Someone",
                 configuration_url="http://diy.local")
    got = {eid: rh.driver_for_entity(h, vs, eid) for eid in ("vacuum.roomba", "vacuum.valetudo_robot",
                                                             "vacuum.mova_p10", "vacuum.diy")}
    assert all(type(d) is rh.HaVacuumDriver and not d.can_run and d.tested and d.frames == ()
               for e, d in got.items() if e != "vacuum.mova_p10")
    assert {e: (d.kind, d.tier, d.prof["suggest_url"]) for e, d in got.items()} == {
        "vacuum.roomba": ("ha_vacuum", "card", None),
        "vacuum.valetudo_robot": ("valetudo_mqtt", "live", "http://valetudo-robot.local"),
        # The Dreame family's own driver (robot_dreame.py, WP5): room location runs, the one OK first.
        "vacuum.mova_p10": ("dreame", "runs", None),
        # MQTT, but not Valetudo's discovery: any vacuum, and its address is never offered.
        "vacuum.diy": ("ha_vacuum", "card", None)}
    p10 = got["vacuum.mova_p10"]
    assert isinstance(p10, rh.HaVacuumDriver) and type(p10).__name__ == "DreameDriver"
    assert p10.can_run and not p10.tested and p10.frames == ("attrs", "valetudo")
    v = got["vacuum.valetudo_robot"].prof
    assert v["companions"]["camera"] == "camera.valetudo_robot_map_data"
    assert v["companions"]["battery"] == "sensor.valetudo_robot_battery" and v["manufacturer"] == "Valetudo"


@pytest.mark.parametrize("url, offered", [
    ("http://valetudo-robot.local", "http://valetudo-robot.local"), ("http://valetudo-robot.local/", "http://valetudo-robot.local"),
    ("https://192.168.1.50", "https://192.168.1.50"), ("ftp://robot.local", None), ("robot.local", None),
    ("http://user:pw@robot.local", None), (None, None), ("", None)])
def test_valetudos_own_address_is_offered_only_as_the_cards_box_would_take_it(monkeypatch, url, offered):
    h, vs, reg, rob = _ha(monkeypatch)
    valetudo_mqtt_robot(h, reg, url=url)
    assert rh.profile(h, "vacuum.valetudo_robot")["suggest_url"] == offered


def test_a_vacuum_with_no_registry_entry_is_read_from_its_state_alone(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    h.states.set("vacuum.yaml_robot", "docked", {"friendly_name": "Old robot", "supported_features": VF.START,
                                                 "battery_level": 64})
    drv = _pick(h, vs, "vacuum.yaml_robot")
    assert type(drv) is rh.HaVacuumDriver and drv.prof["platform"] == "" and drv.prof["device_id"] is None
    d = drv.describe(None)
    assert d["name"] == "Old robot" and d["device_url"] is None and d["camera"] is None
    assert d["buttons"] == {"start": True, "pause": False, "home": False}
    assert asyncio.run(drv.state())["battery"] == 64
    # Gone from Home Assistant altogether: unavailable, before anything is sent.
    h.states.remove("vacuum.yaml_robot")
    with pytest.raises(vr.RunRefused) as e:
        vr.driver_for(h, vs).ready()
    assert e.value.code == "unavailable" and h.services.calls == []


def test_the_companions_on_a_dreame_device(monkeypatch):
    """Tasshack's dreame_vacuum (camera.py:99-108, 632-652): the live map camera "_map_map", the "Map data" camera
    "_map_map_data" (off by default), saved maps "_map_<n>", Wi-Fi maps left out; the battery sensor by its class."""
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg, "vacuum.p10", name="P10", platform="dreame_vacuum", device_id="dd", battery_sensor=False)
    reg.add("camera.p10_wifi_map_1", "dreame_vacuum", "aabbcc_wifi_map_1", "dd")
    reg.add("camera.p10_map_1", "dreame_vacuum", "aabbcc_map_1", "dd")
    reg.add("camera.p10_map_data", "dreame_vacuum", "aabbcc_map_map_data", "dd", disabled_by="integration")
    reg.add("camera.p10_map", "dreame_vacuum", "aabbcc_map_map", "dd")
    reg.add("sensor.p10_old_battery", "dreame_vacuum", "aabbcc_old", "dd", original_device_class="battery",
            disabled_by="user")
    reg.add("sensor.p10_battery_level", "dreame_vacuum", "aabbcc_battery_level", "dd", original_device_class="battery")
    c = rh.profile(h, "vacuum.p10")["companions"]
    assert (c["camera"], c["json_camera"], c["saved_cameras"], c["battery"]) == (
        "camera.p10_map", "camera.p10_map_data", ["camera.p10_map_1"], "sensor.p10_battery_level")
    assert "camera.p10_wifi_map_1" in c["entities"]


def test_the_registries_read_as_plain_dicts(monkeypatch):
    """robot_ha.Registry over Home Assistant's own objects (entity_registry.RegistryEntry, device_registry.DeviceEntry,
    async_entries_for_device with the disabled ones), and empty registries when they cannot be read."""
    class Disabler(Enum):
        INTEGRATION = "integration"

    class DeviceClass(str, Enum):
        BATTERY = "battery"
    mk = lambda eid, uid, **kw: SimpleNamespace(**{"entity_id": eid, "platform": "dreame_vacuum", "unique_id": uid,
                                                   "device_id": "d1", "disabled_by": None, "translation_key": None,
                                                   "original_device_class": None, "device_class": None, "name": None,
                                                   "original_name": None, **kw})
    ents = [mk("vacuum.p10", "aa_vacuum", original_name="P10"),
            mk("camera.p10_map_data", "aa_map_map_data", disabled_by=Disabler.INTEGRATION, original_name="Map data"),
            mk("sensor.p10_battery_level", "aa_battery", original_device_class=DeviceClass.BATTERY, name="Battery")]
    er = SimpleNamespace(async_entries_for_device=lambda r, did, include_disabled_entities=False: [
        e for e in ents if e.device_id == did and (include_disabled_entities or not e.disabled_by)])
    devs = SimpleNamespace(async_get=lambda did: SimpleNamespace(manufacturer="Dreame", model="r2491a", name="P10",
                                                                 configuration_url=None, name_by_user="Robot") if did == "d1" else None)
    reg = rh.Registry(er, SimpleNamespace(async_get={e.entity_id: e for e in ents}.get), devs)
    assert reg.entry("camera.p10_map_data") == {
        "entity_id": "camera.p10_map_data", "platform": "dreame_vacuum", "unique_id": "aa_map_map_data", "device_id": "d1",
        "disabled_by": "integration", "translation_key": None, "original_device_class": None, "device_class": None,
        "name": "Map data"}
    assert reg.entry("sensor.p10_battery_level")["original_device_class"] == "battery"
    assert reg.entry("vacuum.gone") is None
    assert [e["entity_id"] for e in reg.on_device("d1")] == [e.entity_id for e in ents]      # the disabled one too
    assert reg.device("d1") == {"manufacturer": "Dreame", "model": "r2491a", "configuration_url": None, "name": "Robot"}
    assert reg.device("d2") is None and reg.on_device("") == []
    # Registries that cannot be read: empty, counted quietly.
    from homeassistant.helpers import entity_registry as _er

    def boom(hass):
        raise RuntimeError("no registry")
    monkeypatch.setattr(_er, "async_get", boom, raising=False)
    before = Q.COUNTS["robot_ha:registry"]
    empty = rh.registry(SimpleNamespace())
    assert empty.entry("vacuum.p10") is None and empty.on_device("d1") == [] and empty.device("d1") is None
    assert Q.COUNTS["robot_ha:registry"] == before + 1


# ── the universal tier: status, battery and its three buttons ───────────────

def test_home_assistants_activity_is_the_status_and_the_integrations_own_word_is_raw(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeHaVacuum(h, reg, attributes={"status": "Charging"})
    drv = _pick(h, vs)
    seen = []
    for a in ("cleaning", "docked", "idle", "paused", "returning", "error"):
        vac.set(a)
        seen.append(asyncio.run(drv.state())["status"])
    assert seen == ["cleaning", "docked", "idle", "paused", "returning", "error"]
    assert asyncio.run(drv.state()) == {"status": "error", "flag": None, "error": None, "error_kind": None,
                                        "error_subsystem": None, "battery": 88, "charging": None, "raw": "Charging"}
    vac.set("error", error="Wheel stuck")
    assert asyncio.run(drv.state())["error"] == "Wheel stuck"
    vac.set("docked")
    assert asyncio.run(drv.state())["error"] is None                    # an old error word is not an error now
    assert rob.log == [] and h.services.calls == []


def test_a_robot_home_assistant_says_is_unavailable(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    vac = FakeHaVacuum(h, reg)
    drv = _pick(h, vs)
    for gone in ("unavailable", "unknown", None):
        if gone:
            vac.set(gone)
        else:
            h.states.remove("vacuum.roomba")
        with pytest.raises(vr.RobotError) as e:
            asyncio.run(drv.state())
        assert e.value.code == "unavailable" and str(e.value) == "Home Assistant says the robovac is unavailable"
        with pytest.raises(vr.RunRefused) as r:
            drv.ready()
        assert r.value.code == "unavailable"
    assert got.count("robot_drv:state_unavailable") == 1                # once a day
    with pytest.raises(vr.RunRefused) as e:
        rh.HaVacuumDriver(h, vs, "", drv.prof).ready()
    assert e.value.code == "no_entity"


def test_the_battery_sensor_wins_and_a_robot_with_none_says_none(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeHaVacuum(h, reg, battery=88, attributes={"battery_level": 50})
    drv = _pick(h, vs)
    bat = lambda: asyncio.run(drv.state())["battery"]
    assert bat() == 88
    for raw, want in (("unavailable", 50), ("61.6", 61), ("100.7", 100), ("-3", 0), ("nan", 50), ("inf", 50)):
        h.states.set(vac.battery_id, raw)
        assert bat() == want, raw
    vac.set("docked", battery_level=None)
    h.states.set(vac.battery_id, "unknown")
    assert bat() is None
    h2, vs2, reg2, _ = _ha(monkeypatch)
    FakeHaVacuum(h2, reg2, battery_sensor=False)
    assert asyncio.run(_pick(h2, vs2).state())["battery"] is None


def test_start_pause_and_dock_go_to_home_assistants_vacuum_services_where_it_has_them(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    FakeHaVacuum(h, reg, features=VF.START | VF.RETURN_HOME | VF.STATE)
    drv = _pick(h, vs)
    assert drv.buttons() == {"start": True, "pause": False, "home": True}
    asyncio.run(drv.control("start", context=CTX))
    assert h.states.get("vacuum.roomba").state == "cleaning"
    asyncio.run(drv.control("home"))
    assert [(c["domain"], c["service"], c["data"], c["blocking"], c["return_response"]) for c in h.services.calls] == [
        ("vacuum", "start", {"entity_id": "vacuum.roomba"}, True, False),
        ("vacuum", "return_to_base", {"entity_id": "vacuum.roomba"}, True, False)]
    assert h.services.calls[0]["context"] is CTX                         # as the one who pressed it
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.control("pause"))
    assert e.value.code == "not_supported" and len(h.services.calls) == 2          # nothing sent
    assert [x for x in got if x.startswith("robot_drv:")] == ["robot_drv:control_start", "robot_drv:control_home"]
    assert rob.log == []


def test_home_assistant_refusing_or_not_answering_is_ha_refused(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    FakeHaVacuum(h, reg)
    drv = _pick(h, vs)

    def refuse(data):
        raise HaError("The robot is offline", "roomba", "offline")

    async def hang(data):
        await asyncio.sleep(5)
    h.services.handlers[("vacuum", "pause")] = refuse
    h.services.handlers[("vacuum", "start")] = hang
    monkeypatch.setattr(rh, "SERVICE_TIMEOUT_S", 0.01)
    for action in ("pause", "start"):
        with pytest.raises(vr.RobotError) as e:
            asyncio.run(drv.control(action))
        assert e.value.code == "ha_refused" and str(e.value) == "Home Assistant could not pass that on to the robovac"
    del h.services.handlers[("vacuum", "return_to_base")]                # an integration with no such action now
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.control("home"))
    assert e.value.code == "ha_refused"
    assert [x for x in got if x.startswith("robot_drv:")] == ["robot_drv:control_failed"] * 3


def test_its_kind_is_counted_once_a_day_while_its_card_reads_it(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    for eid in ("vacuum.roomba", "vacuum.valetudo_robot"):
        _pick(h, vs, eid)
        for _ in range(3):
            asyncio.run(_ws(wsv.ws_vacuum_robot_status, h))
    assert [x for x in got if x.startswith("robot_drv:kind_")] == ["robot_drv:kind_ha_vacuum",
                                                                   "robot_drv:kind_valetudo_mqtt"]


def test_a_robot_of_the_card_tier_never_starts_a_run_and_nothing_is_sent(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    _pick(h, vs)
    vs.data["link"] = {"enabled": True, "map_id": "m1", "floor_id": "main", "read": "camera_attrs",
                       "ref": "camera.roomba_map", "format": "attrs", "to_m": [0.001, 0, 0, 0, 0.001, 0]}
    conn = asyncio.run(_ws(wsv.ws_vacuum_run_start, h))
    assert conn.error[0] == "no_runs" and vs.data["runs"] == []
    assert rob.log == [] and h.services.calls == []


# ── what works with it (contracts §6.2) ────────────────────────────────────

def test_the_card_tier_and_valetudo_over_mqtt_say_what_works_as_the_ui_reads_it(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    for eid, name in (("vacuum.roomba", "status_ha_vacuum.json"), ("vacuum.valetudo_robot", "status_mqtt_suggest.json")):
        assert _pick(h, vs, eid).describe(None) == _fixture(name)["driver"], eid


def test_its_map_and_place_once_imported_from_a_camera_on_its_device(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    valetudo_mqtt_robot(h, reg)
    FakeHaVacuum(h, reg)
    rows = lambda eid: {r["feature"]: (r["state"], r["why"], r["link"]) for r in _pick(h, vs, eid).describe(
        vs.data["link"])["rows"]}
    vs.data["link"] = {"enabled": False, "map_id": "m1", "floor_id": "main", "read": "camera_png",
                       "ref": "camera.valetudo_robot_map_data", "format": "valetudo", "to_m": [0.01, 0, 0, 0, 0.01, 0]}
    r = rows("vacuum.valetudo_robot")
    assert r["map"] == ("yes", None, None) and r["live"] == ("step", "live_off", "padspan:import")
    assert r["runs"] == ("step", "give_address", None)
    vs.data["link"]["enabled"] = True
    assert rows("vacuum.valetudo_robot")["live"] == ("yes", None, None)
    # Another robot's camera: this robot's map is not imported.
    assert rows("vacuum.roomba")["map"] == ("no", "no_map_in_ha", None)
    # A link that names it (the import's vacuum entity), from a camera elsewhere (a camera with no device).
    vs.data["link"].update(read="camera_attrs", ref="camera.xiaomi_cloud_map", vacuum_entity="vacuum.roomba")
    assert rows("vacuum.roomba")["map"] == ("yes", None, None) and rows("vacuum.roomba")["live"] == ("yes", None, None)
    # No buttons at all: a ✗ with nothing more to say.
    FakeHaVacuum(h, reg, "vacuum.bare", name="Bare", device_id="b1", features=VF.STATE)
    assert rows("vacuum.bare")["controls"] == ("no", None, None)


FEATURES = ("controls", "map", "live", "runs", "find", "wifi_stop", "wifi_moving")
WHY = {"no": {None, "no_position_in_ha", "no_goto_in_ha", "no_map_in_ha", "no_wifi_in_ha"},
       "step": {"import_map", "map_not_ready", "live_off", "give_address", "needs_custom_map", "first_run",
                "needs_extractor"},
       "yes": {None}}


def test_every_row_is_of_the_closed_lists_the_ui_words(monkeypatch):
    """Rows of every feature, in order, each state, why and link from contracts §6.2's lists (the UI lane's
    tests/test_robot_ui_codes.py words the same lists), whatever the robot and its link."""
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    FakeHaVacuum(h, reg, "vacuum.bare", name="Bare", device_id="b1", features=VF.STATE, battery_sensor=False)
    # Roborocks: one with Roborock Custom Map's image on its device (rcm/image.py), one without (the HACS hint).
    FakeHaVacuum(h, reg, "vacuum.s7", name="S7", platform="roborock", device_id="rr1")
    reg.add("image.s7_home_custom", "roborock_custom_map", "rr1_custom_map_Home", "rr1")
    h.states.set("image.s7_home_custom", "2026-12-01T10:00:00+00:00", {"calibration_points": []})
    FakeHaVacuum(h, reg, "vacuum.s8", name="S8", platform="roborock", device_id="rr2")
    cam = {"map_id": "m1", "floor_id": "main", "read": "camera_png", "ref": "camera.valetudo_robot_map_data",
           "format": "valetudo", "to_m": [0.01, 0, 0, 0, 0.01, 0]}
    img = {"map_id": "m1", "floor_id": "main", "read": "camera_attrs", "ref": "image.s7_home_custom", "format": "attrs",
           "to_m": [0.001, 0, 0, 0, 0.001, 0]}
    links = {"step": (rh.IMPORT_LINK, rh.CUSTOM_MAP_LINK, rh.EXTRACTOR_LINK)}
    for lk in (None, {**cam, "enabled": False}, {**cam, "enabled": True}, {**cam, "vacuum_entity": "vacuum.roomba"},
               {**img, "enabled": True}):
        vs.data["link"] = lk
        for eid in ("vacuum.roomba", "vacuum.valetudo_robot", "vacuum.bare", "vacuum.s7", "vacuum.s8"):
            rows = _pick(h, vs, eid).describe(lk)["rows"]
            # Valetudo over MQTT also has the Beacon improvement program's row, at its own address (2026-12-01), and
            # naming its rooms, which only its address can do (2026-12-06, brief 2026-12-05 item 2).
            assert [r["feature"] for r in rows] == list(FEATURES) + (["beacon", "names"] if eid == "vacuum.valetudo_robot"
                                                                     else [])
            for r in rows:
                assert set(r) == {"feature", "state", "why", "link", "note"} and r["note"] is None
                assert r["why"] in WHY[r["state"]], r
                assert r["link"] is None or r["link"] in links.get(r["state"], ()), r
                # The HACS page only with its hint, and that hint only where its map is missing.
                hint = (eid, r["feature"]) == ("vacuum.s8", "map")
                assert (r["link"] == rh.CUSTOM_MAP_LINK) is hint and (r["why"] == "needs_custom_map") is hint, (eid, r)
                # A Roborock's runs and Find mistakes: the map extractor's camera (robot_zones), never Custom Map's
                # picture, which says nothing of where it is.
                runs = eid in ("vacuum.s7", "vacuum.s8") and r["feature"] in ("runs", "find")
                assert (r["link"] == rh.EXTRACTOR_LINK) is runs and (r["why"] == "needs_extractor") is runs, (eid, r)


# ── the picker ──────────────────────────────────────────────────────────────

def test_the_picker_lists_every_vacuum_best_supported_first(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    FakeHaVacuum(h, reg, "vacuum.roborock_s8", name="Roborock S8", platform="roborock", device_id="7e8f9a0b",
                 manufacturer="Roborock")
    valetudo_mqtt_robot(h, reg)
    FakeHaVacuum(h, reg, "vacuum.mova_p10", name="MOVA P10 Pro Ultra", platform="dreame_vacuum", device_id="5f0c1d2e",
                 manufacturer="Dreame")
    robots = rh.vacuum_entities(h)
    want = {r["entity_id"]: r for r in _fixture("status_unset.json")["robots"]}
    assert robots[0] == want["vacuum.mova_p10"]                         # room location runs first (the Dreame family)
    assert robots[1] == want["vacuum.valetudo_robot"]                   # then map and live place
    assert robots[-1] == want["vacuum.roomba"]
    assert [r["entity_id"] for r in robots] == ["vacuum.mova_p10", "vacuum.valetudo_robot", "vacuum.roborock_s8",
                                                "vacuum.roomba"]          # then card only, by name
    # The picker and the card agree on the tier.
    assert rh.driver_for_entity(h, vs, "vacuum.mova_p10").describe(None)["tier"] == "runs"
    assert rob.log == [] and h.services.calls == []


# ── the commands ────────────────────────────────────────────────────────────

def test_picking_a_robot_takes_only_a_vacuum_home_assistant_has(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    FakeHaVacuum(h, reg)
    h.states.set("switch.kitchen", "on")
    for bad in ("switch.kitchen", "vacuum.gone", "camera.roomba_map"):
        conn = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, entity=bad))
        assert conn.error == ("not_vacuum", "Pick one of Home Assistant's vacuum entities"), bad
        assert "entity" not in vs.data["robot"]
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, entity=" vacuum.roomba "))
    assert conn.error is None and vs.data["robot"]["entity"] == "vacuum.roomba"
    assert conn.result["driver"]["entity_id"] == "vacuum.roomba" and conn.result["state"]["status"] == "docked"
    vs.store.async_save.assert_awaited()
    assert got.count("robot_drv:picked") == 1
    # "" forgets it: nothing set up again, so the next read with the rooms lists the robots.
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, entity=""))
    assert "entity" not in vs.data["robot"] and "driver" not in conn.result and conn.result["state"] is None
    assert got.count("robot_drv:picked") == 1
    assert rob.log == [] and h.services.calls == []                      # picking sends nothing to anything


def test_valetudo_over_mqtt_given_its_own_address_is_counted_and_then_the_address_wins(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, entity="vacuum.roomba"))
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, url="http://192.168.1.77"))
    assert "robot_drv:mqtt_address_used" not in got                      # a Roomba: not a robot running Valetudo
    vs.data["robot"]["url"] = ""
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, entity="vacuum.valetudo_robot"))
    conn = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, url="http://valetudo-robot.local"))
    assert got.count("robot_drv:mqtt_address_used") == 1
    # From now on it is a Valetudo robot at its address: today's card, today's requests.
    assert "driver" not in conn.result and conn.result["robot"]["url"] == "http://valetudo-robot.local"
    assert conn.result["state"]["status"] == "docked" and rob.log[-1] == ("GET", vr.ATTRS_PATH, None)
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, url=""))                 # clearing it counts nothing
    assert got.count("robot_drv:mqtt_address_used") == 1


def test_the_status_of_a_robot_through_home_assistant(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    _pick(h, vs)
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    want = _fixture("status_ha_vacuum.json")
    assert r["driver"] == want["driver"] and r["state"] == want["state"]
    assert not {"robots", "rooms", "map_check", "rooms_error"} & set(r)  # card tier: no runs, so no map read
    assert set(r["robot"]) == {"url", "auth", "level", "level_picked", "applied", "wifi_moving", "wifi_moving_n"}   # out["robot"] as today
    # Unavailable: said in the state, as an unreachable robot's is, and the driver block still there.
    h.states.set("vacuum.roomba", "unavailable")
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert r["state"] == {"error": "unavailable", "text": "Home Assistant says the robovac is unavailable"}
    assert r["driver"]["entity_id"] == "vacuum.roomba"
    assert rob.log == [] and h.services.calls == []


def test_with_nothing_set_up_the_status_lists_home_assistants_robots_with_the_rooms(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert [x["entity_id"] for x in r["robots"]] == ["vacuum.valetudo_robot", "vacuum.roomba"]
    assert r["state"] is None and "driver" not in r
    assert "robots" not in asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result    # the plain poll reads nothing
    assert rob.log == [] and h.services.calls == []


def test_start_pause_and_dock_from_the_card_through_home_assistant(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeHaVacuum(h, reg, features=VF.START | VF.RETURN_HOME | VF.STATE)
    _pick(h, vs)
    conn = asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start"))
    assert conn.error is None and conn.result == {"ok": True}
    assert [(c["service"], c["context"]) for c in h.services.calls] == [("start", CTX)]
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="pause")).error[0] == "not_supported"

    def offline(data):
        raise HaError("The robot is offline")
    h.services.handlers[("vacuum", "return_to_base")] = offline
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="home")).error[0] == "ha_refused"
    # Not while a run goes; not while Home Assistant says it is unavailable; nothing sent either time.
    n = len(h.services.calls)
    eng = vr.engine(h, vs)
    eng._task = SimpleNamespace(done=lambda: False)
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start")).error == ("busy", "Stop the run first")
    eng._task = None
    vac.set("unavailable")
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start")).error[0] == "unavailable"
    assert len(h.services.calls) == n and rob.log == []
    # With nothing picked and no address: today's refusal.
    vs.data["robot"].pop("entity")
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start")).error[0] == "no_address"


# ── the report: the market and add-on use ───────────────────────────────────

def test_robot_vacuums_by_integration_in_the_market_and_its_buttons_as_add_on_use(monkeypatch):
    from tests.test_addon_insights import _registry_house
    h = _registry_house(monkeypatch)
    S = lambda eid: SimpleNamespace(entity_id=eid, attributes={})
    plats = {"vacuum.p10": "dreame_vacuum", "vacuum.neato": "neato", "vacuum.nobody": None,
             **{f"vacuum.rr{i}": "roborock" for i in range(120)}}
    vacs = [S(e) for e in plats]
    old = h.states.async_all
    h.states = SimpleNamespace(get=lambda eid, default=None: default,
                               async_all=lambda domain=None: vacs if domain == "vacuum" else old(domain))
    from homeassistant.helpers import entity_registry as _er
    monkeypatch.setattr(_er, "async_get", lambda hass: SimpleNamespace(
        async_get=lambda eid: SimpleNamespace(platform=plats.get(eid), device_id=None, unique_id="x") if eid in plats
        else None), raising=False)
    m = A.market(h, {}, {})
    assert m["vacuum_by"] == {"dreame_vacuum": 1, "other": 2, "roborock": A.CAP} and m["vacuum"] == A.CAP
    A.check({"licence": "free", "market": m})
    for bad in ({"neato": 1}, {"roborock": A.CAP + 1}, {"roborock": True}, ["roborock"]):
        with pytest.raises(ValueError):
            A.check({"licence": "free", "market": {"vacuum_by": bad}})
    for w in ("control_start", "control_pause", "control_home"):
        assert A.used_words({}, {f"robot_drv:{w}": 1}, False) == ["vacuum"], w
    assert A.used_words({}, {"robot_drv:control_failed": 1, "robot_drv:picked": 1}, False) == []


def test_the_driver_words_are_counts_only():
    for w in ("kind_ha_vacuum", "kind_valetudo_mqtt", "picked", "mqtt_address_used", "control_start", "control_pause",
              "control_home", "control_failed", "state_unavailable", "plan_robot_map", "plan_padspan_rooms", "map_dock",
              "map_unknown", "map_changed"):
        assert T.event_allowed(f"robot_drv:{w}"), w
    for bad in ("robot_drv:vacuum.roomba", "robot_drv:Roomba", "robot_drv:roomba"):
        assert not T.event_allowed(bad), bad


def test_nothing_here_reaches_a_robot_or_writes_calibration_or_writes_to_home_assistant_but_a_vacuum_service():
    # The Beacon improvement program's modules (robot_beacon*.py) read vacuum_use's tag watch and are held by their
    # own scan (tests/test_robot_beacon_engine.py: no robot_call, no service call, no calibration writer).
    for p in sorted(p for p in CC.glob("robot_*.py") if not p.name.startswith("robot_beacon")):
        src = p.read_text(encoding="utf-8")
        for word in ("robot_call(", "aiohttp", "async_add_point", "async_delete_points", "async_set_weights",
                     "vacuum_use", "fetch_url_json"):
            assert word not in src, (p.name, word)
    src = (CC / "robot_ha.py").read_text(encoding="utf-8")
    # control()'s buttons, the program's pause and resume (never through control() or start()), and a group of rooms
    # through Home Assistant's own room cleaning (clean_areas, 2026-12-01).
    # And one more, the robot's own cleaning-mode select before a clean PadSpan starts (set_start_mode, 2026-12-14):
    # only the select on the picked vacuum's device (prof companions), held in tests/test_never_touches_others.py.
    assert src.count("services.async_call(") == 2 and src.count("self._service(") == 3
    assert '"select", "select_option", {"entity_id": sel, "option": opt}' in src
    assert 'if not sel or sel not in self.prof["companions"]["entities"] or not opt or' in src
    assert 'self._service("vacuum", svc, context=context)' in src
    assert 'self._service("vacuum", service, context=context)' in src
    assert 'self._service("vacuum", AREA_SERVICE, {AREA_ARG: [str(a) for a in area_ids]}, context=context)' in src
    assert 'data = {**(data or {}), "entity_id": self.entity_id}' in src     # only ever the robot picked


# ── planning on PadSpan's rooms, and the rooms' witness (plan §3.7) ─────────

def _poly(x0, y0, x1, y1, floor="main"):
    return {"type": "poly", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "floor_id": floor}


ROOMS = {
    "Kitchen": _poly(0, 0, 4, 4),
    "Hall": _poly(4, 0, 8, 4),                         # shares the Kitchen's wall at x = 4
    "Closet": _poly(0, 4, 0.6, 4.6),                   # too small for a spot 0.4 m from every wall
    "Round": {"type": "circle", "cx_m": 10.5, "cy_m": 2.0, "r_m": 1.5, "floor_id": "main"},
    "Bedroom": _poly(0, 0, 4, 4, floor="upper"),       # another floor
    "Broken": {"type": "poly", "points_m": [[0, 0], [1, 1]], "floor_id": "main"},
}
DOCK = {"x_m": 7.5, "y_m": 3.5}                        # in the Hall


def test_padspans_rooms_as_a_robot_map_for_the_one_planner():
    vmap, (ox, oy) = rh.rooms_vmap(ROOMS, "main", DOCK)
    plan = vr.plan_spots(vmap)
    assert plan["rooms"] == ["Kitchen", "Hall", "Closet", "Round"] and plan["small"] == ["Closet"]
    assert {s["room"] for s in plan["spots"]} == {"Kitchen", "Hall", "Round"}
    for s in plan["spots"]:
        x, y = (s["x"] + ox) / 100, (s["y"] + oy) / 100                  # world metres
        assert subzones.depth_m(ROOMS[s["room"]], x, y) >= vr.WALL_CLEAR_M - rh.PIXEL_CM / 100, s
    # Room by room from the dock: the Hall first, each room's spots together.
    order = [s["room"] for s in plan["spots"]]
    runs = [r for i, r in enumerate(order) if i == 0 or order[i - 1] != r]
    assert runs[0] == "Hall" and sorted(runs) == ["Hall", "Kitchen", "Round"]
    assert {s["room"] for s in vr.plan_spots(vmap, "Kitchen")["spots"]} == {"Kitchen"}
    assert vr.plan_spots(vmap, "Closet") == {"spots": [], "rooms": plan["rooms"], "small": ["Closet"]}
    assert vmap["entities"] == [{"__class": "PointMapEntity", "type": "charger_location", "metaData": {},
                                 "points": [round(750 - ox), round(350 - oy)]}]


def test_only_the_rooms_the_robot_has_and_a_floor_too_big_or_empty(monkeypatch):
    names = lambda keep: [lay["metaData"]["name"] for lay in rh.rooms_vmap(ROOMS, "main", None, keep)[0]["layers"]
                          if lay["type"] == "segment"]
    assert names([(0.5, 0.5, 3.5, 3.0)]) == ["Kitchen"]                  # its centre in the robot's box
    assert names([(0.5, 0.5, 1.6, 1.6)]) == ["Kitchen"]                  # within 0.5 m of it
    with pytest.raises(vi.VacuumImportError):
        names([(0.5, 0.5, 1.4, 1.4)])                                    # 0.6 m away: no room of the robot's
    assert names([(4.2, 0.2, 7.8, 3.8), (10.0, 1.5, 11.0, 2.5)]) == ["Hall", "Round"]
    assert rh.rooms_vmap(ROOMS, "main", None)[0]["entities"] == []
    with pytest.raises(vi.VacuumImportError):
        rh.rooms_vmap(ROOMS, "basement", None)
    monkeypatch.setattr(vi, "MAX_MASK_PX", 10_000)
    with pytest.raises(vi.VacuumImportError):
        rh.rooms_vmap(ROOMS, "main", None)


def test_spots_on_padspans_rooms_go_to_the_robot_in_its_own_units():
    """The owner's P10 fit (p10align/final.json: 180°, not mirrored, x_m = 7.12 - x_mm/1000, y_m = y_mm/1000 - 6.27):
    each spot, sent in whole millimetres, lands back in its room."""
    lk = {"to_m": [-0.001, 0, 7.12, 0, 0.001, -6.27], "floor_id": "main", "dock": DOCK}
    plan = rh.plan_on_rooms(lk, ROOMS, None)
    assert plan["rooms"] == ["Kitchen", "Hall", "Closet", "Round"] and plan["small"] == ["Closet"]
    for s in plan["spots"]:
        assert isinstance(s["x"], int) and isinstance(s["y"], int)
        x, y = vi._apply(lk["to_m"], s["x"], s["y"])
        assert subzones.depth_m(ROOMS[s["room"]], x, y) >= vr.WALL_CLEAR_M - rh.PIXEL_CM / 100 - 0.001, s
    first = plan["spots"][0]                                             # the one nearest the dock
    assert first["room"] == "Hall" and math.dist(vi._apply(lk["to_m"], first["x"], first["y"]), (7.5, 3.5)) < 1.2
    with pytest.raises(vi.VacuumImportError):
        rh.plan_on_rooms({**lk, "to_m": [0, 0, 0, 0, 0, 0]}, ROOMS, None)


def test_the_robots_rooms_say_whether_its_map_is_the_one_imported():
    to_m = [0.001, 0, 0, 0, 0.001, 0]                  # mm → m
    was = {"1": [2000, 2000], "2": [6000, 2000], "3": [10500, 2000]}
    lk = {"to_m": to_m, "robot_rooms": was}
    assert rh.rooms_check(lk, {1: [2000, 2000], 2: [6000, 2000], 3: [10500, 2000]}) is None          # the same map
    assert rh.rooms_check(lk, {k: [x + 2000, y] for k, (x, y) in was.items()}) == "map_changed"      # 2 m on
    assert rh.rooms_check(lk, {k: [x + 200, y + 200] for k, (x, y) in was.items()}) is None          # 0.4 m of box growth
    # Turned 90° about the dock at (7500, 3500), the dock itself unchanged: the rooms tell.
    turned = {k: [7500 - (y - 3500), 3500 + (x - 7500)] for k, (x, y) in was.items()}
    assert rh.rooms_check(lk, turned) == "map_changed"
    assert rh.rooms_check(lk, {"1": [2000, 2000]}) == "unknown"                          # fewer than two shared
    assert rh.rooms_check({"to_m": to_m}, {"1": [2000, 2000], "2": [6000, 2000]}) == "unknown"   # none at import
    assert rh.rooms_check(lk, {"1": [2000, 2000], "2": None, "9": [0, 0]}) == "unknown"


def test_the_universal_tiers_plan_and_map_check_for_the_kinds_that_run(monkeypatch):
    """HaVacuumDriver.plan / map_changed, which a kind that can run (WP5) inherits: on the robot's own map in
    Valetudo's shape where it gives one, else on PadSpan's rooms; its dock where it has one, else map_unknown."""
    h, vs, reg, rob = _ha(monkeypatch)
    got = _bumps(monkeypatch)
    FakeHaVacuum(h, reg)
    drv = _pick(h, vs)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: ROOMS)
    lk = {"to_m": [0.01, 0, 0, 0, 0.01, 0], "floor_id": "main", "dock": {"x_m": 7.5, "y_m": 3.5}}
    assert asyncio.run(drv.map_changed(lk, _house())) is None
    assert asyncio.run(drv.map_changed({**lk, "dock": {"x_m": 7.0, "y_m": 3.5}}, _house())) == "map_changed"
    assert asyncio.run(drv.map_changed(lk, None)) == "map_unknown"
    assert asyncio.run(drv.plan(lk, _house(), "")) == vr.plan_spots(_house())
    plan = asyncio.run(drv.plan(lk, None, "Kitchen"))
    assert plan == rh.plan_on_rooms(lk, ROOMS, "Kitchen") and {s["room"] for s in plan["spots"]} == {"Kitchen"}
    assert [x for x in got if x.startswith("robot_drv:")] == [
        "robot_drv:map_dock", "robot_drv:map_dock", "robot_drv:map_changed", "robot_drv:map_unknown",
        "robot_drv:plan_robot_map", "robot_drv:plan_padspan_rooms"]
    assert asyncio.run(drv.pose()) is None and asyncio.run(drv.plan_map()) is None
    assert asyncio.run(drv.timer_soon()) is None and not drv.has_wifi()
    assert drv.start_refusal({"status": "docked"}) is None and drv.start_refusal({"status": "cleaning"}) == "robot_busy"
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.goto(1, 2))
    assert e.value.code == "not_supported" and rob.log == [] and h.services.calls == []
