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
Live Aboard and ws_house3d_stairs keep them), found from the flight's own heights against the floors' (_where): a flight
standing on the scan's floor goes on that floor up to the next one, a flight whose top is at the scan's floor on the
floor below, up to the scan's, and a flight whose foot is on a landing (the upper flight of a dog-leg, stairs from a
split level's landing) on the floor under that landing, its foot that far up (landing_m, said on the card).
Keep waits for the scan to be lined up (scan_lofts._lined_up, against the pose the upload left it in: stairs_pose), for Live Aboard to be on, and for PadSpan Pro or the
maps add-on (the 3D house's own rule for a scan's import); each is said, never guessed past. A flight already standing
there in the 3D house (STAIRS_SAME_M) is said, and not added twice. Undo takes the piece away while it is still as Keep
left it; Not stairs hides one, its Undo asks again. One flight a place (2026-12-27): where two scans of one place show the
same flight (two files of one capture, or two captures of one stairwell: scan_history.answers_now), one card offers it
(the one answered, else the newest scan's), its Keep laying the flight every scan of it saw, fused; the other card says
which scan offers it. Each answer is saved with the scan's record; a save that fails puts
the flight's entry back as it was, so memory never says what the file doesn't (review 2026-12-21: SafeStore answers a
failed save with False, unread before). The usage report counts each in words only (SCAN_STAIRS_EVENTS).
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
from .const import DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN, HOUSE3D_STORE_KEY, MAPS_STORE_KEY
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

STAIRS_MAX = 6              # flights kept on a scan's record (a plan's own stair finder keeps as many)
STAIRS_SAME_M = 0.6         # a stairs piece whose middle is this near is that flight already
# A flight's foot within this of a floor the scan measured is on it. The scan's heights are a few centimetres out, and a
# stair's first riser is at most about 0.2 m (building codes: 7 3/4 in, IRC R311.7.5.1): a foot nearer than this is on
# the floor; higher, it is on a landing (two risers and more, as RISE_MIN_M).
FOOT_TOL_M = 0.3
# A floor whose height only the house says (its base, often the default 2.8 m a storey) is that within the band in which
# a scan's storeys and the house's floors are taken to agree (scan_history.FLOOR_HEIGHT_TOL_M, 0.6 m): a landing lower
# than that over such a floor can't be told from the floor, and the flight is said to start on it (_heights).
UP_M = 0.05                 # a floor is above another when this much higher (Live Aboard's own: stairReach)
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


def _measured(hass: HomeAssistant, m: dict[str, Any], floor_id: str) -> dict[str, float]:
    """A scan of several storeys: each other storey's height over the one drawn, as the scan itself measured it, by the
    floor of the house it goes on (scan_history.other_storeys, storey_floors' rule, from the floor the scan is on now):
    {floor id: metres}. {} for a scan of one storey, or one whose storeys are each on their own zero (no height said). The records'
    store is loaded first (_records)."""
    from . import scan_history as SH  # noqa: PLC0415
    rec = SH.record_of(hass, m["id"])                  # the scan's own record, in force (scan_history.in_force)
    rec = rec if rec is not None and isinstance(rec.get("level"), dict) else None
    me = rec["level"].get("elevation_m") if rec else None
    if not isinstance(me, (int, float)):
        return {}
    others = SH.other_storeys(hass, {"levels": rec.get("levels") or [], "level": rec["level"].get("id")}, floor_id)
    return {o["floor_id"]: float(o["elevation_m"]) - float(me) for o in others
            if o.get("floor_id") and isinstance(o.get("elevation_m"), (int, float))}


def _heights(hass: HomeAssistant, m: dict[str, Any], floor_id: str) -> list[tuple[dict, float, float]]:
    """The house's indoor floors bottom-up (scan_history.floor_order), each (floor, its height over the scan's floor, how
    near a foot must be to stand on it): the scan's own floor at 0, and the floors its other storeys go on at the
    heights the scan measured, within FOOT_TOL_M; any other at its base's height over the scan's floor's, within
    scan_history.FLOOR_HEIGHT_TOL_M. [] where the scan's floor is none of the house's indoor floors."""
    from . import scan_history as SH  # noqa: PLC0415
    order = SH.floor_order(hass)
    here = next((f for f in order if f["id"] == floor_id), None)
    if here is None:
        return []
    seen = _measured(hass, m, floor_id)
    return [(f, 0.0, FOOT_TOL_M) if f["id"] == floor_id else (f, seen[f["id"]], FOOT_TOL_M) if f["id"] in seen
            else (f, f["base_m"] - here["base_m"], SH.FLOOR_HEIGHT_TOL_M) for f in order]


def _where(floors: list[tuple[dict, float, float]], base: float, rise: float, floor_id: str) -> tuple[dict | None, dict | None, float]:
    """Pure. Where a flight goes, from its foot (`base`) and `rise` over the scan's floor and the floors' heights
    (_heights): (the floor it leaves, the floor it goes up to, its foot's height over the floor it leaves).
    It leaves the floor whose storey holds its middle: the highest floor at or under it (the scan's own first where
    floors share a height). A flight's middle is half its rise from either floor it can touch, so a floor's height may be
    that far out (a house whose floors are the default 2.8 m apart, a storey 2.5 or 3.1 m in truth) and it is still in
    the right storey. (Review 2026-12-21: read by whether its top or its foot was at the scan's floor, a dog-leg down from
    the scan's floor had its upper flight set on the floor below at floor level, not on its landing, and its lower flight,
    which reaches only the landing, set on the scan's own floor, up to the floor above that.) It goes up to the next
    floor above (by the house's heights, as Live Aboard draws it: a flight topping out on a landing still leads there).
    Its foot is on the floor within that floor's tolerance; higher, on a landing that far up; lower (a height out), on it."""
    mid = base + rise / 2
    under = [x for x in floors if x[1] <= mid]
    if not under:
        return None, None, 0.0
    top = max(x[1] for x in under)
    same = [x for x in under if abs(x[1] - top) < 1e-6]
    on, d, tol = next((x for x in same if x[0]["id"] == floor_id), same[0])
    to = next((f for f, _d, _t in floors if f["base_m"] > on["base_m"] + UP_M), None)     # bottom-up: the nearest above
    z = base - d
    return on, to, round(z, 3) if z > tol else 0.0


def _piece_of(corners: list, rise: float) -> dict[str, Any] | None:
    """A flight's footprint (four corners in the house's metres, as roomplan_import's scan3d gives them: the box's own
    width along the first side) as the 3D house's stairs piece, its floor not yet said."""
    from .ws_house3d_import import roomplan_piece  # noqa: PLC0415
    (a, b, c, _d) = corners
    cx, cy = sum(p[0] for p in corners) / 4, sum(p[1] for p in corners) / 4
    o = {"category": "stairs", "center_m": [cx, cy], "size_m": [math.dist(a, b), math.dist(b, c)], "height_m": rise,
         "angle_deg": math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))}
    return roomplan_piece(o, "fur_" + secrets.token_hex(4))


