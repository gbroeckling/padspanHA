# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for object labels and object history.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
from typing import Any
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from .const import (
    NOT_LOADED_MESSAGE,
    DOMAIN,
    DATA_SETTINGS,
    DATA_OBJECTS,
    DATA_OBJECT_HISTORY,
    OBJECT_HISTORY_STORE_KEY,
)
from .device_detail import describe as _describe
from .telemetry import bump as _bump
from .beacon_identity import own_address
from .shared_beacons import is_shared_id, other_names_of
from .ws_common import admin_if_enhanced_security, loaded_or_refuse, trim_if_enhanced_security, trimmed_for, trims_for, _DEFAULT_IBEACON_UUIDS, _invalidate_snapshot_cache, id_text, name_text
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/object_label_set",
        "address": id_text,
        "label": name_text,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_object_label_set(hass: HomeAssistant, connection, msg) -> None:
    """Assign a user label to a BLE object (MAC, ibeacon key, or canonical_id).

    The work is set_label's (shared with the iPhone key reader's saves, ws_key_reader.py)."""
    if not hass.data.get(DOMAIN, {}).get(DATA_OBJECTS):
        connection.send_error(msg["id"], "no_object_store", NOT_LOADED_MESSAGE)
        return
    addr, label = _label_args(msg.get("address"), msg.get("label"))
    if not addr:
        connection.send_error(msg["id"], "invalid_address", "Address is required")
        return
    if not label:
        connection.send_error(msg["id"], "invalid_label", "Label is required")
        return
    connection.send_result(msg["id"], await set_label(hass, addr, label))


def _label_args(address: Any, label: Any) -> tuple[str, str]:
    """The address and label as object_label_set stores them: a plain MAC upper case (ibeacon/irk keys as they
    are), the label stripped and at most 48 characters."""
    addr = str(address or "").strip()
    if len(addr) == 17 and addr.count(":") == 5:
        addr = addr.upper()
    return addr, str(label or "").strip()[:48]


