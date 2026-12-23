# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""
PadSpan HA — Device Trackers
==============================
Creates device_tracker.{label} entities for every labelled BLE device.
state = current room, so the tracker can be linked to a HA Person.

When not seen for longer than the configured away timeout (Settings → Tracking →
Rooms and timing → Home/Away Timeout; default 5 minutes), the state is
"not_home" explicitly. With
"Things keep their room" set to a number of hours (off by default), a device
no Home Assistant person carries (keys, a tag) keeps its last room for those
hours instead (presence_rules.is_carried).
It must be named, not left as None: HA falls through None to latitude/longitude,
which this tracker does not have, so the state came out "unknown" instead.

Entity ID example:  device_tracker.car_keys
Person link:        Settings → People → Alice → add device_tracker.alice_phone
"""
from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, DATA_SETTINGS, DATA_DEVICE_REGISTRY
from .geo_bridge import accuracy_from_confidence, metres_to_latlon
from .presence_coordinator import PresenceCoordinator
from .entity_identity import alternates_of, kept_device_info, pick_uid_key, registry_ready, uid_safe
from .entity_attributes import shown_to_everyone
from .presence_rules import device_away_timeout_s, is_away, room_or_outside
from .quiet_errors import note as _quiet_error

# HA's own constant, with a literal fallback so an import change upstream
# cannot silently turn the away state back into "unknown".
try:
    from homeassistant.const import STATE_NOT_HOME
except ImportError:  # pragma: no cover
    STATE_NOT_HOME = "not_home"

_LOGGER = logging.getLogger(__name__)

try:
    from homeassistant.components.device_tracker import SourceType, TrackerEntity
except ImportError:  # very old HA — graceful degradation
    TrackerEntity = None  # type: ignore[assignment,misc]
    SourceType = None  # type: ignore[assignment]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if TrackerEntity is None:
        _LOGGER.warning("device_tracker.TrackerEntity unavailable — skipping PadSpan trackers")
        return

    coordinator: PresenceCoordinator | None = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    if not coordinator:
        return

    created: set[str] = set()
    # label → entity instance (for key migration on MAC rotation)
    label_entity: dict[str, PadSpanDeviceTracker] = {}
    _since = time.monotonic()

    @callback
    def _check_new() -> None:
        """Create one tracker per labelled device, and keep it on its freshest key.

        A labelled device's underlying `key` can rotate (a MAC-address BLE key
        with no registered IRK, a degraded-mode IRK device) — each rotation
        would otherwise mint a brand-new tracker under the new key while the
        old one goes stale, fragmenting one physical device into several
        entities over time. `label_entity` tracks one tracker per label
        instead, and both branches below (an already-tracked key, and a newly
        seen key sharing a label already in use) retarget the existing
        entity's `_key` to whichever candidate has the lower `age_s` — the
        one actually producing fresh data right now.
        """
        if not coordinator.data:
            return
        if not registry_ready(hass, _since):
            return   # its saved ids decide the unique_ids (entity_identity)
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        _tracker_on = ((st.data or {}) if st else {}).get("ha_entity_tracker_enabled", True)
        if not _tracker_on:
            return
        new: list[PadSpanDeviceTracker] = []
        # Sort by freshness — lowest age_s first so the active key wins dedup.
        # Everything below needs a label: sorting the whole street every poll
        # was wasted work (issue #91).
        items = sorted(
            ((k, o) for k, o in coordinator.data.items()
             if isinstance(o, dict) and o.get("user_label")),
            key=lambda kv: kv[1].get("age_s") if isinstance(kv[1].get("age_s"), (int, float)) else 999999,
        )
        for key, obj in items:
            if key in created:
                # Key already tracked — but check if entity needs key refresh
                label = obj.get("user_label")
                if label and label in label_entity:
                    entity = label_entity[label]
                    age = obj.get("age_s")
                    old_obj = (coordinator.data or {}).get(entity._key, {})
                    old_age = old_obj.get("age_s")
                    # If this key is fresher than the entity's current key, migrate
                    if (isinstance(age, (int, float)) and
                        (not isinstance(old_age, (int, float)) or age < old_age) and
                        entity._key != key):
                        _LOGGER.debug(
                            "Migrating tracker '%s' from stale key %s to fresh key %s",
                            label, entity._key, key,
                        )
                        entity._key = key
                continue
            if obj.get("kind") in ("ble", "private_ble", "ibeacon") and obj.get("user_label"):
                label = obj["user_label"]
                if label in label_entity:
                    # Label already has an entity — migrate its key if this one is fresher
                    entity = label_entity[label]
                    old_obj = (coordinator.data or {}).get(entity._key, {})
                    old_age = old_obj.get("age_s")
                    age = obj.get("age_s")
                    if (isinstance(age, (int, float)) and
                        (not isinstance(old_age, (int, float)) or age < old_age)):
                        _LOGGER.debug(
                            "Migrating tracker '%s' from key %s to fresher key %s",
                            label, entity._key, key,
                        )
                        entity._key = key
                    created.add(key)
                    continue
                _same = [(k, o) for k, o in items if o.get("user_label") == label]
                _uids = [(k, _stable_uid_key(hass, k, o)) for k, o in _same]
                # Only a BLE key names a NEW tracker, as for the sensors: a
                # Bermuda entity object takes the label through its device's
                # MAC, beat the saved id alphabetically (entity: < ps_), and a
                # restart while it was gone made device_tracker.<label>_2.
                # One already registered under any of the keys keeps it.
                uid = pick_uid_key(
                    hass, "device_tracker", lambda u: [f"padspan_ha__{uid_safe(u)}__tracker"],
                    [c for c, (_k, o) in zip(_uids, _same) if o.get("kind") in ("ble", "private_ble", "ibeacon")],
                    [u for _k, u in _uids] + [a for k, o in _same for a in alternates_of(k, o)],
                    plain_first=any(o.get("ibeacon_shared") for _k, o in _same))
                entity = PadSpanDeviceTracker(coordinator, key, uid)
                new.append(entity)
                created.add(key)
                label_entity[label] = entity
        if new:
            _LOGGER.debug("Adding %d new PadSpan device tracker(s)", len(new))
            async_add_entities(new)

    _check_new()
    entry.async_on_unload(coordinator.async_add_listener(_check_new))


def _device_uid(obj: dict[str, Any]) -> str:
    # Prefer padspan_id (immutable stable identity from DeviceRegistry),
    # then canonical_id (survives MAC rotation for private_ble),
    # then volatile identifiers as last resort.
    if obj.get("padspan_id"):
        return obj["padspan_id"]
    if obj.get("canonical_id"):
        return obj["canonical_id"]
    return obj.get("address") or obj.get("entity_id") or obj.get("key", "")


def _stable_uid_key(hass: HomeAssistant, key: str, obj: dict[str, Any]) -> str:
    """Return the identity string used to build entity unique_ids.

    irk:/ibeacon:/entity: keys are already stable — keep the key-based scheme
    so entities registered under it are not orphaned.  Plain ble:/MAC keys
    rotate across restarts (labelled phones without a registered IRK,
    random-static MACs, degraded-mode IRK devices), minting _2/_3 orphan
    entities — for those, prefer the persistent padspan_id from the
    DeviceRegistry, then canonical_id, falling back to the key itself.
    """
    if key.startswith(("irk:", "ibeacon:", "entity:")):
        return key
    dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
    if dev_reg:
        # Only trust persistent registry entries — ephemeral padspan_ids are
        # regenerated every restart and would fragment unique_ids further.
        pid = obj.get("padspan_id")
        if pid and dev_reg.get(pid):
            return str(pid)
        rpid = dev_reg.resolve(key)
        if rpid and dev_reg.get(rpid):
            return str(rpid)
    if obj.get("canonical_id"):
        return str(obj["canonical_id"])
    return key


def tracker_unique_id(uid_key: str) -> str:
    """The unique_id of PadSpan's tracker for a thing, from its _stable_uid_key:
    PadSpanDeviceTracker.unique_id's, written out there too for the manual's
    reference tables (tests/test_phone_report.py holds the two equal). The
    opt-in report's phone count (phone_report.py) matches a person's trackers
    by it."""
    safe = uid_key.replace(":", "_").replace(" ", "_").replace("/", "_")
    return f"padspan_ha__{safe}__tracker"


class PadSpanDeviceTracker(CoordinatorEntity["PresenceCoordinator"], TrackerEntity):  # type: ignore[misc]
    """Device tracker whose state is the current room for a labelled BLE device."""

    _attr_has_entity_name = True
    # New with every poll (about every 5 s): live in the state, kept out of
    # Home Assistant's database. The room, home and names are recorded, and so
    # are latitude/longitude/gps_accuracy (HA's own, there only with a GPS
    # origin set): they are what draws a tracker's trail on HA's map.
    _unrecorded_attributes = frozenset({"rssi", "age_s"})

    def __init__(self, coordinator: "PresenceCoordinator", key: str, uid_key: str | None = None) -> None:
        super().__init__(coordinator)
        self._key = key
        # Snapshot label and device UID at creation time (when coordinator.data has
        # the object).  This prevents device_info from returning empty identifiers
        # if the object temporarily drops out of the coordinator result.
        obj = (coordinator.data or {}).get(key, {})
        self._init_label = str(obj.get("user_label") or obj.get("name") or key)
        self._init_uid = _device_uid(obj) or key
        # Snapshot at creation: unique_id must never follow _key migrations
        self._uid_key = uid_key or _stable_uid_key(coordinator.hass, key, obj)

    # ── internal helpers ─────────────────────────────────────────────────────

    @property
    def _obj(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._key, {})

    def _label(self) -> str:
        obj = self._obj
        return str(obj.get("user_label") or obj.get("name") or self._init_label)

    def _away_after_s(self) -> float:
        """The away timeout. With the things' time set (off by default), that
        is for a device a person carries (this tracker on their list counts);
        a thing keeps its last room for the hours set."""
        return device_away_timeout_s(self.coordinator.hass, self._obj, self.coordinator.data,
                                     getattr(self, "entity_id", None))

    def _latlon(self) -> tuple[float, float] | None:
        """The object's real-world position, if the fabric has a GPS origin
        configured (Settings) and this object has a solved x_m/y_m — gap #5,
        best-in-class roadmap. Neither is guaranteed, so this returns None
        rather than fabricating a position at the fabric's arbitrary (0, 0)
        or at null island.
        """
        settings = self.coordinator.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        data = settings.data if settings else {}
        origin_lat = data.get("fabric_origin_lat")
        origin_lon = data.get("fabric_origin_lon")
        if origin_lat is None or origin_lon is None:
            return None
        obj = self._obj
        x_m, y_m = obj.get("x_m"), obj.get("y_m")
        if not isinstance(x_m, (int, float)) or not isinstance(y_m, (int, float)):
            return None
        bearing = data.get("fabric_bearing_deg") or 0.0
        return metres_to_latlon(float(x_m), float(y_m), float(origin_lat), float(origin_lon), float(bearing))

    # ── HA entity identity ────────────────────────────────────────────────────

    @property
    def unique_id(self) -> str:
        safe = self._uid_key.replace(":", "_").replace(" ", "_").replace("/", "_")
        return f"padspan_ha__{safe}__tracker"

    # name=None with has_entity_name=True → entity IS the device's main feature.
    # entity_id becomes device_tracker.alice (just the device label, no suffix).
    _attr_name = None

    @property
    def device_info(self) -> dict[str, Any]:
        uid = _device_uid(self._obj) or self._init_uid
        identifiers, _connections = kept_device_info(getattr(self, "hass", None), "device_tracker", self.unique_id, uid)
        return {
            "identifiers": identifiers,
            "name": self._label(),
            "manufacturer": "PadSpan HA",
            "model": "BLE Presence Tracker",
        }

    # ── TrackerEntity requirements ────────────────────────────────────────────

    @property
    def source_type(self):
        if SourceType is not None:
            return SourceType.BLUETOOTH_LE
        return "bluetooth_le"

    @property
    def state(self) -> str | None:
        """Room name when seen recently, "not_home" once the timeout passes.

        This was `location_name`, which HA's TrackerEntity.state returns first.
        HA warns about overriding it and stops honouring it in 2027.7; its
        replacement (in_zones) takes only HA zones, and a room is not a zone.
        So the room is the state itself, and with no room it is HA's own
        answer, exactly what the location_name fallthrough gave.

        Returning None here does NOT mean not_home: HA falls through to
        latitude/longitude, and this tracker has neither, so the state came out
        "unknown" — a car gone for an hour read as a device HA knew nothing
        about, and no automation could act on it. The away state has to be
        named explicitly.
        """
        obj = self._obj
        if is_away(obj, self._away_after_s()):
            return STATE_NOT_HOME
        return room_or_outside(obj) or super().state

    @property
    def latitude(self) -> float | None:
        pos = self._latlon()
        return pos[0] if pos else None

    @property
    def longitude(self) -> float | None:
        pos = self._latlon()
        return pos[1] if pos else None

    @property
    def location_accuracy(self) -> int:
        pos = self._latlon()
        if not pos:
            return 0
        return round(accuracy_from_confidence(self._obj.get("knn_confidence") or self._obj.get("room_confidence")))

    @property
    def available(self) -> bool:
        # Always available while the coordinator is healthy — "not_home" is a
        # valid persistent state, not an error condition.
        return bool(self.coordinator.last_update_success and self.coordinator.data is not None)

    # With Enhanced security on (entity_attributes.py): no address, PadSpan ID or signal. Home Assistant's own
    # position attributes (latitude, longitude, gps_accuracy) are where it is, and stay.
    @property
    @shown_to_everyone("age_s", "user_label", "home", "last_room", "guest_session", "guest_name", "guest_since",
                       "guest_until", "guest_off_limits", "guest_in_off_limits")
    def extra_state_attributes(self) -> dict[str, Any]:
        obj = self._obj
        age = obj.get("age_s")
        home = not (isinstance(age, (int, float)) and age > self._away_after_s())
        return {
            "address": obj.get("address"),
            "padspan_id": obj.get("padspan_id"),
            "rssi": obj.get("rssi") if home else None,
            "age_s": round(age, 1) if isinstance(age, (int, float)) else None,
            "user_label": obj.get("user_label"),
            "home": home,
            # Where it was last placed: still there once it reads not_home.
            "last_room": obj.get("room") or None,
            # A guest tag lent right now: the stay (guest_tags.py).
            **_guest_attrs(self.coordinator.hass, obj),
        }



def _guest_attrs(hass, obj):
    try:
        from .guest_tags import tracker_attributes  # noqa: PLC0415
        return tracker_attributes(hass, obj)
    except Exception:  # noqa: BLE001
        _quiet_error("device_tracker:guest_attrs")
        return {}
