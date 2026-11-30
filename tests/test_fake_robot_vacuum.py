"""The fake dreame_vacuum for the throwaway Home Assistant (tools/fake_robot_vacuum).

It must show what Tasshack's dreame_vacuum v2.0.3 shows, closely enough for
PadSpan's robot drivers to be run against it on a real Home Assistant: the
simulated robot (refusals in the source's order, the go-to's statuses, map
frames on the cloud's cadence), the entities on the suite's stubs, and
PadSpan's own importer reading what it shows. It must never reach the
integration or its HACS zip.
"""

from __future__ import annotations

import enum
import importlib
import importlib.util
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "tools" / "fake_robot_vacuum" / "custom_components" / "dreame_vacuum"
if not (PKG / "robot.py").is_file():
    # A generated PadSpan Bright tree carries the integration and the tests, not tools/.
    pytest.skip("no tools/ in this tree (a Bright build)", allow_module_level=True)

from custom_components.padspan_ha import vacuum_import as vi  # noqa: E402

_spec = importlib.util.spec_from_file_location("fake_dreame_robot", PKG / "robot.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

T0 = 1_000_000.0
TARGET = (1190, 698)          # ESPresense's first waypoint on a stock P10; in the fake's kitchen


def _run(robot, seconds: float, step: float = 0.5, each=None) -> list[tuple]:
    """Advance the robot; the (t, status, activity) at every change. `each()` runs after every step."""
    out, t = [], robot._t
    for _ in range(int(seconds / step)):
        t += step
        robot.advance(t)
        if each:
            each()
        seen = (robot.status, robot.activity)
        if not out or out[-1][1:] != seen:
            out.append((round(t - T0, 1), *seen))
    return out


def _encoded(attrs: dict) -> dict:
    """The attributes as Home Assistant's JSON carries them (helpers/json.py json_encoder_default)."""
    def default(o):
        if hasattr(o, "as_dict"):
            return o.as_dict()
        if isinstance(o, datetime):
            return o.isoformat()
        raise TypeError(o)
    return json.loads(json.dumps(attrs, default=default))


def _shown(robot) -> tuple:
    """What the live camera shows: (frame_id, updated_at, vacuum_position as a dict)."""
    a = robot.camera_attributes("map")
    return a["frame_id"], a["updated_at"], a["vacuum_position"].as_dict()


# ── the simulated robot ──────────────────────────────────────────────────────

def test_point_is_tasshacks_point():
    p = R.Point(1, 2, 90)
    assert p.as_dict() == {"x": 1, "y": 2, "a": 90}
    assert R.Point(1, 2).as_dict() == {"x": 1, "y": 2}           # no `a` when it has none
    assert p == R.Point(1, 2, 90) and p != R.Point(1, 2, 91)
    with pytest.raises(AttributeError):
        p == {"x": 1, "y": 2, "a": 90}                           # reads other.x
    with pytest.raises(TypeError):
        hash(p)


def test_go_to_refusals_come_in_the_sources_order():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    rb.draining, rb.battery = True, 10

    def key(x, y):
        with pytest.raises(R.InvalidActionException) as e:
            rb.go_to(x, y)
        return e.value.translation_key, e.value.translation_placeholders, R.error_message(e.value)

    assert key(9000, 0)[0] == "unavailable_while_draining"      # before the map and the battery
    rb.draining = False
    assert key(9000, -50) == ("coordinate_outside_map", {"x": "9000", "y": "-50"},
                              "Coordinate (9000, -50) is not inside the map")
    assert key(-3240, 0)[0] == "coordinate_outside_map"         # the wall ring is not the map
    assert key(*TARGET)[0] == "low_battery"
    rb.battery = R.MIN_BATTERY
    assert key(*TARGET)[0] == "low_battery"                      # 15 % still refuses
    rb.battery = 80
    dock = R.CHARGER
    assert key(dock[0] + 100, dock[1] - 100)[0] == "already_at_coordinate"
    rb.mode = "cruise"
    rb.go_to(dock[0] + 100, dock[1] - 100)                       # a native cruise never says so
    assert rb.status == "cruising_point"


def test_an_emulated_go_to_stops_on_the_frame_that_shows_it_there():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    assert (rb.status, rb.activity, rb.charging) == ("idle", "docked", False)   # full on the dock
    rb.go_to(*TARGET)
    assert (rb.status, rb.activity, rb.cleaned_area) == ("cruising_point", "cleaning", 0)
    shown = []
    changes = _run(rb, 30, each=lambda: shown.append(_shown(rb)))
    assert changes[-1][1:] == ("standby", "idle")
    stop_t = changes[-1][0]
    assert stop_t % 10 == 0                                      # on a map frame, MOVAhome's 10 s
    assert abs(rb.pos.x - TARGET[0]) <= 100 and abs(rb.pos.y - TARGET[1]) <= 100
    assert rb.go_to_zone is None and not rb.started
    # Read after every tick: the shown place moves only with a new frame_id, and it does move.
    for (f0, _, p0), (f1, _, p1) in zip(shown, shown[1:]):
        assert f1 != f0 or p1 == p0
    assert len({(p["x"], p["y"]) for _, _, p in shown}) >= 2


def test_the_map_editor_stamps_updated_at_without_a_new_frame():
    """Tasshack's map editor (clear_path / set_cruise_points, map.py:1911-1923) stamps the live map 0.2 s
    after a go-to, start, stop and return to base, and when a go-to ends: a new updated_at and camera
    state, with the same frame_id and the place of the last frame. Only a new frame_id means a new place."""
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    _run(rb, 3)                                                  # idle: the next frame is 30 s away
    state0 = rb.camera_state("map")
    writes = []
    rb.listen(lambda: writes.append(_shown(rb)))
    for command in (lambda: rb.go_to(*TARGET), rb.stop, rb.start, rb.return_to_base):
        before = _shown(rb)
        command()
        assert _shown(rb) == before                              # the command's own write: the map as it was
        _run(rb, R.TICK_S)
        after = _shown(rb)
        assert (after[0], after[2]) == (before[0], before[2]) and after[1] > before[1]
        assert writes[-1] == after                               # and the camera writes it
    assert rb.camera_state("map") > state0
    # A go-to's end: the emulated STOP on the frame that shows it there, then the editor's stamp.
    rb.go_to(*TARGET)
    ticks = []
    _run(rb, 30, each=lambda: ticks.append((rb.status, _shown(rb))))
    i = next(i for i, (status, _) in enumerate(ticks) if status == "standby")
    (f0, t0, p0), (f1, t1, p1) = ticks[i][1], ticks[i + 1][1]
    assert (f1, p1) == (f0, p0) and t1 > t0


def test_a_native_cruise_ends_as_set():
    for end, status, activity in (("cruising_point", "cruising_point", "cleaning"), ("idle", "idle", "idle")):
        rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
        rb.mode, rb.cruise_end = "cruise", end
        rb.go_to(*TARGET)
        _run(rb, 30)
        assert (rb.x, rb.y) == TARGET
        assert (rb.status, rb.activity) == (status, activity)


def test_the_map_refreshes_on_the_clouds_cadence():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    assert rb.refresh_s() == 30.0                                # MOVAhome, idle
    rb.go_to(*TARGET)
    assert rb.refresh_s() == 10.0                                # active
    rb.cloud = "other"
    assert rb.refresh_s() == 3.0
    f0 = rb.frame_id
    _run(rb, 6)
    assert rb.frame_id - f0 == 2


def test_start_pause_resume_and_home():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    rb.start()
    assert (rb.status, rb.activity) == ("cleaning", "cleaning")
    _run(rb, 3)
    rb.pause()
    assert (rb.status, rb.activity) == ("paused", "paused")
    here = (rb.x, rb.y)
    _run(rb, 3)
    assert (rb.x, rb.y) == here                                  # paused means still
    rb.start()
    assert (rb.status, rb.activity) == ("cleaning", "cleaning")
    rb.return_to_base()
    assert (rb.status, rb.activity) == ("returning", "returning")
    changes = _run(rb, 60)
    assert changes[-1][1:] in (("charging", "docked"), ("idle", "docked"))
    assert rb.docked and (rb.x, rb.y) == R.CHARGER[:2]
    rb.battery = R.MIN_BATTERY
    with pytest.raises(R.InvalidActionException) as e:
        rb.start()
    assert e.value.translation_key == "low_battery"


def test_the_live_camera_holds_objects_and_hides_them_when_not_located():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    rb.go_to(*TARGET)
    a = rb.camera_attributes("map")
    assert isinstance(a["vacuum_position"], R.Point) and isinstance(a["charger_position"], R.Point)
    assert sorted(a["rooms"]) == [1, 2, 3] and all(isinstance(k, int) for k in a["rooms"])
    assert a["calibration_points"] == R.CALIBRATION
    assert isinstance(a["frame_id"], int) and isinstance(a["updated_at"], datetime)
    assert isinstance(a["active_cruise_points"][1], R.Coordinate)
    assert a["rooms"][3]["name"] == "Hall" and a["rooms"][3]["custom_name"] == "Hall"
    assert isinstance(rb.camera_state("map"), datetime)
    saved = rb.camera_attributes("saved_map")
    assert "vacuum_position" not in saved and saved["selected"] is True
    assert rb.camera_attributes("map_data") == {"map_id": rb.map_id, "saved_map_id": rb.saved_map_id,
                                                "color_scheme": None}
    rb.located = False
    assert rb.camera_attributes("map") == {"calibration_points": R.DEFAULT_CALIBRATION, "color_scheme": None}
    assert rb.camera_state("map") == "unavailable"
    assert rb.camera_attributes("map_data") is None
    assert isinstance(rb.camera_state("saved_map"), datetime)


def test_padspan_reads_the_live_camera():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    attrs = _encoded(rb.camera_attributes("map"))
    assert attrs["vacuum_position"] == {"x": R.CHARGER[0], "y": R.CHARGER[1], "a": R.CHARGER[2]}
    c = vi.parse_calibrated_camera(attrs, R.MAP_PNG)
    assert (c["width"], c["height"]) == (R.IMAGE_W, R.IMAGE_H)
    assert c["m_per_px"] == pytest.approx(R.MM_PER_PX / 1000)
    assert [r["name"] for r in c["rooms"]] == ["Living Room", "Kitchen", "Hall"]
    assert c["robot"] and c["dock"]
    assert vi.robot_spot("attrs", attrs) == {"x": R.CHARGER[0], "y": R.CHARGER[1], "a": 90.0}
    # The kitchen's box lands on the kitchen's cells of the picture.
    k = c["rooms"][1]["points_frac"]
    x0, y1 = k[0][0] * R.IMAGE_W, k[0][1] * R.IMAGE_H
    assert (round(x0), round(y1)) == (426 + round(200 / R.MM_PER_PX), 697 + round(1500 / R.MM_PER_PX))
    rb.located = False
    with pytest.raises(vi.VacuumImportError):
        vi.parse_calibrated_camera(_encoded(rb.camera_attributes("map")), R.MAP_PNG)   # Tasshack's empty calibration


def test_padspan_reads_the_json_camera():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    vmap = vi.extract_valetudo_json(rb.map_data_png())
    assert vmap == json.loads(json.dumps(rb.map_json()))
    c = vi.parse_valetudo(vmap)
    assert [r["name"] for r in c["rooms"]] == ["Living Room", "Kitchen", "Hall"]
    assert c["warnings"] == []
    robot = vi.robot_spot("valetudo", vmap)
    assert (robot["x"], robot["y"]) == tuple(R.convert_coordinates(R.CHARGER[0], R.CHARGER[1]))
    assert robot["a"] == (90 - R.CHARGER[2]) % 360               # the renderer's angle, map.py:6858-6860
    # cm back to mm as a JSON-frame go-to would send it (±10 mm rounding).
    x_mm, y_mm = robot["x"] * 10 - 32768, (R.MAX - robot["y"]) * 10 - 32768
    assert abs(x_mm - R.CHARGER[0]) <= 10 and abs(y_mm - R.CHARGER[1]) <= 10


# ── its rooms: named, split and merged as Tasshack takes them (vacuum.py:631-666) ──

def _frame(rb):
    """The next map frame (a split or merge shows with it)."""
    rb.advance(rb._t + rb.refresh_s() + 0.1)


# PadSpan's rooms drawn on the fake's floor (world metres = its millimetres / 1000): its kitchen drawn as a kitchen
# and a pantry, 10 cm of wall between them at x 1.6 m.
LINK = {"to_m": [0.001, 0.0, 0.0, 0.0, 0.001, 0.0], "floor_id": "f", "format": "attrs"}
PADSPAN = {"Living Room": [[-3.2, -1.5], [0.2, -1.5], [0.2, 2.1], [-3.2, 2.1]],
           "Kitchen": [[0.2, -1.5], [1.55, -1.5], [1.55, 1.0], [0.2, 1.0]],
           "Pantry": [[1.65, -1.5], [3.0, -1.5], [3.0, 1.0], [1.65, 1.0]],
           "Hall": [[0.2, 1.0], [3.0, 1.0], [3.0, 2.1], [0.2, 2.1]]}
PADSPAN = {n: {"type": "poly", "floor_id": "f", "points_m": p} for n, p in PADSPAN.items()}


def test_its_rooms_are_named_split_and_merged_on_its_saved_map():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    a = rb.vacuum_attributes()
    assert (a["has_saved_map"], a["map_count"], [r["id"] for r in a["rooms"]["Map 1"]]) == (True, 1, [1, 2, 3])
    rb.rename_segment(1, "Lounge")
    assert rb.camera_attributes("map")["rooms"][1]["name"] == "Lounge" and rb.vacuum_attributes()["rooms"]["Map 1"][0]["name"] == "Lounge"
    rb.rename_segment(9, "Nowhere")                                    # no such room: dropped unsent, nothing raised
    assert sorted(rb.meta) == [1, 2, 3]
    # The kitchen split down x 1600 mm: shown with the next map frame, the part on the line's left a new room 4.
    rb.split_segments(2, [1600, -1800, 1600, 1300])
    assert sorted(rb.camera_attributes("map")["rooms"]) == [1, 2, 3]
    _frame(rb)
    rooms = rb.camera_attributes("map")["rooms"]
    assert sorted(rooms) == [1, 2, 3, 4] and rooms[4]["name"] == "Room 4" and rooms[4]["x1"] == 1600 and rooms[2]["x0"] == 1600
    assert sorted(r["metaData"]["segmentId"] for r in rb.map_json()["layers"] if r["type"] == "segment") == [1, 2, 3, 4]
    # Merged back (they touch); the living room and the pantry part do not touch: left as they are.
    rb.merge_segments([2, 4])
    rb.merge_segments([1, 2])                                          # applied after 2 and 4 are one: they touch
    _frame(rb)
    assert sorted(rb.camera_attributes("map")["rooms"]) == [1, 3]
    rb.split_segments(3, [5000, 5000, 6000, 6000])                     # a line that misses the room: nothing
    _frame(rb)
    assert sorted(rb.meta) == [1, 3]


def test_its_map_unsaved_has_no_rooms_and_names_nothing():
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    rb.saved_map = False
    a = rb.vacuum_attributes()
    assert (a["has_saved_map"], a["map_count"], "rooms" in a, "selected_map" in a) == (False, 0, False, False)
    assert "rooms" not in rb.camera_attributes("map") and rb.camera_attributes("map")["calibration_points"] == R.CALIBRATION
    rb.rename_segment(1, "Lounge")
    rb.split_segments(2, [1600, -1800, 1600, 1300])
    _frame(rb)
    rb.saved_map = True
    assert rb.camera_attributes("map")["rooms"][1]["name"] == "Living Room" and sorted(rb.meta) == [1, 2, 3]


def test_padspan_matches_its_rooms_and_its_split_line_cuts_along_padspans_wall():
    """PadSpan's own match (robot_dreame.box_rooms / json_rooms, robot_names.plan) on what the fake shows: its kitchen
    is PadSpan's kitchen and pantry, split along their wall; the line PadSpan sends splits it there."""
    from custom_components.padspan_ha import robot_dreame as rd
    from custom_components.padspan_ha import robot_names as rn
    rb = R.FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    ids = {"1": "Living Room", "2": "Kitchen", "3": "Hall"}
    for got in (rd.box_rooms(rb.map_png(), _encoded(rb.camera_attributes("map")), ids, False),
                rd.json_rooms(vi.extract_valetudo_json(rb.map_data_png()), ids, False)):
        plan = {e["segment_id"]: e for e in rn.plan(got[0], LINK["to_m"], PADSPAN, got[1])}
        assert (plan["2"]["case"], plan["2"]["rooms"], plan["2"]["wall"]) == ("split", ["Kitchen", "Pantry"], True)
        assert plan["1"]["room"] == "Living Room" and plan["3"]["room"] == "Hall"
    (ax, ay), (bx, by) = rn.wall_between(PADSPAN["Kitchen"], PADSPAN["Pantry"])
    rb.split_segments(2, [round(ax * 1000), round(ay * 1000), round(bx * 1000), round(by * 1000)])
    _frame(rb)
    boxes = rb.camera_attributes("map")["rooms"]
    assert sorted(boxes) == [1, 2, 3, 4] and {boxes[2]["x0"], boxes[4]["x1"]} == {1600}
    got = rd.box_rooms(rb.map_png(), _encoded(rb.camera_attributes("map")), {**ids, "4": "Room 4"}, False)
    plan = {e["segment_id"]: e for e in rn.plan(got[0], LINK["to_m"], PADSPAN, got[1])}
    assert (plan["2"]["room"], plan["4"]["room"]) == ("Pantry", "Kitchen") and plan["2"]["case"] == plan["4"]["case"] == "one"


# ── the entities, on the suite's Home Assistant stubs ───────────────────────

class _RichHomeAssistantError(Exception):
    """Home Assistant's HomeAssistantError signature (homeassistant/exceptions.py)."""

    def __init__(self, *args, translation_domain=None, translation_key=None, translation_placeholders=None):
        super().__init__(*args)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


class _Entity:
    """The part of Home Assistant's Entity the fake leans on: _attr_* behind its properties."""

    hass = None
    unique_id = property(lambda self: self._attr_unique_id)
    name = property(lambda self: self._attr_name)
    has_entity_name = property(lambda self: getattr(self, "_attr_has_entity_name", False))
    entity_category = property(lambda self: getattr(self, "_attr_entity_category", None))
    entity_registry_enabled_default = property(
        lambda self: getattr(self, "_attr_entity_registry_enabled_default", True))

    def async_on_remove(self, fn):
        self.removers = [*getattr(self, "removers", []), fn]

    def async_write_ha_state(self):
        self.writes = getattr(self, "writes", 0) + 1


class _Platform:
    def __init__(self):
        self.services = {}

    def async_register_entity_service(self, name, schema, func):
        self.services[name] = (schema, func)


def _module(name: str, **attrs) -> ModuleType:
    m = ModuleType(name)
    m.__dict__.update(attrs)
    return m


@pytest.fixture
def fake(monkeypatch):
    """The fake's package loaded on the suite's stubs, plus the few modules they lack."""
    class VacuumActivity(str, enum.Enum):
        CLEANING, DOCKED, IDLE, PAUSED, RETURNING, ERROR = "cleaning", "docked", "idle", "paused", "returning", "error"

    class VacuumEntityFeature(enum.IntFlag):        # core/vacuum/const.py:55-71
        PAUSE, STOP, RETURN_HOME, FAN_SPEED, STATUS, SEND_COMMAND, LOCATE, CLEAN_SPOT, MAP, STATE, START = (
            4, 8, 16, 32, 128, 256, 512, 1024, 2048, 4096, 8192)

    class Camera(_Entity):
        def __init__(self):
            self.content_type = "image/jpeg"
            self.access_tokens = ["token"]

    platform = _Platform()
    slug = lambda fmt, name, hass=None: fmt.format(re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_"))  # noqa: E731
    stubs = [
        _module("homeassistant.const", Platform=SimpleNamespace(VACUUM="vacuum", SENSOR="sensor", CAMERA="camera"),
                PERCENTAGE="%", EntityCategory=SimpleNamespace(CONFIG="config")),
        _module("homeassistant.components.vacuum", ENTITY_ID_FORMAT="vacuum.{}", VacuumActivity=VacuumActivity,
                VacuumEntityFeature=VacuumEntityFeature, StateVacuumEntity=type("StateVacuumEntity", (_Entity,), {})),
        _module("homeassistant.components.camera", ENTITY_ID_FORMAT="camera.{}", Camera=Camera),
        _module("homeassistant.helpers.entity", async_generate_entity_id=slug),
        _module("homeassistant.helpers.event", async_track_time_interval=lambda *a, **k: (lambda: None)),
        _module("homeassistant.helpers.icon", icon_for_battery_level=lambda battery_level=None, charging=False: "mdi:battery"),
    ]
    import voluptuous as vol
    cv = _module("homeassistant.helpers.config_validation", config_entry_only_config_schema=lambda d: None, boolean=bool,
                 positive_int=vol.All(vol.Coerce(int), vol.Range(min=0)), string=str)
    for m in [*stubs, cv]:
        monkeypatch.setitem(sys.modules, m.__name__, m)
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "config_validation", cv, raising=False)
    monkeypatch.setattr(sys.modules["homeassistant.exceptions"], "HomeAssistantError", _RichHomeAssistantError)
    monkeypatch.setattr(sys.modules["homeassistant.helpers.entity_platform"], "async_get_current_platform",
                        lambda: platform, raising=False)
    sensor = sys.modules["homeassistant.components.sensor"]
    monkeypatch.setattr(sensor, "ENTITY_ID_FORMAT", "sensor.{}", raising=False)
    monkeypatch.setattr(sensor, "SensorDeviceClass", SimpleNamespace(BATTERY="battery"), raising=False)
    monkeypatch.setattr(sensor, "SensorEntity", type("SensorEntity", (_Entity,), {}))

    spec = importlib.util.spec_from_file_location("fake_dreame_vacuum", PKG / "__init__.py",
                                                  submodule_search_locations=[str(PKG)])
    pkg = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "fake_dreame_vacuum", pkg)
    spec.loader.exec_module(pkg)
    mods = {n: importlib.import_module(f"fake_dreame_vacuum.{n}") for n in ("vacuum", "camera", "sensor")}
    robot = importlib.import_module("fake_dreame_vacuum.robot").FakeRobot("Fake P10", "02:00:00:00:00:01", now=T0)
    hass = SimpleNamespace(data={"dreame_vacuum": {"e1": robot}})
    entities = []
    entry = SimpleNamespace(entry_id="e1")
    yield SimpleNamespace(pkg=pkg, robot=robot, hass=hass, entry=entry, entities=entities, platform=platform, **mods)
    for name in [n for n in sys.modules if n.startswith("fake_dreame_vacuum.")]:
        del sys.modules[name]


