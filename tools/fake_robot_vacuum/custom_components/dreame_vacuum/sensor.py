"""The battery sensor (sensor.py:180-192): `sensor.<name>_battery_level`, unique id `<mac>_battery_level`."""

from __future__ import annotations

from homeassistant.components.sensor import (
    ENTITY_ID_FORMAT,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.helpers.entity import async_generate_entity_id
from homeassistant.helpers.icon import icon_for_battery_level

from .robot import DOMAIN, RobotEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([DreameBatterySensor(hass, hass.data[DOMAIN][entry.entry_id])])


class DreameBatterySensor(RobotEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, hass, robot) -> None:
        self.robot = robot
        self._attr_translation_key = "battery_level"
        self._attr_name = "Battery Level"                  # the key as a title (entity.py:120-121)
        self._attr_unique_id = f"{robot.mac}_battery_level"
        self.entity_id = async_generate_entity_id(ENTITY_ID_FORMAT, f"{robot.name}_battery_level", hass=hass)

    @property
    def available(self) -> bool:
        return self.robot.connected

    @property
    def native_value(self) -> int:
        return self.robot.battery

    @property
    def icon(self) -> str:
        return icon_for_battery_level(battery_level=self.robot.battery, charging=self.robot.charging)

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        return {"value": self.robot.battery}               # entity.py:280-291
