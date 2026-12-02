"""Robot-vacuum integrations as Home Assistant holds them in-process: no robot, no Home Assistant.

What PadSpan reads depends on the exact shape an integration hands Home Assistant, so every class here is
copied from its integration's own source, with file:line in its docstring:
- Tasshack dreame_vacuum v2.0.3 (Dreame, MOVA, Mijia, Trouver), `dreame/...`;
- Xiaomi Cloud Map Extractor v2.2.5, `xcme/...`;
- vacuum-map-parser-base's `map_data.py` as RoborockCustomMap uses it (`mapdata_base.py`), and
  RoborockCustomMap's `image.py` (`rcm/...`);
- Home Assistant core's vacuum entity, its states, services and registries (`core/vacuum/...`,
  `helpers/entity.py`), and a robot running Valetudo as its MQTT discovery puts it there (Valetudo's
  `HassController.js`), for a robot reached through Home Assistant (robot_ha.py).
Change a fake only when its source changed.

In Home Assistant a state's attributes are these objects, not dicts (helpers/entity.py:1166-1167): only its
JSON turns them into dicts (helpers/json.py:33-51), which is why a REST or websocket reader sees dicts and
PadSpan, reading in-process, has to make them plain itself (vacuum_import.plain_attrs).
"""

from __future__ import annotations

import asyncio
import io
import json
import math
from abc import ABC
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import IntFlag
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures" / "vacuum"
# A stock MOVA P10 Pro Ultra's live map camera: (0,0)→(426,697), (1000,0)→(506,697), (0,1000)→(426,617).
P10_CALIBRATION: list[dict] = json.loads(
    (FIXTURES / "dreame_p10_calibration.json").read_text(encoding="utf-8"))["calibration_points"]


# ── Home Assistant ──────────────────────────────────────────────────────────

def _readonly(*_a: Any, **_kw: Any) -> Any:
    raise RuntimeError("Cannot modify ReadOnlyDict")


class ReadOnlyDict(dict):
    """Home Assistant's util/read_only_dict.ReadOnlyDict, what a State keeps its attributes in: a dict that refuses
    writes and keeps every value as it was handed over, objects included."""

    __setitem__ = _readonly
    __delitem__ = _readonly
    pop = _readonly
    popitem = _readonly
    clear = _readonly
    update = _readonly
    setdefault = _readonly


class CameraEntityFeature(IntFlag):
    """homeassistant/components/camera/__init__.py:116-120 (2026.7.4): every camera's supported_features."""

    ON_OFF = 1
    STREAM = 2


class FakeState:
    """homeassistant.core.State as an entity leaves it: its state, its attributes exactly as the integration's
    extra_state_attributes returned them (objects stay objects) and when it last changed.

    A camera's attributes also hold Home Assistant's own, as helpers/entity.py:1159-1213 writes them: access_token
    (camera/__init__.py:653-670 in 2026.7.4), the integration's attributes, entity_picture (camera :461-465),
    friendly_name, and supported_features as the CameraEntityFeature itself, never an int (camera :439, :474-476).
    Unavailable, only the last three: Home Assistant leaves the integration's attributes out (entity.py:1163-1167)."""

    def __init__(self, entity_id: str, state: str, attributes: dict | None = None,
                 last_updated: datetime | None = None,
                 supported_features: CameraEntityFeature = CameraEntityFeature(0)) -> None:
        self.entity_id = entity_id
        self.state = state
        attrs = dict(attributes or {})
        if entity_id.startswith("camera."):
            token = "0f" * 32
            attrs = {"access_token": token, **attrs} if state != "unavailable" else {}
            attrs["entity_picture"] = f"/api/camera_proxy/{entity_id}?token={token}"
            attrs["friendly_name"] = entity_id.split(".", 1)[1].replace("_", " ").title()
            attrs["supported_features"] = supported_features
        self.attributes = ReadOnlyDict(attrs)
        self.last_updated = last_updated or datetime.now(timezone.utc)


# ── Dreame (Tasshack dreame_vacuum) ─────────────────────────────────────────

class DreamePoint:
    """dreame/types.py:3583-3603 (Point): x, y and heading a; as_dict leaves `a` out when it is None.
    Its __eq__ reads other.x, so comparing one with a dict raises AttributeError, and with __eq__ and no
    __hash__ it cannot be hashed."""

    def __init__(self, x: float, y: float, a=None) -> None:
        self.x = x
        self.y = y
        self.a = a

    def __str__(self) -> str:
        if self.a is None:
            return f"({self.x}, {self.y})"
        return f"({self.x}, {self.y}, a = {self.a})"

    def __repr__(self) -> str:
        return self.__str__()

    def __eq__(self, other) -> bool:
        return other is not None and self.x == other.x and self.y == other.y and self.a == other.a

    def as_dict(self) -> dict[str, Any]:
        if self.a is None:
            return {"x": self.x, "y": self.y}
        return {"x": self.x, "y": self.y, "a": self.a}


def dreame_room(room_id: int, x0: int, y0: int, x1: int, y1: int, name: str) -> dict[str, Any]:
    """One live map camera `rooms` value: Segment.as_dict (dreame/types.py:3937-3992, Zone.as_dict :3781) with the
    camera's localised name (camera.py:1249-1253). Already a dict in-process; x, y is where its name is drawn."""
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "room_id": room_id, "name": name, "type": 0, "index": 0,
            "icon": "mdi:home-outline", "x": (x0 + x1) // 2, "y": (y0 + y1) // 2}


def dreame_map_attrs(robot: DreamePoint | None = None, charger: DreamePoint | None = None, *,
                     rooms: dict[int, dict] | None = None, map_id: int = 12, saved_map_id: int = 1,
                     frame_id: int = 345, last_updated: float = 1796040000.0) -> dict[str, Any]:
    """A located Dreame robot's live map camera attributes (`camera.<name>_map`), built as camera.py:1196-1257 builds
    them: MapData.as_dict (dreame/types.py:4987-5073, keys in its order) then the camera's calibration_points.
    charger_position and vacuum_position are DreamePoint objects (types.py:4683-4685), `rooms` (present once the map
    is saved, :4997-4998) are dicts keyed by segment id, updated_at is a datetime (:5009-5010). Defaults: the robot
    at (1190, 698) heading 87, the dock at (-120, 40), two rooms around them, on the P10's calibration."""
    attrs: dict[str, Any] = {"charger_position": charger or DreamePoint(-120, 40, 90)}
    attrs["rooms"] = rooms if rooms is not None else {
        1: dreame_room(1, -2000, -1000, 3000, 3000, "Living Room"),
        2: dreame_room(2, 3000, -1000, 6000, 2000, "Kitchen"),
    }
    attrs["vacuum_position"] = robot or DreamePoint(1190, 698, 87)
    attrs["map_id"] = map_id
    attrs["saved_map_id"] = saved_map_id
    attrs["rotation"] = 0
    attrs["updated_at"] = datetime.fromtimestamp(last_updated)
    attrs["is_empty"] = False
    attrs["frame_id"] = frame_id
    attrs["calibration_points"] = [dict(p) for p in P10_CALIBRATION]
    return attrs


