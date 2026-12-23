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

Whichever key it is, the entities are named after the thing's PadSpan ID
(stable_uid_key), never after the key: Home Assistant shows every unique_id
and device identifier to everyone signed in, and a key can be a phone's IRK.
An older version named them after the key; move_to_padspan_ids renames those
as the device list loads.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable

from .const import DATA_DEVICE_REGISTRY, DOMAIN
from .device_registry import key_padspan_id
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

# Kinds whose key is already a stable identity, most stable first.
_PREFERRED = ("irk:", "ibeacon:")
# A label's entities' unique_ids: padspan_ha__<its id, uid_safe>__<the entity's kind>.
_LABEL_UID = re.compile(r"padspan_ha__(.+?)__(area|distance|tracker|dist__.+)")
# A key as uid_safe spells it, for the kinds whose key can be read back from that: an IRK, an iBeacon
# (uuid:major:minor), an address with or without its "ble:". An entity's key cannot (its id has "_" of its own).
_SPELT_KEY = re.compile(r"(?i)(irk|ibeacon|ble)_(.+)|[0-9a-f]{2}(?:_[0-9a-f]{2}){5}")
# A key as a device identifier holds it (an older version's, sensor.py device_info).
_KEY = re.compile(r"(?i)(?:irk|ibeacon|ble|entity):.+|[0-9a-f]{2}(?::[0-9a-f]{2}){5}")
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


def stable_uid_key(hass: Any, key: str, obj: dict[str, Any]) -> str:
    """The id a label's entities and their device are named after: the thing's saved PadSpan ID. One not saved yet
    (named by the Companion app's steps, say, which the next start saves) has the ID worked out from its key, from its
    canonical id for a rotating address (device_registry.key_padspan_id), the same at every start. Never the key
    itself (see the top); the next start renames one named after a worked-out ID once it is saved."""
    dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
    if dev_reg:
        # The obj's padspan_id may be an unsaved one, from an address it rotates away from: only a saved one names.
        for pid in (obj.get("padspan_id"), dev_reg.resolve(key)):
            if pid and dev_reg.get(pid):
                return str(pid)
    return key_padspan_id(str(obj.get("canonical_id") or key))


def _saved_spellings(dev_reg: Any) -> dict[str, str]:
    """{spelling: saved PadSpan ID} for every key the device list holds, as an entity's unique_id spells it
    (uid_safe) and as a device identifier holds it, and for the ID worked out from it (what an unsaved thing's
    entities were named after); a saved ID is itself. Each also in lower case, where only one device spells it so."""
    exact: dict[str, str] = {}
    lower: dict[str, str] = {}
    for key in dev_reg.index_keys():
        pid = dev_reg.resolve(key)
        if pid and dev_reg.get(pid):
            for spelt in (uid_safe(key), key, key_padspan_id(key)):
                exact[spelt] = pid
                lower[spelt.lower()] = pid if lower.get(spelt.lower(), pid) == pid else ""   # "": two devices
    for pid in dev_reg.all_devices():
        exact[str(pid)] = str(pid)
    return {**{k: v for k, v in lower.items() if v}, **exact}


def _padspan_id_for(dev_reg: Any, saved: dict[str, str], spelt: str, key: str | None = None) -> str | None:
    """The PadSpan ID an entity whose unique_id spelt `spelt` (or a device holding the identifier `key`) goes by
    now: its key's saved one, found as stable_uid_key finds it (dev_reg.resolve: the snapshot names the entity after
    that one, never after another device that spells the key in another case); else a saved one spelt so (an entity's
    key, a worked-out ID); else, for a thing PadSpan no longer saves, the one worked out from its key. None when no
    key can be read back from it and no saved device has it."""
    if key is None:
        m = _SPELT_KEY.fullmatch(spelt)
        key = (f"{m[1]}:{m[2].replace('_', ':')}" if m[1] else spelt.replace("_", ":")) if m else None
    pid = dev_reg.resolve(key) if key else None
    if pid and dev_reg.get(pid):
        return str(pid)
    return saved.get(spelt) or saved.get(spelt.lower()) or (key_padspan_id(key) if key else None)


