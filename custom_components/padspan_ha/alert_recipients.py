# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Who an alert tells: chosen by the owner, saved, and shown. Never picked when it is sent.

Until 0.38.375 an alert with no target ("Auto-detect"), and the house's notices with no Follow target saved, worked out
whom to tell each time one was sent: the first notify target, one with "mail" in its name first, and an address typed
beside it handled by its own rules. So who was told changed when a notify target was added, renamed or removed, and
could be someone nobody named. The owner's decision (2026-12-24): freeze today's pick.

A RECIPIENT is a place the owner can name, kept as a pair (notify target, address):
  (target, "")        that target: a phone, a group, a mail service with its own list...
  ("", address)       that address. Which service mails it is chosen when it is sent, among the ones that mail who
                      they are told (presence_coordinator.async_send_to): the address is the recipient, the service is
                      not, so an address is still mailed when the service that was up at the update is not.
  (target, address)   that target told that address (an alert saved so before the update; SMTP or Google Mail now).

  async_send_alert           a Follow alert: to its places (recipients). One still on Auto-detect goes by v0.38.374's
                             own sender (alert_rule_374) until it is saved with its places: until the house is saved
                             (house_saved), and for one from before the update that arrives later (unseen), until it
                             is saved too. One changed back to Auto-detect after it was saved (an edit in 0.38.360) goes
                             to nobody: the form says "nobody to tell: pick where to send". An alert whose places the
                             owner picks is his at once; a save with no rows of one the page showed waiting, or
                             still waiting, changes nothing about its places (left_as_stored).
  async_send_notice          a notice of the house (alarms and the robovac's beacon: kind "alarm"; Vacation Mode turned
                             off: "vacation"). Saved house (notice_places): the places the Follow alerts are saved to
                             send to, read now (an owner's choice, so a phone changed in Follow changes them, as
                             before), the ones an administrator added in Settings (notice_targets), and, for an alarm in
                             a house whose Follow alerts give no place, the one saved at the update (notice_fallback).
                             Vacation Mode never had that stand-in, and has none. Before the house is saved:
                             v0.38.374's own loop, and the places an administrator added, at once. Never one place
                             twice for the same person (distinct). While PadSpan's alerts are still loading where it
                             goes is NOT_KNOWN: held, said once they are in. Once their load has FAILED at this start
                             (alerts_failed): the places saved in Settings (backup_places), once.
  async_freeze(hass)         saves the house, once, when it has settled: Home Assistant started, PadSpan's stores
                             loaded, every config entry of an integration that may give a notify target loaded (in any
                             other state of Home Assistant's own list it waits: still setting up, retrying, failed with
                             an expired login...), no SMTP notify entity down, and the same answer read twice a check
                             apart. Worked out from what the house HAS (every enabled notify entity, with a state or
                             not; the services), never from what answers at that second. A settled house with nobody to
                             pick is saved to nobody, for good: the owner picks. While it waits, Settings and the Follow
                             form say what for (unsettled, the readings that keep changing) and that choosing the places
                             ends it; the usage report counts the houses waiting and why (WAIT_WORDS), never a name.
                             What it cannot see: a notify platform set up in YAML that failed once with no retry, or a
                             custom integration that registers its services long after the start (two readings a check
                             apart can agree before it does). Neither leaves a mark in Home Assistant to wait for.
  problem(hass, pairs, kept) why a list can't be saved, or None. A place saved before is kept as it is; only a new or
                             changed one is checked, and only for what cannot work.

Nothing the update writes changes the fields an older PadSpan, or the update itself, reads: notify_service and email
stay as they were, so working anything out again (a restore of the settings alone, a save that half failed, a trip to
0.38.360 and back) gives the same answer, never "the saved ones plus the old pick". Only the owner's save writes them
(with_recipients): to one of his places an older PadSpan can send to, or as they were. An older PadSpan still sends
by its own rules (the note and the manual say what it does with what it does not know).
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from .const import DATA_ALERTS, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

MAX_RECIPIENTS = 10      # one alert's list, and the notices' added ones: more rows than a form shows on one screen
_TEXT_MAX = 254          # the longest address (RFC 5321), and longer than any notify target's name
FOLLOW_TARGETS_MAX = 5   # the Follow alerts a notice of the house reads, as alert_store.follow_alert_targets always did
# How often an unsaved house is looked at again. It only sets how soon: the old pick is saved when two readings this
# far apart agree, and until then everything goes exactly as before. Home Assistant's own setup retry starts at seconds
# and grows; a minute is between its early tries.
CHECK_EVERY_S = 60
_DATA_SEEN = "_alert_recipients_seen"     # (the last reading, when): two readings agree only CHECK_EVERY_S / 2 apart or more
_DATA_TIMER = "_alert_recipients_timer"


class _NotKnown:
    """Where a notice goes is NOT KNOWN: PadSpan's alerts have not loaded, so the places the Follow alerts give cannot
    be read. Never "nobody", never an empty list: it has no truth value, so `x or []` on it raises instead of passing
    it off as "no Follow place" (which sent an alarm to the stand-in in a saved house: R-14). Test it with
    `is NOT_KNOWN`. A notice then goes to nobody, shows in Home Assistant's own notification, and is said once to all
    its places when the alerts have loaded (async_alerts_loaded). Once their load has failed at this start, it is not
    this: the notice goes to the places saved in Settings (backup_places), and one held meanwhile is said there."""

    def __bool__(self) -> bool:
        raise TypeError("NOT_KNOWN is not nobody: test it with `is NOT_KNOWN`")

    def __repr__(self) -> str:
        return "NOT_KNOWN"


NOT_KNOWN = _NotKnown()
_DATA_HELD = "_alert_recipients_held"       # notices asked while it was not known, said once the alerts are in


def _pair(value: Any) -> tuple[str, str] | None:
    """(target, address) from a saved or sent pair; None when it is none."""
    if isinstance(value, dict):
        value = (value.get("target"), value.get("address"))
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(isinstance(v, str) or v is None for v in value):
        return None
    target, address = (str(v or "").strip() for v in value)
    if len(target) > _TEXT_MAX or len(address) > _TEXT_MAX:
        return None
    return target, address


def clean(value: Any) -> list[tuple[str, str]] | None:
    """A list of pairs as saved or sent, each once, in order, rows with nothing in them left out; None when it is not
    such a list at all."""
    if not isinstance(value, (list, tuple)):
        return None
    out: list[tuple[str, str]] = []
    for item in value:
        p = _pair(item)
        if p is None:
            return None
        if any(p) and p not in out:
            out.append(p)
    return out