def _plan(hass: HomeAssistant, m: dict[str, Any], st: dict[str, Any], fused: dict[str, Any] | None = None) -> dict[str, Any]:
    """What Keep would do with one flight: {floor_id, floor, to_floor, piece, already, landing_m (its foot's height over
    the floor it leaves, where it starts from a landing)} or {why: not_lined_up | no_floor | off | not_allowed}. `fused`:
    the place's flight it is (scan_history.answers_now: every scan of the place that saw it, fused, where the place
    stands), whose footprint, rise and foot are kept in place of this scan's own (2026-12-27: two scans of a stairwell
    make one better flight)."""
    _ms, mdl, house = _stores(hass)
    if not _lined_up(m, mdl.map_transform(m["id"])):
        return {"why": "not_lined_up"}
    floor_id = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
    usable = fused is not None and len(fused.get("poly") or []) == 4 and isinstance(fused.get("h"), (int, float)) and fused["h"] >= RISE_MIN_M
    rise = float(fused["h"]) if usable else float(st["rise_m"])
    base = float(fused.get("b") or 0.0) if usable else float(st.get("base_m") or 0.0)
    on, to, z = _where(_heights(hass, m, floor_id), base, rise, floor_id)
    if on is None:
        return {"why": "no_floor"}
    corners = [list(p) for p in fused["poly"]] if usable else SL._world(mdl, m["id"], st["outline"])  # noqa: SLF001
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
    out = {"floor_id": on["id"], "floor": on["name"], "to_floor": to["name"] if to else None, "piece": piece, "already": bool(already),
           **({"landing_m": round(z, 2)} if z else {})}
    from .house3d_store import enabled  # noqa: PLC0415
    if not enabled(hass):
        out["why"] = "off"
    elif not _allowed(hass):
        out["why"] = "not_allowed"
    return out


