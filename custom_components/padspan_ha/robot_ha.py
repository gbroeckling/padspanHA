# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Robot vacuums through Home Assistant (robot_driver_plan §3.3, §3.6, §3.7; robot contracts §3, §5, §6; WP4).

A robot PadSpan reaches through Home Assistant instead of its own Valetudo address: the `vacuum.*` entity the owner
picked (the vacuum store's robot.entity). A robot's address always wins (vacuum_run.driver_for): with one set,
nothing here is read, so a house with a robot running Valetudo sees no change.

    registry(hass)         the one seam to Home Assistant's entity and device registries (tests patch it)
    profile(hass, eid)     what the driver and the card need from them: the robot's name, its integration, its
                           device, the entities beside it (its battery sensor, its map camera) and, for a robot
                           running Valetudo over MQTT, the address its own discovery gives (configuration_url,
                           Valetudo's HassController.js getAutoconfDeviceBoilerplate)
    vacuum_entities(hass)  the picker: every vacuum entity, best supported first
    ha_segments(hass, eid) the robot's own rooms for Home Assistant's room cleaning, as vacuum/get_segments answers
                           them, read from its entity (what the owner ties to areas, ws_robot_areas.py)
    driver_for_entity      the driver for the robot picked: HaVacuumDriver unless its integration has its own
    HaVacuumDriver         the universal tier, any Home Assistant vacuum: its status and battery, Start, Pause and
                           Dock through Home Assistant's own vacuum services, and "What works with this robot". It
                           cannot be sent to a spot, so it does no room location runs (can_run False). Where its
                           integration has Home Assistant's own room cleaning (CLEAN_AREA), a group of PadSpan's rooms
                           cleans as their areas (can_areas, clean_areas; 2026-12-01)
    rooms_vmap, plan_on_rooms, rooms_check
                           for the kinds that do runs (the Dreame family, robot_dreame.py): PadSpan's own rooms
                           drawn as a robot map for the one planner (vacuum_run.plan_spots) where the robot gives no
                           wall map, and the witness that a robot's map is still the one imported, from its rooms'
                           centres
    goto_error_kind        what a refused go-to's Home Assistant error says, by its translation key or its words

Nothing here writes to Home Assistant but the vacuum service a button the owner pressed asks for, as him (the
websocket's context), and nothing reaches a robot over the network (tests/test_robot_ha.py holds both).
"""

from __future__ import annotations

import asyncio
import dataclasses
import math
import re
import statistics
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from homeassistant.exceptions import HomeAssistantError

from .const import DATA_FABRIC, DOMAIN
from . import vacuum_import as vi
from . import vacuum_run as vr
from .quiet_errors import note as _quiet_error

# Home Assistant's VacuumEntityFeature bits for the card's three buttons (core/vacuum/const.py:55-71). The core vacuum
# has no battery feature any more: a robot's battery is its battery sensor.
START, PAUSE, RETURN_HOME = 8192, 4, 16
CONTROL = {"start": ("start", START), "pause": ("pause", PAUSE), "home": ("return_to_base", RETURN_HOME)}
SERVICE_TIMEOUT_S = 30.0          # a vacuum service Home Assistant has not answered by then: refused
# The mode a clean PadSpan starts is set to first: the robot card's "New cleans start as" (the owner, 2026-12-14:
# "stop starting this thing on mopping, mopping only when choosen", then "a default mode slider on the robovac card so
# the user can pick how it starts new runs. Vacuum, mop, both, last"). "last": the robot is left as it is, which is
# what PadSpan always did, so it is every robot's until its owner picks. Each mode's words in the robot's own
# cleaning-mode select (Tasshack's dreame_vacuum: sweeping, mopping, sweeping_and_mopping, mopping_after_sweeping),
# the first one it offers wins.
START_MODES = ("vacuum", "mop", "both", "last")
START_MODE_DEFAULT = "last"
MODE_KINDS = ("vacuum", "mop", "then", "both")     # what one option of its own setting does (mode_kind); a chip pressed sends one
_VAC = re.compile(r"\b(sweep|sweeps|sweeping|vac|vacs|vacuum|vacuums|vacuuming)\b")
_MOP = re.compile(r"\b(mop|mops|mopping)\b")
GONE = ("unavailable", "unknown")
TIER_RANK = {"runs": 0, "live": 1, "card": 2}   # the picker's order: room location runs, map and live place, card only
IMPORT_LINK = "padspan:import"    # a row's link to Mapping → Layout → Import from a robot vacuum (contracts §6.2)
# Roborock Custom Map in HACS (github.com/Python-roborock/RoborockCustomMap, a custom repository there; its README's
# own HACS link): a Roborock's map as an image entity with its calibration_points and rooms (rcm/image.py:478-482).
CUSTOM_MAP_LINK = ("https://my.home-assistant.io/redirect/hacs_repository/?owner=Python-roborock"
                   "&repository=RoborockCustomMap&category=integration")
# Xiaomi Cloud Map Extractor in HACS (a default repository there): a Xiaomi or Roborock robot's map as a camera with
# its calibration_points, charger and vacuum_position (robot_zones: its zones and room location runs).
EXTRACTOR_LINK = ("https://my.home-assistant.io/redirect/hacs_repository/?owner=PiotrMachowski"
                  "&repository=Home-Assistant-custom-components-Xiaomi-Cloud-Map-Extractor&category=integration")
ROOMS_MOVED_M = 1.0               # the robot's rooms' centres moved this far (median): its map is not the one imported
ROOM_KEEP_M = 0.5                 # a PadSpan room is the robot's when its centre is this near one of the robot's boxes
PIXEL_CM = 5                      # rooms_vmap's grid
MARGIN_PX = 2
# A clean's own progress and cleaned-area sensors on the robot's device (_companions), by translation key or unique-id
# suffix: Roborock's clean_percent and cleaning_area (roborock/sensor.py, unique id "<key>_<duid>", so its translation
# key), Ecovacs's stats_area (ecovacs/sensor.py, unique id "<did>_stats_area"; a mower's is stats_area_mower, in cm²,
# not matched), Valetudo over MQTT's Current Statistics Area (CurrentStatisticsCapabilityMqttHandle.js, unique id
# "<identifier>_sensor_CurrentStatisticsCapability_area", in cm²). Never a total: total_cleaning_area is not matched.
PROGRESS_KEYS = ("clean_percent",)
AREA_KEYS = ("cleaning_area", "stats_area", "CurrentStatisticsCapability_area")
AREA_UNITS = {"m²": 1.0, "m2": 1.0, "cm²": 1e-4, "cm2": 1e-4, "ft²": 0.09290304, "ft2": 0.09290304}
# Home Assistant's own room cleaning (core vacuum/const.py VacuumEntityFeature.CLEAN_AREA, SERVICE_CLEAN_AREA,
# VacuumServiceArgument.CLEANING_AREA_ID; services.py _async_clean_area): a robot whose rooms are tied to the house's
# areas in Home Assistant cleans the areas named. Roborock, Ecovacs and Valetudo over MQTT set it (roborock/vacuum.py,
# ecovacs/vacuum.py, mqtt/vacuum.py).
CLEAN_AREA = 16384
AREA_SERVICE = "clean_area"
UNTIED_SHOWN = 8                  # What works' rooms row names at most this many of its rooms not tied to an area
AREA_ARG = "cleaning_area_id"
# Home Assistant ties each of the robot's rooms to one area (frontend ha-vacuum-segment-area-mapper.ts _areaChanged),
# so "tie each of its rooms to an area" can't help a room the robot has no room of its own for (brief 2026-12-05 item
# 3): what works is tying them where it can, or leaving that room out.
AREA_NOT_MAPPED = ("One of those rooms has none of the robovac's rooms tied to it in Home Assistant, so the robovac can't "
                   "clean it: tie them on the robovac's card or in Home Assistant (open the robovac, then Clean areas), "
                   "or leave that room out")
# The robot's own rooms for Home Assistant's room cleaning: its vacuum entities (core vacuum/const.py DATA_COMPONENT,
# HassKey("vacuum")), each entity's async_get_segments as vacuum/get_segments answers it (vacuum/websocket.py).
VACUUM_COMPONENT = "vacuum"
SEGMENTS_TIMEOUT_S = 10.0
# Its integration may ask the robot or its maker's cloud for them (electrolux/vacuum.py async_get_segments: the
# Electrolux cloud; roborock/vacuum.py, a Q7: its map refreshed from the robot), so the card's reads, every few seconds,
# ask for them at most this often (HaVacuumDriver.area_segments), as ws_robot_atlas.ROOMS_EVERY_S does a Valetudo
# robot's.
SEGMENTS_EVERY_S = 30.0


# ── Home Assistant's registries ─────────────────────────────────────────────

def _word(v: Any) -> str | None:
    v = getattr(v, "value", v)                        # a registry enum (disabled_by, a device class)
    return str(v) if v is not None else None


def _entry(e: Any) -> dict[str, Any]:
    return {"entity_id": str(e.entity_id), "platform": str(e.platform or ""), "unique_id": str(e.unique_id or ""),
            "device_id": e.device_id, "disabled_by": _word(e.disabled_by), "translation_key": e.translation_key,
            "original_device_class": _word(e.original_device_class), "device_class": _word(e.device_class),
            "name": e.name or e.original_name}


class Registry:
    """Home Assistant's entity, device and area registries, read as plain dicts. Empty when they could not be read."""

    def __init__(self, er: Any = None, ents: Any = None, devs: Any = None, areas: Any = None) -> None:
        self._er, self._ents, self._devs, self._areas = er, ents, devs, areas

    def areas(self) -> list[dict] | None:
        """Home Assistant's areas [{id, name}]; None when the area registry could not be read."""
        if self._areas is None:
            return None
        return [{"id": str(a.id), "name": str(a.name)} for a in self._areas.async_list_areas() if getattr(a, "name", None)]

    def area_mapping(self, entity_id: str) -> dict[str, list[str]] | None | bool:
        """The vacuum's rooms tied to Home Assistant's areas, as Home Assistant's clean_area reads them (its registry
        entry's options["vacuum"]["area_mapping"], {area id: [its segment ids]}, core vacuum/services.py
        _async_clean_area): None when none is set up; False when the registry could not be read (not known)."""
        e = self._ents.async_get(entity_id) if self._ents is not None else None
        if e is None:
            return False
        # Read whatever shape the registry holds (review 2026-12-01): none set up is None; one of a shape this does
        # not know is False, so Home Assistant decides and its own refusal says it.
        opts = getattr(e, "options", None)
        vac = opts.get("vacuum") if isinstance(opts, Mapping) else None
        got = vac.get("area_mapping") if isinstance(vac, Mapping) else None
        if got is None:
            return None
        if not isinstance(got, Mapping):
            return False
        return {str(k): [str(s) for s in v] for k, v in got.items() if isinstance(v, (list, tuple))}

    def entry(self, entity_id: str) -> dict | None:
        e = self._ents.async_get(entity_id) if self._ents is not None else None
        return _entry(e) if e is not None else None

    def on_device(self, device_id: str) -> list[dict]:
        """Every entity on the device, disabled ones too (a Dreame robot's "Map data" camera is off by default)."""
        if self._ents is None or not device_id:
            return []
        return [_entry(e) for e in self._er.async_entries_for_device(self._ents, device_id, include_disabled_entities=True)]

    def device(self, device_id: str) -> dict | None:
        d = self._devs.async_get(device_id) if self._devs is not None and device_id else None
        if d is None:
            return None
        return {"manufacturer": d.manufacturer, "model": d.model, "configuration_url": d.configuration_url,
                "name": d.name_by_user or d.name}


def mode_kind(option: Any) -> str | None:
    """What one option of a robot's mode setting does: "vacuum", "mop", "then" (vacuumed first, mopped after), "both" (at
    once) or None, by its words, whatever the integration: Tasshack's "sweeping_and_mopping", Ecovacs's
    "mop_after_vacuum", Valetudo's "vacuum_then_mop", Roborock's "vac_and_mop" and "vac_followed_by_mop". The card's chips read them the same way (views/robovac_mode.js
    kindOf; tests/test_robot_start_mode.py holds the two together)."""
    w = " " + re.sub(r"[^a-z0-9]+", " ", str(option or "").lower()).strip() + " "
    v, m = bool(_VAC.search(w)), bool(_MOP.search(w))
    if not v or not m:
        return "vacuum" if v else "mop" if m else None
    one = re.split(r"\b(?:after|then|before|followed)\b", w)
    if len(one) != 2:
        return "both"
    first = one[1] if re.search(r"\bafter\b", w) else one[0]
    return "then" if _VAC.search(first) and not _MOP.search(first) else None


def start_mode_of(vs: Any) -> str:
    """The robot's "New cleans start as" (robot.start_mode in its store), START_MODE_DEFAULT until the owner picks."""
    m = ((getattr(vs, "data", None) or {}).get("robot") or {}).get("start_mode")
    return m if m in START_MODES else START_MODE_DEFAULT


async def apply_start_mode(drv: Any, vs: Any, *, context=None, picked: str | None = None) -> bool:
    """Before every clean PadSpan starts (ws_robot_atlas._clean, apply_start_mode_to_start): the
    robot set to its "New cleans start as" mode.
    A robot with no such switch (a Valetudo robot at its address, one with no cleaning-mode select): nothing.
    `picked`: the mode (MODE_KINDS) whoever starts it pressed on the card just before (views/robovac_mode.js withPick):
    that is this clean's, set here as the standing choice would be (something may have changed it since the press), and
    the standing choice is the next one's."""
    setter = getattr(drv, "set_start_mode", None)
    mode = start_mode_of(vs)
    if mode == "last" or not callable(setter):
        return False
    return await setter(picked or mode, context=context)


async def apply_start_mode_to_start(drv: Any, vs: Any, *, context=None, picked: str | None = None) -> bool:
    """The card's Start (ws_vacuum.ws_vacuum_robot_control): a new clean, the robovac docked (with an error shown there
    too) or idle, starts in its "New cleans start as" mode, as a preset's does. Start on a clean going or held (its state, or Dreame's own `paused` on its
    dock) goes on with that clean, and one on its way home may too: their mode is left alone. "Last used": nothing is
    read."""
    if start_mode_of(vs) == "last" or not drv.can_start():
        return False
    try:
        st = await drv.state()
        status = st.get("status")
    except vr.RobotError:                # it stopped answering while on the move: no new clean
        return False
    held = (getattr(drv._st(), "attributes", None) or {}).get("paused") is True
    if held or not (status in ("docked", "idle") or (status == "error" and drv.on_power(st) is True)):
        return False
    return await apply_start_mode(drv, vs, context=context, picked=picked)


def registry(hass) -> Registry:
    """The registries, read in-process (never over the network). A failure reads as empty registries: the card then
    knows only what the robot's own state says."""
    try:
        from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er  # noqa: PLC0415
        return Registry(er, er.async_get(hass), dr.async_get(hass), ar.async_get(hass))
    except Exception:  # noqa: BLE001 — no registry: the robot's state alone
        _quiet_error("robot_ha:registry")
        return Registry()


async def ha_segments(hass, entity_id: str) -> list[dict] | None:
    """The robot's own rooms as Home Assistant has them for its room cleaning, as its vacuum/get_segments command
    answers them (core vacuum/websocket.py handle_get_segments: the entity's async_get_segments, CLEAN_AREA only):
    each Segment as a plain dict of its fields ({id, name, group}), as Home Assistant's frontend gets them over its
    websocket and saves them as last_seen_segments. Read in-process, from the entity; its integration may ask the robot
    or its maker's cloud for them (SEGMENTS_EVERY_S). None when there are none to read: no such entity, no CLEAN_AREA,
    or the read failed or took SEGMENTS_TIMEOUT_S."""
    comp = (getattr(hass, "data", None) or {}).get(VACUUM_COMPONENT)
    get = getattr(comp, "get_entity", None)
    ent = get(entity_id) if callable(get) else None
    try:
        if ent is None or not int(getattr(ent, "supported_features", 0) or 0) & CLEAN_AREA:
            return None
        got = await asyncio.wait_for(ent.async_get_segments(), SEGMENTS_TIMEOUT_S)
    except Exception:  # noqa: BLE001 — not given: nothing is proposed
        _quiet_error("robot_ha:segments")
        return None
    out: list[dict] = []
    for s in got or []:
        if dataclasses.is_dataclass(s) and not isinstance(s, type):
            d = dataclasses.asdict(s)
        elif isinstance(s, Mapping):
            d = dict(s)
        else:
            continue
        if d.get("id") not in (None, ""):
            out.append(d)
    return out


def _address(url: Any) -> str | None:
    """A device's configuration_url as an address PadSpan may offer for the robot: http(s) only, as the card's own box
    takes it (vi.valetudo_map_url), and never one with a login in it (vacuum_robot_set refuses those)."""
    u = str(url or "").strip().rstrip("/")
    try:
        vi.valetudo_map_url(u)
    except vi.VacuumImportError:
        return None
    return None if "@" in urlsplit(u).netloc else u


def _companions(ents: list[dict]) -> dict[str, Any]:
    """The robot's battery sensor and its map cameras, among the entities on its device.

    Battery: the sensor whose device class is battery. Cameras with "wifi" in them (Dreame's Wi-Fi maps) are not
    maps of the floor. Tasshack's dreame_vacuum (camera.py:99-108, 632-652): the live map camera's unique id ends
    "_map_map", its "Map data" camera's "_map_map_data" (off by default), a saved map's "_map_<n>" (another frame).
    Any other integration: the first camera turned on with "map" in its id (a robot running Valetudo over MQTT:
    unique id "<identifier>_camera_MapData", Valetudo's InLineHassComponent.js:18).

    For every kind (the owner, 2026-12-01: "make sure my logic and feature set transfers to all supported robovacs"):
    its image entities turned on ("images"), the card's map picture where it has no map camera (Roborock's and
    Ecovacs's maps, roborock/image.py, ecovacs/image.py; matched on the domain, never on "map": Roborock names its
    image after the map), never a map to import. Roborock Custom Map's images turned on ("map_images", by their
    integration, roborock_custom_map: on the robot's own device, rcm/image.py:114-141) are a map to import where it
    has no map camera (profile). "roborock_b01": its Roborock's own map image is a Q7's or Q10's (roborock/image.py
    RoborockMapQ7/Q10, unique id "map_<duid>"), a robot Roborock Custom Map doesn't read (it takes Roborock's V1
    robots only, rcm/__init__.py:44-45). "status": a sensor of translation key "status" (Roborock's own status word).
    And the clean's own progress and cleaned-area sensors (job_progress),
    matched by their translation key or unique-id suffix, never by the entity id's words, which Home Assistant forms in
    the house's language: PROGRESS_KEYS and AREA_KEYS."""
    out: dict[str, Any] = {"battery": None, "camera": None, "json_camera": None, "saved_cameras": [],
                           "fast_mapping": None, "images": [], "map_images": [], "roborock_b01": False,
                           "progress": None, "area": None, "status": None, "phase": None, "cleaning_mode": None, "mode_selects": [],
                           "entities": [e["entity_id"] for e in ents]}
    other = None
    for e in ents:
        eid, uid, on = e["entity_id"], e["unique_id"], not e.get("disabled_by")
        dom = eid.split(".", 1)[0]
        if dom == "sensor" and on and out["battery"] is None \
                and "battery" in (e.get("original_device_class"), e.get("device_class")):
            out["battery"] = eid
        if dom == "sensor" and on:
            tk = str(e.get("translation_key") or "")
            for key, words in (("progress", PROGRESS_KEYS), ("area", AREA_KEYS)):
                if out[key] is None and any(tk == w or (uid.endswith("_" + w) and not uid.endswith("_total_" + w))
                                             for w in words):
                    out[key] = eid
        # Its own status word as a sensor (Roborock's, translation key "status": going_to_target on its way to a spot,
        # which Home Assistant's activity calls cleaning; robot_zones).
        if dom == "sensor" and on and out["status"] is None and e.get("translation_key") == "status":
            out["status"] = eid
        # What it does this moment as a sensor (Tasshack's "state": sweeping, returning, washing, mopping): the only
        # place a clean that vacuums first and mops after says which half it is in (phase_of).
        if dom == "sensor" and on and out["phase"] is None and e.get("translation_key") == "state" and uid.endswith("_state"):
            out["phase"] = eid
        # Its own cleaning-mode select (Tasshack's: unique id "<id>_cleaning_mode"; never a room's own,
        # "<id>_room_<n>_cleaning_mode"): what "New cleans start as" sets (HaVacuumDriver.set_start_mode).
        if dom == "select" and on and out["cleaning_mode"] is None and "_room_" not in uid and (
                e.get("translation_key") == "cleaning_mode" or uid.endswith("_cleaning_mode")):
            out["cleaning_mode"] = eid
        # Any other setting of the robot's own that may say vacuum or mop (Ecovacs's work mode, Valetudo's operation mode
        # over MQTT): told by its options, read when wanted (HaVacuumDriver.mode_select); one named a mode first.
        elif dom == "select" and on and "_room_" not in uid:
            named = "mode" in f"{e.get('translation_key') or ''} {uid} {eid}".lower()
            out["mode_selects"].insert(sum(1 for s in out["mode_selects"] if s[1]) if named else len(out["mode_selects"]), (eid, named))
        if dom == "image" and on:
            out["images"].append(eid)
            if e.get("platform") == "roborock_custom_map":
                out["map_images"].append(eid)
        if dom == "image" and e.get("platform") == "roborock" and uid.startswith("map_"):
            out["roborock_b01"] = True
        # Its "Start fast mapping" button (Tasshack's button.py key start_fast_mapping, unique id "<mac>_<key>",
        # entity.py:150): a robot maps a floor from PadSpan's setup without its maker's app (plan §15).
        if dom == "button" and on and uid.endswith("_start_fast_mapping"):
            out["fast_mapping"] = eid
        if dom != "camera" or "wifi" in (uid + eid).lower():
            continue
        if uid.endswith("_map_map_data"):
            out["json_camera"] = eid
        elif re.search(r"_map_\d+$", uid):
            out["saved_cameras"].append(eid)
        elif uid.endswith("_map_map"):
            out["camera"] = eid
        elif on and other is None and "map" in (uid + eid).lower():
            other = eid
    out["camera"] = out["camera"] or other
    out["mode_selects"] = [eid for eid, _named in out["mode_selects"]]
    return out


def profile(hass, entity_id: str, reg: Registry | None = None) -> dict[str, Any]:
    """What the driver and the card need to know of one vacuum entity (plan §3.3), from the registries and its state:
    {entity_id, name, platform, device_id, manufacturer, valetudo_mqtt, suggest_url, companions, kind, tier}."""
    reg = reg or registry(hass)
    e = reg.entry(entity_id) or {}
    dev_id = e.get("device_id") or None
    dev = (reg.device(dev_id) if dev_id else None) or {}
    st = hass.states.get(entity_id)
    attrs = getattr(st, "attributes", None) or {}
    platform = str(e.get("platform") or "")
    manufacturer = str(dev.get("manufacturer") or "")
    # A robot running Valetudo, through its own MQTT discovery: manufacturer "Valetudo", configuration_url its own
    # address (HassController.js:76-85). Its REST address, given, makes it a Valetudo robot at its address.
    mqtt = platform == "mqtt" and manufacturer.strip().lower() == "valetudo"
    prof = {"entity_id": entity_id, "name": str(attrs.get("friendly_name") or e.get("name") or entity_id)[:80],
            "platform": platform, "device_id": dev_id, "manufacturer": manufacturer, "valetudo_mqtt": mqtt,
            "suggest_url": _address(dev.get("configuration_url")) if mqtt else None,
            "companions": _companions(reg.on_device(dev_id) if dev_id else [])}
    # The image entity updated last (Roborock has one a saved map, and updates the one it is on; an image's state is
    # when its picture last changed, ISO, so the newest sorts last).
    def _changed(i: str) -> str:
        s = str(getattr(hass.states.get(i), "state", "") or "")
        return s if s[:1].isdigit() else ""               # "unknown" / "unavailable" sort after every date
    def _newest(imgs: list[str]) -> str | None:
        return max((i for i in imgs if _changed(i)), key=_changed, default=None)
    c = prof["companions"]
    # Its map to import where it has no map camera: Roborock Custom Map's, the one updated last. One with no picture
    # (unknown, or unavailable: left behind by an uninstall, or its integration still starting) never is.
    c["camera"] = c["camera"] or _newest(c["map_images"])
    # The card's map picture: its map camera, else the image entity updated last.
    c["picture"] = c["camera"] or _newest(c["images"])
    cls = driver_class(platform)
    prof["kind"], prof["tier"] = cls.kind_of(prof), cls.tier_of(prof)
    return prof


def vacuum_entities(hass) -> list[dict[str, Any]]:
    """The picker (contracts §5.3 robots): every vacuum entity Home Assistant has, as {entity_id, name, platform,
    kind, tier, suggest_url}, best supported first, then by name. Reads the registries, never a robot."""
    reg = registry(hass)
    out = []
    for st in hass.states.async_all("vacuum"):
        p = profile(hass, st.entity_id, reg)
        out.append({k: p[k] for k in ("entity_id", "name", "platform", "kind", "tier", "suggest_url")})
    out.sort(key=lambda r: (TIER_RANK.get(r["tier"], len(TIER_RANK)), r["name"].lower()))
    return out


def driver_class(platform: str) -> type[HaVacuumDriver]:
    """The driver an integration's robots get. Every integration has the universal tier; one with its own driver
    gets that here: Tasshack's dreame_vacuum (Dreame, MOVA, Mijia, Trouver), robot_dreame.py; xiaomi_miio and
    Roborock's zones, and Shark's rooms, robot_zones.py (brief 2026-12-05 item 10)."""
    if platform == "dreame_vacuum":
        from .robot_dreame import DreameDriver  # noqa: PLC0415 — robot_dreame builds on this module
        return DreameDriver
    if platform in ("xiaomi_miio", "roborock"):
        from .robot_zones import ZoneVacuumDriver  # noqa: PLC0415 — robot_zones builds on this module
        return ZoneVacuumDriver
    if platform == "sharkiq":
        from .robot_zones import SharkDriver  # noqa: PLC0415
        return SharkDriver
    return HaVacuumDriver


def driver_for_entity(hass, vs: vi.VacuumStore, entity_id: str) -> HaVacuumDriver:
    """The driver for the robot the owner picked (vacuum_run.driver_for, with no address set)."""
    prof = profile(hass, entity_id)
    return driver_class(prof["platform"])(hass, vs, entity_id, prof)


# ── the universal tier ──────────────────────────────────────────────────────

class HaVacuumDriver(vr.RobotDriver):
    """Any vacuum in Home Assistant (plan §3.6): what Home Assistant itself knows of it. Its status is Home Assistant's
    activity, its battery its battery sensor, and Start, Pause and Dock are Home Assistant's vacuum services, each
    only where its integration has it (supported_features). It cannot be sent to a spot (can_run False), so the run
    engine refuses no_runs before reading anything, and has nothing to test with the owner (tested)."""

    kind = "ha_vacuum"
    tested = True
    can_run = False
    frames: tuple[str, ...] = ()
    refresh_s: int | None = None                 # seconds between its position's updates through Home Assistant

    def __init__(self, hass, vs: vi.VacuumStore, entity_id: str, prof: dict) -> None:
        super().__init__(hass, vs)
        self.entity_id, self.prof = entity_id, prof
        self.kind, self.tier = self.kind_of(prof), self.tier_of(prof)

    @classmethod
    def kind_of(cls, prof: dict) -> str:
        """Its closed kind word (contracts §3.3): a robot running Valetudo over MQTT, or any other vacuum."""
        return "valetudo_mqtt" if prof.get("valetudo_mqtt") else "ha_vacuum"

    @classmethod
    def tier_of(cls, prof: dict) -> str:
        """How far PadSpan goes with it: map and live place (Valetudo's "Map data" camera), else card only."""
        return "live" if prof.get("valetudo_mqtt") else "card"

    def seen(self) -> None:
        """Once a day while its card reads such a robot: which kind the houses have."""
        if self.kind == "valetudo_mqtt":
            self.count_daily("kind_valetudo_mqtt")
        else:
            self.count_daily("kind_ha_vacuum")

    def _st(self):
        return self.hass.states.get(self.entity_id) if self.entity_id else None

    @property
    def features(self) -> int:
        """Its supported_features (Home Assistant keeps the IntFlag itself in-process)."""
        st = self._st()
        try:
            return int((getattr(st, "attributes", None) or {}).get("supported_features") or 0)
        except (TypeError, ValueError):
            return 0

    # ── "New cleans start as" (START_MODES) ──

    def _mode_kinds(self, sel: str) -> dict[str, str]:
        """What a setting's options do, {mode_kind: the option}, the first of each. No I/O."""
        out: dict[str, str] = {}
        for o in (getattr(self.hass.states.get(sel), "attributes", None) or {}).get("options") or ():
            if k := mode_kind(o):
                out.setdefault(k, str(o))
        return out

    def mode_select(self) -> str | None:
        """The robot's own setting that says vacuum, mop or both: its cleaning-mode select, else another of its selects
        with a vacuum option and a mop option (as the card's chips find it), else one with two such modes (a robot whose
        list is shorter just now, its mop off). None: it has none."""
        c = self.prof["companions"]
        if c.get("cleaning_mode"):
            return c["cleaning_mode"]
        kinds = {s: set(self._mode_kinds(s)) for s in c.get("mode_selects") or ()}
        return next((s for s, k in kinds.items() if {"vacuum", "mop"} <= k),
                    next((s for s, k in kinds.items() if len(k) > 1), None))

    def start_modes(self) -> dict[str, str]:
        """The modes its own setting offers, {mode: the option that is it}; none of its own: {} (the card then has no
        switch, and every clean starts as the robot was left). "both" is at once, else one after the other. No I/O."""
        sel = self.mode_select()
        k = self._mode_kinds(sel) if sel else {}
        both = k.get("both") or k.get("then")
        return {m: o for m, o in (("vacuum", k.get("vacuum")), ("mop", k.get("mop")), ("both", both)) if o}

    async def set_start_mode(self, mode: str, *, context=None) -> bool:
        """Before a clean PadSpan starts: its own vacuum-or-mop setting set to `mode`'s option ("then": one after the
        other), as the one who pressed Start. True when it was changed; "last", or the mode it is in already: nothing
        sent. Only the select on the device of the vacuum the owner picked (tests/test_never_touches_others.py holds this
        guard). The setting gone or out of reach, the mode not offered now, refused or unanswered: mode_not_set, and the
        clean is not started (Home Assistant skips an unavailable entity without a word, and it would go out mopping)."""
        if mode == "last":
            return False
        not_set = vr.RunRefused("mode_not_set", "Home Assistant can't set the robovac's cleaning mode right now, so this clean "
                                                "was not started. Set the mode in the robovac's own app, or pick Last used "
                                                "under New cleans start as.")
        sel = self.mode_select()
        st = self.hass.states.get(sel) if sel else None
        opt = (self._mode_kinds(sel).get(mode) or self.start_modes().get("both" if mode == "then" else mode)) if sel else None
        if not sel or sel not in self.prof["companions"]["entities"] or not opt or st is None or st.state == "unavailable":
            self.count("start_mode_failed")
            raise not_set
        if st.state == opt:
            return False
        try:
            await asyncio.wait_for(self.hass.services.async_call(
                "select", "select_option", {"entity_id": sel, "option": opt}, blocking=True, context=context),
                SERVICE_TIMEOUT_S)
        except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
            self.count("start_mode_failed")
            raise not_set from exc
        self.count("start_mode_set")
        return True

    def buttons(self) -> dict[str, bool]:
        f = self.features
        return {a: bool(f & bit) for a, (_svc, bit) in CONTROL.items()}

    def ready(self) -> None:
        if not self.entity_id:
            raise vr.RunRefused("no_entity", "Pick the robovac in Home Assistant first")
        st = self._st()
        if st is None or st.state in GONE:
            raise vr.RunRefused("unavailable", "Home Assistant says the robovac is unavailable")

    def start_refusal(self, st: dict) -> str | None:
        return None if st.get("status") in ("docked", "idle") else "robot_busy"

    def on_power(self, st: dict) -> bool | None:
        """On a dock that charges it (a cleaning preset's field rule, vr.RobotDriver.clean_refusal): the integration's own
        `docked` attribute where it gives one (Tasshack's dreame_vacuum: charging or charged, and not cleaning, mapping or
        cruising, device.py:9496-9513, 11086; its status reads idle on a full battery, device.py:8211), else Home
        Assistant's activity docked. Its groups of rooms clean through Home Assistant's own room cleaning where its
        integration has it (can_areas, clean_areas), else it offers Full house only."""
        docked = (getattr(self._st(), "attributes", None) or {}).get("docked")
        return docked if isinstance(docked, bool) else st.get("status") == "docked"

    def has_wifi(self) -> bool:
        return False

    def _battery(self, attrs: Any) -> int | None:
        """Its battery sensor's reading, else a battery_level attribute (an integration's own), else None (the run's
        battery checks are then skipped). Whole percent, 0 to 100."""
        sensor = self.prof["companions"].get("battery")
        bs = self.hass.states.get(sensor) if sensor else None
        try:
            return max(0, min(100, int(float(bs.state))))
        except (AttributeError, TypeError, ValueError, OverflowError):
            pass                                     # none, or not a number now (unavailable)
        lv = attrs.get("battery_level")
        if isinstance(lv, (int, float)) and not isinstance(lv, bool) and math.isfinite(lv):
            return max(0, min(100, int(lv)))
        return None

    async def state(self) -> dict[str, Any]:
        """robot_state()'s keys from Home Assistant: its activity as the status, one to one (cleaning, docked, idle,
        paused, returning, error; core/vacuum/const.py VacuumActivity), its battery, and "raw", the integration's own
        status word where it gives one (a "status" attribute). Unavailable: RobotError "unavailable", as an
        unreachable robot is, so the card says so and a run going counts it a failed read."""
        st = self._st()
        if st is None or st.state in GONE:
            self.count_daily("state_unavailable")
            raise vr.RobotError("unavailable", "Home Assistant says the robovac is unavailable")
        attrs = st.attributes or {}
        status = str(st.state or "")[:40] or None
        raw = attrs.get("status")
        err = attrs.get("error") if status == "error" else None
        return {"status": status, "flag": None,
                "error": str(err)[:200] if isinstance(err, str) and err else None,
                "error_kind": None, "error_subsystem": None,
                "battery": self._battery(attrs), "charging": None,
                "raw": str(raw)[:40] if isinstance(raw, str) and raw else None}

    async def _service(self, domain: str, service: str, data: dict | None = None, *, response: bool = False,
                       timeout: float | None = None, context=None) -> Any:
        """One Home Assistant service call on this robot, waited for (blocking), at most `timeout`
        (SERVICE_TIMEOUT_S) seconds. Its target is always the vacuum the owner picked, never another
        (tests/test_never_touches_others.py holds this line)."""
        data = {**(data or {}), "entity_id": self.entity_id}
        return await asyncio.wait_for(self.hass.services.async_call(
            domain, service, data, blocking=True, context=context, return_response=response),
            SERVICE_TIMEOUT_S if timeout is None else timeout)

    async def control(self, action: str, *, context=None) -> None:
        """Start, Pause or Dock (vacuum.start, vacuum.pause, vacuum.return_to_base), as the one who pressed it
        (context). Only where its integration has it, else not_supported; refused or unanswered: ha_refused."""
        svc, bit = CONTROL[action]
        if not self.features & bit:
            raise vr.RobotError("not_supported", "Its Home Assistant integration has no such button")
        try:
            await self._service("vacuum", svc, context=context)
        except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
            self.count("control_failed")
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac") from exc
        if action == "start":
            self.count("control_start")
        elif action == "pause":
            self.count("control_pause")
        else:
            self.count("control_home")

    async def pose(self) -> dict | None:         # Home Assistant's vacuum says nothing of where it is
        return None

    async def plan_map(self) -> Any:             # nor gives a map: plan() then plans on PadSpan's rooms
        return None

    async def timer_soon(self) -> str | None:    # a schedule in the maker's app is not in Home Assistant
        return None

    async def goto(self, x: float, y: float) -> str:
        raise vr.RobotError("not_supported", "Its Home Assistant integration cannot send it to a spot")

    async def wifi(self) -> Any:                 # never asked: has_wifi() is False
        return None

    async def map_changed(self, lk: dict, vmap: Any) -> str | None:
        """Is the robot's map still the one imported? With a map of its own in Valetudo's shape (a "Map data"
        camera): Valetudo's rule, its dock (vacuum_run.map_check). Without one nothing of the robot's says:
        map_unknown. A kind that knows more (its dock or its rooms now, rooms_check) says so itself."""
        if isinstance(vmap, dict):
            self.count("map_dock")
            res = vr.map_check(lk, vmap)
        else:
            self.count("map_unknown")
            res = "map_unknown"
        if res == "map_changed":
            self.count("map_changed")
        return res

    async def plan(self, lk: dict, vmap: Any, room: str | None) -> dict[str, Any]:
        """The one planner (vacuum_run.plan_spots): on the robot's own map where it gave one, else on PadSpan's rooms
        on the link's floor (plan_on_rooms; those the robot can reach, _plan_rooms), the spots in the link's units."""
        if isinstance(vmap, dict):
            self.count("plan_robot_map")
            return await self.hass.async_add_executor_job(vr.plan_spots, vmap, room or None)
        self.count("plan_padspan_rooms")
        fab = self.hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        rooms = self._plan_rooms(lk, fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {})
        return await self.hass.async_add_executor_job(plan_on_rooms, lk, rooms, room or None)

    def _plan_rooms(self, lk: dict, rooms_flat: dict) -> dict:   # a kind that knows the floor it reached keeps those
        return rooms_flat

    # Cleaning (Full house, its own rooms, zones) is vacuum_run.RobotDriver's (WP11): Full house by its START bit
    # (buttons), no rooms or zones. A kind that cleans them (robot_dreame) overrides those members.

    # ── groups of rooms through Home Assistant's own room cleaning (the owner, 2026-12-01: "Build it, ask once") ──
    # A "rooms" preset (robot_presets) is PadSpan's rooms, and PadSpan's rooms are Home Assistant's areas by name
    # (area_rename.py): where its integration has CLEAN_AREA (Roborock, Ecovacs, Valetudo over MQTT), the preset is
    # sent as vacuum.clean_area with those areas' ids, and Home Assistant cleans the robot's rooms the owner tied to
    # them in Home Assistant (the vacuum's segment-to-area mapping). A kind that cleans its own rooms or zones from
    # PadSpan (robot_dreame) does that instead. Not yet checked on a real robot, so the first such clean of a kind asks
    # once (ws_robot_atlas: areas_untested), and every outcome is counted. Its room buttons and the preset editor's
    # choices are only the areas that mapping covers (robot_presets.area_rooms, brief 2026-12-05 item 3); where it
    # leaves rooms of the robot's untied, the card proposes ties by name and writes them once the owner confirms
    # (ws_robot_areas.py; the owner, 2026-12-06).

    def can_areas(self) -> bool:
        return bool(self.features & CLEAN_AREA) and not (self.can_rooms() or self.can_zones())

    def areas(self) -> list[dict] | None:
        """Home Assistant's areas [{id, name}], None when they could not be read."""
        return registry(self.hass).areas()

    def area_mapping(self) -> dict | None | bool:
        """Its rooms tied to areas in Home Assistant (Registry.area_mapping): a dict, None (none) or False (not known)."""
        return registry(self.hass).area_mapping(self.entity_id)

    async def area_segments(self, *, kept: bool = False) -> list[dict] | None:
        """Its own rooms as Home Assistant has them for its room cleaning (ha_segments): what the owner ties to areas,
        and what Home Assistant's mapping dialog saves as last_seen_segments. None: none to read. Asked now, and kept
        on its store in memory; the card's reads (kept) take the last answer and ask again at most every
        SEGMENTS_EVERY_S (a failed read waits too), and a read in flight leaves the last answer to the reads meanwhile,
        as ws_robot_atlas._segments_kept does. A write asks now (ws_robot_areas.ws_robot_area_map)."""
        memo = getattr(self.vs, "_ha_segments", None)
        if not isinstance(memo, dict) or memo.get("entity") != self.entity_id:
            memo = self.vs._ha_segments = {"entity": self.entity_id, "at": None, "segs": None, "read": None}
        now = time.monotonic()
        if kept and (memo["read"] is not None or (memo["at"] is not None and now - memo["at"] < SEGMENTS_EVERY_S)):
            return memo["segs"]
        memo["at"], memo["read"] = now, (read := object())
        try:
            segs = await ha_segments(self.hass, self.entity_id)
        finally:
            mine = memo["read"] is read               # an older read ending after a newer one leaves it as it is
            if mine:
                memo["read"] = None
        if mine:
            memo["segs"] = segs
        return segs

    async def clean_areas(self, area_ids: list[str], *, context=None) -> None:
        """vacuum.clean_area with the areas' ids, as the one who pressed it (context). Refused by Home Assistant:
        areas_not_mapped (its rooms not tied to those areas: area_mapping_not_configured or areas_not_mapped,
        vacuum/strings.json), areas_no_service (no such action in this Home Assistant), else ha_refused."""
        if not self.can_areas():
            raise vr.RobotError("not_supported", "This robovac can't clean single rooms from here")
        try:
            await self._service("vacuum", AREA_SERVICE, {AREA_ARG: [str(a) for a in area_ids]}, context=context)
        except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
            key = goto_error_kind(exc)
            if key in ("area_mapping_not_configured", "areas_not_mapped"):
                self.count("area_not_mapped")
                raise vr.RobotError("areas_not_mapped", AREA_NOT_MAPPED) from exc
            if key == "service_not_found":
                self.count("area_no_service")
                raise vr.RobotError("areas_no_service", "This Home Assistant has no room cleaning for vacuums yet: "
                                                        "update Home Assistant") from exc
            self.count("area_refused")
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac") from exc
        self.count("area_sent")
        # Which integration it went through (review 2026-12-01: "ha_vacuum" alone can't say which works in houses;
        # Matter and Electrolux their own since brief 2026-12-05 item 12).
        plat = str(self.prof.get("platform") or "")
        if plat == "roborock":
            self.count("area_sent_roborock")
        elif plat == "ecovacs":
            self.count("area_sent_ecovacs")
        elif plat == "mqtt":
            self.count("area_sent_mqtt")
        elif plat == "matter":
            self.count("area_sent_matter")
        elif plat == "electrolux":
            self.count("area_sent_electrolux")
        else:
            self.count("area_sent_other")

    def area_kind(self) -> str:
        """What a room clean's one OK is kept by (ws_robot_atlas, robot.ok_area_kinds): its kind, and for any other
        Home Assistant vacuum its integration too, so an OK given on a Roborock never covers an Ecovacs."""
        return self.kind if self.kind != "ha_vacuum" else f"ha_vacuum:{self.prof.get('platform') or ''}"

    def _mine(self, lk: dict | None) -> bool:
        """The link is this robot's: imported from a camera on its device, or naming it."""
        if not isinstance(lk, dict) or not lk.get("map_id"):
            return False
        return lk.get("vacuum_entity") == self.entity_id or (
            lk.get("read") in ("camera_png", "camera_attrs") and lk.get("ref") in self.prof["companions"]["entities"])

    def rows(self, lk: dict | None) -> list[dict[str, Any]]:
        """What works with this robot (contracts §6.2), feature by feature: yes, a step (with its link) or no (why).
        Its map and place come from a map camera on its device once imported; a robot running Valetudo over MQTT
        does the rest at its own address (give_address)."""
        def row(feature, state, why=None, link=None, note=None):
            return {"feature": feature, "state": state, "why": why, "link": link, "note": note}
        c = self.prof["companions"]
        cam, mine, mqtt = c.get("camera"), self._mine(lk), self.kind == "valetudo_mqtt"
        # A map that is only a picture (an image entity, Roborock Custom Map's: its calibration and rooms,
        # rcm/image.py:478-482) never says where the robot is.
        unplaced = row("live", "no", "no_position_in_ha")
        picture_only = str((lk.get("ref") if mine else cam) or "").startswith("image.")
        out = [row("controls", "yes" if any(self.buttons().values()) else "no")]
        if mine:
            out.append(row("map", "yes"))
            out.append(unplaced if picture_only else row("live", "yes") if self.vs.link_on()
                       else row("live", "step", "live_off", IMPORT_LINK))
        elif cam:
            out += [row("map", "step", "import_map", IMPORT_LINK),
                    unplaced if picture_only else row("live", "step", "import_map", IMPORT_LINK)]
        elif self.prof.get("platform") == "roborock" and not c.get("roborock_b01"):
            # A Roborock with no map to import: Roborock Custom Map gives it one (never its place).
            out += [row("map", "step", "needs_custom_map", CUSTOM_MAP_LINK), unplaced]
        else:
            out += [row("map", "no", "no_map_in_ha"), unplaced]
        for f in ("runs", "find"):
            out.append(row(f, "step", "give_address") if mqtt else row(f, "no", "no_goto_in_ha"))
        for f in ("wifi_stop", "wifi_moving"):
            out.append(row(f, "step", "give_address") if mqtt else row(f, "no", "no_wifi_in_ha"))
        # Its rooms in Home Assistant tied to your areas (brief 2026-12-05 item 9): its clean_area cleans only those, and
        # one not tied is left out without a word. The step links its device page, where Home Assistant ties them.
        tied = self.rooms_tied()
        if tied is not None:
            dev = self.prof.get("device_id")
            out.append(row("rooms", "yes") if not tied["untied"]
                       else row("rooms", "step", "rooms_untied", f"/config/devices/device/{dev}" if dev else None))
        if mqtt:
            # The Beacon improvement program pauses and resumes its clean at its own address (robot_beacon.py,
            # ValetudoRestDriver.beacon_pause), as its runs and Wi-Fi go (the owner, 2026-12-01).
            out.append(row("beacon", "step", "give_address"))
            # Over MQTT Valetudo cleans its rooms but can't split, join or rename them; at its address PadSpan names
            # them from your floor plan (robot_valetudo_names.py; brief 2026-12-05 item 2).
            out.append(row("names", "step", "give_address"))
        return out

    def rooms_tied(self) -> dict[str, Any] | None:
        """What works' rooms row (brief 2026-12-05 item 9): {tied, of, untied: [the first UNTIED_SHOWN names]} of its
        rooms in Home Assistant (area_segments, as the card's reads kept them: no request here) tied to an area there.
        None where it cleans no areas, is of the Dreame family (its card's Set up names its rooms), its rooms have not
        been read yet, or its ties can't be read."""
        if not self.can_areas() or self.kind == "dreame":
            return None
        memo = getattr(self.vs, "_ha_segments", None)
        segs = memo.get("segs") if isinstance(memo, dict) and memo.get("entity") == self.entity_id else None
        mapping = self.area_mapping()
        if not segs or mapping is False:
            return None
        tied = {str(x) for v in (mapping or {}).values() for x in v}
        untied = [str(s.get("name") or s.get("id"))[:60] for s in segs if str(s.get("id")) not in tied]
        return {"tied": len(segs) - len(untied), "of": len(segs), "untied": untied[:UNTIED_SHOWN]}

    def notes(self) -> list[dict[str, Any]]:     # {code, s}: a cloud robot's refresh, the maker's schedules
        return []

    def describe(self, lk: dict | None) -> dict[str, Any]:
        """The status's "driver" block (contracts §5.2-§5.6)."""
        kinds = (self.vs.data.get("robot") or {}).get("ok_kinds")
        dev = self.prof.get("device_id")
        return {"kind": self.kind, "entity_id": self.entity_id, "name": self.prof["name"], "tier": self.tier,
                "tested": self.tested, "ok": isinstance(kinds, list) and self.kind in kinds, "can_run": self.can_run,
                "buttons": self.buttons(), "rows": self.rows(lk), "notes": self.notes(),
                "device_url": f"/config/devices/device/{dev}" if dev else None,
                "suggest_url": self.prof.get("suggest_url"), "refresh_s": self.refresh_s,
                # The rooms row's numbers and names (rooms_tied), where it has that row.
                **({"rooms_tied": tied} if (tied := self.rooms_tied()) is not None else {}),
                # The card's map picture (views/robovac_own.js cameraOf reads its entity_picture): its map camera (or
                # Roborock Custom Map's image, which the import reads too), else an image entity on its device
                # (_companions), which only the card shows.
                "camera": self.prof["companions"].get("camera") or self.prof["companions"].get("picture"),
                # "New cleans start as": the owner's pick (robot.start_mode, START_MODE_DEFAULT until then) and the
                # modes this robot offers; none: the card has no switch.
                "start_mode": start_mode_of(self.vs), "start_modes": list(self.start_modes())}

    # ── the Beacon improvement program (robot_beacon.py; contracts §21.4.3) ──
    beacon_pause = False             # the kinds whose resume is checked turn it on (DreameDriver: §21.12 hook 3)

    def can_pause_resume(self) -> bool:
        a = (getattr(self._st(), "attributes", None) or {})
        return bool(self.beacon_pause and self.features & PAUSE and self.features & START
                    and isinstance(a.get("cleaned_area"), (int, float)) and isinstance(a.get("cleaning_time"), (int, float)))

    async def _beacon_call(self, service: str, bit: int, context) -> None:
        """vacuum.pause or vacuum.start straight through _service with the program's context: never control() (no
        control_* count; those count people's buttons) and never start() (WP5's DreameDriver.start() stops a held job
        first, which would end the very clean the program paused)."""
        if not self.features & bit:
            raise vr.RobotError("not_supported", "Its Home Assistant integration has no such button")
        try:
            await self._service("vacuum", service, context=context)
        except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac") from exc

    async def pause_job(self, *, context=None) -> None:
        await self._beacon_call("pause", PAUSE, context)

    async def resume_job(self, *, context=None) -> None:
        await self._beacon_call("start", START, context)

    def _status_now(self) -> str | None:
        """Its status now, without the quiet-robot check (job_progress): Home Assistant's activity; None unavailable."""
        st = self._st()
        return None if st is None or st.state in GONE else str(st.state or "")[:40] or None

    def job_progress(self) -> dict | None:
        """How far the clean going has got (vr.RobotDriver.job_progress), from Home Assistant's states alone: the
        vacuum's own cleaning_progress (%) and cleaned_area (m²), Tasshack dreame_vacuum's names (both 0 while docked);
        else its device's progress and cleaned-area sensors (_companions: Roborock, Ecovacs, Valetudo over MQTT), the
        area in m² by the sensor's unit. "from" says where each came from: attr or sensor (robot_progress counts it).
        Only while it cleans or holds a clean paused, never while it maps (its status fast_mapping)."""
        a = getattr(self._st(), "attributes", None) or {}
        raw = a.get("status")
        if isinstance(raw, str) and raw.strip().lower().replace(" ", "_") == "fast_mapping":
            return None
        try:
            status = self._status_now()
        except vr.RobotError:
            return None
        if status not in ("cleaning", "paused"):
            return None
        comp = self.prof["companions"]
        pct, area = job_pct(a.get("cleaning_progress")), _area(a.get("cleaned_area"))
        src = {"pct": "attr" if pct is not None else None, "area": "attr" if area is not None else None}
        if pct is None and comp.get("progress"):
            ps = self.hass.states.get(comp["progress"])
            pct = job_pct(getattr(ps, "state", None))
            src["pct"] = "sensor" if pct is not None else None
        if area is None and comp.get("area"):
            area = sensor_m2(self.hass.states.get(comp["area"]))
            src["area"] = "sensor" if area is not None else None
        return {"status": status, "pct": pct, "area_m2": area, "from": src}

    async def beacon_job(self, *, stats: bool = False) -> dict:
        """The job's signals from the vacuum entity's attributes (Tasshack dreame_vacuum v2.0.3's names; another
        integration gives None where it has none). hass.states only: stats costs nothing here. With its own
        cleaning_progress a number, also "progress" (0-100); without, no such key."""
        st = await self.state()
        a = (getattr(self._st(), "attributes", None) or {})
        status = st["status"]
        raw = a.get("status")
        task = str(raw).strip().lower().replace(" ", "_")[:40] if isinstance(raw, str) and raw.strip() else None

        def num(v: Any) -> float | None:
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None

        def flag(k: str) -> bool | None:
            return a.get(k) if isinstance(a.get(k), bool) else None

        cm = str(a.get("cleaning_mode") or "").lower()
        mode = "both" if "and" in cm else "mop" if "mop" in cm else "vacuum" if "sweep" in cm else None
        then_mop = mode_kind(cm) == "then" and bool(self.prof["companions"].get("phase"))
        if then_mop:
            # Vacuumed first, mopped after: the first half is a vacuum clean like any other (2026-12-16: it was a mop job
            # from its first minute, and the owner's Kitchen got no stop in its 12 minutes of vacuuming).
            mode = phase_of(getattr(self.hass.states.get(self.prof["companions"]["phase"]), "state", None))
        t = num(a.get("cleaning_time"))
        out = {"status": status, "task": task,
               "kind": "mapping" if task == "fast_mapping" else "clean" if status == "cleaning" else "other",
               "area": num(a.get("cleaned_area")), "time": t * 60.0 if t is not None else None, "mode": mode,
               "active": flag("started"), "returning_paused": flag("returning_paused"),
               "scheduled": flag("scheduled_clean"), "battery": st["battery"],
               "on_power": flag("docked") if flag("docked") is not None else status == "docked",
               "error": st["error"] if status == "error" else None}
        pct = job_pct(a.get("cleaning_progress"))
        if pct is not None:
            out["progress"] = pct
        if then_mop:
            out["then_mop"] = True
        return out


def phase_of(word: Any) -> str | None:
    """Which half a clean that vacuums first and mops after is in, by the robot's own state word: "vacuum", "mop" (the
    pads being washed or filled for it too) or None where the word says neither (paused, returning, charging)."""
    w = str(word or "").lower()
    if "mop" in w or w in ("washing", "clean_add_water", "adding_water"):
        return "mop"
    return "vacuum" if w == "sweeping" else None


def job_pct(v: Any) -> float | None:
    """A robot's own cleaning progress: a finite number from 0 to 100 (a numeric string too, as some integrations send
    it), else None."""
    if isinstance(v, str):
        try:
            v = float(v.strip().rstrip("%"))
        except ValueError:
            return None
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or not 0 <= v <= 100:
        return None
    return float(v)


def _area(v: Any) -> float | None:
    """Cleaned area so far in m²: a finite number, 0 or more, else None."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else None


def sensor_m2(st: Any) -> float | None:
    """A cleaned-area sensor's reading in m², by its unit_of_measurement (AREA_UNITS: m², cm², ft²; Valetudo over MQTT
    sends cm²); None when it is not a number now or its unit is another."""
    unit = str((getattr(st, "attributes", None) or {}).get("unit_of_measurement") or "").strip()
    try:
        v = float(getattr(st, "state", None))
    except (TypeError, ValueError):
        return None
    return _area(v * AREA_UNITS[unit]) if unit in AREA_UNITS else None


# ── planning on PadSpan's rooms, and the rooms' witness (plan §3.7) ─────────

def _room_poly(g: dict) -> list[tuple[float, float]] | None:
    """A room's outline in world metres: its polygon, a circle as a 24-gon."""
    if g.get("type") == "circle":
        cx, cy, r = float(g["cx_m"]), float(g["cy_m"]), float(g["r_m"])
        return [(cx + r * math.cos(math.tau * k / 24), cy + r * math.sin(math.tau * k / 24)) for k in range(24)]
    pts = g.get("points_m")
    if isinstance(pts, list) and len(pts) >= 3:
        return [(float(p[0]), float(p[1])) for p in pts]
    return None


def _runs(poly: list[tuple[float, float]], ox: float, oy: float, h: int) -> list[int]:
    """The pixels whose centres are inside the polygon (even-odd, by scanline), as compressedPixels runs."""
    ps = PIXEL_CM
    cm = [((x * 100 - ox) / ps, (y * 100 - oy) / ps) for x, y in poly]        # grid units
    out: list[int] = []
    for j in range(h):
        yc = j + 0.5
        xs = sorted(x1 + (yc - y1) * (x2 - x1) / (y2 - y1)
                    for (x1, y1), (x2, y2) in zip(cm, cm[1:] + cm[:1]) if (y1 > yc) != (y2 > yc))
        for a, b in zip(xs[::2], xs[1::2]):
            i0, i1 = math.ceil(a - 0.5), math.floor(b - 0.5)
            if i1 >= i0:
                out += [i0, j, i1 - i0 + 1]
    return out


def _outline(poly: list[tuple[float, float]], ox: float, oy: float) -> set[tuple[int, int]]:
    """The polygon's edges, one pixel wide (Bresenham)."""
    pts = [(math.floor((x * 100 - ox) / PIXEL_CM), math.floor((y * 100 - oy) / PIXEL_CM)) for x, y in poly]
    out: set[tuple[int, int]] = set()
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x1 > x0 else -1), (1 if y1 > y0 else -1)
        err = dx + dy
        while True:
            out.add((x0, y0))
            if (x0, y0) == (x1, y1):
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy
    return out


def rooms_vmap(rooms_flat: dict, floor_id: str, dock_m: dict | None,
               keep_m: list[tuple[float, float, float, float]] | None = None) -> tuple[dict, tuple[float, float]]:
    """PadSpan's rooms on one floor as a robot map in Valetudo's shape, for vacuum_run.plan_spots, the one planner
    (plan §0.5), where a robot gives no wall map of its own. Returns (map, (ox, oy)): the map is in world centimetres
    less the offset, so every pixel index is 0 or more (world cm = map cm + offset).

    One segment per room (its name PadSpan's), filled at pixel centres; every room's outline drawn as a one-pixel
    wall, so spots keep WALL_CLEAR_M from a room's edges as from a wall, also where two rooms meet (the segments
    themselves are the floor plan_spots plans on); the dock as the charger, so the order runs from it. keep_m: the
    robot's own room boxes in world metres, (x0, y0, x1, y1); a room is kept when its centre is within ROOM_KEEP_M
    of one (None: every room). A floor too large for vi.MAX_MASK_PX, or with no room: VacuumImportError."""
    polys: list[tuple[str, list[tuple[float, float]]]] = []
    for name, g in (rooms_flat or {}).items():
        if not isinstance(g, dict) or str(g.get("floor_id") or "") != floor_id:   # subzones.room_at's floor rule
            continue
        try:
            poly = _room_poly(g)
        except (KeyError, TypeError, ValueError):
            continue
        if not poly or not all(math.isfinite(v) for p in poly for v in p):
            continue
        if keep_m is not None:
            cx, cy = sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
            if not any(min(b[0], b[2]) - ROOM_KEEP_M <= cx <= max(b[0], b[2]) + ROOM_KEEP_M
                       and min(b[1], b[3]) - ROOM_KEEP_M <= cy <= max(b[1], b[3]) + ROOM_KEEP_M for b in keep_m):
                continue
        polys.append((str(name), poly))
    if not polys:
        raise vi.VacuumImportError("No room of this floor to plan the robovac's spots on")
    ps = PIXEL_CM
    xs = [x * 100 for _, poly in polys for x, _y in poly]
    ys = [y * 100 for _, poly in polys for _x, y in poly]
    ox = math.floor(min(xs) / ps) * ps - MARGIN_PX * ps
    oy = math.floor(min(ys) / ps) * ps - MARGIN_PX * ps
    w = math.ceil((max(xs) - ox) / ps) + MARGIN_PX
    h = math.ceil((max(ys) - oy) / ps) + MARGIN_PX
    if w * h > vi.MAX_MASK_PX:
        raise vi.VacuumImportError("The rooms are too large to plan the robovac's spots on")
    layers: list[dict] = []
    walls: set[tuple[int, int]] = set()
    for n, (name, poly) in enumerate(polys):
        layers.append({"__class": "MapLayer", "type": "segment", "metaData": {"segmentId": str(n + 1), "name": name},
                       "compressedPixels": _runs(poly, ox, oy, h)})
        walls |= _outline(poly, ox, oy)
    wall_runs: list[int] = []
    for x, y in sorted(walls, key=lambda p: (p[1], p[0])):
        if wall_runs and wall_runs[-2] == y and wall_runs[-3] + wall_runs[-1] == x:
            wall_runs[-1] += 1
        else:
            wall_runs += [x, y, 1]
    layers.append({"__class": "MapLayer", "type": "wall", "metaData": {}, "compressedPixels": wall_runs})
    ents = []
    if isinstance(dock_m, dict) and all(isinstance(dock_m.get(k), (int, float)) for k in ("x_m", "y_m")):
        ents.append({"__class": "PointMapEntity", "type": "charger_location", "metaData": {},
                     "points": [round(dock_m["x_m"] * 100 - ox), round(dock_m["y_m"] * 100 - oy)]})
    return ({"__class": "ValetudoMap", "pixelSize": ps, "size": {"x": w * ps, "y": h * ps}, "layers": layers,
             "entities": ents}, (ox, oy))


def plan_on_rooms(lk: dict, rooms_flat: dict, room: str | None = None,
                  keep_m: list[tuple[float, float, float, float]] | None = None) -> dict[str, Any]:
    """plan_spots on PadSpan's rooms of the link's floor (rooms_vmap), each spot back in the link's units through its
    to_m turned round (vi.invert), rounded to whole units. Room names are PadSpan's."""
    inv = vi.invert(lk.get("to_m"))
    if inv is None:
        raise vi.VacuumImportError("The robovac's map link cannot be turned round to the robovac's units")
    vmap, (ox, oy) = rooms_vmap(rooms_flat, str(lk.get("floor_id") or ""), lk.get("dock"), keep_m)
    res = vr.plan_spots(vmap, room)
    spots = []
    for s in res["spots"]:
        x, y = vi._apply(inv, (s["x"] + ox) / 100, (s["y"] + oy) / 100)
        spots.append({"room": s["room"], "x": round(x), "y": round(y)})
    return {"spots": spots, "rooms": res["rooms"], "small": res["small"]}


# What a refused go-to's error says (plan §2.15): Tasshack raises HomeAssistantError(translation_key=…) from its own
# InvalidActionException (coordinator.py:567-606), but only where Home Assistant takes translation arguments; else its
# English message alone (strings.json exceptions).
GOTO_WORDS = (("coordinate_outside_map", "not inside the map"),
              ("already_at_coordinate", "already on the selected coordinate"),
              ("low_battery", "battery is too low"),
              ("unavailable_while_draining", "unavailable while draining"))


def goto_error_kind(exc: BaseException) -> str | None:
    """A refused command's key: its translation_key, else its cause's, else the key whose English words it holds;
    None when it says none of them."""
    for e in (exc, getattr(exc, "__cause__", None)):
        k = getattr(e, "translation_key", None) if e is not None else None
        if isinstance(k, str) and k:
            return k
    text = " ".join(str(e) for e in (exc, getattr(exc, "__cause__", None)) if e is not None).lower()
    return next((k for k, words in GOTO_WORDS if words in text), None)


def rooms_check(lk: dict, rooms_now: dict) -> str | None:
    """The robot's rooms as a witness that its map is still the one imported (plan §3.7): lk["robot_rooms"] holds
    their centres at import, {key: [x, y]} in robot units; rooms_now the same now. With two or more rooms in both:
    "map_changed" when the median of their centres' moves, in metres through the link's to_m, is over ROOMS_MOVED_M
    (a map made again, turned about an unchanged dock, among them), else None. Fewer: "unknown"."""
    was = lk.get("robot_rooms") if isinstance(lk, dict) and isinstance(lk.get("robot_rooms"), dict) else {}
    now = {str(k): v for k, v in (rooms_now or {}).items()}
    to_m = lk.get("to_m") if isinstance(lk, dict) else None
    moves = []
    for k, a in was.items():
        b = now.get(str(k))
        try:
            moves.append(math.dist(vi._apply(to_m, float(a[0]), float(a[1])), vi._apply(to_m, float(b[0]), float(b[1]))))
        except (TypeError, ValueError, IndexError):
            continue
    if len(moves) < 2:
        return "unknown"
    return "map_changed" if statistics.median(moves) > ROOMS_MOVED_M else None