async def set_label(hass: HomeAssistant, address: Any, label_in: Any) -> dict[str, Any]:
    """Name a BLE object: padspan_ha/object_label_set's answer, or {ok: False} when nothing was named (no object
    store yet, no address or no label: object_label_set refuses those first).

    Labels are the primary way users "identify" BLE objects.  A labelled object
    gets "identified: true", which keeps it in history forever and surfaces it
    prominently in the UI.

    Key behavior:
      - Rotating MACs (RPAs) are resolved to a stable canonical_id via IRK so
        the label survives address rotation.
      - The label is cross-stored under ALL stable identity keys for the same
        physical device (canonical_id, iBeacon key, static MAC).  This prevents
        the device from splitting into labelled + unlabelled halves when one
        identity is seen in a snapshot but not another.
    """
    obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
    addr, label = _label_args(address, label_in)
    if not obj_store or not addr or not label:
        return {"ok": False}

    # If the address is a rotating MAC (RPA), resolve to canonical_id so the
    # label survives BLE address rotation (iPhones, Android phones).
    store_addr = addr
    if len(addr) == 17 and addr.count(":") == 5 and not addr.startswith("irk:"):
        try:
            from .private_ble_resolver import get_resolver  # noqa: PLC0415
            resolver = await get_resolver(hass)
            resolved = resolver.resolve_address(addr)
            if resolved and resolved.get("canonical_id"):
                store_addr = resolved["canonical_id"]
                # Not the canonical id: an IRK's (irk:<hex>) is the phone's key.
                _LOGGER.debug("object_label_set: resolved a rotating MAC to its key's id")
        except Exception:
            _quiet_error("ws_objects:label_set_resolver")
            pass

    await obj_store.async_set(store_addr, label)

    # ── Cross-store label under ALL stable identities ─────────────────
    # A device can broadcast as ble (MAC), ibeacon (key), private_ble
    # (canonical_id), or entity.  If we only store the label under one
    # key, the device splits into labelled + unlabelled when the merge
    # doesn't fire in a particular snapshot cycle.  Fix: find the device
    # in the object history cache and store the label under every key.
    _cross_stored: list[str] = [store_addr]
    for _other in other_names_of(obj_store, store_addr):
        await obj_store.async_set(_other, label)
        _cross_stored.append(_other)
    try:
        _dom = hass.data.get(DOMAIN, {})
        _cache = _dom.get(DATA_OBJECT_HISTORY) or {}

        # Find the object in cache that matches the address we just labelled
        _target = _cache.get(addr) or _cache.get(store_addr)

        # If not found by direct key, search by exact key/canonical matches
        # FIRST across the whole cache, then fall back to all_addresses.
        # all_addresses can over-claim (merged-era sibling entries listed each
        # other's MACs) — an exact match must always win over a claimed MAC.
        if not _target:
            addr_upper = addr.upper()
            store_upper = store_addr.upper()
            for _key, _obj in _cache.items():
                if _key.upper() == addr_upper or _key.upper() == store_upper:
                    _target = _obj
                    break
                if _obj.get("canonical_id") == store_addr or _obj.get("canonical_id") == addr:
                    _target = _obj
                    break
        if not _target:
            addr_upper = addr.upper()
            for _key, _obj in _cache.items():
                if is_shared_id(hass, _key):
                    continue   # the pack from before it was told apart: no device, and it claims them all
                _all = _obj.get("all_addresses") or []
                if any(str(a).upper() == addr_upper for a in _all):
                    _target = _obj
                    break

        if _target:
            # Collect all stable keys for this device
            _keys_to_label: set[str] = set()

            # canonical_id (private_ble identity)
            _cid = _target.get("canonical_id")
            if _cid:
                _keys_to_label.add(_cid)

            # iBeacon key
            _ib_key = _target.get("key", "")
            if _ib_key and _ib_key.startswith("ibeacon:"):
                _keys_to_label.add(_ib_key)
                _keys_to_label.add(_ib_key.upper())

            # Build ibeacon key from metadata if available.
            # NEVER for split objects or factory-default UUIDs: the unsplit
            # group key is shared by every beacon in a multi-pack, so storing
            # a label under it stamps the whole pack with one beacon's name
            # (and resurrects the merged-ghost problem on every rename).
            _t_key = str(_target.get("key") or "")
            _t_is_split = _t_key.startswith("ibeacon:") and len(_t_key.split(":")) > 4
            _ib_uuid = _target.get("ibeacon_uuid")
            _uuid_is_default = str(_ib_uuid or "").lower() in _DEFAULT_IBEACON_UUIDS
            if _ib_uuid is not None and not _t_is_split and not _uuid_is_default:
                _ib_major = _target.get("ibeacon_major", 0)
                _ib_minor = _target.get("ibeacon_minor", 0)
                _ib_k = f"ibeacon:{_ib_uuid}:{_ib_major}:{_ib_minor}"
                _keys_to_label.add(_ib_k)
                _keys_to_label.add(_ib_k.upper())

            # Static MAC address (non-rotating — starts with non-random prefix)
            _obj_addr = _target.get("address", "")
            if _obj_addr and len(_obj_addr) == 17 and _obj_addr.count(":") == 5:
                # Only store under MAC if it's not a rotating random address
                _first_byte = int(_obj_addr[:2], 16) if _obj_addr[:2].replace(":", "") else 0
                if not (_first_byte & 0x02):  # bit 1 clear = globally unique (not random)
                    _keys_to_label.add(_obj_addr.upper())

            # Remove keys we already stored under
            _keys_to_label.discard(store_addr)
            _keys_to_label.discard(store_addr.upper() if store_addr == store_addr.upper() else store_addr)

            for _xk in _keys_to_label:
                if _xk and not obj_store.get(_xk):
                    await obj_store.async_set(_xk, label)
                    _cross_stored.append(_xk)

            if len(_cross_stored) > 1:
                # The count only: an IRK's id (irk:<hex>) is the phone's key, never logged.
                _LOGGER.info(
                    "object_label_set: cross-stored '%s' under %d keys",
                    label, len(_cross_stored),
                )
    except Exception as _xs_err:
        _quiet_error("ws_objects:label_set_cross")
        _LOGGER.debug("object_label_set cross-store: %s", _xs_err)

    # ── DeviceRegistry: persist label on stable padspan_id ──────────────
    _padspan_id = None
    try:
        from .const import DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg:
            # Resolve or create persistent device entry
            _kind = "ibeacon" if store_addr.startswith("ibeacon:") else "irk" if store_addr.startswith("irk:") else "mac"
            _padspan_id = _dev_reg.resolve_or_create(store_addr, kind=_kind, persist=True)

            # Link all known identities to this padspan_id
            if addr != store_addr:
                _ak = "ibeacon" if addr.startswith("ibeacon:") else "irk" if addr.startswith("irk:") else "mac"
                await _dev_reg.async_add_identity(_padspan_id, _ak, addr)
            for _xk in _cross_stored:
                if _xk != store_addr and _xk != addr:
                    _xkind = "ibeacon" if _xk.startswith("ibeacon:") else "irk" if _xk.startswith("irk:") else "mac"
                    await _dev_reg.async_add_identity(_padspan_id, _xkind, _xk)

            # Set the label on the padspan_id
            await _dev_reg.async_set_label(_padspan_id, label)
            _LOGGER.debug("DeviceRegistry: labeled '%s' (padspan_id=%s)", label, _padspan_id)
    except Exception as _dr_err:
        _quiet_error("ws_objects:label_set_registry")
        _LOGGER.debug("DeviceRegistry label_set: %s", _dr_err)

    # Warn when another DEVICE already uses this label.  Labels drive HA
    # entity/device naming downstream, so two devices sharing a label end
    # up merged into one HA device with doubled sensors.
    _dup_keys: list[str] = []
    try:
        _cross_set = {str(k).upper() for k in _cross_stored}
        for _ok, _oe in (obj_store.all() or {}).items():
            if str(_oe.get("label") or "").strip() == label and str(_ok).upper() not in _cross_set:
                _dup_keys.append(_ok)
    except Exception:
        _quiet_error("ws_objects:label_set_cross_keys")
        pass

    _result: dict[str, Any] = {
        "ok": True, "address": store_addr, "label": label,
        "cross_stored": _cross_stored,
        "padspan_id": _padspan_id,
    }
    if _dup_keys:
        _result["duplicate_label_keys"] = _dup_keys
        _result["warning"] = (
            f"Label '{label}' is already used by {len(_dup_keys)} other device(s). "
            "Devices sharing a label merge into one HA device — use unique names."
        )
    _invalidate_snapshot_cache(hass)
    return _result


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/object_label_delete",
        "address": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_object_label_delete(hass: HomeAssistant, connection, msg) -> None:
    """Remove the user label for a BLE MAC address."""
    obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
    if not obj_store:
        connection.send_error(msg["id"], "no_object_store", NOT_LOADED_MESSAGE)
        return
    addr = str(msg.get("address") or "").strip()
    # Only uppercase plain MAC addresses; leave ibeacon/irk keys as-is
    if len(addr) == 17 and addr.count(":") == 5:
        addr = addr.upper()
    # Resolve rotating MAC → canonical_id (same as label_set)
    if addr and len(addr) == 17 and addr.count(":") == 5 and not addr.startswith("irk:"):
        try:
            from .private_ble_resolver import get_resolver  # noqa: PLC0415
            resolver = await get_resolver(hass)
            resolved = resolver.resolve_address(addr)
            if resolved and resolved.get("canonical_id"):
                addr = resolved["canonical_id"]
        except Exception:
            _quiet_error("ws_objects:label_delete_resolver")
            pass
    if addr:
        # Get the label before deleting so we can find cross-stored copies
        _entry = obj_store.get(addr)
        _del_label = (_entry.get("label", "") if _entry else "").strip()
        _others = other_names_of(obj_store, addr)
        await obj_store.async_delete(addr)
        for _other in _others:
            await obj_store.async_delete(_other)

        # Also delete cross-stored copies under other identity keys
        _cross_deleted: list[str] = [addr]
        if _del_label:
            try:
                _all_labels = obj_store.all()
                for _key, _val in list(_all_labels.items()):
                    if _key == addr.upper() or _key == addr:
                        continue
                    if _val.get("label", "").strip() == _del_label:
                        # Verify it belongs to the same device by checking
                        # the object history cache for cross-references
                        _dom = hass.data.get(DOMAIN, {})
                        _cache = _dom.get(DATA_OBJECT_HISTORY) or {}
                        _obj_for_key = _cache.get(_key)
                        _obj_for_addr = _cache.get(addr)
                        # If both point to the same canonical_id or same
                        # ibeacon key, they're the same device
                        _same = False
                        if _obj_for_key and _obj_for_addr:
                            cid1 = _obj_for_key.get("canonical_id")
                            cid2 = _obj_for_addr.get("canonical_id")
                            if cid1 and cid2 and cid1 == cid2:
                                _same = True
                            k1 = _obj_for_key.get("key", "")
                            k2 = _obj_for_addr.get("key", "")
                            if k1 and k2 and k1 == k2:
                                _same = True
                        # Also same if one key is an ibeacon variant of the other
                        if _key.upper() == addr.upper():
                            _same = True
                        if _key.startswith("ibeacon:") or _key.startswith("IBEACON:"):
                            if addr.startswith("ibeacon:") or addr.startswith("IBEACON:"):
                                if _key.lower() == addr.lower():
                                    _same = True
                        if _same:
                            await obj_store.async_delete(_key)
                            _cross_deleted.append(_key)
            except Exception as _xd_err:
                _quiet_error("ws_objects:label_delete_cross")
                _LOGGER.debug("object_label_delete cross-delete: %s", _xd_err)

        # Clear identified/user_label from object history cache so the ghost
        # doesn't linger indefinitely after label deletion
        try:
            _dom = hass.data.get(DOMAIN, {})
            _hist_cache = _dom.get(DATA_OBJECT_HISTORY) or {}
            for _del_key in _cross_deleted:
                _hobj = _hist_cache.get(_del_key)
                if _hobj:
                    _hobj.pop("identified", None)
                    _hobj.pop("user_label", None)
            # Also scan cache for any entry with the deleted label
            if _del_label:
                for _hk, _hv in _hist_cache.items():
                    if _hv.get("user_label") == _del_label:
                        _hv.pop("identified", None)
                        _hv.pop("user_label", None)
        except Exception:
            _quiet_error("ws_objects:label_delete_stores")
            pass

    # ── DeviceRegistry: clear label on stable padspan_id ──────────────
    try:
        from .const import DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg and addr:
            for _pid in {_dev_reg.resolve(_k) for _k in (addr, *_others, own_address(addr)) if _k} - {None}:
                await _dev_reg.async_delete_label(_pid)
                _LOGGER.debug("DeviceRegistry: cleared label for %s (padspan_id=%s)", addr, _pid)
    except Exception as _dr_err:
        _quiet_error("ws_objects:label_delete_registry")
        _LOGGER.debug("DeviceRegistry label_delete: %s", _dr_err)

    _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"ok": True, "address": addr})


