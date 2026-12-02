# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Issue #112: a rain sensor is no leak sensor, and an alarm stays while wet.

A WeatherFlow station's "Is Raining" (binary_sensor, device_class moisture,
HACS weatherflow_forecast) set off a "Leak alarm" and its phone notice. The
owner's decisions (2026-12-02): rain sensors are kept out by themselves (the
Atlas's rain sensor, a rain sensor by its integration, a sensor outdoors) and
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
from custom_components.padspan_ha import alert_store as AS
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
            async_get=lambda h: SimpleNamespace(async_get=lambda d: None)), raising=False)
        monkeypatch.setattr(HH, "area_registry", SimpleNamespace(
            async_get=lambda h: SimpleNamespace(async_get_area=self.areas.get)), raising=False)
        monkeypatch.setattr(HH, "floor_registry", SimpleNamespace(
            async_get=lambda h: SimpleNamespace(async_get_floor=self.floors.get)), raising=False)

    def sensor(self, eid, state="off", dc="moisture", platform="zha", area=None, translation_key=None,
               unique_id="u", name="Sink leak sensor"):
        self.states_by_id[eid] = SimpleNamespace(entity_id=eid, state=state,
                                                 attributes={"device_class": dc, "friendly_name": name})
        self.entities[eid] = SimpleNamespace(platform=platform, area_id=area, device_id=None,
                                             translation_key=translation_key, unique_id=unique_id)

    def area(self, area_id, name, floor_id=None):
        self.areas[area_id] = SimpleNamespace(id=area_id, name=name, floor_id=floor_id)

    def turn(self, eid, state):
        self.states_by_id[eid].state = state
        FL._on_state_changed(self.hass, SimpleNamespace(data={"new_state": self.states_by_id[eid]}))

    async def run(self):
        while self.tasks:
            await self.tasks.pop(0)


@pytest.fixture
def counted(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(T, "bump", lambda hass, event, n=1: out.append(event) or True)
    return out


@pytest.fixture
def notices(monkeypatch):
    """Every notice sent, as (title, message); the 2-day timer recorded, never run."""
    out: list = []

    async def _send(hass, preferred, email, title, message, context=None):
        out.append((title, message))
        return "notify.phone"
    monkeypatch.setattr(PC, "async_send_follow_notify", _send)
    monkeypatch.setattr(AS, "follow_alert_targets", lambda hass, limit=5: [("notify.phone", "")])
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


@pytest.mark.parametrize("area_name,floor_id,floor_name", [
    ("Deck", "outside", None),          # the area's floor id
    ("Deck", "f1", "Garden"),           # the floor's name
    ("Outside", None, None),            # the area's own name
])
async def test_a_moisture_sensor_outdoors_is_no_leak(monkeypatch, counted, area_name, floor_id, floor_name):
    h = _House(monkeypatch)
    h.sensor(LEAK, area="a1")
    h.area("a1", area_name, floor_id)
    if floor_name:
        h.floors[floor_id] = SimpleNamespace(floor_id=floor_id, name=floor_name)
    h.turn(LEAK, "on")
    await h.run()
    assert h.data["flood_latches"] == {} and counted == ["leak_skipped_outdoor"]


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
    conn = await _settings_set(h, leak_not_sensors=[LEAK, LEAK, "binary_sensor.smoke", "light.x", 5])
    assert not conn.send_error.called, conn.send_error.call_args
    # Moisture only, once each; its alarm gone at once, and no "cleared" notice.
    assert st.data["leak_not_sensors"] == [LEAK]
    assert LEAK not in st.data["flood_latches"] and notices == []
    assert counted == ["leak_not_sensor_set"]
    assert FL.not_counted(h.hass, LEAK, "moisture") == "not_sensor"
    # It going wet now makes no alarm, and is not counted as a skip (the person chose it).
    h.turn(LEAK, "on")
    await h.run()
    assert LEAK not in st.data["flood_latches"] and counted == ["leak_not_sensor_set"]
    # Count it again (Settings): a leak sensor once more.
    await _settings_set(h, leak_not_sensors=[])
    assert st.data["leak_not_sensors"] == [] and counted[-1] == "leak_not_sensor_undo"
    h.turn(LEAK, "off")
    h.turn(LEAK, "on")
    await h.run()
    assert FL.is_active(st.data["flood_latches"][LEAK])


async def test_a_sensor_once_listed_stays_listed_while_it_is_missing(monkeypatch, counted):
    """Count it again in Settings sends the rest of the list: a sensor missing
    from Home Assistant for now is not dropped from it."""
    h = _House(monkeypatch)
    st = _real_store(h)
    st.data["leak_not_sensors"] = [LEAK, RAIN]
    await _settings_set(h, leak_not_sensors=[LEAK])
    assert st.data["leak_not_sensors"] == [LEAK]


async def test_only_an_administrator_says_a_sensor_is_no_leak_sensor(monkeypatch, counted):
    h = _House(monkeypatch)
    h.sensor(LEAK)
    st = _real_store(h)
    conn = await _settings_set(h, admin=False, leak_not_sensors=[LEAK])
    conn.send_error.assert_called_once_with(1, "unauthorized",
                                            "Only an administrator can choose which sensors are not leak sensors")
    assert st.data["leak_not_sensors"] == [] and counted == []


def test_the_key_is_in_the_schema_and_the_store():
    assert "leak_not_sensors" in {str(getattr(k, "schema", k)) for k in WS.ws_settings_set.ws_schema}
    assert DEFAULT_SETTINGS["leak_not_sensors"] == []


# ── 3. The panel is told ─────────────────────────────────────────────────────


def test_the_panel_gets_each_moisture_sensor_that_is_no_leak(monkeypatch):
    h = _House(monkeypatch, atlas_weather_rain_entity="binary_sensor.atlas_rain", leak_not_sensors=["binary_sensor.wc"])
    h.sensor(RAIN, platform="weatherflow_forecast")
    h.sensor("binary_sensor.atlas_rain")
    h.sensor("binary_sensor.wc")
    h.sensor("binary_sensor.deck", area="d")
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
        "binary_sensor.deck": {"not_counted": "outdoor"},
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


async def test_a_rain_sensor_latched_before_this_ends_without_a_word(monkeypatch, counted, notices):
    """The reporter's: latched (and announced) before 0.38.317, still wet at its 2 days."""
    h = _House(monkeypatch)
    h.sensor(RAIN, state="on", platform="weatherflow_forecast")
    rec = _due(h, RAIN)
    del rec["end_said"]
    await FL._async_ended(h.hass, RAIN, rec["triggered_at"])
    assert h.data["flood_latches"][RAIN]["end_said"] is True and not FL.is_active(h.data["flood_latches"][RAIN])
    assert notices == [] and counted == []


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
    h.hass.is_running = False
    listened = {}
    h.hass.bus = SimpleNamespace(async_listen=lambda *a, **k: MagicMock(),
                                 async_listen_once=lambda event, cb: listened.update({event: cb}) or MagicMock())
    rec = _due(h)
    FL.async_setup_flood_latch(h.hass)
    assert LEAK not in h.hass.data[DOMAIN].get(FL._DATA_TIMERS, {}) and "homeassistant_started" in listened
    h.sensor(LEAK, state="off")          # its integration loaded: dry
    listened["homeassistant_started"](None)
    assert LEAK in h.hass.data[DOMAIN][FL._DATA_TIMERS]
    await FL._async_ended(h.hass, LEAK, rec["triggered_at"])
    assert [t for t, _ in notices] == ["PadSpan: Leak alarm ended"]
    FL.async_stop_flood_latch(h.hass)
