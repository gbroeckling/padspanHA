# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for HA Companion App phone discovery and follow.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
import re
import voluptuous as vol
from typing import Any
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.util import slugify
from .const import (
    refusal,
    DOMAIN,
    DATA_SETTINGS,
    DATA_OBJECTS,
)
from .bluetooth_live import get_bluetooth_live
from .quiet_errors import note as _quiet_error


def _is_ble_transmitter(entry: Any) -> bool:
    """A Companion App phone's BLE Transmitter sensor: platform mobile_app,
    a sensor, named *ble_transmitter* — the same rule companion_discover
    uses to find it. The only entity companion_follow may enable."""
    eid = str(getattr(entry, "entity_id", "") or "")
    return (getattr(entry, "platform", None) == "mobile_app"
            and eid.startswith("sensor.") and "ble_transmitter" in eid)


def transmitter_ibeacon(attrs: Any, state: Any = "") -> tuple[str, int, int, str]:
    """The iBeacon a Companion App BLE Transmitter sensor says its phone
    sends: (UUID as given, Major, Minor, the combined id it was read from).

    The app gives it as separate UUID / Major / Minor attributes (most
    reliable; capitalised or not), or as one combined "transmitting_id" /
    "id" attribute, or the state itself. Formats seen in the wild:
      Dashes:      "XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX-Major-Minor"
      Underscores: "XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX_Major_Minor"
    A standard UUID is exactly 36 chars (8-4-4-4-12); if the string is
    longer, the suffix holds Major/Minor. The UUID is "" when there is none.
    Separate Major / Minor that are not numbers raise TypeError or
    ValueError. The one reading of it: companion_discover and
    presence_rules.phone_app_beacons both use it."""
    attrs = attrs or {}
    if attrs.get("UUID") or attrs.get("uuid"):
        return (str(attrs.get("UUID") or attrs.get("uuid") or ""),
                int(attrs.get("Major", attrs.get("major", 0))),
                int(attrs.get("Minor", attrs.get("minor", 0))), "")
    transmitting_id = str(attrs.get("transmitting_id") or attrs.get("id") or "")
    if not transmitting_id and state and len(str(state)) > 30:
        transmitting_id = str(state)
    tid = transmitting_id.strip()
    nums = re.findall(r"\d+", tid[36:]) if len(tid) > 36 else []   # e.g. "_100_40004" or "-100-40004"
    if not nums:
        return tid, 0, 0, transmitting_id
    return tid[:36], int(nums[0]), int(nums[1]) if len(nums) > 1 else 0, transmitting_id


def _alnum(s: Any) -> str:
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum())


def _name_key(s: Any) -> str:
    """A phone's name as Home Assistant spells it in the phone's notify service: slugified, letters and digits
    only ("Zoë's Pixel" and mobile_app_zoe_s_pixel are both "zoespixel", "Телефон" is "telefon"). A name
    with no letter or digit has none."""
    s = str(s or "")
    return _alnum(slugify(s)) if _alnum(s) else ""


