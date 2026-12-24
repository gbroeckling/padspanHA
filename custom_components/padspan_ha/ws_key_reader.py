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

from .const import DATA_SETTINGS, DOMAIN, refusal
from .ws_common import id_text, name_text
from .ws_irk import KeyRefused, _looks_like_a_beacon_uuid, add_key, best_key_reading, known_keys
from .ws_objects import set_label
from .ws_settings import add_carried

_LOGGER = logging.getLogger(__name__)

EVENT = "padspan_key_reader"
DATA_KEY_READER = "key_reader"
READER_SEEN_S = 180          # a reader is listed while it said hello in the last 3 minutes
READERS_MAX = 5
OFFER_TTL_S = 30 * 60        # an offer not saved in 30 minutes is dropped, its key with it
OFFERS_MAX = 10              # more, and the oldest is dropped
ARM_MINUTES = 10
TRACKER_WAIT_S = 20.0        # a saved key's tracker is made at the next poll or two (device_tracker.py)
PERSON = "person"            # Home Assistant's person integration: hass.data[PERSON] = (yaml, storage, component)



def _now() -> float:
    return time.time()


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
        connection.send_error(msg["id"], "not_armed", "PadSpan is not waiting for a phone: press Add a phone first.")
        return
    best = best_key_reading(hass, msg["irk_hex"])
    if best is None:
        connection.send_error(msg["id"], "invalid", "Could not parse IRK. Enter 32 hex chars or base64.")
        return
    irk, matched = best["irk_bytes"], len(best["matched"])
    if not matched:
        beacon = _looks_like_a_beacon_uuid(hass, irk)
        if beacon:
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
    _LOGGER.info("Key reader: a phone's key offered by %s (%d rotating addresses match it)",
                 str(msg.get("reader_name") or "a key reader")[:64], matched)
    connection.send_result(msg["id"], {"offer_id": oid, "matched_count": matched, "verified": matched > 0,
                                       **({"already_saved_as": saved_as} if saved_as is not None else {})})


async def _tracker_of_key(hass: HomeAssistant, key: str) -> str | None:
    """The tracker PadSpan makes for a named key (device_tracker.py), waited for: it is made at the next poll or
    two after the key is named, when its phone is heard. None when it is not there in TRACKER_WAIT_S, or trackers are
    off (Settings → Home Assistant entities)."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from .device_tracker import tracker_of  # noqa: PLC0415
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not ((st.data or {}) if st else {}).get("ha_entity_tracker_enabled", True):
        return None
    give_up = _now() + TRACKER_WAIT_S
    while True:
        coordinator = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        obj = (getattr(coordinator, "data", None) or {}).get(key)
        reg = er.async_get(hass)
        found = tracker_of(hass, key, obj if isinstance(obj, dict) else {},
                           lambda uid: reg.async_get_entity_id("device_tracker", DOMAIN, uid))
        if found or _now() >= give_up:
            return found
        await asyncio.sleep(1)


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
    """Save an offered key as the key reader's steps save one: into PadSpan's key store (ws_irk.add_key, the one
    save irk_add makes), named (set_label, object_label_set's), and given to the person picked or made now
    (add_carried, the steps' linkKey), whose Home Assistant person then has its tracker. Saved as the steps' "Save
    unverified" saves one: the key came from a pairing, not typed, and the offer said whether it is heard now."""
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
    try:
        saved = await add_key(hass, name, offer["irk"].hex(), force=True, device_id=str(msg.get("device_id") or ""),
                              follow=bool(msg.get("follow", True)))
    except KeyRefused as refused:
        connection.send_error(msg["id"], refused.code, *refused.args, **refused.kwargs)
        return
    kr["offers"].pop(msg["offer_id"], None)
    key = saved["canonical_id"]
    could_not: list[str] = []
    labelled = await set_label(hass, key, name)
    if labelled.get("ok") is False:
        could_not.append("name")
    people = hass.data.get(PERSON)
    people = people[1] if isinstance(people, tuple) and len(people) > 1 else None   # the storage collection
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    if new_person:
        # A new Home Assistant person, made on the owner's Save (tests/test_never_touches_others.py OTHER).
        try:
            if people is not None:
                item = await people.async_create_item({"name": new_person, "device_trackers": []})
                person = er.async_get(hass).async_get_entity_id("person", PERSON, item["id"]) or ""
        except Exception as err:  # noqa: BLE001 — the key is saved; the person is said not to be
            _LOGGER.warning("Key reader: Home Assistant could not make the person '%s': %s", new_person, err)
            person = ""
        if not person:
            could_not.append("person")
    if person:
        if not await add_carried(hass, person, key):
            could_not.append("carries")
        tracker = await _tracker_of_key(hass, key)
        entry = er.async_get(hass).async_get(person)
        item = (people.data.get(entry.unique_id) if people is not None and entry is not None
                and getattr(entry, "platform", None) == PERSON else None)
        if tracker and isinstance(item, dict):
            # Its tracker added to that person's, on the owner's Save; a person from YAML can't be changed here.
            trackers = [str(t) for t in item.get("device_trackers") or []]
            if tracker not in trackers:
                try:
                    await people.async_update_item(entry.unique_id, {"device_trackers": [*trackers, tracker]})
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Key reader: Home Assistant could not give %s its tracker: %s", person, err)
                    could_not.append("tracker")
        else:
            could_not.append("tracker")
    _LOGGER.info("Key reader: a phone's key saved as '%s'", name)
    connection.send_result(msg["id"], {"saved_as": name, "padspan_id": str(labelled.get("padspan_id") or ""),
                                       "person_entity_id": person, "verified": bool(saved.get("verified")),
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
