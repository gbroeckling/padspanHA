# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Does someone look after this device? The one answer.

Asked by everything that treats a stranger differently from someone's device:
the guessing merges (snapshot_builder, D3 to D7), the big crowd's hold (#91),
the throwaway-address eviction, the history's expiry and count cap, the
presence coordinator's background objects, and Lost & Found.

A wrong guess on something someone looks after does real harm: a merge mixes
its signal into new calibration points, gives it another device's label, or
deletes it from history; the hold and the coordinator forget its room, so its
first move after a quiet spell sends no alert. So each of them asks here, and
nothing keeps a list of its own.

Someone looks after a device when its row says so (a label, identified, on a
Home Assistant device, linked to an entity, a phone known by its IRK), or when
a store names it by one of its ids: a label, the device registry, or any store
in KEEPERS below (pins, follows, calibration points, alerts, the robovac's tag,
guest tags, settings that hold a device's key, a 3D look). A store added later
that can name a device goes into KEEPERS, or into NOT_READ with why:
tests/test_looks_after.py walks every Store PadSpan saves and fails on one in
neither. The name links (label_follow.py) are on screen only: they keep the
rows they show a name on listed (keeps_listed), and change no other answer.

Merges that go by an address or a broadcast ID, not a guess (an entity and its
own address, one Eddystone ID, one label on one address), aren't asked.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from .const import (
    DATA_ALERTS,
    DATA_CALIBRATION,
    DATA_DEVICE_REGISTRY,
    DATA_HOUSE3D,
    DATA_LABEL_LINKS,
    DATA_MODEL,
    DATA_OBJECTS,
    DATA_SETTINGS,
    DOMAIN,
)

# The settings that hold a tracked device's key, besides followed_addrs (which
# keeps its own order: shared_beacons._move_follow). shared_beacons moves these
# to a beacon's own key when a shared iBeacon id is told apart, from this list.
KEYED_SETTINGS = ("atlas_3d_carries", "atlas_3d_director_people", "beacon_group_overrides", "beacon_tune_disabled",
                  "device_heights", "locate_self_key", "padspan_automations", "parked_things", "room_tag_map")


def _loose(key: Any) -> str:
    """A key with every way the stores write it taken off (spaces, case, any
    "ble:" in front): two keys any store lookup below finds as one are equal here."""
    k = str(key or "").strip().upper()
    while k.startswith("BLE:"):
        k = k[4:].strip()
    return k


