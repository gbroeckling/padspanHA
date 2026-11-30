"""The simulated robot behind the fake `dreame_vacuum` (TEST ONLY, no Home Assistant imports).

It imitates what Tasshack's dreame_vacuum v2.0.3 shows Home Assistant, so that
PadSpan can be driven against it on a throwaway HA. Every shape below is copied
from that source (vacsrc_1127/dreame/custom_components/dreame_vacuum/...,
cited as file:line); what is the fake's own invention is marked "illustrative".

Units are Dreame's: millimetres, Y up, heading `a` in degrees.
"""

from __future__ import annotations

import json
import math
import struct
import time
import zlib
from datetime import datetime
from typing import Any, Callable

DOMAIN = "dreame_vacuum"
MANUFACTURER = "Dreametech™"            # dreame/device.py:11307-11309 (the same for every account)
MODEL = "mova.vacuum.r2491"             # a MOVA P10 Pro Ultra's model id (illustrative choice of robot)
MIN_BATTERY = 15                        # capability.min_battery, dreame/types.py:3269
GRID_MM = 50                            # the map's grid cell (illustrative; Dreame's is usually 50 mm)
GOTO_BOX_MM = GRID_MM * 2               # go_to's "already there" box and the emulated STOP box (device.py:5147-5153)
SPEED_MM_S = 300.0                      # illustrative driving speed
TICK_S = 0.5                            # how often the integration moves the robot
MODES = ("emulated", "cruise")          # capability.cruising, dreame/types.py:3556-3562
CRUISE_ENDS = ("cruising_point", "idle")    # what a native cruise ends in: UNVERIFIED, so both
# The map manager's refresh: the Dreamehome/MOVAhome cloud 10 s while active, 30 s idle; other
# accounts about 3 s (dreame/device.py:7943-7952).
REFRESH_S = {"movahome": (10.0, 30.0), "other": (3.0, 3.0)}
EDIT_DELAY_S = 0.2                      # a map editor change shows this long after (refresh_map, dreame/map.py:1921-1923)

# exceptions.<key>.message, strings.json:3005-3110
MESSAGES = {
    "already_at_coordinate": "The robot is already on the selected coordinate",
    "command_failed": "The command failed or could not be sent to the device",
    "coordinate_outside_map": "Coordinate ({x}, {y}) is not inside the map",
    "device_unavailable": "The device is not available or cannot be reached",
    "low_battery": "The battery is too low, charge the vacuum first",
    "unavailable_while_draining": "This action is unavailable while draining or self repairing/testing",
}

# STATE_CODE_TO_STATE (vacuum.py:77-128) for the Dreame states the fake uses -> HA activity.
ACTIVITY = {
    "sweeping": "cleaning", "monitoring": "cleaning", "idle": "idle", "paused": "paused",
    "returning": "returning", "charging": "docked", "charging_completed": "docked", "error": "error",
}

# SEGMENT_TYPE_CODE_TO_NAME / _TO_HA_ICON, dreame/types.py:12-40
SEGMENT_TYPES = {1: ("Living Room", "mdi:sofa-outline"), 4: ("Kitchen", "mdi:chef-hat"),
                 8: ("Corridor", "mdi:foot-print")}

# An illustrative three-room floor (mm bounding boxes, Y up). Room 3 has a custom name, which wins
# everywhere: Segment.set_name (types.py:3896-3903) and the camera's name (entity.py:186-189).
ROOMS = {
    1: {"type": 1, "index": 0, "x0": -3200, "y0": -1500, "x1": 200, "y1": 2100},
    2: {"type": 4, "index": 0, "x0": 200, "y0": -1500, "x1": 3000, "y1": 1000},
    3: {"type": 8, "index": 0, "x0": 200, "y0": 1000, "x1": 3000, "y1": 2100, "custom_name": "Hall"},
}
CHARGER = (-1000, -1400, 90)            # illustrative: against the living room's bottom wall, facing in

# A stock P10's live map calibration (ESPresense tools/robot-survey/maps/live.json): 12.5 mm a
# pixel, Y up, the vacuum's (0, 0) at pixel (426, 697).
CALIBRATION = [
    {"vacuum": {"x": 0, "y": 0}, "map": {"x": 426, "y": 697}},
    {"vacuum": {"x": 1000, "y": 0}, "map": {"x": 506, "y": 697}},
    {"vacuum": {"x": 0, "y": 1000}, "map": {"x": 426, "y": 617}},
]
# The renderer's calibration before a map is in (map.py:7424-7455): every map point (0, 0).
DEFAULT_CALIBRATION = [{"vacuum": {"x": v[0], "y": v[1]}, "map": {"x": 0, "y": 0}}
                       for v in ((0, 0), (1000, 0), (0, 1000))]
