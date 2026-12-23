# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Beacons that send one iBeacon id, in this house: what is saved and carried.

The rule, and which beacon an advert is from, are beacon_identity.SharedBeacons.
This is its Home Assistant side: the file it is kept in, the names people gave,
and what a person made on the one object before it was told apart.

Each beacon's own key (the id and its address) is the one labels, follows, pins,
calibration points and sensors already sit on from any time it was shown apart,
and a name may sit on its address: all of those need nothing done. Only what
was made on the id itself has no beacon any more. _carry gives that to one
beacon (SharedBeacons.heir): the name, follow, pin, alert and everything else
that says the id says the beacon's key instead.

It is moved, not copied, so what is found under the id is always something
no beacon has yet: after a restore of an older backup, a save that failed, or
a new proof on another machine, where a copy left behind went to the wrong
beacon once the right one had been renamed. Two things are never moved or
changed: a name or a pin the beacon has of its own (the id's then stays where
it is), and calibration points. Those keep the key they were taken under, and
whoever asks about their beacon's pin asks moved_keys.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .beacon_identity import CHANGING, SharedBeacons, own_address
from .const import (
    DATA_ALERTS,
    DATA_COORDINATOR,
    DATA_DEVICE_REGISTRY,
    DATA_LOST_AND_FOUND,
    DATA_MODEL,
    DATA_OBJECT_HISTORY,
    DATA_OBJECTS,
    DATA_SETTINGS,
    DATA_SHARED_BEACONS,
    DOMAIN,
    SHARED_BEACONS_STORE_KEY,
)
from .device_detail import is_generated_name
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

_STORE = "shared_beacons_store"
_SAVE_DELAY_S = 5
# Settings that name a device by its key: who carries it, whom the sidebar's
# Live Aboard flies to ("beacon:<key>"), "this is me" on the Locate tab, the
# arrive and leave rules, the saved room list, its model, the ones left out
# of tuning, and the things chosen as parked things.
_KEYED_SETTINGS = ("atlas_3d_carries", "atlas_3d_director_people", "beacon_group_overrides", "beacon_tune_disabled",
                   "locate_self_key", "padspan_automations", "room_tag_map", "parked_things")


async def async_shared_beacons(hass: HomeAssistant) -> SharedBeacons:
    """The ids known to be shared, loaded from their file once. Whoever asks
    about a beacon's old key (moved_keys, pinned_keys) outside a build awaits
    this first: the first build may not have been yet."""
    dom = hass.data.setdefault(DOMAIN, {})
    shared = dom.get(DATA_SHARED_BEACONS)
    if shared is None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        store = Store(hass, 1, SHARED_BEACONS_STORE_KEY)
        try:
            state = await store.async_load()
        except Exception:  # noqa: BLE001 — a bad file starts empty, never blocks the snapshot
            _quiet_error("shared_beacons:load")
            state = None
        # Two readers at once: the first one's record is the one.
        shared = dom.setdefault(DATA_SHARED_BEACONS, SharedBeacons(state))
        dom.setdefault(_STORE, store)
    return shared


def _save(hass: HomeAssistant, shared: SharedBeacons) -> None:
    """Once for each change: no file until an id is told apart."""
    store = hass.data.get(DOMAIN, {}).get(_STORE)
    if shared.dirty and store is not None:
        shared.dirty = False
        store.async_delay_save(shared.to_state, _SAVE_DELAY_S)


def is_shared_id(hass: HomeAssistant, key: Any) -> bool:
    """Is this key the bare id of beacons told apart, so no device's own?"""
    shared = hass.data.get(DOMAIN, {}).get(DATA_SHARED_BEACONS)
    return shared is not None and shared.is_shared(key)


def moved_keys(hass: HomeAssistant) -> dict[str, str]:
    """{the id something was made on while its beacons were one object: the key
    of the beacon that has it now}. Empty in a house without a shared id."""
    shared = hass.data.get(DOMAIN, {}).get(DATA_SHARED_BEACONS) if hass is not None else None
    return shared.moved() if isinstance(shared, SharedBeacons) else {}


