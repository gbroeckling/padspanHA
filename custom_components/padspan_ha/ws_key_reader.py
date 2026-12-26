# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The iPhone key reader (2026-12-23): a spare iPhone that a visitor's phone pairs with, and a Mac beside it that
reads the pairing's key from the iPhone's Bluetooth log and offers it here. The owner presses "Add a phone"
(key_reader_arm), the visitor pairs, PadSpan offers the new key, the owner names it, picks the person and saves it.
Administrators only, every command.

    padspan_ha/key_reader_hello    {reader_name, version, profile_ok,      the Mac's service, every minute: a reader
                                    profile_expires?}                      seen in the last READER_SEEN_S is listed
    padspan_ha/key_reader_arm      {minutes: 1..30, 10}                    waiting for a phone; {armed_until}
    padspan_ha/key_reader_disarm   {}                                      not waiting any more
    padspan_ha/key_reader_state    {}                                      armed, the readers and the offers, no keys
    padspan_ha/irk_offer           {irk_hex, name_hint?, source,           a key read by a reader, while armed only
                                    reader_name?}
    padspan_ha/irk_offer_save      {offer_id, name, person_entity_id?,     saved as the key reader's steps save one
                                    new_person_name?, follow? (true),      (ws_irk.add_key, ws_objects.set_label,
                                    device_id?}                            ws_settings.add_carried)
    padspan_ha/irk_offer_discard   {offer_id}

Each change of state is the Home Assistant event EVENT ({state: armed, until} / {state: disarmed} / {state: offer,
offer_id, name_hint, matched_count}), which the Mac's service listens for: it taps the reader's "Bluetooth Pairing
Request" only while armed.

The key itself is kept in memory, in its offer only (OFFER_TTL_S, at most OFFERS_MAX), until it is saved into
PadSpan's own key store or dropped. It is in no answer, no event and no log line: an offer goes by its offer_id.
Nothing here runs without the reader: a house without one never arms, and is offered nothing.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    DATA_KEY_READER_PENDING, DATA_SETTINGS, DOMAIN, KEY_READER_PENDING_STORE_KEY, SETTINGS_STORE_KEY, refusal,
)
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable, wrap_store
from .ws_common import id_text, name_text
from .ws_irk import KeyRefused, _looks_like_a_beacon_uuid, add_key, best_key_reading, known_keys
from .ws_objects import set_label
from .ws_settings import add_carried, carries_key

_LOGGER = logging.getLogger(__name__)

EVENT = "padspan_key_reader"
DATA_KEY_READER = "key_reader"
READER_SEEN_S = 180          # a reader is listed while it said hello in the last 3 minutes
READERS_MAX = 5
OFFER_TTL_S = 30 * 60        # an offer not saved in 30 minutes is dropped, its key with it
OFFERS_MAX = 10              # more, and the oldest is dropped
ARM_MINUTES = 10
PERSON = "person"            # Home Assistant's person integration (_people)
# The asks, {tracked key: person.x}: a key whose latest Save picked a person before its phone was heard, whose
# tracker that person gets once PadSpan makes it, while they still carry the key (tracker_made); take_pending_trackers
# takes an ask off. Kept in their own store, so a restart in between keeps them; PENDING_MAX at most. Never in
# settings: they hold phone keys, and settings are what every version sends. Backed up with PadSpan's own stores
# (ws_common._DATA_KEY_MAP). 0.38.378 and before kept them in settings under PENDING_TRACKERS, moved out once at
# start (_moved_from_settings).
PENDING_STORE_KEY = KEY_READER_PENDING_STORE_KEY
PENDING_TRACKERS = "key_reader_person_trackers"
PENDING_MAX = 20
_DATA_PENDING = DATA_KEY_READER_PENDING
BACKUP_SLOT = "key_reader"   # the backup before a save (ws_backup._auto_backup), apart from the shared list
BACKUPS_KEPT = 3



def _now() -> float:
    return time.time()


def _count(hass: HomeAssistant, word: str) -> None:
    """One key reader event in the opt-in report (telemetry.KEY_READER_WORDS), only while it is on; never a key."""
    from .telemetry import bump  # noqa: PLC0415
    bump(hass, "key_reader:" + word)