@websocket_api.websocket_command({"type": "padspan_ha/object_label_list"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_object_label_list(hass: HomeAssistant, connection, msg) -> None:
    """Return all stored object labels from ObjectStore + DeviceRegistry. While the names are not loaded (a start) it
    refuses (ws_common.loaded_or_refuse): an empty answer showed every named phone as one nobody tracks, and a Track
    from it wrote Home Assistant's name over the owner's. The device list loads after the names; until it does its
    part (registry_labels, which no view reads) is empty."""
    obj_store = loaded_or_refuse(hass, connection, msg, DATA_OBJECTS)
    if obj_store is None:
        return
    labels = obj_store.all()
    # Enrich with DeviceRegistry data
    _reg_labels = {}
    try:
        from .const import DATA_DEVICE_REGISTRY
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg:
            for pid, dev in _dev_reg.all_labeled().items():
                _reg_labels[pid] = {
                    "label": dev.get("label", ""),
                    "padspan_id": pid,
                    "identities": len(dev.get("identities", [])),
                    "source": "device_registry",
                }
    except Exception:
        _quiet_error("ws_objects:object_label_list")
        pass
    connection.send_result(msg["id"], {
        "labels": labels,
        "registry_labels": _reg_labels,
    })


@websocket_api.websocket_command({"type": "padspan_ha/findmy_unlink", "key": str, vol.Optional("address"): str})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_findmy_unlink(hass: HomeAssistant, connection, msg) -> None:
    """"Not this tag": undo a Find My tag's last address link (findmy.py
    FindMyBridge.unlink). `key` is the object's key (ble:<first address>) or
    its canonical_id. `address`: the address the person is looking at —
    only that one is unlinked (round 10)."""
    import time as _time  # noqa: PLC0415
    from .snapshot_builder import _FINDMY_STORE, _findmy_bridge, _findmy_forget_in_history  # noqa: PLC0415
    key = str(msg.get("key") or "").strip()
    if key.lower().startswith("ble:"):
        key = key[4:]
    key = key.upper()
    address = str(msg["address"]).upper() if msg.get("address") else None
    bridge = await _findmy_bridge(hass)
    tag = bridge.tags.get(key) or {}
    if address and tag.get("past") and tag.get("addr") != address:
        connection.send_error(msg["id"], "not_current",
                              "That isn't the address PadSpan links to this tag now — nothing was changed")
        return
    res = bridge.unlink(key, _time.time(), address)
    if res is None:
        connection.send_error(msg["id"], "not_linked", "That tag hasn't been carried to another address")
        return
    _findmy_forget_in_history(hass.data.get(DOMAIN, {}), key, res[0])
    _bump(hass, "findmy_not_this_tag")
    store = hass.data.get(DOMAIN, {}).get(_FINDMY_STORE)
    if store is not None:
        store.async_delay_save(bridge.to_state, 1)
    _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"unlinked": res[0], "back_to": res[1]})