MM_PER_PX = 12.5
IMAGE_W, IMAGE_H = 840, 880             # illustrative size; holds the floor at that calibration

OUTSIDE, WALL = 0, 255                  # MapPixelType, dreame/types.py:4609-4618


class Point:
    """dreame/types.py:3583-3603, as Tasshack keeps it in the camera attributes in-process.

    `__eq__` reads `other.x`, so comparing it with a dict raises AttributeError,
    and it has no `__hash__`: both on purpose."""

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


class Coordinate(Point):
    """An active cruise point, dreame/types.py:4239-4260 (set by map.py:1980-1997)."""

    def __init__(self, x: float, y: float, completed: bool, type: int) -> None:
        super().__init__(x, y)
        self.type = type
        self.completed = completed

    def as_dict(self) -> dict[str, Any]:
        out = {**super().as_dict()}
        if self.type is not None:
            out["type"] = self.type
        if self.completed is not None:
            out["completed"] = self.completed
        return out

    def __eq__(self, other) -> bool:
        return not (other is None or self.x != other.x or self.y != other.y
                    or self.type != other.type or self.completed != other.completed)


class DeviceException(Exception):
    """dreame/exceptions.py:1-27, cut to what go_to and the controls raise."""

    translation_key: str | None = None

    def __init__(self, *args, key: str | None = None, **placeholders) -> None:
        self.translation_key = key or self.translation_key
        super().__init__(*(args or (self.translation_key,)))
        self.translation_placeholders = {k: str(v) for k, v in placeholders.items()} or None


class InvalidActionException(DeviceException, ValueError):
    """dreame/exceptions.py:30-31."""


class DeviceUnavailableException(InvalidActionException):
    translation_key = "device_unavailable"          # dreame/exceptions.py:34-35


class UnavailableException(InvalidActionException):
    translation_key = "unavailable"                 # dreame/exceptions.py:58-59


def error_message(exc: DeviceException) -> str:
    """The message coordinator.raise_error builds (coordinator.py:599-601)."""
    key = exc.translation_key or ""
    msg = MESSAGES.get(key) or key.replace("_", " ").capitalize()
    for name, value in (exc.translation_placeholders or {}).items():
        msg = msg.replace("{" + name + "}", str(value))
    return msg


def room_name(rid: int, meta: dict[int, dict] | None = None) -> str:
    """A room's name: the custom name, else the type's, else "Room <id>" (Segment.set_name, types.py:3896-3903;
    entity.py:186-196). meta: a robot's rooms now (its splits and merges), else the floor's (ROOMS)."""
    r = (ROOMS if meta is None else meta)[rid]
    if r.get("custom_name"):
        return r["custom_name"]
    if r["type"] not in SEGMENT_TYPES:
        return f"Room {rid}"
    name = SEGMENT_TYPES[r["type"]][0]
    return f"{name} {r['index'] + 1}" if r["index"] > 0 else name


# ── the map grid: one cell per GRID_MM, rooms filled, a wall ring outside them ──

LEFT = min(r["x0"] for r in ROOMS.values()) - GRID_MM       # dimensions.left (mm)
TOP = min(r["y0"] for r in ROOMS.values()) - GRID_MM        # dimensions.top (mm; the lowest Y, Y up)
GRID_W = (max(r["x1"] for r in ROOMS.values()) + GRID_MM - LEFT) // GRID_MM
GRID_H = (max(r["y1"] for r in ROOMS.values()) + GRID_MM - TOP) // GRID_MM


def _build_grid() -> list[list[int]]:
    g = [[OUTSIDE] * GRID_H for _ in range(GRID_W)]                 # g[cx][cy], like pixel_type[x, y]
    for cx in range(GRID_W):
        for cy in range(GRID_H):
            x, y = LEFT + cx * GRID_MM, TOP + cy * GRID_MM
            for rid, r in ROOMS.items():
                if r["x0"] <= x < r["x1"] and r["y0"] <= y < r["y1"]:
                    g[cx][cy] = rid
                    break
    for cx in range(GRID_W):
        for cy in range(GRID_H):
            if g[cx][cy] == OUTSIDE and any(
                    0 <= cx + i < GRID_W and 0 <= cy + j < GRID_H and g[cx + i][cy + j] not in (OUTSIDE, WALL)
                    for i in (-1, 0, 1) for j in (-1, 0, 1)):
                g[cx][cy] = WALL
    return g


GRID = _build_grid()


def check_point(x: float, y: float, grid: list[list[int]] | None = None) -> bool:
    """MapData.check_point (dreame/types.py:5074-5085): on a room's cell, not a wall or outside."""
    g = GRID if grid is None else grid
    cx, cy = int((x - LEFT) / GRID_MM), int((y - TOP) / GRID_MM)
    if cx < 0 or cx >= GRID_W or cy < 0 or cy >= GRID_H:
        return False
    v = g[cx][cy]
    return v > 0 and v != 255


