# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Made-up houses of two floors or more, a device lying or carried in them, and real coordinator polls over what their
receivers hear: for tests/test_still_watch.py and tests/test_floor_choice.py. Nothing here is anybody's house."""

from __future__ import annotations

import asyncio
import math
import random
from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from custom_components.padspan_ha import calibration_store as _cs
from custom_components.padspan_ha import presence_coordinator as _pc
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.heldout import SpatialSite
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests import room_speed_sim as sim

W, D, STOREY = 12.0, 8.0, 2.8
KEY = "ibeacon:0a1b2c3d-0000-4000-8000-00000000beef:1:2"
ADDR = "C0:FF:EE:00:00:21"


@dataclass
class House:
    """floors, bottom first; receivers: {source: (x, y, floor, height above it)}. Three rooms by two on each floor,
    each over the one below. slab: what one floor takes from a signal."""
    receivers: dict[str, tuple[float, float, str, float]]
    floors: tuple[str, ...] = ("main", "upper")
    slab: float = 10.0
    n: float = 2.5
    strength: float = -60.0
    walls: list = field(default_factory=list)

    @property
    def rooms(self) -> dict[str, dict]:
        return {f"{f} {i}{j}": {"type": "poly", "floor_id": f, "points_m": [
            [i * W / 3, j * D / 2], [(i + 1) * W / 3, j * D / 2], [(i + 1) * W / 3, (j + 1) * D / 2], [i * W / 3, (j + 1) * D / 2]]}
            for f in self.floors for i in range(3) for j in range(2)}

    def base(self, floor: str) -> float:
        return STOREY * self.floors.index(floor)

    def heard(self, x: float, y: float, floor: str) -> dict[str, float]:
        """The mean every receiver would hear a device at 1 m height there at."""
        out = {}
        for s, (rx, ry, rf, h) in self.receivers.items():
            dz = self.base(rf) + h - self.base(floor) - 1.0
            d = max(0.5, math.sqrt((x - rx) ** 2 + (y - ry) ** 2 + dz * dz))
            out[s] = self.strength - 10 * self.n * math.log10(d) - self.slab * abs(self.floors.index(rf) - self.floors.index(floor))
        return out

    def site(self, **kw: Any) -> SpatialSite:
        return SpatialSite(**{**dict(
            positions={s: (x, y, f) for s, (x, y, f, _h) in self.receivers.items()}, fit_sources=set(self.receivers),
            ref=-59.0, n_exp=2.5, stack_idx={f: i for i, f in enumerate(self.floors)},
            abs_z={s: self.base(f) + h for s, (_x, _y, f, h) in self.receivers.items()},
            floor_bases={f: self.base(f) for f in self.floors}, dev_h=1.0, barriers=[], kind="visits"), **kw})


class Model(sim.FakeModel):
    """The house as the poll reads it."""

    def __init__(self, house: House) -> None:
        super().__init__()
        self.h = house

    def get_scanner_mappings(self):
        rooms = self.h.rooms
        from custom_components.padspan_ha.model_store import room_from_geometry
        return ({s: room_from_geometry(rooms, x, y, f) for s, (x, y, f, _h) in self.h.receivers.items()},
                {s: f for s, (_x, _y, f, _h) in self.h.receivers.items()})

    def room_geometry_m(self):
        return self.h.rooms

    def room_centroids_m(self):
        return {r: (sum(p[0] for p in g["points_m"]) / 4, sum(p[1] for p in g["points_m"]) / 4, g["floor_id"])
                for r, g in self.h.rooms.items()}

    def scanner_positions_m(self):
        return {s: {"x_m": x, "y_m": y, "z_m": h, "floor_id": f} for s, (x, y, f, h) in self.h.receivers.items()}

    def scanner_absolute_z_m(self):
        return {s: self.h.base(f) + h for s, (_x, _y, f, h) in self.h.receivers.items()}

    def floor_base_elevations_m(self):
        return {f: self.h.base(f) for f in self.h.floors}

    def floor_stack_index(self):
        return {f: i for i, f in enumerate(self.h.floors)}

    def rf_barriers_m(self):
        return self.h.walls