async def _house(hass: HomeAssistant) -> Any:
    from . import house3d_store as H  # noqa: PLC0415
    return await H.async_get_store(hass)


async def _records(hass: HomeAssistant) -> None:
    """The scans' records loaded (scan_history.async_get_store, which only reads): a scan's storeys are read there."""
    from . import scan_history as SH  # noqa: PLC0415
    await SH.async_get_store(hass)


async def preview(hass: HomeAssistant, map_id: str) -> dict[str, Any]:
    """The card's facts for a scan's stairs, from the house as it is now: {ok, lined_up, stairs [{n, state, floor,
    to_floor, landing_m, already, why, rise_m}]}."""
    ms, mdl, _h = _stores(hass)
    if ms is None or mdl is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL))
    m = _scan(ms, map_id)
    await _records(hass)
    try:
        await _house(hass)
    except Exception:  # noqa: BLE001 — the 3D house unread: nothing is said to be there already
        _quiet_error("scan_stairs:preview_house")
    heard, flights = await _place(hass, m)
    out = []
    for st in m["scan"].get("stairs") or []:
        if not isinstance(st, dict):
            continue
        row: dict[str, Any] = {"n": st.get("n"), "state": st.get("state") or "open", "rise_m": st.get("rise_m")}
        said = heard.get(st.get("n")) or {}
        if row["state"] == "open" and said and not said.get("speaker"):
            row["same"] = _same_as(ms, said)               # another scan of the place offers these stairs: answered there
        elif row["state"] == "open":
            p = _plan(hass, m, st, flights.get(said.get("flight")))
            row.update({k: p[k] for k in ("why", "floor", "to_floor", "landing_m", "already") if k in p})
        elif row["state"] == "kept":
            row.update({k: (st.get("kept") or {}).get(k) for k in ("floor", "to_floor")})
        out.append(row)
    return {"ok": True, "lined_up": _lined_up(m, mdl.map_transform(map_id)), "stairs": out}


async def _place(hass: HomeAssistant, m: dict[str, Any]) -> tuple[dict, dict]:
    """This scan's flights as its place hears them, and the place's fused flights (scan_history.answers_now: one flight a
    place, offered on one card)."""
    from . import scan_history as SH  # noqa: PLC0415
    return await SH.answers_now(hass, m["id"], str(m.get("floor_id") or DEFAULT_FLOOR_ID), "stairs")


def _same_as(ms: Any, said: dict[str, Any]) -> dict[str, Any]:
    """The scan whose card offers a flight another scan of its place offers too: {map_id, n, name}."""
    w = said.get("with") or {}
    return {"map_id": w.get("map_id"), "n": w.get("n"), "name": str((ms.get_map(w.get("map_id")) or {}).get("name") or "")}


# ── Keep, Not stairs, Undo ───────────────────────────────────────────────────────────────────────────────────────────
def _lock(hass: HomeAssistant) -> asyncio.Lock:
    dom = hass.data.setdefault(DOMAIN, {})
    if not isinstance(dom.get(_LOCK), asyncio.Lock):
        dom[_LOCK] = asyncio.Lock()
    return dom[_LOCK]


_WHY = {"not_lined_up": "Line the scan up with its plan first, so the stairs land where they are in the house.",
        "no_floor": "No floor of the house is where these stairs lead.",
        "off": "Live Aboard is off: turn it on in Settings, Features to keep stairs in the 3D house.",
        "not_allowed": "Keeping a scan's stairs in the 3D house needs PadSpan Pro or Advanced map creation.",
        "save_failed": "The room scan's record couldn't be saved, so it still says what it said before. Check Home Assistant's storage and try again.",
        "same_place": "Another scan of this place shows these stairs too: answer them on that scan's card."}


