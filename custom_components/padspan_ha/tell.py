# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Tell a person (2026-12-06, off by default).

The owner's words: "a more innovative approach to announcements", and not
whole-house paging. Tap someone on the map and type a message: PadSpan says
it only on a speaker in the room that person is in; not near a speaker that
can speak without stopping the music, it goes to their phone; out, it is held
until they are home.

Off (settings.tell_enabled, False by default) nothing here runs: the presence
poll calls in and gets an immediate return, the commands refuse, and no file
is read or written. The same on a Home Assistant before 2024.10 (MIN_HA),
whatever the switch says: there notify runs a message as a template, so
anyone's words would be run as one.

WHO IS WHERE is the map's own rule (person_place, held to
views/live_aboard_tracked.js peopleOf on one table): the thing picked for a
person in People & devices, else one linked to their trackers or named as
they are. Only a radio thing heard within ROOM_FRESH_S gives a room; a room
known only from a Home Assistant tracker goes to the phone. Home or out is
the one rule (presence_rules.person_is_home); for someone Home Assistant
calls "unknown" it asks whether PadSpan places one of their own things in the
house, and that is asked of this same thing, as the map asks it
(live_aboard_tracked.js wantedOf): home and the room never come from two.

THE LADDER, run when a message is sent and on each poll while one waits:
  speak   home, the room settled (the room shown is this poll's own room for
          their thing: a room shown lags a move by up to Room Change Delay)
          and outside quiet hours: an Assist satellite in the room's Home
          Assistant area (assist_satellite.announce), else the room's first
          matched Audio player that gives the music back after speech
          (RESTORING, and the player itself says it can announce: ANNOUNCE),
          through tts.speak, never from its cache
  phone   home with no such speaker, no text-to-speech entity, a speech that
          failed, quiet hours, or still moving after SETTLE_S: the Companion
          App phone behind one of their device trackers, through the alerts'
          own sender
  hold    out: kept until they are home, HOLD_S at most. Home again, the
          ladder runs again; with no speaking room within ARRIVE_S, the phone
  refuse  home with neither a speaker nor a phone: answered at once, nothing
          kept

WHAT IS KEPT, by PadSpan: only a message that waits, in
.storage/padspan_ha.tell, saved at once on every change; no file until the
first one waits. Its text is deleted when it is delivered, cancelled or
expires, when the feature is switched off and on a factory reset. How each
sender's last message to a person ended (a word and a time, no text) is kept
OUTCOME_KEEP_S. None of it is in the settings, PadSpan's own backups, the
diagnostics or the opt-in report, and the text is never logged: a call that
fails is logged by its error's type alone. Home Assistant keeps its own
record, which is not PadSpan's to delete: its recorder stores the call that
spoke or sent a message, words and all, as it does any automation's, for as
long as it keeps events. The manual says so.

DELIVERING is never the poll's wait: the poll decides and hands a message
that is due to a task of its own, one at a time for a person and in the order
sent. Each call to Home Assistant is waited for CALL_TIMEOUT_S at most.

Counts for the opt-in report (telemetry TELL_EVENTS): words only, never a
name, a room or a message.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from types import SimpleNamespace
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DATA_SETTINGS, DOMAIN
from .guest_tags import quiet_now
from .presence_rules import (
    _finite, device_is_theirs, home_context, person_identity, person_is_home, place_name, placed_in_house,
)
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_once, async_load_readable
from .screens import MESSAGE_MAX, NAME_MAX
from .ws_common import _text_up_to, id_text

_LOGGER = logging.getLogger(__name__)

# ── The owner's four open choices (2026-12-06): each is one line to change ──
# 1. Who has it: PadSpan Pro ("free": everyone). The panel reads the answer (settings.tell_allowed), never the rung.
LICENCE_TIER = "pro"
# 2. The owner's pick (form, 2026-12-06: "Speak only if idle"): a matched player of another kind (Google Cast, HEOS,
#    a TV), or one that can't announce, speaks only while it is off or idle (QUIET_STATES): there is no music to lose.
#    While it plays or is paused: the phone instead. True: speak on any matched player, music stopped or not.
SPEAK_ON_ANY_PLAYER = False
QUIET_STATES = ("off", "idle")
# 3. Any signed-in user may send, a wall screen's user too; the message carries that user's name. True: administrators only.
SEND_NEEDS_ADMIN = False
# 4. Someone who is out is reached from the sheet's "To" list alone (views/tell.js TO_INCLUDES_OUT); there is no service
#    and no menu line for it.

