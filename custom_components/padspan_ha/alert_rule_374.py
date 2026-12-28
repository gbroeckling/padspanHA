# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""v0.38.374's automatic senders, kept as they were: the only place the old pick still sends.

They send an alert on Auto-detect, and the house's notices, only until the house has been saved with its places
(alert_recipients: house_saved). After that nothing here is called again, whatever happens. The code is v0.38.374's
(aceb2662f, presence_coordinator.py), copied line for line; the differences, each marked "374:" where it is:
  _send               374's async_send_follow_notify: a chosen target through today's chosen path (the same code), and
                      none chosen through its automatic branch (_send_auto, its lines 1146-1161 unchanged).
  async_send_follow_notice
                      the start's deferral and Home Assistant's own notification are its caller's, as they were; it
                      answers whether a target took it.
Its helpers (_auto_targets, now _suggested_targets; address_targets, _mailboxes, _members, _told_by, _typed_address,
_async_notify) are presence_coordinator's, unchanged but for a `has` that defaults to v0.38.374's reading, and one
thing since 0.38.382: within one alert or notice _async_notify tells each device once (presence_coordinator.one_send),
so where this loop called one phone by both its names, or made the same call twice, that device is told once; whom it
tells does not change.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .presence_coordinator import (
    FollowNotifyNotSent,
    _address_targets,
    _async_notify,
    _told_by,
    _typed_address,
)
from .presence_coordinator import _suggested_targets as _auto_targets
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)


async def _send(
    hass: HomeAssistant, preferred: str, email: str, title: str, message: str,
    context: Any = None, *, link: str = "",
) -> str:
    """374: async_send_follow_notify. A chosen target as today (the chosen path did not change); none chosen, its
    automatic branch."""
    if preferred:
        from .presence_coordinator import async_send_follow_notify  # noqa: PLC0415
        return await async_send_follow_notify(hass, preferred, email, title, message, context, link=link)
    return await _send_auto(hass, title, message, context, link=link)


async def _send_auto(hass: HomeAssistant, title: str, message: str, context: Any = None, *, link: str = "") -> str:
    """374: async_send_follow_notify's automatic branch, its lines unchanged."""
    alert_data: dict[str, Any] = {"title": title, "message": message}
    wait: dict[str, Any] = {}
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
        picked = await _send(hass, preferred, email, title, message, context, link=link)
    except Exception as err:
        if not there:
            raise
        if getattr(err, "code", "") != "unavailable":     # the old pick away is no error: the form says so
            _quiet_error("presence:address_also")
        picked = ""
    return (there, True, picked) if there else (picked, False, "")


async def async_send_follow_notice(
    hass: HomeAssistant, targets: list[tuple[str, str]], title: str, message: str, what: str, link: str = "",
) -> bool:
    """v0.38.374's loop over Follow's saved targets (or [("", "")], the pick), unchanged but for two things: the
    start's deferral and Home Assistant's own notification when nobody took it are its caller's
    (presence_coordinator.async_send_follow_notice, as they were), and it answers whether a target took it."""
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
                label = await _send(hass, preferred, email, title, message, link=link)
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
    return sent


def _old_pick(hass: HomeAssistant) -> str:
    """What Auto-detect tries first; "" when there is none."""
    try:
        return next((t[1] for t in _auto_targets(hass)), "")
    except Exception:  # noqa: BLE001 — said by the send
        _quiet_error("presence:notice_picked")
        return ""
