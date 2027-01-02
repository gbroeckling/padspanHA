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
    padspan_ha/key_reader_arm      {minutes: 1..30, 10, board_id?}         waiting for a phone; {armed_until, board?}
    padspan_ha/key_reader_disarm   {}                                      not waiting any more
    padspan_ha/key_reader_state    {}                                      armed, the readers, the boards and the
                                                                           offers, no keys
    padspan_ha/irk_offer           {irk_hex, name_hint?, source,           a key read by a reader, while armed only
                                    reader_name?}
    padspan_ha/irk_offer_text      {text}                                  a key pasted from anywhere (the Mac's
                                                                           Keychain text too), armed or not
    padspan_ha/irk_offer_save      {offer_id, name, person_entity_id?,     saved as the key reader's steps save one
                                    new_person_name?, follow? (true),      (ws_irk.add_key, ws_objects.set_label,
                                    device_id?}                            ws_settings.add_carried)
    padspan_ha/irk_offer_discard   {offer_id}

Each change of state is the Home Assistant event EVENT ({state: armed, until} / {state: disarmed} / {state: offer,
offer_id, name_hint, matched_count} / {state: no_irk, board_id}), which the Mac's service listens for: it taps the
reader's "Bluetooth Pairing Request" only while armed.

An irk-capture ESP32 in Home Assistant (ws_irk._irk_capture_devices) is a key reader too (2026-12-29): armed with its
board_id, PadSpan readies the board (its BLE Profile to Heart Sensor, its advertising on, a new identity), watches its
Status and IRK entities and offers each key it captures, gives it a new identity after each phone, and on disarm puts
back what it changed (one put-back a board, which the board's next arming takes over). Only during an arming the owner
started with that board, or its put-back; never another board, never otherwise.

The key itself is kept in memory, in its offer only (OFFER_TTL_S, at most OFFERS_MAX), until it is saved into
PadSpan's own key store or dropped. It is in no answer, no event and no log line: an offer goes by its offer_id.
Nothing here runs without a reader: a house without one never arms, and is offered nothing but what the owner pastes.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import (
    DATA_KEY_READER_PENDING, DATA_SETTINGS, DOMAIN, KEY_READER_PENDING_STORE_KEY, SETTINGS_STORE_KEY, refusal,
)
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable, wrap_store
from .ws_common import id_text, name_text
from .ws_irk import KeyRefused, _irk_capture_devices, _looks_like_a_beacon_uuid, add_key, best_key_reading, known_keys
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
# A board (an irk-capture ESP32) as the key reader: the profile a phone pairs with, the wait for the board to come back
# after a profile change reboots it, and how long one service call to it may take.
BOARD_PROFILE = "Heart Sensor"
BOARD_RESTART_S = 90
BOARD_CALL_S = 15
BOARD_NAME_S = 10            # after Refresh BLE Identity: the wait for the board's new name to show in Home Assistant
BOARD_STOP_S = 15            # Home Assistant stopping: a put-back gets this long at most, within the 20 s it gives its
                             # shutdown jobs (core.STOPPING_STAGE_SHUTDOWN_TIMEOUT), which the put-back is one of
TEXT_MAX = 8000              # irk_offer_text: the Mac's Keychain text is about 1 kB


def _now() -> float:
    return time.time()


def _count(hass: HomeAssistant, word: str) -> None:
    """One key reader event in the opt-in report (telemetry.KEY_READER_WORDS), only while it is on; never a key."""
    from .telemetry import bump  # noqa: PLC0415
    bump(hass, "key_reader:" + word)


async def _save_counts(hass: HomeAssistant) -> None:
    """The opt-in report's counts written now, and waited for (telemetry.async_save_counters_now): what was counted as
    Home Assistant stops, which the usual save, a while after a count, never reaches."""
    from .telemetry import async_save_counters_now  # noqa: PLC0415
    await async_save_counters_now(hass)


def _iso(ts: float) -> str:
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    return dt_util.utc_from_timestamp(ts).replace(microsecond=0).isoformat()


def _kr(hass: HomeAssistant) -> dict[str, Any]:
    """This start's key reader state, in memory only: a restart forgets the readers, the offers and being armed.
    `board` is the board armed now (_Board), or None; `put_back`: {board_id: the _Board of an arming that ended with
    something still to put back} (_put_back), one a board; `stop_job`: Home Assistant's stop is waited on by PadSpan's
    shutdown job, added once (async_setup_key_reader); `stopping`: Home Assistant is stopping."""
    return hass.data.setdefault(DOMAIN, {}).setdefault(
        DATA_KEY_READER, {"armed_until": 0.0, "readers": {}, "offers": {}, "timer": None, "board": None,
                          "put_back": {}, "stop_job": False, "stopping": False})


def _put_backs(kr: dict[str, Any]) -> dict[str, Any]:
    return kr.setdefault("put_back", {})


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
                                    "matched_count": data["matched_count"], "source": data["source"],
                                    "board_id": data["board_id"]})
    elif kind == "no_irk":
        hass.bus.async_fire(EVENT, {"state": "no_irk", "board_id": data["board_id"]})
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
    _end_board(hass, kr)
    _retry_put_backs(hass, kr)
    _fire(hass, "disarmed")