def pinned_keys(hass: HomeAssistant, pins: Any) -> set[str]:
    """Every key whose beacon is pinned: the pins' own, and the id a pinned
    beacon's calibration points were taken under while it was one object. The
    other way about too: a restore puts the pin back on the id, and it is the
    beacon's again only at the next build."""
    out = {str(k) for k in pins or ()}
    return out | {k for pair in moved_keys(hass).items() if out & set(pair) for k in pair}


def after_restore(hass: HomeAssistant) -> None:
    """A backup put stores back: what it has on an id goes to its beacon at the
    next build, whichever stores they were."""
    shared = hass.data.get(DOMAIN, {}).get(DATA_SHARED_BEACONS)
    if shared is not None:
        shared.again()


def other_names_of(labels: Any, addr: str) -> list[str]:
    """The other keys a beacon told apart has a name under. One name can sit on
    its address (given in Bluetooth) and one on its own key (given anywhere
    else): renamed or cleared under one, the other came back."""
    addr = addr.upper()
    mac = own_address(addr) or addr
    keys = [k for k in labels.all() if (own_address(k) or k) == mac]
    return [k for k in keys if k != addr] if own_address(addr) or any(own_address(k) for k in keys) else []


def own_names(hass: HomeAssistant) -> tuple[dict[str, str], dict[str, set[str]]]:
    """({address: the name a person gave it}, {id: the addresses named under it}).

    A name sits on a beacon's address or on its own key. One PadSpan made up
    ("iBeacon e2c56db5 (00:0A:01)", when the beacon was followed) is no name.
    Nothing until both stores have loaded."""
    dom = hass.data.get(DOMAIN, {})
    labels, registry = dom.get(DATA_OBJECTS), dom.get(DATA_DEVICE_REGISTRY)
    names: dict[str, str] = {}
    by_id: dict[str, set[str]] = {}
    if labels is None or registry is None:
        return names, by_id
    said = [(k, (v or {}).get("label")) for k, v in labels.all().items()]
    for dev in registry.all_labeled().values():
        said += [(i.get("value"), dev.get("label")) for i in (dev.get("identities") or []) if isinstance(i, dict)]
    for key, label in said:
        key, label = str(key or ""), str(label or "").strip()
        mac = own_address(key)
        if mac:
            by_id.setdefault(key.lower()[:-18], set()).add(mac)
        elif len(key) == 17 and key.count(":") == 5:
            mac = key.upper()
        if mac and label and not is_generated_name(label):
            names.setdefault(mac, label)        # the label store's word before the registry's copy
    return names, by_id


async def async_tell_apart(hass: HomeAssistant, shared: SharedBeacons, heard: dict[str, dict[str, Any]]) -> None:
    """One build's work: prove which ids heard now are shared, and carry what a
    person made on one. `heard`: {id: {address: what a radio said}}."""
    try:
        waiting = [k for k in heard if not shared.is_shared(k)]
        names, by_id = own_names(hass) if waiting else ({}, {})
        history = hass.data.get(DOMAIN, {}).get(DATA_OBJECT_HISTORY) or {}
        for key in waiting:
            known = dict(heard[key])
            for mac in (*by_id.get(key, ()), *((history.get(key) or {}).get("all_addresses") or ())):
                known.setdefault(str(mac).upper(), None)
            if len(known) > 1 and shared.prove(key, known, {m: names[m] for m in known if m in names}):
                _LOGGER.info("%d beacons send the same iBeacon id (%s): each is its own device now",
                             len(shared.ids[key]["macs"]), shared.ids[key]["why"])
                from .telemetry import bump  # noqa: PLC0415
                bump(hass, "shared_beacon_told_apart")
        for key in list(shared.unchecked):
            done = await _carry(hass, shared, key)
            if done is not None:            # None: a store is still loading, ask again at the next build
                shared.unchecked.discard(key)
                if not done:
                    shared.again(key)
        _save(hass, shared)
    except Exception as err:  # noqa: BLE001 — the beacons are still listed, as the last build had them
        _quiet_error("shared_beacons:tell_apart")
        _LOGGER.debug("Shared beacon ids: %s", err)


