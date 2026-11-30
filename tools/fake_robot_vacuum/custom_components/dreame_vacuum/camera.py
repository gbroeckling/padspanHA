"""The map cameras as Tasshack's camera.py makes them for one robot with one saved map:

- `camera.<name>_map`       the live map (unique id `<mac>_map_map`): vacuum_position and
                            charger_position as Point objects, rooms, calibration_points, frame_id
- `camera.<name>_map_data`  the JSON map (`<mac>_map_map_data`, off until enabled): a PNG carrying
                            a ValetudoMap in its zTXt chunk
- `camera.<name>_map_1`     the saved map (`<mac>_map_1`): no robot, rooms, `selected`
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.camera import ENTITY_ID_FORMAT, Camera
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity import async_generate_entity_id

from .robot import DOMAIN, RobotEntity

PNG_CONTENT_TYPE = "image/png"              # camera.py:76-77
JSON_CONTENT_TYPE = "application/json"      # camera.py:584: what the JSON camera says it serves (a PNG)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    robot = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DreameMapCamera(hass, robot, kind) for kind in ("map", "map_data", "saved_map")])


class DreameMapCamera(RobotEntity, Camera):
    """camera.py:541-660 (names and ids) and 1172-1384 (state and attributes)."""

    _attr_has_entity_name = True

    def __init__(self, hass, robot, kind: str) -> None:
        Camera.__init__(self)
        self.robot = robot
        self.kind = kind
        self.content_type = JSON_CONTENT_TYPE if kind == "map_data" else PNG_CONTENT_TYPE
        if kind == "saved_map":                             # camera.py:465-480, 627-640, 692-706
            self._attr_translation_key = "saved_map"
            self._attr_name = "Saved Map 1"
            self._attr_unique_id = f"{robot.mac}_map_1"
            self._attr_entity_category = EntityCategory.CONFIG
            self._attr_icon = "mdi:map-search"
            self.entity_id = async_generate_entity_id(ENTITY_ID_FORMAT, f"{robot.name}_map_1", hass=hass)
        else:                                               # camera.py:100-110, 641-652
            self._attr_translation_key = kind
            self._attr_name = "Current Map" if kind == "map" else "Current Map Data"
            self._attr_unique_id = f"{robot.mac}_map_{kind}"
            self._attr_icon = "mdi:map"
            if kind == "map_data":
                self._attr_entity_category = EntityCategory.CONFIG
                self._attr_entity_registry_enabled_default = False
            self.entity_id = async_generate_entity_id(ENTITY_ID_FORMAT, f"{robot.name}_{kind}", hass=hass)

    @property
    def state(self):
        return self.robot.camera_state(self.kind)

    @property
    def available(self) -> bool:
        return True                                         # camera.py:1176-1178

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self.robot.camera_attributes(self.kind)

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        if self.kind == "map_data":
            return self.robot.map_data_png()
        return self.robot.map_png()