def async_setup_key_reader(hass: HomeAssistant) -> None:
    """PadSpan set up (__init__.async_setup, before its commands can arm a board): Home Assistant's stop waited on by
    one shutdown job (hass.async_add_shutdown_job), which Home Assistant runs and waits for before it fires
    homeassistant_stop, while every integration still runs (_stopping). Added once: the key reader's state outlives a
    reload of PadSpan, and the job is never taken off. It runs from inside Home Assistant's loop over its list of jobs,
    where taking one off would skip the next. With no board armed and no put-back running, it only marks the stop, so a
    board armed later in the stop is refused."""
    kr = _kr(hass)
    if kr.get("stop_job"):
        return

    async def _job() -> None:
        await _stopping(hass, _kr(hass))
    hass.async_add_shutdown_job(HassJob(_job, "padspan_ha key reader put-back at stop"))
    kr["stop_job"] = True


def async_stop_key_reader(hass: HomeAssistant) -> None:
    """PadSpan unloaded (__init__.async_unload_entry): its wait for a phone ends with it, its timer cancelled, so no
    "disarmed" from this start reaches the Mac's service after a reload has armed again. Kept in memory only, it is
    gone at the next start anyway. A board armed now is watched no more and gets back what PadSpan changed."""
    kr = hass.data.get(DOMAIN, {}).get(DATA_KEY_READER)
    if kr:
        _cancel_timer(kr)
        kr["armed_until"] = 0.0
        _end_board(hass, kr)


def _arm_state(kr: dict[str, Any]) -> dict[str, Any]:
    armed = _armed(kr)
    return {"armed": armed, "armed_until": _iso(kr["armed_until"]) if armed else None}


# ── a board (an irk-capture ESP32) as the key reader ──────────────────────────

class _Board:
    """The board armed now, for this arming only (kr["board"]), then, while anything is left to put back, its put-back
    (kr["put_back"]): what PadSpan changed on it, to put back at the end. `profile_was`: the board's own profile, the
    one it showed when PadSpan chose Heart Sensor, owed back only while the board still shows Heart Sensor (any other
    profile it shows is its own again: put back, or chosen since by the owner); `advertising_was_off`: its advertising
    was off before PadSpan's first change (PadSpan's switch, or the reboot of a profile change, turns it on:
    start_on_boot); each taken off once it is put back, so what is left is what is still owed. `reboot`: a restart
    PadSpan caused, watched until the board is seen back (_reboot); `task`: its put-back while it runs, with its time
    limit `limit`; `taken`: the key last offered from it, so one capture is one offer; `busy`: its steps running now
    (_prepare, each _refresh and each _after_phone), while which it is `preparing`: not ready for a phone, nor its name
    current; `result`: what came of the last phone, {kind, at, ble_name}, kept until the next phone connects, so a short
    Status ("no_irk" before the new identity's "advertising") is not missed between two polls; `tasks`: its steps in the
    background, cancelled when its arming ends, so nothing is pressed after it or while it is put back (_end_board)."""

    def __init__(self, board: dict[str, Any]) -> None:
        self.board_id: str = board["board_id"]
        self.name: str = board["name"]
        self.ents: dict[str, str] = dict(board["entities"])
        self.taken: bytes | None = board["irk_bytes"]       # a key it held before this arming is not offered
        self.busy = 1                                       # _prepare, started with it (_start_board)
        self.result: dict[str, Any] | None = None
        self.problem = ""
        self.profile_was: str | None = None
        self.advertising_was_off = False
        self.reboot: _Watch | None = None
        self.task: Any = None
        self.limit: Any = None
        self.unsub: Any = None
        self.tasks: set[Any] = set()

    def take_over(self, old: _Board) -> None:
        """The board's unfinished put-back (old, an earlier arming of it) taken over by this arming, never refused as
        offline: stopped, what the board had before PadSpan's first change carried over, so this arming's own end puts
        back the board's own profile and advertising (never "Heart Sensor"), and a restart the put-back started is
        waited for by this arming (_prepare). A put-back that failed (_put_back) is carried over the same way."""
        self.profile_was, self.advertising_was_off = old.profile_was, old.advertising_was_off
        self.reboot, old.reboot = old.reboot, None
        task, old.task = old.task, None
        if task is not None and not task.done():
            task.cancel()


def _state(hass: HomeAssistant, eid: str | None) -> str | None:
    st = hass.states.get(eid) if eid else None
    return None if st is None else str(st.state)


def _available(hass: HomeAssistant, eid: str | None) -> bool:
    """Whether Home Assistant has the entity and it is available: a service call to any other is dropped unsaid."""
    return bool(eid) and _state(hass, eid) not in (None, "unavailable")


def _presence(ents: dict[str, str]) -> str | None:
    """The entity a board's being there is read from, through a restart too: its Status, else (older firmware) its BLE
    Profile select, else its IRK sensor. Every entity of an ESPHome device goes unavailable with it."""
    return ents.get("status") or ents.get("profile") or ents.get("irk")