def room_at(x: float, y: float, grid: list[list[int]] | None = None) -> int:
    g = GRID if grid is None else grid
    cx, cy = int((x - LEFT) / GRID_MM), int((y - TOP) / GRID_MM)
    if 0 <= cx < GRID_W and 0 <= cy < GRID_H and g[cx][cy] not in (OUTSIDE, WALL):
        return g[cx][cy]
    return 0


def room_boxes(grid: list[list[int]] | None = None) -> dict[int, tuple[int, int, int, int]]:
    """Each room's box in mm, from its cells (Segment x0..y1, map.py:6284-6290): ROOMS' boxes for the floor's own."""
    g, out = GRID if grid is None else grid, {}
    for cx in range(GRID_W):
        for cy in range(GRID_H):
            v = g[cx][cy]
            if v in (OUTSIDE, WALL):
                continue
            x, y = LEFT + cx * GRID_MM, TOP + cy * GRID_MM
            b = out.get(v)
            out[v] = (x, y, x + GRID_MM, y + GRID_MM) if b is None else (
                min(b[0], x), min(b[1], y), max(b[2], x + GRID_MM), max(b[3], y + GRID_MM))
    return out


def rooms_attr(grid: list[list[int]] | None = None, meta: dict[int, dict] | None = None) -> dict[int, dict[str, Any]]:
    """The camera's `rooms`: int keys, Segment.as_dict (types.py:3937-3990) + the shown name. Its box only: Tasshack's
    attributes carry no outline (camera.py:1200-1257)."""
    m, out = ROOMS if meta is None else meta, {}
    for rid, (x0, y0, x1, y1) in sorted(room_boxes(grid).items()):
        r = m[rid]
        d = {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "room_id": rid, "name": room_name(rid, m)}
        if r.get("custom_name"):
            d["custom_name"] = r["custom_name"]
        d.update({"type": r["type"], "index": r["index"], "icon": SEGMENT_TYPES.get(r["type"], ("", "mdi:home-outline"))[1],
                  "color_index": (rid - 1) % 4, "x": (x0 + x1) // 2, "y": (y0 + y1) // 2})
        out[rid] = d
    return out


# ── pictures ──

def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(width: int, height: int, rows: list[bytes], text: dict[str, str] | None = None) -> bytes:
    """An RGBA PNG; `text` goes in zTXt chunks, as Pillow's add_text(zip=True) writes them (map.py:6862-6867)."""
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    for k, v in (text or {}).items():
        out += _chunk(b"zTXt", k.encode("latin-1") + b"\x00\x00" + zlib.compress(v.encode("latin-1")))
    out += _chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + r for r in rows), 6))
    return out + _chunk(b"IEND", b"")


_COLOURS = [(171, 199, 248, 255), (249, 224, 125, 255), (184, 227, 255, 255), (184, 217, 141, 255)]


def _map_png(grid: list[list[int]] | None = None) -> bytes:
    """The live map picture at CALIBRATION: GRID_MM / MM_PER_PX pixels a cell."""
    g = GRID if grid is None else grid
    s = round(GRID_MM / MM_PER_PX)
    x0 = round(426 + LEFT / MM_PER_PX)              # the picture column of cell cx = 0
    y0 = round(697 - TOP / MM_PER_PX)               # one past the picture row of cell cy = 0 (Y up)
    clear = bytes(4)
    rows = []
    for py in range(IMAGE_H):
        cy = (y0 - 1 - py) // s
        if not (0 <= cy < GRID_H) or py >= y0:
            rows.append(clear * IMAGE_W)
            continue
        line = [clear * x0]
        for cx in range(GRID_W):
            v = g[cx][cy]
            c = clear if v == OUTSIDE else bytes((90, 90, 90, 255)) if v == WALL else bytes(_COLOURS[(v - 1) % 4])
            line.append(c * s)
        row = b"".join(line)
        rows.append(row[:IMAGE_W * 4].ljust(IMAGE_W * 4, b"\x00"))
    return png(IMAGE_W, IMAGE_H, rows)


MAP_PNG = _map_png()


# ── the JSON map camera: DreameVacuumMapDataJsonRenderer (map.py:6834-7360), cut to rooms and walls ──

HALF_INT16 = 32768
MAX = round(((HALF_INT16 + 32767) / 10))         # 6554, map.py:6835-6837


def convert_coordinates(x: float, y: float) -> list[int]:
    """map.py:6851-6856: Dreame mm to ValetudoMap cm, Y down."""
    return [round((x + HALF_INT16) / 10), MAX - round((y + HALF_INT16) / 10)]


