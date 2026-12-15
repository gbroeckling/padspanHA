"""The Beacon improvement program's driver capability, pause_resume (vacuum_run.py, robot_ha.py; contracts §21.4).

The robot is paused in place with its own Pause and resumed with its own Start, never sent anywhere, and never through
control() (those count people's buttons) or start() (a kind's start may stop a held job first, which would end the
very clean the program paused). A Valetudo robot's clean is read from its attributes and its statistics; a robot
through Home Assistant from its vacuum entity's attributes, for free. With the program off, a Valetudo robot is sent
exactly what it was before.
"""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from tests.robot_fakes import FakeBeaconHa, FakeHaVacuum, VacuumEntityFeature as VF, beacon_ha_driver, ha_error
from tests.test_robot_ha import _ha
from tests.test_vacuum_run import _Valetudo, _house_with

BASE = "http://192.168.1.50"
CTX = SimpleNamespace(id="ctx-the-programs-own", user_id=None)


class _ValetudoBeacon(_Valetudo):
    """Valetudo with CurrentStatisticsCapability (time in s, area in cm²) and an operation-mode preset; reset=True
    resets the statistics on start, as a robot that starts a new clean would."""

    def __init__(self, *, stats=True, mode="vacuum", reset=False, **kw):
        super().__init__(**kw)
        self.stats, self.mode, self.reset = stats, mode, reset
        self.area_cm2, self.time_s, self.flag, self.state = 120000.0, 540.0, "zone", "cleaning"

    async def call(self, hass, base, method, path, body=None, auth=None):
        if path == vr.STATS_PATH:
            self.log.append((method, path, body))
            if not self.stats:
                raise vr.RobotError("refused", "The robovac answered HTTP 404")
            return [{"__class": "ValetudoDataPoint", "type": "time", "value": self.time_s},
                    {"__class": "ValetudoDataPoint", "type": "area", "value": self.area_cm2}]
        if path == vr.ATTRS_PATH:
            self.log.append((method, path, body))
            out = [{"__class": "StatusStateAttribute", "value": self.state, "flag": self.flag},
                   {"__class": "BatteryStateAttribute", "level": 71, "flag": "discharging"}]
            if self.mode is not None:
                out.append({"__class": "PresetSelectionStateAttribute", "type": "operation_mode", "value": self.mode})
            return out
        if path == vr.CONTROL_PATH:
            self.log.append((method, path, body))
            self.state = "paused" if body["action"] == "pause" else "cleaning"
            if body["action"] == "start" and self.reset:
                self.area_cm2, self.time_s = 0.0, 0.0
            return None
        return await super().call(hass, base, method, path, body, auth)


def _rest(monkeypatch, **kw):
    rob = _ValetudoBeacon(**kw)
    h, vs, _cal, _ = _house_with(monkeypatch, rob)
    return h, vs, rob, vr.ValetudoRestDriver(h, vs, BASE)


# ── Valetudo REST ───────────────────────────────────────────────────────────

def test_valetudos_pause_and_resume_are_exactly_its_basic_control(monkeypatch):
    h, vs, rob, drv = _rest(monkeypatch)
    assert drv.beacon_pause is True and drv.can_pause_resume() is True
    asyncio.run(drv.pause_job(context=CTX))
    asyncio.run(drv.resume_job(context=CTX))
    assert rob.log == [("PUT", vr.CONTROL_PATH, {"action": "pause"}), ("PUT", vr.CONTROL_PATH, {"action": "start"})]
    assert vr.ValetudoRestDriver(h, vs, "").can_pause_resume() is False