# ── Xiaomi Cloud Map Extractor ──────────────────────────────────────────────

class XcmePoint:
    """xcme/map_data.py:11-38 (Point): as Dreame's, an __eq__ that reads other.x and as_dict without `a` when None."""

    def __init__(self, x: float, y: float, a=None):
        self.x = x
        self.y = y
        self.a = a

    def __str__(self) -> str:
        if self.a is None:
            return f"({self.x}, {self.y})"
        return f"({self.x}, {self.y}, a = {self.a})"

    def __repr__(self) -> str:
        return self.__str__()

    def __eq__(self, other) -> bool:
        return other is not None and self.x == other.x and self.y == other.y and self.a == other.a

    def as_dict(self) -> dict[str, Any]:
        if self.a is None:
            return {"x": self.x, "y": self.y}
        return {"x": self.x, "y": self.y, "a": self.a}


class XcmeZone:
    """xcme/map_data.py:160-179 (Zone): a box, as_dict its four corners' values."""

    def __init__(self, x0: float, y0: float, x1: float, y1: float):
        self.x0 = x0
        self.y0 = y0
        self.x1 = x1
        self.y1 = y1

    def __str__(self) -> str:
        return f"[{self.x0}, {self.y0}, {self.x1}, {self.y1}]"

    def __repr__(self) -> str:
        return self.__str__()

    def as_dict(self) -> dict[str, Any]:
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1}


class XcmeRoom(XcmeZone):
    """xcme/map_data.py:185-202 (Room): the box, and name, x, y only when not None (a Roborock-protocol room has no
    name). The camera's `rooms` attribute is {number: Room} (xcme/camera.py:263). It has no __eq__ of its own."""

    def __init__(self, number: int, x0: float | None, y0: float | None, x1: float | None, y1: float | None,
                 name: str | None = None, pos_x: float | None = None, pos_y: float | None = None):
        super().__init__(x0, y0, x1, y1)
        self.number = number
        self.name = name
        self.pos_x = pos_x
        self.pos_y = pos_y

    def as_dict(self) -> dict[str, Any]:
        super_dict = {**super().as_dict()}
        if self.name is not None:
            super_dict["name"] = self.name
        if self.pos_x is not None:
            super_dict["x"] = self.pos_x
        if self.pos_y is not None:
            super_dict["y"] = self.pos_y
        return super_dict

    def __str__(self) -> str:
        return f"[number: {self.number}, name: {self.name}, {self.x0}, {self.y0}, {self.x1}, {self.y1}]"


# ── vacuum-map-parser, as RoborockCustomMap hands it over ───────────────────

@dataclass
class ParserOutputObject(ABC):
    """mapdata_base.py:17-22 (OutputObject): as_dict drops None fields. orjson, Home Assistant's JSON, writes a
    dataclass field by field itself and never calls it."""

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class ParserZone(ParserOutputObject):
    """mapdata_base.py:177-187 (Zone)."""

    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class ParserRoom(ParserZone):
    """mapdata_base.py:190-202 (Room). RoborockCustomMap's `rooms` attribute is {number: Room} with each name set
    from the robot's room list, "Unknown" when the robot has none for it (rcm/image.py:241-244, 285-289)."""

    number: int
    name: str | None = None
    pos_x: float | None = None
    pos_y: float | None = None


# ── Home Assistant's states, services and registries, for a robot through it (robot_ha.py) ─────

class VacuumEntityFeature(IntFlag):
    """homeassistant/components/vacuum/const.py:55-71 (core dev @09ded3e). No BATTERY bit any more: a robot's battery
    is a sensor on its device."""

    PAUSE = 4
    STOP = 8
    RETURN_HOME = 16
    FAN_SPEED = 32
    SEND_COMMAND = 256
    LOCATE = 512
    CLEAN_SPOT = 1024
    MAP = 2048
    STATE = 4096
    START = 8192
    CLEAN_AREA = 16384


CARD_BUTTONS = VacuumEntityFeature.START | VacuumEntityFeature.PAUSE | VacuumEntityFeature.RETURN_HOME


class FakeHaError(Exception):
    """A HomeAssistantError as a service raises it, with translation_domain and translation_key (exceptions.py)."""

    def __init__(self, text: str = "", translation_domain: str | None = None, translation_key: str | None = None):
        super().__init__(text)
        self.translation_domain, self.translation_key = translation_domain, translation_key


def ha_error(base: type) -> type:
    """FakeHaError on the given HomeAssistantError (the unit tests' is a plain Exception, conftest.py), so
    `except HomeAssistantError` catches it."""
    return type("FakeHaError", (base, FakeHaError), {})


class FakeStates:
    """hass.states as core.StateMachine is read: get(entity_id) and async_all(domain)."""

    def __init__(self) -> None:
        self._s: dict[str, FakeState] = {}

    def set(self, entity_id: str, state: str, attributes: dict | None = None) -> FakeState:
        self._s[entity_id] = FakeState(entity_id, state, attributes)
        return self._s[entity_id]

    def remove(self, entity_id: str) -> None:
        self._s.pop(entity_id, None)

    def get(self, entity_id: str) -> FakeState | None:
        return self._s.get(entity_id)

    def async_all(self, domain: str | None = None) -> list[FakeState]:
        return [s for e, s in self._s.items() if domain is None or e.split(".", 1)[0] == domain]


class FakeServices:
    """hass.services.async_call as core.ServiceRegistry takes it (domain, service, service_data, blocking, context,
    target, return_response): every call recorded; a handler per (domain, service) answers, raises or waits. No
    handler: ServiceNotFound, a HomeAssistantError (exceptions.py)."""

    def __init__(self, error: type = Exception) -> None:
        self.calls: list[dict] = []
        self.handlers: dict[tuple[str, str], Any] = {}
        self.error = error

    async def async_call(self, domain, service, service_data=None, blocking=False, context=None, target=None,
                         return_response=False):
        data = dict(service_data or {})
        self.calls.append({"domain": domain, "service": service, "data": data, "blocking": blocking,
                           "context": context, "return_response": return_response})
        h = self.handlers.get((domain, service))
        if h is None:
            raise ha_error(self.error)(f"Action {domain}.{service} not found", "homeassistant", "service_not_found")
        res = h(data)
        if hasattr(res, "__await__"):
            res = await res
        return res if return_response else None


