"""A FAKE `dreame_vacuum` for PadSpan's tests on a throwaway Home Assistant. Not Tasshack's integration.

It shows Home Assistant what Tasshack's dreame_vacuum v2.0.3 shows for one robot
(a vacuum, its battery sensor and its map cameras, the vacuum_goto service) and
drives a simulated robot. Never install it on a house with a real robot: it
takes the same domain. See tools/fake_robot_vacuum/README.md.
"""

from __future__ import annotations

import time
from datetime import timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .robot import CRUISE_ENDS, DOMAIN, MODES, REFRESH_S, TICK_S, FakeRobot

PLATFORMS = (Platform.VACUUM, Platform.SENSOR, Platform.CAMERA)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# The test's levers, one service for every fake robot (not in Tasshack's integration).
FAKE_SET_SCHEMA = vol.Schema({
    vol.Optional("battery_level"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    vol.Optional("located"): cv.boolean,
    vol.Optional("connected"): cv.boolean,
    vol.Optional("draining"): cv.boolean,
    vol.Optional("go_to_mode"): vol.In(MODES),
    vol.Optional("cloud"): vol.In(tuple(REFRESH_S)),
    vol.Optional("cruise_end"): vol.In(CRUISE_ENDS),
    vol.Optional("goto_block_s"): vol.All(vol.Coerce(float), vol.Range(min=0, max=60)),
    vol.Optional("cleaning_mode"): vol.In(("sweeping", "mopping", "sweeping_and_mopping")),
    vol.Optional("scheduled_clean"): cv.boolean,
    vol.Optional("resume_new_job"): cv.boolean,
    vol.Optional("saved_map"): cv.boolean,
})
_FIELDS = {"battery_level": "battery", "located": "located", "connected": "connected", "draining": "draining",
           "go_to_mode": "mode", "cloud": "cloud", "cruise_end": "cruise_end", "goto_block_s": "goto_block_s",
           "cleaning_mode": "cleaning_mode", "scheduled_clean": "scheduled", "resume_new_job": "resume_new_job",
           "saved_map": "saved_map"}


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def fake_set(call: ServiceCall) -> None:
        for robot in hass.data.get(DOMAIN, {}).values():
            for field, attr in _FIELDS.items():
                if field in call.data:
                    setattr(robot, attr, call.data[field])
            robot.notify()

    hass.services.async_register(DOMAIN, "fake_set", fake_set, schema=FAKE_SET_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    robot = FakeRobot(entry.data["name"], entry.data["mac"])
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = robot

    @callback
    def _tick(_now) -> None:
        robot.advance(time.time())

    entry.async_on_unload(async_track_time_interval(hass, _tick, timedelta(seconds=TICK_S)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return ok