def _once(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [p for i, p in enumerate(pairs) if p not in pairs[:i]]


def _old_fields(cfg: dict[str, Any]) -> tuple[str, str]:
    return str(cfg.get("notify_service") or "").strip(), str(cfg.get("email") or "").strip()


def decided(cfg: Any) -> bool:
    """Its places are saved (by the owner's form or at the update) and no older PadSpan changed the alert since."""
    return isinstance(cfg, dict) and isinstance(cfg.get("recipients"), list) and _pair(cfg.get("recipients_of")) == _old_fields(cfg)


def recipients(cfg: Any) -> list[tuple[str, str]]:
    """A Follow alert's saved places: its list, or its one chosen target; [] when nobody is chosen (saved so, or on
    Auto-detect and not saved yet)."""
    if not isinstance(cfg, dict):
        return []
    if decided(cfg):
        return clean(cfg.get("recipients")) or []
    old = _old_fields(cfg)
    return [old] if old[0] else []


def watch_rooms(cfg: Any) -> list[Any]:
    """The rooms a Follow alert's room changes are told for; [] for every room. Read through its type, as every stored
    field here: a value that is not a list (a hand-edited file) is every room, which is what the forms show for it
    (views/alert_recipients.js alertOf) and what their Save writes. As a string it was read letter by letter ("Hall"
    told a move into "Hal" too), and as a number it raised, and that alert's room changes were skipped."""
    rooms = cfg.get("watch_rooms") if isinstance(cfg, dict) else None
    return rooms if isinstance(rooms, list) else []


def waiting(cfg: Any) -> bool:
    """On Auto-detect and not saved with its places yet: it goes by v0.38.374's rule until it is."""
    return isinstance(cfg, dict) and not decided(cfg) and not _old_fields(cfg)[0]


def unseen(cfg: Any) -> bool:
    """On Auto-detect and never saved by 0.38.375 or later: no recipients_of, the mark every save since writes. Such an
    alert comes from before the update (its file, a backup of it restored, one made in an older PadSpan after going
    back to it): under v0.38.374 it had places, the old pick's, and it keeps them: it goes by v0.38.374's rule until it
    is saved with them, whenever it arrives. One that has the mark and is on Auto-detect again was changed back by an
    older PadSpan after it was saved: it tells nobody until its places are picked."""
    return waiting(cfg) and "recipients_of" not in cfg


# What the update's save wrote, the server's, never the page's; the update's save writes all of them each time it saves
# an alert (_apply_alerts), so none is left from an earlier save. True while the rows are its rows: the places it
# picked, the alarms' share, and that an administrator's Save now wrote those places (saved_now, which the form's
# words for the pick go by).
_UPDATE_MARKS = ("picked_at_update", "notice_places", "saved_now")
# True of the alert whatever its rows: the address nothing could mail then (until a row of the owner's tells it).
_SAVE_MARKS = ("address_not_used",)


def _without_pick(hass: Any, pairs: list[tuple[str, str]]) -> tuple[str, str] | None:
    """The first of these places an older PadSpan sends to as this one does, with nothing picked: a row naming a target,
    as it is; an address on its own row, through the service that mails it now (the one async_send_to would use), told
    that address. None when no row is such a place. ("", address) is never written: an older PadSpan reads it as
    Auto-detect with an address, and may tell the old pick as well."""
    for target, address in pairs:
        if target:
            return target, address
        if hass is not None:
            from .presence_coordinator import _address_targets  # noqa: PLC0415
            reach = _address_targets(hass, address, True)[0]
            if reach:
                return _as_pair(hass, reach[0])[0], address
    return None


def with_recipients(cfg: dict[str, Any], pairs: list[tuple[str, str]], before: Any = None, hass: Any = None) -> dict[str, Any]:
    """`cfg` saved by the owner to these places (`before`: the alert as stored; cfg["_places_state"]: what the page
    showed). Left as stored (left_as_stored): its places, marks and fields exactly as stored. Else the list; and the
    fields an older PadSpan reads (notify_service, email):
      - the places as they were: the fields as they were (an alert saved at the update keeps its fields; the old pick
        written in them would join the alarms there, the second review's B-3);
      - other places: the first an older PadSpan sends to with nothing picked (_without_pick);
        none such: as they were, so it sends where it sent before this save; no place at all (nothing ticked): none.
    What the update's save wrote (_UPDATE_MARKS, _SAVE_MARKS) is the server's, never the page's: kept from the stored
    alert while the places are its places, and picked_at_update, notice_places and saved_now dropped once the owner
    changes them (they are his then, and the house's alarms take his rows); address_not_used stays true of the
    address until one of his rows is told it, and goes then. Changes and returns `cfg`."""
    if left_as_stored(hass, before, pairs, cfg.get("_places_state")):
        # The owner said nothing about its places: as the server has them now, whatever the page sent for them.
        for key in ("recipients", "recipients_of", *_UPDATE_MARKS, *_SAVE_MARKS):
            cfg.pop(key, None)
            if key in before:
                cfg[key] = before[key]
        cfg["notify_service"], cfg["email"] = _old_fields(before)
        return cfg
    was = before if isinstance(before, dict) else {}
    same = bool(was) and recipients(was) == list(pairs)
    cfg["recipients"] = [list(p) for p in pairs]
    first = None if same or not pairs else _without_pick(hass, list(pairs))
    cfg["notify_service"], cfg["email"] = first or (_old_fields(was) if pairs or same else ("", ""))
    cfg["recipients_of"] = list(_old_fields(cfg))
    for key in (*_UPDATE_MARKS, *_SAVE_MARKS):
        cfg.pop(key, None)
        if key in was and (same or key not in _UPDATE_MARKS):
            cfg[key] = was[key]
    if unused_told(pairs, cfg.get("address_not_used"), hass):
        cfg.pop("address_not_used")         # his own rows tell it now: "not among this alert's places" would contradict them
    return cfg


def told_as(address: Any) -> str:
    """The one mailbox a row must be told for this address to count as told (address_not_used): the address as every
    send reads it (presence_coordinator._typed_address: one address, in lower case); "" when it is not one email address
    at all (two with a comma, a word). follow_alert_get gives it to the form (_unused_one_address) for the reason its
    line gives: one address nothing here could mail, or text that is not one email address."""
    from .presence_coordinator import _typed_address  # noqa: PLC0415
    return _typed_address(address) if isinstance(address, str) and address else ""


def unused_mailboxes(address: Any) -> list[str]:
    """The mailboxes found in an address nothing could mail at the update (address_not_used), each as every send reads
    one (presence_coordinator._typed_address: in lower case), in the order typed: one for one address, each of two
    typed with a comma, none for a word. What is not an address is shown to be none and asks nothing of a row."""
    from .presence_coordinator import _typed_address  # noqa: PLC0415
    if not isinstance(address, str):
        return []
    out: list[str] = []
    for part in re.split(r"[,;\s]+", address):
        box = _typed_address(part) if part else ""
        if box and box not in out:
            out.append(box)
    return out


def unused_told(pairs: list[tuple[str, str]], address: Any, hass: Any = None) -> bool:
    """Whether the owner's rows have answered the address nothing could mail at the update: he has rows, and every
    mailbox found in it (unused_mailboxes) is reached by one of them (row_reaches). Then the mark goes (with_recipients)
    and the form's line "typed here before ... not among this alert's places" with it; until then both stay.
    follow_alert_get gives the form what the rule reads (_unused_mailboxes, _unused_reached_by), so the form hides the
    line by it as the rows are edited."""
    if not (isinstance(address, str) and address.strip()):
        return False                        # no such address: nothing to answer
    return bool(pairs) and all(any(row_reaches(hass, p, box) for p in pairs) for box in unused_mailboxes(address))


def row_reaches(hass: Any, pair: tuple[str, str], box: str) -> bool:
    """The one rule for whether a row of an alert's places reaches a mailbox: the row names it (its address, read as
    every send reads one: presence_coordinator._typed_address); or, with no address beside it, its target mails that
    mailbox by its own list (by_own_list). A target told another address mails that one instead."""
    from .presence_coordinator import _typed_address  # noqa: PLC0415
    target, address = pair
    if address:
        return _typed_address(address) == box
    return bool(target) and hass is not None and box in by_own_list(hass, target)


def by_own_list(hass: Any, target: str) -> set[str]:
    """The mailboxes a target, as a row names it, mails when it is told no address: an SMTP service's own list, an
    SMTP entity's own mailbox (also while it is down: it is still that place), a group's members' (the chosen path's
    label for it, presence_coordinator._mailboxes, which the notices read too). Empty: none, or not known."""
    from .presence_coordinator import _mailboxes  # noqa: PLC0415
    try:
        label = _chosen_label(hass, target, True)
        return _mailboxes(hass, label, True) if label else set()
    except Exception:  # noqa: BLE001 — not known: reaches none, so the line stays and the mark with it
        _quiet_error("alert_recipients:by_own_list")
        return set()


def reached_by(hass: Any, address: Any) -> dict[str, list[str]]:
    """For each mailbox of an address nothing could mail at the update (unused_mailboxes): the targets the house has
    that mail it by their own list (by_own_list), named as a row names them. What follow_alert_get gives the form
    (_unused_reached_by), so its line follows row_reaches as the rows are edited."""
    boxes = unused_mailboxes(address)
    if not boxes:
        return {}
    from .presence_coordinator import _registered_notify_entities  # noqa: PLC0415
    try:
        names = {f"notify.{s}" for s in hass.services.async_services().get("notify", {}) if s != "send_message"}
        names |= {st.entity_id for st in hass.states.async_all("notify")} | set(_registered_notify_entities(hass))
    except Exception:  # noqa: BLE001 — not known: none reaches it, as row_reaches finds then
        _quiet_error("alert_recipients:reached_by")
        names = set()
    lists = {t: by_own_list(hass, t) for t in sorted(names)}
    return {box: [t for t, own in lists.items() if box in own] for box in boxes}


def left_as_stored(hass: Any, before: Any, pairs: list[tuple[str, str]], shown: Any) -> bool:
    """Whether a save (or a Send Test) with these rows leaves the alert's places as they are stored now. The one place
    that decides what "no rows" means; the save (ws_follow_alert_save, with_recipients) and the Test (ws_notify) ask it.

    Only rows change an alert's places, and only rows the owner was shown a place for can mean nobody. With no rows, a
    STORED alert is left as stored when
      - the page showed it waiting (`shown`, the _places_state follow_alert_get gave it: "waiting"): it showed no rows
        of its own, only the automatic pick, so the owner said nothing about its places. Read from the page, not from
        the server at Save time: the update's save can come between the page's drawing and the Save (the third
        re-check's N-2), and its places and marks are kept then, never read as "nobody";
      - or it is still waiting now (_due): a page that showed it otherwise (drawn before the alerts had loaded, or
        before a restore) showed no place to take away, and its alarm share is not lost to it (the third review's
        A-new-1).
    A missing record (None, {}) is a new alert: never left as stored, so it can never wait for the old pick; its rows
    are its places, none is nobody (N-1). `shown` is the page's claim: believed only to keep what is stored, it can add
    no place and bring back no pick, for an alert decided or new, whoever sends it."""
    if pairs or not isinstance(before, dict) or not before:
        return False
    return shown == "waiting" or (hass is not None and _due(hass, before))


def stored_tells(hass: Any, before: Any) -> bool:
    """An alert left as stored still tells someone, or still goes by v0.38.374's rule (_due): a save of it with
    something ticked and no rows is not refused for "nobody to tell"."""
    return _due(hass, before) or bool(alert_places(hass, before))


def places_now(hass: Any, cfg: Any) -> dict[str, list[list[str]]] | None:
    """For an alert still waiting for the update's save (_due): what the save would write if it ran now, worked out as
    it does (work_out: from what the house has, a target whose integration is still loading included):
    {"alert": its places, "alarms": what the house's alarms take from it}. None for any other alert, or when it can't
    be worked out. For the form: shown, never sent to by itself."""
    try:
        if not _due(hass, cfg):
            return None
        orig = _old_fields(cfg)
        worked = todays_alert_pick(hass, cfg, True) if sends_today(cfg) else None
        notices = (todays_notice_pick(hass, [orig], True) or []) if any(orig) else []
        return {"alert": [list(p) for p in (worked[0] if worked else [])], "alarms": [list(p) for p in notices]}
    except Exception:  # noqa: BLE001 — the form says only that it waits
        _quiet_error("alert_recipients:places_now")
        return None


def house_saved(hass: Any) -> bool:
    """The house has been saved with its places (notice_fallback is no longer None): from then on the old pick sends
    only for an alert from before the update that arrived since (unseen), until that one is saved too."""
    return _settings(hass).get("notice_fallback") is not None


def alert_places(hass: Any, cfg: Any) -> list[tuple[str, str]]:
    """The places a Follow alert is saved to send to; [] for one still on Auto-detect (v0.38.374's sender has it while
    it waits for the update's save, and nobody after: async_send_alert)."""
    return [] if waiting(cfg) else recipients(cfg)


def send_way(hass: Any, cfg: Any) -> str:
    """Which way a Follow alert goes now (async_send_alert goes by it; the opt-in report counts it, ALERT_SENT_EVENTS):
    "places", its saved places; "nobody", it has none (saved so, or changed back to Auto-detect after it was saved);
    "old_rule", still waiting for the update's save: v0.38.374's own sender."""
    if not waiting(cfg):
        return "places" if recipients(cfg) else "nobody"
    return "nobody" if house_saved(hass) and not unseen(cfg) else "old_rule"


async def async_send_alert(hass: Any, cfg: Any, title: str, message: str, *, link: str = "",
                           context: Any = None) -> list[tuple[str, str, str, Any]]:
    """A Follow alert (see the module's words), the way send_way says: (target, address, what it went through or "",
    why not or None) for each place."""
    from .presence_coordinator import FollowNotifyNotSent, async_send_follow_alert  # noqa: PLC0415
    if not waiting(cfg):
        return await async_send_follow_alert(hass, recipients(cfg), title, message, context, link=link)
    if send_way(hass, cfg) == "nobody":
        return []                       # changed back to Auto-detect after it was saved: nobody, until its places are picked
    if house_saved(hass):
        _keep_checking(hass)            # from before the update, arrived since (by any way into the store): saved soon
    from . import alert_rule_374  # noqa: PLC0415
    from .presence_coordinator import one_send  # noqa: PLC0415
    email = _old_fields(cfg)[1]
    try:
        with one_send():                # each device once, as every alert (presence_coordinator._async_notify)
            label, _to_address, _also = await alert_rule_374.async_send_follow_alert(hass, "", email, title, message,
                                                                                    context, link=link)
        return [("", email, label, None)]
    except FollowNotifyNotSent as err:
        return [("", email, "", err)]


async def async_send_notice(hass: Any, title: str, message: str, what: str, link: str, kind: str) -> Any:
    """A notice of the house (see the module's words): True a place took it, False none did, NOT_KNOWN the alerts are
    not loaded yet, so where it goes cannot be known: then it is sent to nobody, not even to the places an administrator
    added (a notice counted as sent would never reach the Follow alerts' places). Once their load has FAILED at this
    start, the wait would never end: then it goes to the Settings places (backup_places), now, once."""
    from .presence_coordinator import async_send_to  # noqa: PLC0415
    data = _settings(hass)
    added = clean(data.get("notice_targets")) or []
    sent = backup = False
    saved = house_saved(hass)
    if saved:
        places = notice_places(hass, kind)
    else:
        places = NOT_KNOWN if _configs(hass) is None else added
    if places is NOT_KNOWN:
        places = backup_places(hass, kind)          # NOT_KNOWN still, unless the alerts' load has failed
        if places is NOT_KNOWN:
            return NOT_KNOWN
        backup = True
    elif not saved:
        from . import alert_rule_374  # noqa: PLC0415
        from .alert_store import follow_alert_targets  # noqa: PLC0415
        targets = follow_alert_targets(hass, FOLLOW_TARGETS_MAX) or ([] if kind == "vacation" else [("", "")])
        if targets:
            sent = await alert_rule_374.async_send_follow_notice(hass, targets, title, message, what, link)
            # The places an administrator added, at once, but not to someone v0.38.374's loop told already.
            planned = todays_notice_pick(hass, targets) or []
            places = [p for p in distinct(hass, planned + added) if p in added and p not in planned]
    for place in places:
        try:
            await async_send_to(hass, place, title, message, link=link)
            sent = True
        except Exception as err:  # noqa: BLE001 — FollowNotifyNotSent or the call's own
            _LOGGER.warning("%s not sent via %s: %s", what, place[0] or "an address", err)
    if backup and sent:
        from .telemetry import bump  # noqa: PLC0415
        bump(hass, "alert_places:backup_sent")      # a count, never the notice: bump never raises
    return sent


def alerts_failed(hass: Any) -> bool:
    """PadSpan's alerts failed to load at this start (ws_common.store_state "failed": the start marked their load as
    raised): the places the Follow alerts give cannot be read in this run, and no wait for them ends before Home
    Assistant is restarted. Missing and not marked (not got to yet, or taken out since) is not this: not known yet,
    held."""
    from .ws_common import store_state  # noqa: PLC0415
    return _configs(hass) is None and store_state(hass, DATA_ALERTS) == "failed"


def backup_places(hass: Any, kind: str = "alarm") -> Any:
    """Where a notice of the house goes while PadSpan's alerts failed to load (alerts_failed; the owner's choice of
    2026-12-27, "Settings places"): the places saved in Settings → Where alarms go, each exactly as the settings hold
    it, each person once (_notice_list): the one PadSpan kept at the update (notice_fallback: none in a house not saved
    yet, and never for Vacation Mode, which never had it) and the ones an administrator added (notice_targets). The
    Follow alerts' own places cannot be read then. NOT_KNOWN in every other state: the alerts loaded (notice_places and
    v0.38.374's loop decide), still loading (held, said once they are in), or the settings not loaded either (nothing
    is known)."""
    from .ws_common import store_state  # noqa: PLC0415
    if not alerts_failed(hass) or store_state(hass, DATA_SETTINGS) != "loaded":
        return NOT_KNOWN
    try:
        return _notice_list(hass, [], clean(_settings(hass).get("notice_fallback")) or [], kind)
    except Exception:  # noqa: BLE001 — not known: held, as while they load
        _quiet_error("alert_recipients:backup_places")
        return NOT_KNOWN


def hold_notice(hass: Any, notice: dict[str, Any]) -> None:
    """A notice asked while where it goes was NOT_KNOWN: kept (in memory) to be said once the alerts have loaded. An
    alarm's first notice is not kept here: its latch says it again (flood_latch._say_first_notices)."""
    hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_HELD, []).append(dict(notice))


