# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
HA Tags integration — three features:

1. Room-change tag events: emit tag_scanned when followed objects change rooms
2. NFC tap-to-identify: listen for tag_scanned, auto-label nearest BLE object
3. Companion phone auto-linkage: auto-track scanning phone's BLE transmitter
"""

import json
import logging
import re
import time
from types import SimpleNamespace
from typing import Any

from homeassistant.core import HomeAssistant, Event, callback, CALLBACK_TYPE

from .const import DOMAIN, DATA_DEVICE_REGISTRY, DATA_SETTINGS, DATA_OBJECTS
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

DATA_TAG_INTEGRATION = "tag_integration"

# Cooldown for room-change tag events (seconds per object). A followed
# object flickering between two rooms at a boundary (or briefly losing and
# regaining its strongest scanner) would otherwise fire a fresh tag_scanned
# — and the automations hanging off it — on every recomputed room, not just
# on a real, settled move. 30s is long enough to absorb that flicker while
# still being short enough that a genuine walk-through-the-house sequence
# still produces one event per room.
# A change inside the cooldown is held, not dropped: once the cooldown
# ends it is sent if the object is still somewhere other than the room
# last reported (Kitchen -> Hall -> Bedroom 20 s apart used to report
# Hall and never Bedroom).
_ROOM_TAG_COOLDOWN_S = 30


def _sanitize_tag_id(key: str) -> str:
    """Convert a PadSpan object key to a valid HA tag_id."""
    return "padspan_" + re.sub(r"[^a-z0-9_]", "_", key.lower().strip())


def _followed_by(key: str, obj: dict[str, Any]) -> set[str]:
    """What a follow names an object by, in capitals: its key, its address, its canonical id, and the address in a
    "ble:" key. The panel follows a BLE or IRK device by its address ("AA:BB:..."), an iBeacon by its key."""
    ids = {str(key).upper(), str(obj.get("address") or "").upper(), str(obj.get("canonical_id") or "").upper()}
    if str(key).lower().startswith("ble:"):
        ids.add(str(key)[4:].upper())
    return ids - {""}


def room_change_tag_id(hass: HomeAssistant, key: str) -> str:
    """The tag id a thing's room changes are sent under (_emit_room_change): its key made a tag id, unless that would
    hold a phone's key: a phone known by its key (entity_identity.moved, in any spelling: irk:, IRK:, ESPresense's
    ble:IRK:), or any key the phone-key rule finds in the tag id (ws_common.key_in). Those go by their PadSpan ID,
    padspan_ps_<12 hex digits>: the one their entities are named after (entity_identity.padspan_id_of: the saved
    device's, else the one worked out one way from the key), whatever ID that is today: this changes no ID. The card
    works a phone not heard now out from the spelling its source will give it (_heard_as), through this same function.
    Home Assistant keeps each tag scanned in its tag list, and its tag entity carries the id, which everyone signed in
    reads. Every other key as it always was."""
    from .entity_identity import moved, padspan_id_of  # noqa: PLC0415 - the one rule for which keys name nothing
    from .ws_common import key_in  # noqa: PLC0415 - the phone-key rule
    tag = _sanitize_tag_id(key)
    if not moved(str(key)) and not key_in(hass, tag):
        return tag
    return "padspan_" + padspan_id_of(hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY), str(key))


# The tag ids earlier versions sent a phone's room changes under: its key made a tag id (padspan_irk_<key>, and
# ESPresense's padspan_ble_irk_<key>; a tag id is lower case with "_" for anything else, so only the key's hex is
# left of any spelling). PadSpan's own, and each holds the key: removed at start (remove_key_tags).
_OLD_KEY_TAG_RE = re.compile(r"(?i)padspan_(?:ble_)?irk_[0-9a-f]{32}(?![0-9a-f])")
OLD_TAG_ISSUE = "old_tag_ids"


def is_old_key_tag(hass: HomeAssistant, tag_id: Any) -> bool:
    """A room-change tag an earlier version made for a phone: padspan_irk_ (or ESPresense's padspan_ble_irk_) and its
    key, in any spelling the phone-key rule knows. Nothing else is: not a user's tag, not another kind's."""
    from .ws_common import key_in  # noqa: PLC0415
    t = str(tag_id or "")
    return t.lower().startswith(("padspan_irk_", "padspan_ble_irk_")) and key_in(hass, t)


def _key_of_old_tag(hass: HomeAssistant, old: str) -> str:
    """The key an old phone tag id was made from, as PadSpan's own objects spell it: the one heard now whose tag id
    it was, else the resolver's spelling (irk:<hex>, ESPresense's ble:IRK:<HEX>)."""
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    data = getattr(coord, "data", None)
    for k in (data if isinstance(data, dict) else {}):
        if isinstance(k, str) and _sanitize_tag_id(k) == old.lower():
            return k
    tail = old.lower().split("irk_", 1)[1]
    return f"ble:IRK:{tail.upper()}" if old.lower().startswith("padspan_ble_irk_") else f"irk:{tail}"


async def remove_key_tags(hass: HomeAssistant) -> int:
    """PadSpan's own room-change tags that hold a phone's key (is_old_key_tag), taken out of Home Assistant's tag list
    through its own tag collection, whose removal takes each tag's entity and registry entry with it: they showed the
    key to everyone signed in. How many went; 0 where Home Assistant's tag component is not loaded."""
    store = hass.data.get("tag")             # homeassistant.components.tag.TAG_DATA: its TagStorageCollection
    if store is None or not hasattr(store, "async_items") or not hasattr(store, "async_delete_item"):
        return 0
    gone = 0
    for item in list(store.async_items()):
        tag_id = item.get("id") if isinstance(item, dict) else None
        if is_old_key_tag(hass, tag_id):
            try:
                await store.async_delete_item(tag_id)
                gone += 1
            except Exception:  # noqa: BLE001 - the next start tries again
                _quiet_error("tag_integration:remove_key_tag")
    if gone:
        from .ws_common import _key_stats  # noqa: PLC0415 - phone_keys_stats
        _key_stats(hass)["phone_tags_removed"] += gone
        # The opt-in report's saved count, only while it is on (telemetry.PHONE_TAGS_EVENTS): at the start that
        # replaces them, so a restart before the next report keeps it. A count, never a tag.
        try:
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, "phone_tags:replaced", gone)
        except Exception:  # noqa: BLE001 - a count, never the removal
            _quiet_error("tag_integration:replaced_count")
        _LOGGER.info("Removed %d of PadSpan's old room-change tags that held a phone's key", gone)
    return gone


