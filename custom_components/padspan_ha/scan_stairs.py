# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Stairs a room scan shows, offered as stairs for the 3D house (research "House mapping hard cases", build 8: "stairs
objects become stairs candidates the owner can confirm").

A RoomPlan scan names a staircase as one of its objects (category "stairs": a box, its footprint and its rise; the
research notes a developer's report that newer RoomPlan may leave them out, so a scan may have none). At the upload
(ws_maps.ws_maps_scan_create) each is kept on the scan's record (maps store, scan.stairs), in the scan picture's
fractions as its rooms are: [{n, outline (its footprint's four corners), rise_m, base_m, state}], state "open" (asked),
"kept" (with `kept`: the piece Keep wrote, for its Undo) or "not_stairs". Nothing is written to the house then.

The scan's Library row (views/scan_stairs.js) draws each over the scan and says where it would go. Keep, after a backup:
one stairs piece in the 3D house (Live Aboard's own representation, origin "import", as its scan import makes them:
ws_house3d_import.roomplan_piece, a straight flight running along the box's long side, its direction a first guess for
Turn to fix), placed by the scan's own placement. Which floor: stairs belong to the floor they leave going up (as
Live Aboard and ws_house3d_stairs keep them), so a flight standing on the scan's floor goes on that floor up to the next
one, and a flight whose top is at the scan's floor (its foot a rise below) on the floor below, up to the scan's.
Keep waits for the scan to be lined up (scan_lofts._lined_up, against the pose the upload left it in: stairs_pose), for Live Aboard to be on, and for PadSpan Pro or the
maps add-on (the 3D house's own rule for a scan's import); each is said, never guessed past. A flight already standing
there in the 3D house (STAIRS_SAME_M) is said, and not added twice. Undo takes the piece away while it is still as Keep
left it; Not stairs hides one, its Undo asks again. The usage report counts each in words only (SCAN_STAIRS_EVENTS).
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
import secrets
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import scan_lofts as SL
from .const import DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN, HOUSE3D_STORE_KEY, MAPS_STORE_KEY, NOT_LOADED_MESSAGE
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

STAIRS_MAX = 6              # flights kept on a scan's record (a plan's own stair finder keeps as many)
STAIRS_SAME_M = 0.6         # a stairs piece whose middle is this near is that flight already
# A flight's foot within this of a floor is on it. The scan's heights are a few centimetres out, and a stair's first
# riser is at most about 0.2 m (building codes: 7 3/4 in, IRC R311.7.5.1): a foot nearer than this is on the floor.
FOOT_TOL_M = 0.3
RISE_MIN_M = 0.3            # Live Aboard's least rise (house3d_store.STAIR_RISE_M): two risers; lower is a step, not stairs
_LOCK = "scan_stairs_lock"
Refused = SL.Refused


# ── At the upload ────────────────────────────────────────────────────────────────────────────────────────────────────
def scan_record(parsed: dict[str, Any], frame: dict[str, Any] | None) -> dict[str, Any]:
    """Pure. The scan's stairs for its record: {stairs: [...]} when it has any; {} otherwise (a DXF, which names no
    object, or a scan with none)."""
    if not frame or not isinstance(parsed.get("scan3d"), dict) or not frame.get("across_m") or not frame.get("down_m"):
        return {}
    out = []
    for o in parsed["scan3d"].get("objects") or []:
        if not isinstance(o, dict) or o.get("category") != "stairs" or len(o.get("points_m") or []) != 4:
            continue
        rise = float(o.get("height_m") or 0.0)
        if rise < RISE_MIN_M or len(out) >= STAIRS_MAX:
            continue
        out.append({"n": len(out) + 1, "outline": [SL._frac(frame, p) for p in o["points_m"]], "rise_m": round(rise, 2),  # noqa: SLF001
                    "base_m": round(float(o.get("base_m") or 0.0), 2), "state": "open"})
    return {"stairs": out} if out else {}


def _report(hass: HomeAssistant, words: list[str]) -> None:
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in words:
            bump(hass, "scan_stairs:" + w)
    except Exception:  # noqa: BLE001 — the report never stops a scan or a Keep
        _quiet_error("scan_stairs:report")


def count_import(hass: HomeAssistant, rec: dict[str, Any]) -> None:
    if rec.get("stairs"):
        _report(hass, ["found"])


# ── Where a flight goes ──────────────────────────────────────────────────────────────────────────────────────────────
def _stores(hass: HomeAssistant) -> tuple[Any, Any, Any]:
    dom = hass.data.get(DOMAIN, {})
    return dom.get(DATA_MAPS), dom.get(DATA_MODEL), dom.get(DATA_HOUSE3D)


def _flight(m: dict[str, Any], n: int) -> dict[str, Any]:
    st = next((x for x in m["scan"].get("stairs") or [] if isinstance(x, dict) and x.get("n") == n), None)
    if st is None:
        raise Refused("no_stairs", "Those stairs aren't in this scan.")
    return st


def _lined_up(m: dict[str, Any], t: Any) -> bool:
    """The lofts' own rule (scan_lofts._lined_up), against where the upload left this scan (scan.stairs_pose)."""
    sc = m["scan"]
    return SL._lined_up({**m, "scan": {**sc, "lofts_pose": sc.get("stairs_pose", sc.get("lofts_pose"))}}, t)  # noqa: SLF001


def _scan(ms: Any, map_id: str) -> dict[str, Any]:
    return SL._scan(ms, map_id)  # noqa: SLF001 — the room scan's record, or "That room scan isn't there any more."


def _allowed(hass: HomeAssistant) -> bool:
    """The 3D house's rule for a scan's import (ws_house3d.ws_house3d_edit): PadSpan Pro, or the maps add-on."""
    try:
        from .licence import hass_addon_allowed, hass_tier_at_least  # noqa: PLC0415
        return hass_tier_at_least(hass, "pro") or hass_addon_allowed(hass, "maps")
    except Exception:  # noqa: BLE001
        _quiet_error("scan_stairs:allowed")
        return False


def _floors_round(hass: HomeAssistant, floor_id: str) -> tuple[dict | None, dict | None, dict | None]:
    """(the floor below, this floor, the floor above) of the house's indoor floors, bottom-up (scan_history.floor_order)."""
    from .scan_history import floor_order  # noqa: PLC0415
    order = floor_order(hass)
    ids = [f["id"] for f in order]
    if floor_id not in ids:
        return None, None, None
    i = ids.index(floor_id)
    return order[i - 1] if i > 0 else None, order[i], order[i + 1] if i + 1 < len(order) else None


def _piece_of(corners: list, rise: float) -> dict[str, Any] | None:
    """A flight's footprint (four corners in the house's metres, as roomplan_import's scan3d gives them: the box's own
    width along the first side) as the 3D house's stairs piece, its floor not yet said."""
    from .ws_house3d_import import roomplan_piece  # noqa: PLC0415
    (a, b, c, _d) = corners
    cx, cy = sum(p[0] for p in corners) / 4, sum(p[1] for p in corners) / 4
    o = {"category": "stairs", "center_m": [cx, cy], "size_m": [math.dist(a, b), math.dist(b, c)], "height_m": rise,
         "angle_deg": math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))}
    return roomplan_piece(o, "fur_" + secrets.token_hex(4))


def _plan(hass: HomeAssistant, m: dict[str, Any], st: dict[str, Any]) -> dict[str, Any]:
    """What Keep would do with one flight: {floor_id, floor, to_floor, piece, already} or {why: not_lined_up | no_floor
    | off | not_allowed}."""
    _ms, mdl, house = _stores(hass)
    if not _lined_up(m, mdl.map_transform(m["id"])):
        return {"why": "not_lined_up"}
    floor_id = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
    below, here, above = _floors_round(hass, floor_id)
    rise, base = float(st["rise_m"]), float(st.get("base_m") or 0.0)
    if abs(base + rise) <= FOOT_TOL_M:                     # its top at this floor: the flight down from it
        on, to, z = below, here, 0.0
    else:                                                  # standing on this floor (or a step up off it)
        on, to, z = here, above, max(0.0, base) if abs(base) > FOOT_TOL_M else 0.0
    if on is None:
        return {"why": "no_floor"}
    corners = SL._world(mdl, m["id"], st["outline"])  # noqa: SLF001
    piece = _piece_of(corners, rise)
    if piece is None:
        return {"why": "no_floor"}
    piece.update(floor_id=on["id"], z_m=round(z, 3))
    piece["recipe"]["params"]["to_floor"] = to["id"] if to else None
    if piece["recipe"]["params"]["to_floor"] is None:
        piece["recipe"]["params"].pop("to_floor")
    h3 = getattr(house, "data", None) or {}
    already = next((pid for pid, p in (h3.get("pieces") or {}).items() if isinstance(p, dict) and (p.get("recipe") or {}).get("kind") == "stairs"
                    and str(p.get("floor_id")) == on["id"] and math.dist((float(p.get("x_m") or 0), float(p.get("y_m") or 0)), (piece["x_m"], piece["y_m"])) <= STAIRS_SAME_M), None)
    out = {"floor_id": on["id"], "floor": on["name"], "to_floor": to["name"] if to else None, "piece": piece, "already": bool(already)}
    from .house3d_store import enabled  # noqa: PLC0415
    if not enabled(hass):
        out["why"] = "off"
    elif not _allowed(hass):
        out["why"] = "not_allowed"
    return out


async def _house(hass: HomeAssistant) -> Any:
    from . import house3d_store as H  # noqa: PLC0415
    return await H.async_get_store(hass)


async def preview(hass: HomeAssistant, map_id: str) -> dict[str, Any]:
    """The card's facts for a scan's stairs, from the house as it is now: {ok, lined_up, stairs [{n, state, floor,
    to_floor, already, why, rise_m}]}."""
    ms, mdl, _h = _stores(hass)
    if ms is None or mdl is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    m = _scan(ms, map_id)
    try:
        await _house(hass)
    except Exception:  # noqa: BLE001 — the 3D house unread: nothing is said to be there already
        _quiet_error("scan_stairs:preview_house")
    out = []
    for st in m["scan"].get("stairs") or []:
        if not isinstance(st, dict):
            continue
        row: dict[str, Any] = {"n": st.get("n"), "state": st.get("state") or "open", "rise_m": st.get("rise_m")}
        if row["state"] == "open":
            p = _plan(hass, m, st)
            row.update({k: p[k] for k in ("why", "floor", "to_floor", "already") if k in p})
        elif row["state"] == "kept":
            row.update({k: (st.get("kept") or {}).get(k) for k in ("floor", "to_floor")})
        out.append(row)
    return {"ok": True, "lined_up": _lined_up(m, mdl.map_transform(map_id)), "stairs": out}


# ── Keep, Not stairs, Undo ───────────────────────────────────────────────────────────────────────────────────────────
def _lock(hass: HomeAssistant) -> asyncio.Lock:
    dom = hass.data.setdefault(DOMAIN, {})
    if not isinstance(dom.get(_LOCK), asyncio.Lock):
        dom[_LOCK] = asyncio.Lock()
    return dom[_LOCK]


_WHY = {"not_lined_up": "Line the scan up with its plan first, so the stairs land where they are in the house.",
        "no_floor": "No floor of the house is where these stairs lead.",
        "off": "Live Aboard is off: turn it on in Settings, Features to keep stairs in the 3D house.",
        "not_allowed": "Keeping a scan's stairs in the 3D house needs PadSpan Pro or Advanced map creation."}


async def keep(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Keep one flight as stairs in the 3D house (the module's words): {ok, floor, to_floor, backup_id}."""
    from . import house3d_store as H  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, _h = _stores(hass)
    if ms is None or mdl is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    m = _scan(ms, map_id)
    st = _flight(m, n)
    if (st.get("state") or "open") != "open":
        raise Refused("decided", "These stairs were already kept or set aside: Undo it first.")
    house = await _house(hass)
    p = _plan(hass, m, st)
    if p.get("why"):
        _report(hass, ["refused_" + p["why"]])
        raise Refused(p["why"], _WHY[p["why"]])
    if p["already"]:
        _report(hass, ["refused_already"])
        raise Refused("already", "These stairs are already in the 3D house.")
    backup_id = await _auto_backup(hass, f"Before keeping stairs from the room scan '{m.get('name') or ''}'", [HOUSE3D_STORE_KEY, MAPS_STORE_KEY])
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    piece = p["piece"]
    try:
        async with house.lock:
            ok = await house.async_write(H.apply_edit(house.data, {"pieces": {piece["id"]: piece}}))
        if not ok:
            raise RuntimeError("the 3D house's file was not written")
        written = copy.deepcopy(house.data["pieces"][piece["id"]])
        st["state"], st["kept"] = "kept", {"piece_id": piece["id"], "piece": written, "floor": p["floor"], "to_floor": p["to_floor"], "backup_id": backup_id}
        await ms.store.async_save(ms.data)
    except Exception:
        _LOGGER.exception("PadSpan: keeping stairs from a room scan failed; putting back what it wrote")
        await _take_away(hass, {"piece_id": piece["id"]}, force=True)
        st.pop("kept", None)
        st["state"] = "open"
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The stairs couldn't be kept, so what was written was put back.") from None
    _report(hass, ["kept"])
    return {"ok": True, "floor": p["floor"], "to_floor": p["to_floor"], "backup_id": backup_id}


async def _take_away(hass: HomeAssistant, kept: dict[str, Any], force: bool = False) -> tuple[int, int]:
    """The piece Keep wrote taken away, while it is still as Keep left it (`force`: whatever it is). (done, left)."""
    from . import house3d_store as H  # noqa: PLC0415
    house = await _house(hass)
    pid = kept.get("piece_id")
    now = (house.data.get("pieces") or {}).get(pid) if pid else None
    if now is None:
        return 0, 0
    same = force or all(now.get(k) == (kept.get("piece") or {}).get(k) for k in ("floor_id", "x_m", "y_m", "rotation", "recipe"))
    if not same:
        return 0, 1
    async with house.lock:
        try:
            ok = await house.async_write(H.apply_edit(house.data, {"pieces": {pid: None}}))
        except H.EditError:
            _quiet_error("scan_stairs:take_away")
            ok = False
    return (1, 0) if ok else (0, 1)


async def not_stairs(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Set one flight aside: nothing in the house changes, the card stops asking."""
    ms = _stores(hass)[0]
    if ms is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    st = _flight(_scan(ms, map_id), n)
    if (st.get("state") or "open") != "open":
        raise Refused("decided", "These stairs were already kept or set aside: Undo it first.")
    st["state"] = "not_stairs"
    await ms.store.async_save(ms.data)
    _report(hass, ["not_stairs"])
    return {"ok": True}


async def undo(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Undo a Keep (its piece taken away while still as it was left, after a backup) or a Not stairs: {ok, put_back,
    left_as_is}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms = _stores(hass)[0]
    if ms is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    m = _scan(ms, map_id)
    st = _flight(m, n)
    state = st.get("state") or "open"
    if state == "open":
        raise Refused("nothing", "There is nothing to undo for these stairs.")
    done = left = 0
    if state == "kept":
        backup_id = await _auto_backup(hass, f"Before undoing stairs kept from the room scan '{m.get('name') or ''}'", [HOUSE3D_STORE_KEY, MAPS_STORE_KEY])
        if not backup_id:
            raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
        done, left = await _take_away(hass, st.get("kept") or {})
        _report(hass, ["undone"])
    st.pop("kept", None)
    st["state"] = "open"
    await ms.store.async_save(ms.data)
    return {"ok": True, "put_back": done, "left_as_is": left}


# ══ Websocket ══════════════════════════════════════════════════════════════════
_N = vol.All(int, vol.Range(min=1, max=STAIRS_MAX))


async def _answer(connection, msg, work) -> None:
    try:
        res = await work()
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/scan_stairs_preview", vol.Required("map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_stairs_preview(hass: HomeAssistant, connection, msg) -> None:
    """The stairs a room scan shows and where Keep would put each in the 3D house, or why not."""
    async def work() -> dict[str, Any]:
        return await preview(hass, msg["map_id"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_stairs_keep", vol.Required("map_id"): str, vol.Required("stairs"): _N})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_stairs_keep(hass: HomeAssistant, connection, msg) -> None:
    """Keep stairs a room scan shows as a stairs piece of the 3D house, after a backup."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await keep(hass, msg["map_id"], msg["stairs"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_stairs_not", vol.Required("map_id"): str, vol.Required("stairs"): _N})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_stairs_not(hass: HomeAssistant, connection, msg) -> None:
    """Set stairs a room scan suggested aside (Not stairs): nothing in the house changes."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await not_stairs(hass, msg["map_id"], msg["stairs"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_stairs_undo", vol.Required("map_id"): str, vol.Required("stairs"): _N})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_stairs_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo a Keep of a scan's stairs (the piece taken away while still as it was left) or its Not stairs."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await undo(hass, msg["map_id"], msg["stairs"])
    await _answer(connection, msg, work)


WS_COMMANDS = (ws_scan_stairs_preview, ws_scan_stairs_keep, ws_scan_stairs_not, ws_scan_stairs_undo)