def distinct(hass: Any, places: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The places in order, leaving out what v0.38.374's told step left out, and only that: a target sent to plainly
    already, and an address its people have already (an address on its own, or one an earlier target mails:
    presence_coordinator._told_by). A target is never left out for whom it might reach: a group told an address hands
    it to members whose own people Home Assistant does not say."""
    from .presence_coordinator import _told_by, _typed_address  # noqa: PLC0415
    told: set[str] = set()
    plain: set[str] = set()
    out: list[tuple[str, str]] = []
    for target, address in _once(places):
        if target:
            try:
                label = _chosen_label(hass, target)
            except Exception:  # noqa: BLE001 — not known: kept, and tried
                _quiet_error("alert_recipients:distinct")
                label = None
            if label and not address and label in plain:
                continue
            if label:
                told |= _told_by(hass, label, address)
                plain |= set() if address else {label}
        else:
            mailbox = _typed_address(address)
            if mailbox and mailbox in told:
                continue
            told |= {mailbox} - {""}
        out.append((target, address))
    return out


def _settings(hass: Any) -> dict[str, Any]:
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    data = getattr(st, "data", None)
    return data if isinstance(data, dict) else {}


def _configs(hass: Any) -> dict[str, Any] | None:
    store = (hass.data.get(DOMAIN) or {}).get(DATA_ALERTS)
    data = getattr(store, "data", None) if store is not None else None
    return data if isinstance(data, dict) else None


def _from_follow(hass: Any, cfg: dict[str, Any]) -> tuple[list[tuple[str, str]], Any]:
    """(what this Follow alert gives the house's notices, what counts it once among the first FOLLOW_TARGETS_MAX):
    the places it is saved to send to; for one saved at the update and not changed since, what the notices took from
    it then (notice_places: an address typed with Auto-detect gave them the old pick as well)."""
    orig = _old_fields(cfg)
    if decided(cfg):
        rows = clean(cfg.get("recipients")) or []
        if isinstance(cfg.get("picked_at_update"), list) and rows == (clean(cfg["picked_at_update"]) or []):
            return clean(cfg.get("notice_places")) or [], ("fields", orig)
        return rows, ("rows", tuple(rows))
    if orig[0]:
        return [orig], ("fields", orig)
    if unseen(cfg) and any(orig):       # from before the update, not saved yet: v0.38.374's rule for it, until it is
        _keep_checking(hass)            # arrived since (by any way into the store): saved soon
        return todays_notice_pick(hass, [orig]) or [], ("fields", orig)
    return [], None                     # changed back to Auto-detect after it was saved: nobody, until the owner picks


def _follow_read(hass: Any, configs: dict[str, Any]) -> tuple[list[tuple[str, str]], list[Any]]:
    """(the places the saved house's notices take from the Follow alerts, what counts each once): the first
    FOLLOW_TARGETS_MAX alerts whose places differ."""
    places: list[tuple[str, str]] = []
    counted: list[Any] = []
    for cfg in configs.values():
        if not isinstance(cfg, dict):
            continue
        rows, key = _from_follow(hass, cfg)
        if not rows or key in counted:
            continue
        if len(counted) >= FOLLOW_TARGETS_MAX:
            break
        counted.append(key)
        places += rows
    return places, counted


def follow_places(hass: Any) -> Any:
    """The places the Follow alerts give the house's notices now; NOT_KNOWN when the alerts are not loaded."""
    configs = _configs(hass)
    if configs is None:
        return NOT_KNOWN
    return _once(_follow_read(hass, configs)[0])


def alarms_read(hass: Any, key: str) -> bool:
    """Whether the house's alarms read this alert's places now, so the form may say "Alarms go to ... through this
    alert": in a saved house, it is among the alerts follow_places reads (or has the same places as one); before, its
    fields are among the five pairs v0.38.374's loop reads (alert_store.follow_alert_targets). False ("say nothing")
    when it can't be worked out, as places_now: a form's word never fails the read of every alert."""
    try:
        configs = _configs(hass) or {}
        cfg = configs.get(key)
        if not isinstance(cfg, dict):
            return False
        if not house_saved(hass):
            from .alert_store import follow_alert_targets  # noqa: PLC0415
            return _old_fields(cfg) in follow_alert_targets(hass, FOLLOW_TARGETS_MAX)
        return _from_follow(hass, cfg)[1] in _follow_read(hass, configs)[1]
    except Exception:  # noqa: BLE001 — the form leaves the alarms unsaid
        _quiet_error("alert_recipients:alarms_read")
        return False


def alarm_share(hass: Any, key: str) -> dict[str, Any] | None:
    """What the house's alarms take through this alert beyond its own places, which its form says ("Alarms go to ...
    through this alert") and its Remove takes away (the owner's choice of 2026-12-27, "Add Remove"): {"stops": those
    places, "keep": what its notice_places keeps (its own places among them), "after": where the house's alarms would
    go once they are removed (_notice_list, on the alerts as they would be), and what the press changes for the
    house's alarms, each as sent (_as_sent), by comparing "after" with where they go now (notice_places): "gone", no
    longer told of alarms at all; "still_kept" / "still_other", places among the stops still told afterwards, as the
    place kept at the update standing in (no Follow alert gives one then) or another way (another alert, a place added
    in Settings); "new_kept" / "new_other", told afterwards and not now, the same two ways. The alert's own
    notice_places only shrinks, but the house's alarms can gain someone: they read the first FOLLOW_TARGETS_MAX alerts
    whose places differ, so an alert that gives nothing any more lets the next one in, and with no Follow place left the
    kept one stands in. The confirm names both. None when there is nothing to remove: the house not saved yet
    (v0.38.374's loop reads the alert's old fields then, and picking its places ends that); an alert still waiting, or
    not saved at the update, or changed since (its alarms are its own places then); one whose places the house's
    alarms do not read (alarms_read); or one whose notice_places holds nothing beyond them."""
    try:
        configs = _configs(hass)
        cfg = configs.get(key) if configs is not None else None
        if (not isinstance(cfg, dict) or not house_saved(hass) or waiting(cfg) or not decided(cfg)
                or not isinstance(cfg.get("picked_at_update"), list)):
            return None
        rows = clean(cfg.get("recipients")) or []
        if rows != (clean(cfg["picked_at_update"]) or []) or not alarms_read(hass, key):
            return None
        held = clean(cfg.get("notice_places")) or []
        stops = [p for p in held if p not in rows]
        if not stops:
            return None
        keep = [p for p in held if p in rows]
        now = notice_places(hass, "alarm")
        if now is NOT_KNOWN:
            return None
        follow = _once(_follow_read(hass, {**configs, key: {**cfg, "notice_places": [list(p) for p in keep]}})[0])
        fallback = clean(_settings(hass).get("notice_fallback")) or []
        after = _as_sent(hass, _notice_list(hass, follow, fallback, "alarm"))
        now = _as_sent(hass, now)
        # The kept place stands in only while no Follow alert gives a place; one also added in Settings is that.
        added = _as_sent(hass, clean(_settings(hass).get("notice_targets")) or [])
        kept = [] if follow else [p for p in _as_sent(hass, fallback) if p not in added]
        still = [p for p in _as_sent(hass, stops) if p in after]
        new = [p for p in after if p not in now]
        return {"stops": [list(p) for p in stops], "keep": [list(p) for p in keep], "after": after,
                "gone": [p for p in now if p not in after],
                "still_kept": [p for p in still if p in kept], "still_other": [p for p in still if p not in kept],
                "new_kept": [p for p in new if p in kept], "new_other": [p for p in new if p not in kept]}
    except Exception:  # noqa: BLE001 — nothing offered to remove
        _quiet_error("alert_recipients:alarm_share")
        return None


async def async_remove_alarm_share(hass: Any, key: str, stops: Any) -> dict[str, Any]:
    """Remove this alert's share of the house's alarms (alarm_share), the places its confirm named (`stops`), and only
    if they are still what it would remove: its notice_places keeps what it held among its own places, and nothing else
    about the alert changes (its places, ticks and rooms stay). {"removed": True}; {"removed": False, "share": the share
    now, "changed": True} when the confirm named other places; {"removed": False, "share": None} when there is nothing
    to remove now; "failed" when the alerts could not be stored (nothing changed)."""
    share = alarm_share(hass, key)
    if share is None:
        return {"removed": False, "share": None}
    if clean(stops) != [tuple(p) for p in share["stops"]]:
        return {"removed": False, "changed": True, "share": share}
    dom = hass.data[DOMAIN]
    cfg = dom[DATA_ALERTS].data[key]
    was = cfg.get("notice_places")
    cfg["notice_places"] = share["keep"]
    try:
        await dom[DATA_ALERTS].store.async_save(dom[DATA_ALERTS].data)
    except Exception as err:  # noqa: BLE001 — as it was: the page says nothing changed
        cfg["notice_places"] = was
        _LOGGER.warning("PadSpan could not save the alerts (%s)", type(err).__name__)
        return {"removed": False, "failed": True, "share": share}
    from .telemetry import bump  # noqa: PLC0415
    bump(hass, "alert_places:share_removed")        # a count, never the places: bump never raises
    return {"removed": True}


def notice_places(hass: Any, kind: str = "alarm") -> Any:
    """Where a notice of the saved house goes now (see the module's words), each person once (distinct); NOT_KNOWN
    while the alerts are not loaded (the stand-in is for a house whose Follow alerts give no place, which is not known
    then), or when it can't be worked out."""
    try:
        places = follow_places(hass)
        if places is NOT_KNOWN:
            return NOT_KNOWN
        return _notice_list(hass, places, clean(_settings(hass).get("notice_fallback")) or [], kind)
    except Exception:  # noqa: BLE001 — not known: nobody now, said once it is
        _quiet_error("alert_recipients:notice_places")
        return NOT_KNOWN


def _notice_list(hass: Any, follow: list[tuple[str, str]], fallback: list[tuple[str, str]], kind: str) -> list[tuple[str, str]]:
    """The one rule for a notice of a saved house, from the places the Follow alerts give (`follow`) and the one kept
    at the update (`fallback`): those places, or, for an alarm when they give none, the one kept; then the ones an
    administrator added (notice_targets); each person once (distinct). Vacation Mode never had the kept one. Used for a
    notice now (notice_places), while the alerts failed to load (backup_places: no Follow place can be read), and for
    what a change would make of it (save_now_preview, alarm_share)."""
    places = follow if follow or kind == "vacation" else fallback
    return distinct(hass, list(places) + (clean(_settings(hass).get("notice_targets")) or []))


# ── v0.38.374's rule, worked out (not sent: alert_rule_374 sends) ──────────
# What saving the house writes (work_out), what the forms suggest, and whom v0.38.374's loop told (so a place added in
# Settings is not sent twice). By the functions it used (presence_coordinator: _suggested_targets, address_targets, _told_by), from the same
# decisions: an alert's (async_send_follow_alert), and a notice's (async_send_follow_notice over Follow's targets, or
# the pick with none). An address is kept as the recipient ("", address), as it went: through the first that took it.
# `has`: the targets the house HAS, every enabled notify entity whatever its state (for saving it), else the ones with
# a state now (at a send). Whether one is up (a mailbox known, a target that took a notice) is read as it is: saving
# waits until the house has settled and two readings agree, so that is how v0.38.374 found it from then on.

def _as_pair(hass: Any, call: tuple[str, str, dict[str, Any]]) -> tuple[str, str]:
    """The old pick's call (service, its name or the entity, its data) as the chosen target that makes it. A legacy
    service is named "notify.<name>", as the picker saves it, unless a notify entity has that id: then by its bare
    name, which the chosen path sends to as the service."""
    svc, label, data = call
    if "entity_id" in data:
        return label, ""
    entities = {s.entity_id for s in hass.states.async_all("notify")}
    return (svc if f"notify.{svc}" in entities else f"notify.{svc}"), ""


def _chosen_label(hass: Any, target: str, has: bool = False) -> str | None:
    """What the chosen path (async_send_follow_notify) sends a target through, as it answers it; None: not here."""
    from .presence_coordinator import _registered_notify_entities  # noqa: PLC0415
    services = hass.services.async_services().get("notify", {})
    slug = target.split(".", 1)[1] if target.startswith("notify.") else target
    entities = {s.entity_id for s in hass.states.async_all("notify")} | (set(_registered_notify_entities(hass)) if has else set())
    if target in entities and "send_message" in services:
        return target
    if slug and slug != "send_message" and slug in services:
        return slug
    if "." in target and not target.startswith("notify.") and hass.services.has_service(*target.split(".", 1)):
        return target
    return None


def sends_today(cfg: dict[str, Any]) -> bool:
    """Whether v0.38.374 sent this alert to anyone at all: an arrival or a leaving, or a room change with an address
    or a target (a room change with neither was never sent, and still is not: the coordinator's gate)."""
    ns, email = _old_fields(cfg)
    return bool(cfg.get("on_arrive") or cfg.get("on_depart") or (cfg.get("on_room_change") and (email or ns)))


def todays_alert_pick(hass: Any, cfg: dict[str, Any], has: bool = False) -> tuple[list[tuple[str, str]], bool] | None:
    """(whom v0.38.374 sent this alert to, whether that told the address typed); None when it can't be worked out:
    Auto-detect with no notify target here at all."""
    from .presence_coordinator import _address_targets, _suggested_targets  # noqa: PLC0415
    preferred, email = _old_fields(cfg)
    if preferred:
        return [(preferred, email)], bool(email)
    picks = _suggested_targets(hass, has)
    if not picks:
        return None
    # The address through the first that can be told it; the old pick as well unless Home Assistant knew the address.
    reach, known = _address_targets(hass, email, has) if email else ([], False)
    out = [("", email)] if reach else []
    if not (reach and known):
        out.append(_as_pair(hass, picks[0]))
    return _once(out), bool(reach)


def todays_notice_pick(hass: Any, targets: list[tuple[str, str]], has: bool = False) -> list[tuple[str, str]] | None:
    """Whom v0.38.374 sent a notice of the house to (async_send_follow_notice over `targets`: Follow's saved (target,
    address) pairs, or the pick when there were none): each chosen target; for one on Auto-detect the old pick, unless
    that very target had it already; and an address typed beside it as well, unless it was known to have it. None when
    it can't be worked out: a pick is needed and there is no notify target here at all."""
    from .alert_link import is_up  # noqa: PLC0415
    from .presence_coordinator import _address_targets, _suggested_targets, _told_by, _typed_address  # noqa: PLC0415

    def typed(t: tuple[str, str]) -> bool:
        return bool(t[1] and not t[0])

    def took(label: str | None) -> bool:
        """It took it: a target away (unavailable) or not here raised, and counted for nobody."""
        return bool(label) and is_up(hass, label)
    some = any(map(typed, targets))
    told: set[str] = set()
    plain: set[str] = set()
    out: list[tuple[str, str]] = []
    picks: list[Any] | None = None
    for preferred, email in sorted(targets, key=typed):
        if not preferred:
            picks = _suggested_targets(hass, has) if picks is None else picks
            if not picks:
                return None
            label = picks[0][1]
            if not (typed((preferred, email)) and label in told | plain):
                out.append(_as_pair(hass, picks[0]))
                if some and took(label):
                    told |= _told_by(hass, label, "")
                    plain |= {label}
        else:
            out.append((preferred, email))
            label = _chosen_label(hass, preferred, has)
            if some and took(label):
                told |= _told_by(hass, label, email)
                plain |= set() if email else {label}
        if typed((preferred, email)) and _typed_address(email) not in told:
            reach = _address_targets(hass, email, has)[0]
            if reach:
                out.append(("", email))
                label = reach[0][1]
                told |= {_typed_address(email), *(_told_by(hass, label, "") if label.startswith("notify.") else ())}
    return _once(out)


# ── Saving it, once the house has settled ───────────────────────────────────

_DATA_KINDS = "_alert_recipients_kinds"     # {integration: whether it has a notify platform}, as the loader said
_DATA_NAMES = "_alert_recipients_names"     # {integration: its name}, as the loader said (never an entry's title)


def _may_give_notify(hass: Any, entry: Any) -> bool:
    """Whether a config entry's integration may give a notify target. Each "can't tell" fails the way that hides no
    target: an integration Home Assistant cannot find has no code to give one (an entry left by an integration since
    removed): no; one it finds but cannot read, or not yet: it may. async_learn_integrations asks the loader first."""
    domain = getattr(entry, "domain", None)
    known = (hass.data.get(DOMAIN) or {}).get(_DATA_KINDS) or {}
    if domain in known:
        return known[domain]
    try:
        from homeassistant.loader import async_get_loaded_integration  # noqa: PLC0415
        return bool(async_get_loaded_integration(hass, domain).platforms_exists(("notify",)))
    except Exception:  # noqa: BLE001 — found but not read yet: it may
        _quiet_error("alert_recipients:may_give_notify")
        return True


async def async_learn_integrations(hass: Any) -> None:
    """Ask the loader, for each config entry not loaded, whether its integration has a notify platform; one it cannot
    find (IntegrationNotFound) has none. Kept for _may_give_notify. One it cannot answer for is left out: it may."""
    try:
        from homeassistant import loader  # noqa: PLC0415
        entries = list(hass.config_entries.async_entries())
    except Exception:  # noqa: BLE001 — every entry not loaded is waited for
        _quiet_error("alert_recipients:learn_integrations")
        return
    known = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_KINDS, {})
    names = hass.data[DOMAIN].setdefault(_DATA_NAMES, {})
    not_found = getattr(loader, "IntegrationNotFound", None)
    for entry in entries:
        state = getattr(getattr(entry, "state", None), "value", getattr(entry, "state", None))
        domain = getattr(entry, "domain", None)
        if state == "loaded" or domain in known or not domain:
            continue
        try:
            integration = await loader.async_get_integration(hass, domain)
            known[domain] = bool(integration.platforms_exists(("notify",)))
            if isinstance(getattr(integration, "name", None), str) and integration.name:
                names[domain] = integration.name
        except Exception as err:  # noqa: BLE001 — not found: no notify target; anything else: not known, it may
            if isinstance(not_found, type) and isinstance(err, not_found):
                known[domain] = False
            else:
                _quiet_error("alert_recipients:learn_integration")


# Why a house waits, the words the usage report and Settings use (env.alerts_waiting: the first of them, never a name).
WAIT_WORDS: tuple[str, ...] = ("starting", "loading", "integration", "mailbox", "changing")
_DATA_CHANGING = "_alert_recipients_changing"
_DATA_STOPPED = "_alert_recipients_stopped"


def unsettled(hass: Any) -> list[tuple[str, str]]:
    """Why the house can't be saved now, [(WAIT_WORDS word, what: an integration's name, an entity)], [] when it can:
    Home Assistant still starting; PadSpan's settings or alerts not loaded; a config entry of an integration that may
    give a notify target in any state but loaded (Home Assistant's own list: setting up, retrying, failed, a login
    expired, not loaded yet...), unless the owner disabled or ignored it; an SMTP notify entity that is not up. An SMTP
    entity is the one kind whose being up changed whom v0.38.374 told (it decided whether an address typed with
    Auto-detect was known). Each of these, once fixed, would send where v0.38.374 sent: saving without it would stop
    telling someone, so the house waits on v0.38.374's rule, and says so."""
    from .alert_link import is_up, notify_entry  # noqa: PLC0415
    from .presence_coordinator import _registered_notify_entities, ha_started  # noqa: PLC0415
    if not ha_started(hass):
        return [("starting", "")]
    if not _settings(hass) or _configs(hass) is None:
        return [("loading", "")]
    out: list[tuple[str, str]] = []
    try:
        for entry in hass.config_entries.async_entries():
            state = getattr(getattr(entry, "state", None), "value", getattr(entry, "state", None))
            if state == "loaded" or getattr(entry, "disabled_by", None) or getattr(entry, "source", None) == "ignore":
                continue
            if getattr(entry, "domain", None) != DOMAIN and _may_give_notify(hass, entry):
                # Named by its integration, never by the entry's title: Google Mail titles an entry with its account's
                # address.
                domain = str(getattr(entry, "domain", "") or "")
                out.append(("integration", ((hass.data.get(DOMAIN) or {}).get(_DATA_NAMES) or {}).get(domain) or domain))
        ids = [st.entity_id for st in hass.states.async_all("notify")]
        for eid in ids + [e for e in _registered_notify_entities(hass) if e not in ids]:
            if getattr(notify_entry(hass, eid), "platform", None) == "smtp" and not is_up(hass, eid):
                out.append(("mailbox", eid))
    except Exception:  # noqa: BLE001 — not known: waited for
        _quiet_error("alert_recipients:settled")
        return [("integration", "")]
    return out


def waiting_for(hass: Any) -> list[tuple[str, str]]:
    """What a house not saved yet waits for: unsettled, or the notify targets (never an address) that came and went
    between two readings."""
    if house_saved(hass):
        return []
    return unsettled(hass) or [("changing", name) for name in (hass.data.get(DOMAIN) or {}).get(_DATA_CHANGING) or []]


def _due(hass: Any, cfg: Any) -> bool:
    """An alert to be saved with its places: on Auto-detect while the house is not saved, or, once it is, one from
    before the update arriving now (unseen: a restore, an older PadSpan's save)."""
    return waiting(cfg) and (not house_saved(hass) or unseen(cfg))


def work_out(hass: Any) -> dict[str, Any]:
    """What saving now would write, from what the house has: {"fallback": the notices' stand-in (None when the house is
    saved already), "alerts": {key: (places, what the notices take from it, the address nothing here could mail or
    "")}}. Nobody to pick: nobody ([]). Read only from the alerts' own fields, so it gives the same answer every time.
    The address "not used" (address_not_used) is one thing only: typed, and nothing the house has could mail it
    (can_mail), whatever is ticked; so it was told neither an alert nor an alarm. An alert that sends nothing because
    nothing is ticked is not that: its address may still get the alarms (notices)."""
    out: dict[str, Any] = {"fallback": None if house_saved(hass) else
                           [list(p) for p in todays_notice_pick(hass, [("", "")], True) or []], "alerts": {}}
    for key, cfg in (_configs(hass) or {}).items():
        if not _due(hass, cfg):
            continue
        orig = _old_fields(cfg)
        worked = todays_alert_pick(hass, cfg, True) if sends_today(cfg) else None
        places = worked[0] if worked else []
        notices = (todays_notice_pick(hass, [orig], True) or []) if any(orig) else []
        unused = orig[1] if orig[1] and not can_mail(hass, orig[1]) else ""
        out["alerts"][key] = ([list(p) for p in places], [list(p) for p in notices], unused)
    return out


def _apply_alerts(hass: Any, worked: dict[str, Any], configs: dict[str, Any] | None = None, by_press: bool = False) -> bool:
    """Write the alerts of what work_out gave, in memory, with no wait: an alert the owner gave places meanwhile is
    his. Whether any was written. The house is not marked saved here (_async_save_house does, once they are stored).
    `configs`: a copy to write into instead (save_now_preview: what the house's alarms would be after it). `by_press`:
    the save is an administrator's Save now, marked on each alert it writes (saved_now)."""
    configs = (_configs(hass) or {}) if configs is None else configs
    wrote = False
    for key, (places, notices, unused) in worked["alerts"].items():
        cfg = configs.get(key)
        if not _due(hass, cfg):
            continue
        for mark in (*_UPDATE_MARKS, *_SAVE_MARKS):
            cfg.pop(mark, None)             # this save's marks only: an alert saved again keeps none from before
        cfg["recipients"] = places
        cfg["recipients_of"] = list(_old_fields(cfg))
        cfg["picked_at_update"] = places
        cfg["notice_places"] = notices
        if unused:
            cfg["address_not_used"] = unused
        if by_press:
            cfg["saved_now"] = True
        wrote = True
    return wrote


def pending(hass: Any) -> bool:
    """Something is still to be saved: the house, or an alert from before the update that arrived since."""
    return not house_saved(hass) or any(unseen(c) for c in (_configs(hass) or {}).values())


def _targets_in(worked: dict[str, Any]) -> set[str]:
    """The notify targets in a reading, never an address (an address does not come and go: the house's targets do)."""
    out = {t for t, _a in worked["fallback"] or [] if t}
    for places, notices, _unused in worked["alerts"].values():
        out |= {t for t, _a in [*places, *notices] if t}
    return out


async def async_freeze(hass: Any) -> None:
    """Look at the house: settled, and the same answer as at the last look (CHECK_EVERY_S / 2 before at least), then
    save it (_async_save_house). Alerts from before the update that arrive after the house is saved (unseen: a
    restore, an older PadSpan's save) are saved the same way, whenever they come. Looked at again until nothing is left
    to save."""
    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_DATA_STOPPED):
        return
    try:
        if not pending(hass):
            _stop_checks(hass)
            return
        await async_learn_integrations(hass)
        if unsettled(hass):
            dom.pop(_DATA_SEEN, None)
            dom.pop(_DATA_CHANGING, None)
            _keep_checking(hass)
            return
        worked = work_out(hass)
        seen, now = json.dumps(worked, sort_keys=True), _now()
        last = dom.get(_DATA_SEEN)
        # Half a check apart at least: the start and the stores loading can both look within a second of each other.
        if not last or last[0] != seen or now - last[1] < CHECK_EVERY_S / 2:
            if not last or last[0] != seen:
                if last:
                    dom[_DATA_CHANGING] = sorted(_targets_in(worked) ^ _targets_in(json.loads(last[0])))
                dom[_DATA_SEEN] = (seen, now)
            _keep_checking(hass)
            return
    except Exception:  # noqa: BLE001 — nothing was written: looked at again
        _quiet_error("alert_recipients:freeze")
        return
    await _async_save_house(hass, worked)


async def _async_save_house(hass: Any, worked: dict[str, Any], by_press: bool = False) -> bool | str:
    """The update's save of what work_out gave, the one function both ways to it run: async_freeze once the house has
    settled, and async_save_now on the owner's press (the owner's choice of 2026-12-27). The alerts first; only once
    they are stored is notice_fallback, the mark that the house is saved, put in the settings and the settings saved,
    so no settings write can carry the mark over alerts not written (an alerts save that fails leaves the house
    unsaved, looked at again). Then the alarms that only Home Assistant's own notification showed meanwhile are said
    to their places (flood_latch._say_first_notices). Whether it was stored; "already" when the house was saved
    meanwhile (two presses at once, or a press beside the settle: one save at a time, the second finds it done and
    writes nothing)."""
    import asyncio  # noqa: PLC0415
    dom = hass.data.setdefault(DOMAIN, {})
    async with dom.setdefault(_DATA_SAVE_LOCK, asyncio.Lock()):
        if worked["fallback"] is not None and house_saved(hass):
            return "already"
        return await _async_save_house_now(hass, worked, by_press)


_DATA_SAVE_LOCK = "_alert_recipients_save_lock"


async def _async_save_house_now(hass: Any, worked: dict[str, Any], by_press: bool) -> bool:
    """_async_save_house's work, under its lock."""
    dom = hass.data.setdefault(DOMAIN, {})
    try:
        wrote = _apply_alerts(hass, worked, by_press=by_press)
    except Exception:  # noqa: BLE001 — nothing was written: looked at again
        _quiet_error("alert_recipients:freeze_apply")
        return False
    dom.pop(_DATA_SEEN, None)
    dom.pop(_DATA_CHANGING, None)
    try:
        if wrote or worked["fallback"] is not None:     # the house's save stores its alerts too: one that failed is written now
            await dom[DATA_ALERTS].store.async_save(dom[DATA_ALERTS].data)
    except Exception as err:  # noqa: BLE001 — the house is not marked saved: looked at again, the same answer
        _quiet_error("alert_recipients:freeze_save")
        _LOGGER.warning("PadSpan could not save the alerts' places (%s); it tries again", type(err).__name__)
        _keep_checking(hass)
        return False
    # Only now that the alerts are stored is the house marked saved: a settings write later in this run can never
    # carry the mark over alerts that were not written.
    if worked["fallback"] is not None:
        _settings(hass)["notice_fallback"] = worked["fallback"]
        try:
            await dom[DATA_SETTINGS].store.async_save(dom[DATA_SETTINGS].data)
        except Exception as err:  # noqa: BLE001 — in memory it is saved; a start without the file works it out again, the same
            _quiet_error("alert_recipients:freeze_save_settings")
            _LOGGER.warning("PadSpan could not save where the house's notices go (%s)", type(err).__name__)
    _LOGGER.info("PadSpan: alerts on Auto-detect and the house's notices are saved to where they went before the update")
    _stop_checks(hass)
    try:
        from .flood_latch import _say_first_notices  # noqa: PLC0415
        _say_first_notices(hass, only_shown=True)
    except Exception:  # noqa: BLE001 — said at the next start
        _quiet_error("alert_recipients:say_shown")
    return True


def _fingerprint(worked: dict[str, Any]) -> str:
    """What a save of `worked` would write, as one short text: the page sends back the one it was shown, and the save
    runs only while it is still what would be written."""
    import hashlib  # noqa: PLC0415
    return hashlib.sha256(json.dumps(worked, sort_keys=True).encode("utf-8")).hexdigest()


def _alert_name(hass: Any, key: str, cfg: Any) -> str:
    """An alert by the name its device has in PadSpan, or in Home Assistant for an entity; else its key. For an
    administrator's page only (a key can be a device's address)."""
    name = None
    try:
        from .const import DATA_DEVICE_REGISTRY  # noqa: PLC0415
        reg = (hass.data.get(DOMAIN) or {}).get(DATA_DEVICE_REGISTRY)
        name = reg.get_label_by_key(key) if reg is not None else None
        if not name and "." in key:
            st = hass.states.get(key)
            name = (getattr(st, "attributes", None) or {}).get("friendly_name") if st is not None else None
    except Exception:  # noqa: BLE001 — its key
        _quiet_error("alert_recipients:alert_name")
    label = cfg.get("_label") if isinstance(cfg, dict) else None
    return str(name or (label if isinstance(label, str) and label else "") or key)


def save_now_preview(hass: Any, worked: dict[str, Any]) -> dict[str, Any]:
    """What the update's save of `worked` would write, by name, for Settings' Save now (shown before it is pressed
    again), everything it changes for good: "alarms", where the house's alarms would go after it (the one rule,
    _notice_list, on the alerts as they would be); "fallback", the place kept for alarms while no Follow alert gives
    one; "alerts", each alert it saves [{"name", "places", "alarms": what the house's alarms would take from it beyond
    its places, "unused": the address typed for it that nothing here can mail now, which the save marks so
    (address_not_used): it would get neither the alert nor the alarms}], with no place saying so by none; "waiting",
    what the house still waits for (an integration not loaded, a mailbox down, a pick that keeps changing): what
    saving now leaves out, by name, as the waiting line names it; "seen", what the press must send back."""
    configs = _configs(hass) or {}
    after = {k: (dict(c) if isinstance(c, dict) else c) for k, c in configs.items()}
    _apply_alerts(hass, worked, after)
    follow, counted = _follow_read(hass, after)
    alerts = []
    for key, (places, notices, unused) in worked["alerts"].items():
        read = _from_follow(hass, after[key])[1] in counted
        alerts.append({"name": _alert_name(hass, key, configs.get(key)), "places": [list(p) for p in places],
                       "alarms": [list(p) for p in notices if read and list(p) not in [list(q) for q in places]],
                       "unused": unused})
    return {"alarms": _as_sent(hass, _notice_list(hass, _once(follow), clean(worked["fallback"]) or [], "alarm")),
            "fallback": worked["fallback"], "alerts": sorted(alerts, key=lambda a: a["name"].lower()),
            "waiting": [list(w) for w in waiting_for(hass)], "labels": target_labels(hass),
            "mail_targets": mail_targets(hass), "seen": _fingerprint(worked)}


def save_now_refusal(hass: Any) -> str | None:
    """Why Save now is not offered now: "starting" while Home Assistant itself is still starting, or PadSpan's
    settings or alerts are not in (waiting_for says "starting" or "loading"). In the first minutes of a start every
    integration is still loading, so a press would save a pick made before they are in, and the waiting line could not
    yet name what is missing. None once the house waits only for something that stays: an integration that does not
    load, a mailbox that is down, a pick that keeps changing, the houses Save now is for. The one rule: Settings offers
    it (notices_view) and the press is refused (async_save_now) by it."""
    return "starting" if any(w[0] in ("starting", "loading") for w in waiting_for(hass)) else None


async def async_save_now(hass: Any, seen: Any = None) -> dict[str, Any]:
    """Settings' Save now while the house waits (the owner's choice of 2026-12-27, "Add the button"): the update's own
    save (_async_save_house), with his press in place of the settle check. Without `seen`: what it would write now
    (save_now_preview), nothing written. With the `seen` of what he was shown: saved only if that is still what it
    would write; else nothing is written and he is shown the new list ("changed"). A house saved meanwhile is left as
    it is ("already"). While save_now_refusal gives a reason, nothing is worked out or written ("starting")."""
    if house_saved(hass):
        return {"saved": True, "already": True}
    if save_now_refusal(hass):
        return {"saved": False, "starting": True}
    worked = work_out(hass)
    preview = save_now_preview(hass, worked)
    if not seen:
        return {"saved": False, "preview": preview}
    if seen != preview["seen"]:
        return {"saved": False, "changed": True, "preview": preview}
    got = await _async_save_house(hass, worked, by_press=True)
    if got == "already":
        return {"saved": True, "already": True}
    if not got:
        return {"saved": False, "failed": True, "preview": preview}
    from .telemetry import bump  # noqa: PLC0415
    bump(hass, "alert_places:saved_now")            # a count, never the places: bump never raises
    return {"saved": True}


async def async_alerts_loaded(hass: Any) -> None:
    """PadSpan's alerts have loaded (its background start): the house is looked at, and every notice asked while where
    it goes was NOT_KNOWN is said to all its places now, by the rule that applies now (v0.38.374's while the house
    waits), once: the held ones (hold_notice) taken off the list before they are said, an alarm's first notice by its
    latch (flood_latch._async_first_notice, which says each once)."""
    await async_freeze(hass)
    from .presence_coordinator import async_send_follow_notice  # noqa: PLC0415
    held = (hass.data.get(DOMAIN) or {}).pop(_DATA_HELD, None) or []        # taken first: each said once
    for notice in held:
        try:
            await async_send_follow_notice(hass, **notice)
        except Exception:  # noqa: BLE001 — it was shown
            _quiet_error("alert_recipients:say_held")
    try:
        from .flood_latch import _say_first_notices  # noqa: PLC0415
        _say_first_notices(hass, only_shown=True)
    except Exception:  # noqa: BLE001 — said at the next start
        _quiet_error("alert_recipients:say_loaded")


def _now() -> float:
    return time.monotonic()


def _keep_checking(hass: Any) -> None:
    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_DATA_TIMER) or dom.get(_DATA_STOPPED):
        return
    try:
        from datetime import timedelta  # noqa: PLC0415
        from homeassistant.core import callback  # noqa: PLC0415
        from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
        dom[_DATA_TIMER] = async_track_time_interval(hass, callback(lambda _now: hass.async_create_task(
            async_freeze(hass), "padspan_ha alert recipients")), timedelta(seconds=CHECK_EVERY_S))
    except Exception:  # noqa: BLE001 — looked at again at the next start
        _quiet_error("alert_recipients:timer")