async def _name_links_root(hass: HomeAssistant, msg: dict[str, Any]) -> tuple[Any, str]:
    """The screen's name links and the device's first address, from its row's key."""
    from .snapshot_builder import _label_links  # noqa: PLC0415
    key = str(msg.get("key") or "").strip().upper()
    return await _label_links(hass), key[4:] if key.startswith("BLE:") else key


def _name_links_saved(hass: HomeAssistant, links: Any) -> None:
    from .snapshot_builder import _label_links_save  # noqa: PLC0415
    _label_links_save(hass, links, 1)
    _invalidate_snapshot_cache(hass)


@websocket_api.websocket_command({"type": "padspan_ha/label_link_answer", "key": str, vol.Required("address"): str, vol.Required("same"): bool})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_label_link_answer(hass: HomeAssistant, connection, msg) -> None:
    """"This looks like <label>: same device?" answered (label_follow.py). Yes moves
    the name on screen and nothing else; No is remembered, and stops the questions
    about that device for a week."""
    import time as _time  # noqa: PLC0415
    links, root = await _name_links_root(hass, msg)
    if not links.answer(root, str(msg["address"]).upper(), msg["same"], _time.time()):
        connection.send_error(msg["id"], "not_open", "That question isn't open any more")
        return
    if msg["same"]:
        _bump(hass, "label_link_yes")
    else:
        _bump(hass, "label_link_no")
    _name_links_saved(hass, links)
    connection.send_result(msg["id"], {"same": msg["same"], "current": links.current(root)})


