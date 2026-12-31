# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The live snapshot: one build of every object the system currently sees, cached for a short TTL and shared by every view. This is the largest single piece of PadSpan and it has its own file for that reason.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
import secrets
import time as _time
import asyncio
import inspect
from collections import deque
from collections.abc import Generator

import voluptuous as vol
import time
from typing import Any
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry, device_registry, entity_registry
from homeassistant.util import dt as dt_util
from .const import (
    DOMAIN,
    DATA_SETTINGS,
    DATA_OBJECTS,
    DATA_OBJECT_HISTORY,
    OBJECT_HISTORY_STORE_KEY,
    DATA_BEACON_LAST_MACS,
    DATA_COORDINATOR,
    DATA_CALIBRATION,
    DATA_TRACEBACK,
    DATA_LABEL_LINKS,
    DATA_LOST_AND_FOUND,
    DATA_ESPRESENSE_MQTT,
    DATA_DEVICE_REGISTRY,
)
from .bluetooth_live import get_bluetooth_live
from .private_ble_resolver import PrivateBLEResolver, get_resolver as _get_ble_resolver
from .ingest_policy import Identity as _IngestIdentity, IngestPolicy
from .beacon_identity import (
    PERSIST_SPLIT_MIN,
    decide_split as _decide_beacon_split,
    durable_addresses as _durable_addresses,
    keeps_beside,
    memory_is_settled as _memory_is_settled,
    own_address,
    rotation_bridge_allowed,
    same_device_by_address,
    two_stay,
    update_address_memory as _update_address_memory,
)
from .shared_beacons import async_shared_beacons, async_tell_apart

# How many polls an identity must be watched before the ABSENCE of a durable
# address counts as evidence of rotation rather than of not having looked long
# enough. Three polls is ~15s at the default interval — long enough for any
# real beacon to have re-advertised once, short enough that a rotator is not
# minting objects for long.
_SETTLED_POLLS = 3
from .ble_enrichment import apply_address_maker as _apply_address_maker, enrich_object as _enrich_ble_object
from .device_detail import (
    apply_detail as _apply_detail,
    broadcast_name as _broadcast_name,
    scrub_apple_hex as _scrub_apple_hex,
)
from . import device_tables as _device_tables
from . import low_memory as _low_memory
from .espresense_mqtt import random_kind_id as _espresense_random_kind
from .merge_guard import MergeGuard, looked_after
from .perf_sampler import record_duration
from .presence_rules import away_timeout_s, is_away
from .util import ha_device_config_entries, ha_devices
from .ws_common import (
    RadioDeviceIndex,
    trim_if_enhanced_security,
    radio_display,
    _ALL_ADDR_CAP,
    _DATA_SNAPSHOT_BUILD,
    _DATA_SNAPSHOT_BUILT,
    _DATA_SNAPSHOT_CACHE,
    _DATA_SNAPSHOT_CACHE_GEN,
    _DEFAULT_IBEACON_UUIDS,
    _SNAPSHOT_CACHE_TTL_S,
    _XREF_ADDR_SAMPLE,
    _capped_mac_history,
    _get_settings,
    _invalidate_snapshot_cache,  # noqa: F401  re-exported: the cache is owned here
    _is_rpa_addr,
    _object_history_ttl_s,
)
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)


_FINDMY = "findmy_bridge"
_FINDMY_STORE = "findmy_bridge_store"


async def _findmy_bridge(hass: HomeAssistant):
    """The Find My bridge, its links loaded from their Store once."""
    from .findmy import FindMyBridge  # noqa: PLC0415
    dom = hass.data.setdefault(DOMAIN, {})
    bridge = dom.get(_FINDMY)
    if bridge is None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        from .const import FINDMY_STORE_KEY  # noqa: PLC0415
        store = Store(hass, 1, FINDMY_STORE_KEY)
        try:
            state = await store.async_load()
        except Exception:  # noqa: BLE001 — a bad file starts empty, never blocks the snapshot
            _quiet_error("snapshot:findmy_bridge")
            state = None
        bridge = dom[_FINDMY] = FindMyBridge(state if isinstance(state, dict) else None)
        dom[_FINDMY_STORE] = store
    return bridge


_LABEL_LINKS = DATA_LABEL_LINKS
_LABEL_LINKS_STORE = "label_links_store"
# hass.data[DOMAIN]: the MAC rotation bridge's fingerprints, between builds.
_BRIDGE_CACHE = "rotation_bridge_cache"

# How long an object on a non-resolvable private address stays listed after
# it was last heard (#91): 15 minutes, the longest such an address is
# normally kept by the device that made it up.
_NRPA_LISTED_S = 900.0

# hass.data[DOMAIN]: the history's throwaway backlog was purged this run, and
# how many rows went (the live snapshot's raw_counts shows it for the run).
_NRPA_PURGE_DONE = "_obj_hist_nrpa_purge_done"
_NRPA_PURGED = "_obj_hist_nrpa_purged"
# hass.data[DOMAIN]: each history row's answer from _non_resolvable_private, by
# key, with the row it was worked out for (evict_nrpa_strangers).
_NRPA_MEMO = "_obj_hist_nrpa_memo"

# A big crowd (#91): past HOLD_STRANGERS_OVER strangers in the object history
# (Bluetooth devices and beacons nobody identified or named, by their rows'
# own flags), each live update carries what was heard in the last
# _AROUND_NOW_S, everything someone looks after and every entity. The older
# strangers stay in the history, kept and expired as before, and are sent on
# request (padspan_ha/objects_held): the screens that list them ask when
# they are opened. Once on, it stays on until the history is down to fewer
# than HOLD_STRANGERS_UNDER, so a house near the count doesn't switch every
# build. Below it nothing changes.
HOLD_STRANGERS_OVER = 2000
HOLD_STRANGERS_UNDER = 1800
_AROUND_NOW_S = 900.0
_HOLD_KINDS = ("ble", "ibeacon")
# hass.data[DOMAIN]: whether the last build held strangers back (the switch
# above); what it held back (_held_state: the held devices as the list's merges
# left them, for held_objects, held_adverts and the opt-in report). Not there
# while nothing is held.
_HOLD_ON = "_obj_hist_hold_on"
_HELD = "_obj_hist_held"
# hass.data[DOMAIN]: the adverts the last build left out of the update while
# holding ({"ads", "done": enriched yet, "log"}, for held_adverts), and the
# lock its first answer enriches them under.
_HELD_ADS = "_obj_hist_held_ads"
_HELD_ADS_LOCK = "_obj_hist_held_ads_lock"
# hass.data[DOMAIN]: the held answer ({"held": the build's state, "answer",
# "at": when worked out}, held_objects) and the held adverts' last complete
# answer ({"ads", "log", "at"}, held_adverts); each history row's "could
# merge" (row, answer) by key (_could_merge).
_HELD_ANSWER = "_obj_hist_held_answer"
_HELD_ADS_ANSWER = "_obj_hist_held_ads_answer"
_MERGE_MEMO = "_obj_hist_merge_memo"
# An answer worked out within this long is the one given (a screen can't make
# PadSpan work the whole history out again); from when it was worked out, not
# from the last ask.
_HELD_ASK_EVERY_S = 10.0
# hass.data[DOMAIN]: what joined and left the held devices and the held adverts
# lately (_held_log), for a screen left open to follow them.
_HELD_LOG = "_obj_hist_held_log"
_HELD_ADS_LOG = "_obj_hist_held_ads_log"
# The log covers this long (a screen polls every 5 s) and sends at most this
# many entries: a screen that missed some shows none and asks again.
_HELD_LOG_S = 30.0
_HELD_LOG_CAP = 500

# What a clear of the history or a factory reset lets go of (forget_history_memos).
_HISTORY_MEMOS = (_NRPA_MEMO, _MERGE_MEMO, _HELD, _HELD_ANSWER, _HELD_ADS, _HELD_ADS_ANSWER)


def _non_resolvable_private(obj: dict[str, Any]) -> bool:
    """A Bluetooth object on a non-resolvable private address (#91): a random
    address whose top two bits are 00. It is a throwaway: no key resolves it,
    and nothing ties one to the next or to a device, so a group of them is a
    group of strangers (one name, "sd:0xfef1", on every passer-by's gathered
    7,957 into one device). The guessing merges never group them and the
    history keeps none (unless someone looks after it: MergeGuard).

    Random when a radio said so, when ESPresense gave it an id only a random
    address gets, on any node while cached (espresense_random) or as its id
    (espresense_mqtt.RANDOM_KIND_IDS: its messages carry no address type,
    and half of all NRPAs have 0x02 clear), or, with no word from anyone
    (Tasmota, Shelly), when the address is locally administered (0x02); a
    confirmed public address never is. An Eddystone-UID beacon names its own
    identity (D2) and is left alone."""
    if obj.get("kind") != "ble" or obj.get("address_type") == "public" or obj.get("eddystone_uid"):
        return False
    addr = obj.get("address")
    if not isinstance(addr, str) or len(addr) != 17:
        return False
    try:
        first = int(addr[:2], 16)
    except ValueError:
        return False
    if first >= 0x40:
        return False
    return (obj.get("address_type") == "random" or bool(first & 0x02) or bool(obj.get("espresense_random"))
            or _espresense_random_kind(obj.get("espresense_id")))


def evict_nrpa_strangers(cache: dict[str, dict[str, Any]], stranger: Any,
                         memo: dict[str, tuple[dict, bool]] | None = None) -> tuple[int, int, int]:
    """Remove the history's rows on a non-resolvable private address nobody
    looks after (`stranger(row)`, #91): ones an earlier version kept (one
    install: 12,021, ESPresense's half never recognised) and ones saved while
    the stores loaded. Each build, before the count cap, so they never push
    someone's rows out. (gone, left on such an address, rows that failed).

    `memo` (key -> (row, answer)): whether a row is on such an address is
    worked out once for it. A row heard again is a new dict (the history
    stores a copy each build), and nothing changes the fields the answer reads
    in a stored row, so the same row has the same answer."""
    gone: list[str] = []
    left = failed = 0
    for k, row in cache.items():
        try:
            if memo is None:
                nrpa = _non_resolvable_private(row)
            else:
                had = memo.get(k)
                if had is not None and had[0] is row:
                    nrpa = had[1]
                else:
                    nrpa = _non_resolvable_private(row)
                    memo[k] = (row, nrpa)
            if not nrpa:
                continue
            if stranger(row):
                gone.append(k)
            else:
                left += 1
        except Exception:  # noqa: BLE001 - one bad row is kept, never a rescan of the rest
            _quiet_error("snapshot:nrpa_history_row")
            failed += 1
    for k in gone:
        del cache[k]
    if memo is not None and len(memo) > len(cache):
        # Every row has its entry now, so more entries than rows are rows
        # that left the history (expired, capped, cleared): let go of them.
        for k in [k for k in memo if k not in cache]:
            del memo[k]
    return len(gone), left, failed


async def _label_links(hass: HomeAssistant):
    """The screen's name links (label_follow.py), loaded from their Store once."""
    from .label_follow import LabelLinks  # noqa: PLC0415
    dom = hass.data.setdefault(DOMAIN, {})
    links = dom.get(_LABEL_LINKS)
    if links is None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        from .const import LABEL_LINKS_STORE_KEY  # noqa: PLC0415
        store = Store(hass, 1, LABEL_LINKS_STORE_KEY)
        try:
            state = await store.async_load()
        except Exception:  # noqa: BLE001 — a bad file starts empty, never blocks the snapshot
            _quiet_error("snapshot:label_links")
            state = None
        links = dom[_LABEL_LINKS] = LabelLinks(state if isinstance(state, dict) else None)
        dom[_LABEL_LINKS_STORE] = store
    return links


def _label_links_save(hass: HomeAssistant, links: Any, delay: float = 5) -> None:
    """Once for each change: a delayed save asked for again every poll never comes."""
    links.dirty = False
    store = hass.data.get(DOMAIN, {}).get(_LABEL_LINKS_STORE)
    if store is not None:
        store.async_delay_save(links.to_state, delay)


def _named_or_followed(dom: dict) -> set[str]:
    """Every plain address someone named or followed. iBeacon and IRK keys have
    an identity of their own, so they are never in it."""
    from .label_follow import is_plain_mac  # noqa: PLC0415
    out: set[str] = set()

    def add(key: Any) -> None:
        key = str(key or "").strip().upper()
        key = key[4:] if key.startswith("BLE:") else key
        if is_plain_mac(key):
            out.add(key)
    st = dom.get(DATA_SETTINGS)
    for key in (st.data if st else {}).get("followed_addrs") or ():
        add(key)
    obj_store = dom.get(DATA_OBJECTS)
    if obj_store is not None:
        for key, entry in obj_store.all().items():
            if isinstance(entry, dict) and entry.get("label"):
                add(key)
    dev_reg = dom.get(DATA_DEVICE_REGISTRY)
    if dev_reg is not None:
        for dev in dev_reg.all_labeled().values():
            idents = [i for i in (dev.get("identities") or []) if isinstance(i, dict)]
            if any(i.get("kind") in ("ibeacon", "irk") for i in idents):
                continue
            for ident in idents:
                add(ident.get("value"))
    return out


async def _label_follow_step(hass: HomeAssistant, ble_by_addr: dict, canonical_by_addr: dict, ibeacon_addrs: set,
                             addr_to_device: dict, addr_to_entities: dict) -> None:
    """One poll of the name links (label_follow.py). Reads the adverts, keeps its
    own notes and changes nothing in this build. A house where nobody named or
    followed a plain address that may rotate pays for one walk over its labels."""
    from .device_detail import is_own_device  # noqa: PLC0415
    from .label_follow import may_rotate  # noqa: PLC0415
    from .telemetry import bump  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    if None in (dom.get(DATA_OBJECTS), dom.get(DATA_DEVICE_REGISTRY), dom.get(DATA_SETTINGS)):
        return      # still starting: nobody looks named yet, and that must not end a link
    links = await _label_links(hass)
    # The history is read from disk later in the first build. Until then an address
    # off the air has no radio's word on its type, looks unwatched and loses its notes.
    if dom.get(DATA_OBJECT_HISTORY) is None:
        return
    claimed = _named_or_followed(dom)
    # From HA 2026.8 a named device's own row in HA carries its address: that's
    # PadSpan quoting itself, not another integration knowing the device.
    own = {a for a, device in addr_to_device.items() if is_own_device(device)}
    proven = set(canonical_by_addr) | set(ibeacon_addrs) | ((set(addr_to_device) | set(addr_to_entities)) - own)
    history = dom.get(DATA_OBJECT_HISTORY) or {}
    watched: dict[str, Any] = {}
    for addr in claimed:
        if addr in proven:
            continue
        hist = history.get(f"ble:{addr}")
        said = (ble_by_addr.get(addr) or {}).get("address_type") or (hist or {}).get("address_type")
        # With no row and no advert nobody has said what it is: its notes still stand.
        if may_rotate(addr, said) or (said is None and links.has_notes(addr)):
            watched[addr] = hist
    for event in links.step(time.time(), ble_by_addr, watched, proven=proven, claimed=claimed, history=history):
        bump(hass, event)
    if links.dirty:
        _label_links_save(hass, links)


def _findmy_forget_in_history(dom: dict, ident: str, addr: str) -> None:
    """An address unlinked from a Find My tag leaves the tag's cached object
    too: the history cache replays that object (with its address list and
    live address) every poll, and it went on claiming the address (round 10)."""
    entry = (dom.get(DATA_OBJECT_HISTORY) or {}).get(f"ble:{ident}")
    if isinstance(entry, dict):
        entry["all_addresses"] = [a for a in (entry.get("all_addresses") or []) if str(a).upper() != addr.upper()]
        entry.pop("current_address", None)


async def _findmy_step(hass: HomeAssistant, ble_by_addr: dict, canonical_by_addr: dict,
                       addr_to_device: dict, addr_to_entities: dict, now_ts: float | None = None,
                       reseed_s: float | None = None) -> list:
    """Carry each known Find My tag onto its next address (findmy.py).

    A Find My address is static random (0xC0-0xFF), never a resolvable
    private one, so the fingerprint bridge above never sees it. A tag the
    person labelled, followed or linked starts an identity, keyed by the
    address it was first known by. Once it has moved, EVERY address it has
    used that is still in the snapshot — the old ones linger in HA's list for
    up to ble_max_age_s — maps to that one identity: one object, keeping the
    key, the address the person named and followed it by (B2 below), its
    room and Traceback key. followed_addrs is never rewritten (open panels
    hold their own copy and would undo it — round 8). Returns this poll's
    links as (identity, old address, new address). `reseed_s`: the reseed
    interval bluetooth_live used (its diag), for the report's "late"."""
    import time as _t  # noqa: PLC0415
    from .findmy import LIVE_S, RESEED_S, is_findmy_address, parse_findmy  # noqa: PLC0415
    now_ts = _t.time() if now_ts is None else now_ts
    bridge = await _findmy_bridge(hass)
    dom = hass.data.get(DOMAIN, {})
    st = dom.get(DATA_SETTINGS)
    followed = {str(f).upper() for f in ((st.data if st else {}).get("followed_addrs") or [])}
    dev_reg = dom.get(DATA_DEVICE_REGISTRY)
    obj_store = dom.get(DATA_OBJECTS)
    known: dict[str, str] = {}
    for addr, rec in ble_by_addr.items():
        if addr in canonical_by_addr or not is_findmy_address(addr) or bridge.identity_of(addr):
            continue          # an address a tag has used is that tag's, never a new one
        age = rec.get("age_s")
        if isinstance(age, (int, float)) and age > LIVE_S:
            continue          # a lingering address nobody is using
        if parse_findmy(rec.get("manufacturer_data")) is None:
            continue
        if (addr in followed or addr in addr_to_device or addr in addr_to_entities
                or (obj_store and obj_store.get_label(addr))
                or (dev_reg and dev_reg.get_label_by_key(addr))):
            known[addr] = addr
    res = bridge.step(now_ts, {a: r for a, r in ble_by_addr.items() if a not in canonical_by_addr}, known,
                      float(reseed_s) if isinstance(reseed_s, (int, float)) else RESEED_S)
    for ident in list(bridge.tags):
        if bridge.tags[ident].get("addr") == ident:
            continue            # still on the address it was first known by: an ordinary object
        # "current": the address the bridge says the tag uses now — the
        # object's live address comes from it, never from whichever of the
        # tag's addresses was heard last (round 10: two live at once made it
        # flip every poll and the room never settled).
        entry = {"canonical_id": ident, "key": f"ble:{ident}", "name": ident,
                 "kind": "private_ble", "bridge_match": True, "findmy": True,
                 "current": bridge.tags[ident].get("addr")}
        for addr in bridge.addresses_of(ident):
            if addr in ble_by_addr and addr not in canonical_by_addr:
                canonical_by_addr[addr] = entry
    for ident, wrong, _back in res.get("unlinked") or []:
        _findmy_forget_in_history(dom, ident, wrong)
    # How well it works, for the opt-in report (telemetry.py EVENTS). "Slow":
    # a link that landed over 2 minutes after the old address's last report
    # (by design one lands in about a minute).
    from .telemetry import bump  # noqa: PLC0415
    for after_s in res.get("linked_after_s") or []:
        bump(hass, "findmy_linked")
        if after_s > 120:
            bump(hass, "findmy_linked_slow")
    for _ident, reason in res.get("missed") or []:
        if reason == "ambiguous":
            bump(hass, "findmy_missed_ambiguous")
        elif reason == "late":
            bump(hass, "findmy_missed_late")
        elif reason == "elsewhere":
            bump(hass, "findmy_missed_elsewhere")
        else:
            bump(hass, "findmy_missed_no_candidate")
    # A tag back on its day key is the schedule, its links right; any other
    # move back undid wrong links (findmy.py step()).
    day_key = set(res.get("back_on_day_key") or [])
    for _ident in day_key:
        bump(hass, "findmy_back_on_day_key")
    for _ident in {u[0] for u in res.get("unlinked") or []} - day_key:
        bump(hass, "findmy_moved_back")
    for u in res.get("unlinked") or []:
        if u[0] not in day_key:
            bump(hass, "findmy_moved_back_addrs")
    if res["linked"] or res.get("unlinked"):
        store = dom.get(_FINDMY_STORE)
        if store is not None:
            store.async_delay_save(bridge.to_state, 5)
    return res["linked"]


async def _live_snapshot(hass: HomeAssistant, fresh: bool = False) -> dict:
    """Return the live snapshot, serving a shared cached build when fresh.

    The full pipeline (_build_live_snapshot) is expensive and is invoked by the
    panel poll (per connected client), the presence coordinator, and several
    handlers — often within the same second.  A short TTL collapses those into
    a single build. `fresh`: a build no older than the TTL without Low-power
    refresh (snapshot_ttl_s).

    One build at a time, ever: each is a task of its own (_built), and a
    caller that finds one running waits for that one. A caller that stops
    waiting (the first refresh's timeout at setup, a cancel) leaves the build
    running to its end, as its worker thread does anyway (#118), and the next
    caller waits for it too rather than starting a second beside it. A build
    whose house a change dropped while it ran (_DATA_SNAPSHOT_CACHE_GEN)
    answers its own caller and no other: one waiting for it then has a build
    of its own, after it.

    IMPORTANT: the returned dict is SHARED between callers.  Treat it as
    read-only — copy any dict (including the object dicts in objects.list)
    before mutating it, as ws_live_snapshot does.
    """
    dom = hass.data.setdefault(DOMAIN, {})
    while True:
        cached = dom.get(_DATA_SNAPSHOT_CACHE)
        if cached and (time.monotonic() - cached[0]) < snapshot_ttl_s(hass, fresh):
            return cached[1]
        task = dom.get(_DATA_SNAPSHOT_BUILD)
        if task is None or task.done():
            # Home Assistant cancels a background task when it stops, and waits for none: once it is stopping,
            # a build started then would run on unwatched, so none is. The last one serves, however old.
            # (`is True`: a stand-in Home Assistant without the property, or a mock's, is not stopping.)
            if getattr(hass, "is_stopping", False) is True:
                if cached:
                    return cached[1]
                raise HomeAssistantError("Home Assistant is stopping: no snapshot is built")
            task = dom[_DATA_SNAPSHOT_BUILD] = hass.async_create_background_task(_built(hass), f"{DOMAIN} snapshot")
            # Its error taken when it ends: the caller that started it may have stopped waiting (setup's first
            # refresh times out), and asyncio logs an error nobody took as never retrieved. Waited for with
            # asyncio.wait, which never cancels it: asyncio.shield logged the error of a build whose caller had
            # stopped waiting as one of a shielded future, whoever took it.
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            await asyncio.wait((task,))
            return task.result()
        try:
            await asyncio.wait((task,))
            task.result()
        except TimeoutError:
            # Building again, each caller waiting would wait as long once more, one after another (_built).
            raise
        except Exception:  # noqa: BLE001 — its own caller has the error; this one builds again, after it
            _quiet_error("snapshot:shared_build")


# A build still running after this long is stopped (_built). Nothing else
# stops one any more (#118: a caller that stops waiting leaves it running), so
# one waiting on something that never answers held every caller after it.
_SNAPSHOT_BUILD_TIMEOUT_S = 120.0


async def _built(hass: HomeAssistant) -> dict:
    """One build (_build_live_snapshot), kept for the next caller unless the
    cache was dropped while it ran (_live_snapshot). One still running after
    _SNAPSHOT_BUILD_TIMEOUT_S is stopped, logged and counted. Any other error,
    a TimeoutError raised inside the build among them, goes on unchanged,
    counted and logged at debug: the caller that started the build may have
    stopped waiting, and then nobody else hears of it.

    Who gets the error (_live_snapshot): a TimeoutError goes to the caller that
    started the build and to every caller waiting for it, and the next caller
    after them starts a build of its own; any other error goes to the caller
    that started it, and one waiting for it builds again. (A worker thread in
    the middle of a step finishes it; nothing of that build is handed over.)"""
    dom = hass.data.setdefault(DOMAIN, {})
    _t0 = time.perf_counter()
    started = time.monotonic()
    _gen = dom.get(_DATA_SNAPSHOT_CACHE_GEN)
    try:
        async with asyncio.timeout(_SNAPSHOT_BUILD_TIMEOUT_S) as cm:
            snap = await _build_live_snapshot(hass)
    except Exception as err:
        if isinstance(err, TimeoutError) and cm.expired():
            _quiet_error("snapshot:build_timeout")
            _LOGGER.warning("The live snapshot build was still running after %.0f s and was stopped; the next one "
                            "starts again", _SNAPSHOT_BUILD_TIMEOUT_S)
        else:
            _quiet_error("snapshot:build_failed")
            _LOGGER.debug("The live snapshot build failed", exc_info=True)
        raise
    # What a build costs on this machine, for the opt-in report
    # (perf_sampler.py; a no-op while the report is off, never raises).
    record_duration(hass, "snap", (time.perf_counter() - _t0) * 1000.0)
    # When it finished and how long it took, for the answer's ages (ws_live_snapshot).
    done = time.monotonic()
    dom[_DATA_SNAPSHOT_BUILT] = (done, snap, done - started)
    # Shared only if nothing dropped the cache while it was built (a
    # rename, a setting): the house it read may be from before that.
    if dom.get(_DATA_SNAPSHOT_CACHE_GEN) is _gen:
        dom[_DATA_SNAPSHOT_CACHE] = (done, snap)
    # A new install's first room and first calibration point
    # (onboarding.py): one lookup anywhere else, never raises.
    from .onboarding import note_snapshot  # noqa: PLC0415
    note_snapshot(hass, snap)
    return snap


def _object_store_label(store: Any, obj: dict[str, Any]) -> str | None:
    """The label the object store holds for a Bluetooth object, under any id
    the object is listed by: its key, its address, its canonical id, an
    iBeacon's id, any address it has used. The list and the object history
    both ask here, so one cannot find a label the other misses."""
    try_keys = [obj.get("key"), obj.get("address"), obj.get("canonical_id")]
    # Split iBeacon objects (key = ibeacon:uuid:major:minor:MAC) are
    # DISTINCT physical devices sharing a factory-default UUID.  They
    # must NOT inherit the unsplit group key's label — that resurrects
    # a stale label onto every beacon in the pack AND shadows per-MAC
    # renames made in the Bluetooth tab.
    is_split = obj.get("kind") == "ibeacon" and len(str(obj.get("key") or "").split(":")) > 4
    ib_u = obj.get("ibeacon_uuid")
    if ib_u is not None and not is_split:
        ibk = f"ibeacon:{ib_u}:{obj.get('ibeacon_major', 0)}:{obj.get('ibeacon_minor', 0)}"
        try_keys.extend([ibk, ibk.upper()])
    try_keys.extend(obj.get("all_addresses") or [])
    for k in try_keys:
        if k and isinstance(k, str):
            entry = store.get(k)
            if entry and entry.get("label"):
                return entry["label"]
    return None


def _registry_id(dev_reg: Any, obj: dict[str, Any]) -> str | None:
    """The padspan_id the device registry holds for an object: by its key,
    its address, its canonical id, then any address it has used."""
    for k in (obj.get("key"), obj.get("address"), obj.get("canonical_id"), *(obj.get("all_addresses") or [])):
        if k:
            pid = dev_reg.resolve(str(k))
            if pid:
                return pid
    return None


def padspan_id_of(dev_reg: Any, obj: dict[str, Any]) -> str | None:
    """The padspan_id the live snapshot gives an object (_registry_ids), worked out with nothing kept: the registry's
    (or the ephemeral cache's), else the one its key gets there (the same every time for the same key). For a client
    that knows a device only by that id (the PadSpan iPhone app's walk_start, lidar_walk.py)."""
    pid = _registry_id(dev_reg, obj)
    if pid or not obj.get("key"):
        return pid
    from .device_registry import key_padspan_id  # noqa: PLC0415
    return key_padspan_id(str(obj["key"]))


def _reenrich_history(cache: dict[str, Any]) -> None:
    """Work out each kept object's maker, type and service names again from what
    it stored, so an object not heard since an older version doesn't go on
    showing that version's names. Run off the event loop when the history loads.
    The history is nobody else's yet."""
    for entry in cache.values():
        if isinstance(entry, dict) and entry.get("kind") in ("ble", "private_ble", "ibeacon"):
            try:
                _md = entry.get("manufacturer_data")
                if isinstance(_md, dict) and "76" in _md:  # hashes an older version stored
                    _md["76"] = _scrub_apple_hex(_md["76"])
                _enrich_ble_object(entry)
            except Exception:  # noqa: BLE001 - one odd old entry keeps what it had
                _quiet_error("snapshot:reenrich_history")
                pass


# ── Steps the build and the held answer (held_objects) both take ─────────────

_EDDY_KEYS = ("0000feaa-0000-1000-8000-00805f9b34fb", "feaa", "0xFEAA")


def _may_merge_own(o: dict[str, Any]) -> bool:
    """Whether the guessing merges (D3-D7: a random address), or D2 (an
    Eddystone frame), could take this Bluetooth object or let it take
    another, by its own fields. With D1 (_could_merge) a superset of what
    _run_dedup groups: an object it says no to is in no group."""
    kind = o.get("kind")
    if kind not in ("ble", "private_ble"):
        return False
    sd = o.get("service_data")
    if isinstance(sd, dict) and any(sd.get(k) for k in _EDDY_KEYS):
        return True
    if kind != "ble":
        return False
    try:
        return bool(int(str(o.get("address") or "").upper().split(":")[0], 16) & 0x02)
    except ValueError:
        return False


def _hold_next(was_on: bool, strangers: int) -> bool:
    """The big-crowd switch: on past HOLD_STRANGERS_OVER strangers, off below
    HOLD_STRANGERS_UNDER, as it was in between."""
    return strangers >= HOLD_STRANGERS_UNDER if was_on else strangers > HOLD_STRANGERS_OVER


def _history_strangers(cache: dict[str, dict[str, Any]]) -> int:
    """The history's strangers by their rows' own flags: Bluetooth devices and
    beacons nobody identified or named (compared with HOLD_STRANGERS_OVER)."""
    return sum(1 for row in cache.values()
               if row.get("kind") in _HOLD_KINDS and not (row.get("identified") or row.get("user_label")))


def _own(value: Any) -> Any:
    """A dict or list as a copy of its own, anything else as it is: what an
    object takes from a history row, which the cached snapshot and the
    history still hold (#118: a merge into it is the build's alone)."""
    return dict(value) if isinstance(value, dict) else list(value) if isinstance(value, list) else value