class FakeRegistry:
    """robot_ha.Registry's three reads, over entries shaped as its plain dicts (entity_registry.RegistryEntry's
    entity_id, platform, unique_id, device_id, disabled_by, translation_key, original_device_class, device_class,
    name; device_registry.DeviceEntry's manufacturer, model, configuration_url, name). `reads` counts every read, so
    a test can tell that nothing was read."""

    def __init__(self) -> None:
        self.entries: dict[str, dict] = {}
        self.devices: dict[str, dict] = {}
        self.reads = 0
        # Home Assistant's areas [{id, name}] (area_registry), and each vacuum's rooms tied to them, as its registry
        # entry's options["vacuum"]["area_mapping"] holds them ({area id: [segment ids]}; core vacuum/services.py).
        self.area_list: list[dict] | None = []
        self.mappings: dict[str, Any] = {}

    def areas(self) -> list[dict] | None:
        self.reads += 1
        return None if self.area_list is None else [dict(a) for a in self.area_list]

    def area_mapping(self, entity_id: str) -> Any:
        self.reads += 1
        return self.mappings.get(entity_id) if entity_id in self.entries else False

    def add_device(self, device_id: str, manufacturer: str | None = None, model: str | None = None,
                   configuration_url: str | None = None, name: str | None = None) -> None:
        self.devices[device_id] = {"manufacturer": manufacturer, "model": model,
                                   "configuration_url": configuration_url, "name": name}

    def add(self, entity_id: str, platform: str, unique_id: str, device_id: str | None = None, *,
            disabled_by: str | None = None, translation_key: str | None = None,
            original_device_class: str | None = None, device_class: str | None = None, name: str | None = None) -> None:
        self.entries[entity_id] = {"entity_id": entity_id, "platform": platform, "unique_id": unique_id,
                                   "device_id": device_id, "disabled_by": disabled_by,
                                   "translation_key": translation_key, "original_device_class": original_device_class,
                                   "device_class": device_class, "name": name}

    def entry(self, entity_id: str) -> dict | None:
        self.reads += 1
        e = self.entries.get(entity_id)
        return dict(e) if e else None

    def on_device(self, device_id: str) -> list[dict]:
        self.reads += 1
        return [dict(e) for e in self.entries.values() if device_id and e["device_id"] == device_id]

    def device(self, device_id: str) -> dict | None:
        self.reads += 1
        d = self.devices.get(device_id)
        return dict(d) if d else None


class FakeHaVacuum:
    """A vacuum of the universal tier as Home Assistant holds it (core/vacuum/entity.py:36-113): its state its activity
    (VacuumActivity: cleaning, docked, idle, paused, returning, error, const.py:31-39), its attributes Home Assistant's
    own (friendly_name, and supported_features as the VacuumEntityFeature itself, helpers/entity.py:1212-1213). The
    services vacuum.start, vacuum.pause and vacuum.return_to_base make it cleaning, paused and returning. Its battery
    is a sensor on its device whose device class is battery (as Roomba's, roomba/sensor.py:96-98), or none.

    The default is a Roomba with all three buttons (contracts §5.4)."""

    def __init__(self, hass, reg: FakeRegistry, entity_id: str = "vacuum.roomba", *, name: str = "Roomba",
                 platform: str = "roomba", device_id: str | None = "9a8b7c6d", manufacturer: str = "iRobot",
                 model: str | None = None, configuration_url: str | None = None,
                 features: int = CARD_BUTTONS | VacuumEntityFeature.STATE, activity: str = "docked",
                 battery: Any = 88, battery_sensor: bool = True, attributes: dict | None = None) -> None:
        self.hass, self.reg, self.entity_id = hass, reg, entity_id
        self.name, self.features, self.attributes = name, VacuumEntityFeature(features), dict(attributes or {})
        if device_id is not None:
            reg.add_device(device_id, manufacturer, model, configuration_url, name)
        if platform:
            reg.add(entity_id, platform, f"{device_id or entity_id}_vacuum", device_id)
        self.battery_id = None
        if battery_sensor and device_id is not None:
            self.battery_id = f"sensor.{entity_id.split('.', 1)[1]}_battery"
            reg.add(self.battery_id, platform, f"{device_id}_battery", device_id, original_device_class="battery")
            hass.states.set(self.battery_id, str(battery), {"unit_of_measurement": "%", "device_class": "battery"})
        self.set(activity)
        for service, then in (("start", "cleaning"), ("pause", "paused"), ("return_to_base", "returning")):
            hass.services.handlers[("vacuum", service)] = self._handler(then, hass.services.handlers.get(("vacuum", service)))

    def set(self, activity: str, **attrs: Any) -> None:
        self.attributes.update(attrs)
        self.hass.states.set(self.entity_id, activity, {"friendly_name": self.name,
                                                       "supported_features": self.features, **self.attributes})

    def _handler(self, activity: str, other: Any):
        """The service for this vacuum; another vacuum's call goes on to the handler made before it."""
        def handle(data: dict) -> Any:
            if data.get("entity_id") == self.entity_id:
                return self.set(activity)
            return other(data) if other else None
        return handle


def valetudo_mqtt_robot(hass, reg: FakeRegistry, entity_id: str = "vacuum.valetudo_robot", *,
                        device_id: str = "3c4d5e6f", url: str | None = "http://valetudo-robot.local") -> FakeHaVacuum:
    """A robot running Valetudo, as its own MQTT discovery puts it in Home Assistant: the device's manufacturer
    "Valetudo", its model "<maker> <model>" and configuration_url http://<its zeroconf name> (Valetudo
    backend/lib/mqtt/homeassistant/HassController.js:76-85); the vacuum through core mqtt, START, STOP, RETURN_HOME
    and CLEAN_SPOT by default and PAUSE among the rest (mqtt/vacuum.py:98-109); its "Map data" camera, unique id
    "<identifier>_camera_MapData" (InLineHassComponent.js:18, MapNodeMqttHandle.js:109-124); its battery sensor.
    Contracts §5.5."""
    vac = FakeHaVacuum(hass, reg, entity_id, name="Valetudo robot", platform="mqtt", device_id=device_id,
                       manufacturer="Valetudo", model="Dreame L10S Ultra", configuration_url=url, battery=100,
                       features=CARD_BUTTONS | VacuumEntityFeature.STOP | VacuumEntityFeature.CLEAN_SPOT
                       | VacuumEntityFeature.STATE)
    reg.add("camera.valetudo_robot_map_data", "mqtt", "ValetudoRobot_camera_MapData", device_id, name="Map data")
    return vac


# ── a robot of the Dreame family through Home Assistant: the owner's MOVA P10 (robot_dreame.py) ─────────