def test_valetudos_job_reads_its_attributes_then_its_statistics(monkeypatch):
    h, vs, rob, drv = _rest(monkeypatch)
    job = asyncio.run(drv.beacon_job())
    assert [p for _m, p, _b in rob.log] == [vr.ATTRS_PATH]
    assert job == {"status": "cleaning", "kind": "clean", "task": "cleaning/zone", "area": None, "time": None,
                   "mode": "vacuum", "active": True, "returning_paused": None, "scheduled": None, "battery": 71,
                   "on_power": False, "error": None}
    rob.log.clear()
    job = asyncio.run(drv.beacon_job(stats=True))
    assert [p for _m, p, _b in rob.log] == [vr.ATTRS_PATH, vr.STATS_PATH]
    assert job["area"] == 12.0 and job["time"] == 540.0               # cm² → m², seconds


def test_a_valetudo_robot_without_statistics_gives_area_and_time_unknown(monkeypatch):
    h, vs, rob, drv = _rest(monkeypatch, stats=False)
    job = asyncio.run(drv.beacon_job(stats=True))
    assert job["area"] is None and job["time"] is None and job["status"] == "cleaning"


@pytest.mark.parametrize("value, mode", [("vacuum", "vacuum"), ("mop", "mop"), ("vacuum_and_mop", "both"),
                                         ("vacuum_then_mop", "both"), (None, "vacuum")])
def test_job_of_reads_the_operation_mode(value, mode):
    attrs = [{"__class": "StatusStateAttribute", "value": "cleaning", "flag": "segment"}]
    if value is not None:
        attrs.append({"__class": "PresetSelectionStateAttribute", "type": "operation_mode", "value": value})
    assert vr.job_of(attrs)["mode"] == mode


@pytest.mark.parametrize("attached, value, mode", [(True, None, "both"), (False, None, "vacuum"),
                                                   (True, "vacuum", "vacuum"), (True, "mop", "mop")])
def test_job_of_reads_a_fitted_mop_on_a_robot_with_no_operation_mode(attached, value, mode):
    """Roborock S5 Max to S8, Dreame 1C or D10S: a mop carriage and no operation mode (Valetudo's
    AttachmentStateAttribute): fitted, it mops as it vacuums. An operation mode, where there is one, says."""
    attrs = [{"__class": "StatusStateAttribute", "value": "cleaning", "flag": "none"},
             {"__class": "AttachmentStateAttribute", "type": "dustbin", "attached": True},
             {"__class": "AttachmentStateAttribute", "type": "mop", "attached": attached}]
    if value is not None:
        attrs.append({"__class": "PresetSelectionStateAttribute", "type": "operation_mode", "value": value})
    assert vr.job_of(attrs)["mode"] == mode


def test_job_of_tells_a_mapping_run_and_a_resumable_job():
    assert vr.job_of([{"__class": "StatusStateAttribute", "value": "cleaning", "flag": "mapping"}])["kind"] == "mapping"
    j = vr.job_of([{"__class": "StatusStateAttribute", "value": "idle", "flag": "resumable"}])
    assert j["kind"] == "other" and j["active"] is True
    j = vr.job_of([{"__class": "StatusStateAttribute", "value": "docked", "flag": "none"}])
    assert j["active"] is False


def test_a_rest_house_with_the_program_off_sends_no_new_request_in_a_whole_clean(monkeypatch):
    """R5: the tick reads the map as it always did; robot_call (every robot request) is never made."""
    h, vs, rob, drv = _rest(monkeypatch)
    vs.data["link"]["enabled"] = True
    monkeypatch.setattr(vi, "licensed", lambda hass: True)
    monkeypatch.setattr(vi, "fetch_url_json", lambda *a: _map(rob))
    for i in range(60):
        rob.pos = (150.0 * 5 - 10 * i, 70.0 * 5)
        asyncio.run(vs.async_tick())
    assert rob.log == []
    assert getattr(vs, "_beacon", None) is not None and vs._beacon.o is None and vs._beacon.r is None


async def _map(rob):
    m = dict(rob.vmap)
    m["entities"] = [e for e in rob.vmap["entities"] if e["type"] != "robot_position"] + [
        {"type": "robot_position", "points": list(rob.pos), "metaData": {"angle": 90}}]
    return m


