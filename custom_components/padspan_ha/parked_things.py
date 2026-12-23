# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The things the owner chose as parked things (positioning_parked_outside): which they are, and what may be suggested.

Parked things outside show as Outside: a car's tag, heard faintly through the walls, is shown Outside instead of in
the nearest room inside. Whether a faint device is a parked thing or a tag shielded inside (in a pocket, a bag, a
metal cabinet, a freezer) is not in its readings: a pocket inside is as faint as a car on the drive. Two facts decide
it, "it is left where it is parked" and "nobody carries it", and only the owner knows them. Guessing them (from the
device's kind, from Home Assistant linking it to no person, from it going unheard and coming back) put a key tag
in a pocket and a tag shielded inside Outside, and every new misfire needed another exception. So the owner says
which things are parked things, and nothing else is ever moved. What the guess finds is only a suggestion the owner
may take (suggestions; presence_rules.looks_parked): it never moves anything.

Kept in Settings as parked_things, {object key: its PadSpan ID or ""}, the way device_heights keeps each device's
height class: a device is the chosen one under any name it goes by (its key, each of its addresses, bare or as a
ble: key: device_heights.names), and under the PadSpan ID it had when chosen (the device registry's identity, which
follows it to a new address). Removed from the panel, or with the device when it is deleted from the registry
(forget_pid). Pure: no Home Assistant object, no I/O, no clock, but for suggestions.
"""

from __future__ import annotations

import re
from typing import Any

from .device_heights import addresses, names
from .quiet_errors import note as _quiet_error

MAX_ENTRIES = 100                 # parked_things kept, at most: a house's cars and trailers, many times over
_PID = re.compile(r"ps_[0-9a-f]{12}")
KINDS = ("ble", "private_ble", "ibeacon")    # the Bluetooth devices PadSpan places, as heightRow offers its row


def clean(v: Any) -> dict[str, str]:
    """parked_things as stored: {key: PadSpan ID or ""} for keys of at most 200 characters, at most MAX_ENTRIES; an
    ID not of a PadSpan ID's shape is kept as ""."""
    out: dict[str, str] = {}
    if not isinstance(v, dict):
        return out
    for k, pid in v.items():
        if len(out) >= MAX_ENTRIES:
            break
        if isinstance(k, str) and 0 < len(k.strip()) <= 200:
            out[k.strip()] = pid if isinstance(pid, str) and _PID.fullmatch(pid) else ""
    return out


def _matcher(picks: dict[str, str]):
    """Whether an object is one the owner chose: under one of its names (device_heights.names: its key, its
    addresses), or its PadSpan ID."""
    pids = {p for p in picks.values() if p}
    by_name = {n for k in picks for n in names(k)}

    def _is(obj: Any) -> bool:
        if not isinstance(obj, dict) or not picks:
            return False
        if obj.get("padspan_id") and obj["padspan_id"] in pids:
            return True
        return any(n in by_name for n in names(obj.get("key"), addresses(obj)))
    return _is


def is_chosen(obj: Any, picks: dict[str, str]) -> bool:
    """Whether the owner chose this object (_matcher)."""
    return _matcher(picks)(obj)


def chosen(objects: Any, picks: dict[str, str]) -> set[str]:
    """The keys of the objects the owner chose, among objects (a list of objects, or {key: object})."""
    if not picks:
        return set()
    objs = objects.values() if isinstance(objects, dict) else (objects or ())
    mine = _matcher(picks)
    return {str(o["key"]) for o in objs if isinstance(o, dict) and o.get("key") and mine(o)}


def forget_pid(picks: Any, pid: str) -> dict[str, str]:
    """parked_things without the entries chosen under this PadSpan ID (a device deleted from the registry)."""
    return {k: p for k, p in clean(picks).items() if not pid or p != pid}


def house_things(objects: Any) -> list[dict]:
    """The house's own Bluetooth devices (presence_coordinator.obj_is_identified: labelled, identified, or a phone
    resolved through its key): what the owner may choose from. A stranger's tag is never offered."""
    from .presence_coordinator import obj_is_identified  # noqa: PLC0415
    objs = objects.values() if isinstance(objects, dict) else (objects or ())
    return [o for o in objs if isinstance(o, dict) and o.get("key") and o.get("kind") in KINDS and obj_is_identified(o)]


def suggestions(hass: Any, things: list[dict], data: dict | None, picks: dict[str, str]) -> set[str]:
    """The keys of the house's things (house_things) not chosen yet that look like parked things (presence_rules.
    looks_parked: a steady-signal beacon or tag nobody carries, placed by nothing else). Shown to the owner to add or
    not, never used to move anything. One the guess cannot read is not suggested, nor anything while Guests is not
    read yet."""
    from .guest_tags import tag_keys  # noqa: PLC0415
    from .presence_rules import looks_parked, phone_app_beacons  # noqa: PLC0415
    from .robot_fleet import beacon_tags  # noqa: PLC0415
    fresh = {o["key"]: o for o in things if not is_chosen(o, picks)}
    guests = tag_keys(hass, fresh) if fresh else None
    if guests is None:
        return set()
    context = {"persons": list(hass.states.async_all("person")),
               "phone_beacons": phone_app_beacons(hass) if any(o.get("kind") == "ibeacon" for o in fresh.values()) else set(),
               "guests": guests, "placed_by_others": beacon_tags(hass)}
    out: set[str] = set()
    for key, o in fresh.items():
        try:
            if looks_parked(hass, o, data, **context):
                out.add(key)
        except Exception:  # noqa: BLE001 - one odd object is not suggested; the others are
            _quiet_error("parked_things:suggest_device")
    return out
