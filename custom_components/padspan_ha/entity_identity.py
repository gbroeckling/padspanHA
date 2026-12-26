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
(stable_uid_key), never after a key of a kind MOVED_KINDS lists: Home
Assistant shows every unique_id and device identifier to everyone signed in,
and a key can be a phone's IRK. An older version named them after the key;
move_to_padspan_ids renames those as the device list loads, and the platforms
look for each one where it was moved to (alternates_of), so none is made again.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable

from .beacon_identity import own_address
from .const import DATA_DEVICE_REGISTRY, DOMAIN
from .device_registry import key_padspan_id
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

# The kinds of key no entity or device of PadSpan's is named after any more, each going by its thing's PadSpan ID
# instead: a phone's private key, its IRK, only (the owner's choice, 2026-12-23, "Phones' keys only"). An iBeacon's
# id, a Bluetooth address and a Bermuda entity's key stay as they were: a device broadcasts them openly. The others
# this module reads are "ibeacon", "ble", "mac" and "entity". The one place that says which: stable_uid_key names new
# entities by it, move_to_padspan_ids renames old ones and their devices by it, and alternates_of finds what was
# renamed.
MOVED_KINDS = ("irk",)
# Kinds whose key is already a stable identity, most stable first.
_PREFERRED = ("irk:", "ibeacon:")
# The keys an older version named their entities after as they are (stable_uid_key, for a kind not moved).
_OWN_NAME = ("irk:", "ibeacon:", "entity:")
# A label's entities' unique_ids: padspan_ha__<its id, uid_safe>__<the entity's kind>.
_LABEL_UID = re.compile(r"padspan_ha__(.+?)__(area|distance|tracker|dist__.+)")
# A key as uid_safe spells it: a kind with its prefix, or an address. Only the prefix's ":" was changed in an entity's
# (an entity id has no ":", " " or "/"); in the others every ":" was.
_SPELT_KEY = re.compile(r"(?i)(irk|ibeacon|ble|entity)_(.+)|[0-9a-f]{2}(?:_[0-9a-f]{2}){5}")
_MAC = re.compile(r"(?i)[0-9a-f]{2}(?::[0-9a-f]{2}){5}")
# In hass.data[DOMAIN] when PadSpan's device list could not be loaded at this start (registry_ready).
DEVICE_LIST_FAILED = "device_list_failed"
# In hass.data[DOMAIN] while label entities wait for the device list: since when, and whether that was logged.
_WAITING_SINCE, _WAIT_LOGGED = "device_list_waited_since", "device_list_wait_logged"
_WAIT_LOGGED_AFTER_S = 60.0
# In a label entity's own registry options (options["padspan_ha"]): this version named it, by creating it (NamedHere,
# disabled or not) or by giving it its id in move_to_padspan_ids. One on the PadSpan ID without it was named so by an
# older version: an address device's, say, which 0.38.370 named after its saved PadSpan ID too. Running one is not
# naming it.
_MARK = "padspan_id_naming"


def key_kind(key: str) -> str:
    """A key's kind, the one rule for every way PadSpan spells a key: irk, ibeacon, ble or entity by its prefix, an
    ESPresense key's kind after its "ble:" (ble:IRK:<hex>, ble:IBEACON:<uuid>-<major>-<minor>; any other one, such
    as ble:TILE:..., is ble), "mac" for a bare address, "" for any other id (a PadSpan ID)."""
    head, sep, rest = str(key).partition(":")
    head = head.lower()
    if sep and head == "ble":
        inner, sep2, _tail = rest.partition(":")
        return inner.lower() if sep2 and inner.lower() in ("irk", "ibeacon") else "ble"
    if sep and head in ("irk", "ibeacon", "entity"):
        return head
    return "mac" if _MAC.fullmatch(str(key)) else ""


def moved(key: str) -> bool:
    """Whether a key is of a kind no entity or device is named after any more (MOVED_KINDS)."""
    return key_kind(key) in MOVED_KINDS


