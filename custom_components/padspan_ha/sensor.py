# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""
PadSpan HA — Presence Sensors
================================
Creates sensor entities for every BLE device the user has labelled:

  sensor.{label}_area          — current room name ("unknown" / "not_home")
  sensor.{label}_distance      — distance to the nearest scanner (metres)
  sensor.{label}_distance_{scanner} — distance to each individual scanner (metres)

The per-scanner distance sensors are created dynamically: a new entity is
registered the first time a scanner reports an advertisement from the device.
State returns None (unavailable) while the device is away.

Entity ID examples:
  sensor.car_keys_area
  sensor.car_keys_distance
  sensor.car_keys_distance_kitchen_proxy
Automation example:
  trigger when sensor.wallet_distance_bedroom_proxy < 1.5
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers import device_registry as dr

from .const import (
    DOMAIN,
    DATA_SETTINGS,
)
from .presence_coordinator import PresenceCoordinator
from .presence_rules import away_timeout_s, calc_distance as _calc_distance, device_away_timeout_s, room_or_outside
from .entity_identity import (NamedHere, alternates_of, ha_device_name, kept_device_info, pick_uid_key, registry_ready,
                              stable_uid_key, uid_safe)
from .entity_attributes import shown_to_everyone
from .ws_common import entities_hidden
from .subzones import SubzoneEntityMixin, async_setup_entities as _subzone_entities
from .quiet_errors import note as _quiet_error

# A PadSpan device names its Bluetooth address as a device connection. Before
# Home Assistant 2026.8 the device registry matched connections across ALL
# integrations, so a labelled device and, say, Bermuda's device for the same
# address became ONE device, and PadSpan's name, manufacturer and model
# overwrote the other integration's. From 2026.8 the registry keeps each
# integration's devices apart, and the connection stays as it always was.
# Before it, PadSpan leaves the connection out. If the version can't be read,
# nothing changes.
try:
    from homeassistant.const import MAJOR_VERSION as _HA_MAJOR, MINOR_VERSION as _HA_MINOR
    _HA_KEEPS_BT_APART = (int(_HA_MAJOR), int(_HA_MINOR)) >= (2026, 8)
except Exception:  # noqa: BLE001
    _quiet_error("sensor:ha_version")
    _HA_KEEPS_BT_APART = True


def _bt_connections(address: Any) -> set:
    """This device's Bluetooth connection, unless HA would merge it into another integration's."""
    if not address or not _HA_KEEPS_BT_APART:
        return set()
    return {(dr.CONNECTION_BLUETOOTH, address)}

_LOGGER = logging.getLogger(__name__)