def _stop_checks(hass: Any) -> None:
    unsub = (hass.data.get(DOMAIN) or {}).pop(_DATA_TIMER, None)
    if unsub:
        unsub()


_DATA_ON_STOP = "_alert_recipients_on_stop"


def async_setup_alert_recipients(hass: Any) -> None:
    """async_freeze once Home Assistant has started (now, if it has); the looks stop when Home Assistant stops."""
    from homeassistant.core import callback  # noqa: PLC0415
    from homeassistant.helpers import start as ha_start  # noqa: PLC0415
    dom = hass.data.setdefault(DOMAIN, {})
    dom.pop(_DATA_STOPPED, None)

    @callback
    def _on_stop(_event: Any) -> None:
        dom.pop(_DATA_ON_STOP, None)            # it has fired: nothing to take back
        async_stop_alert_recipients(hass)
    if not dom.get(_DATA_ON_STOP):
        try:
            dom[_DATA_ON_STOP] = hass.bus.async_listen_once("homeassistant_stop", _on_stop)
        except Exception:  # noqa: BLE001 — the unload stops them
            _quiet_error("alert_recipients:on_stop_listen")
    ha_start.async_at_started(hass, callback(lambda _hass: hass.async_create_task(
        async_freeze(hass), "padspan_ha alert recipients")))


