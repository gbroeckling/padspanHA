"""The vacuum entity and dreame_vacuum.vacuum_goto, as Tasshack's vacuum.py shows them."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any

import voluptuous as vol

from homeassistant.components.vacuum import (
    ENTITY_ID_FORMAT,
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity import async_generate_entity_id

from .robot import DOMAIN, DeviceException, RobotEntity, error_message

# coordinator.py:104: older Home Assistants' HomeAssistantError takes no translation arguments.
_EXCEPTION_PLACEHOLDER = "translation_domain" in inspect.signature(HomeAssistantError.__init__).parameters

FAN_SPEEDS = ["silent", "standard", "strong", "turbo"]    # DreameVacuumSuctionLevel, quiet -> silent (vacuum.py:1027-1032)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    robot = hass.data[DOMAIN][entry.entry_id]
    platform = entity_platform.async_get_current_platform()
    # vacuum.py:270-277, the schema as it is.
    platform.async_register_entity_service(
        "vacuum_goto",
        {
            vol.Required("x"): vol.All(vol.Coerce(int)),
            vol.Required("y"): vol.All(vol.Coerce(int)),
        },
        DreameVacuum.async_goto.__name__,
    )
    async_add_entities([DreameVacuum(hass, robot)])


def raise_error(exc: DeviceException) -> None:
    """coordinator.raise_error (coordinator.py:567-606): the robot's key on a HomeAssistantError, raised from it."""
    if _EXCEPTION_PLACEHOLDER:
        raise HomeAssistantError(error_message(exc), translation_domain=DOMAIN, translation_key=exc.translation_key,
                                 translation_placeholders=exc.translation_placeholders) from exc
    raise HomeAssistantError(error_message(exc)) from exc


class DreameVacuum(RobotEntity, StateVacuumEntity):
    """vacuum.py:928-1091."""

    def __init__(self, hass, robot) -> None:
        self.robot = robot
        self._attr_device_class = DOMAIN
        self._attr_name = f" {robot.name}"        # leading space as in vacuum.py:938-940
        self._attr_has_entity_name = False
        self._attr_translation_key = DOMAIN
        self._attr_unique_id = f"{robot.mac}_{DOMAIN}"
        self.entity_id = async_generate_entity_id(ENTITY_ID_FORMAT, robot.name, hass=hass)
        self._attr_icon = "mdi:robot-vacuum"
        self._attr_fan_speed_list = list(FAN_SPEEDS)
        self._attr_supported_features = (
            VacuumEntityFeature.SEND_COMMAND
            | VacuumEntityFeature.LOCATE
            | VacuumEntityFeature.STATE
            | VacuumEntityFeature.STATUS
            | VacuumEntityFeature.START
            | VacuumEntityFeature.PAUSE
            | VacuumEntityFeature.STOP
            | VacuumEntityFeature.RETURN_HOME
            | VacuumEntityFeature.MAP
            | VacuumEntityFeature.FAN_SPEED         # added in _set_attrs while suction can be set (vacuum.py:1015-1026)
        )

    @property
    def supported_features(self) -> int:
        return self._attr_supported_features

    @property
    def activity(self):
        return VacuumActivity(self.robot.activity)

    @property
    def available(self) -> bool:
        return self.robot.connected

    @property
    def fan_speed(self) -> str | None:
        return self.robot.fan_speed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.robot.vacuum_attributes()

    def _try_command(self, func, *args) -> None:
        """entity.py:213-227: a robot refusal becomes a HomeAssistantError carrying its key."""
        try:
            func(*args)
        except DeviceException as exc:
            raise_error(exc)

    async def async_start(self) -> None:
        self._try_command(self.robot.start)

    async def async_pause(self) -> None:
        self._try_command(self.robot.pause)

    async def async_stop(self, **kwargs) -> None:
        self._try_command(self.robot.stop)

    async def async_return_to_base(self, **kwargs) -> None:
        self._try_command(self.robot.return_to_base)

    async def async_locate(self, **kwargs) -> None:
        self._try_command(self.robot.ready)             # nothing to locate: only the connection is checked

    async def async_send_command(self, command: str, params=None, **kwargs) -> None:
        self._try_command(self.robot.ready)

    async def async_set_fan_speed(self, fan_speed: str, **kwargs) -> None:
        if fan_speed in FAN_SPEEDS:
            self.robot.fan_speed = fan_speed
            self.robot.notify()

    async def async_goto(self, x, y) -> None:
        """vacuum.py:1201-1204. The call returns once the robot took the job (it does not wait for it to
        arrive); `goto_block_s` stands in for a slow cloud call."""
        if x is not None and y is not None and x != "" and y != "":
            self._try_command(self.robot.go_to, x, y)
            if self.robot.goto_block_s:
                await asyncio.sleep(self.robot.goto_block_s)