def _online(hass: HomeAssistant, ents: dict[str, str]) -> bool:
    """Whether the board is there: its Status available; on firmware with no Status entity, any of its entities."""
    if ents.get("status"):
        return _available(hass, ents["status"])
    return any(_available(hass, e) for e in ents.values())


def _ble_name(hass: HomeAssistant, eid: str | None) -> str | None:
    """The name a board advertises (its BLE Device Name), or None when it has none to say."""
    name = _state(hass, eid)
    return name if name not in (None, "", "unknown", "unavailable") else None


def _profile_owed(hass: HomeAssistant, sess: _Board) -> bool:
    """Whether the board's own profile is still to be put back: only while the board shows Heart Sensor, or can't say
    (away, unknown). Any other profile it shows is its own: put back already, or chosen since by the owner."""
    return sess.profile_was is not None and _state(hass, sess.ents.get("profile")) in (
        None, "unknown", "unavailable", BOARD_PROFILE)


def _advertising_owed(hass: HomeAssistant, sess: _Board) -> bool:
    """Whether its advertising is still to be turned off: it was off before PadSpan's first change, and the board does
    not show it off now."""
    return sess.advertising_was_off and _state(hass, sess.ents.get("advertising")) != "off"


def _board_row(hass: HomeAssistant, kr: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    """A board as key_reader_state lists it: what the panel and the app show and arm it by; never its key. A board
    with no Status entity (older firmware) says its status from its advertising switch, as the firmware's own Status
    does when no phone is connected: advertising, idle, or unknown without that switch too. A board PadSpan itself is
    restarting (its arming's profile change, or its put-back's) is "restarting" and online, so the panel and the app
    offer it, until it is seen back or BOARD_RESTART_S has passed without it (then offline, as any board away). A
    put-back that failed is the problem "restore" while the board still shows what it would change (_put_back)."""
    ents = board["entities"]
    sess = kr.get("board")
    sess = sess if sess is not None and sess.board_id == board["board_id"] else None
    owed = _put_backs(kr).get(board["board_id"])
    restarting = (sess or owed) is not None and (sess or owed).reboot is not None
    online = restarting or _online(hass, ents)
    seen = hass.states.get(_presence(ents)) if not online and _presence(ents) else None
    since = getattr(seen, "last_changed", None)
    advertising = _state(hass, ents.get("advertising"))
    if restarting:
        status = "restarting"
    elif not online:
        status = "offline"
    elif ents.get("status"):
        status = str(_state(hass, ents["status"]))
    else:
        status = {"on": "advertising", "off": "idle"}.get(str(advertising), "unknown")
    return {
        "board_id": board["board_id"], "name": board["name"],
        "ble_name": _ble_name(hass, ents.get("ble_name")),
        "online": online,
        "status": status,
        "profile": board["profile"],
        "advertising": True if advertising == "on" else False if advertising == "off" else None,
        "preparing": bool(sess is not None and sess.busy > 0),
        "offline_since": since.replace(microsecond=0).isoformat() if hasattr(since, "isoformat") else None,
        "problem": (sess.problem or None) if sess is not None else
                   "restore" if owed is not None and owed.task is None and (
                       _profile_owed(hass, owed) or _advertising_owed(hass, owed)) else None,
        "result": dict(sess.result) if sess is not None and sess.result is not None else None,
    }


def _track(hass: HomeAssistant, entity_ids: list[str], cb: Any) -> Any:
    from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415
    return async_track_state_change_event(hass, entity_ids, cb)


def _background(hass: HomeAssistant, coro: Any) -> Any:
    """An armed board's steps run apart from the command that started them (its answer is sent at once), and never
    hold up Home Assistant's stop (which ends the arming: _stopping). Its put-back is not one of these (_put_back)."""
    return hass.async_create_background_task(coro, "padspan_ha key reader board")


def _board_task(hass: HomeAssistant, sess: _Board, coro: Any) -> Any:
    """One of the armed board's steps in the background, kept with it (sess.tasks) until it ends."""
    task = _background(hass, coro)
    sess.tasks.add(task)
    task.add_done_callback(sess.tasks.discard)
    return task


async def _call(hass: HomeAssistant, sess: _Board, domain: str, service: str, role: str, problem: str,
                **data: Any) -> bool:
    """One service call to the armed board's own entity for `role`, waited for (BOARD_CALL_S at most). Home Assistant
    drops a call to an entity that is unavailable without a word, so one is not made then. A call not made or failed
    is said on the board (problem: profile, advertising or identity) and counted, never raised. Whether it went."""
    eid = sess.ents.get(role)
    if not eid:
        return False
    try:
        if not _available(hass, eid):
            raise LookupError("the entity is unavailable")
        await asyncio.wait_for(hass.services.async_call(domain, service, {"entity_id": eid, **data}, blocking=True),
                               BOARD_CALL_S)
    except Exception as err:  # noqa: BLE001 — said on the board, counted; the arming goes on
        sess.problem = problem
        _count(hass, "board_problem")
        _LOGGER.warning("Key reader: %s.%s on the board %s did not go through (%s)", domain, service, sess.name,
                        type(err).__name__)
        return False
    return True


class _Watch:
    """One of the armed board's entities watched from before the call that changes it: `done(new_state)` says when
    the change has come (it may keep its own count of what it has seen). wait() says whether it came in time; stop()
    ends the watch, once."""

    def __init__(self, hass: HomeAssistant, eid: str, done: Any) -> None:
        self.came = asyncio.Event()

        @callback
        def _seen(event: Any) -> None:
            if done(event.data.get("new_state")):
                self.came.set()
        self.unsub = _track(hass, [eid], _seen)

    async def wait(self, seconds: float) -> bool:
        if self.came.is_set():
            return True
        try:
            await asyncio.wait_for(self.came.wait(), seconds)
            return True
        except asyncio.TimeoutError:
            return False

    def stop(self) -> None:
        unsub, self.unsub = self.unsub, None
        if unsub is not None:
            unsub()


def _reboot(hass: HomeAssistant, sess: _Board) -> _Watch:
    """A restart PadSpan causes (a profile change), watched from before the call that causes it: back once the board
    has gone unavailable and come back (_presence); a board already down when the watch starts is back at its first
    available state. Kept with the board (sess.reboot), not with the step that started it, until the board is seen
    back or BOARD_RESTART_S has passed since (_came_back): whoever goes on with the board waits on it, the put-back of
    the same arming or the arming that takes that put-back over (_Board.take_over). The board is "restarting" while it
    is kept (_board_row)."""
    eid = str(_presence(sess.ents))
    down = not _available(hass, eid)

    def _back(new: Any) -> bool:
        nonlocal down
        if new is None or str(new.state) == "unavailable":
            down = True
            return False
        return down
    watch = _Watch(hass, eid, _back)
    watch.until = asyncio.get_running_loop().time() + BOARD_RESTART_S
    sess.reboot = watch
    return watch


def _reboot_over(sess: _Board) -> None:
    """The board's restart watched no more: seen back, given up, or the call that would have caused it not made."""
    watch, sess.reboot = sess.reboot, None
    if watch is not None:
        watch.stop()


async def _came_back(hass: HomeAssistant, sess: _Board) -> bool:
    """Whether the board is back from the restart PadSpan caused (sess.reboot), waited for until BOARD_RESTART_S from
    the restart's start; after that, whether it is there now. A step cancelled while it waits leaves the watch to
    whoever goes on with the board."""
    watch = sess.reboot
    if watch is not None:
        back = await watch.wait(max(0.0, watch.until - asyncio.get_running_loop().time()))
        if sess.reboot is watch:
            _reboot_over(sess)
        if back:
            return True
    return _available(hass, _presence(sess.ents))


async def _there(hass: HomeAssistant, sess: _Board) -> bool:
    """The board waited for until it is there (_presence available), BOARD_RESTART_S at most. Whether it is."""
    eid = _presence(sess.ents)
    if not eid or _available(hass, eid):
        return bool(eid)
    watch = _Watch(hass, eid, lambda new: new is not None and str(new.state) != "unavailable")
    try:
        return await watch.wait(BOARD_RESTART_S) or _available(hass, eid)
    finally:
        watch.stop()


async def _refresh(hass: HomeAssistant, sess: _Board) -> None:
    """A new identity for the board: no phone paired before reconnects, and the name shown is the one it advertises.
    The board is `preparing` until its BLE Device Name shows a name other than the one before the press (the app
    connects by it the moment preparing ends), or BOARD_NAME_S has passed (firmware that does not say its new name: the
    app, which pairs only by the board's exact name, then looks for the old one and says so after 30 s). A board with
    no name entity does not wait."""
    sess.busy += 1
    eid = sess.ents.get("ble_name")
    before = _state(hass, eid)
    named = _Watch(hass, eid, lambda new: new is not None and str(new.state) not in (
        "", "unknown", "unavailable", str(before))) if eid else None
    try:
        if await _call(hass, sess, "button", "press", "refresh", "identity"):
            _count(hass, "board_identity_refreshed")
            if named is not None and not await named.wait(BOARD_NAME_S):
                _LOGGER.debug("Key reader: the board %s showed no new name within %d s", sess.name, BOARD_NAME_S)
    finally:
        if named is not None:
            named.stop()
        sess.busy -= 1


async def _prepare(hass: HomeAssistant, kr: dict[str, Any], sess: _Board) -> None:
    """The board readied for a phone, in order: Heart Sensor chosen (it reboots; waited for), advertising on, a new
    identity. A step the board has no entity for is skipped (older firmware). A board whose put-back this arming took
    over (_Board.take_over) is waited for first: through the restart that put-back started ("restarting"), else until it
    is there; what it had before PadSpan's first change stays what this arming's end puts back, unless the board now
    shows a profile other than Heart Sensor: that one is its own (the owner's choice since, say), and is put back."""
    try:
        if sess.reboot is not None:
            if not await _came_back(hass, sess):
                sess.problem = "profile"          # as when its own profile change does not come back
                _count(hass, "board_problem")
                return
        elif not _online(hass, sess.ents) and not await _there(hass, sess):
            return
        sess.advertising_was_off = sess.advertising_was_off or _state(hass, sess.ents.get("advertising")) == "off"
        profile = _state(hass, sess.ents.get("profile"))
        if sess.ents.get("profile") and profile not in (None, "unknown", "unavailable", BOARD_PROFILE):
            # Before the call: an arming ended during it still puts it back. Kept if the call fails too: the board's
            # own all the same, put back only if the board shows Heart Sensor at the end after all (_restore).
            sess.profile_was = profile
            _reboot(hass, sess)
            if not await _call(hass, sess, "select", "select_option", "profile", "profile", option=BOARD_PROFILE):
                _reboot_over(sess)
            else:
                _count(hass, "board_profile_set")
                if not await _came_back(hass, sess):
                    sess.problem = "profile"
                    _count(hass, "board_problem")
                    return
        if _state(hass, sess.ents.get("advertising")) == "off" and await _call(
                hass, sess, "switch", "turn_on", "advertising", "advertising"):
            _count(hass, "board_advertising_on")
        await _refresh(hass, sess)
    finally:
        sess.busy -= 1


async def _after_phone(hass: HomeAssistant, kr: dict[str, Any], sess: _Board) -> None:
    """After a phone (a capture, or one that shared no key): a new identity, then advertising on again if it went off
    (firmware that stops after a capture, or the owner), so the next phone finds the board. `preparing` meanwhile."""
    sess.busy += 1
    try:
        await _refresh(hass, sess)
        if kr.get("board") is sess and _state(hass, sess.ents.get("advertising")) == "off" and await _call(
                hass, sess, "switch", "turn_on", "advertising", "advertising"):
            _count(hass, "board_advertising_on")
    finally:
        sess.busy -= 1


async def _restore(hass: HomeAssistant, sess: _Board) -> None:
    """What PadSpan changed on the board put back, once its steps have stopped and the board is there (after the
    restart PadSpan started, while one is under way): its profile (one more reboot, nobody pairing then), then, with its
    profile back, its advertising off again if it was off before PadSpan's first change. Each is taken off what is
    owed once it is done, so what is left is what still needs putting back (_put_back). The profile is owed only
    while the board shows Heart Sensor: a board that shows any other is on its own, put back already or chosen since
    by the owner, and its profile is never changed; advertising that PadSpan turned on still goes off. A board not
    there is not put back: said (problem) and counted by _call, never taken as done."""
    if sess.tasks:
        await asyncio.wait(set(sess.tasks))
    if sess.reboot is not None:
        await _came_back(hass, sess)
    else:
        await _there(hass, sess)
    did = False
    if sess.profile_was is not None and not _profile_owed(hass, sess):
        sess.profile_was = None                   # its own: a put-back's restart that came back late, or the owner's
    if sess.profile_was is not None:
        _reboot(hass, sess)
        if not await _call(hass, sess, "select", "select_option", "profile", "profile", option=sess.profile_was):
            _reboot_over(sess)
        else:
            did = True
            if await _came_back(hass, sess):
                sess.profile_was = None
            else:
                sess.problem = "profile"
                _count(hass, "board_problem")
    if sess.profile_was is None and sess.advertising_was_off:
        if not _advertising_owed(hass, sess):
            sess.advertising_was_off = False
        elif await _call(hass, sess, "switch", "turn_off", "advertising", "advertising"):
            sess.advertising_was_off, did = False, True
    if did and sess.profile_was is None and not sess.advertising_was_off:
        _count(hass, "board_restored")
        _LOGGER.info("Key reader: the board %s got back what PadSpan changed", sess.name)


def _start_board(hass: HomeAssistant, kr: dict[str, Any], board: dict[str, Any]) -> _Board:
    """The board armed: watched and readied in the background (_prepare), its unfinished put-back taken over
    (_Board.take_over). A phone's key is offered when its Status says "captured" (its IRK sensor read then: firmware
    publishes the key before the Status, and republishes a bonded phone's old key when it reconnects); only a board
    with no Status entity is watched by its IRK sensor. Home Assistant stopping ends the arming too (_stopping)."""
    sess = _Board(board)
    old = _put_backs(kr).pop(sess.board_id, None)
    if old is not None:
        sess.take_over(old)
    kr["board"] = sess
    status = sess.ents.get("status")
    watched = [status] if status else [e for e in (sess.ents.get("irk"),) if e]

    @callback
    def _changed(event: Any) -> None:
        if kr.get("board") is not sess:
            return
        eid = event.data.get("entity_id")
        new, old = event.data.get("new_state"), event.data.get("old_state")
        now, was = (None if new is None else str(new.state)), (None if old is None else str(old.state))
        if now == was:
            return
        if status and eid == status:
            if now in ("pairing", "capturing"):
                sess.taken = None                                  # a phone connecting: its key is a new capture
                sess.result = None
            elif now in ("captured", "no_irk", "failed", "reconnected"):
                # Before the new identity that follows: the name the phone saw. A phone paired before that came back
                # (reconnected) brings no new key: recorded, nothing pressed.
                sess.result = {"kind": now, "at": _iso(_now()), "ble_name": _ble_name(hass, sess.ents.get("ble_name"))}
            if now == "captured":
                _capture(hass, kr, sess, _state(hass, sess.ents.get("irk")))
            elif now == "no_irk":
                _fire(hass, "no_irk", board_id=sess.board_id)
                _count(hass, "board_no_irk")
                _board_task(hass, sess, _after_phone(hass, kr, sess))
        elif not status and eid == sess.ents.get("irk"):
            _capture(hass, kr, sess, now)

    sess.unsub = _track(hass, watched, _changed)
    _board_task(hass, sess, _prepare(hass, kr, sess))
    return sess


def _capture(hass: HomeAssistant, kr: dict[str, Any], sess: _Board, raw: str | None) -> None:
    """A key on the armed board's IRK entity, after this arming started: offered once (offer), then a new identity
    (_after_phone). Its "Failed: IRK not used", unknown or unavailable is no key."""
    from .private_ble_resolver import _parse_irk  # noqa: PLC0415
    key = _parse_irk(raw) if raw and raw not in ("unknown", "unavailable") else None
    if key is None or key == sess.taken:
        return
    sess.taken = key

    async def _offer_it() -> None:
        try:
            answer, _how = await offer(hass, kr, str(raw), source="irk_capture", board_id=sess.board_id,
                                       reader=sess.name)
            _count(hass, "board_offer_verified" if answer["verified"] else "board_offer")
        except KeyRefused as refused:
            _LOGGER.info("Key reader: what the board %s read is not a phone's key (%s)", sess.name, refused.code)
        if kr.get("board") is sess:
            await _after_phone(hass, kr, sess)
    _board_task(hass, sess, _offer_it())


def _end_board(hass: HomeAssistant, kr: dict[str, Any]) -> None:
    """The armed board's arming over (Disarm, its minutes up, PadSpan unloaded, Home Assistant stopping, or another
    arming): watched no more, its steps cancelled, and what PadSpan changed put back (_put_back). Nothing for a house
    with no board armed."""
    sess, kr["board"] = kr.get("board"), None
    if sess is None:
        return
    if sess.unsub is not None:
        sess.unsub()
    for task in list(sess.tasks):
        if not task.done():
            task.cancel()
    _put_back(hass, kr, sess)


def _put_back(hass: HomeAssistant, kr: dict[str, Any], sess: _Board) -> None:
    """What PadSpan changed on the board put back (_restore), as a task of its own, which Home Assistant's stop waits on
    (_stopping), never a background one, which its stop cancels. Kept by board in kr["put_back"] until everything is
    put back: the board's next arming takes it over (_start_board), and one that fails stays there, shown as the
    problem "restore" (_board_row), and is tried again at the board's next arming (carried over) or a disarm
    (_retry_put_backs). In memory only: a restart of Home Assistant forgets it. Nothing for a board PadSpan left as it
    was."""
    backs = _put_backs(kr)
    if sess.profile_was is None and not sess.advertising_was_off:
        if backs.get(sess.board_id) is sess:
            backs.pop(sess.board_id, None)
        _reboot_over(sess)
        return
    backs[sess.board_id] = sess
    sess.problem = ""

    async def _run() -> None:
        try:
            async with asyncio.timeout(None) as limit:
                sess.limit = limit
                if kr.get("stopping"):
                    _cut_short(sess)
                await _restore(hass, sess)
        except TimeoutError:                      # only a stop sets a limit (_cut_short)
            _count(hass, "board_stop_cut")
            _LOGGER.warning("Key reader: Home Assistant stopped before the board %s was put back", sess.name)
        finally:
            sess.limit = None
            _reboot_over(sess)                    # a restart nobody goes on to wait for (taken over: none here)

    task = hass.async_create_task(_run(), "padspan_ha key reader put-back")
    sess.task = task

    def _done(t: Any) -> None:
        if sess.task is t:
            sess.task = None
        if backs.get(sess.board_id) is not sess:  # taken over by the board's next arming
            return
        if sess.profile_was is None and not sess.advertising_was_off:
            backs.pop(sess.board_id, None)
        elif not kr.get("stopping"):              # at a stop, _run has said so, and the restart forgets what is owed
            _LOGGER.warning("Key reader: the board %s is not put back yet; PadSpan tries again at its next arming or a "
                            "disarm", sess.name)
    task.add_done_callback(_done)


def _retry_put_backs(hass: HomeAssistant, kr: dict[str, Any]) -> None:
    """A put-back that failed tried again, at a disarm (the panel's leave sends one), for a board that is there now.
    Not once Home Assistant is stopping: its stop waits on the put-backs running when it began, on no later one."""
    if kr.get("stopping"):
        return
    for sess in list(_put_backs(kr).values()):
        if sess.task is None and _online(hass, sess.ents):
            _put_back(hass, kr, sess)


def _cut_short(sess: _Board) -> None:
    """A put-back given BOARD_STOP_S at most from now (Home Assistant stopping), within its shutdown jobs' 20 s."""
    limit = sess.limit
    if limit is not None:
        by = asyncio.get_running_loop().time() + BOARD_STOP_S
        if limit.when() is None or limit.when() > by:
            limit.reschedule(by)


async def _stopping(hass: HomeAssistant, kr: dict[str, Any]) -> None:
    """Home Assistant stopping, in its first stage (its shutdown jobs: async_setup_key_reader), while every integration
    still runs: the board armed now is put back as its arming ends, and every put-back running, one started a moment
    before too, gets BOARD_STOP_S at most and is waited for here, then what was counted is written. In that stage
    ESPHome still says a board that restarts is unavailable and then back, so a put-back sees the board come back from
    its profile change and turns its advertising off after it. From homeassistant_stop on, ESPHome marks nothing
    unavailable (it closes its connections only at the close, core's last stage), so a put-back made then would never
    see the restart end."""
    kr["stopping"] = True
    if kr.get("board") is not None:
        _cancel_timer(kr)
        kr["armed_until"] = 0.0
        _end_board(hass, kr)
    running = []
    for sess in _put_backs(kr).values():
        if sess.task is not None:
            _cut_short(sess)
            running.append(sess.task)
    if running:
        for _task in running:
            _count(hass, "board_stop_put_back")
        await asyncio.wait(running)
        await _save_counts(hass)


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
    # An irk-capture ESP32 to read the key with (key_reader_state's boards), by its Home Assistant device id: PadSpan
    # readies it and offers what it captures. Without it, the iPhone key reader's Mac or this iPhone alone.
    vol.Optional("board_id"): vol.All(id_text, vol.Length(min=1, max=64)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_key_reader_arm(hass: HomeAssistant, connection, msg) -> None:
    """Wait for a phone to pair with the key reader for a few minutes (Add a phone): only then does the reader
    tap its pairing request, and only then is a key it reads offered. With a board, PadSpan readies it in the
    background (key_reader_state says how far) and offers each key it captures."""
    kr = _kr(hass)
    board_id = str(msg.get("board_id") or "")
    board = None
    if board_id:
        if kr.get("stopping"):
            # Its stop waits on the board's put-back (_stopping): an arming now would take it over and leave the board
            # readied, as its steps are cancelled with the stop.
            connection.send_error(msg["id"], "stopping", "Home Assistant is stopping: try again once it's back.")
            return
        board = next((b for b in _irk_capture_devices(hass) if b["board_id"] == board_id), None)
        if board is None:
            connection.send_error(msg["id"], "not_found", "That key reader is not in Home Assistant.")
            return
        same = kr.get("board") is not None and kr["board"].board_id == board_id
        # Its last arming's put-back still running (it may be restarting): this arming takes it over (_start_board).
        owed = _put_backs(kr).get(board_id)
        putting_back = owed is not None and owed.task is not None
        if not same and not putting_back and not _board_row(hass, kr, board)["online"]:
            _count(hass, "board_refused_offline")
            connection.send_error(msg["id"], "board_offline", "The key reader is offline: plug it in where it has Wi-Fi.")
            return
    minutes = int(msg.get("minutes") or ARM_MINUTES)
    _cancel_timer(kr)
    kr["armed_until"] = _now() + minutes * 60
    until = _iso(kr["armed_until"])

    def _expired() -> None:          # this arming's own timer: a new one, or Disarm, cancels it
        kr["timer"] = None
        kr["armed_until"] = 0.0
        _end_board(hass, kr)
        _fire(hass, "disarmed")
    kr["timer"] = hass.loop.call_later(minutes * 60, _expired)
    # Armed again with the same board ("Add another phone"): it stays as it is readied, the last phone's result
    # cleared. Anything else ends its arming.
    if kr.get("board") is not None and kr["board"].board_id != board_id:
        _end_board(hass, kr)
    elif kr.get("board") is not None:
        kr["board"].result = None
    if board is not None and kr.get("board") is None:
        _start_board(hass, kr, board)
        _count(hass, "board_armed")
    _fire(hass, "armed", until=until)
    _count(hass, "armed")
    _LOGGER.info("Key reader: waiting for a phone for %d minutes%s", minutes,
                 f" with the board {board['name']}" if board is not None else "")
    connection.send_result(msg["id"], {"armed_until": until,
                                       **({"board": _board_row(hass, kr, board)} if board is not None else {})})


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
    """Whether PadSpan is waiting for a phone, the key readers seen in the last 3 minutes, the irk-capture boards in
    Home Assistant, and the keys offered, newest first, each by its offer_id (never the key)."""
    kr = _kr(hass)
    _drop_old(kr)
    now = _now()
    known = await known_keys(hass) if kr["offers"] else {}
    offers = []
    for oid, rec in sorted(kr["offers"].items(), key=lambda kv: -kv[1]["at"]):
        row = {"offer_id": oid, "name_hint": rec["name_hint"], "matched_count": rec["matched_count"],
               "verified": rec["verified"], "age_s": int(now - rec["at"]), "source": rec["source"],
               "board_id": rec["board_id"]}
        saved_as = known.get(rec["irk"].hex())
        if saved_as is not None:
            row["already_saved_as"] = saved_as
        offers.append(row)
    readers = [{"reader_name": n, "last_seen_s": int(now - r["at"]), "profile_ok": r["profile_ok"],
                "profile_expires": r["profile_expires"]}
               for n, r in sorted(kr["readers"].items(), key=lambda kv: -kv[1]["at"])]
    boards = [_board_row(hass, kr, b) for b in _irk_capture_devices(hass)]
    connection.send_result(msg["id"], {**_arm_state(kr), "readers": readers, "boards": boards, "offers": offers})


async def offer(hass: HomeAssistant, kr: dict[str, Any], text: str, *, source: str, board_id: str | None = None,
                name_hint: str = "", reader: str = "") -> tuple[dict[str, Any], str]:
    """A phone's key offered: read the way irk_validate reads one (best_key_reading), kept in memory until it is saved
    or dropped, the event fired. The one way every key reader offers one: the Mac's (irk_offer), a board's capture
    (_capture) and a pasted text (irk_offer_text). Each offer says where it came from, in key_reader_state and the
    event: `source` (iphone_reader, irk_capture, pasted) and, for a board's capture, its `board_id`, so whoever waits on
    a board tells its own capture from a key offered elsewhere. The same key again is the same offer, from where it
    came last. Raises KeyRefused (invalid,
    not_an_irk); else (the answer, never the key; how the key was read, best_key_reading's read_as)."""
    _drop_old(kr)
    best = best_key_reading(hass, text)
    if best is None:
        raise KeyRefused("invalid", "Could not parse IRK. Enter 32 hex chars or base64.")
    irk, matched = best["irk_bytes"], len(best["matched"])
    if not matched:
        beacon = _looks_like_a_beacon_uuid(hass, irk)
        if beacon:
            raise KeyRefused("not_an_irk", beacon)
    name_hint = str(name_hint or "").strip()[:64]
    same = {irk, bytes(reversed(irk))}
    oid = next((o for o, rec in kr["offers"].items() if rec["irk"] in same), None)
    if oid is None:
        if len(kr["offers"]) >= OFFERS_MAX:
            kr["offers"].pop(min(kr["offers"], key=lambda o: kr["offers"][o]["at"]), None)
        oid = "offer_" + secrets.token_hex(6)
    kr["offers"][oid] = {"irk": irk, "name_hint": name_hint, "matched_count": matched, "verified": matched > 0,
                         "at": _now(), "source": source, "board_id": board_id or None}
    saved_as = (await known_keys(hass)).get(irk.hex())
    _fire(hass, "offer", offer_id=oid, name_hint=name_hint, matched_count=matched, source=source,
          board_id=board_id or None)
    _LOGGER.info("Key reader: a phone's key offered by %s (%d rotating addresses match it)",
                 str(reader or "a key reader")[:64], matched)
    return ({"offer_id": oid, "matched_count": matched, "verified": matched > 0,
             **({"already_saved_as": saved_as} if saved_as is not None else {})}, str(best["read_as"]))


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
    """Offer a phone's key a key reader read, while PadSpan waits for a phone (offer, the one way a key is offered)."""
    kr = _kr(hass)
    _drop_old(kr)
    if not _armed(kr):
        _count(hass, "offer_refused_not_armed")
        connection.send_error(msg["id"], "not_armed", "PadSpan is not waiting for a phone: press Add a phone first.")
        return
    try:
        answer, _how = await offer(hass, kr, msg["irk_hex"], source=msg["source"],
                                   name_hint=str(msg.get("name_hint") or ""), reader=str(msg.get("reader_name") or ""))
    except KeyRefused as refused:
        _count(hass, "offer_refused_" + refused.code)
        connection.send_error(msg["id"], refused.code, *refused.args, **refused.kwargs)
        return
    _count(hass, "offer_verified" if answer["verified"] else "offer")
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command({
    "type": "padspan_ha/irk_offer_text",
    vol.Required("text"): vol.All(str, vol.Length(min=1, max=TEXT_MAX)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_irk_offer_text(hass: HomeAssistant, connection, msg) -> None:
    """Offer a phone's key the owner pasted: 32 hex characters, base64, or everything from the password box of the
    Mac's Keychain entry (its Remote IRK). Needs no arming. Answers as irk_offer does, never the key."""
    try:
        answer, how = await offer(hass, _kr(hass), msg["text"], source="pasted", reader="a pasted text")
    except KeyRefused as refused:
        _count(hass, "pasted_refused")
        connection.send_error(msg["id"], refused.code, *refused.args, **refused.kwargs)
        return
    _count(hass, "pasted_offer")
    if how.startswith("keychain"):
        _count(hass, "pasted_offer_keychain")
    connection.send_result(msg["id"], answer)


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
               ws_irk_offer_text, ws_irk_offer_save, ws_irk_offer_discard)