def async_stop_alert_recipients(hass: Any) -> None:
    """The config entry unloads, or Home Assistant stops: no look starts a timer again, one in flight included, until
    it is set up again."""
    dom = hass.data.setdefault(DOMAIN, {})
    dom[_DATA_STOPPED] = True
    _stop_checks(hass)
    unsub = dom.pop(_DATA_ON_STOP, None)
    if callable(unsub):
        try:
            unsub()
        except Exception:  # noqa: BLE001 — gone already
            _quiet_error("alert_recipients:on_stop")


def notices_before(data: dict[str, Any], loaded: Any) -> None:
    """Settings from before notice_fallback (`loaded`, or none that could be read on an install that is not new): not
    saved yet (None), so the alerts on Auto-detect and the notices go by v0.38.374's senders until async_freeze saves
    the house. A new install is saved already, with nobody ([], the default). Changes `data`."""
    if not isinstance(loaded, dict) or "notice_fallback" not in loaded:
        data["notice_fallback"] = None


# ── The forms ───────────────────────────────────────────────────────────────

def suggestion(hass: Any) -> tuple[str, str] | None:
    """What Auto-detect would have picked, as a target: offered, never sent to by itself."""
    try:
        from .presence_coordinator import _suggested_targets  # noqa: PLC0415
        picks = _suggested_targets(hass, True)
        return _as_pair(hass, picks[0]) if picks else None
    except Exception:  # noqa: BLE001 — nothing is offered
        _quiet_error("alert_recipients:suggestion")
        return None


