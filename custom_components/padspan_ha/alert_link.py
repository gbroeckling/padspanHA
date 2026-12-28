# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The page an alert opens when it is tapped, and how each kind of target carries it.

Every alert goes through presence_coordinator.async_send_follow_notify, which takes the page as `link` (a path in Home
Assistant: follow_page, atlas_page, GUESTS_PAGE) and asks carry() what to send for it:

  a phone    its tap ("clickAction" on Android, "url" on an iPhone). Only the service the Companion App registered for
             the phone takes them: notify.send_message refuses any key but the message and title, so a phone chosen as a
             notify entity is sent to through that service, and through its entity as ever when that fails.
  mail       the full address on a last line of its own, where Home Assistant has an address reached from outside.
  the rest   nothing: the alert goes exactly as it always did.

What a target is, is asked of Home Assistant (notify_owners), never read from its name: a notify group can be called
mobile_app_everyone and pass a phone's tap on to a Signal that refuses the whole message for it, and a Telegram chat can
be called mail_to_telegram and is no place for the house's address.

Home Assistant's own notifications take Markdown (in_notification). A link never decides whether an alert goes, or to
whom: what fails here, or leaves any doubt about what a target is, leaves the link out ("" is no link).
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlencode

from .const import DATA_DEVICE_REGISTRY, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

GUESTS_PAGE = "/padspan-ha?view=guests"


def _settings(hass: Any) -> dict[str, Any]:
    return getattr((hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS), "data", None) or {}


def atlas_page(hass: Any, **query: str) -> str:
    """The Atlas, or the Overview while the Atlas's own page is switched off (as panel.py registers it). "" on an error."""
    try:
        if _settings(hass).get("lights_panel_enabled"):
            return "/padspan-lights" + (f"?{urlencode(query)}" if query else "")
        return f"/padspan-ha?{urlencode({'view': 'overview', **query})}"
    except Exception:  # noqa: BLE001 — the alert goes without its link
        _quiet_error("alert_link:atlas_page")
        return ""


def follow_page(hass: Any, key: str, hide: Any = None) -> str:
    """Follow on one device (panel.js ?follow=), named by its PadSpan ID. Its key is its Bluetooth address, and a link
    goes out through a push service or a mail server: the key only for a device with no ID, and never a phone's,
    whose key is its secret Bluetooth key (a phone has an ID always: padspan_id_of). `hide` (ws_common.hider_for): for someone Enhanced security trims, the
    name as their screen has it, never the address or an ID worked out from it. "" on an error."""
    try:
        from .entity_identity import moved, padspan_id_of  # noqa: PLC0415 - the one rule for which keys name nothing
        from .ws_common import key_in  # noqa: PLC0415 - and the phone-key rule
        reg = (hass.data.get(DOMAIN) or {}).get(DATA_DEVICE_REGISTRY)
        name = reg.resolve(key) if key and reg is not None else None
        if not name and key and (moved(key) or key_in(hass, key)):
            # A phone, in any spelling (irk:, ESPresense's ble:IRK:), or any text the phone-key rule finds a key in:
            # its PadSpan ID, the one its entities and tag id go by, never the key.
            name = padspan_id_of(reg, key)
        name = name or key
        if name and hide is not None:
            name = hide(name)
        return f"/padspan-ha?follow={quote(name, safe='')}" if name else "/padspan-ha?view=follow"
    except Exception:  # noqa: BLE001 — the alert goes without its link
        _quiet_error("alert_link:follow_page")
        return ""


def in_notification(message: str, link: str) -> str:
    """The text of one of Home Assistant's own notifications, with its link (Markdown)."""
    return f"{message}\n\n[Open in PadSpan]({link})" if link else message


def is_mail(name: str) -> bool:
    """Whether a notify target is called mail: Auto-detect's order, which has always gone by the name."""
    return "mail" in name.lower() or "smtp" in name.lower()


def notify_owners(hass: Any, *platforms: str) -> dict[str, Any]:
    """{notify service: the object behind it} for the services that one of these integrations really handles. Home
    Assistant keeps each notify integration's objects, but a service's name belongs to whoever took it first
    (notify.notify: SMTP's without a name, or the Companion App's), so the handler behind the name is looked at. What
    can't be told isn't here."""
    loaded = hass.data.get("notify_services") or {}
    objects = [o for p in platforms for o in loaded.get(p) or []]
    out = {}
    for name, service in (hass.services.async_services().get("notify") or {}).items():
        owner = getattr(getattr(getattr(service, "job", None), "target", None), "__self__", None)
        if owner is not None and any(owner is o for o in objects):
            out[name] = owner
    return out


def phone_services(hass: Any) -> dict[str, str]:
    """{notify service: webhook id of the phone} for the services the Companion App registered, one for each phone."""
    return {name: owner.registered_targets[name] for name, owner in notify_owners(hass, "mobile_app").items()
            if name in (getattr(owner, "registered_targets", None) or {})}