# The away rule lives in presence_rules; this alias keeps existing call sites
# reading naturally while there is exactly one implementation.
_away_timeout_s = away_timeout_s


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: PresenceCoordinator | None = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    if not coordinator:
        return

    created: set[str] = set()
    # label → list of sensor entities (for key migration on MAC rotation)
    label_sensors: dict[str, list[SensorEntity]] = {}
    created_scanner: set[tuple[str, str]] = set()
    # label → list of scanner sensor entities
    label_scanner_sensors: dict[tuple[str, str], PadSpanScannerDistanceSensor] = {}

    # Creates entities for newly-seen labelled devices, and MIGRATES existing
    # entities to a fresher coordinator key when one shows up for the same
    # label — never creates a second entity for the same label. This is the
    # fix for two related historical bugs: rotating-MAC devices (unlabelled
    # IRK, random-static MACs) used to mint a brand-new sensor.*_2 entity
    # every time the MAC rotated, and remove/re-add of a labelled device
    # without a full factory reset could duplicate entities too. Migration
    # always prefers the coordinator entry with the lowest age_s (freshest
    # data), on the theory that whichever key is currently reporting live
    # data is the one still attached to the real device.
    @callback
    def _check_new() -> None:
        if not coordinator.data:
            return
        if not registry_ready(hass):
            return   # its saved ids decide the unique_ids (entity_identity)
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        _sd = (st.data or {}) if st else {}
        _area_on = _sd.get("ha_entity_area_enabled", True)
        _dist_on = _sd.get("ha_entity_distance_enabled", True)
        _scan_on = _sd.get("ha_entity_scanner_distance_enabled", True)
        new: list[SensorEntity] = []
        # Sort by freshness — lowest age_s first so the active key wins dedup.
        # Only labelled objects can have entities: sorting the whole street
        # every poll was wasted work (issue #91).
        items = sorted(
            ((k, o) for k, o in coordinator.data.items() if _should_track(o)),
            key=lambda kv: kv[1].get("age_s") if isinstance(kv[1].get("age_s"), (int, float)) else 999999,
        )
        by_label: dict[str, list[tuple[str, str]]] = {}
        alt_label: dict[str, list[str]] = {}
        told_apart = {o["user_label"] for _k, o in items if o.get("ibeacon_shared")}
        for key, obj in items:
            by_label.setdefault(obj["user_label"], []).append((key, stable_uid_key(hass, key, obj)))
            alt_label.setdefault(obj["user_label"], []).extend(alternates_of(hass, key, obj))

        def _fresher(key: str, obj: dict[str, Any], cur_key: str) -> bool:
            if key == cur_key:
                return False
            age = obj.get("age_s")
            old_age = (coordinator.data or {}).get(cur_key, {}).get("age_s")
            return isinstance(age, (int, float)) and (not isinstance(old_age, (int, float)) or age < old_age)

        for key, obj in items:
            if not _should_track(obj):
                continue
            label = obj["user_label"]
            if label in label_sensors:
                # Every poll, not only when a new key appears: once both keys
                # of a label were known, a sensor stayed on the one that went
                # quiet (not_home) while the tracker followed the live one.
                existing = label_sensors[label]
                if existing and _fresher(key, obj, existing[0]._key):
                    for ent in existing:
                        _LOGGER.debug(
                            "Migrating sensor '%s' from key %s to fresher key %s",
                            label, ent._key, key,
                        )
                        ent._key = key
            elif key not in created:
                uid = pick_uid_key(hass, "sensor", lambda u: [f"padspan_ha__{uid_safe(u)}__area",
                                                              f"padspan_ha__{uid_safe(u)}__distance"],
                                   by_label[label], alt_label.get(label), plain_first=label in told_apart)
                sensors: list[SensorEntity] = []
                if _area_on:
                    s = PadSpanAreaSensor(coordinator, key, uid)
                    new.append(s)
                    sensors.append(s)
                if _dist_on:
                    s = PadSpanDistanceSensor(coordinator, key, uid)
                    new.append(s)
                    sensors.append(s)
                label_sensors[label] = sensors
            created.add(key)
            # Per-scanner distance sensors — one per device × scanner pair
            if _scan_on:
                for source in (obj.get("_source_rssi") or {}).keys():
                    pair = (key, source)
                    label_pair = (label, source)
                    if label_pair in label_scanner_sensors:
                        existing_s = label_scanner_sensors[label_pair]
                        if _fresher(key, obj, existing_s._key):
                            existing_s._key = key
                    elif pair not in created_scanner:
                        # One already registered keeps its name (an older
                        # version named a scanner sensor after the key it
                        # was first heard on); a new one takes the label's
                        # area/distance identity, so all sit on one device.
                        _lbl = label_sensors.get(label)
                        uid = pick_uid_key(
                            hass, "sensor", lambda u: [f"padspan_ha__{uid_safe(u)}__dist__{uid_safe(source)}"],
                            by_label[label], alt_label.get(label),
                            fallback=_lbl[0]._uid_key if _lbl else None, plain_first=label in told_apart)
                        s = PadSpanScannerDistanceSensor(coordinator, key, source, uid)
                        new.append(s)
                        label_scanner_sensors[label_pair] = s
                    created_scanner.add(pair)
        if new:
            _LOGGER.debug("Adding %d new PadSpan sensor(s)", len(new))
            async_add_entities(new)

    _check_new()
    entry.async_on_unload(coordinator.async_add_listener(_check_new))

    # ── Occupancy sensors (off by default, enabled in Settings) ──────────
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    _occ_on = ((st.data or {}) if st else {}).get("ha_entity_occupancy_enabled", False)
    if _occ_on:
        from .websocket import compute_occupancy_estimate
        occ_coord = PadSpanOccupancyCoordinator(hass, compute_occupancy_estimate)
        await occ_coord.async_config_entry_first_refresh()
        async_add_entities([PadSpanOccupancySensor(occ_coord)])

    # ── Sub-zones: who is in each (subzones.py; none unless switched on and added) ──
    await _subzone_entities(hass, entry, async_add_entities, PadSpanSubzoneWhoSensor)


def _should_track(obj: dict[str, Any]) -> bool:
    """Only create entities for BLE objects the user has explicitly labelled."""
    return obj.get("kind") in ("ble", "private_ble", "ibeacon") and bool(obj.get("user_label"))