# ── through Home Assistant ──────────────────────────────────────────────────

def test_home_assistants_pause_and_resume_go_through_the_one_service_call_with_the_programs_context(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeBeaconHa(h, reg)
    vs.data["robot"]["entity"] = vac.entity_id
    drv = beacon_ha_driver(h, vs)
    counted = []
    monkeypatch.setattr(vi, "robot_count", lambda hass, w: counted.append(w))
    asyncio.run(drv.pause_job(context=CTX))
    assert h.states.get(vac.entity_id).state == "paused"
    asyncio.run(drv.resume_job(context=CTX))
    assert h.states.get(vac.entity_id).state == "cleaning"
    assert [(c["domain"], c["service"], c["data"], c["context"]) for c in h.services.calls] == [
        ("vacuum", "pause", {"entity_id": vac.entity_id}, CTX), ("vacuum", "start", {"entity_id": vac.entity_id}, CTX)]
    assert all(c["blocking"] for c in h.services.calls)
    assert not [w for w in counted if w.startswith("control_")]       # people's buttons only
    assert rob.log == []


def test_a_missing_button_is_not_supported_and_a_refusal_is_ha_refused(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeBeaconHa(h, reg, features=VF.START | VF.STATE)
    vs.data["robot"]["entity"] = vac.entity_id
    drv = beacon_ha_driver(h, vs)
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.pause_job(context=CTX))
    assert e.value.code == "not_supported" and h.services.calls == []

    def refuse(data):
        raise ha_error(HomeAssistantError)("The robot said no")
    h.services.handlers[("vacuum", "start")] = refuse
    with pytest.raises(vr.RobotError) as e:
        asyncio.run(drv.resume_job(context=CTX))
    assert e.value.code == "ha_refused"


def test_home_assistants_job_is_read_from_the_vacuums_attributes(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeBeaconHa(h, reg, area=12.0, minutes=9)
    vs.data["robot"]["entity"] = vac.entity_id
    drv = beacon_ha_driver(h, vs)
    job = asyncio.run(drv.beacon_job(stats=True))
    assert job == {"status": "cleaning", "task": "zone_cleaning", "kind": "clean", "area": 12.0, "time": 540.0,
                   "mode": "vacuum", "active": True, "returning_paused": False, "scheduled": False,
                   "battery": 88, "on_power": False, "error": None}
    for word, mode in (("Mopping", "mop"), ("Sweeping and mopping", "both"), ("", None)):
        vac.set("cleaning", cleaning_mode=word)
        assert asyncio.run(drv.beacon_job())["mode"] == mode
    vac.set("cleaning", status="Fast mapping")
    assert asyncio.run(drv.beacon_job())["kind"] == "mapping"
    vac.set("docked", docked=True, started=False, status="Charging")
    j = asyncio.run(drv.beacon_job())
    assert j["on_power"] is True and j["active"] is False and j["kind"] == "other"
    assert h.services.calls == []                                     # reading is free: no service call


def test_can_pause_resume_only_for_a_checked_kind_with_the_job_numbers(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeBeaconHa(h, reg)
    vs.data["robot"]["entity"] = vac.entity_id
    plain = rh.HaVacuumDriver(h, vs, vac.entity_id, rh.profile(h, vac.entity_id))
    assert plain.beacon_pause is False and plain.can_pause_resume() is False
    # A Dreame robot gets the DreameDriver, whose resume is checked (contracts §21.12 hook 3; F1 per install).
    dreame = rh.driver_for_entity(h, vs, vac.entity_id)
    assert dreame.kind == "dreame" and dreame.beacon_pause is True and dreame.can_pause_resume() is True
    drv = beacon_ha_driver(h, vs)
    assert drv.can_pause_resume() is True
    vac.set("cleaning", cleaned_area=None)
    assert drv.can_pause_resume() is False
    vac.set("cleaning", cleaned_area=3.0)
    h.states.set(vac.entity_id, "cleaning", {"supported_features": VF.START | VF.STATE, **vac.attributes})
    assert drv.can_pause_resume() is False                            # no Pause button
    # The universal tier (a Roomba: no job numbers) never pauses.
    FakeHaVacuum(h, reg)
    assert beacon_ha_driver(h, vs, "vacuum.roomba").can_pause_resume() is False
    # The base class never pauses.
    assert vr.RobotDriver(h, vs).can_pause_resume() is False


def test_the_continued_check():
    before = {"status": "cleaning", "task": "zone_cleaning", "area": 12.0, "time": 540.0}
    assert rb._continued(before, {"status": "cleaning", "task": "zone_cleaning", "area": 12.0, "time": 600.0}) is True
    assert rb._continued(before, {"status": "returning", "task": "zone_cleaning", "area": 13.0, "time": 600.0}) is True
    assert rb._continued(before, {"status": "docked", "task": None, "area": None, "time": None}) is True
    assert rb._continued(before, {"status": "cleaning", "task": "zone_cleaning", "area": 0.0, "time": 0.0}) is False
    assert rb._continued(before, {"status": "cleaning", "task": "cleaning", "area": 12.0, "time": 600.0}) is False
    assert rb._continued(before, {"status": "paused", "task": "zone_cleaning", "area": 12.0, "time": 600.0}) is False
    assert rb._continued({**before, "area": None}, {"status": "cleaning"}) is None
    # Heading home or charging, the task word follows the status: still the same job.
    assert rb._continued(before, {"status": "returning", "task": "returning", "area": 12.5, "time": 560.0}) is True
    assert rb._continued(before, {"status": "docked", "task": "charging", "area": 12.5, "time": 560.0}) is True
    v = {"status": "cleaning", "task": "cleaning/zone", "area": 12.0, "time": 540.0}
    assert rb._continued(v, {"status": "returning", "task": "returning/none", "area": 12.0, "time": 560.0}) is True
    assert rb._continued(v, {"status": "cleaning", "task": "cleaning/segment", "area": 12.0, "time": 560.0}) is False
    assert rb._continued({**before, "time": None}, {"status": "cleaning"}) is None


def test_a_job_held_is_paused_or_idle_with_its_job_resumable():
    assert rb._held({"status": "paused", "task": "zone_cleaning"}) is True
    assert rb._held(vr.job_of([{"__class": "StatusStateAttribute", "value": "idle", "flag": "resumable"}])) is True
    for st, flag in (("idle", "none"), ("docked", "none"), ("cleaning", "zone"), ("returning", "none")):
        assert rb._held(vr.job_of([{"__class": "StatusStateAttribute", "value": st, "flag": flag}])) is False
    assert rb._held(None) is False


def test_pause_and_resume_never_stop_never_start_and_never_press_a_button(monkeypatch):
    """WP5's DreameDriver.start() stops a held job first; control() counts people's buttons."""
    h, vs, reg, rob = _ha(monkeypatch)
    vac = FakeBeaconHa(h, reg)
    vs.data["robot"]["entity"] = vac.entity_id
    drv = beacon_ha_driver(h, vs)

    async def boom(*a, **kw):
        raise AssertionError("start() or control() was used")
    monkeypatch.setattr(type(drv), "control", boom, raising=False)
    monkeypatch.setattr(type(drv), "start", boom, raising=False)
    asyncio.run(drv.pause_job(context=CTX))
    asyncio.run(drv.resume_job(context=CTX))
    assert {c["service"] for c in h.services.calls} == {"pause", "start"}
    for fn in (rh.HaVacuumDriver.pause_job, rh.HaVacuumDriver.resume_job, rh.HaVacuumDriver._beacon_call,
               vr.ValetudoRestDriver.pause_job, vr.ValetudoRestDriver.resume_job):
        src = inspect.getsource(fn)
        assert '"stop"' not in src and "self.start(" not in src and "self.control(" not in src and "goto" not in src