def _replayed(row: dict[str, Any], stale_s: float) -> dict[str, Any]:
    """A history row not heard this build, as the list shows it: a copy, each
    of its dicts and lists copied too (_own), its age and each receiver's age
    grown by the time since (they were frozen when it was stored).

    The row is copied whole before anything else (dict(row), one step the
    event loop cannot come between): the build replays the history's own
    rows off the loop (#118), and a label taken off on the loop meanwhile
    (ws_objects' label delete) changed the row's size under a walk over it,
    and the whole build listed nothing."""
    obj_copy = {k: _own(v) for k, v in dict(row).items()}
    # Not heard this cycle: it has no live address (a Find My tag's
    # cached current_address would steer the room tracker onto an
    # address that may be someone else's now — round 10).
    obj_copy.pop("current_address", None)
    base_age = row.get("_cache_age_s") or 0
    obj_copy["age_s"] = base_age + stale_s
    # Update per-source age_s values too (they were frozen at cache time)
    if obj_copy.get("sources"):
        obj_copy["sources"] = [
            {**s, "age_s": (s.get("age_s") or 0) + stale_s}
            if isinstance(s, dict) else s
            for s in obj_copy["sources"]
        ]
    return obj_copy


def _for_screen(objects: list) -> None:
    """first_seen as an ISO string for the panel, the history's own fields out."""
    for obj in objects:
        fs = obj.pop("_first_seen", None)
        if fs:
            from datetime import datetime, timezone
            obj["first_seen"] = datetime.fromtimestamp(fs, tz=timezone.utc).isoformat()
        obj.pop("_last_seen_ts", None)
        obj.pop("_cache_age_s", None)


def _registry_ids(dev_reg: Any, objects: list) -> None:
    """Each object's padspan_id from the device registry (and its label there,
    when it has none); one it has no record of gets an ephemeral id, the same
    each time for the same key."""
    for _o in objects:
        _okey = _o.get("key", "")
        if not _okey:
            continue
        # Try resolving by key, address, canonical_id, all_addresses
        _pid = _registry_id(dev_reg, _o)
        if _pid:
            _o["padspan_id"] = _pid
            _plbl = dev_reg.get_label(_pid)
            if _plbl and not _o.get("user_label"):
                _o["user_label"] = _plbl
                _o["identified"] = True
        else:
            # Auto-register in ephemeral cache (not persisted)
            _kind = "ibeacon" if _okey.startswith("ibeacon:") else "irk" if _okey.startswith("irk:") else "mac"
            _pid = dev_reg.resolve_or_create(_okey, kind=_kind, persist=False)
            _o["padspan_id"] = _pid


def _apple_on(settings: Any) -> bool:
    """Settings (the store, or a build's copy of its dict): apple_auto_classify."""
    return bool(settings and settings.get("apple_auto_classify"))


def _apple_classes(objects: list, classify: bool) -> None:
    """What sent a Find My advertisement (auto_class), with the setting on; cleared otherwise."""
    from .findmy import DEVICE_TYPES as _FM_TYPES, parse_findmy  # noqa: PLC0415
    for _o in objects:
        _fm = parse_findmy(_o.get("manufacturer_data")) if classify else None
        if _fm:
            _o["auto_class"] = _FM_TYPES[_fm["device_type"]]
        else:
            _o.pop("auto_class", None)


def _radio_says_for(hass: HomeAssistant) -> Any:
    """_radio_says_from over the Bluetooth cache as it is (on the loop)."""
    return _radio_says_from(getattr(get_bluetooth_live(hass), "known_type", lambda _addr: None))


def _radio_says_from(known_type: Any) -> Any:
    """radio_says(addr, said): the address type a radio gave, this object's or
    the Bluetooth cache's (`known_type`); "random" beats everything."""
    def _radio_says(addr: str, said: Any = None) -> str | None:
        kinds = (said, known_type(addr))
        return "random" if "random" in kinds else "public" if "public" in kinds else None
    return _radio_says


def _maker_mac(o: dict[str, Any]) -> str | None:
    """The plain address a device's maker and type are read from, if any."""
    _kind = o.get("kind")
    if _kind == "ble":
        _mac = str(o.get("address") or "")
    elif _kind == "ibeacon" and len(o.get("all_addresses") or ()) == 1:
        _mac = str(o["all_addresses"][0])  # a split beacon's one address
    else:
        return None
    return _mac if len(_mac) == 17 and _mac.count(":") == 5 else None


def _address_types(objects: Any, radio_says: Any) -> tuple[int, int]:
    """(plain addresses, how many of them typed) of objects, as _address_makers
    counts them, nothing changed (a big crowd's held devices)."""
    _macs = _typed = 0
    for _o in objects:
        _mac = _maker_mac(_o)
        if _mac is not None:
            _macs += 1
            if radio_says(_mac.upper(), _o.get("address_type")):
                _typed += 1
    return _macs, _typed


def _address_makers(objects: list, radio_says: Any) -> tuple[int, int]:
    """Each plain address's maker from the built-in list, and its type where a
    radio gave one. (addresses, how many of them typed)."""
    _macs = _typed = 0
    for _o in objects:
        _mac = _maker_mac(_o)
        if _mac is None:
            continue
        _macs += 1
        _at = radio_says(_mac.upper(), _o.get("address_type"))
        if _at:
            _typed += 1
            _o["address_type"] = _at
        _apply_address_maker(_o, _mac, _at)
    return _macs, _typed


def _xref_of(_xobj: dict[str, Any]) -> dict[str, Any]:
    """An advert's cross-reference to the listed object it belongs to."""
    _xr = {
        "key": _xobj.get("key"),
        "kind": _xobj.get("kind"),
        "label": _xobj.get("user_label") or _xobj.get("name"),
        # "label" falls back to the name, often the address: only
        # this one says someone named the device.
        **({"user_label": _xobj["user_label"]} if _xobj.get("user_label") else {}),
        "identified": _xobj.get("identified", False),
        "room": _xobj.get("room"),
    }
    if _xobj.get("canonical_id"):
        _xr["canonical_id"] = _xobj["canonical_id"]
    if _xobj.get("findmy"):
        _xr["findmy"] = True      # the Monitor list's Find My badge (round 9)
    if _xobj.get("all_addresses"):
        _xr["all_addresses"] = list(
            _xobj["all_addresses"]
        )[:_XREF_ADDR_SAMPLE]
    if _xobj.get("ibeacon_uuid"):
        _xr["ibeacon_uuid"] = _xobj["ibeacon_uuid"]
        _xr["ibeacon_major"] = _xobj.get("ibeacon_major")
        _xr["ibeacon_minor"] = _xobj.get("ibeacon_minor")
    if _xobj.get("entity_id"):
        _xr["entity_id"] = _xobj["entity_id"]
    return _xr


def _advert_index(objects: list) -> dict[str, dict[str, Any]]:
    """Each listed object by every address it has (an advert's way to it)."""
    _obj_by_addr: dict[str, dict[str, Any]] = {}
    for _o in objects:
        for _a in ([_o.get("address")] + (_o.get("all_addresses") or [])):
            if _a:
                _obj_by_addr[str(_a).upper()] = _o
    return _obj_by_addr


def _enrich_adverts(dom: dict, ads: list, obj_by_addr: dict, classify: bool, radio_says: Any,
                    held_rows: set[int] | None = None) -> None:
    """Each advert's maker, type and services, and its link to its object
    (_xref); an advert with no listed object gets its own name and type.
    `held_rows` (held_adverts): ids of the held devices obj_by_addr holds too,
    whose adverts get the held link below; without it, an advert of no listed
    device is linked to the held device with its address, if any."""
    from .ble_enrichment import enrich_object as _enrich_ad

    def _held_link(_ad: dict[str, Any], _hr: dict[str, Any]) -> None:
        _ad["_xref"] = {"key": _hr.get("key"), "kind": _hr.get("kind"),
                        "label": _hr.get("user_label") or _hr.get("name")}
        if _hr.get("ibeacon_uuid"):     # the sub-label and the UUID search read these
            _ad["_xref"].update(ibeacon_uuid=_hr["ibeacon_uuid"], ibeacon_major=_hr.get("ibeacon_major"),
                                ibeacon_minor=_hr.get("ibeacon_minor"))
        _apply_detail(_ad, classify)  # the device isn't in the list to read

    # A big crowd: an advert of a device the update leaves out still names
    # its device: what the adverts list shows of a stranger's (key, kind,
    # label), and its own name and type as an advert with no device has them
    # (thousands of adverts: no more).
    _held_hs = dom.get(_HELD) if held_rows is None else None
    for _ad in ads:
        _enrich_ad(_ad)  # adds company_name, device_type, service_names, service_uuid_map
        _ad_addr = str(_ad.get("address") or "").upper()
        _apply_address_maker(_ad, _ad_addr, radio_says(_ad_addr, _ad.get("address_type")))
        _xobj = obj_by_addr.get(_ad_addr)
        if _xobj and held_rows is not None and id(_xobj) in held_rows:
            _held_link(_ad, _xobj)
        elif _xobj:
            _ad["_xref"] = _xref_of(_xobj)
            _ad.pop("maker_source", None)  # the object says it
        elif _held_hs and (_hd := _held_device(_held_hs, _ad_addr)) is not None:
            _held_link(_ad, _hd)
        else:
            _ad["_xref"] = None
            _apply_detail(_ad, classify)  # a row with an object reads the object's


def _hold_adverts(dom: dict, snapshot: dict) -> None:
    """A big crowd (#91), while strangers are held: the update's adverts are
    the ones heard in the last _AROUND_NOW_S and every one of a listed device
    (someone's, an entity's, one heard now). The others wait in
    hass.data[DOMAIN][_HELD_ADS] for held_adverts; the update says how many
    (ble.held_ads), when the oldest was heard and when this build was (in the
    server's time: held_since_ts, held_at), what joined and left them lately
    (held_log, by address|source), and each receiver that heard any of them
    says so (its held_ads: true), so a receiver is called what it was before.
    `dom`: the build's own hass.data[DOMAIN] (_TakenHistory)."""
    ble = snapshot.get("ble")
    if not dom.get(_HELD) or not isinstance(ble, dict) or not isinstance(ble.get("advertisements"), list):
        dom.pop(_HELD_ADS, None)
        dom.pop(_HELD_ADS_ANSWER, None)
        return
    listed: set[str] = set()
    for o in (snapshot.get("objects") or {}).get("list") or []:
        for a in (o.get("address"), o.get("current_address"), *(o.get("all_addresses") or ())):
            if a:
                listed.add(str(a).upper())
    keep, gone = [], []
    for ad in ble["advertisements"]:
        age = ad.get("age_s")
        if (not isinstance(age, (int, float)) or age <= _AROUND_NOW_S
                or str(ad.get("address") or "").upper() in listed):
            keep.append(ad)
        else:
            gone.append(ad)
    ble["advertisements"] = keep
    ble["held_ads"] = len(gone)
    now = ble["held_at"] = dom[_HELD]["now"]
    born = {f"{a.get('address')}|{a.get('source')}": now - a["age_s"] for a in gone}
    oldest = None
    if gone:
        # When the oldest held advert was heard: one older has left the receivers' cache.
        oldest = ble["held_since_ts"] = min(born.values())
    ble["held_log"] = log = _held_log(dom, _HELD_ADS_LOG, now, born,
                                      {f"{a.get('address')}|{a.get('source')}" for a in keep}, oldest,
                                      again=dom.get(_HELD_ADS) is None)
    sources = {str(a["source"]) for a in gone if a.get("source")}
    for r in ble.get("radios") or ():
        if isinstance(r, dict) and str(r.get("source")) in sources:
            r["held_ads"] = True
    dom[_HELD_ADS] = {"ads": gone, "done": False, "log": log, "state": dom[_HELD],
                      "listed": (snapshot.get("objects") or {}).get("list") or []}


def _could_merge(row: dict[str, Any], entity_macs: set[str], memo_was: dict, memo: dict, nrpa_memo: dict) -> bool:
    """Whether a held history row goes through the list's guessing merges as it
    did before: one could take it by its own fields (_may_merge_own), or it is
    on a throwaway address (the merges count it as kept apart:
    nrpa_kept_apart; the history's answer by row, evict_nrpa_strangers' memo),
    both worked out once for a row (memo by key: (row, answer), from
    memo_was); or (D1) it is on an entity's address. The others are in no
    merge: left out of them, they change nothing in them."""
    key = row.get("key")
    had = memo_was.get(key)
    if had is None or had[0] is not row:
        own = _may_merge_own(row)
        if not own and row.get("kind") == "ble":
            nr = nrpa_memo.get(key)
            own = nr[1] if nr is not None and nr[0] is row else _non_resolvable_private(row)
        had = (row, own)
    memo[key] = had
    return had[1] or (bool(entity_macs) and row.get("kind") == "ble"
                      and str(row.get("address") or "").upper() in entity_macs)


def _held_state(objects: list, held: dict[str, float], plain: list[str], order: list[str],
                cache: dict, now_ts: float, someones: Any) -> dict[str, Any]:
    """A big crowd's held devices, out of the list once its merges are done
    (the build's, over the listed devices and every held row one could take, as
    before): what the update lists ("listed"); the held devices the merges left
    standing ("rows", as merged) and the held rows none could take ("plain",
    the history's rows themselves; "plain_by" by key); "ts" each held
    device's row time by key;
    "since" the oldest of them; "left" how many rows the update leaves out
    (held_old: one a merge folded into another counts too); "order" the list's
    old order of keys; "now" the build's time. A held device the merges made
    someone's (`someones`: a member someone looks after, its label, device or
    link), or heard now, stays listed."""
    listed, rows, ts = [], [], {}
    moved = 0
    for o in objects:
        k = o.get("key")
        if k in held:
            age = o.get("age_s")
            if isinstance(age, (int, float)) and age > _AROUND_NOW_S and not someones(o):
                rows.append(o)
                ts[k] = held[k]
                continue
            moved += 1
        listed.append(o)
    plain_rows, plain_by = [], {}
    for k in plain:
        row = cache.get(k)
        if isinstance(row, dict):
            plain_rows.append(row)
            plain_by[k] = row
            ts[k] = held[k]
    return {"listed": listed, "rows": rows, "plain": plain_rows, "plain_by": plain_by, "ts": ts,
            "since": min(ts.values()) if ts else None, "left": len(held) - moved,
            "order": order, "now": now_ts}


def _held_log(dom: dict, name: str, now_ts: float, cur: dict[str, float], listed: set, since: float | None,
              again: bool = False) -> dict:
    """What joined (1) and left (0) a set of held things lately, for a screen
    left open between two answers (views/held_objects.js, panel.js
    _mergeHeldAds): `cur` this build's (key -> its time); one that left is
    logged unless the update lists it again or it is older than `since` (the
    oldest still held: it left by age, which the screen works out itself).
    The last _HELD_LOG_S, at most _HELD_LOG_CAP entries, numbered from the
    log's start. `again` (the build before held nothing, or the log is new):
    a new log with a new epoch and nothing in it, so a screen still holding
    an earlier answer asks again. {"epoch", "seq": the last number, "from":
    the first one sent, "events": [[key, 1 or 0], ...]}: a screen that has
    seen fewer than from - 1 has missed some."""
    log = dom.get(name)
    if log is None or again:
        log = dom[name] = {"epoch": secrets.token_hex(4), "seq": 0, "events": deque(), "cur": cur}
        return {"epoch": log["epoch"], "seq": 0, "from": 1, "events": []}
    prev, events, seq = log["cur"], log["events"], log["seq"]
    for k in cur:
        if k not in prev:
            seq += 1
            events.append((seq, now_ts, k, 1))
    for k, t in prev.items():
        if k not in cur and k not in listed and not (since is not None and t < since):
            seq += 1
            events.append((seq, now_ts, k, 0))
    log["seq"], log["cur"] = seq, cur
    while events and (events[0][1] < now_ts - _HELD_LOG_S or len(events) > _HELD_LOG_CAP):
        events.popleft()
    return {"epoch": log["epoch"], "seq": seq,
            "from": events[0][0] if events else seq + 1, "events": [[k, a] for _s, _t, k, a in events]}


def forget_history_memos(dom: dict) -> None:
    """What the snapshot remembered about the history's rows, let go of with
    them (Clear history, a factory reset). The next build starts the held logs
    again (_held_log: a new epoch), so a screen left open asks again. A build
    running meanwhile hands none of it back (_TakenHistory.hand_over)."""
    for k in _HISTORY_MEMOS:
        dom.pop(k, None)
    dom[_HISTORY_GEN] = object()


# hass.data[DOMAIN]: a new object each time forget_history_memos lets go.
_HISTORY_GEN = "_obj_hist_gen"
# hass.data[DOMAIN]: what builds keep beside the history, each read and written
# by builds alone (one at a time: the snapshot lock).
_BUILD_KEYS = ("_obj_hist_last_save", _NRPA_MEMO, _NRPA_PURGE_DONE, _NRPA_PURGED, _HOLD_ON, _MERGE_MEMO,
               _HELD, _HELD_ANSWER, _HELD_LOG, _HELD_ADS, _HELD_ADS_ANSWER, _HELD_ADS_LOG)
_MISSING = object()


class _TakenHistory:
    """The object history and what builds keep beside it (_BUILD_KEYS), as a
    build takes them on the event loop (#118) and hands them back at its end.
    `rows`: the rows the build works on, a copy of the history (`live`), or
    its file's rows before the first build has read it. `dom`: the build's
    own hass.data[DOMAIN] for those keys, the ones it changes in place (the
    throwaway-address memo, the held logs) as copies. `gen`: _HISTORY_GEN as
    it was before the rows were read (_take_history)."""

    def __init__(self, dom: dict, gen: Any, live: dict | None, rows: dict) -> None:
        self.live, self.rows, self.gen = live, rows, gen
        self.was = {k: dom[k] for k in _BUILD_KEYS if k in dom}
        self.dom = dict(self.was)
        if isinstance(self.dom.get(_NRPA_MEMO), dict):
            self.dom[_NRPA_MEMO] = dict(self.dom[_NRPA_MEMO])
        for k in (_HELD_LOG, _HELD_ADS_LOG):
            if isinstance(self.dom.get(k), dict):
                self.dom[k] = {**self.dom[k], "events": deque(self.dom[k]["events"])}

    def hand_over(self, hass: HomeAssistant, rows_set: list, rows_gone: list, save: bool,
                  labels: Any = None) -> None:
        """On the loop: what the build changed, into hass.data[DOMAIN]. The
        history takes the rows the build set and loses the ones it dropped;
        rows anyone else changed meanwhile keep that. A Clear history or a
        factory reset meanwhile (forget_history_memos) wins: nothing of the
        history goes back, nor its memos, and the next build works it out
        again. `save`: the history is due to be written to disk. `labels`:
        the labels as the build read them (ObjectStore.frozen); a label
        deleted since then goes back on none of the rows handed over."""
        dom = hass.data.setdefault(DOMAIN, {})
        gone = dom.get(_HISTORY_GEN) is not self.gen
        for k in _BUILD_KEYS:
            if gone and k in _HISTORY_MEMOS:
                continue
            now = self.dom.get(k, _MISSING)
            if now is _MISSING:
                if k in self.was:
                    dom.pop(k, None)
            elif now is not self.was.get(k, _MISSING):
                dom[k] = now
        if gone:
            return
        if self.live is None:
            if dom.get(DATA_OBJECT_HISTORY) is not None:
                return
            _labels_kept(self.rows.values(), labels, dom.get(DATA_OBJECTS))
            live = dom[DATA_OBJECT_HISTORY] = self.rows
        else:
            live = self.live
            if dom.get(DATA_OBJECT_HISTORY) is not live:
                return
            _labels_kept((row for _k, row in rows_set), labels, dom.get(DATA_OBJECTS))
            for k in rows_gone:
                live.pop(k, None)
            for k, row in rows_set:
                live[k] = row
        if save:
            store = dom.get("_obj_hist_store")
            if store is None:
                from homeassistant.helpers.storage import Store as _Store
                store = dom["_obj_hist_store"] = _Store(hass, 1, OBJECT_HISTORY_STORE_KEY)
            # Strip non-serializable fields before saving. Scheduled, not
            # awaited: the save (~6 MB at 7,800 entries: serialise, write,
            # fsync - far slower on an SD card) ran inside the snapshot lock
            # every interval, holding up the panel's and the presence poll's
            # builds. HA calls the data function when it writes.
            def _hist_data(cache=live) -> dict:
                out = {}
                for _k, _v in cache.items():
                    _sv = dict(_v)
                    _sv.pop("_smoothed", None)
                    _sv.pop("_stale", None)
                    out[_k] = _sv
                return out
            store.async_delay_save(_hist_data, 1)


def _labels_kept(rows: Any, read: Any, now: Any) -> None:
    """The labels on rows a build is handing over, as the label store has them
    now (on the loop): a build read the labels when it began (`read`, its
    copy), and one deleted since (ws_objects' label delete took it off the
    history's rows then) is taken off these rows too, as that delete does. A
    store with no label set or deleted since the copy changes nothing."""
    if read is None or now is None or now is read or now.unchanged_since(read):
        return
    for row in rows:
        if row.get("user_label") and not _object_store_label(now, row):
            row.pop("user_label", None)
            row.pop("identified", None)


async def _take_history(hass: HomeAssistant) -> _TakenHistory:
    """On the loop: the object history for a build (_TakenHistory), read from
    its file the first time. Which history it is (_HISTORY_GEN) is read before
    that read of the file: a restore or a Clear history while the file is read
    is one the build sees at its end."""
    dom = hass.data.setdefault(DOMAIN, {})
    gen = dom.get(_HISTORY_GEN)
    live = dom.get(DATA_OBJECT_HISTORY)
    if live is not None:
        return _TakenHistory(dom, gen, live, dict(live))
    from homeassistant.helpers.storage import Store as _Store
    _hist_store = dom.setdefault("_obj_hist_store", _Store(hass, 1, OBJECT_HISTORY_STORE_KEY))
    return _TakenHistory(dom, gen, None, await async_load_object_history(_hist_store))


class _HaView:
    """What a build reads of Home Assistant, taken on the event loop in one go
    (#118) and read off it after. The registries' entries (areas, devices,
    entities) and the states are Home Assistant's own objects, never changed
    once made (a change makes a new one), so the lists and the dict holding
    them are all that is copied: a pass over references, no deeper."""

    def __init__(self, hass: HomeAssistant) -> None:
        # Each part on its own: one that cannot be read is empty, as the
        # build's sections reading it always took it.
        self.areas: list = []
        self.entries: list[tuple[str, str]] = []
        self.device_entries: list = []
        self.entities: dict[str, Any] = {}
        self.states: list = []
        self.sensors: list = []
        self._by_id: dict[str, Any] | None = None
        try:
            self.areas = list(area_registry.async_get(hass).async_list_areas())
        except Exception:
            _quiet_error("snapshot:view_areas")
        try:
            self.entries = [(e.domain, e.entry_id) for e in hass.config_entries.async_entries()]
        except Exception:
            _quiet_error("snapshot:view_entries")
        try:
            self.device_entries = list(ha_devices(device_registry.async_get(hass)))
        except Exception:
            _quiet_error("snapshot:view_devices")
        try:
            ents = entity_registry.async_get(hass).entities
            self.entities = dict(getattr(ents, "data", ents))
        except Exception:
            _quiet_error("snapshot:view_entities")
        try:
            self.states = list(hass.states.async_all())
            # A Bermuda house's sensors, by Home Assistant's own domain index.
            if any(d == "bermuda" for d, _e in self.entries):
                self.sensors = list(hass.states.async_all("sensor"))
        except Exception:
            _quiet_error("snapshot:view_states")

    def entity(self, entity_id: str) -> Any:
        return self.entities.get(entity_id)

    def state(self, entity_id: str) -> Any:
        """As Home Assistant's own hass.states.get: the id as given, else in
        lower case (a saved tag can be written with capitals)."""
        if self._by_id is None:
            self._by_id = {s.entity_id: s for s in self.states}
        return self._by_id.get(entity_id) or self._by_id.get(entity_id.lower())


class _StoresView:
    """PadSpan's own stores as a build reads them once its steps on the loop
    have run (the Find My bridge, the shared beacon ids, the name links),
    taken on the event loop (#118): the labels and the device registry as
    copies (ObjectStore.frozen, DeviceRegistry.frozen), the answer to "does
    someone look after this device" over those copies and every other store
    that can say so (MergeGuard.frozen), whether the name links have loaded,
    the history's limits, and what the radios said of each address's type."""

    def __init__(self, hass: HomeAssistant) -> None:
        dom = hass.data.get(DOMAIN, {})
        labels, registry = dom.get(DATA_OBJECTS), dom.get(DATA_DEVICE_REGISTRY)
        self.labels = labels.frozen() if labels is not None else None
        self.registry = registry.frozen() if registry is not None else None
        try:
            self.guard = MergeGuard.frozen(hass, self.labels, self.registry)
        except Exception:  # noqa: BLE001 — the guessing merges held back this build, as before the stores load
            _quiet_error("snapshot:merge_guard")
            self.guard = MergeGuard.unready()
        # The name links' addresses are in the guard's answer (merge_guard._name_links).
        self.links_on = dom.get(_LABEL_LINKS) is not None
        self.espresense = dom.get(DATA_ESPRESENSE_MQTT) is not None
        self.history_ttl_s = _object_history_ttl_s(hass)
        self.history_max = _low_memory.history_max(hass)
        known_now = getattr(get_bluetooth_live(hass), "known_type_now", None)
        self.known_type = known_now() if known_now is not None else (lambda _address: None)


def _advance(build: Any, value: Any, err: BaseException | None) -> tuple[bool, Any]:
    """Run the build in this worker thread up to its next step on the event
    loop: (False, that step) or (True, the snapshot)."""
    try:
        return False, (build.throw(err) if err is not None else build.send(value))
    except StopIteration as done:
        return True, done.value


async def _build_live_snapshot(hass: HomeAssistant) -> dict:
    """Build a comprehensive snapshot of all PadSpan-relevant HA data.

    Discovers:
      - BLE scanners (radios) and advertisements from bluetooth_live
      - Rooms from the HA Area Registry
      - Tag/entity candidates (Bermuda, device_tracker, sensor)
      - BLE objects grouped by identity (MAC, iBeacon, private_ble/IRK)
      - Room assignments via RSSI-to-scanner-area mapping
      - Object history cache (7-day rolling, disk-backed)
      - Traceback position recording for playback

    Off the event loop (#118): the build's own work (_build) runs in a worker
    thread, and Home Assistant goes on meanwhile. A build of a few thousand
    devices took seconds on a small machine, all of it on the loop, and a
    Zigbee radio that waited that long for an answer was restarted. _build
    stops at each thing only the loop may do: read the receivers' caches and
    Home Assistant's registries, ask the IRK resolver, step the Find My bridge,
    the shared beacon ids and the name links, open the history, and at the end
    hand back what it changed (its last step). Each runs here, with `hass`,
    while _build waits; _build itself never has `hass`, and reads PadSpan's
    stores through copies those steps took.

    IMPORTANT: This function must never raise.  If any subsection fails, it
    logs and continues so the UI always gets a renderable (possibly sparse) result.
    """
    try:
        await _device_tables.async_load_tables(hass)  # the name tables, off the loop, once
    except Exception as _tbl_err:  # noqa: BLE001 - without them objects just have no maker yet
        _quiet_error("snapshot:device_tables")
        _LOGGER.debug("Name tables not loaded: %s", _tbl_err)
    build = _build()
    value: Any = None
    err: BaseException | None = None
    on_loop_s = 0.0
    while True:
        done, step = await hass.async_add_executor_job(_advance, build, value, err)
        if done:
            # How long this build's steps held the loop (awaits within them
            # included), for the opt-in report: what #118 is about.
            record_duration(hass, "snap_loop", on_loop_s * 1000.0)
            return step
        t0 = time.perf_counter()
        try:
            value, err = step(hass), None
            if inspect.isawaitable(value):
                value = await value
        except Exception as step_err:  # noqa: BLE001 — handed to _build, where the build's own handler takes it
            value, err = None, step_err
        on_loop_s += time.perf_counter() - t0


