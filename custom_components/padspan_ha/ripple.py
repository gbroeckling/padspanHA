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
still to come"): async_links() says, for the Atlas, each pair of switches a
line runs between, once (a line each way between the same two switches, and a
switch in ZHA, Zigbee2MQTT and deCONZ at once, are one pair, by their Zigbee
addresses, zigbee_twins.device_copy), where each end is on the map (an entity
of that switch's device placed on the map; else a point inside the room of its
Home Assistant area, the entity's own area or else its device's, said as only
near; else nowhere, and the pair is listed as not drawn) and the rooms the
straight line between them crosses (room_graph.along, the rooms as live
positions name them). Home Assistant is read on the event loop, the geometry is
worked out in an executor, and the answer is kept until what it read changes.
It is a drawing and a list only: no room's motion, no presence and no setting
is read from it. Shown only while
Ripple is read (active), on an Atlas screen that ticks it in its ⋯ list
(views/live_aboard_show.js ripple_links) or, on the classic layout, with
Settings → Atlas → Ripple's radio links (ATLAS_SETTING); off by default both.

The opt-in usage report (telemetry.py env.ripple, report) carries counts only,
from any house with Ripple's sensors, on or off: how many rooms, switches and
lines there are and how many rooms are in an area or in none; while Ripple is
read, how many pairs of switches its lines make and how many of them can be
drawn, only near, not at all (an end not on the map), not on one floor or not
apart (both ends at one place).
"""

from __future__ import annotations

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
LINK_KEYS: tuple[str, ...] = ("pairs", "drawn", "near", "unplaced", "floors", "together")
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

def _copy(d: Any) -> tuple[str, int] | None:
    """(a device's Zigbee address, its copy's rank in zigbee_twins.RANK), or None: its ZHA, Zigbee2MQTT or deCONZ copy's
    (zigbee_twins.device_copy, never a bridge), else the address in Ripple's own device for a switch (its development
    mode), ranked last."""
    from .zigbee_twins import RANK, device_copy, zigbee_address  # noqa: PLC0415
    c = device_copy(d)
    if c and not c[2]:
        return c[0], RANK.get(c[1], 9)
    addr = next((zigbee_address(i[1]) for i in (getattr(d, "identifiers", None) or ())
                 if isinstance(i, tuple) and len(i) == 2 and i[0] == DOMAIN and zigbee_address(i[1])), None)
    return (addr, 9) if addr else None


def link_map(lines: list[tuple], devices: Any, entities_of: dict[str, list[str]], placed: dict[str, Any],
             geometry: dict[str, Any], areas: dict[str, Any], innermost: bool = False) -> dict[str, Any]:
    """The link overlay from what _read() read (pure, no Home Assistant object: it runs in an executor).

    lines        [(entity id, receiver's address or None, the line's device id, sender's address, Ripple's name for
                 the sender or "")]
    devices      Home Assistant's device entries (those that may be an end: _read keeps only them)
    entities_of  {device id: [its entity ids]}
    placed       {entity id: {x_m, y_m, floor_id}}: the devices placed on the map (ModelStore.light_positions_m)
    geometry     the drawn rooms (ModelStore.room_geometry_m); areas {entity id: its area's name, its own else its
                 device's (ws_occupancy._entity_area_name)}; innermost: a place's room as live positions name it
                 (positioning_innermost_room)

    {"links": [{entities, a, b, floor_id, rooms, drawn, why}], "counts": {LINK_KEYS}}. One link a pair of switches (a,
    the end with the lower address). An end: {name, how: "placed" | "room" (in its area's room: near only) | "none",
    x_m, y_m, floor_id, room}; "room" stands at a point inside the room's outline (plan_geom.inner_point: an L-shaped
    room's too), in no other room's outline while it has a part of its own (never a closet drawn inside it, nor on its
    edge), so House.at names it that room either way and the line starts in the room its end says. drawn: both ends
    on the map on one floor, apart, with the rooms the line crosses from a to b (room_graph.along); else why:
    "unplaced" (an end on no map), "floors" (its ends on two floors) or "together" (both ends at one place: two
    switches of one room, neither placed; rooms names that room)."""
    from . import room_graph as rg  # noqa: PLC0415
    from .const import DEFAULT_FLOOR_ID  # noqa: PLC0415
    from .plan_geom import inner_point  # noqa: PLC0415
    from .ws_occupancy import _match_room  # noqa: PLC0415
    from .zigbee_twins import _name, zigbee_address  # noqa: PLC0415

    house = rg.House(geometry or {}, None, None, innermost)
    rooms_lc = {str(r).strip().lower(): str(r) for r in house.polys}
    devs = [d for d in devices or () if not getattr(d, "disabled_by", None)]
    by_id = {str(d.id): d for d in devs}
    by_addr: dict[str, list[tuple[int, str, Any]]] = {}
    for d in devs:
        c = _copy(d)
        if c:
            by_addr.setdefault(c[0], []).append((c[1], str(d.id), d))
    for v in by_addr.values():
        v.sort(key=lambda t: t[:2])         # the copy zigbee_twins keeps first: its name is the one said
    inside: dict[str, tuple[float, float]] = {}
    ends_seen: dict[tuple, dict[str, Any]] = {}

    def end(cands: list[Any], fallback: str) -> dict[str, Any]:
        seen = (tuple(str(d.id) for d in cands), fallback)
        if seen not in ends_seen:
            ends_seen[seen] = _end(cands, fallback)
        return ends_seen[seen]

    def _end(cands: list[Any], fallback: str) -> dict[str, Any]:
        # Ripple's own name for a sender Home Assistant has no device for; never its address (Ripple names a device it
        # doesn't know by it), so PadSpan adds no Zigbee address to the answer (Enhanced security sends it to anyone as
        # it is). A device's own name is said as Home Assistant has it, even one still named by its address (a Zigbee2MQTT
        # device keeps its address as its friendly name until it is given another).
        name = _name(cands[0]) if cands else (fallback if fallback and not zigbee_address(fallback) else "Unnamed device")
        eids = [eid for d in cands for eid in sorted(entities_of.get(str(d.id), ()))]
        for eid in eids:
            p = placed.get(eid)
            x, y = (rg._num(p.get("x_m")), rg._num(p.get("y_m"))) if isinstance(p, dict) else (None, None)  # noqa: SLF001
            if x is not None and y is not None:
                fl = str(p.get("floor_id") or DEFAULT_FLOOR_ID)
                return {"name": name, "how": "placed", "x_m": round(x, 3), "y_m": round(y, 3), "floor_id": fl,
                        "room": house.at(fl, x, y)}
        for eid in eids:
            room = _match_room(areas.get(eid), rooms_lc)
            if room:
                if room not in inside:              # a point the room's own, never a closet's drawn inside it
                    fl = house.floor_of(room)
                    inside[room] = inner_point(house.polys[room][1],
                                               holes=[P for r, (f, P) in house.polys.items() if f == fl and r != room])
                x, y = inside[room]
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
        link = {"entities": sorted(p["entities"]), "a": a, "b": b, "floor_id": None, "rooms": [], "drawn": False, "why": None}
        counts["pairs"] += 1
        if "none" in (a["how"], b["how"]):
            link["why"] = "unplaced"
        elif a["floor_id"] != b["floor_id"]:
            link["why"] = "floors"
        elif (a["x_m"], a["y_m"]) == (b["x_m"], b["y_m"]):
            link.update(why="together", floor_id=a["floor_id"], rooms=[a["room"]] if a["room"] else [])
        else:
            link.update(drawn=True, floor_id=a["floor_id"],
                        rooms=rg.along(house, a["floor_id"], [a["x_m"], a["y_m"]], [b["x_m"], b["y_m"]]))
            counts["drawn"] += 1
            counts["near"] += "room" in (a["how"], b["how"])
        if link["why"]:
            counts[link["why"]] += 1
        out.append(link)
    return {"links": out, "counts": counts}


def _empty() -> dict[str, Any]:
    return {"links": [], "counts": dict.fromkeys(LINK_KEYS, 0)}


def _read(hass: Any) -> tuple:
    """What link_map reads, read here on the event loop, whose own Home Assistant's registries and states are: the lines,
    the devices that may be an end of one (by its address, or a line's own device), their entities, where those are
    placed, the rooms drawn, each of those entities' area and the innermost setting. Copies and Home Assistant's own
    entries (replaced, never changed, when they change), so link_map can run in an executor, and its answer is kept
    while all of these are equal (async_links)."""
    import copy  # noqa: PLC0415
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
    from .const import DATA_MODEL  # noqa: PLC0415
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    from .util import ha_devices  # noqa: PLC0415
    from .ws_occupancy import _entity_area_name  # noqa: PLC0415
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
    addrs = {x for ln in lines for x in (ln[1], ln[3]) if x}
    owns = {str(ln[2]) for ln in lines if ln[2]}
    devices = tuple(d for d in ha_devices(dr.async_get(hass)) if not getattr(d, "disabled_by", None)
                    and (str(d.id) in owns or (_copy(d) or ("",))[0] in addrs)) if lines else ()
    ids = {str(d.id) for d in devices}
    entities_of: dict[str, list[str]] = {}
    for e in ent_reg.entities.values():
        if e.device_id and not e.disabled_by and str(e.device_id) in ids:
            entities_of.setdefault(str(e.device_id), []).append(e.entity_id)
    eids = [eid for v in entities_of.values() for eid in v]
    mdl = (getattr(hass, "data", None) or {}).get(_PADSPAN, {}).get(DATA_MODEL)
    every = (mdl.light_positions_m() if mdl is not None else None) or {}
    placed = {eid: {k: every[eid].get(k) for k in ("x_m", "y_m", "floor_id")} for eid in eids if isinstance(every.get(eid), dict)}
    geometry = copy.deepcopy((mdl.room_geometry_m() if mdl is not None else None) or {}) if lines else {}
    areas = {eid: _entity_area_name(hass, eid) for eid in eids}
    return tuple(lines), devices, entities_of, placed, geometry, areas, innermost_on(hass)


_DATA_CACHE = "_ripple_links"      # hass.data[padspan_ha]: (what link_map read, its answer)


async def async_links(hass: Any) -> dict[str, Any]:
    """The link overlay for the Atlas (padspan_ha/ripple_links) and the usage report while Ripple is read (active);
    nothing otherwise. What it reads is read on the event loop (_read), the lines' rooms are worked out in an executor
    (link_map), and the answer is kept while what it read is the same: the Atlas asking every minute costs a look at the
    registries and a comparison. Reads only."""
    if not active(hass):
        return _empty()
    try:
        args = _read(hass)
        dom = (getattr(hass, "data", None) or {}).get(_PADSPAN)
        kept = dom.get(_DATA_CACHE) if isinstance(dom, dict) else None
        if kept and kept[0] == args:
            return kept[1]
        got = await hass.async_add_executor_job(link_map, *args)
        if isinstance(dom, dict):
            dom[_DATA_CACHE] = (args, got)
        return got
    except Exception:  # noqa: BLE001 — registries or the map not ready: nothing drawn this time
        _quiet_error("ripple:links")
        return _empty()


def kept_links(hass: Any) -> dict[str, Any] | None:
    """async_links' answer while what it read is still the same (read again here, on the loop: cheap), else None. Never
    works the links out itself: the usage report asks async_links first (telemetry.ensure_ripple)."""
    if not active(hass):
        return None
    try:
        kept = ((getattr(hass, "data", None) or {}).get(_PADSPAN) or {}).get(_DATA_CACHE)
        return kept[1] if kept and kept[0] == _read(hass) else None
    except Exception:  # noqa: BLE001 — registries not ready: no link counts this time
        _quiet_error("ripple:kept_links")
        return None


def report(hass: Any, area_of: Any) -> dict[str, int] | None:
    """env.ripple: counts only, only from a house with Ripple's sensors. area_of(entity id) -> its area or None.
    While Ripple is read, the link overlay's counts too (links_<LINK_KEYS>), as async_links worked them out for the house
    as it is now (kept_links; telemetry.ensure_ripple asks it first)."""
    found = _scan(hass)
    if not found:
        return None
    rooms = [eid for eid, k in found.items() if k == ROOM]
    used = sum(1 for eid in rooms if area_of(eid))
    out = {"rooms": len(rooms), "rooms_used": used, "rooms_unused": len(rooms) - used,
           "devices": sum(1 for k in found.values() if k == DEVICE),
           "lines": sum(1 for k in found.values() if k == LINE)}
    got = kept_links(hass)
    if got:
        out.update({f"links_{k}": int(v) for k, v in got["counts"].items()})
    return out


def report_ok(sec: Any) -> bool:
    """Whether env.ripple holds only REPORT_KEYS, each a count."""
    return (isinstance(sec, dict) and bool(sec) and set(sec) <= set(REPORT_KEYS)
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in sec.values()))


@websocket_api.websocket_command({"type": "padspan_ha/ripple_links"})
@websocket_api.async_response
async def ws_ripple_links(hass: Any, connection: Any, msg: dict) -> None:
    """Ripple's links as the Atlas draws them: each pair of switches, where its two ends are on the map and the rooms
    its line crosses. Any logged-in user, as the Atlas; reads only (async_links)."""
    connection.send_result(msg["id"], await async_links(hass))


WS_COMMANDS = (ws_ripple_links,)
