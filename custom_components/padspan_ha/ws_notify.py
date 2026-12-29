# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for notification service discovery and test.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from .const import refusal
from .quiet_errors import note as _quiet_error
from .ws_common import admin_if_enhanced_security

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command({
    "type": "padspan_ha/notify_services_list",
    vol.Optional("email"): str,          # sent by a page from before 0.38.375 (it asked where Auto-detect sent it): not used
})
@websocket_api.async_response
async def ws_notify_services_list(hass: HomeAssistant, connection, msg) -> None:
    """Discover all available HA notification services/entities.

    WHY so many methods: HA's notify landscape is fragmented across versions.
    Legacy YAML services, entity-based platform (2024+), entity registry entries,
    entity platforms, and cross-domain services all need checking to reliably
    find every notification target.  The UI uses this to populate the alert
    service picker dropdown.
    """
    result_set: set[str] = set()

    # ── Method 1: hass.services — legacy YAML-configured services ────────
    # async_services() returns {domain: {service_name: ...}}
    # For YAML notify: name "Foo" → service "notify.foo" (lowered, spaces→_)
    try:
        all_svc = hass.services.async_services()
        notify_svc = all_svc.get("notify", {})
        for svc_name in notify_svc:
            if svc_name == "send_message":
                continue  # generic dispatcher, not a target
            # Legacy services are called as notify.{svc_name}
            result_set.add(f"notify.{svc_name}")
        _LOGGER.debug("notify discovery method1 (services): %s", list(notify_svc.keys()))
    except Exception as exc:
        _LOGGER.warning("notify discovery method1 failed: %s", exc)

    # ── Method 2: hass.services.async_services_for_domain (HA 2024.4+) ───
    try:
        if hasattr(hass.services, "async_services_for_domain"):
            domain_svc = hass.services.async_services_for_domain("notify")
            for svc_name in domain_svc:
                if svc_name != "send_message":
                    result_set.add(f"notify.{svc_name}")
            _LOGGER.debug("notify discovery method2 (for_domain): %s", list(domain_svc.keys()))
    except Exception as exc:
        _LOGGER.warning("notify discovery method2 failed: %s", exc)

    # ── Method 3: notify entities from state machine ─────────────────────
    try:
        for state in hass.states.async_all("notify"):
            result_set.add(state.entity_id)
        _LOGGER.debug("notify discovery method3 (states): %s",
                       [s.entity_id for s in hass.states.async_all("notify")])
    except Exception as exc:
        _LOGGER.warning("notify discovery method3 failed: %s", exc)

    # ── Method 4: entity registry (catches entities without state) ───────
    try:
        from homeassistant.helpers import entity_registry as er
        ent_reg = er.async_get(hass)
        for entry in ent_reg.entities.values():
            if entry.domain == "notify" and not entry.disabled_by:
                result_set.add(entry.entity_id)
    except Exception as exc:
        _LOGGER.warning("notify discovery method4 failed: %s", exc)

    # ── Method 5: entity platforms ───────────────────────────────────────
    try:
        from homeassistant.helpers import entity_platform
        for platform in entity_platform.async_get_platforms(hass, "notify"):
            for entity in platform.entities.values():
                if hasattr(entity, "entity_id"):
                    result_set.add(entity.entity_id)
    except Exception as exc:
        _LOGGER.warning("notify discovery method5 failed: %s", exc)

    # ── Method 6: scan ALL services for notify-like domains ──────────────
    # Some integrations register under their own domain with send_message
    try:
        all_svc = hass.services.async_services()
        for domain, svcs in all_svc.items():
            if domain == "notify":
                continue
            # Look for domains that have a "send_message" or "notify" service
            if "send_message" in svcs or "notify" in svcs:
                result_set.add(f"{domain}.send_message")
    except Exception as exc:
        _LOGGER.warning("notify discovery method6 failed: %s", exc)

    has_send_message = False
    try:
        has_send_message = "send_message" in hass.services.async_services().get("notify", {})
    except Exception:
        _quiet_error("ws_notify:services_list")
        pass

    result = sorted(result_set)
    # Debug, not warning: a normal answer to the picker, every time it opens
    # (it was the only WARNING the opt-in report saw across the fleet).
    _LOGGER.debug(
        "notify_services_list result: %s (has_send_message=%s)",
        result, has_send_message,
    )
    out: dict[str, Any] = {"services": result, "has_send_message": has_send_message}
    # What Auto-detect would have picked: offered beside an empty choice, never chosen for anyone (alert_recipients);
    # and, for an administrator, where the house's notices go (Settings' "Where alarms go"): addresses are in it.
    from .alert_recipients import notices_view, suggestion, waiting_for  # noqa: PLC0415
    offered = suggestion(hass)
    out["suggested"] = offered[0] if offered else ""
    admin = getattr(getattr(connection, "user", None), "is_admin", False) is True
    try:
        # What a house not saved yet waits for: to an administrator by name (an integration's, an entity), to anyone
        # else by its word alone (an entity's id can hold a mailbox's address).
        out["waiting"] = [[w, n if admin else ""] for w, n in waiting_for(hass)]
    except Exception:  # noqa: BLE001 — the forms say only that it waits
        _quiet_error("ws_notify:waiting_for")
    # The names Home Assistant shows for the targets (an entity's friendly name, a phone's), and which mail an address.
    from .alert_recipients import mail_targets, target_labels  # noqa: PLC0415
    out["labels"] = target_labels(hass, admin)
    out["mail_targets"] = mail_targets(hass)
    if admin:
        try:
            out["notices"] = notices_view(hass)
        except Exception:  # noqa: BLE001 — Settings says nothing then
            _quiet_error("ws_notify:notices_view")
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/notify_test",
        vol.Optional("recipients"): vol.All(list, vol.Length(max=20)),   # [[notify target, address]]: the form's rows
        vol.Optional("email"): str,        # a page from before 0.38.375: one target and its address
        vol.Optional("service"): str,
        vol.Optional("key"): str,          # the device whose alerts are tested: the link to it goes along
        vol.Optional("addr"): str,         # the alert's own key: the places it is saved with are tested as Save keeps them
        vol.Optional("places_state"): str, # what the form showed (follow_alert_get's _places_state): alert_recipients.left_as_stored
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_notify_test(hass: HomeAssistant, connection, msg) -> None:
    """Send a test notification exactly as a Follow alert is sent
    (presence_coordinator.async_send_follow_alert): to each recipient the form shows, (target, address), and to
    nobody else; with no rows that a Save would leave as stored, to where the alert goes as stored. The answer says,
    for each, whether it went (results: target, address, sent, code), so a Test that
    passes is an alert that arrives, to exactly those. With nobody to send to, it is refused in the words a save is
    (alert_recipients.problem), a suggestion with them. A page from before 0.38.375 sends one target (service) and its
    address: tested as ever, its errors in their words; one that sends none was on Auto-detect, which no longer picks:
    asked to reload. With Enhanced security on, refused to anyone but an administrator, as the save is: their alert
    form is read only, with no place on it to test (the owner's choice, 2026-12-28; member_answers.py).
    """
    from .alert_link import follow_page  # noqa: PLC0415
    from .alert_recipients import OLD_PAGE, clean, problem, send_problem  # noqa: PLC0415
    from .presence_coordinator import async_send_follow_alert  # noqa: PLC0415
    from .telemetry import bump  # noqa: PLC0415
    from .ws_common import STALE_STAND_IN_MESSAGE, hider_for, unhidden_for  # noqa: PLC0415
    email = str(msg.get("email") or "").strip()
    chosen = str(msg.get("service") or "").strip()
    rows = msg.get("recipients")
    if rows is not None:
        pairs = clean(rows)
        if pairs is None:
            connection.send_error(msg["id"], "not_readable", "These alert settings could not be read.")
            return
        from .alert_recipients import _due, alert_places, left_as_stored, recipients  # noqa: PLC0415
        from .const import DATA_ALERTS  # noqa: PLC0415
        from .ws_common import loaded_or_refuse  # noqa: PLC0415
        store, addr = None, str(msg.get("addr") or "").strip()
        if addr:
            # Not loaded: what the alert was saved with can't be read, and is not taken to be nothing.
            store = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)
            if store is None:
                return
        stored = store.get_config(addr) if store is not None else None
        kept = recipients(stored)
        # No rows the Save would leave as stored (left_as_stored, the one judgment Save makes): tested where the alert
        # goes as stored. Still waiting for the update's save (the house not saved yet, or an alert from before the
        # update restored since): where v0.38.374 sends it, by the senders' own test (_due); else its saved places.
        automatic = False
        if left_as_stored(hass, stored, pairs, msg.get("places_state")):
            automatic = _due(hass, stored)
            pairs = [] if automatic else alert_places(hass, stored)
        why = None if automatic else problem(hass, pairs, kept=kept)   # the one check Save makes: a row Save keeps, Test sends
        if why is not None:
            send_problem(connection, msg["id"], why)
            return
    elif not chosen:
        connection.send_error(msg["id"], "old_page", OLD_PAGE)
        return
    else:
        pairs = [(chosen, email)]
    # A screen trimmed by Enhanced security sends the device's stand-in: the real key finds its PadSpan ID, and the
    # link carries only what that screen shows (the ID, or the stand-in), never the address.
    key, known = await unhidden_for(hass, connection, str(msg.get("key") or "").strip(), "key")
    if not known:
        # A stand-in this house never gave out, or a raw address (a guess): the link would name the device it hits.
        connection.send_error(msg["id"], "not_found", STALE_STAND_IN_MESSAGE)
        return
    hide = await hider_for(hass, connection)
    words = ("PadSpan HA — Test Notification",
             "This is a test from PadSpan HA. If you see this, your notification pipeline is working correctly.")
    # A row not called because an earlier row told the same device (presence_coordinator.one_send): {its index: that row}.
    repeats: dict[int, tuple[str, str]] = {}
    if rows is not None and automatic:
        from .alert_recipients import async_send_alert  # noqa: PLC0415
        results = [(label, "", label, err) for _t, _a, label, err in await async_send_alert(
            hass, stored, *words, link=follow_page(hass, key, hide), context=connection.context(msg))]
    else:
        results = await async_send_follow_alert(hass, pairs, *words, context=connection.context(msg),
                                                link=follow_page(hass, key, hide), repeats=repeats)
    sent = [label for _t, _a, label, err in results if err is None]
    # The opt-in report (#151): a Test that failed somewhere, as alerts to it would.
    if len(sent) == len(results):
        bump(hass, "follow_test_sent")
    else:
        bump(hass, "follow_test_failed")
    if rows is not None:
        # A repeat is "sent" (its device has the test) and says which row told it: it was not called itself.
        connection.send_result(msg["id"], {"ok": bool(sent), "automatic": automatic, "results": [
            {"target": t, "address": a, "sent": err is None, "code": "" if err is None else err.code,
             **({"same_as": list(repeats[i])} if i in repeats else {})} for i, (t, a, _l, err) in enumerate(results)]})
        return
    (_t, _a, used, err) = results[0]
    if err is None:
        _LOGGER.info("PadSpan test notification sent via %s", used)
        connection.send_result(msg["id"], {"ok": True, "service": used})
    elif err.code == "unavailable":
        connection.send_error(
            msg["id"], "unavailable",
            **refusal("{target} is unavailable in Home Assistant now, so nobody got the test. "
                      "Follow alerts to it are not sent either until it is back.", target=err.target)
        )
    elif err.code == "not_allowed":
        connection.send_error(
            msg["id"], "not_allowed",
            **refusal("{target} is not a notification target: pick where to send from the list.", target=chosen)
        )
    elif err.code == "not_found":
        connection.send_error(
            msg["id"], "not_found",
            **refusal("{target} was not found in Home Assistant (renamed or removed?). "
                      "Follow alerts to it are not sent either: pick where to send again.", target=chosen)
        )
    else:
        connection.send_error(
            msg["id"], "send_failed",
            f"Send failed: {err}. "
            "Check HA Settings → Devices & Services for your notification provider's configuration."
        )