def named_here(entry: Any) -> bool:
    """Whether a registry entry carries this version's mark (_MARK)."""
    opts = getattr(entry, "options", None) or {}
    return bool((opts.get(DOMAIN) or {}).get(_MARK)) if hasattr(opts, "get") else False


def _mark(ents: Any, entry: Any) -> None:
    if entry is not None and not named_here(entry):
        own = (getattr(entry, "options", None) or {}).get(DOMAIN) or {}
        ents.async_update_entity_options(entry.entity_id, DOMAIN, {**own, _MARK: True})


class NamedHere:
    """For a label's entities (sensor.py, device_tracker.py): one this version creates carries this version's mark,
    so a later start keeps it before one an older version made beside it. Home Assistant asks an entity for its
    initial options only as it makes the entity's registry entry, disabled (new entities off for the entry) or not,
    or brings one back from its deleted entities with no options of its own kept; never for one it has already.
    The others' own initial options (a sensor's) are kept."""

    def get_initial_entity_options(self) -> Any:
        opts = dict(super().get_initial_entity_options() or {})  # type: ignore[misc]
        opts[DOMAIN] = {**(opts.get(DOMAIN) or {}), _MARK: True}
        return opts


def _key_of(spelt: str) -> str | None:
    """The key a unique_id's spelling was made from (uid_safe), or None for one that is no key (a PadSpan ID)."""
    m = _SPELT_KEY.fullmatch(spelt)
    if not m:
        return None
    if not m[1]:
        return spelt.replace("_", ":")
    return f"{m[1]}:{m[2]}" if m[1].lower() == "entity" else f"{m[1]}:{m[2].replace('_', ':')}"


def padspan_id_of(dev_reg: Any, key: str) -> str:
    """The PadSpan ID a thing known by `key` goes by: its saved device's, found as the snapshot finds it
    (dev_reg.resolve), else the one worked out from the key (device_registry.key_padspan_id), the same at every
    start. move_to_padspan_ids renames an entity named after the key to it, and alternates_of looks for it there."""
    pid = dev_reg.resolve(key) if dev_reg is not None else None
    return str(pid) if pid and dev_reg.get(pid) else key_padspan_id(key)


def device_words(hass: Any, key: str, label: Any) -> str:
    """How a device is named in words that leave the administrators' own screens (a Follow alert's title and message,
    a device's name in Home Assistant): `label` as it is, unless the phone-key rule (ws_common.key_in) finds a key in
    it, or it is the bare key of a moved kind: then the device's PadSpan ID (padspan_id_of), the name its link, entities
    and tag id go by. An ESPresense phone with no alias is named by its key (irk:<hex>), and a held room change can have
    only the key. On an error, the PadSpan ID worked out from the key: never the words that might hold one."""
    text = str(label or key or "")
    try:
        from .ws_common import key_in  # noqa: PLC0415 - the phone-key rule (ws_common imports this module)
        if not key_in(hass, text) and not (key and text == key and moved(key)):
            return text
        return padspan_id_of((getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY), key) if key else ""
    except Exception:  # noqa: BLE001 - not the label then
        _quiet_error("entity_identity:device_words")
        return key_padspan_id(key) if key else ""


def ha_device_name(hass: Any, key: str, label: Any, identifiers: Any) -> str:
    """A PadSpan device's name in Home Assistant (device_info "name"), which everyone signed in reads: device_words,
    so a new device is never named by a phone's key. A device an older version already named by the key keeps that
    name in this version (its owner may go by it): Home Assistant takes the name sent at every start, so it is sent
    as it is."""
    text = str(label or key or "")
    words = device_words(hass, key, text)
    if words == text:
        return text
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        from .util import ha_devices  # noqa: PLC0415 - the one place the device list is read
        idents = set(identifiers or ())
        for dev in ha_devices(dr.async_get(hass)):
            if idents & set(getattr(dev, "identifiers", ()) or ()) and getattr(dev, "name", None) == text:
                return text
    except Exception:  # noqa: BLE001 - not known: a new device's name
        _quiet_error("entity_identity:ha_device_name")
    return words


