# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Ripple's motion as room evidence (issue #108; 2026-11-27, reworked 2026-11-29).

Ripple (the ripple_presence integration, github.com/simoncirstoiu/Ripple)
senses motion from changes in the radio links between Zigbee devices that run
its firmware. Its binary sensors, every one of device class motion, come in
three shapes (its binary_sensor.py and entity.py):

  * a room (RoomOccupancy): on a service device "Ripple - <room>" whose
    identifiers hold (ripple_presence, room_<id>); its suggested area is the
    room only when the room is one of Home Assistant's areas. The room's
    motion, as Ripple adds it up.
  * a switch (SwitchMotion): on the receiving Zigbee device (a wall switch),
    with detected_by and last_line_on in its attributes.
  * a line (LineMotion, firmware 5.0.5+): on the RECEIVING switch's device
    too, with sender and sender_ieee in its attributes.

They are told apart the way Ripple makes them: the entity registry says the
entity is ripple_presence's, its device's identifiers say whether it is a
room, and a line carries its sender. Never by entity id or device class, which
the owner of a house can rename and which are the same for all three.

A switch's or a line's motion can be someone in another room: a line crosses
rooms, and both sit in the receiver's area. Read as that area's motion, one
movement in the sender's room would mark the receiver's room as occupied as
well, or only it. So only a room is room evidence; switches and lines are kept
out (they are already in the room Ripple adds them to, so that movement counts
once). A room is motion, never stationary presence, whatever device class it
has been given in Home Assistant.

Part of a paid add-on (the owner's decision): RIPPLE_ADDON names it, the one
line to change, and licence.hass_addon_allowed decides. Off by default as well
(settings ripple_enabled). Without Ripple, without the add-on or switched off,
kinds() is {} and every caller reads Ripple's sensors as any other motion
sensor, exactly as before. Nothing is looked up unless Home Assistant has
loaded ripple_presence, and no other integration's entity is ever matched.

The opt-in usage report (telemetry.py env.ripple, report) carries counts only,
from any house with Ripple's sensors, on or off: how many rooms, switches and
lines there are and how many rooms are in an area or in none.
"""

from __future__ import annotations

from typing import Any

from .const import DATA_SETTINGS, DOMAIN as _PADSPAN
from .quiet_errors import note as _quiet_error

DOMAIN = "ripple_presence"
# The add-on Ripple support is part of (licence.ADDONS); the owner's pick, a one-line change.
RIPPLE_ADDON = "insights"
SETTING = "ripple_enabled"
ROOM, DEVICE, LINE = "room", "device", "line"
KEPT_OUT = (DEVICE, LINE)          # may be someone in another room: never the area's evidence
REPORT_KEYS: tuple[str, ...] = ("rooms", "rooms_used", "rooms_unused", "devices", "lines")


def present(hass: Any) -> bool:
    """Home Assistant has loaded Ripple."""
    return DOMAIN in getattr(getattr(hass, "config", None), "components", ())


def enabled(hass: Any) -> bool:
    """Switched on in Settings (ripple_enabled, off by default)."""
    st = (getattr(hass, "data", None) or {}).get(_PADSPAN, {}).get(DATA_SETTINGS)
    return bool(st and (st.data or {}).get(SETTING) is True)


def active(hass: Any) -> bool:
    """Ripple is loaded, switched on and the add-on is allowed: only then does PadSpan read it as Ripple."""
    if not (present(hass) and enabled(hass)):
        return False
    from .licence import hass_addon_allowed  # noqa: PLC0415
    return hass_addon_allowed(hass, RIPPLE_ADDON)


def kind_of(entry: Any, device: Any, attributes: Any) -> str | None:
    """room, device (a switch) or line for a registry entry, its device and its state's attributes; None for any
    other integration's entity."""
    if getattr(entry, "platform", None) != DOMAIN:
        return None
    for ident in getattr(device, "identifiers", None) or ():
        if isinstance(ident, tuple) and len(ident) == 2 and ident[0] == DOMAIN and str(ident[1]).startswith("room_"):
            return ROOM
    attrs = attributes if isinstance(attributes, dict) else {}
    if "sender_ieee" in attrs or "sender" in attrs:
        return LINE
    # A switch's own motion (detected_by, last_line_on), one unavailable just now (no attributes), or a shape
    # Ripple adds later: never room evidence.
    return DEVICE


def _scan(hass: Any) -> dict[str, str]:
    """{entity id: room, device or line} for every enabled Ripple binary sensor; {} without Ripple."""
    if not present(hass):
        return {}
    try:
        from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
        dev_reg = dr.async_get(hass)
        out: dict[str, str] = {}
        for e in er.async_get(hass).entities.values():
            if e.platform != DOMAIN or e.disabled_by or not e.entity_id.startswith("binary_sensor."):
                continue
            device = dev_reg.async_get(e.device_id) if e.device_id else None
            st = hass.states.get(e.entity_id)
            kind = kind_of(e, device, getattr(st, "attributes", None))
            if kind:
                out[e.entity_id] = kind
        return out
    except Exception:  # noqa: BLE001 — registries not ready: read every sensor as any other
        _quiet_error("ripple:kinds")
        return {}


def kinds(hass: Any) -> dict[str, str]:
    """{entity id: room, device or line} for Ripple's binary sensors while PadSpan reads Ripple (active); else {},
    and every caller reads them as any other motion sensor."""
    return _scan(hass) if active(hass) else {}


def panel_state(hass: Any) -> dict[str, Any] | None:
    """For the settings payload: which add-on Ripple needs, only in a house with Ripple (None otherwise)."""
    return {"addon": RIPPLE_ADDON} if present(hass) else None


def report(hass: Any, area_of: Any) -> dict[str, int] | None:
    """env.ripple: counts only, only from a house with Ripple's sensors. area_of(entity id) -> its area or None."""
    found = _scan(hass)
    if not found:
        return None
    rooms = [eid for eid, k in found.items() if k == ROOM]
    used = sum(1 for eid in rooms if area_of(eid))
    return {"rooms": len(rooms), "rooms_used": used, "rooms_unused": len(rooms) - used,
            "devices": sum(1 for k in found.values() if k == DEVICE),
            "lines": sum(1 for k in found.values() if k == LINE)}


def report_ok(sec: Any) -> bool:
    """Whether env.ripple holds only REPORT_KEYS, each a count."""
    return (isinstance(sec, dict) and bool(sec) and set(sec) <= set(REPORT_KEYS)
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in sec.values()))
