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
room, and a line carries its sender, in its attributes while it reads and in
the unique id Ripple gives it always (ripple_presence_<receiver>_line_<sender>,
both Zigbee addresses), so an unavailable line is still a line. Never by entity
id or device class, which the owner of a house can rename and which are the
same for all three.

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

The link overlay (#108, 2026-12-22: "The link overlay and Spatial Context are
still to come"): links() says, for the Atlas, each pair of switches a line runs
between, once (a line each way between the same two switches, and a switch in
ZHA, Zigbee2MQTT and deCONZ at once, are one pair, by their Zigbee addresses,
zigbee_twins.device_copy), where each end is on the map (an entity of that
switch's device placed on the map; else the centre of the room of its Home
Assistant area, said as only near; else nowhere, and the pair is listed as not
drawn) and the rooms the straight line between them crosses (room_graph.along,
the rooms as live positions name them). It is a drawing and a list only: no
room's motion, no presence and no setting is read from it. Shown only while
Ripple is read (active), on an Atlas screen that ticks it in its ⋯ list
(views/live_aboard_show.js ripple_links) or, on the classic layout, with
Settings → Atlas → Ripple's radio links (ATLAS_SETTING); off by default both.

The opt-in usage report (telemetry.py env.ripple, report) carries counts only,
from any house with Ripple's sensors, on or off: how many rooms, switches and
lines there are and how many rooms are in an area or in none; while Ripple is
read, how many pairs of switches its lines make and how many of them can be
drawn, only near, not at all (an end not on the map) or not on one floor.
"""

from __future__ import annotations

import math
import re
from typing import Any

from homeassistant.components import websocket_api

from .const import DATA_SETTINGS, DOMAIN as _PADSPAN
from .quiet_errors import note as _quiet_error

DOMAIN = "ripple_presence"
# The add-on Ripple support is part of (licence.ADDONS); the owner's pick, a one-line change.
RIPPLE_ADDON = "insights"
SETTING = "ripple_enabled"
ATLAS_SETTING = "atlas_ripple_enabled"   # the link overlay on the classic layout's Atlas, for the whole house; off
ROOM, DEVICE, LINE = "room", "device", "line"
KEPT_OUT = (DEVICE, LINE)          # may be someone in another room: never the area's evidence
# A line's unique id as Ripple makes it (entity.py SwitchEntityBase: f"{DOMAIN}_{ieee}_{key}", key f"line_{tx}").
_LINE_UID = re.compile(r"^ripple_presence_(?P<rx>[^_]+)_line_(?P<tx>[^_]+)$")
LINK_STEP_M = 0.1                  # a line is walked this finely for the rooms it crosses (room_graph.along)
LINK_KEYS: tuple[str, ...] = ("pairs", "drawn", "near", "unplaced", "floors")
REPORT_KEYS: tuple[str, ...] = ("rooms", "rooms_used", "rooms_unused", "devices", "lines",
                                *(f"links_{k}" for k in LINK_KEYS))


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


def line_ends(entry: Any) -> tuple[str, str] | None:
    """(receiver, sender), each a Zigbee address as zigbee_twins writes it, from a Ripple line's registry entry (its
    unique id, which Ripple keeps whatever the entity is called and whether it reads now); None for anything else."""
    if getattr(entry, "platform", None) != DOMAIN:
        return None
    m = _LINE_UID.match(str(getattr(entry, "unique_id", None) or ""))
    if not m:
        return None
    from .zigbee_twins import zigbee_address  # noqa: PLC0415
    rx, tx = zigbee_address(m.group("rx")), zigbee_address(m.group("tx"))
    return (rx, tx) if rx and tx else None


def kind_of(entry: Any, device: Any, attributes: Any) -> str | None:
    """room, device (a switch) or line for a registry entry, its device and its state's attributes; None for any
    other integration's entity."""
    if getattr(entry, "platform", None) != DOMAIN:
        return None
    for ident in getattr(device, "identifiers", None) or ():
        if isinstance(ident, tuple) and len(ident) == 2 and ident[0] == DOMAIN and str(ident[1]).startswith("room_"):
            return ROOM
    attrs = attributes if isinstance(attributes, dict) else {}
    if "sender_ieee" in attrs or "sender" in attrs or line_ends(entry):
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
    """For the settings payload, only in a house with Ripple (None otherwise): which add-on Ripple needs, and whether
    PadSpan reads it now (active: the Atlas offers the link overlay only then)."""
    return {"addon": RIPPLE_ADDON, "active": active(hass)} if present(hass) else None


# ── the link overlay ────────────────────────────────────────────────────────