class PadSpanAreaSensor(NamedHere, CoordinatorEntity[PresenceCoordinator], SensorEntity):
    """Reports the current room for a labelled BLE device."""

    _attr_icon = "mdi:map-marker"
    _attr_has_entity_name = True
    # New with every poll (about every 5 s): live in the state, kept out of
    # Home Assistant's database. The room, home and names are recorded.
    _unrecorded_attributes = frozenset({
        "rssi", "age_s", "sources", "room_confidence", "rssi_margin_confidence",
        "room_unsure", "room_reason", "floor_unsure", "floor_unsure_or",
    })

    def __init__(self, coordinator: PresenceCoordinator, key: str, uid_key: str | None = None) -> None:
        super().__init__(coordinator)
        self._key = key
        obj = (coordinator.data or {}).get(key, {})
        self._init_label = str(obj.get("user_label") or obj.get("name") or key)
        # Its device's id (entity_identity.stable_uid_key). Both snapshots at creation: never follow _key migrations
        self._init_uid = stable_uid_key(coordinator.hass, key, obj)
        self._uid_key = uid_key or self._init_uid

    # ── internal helpers ─────────────────────────────────────────────────────

    @property
    def _obj(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._key, {})

    def _label(self) -> str:
        obj = self._obj
        return str(obj.get("user_label") or obj.get("name") or self._init_label)

    def _away_after_s(self) -> float:
        """The away timeout. With the things' time set (off by default), that
        is for a device someone is with; a thing (nobody is with it,
        presence_rules.body_of) keeps its last room for the hours set."""
        return device_away_timeout_s(self.coordinator.hass, self._obj, self.coordinator.data)

    # ── HA entity identity ────────────────────────────────────────────────────

    @property
    def unique_id(self) -> str:
        safe = self._uid_key.replace(":", "_").replace(" ", "_").replace("/", "_")
        return f"padspan_ha__{safe}__area"

    @property
    def name(self) -> str:
        # With has_entity_name=True this renders as "{device name} Area"
        return "Area"

    @property
    def device_info(self) -> dict[str, Any]:
        uid = self._init_uid
        address = self._obj.get("address")
        model_id = self._obj.get("kind")
        serial_number = self._obj.get("padspan_id")
        identifiers, connections = kept_device_info(getattr(self, "hass", None), "sensor", self.unique_id, uid, _bt_connections(address))
        return {
            "identifiers": identifiers,
            # Everyone signed in reads it: a new device is never named by a phone's key (entity_identity).
            "name": ha_device_name(getattr(self, "hass", None), self._key, self._label(), identifiers),
            "manufacturer": "PadSpan HA",
            "model": "BLE Presence Tracker",
            "model_id": model_id,
            "serial_number": serial_number,
            "connections": connections,
        }

    # ── state ─────────────────────────────────────────────────────────────────

    @property
    def native_value(self) -> str:
        obj = self._obj
        age = obj.get("age_s")
        if isinstance(age, (int, float)) and age > self._away_after_s():
            return "not_home"
        return room_or_outside(obj) or "unknown"

    @property
    def available(self) -> bool:
        # Entity stays available as long as the coordinator is healthy.
        # "not_home" is a valid state — going unavailable would break automations.
        return bool(self.coordinator.last_update_success and self.coordinator.data is not None)

    # With Enhanced security on (entity_attributes.py): no address, PadSpan ID, iBeacon id, signal or receivers;
    # of room_reason, its vote and which step chose the room, not that step's readings. Floor unsure and the rooms it
    # may be in instead pass: floors and rooms, as the room itself does.
    @property
    @shown_to_everyone("kind", "age_s", "home", "last_room", "room_confidence", "rssi_margin_confidence",
                       "room_unsure", "num_addresses", "floor_unsure", "floor_unsure_or.floor_id", "floor_unsure_or.room",
                       "room_reason.votes_won", "room_reason.votes_needed", "room_reason.vote_window",
                       "room_reason.gate_active", "room_reason.current_room_bias", "room_reason.source",
                       "room_reason.room_held")
    def extra_state_attributes(self) -> dict[str, Any]:
        obj = self._obj
        age = obj.get("age_s")
        timeout = self._away_after_s()
        home = not (isinstance(age, (int, float)) and age > timeout)
        attrs: dict[str, Any] = {
            "kind": obj.get("kind"),
            "address": obj.get("address"),
            "padspan_id": obj.get("padspan_id"),
            "rssi": obj.get("rssi") if home else None,
            "age_s": round(age, 1) if isinstance(age, (int, float)) else None,
            "sources": obj.get("sources") if home else None,
            "home": home,
            # Where it was last placed: still there once it reads not_home.
            "last_room": obj.get("room") or None,
            "room_confidence": obj.get("room_confidence"),
            "rssi_margin_confidence": obj.get("rssi_margin_confidence"),
        }
        # Unsure (positioning_unsure, OFF by default): the room is the one it
        # had, kept on thin evidence. Absent when off or sure.
        if obj.get("room_unsure"):
            attrs["room_unsure"] = obj["room_unsure"]
        # Floor unsure (presence_coordinator._placed, the panel's "Floor unsure"): the room is the same; floor_unsure_or
        # names the rooms right above or below it that the signal map never measured, where it may be as well.
        if obj.get("floor_split") is True:
            attrs["floor_unsure"] = True
            if obj.get("floor_or"):
                attrs["floor_unsure_or"] = [dict(a) for a in obj["floor_or"]]
        if obj.get("ibeacon_uuid"):
            attrs["ibeacon_uuid"] = obj["ibeacon_uuid"]
            attrs["ibeacon_major"] = obj.get("ibeacon_major")
            attrs["ibeacon_minor"] = obj.get("ibeacon_minor")
        all_addrs = obj.get("all_addresses") or []
        if all_addrs:
            attrs["num_addresses"] = len(all_addrs)
            # Cap the list persisted to the recorder — high-rotation devices (iPhone IRK)
            # can accumulate hundreds of MACs and exceed the 16384-byte attribute limit.
            attrs["all_addresses"] = all_addrs[:5]
        # "Why this room" (room_reason_attribute, OFF by default): what the
        # last poll already decided, in one attribute. Absent when off, so
        # the entity is unchanged for anyone who does not turn it on.
        st = self.coordinator.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        st_data = (st.data if st else {}) or {}
        if st_data.get("room_reason_attribute"):
            attrs["room_reason"] = self._room_reason(obj, st_data)
        return attrs

    def _room_reason(self, obj: dict[str, Any], st_data: dict[str, Any]) -> dict[str, Any]:
        coord = self.coordinator
        reason: dict[str, Any] = {}
        try:
            if hasattr(coord, "room_reason"):
                reason.update(coord.room_reason(self._key))
        except Exception:
            _quiet_error("sensor:room_reason")
            _LOGGER.debug("room_reason failed for %s", self._key, exc_info=True)
        scores = obj.get("room_scores")
        if isinstance(scores, dict) and scores:
            reason["top_room_scores"] = {
                r: v for r, v in sorted(scores.items(), key=lambda kv: -float(kv[1] or 0))[:3]
            }
        held = False
        try:
            hold_s = float(st_data.get("hold_last_room_s") or 0.0)
            if hold_s > 0 and not obj.get("room") and hasattr(coord, "held_room"):
                held = bool(coord.held_room(self._key, hold_s))
        except Exception:
            _quiet_error("sensor:room_reason_hold")
            held = False
        reason["room_held"] = held
        return reason