def coordinator(house: House, settings: dict[str, Any] | None = None, points: list[dict] | None = None,
                radio: dict | None = None, poll_s: float = 10.0) -> Any:
    st = {**DEFAULT_SETTINGS, "presence_poll_interval_s": poll_s, **(settings or {})}
    hass, model = MagicMock(), Model(house)
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=st), DATA_MODEL: model}}

    async def _job(fn, *args):
        return fn(*args)

    hass.async_add_executor_job = _job
    if points is not None:
        cal = _cs.CalibrationStore.__new__(_cs.CalibrationStore)
        cal.hass, cal._model, cal._rf = hass, model, _cs.RandomForestLocator()

        async def _save(_data):
            return None

        cal.store = SimpleNamespace(async_save=_save)
        cal.data = {"points": points, "model": {}, **({"radio": radio} if radio else {})}
        hass.data[DOMAIN][DATA_CALIBRATION] = cal
    coord = _pc.PresenceCoordinator(hass)
    coord.update_interval = timedelta(seconds=poll_s)
    coord._pending_room_changes = []
    return coord


def walk(coord: Any, house: House, stays: list[tuple[float, tuple[float, float, str]]], *, seed: int = 1, noise: float = 2.5,
         hears: float = 0.8, off: dict[str, tuple[float, float]] | None = None, swing: dict[int, dict[str, float]] | None = None,
         quiet: list[tuple[float, float]] | None = None, others: bool = False) -> list[SimpleNamespace]:
    """stays: [(seconds, (x, y, floor))], one after the other. off: {receiver: (from, to)} it hears nothing, or a list of
    such spans. swing:
    {poll: {receiver: dB more}}. quiet: [(from, to)] nothing hears the device. others: every receiver that is on hears
    something else all the time, as in a house with more than one device. Returns a row per poll."""
    poll_s = coord.update_interval.total_seconds()
    rng, clock, box, out = random.Random(seed), sim.Clock(), [None], []
    loop = asyncio.new_event_loop()
    coord.hass.loop = loop
    coord.hass.async_create_task = lambda c, *a, **k: c.close() if hasattr(c, "close") else None
    coord.hass.async_create_background_task = lambda c, *a, **k: c.close() if hasattr(c, "close") else None
    slow = {s: 0.0 for s in house.receivers}
    spans = {s: ([v] if v and not isinstance(v[0], (tuple, list)) else list(v or ())) for s, v in (off or {}).items()}

    def is_off(s: str, now: float) -> bool:
        return any(a <= now < b for a, b in spans.get(s, ()))
    last: dict[str, tuple[float, float]] = {}
    ends, t = [], 0.0
    for secs, spot in stays:
        t += secs
        ends.append((t, spot))
    with sim._patched(clock, sim.FakeManager([]), box):
        try:
            for i in range(int(t / poll_s)):
                clock.t = now = i * poll_s
                spot = next(s for e, s in ends if now < e)
                for s, m in house.heard(*spot).items():
                    slow[s] = 0.8 * slow[s] + 0.6 * rng.gauss(0.0, noise * 0.6)
                    r = m + slow[s] + rng.gauss(0.0, noise * 0.8) + (swing or {}).get(i, {}).get(s, 0.0)
                    if r > -98 and rng.random() < hears and not is_off(s, now) and not any(x <= now < y for x, y in quiet or ()):
                        last[s] = (float(round(r)), now)
                ads = [{"address": ADDR, "source": s, "rssi": r, "age_s": now - at, "last_seen": at} for s, (r, at) in last.items()]
                mine = ads
                if others:
                    up = [s for s in house.receivers if not is_off(s, now)]
                    ads = ads + [{"address": "C0:FF:EE:00:00:99", "source": s, "rssi": -80.0, "age_s": 0.0, "last_seen": now} for s in up]
                box[0] = {"objects": {"list": [{"key": KEY, "kind": "ibeacon", "address": KEY, "all_addresses": [ADDR], "name": "Tag",
                                                "user_label": "Tag", "identified": True,
                                                "age_s": min((a["age_s"] for a in mine), default=1e9)}]},
                          "ble": {"advertisements": ads, "radios": []}}
                got = loop.run_until_complete(coord._async_update_data())[KEY]
                out.append(SimpleNamespace(t=now, room=got.get("room"), floor=got.get("floor_id"), truth=spot[2], x=got.get("x_m"),
                                           confidence=got.get("room_confidence")))
        finally:
            coord.shutdown_compute_executor()
            loop.close()
    return out