def _build() -> Generator[Any, Any, dict]:
    """The build itself (_build_live_snapshot), in a worker thread. A step on
    the loop is a function of `hass`, yielded; what it returns (or raises)
    comes back here. Nothing else here reads or changes anything Home
    Assistant or the rest of PadSpan can see: what it reads came from those
    steps (copies, or Home Assistant's never-changed objects), and everything
    it changes is its own until its last step hands it over."""
    snapshot: dict[str, Any] = {
        "source": "live",
        "generated_at": dt_util.utcnow().isoformat(),
        "rooms_discovered": [],
        "receivers": [],
        "tags": [],
        "room_tag_map": {},
        "room_tag_map_live": {},
        "room_tag_map_missing": {},
        "room_tag_map_saved": {},
        "raw_counts": {},
    }

    # Each phase's time, for the opt-in report (perf_sampler "snap_<phase>";
    # a no-op while it is off). The whole build has been timed since 0.38.103,
    # and a third of the installs reporting take 1.4-18 s for it, all of them
    # with Bermuda — this says which part. Noted here, handed over at the end
    # (_hand_over), as are the report's counts (_bumps).
    _timings: list[tuple[str, float]] = []
    _bumps: list[tuple[str, int]] = []

    def _bump(event: str, n: int = 1) -> None:
        """A count for the opt-in report (telemetry.bump), handed over at the end."""
        _bumps.append((event, n))

    # What the last step (_hand_over) puts in hass.data[DOMAIN], by key.
    _to_dom: dict[str, Any] = {}
    _phase_t = [time.perf_counter()]
    # The "ha" phase never stops for the loop, so this thread's CPU time over
    # it is PadSpan's own work: next to its wall time it says whether a slow
    # build is PadSpan's code or the process starved by other threads
    # (0.38.133; 13-16 s "ha" phases on two VMs with only ~5k states).
    _phase_c = [time.thread_time()]
    _sub_t = [time.perf_counter()]

    def _phase_done(name: str) -> None:
        now = time.perf_counter()
        _timings.append(("snap_" + name, (now - _phase_t[0]) * 1000.0))
        if name == "ha":
            _timings.append(("snap_ha_cpu", (time.thread_time() - _phase_c[0]) * 1000.0))
            _timings.append(("snap_ha_radios", (now - _sub_t[0]) * 1000.0))
        _phase_t[0] = now
        _phase_c[0] = time.thread_time()
        _sub_t[0] = now

    def _sub_done(name: str) -> None:
        now = time.perf_counter()
        _timings.append(("snap_" + name, (now - _sub_t[0]) * 1000.0))
        _sub_t[0] = now

    def _receivers(hass: HomeAssistant) -> tuple:
        """On the loop: the receivers' caches change with every advert. Each
        receiver integration's reading of its cache (Bluetooth's rest of the
        work comes back to run off the loop: BluetoothLive.take_snapshot);
        with them what the build reads of Home Assistant (_HaView), the
        settings, the coordinator's saved room->tag map and whether the
        report is on."""
        ble_rest = esp_snap = tas_snap = None
        ble_read = True
        try:
            bl = get_bluetooth_live(hass)
            if bl is not None:
                # Max age is user-configurable (Settings → Presence).  Clamped to
                # [60s, 4h]; the cache itself keeps no longer, and low-memory mode
                # caps both (low_memory.py).
                _ble_age = _low_memory.ble_age_s(hass)
                bl.cache_age_s = _ble_age
                bl.cache_max_addrs = _low_memory.ble_max_addrs(hass)
                ble_rest = bl.take_snapshot(max_ads=_low_memory.snapshot_ads(hass), max_age_s=_ble_age)
        except Exception:
            _quiet_error("snapshot:ble_read")
            ble_read = False
        try:
            esp_mqtt = hass.data.get(DOMAIN, {}).get(DATA_ESPRESENSE_MQTT)
            if esp_mqtt is not None:
                esp_mqtt.cache_age_s = _low_memory.ble_age_s(hass)
                esp_snap = esp_mqtt.get_snapshot(max_age_s=_ble_age if "_ble_age" in dir() else 900,
                                                 max_ads=_low_memory.snapshot_ads(hass))
        except Exception:
            _quiet_error("snapshot:espresense_read")
        try:
            from .tasmota_ble import DATA_TASMOTA_BLE  # noqa: PLC0415
            _tas = hass.data.get(DOMAIN, {}).get(DATA_TASMOTA_BLE)
            if _tas is not None:
                _tas.cache_age_s = _low_memory.ble_age_s(hass)
                _tas.max_addrs = min(5000, _low_memory.ble_max_addrs(hass) or 5000)
                tas_snap = _tas.get_snapshot(max_age_s=_low_memory.ble_age_s(hass))
        except Exception:
            _quiet_error("snapshot:tasmota_read")
        dom = hass.data.get(DOMAIN, {})
        # SettingsStore.async_set replaces its dict whole, so this one's values
        # are never changed under the build; the copy keeps it so for any
        # other writer.
        _st_all = dom.get(DATA_SETTINGS)
        settings = dict(_st_all.data) if _st_all else {}
        # --- Saved (configured) room→tag map (from coordinator) ---
        # In many setups, you curate your rooms/tags here. We keep this separately
        # from live-discovered tags so 'live' views don't get polluted by placeholders.
        saved: dict[str, list[str]] | None = None
        try:
            coord = dom.get(DATA_COORDINATOR)
            if coord and getattr(coord, 'room_tag_map', None):
                saved = {str(k): list(v) for k, v in (coord.room_tag_map or {}).items() if isinstance(v, (list, tuple))}
        except Exception:
            _quiet_error("snapshot:saved_room_tags")
            saved = {}
        from .telemetry import enabled as _telemetry_on  # noqa: PLC0415
        return (ble_read, ble_rest, esp_snap, tas_snap,
                _HaView(hass), settings, saved, _telemetry_on(hass))

    _ble_read, _ble_rest, esp_snap, _tas_snap, ha, settings, _saved_map, _report_on = yield _receivers

    # --- Bluetooth (scanners + advertisements) ---
    # Fetched FIRST because downstream sections (objects, room assignment) depend on it.
    try:
        if not _ble_read:       # its cache could not be read (snapshot:ble_read)
            snapshot["ble"] = {"radios": [], "advertisements": [], "diag": {"ok": False, "errors": ["ble_snapshot_error"]}}
        elif _ble_rest is not None:
            snapshot["ble"] = _ble_rest()
        else:
            snapshot["ble"] = {"radios": [], "advertisements": [], "diag": {"ok": False, "errors": ["no_bluetooth_live"]}}
    except Exception:
        _quiet_error("snapshot:ble")
        snapshot["ble"] = {"radios": [], "advertisements": [], "diag": {"ok": False, "errors": ["ble_snapshot_error"]}}

    # --- ESPresense MQTT (merge into BLE snapshot if enabled) ---
    try:
        if esp_snap is not None:
            ble = snapshot.setdefault("ble", {"radios": [], "advertisements": [], "diag": {}})
            ble["radios"].extend(esp_snap.get("radios", []))
            ble["advertisements"].extend(esp_snap.get("advertisements", []))
            ble["diag"]["espresense"] = esp_snap.get("diag", {})
            # Re-sort merged advertisements by age
            ble["advertisements"].sort(key=lambda x: x.get("age_s", 1e9))
    except Exception:
        _quiet_error("snapshot:espresense")
        pass

    # --- Tasmota BLE over MQTT (merged the same way, if enabled) ---
    try:
        if _tas_snap is not None:
            ble = snapshot.setdefault("ble", {"radios": [], "advertisements": [], "diag": {}})
            ble.setdefault("radios", []).extend(_tas_snap.get("radios", []))
            ble.setdefault("advertisements", []).extend(_tas_snap.get("advertisements", []))
            ble.setdefault("diag", {})["tasmota"] = _tas_snap.get("diag", {})
            ble["advertisements"].sort(key=lambda x: x.get("age_s", 1e9))
    except Exception:
        _quiet_error("snapshot:tasmota")
        pass

    _phase_done("ble")

    # --- Areas (rooms) ---
    area_by_id: dict[str, str] = {}
    try:
        area_by_id = {a.id: a.name for a in ha.areas}
        snapshot["rooms_discovered"] = sorted(area_by_id.values())
    except Exception:
        _quiet_error("snapshot:areas")
        pass

    # --- Find Bermuda config entries (if installed) ---
    # Bermuda is a popular BLE presence integration.  We auto-detect its entities
    # as "tag candidates" unless the user has set bermuda_ignore=true.
    bermuda_entry_ids: set[str] = set()
    _bermuda_ignore = False
    try:
        if settings.get("bermuda_ignore"):
            _bermuda_ignore = True
    except Exception:
        _quiet_error("snapshot:bermuda_ignore")
        pass
    # Always discover Bermuda entry IDs (needed for both include and exclude logic)
    _all_bermuda_entry_ids: set[str] = set()
    try:
        for _domain, _entry_id in ha.entries:
            if _domain == "bermuda":
                _all_bermuda_entry_ids.add(_entry_id)
    except Exception:
        _quiet_error("snapshot:config_entries")
        pass
    if not _bermuda_ignore:
        bermuda_entry_ids = set(_all_bermuda_entry_ids)

    # --- Receivers (devices belonging to Bermuda entries) ---
    try:
        receivers: list[dict[str, Any]] = []
        for dev in ha.device_entries:
            if bermuda_entry_ids and not bermuda_entry_ids.isdisjoint(ha_device_config_entries(dev)):
                receivers.append(
                    {
                        "id": dev.id,
                        "name": dev.name_by_user or dev.name or dev.model or "Receiver",
                        "manufacturer": dev.manufacturer or "",
                        "model": dev.model or "",
                        "sw_version": dev.sw_version or "",
                    }
                )
        snapshot["receivers"] = sorted(receivers, key=lambda d: (d.get("name") or "").lower())
    except Exception:
        _quiet_error("snapshot:receivers")
        snapshot["receivers"] = []

    _sub_done("ha_areas")   # areas, Bermuda entries, receivers

    # --- Tag candidates + room mapping ---
    # Walk every HA entity and heuristically determine which ones represent
    # BLE trackable objects and which room they're currently in.

    def _norm(s: str) -> str:
        """Case-fold + strip for fuzzy room name matching."""
        return (s or "").strip().casefold()

    known_rooms = {_norm(r): r for r in snapshot.get("rooms_discovered", [])}

    def _room_from_state(entity_id: str, st: State) -> str | None:
        """Determine which room an entity is in, trying 4 strategies in priority order."""
        # 1) state string equals a room name
        room = known_rooms.get(_norm(st.state))
        if room:
            return room

        # 2) explicit attribute hints
        for key in ("room", "area", "area_name"):
            v = st.attributes.get(key)
            if isinstance(v, str):
                room = known_rooms.get(_norm(v))
                if room:
                    return room

        # 3) entity registry area assignment
        ent = ha.entity(entity_id)
        if ent and ent.area_id and ent.area_id in area_by_id:
            return area_by_id[ent.area_id]

        # 4) attribute area_id
        aid = st.attributes.get("area_id")
        if isinstance(aid, str) and aid in area_by_id:
            return area_by_id[aid]

        return None

    def _is_candidate(entity_id: str, st: State) -> bool:
        """Return True if the entity looks like a BLE presence-tracking entity.

        Accepts: Bermuda config_entry entities, entities with *_area_last_seen
        naming patterns, entities with receiver/rssi/distance attributes, and
        entities with bluetooth-ish keywords in their entity_id or name.
        """
        ent = ha.entity(entity_id)
        # When bermuda_ignore is on, reject any entity from a Bermuda config entry
        if _bermuda_ignore and ent and ent.config_entry_id in _all_bermuda_entry_ids:
            return False
        if ent and ent.config_entry_id in bermuda_entry_ids:
            return True

        dom = entity_id.split('.', 1)[0]
        if dom not in ('device_tracker', 'sensor', 'binary_sensor', 'tag', 'text_sensor'):
            return False

        n = _norm(getattr(st, 'name', '') or st.attributes.get('friendly_name', ''))
        eidn = _norm(entity_id)

        # Strong patterns for 'current room/area' entities (Bermuda-style and similar).
        if any(p in eidn for p in ('_area_last_seen', 'area_last_seen', '_room_last_seen', 'room_last_seen', 'nearest_area', 'nearest_room')):
            return True
        if 'last_seen' in eidn and ('area' in eidn or 'room' in eidn):
            return True

        # Attribute hints (many BLE/RTLS integrations expose receiver/rssi fields).
        for k in ('nearest_receiver', 'receiver', 'receivers', 'rssi', 'distance', 'gateway', 'bermuda'):
            if k in (st.attributes or {}):
                return True

        # Bluetooth-ish heuristics (fallback), as whole words: substrings made
        # sensor.kitchen_voltage ("tag") and binary_sensor.dining_table_occupancy
        # ("ble") tracked objects, present in their area.
        return bool(_BT_WORD.search(eidn) or _BT_WORD.search(n))

    import re as _re  # noqa: PLC0415
    # Digits are a boundary (beacon1, tag1_room, ble01) and a tag can carry
    # its maker's prefix (airtag, smarttag2, ibeacon, bletag); a word inside
    # another word (kitchen_voltage, dining_table) is not one.
    _BT_WORD = _re.compile(r"(?:^|[^a-z])(?:air|smart|i|ble)?(?:ble|bluetooth|bermuda|tags?|beacons?)(?:[^a-z]|$)")

    def _looks_like_room_tracker(entity_id: str, st: State) -> bool:
        """Safety net for live mode: accept entities whose id/attrs look like location trackers."""
        eidn = _norm(entity_id)
        if any(p in eidn for p in ('_area_last_seen', 'area_last_seen', '_room_last_seen', 'room_last_seen', 'nearest_area', 'nearest_room')):
            return True
        if 'last_seen' in eidn and ('area' in eidn or 'room' in eidn):
            return True
        for k in ('nearest_receiver', 'receiver', 'receivers', 'rssi', 'distance', 'gateway'):
            if k in (st.attributes or {}):
                return True
        return False

    tags: list[dict[str, Any]] = []
    room_tag_map_live: dict[str, list[str]] = {r: [] for r in (snapshot.get('rooms_discovered') or [])}
    room_tag_map_missing: dict[str, list[str]] = {r: [] for r in (snapshot.get('rooms_discovered') or [])}

    # The saved (configured) room→tag map, as _receivers read it.
    saved_room_tag_map: dict[str, list[str]] = (
        _saved_map if _saved_map is not None else {r: [] for r in (snapshot.get('rooms_discovered') or [])})
    def _resolve_saved_entity_id(tag_id: str) -> str:
        """Resolve a saved tag ID (which may be a tag.* placeholder) to a real HA entity.

        The coordinator's room_tag_map may contain tag.* entries from sample mode
        or user configuration.  We try common Bermuda/BLE naming patterns and
        finally do a fuzzy search across all HA states.
        """
        if ha.state(tag_id):
            return tag_id
        if "." not in tag_id:
            return tag_id
        dom, obj = tag_id.split(".", 1)
        if dom != "tag":
            return tag_id

        # Common Bermuda / presence naming patterns
        guesses = [
            f"sensor.{obj}_area_last_seen",
            f"sensor.{obj}_area",
            f"sensor.{obj}_room",
            f"device_tracker.{obj}",
            f"text_sensor.{obj}_area_last_seen",
            f"text_sensor.{obj}_area",
        ]
        for g in guesses:
            if ha.state(g):
                return g

        # Fuzzy fallback: find an entity id containing the object id. The
        # location-like entity ids are gathered ONCE per build and shared by
        # every saved tag that gets here: it was a walk over every HA state
        # per missing tag, per build — and a Bermuda house has tens of
        # thousands of states.
        objn = _norm(obj)
        if not objn:
            return tag_id
        if _fuzzy_eids is None:
            _fuzzy_eids_init()
        for eid, eidn in _fuzzy_eids or ():
            if objn in eidn:
                return eid

        return tag_id

    _fuzzy_eids: list[tuple[str, str]] | None = None

    def _fuzzy_eids_init() -> None:
        nonlocal _fuzzy_eids
        _fuzzy_eids = []
        for st in ha.states:
            eidn = _norm(st.entity_id)
            if any(k in eidn for k in ("area", "room", "bermuda", "ble", "beacon", "tag")):
                _fuzzy_eids.append((st.entity_id, eidn))

    mapped = 0

    def _add_tag(entity_id: str, st: Any, room: str) -> None:
        nonlocal mapped
        tag_label = st.attributes.get('friendly_name') or entity_id.split('.', 1)[-1]

        extra: dict[str, Any] = {}
        for k in ('nearest_receiver', 'receiver', 'rssi', 'distance', 'gateway',
                   'mac_address', 'address', 'mac', 'scanner', 'scanners'):
            if k in (st.attributes or {}):
                extra[k] = st.attributes.get(k)

        tags.append({
            'entity_id': entity_id,
            'name': str(tag_label),
            'room': room,
            'state': st.state,
            **extra,
        })

        room_tag_map_live.setdefault(room, []).append(entity_id)
        mapped += 1

    cand = 0
    _bermuda_best: dict[str, tuple[int, str, Any, str]] = {}   # device_id -> best entity
    # Bermuda devices that have an Area sensor (whatever it reads right now).
    _bermuda_area_devices: set[str] = set()
    if _all_bermuda_entry_ids:
        try:
            for _st0 in ha.sensors:
                if _st0.entity_id.endswith("_area"):
                    _e0 = ha.entity(_st0.entity_id)
                    if _e0 and _e0.device_id and _e0.config_entry_id in _all_bermuda_entry_ids:
                        _bermuda_area_devices.add(_e0.device_id)
        except Exception:
            _quiet_error("snapshot:bermuda_area_devices")
            pass

    def _bermuda_never_an_object(entity_id: str, attrs: Any, device_id: str) -> bool:
        """A Bermuda device's entity that never becomes its object. The
        selection below and the object-history purge both ask this, so what
        one skips the other cannot replay."""
        if "area_scanner_name" in attrs or "_distance_to_" in entity_id:
            return True
        # A device with an Area sensor is that sensor alone: it reads
        # the current room, and "unknown" when the device is out of
        # range - absent, not moved. Picking by state swapped to Area
        # Last Seen while away and back again on return, leaving a
        # second object in the old room.
        return device_id in _bermuda_area_devices and not entity_id.endswith("_area")

    try:
        for st in ha.states:
            entity_id = st.entity_id
            _ent_entry = None

            # Skip our own derived sensor/tracker entities (area, distance) — they are
            # characteristics of BLE objects already in section B/C of the objects list.
            # Including them would show "Dog Distance" and "Dog Area" as separate "objects".
            try:
                _ent_entry = ha.entity(entity_id)
                if _ent_entry and _ent_entry.platform == DOMAIN:
                    continue
            except Exception:
                _quiet_error("snapshot:entity_entry")
                pass

            # Determine room/area first (state often contains the room name).
            room = _room_from_state(entity_id, st)
            if not room:
                continue

            # Bermuda Ignore covers both checks: the room-tracker one matched
            # every sensor.*_area_last_seen, so ignored Bermuda still came in.
            _from_bermuda = bool(_ent_entry and _ent_entry.config_entry_id in _all_bermuda_entry_ids)
            if _bermuda_ignore and _from_bermuda:
                continue

            # Candidate filter: accept Bermuda (by config_entry), common '*_area_last_seen' patterns, or receiver/rssi hints.
            if not (_is_candidate(entity_id, st) or _looks_like_room_tracker(entity_id, st)):
                continue
            cand += 1

            # One Bermuda device, one object. Its Area and Floor sensors both
            # carry area_name, and each per-scanner "Distance to" sensor carries
            # the SCANNER's area: one phone became two objects, or two per
            # scanner (devices x scanners x 2) - each in a room of its own.
            if _from_bermuda and getattr(_ent_entry, "device_id", None):
                if _bermuda_never_an_object(entity_id, st.attributes or {}, _ent_entry.device_id):
                    continue
                _by_state = known_rooms.get(_norm(st.state)) is not None
                _rank = (0 if _by_state and "last_seen" not in entity_id
                         else 1 if _by_state else 2)
                _prev = _bermuda_best.get(_ent_entry.device_id)
                if _prev is not None and (_prev[0], _prev[1]) <= (_rank, entity_id):
                    continue
                _bermuda_best[_ent_entry.device_id] = (_rank, entity_id, st, room)
                continue

            _add_tag(entity_id, st, room)
        for _rank, entity_id, st, room in _bermuda_best.values():
            _add_tag(entity_id, st, room)
    except Exception:
        _quiet_error("snapshot:entities")
        # If anything weird happens, keep the UI alive with whatever we collected.
        pass

    # --- Merge in configured tags (even if heuristics didn't find them) ---
    saved_total = 0
    saved_found = 0
    saved_missing = 0
    try:
        for room, ids in (saved_room_tag_map or {}).items():
            if not isinstance(ids, (list, tuple)):
                continue
            for tag_id in ids:
                if not isinstance(tag_id, str):
                    continue
                saved_total += 1
                resolved = _resolve_saved_entity_id(tag_id)
                st = ha.state(resolved)
                if st is None:
                    saved_missing += 1
                    tags.append(
                        {
                            "entity_id": resolved,
                            "name": tag_id,
                            "room": room,
                            "state": "unavailable",
                            "missing": True,
                            "source": "saved_map",
                        }
                    )
                    room_tag_map_missing.setdefault(room, []).append(resolved)
                    mapped += 1
                    continue

                saved_found += 1
                label = st.attributes.get("friendly_name") or getattr(st, "name", None) or tag_id
                tags.append(
                    {
                        "entity_id": resolved,
                        "name": str(label),
                        "room": room,
                        "state": st.state,
                        "source": "saved_map",
                    }
                )
                room_tag_map_live.setdefault(room, []).append(resolved)
                mapped += 1
    except Exception:
        _quiet_error("snapshot:room_tag_rows")
        pass

    # De-dupe tags by entity_id while keeping first occurrence
    seen = set()
    deduped: list[dict[str, Any]] = []
    for t in tags:
        eid = t.get("entity_id")
        if eid in seen:
            continue
        seen.add(eid)
        deduped.append(t)

    snapshot["tags"] = deduped
    snapshot["room_tag_map_saved"] = saved_room_tag_map
    snapshot["room_tag_map_missing"] = room_tag_map_missing
    snapshot["room_tag_map_live"] = room_tag_map_live
    snapshot["room_tag_map"] = room_tag_map_live
    snapshot["raw_counts"] = {
        "areas": len(snapshot.get("rooms_discovered") or []),
        "receivers": len(snapshot.get("receivers") or []),
        "candidate_entities": cand,
        "mapped_entities": mapped,
        "saved_entities_total": saved_total if 'saved_total' in locals() else 0,
        "saved_entities_found": saved_found if 'saved_found' in locals() else 0,
        "saved_entities_missing": saved_missing if 'saved_missing' in locals() else 0,
    }


    _sub_done("ha_tags")    # the walk over every state, saved tags

    # NOTE: snapshot["ble"] was already set at the top of this function.
    # Do NOT overwrite it here — a second bl.get_snapshot() call could return
    # empty data if get_bluetooth_live() returns None, wiping all BLE ads.

    # Attach area_name and device_id to radios (best-effort, from HA device_registry).
    #
    # Identity goes through RadioDeviceIndex, which matches whole names rather
    # than substrings of them. This used to take the first device whose name
    # merely appeared in the radio's, out of an unordered registry, so a proxy
    # called "btproxy" claimed "btproxy_livingroom" and "btproxy_kitchen" too
    # and all three showed the same area (issue #65). The area shown here is
    # also the area written by radio_area_set, which is why one bad rule moved
    # scanners in pairs.
    #
    # `device_match` records how each radio was identified, so the Health view
    # and the usage report can count collisions without anyone having to notice
    # and report one. It carries the reason only, never the colliding names.
    try:
        area_names = {a.id: a.name for a in ha.areas}
        index = RadioDeviceIndex(devices=ha.device_entries)
        # The registries' size, and the most devices sharing one name: the
        # match above was quadratic in that (fixed 0.38.136), and a slow "ha"
        # phase on some Bermuda houses is still unexplained (opt-in report).
        # Counted only while the report is on: each is a pass over every device.
        if _report_on:
            _timings.append(("ha_devices", float(index.devices_n)))
            _timings.append(("dev_dup", float(index.same_name_max)))
            _timings.append(("ha_entities", float(len(ha.entities))))
        for radio in ((snapshot.get("ble") or {}).get("radios") or []):
            match = index.resolve(radio.get("source"), radio.get("name"))
            radio["device_match"] = match.reason
            if match.device is not None:
                if not radio.get("device_id"):
                    radio["device_id"] = match.device.id
                area_id = index.area_id_of(match.device)
                if not radio.get("area_name") and area_id:
                    area = area_names.get(area_id, "")
                    if area:
                        radio["area_name"] = area
            radio["display_name"], radio["name_from"] = radio_display(radio, match.device, index.parent_of(match.device))
        # The two Shelly rules' use, for the opt-in report (telemetry.py
        # health.radios_shelly_mac / radios_area_via). Counts, never names.
        (snapshot.setdefault("ble", {}))["shelly_rules"] = {"mac": index.shelly_matched, "area_via": index.area_from_via}
    except Exception:
        _quiet_error("snapshot:radio_areas")
        pass

    # Attach network info (IP, WiFi SSID) from entity states for each radio's device
    try:
        import re as _re

        # Strategy 1: device_id based lookup (most reliable when device_id is set)
        dev_entities: dict[str, list] = {}
        for ent in ha.entities.values():
            if ent.device_id:
                dev_entities.setdefault(ent.device_id, []).append(ent)

        # Strategy 2: entity slug prefix lookup (works even without device_id)
        # ESPHome entities follow the pattern: sensor.<slug>_ip_address, etc.
        # Build a map from slug prefix → list of entity entries
        # Radio name "Office Proxy" → slug "office_proxy"
        def _name_to_slug(name: str) -> str:
            return _re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")

        def _find_net_entities(radio: dict) -> list:
            """Find network-related entities for a radio via device_id or name/source slug."""
            candidates: list = []
            # Try device_id first
            did = radio.get("device_id")
            if did and did in dev_entities:
                candidates = dev_entities[did]
            # Fallback: search by entity slug prefix matching radio name or source
            if not candidates:
                slugs_to_try = set()
                rname = radio.get("name") or ""
                rsource = radio.get("source") or ""
                if rname:
                    slugs_to_try.add(_name_to_slug(rname))
                if rsource:
                    slugs_to_try.add(_name_to_slug(rsource))
                for slug in slugs_to_try:
                    if slug and len(slug) >= 3:
                        candidates.extend(_net_by_slug().get(slug, ()))
                    if candidates:
                        break
            return candidates

        # sensor./text_sensor. network entities by every "_"-prefix of their
        # object id, built once per build: the fallback walked the whole entity
        # registry per slug per radio (Bermuda adds devices x scanners x 2
        # rows; 25,000 rows x 20 radios was 240 ms a build). Only entities
        # _apply_net_info can use are indexed.
        _net_idx: dict[str, list] = {}
        _net_idx_built: list[bool] = [False]

        def _net_by_slug() -> dict[str, list]:
            if not _net_idx_built[0]:
                _net_idx_built[0] = True
                for ent in ha.entities.values():
                    eid = ent.entity_id or ""
                    dom, _, obj_id = eid.partition(".")
                    if dom not in ("sensor", "text_sensor"):
                        continue
                    low = obj_id.lower()
                    if not any(k in low for k in ("ip", "ssid", "signal", "connection_type", "network_type")):
                        continue
                    parts = obj_id.split("_")
                    for i in range(1, len(parts)):
                        _net_idx.setdefault("_".join(parts[:i]), []).append(ent)
            return _net_idx

        def _apply_net_info(radio: dict, entities: list) -> None:
            """Copy IP/SSID/signal/connection-type fields onto `radio` from
            whichever candidate entities matched it, first-match-wins per
            field (radio.get(...) is only falsy the first time a field is
            filled). unknown/unavailable states are skipped so a proxy that
            hasn't reported yet doesn't stamp a permanent blank over a value
            a later entity in the list would have supplied.
            """
            for ent in entities:
                eid = ent.entity_id or ""
                eid_lower = eid.lower()
                st = ha.state(eid)
                if not st or st.state in ("unknown", "unavailable", ""):
                    continue
                val = st.state
                # IP address sensor
                if not radio.get("ip") and ("ip_address" in eid_lower or eid_lower.endswith("_ip")):
                    radio["ip"] = val
                # WiFi SSID sensor
                elif not radio.get("ssid") and ("ssid" in eid_lower):
                    radio["ssid"] = val
                # WiFi signal strength
                elif not radio.get("wifi_signal") and ("wifi_signal" in eid_lower or "signal_strength" in eid_lower):
                    try:
                        radio["wifi_signal"] = int(float(val))
                    except (ValueError, TypeError):
                        pass
                # Connection type (wired/wireless)
                elif not radio.get("connection_type") and ("connection_type" in eid_lower or "network_type" in eid_lower):
                    radio["connection_type"] = val

        for radio in ((snapshot.get("ble") or {}).get("radios") or []):
            ents = _find_net_entities(radio)
            if ents:
                _apply_net_info(radio, ents)
    except Exception:
        _quiet_error("snapshot:radio_network")
        pass

    # Mark radios flagged as "lost" or "disabled" in PadSpan settings.
    # These sources are excluded from location math downstream (per-object
    # per-scanner RSSI maps + strongest-scanner fallback room assignment),
    # but stay in the radios list so the UI can show them as lost/disabled.
    _excluded_radio_srcs: set[str] = set()
    try:
        from .presence_rules import excluded_sources  # noqa: PLC0415

        _settings_d = settings
        lost_set     = _settings_d.get("lost_radios",     {}) or {}
        disabled_set = _settings_d.get("disabled_radios", {}) or {}
        # All three masks, not just the two that carry a UI badge. This set
        # decides which receivers may assign a room downstream, and it used to
        # omit `excluded_scanners` — so a receiver the user had explicitly
        # masked because it had physically MOVED went on placing objects.
        # lost_set/disabled_set stay separate below purely for the badges.
        _excluded_radio_srcs = set(excluded_sources(_settings_d))
        for radio in ((snapshot.get("ble") or {}).get("radios") or []):
            src = str(radio.get("source") or "")
            if src in lost_set:
                radio["lost"] = True
                radio["lost_since"] = lost_set[src].get("marked_at", "")
            if src in disabled_set:
                radio["disabled"] = True
                radio["disabled_since"] = disabled_set[src].get("marked_at", "")
    except Exception:
        _quiet_error("snapshot:excluded_sources")
        pass

    # ---- Backwards-compatible aliases for the frontend ----
    # Some UI modules (overview, legacy panels) expect these keys.
    if "rooms" not in snapshot:
        snapshot["rooms"] = [{"name": r} for r in (snapshot.get("rooms_discovered") or [])]

    # Preserve the older "receivers" device list under a clearer name too.
    if "bermuda_devices" not in snapshot:
        snapshot["bermuda_devices"] = snapshot.get("receivers") or []

    _phase_done("ha")

    # What the objects phase hands on (to the enrichment and _hand_over): the
    # stores as it read them, the history taken, whether it is due on disk,
    # and the build's own hass.data[DOMAIN] keys (_TakenHistory).
    _stores: _StoresView | None = None
    _taken: _TakenHistory | None = None
    _rows_were: dict[str, Any] = {}
    _save_history = False
    _dom: dict[str, Any] = {}

    # --- Derived "objects" list (entities + BLE addresses) ---
    # This is the core data structure the UI consumes.  It merges three sources:
    #   (A) Entity-based objects (Bermuda device_trackers, sensors with area states)
    #   (B) Raw BLE advertisement objects (deduplicated by MAC address)
    #   (B2) Private BLE objects (rotating-MAC phones merged by IRK canonical_id)
    #   (C) iBeacon objects (merged by UUID:major:minor across rotating MACs)
    # After building, we run aggressive deduplication (D1-D7) to collapse duplicates
    # from MAC rotation, multi-protocol broadcasts, and Apple continuity noise.
    try:
        # Main devices by id (see util.ha_devices for why not the registry's async_get).
        dev_by_id = {dev.id: dev for dev in ha.device_entries}

        # Build a quick map of Bluetooth address -> HA device (device_registry)
        addr_to_device: dict[str, dict[str, Any]] = {}
        for dev in dev_by_id.values():
            try:
                for (ctype, cid) in (dev.connections or set()):
                    if str(ctype) == "bluetooth" and isinstance(cid, str):
                        addr_to_device[cid.upper()] = {
                            "device_id": dev.id,
                            "name": dev.name_by_user or dev.name or dev.model or "",
                            "manufacturer": dev.manufacturer or "",
                            "model": dev.model or "",
                        }
            except Exception:
                _quiet_error("snapshot:device_connections")
                continue

        # Map Bluetooth address -> tag entities that belong to the same HA device.
        addr_to_entities: dict[str, list[str]] = {}
        for t in (snapshot.get("tags") or []):
            eid = t.get("entity_id")
            if not eid:
                continue
            ent = ha.entity(eid)
            if not ent or not ent.device_id:
                continue
            dev = dev_by_id.get(ent.device_id)
            if not dev:
                continue
            for (ctype, cid) in (dev.connections or set()):
                if str(ctype) == "bluetooth" and isinstance(cid, str):
                    addr_to_entities.setdefault(cid.upper(), []).append(eid)

        # Deduplicate advertisements by address (HA often reports same address via multiple scanners).
        ads = ((snapshot.get("ble") or {}).get("advertisements") or [])
        ble_by_addr: dict[str, dict[str, Any]] = {}
        from .findmy import is_findmy_address as _fm_addr, separated_report as _fm_separated  # noqa: PLC0415
        for a in ads:
            addr = str(a.get("address") or "").upper()
            if not addr:
                continue
            rec = ble_by_addr.get(addr)
            if not rec:
                rec = {
                    "address": addr,
                    "name": a.get("name") or "",
                    "rssi": a.get("rssi"),
                    "last_seen": a.get("last_seen"),
                    "age_s": a.get("age_s"),
                    "sources": {},  # source_name → {"rssi": ..., "age_s": ...}
                    "connectable": a.get("connectable"),
                    # Extra fields for identification hints (mirrors HA advertisement monitor).
                    # Copies: the rows are bluetooth_live's cached records
                    # (get_snapshot's rows share their dicts), and the merge
                    # below wrote every older row's payload INTO the freshest
                    # one — the report read an AirTag's hours-old payload as
                    # its latest (Find My review, 2026-09-27).
                    "manufacturer_data": dict(a.get("manufacturer_data") or {}),
                    "service_data": dict(a.get("service_data") or {}),
                    "service_uuids": list(a.get("service_uuids") or []),
                }
                ble_by_addr[addr] = rec

            # What any radio said about the address, "random" never downgraded
            # (as bluetooth_live keeps it), and ESPresense's id for the device.
            if a.get("address_type") and rec.get("address_type") != "random":
                rec["address_type"] = a["address_type"]
            if a.get("espresense_id") and not rec.get("espresense_id"):
                rec["espresense_id"] = a["espresense_id"]
            if a.get("espresense_random"):
                rec["espresense_random"] = True

            src = a.get("source")
            # Scanners marked lost/disabled don't contribute to per-scanner
            # RSSI maps (excluded from location math; radios list unaffected).
            if src and str(src) not in _excluded_radio_srcs:
                src_key = str(src)
                a_rssi = a.get("rssi")
                a_age = a.get("age_s")
                prev = rec["sources"].get(src_key)
                if prev is None or (a_rssi is not None and (prev.get("rssi") is None or a_rssi > prev["rssi"])):
                    rec["sources"][src_key] = {"rssi": a_rssi, "age_s": a_age}

            # Merge identification hints (keep the richest set we have)
            try:
                # Name: prefer a real name over the MAC address
                ad_name = a.get("name") or ""
                cur_name = rec.get("name") or ""
                if ad_name and ad_name != addr and (not cur_name or cur_name == addr):
                    rec["name"] = ad_name

                md = a.get("manufacturer_data") or {}
                sd = a.get("service_data") or {}
                su = a.get("service_uuids") or []
                # Merge (not replace) so multi-protocol devices keep all data
                # e.g. same MAC broadcasting iBeacon + Eddystone
                if md:
                    rec.setdefault("manufacturer_data", {}).update(md)
                if sd:
                    rec.setdefault("service_data", {}).update(sd)
                if su:
                    existing = rec.setdefault("service_uuids", [])
                    for _u in su:
                        if _u not in existing:
                            existing.append(_u)
                # Connectable: prefer True over None
                ac = a.get("connectable")
                if ac is True or rec.get("connectable") is None:
                    rec["connectable"] = ac
                # A Find My device is away from its owner when ANY report
                # heard within LIVE_S says so — not the merged payload, one
                # arbitrary row's (findmy.separated_report()).
                if _fm_addr(addr) and _fm_separated(md, a.get("age_s")):
                    rec["findmy_separated"] = True
            except Exception:
                _quiet_error("snapshot:adv_object")
                pass

            # Keep the most "useful" RSSI (largest / closest to 0).
            try:
                rssi = a.get("rssi")
                if rssi is not None and (rec.get("rssi") is None or rssi > rec.get("rssi")):
                    rec["rssi"] = rssi
            except Exception:
                _quiet_error("snapshot:adv_rssi")
                pass

            # Keep newest last_seen (ISO8601 string; lexicographic compare works for same-format UTC stamps)
            try:
                ls = a.get("last_seen")
                if ls and (not rec.get("last_seen") or str(ls) > str(rec.get("last_seen"))):
                    rec["last_seen"] = ls
            except Exception:
                _quiet_error("snapshot:adv_last_seen")
                pass

            # Keep minimum age_s (lower == newer)
            try:
                age = a.get("age_s")
                if isinstance(age, (int, float)):
                    if rec.get("age_s") is None or age < rec.get("age_s"):
                        rec["age_s"] = age
            except Exception:
                _quiet_error("snapshot:adv_age")
                pass

        # Count how often each OUI/prefix appears (useful heuristic: repeated prefixes often mean "a bunch of the same device type").
        prefix_counts: dict[str, int] = {}
        for addr in ble_by_addr.keys():
            parts = addr.split(":")
            if len(parts) >= 3:
                pfx = ":".join(parts[:3])
                prefix_counts[pfx] = prefix_counts.get(pfx, 0) + 1

        # --- Private BLE Device / IRK resolution ---
        # Modern phones (iOS 8+, Android 8+) rotate their BLE MAC every ~15 minutes.
        # The only way to identify them stably is via an IRK (Identity Resolving Key)
        # registered in HA's private_ble_device integration or in PadSpan settings.
        # We also parse Apple iBeacon UUIDs from manufacturer_data for Companion App phones.
        canonical_by_addr: dict[str, dict[str, Any]] = {}   # addr → {canonical_id, name, kind}
        ibeacon_groups: dict[str, dict[str, Any]] = {}       # "ibeacon:uuid:major:minor" → merged group
        ibeacon_addrs: set[str] = set()                      # MAC addresses absorbed into an iBeacon group
        # Memory per beacon identity. A pack keeps advertising the same
        # addresses; a rotator abandons each one after using it, so what is
        # still IN USE is what tells them apart. Read here, written once the
        # groups are built, so a mid-loop exception cannot leave a half-updated
        # view that makes the next poll's answer worse.
        #
        # Shape: {uuid_key: {"polls": int, "addrs": {mac: {"age": float,
        #                                                 "durable": bool}}}}
        #
        # This used to be a bare set of "addresses seen in the last 60s", and
        # that is issue #63. A rotator's abandoned address stays inside a 60s
        # staleness window for a dozen polls after it stops advertising, so
        # consecutive windows overlapped almost completely and every rotation
        # read as persistence. The unit tests never caught it because they pass
        # the previous POLL's addresses, which is the honest thing; only the
        # caller was lying.
        #
        # "Durable" is a property of an ADDRESS, not of a poll: an address is
        # durable once its age has been observed to DROP, which means the
        # device advertised on it again. A rotator's address is used once and
        # abandoned, so its age only ever climbs and it can never become
        # durable, at any rotation rate. A real beacon re-advertises whatever
        # its interval, so it becomes durable within a poll or two and STAYS
        # durable while it remains in the window — monotone, so a slow
        # advertiser cannot oscillate in and out of being a separate device.
        # Read and written in _beacons, on the loop.
        # Ingest policy — the single point that decides whether an advertiser
        # becomes an object at all. Rebuilt every poll, like the excluded-
        # scanner set, so a change takes effect on the next snapshot rather
        # than at the next restart. See ingest_policy.py for why this is a
        # module: the cost of a device is its churn RATE, and a site cannot
        # enumerate MACs that change every second.
        try:
            _ingest = IngestPolicy.from_settings(settings)
        except Exception:
            _quiet_error("snapshot:ingest_policy")
            _ingest = IngestPolicy()
        # What the policy hid among this build's adverts: each address, and
        # the key it was hidden under. There are several ways to become an
        # object (a plain device, a merged identity, an entity, a row of the
        # object history), and a masked device must come through none of them.
        _masked_addrs: set[str] = set()
        _masked_keys: set[str] = set()

        def _advert_masked(ident: _IngestIdentity) -> bool:
            """Whether the policy hides the device this address belongs to."""
            if not _ingest.is_masked(ident):
                return False
            _masked_addrs.add(ident.addr)
            _masked_keys.update(k.upper() for k in (ident.key, *ident.also) if k)
            return True

        def _row_masked(row: dict[str, Any]) -> bool:
            """Whether the policy hides an object that is not made from this
            build's adverts: an entity's, or one kept in the object history.
            Asked as the object list shows it (its key, its address); a device
            hidden and counted above, met here again, is not counted twice."""
            if not _ingest.active:
                return False
            _addr = row.get("address")
            _keys = [str(row.get("key") or ""), str(row.get("canonical_id") or "")]
            _uuid = ""
            if row.get("kind") == "ibeacon":
                # Its address field holds its key. One beacon of a pack is
                # also listed under the pack's key; a beacon that has only
                # ever used one address is that address.
                _uuid = str(row.get("ibeacon_uuid") or "")
                _keys.append(f"ibeacon:{_uuid}:{row.get('ibeacon_major')}:{row.get('ibeacon_minor')}")
                _own = row.get("all_addresses")
                _addr = _own[0] if isinstance(_own, list) and len(_own) == 1 else ""
            _addr = _addr.upper() if isinstance(_addr, str) and len(_addr) == 17 and _addr.count(":") == 5 else ""
            # First matching rule wins, for a row as for an advert: an ALLOW
            # on the row's own key holds though its address was masked. Only
            # when no rule names the row itself does its address decide.
            # (Asked the quick way first: the history is thousands of rows,
            # every poll, and a rule names very few of them.)
            if not _ingest.could_match(_addr, _keys, _uuid, str(row.get("name") or "")):
                return _addr in _masked_addrs
            _again = _addr in _masked_addrs or any(k.upper() in _masked_keys for k in _keys if k)
            return _ingest.is_masked(
                _IngestIdentity(addr=_addr, key=_keys[0], uuid=_uuid, name=str(row.get("name") or ""),
                                also=tuple(k for k in _keys[1:] if k)),
                count=not _again)

        _resolver_diag: dict[str, Any] = {"irk_devices": 0, "resolved": 0, "ibeacon_groups": 0, "rpa_count": 0, "crypto_ok": True, "errors": []}

        async def _resolve(hass: HomeAssistant) -> None:
            """On the loop: the resolver's cache is the presence poll's too."""
            from .private_ble_resolver import crypto_available as _crypto_avail
            _resolver_diag["crypto_ok"] = _crypto_avail()
            resolver = await _get_ble_resolver(hass)
            _resolver_diag["irk_devices"] = resolver.device_count
            _resolver_diag["rpa_count"] = resolver.count_rpas(ble_by_addr.keys())
            if resolver.has_devices():
                for addr, rec in ble_by_addr.items():
                    resolved = resolver.resolve_address(addr)
                    if resolved:
                        canonical_by_addr[addr] = resolved
                _resolver_diag["resolved"] = len(canonical_by_addr)

        try:
            yield _resolve
        except Exception as _res_err:
            _resolver_diag["errors"].append(f"resolver: {_res_err}")
            _LOGGER.warning("Private BLE resolver error: %s", _res_err)

        # ── MAC Rotation Bridging ─────────────────────────────────────────
        # When an RPA disappears and a new one appears with matching advertisement
        # characteristics, tentatively link them so the UI can track continuity.
        # Only runs when the user has enabled the mac_rotation_bridging setting.
        def _bridge_inputs(hass: HomeAssistant) -> tuple[dict, Any]:
            """On the loop: the bridge's cache as the last build left it (a
            copy, handed back at the end), and the labels as they are now."""
            dom = hass.data.get(DOMAIN, {})
            labels = dom.get(DATA_OBJECTS)
            return ({k: dict(v) for k, v in (dom.get(_BRIDGE_CACHE) or {}).items()},
                    labels.frozen() if labels is not None else None)

        try:
            if settings.get("mac_rotation_bridging"):
                # {fingerprint_str: {"canonical": canonical_id, "addr": last_addr, "ts": timestamp}}
                _bridge_cache, _obj_store_br = yield _bridge_inputs
                _to_dom[_BRIDGE_CACHE] = _bridge_cache

                import time as _time_mod
                _now_ts = _time_mod.time()
                _BRIDGE_STALE_S = 30  # only bridge if disappeared within last 30s

                # Purge stale entries (older than 30s)
                _stale_keys = [k for k, v in _bridge_cache.items() if _now_ts - v.get("ts", 0) > _BRIDGE_STALE_S]
                for _sk in _stale_keys:
                    del _bridge_cache[_sk]

                def _build_bridge_fingerprint(rec: dict) -> str | None:
                    """Build a fingerprint from advertisement characteristics.

                    None for an advertiser that names its own identity: an
                    iBeacon carries UUID/major/minor, and iBeacon grouping —
                    with the persistence-based pack/rotator split — owns that
                    identity. Bridging those by fingerprint duplicated that
                    machinery with a weaker test and, on a four-pack of CP27s
                    sharing one fingerprint, chained live beacons into one
                    object; and once bridged they were EXCLUDED from iBeacon
                    grouping as "IRK-resolved", so the right identity never
                    got its turn.
                    """
                    manuf = rec.get("manufacturer_data") or {}
                    if manuf and PrivateBLEResolver.parse_ibeacon(manuf):
                        return None  # an iBeacon has an identity; the bridge is for anonymous rotators
                    company_ids = sorted(str(k) for k in manuf.keys()) if manuf else []
                    svc_uuids = sorted(rec.get("service_uuids") or [])
                    connectable = rec.get("connectable")
                    if not company_ids and not svc_uuids:
                        return None  # not enough info to fingerprint
                    # Every Apple device shares company 76: its message type
                    # (0x10 an iPhone's Nearby Info, 0x07 AirPods, ...) keeps
                    # an iPhone from being chained onto AirPods.
                    from .findmy import apple_payload  # noqa: PLC0415
                    _ap = apple_payload(manuf)
                    _atype = f"|apple:{_ap[0]:02x}" if _ap else ""
                    return f"{','.join(company_ids)}|{','.join(svc_uuids)}|{connectable}{_atype}"

                # Update cache with currently-resolved addresses (so when they disappear, we remember)
                for addr, canonical in canonical_by_addr.items():
                    rec = ble_by_addr.get(addr)
                    if rec:
                        fp = _build_bridge_fingerprint(rec)
                        if fp:
                            _bridge_cache[fp] = {
                                "canonical": canonical["canonical_id"],
                                "addr": addr,
                                "ts": _now_ts,
                            }

                # Also seed from identified/labelled rotating devices WITHOUT an
                # IRK (AirTag/SmartTag-class trackers).  These rotate their MAC
                # too but never appear in canonical_by_addr, so without this
                # they could never be bridged.  Canonical id = the labelled MAC
                # itself: the label re-apply pass looks objects up in the
                # ObjectStore by canonical_id, so a bridged rotation keeps its
                # user label.
                for addr, rec in ble_by_addr.items():
                    if addr in canonical_by_addr:
                        continue  # IRK-resolved — seeded above
                    if not _is_rpa_addr(addr):
                        continue  # static MAC — nothing to bridge
                    if not (
                        addr in addr_to_device
                        or addr in addr_to_entities
                        or (_obj_store_br and _obj_store_br.get_label(addr))
                    ):
                        continue  # unidentified — no stable identity to carry over
                    _seed_age = rec.get("age_s")
                    if isinstance(_seed_age, (int, float)) and _seed_age > _BRIDGE_STALE_S:
                        continue  # long silent — outside the bridge window
                    fp = _build_bridge_fingerprint(rec)
                    if not fp:
                        continue
                    _existing = _bridge_cache.get(fp)
                    if _existing and _existing.get("canonical") != addr:
                        continue  # entry belongs to another device or a fired bridge
                    _bridge_cache[fp] = {"canonical": addr, "addr": addr, "ts": _now_ts}

                # Try to bridge unresolved RPAs
                for addr, rec in ble_by_addr.items():
                    if addr in canonical_by_addr:
                        continue  # already resolved
                    if not _is_rpa_addr(addr):
                        continue  # not a rotating address
                    # An address with its own identity (a label, an HA device
                    # or entity) is its own device: bridged, Bob's labelled tag
                    # was shown as "Alice tag" at Bob's location whenever
                    # Alice's tag was quiet for a few seconds.
                    if (addr in addr_to_device or addr in addr_to_entities
                            or (_obj_store_br and _obj_store_br.get_label(addr))):
                        continue
                    fp = _build_bridge_fingerprint(rec)
                    if not fp:
                        continue
                    cached_entry = _bridge_cache.get(fp)
                    if not cached_entry:
                        continue
                    if cached_entry["addr"] == addr:
                        # Same address seen again — refresh ts so the entry
                        # doesn't purge as stale after _BRIDGE_STALE_S while
                        # the device is still advertising.
                        cached_entry["ts"] = _now_ts
                        if cached_entry["canonical"] == addr:
                            continue  # self-seeded entry — no rotation yet
                        # Previously-fired bridge: fall through and re-apply
                        # the canonical mapping (canonical_by_addr is rebuilt
                        # from scratch every snapshot).
                    else:
                        # A bridge is a HAND-OVER: the address it bridges from
                        # must have stopped. Two addresses live at once are two
                        # devices, whatever their fingerprints say — see
                        # beacon_identity.rotation_bridge_allowed.
                        _old_rec = ble_by_addr.get(cached_entry["addr"])
                        _old_age = _old_rec.get("age_s") if _old_rec else None
                        if rotation_bridge_allowed(
                                _old_age if isinstance(_old_age, (int, float)) else None).split:
                            continue
                    # Sources is a dict {source_name: {rssi, age_s}} at this point
                    # Bridge if fingerprint matches (RSSI overlap is best-effort)
                    canonical_by_addr[addr] = {
                        "canonical_id": cached_entry["canonical"],
                        "name": cached_entry["canonical"],
                        "kind": "private_ble",
                        "bridge_match": True,
                    }
                    # Update cache with the new address
                    _bridge_cache[fp] = {
                        "canonical": cached_entry["canonical"],
                        "addr": addr,
                        "ts": _now_ts,
                    }
        except Exception as _bridge_err:
            _quiet_error("snapshot:mac_rotation_bridge")
            _LOGGER.debug("MAC rotation bridging error: %s", _bridge_err)

        # ── Find My tags across address changes (findmy.py) ──────────────
        async def _findmy(hass: HomeAssistant) -> None:
            """On the loop: the Find My bridge and its store are the loop's."""
            if settings.get("mac_rotation_bridging"):
                await _findmy_step(hass, ble_by_addr, canonical_by_addr, addr_to_device, addr_to_entities,
                                   reseed_s=((snapshot.get("ble") or {}).get("diag") or {}).get("reseed_interval_s"))
            elif hass.data.get(DOMAIN, {}).get(_FINDMY) is not None:
                # Off: a hand-over now is one the bridge never sees — the
                # report must not file it as a miss once it is back on.
                hass.data[DOMAIN][_FINDMY].unwatched(time.time())

        try:
            yield _findmy
        except Exception as _fm_err:
            _quiet_error("snapshot:findmy_bridge_step")
            _LOGGER.debug("Find My bridging error: %s", _fm_err)

        # Parse iBeacon from every advertisement; group by stable UUID/major/minor key.
        # This is deliberately OUTSIDE the resolver try/except so iBeacon detection
        # never gets silently skipped if the private BLE resolver has issues.
        # IMPORTANT: MACs that resolve to a private_ble device (via IRK) are NOT
        # absorbed into iBeacon groups — the IRK identity is authoritative.  The
        # iBeacon metadata (UUID/major/minor) is attached to the private_ble object
        # later instead.  This prevents the phone from existing as two separate
        # objects (one iBeacon, one private_ble) and getting "lost" on MAC rotation.
        _ibeacon_meta_for_private: dict[str, dict[str, Any]] = {}  # canonical_id → iBeacon info
        # What each address says it is, worked out here: only the grouping
        # needs the loop (_beacons).
        _ib_parsed = {addr: PrivateBLEResolver.parse_ibeacon(rec.get("manufacturer_data") or {})
                      for addr, rec in ble_by_addr.items()}

        async def _beacons(hass: HomeAssistant) -> tuple[frozenset, dict[str, str]]:
            """On the loop: the shared beacon ids (beacon_identity.SharedBeacons),
            their store and each beacon's last addresses are the loop's. Gives
            back which ids are shared and what moved, as they stand after."""
            shared = await async_shared_beacons(hass)
            _beacon_last_macs: dict = hass.data.get(DOMAIN, {}).get(DATA_BEACON_LAST_MACS) or {}
            _beacon_seen_now: dict = {}
            try:
                _known_type = getattr(get_bluetooth_live(hass), "known_type", lambda _addr: None)
                shared.tick(time.time(), time.monotonic())
                _ib_adverts: list[tuple[str, dict[str, Any], str]] = []      # (address, what it says it is, the id)
                _ib_heard: dict[str, dict[str, Any]] = {}                    # id → {address: what a radio said of it}
                for addr, rec in ble_by_addr.items():
                    ib = _ib_parsed[addr]
                    # A beacon told apart, heard by another of its frames.
                    _other_frame = not ib and shared.ids and addr not in canonical_by_addr
                    if _other_frame:
                        ib = shared.id_of(addr, time.time())
                    if ib:
                        # If this MAC also resolves to a private_ble device, DON'T absorb
                        # it into the iBeacon group — let private_ble grouping handle it.
                        canonical = canonical_by_addr.get(addr)
                        if canonical:
                            cid = canonical["canonical_id"]
                            _ibeacon_meta_for_private[cid] = ib
                            continue
                        uuid_key = f"ibeacon:{ib['uuid']}:{ib['major']}:{ib['minor']}"
                        # Masked BEFORE the group is built, so a device rotating its
                        # address every 1.6 seconds costs nothing rather than being
                        # filtered out later at full price. Marked absorbed too, or
                        # it would simply reappear as a bare MAC object.
                        # One beacon of a pack that shares an id is listed under
                        # the id with its address after it.
                        if _ingest.active and _advert_masked(_IngestIdentity(
                                addr=addr, key=uuid_key, uuid=str(ib.get("uuid") or ""),
                                also=(f"{uuid_key}:{addr}",))):
                            ibeacon_addrs.add(addr)
                            continue
                        ibeacon_addrs.add(addr)
                        _said = rec.get("address_type") or _known_type(addr)
                        if rec.get("age_s") is not None and not _other_frame:     # only what was sent is heard
                            shared.hear(uuid_key, addr, rec["age_s"], _said)
                        _ib_adverts.append((addr, ib, uuid_key))
                        _ib_heard.setdefault(uuid_key, {})[addr] = _said
                await async_tell_apart(hass, shared, _ib_heard)

                def _beacon_group(ib: dict[str, Any], addrs: Any) -> dict[str, Any]:
                    """One beacon, from the adverts of these addresses and no others."""
                    g: dict[str, Any] = {
                        "uuid": ib["uuid"],
                        "major": ib["major"],
                        "minor": ib["minor"],
                        "tx_power": ib.get("tx_power"),  # factory-calibrated TX power from iBeacon payload
                        "addrs": sorted(addrs),
                    }
                    rssi_list = [(r["rssi"], r.get("age_s")) for r in (ble_by_addr[a] for a in addrs)
                                 if r.get("rssi") is not None]
                    if rssi_list:
                        # age_s = freshest reading (lowest age) across all MACs.
                        # rssi  = strongest signal among recent readings (within 60s
                        #         of freshest) so stale rotated-out MACs don't win.
                        ages = [a for _, a in rssi_list if a is not None]
                        min_age = min(ages) if ages else None
                        g["age_s"] = min_age
                        if min_age is not None:
                            cutoff = min_age + 60
                            recent = [r for r, a in rssi_list if a is not None and a <= cutoff]
                            g["rssi"] = max(recent) if recent else max(r for r, _ in rssi_list)
                        else:
                            g["rssi"] = max(r for r, _ in rssi_list)
                    else:
                        g["rssi"] = None; g["age_s"] = None
                    # Deduplicate sources by scanner — prefer freshest reading per
                    # source (consistent with private_ble merge strategy). Stale
                    # strong readings from old MACs shouldn't win over fresh ones.
                    dedup_map: dict[str, dict] = {}
                    for s in ({"source": k, **(v if isinstance(v, dict) else {})}
                              for a in addrs for k, v in (ble_by_addr[a].get("sources") or {}).items()):
                        sk = s.get("source", "")
                        prev = dedup_map.get(sk)
                        if prev is None:
                            dedup_map[sk] = s
                        else:
                            s_age = s.get("age_s")
                            p_age = prev.get("age_s")
                            # Prefer fresher (lower age_s); tie-break on stronger RSSI
                            if s_age is not None and (p_age is None or s_age < p_age):
                                dedup_map[sk] = s
                            elif s_age == p_age:
                                s_rssi = s.get("rssi")
                                if s_rssi is not None and (prev.get("rssi") is None or s_rssi > prev["rssi"]):
                                    dedup_map[sk] = s
                    g["sources"] = sorted(dedup_map.values(), key=lambda x: x.get("source", ""))
                    return g

                # Which object each advert is of: its id's, or its own where several
                # beacons send the id (beacon_identity.SharedBeacons).
                _ib_objects: dict[str, tuple[str, dict[str, Any], list[str]]] = {}    # key → (id, what it says, addresses)
                for addr, ib, uuid_key in _ib_adverts:
                    _ib_objects.setdefault(shared.key_for(uuid_key, addr), (uuid_key, ib, []))[2].append(addr)
                # Finalise each group. Until an id is proven to be shared, split
                # groups where multiple MACs are simultaneously active (separate
                # physical devices sharing factory-default UUID:major:minor, e.g. CP27).
                _split_groups: dict[str, dict] = {}
                for group_key, (uuid_key, ib, _addrs) in _ib_objects.items():
                    g = ibeacon_groups[group_key] = _beacon_group(ib, _addrs)
                    if shared.is_shared(uuid_key):
                        g["_split_from"] = uuid_key
                        _resolver_diag.setdefault("split_reasons", {})[uuid_key[:48]] = \
                            f"shared by {len(shared.ids[uuid_key]['macs'])} beacons: {shared.ids[uuid_key]['why']}"
                        continue

                    # Detect simultaneous MACs → split into per-MAC objects.
                    # If multiple MACs are all recently seen (age < 60s), they are
                    # distinct physical devices, not MAC rotation on a single device.
                    # EXCEPTION: Phones rotate their MAC every ~15 min.  During the
                    # rotation window both old and new MACs are age < 60s.  If ALL
                    # recent MACs are RPAs (Resolvable Private Addresses = rotating),
                    # they almost certainly belong to a single phone — do NOT split.
                    # Recorded for EVERY identity, not only the ones that are
                    # ambiguous today. A beacon showing one address this poll and
                    # three the next is exactly the case the persistence test
                    # exists for, and it can only answer if the quiet poll was
                    # written down too.
                    # (Compared with None: an age of 0.0, heard this instant, read as old.)
                    _recent_all = [
                        a for a in g["addrs"]
                        if ble_by_addr[a].get("age_s") is not None and ble_by_addr[a]["age_s"] < 60
                    ]
                    # Carry each address's durability forward, and set it the
                    # first time the address is seen to have re-advertised.
                    _beacon_seen_now[uuid_key] = _update_address_memory(
                        _beacon_last_macs.get(uuid_key),
                        _recent_all,
                        {a: ble_by_addr.get(a, {}).get("age_s") for a in _recent_all},
                    )
                    if len(g["addrs"]) > 1:
                        recent_macs = _recent_all
                        _heard = _ib_heard[uuid_key]
                        # One beacon wearing many addresses, or many beacons sharing
                        # one identity? The address heuristics below cannot tell
                        # those apart on their own — see beacon_identity.py — so the
                        # decision is made from whether the addresses PERSIST across
                        # polls, and the heuristics are what it falls back to before
                        # there is any history to read.
                        _all_rpa = all(_is_rpa_addr(m) for m in recent_macs) if recent_macs else False
                        _is_default_uuid = str(g.get("uuid") or "").lower() in _DEFAULT_IBEACON_UUIDS
                        _same_oui = len({m[:9] for m in recent_macs}) == 1 if len(recent_macs) > 1 else False
                        # Only DURABLE addresses count as persistence. An identity
                        # never seen before has no memory at all (None -> the
                        # first-sighting heuristics); one seen only briefly has
                        # memory but nothing durable yet, which is indistinguishable
                        # from a rotator until it has been watched a few polls —
                        # `settled` is what stops a real pack being merged for a
                        # second before it splits again.
                        _prev = _beacon_last_macs.get(uuid_key)
                        # A phone's old address was durable and is still in the
                        # last minute's adverts when its new one becomes so: two
                        # "devices" for a minute at every change, a ghost object
                        # each time. Only addresses in use beside each other count.
                        _durable = _durable_addresses(_prev)
                        if _durable and len(_durable & set(recent_macs)) >= PERSIST_SPLIT_MIN:
                            _durable = shared.in_use_together(uuid_key, _durable)
                            if not _durable:
                                from .telemetry import bump as _bump  # noqa: PLC0415
                                _bump(hass, "beacon_address_change_kept_one")
                        # Before there is any history, what the addresses look like
                        # decides, and that says nothing unless two of them keep.
                        _two_keep = two_stay({m: _heard[m] for m in recent_macs})
                        _split_decision = _decide_beacon_split(
                            recent_macs,
                            _durable,
                            all_rpa=_all_rpa or not _two_keep,
                            default_uuid=_is_default_uuid and _two_keep,
                            same_oui=_same_oui and _two_keep,
                            settled=_memory_is_settled(_prev, _SETTLED_POLLS),
                        )
                        _resolver_diag.setdefault("split_reasons", {})[uuid_key[:48]] = _split_decision.reason
                        if _split_decision.split:
                            # Multiple distinct devices — split each MAC into its
                            # own object, but never an address that may be a
                            # phone's for now: it would be another at every change.
                            _own_macs = [m for m in recent_macs
                                         if m in (_durable or ()) or keeps_beside(m, _heard[m], recent_macs)]
                            for mac in _own_macs:
                                _split_groups[f"{uuid_key}:{mac}"] = {**_beacon_group(ib, [mac]), "_split_from": uuid_key}
                            # Also keep the rest (stale MACs, age >= 60s, too) in
                            # the original group, on their own readings: it kept
                            # everyone's.
                            _rest = [a for a in g["addrs"] if a not in _own_macs]
                            if _rest:
                                ibeacon_groups[uuid_key] = _beacon_group(ib, _rest)
                            else:
                                # All MACs split out — remove original group
                                del ibeacon_groups[uuid_key]
                # Merge split groups into main dict
                ibeacon_groups.update(_split_groups)
                _resolver_diag["ibeacon_groups"] = len(ibeacon_groups)
                # Commit this poll's view for the next one to compare against.
                # Only identities seen this poll are carried forward, so a beacon
                # that goes away stops occupying memory and is treated as new when
                # it returns — which is the right answer after an unknown gap.
                if _beacon_seen_now:
                    hass.data.setdefault(DOMAIN, {})[DATA_BEACON_LAST_MACS] = _beacon_seen_now
            except Exception as _ib_err:
                _quiet_error("snapshot:ibeacon")
                _resolver_diag["errors"].append(f"ibeacon: {_ib_err}")
            return frozenset(shared.ids), shared.moved()

        _shared_ids, _moved = yield _beacons

        # (B) BLE advertisement objects (what HA Bluetooth "Advertisement monitor" shows)
        # Group private_ble addresses by canonical_id so rotating MACs merge
        # into ONE object per physical device (like iBeacon merging above).
        # NOTE: _private_groups MUST be initialized before section A because
        # section A references it to link entity objects to private_ble devices.
        _private_groups: dict[str, dict[str, Any]] = {}  # canonical_id → merged info
        # A name following a rotating address: it only reads here, and what it
        # concludes reaches the screen alone (ws_live_snapshot, label_follow.py).
        try:
            yield lambda hass: _label_follow_step(hass, ble_by_addr, canonical_by_addr, ibeacon_addrs,
                                                  addr_to_device, addr_to_entities)
        except Exception as _lf_err:  # noqa: BLE001 — a name that doesn't follow is the old behaviour
            _quiet_error("snapshot:label_follow")
            _LOGGER.debug("Name links: %s", _lf_err)
        # PadSpan's stores from here on, as they stand after those steps.
        _stores: _StoresView = yield _StoresView
        for addr, rec in ble_by_addr.items():
            if addr in ibeacon_addrs:
                continue  # absorbed into a merged iBeacon group (section C)
            # A device with no beacon identity can still be masked — by its own
            # MAC if it is static, or by vendor prefix. Checked here as well as
            # at the iBeacon grouping because these are two separate ways to
            # become an object, and a mask that only covered one of them would
            # look like it had stopped working. This loop builds the merged
            # identities only: the plain objects are made further down (B-cont),
            # from the same addresses, and leave out what was masked here.
            if _ingest.active:
                canonical_for_mask = canonical_by_addr.get(addr) or {}
                if _advert_masked(_IngestIdentity(
                        addr=addr,
                        key=str(canonical_for_mask.get("canonical_id") or ""),
                        name=str(rec.get("name") or ""),
                        # A Find My tag keeps the key of its first address.
                        also=(str(canonical_for_mask.get("key") or ""),))):
                    continue
            canonical = canonical_by_addr.get(addr)
            if canonical:
                cid = canonical["canonical_id"]
                if cid not in _private_groups:
                    _private_groups[cid] = {
                        "canonical": canonical,
                        "addrs": [],
                        "all_sources": {},  # source_name → {"rssi": ..., "age_s": ...}
                        "all_linked": set(),
                        "best_rssi": -999,
                        "best_rec": rec,
                        "best_addr": addr,
                        "freshest_age": None,   # minimum age_s across all rotating MACs
                        "freshest_rec": None,    # record with the freshest observation
                        "device": None,
                        "manufacturer_data": {},
                        "service_data": {},
                        "service_uuids": [],
                    }
                pg = _private_groups[cid]
                # A group is a bridge guess only if none of its addresses
                # resolved for real: a bridged address met first made an IRK
                # phone heard on its own address a guess (unidentified, and
                # dropped from occupancy's people).
                if pg["canonical"].get("bridge_match") and not canonical.get("bridge_match"):
                    pg["canonical"] = canonical
                pg["addrs"].append(addr)
                # Per-source merge: prefer the FRESHEST (lowest age_s) reading
                # per scanner source across all rotating MACs — not the strongest
                # RSSI, which may come from a stale MAC the phone stopped using.
                for src_key, src_info in (rec.get("sources") or {}).items():
                    prev = pg["all_sources"].get(src_key)
                    si = src_info if isinstance(src_info, dict) else {"rssi": None, "age_s": None}
                    if prev is None:
                        pg["all_sources"][src_key] = si
                    else:
                        s_age = si.get("age_s")
                        p_age = prev.get("age_s")
                        # Prefer lower age (fresher); fall back to stronger RSSI if ages equal/missing
                        if s_age is not None and (p_age is None or s_age < p_age):
                            pg["all_sources"][src_key] = si
                        elif s_age == p_age:
                            s_rssi = si.get("rssi")
                            if s_rssi is not None and (prev.get("rssi") is None or s_rssi > prev["rssi"]):
                                pg["all_sources"][src_key] = si
                for e in addr_to_entities.get(addr, []):
                    pg["all_linked"].add(e)
                # Track best RSSI for address/signal display
                rssi = rec.get("rssi")
                if rssi is not None and rssi > pg["best_rssi"]:
                    pg["best_rssi"] = rssi
                    pg["best_rec"] = rec
                    pg["best_addr"] = addr
                # Track freshest record (minimum age_s) for last_seen/age reporting.
                # This is the critical fix: a phone's newest rotating MAC has age≈0
                # even if an older MAC with stronger RSSI has age>>0.
                age = rec.get("age_s")
                if age is not None and (pg["freshest_age"] is None or age < pg["freshest_age"]):
                    pg["freshest_age"] = age
                    pg["freshest_rec"] = rec
                if not pg["device"] and addr in addr_to_device:
                    pg["device"] = addr_to_device[addr]
                # Merge BLE metadata
                pg["manufacturer_data"].update(rec.get("manufacturer_data") or {})
                pg["service_data"].update(rec.get("service_data") or {})
                for u in (rec.get("service_uuids") or []):
                    if u not in pg["service_uuids"]:
                        pg["service_uuids"].append(u)

        objects: list[dict[str, Any]] = []

        # (A) Entity-based objects (bermuda tags, device_trackers, etc.)
        _MAC_RE = __import__("re").compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
        for t in (snapshot.get("tags") or []):
            eid = t.get("entity_id") or ""
            addr = ""
            all_addrs: list[str] = []
            canonical_id = ""
            try:
                ent = ha.entity(eid)
                if ent and ent.device_id:
                    dev = dev_by_id.get(ent.device_id)
                    if dev:
                        # 1) Check device connections for a static BLE MAC
                        for (ctype, cid) in (dev.connections or set()):
                            if str(ctype) == "bluetooth" and isinstance(cid, str):
                                addr = cid.upper()
                                break

                        # 2) Check device identifiers — Bermuda stores MAC as
                        #    ("bermuda", "AA:BB:CC:DD:EE:FF") identifier
                        if not addr:
                            for (domain, ident) in (dev.identifiers or set()):
                                ident_s = str(ident)
                                if _MAC_RE.match(ident_s):
                                    addr = ident_s.upper()
                                    break

                        # 3) Match to private_ble objects by device_id
                        if not addr:
                            for _cid, pg in _private_groups.items():
                                # pg["device"] is an addr_to_device entry: its
                                # id is "device_id" (it read "id", never there)
                                _pg_dev = pg.get("device")
                                if _pg_dev and _pg_dev.get("device_id") == ent.device_id:
                                    canonical_id = _cid
                                    addr = pg["best_addr"].upper() if pg.get("best_addr") else ""
                                    all_addrs = sorted(pg.get("addrs") or [])
                                    break

                        # (A "4) match regular BLE objects by device_id" step
                        # stood here: a walk over every Bluetooth device in
                        # addr_to_device for each tag, comparing a "id" key
                        # those entries do not have ("device_id"). It never
                        # matched — and could add nothing if it did: the map
                        # is built from the same dev.connections step 1 just
                        # read for this device. With Bermuda, tags and devices
                        # both run to the thousands; removed in 0.38.108.)

                # 5) Check entity state attributes for MAC address hints
                #    Bermuda entities often expose mac_address/address in attributes
                if not addr:
                    _st = ha.state(eid)
                    if _st:
                        for _attr_key in ("mac_address", "address", "mac"):
                            _attr_val = (_st.attributes or {}).get(_attr_key)
                            if isinstance(_attr_val, str) and _MAC_RE.match(_attr_val):
                                addr = _attr_val.upper()
                                break
            except Exception:
                _quiet_error("snapshot:entity_address")
                addr = ""

            prefix = ":".join(addr.split(":")[:3]) if addr else ""
            _ent_obj: dict[str, Any] = {
                "key": f"entity:{eid}",
                "kind": "entity",
                "entity_id": eid,
                "name": t.get("name") or eid,
                "state": t.get("state"),
                "room": t.get("room"),
                "missing": bool(t.get("missing")),
                "address": addr or None,
                "prefix": prefix or None,
                "prefix_count": prefix_counts.get(prefix, 0) if prefix else 0,
                "identified": True,
            }
            if canonical_id:
                _ent_obj["canonical_id"] = canonical_id
            if all_addrs:
                _ent_obj["all_addresses"] = all_addrs
            if _row_masked(_ent_obj):
                # A masked device is not listed as its entity either; nor,
                # the entity masked by its own key, as the plain device (B-cont)
                # that would have been folded into it.
                if addr:
                    _masked_addrs.add(addr)
                continue
            objects.append(_ent_obj)

        # (B-cont) Regular (non-rotating, non-iBeacon) BLE advertisement objects
        for addr, rec in ble_by_addr.items():
            if addr in ibeacon_addrs:
                continue  # absorbed into a merged iBeacon group (section C)
            if canonical_by_addr.get(addr):
                continue  # handled by _private_groups (section B2)
            if addr in _masked_addrs:
                continue  # masked by the ingest policy (the loop before section A, or as its entity in A)
            # Skip unresolved RPAs (rotating MACs from phones/watches that
            # aren't resolved by IRK and aren't part of an iBeacon group).
            # These are noise — duplicate entries from the same phone's non-
            # iBeacon advertisements, or from neighbors' devices.  Without
            # IRK they can't be merged and just clutter the device list.
            # EXEMPTION: keep devices that advertise a local name.  Phones'
            # rotating-RPA adverts are anonymous; a named advertiser is almost
            # always real hardware whose public OUI (0x40-0x7F first octet)
            # false-positives in _is_rpa_addr() — e.g. DX-brand 48:87:2D gear.
            if (
                _is_rpa_addr(addr)
                and addr not in addr_to_device
                and addr not in addr_to_entities
                and not str(rec.get("name") or "").strip()
            ):
                continue

            # Regular (non-rotating) BLE object
            parts = addr.split(":")
            prefix = ":".join(parts[:3]) if len(parts) >= 3 else ""
            identified = (addr in addr_to_device) or (addr in addr_to_entities)

            obj: dict[str, Any] = {
                "key": f"ble:{addr}",
                "kind": "ble",
                "address": addr,
                "name": rec.get("name") or addr,
                "rssi": rec.get("rssi"),
                "last_seen": rec.get("last_seen"),
                "age_s": rec.get("age_s"),
                "sources": sorted(
                    [{"source": k, "rssi": v.get("rssi"), "age_s": v.get("age_s")} for k, v in (rec.get("sources") or {}).items()],
                    key=lambda x: x["source"],
                ),
                "manufacturer_data": rec.get("manufacturer_data") or {},
                "service_data": rec.get("service_data") or {},
                "service_uuids": rec.get("service_uuids") or [],
                "connectable": rec.get("connectable"),
                "prefix": prefix or None,
                "prefix_count": prefix_counts.get(prefix, 0),
                "identified": bool(identified),
                "linked_entities": sorted(list(set(addr_to_entities.get(addr, [])))),
                "device": addr_to_device.get(addr),
            }
            if rec.get("address_type"):
                obj["address_type"] = rec["address_type"]
            if rec.get("espresense_id"):
                obj["espresense_id"] = rec["espresense_id"]
            if rec.get("espresense_random"):
                obj["espresense_random"] = True
            objects.append(obj)

        # (B2) Merged private_ble objects — one per canonical_id (phone identity)
        for cid, pg in _private_groups.items():
            canonical = pg["canonical"]
            # Use the freshest record for age/last_seen (not the strongest RSSI record)
            # — a phone's newest rotating MAC has age≈0 but may have weaker RSSI.
            freshest = pg.get("freshest_rec")
            rec = freshest if freshest else pg["best_rec"]
            addr = pg["best_addr"]
            # A Find My tag (findmy.py) is the address the person named and
            # followed it by — every view keys Follow, alerts and pins on
            # o.address — with its live address beside it. Its lingering old
            # addresses hold frozen, often stronger, readings: signal comes
            # from the freshest record, never the strongest (round 8).
            _fm_obj = bool(canonical.get("findmy"))
            _fm_cur = None
            if _fm_obj:
                from .findmy import LIVE_S as _FM_LIVE_S  # noqa: PLC0415
                addr = cid
                # Signal, age and sources from the address the bridge says is
                # current, while it is being heard — a lingering old one holds
                # frozen readings. Not heard: the freshest of the tag's own
                # addresses that is (a tag back on an earlier key before the
                # bridge has confirmed it — round 11).
                _fm_cur = canonical.get("current") or rec.get("address")
                _cur_rec = ble_by_addr.get(_fm_cur)
                if not (_cur_rec and float(_cur_rec.get("age_s") or 0) <= _FM_LIVE_S):
                    _fr = pg.get("freshest_rec")
                    if _fr and float(_fr.get("age_s") if _fr.get("age_s") is not None else 1e9) <= _FM_LIVE_S:
                        _cur_rec, _fm_cur = _fr, _fr.get("address") or _fm_cur
                if _cur_rec:
                    rec = _cur_rec
            parts = addr.split(":")
            prefix = ":".join(parts[:3]) if len(parts) >= 3 else ""
            obj_pb: dict[str, Any] = {
                # STABLE key — survives address rotation. A Find My tag keeps
                # the key it had on its first address (findmy.py).
                "key": canonical.get("key") or cid,
                "kind": "private_ble",
                "address": addr,  # current best (strongest signal) rotating MAC
                "canonical_id": cid,
                "private_ble_name": canonical["name"],
                "all_addresses": sorted(pg["addrs"]),  # all rotating MACs seen this cycle
                "name": canonical.get("name") or rec.get("name") or addr,
                "rssi": rec.get("rssi") if _fm_obj else (pg["best_rssi"] if pg["best_rssi"] > -999 else rec.get("rssi")),
                "last_seen": rec.get("last_seen"),
                "age_s": rec.get("age_s") if _fm_obj else (pg["freshest_age"] if pg["freshest_age"] is not None else rec.get("age_s")),
                "sources": sorted(
                    [{"source": k, "rssi": v.get("rssi"), "age_s": v.get("age_s")}
                     for k, v in ((rec.get("sources") or {}) if _fm_obj else pg["all_sources"]).items()
                     if isinstance(v, dict)],
                    key=lambda x: x["source"],
                ),
                "manufacturer_data": pg["manufacturer_data"],
                "service_data": pg["service_data"],
                "service_uuids": pg["service_uuids"],
                "connectable": rec.get("connectable"),
                "prefix": prefix or None,
                "prefix_count": prefix_counts.get(prefix, 0),
                # Found through a saved key (an IRK the owner gave PadSpan or Home Assistant):
                # the key proves who it is, more surely than a device link by address. A
                # bridge's guess is no identity (below).
                "identified": True,
                "linked_entities": sorted(pg["all_linked"]),
                "device": pg["device"],
            }
            # Mark bridge-matched objects so the UI knows they're probabilistic
            # — and that a guess is not an identity: a device link found under
            # one of its addresses does not make the bridge "identified".
            if canonical.get("bridge_match"):
                obj_pb["bridge_match"] = True
                obj_pb["identified"] = False
            if _fm_obj:
                obj_pb["findmy"] = True
                obj_pb["current_address"] = _fm_cur
            # Attach iBeacon metadata if this private_ble device also broadcasts
            # as an iBeacon (e.g. HA Companion App "Track Phone").
            _ib_meta = _ibeacon_meta_for_private.get(cid)
            if _ib_meta:
                obj_pb["ibeacon_uuid"] = _ib_meta["uuid"]
                obj_pb["ibeacon_major"] = _ib_meta["major"]
                obj_pb["ibeacon_minor"] = _ib_meta["minor"]
                if _ib_meta.get("tx_power") is not None:
                    obj_pb["tx_power"] = _ib_meta["tx_power"]
            objects.append(obj_pb)

        # (C) iBeacon objects — one per UUID/major/minor key, merged from all rotating MACs
        _obj_store_c = _stores.labels
        _was_key = {new: old for old, new in _moved.items()}
        for uuid_key, g in ibeacon_groups.items():
            all_linked: list[str] = sorted({
                e for a in g["addrs"] for e in addr_to_entities.get(a, [])
            })
            identified_ib = any(a in addr_to_device for a in g["addrs"]) or bool(all_linked)
            # Use persisted user label as display name if available (prevents flickering)
            _ib_label = None
            if _obj_store_c:
                _ib_entry = _obj_store_c.get(uuid_key)
                if _ib_entry:
                    _ib_label = _ib_entry.get("label") or None
            # Merge BLE metadata from all underlying MAC addresses so that
            # service_data (e.g. Eddystone), manufacturer_data, and service_uuids
            # are preserved on the merged iBeacon object instead of being lost.
            _ib_ble_name = None
            _ib_manuf: dict[str, Any] = {}
            _ib_svcdata: dict[str, Any] = {}
            _ib_svcuuids: list[str] = []
            _ib_connectable = None
            _ib_device = None
            for _ib_mac in (g.get("addrs") or []):
                _ib_rec = ble_by_addr.get(_ib_mac)
                if not _ib_rec:
                    continue
                _n = _ib_rec.get("name") or ""
                if _n and _n != _ib_mac and not _ib_ble_name:
                    _ib_ble_name = _n
                _ib_manuf.update(_ib_rec.get("manufacturer_data") or {})
                _ib_svcdata.update(_ib_rec.get("service_data") or {})
                for _u in (_ib_rec.get("service_uuids") or []):
                    if _u not in _ib_svcuuids:
                        _ib_svcuuids.append(_u)
                if _ib_rec.get("connectable") is True:
                    _ib_connectable = True
                elif _ib_connectable is None:
                    _ib_connectable = _ib_rec.get("connectable")
                if not _ib_device and _ib_mac in addr_to_device:
                    _ib_device = addr_to_device[_ib_mac]
            # For split groups (multiple physical devices sharing same UUID:major:minor),
            # append the MAC suffix so the user can distinguish them.
            _is_split = "_split_from" in g and bool(own_address(uuid_key))
            _default_name = _ib_ble_name or f"iBeacon {g['uuid'][:8]}"
            if _is_split and g["addrs"]:
                _mac_short = g["addrs"][0][-8:]  # last 8 chars of MAC (XX:XX:XX)
                _default_name = f"{_default_name} ({_mac_short})"
            obj_ib: dict[str, Any] = {
                "key": uuid_key,
                "kind": "ibeacon",
                "address": uuid_key,           # stable key — used by label store & tagging
                "all_addresses": g["addrs"],   # rotating MACs this beacon was seen from
                "name": _ib_label or _default_name,
                "ble_name": _ib_ble_name,      # original BLE broadcast name for display
                "rssi": g.get("rssi"),
                "age_s": g.get("age_s"),
                "sources": g.get("sources") or [],
                "ibeacon_uuid": g["uuid"],
                "ibeacon_major": g["major"],
                "ibeacon_minor": g["minor"],
                "tx_power": g.get("tx_power"),  # factory TX power dBm at 1m (from iBeacon payload)
                "manufacturer_data": _ib_manuf,
                "service_data": _ib_svcdata,
                "service_uuids": _ib_svcuuids,
                "connectable": _ib_connectable,
                "identified": bool(identified_ib) or bool(_ib_label),
                "linked_entities": all_linked,
                "device": _ib_device,
            }
            if _ib_label:
                obj_ib["user_label"] = _ib_label
            if _is_split and g["_split_from"] in _shared_ids:
                obj_ib["ibeacon_shared"] = True
                # The one that got the name the pack had as one object: its
                # sensors were made under that key (entity_identity.alternates_of).
                if uuid_key in _was_key:
                    obj_ib["was_key"] = _was_key[uuid_key]
            objects.append(obj_ib)

        # ── Cross-link MAC ↔ iBeacon ↔ entity for the same physical device ──
        # Build lookup maps so labels/tags propagate across all representations.
        _mac_to_ibeacon_key: dict[str, str] = {}   # MAC → ibeacon:uuid:major:minor
        _ibeacon_to_macs: dict[str, list[str]] = {}  # ibeacon key → [MAC, ...]
        for uuid_key, g in ibeacon_groups.items():
            macs = list(g.get("addrs") or [])
            _ibeacon_to_macs[uuid_key] = macs
            for mac in macs:
                _mac_to_ibeacon_key[mac] = uuid_key

        # Tag entity objects with their iBeacon key if their MAC matches
        for obj in objects:
            if obj.get("kind") == "entity":
                eaddr = (obj.get("address") or "").upper()
                ib_key = _mac_to_ibeacon_key.get(eaddr)
                if ib_key:
                    obj["ibeacon_key"] = ib_key

        # ── Merge duplicate objects that represent the same physical device ──
        # A device can broadcast multiple BLE protocols (iBeacon + Eddystone,
        # iBeacon + regular BLE, etc.) on different MACs. When they share the
        # same HA device_id, merge the secondary into the primary (iBeacon wins).
        try:
            # Index iBeacon objects by device_id and by all their MAC addresses
            _ib_by_devid: dict[str, dict[str, Any]] = {}
            _ib_by_mac: dict[str, dict[str, Any]] = {}
            for obj in objects:
                if obj.get("kind") != "ibeacon":
                    continue
                # obj["device"] is an addr_to_device entry, keyed "device_id"
                # — this read "id", so the device match below never fired.
                dev = obj.get("device")
                # Not one told apart from others with its id: one HA device can
                # hold the addresses of the whole pack from when it was one
                # object. Its address finds it.
                if isinstance(dev, dict) and dev.get("device_id") and not obj.get("ibeacon_shared"):
                    _ib_by_devid[dev["device_id"]] = obj
                for mac in (obj.get("all_addresses") or []):
                    _ib_by_mac[mac.upper()] = obj

            _absorbed_keys: set[str] = set()  # keys of objects merged into an iBeacon
            _merged_by_device = 0             # of those, matched by HA device (opt-in report)
            for obj in objects:
                if obj.get("kind") not in ("ble", "private_ble"):
                    continue
                # Match by HA device_id
                target_ib = None
                dev = obj.get("device")
                if isinstance(dev, dict) and dev.get("device_id"):
                    target_ib = _ib_by_devid.get(dev["device_id"])
                    if target_ib:
                        _merged_by_device += 1
                # Match by MAC address overlap
                if not target_ib:
                    obj_addr = (obj.get("address") or "").upper()
                    if obj_addr:
                        target_ib = _ib_by_mac.get(obj_addr)
                    if not target_ib:
                        for mac in (obj.get("all_addresses") or []):
                            target_ib = _ib_by_mac.get(mac.upper())
                            if target_ib:
                                break
                if not target_ib:
                    continue
                # Merge: fold BLE/private_ble data into the iBeacon object
                _absorbed_keys.add(obj.get("key", ""))
                # Merge metadata (don't overwrite existing non-empty fields)
                for _mf in ("manufacturer_data", "service_data"):
                    src_d = obj.get(_mf) or {}
                    if src_d:
                        target_ib.setdefault(_mf, {}).update(src_d)
                for _u in (obj.get("service_uuids") or []):
                    target_uuids = target_ib.setdefault("service_uuids", [])
                    if _u not in target_uuids:
                        target_uuids.append(_u)
                # Merge MAC addresses
                for _ma in (obj.get("all_addresses") or [obj.get("address")]):
                    if _ma:
                        existing_addrs = list(target_ib.get("all_addresses") or [])
                        if _ma not in existing_addrs:
                            existing_addrs.append(_ma)
                        target_ib["all_addresses"] = sorted(existing_addrs)
                # Merge linked entities
                for _le in (obj.get("linked_entities") or []):
                    existing_le = target_ib.setdefault("linked_entities", [])
                    if _le not in existing_le:
                        existing_le.append(_le)
                # Merge sources
                existing_srcs = target_ib.get("sources") or []
                for _s in (obj.get("sources") or []):
                    sk = _s.get("source") if isinstance(_s, dict) else str(_s)
                    if sk not in {(s.get("source") if isinstance(s, dict) else str(s)) for s in existing_srcs}:
                        existing_srcs.append(_s)
                target_ib["sources"] = existing_srcs
                # Prefer better RSSI
                if obj.get("rssi") is not None:
                    if target_ib.get("rssi") is None or obj["rssi"] > target_ib["rssi"]:
                        target_ib["rssi"] = obj["rssi"]
                        target_ib["age_s"] = obj.get("age_s")
                # Connectable
                if obj.get("connectable") is True:
                    target_ib["connectable"] = True
                # Device info
                if not target_ib.get("device") and obj.get("device"):
                    target_ib["device"] = obj["device"]
                # BLE name
                obj_name = obj.get("name") or ""
                if obj_name and obj_name != obj.get("address") and not target_ib.get("ble_name"):
                    target_ib["ble_name"] = obj_name
                # Mark iBeacon as identified if the absorbed object was
                if obj.get("identified"):
                    target_ib["identified"] = True
                # Track merged protocols
                _merged = target_ib.setdefault("merged_protocols", ["ibeacon"])
                obj_kind = obj.get("kind", "ble")
                if obj_kind not in _merged:
                    _merged.append(obj_kind)

            # Remove absorbed objects from the list
            if _absorbed_keys:
                objects = [o for o in objects if o.get("key", "") not in _absorbed_keys]
            (snapshot.get("raw_counts") or {})["merged_by_device"] = _merged_by_device
        except Exception as _merge_err:
            _quiet_error("snapshot:object_merge")
            _LOGGER.debug("Object merge error: %s", _merge_err)

        # ── Aggressive beacon deduplication (D1–D7) ─────────────────────────
        # A typical home sees 200-700+ BLE addresses, many of which are the same
        # physical device broadcasting under different MACs or protocols.
        # Strategies (in order):
        #   D1: Entity absorbs its raw BLE counterpart (same MAC)
        #   D2: Eddystone-UID namespace grouping (same namespace+instance)
        #   D3: Same BLE broadcast name on random MACs
        #   D4: Identical manufacturer_data fingerprint (excl. Apple continuity)
        #   D5: Apple continuity subtype + same scanner set
        #   D6: Identical service_uuids + same scanner set
        #   D7: Bare random MACs with zero distinguishing data → collapse by scanner set
        # Runs twice: once on current objects, again after cache reintroduction.
        _dedup_absorbed: set[str] = set()

        # all_addresses holds MAC addresses ONLY.  For ibeacon/private_ble
        # objects the "address" field is a key string ("ibeacon:uuid:...")
        # — appending those poisons the list (and the 7-day cache) with
        # pseudo-addresses that later match nothing.
        def _is_mac(s: Any) -> bool:
            return isinstance(s, str) and len(s) == 17 and s.count(":") == 5

        # Helper: merge obj_src into obj_dst (like the iBeacon merge above)
        def _merge_into(dst: dict, src: dict) -> None:
            _merge_group(dst, (src,))

        def _merge_group(dst: dict, srcs: Any) -> None:
            """_merge_into for each of srcs in turn, the addresses gathered once:
            merged one by one, a group of k re-read, re-checked and re-sorted
            the primary's growing list k times (k² work; D5 and D7 groups are
            hundreds next to a street). Nothing reads the list between the
            merges of one group, and sorted at the end it is the same list.

            At most _ALL_ADDR_CAP addresses are kept, the freshest: the lead's
            own, then each member's by how recently it was heard (#91: one
            ESPresense name, "sd:0xfef1", on every passer-by's non-resolvable
            address gathered 7,957 into one device, shipped in every snapshot).
            It is the object history's cap: a phone changing its address every
            15 minutes uses 96 in the day the history keeps, so only a group
            of strangers reaches it."""
            ea = [a for a in dst.setdefault("all_addresses", []) if _is_mac(a)]
            _held = set(ea)
            if _is_mac(dst.get("address")) and dst["address"] not in _held:
                ea.append(dst["address"])
                _held.add(dst["address"])
            _age: dict[str, float] = {}   # a member's address -> its age, for the cap
            for src in srcs:
                _src_age = src.get("age_s") if isinstance(src.get("age_s"), (int, float)) else 1e9
                for _ma in (src.get("all_addresses") or [src.get("address")]):
                    if _is_mac(_ma) and _ma not in _held:
                        ea.append(_ma)
                        _held.add(_ma)
                        _age[_ma] = _src_age
                _merge_fields(dst, src)
            if len(ea) > _ALL_ADDR_CAP:
                # Stable: the lead's addresses (no age here) stay ahead of
                # its members', members heard at the same age in group order.
                ea = sorted(ea, key=lambda a: _age.get(a, -1.0))[:_ALL_ADDR_CAP]
                _merge_counts["addresses_capped"] += 1
            dst["all_addresses"] = sorted(ea)

        def _merge_fields(dst: dict, src: dict) -> None:
            """Everything _merge_into merges but the addresses."""
            for _mf in ("manufacturer_data", "service_data"):
                sd = src.get(_mf) or {}
                if sd:
                    dst.setdefault(_mf, {}).update(sd)
            for _u in (src.get("service_uuids") or []):
                tl = dst.setdefault("service_uuids", [])
                if _u not in tl:
                    tl.append(_u)
            for _le in (src.get("linked_entities") or []):
                el2 = dst.setdefault("linked_entities", [])
                if _le not in el2:
                    el2.append(_le)
            es = dst.setdefault("sources", [])
            es_set = {(s.get("source") if isinstance(s, dict) else str(s)) for s in es}
            for _s in (src.get("sources") or []):
                sk = _s.get("source") if isinstance(_s, dict) else str(_s)
                if sk not in es_set:
                    es.append(_s)
                    es_set.add(sk)
            if src.get("rssi") is not None:
                # Stronger only counts if it isn't older: the primary is the
                # freshest address, and an old strong reading would make a live
                # device read hours old.
                _src_older = (src.get("age_s") is not None and dst.get("age_s") is not None
                              and src["age_s"] > dst["age_s"])
                if dst.get("rssi") is None or (src["rssi"] > dst["rssi"] and not _src_older):
                    dst["rssi"] = src["rssi"]
                    dst["age_s"] = src.get("age_s")
            if src.get("connectable") is True:
                dst["connectable"] = True
            if not dst.get("device") and src.get("device"):
                dst["device"] = src["device"]
            sn = src.get("name") or ""
            if sn and sn != src.get("address") and not dst.get("ble_name"):
                dst["ble_name"] = sn
            if src.get("identified"):
                dst["identified"] = True
            _mp = dst.setdefault("merged_protocols", [dst.get("kind", "ble")])
            sk2 = src.get("kind", "ble")
            if sk2 not in _mp:
                _mp.append(sk2)

        # The merges below that go by a guess (D3-D7): what they may touch, and
        # what they did, for the opt-in report (raw_counts).
        _merge_guard = _stores.guard
        _merge_counts = {"merge_same_name": 0, "merge_same_data": 0, "merge_held": 0,
                         "addresses_capped": 0, "nrpa_kept_apart": 0, "nrpa_dropped": 0,
                         # History rows evicted (counted apart from the list's
                         # nrpa_dropped); and the history's rows on such an
                         # address after this build (someone's only, once the
                         # strangers are gone).
                         "nrpa_history_dropped": 0, "nrpa_in_history": 0,
                         # Addresses ESPresense forgot for it (espresense_mqtt.forget).
                         "nrpa_espresense_pruned": 0}
        # Objects on a non-resolvable private address the merges below left
        # alone, by key, both passes (counted once each).
        _nrpa_apart: set[str] = set()

        def _apart(obj: dict[str, Any]) -> bool:
            """Whether a guessing merge must leave obj out: a non-resolvable
            private address is nobody that can be grouped (#91)."""
            if _non_resolvable_private(obj):
                _nrpa_apart.add(str(obj.get("key") or ""))
                return True
            return False

        def _nrpa_stranger(obj: dict[str, Any]) -> bool:
            """A non-resolvable private address nobody looks after (#91)."""
            return _non_resolvable_private(obj) and not _merge_guard.keeps_listed(obj)

        def _mergeable(group: list) -> list:
            """The group without anything the guard protects, the one to lead first:
            an address still on the air, not a strong old reading (the same-label
            pass below learned this first). Anything heard in the last minute
            counts as equally fresh, then the strongest: exact freshness made a
            row flip each poll between two live addresses, its room with it."""
            free = [o for o in group if not _merge_guard.looks_after(o)]
            _merge_counts["merge_held"] += len(group) - len(free)

            def _rank(o: dict[str, Any]) -> tuple:
                age = o.get("age_s") if o.get("age_s") is not None else 1e9
                return (0 if age <= 60 else age, -(o.get("rssi") if o.get("rssi") is not None else -999),
                        str(o.get("key") or ""))

            free.sort(key=_rank)
            return free

        def _run_dedup(objects: list, absorbed: set) -> list:
            """Run D1-D7 dedup strategies. Mutates absorbed set, returns filtered list."""
            # --- (D1) Entity absorbs its BLE counterpart ─────────────────────
            # Entity objects that share a MAC with a ble/private_ble/ibeacon
            # object → absorb the raw BLE object (entity is the richer representation)
            _ent_macs: dict[str, dict[str, Any]] = {}  # MAC → entity obj
            for obj in objects:
                if obj.get("kind") == "entity" and obj.get("address"):
                    _ent_macs[obj["address"].upper()] = obj
            for obj in objects:
                if obj.get("kind") not in ("ble",):
                    continue
                obj_addr = (obj.get("address") or "").upper()
                ent_obj = _ent_macs.get(obj_addr) if obj_addr else None
                if ent_obj:
                    absorbed.add(obj.get("key", ""))
                    # Copy BLE metadata into the entity object
                    for _mf in ("manufacturer_data", "service_data", "service_uuids",
                                "company_name", "device_type", "service_names"):
                        v = obj.get(_mf)
                        if v and not ent_obj.get(_mf):
                            ent_obj[_mf] = v
                    if obj.get("rssi") is not None and ent_obj.get("rssi") is None:
                        ent_obj["rssi"] = obj["rssi"]
                    if obj.get("sources"):
                        ent_obj.setdefault("sources", [])
                        for _s in obj["sources"]:
                            if _s not in ent_obj["sources"]:
                                ent_obj["sources"].append(_s)

            # --- (D2) Eddystone-UID namespace grouping ───────────────────────
            # Eddystone-UID beacons broadcast service_data under UUID 0xFEAA.
            # Frame type 0x00 = UID frame: 10-byte namespace + 6-byte instance.
            # Group by namespace+instance (like iBeacon UUID/major/minor).
            _eddystone_groups: dict[str, list[dict[str, Any]]] = {}  # "eddy:ns:inst" → [objs]
            for obj in objects:
                if obj.get("key", "") in absorbed:
                    continue
                if obj.get("kind") not in ("ble", "private_ble"):
                    continue
                sd = obj.get("service_data") or {}
                for sdk in ("0000feaa-0000-1000-8000-00805f9b34fb", "feaa", "0xFEAA"):
                    raw = sd.get(sdk)
                    if not raw:
                        continue
                    try:
                        if isinstance(raw, str):
                            payload = bytes(int(x, 16) for x in raw.split())
                        elif isinstance(raw, (bytes, bytearray)):
                            payload = bytes(raw)
                        else:
                            continue
                        if len(payload) >= 18 and payload[0] == 0x00:
                            # UID frame: byte 0 = frame type, byte 1 = tx power,
                            # bytes 2-11 = namespace (10 bytes), bytes 12-17 = instance (6 bytes)
                            ns = payload[2:12].hex()
                            inst = payload[12:18].hex()
                            eddy_key = f"eddy:{ns}:{inst}"
                            _eddystone_groups.setdefault(eddy_key, []).append(obj)
                    except Exception:
                        _quiet_error("snapshot:dedup_payload")
                        pass

            for eddy_key, group in _eddystone_groups.items():
                if len(group) <= 1:
                    continue
                # Keep the one with best RSSI as primary
                group.sort(key=lambda o: o.get("rssi") or -999, reverse=True)
                primary = group[0]
                primary["eddystone_uid"] = eddy_key
                for secondary in group[1:]:
                    absorbed.add(secondary.get("key", ""))
                _merge_group(primary, group[1:])

            # From here on, each object's "throwaway address" answer and its
            # receiver set (D5-D7's scanner key) are worked out once a pass, not
            # once per merge kind (#91: thousands of objects next to a street).
            # D3-D7 never change what the first reads; the second is worked out
            # again for an object a merge has just added receivers to.
            _apart_ids: dict[int, bool] = {}
            _src_keys: dict[int, str] = {}

            def _apart_once(obj: dict[str, Any]) -> bool:
                r = _apart_ids.get(id(obj))
                if r is None:
                    r = _apart_ids[id(obj)] = _apart(obj)
                return r

            def _src_key(obj: dict[str, Any]) -> str:
                k = _src_keys.get(id(obj))
                if k is None:
                    srcs = obj.get("sources") or []
                    k = _src_keys[id(obj)] = ",".join(sorted(str(s) for s in srcs)) if srcs else "_"
                return k

            # --- (D3) Same BLE name merging ──────────────────────────────────
            # Devices with identical non-generic broadcast names and random MACs
            # are very likely the same device with rotating addresses.
            # Generic names (empty, MAC-like, short hex) are excluded.
            _GENERIC_NAME_RE = __import__("re").compile(
                r"^$|^([0-9A-Fa-f]{2}[:\-]){2,}|^[0-9A-Fa-f]{4,}$|^BLE$|^Unknown$"
            )
            _name_groups: dict[str, list[dict[str, Any]]] = {}
            for obj in objects:
                if obj.get("key", "") in absorbed:
                    continue
                if obj.get("kind") not in ("ble",) or _apart_once(obj):
                    continue
                name = (obj.get("name") or "").strip()
                addr = (obj.get("address") or "").upper()
                # Skip if name is generic or IS the MAC address
                if not name or name.upper() == addr or _GENERIC_NAME_RE.match(name):
                    continue
                # Only merge random-address MACs (bit 1 of first octet set = random)
                try:
                    first_octet = int(addr.split(":")[0], 16)
                    is_random = bool(first_octet & 0x02)  # locally administered bit
                except Exception:
                    _quiet_error("snapshot:dedup_name_random")
                    is_random = False
                if not is_random:
                    continue
                _name_groups.setdefault(name, []).append(obj)

            for name, group in _name_groups.items():
                if len(group) <= 1:
                    continue
                # All share the same broadcast name + have random MACs → likely same device
                group = _mergeable(group)
                if len(group) <= 1:
                    continue
                primary = group[0]
                _merge_counts["merge_same_name"] += len(group) - 1
                for secondary in group[1:]:
                    absorbed.add(secondary.get("key", ""))
                _merge_group(primary, group[1:])
                primary.setdefault("merged_protocols", [primary.get("kind", "ble")])
                primary["_dedup_reason"] = f"same_name:{name}"

            # --- (D4) Manufacturer data fingerprint dedup ────────────────────
            # Devices with identical manufacturer_data payloads on different
            # random MACs are the same rotating device.  Only for random MACs.
            # Exclude Apple (76) continuity data which changes frequently.
            _manuf_groups: dict[str, list[dict[str, Any]]] = {}
            for obj in objects:
                if obj.get("key", "") in absorbed:
                    continue
                if obj.get("kind") not in ("ble",) or _apart_once(obj):
                    continue
                md = obj.get("manufacturer_data") or {}
                if not md:
                    continue
                addr = (obj.get("address") or "").upper()
                try:
                    first_octet = int(addr.split(":")[0], 16)
                    is_random = bool(first_octet & 0x02)
                except Exception:
                    _quiet_error("snapshot:dedup_maker_random")
                    is_random = False
                if not is_random:
                    continue
                # Build a fingerprint from manufacturer_data, excluding Apple
                # continuity (company 76) which rotates frequently
                fp_parts = []
                for k, v in sorted(md.items()):
                    if str(k) in ("76", "0x004c", "0x004C"):
                        continue  # skip Apple continuity — too variable
                    fp_parts.append(f"{k}={v}")
                if not fp_parts:
                    continue
                fp = "|".join(fp_parts)
                _manuf_groups.setdefault(fp, []).append(obj)

            for fp, group in _manuf_groups.items():
                if len(group) <= 1:
                    continue
                group = _mergeable(group)
                if len(group) <= 1:
                    continue
                primary = group[0]
                _merge_counts["merge_same_data"] += len(group) - 1
                for secondary in group[1:]:
                    absorbed.add(secondary.get("key", ""))
                _merge_group(primary, group[1:])
                primary["_dedup_reason"] = "same_manuf_data"

            # --- (D5) Apple continuity dedup ─────────────────────────────────
            # Apple devices rotate MACs but broadcast company 76 with a
            # consistent subtype byte (byte 0 after company ID).  Devices
            # from the same scanners with the same subtype are grouped.
            _apple_groups: dict[str, list[dict[str, Any]]] = {}
            for obj in objects:
                if obj.get("key", "") in absorbed:
                    continue
                if obj.get("kind") not in ("ble",) or _apart_once(obj):
                    continue
                md = obj.get("manufacturer_data") or {}
                apple_raw = None
                for k in ("76", "0x004c", "0x004C"):
                    if k in md:
                        apple_raw = md[k]
                        break
                if not apple_raw:
                    continue
                addr = (obj.get("address") or "").upper()
                try:
                    first_octet = int(addr.split(":")[0], 16)
                    is_random = bool(first_octet & 0x02)
                except Exception:
                    _quiet_error("snapshot:dedup_apple_random")
                    is_random = False
                if not is_random:
                    continue
                # Parse subtype from Apple continuity data
                try:
                    if isinstance(apple_raw, str):
                        raw_bytes = [int(x, 16) for x in apple_raw.split()]
                    elif isinstance(apple_raw, (bytes, bytearray)):
                        raw_bytes = list(apple_raw)
                    else:
                        continue
                    if len(raw_bytes) < 2:
                        continue
                    subtype = raw_bytes[0]
                    data_len = raw_bytes[1]
                except Exception:
                    _quiet_error("snapshot:dedup_apple_subtype")
                    continue
                # Skip iBeacon subtype (already handled)
                if subtype == 0x02 and data_len == 0x15:
                    continue
                # Group by subtype + data length + scanner set
                src_key = _src_key(obj)
                apple_key = f"apple:{subtype:02x}:{data_len:02x}:{src_key}"
                _apple_groups.setdefault(apple_key, []).append(obj)

            for apple_key, group in _apple_groups.items():
                if len(group) <= 1:
                    continue
                # Same Apple subtype + same scanners → likely same device rotating MACs
                group = _mergeable(group)
                if len(group) <= 1:
                    continue
                primary = group[0]
                for secondary in group[1:]:
                    absorbed.add(secondary.get("key", ""))
                _merge_group(primary, group[1:])
                _src_keys.pop(id(primary), None)     # its receivers grew
                primary["_dedup_reason"] = f"apple_continuity:{apple_key}"

            # --- (D6) Identical service_uuids + same scanners dedup ──────────
            # Random-MAC devices advertising identical service_uuids from the
            # same set of scanners are very likely the same rotating device.
            _svcuuid_groups: dict[str, list[dict[str, Any]]] = {}
            for obj in objects:
                if obj.get("key", "") in absorbed:
                    continue
                if obj.get("kind") not in ("ble",) or _apart_once(obj):
                    continue
                su = obj.get("service_uuids") or []
                if not su:
                    continue
                addr = (obj.get("address") or "").upper()
                try:
                    first_octet = int(addr.split(":")[0], 16)
                    is_random = bool(first_octet & 0x02)
                except Exception:
                    _quiet_error("snapshot:dedup_uuid_random")
                    is_random = False
                if not is_random:
                    continue
                name = (obj.get("name") or "").strip()
                # Only group unnamed or generic-named devices
                if name and name.upper() != addr and not _GENERIC_NAME_RE.match(name):
                    continue  # named devices already handled by D3
                src_key = _src_key(obj)
                uuid_key = "+".join(sorted(su)) + "@" + src_key
                _svcuuid_groups.setdefault(uuid_key, []).append(obj)

            for uuid_key, group in _svcuuid_groups.items():
                if len(group) <= 1:
                    continue
                group = _mergeable(group)
                if len(group) <= 1:
                    continue
                primary = group[0]
                for secondary in group[1:]:
                    absorbed.add(secondary.get("key", ""))
                _merge_group(primary, group[1:])
                _src_keys.pop(id(primary), None)     # its receivers grew
                primary["_dedup_reason"] = "same_svc_uuids_scanners"

            # --- (D7) Bare random MACs with no data ──────────────────────────
            # Random-address devices with no name, no manufacturer_data, no
            # service_data, no service_uuids → group by scanner set.
            # These are typically the same device rotating its address.
            _bare_groups: dict[str, list[dict[str, Any]]] = {}
            for obj in objects:
                if obj.get("key", "") in absorbed:
                    continue
                if obj.get("kind") not in ("ble",) or _apart_once(obj):
                    continue
                addr = (obj.get("address") or "").upper()
                try:
                    first_octet = int(addr.split(":")[0], 16)
                    is_random = bool(first_octet & 0x02)
                except Exception:
                    _quiet_error("snapshot:dedup_ble_random")
                    is_random = False
                if not is_random:
                    continue
                name = (obj.get("name") or "").strip()
                if name and name.upper() != addr:
                    continue  # has a real name
                md = obj.get("manufacturer_data") or {}
                sd = obj.get("service_data") or {}
                su = obj.get("service_uuids") or []
                if md or sd or su:
                    continue  # has some distinguishing data
                _bare_groups.setdefault(_src_key(obj), []).append(obj)

            for src_key, group in _bare_groups.items():
                if len(group) <= 1:
                    continue
                # Group all bare random-MAC devices per scanner set into one
                group = _mergeable(group)
                if len(group) <= 1:
                    continue
                primary = group[0]
                primary["name"] = f"Unknown BLE ({len(group)} rotations)"
                for secondary in group[1:]:
                    absorbed.add(secondary.get("key", ""))
                _merge_group(primary, group[1:])
                primary["_dedup_reason"] = "bare_random_mac"

            # Remove all absorbed objects
            if absorbed:
                _pre = len(objects)
                objects = [o for o in objects if o.get("key", "") not in absorbed]
                _LOGGER.debug(
                    "Aggressive dedup: %d → %d objects (-%d)",
                    _pre, len(objects), _pre - len(objects),
                )
            return objects

        try:
            objects = _run_dedup(objects, _dedup_absorbed)
        except Exception as _dedup_err:
            _quiet_error("snapshot:dedup")
            _LOGGER.debug("Aggressive dedup error: %s", _dedup_err)

        # Attach user labels — DeviceRegistry is the primary source (resolved later
        # in the DeviceRegistry enrichment block). ObjectStore is a thin fallback for
        # any labels not yet migrated to DeviceRegistry.
        try:
            obj_store = _stores.labels
            if obj_store:
                for obj in objects:
                    if obj.get("user_label"):
                        continue  # already labeled
                    kind = obj.get("kind", "")
                    addr = obj.get("address", "") or ""
                    lookup_key = obj.get("canonical_id") or obj.get("key") or addr
                    if not lookup_key:
                        continue
                    entry = obj_store.get(lookup_key)
                    if not entry and lookup_key != addr:
                        entry = obj_store.get(addr)
                    if entry:
                        label = entry.get("label", "")
                        if label:
                            obj["user_label"] = label
                            if kind in ("ble", "ibeacon", "private_ble"):
                                obj["identified"] = True
        except Exception:
            _quiet_error("snapshot:object_labels")
            pass

        # A non-resolvable private address is listed while it is on the air
        # and gone once it has not been heard for _NRPA_LISTED_S: by then the
        # device that made it up has a new one, and nothing can find it again
        # (#91: 25 a minute next to a street, each kept the whole BLE timeout).
        # Anything someone looks after stays, as any device does.
        # ESPresense forgets them too: it keeps an address the whole 4 hours,
        # and each build made every one an object again only to drop it here
        # (#91: 24,000 next to a street, a second's work a build for ~1,300).
        # Only once it can be told whose they are (every store MergeGuard
        # reads, and the name links, loaded); a store that never loads keeps
        # them all the 4 hours, as before, the snapshot's cap bounding a
        # build's share.
        try:
            _nrpa_gone: list[str] = []
            _nrpa_kept: list = []
            _judged: set[str] = set()
            for o in objects:
                _judged.add(str(o.get("address") or ""))
                if (_non_resolvable_private(o) and isinstance(o.get("age_s"), (int, float))
                        and o["age_s"] > _NRPA_LISTED_S and _nrpa_stranger(o)):
                    _nrpa_gone.append(str(o.get("address") or ""))
                else:
                    _nrpa_kept.append(o)
            objects = _nrpa_kept
            _merge_counts["nrpa_dropped"] += len(_nrpa_gone)
            if _stores.espresense and _merge_guard.ready and _stores.links_on:
                # The ones the snapshot's cap kept out of this build, judged by
                # the same rule, so a street busier than the cap still drains.
                # ESPresense's cache is the loop's: asked, and told, there.
                for _qa in (yield lambda hass: hass.data[DOMAIN][DATA_ESPRESENSE_MQTT].quiet_random(_NRPA_LISTED_S)):
                    if _qa in _judged:
                        continue
                    if _nrpa_stranger({"kind": "ble", "key": f"ble:{_qa}", "address": _qa,
                                       "espresense_random": True,
                                       "identified": _qa in addr_to_device or _qa in addr_to_entities,
                                       "device": addr_to_device.get(_qa),
                                       "linked_entities": addr_to_entities.get(_qa) or []}):
                        _nrpa_gone.append(_qa)
                if _nrpa_gone:
                    _merge_counts["nrpa_espresense_pruned"] += (
                        yield lambda hass: hass.data[DOMAIN][DATA_ESPRESENSE_MQTT].forget(_nrpa_gone, _NRPA_LISTED_S))
        except Exception:
            _quiet_error("snapshot:nrpa_listed")

        # BLE enrichment: decode company names, device types, service names
        for obj in objects:
            if obj.get("kind") in ("ble", "private_ble", "ibeacon"):
                try:
                    _enrich_ble_object(obj)
                except Exception:
                    _quiet_error("snapshot:enrich_object")
                    pass

        # ── Persistent object history (rolling, disk-backed) ───────────────
        # WHY: Objects disappear from BLE when out of range or MAC rotates.
        # Without history, they'd vanish from the UI.  This cache preserves
        # every object with all metadata so they reappear with correct labels.
        # Tagged/identified objects NEVER expire, whatever this TTL says.
        # The cache is loaded from disk on first access and saved every 15s.
        #
        # The TTL only governs objects that were never identified — in a busy
        # BLE environment that is passing phones and neighbours' devices, one
        # new object per MAC rotation.  It used to be a hard-coded 7 days,
        # which accumulated ~16.4k objects (only ~50 seen in the last five
        # minutes).  Since the whole cache ships in every live_snapshot, and
        # the panel polls that every 5s, a week of strangers' phones meant a
        # 19.5MB / 2-7s poll on a 5s interval — polls overlapping and backing
        # up.  Now user-selectable (Settings -> Object History): 1 day keeps it
        # at ~2.8k objects / 3.8MB / sub-second, 14 days is the pack-rat end.
        import time as _time
        _HISTORY_TTL = _stores.history_ttl_s
        _SAVE_INTERVAL = 15         # save to disk at most every 15 s
        _now_ts = _time.time()      # real wall-clock time (survives restarts)

        # The history and what builds keep beside it, taken on the loop: the
        # build's own copies from here (_dom stands for hass.data[DOMAIN]),
        # handed over at its end.
        _taken = yield _take_history
        _dom = _taken.dom
        _cache: dict[str, dict[str, Any]] = _taken.rows

        # First access: load from disk
        if _taken.live is None:
            try:
                _reenrich_history(_cache)       # the rows are nobody else's yet
            except Exception as _re_err:  # noqa: BLE001 - old names until heard again, nothing worse
                _quiet_error("snapshot:reenrich_history_job")
                _LOGGER.debug("Object history names not refreshed: %s", _re_err)
            _dom["_obj_hist_last_save"] = _now_ts
            _LOGGER.debug("Object history loaded from disk: %d entries", len(_cache))
        # What the build changes is told from this at its end.
        _rows_were = dict(_cache)

        def _own_row(key: str, row: dict[str, Any]) -> dict[str, Any]:
            """A row to change in place: its own copy first, as the history's
            own row (shared with the copy taken) is read on the loop meanwhile."""
            if row is _rows_were.get(key):
                row = _cache[key] = dict(row)
            return row

        # Fields to merge (never overwrite good data with empty values)
        _MERGE_FIELDS = (
            "company_name", "maker_source", "service_owner", "address_type", "espresense_id",
            "espresense_random", "broadcast_name", "device_type", "service_names", "service_uuid_map",
            "name", "private_ble_name", "ibeacon_uuid", "ibeacon_major",
            "ibeacon_minor", "tx_power", "manufacturer_data", "service_data",
            "service_uuids", "all_addresses", "linked_entities", "device",
            "prefix", "prefix_count",
        )

        # Index current objects by key for fast lookup
        _current_keys: set[str] = set()
        for obj in objects:
            key = obj.get("key") or ""
            if not key:
                continue
            _current_keys.add(key)
            # Not a non-resolvable private address nobody looks after (#91):
            # kept, it would come back as a device for a whole day.
            if _nrpa_stranger(obj):
                if _cache.pop(key, None) is not None:
                    _merge_counts["nrpa_history_dropped"] += 1
                continue

            # The name it broadcast outlives the advert that carried it, so a
            # device doesn't fall back from its name to its maker between
            # adverts. `name` itself is left alone: the same-name merge reads it.
            prev = _cache.get(key)
            _bn = _broadcast_name(obj) or (_broadcast_name(prev) if prev else "")
            if _bn:
                obj["broadcast_name"] = _bn

            # Merge: keep previously-discovered metadata if current is empty
            if prev:
                for fld in _MERGE_FIELDS:
                    cur_val = obj.get(fld)
                    prev_val = prev.get(fld)
                    if not cur_val and prev_val:
                        obj[fld] = _own(prev_val)
                # Preserve first_seen from history
                obj["_first_seen"] = prev.get("_first_seen") or _now_ts
                # Merge all_addresses (accumulate over time).  Current-cycle
                # addresses go first so the retained head is the freshest.
                # Not a Find My tag's: its addresses are exactly the ones the
                # bridge gives it (an unlinked one must not come back — round 10).
                if prev.get("all_addresses") and obj.get("all_addresses") and not obj.get("findmy"):
                    obj["all_addresses"] = _capped_mac_history(
                        list(obj["all_addresses"]) + list(prev["all_addresses"])
                    )
            else:
                obj["_first_seen"] = _now_ts

            # Split iBeacon objects own exactly ONE MAC — the one in their key.
            # Never union sibling MACs from merged-era cache entries; the cache
            # rewrite below then self-heals old entries that claimed the pack.
            _own_mac = own_address(obj.get("key"))
            if _own_mac:
                obj["all_addresses"] = [_own_mac]

            # Update cache entry
            obj["_last_seen_ts"] = _now_ts
            obj["_cache_age_s"] = obj.get("age_s") or 0
            _cache[key] = dict(obj)  # snapshot copy

        # Whether a row of the history has a label, looked for where the list
        # looks: the object store under every id the list tries, then the
        # device registry, which the list reads after the row is stored (so
        # a device labelled only there has no flag in its row at all). An
        # entity's row is asked under its own key alone, as before: a row
        # here is one Home Assistant no longer lists, and its device's label
        # must not keep it for good.
        _hist_dev_reg = _stores.registry

        def _row_has_label(row: dict[str, Any]) -> bool:
            if row.get("kind") == "entity":
                return bool(obj_store) and any(
                    (obj_store.get(str(k)) or {}).get("label")
                    for k in (row.get("canonical_id"), row.get("key")) if k)
            if obj_store and _object_store_label(obj_store, row):
                return True
            if _hist_dev_reg:
                _pid = _registry_id(_hist_dev_reg, row)
                return bool(_pid and _hist_dev_reg.get_label(_pid))
            return False

        # Count cap (low_memory.py): next to a busy street a day of strangers
        # is tens of thousands of entries (one install: 80,000), all held in
        # memory, saved every 15 s and replayed into every build. Past the
        # cap the unidentified entries heard longest ago go first; someone's
        # object, and anything heard this cycle, never does.
        # Throwaway addresses nobody looks after leave first (#91), so they never
        # push someone's rows out. Only once it can be told whose they are:
        # every store MergeGuard reads, and the name links, loaded. The first
        # such build is the backlog an earlier version saved: counted once,
        # and saved at once.
        try:
            _nrpa_ready = _merge_guard.ready and _stores.links_on
            _nrpa_out, _nrpa_left, _ = evict_nrpa_strangers(  # a bad row is noted where it fails
                _cache, _nrpa_stranger if _nrpa_ready else (lambda _row: False), _dom.setdefault(_NRPA_MEMO, {}))
            _merge_counts["nrpa_in_history"] = _nrpa_left
            if _nrpa_ready and not _dom.get(_NRPA_PURGE_DONE):
                _dom[_NRPA_PURGE_DONE] = True
                if _nrpa_out:
                    _dom[_NRPA_PURGED] = _nrpa_out
                    _dom["_obj_hist_last_save"] = 0
                    _bump("nrpa_history_purged", _nrpa_out)
            elif _nrpa_out:
                _merge_counts["nrpa_history_dropped"] += _nrpa_out
        except Exception:
            _quiet_error("snapshot:nrpa_history_evict")

        cap_object_history(_cache, _stores.history_max, _current_keys,
                           keep=lambda row: _row_has_label(row) or looked_after(row, _merge_guard.listed))

        # A big crowd (#91, HOLD_STRANGERS_OVER): a stranger not heard for
        # _AROUND_NOW_S stays in the history but out of this update, whether
        # this build heard it (a receiver's cache keeps an address up to 4 h)
        # or the history brings it back. Only once it can be told whose a row
        # is (MergeGuard's stores and the name links loaded); never anything
        # someone looks after, a name link's address, or an entity. On past
        # HOLD_STRANGERS_OVER, off below HOLD_STRANGERS_UNDER (_hold_next).
        _hold = False
        try:
            if _merge_guard.ready and _stores.links_on:
                _hold = _dom[_HOLD_ON] = _hold_next(bool(_dom.get(_HOLD_ON)), _history_strangers(_cache))
        except Exception:
            _quiet_error("snapshot:held_count")
        # The rows left out of this update (key -> the row's time), each
        # still in the list's merges as before (_held_state takes them out
        # after); those of them no merge can take, not replayed at all.
        _held: dict[str, float] = {}
        _held_plain: list[str] = []
        # Every key the list had before, in its order (current, then the
        # history's): held_adverts links an advert as the list did.
        _held_order: list[str] = []
        # Listed strangers within 2 minutes of being held: the row's time, for
        # the panel to watch them (views/held_objects.js).
        _held_band: dict[str, float] = {}

        def _hold_back(row: dict[str, Any], key: str, age: Any, seen_ts: Any) -> bool:
            """Whether this row of a stranger is left out of the update (noted in
            _held); one listed but about to be is noted in _held_band."""
            if not isinstance(age, (int, float)) or age <= _AROUND_NOW_S - 120.0:
                return False
            if row.get("kind") not in _HOLD_KINDS or _merge_guard.keeps_listed(row):
                return False
            ts = seen_ts if isinstance(seen_ts, (int, float)) else _now_ts
            if age <= _AROUND_NOW_S:
                _held_band[key] = ts
                return False
            _held[key] = ts
            return True

        _merge_memo: dict[str, tuple[dict, bool]] = {}
        _held_ent: set[str] = set()
        if _hold:
            try:
                _held_order = [str(o.get("key") or "") for o in objects]
                for o in objects:
                    if (o.get("key") or "") in _cache:
                        _hold_back(o, o["key"], o.get("age_s"), _cache[o["key"]].get("_last_seen_ts"))
                # Every entity's address, the history's too: D1's (_could_merge).
                _held_ent = {str(r["address"]).upper() for rows in (objects, _cache.values()) for r in rows
                             if r.get("kind") == "entity" and r.get("address")}
            except Exception:
                _quiet_error("snapshot:held_heard")
                _hold = False           # this build lists them all, as below the count
                _held.clear()
                _held_band.clear()
        _merge_memo_was = _dom.get(_MERGE_MEMO) or {}
        _nrpa_memo = _dom.get(_NRPA_MEMO) or {}

        # Merge cached objects not seen this cycle back into the list
        # Skip keys absorbed by deduplication — they are ghosts of merged objects
        _cached_added = 0
        _bermuda_purged = 0
        for key, cached_obj in list(_cache.items()):
            if key in _current_keys:
                continue  # already in this cycle's list
            if key in _dedup_absorbed:
                del _cache[key]  # purge absorbed ghost from cache
                continue
            # When bermuda_ignore is on, purge cached entity objects from Bermuda
            # so they don't keep resurrecting after being filtered out
            if _bermuda_ignore and _all_bermuda_entry_ids and cached_obj.get("kind") == "entity":
                _cached_eid = cached_obj.get("entity_id") or ""
                if _cached_eid:
                    try:
                        _cached_ent = ha.entity(_cached_eid)
                        if _cached_ent and _cached_ent.config_entry_id in _all_bermuda_entry_ids:
                            del _cache[key]
                            continue
                    except Exception:
                        _quiet_error("snapshot:cache_bermuda_drop")
                        pass
            # A plain object whose address now belongs to a merged identity
            # (an IRK phone, a bridged rotation, a Find My tag's next address
            # seen on its own before the link landed) is a ghost of it: it
            # would claim that live address in every view (round 10).
            # Only an authoritative claim (an IRK, a Find My tag's own
            # bridge) — never the fingerprint bridge's per-poll guess — and a
            # named device's history is never deleted, only held back while
            # its address is claimed (round 11).
            _claim = (canonical_by_addr.get(str(cached_obj.get("address") or "").upper())
                      if cached_obj.get("kind") == "ble" else None)
            if _claim and (_claim.get("findmy") or not _claim.get("bridge_match")):
                if cached_obj.get("identified") or cached_obj.get("user_label") or _row_has_label(cached_obj):
                    continue
                del _cache[key]
                continue
            stale_s = _now_ts - (cached_obj.get("_last_seen_ts") or _now_ts)
            # A bridge is a per-poll INFERENCE ("this new address is probably
            # that phone"), not an identity. It must never be immortalised:
            # a CP27 beacon that was once wrongly bridged sat in this cache
            # for 20 hours as "Private BLE: 1 device tracked", identified by
            # PadSpan's own device link, resurrected every poll. A cached
            # bridge expires like any unidentified object — and if its
            # address is on the air right now under a real identity (an
            # iBeacon group owns it), it is a ghost of a superseded guess and
            # goes at once.
            if cached_obj.get("bridge_match"):
                _ghost_addr = str(cached_obj.get("address") or key).upper()
                if _ghost_addr in ibeacon_addrs or _ghost_addr in ble_by_addr:
                    del _cache[key]
                    continue
                if stale_s > _HISTORY_TTL:
                    del _cache[key]
                    continue
                cached_obj = _own_row(key, cached_obj)
                cached_obj.pop("identified", None)
            is_identified = cached_obj.get("identified") or cached_obj.get("user_label")
            # Verify label still exists — if deleted from obj_store, clear the
            # cached flags so the ghost can expire normally instead of lingering
            # forever as a phantom identified object.
            _labelled = None            # asked at most once for a row
            if is_identified and obj_store and stale_s > 60:
                _labelled = _row_has_label(cached_obj)
                if not _labelled:
                    cached_obj = _own_row(key, cached_obj)
                    cached_obj.pop("identified", None)
                    cached_obj.pop("user_label", None)
                    is_identified = False
            # Tagged/identified objects never expire from history
            # ... nor one someone looks after (followed, pinned, an alert, a
            # name link's address or open question: merge_guard.looked_after),
            # nor one with a label its row does not show (asked only now, for
            # a row about to go). An entity's row by its label alone, as
            # _row_has_label says.
            if (not is_identified and stale_s > _HISTORY_TTL
                    and (cached_obj.get("kind") == "entity" or not looked_after(cached_obj, _merge_guard.listed))):
                if _labelled is None:
                    _labelled = _row_has_label(cached_obj)
                if not _labelled:
                    del _cache[key]
                    continue
            # 0.38.105 made a Bermuda device's Floor, Area Last Seen and each
            # "Distance to" sensor objects of their own. The selection never
            # makes them now; replayed, they sat frozen in their old rooms
            # (an entity is never away), a labelled copy for good. Dropped by
            # the selection's own rule, and saved with the history.
            if _all_bermuda_entry_ids and cached_obj.get("kind") == "entity":
                _cached_eid = cached_obj.get("entity_id") or ""
                if _cached_eid:
                    try:
                        _cached_ent = ha.entity(_cached_eid)
                        if (_cached_ent and _cached_ent.device_id
                                and _cached_ent.config_entry_id in _all_bermuda_entry_ids):
                            _cached_st = ha.state(_cached_eid)
                            if _bermuda_never_an_object(
                                    _cached_eid, (_cached_st.attributes or {}) if _cached_st else {},
                                    _cached_ent.device_id):
                                del _cache[key]
                                _bermuda_purged += 1
                                continue
                    except Exception:
                        _quiet_error("snapshot:cache_bermuda_state")
                        pass
            # Heal pre-cap poisoned address histories in place: cache entries
            # persisted before _ALL_ADDR_CAP existed can carry tens of
            # thousands of addresses, and resurrection shipped them uncapped —
            # re-bloating the snapshot the cap was added to shrink.
            _aa = cached_obj.get("all_addresses")
            if isinstance(_aa, list) and len(_aa) > _ALL_ADDR_CAP:
                cached_obj = _own_row(key, cached_obj)
                cached_obj["all_addresses"] = _capped_mac_history(_aa)
            # A masked device is not listed from the history either. Its row
            # is kept as any unheard device's is (a mask is never a delete),
            # so it is back with its history once the rule is gone.
            if _row_masked(cached_obj):
                continue
            # The pack as it was listed before its beacons were told apart is
            # no device any more. The row is held back, like a claimed one above.
            if key in _shared_ids or key in _moved:
                continue
            # A big crowd's old stranger: in the history, out of this update,
            # in the merges as before when one could take it (_held_state).
            if _hold:
                _held_order.append(key)
                try:
                    _back = _hold_back(cached_obj, key, (cached_obj.get("_cache_age_s") or 0) + stale_s,
                                       cached_obj.get("_last_seen_ts"))
                    _plain = _back and not _could_merge(cached_obj, _held_ent, _merge_memo_was, _merge_memo,
                                                        _nrpa_memo)
                except Exception:       # listed, as below the count
                    _quiet_error("snapshot:held_row")
                    _held.pop(key, None)
                    _plain = False
                if _plain:
                    _held_plain.append(key)
                    _cached_added += 1
                    continue
            # Bring it back — compute age_s = original age + time since last seen
            objects.append(_replayed(cached_obj, stale_s))
            _cached_added += 1
        if _bermuda_purged:
            # The opt-in report (#152): once after an upgrade from 0.38.105, then none.
            _bump("bermuda_history_purged", _bermuda_purged)

        # Second dedup pass: catch cached objects that were reintroduced
        if _cached_added > 0:
            try:
                objects = _run_dedup(objects, _dedup_absorbed)
            except Exception as _dedup2_err:
                _quiet_error("snapshot:dedup_after_cache")
                _LOGGER.debug("Post-cache dedup error: %s", _dedup2_err)

        # Re-apply user labels to any cached objects that were merged back
        # without labels (e.g. labelled via companion_follow after initial cache)
        try:
            _obj_store2 = _stores.labels
            if _obj_store2:
                for obj in objects:
                    if obj.get("user_label"):
                        continue  # already labelled
                    kind = obj.get("kind", "")
                    if kind not in ("ble", "private_ble", "ibeacon"):
                        continue
                    # Try the object's key, address, canonical_id, ibeacon key
                    # variants (unsplit objects only) and all_addresses
                    _lbl = _object_store_label(_obj_store2, obj)
                    if _lbl:
                        obj["user_label"] = _lbl
                        obj["identified"] = True
        except Exception:
            _quiet_error("snapshot:object_labels_cached")
            pass

        # ── Same-label dedup (post-labelling safety net) ───────────────────
        # WHY: A device can exist as multiple object kinds simultaneously
        # (e.g. ble MAC + ibeacon key, or cached stale + fresh live).
        # If the user labelled both halves, they'd see the same name twice.
        # This pass merges objects sharing the same user_label into one.
        try:
            _label_groups: dict[str, list[dict]] = {}
            for obj in objects:
                ul = obj.get("user_label", "")
                if ul and obj.get("key", "") not in _dedup_absorbed:
                    _label_groups.setdefault(ul, []).append(obj)

            for _lbl, _grp in _label_groups.items():
                if len(_grp) <= 1:
                    continue
                # The LIVE one is primary — freshest first, RSSI only to break
                # a tie. Sorting by RSSI let a stale cached ghost, whose RSSI
                # was frozen at whatever it last was, win over the object that
                # is actually advertising, and the live one was absorbed into
                # the ghost every poll.
                _grp.sort(key=lambda o: ((o.get("age_s") if o.get("age_s") is not None else 1e9),
                                         -(o.get("rssi") if o.get("rssi") is not None else -999)))
                _primary = _grp[0]
                for _sec in _grp[1:]:
                    # A label is a display string, NOT an identity. Two objects
                    # are one device only if they share an ADDRESS — the case
                    # this pass exists for (a bare MAC and its iBeacon key). A
                    # beacon multi-pack split per MAC merely shares an inherited
                    # label, and merging it here silently undid the split.
                    if not same_device_by_address(_primary, _sec):
                        continue
                    _sec_key = _sec.get("key", "")
                    if _sec_key:
                        _dedup_absorbed.add(_sec_key)
                    _merge_into(_primary, _sec)
                # What a beacon told apart had as part of one object (other
                # beacons' addresses) is not its own.
                if own_address(_primary.get("key")):
                    _primary["all_addresses"] = [own_address(_primary["key"])]
                _primary.setdefault("_dedup_reason", "same_user_label")
                _LOGGER.debug(
                    "Same-label dedup: merged %d objects with label '%s'",
                    len(_grp), _lbl,
                )

            if _dedup_absorbed:
                objects = [o for o in objects if o.get("key", "") not in _dedup_absorbed]
        except Exception as _sld_err:
            _quiet_error("snapshot:same_label_dedup")
            _LOGGER.debug("Same-label dedup error: %s", _sld_err)

        # Periodic disk save (at most every 60 s), at the end (_TakenHistory.hand_over).
        _last_save = _dom.get("_obj_hist_last_save") or 0
        if _now_ts - _last_save >= _SAVE_INTERVAL:
            _save_history = True
            _dom["_obj_hist_last_save"] = _now_ts

        # A big crowd: the held devices, as the list's merges left them, come
        # out of the update here (_held_state); the counts below count them in.
        _hs: dict[str, Any] | None = None
        _counted = objects
        if _hold:
            try:
                _hs = _held_state(objects, _held, _held_plain, _held_order, _cache, _now_ts,
                                  _merge_guard.keeps_listed)
                _hs["snap"] = snapshot
                objects = _hs.pop("listed")
                _counted = [*objects, *_hs["rows"], *_hs["plain"]]
            except Exception:           # the merged rows listed, the others left out
                _quiet_error("snapshot:held_split")
                _hs = None
                _hold = False

        # Send first_seen to frontend, strip internal cache fields
        _for_screen(objects)

        # Ghost injection removed — if a device isn't broadcasting, it
        # shouldn't appear in the object list.  Followed devices are tracked
        # via alerts/history, not by faking their presence on the map.

        unidentified = [o for o in _counted if o.get("kind") in ("ble", "private_ble", "ibeacon") and not o.get("identified")]
        identified = [o for o in _counted if not (o.get("kind") in ("ble", "private_ble", "ibeacon") and not o.get("identified"))]
        common_prefixes = {p: c for p, c in prefix_counts.items() if c >= 3}

        _merge_counts["nrpa_kept_apart"] = len(_nrpa_apart)
        for _mc_key, _mc_n in _merge_counts.items():
            if _mc_n:
                (snapshot.get("raw_counts") or {})[_mc_key] = _mc_n
        if _merge_counts["addresses_capped"]:
            # The opt-in report (#91): merges the address cap trimmed. Only a
            # group of strangers on one name or payload reaches it; a house
            # with none sends nothing.
            _bump("merge_addresses_capped", _merge_counts["addresses_capped"])
        if _nrpa_apart:
            # The opt-in report (#91): builds that kept non-resolvable private
            # addresses out of a guessing merge. One per build while any is on
            # the air; merge_addresses_capped should stop where this starts.
            _bump("merge_nrpa_kept_apart")
        if _merge_counts["nrpa_history_dropped"]:
            # The opt-in report (#91): history rows of throwaway addresses
            # evicted, by row. Near none once the backlog is purged: only
            # rows saved while the stores loaded.
            _bump("nrpa_history_dropped", _merge_counts["nrpa_history_dropped"])
        if _merge_counts["nrpa_espresense_pruned"]:
            # The opt-in report (#91): throwaway addresses ESPresense's cache
            # let go of after 15 minutes, by address.
            _bump("nrpa_espresense_pruned", _merge_counts["nrpa_espresense_pruned"])
        if _dom.get(_NRPA_PURGED):
            (snapshot.get("raw_counts") or {})["nrpa_history_purged"] = _dom[_NRPA_PURGED]

        snapshot["objects"] = {
            "list": objects,
            "summary": {
                "total": len(_counted),
                "identified": len(identified),
                "unidentified": len(unidentified),
                "entities": len([o for o in _counted if o.get("kind") == "entity"]),
                "ble": len([o for o in _counted if o.get("kind") in ("ble", "private_ble")]),
                "private_ble": len([o for o in _counted if o.get("kind") == "private_ble"]),
                "ibeacon": len([o for o in _counted if o.get("kind") == "ibeacon"]),
                "common_prefixes": common_prefixes,  # prefix -> count (>=3)
                "resolver": _resolver_diag,
                # What the ingest policy hid this poll, and why. A mask that
                # cannot be seen is indistinguishable from a bug, and this is
                # also the number that answers "what is it saving me".
                "ingest": _ingest.diagnostics(),
                "cached_objects": _cached_added,
                "dedup_absorbed": len(_dedup_absorbed),
            },
        }
        # A big crowd: held_old says how many rows the update leaves out (for
        # the panel to ask for them), held_shown how many devices the answer
        # has, held_since_ts the oldest one's time (older ones have left) and
        # held_log what joined and left them lately (_held_log).
        if _hs is not None:
            try:
                _sm = snapshot["objects"]["summary"]
                _sm["held_old"] = _hs["left"]
                _sm["held_shown"] = len(_hs["ts"])
                if _hs["since"] is not None:
                    _sm["held_since_ts"] = _hs["since"]
                _sm["held_log"] = _hs["log"] = _held_log(
                    _dom, _HELD_LOG, _now_ts, _hs["ts"], {o.get("key") for o in objects}, _hs["since"],
                    again=_dom.get(_HELD) is None)
                if _held_band:
                    for _o in objects:
                        _ts = _held_band.get(_o.get("key"))
                        if _ts is not None:
                            _o["held_ts"] = _ts
                (snapshot.get("raw_counts") or {})["objects_held"] = _hs["left"]
                _dom[_HELD] = _hs
                _dom[_MERGE_MEMO] = _merge_memo
            except Exception:
                _quiet_error("snapshot:held_summary")
                _hs = None
        if _hs is None:
            for _k in (_HELD, _HELD_ANSWER, _MERGE_MEMO):
                _dom.pop(_k, None)
    except Exception as _obj_err:
        _LOGGER.warning("Objects list build failed: %s", _obj_err, exc_info=True)
        snapshot["objects"] = {"list": [], "summary": {"total": 0, "identified": 0, "unidentified": 0, "entities": 0, "ble": 0, "common_prefixes": {}}}

    _phase_done("objects")

    # ── Enrich objects with stable padspan_id from DeviceRegistry ──
    try:
        _dev_reg = _stores.registry if _stores is not None else None
        if _dev_reg:
            _registry_ids(_dev_reg, (snapshot.get("objects") or {}).get("list") or [])
    except Exception as _dr_err:
        _quiet_error("snapshot:device_registry")
        _LOGGER.debug("DeviceRegistry enrichment: %s", _dr_err)

    # A big crowd: the adverts of strangers not heard for 15 minutes wait for
    # held_adverts (none of the passes below is paid for them).
    try:
        _hold_adverts(_dom, snapshot)
    except Exception:
        _quiet_error("snapshot:held_ads")

    # ── Apple Device Classification (setting: apple_auto_classify) ──
    # A Find My advertisement's status byte says what sent it: an AirTag,
    # another brand's Find My tag, AirPods or an Apple device (findmy.py).
    # The panel shows that in place of the plain "Find My". Nothing else Apple
    # sends names the model — the iPhone/iPad/Watch table this replaced read
    # Nearby Info's status flags, and called one device in a real home's office an
    # "iPad" all night and an "iPhone" at 08:09 (2026-09-27). Display-only.
    # Runs over the FINAL lists: objects replayed from history carry whatever
    # an older build stored, so off (or not Find My) clears it.
    try:
        _classify = _apple_on(settings)
        _apple_classes(((snapshot.get("objects") or {}).get("list") or [])
                       + ((snapshot.get("ble") or {}).get("advertisements") or []), _classify)
    except Exception as _apple_err:
        _quiet_error("snapshot:apple_classify")
        _LOGGER.debug("Apple auto-classify error: %s", _apple_err)

    # ── Makers from the built-in address list ──
    # What a device's own broadcast says came first (enrich_object); this is for
    # the rest. Over the FINAL list, so kept objects get it too, and never into
    # history: a new word from a radio changes the answer. What a radio said
    # outlives its advert on the object; "random" beats everything.
    _radio_says = _radio_says_from(_stores.known_type if _stores is not None else (lambda _address: None))

    try:
        _macs, _typed = _address_makers((snapshot.get("objects") or {}).get("list") or [], _radio_says)
        _hs_typed = _dom.get(_HELD)
        if _hs_typed:       # a big crowd: the held devices counted, as the list before counted them
            _hm, _ht = _address_types((*_hs_typed["rows"], *_hs_typed["plain"]), _radio_says)
            _macs, _typed = _macs + _hm, _typed + _ht
        if _macs:
            (snapshot.get("raw_counts") or {})["type_known_pc"] = round(100.0 * _typed / _macs, 1)
    except Exception as _maker_err:
        _quiet_error("snapshot:address_makers")
        _LOGGER.debug("Address makers: %s", _maker_err)

    # ── One name, maker and type for each object (device_detail.py) ──
    # Over the FINAL list too, and never into history: it follows what's known now.
    try:
        for _o in (snapshot.get("objects") or {}).get("list") or []:
            _apply_detail(_o, _classify)
    except Exception as _detail_err:
        _quiet_error("snapshot:device_detail")
        _LOGGER.debug("Device detail: %s", _detail_err)

    # ── Enrich raw advertisements with decoded metadata + object cross-reference ──
    try:
        _enrich_adverts(_dom, (snapshot.get("ble") or {}).get("advertisements") or [],
                        _advert_index((snapshot.get("objects") or {}).get("list") or []), _classify, _radio_says)
    except Exception:
        _quiet_error("snapshot:ad_enrichment")
        pass

    snapshot["bermuda_devices"] = snapshot.get("receivers") or []

    # Frontend "radios" should reflect actual Bluetooth scanners/adapters (not Bermuda tag devices).
    if "radios" not in snapshot:
        snapshot["radios"] = (snapshot.get("ble") or {}).get("radios") or []

    # --- BLE room assignment (strongest-scanner heuristic) ---
    # Unlike entity-based objects (which get their room from HA state), raw BLE
    # objects have no inherent room.  We assign one by finding which scanner
    # hears the device with the strongest RSSI, then using that scanner's HA area.
    # Scanner RSSI offsets (user-configured corrections for hot/cold scanners)
    # are applied before comparison.
    try:
        radios = (snapshot.get("ble") or {}).get("radios") or []
        source_to_area: dict[str, str] = {}
        for r in radios:
            src = r.get("source")
            area = r.get("area_name") or r.get("area")
            # Lost/disabled scanners are excluded from location math
            if src and area and str(src) not in _excluded_radio_srcs:
                source_to_area[str(src)] = str(area)

        if source_to_area:
            ads_raw = (snapshot.get("ble") or {}).get("advertisements") or []
            # Build {addr: {source: rssi}} from raw advertisements.
            # Skip readings older than 60s so a scanner that heard the device
            # long ago can't win (same recency cutoff as the iBeacon merge),
            # and skip scanners marked lost/disabled.
            addr_src_rssi: dict[str, dict[str, float]] = {}
            for ad in ads_raw:
                addr = str(ad.get("address") or "").upper()
                src  = ad.get("source")
                rssi = ad.get("rssi")
                if not (addr and src and rssi is not None):
                    continue
                if str(src) in _excluded_radio_srcs:
                    continue
                _age = ad.get("age_s")
                if isinstance(_age, (int, float)) and _age > 60:
                    continue
                addr_src_rssi.setdefault(addr, {})[str(src)] = float(rssi)

            # Apply per-scanner RSSI offsets (corrects scanners that read consistently high/low)
            _scanner_offsets: dict[str, float] = {}
            try:
                _scanner_offsets = (settings.get("scanner_offsets") or {})
                if _scanner_offsets:
                    for _am in addr_src_rssi.values():
                        for _src in _am:
                            _off = _scanner_offsets.get(_src)
                            if _off:
                                _am[_src] = _am[_src] + float(_off)
            except Exception:
                _quiet_error("snapshot:scanner_offsets")
                pass
            snapshot["scanner_offsets"] = _scanner_offsets

            objects_list = (snapshot.get("objects") or {}).get("list") or []
            for obj in objects_list:
                if obj.get("room"):
                    continue
                kind = obj.get("kind")
                if kind == "ibeacon":
                    # Merge RSSI from all rotating MACs for this iBeacon group
                    best_rssi_ib: float | None = None
                    best_area_ib: str | None = None
                    for a in (obj.get("all_addresses") or []):
                        for src, rssi in addr_src_rssi.get(str(a).upper(), {}).items():
                            area = source_to_area.get(src)
                            if area and (best_rssi_ib is None or rssi > best_rssi_ib):
                                best_rssi_ib = rssi
                                best_area_ib = area
                    if best_area_ib:
                        obj["room"] = best_area_ib
                elif kind == "private_ble":
                    # Check ALL rotating MACs for strongest signal (like iBeacon)
                    best_rssi_pb: float | None = None
                    best_area_pb: str | None = None
                    _pb_addrs = (obj.get("all_addresses") or [])
                    if not _pb_addrs:
                        _pb_addr = str(obj.get("address") or "").upper()
                        if _pb_addr:
                            _pb_addrs = [_pb_addr]
                    for a in _pb_addrs:
                        for src, rssi in addr_src_rssi.get(str(a).upper(), {}).items():
                            area = source_to_area.get(src)
                            if area and (best_rssi_pb is None or rssi > best_rssi_pb):
                                best_rssi_pb = rssi
                                best_area_pb = area
                    if best_area_pb:
                        obj["room"] = best_area_pb
                elif kind == "ble":
                    addr = str(obj.get("address") or "").upper()
                    if not addr:
                        continue
                    src_map = addr_src_rssi.get(addr, {})
                    # Pick source with highest RSSI that has an area mapping
                    best_rssi: float | None = None
                    best_area: str | None = None
                    for src, rssi in src_map.items():
                        area = source_to_area.get(src)
                        if area and (best_rssi is None or rssi > best_rssi):
                            best_rssi = rssi
                            best_area = area
                    if best_area:
                        obj["room"] = best_area
    except Exception:
        _quiet_error("snapshot:room_by_rssi")
        pass

    # ── Traceback recording moved to ws_live_snapshot (after k-NN overlay) ──

    _phase_done("enrich")

    # What the build changed in the history: the rows it set, the ones it dropped.
    _rows_set: list[tuple[str, dict[str, Any]]] = []
    _rows_gone: list[str] = []
    if _taken is not None and _taken.live is not None:
        _rows_set = [(k, v) for k, v in _taken.rows.items() if _rows_were.get(k) is not v]
        _rows_gone = [k for k in _rows_were if k not in _taken.rows]

    def _hand_over(hass: HomeAssistant) -> None:
        """On the loop, last: what this build changed, handed over to the rest
        of PadSpan, and the report's notes; and the presence coordinator's
        scanner health, which is the loop's."""
        # ── Scanner health (Phase 3) ─────────────────────────────────────────
        try:
            _pc_sh = hass.data.get(DOMAIN, {}).get("presence_coordinator")
            if _pc_sh and _pc_sh.data:
                _sh = _pc_sh.data.get("__scanner_health__")
                if _sh:
                    snapshot["scanner_health"] = _sh
        except Exception:
            _quiet_error("snapshot:scanner_health")
            pass
        dom = hass.data.setdefault(DOMAIN, {})
        dom.update(_to_dom)
        try:
            if _taken is not None:
                _taken.hand_over(hass, _rows_set, _rows_gone, _save_history,
                                 _stores.labels if _stores is not None else None)
        except Exception:  # noqa: BLE001 — the next build works the history out again
            _quiet_error("snapshot:hand_over_history")
        try:
            _reg_now = dom.get(DATA_DEVICE_REGISTRY)
            if _stores is not None and _stores.registry is not None and _reg_now not in (None, _stores.registry):
                _reg_now.remember_ephemeral(_stores.registry)
        except Exception:  # noqa: BLE001 — ids are the key's own: one not kept is the same when made again
            _quiet_error("snapshot:hand_over_ids")
        for _metric, _ms in _timings:
            record_duration(hass, _metric, _ms)
        try:
            if _bumps:
                from .telemetry import bump  # noqa: PLC0415
                for _event, _n in _bumps:
                    bump(hass, _event, _n)
        except Exception:  # noqa: BLE001 — the report misses these counts, nothing else
            _quiet_error("snapshot:hand_over_counts")

    yield _hand_over
    return snapshot