SETTING = "tell_enabled"
STORE_KEY = "padspan_ha.tell"
DATA_TELL = "_tell_store"
_DATA_SENT = "_tell_sent_at"          # {user id: when they last sent}, in memory
_DATA_GOT = "_tell_got_at"            # {person: when each message of their last TO_ONE_S was sent}, in memory
# Before 2024.10 notify renders a message as a template, so any signed-in user's words would be run as one;
# assist_satellite.announce came with 2024.10 too.
MIN_HA = (2024, 10)
# The integrations whose players give the music back after speech (tts.speak plays as an announcement on them),
# each player only while it says so itself: an integration gains announcements with a Home Assistant version
# (Squeezebox has none on 2025.1), and without them the speech would replace the music.
RESTORING = ("sonos", "music_assistant", "squeezebox")
ANNOUNCE = 1048576                    # MediaPlayerEntityFeature.MEDIA_ANNOUNCE, in a player's supported_features
ROOM_FRESH_S = 60                     # only a radio thing heard this recently gives a room
SETTLE_S = 45                         # home and still moving this long after sending: the phone (Room Change Delay is 40 s)
ARRIVE_S = 90                         # held, then home: no speaking room this long after: the phone
HOLD_S = 12 * 3600                    # a held message expires
PER_PERSON_MAX, QUEUE_MAX = 5, 20     # messages waiting, for one person and in all
RATE_S = 5                            # one message per user in this long
TO_ONE_MAX, TO_ONE_S = 6, 60          # messages to one person, from everyone together, in this long
CALL_TIMEOUT_S = 30                   # a call to Home Assistant is waited for this long
OUTCOME_KEEP_S = 24 * 3600            # how a message ended is kept this long, without its text
OFF_CODE = "tell_off"
OFF_MESSAGE = "Tell a person is off. Turn it on in Settings → Tracking → Phones and guest tags."
# Before MIN_HA the switch is not why: its card is greyed and says so, and "turn it on" would send no one anywhere.
OLD_HA_CODE = "tell_needs_newer_ha"
OLD_HA_MESSAGE = "Tell a person needs Home Assistant 2024.10 or later."


def _settings(hass: Any) -> dict[str, Any]:
    st = (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(DATA_SETTINGS)
    return (st.data if st else None) or {}


def switched_on(hass: Any) -> bool:
    return _settings(hass).get(SETTING) is True


def allowed(hass: Any) -> bool:
    """This install's licence has it (LICENCE_TIER)."""
    from .licence import hass_tier_at_least  # noqa: PLC0415
    return hass_tier_at_least(hass, LICENCE_TIER)


def _ha_version() -> tuple[int, int] | None:
    """Home Assistant's version, read as the photo reads do (kept small so tests can replace it)."""
    from .ws_house3d_photo import _ha_version as read  # noqa: PLC0415
    return read()


def ha_ok() -> bool:
    """This Home Assistant is new enough (MIN_HA). One whose version cannot be read is not."""
    v = _ha_version()
    return v is not None and v >= MIN_HA


def enabled(hass: Any) -> bool:
    return switched_on(hass) and ha_ok() and allowed(hass)


def _bump(hass: Any, word: str) -> None:
    try:
        from .telemetry import bump  # noqa: PLC0415
        bump(hass, f"tell:{word}")
    except Exception:  # noqa: BLE001
        _quiet_error("tell:bump")


# ── what waits ──────────────────────────────────────────────────────────────

class TellStore:
    """The messages that wait, and how each sender's last one to a person
    ended. Loaded on first use; no file until a message waits."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = Store(hass, 1, STORE_KEY)
        self.queue: list[dict[str, Any]] = []     # {id, to, from, from_id, text, at, until, why}
        self.last: dict[str, dict[str, Any]] = {}  # "<sender's user id>|<person>": {state, at}
        self.loaded = False
        # In memory only, never saved.
        self.going: set[str] = set()               # the ids of the waiting messages being delivered now
        self.turn: dict[str, asyncio.Lock] = {}    # one delivery at a time for a person

    async def async_load(self) -> None:
        if self.loaded:
            return
        raw = await async_load_readable(self._store, lambda d: isinstance(d, dict))
        if isinstance(raw, dict):
            self.queue = [m for m in (raw.get("queue") or []) if isinstance(m, dict) and m.get("id") and m.get("to")]
            self.last = {k: v for k, v in (raw.get("last") or {}).items() if isinstance(v, dict)}
        self.loaded = True

    async def async_save(self) -> None:
        """At once: a message delivered is off the disk before anything else happens."""
        await self._store.async_save({"queue": self.queue, "last": self.last})

    def done(self, m: dict[str, Any], state: str, now: float) -> None:
        """A waiting message ended: it leaves the queue, its text with it; how it ended stays, without the text."""
        self.queue.remove(m)
        self.last[f"{m.get('from_id')}|{m.get('to')}"] = {"state": state, "at": now}

    def forget_old(self, now: float) -> None:
        """How a message ended is forgotten after OUTCOME_KEEP_S."""
        for k in [k for k, v in self.last.items() if now - float(v.get("at") or 0) > OUTCOME_KEEP_S]:
            del self.last[k]


async def async_get_store(hass: HomeAssistant) -> TellStore:
    """The store, loaded once by whoever asks first (safe_store.async_load_once), and in hass.data only once
    loaded: two first askers at once each read the file into the one instance, and the second read put back over a
    change made between them what the file held before it."""
    async def make() -> TellStore:
        st = TellStore(hass)
        await st.async_load()
        return st
    return await async_load_once(hass, DATA_TELL, make)


async def async_clear(hass: HomeAssistant) -> bool:
    """Every waiting message and every outcome goes, the file's too (only a
    file that exists is written): the switch turned off, a licence that
    lapsed, a factory reset. True when a file was emptied."""
    from .ws_common import _store_file_written  # noqa: PLC0415
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(DATA_TELL)
    if st is not None:
        st.queue, st.last, st.loaded = [], {}, True
    dom.pop(_DATA_SENT, None)
    dom.pop(_DATA_GOT, None)
    if not await _store_file_written(hass, STORE_KEY):
        return False
    await (st._store if st is not None else Store(hass, 1, STORE_KEY)).async_save({"queue": [], "last": {}})
    return True


# ── Home Assistant's registries (kept small so tests can replace them) ──────

def _platform(hass: Any, entity_id: str) -> str:
    """The integration an entity is of ("" when not known)."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    return str(getattr(er.async_get(hass).async_get(entity_id), "platform", "") or "").lower()