def _notify_service_device(hass: HomeAssistant, dev_reg: Any, svc_name: str) -> Any:
    """The Home Assistant device a mobile_app_<name> notify service sends to, from the Companion app's own
    registration: Home Assistant names the service slugify("mobile_app_" + the registration's device_name), and
    the registration's config entry holds its one device (identifier ("mobile_app", its device_id)). None when no
    registration, or more than one, names this service (two phones registered with one name share one service)."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    found = []
    for entry in hass.config_entries.async_entries("mobile_app"):
        data = getattr(entry, "data", None) or {}
        if data.get("device_name") and slugify(f"mobile_app_{data['device_name']}") == svc_name:
            found.append((entry, data.get("device_id")))
    if len(found) != 1:
        return None
    entry, app_id = found[0]
    devs = list(dr.async_entries_for_config_entry(dev_reg, entry.entry_id))
    mine = [d for d in devs if ("mobile_app", app_id) in (getattr(d, "identifiers", None) or set())] or devs
    return mine[0] if len(mine) == 1 else None


async def _phone_canonical_ids(hass: HomeAssistant, follow_key: str, obj_store: Any, label: str) -> list[str]:
    """The IRK identity keys companion_follow labelled for this phone (see unfollow)."""
    found: list[str] = []
    try:
        resolver = await _get_ble_resolver(hass)
        ble_snap = get_bluetooth_live(hass).get_snapshot(max_ads=2000, max_age_s=600)
        for ad in (ble_snap.get("advertisements") or []):
            ib = resolver.parse_ibeacon(ad.get("manufacturer_data") or {})
            if not ib or f"ibeacon:{ib['uuid']}:{ib['major']}:{ib['minor']}".upper() != follow_key:
                continue
            resolved = resolver.resolve_address(str(ad.get("address") or "").upper())
            if resolved and resolved.get("canonical_id"):
                found.append(str(resolved["canonical_id"]))
            break
    except Exception:
        _quiet_error("ws_companion:phone_ids_resolver")
        pass
    if not found and label:
        try:
            same = [k for k, v in (obj_store.all() or {}).items()
                    if str(k).lower().startswith("irk:")
                    and str((v or {}).get("label") or "").strip() == label]
            if len(same) == 1:
                found = same
        except Exception:
            _quiet_error("ws_companion:phone_ids_labels")
            pass
    return found


def mobile_app_notify_service(hass: HomeAssistant, device: Any) -> str | None:
    """The notify service the Companion App registered for this phone, from
    the services that exist. The app names it mobile_app_<slugified device
    name>; the device's ("mobile_app", id) identifier is the app's own random
    device id, not that slug. Tried first, the identifier always gave a
    target — so the name was never tried, the command went to a service that
    does not exist, and the BLE Transmitter never turned on. Names are
    compared as Home Assistant spells them in the service (_name_key), so
    "'", "-" or a letter it writes in plain ASCII ("ë") cannot miss."""
    try:
        svcs = [s for s in hass.services.async_services().get("notify", {})
                if isinstance(s, str) and s.startswith("mobile_app_")]
    except Exception:
        _quiet_error("ws_companion:mobile_app_notify_service")
        return None
    ids = {f"mobile_app_{i[1]}" for i in (device.identifiers or set())
           if isinstance(i, tuple) and len(i) == 2 and i[0] == "mobile_app"}
    for s in svcs:
        if s in ids:
            return s
    want = {_name_key(getattr(device, "name", "")), _name_key(getattr(device, "name_by_user", ""))} - {""}
    for s in svcs:
        if _name_key(s[len("mobile_app_"):]) in want:
            return s
    return None


# ── Whose phone, and its key ──────────────────────────────────────────────────
# A phone row counts as tracked by its key only through a key tied to THAT
# phone: one saved from its own row on the Overview, or from the key reader's
# steps its Setup opened. irk_add keeps the phone's Home Assistant device id on
# the key's own record (settings.irk_devices, `device_id`), so the tie goes
# when the key is removed. Never a person's carries alone, never a label
# alone (an iPhone and its owner's Watch; two phones both called "iPhone").
# Keys saved before have no tie, and those rows read exactly as they always
# did (the name match in the first two tiers, nothing more). `person` is only
# what the key reader's steps fill in for whose it is.

def person_for_trackers(trackers: set[str] | list[str], persons: dict[str, list[str]]) -> str:
    """The person (person.*) whose device_trackers include one of `trackers`;
    "" when none does, or when more than one does (no guess)."""
    mine = set(trackers or ())
    hits = sorted(p for p, dts in (persons or {}).items() if mine & set(dts or ()))
    return hits[0] if len(hits) == 1 else ""


def phone_key(device_id: str, irk_devices: list[dict], known: set[str]) -> str:
    """The canonical id of the key saved for this phone (its record's
    device_id), while the resolver still holds it; else "". Of several (the
    phone captured again, or an older key tied later), the most recent tie
    (`tied_at`), then the later record."""
    if not device_id:
        return ""
    best, best_at = "", None
    for pos, rec in enumerate(irk_devices or []):
        if not (isinstance(rec, dict) and rec.get("device_id") == device_id):
            continue
        cid = "irk:" + str(rec.get("irk_hex") or "").lower()
        if cid not in known:
            continue
        try:
            at = (float(rec.get("tied_at") or 0), pos)
        except (TypeError, ValueError):
            at = (0.0, pos)
        if best_at is None or at > best_at:
            best, best_at = cid, at
    return best


def _name_matched_key(devices: list[dict], device_name: str) -> str:
    """The first key whose name holds the phone's name or is held by it (the
    rule the first two discovery tiers always had)."""
    dn = str(device_name or "").lower()
    for d in devices or []:
        n = str(d.get("name") or "").lower()
        if dn in n or n in dn:
            return str(d.get("canonical_id") or "")
    return ""


async def _link_phone_keys(hass: HomeAssistant, ent_reg: Any, phones: list[dict[str, Any]]) -> None:
    """Add `person` and `key_via` to each phone; a key tied to it marks it tracked.
    Never raises: the phone list goes out as it is whatever happens here."""
    try:
        try:
            known = {str(d.get("canonical_id") or "").lower() for d in (await _get_ble_resolver(hass))._devices}
        except Exception:
            _quiet_error("ws_companion:link_resolver")
            known = set()
        try:
            _pstates = list(hass.states.async_all("person"))
            persons = {s.entity_id: list((s.attributes or {}).get("device_trackers") or []) for s in _pstates}
            person_names = {s.entity_id: str((s.attributes or {}).get("friendly_name") or "") for s in _pstates}
        except Exception:
            _quiet_error("ws_companion:link_persons")
            persons, person_names = {}, {}
        from .apple_models import marketing_name  # noqa: PLC0415
        trackers: dict[str, set[str]] = {}
        for e in ent_reg.entities.values():
            if str(e.entity_id).startswith("device_tracker.") and getattr(e, "device_id", None):
                trackers.setdefault(e.device_id, set()).add(e.entity_id)
        # The store itself: _get_settings (for a caller) leaves the keys out of irk_devices.
        _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        irk_devices = list(((_st.data if _st else None) or {}).get("irk_devices") or [])
        for p in phones:
            p["person"] = person_for_trackers(trackers.get(p.get("device_id") or "", set()), persons)
            # Whose it is and what it is, in words: a phone that calls itself just "iPhone" said neither.
            p["person_name"] = person_names.get(p["person"], "") if p["person"] else ""
            p["model_name"] = marketing_name(p.get("model")) or str(p.get("model") or "")
            cid = phone_key(p.get("device_id") or "", irk_devices, known)
            if cid:
                p["has_irk"], p["irk_canonical"], p["key_via"] = True, cid, "phone"
            else:
                p["key_via"] = ""
    except Exception:
        _quiet_error("ws_companion:link_phone_keys")


@websocket_api.websocket_command({"type": "padspan_ha/my_apple_devices"})
@websocket_api.async_response
async def ws_my_apple_devices(hass: HomeAssistant, connection, msg) -> None:
    """The signed-in user's own iPhones and iPads, from the Companion app
    registrations they made (each mobile_app entry holds the user_id that
    registered it), with whether each has LiDAR (apple_models.lidar: True,
    False, or None when not known). Only this user's devices, only their name
    and model: the room-scan walk-through says up front which can scan."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    from .apple_models import is_apple_handheld, lidar, marketing_name  # noqa: PLC0415
    uid = getattr(getattr(connection, "user", None), "id", None)
    out: list[dict[str, Any]] = []
    try:
        dev_reg = dr.async_get(hass)
        for entry in hass.config_entries.async_entries("mobile_app"):
            data = entry.data or {}
            if not uid or data.get("user_id") != uid:
                continue
            models = [(d.name_by_user or d.name or "", d.model or "")
                      for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id)]
            for name, model in models or [(str(data.get("device_name") or ""), str(data.get("model") or ""))]:
                if not is_apple_handheld(model):
                    continue
                out.append({"name": name or str(data.get("device_name") or ""), "model": model,
                            "model_name": marketing_name(model), "lidar": lidar(model)})
    except Exception:
        _quiet_error("ws_companion:my_apple_devices")
    connection.send_result(msg["id"], {"devices": out})