async def async_load_object_history(store: Any) -> dict[str, dict[str, Any]]:
    """The object history on disk; {} with no file, and with a file of the
    wrong kind, which is set aside and said (safe_store) rather than written
    over by the next save."""
    from .safe_store import async_load_readable  # noqa: PLC0415
    loaded = await async_load_readable(store, lambda d: isinstance(d, dict))
    return loaded if isinstance(loaded, dict) else {}


def cap_object_history(cache: dict[str, dict[str, Any]], cap: int, current_keys: set[str],
                       keep: Any = None) -> int:
    """Hold the object history to `cap` unidentified entries (low_memory.py).
    Past it, the ones heard longest ago go, down to 90% of the cap so the sort
    is not paid every build. Someone's object, and anything heard this build
    (`current_keys`), is never dropped. `keep(entry)`: asked for an entry
    about to go, True for one that is someone's though its flags do not say
    so (a label held only in the device registry). Returns how many went."""
    if len(cache) <= cap:
        return 0
    # An IRK phone is someone's too, labelled or not (low_memory.py says so).
    unid = [(o.get("_last_seen_ts") or 0, k) for k, o in cache.items()
            if not (o.get("identified") or o.get("user_label")
                    or o.get("kind") == "private_ble" or str(k).startswith("irk:"))]
    if len(unid) <= cap:
        return 0
    excess = len(unid) - int(cap * 0.9)
    drop = sorted(t for t in unid if t[1] not in current_keys)[:excess]
    gone = 0
    for _ts, k in drop:
        if keep is not None and keep(cache[k]):
            continue
        del cache[k]
        gone += 1
    return gone