# A MOVA P10 Pro Ultra as one behaved, on an invented floor (tests/fixtures/vacuum/dreame_p10_house.json): its map's fit
# onto the floor "main", its live camera's calibration and colours, its charger in the maps it made again, the rooms,
# the zones that reached the right room, its vacuum attributes and Home Assistant's history of its states.
P10_HOUSE: dict = json.loads((FIXTURES / "dreame_p10_house.json").read_text(encoding="utf-8"))
P10_TO_M: list[float] = P10_HOUSE["fit"]["to_m"]
MIN_BATTERY = 15                         # capability.min_battery, dreame/types.py:3269: go-to and mapping refuse at it
GOTO_BOX_MM = 100                        # go_to's "already there" box, dreame/device.py:5146-5151 (grid 50 mm × 2)
# exceptions.<key>.message, dreame strings.json:3005-3110
DREAME_MESSAGES = {
    "already_at_coordinate": "The robot is already on the selected coordinate",
    "coordinate_outside_map": "Coordinate ({x}, {y}) is not inside the map",
    "low_battery": "The battery is too low, charge the vacuum first",
    "unavailable_while_draining": "This action is unavailable while draining or self repairing/testing",
    "fast_mapping_mop_installed": "Please make sure the mop pad is not installed before fast mapping",
    "invalid_action": "Invalid action or command: {action}",
}
# The vacuum's `error` attribute for the error sensor's word, as the owner's P10 showed them (plan §13).
DREAME_ERRORS = {"no_error": "No error", "mop_removed": "Mop removed", "water_tank_dry": "Water tank dry"}


def p10_rooms() -> dict[str, dict]:
    """The invented floor's rooms as PadSpan's fabric holds them (rooms_flat): polygons in metres, floor "main"."""
    return {n: {"type": "poly", "floor_id": "main", "points_m": [list(p) for p in r["points_m"]]}
            for n, r in P10_HOUSE["rooms"].items()}


def _inverse(aff: list[float]) -> list[float]:
    a, b, c, d, e, f = aff
    det = a * e - b * d
    return [e / det, -b / det, (b * f - c * e) / det, -d / det, a / det, (c * d - a * f) / det]


def _aff(aff: list[float], x: float, y: float) -> tuple[float, float]:
    return aff[0] * x + aff[1] * y + aff[2], aff[3] * x + aff[4] * y + aff[5]


def _inside(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    hit = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i - 1], poly[i]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


class DreameDeviceError(Exception):
    """dreame/exceptions.py InvalidActionException: a key and its placeholders, what the coordinator words."""

    def __init__(self, key: str, **placeholders: Any) -> None:
        super().__init__(key)
        self.translation_key, self.translation_placeholders = key, placeholders


