# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Issue #112: a rain sensor is no leak sensor, and an alarm stays while wet.

A WeatherFlow station's "Is Raining" (binary_sensor, device_class moisture,
HACS weatherflow_forecast) set off a "Leak alarm" and its phone notice. The
owner's decisions (2026-12-02): rain sensors are kept out by themselves (the
Atlas's rain sensor, a rain sensor by its integration; never for where a sensor
is) and
an admin can mark any moisture sensor "Not a leak sensor" (undone in
Settings); smoke, gas and CO are never skipped. And the 2 days only end an
alarm once its sensor reads dry: still wet (or no reading) at the 2 days, it
stays, with one "still" notice; its first dry reading ends it.
"""

from __future__ import annotations

import sys
import time
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import homeassistant.helpers as HH
from custom_components.padspan_ha import alert_recipients as AR
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_occupancy as WO
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests.conftest import keep_task

LEAK = "binary_sensor.sink_leak"
RAIN = "binary_sensor.benziger_drive_binary_sensors_is_raining"


# ── A small house ────────────────────────────────────────────────────────────


class _House:
    """Home Assistant enough for flood_latch: states, the four registries, a
    store that keeps what it is given, and every scheduled task kept."""

    def __init__(self, monkeypatch, **settings):
        self.data = {"flood_latches": {}, "emergency_notify": True, **settings}
        self.states_by_id: dict[str, SimpleNamespace] = {}
        self.entities: dict[str, SimpleNamespace] = {}     # entity registry
        self.areas: dict[str, SimpleNamespace] = {}
        self.devices: dict[str, SimpleNamespace] = {}
        self.floors: dict[str, SimpleNamespace] = {}
        self.tasks: list = []
        st = SimpleNamespace(data=self.data)

        async def _set(**kw):
            st.data.update(kw)
        st.async_set = AsyncMock(side_effect=_set)
        self.st = st
        self.hass = SimpleNamespace(
            data={DOMAIN: {DATA_SETTINGS: st}},
            bus=MagicMock(),
            async_create_task=MagicMock(side_effect=lambda coro, *a, **k: self.tasks.append(keep_task(coro))),
            states=SimpleNamespace(get=self.states_by_id.get,
                                   async_all=lambda domain=None: [s for e, s in self.states_by_id.items()
                                                                  if not domain or e.startswith(domain + ".")]),
        )
        monkeypatch.setattr(HH, "entity_registry", SimpleNamespace(
            async_get=lambda h: SimpleNamespace(async_get=self.entities.get)), raising=False)
        monkeypatch.setattr(HH, "device_registry", SimpleNamespace(
            async_get=lambda h: SimpleNamespace(async_get=self.devices.get)), raising=False)
        monkeypatch.setattr(HH, "area_registry", SimpleNamespace(
            async_get=lambda h: SimpleNamespace(async_get_area=self.areas.get)), raising=False)
        monkeypatch.setattr(HH, "floor_registry", SimpleNamespace(
            async_get=lambda h: SimpleNamespace(async_get_floor=self.floors.get)), raising=False)

    def sensor(self, eid, state="off", dc="moisture", platform="zha", area=None, translation_key=None,
               unique_id="u", name="Sink leak sensor", device=None):
        self.states_by_id[eid] = SimpleNamespace(entity_id=eid, state=state,
                                                 attributes={"device_class": dc, "friendly_name": name})
        self.entities[eid] = SimpleNamespace(platform=platform, area_id=area, device_id=device,
                                             translation_key=translation_key, unique_id=unique_id, disabled_by=None)

    def area(self, area_id, name, floor_id=None):
        self.areas[area_id] = SimpleNamespace(id=area_id, name=name, floor_id=floor_id)

    def turn(self, eid, state):
        old = SimpleNamespace(**vars(self.states_by_id[eid]))
        self.states_by_id[eid].state = state
        FL._on_state_changed(self.hass, SimpleNamespace(data={"old_state": old, "new_state": self.states_by_id[eid]}))

    async def run(self):
        while self.tasks:
            await self.tasks.pop(0)


@pytest.fixture
def counted(monkeypatch):
    """The leak rule's counts; the alarm notice's own count (house_notice:*, its sender's) is not one of them."""
    out: list[str] = []
    monkeypatch.setattr(T, "bump", lambda hass, event, n=1: event.startswith("house_notice:") or out.append(event) or True)
    return out


@pytest.fixture
def notices(monkeypatch):
    """Every notice sent, as (title, message); the 2-day timer recorded, never run."""
    out: list = []

    async def _send(hass, preferred, email, title, message, context=None, link=""):
        out.append((title, message))
        return "notify.phone"
    monkeypatch.setattr(PC, "async_send_follow_notify", _send)
    monkeypatch.setattr(AR, "notice_places", lambda hass, kind="alarm": [("notify.phone", "")])     # where the house's notices go
    monkeypatch.setattr(AR, "house_saved", lambda hass: True)     # a house saved since the update
    monkeypatch.setattr(WO, "_entity_area_name", lambda hass, eid: "Kitchen")
    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_call_later = MagicMock(side_effect=lambda hass, delay, cb: MagicMock())
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    return out


# ── 1. Rain sensors are kept out by themselves ───────────────────────────────


async def test_issue_112s_weatherflow_rain_sensor_is_no_leak(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(RAIN, platform="weatherflow_forecast", unique_id="12345 is_raining", area="roof")
    h.area("roof", "Roof")
    h.turn(RAIN, "on")
    await h.run()
    assert h.data["flood_latches"] == {} and notices == []
    assert counted == ["leak_skipped_weather_platform"]


@pytest.mark.parametrize("platform,tkey,uid,skipped", [
    ("velux", "rain_sensor", "x", True),
    ("ecowitt", None, "GW2000A-srain_piezo", True),
    ("ecowitt", None, "GW2000A-leak_ch1", False),            # the WH55: a real leak
    ("homematicip_cloud", "raining", "x", True),
    ("homematicip_cloud", None, "x", False),                 # its water sensor: a real leak
    ("rachio", "rain", "x", True),
    ("hydrawise", "rain_sensor", "x", True),
    ("ambient_station", "leak_detector_1", "x", False),      # leak detectors only
    ("zha", None, "x", False),
])
async def test_rain_sensors_by_integration_and_real_leaks_beside_them(monkeypatch, counted, platform, tkey, uid, skipped):
    h = _House(monkeypatch, emergency_notify=False)
    h.sensor(LEAK, platform=platform, translation_key=tkey, unique_id=uid)
    h.turn(LEAK, "on")
    await h.run()
    assert (LEAK not in h.data["flood_latches"]) is skipped
    assert counted == (["leak_skipped_weather_platform"] if skipped else [])


async def test_the_atlas_rain_sensor_is_no_leak(monkeypatch, counted):
    h = _House(monkeypatch, atlas_weather_rain_entity=RAIN)
    h.sensor(RAIN)
    h.turn(RAIN, "on")
    await h.run()
    assert h.data["flood_latches"] == {} and counted == ["leak_skipped_rain_entity"]


@pytest.mark.parametrize("area_name,floor_id,floor_name,on_device", [
    ("Shed", "outside", None, False),     # the owner's: a real leak sensor in a shed on a floor named Outside
    ("Deck", "f1", "Garden", False),
    ("Outside", None, None, False),
    ("Shed", "outside", None, True),      # its area from its device (a weather station's WH55, say)
])
async def test_a_moisture_sensor_in_an_outdoor_area_or_floor_is_counted(monkeypatch, counted, notices,
                                                                       area_name, floor_id, floor_name, on_device):
    """The owner, 2026-12-02 (round 2): no outdoor rule. Where a sensor is says nothing; only the Atlas's rain
    sensor and the verified rain platforms are left out by themselves."""
    h = _House(monkeypatch)
    if on_device:
        h.devices["station"] = SimpleNamespace(area_id="a1")
        h.sensor(LEAK, device="station")
    else:
        h.sensor(LEAK, area="a1")
    h.area("a1", area_name, floor_id)
    if floor_name:
        h.floors[floor_id] = SimpleNamespace(floor_id=floor_id, name=floor_name)
    assert FL.not_counted(h.hass, LEAK, "moisture") is None
    h.turn(LEAK, "on")
    await h.run()
    assert FL.is_active(h.data["flood_latches"][LEAK]) and [t for t, _ in notices] == ["PadSpan: Leak alarm"]
    assert counted == []


async def test_indoors_a_leak_still_latches(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK, area="k")
    h.area("k", "Kitchen", "ground")
    h.floors["ground"] = SimpleNamespace(name="Ground floor")
    h.turn(LEAK, "on")
    await h.run()
    assert FL.is_active(h.data["flood_latches"][LEAK]) and [t for t, _ in notices] == ["PadSpan: Leak alarm"]
    assert counted == []


@pytest.mark.parametrize("dc", ["smoke", "gas", "carbon_monoxide"])
async def test_smoke_gas_and_co_are_never_skipped(monkeypatch, counted, dc):
    eid = "binary_sensor.alarm"
    h = _House(monkeypatch, atlas_weather_rain_entity=eid, leak_not_sensors=[eid], emergency_notify=False)
    h.sensor(eid, dc=dc, platform="weatherflow_forecast", area="a1")
    h.area("a1", "Outside", "outside")
    assert FL.not_counted(h.hass, eid, dc) is None
    h.turn(eid, "on")
    await h.run()
    assert FL.is_active(h.data["flood_latches"][eid]) and counted == []


# ── 2. "Not a leak sensor", and Count it again ──────────────────────────────


async def _settings_set(h, admin=True, **msg):
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin, id="u", name="Someone")
    await WS.ws_settings_set(h.hass, conn, {"id": 1, "type": "padspan_ha/settings_set", **msg})
    return conn


def _real_store(h):
    """A real SettingsStore (its merge and its checks) on the house's data, saving nowhere."""
    from custom_components.padspan_ha.settings_store import SettingsStore

    async def _save(_data):
        return None
    st = SettingsStore.__new__(SettingsStore)
    st.data = {**DEFAULT_SETTINGS, **h.data}
    st.store = SimpleNamespace(async_save=_save)
    h.hass.data[DOMAIN][DATA_SETTINGS] = st
    h.st = st
    return st


async def test_not_a_leak_sensor_clears_its_alarm_quietly_and_count_it_again_undoes_it(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK)
    h.sensor("binary_sensor.smoke", dc="smoke")
    st = _real_store(h)
    now = time.time()
    st.data["flood_latches"] = {LEAK: {"triggered_at": now - 60, "expires_at": now + 3600, "notified": True,
                                       "end_said": False}}
    conn = await _settings_set(h, leak_sensor_choice={"entity_id": LEAK, "choice": "not_leak"})
    assert not conn.send_error.called, conn.send_error.call_args
    # Its alarm gone at once, and no "cleared" notice.
    assert st.data["leak_not_sensors"] == [LEAK]
    assert LEAK not in st.data["flood_latches"] and notices == []
    assert counted == ["leak_not_sensor_set"]
    assert FL.not_counted(h.hass, LEAK, "moisture") == "not_sensor"
    # The same choice again changes nothing and counts nothing.
    await _settings_set(h, leak_sensor_choice={"entity_id": LEAK, "choice": "not_leak"})
    assert st.data["leak_not_sensors"] == [LEAK] and counted == ["leak_not_sensor_set"]
    # It going wet now makes no alarm, and is not counted as a skip (the person chose it).
    h.turn(LEAK, "on")
    await h.run()
    assert LEAK not in st.data["flood_latches"] and counted == ["leak_not_sensor_set"]
    # Count it again (Settings) while it reads wet: a leak sensor once more, and its alarm at once.
    await _settings_set(h, leak_sensor_choice={"entity_id": LEAK, "choice": "auto"})
    assert st.data["leak_not_sensors"] == [] and counted[-1] == "leak_not_sensor_undo"
    assert FL.is_active(st.data["flood_latches"][LEAK]) and [t for t, _ in notices] == ["PadSpan: Leak alarm"]


async def test_a_choice_is_one_change_to_the_lists_as_stored(monkeypatch, counted):
    """Review of #112: the panel sends one sensor's choice, never a whole list
    from its own copy (up to 30 s old), so a stale write cannot re-silence a
    sensor just counted again. Smoke, gas and CO never take a choice but auto."""
    h = _House(monkeypatch)
    h.sensor(LEAK)
    h.sensor(RAIN)
    h.sensor("binary_sensor.smoke", dc="smoke")
    st = _real_store(h)
    st.data["leak_not_sensors"] = [RAIN, "binary_sensor.gone"]
    await _settings_set(h, leak_sensor_choice={"entity_id": LEAK, "choice": "not_leak"})
    assert st.data["leak_not_sensors"] == [RAIN, "binary_sensor.gone", LEAK]
    await _settings_set(h, leak_sensor_choice={"entity_id": "binary_sensor.gone", "choice": "auto"})
    assert st.data["leak_not_sensors"] == [RAIN, LEAK], "a sensor missing for now can still be counted again"
    await _settings_set(h, leak_sensor_choice={"entity_id": RAIN, "choice": "count"})
    assert st.data["leak_not_sensors"] == [LEAK] and st.data["leak_count_anyway"] == [RAIN], "in one list at most"
    for bad in ({"entity_id": "binary_sensor.smoke", "choice": "not_leak"}, {"entity_id": "binary_sensor.smoke", "choice": "count"},
                {"entity_id": LEAK, "choice": "maybe"}, {"entity_id": "light.x", "choice": "auto"}, {"choice": "auto"}):
        await _settings_set(h, leak_sensor_choice=bad)
    assert st.data["leak_not_sensors"] == [LEAK] and st.data["leak_count_anyway"] == [RAIN]
    assert counted == ["leak_not_sensor_set", "leak_not_sensor_undo", "leak_not_sensor_undo", "leak_count_anyway_set"]
    assert "leak_not_sensors" not in {str(getattr(k, "schema", k)) for k in WS.ws_settings_set.ws_schema}


async def test_only_an_administrator_chooses(monkeypatch, counted):
    h = _House(monkeypatch)
    h.sensor(LEAK)
    st = _real_store(h)
    for choice in ("not_leak", "count", "auto"):
        conn = await _settings_set(h, admin=False, leak_sensor_choice={"entity_id": LEAK, "choice": choice})
        conn.send_error.assert_called_once_with(1, "unauthorized",
                                                "Only an administrator can choose which sensors count as leak sensors")
    assert st.data["leak_not_sensors"] == [] and st.data["leak_count_anyway"] == [] and counted == []


def test_the_keys_are_in_the_schema_and_the_store():
    assert "leak_sensor_choice" in {str(getattr(k, "schema", k)) for k in WS.ws_settings_set.ws_schema}
    assert DEFAULT_SETTINGS["leak_not_sensors"] == [] and DEFAULT_SETTINGS["leak_count_anyway"] == []


async def test_count_it_as_a_leak_sensor_beats_every_automatic_rule(monkeypatch, counted, notices):
    """Review of #112: the owner's choice overrides the Atlas's rain sensor and the platform rule."""
    h = _House(monkeypatch, atlas_weather_rain_entity="binary_sensor.atlas_rain")
    h.sensor("binary_sensor.atlas_rain")
    h.sensor(RAIN, platform="weatherflow_forecast")
    st = _real_store(h)
    for eid, why in (("binary_sensor.atlas_rain", "rain_entity"), (RAIN, "weather_platform")):
        assert FL.not_counted(h.hass, eid, "moisture") == why
        await _settings_set(h, leak_sensor_choice={"entity_id": eid, "choice": "count"})
        assert FL.not_counted(h.hass, eid, "moisture") is None, eid
    from custom_components.padspan_ha.ws_common import _get_settings
    assert not any("not_counted" in r for r in _get_settings(h.hass)["flood_latches"].values())
    h.turn(RAIN, "on")
    await h.run()
    assert FL.is_active(st.data["flood_latches"][RAIN])
    # Back to automatic: a weather integration's rain sensor again (its alarm already on stays until it ends or is reset).
    await _settings_set(h, leak_sensor_choice={"entity_id": RAIN, "choice": "auto"})
    assert FL.not_counted(h.hass, RAIN, "moisture") == "weather_platform"
    assert FL.is_active(st.data["flood_latches"][RAIN])
    assert counted.count("leak_count_anyway_set") == 2 and counted.count("leak_count_anyway_undo") == 1


async def test_another_rain_sensor_chosen_while_the_old_one_reads_wet_latches_it(monkeypatch, counted, notices):
    """Review of #112: the Atlas's old rain sensor is a leak sensor again; reading wet, its alarm comes at once."""
    h = _House(monkeypatch, atlas_weather_rain_entity="binary_sensor.atlas_rain")
    h.sensor("binary_sensor.atlas_rain", state="on")
    h.sensor("binary_sensor.other_rain", state="off")
    st = _real_store(h)
    await _settings_set(h, atlas_weather_rain_entity="binary_sensor.other_rain")
    assert FL.is_active(st.data["flood_latches"]["binary_sensor.atlas_rain"])
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm"]


# ── 3. The panel is told ─────────────────────────────────────────────────────


def test_the_panel_gets_each_moisture_sensor_that_is_no_leak(monkeypatch):
    h = _House(monkeypatch, atlas_weather_rain_entity="binary_sensor.atlas_rain", leak_not_sensors=["binary_sensor.wc"])
    h.sensor(RAIN, platform="weatherflow_forecast")
    h.sensor("binary_sensor.atlas_rain")
    h.sensor("binary_sensor.wc")
    h.sensor("binary_sensor.deck", area="d")          # outdoors: counted all the same
    h.area("d", "Deck", "outside")
    h.sensor(LEAK)
    h.sensor("binary_sensor.smoke", dc="smoke", platform="weatherflow_forecast")
    old = {"triggered_at": 1.0, "expires_at": 2.0}
    h.data["flood_latches"] = {RAIN: old}
    from custom_components.padspan_ha.ws_common import _get_settings
    got = _get_settings(h.hass)["flood_latches"]
    assert got == {
        RAIN: {**old, "not_counted": "weather_platform"},
        "binary_sensor.atlas_rain": {"not_counted": "rain_entity"},
        "binary_sensor.wc": {"not_counted": "not_sensor"},
    }
    assert h.data["flood_latches"] == {RAIN: old}, "the store itself is never written with it"


# ── 4. Kept while wet ────────────────────────────────────────────────────────


def _due(h, eid=LEAK, **extra):
    now = time.time()
    rec = {"triggered_at": now - FL.ACTIVE_WINDOW_S - 5, "expires_at": now - 5, "notified": True, "end_said": False,
           **extra}
    h.data["flood_latches"][eid] = rec
    return rec


async def test_still_wet_at_two_days_stays_says_so_once_and_ends_when_dry(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK, state="on")
    rec = _due(h)
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    held = h.data["flood_latches"][LEAK]
    assert held["held"] is True and held["still_said"] is True and FL.is_active(held)
    assert notices == [("PadSpan: Leak alarm still on",
                        "Leak alarm from Sink leak sensor in the Kitchen: after 2 days the sensor still reads wet, "
                        "so the Atlas keeps showing it. It ends when the sensor reads dry, or when you reset it in the Atlas.")]
    assert counted == ["alarm_still_wet_kept"]
    # The timer again, and a restart: nothing more is said.
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    FL.async_setup_flood_latch(h.hass)
    await h.run()
    assert LEAK in h.hass.data[DOMAIN][FL._DATA_TIMERS]
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert len(notices) == 1 and counted == ["alarm_still_wet_kept"]
    # Still wet, it goes off and on: the original time stays (ISA-18.2).
    h.turn(LEAK, "on")
    await h.run()
    assert h.data["flood_latches"][LEAK]["triggered_at"] == rec["triggered_at"]
    # It reads dry: the alarm ends, with the ended notice, once.
    h.turn(LEAK, "off")
    await h.run()
    done = h.data["flood_latches"][LEAK]
    assert done["end_said"] is True and "held" not in done and not FL.is_active(done)
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm still on", "PadSpan: Leak alarm ended"]
    assert "the sensor reads dry again" in notices[1][1]
    h.turn(LEAK, "off")
    FL.async_stop_flood_latch(h.hass)
    FL.async_setup_flood_latch(h.hass)
    await h.run()
    assert len(notices) == 2 and LEAK not in h.hass.data[DOMAIN].get(FL._DATA_TIMERS, {})
    # Wet again later: a new alarm.
    h.turn(LEAK, "on")
    await h.run()
    assert h.data["flood_latches"][LEAK]["triggered_at"] > rec["triggered_at"] and notices[-1][0] == "PadSpan: Leak alarm"
    FL.async_stop_flood_latch(h.hass)


@pytest.mark.parametrize("state", ["unavailable", "unknown"])
async def test_no_reading_at_two_days_is_not_dry(monkeypatch, counted, notices, state):
    h = _House(monkeypatch)
    h.sensor(LEAK, state=state)
    rec = _due(h)
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert FL.is_active(h.data["flood_latches"][LEAK])
    assert "after 2 days the sensor gives no reading" in notices[0][1]


async def test_dry_at_two_days_ends_as_before(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK, state="off")
    rec = _due(h)
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert not FL.is_active(h.data["flood_latches"][LEAK])
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended"] and "after 2 days without a reset" in notices[0][1]
    assert counted == []


async def test_smoke_still_going_off_in_its_own_words(monkeypatch, counted, notices):
    eid = "binary_sensor.hall_smoke"
    h = _House(monkeypatch)
    h.sensor(eid, state="on", dc="smoke", name="Hall smoke")
    rec = _due(h, eid)
    await FL._async_ended(h.hass, eid, rec["triggered_at"])
    assert notices[0][0] == "PadSpan: Smoke alarm still on"
    assert "after 2 days the sensor is still going off" in notices[0][1] and "reads clear" in notices[0][1]
    h.turn(eid, "off")
    await h.run()
    assert notices[1][0] == "PadSpan: Smoke alarm ended" and "reads clear again" in notices[1][1]


async def test_without_notices_it_is_still_kept_while_wet(monkeypatch, counted, notices):
    h = _House(monkeypatch, emergency_notify=False)
    h.sensor(LEAK)
    h.turn(LEAK, "on")
    await h.run()
    rec = h.data["flood_latches"][LEAK]
    assert "notified" not in rec and rec["end_said"] is False
    # A restart before the 2 days: its check is scheduled again.
    FL.async_setup_flood_latch(h.hass)
    assert LEAK in h.hass.data[DOMAIN][FL._DATA_TIMERS]
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"] - 0)   # early: rescheduled, nothing changes
    assert "held" not in h.data["flood_latches"][LEAK]
    h.data["flood_latches"][LEAK]["expires_at"] = time.time() - 1
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert h.data["flood_latches"][LEAK]["held"] is True and notices == [] and counted == ["alarm_still_wet_kept"]
    h.turn(LEAK, "off")
    await h.run()
    assert not FL.is_active(h.data["flood_latches"][LEAK]) and notices == []
    FL.async_stop_flood_latch(h.hass)


async def test_a_reset_clears_a_held_alarm_with_its_one_notice(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK, state="on")
    rec = _due(h, held=True, still_said=True)
    assert await FL.async_reset_latch(h.hass, LEAK) is True
    assert LEAK not in h.data["flood_latches"] and [t for t, _ in notices] == ["PadSpan: Leak alarm cleared"]
    assert rec["triggered_at"]


async def test_a_rain_sensor_latched_before_this_shows_until_it_ends_as_any_alarm(monkeypatch, counted, notices):
    """The reporter's: latched (and announced) before 0.38.317. Review of #112: never silently dropped. It
    stays on the Atlas (settings_get keeps the latch beside not_counted) until its 2 days, a new trigger
    changes nothing, and it ends then with its ended notice, not held while it rains."""
    h = _House(monkeypatch)
    h.sensor(RAIN, state="on", platform="weatherflow_forecast")
    now = time.time()
    rec = {"triggered_at": now - 3600, "expires_at": now + 3600, "notified": True}
    h.data["flood_latches"][RAIN] = rec
    from custom_components.padspan_ha.ws_common import _get_settings
    sent = _get_settings(h.hass)["flood_latches"][RAIN]
    assert sent["not_counted"] == "weather_platform" and sent["expires_at"] == rec["expires_at"]
    h.turn(RAIN, "off")
    h.turn(RAIN, "on")
    await h.run()
    assert h.data["flood_latches"][RAIN] == rec
    rec["expires_at"] = now - 1
    await FL._async_ended(h.hass, RAIN, rec["triggered_at"])
    assert h.data["flood_latches"][RAIN]["end_said"] is True and not FL.is_active(h.data["flood_latches"][RAIN])
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended"]


async def test_an_old_record_without_a_notice_is_left_to_its_two_days(monkeypatch, counted, notices):
    """Before this, a latch made with notices off had no 2-day check: it ended on its time alone, and still does."""
    h = _House(monkeypatch)
    h.sensor(LEAK, state="unavailable")
    now = time.time()
    h.data["flood_latches"][LEAK] = {"triggered_at": now - 3 * 86400, "expires_at": now - 86400}
    FL.async_setup_flood_latch(h.hass)
    assert LEAK not in h.hass.data[DOMAIN].get(FL._DATA_TIMERS, {})
    assert not FL.is_active(h.data["flood_latches"][LEAK])
    FL.async_stop_flood_latch(h.hass)


def test_the_latched_notice_says_it_stays_while_wet(monkeypatch, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK)
    _title, msg = FL.notice(h.hass, LEAK, "latched", time.time())
    assert "or for 2 days and after that until the sensor reads dry" in msg


async def test_at_a_start_the_two_day_check_waits_for_home_assistant_to_have_started(monkeypatch, counted, notices):
    """Before Home Assistant has started, a sensor's state may not be in yet, and no reading is not dry: a 2-day
    mark passed while it was off must not hold a dry sensor's alarm and say "still on"."""
    h = _House(monkeypatch)
    started = _not_started(monkeypatch)
    rec = _due(h)
    FL.async_setup_flood_latch(h.hass)
    assert LEAK not in h.hass.data[DOMAIN].get(FL._DATA_TIMERS, {}) and started
    h.sensor(LEAK, state="off")          # its integration loaded: dry
    _started_now(monkeypatch, started, h.hass)
    assert LEAK in h.hass.data[DOMAIN][FL._DATA_TIMERS]
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended"]
    FL.async_stop_flood_latch(h.hass)


# ── Review of issue #112 ─────────────────────────────────────────────────────


def _not_started(monkeypatch):
    """Home Assistant still starting: async_at_started keeps its callback in the list it returns."""
    kept: list = []
    monkeypatch.setattr(HH, "start", SimpleNamespace(
        async_at_started=lambda hass, cb: kept.append(cb) or (lambda: None)), raising=False)
    return kept


def _started_now(monkeypatch, kept, hass):
    """Home Assistant has finished starting: what waited for it runs (in the order it asked), and from now on
    async_at_started runs its callback at once."""
    from tests.conftest import _at_started
    monkeypatch.setattr(HH, "start", SimpleNamespace(async_at_started=_at_started), raising=False)
    for cb in list(kept):
        cb(hass)


async def test_a_wet_sensor_seen_during_a_start_is_its_old_alarm_still_on_not_a_new_one(monkeypatch, counted, notices):
    """Review of #112, reproduced: Home Assistant off over a wet sensor's 2-day mark; during the start the
    sensor reports on. That is the old alarm still on ("still on"), never a second "Leak alarm"; and
    homeassistant_started must not cancel a timer for a 0 s no-op."""
    h = _House(monkeypatch)
    started = _not_started(monkeypatch)
    h.sensor(LEAK)
    rec = _due(h)
    FL.async_setup_flood_latch(h.hass)
    h.turn(LEAK, "on")
    await h.run()
    now_rec = h.data["flood_latches"][LEAK]
    assert now_rec["triggered_at"] == rec["triggered_at"] and now_rec["held"] is True
    assert notices == [], "no notice is judged while Home Assistant starts"
    _started_now(monkeypatch, started, h.hass)
    await h.run()
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm still on"]          # once it has started
    timers = h.hass.data[DOMAIN][FL._DATA_TIMERS]
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert len(notices) == 1 and LEAK in timers
    FL.async_stop_flood_latch(h.hass)


async def test_a_new_alarm_during_a_start_keeps_its_own_two_days(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    started = _not_started(monkeypatch)
    FL.async_setup_flood_latch(h.hass)
    h.sensor(LEAK)
    h.turn(LEAK, "on")
    await h.run()
    first = h.hass.data[DOMAIN][FL._DATA_TIMERS][LEAK]
    started[0](h.hass)
    assert h.hass.data[DOMAIN][FL._DATA_TIMERS][LEAK] is first, "its 2-day timer is not replaced"
    assert abs(notices_delay(notices) - FL.ACTIVE_WINDOW_S) < 5
    FL.async_stop_flood_latch(h.hass)


def notices_delay(notices):
    return sys.modules["homeassistant.helpers.event"].async_call_later.call_args_list[0].args[1]


async def test_the_first_check_after_a_start_gives_no_reading_a_moment(monkeypatch, counted, notices):
    """Review of #112: ESPHome and MQTT say unavailable for a few seconds after a start. No false "still
    on, no reading" then "ended": the first check waits NO_READING_GRACE_S once."""
    h = _House(monkeypatch)
    h.sensor(LEAK, state="unavailable")
    rec = _due(h)
    ev = sys.modules["homeassistant.helpers.event"]
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"], after_start=True)
    assert "held" not in h.data["flood_latches"][LEAK] and notices == []
    assert ev.async_call_later.call_args.args[1] == FL.NO_READING_GRACE_S
    h.sensor(LEAK, state="off")                   # it has said: dry
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended"]
    # Still no reading after the grace: not dry, held.
    h2 = _House(monkeypatch)
    h2.sensor(LEAK, state="unavailable")
    rec2 = _due(h2)
    await FL._async_ended(h2.hass, LEAK, rec2["triggered_at"], after_start=True)
    await FL._async_ended(h2.hass, LEAK, rec2["triggered_at"])
    assert h2.data["flood_latches"][LEAK]["held"] is True


async def test_a_renamed_sensor_keeps_its_alarm_its_choice_and_its_timer(monkeypatch, counted, notices):
    """Review of #112, round 2 (probe A): a rename moves the latch record and the leak choice to the new id,
    and its 2-day timer with it; nothing is said."""
    new = "binary_sensor.kitchen_leak"
    h = _House(monkeypatch, leak_count_anyway=[LEAK, "binary_sensor.other"], leak_not_sensors=[])
    h.sensor(LEAK, state="off")
    now = time.time()
    rec = {"triggered_at": now - 3600, "expires_at": now - 3600 + FL.ACTIVE_WINDOW_S, "end_said": False, "notified": True}
    h.data["flood_latches"][LEAK] = rec
    old_timer = MagicMock()
    h.hass.data[DOMAIN][FL._DATA_TIMERS] = {LEAK: old_timer}
    FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "update", "entity_id": new,
                                                                  "old_entity_id": LEAK, "changes": {"entity_id": LEAK}}))
    await h.run()
    assert h.data["flood_latches"] == {new: rec} and FL.is_active(rec)
    assert h.data["leak_count_anyway"] == [new, "binary_sensor.other"]
    old_timer.assert_called_once()
    timers = h.hass.data[DOMAIN][FL._DATA_TIMERS]
    assert list(timers) == [new]
    assert abs(sys.modules["homeassistant.helpers.event"].async_call_later.call_args.args[1] - (rec["expires_at"] - now)) < 5
    assert notices == []


