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
is read or written.

WHO IS WHERE is the map's own rule (person_place, held to
views/live_aboard_tracked.js peopleOf on one table): the thing picked for a
person in People & devices, else one linked to their trackers or named as
they are. Only a radio thing heard within ROOM_FRESH_S gives a room; a room
known only from a Home Assistant tracker goes to the phone. Home or out is
presence_rules.person_home, as everywhere.

THE LADDER, run when a message is sent and on each poll while one waits:
  speak   home, the room settled (the room shown is this poll's own room for
          their thing: a room shown lags a move by up to Room Change Delay)
          and outside quiet hours: an Assist satellite in the room's Home
          Assistant area (assist_satellite.announce), else the room's first
          matched Audio player that gives the music back after speech
          (RESTORING), through tts.speak, never from its cache
  phone   home with no such speaker, no text-to-speech entity, a speech that
          failed, quiet hours, or still moving after SETTLE_S: the Companion
          App phone behind one of their device trackers, through the alerts'
          own sender
  hold    out: kept until they are home, HOLD_S at most. Home again, the
          ladder runs again; with no speaking room within ARRIVE_S, the phone
  refuse  home with neither a speaker nor a phone: answered at once, nothing
          kept

WHAT IS KEPT: only a message that waits, in .storage/padspan_ha.tell, saved at
once on every change; no file until the first one waits. Its text is deleted
when it is delivered, cancelled or expires, when the feature is switched off
and on a factory reset. How each sender's last message to a person ended (a
word and a time, no text) is kept OUTCOME_KEEP_S. None of it is in the
settings, PadSpan's own backups, the diagnostics or the opt-in report, and the
text is never logged: a call that fails is logged by its error's type alone.

Counts for the opt-in report (telemetry TELL_EVENTS): words only, never a
name, a room or a message.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DATA_SETTINGS, DOMAIN
from .guest_tags import quiet_now
from .presence_rules import _finite, _low, home_context, person_home, place_name, placed_in_house
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable
from .screens import MESSAGE_MAX, NAME_MAX
from .ws_common import _text_up_to, id_text

_LOGGER = logging.getLogger(__name__)

# ── The owner's four open choices (2026-12-06): each is one line to change ──
# 1. Who has it: PadSpan Pro ("free": everyone). The panel reads the answer (settings.tell_allowed), never the rung.
LICENCE_TIER = "pro"
# 2. A room whose only matched player is another kind (Google Cast, HEOS, a TV) is not spoken in: the phone instead.
#    True: speak on any matched player, music stopped or not.
SPEAK_ON_ANY_PLAYER = False
# 3. Any signed-in user may send, a wall screen's user too; the message carries that user's name. True: administrators only.
SEND_NEEDS_ADMIN = False
# 4. Someone who is out is reached from the sheet's "To" list alone (views/tell.js TO_INCLUDES_OUT); there is no service
#    and no menu line for it.

SETTING = "tell_enabled"
STORE_KEY = "padspan_ha.tell"
DATA_TELL = "_tell_store"
_DATA_SENT = "_tell_sent_at"          # {user id: when they last sent}, in memory
# The integrations whose players give the music back after speech (tts.speak plays as an announcement on them).
RESTORING = ("sonos", "music_assistant", "squeezebox")
ROOM_FRESH_S = 60                     # only a radio thing heard this recently gives a room
SETTLE_S = 45                         # home and still moving this long after sending: the phone (Room Change Delay is 40 s)
ARRIVE_S = 90                         # held, then home: no speaking room this long after: the phone
HOLD_S = 12 * 3600                    # a held message expires
PER_PERSON_MAX, QUEUE_MAX = 5, 20     # messages waiting, for one person and in all
RATE_S = 5                            # one message per user in this long
OUTCOME_KEEP_S = 24 * 3600            # how a message ended is kept this long, without its text
OFF_CODE = "tell_off"
OFF_MESSAGE = "Tell a person is off. Turn it on in Settings → Tracking → Phones and guest tags."