def waiting_for_old_tags(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Every automation and script that still names an old phone tag id (a Tag trigger's tag_id, a condition, a
    template: anywhere in its own config), each with the tag ids to put in it instead: [(entity_id and name, the new
    ids)], in entity_id order. The old ids themselves are never written out: each holds a key."""
    out: list[tuple[str, str]] = []
    for domain in ("automation", "script"):
        component = hass.data.get(domain)
        for entity in list(getattr(component, "entities", None) or []):
            raw = getattr(entity, "raw_config", None)
            if not raw:
                continue
            try:
                text = json.dumps(raw, default=str)
            except (TypeError, ValueError):
                continue
            new = sorted({room_change_tag_id(hass, _key_of_old_tag(hass, m.group(0)))
                          for m in _OLD_KEY_TAG_RE.finditer(text) if is_old_key_tag(hass, m.group(0))})
            if new:
                name = str(getattr(entity, "name", None) or "")
                eid = str(getattr(entity, "entity_id", "") or "")
                out.append((f"{eid} ({name})" if name and name != eid else eid, ", ".join(new)))
    return sorted(out)


def check_old_tag_ids(hass: HomeAssistant) -> list[tuple[str, str]]:
    """The Repairs notice (Settings → Repairs) for a house where an automation or script still waits for an old
    phone tag id: each one named, with the tag id to put in it. Taken down once none does. Not fixable from the
    notice (the change is in the owner's own automation), a warning, worked out again at every start and after
    automations reload."""
    from homeassistant.helpers import issue_registry as ir  # noqa: PLC0415
    from .ws_common import _key_stats, keys_hidden_everywhere  # noqa: PLC0415 - Repairs is read by everyone signed in
    waiting = waiting_for_old_tags(hass)
    _key_stats(hass)["phone_tag_waiting"] = len(waiting)          # phone_keys_stats: the notice shows while > 0
    if waiting:
        # An automation's id or name may itself spell the old tag id, and with it the key: the rule's stand-in there.
        text = keys_hidden_everywhere(hass, "\n".join(f"- {who}: `{new}`" for who, new in waiting))
        ir.async_create_issue(
            hass, DOMAIN, OLD_TAG_ISSUE, is_fixable=False, is_persistent=False, severity=ir.IssueSeverity.WARNING,
            translation_key=OLD_TAG_ISSUE, translation_placeholders={"waiting": text})
    else:
        ir.async_delete_issue(hass, DOMAIN, OLD_TAG_ISSUE)
    return waiting


def followed_tag_ids(hass: HomeAssistant, followed: str, objects: dict[str, Any]) -> list[str]:
    """The tag ids a followed entry's room changes are sent under (async_emit_room_changes): the key of each object
    heard now that it follows, made a tag id (room_change_tag_id). Heard nowhere now: the entry itself when it is a
    key (an iBeacon's, an IRK's, a "ble:" one), the one its room changes are sent under; none for a bare address,
    which may be a BLE device's (ble:<address>) or a phone's (its IRK): known once it is heard."""
    want = str(followed).upper()
    keys = [k for k, o in (objects or {}).items() if isinstance(o, dict) and want in _followed_by(k, o)]
    if not keys:
        from .entity_identity import key_kind  # noqa: PLC0415 - the one rule for a key's spelling
        keys = _heard_as(hass, str(followed)) if key_kind(followed) not in ("mac", "") else []
    return list(dict.fromkeys(room_change_tag_id(hass, k) for k in keys))


_PHONE_ENTRY_RE = re.compile(r"(?i)(ble:)?irk:([0-9a-f]{32})")


def _heard_as(hass: HomeAssistant, followed: str) -> list[str]:
    """The object keys a followed entry's thing goes by when it is heard, so its tag ids are worked out from the same
    spelling its room changes will be (for matching only: nothing in the device list changes). A phone's key as Follow
    keeps it (upper case, IRK:<HEX> or BLE:IRK:<HEX>) is spelt as each source that can report it writes it: the
    resolver irk:<hex>, in the byte order it holds the key in (private_ble_resolver); ESPresense ble:IRK:<HEX> when
    ESPresense is read or the entry is in its spelling (espresense_mqtt: the device id upper-cased). Neither known: the
    resolver's spelling. Any other entry as it is."""
    m = _PHONE_ENTRY_RE.fullmatch(followed.strip())
    if not m:
        return [followed]
    from .private_ble_resolver import resolver_held  # noqa: PLC0415
    from .ws_common import _key_orders  # noqa: PLC0415 - every byte order the resolver tries
    hexs = m.group(2).lower()
    orders = set(_key_orders(bytes.fromhex(hexs)))
    res = resolver_held(hass)
    out = [f"irk:{k.hex()}" for k in (res.key_bytes() if res is not None else []) if bytes(k) in orders]
    settings = (hass.data.get(DOMAIN, {}).get(DATA_SETTINGS) or SimpleNamespace(data={})).data or {}
    if m.group(1) or settings.get("espresense_mqtt_enabled"):
        out.append(f"ble:IRK:{hexs.upper()}")
    return list(dict.fromkeys(out)) or [f"irk:{hexs}"]


def _ha_tag_name(hass: HomeAssistant, tag_id: str) -> str:
    """The name the user gave this NFC tag in Home Assistant. It lives on the
    tag's entity (platform "tag", unique_id = the tag id); the tag store's
    items are plain dicts, so reading .name off one never found it and every
    object was labelled "NFC: <tag id>"."""
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        reg = er.async_get(hass)
        eid = reg.async_get_entity_id("tag", "tag", tag_id)
        if eid:
            ent = reg.async_get(eid)
            name = (ent.name or ent.original_name) if ent else None
            if not name:
                st = hass.states.get(eid)
                name = st.attributes.get("friendly_name") if st else None
            if name:
                return str(name)
    except Exception:  # noqa: BLE001 - a missing name falls back to the id
        _quiet_error("tag_integration:ha_tag_name_registry")
        pass
    try:
        store = hass.data.get("tag")
        item = store.async_get_item(tag_id) if store is not None and hasattr(store, "async_get_item") else None
        name = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
        return str(name) if name else ""
    except Exception:  # noqa: BLE001
        _quiet_error("tag_integration:ha_tag_name_store")
        return ""


class TagIntegration:
    """Manages HA Tags ↔ PadSpan integration."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._unsub: CALLBACK_TYPE | None = None
        self._room_tag_last: dict[str, float] = {}  # key → last emit ts
        self._room_tag_sent: dict[str, str] = {}    # key → room last reported
        self._room_tag_held: dict[str, str] = {}    # key → room held by the cooldown
        self._nfc_pending: dict[str, float] = {}  # tag_id → ts of pending NFC identify

    async def async_setup(self) -> None:
        """Start listening for tag_scanned events. Once Home Assistant has started (its tags and automations
        loaded): the old phone tags removed and the Repairs notice worked out (_old_tags); again after automations
        reload."""
        self._unsub = self.hass.bus.async_listen("tag_scanned", self._handle_tag_scanned)
        from homeassistant.helpers import start as ha_start  # noqa: PLC0415
        self._unsubs = [ha_start.async_at_started(self.hass, self._old_tags_at_start),
                        self.hass.bus.async_listen("automation_reloaded", self._old_tags_again)]
        _LOGGER.debug("TagIntegration: listening for tag_scanned events")

    async def _old_tags_at_start(self, _hass: HomeAssistant) -> None:
        try:
            await remove_key_tags(self.hass)
            check_old_tag_ids(self.hass)
        except Exception:  # noqa: BLE001 - the next start tries again
            _quiet_error("tag_integration:old_tags")

    async def _old_tags_again(self, _event: Event) -> None:
        try:
            check_old_tag_ids(self.hass)
        except Exception:  # noqa: BLE001
            _quiet_error("tag_integration:old_tags_again")

    def unload(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        for unsub in getattr(self, "_unsubs", None) or []:
            if callable(unsub):
                unsub()
        self._unsubs = []

    # ── Feature 1: Room-change tag events ────────────────────────────────────

    async def async_emit_room_changes(
        self,
        changes: list[tuple[str, str | None, str]],
        result: dict[str, Any],
    ) -> None:
        """Emit tag_scanned events for followed objects that changed rooms.

        Called from presence_coordinator after room changes are confirmed.
        Only emits for objects in the followed_addrs list.
        """
        settings = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if not settings:
            return
        if not settings.data.get("tags_room_events_enabled", False):
            return

        followed_raw = settings.data.get("followed_addrs") or []
        followed_upper = {str(f).upper() for f in followed_raw}
        if not followed_upper:
            return

        now = time.time()

        for key, old_room, new_room in changes:
            # What is sent is a chain: each event starts in the room the last
            # one ended in. The poll's own "from" room is not always that
            # room: a change inside the cooldown is held and may never be
            # sent, and after the poll starts a device afresh (dropped from
            # the list for a minute, back from away) its next room comes
            # with no "from" at all. Sent as given, Living Room -> Garage
            # went out twice running with nothing between, and an event
            # could start in a room no event had ended in. A device shown
            # again in the room last reported has nothing to report.
            sent = self._room_tag_sent.get(key)
            if sent:
                if new_room == sent:
                    self._room_tag_held.pop(key, None)
                    continue
                old_room = sent
            # A first confirmation (no room before it, as after every restart)
            # is not a room change: it fired padspan_room_change with
            # from_room None for every followed device on each restart.
            if not old_room:
                continue
            # Only emit for followed objects. The panel follows a BLE or IRK
            # device by its ADDRESS ("AA:BB:..."), the object's key is
            # "ble:AA:BB:..." / "irk:...", so comparing the key alone matched
            # only iBeacons (whose key is what is followed) — the coordinator's
            # own follow test checks the address too.
            if not _followed_by(key, result.get(key) or {}) & followed_upper:
                continue

            # Cooldown per object: held, sent when it ends (async_emit_held)
            last = self._room_tag_last.get(key, 0.0)
            if now - last < _ROOM_TAG_COOLDOWN_S:
                self._room_tag_held[key] = new_room
                continue
            if not await self._emit_room_change(key, old_room, new_room, result, now):
                return

    def has_held(self) -> bool:
        return bool(self._room_tag_held)

    async def async_emit_held(self, result: dict[str, Any]) -> None:
        """Send the room changes held by the cooldown once it has passed,
        if the object is still away from the room last reported."""
        now = time.time()
        for key, held_room in list(self._room_tag_held.items()):
            if now - self._room_tag_last.get(key, 0.0) < _ROOM_TAG_COOLDOWN_S:
                continue
            self._room_tag_held.pop(key, None)
            cur = (result.get(key) or {}).get("room") or held_room
            sent = self._room_tag_sent.get(key)
            if cur and sent and cur != sent:
                if not await self._emit_room_change(key, sent, cur, result, now):
                    return

    async def _emit_room_change(self, key: str, old_room: str | None, new_room: str,
                                result: dict[str, Any], now: float) -> bool:
        """tag_scanned + padspan_room_change for one move. False when HA's
        tag component is missing (nothing more can be sent)."""
        self._room_tag_last[key] = now
        self._room_tag_sent[key] = new_room

        tag_id = room_change_tag_id(self.hass, key)

        # Its name in the event, which goes to automations and anyone who listens: the device's words
        # (entity_identity.device_words), never a phone's key, as every name PadSpan sends beyond the
        # administrators' own screens. A phone whose only name is its key goes by its PadSpan ID.
        from .entity_identity import device_words  # noqa: PLC0415
        obj = result.get(key) or {}
        label = device_words(self.hass, key, obj.get("user_label") or obj.get("name") or key)

        try:
            from homeassistant.components.tag import async_scan_tag
            await async_scan_tag(self.hass, tag_id, device_id=None)
            _LOGGER.debug(
                "TagIntegration: emitted tag_scanned for %s (%s → %s), tag_id=%s",
                label, old_room, new_room, tag_id,
            )
        except ImportError:
            _LOGGER.debug("TagIntegration: HA tag component not available")
            return False
        except Exception as err:
            _quiet_error("tag_integration:emit_room_change")
            _LOGGER.debug("TagIntegration: tag emit failed for %s: %s", key, err)

        # Also fire a custom padspan event with richer data for automations
        self.hass.bus.async_fire("padspan_room_change", {
            "object_key": key,
            "label": label,
            "from_room": old_room,
            "to_room": new_room,
            "tag_id": tag_id,
            "timestamp": now,
        })
        return True

    # ── Feature 2 & 3: Handle incoming tag_scanned events ────────────────────

    async def _handle_tag_scanned(self, event: Event) -> None:
        """Handle tag_scanned events for NFC identify + phone auto-linkage."""
        data = event.data or {}
        tag_id = data.get("tag_id", "")
        device_id = data.get("device_id", "")

        # Ignore our own room-change tag events
        if str(tag_id).startswith("padspan_"):
            return

        _LOGGER.debug(
            "TagIntegration: tag_scanned received — tag_id=%s, device_id=%s",
            tag_id, device_id,
        )

        settings = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if not settings:
            return

        # Feature 3: Auto-link companion phone
        if device_id and settings.data.get("tags_phone_autolink_enabled", False):
            await self._try_autolink_phone(device_id)

        # Feature 2: NFC tap-to-identify
        if device_id and settings.data.get("tags_nfc_identify_enabled", False):
            await self._try_nfc_identify(tag_id, device_id)

    # ── Feature 2: NFC tap-to-identify ───────────────────────────────────────

    async def _try_nfc_identify(self, tag_id: str, device_id: str) -> None:
        """When a phone scans an NFC tag, label the nearest unidentified BLE object.

        Logic:
        1. Find which room the scanning phone is in (via its BLE transmitter)
        2. Find unidentified BLE objects in that room
        3. Pick the strongest-signal unidentified object
        4. Label it with the NFC tag name and follow it
        """
        try:
            phone_room = await self._get_phone_room(device_id)
            if not phone_room:
                _LOGGER.debug("TagIntegration NFC: scanning phone not in any room")
                return

            # Get current snapshot objects
            presence_coord = self.hass.data.get(DOMAIN, {}).get("presence_coordinator")
            if not presence_coord or not presence_coord.data:
                return

            obj_store = self.hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)

            # Find unidentified objects in the same room as the phone
            candidates: list[tuple[str, dict[str, Any]]] = []
            for key, obj in presence_coord.data.items():
                obj_room = obj.get("room")
                if obj_room != phone_room:
                    continue
                # Skip already identified/labelled objects
                if obj.get("user_label") or obj.get("identified"):
                    continue
                if obj_store and obj_store.get(key):
                    continue
                # Only BLE-type objects (not HA entities)
                kind = obj.get("kind", "")
                if kind not in ("ble", "private_ble", "ibeacon"):
                    continue
                candidates.append((key, obj))

            if not candidates:
                _LOGGER.debug(
                    "TagIntegration NFC: no unidentified objects in room '%s'",
                    phone_room,
                )
                # Fire event so frontend can show feedback
                self.hass.bus.async_fire("padspan_nfc_identify_result", {
                    "success": False,
                    "reason": "no_candidates",
                    "room": phone_room,
                    "tag_id": tag_id,
                })
                return

            # Pick the one with the strongest RSSI: an NFC tap only tells us
            # WHICH ROOM the phone was in, not which of several unidentified
            # objects the person actually meant. The strongest signal is the
            # object physically closest to the scanners covering that room —
            # the best available proxy for "the one the phone tapped near" —
            # so ties are broken toward proximity rather than, say, first-seen.
            best_key = None
            best_rssi = -999.0
            best_obj = None
            for key, obj in candidates:
                rssi = obj.get("rssi") or -100
                if rssi > best_rssi:
                    best_rssi = rssi
                    best_key = key
                    best_obj = obj

            if not best_key or not best_obj:
                return

            # Generate a label from the tag
            # Use the tag name if available, otherwise "NFC Tagged Object"
            label = f"NFC: {tag_id[:20]}"

            label = _ha_tag_name(self.hass, tag_id) or label

            # Label and follow the object
            follow_key = best_key.upper()
            if obj_store:
                await obj_store.async_set(best_key, label)
                await obj_store.async_set(follow_key, label)

            # Add to followed list
            st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if st:
                followed_list = list(st.data.get("followed_addrs") or [])
                existing_upper = {f.upper() for f in followed_list}
                if follow_key not in existing_upper:
                    followed_list.append(follow_key)
                    await st.async_set(followed_addrs=followed_list)

            _LOGGER.info(
                "TagIntegration NFC: identified %s as '%s' in room '%s' (RSSI: %.0f)",
                best_key, label, phone_room, best_rssi,
            )

            # Fire event for frontend feedback
            self.hass.bus.async_fire("padspan_nfc_identify_result", {
                "success": True,
                "object_key": best_key,
                "label": label,
                "room": phone_room,
                "rssi": best_rssi,
                "tag_id": tag_id,
            })

        except Exception as err:
            _LOGGER.warning("TagIntegration NFC identify failed: %s", err)

    # ── Feature 3: Companion phone auto-linkage ──────────────────────────────

    async def _try_autolink_phone(self, device_id: str) -> None:
        """When a phone scans any NFC tag, auto-track its BLE transmitter if not already."""
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er

            dev_reg = dr.async_get(self.hass)
            ent_reg = er.async_get(self.hass)

            # Find the device
            device = dev_reg.async_get(device_id)
            if not device:
                return

            # Check if it's a mobile_app device
            is_mobile = any(
                ident[0] == "mobile_app" for ident in (device.identifiers or set())
            )
            if not is_mobile:
                return

            # Find its BLE transmitter entity
            ble_entity = None
            for entity in ent_reg.entities.values():
                if entity.device_id != device_id:
                    continue
                if entity.platform != "mobile_app":
                    continue
                if "ble_transmitter" not in entity.entity_id:
                    continue
                ble_entity = entity
                break

            if not ble_entity:
                _LOGGER.debug("TagIntegration autolink: no BLE transmitter for device %s", device_id)
                return

            # Read transmitter state
            state_obj = self.hass.states.get(ble_entity.entity_id)
            if not state_obj:
                return

            attrs = state_obj.attributes or {}
            transmitting_id = (
                attrs.get("transmitting_id")
                or attrs.get("id")
                or attrs.get("uuid")
                or ""
            )
            if not transmitting_id and state_obj.state and len(state_obj.state) > 30:
                transmitting_id = state_obj.state

            if not transmitting_id:
                return

            # Parse UUID-Major-Minor out of the HA Companion App's BLE
            # Transmitter sensor value, which packs all three into one
            # dash-joined string (uuid-major-minor) rather than exposing them
            # as separate attributes. This exact block is duplicated verbatim
            # in _get_phone_room below — both need the identical parse but
            # are independent small helpers with different failure handling
            # around them, so the duplication is deliberate rather than an
            # oversight; keep any future fix to this parsing in sync in both
            # places.
            parts = transmitting_id.rsplit("-", 2)
            uuid_str = ""
            major = 0
            minor = 0
            if len(parts) >= 3:
                try:
                    minor = int(parts[-1])
                    major = int(parts[-2])
                    uuid_str = parts[-3] if "-" not in parts[-3] else "-".join(transmitting_id.split("-")[:-2])
                except (ValueError, IndexError):
                    uuid_str = transmitting_id
            if not uuid_str:
                uuid_str = transmitting_id

            uuid_clean = uuid_str.lower().strip()
            if len(uuid_clean) == 32:
                uuid_clean = f"{uuid_clean[:8]}-{uuid_clean[8:12]}-{uuid_clean[12:16]}-{uuid_clean[16:20]}-{uuid_clean[20:]}"

            ibeacon_key = f"ibeacon:{uuid_clean}:{major}:{minor}"
            follow_key = ibeacon_key.upper()

            # Check if already followed
            st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if not st:
                return
            followed_list = list(st.data.get("followed_addrs") or [])
            existing_upper = {f.upper() for f in followed_list}
            if follow_key in existing_upper:
                return  # already tracked

            # Auto-follow
            device_name = device.name or device.name_by_user or "Phone"
            obj_store = self.hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
            if obj_store:
                await obj_store.async_set(ibeacon_key, device_name)
                await obj_store.async_set(follow_key, device_name)

            followed_list.append(follow_key)
            await st.async_set(followed_addrs=followed_list)

            _LOGGER.info(
                "TagIntegration autolink: auto-tracked phone '%s' (%s)",
                device_name, ibeacon_key,
            )

            self.hass.bus.async_fire("padspan_phone_autolinked", {
                "device_id": device_id,
                "device_name": device_name,
                "ibeacon_key": ibeacon_key,
            })

        except Exception as err:
            _quiet_error("tag_integration:try_autolink_phone")
            _LOGGER.debug("TagIntegration autolink failed: %s", err)

    # ── Helper: find which room a phone is in ────────────────────────────────

    async def _get_phone_room(self, device_id: str) -> str | None:
        """Find the room a scanning phone is currently in via its BLE transmitter."""
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er

            dev_reg = dr.async_get(self.hass)
            ent_reg = er.async_get(self.hass)

            device = dev_reg.async_get(device_id)
            if not device:
                return None

            # Find the BLE transmitter entity for this device
            for entity in ent_reg.entities.values():
                if entity.device_id != device_id:
                    continue
                if entity.platform != "mobile_app":
                    continue
                if "ble_transmitter" not in entity.entity_id:
                    continue

                state_obj = self.hass.states.get(entity.entity_id)
                if not state_obj:
                    continue

                attrs = state_obj.attributes or {}
                transmitting_id = (
                    attrs.get("transmitting_id")
                    or attrs.get("id")
                    or attrs.get("uuid")
                    or ""
                )
                if not transmitting_id:
                    continue

                # Parse to ibeacon key, then look up in presence data
                parts = transmitting_id.rsplit("-", 2)
                uuid_str = ""
                major = 0
                minor = 0
                if len(parts) >= 3:
                    try:
                        minor = int(parts[-1])
                        major = int(parts[-2])
                        uuid_str = parts[-3] if "-" not in parts[-3] else "-".join(transmitting_id.split("-")[:-2])
                    except (ValueError, IndexError):
                        uuid_str = transmitting_id
                if not uuid_str:
                    uuid_str = transmitting_id

                uuid_clean = uuid_str.lower().strip()
                if len(uuid_clean) == 32:
                    uuid_clean = f"{uuid_clean[:8]}-{uuid_clean[8:12]}-{uuid_clean[12:16]}-{uuid_clean[16:20]}-{uuid_clean[20:]}"

                ibeacon_key = f"ibeacon:{uuid_clean}:{major}:{minor}"

                # Look up in presence coordinator data
                presence_coord = self.hass.data.get(DOMAIN, {}).get("presence_coordinator")
                if presence_coord and presence_coord.data:
                    # Try both cases
                    for try_key in (ibeacon_key, ibeacon_key.upper()):
                        obj = presence_coord.data.get(try_key)
                        if obj and obj.get("room"):
                            return obj["room"]

            # Fallback: check if the phone has a device_tracker with an area
            for entity in ent_reg.entities.values():
                if entity.device_id != device_id:
                    continue
                if entity.domain != "device_tracker":
                    continue
                state_obj = self.hass.states.get(entity.entity_id)
                if state_obj and state_obj.state not in ("unknown", "unavailable", "not_home"):
                    return state_obj.state

            return None
        except Exception as err:
            _quiet_error("tag_integration:get_phone_room")
            _LOGGER.debug("TagIntegration: get_phone_room failed: %s", err)
            return None