def _area_id(hass: Any, room: str) -> str | None:
    """The Home Assistant area of this room's name, as room controls match them (any case)."""
    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415
    want = str(room or "").strip().lower()
    return next((a.id for a in ar.async_get(hass).async_list_areas() if str(a.name or "").strip().lower() == want), None)


def _phone_device(hass: Any, tracker: str) -> Any:
    """The Companion App's device behind a device tracker, or None."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
    e = er.async_get(hass).async_get(tracker)
    if e is None or getattr(e, "platform", None) != "mobile_app" or not getattr(e, "device_id", None):
        return None
    return dr.async_get(hass).async_get(e.device_id)


# ── whose thing is whose ────────────────────────────────────────────────────

def person_place(hass: Any, objects: Any, carries: Any = None) -> dict[str, dict[str, Any] | None]:
    """{person entity id: the PadSpan object that is theirs, or None}, by the
    map's own rule (views/live_aboard_tracked.js peopleOf over trackedOf;
    tests/fixtures/person_place_cases.json holds the two to one table), so a
    message for someone goes where the map draws them. It stands beside the
    people count's own rule (ws_occupancy._claim_objects), which is unchanged.
    A person's trackers and names, and whether a thing is theirs by its name
    or its links, are presence_rules' own (person_identity, device_is_theirs),
    asked as the map asks: of a person, only the trackers they are first on,
    and their entity id's name (with spaces) when they have none of their
    own; of a thing, the name it is shown under and its links, never a Home
    Assistant tracker's own id. What is the map's alone stays here: the
    picks, one thing each, a place before a room.

    What was picked for them in People & devices (carries: settings.
    atlas_3d_carries) and nothing else then; a thing picked for two people is
    the first's by id. Else a thing linked to one of their device trackers, or
    named as they or one of those trackers are. A tracker two people share
    counts for the first of them (by id) with no picks. Each thing is
    someone's once, and one with a place wins over one known only by its room.
    objects: PadSpan's, as the poll and the live snapshot list them."""
    # What is tracked with a place, then what is known only by its room: (key, object, has a place).
    spots: list[tuple[str, dict[str, Any], bool]] = []
    by_room: list[tuple[str, dict[str, Any], bool]] = []
    for o in objects or []:
        if not isinstance(o, dict) or o.get("_stale") or o.get("_ghost"):
            continue
        key = str(o.get("key") or o.get("address") or o.get("entity_id") or "")
        spot = _finite(o.get("x_m")) is not None and _finite(o.get("y_m")) is not None
        if key and (spot or (isinstance(o.get("room"), str) and o["room"])):
            (spots if spot else by_room).append((key, o, spot))
    pool = spots + by_room
    by_key = {key: (o, spot) for key, o, spot in pool}
    people = sorted(hass.states.async_all("person"), key=lambda s: s.entity_id)
    picks: dict[str, list[str]] = {}
    for eid, keys in (carries.items() if isinstance(carries, dict) else ()):
        mine = list(dict.fromkeys(k for k in keys if isinstance(k, str) and k)) if isinstance(keys, list) else []
        if isinstance(eid, str) and eid.startswith("person.") and mine:
            picks[eid] = mine
    owner: dict[str, str] = {}
    for st in people:
        for k in picks.get(st.entity_id, ()):
            owner.setdefault(k, st.entity_id)

    trackers_of = {st.entity_id: person_identity(hass, st)[0] for st in people}
    first_on: dict[str, str] = {}
    for st in people:
        if st.entity_id not in picks:
            for t in trackers_of[st.entity_id]:
                first_on.setdefault(t, st.entity_id)
    taken = set(owner)
    out: dict[str, dict[str, Any] | None] = {}
    for st in people:
        eid = st.entity_id
        if eid in picks:
            things = [by_key[k] for k in picks[eid] if owner.get(k) == eid and k in by_key]
            out[eid] = next((o for o, spot in things if spot), things[0][0] if things else None)
            continue
        name = (getattr(st, "attributes", None) or {}).get("friendly_name") or eid[7:].replace("_", " ")
        trackers, names = person_identity(hass, SimpleNamespace(attributes={
            "friendly_name": name, "device_trackers": [t for t in trackers_of[eid] if first_on.get(t) == eid]}))
        names = {n.strip() for n in names} - {""}       # compared spaces aside, as the map compares them
        out[eid] = None
        for key, o, _spot in pool:
            shown = {"user_label": o.get("best_name") or o.get("user_label") or o.get("private_ble_name") or o.get("name"),
                     "linked_entities": o.get("linked_entities")}
            if key not in taken and device_is_theirs(shown, trackers, names):
                out[eid] = o
                taken.add(key)
                break
    return out


