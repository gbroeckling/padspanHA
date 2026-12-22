# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The room-connection graph in a house: what it is derived from, kept up to date, and the owner's view of it
(room_graph.py is the pure part: the data, the derivation, the vote's levels, the house's test).

- **Gathered** (gather) from the stores that hold what is drawn and recorded: the rooms, their floors and heights and the
  map's walls (the model and fabric stores), Live Aboard's doors, doorways and stairs (house3d, read, never written),
  each robovac's passages from its map (the vacuum stores) and its tracks from room to room (the Beacon program's
  records), and a phone scan's passages (the maps store's scan.passages, where a scan has them).
- **Kept** in the model store (room_graph.KEY) by async_refresh: derived again and merged beside the owner's edits
  (room_graph.merge, which never changes his). While positioning_room_connections is on, watch() does it every
  REFRESH_S from the poll; with it off nothing is written unless the owner edits.
- **Websocket**: room_connections_get (any user: the stored links merged with what is derived now, the rooms and what
  the house's test said; writes nothing) and room_connections_set (an owner's edit, admin only under Enhanced security).
"""

from __future__ import annotations

import logging
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import room_graph as rg
from .const import DATA_MAPS, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error
from .ws_common import admin_if_enhanced_security

_LOGGER = logging.getLogger(__name__)

SETTING = "positioning_room_connections"
REFRESH_S = 600.0
FIRST_S = 120.0                      # after a start: before the radio model's first look (fabric_refresh.FIRST_S)
DATA_STATE = "room_connections"      # hass.data[DOMAIN]: {"from", "looked", "busy"}


def on(hass: HomeAssistant) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get(SETTING) is True


def stored(hass: HomeAssistant) -> dict[str, Any]:
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    return rg.clean((getattr(mdl, "data", None) or {}).get(rg.KEY))


def house(mdl: Any) -> rg.House:
    """The rooms, their floors' heights and room_meta as room_graph reads them."""
    elev = mdl.floor_base_elevations_m() or {}
    floors: dict[str, dict] = {}
    for f in mdl.floors() or ():
        if isinstance(f, dict) and f.get("id"):
            floors[str(f["id"])] = {"elev": elev.get(str(f["id"])), "h": f.get("floor_to_floor_m")}
    for fid, e in elev.items():
        floors.setdefault(str(fid), {"elev": e, "h": None})
    return rg.House(dict(mdl.room_geometry_m() or {}), floors, mdl.room_meta())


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


def _scan_passages(hass: HomeAssistant, mdl: Any) -> list[dict]:
    """A phone scan's passages (maps[*].scan.passages, picture fractions), in metres on its map's floor."""
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    out = []
    for m in (getattr(ms, "data", None) or {}).get("maps") or ():
        scan = m.get("scan") if isinstance(m, dict) else None
        for i, p in enumerate((scan or {}).get("passages") or () if isinstance(scan, dict) else ()):
            try:
                a = mdl.map_frac_to_metres(float(p["a"][0]), float(p["a"][1]), m["id"])
                b = mdl.map_frac_to_metres(float(p["b"][0]), float(p["b"][1]), m["id"])
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if a and b:
                out.append({"floor_id": str(m.get("floor_id") or ""), "a_m": list(a), "b_m": list(b),
                            "ref": f"{m['id']}:{i}", "confirm": p.get("confirm") is True})
    return out


async def _crossings(hass: HomeAssistant, rooms: dict) -> list[dict]:
    """The robovac's tracks from room to room (vacuum_findings.crossings), where the Beacon program kept any."""
    try:
        from . import robot_beacon_store as BS  # noqa: PLC0415
        from . import vacuum_findings as vf  # noqa: PLC0415
        records = await (await BS.store_for(hass)).async_records()
        return await hass.async_add_executor_job(lambda: vf.crossings(vf.tracks(records), rooms))
    except Exception:  # noqa: BLE001 - the rest of what is drawn
        _quiet_error("room_connections:crossings")
        return []