def move_to_padspan_ids(hass: Any, dev_reg: Any) -> dict[str, int]:
    """Each label entity's unique_id, and its device's identifiers, under the thing's PadSpan ID where an older
    version named them after its key (a phone's IRK, an iBeacon's id, an address), or after an ID worked out before
    the thing was saved. Every house, at every start, as the device list loads and before it is handed to the
    platforms (registry_ready), so no entity is made beside its old one. A second run finds nothing to do.

    Only those ids change. The entity_id stays, and with it its name, icon, area, hidden or disabled state, every
    other customisation and the history Home Assistant recorded under it. An entity running already (made in a start
    where the device list was late) is left for the next start.

    Two entries for one thing's same entity: an older version run after this one named a NEW one after the key
    beside the renamed one (device_tracker.phone_2), or the thing was named twice long ago. The one on the PadSpan ID
    already stays the thing's entity (it is the one this version runs), else the one with the shortest entity_id (as
    pick_uid_key keeps it, the one without a number at its end). Nothing is deleted: each other one keeps its entity_id
    and takes the PadSpan ID with a number after it (padspan_ha__ps_..__tracker__2), no longer provided, as before. A
    device whose PadSpan ID another device holds already loses only its key, and keeps that when it has no other id.

    Returns the counts: entities renamed, entities set aside, devices changed, devices left with their key."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from .util import ha_devices  # noqa: PLC0415
    saved = _saved_spellings(dev_reg)
    out = {"renamed": 0, "aside": 0, "devices": 0, "devices_left": 0}
    try:
        from homeassistant.helpers.entity_platform import async_get_platforms  # noqa: PLC0415
        live = {eid for p in async_get_platforms(hass, DOMAIN) for eid in p.entities}
    except Exception:  # noqa: BLE001 - no platform set up yet: none is running
        _quiet_error("entity_identity:live")
        live = set()
    ents = er.async_get(hass)
    groups: dict[tuple[str, str], list[Any]] = {}
    for entry in list(ents.entities.values()):
        m = _LABEL_UID.fullmatch(str(entry.unique_id or "")) if entry.platform == DOMAIN else None
        pid = _padspan_id_for(dev_reg, saved, m[1]) if m else None
        if not pid or entry.entity_id in live:
            continue
        new = f"padspan_ha__{uid_safe(pid)}__{m[2]}"
        if new != entry.unique_id:
            groups.setdefault((entry.domain, new), []).append(entry)
    for (domain, new), entries in groups.items():
        held_id = ents.async_get_entity_id(domain, DOMAIN, new)
        held = ents.async_get(held_id) if held_id else None
        if held is not None and held.entity_id in live:
            continue
        keep = held or min(entries, key=lambda e: (len(e.entity_id), e.entity_id))
        n = 1
        for e in entries:
            if e is keep:
                ents.async_update_entity(e.entity_id, new_unique_id=new)
                out["renamed"] += 1
                continue
            n += 1
            while ents.async_get_entity_id(domain, DOMAIN, f"{new}__{n}"):
                n += 1
            ents.async_update_entity(e.entity_id, new_unique_id=f"{new}__{n}")
            out["aside"] += 1
    devs = dr.async_get(hass)
    for device in ha_devices(devs):
        keys = {i for i in device.identifiers if i[0] == DOMAIN and _KEY.fullmatch(str(i[1]))}
        if not keys:
            continue
        pids = {_padspan_id_for(dev_reg, saved, str(v), str(v)) for _d, v in keys}
        others = {p for p in pids if (d := devs.async_get_device(identifiers={(DOMAIN, p)})) and d.id != device.id}
        new_ids = (set(device.identifiers) - keys) | {(DOMAIN, p) for p in pids - others}
        if not any(i[0] == DOMAIN for i in new_ids):
            out["devices_left"] += 1
            continue
        devs.async_update_device(device.id, new_identifiers=new_ids)
        out["devices"] += 1
    if out["renamed"] or out["aside"] or out["devices"]:
        _LOGGER.info("PadSpan's entities and devices go by their PadSpan IDs now: %d entities renamed, %d second "
                     "entries for the same entity set aside, %d devices", out["renamed"], out["aside"], out["devices"])
    return out


def alternates_of(key: str, obj: dict[str, Any]) -> list[str]:
    """The other names an older version may have given this key's entities. A
    beacon told apart from others with its iBeacon id had them under its saved
    id (named by its address) or, for the one that took the name, under the
    id it shares (shared_beacons.py)."""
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