def running_entities(hass: Any) -> set[str]:
    """The entity_ids PadSpan's platforms run now (none before they are set up)."""
    try:
        from homeassistant.helpers.entity_platform import async_get_platforms  # noqa: PLC0415
        return {eid for p in async_get_platforms(hass, DOMAIN) for eid in p.entities}
    except Exception:  # noqa: BLE001 - no platform set up yet: none is running
        _quiet_error("entity_identity:live")
        return set()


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
    """The id a label's entities and their device are named after.

    For a key of a moved kind (MOVED_KINDS), never the key: the PadSpan ID the migration names the key's entities
    after (padspan_id_of: its saved one, or for one not saved yet, named by the Companion app's steps, say, the ID
    worked out from the key, the same at every start). Never the snapshot's padspan_id for it: that can come from one
    of its addresses, whose own entities 0.38.370 named after it. A key of any other kind is named as an older
    version named it: an iBeacon or a Bermuda entity after the key itself, an address after its saved PadSpan ID,
    else its canonical id (an IRK's as an IRK key is, padspan_id_of), else the address."""
    dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
    if moved(key):
        return padspan_id_of(dev_reg, key)
    if key.startswith(_OWN_NAME):
        return key
    if dev_reg:
        # The obj's padspan_id may be an unsaved one, from an address it rotates away from: only a saved one names.
        for pid in (obj.get("padspan_id"), dev_reg.resolve(key)):
            if pid and dev_reg.get(pid):
                return str(pid)
    name = str(obj.get("canonical_id") or key)
    return padspan_id_of(dev_reg, name) if moved(name) else name


def kept_entry(entity_ids: list[str], told_apart: bool) -> str:
    """Of the entity_ids one thing has for the same entity, given in the order they are looked up (the one on its
    PadSpan ID first), the one that stays its entity: the first; for a beacon told apart from others with its iBeacon
    id (shared_beacons.py), which shown merged and apart in turn may have got a second set, the shortest, the one
    without a number at its end. The one rule for both: pick_uid_key starts the one it keeps, and move_to_padspan_ids
    gives that one the PadSpan ID and sets the others aside."""
    return min(entity_ids, key=lambda e: (len(e), e)) if told_apart else entity_ids[0]


def _saved_names(dev_reg: Any) -> dict[str, str]:
    """{name: saved PadSpan ID} for every key of a moved kind the device list holds: the key as an entity's unique_id
    spells it (uid_safe: one spelt so is that key's, whatever it held besides ":"), and the ID worked out from it (an
    entity named after it before its thing was saved goes by the saved one). Never another kind's: an address
    device 0.38.370 named after an ID worked out from its address keeps it, whatever device that address is on now."""
    out: dict[str, str] = {}
    for key in dev_reg.index_keys():
        pid = dev_reg.resolve(key)
        if pid and dev_reg.get(pid) and moved(key):
            out[key_padspan_id(key)] = str(pid)
            out[uid_safe(key)] = str(pid)
    return out


def _padspan_id_for(dev_reg: Any, saved: dict[str, str], spelt: str) -> str | None:
    """The PadSpan ID an entity whose unique_id spells `spelt` goes by now, or None to leave it as it is: a saved one
    named so (_saved_names; for an ID worked out from a key, only one this version named, move_to_padspan_ids), else
    for a key of a moved kind the one its thing goes by (padspan_id_of, the same answer alternates_of looks for)."""
    key = _key_of(spelt)
    if key is not None and not moved(key):
        return None
    return saved.get(spelt) or (padspan_id_of(dev_reg, key) if key is not None else None)