class PadSpanDistanceSensor(NamedHere, CoordinatorEntity[PresenceCoordinator], SensorEntity):
    """Reports the estimated distance (metres) to the nearest scanner for a labelled BLE device."""

    _attr_icon = "mdi:ruler"
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "m"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    # New with every poll: live in the state, kept out of the database.
    _unrecorded_attributes = frozenset({"rssi", "age_s"})

    def __init__(self, coordinator: PresenceCoordinator, key: str, uid_key: str | None = None) -> None:
        super().__init__(coordinator)
        self._key = key
        obj = (coordinator.data or {}).get(key, {})
        self._init_label = str(obj.get("user_label") or obj.get("name") or key)
        # Its device's id (entity_identity.stable_uid_key). Both snapshots at creation: never follow _key migrations
        self._init_uid = stable_uid_key(coordinator.hass, key, obj)
        self._uid_key = uid_key or self._init_uid

    @property
    def _obj(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._key, {})

    def _label(self) -> str:
        obj = self._obj
        return str(obj.get("user_label") or obj.get("name") or self._init_label)

    @property
    def unique_id(self) -> str:
        safe = self._uid_key.replace(":", "_").replace(" ", "_").replace("/", "_")
        return f"padspan_ha__{safe}__distance"

    @property
    def name(self) -> str:
        return "Distance"

    @property
    def device_info(self) -> dict[str, Any]:
        uid = self._init_uid
        address = self._obj.get("address")
        model_id = self._obj.get("kind")
        serial_number = self._obj.get("padspan_id")
        identifiers, connections = kept_device_info(getattr(self, "hass", None), "sensor", self.unique_id, uid, _bt_connections(address))
        return {
            "identifiers": identifiers,
            # Everyone signed in reads it: a new device is never named by a phone's key (entity_identity).
            "name": ha_device_name(getattr(self, "hass", None), self._key, self._label(), identifiers),
            "manufacturer": "PadSpan HA",
            "model": "BLE Presence Tracker",
            "model_id": model_id,
            "serial_number": serial_number,
            "connections": connections,
        }

    @property
    def native_value(self) -> float | None:
        obj = self._obj
        rssi = obj.get("rssi")
        age = obj.get("age_s")
        if rssi is None:
            return None
        if isinstance(age, (int, float)) and age > _away_timeout_s(self.coordinator.hass):
            return None
        return _calc_distance(float(rssi), obj, self.coordinator.hass)

    @property
    def available(self) -> bool:
        return bool(self.coordinator.last_update_success and self.coordinator.data is not None)

    @property
    @shown_to_everyone("age_s", "room")     # Enhanced security on: no signal, no transmit power
    def extra_state_attributes(self) -> dict[str, Any]:
        obj = self._obj
        age = obj.get("age_s")
        return {
            "rssi": obj.get("rssi"),
            "tx_power": obj.get("tx_power"),
            "age_s": round(age, 1) if isinstance(age, (int, float)) else None,
            "room": obj.get("room"),
        }


