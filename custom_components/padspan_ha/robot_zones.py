# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Robots whose Home Assistant integration cleans more than Full house, though Home Assistant's own vacuum has no
room cleaning for them (brief 2026-12-05 item 10: "Robots without HA room cleaning lose what their integrations
already offer"). Each builds on the universal tier (robot_ha.HaVacuumDriver) and adds only its cleaning:

    xiaomi_miio   zones of PadSpan's rooms on a map linked from its Xiaomi Cloud Map Extractor camera (a link of
                  format "attrs": the camera's calibration_points, the robot's own millimetres):
                  xiaomi_miio.vacuum_clean_zone (zone [[x1, y1, x2, y2]], repeats 1-3; core xiaomi_miio/services.yaml,
                  vacuum.py async_clean_zone appends the repeats to each zone and sends one zoned_clean).
    roborock      the same zones, for a robot of Roborock's V1 protocol only (not a Q7 or Q10: robot_ha's
                  roborock_b01), through vacuum.send_command "app_zoned_clean" [[x1, y1, x2, y2, repeats]] (core
                  roborock/vacuum.py async_send_command sends any command; its own set_vacuum_zoned_cleaning takes one
                  zone). Only where its vacuum has no CLEAN_AREA: one that has cleans Home Assistant's areas, as it did.
    sharkiq       its own rooms, by the names the Shark app gives them (its vacuum's "rooms" attribute):
                  sharkiq.clean_room (rooms; core sharkiq/vacuum.py async_clean_room title-cases each name and drops one
                  not among its rooms without a word, so a room whose name title-casing changes is never offered).

A zone goes in the frame the link was made in: before one is sent, the camera's dock now is held to the link's
(vacuum_run.dock_check); a map made again, or none shown, refuses with nothing sent. No room location runs: none of
these is sent to a spot from here. Not yet tried on a real robot of any of the three; every start is counted."""
from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.exceptions import HomeAssistantError

from . import robot_ha as rh
from . import vacuum_import as vi
from . import vacuum_run as vr
from .robot_dreame import STOP

ZONE_REPEATS = 1                 # each zone cleaned once
ZONE_MAX_ABS = 1_000_000         # a robot's millimetre beyond this is not on its map
ROBOROCK_ZONES = 5               # rectangles one Roborock zoned clean takes (the Roborock app's five)


class ZoneVacuumDriver(rh.HaVacuumDriver):
    """xiaomi_miio and Roborock (V1): PadSpan's rooms as zones on a map linked from its map camera's attributes."""

    frames: tuple[str, ...] = ("attrs",)
    max_zones = ROBOROCK_ZONES

    def _zones_through(self) -> tuple[str, str] | None:
        """The service its zones go through, or None (a Roborock of the Q7 or Q10 kind)."""
        plat = str(self.prof.get("platform") or "")
        if plat == "xiaomi_miio":
            return ("xiaomi_miio", "vacuum_clean_zone")
        if plat == "roborock" and not self.prof["companions"].get("roborock_b01"):
            return ("vacuum", "send_command")
        return None

    def _link(self) -> dict | None:
        lk = self.vs.data.get("link")
        return lk if isinstance(lk, dict) else None

    def can_zones(self) -> bool:
        """A link from its map camera's attributes, this robot's, that can be turned round; never on a robot whose
        vacuum cleans Home Assistant's areas (CLEAN_AREA), which go on cleaning as they did. No I/O."""
        if self.features & rh.CLEAN_AREA or self._zones_through() is None:
            return False
        lk = self._link()
        return bool(lk and self._mine(lk) and lk.get("read") == "camera_attrs" and lk.get("format") in self.frames
                    and vi.invert(lk.get("to_m")) is not None)

    def frame_now(self, lk: dict) -> str | None:
        """Is its map still in the link's frame? The link's camera's dock now against the link's (dock_check): None,
        "no_dock", "map_changed", or "map_not_ready" (a camera with no map drawn). Counted."""
        st = self.hass.states.get(str(lk.get("ref") or ""))
        attrs = vi.plain_attrs(st.attributes)[0] if st is not None else {}
        if attrs and vi.calibration_empty(attrs):
            return "map_not_ready"
        dock = vi._xy(attrs.get("charger") or attrs.get("charger_position")) if attrs else None
        self.count("map_dock")
        res = vr.dock_check(lk, {"x": dock[0], "y": dock[1]} if dock else None)
        if res == "map_changed":
            self.count("map_changed")
        return res

    def check_link(self, lk: dict) -> str | None:
        """The link must be this robot's (map_other_robot): imported from its camera's attributes and naming it."""
        return None if self._mine(lk) and lk.get("read") == "camera_attrs" else "map_other_robot"

    async def map_changed(self, lk: dict, vmap: Any) -> str | None:
        """Its camera's dock now against the link's (frame_now), as the Atlas asks before zones (ws_robot_atlas)."""
        return self.frame_now(lk)

    async def clean_zones(self, rects: list[list[float]], *, context=None) -> None:
        """Rectangles of its map, each [x1, y1, x2, y2] in the link's units (its millimetres), once each, in one zoned
        clean. Its frame first: a dock moved or not shown refuses with nothing sent."""
        how = self._zones_through()
        lk = self._link()
        if how is None or lk is None or not self.can_zones():
            raise vr.RunRefused("no_map", "Import the robot's map from its map camera first")
        moved = self.frame_now(lk)
        if moved:
            raise vr.RunRefused(moved, vr.MAP_REFUSED.get(moved, vr.MAP_AGAIN))
        zones = []
        for r in rects or []:
            try:
                ax, ay, bx, by = (round(float(v)) for v in r[:4])
            except (TypeError, ValueError, IndexError, OverflowError) as exc:
                raise vr.RobotError("refused", "A zone is not four numbers") from exc
            z = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
            if z[0] == z[2] or z[1] == z[3] or any(abs(v) >= ZONE_MAX_ABS for v in z):
                raise vr.RobotError("refused", "A zone is off the robot's map")
            zones.append(z)
        if not zones:
            raise vr.RobotError("refused", "No zone to clean")
        if how[0] == "xiaomi_miio":
            data = {"zone": zones, "repeats": ZONE_REPEATS}
        else:
            data = {"command": "app_zoned_clean", "params": [[*z, ZONE_REPEATS] for z in zones]}
        await _held_job_stopped(self, context)
        await _sent(self, *how, data, context)
        self.count("clean_zone_sent")


class SharkDriver(rh.HaVacuumDriver):
    """sharkiq: its own rooms by their Shark app names, cleaned with sharkiq.clean_room."""

    def _rooms(self) -> list[str]:
        """Its rooms as its vacuum lists them, each one sharkiq.clean_room cleans by that name (title-casing keeps it)."""
        rooms = (getattr(self._st(), "attributes", None) or {}).get("rooms")
        if not isinstance(rooms, (list, tuple)):
            return []
        out = []
        for r in rooms:
            if isinstance(r, str) and r.strip() and len(r) <= 40 and r.replace("_", " ").title() == r:
                out.append(r)
        return list(dict.fromkeys(out))

    def can_rooms(self) -> bool:
        return bool(self._rooms())

    async def segments(self, vmap: Any = None) -> list[dict] | None:
        """Its rooms [{id, name}], the id its Shark app name; None when it lists none."""
        rooms = self._rooms()
        return [{"id": r, "name": r} for r in rooms] or None

    async def clean_rooms(self, segment_ids: list[str], *, context=None) -> None:
        """sharkiq.clean_room with those rooms' names. One no longer among its rooms: preset_stale, nothing sent."""
        have = set(self._rooms())
        ids = [str(i) for i in segment_ids]
        if not ids or any(i not in have for i in ids):
            raise vr.RobotError("preset_stale", "Some of those rooms are no longer on the robot's map")
        await _held_job_stopped(self, context)
        await _sent(self, "sharkiq", "clean_room", {"rooms": ids}, context)
        self.count("clean_segment_sent")


async def _sent(drv: rh.HaVacuumDriver, domain: str, service: str, data: dict, context) -> None:
    """One cleaning call; Home Assistant refusing it, or not answering, is ha_refused."""
    try:
        await drv._service(domain, service, data, context=context)
    except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
        drv.count("control_failed")
        raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robot") from exc


async def _held_job_stopped(drv: rh.HaVacuumDriver, context) -> None:
    """A job it holds paused is stopped before another is sent, which it might otherwise go on with instead (the
    owner's P10, plan §17; robot_dreame._held_job)."""
    st = drv._st()
    if st is None or st.state != "paused" or not drv.features & STOP:
        return
    await _sent(drv, "vacuum", "stop", {}, context)
    drv.count("held_job_stopped")