async def _setup(fake) -> dict:
    for m in ("vacuum", "sensor", "camera"):
        await getattr(fake, m).async_setup_entry(fake.hass, fake.entry, fake.entities.extend)
    return {e.entity_id: e for e in fake.entities}


async def test_the_entities_have_tasshacks_ids_and_device(fake):
    ents = await _setup(fake)
    mac = "02:00:00:00:00:01"
    assert {k: e.unique_id for k, e in ents.items()} == {
        "vacuum.fake_p10": f"{mac}_dreame_vacuum",
        "sensor.fake_p10_battery_level": f"{mac}_battery_level",
        "camera.fake_p10_map": f"{mac}_map_map",
        "camera.fake_p10_map_data": f"{mac}_map_map_data",
        "camera.fake_p10_map_1": f"{mac}_map_1",
    }
    vac = ents["vacuum.fake_p10"]
    assert vac.name == " Fake P10" and vac.has_entity_name is False
    assert vac.activity.value == "docked" and vac.extra_state_attributes["status"] == "idle"
    assert vac.supported_features & (8192 | 4 | 16) == 8192 | 4 | 16      # START, PAUSE, RETURN_HOME
    assert [k for k, e in ents.items() if not e.entity_registry_enabled_default] == ["camera.fake_p10_map_data"]
    assert sorted(k for k, e in ents.items() if e.entity_category == "config") == [
        "camera.fake_p10_map_1", "camera.fake_p10_map_data"]
    assert ents["camera.fake_p10_map_data"].content_type == "application/json"
    assert ents["sensor.fake_p10_battery_level"].native_value == 100
    dev = vac.device_info
    assert dev["identifiers"] == {("dreame_vacuum", mac)} and dev["manufacturer"] == "Dreametech™"
    assert all(e.device_info == dev for e in ents.values())
    png = await ents["camera.fake_p10_map"].async_camera_image()
    assert vi.png_size(png) == (R.IMAGE_W, R.IMAGE_H)