def _texts(value: Any) -> Iterable[str]:
    """Every string in a setting's value, dict keys too, "beacon:" taken off
    (atlas_3d_director_people writes a tag so): what shared_beacons._renamed
    would rename. Room names and person ids come along; no device is keyed so."""
    if isinstance(value, str):
        yield value[7:] if value.startswith("beacon:") else value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _texts(k)
            yield from _texts(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _texts(v)


# ── The stores that name a device, each read once (kept_keys) ────────────────
# Each reader takes hass and gives the keys, addresses and PadSpan ids its
# store names a device by. A store not loaded names nothing: each says why
# that is safe (the four the answer cannot do without are in _MUST_LOAD).

def _dom(hass: Any) -> dict:
    return (getattr(hass, "data", None) or {}).get(DOMAIN) or {}


def _pins(hass: Any) -> Iterable[Any]:
    model = _dom(hass).get(DATA_MODEL)
    pins = model.beacon_positions_m() if model is not None else None
    return pins if isinstance(pins, dict) else ()


def _calibration_points(hass: Any) -> Iterable[Any]:
    cal = _dom(hass).get(DATA_CALIBRATION)
    points = ((getattr(cal, "data", None) or {}) if cal is not None else {}).get("points")
    return [p["device_id"] for p in points if isinstance(p, dict) and p.get("device_id")] if isinstance(points, list) else ()


def _settings(hass: Any) -> Iterable[Any]:
    """Followed devices, and every setting in KEYED_SETTINGS. Loaded before
    any other store (it is the first one set up)."""
    st = _dom(hass).get(DATA_SETTINGS)
    data = getattr(st, "data", None) if st is not None else None
    if not isinstance(data, dict):
        return ()
    followed = data.get("followed_addrs")
    out = list(followed) if isinstance(followed, (list, tuple)) else []
    for name in KEYED_SETTINGS:
        out.extend(_texts(data.get(name)))
    return out


def _alerts(hass: Any) -> Iterable[Any]:
    """A Follow alert set in Manage, on a device nobody named or followed.
    Loaded with the labels; not loaded, no alert can be sent either."""
    store = _dom(hass).get(DATA_ALERTS)
    data = getattr(store, "data", None) if store is not None else None
    out: list[Any] = []
    for key, cfg in (data.items() if isinstance(data, dict) else ()):
        out.append(key)
        if isinstance(cfg, dict) and cfg.get("padspan_id"):
            out.append(cfg["padspan_id"])
    return out


def _robovac_tags(hass: Any) -> Iterable[Any]:
    """Each robovac's own beacon tag (the Beacon program's "walker"). Loaded
    with the labels; not loaded, no robovac is read either."""
    from .robot_fleet import beacon_tags  # noqa: PLC0415
    return beacon_tags(hass)


def _guest_tags(hass: Any) -> Iterable[Any]:
    """A tag lent to a guest. Loaded on first use, and only while guest tags
    are on; a tag is labelled before it is lent, so the labels name it anyway."""
    from .guest_tags import DATA_GUESTS  # noqa: PLC0415
    store = _dom(hass).get(DATA_GUESTS)
    tags = (getattr(store, "data", None) or {}).get("tags") if store is not None else None
    out: list[Any] = []
    for tag in (tags.values() if isinstance(tags, dict) else ()):
        if isinstance(tag, dict):
            out.extend((tag.get("key"), tag.get("pid"), *(tag.get("keys") or ())))
    return out


def _name_links(hass: Any) -> Iterable[Any]:
    """The name links (label_follow.py): a named device's address it moved to,
    and an address a question is open about. Loaded by each build before it
    asks (snapshot_builder._label_links); the hold and the eviction wait for it.
    Not in KEEPERS: a link is on screen only, so it keeps the row it names a
    device on listed (MergeGuard.keeps_listed), and nothing else."""
    links = _dom(hass).get(DATA_LABEL_LINKS)
    out: list[Any] = []
    if links is None:
        return out
    named, asks = getattr(links, "links", None), getattr(links, "asks", None)
    for root, link in (named.items() if isinstance(named, dict) else ()):
        out.append(root)
        out.extend((p or {}).get("a") for p in (link or {}).get("path") or ())
    for root, ask in (asks.items() if isinstance(asks, dict) else ()):
        out.extend((root, (ask or {}).get("a")))
    return out


def _looks_3d(hass: Any) -> Iterable[Any]:
    """A beacon given a look of its own in Live Aboard (house3d_store, keyed
    by the id PadSpan tracks it by). Loaded on first use; off, nothing is drawn."""
    store = _dom(hass).get(DATA_HOUSE3D)
    devices = (getattr(store, "data", None) or {}).get("devices") if store is not None else None
    return list(devices) if isinstance(devices, dict) else ()


# Each reader, and the Stores it reads ("file.py:KEY", as the file calls Store).
KEEPERS: tuple[tuple[Callable[[Any], Iterable[Any]], tuple[str, ...]], ...] = (
    (_pins, ("model_store.py:MODEL_STORE_KEY", "fabric_store.py:FABRIC_STORE_KEY")),   # pins live in the fabric
    (_calibration_points, ("calibration_store.py:CALIBRATION_STORE_KEY",)),
    (_settings, ("settings_store.py:SETTINGS_STORE_KEY",)),
    (_alerts, ("alert_store.py:ALERTS_STORE_KEY",)),
    (_robovac_tags, ("vacuum_import.py:store_key(robot_id)",)),
    (_guest_tags, ("guest_tags.py:STORE_KEY",)),
    (_looks_3d, ("house3d_store.py:HOUSE3D_STORE_KEY",)),
)

# Read by keeps_listed alone (_name_links).
SHOWN_ONLY = ("snapshot_builder.py:LABEL_LINKS_STORE_KEY",)

# Asked device by device (MergeGuard._asked, _named_keys), as copies a build
# takes on the loop (ObjectStore.frozen, DeviceRegistry.frozen).
LOOKED_UP = ("object_store.py:OBJECT_STORE_KEY", "device_registry.py:DEVICE_REGISTRY_STORE_KEY")

# Every other Store PadSpan saves, and why this answer does not read it.
NOT_READ = {
    "adaptive_store.py:ADAPTIVE_STORE_KEY": "what the house learnt about its rooms, by room",
    "ai_usage.py:STORE_KEY": "the AI's token counts",
    "bluetooth_live.py:PUBLIC_ADDRESSES_STORE_KEY": "what the radios said of an address's type: a fact, nobody's choice",
    "bluetooth_live.py:VENDOR_CACHE_STORE_KEY": "an old file, removed at start",
    "bright_import.py:target_key": "writes another store's file, read as that store",
    "capture_store.py:CAPTURE_STORE_KEY": "readings recorded in a session the owner ran, not a device kept",
    "emergency_test.py:EMERGENCY_TEST_STORE_KEY": "lights and switches by entity id",
    "energy.py:STORE_KEY": "power readings of Home Assistant entities",
    "forensics_store.py:FORENSICS_STORE_KEY": "an opt-in recording of every address heard, strangers too",
    "location_truth_store.py:LOCATION_TRUTH_STORE_KEY": "daily scores, by day",
    "lost_and_found_store.py:LOST_AND_FOUND_STORE_KEY": "kept only for a device this answer says is someone's: it asks",
    "maps_store.py:MAPS_STORE_KEY": "floor plans",
    "movement_store.py:MOVEMENT_STORE_KEY": "a log of the moves of devices already tracked",
    "perf_sampler.py:RUNS_STORE_KEY": "timing runs",
    "plan_ai.py:PLAN_AI_STORE_KEY": "the plan AI's suggestions, by room",
    "robot_beacon_store.py:STORE_KEY": "the Beacon program's readings: no address but the receivers' own",
    "robot_tighten.py:STORE_KEY": "receiver shifts the robovac's readings proposed",
    "scan_history.py:SCAN_HISTORY_STORE_KEY": "room scans",
    "shared_beacons.py:SHARED_BEACONS_STORE_KEY": "iBeacon ids several beacons send; what is on one is moved to the "
                                                   "stores read here",
    "snapshot_builder.py:FINDMY_STORE_KEY": "Find My tags it follows are listed as private_ble, someone's by the row",
    "subzones.py:SUBZONES_STORE_KEY": "areas inside rooms; who is in one is read from labelled tags",
    "telemetry.py:COUNTERS_STORE_KEY": "the usage report's counters",
    "telemetry.py:SETTINGS_STORE_KEY": "the settings file read for the report; the live settings are read here",
    "tell.py:STORE_KEY": "messages waiting for people, by person",
    "traceback_store.py:STORE_KEY": "an old recording of positions, moved to day files at start",
    "vacation_mode.py:LOG_STORE_KEY": "which lights Vacation Mode switched",
    "visitor_log.py:VISITOR_LOG_STORE_KEY": "a day of rotating phone addresses and who was home, for a count of "
                                            "people, kept only while the owner has counting on: a day's log, "
                                            "not the house's setup",
    "vacuum_import.py:auth_key(robot_id)": "the robovac's login",
    "wled_exact.py:WLED_LOOKS_STORE_KEY": "WLED lights' looks",
    "ws_key_reader.py:PENDING_STORE_KEY": "a person waiting for a saved phone's tracker; the key is in the key store",
    "wled_exact.py:other + WLED_LOOKS_STORE_KEY[len(DOMAIN):]": "another install's WLED looks, read to copy",
    "ws_common.py:ENHANCED_SECURITY_STORE_KEY": "stand-ins for every id shown to a non-admin: a mapping, not a choice",
}

# Until these have loaded the answer is not known (MergeGuard.ready).
_MUST_LOAD = (DATA_OBJECTS, DATA_DEVICE_REGISTRY, DATA_CALIBRATION, DATA_MODEL)


def kept_keys(hass: Any) -> frozenset[str]:
    """Every id a store in KEEPERS names a device by, _loose. Read now, all at
    once (on the event loop: MergeGuard.frozen), never later."""
    kept: set[str] = set()
    if hass is None:
        return frozenset()
    for read, _stores in KEEPERS:
        kept.update(_loose(k) for k in read(hass) if k)
    kept.discard("")
    return frozenset(kept)


def linked_keys(hass: Any) -> frozenset[str]:
    """Every address the name links show a named device on, _loose (_name_links)."""
    return frozenset(k for k in (_loose(a) for a in _name_links(hass) if a) if k) if hass is not None else frozenset()


def _ids(obj: dict[str, Any]) -> tuple:
    return (obj.get("key"), obj.get("address"), obj.get("canonical_id"), *(obj.get("all_addresses") or ()))


def _loose_ids(obj: dict[str, Any]) -> list[str]:
    return [_loose(k) for k in _ids(obj) if k]


def _marked(obj: dict[str, Any]) -> bool:
    """The row says it is someone's: a label, identified, on a Home Assistant
    device, linked to an entity, or a phone known by its IRK (or a Find My tag)."""
    return bool(obj.get("user_label") or obj.get("identified") or obj.get("device") or obj.get("linked_entities")
                or obj.get("kind") == "private_ble")


def looked_after(obj: dict[str, Any], kept: frozenset[str] | set[str]) -> bool:
    """Whether obj's row says it is someone's, or one of its ids is in `kept`
    (kept_keys). The answer without the labels and the registry, for a caller
    whose rows carry their labels already (presence_coordinator, Lost &
    Found) or that asks for labels its own way (the history's expiry and cap:
    a device the registry still has once its label is taken off is let go).
    Each store loaded so far counts, so it needs no wait for the rest."""
    return _marked(obj) or any(_loose(k) in kept for k in _ids(obj) if k)


class MergeGuard:
    """guard.looks_after(obj): the one answer, for one build (or one ask).

    Until PadSpan's stores have loaded it can't tell, so by default it says
    yes to everything: a merge, a hold or an eviction held back a moment does
    no harm.
    """

    def __init__(self, hass: Any) -> None:
        self._hass = hass
        dom = hass.data.get(DOMAIN, {}) if hass is not None else {}
        self._labels = dom.get(DATA_OBJECTS)
        self._registry = dom.get(DATA_DEVICE_REGISTRY)
        self._ready = all(dom.get(k) is not None for k in _MUST_LOAD)
        self._kept: frozenset[str] | None = None
        self._linked: frozenset[str] | None = None
        self._listed: frozenset[str] | None = None
        self._any: set[str] | None = None      # _named_keys() and the linked ones, for keeps_listed
        self._named: set[str] | None = None    # _named_keys(); None until asked
        self._named_ok = False

    @classmethod
    def unready(cls) -> "MergeGuard":
        """A guard over no stores: it guards everything, as one does before
        they have loaded. A build's when its stores could not be read (#118)."""
        return cls(None)

    @classmethod
    def frozen(cls, hass: Any, labels: Any, registry: Any) -> "MergeGuard":
        """A guard to ask off the event loop (the snapshot build, #118): every
        store in KEEPERS read now, on the loop, and the label store and the
        device registry as the copies given (ObjectStore.frozen,
        DeviceRegistry.frozen). It holds no other store after."""
        guard = cls(hass)
        guard._kept_keys()
        guard._linked_keys()
        guard._labels, guard._registry = labels, registry
        guard._hass = None
        return guard

    def _kept_keys(self) -> frozenset[str]:
        """kept_keys(), once for this guard."""
        if self._kept is None:
            self._kept = kept_keys(self._hass)
        return self._kept

    def _linked_keys(self) -> frozenset[str]:
        """linked_keys(), once for this guard."""
        if self._linked is None:
            self._linked = linked_keys(self._hass)
        return self._linked

    @property
    def ready(self) -> bool:
        """Whether the stores it reads have loaded (until then it guards everything)."""
        return self._ready

    def _named_keys(self) -> set[str] | None:
        """Every key a store could match, _loose: the kept keys, the labelled
        ones and the registry's saved ones. None if a store can't list them
        (looks_after then asks each one, _asked). Built once a build."""
        if self._named is None:
            index_keys = getattr(self._registry, "index_keys", None)
            labels_all = getattr(self._labels, "all", None)
            if not (callable(index_keys) and callable(labels_all)):
                self._named = set()
            else:
                named = set(self._kept_keys())
                named.update(_loose(k) for k, e in labels_all().items() if isinstance(e, dict) and e.get("label"))
                named.update(_loose(k) for k in index_keys())
                self._named, self._named_ok = named, True
        return self._named if self._named_ok else None

    @property
    def listed(self) -> frozenset[str]:
        """What keeps a history row (looked_after): the kept keys and the name
        links' addresses, as this guard read them."""
        if self._listed is None:
            self._listed = self._kept_keys() | self._linked_keys()
        return self._listed

    def keeps_listed(self, obj: dict[str, Any]) -> bool:
        """Whether obj stays in every update and in the history: someone looks
        after it, or a name link shows a named device on one of its addresses
        (the big crowd's hold, the throwaway-address eviction)."""
        if not self._ready or _marked(obj):
            return True
        ids = _loose_ids(obj)
        if self._any is None and self._named_keys() is not None:
            self._any = self._named_keys() | self._linked_keys()
        if self._any is not None and not any(i in self._any for i in ids):
            return False                    # a stranger: one set lookup per id
        return any(i in self._linked_keys() for i in ids) or self._names(ids, obj)

    def looks_after(self, obj: dict[str, Any]) -> bool:
        """Whether someone looks after obj (True for everything until the
        stores have loaded). A big crowd asks for thousands of strangers each
        build: one that no store names is a set lookup per id."""
        if not self._ready or _marked(obj):
            return True
        return self._names(_loose_ids(obj), obj)

    def _names(self, ids: list[str], obj: dict[str, Any]) -> bool:
        """Whether a store names one of obj's ids (`ids`, _loose)."""
        named = self._named_keys()
        if named is not None and not any(i in named for i in ids):
            return False
        kept = self._kept_keys()
        return any(i in kept for i in ids) or self._asked(obj)

    def _asked(self, obj: dict[str, Any]) -> bool:
        """The labels and the registry asked id by id: for a device whose id
        _named_keys holds (written loosely, so asked exactly), or every device
        when a store cannot list its keys."""
        for key in _ids(obj):
            if not key:
                continue
            entry = self._labels.get(key)
            if entry and entry.get("label"):
                return True
            pid = self._registry.resolve(str(key))
            if pid and self._registry.get(pid):
                return True
        return False