def points(house: House, *, seed: int = 3, per_floor: int = 12, days: int = 3, shadow: float = 3.0, sitting: bool = False,
           mix_floors: bool = False) -> list[dict]:
    """Calibration points: every day another tag (its own strength) is held at per_floor spots on each floor. A corner of
    the house always reads a little off, the same for every tag. sitting: all of them one tag's, minutes apart.
    mix_floors: each point's floor drawn at random, so they say nothing about floors."""
    rng, out, corner = random.Random(seed), [], {}
    for day in range(days):
        for f in house.floors:
            for k in range(per_floor):
                x, y = rng.uniform(0.4, W - 0.4), rng.uniform(0.4, D - 0.4)
                rd = []
                for s, m in house.heard(x, y, f).items():
                    c = corner.setdefault((s, round(x / 2), round(y / 2), f), rng.gauss(0.0, shadow))
                    r = m + c + (0, -6, 4)[day % 3] + rng.gauss(0.0, 1.0)
                    if r > -98:
                        rd.append({"source": s, "name": s, "mean_rssi": round(r, 1)})
                at = f"2026-05-01T10:{len(out) % 15:02d}:00+00:00" if sitting else \
                    f"2026-0{day + 3}-0{house.floors.index(f) + 1}T{8 + k}:30:00+00:00"
                out.append({"id": f"cp{len(out)}", "device_id": "tag" if sitting else f"tag{day}", "label": "", "room": "", "x_m": x, "y_m": y,
                            "floor_id": rng.choice(house.floors) if mix_floors else f, "collected_at": at, "weight": 1.0,
                            "scanner_readings": rd})
    return out


# Two floors with four receivers each.
EVEN = House({"a": (1.0, 1.0, "main", 1.5), "b": (11.0, 1.0, "main", 1.5), "c": (6.0, 7.0, "main", 1.5), "d": (1.0, 7.0, "main", 1.5),
              "e": (1.0, 4.0, "upper", 1.5), "f": (11.0, 7.0, "upper", 1.5), "g": (6.0, 1.0, "upper", 1.5), "h": (11.0, 2.0, "upper", 1.5)})
# The receiver nearest the main floor's east end is the one upstairs, over a thin floor.
NEAREST_ABOVE = House({"a": (1.0, 1.0, "main", 1.5), "b": (1.0, 7.0, "main", 1.5), "c": (4.0, 4.0, "main", 1.5),
                       "e": (10.5, 2.0, "upper", 0.3), "f": (10.5, 6.5, "upper", 0.3)}, slab=5.0)
# One receiver a floor, and one between them.
ONE_EACH = House({"a": (3.0, 4.0, "main", 1.5), "e": (9.0, 4.0, "upper", 1.5), "g": (6.0, 7.0, "basement", 1.5)},
                 floors=("basement", "main", "upper"))
# Three floors, the middle one with most of the receivers: a floor is often not the one its loudest receivers are on.
THIN = House({"a": (2.0, 2.0, "basement", 2.2), "b": (1.0, 1.0, "main", 0.4), "c": (6.0, 7.0, "main", 2.2), "d": (11.0, 2.0, "main", 1.0),
              "e": (3.0, 6.0, "main", 2.2), "f": (9.0, 5.0, "main", 0.4), "g": (6.0, 2.0, "main", 2.2), "h": (10.0, 6.0, "upper", 0.4),
              "i": (2.0, 5.0, "upper", 2.2)}, floors=("basement", "main", "upper"), slab=6.0)