async def test_a_disabled_sensor_keeps_its_alarm_to_the_mark_then_it_ends_with_its_notice(monkeypatch, counted, notices):
    """Review of #112, round 2 (probe B; disabling an integration disables all its entities): an alarm still
    inside its 2 days stays; at the mark the sensor (disabled, no state) is not held as "no reading": it ends
    with the ended notice."""
    h = _House(monkeypatch)
    h.sensor(LEAK, state="off")
    h.turn(LEAK, "on")
    h.turn(LEAK, "off")
    await h.run()
    rec = h.data["flood_latches"][LEAK]
    assert rec["device_class"] == "moisture" and rec["name"] == "Sink leak sensor"
    notices.clear()
    h.entities[LEAK].disabled_by = "config_entry"
    del h.states_by_id[LEAK]
    FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "update", "entity_id": LEAK,
                                                                  "changes": {"disabled_by": None}}))
    await h.run()
    assert h.data["flood_latches"][LEAK] == rec and FL.is_active(rec) and notices == []
    rec["expires_at"] = time.time() - 1
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    done = h.data["flood_latches"][LEAK]
    assert done["end_said"] is True and "held" not in done and [t for t, _ in notices] == ["PadSpan: Leak alarm ended"]


@pytest.mark.parametrize("how", ["disabled", "deleted", "gone at the mark"])
async def test_a_held_alarm_whose_sensor_is_disabled_or_deleted_ends_with_its_notice(monkeypatch, counted, notices, how):
    """Never silently, never forever."""
    h = _House(monkeypatch)
    h.sensor(LEAK, state="on")
    rec = _due(h, held=True, still_said=True, device_class="moisture", name="Sink leak sensor")
    if how == "disabled":
        h.entities[LEAK].disabled_by = "user"
        FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "update", "entity_id": LEAK,
                                                                      "changes": {"disabled_by": None}}))
        await h.run()
        assert h.data["flood_latches"][LEAK]["end_said"] is True
    elif how == "deleted":
        # As Home Assistant does it: the registry entry and the state are gone first, and with them its area
        # (no faked state or area left to name it: the record it was about does).
        del h.entities[LEAK]
        del h.states_by_id[LEAK]
        monkeypatch.setattr(WO, "_entity_area_name", lambda hass, eid: "Kitchen" if eid in h.entities else None)
        FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "remove", "entity_id": LEAK}))
        await h.run()
        assert LEAK not in h.data["flood_latches"]
    else:
        del h.entities[LEAK]
        del h.states_by_id[LEAK]
        await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
        assert h.data["flood_latches"][LEAK]["end_said"] is True
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended"]
    assert notices[0][1].startswith("Leak alarm from Sink leak sensor"), "its kept name, with no state left"