def _iso(ts: float) -> str:
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    return dt_util.utc_from_timestamp(ts).replace(microsecond=0).isoformat()


def _kr(hass: HomeAssistant) -> dict[str, Any]:
    """This start's key reader state, in memory only: a restart forgets the readers, the offers and being armed."""
    return hass.data.setdefault(DOMAIN, {}).setdefault(
        DATA_KEY_READER, {"armed_until": 0.0, "readers": {}, "offers": {}, "timer": None})


def _armed(kr: dict[str, Any]) -> bool:
    return kr["armed_until"] > _now()


def _drop_old(kr: dict[str, Any]) -> None:
    now = _now()
    for oid in [o for o, rec in kr["offers"].items() if now - rec["at"] > OFFER_TTL_S]:
        kr["offers"].pop(oid, None)
    for name in [n for n, r in kr["readers"].items() if now - r["at"] > READER_SEEN_S]:
        kr["readers"].pop(name, None)


def _fire(hass: HomeAssistant, kind: str, **data: Any) -> None:
    if kind == "armed":
        hass.bus.async_fire(EVENT, {"state": "armed", "until": data["until"]})
    elif kind == "offer":
        hass.bus.async_fire(EVENT, {"state": "offer", "offer_id": data["offer_id"], "name_hint": data["name_hint"],
                                    "matched_count": data["matched_count"]})
    else:
        hass.bus.async_fire(EVENT, {"state": "disarmed"})


def _cancel_timer(kr: dict[str, Any]) -> None:
    timer = kr.get("timer")
    if timer is not None:
        timer.cancel()          # asyncio's TimerHandle: a no-op once it has run
    kr["timer"] = None


def _disarm(hass: HomeAssistant, kr: dict[str, Any]) -> None:
    _cancel_timer(kr)
    kr["armed_until"] = 0.0
    _fire(hass, "disarmed")


def async_stop_key_reader(hass: HomeAssistant) -> None:
    """PadSpan unloaded (__init__.async_unload_entry): its wait for a phone ends with it, its timer cancelled, so no
    "disarmed" from this start reaches the Mac's service after a reload has armed again. Kept in memory only, it is
    gone at the next start anyway."""
    kr = hass.data.get(DOMAIN, {}).get(DATA_KEY_READER)
    if kr:
        _cancel_timer(kr)
        kr["armed_until"] = 0.0


def _arm_state(kr: dict[str, Any]) -> dict[str, Any]:
    armed = _armed(kr)
    return {"armed": armed, "armed_until": _iso(kr["armed_until"]) if armed else None}