async def test_vacuum_goto_has_tasshacks_schema_and_refusals(fake):
    import voluptuous as vol
    ents = await _setup(fake)
    schema, func = fake.platform.services["vacuum_goto"]
    assert vol.Schema(schema)({"x": "1190", "y": 698.4}) == {"x": 1190, "y": 698}
    with pytest.raises(vol.Invalid):
        vol.Schema(schema)({"x": 1})
    vac = ents["vacuum.fake_p10"]
    assert func == "async_goto"
    with pytest.raises(_RichHomeAssistantError) as e:
        await vac.async_goto(9000, 0)
    err = e.value
    assert (err.translation_domain, err.translation_key) == ("dreame_vacuum", "coordinate_outside_map")
    assert err.translation_placeholders == {"x": "9000", "y": "0"}
    assert str(err) == "Coordinate (9000, 0) is not inside the map"
    assert err.__cause__.translation_key == "coordinate_outside_map"      # raised from the robot's own error
    fake.robot.connected = False
    with pytest.raises(_RichHomeAssistantError) as e:
        await vac.async_start()
    assert e.value.translation_key == "device_unavailable" and vac.available is False
    fake.robot.connected = True
    await vac.async_goto(*TARGET)
    assert vac.extra_state_attributes["status"] == "cruising_point" and vac.activity.value == "cleaning"