# ── where a message would go ────────────────────────────────────────────────

def tts_entity(hass: Any) -> str | None:
    """The text-to-speech entity that speaks: the one chosen
    (settings.tell_tts_entity) while Home Assistant has it; none chosen, the
    first tts.* entity."""
    chosen = str(_settings(hass).get("tell_tts_entity") or "")
    if chosen:
        return chosen if hass.states.get(chosen) is not None else None
    ids = sorted(s.entity_id for s in hass.states.async_all("tts"))
    return ids[0] if ids else None


def _speaker(hass: Any, room: str) -> tuple[tuple[str, str] | None, bool]:
    """(what can speak in `room`, the room has matched players and none of
    them can). An Assist satellite in the room's Home Assistant area, where
    assist_satellite.announce exists: ("satellite", entity). Else the room's
    first matched Audio player (settings.room_audio_matches) that is there
    and gives the music back after speech (its integration is one of
    RESTORING and it says itself that it can announce), else its first matched
    player with no music to lose (off or idle: QUIET_STATES), where there is a
    text-to-speech entity: ("player", entity)."""
    try:
        from .ws_occupancy import _entity_area_name  # noqa: PLC0415
        want = str(room or "").strip().lower()
        if hass.services.has_service("assist_satellite", "announce"):
            for s in sorted(hass.states.async_all("assist_satellite"), key=lambda s: s.entity_id):
                if s.state != "unavailable" and str(_entity_area_name(hass, s.entity_id) or "").strip().lower() == want:
                    return ("satellite", s.entity_id), False
        matched = (_settings(hass).get("room_audio_matches") or {}).get(_area_id(hass, room))
        here = [e for e in (matched if isinstance(matched, list) else [])
                if isinstance(e, str) and getattr(hass.states.get(e), "state", "unavailable") != "unavailable"]
        def restores(eid: str) -> bool:
            can = int((getattr(hass.states.get(eid), "attributes", None) or {}).get("supported_features") or 0) & ANNOUNCE
            return bool(can) and _platform(hass, eid) in RESTORING
        # One that gives the music back first; else one with no music to lose (QUIET_STATES).
        pick = ([e for e in here if SPEAK_ON_ANY_PLAYER or restores(e)]
                or [e for e in here if getattr(hass.states.get(e), "state", "") in QUIET_STATES])
        if pick:
            return (("player", pick[0]) if tts_entity(hass) else None), False
        return None, bool(here)
    except Exception:  # noqa: BLE001 — a registry not ready: nothing speaks, the phone is tried
        _quiet_error("tell:speaker")
        return None, False


def _area_names(hass: Any) -> list[str]:
    """Every Home Assistant area's name."""
    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415
    return [str(a.name) for a in ar.async_get(hass).async_list_areas() if a.name]


def speaking_rooms(hass: Any) -> list[str]:
    """The rooms an announcement can be said in now (_speaker), by name: the Announce sheet's room buttons (the owner,
    2026-12-07, after taps on a room's floor kept switching its lights: "think of something better")."""
    try:
        names = _area_names(hass)
    except Exception:  # noqa: BLE001 — a registry not ready: no room is offered, and tell_room still checks
        _quiet_error("tell:rooms")
        return []
    return sorted((n for n in names if _speaker(hass, n)[0] is not None), key=str.lower)


def phone_of(hass: Any, st: Any) -> str | None:
    """The person's phone as a notify target: the Companion App's phone
    behind one of their device trackers (ws_companion.mobile_app_notify_service)."""
    try:
        from .ws_companion import mobile_app_notify_service  # noqa: PLC0415
        for t in (getattr(st, "attributes", None) or {}).get("device_trackers") or []:
            dev = _phone_device(hass, str(t))
            svc = mobile_app_notify_service(hass, dev) if dev is not None else None
            if svc:
                return f"notify.{svc}"
    except Exception:  # noqa: BLE001
        _quiet_error("tell:phone")
    return None