_LF_PRUNED = "_lost_and_found_strangers_pruned"


def _prune_lost_and_found_strangers(hass: HomeAssistant, lf: Any, objects: list) -> None:
    """Once per start: drop the Lost & Found records of plain-MAC objects that
    nobody looks after (MergeGuard) — the strangers that versions before
    0.38.106 recorded (lost_and_found_store.record). Every other key (iBeacon,
    IRK, a Find My identity, an entity) is kept, whatever it is. Waits until
    the stores are loaded: without them a labelled tag would look like a
    stranger."""
    dom = hass.data.get(DOMAIN, {})
    guard = MergeGuard(hass)
    if dom.get(_LF_PRUNED) or not guard.ready:
        return
    dom[_LF_PRUNED] = True
    dev_reg = dom[DATA_DEVICE_REGISTRY]
    ident_now = {o.get("key") for o in objects if isinstance(o, dict) and guard.looks_after(o)}

    def keep(key: str, rec: dict[str, Any]) -> bool:
        if rec.get("identified"):
            return True     # recorded for someone's device (lost_and_found_store)
        mac = key[4:].upper() if key.startswith("ble:") else ""
        if len(mac) != 17 or mac.count(":") != 5:
            return True
        return bool(key in ident_now or guard.looks_after({"key": key, "address": mac})
                    or dev_reg.get(str(rec.get("padspan_id") or "")))     # the saved device it was recorded for

    try:
        n = lf.prune(keep)
        if n:
            _LOGGER.info("Lost & Found: removed %d records of devices nobody tracks", n)
            from .telemetry import bump as _bump  # noqa: PLC0415
            _bump(hass, "lost_and_found_pruned", n)
    except Exception as err:
        _quiet_error("snapshot:lost_found_prune")
        _LOGGER.debug("Lost & Found stranger prune: %s", err)


