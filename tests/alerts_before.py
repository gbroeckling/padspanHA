# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Whom an alert and a notice of the house went to BEFORE 0.38.375: the senders of v0.38.374 (aceb2662f,
presence_coordinator.py from _auto_targets to async_send_follow_notify), copied here unchanged but for these lines, so
the tests can hold the update to "nobody new is told and nobody stops being told" (tests/test_follow_address.py). They
decided at send time: Auto-detect's pick by the name, and an address typed beside it by its own rules. Only the
single-call helpers they share with today's code come from it (_async_notify, follow_target_allowed)."""
# ruff: noqa
from __future__ import annotations

import logging
import re
from typing import Any

from custom_components.padspan_ha.presence_coordinator import FollowNotifyNotSent, _async_notify, follow_target_allowed
from custom_components.padspan_ha.quiet_errors import note as _quiet_error

HomeAssistant = Any
_LOGGER = logging.getLogger(__name__)


def _auto_targets(hass: HomeAssistant) -> list[tuple[str, str, dict[str, Any]]]:
    """What an alert with no target chosen tries, in order, mail/smtp first:
    (notify service, its name or the entity's id, the data that names it)."""
    from custom_components.padspan_ha.alert_link import is_mail  # noqa: PLC0415
    services = hass.services.async_services().get("notify", {})
    out: list[tuple[str, str, dict[str, Any]]] = []
    if "send_message" in services:
        out += [("send_message", s.entity_id, {"entity_id": s.entity_id}) for s in hass.states.async_all("notify")]
    out += [(svc, svc, {}) for svc in services if svc != "send_message"]
    out.sort(key=lambda t: 0 if is_mail(t[1]) else 1)
    return out


# ── An address typed for a Follow alert, with no target chosen ──────────────
# Auto-detect took the first mail target there is and never looked at the
# address. It is handed only to SMTP's and Google Mail's own services, which
# mail the recipient they are told (alert_link.notify_owners, never a name with
# "mail" in it: a group, a script and SendGrid take one and mail whom they
# like). A notify entity can't be told one, so it is used only when it is the
# mailbox at that address. An address nobody here knows may be a typo: the alert
# goes to it, and to the old pick as well.
# Nobody else ever gets one: an alert has people's names in it, and what stands
# in for a pick that is away may be a public channel. If the old pick is away,
# nobody gets it, as ever, and the form and the Test say so.

_ADDRESS_RE = re.compile(r"[^\s@<>()\[\],;:\"]+@[^\s@<>()\[\],;:\"']+")


def _typed_address(email: str) -> str:
    """The one address typed, in lower case; "" when it is none."""
    address = email.strip().lower()
    return address if len(address) <= 254 and _ADDRESS_RE.fullmatch(address) else ""


def _members(hass: HomeAssistant, label: str) -> set[str]:
    """A notify service, and every service in it when it is a group; not a
    member with data of its own, which can be another recipient."""
    from custom_components.padspan_ha.alert_link import notify_owners  # noqa: PLC0415
    groups, out, todo = notify_owners(hass, "group"), set(), [label]
    while todo:
        svc = todo.pop()
        if svc not in out:
            out.add(svc)
            todo += [str(m.get("action") or m.get("service") or "") for m in getattr(groups.get(svc), "entities", None) or ()
                     if not m.get("data")]
    return out


def _mailboxes(hass: HomeAssistant, label: str) -> set[str]:
    """The addresses a notify target mails when it is told none, as far as
    Home Assistant says: an SMTP entity's is in its unique id ("<entry>_<address>";
    its name has the sender's), an SMTP service has its list, and a group has its
    services'. Empty: not known."""
    from custom_components.padspan_ha.alert_link import notify_entry, is_up, notify_owners  # noqa: PLC0415
    if label.startswith("notify."):
        entry = notify_entry(hass, label)
        if getattr(entry, "platform", None) != "smtp" or not is_up(hass, label):
            return set()
        uid, own = str(entry.unique_id), f"{getattr(entry, 'config_entry_id', None)}_"
        found = {uid[len(own):] if uid.startswith(own) else uid.partition("_")[2]}
    else:
        smtp = notify_owners(hass, "smtp")
        found = {a for svc in _members(hass, label) for a in getattr(smtp.get(svc), "recipients", None) or ()}
    return {str(a).strip().lower() for a in found} - {""}