def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def link_map(lines: list[tuple], devices: Any, entities_of: dict[str, list[str]], placed: dict[str, Any],
             geometry: dict[str, Any], area_names: dict[str, str], innermost: bool = False) -> dict[str, Any]:
    """The link overlay from what links() read (pure, no Home Assistant object).

    lines        [(entity id, receiver's address or None, the line's device id, sender's address, Ripple's name for
                 the sender or "")]
    devices      Home Assistant's device entries
    entities_of  {device id: [its entity ids]}
    placed       {entity id: {x_m, y_m, floor_id}}: the devices placed on the map (ModelStore.light_positions_m)
    geometry     the drawn rooms (ModelStore.room_geometry_m); area_names {area id: name}; innermost: a place's room as
                 live positions name it (positioning_innermost_room)

    {"links": [{key, entities, a, b, floor_id, rooms, drawn, why}], "counts": {LINK_KEYS}}. One link a pair of switches
    (a, the end with the lower address). An end: {name, how: "placed" | "room" (its area's room's centre: near only) |
    "none", x_m, y_m, floor_id, room}. drawn: both ends on the map on one floor, with the rooms the line crosses from a
    to b; else why: "unplaced" (an end on no map) or "floors" (its ends on two floors)."""
    import hashlib  # noqa: PLC0415
    from . import room_graph as rg  # noqa: PLC0415
    from .const import DEFAULT_FLOOR_ID  # noqa: PLC0415
    from .util import ha_devices  # noqa: PLC0415
    from .zigbee_twins import RANK, _name, device_copy, zigbee_address  # noqa: PLC0415

    house = rg.House(geometry or {}, None, None, innermost)
    centres = rg.centres(geometry or {})
    rooms_lc = {str(r).strip().lower(): str(r) for r in house.polys}
    devs = [d for d in (ha_devices(devices) if hasattr(devices, "devices") else list(devices or ()))
            if not getattr(d, "disabled_by", None)]
    by_id = {str(d.id): d for d in devs}
    by_addr: dict[str, list[tuple[int, str, Any]]] = {}
    for d in devs:
        c = device_copy(d)
        addr, rank = (c[0], RANK.get(c[1], 9)) if c and not c[2] else (None, 9)
        if addr is None:                    # Ripple's own device for a switch, in its development mode
            addr = next((zigbee_address(i[1]) for i in (getattr(d, "identifiers", None) or ())
                         if isinstance(i, tuple) and len(i) == 2 and i[0] == DOMAIN and zigbee_address(i[1])), None)
        if addr:
            by_addr.setdefault(addr, []).append((rank, str(d.id), d))
    for v in by_addr.values():
        v.sort(key=lambda t: t[:2])         # the copy zigbee_twins keeps first: its name is the one said

    def end(cands: list[Any], fallback: str) -> dict[str, Any]:
        # Ripple's own name for a sender Home Assistant has no device for; never its address (Ripple names a device it
        # doesn't know by it), so the answer carries no Zigbee address (Enhanced security sends it to anyone as it is).
        name = _name(cands[0]) if cands else (fallback if fallback and not zigbee_address(fallback) else "Unnamed device")
        for d in cands:
            for eid in sorted(entities_of.get(str(d.id), ())):
                p = placed.get(eid)
                x, y = (_num(p.get("x_m")), _num(p.get("y_m"))) if isinstance(p, dict) else (None, None)
                if x is not None and y is not None:
                    fl = str(p.get("floor_id") or DEFAULT_FLOOR_ID)
                    return {"name": name, "how": "placed", "x_m": round(x, 3), "y_m": round(y, 3), "floor_id": fl,
                            "room": house.at(fl, x, y)}
        for d in cands:
            room = rooms_lc.get(str(area_names.get(str(getattr(d, "area_id", None) or "")) or "").strip().lower())
            if room and room in centres:
                x, y = centres[room]
                return {"name": name, "how": "room", "x_m": round(x, 3), "y_m": round(y, 3),
                        "floor_id": house.floor_of(room), "room": room}
        return {"name": name, "how": "none", "x_m": None, "y_m": None, "floor_id": None, "room": None}

    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for eid, rx, dev_id, tx, tx_name in lines:
        own = by_id.get(str(dev_id or ""))
        rx_key = rx or f"device:{dev_id}"
        rx_c = [t[2] for t in by_addr.get(rx, [])] if rx else []
        if own is not None and own not in rx_c:
            rx_c.append(own)
        ends = {rx_key: (rx_c, ""), tx: ([t[2] for t in by_addr.get(tx, [])], tx_name)}
        key = tuple(sorted((rx_key, tx)))
        got = pairs.setdefault(key, {"entities": [], "ends": ends})
        got["entities"].append(eid)
        for k, v in ends.items():           # a receiver's own device, known only from the other way round
            if len(v[0]) > len(got["ends"].get(k, ([], ""))[0]):
                got["ends"][k] = v
    out: list[dict[str, Any]] = []
    counts = dict.fromkeys(LINK_KEYS, 0)
    for key in sorted(pairs):
        p = pairs[key]
        a, b = (end(*p["ends"][k]) for k in key)
        link = {"key": hashlib.sha1("|".join(key).encode("utf-8")).hexdigest()[:10], "entities": sorted(p["entities"]),
                "a": a, "b": b, "floor_id": None, "rooms": [], "drawn": False, "why": None}
        counts["pairs"] += 1
        if "none" in (a["how"], b["how"]):
            link["why"] = "unplaced"
        elif a["floor_id"] != b["floor_id"]:
            link["why"] = "floors"
        else:
            link.update(drawn=True, floor_id=a["floor_id"],
                        rooms=rg.along(house, a["floor_id"], [a["x_m"], a["y_m"]], [b["x_m"], b["y_m"]], LINK_STEP_M))
            counts["drawn"] += 1
            counts["near"] += "room" in (a["how"], b["how"])
        if link["why"]:
            counts[link["why"]] += 1
        out.append(link)
    return {"links": out, "counts": counts}