# What describe() reads from a snapshot object, and the kind of value each
# field holds there. The window sends the object back; a field of another kind
# is not one the snapshot made, and is left out.
_HOW_KNOWN_FIELDS: dict[str, type] = {
    "company_name": str, "maker_source": str, "service_owner": str, "maker_guess": str, "broadcast_name": str,
    "name": str, "user_label": str, "espresense_id": str, "private_ble_name": str, "kind": str, "entity_id": str,
    "address_type": str, "address": str, "device": dict, "manufacturer_data": dict, "service_data": dict,
    "service_uuids": list, "all_addresses": list,
}


@websocket_api.websocket_command({"type": "padspan_ha/device_how_known", vol.Required("object"): dict})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_device_how_known(hass: HomeAssistant, connection, msg) -> None:
    """The device window's "How we know": left off the snapshot, which goes to every
    screen every 5 s, and worked out from the fields the window already has."""
    st = hass.data[DOMAIN].get(DATA_SETTINGS)
    obj = {k: v for k, v in msg["object"].items() if isinstance(v, _HOW_KNOWN_FIELDS.get(k, ()))}
    # Enhanced security: a trimmed caller's message had its stand-ins turned back, and these fields are only echoed
    # into the sentence ("<maker>, from its company number."), so a stand-in put in one would come back as the real
    # value. Theirs are kept as the stand-ins they sent.
    # The same for every string at any depth (service_uuids, all_addresses, device), and the raw payload bytes are
    # left out: a trimmed screen is sent them empty, so the answer is the one it would have had.
    if trims_for(hass, connection):
        obj = await trimmed_for(hass, connection, obj)
        obj.pop("manufacturer_data", None)
        obj.pop("service_data", None)
    connection.send_result(msg["id"], {"how_known": _describe(obj, bool(st and st.get("apple_auto_classify")))["how_known"]})