def place(hass: Any, st: Any, obj: Any, candidates: dict[str, Any], ctx: dict[str, Any], at_local: Any) -> dict[str, Any]:
    """Where a message for this person (their State; obj: the thing that is
    theirs) would go now: {name, home, room, settled, quiet, speak,
    no_announce, phone}. home: the one rule (person_is_home); "unknown" is
    home only while this same thing is one PadSpan places in the house. room:
    the room PadSpan shows them in, from a radio thing heard within
    ROOM_FRESH_S alone. settled: this poll's own room for
    that thing is the room shown. speak: what can speak in the room shown
    (_speaker), nothing in quiet hours; while the room is not settled, what
    can speak there or in this poll's room, which is only a reason to wait
    (one poll that hears them nearer the next room is not a move)."""
    home = person_is_home(st, rooms=ctx["rooms"], zones=ctx["zones"], placed=any(o is obj for o in ctx["placed"]))
    room = cand = None
    if home and placed_in_house(obj, ROOM_FRESH_S) and place_name(obj.get("room")) in ctx["rooms"]:
        room = obj["room"]
        cand = (candidates.get(obj.get("key")) or {}).get("candidate")
    heard_in = cand if isinstance(cand, str) and cand else None
    settled = bool(room) and heard_in is not None and place_name(heard_in) == place_name(room)
    quiet = quiet_now(str(_settings(hass).get("tell_quiet") or ""), at_local)
    speak, no_announce = _speaker(hass, room) if room and not quiet else (None, False)
    if room and not quiet and not settled:
        no_announce = False
        if not speak and heard_in:
            speak = _speaker(hass, heard_in)[0]
    return {"name": str((getattr(st, "attributes", None) or {}).get("friendly_name") or st.entity_id),
            "home": home, "room": room, "settled": settled, "quiet": quiet, "speak": speak, "no_announce": no_announce,
            "phone": phone_of(hass, st)}