class FakeDreame:
    """Tasshack's dreame_vacuum v2.0.3 with the owner's MOVA P10 Pro Ultra (mova.vacuum.r2491a, firmware 4.3.9_1753, the
    MOVAhome cloud) in Home Assistant, as PadSpan reads it in-process: its registry entries and device, its states and
    its services, from vacuum.py:161-277 and 1097-1204 (services), device.py:4763-4823 (clean_zone), 5097-5197 (go_to),
    5332-5366 (start_fast_mapping), 8204-8221 (status), 9489-9513 (charging, docked), 11080-11172 (attributes),
    camera.py:1196-1259 (the live camera's attributes), entity.py:150 and button.py:213-218 (unique ids), and
    coordinator.py:567-606 (a refusal as a HomeAssistantError with its translation key). What the owner's robot showed
    on 2026-11-27 wins over the source where they differ (plan §13-§17, the fixture):

    - Home Assistant's state stays `docked` through a fast mapping run while its status says fast_mapping and it moves.
    - Its map is not saved (map_count 0, no rooms) until a mapping run ends on its dock with enough battery; every job
      then makes the map again, with a new map_id, its charger near (0, 0) (-137, 4 and -113, 15 seen).
    - Its place arrives about every 2.6 s while it moves: a new frame every `frame_every` ticks of TICK_S then, every
      `idle_frame_every` standing; `freeze` stops them (a robot gone quiet).
    - A go-to stop reads standby (its capabilities include cruising, so it cruises: `mode`, `cruise_end`).
    - A zone clean reads zone_cleaning, then returning, then charging on its dock.
    - A job paused on its dock (a dry water tank) reads charging while Home Assistant says paused.

    Its floor is the rooms the robot reached (the fixture's "inside" and "partly"), in its own millimetres through the
    fit turned round, turned again by `turn_deg` about its dock: a map made in another frame. Time moves only by
    tick(): a test calls it, or the run engine's wait does (tests/test_robot_dreame.py)."""

    TICK_S = 3.0
    SPEED_MM = 2500.0                    # how far it gets in one tick (illustrative)

    def __init__(self, hass, reg: FakeRegistry, *, name: str = "p10_pro_ultra", device_id: str = "5f0c1d2e",
                 mac: str = "d4:f0:ea:5a:b1:c2", mode: str = "cruise", cruise_end: str = "standby",
                 saved: bool = False, mapped: bool = True, located: bool = True, battery: int = 96,
                 on_power: bool = True, turn_deg: float = 0.0, dock: tuple[float, float] = (-137.0, 4.0),
                 frame_every: int = 1, idle_frame_every: int = 10, button: bool = True, json_camera: bool = True,
                 features: int = 31676, layout: dict[int, list[str]] | None = None, dock_a: float = 0.0,
                 saved_id: int = 1, saved_camera: bool = False) -> None:
        self.hass, self.reg = hass, reg
        self.eid, self.cam = f"vacuum.{name}", f"camera.{name}_map"
        self.json_cam, self.saved_cam = f"camera.{name}_map_data", f"camera.{name}_map_1"
        self.battery_id, self.button = f"sensor.{name}_battery_level", f"button.{name}_start_fast_mapping"
        self.mode, self.cruise_end, self.mapped, self.located = mode, cruise_end, mapped, located
        self.battery, self.on_power, self.turn_deg, self.dock = battery, on_power, turn_deg, dock
        # Its charger's heading (charger_position `a`), the id its saved map gets, and that map's own camera
        # (camera.<name>_map_1, unique id "<mac>_map_1": map_id, map_name, its recovery copies), as the owner's P10
        # showed them on 2026-11-30 (saved_map_id 10, "Map 1", two copies). shows_dock False: no charger_position yet
        # (the first seconds of a fast mapping run).
        self.dock_a, self.saved_id, self.saved_camera, self.shows_dock = dock_a, saved_id, saved_camera, True
        # Its recovery copies of the saved map: (index, picture key's date, kind), oldest first.
        self.copies: list[tuple[int, str, str]] = [(1, "11/30/26 17:44:32", "Original Map"),
                                                   (2, "11/30/26 17:55:34", "Edited Map")] if saved_camera else []
        self.restored: list[int] = []
        self.frame_every, self.idle_frame_every, self.features = frame_every, idle_frame_every, features
        self.freeze = False                  # no new map frames (a robot that stopped answering)
        self.dies_mapping = False            # its battery runs out in a mapping run, away from its dock (plan §14)
        # A mapping run's map saved this many ticks after it docks (0: as it docks); meanwhile its camera still shows
        # the saved map from before the run, as a robot's saved map can show a little after it docks.
        self.save_after_dock = 0
        self._save_due: int | None = None
        self.translated = True               # refusals carry their translation key (else the English words only)
        self.key_on_cause = False            # the key only on the error's __cause__
        self.goto_block_s = 0.0              # how long a vacuum_goto call blocks
        self.draining = False
        self.error = "no_error"
        self.x, self.y, self.a = float(dock[0]), float(dock[1]), 0.0
        self.status, self.ha = "charging" if on_power else "idle", "docked" if on_power else "idle"
        self.charging_status = "charging" if on_power else "not_charging"
        self.job: str | None = None          # goto | zone | segment | clean | map | return
        self.paused = False
        self.tour: list[tuple[float, float]] = []
        self.zones: list[list[int]] = []
        self.cleaned_area = self.cleaning_time = 0
        self.map_id, self.frame_id, self.t = 2, 41, 0.0
        self.saved = saved
        self.names: dict[int, str] = {}
        # Its saved rooms, each made of pieces of its floor (floor()'s rooms, or a half of the living room, PIECES):
        # one room per room it reached unless a test lays them out otherwise (its rooms not drawn as PadSpan's).
        self.layout_asked = layout
        self.layout: dict[int, list[str]] = {}
        self.split_lines: list[list[float]] = []      # every split line sent, in its millimetres
        self.ticks = 0
        self.frame_pos: tuple[float, float, float] | None = None
        self.frame_t = 0.0
        reg.add_device(device_id, "Dreametech™", P10_HOUSE["model"], None, "P10 Pro Ultra")
        reg.add(self.eid, "dreame_vacuum", f"{mac}_dreame_vacuum", device_id, translation_key="dreame_vacuum")
        reg.add(self.cam, "dreame_vacuum", f"{mac}_map_map", device_id, translation_key="map")
        if json_camera:
            reg.add(self.json_cam, "dreame_vacuum", f"{mac}_map_map_data", device_id, disabled_by="integration",
                    translation_key="map_data")
        reg.add(self.battery_id, "dreame_vacuum", f"{mac}_battery_level", device_id, original_device_class="battery",
                translation_key="battery_level")
        if button:
            reg.add(self.button, "dreame_vacuum", f"{mac}_start_fast_mapping", device_id,
                    translation_key="start_fast_mapping")
        if saved_camera:
            reg.add(self.saved_cam, "dreame_vacuum", f"{mac}_map_1", device_id, translation_key="saved_map")
        if saved:
            self.saved = False                   # its saved map from before, under saved_id
            self._save_map()
        s = hass.services
        for key, fn in ((("dreame_vacuum", "vacuum_goto"), self._goto), (("dreame_vacuum", "vacuum_clean_zone"), self._zone),
                        (("dreame_vacuum", "vacuum_clean_segment"), self._segment),
                        (("dreame_vacuum", "vacuum_rename_segment"), self._rename),
                        (("dreame_vacuum", "vacuum_split_segments"), self._split),
                        (("dreame_vacuum", "vacuum_merge_segments"), self._merge),
                        (("dreame_vacuum", "vacuum_backup_map"), self._backup),
                        (("dreame_vacuum", "vacuum_restore_map"), self._restore),
                        (("vacuum", "start"), self._start), (("vacuum", "pause"), self._pause),
                        (("vacuum", "stop"), self._stop), (("vacuum", "return_to_base"), self._home),
                        (("button", "press"), self._press)):
            s.handlers[key] = self._mine(fn, s.handlers.get(key), self.button if key[0] == "button" else self.eid)
        self._frame()
        self.publish()

    # ── its floor, in its own frame ──
    def floor(self) -> dict[str, list[tuple[float, float]]]:
        """The rooms it reached, in its millimetres (turned by turn_deg about its dock's corner of the map)."""
        inv, t = _inverse(P10_TO_M), math.radians(self.turn_deg)
        out = {}
        for n, r in P10_HOUSE["rooms"].items():
            if r["reached"] not in ("inside", "partly"):
                continue
            pts = [_aff(inv, x, y) for x, y in r["points_m"]]
            out[n] = [(math.cos(t) * x - math.sin(t) * y, math.sin(t) * x + math.cos(t) * y) for x, y in pts]
        return out

    def check_point(self, x: float, y: float) -> bool:
        """MapData.check_point (types.py:5074-5085): on its floor."""
        return any(_inside(x, y, p) for p in self.floor().values())

    MARGIN_PX = 58                       # as the P10 draws it: its floor's box and 58 px round it

    def frame(self) -> tuple[int, int, int, int]:
        """(width, height, x, y): its picture's size and where its (0, 0) is on it. As the owner's robot drew it in
        its own frame; a map made in a turned frame is drawn round its floor's box, as the camera sizes it."""
        cam = P10_HOUSE["camera"]
        if not self.turn_deg:
            c0 = cam["calibration_points"][0]["map"]
            return cam["width"], cam["height"], c0["x"], c0["y"]
        pts = [p for poly in self.floor().values() for p in poly]
        s, m = cam["mm_per_px"], self.MARGIN_PX
        x0, x1 = min(p[0] for p in pts) / s, max(p[0] for p in pts) / s
        y0, y1 = min(p[1] for p in pts) / s, max(p[1] for p in pts) / s
        return round(x1 - x0) + 2 * m, round(y1 - y0) + 2 * m, round(-x0) + m, round(y1) + m

    def picture(self) -> bytes:
        """Its live map as the camera draws it (the fixture's camera: its floor's box and 58 px round it, 12.5 mm a
        pixel, y up; transparent outside, floor and walls in their colours). A robot with no map: a blank picture."""
        from PIL import Image, ImageDraw
        cam = P10_HOUSE["camera"]
        if not self.mapped:
            im = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        else:
            w, h, ox, oy = self.frame()
            im = Image.new("RGBA", (w, h), tuple(cam["colours"]["outside"]))
            d = ImageDraw.Draw(im)
            for poly in self.floor().values():
                d.polygon([(ox + x / cam["mm_per_px"], oy - y / cam["mm_per_px"]) for x, y in poly],
                          fill=tuple(cam["colours"]["floor"]), outline=tuple(cam["colours"]["wall"]), width=3)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()

    # The living room cut in two where its L turns (world metres; tests/fixtures/vacuum/dreame_p10_house.json).
    HALVES = {"Living Room|a": [(0.6, -9.0), (3.6, -9.0), (3.6, 1.0), (0.6, 1.0)],
              "Living Room|b": [(3.6, -9.0), (7.8, -9.0), (7.8, -4.0), (3.6, -4.0)]}

    def pieces(self) -> dict[str, list[tuple[float, float]]]:
        """What its rooms are made of, in its millimetres: the rooms it reached, and the living room's two halves."""
        inv, t = _inverse(P10_TO_M), math.radians(self.turn_deg)
        out = self.floor()
        for n, poly in self.HALVES.items():
            pts = [_aff(inv, x, y) for x, y in poly]
            out[n] = [(math.cos(t) * x - math.sin(t) * y, math.sin(t) * x + math.cos(t) * y) for x, y in pts]
        return out

    @staticmethod
    def _centroid(polys: list[list[tuple[float, float]]]) -> tuple[float, float, float]:
        sa = sx = sy = 0.0
        for poly in polys:
            for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
                c = x1 * y2 - x2 * y1
                sa, sx, sy = sa + c, sx + (x1 + x2) * c, sy + (y1 + y2) * c
        return sx / (3 * sa), sy / (3 * sa), sa / 2

    def segments(self) -> dict[int, dict[str, Any]]:
        """Its rooms (one per room it reached until its map is saved): each its box and its centre (the area's,
        where the camera draws its name), and the PadSpan room its first piece was drawn from."""
        out, pieces = {}, self.pieces()
        layout = self.layout if self.saved else {k: [n] for k, n in enumerate(sorted(self.floor()), 1)}
        for k, names in sorted(layout.items()):
            polys = [pieces[n] for n in names]
            xs, ys = [p[0] for q in polys for p in q], [p[1] for q in polys for p in q]
            cx, cy, _a = self._centroid(polys)
            out[k] = {"room": names[0].split("|")[0], "x0": round(min(xs)), "y0": round(min(ys)), "x1": round(max(xs)),
                      "y1": round(max(ys)), "x": round(cx), "y": round(cy)}
        return out

    def _save_map(self) -> None:
        if self.saved:
            self.saved_id += 1                   # a map saved again over its saved map is saved under a new id
        self.saved = True
        self.layout = {k: list(v) for k, v in self.layout_asked.items()} if self.layout_asked else {
            k: [n] for k, n in enumerate(sorted(self.floor()), 1)}
        self.names = {k: f"Room {k}" for k in self.layout}

    # ── what Home Assistant holds ──
    @property
    def running(self) -> bool:
        return self.job is not None and not self.paused

    @property
    def at_dock(self) -> bool:
        return math.dist((self.x, self.y), self.dock) <= 100

    @property
    def docked(self) -> bool:
        """device.py:9496-9513: charging or charged on its dock, and not running, mapping or cruising."""
        return self.charging_status in ("charging", "charging_completed") and not self.running and self.at_dock

    def vacuum_attributes(self) -> dict[str, Any]:
        a = dict(P10_HOUSE["vacuum"]["attributes"])
        a.update({"status": self.status, "battery": self.battery,
                  "charging": self.charging_status == "charging" and self.battery < 100, "docked": self.docked,
                  "located": self.located, "started": self.job is not None, "paused": self.paused,
                  "running": self.running, "returning": self.job == "return",
                  "segment_cleaning": self.job == "segment", "zone_cleaning": self.job == "zone",
                  "cruising": self.job == "goto", "vacuum_state": self.ha, "has_saved_map": self.saved,
                  "has_error": self.error != "no_error", "mapping": self.job == "map",
                  "map_count": 1 if self.saved else 0, "error": DREAME_ERRORS.get(self.error, self.error),
                  "cleaned_area": self.cleaned_area, "cleaning_time": self.cleaning_time})
        if self.saved:                                   # device.py:11155-11172, only with a map list
            a["selected_map"], a["selected_map_id"] = "Map 1", 1
            a["rooms"] = {"Map 1": [{"id": k, "name": self.names[k], "icon": "mdi:home-outline", "type": 0, "index": 0}
                                    for k in sorted(self.segments())]}
            a["current_segment"] = 0
        return a

    def camera_attributes(self) -> dict[str, Any]:
        cam = P10_HOUSE["camera"]
        out: dict[str, Any] = {"charger_position": DreamePoint(round(self.dock[0]), round(self.dock[1]), round(self.dock_a))}
        if not self.shows_dock:
            out.pop("charger_position")
        if self.located and self.frame_pos is not None:
            out["vacuum_position"] = DreamePoint(*self.frame_pos)
        out["map_id"] = self.map_id
        if self.saved:
            out["saved_map_id"] = self.saved_id
            out["rooms"] = {k: {**dreame_room(k, s["x0"], s["y0"], s["x1"], s["y1"], self.names[k]), "x": s["x"],
                                "y": s["y"]} for k, s in self.segments().items()}
        out.update({"rotation": 0, "updated_at": datetime.fromtimestamp(1796040000.0 + self.frame_t),
                    "active_areas": [{"x0": z[0], "y0": z[1], "x1": z[2], "y1": z[1], "x2": z[2], "y2": z[3],
                                      "x3": z[0], "y3": z[3], "angle": None} for z in self.zones],
                    "virtual_walls": [], "no_go_areas": [], "no_mopping_areas": [], "is_empty": False,
                    "frame_id": self.frame_id, "startup_method": "Through App"})
        if self.mapped:                          # 12.5 mm a pixel, y up, from where its (0, 0) is drawn
            _w, _h, ox, oy = self.frame()
            k = 1000 / cam["mm_per_px"]
            out["calibration_points"] = [{"vacuum": {"x": vx, "y": vy}, "map": {"x": round(ox + vx / 1000 * k),
                                                                                "y": round(oy - vy / 1000 * k)}}
                                         for vx, vy in ((0, 0), (1000, 0), (0, 1000))]
        else:                                    # the renderer's before a map is in (map.py:7424-7455)
            out["calibration_points"] = [{"vacuum": {"x": v[0], "y": v[1]}, "map": {"x": 0, "y": 0}}
                                         for v in ((0, 0), (1000, 0), (0, 1000))]
        out["color_scheme"] = "Dreame Light"
        return out

    def publish(self) -> None:
        """Every entity writes its state (async_write_ha_state)."""
        st = self.hass.states
        st.set(self.eid, self.ha, {**self.vacuum_attributes(), "friendly_name": "P10 Pro Ultra  P10 Pro Ultra",
                                   "supported_features": VacuumEntityFeature(self.features)})
        st.set(self.cam, datetime.fromtimestamp(1796040000.0 + self.frame_t).isoformat(), self.camera_attributes())
        st.set(self.battery_id, str(self.battery), {"unit_of_measurement": "%", "device_class": "battery"})
        st.set(self.button, "unknown", {})
        if self.saved_camera:
            st.set(self.saved_cam, "idle", self.saved_camera_attributes())

    def saved_camera_attributes(self) -> dict[str, Any]:
        """Its saved map's own camera (camera.py's saved map camera): map_id, map_name, recovery_map_list (newest
        first, as the owner's) and recovery_map_picture ("<date>: Map<n> (<kind>)" to its proxy address with
        index=<n>)."""
        def iso(d: str) -> str:
            return datetime.strptime(d, "%m/%d/%y %H:%M:%S").strftime("%Y-%m-%d %H:%M")
        return {"map_id": self.saved_id, "map_name": "Map 1",
                "recovery_map_list": [{"date": iso(d), "map_type": k, "object_name": f"ali_dreame/x/{99 + i}"}
                                      for i, d, k in reversed(self.copies)],
                "recovery_map_picture": {f"{d}: Map{i} ({k})": f"/api/camera_recovery_map_proxy/{self.saved_cam}?token=t"
                                                                f"&index={i}&v=1" for i, d, k in self.copies}}

    def set(self, **kw: Any) -> None:
        """Change it from the test (status, ha, charging_status, battery, error, paused, ...), then publish."""
        for k, v in kw.items():
            setattr(self, k, v)
        self.publish()

    # ── time ──
    def _frame(self) -> None:
        self.frame_id += 1
        self.frame_t = self.t
        self.frame_pos = (round(self.x), round(self.y), round(self.a))

    def tick(self, n: int = 1) -> None:
        """TICK_S of its time, n times: it moves on with its job and its camera sends a frame when one is due."""
        for _ in range(n):
            self.t += self.TICK_S
            self.ticks += 1
            self._step()
            if self._save_due is not None and self.job is None:
                self._save_due -= 1
                if self._save_due <= 0:
                    self._save_due = None
                    self._save_map()
            active = self.running or self.status == "standby"     # device.py:9628-9630: standby counts as active
            every = self.frame_every if active else self.idle_frame_every
            if not self.freeze and self.ticks % max(1, every) == 0:
                self._frame()
        self.publish()

    def _towards(self, tx: float, ty: float) -> bool:
        d = math.dist((self.x, self.y), (tx, ty))
        if d > 1e-6:
            self.a = math.degrees(math.atan2(ty - self.y, tx - self.x)) % 360
        if d <= self.SPEED_MM:
            self.x, self.y = tx, ty
            return True
        self.x += (tx - self.x) / d * self.SPEED_MM
        self.y += (ty - self.y) / d * self.SPEED_MM
        return False

    def _step(self) -> None:
        if not self.running:
            return
        if self.job in ("zone", "segment", "clean", "map"):
            self.cleaned_area += 2
            self.cleaning_time += 1
        if self.job == "map":
            self.battery = max(0, self.battery - 2)
            if self.dies_mapping and self.battery <= MIN_BATTERY:
                # The owner's P10, 11:41: it ended where it was, its map not saved, and shut down.
                self.job, self.tour, self.status, self.ha, self.charging_status = None, [], "standby", "idle", "not_charging"
                return
        if not self.tour:
            return
        if not self._towards(*self.tour[0]):
            return
        self.tour.pop(0)
        if self.tour:
            return
        if self.job == "goto":
            if self.mode == "cruise" and self.cruise_end == "cruising_point":
                self.status, self.ha = "cruising_point", "cleaning"       # a cruise that stays as it was (UNVERIFIED)
            else:                                             # the owner's P10 stood in standby at a go-to stop
                self.job, self.ha = None, "idle"
                self.status = "idle" if self.mode == "cruise" and self.cruise_end == "idle" else "standby"
        elif self.job == "return":
            self.job, self.zones = None, []
            self.charging_status = "charging" if self.on_power else "not_charging"
            self.status, self.ha = ("charging", "docked") if self.on_power else ("idle", "idle")
            if not self.saved and self._save_due is None:
                self.map_id += 1                              # an unsaved map is made again on every run (plan §16)
        else:                                                 # a clean or a mapping run done: home
            if self.job == "map" and self.battery > MIN_BATTERY:
                if self.save_after_dock:
                    self._save_due = self.save_after_dock
                else:
                    self._save_map()
            self.job, self.status, self.ha = "return", "returning", "returning"
            self.tour = [self.dock]

    # ── its services ──
    def _mine(self, fn, other, target: str):
        def handle(data: dict) -> Any:
            if data.get("entity_id") == target:
                return fn(data)
            return other(data) if other else None
        return handle

    def _refuse(self, key: str, **ph: Any):
        """coordinator.raise_error: the robot's key on a HomeAssistantError (on its cause only, or the English words
        alone where Home Assistant takes no translation arguments)."""
        err = ha_error(self.hass.services.error)
        text = DREAME_MESSAGES.get(key, key.replace("_", " ").capitalize()).format(**ph)
        cause = DreameDeviceError(key, **ph)
        if self.key_on_cause:
            raise err(text) from cause
        if self.translated:
            raise err(text, "dreame_vacuum", key) from cause
        raise err(text) from cause

    def _begin(self, job: str, tour: list[tuple[float, float]], status: str, ha: str = "cleaning") -> None:
        if self.draining:
            self._refuse("unavailable_while_draining")
        self.job, self.paused, self.tour, self.status, self.ha = job, False, list(tour), status, ha
        self.charging_status = "not_charging"
        self.publish()

    async def _goto(self, data: dict) -> None:
        x, y = int(data["x"]), int(data["y"])                # vol.Coerce(int)
        if self.draining:
            self._refuse("unavailable_while_draining")
        if not self.check_point(x, y):
            self._refuse("coordinate_outside_map", x=x, y=y)
        if self.battery <= MIN_BATTERY:
            self._refuse("low_battery")
        if self.mode == "emulated" and self.frame_pos and abs(x - self.frame_pos[0]) <= GOTO_BOX_MM \
                and abs(y - self.frame_pos[1]) <= GOTO_BOX_MM:
            self._refuse("already_at_coordinate")
        self.cleaned_area = self.cleaning_time = 0          # device.py:5110-5111
        self._begin("goto", [(x, y)], "cruising_point")
        if self.goto_block_s:
            await asyncio.sleep(self.goto_block_s)

    def _zone(self, data: dict) -> None:
        zones = data["zone"] if isinstance(data["zone"][0], list) else [data["zone"]]
        self.zones = [[int(v) for v in z] for z in zones]
        tour = [((z[0] + z[2]) / 2, (z[1] + z[3]) / 2) for z in self.zones]
        self._begin("zone", tour, "zone_cleaning")

    def _segment(self, data: dict) -> None:
        segs = self.segments()
        ids = data["segments"] if isinstance(data["segments"], list) else [data["segments"]]
        self._begin("segment", [(segs[i]["x"], segs[i]["y"]) for i in ids if i in segs], "room_cleaning")

    def _split(self, data: dict) -> None:
        """device.py:7118-7140: sent, its answer never read. On the map (illustrative): the room's pieces on the
        line's two sides, the far side a new room with the next id ("Room <id>"); a line that leaves every piece on one
        side changes nothing. Each piece goes by its centre."""
        k, (x1, y1, x2, y2) = int(data["segment"]), (float(v) for v in data["line"])
        if not self.saved or k not in self.layout:
            return
        self.split_lines.append([x1, y1, x2, y2])
        pieces = self.pieces()
        side = {n: (x2 - x1) * (self._centroid([pieces[n]])[1] - y1) - (y2 - y1) * (self._centroid([pieces[n]])[0] - x1) > 0
                for n in self.layout[k]}
        keep, away = [n for n, s in side.items() if s], [n for n, s in side.items() if not s]
        if not keep or not away:
            return
        new = max(self.layout) + 1
        self.layout[k], self.layout[new] = keep, away
        self.names[new] = f"Room {new}"
        self.publish()

    def _merge(self, data: dict) -> None:
        """device.py:7093-7116: the first two rooms sent, its answer never read. On the map (illustrative): two
        rooms that touch (their boxes within 300 mm) become the first one; two that do not are left as they are."""
        a, b = (int(v) for v in data["segments"][:2])
        segs = self.segments()
        if not self.saved or a not in segs or b not in segs or a == b:
            return
        sa, sb = segs[a], segs[b]
        if sa["x0"] > sb["x1"] + 300 or sb["x0"] > sa["x1"] + 300 or sa["y0"] > sb["y1"] + 300 or sb["y0"] > sa["y1"] + 300:
            return
        self.layout[a] += self.layout.pop(b)
        self.names.pop(b, None)
        self.publish()

    def _backup(self, data: dict) -> None:
        """dreame_vacuum.vacuum_backup_map: a new recovery copy of the saved map (illustrative: up to four kept)."""
        if not self.saved:
            self._refuse("invalid_action", action="backup_map")
        n = max((c[0] for c in self.copies), default=0) + 1
        self.copies = (self.copies + [(n, "12/01/26 09:00:00", "Edited Map")])[-4:]
        self.publish()

    def _restore(self, data: dict) -> None:
        """dreame_vacuum.vacuum_restore_map: the saved map put back from a copy (illustrative: its first frame)."""
        self.restored.append(int(data["recovery_map_index"]))
        self.turn_deg = 0.0
        self.publish()

    def _rename(self, data: dict) -> None:
        if not self.saved or int(data["segment_id"]) not in self.names:
            self._refuse("invalid_action", action="set_segment_name")
        self.names[int(data["segment_id"])] = str(data["segment_name"])
        self.publish()

    def _start(self, data: dict) -> None:
        """device.py start: a held job goes on; otherwise a clean of every room it reached."""
        if self.paused and self.job:
            self.paused = False
            self.status, self.ha = {"zone": "zone_cleaning", "segment": "room_cleaning"}.get(self.job, "cleaning"), "cleaning"
            self.publish()
            return
        segs = self.segments()
        self._begin("clean", [(s["x"], s["y"]) for s in segs.values()], "cleaning")

    def _pause(self, data: dict) -> None:
        if self.job:
            self.paused, self.status, self.ha = True, "paused", "paused"
            self.publish()

    def _stop(self, data: dict) -> None:
        """device.py:4621-4676: the job ends where it is, standby."""
        self.job, self.paused, self.tour, self.zones = None, False, [], []
        self.status, self.ha = ("charging", "docked") if self.at_dock and self.on_power else ("standby", "idle")
        self.charging_status = "charging" if self.at_dock and self.on_power else "not_charging"
        self.publish()

    def _home(self, data: dict) -> None:
        if self.at_dock and not self.job:
            return
        self._begin("return", [self.dock], "returning", "returning")

    def _press(self, data: dict) -> None:
        """button.press on its "Start fast mapping": device.py:5332-5366. Home Assistant's state stays docked."""
        if self.battery <= MIN_BATTERY:
            self._refuse("low_battery")
        tour = [(s["x"], s["y"]) for s in self.segments().values()]
        self.cleaned_area = self.cleaning_time = 0
        self._begin("map", tour, "fast_mapping", ha="docked")