def convert_angle(angle: float) -> int:
    """map.py:6858-6860."""
    return (((180 - angle) if (angle < 180) else (360 - angle + 180)) + 270) % 360


def _layer(kind: str, pixels: list[list[int]], meta: dict | None = None) -> dict[str, Any]:
    flat = [v for c in sorted(pixels, key=lambda c: (c[1], c[0])) for v in c]
    lay: dict[str, Any] = {"type": kind, "pixels": flat}
    if meta is not None:
        lay["metaData"] = meta
    xs, ys = flat[0::2], flat[1::2]
    lay["dimensions"] = {                                   # map.py:7234-7322
        "x": {"min": min(xs), "max": max(xs), "mid": round((max(xs) + min(xs)) / 2), "avg": round(sum(xs) / len(xs))},
        "y": {"min": min(ys), "max": max(ys), "mid": round((max(ys) + min(ys)) / 2), "avg": round(sum(ys) / len(ys))},
        "pixelCount": len(flat) / 2,
    }
    x_start, cur_y, count, cp = -65535, -65535, 0, []        # map.py:7333-7350, quirks and all
    for i in range(0, len(flat), 2):
        x, y = flat[i], flat[i + 1]
        if y != cur_y or x > (x_start + count):
            cp.extend([x_start, cur_y, count])
            x_start, cur_y, count = x, y, 1
        elif x != x_start:
            count += 1
    cp.extend([x_start, cur_y, count])
    lay["compressedPixels"] = cp[3:]
    lay["pixels"] = []
    return lay


def _image_layers(cells: list[list[int]] | None = None, meta: dict[int, dict] | None = None) -> list[dict[str, Any]]:
    g = GRID if cells is None else cells
    left, top, grid = round((LEFT + HALF_INT16) / 10), round((TOP + HALF_INT16) / 10), round(GRID_MM / 10)
    walls: list[list[int]] = []
    segs: dict[int, list[list[int]]] = {}
    for y in range(GRID_H):                                 # map.py:7155-7180
        for x in range(GRID_W):
            v = g[x][y]
            c = [x + (left / grid), y + (top / grid)]
            c[1] = (MAX / grid) - c[1]
            c = [round(c[0]), round(c[1])]
            if v == WALL:
                walls.append(c)
            elif 0 < v < 61:
                segs.setdefault(v, []).append(c)
    out = [_layer("wall", walls)] if walls else []
    out += [_layer("segment", px, {"segmentId": k, "active": False, "name": room_name(k, meta)}) for k, px in segs.items()]
    return out


IMAGE_LAYERS = _image_layers()


# ── the robot ──