class PadSpanScannerDistanceSensor(NamedHere, CoordinatorEntity[PresenceCoordinator], SensorEntity):
    """Reports the estimated distance (metres) from one specific scanner to a labelled BLE device.

    One entity is created per device × scanner pair the first time a scanner reports
    an advertisement from the device.  State returns None while the device is away or
    the scanner has not heard from it recently.

    Automation example:
        trigger when sensor.my_tag_distance_bedroom_proxy < 1.5
    """

    _attr_icon = "mdi:bluetooth-audio"
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "m"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    # New with every poll: live in the state, kept out of the database (rssi_age_s: a held reading's age,
    # only with positioning_held_readings on).
    _unrecorded_attributes = frozenset({"rssi", "age_s", "rssi_age_s"})

    def __init__(self, coordinator: PresenceCoordinator, key: str, source: str, uid_key: str | None = None) -> None:
        super().__init__(coordinator)
        self._key = key
        self._source = source
        obj = (coordinator.data or {}).get(key, {})
        self._init_label = str(obj.get("user_label") or obj.get("name") or key)
        # Its device's id (entity_identity.stable_uid_key). Both snapshots at creation: never follow _key migrations
        self._init_uid = stable_uid_key(coordinator.hass, key, obj)
        self._uid_key = uid_key or self._init_uid

    @property
    def _obj(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._key, {})

    def _label(self) -> str:
        obj = self._obj
        return str(obj.get("user_label") or obj.get("name") or self._init_label)

    @property
    def unique_id(self) -> str:
        safe_key = self._uid_key.replace(":", "_").replace(" ", "_").replace("/", "_")
        safe_src = self._source.replace(":", "_").replace(" ", "_").replace("/", "_")
        return f"padspan_ha__{safe_key}__dist__{safe_src}"

    @property
    def name(self) -> str:
        return f"Distance {self._source}"

    @property
    def device_info(self) -> dict[str, Any]:
        uid = self._init_uid
        address = self._obj.get("address")
        model_id = self._obj.get("kind")
        serial_number = self._obj.get("padspan_id")
        identifiers, connections = kept_device_info(getattr(self, "hass", None), "sensor", self.unique_id, uid, _bt_connections(address))
        return {
            "identifiers": identifiers,
            # Everyone signed in reads it: a new device is never named by a phone's key (entity_identity).
            "name": ha_device_name(getattr(self, "hass", None), self._key, self._label(), identifiers),
            "manufacturer": "PadSpan HA",
            "model": "BLE Presence Tracker",
            "model_id": model_id,
            "serial_number": serial_number,
            "connections": connections,
        }

    @property
    def native_value(self) -> float | None:
        obj = self._obj
        age = obj.get("age_s")
        if isinstance(age, (int, float)) and age > _away_timeout_s(self.coordinator.hass):
            return None
        rssi = (obj.get("_source_rssi") or {}).get(self._source)
        if rssi is None:
            return None
        return _calc_distance(float(rssi), obj, self.coordinator.hass)

    @property
    def available(self) -> bool:
        # With Enhanced security on and chosen (entities_hidden), unavailable: its state is one receiver's reading
        # turned into metres, so the signal can be worked back out of it (the owner, 2026-12-22). The press or the
        # one question's "Keep it on" shows it at once (rewrite_all).
        return bool(self.coordinator.last_update_success and self.coordinator.data is not None
                    and not entities_hidden(self.coordinator.hass))

    @property
    @shown_to_everyone("age_s", "room")     # Enhanced security on: no signal, nor the receiver (often its address)
    def extra_state_attributes(self) -> dict[str, Any]:
        obj = self._obj
        rssi = (obj.get("_source_rssi") or {}).get(self._source)
        age = obj.get("age_s")
        held = (obj.get("_source_rssi_age_s") or {}).get(self._source)     # positioning_held_readings: a held reading's
        return {                                                            # age, so it never looks heard now
            "scanner": self._source,
            "rssi": round(rssi, 1) if rssi is not None else None,
            "age_s": round(age, 1) if isinstance(age, (int, float)) else None,
            "room": obj.get("room"),
            **({"rssi_age_s": round(held, 1)} if isinstance(held, (int, float)) else {}),
        }


