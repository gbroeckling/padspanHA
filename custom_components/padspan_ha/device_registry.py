# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
PadSpan HA — Device Registry
===============================
Stable device identity registry. Each physical device gets an immutable
``padspan_id`` (format: ``ps_<12 hex chars>``) that never changes regardless
of BLE MAC rotation, iBeacon UUID changes, or firmware updates.

All other stores (calibration, beacon positions, presence coordinator state)
reference padspan_id instead of volatile BLE addresses.

Storage: ``.storage/padspan_ha.devices``
"""

import hashlib
import re
import secrets
import logging
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .safe_store import async_load_readable

_LOGGER = logging.getLogger(__name__)

DEVICE_REGISTRY_STORE_KEY = "padspan_ha.devices"
STORE_VERSION = 1

# Ephemeral cache for transient devices (not persisted)
_EPHEMERAL_MAX = 2000
# NOTE: only _EPHEMERAL_MAX (count-based LRU eviction, see resolve_or_create's
# `while len(self._ephemeral) > _EPHEMERAL_MAX: popitem` below) is actually
# wired up. This TTL constant is not read anywhere in this file — a
# time-based eviction was evidently intended but never implemented, so an
# ephemeral entry can currently only age out by being pushed out of the LRU
# by newer ones, never by wall-clock time alone.
_EPHEMERAL_TTL_S = 3600  # 1 hour


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# A saved device whose ID is random (_gen_padspan_id), not worked out from a key: Enhanced security sends only these
# IDs as they are to someone who is not an administrator (ws_common._refresh_safe_ids). Set when such a device is
# made; a device saved before the mark existed has none, so its ID gets a stand-in.
RANDOM_ID = "random_id"


def _gen_padspan_id() -> str:
    """Generate a stable padspan device ID: ps_ + 12 hex chars."""
    return f"ps_{secrets.token_hex(6)}"


def _ephemeral_padspan_id(nk: str) -> str:
    """An unregistered device's ID, the same every time for the same key.

    It was random, from a 2,000-key cache that holds about 1,000 devices (two
    keys each). Near a busy street every build walks thousands of them in the
    same order, so each was pushed out before it came round again and got a
    new ID every build (issue #91) — and each new ID read as a new departure
    to Lost & Found. Derived from the key, an evicted entry comes back as
    itself. Same shape as a random one (ps_ + 12 hex)."""
    return "ps_" + hashlib.blake2b(nk.encode("utf-8"), digest_size=6,
                                   person=b"padspan-ephem").hexdigest()


def key_padspan_id(key: str) -> str:
    """The PadSpan ID a key's device has while it is not saved: what resolve_or_create gives it, the same every time
    for the same key. Worked out one way from the key, so it never spells the key (an IRK, an iBeacon's id)."""
    return _ephemeral_padspan_id(_normalize_key(key))


# A phone's key in any spelling PadSpan stores (irk:<hex> as the resolver writes it, IRK:<HEX> as Follow keeps it,
# ESPresense's ble:IRK:<HEX>, with ":", "-" or " " between bytes): one key, so one PadSpan ID.
_IRK_KEY_RE = re.compile(r"(?i)(?:ble:)?irk:((?:[0-9a-f]{2}[:\- ]?){15}[0-9a-f]{2})")


def _normalize_key(key: str) -> str:
    """Normalize a volatile key for index lookup, and for the ID worked out from it (_ephemeral_padspan_id): every
    path that names one device gives the same key here. A phone's key, in any spelling PadSpan stores, is irk:<its
    hex in lower case> (the resolver's own spelling, so the IDs of phones it found stay as they were). Its byte order
    is kept: each phone has one order everywhere PadSpan spells it, and a new order would give phones a new ID."""
    k = str(key or "").strip()
    irk = _IRK_KEY_RE.fullmatch(k)
    if irk:
        return "irk:" + re.sub(r"[^0-9a-f]", "", irk.group(1).lower())
    # MAC addresses: uppercase
    if len(k) == 17 and k.count(":") == 5:
        return k.upper()
    # ble: prefix — index both with and without
    if k.startswith("ble:"):
        return k[4:].upper() if len(k) > 4 and k[4:].count(":") == 5 else k
    return k


class _NotedOrder(OrderedDict):
    """A copy of the ephemeral cache (DeviceRegistry.frozen) that notes each
    key it was asked for (moved to the end) or given, with its id, in order."""

    def __init__(self, source: OrderedDict) -> None:
        self.noted: list[tuple[str, str]] | None = None
        super().__init__(source)
        self.noted = []

    def __setitem__(self, key: str, value: str) -> None:
        super().__setitem__(key, value)
        if self.noted is not None:
            self.noted.append((key, value))

    def move_to_end(self, key: str, last: bool = True) -> None:
        super().move_to_end(key, last)
        self.noted.append((key, self[key]))


class DeviceRegistry:
    """Stable device identity registry for PadSpan HA.

    Each physical device gets a unique, immutable ``padspan_id``.
    Volatile identifiers (BLE MAC, iBeacon UUID, canonical_id, entity_id)
    are linked to the padspan_id through an identity index.

    The ``resolve()`` method is O(1) — safe for the 10s poll loop.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = Store(hass, STORE_VERSION, DEVICE_REGISTRY_STORE_KEY)
        self._devices: dict[str, dict[str, Any]] = {}  # padspan_id → device record
        self._index: dict[str, str] = {}  # normalized volatile key → padspan_id
        # Ephemeral LRU for transient devices (not persisted)
        self._ephemeral: OrderedDict[str, str] = OrderedDict()  # volatile_key → padspan_id
        self._dirty = False

    async def async_load(self) -> None:
        """Load from disk and rebuild the in-memory index."""
        loaded = await async_load_readable(self._store, lambda d: isinstance(d, dict) and "devices" in d)
        if isinstance(loaded, dict) and "devices" in loaded:
            self._devices = loaded.get("devices") or {}
        else:
            self._devices = {}
        self._rebuild_index()
        _LOGGER.debug("DeviceRegistry loaded: %d devices, %d index entries",
                      len(self._devices), len(self._index))

    def _rebuild_index(self) -> None:
        """Rebuild the volatile-key → padspan_id index from device records."""
        self._index.clear()
        for pid, dev in self._devices.items():
            if not isinstance(dev, dict):
                continue
            for ident in (dev.get("identities") or []):
                if not isinstance(ident, dict):
                    continue
                val = ident.get("value", "")
                if val:
                    nk = _normalize_key(val)
                    self._index[nk] = pid
                    # Also index with ble: prefix stripped and added
                    if nk.count(":") == 5 and len(nk) == 17:
                        self._index[f"ble:{nk}"] = pid
                    if val != nk:
                        self._index[val] = pid

    async def _async_save(self) -> None:
        """Persist devices to disk."""
        await self._store.async_save({"version": STORE_VERSION, "devices": self._devices})
        self._dirty = False

    # ── Resolution (hot path — called every 10s poll) ─────────────────────

    def resolve(self, volatile_key: str) -> str | None:
        """Return padspan_id for any volatile key, or None.

        O(1) lookup — safe for the poll loop.
        """
        nk = _normalize_key(volatile_key)
        pid = self._index.get(nk)
        if pid:
            return pid
        # Also try with ble: prefix
        pid = self._index.get(f"ble:{nk}")
        if pid:
            return pid
        # Try the raw key
        pid = self._index.get(volatile_key)
        if pid:
            return pid
        # Check ephemeral cache
        pid = self._ephemeral.get(nk)
        if pid:
            self._ephemeral.move_to_end(nk)
            return pid
        return None

    def resolve_or_create(self, volatile_key: str, kind: str = "mac",
                          meta: dict | None = None, persist: bool = False) -> str:
        """Resolve a volatile key, or create a new device.

        By default, new devices go to the ephemeral cache (not persisted).
        Set persist=True to write to persistent storage immediately
        (used when labeling or referencing from another store).
        """
        pid = self.resolve(volatile_key)
        if pid:
            return pid

        nk = _normalize_key(volatile_key)

        # Create new padspan_id: an ephemeral one is the key's own (see
        # _ephemeral_padspan_id), a persisted one random. A phone's key (irk:, as
        # _normalize_key spells every one) keeps its own when first saved too:
        # one worked out from 128 secret bits never leads back to them, and its
        # tag id and entities are named after it (entity_identity.padspan_id_of),
        # so its ID never changes by itself (it did when its unsaved entry had left
        # the cache). Not marked random: Enhanced security treats it as a promoted
        # one (_promote_ephemeral).
        derived = _ephemeral_padspan_id(nk)
        own = persist and nk.startswith("irk:") and derived not in self._devices
        pid = derived if own or not persist else _gen_padspan_id()
        while pid in self._devices and not own:
            pid = _gen_padspan_id()

        if persist:
            self._devices[pid] = {
                "padspan_id": pid,
                "created_at": _now_iso(),
                "label": None,
                "labeled_at": None,
                "device_type": "unknown",
                "identities": [{"kind": kind, "value": volatile_key}],
                "merged_from": [],
                "meta": meta or {},
                **({} if own else {RANDOM_ID: True}),
            }
            self._index[nk] = pid
            self._index[volatile_key] = pid
            if nk.count(":") == 5 and len(nk) == 17:
                self._index[f"ble:{nk}"] = pid
            self._dirty = True
        else:
            # Ephemeral — not saved to disk
            self._ephemeral[nk] = pid
            self._ephemeral[volatile_key] = pid
            # Evict oldest if over limit
            while len(self._ephemeral) > _EPHEMERAL_MAX:
                self._ephemeral.popitem(last=False)

        return pid

    def _promote_ephemeral(self, volatile_key: str) -> str | None:
        """Promote an ephemeral device to persistent storage.

        Returns padspan_id if promoted, None if not found in ephemeral.
        """
        nk = _normalize_key(volatile_key)
        pid = self._ephemeral.get(nk) or self._ephemeral.get(volatile_key)
        if not pid:
            return None
        if pid in self._devices:
            return pid  # already persistent

        # Create persistent record
        self._devices[pid] = {
            "padspan_id": pid,
            "created_at": _now_iso(),
            "label": None,
            "labeled_at": None,
            "device_type": "unknown",
            "identities": [{"kind": "mac", "value": volatile_key}],
            "merged_from": [],
            "meta": {},
        }
        self._index[nk] = pid
        self._index[volatile_key] = pid
        if nk.count(":") == 5 and len(nk) == 17:
            self._index[f"ble:{nk}"] = pid
        self._dirty = True

        # Clean from ephemeral
        self._ephemeral.pop(nk, None)
        self._ephemeral.pop(volatile_key, None)
        return pid

    def frozen(self) -> "DeviceRegistry":
        """A copy to read off the event loop (the snapshot build, #118): the
        index, the ephemeral ids and each device's record as they are now (a
        record is copied too: a label is set in it in place). It answers as
        this registry would; what its ephemeral cache was asked for and made
        is noted (its _ephemeral.noted), for remember_ephemeral here, on the
        loop. Nothing is saved from it."""
        twin = DeviceRegistry.__new__(DeviceRegistry)
        twin.hass = twin._store = None
        twin._devices = {pid: dict(dev) if isinstance(dev, dict) else dev for pid, dev in self._devices.items()}
        twin._index = dict(self._index)
        twin._ephemeral = _NotedOrder(self._ephemeral)
        twin._dirty = False
        return twin

    def remember_ephemeral(self, twin: "DeviceRegistry") -> None:
        """The ephemeral ids a copy of this registry (frozen) used and made,
        in that order, each made the newest here as resolve() and
        resolve_or_create() make it; then held to _EPHEMERAL_MAX as they hold
        it. Keeps the id of a device on the screen for when someone names it
        (async_set_label)."""
        cache = self._ephemeral
        for key, pid in getattr(twin._ephemeral, "noted", None) or ():
            cache[key] = pid
            cache.move_to_end(key)
        while len(cache) > _EPHEMERAL_MAX:
            cache.popitem(last=False)

    def index_keys(self) -> list[str]:
        """Every key resolve() finds a saved device by (the ephemeral cache's
        are not; get() has no record for theirs)."""
        return list(self._index)

    # ── Device CRUD ───────────────────────────────────────────────────────

    def get(self, padspan_id: str) -> dict | None:
        """Get full device record by padspan_id."""
        return self._devices.get(padspan_id)

    def get_label(self, padspan_id: str) -> str | None:
        """Get label for a device, or None."""
        dev = self._devices.get(padspan_id)
        return dev.get("label") if dev else None

    def get_label_by_key(self, volatile_key: str) -> str | None:
        """Convenience: resolve volatile key then get label."""
        pid = self.resolve(volatile_key)
        return self.get_label(pid) if pid else None

    async def async_set_label(self, padspan_id: str, label: str) -> None:
        """Set a device's label. Promotes from ephemeral if needed."""
        dev = self._devices.get(padspan_id)
        if not dev:
            # Try promoting from ephemeral
            # (the padspan_id might be in ephemeral — search by pid)
            for k, p in list(self._ephemeral.items()):
                if p == padspan_id:
                    self._promote_ephemeral(k)
                    break
            dev = self._devices.get(padspan_id)
        if not dev:
            return
        dev["label"] = str(label).strip() if label else None
        dev["labeled_at"] = _now_iso() if label else None
        await self._async_save()

    async def async_delete_label(self, padspan_id: str) -> None:
        """Remove a device's label."""
        dev = self._devices.get(padspan_id)
        if dev:
            dev["label"] = None
            dev["labeled_at"] = None
            await self._async_save()

    async def async_add_identity(self, padspan_id: str, kind: str, value: str) -> None:
        """Link an additional volatile key to an existing device."""
        dev = self._devices.get(padspan_id)
        if not dev:
            return
        # Check if this identity is already on another device
        existing_pid = self.resolve(value)
        if existing_pid and existing_pid != padspan_id:
            # The guard doing its job (it keeps two devices from being merged),
            # not something the user can act on from the log: debug, counted.
            _LOGGER.debug("Identity %s already belongs to %s, not adding to %s",
                          value, existing_pid, padspan_id)
            from .telemetry import bump  # noqa: PLC0415
            bump(self.hass, "device_identity_refused")
            return
        # Add if not already present
        idents = dev.setdefault("identities", [])
        if not any(i.get("value") == value for i in idents):
            idents.append({"kind": kind, "value": value})
            nk = _normalize_key(value)
            self._index[nk] = padspan_id
            self._index[value] = padspan_id
            if nk.count(":") == 5 and len(nk) == 17:
                self._index[f"ble:{nk}"] = padspan_id
            await self._async_save()

    async def async_move_identity(self, old: str, new: str, *also: str) -> None:
        """`old` is no device any more: what had it has the key `new` (with its
        saved id and label), unless `new` or one of `also`, its other keys, has
        a saved device of its own. Then `old` is only dropped, and its device
        with it if that was all it had."""
        pid = next((p for p in (self._index.get(k) for k in (_normalize_key(old), old, old.upper())) if p in self._devices), None)
        if pid is None:
            return
        own = next((p for p in (self._index.get(_normalize_key(k)) for k in (new, *also) if k) if p in self._devices), None)
        dev = self._devices[pid]
        kept = [i for i in (dev.get("identities") or []) if str((i or {}).get("value") or "").upper() != old.upper()]
        dev["identities"] = kept if own else [*kept, {"kind": "ibeacon", "value": new}]
        if not dev["identities"]:
            del self._devices[pid]
        for key in (new, _normalize_key(new)):
            self._ephemeral.pop(key, None)
        self._rebuild_index()
        await self._async_save()

    async def async_merge(self, keep_id: str, absorb_id: str) -> bool:
        """Merge two devices. All identities from absorb_id move to keep_id.

        absorb_id is removed from the registry. Its padspan_id is recorded
        in keep_id's merged_from list.
        """
        keep = self._devices.get(keep_id)
        absorb = self._devices.get(absorb_id)
        if not keep or not absorb:
            return False

        # Move identities
        for ident in (absorb.get("identities") or []):
            if not any(i.get("value") == ident.get("value") for i in keep.get("identities", [])):
                keep.setdefault("identities", []).append(ident)

        # Record merge
        keep.setdefault("merged_from", []).append(absorb_id)

        # Transfer label if keep doesn't have one
        if not keep.get("label") and absorb.get("label"):
            keep["label"] = absorb["label"]
            keep["labeled_at"] = absorb.get("labeled_at")

        # Remove absorbed device
        del self._devices[absorb_id]

        # Rebuild index
        self._rebuild_index()
        await self._async_save()
        return True

    async def async_delete(self, padspan_id: str) -> None:
        """Delete a device entirely."""
        self._devices.pop(padspan_id, None)
        self._rebuild_index()
        await self._async_save()

    # ── Bulk queries ──────────────────────────────────────────────────────

    def all_devices(self) -> dict[str, dict]:
        """Return all persistent devices."""
        return dict(self._devices)

    def all_labeled(self) -> dict[str, dict]:
        """Return only devices with labels."""
        return {pid: dev for pid, dev in self._devices.items()
                if isinstance(dev, dict) and dev.get("label")}

    def device_count(self) -> int:
        return len(self._devices)

    def find_by_label(self, label: str) -> str | None:
        """Find padspan_id by exact label match."""
        label = str(label).strip()
        for pid, dev in self._devices.items():
            if isinstance(dev, dict) and dev.get("label") == label:
                return pid
        return None

    # ── Migration ─────────────────────────────────────────────────────────

    async def async_migrate_from_object_store(self, object_store: Any) -> dict[str, int]:
        """One-time migration from ObjectStore to DeviceRegistry.

        Groups entries by label to detect cross-stored duplicates.
        Returns {migrated, merged, skipped}.
        """
        if not object_store:
            return {"migrated": 0, "merged": 0, "skipped": 0}

        all_labels = object_store.all()
        if not all_labels:
            return {"migrated": 0, "merged": 0, "skipped": 0}

        stats = {"migrated": 0, "merged": 0, "skipped": 0}

        # Group by label to detect cross-stored duplicates
        by_label: dict[str, list[tuple[str, dict]]] = {}
        for key, val in all_labels.items():
            if not isinstance(val, dict):
                continue
            # Skip entries already in the device registry (backfill mode)
            if self.resolve(key):
                stats["skipped"] += 1
                continue
            label = val.get("label", "")
            if label:
                by_label.setdefault(label, []).append((key, val))
            else:
                # No label — create individual device
                pid = _gen_padspan_id()
                kind = "ibeacon" if key.startswith("ibeacon:") else "irk" if key.startswith("irk:") else "mac"
                self._devices[pid] = {
                    "padspan_id": pid,
                    "created_at": val.get("tagged_at", _now_iso()),
                    "label": None,
                    "labeled_at": None,
                    "device_type": "unknown",
                    "identities": [{"kind": kind, "value": key}],
                    "merged_from": [],
                    "meta": {},
                    RANDOM_ID: True,
                }
                stats["migrated"] += 1

        # For each label group, create one device with all identities
        # (or link to existing device if label already in registry)
        for label, entries in by_label.items():
            # Check if a device with this label already exists
            existing_pid = self.find_by_label(label)
            if existing_pid:
                # Backfill: add new identities to existing device
                for key, val in entries:
                    kind = "ibeacon" if key.startswith("ibeacon:") else "irk" if key.startswith("irk:") else "entity" if key.startswith("entity:") else "mac"
                    idents = self._devices[existing_pid].setdefault("identities", [])
                    if not any(i.get("value") == key for i in idents):
                        idents.append({"kind": kind, "value": key})
                        nk = _normalize_key(key)
                        self._index[nk] = existing_pid
                        self._index[key] = existing_pid
                stats["merged"] += len(entries)
                continue

            pid = _gen_padspan_id()
            while pid in self._devices:
                pid = _gen_padspan_id()
            identities = []
            created_at = None
            for key, val in entries:
                kind = "ibeacon" if key.startswith("ibeacon:") else "irk" if key.startswith("irk:") else "entity" if key.startswith("entity:") else "mac"
                identities.append({"kind": kind, "value": key})
                ts = val.get("tagged_at")
                if ts and (not created_at or ts < created_at):
                    created_at = ts

            self._devices[pid] = {
                "padspan_id": pid,
                "created_at": created_at or _now_iso(),
                "label": label,
                "labeled_at": created_at or _now_iso(),
                "device_type": "unknown",
                "identities": identities,
                "merged_from": [],
                "meta": {},
                RANDOM_ID: True,
            }
            stats["migrated"] += 1
            if len(entries) > 1:
                stats["merged"] += len(entries) - 1

        self._rebuild_index()
        await self._async_save()
        _LOGGER.info("DeviceRegistry migration: %d devices, %d merged, %d skipped",
                      stats["migrated"], stats["merged"], stats["skipped"])
        return stats

    async def async_flush_dirty(self) -> None:
        """Save if there are pending changes."""
        if self._dirty:
            await self._async_save()