@websocket_api.websocket_command({
    "type": "padspan_ha/key_reader_hello",
    vol.Required("reader_name"): vol.All(name_text, vol.Length(min=1, max=64)),
    vol.Required("version"): vol.All(id_text, vol.Length(max=40)),
    vol.Required("profile_ok"): bool,
    vol.Optional("profile_expires"): vol.Any(None, vol.All(id_text, vol.Length(max=40))),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_key_reader_hello(hass: HomeAssistant, connection, msg) -> None:
    """A key reader says it is there (its Mac's service, every minute), with whether its iPhone's Bluetooth logging
    profile is on and when it ends. Answers whether PadSpan is waiting for a phone, for a service that missed the
    event."""
    kr = _kr(hass)
    _drop_old(kr)
    name = msg["reader_name"].strip() or "Key reader"
    if name not in kr["readers"] and len(kr["readers"]) >= READERS_MAX:
        kr["readers"].pop(min(kr["readers"], key=lambda n: kr["readers"][n]["at"]), None)
    kr["readers"][name] = {"at": _now(), "version": msg["version"], "profile_ok": bool(msg["profile_ok"]),
                           "profile_expires": msg.get("profile_expires") or None}
    connection.send_result(msg["id"], _arm_state(kr))


@websocket_api.websocket_command({
    "type": "padspan_ha/key_reader_arm",
    vol.Optional("minutes", default=ARM_MINUTES): vol.All(int, vol.Range(min=1, max=30)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_key_reader_arm(hass: HomeAssistant, connection, msg) -> None:
    """Wait for a phone to pair with the key reader for a few minutes (Add a phone): only then does the reader
    tap its pairing request, and only then is a key it reads offered."""
    kr = _kr(hass)
    minutes = int(msg.get("minutes") or ARM_MINUTES)
    _cancel_timer(kr)
    kr["armed_until"] = _now() + minutes * 60
    until = _iso(kr["armed_until"])

    def _expired() -> None:          # this arming's own timer: a new one, or Disarm, cancels it
        kr["timer"] = None
        kr["armed_until"] = 0.0
        _fire(hass, "disarmed")
    kr["timer"] = hass.loop.call_later(minutes * 60, _expired)
    _fire(hass, "armed", until=until)
    _count(hass, "armed")
    _LOGGER.info("Key reader: waiting for a phone for %d minutes", minutes)
    connection.send_result(msg["id"], {"armed_until": until})


@websocket_api.websocket_command({"type": "padspan_ha/key_reader_disarm"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_key_reader_disarm(hass: HomeAssistant, connection, msg) -> None:
    """Stop waiting for a phone. The keys already offered stay offered."""
    _disarm(hass, _kr(hass))
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command({"type": "padspan_ha/key_reader_state"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_key_reader_state(hass: HomeAssistant, connection, msg) -> None:
    """Whether PadSpan is waiting for a phone, the key readers seen in the last 3 minutes, and the keys offered,
    newest first, each by its offer_id (never the key)."""
    kr = _kr(hass)
    _drop_old(kr)
    now = _now()
    known = await known_keys(hass) if kr["offers"] else {}
    offers = []
    for oid, rec in sorted(kr["offers"].items(), key=lambda kv: -kv[1]["at"]):
        row = {"offer_id": oid, "name_hint": rec["name_hint"], "matched_count": rec["matched_count"],
               "verified": rec["verified"], "age_s": int(now - rec["at"])}
        saved_as = known.get(rec["irk"].hex())
        if saved_as is not None:
            row["already_saved_as"] = saved_as
        offers.append(row)
    readers = [{"reader_name": n, "last_seen_s": int(now - r["at"]), "profile_ok": r["profile_ok"],
                "profile_expires": r["profile_expires"]}
               for n, r in sorted(kr["readers"].items(), key=lambda kv: -kv[1]["at"])]
    connection.send_result(msg["id"], {**_arm_state(kr), "readers": readers, "offers": offers})


@websocket_api.websocket_command({
    "type": "padspan_ha/irk_offer",
    vol.Required("irk_hex"): id_text,
    vol.Optional("name_hint"): vol.Any(None, name_text),
    vol.Required("source"): vol.In(["iphone_reader"]),
    vol.Optional("reader_name"): vol.Any(None, name_text),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_offer(hass: HomeAssistant, connection, msg) -> None:
    """Offer a phone's key a key reader read, while PadSpan waits for a phone: read the way irk_validate reads one
    (best_key_reading), kept in memory until it is saved or dropped. The same key again is the same offer."""
    kr = _kr(hass)
    _drop_old(kr)
    if not _armed(kr):
        _count(hass, "offer_refused_not_armed")
        connection.send_error(msg["id"], "not_armed", "PadSpan is not waiting for a phone: press Add a phone first.")
        return
    best = best_key_reading(hass, msg["irk_hex"])
    if best is None:
        _count(hass, "offer_refused_invalid")
        connection.send_error(msg["id"], "invalid", "Could not parse IRK. Enter 32 hex chars or base64.")
        return
    irk, matched = best["irk_bytes"], len(best["matched"])
    if not matched:
        beacon = _looks_like_a_beacon_uuid(hass, irk)
        if beacon:
            _count(hass, "offer_refused_not_an_irk")
            connection.send_error(msg["id"], "not_an_irk", beacon)
            return
    name_hint = str(msg.get("name_hint") or "").strip()[:64]
    same = {irk, bytes(reversed(irk))}
    oid = next((o for o, rec in kr["offers"].items() if rec["irk"] in same), None)
    if oid is None:
        if len(kr["offers"]) >= OFFERS_MAX:
            kr["offers"].pop(min(kr["offers"], key=lambda o: kr["offers"][o]["at"]), None)
        oid = "offer_" + secrets.token_hex(6)
    kr["offers"][oid] = {"irk": irk, "name_hint": name_hint, "matched_count": matched, "verified": matched > 0,
                         "at": _now()}
    saved_as = (await known_keys(hass)).get(irk.hex())
    _fire(hass, "offer", offer_id=oid, name_hint=name_hint, matched_count=matched)
    _count(hass, "offer_verified" if matched > 0 else "offer")
    _LOGGER.info("Key reader: a phone's key offered by %s (%d rotating addresses match it)",
                 str(msg.get("reader_name") or "a key reader")[:64], matched)
    connection.send_result(msg["id"], {"offer_id": oid, "matched_count": matched, "verified": matched > 0,
                                       **({"already_saved_as": saved_as} if saved_as is not None else {})})


def _people(hass: HomeAssistant) -> Any:
    """Home Assistant's own list of the people made in its UI (the person integration's storage collection), or None
    without it. Home Assistant 2026.12 keeps it as PersonData(entity_component, storage_collection, yaml_collection);
    older versions as the tuple (yaml_collection, storage_collection, entity_component)."""
    data = hass.data.get(PERSON)
    if isinstance(data, tuple):
        return data[1] if len(data) > 1 else None
    return getattr(data, "storage_collection", None)


def _tracker_now(hass: HomeAssistant, key: str) -> str | None:
    """PadSpan's tracker for a named key (device_tracker.py), when it is made: at the first poll that hears its
    phone. None before, or with trackers off (Settings → Home Assistant entities)."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from .device_tracker import tracker_of  # noqa: PLC0415
    coordinator = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    obj = (getattr(coordinator, "data", None) or {}).get(key)
    reg = er.async_get(hass)
    return tracker_of(hass, key, obj if isinstance(obj, dict) else {},
                      lambda uid: reg.async_get_entity_id("device_tracker", DOMAIN, uid))


def _trackers_on(hass: HomeAssistant) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return bool(((st.data or {}) if st else {}).get("ha_entity_tracker_enabled", True))


async def _add_tracker(hass: HomeAssistant, person: str, tracker: str) -> bool:
    """PadSpan's own tracker added to a person made in Home Assistant's UI, every tracker the person had kept.
    A person from YAML, or one gone, can't be changed here. Whether the person now has it."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    people = _people(hass)
    entry = er.async_get(hass).async_get(person)
    item = (people.data.get(entry.unique_id) if people is not None and entry is not None
            and getattr(entry, "platform", None) == PERSON else None)
    if not isinstance(item, dict):
        return False
    trackers = [str(t) for t in item.get("device_trackers") or []]
    if tracker in trackers:
        return True
    try:
        await people.async_update_item(entry.unique_id, {"device_trackers": [*trackers, tracker]})
    except Exception as err:  # noqa: BLE001 — the key is saved; the tracker is said not to be given
        _LOGGER.warning("Key reader: Home Assistant could not give %s its tracker: %s", person, err)
        return False
    return True


def _asks_of(value: Any) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items() if k and v} if isinstance(value, dict) else {}


class _Pending:
    """The asks as this start holds them, from their own store (PENDING_STORE_KEY), loaded once (_pending).
    `readable` is False when their file could not be read: then none is asked for or written this start, and the file
    is left as it is (safe_store). `.data` is what a backup saves and a restore replaces (ws_common._DATA_KEY_MAP):
    none before the file is read, or when it could not be, so a backup reads the file itself then (and says so when
    it cannot) rather than keep an empty list for it. `lock` is held while they are read, and while one is changed
    and saved (async_change), and a restore holds it while it writes them (ws_backup._store_lock): a change never
    lands under another."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.store = wrap_store(Store(hass, 1, PENDING_STORE_KEY), hass, "key_reader_pending")
        self.asks: dict[str, str] = {}
        self.loaded = False
        self.readable = True
        self.lock = asyncio.Lock()

    @property
    def data(self) -> dict[str, str]:
        if not (self.loaded and self.readable):
            raise AttributeError("data")
        return self.asks

    @data.setter
    def data(self, value: Any) -> None:          # a restore wrote its file: these are the asks now
        self.asks, self.loaded, self.readable = _asks_of(value), True, True

    async def _save(self, asks: dict[str, str]) -> bool:
        """These asks from now on, saved; `lock` held. Whether the file holds them (safe_store)."""
        self.asks = asks
        return await self.store.async_save(dict(asks))

    async def async_change(self, change: Any) -> bool:
        """The asks as `change` makes them from the ones held now, saved, under `lock`."""
        async with self.lock:
            return await self._save(change(dict(self.asks)))


async def _pending(hass: HomeAssistant) -> _Pending:
    """This install's asks, read from their store the first time anything asks (at start, async_load_pending, or a
    tracker made before that), with any 0.38.378 and before left in settings moved in."""
    dom = hass.data.setdefault(DOMAIN, {})
    p = dom.get(_DATA_PENDING)
    if p is None:
        p = dom[_DATA_PENDING] = _Pending(hass)
    if p.loaded:
        return p
    async with p.lock:
        if p.loaded:
            return p
        try:
            raw = await async_load_readable(p.store, lambda d: isinstance(d, dict))
        except Exception as err:  # noqa: BLE001 — safe_store said why; the file stays as it is
            _LOGGER.warning("Key reader: the asks waiting for a tracker could not be read (%s): none this start",
                            type(err).__name__)
            p.readable, p.loaded = False, True
            return p
        p.asks = _asks_of(raw)
        p.loaded = True
        await _moved_from_settings(hass, p)
    return p


async def _moved_from_settings(hass: HomeAssistant, p: _Pending) -> None:
    """The asks 0.38.378 and before kept in settings (PENDING_TRACKERS), moved into their own store and then taken
    out of settings, once; `p.lock` held. Saved there first: a save that fails leaves them in settings, moved at the
    next start. For a key in both, the one in settings is kept: settings still holding an ask after this version ran
    means an older version wrote it since, the latest Save (going back to 0.38.378 and saving the phone again). The
    one way it is not: this version's own move whose settings write failed, then a Save of the same key here.

    The settings are read again once the asks are saved, and only that key is taken out: anything saved in settings
    while this waited (a stamp at start, the panel, a key reader Save) stays. Taken out only while it still holds what
    was moved; anything else there is left for the next start."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    data = getattr(st, "data", None)
    if not isinstance(data, dict) or PENDING_TRACKERS not in data:
        return
    old = data.get(PENDING_TRACKERS)
    moved = _asks_of(old)
    asks = {**p.asks, **moved}
    if asks != p.asks and not await p._save(asks):
        return
    now = getattr(st, "data", None)
    if not isinstance(now, dict) or now.get(PENDING_TRACKERS) != old:
        return
    st.data = {k: v for k, v in now.items() if k != PENDING_TRACKERS}
    await st.async_set()
    if moved:
        _LOGGER.info("Key reader: %d ask(s) waiting for a tracker moved out of settings into their own file", len(moved))


async def async_load_pending(hass: HomeAssistant) -> None:
    """At start (__init__._background_init): the asks read, and moved out of settings if an older version left
    them there."""
    await _pending(hass)


async def async_clear_pending(hass: HomeAssistant) -> bool:
    """Every ask goes, the file's too (only a file that exists is written, and one that could not be read is written
    over): a factory reset. True when a file was emptied, False when there is none; raises when the file is there and
    could not be emptied (the save did not reach the disk, safe_store), so the reset says so."""
    from .ws_common import _store_file_written  # noqa: PLC0415
    dom = hass.data.setdefault(DOMAIN, {})
    p = dom.get(_DATA_PENDING)
    if p is None:
        p = dom[_DATA_PENDING] = _Pending(hass)
    async with p.lock:
        p.asks, p.loaded, p.readable = {}, True, True
        if not await _store_file_written(hass, PENDING_STORE_KEY):
            return False
        if not await p._save({}):
            raise OSError("the key reader's asks waiting for a tracker could not be emptied")
    return True


async def take_pending_trackers(hass: HomeAssistant, keys: list[str]) -> dict[str, str]:
    """The asks a Save left for these tracked keys, taken off the list: {key: person} of those there were. An ask goes
    once it is done (tracker_made), when a later Save of its key decides anew, whoever that one picks
    (irk_offer_save: the latest Save decides), and with its key from PadSpan's key store (ws_irk.ws_irk_remove).
    Nothing is written when none of them is asked for, so a house that never saved a key so sees no change."""
    p = await _pending(hass)
    if not p.readable or not p.asks:
        return {}
    gone = {str(k or "").lower() for k in keys}
    taken: dict[str, str] = {}

    def _take(asks: dict[str, str]) -> dict[str, str]:
        taken.update({k: v for k, v in asks.items() if k in gone})
        return {k: v for k, v in asks.items() if k not in gone}
    if any(k in gone for k in p.asks):
        await p.async_change(_take)
    return taken


async def tracker_made(hass: HomeAssistant, key: str, tracker: str) -> None:
    """A tracker PadSpan made (device_tracker.py, as Home Assistant adds it): when the owner's latest Save of its key
    from the key reader picked a person before its phone was heard (irk_offer_save, the asks), that person
    gets it now, once, if they still carry the key (who carries what, ws_settings.carries_key): given to someone else
    since, taken off them, or the person renamed or deleted, and nobody gets it. Nothing for any other tracker, or on
    a house that never saved a key so."""
    if not tracker:
        return
    key = str(key or "").lower()
    try:
        person = (await take_pending_trackers(hass, [key])).get(key)
        if person and carries_key(hass, str(person), key) and not await _add_tracker(hass, str(person), tracker):
            _LOGGER.warning("Key reader: %s could not be given its tracker %s", person, tracker)
        elif person and carries_key(hass, str(person), key):
            _count(hass, "tracker_given")
    except Exception:  # noqa: BLE001 — never in the way of the tracker itself
        _quiet_error("key_reader:tracker_made")


async def _give_tracker(hass: HomeAssistant, person: str, key: str) -> str:
    """The saved key's tracker for the person: "added" now when PadSpan has made it already, "when_heard" when it
    is made later (tracker_made, as Home Assistant adds it, which gives it only while the person carries the key),
    "" when it can't be (trackers off, a person from YAML, the person not carrying the key, Home Assistant refused).
    Only "when_heard" leaves an ask, this Save's: irk_offer_save took any earlier one off."""
    tracker = _tracker_now(hass, key)
    if tracker:
        return "added" if await _add_tracker(hass, person, tracker) else ""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    people = _people(hass)
    if not st or not _trackers_on(hass) or people is None or not carries_key(hass, person, key):
        return ""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    entry = er.async_get(hass).async_get(person)
    if entry is None or getattr(entry, "platform", None) != PERSON or entry.unique_id not in people.data:
        return ""
    p = await _pending(hass)
    if not p.readable:
        return ""

    def _ask(asks: dict[str, str]) -> dict[str, str]:
        while len(asks) >= PENDING_MAX:
            asks.pop(next(iter(asks)))
        return {**asks, key: person}
    await p.async_change(_ask)
    return "when_heard"


@websocket_api.websocket_command({
    "type": "padspan_ha/irk_offer_save",
    vol.Required("offer_id"): id_text,
    vol.Required("name"): name_text,
    vol.Optional("person_entity_id"): vol.Any(None, id_text),
    vol.Optional("new_person_name"): vol.Any(None, name_text),
    vol.Optional("follow", default=True): bool,
    # The phone it is for, by its Home Assistant device id: sent only by the panel's key reader steps opened from
    # that phone's own row (irk_add's device_id).
    vol.Optional("device_id"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_offer_save(hass: HomeAssistant, connection, msg) -> None:
    """Save an offered key as the key reader's steps save one, after a backup of PadSpan's settings (the key store):
    into PadSpan's key store (ws_irk.add_key, the one save irk_add makes; a key it already has is not added again),
    named (set_label, object_label_set's), and given to the person picked or made now (add_carried, the steps'
    linkKey), whose Home Assistant person gets its tracker, now or once its phone is heard (_give_tracker). Saved as
    the steps' "Save unverified" saves one: the key came from a pairing, not typed, and the offer said whether it is
    heard now."""
    kr = _kr(hass)
    _drop_old(kr)
    offer = kr["offers"].get(msg["offer_id"])
    if offer is None:
        connection.send_error(msg["id"], "not_found",
                              "That key is no longer offered: it was saved, dropped, or waited longer than 30 minutes.")
        return
    person = str(msg.get("person_entity_id") or "").strip()
    new_person = str(msg.get("new_person_name") or "").strip()
    if person and new_person:
        connection.send_error(msg["id"], "invalid", "Pick a person or name a new one, not both.")
        return
    if person and (not person.startswith("person.") or hass.states.get(person) is None):
        connection.send_error(msg["id"], "person_not_found",
                              **refusal("{person} is not a person in Home Assistant.", person=person))
        return
    name = str(msg["name"]).strip()
    if not name:
        connection.send_error(msg["id"], "invalid", "Give the phone a name.")
        return
    from .ws_backup import _auto_backup  # noqa: PLC0415
    if not await _auto_backup(hass, "Before saving a phone's key from the key reader", [SETTINGS_STORE_KEY, PENDING_STORE_KEY],
                              slot=BACKUP_SLOT, slot_keep=BACKUPS_KEPT):
        _count(hass, "save_backup_failed")
        connection.send_error(msg["id"], "backup_failed",
                              "PadSpan could not take its backup first, so nothing was saved. Try again.")
        return
    try:
        saved = await add_key(hass, name, offer["irk"].hex(), force=True, device_id=str(msg.get("device_id") or ""),
                              follow=bool(msg.get("follow", True)), again=True, via="key_reader")
    except KeyRefused as refused:
        _count(hass, "save_refused")
        connection.send_error(msg["id"], refused.code, *refused.args, **refused.kwargs)
        return
    kr["offers"].pop(msg["offer_id"], None)
    _count(hass, "saved_again" if saved.get("already") else "saved")
    key = saved["canonical_id"]
    # The latest Save of a key decides who gets its tracker: an ask an earlier Save left goes, whatever this one picks
    # (nobody, or a person whose tracker is added now or can't be), and _give_tracker leaves one only for this Save's
    # person, while the tracker is not made yet.
    await take_pending_trackers(hass, [key])
    could_not: list[str] = []
    labelled = await set_label(hass, key, name)
    if labelled.get("ok") is False:
        could_not.append("name")
    tracker = ""
    if new_person:
        # A new Home Assistant person, made on the owner's Save (tests/test_never_touches_others.py OTHER).
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        people = _people(hass)
        try:
            if people is not None:
                item = await people.async_create_item({"name": new_person, "device_trackers": []})
                person = er.async_get(hass).async_get_entity_id("person", PERSON, item["id"]) or ""
        except Exception as err:  # noqa: BLE001 — the key is saved; the person is said not to be
            _LOGGER.warning("Key reader: Home Assistant could not make the person '%s': %s", new_person, err)
            person = ""
        if not person:
            could_not.append("person")
        else:
            _count(hass, "person_new")
    if person:
        if key not in ((await add_carried(hass, person, key)) or {}).get(person, []):
            could_not.append("carries")
        tracker = await _give_tracker(hass, person, key)
        _count(hass, {"added": "tracker_now", "when_heard": "tracker_later"}.get(tracker, "tracker_none"))
        if not tracker:
            could_not.append("tracker")
    _LOGGER.info("Key reader: a phone's key saved as '%s'%s", name, " (already kept)" if saved.get("already") else "")
    connection.send_result(msg["id"], {"saved_as": name, "padspan_id": str(labelled.get("padspan_id") or ""),
                                       "person_entity_id": person or None, "verified": bool(saved.get("verified")),
                                       "already": bool(saved.get("already")), "tracker": tracker,
                                       "could_not": could_not})


@websocket_api.websocket_command({
    "type": "padspan_ha/irk_offer_discard",
    vol.Required("offer_id"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_offer_discard(hass: HomeAssistant, connection, msg) -> None:
    """Drop an offered key, its key with it. One already gone is not an error."""
    gone = _kr(hass)["offers"].pop(msg["offer_id"], None)
    connection.send_result(msg["id"], {"discarded": gone is not None})


WS_COMMANDS = (ws_key_reader_hello, ws_key_reader_arm, ws_key_reader_disarm, ws_key_reader_state, ws_irk_offer,
               ws_irk_offer_save, ws_irk_offer_discard)