async def _save(ms: Any, st: dict[str, Any], before: dict[str, Any]) -> None:
    """The scan's record saved after one flight's entry (`st`) changed in memory. A save that fails (SafeStore answers
    False: Home Assistant's Store logs a failed write and returns; a bare Store's None says nothing either way) puts the
    entry back as it was (`before`, a copy taken first), so memory says what the file says, and is refused (save_failed)."""
    if await ms.store.async_save(ms.data) is False:
        st.clear()
        st.update(before)
        raise Refused("save_failed", _WHY["save_failed"])


async def keep(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Keep one flight as stairs in the 3D house (the module's words): {ok, floor, to_floor, landing_m, backup_id}."""
    from . import house3d_store as H  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, _h = _stores(hass)
    if ms is None or mdl is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL))
    m = _scan(ms, map_id)
    st = _flight(m, n)
    if (st.get("state") or "open") != "open":
        raise Refused("decided", "These stairs were already kept or set aside: Undo it first.")
    house = await _house(hass)
    await _records(hass)
    heard, flights = await _place(hass, m)
    said = heard.get(n) or {}
    if said and not said.get("speaker"):
        raise Refused("same_place", _WHY["same_place"], same=_same_as(ms, said))
    p = _plan(hass, m, st, flights.get(said.get("flight")))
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
    before = copy.deepcopy(st)
    try:
        async with house.lock:
            ok = await house.async_write(H.apply_edit(house.data, {"pieces": {piece["id"]: piece}}))
        if not ok:
            raise RuntimeError("the 3D house's file was not written")
        written = copy.deepcopy(house.data["pieces"][piece["id"]])
        st["state"], st["kept"] = "kept", {"piece_id": piece["id"], "piece": written, "floor": p["floor"], "to_floor": p["to_floor"], "backup_id": backup_id}
        if await ms.store.async_save(ms.data) is False:              # SafeStore's word for a save that failed (_save)
            raise RuntimeError("the room scan's record was not written")
    except Exception:
        _LOGGER.exception("PadSpan: keeping stairs from a room scan failed; putting back what it wrote")
        st.clear()                                         # the entry as the file has it, before anything else can fail
        st.update(before)
        await _take_away(hass, {"piece_id": piece["id"]}, force=True)
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The stairs couldn't be kept, so what was written was put back.") from None
    _report(hass, ["kept"])
    return {"ok": True, "floor": p["floor"], "to_floor": p["to_floor"], **({"landing_m": p["landing_m"]} if p.get("landing_m") else {}),
            "backup_id": backup_id}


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
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS))
    m = _scan(ms, map_id)
    st = _flight(m, n)
    if (st.get("state") or "open") != "open":
        raise Refused("decided", "These stairs were already kept or set aside: Undo it first.")
    said = (await _place(hass, m))[0].get(n) or {}
    if said and not said.get("speaker"):
        raise Refused("same_place", _WHY["same_place"], same=_same_as(ms, said))
    before = copy.deepcopy(st)
    st["state"] = "not_stairs"
    await _save(ms, st, before)
    _report(hass, ["not_stairs"])
    return {"ok": True}


async def undo(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Undo a Keep (its piece taken away while still as it was left, after a backup) or a Not stairs: {ok, put_back,
    left_as_is}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms = _stores(hass)[0]
    if ms is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS))
    m = _scan(ms, map_id)
    st = _flight(m, n)
    state = st.get("state") or "open"
    if state == "open":
        raise Refused("nothing", "There is nothing to undo for these stairs.")
    done = left = 0
    before = copy.deepcopy(st)
    if state == "kept":
        backup_id = await _auto_backup(hass, f"Before undoing stairs kept from the room scan '{m.get('name') or ''}'", [HOUSE3D_STORE_KEY, MAPS_STORE_KEY])
        if not backup_id:
            raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
        done, left = await _take_away(hass, st.get("kept") or {})
    st.pop("kept", None)
    st["state"] = "open"
    # Unsaved, the entry still says kept, as the file does: Undo again finds the piece gone and finishes.
    await _save(ms, st, before)
    if state == "kept":
        _report(hass, ["undone"])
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