async def _carry(hass: HomeAssistant, shared: SharedBeacons, key: str) -> bool | None:
    """Give what is on this id to its beacon. None while a store is loading,
    False when something could not be saved."""
    dom = hass.data.get(DOMAIN, {})
    if any(dom.get(k) is None for k in (DATA_OBJECTS, DATA_DEVICE_REGISTRY, DATA_SETTINGS, DATA_MODEL, DATA_ALERTS,
                                        DATA_OBJECT_HISTORY)):
        return None
    # The history's row of the one object knows beacons that are not at home
    # now: one of them may be the one without a name.
    for addr in (dom[DATA_OBJECT_HISTORY].get(key) or {}).get("all_addresses") or ():
        shared.admit(key, str(addr).upper(), 0.0, None)
    mac, whole = shared.heir(key, own_names(hass)[0], _name_on(hass, key))
    ok, moved = await _move_all(hass, key, f"{key}:{mac}", whole)
    if moved and whole and not shared.ids[key]["heir"]:
        shared.ids[key]["heir"], shared.dirty = mac, True
    if shared.ids[key]["lasted"]:
        ok = (await _move_all(hass, f"{key}:{CHANGING}", f"{key}:{shared.ids[key]['lasted']}", True))[0] and ok
    return ok


async def _move_all(hass: HomeAssistant, old: str, new: str, whole: bool) -> tuple[bool, bool]:
    """(Everything that could be moved was, something was.) Each by itself: one
    store that can't be saved holds none of the others back. Not `whole`: the
    beacon has a name of its own, so only what watches the device goes."""
    ok, moved = True, False
    for move in (_move_name, _move_pin, _move_keys, _move_guest, _move_last_place, _move_follow, _move_alert):
        if whole or move in (_move_follow, _move_alert):
            try:
                moved = await move(hass, old, new) or moved
            except Exception as err:  # noqa: BLE001 — still under the id, and tried again
                ok = False
                _quiet_error("shared_beacons:carry")
                _LOGGER.warning("Could not move all of a shared iBeacon id to its beacon (tried again later): %s", err)
    return ok, moved


def _name_on(hass: HomeAssistant, key: str) -> str:
    dom = hass.data[DOMAIN]
    return dom[DATA_OBJECTS].get_label(key) or dom[DATA_DEVICE_REGISTRY].get_label_by_key(key) or ""


async def _move_name(hass: HomeAssistant, old: str, new: str) -> bool:
    labels, registry = hass.data[DOMAIN][DATA_OBJECTS], hass.data[DOMAIN][DATA_DEVICE_REGISTRY]
    mac, name = own_address(new), _name_on(hass, old)
    mine = own_names(hass)[0].get(mac)
    if name and mine and mine != name:
        return False
    # One PadSpan made up gives way to a person's, not to another made up one.
    worn = labels.get_label(new) or labels.get_label(mac)
    if name and not mine and not (worn and is_generated_name(name)):
        await labels.async_set(new, name)
    await registry.async_move_identity(old, new, mac)       # its saved id too, which its HA device goes by
    if labels.get(old):
        await labels.async_delete(old)
    return bool(name)


