# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""How high a device is, for the solver: its room's raise and how it is kept (pure: no Home Assistant object, no
I/O, no clock).

The owner, 2026-12-21 (House mapping hard cases, build 4): a room's raise (room_meta floor_raise_m, a split level or
a step-down room) was drawing only, and one carry height (assumed_device_height_m, 1.0 m) stood for every device,
the robovac's tag near the floor too. The height is half the distance to a receiver right above or below, so in
rooms stacked over each other it is most of the question.

With positioning_heights on:

  raise      a place in a raised (or sunk) room is that much higher (lower) than its floor: the device there, and a
             receiver standing in that room (its z_m is above the room's own floor)
  how kept   each device has a height class (Settings device_heights, {object key: class}, set in the device's own
             window): carried (the house's carry height, the default), floor (a robovac's tag: the default for every
             robovac's tag), table (on a table or shelf) or ceiling (just under its room's ceiling)

A device goes by several names: its object key (ble:<address>, ibeacon:<uuid>:<major>:<minor>, ...), its addresses
(the object's address and all_addresses), and a calibration point's device_id (a robovac's tag: its bare address). A
robovac's tag (its walker's, bare) is matched on all of them (names): its class here, and its object where
robot_beacon._estimate reads PadSpan's answer for it (find).
A room's raise is read as Live Aboard keeps it (model_store.room_raise: -1.5 to 3 m).

A calibration point keeps the height it was taken at (its device_height_m); only a point without one takes its
device's class. Nothing here is stored and no point is changed.
"""

from __future__ import annotations

import math
from typing import Any

CLASSES: tuple[str, ...] = ("carried", "floor", "table", "ceiling")
DEFAULT = "carried"
FLOOR_M = 0.1                # a robovac's tag (vacuum_use's points are taken at this)
TABLE_M = 0.8                # a table, a desk, a shelf
CEILING_GAP_M = 0.2          # a device on the ceiling sits this far under it
CEILING_M = 2.4              # ...of a room whose height is not known
MAX_ENTRIES = 500            # device_heights kept, at most


def clean(v: Any) -> dict[str, str]:
    """device_heights as stored: {key: class} for keys of at most 200 characters and known classes, at most
    MAX_ENTRIES."""
    out: dict[str, str] = {}
    if not isinstance(v, dict):
        return out
    for k, c in v.items():
        if isinstance(k, str) and 0 < len(k) <= 200 and c in CLASSES:
            out[k] = c
        if len(out) >= MAX_ENTRIES:
            break
    return out


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def raise_of(meta: Any) -> float:
    """A room's raise (room_meta floor_raise_m) as Live Aboard keeps it (model_store.room_raise), 0 where none."""
    from .model_store import room_raise  # noqa: PLC0415
    return (room_raise(meta.get("floor_raise_m")) or 0.0) if isinstance(meta, dict) else 0.0


def names(key: Any, addresses: Any = ()) -> list[str]:
    """Every name a device goes by, upper case, its key's first: the key, each address, and each of them bare and
    as a ble: key ("BLE:AA:.." and "AA:.." are the same device)."""
    out: list[str] = []
    for a in (key, *(addresses or ())):
        a = str(a or "").strip().upper()
        if not a:
            continue
        for n in (a, a[4:] if a.startswith("BLE:") else "BLE:" + a):
            if n and n not in out:
                out.append(n)
    return out


def addresses(obj: Any) -> tuple[str, ...]:
    """An object's addresses (its address and all_addresses): an iBeacon's key names no address at all."""
    if not isinstance(obj, dict):
        return ()
    return tuple(str(a) for a in (obj.get("address"), *(obj.get("all_addresses") or ())) if a)


def find(objects: Any, tag: str) -> tuple[str, dict] | None:
    """The object a bare address (a robovac's tag) names among objects ({key: object}): its ble: key first, else one
    whose key or own address goes by it, else one with it among its all_addresses (names); None where none does."""
    t = str(tag or "").strip().upper()
    if not t or not isinstance(objects, dict):
        return None
    if isinstance(objects.get(f"ble:{t}"), dict):
        return f"ble:{t}", objects[f"ble:{t}"]
    objs = [(k, v) for k, v in objects.items() if isinstance(v, dict)]
    return (next(((k, v) for k, v in objs if t in names(k, (v.get("address"),))), None)
            or next(((k, v) for k, v in objs if t in names(k, addresses(v))), None))


class Heights:
    """The house's raised rooms, and each device's class. carried_m: the house's carry height; classes: the owner's
    choices (device_heights); robots: the robovacs' tags (their class is floor unless the owner chose)."""

    def __init__(self, geometry: dict, room_meta: dict, carried_m: float = 1.0, classes: dict | None = None,
                 robots: Any = (), floor_gaps: dict[str, float] | None = None) -> None:
        self.carried_m = float(carried_m)
        self.classes = {str(k).upper(): c for k, c in clean(classes).items()}
        self.robots = {n for k in robots or () for n in names(k)}
        self.gaps = dict(floor_gaps or {})
        meta = room_meta if isinstance(room_meta, dict) else {}
        self._rooms: dict[str, list[tuple[dict, float, float | None]]] = {}
        for name, g in (geometry or {}).items():
            if not isinstance(g, dict):
                continue
            m = meta.get(name) if isinstance(meta.get(name), dict) else {}
            self._rooms.setdefault(str(g.get("floor_id") or ""), []).append((g, raise_of(m), _num(m.get("height_m"))))

    @property
    def raised(self) -> bool:
        """Whether any room sits above or below its floor."""
        return any(rz for rooms in self._rooms.values() for _g, rz, _h in rooms)

    def _room(self, floor_id: str, x: float | None, y: float | None) -> tuple[dict, float, float | None] | None:
        if x is None or y is None:
            return None
        from .floor_loss import _holds  # noqa: PLC0415
        for r in self._rooms.get(str(floor_id or ""), ()):
            if _holds(r[0], x, y):
                return r
        return None

    def raise_at(self, floor_id: str, x: float | None, y: float | None) -> float:
        """How far the floor of the room at (x, y) sits above its floor's (0 where none is drawn, or not known)."""
        r = self._room(floor_id, x, y)
        return r[1] if r else 0.0

    def holds(self, floor_id: str, x: float | None, y: float | None) -> bool:
        """Whether a room of that floor is drawn at (x, y)."""
        return self._room(floor_id, x, y) is not None

    def class_of(self, key: str | None, addresses: Any = ()) -> str:
        """A device's class: the owner's choice under any of its names (names), else floor for a robovac's tag,
        else carried. addresses: the object's (its address and all_addresses), where it is an object."""
        ns = names(key, addresses)
        for n in ns:
            if n in self.classes:
                return self.classes[n]
        return "floor" if any(n in self.robots or n == "ROBOT" for n in ns) else DEFAULT

    def height(self, cls: str, floor_id: str = "", x: float | None = None, y: float | None = None) -> float:
        """A class's height above its room's floor."""
        if cls == "floor":
            return FLOOR_M
        if cls == "table":
            return TABLE_M
        if cls == "ceiling":
            r = self._room(floor_id, x, y)
            h = r[2] if r and r[2] is not None else self.gaps.get(str(floor_id or ""))
            return max(TABLE_M, (h if h is not None else CEILING_M) - CEILING_GAP_M)
        return self.carried_m

    def device_z(self, base: float, floor_id: str, x: float | None, y: float | None, key: str | None = None,
                 own: float | None = None, addresses: Any = ()) -> float:
        """A device's height above the house's zero: its floor's base, its room's raise, and its own height (own: a
        calibration point's, kept as it was taken), else its class's."""
        h = own if own is not None else self.height(self.class_of(key, addresses), floor_id, x, y)
        return base + self.raise_at(floor_id, x, y) + h

    def receivers_z(self, abs_z: dict[str, float], positions: dict[str, tuple]) -> dict[str, float]:
        """Each receiver's height with its room's raise added (a receiver's z_m is above its room's own floor)."""
        out = dict(abs_z)
        for src, z in abs_z.items():
            pos = positions.get(src)
            if pos and len(pos) >= 3:
                rz = self.raise_at(str(pos[2] or ""), pos[0], pos[1])
                if rz:
                    out[src] = round(z + rz, 3)
        return out


def device_z(site: Any, base: float, floor_id: str, x: float | None, y: float | None, key: str | None,
             own: float | None) -> float:
    """The solver's height of a device: as before (its floor's base and its own height, else the carry height)
    where the site carries no Heights, else Heights.device_z."""
    hs = getattr(site, "shape_heights", None)
    if hs is None:
        return base + (own if own is not None else site.dev_h)
    return hs.device_z(base, floor_id, x, y, key, own)