def _settings(hass: Any) -> dict[str, Any]:
    st = (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(DATA_SETTINGS)
    return (st.data if st else None) or {}


def switched_on(hass: Any) -> bool:
    return _settings(hass).get(SETTING) is True


def allowed(hass: Any) -> bool:
    """This install's licence has it (LICENCE_TIER)."""
    from .licence import hass_tier_at_least  # noqa: PLC0415
    return hass_tier_at_least(hass, LICENCE_TIER)


def enabled(hass: Any) -> bool:
    return switched_on(hass) and allowed(hass)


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
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(DATA_TELL)
    if st is None:
        st = dom[DATA_TELL] = TellStore(hass)
    await st.async_load()
    return st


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

    def trackers_of(st: Any) -> list[str]:
        attrs = getattr(st, "attributes", None) or {}
        got = attrs.get("device_trackers")
        return [str(t) for t in [*(got if isinstance(got, list) else []), attrs.get("source")] if t]

    first_on: dict[str, str] = {}
    for st in people:
        if st.entity_id not in picks:
            for t in trackers_of(st):
                first_on.setdefault(t, st.entity_id)
    taken = set(owner)
    out: dict[str, dict[str, Any] | None] = {}
    for st in people:
        eid = st.entity_id
        if eid in picks:
            things = [by_key[k] for k in picks[eid] if owner.get(k) == eid and k in by_key]
            out[eid] = next((o for o, spot in things if spot), things[0][0] if things else None)
            continue
        attrs = getattr(st, "attributes", None) or {}
        trackers = {t for t in trackers_of(st) if first_on.get(t) == eid}
        names = {_low(attrs.get("friendly_name") or eid[7:].replace("_", " "))}
        for t in trackers:
            names.add(_low((getattr(hass.states.get(t), "attributes", None) or {}).get("friendly_name")))
            names.add(_low(t.partition(".")[2].replace("_", " ")))
        names.discard("")
        out[eid] = None
        for key, o, _spot in pool:
            label = _low(o.get("best_name") or o.get("user_label") or o.get("private_ble_name") or o.get("name"))
            links = o.get("linked_entities")
            if key not in taken and ((isinstance(links, list) and trackers & {str(e) for e in links}) or (label and label in names)):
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
    and gives the music back after speech, where there is a text-to-speech
    entity: ("player", entity)."""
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
        for eid in here:
            if SPEAK_ON_ANY_PLAYER or _platform(hass, eid) in RESTORING:
                return (("player", eid) if tts_entity(hass) else None), False
        return None, bool(here)
    except Exception:  # noqa: BLE001 — a registry not ready: nothing speaks, the phone is tried
        _quiet_error("tell:speaker")
        return None, False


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
    no_announce, phone}. room: the room PadSpan shows them in, from a radio
    thing heard within ROOM_FRESH_S alone. settled: this poll's own room for
    that thing is the room shown. speak: what can speak in the room shown
    (_speaker), nothing in quiet hours; while the room is not settled, what
    can speak there or in this poll's room, which is only a reason to wait
    (one poll that hears them nearer the next room is not a move)."""
    home = person_home(hass, st, ctx)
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
# be written to the log with the call's data, the message among it.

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


async def _async_deliver(hass: Any, action: str, w: dict[str, Any], sender: str, text: str) -> str:
    """Say it ("<sender>: <text>"), or send it to the phone under the sender's
    name; a speech that failed goes to the phone too. "spoken", "phone",
    "failed" (a call was made and none went) or "no_route" (nothing to try)."""
    if action == "speak":
        if await _async_speak(hass, *w["speak"], f"{sender}: {text}"):
            return "spoken"
        _bump(hass, "failed")
    elif w["quiet"]:
        _bump(hass, "skip_quiet")
    elif w["no_announce"]:
        _bump(hass, "skip_no_announce")
    if w["phone"]:
        if await _async_phone(hass, w["phone"], sender, text):
            return "phone"
        _bump(hass, "failed")
    return "failed" if action == "speak" or w["phone"] else "no_route"


def _now_view(hass: Any) -> tuple[list[Any], dict[str, Any]]:
    """The presence engine's objects and each one's room this poll, as the poll hands them to async_poll."""
    pc = (hass.data.get(DOMAIN) or {}).get("presence_coordinator")
    data = getattr(pc, "data", None)
    return (list(data.values()) if isinstance(data, dict) else []), (getattr(pc, "_last_candidate", None) or {})


async def async_poll(hass: Any, result: dict[str, Any], last_candidate: dict[str, Any] | None = None,
                     now: float | None = None) -> None:
    """Called by the presence poll with its result and each key's room this
    poll. Nothing while the switch is off; with it on, nothing but one look
    while no message waits."""
    if not switched_on(hass):
        return
    store = await async_get_store(hass)
    if not store.queue:
        return
    if not allowed(hass):
        await async_clear(hass)              # the licence lapsed with messages waiting: nothing is said, and their text goes
        return
    now = time.time() if now is None else now
    where = places(hass, result.values(), last_candidate, only={m.get("to") for m in store.queue})
    changed = False
    for m in list(store.queue):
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
        if action == "wait":
            continue
        state = await _async_deliver(hass, action, w, str(m.get("from") or ""), str(m.get("text") or ""))
        store.done(m, state, now)
        if state != "failed":
            _bump(hass, state)
        changed = True
    store.forget_old(now)
    if changed:
        await store.async_save()


# ── the panel's commands ────────────────────────────────────────────────────

@websocket_api.websocket_command({"type": "padspan_ha/tell_send", vol.Required("person"): id_text,
                                  vol.Required("message"): vol.All(_text_up_to(MESSAGE_MAX, "a message"), vol.Length(min=1))})
@websocket_api.async_response
async def ws_tell_send(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Tell a person: says the message in the room they are in, else sends it to their phone, else holds it until they are home."""
    if not enabled(hass):
        connection.send_error(msg["id"], OFF_CODE, OFF_MESSAGE)
        return
    user = getattr(connection, "user", None)
    if SEND_NEEDS_ADMIN and getattr(user, "is_admin", False) is not True:
        connection.send_error(msg["id"], "unauthorized", "Only an administrator can send a message")
        return
    text = msg["message"].strip()
    st = hass.states.get(msg["person"]) if msg["person"].startswith("person.") else None
    if st is None or not text:
        connection.send_error(msg["id"], "invalid_format", "Pick a person and write a message.")
        return
    now, uid = time.time(), str(getattr(user, "id", "") or "")
    sent_at = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_SENT, {})
    if now - sent_at.get(uid, 0) < RATE_S:
        connection.send_error(msg["id"], "too_fast", "Wait a few seconds before the next message.")
        return
    store = await async_get_store(hass)
    w = places(hass, *_now_view(hass), only={st.entity_id})[st.entity_id]
    action = decide(w, "", False)
    waits = action in ("hold", "wait")
    if waits and (len(store.queue) >= QUEUE_MAX or sum(1 for m in store.queue if m.get("to") == st.entity_id) >= PER_PERSON_MAX):
        connection.send_error(msg["id"], "too_many", "Too many messages are waiting. Cancel one, or wait until they are delivered.")
        return
    sent_at[uid] = now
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
    state = await _async_deliver(hass, action, w, sender, text)
    store.last[f"{uid}|{st.entity_id}"] = {"state": state, "at": now}
    if state != "failed":
        _bump(hass, state)
    connection.send_result(msg["id"], {"state": state, "room": w["room"] if state == "spoken" else None, "until": None})


@websocket_api.websocket_command({"type": "padspan_ha/tell_status"})
@websocket_api.async_response
async def ws_tell_status(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Tell a person: whether it is on, where a message for each person would go now, and the caller's own waiting messages (never their text)."""
    out: dict[str, Any] = {"enabled": enabled(hass), "people": [], "waiting": [], "last": {}}
    if not out["enabled"]:
        connection.send_result(msg["id"], out)
        return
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
    """Cancels a waiting message, its text deleted: its sender, or an administrator."""
    if not enabled(hass):
        connection.send_error(msg["id"], OFF_CODE, OFF_MESSAGE)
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
    store.done(m, "cancelled", time.time())
    await store.async_save()
    _bump(hass, "cancelled")
    connection.send_result(msg["id"], {"cancelled": True})


WS_COMMANDS = (ws_tell_send, ws_tell_status, ws_tell_cancel)