# ══════════════════════════════════════════════════════════════════════════════
# Occupancy Estimation Sensors
# ══════════════════════════════════════════════════════════════════════════════

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator


class PadSpanOccupancyCoordinator(DataUpdateCoordinator):
    """Polls the occupancy estimator on a 30s interval."""

    def __init__(self, hass: HomeAssistant, compute_fn) -> None:
        super().__init__(
            hass, _LOGGER,
            name="PadSpan Occupancy",
            update_interval=timedelta(seconds=30),
        )
        self._compute = compute_fn

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._compute(self.hass)
        except Exception as err:
            _LOGGER.warning("Occupancy estimate failed: %s", err)
            return self.data or {}


class PadSpanOccupancySensor(CoordinatorEntity["PadSpanOccupancyCoordinator"], SensorEntity):
    """Building-level occupancy estimate sensor."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    # Each 30 s estimate's evidence (phones and motion per room, how sure):
    # live in the state, kept out of the database. Counts and people recorded.
    _unrecorded_attributes = frozenset({"confidence", "rooms"})

    def __init__(self, coordinator: PadSpanOccupancyCoordinator) -> None:
        super().__init__(coordinator)

    @property
    def unique_id(self) -> str:
        return "padspan_ha__occupancy_estimate"

    @property
    def name(self) -> str:
        return "Occupancy"

    @property
    def icon(self) -> str:
        return "mdi:account-group"

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, "padspan_occupancy")},
            "name": "PadSpan Occupancy",
            "manufacturer": "PadSpan HA",
            "model": "Occupancy Estimator",
        }

    @property
    def native_value(self) -> int | None:
        d = self.coordinator.data
        if not d:
            return None
        return d.get("total_estimate")

    @property
    def native_unit_of_measurement(self) -> str:
        return "people"

    @property
    @shown_to_everyone("minimum", "maximum", "confidence", "known", "unknown",
                       "people.name", "people.room", "people.kind",
                       "rooms.*.people", "rooms.*.phones", "rooms.*.occupancy", "rooms.*.motion")
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data or {}
        # Rooms carry evidence, not a second headcount: who is placed there,
        # how many unclaimed phones, whether a sensor says someone.
        room_summary = {
            r["room"]: {"people": r.get("people"), "phones": r.get("phones"),
                        "occupancy": r.get("occupancy"), "motion": r.get("motion")}
            for r in (d.get("rooms") or [])
        }
        return {
            "minimum": d.get("total_low"),
            "maximum": d.get("total_high"),
            "confidence": d.get("confidence"),
            "known": d.get("known"),
            "unknown": d.get("unknown"),
            "people": [{"name": p.get("name"), "room": p.get("room"), "kind": p.get("kind")}
                       for p in (d.get("people") or [])],
            "rooms": room_summary,
        }


class PadSpanSubzoneWhoSensor(SubzoneEntityMixin, CoordinatorEntity, SensorEntity):
    """Who is in a sub-zone: their labels, comma-separated, or "none"."""

    _attr_icon = "mdi:account-box-outline"
    _suffix = "who"

    def __init__(self, coordinator, zid: str) -> None:
        super().__init__(coordinator)
        self._setup(zid)

    @property
    def name(self) -> str:
        return "Who"

    @property
    def native_value(self) -> str:
        return (", ".join(self._people) or "none")[:255]