def places(hass: Any, objects: Any, candidates: Any, only: Any = None) -> dict[str, dict[str, Any]]:
    """place() for each Home Assistant person (only: these entity ids), by entity id."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    objects = [o for o in objects or [] if isinstance(o, dict)]
    ctx = home_context(hass, objects)
    theirs = person_place(hass, objects, _settings(hass).get("atlas_3d_carries"))
    at_local = dt_util.now()
    return {st.entity_id: place(hass, st, theirs.get(st.entity_id), candidates or {}, ctx, at_local)
            for st in hass.states.async_all("person") if only is None or st.entity_id in only}


def decide(w: dict[str, Any], why: str, over: bool) -> str:
    """What to do with a message now: "hold" (they are out), "speak", "wait"
    (for a speaking room) or "phone". w: place()'s; why: "" just sent,
    "moving" sent while they moved, "arrived" held and home again; over: its
    wait has run out."""
    if not w["home"]:
        return "hold"
    if w["speak"] and w["settled"]:
        return "speak"
    if over or w["quiet"]:
        return "phone"
    # Home again after a held message: any speaking room within the wait. Otherwise only a room still settling, with
    # something to speak in it.
    return "wait" if why == "arrived" or w["speak"] else "phone"


# ── delivering ──────────────────────────────────────────────────────────────
# Each call waits for its answer (blocking), so a call that fails raises here
# and is logged by its error's type: left to Home Assistant, the failure would
# be written to the log with the call's data, the message among it. The wait
# is CALL_TIMEOUT_S at most (_async_within), and never the presence poll's.

async def _async_speak(hass: Any, how: str, entity: str, words: str) -> bool:
    try:
        if how == "satellite":
            await hass.services.async_call("assist_satellite", "announce", {"entity_id": entity, "message": words},
                                           blocking=True)
        else:
            await hass.services.async_call("tts", "speak", {"entity_id": tts_entity(hass), "media_player_entity_id": entity,
                                                              "message": words, "cache": False}, blocking=True)
        return True
    except Exception as err:  # noqa: BLE001 — the phone is tried next
        _LOGGER.warning("Tell a person: %s did not speak (%s)", entity, type(err).__name__)
        return False


async def _async_phone(hass: Any, target: str, title: str, text: str) -> bool:
    try:
        from .presence_coordinator import async_send_follow_notify  # noqa: PLC0415
        await async_send_follow_notify(hass, target, "", title, text, blocking=True)
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Tell a person: the phone did not take it (%s)", getattr(err, "code", None) or type(err).__name__)
        return False


async def _async_within(hass: Any, call: Any) -> bool:
    """A call (_async_speak, _async_phone) in a task of its own, waited for
    CALL_TIMEOUT_S at most. One still running then is taken as said or sent
    and left to finish, never cancelled (a speech is not cut off): nothing
    waits on a speaker or a service that does not answer."""
    task = hass.async_create_background_task(call, f"{DOMAIN} tell call")
    done, _ = await asyncio.wait({task}, timeout=CALL_TIMEOUT_S)
    return task.result() if done else True


async def _async_deliver(hass: Any, action: str, w: dict[str, Any], sender: str, text: str) -> str:
    """Say it ("<sender>: <text>"), or send it to the phone under the sender's
    name; a speech that failed goes to the phone too. "spoken", "phone",
    "failed" (a call was made and none went) or "no_route" (nothing to try)."""
    if action == "speak":
        if await _async_within(hass, _async_speak(hass, *w["speak"], f"{sender}: {text}")):
            return "spoken"
        _bump(hass, "failed")
    elif w["quiet"]:
        _bump(hass, "skip_quiet")
    elif w["no_announce"]:
        _bump(hass, "skip_no_announce")
    if w["phone"]:
        if await _async_within(hass, _async_phone(hass, w["phone"], sender, text)):
            return "phone"
        _bump(hass, "failed")
    return "failed" if action == "speak" or w["phone"] else "no_route"


async def _async_in_turn(hass: Any, store: TellStore, to: str, action: str, w: dict[str, Any], sender: str, text: str) -> str:
    """_async_deliver, one at a time for a person and in the order asked for: two speeches never talk over each
    other on one speaker."""
    async with store.turn.setdefault(to, asyncio.Lock()):
        return await _async_deliver(hass, action, w, sender, text)


async def _async_deliver_waiting(hass: Any, store: TellStore, m: dict[str, Any], action: str, w: dict[str, Any]) -> None:
    """A waiting message that is due, in a task of its own (the poll starts
    it and never waits for it). It is marked while it runs (store.going), so
    it is not started twice and cannot be cancelled once it is being said.
    With the switch turned off, the licence lapsed or a factory reset
    meanwhile (async_clear: the queue is empty) nothing of it is written
    back. Only an error's type is logged: nothing here may put a message's
    words in the log."""
    try:
        state = await _async_in_turn(hass, store, str(m.get("to")), action, w, str(m.get("from") or ""), str(m.get("text") or ""))
        if m in store.queue:
            store.done(m, state, time.time())
            if state != "failed":
                _bump(hass, state)
            await store.async_save()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Tell a person: a delivery ended early (%s)", type(err).__name__)
    finally:
        store.going.discard(m.get("id"))


def _now_view(hass: Any) -> tuple[list[Any], dict[str, Any]]:
    """The presence engine's objects and each one's room this poll, as the poll hands them to async_poll."""
    pc = (hass.data.get(DOMAIN) or {}).get("presence_coordinator")
    data = getattr(pc, "data", None)
    return (list(data.values()) if isinstance(data, dict) else []), (getattr(pc, "_last_candidate", None) or {})


async def async_poll(hass: Any, result: dict[str, Any], last_candidate: dict[str, Any] | None = None,
                     now: float | None = None) -> None:
    """Called by the presence poll with its result and each key's room this
    poll. Nothing while the switch is off; with it on, nothing but one look
    while no message waits. It decides, and hands a message that is due to
    a task of its own (_async_deliver_waiting): no speaker and no phone is
    waited for here. One at a time for a person, the oldest first; the next
    goes on a later poll, once that one has ended."""
    if not switched_on(hass):
        return
    if not ha_ok():
        return
    store = await async_get_store(hass)
    if not store.queue:
        return
    if not allowed(hass):
        await async_clear(hass)              # the licence lapsed with messages waiting: nothing is said, and their text goes
        return
    now = time.time() if now is None else now
    where = places(hass, result.values(), last_candidate, only={m.get("to") for m in store.queue})
    busy = {m.get("to") for m in store.queue if m.get("id") in store.going}
    changed = False
    for m in list(store.queue):
        if m.get("id") in store.going:           # being delivered: its own task ends it
            continue
        w = where.get(m.get("to"))
        at = float(m.get("at") or 0)
        if w is None or now >= at + HOLD_S:      # kept its 12 hours, or its person is no longer in Home Assistant
            store.done(m, "expired", now)
            _bump(hass, "expired")
            changed = True
            continue
        if not w["home"]:
            if m.get("why") != "out":            # out again before it was delivered: held as it was
                m["why"], m["until"] = "out", at + HOLD_S
                changed = True
            continue
        if m.get("why") == "out":                # home: a speaking room within ARRIVE_S, else the phone
            m["why"], m["until"] = "arrived", now + ARRIVE_S
            changed = True
        action = decide(w, str(m.get("why") or ""), now >= float(m.get("until") or 0))
        if action == "wait" or m.get("to") in busy:
            continue
        busy.add(m.get("to"))
        store.going.add(m.get("id"))
        hass.async_create_background_task(_async_deliver_waiting(hass, store, m, action, w), f"{DOMAIN} tell")
    store.forget_old(now)
    if changed:
        await store.async_save()


def _refuse_off(connection: Any, msg: dict[str, Any]) -> None:
    """A command while Tell a person is not enabled: on a Home Assistant too old for it, that is why; else it is off."""
    old = not ha_ok()
    connection.send_error(msg["id"], OLD_HA_CODE if old else OFF_CODE, OLD_HA_MESSAGE if old else OFF_MESSAGE)


# ── the panel's commands ────────────────────────────────────────────────────

@websocket_api.websocket_command({"type": "padspan_ha/tell_send", vol.Required("person"): id_text,
                                  vol.Required("message"): vol.All(_text_up_to(MESSAGE_MAX, "a message"), vol.Length(min=1))})
@websocket_api.async_response
async def ws_tell_send(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Tell a person: says the message in the room they are in, else sends it to their phone, else holds it until they are home."""
    if not enabled(hass):
        _refuse_off(connection, msg)
        return
    user = getattr(connection, "user", None)
    if SEND_NEEDS_ADMIN and getattr(user, "is_admin", False) is not True:
        connection.send_error(msg["id"], "unauthorized", "Only an administrator can send a message")
        return
    text = msg["message"].strip()
    st = hass.states.get(msg["person"]) if msg["person"].startswith("person.") else None
    # A blank message is bad input; a person this house doesn't have is "not_found" (invalid_format is what Home
    # Assistant answers a message its schema refuses: tests_ha holds a well-formed one never gets it).
    if not text:
        connection.send_error(msg["id"], "invalid_format", "Write a message.")
        return
    if st is None:
        connection.send_error(msg["id"], "not_found", "That person is not in Home Assistant.")
        return
    now, uid = time.time(), str(getattr(user, "id", "") or "")
    sent_at = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_SENT, {})
    if now - sent_at.get(uid, 0) < RATE_S:
        connection.send_error(msg["id"], "too_fast", "Wait a few seconds before the next message.")
        return
    # Whoever sends them: one account (a wall screen's) cannot make a room speak without end.
    got = hass.data[DOMAIN].setdefault(_DATA_GOT, {}).setdefault(st.entity_id, [])
    got[:] = [t for t in got if now - t < TO_ONE_S]
    if len(got) >= TO_ONE_MAX:
        connection.send_error(msg["id"], "too_many_to_one", "Too many messages for one person in a minute. Wait a little.")
        return
    store = await async_get_store(hass)
    w = places(hass, *_now_view(hass), only={st.entity_id})[st.entity_id]
    action = decide(w, "", False)
    waits = action in ("hold", "wait")
    if waits and (len(store.queue) >= QUEUE_MAX or sum(1 for m in store.queue if m.get("to") == st.entity_id) >= PER_PERSON_MAX):
        connection.send_error(msg["id"], "too_many", "Too many messages are waiting. Cancel one, or wait until they are delivered.")
        return
    sent_at[uid] = now
    got.append(now)
    sender = str(getattr(user, "name", "") or "PadSpan")[:NAME_MAX]
    _bump(hass, "sent")
    if waits:
        m = {"id": "tm_" + os.urandom(4).hex(), "to": st.entity_id, "from": sender, "from_id": uid, "text": text, "at": now,
             "until": now + (HOLD_S if action == "hold" else SETTLE_S), "why": "out" if action == "hold" else "moving"}
        store.queue.append(m)
        await store.async_save()
        if action == "hold":
            _bump(hass, "held")
        connection.send_result(msg["id"], {"state": "held" if action == "hold" else "waiting", "room": w["room"],
                                           "until": m["until"], "message_id": m["id"]})
        return
    # Delivered at once, and waited for here (never in the poll) so the answer is what came of it.
    state = await _async_in_turn(hass, store, st.entity_id, action, w, sender, text)
    if enabled(hass):                            # switched off meanwhile: nothing of it is kept
        store.last[f"{uid}|{st.entity_id}"] = {"state": state, "at": now}
    if state != "failed":
        _bump(hass, state)
    connection.send_result(msg["id"], {"state": state, "room": w["room"] if state == "spoken" else None, "until": None})


