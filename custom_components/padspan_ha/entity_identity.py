# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Which key a label's HA entities are named after.

One label can sit on two keys: the phone wizard puts the phone's name on its
iBeacon key and its IRK, and naming a device copies the label onto several
keys. The entity's unique_id came from whichever key happened to poll first,
so a restart where the other key was fresher created a second set of
entities (device_tracker.phone_2) and left the first unavailable.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from .const import DATA_DEVICE_REGISTRY, DOMAIN
from .quiet_errors import note as _quiet_error

# Kinds whose key is already a stable identity, most stable first.
_PREFERRED = ("irk:", "ibeacon:")
# How long entity creation waits for PadSpan's device list to load: before
# it loads, a plain-address device is named after its address instead of its
# saved id, and that unique_id sticks.
REGISTRY_WAIT_S = 60.0


def kept_device_info(hass: Any, platform: str, unique_id: str, uid: str,
                     connections: set | None = None) -> tuple[set, set]:
    """(identifiers, connections) for an entity's device_info.

    HA reads device_info when it adds an entity, finds the device by identifier
    or connection, and adds what it was sent. So an object's new id joined the
    entity's device for good (one device has 1,332), and with no connection to
    find it by made a second device and moved the entity there. An entity
    already on a device stays on it, under an id that device already holds.
    Its connections stay out then too: another device may hold them, and from
    HA 2026.8 that refuses the add.
    """
    fresh = ({(DOMAIN, uid)}, set(connections or ()))
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        reg = er.async_get(hass)
        entity_id = reg.async_get_entity_id(platform, DOMAIN, unique_id)
        entry = reg.async_get(entity_id) if entity_id else None
        device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
        held = sorted(i for i in (device.identifiers if device else ()) if i[0] == DOMAIN)
        if not held or (DOMAIN, uid) in held:
            return fresh
        return {held[0]}, set()
    except Exception:  # noqa: BLE001 - no registry answer: as it always was
        _quiet_error("entity_identity:kept_device_info")
        return fresh


def uid_safe(text: str) -> str:
    return text.replace(":", "_").replace(" ", "_").replace("/", "_")


def alternates_of(key: str, obj: dict[str, Any]) -> list[str]:
    """The other names an older version may have given this key's entities. A
    beacon told apart from others with its iBeacon id had them under its saved
    id (named by its address) or, for the one that took the name, under the
    id it shares (shared_beacons.carry_marks)."""
    own = (obj.get("padspan_id"), obj.get("was_key")) if obj.get("ibeacon_shared") else ()
    return [str(u) for u in (key, obj.get("canonical_id"), *own) if u]


def registry_ready(hass: Any, since_mono: float) -> bool:
    return (DATA_DEVICE_REGISTRY in hass.data.get(DOMAIN, {})
            or time.monotonic() - since_mono > REGISTRY_WAIT_S)


def pick_uid_key(hass: Any, platform: str, unique_ids: Callable[[str], list[str]],
                 candidates: list[tuple[str, str]], alternates: list[str] | None = None,
                 fallback: str | None = None, plain_first: bool = False) -> str:
    """The uid key for a label's new entity, from its (key, uid_key) pairs.

    An entity already registered under one of them - or under one of the
    `alternates` (the raw key or canonical id an older version named it
    after, e.g. before the device list loaded) - keeps it, so nothing
    existing is renamed. Otherwise `fallback` if given (the label's other
    entities' uid), else a fixed order (IRK, then iBeacon, then the rest
    alphabetically), not whichever key polled first.

    `plain_first`: the label is on a beacon told apart from others with its id
    (shared_beacons.py). Shown merged and apart in turn, it may have got a
    second set of entities; of several, the shortest entity id is kept, the
    one without a number at its end.
    """
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        reg = er.async_get(hass)
        tried: set[str] = set()
        found: list[tuple[int, str]] = []
        for uid in [u for _k, u in candidates] + list(alternates or []):
            if not uid or uid in tried:
                continue
            tried.add(uid)
            for unique_id in unique_ids(uid):
                entity_id = reg.async_get_entity_id(platform, DOMAIN, unique_id)
                if entity_id:
                    if not plain_first:
                        return uid
                    found.append((len(entity_id), uid))
                    break
        if found:
            return min(found, key=lambda f: f[0])[1]
    except Exception:  # noqa: BLE001 - no registry answer: the fixed order decides
        _quiet_error("entity_identity:pick_uid_key")
        pass
    if fallback:
        return fallback

    def _rank(c: tuple[str, str]) -> tuple[int, str]:
        key = c[0]
        pos = next((i for i, p in enumerate(_PREFERRED) if key.startswith(p)), len(_PREFERRED))
        return pos, c[1]

    return min(candidates, key=_rank)[1]