async def test_a_deleted_sensor_s_alarm_inside_its_two_days_goes_quietly_as_before(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK, state="off")
    now = time.time()
    h.data["flood_latches"][LEAK] = {"triggered_at": now - 60, "expires_at": now + 3600, "end_said": False, "notified": True}
    FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "remove", "entity_id": LEAK}))
    await h.run()
    assert LEAK not in h.data["flood_latches"] and notices == []


async def test_a_short_wet_reading_while_an_old_check_is_due_is_a_new_alarm(monkeypatch, counted, notices):
    """Review of #112, round 2 (probe C): Home Assistant was off over an old alarm's mark; a new "on" comes and
    the sensor reads off again before the queued task runs. The old alarm ends (dry), and the "on" just seen is
    a new alarm, never lost."""
    h = _House(monkeypatch)
    h.sensor(LEAK, state="off")
    now = time.time()
    old = {"triggered_at": now - 3 * 86400, "expires_at": now - 86400, "end_said": False, "notified": True}
    h.data["flood_latches"][LEAK] = dict(old)
    h.turn(LEAK, "on")
    h.states_by_id[LEAK].state = "off"      # the pulse is over before the task runs
    await h.run()
    rec = h.data["flood_latches"][LEAK]
    assert rec["triggered_at"] > old["triggered_at"] and FL.is_active(rec) and rec["end_said"] is False
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended", "PadSpan: Leak alarm"]
    assert abs(sys.modules["homeassistant.helpers.event"].async_call_later.call_args.args[1] - FL.ACTIVE_WINDOW_S) < 5