def can_take_address(hass: Any, target: str, address: str) -> bool:
    """Whether this target mails an address it is told: an SMTP or Google Mail service, or a group with one in it
    (a group hands it to each member), as the chosen path tells it; or a notify entity that is that mailbox (an entity
    takes none)."""
    from .alert_link import notify_owners  # noqa: PLC0415
    from .presence_coordinator import _mailboxes, _members, _typed_address  # noqa: PLC0415
    try:
        if _chosen_label(hass, target, True) == target and target.startswith("notify."):
            return _typed_address(address) in _mailboxes(hass, target, True)
        slug = target.split(".", 1)[1] if target.startswith("notify.") else target
        return bool(_members(hass, slug) & set(notify_owners(hass, "smtp", "google_mail")))
    except Exception:  # noqa: BLE001 — not known: not given it
        _quiet_error("alert_recipients:can_take_address")
        return False


def can_mail(hass: Any, address: str) -> bool:
    """Whether something here mails this address when told it (address_targets, as the house has its targets)."""
    from .presence_coordinator import _address_targets  # noqa: PLC0415
    return bool(_address_targets(hass, address, True)[0])


NOBODY = "Pick where to send this alert. Nobody gets it until you do."
OLD_PAGE = "This page is from before PadSpan was updated. Reload the page, then save again. Nothing was saved."