@websocket_api.websocket_command({"type": "padspan_ha/label_link_undo", "key": str})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_label_link_undo(hass: HomeAssistant, connection, msg) -> None:
    """One click removes a link: the name goes back to the device's first address."""
    import time as _time  # noqa: PLC0415
    links, root = await _name_links_root(hass, msg)
    if not links.undo(root, _time.time()):
        connection.send_error(msg["id"], "not_linked", "That device isn't linked to another address")
        return
    _bump(hass, "label_link_undone")
    _name_links_saved(hass, links)
    connection.send_result(msg["id"], {"current": root})


@websocket_api.websocket_command({"type": "padspan_ha/label_link_hint_off", "key": id_text})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_label_link_hint_off(hass: HomeAssistant, connection, msg) -> None:
    """The pointer to a device's IRK, dismissed for good."""
    links, root = await _name_links_root(hass, msg)
    links.dismiss_hint(root)
    _name_links_saved(hass, links)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({"type": "padspan_ha/objects_clear_history"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_objects_clear_history(hass: HomeAssistant, connection, msg) -> None:
    """Purge untagged/unfollowed objects from the 7-day history cache.

    WHY: Over time the cache accumulates hundreds of transient neighbour
    devices.  This lets the user declutter without losing their labelled
    or followed devices.  Tagged and followed objects are always preserved.
    Forces an immediate disk save so the purge survives restarts.
    """
    _dom = hass.data.get(DOMAIN, {})
    _cache: dict | None = _dom.get(DATA_OBJECT_HISTORY)
    if not _cache:
        connection.send_result(msg["id"], {"ok": True, "removed": 0, "kept": 0})
        return

    obj_store = _dom.get(DATA_OBJECTS)
    labelled_keys: set[str] = set()
    if obj_store:
        for addr, entry in (obj_store.all() or {}).items():
            if entry.get("label"):
                labelled_keys.add(addr)

    # Also preserve followed objects
    followed_set: set[str] = set()
    st = _dom.get(DATA_SETTINGS)
    if st:
        for fa in (st.data.get("followed_addrs") or []):
            followed_set.add(str(fa).upper())

    # What the snapshot remembered about the rows (snapshot_builder): gone with them.
    from .snapshot_builder import forget_history_memos  # noqa: PLC0415
    forget_history_memos(_dom)
    removed = 0
    kept = 0
    for key in list(_cache.keys()):
        cached = _cache[key]
        has_label = cached.get("user_label") or key in labelled_keys
        addr = (cached.get("address") or "").upper()
        if addr and addr in labelled_keys:
            has_label = True
        # Also keep if followed
        if not has_label:
            ck = key.upper()
            if ck in followed_set or addr in followed_set:
                has_label = True
        if has_label:
            kept += 1
        else:
            del _cache[key]
            removed += 1

    # Force immediate save
    from homeassistant.helpers.storage import Store as _Store
    _hist_store = _dom.get("_obj_hist_store")
    if _hist_store is None:
        _hist_store = _Store(hass, 1, OBJECT_HISTORY_STORE_KEY)
        _dom["_obj_hist_store"] = _hist_store
    _save_data = {}
    for _k, _v in _cache.items():
        _sv = dict(_v)
        _sv.pop("_smoothed", None)
        _sv.pop("_stale", None)
        _save_data[_k] = _sv
    await _hist_store.async_save(_save_data)

    _LOGGER.info("Object history cleared: removed %d, kept %d tagged", removed, kept)
    _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"ok": True, "removed": removed, "kept": kept})