async def _move_pin(hass: HomeAssistant, old: str, new: str) -> bool:
    model = hass.data[DOMAIN][DATA_MODEL]
    pins = model.beacon_positions_m()
    pin, mine = pins.get(old), pins.get(new)
    if not isinstance(pin, dict) or pin.get("x_m") is None:
        return False
    if mine is None:
        await model.async_set_beacon_position_m(
            new, pin["x_m"], pin["y_m"], pin.get("floor_id") or "", room=pin.get("room") or "",
            kind=pin.get("kind") or "", label=pin.get("label") or "", map_id=pin.get("map_id"),
            **({"z_m": pin["z_m"]} if "z_m" in pin else {}))
    elif any(mine.get(k) != pin.get(k) for k in ("x_m", "y_m", "floor_id")):
        return False                                        # pinned somewhere else itself
    await model.async_remove_beacon_position_m(old)
    return True


def _renamed(value: Any, old: str, new: str) -> Any:
    """`value` with the key `old` written as `new`, wherever it stands."""
    if isinstance(value, dict):
        return {_renamed(k, old, new): _renamed(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        out = [_renamed(v, old, new) for v in value]
        return list(dict.fromkeys(out)) if all(isinstance(v, str) for v in out) else out
    return new if value == old else f"beacon:{new}" if value == f"beacon:{old}" else value


async def _move_keys(hass: HomeAssistant, old: str, new: str) -> bool:
    settings, coordinator = hass.data[DOMAIN][DATA_SETTINGS], hass.data[DOMAIN].get(DATA_COORDINATOR)
    changed = {name: now for name in _KEYED_SETTINGS
               if (now := _renamed(was := settings.data.get(name), old, new)) != was}
    if changed:
        await settings.async_set(**changed)
    # The saved room list is held there too, and written back from there.
    rooms = getattr(coordinator, "room_tag_map", None)
    if isinstance(rooms, dict) and (now := _renamed(rooms, old, new)) != rooms:
        coordinator.room_tag_map = now
    return bool(changed)


async def _move_guest(hass: HomeAssistant, old: str, new: str) -> bool:
    from .guest_tags import async_get_store  # noqa: PLC0415
    store = await async_get_store(hass)
    tags = [t for t in store.tags().values() if old in (t.get("key"), *(t.get("keys") or ()))]
    for tag in tags:
        # Every address the one object had was on it: the pack's, not this beacon's.
        rest = [k for k in tag.get("keys") or () if k != old and not (len(k) == 17 and k.count(":") == 5)]
        tag["key"] = new if tag.get("key") == old else tag.get("key")
        tag["keys"] = sorted({new, own_address(new), *rest})
    if tags:
        await store.async_save_now()
    return bool(tags)


async def _move_last_place(hass: HomeAssistant, old: str, new: str) -> bool:
    """Lost & Found: where it was last is the beacon's, unless it has a place of its own since."""
    store = hass.data[DOMAIN].get(DATA_LOST_AND_FOUND)
    record = (store.get_all() if store is not None else {}).get(old)
    if record is None:
        return False
    store.get_all().setdefault(new, record)
    await store.forget(old)
    return True


async def _move_follow(hass: HomeAssistant, old: str, new: str) -> bool:
    settings = hass.data[DOMAIN][DATA_SETTINGS]
    followed = list(settings.data.get("followed_addrs") or [])
    held = [str(f).upper() for f in followed]
    if old.upper() not in held:
        return False
    mine = () if {new.upper(), own_address(new)} & set(held) else (new.upper(),)
    at = held.index(old.upper())
    await settings.async_set(followed_addrs=[*followed[:at], *mine, *(f for f in followed[at:] if str(f).upper() != old.upper())])
    return True


async def _move_alert(hass: HomeAssistant, old: str, new: str) -> bool:
    alerts = hass.data[DOMAIN][DATA_ALERTS]
    was = next((k for k in (old, old.upper()) if alerts.get_config(k)), None)
    if was is None:
        return False
    mine = alerts.get_config(new) or alerts.get_config(own_address(new))
    if mine is None:
        mine = dict(alerts.get_config(was))
        await alerts.async_save_config(new, mine)
    if mine != alerts.get_config(was):
        return False                                        # it has an alert of its own
    await alerts.async_delete_config(was)
    return True