async def test_a_name_or_area_change_leaves_the_alarm_alone(monkeypatch, counted, notices):
    h = _House(monkeypatch)
    h.sensor(LEAK, state="on")
    _due(h, held=True)
    FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "update", "entity_id": LEAK,
                                                                  "changes": {"area_id": "k", "disabled_by": "user"}}))
    await h.run()
    assert h.data["flood_latches"][LEAK]["held"] is True, "enabled again (disabled_by was user, now None): kept"


async def test_a_skipped_sensor_is_counted_once_per_time_it_goes_on(monkeypatch, counted):
    """Review of #112: not on attribute updates, a restart's replay, or back from unavailable or unknown."""
    h = _House(monkeypatch)
    h.sensor(RAIN, platform="weatherflow_forecast")
    h.turn(RAIN, "on")
    h.turn(RAIN, "on")          # an attribute update
    h.turn(RAIN, "off")
    h.turn(RAIN, "on")
    for gap in ("unavailable", "unknown"):
        h.states_by_id[RAIN].state = gap
        h.turn(RAIN, "on")
    for _ in range(3):          # restarts while it rains: no old state (review of #112, round 3)
        FL._on_state_changed(h.hass, SimpleNamespace(data={"old_state": None, "new_state": h.states_by_id[RAIN]}))
    assert counted == ["leak_skipped_weather_platform"] * 2