def address_targets(hass: HomeAssistant, email: str) -> tuple[list[tuple[str, str, dict[str, Any]]], bool]:
    """(the ones of _auto_targets that can send to this address, its own
    mailbox first; whether Home Assistant knows the address: one of them is
    set up for it). None when nothing here can send to it."""
    from custom_components.padspan_ha.alert_link import notify_owners  # noqa: PLC0415
    address = _typed_address(email)
    if not address:
        return [], False
    told, gmail = notify_owners(hass, "smtp", "google_mail"), notify_owners(hass, "google_mail")
    slug = re.sub(r"[^a-z0-9]+", "_", address).strip("_")        # a Gmail service is named after its account
    own, able = [], []
    for svc, label, data in _auto_targets(hass):
        mine = address in _mailboxes(hass, label)
        if not data and label in told:
            mine = mine or (svc == slug and svc in gmail)
            (own if mine else able).append((svc, label, {"target": email.strip()}))
        elif data and mine:
            own.append((svc, label, data))
    return own + able, bool(own)


def _address_targets(hass: HomeAssistant, email: str) -> tuple[list[tuple[str, str, dict[str, Any]]], bool]:
    """address_targets; nothing when it can't be worked out: an alert is never
    lost over it."""
    try:
        return address_targets(hass, email)
    except Exception:  # noqa: BLE001
        _quiet_error("presence:address_targets")
        return [], False


async def _async_to_address(
    hass: HomeAssistant, reach: list[tuple[str, str, dict[str, Any]]], title: str, message: str, link: str, context: Any = None,
) -> str:
    """Send through the first of `reach` that takes it: its label, "" when none did."""
    for svc, label, data in reach:
        try:
            await _async_notify(hass, svc, label, {"title": title, "message": message, **data}, link, context=context)
            return label
        except Exception:  # noqa: BLE001 — the next one
            _quiet_error("presence:address_send")
    return ""


def address_route(hass: HomeAssistant, email: str) -> dict[str, Any]:
    """Where a Follow alert with this address and no target chosen goes, for
    the alert's form: {service: "" when nothing can send, to_address, also: the
    old pick, when it gets it too, nobody: the old pick is all there is and it
    is unavailable}."""
    from custom_components.padspan_ha.alert_link import is_up  # noqa: PLC0415
    reach, known = address_targets(hass, email)
    pick = next((t[1] for t in _auto_targets(hass)), "")
    up = bool(pick) and is_up(hass, pick)
    return {"service": reach[0][1] if reach else pick, "to_address": bool(reach), "also": pick if reach and not known and up else "",
            "nobody": bool(pick) and not reach and not up}


async def async_send_follow_alert(
    hass: HomeAssistant, preferred: str, email: str, title: str, message: str,
    context: Any = None, *, link: str = "",
) -> tuple[str, bool, str]:
    """A Follow alert, and Follow's Test: (what it was sent through, whether
    that was to the address typed for it with no target chosen, what it went
    through as well). An address nothing here can send to, or that refuses it,
    leaves the alert to the old pick (async_send_follow_notify), and one Home
    Assistant doesn't know gets the old pick too (a typo). The form says which
    (address_route)."""
    reach, known = _address_targets(hass, email) if email and not preferred else ([], False)
    there = await _async_to_address(hass, reach, title, message, link, context)
    if there and known:
        return there, True, ""
    try:
        picked = await async_send_follow_notify(hass, preferred, email, title, message, context, link=link)
    except Exception as err:
        if not there:
            raise
        if getattr(err, "code", "") != "unavailable":     # the old pick away is no error: the form says so
            _quiet_error("presence:address_also")
        picked = ""
    return (there, True, picked) if there else (picked, False, "")


def _told_by(hass: HomeAssistant, label: str, email: str) -> set[str]:
    """Who has a notice for certain once this target has taken it: the target
    itself, and the addresses it mails. email: the one it was told, if any."""
    from custom_components.padspan_ha.alert_link import is_up, notify_owners, phone_services  # noqa: PLC0415
    try:
        if not is_up(hass, label):
            return set()
        boxes = _mailboxes(hass, label)
        if email and not label.startswith("notify.") and label not in phone_services(hass):
            # Told an address: that one has it, and the service's own list only when that is all it is.
            mailed = _members(hass, label) & set(notify_owners(hass, "smtp", "google_mail"))
            address = _typed_address(email) if mailed else ""
            return {address, *([label] if label in mailed and boxes == {address} else [])} - {""}
        return {label, *boxes}
    except Exception:  # noqa: BLE001 — nobody is taken as told
        _quiet_error("presence:notice_told")
        return set()