# ── Optimize for scale (0.38.178, Settings; off by default) ──────────────────
# Several wall screens each fetched the whole snapshot every 5 s: 2.2 MB in a
# real house of 1,108 objects, nine of them anyone's, about 14 Mbit/s and 150
# GB a day for four screens. With the setting on, a screen that only draws
# people asks for the slim copy, and polls that land within 4.5 s of a build
# share it (four screens out of step: about one build per 5 s instead of 1.8).
SCALE_SNAPSHOT_TTL_S = 4.5


def _scale_on(hass: HomeAssistant) -> bool:
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    return bool(st and (st.data or {}).get("optimize_for_scale"))


def snapshot_ttl_s(hass: HomeAssistant, fresh: bool = False) -> float:
    """How long one build is shared: _SNAPSHOT_CACHE_TTL_S, or longer with
    Optimize for scale; with Low-power refresh on, at least that (#118).
    `fresh` (a calibration capture collecting): never the Low-power floor,
    as a capture's readings must be from where the phone is now."""
    try:
        floor = SCALE_SNAPSHOT_TTL_S if _scale_on(hass) else _SNAPSHOT_CACHE_TTL_S
        if fresh:
            return floor
        from .settings_store import low_power_refresh_s  # noqa: PLC0415
        st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
        return max(floor, float(low_power_refresh_s(st.data if st else None)))
    except Exception:  # noqa: BLE001
        _quiet_error("snapshot:snapshot_ttl_s")
        return _SNAPSHOT_CACHE_TTL_S