async def test_an_old_record_still_inside_its_two_days_gets_its_check(monkeypatch, counted, notices):
    """Review of #112: a record from before with no end_said and no notice, still inside its 2 days, is
    scheduled like any other; long-expired ones stay as they were."""
    h = _House(monkeypatch)
    now = time.time()
    h.data["flood_latches"] = {"binary_sensor.a": {"triggered_at": now - 60, "expires_at": now + 600},
                               "binary_sensor.b": {"triggered_at": now - 3 * 86400, "expires_at": now - 86400}}
    FL.async_setup_flood_latch(h.hass)
    assert sorted(h.hass.data[DOMAIN][FL._DATA_TIMERS]) == ["binary_sensor.a"]
    FL.async_stop_flood_latch(h.hass)


def test_settings_lists_every_sensor_left_out_with_its_reason_and_one_choice_per_button():
    """Review of #112: Settings shows the sensors kept out by themselves, each with the server's reason and
    Count it as a leak sensor; the marked ones keep Count it again; the counted-by-choice ones Back to
    automatic. Each press sends one choice, never a list; no buttons for someone who is not an admin."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    here = Path(__file__).resolve().parent
    views = here.parent / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
    res = subprocess.run([node, str(here / "js" / "leak_settings.mjs"), str(views)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, res.stdout[-2000:] + res.stderr[-2000:]
    out = json.loads(lines[-1])
    assert not out["failures"] and res.returncode == 0, out["failures"]
    assert [(e, w) for e, w, _ in out["rows"]] == [
        ("binary_sensor.wc", "not_sensor"), ("binary_sensor.atlas_rain", "rain_entity"),
        ("binary_sensor.is_raining", "weather_platform"),
        ("binary_sensor.gone", "not_sensor"), ("binary_sensor.shed", "count")]
    texts = {e: t for e, _, t in out["rows"]}
    assert texts["binary_sensor.atlas_rain"] == "Roof rainThe Atlas's rain sensorCount it as a leak sensor"
    assert texts["binary_sensor.is_raining"].endswith("A weather integration's rain sensorCount it as a leak sensor")
    assert texts["binary_sensor.wc"].endswith("Count it again") and texts["binary_sensor.shed"].endswith("Back to automatic")
    assert out["sent"] == [{"leak_sensor_choice": {"entity_id": e, "choice": c}} for e, c in (
        ("binary_sensor.wc", "auto"), ("binary_sensor.atlas_rain", "count"), ("binary_sensor.is_raining", "count"),
        ("binary_sensor.gone", "auto"), ("binary_sensor.shed", "auto"))]
    assert out["userButtons"] == [0] * 5


async def test_the_no_reading_wait_is_only_for_a_check_due_at_the_start(monkeypatch, counted, notices):
    """Review of #112, round 2 (probe D): an alarm still inside its 2 days at a start gets no 120 s wait at its
    mark days later; one due at the start does."""
    h = _House(monkeypatch)
    h.sensor(LEAK, state="unavailable")
    h.sensor("binary_sensor.due", state="unavailable")
    now = time.time()
    h.data["flood_latches"][LEAK] = {"triggered_at": now - 3600, "expires_at": now - 3600 + FL.ACTIVE_WINDOW_S,
                                     "end_said": False, "notified": True}
    _due(h, "binary_sensor.due")
    ev = sys.modules["homeassistant.helpers.event"]
    FL.async_setup_flood_latch(h.hass)
    cbs = {c.args[1] > 1000: c.args[2] for c in ev.async_call_later.call_args_list}
    h.data["flood_latches"][LEAK]["expires_at"] = time.time() - 1      # its 2 days end
    await cbs[True]()
    assert h.data["flood_latches"][LEAK]["held"] is True, "no reading at its mark: held at once, no wait"
    await cbs[False]()
    assert "held" not in h.data["flood_latches"]["binary_sensor.due"]
    assert ev.async_call_later.call_args.args[1] == FL.NO_READING_GRACE_S
    FL.async_stop_flood_latch(h.hass)


async def test_a_rename_onto_an_id_with_a_leftover_record_or_choice_moves_the_live_one(monkeypatch, counted, notices):
    """Review of #112, round 3 (probes P2, P4): v0.38.316 left old keys behind on every rename. The live alarm
    and the sensor's own choice move to the new id; what the new id had gives way, its timer too."""
    new = "binary_sensor.kitchen_leak"
    h = _House(monkeypatch, leak_not_sensors=[LEAK], leak_count_anyway=[new])
    h.sensor(LEAK, state="off")
    now = time.time()
    live = {"triggered_at": now - 3600, "expires_at": now - 3600 + FL.ACTIVE_WINDOW_S, "end_said": False, "notified": True}
    h.data["flood_latches"][LEAK] = live
    h.data["flood_latches"][new] = {"triggered_at": now - 30 * 86400, "expires_at": now - 28 * 86400, "end_said": True}
    stale_timer = MagicMock()
    h.hass.data[DOMAIN][FL._DATA_TIMERS] = {new: stale_timer}
    FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "update", "entity_id": new,
                                                                  "old_entity_id": LEAK, "changes": {"entity_id": LEAK}}))
    await h.run()
    assert h.data["flood_latches"] == {new: live} and FL.is_active(h.data["flood_latches"][new])
    assert h.data["leak_not_sensors"] == [new] and h.data["leak_count_anyway"] == []
    assert FL.choice_of(h.st, new) == "not_leak"
    stale_timer.assert_called_once()
    assert list(h.hass.data[DOMAIN][FL._DATA_TIMERS]) == [new] and notices == []