def ha_started(hass: HomeAssistant) -> bool:
    """Home Assistant has finished starting (its started event has fired). Only then can a notice's targets be judged:
    while it starts, notify entities and services are still loading, so one not up yet says nothing about a minute
    later. Asked through async_at_started, as everything else here waits for the start."""
    from homeassistant.core import callback  # noqa: PLC0415
    from homeassistant.helpers import start as ha_start  # noqa: PLC0415
    now: list[bool] = []
    unsub = ha_start.async_at_started(hass, callback(lambda _hass: now.append(True)))
    if not now and unsub:
        unsub()                     # only the answer was wanted, not a call at the start
    return bool(now)


async def async_send_follow_notice(
    hass: HomeAssistant, targets: list[tuple[str, str]], title: str, message: str, what: str, link: str = "", *,
    notification_id: str,
) -> str:
    """A notice that isn't about one device (an alarm, the robovac's beacon,
    Vacation Mode) to Follow's saved targets: "sent" if a target took it,
    "shown" if none did and Home Assistant's own notification shows it, ""
    if not even that. `what`: what it is, for the log.
    Such a notice is about the house and is said once, so it is never lost:
    when every target is away, refused it or is gone, or there is none, Home
    Assistant's own notification (`notification_id`, so a later one replaces
    it) shows it. Only the house's own people see that one, so nobody new is
    told, and nothing else stands in. A notice to one chosen target (a Follow
    alert, a guest's, Yesterday at home, Tell a person) reaches that target or
    nobody, and its sender says which. Everybody who got it when the address was never looked at
    still gets it: a target with an address and none chosen goes to the old
    pick, and to the address AS WELL, and to nobody else. After the others, at
    the same moment; the pick only when it hasn't had this very notice, the
    address only when it isn't known to have it. With no such target nothing is
    asked or reordered.
    Never judged while Home Assistant starts (ha_started): asked then, the
    notice is sent as here once it has started, and the answer is "later"."""
    if not ha_started(hass):
        from homeassistant.core import callback  # noqa: PLC0415
        from homeassistant.helpers import start as ha_start  # noqa: PLC0415
        ha_start.async_at_started(hass, callback(lambda _hass: hass.async_create_task(async_send_follow_notice(
            hass, targets, title, message, what, link, notification_id=notification_id))))
        return "later"

    def typed(target: tuple[str, str]) -> bool:
        return bool(target[1] and not target[0])
    some = any(map(typed, targets))
    told: set[str] = set()          # who has it for certain (_told_by)
    plain: set[str] = set()         # the targets that took it as the old pick is sent it
    sent = False
    for preferred, email in sorted(targets, key=typed):
        try:
            pick = _old_pick(hass) if typed((preferred, email)) else ""
            if not pick or pick not in told | plain:
                label = await async_send_follow_notify(hass, preferred, email, title, message, link=link)
                sent = True
                if some:
                    told |= _told_by(hass, label, email if preferred else "")
                    plain |= set() if preferred and email else {label}
        except Exception as err:  # noqa: BLE001 — FollowNotifyNotSent or the call's own
            _LOGGER.warning("%s not sent via %s: %s", what, preferred or email or "auto-detect", err)
        if typed((preferred, email)) and _typed_address(email) not in told:
            label = await _async_to_address(hass, _address_targets(hass, email)[0], title, message, link)
            if label:
                sent = True
                told |= {_typed_address(email), *(_told_by(hass, label, "") if label.startswith("notify.") else ())}
    if sent:
        return "sent"
    try:
        from homeassistant.components.persistent_notification import async_create  # noqa: PLC0415
        from custom_components.padspan_ha.alert_link import in_notification  # noqa: PLC0415
        async_create(hass, in_notification(message, link), title=title, notification_id=notification_id)
        return "shown"
    except Exception:  # noqa: BLE001
        _quiet_error("presence:notice_shown")
        return ""


def _old_pick(hass: HomeAssistant) -> str:
    """What Auto-detect tries first; "" when there is none."""
    try:
        return next((t[1] for t in _auto_targets(hass)), "")
    except Exception:  # noqa: BLE001 — said by the send
        _quiet_error("presence:notice_picked")
        return ""