async def async_derive(hass: HomeAssistant) -> list[dict]:
    """Every link worked out of the house now (room_graph.derive), off the event loop."""
    dom = hass.data.get(DOMAIN, {})
    mdl = dom[DATA_MODEL]
    h = house(mdl)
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
    scans = _scan_passages(hass, mdl)
    crossings = await _crossings(hass, dict(mdl.room_geometry_m() or {}))
    return await hass.async_add_executor_job(lambda: rg.derive(h, barriers=barriers, openings=openings, pieces=pieces,
                                                               passages=passages, scan_passages=scans, crossings=crossings))


async def async_view(hass: HomeAssistant) -> tuple[dict[str, Any], bool]:
    """The stored links merged with what is derived now, and whether that differs from what is stored."""
    return rg.merge(stored(hass), await async_derive(hass))


async def async_save(hass: HomeAssistant, value: dict) -> None:
    mdl = hass.data.get(DOMAIN, {})[DATA_MODEL]
    mdl.data[rg.KEY] = value
    await mdl.store.async_save(mdl.data)


async def async_refresh(hass: HomeAssistant) -> bool:
    """Derived again and stored where that changed anything. Whether it did."""
    view, changed = await async_view(hass)
    if changed:
        await async_save(hass, view)
    return changed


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
    g = rg.Graph(view["links"])
    test = radio(hass).get("connections") if on(hass) else None
    return {"version": rg.VERSION, "links": view["links"], "changed": changed, "enabled": on(hass),
            "rooms": [{"name": n, "floor_id": f, "known": n in g.known} for n, f in sorted(rooms.items())],
            "kinds": list(rg.KINDS), "outside": rg.OUTSIDE,
            "test": ({k: test.get(k) for k in ("use", "why", "by", "moves", "before", "after", "changes_before", "changes_after")}
                     if isinstance(test, dict) else None),
            "in_use": bool(isinstance(test, dict) and test.get("use") and test.get("sig") == rg.signature(view["links"]))}


@websocket_api.websocket_command({"type": "padspan_ha/room_connections_get"})
@websocket_api.async_response
async def ws_room_connections_get(hass: HomeAssistant, connection, msg) -> None:
    """The house's room connections as they would be stored now; writes nothing."""
    view, changed = await async_view(hass)
    connection.send_result(msg["id"], _payload(hass, view, changed))


@websocket_api.websocket_command({
    "type": "padspan_ha/room_connections_set",
    vol.Required("do"): vol.In(("add", "set", "remove", "reset")),
    vol.Optional("id"): vol.All(str, vol.Length(max=16)),
    vol.Optional("a"): vol.All(str, vol.Length(max=120)),
    vol.Optional("b"): vol.All(str, vol.Length(max=120)),
    vol.Optional("kind"): vol.In(rg.KINDS),
    vol.Optional("enabled"): bool,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_room_connections_set(hass: HomeAssistant, connection, msg) -> None:
    """The owner's change to one link (room_graph.edit), on what would be stored now, then stored."""
    view, _changed = await async_view(hass)
    op = {k: msg[k] for k in ("do", "id", "a", "b", "kind", "enabled") if k in msg}
    new, err = rg.edit(view, op, _rooms(hass.data[DOMAIN][DATA_MODEL]))
    if err:
        connection.send_error(msg["id"], err, err.replace("_", " "))
        return
    await async_save(hass, new)
    try:
        from .telemetry import bump  # noqa: PLC0415
        bump(hass, f"room_connections:{msg['do']}" + (f"_{msg['kind']}" if msg["do"] == "add" and msg.get("kind") == "divider" else ""))
    except Exception:  # noqa: BLE001 - the report never stops an edit
        _quiet_error("room_connections:count")
    connection.send_result(msg["id"], _payload(hass, new, False))


WS_COMMANDS = (ws_room_connections_get, ws_room_connections_set)
