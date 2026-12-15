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
was made on the id itself has no beacon any more. carry_marks gives that to one
beacon (SharedBeacons.heir), once, adding to each store and never deleting a
name, a follow or a calibration point: the old ones stay under the id.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .beacon_identity import SharedBeacons, own_address
from .const import (
    DATA_ALERTS,
    DATA_DEVICE_REGISTRY,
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
# Settings that name a device by its key: who carries it, "this is me" on the
# Locate tab, the arrive and leave rules, the saved room list, its model.
_KEYED_SETTINGS = ("atlas_3d_carries", "locate_self_key", "padspan_automations", "room_tag_map", "beacon_group_overrides")


async def async_shared_beacons(hass: HomeAssistant) -> SharedBeacons:
    """The ids known to be shared, loaded from their file once."""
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
        shared = dom[DATA_SHARED_BEACONS] = SharedBeacons(state)
        dom[_STORE] = store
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


async def async_tell_apart(hass: HomeAssistant, shared: SharedBeacons, heard: dict[str, dict[str, Any]],
                           now: float) -> None:
    """One build's work: prove which ids heard now are shared, and carry what a
    person made on one just proven. `heard`: {id: {address: what a radio said}}."""
    try:
        shared.tidy(now)
        waiting = [k for k in heard if not shared.is_shared(k)]
        names, by_id = own_names(hass) if waiting else ({}, {})
        history = hass.data.get(DOMAIN, {}).get(DATA_OBJECT_HISTORY) or {}
        for key in waiting:
            known = dict(heard[key])
            for mac in (*by_id.get(key, ()), *((history.get(key) or {}).get("all_addresses") or ())):
                known.setdefault(str(mac).upper(), None)
            if len(known) > 1 and shared.prove(key, now, known, {m: names[m] for m in known if m in names}):
                _LOGGER.info("%d beacons send the same iBeacon id (%s): each is its own device now",
                             len(shared.ids[key]["macs"]), shared.ids[key]["why"])
                from .telemetry import bump  # noqa: PLC0415
                bump(hass, "shared_beacon_told_apart")
        for key, rec in shared.ids.items():
            if not rec["carried"] and await _carry_marks(hass, shared, key):
                rec["carried"] = shared.dirty = True
        _save(hass, shared)
    except Exception as err:  # noqa: BLE001 — the beacons are still listed, as the last build had them
        _quiet_error("shared_beacons:tell_apart")
        _LOGGER.debug("Shared beacon ids: %s", err)


def _renamed(value: Any, old: str, new: str) -> Any:
    """`value` with the key `old` written as `new`, wherever it stands."""
    if isinstance(value, dict):
        return {new if k == old else k: _renamed(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, old, new) for v in value]
    return new if value == old else value


async def _carry_marks(hass: HomeAssistant, shared: SharedBeacons, key: str) -> bool:
    """Give what a person made on the one object to one of its beacons. False
    while a store it reads is still loading: asked again at the next build."""
    dom = hass.data.get(DOMAIN, {})
    labels, registry, settings = dom.get(DATA_OBJECTS), dom.get(DATA_DEVICE_REGISTRY), dom.get(DATA_SETTINGS)
    model, alerts, history = dom.get(DATA_MODEL), dom.get(DATA_ALERTS), dom.get(DATA_OBJECT_HISTORY)
    if None in (labels, registry, settings, model, alerts, history):
        return False
    try:
        # The history's row of the one object knows beacons that are not at
        # home now: one of them may be the one without a name.
        for addr in (history.get(key) or {}).get("all_addresses") or ():
            shared.admit(key, str(addr).upper(), 0.0, None)
        names, _by_id = own_names(hass)
        name = labels.get_label(key) or registry.get_label_by_key(key)
        mac, whole = shared.heir(key, names, name or "")
        heir = f"{key}:{mac}"
        if whole:
            shared.ids[key]["heir"] = mac
            # Its own name stays; one PadSpan made up gives way to a person's.
            worn = labels.get_label(heir) or labels.get_label(mac)
            if name and not names.get(mac) and not (worn and is_generated_name(name)):
                await labels.async_set(heir, name)
            pin = model.beacon_positions_m().get(key)
            if isinstance(pin, dict) and pin.get("x_m") is not None and heir not in model.beacon_positions_m():
                # Moved, not copied: two pins would be drawn one on the other.
                await model.async_set_beacon_position_m(
                    heir, pin["x_m"], pin["y_m"], pin.get("floor_id") or "", room=pin.get("room") or "",
                    kind=pin.get("kind") or "", label=pin.get("label") or "", map_id=pin.get("map_id"),
                    **({"z_m": pin["z_m"]} if "z_m" in pin else {}))
                await model.async_remove_beacon_position_m(key)
        changed: dict[str, Any] = {}
        followed = list(settings.data.get("followed_addrs") or [])
        held = {str(f).upper() for f in followed}
        if key.upper() in held and not held & {heir.upper(), mac}:
            changed["followed_addrs"] = [*followed, heir.upper()]
        for name_of in _KEYED_SETTINGS if whole else ():
            was = settings.data.get(name_of)
            if (now := _renamed(was, key, heir)) != was:
                changed[name_of] = now
        if changed:
            await settings.async_set(**changed)
        alert = alerts.get_config(key) or alerts.get_config(key.upper())
        if alert and not (alerts.get_config(heir) or alerts.get_config(mac)):
            await alerts.async_save_config(heir, {k: v for k, v in alert.items() if k != "padspan_id"})
    except Exception as err:  # noqa: BLE001 — what was not carried is still under the id
        _quiet_error("shared_beacons:carry")
        _LOGGER.warning("Could not move everything from a shared iBeacon id to its beacon: %s", err)
    return True