async def async_send_follow_notify(
    hass: HomeAssistant, preferred: str, email: str, title: str, message: str,
    context: Any = None, *, blocking: bool = False, link: str = "",
) -> str:
    """Send one alert: the one dispatch Follow's alerts and its Test button
    (both through async_send_follow_alert) share with every other notice, so a
    Test that passes is an alert that arrives. A chosen target is tried as a
    notify entity (send_message), a legacy notify service, then another
    integration's send service — and only it.
    With none chosen, the notify targets are auto-picked, mail/smtp first.
    `context` is the person's who asked (the Test button), so Home Assistant
    checks the call against them; alerts have none, as automations do.
    `blocking`: wait for each call's answer, so one that fails raises here
    and Home Assistant does not write the failed call, message and all, to
    its log (Tell a person, tell.py); alerts are sent as they always were.
    `link`: the page the alert is about, a path in Home Assistant, carried as
    the target can (alert_link.carry). Not with `blocking`: see _async_notify.
    Returns what it was sent through, a target that could take it; raises
    FollowNotifyNotSent, "unavailable" when the one it goes to can't."""
    services = hass.services.async_services().get("notify", {})
    has_send_message = "send_message" in services
    entity_ids = [s.entity_id for s in hass.states.async_all("notify")]
    alert_data: dict[str, Any] = {"title": title, "message": message}
    wait: dict[str, Any] = {"blocking": True} if blocking else {}
    if preferred and not follow_target_allowed(preferred):
        raise FollowNotifyNotSent("not_allowed", f"{preferred} is not a notification target")
    if preferred:
        # The picker saves "notify.<name>" for both kinds of target. Only one
        # that exists as a notify ENTITY goes through send_message: a phone
        # (mobile_app) is a legacy SERVICE, and send_message aimed at an
        # entity that does not exist logs and returns, no error — so an alert
        # to a chosen phone counted as sent and went nowhere. A legacy one is
        # called by its own name, with or without the prefix.
        slug = preferred.split(".", 1)[1] if preferred.startswith("notify.") else preferred
        last_err: Exception | None = None
        if preferred in entity_ids and has_send_message:
            try:
                # Message, title and the entity only: send_message refuses any
                # other key ("extra keys not allowed @ data['target']"), so an
                # email filled in as well failed every alert to the entity.
                await _async_notify(hass, "send_message", preferred, {**alert_data, "entity_id": preferred}, link, context=context, **wait)
                return preferred
            except FollowNotifyNotSent:
                raise                                   # away: nothing stands in, a service of its name neither
            except Exception as err:  # noqa: BLE001 — reported below
                last_err = err
        if slug and slug != "send_message" and slug in services:
            try:
                await _async_notify(hass, slug, slug, {**alert_data, "target": email} if email else alert_data, link,
                                    context=context, **wait)
                return slug
            except Exception:  # noqa: BLE001
                _quiet_error("presence:follow_notify_service")
                try:
                    await hass.services.async_call("notify", slug, alert_data, context=context, **wait)
                    return slug
                except Exception as err:  # noqa: BLE001 — reported below
                    last_err = err
        if "." in preferred and not preferred.startswith("notify."):
            # Another integration's send service the picker offers
            # (telegram_bot.send_message): called as itself.
            _dom, _svc = preferred.split(".", 1)
            if hass.services.has_service(_dom, _svc):
                try:
                    await hass.services.async_call(_dom, _svc, alert_data, context=context, **wait)
                    return preferred
                except Exception as err:  # noqa: BLE001 — reported below
                    last_err = err
        # The chosen target is gone (phone renamed or removed) or its call
        # failed: counted as failed, never sent to some other phone or
        # mailbox instead.
        if last_err is not None:
            raise FollowNotifyNotSent("send_failed", f"{preferred}: {last_err}")
        raise FollowNotifyNotSent("not_found", f"{preferred} is not in Home Assistant")
    auto_targets = _auto_targets(hass)
    if not auto_targets:
        raise FollowNotifyNotSent("no_notify", "no notify services available in HA")
    last_auto_err: Exception | None = None
    for svc_name, label, data in auto_targets:
        try:
            await _async_notify(hass, svc_name, label, {**alert_data, **data}, link, context=context, **wait)
            return label
        except FollowNotifyNotSent:
            # The pick is away. What comes after it may be a public channel or
            # another person's phone, so it never stands in (an alert has
            # people's names in it): nobody has it, and the sender says so.
            raise
        except Exception as err:  # noqa: BLE001 — the next one is tried, as it always was
            last_auto_err = err
    raise FollowNotifyNotSent("send_failed", f"auto-detect: {last_auto_err}")