def mark_followed_and_carried(objects: list, settings: dict) -> None:
    """Each live object's place in Follow and in who carries what, so a screen needs no key to know (ws_common's
    phone-key rule gives someone who is not an administrator the keys in the settings as stand-ins only):
      followed: true      on an object settings.followed_addrs names, by its key, address, canonical id or entity
                          id, case aside (an address inside a "ble:" key counts): the entries Follow's own room
                          changes and the slim copy go by. Not there on any other object.
      carried_by: [ids]   the Home Assistant people (person.*) whose settings.atlas_3d_carries list its key or
                          canonical id, case aside, in id order. Not there on an object nobody carries.
    Each object is someone's by its PadSpan ID (padspan_id) beside them. The objects are the answer's own copies."""
    from .tag_integration import _followed_by  # noqa: PLC0415 — Follow's own rule for what names an object
    if not isinstance(settings, dict):
        return
    named = settings.get("followed_addrs")
    followed = {f.upper() for f in (named if isinstance(named, list) else ()) if isinstance(f, str) and f}
    carriers: dict[str, list[str]] = {}
    carries = settings.get("atlas_3d_carries")
    for person in sorted(p for p in carries if isinstance(p, str)) if isinstance(carries, dict) else ():
        for k in carries[person] if isinstance(carries[person], list) else ():
            if isinstance(k, str) and k and person not in carriers.setdefault(k.lower(), []):
                carriers[k.lower()].append(person)
    if not followed and not carriers:
        return
    for o in objects:
        if not isinstance(o, dict):
            continue
        key = str(o.get("key") or "")
        if followed and (_followed_by(key, o) | {str(o.get("entity_id") or "").upper()}) & followed:
            o["followed"] = True
        by = sorted({p for k in (key, str(o.get("canonical_id") or "")) if k for p in carriers.get(k.lower(), ())})
        if by:
            o["carried_by"] = by