from .private_ble_resolver import PrivateBLEResolver, get_resolver as _get_ble_resolver
from .util import ha_device_config_entries, ha_devices
from .ws_common import admin_if_enhanced_security, trim_if_enhanced_security, _get_settings, _is_rpa_addr, id_text, name_text

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command({"type": "padspan_ha/companion_discover"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_companion_discover(hass: HomeAssistant, connection, msg) -> None:
    """Discover HA Companion App phones that have BLE Transmitter enabled.

    Returns a list of phones with their iBeacon UUID, visibility status,
    IRK availability, and whether they're already followed.  Disabled
    sensors are included so the UI can prompt the user to enable them.

    Six discovery tiers run in cascade, each only attempted if the previous
    ones found nothing: entity registry (BLE Transmitter sensors — the
    normal case) -> device registry (catches Android, which never registers
    a disabled sensor at all) -> notify.mobile_app_* services (created the
    moment the Companion App registers, even with every sensor disabled) ->
    device_tracker.* entities (also always present) -> mobile_app webhook
    storage -> a broad phone-model-name device search plus a raw live-BLE
    iBeacon scan as the last resort. No single HA API reliably reports "the
    Companion App is installed but its BLE sensor is off" across both iOS
    and Android, so this widens the net rather than picking one that misses
    real phones on one platform. Every tier's own reasoning is at its own
    section comment below; this is the reason there are six of them.
    """
    try:
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        phones: list[dict[str, Any]] = []

        def _listed(device_id: str, name: str) -> bool:
            """One row per phone, whichever tier finds it next. Two rows that
            each have a Home Assistant device are the same phone only when it is
            the same device: two people's phones both called "iPhone" are two.
            Where a row has no device (a notify service no registration names,
            a webhook, an entity with no device), the same name as Home
            Assistant spells it in a service (_name_key: mobile_app_alex_s_pixel_8,
            "Alex's Pixel 8"; px30_evb). Each tier compared names its own way
            (lowercase against the letters-only set), so a phone with a space or
            "_" in its name came back from its device_tracker as a second,
            untracked row."""
            n = _name_key(name)
            for p in phones:
                if device_id and p.get("device_id"):
                    if p["device_id"] == device_id:
                        return True
                elif n and _name_key(p.get("device_name")) == n:
                    return True
            return False

        # Collect debug info about what mobile_app entities exist
        _debug_mobile_entities: list[str] = []
        _debug_ble_candidates: list[str] = []
        _debug_platforms: dict[str, int] = {}
        _debug_ble_any: list[str] = []  # BLE-related entities on ANY platform

        # Find all BLE transmitter sensor entities from mobile_app
        for entity in ent_reg.entities.values():
            # Track all platforms for debug
            _debug_platforms[entity.platform] = _debug_platforms.get(entity.platform, 0) + 1
            # Catch BLE-related entities on ANY platform
            _eid_lower = entity.entity_id.lower()
            if ("ble" in _eid_lower or "transmit" in _eid_lower or "beacon" in _eid_lower) and len(_debug_ble_any) < 20:
                _debug_ble_any.append(f"{entity.entity_id} (platform={entity.platform})")

            if entity.platform != "mobile_app":
                continue
            _debug_mobile_entities.append(entity.entity_id)
            eid = entity.entity_id
            if "ble_transmitter" not in eid:
                # Also check for BLE-related entities with different naming
                if "ble" in _eid_lower or "bluetooth" in _eid_lower or "transmit" in _eid_lower or "beacon" in _eid_lower:
                    _debug_ble_candidates.append(eid)
                continue

            # Read entity state — the state or attributes contain the transmitting UUID
            state_obj = hass.states.get(eid)
            is_disabled = entity.disabled_by is not None

            # Disabled entities have no state in HA.  Still show them in the
            # discovery list so the UI can prompt the user to enable them
            # (common on iOS where BLE Transmitter is disabled by default).
            if not state_obj and not is_disabled:
                continue

            attrs = (state_obj.attributes or {}) if state_obj else {}
            _LOGGER.debug(
                "companion_discover: %s state=%r disabled=%s attrs=%s",
                eid, state_obj.state if state_obj else "(no state)", is_disabled,
                {k: str(v)[:80] for k, v in attrs.items()},
            )

            # Companion App stores UUID, Major, Minor in separate attributes
            # or as a combined "transmitting_id" / "id" / the state itself
            # (transmitter_ibeacon). One phone's Major/Minor that is not a
            # number (None, "", a word) used to fail the whole discovery, so
            # no phone was listed at all. Skip it here, as one with no UUID is
            # (the later scans list it with no key): read as 0 it would be
            # followed under a key it never sends.
            try:
                uuid_attr, major, minor, transmitting_id = transmitter_ibeacon(
                    attrs, state_obj.state if state_obj else "")
            except (TypeError, ValueError):
                from .telemetry import bump  # noqa: PLC0415
                bump(hass, "companion_ids_unreadable")
                _LOGGER.debug("companion_discover: %s — Major/Minor not numbers, skipping", eid)
                continue

            # Disabled entities (common on iOS) — show in list so user can enable
            if is_disabled:
                device_name = ""
                if entity.device_id:
                    from homeassistant.helpers import device_registry as dr
                    dev_reg = dr.async_get(hass)
                    device = dev_reg.async_get(entity.device_id)
                    if device:
                        device_name = device.name or device.name_by_user or ""
                if not device_name:
                    device_name = eid.replace("sensor.", "").replace("_ble_transmitter", "").replace("_", " ").title()
                phones.append({
                    "entity_id": eid,
                    "device_name": device_name,
                    "uuid": "",
                    "major": 0,
                    "minor": 0,
                    "ibeacon_key": "",
                    "transmitting_id": "",
                    "is_transmitting": False,
                    "is_visible": False,
                    "is_followed": False,
                    "is_disabled": True,
                    "existing_label": "",
                    "state": "disabled",
                    "attributes": {},
                    "device_id": entity.device_id or "",
                    "has_irk": False,
                    "irk_canonical": "",
                })
                continue

            if not uuid_attr:
                _LOGGER.debug("companion_discover: %s — no UUID found, skipping", eid)
                continue

            # Normalise UUID to lowercase with dashes
            uuid_clean = uuid_attr.lower().strip().replace(" ", "")
            if len(uuid_clean) == 32:
                uuid_clean = f"{uuid_clean[:8]}-{uuid_clean[8:12]}-{uuid_clean[12:16]}-{uuid_clean[16:20]}-{uuid_clean[20:]}"

            # Get device name from the parent device
            device_name = ""
            if entity.device_id:
                from homeassistant.helpers import device_registry as dr
                dev_reg = dr.async_get(hass)
                device = dev_reg.async_get(entity.device_id)
                if device:
                    device_name = device.name or device.name_by_user or ""

            if not device_name:
                device_name = eid.replace("sensor.", "").replace("_ble_transmitter", "").replace("_", " ").title()

            # Build the iBeacon key that PadspanHA would use
            ibeacon_key = f"ibeacon:{uuid_clean}:{major}:{minor}"

            # Check if this phone is already labelled/followed
            obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
            existing_label = ""
            if obj_store:
                entry = obj_store.get(ibeacon_key)
                if entry:
                    existing_label = entry.get("label", "")

            settings = _get_settings(hass)
            followed = settings.get("followed_addrs") or []
            is_followed = ibeacon_key in followed or ibeacon_key.upper() in [f.upper() for f in followed]

            # Check if the phone is currently visible in BLE.
            # Method 1: iBeacon advertisement matches UUID:major:minor.
            # Method 2: Any RPA resolves via IRK to a device matching this phone.
            is_visible = False
            has_irk = False
            irk_canonical = ""
            _vis_scanner_count = 0
            _vis_rssi = None
            try:
                ble_live = get_bluetooth_live(hass)
                ble_snap = ble_live.get_snapshot(max_ads=2000, max_age_s=600)
                _irk_resolver = await _get_ble_resolver(hass)
                from .private_ble_resolver import PrivateBLEResolver

                # First check: does the resolver have an IRK device matching
                # this phone's name?  This works even without any live ads.
                irk_canonical = _name_matched_key(_irk_resolver._devices, device_name)
                has_irk = bool(irk_canonical)

                # Scan all BLE advertisements for this phone
                _irk_match_cid = irk_canonical  # canonical_id to match for IRK visibility
                for ad in (ble_snap.get("advertisements") or []):
                    ad_addr = (ad.get("address") or "").upper()
                    mfr = ad.get("manufacturer_data") or {}
                    parsed = PrivateBLEResolver.parse_ibeacon(mfr)
                    # iBeacon match
                    if parsed and parsed["uuid"].lower() == uuid_clean and parsed["major"] == major and parsed["minor"] == minor:
                        is_visible = True
                        # Also check IRK on this specific ad
                        if not has_irk and _is_rpa_addr(ad_addr):
                            _irk_res = _irk_resolver.resolve_address(ad_addr)
                            if _irk_res and _irk_res.get("canonical_id"):
                                has_irk = True
                                irk_canonical = _irk_res["canonical_id"]
                                _irk_match_cid = irk_canonical
                        continue
                    # IRK-only match: RPA resolves to the same canonical_id
                    if _irk_match_cid and _is_rpa_addr(ad_addr):
                        _irk_res = _irk_resolver.resolve_address(ad_addr)
                        if _irk_res and _irk_res.get("canonical_id") == _irk_match_cid:
                            is_visible = True
                            _rssi = ad.get("rssi")
                            if _rssi is not None and (_vis_rssi is None or _rssi > _vis_rssi):
                                _vis_rssi = _rssi
                            _vis_scanner_count += 1
            except Exception:
                _quiet_error("ws_companion:discover_ble")
                pass

            phones.append({
                "entity_id": eid,
                "device_name": device_name,
                "uuid": uuid_clean,
                "major": major,
                "minor": minor,
                "ibeacon_key": ibeacon_key,
                "transmitting_id": transmitting_id,
                "is_transmitting": state_obj.state not in ("unavailable", "unknown", "off", ""),
                "is_visible": is_visible,
                "is_followed": is_followed,
                "is_disabled": False,
                "existing_label": existing_label,
                "state": state_obj.state,
                "attributes": {k: str(v) for k, v in attrs.items()},
                "device_id": entity.device_id or "",
                "has_irk": has_irk,
                "irk_canonical": irk_canonical,
            })

        # ── Device-registry fallback ──────────────────────────────────────
        # On Android, disabled sensors are never registered in the entity
        # registry.  The device registry always has the phone though.
        # Find mobile_app devices that have NO BLE transmitter entity and
        # surface them so the UI can tell the user to enable the sensor.
        _debug_devices: list[dict] = []
        _phones_entity_ids = {p["entity_id"] for p in phones}
        try:
            from homeassistant.helpers import device_registry as dr
            dev_reg = dr.async_get(hass)
            for entry in hass.config_entries.async_entries("mobile_app"):
                for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
                    device_name = device.name or device.name_by_user or ""
                    _debug_devices.append({
                        "device_id": device.id,
                        "name": device_name,
                        "model": device.model or "",
                        "manufacturer": device.manufacturer or "",
                    })
                    # Already listed by its BLE transmitter entity (or another entry's device)
                    if _listed(device.id, device_name):
                        continue
                    # No BLE transmitter entity — phone is registered but sensor
                    # is not enabled.  Show it so the UI can prompt the user.
                    # Check if phone has IRK by name match
                    _fb_irk_cid = ""
                    try:
                        _fb_resolver = await _get_ble_resolver(hass)
                        _fb_irk_cid = _name_matched_key(_fb_resolver._devices, device_name)
                    except Exception:
                        _quiet_error("ws_companion:discover_resolver")
                        pass
                    phones.append({
                        "entity_id": "",
                        "device_name": device_name,
                        "uuid": "",
                        "major": 0,
                        "minor": 0,
                        "ibeacon_key": "",
                        "transmitting_id": "",
                        "is_transmitting": False,
                        "is_visible": False,
                        "is_followed": False,
                        "is_disabled": False,
                        "existing_label": "",
                        "state": "sensor_not_registered",
                        "attributes": {},
                        "device_id": device.id,
                        "model": device.model or "",
                        "manufacturer": device.manufacturer or "",
                        "has_irk": bool(_fb_irk_cid),
                        "irk_canonical": _fb_irk_cid,
                    })
        except Exception as e:
            _quiet_error("ws_companion:discover_devices")
            _LOGGER.debug("companion_discover device-registry scan: %s", e)

        # ── Notify-service discovery ──────────────────────────────────────
        # notify.mobile_app_<name> services are ALWAYS created when the
        # Companion App registers, even if all sensors are disabled and
        # no entities exist.  This is the most reliable indicator.
        _debug_notify_services: list[str] = []
        # Its device from the Companion app's registration (_notify_service_device),
        # else its name as Home Assistant spells it (_listed): the service is the
        # SLUGIFIED name ("Alex's Pixel 8" -> mobile_app_alex_s_pixel_8), so a
        # lowercase compare never matched an apostrophe or a hyphen, and the phone
        # was listed twice — once as "sensor not registered".
        try:
            all_services = hass.services.async_services()
            notify_svcs = all_services.get("notify", {})
            for svc_name in notify_svcs:
                if svc_name.startswith("mobile_app_"):
                    _debug_notify_services.append(svc_name)
                    # Derive a human-readable device name
                    dev_slug = svc_name[len("mobile_app_"):]
                    dev_name = dev_slug.replace("_", " ").title()
                    _dev_model = ""
                    _dev_manufacturer = ""
                    _dev_id = ""
                    try:
                        from homeassistant.helpers import device_registry as dr
                        device = _notify_service_device(hass, dr.async_get(hass), svc_name)
                        if device:
                            dev_name = device.name or device.name_by_user or dev_name
                            _dev_model = device.model or ""
                            _dev_manufacturer = device.manufacturer or ""
                            _dev_id = device.id
                    except Exception:
                        _quiet_error("ws_companion:discover_device_lookup")
                        pass
                    if _listed(_dev_id, dev_slug):
                        continue  # already found via entity/device registry
                    phones.append({
                        "entity_id": "",
                        "device_name": dev_name,
                        "uuid": "",
                        "major": 0,
                        "minor": 0,
                        "ibeacon_key": "",
                        "transmitting_id": "",
                        "is_transmitting": False,
                        "is_visible": False,
                        "is_followed": False,
                        "is_disabled": False,
                        "existing_label": "",
                        "state": "sensor_not_registered",
                        "attributes": {},
                        "device_id": _dev_id,
                        "model": _dev_model,
                        "manufacturer": _dev_manufacturer,
                        "found_via": "notify_service",
                        "has_irk": False,
                        "irk_canonical": "",
                    })
        except Exception as e:
            _quiet_error("ws_companion:discover_notify")
            _LOGGER.debug("companion_discover notify scan: %s", e)

        # ── Device-tracker entity discovery ───────────────────────────────
        # device_tracker.* entities from mobile_app always exist even when
        # all sensors are disabled.  They track the phone's GPS location.
        _debug_device_trackers: list[str] = []
        try:
            for entity in ent_reg.entities.values():
                if entity.platform != "mobile_app":
                    continue
                if not entity.entity_id.startswith("device_tracker."):
                    continue
                _debug_device_trackers.append(entity.entity_id)
                # Derive device name from the entity
                dev_name = ""
                if entity.device_id:
                    from homeassistant.helpers import device_registry as dr
                    dev_reg = dr.async_get(hass)
                    device = dev_reg.async_get(entity.device_id)
                    if device:
                        dev_name = device.name or device.name_by_user or ""
                if not dev_name:
                    dev_name = entity.entity_id.replace("device_tracker.", "").replace("_", " ").title()
                if _listed(entity.device_id or "", dev_name):
                    continue  # already found
                phones.append({
                    "entity_id": entity.entity_id,
                    "device_name": dev_name,
                    "uuid": "",
                    "major": 0,
                    "minor": 0,
                    "ibeacon_key": "",
                    "transmitting_id": "",
                    "is_transmitting": False,
                    "is_visible": False,
                    "is_followed": False,
                    "is_disabled": entity.disabled_by is not None,
                    "existing_label": "",
                    "state": "sensor_not_registered",
                    "attributes": {},
                    "device_id": entity.device_id or "",
                    "model": "",
                    "manufacturer": "",
                    "found_via": "device_tracker",
                    "has_irk": False,
                    "irk_canonical": "",
                })
        except Exception as e:
            _quiet_error("ws_companion:discover_entities")
            _LOGGER.debug("companion_discover device-tracker scan: %s", e)

        # ── Webhook / hass.data discovery ─────────────────────────────────
        # The mobile_app integration stores webhook registrations in
        # hass.data["mobile_app"].  This exists even with zero entities.
        _debug_webhooks: list[dict] = []
        try:
            mobile_data = hass.data.get("mobile_app")
            if mobile_data and isinstance(mobile_data, dict):
                # mobile_app stores registrations keyed by webhook_id
                for wh_key, wh_val in mobile_data.items():
                    if isinstance(wh_val, dict):
                        wh_name = wh_val.get("device_name") or wh_val.get("name") or ""
                        _debug_webhooks.append({
                            "webhook_id": str(wh_key)[:12],
                            "device_name": wh_name,
                            "os_name": wh_val.get("os_name", ""),
                            "os_version": wh_val.get("os_version", ""),
                            "app_version": wh_val.get("app_version", ""),
                            "model": wh_val.get("model", ""),
                            "manufacturer": wh_val.get("manufacturer", ""),
                        })
                        if wh_name and not _listed("", wh_name):
                            phones.append({
                                "entity_id": "",
                                "device_name": wh_name,
                                "uuid": "",
                                "major": 0,
                                "minor": 0,
                                "ibeacon_key": "",
                                "transmitting_id": "",
                                "is_transmitting": False,
                                "is_visible": False,
                                "is_followed": False,
                                "is_disabled": False,
                                "existing_label": "",
                                "state": "sensor_not_registered",
                                "attributes": {},
                                "device_id": "",
                                "model": wh_val.get("model", ""),
                                "manufacturer": wh_val.get("manufacturer", ""),
                                "found_via": "webhook",
                                "has_irk": False,
                                "irk_canonical": "",
                            })
            # Also try the mobile_app "registrations" storage key
            mobile_reg = hass.data.get("mobile_app_registrations")
            if mobile_reg and isinstance(mobile_reg, dict):
                for rk, rv in mobile_reg.items():
                    if isinstance(rv, dict):
                        _debug_webhooks.append({
                            "reg_key": str(rk)[:12],
                            "device_name": rv.get("device_name", ""),
                            "os_name": rv.get("os_name", ""),
                        })
        except Exception as e:
            _quiet_error("ws_companion:discover_webhooks")
            _LOGGER.debug("companion_discover webhook scan: %s", e)

        # Sort platforms by count descending, top 20
        _sorted_plats = dict(sorted(_debug_platforms.items(), key=lambda x: -x[1])[:20])

        # Check if mobile_app integration is actually loaded in HA
        _mobile_app_loaded = "mobile_app" in hass.config.components
        _mobile_app_entries = len(hass.config_entries.async_entries("mobile_app"))

        # ── Broad device search ───────────────────────────────────────────
        # If no phones found via mobile_app, look for phone-like devices
        # across ALL integrations (the phone might be registered differently).
        _debug_all_phone_devices: list[dict] = []
        _debug_all_config_entries: list[dict] = []
        if not phones:
            try:
                from homeassistant.helpers import device_registry as dr
                dev_reg = dr.async_get(hass)

                # Log all config entries so we can see what integrations exist. An entry's title only to an
                # administrator: Home Assistant shows config entries to no one else, and some titles are an address
                # (Google Mail's is its account).
                _admin = getattr(getattr(connection, "user", None), "is_admin", False) is True
                for ce in hass.config_entries.async_entries():
                    _debug_all_config_entries.append({
                        "domain": ce.domain,
                        **({"title": ce.title} if _admin else {}),
                        "entry_id": ce.entry_id[:8],
                    })

                # Search ALL devices for phone-like entries
                _phone_hints = {"phone", "mobile", "android", "iphone", "pixel",
                                "samsung", "galaxy", "oneplus", "xiaomi", "huawei",
                                "companion", "app"}
                for device in ha_devices(dev_reg):
                    name_lower = ((device.name or "") + " " + (device.name_by_user or "") +
                                  " " + (device.model or "") + " " + (device.manufacturer or "")).lower()
                    if any(h in name_lower for h in _phone_hints):
                        # Find which config entry this device belongs to
                        domains = []
                        for ce_id in ha_device_config_entries(device):
                            ce = hass.config_entries.async_get_entry(ce_id)
                            if ce:
                                domains.append(ce.domain)
                        _debug_all_phone_devices.append({
                            "device_id": device.id,
                            "name": device.name or "",
                            "name_by_user": device.name_by_user or "",
                            "model": device.model or "",
                            "manufacturer": device.manufacturer or "",
                            "integrations": domains,
                            "identifiers": [list(i) for i in (device.identifiers or set())],
                        })
            except Exception as e:
                _quiet_error("ws_companion:discover_registry_scan")
                _LOGGER.debug("companion_discover broad device scan: %s", e)

        # ── iBeacon scan from live BLE ────────────────────────────────────
        # If still no phones, show any iBeacons visible in BLE as
        # potential companion app phones (user can identify theirs).
        _debug_live_ibeacons: list[dict] = []
        if not phones:
            try:
                ble_live = get_bluetooth_live(hass)
                ble_snap = ble_live.get_snapshot(max_ads=2000, max_age_s=120)
                from .private_ble_resolver import PrivateBLEResolver
                for ad in (ble_snap.get("advertisements") or []):
                    mfr = ad.get("manufacturer_data") or {}
                    parsed = PrivateBLEResolver.parse_ibeacon(mfr)
                    if parsed:
                        ib_key = f"ibeacon:{parsed['uuid']}:{parsed['major']}:{parsed['minor']}"
                        _debug_live_ibeacons.append({
                            "address": ad.get("address", ""),
                            "rssi": ad.get("rssi"),
                            "uuid": parsed["uuid"],
                            "major": parsed["major"],
                            "minor": parsed["minor"],
                            "ibeacon_key": ib_key,
                            "name": ad.get("name", ""),
                        })
            except Exception as e:
                _quiet_error("ws_companion:discover_ibeacons")
                _LOGGER.debug("companion_discover iBeacon scan: %s", e)

        # Whose phone each is, and the key PadSpan holds for it (every tier alike).
        await _link_phone_keys(hass, ent_reg, phones)

        connection.send_result(msg["id"], {
            "phones": phones,
            "mobile_app_loaded": _mobile_app_loaded,
            "mobile_app_entries": _mobile_app_entries,
            "debug": {
                "mobile_app_entities": _debug_mobile_entities[:50],
                "ble_candidates": _debug_ble_candidates[:20],
                "total_entities": len(list(ent_reg.entities.values())),
                "platforms": _sorted_plats,
                "ble_any_platform": _debug_ble_any,
                "mobile_app_devices": _debug_devices,
                "notify_services": _debug_notify_services,
                "device_trackers": _debug_device_trackers,
                "webhooks": _debug_webhooks,
                "all_phone_devices": _debug_all_phone_devices[:20],
                "all_config_entries": _debug_all_config_entries,
                "live_ibeacons": _debug_live_ibeacons[:20],
            },
        })
    except Exception as err:
        _LOGGER.warning("Could not look for Companion App phones: %s", err)
        connection.send_result(msg["id"], {"phones": [], "error": str(err)})


@websocket_api.websocket_command({
    "type": "padspan_ha/companion_follow",
    vol.Required("ibeacon_key"): id_text,
    vol.Required("device_name"): name_text,
    vol.Optional("entity_id"): id_text,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_companion_follow(hass: HomeAssistant, connection, msg) -> None:
    """One-click "Follow This Phone" action for Companion App phones.

    Performs four steps atomically:
      1. Labels the iBeacon object in ObjectStore (+ cross-stores under canonical_id)
      2. Adds the uppercase iBeacon key to followed_addrs in settings
      3. Enables the BLE Transmitter sensor in the entity registry (un-disables)
      4. Sends a command_ble_transmitter turn_on notification to the phone app

    Returns verification flags so the UI can confirm each step succeeded.
    """
    try:
        ibeacon_key = str(msg["ibeacon_key"])
        follow_key = ibeacon_key.upper()  # followed_addrs are always uppercase
        device_name = str(msg["device_name"]).strip()
        transmitter_eid = str(msg.get("entity_id") or "").strip()

        if not device_name:
            device_name = "Phone"

        # Any household member may set up their phone here, so the one
        # entity this may re-enable is a phone's BLE Transmitter sensor.
        # Anything else is refused before anything is changed.
        if transmitter_eid:
            from homeassistant.helpers import entity_registry as er

            _tx_entry = er.async_get(hass).async_get(transmitter_eid)
            if _tx_entry is not None and not _is_ble_transmitter(_tx_entry):
                connection.send_error(
                    msg["id"], "not_ble_transmitter",
                    **refusal("{entity} is not a Companion App BLE Transmitter sensor; "
                              "PadSpan only turns on a phone's BLE Transmitter here.", entity=transmitter_eid))
                return

        results: list[str] = []
        labelled = False
        followed = False
        transmitter_enabled = False

        # 1) Label the object in ObjectStore (tagged)
        obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
        if obj_store:
            await obj_store.async_set(ibeacon_key, device_name)
            # Also label the uppercase variant so lookups always match
            await obj_store.async_set(follow_key, device_name)

            # If this phone also resolves via IRK (private_ble), store the label
            # under the canonical_id too — otherwise the private_ble object won't
            # find it (private_ble looks up by canonical_id, not ibeacon key).
            try:
                resolver = await _get_ble_resolver(hass)
                ble_live = get_bluetooth_live(hass)
                ble_snap = ble_live.get_snapshot(max_ads=2000, max_age_s=600)
                for ad in (ble_snap.get("advertisements") or []):
                    ib = resolver.parse_ibeacon(ad.get("manufacturer_data") or {})
                    if not ib:
                        continue
                    ad_ib_key = f"ibeacon:{ib['uuid']}:{ib['major']}:{ib['minor']}"
                    if ad_ib_key.upper() != follow_key:
                        continue
                    ad_addr = (ad.get("address") or "").upper()
                    resolved = resolver.resolve_address(ad_addr)
                    if resolved and resolved.get("canonical_id"):
                        cid = resolved["canonical_id"]
                        await obj_store.async_set(cid, device_name)
                        _LOGGER.info(
                            "companion_follow: also labelled canonical_id %s for %s",
                            cid, device_name,
                        )
                    break
            except Exception as _cid_err:
                _quiet_error("ws_companion:follow_canonical_id")
                _LOGGER.debug("companion_follow: canonical_id cross-label: %s", _cid_err)

            labelled = True
            results.append(f"Labelled as '{device_name}'")

        # 2) Add to followed_addrs in settings (always uppercase)
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st:
            followed_list = list(st.data.get("followed_addrs") or [])
            existing_upper = {f.upper() for f in followed_list}
            if follow_key not in existing_upper:
                followed_list.append(follow_key)
                await st.async_set(followed_addrs=followed_list)
                followed = True
                results.append("Added to followed list")
            else:
                followed = True
                results.append("Already followed")

        # 3) Enable BLE Transmitter: entity registry + notify command to app.
        if transmitter_eid:
            # 3a) Enable in entity registry (un-disable if disabled)
            try:
                from homeassistant.helpers import entity_registry as er

                ent_reg = er.async_get(hass)
                ent_entry = ent_reg.async_get(transmitter_eid)
                if ent_entry and _is_ble_transmitter(ent_entry) and ent_entry.disabled_by is not None:
                    ent_reg.async_update_entity(
                        transmitter_eid, disabled_by=None
                    )
                    transmitter_enabled = True
                    results.append("BLE Transmitter entity enabled")
            except Exception as te:
                _quiet_error("ws_companion:follow_enable_entity")
                _LOGGER.debug("Entity registry enable for %s: %s", transmitter_eid, te)

            # 3b) Send notification command to Companion App to turn on the
            #     BLE transmitter sensor.  The Companion App (Android + iOS)
            #     supports command_ble_transmitter via the notify service.
            try:
                from homeassistant.helpers import entity_registry as er, device_registry as dr

                ent_reg = er.async_get(hass)
                ent_entry = ent_reg.async_get(transmitter_eid)
                if ent_entry and _is_ble_transmitter(ent_entry) and ent_entry.device_id:
                    dev_reg = dr.async_get(hass)
                    device = dev_reg.async_get(ent_entry.device_id)
                    if device:
                        from .telemetry import bump  # noqa: PLC0415
                        notify_target = mobile_app_notify_service(hass, device)
                        if not notify_target:
                            bump(hass, "companion_tx_no_service")
                            results.append("No notify service found for this phone — "
                                           "turn on the BLE Transmitter in the Companion App")
                        if notify_target:
                            await hass.services.async_call(
                                "notify",
                                notify_target,
                                {
                                    "message": "command_ble_transmitter",
                                    "data": {"command": "turn_on"},
                                },
                                blocking=True,
                            )
                            transmitter_enabled = True
                            bump(hass, "companion_tx_sent")
                            results.append("BLE Transmitter command sent to phone")
                            _LOGGER.info(
                                "Sent command_ble_transmitter turn_on via notify.%s",
                                notify_target,
                            )
            except Exception as te:
                from .telemetry import bump as _bump  # noqa: PLC0415
                _bump(hass, "companion_tx_failed")
                _LOGGER.warning(
                    "Failed to send BLE Transmitter command for %s: %s",
                    transmitter_eid,
                    te,
                )
                results.append(f"BLE command send failed: {te}")

        # 4) Verify: re-read to confirm persistence
        verify_label = ""
        verify_followed = False
        if obj_store:
            entry = obj_store.get(ibeacon_key) or obj_store.get(follow_key)
            verify_label = (entry or {}).get("label", "")
        if st:
            verify_followed = follow_key in {f.upper() for f in (st.data.get("followed_addrs") or [])}

        connection.send_result(msg["id"], {
            "ok": True,
            "ibeacon_key": ibeacon_key,
            "follow_key": follow_key,
            "device_name": device_name,
            "labelled": labelled,
            "followed": followed,
            "transmitter_enabled": transmitter_enabled,
            "verified_label": verify_label,
            "verified_followed": verify_followed,
            "actions": results,
        })
    except Exception as err:
        _LOGGER.warning("Could not follow the Companion App phone: %s", err)
        connection.send_error(msg["id"], "follow_failed", str(err))


@websocket_api.websocket_command({
    "type": "padspan_ha/companion_unfollow",
    vol.Required("ibeacon_key"): str,
    # Overview's "Track Your Phone" Unfollow sends the name too; a schema
    # without it made HA refuse the whole call ("extra keys not allowed"),
    # so that button always failed. Accepted, not needed.
    vol.Optional("device_name"): str,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_companion_unfollow(hass: HomeAssistant, connection, msg) -> None:
    """Remove a Companion App phone from followed list and delete its label."""
    try:
        ibeacon_key = str(msg["ibeacon_key"])
        follow_key = ibeacon_key.upper()
        results: list[str] = []

        # 1) Remove label from ObjectStore
        obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
        if obj_store:
            _label = str(((obj_store.get(follow_key) or {}).get("label")) or "").strip()
            await obj_store.async_delete(ibeacon_key)
            await obj_store.async_delete(follow_key)
            results.append("Label removed")
            # Follow also labelled the phone's IRK identity (its canonical_id),
            # and unfollow left that label — the phone stayed identified, with
            # its HA entities, Traceback and Lost & Found. Remove it too: the
            # one resolved from the phone's iBeacon now, as follow found it,
            # else the one IRK entry carrying the same label (never when two
            # share it — that could be another device of the same name).
            for _cid in await _phone_canonical_ids(hass, follow_key, obj_store, _label):
                await obj_store.async_delete(_cid)
                results.append("IRK identity label removed")

        # 2) Remove from followed_addrs
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st:
            followed_list = list(st.data.get("followed_addrs") or [])
            new_list = [f for f in followed_list if f.upper() != follow_key]
            if len(new_list) < len(followed_list):
                await st.async_set(followed_addrs=new_list)
                results.append("Removed from followed list")

        # 3) Clear coordinator state so object doesn't linger as stale
        try:
            _coord_uf = hass.data.get(DOMAIN, {}).get("presence_coordinator")
            if _coord_uf:
                _coord_uf.clear_object_state(ibeacon_key)
        except Exception:
            _quiet_error("ws_companion:unfollow")
            pass

        connection.send_result(msg["id"], {
            "ok": True,
            "ibeacon_key": ibeacon_key,
            "actions": results,
        })
    except Exception as err:
        _LOGGER.warning("Could not stop following the Companion App phone: %s", err)
        connection.send_error(msg["id"], "unfollow_failed", str(err))