def problem(hass: Any, pairs: list[tuple[str, str]], *, needed: bool = True,
            kept: list[tuple[str, str]] = ()) -> tuple[str, dict[str, Any]] | None:
    """(code, the refusal: const.refusal, or {"message": NOBODY}) for a list that can't be saved; None when it can.
    `needed`: somebody must be on it (an alert with something ticked). `kept`: the places it was saved with: those
    stay as they are, whatever they are; only a new or changed one is checked, for what cannot work."""
    from .const import refusal  # noqa: PLC0415
    from .presence_coordinator import _typed_address, follow_target_allowed  # noqa: PLC0415
    if len(pairs) > MAX_RECIPIENTS and len(pairs) > len(kept):
        return "too_many", refusal("An alert can go to {n} places at most.", n=str(MAX_RECIPIENTS))
    if not pairs and needed:
        offered = suggestion(hass)
        if offered:
            return "no_target", refusal("Pick where to send this alert. Nobody gets it until you do. Auto-detect would pick "
                                        "{target} now.", target=offered[0])
        return "no_target", {"message": NOBODY}
    for target, address in pairs:
        if (target, address) in kept:
            continue
        if target and not follow_target_allowed(target):
            return "not_allowed", refusal("{target} is not a notification target: pick where to send from the list.", target=target)
        if address and not _typed_address(address):
            return "invalid_address", refusal("{address} is not one email address.", address=address)
        if address and not target and not can_mail(hass, address):
            return "no_mail_service", refusal("Nothing in your Home Assistant can mail {address}. Set up a mail service "
                                              "such as SMTP first, or pick where to send.", address=address)
        if address and target and not can_take_address(hass, target, address):
            return ("no_address_here", refusal("{target} can't mail an address. Put {address} on a row of its own: your "
                                               "mail service sends it.", target=target, address=address))
    return None