async def test_its_room_services_have_tasshacks_schemas(fake):
    import voluptuous as vol
    ents = await _setup(fake)
    split, f1 = fake.platform.services["vacuum_split_segments"]
    merge, f2 = fake.platform.services["vacuum_merge_segments"]
    rename, f3 = fake.platform.services["vacuum_rename_segment"]
    assert (f1, f2, f3) == ("async_split_segments", "async_merge_segments", "async_rename_segment")
    assert vol.Schema(split)({"segment": "2", "line": [1, 2, 3, 4]}) == {"segment": 2, "line": [1, 2, 3, 4]}
    for bad in ({"segment": 2, "line": [1, 2, 3]}, {"line": [1, 2, 3, 4]}):
        with pytest.raises(vol.Invalid):
            vol.Schema(split)(bad)
    assert vol.Schema(merge)({"segments": ["1", 2]}) == {"segments": [1, 2]}
    assert vol.Schema(rename)({"segment_id": "3", "segment_name": "Pantry"}) == {"segment_id": 3, "segment_name": "Pantry"}
    vac = ents["vacuum.fake_p10"]
    await vac.async_rename_segment(3, "Pantry")
    assert fake.robot.meta[3]["custom_name"] == "Pantry"
    fake.robot.meta.update({k: {"type": 0, "index": 0} for k in range(4, 30)})
    with pytest.raises(_RichHomeAssistantError) as e:
        await vac.async_split_segments(segment=2, line=[1600, -1800, 1600, 1300])
    assert e.value.translation_key == "max_rooms_reached"