def move_to_padspan_ids(hass: Any, dev_reg: Any) -> dict[str, int]:
    """Each label entity's unique_id, and its device's identifiers, under the thing's PadSpan ID where an older
    version named them after a key of a moved kind (a phone's IRK, an iBeacon's id, an address), or after an ID worked
    out before the thing was saved. Every house, at every start, as the device list loads and before it is handed to
    the platforms (registry_ready), so no entity is made beside its old one. A second run finds nothing to do.

    Only those ids change. The entity_id stays, and with it its name, icon, area, hidden or disabled state, every
    other customisation and the history Home Assistant recorded under it. An entity running already (run again once
    the platforms are up) is left as it is.

    Two entries for one thing's same entity: an older version run after this one named a NEW one after the key
    beside the renamed one (device_tracker.phone_2); 0.38.370 named a phone after its address's saved PadSpan ID
    before it knew its key, then a second set after the key (sensor.phone_area_2, the one it ran); or the thing was
    named twice long ago. The one the platforms start stays the thing's entity (kept_entry): the one on the PadSpan ID
    already if this version named it (its mark, NamedHere) or if it is the set 0.38.370 ran (see below), else the one
    with the shortest entity_id of the others, the one without a number at its end; for a beacon told apart from
    others with its iBeacon id, always the shortest. Nothing is deleted: each other one keeps its entity_id and takes the PadSpan ID with a number after it
    (padspan_ha__ps_..__tracker__2), no longer provided, as before. Each entity given an id here carries the mark. A
    device whose PadSpan ID another device holds already loses only its keys; one with no other id of PadSpan's takes
    the PadSpan ID with a number after it too.

    Returns the counts: entities renamed, entities set aside, devices changed."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from .util import ha_device_by_identifier, ha_devices  # noqa: PLC0415
    saved = _saved_names(dev_reg)
    out = {"renamed": 0, "aside": 0, "devices": 0}
    live = running_entities(hass)
    ents = er.async_get(hass)
    groups: dict[tuple[str, str], list[tuple[Any, str]]] = {}
    for entry in list(ents.entities.values()):
        m = _LABEL_UID.fullmatch(str(entry.unique_id or "")) if entry.platform == DOMAIN else None
        pid = _padspan_id_for(dev_reg, saved, m[1]) if m else None
        if not pid or entry.entity_id in live:
            continue
        if _key_of(m[1]) is None and not named_here(entry):
            continue    # on a PadSpan ID an older version named it after (one kept from its address's): as it was
        new = f"padspan_ha__{uid_safe(pid)}__{m[2]}"
        if new != entry.unique_id:
            groups.setdefault((entry.domain, new), []).append((entry, m[1]))
    for (domain, new), found in groups.items():
        held_id = ents.async_get_entity_id(domain, DOMAIN, new)
        held = ents.async_get(held_id) if held_id else None
        if held is not None and held.entity_id in live:
            continue
        entries = sorted((e for e, _spelt in found), key=lambda e: (len(e.entity_id), e.entity_id))
        told_apart = any(own_address(_key_of(spelt)) for _e, spelt in found)
        # Which of the two sets 0.38.370 ran keeps the PadSpan ID. It named a key's entities after the key itself
        # only for a key spelt irk:, ibeacon: or entity: (_OWN_NAME, as it read them, in lower case), and any other
        # key's after its saved PadSpan ID. So an entry spelt with such a key is the set it ran, and the held one
        # (an address's, from before it knew the IRK) gives way; so does a held one beside an entry this version
        # named (its mark). Otherwise the held one is the set it ran (an ESPresense ble:IRK: phone's, its key set
        # from a start before the device list loaded): it stays first, as does one this version named.
        ours = held is not None and (named_here(held) or not any(
            named_here(e) or (_key_of(sp) or "").startswith(_OWN_NAME) for e, sp in found))
        order = ([held] if ours else []) + entries + ([held] if held is not None and not ours else [])
        keep = kept_entry([e.entity_id for e in order], told_apart)
        n = 1
        for e in ([held] if held else []) + entries:     # the held one first, so its PadSpan ID is free for the kept
            if e.entity_id == keep:
                continue
            n += 1
            while ents.async_get_entity_id(domain, DOMAIN, f"{new}__{n}"):
                n += 1
            ents.async_update_entity(e.entity_id, new_unique_id=f"{new}__{n}")
            _mark(ents, ents.async_get(e.entity_id))
            out["aside"] += 1
        if held is None or held.entity_id != keep:
            ents.async_update_entity(keep, new_unique_id=new)
            out["renamed"] += 1
        _mark(ents, ents.async_get(keep))
    devs = dr.async_get(hass)
    for device in ha_devices(devs):
        keys = {i for i in device.identifiers if i[0] == DOMAIN and moved(str(i[1]))}
        if not keys:
            continue
        pids = sorted({padspan_id_of(dev_reg, str(v)) for _d, v in keys})
        entry_id = getattr(device, "config_entry_id", None)
        others = {p for p in pids if (d := ha_device_by_identifier(devs, (DOMAIN, p), entry_id)) and d.id != device.id}
        new_ids = (set(device.identifiers) - keys) | {(DOMAIN, p) for p in pids if p not in others}
        if not any(i[0] == DOMAIN for i in new_ids):
            n = 2
            while ha_device_by_identifier(devs, (DOMAIN, f"{pids[0]}__{n}"), entry_id):
                n += 1
            new_ids.add((DOMAIN, f"{pids[0]}__{n}"))
        devs.async_update_device(device.id, new_identifiers=new_ids)
        out["devices"] += 1
    if any(out.values()):
        _LOGGER.info("PadSpan's entities and devices go by their PadSpan IDs now: %d entities renamed, %d second "
                     "entries for the same entity set aside, %d devices", out["renamed"], out["aside"], out["devices"])
    return out


def alternates_of(hass: Any, key: str, obj: dict[str, Any]) -> list[str]:
    """The other names this key's entities may have: the ones an older version gave them (the raw key or canonical
    id, named before the device list loaded, say; for a beacon told apart from others with its iBeacon id and the one
    that took the name, the id it shares, shared_beacons.py), the PadSpan ID the snapshot gives it, and for each of
    those keys of a moved kind the PadSpan ID move_to_padspan_ids renamed its entities to (padspan_id_of: the snapshot
    may name the thing by its address or by nothing saved, where the migration found its key's)."""
    dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
    raw = [str(u) for u in (key, obj.get("canonical_id"), obj.get("was_key") if obj.get("ibeacon_shared") else None)
           if u]
    pid = [str(obj["padspan_id"])] if obj.get("padspan_id") else []
    return raw + pid + [padspan_id_of(dev_reg, u) for u in raw if moved(u)]


def registry_ready(hass: Any) -> bool:
    """Whether a label's entities may be made: PadSpan's device list has loaded (its saved IDs name them), however
    late; past a minute's wait, that is logged once. Or it could not be loaded at this start (DEVICE_LIST_FAILED, set
    by __init__._ensure_deferred_stores): then they are made without it rather than not at all, and nothing is
    renamed that start. An entity an older version named after a phone's IRK is found under it and keeps it until a
    start that loads the list; a phone's new entities go by the ID worked out from its key; and a phone already on its
    saved PadSpan ID gets a second set under that worked-out ID, which the next start with the list loaded sets
    aside."""
    dom = hass.data.get(DOMAIN, {})
    if DATA_DEVICE_REGISTRY in dom or dom.get(DEVICE_LIST_FAILED):
        return True
    since = dom.setdefault(_WAITING_SINCE, time.monotonic())
    if time.monotonic() - since > _WAIT_LOGGED_AFTER_S and not dom.get(_WAIT_LOGGED):
        dom[_WAIT_LOGGED] = True
        _LOGGER.warning("PadSpan's device entities have waited %d seconds for its device list, which is still loading: "
                        "they are made as soon as it has loaded", int(_WAIT_LOGGED_AFTER_S))
    return False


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
    (shared_beacons.py). Of several registered, which one is kept is
    kept_entry's: the first found, or for such a beacon the shortest entity id.
    """
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        reg = er.async_get(hass)
        tried: set[str] = set()
        found: dict[str, str] = {}      # entity_id: the uid it is registered under, in the order looked up
        for uid in [u for _k, u in candidates] + list(alternates or []):
            if not uid or uid in tried:
                continue
            tried.add(uid)
            for unique_id in unique_ids(uid):
                entity_id = reg.async_get_entity_id(platform, DOMAIN, unique_id)
                if entity_id:
                    found.setdefault(entity_id, uid)
                    break
        if found:
            return found[kept_entry(list(found), plain_first)]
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