def slim_snapshot(snap: dict, followed: set[str]) -> dict:
    """The snapshot a screen that draws people needs: every object that is
    not a bare Bluetooth address, and every bare one that is identified,
    labelled, followed or placed in a room; the counts (objects.summary)
    untouched; the raw advertisement list left out. Pure; the input is not
    changed."""
    objs = dict(snap.get("objects") or {})
    full = objs.get("list") or []

    def keep(o: Any) -> bool:
        if not isinstance(o, dict):
            return False
        if o.get("kind") != "ble" or o.get("identified") or o.get("user_label") or o.get("room"):
            return True
        return any(str(o.get(f) or "").upper() in followed for f in ("key", "address", "entity_id", "canonical_id"))
    objs["list"] = [o for o in full if keep(o)]
    out = dict(snap)
    out["objects"] = objs
    ble = dict(snap.get("ble") or {})
    if isinstance(ble.get("advertisements"), list):
        ble["advertisements"] = []
    out["ble"] = ble
    out["slim"] = {"objects_kept": len(objs["list"]), "objects_total": len(full)}
    return out


_HELD_ANSWER_LOCK = "_obj_hist_held_answer_lock"
def _held_row(hs: dict[str, Any], o: dict[str, Any], plain: bool) -> dict[str, Any]:
    """A held device as the list had it, unfinished: a copy of one the merges
    left standing, or a row none could take replayed (at the build's time),
    with held_ts (its row's time)."""
    now = hs["now"]
    out = _replayed(o, now - (o.get("_last_seen_ts") or now)) if plain else dict(o)
    out["held_ts"] = hs["ts"].get(out.get("key"))
    return out


def _finish_held(hass: HomeAssistant, part: list) -> None:
    """What the update's devices get after the merges, for held devices: their
    first_seen, padspan_id, maker, name and type, and away (ws_live_snapshot's
    marking)."""
    dom = hass.data.get(DOMAIN, {})
    classify = _apple_on(dom.get(DATA_SETTINGS))
    _for_screen(part)
    if dom.get(DATA_DEVICE_REGISTRY):
        _registry_ids(dom[DATA_DEVICE_REGISTRY], part)
    _apple_classes(part, classify)
    _address_makers(part, _radio_says_for(hass))
    for o in part:
        _apply_detail(o, classify)
    away_s = away_timeout_s(hass)
    for o in part:
        if is_away(o, away_s):
            if o.get("room"):
                o["last_room"] = o["room"]
            o["room"] = ""
            o["away"] = True


def _held_answer_of(hs: dict[str, Any], rows: list) -> dict[str, Any]:
    rows.sort(key=lambda o: -(o.get("held_ts") or 0))
    log = hs.get("log") or {}
    return {"list": rows, "log": {"epoch": log.get("epoch"), "seq": log.get("seq")}, "now": hs["now"]}


async def held_objects(hass: HomeAssistant, recent_ok: bool = False) -> dict[str, Any]:
    """The devices the last build left out of the live update (a big crowd,
    HOLD_STRANGERS_OVER), each as the list before showed it: the build's own
    merges ran over them with the listed devices, as before (_held_state).
    Then what the update's devices get after the merges (_finish_held). Worked
    out once for a build; `recent_ok` (a screen asking): an answer worked out
    within _HELD_ASK_EVERY_S is the one given, whichever build it is for.

    {"list": the rows, newest held_ts first; "log": the held log's epoch and
    seq at that build (the panel follows the update's held_log from there);
    "now": the build's time}."""
    dom = hass.data.get(DOMAIN, {})
    hs = dom.get(_HELD)
    if not hs:
        return {"list": [], "log": None, "now": None}
    lock = dom.get(_HELD_ANSWER_LOCK)
    if lock is None:
        lock = dom[_HELD_ANSWER_LOCK] = asyncio.Lock()
    async with lock:
        memo = dom.get(_HELD_ANSWER)
        if memo is not None and (memo["held"] is hs or (recent_ok and time.monotonic() - memo["at"] < _HELD_ASK_EVERY_S)):
            return memo["answer"]
        rows: list[dict[str, Any]] = []
        for objs, plain in ((hs["rows"], False), (hs["plain"], True)):
            for at in range(0, len(objs), 1000):
                await asyncio.sleep(0)      # thousands of rows: Home Assistant runs between them
                part = [_held_row(hs, o, plain) for o in objs[at:at + 1000]]
                try:
                    _finish_held(hass, part)
                except Exception as err:  # noqa: BLE001 — these rows as the history has them
                    _quiet_error("snapshot:held_answer")
                    _LOGGER.debug("Held objects not finished: %s", err)
                rows += part
        answer = _held_answer_of(hs, rows)
        if dom.get(_HELD) is hs:
            dom[_HELD_ANSWER] = {"held": hs, "answer": answer, "at": time.monotonic()}
        return answer


def held_for_report(hass: HomeAssistant) -> tuple[list, list] | None:
    """The update's devices and the held answer of the last build one was
    worked out for (the opt-in report counts both, a pair that goes together
    even when a build has landed since; telemetry.ensure_snapshot works the
    answer out first, never here). None when there is none."""
    memo = hass.data.get(DOMAIN, {}).get(_HELD_ANSWER)
    if memo is None:
        return None
    return ((memo["held"]["snap"].get("objects") or {}).get("list") or []), memo["answer"]["list"]


def _held_device(hs: dict[str, Any], addr: str) -> dict[str, Any] | None:
    """The held device an advert's address is: a held row none could merge
    with that address, or one the merges left standing with it among its
    addresses (by every address of those, worked out once for the build)."""
    row = hs["plain_by"].get("ble:" + addr)
    if row is not None:
        return row
    idx = hs.get("index")
    if idx is None:
        idx = hs["index"] = _advert_index(hs["rows"])
    return idx.get(addr)


async def held_adverts(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The adverts the last build left out of the update (_hold_adverts), each
    as the full list had it: Find My type, maker, type and services, the link
    to its device (the update's listed devices and the held ones, in the list's
    old order). Enriched once per build, on the first request, a thousand at a
    time. [] while nothing is held."""
    return (await _held_adverts_answer(hass, False))["advertisements"]


async def _held_adverts_answer(hass: HomeAssistant, recent_ok: bool) -> dict[str, Any]:
    """held_adverts with the held log's epoch and seq at its build and its time
    ("now", the server's: the adverts' ages are that build's). `recent_ok`
    (a screen asking): while this build's are not enriched yet, a complete
    answer worked out within _HELD_ASK_EVERY_S is the one given."""
    dom = hass.data.get(DOMAIN, {})
    held = dom.get(_HELD_ADS)
    if not held:
        return {"advertisements": [], "log": None}
    lock = dom.get(_HELD_ADS_LOCK)
    if lock is None:
        lock = dom[_HELD_ADS_LOCK] = asyncio.Lock()
    async with lock:
        last = dom.get(_HELD_ADS_ANSWER)
        if (not held["done"] and recent_ok and last is not None
                and time.monotonic() - last["at"] < _HELD_ASK_EVERY_S):
            held = last["held"]
        elif not held["done"]:
            hs = held["state"]
            listed = {o.get("key"): o for o in held["listed"] if isinstance(o, dict)}
            by_key = {o.get("key"): o for o in (*hs["rows"], *hs["plain"])}
            in_order = set(hs["order"])
            index = _advert_index([o for k, o in listed.items() if k not in in_order])
            held_ids: set[int] = set()
            for k in hs["order"]:
                o = by_key.get(k)
                if o is not None:
                    held_ids.add(id(o))
                else:
                    o = listed.get(k)
                    if not isinstance(o, dict):
                        continue
                for a in ([o.get("address")] + (o.get("all_addresses") or [])):
                    if a:
                        index[str(a).upper()] = o
            classify = _apple_on(dom.get(DATA_SETTINGS))
            radio_says = _radio_says_for(hass)
            ads = held["ads"]
            for at in range(0, len(ads), 1000):
                if at:
                    await asyncio.sleep(0)      # thousands of adverts: Home Assistant runs between them
                part = ads[at:at + 1000]
                try:
                    _apple_classes(part, classify)
                    _enrich_adverts(dom, part, index, classify, radio_says, held_ids)
                except Exception as err:  # noqa: BLE001 — these adverts as heard
                    _quiet_error("snapshot:held_ads_answer")
                    _LOGGER.debug("Held adverts not finished: %s", err)
            held["done"] = True
            dom[_HELD_ADS_ANSWER] = {"held": held, "at": time.monotonic()}
    log = held.get("log") or {}
    return {"advertisements": held["ads"], "log": {"epoch": log.get("epoch"), "seq": log.get("seq")},
            "now": held["state"]["now"]}


@websocket_api.websocket_command({"type": "padspan_ha/adverts_held"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_adverts_held(hass: HomeAssistant, connection, msg) -> None:
    """The adverts a big crowd's live update leaves out (held_adverts), for a
    screen that lists adverts, when it opens (panel.js _mergeHeldAds)."""
    await _live_snapshot(hass)
    connection.send_result(msg["id"], await _held_adverts_answer(hass, True))


@websocket_api.websocket_command({"type": "padspan_ha/objects_held"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_objects_held(hass: HomeAssistant, connection, msg) -> None:
    """The strangers a big crowd's live update leaves out (held_objects), for
    the screens that list them, when opened (views/held_objects.js). With the
    seconds since their build (built_s_ago), for the panel to age them; the
    panel lists each key once, the live update's first."""
    await _live_snapshot(hass)
    answer = await held_objects(hass, True)
    connection.send_result(msg["id"], {**answer, "built_s_ago": max(0.0, time.time() - (answer.get("now") or time.time()))})


@websocket_api.websocket_command({"type": "padspan_ha/live_snapshot", vol.Optional("slim"): bool,
                                  vol.Optional("fresh"): bool})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_live_snapshot(hass: HomeAssistant, connection, msg) -> None:
    """Return the full live snapshot to the panel, enriched with presence + calibration data.

    This is called every 5s by the panel's poll loop.  It:
      1. Builds the raw snapshot via _live_snapshot()
      2. Overlays smoothed k-NN positions from the presence coordinator
      3. Injects stale followed objects that are missing from BLE
      4. Attaches calibration status metadata for the Setup tab

    `fresh` (a calibration capture collecting): a build no older than the
    poll's floor, Low-power refresh or not (#118). Any user may ask for it, as
    any user may run a capture: it never builds more often than with
    Low-power refresh off (snapshot_ttl_s), so a screen asking for it on every
    poll costs what every screen did before the setting.

    The answer says how long ago its build finished (built_s_ago), so the
    panel can age each reading from then: its age in the build (age_s) is from
    when the build read the receivers, and with the time since it finished it
    is what it was without Low-power refresh (a slow build's own seconds are
    not counted, or a build of 8 s on a small machine let no capture record
    anything). And how long the build took (build_s): a reading was heard up
    to that much earlier still, which a check that it was heard after some
    moment counts (views/radio_verifier.js, heard since Start).
    """
    snap = await (_live_snapshot(hass, fresh=True) if msg.get("fresh") else _live_snapshot(hass))
    _build = snap          # the cached build this answer is made from (Enhanced security's trimmed copy is per build)
    # When it finished and how long it took (_DATA_SNAPSHOT_BUILT), read now: another may finish before this answer is
    # sent. Had one finished after it already, it counts as just finished.
    _b = hass.data.get(DOMAIN, {}).get(_DATA_SNAPSHOT_BUILT)
    _done, _build_s = (_b[0], _b[2]) if _b and _b[1] is _build else (time.monotonic(), 0.0)
    from .perf_sampler import note_snapshot_request  # noqa: PLC0415
    note_snapshot_request(hass)

    # The snapshot is shared via the TTL cache — shallow-copy the envelope and
    # the object dicts before the overlays below so mutations never leak into
    # other callers (notably the presence coordinator's next poll).
    snap = dict(snap)
    try:
        _objs_env = dict(snap.get("objects") or {})
        _objs_env["list"] = [dict(_o) for _o in (_objs_env.get("list") or [])]
        snap["objects"] = _objs_env
    except Exception:
        _quiet_error("snapshot:ws_objects_envelope")
        pass
    # Guest tags (guest_tags.py): a lent tag's objects carry the guest.
    try:
        from .guest_tags import snapshot_overlay  # noqa: PLC0415
        snapshot_overlay(hass, snap["objects"]["list"])
    except Exception:  # noqa: BLE001
        _quiet_error("snapshot:ws_guest_overlay")
        pass

    # Overlay presence-coordinator smoothed data (x_frac, y_frac,
    # knn_confidence, room, room_confidence) so the UI can show
    # calibration-derived positions and stable room assignments.
    try:
        pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        if pc and pc.data:
            # The pin fields too (issue #89): a pinned beacon's declared
            # position and its drift from the solve. The coordinator has
            # always set them; left off this list, Overview could not draw a
            # pinned beacon at its pin, and Calibration's matrix never got
            # its anchor rows.
            _MERGE_KEYS = ("x_m", "y_m", "floor_id", "knn_confidence",
                           "room", "room_confidence", "rssi_margin_confidence",
                           "outside", "_smoothed", "_stale", "room_unsure", "placed_by", "floor_split", "floor_or",
                           "parked_outside",   # positioning_parked_outside: in no room, but Outside
                           "_pinned", "anchor_true_x_m", "anchor_true_y_m",
                           "anchor_true_floor_id", "anchor_drift_m", "anchor_drift_severity")
            obj_list = (snap.get("objects") or {}).get("list") or []
            for obj in obj_list:
                key = obj.get("key", "")
                if not key:
                    continue
                smoothed = pc.data.get(key)
                if not smoothed:
                    continue
                for mk in _MERGE_KEYS:
                    val = smoothed.get(mk)
                    if val is not None:
                        obj[mk] = val
    except Exception as _overlay_err:
        _LOGGER.warning("Coordinator overlay failed — positioning data may be stale: %s", _overlay_err, exc_info=True)

    # ── `room` is PRESENT TENSE, once, here ──────────────────────────────────
    # An object keeps its last known room forever, which is deliberate: it is
    # how "last seen in the Garage" survives a dropout. But leaving that value
    # in `room` meant every surface that printed the field asserted the device
    # was THERE, and each one had to remember to check the age. They did not:
    # the same car showed as being in the Garage on five separate surfaces,
    # hours after it left, while its own entities correctly read not_home —
    # and each was fixed only when someone happened to spot it.
    #
    # So the snapshot answers it instead of asking every caller to. A departed
    # object has no current room; where it was last seen moves to `last_room`,
    # and `away` says so outright. Anything that reads `room` is now correct by
    # construction, including code not written yet.
    try:
        from .merge_guard import kept_keys  # noqa: PLC0415
        _away_s = away_timeout_s(hass)
        _lost_and_found = hass.data.get(DOMAIN, {}).get(DATA_LOST_AND_FOUND)
        # Only someone's object is recorded: its row says so, or a store names it.
        _lf_kept: frozenset[str] = frozenset()
        if _lost_and_found:
            try:
                _lf_kept = kept_keys(hass)
            except Exception:  # noqa: BLE001 — recorded by the row's own flags, as before
                _quiet_error("snapshot:lost_found_kept")
        if _lost_and_found:
            _prune_lost_and_found_strangers(hass, _lost_and_found,
                                            (snap.get("objects") or {}).get("list") or [])
        for _obj in (snap.get("objects") or {}).get("list") or []:
            if not is_away(_obj, _away_s):
                continue
            if _obj.get("room"):
                _obj["last_room"] = _obj["room"]
                # Persistent lost-and-found (gap #10, best-in-class
                # roadmap): the same one-time-per-transition moment
                # `last_room` is set is exactly when a confirmation is
                # worth persisting — the underlying room already goes
                # blank right after, so this does not re-fire every poll.
                if _lost_and_found:
                    _key = _obj.get("key") or ""
                    if _key:
                        await _lost_and_found.record(
                            _key, _obj["room"],
                            label=_obj.get("user_label") or _obj.get("name"),
                            padspan_id=_obj.get("padspan_id"),
                            seen_at=time.time() - float(_obj.get("age_s") or 0),
                            # Followed counts too (the Follow button needs no
                            # label), and an alert: what the prune keeps.
                            identified=looked_after(_obj, _lf_kept),
                        )
            _obj["room"] = ""
            _obj["away"] = True
    except Exception as _away_err:
        _LOGGER.warning("Away marking failed: %s", _away_err, exc_info=True)

    # ── Hold the room through a short signal gap (hold_last_room_s) ─────────
    # Display only, OFF by default (0). A device back from a short gap has
    # its room cleared until the vote confirms one again; with the setting on,
    # the room it had before the gap is shown meanwhile, marked room_held.
    # The vote, smoothing, gate and re-entry reset are untouched.
    try:
        _hold_st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        _hold_s = float(((_hold_st.data if _hold_st else {}).get("hold_last_room_s") or 0.0))
        _hold_pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        if _hold_s > 0 and _hold_pc is not None and hasattr(_hold_pc, "held_room"):
            # Counted once per hold (opt-in report: room_hold_used), not per snapshot.
            _was = hass.data.setdefault(DOMAIN, {}).setdefault("_room_held_keys", set())
            _now: set = set()
            for _obj in (snap.get("objects") or {}).get("list") or []:
                if _obj.get("room") or _obj.get("away"):
                    continue
                _held = _hold_pc.held_room(_obj.get("key") or "", _hold_s)
                if _held:
                    _obj["room"] = _held
                    _obj["room_held"] = True
                    _now.add(_obj.get("key") or "")
            if _now - _was:
                from .telemetry import bump as _bump  # noqa: PLC0415
                _bump(hass, "room_hold_used", len(_now - _was))
            hass.data[DOMAIN]["_room_held_keys"] = _now
    except Exception as _hold_err:
        _LOGGER.warning("Room hold failed: %s", _hold_err, exc_info=True)

    # A name following a rotating address (label_follow.py): the screen's copy
    # alone, after everything above that writes (Lost & Found, the room hold).
    # The presence poll, Follow's alerts and the stores never see this.
    try:
        _ll = hass.data.get(DOMAIN, {}).get(_LABEL_LINKS)
        if _ll is not None and _ll.shows_anything():
            from .label_follow import overlay as _ll_overlay  # noqa: PLC0415
            snap["objects"]["list"] = _ll_overlay(snap["objects"]["list"], _ll)
    except Exception as _ll_err:  # noqa: BLE001 — the rows as they were
        _quiet_error("snapshot:ws_label_links")
        _LOGGER.debug("Name links not shown: %s", _ll_err)

    # A radar's distance (off unless the owner links a radar in Mapping): the
    # screen's copy alone, after every overlay above. The one tagged person in
    # a radar's room is shown at the distance it measures; their room and
    # floor stay, and the presence poll never sees it.
    try:
        from .subzones import radar_overlay as _radar_overlay  # noqa: PLC0415
        _radar_overlay(hass, snap["objects"]["list"])
    except Exception:  # noqa: BLE001 — the rows as they were
        _quiet_error("snapshot:ws_radar_distance")

    # Rebuild room_tag_map from overlaid objects so the map matches the
    # presence coordinator's smoothed room assignments (spatial centroid).
    # Without this, the map uses pre-overlay raw RSSI rooms while the
    # object list uses post-overlay smoothed rooms → mismatch.
    # A room lists who is IN it. An object keeps its last known room forever —
    # that is deliberate, it is how "last seen in the Garage" survives a
    # dropout — but occupancy is a present-tense question, so anything past the
    # away timeout is not an occupant. Without this filter a car that left an
    # hour ago stayed listed in the Garage beside devices seen 20 seconds ago.
    try:
        _away_s = away_timeout_s(hass)
        _rtm_fresh: dict[str, list[str]] = {}
        for _obj in (snap.get("objects") or {}).get("list") or []:
            _r = _obj.get("room")
            _eid = _obj.get("entity_id") or _obj.get("key") or ""
            if _r and _eid and not is_away(_obj, _away_s):
                _rtm_fresh.setdefault(_r, []).append(_eid)
        if _rtm_fresh:
            snap["room_tag_map_live"] = _rtm_fresh
            snap["room_tag_map"] = _rtm_fresh
    except Exception:
        _quiet_error("snapshot:ws_away")
        pass

    # Inject calibration status so the UI knows the state of the cal store
    try:
        _cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if _cal:
            _pts = _cal.data.get("points", [])
            from .calibration_store import is_owner_point  # noqa: PLC0415
            # PadSpan's own points (a pinned beacon's [auto], a robot run's [robot]) against the owner's.
            _auto = sum(1 for p in _pts if not is_owner_point(p.get("label")))
            _empty = sum(1 for p in _pts if not (p.get("scanner_readings") or []))
            _knn_active_count = 0
            _spatial_active_count = 0
            _pc3 = hass.data.get(DOMAIN, {}).get("presence_coordinator")
            if _pc3:
                _knn_active_count = len(getattr(_pc3, "_knn_position", {}))
                _spatial_active_count = len(getattr(_pc3, "_spatial_position", {}))
            # Collect all scanner source names used in calibration data
            _cal_sources = set()
            for _p in _pts:
                for _r in (_p.get("scanner_readings") or []):
                    if _r.get("source"):
                        _cal_sources.add(_r["source"])

            # Live k-NN diagnostic: pick up to 3 objects with EMA data from the
            # presence coordinator and test them against the calibration store
            _knn_diag = []
            _ema_sources = set()
            if _pc3:
                _ema_dict = getattr(_pc3, "_ema_rssi", {})
                for _ek, _ev in list(_ema_dict.items())[:5]:
                    if getattr(_pc3, "_held_on", False):    # positioning_held_readings: what was heard this poll only
                        _ev = {s: v for s, v in _ev.items() if not (_pc3._silence_miss.get(_ek) or {}).get(s, 0)}
                    _ema_sources.update(_ev.keys())
                    _shared = set(_ev.keys()) & _cal_sources
                    _result = _cal.knn_locate(dict(_ev)) if _shared else None
                    _knn_diag.append({
                        "key": _ek[:40],
                        "ema_scanners": len(_ev),
                        "ema_sources": sorted(list(_ev.keys()))[:5],
                        "shared_with_cal": len(_shared),
                        "knn_result": {
                            "confidence": _result.get("confidence") if _result else None,
                            "room": _result.get("nearest_room") if _result else None,
                            "map_id": (_result.get("map_id") or "")[:20] if _result else None,
                            "k_used": _result.get("k_used") if _result else None,
                            "shared_scanners": _result.get("shared_scanners") if _result else None,
                        } if _result else None,
                    })
            snap["calibration_status"] = {
                "total_points": len(_pts),
                "auto_points": _auto,
                "manual_points": len(_pts) - _auto,
                "empty_points": _empty,
                "maps": len({p.get("map_id") for p in _pts if p.get("map_id")}),
                "scanners": len({r.get("source") for p in _pts for r in (p.get("scanner_readings") or [])}),
                "knn_min_required": 5,
                "knn_active": len(_pts) >= 5,
                "knn_positioned_objects": _knn_active_count,
                "spatial_positioned_objects": _spatial_active_count,
                "store_initialized": True,
                "rf_trained": getattr(_cal, "rf_trained", False),
                # not_used (k-NN is the setting) | training | ready | not_trained
                "rf_state": getattr(_cal, "rf_state", "not_used"),
                "positioning_algorithm": (
                    (hass.data.get(DOMAIN, {}).get(DATA_SETTINGS).data.get("positioning_algorithm", "knn"))
                    if hass.data.get(DOMAIN, {}).get(DATA_SETTINGS) else "knn"
                ),
                "cal_sources": sorted(list(_cal_sources))[:20],
                "ema_sources": sorted(list(_ema_sources))[:20],
                "source_overlap": len(_cal_sources & _ema_sources),
                "knn_diag": _knn_diag,
            }
        else:
            snap["calibration_status"] = {
                "total_points": 0,
                "store_initialized": False,
                "knn_active": False,
                "knn_positioned_objects": 0,
                "spatial_positioned_objects": 0,
            }
    except Exception:
        _quiet_error("snapshot:ws_calibration_status")
        pass

    # (Traceback recorded here, from a panel's request — so nothing was
    # recorded while no PadSpan panel was open, and overnight playback was
    # empty. It records from the presence poll now, which always runs:
    # PresenceCoordinator._async_update_data.)

    # ── Expose suspend status ──────────────────────────────────────────────
    try:
        _pc_sus = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        if _pc_sus:
            snap["suspended"] = _pc_sus.suspended
            if _pc_sus.suspended:
                import time as _time_mod
                if _pc_sus._suspend_permanent:
                    snap["suspend_remaining_s"] = 0  # permanent until unsuspended
                else:
                    _remaining = max(0, _pc_sus._suspend_until - _time_mod.monotonic())
                    snap["suspend_remaining_s"] = round(_remaining)
            # The panel's status dot (views/status_dot.js): positioning's last
            # update failed. Only then; a working house's snapshot is as before.
            if getattr(_pc_sus, "last_update_success", True) is False:
                snap["positioning_failed"] = True
    except Exception:
        _quiet_error("snapshot:ws_suspended")
        pass

    # A linked robot vacuum's spot (vacuum_import.py) — only while the user
    # has its link on; otherwise the snapshot has no such key at all.
    try:
        from .vacuum_import import live_position
        _vac = live_position(hass)
        if _vac:
            snap["vacuum"] = _vac
        # With two robots or more (robot_fleet.py), every robot's spot with its id and name; "vacuum" stays robot 1's
        # for older panels. One robot: no such key.
        from .robot_fleet import snapshot_vacuums, tag_robots
        _vacs = snapshot_vacuums(hass)
        if _vacs is not None:
            snap["vacuums"] = _vacs
        # Each robot's own tag while it rides on it: drawn as the robot, not as a tag beside it.
        tag_robots(hass, [_vac, *(_vacs or [])], (snap.get("objects") or {}).get("list"))
    except Exception:
        _quiet_error("snapshot:ws_vacuum")
        pass

    # Who is followed and who carries what, on each object (mark_followed_and_carried): the panel and the iPhone app go
    # by these, never by matching the keys in the settings, which someone who is not an administrator gets as stand-ins.
    try:
        _mf_st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        mark_followed_and_carried((snap.get("objects") or {}).get("list") or [], (_mf_st.data if _mf_st else None) or {})
    except Exception:  # noqa: BLE001 — the objects as they were
        _quiet_error("snapshot:ws_followed_carried")

    # The slim copy: asked for by a screen with Optimize for scale on (the panels ask only then), or by the PadSpan
    # iPhone app, which draws only the phones and placed things (2026-12-23). Counted as a wall's only with the setting.
    if msg.get("slim"):
        try:
            _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _fol = {str(f).upper() for f in ((_st.data if _st else {}).get("followed_addrs") or []) if f}
            snap = slim_snapshot(snap, _fol)
            if _scale_on(hass):
                from .telemetry import bump  # noqa: PLC0415
                bump(hass, "snapshot_slim_sent")
        except Exception as err:  # noqa: BLE001 — the full one goes instead
            _quiet_error("snapshot:ws_slim")
            _LOGGER.debug("Slim snapshot not made: %s", err)
    # People in building for Live Aboard's people chip and its card (the day's range, the building's timeline), while
    # different people are counted (visitor_log.building_now): the last estimate's, on the read the view already
    # makes, so it needs no read or timer of its own.
    try:
        from .visitor_log import building_now  # noqa: PLC0415
        _bld = building_now(hass, time.time())
        if _bld is not None:
            snap = {**snap, "building": _bld}
    except Exception:  # noqa: BLE001 — the snapshot as it was
        _quiet_error("snapshot:ws_building")
    # A screen Enhanced security trims (the guard, ws_common._KeyGuard): every one polling this build gets one copy.
    _same_build = getattr(type(connection), "trim_same_build", None)
    if _same_build is not None:
        connection.trim_same_build(_build, bool(msg.get("slim")))
    connection.send_result(msg["id"], {"snapshot": snap, "built_s_ago": max(0.0, time.monotonic() - _done),
                                       "build_s": _build_s})