async def test_entities_write_their_state_when_the_robot_changes(fake):
    ents = await _setup(fake)
    for e in ents.values():
        await e.async_added_to_hass()
    fake.robot.go_to(*TARGET)
    assert all(getattr(e, "writes", 0) == 1 for e in ents.values())
    for e in ents.values():
        for unsub in e.removers:
            unsub()
    fake.robot.stop()
    assert all(getattr(e, "writes", 0) == 1 for e in ents.values())


# ── kept apart from the integration ─────────────────────────────────────────

def test_it_never_reaches_the_integration_or_its_zip():
    integ = ROOT / "custom_components" / "padspan_ha"
    assert not PKG.resolve().is_relative_to(integ.resolve())
    hits = [str(p.relative_to(ROOT)) for p in integ.rglob("*")
            if p.is_file() and p.suffix in (".py", ".js", ".json") and "fake_robot_vacuum" in p.read_text("utf-8", "ignore")]
    assert hits == []
    # HACS and hassfest read the repository's own custom_components/ only: one integration there.
    assert sorted(p.name for p in (ROOT / "custom_components").iterdir() if p.is_dir()) == ["padspan_ha"]
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["zip_release"] is True and hacs["content_in_root"] is False
    rel = ROOT / "scripts" / "release.py"
    if rel.is_file():                         # read, not run: the zip is built from that one folder
        src = rel.read_text(encoding="utf-8")
        assert 'INTEGRATION = ROOT / "custom_components" / "padspan_ha"' in src
        assert "for f in sorted(INTEGRATION.rglob(\"*\")):" in src
    manifest = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "dreame_vacuum" and "fake" in manifest["name"].lower()
