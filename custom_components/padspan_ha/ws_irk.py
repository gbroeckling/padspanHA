# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for Private BLE (IRK) management.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
import re
import time
import voluptuous as vol
from typing import Any
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from .const import DOMAIN, DATA_SETTINGS, refusal
from .bluetooth_live import get_bluetooth_live
from .private_ble_resolver import get_resolver as _get_ble_resolver
from .ws_common import SETTINGS_LIST_MAX
from .telemetry import bump as _bump
from .quiet_errors import note as _quiet_error
from .ws_common import id_text, store_refusal, trim_if_enhanced_security

_LOGGER = logging.getLogger(__name__)


def _live_rpas(hass: HomeAssistant, *, max_ads: int = 5000, max_age_s: int = 3600) -> set[str]:
    """Every rotating address in the live advertisement cache."""
    from .private_ble_resolver import _is_rpa  # noqa: PLC0415
    try:
        snap = get_bluetooth_live(hass).get_snapshot(max_ads=max_ads, max_age_s=max_age_s)
    except Exception as err:
        _LOGGER.warning("irk: BLE snapshot error: %s", err)
        return set()
    out: set[str] = set()
    for ad in (snap.get("advertisements") or []):
        addr = (ad.get("address") or "").upper()
        if addr and _is_rpa(addr):
            out.add(addr)
    return out


def _live_matches(hass: HomeAssistant, irk_bytes: bytes) -> tuple[list[str], int]:
    """(addresses this key resolves right now, how many RPAs were tested)."""
    from .private_ble_resolver import _address_matches_irk  # noqa: PLC0415
    rpas = _live_rpas(hass)
    matched = [a for a in rpas if _address_matches_irk(a, irk_bytes)]
    return matched, len(rpas)


def _looks_like_a_beacon_uuid(hass: HomeAssistant, irk_bytes: bytes) -> str | None:
    """The one mistake worth naming.

    An IRK is 16 bytes and so is an iBeacon UUID, and the Companion App
    shows the UUID in the very screen people go looking for the key. A UUID
    pasted as an IRK resolves nothing, forever, and the only symptom is
    "0 resolved". So: if the pasted bytes equal the UUID of any iBeacon on
    the air, or of any BLE-transmitter sensor's `id`, say so — and say whose.
    Returns a human sentence, or None.
    """
    from .private_ble_resolver import PrivateBLEResolver  # noqa: PLC0415
    hexval = irk_bytes.hex().lower()
    # Companion App BLE transmitters — the sensor id is "<uuid>_<major>_<minor>"
    try:
        for st in hass.states.async_all("sensor"):
            if "ble_transmitter" not in (st.entity_id or ""):
                continue
            ident = str((st.attributes or {}).get("id") or "")
            if ident and ident.split("_")[0].replace("-", "").lower() == hexval:
                who = (st.attributes or {}).get("friendly_name") or st.entity_id
                return (f"That is the iBeacon UUID that \u201c{who}\u201d is broadcasting, not its IRK. "
                        "A phone advertising an iBeacon is already tracked by that UUID and does not need an IRK.")
    except Exception:
        _quiet_error("ws_irk:beacon_uuid_sensors")
        pass
    # Any iBeacon on the air
    try:
        snap = get_bluetooth_live(hass).get_snapshot(max_ads=5000, max_age_s=3600)
        for ad in (snap.get("advertisements") or []):
            ib = PrivateBLEResolver.parse_ibeacon(ad.get("manufacturer_data") or {})
            if ib and str(ib.get("uuid") or "").replace("-", "").lower() == hexval:
                name = ad.get("name") or ad.get("address") or "a beacon"
                return (f"That is the iBeacon UUID of \u201c{name}\u201d (major {ib.get('major')}, minor {ib.get('minor')}), "
                        "not an IRK. iBeacons are tracked by their UUID already.")
    except Exception:
        _quiet_error("ws_irk:beacon_uuid_adverts")
        pass
    return None