async def test_the_atlas_s_rain_sensor_renamed_stays_the_rain_sensor(monkeypatch, counted, notices):
    """Review of #112, round 3 (probe P3): a renamed MQTT or template rain sensor must not become a leak sensor
    again. The setting moves with it, and its wet-since time is kept (rain_wet.py keys on the chosen id)."""
    rain, new = "binary_sensor.garden_rain", "binary_sensor.rain"
    since = time.time() - 3600
    h = _House(monkeypatch, atlas_weather_rain_entity=rain, atlas_weather_rain_wet_since=since)
    h.sensor(rain, state="on", platform="mqtt")
    FL._on_entity_registry_updated(h.hass, SimpleNamespace(data={"action": "update", "entity_id": new,
                                                                  "old_entity_id": rain, "changes": {"entity_id": rain}}))
    await h.run()
    assert h.data["atlas_weather_rain_entity"] == new and h.data["atlas_weather_rain_wet_since"] == since
    h.entities[new] = h.entities.pop(rain)
    h.states_by_id[new] = SimpleNamespace(**{**vars(h.states_by_id.pop(rain)), "entity_id": new, "state": "off"})
    h.turn(new, "on")
    await h.run()
    assert new not in h.data["flood_latches"] and notices == [] and counted == ["leak_skipped_rain_entity"]


async def test_an_on_seen_while_the_due_check_runs_from_its_timer_is_still_a_new_alarm(monkeypatch, counted, notices):
    """Review of #112, round 3 (probe P7): the lock busy; an "on" queues its latch, then the old alarm's timer
    queues its check, and the pulse is over by the time they run. The timer's check ends the old alarm; the
    "on" is still a new alarm."""
    import asyncio
    h = _House(monkeypatch)
    h.sensor(LEAK, state="off")
    rec = _due(h)
    lock = h.hass.data[DOMAIN].setdefault(FL._DATA_LOCK, asyncio.Lock())
    await lock.acquire()
    t1 = asyncio.ensure_future(FL._async_latch(h.hass, LEAK, h.states_by_id[LEAK]))
    await asyncio.sleep(0)
    t2 = asyncio.ensure_future(FL._async_ended(h.hass, LEAK, rec["triggered_at"]))
    await asyncio.sleep(0)
    lock.release()
    await asyncio.gather(t1, t2)
    now_rec = h.data["flood_latches"][LEAK]
    assert now_rec["triggered_at"] > rec["triggered_at"] and FL.is_active(now_rec)
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended", "PadSpan: Leak alarm"]