def is_up(hass: Any, label: str) -> bool:
    """Whether a notify target can take anything: Home Assistant skips an entity that is unavailable or gone without a
    word. ("unknown" is up: a notify entity's state is when it was last used.)"""
    if not label.startswith("notify."):
        return True
    try:
        state = hass.states.get(label)
        return state is not None and state.state != "unavailable"
    except Exception:  # noqa: BLE001
        _quiet_error("alert_link:is_up")
        return False


def notify_entry(hass: Any, entity_id: str) -> Any:
    """A notify entity's registry entry, for what it is (.platform), or None."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    return er.async_get(hass).async_get(entity_id)


def _phone_service(hass: Any, entity_id: str) -> str | None:
    """The Companion App's service for the phone behind a notify entity that can take something now; None when it is no
    phone or there is none."""
    entry = notify_entry(hass, entity_id)
    if getattr(entry, "platform", None) != "mobile_app" or not is_up(hass, entity_id):
        return None
    phone = hass.config_entries.async_get_entry(entry.config_entry_id)
    webhook = phone.data.get("webhook_id") if phone is not None else None
    return next((svc for svc, hook in phone_services(hass).items() if webhook and hook == webhook), None)


def device_of(hass: Any, svc: str, target: str, payload: dict[str, Any]) -> str:
    """Who one notify call reaches, as Home Assistant's registries say: a phone is its Companion App registration (its
    webhook), whether it is called as its notify entity (the entity registry's entry, and the mobile_app login it
    belongs to: _phone_service's way) or as the service the app registered for it (phone_services), so its two names
    are one phone. Anything else is the call itself: that target, told that address. "" when it can't be told: then it
    is nobody's yet (presence_coordinator._async_notify sends it). A group is the group: who is in it is Home
    Assistant's."""
    try:
        hook = None
        if target.startswith("notify."):
            entry = notify_entry(hass, target)
            if getattr(entry, "platform", None) == "mobile_app":
                login = hass.config_entries.async_get_entry(entry.config_entry_id)
                hook = login.data.get("webhook_id") if login is not None else None
        else:
            hook = phone_services(hass).get(target)
        return f"phone:{hook}" if hook else f"call:{svc}|{target}|{payload.get('target')}"
    except Exception:  # noqa: BLE001
        _quiet_error("alert_link:device_of")
        return ""


async def _shut_out(hass: Any, svc: str) -> bool:
    """Whether this phone can't open PadSpan: only administrators may (panels_admin_only) and whoever signed in on it is
    none. Not known: False, and the link stays."""
    if _settings(hass).get("panels_admin_only") is not True:
        return False
    try:
        webhook = phone_services(hass).get(svc)
        phone = next((e for e in hass.config_entries.async_entries("mobile_app") if e.data.get("webhook_id") == webhook), None)
        user = await hass.auth.async_get_user(phone.data["user_id"]) if phone is not None else None
        return user is not None and user.is_admin is False
    except Exception:  # noqa: BLE001
        _quiet_error("alert_link:shut_out")
        return False


def _from_outside(hass: Any, link: str) -> str | None:
    """The link's full address, or None when Home Assistant has none that is reached from outside."""
    try:
        from homeassistant.helpers.network import get_url  # noqa: PLC0415
        return get_url(hass, allow_internal=False, prefer_external=True).rstrip("/") + link
    except Exception:  # noqa: BLE001 — no such address set up
        _quiet_error("alert_link:address")
        return None


def _bump(hass: Any, word: str) -> None:
    """One more for the opt-in report. Never raises: an alert that went is not sent again over its count."""
    try:
        from .telemetry import bump  # noqa: PLC0415
        bump(hass, word)
    except Exception:  # noqa: BLE001
        _quiet_error("alert_link:bump")


async def carry(hass: Any, svc: str, target: str, payload: dict[str, Any], link: str) -> tuple[str, dict[str, Any]] | None:
    """(notify service, data) that send `payload` with `link`, or None to send it as it is. svc: the notify service it
    goes through as it is; target: that service's own name, or the notify entity's id."""
    if not link:
        return None
    try:
        entity = target.startswith("notify.")
        phone = _phone_service(hass, target) if entity else target if target in phone_services(hass) else None
        if phone:
            if await _shut_out(hass, phone):
                return None
            data = {k: v for k, v in payload.items() if k != "entity_id"}
            return phone, {**data, "data": {"clickAction": link, "url": link}}
        mail = getattr(notify_entry(hass, target), "platform", None) == "smtp" if entity \
            else target in notify_owners(hass, "smtp", "google_mail")
        if mail and link not in payload["message"]:          # Yesterday at home's text has its address already
            address = _from_outside(hass, link)
            if address:
                return svc, {**payload, "message": f"{payload['message']}\n{address}"}
    except Exception:  # noqa: BLE001 — the alert goes without its link
        _quiet_error("alert_link:carry")
    return None