class FakeBeaconHa(FakeHaVacuum):
    """A Dreame robot through Home Assistant as the Beacon improvement program reads it (contracts §21.4.3,
    §21.11.1): Tasshack dreame_vacuum v2.0.3's job attributes on the vacuum entity (vacuum.py extra_state_attributes:
    status, cleaned_area in m², cleaning_time in minutes, cleaning_mode, started, paused, returning_paused,
    scheduled_clean, docked). vacuum.pause keeps the job and its numbers (dreame/device.py:4678-4716); vacuum.start on
    a paused job resumes it as its own task (device.py:4478-4600), or, with new_job_on_resume, starts a new one with
    time and area back to 0, as go_to does to a paused clean (device.py:5110-5111): the first-run check's failure."""

    def __init__(self, hass, reg: FakeRegistry, entity_id: str = "vacuum.mova_p10", *, task: str = "Zone cleaning",
                 area: float = 12.0, minutes: float = 9.0, mode: str = "Sweeping", **kw: Any) -> None:
        self.task, self.new_job_on_resume = task, False
        super().__init__(hass, reg, entity_id, name="MOVA P10 Pro Ultra", platform="dreame_vacuum",
                         device_id=kw.pop("device_id", "5f0c1d2e"), manufacturer="Dreame",
                         activity=kw.pop("activity", "cleaning"),
                         attributes={"status": task, "cleaned_area": area, "cleaning_time": minutes,
                                     "cleaning_mode": mode, "started": True, "paused": False,
                                     "returning_paused": False, "scheduled_clean": False, "docked": False},
                         **kw)
        hass.services.handlers[("vacuum", "pause")] = self._pause
        hass.services.handlers[("vacuum", "start")] = self._start

    def _pause(self, data: dict) -> None:
        if data.get("entity_id") == self.entity_id:
            self.set("paused", status="Paused", paused=True)

    def _start(self, data: dict) -> None:
        if data.get("entity_id") != self.entity_id:
            return
        if self.attributes.get("paused") and self.new_job_on_resume:
            self.set("cleaning", status="Cleaning", paused=False, cleaned_area=0, cleaning_time=0, started=True)
        else:
            self.set("cleaning", status=self.task, paused=False, started=True)


def beacon_ha_driver(hass, vs, entity_id: str = "vacuum.mova_p10"):
    """The picked robot's Home Assistant driver with beacon_pause on, as a kind whose resume was checked turns it on
    (DreameDriver, contracts §21.12 hook 3: not on this branch)."""
    from custom_components.padspan_ha import robot_ha as rh  # noqa: PLC0415 — the fakes import nothing of PadSpan's

    class BeaconHaDriver(rh.HaVacuumDriver):
        beacon_pause = True

    return BeaconHaDriver(hass, vs, entity_id, rh.profile(hass, entity_id))