@websocket_api.websocket_command({"type": "padspan_ha/tell_room", vol.Required("room"): vol.All(_text_up_to(NAME_MAX, "a room"), vol.Length(min=1)),
                                  vol.Required("message"): vol.All(_text_up_to(MESSAGE_MAX, "a message"), vol.Length(min=1))})
@websocket_api.async_response
async def ws_tell_room(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Announce in a room: says the message on what can speak in that room now, whoever is there, or says at once that nothing can.

    The owner, 2026-12-06: "Add it. The room feature". What speaks is _speaker's (the room's Assist satellite, else a
    matched player that gives the music back, else one with no music to lose). Tell a person's switch, licence, sender
    rule, limits and quiet hours; no phone and no waiting."""
    if not enabled(hass):
        _refuse_off(connection, msg)
        return
    user = getattr(connection, "user", None)
    if SEND_NEEDS_ADMIN and getattr(user, "is_admin", False) is not True:
        connection.send_error(msg["id"], "unauthorized", "Only an administrator can send a message")
        return
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    text, room = msg["message"].strip(), msg["room"].strip()
    area = _area_id(hass, room) if room else None
    if not text:
        connection.send_error(msg["id"], "invalid_format", "Write a message.")
        return
    if area is None:
        connection.send_error(msg["id"], "not_found", "That room is not in Home Assistant.")
        return
    if quiet_now(str(_settings(hass).get("tell_quiet") or ""), dt_util.now()):
        connection.send_error(msg["id"], "quiet_hours", "It is quiet hours: nothing is said in a room now.")
        return
    now, uid = time.time(), str(getattr(user, "id", "") or "")
    sent_at = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_SENT, {})
    if now - sent_at.get(uid, 0) < RATE_S:
        connection.send_error(msg["id"], "too_fast", "Wait a few seconds before the next message.")
        return
    got = hass.data[DOMAIN].setdefault(_DATA_GOT, {}).setdefault(f"area:{area}", [])
    got[:] = [t for t in got if now - t < TO_ONE_S]
    if len(got) >= TO_ONE_MAX:
        connection.send_error(msg["id"], "too_many_to_one", "Too many messages for one room in a minute. Wait a little.")
        return
    speak, _ = _speaker(hass, room)
    if not speak:
        connection.send_error(msg["id"], "no_speaker", "Nothing in that room can speak now without stopping the music.")
        return
    sent_at[uid] = now
    got.append(now)
    sender = str(getattr(user, "name", "") or "PadSpan")[:NAME_MAX]
    _bump(hass, "room_sent")
    store = await async_get_store(hass)
    async with store.turn.setdefault(f"area:{area}", asyncio.Lock()):
        said = await _async_within(hass, _async_speak(hass, *speak, f"{sender}: {text}"))
    if said:
        _bump(hass, "room_spoken")
    else:
        _bump(hass, "failed")
    connection.send_result(msg["id"], {"state": "spoken" if said else "failed", "room": room})


@websocket_api.websocket_command({"type": "padspan_ha/tell_status"})
@websocket_api.async_response
async def ws_tell_status(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Tell a person: whether it is on, where a message for each person would go now, the rooms an announcement can be said in now, and the caller's own waiting messages (never their text)."""
    out: dict[str, Any] = {"enabled": enabled(hass), "people": [], "rooms": [], "waiting": [], "last": {}}
    if not out["enabled"]:
        connection.send_result(msg["id"], out)
        return
    out["rooms"] = speaking_rooms(hass)
    store = await async_get_store(hass)
    uid = str(getattr(getattr(connection, "user", None), "id", "") or "")
    where = places(hass, *_now_view(hass))
    for eid, w in sorted(where.items(), key=lambda kv: (kv[1]["name"].lower(), kv[0])):
        out["people"].append({"id": eid, "name": w["name"], "home": w["home"], "room": w["room"],
                              "speak": decide(w, "", False) in ("speak", "wait"), "phone": bool(w["phone"])})
    out["waiting"] = [{k: m.get(k) for k in ("id", "to", "at", "until", "why")} for m in store.queue if m.get("from_id") == uid]
    store.forget_old(time.time())
    out["last"] = {k.partition("|")[2]: v for k, v in store.last.items() if k.partition("|")[0] == uid}
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({"type": "padspan_ha/tell_cancel", vol.Required("message_id"): id_text})
@websocket_api.async_response
async def ws_tell_cancel(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Cancels a waiting message, its text deleted: its sender, or an administrator. One being delivered now is too late to cancel."""
    if not enabled(hass):
        _refuse_off(connection, msg)
        return
    store = await async_get_store(hass)
    user = getattr(connection, "user", None)
    m = next((m for m in store.queue if m.get("id") == msg["message_id"]), None)
    if m is None:
        connection.send_error(msg["id"], "not_found", "That message is no longer waiting.")
        return
    if m.get("from_id") != str(getattr(user, "id", "") or "") and getattr(user, "is_admin", False) is not True:
        connection.send_error(msg["id"], "unauthorized", "Only its sender or an administrator can cancel a message")
        return
    if m.get("id") in store.going:
        connection.send_error(msg["id"], "too_late", "That message is being delivered now.")
        return
    store.done(m, "cancelled", time.time())
    await store.async_save()
    _bump(hass, "cancelled")
    connection.send_result(msg["id"], {"cancelled": True})


WS_COMMANDS = (ws_tell_send, ws_tell_room, ws_tell_status, ws_tell_cancel)