def links(hass: Any) -> dict[str, Any]:
    """The link overlay for the Atlas (padspan_ha/ripple_links): link_map on this Home Assistant while Ripple is read
    (active); nothing otherwise. Reads only."""
    out: dict[str, Any] = {"links": [], "counts": dict.fromkeys(LINK_KEYS, 0)}
    if not active(hass):
        return out
    try:
        from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er  # noqa: PLC0415
        from .const import DATA_MODEL  # noqa: PLC0415
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        from .zigbee_twins import zigbee_address  # noqa: PLC0415
        ent_reg = er.async_get(hass)
        lines = []
        for eid, kind in _scan(hass).items():
            if kind != LINE:
                continue
            e = ent_reg.async_get(eid)
            ends = line_ends(e)
            attrs = getattr(hass.states.get(eid), "attributes", None) or {}
            tx = ends[1] if ends else zigbee_address(attrs.get("sender_ieee"))
            if tx:
                lines.append((eid, ends[0] if ends else None, getattr(e, "device_id", None), tx, str(attrs.get("sender") or "")))
        entities_of: dict[str, list[str]] = {}
        for e in ent_reg.entities.values():
            if e.device_id and not e.disabled_by:
                entities_of.setdefault(str(e.device_id), []).append(e.entity_id)
        mdl = (getattr(hass, "data", None) or {}).get(_PADSPAN, {}).get(DATA_MODEL)
        placed = (mdl.light_positions_m() if mdl is not None else None) or {}
        geometry = (mdl.room_geometry_m() if mdl is not None else None) or {}
        area_names = {a.id: a.name for a in ar.async_get(hass).async_list_areas()}
        return link_map(lines, dr.async_get(hass), entities_of, placed, geometry, area_names, innermost_on(hass))
    except Exception:  # noqa: BLE001 — registries or the map not ready: nothing drawn this time
        _quiet_error("ripple:links")
        return out


def report(hass: Any, area_of: Any) -> dict[str, int] | None:
    """env.ripple: counts only, only from a house with Ripple's sensors. area_of(entity id) -> its area or None.
    While Ripple is read, the link overlay's counts too (links_<LINK_KEYS>)."""
    found = _scan(hass)
    if not found:
        return None
    rooms = [eid for eid, k in found.items() if k == ROOM]
    used = sum(1 for eid in rooms if area_of(eid))
    out = {"rooms": len(rooms), "rooms_used": used, "rooms_unused": len(rooms) - used,
           "devices": sum(1 for k in found.values() if k == DEVICE),
           "lines": sum(1 for k in found.values() if k == LINE)}
    if active(hass):
        out.update({f"links_{k}": int(v) for k, v in links(hass)["counts"].items()})
    return out


def report_ok(sec: Any) -> bool:
    """Whether env.ripple holds only REPORT_KEYS, each a count."""
    return (isinstance(sec, dict) and bool(sec) and set(sec) <= set(REPORT_KEYS)
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in sec.values()))


@websocket_api.websocket_command({"type": "padspan_ha/ripple_links"})
@websocket_api.async_response
async def ws_ripple_links(hass: Any, connection: Any, msg: dict) -> None:
    """Ripple's links as the Atlas draws them: each pair of switches, where its two ends are on the map and the rooms
    its line crosses. Any logged-in user, as the Atlas; reads only (links())."""
    connection.send_result(msg["id"], links(hass))


WS_COMMANDS = (ws_ripple_links,)