def send_problem(connection: Any, msg_id: Any, why: tuple[str, dict[str, Any]]) -> None:
    """problem's refusal, sent: a sentence with a value in it as its template, the one without as itself."""
    code, words = why
    if "translation_key" not in words:
        connection.send_error(msg_id, code, NOBODY)
        return
    connection.send_error(msg_id, code, **words)


def notices_view(hass: Any) -> dict[str, Any]:
    """Settings' "Where alarms go": {"follow": where the Follow alerts send them now (None: not known, the alerts
    not loaded), "fallback": the one saved for a
    house whose Follow alerts give no place (None: the house is not saved yet), "added": an administrator's,
    "waiting": [[WAIT_WORDS word, what]] while it is not saved, "failed": the alerts failed to load at this start,
    "backup": then, where alarms go until Home Assistant is restarted (backup_places; None: not known either),
    "can_save_now": the house waits, its alerts and settings are loaded, and Home Assistant has started
    (save_now_refusal), so Save now is offered (async_save_now)}."""
    data = _settings(hass)
    fb = data.get("notice_fallback")
    if _configs(hass) is None:
        follow: Any = None                                  # not known yet: Settings says it is reading them
    elif fb is None:
        from .alert_store import follow_alert_targets  # noqa: PLC0415
        targets = follow_alert_targets(hass, FOLLOW_TARGETS_MAX)
        follow = [list(p) for p in todays_notice_pick(hass, targets) or []] if targets else []
    else:
        follow = [list(p) for p in follow_places(hass)]
    failed = alerts_failed(hass)
    backup = backup_places(hass) if failed else NOT_KNOWN
    from .ws_common import store_state  # noqa: PLC0415
    loaded = all(store_state(hass, k) == "loaded" for k in (DATA_ALERTS, DATA_SETTINGS))
    return {"follow": None if follow is None else _as_sent(hass, follow),
            "fallback": None if fb is None else [list(p) for p in clean(fb) or []], "labels": target_labels(hass),
            "added": [list(p) for p in clean(data.get("notice_targets")) or []],
            "waiting": [list(w) for w in waiting_for(hass)],
            "failed": failed, "backup": None if backup is NOT_KNOWN else _as_sent(hass, backup),
            "can_save_now": fb is None and loaded and _configs(hass) is not None and save_now_refusal(hass) is None}


def _as_sent(hass: Any, pairs: Any) -> list[list[str]]:
    """Places as they are really used, for a page: a target that takes no address (a phone) shown alone, as it is
    sent."""
    return [[t, a if not (t and a) or can_take_address(hass, t, a) else ""] for t, a in pairs]


def target_labels(hass: Any, admin: bool = True) -> dict[str, str]:
    """{notify target: the name Home Assistant shows for it}: a notify entity's friendly name (in the states every user
    reads), and, for an administrator, a phone's name in the Companion App (from its config entry, which only an
    administrator sees in Home Assistant). For the forms, beside the target's id; never decides anything."""
    out: dict[str, str] = {}
    try:
        for st in hass.states.async_all("notify"):
            name = (getattr(st, "attributes", None) or {}).get("friendly_name")
            if isinstance(name, str) and name:
                out[st.entity_id] = name
        if not admin:
            return out
        from .alert_link import phone_services  # noqa: PLC0415
        hooks = {e.data.get("webhook_id"): e for e in hass.config_entries.async_entries("mobile_app")}
        for svc, hook in phone_services(hass).items():
            name = (getattr(hooks.get(hook), "data", None) or {}).get("device_name")
            if isinstance(name, str) and name:
                out[f"notify.{svc}"] = name
    except Exception:  # noqa: BLE001 — the ids alone
        _quiet_error("alert_recipients:target_labels")
    return out


def mail_targets(hass: Any) -> list[str]:
    """The targets that mail an address they are told (SMTP, Google Mail, a group with one in it), as the picker names
    them: for the forms, to say when an address beside a target is not used."""
    try:
        from .alert_link import notify_owners  # noqa: PLC0415
        from .presence_coordinator import _members  # noqa: PLC0415
        mailers = set(notify_owners(hass, "smtp", "google_mail"))
        return sorted(f"notify.{svc}" for svc in hass.services.async_services().get("notify", {}) if _members(hass, svc) & mailers)
    except Exception:  # noqa: BLE001 — not said
        _quiet_error("alert_recipients:mail_targets")
        return []


def report_word(hass: Any) -> str:
    """env.alerts_waiting: why a house is not saved yet, one of WAIT_WORDS; "" once it is."""
    why = waiting_for(hass)
    return why[0][0] if why else ""


def report_counts(hass: Any) -> dict[str, Any] | None:
    """env.alert_counts: how the update's save went in this house, counts and one yes/no, never a name, a target or an
    address. None while the alerts are not loaded (not known, so not zeros), and for a house with no Follow alert that
    is saved (nothing to say).
      total          Follow alerts
      update_placed  saved by the update with at least one place, and not changed since (picked_at_update)
      update_none    saved by the update with no place: they tell nobody
      update_unused  of those two, the ones with an address nothing could mail (address_not_used)
      owner          places picked by the owner (saved in this version's form, not the update's pick), at least one
      owner_none     saved by the owner with no place (nothing ticked)
      waiting        still going by v0.38.374's rule (_due)
      unseen         of those, from before the update and not saved yet (a restore, an older PadSpan's save)
      chosen_before  a target in its old fields alone, not saved by this version's form since it was set: chosen
                     before the update, or by an older PadSpan after a save here (recipients_of no longer matches)
      set_back       saved, then set back to Auto-detect by an older PadSpan: they tell nobody
      house_saved    the house itself is saved (house_saved)
    total = update_placed + update_none + owner + owner_none + waiting + chosen_before + set_back."""
    configs = _configs(hass)
    if configs is None:
        return None
    alerts = [c for c in configs.values() if isinstance(c, dict)]
    saved = house_saved(hass)
    if not alerts and saved:
        return None
    by_update = [c for c in alerts if decided(c) and isinstance(c.get("picked_at_update"), list)]
    by_owner = [c for c in alerts if decided(c) and not isinstance(c.get("picked_at_update"), list)]
    return {"total": len(alerts),
            "update_placed": sum(1 for c in by_update if recipients(c)),
            "update_none": sum(1 for c in by_update if not recipients(c)),
            "update_unused": sum(1 for c in by_update if c.get("address_not_used")),
            "owner": sum(1 for c in by_owner if recipients(c)),
            "owner_none": sum(1 for c in by_owner if not recipients(c)),
            "waiting": sum(1 for c in alerts if _due(hass, c)),
            "unseen": sum(1 for c in alerts if unseen(c)),
            "chosen_before": sum(1 for c in alerts if not decided(c) and not waiting(c)),
            "set_back": sum(1 for c in alerts if waiting(c) and not _due(hass, c)),
            "house_saved": saved}
