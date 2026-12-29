# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The room-connection graph in a house: what it is derived from, kept up to date, and the owner's view of it
(room_graph.py is the pure part: the data, the derivation, the vote's levels, the house's test).

- **Gathered** (gather) from the stores that hold what is drawn and recorded: the rooms, their floors and heights and the
  map's walls (the model and fabric stores), Live Aboard's doors, doorways and stairs (house3d, read, never written),
  each robovac's passages from its map (the vacuum stores) and, while positioning_room_connections is on, its tracks
  from room to room (the Beacon program's clean records, read again only when that store has changed), and a phone
  scan's passages (scan_history.places_now: one a passage of each place, its scans fused, where a scan has them).
- **Kept** in the model store (room_graph.KEY) by async_refresh: derived again and merged beside the owner's edits
  (room_graph.merge, which never changes his). While positioning_room_connections is on, watch() does it every
  REFRESH_S from the poll; with it off nothing is written unless the owner edits. A value stored by a newer PadSpan
  (room_graph.newer) is shown and never written over.
- **Websocket**: room_connections_get (any user: the stored links merged with what is derived now, the rooms and what
  the house's test said; writes nothing) and room_connections_set (an owner's edit, admin only under Enhanced security).
- **Closed doors** (closed_doors_are_walls, with positioning_room_connections on): each door link's sensor from the map's
  walls and Live Aboard's doors (door_sensors), and the ones the walls' confirmed readings say have been shut for the
  owner's delay (closed_doors), for the room vote (room_graph.closed_doors).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import room_graph as rg
from .const import DATA_HOUSE3D, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error
from .ws_common import admin_if_enhanced_security

_LOGGER = logging.getLogger(__name__)

SETTING = "positioning_room_connections"
REFRESH_S = 600.0
FIRST_S = 120.0                      # after a start: before the radio model's first look (fabric_refresh.FIRST_S)
DATA_STATE = "room_connections"      # hass.data[DOMAIN]: {"from", "looked", "busy"}
# Closed doors are walls (room_graph.closed_doors), off by default: a door read shut this long is a wall.
CLOSED_SETTING = "closed_doors_are_walls"
CLOSED_DELAY_S, CLOSED_DELAY_MIN_S, CLOSED_DELAY_MAX_S = 60.0, 10.0, 600.0


def on(hass: HomeAssistant) -> bool:
    """positioning_room_connections: the one place it is read (the vote, the house's test, the card)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get(SETTING) is True


def _raw(hass: HomeAssistant) -> Any:
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    return (getattr(mdl, "data", None) or {}).get(rg.KEY)


def stored(hass: HomeAssistant) -> dict[str, Any]:
    return rg.clean(_raw(hass))


def usable(hass: HomeAssistant) -> tuple[list[dict], str] | None:
    """The stored links the room vote reads, and their signature: while the setting is on and the house's own test
    (fabric_refresh.py) found these very links better, the ones that test could judge (room_graph.judged: without the
    robovac's own where its spots decided); else None."""
    if not on(hass):
        return None
    from .fabric_refresh import radio  # noqa: PLC0415
    links = stored(hass)["links"]
    test = radio(hass).get("connections") or {}
    sig = rg.signature(links)
    return (rg.judged(links, test.get("by")), sig) if test.get("use") is True and test.get("sig") == sig else None


def usable_key(hass: HomeAssistant) -> tuple[Any, tuple]:
    """What usable() answers from: the stored value itself (compared by identity) and the setting and the house's test's
    answer. Most changes store a new value, but a room renamed or deleted edits the links in place (room_graph.rename,
    drop_room) and the identity stays: a caller keeping usable()'s answer by this key reads it again at least once a
    poll (the coordinator's _links_now)."""
    from .fabric_refresh import radio  # noqa: PLC0415
    test = radio(hass).get("connections") or {}
    return _raw(hass), (on(hass), test.get("use"), test.get("sig"), test.get("by"))


def closed_on(hass: HomeAssistant) -> bool:
    """closed_doors_are_walls, which acts only while positioning_room_connections is on too."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return on(hass) and (getattr(st, "data", None) or {}).get(CLOSED_SETTING) is True


def closed_delay_s(settings: Any) -> float:
    """closed_doors_delay_s: how long a door reads shut before it is a wall, CLOSED_DELAY_S unless set."""
    v = (settings or {}).get("closed_doors_delay_s")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
        return max(CLOSED_DELAY_MIN_S, min(CLOSED_DELAY_MAX_S, float(v)))
    return CLOSED_DELAY_S


def door_sensors(hass: HomeAssistant, links: list[dict]) -> dict[str, tuple[str, bool]]:
    """room_graph.door_sensors with the map's walls and, where Live Aboard's file is loaded, its doors."""
    dom = hass.data.get(DOMAIN, {})
    mdl = dom.get(DATA_MODEL)
    barriers = list(mdl.rf_barriers_m() or []) if hasattr(mdl, "rf_barriers_m") else []
    h3 = getattr(dom.get(DATA_HOUSE3D), "data", None) or {}
    return rg.door_sensors(links, barriers, h3.get("openings") if isinstance(h3, dict) else None)


def closed_doors(hass: HomeAssistant, sensors: dict[str, tuple[str, bool]], confirmed: Any,
                 now: float | None = None) -> dict[str, float]:
    """room_graph.closed_doors on the readings the map's walls take (confirmed: the coordinator's door_confirmed), with
    the owner's delay, never shorter than the Room Change Delay: a door shut just after a person went through is no wall
    before the vote could have moved them."""
    from .presence_rules import room_change_delay_s  # noqa: PLC0415
    data = getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    delay = max(closed_delay_s(data), room_change_delay_s(data))
    return rg.closed_doors(sensors, confirmed, time.time() if now is None else now, delay)


def house(mdl: Any, innermost: bool) -> rg.House:
    """The rooms, their floors' heights and room_meta as room_graph reads them; a place's room as live positions name
    it (innermost: positioning_innermost_room), as the robovac's crossings are."""
    elev = mdl.floor_base_elevations_m() or {}
    floors: dict[str, dict] = {}
    for f in mdl.floors() or ():
        if isinstance(f, dict) and f.get("id"):
            floors[str(f["id"])] = {"elev": elev.get(str(f["id"])), "h": f.get("floor_to_floor_m")}
    for fid, e in elev.items():
        floors.setdefault(str(fid), {"elev": e, "h": None})
    return rg.House(dict(mdl.room_geometry_m() or {}), floors, mdl.room_meta(), innermost)


def _passages(hass: HomeAssistant) -> list[tuple[str, list]]:
    """Each robovac's passages from its latest map, on that map's floor."""
    from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
    from .robot_furnish import _store, link_sig  # noqa: PLC0415
    out: list[tuple[str, list]] = []
    for vs in loaded(hass) or [s for s in (_store(hass),) if s is not None]:
        lk = (getattr(vs, "data", None) or {}).get("link") or {}
        fl = str(lk.get("floor_id") or "")
        hist = ((vs.data.get("furnish") or {}).get(fl)) if isinstance(lk, dict) else None
        if isinstance(hist, dict) and hist.get("link") == link_sig(lk):
            out += [(fl, seg) for seg in (hist.get("underlay") or {}).get("passages") or ()]
    return out


async def _crossings(hass: HomeAssistant, rooms: dict) -> list[dict]:
    """The robovac's tracks from room to room (vacuum_findings.crossings, its rooms named as live positions name them:
    positioning_innermost_room's), where the Beacon program kept any: its clean records alone, read again only when
    that store (its rev), the rooms or that choice changed."""
    try:
        from . import robot_beacon_store as BS  # noqa: PLC0415
        from . import vacuum_findings as vf  # noqa: PLC0415
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        store = await BS.store_for(hass)
        inner = innermost_on(hass)
        key = (id(store), (store.data or {}).get("rev"), rg.link_id(json.dumps(rooms, sort_keys=True, default=str)), inner)
        st = hass.data.setdefault(DOMAIN, {}).setdefault(DATA_STATE, {"from": time.monotonic()})
        if (st.get("crossings") or (None,))[0] != key:
            records = await store.async_records(("outing",))
            st["crossings"] = (key, await hass.async_add_executor_job(
                lambda: vf.crossings(vf.tracks(records), rooms, inner)))
        return list(st["crossings"][1])
    except Exception:  # noqa: BLE001 - the rest of what is drawn
        _quiet_error("room_connections:crossings")
        return []


async def async_derive(hass: HomeAssistant) -> list[dict]:
    """Every link worked out of the house now (room_graph.derive), off the event loop; the robovac's tracks only while
    the setting is on (nothing reads them otherwise, and the Beacon program's records can be large)."""
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    mdl = dom[DATA_MODEL]
    h = house(mdl, innermost_on(hass))
    barriers = list(mdl.rf_barriers_m() or [])
    openings: dict = {}
    pieces: dict = {}
    try:
        from .house3d_store import async_get_store  # noqa: PLC0415
        data = (await async_get_store(hass)).data or {}
        openings, pieces = dict(data.get("openings") or {}), dict(data.get("pieces") or {})
    except Exception:  # noqa: BLE001 - no 3D file, or it cannot be read: the rest
        _quiet_error("room_connections:house3d")
    try:
        passages = _passages(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("room_connections:passages")
        passages = []
    from .ws_maps import scan_passages_m  # noqa: PLC0415
    try:
        from .scan_history import places_now  # noqa: PLC0415
        scans = scan_passages_m(await places_now(hass))     # one link a passage of a place (its scans fused)
    except Exception:  # noqa: BLE001 - the rest of what is drawn
        _quiet_error("room_connections:scans")
        scans = []
    crossings = await _crossings(hass, dict(mdl.room_geometry_m() or {})) if on(hass) else []
    return await hass.async_add_executor_job(lambda: rg.derive(h, barriers=barriers, openings=openings, pieces=pieces,
                                                               passages=passages, scan_passages=scans, crossings=crossings))


async def async_view(hass: HomeAssistant, derived: list[dict] | None = None) -> tuple[dict[str, Any], bool]:
    """The stored links merged with what is derived now, and whether that differs from what is stored. Derived first,
    then the store read with no wait between that and the caller's save: an edit made meanwhile is never saved over."""
    if derived is None:
        derived = await async_derive(hass)
    return rg.merge(stored(hass), derived)


async def async_save(hass: HomeAssistant, value: dict) -> None:
    mdl = hass.data.get(DOMAIN, {})[DATA_MODEL]
    mdl.data[rg.KEY] = value
    await mdl.store.async_save(mdl.data)


async def async_refresh(hass: HomeAssistant) -> bool:
    """Derived again and stored where that changed anything (never over a newer PadSpan's value). Whether it did."""
    view, changed = await async_view(hass)
    if changed and not rg.newer(_raw(hass)):
        await async_save(hass, view)
        return True
    return False


def watch(coord: Any) -> None:
    """From the coordinator after each poll, while positioning_room_connections is on: derived again every REFRESH_S.
    Cheap, and never raises into it."""
    try:
        hass = coord.hass
        if not on(hass):
            return
        dom = hass.data.setdefault(DOMAIN, {})
        now = time.monotonic()
        st = dom.setdefault(DATA_STATE, {"from": now})
        if st.get("busy") or now - st["from"] < FIRST_S or now - st.get("looked", -REFRESH_S) < REFRESH_S:
            return
        st["looked"], st["busy"] = now, True
        hass.async_create_background_task(_run(hass, st), "padspan_ha room connections")
    except Exception:  # noqa: BLE001 - positions go on with the links they have
        _quiet_error("room_connections:watch")


async def _run(hass: HomeAssistant, st: dict) -> None:
    try:
        await async_refresh(hass)
    except Exception as err:  # noqa: BLE001 - as watch()
        _quiet_error("room_connections:refresh")
        _LOGGER.debug("Room connections: %s", err)
    finally:
        st["busy"] = False


def _rooms(mdl: Any) -> dict[str, str]:
    return {str(n): str((g or {}).get("floor_id") or "") for n, g in (mdl.room_geometry_m() or {}).items() if isinstance(g, dict)}


def _payload(hass: HomeAssistant, view: dict, changed: bool) -> dict[str, Any]:
    from .fabric_refresh import radio  # noqa: PLC0415
    mdl = hass.data.get(DOMAIN, {})[DATA_MODEL]
    rooms = _rooms(mdl)
    g = rg.Graph(view["links"], geometry=dict(mdl.room_geometry_m() or {}))
    test = radio(hass).get("connections") if on(hass) else None
    return {"version": rg.VERSION, "links": view["links"], "changed": changed, "enabled": on(hass),
            "rooms": [{"name": n, "floor_id": f, "known": n in g.known} for n, f in sorted(rooms.items())],
            "kinds": list(rg.KINDS), "outside": rg.OUTSIDE,
            "test": ({k: test.get(k) for k in ("use", "why", "by", "moves", "before", "after", "changes_before", "changes_after")}
                     if isinstance(test, dict) else None),
            "in_use": usable(hass) is not None}


@websocket_api.websocket_command({"type": "padspan_ha/room_connections_get"})
@websocket_api.async_response
async def ws_room_connections_get(hass: HomeAssistant, connection, msg) -> None:
    """The house's room connections as they would be stored now; writes nothing."""
    view, changed = await async_view(hass)
    connection.send_result(msg["id"], _payload(hass, view, changed))


@websocket_api.websocket_command({
    "type": "padspan_ha/room_connections_set",
    vol.Required("do"): vol.In(("add", "set", "remove", "reset")),
    vol.Optional("link"): vol.All(str, vol.Length(max=16)),       # a link's id ("id" is Home Assistant's own)
    vol.Optional("a"): vol.All(str, vol.Length(max=120)),
    vol.Optional("b"): vol.All(str, vol.Length(max=120)),
    vol.Optional("kind"): vol.In(rg.KINDS),
    vol.Optional("enabled"): bool,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_room_connections_set(hass: HomeAssistant, connection, msg) -> None:
    """A change to one room connection: one added, turned on or off, given another kind, removed or handed back to
    what is worked out (merged with it again at once); stored at once. A newer PadSpan's value is not changed here."""
    derived = await async_derive(hass)
    if rg.newer(_raw(hass)):
        connection.send_error(msg["id"], "newer", "stored by a newer PadSpan")
        return
    view, _changed = await async_view(hass, derived)
    op = {k: msg[k] for k in ("do", "a", "b", "kind", "enabled") if k in msg}
    if "link" in msg:
        op["id"] = msg["link"]
    mdl = hass.data[DOMAIN][DATA_MODEL]
    new, err = rg.edit(view, op, _rooms(mdl), mdl.floor_base_elevations_m() or {})
    if err:
        connection.send_error(msg["id"], err, err.replace("_", " "))
        return
    new, _changed = rg.merge(new, derived)
    await async_save(hass, new)
    try:
        from .telemetry import bump  # noqa: PLC0415
        bump(hass, f"room_connections:{msg['do']}" + (f"_{msg['kind']}" if msg["do"] == "add" and msg.get("kind") == "divider" else ""))
    except Exception:  # noqa: BLE001 - the report never stops an edit
        _quiet_error("room_connections:count")
    connection.send_result(msg["id"], _payload(hass, new, False))


WS_COMMANDS = (ws_room_connections_get, ws_room_connections_set)
