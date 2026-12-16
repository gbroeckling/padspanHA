# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The page an alert opens when it is tapped, and how each kind of target carries it.

Every alert goes through presence_coordinator.async_send_follow_notify, which takes the page as `link` (a path in Home
Assistant: follow_page, atlas_page, GUESTS_PAGE) and asks carry() what to send for it:

  a phone    its tap ("clickAction" on Android, "url" on an iPhone). Only the Companion App's own service
             (notify.mobile_app_<name>) takes them: notify.send_message refuses any key but the message and title, so a
             phone chosen as a notify entity is sent to through its own service.
  mail       the full address on a last line of its own, where Home Assistant has an address reached from outside.
  the rest   nothing: the alert goes as it always did.

Home Assistant's own notifications take Markdown (in_notification). A link never decides whether an alert goes, or to
whom: what fails here, or leaves any doubt about whose phone it is, leaves the link out ("" is no link).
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


def follow_page(hass: Any, key: str) -> str:
    """Follow on one device (panel.js ?follow=), named by its PadSpan ID. Its key is its Bluetooth address, and a link
    goes out through a push service or a mail server: the key only for a device with no ID, and never an IRK phone's,
    whose key is its secret Bluetooth key. "" on an error."""
    try:
        reg = (hass.data.get(DOMAIN) or {}).get(DATA_DEVICE_REGISTRY)
        name = reg.resolve(key) if key and reg is not None else None
        name = name or ("" if key.lower().startswith("irk:") else key)
        return f"/padspan-ha?follow={quote(name, safe='')}" if name else "/padspan-ha?view=follow"
    except Exception:  # noqa: BLE001 — the alert goes without its link
        _quiet_error("alert_link:follow_page")
        return ""


def in_notification(message: str, link: str) -> str:
    """The text of one of Home Assistant's own notifications, with its link (Markdown)."""
    return f"{message}\n\n[Open in PadSpan]({link})" if link else message


def is_mail(name: str) -> bool:
    """Whether a notify target is mail, by its name."""
    return "mail" in name.lower() or "smtp" in name.lower()


def _phones(hass: Any, svc: str) -> list[Any]:
    """The Companion App's phones whose notify service this is, as Home Assistant names it: after the name the app has
    for the phone, never the name it was given in Home Assistant. A phone handed on keeps its old name in the app, so
    the given name can be another phone's service."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    from homeassistant.util import slugify  # noqa: PLC0415
    return [d for d in dr.async_get(hass).devices.values()
            if any(i[0] == "mobile_app" for i in d.identifiers) and slugify(f"mobile_app_{d.name}") == svc]


def _phone_service(hass: Any, entity_id: str) -> str | None:
    """The notify service of the phone behind a notify entity, only when it is that phone's beyond doubt: named after the
    app's own name for it, and no other phone goes by that name. None otherwise, or when it is no phone."""
    from .tell import _phone_device  # noqa: PLC0415
    from .ws_companion import mobile_app_notify_service  # noqa: PLC0415
    device = _phone_device(hass, entity_id)
    svc = mobile_app_notify_service(hass, device) if device is not None else None
    return svc if svc and [d.id for d in _phones(hass, svc)] == [device.id] else None


async def _shut_out(hass: Any, svc: str) -> bool:
    """Whether this phone can't open PadSpan: only administrators may (panels_admin_only) and whoever signed in on it is
    none. Not known: False, and the link stays."""
    if _settings(hass).get("panels_admin_only") is not True:
        return False
    try:
        entries = [hass.config_entries.async_get_entry(e) for d in _phones(hass, svc) for e in d.config_entries]
        users = [await hass.auth.async_get_user(e.data["user_id"]) for e in entries if e and e.domain == "mobile_app"]
        return bool(users) and all(u is not None and u.is_admin is False for u in users)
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


def _platform(hass: Any, entity_id: str) -> str:
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    return str(getattr(er.async_get(hass).async_get(entity_id), "platform", ""))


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
        phone = _phone_service(hass, target) if entity else target if target.startswith("mobile_app_") else None
        if phone:
            if await _shut_out(hass, phone):
                return None
            data = {k: v for k, v in payload.items() if k != "entity_id"}
            return phone, {**data, "data": {"clickAction": link, "url": link}}
        # Yesterday at home's text has its address already.
        if (is_mail(target) or (entity and is_mail(_platform(hass, target)))) and link not in payload["message"]:
            address = _from_outside(hass, link)
            if address:
                return svc, {**payload, "message": f"{payload['message']}\n{address}"}
    except Exception:  # noqa: BLE001 — the alert goes without its link
        _quiet_error("alert_link:carry")
    return None