@websocket_api.websocket_command({"type": "padspan_ha/private_ble_status"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_private_ble_status(hass: HomeAssistant, connection, msg) -> None:
    """Return Private BLE Device resolver status for the UI setup wizard.

    Includes: IRK count, registered devices, RPA count in live BLE cache,
    and whether the private_ble_device integration is available.
    """
    try:
        resolver = await _get_ble_resolver(hass)
        status = resolver.get_status()

        # Count RPAs in live BLE cache
        ble_live = get_bluetooth_live(hass)
        snap = ble_live.get_snapshot(max_ads=2000, max_age_s=3600)
        all_addrs = set()
        for ad in (snap.get("advertisements") or []):
            addr = ad.get("address")
            if addr:
                all_addrs.add(addr)
        status["rpa_count"] = resolver.count_rpas(all_addrs)
        status["total_ble_addresses"] = len(all_addrs)

        connection.send_result(msg["id"], status)
    except Exception as err:
        _LOGGER.warning("private_ble_status failed: %s", err)
        connection.send_result(msg["id"], {
            "irk_count": 0, "devices": [], "source_info": [],
            "has_private_ble_integration": False, "mobile_apps": [],
            "rpa_count": 0, "total_ble_addresses": 0,
            "error": str(err),
        })


def _same_key(raw: Any, irk_bytes: bytes) -> bool:
    """Whether a key PadSpan keeps (a record's irk_hex) is this one: read as
    the resolver reads it (_parse_irk), in either byte order. The resolver
    tracks a key once whichever order it is held in (PrivateBLEResolver.
    async_load), so a key saved from its base64 (as Home Assistant prints it,
    byte-reversed) is the same key as its hex. add_key's duplicates and
    irk_remove go by it."""
    from .private_ble_resolver import _parse_irk  # noqa: PLC0415
    held = _parse_irk(raw)
    return held is not None and held in (irk_bytes, irk_bytes[::-1])


async def _follow_key(hass: HomeAssistant, st: Any, canonical_id: str) -> bool:
    """Follow a phone's key on the map: its canonical id added to
    followed_addrs as the store keeps them (uppercase, once), as
    companion_follow does an Android phone's. Only this one is added; the list
    is never replaced, and never grown past SETTINGS_LIST_MAX (settings_set's
    follow_add holds to it too). Whether it was followed (already or now)."""
    key = canonical_id.upper()
    followed = [str(x) for x in (st.data.get("followed_addrs") or [])]
    if key in {x.upper() for x in followed}:
        return True
    if len(followed) >= SETTINGS_LIST_MAX:
        return False
    await st.async_set(followed_addrs=[*followed, key])
    _bump(hass, "phone_key_followed")
    return True


class KeyRefused(Exception):
    """add_key saved nothing: connection.send_error(msg_id, code, *refused.args, **refused.kwargs) says
    why, as irk_add always has (a plain message, or const.refusal's fields; scripts/i18n_coverage.py collects
    both); refused.message in English."""

    def __init__(self, code: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args)
        self.code, self.kwargs = code, kwargs
        self.message = str(args[0] if args else kwargs.get("message") or "")


async def add_key(hass: HomeAssistant, name: str, irk_raw: str, *, force: bool = False, via: str = "",
                  device_id: str = "", follow: bool = False, tie: bool = False, again: bool = False) -> dict[str, Any]:
    """Save a phone's key in PadSpan's own key store: padspan_ha/irk_add's
    whole check and save, and the key reader's (ws_key_reader.py
    irk_offer_save), so a key from either is saved the one way. Raises
    KeyRefused with what irk_add answers when nothing was saved.

    Accepts IRK in multiple formats: 32 hex chars, base64 (24 chars = 16 bytes),
    colon/dash/space-separated hex, or the Mac's Keychain text (best_key_reading
    reads them all).  Normalises to lowercase hex, checks for
    duplicates, stores in settings.irk_devices, and reloads the resolver
    immediately so the IRK takes effect without restart.

    A key is SAVED ONLY IF IT WORKS: it must resolve at least one rotating
    address on the air right now, or the caller must say `force: true`
    (the phone is away — the UI offers "save unverified"). A value that
    equals an iBeacon UUID currently broadcasting is refused outright, with
    the beacon named: that is the mistake that reads "0 resolved" for weeks.

    A key saved from an irk-capture ESP32 (the phone wizard, or the IRK
    Manager after Auto-detect found it) comes with
    `via: "irk_capture"` and keeps it on its record, so the opt-in report can
    count those keys apart (PrivateBLEResolver.identity_breakdown); the key
    reader's save (irk_offer_save) comes with `via: "key_reader"` the same way.

    `again` (the key reader's save, irk_offer_save): a key PadSpan already
    tracks, from its own key store or any other source (what the offer's
    already_saved_as said: known_keys), is not refused as a duplicate but
    answered as the one it has (`already`, its name, followed if asked), so
    the caller names it and gives it to its person once more. Nothing is
    added to the key store then.

    A key is the same key in either byte order (_same_key), as the resolver
    tracks it, and every answer's canonical_id is the id the resolver tracks
    it by (tracked_id): what the caller names, follows and gives to a person
    is the phone PadSpan tracks, whichever order the key came in.
    """
    from .private_ble_resolver import _parse_irk  # noqa: PLC0415

    name = str(name).strip()
    irk_raw = str(irk_raw).strip()
    if not name:
        raise KeyRefused("invalid", "Give the phone a name.")
    if not irk_raw:
        raise KeyRefused("invalid", "Enter the phone's IRK.")

    # Read as irk_validate and the key reader's offers read a key (best_key_reading): hex as written, base64 and the
    # Mac's Keychain text byte-reversed as Home Assistant reads them, unless the other order is heard on the air.
    best = best_key_reading(hass, irk_raw)
    irk_bytes = best["irk_bytes"] if best else None
    if not irk_bytes:
        raise KeyRefused("invalid", "Could not parse IRK. Enter 32 hex chars or base64.")

    irk_clean = irk_bytes.hex().lower()

    # Not an IRK at all — the pasted value is a beacon UUID on the air.
    beacon_reason = _looks_like_a_beacon_uuid(hass, irk_bytes)
    if beacon_reason:
        _bump(hass, "irk_add_refused")
        raise KeyRefused("not_an_irk", beacon_reason)

    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)

    async def _id_of(held: bytes) -> str:
        # The id the resolver tracks the key by; before it holds the key, the key's own as PadSpan keeps it.
        return await tracked_id(hass, held) or f"irk:{held.hex()}"

    async def _already(held: bytes, known_as: Any, matched: list[str], rpa_count: int, **more: Any) -> dict[str, Any]:
        # The answer for a key PadSpan has (`held`, as it has it): by the id it is tracked by, followed if asked.
        key_id = await _id_of(held)
        followed = await _follow_key(hass, st, key_id) if follow and st else False
        return {"ok": True, "already": True, **more, "name": str(known_as or "") or name, "canonical_id": key_id,
                "verified": bool(matched), "matched_count": len(matched), "rpa_count": rpa_count, "followed": followed}

    # A key PadSpan already has, sent with the phone it belongs to (its row, or
    # the steps its Setup opened), is answered here, before the live check:
    #   tied to another phone: refused at once, the tie kept;
    #   untied, or this phone's, with `tie` (the person pressed "It's this
    #   phone's key"): tied to this phone, and said whether it was already;
    #   without `tie`: the duplicate refusal, at once. Nothing is tied
    #   unasked: a Watch's key, or a partner's, still on the ESP32 stays its own.
    device_id = str(device_id or "")
    if device_id and st:
        irk_list = list(st.data.get("irk_devices") or [])
        for i, existing in enumerate(irk_list):
            if not (isinstance(existing, dict) and _same_key(existing.get("irk_hex"), irk_bytes)):
                continue
            known_as = existing.get("name") or ""
            if existing.get("device_id") not in (None, "", device_id):
                raise KeyRefused("tied_elsewhere", **refusal(
                    "PadSpan already has this key as '{name}', for another phone. It stays that phone's.", name=known_as))
            if not tie:
                if again:
                    break       # answered below as the key it already has, untied
                raise KeyRefused("duplicate", **refusal("IRK already registered for '{name}'", name=known_as))
            was_mine = existing.get("device_id") == device_id
            # tied_at each time it is pressed, its own phone's key again too: the most recent tie wins (phone_key).
            irk_list[i] = {**existing, "device_id": device_id, "tied_at": int(time.time())}
            await st.async_set(irk_devices=irk_list)
            return await _already(_parse_irk(existing.get("irk_hex")), known_as, *_live_matches(hass, irk_bytes),
                                  tied="already" if was_mine else "now")

    # Does it resolve anything, right now?
    matched, rpa_count = _live_matches(hass, irk_bytes)
    # The key reader's save of a key PadSpan tracks already, from its key store or any other source (what the
    # offer's already_saved_as said, known_keys): answered as the one it has, nothing added.
    tracked = (await _tracked(hass)).get(irk_clean) if again else None
    if tracked:
        return await _already(tracked["irk_bytes"], tracked.get("name"), matched, rpa_count)
    if not matched and not force:
        raise KeyRefused("unverified", **refusal(
            "No rotating address on the air resolves with this key ({count} tested). "
            "If the phone is here and awake, the key is wrong. If it is away, save it unverified.", count=rpa_count))

    # Store in settings
    if not st:
        raise KeyRefused(*store_refusal(hass, DATA_SETTINGS))

    irk_list = list(st.data.get("irk_devices") or [])
    # Check for duplicates: the same key in either byte order, as the resolver tracks it once.
    for existing in irk_list:
        if isinstance(existing, dict) and _same_key(existing.get("irk_hex"), irk_bytes):
            if not again:
                raise KeyRefused("duplicate", **refusal("IRK already registered for '{name}'", name=existing.get("name")))
            return await _already(_parse_irk(existing.get("irk_hex")), existing.get("name"), matched, rpa_count)

    rec = {"name": name, "irk_hex": irk_clean}
    if via in ("irk_capture", "key_reader"):
        rec["via"] = via
    if device_id:
        rec["device_id"] = device_id
        rec["tied_at"] = int(time.time())
    irk_list.append(rec)
    await st.async_set(irk_devices=irk_list)
    _bump(hass, "irk_added")

    # Reload the resolver so it picks up the new IRK immediately
    resolver = None
    try:
        resolver = await _get_ble_resolver(hass)
        await resolver.async_load()
        _LOGGER.info("IRK added for '%s' — resolver reloaded (%d devices)", name, resolver.device_count)
    except Exception as e:
        _LOGGER.warning("IRK added but resolver reload failed: %s", e)
    # Followed and answered by the id the resolver tracks it by: another source may hold it, in the other byte order.
    key_id = await _id_of(irk_bytes)
    followed = await _follow_key(hass, st, key_id) if follow else False

    return {
        "ok": True,
        "name": name,
        "canonical_id": key_id,
        "followed": followed,
        "device_count": resolver.device_count if resolver else 0,
        "verified": bool(matched),
        "matched_count": len(matched),
        "rpa_count": rpa_count,
    }


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/irk_add",
        vol.Required("name"): str,
        vol.Required("irk_hex"): str,
        vol.Optional("force", default=False): bool,
        # A key from an irk-capture ESP32 (the phone wizard's irk-capture path,
        # or the IRK Manager's Auto-detect) says so; nothing else sends it.
        vol.Optional("via"): vol.In(["irk_capture"]),
        # The phone it is for, by its Home Assistant device id: sent only when
        # saved from that phone's own row on the Overview, or from the key
        # reader's steps its Setup opened. Its row then reads tracked by its key.
        vol.Optional("device_id"): id_text,
        # Follow it on the map, as companion_follow does an Android phone's
        # beacon: sent with a phone's own key (its row, the steps its Setup
        # opened, or the key reader's steps with a person picked).
        vol.Optional("follow"): bool,
        # "It's this phone's key": the person's own choice, for a key PadSpan
        # already has. Only with it does an existing key get this device_id.
        vol.Optional("tie"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_add(hass: HomeAssistant, connection, msg) -> None:
    """Add an IRK directly via PadSpan settings (no private_ble_device integration needed).

    The check and the save are add_key's (shared with the iPhone key reader's
    offers, ws_key_reader.py)."""
    try:
        result = await add_key(hass, msg["name"], msg["irk_hex"], force=bool(msg.get("force")),
                               via=str(msg.get("via") or ""), device_id=str(msg.get("device_id") or ""),
                               follow=bool(msg.get("follow")), tie=bool(msg.get("tie")))
    except KeyRefused as refused:
        connection.send_error(msg["id"], refused.code, *refused.args, **refused.kwargs)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/irk_validate",
        vol.Required("irk_hex"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_validate(hass: HomeAssistant, connection, msg) -> None:
    """Test an IRK against all currently-visible BLE RPAs.

    Returns the number of matched addresses so the UI can confirm the key is
    valid before saving.  Does NOT persist anything — purely a read-only check.

    Tries the IRK in multiple byte orders and base64 vs hex interpretations
    to maximise the chance of finding a match (best_key_reading).
    """
    best = best_key_reading(hass, str(msg["irk_hex"]))
    if best is None:
        connection.send_error(msg["id"], "invalid", "Could not parse IRK. Enter 32 hex chars or base64.")
        return
    result_irk, best_matched = best["irk_bytes"], best["matched"]
    _bump(hass, "irk_validate")
    connection.send_result(msg["id"], {
        "valid": len(best_matched) > 0,
        "matched_count": len(best_matched),
        "matched_addresses": best_matched[:10],
        "rpa_count": best["rpa_count"],
        "irk_hex": result_irk.hex(),
        "matched_format": best["format"],
        "candidates_tried": best["candidates_tried"],
        # Why it will never match, when that can be said.
        "not_an_irk": (_looks_like_a_beacon_uuid(hass, result_irk) if not best_matched else None),
    })


_KEYCHAIN_IRK = re.compile(r"Remote IRK\s*</key>\s*<data>(.*?)</data>", re.DOTALL)


def _keychain_key(text: str) -> bytes | None:
    """The 16 bytes of the phone's key in the Mac's Keychain text: the password of a Bluetooth entry whose Account
    starts with "Public" is an XML plist with <key>Remote IRK</key><data>BASE64</data>. As decoded (Home Assistant
    reads them reversed: best_key_reading). None when the text has no such key."""
    import base64 as _b64  # noqa: PLC0415
    m = _KEYCHAIN_IRK.search(text)
    if not m:
        return None
    try:
        b = _b64.b64decode(re.sub(r"\s", "", m.group(1)), validate=True)
    except (ValueError, TypeError):
        return None
    return b if len(b) == 16 else None


def best_key_reading(hass: HomeAssistant, irk_raw: str) -> dict[str, Any] | None:
    """The way of reading a key that resolves the most rotating addresses on
    the air now: as parsed, reversed, as base64 (padded or not) or as hex, in
    either byte order. irk_validate's check, irk_add's (add_key), and the key
    reader's offers' (ws_key_reader.py: irk_offer, a board's capture,
    irk_offer_text). None when it can't be read as a key at all; else
    {irk_bytes (the first reading when none matches), matched, rpa_count,
    format ("" when none matches), read_as (the format of irk_bytes either
    way), candidates_tried}.

    When nothing on the air decides, the first reading is the one taken:
    hex as written; base64 byte-reversed first, as Home Assistant's Private
    BLE Device reads it (its _parse_irk); the Mac's Keychain text (its
    "Remote IRK" data, _keychain_key) reversed too, then as decoded.
    """
    from .private_ble_resolver import _parse_irk, _address_matches_irk  # noqa: PLC0415
    import base64 as _b64  # noqa: PLC0415

    irk_raw = str(irk_raw).strip()

    # Build a set of candidate IRK byte arrays to try
    candidates: list[tuple[bytes, str]] = []  # (irk_bytes, description)
    seen_hex: set[str] = set()

    def _add_candidate(b: bytes, desc: str) -> None:
        h = b.hex()
        if h not in seen_hex:
            seen_hex.add(h)
            candidates.append((b, desc))

    if "Remote IRK" in irk_raw:
        # The Mac's Keychain text: only its key, never the plist's other data.
        keychain = _keychain_key(irk_raw)
        if keychain is None:
            return None
        _add_candidate(bytes(reversed(keychain)), "keychain")
        _add_candidate(keychain, "keychain_as_decoded")
        irk_raw = ""

    stripped = irk_raw.strip()
    if stripped.lower().startswith("irk:"):
        stripped = stripped[4:]
    cleaned = re.sub(r"[:\-\s]", "", stripped)
    is_hex = re.fullmatch(r"[0-9a-fA-F]{32}", cleaned) is not None

    # Primary parse: hex as written; base64 reversed first (Home Assistant's rule)
    irk_bytes = _parse_irk(irk_raw) if irk_raw else None
    if irk_bytes and is_hex:
        _add_candidate(irk_bytes, "parsed")
        _add_candidate(bytes(reversed(irk_bytes)), "parsed_reversed")
    elif irk_bytes:
        _add_candidate(bytes(reversed(irk_bytes)), "parsed_reversed")
        _add_candidate(irk_bytes, "parsed")

    # Also try raw base64 without any reversal (in case _parse_irk applied reversal); reversed first, as above
    if stripped:
        try:
            raw_b64 = _b64.b64decode(stripped)
            if len(raw_b64) == 16:
                _add_candidate(bytes(reversed(raw_b64)), "base64_reversed")
                _add_candidate(raw_b64, "base64_raw")
        except Exception:
            _quiet_error("ws_irk:validate_base64")
        # Try with padding
        for pad in ("=", "=="):
            try:
                raw_b64p = _b64.b64decode(stripped + pad)
                if len(raw_b64p) == 16:
                    _add_candidate(bytes(reversed(raw_b64p)), "base64_padded_reversed")
                    _add_candidate(raw_b64p, "base64_padded")
            except Exception:
                _quiet_error("ws_irk:validate_base64_padded")

    # Try hex with separator stripping
    if is_hex:
        h_bytes = bytes.fromhex(cleaned)
        _add_candidate(h_bytes, "hex")
        _add_candidate(bytes(reversed(h_bytes)), "hex_reversed")

    if not candidates:
        return None

    # Gather all RPAs from the live BLE advertisement cache
    rpas = _live_rpas(hass)

    # Test ALL candidate byte orders against every RPA
    best_matched: list[str] = []
    best_irk: bytes | None = None
    best_desc: str = ""

    for cand_bytes, cand_desc in candidates:
        matched: list[str] = []
        for addr in rpas:
            try:
                if _address_matches_irk(addr, cand_bytes):
                    matched.append(addr)
            except Exception:
                _quiet_error("ws_irk:validate_match")
                pass
        if len(matched) > len(best_matched):
            best_matched = matched
            best_irk = cand_bytes
            best_desc = cand_desc
        if best_matched:
            break  # Found matches, no need to try more candidates

    return {"irk_bytes": best_irk or candidates[0][0], "matched": best_matched, "rpa_count": len(rpas),
            "format": best_desc, "read_as": best_desc or candidates[0][1], "candidates_tried": len(candidates)}


# A board's entities, by irk-capture's own names for them (its base package's, which Home Assistant keeps as each
# entity's original name), else by the entity id ending they get from those names (an older registry entry, or firmware
# before the name): {role: (domain, original name, entity id ending)}. The BLE Profile select's fallback is a select
# whose options hold both "Heart Sensor" and "Keyboard" (_profile_select).
BOARD_ENTITIES: dict[str, tuple[str, str, str]] = {
    "irk": ("sensor", "IRK", "_irk"),
    "status": ("sensor", "Status", "_status"),
    "advertising": ("switch", "BLE Advertising", "_ble_advertising"),
    "profile": ("select", "BLE Profile", "_ble_profile"),
    "refresh": ("button", "Refresh BLE Identity", "_refresh_ble_identity"),
    "ble_name": ("text", "BLE Device Name", "_ble_device_name"),
}


def _profile_select(st: Any) -> bool:
    opts = list(((st.attributes or {}).get("options") or [])) if st is not None else []
    return "Heart Sensor" in opts and "Keyboard" in opts


def _board_entities(hass: HomeAssistant, ents: list[Any]) -> dict[str, str]:
    """{role: entity id} of one ESPHome device's entities (BOARD_ENTITIES): by original name first, then by entity id.
    A role the board has no entity for is left out (older firmware): what needs it is skipped."""
    out: dict[str, str] = {}
    for role, (domain, original, ending) in BOARD_ENTITIES.items():
        mine = [e for e in ents if str(e.entity_id).startswith(domain + ".")]
        eid = next((str(e.entity_id) for e in mine if getattr(e, "original_name", None) == original), None)
        if eid is None and role == "profile":
            eid = next((str(e.entity_id) for e in mine if _profile_select(hass.states.get(str(e.entity_id)))), None)
        elif eid is None:
            eid = next((str(e.entity_id) for e in mine if str(e.entity_id).endswith(ending)), None)
        if eid:
            out[role] = eid
    return out


def _irk_capture_devices(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The irk-capture ESP32s in Home Assistant, each with the key it holds now.

    irk-capture (github.com/DerekSeaman/irk-capture) is ESPHome firmware: a
    phone or watch pairs with the ESP32, and the key it hands over shows in
    Home Assistant as its "IRK" sensor. The same device has a "BLE Profile"
    select with "Heart Sensor" and "Keyboard" among its options (what the
    ESP32 looks like to the phone or watch), a "Refresh BLE Identity" button
    (a new Bluetooth identity, so the device paired before does not connect
    to it again), a "Status" sensor, a "BLE Advertising" switch and a "BLE
    Device Name" text (the name it advertises). These names are irk-capture's
    own; each entity is found by them, else by its entity id (BOARD_ENTITIES).

    Read only here: the key reader (ws_key_reader.py) looks after a board only
    while the owner has it waiting for a phone with that board.
    Each: {board_id (its Home Assistant device id), name, irk_bytes (or None),
    profile ("" when unknown), refresh (the button's name, "" when there is
    none), entities ({role: entity id}, _board_entities)}.
    """
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
    from .private_ble_resolver import _parse_irk  # noqa: PLC0415

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    by_device: dict[str, list[Any]] = {}
    for ent in list(ent_reg.entities.values()):
        if getattr(ent, "platform", None) == "esphome" and getattr(ent, "device_id", None):
            by_device.setdefault(ent.device_id, []).append(ent)

    out: list[dict[str, Any]] = []
    for device_id, ents in by_device.items():
        found = _board_entities(hass, ents)
        irk_eid = found.get("irk")
        if not irk_eid:
            continue
        dev = dev_reg.async_get(device_id)
        name = str((dev and (dev.name_by_user or dev.name)) or irk_eid)
        st = hass.states.get(irk_eid)
        raw = str(st.state) if st is not None else ""
        key = _parse_irk(raw) if raw and raw not in ("unknown", "unavailable") else None
        sel = hass.states.get(found["profile"]) if found.get("profile") else None
        profile = str(sel.state) if sel is not None else ""
        refresh = ""
        btn = found.get("refresh")
        if btn:
            bst = hass.states.get(btn)
            refresh = str(((bst.attributes or {}).get("friendly_name") if bst is not None else "") or "Refresh BLE Identity")
        out.append({"board_id": str(device_id), "name": name, "irk_bytes": key, "profile": profile, "refresh": refresh,
                    "entities": found})
    return out


async def _tracked(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """{key hex, in both byte orders: the resolver's record of it}, for every
    key the resolver holds now (PadSpan's own, Private BLE Device's, a
    Bluetooth bond's, the Companion App's): each key once, with the id
    (canonical_id) and name its first source gives it (PrivateBLEResolver.
    async_load). known_keys and tracked_id read it."""
    out: dict[str, dict[str, Any]] = {}
    try:
        resolver = await _get_ble_resolver(hass)
        for dev in resolver._devices:
            out[dev["irk_bytes"].hex()] = out[bytes(reversed(dev["irk_bytes"])).hex()] = dev
    except Exception:
        _quiet_error("ws_irk:auto_detect_resolver")
    return out


async def known_keys(hass: HomeAssistant) -> dict[str, str]:
    """{key hex, in both byte orders: the name it is registered under}, for
    every key the resolver holds now (_tracked). irk_auto_detect's
    duplicates, and the key reader's offers' already_saved_as
    (ws_key_reader.py)."""
    return {h: str(dev.get("name") or "") for h, dev in (await _tracked(hass)).items()}


async def tracked_id(hass: HomeAssistant, irk_bytes: bytes) -> str:
    """The id PadSpan tracks this key by (_tracked: in whichever byte order
    the key's first source holds it), which a saved key's name, follow,
    person and tracker go by (add_key, private_ble_add_irk); "" while the
    resolver holds no such key."""
    return str(((await _tracked(hass)).get(irk_bytes.hex()) or {}).get("canonical_id") or "")


@websocket_api.websocket_command({"type": "padspan_ha/irk_auto_detect"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_auto_detect(hass: HomeAssistant, connection, msg) -> None:
    """Scan system Bluetooth bonds and live BLE cache to find IRKs automatically.

    Checks:
    1. Linux Bluetooth bonded device files (/var/lib/bluetooth/...)
    2. The key each irk-capture ESP32 in Home Assistant holds now
       (_irk_capture_devices); the ESP32s themselves are listed too, as
       capture_devices, so the phone wizard can say which one has no key yet
    3. HA private_ble_device config entries (already loaded by resolver)
    4. Live BLE advertisements — tests found IRKs against visible RPAs

    A found key already registered says under which name (registered_as).
    A key from irk-capture is named after the ESP32, not the phone: the
    wizard saves it under the name the person typed.
    """
    from .private_ble_resolver import (  # noqa: PLC0415
        _read_system_bluetooth_irks, _parse_irk, _address_matches_irk, _is_rpa,
    )

    found: list[dict[str, Any]] = []
    already_registered = await known_keys(hass)   # to mark duplicates

    # 1. System Bluetooth bonds
    try:
        sys_irks = await hass.async_add_executor_job(_read_system_bluetooth_irks)
        for si in sys_irks:
            irk_hex = si["irk_bytes"].hex()
            is_dup = irk_hex in already_registered
            found.append({
                "name": si["name"],
                "irk_hex": irk_hex,
                "source": "bluetooth_bond",
                "device_mac": si.get("device_mac", ""),
                "already_registered": is_dup,
                "registered_as": already_registered.get(irk_hex, ""),
            })
    except Exception as err:
        _quiet_error("ws_irk:auto_detect_system")
        _LOGGER.debug("IRK auto-detect system scan: %s", err)

    # 2. irk-capture ESP32s
    capture: list[dict[str, Any]] = []
    try:
        capture = _irk_capture_devices(hass)
        for c in capture:
            if not c["irk_bytes"]:
                continue
            irk_hex = c["irk_bytes"].hex()
            if any(f["irk_hex"] == irk_hex for f in found):
                continue
            found.append({
                "name": c["name"],
                "irk_hex": irk_hex,
                "source": "irk_capture",
                "device_mac": "",
                "already_registered": irk_hex in already_registered,
                "registered_as": already_registered.get(irk_hex, ""),
            })
    except Exception as err:
        _quiet_error("ws_irk:auto_detect_capture")
        _LOGGER.debug("IRK auto-detect irk-capture scan: %s", err)

    # Gather RPAs from live BLE to verify found IRKs
    rpas: set[str] = set()
    try:
        ble_live = get_bluetooth_live(hass)
        snap = ble_live.get_snapshot(max_ads=5000, max_age_s=3600)
        for ad in (snap.get("advertisements") or []):
            addr = (ad.get("address") or "").upper()
            if addr and _is_rpa(addr):
                rpas.add(addr)
    except Exception:
        _quiet_error("ws_irk:auto_detect_ble")
        pass

    # Test each found IRK against live RPAs
    for item in found:
        if item["already_registered"]:
            item["verified"] = True
            item["matched_count"] = -1  # already tracked
            continue
        try:
            irk_bytes = bytes.fromhex(item["irk_hex"])
            matched = sum(1 for addr in rpas if _address_matches_irk(addr, irk_bytes))
            item["verified"] = matched > 0
            item["matched_count"] = matched
        except Exception:
            _quiet_error("ws_irk:auto_detect_verify")
            item["verified"] = False
            item["matched_count"] = 0

    connection.send_result(msg["id"], {
        "found": found,
        "rpa_count": len(rpas),
        "system_bond_count": len([f for f in found if f["source"] == "bluetooth_bond"]),
        "capture_devices": [{"name": c["name"], "has_key": bool(c["irk_bytes"]), "profile": c["profile"],
                             "refresh": c["refresh"]} for c in capture],
    })


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/irk_remove",
        vol.Required("irk_hex"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove a PadSpan-managed IRK and reload the resolver.

    Every record of the key in PadSpan's key store goes, in either byte order
    (_same_key), so the phone is no longer tracked by it: one an older PadSpan
    kept twice, from its base64 and from its hex, goes as a whole."""
    from .private_ble_resolver import _parse_irk  # noqa: PLC0415
    irk_bytes = _parse_irk(str(msg["irk_hex"]).strip())
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        connection.send_error(msg["id"], *store_refusal(hass, DATA_SETTINGS))
        return

    irk_list = list(st.data.get("irk_devices") or [])
    new_list = [e for e in irk_list
                if not (irk_bytes and isinstance(e, dict) and _same_key(e.get("irk_hex"), irk_bytes))]
    removed = len(irk_list) - len(new_list)
    await st.async_set(irk_devices=new_list)
    if removed:
        # A key gone from PadSpan's key store takes with it the ask an iPhone key reader's Save left for its tracker.
        from .ws_key_reader import take_pending_trackers  # noqa: PLC0415
        await take_pending_trackers(hass, [f"irk:{irk_bytes.hex()}", f"irk:{irk_bytes[::-1].hex()}"])

    try:
        resolver = await _get_ble_resolver(hass)
        await resolver.async_load()
    except Exception:
        _quiet_error("ws_irk:remove")
        pass

    connection.send_result(msg["id"], {"ok": True, "removed": removed})


@websocket_api.websocket_command({
    "type": "padspan_ha/private_ble_add_irk",
    vol.Required("irk"): str,
    vol.Optional("name", default=""): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_private_ble_add_irk(hass: HomeAssistant, connection, msg) -> None:
    """Add a Private BLE Device IRK via PadSpan UI (creates HA config entry)."""
    import re as _re
    import base64 as _b64

    irk_input = str(msg.get("irk", "")).strip()
    device_name = str(msg.get("name", "")).strip() or "PadSpan Device"

    if not irk_input:
        connection.send_error(msg["id"], "invalid_irk", "IRK is required")
        return

    # Normalise IRK: accept hex (with/without colons/spaces), base64, or irk:-prefixed base64
    irk_hex = ""
    irk_stripped = irk_input
    # Strip "irk:" prefix if present (HA format)
    if irk_stripped.lower().startswith("irk:"):
        irk_stripped = irk_stripped[4:]
    try:
        # Try hex first — strip separators
        cleaned = _re.sub(r"[:\-\s]", "", irk_stripped)
        if _re.fullmatch(r"[0-9a-fA-F]{32}", cleaned):
            irk_hex = cleaned.lower()
        else:
            # Try base64
            decoded = _b64.b64decode(irk_stripped)
            if len(decoded) == 16:
                irk_hex = decoded.hex()
    except Exception:
        _quiet_error("ws_irk:add_irk_parse")
        pass

    if not irk_hex or len(irk_hex) != 32:
        connection.send_error(msg["id"], "invalid_irk",
            "IRK must be 32 hex characters, 24-char base64 (16 bytes), or irk:-prefixed base64")
        return

    # Check for duplicates.  Stored IRKs vary in format (plain hex, base64,
    # irk:-prefixed) and byte order — normalise through the same decoder and
    # compare BOTH orders, else re-adding the same IRK in a different format
    # sails past this check and creates a duplicate entry.
    def _stored_irk_hexes(raw: Any) -> set[str]:
        s = str(raw or "").strip()
        if s.lower().startswith("irk:"):
            s = s[4:]
        cleaned = _re.sub(r"[:\-\s]", "", s)
        if _re.fullmatch(r"[0-9a-fA-F]{32}", cleaned):
            b = bytes.fromhex(cleaned.lower())
        else:
            try:
                b = _b64.b64decode(s)
            except Exception:
                _quiet_error("ws_irk:stored_irk_hexes")
                return set()
            if len(b) != 16:
                return set()
        return {b.hex(), b[::-1].hex()}

    for entry in hass.config_entries.async_entries("private_ble_device"):
        if irk_hex in _stored_irk_hexes((entry.data or {}).get("irk", "")):
            connection.send_result(msg["id"], {
                "ok": True, "duplicate": True,
                "message": f"IRK already registered as '{entry.title}'",
            })
            return

    # HA's private_ble_device config flow accepts:
    #   1) Plain hex: "aabbccdd..." (32 chars)
    #   2) "irk:"-prefixed base64: "irk:AAAA...==" (bytes are REVERSED by HA)
    # The flow also requires the device to be actively broadcasting in range.
    irk_bytes = bytes.fromhex(irk_hex)
    irk_bytes_reversed = irk_bytes[::-1]
    irk_formats = [
        irk_hex,                                                         # plain hex
        "irk:" + _b64.b64encode(irk_bytes_reversed).decode(),           # irk:-prefixed base64 (HA reverses)
        "irk:" + _b64.b64encode(irk_bytes).decode(),                    # irk:-prefixed base64 (no reversal)
        irk_bytes_reversed.hex(),                                        # reversed hex
    ]

    async def _try_create_entry(irk_value: str) -> tuple[dict | None, str]:
        """Attempt to create a private_ble_device config entry with the given IRK format.
        Returns (flow_result, error_detail) tuple."""
        flow_id = None

        def _abort_flow() -> None:
            # A failed attempt must not leave the config flow in progress —
            # each of the 4 format retries used to leak one, piling up
            # "discovered" flows in Settings until restart.
            if flow_id:
                try:
                    hass.config_entries.flow.async_abort(flow_id)
                except Exception:
                    _quiet_error("ws_irk:abort_flow")
                    pass

        try:
            result = await hass.config_entries.flow.async_init(
                "private_ble_device",
                context={"source": "user"},
            )
            rtype = str(result.get("type", ""))

            if "create_entry" in rtype:
                return result, ""

            flow_id = result.get("flow_id")
            if "form" not in rtype:
                _abort_flow()
                return None, f"flow init returned {rtype}"

            if not flow_id:
                return None, "no flow_id"

            # Submit the IRK to the form
            result2 = await hass.config_entries.flow.async_configure(
                flow_id, user_input={"irk": irk_value}
            )
            rtype2 = str(result2.get("type", ""))

            if "create_entry" in rtype2:
                return result2, ""

            errors = result2.get("errors") or {}
            if errors:
                err_detail = ", ".join(f"{k}: {v}" for k, v in errors.items())
                # Which spelling by its length only: part of a key in the log is part of the key (ws_common's rule).
                _LOGGER.debug("private_ble flow errors for a key of %d characters: %s",
                              len(irk_value), err_detail)
                _abort_flow()
                return None, err_detail

            _abort_flow()
            return None, f"flow returned {rtype2}"
        except Exception as e:
            _quiet_error("ws_irk:try_create_entry")
            _abort_flow()
            return None, str(e)

    try:
        created = None
        all_errors: list[str] = []
        for fmt in irk_formats:
            result, err_detail = await _try_create_entry(fmt)
            if result:
                created = result
                break
            if err_detail:
                all_errors.append(err_detail)

        if created:
            entry = created.get("result")
            if entry and device_name:
                hass.config_entries.async_update_entry(entry, title=device_name)
            # Force resolver refresh. The key's id as the resolver holds it
            # (whichever byte order the entry took), so the panel can name
            # it and give it to a person (views/iphone_irk.js linkKey).
            canonical_id = ""
            try:
                resolver = await _get_ble_resolver(hass)
                await resolver.async_load()
                canonical_id = await tracked_id(hass, irk_bytes)
            except Exception:
                _quiet_error("ws_irk:add_irk_resolver")
                pass
            connection.send_result(msg["id"], {
                "ok": True, "duplicate": False,
                "message": f"IRK registered as '{device_name}'",
                "entry_id": entry.entry_id if entry else None,
                "canonical_id": canonical_id,
            })
        else:
            # Determine the most helpful error message
            unique_errors = list(dict.fromkeys(all_errors))  # deduplicate preserving order
            if any("irk_not_found" in e for e in unique_errors):
                connection.send_error(msg["id"], "irk_not_found",
                    "IRK is valid but no matching device was detected. "
                    "The device must be actively broadcasting nearby (Bluetooth on, in range of a scanner). "
                    "Make sure the device is awake and near a scanner, then try again.")
            elif any("irk_not_valid" in e for e in unique_errors):
                connection.send_error(msg["id"], "irk_not_valid",
                    "IRK format not recognised by HA. Try plain hex (32 chars), "
                    "base64, or irk:-prefixed base64 from Apple Keychain.")
            else:
                detail = "; ".join(unique_errors) if unique_errors else "unknown"
                connection.send_error(msg["id"], "flow_failed",
                    f"Could not create Private BLE Device entry ({detail}). "
                    "Make sure the 'Private BLE Device' integration is available in HA "
                    "(Settings → Devices & Services → Add Integration → search 'Private BLE').")
    except Exception as err:
        _LOGGER.warning("private_ble_add_irk failed: %s", err, exc_info=True)
        connection.send_error(msg["id"], "add_failed",
            f"Failed to add IRK: {err}. Make sure 'Private BLE Device' integration is available in HA.")


@websocket_api.websocket_command({
    "type": "padspan_ha/private_ble_delete_irk",
    vol.Required("entry_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_private_ble_delete_irk(hass: HomeAssistant, connection, msg) -> None:
    """Delete a Private BLE Device config entry by entry_id."""
    entry_id = str(msg.get("entry_id", "")).strip()
    if not entry_id:
        connection.send_error(msg["id"], "invalid_entry", "Pick a phone first.")
        return
    entry = hass.config_entries.async_get_entry(entry_id)
    if not entry or entry.domain != "private_ble_device":
        connection.send_error(msg["id"], "not_found", "That phone isn't in Private BLE Device any more.")
        return
    try:
        await hass.config_entries.async_remove(entry_id)
        # Refresh resolver so status reflects the deletion
        try:
            resolver = await _get_ble_resolver(hass)
            await resolver.async_load()
        except Exception:
            _quiet_error("ws_irk:private_ble_delete_irk")
            pass
        connection.send_result(msg["id"], {"ok": True, "removed": entry.title or entry_id})
    except Exception as err:
        connection.send_error(msg["id"], "remove_failed", str(err))