class FakeRobot:
    """One simulated robot: what device.py's DreameVacuumDevice would report, plus the map manager's frames.

    `advance(now)` moves it (call it every TICK_S with time.time()); commands change it at once and
    notify the listeners, like Tasshack's in-memory property updates (device.py:896-918)."""

    def __init__(self, name: str, mac: str, now: float | None = None) -> None:
        self.name = name
        self.mac = mac
        self.mode = "emulated"            # go-to: emulated zone clean + STOP, or native cruise
        self.cloud = "movahome"           # map refresh cadence (REFRESH_S)
        self.cruise_end = "cruising_point"
        self.located = True
        self.connected = True
        self.draining = False
        self.goto_block_s = 0.0           # how long a vacuum_goto call blocks (ESPresense saw ~10 s)
        self.battery = 100
        self.status = "idle"              # dreame status name; charging at 100 % reads idle (device.py:8211-8212)
        self.state = "charging_completed"  # dreame state name -> HA activity (ACTIVITY)
        self.started = False
        self.charging = False
        self.x, self.y, self.a = float(CHARGER[0]), float(CHARGER[1]), float(CHARGER[2])
        self.job: str | None = None       # "goto" | "clean" | "return"
        self.paused = False
        self.target: tuple[float, float] | None = None
        self.go_to_zone: tuple[float, float, float] | None = None   # (x, y, size) while an emulated go-to runs
        self.cruise_point: tuple[int, int] | None = None
        self.tour: list[tuple[float, float]] = []
        self._job_status = (self.status, self.state)       # what a resume goes back to
        self.cleaned_area = 0
        self.cleaning_time = 0
        self.cleaning_mode = "sweeping"   # Tasshack's cleaning_mode words: sweeping, mopping, sweeping_and_mopping
        self.scheduled = False            # scheduled_clean: a clean the maker's app's schedule started
        self.resume_new_job = False       # test lever: start() on a paused job starts a new one (F1's failure)
        self.fan_speed = "standard"
        self.map_id, self.saved_map_id = 31, 12      # illustrative ids
        # Its saved map's rooms: each cell's room (the floor's to begin with) and each room's type, index and custom
        # name, changed by its splits, merges and names. saved_map off: a map in its memory only (the owner's P10 on
        # 2026-11-27: has_saved_map false, map_count 0, no rooms).
        self.saved_map = True
        self.cells = [col[:] for col in GRID]
        self.meta = {k: {"type": r["type"], "index": r["index"], **({"custom_name": r["custom_name"]}
                                                                      if r.get("custom_name") else {})}
                     for k, r in ROOMS.items()}
        self._pending: list[Callable[[], None]] = []    # splits and merges sent, shown with the next map frame
        self._png: tuple[int, bytes] | None = None
        self._cells_v = 0
        self.frame_id = 0
        self.last_updated = 0.0
        self.pos: Point | None = None     # the robot's place in the last map frame (map_data.robot_position)
        self._edit_t: float | None = None     # when the map editor's last change stamps the live map
        self._listeners: list[Callable[[], None]] = []
        self._t = time.time() if now is None else now
        self._frame_t = -1e18
        self._battery_t = self._t
        self._frame(self._t)

    # listeners: every entity writes its state when something changed
    def listen(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb) if cb in self._listeners else None

    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    # ── what HA reads ──
    @property
    def activity(self) -> str:
        return ACTIVITY.get(self.state, "idle")

    @property
    def docked(self) -> bool:
        return self.job is None and math.dist((self.x, self.y), CHARGER[:2]) < 1 and self.state in (
            "charging", "charging_completed")

    @property
    def running(self) -> bool:
        return self.job is not None and not self.paused

    @property
    def active(self) -> bool:
        """device.py:9628-9630: standby counts as active."""
        return self.status == "standby" or self.running

    def refresh_s(self) -> float:
        on, off = REFRESH_S[self.cloud]
        return on if self.active else off

    def vacuum_attributes(self) -> dict[str, Any]:
        """A subset of DreameVacuumDeviceStatus.attributes (device.py:10693-11170), same keys."""
        rid = room_at(self.x, self.y, self.cells)
        out = {
            "status": self.status,
            "relocation_status": "located" if self.located else "locating",
            "cleaning_time": self.cleaning_time,
            "cleaned_area": self.cleaned_area,
            "cleaning_mode": self.cleaning_mode,
            "scheduled_clean": self.scheduled,
            "battery": self.battery,
            "charging": self.charging,
            "docked": self.docked,
            "located": self.located,
            "started": self.started,
            "paused": self.paused,
            "running": self.running,
            "returning": self.job == "return" and not self.paused,
            "returning_paused": self.job == "return" and self.paused,
            "segment_cleaning": False,
            "zone_cleaning": False,       # an emulated go-to's zone clean reads cruising_point (device.py:8209-8210)
            "spot_cleaning": False,
            "cruising": self.job == "goto",
            "vacuum_state": self.state,
            "has_saved_map": self.saved_map,
            "has_temporary_map": False,
            "has_error": False,
            "map_count": 1 if self.saved_map else 0,
            "current_segment": rid if self.saved_map else 0,
        }
        if self.saved_map:                              # device.py:11155-11172, only with a map list
            out.update({"selected_map": "Map 1", "selected_map_id": self.saved_map_id, "selected_map_index": 1,
                        "rooms": {"Map 1": [{"id": k, "name": room_name(k, self.meta),
                                             "icon": SEGMENT_TYPES.get(m["type"], ("", "mdi:home-outline"))[1],
                                             "type": m["type"], "index": m["index"]} for k, m in sorted(self.meta.items())]}})
        return out

    def camera_state(self, kind: str) -> datetime | str:
        """camera.py:709-716: the map's time when located (always for a saved map), else "unavailable"."""
        if self.connected and (kind == "saved_map" or self.located):
            return datetime.fromtimestamp(int(self.last_updated))
        return "unavailable"

    def camera_attributes(self, kind: str) -> dict[str, Any] | None:
        """extra_state_attributes of the live (`map`), JSON (`map_data`) and saved (`saved_map`) cameras,
        camera.py:1196-1384 over MapData.as_dict (dreame/types.py:4987-5072)."""
        if not self.connected:                          # camera.py:1258-1268, the cloud not connected
            return None if kind == "map_data" else {"selected": True} if kind == "saved_map" else {"color_scheme": None}
        shown = kind == "saved_map" or self.located
        if kind == "map_data":
            return {"map_id": self.map_id, "saved_map_id": self.saved_map_id, "color_scheme": None} if shown else None
        if not shown:
            return {"calibration_points": DEFAULT_CALIBRATION, "color_scheme": None}
        out: dict[str, Any] = {"charger_position": Point(*CHARGER)}
        if self.saved_map:                              # a saved map's rooms only (camera.py:1200-1257)
            out["rooms"] = rooms_attr(self.cells, self.meta)
        if kind == "map":
            if self.pos is not None:
                out["vacuum_position"] = self.pos
            out["map_id"] = self.map_id
            out["saved_map_id"] = self.saved_map_id
        else:
            out["map_id"] = self.saved_map_id
        out["rotation"] = 0
        out["updated_at"] = datetime.fromtimestamp(self.last_updated)
        if kind == "map" and self.cruise_point is not None:
            out["active_cruise_points"] = {1: Coordinate(self.cruise_point[0], self.cruise_point[1], False, 0)}
        out["is_empty"] = False
        out["frame_id"] = self.frame_id
        if kind == "saved_map":
            out["map_index"] = 1
        out["calibration_points"] = CALIBRATION
        if kind == "saved_map":
            out["selected"] = True
        else:
            out["color_scheme"] = None
        return out

    def map_json(self) -> dict[str, Any]:
        """The ValetudoMap the JSON camera carries in its zTXt chunk (map.py:6871-7360)."""
        ents = []
        if self.located and self.pos is not None:
            ents.append({"type": "robot_position", "points": convert_coordinates(self.pos.x, self.pos.y),
                         "metaData": {"angle": convert_angle(self.pos.a)}})
        ents.append({"type": "charger_location", "points": convert_coordinates(CHARGER[0], CHARGER[1]),
                     "metaData": {"angle": convert_angle(CHARGER[2])}})
        return {"__class": "ValetudoMap", "size": {"x": MAX, "y": MAX}, "pixelSize": round(GRID_MM / 10),
                "layers": _image_layers(self.cells, self.meta) if self.saved_map
                else IMAGE_LAYERS[:1], "entities": ents, "metaData": {"version": 2, "rotation": 0}}

    def map_data_png(self) -> bytes:
        return png(1, 1, [bytes(4)], {"ValetudoMap": json.dumps(self.map_json(), separators=(",", ":"))})

    def map_png(self) -> bytes:
        """The live map's picture, its rooms in their colours as they are now."""
        if self._png is None or self._png[0] != self._cells_v:
            self._png = (self._cells_v, _map_png(self.cells))
        return self._png[1]

    # ── its rooms (vacuum.py:631-666, dreame/device.py:7093-7140 and 7725-7760) ──
    def rename_segment(self, segment_id: int, name: str) -> None:
        """set_segment_name(id, 0, name): its custom name, type 0, index 0. On a map with no such room, or not saved,
        the editor drops it unsent (map.py:3839), raising nothing."""
        self.ready()
        if not self.saved_map or segment_id not in self.meta:
            return
        self.meta[segment_id] = {"type": 0, "index": 0, "custom_name": str(name)}
        self._edit_map()
        self.notify()

    def split_segments(self, segment: int, line: list[int]) -> None:
        """split_segments: sent, its answer never read; max_rooms_reached at 29 rooms. The robot's new map, with the
        next frame (illustrative): the room's cells on the left of the line from (x1, y1) to (x2, y2) a new room, the
        next id, type 0 ("Room <id>"); a line that does not cross the room's box, or leaves it whole, changes nothing."""
        self.ready()
        if len(self.meta) >= 29:
            raise InvalidActionException(key="max_rooms_reached")
        x1, y1, x2, y2 = (float(v) for v in line)

        def apply() -> None:
            box = room_boxes(self.cells).get(segment)
            if not self.saved_map or box is None or not _crosses(box, x1, y1, x2, y2):
                return
            left = [(cx, cy) for cx in range(GRID_W) for cy in range(GRID_H) if self.cells[cx][cy] == segment and
                    (x2 - x1) * (TOP + (cy + 0.5) * GRID_MM - y1) - (y2 - y1) * (LEFT + (cx + 0.5) * GRID_MM - x1) > 0]
            if not left or len(left) == sum(col.count(segment) for col in self.cells):
                return
            new = max(self.meta) + 1
            for cx, cy in left:
                self.cells[cx][cy] = new
            self.meta[new] = {"type": 0, "index": 0}
            self._cells_v += 1
        self._pending.append(apply)

    def merge_segments(self, segments: list[int]) -> None:
        """merge_segments: the first two rooms sent, its answer never read. The robot's new map, with the next frame
        (illustrative): the second room's cells the first's, if they touch; two that do not stay as they are."""
        self.ready()
        if len(segments) < 2:
            return
        a, b = int(segments[0]), int(segments[1])

        def apply() -> None:
            if not self.saved_map or a == b or a not in self.meta or b not in self.meta:
                return
            near = any(self.cells[cx][cy] == a and any(
                0 <= cx + i < GRID_W and 0 <= cy + j < GRID_H and self.cells[cx + i][cy + j] == b
                for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1))) for cx in range(GRID_W) for cy in range(GRID_H))
            if not near:
                return
            for col in self.cells:
                for j, v in enumerate(col):
                    if v == b:
                        col[j] = a
            del self.meta[b]
            self._cells_v += 1
        self._pending.append(apply)

    # ── commands (dreame/device.py) ──
    def ready(self) -> None:
        if not self.connected:
            raise DeviceUnavailableException()          # entity.py:215-216

    def go_to(self, x: int, y: int) -> None:
        """device.py:5097-5197: the refusals in their order, then a cruise or an emulated go-to."""
        self.ready()
        if self.draining:
            raise UnavailableException(key="unavailable_while_draining")
        if not check_point(x, y):
            raise InvalidActionException(key="coordinate_outside_map", x=x, y=y)
        if self.battery <= MIN_BATTERY:
            raise InvalidActionException(key="low_battery")
        self.cleaning_time = 0                          # device.py:5110-5111
        self.cleaned_area = 0
        if self.mode == "emulated":
            size = GOTO_BOX_MM
            if self.pos is not None and abs(x - self.pos.x) <= size and abs(y - self.pos.y) <= size:
                raise InvalidActionException(key="already_at_coordinate")
            self.go_to_zone = (float(x), float(y), float(size))     # device.py:2275-2341
        else:
            self.go_to_zone = None
        self.cruise_point = (x, y)
        self._edit_map()                                # device.py:5115-5119 (cruise), 5155-5158 (emulated)
        self._begin("goto", [(float(x), float(y))], "cruising_point", "monitoring")
        self.notify()

    def start(self) -> None:
        """device.py:4478-4520: resume when paused; otherwise a cleaning tour of the rooms (illustrative)."""
        self.ready()
        if self.paused and self.job and self.resume_new_job:
            # The lever for the first-run check: a resume that starts a new task, its time and area back to 0, as
            # Tasshack's go_to does to a paused clean (device.py:5110-5111).
            self.cleaning_time = 0
            self.cleaned_area = 0
            self.paused = False
            self.status, self.state = "cleaning", "sweeping"
            self._job_status = (self.status, self.state)
            self.notify()
            return
        if self.paused and self.job:
            self.paused = False
            self.status, self.state = self._job_status
            self.notify()
            return
        if self.draining:
            raise UnavailableException(key="unavailable_while_draining")
        if not self.started and self.battery <= MIN_BATTERY:
            raise InvalidActionException(key="low_battery")
        self.go_to_zone = None
        self.cruise_point = None
        tour = [((r["x0"] + r["x1"]) / 2, (r["y0"] + r["y1"]) / 2) for _, r in sorted(ROOMS.items())]
        if not self.started:
            self._edit_map()                            # device.py:4521-4523: clear_path on a new task
        self._begin("clean", tour, "cleaning", "sweeping")
        self.notify()

    def pause(self) -> None:
        """device.py:4678-4716."""
        self.ready()
        if self.draining:
            raise UnavailableException(key="unavailable_while_draining")
        if self.job and not self.paused:
            self.paused = True
            self.status, self.state = "paused", "paused"
            self.notify()

    def stop(self) -> None:
        """device.py:4621-4676: the task ends where the robot is, status standby."""
        self.ready()
        if self.job:
            self._end("standby", "idle")
            # device.py:4659-4663; an emulated go-to's STOP gets it from its COMPLETED (device.py:1264-1271)
            self._edit_map()
            self.notify()

    def return_to_base(self) -> None:
        """device.py:4717-4760: status returning (BACK_HOME), then charging on the dock."""
        self.ready()
        if self.draining:
            raise UnavailableException(key="unavailable_while_draining")
        self._edit_map()                                # device.py:4736-4738, docked or not
        if self.docked:
            return
        self.go_to_zone = None
        self.cruise_point = None
        self._begin("return", [(float(CHARGER[0]), float(CHARGER[1]))], "returning", "returning")
        self.notify()

    def _begin(self, job: str, targets: list[tuple[float, float]], status: str, state: str) -> None:
        self.job, self.paused, self.started, self.charging = job, False, True, False
        self.tour = list(targets)
        self.target = self.tour.pop(0)
        self.status, self.state = status, state
        self._job_status = (status, state)

    def _end(self, status: str, state: str) -> None:
        self.job, self.paused, self.started, self.target, self.tour = None, False, False, None, []
        self.go_to_zone = None
        self.cruise_point = None
        self.status, self.state = status, state

    def _edit_map(self) -> None:
        """A map editor change (clear_path, set_cruise_points; dreame/map.py:1911-1923, 1980-2013) on the
        live map itself: 0.2 s later its last_updated is now and the camera writes its state (camera.py:709-716,
        updated_at types.py:5009-5010), with the same frame_id and the robot where the last frame put it."""
        self._edit_t = self._t + EDIT_DELAY_S

    # ── time ──
    def advance(self, now: float) -> bool:
        """Move the robot to `now`; publish a map frame when the refresh is due. True when anything shown changed."""
        dt, self._t = max(0.0, now - self._t), now
        changed = False
        if self.running and self.target is not None:
            changed |= self._drive(dt)
        changed |= self._battery(now)
        if self._edit_t is not None and now >= self._edit_t:
            self._edit_t = None
            self.last_updated = now                               # map.py:1918; frame_id and pos stay
            changed = True
        if now - self._frame_t >= self.refresh_s():
            self._frame(now)
            changed = True
            if self.go_to_zone and self.pos is not None:          # device.py:2083-2098: STOP inside the box
                gx, gy, size = self.go_to_zone
                if abs(self.pos.x - gx) <= size and abs(self.pos.y - gy) <= size:
                    self._end("standby", "idle")                  # device.py:2343-2377
                    self._edit_map()                              # COMPLETED after a go-to (device.py:1264-1271)
        if changed:
            self.notify()
        return changed

    def _drive(self, dt: float) -> bool:
        tx, ty = self.target
        dx, dy = tx - self.x, ty - self.y
        d = math.hypot(dx, dy)
        step = SPEED_MM_S * dt
        if d > 1e-6:
            self.a = math.degrees(math.atan2(dy, dx)) % 360       # 0 = +x, counter-clockwise (map.py:6858-6860)
        if d > step:
            self.x += dx / d * step
            self.y += dy / d * step
            return False
        self.x, self.y = tx, ty
        return self._arrived()

    def _arrived(self) -> bool:
        if self.tour:
            self.target = self.tour.pop(0)
            if self.job == "clean":
                self.cleaned_area += 4
                self.cleaning_time += 1
            return True
        self.target = None
        if self.job == "clean":
            self.cleaned_area += 4
            self.cleaning_time += 1
            self.job = "return"
            self.tour = []
            self.target = (float(CHARGER[0]), float(CHARGER[1]))
            self.status, self.state = "returning", "returning"
            self._job_status = (self.status, self.state)
            return True
        if self.job == "return":
            self.a = float(CHARGER[2])
            self._end("charging" if self.battery < 100 else "idle",
                      "charging" if self.battery < 100 else "charging_completed")
            self.charging = self.battery < 100
            return True
        if self.job == "goto" and self.mode == "cruise" and self.cruise_end == "idle":
            self._end("idle", "idle")
            self._edit_map()                                      # COMPLETED after a go-to (device.py:1264-1271)
            return True
        # An emulated go-to keeps zone-cleaning its square until a map frame sees it in the box;
        # a cruise that ends in cruising_point stays as it is (UNVERIFIED either way).
        return False

    def _battery(self, now: float) -> bool:
        step = 60.0 if self.running else 6.0 if self.charging else 0.0
        if not step:
            self._battery_t = now
            return False
        if now - self._battery_t < step:
            return False
        self._battery_t = now
        if self.running:
            self.battery = max(0, self.battery - 1)
        else:
            self.battery = min(100, self.battery + 1)
            if self.battery == 100:
                self.charging = False
                self.status, self.state = "idle", "charging_completed"     # device.py:8211-8212
        return True

    def _frame(self, now: float) -> None:
        for apply in self._pending:                     # the map the robot sent after its rooms were changed
            apply()
        self._pending = []
        self._frame_t = now
        self.frame_id += 1
        self.last_updated = now
        self.pos = Point(round(self.x), round(self.y), round(self.a)) if self.located else None

    def device_info(self) -> dict[str, Any]:
        """entity.py:245-258 (a DeviceInfo is a dict)."""
        return {"connections": {("mac", self.mac)}, "identifiers": {(DOMAIN, self.mac)}, "name": self.name,
                "manufacturer": MANUFACTURER, "model": MODEL, "sw_version": "4.3.9_1782 (fake)",
                "hw_version": "Linux"}


def _crosses(box: tuple[int, int, int, int], x1: float, y1: float, x2: float, y2: float) -> bool:
    """The line from (x1, y1) to (x2, y2) passes through the box (its corners on both sides, the line reaching it)."""
    bx0, by0, bx1, by1 = box
    side = [(x2 - x1) * (cy - y1) - (y2 - y1) * (cx - x1) for cx, cy in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1))]
    return min(side) < 0 < max(side) and max(x1, x2) >= bx0 and min(x1, x2) <= bx1 and max(y1, y2) >= by0 and min(y1, y2) <= by1


class RobotEntity:
    """What every fake entity shares: push updates from its robot (no polling)."""

    _attr_should_poll = False
    robot: FakeRobot

    @property
    def device_info(self) -> dict[str, Any]:
        return self.robot.device_info()

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.robot.listen(self.async_write_ha_state))
